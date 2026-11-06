"""Frozen offline evidence and transactional display bindings; never plant deployment.

The legacy registry remains untouched. A head selects immutable evidence for one
registry namespace and process incarnation. Reading evidence never fits or scores.
"""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4
import warnings
from contextlib import contextmanager

import numpy as np
import pandas as pd

from . import policy as _policy
from . import validity, validity_context
from .activation import PERFORMANCE_UNVERIFIED, is_unverified
from .candidate_workspace import CandidateWorkspace, _range, _descriptor, _summary, _calibration, settings_diff
from .data_workspace import _digest, _json, _now, quality_only, score_snapshot, read_model_catalog
from .data_workspace import interrupted_alarms, rows_text  # interrupted_alarms：2026-10 P0-11 移到 data_workspace 共用

# 資料管理「套用」不是監控設定裡的現役模型，也沒有通過上線驗收（第三步 Q2 裁決）：首頁與確認框一律這樣標示
# （P1-M4b：「效能未驗證」與啟用為現役（效能未驗證）的模型同一個詞，見 activation.PERFORMANCE_UNVERIFIED）
OFFLINE_UNVERIFIED = f'離線回播・{PERFORMANCE_UNVERIFIED}'
# P0 收尾：回退到 r0（首次切換前封存的原登錄模型與評分結果）時的標示；它不是一份沒驗證過的新資料
BASELINE_REPLAY = '原登錄版本快照・離線回播'


def evidence_label(evidence, report):
    """套用版本的標示（首頁、產線頁、套用預覽、自動監控開的待辦共用同一個來源；P1-M4b）。

    工作區驗證報告 → ``OFFLINE_UNVERIFIED``；r0（原登錄版本快照）→ ``BASELINE_REPLAY``，但封存的原登錄模型本身是
    啟用為現役（效能未驗證）（``activation_mode``）時加上「・效能未驗證」——否則套用再回退一次，標示就不見了。"""
    if (evidence or {}).get('kind') != 'baseline':
        return OFFLINE_UNVERIFIED
    reference = ((report or {}).get('artifacts') or {}).get('reference') or {}
    if is_unverified(reference):
        return f'{BASELINE_REPLAY}・{PERFORMANCE_UNVERIFIED}'
    return BASELINE_REPLAY

# 無法判讀／降級時段的原因代碼 → 中文（2026-10 3d；P0-11 之後會再指名到儀表）
REASON_TEXT = {'nonfinite_input': '資料有空白或無效值', 'nonfinite_score': '分數算不出有限值',
               'fwer_unavailable': '加強檢查算不出結果', 'scoring_error': '評分時發生錯誤'}
# A7（GAP-R1.1.1.2-a）：卡值、資料來源凍結造成的排除（設計原寫「儀表卡值或已宣告故障」；a 沒有宣告，b2 時改字）
STUCK_EXCLUDED = '儀表卡值或資料來源凍結'
_KIND_TAG = {'stuck': '（卡值）', 'frozen_row': '（資料來源凍結）', 'invalid': '（無效值）'}


def _excluded_label(point):
    """一個被排除時段的白話原因（只用 REASON_TEXT 的代碼）。降級時段（有判定、加強檢查算不出結果）的 reasons 也列著
    觸發的硬閘代碼（例如 'spe'），那不是排除原因：只認 REASON_TEXT 的代碼，所以降級時段只算「加強檢查算不出結果」。"""
    if validity.quality_of(point.get('invalid_inputs'), n_columns=1) is not None:
        return [STUCK_EXCLUDED]
    codes = {str(reason).split(':', 1)[0] for reason in point['reasons']}
    return [text for code, text in REASON_TEXT.items() if code in codes] or ['無法判讀']


def reason_text(point):
    """一個時段的 reasons → 白話中文（報告、驗證視窗表、候選曲線 hover 共用；2026-10 P0-11）。

    儀表無效值造成的無法判讀（nonfinite_input 且有 invalid_inputs）→「PRES 5 筆無效值（原檔列 232–236）」；舊報告沒有
    invalid_inputs → 「資料有空白或無效值」；其他代碼照 REASON_TEXT，不認得的照原樣（例如硬閘名稱 spe）。
    """
    texts = []
    for reason in point.get('reasons') or []:
        code = str(reason).split(':', 1)[0]
        if code == 'nonfinite_input' and point.get('invalid_inputs'):
            texts.append('；'.join(_item_text(item)
                                  for item in point['invalid_inputs'].values()
                                  if not (item.get('kind') == 'frozen_row' and item is not _first_frozen(point))))
        else:
            texts.append(REASON_TEXT.get(code, str(reason)))
    return '；'.join(texts)


def _first_frozen(point):
    return next((i for i in (point.get('invalid_inputs') or {}).values() if i.get('kind') == 'frozen_row'), None)


def _item_text(item):
    """一欄的白話原因（A7：依種類；資料來源凍結整段只寫一次，由 reason_text 濾掉其他欄）。"""
    if item.get('kind') == 'stuck':
        return f"{item['source']} 卡值 {item['kinds']['stuck']} 筆（原檔列 {rows_text(item)}）"
    if item.get('kind') == 'frozen_row':
        return f"全部參數同時不動 {item['kinds']['frozen_row']} 筆（原檔列 {rows_text(item)}）"
    return f"{item['source']} {item['rows']} 筆無效值（原檔列 {rows_text(item)}）"


def _role_parts(result):
    """一個角色的被標時段（A7）：{欄: [(時段, 明細)]}、每欄後面加種類、時段鍵集合。"""
    per = {}
    for p in result['points']:
        for item in (p.get('invalid_inputs') or {}).values():
            per.setdefault(item['source'], []).append((p, item))
    parts = []
    for source, hits in per.items():
        kinds = {h.get('kind') or 'invalid' for _p, h in hits}
        tag = ''.join(_KIND_TAG[k] for k in ('stuck', 'frozen_row', 'invalid') if k in kinds)
        shown = [f"{local_time(p['timestamp'])[:16]}～{local_time(p['end_timestamp'])[11:16]}（台灣時間），原檔列 {rows_text(item)}"
                 for p, item in hits[:3]]
        more = f'…另有 {len(hits) - 3} 段' if len(hits) > 3 else ''
        parts.append(f"{source}{tag} {len(hits)} 段、共 {sum(item['rows'] for _, item in hits)} 筆（{'；'.join(shown)}{more}）")
    keys = {(p['timestamp'], source, h.get('kind') or 'invalid') for source, hits in per.items() for p, h in hits}
    windows = sum(1 for p in result['points'] if p.get('invalid_inputs'))
    return per, parts, keys, windows


def invalid_inputs_check(results):
    """驗證範圍內因儀表無效值而無法判讀的時段，指名儀表、筆數、台灣時間與原檔列（2026-10 P0-11；第四步 Q2 放寬：
    另計、不擋，橘色 warn）。沒有就回 None。兩個模型用同一份資料，所以用原模型（沒有就第一個角色）的時段。

    A7（GAP-R1.1.1.2-a）：卡值門檻每個模型不同（依各自的建模資料），有卡值或資料來源凍結時兩個角色**各自**整理、
    每欄後面標種類；兩角色的被標時段相同只寫一份。只有無效值時照舊（只看原模型、原句）。"""
    if any((item or {}).get('kind') in validity.QUALITY_KINDS for r in results.values() for p in r['points']
           for item in (p.get('invalid_inputs') or {}).values()):
        roles = [(role, _role_parts(results[role])) for role in ('reference', 'candidate') if role in results] or \
            [(role, _role_parts(r)) for role, r in results.items()]
        ref_per = roles[0][1][0]
        if not any(per for _role, (per, *_rest) in roles):
            return None
        if len(roles) == 1 or all(info[2] == roles[0][1][2] for _role, info in roles[1:]):
            body = '、'.join(roles[0][1][1])
        else:
            body = '；'.join(f"{'原模型' if role == 'reference' else '候選模型'}：{'、'.join(info[1]) or '沒有'}"
                             for role, info in roles)
        n = max(info[3] for _role, info in roles)
        return check('invalid_inputs', True,
                     f"其中 {n} 段是儀表問題造成（無效值、卡值或資料來源凍結），不算進比較，也不算健康或告警：{body}。"
                     '如果排除的時段太多，請確認儀表或改選驗證範圍。', warn=True,
                     instruments={source: len(hits) for source, hits in ref_per.items()})
    result = results.get('reference') or next(iter(results.values()))
    per = {}
    for p in result['points']:
        for item in (p.get('invalid_inputs') or {}).values():
            per.setdefault(item['source'], []).append((p, item))
    if not per:
        return None
    parts = []
    for source, hits in per.items():
        shown = [f"{local_time(p['timestamp'])[:16]}～{local_time(p['end_timestamp'])[11:16]}（台灣時間），原檔列 {rows_text(item)}"
                 for p, item in hits[:3]]
        more = f'…另有 {len(hits) - 3} 段' if len(hits) > 3 else ''
        parts.append(f"{source} {len(hits)} 段、共 {sum(item['rows'] for _, item in hits)} 筆（{'；'.join(shown)}{more}）")
    windows = sum(1 for p in result['points'] if p.get('invalid_inputs'))
    return check('invalid_inputs', True,
                 f"其中 {windows} 段是儀表無效值造成，不算進比較，也不算健康或告警：{'、'.join(parts)}。"
                 '如果排除的時段太多，請確認儀表或改選驗證範圍。', warn=True,
                 instruments={source: len(hits) for source, hits in per.items()})


def local_time(value):
    """資料時間 → 「2026-09-10 15:39（台灣時間）」（與資料管理畫面相同寫法）；沒有時區或讀不到時原樣顯示。"""
    try:
        t = pd.Timestamp(value)
        if pd.isna(t) or t.tzinfo is None:
            return str(value)
        return t.tz_convert('Asia/Taipei').strftime('%Y-%m-%d %H:%M') + '（台灣時間）'
    except (TypeError, ValueError):
        return str(value)


def first_after_training(frame, plan):
    """候選訓練段結束後 (W+1) 個取樣間隔的第一筆資料時間（與建立候選時「比較段須與訓練段隔 W 個取樣間隔」同一規則）；
    沒有就回 None。畫面的預設驗證範圍與重疊被擋時的建議開始時間共用這一個規則（2026-10 P0-10）。"""
    t1 = pd.Timestamp(plan['training']['end'])
    gap = pd.Timedelta(seconds=(int(plan['settings']['window']) + 1) * float(plan['declaration']['sample_seconds']))
    after = frame.timestamp[frame.timestamp >= t1 + gap]
    return None if after.empty else after.iloc[0]


def check(code, ok, text, *, warn=False, **detail):
    """驗證報告的一項檢查（2026-10 3d）：``{code, ok, text, warn, ...}``。ok=False 的項目讓報告不能套用；
    warn=True 只醒目標示（畫面用橘色），不擋。後續批次（例如 P0-11 的儀表無效值）用同一個函式追加項目。"""
    return dict(code=code, ok=bool(ok), text=text, warn=bool(warn), **detail)


def _min_windows_check(common, minimum, *, whose='這次'):
    """可判讀的共同時段數 ≥ max(1, 目前設定)。P0 收尾：設定為 0（不設下限）時照實寫「不設下限，至少需 1 段可比較」，
    不寫成「目前設定的最少 1 段」（與設定頁的 0 對不上）。"""
    need = max(1, int(minimum))
    if int(minimum) <= 0:
        return check('min_windows', common >= need,
                     f'可判讀的共同時段 {common} 段（目前設定不設下限，至少需 1 段可比較）。' if common >= need else
                     f'目前設定不設下限，但至少需 1 段可判讀的共同時段才能比較；{whose}只有 {common} 段。',
                     need=need, common=common)
    return check('min_windows', common >= need,
                 f'可判讀的共同時段 {common} 段，達到目前設定的最少 {need} 段。' if common >= need else
                 f'依目前設定，至少要 {need} 段可判讀的共同時段；{whose}只有 {common} 段。', need=need, common=common)


def _unreadable(point):
    """與 candidate_workspace._summary 相同的口徑：沒有判定，或加強檢查算不出結果（降級）。"""
    return point['raw_alarm'] is None or 'fwer_unavailable' in point['reasons']


def validation_checks(*, results, summary, independence, window, min_windows):
    """工程驗證的檢查清單（可擴充結構，2026-10 3d）。就緒＝全部 ok；prepare_change 列出所有未通過項目的文字。

    使用者裁決（2026-10-07 第四步 Q2「放寬」）：無法判讀（儀表無效值或其他原因）的時段另外計算、不進比較分母，
    只要可判讀的共同時段 ≥ max(1, 目前「驗收最少時段數」) 就可以套用；排除了幾段用橘色標出（warn）。
    Q3：超標被無法判讀時段打斷的次數醒目揭露（warn，不擋）。
    """
    common = summary['common_valid_windows']
    out = [_min_windows_check(common, min_windows)]
    if len(results) > 1:  # 只用原模型時沒有第二個模型可配對，不列這一項
        out.append(check('comparable', summary['unmatched_windows'] == 0,
                         '兩個模型的時段可以逐一配對。' if summary['unmatched_windows'] == 0 else
                         f"有 {summary['unmatched_windows']} 個時段無法在兩個模型之間配對，不能比較。"))
    excluded = summary['unavailable_or_degraded_windows']
    if excluded:
        keyed = [{(p['timestamp'], p['end_timestamp'], tuple(p['source_rows'])): p for p in r['points']} for r in results.values()]
        counts: dict = {}
        for key in set.intersection(*(set(k) for k in keyed)):
            bad = [points[key] for points in keyed if _unreadable(points[key])]
            if not bad:
                continue
            # 每段只算一次：同一段（兩個模型）有多種原因時合併成一項，所以加總＝排除段數
            label = '＋'.join(t for t in [*REASON_TEXT.values(), STUCK_EXCLUDED, '無法判讀']
                             if any(t in _excluded_label(p) for p in bad))
            counts[label] = counts.get(label, 0) + 1
        detail = '、'.join(f'{label} {n} 段' for label, n in sorted(counts.items(), key=lambda kv: -kv[1]))
        out.append(check('unreadable_excluded', True,
                         f'排除 {excluded} 段無法判讀的時段（不算進比較，也不算健康或告警）：{detail}'
                         '（每段只算一次；同一段有多種原因時合併列出）。'
                         f'其餘 {common} 段可判讀的共同時段照常比較。', warn=True, count=excluded, reasons=counts))
    if excluded:
        named = invalid_inputs_check(results)  # 2026-10 P0-11：指名儀表（橘色）
        if named:
            out.append(named)
    interrupted = {role: interrupted_alarms(r['points']) for role, r in results.items()}
    if any(interrupted.values()):
        n = max(interrupted.values())
        per = '、'.join(f"{'原模型' if role == 'reference' else '候選'} {k} 段" for role, k in interrupted.items())
        out.append(check('interrupted_by_unreadable', True,
                         f'有 {n} 個超標時段緊鄰無法判讀的時段，持續告警可能被打斷、其實可能持續存在（{per}）。無法判讀的'
                         '時段會把連續告警的計數歸零，這些超標是否其實持續，系統無法判斷；請查看曲線，必要時處理儀表後重新匯入。',
                         warn=True, counts=interrupted))
    if independence.get('identical_training_rows'):
        out.append(check('training_identical_rows', True,
                         f"有 {independence['identical_training_rows']} 列與候選訓練資料數值完全相同，但分布零散（最長連續 "
                         f"{independence['identical_training_run_max']} 列，少於一段 {window} 列），只標註、不擋：量化或卡值的"
                         '感測器常出現零散相同值。', warn=True))
    return out


def _last_end(result):
    """證據最後一窗的資料時間（首頁讀的就是最後一窗）；沒有時段回 None。"""
    points = (result or {}).get('points') or []
    return points[-1].get('end_timestamp') if points else None


def _aware(value):
    try:
        t = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(t) or t.tzinfo is None else t


def time_regression(current_end, new_end):
    """套用後首頁資料時間會不會倒退（2026-10 P0-10）。

    兩邊都有時區而且新的較早 → ``{comparable: True, current_end, new_end, seconds}``（commit 要明確勾選確認）；
    其中一邊沒有時間或沒有時區 → ``{comparable: False, ...}``（無法判斷會不會倒退；P0 收尾起同樣要勾選「我已自行
    核對時間」才能套用——使用者裁決：時間倒退須確認，回退同樣適用）；沒有倒退 → None。
    兩邊都沒有時間（內建資料沒有時間欄）→ None。
    """
    if current_end is None and new_end is None:
        return None
    a, b = _aware(current_end), _aware(new_end)
    if a is None or b is None:
        return dict(comparable=False, current_end=current_end, new_end=new_end)
    if b < a:
        return dict(comparable=True, current_end=current_end, new_end=new_end, seconds=float((a - b).total_seconds()))
    return None


class HeadForked(ValueError):
    """同一條線有多份互不相連的使用版本紀錄（只會出現在舊版程式搬家後重新啟用留下的資料）。"""


def _same(a, b):
    """產線身分＝製程代號＋建立時間（2026-10 P0-2）；namespace（登錄路徑）只作紀錄，不參與比對。"""
    return (isinstance(a, dict) and isinstance(b, dict) and a.get('id') == b.get('id')
            and a.get('created_at') == b.get('created_at'))


def _same_evidence(a, b):
    """兩個使用版本的內容相同＝證據的種類、編號、模型角色都相同（畫面流程定稿 G2 V1）。回退到內容相同的快照、或啟用與目前
    相同的報告＋角色，只會多一個版本號，不是真的變更。"""
    keys = ('kind', 'id', 'role')
    return (isinstance(a, dict) and isinstance(b, dict) and all(a.get(k) is not None for k in keys)
            and all(a.get(k) == b.get(k) for k in keys))


_ABSENT = object()


def _created_at(registry, pid):
    """登錄中 pid 的建立時間（含已軟刪）；pid 不在登錄回 _ABSENT；讀不到拋 ValueError（訊息含「登錄」）。"""
    try:
        data = json.loads(Path(registry).read_text(encoding='utf-8'))
        matches = [p for p in data['processes'] if p['id'] == pid]
        if not matches:
            return _ABSENT
        if len(matches) != 1: raise ValueError('製程重複')
        if not matches[0].get('created_at'): raise ValueError('缺少建立時間，無法核對製程身分')
        return matches[0]['created_at']
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f'製程登錄無法核對：{exc}') from exc


def released_heads(con):
    """已由 acknowledge 釋放的使用版本列；表只由工具建立，不存在就視為沒有。"""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='replay_head_released'").fetchone():
        return set()
    return {tuple(r) for r in con.execute('SELECT namespace, process_id, binding_id FROM replay_head_released')}


def resolve_head(rows, binding, pid, created_at, released=()):
    """決定一條線目前的使用版本（純函數；ReplayWorkspace 與 storage 共用）。

    rows：replay_heads 中 process_id=pid 的列（不分 namespace）；binding(id)→封存紀錄（讀不到拋錯）；
    created_at()→登錄中的建立時間（只在有列時才呼叫）；released：已釋放的 (namespace, pid, binding_id)。
    回傳該列 dict 或 None；身分不明、登錄讀不到、分岔一律拋 ValueError（不猜、不退回原登錄版本）。
    """
    rows = [dict(r) for r in rows if (r['namespace'], r['process_id'], r['binding_id']) not in set(released)]
    if not rows:
        return None
    ca = created_at()
    if ca is _ABSENT:
        raise ValueError(f"製程登錄裡找不到這條線（{pid}）；工作區記有它的使用版本 r{max(r['revision'] for r in rows)}。")
    candidates = []
    for row in rows:
        try:
            rec = binding(row['binding_id'])
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"使用版本紀錄無法讀取（{row['namespace']}）：{exc}") from exc
        if _same(rec.get('process'), dict(id=pid, created_at=ca)):
            candidates.append((row, rec))
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0][0]
    for row, rec in candidates:
        reached, seen, cur = set(), set(), rec
        while cur.get('previous_id') and cur['previous_id'] not in seen:
            seen.add(cur['previous_id']); reached.add(cur['previous_id'])
            try:
                cur = binding(cur['previous_id'])
            except (OSError, KeyError, TypeError, ValueError):
                break
        if all(other['binding_id'] in reached for other, _ in candidates if other is not row):
            return row
    listed = '；'.join(f"{row['namespace']} r{row['revision']}，{rec.get('created_at', '時間未知')}" for row, rec in candidates)
    raise HeadForked(f'這條線在 {len(candidates)} 個位置各有一份使用版本紀錄（{listed}），無法判斷哪一份是目前版本，'
                     f'所以暫不顯示分數。請工程師處理：先執行 verify 查看，再用 acknowledge --release-head '
                     f'"<namespace>|{pid}" --yes 指定不再使用的那一筆。')


class ReplayWorkspace(CandidateWorkspace):
    def __init__(self, root):
        super().__init__(root)
        with self._connect() as con:
            con.execute('CREATE TABLE IF NOT EXISTS replay_heads '
                        '(namespace TEXT NOT NULL, process_id TEXT NOT NULL, revision INTEGER NOT NULL, '
                        'binding_id TEXT NOT NULL, PRIMARY KEY(namespace,process_id))')

    @staticmethod
    def _namespace(registry):
        return str(Path(registry).resolve()).casefold()

    def _process(self, registry, pid):
        try:
            data = json.loads(Path(registry).read_text(encoding='utf-8'))
            matches = [p for p in data['processes'] if p['id'] == pid]
            if len(matches) != 1 or matches[0].get('deleted'):
                raise ValueError('製程不存在、重複或已移除')
            p = matches[0]
            if not p.get('created_at'): raise ValueError('缺少建立時間，無法核對製程身分')
            return dict(namespace=self._namespace(registry), id=pid, created_at=p['created_at']), p
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'製程登錄無法核對：{exc}') from exc

    def _rows(self, con, pid):
        return [dict(r) for r in con.execute('SELECT * FROM replay_heads WHERE process_id=?', (pid,))]

    def head(self, registry, pid):
        """使用版本以「製程代號＋建立時間」辨識，不看登錄路徑（2026-10 P0-2）；搬資料夾不退版。"""
        with self._connect() as con:
            rows, released = self._rows(con, pid), released_heads(con)
        return resolve_head(rows, self.binding, pid, lambda: _created_at(registry, pid), released)

    def all_head_process_ids(self):
        """所有出現過使用版本的製程代號（不分 namespace，含已釋放）；新增產線時保留不用。"""
        with self._connect() as con:
            return {r['process_id'] for r in con.execute('SELECT DISTINCT process_id FROM replay_heads')}

    def validations(self):
        return self._records('validation')

    @contextmanager
    def legacy_write_guard(self, registry, pid):
        """Serialize legacy event writes with binding commits, after expensive scoring.

        使用版本無法判斷（分岔、登錄讀不到、紀錄讀不到）時給 False：不寫舊版事件。
        """
        with self.head_write_guard(registry, pid) as head:
            yield head is None

    @contextmanager
    def head_write_guard(self, registry, pid):
        """與套用（``commit_change``）互斥的寫入區段：持有 ``BEGIN IMMEDIATE`` 期間回傳這條線目前的使用版本列
        （None＝沒有工作區版本；False＝無法判斷：分岔、登錄或紀錄讀不到）。P1-M3：自動監控依工作區報告開待辦時，
        只有使用版本仍是它評分的那一份才寫（剛被回退或換版本 → 本輪不寫，下一輪用新版本）。區段內不得用另一個連線
        寫 catalog.sqlite3（會被自己擋住）。"""
        try:
            known = _created_at(registry, pid)
        except ValueError as exc:
            known = exc
        def created_at():
            if isinstance(known, ValueError): raise known
            return known
        with self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            try:
                head = resolve_head(self._rows(con, pid), self.binding, pid, created_at, released_heads(con))
            except ValueError:
                head = False
            yield head

    def validation(self, identity):
        return self._record('validation', identity)

    def source(self, source):
        kind, identity = str(source or '').partition(':')[::2]
        if kind == 'candidate':
            candidate = self.candidate(identity); plan = candidate['plan']
            return dict(reference=plan['reference'], candidate=candidate['artifact']), plan['declaration'], candidate
        if kind == 'report':
            report = self.report(identity)
            return dict(reference=report['model']), report['declaration'], None
        raise ValueError('請先選原模型檢查報告或候選模型。')

    def _independence(self, candidate, artifacts, block, declaration, window, selected):
        """驗證段與候選訓練段的獨立性（2026-10 P0-10；只讀訓練段與驗證段，不評分）。

        時間重疊任何一列 → ValueError（建議的開始時間與畫面預設驗證範圍的起點相同，見 first_after_training；
        selected＝這份資料已選機台的全部列）；驗證段中「連續、每列都與訓練資料某列數值完全相同」的最長長度 ≥ 一段（window）
        → ValueError（多半是同一批資料重新匯入）。零散相同列只記總數、不擋：量化或卡值的感測器在長期資料中偶然出現
        零散相同列很常見，用總數擋會誤擋。
        """
        plan = candidate['plan']; _, training_frame = self.read_snapshot(plan['snapshot_id'])
        train = _range(training_frame[training_frame.machine_id == plan['declaration']['machine']],
                       plan['training']['start'], plan['training']['end'])
        columns = list(artifacts['reference']['x_columns'])

        def hashes(data, d):
            values = data[[d['feature_map'][c] for c in columns]].to_numpy(dtype='<f8')
            values[values == 0] = 0  # canonicalize signed zero
            return [_digest(row.tobytes()) for row in values]
        t0, t1 = train.timestamp.iloc[0], train.timestamp.iloc[-1]
        overlap = int(block.timestamp.between(t0, t1).sum())
        if overlap:
            after = first_after_training(selected, plan)
            advice = (f'請把開始時間設在 {local_time(after.isoformat())}或更晚（與畫面預設的開始時間相同）。'
                      if after is not None else '這份資料沒有訓練段之後的新資料，請改選較晚的資料。')
            raise ValueError(f'驗證範圍和候選的訓練資料在時間上重疊 {overlap} 列（訓練 {local_time(t0.isoformat())}～'
                             f'{local_time(t1.isoformat())}），不能拿訓練資料驗證自己。' + advice)
        train_hashes = set(hashes(train, plan['declaration']))
        same = [h in train_hashes for h in hashes(block, declaration)]
        longest = run = 0
        for s in same:
            run = run + 1 if s else 0
            longest = max(longest, run)
        if longest >= window:
            raise ValueError(f'這份資料有連續 {longest} 列與候選訓練資料數值完全相同，可能是同一批資料重新匯入，'
                             '不能當作獨立驗證。')
        identical = int(sum(same))
        return dict(status='training_overlap' if identical else 'unconfirmed', time_overlap_rows=0,
                    identical_training_rows=identical, identical_training_run_max=longest, window=window,
                    reference_training='unknown')

    def validate(self, inputs, *, registry_path, models_dir, request_id=None):
        if inputs.get('confirmed') is not True or not str(inputs.get('actor') or '').strip() or not str(inputs.get('note') or '').strip():
            raise ValueError('請核對對應、填寫核對人與依據後確認。')
        try:  # D2（W1b §3.3）：不建工作紀錄；找不到資料版本時照舊由後面的 read_snapshot 報，訊息與時機不變
            snap = self._get('snapshots', inputs.get('snapshot_id'))
        except ValueError:
            snap = None
        why = quality_only(snap) if snap else None
        if why:
            raise ValueError(why)
        request_id = request_id or uuid4().hex
        prior = self._begin(dict(operation='replay_validation', inputs=inputs, namespace=self._namespace(registry_path)), request_id, 'validation')
        if prior: return prior
        try:
            artifacts, old_declaration, candidate = self.source(inputs.get('source'))
            reference_artifact = artifacts['reference']
            identity, proc = self._process(registry_path, reference_artifact['process_id'])
            origin = reference_artifact.get('process_identity')
            if origin and origin.get('created_at') and not _same(origin, identity):
                raise ValueError('來源模型的製程身分與目前登錄不同，請重新檢查原模型。')
            entry = next((m for m in read_model_catalog(registry_path, models_dir)
                          if m['id'] == reference_artifact['id'] and m['process_id'] == identity['id']), None)
            if entry is None or _digest(Path(entry['artifact_path']).read_bytes()) != reference_artifact['sha256']:
                raise ValueError('來源模型不屬於目前登錄版本或檔案已改變，請重新檢查原模型。')
            rec, frame = self.read_snapshot(inputs.get('snapshot_id'))
            d = {**old_declaration, 'feature_map': inputs.get('feature_map'), 'actor': inputs['actor'], 'note': inputs['note']}
            selected = frame[frame.machine_id == d['machine']]
            block = _range(selected, inputs.get('start'), inputs.get('end'))
            results, calibration = {}, {}
            # 原模型所屬那條線的停機門檻（P1-0）；兩個模型同一個值
            stop = self.stop_gap_for(dict(identity, display_name=proc.get('display_name')))
            min_windows = _policy.value(self.root, 'acceptance_min_windows')  # 啟用當下判斷；損壞 → 擋下
            # A7：卡值檢查（迴圈外算一次；兩個角色各用自己的門檻：thresholds 在 score_snapshot 裡依各自的模型算）
            vctx = validity_context.context(self.root, dict(identity, display_name=proc.get('display_name')))
            models = {role: self._model(artifact) for role, artifact in artifacts.items()}
            window = int(getattr(models['reference'], 'window', None) or models['reference'].config.drift_window)
            independence = dict(status='unconfirmed', time_overlap_rows=0, identical_training_rows=0,
                                reference_training='unknown')
            if candidate:
                # 2026-10 P0-10：評分之前先查獨立性；與候選訓練段時間重疊、或連續 ≥ 一段數值完全相同 → 擋
                independence = self._independence(candidate, artifacts, block, d, window, selected)
            for role, artifact in artifacts.items():
                model = models[role]
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter('always')
                    results[role] = score_snapshot(model, block, rec['mapping'], d, stop_gap_minutes=stop['value'],
                                                   stop_gap_source=stop['source'],
                                                   line_name=proc.get('display_name'),
                                                   pid=identity['id'], validity=vctx, history=selected)
                calibration[role] = _calibration(model, [str(m.message) for m in caught])
                if role == 'candidate':
                    calibration[role]['warnings'] = list(dict.fromkeys(
                        calibration[role]['warnings'] + candidate['calibration']['warnings']))
            reference = results['reference']
            summary = _summary(reference, results.get('candidate', reference))
            # 2026-10 3b：只有加強檢查不同時放行並在報告標示（候選依自己的長度套 D1）；窗長等其他設定不同仍拒絕
            diff = settings_diff(results, message='模型的視窗與告警設定不同，不能使用同一比較口徑')
            # 2026-10 3d：就緒只由 checks 推導（可擴充）；無法判讀的時段另計、不擋（第四步 Q2 放寬）
            checks = validation_checks(results=results, summary=summary, independence=independence,
                                       window=window, min_windows=min_windows)
            ready = all(c['ok'] for c in checks)
            report = dict(id=uuid4().hex, schema_version=1, title=rec['title'] + ' · 工程驗證', created_at=_now(),
                snapshot_id=rec['id'], snapshot=rec, source=inputs['source'], candidate_id=candidate['id'] if candidate else None,
                process_id=artifacts['reference']['process_id'], process_identity=identity,
                artifacts=artifacts, declaration=d, range=_descriptor(block),
                results=results, calibration=calibration, summary=summary, technical_ready=ready, independence=independence,
                checks=checks, min_windows=int(min_windows),
                settings_diff=diff,
                performance=dict(status='unknown', fpr=None, recall=None, early_warning=None, reentry=None),
                scope='offline_replay', limitations=[
                    '工程可讀取與可運算，不代表製程效能驗收。僅支援工作區連續 X 離線回播。',
                    '無 ground truth：誤報率、召回率、早於 SPC 及正常／異常回歸辨識尚待真實資料驗證。',
                    '訓練重疊只作回歸檢查；未發現重疊也不保證獨立。舊模型訓練來源未知。',
                    f'Y 品質、即時接流、SMTP 與現場控制不在本次啟用範圍；套用後自動監控依此報告開正式待辦（標「{OFFLINE_UNVERIFIED}」）。'])
            return self._publish('validation', report, request_id)
        except Exception as exc:
            self._failed(request_id, exc); raise

    def _evidence(self, evidence):
        report = self._record(evidence['kind'], evidence['id'])
        role = evidence['role']
        if role not in report['artifacts']: raise ValueError('報告不含所選模型。')
        self._bytes(report['artifacts'][role])
        if report.get('snapshot_id'):
            rec, _ = self.read_snapshot(report['snapshot_id'])
            if rec != report['snapshot']: raise ValueError('資料版本與報告證據不一致。')
        return report, report['results'][role]

    def _capture_legacy(self, registry, models_dir, pid):
        """Only preparation scores once. Activation and rollback read sealed evidence."""
        from . import demo
        identity, p = self._process(registry, pid)
        models = read_model_catalog(registry, models_dir)
        model = next((m for m in models if m['id'] == p.get('current_model_id') and m['process_id'] == pid), None)
        if model is None:
            pending = [m for m in models if m['process_id'] == pid and m.get('is_pending')]
            if not p.get('current_model_id') and pending:  # 2026-10 第三步 3c：講真正原因（沒有現役，只有待啟用）
                raise ValueError(f"這條線還沒有啟用的現役模型（另有待啟用 v{max(m['version'] for m in pending)}），"
                                 '請先在監控設定啟用。')
            raise ValueError('原版本模型不可用，無法建立回退快照；請先修復原版本。')
        content = Path(model['artifact_path']).read_bytes()
        path, digest = self._seal(content, '.joblib')
        bundle = self._model(dict(path=path, sha256=digest))
        stop = self.stop_gap_for(dict(identity, display_name=p.get('display_name')))  # 這條線的停機門檻（P1-0）
        tl = demo.score_timeline(str(self.root / path), p['dataset'], stop_gap_minutes=stop['value'],
                                 stop_gap_source=stop['source'], line_name=p.get('display_name'),
                                 validity=validity_context.context(self.root,
                                                                   dict(identity, display_name=p.get('display_name'))))
        points = []
        for i, point in enumerate(tl.get('all_points', tl.get('points', []))):
            # 2026-10 P1-6（A1）：封存報告不判定換線回來（沒有記錄換產品或停機的原因，設計 §4.7、§8.6）→ 剔除 reentry* 欄位
            point = {k: v for k, v in point.items() if not k.startswith('reentry')}
            if point.get('invalid_inputs'):  # A7：時間線的明細 → 報告的明細形狀（欄名、原檔列；報告畫面與文字共用）
                point['invalid_inputs'] = {c: {'source': c, 'rows': int(it['rows']), 'source_rows': [int(it['first_row'])],
                                               'last_row': int(it['last_row']),
                                               **{k: it[k] for k in ('kind', 'kinds', 'since_ts', 'since_exact',
                                                                     'since_row', 'value') if k in it}}
                                           for c, it in point['invalid_inputs'].items()}
            # 2026-10 P0-8：保留時間線的段號（換產品／停機處斷開）；舊時間線沒有段號時才用 0
            points.append({**point, 'segment': point.get('segment', 0), 'timestamp': point.get('ts'),
                'end_timestamp': point.get('evaluated_at'), 'source_rows': list(range(point['start'], point['end'])),
                'region': 'unknown'})
        if not points and tl.get('stop_gap_conflict'):  # 門檻不大於取樣間隔：講明真正原因（不是停機、不是資料壞）
            raise ValueError(tl['stop_gap_conflict']['message'])
        if not points: raise ValueError('原版本沒有可封存的評分結果，無法建立回退快照。')
        artifact = {k: v for k, v in model.items() if k != 'artifact_path'}
        artifact.update(path=path, sha256=digest, x_columns=list(bundle.x_columns))
        record = dict(id=uuid4().hex, schema_version=1, created_at=_now(), title=p['dataset'] + ' · 首次切換前快照',
            snapshot_id='', source_dataset=p['dataset'], process_id=pid, artifacts=dict(reference=artifact),
            results=dict(reference=dict(points=points, settings=dict(window=tl['window'], stop_gap_minutes=tl.get('stop_gap_minutes'),
                                                                     stop_gap_source=stop['source'],
                                                                     **({'validity': {'rule': tl['validity']['rule'],
                                                                                      'multiplier': tl['validity']['multiplier']}}
                                                                        if tl.get('validity') else {})),
                persisted_alarm_windows=sum(bool(s['persisted_alarm']) for s in points))),
            scope='offline_replay', performance=dict(status='unknown'),
            limitations=['封存首次切換前的模型與完整評分結果；原資料為內建 adapter，未保存原始 X 曲線。',
                         '回退顯示此快照，不重新讀取資料源，不繼承舊版 ground-truth 判定。'])
        self._publish('baseline', record)
        return dict(kind='baseline', id=record['id'], role='reference')

    def binding(self, identity):
        return self._record('binding', identity)

    def history(self, registry, pid):
        created_at = _created_at(registry, pid)
        if created_at is _ABSENT:
            return []
        records = [self.binding(r['id']) for r in self._records('binding') if r.get('process_id', pid) == pid]
        return sorted([r for r in records if _same(r['process'], dict(id=pid, created_at=created_at))],
                      key=lambda r: r['revision'], reverse=True)

    def current(self, registry, pid):
        head = self.head(registry, pid)
        if not head:
            with self._connect() as con:
                stale = [r for r in self._rows(con, pid)
                         if (r['namespace'], r['process_id'], r['binding_id']) not in released_heads(con)]
            if stale: raise ValueError('製程身分已變更或重建；不得沿用舊綁定。')
            return None
        identity, _ = self._process(registry, pid)
        b = self.binding(head['binding_id'])
        if not _same(identity, b['process']): raise ValueError('製程身分已變更或重建；不得沿用舊綁定。')
        if b['revision'] != head['revision']: raise ValueError('使用版本索引與封存紀錄不一致。')
        report, result = self._evidence(b['evidence'])
        return dict(binding=b, report=report, result=result)

    def prepare_change(self, registry, models_dir, *, validation_id=None, role='reference', rollback_id=None):
        if bool(validation_id) == bool(rollback_id): raise ValueError('請選一份驗證報告，或一個歷史回退版本。')
        initial = None
        if rollback_id:
            target = self.binding(rollback_id); pid = target['process']['id']; evidence = target['evidence']
            action = 'rollback'
        else:
            report = self.validation(validation_id)
            self._recheck(report)
            pid = report['process_id']; evidence = dict(kind='validation', id=validation_id, role=role)
            action = 'activate'
        identity, p = self._process(registry, pid)
        report, _ = self._evidence(evidence)
        if not rollback_id and not _same(report.get('process_identity'), identity):
            raise ValueError('驗證報告的製程身分不同或已重建，請重新驗證。')
        head = self.head(registry, pid)
        if head:
            current = self.binding(head['binding_id'])
            if not _same(identity, current['process']): raise ValueError('製程身分已變更，請先處理重建的製程登錄。')
        else:
            initial = self._capture_legacy(registry, models_dir, pid)
        if rollback_id and (not head or not _same(target['process'], identity)): raise ValueError('回退版本不屬於此製程身分。')
        if rollback_id and head['binding_id'] == rollback_id:  # P0 收尾：回退到目前版本是沒有變化的「變更」，不允許
            raise ValueError(f"r{head['revision']} 就是目前正在使用的版本，不需要回退；請選另一個版本。")
        if head and _same_evidence(current['evidence'], evidence):  # G2 V1：內容相同只會多一個版本號
            raise ValueError(f"這個版本的內容和目前使用中的 r{head['revision']} 相同（r{head['revision']} 是"
                             f"{self._origin_text(current)}產生的），不需要再切換；請選另一個版本或另一份報告。")
        legacy_state = dict(current_model_id=p.get('current_model_id'), dataset=p.get('dataset'))
        # 2026-10 P0-10：首頁資料時間不得無聲倒退（回退同樣適用）
        try:  # 目前版本證據讀不到時（例如損壞，正要回退）不能因此擋住預覽：當成無法判斷，只提示
            current_end = _last_end(self._evidence(self.binding(head['binding_id'])['evidence'] if head else initial)[1])
        except (ValueError, OSError, KeyError):
            current_end = None
        regression = time_regression(current_end, _last_end(self._evidence(evidence)[1]))
        plan = dict(id=uuid4().hex, schema_version=1, title=p['display_name'] + ' · 版本切換預覽',
            created_at=_now(), snapshot_id=report.get('snapshot_id', ''), process=identity, display_name=p['display_name'],
            evidence=evidence, action=action, rollback_id=rollback_id, initial=initial, legacy_state=legacy_state,
            expected_revision=head['revision'] if head else -1, previous_id=head['binding_id'] if head else None,
            target_title=report['title'], scope='offline_replay', time_regression=regression,
            target_label=evidence_label(evidence, report))  # P1-M4b：預覽寫的標示＝套用後首頁的標示
        return self._publish('change_plan', plan)

    def _origin_text(self, binding):
        """使用版本是怎麼來的（白話）：「回退到 rM」「啟用同一份報告」；讀不到回退目標時不猜版本號。"""
        if binding.get('action') == 'rollback' and binding.get('rollback_id'):
            try:
                return f"回退到 r{self.binding(binding['rollback_id'])['revision']}"
            except (ValueError, OSError, KeyError):
                return '回退到較早的版本'
        if binding.get('action') == 'activate':
            return '啟用同一份報告（同一個模型）'
        return '首次切換前封存'

    def _recheck(self, report):
        """套用前依報告已存的欄位重查（2026-10 P0-10；只讀、不改封存）。舊報告（沒有 checks）不能繞過新規則。

        最少時段數用**目前**的判斷規則設定（啟用當下判斷）；其他未通過的檢查照報告保存的結果。錯誤訊息列出所有未通過項目。
        """
        independence = report.get('independence') or {}
        checks = report.get('checks')
        window = independence.get('window') or next(
            (r.get('settings', {}).get('window') for r in (report.get('results') or {}).values()), None)
        problems = []
        if (independence.get('time_overlap_rows') or 0) > 0:
            problems.append(f"驗證範圍和候選的訓練資料在時間上重疊 {independence['time_overlap_rows']} 列，不能拿訓練資料驗證自己，請重新驗證。")
        if window and (independence.get('identical_training_run_max') or 0) >= window:
            problems.append(f"有連續 {independence['identical_training_run_max']} 列與候選訓練資料數值完全相同，可能是同一批資料"
                            '重新匯入，請重新驗證。')
        if checks is None and independence.get('status') == 'training_overlap' and not problems:
            problems.append('此報告建立於新規則前，與訓練資料重疊（時間或數值相同），請重新驗證。')
        common = int((report.get('summary') or {}).get('common_valid_windows') or 0)
        current = _min_windows_check(common, _policy.value(self.root, 'acceptance_min_windows'), whose='這份報告')
        if not current['ok']:
            problems.append(current['text'] + '請改選較長的驗證範圍後重新驗證，或由有權限的人在「判斷規則設定」調整'
                            '「驗收最少時段數」（需填理由，會留紀錄）。')
        if checks is None:
            if not report.get('technical_ready') and not problems:
                summary = report.get('summary') or {}
                if (summary.get('unavailable_or_degraded_windows') or 0) > 0 and not (summary.get('unmatched_windows') or 0):
                    problems.append('此報告建立於新規則前，請重新驗證（無法判讀的時段現在會另外計算，可能就能套用）。')
                else:
                    problems.append('工程檢查尚有無法判讀或不可比較的視窗，不能啟用。')
        else:
            problems += [c['text'] for c in checks if not c.get('ok') and c.get('code') != 'min_windows']
        if problems:
            raise ValueError('這份驗證報告不能套用：' + ' '.join(problems))

    def commit_change(self, plan_id, registry, models_dir, approval, *, request_id=None):
        if approval.get('confirmed') is not True or not str(approval.get('actor') or '').strip() or not str(approval.get('note') or '').strip():
            raise ValueError('請確認僅離線回播，填寫執行人與更換／回退理由。')
        request_id = request_id or uuid4().hex
        prior = self._begin(dict(operation='binding_change', plan_id=plan_id, approval=approval), request_id, 'binding')
        if prior: return prior
        try:
            plan = self._record('change_plan', plan_id)
            regression = plan.get('time_regression') or {}
            if regression.get('comparable') and approval.get('ack_time_regression') is not True:
                raise ValueError(f"首頁資料時間會倒退（目前到 {local_time(regression['current_end'])}，"
                                 f"這次只到 {local_time(regression['new_end'])}）；"
                                 '請勾選「我了解首頁資料時間會倒退到較早的時段」後再套用。本次未切換。')
            if regression and not regression.get('comparable') and approval.get('ack_time_regression') is not True:
                # P0 收尾（使用者裁決：時間倒退須確認，回退同樣適用）：無法比較時不知道會不會倒退，由人自行核對
                raise ValueError('無法判斷首頁資料時間會不會倒退（原版本或這次套用的資料時間沒有時區，或讀不到）；'
                                 '請自行核對兩邊的資料時間，勾選「我已自行核對時間」後再套用。本次未切換。')
            identity, p = self._process(registry, plan['process']['id'])
            if not _same(identity, plan['process']): raise ValueError('製程身分已變更，請重新預覽。')
            if plan['legacy_state'] != dict(current_model_id=p.get('current_model_id'), dataset=p.get('dataset')):
                raise ValueError('原登錄版本已變更，請重新預覽。')
            self._evidence(plan['evidence'])
            if plan['initial']: self._evidence(plan['initial'])
            initial_id = uuid4().hex if plan['initial'] else None
            binding = dict(id=uuid4().hex, schema_version=1, created_at=_now(), title=plan['target_title'],
                snapshot_id=plan['snapshot_id'], process=identity, revision=max(1, plan['expected_revision'] + 1),
                previous_id=plan['previous_id'] or initial_id, action=plan['action'], evidence=plan['evidence'],
                rollback_id=plan['rollback_id'], approval=approval, scope='offline_replay')
            records = [binding]
            if initial_id:
                records.insert(0, {**binding, 'id': initial_id, 'title': '首次切換前快照', 'snapshot_id': '',
                    'revision': 0, 'previous_id': None, 'action': 'initial', 'evidence': plan['initial'], 'rollback_id': None})
            indexes = []
            for r in records:
                path, digest = self._seal(_json(r).encode(), '.json')
                indexes.append(dict(id=r['id'], title=r['title'], created_at=r['created_at'],
                                    snapshot_id=r['snapshot_id'], path=path, sha256=digest,
                                    namespace=identity['namespace'], process_id=identity['id']))
            with self._connect() as con:
                con.execute('BEGIN IMMEDIATE')
                rows = self._rows(con, identity['id'])
                # 交易內以同一套身分規則重查；已有使用版本就寫回那一列（搬家後不另開一列、不分岔）。
                row = resolve_head(rows, self.binding, identity['id'], lambda: identity['created_at'], released_heads(con))
                actual = row['revision'] if row else -1
                if actual != plan['expected_revision'] or (row and row['binding_id'] != plan['previous_id']):
                    raise ValueError('使用版本已變更，請重新預覽；本次未切換。')
                namespace = row['namespace'] if row else identity['namespace']
                if not row and any(r['namespace'] == namespace for r in rows):
                    namespace = f"{namespace}#{identity['created_at']}"  # 主鍵被另一次建立佔用：不覆寫舊列
                    if any(r['namespace'] == namespace for r in rows):
                        raise ValueError('使用版本紀錄位置已被佔用，請工程師執行 verify 查看；本次未切換。')
                for index in indexes:
                    con.execute('INSERT INTO candidate_records VALUES (?,?,?)', ('binding', index['id'], _json(index)))
                con.execute('INSERT OR REPLACE INTO replay_heads VALUES (?,?,?,?)',
                            (namespace, identity['id'], binding['revision'], binding['id']))
                con.execute('UPDATE jobs SET status=?,updated_at=?,result_id=? WHERE id=?',
                            ('complete', _now(), binding['id'], request_id))
            return binding
        except Exception as exc:
            self._failed(request_id, exc); raise

    def asset(self, registry, pid):
        """None means legacy; broken committed evidence is explicitly unavailable."""
        try:
            head = self.head(registry, pid)
        except ValueError as exc:  # 分岔、登錄或紀錄讀不到：明講，不退回原登錄版本
            return dict(version=None, current_model_id=None, bundle_path=None, health=None, alarm=None,
                        status='data_unavailable', workspace_revision=None, workspace_error=str(exc),
                        version_label=f'工作區（無法判斷）· {OFFLINE_UNVERIFIED}', dataset='工作區資料（無法讀取）')
        if not head: return None
        base = dict(version=None, current_model_id=head['binding_id'], bundle_path=None, health=None,
                    alarm=None, status='data_unavailable', workspace_revision=head['revision'],
                    version_label=f"工作區 r{head['revision']} · {OFFLINE_UNVERIFIED}", dataset='工作區資料（無法讀取）')
        try:
            view = self.current(registry, pid); report = view['report']; result = view['result']
            base.update(dataset=report['title'], workspace_report_id=report['id'])
            if ((view.get('binding') or {}).get('evidence') or {}).get('kind') == 'baseline':  # P0 收尾：回退到原登錄版本快照，不是未驗證的新資料
                # P1-M4b：原登錄模型本身是效能未驗證啟用時保留「效能未驗證」（evidence_label）
                base['version_label'] = f"工作區 r{head['revision']} · {evidence_label(view['binding']['evidence'], report)}"
            last = result['points'][-1] if result['points'] else None
            if last and last['health_index'] is not None and last['raw_alarm'] is not None and 'fwer_unavailable' not in last['reasons']:
                base.update(health=last['health_index'], alarm=last['persisted_alarm'],
                            status='alarm' if last['persisted_alarm'] else 'healthy',
                            pending=bool(last['raw_alarm']) and not last['persisted_alarm'])  # 最後一段單次超標：待確認
            base['evidence_time'] = last.get('end_timestamp') if last else None
        except (ValueError, OSError, KeyError) as exc:
            base['workspace_error'] = str(exc)
        return base
