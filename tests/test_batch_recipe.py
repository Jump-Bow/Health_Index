"""AF2（施工圖 docs/handoff/specs/W3a.md 第 2.1 版 §4.9）切批配方 BatchRecipe 與 apply_recipe WHY 測試（Rule 9）。

WHY 總述：使用者要求審查與即時「照同一套做法算」（requirements_v1.md §8 第 1 題）。配方把「怎麼從原始資料算出每批的製程
指標」全部記下來，審查、即時一律呼叫 apply_recipe（內部就是 lab_batches＋batch_indicator_matrix，和建模時同一段程式）。
這些測試在下列任一情況回來時必須失敗：配方存檔再讀回來算出不同的批或特徵、配方記了卻沒傳給計算的欄位（悄悄用預設值）、
batch_indicator_matrix 的預設修剪 5% 混進來、取樣間隔或取值方式不同的資料被默默套用、不認得的欄位或較新版的配方被默默
忽略、精靈或審查頁繞過 apply_recipe 自己組切批參數。

新模組在測試裡才取（``importlib``），未改的程式上每條各自紅在 ``ModuleNotFoundError``（W3a §6.0）。既有測試沒有配方相關的
測試；``batch_indicator_matrix`` 的修剪本身由 test_batch_features.py::test_indicator_matrix_trim_uniform 涵蓋，本檔只測
「配方路徑有傳 0」。
"""
import ast
import importlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import lab_fixtures as fx

TZ = 'Asia/Taipei'
START = '2025-01-01'
_ROOT = Path(__file__).resolve().parents[1]


def _lb():
    return importlib.import_module('health_index.batch_avm.lab_batches')


def _rc():
    return importlib.import_module('health_index.batch_avm.recipe')


def _ls():
    return importlib.import_module('health_index.batch_avm.lab_source')


def _rule(**kw):
    kw.setdefault('timezone', TZ)
    return _lb().LabRule(**kw)


def _m(day, hhmm='04:00'):
    h, m = hhmm.split(':')
    return int(day) * 1440 + int(h) * 60 + int(m)


def _local(day, hhmm='04:00'):
    return pd.Timestamp(START) + pd.Timedelta(minutes=_m(day, hhmm))


def _t(day, hhmm='04:00'):
    return _local(day, hhmm).tz_localize(TZ).tz_convert('UTC')


def _grid(first_day, last_day, **kw):
    g0 = (pd.Timestamp(START) + pd.Timedelta(days=first_day)).strftime('%Y-%m-%d')
    return fx.process_grid(days=last_day - first_day + 1, start=g0, **kw), g0


def _codes(warnings):
    return {w['code'] for w in warnings}


# ---------------------------------------------------------------- T-W3a-20

@pytest.mark.parametrize('extent', ['fixed', 'between'])
def test_recipe_round_trip_recomputes_identical_batches_ids_and_xstar(tmp_path, monkeypatch, extent):
    """T-W3a-20 WHY：審查與建模用兩份程式、或配方漏記一個設定，就會「各算各的」（使用者要求照同一套做法算，requirements_v1.md
    §8 第 1 題）；配方存成 JSON 再讀回來、清快取重讀、重新匯入成另一個資料版本 id，同一份資料都要算出同樣的批號、時窗、y、
    每批特徵（同一台電腦、同一個環境逐值相同，W3a §4.9 不變式 1）；AF7 的「建模時用過」靠批號認得出同一批。
    既有測試沒有覆蓋（新功能）。"""
    from health_index.deploy import workspace_datasets as wsd
    lb, rc, ls = _lb(), _rc(), _ls()
    monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', str(tmp_path / 'ws'))
    wsd.clear_cache()
    smp = fx.lab_schedule(0, days=45, hhmm='04:00', jitter_minutes=30, extras_per_week=2.0, missing_frac=0.05)
    grid, _g0 = _grid(-1, 44)
    grid, _left = fx.place_lab(grid, smp)
    _store, rec, names = fx.own_snapshot(tmp_path / 'ws', grid)
    src = ls.lab_source(names['L1'])
    rule = lb.default_rule(src, extent=extent)
    assert rule.extent == extent and rule.cadence_minutes == 1440.0
    modeling = [[_t(-1, '00:00').isoformat(), _t(40, '00:00').isoformat()]]
    selected = ['P01__mean', 'P02__std', 'P03__count']
    r = rc.build_recipe(src, rule, fx.PARAMS, ('mean', 'std', 'count'), modeling=modeling, selected=selected)
    a = rc.apply_recipe(src, r)
    assert a['rule'] == rule.to_dict() and a['summary']['extent'] == extent  # 照配方的規則算（含批的範圍，M56）
    assert a['intervals']['modeling'] == modeling and a['intervals']['excluded'] == []  # 沒給區間＝用配方記的
    split = lb.time_split(a)
    r = rc.with_outputs(r, a, split)
    r2 = rc.recipe_from_dict(json.loads(json.dumps(rc.recipe_to_dict(r))))
    assert r2 == r
    wsd.clear_cache()
    b = rc.apply_recipe(ls.lab_source(names['L1']), r2)
    assert b['batch_ids'] == a['batch_ids'] and len(b['batch_ids']) > 20
    assert b['spans'] == a['spans'] and np.array_equal(b['y'], a['y'])
    pd.testing.assert_frame_equal(b['xs'], a['xs'], check_exact=True)
    pd.testing.assert_frame_equal(b['slots'], a['slots'], check_exact=True)
    assert lb.time_split(b) == split and b['xs_cols'] == a['xs_cols'] and b['xs_selected_cols'] == selected
    used = r2.routine_used
    assert [[int(s), float(p), str(src_)] for s, p, src_ in
            zip(b['slots']['slot'], b['slots']['phase_minutes'], b['slots']['phase_source'])] == used['phase_used']
    assert b['summary']['b0_minutes'] == used['b0_minutes'] and r2.split == split
    _store, rec2, names2 = fx.own_snapshot(tmp_path / 'ws', grid, descriptions={'P01': '主進料流量'}, title='lab')
    assert rec2['id'] != rec['id']
    c = rc.apply_recipe(ls.lab_source(names2['L1']), r2)
    assert c['batch_ids'] == a['batch_ids']
    pd.testing.assert_frame_equal(c['xs'], a['xs'], check_exact=True)


# ---------------------------------------------------------------- T-W3a-21

def _t21_source():
    """組合夾具（W3a T-W3a-21）：例行第 0～4 天 08:00、第 5～19 天 04:00、第 20～44 天 07:00（第 35 天缺例行、那天 10:00
    一筆加測）；第 26 天 05:00 一筆加測；第 10 天那批 P01 12 格 NaN（132／144 有效）、第 12 天那批 12 列 transition。"""
    g0 = (pd.Timestamp(START) - pd.Timedelta(days=1)).strftime('%Y-%m-%d')
    h10 = fx.row_of(_local(9, '10:00'), start=g0)
    m12 = fx.row_of(_local(11, '10:00'), start=g0)
    grid, _ = _grid(-1, 44, holes=[('P01', h10, h10 + 12)], mode_runs=[(m12, m12 + 12, 'transition')])
    rt = ([_m(d, '08:00') for d in range(5)] + [_m(d) for d in range(5, 20)]
          + [_m(d, '07:00') for d in range(20, 45) if d != 35])
    smp = fx.samples_at(rt + [_m(35, '10:00'), _m(26, '05:00')])
    return fx.source_from_grid(grid, smp)


_BASE_STATS = ('mean', 'min', 'max', 'count')
_BASE_SELECTED = ('P01__mean', 'P02__min')


def _result_fingerprint(res):
    br = res['batch_rows']
    summary = json.dumps(res['summary'], sort_keys=True, default=str)
    return (tuple(br['sample_id']), tuple(br['kind']), tuple(br['reason']),
            tuple(np.round(res['slots']['phase_minutes'].to_numpy(dtype=float), 9)), tuple(res['slots']['phase_source']),
            tuple(res['spans']), summary, res['xs'].to_numpy().tobytes() if 'xs' in res else b'',
            tuple(res.get('xs_selected_cols', ())))


_T21 = [  # (編號, 基準的批的範圍, 規則改哪些, 配方的其他欄改哪些)
    ('cadence', 'fixed', {'cadence_minutes': 720.0}, {}),
    ('extent', 'fixed', {'extent': 'between', 'window_minutes': None}, {}),
    ('window', 'fixed', {'window_minutes': 720.0}, {}),
    ('delay-fixed', 'fixed', {'delay_minutes': 60.0}, {}),
    ('delay-between', 'between', {'delay_minutes': 60.0}, {}),
    ('tol', 'fixed', {'tol_frac': 1 / 24}, {}),
    ('trailing', 'fixed', {'trailing_periods': 5}, {}),
    ('min_n', 'fixed', {'min_n': 2}, {}),
    ('recent_n', 'fixed', {'recent_n': 5}, {}),
    ('per_param_min', 'fixed', {'per_param_min': 0.95}, {}),
    ('min_steady', 'fixed', {'min_steady': 0.95}, {}),
    ('timezone', 'fixed', {'timezone': 'UTC'}, {}),
    ('params', 'fixed', {}, {'params': ('P01', 'P02', 'P04')}),
    ('stats', 'fixed', {}, {'stats': _BASE_STATS + ('std',)}),
    ('selected', 'fixed', {}, {'selected': ('P01__mean',)}),
    ('modeling', 'fixed', {}, {'modeling': [[_t(0, '00:00'), _t(30, '00:00')]]}),
    ('excluded', 'fixed', {}, {'excluded': [[_t(15, '12:00'), _t(16, '00:00')]]}),
]


@pytest.mark.parametrize('name,extent,rule_change,recipe_change', _T21, ids=[x[0] for x in _T21])
def test_every_recipe_field_changes_what_apply_recipe_computes(name, extent, rule_change, recipe_change):
    """T-W3a-21 WHY：配方記了卻沒傳給計算的欄位，存檔看起來完整、重算時卻悄悄用預設值；batch_indicator_matrix 預設修剪 5%，
    漏傳 0 就和建模時不同（P04 是逐列遞增的斜坡：修剪會讓 __count 變 130、__min 多 7 格）。只鎖 W3a §4.9 不變式 2 的第一類
    （參與計算的欄位：每一項單獨改，apply_recipe 的結果都要不同）；第二類由 T-W3a-22 鎖，第三類不參與計算、不測。
    既有測試沒有覆蓋（新功能）。"""
    rc = _rc()
    src = _t21_source()
    base_rule = _rule() if extent == 'fixed' else _rule(extent='between', window_minutes=None)
    kw = dict(params=fx.PARAMS, stats=_BASE_STATS, selected=_BASE_SELECTED, modeling=None, excluded=())
    base = rc.apply_recipe(src, rc.build_recipe(src, base_rule, kw['params'], kw['stats'], modeling=kw['modeling'],
                                                excluded=kw['excluded'], selected=kw['selected']))
    kw2 = {**kw, **recipe_change}
    rule2 = _lb().LabRule.from_dict({**base_rule.to_dict(), **rule_change}) if rule_change else base_rule
    changed = rc.apply_recipe(src, rc.build_recipe(src, rule2, kw2['params'], kw2['stats'], modeling=kw2['modeling'],
                                                   excluded=kw2['excluded'], selected=kw2['selected']))
    assert _result_fingerprint(changed) != _result_fingerprint(base), name
    if name == 'cadence':  # 基準順便核對：P04 每批的最小、最大、筆數＝整個時窗的（配方路徑明寫 trim_frac=0.0）
        X = base['X']
        j = list(fx.PARAMS).index('P04')
        assert len(base['spans']) > 30
        for k, (s, e) in enumerate(base['spans']):
            seg = X[s:e, j]
            assert base['xs']['P04__min'].iloc[k] == seg.min() and base['xs']['P04__max'].iloc[k] == seg.max()
            assert base['xs']['P04__count'].iloc[k] == float(np.isfinite(seg).sum()) == float(e - s)
        assert set(base['batch_rows'].loc[base['batch_rows']['kind'] == 'routine', 'reason']) >= {'usable'}
        # 審查（AF7）走 apply_recipe 時傳自己的區間與 keep：要照呼叫端給的算，不能偷用配方記的
        lb = _lb()
        strict = lb.LabRule.from_dict({**base_rule.to_dict(), 'min_steady': 0.95})  # 第 12 天那批 132／144 穩態 → not_steady
        recipe = rc.build_recipe(src, strict, kw['params'], kw['stats'], selected=kw['selected'])
        mod, exc = [[_t(0, '00:00'), _t(30, '00:00')]], [[_t(15, '12:00'), _t(16, '00:00')]]
        mine = rc.apply_recipe(src, recipe)
        review = rc.apply_recipe(src, recipe, modeling=mod, excluded=exc, keep=lb.KEEPABLE)
        assert review['intervals']['modeling'] == [[a.isoformat(), b.isoformat()] for a, b in mod]
        assert review['intervals']['excluded'] == [[a.isoformat(), b.isoformat()] for a, b in exc]
        assert mine['intervals']['modeling'] is None and mine['intervals']['excluded'] == []
        br = review['batch_rows']
        d12 = br.loc[br['sample_time'] == _t(12), 'sample_id'].iloc[0]
        assert br.loc[br['sample_id'] == d12, 'reason'].iloc[0] == 'not_steady'
        assert d12 in review['batch_ids'] and d12 not in mine['batch_ids']


# ---------------------------------------------------------------- T-W3a-22

def _t22(**kw):
    """第 0～5 天每天 04:00 例行（精確時間時 04:05）；資料記時間加權平均、起點標記、每個參數有單位（W3a T-W3a-22）。"""
    minute = kw.pop('minute', '04:00')
    params = kw.pop('params', fx.PARAMS)
    grid, _ = _grid(-1, 5)
    smp = fx.samples_at([_m(d, minute) for d in range(6)])
    base = dict(value_kind='time_weighted_average', stamp='start', units={p: fx.UNITS[p] for p in params})
    return fx.source_from_grid(grid, smp, params=params, **{**base, **kw})


def test_apply_recipe_refuses_data_that_cannot_follow_the_same_recipe():
    """T-W3a-22 WHY：取樣間隔、取值方式、單位不同時，同一個統計量代表不同的東西（R-18：同一模型評平均值 0 段告警、評當時值
    72 段，report.md:636）；不擋就是把不可比的數字拿來比；缺參數要點名（不同名稱的對應在審查頁做）。只一邊沒記取值方式時
    不擋、提醒；取列一定照這份資料自己的時間標記，不能照配方的（配方記 end、這份資料沒記取值方式而照 start 取：精確時間
    04:05 時兩者取到的列不同）。W3a §4.9 不變式 2 第二類（只做相容檢查）的欄位都在這裡。既有測試沒有覆蓋（新功能）。"""
    rc = _rc()
    src = _t22()
    recipe = rc.build_recipe(src, _rule(), fx.PARAMS, ('mean',))
    assert rc.apply_recipe(src, recipe)['recipe_warnings'] == []
    with pytest.raises(ValueError, match='取樣間隔'):
        rc.apply_recipe(_t22(sample_seconds=300), recipe)
    with pytest.raises(ValueError, match='取值方式'):
        rc.apply_recipe(_t22(stamp='end'), recipe)
    interp = rc.build_recipe(_t22(value_kind='interpolated', stamp='instant'), _rule(), fx.PARAMS, ('mean',))
    with pytest.raises(ValueError, match='取值方式'):
        rc.apply_recipe(_t22(value_kind='snapshot', stamp='instant'), interp)
    with pytest.raises(ValueError, match='P03'):
        rc.apply_recipe(_t22(params=('P01', 'P02', 'P04')), recipe)
    with pytest.raises(ValueError, match='P01'):
        rc.apply_recipe(_t22(units={**fx.UNITS, 'P01': 'kg/h'}), recipe)
    res = rc.apply_recipe(_t22(value_kind=None, stamp_recorded=False), recipe)
    assert _codes(res['recipe_warnings']) == {'value_kind_unrecorded'}
    end_recipe = rc.build_recipe(_t22(stamp='end'), _rule(), fx.PARAMS, ('mean',))
    data = _t22(value_kind=None, stamp_recorded=False, time_source='exact', minute='04:05')
    res = rc.apply_recipe(data, end_recipe)
    assert 'value_kind_unrecorded' in _codes(res['recipe_warnings'])
    br = res['batch_rows']
    row = br[br['sample_time'] == _t(1, '04:05')].iloc[0]
    t = pd.DatetimeIndex(data.frame['timestamp']).tz_convert(TZ).strftime('%d %H:%M')
    assert (t[int(row['row_start'])], t[int(row['row_end']) - 1]) == ('01 04:10', '02 03:50')  # 第 0 天 04:10～第 1 天 03:50
    res = rc.apply_recipe(_t22(item='黏度'), recipe)
    assert _codes(res['recipe_warnings']) == {'item_differs'}
    res = rc.apply_recipe(_t22(timezone='UTC'), recipe)
    assert _codes(res['recipe_warnings']) == {'timezone_differs'}
    assert res['rule']['timezone'] == TZ
    text = res['recipe_warnings'][0]['text']  # 規則時區是配方選的，不一定是「建模那份資料的時區」
    assert '例行時刻照配方的時區（Asia/Taipei）算' in text and '這份資料記錄的時區（UTC）' in text and '建模時' not in text
    routine = res['batch_rows'][res['batch_rows']['kind'] == 'routine']
    assert set(routine['local_time'].str[-5:]) == {'04:00'}  # 例行時刻照配方的時區（台灣）算
    assert rc.apply_recipe(_t22(timezone='asia/taipei'), recipe)['recipe_warnings'] == []  # 不分大小寫


# ---------------------------------------------------------------- T-W3a-23

def test_recipe_rejects_unknown_fields_bad_rules_and_newer_versions():
    """T-W3a-23 WHY：默默忽略不認得的欄位、較新的格式或記了不用的欄位，會用錯的做法重算，或讓配方看起來和計算不符；「筆數」
    是使用者列的 8 種統計量之一（2026-10-31 晚間），擋下它就做不了「兩次例行化驗之間」的用法。既有測試沒有覆蓋（新功能）。"""
    rc = _rc()
    src = _t22()
    r = rc.build_recipe(src, _rule(), fx.PARAMS, rc.STATS)
    assert r.features['stats'] == list(rc.STATS) and 'count' in rc.STATS and len(rc.STATS) == 8
    with pytest.raises(ValueError, match='不認得的統計量'):
        rc.build_recipe(src, _rule(), fx.PARAMS, ('mean', 'mode'))
    with pytest.raises(ValueError):
        rc.build_recipe(src, _rule(), fx.PARAMS, ('mean', 'mean'))
    with pytest.raises(ValueError):
        rc.build_recipe(src, _rule(), fx.PARAMS, ('mean',), selected=('P01__std',))
    d = rc.recipe_to_dict(r)
    assert rc.recipe_from_dict(json.loads(json.dumps(d))) == r
    # 期望值改變（AF6，施工圖 W3b §6 第 3 條）：AF6 起 labels 是配方的欄位（W3a §4.9 預留的五段之一），改用一個真的不認得的鍵；
    # 意圖不變——不認得的欄位擋下、不默默忽略。labels 只填一半的情況由 T-W3b-5 測
    with pytest.raises(ValueError, match='配方有這一版不認得的項目'):
        rc.recipe_from_dict({**d, 'owner': {}})
    with pytest.raises(ValueError, match='較新版的程式'):
        rc.recipe_from_dict({**d, 'recipe_version': 3})
    with pytest.raises(ValueError, match='不是這一版的配方'):
        rc.recipe_from_dict({**d, 'recipe_version': 1})
    with pytest.raises(ValueError, match='lab-v2'):
        rc.recipe_from_dict({**d, 'algorithm': 'lab-v2'})
    bad_rules = [({'trim_frac': 0.05}, '不修剪頭尾'), ({'extent': 'rolling'}, '批的範圍'),
                 ({'extent': 'between', 'window_minutes': 1440.0}, '不用每批長度'),
                 ({'extent': 'fixed', 'window_minutes': None}, '每批長度'), ({'tol_frac': 0.5}, 'tol_frac'),
                 ({'delay_minutes': -1.0}, '延遲不能是負的'), ({'timezone': ''}, '時區')]
    for change, words in bad_rules:
        with pytest.raises(ValueError, match=words):
            rc.recipe_from_dict({**d, 'batch_rule': {**d['batch_rule'], **change}})
    with pytest.raises(ValueError):
        rc.recipe_from_dict({**d, 'batch_rule': {**d['batch_rule'], 'smooth': True}})
    for part in ('data', 'features', 'intervals'):  # 內層多出來的鍵也擋（不默默忽略）
        with pytest.raises(ValueError, match='配方有這一版不認得的項目'):
            rc.recipe_from_dict({**d, part: {**d[part], 'extra_setting': 1}})
    # 型別不對的欄位：白話擋下，說得出是哪一項（不是英文的轉型錯誤、也不是把字串拆成一個一個字）
    with pytest.raises(ValueError, match='取樣間隔'):
        rc.recipe_from_dict({**d, 'data': {**d['data'], 'sample_seconds': '600'}})
    with pytest.raises(ValueError, match='排除區間'):
        rc.recipe_from_dict({**d, 'intervals': {**d['intervals'], 'excluded': None}})  # 參與計算的欄位：空的要寫 []
    with pytest.raises(ValueError, match='建模區間'):
        rc.recipe_from_dict({**d, 'intervals': {**d['intervals'], 'modeling': 'all'}})
    for key, text in (('params', 'P01'), ('stats', 'mean'), ('selected', 'P01__mean')):
        with pytest.raises(ValueError, match=f'features.{key}.*清單'):
            rc.recipe_from_dict({**d, 'features': {**d['features'], key: text}})
    with pytest.raises(ValueError, match='清單'):
        rc.build_recipe(src, _rule(), 'P01', ('mean',))
    with pytest.raises(ValueError, match=r'統計量要是清單（例如 \["mean"\]）'):
        rc.build_recipe(src, _rule(), fx.PARAMS, 'mean')
    # 參數清單和 lab_batches 一樣收任何可迭代的（pd.Index、numpy 陣列、tuple），存成同一份 list[str]
    by_index = rc.build_recipe(src, _rule(), pd.Index(fx.PARAMS), np.array(['mean', 'count']),
                               selected=pd.Index(['P01__mean']))
    assert by_index == rc.build_recipe(src, _rule(), list(fx.PARAMS), ['mean', 'count'], selected=['P01__mean'])
    assert all(type(x) is str for k in ('params', 'stats', 'selected') for x in by_index.features[k])
    assert rc.recipe_from_dict(json.loads(json.dumps(rc.recipe_to_dict(by_index)))) == by_index
    assert rc.build_recipe(src, _rule(), (p for p in fx.PARAMS), iter(['mean', 'count']),
                           selected=(c for c in ['P01__mean'])) == by_index  # generator 照收
    # 集合沒有固定順序（字串的雜湊每次執行都不同）：參數順序與配方 JSON 會跟著變（Rule 5），白話擋下、不默默排序
    for kwargs in (dict(params=set(fx.PARAMS), stats=['mean']), dict(params=fx.PARAMS, stats=frozenset(['mean'])),
                   dict(params=fx.PARAMS, stats=['mean'], selected={'P01__mean'})):
        with pytest.raises(ValueError, match='清單要有固定順序：請用清單或 tuple，不要用集合'):
            rc.build_recipe(src, _rule(), kwargs['params'], kwargs['stats'], selected=kwargs.get('selected', ()))
    with pytest.raises(ValueError, match='stamp_recorded'):
        rc.recipe_from_dict({**d, 'data': {**d['data'], 'stamp_recorded': 'false'}})


# ---------------------------------------------------------------- T-W3b-5（AF6：存成模型的配方的五段）

def _model_sections(recipe) -> dict:
    """合法的五段（第⑨關保存模型時填的樣子；施工圖 W3b §3.3 第 5 點、§4.1）。"""
    sel = list(recipe.features['selected'])
    seen = {'id': 'a' * 32, 'at': '2025-02-01T00:00:00+00:00', 'by': '王小明', 'fingerprint': 'f' * 64,
            'parts': {'split': 'e' * 64, 'gold': ['g1'], 'stats': ['mean', 'std'], 'features': sorted(sel)},
            'status': 'skill', 'n_valid': 23, 'min_r2': 0.5, 'model': {'rmse': 0.4, 'r2': 0.9, 'n': 23},
            'last_value': {'rmse': 1.0, 'r2': 0.1, 'n': 23}, 'mean': {'rmse': 1.1, 'r2': -0.1, 'n': 23}}
    return dict(
        selection={'selected': sel, 'scores': None, 'adopted': 'all', 'groups': {}},
        gold={'ids': ['g1', 'g2'], 'excluded': {'g3': 'manual'}, 'basis': '化驗紀錄 2025-Q1', 'by': '王小明'},
        model={'mapping_kind': 'gpr', 'cv_fold_mode': 'time_block', 'cv_folds': 5, 'alpha': 0.1, 'n_train': 96,
               'n_features': len(sel), 'reduced': False, 'algorithm': 'batch-avm-v1'},
        labels={'line': 'L1', 'product': 'A', 'part': 'P-1', 'item': recipe.data['item'], 'name': 'L1／A／P-1／純度',
                'version': 1, 'model_id': 'b' * 32, 'created_at': '2025-02-01T00:00:00+00:00', 'created_by': '王小明'},
        validation={'fingerprint': 'f' * 64, 'parts': dict(seen['parts']),
                    'log': {'key': ['ws-x-m1', 'L1', '純度'], 'entry_id': 'a' * 32}, 'first_seen': dict(seen),
                    'current': dict(seen), 'changes_after_validation': [], 'n_changes': 0, 'n_changes_at_validation': 0,
                    'n_settings': 1, 'n_validations': 1, 'coverage': {'available': True}, 'valid_flagged': {'n': 0},
                    'g1_flagged': {'n': 0, 'uncalibrated': True}, 'manual_excluded': {'n': 0},
                    'unused_after_modeling': {'m': 0, 'end_local': None}, 'interleaved': {'available': False},
                    'skipped_nonfinite': []})


def test_model_recipe_sections_round_trip_and_cannot_be_half_filled(monkeypatch):
    """T-W3b-5 WHY（W3a §4.9、設計 §2.8）：存成模型的配方是審查與「建模時用過」的依據：記了一半、和模型的特徵對不上、或默默收下
    不認得的欄位，之後會用錯的做法重算；五段只是紀錄，不能讓 apply_recipe 算出不同的批或特徵。P2-B1 升版後，舊模型要照舊算法讀得
    回來（W3b §1.3 第 10 點；審查 A 必修 6：寫成「不等於現在的算法就擋」，升版後歷史分析會整排讀不出來）。既有 T-W3a-23 只測切批
    配方（「不認得的統計量」由它測，不重複）。"""
    import copy
    rc, lb = _rc(), _lb()
    src = _t22()
    cut = rc.build_recipe(src, _rule(), fx.PARAMS, ())
    res = rc.apply_recipe(src, cut)
    feat = rc.with_features(cut, ['mean', 'std'], ['P01__mean', 'P02__std'])
    assert feat.features['stats'] == ['mean', 'std'] and feat.features['selected'] == ['P01__mean', 'P02__std']
    out = rc.with_outputs(feat, res, lb.time_split(res))
    full = rc.with_record(out, **_model_sections(out))
    d = rc.recipe_to_dict(full)
    assert rc.recipe_from_dict(json.loads(json.dumps(d))) == full
    assert all(rc.recipe_to_dict(feat)[k] is None for k in rc.RECORD_KEYS)          # 切批配方：五段全空也讀得回來
    assert rc.recipe_from_dict(json.loads(json.dumps(rc.recipe_to_dict(feat)))) == feat
    a, b = rc.apply_recipe(src, feat), rc.apply_recipe(src, full)                   # 五段不參與計算
    assert a['batch_ids'] == b['batch_ids'] and a['spans'] == b['spans']
    pd.testing.assert_frame_equal(a['xs'], b['xs'])

    def broken(change) -> dict:
        bad = copy.deepcopy(d)
        change(bad)
        return bad

    def drop_created_by(x):
        del x['labels']['created_by']

    cases = [
        (lambda x: [x.__setitem__(k, None) for k in ('selection', 'gold', 'model', 'validation')], '五段'),
        (drop_created_by, '少了'),
        (lambda x: x['labels'].__setitem__('owner', 'x'), '不認得'),
        (lambda x: x['labels'].__setitem__('item', '黏度'), '化驗項目'),
        (lambda x: x['labels'].__setitem__('version', 0), 'version'),
        (lambda x: x['model'].__setitem__('algorithm', 'batch-avm-v9'), '不認得模型算法'),
        (lambda x: x['selection'].__setitem__('selected', ['P01__mean']), 'selection.selected'),
        (lambda x: x['validation'].__setitem__('n_changes', 1), 'n_changes'),
        (lambda x: x['validation'].__setitem__('n_validations', 0), 'n_validations'),
        (lambda x: x['validation']['log'].__setitem__('entry_id', 'c' * 32), 'entry_id'),
        (lambda x: x.__setitem__('split', None), '分割點'),
        # F2（施工圖 specs/F2.md §6 第 4 條）：認得的模型種類多一種（ridge），清單只能往後加；不認得的照樣擋
        (lambda x: x['model'].__setitem__('mapping_kind', 'svm'), '模型種類'),
    ]
    for change, words in cases:
        with pytest.raises(ValueError, match=words):
            rc.recipe_from_dict(broken(change))
    # F2：採用「係數縮小」存的模型，配方的 model.mapping_kind 是 ridge，要讀得回來（不然存好的模型打不開）
    back = rc.recipe_from_dict(json.loads(json.dumps(broken(lambda x: x['model'].__setitem__('mapping_kind', 'ridge')))))
    assert back.model == {**full.model, 'mapping_kind': 'ridge'} and back.selection == full.selection
    with pytest.raises(ValueError, match='五段'):
        rc.with_record(out, selection=None, gold=None, model=None, labels=_model_sections(out)['labels'],
                       validation=None)
    # 認得的算法是一張只能往後加的清單：P2-B1 落地時加一個、新存的換成新的，舊算法的模型照樣讀得回來
    monkeypatch.setattr(rc, 'MODEL_ALGORITHMS', ('batch-avm-v1', 'batch-avm-v2'))
    monkeypatch.setattr(rc, 'MODEL_ALGORITHM', 'batch-avm-v2')
    assert rc.recipe_from_dict(json.loads(json.dumps(d))).model['algorithm'] == 'batch-avm-v1'


# ---------------------------------------------------------------- T-W3a-24

_CUTTERS = ('lab_batches', 'lab_windows', 'classify_lab_samples', 'select_in_intervals', 'assign_routine')
_CUT_ALLOWED = {'src/health_index/batch_avm/lab_batches.py', 'src/health_index/batch_avm/recipe.py'}


def _cutter_calls(source: str, rel: str) -> list[str]:
    """以化驗切批的五個函式（``Name.id`` 或 ``Attribute.attr``）在這段程式碼裡被呼叫的位置。"""
    hits = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, 'id', None)
            if name in _CUTTERS:
                hits.append(f'{rel}:{node.lineno}: {name}')
    return hits


def test_lab_batches_are_cut_only_through_apply_recipe():
    """T-W3a-24 WHY：審查、即時若各自組 lab_batches 的參數，會漏帶延遲、容許這類設定，算出和建模時不同的批；這條把「照同一套
    做法」從慣例變成結構（W3a §4.9 不變式 3）：以化驗切批的函式只能在 lab_batches.py 與 recipe.py 裡被呼叫（AF7 的「沒有化驗
    時的每天固定時窗」因此要寫在這兩個檔，W3a §1.2）。既有測試沒有覆蓋（現在的程式上是綠的，守門）。"""
    hits = []
    for base in ('frontend', 'src/health_index'):
        for path in sorted((_ROOT / base).rglob('*.py')):
            rel = path.relative_to(_ROOT).as_posix()
            if rel not in _CUT_ALLOWED:
                hits += _cutter_calls(path.read_text(encoding='utf-8'), rel)
    assert hits == []
    assert _cutter_calls('def f(src, rule):\n    return lb.lab_batches(src, rule)\n', 'x.py') == ['x.py:2: lab_batches']
    assert _cutter_calls('from x import assign_routine\nassign_routine(a, b, c)\n', 'y.py') == ['y.py:2: assign_routine']
    assert _cutter_calls('def f(src, r):\n    return rc.apply_recipe(src, r)\n', 'z.py') == []
