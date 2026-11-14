"""AF7：審查頁（畫面叫「驗證」）——拿已保存的品質模型驗證建模時沒用到的資料（施工圖 docs/handoff/specs/W3c.md 第 2.1 版 §5；
設計 docs/handoff/designs/analyst_flow/design_v1.md §2.9；使用者 2026-10-31 第 2 題「另一個頁面用建好的模型驗證沒訓練到的資料」）。

WHY 總述（Rule 9）：審查頁要回答「這個模型在沒訓練到的資料上準不準、製程有沒有偏」。重算每批特徵若不是和建模同一段程式、把建模用過
的批算進成績、讓第一批拿幾十批以前的「前一批化驗值」當基準、照這段資料的成績決定要不要顯示預測值，或跨線時不提醒、單位不同照算，
畫面就會把沒有預測力的模型說成能用、把線的差異說成製程問題。

新模組（health_index.batch_avm.audit、frontend.batch_audit）與 store 的新函式都在測試裡才取（importlib），未改的程式上每條紅在
「沒有這個模組／函式」；改字的地方紅在斷言。要走精靈建模與保存的照既有寫法 ``import test_batch_wizard_lab as wl``（和
``import lab_fixtures as fx`` 同一種：tests/ 在 sys.path 上、pytest 已載入的同一個模組）。存檔一律寫 tmp_path；審查頁的 FOLDER 用
monkeypatch。畫面互動與外觀另標 NOT VERIFIED-visual（施工圖 §7 由第二位驗證者走）。
"""
import hashlib
import importlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
import pytest
from dash import html, no_update
from dash.development.base_component import Component

import lab_fixtures as fx
import test_batch_avm_isolation as iso
import test_batch_store as tbs
import test_batch_wizard_lab as wl
from frontend import batch_overview as bo
from frontend import batch_wizard as bw
from health_index.batch_avm import feature_select as fs
from health_index.batch_avm import lab_batches as lb
from health_index.batch_avm import recipe as rc
from health_index.batch_avm.mapping import fit_batch_model, score_batches
from health_index.config import DEFAULT
from health_index.y_history import YHistoryMonitor

pred_root = wl.pred_root      # 「可預測」格點版的資料夾（環境變數指到這次測試的資料夾）
val_logs = wl.val_logs        # 第⑧關的驗證紀錄換到 tmp_path/logs（W3b §5.0）
TZ = wl.TZ
IDENT = {'P01': 'P01', 'P02': 'P02', 'P03': 'P03'}
QMAP = {'P01': 'Q01', 'P02': 'Q02', 'P03': 'Q03'}
Q_UNITS = {'Q01': 't/h', 'Q02': '°C', 'Q03': 'bar'}
LABELS = {'line': 'L1', 'product': 'A', 'part': 'P-1'}
EMPTY = {'modeling': [], 'excluded': []}
# 用語段落（施工圖開頭）列的詞的聯集：主畫面（工程細節以外）不得出現
JARGON = ('T²', 'SPE', 'leverage', 'PLS', 'GPR', 'golden', 'Ŷ', 'G1', 'G2', 'G3', 'GSI', 'CV+', 'CP-band', '誠實最壞覆蓋',
          '≥80%', 'batch-avm-v1', 'batch-avm-v2', 'P2-B1')
# 時段（當地時間）照審查 A 實測時用的框（施工圖 §2.7 A e2、m_runner、v2_runner、v3_runner）：「第 a～b 天」以日曆日數，第 1 天＝
# 2025-01-01；化驗在每天 04:00，時窗是化驗前 24 小時，所以框到某天 00:00 為止時，那天取樣的批不在框裡
MODEL_BOX = ('2025-01-01 00:00', '2025-03-22 00:00')       # 第②關框第 1～80 天（建 64、驗 15，A 實測）
FEW_BOX = ('2025-01-01 00:00', '2025-02-20 00:00')         # 只框第 1～50 天（建 40、驗 9，A 實測）
LATER = ('2025-03-22 00:00', '2025-05-01 00:00')           # 審查第 81～119 天
AFTER_FEW = ('2025-02-20 00:00', '2025-05-01 00:00')       # 審查第 51～119 天
EARLY = ('2025-01-01 00:00', '2025-03-02 00:00')           # 審查第 1～60 天（全是建模用過的批）
DAY95 = ('2025-04-05 00:00', '2025-04-06 00:00')           # 排除區間第 95 天
MODEL_EXCLUDED = ('2025-01-31 00:00', '2025-02-02 00:00')  # T-W3c-21：建模時的排除區間（A 原型用的）
N_TR, N_VA = 120, 30                                       # 批層級：模型的資料＝前 150 批（建 120、驗 30），審查後 150 批


def _au():
    return importlib.import_module('health_index.batch_avm.audit')


def _bat():
    return importlib.import_module('frontend.batch_audit')


def _st():
    return importlib.import_module('health_index.batch_avm.store')


def _box(start, end):
    """當地時間（台灣）的 [起, 迄) → 區間的寫法（UTC ISO）。"""
    return [[bo.to_utc_iso(start, TZ), bo.to_utc_iso(end, TZ)]]


def _period(span=None, excluded=None):
    return {'modeling': _box(*span) if span else [], 'excluded': _box(*excluded) if excluded else []}


def _page(monkeypatch, tmp_path):
    """審查頁與歷史分析都看 tmp_path/batch_analyses（精靈第⑨關的保存也寫這裡）。回 (frontend.batch_audit, 資料夾)。"""
    folder = tmp_path / 'batch_analyses'
    wl._to_folder(monkeypatch, folder)
    bat = _bat()
    monkeypatch.setattr(bat, 'FOLDER', str(folder))
    return bat, folder


def _saved_model(monkeypatch, q, *, boxes, stats=('mean', 'std')):
    """照精靈走到第⑨關保存一個品質模型（第⑦關直接用 fit_from_job，wl._direct_model）：回 (model_id, 切批的 token)。"""
    tok, job, gold, model = wl._direct_model(monkeypatch, q, boxes=boxes, stats=stats)
    vtok, shown = wl._validate(monkeypatch, model, tok, job, gold)
    assert vtok is not None, wl._text(shown)
    saved = wl._finish(monkeypatch, model, vtok, wl._screen(q, tok, job, gold, boxes=boxes, stats=list(stats)))
    assert saved[0] == 'analysis', saved
    return saved[1], tok


def _click(monkeypatch, bat, button):
    monkeypatch.setattr(bat, 'ctx', SimpleNamespace(triggered_id=button, triggered=[{'value': 1}]))


def _callback_entry(name):
    from frontend.demo_app import app
    return next(c for c in app.callback_map.values() if c.get('callback') and c['callback'].__name__ == name)


def _inputs(name):
    return [(str(i['id']), i['property']) for i in _callback_entry(name)['inputs']]


def _writers(output):
    """寫 output（「元件.屬性」）的 callback 名稱。"""
    from frontend.demo_app import app
    names = set()
    for c in app.callback_map.values():
        if not c.get('callback'):
            continue
        outs = c['output'] if isinstance(c['output'], (list, tuple)) else [c['output']]
        if output in {f'{o.component_id}.{o.component_property}' for o in outs}:
            names.add(c['callback'].__name__)
    return names


def _downstream(start):
    """從 start（「元件.屬性」）被改起，callback 一路會觸發的 callback 名稱（只沿 callback 的輸出走；使用者的點擊不算）。"""
    from frontend.demo_app import app
    entries = [c for c in app.callback_map.values() if c.get('callback')]
    seen, names, todo = set(), set(), [start]
    while todo:
        prop = todo.pop()
        if prop in seen:
            continue
        seen.add(prop)
        for c in entries:
            if prop in {f"{i['id']}.{i['property']}" for i in c['inputs']}:
                names.add(c['callback'].__name__)
                outs = c['output'] if isinstance(c['output'], (list, tuple)) else [c['output']]
                todo.extend(f'{o.component_id}.{o.component_property}' for o in outs)
    return names


def _main_strings(node) -> list:
    """主畫面（摺起來的「工程細節」以外）的每一段字。"""
    if isinstance(node, html.Details):
        return []
    if isinstance(node, str):
        return [node]
    if isinstance(node, Component):
        return _main_strings(getattr(node, 'children', None))
    if isinstance(node, (list, tuple)):
        return [s for c in node for s in _main_strings(c)]
    return []


def _seq(parts):
    return fs.holdout_sequence(parts['order'], train_ids=parts['train_ids'], dropped_ids=parts['dropped_ids'],
                               valid_ids=parts['valid_ids'], evaluated_ids=parts['evaluated_ids'])


def _batch_model(X, y):
    """第⑦⑧關的批層級版：前 120 批建模（依時間的 CV+，同精靈）、接著 30 批是建模時的驗證批（第⑧關同一組函式）。回 (模型, 建模時的成績)。"""
    cols = [f'P{j:02d}__mean' for j in range(X.shape[1])]
    m = fit_batch_model(X[:N_TR], y[:N_TR], columns=cols, cv_fold_mode='time_block')
    ids = [f'b{i}' for i in range(N_TR + N_VA)]
    seq = fs.holdout_sequence(ids, train_ids=ids[:N_TR], dropped_ids=[], valid_ids=ids[N_TR:], evaluated_ids=ids[N_TR:])
    sc = score_batches(m, X[N_TR:N_TR + N_VA])
    seen = fs.holdout_skill(y[:N_TR + N_VA], seq['eval_idx'], seq['mean_idx'], [b['yhat'] for b in sc['batches']])
    return m, seen


def _batch_audit(m, gy, Xa, ya):
    """審查頁「這段資料上的預測成績」的組法（施工圖 §3.5 第 7 步；只有一段）：score_batches → audit.holdout_parts →
    fs.holdout_sequence → fs.holdout_skill。回 (成績, 每批的 process_flags)。"""
    au = _au()
    sc = score_batches(m, Xa)
    seq_ids = [f'a{i}' for i in range(len(ya))]
    parts = au.holdout_parts(seq_ids, seq_ids, [f't{i}' for i in range(len(gy))])
    seq = _seq(parts)
    yhat = {s: b['yhat'] for s, b in zip(seq_ids, sc['batches'])}
    y_seq = np.r_[np.asarray(gy, dtype=float), np.asarray(ya, dtype=float)]
    hold = fs.holdout_skill(y_seq, seq['eval_idx'], seq['mean_idx'], [yhat[s] for s in parts['evaluated_ids']])
    return hold, [bw.process_flags(b, sc['summary']) for b in sc['batches']]


# ---------------------------------------------------------------- 批層級（T-W3c-1、-2、-10）

def test_line_like_model_on_segment_b_never_claims_predictive_power():
    """T-W3c-1 WHY（設計 §2.9 第 6b 點）：只認得「是哪一段」的模型（化驗值和每個製程指標都無關，「像這條線」）在後面那一段沒有
    預測力，畫面不能說有；這一塊不受建模時的結論影響（建模時沒有預測力也照算）。批層級直接測 20 個種子（A 實測：這段資料 none 19、
    below_last 1；建模時 none 11、below_last 9）。走 run_audit 的版本在 T-W3c-17（收起規則的變異在那裡抓）。既有測試沒有覆蓋（新功能）。"""
    for s in range(20):
        X, y, _seg = fx.line_like_batches(s)
        m, seen = _batch_model(X, y)
        hold, _flags = _batch_audit(m, y[:N_TR], X[N_TR + N_VA:], y[N_TR + N_VA:])
        v = hold['verdict']
        assert seen['verdict']['status'] not in ('skill', 'some_skill'), (s, seen['verdict'])
        assert not v['show_prediction'] and v['status'] in ('none', 'below_last'), (s, v)
        assert hold['n_valid'] == 149 and np.isfinite(hold['model']['rmse']), (s, hold)


def test_predictable_model_on_a_later_period_beats_both_baselines():
    """T-W3c-2 WHY：化驗值真的由製程指標決定時，審查頁要說得出「這段資料上有預測力」（兩個最簡單的猜法都贏）；p=40 走 PLS 那一條
    路（B 建議修 9）。和 T-W3c-1 成對：只測得到「說沒有」的測試，畫面永遠說沒有也會通過。既有測試沒有覆蓋。"""
    for p in (10, 40):
        for s in range(20):
            X, y, _seg = fx.predictable_batches(s, p=p)
            m, _seen = _batch_model(X, y)
            hold, _flags = _batch_audit(m, y[:N_TR], X[N_TR + N_VA:], y[N_TR + N_VA:])
            v = hold['verdict']
            assert v['status'] == 'skill' and v['beats_last'] and v['beats_mean'], (p, s, v)


def test_cross_line_flags_more_process_batches_but_not_more_lab_alarms():
    """T-W3c-10 WHY（設計 §4.2「跨線審查」）：拿 A 線的模型看 B 線（B 線的製程指標整體偏 0.5、化驗值照它自己的關係不跟著動）時，
    製程的差異要看得出來（被標出的批比看 A 線自己的後段多），但化驗值本身的報警不應因此變多。B 線＝另一組種子（s＋1000）的「可預測」
    批（照審查 B fixtures_sim.py 的兩條線；施工圖沒寫 B 線的種子，實作者擇定）。G1 的比較用種子當單位的標準誤（CUSUM 一報就連著報，
    二項標準誤會低估 2.5～5 倍；B 建議修 8）。只測統計性質，沒有對應的變異（施工圖 §10）。既有測試沒有覆蓋。"""
    rows = []
    for s in range(20):
        XA, yA, _ = fx.predictable_batches(s, p=10)
        XB, yB, _ = fx.predictable_batches(s + 1000, p=10)
        m, _seen = _batch_model(XA, yA)
        gy = yA[:N_TR]
        _hA, fA = _batch_audit(m, gy, XA[N_TR + N_VA:], yA[N_TR + N_VA:])
        _hB, fB = _batch_audit(m, gy, XB[N_TR + N_VA:] + 0.5, yB[N_TR + N_VA:])
        g1 = [float(np.mean([bool(p['g1_alarm']) for p in YHistoryMonitor().fit(gy).score(ya)['points']]))
              for ya in (yA[N_TR + N_VA:], yB[N_TR + N_VA:])]
        rows.append({'A': float(np.mean([f['any'] for f in fA])), 'B': float(np.mean([f['any'] for f in fB])),
                     'd': g1[1] - g1[0]})
    assert sum(r['B'] > r['A'] for r in rows) >= 15, rows
    assert np.mean([r['B'] for r in rows]) >= 1.5 * np.mean([r['A'] for r in rows]), rows
    d = np.array([r['d'] for r in rows])
    assert d.mean() <= 2 * d.std(ddof=1) / np.sqrt(len(d)), d


# ---------------------------------------------------------------- 純函式（T-W3c-3、-4、-5）

def test_first_batch_of_every_period_is_not_scored_against_a_stale_previous_batch():
    """T-W3c-3 WHY（Q1 (b)；B 必修 8、2.1 版 B 第 2 輪建議修 1）：建模用的最後一批、或上一段的最後一批，常在幾十批以前；化驗值前後
    相關時拿它當這一段第一批的「前一批化驗值」，基準被拉差、偏袒模型（s3：相關 0.66、這段 10 批時誤差 ×1.106、33% 的機會 ≥ +10%；
    B：兩段各 15 批時只拿掉整段第一批仍有 13.2% 的機會 ≥ +10%）。所以每一段的第一批只當下一批的「前一批化驗值」、不評；段＝這次框的
    時段合併後、再被排除區間切開（相接的框是同一段，不多拿掉一批；框一段而中間排除時分兩段）。全期平均一律用建模用的批。
    既有測試沒有覆蓋（holdout_sequence 的既有測試只測第⑧關的序列）。"""
    au = _au()
    train = [f'm{i}' for i in range(1, 6)]
    seq_ids = ['a1', 'a2', 'a3', 'a4']
    parts = au.holdout_parts(seq_ids, seq_ids, train)                                                    # (a)
    assert parts['first_skipped'] == ['a1'] and parts['train_ids'] == ['model:' + s for s in train]
    assert parts['order'] == ['model:' + s for s in train] + seq_ids and parts['valid_ids'] == ['a2', 'a3', 'a4']
    y = np.array([0.0] * 5 + [10.0, 10.0, 11.0, 12.0])
    seq = _seq(parts)
    base = fs.baselines(y, seq['eval_idx'], seq['mean_idx'])
    assert list(base['last_value']) == [10, 10, 11] and list(base['mean']) == [0, 0, 0]
    old = au.holdout_parts(seq_ids, seq_ids, train, skip_first=False)                                    # 設計原文 Q1 (a)
    old_seq = _seq(old)
    assert old['first_skipped'] == [] and fs.baselines(y, old_seq['eval_idx'], old_seq['mean_idx'])['last_value'][0] == 0
    two = ['a1', 'a2', 'a3', 'b1', 'b2', 'b3']                                                            # (b) 兩段
    pb = au.holdout_parts(two, two, ['m1', 'm2'], period_of=[0, 0, 0, 1, 1, 1])
    assert pb['first_skipped'] == ['a1', 'b1']
    sb = _seq(pb)
    assert [sb['ids'][i] for i in sb['eval_idx']] == ['a2', 'a3', 'b2', 'b3']
    yb = np.array([0.0, 0.0, 10.0, 10.5, 11.0, 30.0, 30.5, 31.0])
    assert list(fs.baselines(yb, sb['eval_idx'], sb['mean_idx'])['last_value']) == [10, 10.5, 30, 30.5]  # b2 的前一批是 b1
    unscored = au.holdout_parts(two, ['a2', 'a3', 'b1', 'b2'], ['m1'], period_of=[0, 0, 0, 1, 1, 1])
    assert unscored['first_skipped'] == ['b1'] and unscored['valid_ids'] == ['a2', 'a3', 'b2']        # a1 本來就不評
    with pytest.raises(ValueError):
        au.holdout_parts(['a1'], ['zz'], ['m1'])                                                          # 要評的批不在序列裡

    def ends(*days):
        return pd.Series(pd.to_datetime([f'2025-01-{d:02d}T04:00:00+00:00' for d in days], utc=True))

    def iso(day):
        return f'2025-01-{day:02d}T00:00:00+00:00'
    six = ['c1', 'c2', 'c3', 'c4', 'c5', 'c6']
    adjacent = au.segments_of(ends(2, 3, 4, 6, 7, 8), [[iso(1), iso(5)], [iso(5), iso(9)]], [])              # (c)
    assert adjacent == [0] * 6
    assert au.holdout_parts(six, six, ['m1'], period_of=adjacent)['first_skipped'] == ['c1']
    split = au.segments_of(ends(2, 3, 4, 7, 8), [[iso(1), iso(9)]], [[iso(5), iso(6)]])                     # (d)
    assert split == [0, 0, 0, 1, 1]
    assert au.segments_of(ends(2, 7), None, [[iso(5), iso(6)]]) == [0, 1] and au.segments_of(ends(2, 7), None, []) == [0, 0]
    # 修正回合 1 S5（V1 VM1）：時窗的迄剛好等於排除區間的起、或剛好等於框的迄（例如框到 04:00）的批照樣歸得到段——錨點是時窗最後
    # 一刻（迄 − 1 奈秒，和 select_in_intervals 同一個）；錨點用迄本身時這兩批落不到任何一段，run_audit 會丟「程式錯誤」
    edge = pd.Series(pd.to_datetime([iso(5), iso(9)], utc=True))
    assert au.segments_of(edge, [[iso(1), iso(9)]], [[iso(5), iso(6)]]) == [0, 1]
    with pytest.raises(ValueError):
        au.segments_of(ends(12), [[iso(1), iso(9)]], [])                                                  # 落不到任何一段：程式錯誤


def test_used_in_model_matches_machine_time_within_one_interval_and_value():
    """T-W3c-4 WHY（設計 §2.9 計算第 3 點、6c）：建模用過的批算進驗證會讓成績偏好看，所以要認得出來：同一台機台、取樣時間差不超過
    1 個取樣間隔（重新匯入或 D5 之後時間不是格點也認得）、化驗值相同；不比值會把別的批當成用過、不比機台會把別條線同一時刻取樣的批
    當成用過。建模時的驗證批、Gold 排除、排除區間裡的批照算並標示；早於建模期間的批標出來。side 一律經 audit.model_side 建
    （手寫 dict 的 side 測不到容許差 M7、M8；A 必修 3）。既有測試沒有覆蓋（新功能）。"""
    au = _au()
    t0 = pd.Timestamp('2025-02-01T00:00:00+00:00').value
    day, sec = 86400 * 10**9, 10**9

    def sid(ns):
        return f'純度@{pd.Timestamp(ns, tz="UTC").isoformat()}#0'
    recipe = SimpleNamespace(data={'machine': 'L1', 'sample_seconds': 600.0},
                             split={'train_ids': [sid(t0), sid(t0 + day), sid(t0 + 2 * day)], 'valid_ids': [sid(t0 + 3 * day)]},
                             gold={'excluded': {sid(t0 + 4 * day): 'outlier'}})
    side = au.model_side(recipe, [50.0, 51.0, 52.0])
    assert side['tol_ns'] == 600 * sec and side['first_ns'] == t0 and side['last_ns'] == t0 + 3 * day
    assert [s for s, _t, _v in side['train']] == recipe.split['train_ids'] and side['gold_excluded'][0][2] == 'outlier'
    with pytest.raises(ValueError):
        au.model_side(recipe, [50.0, 51.0])                                                              # 批數對不上
    spec = [(t0, 50.0, True),                         # (a) 同時同值 → used（也在建模時的排除區間：取 used）
            (t0 + day + 600 * sec, 51.0, False),      # (b) 晚 600 秒（1 個取樣間隔）同值 → used
            (t0 + 2 * day + 1200 * sec, 52.0, False), # (c) 晚 1200 秒 → 不是
            (t0 + day, 49.0, False),                  # (d) 同時不同值 → 不是 used
            (t0 + 3 * day, 70.0, False),              # (f) → valid
            (t0 + 4 * day, 71.0, False),              # (g) → gold_excluded（outlier）
            (t0 + 5 * day, 72.0, True),               # (h) → box_excluded
            (t0 - day, 73.0, False),                  # (i) → 早於建模期間
            # 修正回合 1 S5（V1 VM4）：容許差的兩端都算——(b) 只測到下界，(j) 測上界；差 601 秒（多 1 秒）兩邊都不算
            (t0 + 2 * day - 600 * sec, 52.0, False),  # (j) 早 600 秒同值 → used
            (t0 + day - 601 * sec, 51.0, False),      # (k) 早 601 秒同值 → 不是
            (t0 + day + 601 * sec, 51.0, False)]      # (l) 晚 601 秒同值 → 不是
    rows = pd.DataFrame({'sample_id': [sid(t) for t, _v, _x in spec],
                         'sample_time': pd.to_datetime([t for t, _v, _x in spec], utc=True),
                         'value': [v for _t, v, _x in spec]})
    boxed = [x for _t, _v, x in spec]
    r = au.roles(rows, side, machine='L1', in_model_excluded=boxed)
    assert r['role'] == ['used', 'used', None, None, 'valid', 'gold_excluded', 'box_excluded', None, 'used', None, None], \
        r['role']
    assert r['reason'] == [None] * 5 + ['outlier', None, None, None, None, None]
    assert r['early'] == [False] * 7 + [True, False, False, False]
    assert (r['time_matched'], r['same_values'], r['time_only']) == (4, 3, 1)
    other = au.roles(rows, side, machine='L2', in_model_excluded=boxed)                                  # (e) 機台不同
    assert other['role'] == [None] * 11 and (other['time_matched'], other['same_values'], other['time_only']) == (4, 3, 1)
    assert au.sample_time_ns(sid(t0)) == t0 and au.sample_time_ns('項目@含@的名稱@2025-02-01T00:00:00+00:00#3') == t0
    with pytest.raises(ValueError):
        au.sample_time_ns('不是批號')


def _sources(units_p, units_a, *, days=12):
    """同一組數的兩個資料來源：欄名 P01、P02（建模用的名字）與 A、B（別條線的點位名稱）。"""
    grid = fx.grid_times(days=days)
    X = np.random.default_rng(5).normal(size=(len(grid), 2)) + [10.0, 20.0]
    samples = fx.samples_at([wl._m(d) for d in range(1, days)], values=list(50.0 + np.arange(days - 1)))
    kw = dict(samples=samples, value_kind='time_weighted_average')
    return (fx.direct_source(grid, X, params=('P01', 'P02'), units=units_p, **kw),
            fx.direct_source(grid, X, params=('A', 'B'), units=units_a, **kw))


def test_mapping_renames_columns_and_compares_units_before_apply_recipe():
    """T-W3c-5 WHY（Q2 (b)、主代理擇定 4、5）：別條線的點位名稱不同，要照對應把欄改成模型的參數名才能照配方重算；單位不同時不能默默
    照算（系統不換算），但全形半形與多的空白不算不同（℃ 等於 °C、' t/h ' 等於 't/h'）、大小寫不同要算不同（mS 與 MS 是不同的單位）；
    擋下時要說得出是這份資料的哪一欄、對到模型的哪個參數。正規化後相同的單位要把模型的原文帶進去，recipe._compatibility 逐字比才
    不會又擋下。化驗值的單位也比（_compatibility 不比這一項）。audit.py 不得 import frontend（用 AST 掃，原始碼字串比對會被模組說明
    本身弄紅；A 必修 8）。既有測試沒有覆蓋（新功能）。"""
    au = _au()
    rule = lb.LabRule(timezone=TZ)
    src_p, src_a = _sources({'P01': 't/h', 'P02': '℃'}, {'A': ' t/h ', 'B': '°C'})
    recipe = rc.build_recipe(src_p, rule, ['P01', 'P02'], ['mean', 'std'])
    mapped = au.mapped_source(src_a, {'P01': 'A', 'P02': 'B'}, recipe)
    assert mapped.x_columns == ('P01', 'P02') and mapped.units == {'P01': 't/h', 'P02': '℃'}
    cols = [f'{p}__{s}' for p in ('P01', 'P02') for s in ('mean', 'std')]
    np.testing.assert_array_equal(rc.apply_recipe(mapped, recipe)['xs'][cols].to_numpy(),
                                  rc.apply_recipe(src_p, recipe)['xs'][cols].to_numpy())   # 改名後 X* 逐位相同、_compatibility 不擋
    assert au.mapped_source(src_p, {'P01': 'P01', 'P02': 'P02'}, recipe) is src_p                    # 恆等：原物件
    assert au.default_mapping(recipe, src_a.x_columns) == {'P01': None, 'P02': None}
    assert au.default_mapping(recipe, src_p.x_columns) == {'P01': 'P01', 'P02': 'P02'}
    for mapping, text in (({'P01': 'A'}, au.MAP_MISSING_TEXT.format(names='P02')),
                          ({'P01': None, 'P02': None}, au.MAP_MISSING_TEXT.format(names='P01、P02')),
                          ({'P01': 'A', 'P02': 'A'}, au.MAP_DUP_TEXT.format(col='A', names='P01、P02')),
                          ({'P01': 'A', 'P02': 'Z'}, au.MAP_STRAY_TEXT.format(col='Z'))):
        with pytest.raises(ValueError) as e:
            au.mapped_source(src_a, mapping, recipe)
        assert str(e.value) == text, mapping
    src_ms, src_big = _sources({'P01': 'mS', 'P02': '℃'}, {'A': 'MS', 'B': '°C'})
    with pytest.raises(ValueError) as e:                                                                  # 大小寫不同算不同
        au.mapped_source(src_big, {'P01': 'A', 'P02': 'B'}, rc.build_recipe(src_ms, rule, ['P01', 'P02'], ['mean']))
    assert '模型的「P01」（建模時 mS）對到這份資料的「A」（MS）' in str(e.value) and '不能驗證' in str(e.value)
    _p, src_one = _sources({'P01': 't/h', 'P02': '℃'}, {'A': 't/h'})                                      # 有一邊沒記：不擋
    one = au.mapped_source(src_one, {'P01': 'A', 'P02': 'B'}, recipe)
    assert one.units == {'P01': 't/h'} and len(rc.apply_recipe(one, recipe)['batch_ids']) > 0
    # 修正回合 1 S5（V1 VM11）：同一條線、點位同名，單位一邊寫 ℃、一邊寫 °C——對應是恆等也要改寫成模型的原文，不然 ③ 寫「一致」、
    # ⑤ 卻被 _compatibility 的逐字比擋下
    src_deg, _b = _sources({'P01': 't/h', 'P02': '°C'}, {'A': 't/h', 'B': '°C'})
    with pytest.raises(ValueError):
        rc.apply_recipe(src_deg, recipe)                                                                 # 前提：不改寫會被擋
    deg = au.mapped_source(src_deg, {'P01': 'P01', 'P02': 'P02'}, recipe)
    assert deg is not src_deg and deg.units == {'P01': 't/h', 'P02': '℃'}
    np.testing.assert_array_equal(rc.apply_recipe(deg, recipe)['xs'][cols].to_numpy(),
                                  rc.apply_recipe(src_p, recipe)['xs'][cols].to_numpy())
    same = [('t/h', ' t/h '), ('℃', '°C'), ('m³/h', 'm3/h'), ('kg / h', 'kg  /  h'), ('Ｐａ', 'Pa'), ('%', '％'),
            ('µS/cm', 'μS/cm')]
    assert all(au.unit_key(a) == au.unit_key(b) and au.unit_status(a, b) == 'same' for a, b in same)
    assert [au.unit_status(a, b) for a, b in (('mS', 'MS'), ('t/h', 'T/h'), ('ppm', '%'))] == ['differ'] * 3
    assert au.unit_key(None) is None and au.unit_key('  ') is None
    assert [au.unit_status(None, '%'), au.unit_status('%', ' '), au.unit_status(None, None)] == \
        ['one_missing', 'one_missing', 'both_missing']
    with pytest.raises(ValueError) as e:
        au.check_lab_unit('%', 'ppm')
    assert str(e.value) == au.LAB_UNIT_TEXT.format(a='%', b='ppm')
    au.check_lab_unit('%', '％')
    au.check_lab_unit(None, '%')
    names = [name for _line, name in iso._imports_resolved(Path(au.__file__), 'health_index.batch_avm.audit')]
    assert names and not [n for n in names if n.split('.')[0] == 'frontend'], names


# ---------------------------------------------------------------- 存檔（T-W3c-6、-7）

def _audit_doc(audit_id, model_id='b' * 32, **changes):
    """一份合法的審查報告（施工圖 §4.1 的形狀；results 只放 kind）。"""
    doc = {'schema_version': 2, 'kind': 'batch_audit', 'id': audit_id, 'audit_id': audit_id, 'title': '一次驗證',
           'status': 'historical_analysis', 'published': False, 'limitations': '測試', 'created_at': '2025-05-01T00:00:00+00:00',
           'created_by': '王小明',
           'model': {'model_id': model_id, 'name': '模型', 'version': 1, 'label_key': 'l1\x1fa\x1fp-1\x1f純度', 'labels': {},
                     'algorithm': 'batch-avm-v2', 'model_sha256': 'f' * 64, 'validation_current': {'status': 'skill'},
                     'n_train': 64, 'n_valid': 15},
           'data': {'machine': 'L1'}, 'labels': {'line': 'L1', 'product': 'A', 'part': 'P-1'},
           'cross_line': {'machine_differs': False, 'model_machine': 'L1', 'data_machine': 'L1', 'labels_differ': [],
                          'time_matched': 0, 'same_values': 0, 'time_only': 0},
           'mapping': {'P01': 'P01'}, 'period': {'modeling': None, 'excluded': []}, 'results': {'kind': 'lab_audit'}}
    doc.update(changes)
    return doc


def _v1_zip(folder, old_id):
    v1 = {'schema_version': 1, 'id': old_id, 'title': '舊檔', 'created_at': '2025-01-01T00:00:00+00:00',
          'metadata': {'transform': {'machine': 'A'}}}
    tbs._write_zip(folder / f'{old_id}.zip', {'report.json': json.dumps(v1), 'model.joblib': tbs._payload('舊模型')})


def test_audit_reports_are_saved_report_only_and_read_back_by_kind(tmp_path):
    """T-W3c-6 WHY（施工圖 §3.1、§4.1、§4.2）：審查報告和品質模型放在同一個資料夾：認錯 kind 會讓歷史分析整頁讀不出；寫檔前不確認
    讀得回來，存下的檔下次打不開；檢查失敗留下半個檔會被清單當成壞檔；審查報告沒有模型檔，不能被當成模型載入、也不能覆蓋。「next_version
    不算審查報告」由既有 T-W3b-6 守、「別的 kind 寫不認得」由 §6 第 1 條改過的既有測試守，這裡不重複。既有測試沒有覆蓋（新 kind）。"""
    st = _st()
    from frontend import batch_analysis as archive
    folder = tmp_path / 'batch_analyses'
    aid = 'a' * 32
    assert st.save_audit(folder, audit_id=aid, build=lambda: _audit_doc(aid)) == {'id': aid}
    assert list(tbs._members(folder / f'{aid}.zip')) == ['report.json']                              # 只有 report.json
    assert archive.read_report(folder, aid)['kind'] == 'batch_audit'
    model = tbs._save(folder)
    _v1_zip(folder, 'd' * 32)
    errors: list = []
    listed = {r['id']: r for r in archive.list_reports(folder, errors=errors)}
    assert errors == [] and set(listed) == {aid, model['id'], 'd' * 32}
    with pytest.raises(ValueError, match='不覆蓋'):
        st.save_audit(folder, audit_id=aid, build=lambda: _audit_doc(aid, title='再存一次'))
    assert json.loads(tbs._members(folder / f'{aid}.zip')['report.json'])['title'] == '一次驗證'
    good = _audit_doc(aid)
    broken = [{**good, 'model': {k: v for k, v in good['model'].items() if k != 'model_id'}},
              {**good, 'model': {k: v for k, v in good['model'].items() if k != 'validation_current'}},
              {**good, 'cross_line': ['不是', 'dict']},
              {**good, 'labels': {'line': '', 'product': 'A', 'part': 'P-1'}},
              {**good, 'mapping': {'P01': 3}},
              {**good, 'period': {'modeling': None}}]
    for doc in broken:
        with pytest.raises(ValueError) as e:
            st.check_audit_report(doc, aid)
        assert str(e.value).startswith('驗證紀錄的內容不對（'), doc
    with pytest.raises(ValueError) as e:
        st.check_audit_report({**good, 'results': {'kind': 'lab_audit_v9'}}, aid)
    assert str(e.value) == st.AUDIT_KIND_TEXT.format(kind='lab_audit_v9')                          # 不認得，不是「內容不對」
    assert st.check_audit_report(good, aid) is good
    fresh = tmp_path / 'fresh'
    with pytest.raises(ValueError) as e:
        st.save_audit(fresh, audit_id='c' * 32, build=lambda: _audit_doc('c' * 32, title=''))
    assert '程式錯誤' in str(e.value) and '沒有保存' in str(e.value)
    assert not list(fresh.glob('*.zip')) and not list(fresh.glob('*.tmp'))                          # 不留半個檔
    with pytest.raises(ValueError) as e:
        archive.load_analysis(folder, aid)
    assert str(e.value) == '驗證紀錄沒有模型檔可以載入。'


def test_model_list_reads_json_only_and_read_model_refuses_mismatched_or_broken_files(pred_root, val_logs, monkeypatch,
                                                                                     tmp_path):
    """T-W3c-7 WHY（P2-B1 §4.5；施工圖 §3.1）：模型清單只讀 report.json、不 unpickle（清單一打開就載入每個模型，壞檔或惡意檔都會被
    執行）；載入時模型的算法、指標與建模用的批數要和配方一致，不一致的檔照錯的做法算；壞檔要變成白話的 ValueError（審查頁的
    callback 只接 ValueError，丟別的會整頁出錯；A 建議修）。既有測試沒有覆蓋（新函式）。"""
    st = _st()
    bat, folder = _page(monkeypatch, tmp_path)
    q, _rec = wl._predictable_version(pred_root, 0)
    mid, _tok = _saved_model(monkeypatch, q, boxes=_period(MODEL_BOX))
    _v1_zip(folder, 'd' * 32)
    st.save_audit(folder, audit_id='a' * 32, build=lambda: _audit_doc('a' * 32, model_id=mid))
    path = folder / f'{mid}.zip'
    original = tbs._members(path)
    bad = json.loads(original['report.json'])
    bad['title'] = '和標籤不一致'
    bad_id = 'e' * 32
    tbs._write_zip(folder / f'{bad_id}.zip', {'report.json': json.dumps(bad, ensure_ascii=False),
                                              'model.joblib': original['model.joblib']})
    models, errors = st.list_models(folder)
    assert [r['id'] for r in models] == [mid] and len(errors) == 1 and errors[0].startswith(f'{bad_id}.zip：'), errors
    with monkeypatch.context() as mp:
        mp.setattr(joblib, 'load', lambda *a, **k: (_ for _ in ()).throw(AssertionError('清單不得 unpickle')))
        assert [r['id'] for r in st.list_models(folder)[0]] == [mid]
    assert st.list_models(tmp_path / '沒有這個資料夾') == ([], [])
    report, payload = st.read_model(folder, mid)
    m, cols, gx, gy = payload['model']
    assert report['id'] == mid and len(gx) == len(gy) == len(report['recipe']['split']['train_ids']) == 64
    # 修正回合 1 S4（V1 VM31）：模型檔被改過（改一個位元組、記的摘要沒改）要照原樣說「和保存時記的摘要不符」，不能說成「模型檔讀
    # 不出來」——前者是檔被動過、要從備份找原檔，後者是格式壞了
    flipped = bytearray(original['model.joblib'])
    flipped[len(flipped) // 2] ^= 0xFF
    tbs._write_zip(path, {'report.json': original['report.json'], 'model.joblib': bytes(flipped)})
    with pytest.raises(ValueError) as e:
        st.read_model(folder, mid)
    assert str(e.value) == st.DIGEST_TEXT

    def rewrite(model):
        buf = io.BytesIO()
        joblib.dump({**payload, 'model': model}, buf)
        return buf.getvalue()

    def put(data):
        rep = json.loads(original['report.json'])
        rep['model_sha256'] = hashlib.sha256(data).hexdigest()
        tbs._write_zip(path, {'report.json': json.dumps(rep, ensure_ascii=False), 'model.joblib': data})
    old = joblib.load(io.BytesIO(original['model.joblib']))['model'][0]
    old.algorithm_ = 'batch-avm-v1'
    for model, what in (((old, cols, gx, gy), '計算方法'), ((m, cols[:-1], gx[:, :-1], gy), '指標'),
                        ((m, cols, gx, gy[:-1]), '建模用的批數')):
        put(rewrite(model))
        with pytest.raises(ValueError) as e:
            st.read_model(folder, mid)
        assert str(e.value) == st.MODEL_MISMATCH_TEXT.format(what=what), what
    for data in (b'not a joblib payload', b''):
        put(data)
        with pytest.raises(ValueError) as e:
            st.read_model(folder, mid)
        assert str(e.value).startswith('模型檔讀不出來（') and '請工程師檢查這個檔' in str(e.value), data
    path.write_bytes(b'not a zip at all')
    with pytest.raises(ValueError) as e:
        st.read_model(folder, mid)
    assert str(e.value).startswith('模型檔讀不出來（')
    path.unlink()
    with pytest.raises(ValueError) as e:
        st.read_model(folder, mid)
    assert str(e.value) == st.MODEL_GONE_TEXT


# ---------------------------------------------------------------- 端到端（T-W3c-8、-9、-12、-13、-17～-21）

def test_audit_page_validates_a_later_period_and_marks_batches_used_in_modeling(pred_root, val_logs, monkeypatch, tmp_path):
    """T-W3c-8 WHY（設計 §2.9 第 6b、6c 點、計算第 1、3 點）：審查要和建模用同一段程式算每批特徵（使用者要求照同一套做法）；建模用過
    的批算進驗證，成績會偏好看；比對容許 1 個取樣間隔要在真的資料版本上成立（重新匯入時化驗晚 1 格仍認得、晚 2 格就不是）；保存後
    歷史分析清單看得到、打得開。沒傳審查時段（照模型的建模區間，M13）時 (1) 會評到模型自己的驗證批、「用過 0」照樣抓到（B 更正）。
    既有測試沒有覆蓋（新功能）。"""
    st = _st()
    bat, folder = _page(monkeypatch, tmp_path)
    q, _rec = wl._predictable_version(pred_root, 0)
    mid, _tok = _saved_model(monkeypatch, q, boxes=_period(MODEL_BOX))
    report, payload = st.read_model(folder, mid)
    train, valid = list(report['recipe']['split']['train_ids']), list(report['recipe']['split']['valid_ids'])
    assert (len(train), len(valid), report['results']['holdout']['verdict']['status']) == (64, 15, 'skill')  # 前提（A 實測）
    later = _period(LATER)
    tok1, r1 = bat.run_audit(str(folder), mid, q, IDENT, later, LABELS)                                   # (1)
    assert r1['kind'] == 'lab_audit' and r1['counts']['used'] == 0
    assert r1['audit_holdout']['verdict']['status'] == 'skill', r1['audit_holdout']
    assert r1['first_skipped'] == ['純度@2025-03-22T20:00:00+00:00#0'] and len(r1['first_local']) == 1
    _tok2, r2 = bat.run_audit(str(folder), mid, q, IDENT, EMPTY, LABELS)                                 # (2) 整段
    assert r2['counts']['used'] == len(train) == 64
    role_of = dict(zip(r2['sample_ids'], r2['roles']))
    assert set(valid) <= set(r2['sample_ids']) and all(role_of[s] == 'valid' for s in valid)
    pos = [i for i, role in enumerate(r2['roles']) if role == 'valid']
    np.testing.assert_array_equal(r2['_xstar'][pos], payload['results']['_xstar'])                     # 和模型檔存的 X* 逐位相同
    assert set(r2['sample_ids']).isdisjoint(train) and r2['n_valid_in'] == 15
    kept = rc.apply_recipe(bw.lab_source_for(q), rc.recipe_from_dict(report['recipe']), modeling=None, excluded=[],
                           keep=lb.KEEPABLE)['batch_ids']
    assert len(r2['sample_ids']) == len(kept) - r2['counts']['used'] - r2['counts']['nonfinite']
    assert r2['valid_flagged']['n'] == sum(bw.process_flags(b, r2['summary'])['any'] for b in r2['batches'])
    view2 = bat.audit_view(r2, model_current=report['validation']['current'])
    assert '建模時用過 64 批（不算進驗證）' in wl._text(view2)
    # 修正回合 1 S6（V1 VM75）：這份資料只有一種產品，分不出跨產品的批——寫「—」不寫 0（0 會被讀成「真的沒有跨產品的批」）
    assert r2['counts']['cross'] is None and not r2['has_product']
    assert '跨產品 —' in wl._text(view2) and bat.NO_PRODUCT_NOTE in wl._text(view2)
    with pytest.raises(bat.AuditEmpty) as e:                                                               # (3)
        bat.run_audit(str(folder), mid, q, IDENT, _period(EARLY), LABELS)
    assert bat.ALL_USED_TEXT in str(e.value)
    for minutes, used in ((10, 64), (20, 0)):                                                              # (4)
        late, _r = wl._predictable_version(pred_root, 0, tweak_lab=lambda m, v, k=minutes: ([x + k for x in m], v))
        assert bat.run_audit(str(folder), mid, late, IDENT, EMPTY, LABELS)[1]['counts']['used'] == used, minutes
    key = bat.settings_key(mid, q, IDENT, later, LABELS)
    first = bat.save_audit(str(folder), tok1, by='王小明', title='', current=key)
    assert bat.save_audit(str(folder), tok1, by='王小明', title='', current=key) == first           # 連按兩下：同一份
    # 修正回合 1 S4（V1 VM42）：紀錄存的時段是這次框的時段（交給 apply_recipe 的同一組、照配方的寫法正規化），不是模型的建模區間
    assert st.read_json(folder, first)['period'] == rc.normalize_intervals(*bw._boxes(later))
    options, _value, _message = wl.callback('_batch_history')('analysis', None, None)
    shown = [o['label'] for o in options if '驗證｜' in o['label']]
    assert len(shown) == 1 and shown[0].startswith('驗證｜') and shown[0].count('驗證｜') == 1, shown
    view, error = wl.callback('_batch_open')(first)
    text = wl._text(view)
    assert error == '' and '建模時的驗證（後 2 成，15 批）：' in text, text
    assert f"這次的資料（{r1['audit_holdout']['n_valid']} 批）：" in text


def _rename_q(grid):
    return grid.rename(columns={'P01': 'Q01', 'P02': 'Q02', 'P03': 'Q03'})


def test_cross_line_banner_labels_mapping_and_units(pred_root, val_logs, monkeypatch, tmp_path):
    """T-W3c-9 WHY（設計 §2.9 第 3、4 點、需求檔第 5 題）：拿 A 線的模型看 B 線時沒提示，會把線的差異說成製程問題；別條線點位名稱
    不同就要對應；單位不同不能照算；這一頁畫面叫「驗證」。Q5 (b) 的線別預設在一般操作順序（先選模型、再載入資料）下也要生效，使用者
    自己改過的不蓋（A 必修 9＝B 必修 1）；橫幅只由一個 callback 寫（兩個都寫時舊的線別會蓋掉新的）。④ 的草稿不選參數：跨線時還沒選
    對應也畫得出來（A 第 2 輪必修 1）。修正回合 1：橫幅寫使用者改過的線別（S6），線別填得和模型一樣時改寫兩個機台的名稱、歷史分析
    同一句（B1）；最常見的跨線（化驗值一個都不同）不出現重疊提醒（S2）。既有測試沒有覆蓋（新功能）。"""
    st = _st()
    bat, folder = _page(monkeypatch, tmp_path)
    q, _r = wl._predictable_version(pred_root, 0)
    mid, _tok = _saved_model(monkeypatch, q, boxes=_period(MODEL_BOX))
    q_l2, rec_l2 = wl._predictable_version(pred_root, 1, machine='L2', tweak=_rename_q, units=Q_UNITS)
    recipe = rc.recipe_from_dict(st.read_json(folder, mid)['recipe'])
    labels_l2 = {'line': 'L2', 'product': 'A', 'part': 'P-1'}
    assert _au().default_mapping(recipe, bw.lab_source_for(q_l2).x_columns) == {'P01': None, 'P02': None, 'P03': None}
    with pytest.raises(ValueError) as e:                                                                   # 不給對應
        bat.run_audit(str(folder), mid, q_l2, {'P01': None, 'P02': None, 'P03': None}, EMPTY, labels_l2)
    assert str(e.value) == _au().MAP_MISSING_TEXT.format(names='P01、P02、P03')
    tok, res = bat.run_audit(str(folder), mid, q_l2, QMAP, EMPTY, labels_l2)                              # 給對應：跑完
    assert res['cross_line']['machine_differs'] and res['counts']['used'] == 0
    labels_cb, banner_cb = wl.callback('_ba_labels'), wl.callback('_ba_banner')
    chosen = labels_cb(mid, None, None, None, None, None)                                                   # 先選模型
    assert chosen[:3] == ('L1', 'A', 'P-1')
    loaded, msg = wl.callback('_ba_load')(1, f"ws:{rec_l2['id']}", 'L2', '純度')                          # 再載入資料
    assert loaded and loaded['machine'] == 'L2', msg
    after = labels_cb(mid, loaded, 'L1', 'A', 'P-1', chosen[3])
    assert after[0] == 'L2' and after[3]['line'] == 'L2'
    banner = wl._text(banner_cb('L2', loaded, mid))
    assert bat.BANNER_TEXT.format(model_line='L1', data_line='L2') in banner, banner
    kept = labels_cb(mid, loaded, '二線', 'A', 'P-1', chosen[3])                                            # 使用者改過：不蓋
    assert kept[0] is no_update
    # 修正回合 1 S6（V1 VM39）：橫幅寫使用者改過的線別（不是一律寫機台名稱）
    assert bat.BANNER_TEXT.format(model_line='L1', data_line='二線') in wl._text(banner_cb('二線', loaded, mid))
    # 修正回合 1 B1（V2 建議修 1）：機台不同、線別卻填得和模型一樣時寫兩個機台的名稱——不然橫幅寫成「用「L1」建的，現在拿來看
    # 「L1」的資料」，自相矛盾；歷史分析打開紀錄時是同一句（橫幅只有一個來源），保存後再看一次
    # 修正回合 2 R1（V1 第 2 輪 NM2、NM5）：斷言整句——哪個是模型的機台、哪個是這份資料的不能寫反（現在綠，守的是之後改壞）
    machines = bat.BANNER_MACHINE_TEXT.format(model_machine='L1', data_machine='L2')
    same_line = wl._text(banner_cb('L1', loaded, mid))
    assert machines in same_line and '「L1」建的，現在拿來看「L1」' not in same_line, same_line
    # 修正回合 2 R4（V1 第 2 輪 NM3）：線別只差大小寫、全形半形或前後空白也算「和模型一樣」（比法同三格提醒的 store._norm），照樣寫
    # 兩個機台（現在綠，守的是之後改壞：逐字比的話「 l1 」「Ｌ１」會寫成「用「L1」建的，現在拿來看「l1」的資料」）
    for typed in (' l1 ', 'Ｌ１'):
        assert machines in wl._text(banner_cb(typed, loaded, mid)), typed
    assert not wl._text(banner_cb('L1', bw.load_source(q['source'], 'L1', '純度'), mid))                    # 同一台機台：沒有橫幅
    assert ('ba-q', 'data') in _inputs('_ba_labels') and ('ba-model', 'value') in _inputs('_ba_labels')
    assert _writers('ba-banner.children') == {'_ba_banner'} and 'ba-banner.children' not in wl._outputs('_ba_load')
    assert ('ba-model', 'value') in _inputs('_ba_map_table')                                                # 換模型也重畫
    drawn = wl._named('_ba_map_table', wl.callback('_ba_map_table')(loaded, mid))
    table = drawn['ba-map-table.children']
    assert all(p in wl._text(table) for p in ('P01', 'P02', 'P03')) and bat.MAP_STATUS['none'] in wl._text(table)
    # 實作者補的兩個 callback：手選一欄後那一列的單位與核對跟著換（不然跨線時一直寫「沒有對到」）；換了資料來源、機台或化驗項目，
    # 已載入的那一份清掉（不然畫面寫著這一份、按「驗證」算的是上一份）
    row = wl.callback('_ba_map_row')
    assert row('Q01', {'type': 'ba-map', 'param': 'P01'}, drawn['ba-map-units.data']) == ('t/h', bat.MAP_STATUS['same'])
    assert row(None, {'type': 'ba-map', 'param': 'P01'}, drawn['ba-map-units.data']) == ('—', bat.MAP_STATUS['none'])
    assert wl.callback('_ba_unload')('ws:x', 'L2', '純度') == (None, bat.LOAD_PROMPT)
    key = bat.settings_key(mid, q_l2, QMAP, EMPTY, labels_l2)
    saved = st.read_json(folder, bat.save_audit(str(folder), tok, by='王小明', title='', current=key))
    assert saved['cross_line']['machine_differs'] and saved['labels']['line'] == 'L2' and saved['mapping'] == QMAP
    assert bat.BANNER_TEXT.format(model_line='L1', data_line='L2') in wl._text(bat.audit_report_view(saved))     # B1：同一句
    relabeled = wl._text(bat.audit_report_view({**saved, 'labels': {**saved['labels'], 'line': 'L1'}}))
    assert machines in relabeled and '「L1」建的，現在拿來看「L1」' not in relabeled, relabeled               # R1（NM4）：方向不反
    q_kg, _r = wl._predictable_version(pred_root, 1, machine='L2', tweak=_rename_q, units={**Q_UNITS, 'Q01': 'kg/h'})
    with pytest.raises(ValueError) as e:                                                                   # 單位不同
        bat.run_audit(str(folder), mid, q_kg, QMAP, EMPTY, labels_l2)
    assert '這份資料的「Q01」（kg/h）' in str(e.value) and '模型的「P01」（建模時 t/h）' in str(e.value)
    q_ppm, _r = wl._predictable_version(pred_root, 1, machine='L2', tweak=_rename_q, units=Q_UNITS,
                                        lab={'Y1': {'item': '純度', 'unit': 'ppm', 'invalid_codes': '-9999'}})
    with pytest.raises(ValueError) as e:                                                                   # 化驗值的單位不同
        bat.run_audit(str(folder), mid, q_ppm, QMAP, EMPTY, labels_l2)
    assert str(e.value) == _au().LAB_UNIT_TEXT.format(a='%', b='ppm')
    calls: list = []
    real = rc.apply_recipe
    monkeypatch.setattr(rc, 'apply_recipe', lambda source, r, *a, **k: calls.append(list(r.features['params'])) or real(
        source, r, *a, **k))
    draft = wl._named('_ba_draft', wl.callback('_ba_draft')(loaded, EMPTY, mid))                             # 還沒選對應
    monkeypatch.setattr(rc, 'apply_recipe', real)
    assert calls and all(c == [] for c in calls), calls
    assert wl._text(draft['ba-draft-summary.children']).startswith('這份資料有例行化驗')
    assert len(draft['ba-overview.figure'].data) > 0
    view = bat.audit_view(res, model_current=st.read_json(folder, mid)['validation']['current'])
    # 修正回合 1 S2（V1 VM22、VM23）：最常見的跨線——取樣時間對得上、化驗值一個都不同（k＝0）——三句重疊提醒都不該出現：「碰巧
    # 相同」要 k > 0 才寫；「時間對得上、化驗值不同的其實是建模用過的批」只對同一台機台成立，別條線寫了等於把線的差異說成用過
    cl = res['cross_line']
    assert cl['same_values'] == 0 and cl['time_only'] == cl['time_matched'] > 0, cl
    shown = wl._text(view)
    assert bat.OVERLAP_SAME_LINE.format(data='L2', model='L1', m=cl['time_matched'], k=0) not in shown
    assert bat.OVERLAP_COINCIDENCE.format(m=cl['time_matched'], k=0) not in shown
    assert bat.TIME_ONLY_NOTE.format(j=cl['time_only']) not in shown
    words = [v for k, v in vars(bat).items() if k.isupper() and isinstance(v, str)]
    words += [x for k, v in vars(bat).items() if k.isupper() and isinstance(v, (dict, tuple))
              for x in (v.values() if isinstance(v, dict) else v) if isinstance(x, str)]
    words += [bw.CARD1_AUDIT_PREFIX, bw.CARD1_AUDIT_SHOW, bw.CARD1_AUDIT_TOO_FEW, bw.CARD_G3_WARN_AUDIT, bw.G1_TECH_AUDIT,
              *bw.G2_TEXT_AUDIT.values(), bw.VALIDATE_INTRO, bw.PRED_TEXT['show']]
    words += [wl._text(x) for x in (bat.layout(), view, table, draft['ba-draft-summary.children'], banner, msg)]
    assert not [w for w in words if '審查' in w], [w for w in words if '審查' in w]


def test_nonfinite_and_cross_product_batches_are_handled_with_reasons(pred_root, val_logs, monkeypatch, tmp_path):
    """T-W3c-12 WHY（設計 §2.9 計算第 4、5 點；B 建議修 6）：一批的指標算不出來（整段是 0 的參數，變異係數是 NaN）會讓評分丟錯、整次
    驗證失敗，要剔除並寫原因；跨產品的批只丟掉，使用者就看不到，要照算並標「僅供參考」；沒有運轉狀態欄時，含停機的批數寫 0 會被讀成
    「真的沒有」，要寫「—」。整段是 0 仍是有效值（不算資料不完整）。既有測試沒有覆蓋（新功能）。"""
    st = _st()
    bat, folder = _page(monkeypatch, tmp_path)

    def tweak(grid):
        t = pd.to_datetime(grid['時間'])
        day = ((t - pd.Timestamp('2025-01-01 04:00')) // pd.Timedelta(days=1)).to_numpy(dtype=int)
        grid.loc[(day >= 99) & (day < 101), 'P02'] = 0.0                    # 第 99 天 04:00～第 101 天 04:00（每天 04:00 換日）
        grid.loc[(t >= pd.Timestamp('2025-04-21 12:00')).to_numpy(), '產品'] = 'B'   # 第 110 天 12:00 起產品 B
    q, _r = wl._predictable_version(pred_root, 2, tweak=tweak, mode_column=None)
    mid, _tok = _saved_model(monkeypatch, q, boxes=_period(MODEL_BOX), stats=('mean', 'cv'))
    _t, res = bat.run_audit(str(folder), mid, q, IDENT, _period(LATER), LABELS)
    assert res['skipped_nonfinite'] == [wl._sid(100), wl._sid(101)] and len(res['skipped_local']) == 2
    assert not {wl._sid(100), wl._sid(101)} & set(res['sample_ids']) and len(res['sample_ids']) >= 30
    k = res['sample_ids'].index(wl._sid(111))
    assert bat.ROLE_TEXT['cross_product'] in bat.audit_marks(res, k)
    assert res['counts']['cross'] == 1 and res['has_product'] and not res['has_mode']
    text = wl._text(bat.audit_view(res, model_current=st.read_json(folder, mid)['validation']['current']))
    assert bat.NO_MODE_NOTE in text and '批內含停機或開機穩定期 —' in text and '停機中取樣 —' in text, text
    detail = bat.audit_detail(res, k, st.read_model(folder, mid)[1]['model'])
    assert bat.ROLE_TEXT['cross_product'] in wl._text(detail)


def test_too_few_routine_samples_say_the_audit_cannot_run_yet(pred_root, val_logs, monkeypatch, tmp_path):
    """T-W3c-13 WHY（Q4 第 1 項）：沒有化驗值（或例行化驗太少）時「只看製程指標」的做法這一版還沒有；要明講還不能驗證，不能丟技術錯誤
    或畫一頁空的結果。既有測試沒有覆蓋（新功能）。"""
    bat, folder = _page(monkeypatch, tmp_path)
    q0, _r = wl._predictable_version(pred_root, 0)
    mid, _tok = _saved_model(monkeypatch, q0, boxes=_period(MODEL_BOX))
    q3, _r = wl._predictable_version(pred_root, 3, tweak_lab=lambda m, v: (m[:3], v[:3]))
    with pytest.raises(bat.AuditEmpty) as e:
        bat.run_audit(str(folder), mid, q3, IDENT, EMPTY, LABELS)
    assert '沒有化驗值時只看製程指標的做法，這一版還沒有' in str(e.value)


def test_a_model_with_too_few_validation_batches_is_scored_but_keeps_predictions_hidden(pred_root, val_logs, monkeypatch,
                                                                                       tmp_path):
    """T-W3c-17 WHY（A 必修 2＝B 必修 3；主代理擇定 6）：試點最常見的是建模時驗證批太少的模型。收起規則最容易寫錯的三種——只在能預測
    時才算這段資料的成績、把 holdout 放成這段資料的、G2 看這段資料的 do_g2——只有在「建模時和這段資料的結論不同」時才看得出來；建
    skill 模型的 T-W3c-8 測不到。這段資料的成績照算（設計 6b），但預測值照建模時的結論收起（用同一段資料決定它自己顯不顯示是循環）。
    既有測試沒有覆蓋（新功能）。"""
    st = _st()
    bat, folder = _page(monkeypatch, tmp_path)
    q, _r = wl._predictable_version(pred_root, 0)
    mid, _tok = _saved_model(monkeypatch, q, boxes=_period(FEW_BOX))
    report = st.read_json(folder, mid)
    seen = report['results']['holdout']
    assert seen['n_valid'] < DEFAULT.batch_valid_min                                                       # 前提（9／10 的邊上）
    assert seen['verdict']['status'] == 'too_few' and not seen['verdict']['show_prediction']
    _t, res = bat.run_audit(str(folder), mid, q, IDENT, _period(AFTER_FEW), LABELS)
    assert res['audit_holdout'] is not None and res['audit_holdout']['verdict']['status'] == 'skill', res['audit_holdout']
    assert res['holdout'] == seen and res['y_monitor']['residual'] == {'skipped': 'too_few'}
    assert '預測值' not in {t.name for t in bw.lab_validation_figure(res, audit=True).data}
    text = wl._text(bat.audit_view(res, model_current=report['validation']['current']))
    assert bat.PRED_GATE_TOO_FEW.format(n=seen['n_valid']) in text
    assert bw.G2_TEXT_AUDIT['off_few'].format(nv=seen['n_valid'], n=len(res['sample_ids'])) in text


def test_same_data_under_another_machine_name_is_flagged_not_silently_counted(pred_root, val_logs, monkeypatch, tmp_path):
    """T-W3c-18 WHY（Q3 (b)：機台不同時不比對，唯一的防線是提醒；B 建議修 2；W3b §4.4）：同一段資料重新匯入時改了機台名稱，建模用過的
    批會照算進成績、偏好看，要說出來（k／m 都是 64 時「可能是同一條線」）；重新匯出時化驗值記的位數變了，同一台機台也認不出用過的批，
    要寫出來；提醒要存進報告、歷史分析打開時照樣顯示；模型檔被刪了要明講。既有測試沒有覆蓋（新功能）。"""
    st = _st()
    bat, folder = _page(monkeypatch, tmp_path)
    q, _r = wl._predictable_version(pred_root, 0)
    mid, _tok = _saved_model(monkeypatch, q, boxes=_period(MODEL_BOX))
    current = st.read_json(folder, mid)['validation']['current']
    rounded, _r = wl._predictable_version(pred_root, 0, tweak_lab=lambda m, v: (m, [round(x, 1) for x in v]))
    _t, rr = bat.run_audit(str(folder), mid, rounded, IDENT, EMPTY, LABELS)
    assert rr['counts']['used'] == 0 and rr['cross_line']['time_only'] == 64 and not rr['cross_line']['machine_differs']
    assert bat.TIME_ONLY_NOTE.format(j=64) in wl._text(bat.audit_view(rr, model_current=current))
    q_l2, _r = wl._predictable_version(pred_root, 0, machine='L2')
    labels_l2 = {'line': 'L2', 'product': 'A', 'part': 'P-1'}
    tok, res = bat.run_audit(str(folder), mid, q_l2, IDENT, EMPTY, labels_l2)
    cl = res['cross_line']
    assert res['counts']['used'] == 0 and (cl['time_matched'], cl['same_values']) == (64, 64)
    overlap = bat.OVERLAP_SAME_LINE.format(data='L2', model='L1', m=64, k=64)
    assert overlap in wl._text(bat.audit_view(res, model_current=current))
    aid = bat.save_audit(str(folder), tok, by='王小明', title='', current=bat.settings_key(mid, q_l2, IDENT, EMPTY, labels_l2))
    report = st.read_json(folder, aid)
    assert report['cross_line']['same_values'] == 64 == report['results']['cross_line']['same_values']
    (folder / f'{mid}.zip').unlink()
    view, error = wl.callback('_batch_open')(aid)
    assert error == '' and bat.MODEL_GONE_NOTE in wl._text(view) and overlap in wl._text(view)
    # 修正回合 1 S2（V1 VM21）：k／m 剛好等於 SAME_LINE_FRAC（10 批裡 9 批）時寫「可能是同一條線」（≥ 的邊界），不是「碰巧相同」
    edge, cur = _audit_res()
    m = 10
    k = int(round(_au().SAME_LINE_FRAC * m))
    assert k / m == _au().SAME_LINE_FRAC
    edge['cross_line'] = {**edge['cross_line'], 'machine_differs': True, 'data_machine': 'L2', 'time_matched': m,
                          'same_values': k, 'time_only': m - k}
    text = wl._text(bat.audit_view(edge, model_current=cur))
    assert bat.OVERLAP_SAME_LINE.format(data='L2', model='L1', m=m, k=k) in text
    assert bat.OVERLAP_COINCIDENCE.format(m=m, k=k) not in text


def test_saving_after_changing_settings_is_refused_and_labels_are_checked_when_running(pred_root, val_logs, monkeypatch,
                                                                                    tmp_path):
    """T-W3c-19 WHY（A 必修 10）：存下的紀錄要和畫面上看到的結果是同一組設定：按「驗證」之後又改了模型、資料、時段（含只改排除
    區間）、對應或標籤再保存，紀錄的設定和結果就對不上；三格標籤在按「驗證」時就要檢查，不能等到保存才丟「內容不對」。修正回合 1：
    換了模型或資料，畫面上 ⑤⑥ 上一份的結果要一起清掉（B2），而按「驗證」之後不能被清掉。既有測試沒有覆蓋（新功能）。"""
    bat, folder = _page(monkeypatch, tmp_path)
    q, _r = wl._predictable_version(pred_root, 0)
    q_other, _r = wl._predictable_version(pred_root, 1)
    mid, _tok = _saved_model(monkeypatch, q, boxes=_period(MODEL_BOX))
    other, _tok2 = _saved_model(monkeypatch, q, boxes=_period(FEW_BOX))
    run, save = wl.callback('_ba_run'), wl.callback('_ba_save')
    ids = [{'type': 'ba-map', 'param': p} for p in IDENT]
    values = list(IDENT.values())
    later = _period(LATER)
    _click(monkeypatch, bat, 'ba-run')
    none_tok, out = run(1, mid, q, values, ids, later, '', 'A', 'P-1')
    assert none_tok is None and bat.AUDIT_LABELS_TEXT in wl._text(out) and '內容不對' not in wl._text(out)
    tok, out = run(1, mid, q, values, ids, later, 'L1', 'A', 'P-1')
    assert tok is not None, wl._text(out)
    before = sorted(folder.glob('*.zip'))
    _click(monkeypatch, bat, 'ba-save')
    for model, data, mapping, period, line in ((mid, q, values, later, 'L9'), (mid, q, values, _period(AFTER_FEW), 'L1'),
                                               (mid, q, values, _period(LATER, DAY95), 'L1'),   # 只改排除區間（修正回合 1 S3）
                                               (mid, q, ['P01', 'P02', None], later, 'L1'), (other, q, values, later, 'L1'),
                                               (mid, q_other, values, later, 'L1'), (mid, None, values, later, 'L1')):  # 換資料
        msg = save(1, tok, '王小明', '', model, data, mapping, ids, period, line, 'A', 'P-1')
        assert bat.AUDIT_STALE_TEXT.rstrip('。') in wl._text(msg), (model, (data or {}).get('name'), mapping, period, line,
                                                                    wl._text(msg))
    assert sorted(folder.glob('*.zip')) == before
    msg = save(1, tok, '王小明', '', mid, q, values, ids, later, 'L1', 'A', 'P-1')
    assert wl._text(msg).startswith('已保存這次驗證：') and len(list(folder.glob('*.zip'))) == len(before) + 1, wl._text(msg)
    # 修正回合 1 B2（V2 建議修 2）：換了模型或資料，⑤⑥ 上一份的結果（token、結果、走勢圖、細節、「已保存這次驗證：…」）一起清掉
    # （照精靈的失效鏈）——不然畫面還留著上一份的結果，容易被當成新的這一份。清的那一支只聽換模型與換資料：按「驗證」「保存」觸發
    # 的 callback 一路下去都碰不到它（同一個輸出兩個 callback 寫時，晚到的舊值會蓋掉新值：施工圖 §9 第 15 點）
    cleared = wl._named('_ba_clear', wl.callback('_ba_clear')(other, q))
    assert cleared['ba-token.data'] is None and not cleared['ba-graph.figure'].data, cleared
    assert all(cleared[k] == '' for k in ('ba-out.children', 'ba-detail.children', 'ba-save-msg.children')), cleared
    assert sorted(_inputs('_ba_clear')) == [('ba-model', 'value'), ('ba-q', 'data')]
    for start in ('ba-run.n_clicks', 'ba-save.n_clicks'):
        reached = _downstream(start)
        assert reached and '_ba_clear' not in reached, (start, reached)
    assert '_ba_graph' in _downstream('ba-run.n_clicks')                  # 走得到：按「驗證」之後的走勢圖是 token 觸發的


def test_overview_counts_match_the_results_and_hover_says_this_page(pred_root, val_logs, monkeypatch, tmp_path):
    """T-W3c-20 WHY（B 建議修 4、2.1 版 B 第 2 輪必修 1；A 建議修「成本」）：④ 的總覽和 ⑤ 的批數對不上，使用者不知道該信哪一個；④ 的
    「其餘」要包含不選參數時已用列數判成資料不完整的批（舊算法會少數它）；改一個對應的下拉不該整份重切；滑過化驗點的字要照這一頁的
    說法（照算的批不寫「未使用」、時段不叫「建模區間」）。每一段時段的第一批不評要真的接上 run_audit（M48、M49 走 run_audit 也會紅）。
    既有測試沒有覆蓋（新功能）。"""
    bat, folder = _page(monkeypatch, tmp_path)
    q0, _r = wl._predictable_version(pred_root, 0)
    mid, _tok = _saved_model(monkeypatch, q0, boxes=_period(MODEL_BOX))

    def day_of(grid):
        t = pd.to_datetime(grid['時間'])
        return t, ((t - pd.Timestamp('2025-01-01 04:00')) // pd.Timedelta(days=1)).to_numpy(dtype=int)

    def holes(grid):                                     # P03 在第 90～91 天取樣的那兩批的時窗缺值（每天 04:00 換日的第 89、90 天）
        _t, day = day_of(grid)
        grid.loc[(day >= 89) & (day <= 90), 'P03'] = np.nan

    def drop_day100(grid):                               # 拿掉 day＝100 裡 04:00 那一列以外的列（04:00 那列有化驗，留著）
        t, day = day_of(grid)
        return grid[~((day == 100) & (t != pd.Timestamp('2025-04-11 04:00'))).to_numpy()].reset_index(drop=True)
    assert not [i for i, _p in _inputs('_ba_draft') if 'ba-map' in i], _inputs('_ba_draft')                   # 改對應不重切
    for name, tweak, intervals in (('first', holes, _period(LATER, DAY95)), ('second', drop_day100, EMPTY)):
        q, _r = wl._predictable_version(pred_root, 4, tweak=tweak)
        out = wl._named('_ba_draft', wl.callback('_ba_draft')(q, intervals, mid))
        _t, res = bat.run_audit(str(folder), mid, q, IDENT, intervals, LABELS)
        c = res['counts']
        rest = c['incomplete'] + c['scored'] + c['used'] + c['nonfinite']
        want = bat.DRAFT_TEXT.format(routine=c['routine'], boxed=c['boxed'], shutdown=c['shutdown'], other=c['other'],
                                     rest=rest, extra=c['extra'])
        summary = wl._text(out['ba-draft-summary.children'])
        assert want in summary and summary.startswith('這份資料有例行化驗'), (name, summary, c)
        assert c['boxed'] + c['shutdown'] + c['other'] + rest == c['routine'], (name, c)
        hover: dict = {}
        for trace in out['ba-overview.figure'].data:
            if trace.name in bo.LAB_STYLES and trace.customdata is not None:
                hover.setdefault(trace.name, []).extend(str(row[1]) for row in trace.customdata)
        assert hover.get('例行（在時段內）') and not [h for h in hover['例行（在時段內）'] if '未使用' in h], (name, hover)
        if name == 'first':
            assert len(res['first_skipped']) == 2 and c['incomplete'] == 2 and c['boxed'] > 0
            outside = [h for h in hover.get('例行（未使用）', []) if '時窗沒有整段落在' in h]
            assert outside and all('選的時段' in h and '建模區間' not in h for h in outside), outside
        else:
            assert c['incomplete'] == 1 and wl._sid(101) not in res['sample_ids'] + res['skipped_nonfinite']
            assert rest == c['routine']                                    # 不框：其餘＝例行（含第 101 天那一批資料不完整的）


def test_batches_in_the_models_excluded_box_are_scored_and_marked(pred_root, val_logs, monkeypatch, tmp_path):
    """T-W3c-21 WHY（設計 6c；A 第 2 輪必修 2）：建模時被框選排除的異常批在驗證時照算，若不標「建模時排除：框選排除」，它們亮起來，
    使用者會以為驗證壞了；這一項第二版改成多切一次（不得在 audit.py 呼叫 select_in_intervals，T-W3a-24），走 run_audit 的其他夾具
    模型都沒有排除區間，這條路沒有端到端的測試（MX1、MX2 在 T-W3c-4、-8 下都是綠的）。別條線的資料不比對，不能有這個標示。
    既有測試沒有覆蓋（新功能）。"""
    bat, folder = _page(monkeypatch, tmp_path)
    q, _r = wl._predictable_version(pred_root, 0)
    mid, tok = _saved_model(monkeypatch, q, boxes=_period(MODEL_BOX, MODEL_EXCLUDED))
    rows = bw._CUT[tok]['batch_rows']
    boxed = {str(s) for s, rs in zip(rows['sample_id'], rows['reasons']) if 'in_excluded' in list(rs)}
    assert len(boxed) == 3                                                                                  # 前提（A 第 2 輪原型 3 批）
    _t, res = bat.run_audit(str(folder), mid, q, IDENT, EMPTY, LABELS)
    marked = {s for s, role in zip(res['sample_ids'], res['roles']) if role == 'box_excluded'}
    assert marked == boxed and boxed <= set(res['sample_ids'])
    assert all(bat.ROLE_TEXT['box_excluded'] in bat.audit_marks(res, res['sample_ids'].index(s)) for s in boxed)
    q_l2, _r = wl._predictable_version(pred_root, 0, machine='L2')
    _t, other = bat.run_audit(str(folder), mid, q_l2, IDENT, EMPTY, {'line': 'L2', 'product': 'A', 'part': 'P-1'})
    assert 'box_excluded' not in other['roles']


def _utc_version(root, seed):
    """和 wl._predictable_version(root, seed) 同一組數，但時間欄寫成 UTC、匯入時「原始時間的時區」選 UTC 的資料版本（照 V1 的
    test_zz_v1_tz）：同一個時刻，這份資料記錄的時區是 UTC，模型（台灣時區的資料建的）是 Asia/Taipei。回 (q, rec)。"""
    from health_index.deploy.data_workspace import DataWorkspace
    grabbed: dict = {}

    def keep(grid):
        grabbed['grid'] = grid.copy()

    def keep_lab(minutes, values):
        grabbed['lab'] = (list(minutes), list(values))
        return minutes, values
    wl._predictable_version(root, seed, tweak=keep, tweak_lab=keep_lab)
    grid, left = fx.place_lab(grabbed['grid'], fx.samples_at(grabbed['lab'][0], values=grabbed['lab'][1]))
    assert left == []
    grid['時間'] = pd.to_datetime(grid['時間']).dt.tz_localize(TZ).dt.tz_convert('UTC').dt.strftime('%Y-%m-%d %H:%M:%S')
    mapping = fx.snapshot_mapping(grid, lab={'Y1': {'item': '純度', 'unit': '%', 'invalid_codes': '-9999'}},
                                  value_kind='time_weighted_average', descriptions={'P01': '主進料流量'})
    mapping['timezone'] = 'UTC'
    workspace = DataWorkspace(root)
    up = workspace.upload('utc.csv', grid.to_csv(index=False).encode('utf-8'))
    rec = workspace.create_snapshot(up['id'], mapping, title='UTC 記錄')
    return bw.load_source(f"ws:{rec['id']}", 'L1', '純度'), rec


def test_period_inputs_and_load_message_say_which_zone_when_the_data_is_recorded_in_utc(pred_root, val_logs, monkeypatch,
                                                                                         tmp_path):
    """修正回合 1 S1、S7、B4 WHY（施工圖 §1.4 第 16 點、§9 第 19 點）：④ 的起訖格要照模型的時區解讀（圖也照它畫）——照 UTC 或這份
    資料的時區解讀，整段時段差 8 小時、框到的批不對。② 寫的起訖是照這份資料記錄的時區算的，和 ④ 的圖軸可能差 8 小時，句子裡要寫明
    是哪個時區；② 的時區說明不能照抄精靈的「第②④關的圖與表都用這個時區」——這一頁沒有「關」，④ 照的是模型的時區（兩者相同時一句話
    就好）；只換模型時說明跟著換，機台與化驗項目不動（動了會清掉已載入的資料）。修正回合 2：資料來源與模型同時換時照新的資料來源
    重寫機台與化驗項目（R2）；示範資料的說明不寫精靈第②關的「已依此帶入」。既有測試沒有覆蓋（V1：沒有一條測試呼叫
    _ba_intervals，VM35 存活）。"""
    bat, folder = _page(monkeypatch, tmp_path)
    q, _r = wl._predictable_version(pred_root, 0)
    mid, _tok = _saved_model(monkeypatch, q, boxes=_period(MODEL_BOX))
    _q_utc, rec_utc = _utc_version(pred_root, 0)
    utc_set = f"ws:{rec_utc['id']}"
    loaded, msg = wl.callback('_ba_load')(1, utc_set, 'L1', '純度')
    assert loaded and loaded['timezone'] == 'UTC' and loaded['first'] == '2024-12-31 16:00', (loaded, msg)  # 前提：照 UTC 算
    assert f"資料時間 {loaded['first']} ～ {loaded['last']}" in msg and '這份資料記錄的時區 UTC' in msg, msg     # S7
    _click(monkeypatch, bat, 'ba-add-period')                                                                # S1
    stored, note = wl.callback('_ba_intervals')(1, 0, [], *LATER, EMPTY, mid)
    assert stored == {'modeling': _box(*LATER), 'excluded': []}, (stored, note)
    assert stored['modeling'][0] == ['2025-03-21T16:00:00+00:00', '2025-04-30T16:00:00+00:00']             # 台灣的 00:00
    draft = wl._named('_ba_draft', wl.callback('_ba_draft')(loaded, stored, mid))
    assert '要驗證的時段 1：2025-03-22 00:00 ～ 2025-05-01 00:00' in wl._text(draft['ba-interval-list.children'])
    choices = wl.callback('_ba_choices')                                                                     # B4
    differ = wl._text(choices(utc_set, mid)[4])
    assert '關' not in differ and 'UTC' in differ and 'Asia/Taipei' in differ, differ
    assert bat.ZONE_DIFF_TEXT.format(data='UTC', model='Asia/Taipei') in differ, differ
    same = wl._text(choices(q['source'], mid)[4])
    assert '關' not in same and 'UTC' not in same and bat.ZONE_SAME_TEXT.format(zone='Asia/Taipei') in same, same
    assert bat.ZONE_NO_MODEL_TEXT.format(data='UTC') in wl._text(choices(utc_set, None)[4])
    assert ('ba-model', 'value') in _inputs('_ba_choices')
    monkeypatch.setattr(bat.wb, 'triggered_props', lambda: {'ba-model.value'})                              # 只換了模型
    only = choices(utc_set, mid)
    assert only[:4] == (no_update,) * 4 and bat.ZONE_DIFF_TEXT.format(data='UTC', model='Asia/Taipei') in wl._text(only[4])
    # 修正回合 2 R2（V1 第 2 輪 NM9）：資料來源和模型同時換（例如進這一頁時兩個下拉一起帶入）不是「只換了模型」：機台與化驗項目要照
    # 新的資料來源重寫，不能留著上一份的（現在綠，守的是之後改壞：把判斷寫成「有換模型就只重寫說明」時，這裡會回 no_update）
    monkeypatch.setattr(bat.wb, 'triggered_props', lambda: {'ba-dataset.value', 'ba-model.value'})
    both = choices(utc_set, mid)
    assert all(x is not no_update for x in both[:4]) and both[1] == 'L1' and both[3] == '純度', both[:4]
    # 修正回合 2（主代理）：示範資料的 ② 說明不用精靈的 DEMO_NOTE——「已依此帶入；自家資料預設 24 小時」講的是精靈第②關帶入的切批
    # 預設，這一頁照模型保存的切批設定算、沒有帶入任何東西。示範資料的讀檔換成假的（只要精靈 source_choices 的示範資料那一支）
    monkeypatch.setattr(bw, 'load_dataset', lambda name: (SimpleNamespace(frame=None), None))
    monkeypatch.setattr(bw, 'machines_in_interval', lambda frame: [{'machine': 'A', 'n_rows': 10, 'n_y': 3,
                                                                     'first': '2026-01-01T00:00:00', 'last': '2026-01-02T00:00:00'}])
    demo = wl._text(choices(bw.DEMO_SOURCES[0][0], None)[4])
    assert '已依此帶入' not in demo and '自家資料預設 24 小時' not in demo and bat.DEMO_SOURCE_NOTE in demo, demo


# ---------------------------------------------------------------- 畫面（T-W3c-11、-14、-15、-16）

def _audit_res(*, saved='skill', saved_n=15, this='skill', this_n=40, n=12, alg='batch-avm-v2', saved_r2=None):
    """手組的審查結果（run_audit 的 res 的鍵；施工圖 §3.5 的表）：以第⑧關手組的結果（wl._hand_res）為底，holdout 換成模型保存時的
    （saved、saved_n 批），另加這段資料的成績（this、this_n 批）與審查頁的鍵。alg＝模型的計算方法（model_info.algorithm；wl._hand_res
    沒有這個鍵＝AF6 的舊結果＝第 1 版，修正回合 1 B5 起 ⑤ 會為它加較早計算方法的說明，所以預設補成第 2 版）。回 (res, 模型保存時的
    validation.current)。F1（施工圖 specs/F1.md §6 第 9 條）加的可選參數，預設逐位不變：``saved_r2``＝給了就寫進 holdout.model.r2 與
    回傳的 current.model.r2；``this='level_only'``＝這段資料的結論是新的一種（兩個都贏、R² −0.6）。"""
    show = saved in ('skill', 'some_skill')
    do_g2 = saved in ('skill', 'some_skill', 'below_last')
    res = wl._hand_res(n, status=saved, show=show, do_g2=do_g2,
                       residual={'skipped': 'too_few'} if saved == 'too_few' else None)
    res['model_info']['algorithm'] = alg
    res['holdout']['n_valid'] = res['holdout']['verdict']['n_valid'] = saved_n
    if saved_r2 is not None:
        res['holdout']['model']['r2'] = saved_r2
    good = this in ('skill', 'some_skill')
    level = this == 'level_only'
    model = wl._rr(0.85, -0.6, this_n) if level else wl._rr(0.3 if good else 1.6, 0.9 if good else -0.6, this_n)
    ah = {'model': model, 'last_value': wl._rr(1.0, -0.4, this_n),
          'mean': wl._rr(1.5, -2.0, this_n), 'n_train': 40, 'n_valid': this_n,
          'verdict': {'status': this, 'show_prediction': good, 'do_g2': good or level, 'beats_last': good or level,
                      'beats_mean': good or level, 'few': this != 'too_few' and this_n < 20, 'margin': 0.1, 'min_r2': 0.5,
                      'valid_min': 10, 'valid_few': 20, 'n_valid': this_n}}
    ids, local = res['sample_ids'], res['sample_local']
    res.update(kind='lab_audit', audit_holdout=ah, audit_skip=None, first_skipped=[ids[0]], first_local=[local[0]],
               counts={'routine': n + 3, 'scored': n, 'not_steady': 0, 'cross': None, 'used': 0, 'nonfinite': 0,
                       'shutdown': 0, 'incomplete': 1, 'boxed': 1, 'other': 1, 'extra': 0},
               has_mode=True, has_product=False, n_valid_in=0, all_valid=False, roles=[None] * n,
               role_reasons=[None] * n, early=[False] * n, batch_reason=['usable'] * n, tol_seconds=600.0,
               label_values={'model': dict(LABELS), 'data': dict(LABELS)},
               cross_line={'machine_differs': False, 'model_machine': 'L1', 'data_machine': 'L1', 'labels_differ': [],
                           'time_matched': 0, 'same_values': 0, 'time_only': 0},
               recipe_warnings=[], audited_at='2025-05-01T00:00:00+00:00', _model_id='a' * 32)
    current = {'status': saved, 'model': {'r2': (0.9 if show else 0.1) if saved_r2 is None else saved_r2}, 'min_r2': 0.5}
    return res, current


def _none_report():
    """示範資料那種（取值方式沒記、單位沒記）的品質模型報告（只用 JSON）與資料來源。"""
    import dataclasses
    report = tbs._report(1, '1' * 32)
    report['recipe']['data'].update(value_kind=None, value_kind_confirmed=None, unit=None, stamp='instant',
                                    stamp_recorded=True)
    report['recipe']['features']['units'] = {}
    report['results'] = {'n_train': 20, 'train_span_local': ['2025-01-02', '2025-01-07'], 'holdout': {'n_valid': 5}}
    grid = fx.process_grid(days=8, start='2024-12-31')
    src = fx.source_from_grid(grid, fx.samples_at([wl._m(d) for d in range(1, 8)], start='2024-12-31'), stamp='instant')
    return report, dataclasses.replace(src, unit=None, units={})


def test_main_screen_hides_jargon_and_follows_the_saved_verdict():
    """T-W3c-11 WHY（設計計算第 8 點、主代理擇定 6；B 必修 2、5、6，2.1 版 B 第 2 輪必修 2、建議修 2、4）：預測不了還顯示預測值，現場
    會照錯的數字判斷；建模時驗證批太少的模型（試點最常見）卡片不能和 6b 自相矛盾（卡 2 寫精靈的「驗證批太少（可判斷…）」會被讀成這段
    資料的批太少）；G1 未校準放主畫面會把誤報講成品質問題；術語與「None」不能出現在主畫面；括號不套括號。和既有 T-W3b-14（第⑨關的
    卡片）不同：這裡是 audit=True 的字與審查頁自己的畫面。"""
    bat = _bat()
    cases = {'a': _audit_res(saved='below_last'), 'b': _audit_res(saved='skill'),
             'c': _audit_res(saved='too_few', saved_n=9, this_n=73), 'd': _audit_res(saved='skill', this='none'),
             'e': _audit_res(saved='skill', this_n=15)}
    views = {}
    for name, (res, current) in cases.items():
        model = bw._MODELS[res['_model_tok']]
        view = bat.audit_view(res, model_current=current)
        detail = bat.audit_detail(res, 0, model)
        views[name] = (res, view, detail)
        main = _main_strings(view) + _main_strings(detail)
        bad = [w for w in JARGON if any(w in s for s in main)]
        assert not bad, (name, bad)
        assert all(wl._paren_depth(s) <= 1 for s in main), (name, [s for s in main if wl._paren_depth(s) > 1])
        assert not [s for s in main if 'None' in s], name
        assert '化驗值本身有沒有偏（未校準' in wl._text(view) and not [s for s in main if '化驗值本身有沒有偏' in s], name
        cards = wl._cards(view)
        assert wl._text(cards[0]).startswith(bw.CARD_TITLES[0] + ' ' + bw.CARD1_AUDIT_PREFIX), (name, wl._text(cards[0]))
    res_a, view_a, detail_a = views['a']                                                                    # (a)
    pred = next(s for s in wl._strings(detail_a) if s.startswith('不顯示'))
    assert pred.startswith('不顯示——建模時') and '建模時沒有證明能預測，只供驗證' in wl._text(detail_a)
    assert '預測值' not in {t.name for t in bw.lab_validation_figure(res_a, audit=True).data}
    reason = bw._pred_text(res_a['holdout']['verdict']).replace('預測值：不顯示——', '', 1)
    assert bat.PRED_GATE_NOTE.format(reason=reason) in wl._text(view_a) and bw.COVER_HIDDEN in wl._text(view_a)
    trip, _cur = _audit_res(saved='skill')                    # 細節的「哪個參數把這一批推出建模範圍」一律經 push_param（P2-B1 交接）：
    trip['batches'][0].update(t2_over=True, anomaly=True, rbc_top='P02__mean')   # 只有 T² 超限時的 rbc_top 不是被標出的原因
    trip['flags'][0].update(t2=True, any=True)
    trip['x_out'][0] = True
    shown = wl._strings(bat.audit_detail(trip, 0, bw._MODELS[trip['_model_tok']]))
    assert bw.PUSH_MULTI in shown and 'P02__mean' not in shown, shown
    small_b = wl._text(next(c for c in wl._walk(wl._cards(views['b'][1])[0]) if type(c).__name__ == 'Small'))  # (b)
    # 期望值改變（F1，R-26；施工圖 §6 第 7 條）：建模時要兩個都贏、R² 也大於門檻才顯示預測值，卡 1 小字多寫「R² 也大於 0」——舊句沒有
    # {floor}，多傳的參數被忽略，所以要另斷言新字才抓得到
    assert small_b == bw.CARD1_AUDIT_SHOW.format(margin='10%', floor=0.0) and '之後' not in small_b
    assert 'R² 也大於 0' in small_b
    res_c, view_c, detail_c = views['c']                                                                    # (c)
    text_c = wl._text(view_c)
    small_c = wl._text(next(c for c in wl._walk(wl._cards(view_c)[0]) if type(c).__name__ == 'Small'))
    assert small_c == bw.CARD1_AUDIT_TOO_FEW.format(n=9)
    card2 = wl._text(wl._cards(view_c)[1])
    assert '建模時的驗證批太少（建模時 9 批）' in card2 and '驗證批太少（可判斷' not in card2, card2
    assert bat.PRED_GATE_TOO_FEW.format(n=9) in text_c and bat.THIS_LINE.format(m=73, verdict='有預測力（驗證 R² 0.90，≥ 0.5）') in text_c
    assert '預測值' not in {t.name for t in bw.lab_validation_figure(res_c, audit=True).data}            # 這段資料的 skill 不讓它顯示
    pred_c = next(s for s in wl._strings(detail_c) if s.startswith('不顯示'))
    assert '建模時' in pred_c and '驗證用只有' not in pred_c, pred_c
    _res_d, view_d, _detail_d = views['d']                                                                  # (d)
    assert bat.PRED_WEAK_NOTE.format(title=bw.VERDICT_TITLE['none']) in wl._text(view_d)
    assert bat.PRED_WEAK_NOTE.format(title=bw.VERDICT_TITLE['none']) not in wl._text(views['b'][1])
    # (e) 修正回合 1 S6（V1 VM46）：能評預測成績的批少於 valid_few 時要說「只能當參考」（和「拿來驗證的批少」分開寫，B 建議修 5）
    assert bat.FEW_PRED_TEXT.format(m=15, few=20) in wl._text(views['e'][1])
    assert '能評預測成績的有' not in wl._text(views['b'][1])
    report, src = _none_report()                                                                            # 示範資料那種：不印 None
    recipe = rc.recipe_from_dict(report['recipe'])
    for view in (bat.model_view(report), bat.mapping_view(recipe, src, _au().default_mapping(recipe, src.x_columns))):
        main = _main_strings(view)
        assert main and not [s for s in main if 'None' in s], main
        assert not [w for w in JARGON if any(w in s for s in main)] and all(wl._paren_depth(s) <= 1 for s in main), main
    assert bat.NO_UNIT in wl._text(bat.model_view(report)) and bat.kind_words(None, 'instant', True) == '當時值'
    assert bat.kind_words(None, 'start', True) == '時間標在區間起點' and bat.kind_words('snapshot', 'instant', False) == '未記錄'


def test_model_list_and_headers_use_plain_words_for_the_algorithm(monkeypatch, tmp_path):
    """T-W3c-14 WHY（主代理擇定 3；B 必修 4）：主畫面不出現計算方法的代碼（使用者偏好白話），清單與標題寫「計算方法第 1 版（較早）」
    「計算方法第 2 版」，代碼只在工程細節；舊模型兩張卡的批數可能不同要先說（P2-B1 Q4 (a)）；保存時記的兩個「看過驗證成績後改設定」
    次數照實寫；模型版號和計算方法分開寫（「（v1）」容易和計算方法第 1 版混）。修正回合 1：名稱就是預設名稱時下拉不重寫四格（B3）；
    較早計算方法的說明也在 ⑤ 的結果與歷史分析的紀錄裡（B5）。既有測試沒有覆蓋（新畫面；歷史分析清單的期望值另見 §6 第 2、3 條）。"""
    bat = _bat()
    folder = tmp_path / 'batch_analyses'
    folder.mkdir()
    made = {}
    for version, alg in ((1, 'batch-avm-v1'), (2, 'batch-avm-v2')):
        mid = str(version) * 32
        payload = tbs._payload(mid)
        report = tbs._report(version, mid, created_at=f'2025-02-0{version}T00:00:00+00:00')
        report['recipe']['model']['algorithm'] = alg
        report['model_sha256'] = hashlib.sha256(payload).hexdigest()                              # save_model 寫檔時補的那一項
        tbs._write_zip(folder / f'{mid}.zip', {'report.json': json.dumps(report, ensure_ascii=False), 'model.joblib': payload})
        made[alg] = (mid, report)
    span = ['2025-01-02', '2025-01-07']                                       # 修正回合 1 B3：名稱是精靈的預設名稱的模型（最舊）
    auto, auto_id = bw.default_model_name('L1', 'A', 'P-1', '純度', span), '3' * 32
    payload = tbs._payload(auto_id)
    report = tbs._report(3, auto_id, name=auto, created_at='2025-01-15T00:00:00+00:00')
    report['results'] = {'train_span_local': span}
    report['model_sha256'] = hashlib.sha256(payload).hexdigest()
    tbs._write_zip(folder / f'{auto_id}.zip', {'report.json': json.dumps(report, ensure_ascii=False), 'model.joblib': payload})
    options, default, errors = bat.model_options(str(folder))
    labels = {o['value']: o['label'] for o in options}
    assert errors == [] and default == made['batch-avm-v2'][0] and options[0]['value'] == default             # 新的在前
    assert '計算方法第 1 版（較早）' in labels[made['batch-avm-v1'][0]] and '模型 v1' in labels[made['batch-avm-v1'][0]]
    assert '計算方法第 2 版' in labels[made['batch-avm-v2'][0]] and '模型 v2' in labels[made['batch-avm-v2'][0]]
    assert not [x for x in labels.values() if 'batch-avm' in x or 'P2-B1' in x]
    # 期望值改變（修正回合 1 B3，V2 建議修 3）：名稱就是精靈的預設名稱（線別／產品別／料號別／化驗項目／建模期間）時，下拉不再重寫
    # 這四格——寬 1280 時收起的下拉在「計…」就被截掉，看不到計算方法與保存日期；名稱不是預設名稱時照舊寫四格
    assert labels[auto_id].startswith(f'{auto}｜模型 v3｜建模時：') and labels[auto_id].count('L1／A／P-1／純度') == 1, labels[auto_id]
    assert '計算方法第 2 版｜保存 2025-01-15' in labels[auto_id]
    assert all('｜L1／A／P-1／純度｜' in labels[mid] for mid, _r in made.values())
    for alg, (_mid, report) in made.items():
        view = bat.model_view(report)
        main = ' '.join(_main_strings(view))
        assert 'batch-avm' not in main and 'P2-B1' not in main, main
        assert bw.algorithm_text(alg) in wl._text(view)
        assert (bat.OLD_ALG_NOTE in wl._text(view)) is (alg == 'batch-avm-v1')
    changed = json.loads(json.dumps(made['batch-avm-v2'][1]))
    changed['validation'].update(n_changes=3, n_changes_at_validation=1, n_settings=2)
    assert bat.CHANGES_SAVED.format(k=3, k0=1, d=2) in wl._text(bat.model_view(changed))
    assert bw.algorithm_short(None) == bw.ALGORITHM_SHORT['batch-avm-v1'] and bw.algorithm_short('x9') == '計算方法（x9）'
    wl._to_folder(monkeypatch, folder)
    shown = {o['value']: o['label'] for o in wl.callback('_batch_history')('analysis', None, None)[0]}
    assert ' · 模型 v1 · 計算方法第 1 版（較早） · ' in shown[made['batch-avm-v1'][0]]
    assert ' · 模型 v2 · 計算方法第 2 版 · ' in shown[made['batch-avm-v2'][0]]
    # 修正回合 1 B5（V2 建議修 5）：較早計算方法的白話說明（兩張卡的批數可能不同）原本只在 ①；⑤ 的結果與歷史分析打開的紀錄也要有——
    # 日後打開紀錄的人看不到 ①。第 2 版的模型不寫
    monkeypatch.setattr(bat, 'FOLDER', None)
    old_res, old_cur = _audit_res(alg='batch-avm-v1')
    new_res, new_cur = _audit_res()
    assert bat.OLD_ALG_NOTE in wl._text(bat.audit_view(old_res, model_current=old_cur))
    assert bat.OLD_ALG_NOTE not in wl._text(bat.audit_view(new_res, model_current=new_cur))
    # 修正回合 2 R3（V1 第 2 輪 NM17）：AF6 存的模型（P2-B1 之前）的 results.model_info 根本沒有 algorithm 這個鍵——沒記＝第 1 版，
    # 照樣要有說明（現在綠，守的是之後改壞：只認 algorithm == 第 1 版時，正是最常遇到的 AF6 舊模型會漏掉）
    af6_res, af6_cur = _audit_res(alg='batch-avm-v1')
    del af6_res['model_info']['algorithm']
    assert bat.OLD_ALG_NOTE in wl._text(bat.audit_view(af6_res, model_current=af6_cur))
    kept = {'title': '舊模型的驗證', 'limitations': bat.AUDIT_LIMITATIONS, 'created_by': '王小明',
            'created_at': '2025-05-01T00:00:00+00:00', 'labels': dict(LABELS), 'cross_line': old_res['cross_line'],
            'data': {'title': '可預測 0', 'machine': 'L1', 'item': '純度'}, 'results': old_res,
            'model': {'model_id': 'a' * 32, 'name': '模型', 'version': 1, 'algorithm': 'batch-avm-v1', 'labels': dict(LABELS),
                      'validation_current': old_cur}}
    assert bat.OLD_ALG_NOTE in wl._text(bat.audit_report_view(kept))


def test_small_and_near_full_percentages_never_round_to_the_wrong_side():
    """T-W3c-15 WHY（交接 P2-B1；B 建議修 1）：「大 0%」「小 0%」「100%」「小 10%（其實沒贏 10%）」都把數字講到另一側——差 0.5% 以上
    至少寫 1%，「小」那一邊無條件捨去（印「小 10%」一定是 skill_verdict 的「贏 10%」），249／250 寫 99.6% 不寫 100%。審查頁的成績表、
    覆蓋與第⑦⑧⑨關共用這兩個函式。既有測試只有第⑦關成績表剛好整數的字面斷言（「小 50%」「大 25%」）。"""
    assert bw._vs(201, 200) == '大 1%' and bw._vs(199, 200) == '小 1%' and bw._vs(1.0049, 1) == '差不多'
    assert bw._vs(0.9049, 1) == '小 9%' and bw._vs(0.9, 1) == '小 10%' and bw._vs(0.764, 1) == '小 23%'
    assert bw._vs(1.25, 1) == '大 25%' and bw._vs(0.5, 1) == '小 50%' and bw._vs(1, 0) == '沒辦法比（基準的誤差是 0）'
    assert bw._pct_fine(249 / 250) == '99.6%' and bw._pct_fine(0.9996) == '99.9%' and bw._pct_fine(1.0) == '100%'
    assert bw._pct_fine(0.9949) == '99%' and bw._pct_fine(0.004) == '0.4%'


def test_audit_page_is_reachable_and_every_new_control_is_on_the_page(monkeypatch):
    """T-W3c-16 WHY：新頁要到得了（「歷史分析」的工具卡）；頁名照使用者的用語「驗證」；被測試與其他程式讀的元件都要在初始畫面裡
    （動態產生的只有對應表的下拉，用 pattern id）。網址、上一頁、帶入使用者、忙碌鎖由既有 T-U1、T-U3、T-N3、T-K2 守（§6 第 4 條）。"""
    from frontend import demo_app as ui
    from frontend import workbench as wb
    monkeypatch.setattr(ui, 'ctx', SimpleNamespace(triggered_id='nav-batchaudit', triggered=[{'value': 1}]))
    assert ui._route() == 'batchaudit'
    shown = wl._named('_show_screen', ui._show_screen('batchaudit'))
    assert shown['scr-batchaudit.style'] == {'display': 'block'}
    assert all(v == {'display': 'none'} for k, v in shown.items() if k != 'scr-batchaudit.style')
    assert wb.TITLES['batchaudit'][0] == '歷史分析 / 用已存模型驗證其他資料' and wb.PARENTS['batchaudit'] == 'analysis'
    assert '用已存模型驗證其他資料' in wl._text(ui._analysis_view())
    ids = {c.id for c in wl._walk(ui.app.layout) if isinstance(getattr(c, 'id', None), str)}
    need = {'ba-model', 'ba-dataset', 'ba-machine', 'ba-item', 'ba-line', 'ba-product', 'ba-part', 'ba-load', 'ba-run',
            'ba-token', 'ba-save', 'ba-save-by', 'ba-banner', 'ba-labels-auto', 'nav-batchaudit', 'scr-batchaudit'}
    assert need <= ids, need - ids


# ================================================================ F1：驗證頁照新規則讀這段資料與舊紀錄（試點回報 R-26；施工圖
# docs/handoff/specs/F1.md 第 5.2 版 §5.1 T-F1-11、-12）。新常數、新函式在未改的程式上不存在，各條紅在 AttributeError，或紅在照存檔
# 舊規則的結論顯示預測值。
OLD_RECORD_HEAD = '這份驗證紀錄是用舊的判斷規則存的'   # OLD_RULE_RECORD 的開頭（舊程式沒有這個常數，寫成字面）


def test_audit_page_reads_this_data_and_old_records_under_the_new_rule(monkeypatch):
    """T-F1-11 WHY（R-26「驗證頁一起適用」；報告例子「B2 的 Y2 模型套到 A 段」就發生在驗證頁）：這段資料的結論是新的一種時，建模時能
    預測也要說預測值在這段資料上不準；F1 之前存的驗證紀錄要說明是舊規則，照現在的規則收起預測值（關係檢查照存的結果）。同一頁的標題、
    卡 1、收不收預測值，讀的是同一次驗證的兩份存檔（模型的驗證紀錄、審查報告存的結論）；門檻改過之後兩份要用同一個門檻，否則一個寫
    「還不能算有預測力」、一個顯示預測值。既有 T-W3c-11 只測舊的幾種。"""
    import dataclasses
    bat = _bat()
    level = bw.VERDICT_TITLE['level_only']
    res, cur = _audit_res(saved='skill', this='level_only')                                              # (a)
    text = wl._text(bat.audit_view(res, model_current=cur))
    assert bat.THIS_LINE.format(m=40, verdict=level + '（驗證 R² -0.60，≤ 0）') in text, text
    assert bat.PRED_WEAK_NOTE.format(title=level) in text
    res['audit_holdout']['pred'] = {'n': 40, 'sd_ratio': 0.0, 'corr': None, 'constant': True, 'reason': 'const'}   # (b)
    assert bw.PRED_CONST_TEXT.format(pct='5%') in wl._text(bat.audit_view(res, model_current=cur))
    # (a2) 獨立驗證者 1 補（S1）：F1 之前存的審查報告，「這次的資料」是舊規則判的 some_skill、R² 是負的、沒有 r2_floor——打開時那一行
    # 也要照現在的規則換算並寫「舊規則判」；把它當成 F1 之後存的（一律帶 r2_floor）就會照存的寫「有一點預測力」，看不出預測值不準
    old_ah, cur_ah = _audit_res(saved='skill', this='some_skill')
    old_ah['audit_holdout']['model']['r2'] = -0.6
    assert 'r2_floor' not in old_ah['audit_holdout']['verdict']                                         # 前提：F1 之前存的樣子
    text_a2 = wl._text(bat.audit_view(old_ah, model_current=cur_ah, saved=True))
    assert bat.THIS_LINE.format(m=40, verdict=level + '（驗證 R² -0.60，≤ 0；舊規則判「有一點預測力」）') in text_a2, text_a2
    assert bat.PRED_WEAK_NOTE.format(title=level) in text_a2
    old, cur_old = _audit_res(saved='some_skill', saved_r2=-0.21)                                       # (c) 舊紀錄
    view_c = bat.audit_view(old, model_current=cur_old)
    text_c = wl._text(view_c)
    assert bat.OLD_RULE_RECORD.format(old='有一點預測力', floor=0.0) in text_c
    assert bat.SEEN_LINE.format(n=15, verdict=level + '（驗證 R² -0.21，≤ 0；舊規則判「有一點預測力」）') in text_c, text_c
    assert '預測值' not in {t.name for t in bw.lab_validation_figure(old, audit=True).data}
    old['y_out'][0] = True
    options, _first = bat.audit_choices(old)
    assert '需要確認' not in options[0]['label'], options[0]                                           # 照換算後的結論收起
    pred = next(s for s in wl._strings(bat.audit_detail(old, 0, bw._MODELS[old['_model_tok']])) if s.startswith('不顯示'))
    assert pred.startswith('不顯示——建模時兩個最簡單的猜法都贏'), pred
    assert '不做' not in wl._text(wl._cards(view_c)[1])                                                # 卡 2 照存的殘差
    below, cur_b = _audit_res(saved='below_last', saved_r2=-0.3)                                        # (d) below_last 不換算
    assert OLD_RECORD_HEAD not in wl._text(bat.audit_view(below, model_current=cur_b))

    def old_report(status):                                                                            # (e) ① 選了模型
        report = tbs._report(1, '1' * 32)
        seen = {**report['validation']['current'], 'status': status, 'model': {'rmse': 1.0, 'r2': -0.21, 'n': 15}}
        report['validation']['current'] = report['validation']['first_seen'] = seen
        report['recipe']['validation'] = report['validation']
        verdict = {'status': status, 'show_prediction': status == 'some_skill', 'do_g2': True, 'beats_last': status == 'some_skill',
                   'beats_mean': True, 'few': True, 'margin': 0.1, 'min_r2': 0.5, 'valid_min': 10, 'valid_few': 20,
                   'n_valid': 15}
        report['results'] = {'n_train': 20, 'train_span_local': ['2025-01-02', '2025-01-21'],
                             'holdout': {'n_valid': 15, 'model': {'rmse': 1.0, 'r2': -0.21, 'n': 15}, 'verdict': verdict}}
        return report
    status_note = bat.OLD_RULE_MODEL_STATUS.format(old='有一點預測力', floor=0.0)
    converted = level + '（驗證 R² -0.21，≤ 0；舊規則判「有一點預測力」）'
    view_e = bat.model_view(old_report('some_skill'))
    assert status_note in wl._text(view_e) and converted in wl._text(view_e)
    main = _main_strings(view_e)
    assert not [w for w in JARGON if any(w in s for s in main)] and all(wl._paren_depth(s) <= 1 for s in main), main
    below_e = wl._text(bat.model_view(old_report('below_last')))
    assert status_note not in below_e and converted not in below_e
    for s in (bat.OLD_RULE_MODEL_STATUS, bat.OLD_RULE_RECORD):
        assert wl._paren_depth(s) <= 1 and '實際' not in s and '審查' not in s
    base = bw.DEFAULT                                                                                  # (f) 門檻之後改了
    res_f, cur_f = _audit_res(saved='some_skill', saved_r2=0.2)
    res_f['holdout']['verdict'] = {**res_f['holdout']['verdict'], 'r2_floor': 0.0, 'rule_changed': False}   # F1 之後存的樣子
    monkeypatch.setattr(bw, 'DEFAULT', dataclasses.replace(base, batch_skill_r2_floor=0.3))
    text_f = wl._text(bat.audit_view(res_f, model_current=cur_f, saved=True))
    some = '有一點預測力（驗證 R² 0.20，< 0.5）'
    assert bat.SEEN_LINE.format(n=15, verdict=some) in text_f and bw.CARD1_AUDIT_PREFIX + some in text_f, text_f
    assert bw.CARD1_AUDIT_SHOW.format(margin='10%', floor=0.0) in text_f
    assert OLD_RECORD_HEAD not in text_f and level not in text_f
    res_f['holdout']['verdict'] = {**res_f['holdout']['verdict'], 'status': 'level_only', 'show_prediction': False,
                                   'old_status': 'some_skill', 'rule_changed': True, 'r2_floor': 0.3}   # 門檻 0.3 時存的
    monkeypatch.setattr(bw, 'DEFAULT', base)
    text_r = wl._text(bat.audit_view(res_f, model_current=cur_f, saved=True))
    new = level + '（驗證 R² 0.20，≤ 0.3；舊規則判「有一點預測力」）'
    assert bat.SEEN_LINE.format(n=15, verdict=new) in text_r and 'R² 沒有大於 0.3' in text_r, text_r
    assert bw.CARD1_AUDIT_PREFIX + new in text_r and '建模時兩個最簡單的猜法都贏' not in text_r


def test_an_old_rule_model_is_judged_by_the_new_rule_on_the_audit_page_without_rewriting_the_file(pred_root, val_logs,
                                                                                                   monkeypatch, tmp_path):
    """T-F1-12 WHY（F1 §11 第 5 件；§2.2「驗證頁照存檔裡舊規則的結論收不收預測值」）：真的走一次存檔→驗證頁：舊規則判的模型不能再顯示
    預測值；關係檢查照做；檔案、快取裡的報告都不能被偷偷改掉；存下的驗證紀錄要記換算後的結論，而且帶著這一次的門檻（之後改門檻也不會
    被當成 F1 之前存的重判）。既有 T-W3c-17（建模時 too_few）測收起規則，沒測「規則改了」。"""
    st = _st()
    bat, folder = _page(monkeypatch, tmp_path)
    q, _r = wl._predictable_version(pred_root, 0)
    mid, _tok = _saved_model(monkeypatch, q, boxes=_period(MODEL_BOX))
    assert st.read_json(folder, mid)['results']['holdout']['verdict']['status'] == 'skill'          # 前提（T-W3c-8 的 A 實測）
    path = st.archive_path(folder, mid)

    def sha():
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def rewrite(r2):
        """改寫成 F1 之前的舊存檔：三處的結論與 R²、刪 r2_floor、刪 F1 的新鍵；model.joblib 原樣寫回。"""
        report = st.read_json(folder, mid)
        payload = st._read_member(path, 'model.joblib')
        h = report['results']['holdout']
        h['verdict']['status'] = 'some_skill'
        h['model']['r2'] = r2
        h['verdict'].pop('r2_floor', None)
        h.pop('pred', None)
        for key in ('current', 'first_seen'):
            entry = report['validation'][key]
            entry['status'] = 'some_skill'
            entry['model']['r2'] = r2
            entry.pop('r2_floor', None)
        report['results'].pop('valid_excluded_back', None)
        report['results'].pop('valid_outliers_kept', None)
        report['recipe']['validation'] = report['validation']
        st.write_archive(path, report, payload, overwrite=True)
        monkeypatch.setattr(bat, '_MODELS', bw._Lru(4, st.MODEL_GONE_TEXT))   # 審查頁的模型快取換新的
        return sha()
    zip1 = rewrite(-0.21)
    label = next(o['label'] for o in bat.model_options(folder)[0] if o['value'] == mid)               # ①
    assert bw.VERDICT_TITLE['level_only'] in label and '舊規則判「有一點預測力」' in label, label
    report = st.read_json(folder, mid)
    assert bat.OLD_RULE_MODEL_STATUS.format(old='有一點預測力', floor=0.0) in wl._text(bat.model_view(report))
    later = _period(LATER)
    tok5, res = bat.run_audit(str(folder), mid, q, IDENT, later, LABELS)                              # ⑤
    v = res['holdout']['verdict']
    assert (v['status'], v['show_prediction'], v['do_g2'], v['old_status']) == ('level_only', False, True, 'some_skill'), v
    assert 'skipped' not in res['y_monitor']['residual']                                              # 關係檢查照做
    assert '預測值' not in {t.name for t in bw.lab_validation_figure(res, audit=True).data}
    assert OLD_RECORD_HEAD not in wl._text(bat.audit_view(res, model_current=report['validation']['current']))
    assert sha() == zip1                                                                              # 檔案沒改
    assert st.read_json(folder, mid)['results']['holdout']['verdict']['status'] == 'some_skill'
    assert bat._MODELS[mid][0]['results']['holdout']['verdict']['status'] == 'some_skill'           # 快取裡的報告沒改
    aid = bat.save_audit(str(folder), tok5, by='王小明', title='', current=bat.settings_key(mid, q, IDENT, later, LABELS))
    kept = st.read_json(folder, aid)                                                                  # ⑥
    assert kept['results']['holdout']['verdict']['status'] == 'level_only'
    assert kept['model']['validation_current']['status'] == 'some_skill'
    assert OLD_RECORD_HEAD not in wl._text(bat.audit_report_view(kept))
    swapped = {**kept, 'results': {**kept['results'], 'holdout': report['results']['holdout']}}
    assert OLD_RECORD_HEAD in wl._text(bat.audit_report_view(swapped))
    zip2 = rewrite(0.3)                                                                               # ⑦ R² 過門檻的舊存檔
    _tok7, res7 = bat.run_audit(str(folder), mid, q, IDENT, later, LABELS)
    v7 = res7['holdout']['verdict']
    assert (v7['status'], v7['show_prediction'], v7['r2_floor'], v7['rule_changed']) == ('some_skill', True, 0.0, False), v7
    assert 'old_status' not in v7
    assert sha() == zip2
    cached = bat._MODELS[mid][0]['results']['holdout']
    assert 'r2_floor' not in cached['verdict'] and cached['model']['r2'] == 0.3
