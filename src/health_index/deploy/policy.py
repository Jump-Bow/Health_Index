"""判斷規則設定（2026-10 P0-8 起）：人員可修改的判斷規則數值集中放在 ``DATA_DIR/policy.json``。

使用者裁決（2026-10-06）：所有「人員可修改」的判斷規則數值放在同一個設定檔，含版本、修改人、修改時間、修改理由的
稽核紀錄，並在「監控設定」頁的「判斷規則設定」區塊修改。本步驟只登記「停機門檻（分鐘）」；第三步依同一結構加入
加強檢查門檻 m、加強檢查每段計算時間上限、驗收最少時段數、驗收誤報口徑（在 ``SETTINGS`` 登記一筆即可）。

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


SETTINGS: dict[str, Setting] = {
    'stop_gap_minutes': Setting(
        key='stop_gap_minutes', label='停機門檻', unit='分鐘', default=30, minimum=1, maximum=10080,
        help='資料時間中斷達到這個長度，就當作停機：前後分成兩段，連續告警次數從 0 重新計算，'
             '跨過中斷的那一段不評分。比這短的掉筆不切段，只計算次數並顯示在畫面上。'
             '時間線、首頁燈號、產線明細、異常證據與資料管理都用這個值。'
             '門檻必須大於資料的取樣間隔：例如每小時一筆的資料，門檻 30 分鐘會讓每一筆都被當成停機、無法評分'
             '（畫面會明講）。這是全系統同一個值，不同取樣間隔的產線無法各自設定。'),
}


class PolicyUnreadable(ValueError):
    """判斷規則設定檔損壞：不當成預設值、不允許覆寫；訊息即畫面第一層文字。"""


def policy_path(data_dir: Any) -> Path:
    return Path(data_dir) / POLICY_FILE


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def _number(spec: Setting, raw: Any) -> float | int:
    """把輸入轉成合法數值；不合法丟 ValueError（訊息給操作人員看）。"""
    if isinstance(raw, bool):
        raise ValueError(f'{spec.label}必須是數字。')
    try:
        value = float(str(raw).strip()) if isinstance(raw, str) else float(raw)
    except (TypeError, ValueError):
        raise ValueError(f'{spec.label}必須是數字。') from None
    if not math.isfinite(value):
        raise ValueError(f'{spec.label}必須是數字。')
    if not spec.minimum <= value <= spec.maximum:
        raise ValueError(f'{spec.label}必須介於 {spec.minimum:g}～{spec.maximum:g} {spec.unit}。')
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
        raise ValueError('請填寫修改理由（例如現場確認的停機或清洗時間）。')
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
