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

from .runner import atomic_json_write

POLICY_FILE = 'policy.json'
SCHEMA_VERSION = 1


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
             '時間線、首頁燈號、產線明細、異常證據與資料管理都用這個值。'
             '門檻必須大於資料的取樣間隔：例如每小時一筆的資料，門檻 30 分鐘會讓每一筆都被當成停機、無法評分'
             '（畫面會明講）。這是全系統同一個值，不同取樣間隔的產線無法各自設定。'),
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
}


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
    if not isinstance(doc, dict) or doc.get('schema_version') != SCHEMA_VERSION:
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
    return doc, path


def read(data_dir: Any) -> dict:
    """目前的判斷規則（純讀，不建檔）。

    Returns:
        {path, exists, version, values: {key: {value, default, label, unit, help, minimum, maximum,
        is_default, updated_by, updated_at, reason}}, audit: [...]}。損壞拋 ``PolicyUnreadable``。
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
    return dict(path=str(path), exists=doc is not None, version=int((doc or {}).get('version', 0)),
                values=values, audit=list((doc or {}).get('audit', [])))


def value(data_dir: Any, key: str) -> Any:
    """取一條規則的目前值；data_dir 為 None（沒有工作區，例如單元測試的舊路徑）回預設值。"""
    if key not in SETTINGS:
        raise ValueError(f'未知的判斷規則：{key}')
    if data_dir is None:
        return SETTINGS[key].default
    return read(data_dir)['values'][key]['value']


def snapshot(data_dir: Any, *, at: str | None = None) -> dict:
    """建模當下的判斷規則快照（隨驗收紀錄保存）：``{version, taken_at, values: {鍵: 值}, changes: {鍵: {by, at, reason}}}``。

    data_dir 為 None（沒有工作區）→ 全部預設值、version 0。損壞拋 ``PolicyUnreadable``——不用預設值硬建（第三步 §2.4）。
    """
    if data_dir is None:
        values = {key: spec.default for key, spec in SETTINGS.items()}
        version = 0
        changes: dict = {}
    else:
        state = read(data_dir)
        values = {key: item['value'] for key, item in state['values'].items()}
        version = state['version']
        # 第三步 3b：改過的項目一併記下修改人、時間（例如「計算上限被調低而關閉」要寫出是誰、何時改的）
        changes = {key: dict(by=item['updated_by'], at=item['updated_at'], reason=item['reason'])
                   for key, item in state['values'].items() if not item['is_default']}
    return dict(version=int(version), taken_at=at or _now(), values=values, changes=changes)


def diff(snapshot: dict | None, current_state: dict | None) -> list[dict]:
    """模型保存的設定快照 vs 目前的判斷規則（``read`` 的結果）→ 不同的項目（第三步 §2.3–§2.4）。

    回傳 ``[{key, label, unit, scope, then, now}]``；畫面依 ``scope`` 寫不同的話：``model``＝「此模型建立時是…（目前…）」；
    ``live``＝「驗收時…，線上目前用…」；``decision``＝不寫「舊設定」，一律依目前設定判斷，只加小字「建模當時：…」。
    快照沒有的鍵（較舊的模型）不比較。
    """
    then_values = (snapshot or {}).get('values') or {}
    now_values = (current_state or {}).get('values') or {}
    out = []
    for key, spec in SETTINGS.items():
        if key not in then_values or key not in now_values:
            continue
        now = now_values[key]['value'] if isinstance(now_values[key], dict) else now_values[key]
        then = then_values[key]
        if float(then) != float(now):
            out.append(dict(key=key, label=spec.label, unit=spec.unit, scope=spec.scope, then=then, now=now))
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
