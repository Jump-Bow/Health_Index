"""審查頁（畫面叫「驗證」）的新計算（2026-11 AF7；施工圖 docs/handoff/specs/W3c.md 第 2.1 版 §3.2；設計 design_v1.md §2.9）。

為何存在：拿已保存的品質模型驗證建模時沒用到的資料，除了「和建模同一段程式」的切批與每批特徵（``recipe.apply_recipe``）、第⑧⑨關的
判斷函式之外，還多三件新計算——參數對應與單位、「建模時用過」的比對、這段資料的「前一批化驗值」序列。寫成純函式才能在批層級用多
種子測（tests/test_batch_audit.py）。

- **本模組不切批**，也不呼叫 ``lab_batches``、``lab_windows``、``classify_lab_samples``、``select_in_intervals``、``assign_routine``
  （這五個只准在 ``lab_batches.py``、``recipe.py`` 呼叫，T-W3a-24）；切批一律由呼叫端經 ``recipe.apply_recipe``。區間只借用
  ``lab_batches`` 的 ``_parse_intervals``、``_merge``（不是那五個函式）。
- 時間比對用 ``np.searchsorted``，不用 ``merge_asof``（T-OUT-9 的補值掃描名單）。
- 只 import 標準庫、numpy、pandas、``.lab_batches``（型別與區間工具）、``.recipe``（型別）；不 import ``frontend``（T-W3c-5 用 AST 掃）；
  主告警路徑不得 import 本模組（隔離測試照舊）。確定性、無 LLM（Rule 5）。
- 寫進存檔或被比對、不得改的（W3c §4.3）：``TOL_INTERVALS``、``VALUE_RTOL``、``VALUE_ATOL``、``ROLES`` 的值與 ``early``、``unit_key``
  的規則（NFKC、空白、不 casefold）、``sample_time_ns`` 讀的批號格式。``SAME_LINE_FRAC`` 是暫定的顯示門檻。
"""

from __future__ import annotations

import dataclasses
import re
import unicodedata
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from .lab_batches import _merge, _parse_intervals

if TYPE_CHECKING:
    from .lab_batches import LabSource
    from .recipe import BatchRecipe

TOL_INTERVALS = 1            # 比對「建模時用過」時，取樣時間容許差幾個取樣間隔（設計 §2.9 計算第 3 點）
VALUE_RTOL, VALUE_ATOL = 1e-9, 1e-12
SAME_LINE_FRAC = 0.9         # 機台不同時：時間對得上的批裡，化驗值一模一樣的至少這個比例才寫「可能是同一條線」（暫定；B 建議修 2）
ROLES = ('used', 'valid', 'gold_excluded', 'box_excluded')
MAP_MISSING_TEXT = '這幾個模型的參數還沒有對到這份資料的欄：{names}。'
MAP_DUP_TEXT = '這份資料的「{col}」對到了兩個以上的模型參數（{names}）：一欄只能對一個參數。'
MAP_STRAY_TEXT = '這份資料沒有「{col}」這一欄。'
UNIT_DIFF_TEXT = '這幾個參數的單位和建模時不同：{items}；系統不自動換算，不能驗證。'
UNIT_DIFF_ITEM = '模型的「{param}」（建模時 {mu}）對到這份資料的「{col}」（{du}）'
LAB_UNIT_TEXT = '化驗值的單位和建模時不同：建模時「{a}」、這份資料「{b}」；系統不自動換算，不能驗證。'
_FRAME_KEEP = ('timestamp', 'grade_label', 'mode')
_NS_MIN, _NS_MAX = int(np.iinfo(np.int64).min), int(np.iinfo(np.int64).max)


# ---------------------------------------------------------------- 單位（主代理擇定 4、5）

def unit_key(unit) -> str | None:
    """單位比對用的寫法（主代理擇定 5）：None 或去掉空白後是空的 → None；否則 NFKC（全形變半形、℃ 變 °C、³ 變 3、µ 變 μ）後，去頭尾
    空白、中間連續空白收成一個。**不做 casefold**（mS 與 MS 是不同的單位）。"""
    if unit is None:
        return None
    text = re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', str(unit)).strip())
    return text or None


def unit_status(model_unit, data_unit) -> str:
    """'same'（兩邊都有、unit_key 相同）、'differ'、'one_missing'、'both_missing'。"""
    a, b = unit_key(model_unit), unit_key(data_unit)
    if a is None and b is None:
        return 'both_missing'
    if a is None or b is None:
        return 'one_missing'
    return 'same' if a == b else 'differ'


def check_lab_unit(model_unit, data_unit) -> None:
    """化驗值的單位（主代理擇定 4；recipe._compatibility 不比這一項）：unit_status 是 'differ' → ValueError(LAB_UNIT_TEXT，兩邊照原文)；
    有一邊沒記或兩邊相同 → 不擋。"""
    if unit_status(model_unit, data_unit) == 'differ':
        raise ValueError(LAB_UNIT_TEXT.format(a=model_unit, b=data_unit))


# ---------------------------------------------------------------- 批號、模型需要什麼、對應

def sample_time_ns(sample_id: str) -> int:
    """批號 {化驗項目}@{取樣時間 UTC ISO}#{同時間序號}（W3a §4.10）→ UTC 奈秒。化驗項目可能含「@」，所以從右邊切（rsplit）。
    格式不對 → ValueError（程式錯誤）。"""
    text = str(sample_id)
    if '@' not in text or '#' not in text:
        raise ValueError(f'批號格式不對（程式錯誤）：{text}')
    stamp = text.rsplit('@', 1)[1].rsplit('#', 1)[0]
    try:
        ts = pd.Timestamp(stamp)
    except (TypeError, ValueError):
        raise ValueError(f'批號格式不對（程式錯誤）：{text}') from None
    if pd.isna(ts) or ts.tz is None:
        raise ValueError(f'批號格式不對（程式錯誤）：{text}')
    return int(ts.tz_convert('UTC').value)


def requirements(recipe: BatchRecipe) -> dict:
    """「這個模型需要」（設計 §2.9 畫面 1）：取樣間隔、取值方式與時間標記、化驗項目與單位、時區、每個參數的名稱、單位與點位描述
    （抄配方的 data 與 features；沒有的是 None）。"""
    data, features = recipe.data, recipe.features
    units, descriptions = features.get('units') or {}, features.get('descriptions') or {}
    return {'sample_seconds': data.get('sample_seconds'), 'value_kind': data.get('value_kind'), 'stamp': data.get('stamp'),
            'stamp_recorded': data.get('stamp_recorded'), 'item': data.get('item'), 'unit': data.get('unit'),
            'timezone': data.get('timezone'),
            'params': [{'name': p, 'unit': units.get(p), 'description': descriptions.get(p)} for p in features['params']]}


def default_mapping(recipe: BatchRecipe, columns) -> dict:
    """同名自動帶入：{模型的參數: 同名的欄或 None}，依 features.params 的順序。"""
    have = {str(c) for c in columns}
    return {p: (p if p in have else None) for p in recipe.features['params']}


def mapped_source(source: LabSource, mapping: dict, recipe: BatchRecipe) -> LabSource:
    """照對應把這份資料的欄改成模型的參數名，並先比單位（Q2 (b)、主代理擇定 5）。

    檢查依序：有參數沒對到（MAP_MISSING_TEXT，列全部）、一欄對到兩個以上參數（MAP_DUP_TEXT）、對到的欄不在 source.x_columns
    （MAP_STRAY_TEXT）、單位：每個參數 unit_status(模型的單位, 這份資料那一欄的單位)——'differ' 的全部列進 UNIT_DIFF_TEXT（兩邊單位
    照原文）；'same' 的改名後單位寫**模型的原文**（之後 recipe._compatibility 逐字比也會過）；'one_missing'、'both_missing' 照這份資料
    的原樣（_compatibility 也不擋）。取樣間隔、取值方式、缺參數仍由 _compatibility 擋（不另寫一份）。對應是恆等而且沒有要改寫的單位
    → 回原 source（不複製）；否則製程表只留 timestamp、grade_label、mode 與對到的欄並改名，x_columns＝tuple(params)，units、
    descriptions 跟著換，其他欄位不動（dataclasses.replace）。

    Raises:
        ValueError: 上面四種（白話）。
    """
    params = list(recipe.features['params'])
    model_units = recipe.features.get('units') or {}
    missing = [p for p in params if not mapping.get(p)]
    if missing:
        raise ValueError(MAP_MISSING_TEXT.format(names='、'.join(missing)))
    cols = [str(mapping[p]) for p in params]
    for col in dict.fromkeys(cols):
        names = [p for p, c in zip(params, cols) if c == col]
        if len(names) > 1:
            raise ValueError(MAP_DUP_TEXT.format(col=col, names='、'.join(names)))
    have = {str(c) for c in source.x_columns}
    for col in cols:
        if col not in have:
            raise ValueError(MAP_STRAY_TEXT.format(col=col))
    units: dict = {}
    differ: list = []
    rewrite = False
    for p, col in zip(params, cols):
        status = unit_status(model_units.get(p), source.units.get(col))
        if status == 'differ':
            differ.append(UNIT_DIFF_ITEM.format(param=p, mu=model_units.get(p), col=col, du=source.units.get(col)))
        elif status == 'same':
            units[p] = model_units[p]
            rewrite |= model_units[p] != source.units.get(col)
        elif col in source.units:
            units[p] = source.units[col]
    if differ:
        raise ValueError(UNIT_DIFF_TEXT.format(items='、'.join(differ)))
    if all(c == p for p, c in zip(params, cols)) and not rewrite:
        return source
    frame = source.frame[list(_FRAME_KEEP)].copy()
    for p, col in zip(params, cols):
        frame[p] = source.frame[col].to_numpy()
    descriptions = {p: source.descriptions[col] for p, col in zip(params, cols) if col in source.descriptions}
    return dataclasses.replace(source, frame=frame, x_columns=tuple(params), units=units, descriptions=descriptions)


# ---------------------------------------------------------------- 建模那一側、「建模時用過」的比對

def model_side(recipe: Any, train_y) -> dict:
    """建模那一側（設計 §2.9 計算第 3 點）：機台、比對的容許差 tol_ns（round(TOL_INTERVALS × data.sample_seconds × 1e9)）、建模用的批
    [(批號, 取樣時間奈秒, 化驗值)…]（split.train_ids 配 train_y）、驗證用的批 [(批號, 時間)…]、Gold 排除 [(批號, 時間, 原因代碼)…]、
    first_ns（建模用的第一批）、last_ns（驗證用的最後一批，沒有時建模用的最後一批）。recipe 只讀 data、split、gold 三段（測試可以用
    SimpleNamespace 傳；A 必修 3）。

    Raises:
        ValueError: train_y 和 split.train_ids 的批數不同；沒有建模用的批；批號格式不對（程式錯誤）。
    """
    split = recipe.split or {}
    train_ids = [str(s) for s in split.get('train_ids') or []]
    values = [float(v) for v in np.asarray(train_y, dtype=float).ravel()]
    if len(values) != len(train_ids):
        raise ValueError(f'建模用的批數（{len(train_ids)}）和化驗值的筆數（{len(values)}）不同（程式錯誤）。')
    if not train_ids:
        raise ValueError('這個模型沒有建模用的批（程式錯誤）。')
    train = [(s, sample_time_ns(s), v) for s, v in zip(train_ids, values)]
    valid = [(str(s), sample_time_ns(s)) for s in split.get('valid_ids') or []]
    excluded = ((getattr(recipe, 'gold', None) or {}).get('excluded') or {})
    gold = [(str(s), sample_time_ns(s), str(code)) for s, code in excluded.items()]
    first = min(t for _s, t, _v in train)
    last = max(t for _s, t in valid) if valid else max(t for _s, t, _v in train)
    return {'machine': str(recipe.data['machine']),
            'tol_ns': int(round(TOL_INTERVALS * float(recipe.data['sample_seconds']) * 1e9)),
            'train': train, 'valid': valid, 'gold_excluded': gold, 'first_ns': int(first), 'last_ns': int(last)}


def _iso(ns: int) -> str:
    return pd.Timestamp(int(ns), tz='UTC').isoformat()


def model_periods(recipe: BatchRecipe) -> dict:
    """總覽圖的底色（近似；模型沒有存時窗——A 建議修）：L＝batch_rule.window_minutes（'fixed'）或 cadence_minutes（'between'）、
    d＝delay_minutes；建模用的期間＝[建模用的第一批的取樣時間 − d − L, 最後一批的取樣時間 − d)，驗證用的期間同理（沒有驗證批 → []）。
    回 {"model_train": [[UTC ISO, UTC ISO]] 或 [], "model_valid": [[…]] 或 []}。"""
    rule = recipe.batch_rule
    length = float(rule.window_minutes if rule.extent == 'fixed' and rule.window_minutes is not None
                   else rule.cadence_minutes)
    length_ns = int(round(length * 60e9))
    delay_ns = int(round(float(rule.delay_minutes) * 60e9))
    split = recipe.split or {}
    out: dict = {}
    for key, ids in (('model_train', split.get('train_ids') or []), ('model_valid', split.get('valid_ids') or [])):
        times = [sample_time_ns(s) for s in ids]
        out[key] = [[_iso(min(times) - delay_ns - length_ns), _iso(max(times) - delay_ns)]] if times else []
    return out


def _within(sorted_ns: np.ndarray, t: int, tol: int) -> tuple[int, int]:
    """sorted_ns 裡落在 [t − tol, t + tol] 的位置範圍 [lo, hi)（兩端都算）。"""
    lo = int(np.searchsorted(sorted_ns, t - tol, side='left'))
    hi = int(np.searchsorted(sorted_ns, t + tol, side='right'))
    return lo, hi


def roles(rows, side: dict, *, machine: str, in_model_excluded) -> dict:
    """每一批（apply_recipe 留下的批：rows＝batch_rows 裡 batch 不是空的列，依 batch 序號；要有 sample_id、sample_time、value）在建模
    那一側是什麼（設計 §2.9 6c、計算第 3 點）。in_model_excluded＝和 rows 同順序的布林（呼叫端多切一次得到，W3c §3.5 第 4 步；
    A 必修 1）。時間比對：建模用的批的時間排序後用 np.searchsorted 找 [t − tol_ns, t + tol_ns] 內的批（不得用 merge_asof）。

    同一台機台（str(machine) == str(side['machine'])）時，每批依 ROLES 的先後取第一個符合的：used（時間在容許內而且化驗值 isclose）、
    valid（時間在容許內的驗證用的批）、gold_excluded（時間在容許內的 Gold 排除，另回原因代碼）、box_excluded（in_model_excluded）。
    不同機台時 role 全是 None。不論機台：early＝取樣時間早於建模用的第一批；time_matched＝時間在容許內對得上建模用的批的批數（不看
    機台）；same_values＝其中化驗值也相同的批數；time_only＝time_matched − same_values。

    Returns:
        {"role": […], "reason": […]（gold_excluded 的原因代碼，其他 None）, "early": […], "time_matched": int, "same_values": int,
        "time_only": int}。
    """
    t = np.asarray(pd.DatetimeIndex(rows['sample_time']).as_unit('ns').asi8, dtype=np.int64)
    v = np.asarray(rows['value'], dtype=float)
    boxed = [bool(x) for x in in_model_excluded]
    if len(boxed) != len(t):
        raise ValueError('in_model_excluded 和留下的批數不同（程式錯誤）。')
    tol = int(side['tol_ns'])
    train = sorted(side['train'], key=lambda x: x[1])
    train_t = np.asarray([x[1] for x in train], dtype=np.int64)
    train_v = np.asarray([x[2] for x in train], dtype=float)
    valid_t = np.sort(np.asarray([x[1] for x in side['valid']], dtype=np.int64))
    gold = sorted(side['gold_excluded'], key=lambda x: x[1])
    gold_t = np.asarray([x[1] for x in gold], dtype=np.int64)
    same_machine = str(machine) == str(side['machine'])
    role: list = []
    reason: list = []
    matched = same = 0
    for i in range(t.size):
        ti = int(t[i])
        lo, hi = _within(train_t, ti, tol)
        hit = hi > lo
        equal = hit and bool(np.any(np.isclose(v[i], train_v[lo:hi], rtol=VALUE_RTOL, atol=VALUE_ATOL)))
        matched += int(hit)
        same += int(equal)
        r, why = None, None
        if same_machine:
            vlo, vhi = _within(valid_t, ti, tol)
            glo, ghi = _within(gold_t, ti, tol)
            if equal:
                r = 'used'
            elif vhi > vlo:
                r = 'valid'
            elif ghi > glo:
                r, why = 'gold_excluded', gold[glo][2]
            elif boxed[i]:
                r = 'box_excluded'
        role.append(r)
        reason.append(why)
    return {'role': role, 'reason': reason, 'early': [bool(int(x) < int(side['first_ns'])) for x in t],
            'time_matched': int(matched), 'same_values': int(same), 'time_only': int(matched - same)}


# ---------------------------------------------------------------- 這段資料的「前一批化驗值」序列（Q1 (b)）

def segments_of(window_end, modeling, excluded) -> list[int]:
    """「前一批化驗值」的段（2.1 版，B 第 2 輪建議修 1）：段＝這次框的時段（modeling；None＝整份資料）合併後、再扣掉排除區間
    （excluded）切開的每一段，依時間從 0 編號（modeling、excluded 是交給 apply_recipe 的同一組；區間先用 lab_batches._parse_intervals
    轉成奈秒、_merge 合併）。每批照時窗最後一刻（window_end − 1 奈秒，和 select_in_intervals 歸段同一個錨點）歸段；留下的批的時窗一定
    整段在某個時段內、不碰排除區間，所以只會落在一段裡（落不到 → ValueError，程式錯誤）。相接或重疊的框是同一段；框一段而中間有
    排除區間時分成兩段。回和 window_end 同順序的段編號。"""
    idx = pd.DatetimeIndex(window_end)
    if idx.isna().any():
        raise ValueError('留下的批要有時窗（程式錯誤）。')
    end = np.asarray(idx.as_unit('ns').asi8, dtype=np.int64)
    pieces = [(_NS_MIN, _NS_MAX)] if modeling is None else _merge(_parse_intervals(modeling))
    for xs, xe in sorted(_parse_intervals(excluded or ())):
        cut: list = []
        for s, e in pieces:
            if xe <= s or xs >= e:
                cut.append((s, e))
                continue
            if s < xs:
                cut.append((s, xs))
            if xe < e:
                cut.append((xe, e))
        pieces = cut
    pieces = sorted(pieces)
    starts = np.asarray([s for s, _e in pieces], dtype=np.int64)
    ends = np.asarray([e for _s, e in pieces], dtype=np.int64)
    anchor = end - 1
    at = np.asarray(np.searchsorted(starts, anchor, side='right'), dtype=np.int64) - 1
    ok = (at >= 0) & (anchor < ends[np.maximum(at, 0)]) if len(pieces) else np.zeros(anchor.size, dtype=bool)
    if not bool(np.all(ok)):
        raise ValueError('有留下的批的時窗不在任何一段時段裡（程式錯誤）。')
    return [int(k) for k in at.tolist()]


def holdout_parts(seq_ids, scored_ids, model_train_ids, *, period_of=None, skip_first: bool = True) -> dict:
    """「這段資料上的預測成績」的序列，給 fs.holdout_sequence（Q1 (b)；B 必修 8）：order＝['model:' + s for s in model_train_ids]＋
    seq_ids（這段資料留下的全部批，依時間）；train_ids＝前面那一段（只給全期平均：一律是建模用的批）；period_of＝和 seq_ids 同順序的
    段編號（segments_of 的輸出；None＝全部同一段）；skip_first 時**每一段的第一批**都不評（這段資料裡、同一段內沒有前一批）；
    valid_ids＝evaluated_ids＝scored_ids 依 seq_ids 的順序、拿掉那幾批；dropped_ids＝seq_ids 裡其他的批（建模時用過、指標算不出、
    各段的第一批：只當下一批的「前一批化驗值」）。first_skipped＝因為是一段的第一批而被拿掉的批號（本來就不評的批不算）。
    skip_first=False 是 Q1 (a)（設計原文，只留給測試對照）。

    Raises:
        ValueError: scored_ids 不是 seq_ids 的子集；period_of 的長度和 seq_ids 不同。
    """
    seq = [str(s) for s in seq_ids]
    scored = {str(s) for s in scored_ids}
    if not scored <= set(seq):
        raise ValueError('要評的批不在這段資料留下的批裡（程式錯誤）。')
    period = [0] * len(seq) if period_of is None else list(period_of)
    if len(period) != len(seq):
        raise ValueError('段編號和批數不同（程式錯誤）。')
    firsts: set = set()
    if skip_first:
        for i, s in enumerate(seq):
            if (i == 0 or period[i] != period[i - 1]) and s in scored:
                firsts.add(s)
    valid = [s for s in seq if s in scored and s not in firsts]
    keep = set(valid)
    train = ['model:' + str(s) for s in model_train_ids]
    return {'order': train + seq, 'train_ids': train, 'dropped_ids': [s for s in seq if s not in keep],
            'valid_ids': valid, 'evaluated_ids': list(valid), 'first_skipped': [s for s in seq if s in firsts]}
