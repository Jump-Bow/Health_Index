"""Operator-facing engineering validation and offline version switching."""
from __future__ import annotations

import csv
import io
import json
import os
from uuid import uuid4

from dash import ALL, Input, Output, State, ctx, dash_table, dcc, html, no_update
import pandas as pd
import plotly.graph_objects as go

from health_index.deploy import storage
from health_index.deploy.assets import AssetStore
from health_index.deploy.activation import PERFORMANCE_UNVERIFIED
from health_index.deploy.replay_workspace import (BASELINE_REPLAY, OFFLINE_UNVERIFIED, ReplayWorkspace, _same_evidence, evidence_label,
                                                  first_after_training, local_time, reason_text)
from frontend import workbench as wb
from frontend.candidate_workspace import axis_time_title, field, choices


def selection(report, role, process, history):
    return dict(report=report, role=role, process=process, history=history)


def panel_state(action):
    """「接下來要做什麼？」→（驗證區 rv-panel 的 style、② 查看已保存的資料 dm-source-preview 的 style、① 加入另一份資料
    是否展開）。show 與 data_workspace.next_step 共用同一份規則。"""
    return ({}, {'display': 'none'}, False) if action == 'validate' else ({'display': 'none'}, {}, True)


def pick_source(value, snapshot_id, source_values, snapshot_values, current_source=None, current_snapshot=None):
    """驗證區「要驗證的模型來源」「本次驗證資料」要寫入的值（畫面流程定稿 G4 §6 B5-4／B5-5；純函式）。回 (來源值,
    資料版本值)，不動的是 no_update。選項裡沒有（已刪或讀不到）→ 兩個都不動；與目前相同 → 那一個不寫（寫了會讓 setup
    重設驗證範圍、changed_contract 清掉核對勾選）。auto_source 與 data_workspace.next_step 共用。"""
    if value not in (source_values or []) or snapshot_id not in (snapshot_values or []):
        return no_update, no_update
    return (no_update if value == current_source else value, no_update if snapshot_id == current_snapshot else snapshot_id)


def auto_source(last_candidate, triggered, source_values, snapshot_values, current_source=None, current_snapshot=None):
    """驗證區自動帶入剛建好或剛比較完的候選與它建立時用的資料版本（畫面流程定稿 G4 §6 B5-4）。只在 dm-last-candidate
    這次有改變時帶入；其他觸發（dm-refresh 等每次寫入都會有）一律不動，以免蓋掉使用者手動選的來源與資料。
    剛完成的檢查報告**不**在這裡帶入：檢查完成不改驗證區的選擇；要驗證那份報告時按檢查結果裡的「下一步：保留原模型，
    驗證…」，由 data_workspace.next_step 直接帶入。"""
    if 'dm-last-candidate.data' not in triggered or not last_candidate:
        return no_update, no_update
    return pick_source('candidate:' + last_candidate['id'], last_candidate['snapshot_id'], source_values, snapshot_values,
                       current_source, current_snapshot)


ORANGE = '#c2410c'  # 與加強檢查「計算上限被調低」相同的橘色（醒目但不是錯誤）


_local = local_time  # 資料時間 → 「2026-09-10 15:39（台灣時間）」；與後端錯誤訊息同一寫法


def process_options(registry_path):
    """資料管理「監控製程」的產線選項（登錄損壞時丟 ValueError，由呼叫端決定怎麼說）。catalog 與帶著這條線過去的按鈕
    （ui-validation、L4 步驟條）共用：Dash 4 的下拉選單在選項還沒到時會把值清掉，帶值過去的按鈕要把選項同一次送出。"""
    return [dict(label=p['display_name'], value=p['id']) for p in AssetStore(registry_path).list_processes()]


def default_range(frame, candidate):
    """預設驗證範圍（2026-10 P0-10，依時間判斷、不看是不是同一份快照）。回傳 (開始, 結束, 說明)。

    來源有候選、而且這份資料（已選機台）的時間範圍和候選訓練段 t0～t1 重疊 → 從 t1 之後 (W+1) 個取樣間隔的第一筆
    到最後一筆（與建立候選時「比較段須與訓練段隔 W 個取樣間隔」同一規則）；之後沒有資料 → 不帶預設。
    沒有重疊（或只用原模型）→ 整份資料。
    """
    first, last = frame.timestamp.iloc[0], frame.timestamp.iloc[-1]
    whole = (first.isoformat(), last.isoformat(), '預設驗證整份新資料。')
    if not candidate:
        return whole
    plan = candidate['plan']
    t0, t1 = pd.Timestamp(plan['training']['start']), pd.Timestamp(plan['training']['end'])
    if last < t0 or first > t1:
        return whole
    start = first_after_training(frame, plan)  # 與重疊被擋時錯誤訊息建議的開始時間同一規則
    if start is None:
        return None, None, (f'這份資料沒有訓練段之後的新資料（候選訓練段到 {_local(t1.isoformat())}）。'
                            '不能拿候選的訓練資料驗證自己，請改選較晚的資料。')
    before = int((frame.timestamp < t0).sum())
    note = f'預設驗證訓練段之後的全部新資料（從 {_local(start.isoformat())} 到最後一筆）。'
    if before:
        note += f'訓練段之前的 {before:,} 筆不在預設範圍內，如需要請另外驗證。'
    return start.isoformat(), last.isoformat(), note + '不能拿候選的訓練資料驗證自己。'


def checks_view(report):
    """驗證報告的檢查清單（2026-10 3d；可擴充）。未通過紅色、需注意（warn）橘色；舊報告沒有 checks → 不顯示。"""
    checks = report.get('checks')
    if not checks:
        return []
    out = []
    interrupted = [c for c in checks if c.get('code') == 'interrupted_by_unreadable']
    for c in interrupted:  # 第四步 Q3：醒目揭露（不擋）
        out.append(wb.notice('有超標被無法判讀的時段打斷', c['text'], 'warning'))
    items = []
    for c in checks:
        if c in interrupted:
            continue
        mark, color = ('✗ ', wb.RED) if not c.get('ok') else ('⚠ ', ORANGE) if c.get('warn') else ('✓ ', None)
        items.append(html.Li(mark + c['text'], style={'color': color, 'fontWeight': 600} if color else None))
    out.append(html.Div([html.Strong('套用前檢查'), html.Ul(items)]))
    return out


def plan_token(plan, chosen, target_revision=None):
    """預覽的憑證：首頁資料時間會倒退，或無法判斷會不會倒退（P0 收尾，使用者裁決）時，套用前必須勾選確認。
    G1 §1.3：另記這是回退還是套用、目標版本（回退＝回退到的那一版；套用＝新的一版，與 commit_change 同一個編號規則
    max(1, 目前版本 + 1)），給最終鈕寫「以 某某 的名義回退到 rN／套用 rN」。"""
    action = plan.get('action')
    if target_revision is None and action != 'rollback' and plan.get('expected_revision') is not None:
        target_revision = max(1, int(plan['expected_revision']) + 1)
    return dict(id=plan['id'], selection=chosen, time_regression=bool(plan.get('time_regression')),
                action=action, target_revision=target_revision)


COMMIT_IDLE_LABEL = '確認套用預覽的變更'


def commit_button(plan, confirmation, actor, note, ack):
    """「套用／回退使用版本」最終鈕（G1 §1.3）：(停用, 文字, className)。已是預覽→勾選→套用三步，不另加紅框；兩種都紅，
    文字依預覽寫回退或套用、目標版本與姓名，同一顆鍵不會把回退當套用。停用條件同原本（預覽、勾選、姓名、理由、時間確認）。"""
    acknowledged = not (plan or {}).get('time_regression') or 'yes' in (ack or [])  # 會倒退或無法判斷都要勾選確認
    disabled = not (plan and 'yes' in (confirmation or []) and str(actor or '').strip() and str(note or '').strip()
                    and acknowledged)
    cls = 'pg-button danger'
    if not plan:
        return disabled, COMMIT_IDLE_LABEL, cls
    rev = plan.get('target_revision')
    rev_text = f'r{rev}' if rev is not None else '預覽的版本'
    action = f'回退到 {rev_text}' if plan.get('action') == 'rollback' else f'套用 {rev_text}'
    return disabled, wb.danger_label(actor, action), cls


def ack_options(plan):
    """時間確認勾選框的文字：會倒退 →「我了解…倒退」；無法判斷 →「我已自行核對時間」（P0 收尾）。"""
    regression = plan.get('time_regression') or {}
    if regression and not regression.get('comparable'):
        return [dict(label='我已自行核對時間：系統無法比較這次套用會不會讓首頁資料時間倒退，我已核對兩邊的資料時間', value='yes')]
    return [dict(label='我了解首頁資料時間會倒退到較早的時段', value='yes')]


def _is_baseline(evidence):
    return (evidence or {}).get('kind') == 'baseline'


def history_label(record, head_id=None, head_evidence=None):
    """回退選單：r0 標「原登錄版本快照」；目前正在使用的版本標明、不能選（P0 收尾）。
    G2 V1：內容與目前使用中相同（同一份證據、同一個模型角色）的版本標「內容與目前使用中相同」——選了一定被擋，所以停用。"""
    title = '原登錄版本快照（首次切換前封存）' if _is_baseline(record.get('evidence')) else record['title']
    label = f"r{record['revision']} · {title} · {wb.shown_time(record['created_at'], seconds=True)}"
    if record['id'] == head_id:
        return label + ' · 目前使用中（不能回退到自己）'
    if _same_evidence(record.get('evidence'), head_evidence):
        return label + ' · 內容與目前使用中相同（不需要回退）'
    return label


def history_options(history, head_id):
    """回退選單的選項：目前使用中與內容相同的版本停用（G2 V1）。"""
    head_evidence = next((r.get('evidence') for r in history if r['id'] == head_id), None)
    return [dict(label=history_label(r, head_id, head_evidence), value=r['id'],
                 disabled=r['id'] == head_id or _same_evidence(r.get('evidence'), head_evidence)) for r in history]


def preview_view(plan):
    """變更預覽（2026-10 P0-10）：時間倒退紅框＋「離線回播・效能未驗證」藍框。"""
    before = f"r{plan['expected_revision']}" if plan['expected_revision'] >= 0 else '原登錄版本（將封存為 r0）'
    role_label = '候選模型' if plan['evidence']['role'] == 'candidate' else '原模型'
    baseline = _is_baseline(plan.get('evidence'))
    target = '原登錄版本快照（首次切換前封存的原模型與評分結果）' if baseline else plan['target_title']
    parts = [wb.notice('請核對這次變更', f"產線 {plan['display_name']} · {before} → {target} / {role_label}。"
             + ('這是回退。' if plan['action'] == 'rollback' else '這是啟用已保存的離線結果。') + '套用後首頁與產線趨勢同步切換。')]
    regression = plan.get('time_regression')
    if regression and regression.get('comparable'):
        parts.append(wb.notice('首頁資料時間會倒退',
            f"目前首頁根據的是 {_local(regression['current_end'])} 的資料，這次套用的資料只到 {_local(regression['new_end'])}。"
            '套用後，首頁會改看較早的時段，較晚時段已出現的告警不會再顯示。確定要這樣做，請勾選下面的確認。', 'alarm'))
    elif regression:
        parts.append(wb.notice('無法判斷首頁資料時間會不會倒退',
            '原版本或這次套用的資料時間沒有時區（或沒有時間、原版本證據無法讀取），無法判斷這次套用會不會讓首頁資料時間倒退，'
            '請自行核對兩邊的資料時間，並勾選下面的「我已自行核對時間」才能套用。', 'warning'))
    # P1-M4b：預覽寫的標示＝套用後首頁、產線頁與待辦的標示（plan 的 target_label；舊預覽沒有就依種類）
    label = plan.get('target_label') or (BASELINE_REPLAY if baseline else OFFLINE_UNVERIFIED)
    if baseline:  # P0 收尾：r0 是原登錄模型的封存結果，不是一份沒驗證過的新資料
        parts.append(wb.notice(f'套用後首頁標示「{label}」',
            f'套用後，首頁會標示「{label}」：顯示首次切換前封存的原登錄模型與它當時的評分結果，不重新讀取資料源、'
            '不重新評分。它仍是工作區的離線回播，不是監控設定裡的「現役模型」。'
            + (f'原登錄模型當時是以「{PERFORMANCE_UNVERIFIED}」啟用為現役（抓不抓得到偏移沒有驗證過），所以仍標'
               f'「{PERFORMANCE_UNVERIFIED}」。' if label != BASELINE_REPLAY else '')))
    else:
        parts.append(wb.notice(f'套用後首頁標示「{OFFLINE_UNVERIFIED}」',
            f'套用後，首頁會標示「{OFFLINE_UNVERIFIED}」。這不是監控設定裡的「現役模型」，也沒有通過上線驗收（誤報率與偵測力都未知）。'))
    # P1-M3（監控設計 §6.6，使用者裁決 D6）：套用的線也開正式待辦——依報告開。P1-M6（D2b，使用者裁決 Q-M1 (b)）：
    # 綁了即時資料來源的線，收進來的新資料改用這個套用版本即時評分
    parts.append(wb.notice('套用後的待辦',
        '這條線目前若有自動監控在評分，套用之後，自動監控會改成依這份檢查報告開待辦（標「'
        + label + '」）。沒有綁資料來源的線，新資料不再即時評分（直到回退或另建模型啟用）；綁了即時資料來源的線，'
        f'收進來的新資料改用這個套用版本即時評分（每件待辦標「{PERFORMANCE_UNVERIFIED}」，停機門檻用這條線目前的設定）。'
        '同一段資料重播或換模型重看，不會重複開案。'))
    return html.Div(parts)


def table(rows, columns):
    return dash_table.DataTable(data=rows, columns=[dict(name=label, id=key) for key, label in columns],
        page_size=10, style_table={'overflowX': 'auto'},
        style_cell={'fontFamily': 'inherit', 'textAlign': 'left', 'whiteSpace': 'normal', 'height': 'auto', 'padding': '9px'},
        style_header={'backgroundColor': '#f2f5f9', 'fontWeight': 600})


def layout():
    return html.Div([
        dcc.Store(id='rv-plan'), dcc.Download(id='rv-download'),
        html.Section([
            html.Div(id='rv-next', role='status'),
            html.H2('③ 驗證資料與模型'),
            wb.notice('先完成工程檢查，再選擇首頁使用的資料與版本',
                '保留原模型也能換資料。候選則可與原模型同段比較。這裡的「可使用」僅指離線回播；真實製程效能仍待驗證。'),
            html.Ol([html.Li('選原模型報告或候選，指定這次要驗證的資料與時間。'),
                     html.Li('核對欄位後執行，查看完整性、可判讀視窗及未驗證項目。'),
                     html.Li('預覽變更並確認後，首頁與產線頁才會一起使用這份固定結果。')], className='cw-steps'),
            field('要驗證的模型來源', dcc.Dropdown(id='rv-source', placeholder='原模型檢查報告，或已建立的候選')),
            field('本次驗證資料（可選另一批）', dcc.Dropdown(id='rv-snapshot', placeholder='先在「加入另一份資料」保存資料版本')),
            html.Div(id='rv-contract', role='status'),
            html.Div([field('開始時間（含時區）', dcc.Input(id='rv-start')),
                      field('結束時間（含時區）', dcc.Input(id='rv-end'))], className='dm-grid'),
            html.Div(id='rv-range-note'),
            html.Div(id='rv-time-readout', role='status'),
            html.P('時間包含起訖列，須對應真實採樣時間。沿用原模型的機台、產品、單位、取樣周期及視窗起點。', className='pg-help'),
            dash_table.DataTable(id='rv-map', data=[], columns=[
                dict(name='模型參數', id='model', editable=False),
                dict(name='本份資料欄位', id='source', presentation='dropdown', editable=True),
                dict(name='要求單位', id='unit', editable=False)], editable=True,
                style_table={'overflowX': 'auto'}, style_cell={'textAlign': 'left', 'padding': '10px', 'fontFamily': 'inherit'}),
            html.Div([field('核對人姓名／工號', dcc.Input(id='rv-v-actor')),
                      field('核對依據', dcc.Input(id='rv-v-note', placeholder='位號、量項、單位及資料來源紀錄'))], className='dm-grid'),
            dcc.Checklist(id='rv-v-confirm', options=[dict(label='已核對此份資料的欄位、機台、產品、單位與取樣周期', value='yes')], value=[]),
            wb.button('執行工程驗證並保存', 'rv-validate', primary=True),
            html.Div(id='rv-validate-message', role='status'),
        ], className='dm-section'),
        html.Section([
            html.H2('④ 查看已保存的驗證報告'),
            field('驗證報告', dcc.Dropdown(id='rv-report', placeholder='完成後自動選取；重開不會重算')),
            html.Div(id='rv-report-body'),
            field('查看單一視窗的參數與判定', dcc.Dropdown(id='rv-window', placeholder='選擇模型與資料時間')),
            html.Div(id='rv-window-body'),
            html.Div([wb.button('下載完整證據（JSON）', 'rv-export'), wb.button('下載各窗結果（CSV）', 'rv-csv')], className='pg-actions'),
            html.Div(id='rv-export-message', role='status'),
        ], className='dm-section'),
        html.Section([
            html.H2('⑤ 選擇首頁使用版本／回退'),
            wb.notice('使用範圍：工作區離線回播', '不接管現場製程。首頁、產線趨勢與下載會使用同一份已保存結果；自動監控依這份結果'
                      f'開正式待辦（標「{OFFLINE_UNVERIFIED}」）。現場效能待驗證。'),
            field('監控製程', dcc.Dropdown(id='rv-process', placeholder='選報告後帶入；也可選產線查看版本紀錄')),
            html.Div(id='rv-current'),
            field('這份驗證報告要使用的模型', dcc.RadioItems(id='rv-role', options=[], value='reference', className='cw-action-choice')),
            wb.button('預覽使用這份資料與模型', 'rv-prepare', primary=True),
            html.Details([html.Summary('回退：查看已保存的使用版本'),
                html.P('回退會新增一筆版本紀錄，保留原模型、資料、評分結果與執行理由。', className='pg-help'),
                field('要回退到的版本', dcc.Dropdown(id='rv-history', placeholder='首次啟用後會保留切換前快照')),
                wb.button('預覽回退', 'rv-rollback')]),
            html.Div(id='rv-preview', role='status'),
            html.Div([field('執行人姓名／工號', dcc.Input(id='rv-actor')),
                      field('本次更換／回退理由', dcc.Input(id='rv-note'))], className='dm-grid'),
            dcc.Checklist(id='rv-ack-regression', options=[dict(label='我了解首頁資料時間會倒退到較早的時段', value='yes')],
                          value=[], style={'display': 'none'}),  # 文字依預覽（會倒退／無法判斷）由 prepare 換掉
            dcc.Checklist(id='rv-confirm', options=[dict(label='已核對預覽：這是離線回播，效能未驗證，不是現役模型。', value='yes')], value=[]),
            html.Button(COMMIT_IDLE_LABEL, id='rv-commit', disabled=True, className='pg-button danger'),
            html.Div(id='rv-commit-message', role='status'),
        ], className='dm-section'),
    ], id='rv-panel', style={'display': 'none'})


def figure(results):
    fig = go.Figure()
    for role, result in results.items():
        groups = {}
        for i, point in enumerate(result['points']): groups.setdefault(point.get('segment', 0), []).append((i, point))
        for segment, values in groups.items():
            label = '原模型' if role == 'reference' else '候選模型'
            fig.add_trace(go.Scatter(x=[p.get('timestamp') or i + 1 for i, p in values],
                y=[p['health_index'] for _, p in values], name=label, legendgroup=role,
                showlegend=segment == next(iter(groups)), mode='lines+markers',
                line=dict(color='#64748b' if role == 'reference' else '#2457a7'),
                marker=dict(color=['#b42332' if p['persisted_alarm'] else '#946200' if p.get('raw_alarm') else '#23734d' for _, p in values]),
                customdata=[['告警' if p['persisted_alarm'] else '原始觸發' if p.get('raw_alarm') else '未觸發' if p.get('raw_alarm') is False else '無法判讀'] for _, p in values],
                hovertemplate='%{x}<br>健康度 %{y:.3f}<br>%{customdata[0]}<extra>%{fullData.name}</extra>'))
    fig.update_layout(height=330, margin=dict(l=40, r=20, t=45, b=65),
        legend=dict(orientation='h', y=1.15), yaxis=dict(title='健康度（1＝健康）', range=[0, 1.05]),
        xaxis=dict(title=axis_time_title((p.get('timestamp') for r in results.values() for p in r['points']),
                                         '；缺時間戳時為視窗序號'), nticks=4))
    return fig


def window_rows(report):
    rows = []
    for role, result in report['results'].items():
        for i, p in enumerate(result['points']):
            rows.append(dict(role=role, window=i + 1, start=p.get('timestamp'), end=p.get('end_timestamp'),
                health=p['health_index'], raw_alarm=p['raw_alarm'], persisted_alarm=p['persisted_alarm'],
                status=p.get('status'), reasons=reason_text(p), source_rows=json.dumps(p['source_rows'])))  # P0-11：白話、指名儀表
    return rows


def csv_report(report):
    rows = window_rows(report); out = io.StringIO()
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    return '\ufeff' + out.getvalue()


def _independence_note(independence):
    """獨立性說明（2026-10 3d）：時間重疊與連續相同現在在驗證時就擋下，新報告的 training_overlap 只剩零散相同數值；
    新規則前的舊報告（沒有最長連續長度）可能是時間重疊或整批複本，照舊說法寫。"""
    if independence['status'] != 'training_overlap':
        return '尚未確認統計獨立性；換檔或時間較晚不等於獨立驗證。'
    if (independence.get('time_overlap_rows') or 0) > 0 or 'identical_training_run_max' not in independence:
        return '此報告建立於新規則前：時間或 X 數值與候選訓練相同，可能重用資料，只可視為回歸檢查；相同數值不一定是同筆觀測。'
    return ('有零散幾列 X 數值與候選訓練資料完全相同（量化或卡值的感測器常見，也可能重用了部分資料），只標註、不擋；'
            '相同數值不一定是同筆觀測。尚未確認統計獨立性。')


def report_view(report, role=None):
    results = report['results'] if role is None else {role: report['results'][role]}
    artifact_text = [html.Li(f"{'原模型' if k == 'reference' else '候選'}：{a.get('id') or a.get('bundle_id')} · SHA256 {a['sha256']}")
                     for k, a in report['artifacts'].items() if role is None or k == role]
    summary = report.get('summary')
    status = []
    if summary:
        status = [wb.notice('工程檢查：可供離線使用' if report['technical_ready'] else '工程檢查：尚不可使用',
            f"共同可判讀 {summary['common_valid_windows']} 窗；降級／無法判讀 {summary['unavailable_or_degraded_windows']} 窗"
            + ('（已排除，不算進比較）' if report.get('checks') is not None else '') + f"；未配對 {summary['unmatched_windows']} 窗。"),
            wb.notice('製程效能：待資料驗證', '誤報率、漏報／召回、早於 SPC 告警及正常回歸辨識均未知，不能由告警數較少認定較好。', 'unknown'),
            html.P(_independence_note(report['independence']), className='pg-help')]
    line_name = ((report.get('artifacts') or {}).get('reference') or {}).get('display_name')
    rule = [wb.segment_rule_note(next(iter(results.values())), line_name=line_name)] if report.get('snapshot_id') and results else []
    # 3b：兩版加強檢查設定不同 → 最上方醒目黃框；各模型的加強檢查說明（舊報告沒有這些欄位時不顯示）
    diff = wb.fwer_settings_diff_notice(report.get('settings_diff'))
    calibration = report.get('calibration') or {}
    fwer = [html.Div([html.Small(('原模型' if k == 'reference' else '候選') + '：'),
                      wb.fwer_note(state.get('fwer_rule'), half=False, legacy_enabled=state.get('enabled'),
                                   policy_snapshot=state.get('policy'))])
            for k, state in calibration.items() if state and (role is None or k == role)]
    # S1：一格一格的階梯（套用的線沒有儀表問題紀錄，在這裡看）；以原模型為主，候選多出的欄補上
    ref = results.get('reference') or next(iter(results.values()), {})
    stair = dict(ref.get('stair_inputs') or {})
    for r in results.values():
        for col, item in (r.get('stair_inputs') or {}).items():
            stair.setdefault(col, item)
    merged = {'stair_inputs': stair, 'points': ref.get('points') or []}
    return html.Div([html.H3(report['title']), diff, html.P(f"報告 {report['id']} · 保存 {wb.shown_time(report['created_at'], seconds=True)} · 固定離線結果", className='pg-help'),
        *status, *checks_view(report), *wb.stair_report(merged), *wb.rule_hint(ref, kind='replay'), *rule, *fwer, dcc.Graph(figure=figure(results), responsive=True, config=wb.GRAPH_CONFIG),
        table([dict(model='原模型' if key == 'reference' else '候選', windows=len(r['points']),
            alarm=r.get('persisted_alarm_windows'), excluded=r.get('excluded_rows', '原資料封存結果')) for key, r in results.items()],
              [('model', '模型'), ('windows', '完整評分窗'), ('alarm', '持續告警窗'), ('excluded', '排除列（不足窗／其他產品等）')]),
        html.Details([html.Summary('模型、資料、校準與適用限制'), html.Ul(artifact_text),
            html.P(f"資料版本：{report.get('snapshot_id') or report.get('source_dataset')}"),
            html.Pre(json.dumps(dict(range=report.get('range'), declaration=report.get('declaration'),
                calibration=report.get('calibration'), independence=report.get('independence')), ensure_ascii=False, indent=2), style={'whiteSpace': 'pre-wrap'}),
            html.Ul([html.Li(s) for s in report.get('limitations', [])])]),
        html.Details([html.Summary('資料段落與未評分原因'), table([
            dict(model='原模型' if key == 'reference' else '候選', start=s['start'], end=s['end'],
                 rows=s['rows'], evaluated=s['evaluated_rows'], reason={
                     'different_product': '其他產品', 'nonsteady': '非穩態', 'off_sampling_grid': '偏離取樣網格',
                     'complete_windows': '已評分完整窗；邊界不足窗排除', 'no_complete_window': '不足完整窗'}.get(s['reason'], s['reason']))
            for key, result in results.items() for s in result.get('segments', [])],
            [('model', '模型'), ('start', '開始'), ('end', '結束'), ('rows', '本段列數'), ('evaluated', '評分列數'), ('reason', '處理方式')])]),
    ])


def bound_panel(view, pid):
    b = view['binding']; report = view['report']; role = b['evidence']['role']
    label = evidence_label(b.get('evidence'), report)  # P1-M4b：與首頁、待辦同一個來源
    return html.Section([html.H2(f"目前使用：工作區 r{b['revision']} · {label}"),
        html.P(f"套用時間 {wb.shown_time(b['created_at'], seconds=True)} · 執行人 {b['approval']['actor']} · 理由 {b['approval']['note']}"),
        # G2 V16：P1-M3 起自動監控依這份報告開待辦（監控設計 §6.6，使用者裁決 D6），不是「不建立正式告警」
        wb.notice('此頁使用固定證據，不是即時現場資料', f'看這一頁不會重新評分；自動監控會依這份報告開待辦（標「{label}」）。'
                  '待辦請到「告警待辦」查看與處理。'),
        html.Div([wb.button('驗證／更換／回退使用版本', {'type': 'ui-validation', 'pid': pid}),
                  wb.button('下載目前使用的完整證據', {'type': 'rv-bound-export', 'id': b['id']})], className='pg-actions'),
        report_view(report, role=role),
        html.Details([html.Summary('逐窗判定'), table([r for r in window_rows(report) if r['role'] == role],
            [('start', '起始時間'), ('end', '結束時間'), ('health', '健康度'), ('raw_alarm', '原始觸發'), ('persisted_alarm', '持續告警'), ('reasons', '原因')])]),
    ], className='dm-section')


def register(app, *, data_dir, registry_path, models_dir):
    store = ReplayWorkspace(data_dir)

    @app.callback(Output('rv-panel', 'style'), Output('dm-source-preview', 'style'), Output('dm-import-section', 'open'), Input('dm-action', 'value'))
    def show(action):
        return panel_state(action)

    @app.callback(Output('rv-source', 'options'), Output('rv-snapshot', 'options'), Output('rv-report', 'options'),
                  Output('rv-process', 'options'), Output('rv-source', 'value'), Output('rv-snapshot', 'value'),
                  Input('dm-refresh', 'data'), Input('registry-refresh', 'data'), Input('screen', 'data'),
                  Input('dm-last-candidate', 'data'), State('rv-source', 'value'), State('rv-snapshot', 'value'))
    def catalog(_r, _rr, screen, last_candidate=None, current_source=None, current_snapshot=None, triggered=None):
        # G4 §6 B5-4：剛建好／剛比較完的候選與它的資料版本自動帶入（auto_source）；options 與 value 同一次回應。
        # triggered 是給測試直接傳的（Dash 不會傳）；不在 callback 裡（test_storage_ui）→ 空集合、不帶入。
        if screen != 'data': return (no_update,) * 6
        sources = [dict(label='候選｜' + r['title'] + ' · ' + r['id'][:8], value='candidate:' + r['id']) for r in store.candidates()]
        sources += [dict(label='保留原模型｜' + r['title'] + ' · ' + r['id'][:8], value='report:' + r['id']) for r in store.reports()]
        try:
            processes = process_options(registry_path)
        except ValueError:  # 登錄損壞：不整頁錯誤，選項明講（P0-3）
            processes = [dict(label='模型資料無法讀取', value='', disabled=True)]
        snapshots = choices(store.snapshots())
        picked = auto_source(last_candidate, wb.triggered_props() if triggered is None else set(triggered),
                             [o['value'] for o in sources], [o['value'] for o in snapshots], current_source, current_snapshot)
        return (sources, snapshots, choices(store.validations()), processes, *picked)

    @app.callback(Output('rv-contract', 'children'), Output('rv-map', 'data'), Output('rv-map', 'dropdown'),
                  Output('rv-start', 'value'), Output('rv-end', 'value'), Output('rv-range-note', 'children'),
                  Input('rv-source', 'value'), Input('rv-snapshot', 'value'))
    def setup(source, snapshot):
        if not source or not snapshot: return '', [], {}, None, None, ''
        try:
            artifacts, d, candidate = store.source(source); rec, frame = store.read_snapshot(snapshot)
            frame = frame[frame.machine_id == d['machine']]
            if frame.empty: raise ValueError(f"這份資料沒有模型所屬機台 {d['machine']}。")
            # 2026-10 P0-10：依時間判斷（不看是不是同一份快照）；涵蓋訓練段時從訓練段之後開始到最後一筆
            start, end, note = default_range(frame, candidate)
            columns = rec['mapping']['features']
            rows = [dict(model=c, source=d['feature_map'][c] if d['feature_map'][c] in columns else None, unit=d['model_units'][c]) for c in artifacts['reference']['x_columns']]
            return wb.notice('沿用已確認的模型契約', f"機台 {d['machine']} · 產品 {d['product']} · 每 {d['sample_seconds']} 秒 · 起算 {d['anchor']}"), rows, \
                {'source': {'options': [dict(label=c, value=c) for c in columns]}}, start, end, html.P(note, className='pg-help')
        except Exception as exc: return wb.notice('請調整資料或模型', str(exc), 'unknown'), [], {}, None, None, ''

    @app.callback(Output('rv-time-readout', 'children'), Input('rv-start', 'value'), Input('rv-end', 'value'))
    def time_hint(start, end):
        """驗證範圍輸入框的台灣時間對照（P0 收尾：輸入欄是 UTC，不讓人自己換算 8 小時）。"""
        if not start and not end:
            return ''
        return html.P(f"換算成台灣時間：{wb.shown_time(start) or '（未填）'} ～ {wb.shown_time(end) or '（未填）'}。"
                      '輸入欄結尾 +00:00 表示 UTC（比台灣時間少 8 小時）；也可以直接輸入台灣時間並寫上 +08:00。',
                      className='pg-help')

    @app.callback(Output('rv-v-confirm', 'value'), Input('rv-source', 'value'), Input('rv-snapshot', 'value'),
                  Input('rv-start', 'value'), Input('rv-end', 'value'), Input('rv-map', 'data'), prevent_initial_call=True)
    def changed_contract(*_): return []

    @app.callback(Output('rv-validate-message', 'children'), Output('rv-report', 'options', allow_duplicate=True),
        Output('rv-report', 'value'), Output('dm-refresh', 'data', allow_duplicate=True), Input('rv-validate', 'n_clicks'),
        State('rv-source', 'value'), State('rv-snapshot', 'value'), State('rv-start', 'value'), State('rv-end', 'value'),
        State('rv-map', 'data'), State('rv-v-actor', 'value'), State('rv-v-note', 'value'), State('rv-v-confirm', 'value'),
        prevent_initial_call=True, running=wb.busy_controls('validation'))
    def validate(_n, source, snapshot, start, end, rows, actor, note, confirmed):
        try:
            r = store.validate(dict(source=source, snapshot_id=snapshot, start=start, end=end,
                feature_map={r['model']: r['source'] for r in rows or []}, actor=actor, note=note, confirmed='yes' in (confirmed or [])),
                registry_path=registry_path, models_dir=models_dir)
            return wb.notice('驗證報告已保存', '請往下查看結果，再決定是否套用到首頁。'), choices(store.validations()), r['id'], uuid4().hex
        except Exception as exc: return wb.notice('尚未完成驗證', str(exc), 'unknown'), no_update, no_update, uuid4().hex

    @app.callback(Output('rv-report-body', 'children'), Output('rv-role', 'options'), Output('rv-role', 'value'),
                  Output('rv-process', 'value', allow_duplicate=True), Output('rv-window', 'options'), Output('rv-window', 'value'),
                  Input('rv-report', 'value'), prevent_initial_call=True)
    def display(identity):
        if not identity: return '', [], 'reference', no_update, [], None
        try:
            r = store.validation(identity)
            roles = [dict(label='保留原模型，使用這份資料' if k == 'reference' else '使用候選模型與這份資料', value=k) for k in r['results']]
            windows = [dict(label=f"{'原模型' if role == 'reference' else '候選'} · {wb.shown_time(p['timestamp']) or f'第 {i + 1} 窗'}",
                            value=f'{role}:{i}')
                for role, result in r['results'].items() for i, p in enumerate(result['points'])]
            role = 'candidate' if 'candidate' in r['results'] else 'reference'  # 預設用剛驗證的候選（P0-10）
            return report_view(r), roles, role, r['process_id'], windows, None
        except Exception as exc: return wb.notice('報告無法讀取', str(exc), 'unknown'), [], 'reference', no_update, [], None

    @app.callback(Output('rv-window-body', 'children'), Input('rv-window', 'value'), Input('rv-report', 'value'))
    def window_detail(value, identity):
        if not value or not identity: return ''
        try:
            r = store.validation(identity); role, number = value.split(':'); point = r['results'][role]['points'][int(number)]
            _, frame = store.read_snapshot(r['snapshot_id'])
            # W1b §3.9：先篩報告的機台，不同機台的檔原檔列號相同時照樣畫得出來；同一台機台的多檔合併版原檔列號會重複，對不上就明講、不猜
            frame = frame[frame.machine_id == r['declaration']['machine']]
            block = frame[frame.source_row.isin(point['source_rows'])]
            if len(block) != len(point['source_rows']):
                raise ValueError('這個視窗的原檔列號在這份資料版本裡對不到唯一的列（可能是由多個檔合併的資料版本），無法畫出；請看上方的報告。')
            fig = go.Figure()
            for c, source in r['declaration']['feature_map'].items():
                fig.add_trace(go.Scatter(x=block.timestamp, y=block[source], name=f"{c} ({r['declaration']['model_units'][c]})"))
            fig.update_layout(height=300, margin=dict(l=40, r=10, t=35, b=45), xaxis=dict(nticks=4, title=axis_time_title(block.timestamp)),
                              legend=dict(orientation='h'))
            verdict = '持續告警，請核對製程' if point['persisted_alarm'] else '原始觸發，尚未達持續告警條件' if point.get('raw_alarm') else '本窗未觸發；產品品質仍未判定' if point.get('raw_alarm') is False else '本窗無法判讀'
            return html.Div([wb.notice(verdict, f"資料時間 {wb.shown_time(point['timestamp'])} 至 {wb.shown_time(point['end_timestamp'])}"
                                                f" · 健康度 {wb.hi3(point['health_index'])}"),
                dcc.Graph(figure=fig, responsive=True, config=wb.GRAPH_CONFIG),
                html.Details([html.Summary('工程明細：各層分數、原檔列號與旗標'),
                    html.Pre(json.dumps(point, ensure_ascii=False, indent=2), style={'whiteSpace': 'pre-wrap'})])])
        except Exception as exc: return wb.notice('無法顯示視窗', str(exc), 'unknown')

    @app.callback(Output('rv-current', 'children'), Output('rv-history', 'options'), Input('rv-process', 'value'), Input('registry-refresh', 'data'))
    def current(pid, _refresh):
        if not pid: return '', []
        try:
            history = store.history(registry_path, pid)
            head = store.head(registry_path, pid)
            head_id = (head or {}).get('binding_id')
            options = history_options(history, head_id)
            if not head: return wb.notice('目前沿用原登錄版本', '首次套用前，預覽會封存原模型與完整回播結果供回退。'), options
            try:
                view = store.current(registry_path, pid); b = view['binding']
                role_label = '候選模型' if b['evidence']['role'] == 'candidate' else '原模型'
                message = wb.notice(f"目前使用工作區 r{b['revision']}", f"{view['report']['title']} · {role_label} · 真實效能待驗證")
            except Exception as exc: message = wb.notice('目前版本無法讀取', f'{str(exc).rstrip("。")}。可選可用的歷史版本預覽回退。', 'unknown')
            return message, options
        except Exception as exc: return wb.notice('無法讀取版本', str(exc), 'unknown'), []

    @app.callback(Output('rv-plan', 'data'), Output('rv-preview', 'children'), Output('rv-confirm', 'value'),
        Output('rv-ack-regression', 'style'), Output('rv-ack-regression', 'value'), Output('rv-ack-regression', 'options'),
        Input('rv-prepare', 'n_clicks'), Input('rv-rollback', 'n_clicks'), State('rv-report', 'value'), State('rv-role', 'value'),
        State('rv-process', 'value'), State('rv-history', 'value'), prevent_initial_call=True, running=wb.busy_controls('version_preview'))
    def prepare(_use, _back, report, role, pid, history):
        try:
            if ctx.triggered_id == 'rv-rollback':
                if not history: raise ValueError('請先選回退版本。')
                target = store.binding(history)
                if target['process']['id'] != pid: raise ValueError('回退目標不是所選產線，請重新選擇。')
                plan = store.prepare_change(registry_path, models_dir, rollback_id=history)
            else:
                if not report: raise ValueError('請先選已保存的驗證報告。')
                if store.validation(report)['process_id'] != pid: raise ValueError('報告所屬產線不同，不能跨產線套用。')
                plan = store.prepare_change(registry_path, models_dir, validation_id=report, role=role)
            token = plan_token(plan, selection(report, role, pid, history),
                               target['revision'] if ctx.triggered_id == 'rv-rollback' else None)
            ack_style = {} if token['time_regression'] else {'display': 'none'}
            return token, preview_view(plan), [], ack_style, [], ack_options(plan)
        except Exception as exc:
            return None, wb.notice('尚未建立變更預覽', str(exc), 'unknown'), [], {'display': 'none'}, [], no_update

    @app.callback(Output('rv-plan', 'data', allow_duplicate=True), Output('rv-preview', 'children', allow_duplicate=True),
                  Output('rv-confirm', 'value', allow_duplicate=True), Output('rv-ack-regression', 'style', allow_duplicate=True),
                  Output('rv-ack-regression', 'value', allow_duplicate=True), Input('rv-report', 'value'), Input('rv-role', 'value'),
                  Input('rv-process', 'value'), Input('rv-history', 'value'), Input('registry-refresh', 'data'), prevent_initial_call=True)
    def invalidate(*_): return None, '', [], {'display': 'none'}, []

    @app.callback(Output('rv-commit', 'disabled'), Input('rv-plan', 'data'), Input('rv-confirm', 'value'), Input('rv-actor', 'value'),
                  Input('rv-note', 'value'), Input('rv-ack-regression', 'value'))
    def allow(plan, confirmation, actor, note, ack):
        return commit_button(plan, confirmation, actor, note, ack)[0]

    @app.callback(Output('rv-commit', 'children'), Output('rv-commit', 'className'),
                  Input('rv-plan', 'data'), Input('rv-actor', 'value'))
    def commit_label(plan, actor):
        """G1 §1.3：最終鈕文字跟著預覽（回退／套用＋版本）與執行人；紅色。只改文字，不碰資料。"""
        _disabled, label, cls = commit_button(plan, ['yes'], actor, 'x', ['yes'])
        return label, cls

    @app.callback(Output('rv-commit-message', 'children'), Output('registry-refresh', 'data', allow_duplicate=True),
        Output('dm-refresh', 'data', allow_duplicate=True), Input('rv-commit', 'n_clicks'), State('rv-plan', 'data'),
        State('rv-report', 'value'), State('rv-role', 'value'), State('rv-process', 'value'), State('rv-history', 'value'),
        State('rv-confirm', 'value'), State('rv-actor', 'value'), State('rv-note', 'value'), State('rv-ack-regression', 'value'),
        prevent_initial_call=True, running=wb.busy_controls('version_change'))
    def commit(_n, token, report, role, pid, history, confirmed, actor, note, ack=None):
        try:
            if not token or token['selection'] != selection(report, role, pid, history): raise ValueError('選項已改變，請重新預覽。')
            storage.require_writable(storage.StorageContext(models_dir, data_dir, registry_path,
                os.path.join(models_dir, 'incidents.json')), 'commit_binding', process_id=pid)  # P0-3 擋板
            approval = dict(actor=actor, note=note, confirmed='yes' in (confirmed or []))
            if token.get('time_regression'):
                approval['ack_time_regression'] = 'yes' in (ack or [])
            b = store.commit_change(token['id'], registry_path, models_dir, approval)
            return wb.notice(f"已套用工作區 r{b['revision']}", '可回首頁查看；產線趨勢、版本資訊及下載已使用同一份固定結果。'), uuid4().hex, uuid4().hex
        except Exception as exc: return wb.notice('未切換版本', str(exc), 'unknown'), no_update, uuid4().hex

    @app.callback(Output('rv-download', 'data'), Output('rv-export-message', 'children'),
                  Input('rv-export', 'n_clicks'), Input('rv-csv', 'n_clicks'),
                  Input({'type': 'rv-bound-export', 'id': ALL}, 'n_clicks'), State('rv-report', 'value'), prevent_initial_call=True)
    def export(_json, _csv, _bound, identity):
        if not ctx.triggered or not ctx.triggered[0].get('value'): return no_update, no_update
        try:
            if isinstance(ctx.triggered_id, dict):
                b = store.binding(ctx.triggered_id['id']); report, _ = store._evidence(b['evidence'])
                return dict(content=json.dumps(dict(binding=b, report=report), ensure_ascii=False, indent=2), filename=f"binding_{b['id']}.json"), f"已準備工作區 r{b['revision']} 的固定證據下載。"
            if not identity: raise ValueError('請先選已保存的驗證報告。')
            report = store.validation(identity)
            if ctx.triggered_id == 'rv-csv': return dict(content=csv_report(report), filename=f'{identity}.csv'), '已準備這份報告的 CSV 下載。'
            return dict(content=json.dumps(report, ensure_ascii=False, indent=2), filename=f'{identity}.json'), '已準備這份報告的 JSON 下載。'
        except Exception as exc: return no_update, wb.notice('無法下載', str(exc), 'unknown')

    @app.callback(Output('screen', 'data', allow_duplicate=True), Output('dm-action', 'value', allow_duplicate=True),
                  Output('rv-process', 'options', allow_duplicate=True), Output('rv-process', 'value', allow_duplicate=True),
                  Input({'type': 'ui-validation', 'pid': ALL}, 'n_clicks'), prevent_initial_call=True)
    def navigate(clicks):
        # 產線選項與值同一次送出（L4 驗證回報：只送值時，第一次進來「監控製程」是空的）；登錄讀不到時只切換模式
        if not isinstance(ctx.triggered_id, dict) or not ctx.triggered[0].get('value'): return (no_update,) * 4
        try: return 'data', 'validate', process_options(registry_path), ctx.triggered_id['pid']
        except (OSError, ValueError): return 'data', 'validate', no_update, no_update
