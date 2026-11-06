"""Offline continuous-X candidates: fixed training evidence, frozen descriptive comparison.

No connection to AssetStore or live incidents. An additive catalog table holds
sealed plan/candidate/comparison records; publication and job completion are atomic.
"""
from __future__ import annotations

from dataclasses import asdict
import io
import json
from uuid import uuid4
import warnings

import joblib
import numpy as np
import pandas as pd

from ..health import HealthIndex
from . import fwer_rule as _fwer_rule
from . import policy as _policy
from . import validity_context
from .bundle import build_bundle, load
from .data_workspace import (DataWorkspace, ISO_CLOCK, _digest, _json, _line_of, _now, score_snapshot, invalid_points,
                             quality_only, rows_text)
from .sources import StopGapConflict, segment_starts, stop_gap_conflict, stop_gap_conflict_message


def _time(value):
    if not ISO_CLOCK.fullmatch(str(value or '')):
        raise ValueError('區段時間須有完整日期、時間與時區。')
    t = pd.Timestamp(value)
    if pd.isna(t) or t.tzinfo is None:
        raise ValueError('區段時間須含時區，例如 +08:00 或 +00:00。')
    return t.tz_convert('UTC')


def _range(frame, start, end):
    left, right = _time(start), _time(end)
    if right < left:
        raise ValueError('區段結束不可早於開始。')
    block = frame[frame.timestamp.between(left, right)]
    if block.empty or block.timestamp.iloc[0] != left or block.timestamp.iloc[-1] != right:
        raise ValueError('區段起訖須對應此機台的實際資料時間，請查看曲線後調整。')
    return block


def _descriptor(frame):
    return dict(start=frame.timestamp.iloc[0].isoformat(), end=frame.timestamp.iloc[-1].isoformat(),
                rows=len(frame), source_rows=frame.source_row.astype(int).tolist())


def _invalid_training_message(training, x, columns, summary, positions=None):
    """訓練範圍含無效值時的白話訊息（2026-10 P0-11）：指名儀表、筆數、原檔列；有宣告時附上整份資料的分類；
    建議可以改從哪裡開始（範圍內最後一筆無效值的下一筆）。擋的條件不變。

    positions（P1-M4 收尾，建模精靈用）：每列在精靈第②關滑桿上的位置（這個機台的第幾筆，0 起算）。精靈沒有時間
    輸入欄，建議改用滑桿位置說，並寫明原檔列號與滑桿位置的對應；沒給（資料管理「建立候選」）時原文不變。"""
    found = invalid_points(x, training.source_row.to_numpy(), columns, columns)
    declared = (summary or {}).get('declared_invalid') or {}
    parts = []
    for column, item in found.items():
        text = f"{column} {item['rows']} 筆（原檔列 {rows_text(item)}"
        d = declared.get(column)
        if d:
            kinds = [f"代碼 {code} {n} 筆" for code, n in d['codes'].items()] + (
                [f"超出量測極限 {d['out_of_range']} 筆"] if d['out_of_range'] else [])
            text += f"；此資料版本依宣告標為無效：整份資料{'、'.join(kinds)}"
        parts.append(text + '）')
    bad_rows = np.flatnonzero(~np.isfinite(x).all(axis=1))
    last = int(bad_rows[-1])
    advice = '請改選其他範圍。'
    if positions is not None:
        pos = np.asarray(positions)[bad_rows]
        where = rows_text({'rows': int(pos.size), 'source_rows': [int(r) for r in pos[:5]], 'last_row': int(pos[-1])})
        advice = (f"對照第②關的滑桿：這些無效值在滑桿位置 {where}（滑桿位置是這個機台資料的第幾筆，從 0 起算；"
                  "原檔列號從檔案第 1 列表頭算起，兩者不同）。")
        advice += (f"可把滑桿起點移到 {int(pos[-1]) + 1} 或之後重選，或改選其他範圍。" if last + 1 < len(training)
                   else f"可把滑桿終點移到 {int(pos[0])} 或之前重選，或改選其他範圍。")
    elif last + 1 < len(training):
        t = training.timestamp.iloc[last + 1]
        advice = (f"可改從 {t.tz_convert('Asia/Taipei').strftime('%Y-%m-%d %H:%M')}（台灣時間）開始（輸入欄填 {t.isoformat()}）"
                  '，或改選其他範圍。')
    return f"訓練範圍內有儀表無效值：{'、'.join(parts)}。系統不補值，也不刪列拼接。{advice}"


def training_problems(training, *, product, cadence, columns, summary, minimum, positions=None):
    """正常基準段（訓練範圍）的規則（2026-10 P1-7，監控設計 D-9：全系統一套）：資料管理「建立候選」與建模精靈的
    自家資料共用。從 ``prepare`` 原樣搬出，訊息逐字不變、檢查順序不變（TF-2 (f) 起「沒有變異」寫出參數名，其餘逐字不變）；回傳全部不符的原因（空＝可以用），
    ``prepare`` 只拋第一條（行為與搬出前相同）。

    training＝選段的列（需有 timestamp、source_row、grade_label、mode、campaign_id 與 columns）；minimum＝最少列數
    （候選＝max(3W, 每維最少樣本×p, 30)；精靈前後各半時是它的 2 倍）。整個選段都檢查（不是只有前半）。
    positions＝每列在建模精靈滑桿上的位置（只有精靈傳；無效值的建議改用滑桿位置說，見 _invalid_training_message）。"""
    problems = []
    if len(training) < minimum:
        problems.append(f'訓練資料不足：至少 {minimum} 列，目前 {len(training)} 列。這是可運算起點，非上線驗收標準。')
    if not training.grade_label.eq(product).all() or not training['mode'].eq('steady').all():
        problems.append('訓練範圍含其他產品或非穩態資料；不可刪除中間列後拼接訓練。')
    if training.campaign_id.nunique() != 1 or not np.allclose(training.timestamp.diff().dt.total_seconds().iloc[1:], cadence, rtol=0, atol=1e-6):
        problems.append('訓練須為同一生產段、固定取樣間隔的連續資料；不可跨缺口或 campaign。')
    x = training[list(columns)].to_numpy(dtype=float)
    if not np.isfinite(x).all():  # 2026-10 P0-11：條件不變，訊息指名儀表、原檔列與可改用的起點
        problems.append(_invalid_training_message(training, x, list(columns), summary, positions))
    flat = [c for c, r in zip(columns, np.ptp(x, axis=0)) if r == 0]  # 條件與搬出前相同（ptp == 0）
    if flat:  # TF-2 (f)：寫出是哪幾個參數（真實資料常夾雜設定值、開關狀態）
        problems.append(f'訓練參數沒有變異：{"、".join(flat)} 在這段從頭到尾同一個值。請確認感測器或改選資料範圍；'
                        '這種參數若本來就不會動（例如設定值、開關狀態），建模時不要選它（建模精靈第①關取消勾選）。')
    return problems


def _calibration(model, messages=()):
    enabled = bool(getattr(model, 'compute_fwer', True))
    return dict(enabled=enabled, split=getattr(model.health, '_fwer_split_', None) if enabled else None,
                block=getattr(model.health, '_fwer_l2_block_', None) if enabled else None,
                warnings=list(dict.fromkeys(messages)),
                fwer_rule=getattr(model, 'fwer_rule', None),  # 2026-10 3b：D1 判定（舊模型沒有 → None）
                policy=getattr(model, 'policy_snapshot', None))  # 建模當下的設定快照（含修改人／時間；Q3 標示用）


# 窗無法逐一配對的設定（不同就拒絕合併）；加強檢查（compute_fwer）不同時放行並標示（2026-10 3b，使用者裁決）
_SETTING_NAMES = {'window': '每段筆數 window', 'step': '步長 step', 'persistence_k': '持續告警段數 persistence_k',
                  'sample_seconds': '取樣間隔 sample_seconds', 'anchor': '格線起算時間 anchor',
                  'stop_gap_minutes': '停機門檻 stop_gap_minutes'}


def settings_diff(results, *, message):
    """兩版評分設定的差異（compare／validate 共用）。

    只有加強檢查（``compute_fwer``）不同時不拒絕：候選依自己的訓練段長度套 D1 規則，與原模型不同是預期內的（使用者
    裁決；與 codex §10.2「沿用原模型設定」衝突，依裁決擇此）。回傳 ``{"compute_fwer": {角色: 值}}`` 供報告醒目標示；
    相同時回 ``{}``。其他設定（窗長、步長、持續 k、取樣、格線起算時間、停機門檻…）不同時，窗無法逐一配對、
    合併結果是錯的 → ValueError。``window_source`` 只是來源標記（舊模型沒有明確窗長），不比較。
    """
    ignore = {'window_source', 'compute_fwer', 'stop_gap_source'}  # P1-0：來源不同、數值相同不算差異（只比數值）
    items = list(results.items())
    diff = {}
    for _, result in items[1:]:
        base, other = items[0][1]['settings'], result['settings']
        bad = [k for k in sorted((set(base) | set(other)) - ignore) if base.get(k) != other.get(k)]
        if bad:
            detail = '、'.join(f"{_SETTING_NAMES.get(k, k)}：{base.get(k)} vs {other.get(k)}" for k in bad)
            raise ValueError(f'{message}（{detail}）；兩版的時段無法逐一配對，拒絕合併結果。')
        if bool(base.get('compute_fwer')) != bool(other.get('compute_fwer')):
            diff = {'compute_fwer': {name: bool(r['settings'].get('compute_fwer')) for name, r in items}}
    return diff


def _summary(old, new):
    def keyed(result):
        return {(p['timestamp'], p['end_timestamp'], tuple(p['source_rows'])): p for p in result['points']}
    a, b = keyed(old), keyed(new)
    matched = a.keys() & b.keys()
    # A known base alarm with failed FWER is still an alarm, but it is not a
    # fully comparable observation of the configured decision chain.
    valid = sorted(k for k in matched if all(d[k]['raw_alarm'] is not None and
                   'fwer_unavailable' not in d[k]['reasons'] for d in (a, b)))
    stats = {}
    for name, points in [('reference', a), ('candidate', b)]:
        raw = sum(bool(points[k]['raw_alarm']) for k in valid)
        stats[name] = dict(raw_alarm_windows=raw, raw_alarm_rate=raw / len(valid) if valid else None,
                          persisted_alarm_windows=sum(bool(points[k]['persisted_alarm']) for k in valid))
    return dict(common_valid_windows=len(valid), matched_windows=len(matched),
                unmatched_windows=len(a.keys() ^ b.keys()), unavailable_or_degraded_windows=len(matched) - len(valid),
                different_decisions=sum(a[k]['raw_alarm'] != b[k]['raw_alarm'] for k in valid), **stats)


class CandidateWorkspace(DataWorkspace):
    def __init__(self, root):
        super().__init__(root)
        with self._connect() as con:
            con.execute('CREATE TABLE IF NOT EXISTS candidate_records '
                        '(kind TEXT NOT NULL, id TEXT PRIMARY KEY, body TEXT NOT NULL)')

    def _records(self, kind):
        with self._connect() as con:
            return [json.loads(r['body']) for r in con.execute(
                'SELECT body FROM candidate_records WHERE kind=? ORDER BY rowid DESC', (kind,))]

    def _record(self, kind, identity):
        with self._connect() as con:
            row = con.execute('SELECT body FROM candidate_records WHERE kind=? AND id=?', (kind, identity)).fetchone()
        if not row:
            raise ValueError('找不到已保存的候選紀錄，請重新選擇。')
        record = json.loads(self._bytes(json.loads(row['body'])))
        if record.get('schema_version') != 1:
            raise ValueError('候選紀錄格式不支援。')
        return record

    def _publish(self, kind, record, request_id=None):
        path, digest = self._seal(_json(record).encode(), '.json')
        index = dict(id=record['id'], title=record['title'], created_at=record['created_at'],
                     snapshot_id=record['snapshot_id'], path=path, sha256=digest)
        with self._connect() as con:
            con.execute('INSERT INTO candidate_records VALUES (?,?,?)', (kind, record['id'], _json(index)))
            if request_id:
                con.execute('UPDATE jobs SET status=?,updated_at=?,result_id=? WHERE id=?',
                            ('complete', _now(), record['id'], request_id))
        return record

    def _begin(self, inputs, request_id, kind):
        digest = _digest(_json(inputs).encode())
        with self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT * FROM jobs WHERE id=?', (request_id,)).fetchone()
            if row:
                if row['input_digest'] != digest:
                    raise ValueError('同一請求的內容已變更，請使用新請求。')
                if row['status'] == 'complete':
                    return self._record(kind, row['result_id'])
                raise ValueError('此請求未完成或已失敗；請查看執行紀錄，重試須建立新請求。')
            con.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)',
                        (request_id, digest, 'running', _now(), _now(), None, None, _json(inputs)))
        return None

    def _failed(self, request_id, exc):
        with self._connect() as con:
            con.execute('UPDATE jobs SET status=?,updated_at=?,error=? WHERE id=?', ('failed', _now(), str(exc), request_id))

    def candidates(self):
        return self._records('candidate')

    def candidate(self, identity):
        return self._record('candidate', identity)

    def comparisons(self):
        return self._records('comparison')

    def comparison(self, identity):
        return self._record('comparison', identity)

    def plan(self, identity):
        return self._record('plan', identity)

    def _model(self, artifact):
        self._bytes(artifact)
        return load(str(self.root / artifact['path']))

    def context(self, report_id, snapshot_id):
        # D2（W1b §3.3）：先讀紀錄就擋、不讀整份資料，也排在查報告之前：面板選了合併版時還沒有報告，先查報告只會寫「找不到保存資料」，聽起來像資料不見了
        # （V2 建議修 3）。留著是讓「合併的資料版本這一版不進連續監控」這條規則在每個入口都一樣。退版期間舊程式做的報告另由下鑽的列數核對保證不默默錯
        try:
            why = quality_only(self._get('snapshots', snapshot_id))
        except ValueError:  # 沒有這份資料版本：照舊由下面核對報告時說（要用同一資料版本的報告）
            why = None
        if why:
            raise ValueError(why)
        report = self.report(report_id)
        if report['snapshot']['id'] != snapshot_id:
            raise ValueError('必須使用同一資料版本的原模型檢查報告，請重新選擇。')
        rec, frame = self.read_snapshot(snapshot_id)
        if rec != report['snapshot']:
            raise ValueError('資料版本與已保存報告不一致。')
        model = self._model(report['model'])
        # Contract is already checked by M1; repeat structural checks without fitting.
        d = report['declaration']
        if set(d['feature_map']) != set(model.x_columns) or rec['mapping']['sample_seconds'] != d['sample_seconds']:
            raise ValueError('資料與模型的參數／取樣契約不一致。')
        columns = [d['feature_map'][c] for c in model.x_columns]
        if len(set(columns)) != len(columns) or any(c not in rec['mapping']['features'] for c in columns):
            raise ValueError('模型參數映射不完整。')
        if any(d['model_units'][c] != rec['mapping']['units'][d['feature_map'][c]] for c in model.x_columns):
            raise ValueError('資料與模型單位不一致。')
        return report, rec, frame[frame.machine_id == d['machine']].copy(), model

    def suggest(self, report_id, snapshot_id):
        """A time split suggestion, never an automatic stable/qualified decision.

        2026-10（使用者裁決 3）：分段改用與時間線／資料管理相同的停機規則（缺口 ≥ 停機門檻才分段）。
        訓練資料仍須固定取樣、不跨任何缺口（prepare 照舊把關），所以訓練起點取段內「沒有掉筆」的連續處。
        """
        report, _, frame, model = self.context(report_id, snapshot_id)
        d = report['declaration']; cadence = d['sample_seconds']
        w = getattr(model, 'window', None) or model.config.drift_window
        ref = report['model']
        stop = self.stop_gap_for(_line_of(ref))  # P1-0：原模型所屬那條線的停機門檻
        stop_gap = stop['value']
        if stop_gap_conflict(frame, stop_gap_minutes=stop_gap, sample_seconds=cadence) is not None:
            # 不是資料太短，是門檻不大於取樣間隔；帶線與建議值，畫面放「設定這條線的停機門檻」按鈕
            raise StopGapConflict(stop_gap_conflict_message(cadence, stop_gap, source=stop['source'],
                                                            line_name=ref.get('display_name')),
                                  sample_seconds=cadence, stop_gap_minutes=stop_gap, source=stop['source'],
                                  line_name=ref.get('display_name'), pid=ref.get('process_id'))
        breaks = pd.Series(segment_starts(frame, stop_gap_minutes=stop_gap, sample_seconds=cadence),
                           index=frame.index).gt(0)
        minimum = max(3 * w, model.config.min_samples_per_dim * len(model.x_columns), 30)
        columns = [d['feature_map'][c] for c in model.x_columns]
        for _, segment in frame.groupby(breaks.cumsum(), sort=False):
            if segment.grade_label.iloc[0] != d['product'] or segment['mode'].iloc[0] != 'steady':
                continue
            strict = (segment.timestamp.diff().dt.total_seconds() - cadence).abs().gt(1e-6).to_numpy()
            # 2026-10 P0-11：含無效值（NaN）的列視為斷點，建議的訓練範圍拿去預覽一定能過
            invalid = ~np.isfinite(segment[columns].to_numpy(dtype=float)).all(axis=1)
            starts = sorted({0, *(int(i) for i in np.flatnonzero(strict)), *(int(i) + 1 for i in np.flatnonzero(invalid))})
            for first in starts:
                group = segment.iloc[first:]
                n = max(minimum, int(len(group) * .6))
                if len(group) >= n + 2 * w and not strict[first + 1:first + n].any() and not invalid[first:first + n].any():
                    return dict(report_id=report_id, snapshot_id=snapshot_id, train_start=group.timestamp.iloc[0].isoformat(),
                                train_end=group.timestamp.iloc[n - 1].isoformat(), compare_start=group.timestamp.iloc[n + w].isoformat(),
                                compare_end=group.timestamp.iloc[-1].isoformat())
        raise ValueError(f'沒有足夠長的連續穩態段可提供建議。訓練至少 {minimum} 列，另留 {w} 列間隔與比較資料；可手動指定起訖。')

    def prepare(self, inputs):
        report, rec, frame, model = self.context(inputs.get('report_id'), inputs.get('snapshot_id'))
        d = report['declaration']; cadence = d['sample_seconds']
        w = getattr(model, 'window', None) or model.config.drift_window
        training = _range(frame, inputs.get('train_start'), inputs.get('train_end'))
        comparison = _range(frame, inputs.get('compare_start'), inputs.get('compare_end'))
        if (comparison.timestamp.iloc[0] - training.timestamp.iloc[-1]).total_seconds() < (w + 1) * cadence - 1e-6:
            raise ValueError(f'比較資料須較晚，且與訓練段之間至少留 {w} 個採樣間隔的空白資料。此間隔不保證統計獨立。')
        minimum = max(3 * w, model.config.min_samples_per_dim * len(model.x_columns), 30)
        columns = [d['feature_map'][c] for c in model.x_columns]
        # 2026-10 P1-7：規則抽成 training_problems（建模精靈的自家資料共用）；只拋第一條，與搬出前相同
        problems = training_problems(training, product=d['product'], cadence=cadence, columns=columns,
                                     summary=rec.get('summary'), minimum=minimum)
        if problems:
            raise ValueError(problems[0])
        # M1 used the identical frozen contract and anchor. Reuse only coverage,
        # never its outcomes to choose training rows or certify them as golden.
        coverage = [p for p in report['result']['points'] if _time(p['timestamp']) >= comparison.timestamp.iloc[0]
                    and _time(p['end_timestamp']) <= comparison.timestamp.iloc[-1]]
        if not coverage:
            raise ValueError('比較區段不足一個完整、同產品穩態視窗；請延長或調整起訖。')
        plan = dict(id=uuid4().hex, schema_version=1, created_at=_now(), title=rec['title'], snapshot_id=rec['id'],
            inputs=inputs, input_digest=_digest(_json(inputs).encode()), snapshot=rec, reference=report['model'],
            reference_report_id=report['id'], declaration=d, config=asdict(model.config),
            settings=report['result']['settings'], training=_descriptor(training), comparison=_descriptor(comparison),
            # 3b：候選依自己的訓練段長度套 D1；預覽先給被動提示（資料前後相依時會不會開）。settings 仍是原模型的設定。
            fwer_forecast=_fwer_rule.forecast(len(training), w, half=False, min_cal_windows=_fwer_rule.settings_from_policy(
                _policy.snapshot(self.root, line=_line_of(report['model'])))['min_cal_windows']),
            comparison_complete_windows=len(coverage), gap_seconds=(comparison.timestamp.iloc[0] - training.timestamp.iloc[-1]).total_seconds(),
            limitations='人工確認穩態與合格依據；時間間隔不保證獨立。舊模型訓練來源未知，結果僅供描述比較。')
        return self._publish('plan', plan)

    def build_candidate(self, plan_id, current_inputs, approval, *, title='', request_id=None):
        plan = self.plan(plan_id)
        if plan['input_digest'] != _digest(_json(current_inputs).encode()):
            raise ValueError('資料或範圍已改變，請重新預覽後確認。')
        if approval.get('stable') is not True or approval.get('qualified') is not True or not str(approval.get('actor') or '').strip() or not str(approval.get('note') or '').strip():
            raise ValueError('請分別確認穩態及產品合格，填寫核對人與實際依據。')
        title = str(title or plan['title'] + ' 候選').strip()[:100]
        request_id = request_id or uuid4().hex
        prior = self._begin(dict(operation='candidate_fit', plan_id=plan_id, input_digest=plan['input_digest'],
                                 approval=approval, title=title), request_id, 'candidate')
        if prior: return prior
        try:
            rec, frame = self.read_snapshot(plan['snapshot_id'])
            if rec != plan['snapshot']: raise ValueError('資料版本已改變。')
            reference = self._model(plan['reference'])
            d = plan['declaration']; selected = frame[frame.machine_id == d['machine']]
            training = _range(selected, plan['training']['start'], plan['training']['end'])
            if _descriptor(training) != plan['training']: raise ValueError('訓練列與預覽不符。')
            x = training[[d['feature_map'][c] for c in reference.x_columns]].to_numpy(dtype=float)
            # 設定檔損壞 → PolicyUnreadable，擋下（不改用預設值硬建）；P1-0：快照記原模型所屬那條線的實際值與來源
            snap = _policy.snapshot(self.root, line=_line_of(plan['reference']))
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter('always')
                health = HealthIndex(reference.config).fit(x)
                w = plan['settings']['window']
                # 2026-10 3b（使用者裁決）：加強檢查依候選自己的訓練段長度套 D1 規則，不沿用原模型的設定
                # （plan['settings'] 仍記原模型的設定，只供顯示）。與 codex §10.2「沿用原模型」衝突，依裁決擇此。
                rule, health = _fwer_rule.decide(health, w, **_fwer_rule.settings_from_policy(snap))
                fw = bool(rule['enabled'])
                probe = health.score(x[:w], compute_fwer=fw)
                if fw and (probe['pvalues'] is None or not all(np.isfinite(v) for v in probe['pvalues'].values())):
                    raise ValueError('候選 FWER 校準無法完成，未發布候選；請檢查訓練資料與樣本數。')
                if not np.isfinite(probe['health_index']) or not all(np.isfinite(v) for v in probe['subscores'].values()):
                    raise ValueError('候選模型無法產生有限分數，未發布候選。')
                bundle = build_bundle(d['product'], health, reference.x_columns, golden=x, created_at=_now(), window=w, compute_fwer=fw)
                bundle.training_rows = plan['training']['source_rows']
                bundle.fwer_rule, bundle.policy_snapshot = rule, snap
                content = io.BytesIO(); joblib.dump(bundle, content)
            path, digest = self._seal(content.getvalue(), '.joblib')
            artifact = dict(path=path, sha256=digest, bundle_id=bundle.model_id, versions=bundle.versions, x_columns=list(bundle.x_columns))
            self._model(artifact)  # No selectable candidate before checksum + fingerprint replay succeeds.
            calibration = _calibration(bundle, rule['warnings'] + [str(w.message) for w in caught])
            calibration['policy'] = snap
            record = dict(id=uuid4().hex, schema_version=1, created_at=_now(), title=title, snapshot_id=plan['snapshot_id'],
                request_id=request_id, status='candidate', plan=plan, approval=approval, artifact=artifact, calibration=calibration,
                limitations='連續 X 候選；僅完成建模與數值重放。未通過上線驗收，未啟用；Y、Ŷ、G1/G2/G3 未評。')
            return self._publish('candidate', record, request_id)
        except Exception as exc:
            self._failed(request_id, exc)
            raise

    def compare(self, candidate_id, *, request_id=None):
        candidate = self.candidate(candidate_id); plan = candidate['plan']
        request_id = request_id or uuid4().hex
        prior = self._begin(dict(operation='candidate_compare', candidate_id=candidate_id,
                                 candidate_sha256=candidate['artifact']['sha256'], reference_sha256=plan['reference']['sha256']),
                            request_id, 'comparison')
        if prior: return prior
        try:
            rec, frame = self.read_snapshot(plan['snapshot_id'])
            if rec != plan['snapshot']: raise ValueError('比較資料版本不符。')
            d = plan['declaration']; frame = frame[frame.machine_id == d['machine']]
            block = _range(frame, plan['comparison']['start'], plan['comparison']['end'])
            if _descriptor(block) != plan['comparison']: raise ValueError('比較列與預覽不符。')
            reference = self._model(plan['reference']); model = self._model(candidate['artifact'])
            results, calibration = {}, {}
            ref = plan['reference']
            stop = self.stop_gap_for(_line_of(ref))  # 兩個模型用同一個停機門檻（原模型所屬那條線的值；P1-0）
            vctx = validity_context.context(self.root, _line_of(ref))  # A7：卡值檢查（兩個模型各用自己的門檻）
            for name, bundle in [('reference', reference), ('candidate', model)]:
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter('always')
                    results[name] = score_snapshot(bundle, block, rec['mapping'], d, stop_gap_minutes=stop['value'],
                                                   stop_gap_source=stop['source'], line_name=ref.get('display_name'),
                                                   pid=ref.get('process_id'), validity=vctx, history=frame)
                messages = [str(w.message) for w in caught]
                if name == 'candidate': messages += candidate['calibration']['warnings']
                calibration[name] = _calibration(bundle, messages)
            old, new = results['reference'], results['candidate']
            # window_source differs for legacy bundles with no explicit window; other numerical settings must be
            # identical. 2026-10 3b: a different FWER decision is expected (D1 on the candidate's own length).
            diff = settings_diff(results, message='新舊模型比較設定不同')
            report = dict(id=uuid4().hex, schema_version=1, created_at=_now(), title=candidate['title'],
                snapshot_id=plan['snapshot_id'], request_id=request_id, candidate=candidate, settings_diff=diff,
                reference_result=old, candidate_result=new, calibration=calibration, summary=_summary(old, new), ground_truth='unknown',
                independence='unconfirmed_legacy_training_unknown',
                limitations='描述比較，非上線驗收。觸發少不代表較好；舊模型訓練來源未知，不能證明比較資料獨立。Y 品質與 Ŷ 未評。')
            return self._publish('comparison', report, request_id)
        except Exception as exc:
            self._failed(request_id, exc)
            raise
