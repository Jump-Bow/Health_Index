"""精靈第⑦⑧關的兩個基準（`batch_avm/feature_select.py::baselines`）WHY 測試（Rule 9；設計 design_v1.md §2.6、§2.7）。

marquee WHY：「模型有沒有預測力」是拿模型和兩個最簡單的猜法比——前一批化驗值、全期平均。基準本身算錯，
結論就跟著錯：「前一批」錯拿到這一批自己（差一格）時基準完美、任何模型都輸；全期平均含了要猜的批時，
基準偷看到答案。兩個都要比，因為化驗值前後批相關 ρ₁ < 0.5 時「前一批」反而比全期平均差
（均方誤差 2(1−ρ₁)σ² 對 σ²），只贏它不算數；ρ₁ 大時反過來（設計 §2.7，審查 A 複驗 A2-S-Ŷ）。
（AF5a 的關係表、依時間 5 塊評分等加在同一個檔的後半，見「AF5a」那一段的說明。）
"""

import numpy as np
import pandas as pd
import pytest
from scipy.stats import spearmanr

import lab_fixtures as fx
from health_index.batch_avm import feature_select as fs
from health_index.batch_avm.feature_select import baselines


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


def _rule(X, y, seg, thr=0.2):
    """「穩定」的三條（設計 §2.6）用 scipy 獨立再算一次：前後半同號、兩半 |等級相關| 都 ≥ thr、扣各段平均後仍同號且 ≥ thr
    （剛好等於 thr 也算：容許 1e-12 的浮點誤差，同產品；AF5a 修正回合 F6）。"""
    n = len(y)
    h = n // 2
    out = []
    for j in range(X.shape[1]):
        r1, r2 = _sp(X[:h, j], y[:h]), _sp(X[h:, j], y[h:])
        rd = _sp(_demean(X[:, j], seg), _demean(y, seg))
        out.append(bool(np.isfinite([r1, r2, rd]).all() and r1 != 0 and np.sign(r1) == np.sign(r2) == np.sign(rd)
                        and min(abs(r1), abs(r2), abs(rd)) >= thr - 1e-12))
    return out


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
    任何一條少判、算錯正負號或同值的等級，這裡就紅。正負號要寫出來：試用回報把負相關寫成「高度正相關」（report.md:445）。"""
    X, y, seg = _rule_data()
    cols = [f'P{j:02d}__mean' for j in range(X.shape[1])]
    out = fs.univariate_table(X, y, cols, segments=seg)
    want = _rule(X, y, seg)
    rows = out['rows']
    assert [r['column'] for r in rows] == cols and [r['stable'] for r in rows] == want
    assert out['k'] == sum(want) and out['n'] == 64 and out['n_first'] == out['n_second'] == 32
    assert all(r['n'] == 64 for r in rows)  # 樣本數（設計：每列附樣本數）
    h = 32
    for j, r in enumerate(rows):
        for key, value in (('rho', _sp(X[:, j], y)), ('rho_first', _sp(X[:h, j], y[:h])),
                           ('rho_second', _sp(X[h:, j], y[h:])),
                           ('rho_demeaned', _sp(_demean(X[:, j], seg), _demean(y, seg)))):
            if np.isfinite(value):
                assert r[key] == pytest.approx(value, abs=1e-12), (j, key)
            else:
                assert r[key] is None, (j, key)  # 算不出來的寫 None（畫面寫「—」），不寫 0
    a, b, c, d = rows[-4:]
    assert a['stable'] and not b['stable'] and not c['stable'] and not d['stable']
    assert c['rho_first'] > 0.2 and c['rho_second'] > 0.2 and c['rho_demeaned'] < 0  # C 只在扣段平均後才露餡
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
    over = {True: 0, False: 0}
    over_mean = 0
    for seed in range(50):
        X, y, seg = fx.line_like_batches(seed)
        cols = [f'P{j:02d}__mean' for j in range(X.shape[1])]
        for framed in (True, False):
            out = fs.univariate_table(X, y, cols, segments=seg if framed else np.zeros(len(y), dtype=int))
            over[framed] += bool(out['exceeds_null'])
            if not framed:
                over_mean += out['k'] > out['null']['mean']
    assert over[True] <= 10 and over[False] <= 10, over  # 50 個種子的 20%
    assert over_mean >= 25, over_mean  # 前提：這份夾具分得出「用 M」和「用 m」（用 m 判會超過一半）
    for seed in range(5):
        X, y, seg = fx.predictable_batches(seed)
        out = fs.univariate_table(X, y, [f'P{j:02d}__mean' for j in range(X.shape[1])], segments=seg)
        assert sum(r['stable'] for r in out['rows'][:3]) >= 2 and out['exceeds_null'] is True, seed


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
