"""#5 映射模型比較 + conformal coverage CV harness WHY 測試（Rule 9）。

marquee WHY：本 harness 的價值＝**無洩漏**地回答「哪個映射模型更準」與「CV+ 帶是否真達覆蓋」。
測試鎖住三件本模組存在的理由：
(a) 模型比較是 **out-of-fold**——一個「背訓練資料」的估計器 in-sample RMSE≈0，但 harness 必須
    回報接近 std(y) 的誤差（若誤打 in-sample 分數＝假綠，測試要失敗）；
(b) conformal coverage 用**實測覆蓋門檻 1−2α** 判定（比 K 折 CV+ 的理論最壞底線更嚴、不是理論保證；也不是
    split-CP 的 1−α），且量的是 held-out 覆蓋；理論底線另由 ``CVPlusConformal.coverage_floor`` 給（AF1）；
(c) nested CV 給**無偏選擇估計**——不得被 in-sample 完美的過擬合模型騙（選錯＝外層誤差爆高）。
(d) AF1（設計 design_v1.md §2.7、§4.3）：依時間分塊與 CV+ 同一個切法、只有一種分割；「只往前」只用以前的塊。
確定性（Rule 5）：同輸入同輸出。
"""

import numpy as np
import pytest

from health_index.config import DEFAULT
from health_index.detectors.conformal_cv import CVPlusConformal
from health_index.detectors.soft_sensor import make_soft_sensor
from health_index.validation.cv_harness import (
    compare_models,
    conformal_coverage,
    format_report,
    nested_cv_selection,
    repeated_kfold_score,
)


class _OLS:
    """輕量確定性線性估計器（測試用；泛化良好）。"""

    def fit(self, X, y):
        A = np.c_[np.ones(len(X)), X]
        self.coef_, *_ = np.linalg.lstsq(A, np.asarray(y, float), rcond=None)
        return self

    def predict(self, X):
        return np.c_[np.ones(len(X)), np.asarray(X, float)] @ self.coef_


class _Memorizer:
    """背訓練點的過擬合估計器：in-sample 完美、未見點回傳訓練均值（out-of-fold 慘）。"""

    def fit(self, X, y):
        self._m = {tuple(np.round(r, 6)): float(v) for r, v in zip(np.asarray(X, float), np.asarray(y, float))}
        self._mean = float(np.mean(y))
        return self

    def predict(self, X):
        return np.array([self._m.get(tuple(np.round(r, 6)), self._mean) for r in np.asarray(X, float)])


def _data(n=120, p=5, seed=0, noise=0.1):
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, p))
    y = 2.0 * X[:, 0] + 0.5 * X[:, 1] + noise * rng.normal(size=n)
    return X, y


def test_score_is_out_of_fold_not_in_sample():
    # WHY(a)：背資料的估計器 in-sample RMSE≈0；harness 須揭穿其 out-of-fold 誤差≈std(y)。
    X, y = _data()
    s = repeated_kfold_score(lambda: _Memorizer(), X, y, k=5, repeats=2, label="memorizer")
    assert s.rmse > 0.5 * float(np.std(y))   # 遠非 0 → 確為 out-of-fold（誤打 in-sample 會 ≈0）


def test_compare_ranks_generalizing_model_above_overfitter():
    # WHY(a 續)：泛化的 OLS 應勝過只會背的 Memorizer（out-of-fold 語意下）。
    X, y = _data()
    r = compare_models({"ols": lambda: _OLS(), "memorizer": lambda: _Memorizer()}, X, y, k=5, repeats=2)
    assert r["best"] == "ols"
    assert r["scores"]["ols"].rmse < r["scores"]["memorizer"].rmse


def test_conformal_coverage_honest_floor_and_held_out():
    # WHY(b)：實測覆蓋門檻＝1−2α（非 1−α）；held-out 覆蓋須達門檻且帶寬>0。AF1（主代理 2026-11-01 擇定）：
    # 1−2α 比 K 折 CV+ 的理論最壞底線（Theorem 4，依 n、K）更嚴，評估工具要嚴才有用，但它不是理論保證。
    X, y = _data(n=150)
    cov = conformal_coverage(lambda: _OLS(), X, y, outer_k=5)
    assert cov["floor"] == pytest.approx(1.0 - 2.0 * DEFAULT.cp_alpha)   # 0.80，非 0.90（鍵名沿用 floor）
    assert cov["nominal"] == pytest.approx(1.0 - DEFAULT.cp_alpha)       # 揭示但不宣稱
    assert cov["achieved"] >= cov["floor"]                              # held-out 覆蓋達實測門檻
    assert cov["mean_width"] > 0 and cov["n_eval"] > 0


def test_nested_cv_not_fooled_by_overfitter():
    # WHY(c)：nested 選擇須無偏——inner CV 洩漏會選到 in-sample 完美的 Memorizer → 外層誤差爆高。
    X, y = _data(noise=0.1)
    r = nested_cv_selection({"ols": lambda: _OLS(), "memorizer": lambda: _Memorizer()},
                            X, y, outer_k=5, inner_k=4, repeats=1)
    assert r["selection_counts"]["ols"] >= r["selection_counts"].get("memorizer", 0)  # 多數選對
    assert r["mean_rmse"] < 0.5 * float(np.std(y))   # 選對→外層誤差低（洩漏選錯會≈std(y)）


def test_repeats_produce_distinct_partitions_and_distinct_point_count():
    # WHY（紅隊 must-fix）：舊版 offset 旋轉只重命名 fold 標籤→分割不變(no-op)、rmse_std≡0、n_eval 虛增。
    # 修正後 repeats 須產生**不同折分割**，且 n_eval=distinct 點數 n（非 n×repeats）。
    from health_index.validation.cv_harness import _fold_of

    n, k = 120, 5
    def part(f):  # 分割＝各折成員集合（與 fold 標籤命名無關）
        return frozenset(frozenset(np.where(f == j)[0].tolist()) for j in range(k))
    assert part(_fold_of(n, k, 0)) != part(_fold_of(n, k, 1))  # 分割確實不同（非 no-op 重命名）
    X, y = _data()
    s = repeated_kfold_score(lambda: _OLS(), X, y, k=k, repeats=3)
    assert s.n_eval == len(y)  # distinct 點數，非 n×repeats（不重複計數）


def test_deterministic():
    # WHY（Rule 5）：折分配確定性（index 旋轉，無 RNG）→ 同輸入同輸出。
    X, y = _data(seed=3)
    a = repeated_kfold_score(lambda: _OLS(), X, y, k=5, repeats=3)
    b = repeated_kfold_score(lambda: _OLS(), X, y, k=5, repeats=3)
    assert a.rmse == b.rmse and a.mae == b.mae and a.per_repeat_rmse == b.per_repeat_rmse


def _covered_and_width(cv, X, y):
    lo, hi = cv.predict_interval(X)
    return int(np.sum((y >= lo) & (y <= hi))), round(float(np.mean(hi - lo)), 6)


def test_time_block_mode_single_partition_shared_folds_and_default_unchanged():
    # WHY(d)：harness 的依時間分塊要和 CV+ 同一個切法（np.array_split 連續塊）；依時間只有一種分割，repeats
    # 固定 1 並寫在結果裡——否則同一個分割重算 3 次會被當成「重複 3 次、很穩定」（rmse_std 結構性 0，
    # 正是本檔 no-op 回歸鎖防的事），所以 rmse_std 回 NaN（無從估）。外層稽核的 time_block 也要是連續塊
    # （否則相鄰點同時在建模與考題裡，覆蓋會被高估）。預設 interleaved 的折分配與改動前相同（既有呼叫端不變）。
    from health_index.validation.cv_harness import _fold_of, _perm

    expect = np.empty(47, dtype=int)
    for f, idx in enumerate(np.array_split(np.arange(47), 5)):
        expect[idx] = f
    assert np.array_equal(_fold_of(47, 5, 0, mode="time_block"), expect)
    with pytest.raises(ValueError):
        _fold_of(47, 5, 1, mode="time_block")      # 沒有第二種依時間分割
    for r in range(3):                             # 預設：與改動前同一個公式
        old = np.empty(47, dtype=int)
        old[_perm(47, r)] = np.arange(47) % 5
        assert np.array_equal(_fold_of(47, 5, r), old)
    X, y = _data(n=47)
    s = repeated_kfold_score(lambda: _OLS(), X, y, k=5, repeats=3, fold_mode="time_block")
    assert s.fold_mode == "time_block" and s.repeats_used == 1 and len(s.per_repeat_rmse) == 1
    assert np.isnan(s.rmse_std)
    d = repeated_kfold_score(lambda: _OLS(), X, y, k=5, repeats=3)
    assert d.fold_mode == "interleaved" and d.repeats_used == 3 and len(d.per_repeat_rmse) == 3
    with pytest.raises(ValueError, match="fold_mode"):
        repeated_kfold_score(lambda: _OLS(), X, y, k=5, fold_mode="random")
    X, y = _data(n=150, seed=4)
    two = conformal_coverage(lambda: _OLS(), X, y, outer_k=5, fold_mode="time_block")
    assert two["fold_mode"] == "time_block" and two["forward_only"] is False
    held0 = CVPlusConformal(DEFAULT, fold_mode="time_block").fit(lambda: _OLS(), X[30:], y[30:])
    b0 = two["per_block"][0]
    assert (b0["block"], b0["n_train"], b0["n_test"]) == (0, 120, 30)
    assert (b0["covered"], b0["mean_width"]) == _covered_and_width(held0, X[:30], y[:30])


def test_conformal_coverage_forward_only_fits_on_past_blocks_only():
    # WHY（設計 §4.3 第 4 步）：「只往前」才像「拿去預測之後的資料」——第 b 塊只用它**以前**的塊建 CV+
    # （第 0 塊沒有歷史、不評）。若之後的資料流進建模，時間相依時未來看起來會被蓋住（試用回報實測高估）。
    # 驗法：把最後一塊（未來）的 y 換成極端值，前面各塊的評估必須逐位不變；外層一律依時間連續塊，
    # fold_mode 只決定內層 CV+ 的折法。
    X, y = _data(n=150, seed=4)
    fwd = conformal_coverage(lambda: _OLS(), X, y, outer_k=5, forward_only=True, fold_mode="time_block")
    assert fwd["forward_only"] is True and fwd["fold_mode"] == "time_block" and fwd["n_eval"] == 120
    assert [b["block"] for b in fwd["per_block"]] == [1, 2, 3, 4]
    assert [b["n_train"] for b in fwd["per_block"]] == [30, 60, 90, 120]
    first = CVPlusConformal(DEFAULT, fold_mode="time_block").fit(lambda: _OLS(), X[:30], y[:30])
    b1 = fwd["per_block"][0]
    assert (b1["covered"], b1["mean_width"]) == _covered_and_width(first, X[30:60], y[30:60])
    y_future = y.copy()
    y_future[120:] = 1e6
    fwd2 = conformal_coverage(lambda: _OLS(), X, y_future, outer_k=5, forward_only=True, fold_mode="time_block")
    assert fwd2["per_block"][:3] == fwd["per_block"][:3]                 # 過去的評估不受未來影響
    assert fwd2["per_block"][3]["covered"] < fwd["per_block"][3]["covered"]  # 未來那塊確實被評到
    il = conformal_coverage(lambda: _OLS(), X, y, outer_k=5, forward_only=True)  # 內層交錯，外層仍依時間
    assert [b["n_train"] for b in il["per_block"]] == [30, 60, 90, 120]


def _like_line_batches(seed, n=300, n_seg=6, p=60, rho=0.66, between=0.23):
    """「像這條線」批層級（設計 §4.1；與 AF1 關卡實驗 cvplus_fold_probe.py::_like_line 同一個生成法）。

    一天一批、6 段等長的操作點；X*（60 欄）＝段的操作點位置＋段內 AR(1)（ρ=0.66），段內與 y 無關；
    y＝段的水準（與 X 的位置無關）＋段內 AR(1)（ρ=0.66），段間變異約占 23%（report.md:65、:463）。
    """
    rng = np.random.default_rng(seed)
    seg = np.repeat(np.arange(n_seg), int(np.ceil(n / n_seg)))[:n]
    mu = rng.normal(size=(n_seg, p))
    nu = rng.normal(size=n_seg) * np.sqrt(between)

    def ar1(shape):
        e = rng.normal(size=shape)
        out = np.empty(shape)
        out[0] = e[0]
        for t in range(1, n):
            out[t] = rho * out[t - 1] + np.sqrt(1.0 - rho * rho) * e[t]
        return out

    X = mu[seg] + ar1((n, p))
    y = nu[seg] + ar1((n,)) * np.sqrt(1.0 - between)
    return X, y


def test_forward_only_time_block_closer_to_nominal_than_interleaved_on_time_dependent_batches():
    # WHY（這個改動存在的理由；設計 §2.7、§4.3 第 3 步）：化驗值與製程都跟著換段的操作點走、段內前後批相關
    # 0.66（像這條線）時，交錯折讓相鄰批同時在建模與考題裡，out-of-fold 殘差偏小、可信帶太窄，拿去蓋「之後
    # 的批」就蓋不住；依時間分塊的帶子較寬，未來覆蓋較接近 0.9。關卡實測（20 種子、300 批、起點 48～120）：
    # 依時間 0.87～0.95、交錯 0.71～0.82。這裡 5 種子、前 144 批、只往前 6 塊（評 5 塊）實測：依時間
    # 0.85～0.95、交錯 0.62～0.83，帶寬 1.19～1.53 倍。判準照設計：5 塊中至少 4 塊依時間更接近 0.9，不得放寬。
    covs: dict = {"interleaved": [], "time_block": []}
    widths: dict = {"interleaved": [], "time_block": []}
    for seed in range(5):
        X, y = _like_line_batches(seed)
        X, y = X[:144], y[:144]
        for mode in covs:
            out = conformal_coverage(lambda: make_soft_sensor(DEFAULT, n_samples=144, n_features=60), X, y,
                                     outer_k=6, forward_only=True, fold_mode=mode)
            assert out["n_folds_unavailable"] == 0
            covs[mode].append([b["covered"] / b["n_test"] for b in out["per_block"]])
            widths[mode].append([b["mean_width"] for b in out["per_block"]])
    il = np.mean(covs["interleaved"], axis=0)
    tb = np.mean(covs["time_block"], axis=0)
    assert int(np.sum(np.abs(tb - 0.9) < np.abs(il - 0.9))) >= 4
    assert float(np.mean(np.array(widths["time_block"]) / np.array(widths["interleaved"]))) > 1.0  # 帶子確實較寬


def test_integration_real_soft_sensors_and_report():
    # WHY：真映射基底（GPR/PLS 工廠）可走通，且報告含兩模型與覆蓋列（端到端不炸）。
    X, y = _data(n=90, p=6, seed=1)
    cands = {"gpr": lambda: make_soft_sensor(DEFAULT, n_samples=len(y), n_features=X.shape[1]),
             "pls_hi": lambda: make_soft_sensor(DEFAULT, n_samples=2000, n_features=X.shape[1])}
    r = compare_models(cands, X, y, k=4, repeats=1)
    cov = conformal_coverage(cands["gpr"], X, y, outer_k=4)
    rep = format_report(r, cov)
    assert "gpr" in rep and "pls_hi" in rep and "1−2α" in rep
    assert r["best"] in ("gpr", "pls_hi") and 0.0 <= cov["achieved"] <= 1.0
    # WHY（AF1，主代理 2026-11-01 擇定 (b)）：報告不得再把 1−2α 寫成 K 折 CV+ 的「worst-case 底線」——
    # K 折的理論最壞底線更低（Theorem 4）；這裡的 1−2α 是比理論更嚴的實測門檻，要照實寫「不是理論保證」。
    assert "實測覆蓋門檻" in rep and "不是理論保證" in rep and "worst-case" not in rep
