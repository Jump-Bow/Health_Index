"""切批配方 ``BatchRecipe`` 與 ``apply_recipe``（2026-10 AF2；施工圖 docs/handoff/specs/W3a.md §4.9、§5.5；設計 §2.8）。

白話：配方把「怎麼從原始資料算出每批的製程指標」全部記下來；審查與即時一律呼叫 ``apply_recipe``，它內部就是
``lab_batches`` ＋ ``batch_indicator_matrix``，**和建模時是同一段程式**（使用者要求照同一套做法算，requirements_v1.md §8
第 1 題）。

- 欄位分三類（W3a §4.9 不變式 2）：(i) 參與計算——``batch_rule`` 全部欄位、``features.params``／``stats``／``selected``、
  ``intervals``；(ii) 只做相容檢查——``data.sample_seconds``、``value_kind``、``stamp``、``stamp_recorded``、``item``、
  ``timezone``、``features.units``；(iii) 只是出處紀錄——其餘（含 ``routine_used``、``split``，以及 AF6 存成模型時填的五段
  ``selection``、``gold``、``model``、``labels``、``validation``：第⑦關採用的指標與成績、合格基準與依據、模型種類與折法、四個
  標籤與版本、驗證結果與看過成績後改了幾次；施工圖 W3b §3.3、§4.2。五段要嘛全空〔切批配方〕、要嘛全有〔存成模型的配方〕）。
- ``apply_recipe`` 的取列一律照**這份資料自己的**時間標記（``source.stamp``）；``trim_frac`` 明寫傳給
  ``batch_indicator_matrix``（lab-v1 是 0），不靠它預設的 0.05。
- JSON 來回（``json.dumps``→``json.loads``）後 ``recipe_from_dict(recipe_to_dict(r)) == r``；不認得的欄位、較新版的配方一律
  擋下（不默默忽略）。``recipe_version=2`` 第一次落檔在 AF6；W3b／AF6 在 ``BatchRecipe`` 加 selection、gold、model、labels、
  validation（預設 None）。模型算法另記在 ``model.algorithm``（``MODEL_ALGORITHM``；讀檔時只要在這一版認得的清單
  ``MODEL_ALGORITHMS`` 裡，P2-B1 升版後舊模型照舊算法讀得回來；切批算法 ``algorithm``＝``lab-v1`` 不變）。

確定性、無 LLM（Rule 5）。隔離：本模組屬 batch_avm 套件——主告警路徑不得 import。
"""

from __future__ import annotations

import copy
import dataclasses
import re
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from ..preprocess.batch_features import batch_indicator_matrix
from .lab_batches import ALGORITHM, STAMPS, LabRule, LabSource, _iso, _no_set, _parse_intervals, lab_batches

RECIPE_VERSION = 2          # 設計 §2.8：本流程先用掉 2（P2-B2、B3 要在這個 v2 上加欄位或升 v3）
STATS = ('mean', 'std', 'min', 'max', 'range', 'median', 'count', 'cv')   # 8 種（使用者 2026-10-31 晚間：筆數也可勾）
FROM_RECIPE: Any = object()  # 哨兵：apply_recipe 的區間「用配方記的」
_STAT_TEXT = '平均、標準差、最小、最大、全距、中位數、筆數、變異係數'
# 模型算法（AF6，W3b §1.3 第 10 點、§4.7）：新存的模型寫 MODEL_ALGORITHM；讀檔時看「在不在這一版認得的清單裡」。清單只能往後加、
# 不能刪或改已有的值（刪了，存過的模型就讀不回來）。P2-B1 已落地：v2＝兩項距離檢查（指標之間的關係、指標整體離中心多遠）都用
# 建模批輪流留出定界限（以化驗切批時依時間的連續塊；降維時關係在原特徵空間、整體距離看保留的全部方向）、leverage 在 PLS 模型
# 用到的成分上算、批數夠時另在全部指標上算（取聯集）；v1 模型照舊算法讀、照舊算法算
MODEL_ALGORITHM = 'batch-avm-v2'                    # P2-B1（新存的模型；和 mapping.ALGORITHM 同值）
MODEL_ALGORITHMS = ('batch-avm-v1', 'batch-avm-v2')  # 只能往後加（W3b §4.7）：v1＝AF6 存的、P2-B1 之前的算法
MAPPING_KINDS = ('pls', 'gpr', 'ridge')  # 配方 model.mapping_kind 認得的模型種類；只能往後加（刪了，存過的模型就讀不回來）。ridge：F2
RECORD_KEYS = ('selection', 'gold', 'model', 'labels', 'validation')   # 存成模型時填的五段（第三類，只是紀錄）
_KEYS = ('recipe_version', 'algorithm', 'data', 'batch_rule', 'features', 'intervals', 'routine_used', 'split') + RECORD_KEYS
_GOLD_KEYS = ('ids', 'excluded', 'basis', 'by')
_MODEL_KEYS = ('mapping_kind', 'cv_fold_mode', 'cv_folds', 'alpha', 'n_train', 'n_features', 'reduced', 'algorithm')
_LABEL_KEYS = ('line', 'product', 'part', 'item', 'name', 'version', 'model_id', 'created_at', 'created_by')
_VALIDATION_KEYS = ('fingerprint', 'parts', 'log', 'first_seen', 'current', 'changes_after_validation', 'n_changes',
                    'n_changes_at_validation', 'n_settings', 'n_validations', 'coverage', 'valid_flagged', 'g1_flagged',
                    'manual_excluded', 'unused_after_modeling', 'interleaved', 'skipped_nonfinite')
_LOG_KEYS = ('key', 'entry_id')
_DATA_KEYS = ('kind', 'dataset', 'snapshot_id', 'data_sha256', 'title', 'machine', 'item', 'unit', 'sample_seconds',
              'timezone', 'value_kind', 'value_kind_confirmed', 'stamp', 'stamp_recorded', 'time_source',
              'has_mode_column')
_FEATURE_KEYS = ('params', 'units', 'descriptions', 'stats', 'selected')
_INTERVAL_KEYS = ('modeling', 'excluded')


@dataclass(frozen=True)
class BatchRecipe:
    """切批與每批特徵的做法（W3a §4.9）。時間一律 UTC ISO；容器一律 list／dict（JSON 來回後相等）。"""
    data: dict              # 資料來源（_DATA_KEYS）
    batch_rule: LabRule
    features: dict          # params、units、descriptions、stats、selected
    intervals: dict         # modeling（[[起, 迄], …] 或 None＝整份）、excluded
    routine_used: dict | None = None   # 輸出：b0_minutes、phase_used、median_minutes（with_outputs 填）
    split: dict | None = None          # 輸出：time_split 的結果（AF4 確認 Gold 後填）
    # W3b／AF6：存成模型時填（with_record），第三類（只是紀錄），apply_recipe 不讀；五段要嘛全空、要嘛全有（_check_record）
    selection: dict | None = None      # 第⑦關採用的指標與評分摘要（feature_select；AF5a／AF5b 的其他鍵原樣）
    gold: dict | None = None           # 合格基準：ids、excluded、basis、by
    model: dict | None = None          # 模型種類、折法、K、alpha、建模批數、指標數、是否降維、模型算法
    labels: dict | None = None         # 線別、產品別、料號別、化驗項目、名稱、版本、model_id、保存時間與保存人
    validation: dict | None = None     # 第⑧關的驗證結果與看過成績後改了幾次（W3b §4.6）
    recipe_version: int = RECIPE_VERSION
    algorithm: str = ALGORITHM


def _exact_keys(d: Any, keys: tuple, what: str) -> None:
    if not isinstance(d, dict):
        raise ValueError(f'{what}要是一組設定。')
    extra = sorted(str(k) for k in set(d) - set(keys))
    if extra:
        raise ValueError(f"配方有這一版不認得的項目：{'、'.join(extra)}。")
    missing = [k for k in keys if k not in d]
    if missing:
        raise ValueError(f"配方少了這些項目：{'、'.join(missing)}（{what}）。")


_NAME_EXAMPLE = {'params': '["P01"]', 'stats': '["mean"]', 'selected': '["P01__mean"]'}


def _names(value: Any, what: str, key: str, *, json_list: bool = False) -> list:
    """一串名稱（參數、統計量、選的特徵）→ list[str]，每一項要是文字。一個字串本身（會被拆成一個一個字）白話擋下
    （2026-11 AF2 修正回合 F6）。``build_recipe`` 和 ``lab_batches`` 一樣收可迭代的（list、tuple、``pd.Index``、numpy 陣列、
    generator…；最後一輪 G2），但集合（set、frozenset）沒有固定順序，兩邊都擋（``_no_set``，主代理擇定）；``json_list=True``
    （讀存檔的配方）只收清單。錯誤訊息的例子照 ``key``（統計量寫 ["mean"]）。"""
    example = _NAME_EXAMPLE[key]
    if isinstance(value, (str, bytes)):
        raise ValueError(f'{what}要是清單（例如 {example}），不是一個字串。')
    _no_set(value, what)
    if json_list and not isinstance(value, (list, tuple)):
        raise ValueError(f'{what}要是清單（例如 {example}）。')
    try:
        items = list(value)
    except TypeError:
        raise ValueError(f'{what}要是清單（例如 {example}）。') from None
    out = []
    for v in items:
        if not isinstance(v, str):
            raise ValueError(f'{what}裡每一項都要是文字（收到 {v!r}）。')
        out.append(str(v))
    return out


_DATA_TYPES = {  # 配方的資料來源每個欄位的型別（F6：型別不對時白話擋下，不留給之後出英文的轉型錯誤）
    'kind': 'str', 'dataset': 'str', 'snapshot_id': 'str?', 'data_sha256': 'str?', 'title': 'str?', 'machine': 'str',
    'item': 'str', 'unit': 'str?', 'sample_seconds': 'seconds', 'timezone': 'str?', 'value_kind': 'str?',
    'value_kind_confirmed': 'bool?', 'stamp': 'stamp', 'stamp_recorded': 'bool', 'time_source': 'str',
    'has_mode_column': 'bool'}


def _check_data(data: dict) -> None:
    for key, kind in _DATA_TYPES.items():
        v = data[key]
        if kind == 'seconds':
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not np.isfinite(float(v)) or float(v) <= 0:
                raise ValueError('配方的資料來源取樣間隔（data.sample_seconds）要是大於 0 的數字（秒）。')
        elif kind == 'stamp':
            if v not in STAMPS:
                raise ValueError('配方的 data.stamp 只能是 start、end 或 instant。')
        elif kind in ('bool', 'bool?'):
            if not (isinstance(v, bool) or (kind == 'bool?' and v is None)):
                raise ValueError(f"配方的 data.{key} 要是 true 或 false{'（或 null）' if kind == 'bool?' else ''}。")
        elif not (isinstance(v, str) or (kind == 'str?' and v is None)):
            raise ValueError(f"配方的 data.{key} 要是文字{'（或 null）' if kind == 'str?' else ''}。")


def _check_features(params: list, stats: list, selected: list, x_columns=None) -> None:
    if x_columns is not None:
        unknown = [p for p in params if p not in x_columns]
        if unknown:
            raise ValueError(f"這份資料沒有這些製程參數：{'、'.join(unknown)}。")
    dup = sorted({p for p in params if params.count(p) > 1})
    if dup:
        raise ValueError(f"製程參數不能重複：{'、'.join(dup)}。")
    for s in stats:
        if s not in STATS:
            raise ValueError(f'不認得的統計量「{s}」；只能是{_STAT_TEXT}。')
    dup = sorted({s for s in stats if stats.count(s) > 1})
    if dup:
        raise ValueError(f"統計量不能重複：{'、'.join(dup)}。")
    allowed = {f'{p}__{s}' for p in params for s in stats}
    bad = [c for c in selected if c not in allowed]
    if bad:
        raise ValueError(f"選的特徵不在「參數 × 統計量」裡：{'、'.join(bad)}。")
    dup = sorted({c for c in selected if selected.count(c) > 1})
    if dup:
        raise ValueError(f"選的特徵不能重複：{'、'.join(dup)}。")


def _iso_intervals(intervals) -> list:
    return [[_iso(a), _iso(b)] for a, b in _parse_intervals(intervals)]


def build_recipe(source: LabSource, rule: LabRule, params=(), stats=(), *, modeling=None, excluded=(),
                 selected=()) -> BatchRecipe:
    """從資料來源與設定建配方（W3a §4.9）。``data`` 從 ``source`` 抄；``features.units``、``descriptions`` 只抄選定參數的；
    傳進來的 tuple 一律存成 list；區間存成 UTC ISO。``'count'`` 照收。

    Raises:
        ValueError: 參數不在這份資料或重複；統計量不認得或重複；選的特徵不在參數 × 統計量裡；區間沒有時區或起 ≥ 迄。
        TypeError: rule 不是 LabRule。
    """
    if not isinstance(rule, LabRule):
        raise TypeError('batch_rule 要是 LabRule（程式錯誤）。')
    params_l, stats_l, selected_l = (_names(params, '製程參數', 'params'), _names(stats, '統計量', 'stats'),
                                     _names(selected, '選的特徵', 'selected'))
    _check_features(params_l, stats_l, selected_l, source.x_columns)
    data = {'kind': str(source.kind), 'dataset': str(source.name), 'snapshot_id': source.snapshot_id,
            'data_sha256': source.data_sha256, 'title': source.title, 'machine': str(source.machine),
            'item': str(source.item), 'unit': source.unit, 'sample_seconds': float(source.sample_seconds),
            'timezone': source.timezone, 'value_kind': source.value_kind,
            'value_kind_confirmed': None if source.value_kind_confirmed is None else bool(source.value_kind_confirmed),
            'stamp': str(source.stamp), 'stamp_recorded': bool(source.stamp_recorded),
            'time_source': str(source.time_source), 'has_mode_column': bool(source.has_mode_column)}
    features = {'params': params_l, 'units': {p: source.units[p] for p in params_l if p in source.units},
                'descriptions': {p: source.descriptions[p] for p in params_l if p in source.descriptions},
                'stats': stats_l, 'selected': selected_l}
    intervals = {'modeling': None if modeling is None else _iso_intervals(modeling),
                 'excluded': _iso_intervals(excluded or ())}
    return BatchRecipe(data=data, batch_rule=rule, features=features, intervals=intervals)


def recipe_to_dict(recipe: BatchRecipe) -> dict:
    """配方 → JSON 安全的 dict（W3a §4.9 的樣子）。"""
    return {'recipe_version': recipe.recipe_version, 'algorithm': recipe.algorithm, 'data': copy.deepcopy(recipe.data),
            'batch_rule': recipe.batch_rule.to_dict(), 'features': copy.deepcopy(recipe.features),
            'intervals': copy.deepcopy(recipe.intervals), 'routine_used': copy.deepcopy(recipe.routine_used),
            'split': copy.deepcopy(recipe.split), **{k: copy.deepcopy(getattr(recipe, k)) for k in RECORD_KEYS}}


def recipe_from_dict(d: dict) -> BatchRecipe:
    """dict → 配方；鍵不多不少、版本與算法要對、規則與特徵照 ``build_recipe`` 的檢查。

    Raises:
        ValueError: 較新版的配方（「這個模型是較新版的程式存的…」）、不是這一版的配方、不認得的切批算法、多或少了項目、
            規則或特徵不合規則（白話）。
    """
    if not isinstance(d, dict):
        raise ValueError('配方要是一組設定。')
    version = d.get('recipe_version')
    if isinstance(version, int) and not isinstance(version, bool) and version > RECIPE_VERSION:
        raise ValueError(f'這個模型是較新版的程式存的（配方 {version}），這一版讀不懂；請更新程式。')
    if version != RECIPE_VERSION or isinstance(version, bool):
        raise ValueError(f'不是這一版的配方（配方 {version}）。')
    _exact_keys(d, _KEYS, '配方')
    if d['algorithm'] != ALGORITHM:
        raise ValueError(f"這一版程式不認得切批算法「{d['algorithm']}」。")
    _exact_keys(d['data'], _DATA_KEYS, '資料來源')
    _exact_keys(d['features'], _FEATURE_KEYS, '特徵')
    _exact_keys(d['intervals'], _INTERVAL_KEYS, '區間')
    _check_data(d['data'])
    rule = LabRule.from_dict(d['batch_rule'])
    f = d['features']
    params, stats, selected = (_names(f[k], f'配方的 features.{k} ', k, json_list=True)
                               for k in ('params', 'stats', 'selected'))
    _check_features(params, stats, selected)
    for k in ('units', 'descriptions'):
        if not isinstance(f[k], dict):
            raise ValueError(f'配方的 features.{k} 要是一組設定。')
    modeling, excluded = d['intervals']['modeling'], d['intervals']['excluded']
    if modeling is not None and not isinstance(modeling, (list, tuple)):
        raise ValueError('配方的建模區間（intervals.modeling）要是清單，或 null（整份資料都是建模區間）。')
    if not isinstance(excluded, (list, tuple)):  # 參與計算的欄位：null 不默默當成「沒有排除」（F6）
        raise ValueError('配方的排除區間（intervals.excluded）要是清單；沒有排除時寫空清單 []。')
    intervals = {'modeling': None if modeling is None else _iso_intervals(modeling), 'excluded': _iso_intervals(excluded)}
    for k in ('routine_used', 'split'):
        if d[k] is not None and not isinstance(d[k], dict):
            raise ValueError(f'配方的 {k} 要是一組設定或空的。')
    for k in RECORD_KEYS:
        if d[k] is not None and not isinstance(d[k], dict):
            raise ValueError(f'配方的 {k} 要是一組設定或空的。')
    features = {'params': params, 'units': dict(f['units']), 'descriptions': dict(f['descriptions']), 'stats': stats,
                'selected': selected}
    sections = {k: copy.deepcopy(d[k]) for k in RECORD_KEYS}
    _check_record(sections, data=d['data'], features=features, split=d['split'], routine_used=d['routine_used'])
    return BatchRecipe(data=copy.deepcopy(d['data']), batch_rule=rule, features=features, intervals=intervals,
                       routine_used=copy.deepcopy(d['routine_used']), split=copy.deepcopy(d['split']), **sections)


_HEX32 = re.compile(r'[a-f0-9]{32}')
_HEX64 = re.compile(r'[a-f0-9]{64}')


def _whole_at_least(v: Any, low: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= low


def _text_len(v: Any, low: int, high: int, *, strip: bool = True) -> bool:
    return isinstance(v, str) and low <= len(v.strip() if strip else v) <= high


def _check_record(sections: dict, *, data: dict, features: dict, split: Any, routine_used: Any) -> None:
    """存成模型的五段（W3b §3.3 第 5 點；``with_record`` 與 ``recipe_from_dict`` 共用；全部白話 ValueError）。五段全空＝切批配方
    （第②關的草稿、第④關的配方），通過；有任何一段就要五段都有，而且分割點、例行時刻與每批特徵的做法都在。"""
    vals = [sections.get(k) for k in RECORD_KEYS]
    if all(v is None for v in vals):
        return
    filled: list[dict] = [v for v in vals if isinstance(v, dict)]
    if len(filled) != len(RECORD_KEYS):
        raise ValueError('存成模型的配方要五段（selection、gold、model、labels、validation）都有，不能只記一部分。')
    if not isinstance(split, dict) or not isinstance(routine_used, dict) or not features.get('stats') \
            or not features.get('selected'):
        raise ValueError('存成模型的配方少了分割點、例行時刻或每批特徵的做法。')
    sel, gold, model, labels, val = filled
    selected = sel.get('selected')
    if not isinstance(selected, list) or not all(isinstance(c, str) for c in selected) or 'scores' not in sel \
            or not (sel['scores'] is None or isinstance(sel['scores'], dict)):
        raise ValueError('配方的 selection 要有 selected（指標清單）與 scores（成績或 null）。')
    if len(set(selected)) != len(selected) or set(selected) != set(features['selected']):
        raise ValueError('配方的 selection.selected 和 features.selected 不同（第⑦關採用的指標要和模型的特徵一樣）。')
    _exact_keys(gold, _GOLD_KEYS, '配方的 gold')
    ids, excluded = gold['ids'], gold['excluded']
    if not isinstance(ids, list) or not ids or not all(isinstance(s, str) for s in ids):
        raise ValueError('配方的 gold.ids 要是合格基準的批號清單（不能是空的）。')
    if not isinstance(excluded, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in excluded.items()):
        raise ValueError('配方的 gold.excluded 要是「批號 → 排除原因」。')
    if set(ids) & set(excluded):
        raise ValueError('配方的 gold：同一批不能既是合格基準又被排除。')
    if not _text_len(gold['basis'], 1, 10**6) or not _text_len(gold['by'], 1, 10**6):
        raise ValueError('配方的 gold 要有確認依據與確認人。')
    _exact_keys(model, _MODEL_KEYS, '配方的 model')
    if model['mapping_kind'] not in MAPPING_KINDS or model['cv_fold_mode'] not in ('interleaved', 'time_block'):
        raise ValueError('配方的 model：模型種類只能是 pls、gpr 或 ridge，折法只能是 interleaved 或 time_block。')
    if not (model['cv_folds'] is None or _whole_at_least(model['cv_folds'], 2)):
        raise ValueError('配方的 model.cv_folds 要是 2 以上的整數，或 null（沒有可信範圍）。')
    alpha = model['alpha']
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)) or not 0 < float(alpha) < 1:
        raise ValueError('配方的 model.alpha 要在 0 和 1 之間。')
    if not _whole_at_least(model['n_train'], 2) or model['n_features'] != len(features['selected']) \
            or not isinstance(model['reduced'], bool):
        raise ValueError('配方的 model：建模批數至少 2、指標數要和 features.selected 一樣、reduced 要是 true 或 false。')
    if model['algorithm'] not in MODEL_ALGORITHMS:
        raise ValueError(f"這一版程式不認得模型算法「{model['algorithm']}」。")
    _exact_keys(labels, _LABEL_KEYS, '配方的 labels')
    if not all(_text_len(labels[k], 1, 40) for k in ('line', 'product', 'part')):
        raise ValueError('配方的 labels：線別、產品別、料號別各 1～40 字。')
    if labels['item'] != data['item']:
        raise ValueError('配方的 labels.item 要和資料來源的化驗項目相同。')
    if not _text_len(labels['name'], 1, 100, strip=False):
        raise ValueError('配方的 labels.name（模型名稱）要 1～100 字。')
    if not _whole_at_least(labels['version'], 1):
        raise ValueError('配方的 labels.version 要是 1 以上的整數。')
    if not isinstance(labels['model_id'], str) or not _HEX32.fullmatch(labels['model_id']):
        raise ValueError('配方的 labels.model_id 要是 32 位小寫十六進位。')
    if not _text_len(labels['created_at'], 1, 10**6) or not _text_len(labels['created_by'], 1, 40):
        raise ValueError('配方的 labels 要有保存時間與保存人（保存人 1～40 字）。')
    _exact_keys(val, _VALIDATION_KEYS, '配方的 validation')
    fp, changes, n_changes = val['fingerprint'], val['changes_after_validation'], val['n_changes']
    if not isinstance(fp, str) or not _HEX64.fullmatch(fp):
        raise ValueError('配方的 validation.fingerprint 要是 64 位十六進位。')
    if not isinstance(changes, list) or not _whole_at_least(n_changes, 0) or n_changes != len(changes):
        raise ValueError('配方的 validation.n_changes 要等於 changes_after_validation 的筆數。')
    if not _whole_at_least(val['n_validations'], n_changes + 1):
        raise ValueError('配方的 validation.n_validations 至少要比 n_changes 多 1（第一次驗證不算改設定）。')
    if not _whole_at_least(val['n_changes_at_validation'], 0) or val['n_changes_at_validation'] > n_changes:
        raise ValueError('配方的 validation.n_changes_at_validation 要在 0～n_changes 之間。')
    if not _whole_at_least(val['n_settings'], 1) or val['n_settings'] > n_changes + 1:
        raise ValueError('配方的 validation.n_settings 要在 1～n_changes＋1 之間。')
    current, first = val['current'], val['first_seen']
    if not isinstance(current, dict) or current.get('fingerprint') != fp or not isinstance(first, dict):
        raise ValueError('配方的 validation.current 要是這次驗證那一筆（指紋要相同），first_seen 要是一筆紀錄。')
    log = val['log']
    _exact_keys(log, _LOG_KEYS, '配方的 validation.log')
    if not isinstance(log['key'], list) or len(log['key']) != 3 or not all(isinstance(k, str) for k in log['key']):
        raise ValueError('配方的 validation.log.key 要是 3 個字串（資料集名稱、機台、化驗項目）。')
    if not isinstance(log['entry_id'], str) or not _HEX32.fullmatch(log['entry_id']) \
            or log['entry_id'] != current.get('id'):
        raise ValueError('配方的 validation.log.entry_id 要是 32 位小寫十六進位，而且等於 current.id。')


def _kind_text(value_kind, stamp) -> str:
    from ..deploy.data_workspace import TIME_STAMP_AT, VALUE_KINDS
    kind = VALUE_KINDS.get(str(value_kind), str(value_kind))
    where = f'時間標在{TIME_STAMP_AT[stamp]}' if stamp in TIME_STAMP_AT else '當時值'
    return f'{kind}，{where}'


def _compatibility(source: LabSource, recipe: BatchRecipe) -> list:
    """相容檢查（W3a §4.9 第 1 步）：擋下＝ValueError；只提醒＝回 warnings。"""
    data = recipe.data
    if float(source.sample_seconds) != float(data['sample_seconds']):
        raise ValueError(f"這份資料的取樣間隔（{float(source.sample_seconds):g} 秒）和建模時（{float(data['sample_seconds']):g} 秒）"
                         '不同；同一個統計量代表的時間長度不同，不能照這份配方算。')
    warns: list = []
    mine, theirs = bool(source.stamp_recorded), bool(data['stamp_recorded'])
    if mine and theirs:
        if source.value_kind != data['value_kind'] or source.stamp != data['stamp']:
            raise ValueError(f"這份資料的取值方式（{_kind_text(source.value_kind, source.stamp)}）和建模時"
                             f"（{_kind_text(data['value_kind'], data['stamp'])}）不同；同一個統計量代表的東西不同，"
                             '不能照這份配方算。')
    elif mine != theirs:
        warns.append({'code': 'value_kind_unrecorded',
                      'text': '這份資料和建模時有一邊沒有記錄取值方式，無法確認兩邊的製程資料是同一種取值；時窗照這份資料自己的'
                              '時間標記取。'})
    params = list(recipe.features['params'])
    missing = [p for p in params if p not in source.x_columns]
    if missing:
        raise ValueError(f"這份資料沒有配方用到的製程參數：{'、'.join(missing)}（不同名稱的對應在審查頁做）。")
    units = recipe.features.get('units') or {}
    differ = [f'{p}（建模時 {units[p]}，這份資料 {source.units[p]}）' for p in params
              if units.get(p) and source.units.get(p) and str(units[p]) != str(source.units[p])]
    if differ:
        raise ValueError(f"這幾個製程參數的單位和建模時不同：{'、'.join(differ)}；系統不自動換算，不能照這份配方算。")
    if str(source.item) != str(data['item']):
        warns.append({'code': 'item_differs',
                      'text': f"這份資料的化驗項目是「{source.item}」，建模時是「{data['item']}」；請確認是同一種化驗。"})
    zone = recipe.batch_rule.timezone
    if str(source.timezone or '').casefold() != str(zone).casefold():
        # 規則的時區是配方選的（不一定是建模那份資料記錄的時區），所以不寫「建模時是…」（F7）
        warns.append({'code': 'timezone_differs',
                      'text': f'例行時刻照配方的時區（{zone}）算，和這份資料記錄的時區（{source.timezone}）不同；'
                              '請確認例行時刻要用哪個時區算。'})
    return warns


def apply_recipe(source: LabSource, recipe: BatchRecipe, *, modeling=FROM_RECIPE, excluded=FROM_RECIPE,
                 keep=('usable',)) -> dict:
    """照配方從資料重算批與每批特徵（W3a §4.9）：相容檢查 → ``lab_batches`` → （有統計量時）``batch_indicator_matrix``。

    Args:
        source: 要算的資料（``lab_source``）。
        recipe: 配方。
        modeling, excluded: 沒給（``FROM_RECIPE``）＝用配方記的區間（重算建模批）；審查（AF7）傳自己的時段。
        keep: 同 ``lab_batches``（審查傳 ``KEEPABLE``）。

    Returns:
        ``lab_batches`` 的結果，另加 ``recipe_warnings``；``stats`` 非空時加 ``xs``（每批特徵，``trim_frac`` 明寫）與
        ``xs_cols``（依 params × stats 的欄名，與精靈 convert_cells 的 xs、xs_cols 同名同義）；``selected`` 非空時加
        ``xs_selected_cols``。例行時刻一律用配方的時區算；取列一律用這份資料自己的時間標記。

    Raises:
        ValueError: 取樣間隔不同；兩邊都記了取值方式而取值方式或時間標記不同；缺參數；兩邊都有單位而不同（白話、點名）。
    """
    warns = _compatibility(source, recipe)
    params = list(recipe.features['params'])
    stats = list(recipe.features['stats'])
    selected = list(recipe.features['selected'])
    mod = recipe.intervals['modeling'] if modeling is FROM_RECIPE else modeling
    exc = recipe.intervals['excluded'] if excluded is FROM_RECIPE else excluded
    res = lab_batches(source, recipe.batch_rule, params, modeling=mod, excluded=exc, keep=keep)
    if stats:
        cols = [f'{p}__{s}' for p in params for s in stats]
        xs = batch_indicator_matrix(res['X'], res['spans'], params, stats=tuple(stats),
                                    trim_frac=recipe.batch_rule.trim_frac)
        if not res['spans']:  # 0 批時 batch_indicator_matrix 回 0×0 的表：補上同樣的欄、0 列，xs[xs_cols] 才不會 KeyError（F5）
            xs = pd.DataFrame({**{c: pd.Series(dtype=np.int64) for c in ('batch', 'start', 'end', 'len')},
                               **{c: pd.Series(dtype=float) for c in cols}})
        res['xs'] = xs
        res['xs_cols'] = cols
    if selected:
        res['xs_selected_cols'] = list(selected)
    res['recipe_warnings'] = warns
    return res


def _plain(x: Any) -> Any:
    """numpy 整數與浮點、tuple 一律轉成 Python 的 int、float、list（json.dumps 遇到 np.int64 會丟錯；JSON 來回後才相等）。"""
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return float(x)
    return x


def with_outputs(recipe: BatchRecipe, result: dict, split: dict | None = None) -> BatchRecipe:
    """回新配方：``routine_used``＝{b0_minutes, phase_used: [[slot, phase_minutes, phase_source], …], median_minutes}、
    ``split``（W3a §4.9）。``apply_recipe`` 不讀這兩個（例行時刻與 b0 一律從資料重算）；它們是紀錄（T-W3a-20 核對）。
    AF9 即時沒有「整份資料」可算 φ0 時改用 ``routine_used.b0_minutes``（留給 AF9a）。"""
    slots = result['slots']
    used = {'b0_minutes': _plain(result['summary']['b0_minutes']),
            'phase_used': [[int(s), float(p), str(src)] for s, p, src in
                           zip(slots['slot'], slots['phase_minutes'], slots['phase_source'])],
            'median_minutes': _plain(result['summary']['phase']['median_minutes'])}
    return dataclasses.replace(recipe, routine_used=used, split=None if split is None else _plain(split))


def with_features(recipe: BatchRecipe, stats, selected) -> BatchRecipe:
    """回新配方：features.stats＝第⑤關的統計量、features.selected＝模型的特徵欄（W3b §3.3；交接 AF4、AF5a 的 features 欄）。照
    build_recipe 的檢查（_names、_check_features：stats ⊂ STATS、selected ⊂ 參數 × 統計量、不重複；集合擋下）。"""
    params = list(recipe.features['params'])
    stats_l, selected_l = _names(stats, '統計量', 'stats'), _names(selected, '選的特徵', 'selected')
    _check_features(params, stats_l, selected_l)
    features = copy.deepcopy(recipe.features)
    features.update(stats=stats_l, selected=selected_l)
    return dataclasses.replace(recipe, features=features)


def with_record(recipe: BatchRecipe, *, selection, gold, model, labels, validation) -> BatchRecipe:
    """回新配方：填五段模型紀錄（每段先 _plain：numpy 轉 Python、tuple 轉 list），再 _check_record。apply_recipe 不讀這五段。"""
    sections = {k: _plain(v) for k, v in zip(RECORD_KEYS, (selection, gold, model, labels, validation))}
    _check_record(sections, data=recipe.data, features=recipe.features, split=recipe.split,
                  routine_used=recipe.routine_used)
    return dataclasses.replace(recipe, **sections)


def normalize_intervals(modeling, excluded) -> dict:
    """畫面存的區間 → 配方的寫法 {"modeling": None 或 [[UTC ISO, UTC ISO], …], "excluded": […]}（與 build_recipe 同一個
    _iso_intervals）；第⑨關比對「畫面上的框選和模型的配方一樣嗎」用。"""
    return {'modeling': None if modeling is None else _iso_intervals(modeling), 'excluded': _iso_intervals(excluded or ())}
