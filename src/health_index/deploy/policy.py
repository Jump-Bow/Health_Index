"""判斷規則設定（2026-10 P0-8 起）：人員可修改的判斷規則數值集中放在 ``DATA_DIR/policy.json``。

使用者裁決（2026-10-06）：所有「人員可修改」的判斷規則數值放在同一個設定檔，含版本、修改人、修改時間、修改理由的
稽核紀錄，並在「監控設定」頁的「判斷規則設定」區塊修改。第二步登記「停機門檻（分鐘）」；第三步（3a）依同一結構加入
加強檢查門檻 m、加強檢查每段計算時間上限、驗收最少時段數、驗收誤報計法。

作用範圍（``Setting.scope``，第三步設計 §2.3）：``live``＝即時生效（停機門檻）；``model``＝建模當下讀一次、隨模型凍結
（加強檢查兩項；3a 只登記與保存，3b 才用）；``decision``＝每次啟用、顯示驗收卡、資料管理驗證時用目前的值判斷
（驗收最少時段數、誤報計法）。建模時用 ``snapshot`` 存下全部的值，隨驗收紀錄保存（事後可追溯）。

存放規則（比照第一步 storage 對損壞檔的處理）：
- 檔案不存在＝第一次使用，全部用預設值；讀取不建檔。
- 讀不出來、格式不對、數值不合法＝**損壞**：拋 ``PolicyUnreadable``，訊息寫路徑；不當成預設值（那等於無聲改了
  判斷規則），也不允許儲存（避免蓋掉原紀錄）。
- 修改一律經 ``update``：必填姓名與理由；以 ``expected_version`` 擋兩人同時修改；原子寫入（``atomic_json_write``）；
  每次修改附加一筆稽核（修改前後的值、修改人、時間、理由）。

每條線分開設定（2026-10-08 使用者裁決，P1-0）：停機門檻保留全系統預設（``values``），每條產線可另外設定
（頂層 ``lines``，鍵＝製程代號，身分＝代號＋建立時間，與 replay_workspace._same 同一規則；登錄路徑不參與比對）。
評某一條線一律經 ``effective``／``resolve`` 取值（``value`` 不給分線的鍵）；``snapshot``／``diff`` 必須指明線。
第一次寫入分線設定時 ``schema_version`` 升為 2（只改全系統值的舊檔維持 1）；舊程式讀到 v2 會停下並明講，
不會無聲改用全系統值（不支援降版，使用者裁決 Q1）。

確定性、無 LLM（Rule 5）。不碰任何偵測數學。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import math
import os
from pathlib import Path
from typing import Any

from . import validity
from .runner import atomic_json_write

POLICY_FILE = 'policy.json'
SCHEMA_VERSION = 1  # 只有全系統值的檔（新建檔也從 1 開始）
LINE_SCHEMA_VERSION = 2  # 含各線設定（``lines``）的檔
LINE_KEYS = ('stop_gap_minutes',)  # 可以每條線分開設定的規則（其他規則全系統共用，沒有裁決不開放）
_REQUIRED: Any = object()  # snapshot／diff 的 line 必填哨兵（None＝明確表示「沒有線」）


@dataclass(frozen=True)
class Setting:
    """一條人員可修改的判斷規則：白話名稱、單位、預設值、說明與合法範圍。"""

    key: str
    label: str
    unit: str
    default: float
    help: str
    minimum: float
    maximum: float
    integer: bool = False
    scope: str = 'live'  # live＝即時生效｜model＝隨模型凍結｜decision＝啟用當下判斷（見模組說明）


SETTINGS: dict[str, Setting] = {
    'stop_gap_minutes': Setting(
        key='stop_gap_minutes', label='停機門檻', unit='分鐘', default=30, minimum=1, maximum=10080,
        help='資料時間中斷達到這個長度，就當作停機：前後分成兩段，連續告警次數從 0 重新計算，'
             '跨過中斷的那一段不評分。比這短的掉筆不切段，只計算次數並顯示在畫面上。'
             '門檻必須大於資料的取樣間隔，建議至少取樣間隔的 4 倍：例如每小時一筆的資料，門檻 30 或 60 分鐘會讓'
             '每一筆都被當成停機、無法評分；設 61 或 90 分鐘雖然能評分，但只要掉 1 筆就會被當成停機、連續告警一直重算；'
             '設 240 分鐘時，掉 1–2 筆不切段，連續缺 3 筆以上才算停機。'
             '這裡的值是全系統預設：沒有另外設定的產線都用它。取樣間隔不同的產線，可以在下方「各產線的停機門檻」'
             '為那一條線另外設定，只影響那條線。'),
    'fwer_min_cal_windows': Setting(
        key='fwer_min_cal_windows', label='加強檢查門檻（比較樣本段數）', unit='段', default=8, minimum=1,
        maximum=100, integer=True, scope='model',
        help='資料前後相依時，訓練資料最後三分之一至少要切得出幾段完整時段當比較樣本，才開加強檢查。'
             '調低會讓較短的基準段也開，但正常時段誤報可能增加：在模擬資料上，7 段約多 4 個百分點，6 段約多 8 個百分點。'
             '8 是用模擬資料（TEP 保時序、每段 60 筆、持續告警口徑）定的暫定值。'
             '只影響之後建立的模型；已建立的模型保留建立當時的值。'),
    'fwer_max_seconds_per_window': Setting(
        key='fwer_max_seconds_per_window', label='加強檢查每段計算上限', unit='秒', default=2.0, minimum=0.1,
        maximum=60, scope='model',
        help='資料前後不相依時，建模當下會先用正常時段試算每段加強檢查要幾秒，超過上限就不開。'
             '上限依正常時段估計；出現告警的時段因為其他檢查也會變慢，總時間約為 2 倍。'
             '調高會讓建模、回播、首頁刷新與排程都變慢。秒數會因電腦與當下負載不同而不同。'
             '只影響之後建立的模型；已建立的模型保留建立當時的值。'),
    'acceptance_min_windows': Setting(
        key='acceptance_min_windows', label='驗收最少時段數', unit='段', default=0, minimum=0, maximum=1000,
        integer=True, scope='decision',
        help='誤報率至少要量幾段可判定的正常時段才算數。0＝不設下限，但一律顯示統計上限。'
             '設了以後，不足的版本標「誤報未驗證」，不能啟用為現役；資料管理的工程驗證也要求至少這麼多段。'
             '參考：0 次誤報要證明 ≤ 5%，需要 59 段。'),
    'acceptance_alarm_count': Setting(
        key='acceptance_alarm_count', label='驗收誤報計法', unit='段', default=2, minimum=1, maximum=2,
        integer=True, scope='decision',
        help='幾段連續超標才算一次誤報。2＝持續告警（連續 2 段超標，會變成待辦，與首頁燈號相同）；'
             '1＝單次超標（任何一段超標就算，較嚴）。只影響驗收報告與啟用關卡；首頁燈號一律用持續告警。'
             '加強檢查門檻是用持續告警標定的；改成 1 時，誤報會比標定時高（模擬資料上約多 6 個百分點）。'),
    # P1-1（監控設計 §9.6，批次 3）：不影響任何告警判斷，只決定首頁何時說「自動監控可能已停擺」與每輪的時間預算
    'monitor_interval_minutes': Setting(
        key='monitor_interval_minutes', label='自動監控間隔', unit='分鐘', default=5, minimum=1, maximum=1440,
        integer=True, scope='live',
        help='自動監控每輪之間隔多久。這個值要和 Windows 工作排程器（或監控視窗）的設定一致——系統讀不到工作排程器。'
             '首頁超過 3 倍這個時間沒有完成一輪，就顯示「自動監控可能已停擺」（3 倍為暫定）；每輪最多用這個時間的一半'
             '評分，其餘的線下一輪優先處理。不影響任何告警判斷。'),
    # GAP-R1.1.1.2-a（A7，使用者 10/14 Q2）：評分前的卡值檢查；預設值常數在 validity（被快取的評分路徑不讀設定檔）
    'stuck_multiplier': Setting(
        key='stuck_multiplier', label='卡值倍數', unit='倍', default=validity.DEFAULT_MULTIPLIER, minimum=2, maximum=20,
        integer=False, scope='live',
        help='一支儀表停在同一個值，連續的筆數超過它在模型建模用的正常資料裡最長停過的這個倍數（而且至少 5 筆），就當作卡值：'
             '那幾筆不用來評分，含有它們的時段無法判讀並指名這支儀表。正常資料裡完全沒有變過的參數不檢查。'
             '調大：本來就常停住的儀表（例如全開的閥）比較不會被誤判，但真的卡住時也比較晚發現；變化快的儀表仍是 5 筆。'
             '2 是暫定值，之後用真實資料重校。改了以後，自動監控從下一輪起用新值（即時資料流已評過的時段不重算；'
             '固定資料的線重新評分；畫面會註明改過）；資料管理已保存的報告不變，重新檢查才用新值。'),
}
# 只影響自動監控的排程與首頁提醒、不影響任何評分結果的設定：模型快照照記，但不列入「建模當時 vs 目前」的差異
# （diff 的 live 說明是寫給停機門檻的，套到這裡會變成錯的話）。
OPS_KEYS = ('monitor_interval_minutes',)


class PolicyUnreadable(ValueError):
    """判斷規則設定檔損壞：不當成預設值、不允許覆寫；訊息即畫面第一層文字。"""


def policy_path(data_dir: Any) -> Path:
    return Path(data_dir) / POLICY_FILE


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def _number(spec: Setting, raw: Any) -> float | int:
    """把輸入轉成合法數值；不合法丟 ValueError（訊息給操作人員看）。

    P0 收尾：畫面的數字輸入框在超出最小／最大值時回傳空值（None），原本訊息寫「必須是數字」，但使用者輸入的 0
    本身是數字；空值與超出範圍一律寫「需介於 a–b」。"""
    span = f'{spec.label}需介於 {spec.minimum:g}–{spec.maximum:g} {spec.unit}。'
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise ValueError(span)
    if isinstance(raw, bool):
        raise ValueError(f'{spec.label}必須是數字；' + span)
    try:
        value = float(str(raw).strip()) if isinstance(raw, str) else float(raw)
    except (TypeError, ValueError):
        raise ValueError(f'{spec.label}必須是數字；' + span) from None
    if not math.isfinite(value):
        raise ValueError(f'{spec.label}必須是數字；' + span)
    if not spec.minimum <= value <= spec.maximum:
        raise ValueError(span)
    if spec.integer and value != int(value):
        raise ValueError(f'{spec.label}必須是整數。')
    return int(value) if value == int(value) else value


def check_value(key: str, raw: Any) -> float | int:
    """畫面輸入 → 合法數值（不合法丟 ValueError，訊息給操作人員看）。精靈要在建立產線之前先驗證「這條線的停機門檻」
    （P1-0 使用者裁決 Q2 (a)），不能等到寫入時才失敗、留下空產線。"""
    if key not in SETTINGS:
        raise ValueError(f'未知的判斷規則：{key}')
    return _number(SETTINGS[key], raw)


def _unreadable(path: Path, detail: str) -> PolicyUnreadable:
    return PolicyUnreadable(
        f'判斷規則設定檔無法讀取：{path}（{detail}）。系統不會自動改用預設值，也不會覆寫此檔；'
        '在修復前，用到這些規則的評分會暫停。請從備份還原此檔，或請工程師修復後重新整理。')


def _load(data_dir: Any) -> tuple[dict | None, Path]:
    """回傳 (原始內容或 None＝不存在, 路徑)；損壞拋 PolicyUnreadable。"""
    path = policy_path(data_dir)
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except FileNotFoundError:
        return None, path
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise _unreadable(path, str(exc)) from exc
    if not isinstance(doc, dict) or doc.get('schema_version') not in (SCHEMA_VERSION, LINE_SCHEMA_VERSION):
        raise _unreadable(path, '格式或版本不符')
    values, audit, version = doc.get('values'), doc.get('audit', []), doc.get('version', 0)
    if not isinstance(values, dict) or not isinstance(audit, list) or isinstance(version, bool) \
            or not isinstance(version, int) or version < 0:
        raise _unreadable(path, '格式不符')
    for key, item in values.items():
        if key in SETTINGS:  # 未登記的鍵（較新版本寫入）保留不動、不解讀
            if not isinstance(item, dict) or 'value' not in item:
                raise _unreadable(path, f'{key} 格式不符')
            try:
                _number(SETTINGS[key], item['value'])
            except ValueError as exc:
                raise _unreadable(path, f'{key}：{exc}') from exc
    if 'lines' in doc:
        if doc['schema_version'] == SCHEMA_VERSION:  # 新舊程式會對同一檔用不同的值（舊程式無聲忽略 lines）
            raise _unreadable(path, '設定檔版本 1 不應含各產線設定，可能是手動修改或合併造成；新舊程式會用不同的值，'
                                    '請從備份還原或交工程師處理')
        _check_lines(path, doc['lines'])
    return doc, path


def _check_lines(path: Path, lines: Any) -> None:
    """各線設定的結構與數值檢查（損壞 fail loud，訊息寫得出是哪一條線的哪一項）。"""
    if not isinstance(lines, dict):
        raise _unreadable(path, '各產線設定格式不符')
    for pid, entry in lines.items():
        if not isinstance(entry, dict) or not isinstance(entry.get('created_at'), str) or not entry['created_at'] \
                or not isinstance(entry.get('values'), dict):
            raise _unreadable(path, f'產線 {pid} 的設定格式不符（缺建立時間或數值）')
        for key, item in entry['values'].items():
            if key not in LINE_KEYS:
                raise _unreadable(path, f'產線 {pid} 含不能分線設定的項目 {key}')
            if not isinstance(item, dict) or 'value' not in item:
                raise _unreadable(path, f'產線 {pid} 的 {key} 格式不符')
            try:
                _number(SETTINGS[key], item['value'])
            except ValueError as exc:
                raise _unreadable(path, f'產線 {pid} 的{exc}') from exc


def read(data_dir: Any) -> dict:
    """目前的判斷規則（純讀，不建檔）。

    Returns:
        {path, exists, version, schema_version, values: {key: {value, default, label, unit, help, minimum, maximum,
        is_default, updated_by, updated_at, reason}}, lines: {代號: {created_at, display_name, values: {key: {value,
        updated_by, updated_at, reason}}}}, audit: [...]}。損壞拋 ``PolicyUnreadable``。
        ``values`` 裡停機門檻是**全系統預設**；評某一條線請用 ``effective``。
    """
    doc, path = _load(data_dir)
    stored = (doc or {}).get('values', {})
    values = {}
    for key, spec in SETTINGS.items():
        item = stored.get(key)
        values[key] = dict(
            value=_number(spec, item['value']) if item else spec.default, default=spec.default,
            label=spec.label, unit=spec.unit, help=spec.help, minimum=spec.minimum, maximum=spec.maximum,
            is_default=item is None, updated_by=(item or {}).get('updated_by'),
            updated_at=(item or {}).get('updated_at'), reason=(item or {}).get('reason'))
    lines = {}
    for pid, entry in ((doc or {}).get('lines') or {}).items():
        lines[pid] = dict(created_at=entry['created_at'], display_name=entry.get('display_name'), values={
            key: dict(value=_number(SETTINGS[key], item['value']), updated_by=item.get('updated_by'),
                      updated_at=item.get('updated_at'), reason=item.get('reason'))
            for key, item in entry['values'].items()})
    return dict(path=str(path), exists=doc is not None, version=int((doc or {}).get('version', 0)),
                schema_version=int((doc or {}).get('schema_version', SCHEMA_VERSION)),
                values=values, lines=lines, audit=list((doc or {}).get('audit', [])))


def value(data_dir: Any, key: str) -> Any:
    """取一條全系統共用規則的目前值；data_dir 為 None（沒有工作區，例如單元測試的舊路徑）回預設值。

    可分線設定的規則（``LINE_KEYS``，停機門檻）一律拒絕：必須用 ``resolve(data_dir, key, line)`` 指明是哪一條線，
    結構上杜絕「某處還在讀全系統值」（P1-0 設計 §3.1）。"""
    if key not in SETTINGS:
        raise ValueError(f'未知的判斷規則：{key}')
    if key in LINE_KEYS:
        raise ValueError('停機門檻每條線可分開設定，請用 policy.resolve(data_dir, key, line) 指明是哪一條線')
    if data_dir is None:
        return SETTINGS[key].default
    return read(data_dir)['values'][key]['value']


# ---------------- 各產線設定（P1-0）----------------

def line_ref(process: dict | None) -> dict | None:
    """registry 製程紀錄、process_identity 或 line_ref → ``{'id', 'created_at', 'display_name'}``；None → None。

    created_at 缺少（很舊的登錄紀錄、單元測試的最小登錄）時保留 None：這種線不能分開設定，一律用全系統預設。
    呼叫端必須從**完整的** registry 紀錄組身分（精靈的 wiz-created 只存 process_id，要先 get_process）。"""
    if not process:
        return None
    created = process.get('created_at')
    return dict(id=str(process['id']), created_at=str(created) if created else None,
                display_name=process.get('display_name'))


def same_line(a: dict | None, b: dict | None) -> bool:
    """兩個 line_ref 是否同一條線：id 與 created_at 都相同且 created_at 非空（與 replay_workspace._same 同一規則）。"""
    return (isinstance(a, dict) and isinstance(b, dict) and bool(a.get('created_at'))
            and a.get('id') == b.get('id') and a.get('created_at') == b.get('created_at'))


def _line_entry(state: dict, line: dict | None) -> dict | None:
    """這條線在設定檔裡的紀錄（代號與建立時間都相符才算）；其餘 None。"""
    if not line:
        return None
    entry = (state.get('lines') or {}).get(line.get('id'))
    if entry is None or not same_line(line, dict(id=line.get('id'), created_at=entry.get('created_at'))):
        return None
    return entry


def effective(state: dict, key: str, line: dict | None) -> dict:
    """某一條線實際用的值（state＝``read`` 的結果）。

    回傳 ``{value, source, line, updated_by, updated_at, reason}``；source＝``'line'``（本線設定）或 ``'global'``
    （全系統預設）。只有代號＋建立時間都相符的設定才採用；line=None、缺建立時間、建立時間不符的殘留、或該線沒設，
    一律用全系統預設（不猜）。"""
    if key not in SETTINGS:
        raise ValueError(f'未知的判斷規則：{key}')
    entry = _line_entry(state, line) if key in LINE_KEYS else None
    item = ((entry or {}).get('values') or {}).get(key)
    if item is not None:
        return dict(value=item['value'], source='line', line=line, updated_by=item.get('updated_by'),
                    updated_at=item.get('updated_at'), reason=item.get('reason'))
    g = (state.get('values') or {}).get(key)
    g = g if isinstance(g, dict) else ({} if g is None else dict(value=g))  # 呼叫端也可能只給 {鍵: 值}
    return dict(value=g.get('value', SETTINGS[key].default), source='global', line=line,
                updated_by=g.get('updated_by'), updated_at=g.get('updated_at'), reason=g.get('reason'))


def resolve(data_dir: Any, key: str, line: dict | None) -> dict:
    """``effective(read(data_dir), key, line)``；data_dir 為 None（沒有工作區）→ 預設值、source='global'。損壞拋錯。"""
    if data_dir is None:
        return effective(dict(values={}), key, line)
    return effective(read(data_dir), key, line)


def line_overview(state: dict, processes: list[dict] | None, *, error: str | None = None) -> dict:
    """設定檔裡各線設定的分類（判斷規則設定畫面用；純函式）。

    processes＝registry 全部製程（含已刪除）。回傳 ``{in_use, stale, ambiguous, error}``：
    in_use＝使用中的線（代號＋建立時間相符、未刪除）；stale＝沒有產線在使用（已刪除→還原後恢復；登錄已無此線或
    建立時間不符→新線不會沿用），每筆附白話 ``why``；ambiguous＝登錄中同代號有多筆（不列殘留、不提供清除）。
    registry 讀不到（error 有值）→ 只回 error，不把現役線誤列為殘留。"""
    if error is not None or processes is None:
        return dict(in_use=[], stale=[], ambiguous=[], error=error or '製程登錄無法讀取')
    by_id: dict[str, list[dict]] = {}
    for p in processes:
        by_id.setdefault(str(p.get('id')), []).append(p)
    out: dict[str, Any] = dict(in_use=[], stale=[], ambiguous=[], error=None)
    for pid, entry in (state.get('lines') or {}).items():
        item = dict(id=pid, created_at=entry['created_at'], display_name=entry.get('display_name'),
                    values=entry['values'])
        matches = by_id.get(pid, [])
        if len(matches) > 1:
            out['ambiguous'].append({**item, 'why': '無法判斷（登錄中同代號有多筆，請交工程師檢查登錄）'})
            continue
        proc = matches[0] if matches else None
        if proc is None or not same_line(dict(id=pid, created_at=entry['created_at']), line_ref(proc)):
            out['stale'].append({**item, 'why': '登錄已無此線或已重建，新線不會沿用'})
        elif proc.get('deleted'):
            out['stale'].append({**item, 'why': '已刪除，還原後會恢復使用'})
        else:
            out['in_use'].append({**item, 'display_name': proc.get('display_name') or item['display_name']})
    return out


def snapshot(data_dir: Any, *, at: str | None = None, line: Any = _REQUIRED) -> dict:
    """建模當下的判斷規則快照（隨驗收紀錄保存）。

    回傳 ``{version, taken_at, values: {鍵: 值}, changes: {鍵: {by, at, reason}}, line, sources}``：停機門檻是
    **這條線實際用的值**，``sources['stop_gap_minutes']``＝'line'／'global'，``line``＝快照為哪條線取的（None＝沒有線）。
    data_dir 不是 None 時必須明確給 ``line``（可為 None），沒給 → TypeError（結構上杜絕漏傳而無聲用全系統值）。
    data_dir 為 None（沒有工作區）→ 全部預設值、version 0。損壞拋 ``PolicyUnreadable``——不用預設值硬建（第三步 §2.4）。
    """
    if line is _REQUIRED:
        if data_dir is not None:
            raise TypeError('policy.snapshot 必須指明 line（這份快照是為哪一條線取的；沒有線請傳 line=None）')
        line = None
    line = line_ref(line) if line else None
    if data_dir is None:
        state: dict = dict(values={key: dict(value=spec.default, is_default=True, updated_by=None, updated_at=None,
                                             reason=None) for key, spec in SETTINGS.items()}, version=0)
    else:
        state = read(data_dir)
    values = {key: item['value'] for key, item in state['values'].items()}
    # 第三步 3b：改過的項目一併記下修改人、時間（例如「計算上限被調低而關閉」要寫出是誰、何時改的）
    changes = {key: dict(by=item['updated_by'], at=item['updated_at'], reason=item['reason'])
               for key, item in state['values'].items() if not item['is_default']}
    sources = {}
    for key in LINE_KEYS:
        eff = effective(state, key, line)
        values[key], sources[key] = eff['value'], eff['source']
        if eff['source'] == 'line':
            changes[key] = dict(by=eff['updated_by'], at=eff['updated_at'], reason=eff['reason'])
    return dict(version=int(state['version']), taken_at=at or _now(), values=values, changes=changes,
                line=line, sources=sources)


def diff(snapshot: dict | None, current_state: dict | None, *, line: Any = _REQUIRED) -> list[dict]:
    """模型保存的設定快照 vs 目前的判斷規則（``read`` 的結果）→ 不同的項目（第三步 §2.3–§2.4）。

    回傳 ``[{key, label, unit, scope, then, now}]``；畫面依 ``scope`` 寫不同的話：``model``＝「此模型建立時是…（目前…）」；
    ``live``＝「驗收時…，線上目前用…」；``decision``＝不寫「舊設定」，一律依目前設定判斷，只加小字「建模當時：…」。
    快照沒有的鍵（較舊的模型）不比較。

    line（必填，P1-0；addendum ①）＝呼叫端的線（模型目前所屬的 registry 製程）。分線的鍵（停機門檻）用它取目前值；
    呼叫端傳 None 或缺建立時間時，才退用快照記的線（舊快照沒有記線 → 全系統值）。兩者都完整但不是同一條線時不自行
    挑選，回傳 ``kind='line_mismatch'``（畫面寫「建模快照屬於另一條線」）。分線的鍵多帶 ``then_source``／``now_source``。
    """
    if line is _REQUIRED:
        raise TypeError('policy.diff 必須指明 line（模型目前所屬的線；沒有線請傳 line=None）')
    then_values = (snapshot or {}).get('values') or {}
    now_values = (current_state or {}).get('values') or {}
    snap_line = (snapshot or {}).get('line')
    out = []
    for key, spec in SETTINGS.items():
        if key not in then_values or key not in now_values or key in OPS_KEYS:
            continue
        then = then_values[key]
        extra: dict = {}
        if key in LINE_KEYS:
            caller = line_ref(line) if line else None
            if caller and caller.get('created_at') and snap_line and snap_line.get('created_at') \
                    and not same_line(caller, snap_line):
                out.append(dict(key=key, label=spec.label, unit=spec.unit, scope=spec.scope, then=then, now=None,
                                kind='line_mismatch', snapshot_line=snap_line, line=caller))
                continue
            target = caller if caller and caller.get('created_at') else snap_line
            eff = effective(current_state or {}, key, target)
            now = eff['value']
            extra = dict(then_source=((snapshot or {}).get('sources') or {}).get(key), now_source=eff['source'])
        else:
            now = now_values[key]['value'] if isinstance(now_values[key], dict) else now_values[key]
        if float(then) != float(now):
            out.append(dict(key=key, label=spec.label, unit=spec.unit, scope=spec.scope, then=then, now=now, **extra))
    return out


def update(data_dir: Any, key: str, new_value: Any, *, by: str, reason: str, at: str | None = None,
           expected_version: int | None = None) -> dict:
    """修改一條規則（稽核、原子寫入）。損壞的設定檔不覆寫；有人先改過（版本不同）就拒絕。回傳修改後的 ``read``。"""
    if key not in SETTINGS:
        raise ValueError(f'未知的判斷規則：{key}')
    spec = SETTINGS[key]
    by, reason = str(by or '').strip(), str(reason or '').strip()
    if not by:
        raise ValueError('請填寫修改人姓名／工號。')
    if not reason:
        raise ValueError('請填寫修改理由（說明為什麼要改這條規則，例如依哪份現場紀錄或討論結論）。')
    doc, path = _load(data_dir)  # 損壞在這裡就拋出，不會寫入
    current = int((doc or {}).get('version', 0))
    if expected_version is not None and int(expected_version) != current:
        raise ValueError('判斷規則已被其他人修改，請重新整理後再確認一次。')
    number = _number(spec, new_value)
    stored = (doc or {}).get('values', {})
    old = _number(spec, stored[key]['value']) if key in stored else spec.default
    if number == old:
        raise ValueError(f'新值與目前相同（{old:g} {spec.unit}），未修改。')
    at = at or _now()
    new_doc: dict[str, Any] = dict(doc) if doc else dict(schema_version=SCHEMA_VERSION, values={}, audit=[])
    new_doc['values'] = {**stored, key: dict(value=number, updated_by=by, updated_at=at, reason=reason)}
    new_doc['version'] = current + 1
    new_doc['audit'] = list(new_doc.get('audit', [])) + [dict(
        version=current + 1, key=key, old=old, new=number, by=by, at=at, reason=reason)]
    os.makedirs(path.parent, exist_ok=True)
    atomic_json_write(new_doc, str(path))
    return read(data_dir)


def update_line(data_dir: Any, key: str, line: dict | None, new_value: Any, *, by: str, reason: str,
                expected_version: int, at: str | None = None) -> dict:
    """修改一條線的規則（key 必須在 ``LINE_KEYS``；P1-0 設計 §2.6）。line＝``{'id','created_at','display_name'}``。

    new_value=None＝「改回用全系統預設」（刪除這條線的設定；清除殘留紀錄也走這裡，line＝殘留紀錄自己的身分）。
    必填姓名與理由；``expected_version`` **必填**（int，不接受 None：分線設定只從畫面改，畫面一定有載入時的版本號），
    與全系統修改共用同一個版本號，不符就拒絕；損壞不覆寫；原子寫入；附加稽核；寫入後 ``schema_version`` 為 2。
    同代號下有建立時間不符的殘留紀錄時，新設定取代它，稽核寫明 ``replaced_stale``。回傳修改後的 ``read``。
    線是否存在於登錄由呼叫端檢查（policy 不讀 registry；見 ``demo.set_line_policy``）。"""
    if key not in SETTINGS:
        raise ValueError(f'未知的判斷規則：{key}')
    if key not in LINE_KEYS:
        raise ValueError(f'{SETTINGS[key].label}不能分開設定，只有停機門檻可以每條線各自設定。')
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise TypeError('update_line 必須帶畫面載入時的設定版本號（expected_version），不能跳過同時修改檢查')
    ref = line_ref(line)
    if ref is None or not ref.get('created_at'):
        raise ValueError('這條線的登錄紀錄缺少建立時間，無法分開設定；目前用全系統預設。')
    spec = SETTINGS[key]
    by, reason = str(by or '').strip(), str(reason or '').strip()
    if not by:
        raise ValueError('請填寫修改人姓名／工號。')
    if not reason:
        raise ValueError('請填寫修改理由（說明為什麼要改這條線的規則，例如依哪份現場紀錄或討論結論）。')
    doc, path = _load(data_dir)  # 損壞在這裡就拋出，不會寫入
    current = int((doc or {}).get('version', 0))
    if int(expected_version) != current:
        raise ValueError('判斷規則已被其他人修改，請重新整理後再確認一次。')
    lines = dict((doc or {}).get('lines') or {})
    entry = lines.get(ref['id'])
    stale = entry is not None and entry.get('created_at') != ref['created_at']
    item = None if (entry is None or stale) else entry['values'].get(key)
    old = None if item is None else _number(spec, item['value'])
    at = at or _now()
    if new_value is None:
        if old is None:
            raise ValueError('這條線本來就用全系統預設，未修改。')
        assert entry is not None  # old 有值＝這條線在設定檔裡有紀錄
        values = {k: v for k, v in entry['values'].items() if k != key}
        if values:
            lines[ref['id']] = {**entry, 'values': values}
        else:
            lines.pop(ref['id'])
        number = None
    else:
        number = _number(spec, new_value)
        if number == old:
            raise ValueError(f'新值與目前相同（{old:g} {spec.unit}），未修改。')
        base = {} if (entry is None or stale) else dict(entry['values'])
        base[key] = dict(value=number, updated_by=by, updated_at=at, reason=reason)
        lines[ref['id']] = dict(created_at=ref['created_at'], display_name=ref.get('display_name'), values=base)
    record: dict[str, Any] = dict(version=current + 1, key=key, line=ref, old=old, new=number, by=by, at=at,
                                  reason=reason)
    if stale and entry is not None:
        record['replaced_stale'] = dict(created_at=entry.get('created_at'),
                                        value=(entry.get('values') or {}).get(key, {}).get('value'))
    new_doc: dict[str, Any] = dict(doc) if doc else dict(values={}, audit=[])
    new_doc['schema_version'] = LINE_SCHEMA_VERSION
    new_doc['lines'] = lines
    new_doc['version'] = current + 1
    new_doc['audit'] = list(new_doc.get('audit', [])) + [record]
    os.makedirs(path.parent, exist_ok=True)
    atomic_json_write(new_doc, str(path))
    return read(data_dir)
