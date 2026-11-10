"""Local historical batch analyses, deliberately separate from live ModelBundle assets.

Archives are generated here; there is no upload/unpickle endpoint. Report viewing
reads JSON only. A model can be restored by trusted local code for reproducibility.

AF6（施工圖 docs/handoff/specs/W3b.md 第 2.1 版 §3.9）：逐步設定存的品質模型是 v2（``schema_version=2``、``kind="batch_model"``；
線別、產品別、料號別、化驗項目、版本、model_id、完整配方與驗證結果），寫讀、取號與摘要核對在 ``health_index.batch_avm.store``，
這裡組報告與畫面；看過驗證成績後改設定的紀錄在 ``MODELS_DIR/batch_validation_logs/``（batch_analyses 的旁邊）。簡易設定照舊存
v1（多記 model_sha256，載入時有就核對；W3b Q2 (a)），寫檔改在資料夾的檔案鎖裡（和 v2 的取號排隊）。

AF7（施工圖 W3c §3.6）：同一個資料夾也放審查頁存的審查報告（``kind="batch_audit"``，只有 report.json）；讀檔、清單與畫面依 kind
分支（審查報告的畫面在 ``frontend.batch_audit``，函式內才 import，避免互相 import）。
"""
from __future__ import annotations

import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import joblib
import numpy as np
from dash import dcc, html

from health_index.batch_avm import recipe as rc
from health_index.batch_avm import store
from health_index.deploy.filelock import LockBusy, file_lock

try:
    from frontend import batch_wizard as bw, workbench as wb
except ImportError:
    import batch_wizard as bw
    import workbench as wb


LIMITATIONS = ('歷史分析，尚未發布現場。示範資料只能用於操作與方法檢查，不能證明現場偵測效能；'
               '目前批次均值／標準差可能遺失批內關聯，仍可能誤報或漏報。'
               '本結果使用完整批次，不代表已驗證製程中途的即時預警能力。')
MODEL_LIMITATIONS = ("這是品質模型與它的驗證結果，還沒有接到現場監控。成績只對建模與驗證那段時間的操作條件成立；每批的統計量看不到"
                     "批內各參數之間的關係（那由連續監控負責）；「化驗值本身有沒有偏」這項檢查還沒有校準，可能常誤報。")
LEGACY_TITLE = "這是固定分鐘數切批的歷史分析"
# AF7（W3c §3.6；B 建議修 12）：指審查頁的字改寫「驗證」（畫面上那一頁叫「驗證」）
LEGACY_NOTE = "簡易設定或舊版逐步設定存的：每批按固定分鐘數切，沒有線別、產品別、料號別與配方，不能拿來驗證其他資料。"
LEGACY_TAG = "固定分鐘數切批（不能拿來驗證其他資料）"
AUDIT_NO_MODEL_TEXT = "驗證紀錄沒有模型檔可以載入。"
VALIDATE_FIRST_TEXT = "這個模型還沒有驗證（或驗證的是別的模型）：請回第⑧關按「驗證」，再保存。"
SNAPSHOT_DIFF_TEXT = "畫面上的{what}和這個模型不同（改了還沒重新建模）：請重新建立模型、到第⑧關按「驗證」，再保存。"
VAL_LOG_STALE_TEXT = "伺服器上找不到這次驗證的紀錄（紀錄檔被移走、還原過或損壞）：請回第⑧關重新按「驗證」，再保存。"
LABELS_TEXT = "請回第①關填線別、產品別、料號別（各 1～40 字）。"
SAVE_BY_TEXT = "請填保存人（姓名或工號，1～40 字）。"
NAME_TEXT = "模型名稱最多 100 字。"
SAVE_BUSY_TEXT = "另一個人正在保存或驗證，請稍後再按一次保存"        # 不加句號：_batch_finish 兩支都會接「。」；鎖可能是被驗證佔住
SAVE_RETRY_TEXT = "剛好讀不到已存的檔案（{name}），請再按一次保存"    # 同上；審查 A 必修 3；讀紀錄檔失敗也會走到這裡，所以寫「檔案」、附檔名
UNKNOWN_KIND_TEXT = "這一版程式不認得這種分析檔（{kind}）。"
NEWER_TEXT = "這個分析檔是較新版的程式存的（格式 {n}），這一版讀不懂；請更新程式。"
_MISMATCH_TEXT = '分析檔版本或編號不符，請檢查保存檔案。'
# 驗證結果裡不寫進模型檔的鍵（快取的 token、配方與紀錄的暫存）；_xstar（驗證用的批的 X*）留在 model.joblib：重新評分要用
_PRIVATE = ("_model_tok", "_saved", "_recipe", "_cut_tok", "_job_tok", "_history", "_val_entry_id")


def json_safe(value):
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (tuple, list, np.ndarray)):
        return [json_safe(v) for v in value]
    if isinstance(value, np.generic):
        return json_safe(value.item())
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def current_snapshot(model, score):
    if model not in bw._MODELS or score not in bw._SCORES or bw._SCORES[score]['_model_tok'] != model:
        raise ValueError('找不到這次模型與評分，請重新建立及驗證。')
    meta = bw._MODEL_META[model]
    return {**meta['transform'], **meta['selection'], **bw._SCORES[score]['test_request'],
            'review_note': meta['review_note'], 'source_window': meta['source_window']}


def make_report(model, score, title):
    current_snapshot(model, score)
    res = bw._SCORES[score]
    return json_safe(dict(schema_version=1, title=(title or '批次歷史分析').strip()[:100],
                         status='historical_analysis', published=False, limitations=LIMITATIONS,
                         created_at=datetime.now(timezone.utc).isoformat(),
                         metadata=bw._MODEL_META[model],
                         results={k: v for k, v in res.items() if not k.startswith('_')}))


def _path(folder, analysis_id):
    return store.archive_path(folder, analysis_id)


def save_analysis(folder, model, score, title):
    """簡易設定存的 v1（內容與 id 規則照舊：同一次評分再存一次回同一個 id、覆寫同一個檔）。AF6：多記 model.joblib 的摘要
    （W3b Q2 (a)），寫檔改在資料夾的檔案鎖裡（和 v2 的取號排隊：Windows 上覆寫碰到別人正在讀同一個檔會 PermissionError）。"""
    report = make_report(model, score, title)
    res = bw._SCORES[score]
    analysis_id = res.setdefault('_analysis_id', uuid4().hex)
    path = _path(folder, analysis_id)
    report['id'] = analysis_id
    payload = io.BytesIO()
    joblib.dump(dict(model=bw._MODELS[model], metadata=bw._MODEL_META[model],
                     results={k: v for k, v in res.items() if k != '_model_tok'}), payload)
    data = payload.getvalue()
    report['model_sha256'] = hashlib.sha256(data).hexdigest()
    try:
        with file_lock(str(Path(folder))):
            store.write_archive(path, report, data, overwrite=True)  # A partial write never appears in the history list.
    except LockBusy:
        raise ValueError(SAVE_BUSY_TEXT) from None
    return analysis_id


def read_report(folder, analysis_id):
    """讀報告：v1 照舊；v2 依 kind 分支（batch_model 核對前後一致；AF7 的 batch_audit 核對審查報告的形狀，results.kind 不認得時由
    store 寫「不認得這種驗證紀錄」；別的 kind 寫不認得）；較新版的格式寫「請更新程式」。"""
    report = store.read_json(folder, analysis_id)
    if not isinstance(report, dict):
        raise ValueError(_MISMATCH_TEXT)
    sv = report.get('schema_version')
    if sv == store.SCHEMA_VERSION and not isinstance(sv, bool):
        if report.get('kind') == store.KIND_MODEL:
            return store.check_model_report(report, analysis_id)
        if report.get('kind') == store.KIND_AUDIT:
            return store.check_audit_report(report, analysis_id)
        raise ValueError(UNKNOWN_KIND_TEXT.format(kind=report.get('kind') or '沒有標種類'))
    if isinstance(sv, int) and not isinstance(sv, bool) and sv > store.SCHEMA_VERSION:
        raise ValueError(NEWER_TEXT.format(n=sv))
    if sv != 1 or report.get('id') != analysis_id:
        raise ValueError(_MISMATCH_TEXT)
    return report


def load_analysis(folder, analysis_id):
    """Trusted locally generated archives only; not exposed as a web upload API. 有記摘要就先比對（v2 一定有；v1 舊檔沒有就不比）。
    AF7：審查報告沒有 model.joblib → 白話擋下（不去讀不存在的成員）。"""
    report = read_report(folder, analysis_id)
    if report.get('kind') == store.KIND_AUDIT:
        raise ValueError(AUDIT_NO_MODEL_TEXT)
    return store.load_trusted(folder, analysis_id, report.get('model_sha256'))


def list_reports(folder, *, errors=None):
    reports = []
    for path in Path(folder).glob('*.zip'):
        try:
            report = read_report(folder, path.stem)
            # Validate list fields here, so one damaged report cannot hide others.
            if report.get('schema_version') == store.SCHEMA_VERSION and report.get('kind') == store.KIND_AUDIT:
                report['created_at'], report['title'], report['model']['model_id']   # AF7：審查報告（W3c §3.6）
            elif report.get('schema_version') == store.SCHEMA_VERSION:
                report['created_at'], report['labels']['name'], report['version']
            else:
                report['created_at'], report['title'], report['metadata']['transform']['machine']
            reports.append(report)
        except Exception as e:
            if errors is None:
                raise
            errors.append(f'{path.name}：{e}')
    return sorted(reports, key=lambda r: r['created_at'], reverse=True)


def check_lab_current(model, score, snap) -> tuple:
    """第⑨關保存前（W3b §3.9）：要有對上這個模型的驗證；畫面上目前的設定要和這個模型的配方一樣（bw.recipe_differences），切批、
    每批特徵與合格基準也要是同一次。不先用 is_lab_model 擋：模型被擠掉時 _MODEL_META 一起被拿掉，is_lab_model 會回 False，訊息會
    說錯（審查 A 必修 1）——這裡直接拿，找不到丟 CacheMiss。回 (模型的 4 件組, 模型的設定, 驗證結果)。"""
    if score is None:
        raise ValueError(VALIDATE_FIRST_TEXT)
    res = bw._SCORES[score]
    if res.get('kind') != 'lab_validation' or res.get('_model_tok') != model:
        raise ValueError(VALIDATE_FIRST_TEXT)
    entry = bw._MODELS[model]
    meta = bw._MODEL_META[model]
    what = bw.recipe_differences(res['_recipe'], snap)
    if snap.get('cut') != res['_cut_tok'] or snap.get('job') != res['_job_tok']:
        what.append('第④關的切批或第⑤關的每批特徵')
    gold = snap.get('gold') or {}
    if gold.get('fingerprint') != meta['gold']['fingerprint'] or list(gold.get('gold') or []) != list(meta['gold']['gold']):
        what.append('第⑥關的合格基準')
    if what:
        raise ValueError(SNAPSHOT_DIFF_TEXT.format(what='、'.join(what)))
    return entry, meta, res


def _meta_for_report(meta: dict) -> dict:
    return {k: v for k, v in meta.items() if k != 'cut_tok'}


def save_lab_model(folder, model, score, snap, *, title, log_dir) -> str:
    """精靈第⑨關「保存模型」（W3b §3.9）：存成 v2 模型（batch_avm.store.save_model：同一組標籤在鎖裡取號、版本 +1、存過的不覆蓋、
    寫檔前確認讀得回來）。看過驗證成績後改設定的次數算到**保存這一刻**（保存時重讀伺服器上的紀錄；W3b §4.6）。同一個驗證結果、
    同一組標籤、名稱與保存人再按一次，回同一個檔（「查有沒有存過」與「記下存好了」在同一個資料夾鎖裡）。兩把鎖不巢狀：先在紀錄的
    鎖裡讀完紀錄，再拿模型的鎖。回壓縮檔 id（＝model_id）。

    Raises:
        ValueError: VALIDATE_FIRST_TEXT、SNAPSHOT_DIFF_TEXT、LABELS_TEXT、SAVE_BY_TEXT、NAME_TEXT、VAL_LOG_UNSET_TEXT、
            VAL_LOG_STALE_TEXT、SAVE_BUSY_TEXT（LockBusy）、SAVE_RETRY_TEXT（其他 OSError，附檔名）、紀錄檔壞了時 store 的那句。
        CacheMiss: 模型或驗證結果被擠掉（_batch_finish 翻成「找不到這個模型或它的驗證結果」）。
    """
    try:
        entry, meta, res = check_lab_current(model, score, snap)
        line, product, part = ((snap.get(k) or '').strip() for k in ('line', 'product', 'part'))
        by = (snap.get('save_by') or '').strip()
        title = (title or '').strip()
        if not bw.labels_ok(line, product, part):
            raise ValueError(LABELS_TEXT)
        if not by or len(by) > bw.LABEL_MAX:
            raise ValueError(SAVE_BY_TEXT)
        item = res['_recipe']['data']['item']
        name = title or bw.default_model_name(line, product, part, item, res['train_span_local'])
        if len(name) > 100:
            raise ValueError(NAME_TEXT)
        if log_dir is None:
            raise ValueError(bw.VAL_LOG_UNSET_TEXT)
        entries = store.read_validations(log_dir, res['log_key'])
        history = bw.validation_history(entries, res['_val_entry_id']) if entries else None
        if history is None or history['current'] is None:
            raise ValueError(VAL_LOG_STALE_TEXT)
        key = store.label_key(line, product, part, item)
        dedup = '\x1e'.join([key, name, by])
        root = Path(folder)
        with file_lock(str(root)):  # 可重入：store.save_model 裡同一把鎖只加深度
            done = res.setdefault('_saved', {}).get(dedup)
            if done:
                return done
            validation = json_safe(bw.validation_record(res, history))  # 先 json_safe：頂層與配方裡的兩份才會一樣
            model_id = uuid4().hex
            created_at = datetime.now(timezone.utc).isoformat()
            buf = io.BytesIO()
            joblib.dump(dict(model=entry, metadata=_meta_for_report(meta),
                             results={k: v for k, v in res.items() if k not in _PRIVATE}), buf)

            def build(version: int) -> dict:
                labels = dict(line=line, product=product, part=part, item=item, name=name, version=version,
                              model_id=model_id, created_at=created_at, created_by=by)
                recipe = rc.recipe_to_dict(bw.model_recipe(res, meta, labels=labels, validation=validation))
                return json_safe(dict(schema_version=store.SCHEMA_VERSION, kind=store.KIND_MODEL, id=model_id,
                                      model_id=model_id, title=name, status='historical_analysis', published=False,
                                      limitations=MODEL_LIMITATIONS, created_at=created_at, version=version, label_key=key,
                                      labels=labels, recipe=recipe, validation=validation,
                                      metadata=_meta_for_report(meta),
                                      results={k: v for k, v in res.items() if not k.startswith('_')}))
            out = store.save_model(root, key=key, model_id=model_id, payload=buf.getvalue(), build=build)
            res['_saved'][dedup] = out['id']
            return out['id']
    except LockBusy:  # LockBusy 是 ValueError 的子類，要先接
        raise ValueError(SAVE_BUSY_TEXT) from None
    except OSError as e:  # PermissionError 重試後仍讀不到、或不重試的其他錯誤：附檔名（審查 A 必修 3、複核）
        name = Path(str(e.filename)).name if getattr(e, 'filename', None) else type(e).__name__
        raise ValueError(SAVE_RETRY_TEXT.format(name=name)) from None


def model_report_view(report):
    """v2 品質模型的報告（歷史分析打開時；W3b §3.9）：名稱與版本、用途與限制、四個標籤、資料與批數、第⑧關的驗證結果（和第⑧關同一個
    畫面，只讀 JSON 安全的鍵）、配方。"""
    labels, recipe, res = report['labels'], report['recipe'], report['results']
    data = recipe.get('data') or {}
    span = res.get('train_span_local') or ['—', '—']
    return html.Div([
        # AF7（W3c §3.6、§1.4 第 10 點）：版號寫「模型 v{n}」、下一行寫計算方法（白話，代碼只在工程細節）
        html.H3(f"{labels['name']}（模型 v{report['version']}）"),
        html.P(bw.algorithm_short((recipe.get('model') or {}).get('algorithm')), className='pg-help'),
        wb.notice('模型用途與限制', report['limitations'], 'warning'),
        html.P(f"線別 {labels['line']}　產品別 {labels['product']}　料號別 {labels['part']}　化驗項目 {labels['item']}",
               className='pg-help'),
        html.P(f"資料：{data.get('title') or data.get('dataset')}·機台 {data.get('machine')}；建模用 {res.get('n_train')} 批"
               f"（{span[0]}～{span[1]}）、驗證用 {res['holdout']['n_valid']} 批；保存人 {labels['created_by']}；保存時間 "
               f"{wb.shown_time(labels['created_at'])}", className='pg-help'),
        *bw.method_view(recipe),  # 九關更新 §3.4（檢視 A5、C9）：白話「這個模型的做法」；較早的模型缺鍵時不出現
        # 修正回合 F3：這一頁沒有「下一步」也沒有第⑨關；P2-B1 修正回合 1 R4：傳配方，工程細節的批名用 split.train_ids 對回取樣時間
        bw.validation_view(res, report['validation'], saved=True, recipe=recipe),
        html.Details([html.Summary('查看配方（切批與每批特徵的做法）'),
                      html.Pre(json.dumps(recipe, ensure_ascii=False, indent=2))], className='pg-optional-tools pg-help'),
    ])


def report_view(report, *, saved=False):
    """報告畫面：v2（kind＝batch_model）→ model_report_view；v2 別的 kind → 寫不認得（和 read_report 同一個判法）；其他照舊畫
    v1。``saved``＝從歷史分析打開存檔（最上面多一塊「這是固定分鐘數切批的歷史分析」；簡易設定第 3 步呼叫時是 False）。"""
    sv = report.get('schema_version')
    if sv == store.SCHEMA_VERSION and not isinstance(sv, bool):
        if report.get('kind') == store.KIND_MODEL:
            return model_report_view(report)
        if report.get('kind') == store.KIND_AUDIT:   # AF7：審查報告的畫面在審查頁的模組（函式內 import，避免互相 import）
            try:
                from frontend import batch_audit as bat
            except ImportError:
                import batch_audit as bat  # type: ignore[no-redef]  # 與上面同一種寫法（script 直跑）
            return bat.audit_report_view(report)
        raise ValueError(UNKNOWN_KIND_TEXT.format(kind=report.get('kind') or '沒有標種類'))
    meta, res = report['metadata'], report['results']
    t, s = meta['transform'], res['summary']
    baseline = meta.get('baseline') or []
    tests = res.get('test_batches') or []
    span = lambda rows: f"{rows[0]['start']} ～ {rows[-1]['end']}" if rows else '未記錄'
    def number(value):
        return '無法判斷' if value is None else f'{value:.4g}'
    rows = []
    for i, b in enumerate(res['batches']):
        rows.append(html.Tr([html.Td(f'P{i+1}'), html.Td(res['batch_start_times'][i].replace('T', ' ')),
                            html.Td(number(res['y'][i])), html.Td(number(b.get('yhat'))),
                            html.Td('需確認' if b.get('anomaly') or b.get('g3_ad_alarm') else
                                    '資料不足' if b.get('g3_ad_alarm') is None else '未觸發')]))
    head = [wb.notice(LEGACY_TITLE, LEGACY_NOTE, 'info')] if saved else []
    return html.Div(head + [
        html.H3(report['title']), wb.notice('分析用途與限制', report['limitations'], 'warning'),
        html.P(f"來源 {t['dataset']} · 機台 {t['machine']} · 每批 {t['batch_minutes']} 分鐘 · "
               f"基準 {len(baseline)} 批／測試 {len(res['batches'])} 批", className='pg-help'),
        html.P(f'基準：{span(baseline)}'), html.P(f'測試：{span(tests)}'),
        html.P('基準確認依據：' + meta['review_note']),
        html.P('產品 ' + meta['analysis_context']['product'] + ' · ' + meta['analysis_context']['validation_scope'], className='pg-help')
        if meta.get('analysis_context') else html.Div(),
        wb.notice('模型仍需工程驗證', '特徵經降維或有效變異不足；歸因及偵測能力受到限制。', 'warning')
        if s.get('degraded') or s.get('reduced') else html.Div(),
        bw.result_summary(res, interactive=False), dcc.Graph(figure=bw.score_figure(res), config={**wb.GRAPH_CONFIG, 'displayModeBar': False}),
        html.P('若出現「需確認」，先核對該時段檢驗與操作紀錄；重新訓練時，可用「逐步設定批次品質模型」挑選合格批次與調整參數。', className='pg-help'),
        html.Div(html.Table([html.Thead(html.Tr([html.Th(x) for x in ('批次', '開始時間', '實際品質 Y', '預測品質 Ŷ', 'X／適用域狀態')])),
                            html.Tbody(rows)], className='pg-data-table'), className='bq-table-wrap'),
        html.Details([html.Summary('查看自動使用的設定與模型限制'),
                      html.Pre(json.dumps({'transform': t, 'model_summary': s}, ensure_ascii=False, indent=2))]),
    ])


def history_layout():
    return html.Section([
        html.H3('已保存的批次分析'), html.P('模型與歷史驗證報告可在此重新查看；尚未接入現場監控。', className='pg-help'),
        html.Div(id='batch-saved-message', role='status'),
        dcc.Dropdown(id='batch-history', placeholder='選擇已保存的分析', clearable=False),
        html.Div(id='batch-history-error', role='status'),
        html.Div(id='batch-history-report'),
        dcc.Store(id='batch-saved-id'),
    ], className='pg-panel')
