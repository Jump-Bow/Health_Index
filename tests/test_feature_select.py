"""精靈第⑦⑧關的兩個基準（`batch_avm/feature_select.py::baselines`）WHY 測試（Rule 9；設計 design_v1.md §2.6、§2.7）。

marquee WHY：「模型有沒有預測力」是拿模型和兩個最簡單的猜法比——前一批化驗值、全期平均。基準本身算錯，
結論就跟著錯：「前一批」錯拿到這一批自己（差一格）時基準完美、任何模型都輸；全期平均含了要猜的批時，
基準偷看到答案。兩個都要比，因為化驗值前後批相關 ρ₁ < 0.5 時「前一批」反而比全期平均差
（均方誤差 2(1−ρ₁)σ² 對 σ²），只贏它不算數；ρ₁ 大時反過來（設計 §2.7，審查 A 複驗 A2-S-Ŷ）。
（AF5a 的關係表、依時間 5 塊評分等加在同一個檔的後半，見「AF5a」那一段的說明。）
"""

import collections
import dataclasses

import numpy as np
import pandas as pd
import pytest
from scipy.stats import spearmanr

import lab_fixtures as fx
from health_index.batch_avm import feature_select as fs
from health_index.batch_avm.feature_select import baselines
from health_index.config import DEFAULT


def test_last_value_is_previous_batch_across_split_and_mean_uses_only_given_batches():
    # WHY：第⑧關驗證期第一批的「上一批」是最後一個建模批；第⑦關的上一批可以在別的塊；最早那一批沒有
    # 上一批（NaN，呼叫端模型與基準都不算它）。全期平均只用指定的批（第⑧關＝建模批、第⑦關＝其他 4 塊）。
    y = np.array([1.0, 2.0, 4.0, 8.0, 16.0, 32.0])
    valid = baselines(y, eval_idx=[4, 5], mean_idx=[0, 1, 2, 3])     # 前 4 批建模、後 2 批驗證
    assert valid["last_value"].tolist() == [8.0, 16.0]                # 驗證第一批的上一批＝最後一個建模批
    assert valid["mean"].tolist() == [3.75, 3.75]                     # 只用建模批
    block = baselines(y, eval_idx=[0, 1, 2], mean_idx=[3, 4, 5])     # 第一塊當考題、其他塊算平均
    assert np.isnan(block["last_value"][0]) and block["last_value"][1:].tolist() == [1.0, 2.0]
    assert block["mean"].tolist() == pytest.approx([56.0 / 3] * 3)
    later = baselines(y, eval_idx=[2, 3], mean_idx=[0, 1, 4, 5])     # 中間一塊：上一批在前一塊
    assert later["last_value"].tolist() == [2.0, 4.0]


@pytest.mark.parametrize("y,kw", [
    (np.arange(6.0), dict(eval_idx=[4, 5], mean_idx=[3, 4])),        # 平均含了要猜的批（偷看答案）
    (np.arange(6.0), dict(eval_idx=[4, 5], mean_idx=[])),            # 沒有批可算平均
    (np.arange(6.0), dict(eval_idx=[6], mean_idx=[0, 1])),           # 索引越界
    (np.arange(6.0), dict(eval_idx=[-1], mean_idx=[0, 1])),          # 負索引會被 numpy 當成從尾端算
    (np.array([1.0, np.nan, 3.0]), dict(eval_idx=[2], mean_idx=[0])),  # 沒量到的化驗值不能當基準
])
def test_baselines_fail_loud_on_leaky_or_invalid_input(y, kw):
    # WHY（Rule 12）：這些情況算出來的基準都不是「最簡單的猜法」，而是偷看答案或拿錯批；
    # 靜默給一個數字，第⑧關的「贏／沒贏」就會跟著錯。
    with pytest.raises(ValueError):
        baselines(y, **kw)


@pytest.mark.parametrize("kw,msg", [
    (dict(eval_idx=[False, False, False, False, True, True], mean_idx=[2, 3]), "布林遮罩"),   # 遮罩當考題
    (dict(eval_idx=[4, 5], mean_idx=[True, True, True, True, False, False]), "布林遮罩"),     # 遮罩當平均
    (dict(eval_idx=[4.0, 5.0], mean_idx=[0, 1]), "整數位置"),                                 # 浮點數位置
])
def test_baselines_reject_boolean_masks_and_non_integer_indices(kw, msg):
    # WHY（Rule 12；AF1 驗證後補）：呼叫端很容易把「哪幾批是考題」的布林遮罩直接傳進來；轉成整數時
    # True/False 會變成位置 1／0，基準就靜默拿第 0、1 批去猜（這幾例舊寫法都不報錯，回一組錯的數字）。
    # 浮點數位置也會被截斷成別的批。一律要求整數位置，fail loud；遮罩要明講是遮罩，呼叫端才知道怎麼改。
    with pytest.raises(ValueError, match=msg):
        baselines(np.arange(6, dtype=float), **kw)


# ================================================================ AF5a：第⑦關挑特徵（最小版）
# 設計 design_v1.md 第四版 §2.6（「最小版（AF5a）」與「計算」）、§4.2「穩定」判法列與「依時間驗證＋基準＋交錯並列」列。
# marquee WHY：試用回報量到，隨機切會把「可解釋一半」高估成其實沒有預測力；全期相關排行在前後兩期不一致（report.md:457-484）。
# 所以第⑦關的每一個數字都要用「依時間」的考法，並和「完全無關時也會出現多少」比——拿掉這些功能或退回舊做法，這裡要紅。
# 新函式只在測試裡取（fs.xxx），未改的程式上每條各自紅在「沒有這個函式」。


def _demean(v, seg):
    """各段減掉自己的平均（測試自己的寫法，和產品程式分開）。"""
    s = pd.Series(np.asarray(v, dtype=float))
    return (s - s.groupby(np.asarray(seg)).transform('mean')).to_numpy()


def _sp(a, b):
    with np.errstate(all='ignore'):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            return float(spearmanr(a, b).statistic)


def _halves(X, y, seg, j):
    """第 j 個指標的前半、後半、全期扣各段平均後的等級相關（測試自己的寫法）。AF5b 擇定（設計 §2.6 第 1 點）：框了兩段以上時，
    前半期只用前半期的批、每一段減掉它在前半期裡的平均再算（後半期同理，「各半自扣」）；只有一段時用原值（和 AF5a 相同）。"""
    n = len(y)
    h = n // 2
    seg = np.asarray(seg)
    if len(np.unique(seg)) > 1:
        r1 = _sp(_demean(X[:h, j], seg[:h]), _demean(y[:h], seg[:h]))
        r2 = _sp(_demean(X[h:, j], seg[h:]), _demean(y[h:], seg[h:]))
    else:
        r1, r2 = _sp(X[:h, j], y[:h]), _sp(X[h:, j], y[h:])
    return r1, r2, _sp(_demean(X[:, j], seg), _demean(y, seg))


def _rule(X, y, seg, thr=0.2):
    """「前後期同向」（AF5a 叫「穩定」）的三條（設計 §2.6）用 scipy 獨立再算一次：前後半同號、兩半 |等級相關| 都 ≥ thr、扣各段平均
    後仍同號且 ≥ thr（剛好等於 thr 也算：容許 1e-12 的浮點誤差，同產品；AF5a 修正回合 F6）。前後半怎麼算見 ``_halves``。"""
    out = []
    for j in range(X.shape[1]):
        r1, r2, rd = _halves(X, y, seg, j)
        out.append(bool(np.isfinite([r1, r2, rd]).all() and r1 != 0 and np.sign(r1) == np.sign(r2) == np.sign(rd)
                        and min(abs(r1), abs(r2), abs(rd)) >= thr - 1e-12))
    return out


def _strength(X, y, seg):
    """每個指標的「同向強度」（AF5b 擇定第 2 點）：前半、後半、全期扣段平均後三個等級相關裡最小的絕對值；三個不同號（或有算不出、
    是 0 的）時算 0。測試自己的寫法。"""
    out = []
    for j in range(X.shape[1]):
        r = np.array(_halves(X, y, seg, j))
        same = np.isfinite(r).all() and r[0] != 0 and np.sign(r[0]) == np.sign(r[1]) == np.sign(r[2])
        out.append(float(np.abs(r).min()) if same else 0.0)
    return np.array(out)


def _rule_data(seed=3, n=64):
    """64 批、4 段（每段 16 批，段的水準 −3、−1、1、3）：各種強弱的指標＋四個刻意做出來的邊界例子（化驗值與指標都有同值，
    等級要取平均）。化驗值取 1/8 的倍數、每段 16 批：扣段平均的加減在二進位裡沒有誤差，不同寫法算出的同值不會被浮點誤差拆開。"""
    rng = np.random.default_rng(seed)
    seg = np.repeat([0, 1, 2, 3], n // 4)
    y = np.round((np.array([-3.0, -1.0, 1.0, 3.0])[seg] + rng.normal(size=n)) * 8) / 8
    cols = [a * y + rng.normal(size=n) for a in np.linspace(-0.6, 0.6, 25)]
    cols.append(np.round(0.4 * y + rng.normal(size=n)))         # 整數值（大量同值）
    cols.append(y.copy())                                       # A：和化驗值一樣 → 穩定
    flip = y.copy()
    flip[n // 2:] = -flip[n // 2:]
    cols.append(flip)                                           # B：後半反過來 → 前後半不同號
    dev = _demean(y, seg)
    cols.append(10 * (y - dev) - dev)                           # C：段與段同向、段內反向 → 扣段平均後變號
    half_const = y.copy()
    half_const[n // 2:] = 1.0
    cols.append(half_const)                                     # D：後半整段同值 → 算不出相關
    return np.column_stack(cols), y, seg


def test_relation_table_ranks_like_scipy_and_marks_stable_only_when_all_three_conditions_hold():
    """WHY（設計 §2.6 第 1 點、審查 A S5）：只要求「前後半同號、都夠大」，完全無關的資料也很常被標穩定；所以穩定要三條都符合：
    前後半同號、兩半的等級相關都 ≥ 0.2、扣掉各段（第②關的建模區間）平均後仍同號且 ≥ 0.2。等級相關（Spearman）遇到同值要取
    平均等級；整段同值算不出相關，就不能算穩定。這裡用 scipy 獨立重算每一個數字與判法（含刻意做出來的四個邊界例子），
    任何一條少判、算錯正負號或同值的等級，這裡就紅。正負號要寫出來：試用回報把負相關寫成「高度正相關」（report.md:445）。
    期望值改變（AF5b，設計 §2.6「AF5b 擇定」第 1 點；主代理 2026-11-03 經統計、現場 2 位獨立審查擇定）：框了兩段以上時，前後半
    「各半自扣」段平均——段與段的水準差很大時，用原值算的前後半會被「是哪一段」主導，蓋掉段內真正的關係。所以這份 4 段的資料，
    前半、後半改用扣段平均後的值核對；邊界例子 C（段與段同向、段內反向）以前因為前後半用原值是正的、扣段平均後是負的而判不穩定，
    現在三個都是負的、判前後期同向（方向照段內寫，畫面標「全期方向相反」，見精靈的測試）。"""
    X, y, seg = _rule_data()
    cols = [f'P{j:02d}__mean' for j in range(X.shape[1])]
    out = fs.univariate_table(X, y, cols, segments=seg)
    want = _rule(X, y, seg)
    rows = out['rows']
    assert [r['column'] for r in rows] == cols and [r['stable'] for r in rows] == want
    assert out['k'] == sum(want) and out['n'] == 64 and out['n_first'] == out['n_second'] == 32
    assert all(r['n'] == 64 for r in rows)  # 樣本數（設計：每列附樣本數）
    assert out['within'] is True  # 兩段以上：前後半各半自扣
    for j, r in enumerate(rows):
        r1, r2, rd = _halves(X, y, seg, j)
        for key, value in (('rho', _sp(X[:, j], y)), ('rho_first', r1), ('rho_second', r2), ('rho_demeaned', rd)):
            if np.isfinite(value):
                assert r[key] == pytest.approx(value, abs=1e-12), (j, key)
            else:
                assert r[key] is None, (j, key)  # 算不出來的寫 None（畫面寫「—」），不寫 0
    a, b, c, d = rows[-4:]
    assert a['stable'] and not b['stable'] and c['stable'] and not d['stable']
    # C 段內是反向（−1）、全期卻是正的：三個都在段內算時一致是負的，所以判同向；全期的正號只是段與段之間的水準差
    assert c['rho_first'] < -0.2 and c['rho_second'] < -0.2 and c['rho_demeaned'] < -0.2 and c['rho'] > 0.2
    # 只有一段（第②關沒有框建模區間）時，扣段平均等於全期（等級相關不受整體平移影響）
    one = fs.univariate_table(X, y, cols, segments=np.zeros(64, dtype=int))
    assert one['n_segments'] == 1 and out['n_segments'] == 4
    assert all(r['rho_demeaned'] == pytest.approx(r['rho'], abs=1e-12) for r in one['rows'] if r['rho'] is not None)
    # 前後半排行的一致度（|相關| 排名的等級相關）與前 10 名重疊：獨立重算
    fin = [j for j, r in enumerate(rows) if r['rho_first'] is not None and r['rho_second'] is not None]
    a1 = np.array([abs(rows[j]['rho_first']) for j in fin])
    a2 = np.array([abs(rows[j]['rho_second']) for j in fin])
    assert out['agreement'] == pytest.approx(_sp(a1, a2), abs=1e-12)
    top1 = {fin[i] for i in np.lexsort((np.arange(len(fin)), -a1))[:10]}
    top2 = {fin[i] for i in np.lexsort((np.arange(len(fin)), -a2))[:10]}
    assert out['top_n'] == 10 and out['top_overlap'] == len(top1 & top2)
    # 剛好在門檻上也算數（設計：兩半「都至少 0.2」＝≥；AF5a 修正回合 F6、F8）：批數少時等級相關常常剛好是 0.2，浮點誤差會把它
    # 算成 0.19999999999999998——不加容許就被判成不到 0.2，改成「大於」也一樣判錯。10 批：前半 5 批的等級相關剛好 1/5（這個順序
    # 算出來是 0.19999999999999998）、後半完全同序、全期約 0.90，三條都符合
    xb = np.array([1, 2, 3, 5, 4, 6, 7, 8, 9, 10], dtype=float)
    yb = np.array([3, 4, 1, 5, 2, 6, 7, 8, 9, 10], dtype=float)
    edge = fs.univariate_table(xb[:, None], yb, ['P01__mean'])['rows'][0]
    assert edge['rho_first'] == pytest.approx(0.2, abs=1e-12) and edge['rho_second'] == 1.0 and edge['stable'] is True
    # 前半＝前 ⌊n/2⌋ 批（批數是奇數時多的那一批在後半；F8）：關係表、完全無關時的平移、之後的前後半比較要是同一個切法
    odd = fs.univariate_table(X[:63], y[:63], cols, segments=np.zeros(63, dtype=int))
    assert odd['n_first'] == 31 and odd['n_second'] == 32
    assert odd['rows'][0]['rho_first'] == pytest.approx(_sp(X[:31, 0], y[:31]), abs=1e-12)


def test_null_shifts_the_lab_values_in_a_circle_n_over_20_each_time_and_counts_with_the_same_rule():
    """WHY（設計 §2.6：「穩定 k 個（完全無關時最多約 M 個、平均約 m 個）」）：把化驗值整串循環平移 19 次（每次 n/20 批）保留化驗值
    前後批的相關、只打斷它和指標的對應——每次照同一判法數一次，最多的是 M、平均是 m。平移時指標與段不能跟著動（動了就沒有
    打斷對應，M 會和 k 一樣大）；判法要和真的那一次相同（換判法就不是同一把尺）。確定性、不用亂數。批數少於 20 時能用的平移
    不到 19 種，只用不重複、不為 0 的那幾種（平移 0 批就是原資料本身）。"""
    X, y, seg = _rule_data()
    null = fs.stable_null(X, y, segments=seg)
    assert null['shifts'] == [3, 6, 9, 12, 16, 19, 22, 25, 28, 32, 35, 38, 41, 44, 48, 51, 54, 57, 60]  # n=64：⌊64j/20⌋
    want = [sum(_rule(X, np.roll(y, s), seg)) for s in null['shifts']]
    assert null['counts'] == want and null['max'] == max(want) and null['mean'] == pytest.approx(np.mean(want))
    assert fs.stable_null(X, y, segments=seg) == null  # 確定性
    assert fs.stable_null(X[:12], y[:12], segments=seg[:12])['shifts'] == list(range(1, 12))
    out = fs.univariate_table(X, y, [f'c{j}' for j in range(X.shape[1])], segments=seg)
    assert out['null'] == null and out['exceeds_null'] == (out['k'] > null['max'])
    # AF5b 擇定（設計 §2.6 第 2 點）：整體結論改看「最穩定的那個指標」。每次平移記下所有指標（不只判同向的）裡最高的同向強度，19 次
    # 裡最高的叫 T0；有指標判同向、而且同向強度高過 T0（嚴格大於）才寫「有」，並列出是哪幾個。平移照舊用化驗值的**原值**（再照同一
    # 判法各半自扣），不用扣段平均後的值：後者在段內有沒框到的換段時誤判會到 9.5%～33%。這裡逐一獨立重算，換成「只看判同向的」
    # 「平移扣段平均後的值」「大於等於」或比個數，數字就對不上
    tops = [float(_strength(X, np.roll(y, s), seg).max()) for s in null['shifts']]
    assert null['strengths'] == pytest.approx(tops, abs=1e-12) and null['t0'] == pytest.approx(max(tops), abs=1e-12)
    real = _strength(X, y, seg)
    assert [r['strength'] for r in out['rows']] == pytest.approx(real.tolist(), abs=1e-12)
    stab = _rule(X, y, seg)
    # 「高過」照產品同一個浮點容許（AF5b 修正回合 2 第 1 點；同 AF5a 修正回合 F6 的 0.2 門檻）：數學上相等的兩個數，浮點可能差最後一位
    # （0.9 對 0.8999999999999999）；這裡重算時不加容許，同一份資料兩邊就會一個說有、一個說沒有，「逐一獨立重算」就不一致
    strong = [f'c{j}' for j in np.lexsort((np.arange(X.shape[1]), -real)) if stab[j] and real[j] > max(tops) + 1e-12]
    assert out['t0'] == null['t0'] and out['strong'] == strong and out['beats_t0'] is bool(strong)
    assert strong and out['beats_t0'] is True  # 前提：這份資料有指標（A：和化驗值一樣）高過 T0
    # 同分不算高過（嚴格大於）：化驗值每 2 批一循環、40 批時，每次平移都是偶數批（⌊40j/20⌋＝2j），平移後和原樣一模一樣——最高的
    # 同向強度就是真的那一次，T0 等於最強的指標，不能寫「有」
    rng = np.random.default_rng(5)
    yp = np.tile([0.0, 1.0], 20)
    xp = np.column_stack([yp + 0.3 * rng.normal(size=40), rng.normal(size=40)])
    per = fs.univariate_table(xp, yp, ['a__mean', 'b__mean'])
    assert per['null']['shifts'] == list(range(2, 40, 2)) and per['rows'][0]['stable'] is True
    assert per['t0'] == pytest.approx(per['rows'][0]['strength'], abs=1e-12) and per['beats_t0'] is False
    assert per['strong'] == []
    # 數學上相等、浮點只差最後一位時也不算高過（AF5b 修正回合 2 第 1 點，程式複驗找到；既有測試沒有覆蓋：上面那例兩個數逐位相同）：10 批、
    # 60 個指標時，最強的同向強度 0.9、T0 卻算成 0.8999999999999999，原本判成「有」。設計寫「高過」，相等要判沒有
    for seed in (383, 449, 654):
        rr = np.random.default_rng(seed)
        Xr = fx.ar1(rr, 10, 0.66, (60,))
        yr = fx.ar1(rr, 10, 0.66) + 0.3 * Xr[:, 0]
        rep = fs.univariate_table(Xr, yr, [f'P{j:02d}__mean' for j in range(60)])
        top = max(r['strength'] for r in rep['rows'] if r['stable'])
        assert 0 < top - rep['t0'] < 1e-12, (seed, top, rep['t0'])  # 前提：只差浮點誤差
        assert rep['beats_t0'] is False and rep['strong'] == [], seed
    # T0 看所有指標、不只判同向的：200 批、3 個完全無關的指標時沒有一次平移判出同向，T0 仍是平移後最高的同向強度（> 0、< 0.2）
    calm = fs.univariate_table(rng.normal(size=(200, 3)), rng.normal(size=200), ['a__mean', 'b__mean', 'c__mean'])
    assert calm['null']['max'] == 0 and 0 < calm['t0'] < 0.2 and calm['beats_t0'] is False
    # 「有」要兩件都成立：判同向（三個都 ≥ 0.2）而且高過 T0。600 批時 T0 很小；一個弱關係的指標同向強度高過 T0、卻沒到 0.2——
    # 它不算同向，不能寫「有」（只看「高過 T0」的寫法會說有）
    yw = rng.normal(size=600)
    weak = fs.univariate_table(np.column_stack([0.13 * yw + rng.normal(size=600), rng.normal(size=600)]), yw,
                               ['a__mean', 'b__mean'])
    w0 = weak['rows'][0]
    assert weak['t0'] < w0['strength'] < 0.2 and w0['stable'] is False, (weak['t0'], w0)  # 前提
    assert weak['beats_t0'] is False and weak['strong'] == []
    # k＝M 不是「比完全無關時多」（設計 §2.6：k ≤ M 時寫「沒有任何參數…」；AF5a 修正回合 F1）：最常見的就是兩邊都是 0——判成「有」
    # 時，畫面會寫「有 0 個指標判為穩定，比完全無關時最多的 0 個還多」。200 批、3 個完全無關的指標，k＝M＝0
    rng = np.random.default_rng(7)
    tie = fs.univariate_table(rng.normal(size=(200, 3)), rng.normal(size=200), ['a__mean', 'b__mean', 'c__mean'])
    assert tie['k'] == tie['null']['max'] == 0 and tie['exceeds_null'] is False
    # 前後兩半各不到 5 批（實作者擇定、待主代理確認）：等級相關幾乎是雜訊，不判穩定、不比虛無分布（不能說「有」也不能說「沒有」）
    small = fs.univariate_table(X[:9], y[:9], [f'c{j}' for j in range(X.shape[1])], segments=seg[:9])
    assert small['available'] is False and small['k'] == 0 and small['exceeds_null'] is None and small['null']['max'] is None
    assert not any(r['stable'] for r in small['rows'])


def test_unrelated_line_like_data_rarely_beats_the_null_max_but_real_relations_do():
    """WHY（設計 §2.6、§4.2「穩定」判法列；審查 A S5、複驗 A2-S-null）：化驗值與參數毫無關係、但兩邊跟著同一組操作點換段
    （「像這條線」），穩定 k 個超過「完全無關時最多 M 個」的種子要少（暫定 ≤ 20%；本批 50 個種子量到：第②關照操作點框段時
    0 個、沒有框段時 6 個＝12%）——畫面才會照實寫「沒有任何參數比完全無關的資料更常被判穩定」。判斷用 M 不用 m：同一份資料
    用平均 m 判，沒有框段時 50 個種子有 39 個（78%）會被說成「有」（設計模擬 50%～75%）。反過來，真的有關的「可預測」夾具
    3 個真參數至少 2 個判穩定、而且 k 超過 M——否則這把尺連真的關係都抓不到（例如平移時指標跟著動，M 就永遠等於 k）。"""
    # 期望值改變（AF5b，設計 §2.6「AF5b 擇定」第 2 點；主代理經統計、現場 2 位獨立審查擇定）：整體結論改看「最穩定的那個指標」——
    # 有指標前後期同向、而且同向強度高過完全無關時 19 次平移裡最高的那一次（T0）才寫「有」（beats_t0）；「同向 k 個、完全無關時最多
    # M 個」照樣列出當參考（exceeds_null）。理由：真的有關的只有一兩個時，個數幾乎贏不了完全無關時 19 次裡最多的那一次。完全無關時
    # 結論寫「有」的種子要少：本批 50 個種子量到框對 2 個、沒框 6 個（設計：框對 1%～6.5%、沒框 6%～25.5%）；門檻框對 10%、沒框 20%。
    # 拿掉 T0、改成「有任何指標判同向就寫有」時，同樣 50 個種子框對 12 個、沒框 49 個（本批量測），這裡就紅
    over = {True: 0, False: 0}
    count = {True: 0, False: 0}
    over_mean = 0
    for seed in range(50):
        X, y, seg = fx.line_like_batches(seed)
        cols = [f'P{j:02d}__mean' for j in range(X.shape[1])]
        for framed in (True, False):
            out = fs.univariate_table(X, y, cols, segments=seg if framed else np.zeros(len(y), dtype=int))
            over[framed] += bool(out['beats_t0'])
            count[framed] += bool(out['exceeds_null'])
            if not framed:
                over_mean += out['k'] > out['null']['mean']
    assert over[True] <= 5 and over[False] <= 10, over
    assert count[True] <= 10 and count[False] <= 10, count  # 參考的個數：照舊用最多 M 比、不超過 20%
    assert over_mean >= 25, over_mean  # 前提：這份夾具分得出「用 M」和「用 m」（用 m 判會超過一半），參考那行才寫 M
    for seed in range(5):
        X, y, seg = fx.predictable_batches(seed)
        out = fs.univariate_table(X, y, [f'P{j:02d}__mean' for j in range(X.shape[1])], segments=seg)
        assert sum(r['stable'] for r in out['rows'][:3]) >= 2 and out['beats_t0'] is True, seed
        assert len({'P00__mean', 'P01__mean', 'P02__mean'} & set(out['strong'])) >= 2, (seed, out['strong'])


class _Rec:
    """記下每次建模用了哪幾批（X 第 0 欄放批的位置）；猜「負的位置」，成績才算得出來、對得上。"""

    def __init__(self, log):
        self.log = log

    def fit(self, X, y):
        self.log.append([int(v) for v in X[:, 0]])
        return self

    def predict(self, X):
        return -np.asarray(X[:, 0], dtype=float)


def _scores(y, pred, idx):
    yt, yp = np.asarray(y, float)[idx], np.asarray(pred, float)[idx]
    sse = float(((yt - yp) ** 2).sum())
    return np.sqrt(sse / len(idx)), 1.0 - sse / float(((yt - yt.mean()) ** 2).sum())


def test_rmse_and_r2_use_the_evaluated_batches_own_mean():
    """WHY（設計 §2.6「R² 統一一種」K5）：R²＝1 − Σ(y−ŷ)² ÷ Σ(y−ȳ)²，ȳ 是這次被評估的批自己的平均；模型與兩個基準用同一個分母，
    數字才比得了。被評估的批化驗值全部一樣時分母是 0，R² 算不出來就寫 None，不寫成 0 或 1。"""
    out = fs.rmse_r2([1.0, 2.0, 3.0], [1.0, 2.0, 4.0])
    assert out['n'] == 3 and out['rmse'] == pytest.approx(np.sqrt(1 / 3)) and out['r2'] == pytest.approx(0.5)
    assert fs.rmse_r2([2.0, 2.0], [1.0, 3.0])['r2'] is None
    with pytest.raises(ValueError):
        fs.rmse_r2([1.0, np.nan], [1.0, 2.0])


def test_time_blocks_purge_shared_rows_at_the_block_edges_and_baselines_use_the_same_blocks():
    """WHY（設計 §2.6「依時間 5 塊」「評分」、§2.5 共用製程列「5 塊交界同理」、§4.2 第 2.5 列）：依時間 5 塊用共用的
    time_block_folds（前面幾塊多 1 筆，不寫第三套）；每一塊當考題時，用其他 4 塊建模，但其他塊裡和考題塊共用製程列的批要拿掉
    （考題塊不動）——同一列資料同時在建模與考題兩邊，成績會偏高。兩個基準用同一組 5 塊：前一批化驗值＝每批猜上一批（上一批
    可以在前一塊），全期平均＝其他 4 塊的平均（設計原文；不扣共用製程列的批，對模型比較嚴）；最早那一批沒有上一批，模型與
    基準都不算它。n=12、5 塊＝3,3,2,2,2；每批的列和前後一批重疊。"""
    n = 12
    rng = np.random.default_rng(0)
    y = rng.normal(size=n)
    X = np.column_stack([np.arange(n), rng.normal(size=n)])
    spans = [(10 * i, 10 * i + 12) for i in range(n)]  # 第 i 批和第 i±1 批共用 2 列
    log: list = []
    out = fs.time_cv(X, y, spans=spans, make=lambda: _Rec(log))
    assert log == [list(range(4, 12)), [0, 1] + list(range(7, 12)), [0, 1, 2, 3, 4, 9, 10, 11],
                   [0, 1, 2, 3, 4, 5, 6, 11], list(range(0, 9))]
    assert out['purged'] == 8 and out['n_eval'] == n - 1 and out['folds'] == 5
    ev = np.arange(1, n)
    rmse, r2 = _scores(y, -np.arange(n, dtype=float), ev)
    assert out['model']['rmse'] == pytest.approx(rmse) and out['model']['r2'] == pytest.approx(r2)
    last = np.r_[np.nan, y[:-1]]
    rmse, r2 = _scores(y, last, ev)
    assert out['last_value']['rmse'] == pytest.approx(rmse) and out['last_value']['r2'] == pytest.approx(r2)
    blocks = [range(0, 3), range(3, 6), range(6, 8), range(8, 10), range(10, 12)]
    mean = np.empty(n)
    for b in blocks:
        mean[list(b)] = y[[i for i in range(n) if i not in b]].mean()  # 其他 4 塊（不扣共用製程列的批）
    rmse, r2 = _scores(y, mean, ev)
    assert out['mean']['rmse'] == pytest.approx(rmse) and out['mean']['r2'] == pytest.approx(r2)
    log.clear()
    assert fs.time_cv(X, y, make=lambda: _Rec(log))['purged'] == 0  # 沒給列範圍：不拿（呼叫端負責給）
    assert log[1] == [0, 1, 2, 6, 7, 8, 9, 10, 11]


def test_interleaved_folds_by_position_and_month_groups_keep_whole_months_together():
    """WHY（設計 §2.6「交錯切」「依月份分組」）：交錯切＝第 i 批放第 i mod 5 折，同一個模型再算一次 R²，只當對照（不拿共用
    製程列的批：它就是要重現「隨機切」會看到的成績）；依月份分組＝同一曆月的批放同一組，月份依時間輪流當考題，5 組（月份少於
    5 個時用月份數）；只有一個月時算不出來，要說，不能拿全部當訓練又當考題。"""
    n = 12
    X = np.column_stack([np.arange(n), np.zeros(n)])
    y = np.arange(n, dtype=float) % 4
    log: list = []
    inter = fs.interleaved_cv(X, y, make=lambda: _Rec(log))
    assert log == [[i for i in range(n) if i % 5 != f] for f in range(5)]
    # 被評估的批和依時間 5 塊相同（最早那一批不算），兩個 R² 才比得了（「差很多」比的就是這兩個數）
    rmse, r2 = _scores(y, -np.arange(n, dtype=float), np.arange(1, n))
    assert inter['n_eval'] == n - 1 and inter['model']['rmse'] == pytest.approx(rmse) and inter['model']['r2'] == pytest.approx(r2)
    months = [f'2025-{m:02d}' for m in (1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6)]  # 6 個月：第 1、6 個月同一組
    log.clear()
    out = fs.month_group_cv(X, y, months, make=lambda: _Rec(log))
    assert out['n_months'] == 6 and out['n_groups'] == 5
    assert log[0] == list(range(2, 10)) and log[1:] == [[i for i in range(n) if i // 2 != g] for g in range(1, 5)]
    assert out['model']['r2'] == pytest.approx(r2) and out['n_eval'] == n - 1
    log.clear()
    three = fs.month_group_cv(X, y, months[:4] + ['2025-03'] * 8, make=lambda: _Rec(log))
    assert three['n_groups'] == 3 and len(log) == 3
    log.clear()
    spans = [(10 * i, 10 * i + 12) for i in range(n)]
    fs.month_group_cv(X, y, months, spans=spans, make=lambda: _Rec(log))
    assert log[1] == [0] + list(range(5, 12))  # 第 2 個月（第 2、3 批）當考題：第 1、4 批和它共用製程列 → 拿掉
    log.clear()
    one = fs.month_group_cv(X, y, ['2025-01'] * n, make=lambda: _Rec(log))
    assert one['model'] is None and one['unavailable'] and log == []
    # 某個月幾乎包下全部的批：輪到它當考題時，其他月份不到 2 批可以建模——只是對照，要說算不出來，不能讓整次評分失敗
    lopsided = fs.month_group_cv(X, y, ['2025-01'] + ['2025-02'] * (n - 1), make=lambda: _Rec([]))
    assert lopsided['model'] is None and '不到 2 批' in lopsided['unavailable']
    out = fs.score_feature_set(X, y, ['P01__mean', 'P02__mean'], months=['2025-01'] + ['2025-02'] * (n - 1),
                               make=lambda: _Rec([]))
    assert out['available'] and out['time']['model'] is not None and out['month']['model'] is None


def test_scoring_uses_the_same_model_kind_as_the_saved_model_reports_progress_and_the_reduction_reminder():
    """WHY（設計 §2.6「評分：用 make_soft_sensor，與正式模型相同」、「降維提醒」）：評分用的模型種類要和之後存下來的模型一樣
    （指標多於 30 個用 PLS、否則 GPR，照全部建模用的批數與指標數判）；不一樣的話，成績說的就是另一個模型。建模批數少於
    「指標數 × 2」時，製程指標偏移檢查會先降維、下鑽指不出參數，要提醒（和 fit_batch_model 的降維條件同一條）。背景計算要
    回報進度；批數不到 10 批（5 塊各 2 批）時算不出依時間的成績，要說，不能硬算。回報的模型種類要是每一折實際用的那一種。"""
    from health_index.batch_avm.mapping import fit_batch_model
    rng = np.random.default_rng(1)
    for p, kind in ((30, 'gpr'), (31, 'pls')):
        X = rng.normal(size=(40, p))
        y = X[:, 0] + rng.normal(scale=0.5, size=40)
        cols = [f'P{j:02d}__mean' for j in range(p)]
        seen: list = []
        out = fs.score_feature_set(X, y, cols, months=['2025-01'] * 20 + ['2025-02'] * 20, progress=seen.append)
        assert out['model_kind'] == kind == fit_batch_model(X, y, columns=cols).mapping_kind
        assert out['available'] and out['features'] == cols and out['n_features'] == p and out['n_params'] == p
        assert seen == sorted(seen) and seen[-1] == pytest.approx(1.0) and len(seen) == 5 + 5 + 2
        assert out['reduce_warn'] is True  # 40 < 2 × 30
    X = rng.normal(size=(40, 6))
    cols = ['P01__mean', 'P01__std', 'P02__mean', 'P02__std', 'P03__mean', 'P03__std']
    out = fs.score_feature_set(X[:, :4], X[:, 0], cols[:4])
    assert out['reduce_warn'] is False and out['n_params'] == 2 and out['month']['model'] is None
    assert fs.score_feature_set(X[:10, :5], X[:10, 0], cols[:5])['reduce_warn'] is False  # 10 = 2 × 5：不必降維（條件是「少於」）
    assert fs.score_feature_set(X[:10], X[:10, 0], cols)['reduce_warn'] is True            # 10 < 2 × 6
    few = fs.score_feature_set(X[:9, :4], X[:9, 0], cols[:4])
    assert few['available'] is False and '10' in few['reason'] and 'time' not in few
    assert fs.score_feature_set(X[:10, :4], X[:10, 0], cols[:4])['available'] is True
    # 「差很多」只在交錯切比依時間「高」0.2 以上時寫（實作者擇定、待主代理確認）：那句話說的是「交錯看起來比較好、其實只認得段」；
    # 依時間反而高很多時那句話不成立，不能照絕對值警告
    yb = np.linspace(1.0, 3.0, 20)
    back = fs.score_feature_set(np.column_stack([np.arange(20), np.zeros(20)]), yb, ['P01__mean', 'P02__mean'],
                                make=lambda: _Blocky(yb))
    assert back['gap'] < -0.2 and back['gap_warn'] is False and back['model_kind'] is None
    # 交錯切自己也是負的時（畫面走查：示範資料交錯 −0.08、依時間 −43.07），「模型可能只認得是哪一段期間」這個解釋不成立——它連
    # 混在一起的期間都猜不準——差再多也不寫那句（AF5a 修正回合 F9）
    far = fs.score_feature_set(np.column_stack([np.arange(20), np.zeros(20)]), yb, ['P01__mean', 'P02__mean'],
                               make=_FarInBlocks)
    assert far['interleaved']['model']['r2'] < 0 and far['gap'] > 0.2 and far['gap_warn'] is False, far['gap']


class _Blocky:
    """建模的批是連續的一兩段（依時間塊）時猜得準、交錯建模時猜 0：讓依時間的 R² 遠高於交錯。"""

    def __init__(self, y):
        self.y = y

    def fit(self, X, y):
        pos = np.asarray(X[:, 0], dtype=int)
        self.runs = 1 + int((np.diff(pos) != 1).sum())
        return self

    def predict(self, X):
        pos = np.asarray(X[:, 0], dtype=int)
        return self.y[pos] if self.runs <= 2 else np.zeros(len(pos))


class _FarInBlocks:
    """依時間建模（建模的批是連續的一兩段）時猜得非常離譜，交錯建模時猜建模批的平均：交錯切的 R² 比 0 小一點，依時間差很多。"""

    def fit(self, X, y):
        pos = np.asarray(X[:, 0], dtype=int)
        self.runs = 1 + int((np.diff(pos) != 1).sum())
        self.mean = float(np.mean(y))
        return self

    def predict(self, X):
        return np.full(len(X), self.mean + (50.0 if self.runs <= 2 else 0.0))


def test_time_blocks_see_through_the_line_like_trap_that_interleaved_folds_fall_into():
    """WHY（設計 §2.6、§4.2「依時間驗證＋基準＋交錯並列：這個功能存在的理由」）：化驗值和參數都跟著操作點換段、彼此無關時
    （「像這條線」），交錯切（類似隨機切）看起來不錯——模型只要認得是哪一段就猜得準；依時間 5 塊才看得出它預測不了沒看過的
    期間：成績不能贏「前一批化驗值」10%（第⑧關的說法會是「沒有預測力」或「預測不如上一批化驗值」），交錯切的 R² 高出 0.2 以上
    時要警告。只看依時間的數字時，有人把折法改回交錯不一定會紅，所以兩個都要比。反過來，真的有關的「可預測」夾具要贏過兩個
    基準 10% 以上、不出現警告——否則這套考法連真的預測力都認不出來。依月份分組的成績只記下來（本批量測，像這條線 5 個種子的
    R²：依時間 −0.74～0.39、依月份 −0.23～0.63、交錯 0.45～0.81，前一批化驗值 0.60～0.84；試用回報的真實資料是依時間
    −0.35～0.01、依月份 0.01、隨機切 0.47、前一批 0.33，report.md:457-463）。"""
    months = [f'm{i // 30}' for i in range(300)]
    for seed in range(5):
        X, y, _seg = fx.line_like_batches(seed)
        out = fs.score_feature_set(X, y, [f'P{j:02d}__mean' for j in range(X.shape[1])], months=months)
        t, inter = out['time'], out['interleaved']
        assert inter['model']['r2'] > 0.3, seed                                      # 陷阱存在
        assert t['model']['rmse'] > 0.9 * t['last_value']['rmse'], seed              # 依時間：沒有贏前一批化驗值 10%
        assert out['gap'] == pytest.approx(inter['model']['r2'] - t['model']['r2']) and out['gap_warn'] is True, seed
        assert np.isfinite(out['month']['model']['r2']), seed
    for seed in range(3):
        X, y, _seg = fx.predictable_batches(seed)
        out = fs.score_feature_set(X, y, [f'P{j:02d}__mean' for j in range(X.shape[1])], months=months)
        t = out['time']
        assert t['model']['rmse'] <= 0.9 * min(t['last_value']['rmse'], t['mean']['rmse']), seed
        assert out['gap_warn'] is False, seed


def test_preprocess_drops_indicators_that_are_not_finite_or_hardly_change():
    """WHY（設計 §2.6「前處理」）：含非有限值的指標（例如變異係數遇到平均接近 0）算不出等級相關、也進不了模型；幾乎不變的指標
    （標準差 < 1e-9）沒有資訊，PLS 遇到全常數還會壞掉。前處理只看呼叫端給的批（精靈只給建模用的批），去掉的要寫原因，畫面才
    說得出「為什麼這個指標不在表裡」。"""
    rng = np.random.default_rng(2)
    X = rng.normal(size=(20, 4))
    X[3, 1] = np.nan
    X[:, 2] = 5.0
    X[:, 3] = 5.0 + 1e-12 * rng.normal(size=20)
    out = fs.preprocess(X, ['a', 'b', 'c', 'd'])
    assert out['kept'] == ['a'] and out['dropped'] == {'b': 'nonfinite', 'c': 'constant', 'd': 'constant'}


# ================================================================ AF5b：第⑦關挑特徵（完整版）
# 設計 design_v1.md 第四版 §2.6（「AF5b 擇定」、「計算」的 AF5b 三組、穩定度、推薦規則 K4、前處理）、§4.2 和 §2.6 有關的各列。
# 新函式、新鍵只在測試裡取（fs.xxx）：未改的程式上各自紅在「沒有這個函式／鍵」；判法的改動紅在數字。


def test_preprocess_marks_near_copies_and_automatic_groups_keep_only_the_earlier_one():
    """WHY（設計 §2.6「前處理」；交接 README §2.2a「AF5a 留給後面的批」AF5b 項）：兩兩相關 ≥ 0.999 的指標標「疑似重複」，自動挑選
    （全部、PCA 代表參數、逐步迴歸）只留欄序在前的那個；使用者可以加回（專家組照樣能評，R-07 原則：只標示、不自動刪）。同一個訊號
    放兩次，「全部」的指標數會膨脹（降維提醒、推薦規則的 (c) 跟著錯），PCA 會把同一個方向算兩次，逐步迴歸會在兩個幾乎一樣的指標間
    亂選。反過來的複本（負相關）也是同一個訊號。依欄序和前面「留下來的」比（前面那個本身是重複的，就不拿它當代表）。既有測試沒有
    覆蓋（AF5a 沒做這一條）。"""
    rng = np.random.default_rng(6)
    n = 80
    a, b, c = rng.normal(size=(3, n))
    X = np.column_stack([a, b, 2 * a + 3 + 1e-4 * rng.normal(size=n), c, -b + 1e-4 * rng.normal(size=n),
                         a + 0.1 * rng.normal(size=n)])
    cols = ['P01__mean', 'P02__mean', 'P03__mean', 'P04__mean', 'P05__mean', 'P06__mean']
    out = fs.preprocess(X, cols)
    assert out['kept'] == cols and out['dropped'] == {}
    dup = out['duplicates']
    assert sorted(dup) == ['P03__mean', 'P05__mean'], dup                      # P06 和 P01 相關約 0.995：不算
    assert dup['P03__mean']['of'] == 'P01__mean' and dup['P03__mean']['r'] > 0.999
    assert dup['P05__mean']['of'] == 'P02__mean' and dup['P05__mean']['r'] < -0.999
    assert out['auto'] == ['P01__mean', 'P02__mean', 'P04__mean', 'P06__mean']
    y = a + b + rng.normal(size=n)
    groups = fs.score_groups(X, y, cols, auto=out['auto'])
    assert groups['all']['features'] == out['auto']
    for g in ('pca', 'stepwise'):
        assert set(groups[g]['features']) <= set(out['auto']), (g, groups[g]['features'])
    expert = fs.score_feature_set(X, y, cols)  # 專家可以加回疑似重複的指標，照樣評分
    assert expert['available'] and expert['features'] == cols
    # 一串很像的：a～b、b～c 都 ≥ 0.999，a～c 卻不到。b 是 a 的複本；c 只和前面「留下來當代表的」（a）比，不到 0.999 就留著——
    # 不能因為像一個已經被當成複本的指標，就把它也丟掉（一路丟下去，最後會丟掉和代表其實不一樣的訊號）
    m = 4000
    base = rng.normal(size=m)
    b2 = base + 0.04 * rng.normal(size=m)
    c2 = b2 + 0.04 * rng.normal(size=m)
    chain = fs.preprocess(np.column_stack([base, b2, c2]), ['A__mean', 'B__mean', 'C__mean'])
    C = np.corrcoef(np.column_stack([base, b2, c2]).T)
    assert C[0, 1] >= 0.999 and C[1, 2] >= 0.999 and C[0, 2] < 0.999, C  # 前提
    assert chain['duplicates'] == {'B__mean': {'of': 'A__mean', 'r': pytest.approx(C[0, 1])}}
    assert chain['auto'] == ['A__mean', 'C__mean']


def test_one_segment_keeps_the_af5a_halves_exactly_instead_of_subtracting_a_constant():
    """WHY（設計 §2.6「AF5b 擇定」第 1 點：只框一段或沒框時，算法和以前逐位相同，程式另寫分支、不靠減常數）：減掉一個常數在數學上
    不改等級，浮點數卻會——數值範圍很大時，減完常數，相近的值會變成同一個數，等級就跟著變。前 20 批有一個 1e20 的離群值時，前半的
    平均約 5e18，減掉它以後 1～19 全部變成同一個數；只有一段時前後半要照原值算（和 AF5a 相同）。既有測試沒有覆蓋（新分支）。"""
    n = 40
    x = np.arange(n, dtype=float)
    x[0] = 1e20
    y = np.arange(n, dtype=float) + np.random.default_rng(9).normal(scale=3, size=n)
    assert abs(_sp(x[:20] - x[:20].mean(), y[:20]) - _sp(x[:20], y[:20])) > 0.1  # 前提：減常數真的會改等級
    for seg in (None, np.zeros(n, dtype=int)):
        out = fs.univariate_table(x[:, None], y, ['P01__mean'], segments=seg)
        row = out['rows'][0]
        assert out['within'] is False and out['n_segments'] == 1
        assert row['rho_first'] == pytest.approx(_sp(x[:20], y[:20]), abs=1e-12)
        assert row['rho_second'] == pytest.approx(_sp(x[20:], y[20:]), abs=1e-12)


def _demean_cols(A, seg):
    return np.column_stack([_demean(A[:, j], seg) for j in range(A.shape[1])])


def _within(seed, beta, n_true):
    """「像這條線」加上段內真的有關：化驗值多加 beta × 前 n_true 個指標扣各段平均後的值（段的水準照舊和化驗值無關）。統計審查的
    候選夾具（af5bprop\\stat\\test_probe_proposed.py 的 within）。"""
    X, y, seg = fx.line_like_batches(seed)
    return X, y + beta * _demean_cols(X[:, :n_true], seg).sum(axis=1), seg


def test_halves_subtract_each_segments_own_mean_so_a_within_segment_relation_is_not_hidden():
    """WHY（設計 §2.6「AF5b 擇定」第 1 點；AF5a 走查的 P02：扣段平均後等級相關 0.73，前半卻只有 −0.07，沒被判穩定）：段與段的水準差
    很大、而且和化驗值的段水準方向相反時，用原值算的前後半被「是哪一段」主導，段內真正的關係就被蓋掉。框了兩段以上時，前半期只用
    前半期的批、每一段減掉它在前半期裡的平均再算（後半期同理），段內的關係才看得到：
    - 手做的 P02 型例子（統計審查的探針 (b)）：用原值算的前後半都是負的，各半自扣後三個都是正的、判前後期同向；
    - 統計審查的候選夾具（「像這條線」＋段內 β＝0.5 的 1 個真參數，50 個種子）：真參數判同向 ≥ 90%（本批量到 98%，舊判法 34%），
      結論寫「有」≥ 35 個種子（本批 43 個）；
    - 只在前半期有關、後來消失（β＝1、3 個真參數）：判同向 ≤ 8%（本批 2.7%，舊判法 24.7%）——前後期都同向才算；
    - 不是「先扣全期段平均再切兩半」（現場審查偏好、主代理沒採用）：中間那一段跨過前後半的分界、段內有漂移時，那種做法的前半用到
      後半的批（整段的平均），兩半不再是兩次獨立的檢查——這個例子它會判同向、各半自扣不會。
    既有測試沒有覆蓋（新判法）。"""
    rng = np.random.default_rng(11)
    n = 120
    seg = np.repeat(np.arange(6), n // 6)
    ylev = np.array([0.0, 3.0, -3.0, 2.0, -2.0, 1.0])
    xlev = np.array([0.0, -9.0, 9.0, -6.0, 6.0, -3.0])  # 段的水準和化驗值的段水準方向相反
    dev = rng.normal(size=n)
    y = ylev[seg] + dev
    x = xlev[seg] + dev + 0.5 * rng.normal(size=n)        # 段內跟著化驗值走
    row = fs.univariate_table(x[:, None], y, ['P02__mean'], segments=seg)['rows'][0]
    assert _sp(x[:60], y[:60]) < -0.2 and _sp(x[60:], y[60:]) < -0.2  # 前提：用原值算的前後半是負的（舊判法判不同向）
    assert row['rho_first'] > 0.8 and row['rho_second'] > 0.8 and row['rho_demeaned'] > 0.8 and row['stable'] is True
    yes = 0
    hit = 0
    for seed in range(50):
        X, yw, sg = _within(seed, 0.5, 1)
        out = fs.univariate_table(X, yw, [f'P{j:02d}__mean' for j in range(X.shape[1])], segments=sg)
        hit += out['rows'][0]['stable']
        yes += bool(out['beats_t0'])
    assert hit >= 45 and yes >= 35, (hit, yes)
    gone = 0
    for seed in range(50):
        X, yl, sg = fx.line_like_batches(seed)
        slope = np.where(np.arange(len(yl)) < len(yl) // 2, 1.0, 0.0)
        yl = yl + slope * _demean_cols(X[:, :3], sg).sum(axis=1)
        out = fs.univariate_table(X, yl, [f'P{j:02d}__mean' for j in range(X.shape[1])], segments=sg)
        gone += sum(r['stable'] for r in out['rows'][:3])
    assert gone <= 12, gone  # 150 次（50 個種子 × 3 個參數）的 8%
    m = 40
    sg = np.repeat([0, 1, 2], [10, 20, 10])                 # 第 2 段跨過前後半的分界（第 20 批）
    t = np.arange(m, dtype=float)
    drift = np.where(sg == 1, (t - 20) / 10.0, 0.0)          # 這一段裡化驗值和參數一起漂移
    ys = rng.normal(size=m) + 2.0 * drift
    xs = rng.normal(size=m) + 2.0 * drift
    row = fs.univariate_table(xs[:, None], ys, ['P03__mean'], segments=sg)['rows'][0]
    r1, r2, _rd = _halves(xs[:, None], ys, sg, 0)
    assert row['rho_first'] == pytest.approx(r1, abs=1e-12) and row['rho_second'] == pytest.approx(r2, abs=1e-12)
    a1 = _sp(_demean(xs, sg)[:20], _demean(ys, sg)[:20])     # 先扣全期段平均再切兩半
    a2 = _sp(_demean(xs, sg)[20:], _demean(ys, sg)[20:])
    assert min(a1, a2) >= 0.2 and row['stable'] is False, (a1, a2, r1, r2)  # 那種做法判同向；各半自扣不判
    # 剛好框兩段也要各半自扣（既有測試沒有覆蓋（AF5b 驗證者 v1 的變異 Y04 存活）：上面都是 3、4、6 段，「3 段以上才各半自扣」時
    # 照樣綠）。第 1 段跨過前後半的分界（第 30 批），段的水準和化驗值的段水準方向相反
    g2 = np.random.default_rng(3)
    sg2 = np.repeat([0, 1], [20, 40])
    d2 = g2.normal(size=60)
    y2 = np.where(sg2 == 0, 0.0, 3.0) + d2
    x2 = np.where(sg2 == 0, 0.0, -9.0) + d2 + 0.5 * g2.normal(size=60)
    two = fs.univariate_table(x2[:, None], y2, ['P04__mean'], segments=sg2)
    w1 = _halves(x2[:, None], y2, sg2, 0)[0]
    assert abs(w1 - _sp(x2[:30], y2[:30])) > 0.2  # 前提：各半自扣和原值算出來不一樣
    assert two['within'] is True and two['rows'][0]['rho_first'] == pytest.approx(w1, abs=1e-12)


def test_pca_picks_one_representative_indicator_per_main_direction_without_looking_at_lab_values():
    """WHY（設計 §2.6「AF5b 加的三組」PCA 代表參數）：標準化後做主成分，保留到累積變異 90%（config.pca_var_explained）、最多 15 個；
    每個主成分依序挑「載荷絕對值最大、還沒被挑過」的指標——白話「每個主要的變化方向挑一個最有代表性的參數」。它不看化驗值（沒有
    化驗值這個輸入），所以比較不會挑出「看起來很準」的組合，可以當對照。確定性（不用亂數）。既有測試沒有覆蓋（新函式）。"""
    rng = np.random.default_rng(4)
    n = 200
    f = rng.normal(size=(n, 3))
    e = rng.normal(size=(n, 6))
    # 3 個方向：A 有 3 個指標（第 1 個雜訊最少）、B 有 2 個（第 0 個雜訊最少）、C 只有 1 個；標準化後變異約 3、2、1
    X = np.column_stack([f[:, 0] + 0.3 * e[:, 0], f[:, 0] + 0.05 * e[:, 1], f[:, 0] + 0.3 * e[:, 2],
                         f[:, 1] + 0.05 * e[:, 3], f[:, 1] + 0.3 * e[:, 4], f[:, 2] + 0.05 * e[:, 5]])
    out = fs.select_pca(X)
    assert out['n_components'] == 3 and out['picked'] == [1, 3, 5], out  # 2 個方向只到約 83%，要 3 個才過 90%
    assert out['explained'] >= 0.9 and fs.select_pca(X) == out           # 確定性
    many = fs.select_pca(rng.normal(size=(300, 40)))                     # 40 個獨立的指標：要 30 幾個方向才到 90%，最多 15 個
    assert many['n_components'] == 15 and len(set(many['picked'])) == 15
    few = fs.select_pca(rng.normal(size=(8, 40)))                        # 批比指標少：方向最多 批數 − 1 個
    assert 1 <= few['n_components'] <= 7 and len(set(few['picked'])) == few['n_components']
    # 兩個方向的最大載荷落在同一個指標時，第二個方向改挑還沒被挑過、載荷次大的
    g = rng.normal(size=(n, 2))
    Y = np.column_stack([g[:, 0] + g[:, 1], g[:, 0] + 0.2 * rng.normal(size=n), g[:, 1] + 0.2 * rng.normal(size=n)])
    two = fs.select_pca(Y)
    assert len(two['picked']) == len(set(two['picked'])) == two['n_components']
    import inspect
    params = inspect.signature(fs.select_pca).parameters
    assert list(params)[0] == 'X' and 'y' not in params


def _ols_p(X, y, cols):
    """普通最小平方（含截距、原始尺度）每個係數的雙尾 t 檢定 p 值：測試自己的寫法，和產品分開。"""
    from scipy import stats
    A = np.column_stack([np.ones(len(y)), X[:, cols]])
    beta = np.linalg.lstsq(A, y, rcond=None)[0]
    resid = y - A @ beta
    df = len(y) - A.shape[1]
    cov = (resid @ resid / df) * np.linalg.inv(A.T @ A)
    t = beta[1:] / np.sqrt(np.diag(cov)[1:])
    return 2 * stats.t.sf(np.abs(t), df)


def test_stepwise_adds_below_p_005_drops_above_p_010_caps_ties_by_column_and_uses_plain_ols_p_values():
    """WHY（設計 §2.6「逐步迴歸」）：標準化、普通最小平方；雙向逐步，進入 p < 0.05、移出 p > 0.10，最多 min(10, 建模批數 ÷ 10) 個；
    同分依 p 值再依欄序（確定性）。p 值用 numpy／scipy 算、不引入 statsmodels，要和普通最小平方（含截距）的 t 檢定一樣——算錯了，
    「看起來很準」的參數就會被放進來或漏掉。雙向：先進來的指標在別的進來之後變得多餘，要拿掉（只會加不會拿的寫法會留下它）。
    既有測試沒有覆蓋（新函式）。"""
    rng = np.random.default_rng(8)
    n = 200
    x1, x2 = rng.normal(size=(2, n))
    y = x1 + x2 + 0.1 * rng.normal(size=n)
    x3 = x1 + x2 + 0.5 * rng.normal(size=n)               # 和化驗值最相關，第一個進來；x1、x2 都進來後變多餘
    noise = rng.normal(size=(n, 3))
    X = np.column_stack([noise[:, 0], x3, x1, noise[:, 1], x2, noise[:, 2]])
    out = fs.select_stepwise(X, y)
    acts = [s[:2] for s in out['steps']]
    assert acts[0] == ('add', 1) and ('drop', 1) in acts and sorted(out['picked']) == [2, 4], out['steps']
    # p 值：中等強度的關係，和獨立的普通最小平方比對（最後的模型、以及每一次加進來時那一個指標的 p 值）
    w = rng.normal(size=(n, 5))
    yw = 0.5 * w[:, 1] + 0.5 * w[:, 3] + rng.normal(size=n)
    got = fs.select_stepwise(w * [1.0, 5.0, 0.1, 30.0, 2.0] + 7.0, yw)   # 尺度、平移不影響 p 值（內部標準化）
    assert {1, 3} <= set(got['picked'])
    assert got['p_values'] == pytest.approx(_ols_p(w, yw, got['picked']).tolist(), rel=1e-6)
    upto: list = []
    for act, j, p in got['steps']:
        if act == 'add':
            upto.append(j)
            assert p == pytest.approx(_ols_p(w, yw, upto)[-1], rel=1e-6) and p < 0.05
        else:
            upto.remove(j)
    # 最多 min(10, 批數 ÷ 10) 個：35 批 → 3 個（6 個都有關也只挑 3 個）；9 批 → 0 個（不挑）
    z = rng.normal(size=(35, 6))
    assert len(fs.select_stepwise(z, z.sum(axis=1) + 0.1 * rng.normal(size=35))['picked']) == 3
    tiny = fs.select_stepwise(z[:9], z[:9].sum(axis=1))
    assert tiny['picked'] == [] and tiny['cap'] == 0
    # AF5b 修正回合 F7（主代理擇定：主畫面不出現「p 值」，專門用語只放工程細節）：一個都沒挑出時，成績表下面那一行的原因直接顯示在
    # 主畫面，要寫白話（既有測試沒有覆蓋這句）。化驗值整段一樣：沒有一個指標幫得上忙
    flat = fs.score_selection(z, np.full(35, 2.0), [f'P{j:02d}__mean' for j in range(6)], 'stepwise')
    assert flat['available'] is False and '逐步迴歸沒有挑出任何指標' in flat['reason'] and 'p 值' not in flat['reason']
    # AF5b 修正回合 1b 第 4 點：建模用的批不到 10 批時，原因和成績表下面那句（修正回合 F15）同一個意思，不寫「最多只能挑 0 個指標」
    few = fs.score_selection(z[:9], z[:9].sum(axis=1), [f'P{j:02d}__mean' for j in range(6)], 'stepwise')
    assert few['available'] is False and few['reason'] == '建模用的批太少，逐步迴歸挑不了指標。', few['reason']
    # 同分依欄序：兩個一模一樣的指標，挑欄序在前的（後面那個和它完全共線，之後也不會進來）
    u = rng.normal(size=n)
    twin = fs.select_stepwise(np.column_stack([rng.normal(size=n), u, u]), u + 0.5 * rng.normal(size=n))
    assert 1 in twin['picked'] and 2 not in twin['picked']
    assert fs.select_stepwise(X, y) == out  # 確定性
    import inspect
    assert 'statsmodels' not in inspect.getsource(fs)


class _Spy:
    """記下每一次挑參數時拿到的批（X 第 0 欄放批的位置）；挑第 1 欄。"""

    def __init__(self, log):
        self.log = log

    def __call__(self, Xs, ys):
        self.log.append(sorted(int(v) for v in Xs[:, 0]))
        return [1]


def test_nested_selection_sees_only_the_other_blocks_so_the_test_block_lab_values_cannot_leak():
    """WHY（設計 §2.6「評分」：資料驅動的挑法在每一輪只看其他 4 塊重挑；§4.2「挑特徵：不洩漏」）：挑參數時偷看到考題，是「看起來很準」
    的主要來源（需求檔 §6 第 2 點）。每一輪挑參數只能拿到那一輪建模用的批：其他塊、而且拿掉和考題塊共用製程列的批（和建模同一組，
    實作者擇定）。把考題那一塊與被拿掉的批的化驗值換成亂數，那一輪挑出的參數要完全不變。交錯切、依月份分組也一樣每一輪重挑
    （實作者擇定：兩種對照和依時間的差距才只來自折法，不是來自挑參數偷看）。既有測試沒有覆蓋（新功能）。"""
    n = 60
    X, y, _seg = fx.predictable_batches(0, n=n, p=8)
    X = np.column_stack([np.arange(n), X])
    spans = [(10 * i, 10 * i + 12) for i in range(n)]       # 相鄰兩批共用 2 列
    folds = np.repeat(np.arange(5), 12)
    log: list = []
    out = fs.nested_time_cv(X, y, _Spy(log), spans=spans)
    for f in range(5):
        test = set(np.flatnonzero(folds == f))
        purged = {i for i in range(n) if i not in test and any(abs(i - t) == 1 for t in test)}
        assert log[f] == sorted(set(range(n)) - test - purged), f
    assert out['picks'] == [[1]] * 5 and out['purged'] == 8
    log.clear()
    fs.interleaved_cv(X, y, select=_Spy(log))
    assert log == [[i for i in range(n) if i % 5 != f] for f in range(5)]
    log.clear()
    months = [f'2025-{1 + i // 12:02d}' for i in range(n)]
    fs.month_group_cv(X, y, months, select=_Spy(log))
    assert log == [[i for i in range(n) if i // 12 != g] for g in range(5)]
    step = lambda Xs, ys: fs.select_stepwise(Xs[:, 1:], ys)['picked']  # noqa: E731
    base = fs.nested_time_cv(X, y, step, spans=spans)['picks']
    for f in range(5):
        test = set(np.flatnonzero(folds == f))
        hidden = sorted(test | {i for i in range(n) if i not in test and any(abs(i - t) == 1 for t in test)})
        y2 = y.copy()
        y2[hidden] = np.random.default_rng(f).normal(scale=50.0, size=len(hidden))
        assert fs.nested_time_cv(X, y2, step, spans=spans)['picks'][f] == base[f], f
    # 每一輪的模型只用那一輪挑到的欄（既有測試沒有覆蓋（AF5b 驗證者 v1 的變異 M10 存活）：每一輪挑了參數、模型卻照樣用全部的欄時，
    # 上面每一條照樣綠，資料驅動那兩組列出來的其實是「全部」的成績）。挑法固定回第 2 欄，假模型只猜「拿到的矩陣」的第 0 欄：拿到的是
    # 挑過的欄時猜的就是第 2 欄；拿到全部的欄時猜的是第 0 欄（批的位置，差很遠）
    fixed = fs.nested_time_cv(X, y, lambda Xs, ys: [2], make=_Copy)
    ev = np.arange(1, n)
    want = float(np.sqrt(np.mean((y[ev] - X[ev, 2]) ** 2)))
    assert abs(want - float(np.sqrt(np.mean((y[ev] - X[ev, 0]) ** 2)))) > 1.0  # 前提：猜錯欄時成績差很多
    assert fixed['model']['rmse'] == pytest.approx(want) and fixed['picks'] == [[2]] * 5


def test_stability_counts_parameters_not_indicators_and_fixed_groups_count_blocks_beating_the_better_baseline():
    """WHY（設計 §2.6「穩定度」；審查 A S6）：資料驅動的組在**參數層級**看穩定——「P12 的平均」「P12 的標準差」都算 P12（同一個參數
    換一種統計量被挑，不算不穩定）。重疊度＝前一半和後一半各挑一次，挑到的參數交集 ÷ 聯集；另列每個參數在 5 輪裡被挑中幾次（同一輪
    挑到同一個參數的兩個指標只算一次）。固定組（全部、專家）看「5 塊裡有幾塊贏過兩個基準中較好的那個」：每一塊用那一塊被評估的批
    算三個 RMSE。既有測試沒有覆蓋（新功能）。"""
    cols = ['P01__mean', 'P01__std', 'P02__mean', 'P03__max']
    st = fs.selection_stability([0, 2], [1, 3], [[0], [1], [0, 2], [3], [0, 1]], cols)
    assert st['first'] == ['P01', 'P02'] and st['second'] == ['P01', 'P03'] and st['overlap'] == pytest.approx(1 / 3)
    assert st['counts'] == {'P01': 4, 'P02': 1, 'P03': 1}
    assert fs.selection_stability([], [], [[], [], [], [], []], cols)['overlap'] is None  # 前後半都沒挑出：算不出
    assert fs.selection_stability([0], [1], [[0]] * 5, cols)['overlap'] == 1.0             # 平均、標準差都是 P01
    n = 20
    rng = np.random.default_rng(3)
    y = rng.normal(size=n)
    noise = rng.normal(size=n) * np.repeat([0.2, 1.2, 0.8, 0.5, 2.5], 4)  # 每一塊猜得準的程度不同（第 2 塊只贏前一批化驗值、輸給全期平均）
    X = np.column_stack([y + noise, rng.normal(size=n)])
    t = fs.time_cv(X, y, make=_Copy)
    pred = X[:, 0]
    last = np.r_[np.nan, y[:-1]]
    wins = wins_max = 0
    for f in range(5):
        b = range(4 * f, 4 * f + 4)
        ev = [i for i in b if i >= 1]
        mean = y[[i for i in range(n) if i not in b]].mean()
        want = [float(np.sqrt(np.mean((y[ev] - v) ** 2))) for v in (pred[ev], last[ev], np.full(len(ev), mean))]
        got = t['blocks'][f]
        assert [got['model'], got['last_value'], got['mean']] == pytest.approx(want) and got['n_eval'] == len(ev)
        wins += want[0] < min(want[1], want[2])
        wins_max += want[0] < max(want[1], want[2])
    assert fs.block_wins(t) == wins and 0 < wins < 5 and wins_max != wins  # 前提：有贏、有輸，而且有一塊只贏其中一個基準
    s = fs.score_feature_set(X, y, ['P01__mean', 'P02__mean'], make=_Copy)
    assert s['stability'] == {'kind': 'fixed', 'wins': wins, 'blocks': 5}
    # 資料驅動的組，前一半、後一半真的各挑一次（既有測試沒有覆蓋（AF5b 驗證者 v1 的變異 M13 存活）：後一半也拿前一半的批挑時，
    # 重疊度永遠是 1，推薦的 (b)「穩定」永遠過）。前一半化驗值跟著 P01、後一半跟著 P04：前一半要挑到 P01、後一半要挑到 P04，
    # 重疊度不到 0.5（只看挑參數，模型用不學的 _Copy）
    r2 = np.random.default_rng(2)
    m = 200
    Xh = r2.normal(size=(m, 6))
    yh = np.where(np.arange(m) < m // 2, Xh[:, 1], Xh[:, 4]) + 0.3 * r2.normal(size=m)
    sel = fs.score_selection(Xh, yh, [f'P{j:02d}__mean' for j in range(6)], 'stepwise', make=_Copy)
    assert 'P01__mean' in sel['halves']['first'] and 'P04__mean' in sel['halves']['second'], sel['halves']
    assert sel['stability']['overlap'] < 0.5, sel['stability']


class _Copy:
    """猜第 0 欄（不學）：讓每一塊的成績照第 0 欄的雜訊大小變。"""

    def fit(self, X, y):
        return self

    def predict(self, X):
        return np.asarray(X[:, 0], dtype=float)


def _group(rmse, *, last=1.0, mean=1.2, n_features=4, n_params=4, reduce=False, overlap=None, wins=None, r2_within=0.3):
    # 呼叫方式改變（F1，施工圖 specs/F1.md §6 第 2 條）：推薦 (a) 也讀「各塊自己比的 R²」（time.r2_within）；預設 0.3 大於門檻 0，
    # 既有的推薦測試期望值都不變
    stab = ({'kind': 'fixed', 'wins': wins, 'blocks': 5} if overlap is None
            else {'kind': 'selected', 'overlap': overlap})
    return {'available': True, 'n_features': n_features, 'n_params': n_params, 'reduce_warn': reduce,
            'time': {'model': {'rmse': rmse}, 'last_value': {'rmse': last}, 'mean': {'rmse': mean}, 'r2_within': r2_within},
            'stability': stab}


def test_recommendation_needs_all_three_conditions_breaks_ties_and_says_why_when_nothing_predicts():
    """WHY（設計 §2.6「推薦規則」K4，暫定）：候選要同時符合 (a) 依時間的 RMSE ≤ 兩個基準中較好者的 0.9 倍、(b) 穩定（資料驅動的組參數
    層級重疊度 ≥ 0.5；固定組 5 塊至少 4 塊贏基準）、(c) 建模批數 ≥ 2 × 指標數（不必降維、下鑽指得出參數）；符合的裡面取 RMSE 最小的，
    同分取參數少的，再依「PCA、逐步、專家、全部」。都預測不了時在符合 (c) 的組裡推薦依時間成績最好的，理由寫「依時間的成績沒有比兩個
    最簡單的猜法中較好的那個（這次是「…」）好 1 成以上，還不能當成有預測力；選這組是為了讓製程指標偏移檢查和下鑽能用」（AF5b 修正
    回合 F9 改字，原本寫「這些參數預測不了化驗值」）；「全部」只在它本身不需要降維時才推薦。邊界值（剛好 0.9 倍、剛好 0.5、剛好 4 塊）都
    算符合。只看一種情況的測試，在規則寫反或漏一條時也會綠。既有測試沒有覆蓋（新功能）。"""
    rec = fs.recommend({'all': _group(0.80, wins=5), 'pca': _group(0.85, overlap=0.6), 'stepwise': _group(0.70, overlap=0.4),
                        'expert': None})
    assert rec['group'] == 'all' and rec['kind'] == 'predictive'           # 逐步迴歸最準但不穩定（0.4 < 0.5）
    assert rec['checks']['stepwise'] == {'a': True, 'b': False, 'c': True}
    tie = fs.recommend({'all': _group(0.80, wins=5, n_params=3), 'pca': _group(0.80, overlap=0.5, n_params=3),
                        'stepwise': _group(0.80, overlap=0.9, n_params=2), 'expert': _group(0.80, wins=4, n_params=3)})
    assert tie['group'] == 'stepwise'                                       # 同分取參數少的
    tie2 = fs.recommend({'all': _group(0.80, wins=5), 'pca': _group(0.80, overlap=0.5), 'stepwise': _group(0.80, overlap=0.5),
                         'expert': _group(0.80, wins=4)})
    assert tie2['group'] == 'pca'                                           # 再依 PCA、逐步、專家、全部
    tie3 = fs.recommend({'pca': _group(0.80, overlap=0.6, n_params=3, n_features=6),
                         'stepwise': _group(0.80, overlap=0.6, n_params=3, n_features=3)})
    assert tie3['group'] == 'pca'  # 設計只寫「同分取參數少的，再依順序」：指標數不另外比（同一個參數的兩個統計量算同一個參數）
    assert fs.recommend({'all': _group(0.80, wins=5), 'expert': _group(0.80, wins=4)})['group'] == 'expert'
    edge = fs.recommend({'all': _group(0.9, wins=4), 'pca': _group(0.90001, overlap=1.0)})
    assert edge['group'] == 'all' and edge['kind'] == 'predictive'          # 剛好 0.9 倍、剛好 4 塊算符合
    assert edge['checks']['all']['a'] is True and edge['checks']['pca']['a'] is False  # 多一點就不算
    assert fs.recommend({'all': _group(0.5, wins=3)})['kind'] != 'predictive'          # 5 塊只贏 3 塊：不穩定
    big = fs.recommend({'all': _group(0.5, wins=5, reduce=True), 'pca': _group(1.3, overlap=0.2),
                        'stepwise': _group(1.1, overlap=0.0)})
    assert big['group'] == 'stepwise' and big['kind'] == 'fallback'         # 「全部」要降維：不推薦；其餘都預測不了
    # 期望值改變（AF5b 修正回合 F9，畫面走查 v2 建議 2）：原本寫「這些參數預測不了化驗值」——講得太重（走查：R² 0.45、比全期平均好
    # 34%，只是沒贏前一批化驗值 1 成）。改說依時間的成績沒有比兩個最簡單的猜法中較好的那個好 1 成以上，並寫出這次較好的是哪一個
    # （那一組自己的兩個基準裡 RMSE 較小的；同分寫「前一批化驗值」）；後半句照舊
    assert '依時間的成績沒有比兩個最簡單的猜法中較好的那個（這次是「前一批化驗值」）好 1 成以上，還不能當成有預測力' in big['reason']
    assert '選這組是為了讓製程指標偏移檢查和下鑽能用' in big['reason'] and '預測不了化驗值' not in big['reason']
    for last, mean, name in ((1.3, 1.0, '全期平均'), (1.0, 1.0, '前一批化驗值')):  # 全期平均較好；同分
        weak = fs.recommend({'all': _group(1.5, wins=0, last=last, mean=mean)})
        assert weak['kind'] == 'fallback' and f'（這次是「{name}」）' in weak['reason'], (last, mean, weak['reason'])
    none = fs.recommend({'all': _group(0.5, wins=5, reduce=True), 'pca': _group(0.5, overlap=1.0, reduce=True)})
    assert none['group'] is None and none['kind'] == 'none' and none['reason']
    skip = fs.recommend({'all': _group(1.1, wins=0), 'stepwise': {'available': False, 'reason': '沒有挑出任何指標'}})
    assert skip['group'] == 'all' and 'stepwise' not in skip['checks']
    # 一組都算不出成績（建模用的批太少）：不推薦，理由要說是算不出成績，不能說成「指標太多要降維」
    empty = fs.recommend({'all': {'available': False, 'reason': '建模用的批只有 9 批'}, 'pca': None})
    assert empty['group'] is None and empty['kind'] == 'none' and '算不出' in empty['reason'] and '降維' not in empty['reason']
    # 期望值改變（AF5b 修正回合 F14，畫面走查 v2 建議 7）：理由的句尾不再寫「不推薦任何一組」——畫面在前面已經加了「不推薦任何
    # 一組：」，原本同一句講兩次
    assert '不推薦任何一組' not in empty['reason']
    # 不列入推薦的組（實作者擇定：專家組從逐步迴歸挑的指標出發時，固定那一組考出來的成績看過全部建模用批的化驗值、會偏樂觀）：
    # 照樣算三條給畫面看，但不能被推薦，就算它最準
    leaky = fs.recommend({'all': _group(1.1, wins=0), 'pca': _group(1.2, overlap=0.2), 'expert': _group(0.5, wins=5)},
                         skip=('expert',))
    assert leaky['group'] == 'all' and leaky['skipped'] == ['expert'] and leaky['checks']['expert'] == {
        'a': True, 'b': True, 'c': True}


def test_on_predictable_data_stepwise_and_the_recommendation_find_the_real_parameters():
    """WHY（設計 §2.6、§4.2「挑特徵：找得到真的參數」）：「可預測」多種子：逐步迴歸與推薦組至少含 3 個真參數中的 2 個；推薦組不是
    「全部」（審查 A N14）；推薦組依時間的成績贏過兩個基準 10% 以上。只測「排序有輸出」的測試，在永遠挑錯參數時也會綠（比照
    batch_avm_design.md:65 的 precision@1 教訓）。資料驅動的組：前後半各挑一次的參數重疊 ≥ 0.5、真參數 5 輪都被挑中。背景計算要
    回報進度（設計 §2.6「成本」）。既有測試沒有覆蓋（新功能）。
    期望值改變（F2，施工圖 specs/F2.md §6 第 3 條；試點回報 R-30 第 1 點）：第⑦關多兩組——成分迴歸、係數縮小，都用「全部」那一組的
    指標、是固定組（穩定度看 5 塊贏幾塊）。用全部指標的三組（全部、成分迴歸、係數縮小）被推薦時，「推薦組至少含 2 個真參數」一定
    成立、等於沒檢查；這份資料上應該是會挑參數的組贏（修訂者試算 s4：逐步迴歸 RMSE 0.721／0.744／0.786，成分迴歸 0.745／0.768／0.815、
    係數縮小 0.745／0.767／0.811）。"""
    true = {'P00__mean', 'P01__mean', 'P02__mean'}
    for seed in range(3):
        X, y, _seg = fx.predictable_batches(seed)
        cols = [f'P{j:02d}__mean' for j in range(X.shape[1])]
        seen: list = []
        groups = fs.score_groups(X, y, cols, months=[f'm{i // 30}' for i in range(len(y))], progress=seen.append)
        assert set(groups) == {'all', 'pca', 'stepwise', 'pls', 'ridge'}, (seed, set(groups))
        for g in ('pls', 'ridge'):  # F2：兩組都用「全部」的指標、模型種類是自己、固定組
            assert groups[g]['features'] == groups['all']['features'] and groups[g]['model_kind'] == g, (seed, g)
            assert groups[g]['stability']['kind'] == 'fixed', (seed, g)
        assert seen == sorted(seen) and seen[-1] == pytest.approx(1.0), seed
        step = groups['stepwise']
        assert len(true & set(step['features'])) >= 2, (seed, step['features'])
        assert step['stability']['overlap'] >= 0.5 and all(step['stability']['counts'][c[:3]] == 5 for c in true), seed
        rec = fs.recommend(groups)
        assert rec['kind'] == 'predictive' and rec['group'] not in (None, 'all', 'pls', 'ridge'), (seed, rec)
        best = groups[rec['group']]
        assert len(true & set(best['features'])) >= 2, (seed, rec['group'], best['features'])
        t = best['time']
        assert t['model']['rmse'] <= 0.9 * min(t['last_value']['rmse'], t['mean']['rmse']), seed


def test_on_line_like_data_nothing_predicts_and_the_recommendation_keeps_drill_down_usable():
    """WHY（設計 §2.6「都預測不了時」、§4.2 同名列，K4）：化驗值和參數都跟著操作點換段、彼此無關時（「像這條線」），沒有一組依時間
    的成績贏得了兩個基準 10%；這時推薦的組要符合「建模批數 ≥ 2 × 指標數」（不必降維，製程指標偏移檢查與下鑽才指得出參數），理由寫
    「為了讓製程指標偏移檢查和下鑽能用」。推薦「全部」會讓下鑽指不出參數（K4）：指標多到要降維時（200 個指標、300 批）「全部」
    不能被推薦。既有測試沒有覆蓋（新功能）。
    期望值改變（F2，使用者 2026-11-18 裁決施工圖 specs/F2.md §12 第 1 題 (d)；§6 第 7 條）：都預測不了時預設改用成分迴歸，不再是 (c)
    成立的組裡成績最好的；『讓下鑽能用』只在成分迴歸不能用時成立。修訂者 s21 在這三個種子上用原型算過：都是成分迴歸（照舊那一組的
    1.01、1.00、1.06 倍，沒被擋）；拿掉成分迴歸時照舊推薦逐步迴歸、係數縮小、逐步迴歸，都不必降維。原本的斷言改對「拿掉成分迴歸」
    的推薦（(d) 的退路：成分迴歸不能用時，照舊的規則照樣讓下鑽能用）。(d) 的預設要降維、下鑽指不出參數（200 個指標時），是使用者
    2026-11-18 接受的代價。"""
    months = [f'm{i // 30}' for i in range(300)]
    for seed, p in ((0, 60), (1, 60), (2, 200)):
        X, y, _seg = fx.line_like_batches(seed, p=p)
        cols = [f'P{j:02d}__mean' for j in range(p)]
        groups = fs.score_groups(X, y, cols, months=months)
        for g, s in groups.items():
            if s and s.get('available'):
                t = s['time']
                assert t['model']['rmse'] > 0.9 * min(t['last_value']['rmse'], t['mean']['rmse']), (seed, g)
        rec = fs.recommend(groups)
        assert rec['group'] == 'pls' and rec['kind'] == 'pls_default' and rec['reason'] == fs.PLS_DEFAULT_REASON, (seed, rec)
        assert groups['pls']['reduce_warn'] is (p == 200), (seed, p)
        old = fs.recommend({g: s for g, s in groups.items() if g != 'pls'})
        best = groups[old['group']]
        assert old['kind'] == 'fallback' and best['n_batches'] >= 2 * best['n_features'], (seed, old)
        assert '為了讓製程指標偏移檢查和下鑽能用' in old['reason']
        if p == 200:
            assert groups['all']['reduce_warn'] is True and old['group'] != 'all'


# ================================================================ F2：第⑦關加成分迴歸、係數縮小（施工圖 specs/F2.md 2.2 版 §5.1）
# 新東西（score_groups 的 'pls'／'ridge'、tune_model、score_tuned、model_factory、RIDGE_GRID、PLS_DEFAULT_REASON…）一律在測試函式裡
# 經模組取：未改的程式上各條紅在 KeyError／AttributeError（不是 import 錯誤）。


def test_pls_group_beats_pca_when_quality_follows_a_few_points_outside_the_main_groups():
    """T-F2-1 WHY（試點回報 R-30 驗收「y 與少數低變異點位線性相關的合成資料上，PLS 組的成績優於 PCA 組」）：PCA 代表參數不看化驗值，
    只挑主要相關群的代表；化驗值的訊號在不屬於主要相關群的點位（標準化後變化小的方向）時它挑不到，成分迴歸（PLS）看化驗值、用全部
    指標，才猜得到（報告 R-30「和品質有關的訊號常常藏在變化小的方向」）。**這條只證明「比 PCA 代表參數好」**：同一份資料上「全部」
    （39 個指標 > 30，本來就是 PLS 5 個成分）與逐步迴歸也一樣準（施工圖 §2.6 s1：成分迴歸／全部 1.00～1.11、成分迴歸／逐步 0.96～1.11），
    不證明比現有每一組都好。成分迴歸組退化成和 PCA 一樣（例如只用 PCA 挑的指標）、或第⑦關根本沒有這一組時，這條會紅。既有測試沒有
    覆蓋（新組）。"""
    for seed in range(3):
        X, y = fx.low_variance_signal_batches(seed)
        cols = [f'P{j:02d}__mean' for j in range(X.shape[1])]
        groups = fs.score_groups(X, y, cols, months=[f'm{i // 30}' for i in range(len(y))])
        pca, pls = groups['pca'], groups['pls']
        assert set(pca['features']) & set(cols[-3:]) == set(), (seed, pca['features'])      # 前提：PCA 挑不到那 3 個點位
        assert pls['model_kind'] == 'pls' and pls['features'] == groups['all']['features'], seed
        assert 1 <= pls['tuned']['value'] <= DEFAULT.select_pls_max, (seed, pls['tuned'])
        assert pls['time']['model']['rmse'] <= 0.6 * pca['time']['model']['rmse'], seed      # 種子 0～2 量到最大 0.378
        assert pls['time']['r2_within'] > 0.6, (seed, pls['time']['r2_within'])              # 最小 0.836
        assert pca['time']['model']['r2'] < 0.1, (seed, pca['time']['model']['r2'])         # 最大 −0.022


def _two_dir(seed, n=120):            # 要 2 個以上方向才猜得準：兩群各 5 個相關約 0.99 的指標；化驗值＝第一群的共同變化＋第一群兩個指標的差
    rng = np.random.default_rng(seed)
    F = rng.normal(size=(n, 2))
    E = rng.normal(size=(n, 10))
    X = np.repeat(F, 5, axis=1) + 0.1 * E
    y = F[:, 0] + (E[:, 0] - E[:, 1]) / np.sqrt(2) + 0.3 * rng.normal(size=n)
    return X, y


def _flat_data(seed, n_vary, n_flat, n=60):   # n_vary 個一直會變的指標＋n_flat 個只在最後一塊（依時間 5 塊）會變的指標
    rng = np.random.default_rng(seed)
    V = rng.normal(size=(n, n_vary))
    last = np.array_split(np.arange(n), 5)[4]
    C = np.zeros((n, n_flat))
    C[last] = rng.normal(size=(len(last), n_flat)) * np.arange(1, n_flat + 1)
    y = (V[:, 0] if n_vary else C[:, 0]) + 0.5 * rng.normal(size=n)
    return np.hstack([V, C]), y


def test_tuning_picks_by_time_blocks_only_from_the_batches_it_is_given(monkeypatch):
    """T-F2-2 WHY（試點回報 R-30 第 1 點：「成分數用**依時間的**交叉驗證選」）：挑的時候只能看那一輪建模用的批（考題那一塊、驗證批都
    不能看）、裡面也要依時間分塊（畫面寫「依時間 5 塊…挑」），而且真的照誤差挑——永遠挑最簡單或最複雜的，都會讓成績看起來和挑法
    無關；只看 (a)(b) 抓不到「內層改成交錯切」（施工圖 §2.6 s2），所以 (i) 直接攔內層每一次建模收到哪些批。指標少、某一段幾乎不變時，
    只能讓那一組寫原因，不能讓整個第⑦關算不出來（1.0 版會，審查 A 必修 1、B 必修 3）；某一塊指標全都不變時那一塊是「猜建模批的
    平均」算出來的（不是靠保險接住，(h2) 的 cv_rmse[0]）。上限設定要真的接上（(j)）。既有測試沒有覆蓋（新函式）。"""
    from health_index.batch_avm import mapping as mp
    # (a) 要 2 個以上方向才猜得準：挑到的成分數至少 2（量到 7、10、6）
    for seed in range(3):
        X, y = _two_dir(seed)
        assert fs.tune_model('pls', X, y)['value'] >= 2, seed
    # (b) 純雜訊：成分最少、係數縮得多；可預測：係數縮得少
    for s in range(5):
        Xn = np.random.default_rng(s).normal(size=(120, 20))
        yn = np.random.default_rng(100 + s).normal(size=120)
        assert fs.tune_model('pls', Xn, yn)['value'] <= 2, s                       # 量到都是 1
        assert fs.tune_model('ridge', Xn, yn)['value'] >= 1.0, s                   # 量到 3.16、1000、1000、3.16、1000
    for s in range(3):
        Xp, yp = fx.predictable_batches(s)[:2]
        assert fs.tune_model('ridge', Xp, yp)['value'] <= 0.1, s                   # 量到 0.01、0.0316、0.0316
    # (c) 巢狀、只看給的批：外層每一輪的 _Tuned 只拿到那一輪建模用的批；最後才用全部建模用的批挑一次
    rng = np.random.default_rng(0)
    X = np.c_[np.arange(60.0), rng.normal(size=(60, 4))]
    y = rng.normal(size=60)
    cols = [f'P{j}__mean' for j in range(5)]
    got: list = []
    real_tune = fs.tune_model

    def spy(kind, Xs, ys, **kw):
        got.append([int(v) for v in np.asarray(Xs)[:, 0]])
        return real_tune(kind, Xs, ys, **kw)
    monkeypatch.setattr(fs, 'tune_model', spy)
    out = fs.score_tuned(X, y, cols, 'ridge')
    monkeypatch.setattr(fs, 'tune_model', real_tune)
    blocks = np.array_split(np.arange(60), 5)
    want = ([[i for i in range(60) if i not in set(blocks[f].tolist())] for f in range(5)]
            + [[i for i in range(60) if i % 5 != f] for f in range(5)] + [list(range(60))])
    assert got == want, [len(g) for g in got]
    assert out['tuned']['n'] == 60 and out['model_kind'] == 'ridge' and out['method'] == 'ridge'
    # (c2) 外層和考題共用製程列的批也不拿（和「全部」拿掉同樣的批）：不然這兩組的成績比「全部」樂觀，比法不公正（既有斷言沒有覆蓋（F2
    #      驗證者 1 的變異 X28 存活）：每批的製程列範圍沒傳進這兩組時照樣綠）
    gs = fs.score_groups(X, y, cols, spans=[(i * 10, i * 10 + 12) for i in range(60)])
    assert gs['pls']['time']['purged'] == gs['ridge']['time']['purged'] == gs['all']['time']['purged'] > 0, {
        k: gs[k]['time']['purged'] for k in ('all', 'pls', 'ridge')}
    # (d) 化驗值全部一樣：誤差全是 0，平手取最簡單的
    Xc = np.random.default_rng(0).normal(size=(60, 5))
    flat = np.full(60, 3.0)
    tr, tp = fs.tune_model('ridge', Xc, flat), fs.tune_model('pls', Xc, flat)
    assert tr['value'] == max(fs.RIDGE_GRID) and tp['value'] == 1, (tr, tp)
    assert all(v == 0.0 for v in tr['cv_rmse']) and all(v == 0.0 for v in tp['cv_rmse']), (tr, tp)
    # (e) 8 批：不比，用最簡單的值
    tp8, tr8 = fs.tune_model('pls', Xc[:8], Xc[:8, 0]), fs.tune_model('ridge', Xc[:8], Xc[:8, 0])
    assert tp8['value'] == 1 and tp8['grid'] == [1] and tp8['cv_rmse'] is None, tp8
    assert tr8['value'] == max(fs.RIDGE_GRID) and tr8['grid'] == [max(fs.RIDGE_GRID)] and tr8['cv_rmse'] is None, tr8
    # (f) 輸入不合：白話 ValueError
    bad_x = Xc.copy()
    bad_x[3, 2] = np.nan
    for args in (('svm', Xc, flat), ('pls', bad_x, flat), ('ridge', Xc, flat[:-1])):
        with pytest.raises(ValueError):
            fs.tune_model(*args)
    # (g) 第⑦關評分與建模共用 model_factory：挑到的值就是建的模型
    Xg = np.random.default_rng(3).normal(size=(40, 6))
    yg = Xg[:, 0] + 0.1 * np.random.default_rng(4).normal(size=40)
    assert fs.model_factory({'kind': 'pls', 'value': 3})().fit(Xg, yg).n_components_ == 3
    rs = fs.model_factory({'kind': 'ridge', 'value': 0.5})()
    assert isinstance(rs, mp.RidgeSensor) and rs.penalty == 0.5
    for spec in ([{'kind': 'pls', 'value': v} for v in (0, -1, True, '3')]
                 + [{'kind': 'ridge', 'value': v} for v in (float('nan'), float('inf'), 0.0, True)]
                 + [{'kind': 'svm', 'value': 1}]):
        with pytest.raises(ValueError):
            fs.model_factory(spec)
    # (h1) 某一塊以外指標全都不變（1 個一直會變＋2 個只在最後一塊會變）：五組都在、兩組都算得出；成分數上限是「會變的指標數」
    for s in range(3):
        Xf, yf = _flat_data(s, 1, 2)
        g = fs.score_groups(Xf, yf, [f'c{j}__mean' for j in range(3)])
        assert set(g) == {'all', 'pca', 'stepwise', 'pls', 'ridge'}, s
        assert g['pls']['available'] and g['ridge']['available'], (s, g['pls'].get('reason'), g['ridge'].get('reason'))
        assert g['pls']['tuned']['r_min'] == 1 and g['pls']['tuned']['grid'] == [1], (s, g['pls']['tuned'])
        for k in ('pls', 'ridge'):
            t = g[k]['time']
            assert np.isfinite(t['model']['rmse']) and t['model']['rmse'] <= 2 * t['mean']['rmse'], (s, k)
    # (h2) 指標只在最後一塊會變：成分迴歸那一組寫原因、不能採用；其他組照算、不丟例外
    for s in range(3):
        Xf, yf = _flat_data(s, 0, 2)
        g = fs.score_groups(Xf, yf, [f'c{j}__mean' for j in range(2)])
        assert g['pls']['available'] is False and g['pls']['reason'] == fs.TUNED_FLAT_TEXT and 'error' not in g['pls'], s
        # 指標全都不變的那一塊是「猜建模批的平均」算出來的，不是靠保險接住（2.1 版，兩位審查第 2 輪必修，抓 M-F2-40）
        assert g['pls']['tuned']['cv_rmse'][0] is not None, (s, g['pls']['tuned'])
        assert g['ridge']['available'] and g['all']['available'], s
    # (h3) 保險：某個候選在某一塊算不出來時當成誤差無限大（記 None），不拖垮整個挑值
    real_fit = fs.PLSSoftSensor.fit

    def fail_two(self, Xs, ys):
        if self.config.pls_components >= 2:
            raise ValueError('測試')
        return real_fit(self, Xs, ys)
    monkeypatch.setattr(fs.PLSSoftSensor, 'fit', fail_two)
    t = fs.tune_model('pls', *_two_dir(0))
    monkeypatch.setattr(fs.PLSSoftSensor, 'fit', real_fit)
    assert t['value'] == 1 and t['cv_rmse'][0] is not None and all(v is None for v in t['cv_rmse'][1:]), t
    # (i) 內層依時間 5 塊（審查 A 必修 2）：考題是 np.array_split 的第 f 塊、建模是其餘
    seen: list = []
    real_ridge = fs.ridge_predictions

    def spy_ridge(Xt, yt, Xn, pens):
        seen.append((tuple(int(v) for v in np.asarray(Xt)[:, 0]), tuple(int(v) for v in np.asarray(Xn)[:, 0])))
        return real_ridge(Xt, yt, Xn, pens)
    monkeypatch.setattr(fs, 'ridge_predictions', spy_ridge)
    fs.tune_model('ridge', X, y)
    monkeypatch.setattr(fs, 'ridge_predictions', real_ridge)
    rest = [tuple(i for i in range(60) if i not in set(blocks[f].tolist())) for f in range(5)]
    assert seen == [(rest[f], tuple(blocks[f].tolist())) for f in range(5)], [(len(a), len(b)) for a, b in seen]
    fits: list = []

    def spy_fit(self, Xs, ys):
        fits.append(tuple(int(v) for v in np.asarray(Xs)[:, 0]))
        return real_fit(self, Xs, ys)
    monkeypatch.setattr(fs.PLSSoftSensor, 'fit', spy_fit)
    t = fs.tune_model('pls', X, y)
    monkeypatch.setattr(fs.PLSSoftSensor, 'fit', real_fit)
    k = len(t['grid'])
    assert k >= 2 and len(fits) == 5 * k, (k, len(fits))                            # 量到 grid＝[1..5]、25 次
    assert collections.Counter(fits) == collections.Counter({r: k for r in rest}), t['grid']
    # (j) 上限設定的接線（審查 A 建議修 9）：同一份資料不設上限時 7、10、6
    for seed in range(3):
        tj = fs.tune_model('pls', *_two_dir(seed), config=dataclasses.replace(DEFAULT, select_pls_max=2))
        assert tj['value'] <= 2 and tj['grid'] == [1, 2], (seed, tj)
    # (k) 每個候選的誤差＝五塊考題批合起來算一個 RMSE（不是各塊 RMSE 的平均）；某一塊的建模批指標全都不變時，那一塊猜的是那一塊建模批
    #     的平均（不是給的全部批的平均——那樣看到了考題）。照同一個切法另算一次對照（既有斷言沒有覆蓋（F2 驗證者 1 的變異 X1、X43 存活））
    Xk, yk = _two_dir(0, n=60)
    tk = fs.tune_model('ridge', Xk, yk)
    pk = np.empty((len(tk['grid']), 60))
    for b in blocks:
        a = np.setdiff1d(np.arange(60), b)
        pk[:, b] = fs.ridge_predictions(Xk[a], yk[a], Xk[b], tk['grid'])
    assert tk['cv_rmse'] == pytest.approx([float(np.sqrt(np.mean((yk - row) ** 2))) for row in pk], rel=1e-9), tk
    Xf, yf = _flat_data(0, 0, 2)                                                    # 最後一塊以外指標全都不變（(h2) 那一份）
    tf = fs.tune_model('pls', Xf, yf)
    pf = np.empty(60)
    for b in blocks[:4]:
        a = np.setdiff1d(np.arange(60), b)
        pf[b] = np.asarray(fs.PLSSoftSensor(dataclasses.replace(DEFAULT, pls_components=1)).fit(Xf[a], yf[a]).predict(Xf[b]),
                           dtype=float).ravel()
    pf[blocks[4]] = yf[:blocks[4][0]].mean()                                         # 拿掉最後一塊後指標全都不變：猜建模批的平均
    assert tf['grid'] == [1] and tf['cv_rmse'] == pytest.approx([float(np.sqrt(np.mean((yf - pf) ** 2)))], rel=1e-9), tf


def _tuned(g, kind, value):
    grid = sorted(fs.RIDGE_GRID, reverse=True) if kind == 'ridge' else [1, 2, 3]
    return {**g, 'tuned': {'kind': kind, 'value': value, 'grid': grid, 'cv_rmse': [1.0] * len(grid)}}


def test_recommendation_skips_fully_shrunk_ridge_and_defaults_to_pls_only_when_nothing_passes_all_three():
    """T-F2-10 WHY：主代理擇定「挑到最大縮小強度的係數縮小不當推薦的預設」：沒有訊號時它常縮到最大、誤差又常是最小的（施工圖 §2.6 s5：
    1.0 版 20 次裡 2～9 次被推薦），會讓人以為推薦的組有用，所以兩支（有預測力、都不符合時）都不列。使用者 2026-11-18 裁決 §12 第 1 題
    選 (d)：列入推薦的組裡沒有一組三條都符合時，預設用主表的成分迴歸——模擬資料上這樣建的模型到第⑧關比照舊規則常有預測力（§12 第 1
    題的表，s20）；有一組三條都符合時照舊（第 (c) 條不放寬）；被 skip 的專家組成績偏樂觀，不能拿它擋 (d)；候選清單的成分迴歸不當預設、
    成分迴歸算不出成績時照舊、誤差超過照舊那一組 10 倍時照舊（§11 第 12 件）；(d) 的預設不列進「只差第 (c) 條」那一句（不然畫面自相
    矛盾）。既有的四種理由原文一字不改。既有測試沒有覆蓋（新規則）。"""
    top = max(fs.RIDGE_GRID)
    # (a) 縮到最大不列入推薦，兩支都是（這四個例子沒有成分迴歸，(d) 不生效）
    base = {'all': _group(1.1, wins=0), 'pca': _group(1.2, overlap=0.2)}
    r1 = fs.recommend({**base, 'ridge': _tuned(_group(1.0, wins=0), 'ridge', top)})
    assert r1['kind'] == 'fallback' and r1['group'] == 'all' and r1['shrunk'] == ['ridge'] and 'ridge' in r1['checks'], r1
    r2 = fs.recommend({**base, 'ridge': _tuned(_group(0.5, wins=5), 'ridge', top)})       # 三條都過也一樣
    assert r2['group'] == 'all' and r2['kind'] == 'fallback' and r2['shrunk'] == ['ridge'], r2
    # 「只差第 (c) 條」那一句只寫列入推薦的組（施工圖 §3.5 第 3 點：沒被 skip 或 shrunk；既有斷言沒有覆蓋（F2 驗證者 1 的變異 X6 存活））：
    # 被 skip 的專家組成績偏樂觀、縮到最大的係數縮小幾乎是每一批猜平均，寫它們「成績與穩定都符合」會讓人去選它們
    r2c = fs.recommend({**base, 'ridge': _tuned(_group(0.5, wins=5, reduce=True), 'ridge', top),
                        'expert': _group(0.5, wins=5, reduce=True)}, skip=('expert',))
    assert r2c['only_c'] == [] and r2c['shrunk'] == ['ridge'] and r2c['skipped'] == ['expert'], r2c
    second = sorted(fs.RIDGE_GRID)[-2]
    r3 = fs.recommend({**base, 'ridge': _tuned(_group(1.0, wins=0), 'ridge', second)})    # 第二大：不算縮到最大
    assert r3['shrunk'] == [] and r3['group'] == 'ridge', r3
    own = _tuned(_group(1.0, wins=0), 'ridge', 10.0)
    own['tuned']['grid'] = [10.0, 1.0]                                                  # 讀存的 grid，不讀現在的 RIDGE_GRID
    assert fs.recommend({**base, 'ridge': own})['shrunk'] == ['ridge']
    # (b) 選 (d)
    pca = _group(1.2, overlap=0.2)
    pls = _tuned(_group(0.5, wins=5, reduce=True), 'pls', 3)
    d1 = fs.recommend({'pca': pca, 'pls': pls})                                         # D1：成分迴歸只差 (c)
    assert d1['group'] == 'pls' and d1['kind'] == 'pls_default' and d1['reason'] == fs.PLS_DEFAULT_REASON, d1
    assert d1['checks']['pls'] == {'a': True, 'b': True, 'c': False} and d1['only_c'] == [], d1   # 抓 M-F2-48
    d2 = fs.recommend({'pca': pca, 'pls': _tuned(_group(1.0, wins=5, reduce=True), 'pls', 3)})   # D2：(a) 也不過
    assert d2['group'] == 'pls' and d2['kind'] == 'pls_default' and d2['checks']['pls']['a'] is False, d2
    d3 = fs.recommend({'pca': pca, 'all': _group(0.5, wins=5, reduce=True)})            # D3：沒有成分迴歸（照舊）
    old_pca = '依時間的成績沒有比兩個最簡單的猜法中較好的那個（這次是「前一批化驗值」）'
    assert d3['group'] == 'pca' and d3['kind'] == 'fallback' and d3['only_c'] == ['all'], d3
    assert d3['reason'].startswith(old_pca), d3['reason']
    d4 = fs.recommend({'cand_ridge': _tuned(_group(0.801, wins=5), 'ridge', 0.1),       # D4：有一組三條都符合（抓 M-F2-63）
                       'ridge': _tuned(_group(0.800, wins=5, reduce=True), 'ridge', 0.1),
                       'pls': _tuned(_group(0.79, wins=5, reduce=True), 'pls', 3)})
    assert d4['group'] == 'cand_ridge' and d4['kind'] == 'predictive' and d4['only_c'] == ['pls', 'ridge'], d4
    assert '建模用的批至少是指標數的 2 倍' in d4['reason'], d4['reason']
    g5 = {'pca': pca, 'pls': pls, 'expert': _group(0.6, wins=5)}                         # D5：被 skip 的專家組不算（抓 M-F2-68）
    d5 = fs.recommend(g5, skip=('expert',))
    assert d5['group'] == 'pls' and d5['kind'] == 'pls_default' and d5['skipped'] == ['expert'], d5
    assert d5['checks']['expert'] == {'a': True, 'b': True, 'c': True} and '列入推薦的組裡沒有一組三條都符合' in d5['reason']
    d5b = fs.recommend(g5)
    assert d5b['group'] == 'expert' and d5b['kind'] == 'predictive', d5b
    for bad in ({**pls, 'available': False, 'reason': fs.TUNED_FLAT_TEXT},             # D6：成分迴歸算不出成績時照舊（抓 M-F2-65）
                {**pls, 'available': False, 'reason': fs._few_text(8, 5)},
                {**pls, 'available': False, 'reason': fs.TUNED_FAILED_TEXT, 'error': 'ValueError: 測試'}, None):
        d6 = fs.recommend({'pca': pca, 'pls': bad})
        assert d6['group'] == 'pca' and d6['kind'] == 'fallback' and 'pls' not in d6['checks'], d6
        assert '成分迴歸' not in d6['reason'], d6['reason']
    d7 = fs.recommend({'pca': pca, 'cand_pls': pls})                                    # D7：只看主表的成分迴歸（抓 M-F2-64）
    assert d7['group'] == 'pca' and d7['kind'] == 'fallback' and d7['only_c'] == ['cand_pls'], d7
    d7b = fs.recommend({'pca': pca, 'pls': _tuned(_group(0.95, wins=0, reduce=True), 'pls', 3), 'cand_pls': pls})
    assert d7b['group'] == 'pls' and d7b['kind'] == 'pls_default' and d7b['only_c'] == ['cand_pls'], d7b
    big = _tuned(_group(12.5, wins=0, reduce=True), 'pls', 3)                           # D8：超過照舊那一組 10 倍（12.5 > 12）
    d8 = fs.recommend({'pca': pca, 'pls': big})
    assert d8['group'] == 'pca' and d8['kind'] == 'fallback', d8                        # 抓 M-F2-66
    assert d8['reason'] == fs.PLS_DEFAULT_SKIP_TEXT.format(ref='這一組', k=10.0) + fs.recommend({'pca': pca})['reason']
    assert d8['reason'] == fs.PLS_DEFAULT_SKIP_TEXT.format(ref='這一組', k=10.0) + d3['reason']
    near = fs.recommend({'pca': pca, 'pls': _tuned(_group(11.5, wins=0, reduce=True), 'pls', 3)})
    assert near['group'] == 'pls' and near['kind'] == 'pls_default', near
    wide = fs.recommend({'pca': pca, 'pls': big}, config=dataclasses.replace(DEFAULT, recommend_pls_default_max_ratio=20.0))
    assert wide['group'] == 'pls', wide                                                 # 讀設定（抓 M-F2-67）
    g9 = {'pca': _group(0.5, overlap=1.0, reduce=True), 'all': _group(0.5, wins=5, reduce=True),
          'pls': _tuned(_group(0.6, wins=5, reduce=True), 'pls', 3)}                     # D9：照舊不推薦任何一組（抓 M-F2-69）
    d9 = fs.recommend(g9)
    assert d9['group'] == 'pls' and d9['kind'] == 'pls_default' and d9['only_c'] == ['pca', 'all'], d9
    d9b = fs.recommend({**g9, 'pls': _tuned(_group(5.5, wins=0, reduce=True), 'pls', 3)})   # 超過 10 × 0.5，和「全部」比
    plain9 = fs.recommend({'pca': g9['pca'], 'all': g9['all']})['reason']
    assert d9b['group'] is None and d9b['kind'] == 'none', d9b
    assert d9b['reason'] == fs.PLS_DEFAULT_SKIP_TEXT.format(ref='「全部」', k=10.0) + plain9, d9b['reason']
    assert plain9.startswith('每一組的指標數都超過建模用批數的一半'), plain9
    # 定稿附註第 4 點：照舊不推薦、又沒有可用的「全部」時不得 KeyError（照舊回原結果）；成分迴歸的誤差不是有限值時當成算不出成績
    no_all = fs.recommend({'pca': g9['pca'], 'pls': g9['pls']})
    assert no_all['group'] is None and no_all['kind'] == 'none' and no_all['reason'] == fs.recommend(
        {'pca': g9['pca']})['reason'], no_all
    nan_pls = fs.recommend({'pca': pca, 'pls': {**pls, 'time': {**pls['time'], 'model': {'rmse': float('nan')}}}})
    assert nan_pls['group'] == 'pca' and nan_pls['kind'] == 'fallback', nan_pls
    # 照舊的結果也不看它（F2 驗證者 1 建議修 7）：第 (c) 條成立的成分迴歸誤差是 NaN 時，照舊那一支原本會推薦它；只剩它一組時和一組都沒有
    # 一樣
    for bad in (float('nan'), float('inf')):
        odd = _tuned(_group(bad, wins=0), 'pls', 3)
        r_odd = fs.recommend({'pls': odd, 'all': _group(0.5, wins=3)})
        assert r_odd['group'] == 'all' and r_odd['reason'] == fs.recommend({'all': _group(0.5, wins=3)})['reason'], r_odd
        alone = fs.recommend({'pls': odd})
        assert alone['group'] is None and alone['kind'] == 'none' and alone['reason'] == fs.recommend({})['reason'], alone
    # (c) 既有的四種理由原文不變（那幾個例子沒有成分迴歸）
    assert fs.recommend({'all': _group(0.80, wins=5), 'pca': _group(0.85, overlap=0.6)})['reason'] == (
        '依時間的成績比兩個最簡單的猜法中較好的那個還好 1 成以上、各塊自己比的 R² 大於 0、前後穩定、建模用的批至少是指標數的 2 倍'
        '（不必降維，下鑽指得出參數）；都符合的組裡誤差最小。')
    assert fs.recommend({'all': _group(0.5, wins=5, reduce=True), 'pca': _group(1.3, overlap=0.2),
                         'stepwise': _group(1.1, overlap=0.0)})['reason'] == (
        '依時間的成績沒有比兩個最簡單的猜法中較好的那個（這次是「前一批化驗值」）好 1 成以上，還不能當成有預測力；選這組是為了讓製程'
        '指標偏移檢查和下鑽能用（建模用的批至少是指標數的 2 倍，不必降維）。')
    assert fs.recommend({'all': _group(0.5, wins=3)})['reason'] == (
        '這組依時間的成績比兩個最簡單的猜法好 1 成以上，但前後不穩定，還不能當成有預測力；選這組是為了讓製程指標偏移檢查和下鑽能用'
        '（建模用的批至少是指標數的 2 倍，不必降維）。')
    assert fs.recommend({'all': _group(0.5, wins=5, reduce=True), 'pca': _group(0.5, overlap=1.0, reduce=True)})['reason'] == (
        '每一組的指標數都超過建模用批數的一半，製程指標偏移檢查都會先降維、下鑽指不出參數：請少勾一些指標（例如只留每個參數的平均），'
        '或增加建模用的批。')
    # (d) 裁決的那一個：暫定值 10；理由句以「。」切開每一句最多一個冒號、沒有全形括號、沒有技術名稱
    assert DEFAULT.recommend_pls_default_max_ratio == 10.0
    for text in (fs.PLS_DEFAULT_REASON, fs.PLS_DEFAULT_SKIP_TEXT.format(ref='這一組', k=10.0),
                 fs.PLS_DEFAULT_SKIP_TEXT.format(ref='「全部」', k=10.0)):
        assert all(part.count('：') <= 1 for part in text.split('。')), text
        assert '（' not in text and '）' not in text and '{' not in text, text
        assert not [w for w in ('PLS', 'GPR', 'Ridge', '脊迴歸', '偏最小平方', 'λ') if w in text], text


def test_one_failing_tuned_group_does_not_take_the_other_groups_down(monkeypatch):
    """T-F2-11 WHY：1.0 版任何一組丟例外，整個第⑦關都沒有成績（背景執行緒只記一個錯）；新的兩組用到第三方套件的數值計算，算不出來的
    情況不一定都想得到，要只讓那一組寫原因（審查 A 建議修 14）。主畫面的原因不帶技術字，錯誤原文只放工程細節（``error``）。既有測試
    沒有覆蓋（新組）。"""
    X, y, _ = fx.predictable_batches(0, n=60, p=6)
    cols = [f'P{j:02d}__mean' for j in range(6)]
    real = fs.score_tuned

    def broken_for(bad):
        def broken(Xs, ys, columns, kind, **kw):
            if kind == bad:
                raise ValueError('測試：算不出來')
            return real(Xs, ys, columns, kind, **kw)
        return broken
    # 兩組各自接（只接成分迴歸時，係數縮小出錯照樣拖垮整關；既有斷言沒有覆蓋（F2 驗證者 1 的變異 X20 存活））
    for bad, other in (('pls', 'ridge'), ('ridge', 'pls')):
        monkeypatch.setattr(fs, 'score_tuned', broken_for(bad))
        g = fs.score_groups(X, y, cols)
        p = g[bad]
        assert p['available'] is False and p['reason'] == fs.TUNED_FAILED_TEXT and p['error'] == 'ValueError: 測試：算不出來', p
        assert p['features'] == g['all']['features'] and p['n_features'] == 6 and 'reduce_warn' in p, p
        assert all(g[k]['available'] for k in ('all', 'pca', 'stepwise', other)), {k: g[k].get('reason') for k in g}
        rec = fs.recommend(g)
        assert rec['group'] is not None and bad not in rec['checks'], rec
    monkeypatch.setattr(fs, 'score_tuned', real)


# ================================================================ AF6：第⑧關依時間驗證的判斷（施工圖 W3b §3.2、§5.1）
# 新函式（skill_verdict、holdout_sequence、holdout_skill、band_coverage、deviation_rank）在未改的程式上不存在，各條紅在
# AttributeError。W3b §3.1：AF5b 已 commit config.recommend_rmse_frac（＝0.9，「依時間的 RMSE ≤ 兩個基準中較好者的這個倍數」），
# 所以「贏 10%」讀它、不另加 batch_skill_margin（一個判斷值只留一個欄位）。


def _rr(rmse, r2=None, n=25):
    return {'rmse': float(rmse), 'r2': r2, 'n': n}


def test_skill_verdict_needs_both_baselines_beaten_by_ten_percent_before_showing_predictions():
    """T-W3b-1 WHY（設計 §2.7 K5「兩件事分開判」、§4.2 同名列）：門檻寫反或漏判，畫面就會把雜訊說成預測力；化驗值前後不相關時
    「前一批化驗值」比全期平均還差，只贏它不算數，所以預測值要兩個基準都贏 10% 才顯示，「製程與品質的關係有沒有變」只看有沒有贏
    全期平均。驗證批 10～19 批時「沒有真實關係卻被判成顯示預測值」的比例 6%～8%，要寫「只能當參考」（W3b §1.3 第 24 點）。「贏」
    剛好 10% 算贏、不加浮點容許（W3b §3.2）。既有測試沒有覆蓋（新函式）。"""
    from health_index.config import Config
    sv = fs.skill_verdict
    a = sv(_rr(0.9, 0.6), _rr(1.0), _rr(1.0), n_valid=25)                              # (a) 剛好贏 10%
    assert (a['status'], a['show_prediction'], a['do_g2'], a['few']) == ('skill', True, True, False)
    assert a['beats_last'] is True and a['beats_mean'] is True and a['n_valid'] == 25
    assert a['margin'] == pytest.approx(0.1) and a['min_r2'] == 0.5 and a['valid_min'] == 10 and a['valid_few'] == 20
    b = sv(_rr(0.9, 0.4), _rr(1.0), _rr(1.0), n_valid=25)                              # (b) R² 不到 0.5
    assert (b['status'], b['show_prediction'], b['do_g2']) == ('some_skill', True, True)
    assert sv(_rr(0.9, 0.5), _rr(1.0), _rr(1.0), n_valid=25)['status'] == 'skill'      # (c) R² 剛好 0.5
    d = sv(_rr(0.901, 0.6), _rr(1.0), _rr(1.0), n_valid=25)                            # (d) 只贏 9.9%
    assert (d['status'], d['show_prediction'], d['do_g2']) == ('none', False, False)
    e = sv(_rr(0.9, 0.6), _rr(0.95), _rr(1.0), n_valid=25)                             # (e) 只贏全期平均
    assert (e['status'], e['show_prediction'], e['do_g2']) == ('below_last', False, True)
    f = sv(_rr(0.9, 0.6), _rr(1.0), _rr(0.95), n_valid=25)                             # (f) 只贏前一批化驗值
    assert (f['status'], f['show_prediction'], f['do_g2']) == ('below_mean', False, False)
    g = sv(_rr(0.9, 0.6), _rr(1.0), _rr(1.0), n_valid=9)                               # (g) 驗證批太少
    assert (g['status'], g['show_prediction'], g['do_g2'], g['few']) == ('too_few', False, False, False)
    assert g['beats_last'] is True and g['beats_mean'] is True                         # 照算、只當紀錄
    h = sv(_rr(0.0, 0.6), _rr(0.0), _rr(1.0), n_valid=25)                              # (h) 基準的誤差是 0：不算贏
    assert h['beats_last'] is False and h['beats_mean'] is True and h['status'] == 'below_last'
    # (i) R² 算不出來。期望值改變（F1，試點回報 R-26；施工圖 specs/F1.md §6 第 1 條）：原本 'some_skill'。兩個都贏還要 R² 大於門檻；
    # 驗證批的化驗值全一樣、算不出 R² 時，沒有證明抓得到批與批之間的變化，不能顯示預測值；關係檢查照 F-67（贏全期平均就做）
    i = sv(_rr(0.9, None), _rr(1.0), _rr(1.0), n_valid=25)
    assert (i['status'], i['show_prediction'], i['do_g2']) == ('level_only', False, True)
    tight = Config(recommend_rmse_frac=0.8)                                            # (j) 判斷值讀 config
    j = sv(_rr(0.85, 0.6), _rr(1.0), _rr(1.0), n_valid=25, config=tight)
    assert j['beats_last'] is False and j['beats_mean'] is False and j['status'] == 'none'
    assert j['margin'] == pytest.approx(0.2)
    assert sv(_rr(0.85, 0.6), _rr(1.0), _rr(1.0), n_valid=25)['status'] == 'skill'     # 預設 0.9：同一組數字算贏
    k15 = sv(_rr(0.9, 0.6), _rr(1.0), _rr(1.0), n_valid=15)                            # (k) 10～19 批：只能當參考
    assert k15['status'] == 'skill' and k15['few'] is True
    assert sv(_rr(0.9, 0.6), _rr(1.0), _rr(1.0), n_valid=20)['few'] is False


def test_holdout_baseline_sequence_keeps_gold_purged_at_the_boundary_but_not_excluded_batches():
    """T-W3b-2 WHY（W3b Q4 (a′)，主代理 2026-11-03 擇定；設計 §2.7「計算」）：交界那批因為和第一個驗證批共用製程列而沒拿去建模時，
    第一個驗證批的「上一批」不能因此變成兩批前（基準誤差會變大 1.3%～3.9%，再加驗證期排除時到 12.8%，大於 10% 的判斷值本身）；
    Gold 排除的批化驗值可能是錯值，不能當下一批的基準；指標算不出來的驗證批不評，但它的化驗值仍是下一批的「上一批」；全期平均
    只用建模用的批（含驗證批＝看到答案）；R² 的分母是被評的驗證批自己的平均（K5）。既有
    test_last_value_is_previous_batch_across_split… 測的是 baselines 本身，沒測第⑧關怎麼組序列；非有限值與空輸入由既有
    test_baselines_fail_loud_on_leaky_or_invalid_input 測（不重複）。"""
    order = ['b1', 'b2', 'b3', 'b4', 'v1', 'x', 'v2', 'v3']
    y_of = {'b1': 1.0, 'b2': 2.0, 'b3': 3.0, 'b4': 4.0, 'v1': 10.0, 'x': 99.0, 'v2': 12.0, 'v3': 14.0}
    kw = dict(train_ids=['b1', 'b2', 'b3'], dropped_ids=['b4'], valid_ids=['v1', 'v2', 'v3'])
    seq = fs.holdout_sequence(order, evaluated_ids=['v1', 'v2', 'v3'], **kw)            # (a)
    assert seq['ids'] == ['b1', 'b2', 'b3', 'b4', 'v1', 'v2', 'v3']
    assert seq['eval_idx'] == [4, 5, 6] and seq['mean_idx'] == [0, 1, 2]
    y_seq = [y_of[s] for s in seq['ids']]
    hold = fs.holdout_skill(y_seq, seq['eval_idx'], seq['mean_idx'], [11.0, 12.0, 13.0])  # (b)
    assert hold['model']['rmse'] == pytest.approx(np.sqrt(2 / 3)) and hold['model']['r2'] == pytest.approx(0.75)
    # 前一批化驗值猜 [4, 10, 12]（v1 的上一批是交界被拿掉的 b4、v2 的上一批是 v1 不是 x）
    assert hold['last_value']['rmse'] == pytest.approx(np.sqrt(44 / 3))
    assert hold['last_value']['r2'] == pytest.approx(1 - 44 / 8)
    # 全期平均猜 2.0（只用 b1～b3）
    assert hold['mean']['rmse'] == pytest.approx(np.sqrt(308 / 3)) and hold['mean']['r2'] == pytest.approx(1 - 308 / 8)
    assert hold['n_train'] == 3 and hold['n_valid'] == 3 and hold['verdict']['n_valid'] == 3
    assert hold['verdict']['status'] == 'too_few'
    part = fs.holdout_sequence(order, evaluated_ids=['v1', 'v3'], **kw)                 # (c) v2 的指標算不出來
    assert part['ids'] == seq['ids'] and part['eval_idx'] == [4, 6]
    hold_c = fs.holdout_skill(y_seq, part['eval_idx'], part['mean_idx'], [11.0, 13.0])
    assert hold_c['last_value']['rmse'] == pytest.approx(np.sqrt((36 + 4) / 2))           # 猜 [4, 12]：v3 的上一批仍是 v2
    for bad in (dict(kw, evaluated_ids=['v1', 'b1']),                                    # (d) 要評的批不是驗證批
                dict(kw, valid_ids=['v1', 'v2', 'zz'], evaluated_ids=['v1']),            # 批號不在 order 裡
                dict(train_ids=['b1', 'b2', 'v1'], dropped_ids=['b4'], valid_ids=['v1', 'v2'],
                     evaluated_ids=['v2'])):                                             # 建模用與驗證用重疊
        with pytest.raises(ValueError):
            fs.holdout_sequence(order, **bad)


def test_band_coverage_counts_batches_inside_the_band_including_the_edges():
    """T-W3b-3 WHY（設計 §2.7 K6）：可信範圍要顯示驗證批上「實際蓋住幾成」；邊上不算在內或 None 當成 0，數字就不對。沒有預測力的
    模型範圍寬到接近整個化驗值的分布，覆蓋照樣高，所以要寫範圍有多寬（審查 B）；寬度的分母用建模用的批的化驗值：驗證期只有幾十批，
    驗證期比較平穩時好模型也會看起來很寬（審查 B 複核）。既有測試沒有覆蓋（新函式）。"""
    out = fs.band_coverage([1, 2, 3, 4], [0, 2, 3.5, 3], [2, 2, 4, 3.9], y_ref=[0, 2])
    assert out['available'] is True and out['k'] == 2 and out['n'] == 4 and out['frac'] == pytest.approx(0.5)
    assert out['mean_width'] == pytest.approx(0.85)
    assert out['width_over_sd'] == pytest.approx(0.85)          # 分母是 y_ref 的標準差 1，不是 y 的 √1.25
    none = fs.band_coverage([1, 2], [None, 1], [2, 3], y_ref=[0, 2])
    assert none['available'] is False and none['k'] is None and none['frac'] is None
    assert none['mean_width'] is None and none['width_over_sd'] is None
    assert fs.band_coverage([1, 2], [0, 1], [2, 3], y_ref=[5, 5, 5])['width_over_sd'] is None
    with pytest.raises(ValueError):
        fs.band_coverage([1, 2, 3], [0, 1], [2, 3], y_ref=[0, 2])
    with pytest.raises(ValueError):
        fs.band_coverage([1, 2], [0, 1], [2, 3], y_ref=[])


def test_deviation_rank_orders_indicators_by_standard_deviations_not_raw_units():
    """T-W3b-4 WHY（設計 §2.8「各 X 指標偏離建模資料多少」排行；試用回報 R-23 的呈現原則）：用原單位排，數值大的參數永遠排前面，
    分析師會去看錯的參數；標準差只用建模用的批（ddof=0）；幾乎不變的指標算不出幾個標準差，排最後。既有測試沒有覆蓋（新函式）。"""
    X_train = np.array([[-1.0, 90.0, 5.0], [1.0, 110.0, 5.0]])     # a：平均 0、標準差 1；b：平均 100、標準差 10；c：全是 5
    out = fs.deviation_rank([0.5, 130.0, 5.0], X_train, ['a', 'b', 'c'])
    assert [r['column'] for r in out] == ['b', 'a', 'c']
    b, a, c = out
    assert b['sigma'] == pytest.approx(3.0) and b['diff'] == pytest.approx(30.0) and b['rel'] == pytest.approx(0.3)
    assert b['value'] == pytest.approx(130.0) and b['mean'] == pytest.approx(100.0)
    assert a['sigma'] == pytest.approx(0.5) and a['rel'] is None    # 平均是 0：相對差算不出來
    assert c['sigma'] is None and c['diff'] == pytest.approx(0.0)
    assert [r['column'] for r in fs.deviation_rank([0.5, 130.0, 5.0], X_train, ['a', 'b', 'c'], top=1)] == ['b']
    # 實作者補（變異 M12 在上面那一批存活：原單位差與幾個標準差排出來剛好同序）：a 偏 2 個標準差（差 2）、b 偏 1.5 個（差 15），
    # 依標準差 a 在前；依原單位排會變成 b 在前——正是「數值大的參數永遠排前面」
    assert [r['column'] for r in fs.deviation_rank([2.0, 115.0, 5.0], X_train, ['a', 'b', 'c'])] == ['a', 'b', 'c']


def test_line_like_lines_never_earn_predictions_when_validated_in_time_order():
    """T-W3b-18 WHY（設計 §4.2「依時間驗證＋基準＋交錯並列：這個功能存在的理由」列；審查 B 必修 6）：化驗值和每個製程指標都無關、
    模型只能靠認得是哪一段猜得準時（「像這條線」），依時間的驗證不能說它有預測力。前提：交錯切時 R² 在 0.3 以上（陷阱存在；和既有
    AF5a 測試同一個量法，夾具被改掉時這條會紅、不會空過）。審查 B 模擬 p=60 時 80／80 次在允許的結論內（複核實跑種子 0～9 是 7 個
    none、3 個 below_last）。AF5a 只測了第⑦關；T-W3b-11 的「只跟自己相關」是純 AR，沒有換段結構。"""
    from health_index.batch_avm.mapping import fit_batch_model, score_batches
    ids = [f'b{i:03d}' for i in range(300)]
    for seed in range(10):
        X, y, _seg = fx.line_like_batches(seed)
        assert fs.interleaved_cv(X, y)['model']['r2'] > 0.3, seed                       # 前提：陷阱存在
        m = fit_batch_model(X[:240], y[:240], cv_fold_mode='time_block')
        yhat = [b['yhat'] for b in score_batches(m, X[240:])['batches']]
        seq = fs.holdout_sequence(ids, train_ids=ids[:240], dropped_ids=[], valid_ids=ids[240:],
                                  evaluated_ids=ids[240:])
        hold = fs.holdout_skill(y, seq['eval_idx'], seq['mean_idx'], yhat)
        v = hold['verdict']
        assert v['status'] in ('none', 'below_last') and v['show_prediction'] is False, (seed, v)


# ================================================================ F1：判定加條件、標出常數預測（試點回報 R-26、R-30 第 2 點；
# 施工圖 docs/handoff/specs/F1.md 第 5.2 版 §5.1）。新函式（r2_passes、current_status、upgrade_verdict、prediction_spread、
# r2_side_text）與 config 的新欄位在未改的程式上不存在，各條紅在 AttributeError／TypeError，或紅在舊規則的 'some_skill'。


def _level_case(n, k, r2_model, r2_last, r2_mean, rho, ratio, *, n_train=60, mu=50.0, sigma=1.0):
    """F1 T-F1-2、-3：報告例子的合成數字（精確的代數，不是亂數）。驗證批 y＝mu＋sigma·u，u、z＝√2·cos、√2·sin(2πk·t／n)（0<k<n/2：
    平均 0、均方 1、互相正交）；建模用的批：前 n_train−1 批是 c、最後一批 y_L，平均 m＝mu−√(−r2_mean)·sigma，(y_1−y_L)² 讓「前一批
    化驗值」的 R² 剛好是 r2_last；模型 ŷ＝mu＋b＋a(ρu＋√(1−ρ²)z)，a＝ratio·sigma，b²＝−r2_model·sigma²−a²＋2aρ·sigma（R² 剛好是
    r2_model、相關 ρ、起伏比 ratio）。回 (y_seq, eval_idx, mean_idx, yhat)。"""
    t = np.arange(n)
    th = 2 * np.pi * k * t / n
    u, z = np.sqrt(2) * np.cos(th), np.sqrt(2) * np.sin(th)
    y = mu + sigma * u
    m = mu - np.sqrt(-r2_mean) * sigma
    y_last = y[0] - np.sqrt((1 - r2_last) * n * sigma ** 2 - float(np.sum(np.diff(y) ** 2)))
    c = (n_train * m - y_last) / (n_train - 1)
    a = ratio * sigma
    yhat = mu + np.sqrt(-r2_model * sigma ** 2 - a ** 2 + 2 * a * rho * sigma) + a * (rho * u + np.sqrt(1 - rho ** 2) * z)
    return np.r_[np.full(n_train - 1, c), y_last, y], list(range(n_train, n_train + n)), list(range(n_train)), yhat


B1 = _level_case(27, 5, -0.21, -0.64, -1.01, 0.0, 0.13)        # 報告 §2.2「B1（專家組）Y2」＋R-26「相關 0.00、波動 0.13 倍」
B2A = _level_case(40, 7, -0.42, -0.90, -1.20, -0.14, 0.30)     # 報告 §2.2 第二例
FULL = _level_case(82, 3, -0.67, 0.74, -0.08, 0.62, 0.38)      # 報告 §2.3 全期 Y2（沒有預測力，相關 0.62）
HI = _level_case(27, 5, -0.35, -0.90, -1.50, 0.99, 1.00)       # 相關高、只差一個整體偏差
NOISY = _level_case(27, 5, -0.12, -0.60, -0.50, 0.45, 1.00)    # 起伏和化驗值一樣大、相關 0.45（扣掉偏差後 R² 仍 −0.10）


def _old_verdict(model, last, mean, n):
    """F1 之前（a6dce89 的 skill_verdict）的規則原樣：兩個都贏就判 skill／some_skill，不看 R² 的正負（T-F1-4 (h) 對照用）。"""
    frac = 0.9

    def beats(base):
        b = float(base['rmse'])
        return bool(b > 0 and float(model['rmse']) <= frac * b)
    bl, bm = beats(last), beats(mean)
    if n < 10:
        status, show, g2 = 'too_few', False, False
    elif bl and bm:
        r2 = model.get('r2')
        status, show, g2 = ('skill' if r2 is not None and float(r2) >= 0.5 else 'some_skill'), True, True
    elif bm:
        status, show, g2 = 'below_last', False, True
    elif bl:
        status, show, g2 = 'below_mean', False, False
    else:
        status, show, g2 = 'none', False, False
    return {'status': status, 'show_prediction': show, 'do_g2': g2, 'beats_last': bl, 'beats_mean': bm,
            'few': bool(status != 'too_few' and n < 20), 'margin': 1.0 - frac, 'min_r2': 0.5, 'valid_min': 10,
            'valid_few': 20, 'n_valid': n}


_GRID = [(rmse, last, mean, r2, n) for rmse in (0.5, 0.85, 0.9, 0.95, 1.2) for last in (0.0, 0.6, 1.0, 1.5)
         for mean in (0.0, 0.6, 1.0, 1.5) for r2 in (None, -0.7, -0.01, 0.0, 0.001, 0.3, 0.5, 0.8) for n in (5, 9, 10, 25)]


def test_beating_both_baselines_without_positive_r2_is_not_predictive_power_but_keeps_the_relation_check():
    """T-F1-1 WHY（報告 R-26；施工圖 F1 §2.8 第 1 點、§11 第 2 件）：驗證期整段水準偏移時，「全期平均」就猜不準；化驗值前後批又不太像
    時「前一批化驗值」也不準，模型不必猜到批與批之間的高低也能兩個都「贏」，畫面卻寫「有一點預測力」、顯示預測值。關係檢查要抓的
    就是關係整段平移，不能跟著關掉（F-67 不變）。既有 T-W3b-1 只測 R² 是正的（或 None）的情況，不分正負。"""
    from health_index.config import Config
    sv = fs.skill_verdict
    a = sv(_rr(0.9, -0.21), _rr(1.0), _rr(1.0), n_valid=25)                                  # (a)
    assert (a['status'], a['show_prediction'], a['do_g2']) == ('level_only', False, True)
    assert a['beats_last'] is True and a['beats_mean'] is True and a['r2_floor'] == 0.0
    assert sv(_rr(0.9, 0.0), _rr(1.0), _rr(1.0), n_valid=25)['status'] == 'level_only'       # (b) 剛好 0 不算過
    c = sv(_rr(0.9, 0.0001), _rr(1.0), _rr(1.0), n_valid=25)                                  # (c) 贏兩個、R² > 0：不變
    assert (c['status'], c['show_prediction'], c['do_g2']) == ('some_skill', True, True)
    assert sv(_rr(0.9, -0.21), _rr(1.0), _rr(1.0), n_valid=25,                                # (d) 門檻讀 config
              config=Config(batch_skill_r2_floor=-0.5))['status'] == 'some_skill'
    assert sv(_rr(0.9, 0.55), _rr(1.0), _rr(1.0), n_valid=25,
              config=Config(batch_skill_r2_floor=0.6))['status'] == 'level_only'
    assert sv(_rr(0.9, -0.5), _rr(1.0), _rr(1.0), n_valid=9)['status'] == 'too_few'           # (e) 太少優先
    for r2 in (-0.3, 0.2):                                                                    # (f) 只贏全期平均：R² 不影響
        f = sv(_rr(0.9, r2), _rr(0.95), _rr(1.0), n_valid=25)
        assert (f['status'], f['show_prediction'], f['do_g2']) == ('below_last', False, True), r2
    g1 = sv(_rr(0.9, -0.3), _rr(1.0), _rr(0.95), n_valid=25)                                  # (g) 只贏前一批、都沒贏
    g2 = sv(_rr(0.95, -0.3), _rr(1.0), _rr(1.0), n_valid=25)
    assert (g1['status'], g1['do_g2'], g2['status'], g2['do_g2']) == ('below_mean', False, 'none', False)
    for rmse, last, mean, r2, n in _GRID:                                                     # (h) 網格：2,560 格
        v = sv(_rr(rmse, r2), _rr(last), _rr(mean), n_valid=n)
        key = (rmse, last, mean, r2, n)
        if v['status'] in ('skill', 'some_skill'):
            assert r2 is not None and r2 > 0, (key, v)
        assert v['show_prediction'] == (v['status'] in ('skill', 'some_skill')), (key, v)
        assert v['do_g2'] == (v['beats_mean'] and v['status'] != 'too_few'), (key, v)
        if v['status'] == 'level_only':
            assert v['beats_last'] and v['beats_mean'] and n >= 10 and not (r2 is not None and r2 > 0), (key, v)
    assert fs.r2_passes(None, 0.0) is False and fs.r2_passes(0.0, 0.0) is False
    assert fs.r2_passes(1e-9, 0.0) is True and fs.r2_passes(0.3, 0.3) is False
    assert sv(_rr(0.9, 0.55), _rr(1.0), _rr(1.0), n_valid=25,
              config=Config(batch_skill_r2_floor=0.6))['r2_floor'] == 0.6                    # 記的是做出結論用的門檻


def test_report_examples_reproduce_and_the_old_rule_overclaimed_them():
    """T-F1-2 WHY（報告 §2.2 兩例、§2.3 全期 Y2；使用者要的「正式區驗證」裡真的發生過）：用合成數字重現報告的數字，確定新規則在那幾種
    情況下真的不再說有預測力，也確定沒有改到「沒有預測力」的那一例；另用 HI 例子確定**新結論不代表相關低**（標題因此不能寫「抓不到
    批與批之間的變化」，F1 §11 第 2 件）。新結論、相關也夠高時，可能是整段偏一個固定值（扣掉它就比猜平均好），也可能是預測值起伏太大
    （只扣固定的偏差仍不夠，連幅度一起縮小就比猜平均好）；用 HI、NOISY 鎖住兩種都會出現，也鎖住「起伏太大」不等於「校正救不了」——
    所以畫面那一句不能寫偏差校正救不了。既有測試沒有覆蓋。"""
    from health_index.config import Config
    anything = Config(batch_skill_r2_floor=float('-inf'))   # F1 之前：兩個都贏就算，不看 R²

    def old(h, n):
        return fs.skill_verdict(h['model'], h['last_value'], h['mean'], n_valid=n, config=anything)['status']
    for case, n, r2s, rho, ratio, new in ((B1, 27, (-0.21, -0.64, -1.01), 0.0, 0.13, 'level_only'),
                                          (B2A, 40, (-0.42, -0.90, -1.20), -0.14, 0.30, 'level_only'),
                                          (HI, 27, (-0.35, -0.90, -1.50), 0.99, 1.00, 'level_only'),
                                          (NOISY, 27, (-0.12, -0.60, -0.50), 0.45, 1.00, 'level_only'),
                                          (FULL, 82, (-0.67, 0.74, -0.08), 0.62, 0.38, 'none')):
        h = fs.holdout_skill(*case)
        assert [h['model']['r2'], h['last_value']['r2'], h['mean']['r2']] == pytest.approx(list(r2s), abs=1e-9), r2s
        v = h['verdict']
        assert v['status'] == new, (r2s, v)
        if new == 'level_only':
            assert v['show_prediction'] is False and v['do_g2'] is True
            assert old(h, n) == 'some_skill', r2s                                   # 前提：舊規則說太滿
        p = h['pred']
        assert p['sd_ratio'] == pytest.approx(ratio, abs=1e-9) and p['constant'] is False, (r2s, p)
        if rho == 0.0:
            assert abs(p['corr']) < 1e-9, p
        else:
            assert p['corr'] == pytest.approx(rho, abs=1e-9), (r2s, p)

    def without_bias(case):
        y_seq, ev, _mean_idx, yhat = case
        yv = np.asarray(y_seq)[ev]
        return fs.rmse_r2(yv, yhat - (np.mean(yhat) - np.mean(yv)))['r2']
    # 前提（成績下面要寫「起伏比它猜對的部分大」，不寫「整體偏高或偏低」）：NOISY 扣掉整體偏差仍 ≤ 0；HI 扣掉之後 > 0
    assert without_bias(NOISY) == pytest.approx(-0.10) and without_bias(HI) == pytest.approx(0.98)
    p = fs.holdout_skill(*NOISY)['pred']
    assert 2 * p['corr'] * p['sd_ratio'] - p['sd_ratio'] ** 2 == pytest.approx(-0.10)
    # 4.0 版（審查 A 第 3 輪必修 1）：NOISY 連幅度一起調（樣本內最好的直線換算）就比猜平均好——只扣固定的偏差不夠，不等於救不了
    y_seq, ev, _m, yhat = NOISY
    yv = np.asarray(y_seq)[ev]
    A = np.c_[np.ones_like(yhat), yhat]
    coef = np.linalg.lstsq(A, yv, rcond=None)[0]
    line = fs.rmse_r2(yv, A @ coef)['r2']
    assert line == pytest.approx(0.2025) and line > 0 and coef[1] == pytest.approx(0.45)


def test_prediction_spread_flags_near_constant_predictions_with_pearson_and_population_sd():
    """T-F1-3 WHY（報告 R-30：12 個模型 5 個的預測值是常數，畫面看不出來；GPR 在小資料時常這樣）：起伏比要和報告同一個定義（標準差
    相比）；「常數」是起伏比小於門檻，不是預測值不動——起伏小但方向對的模型，相關是畫面上看得出它方向對的唯一一個數（報告 R-30 第 2 點
    要兩個數都顯示），只有預測值真的完全不變時相關才算不出；判成常數用的門檻要記下來，畫面才印得出「判的時候」那個值。既有測試沒有
    覆蓋（新函式）。"""
    from health_index.config import Config
    ps = fs.prediction_spread
    y_seq, ev, mean_idx, _yhat = B1
    yv = np.asarray(y_seq)[ev]
    flat_pred = np.full(27, 49.6)
    a = ps(yv, flat_pred)                                                                        # (a) 完全常數
    assert a['sd_ratio'] <= 1e-12 and a['constant'] is True and a['corr'] is None and a['reason'] == 'const'
    assert a['const_max'] == 0.05 and a['n'] == 27
    h = fs.holdout_skill(y_seq, ev, mean_idx, flat_pred)
    assert h['model']['r2'] == pytest.approx(-0.16) and h['verdict']['status'] == 'level_only'  # 常數的 R² ≤ 0：不會是 skill
    under = _level_case(27, 5, -0.21, -0.64, -1.01, 0.0, 0.0499)                                # (b) 剛好在門檻下
    b = ps(np.asarray(under[0])[ev], under[3])
    assert b['constant'] is True and b['corr'] is not None and abs(b['corr']) < 1e-9, b
    over = _level_case(27, 5, -0.21, -0.64, -1.01, 0.0, 0.0501)
    assert ps(np.asarray(over[0])[ev], over[3])['constant'] is False
    wide = ps(yv, B1[3], config=Config(batch_const_pred_sd_ratio=0.2))
    assert wide['constant'] is True and wide['const_max'] == 0.2
    c = ps([50.0] * 5, [1.0, 2.0, 3.0, 4.0, 5.0])                                               # (c) 化驗值都一樣
    assert c['sd_ratio'] is None and c['corr'] is None and c['constant'] is False and c['reason'] == 'flat'
    d = ps([1.0, 2.0], [1.0, 2.0])                                                               # (d) 不到 3 批
    assert d['sd_ratio'] is None and d['corr'] is None and d['constant'] is False and d['reason'] == 'few'
    e = ps([1.0, 2.0, 3.0, 4.0, 10.0], [1.0, 2.0, 3.0, 4.0, 5.0])                              # (e) Pearson、ddof=0
    assert e['corr'] == pytest.approx(2 / np.sqrt(5)) and e['sd_ratio'] == pytest.approx(np.sqrt(0.2))
    assert e['reason'] is None and e['constant'] is False
    for bad in (([1.0, 2.0, 3.0], [1.0, 2.0]), ([1.0, np.nan, 3.0], [1.0, 2.0, 3.0]), ([], [])):   # (f)
        with pytest.raises(ValueError):
            ps(*bad)
    g = _level_case(27, 5, -0.21, -0.64, -1.01, 0.6, 0.03)                                       # (g) 起伏小、方向對
    pg = ps(np.asarray(g[0])[ev], g[3])
    assert pg['sd_ratio'] == pytest.approx(0.03) and pg['constant'] is True and pg['corr'] == pytest.approx(0.6)
    assert pg['reason'] == 'const'


def test_saved_verdicts_are_reread_under_the_new_r2_rule_without_changing_the_record():
    """T-F1-4 WHY（F1 §11 第 5 件）：存檔裡舊規則判的「有一點預測力」被驗證頁照著顯示預測值，正是 R-26 要擋的；換算只能套 F1 改的那
    一條（do_g2 不動），而且不能改到存檔的內容；只換算 F1 之前存的（之後存的帶著自己的門檻，和「贏 10%」「R² 0.5」一樣），畫面印的
    門檻才一定是做出結論用的那個——門檻是暫定、做成可設定的，日後一定會改。既有測試沒有覆蓋（新函式）。"""
    import copy
    from health_index.config import Config
    up, cs = fs.upgrade_verdict, fs.current_status
    old = {'status': 'some_skill', 'show_prediction': True, 'do_g2': True, 'beats_last': True, 'beats_mean': True,
           'few': False, 'margin': 0.1, 'min_r2': 0.5, 'valid_min': 10, 'valid_few': 20, 'n_valid': 25}
    kept = copy.deepcopy(old)
    m = _rr(0.9, -0.21)
    a = up(old, m)                                                                                # (a)
    assert (a['status'], a['show_prediction'], a['do_g2'], a['old_status']) == ('level_only', False, True, 'some_skill')
    assert a['rule_changed'] is True and a['r2_floor'] == 0.0 and old == kept                   # 輸入不變
    assert up(old, _rr(0.9, None))['status'] == 'level_only'                                     # (b)
    c = up({**old, 'status': 'skill'}, _rr(0.9, 0.6))                                            # (c)
    assert c['status'] == 'skill' and c['rule_changed'] is False and c['r2_floor'] == 0.0 and 'old_status' not in c
    d = up({**old, 'status': 'below_last', 'show_prediction': False}, _rr(0.9, -0.5))           # (d) below_last 不換算
    assert (d['status'], d['do_g2'], d['rule_changed']) == ('below_last', True, False) and 'old_status' not in d
    e = up(up(old, m), m)                                                                         # (e) 冪等
    assert e['status'] == 'level_only' and e['rule_changed'] is False and e['old_status'] == 'some_skill'
    f = up(old, {})                                                                               # (f) 沒有 r2 鍵：不猜
    assert f['status'] == 'some_skill' and f['rule_changed'] is False
    assert cs({'status': 'some_skill'}, {'r2': -0.1}) == 'level_only'                             # (g)
    assert cs({'status': 'some_skill'}, {'r2': 0.3}) == 'some_skill'
    assert cs({'status': 'below_last'}, {'r2': -0.1}) == 'below_last' and cs({'status': 'skill'}, {}) == 'skill'
    assert cs({'status': 'level_only'}, {'r2': -0.5}, config=Config(batch_skill_r2_floor=-1.0)) == 'level_only'
    thr3 = Config(batch_skill_r2_floor=0.3)
    assert cs({'status': 'some_skill', 'r2_floor': 0.0}, {'r2': 0.2}, config=thr3) == 'some_skill'   # F1 之後存的不換算
    assert cs({'status': 'some_skill'}, {'r2': 0.2}, config=thr3) == 'level_only'                    # F1 之前存的照現在的門檻
    for rmse, last, mean, r2, n in _GRID:                                                         # (h) 和新規則一致
        model = _rr(rmse, r2)
        got = up(_old_verdict(model, _rr(last), _rr(mean), n), model)
        new = fs.skill_verdict(model, _rr(last), _rr(mean), n_valid=n)
        assert (got['status'], got['show_prediction'], got['do_g2']) == (
            new['status'], new['show_prediction'], new['do_g2']), (rmse, last, mean, r2, n)
    # (i) 印出來的門檻＝做出結論用的門檻（3.0 版，審查 B 第 2 輪必修 M2）
    i1 = up({**old, 'status': 'level_only', 'show_prediction': False, 'r2_floor': 0.3}, _rr(0.9, 0.2),
            config=Config(batch_skill_r2_floor=0.1))
    assert (i1['status'], i1['r2_floor'], i1['rule_changed']) == ('level_only', 0.3, False)
    i2 = up(old, _rr(0.9, 0.2), config=thr3)
    assert (i2['status'], i2['r2_floor'], i2['rule_changed']) == ('level_only', 0.3, True)
    i3 = up({**old, 'r2_floor': 0.0}, _rr(0.9, 0.2), config=thr3)
    assert (i3['status'], i3['show_prediction'], i3['r2_floor'], i3['rule_changed']) == ('some_skill', True, 0.0, False)
    # (j) 指定換算用的門檻（4.0 版，審查 B 第 3 輪 S2）：floor 優先於 config；F1 之後存的不看 floor
    assert cs({'status': 'some_skill'}, {'r2': 0.2}, floor=0.3) == 'level_only'
    assert cs({'status': 'some_skill'}, {'r2': 0.2}, floor=0.0) == 'some_skill'
    assert cs({'status': 'some_skill'}, {'r2': 0.2}, config=thr3, floor=0.0) == 'some_skill'
    assert cs({'status': 'some_skill', 'r2_floor': 0.0}, {'r2': 0.2}, floor=0.3) == 'some_skill'


def test_recommendation_also_needs_the_per_block_r2_and_says_so():
    """T-F1-5 WHY（報告 R-26 第 3 點；審查 A 必修 3）：第⑦關推薦用的是同一件事（贏較好的基準 10%），一樣會被水準偏移騙；time_cv 現有的
    R² 是 5 塊合起來比、各塊之間的水準差也算進去，拿它當條件擋不住（F1 §2.7 v2）。所以要「各塊自己比的 R²」，理由要說清楚是 R² 沒過，
    不能說「沒有好 1 成以上」。各塊自己比的 R² 不高可以來自每一塊的整段偏差（(h)：塊內高低全對），也可以來自塊內沒猜準（(f)）；理由
    只寫一種，總有一種構造上說反——和第⑧關標題不寫「抓不到批與批之間的變化」同一個理由。印出來的數要和旁邊用 .2f 的欄一樣好讀，
    又不能讓「大於 0」的數印成 0.00、被讀成沒過。既有 test_recommendation_needs_all_three_conditions… 只測 RMSE、穩定、降維三條；
    既有 test_stability_counts_parameters… 只測每一塊的三個 RMSE。"""
    from health_index.config import Config
    a = fs.recommend({'all': _group(0.80, wins=5, r2_within=-0.1)})                                # (a)
    assert a['kind'] == 'fallback' and a['checks']['all'] == {'a': False, 'b': True, 'c': True}
    assert a['reason'].startswith('依時間的誤差比兩個最簡單的猜法中較好的那個小 1 成以上，但各塊自己比的 R² 是 -0.10，沒有大於 0')
    assert '選這組是為了讓製程指標偏移檢查和下鑽能用' in a['reason'] and '沒有比兩個最簡單的猜法中較好的那個' not in a['reason']
    b = fs.recommend({'all': _group(0.80, wins=5, r2_within=0.1)})                                 # (b)
    assert b['kind'] == 'predictive' and '各塊自己比的 R² 大於 0' in b['reason'] and '都符合的組裡誤差最小' in b['reason']
    assert '三條都符合' not in b['reason']
    c = fs.recommend({'all': _group(0.80, wins=5, r2_within=None)})                                # (c)
    assert c['checks']['all']['a'] is False and '算不出各塊自己比的 R²' in c['reason']
    assert fs.recommend({'all': _group(0.80, wins=5, r2_within=-0.1)},                              # (d) 門檻讀 config
                        config=Config(batch_skill_r2_floor=-0.5))['kind'] == 'predictive'
    e = fs.recommend({'all': _group(0.70, wins=5, r2_within=-0.1), 'pca': _group(0.85, overlap=0.6, r2_within=0.2)})
    assert e['group'] == 'pca' and e['kind'] == 'predictive'                                       # (e) 誤差較小的被 R² 擋下

    def fixed(t):
        return {'available': True, 'n_features': 2, 'n_params': 2, 'reduce_warn': False, 'time': t,
                'stability': {'kind': 'fixed', 'wins': 5, 'blocks': 5}}
    both = ('可能是各塊整段偏高或偏低', '也可能是同一塊裡批與批之間的高低沒有猜準')
    w = np.tile([1.0, -1.0, 1.0, -1.0], 5)
    L = np.repeat([0.0, 4.0, -3.0, 5.0, -2.0], 4)                                                   # (f) 塊內沒猜
    y = 50 + L + w
    t = fs.time_cv(np.c_[50 + L, np.zeros(20)], y, make=_Copy)
    assert t['model']['r2'] == pytest.approx(0.914858, abs=1e-6) and t['r2_within'] == pytest.approx(-1 / 56)
    assert t['model']['rmse'] <= 0.9 * min(t['last_value']['rmse'], t['mean']['rmse'])            # 前提：誤差贏 10%
    f = fs.recommend({'all': fixed(t)})
    assert f['kind'] == 'fallback' and f['checks']['all']['a'] is False and '各塊自己比的 R² 是 -0.02' in f['reason']
    assert all(s in f['reason'] for s in both), f['reason']
    t2 = fs.time_cv(np.c_[50 + L + 0.9 * w, np.zeros(20)], y, make=_Copy)
    assert t2['r2_within'] == pytest.approx(1 - 0.19 / (56 / 3)) and fs.recommend({'all': fixed(t2)})['kind'] == 'predictive'
    side = fs.r2_side_text                                                                         # (g) 印法
    assert [side(v, 0.0) for v in (0.991, 0.9101, 0.003, -0.003, -1 / 56, 0.0, None)] == [
        '0.99', '0.91', '0.01', '0.00', '-0.02', '0.00', '—']
    assert side(0.302, 0.3) == '0.31' and side(0.298, 0.3) == '0.30' and side(0.1259, 0.126) == '0.12'
    assert side(-0.007, -0.01) == '0.00'
    for thr in (0.0, 0.3, 0.126, -0.01):
        values = list(np.linspace(-1, 1, 2001)) + list(np.linspace(thr - 0.02, thr + 0.02, 401))
        for x in values:
            s = side(float(x), thr)
            assert (float(x) > thr) == (float(s) > thr) and s != '-0.00', (thr, x, s)
    Lh = np.repeat([0.0, 1.2, -1.2, 1.2, -1.2], 4)                                                 # (h) 每一塊整段偏、塊內全對
    th = fs.time_cv(np.c_[50 + w, np.zeros(20)], 50 + Lh + w, make=_Copy)
    assert th['r2_within'] == pytest.approx(1 - 23.04 / (56 / 3)) and th['model']['r2'] == pytest.approx(0.451264, abs=1e-6)
    assert th['model']['rmse'] <= 0.9 * min(th['last_value']['rmse'], th['mean']['rmse'])
    h = fs.recommend({'all': fixed(th)})
    assert h['kind'] == 'fallback' and h['checks']['all']['a'] is False
    assert '各塊自己比的 R² 是 -0.23，沒有大於 0' in h['reason'] and all(s in h['reason'] for s in both), h['reason']
    assert '誤差小可能只是' not in h['reason']


def test_level_only_still_runs_the_relation_check_because_a_shifted_relation_is_what_it_catches():
    """T-F1-13 WHY（F1 §11 第 2 件；審查 A 必修 2）：關係整段平移時，模型的批與批高低仍抓得到、R² 卻掉到 0 以下——那正是「製程與品質
    的關係有沒有變」要抓的事；新結論若跟著不做關係檢查，就把真的會響的檢查關掉（F1 §2.7 v1：1.0 版的寫法會關掉 12～22／24 次）。
    關係整段平移是「整體偏高或偏低」那一種（扣掉偏差後 R² 0.8363）。既有測試只測殘差監控本身（test_batch_domain_fix.py），沒有測結論
    規則會不會把它關掉。"""
    from health_index.batch_avm.mapping import fit_batch_model
    from health_index.batch_avm.residual import fit_residual_monitor, score_residuals
    rng = np.random.default_rng(718)
    X = rng.standard_normal((127, 35))
    f = X @ np.r_[1.0, -0.6, 0.4, np.zeros(32)]
    f = f / f[:100].std()
    y = 50 + f + 0.3 * rng.standard_normal(127)
    y[100:] += 1.3
    m = fit_batch_model(X[:100], y[:100], columns=[f'P{j:02d}' for j in range(35)], cv_fold_mode='time_block')
    assert m.mapping_kind == 'pls'                                                                 # 前提：確定性（沒有亂數最佳化）
    yhat = m.ss_.predict(m._kept(X[100:])).ravel()
    h = fs.holdout_skill(y, list(range(100, 127)), list(range(100)), yhat)
    v = h['verdict']
    assert (v['status'], v['show_prediction'], v['do_g2']) == ('level_only', False, True), h
    assert h['model']['r2'] < -0.5 and h['pred']['corr'] > 0.9
    assert 2 * h['pred']['corr'] * h['pred']['sd_ratio'] - h['pred']['sd_ratio'] ** 2 > 0.5
    rr = score_residuals(fit_residual_monitor(m, X[:100], y[:100]), m, X[100:], y[100:])
    assert rr['summary']['alarm'] is True
