"""CV+/jackknife+ 小 n 可信度 WHY 測試（Rule 9）。

marquee WHY：golden 是單一 campaign，n 常 < cp_min_calibration(200) → split-CP 退回 GSI，
Ŷ 失去可信區間。CV+/jackknife+ 以 K-fold leave-fold-out 讓**每點 both fit both 校準**，
在小 n 仍可上線（**自有門檻，獨立於 cp_min_calibration=200**）。若 CV+ 在小 n 不可用、
或 i.i.d. 上的實測覆蓋跌破 0.80，此性質消失——以下測試須失敗。
誠實口徑（紅隊 A11 / must-fix #2；AF1 更正）：非 split-CP 的 ≥1−α；jackknife+（K=n）是 worst-case ≥1−2α，
K 折 CV+ 的底線更低、依 n 與 K 變（Barber 等 arXiv:1905.02928 Theorem 4）。
AF1（設計 design_v1.md §2.7、§4.3）：加 ``fold_mode="time_block"``（依時間連續塊）；預設 interleaved 逐位元不變。
"""

import numpy as np
import pytest

from health_index.adapters import synthetic as syn
from health_index.config import DEFAULT
from health_index.detectors.conformal_cv import CVPlusConformal
from health_index.detectors.soft_sensor import SoftSensor


def _xy(ds, mask):
    X = ds.frame.loc[mask, list(ds.x_columns)].to_numpy()
    y = ds.frame.loc[mask, "y_value"].to_numpy()
    return X, y


def _iid_xy(n, seed):
    # 乾淨 i.i.d. 迴歸 DGP：殘差可交換，隔離 CV+ 數學（製程自相關對覆蓋的影響另於設計文件記錄）
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, 3))
    y = X @ np.array([1.0, -0.5, 0.3]) + rng.normal(scale=0.2, size=n)
    return X, y


class _OLSModel:
    """確定性線性估計器（lstsq，同輸入同輸出）：逐位元比對不受 GPR 最佳化影響。"""

    def fit(self, X, y):
        A = np.c_[np.ones(len(X)), np.asarray(X, float)]
        self.coef_, *_ = np.linalg.lstsq(A, np.asarray(y, float), rcond=None)
        return self

    def predict(self, X):
        return np.c_[np.ones(len(X)), np.asarray(X, float)] @ self.coef_


class _MeanModel:
    """最快的估計器：只為了取得 fit 後的 n、K（覆蓋底線只依 n、K、α，與模型無關）。"""

    def fit(self, X, y):
        self.m_ = float(np.mean(y))
        return self

    def predict(self, X):
        return np.full(len(X), self.m_)


def _reference_interleaved(make_estimator, X, y, Xq, config=DEFAULT):
    """改動前（HEAD d7f24b4）的演算法逐行照抄：先剔除未量測列，第 i 筆放第 i mod K 折。"""
    obs = np.isfinite(y)
    X, y = X[obs], y[obs]
    n = len(y)
    K = max(1, min(int(config.cv_plus_folds), n))
    fold_of = np.arange(n) % K
    models, resid, signed = [], np.empty(n), np.empty(n)
    for k in range(K):
        te, trn = np.where(fold_of == k)[0], np.where(fold_of != k)[0]
        mdl = make_estimator().fit(X[trn], y[trn])
        models.append(mdl)
        pred = np.asarray(mdl.predict(X[te]), dtype=float).ravel()
        signed[te] = y[te] - pred
        resid[te] = np.abs(y[te] - pred)
    alpha = float(config.cp_alpha)
    mu = np.stack([np.asarray(m.predict(Xq), dtype=float).ravel() for m in models], axis=0)[fold_of, :]
    k_hi = min(max(int(np.ceil((1.0 - alpha) * (n + 1))), 1), n)
    k_lo = min(max(int(np.floor(alpha * (n + 1))), 1), n)
    hi = np.sort(mu + resid[:, None], axis=0)[k_hi - 1, :]
    lo = np.sort(mu - resid[:, None], axis=0)[k_lo - 1, :]
    point = np.asarray(make_estimator().fit(X, y).predict(Xq), dtype=float).ravel()
    return {"fold_of": fold_of, "resid": resid, "signed": signed, "lo": lo, "hi": hi, "point": point}


def test_cv_plus_available_when_split_cp_is_not_at_small_n():
    # marquee WHY（must-fix #1）：n=120 < cp_min_calibration(200) → split-CP 不可用（退 GSI）；
    # CV+ 必須可用，否則小 n 修法對「正是要救的情況」失效。
    ds, gt = syn.generate(seed=5, n_per_campaign=800, y_every=1)
    X, y = _xy(ds, gt.golden_mask)
    X, y = X[:120], y[:120]

    ss = SoftSensor(DEFAULT).fit(X, y).calibrate_cp(X, y)  # in-sample，仍 < 200
    assert ss.cp_available is False

    cv = CVPlusConformal(DEFAULT).fit(lambda: SoftSensor(DEFAULT), X, y)
    assert cv.available is True
    lo, hi = cv.predict_interval(X[:5])
    assert lo.shape == (5,) and hi.shape == (5,)
    assert np.all(hi > lo) and np.all(np.isfinite(lo)) and np.all(np.isfinite(hi))


@pytest.mark.parametrize("fold_mode", ["interleaved", "time_block"])
def test_cv_plus_coverage_meets_1_minus_2alpha_floor(fold_mode):
    # WHY：CV+ 在小 n 仍給可用覆蓋，實務常近 1−α。0.80（=1−2α）是比理論底線更嚴的實測門檻
    # （n=120、K=5 的 Theorem 4 底線約 0.736）；i.i.d. 時兩種折都要達到。
    # AF1 加 time_block＝設計 §4.3 第 1 步的回歸檢查：沒有時間相依時，依時間分塊不能把覆蓋改壞
    # （關卡實測種子 5、7、11、13、17 平均 0.916；這裡 3 個種子約 0.92。門檻照設計，不得放寬）。
    covs = []
    kw = {} if fold_mode == "interleaved" else {"fold_mode": fold_mode}  # interleaved＝原測試（預設建構）
    for seed in (5, 7, 11):
        X, y = _iid_xy(320, seed)
        tr = 120  # < cp_min_calibration
        cv = CVPlusConformal(DEFAULT, **kw).fit(lambda: SoftSensor(DEFAULT), X[:tr], y[:tr])
        assert cv.available
        lo, hi = cv.predict_interval(X[tr:])
        yt = y[tr:]
        covs.append(float(((yt >= lo) & (yt <= hi)).mean()))
    mean_cov = float(np.mean(covs))
    assert mean_cov >= 1.0 - 2 * DEFAULT.cp_alpha   # ≥ 0.80（實測門檻，比理論底線嚴）
    assert mean_cov <= 0.999                         # 非無限寬恆覆蓋


def test_cv_plus_coverage_floor_is_honest_not_strict_1_minus_alpha():
    # WHY（must-fix #2；AF1 更正，使用者 2026-10-31 第 5 題「可以改」）：回報的最壞覆蓋底線要誠實——
    # 不得沿用 split-CP 的 ≥1−α（0.90），K 折 CV+ 也不是 1−2α（0.80）：Barber 等 Theorem 4 依建模
    # 筆數 n 與折數 K 算（n=40、K=5 → 1−0.2−min(16/90, 0.875/6) ≈ 0.654）；只有 K=n 的 jackknife+
    # 才是 1−2α。舊版不論 n、K 都回 0.80，是把保證講大了（設計 §1.4 第 6 點）。
    # 沒 fit 或 CV+ 不可用時沒有可信區間，也就沒有底線可報：fail loud，不回一個像保證的數字。
    X, y = _iid_xy(40, 3)
    cv = CVPlusConformal(DEFAULT).fit(lambda: SoftSensor(DEFAULT), X, y)
    assert cv.n_folds_effective_ == 5
    expect = 1.0 - 2 * DEFAULT.cp_alpha - min(2 * (1 - 1 / 5) / (40 / 5 + 1), (1 - 5 / 40) / (5 + 1))
    assert cv.coverage_floor == pytest.approx(expect, abs=1e-12)
    assert cv.coverage_floor == pytest.approx(0.654167, abs=1e-6)
    assert cv.coverage_floor < 1.0 - 2 * DEFAULT.cp_alpha < 1.0 - DEFAULT.cp_alpha  # 不是 0.80，更不是 0.90
    jk = CVPlusConformal(DEFAULT, n_folds=999).fit(lambda: SoftSensor(DEFAULT), X, y)  # K=n=40：jackknife+
    assert jk.coverage_floor == pytest.approx(1.0 - 2 * DEFAULT.cp_alpha, abs=1e-12)
    # 「是不是近似」要用實際的折數：n=42 時 999 折被壓成 42 折，42 % 42 == 0 → 精確值。拿要求的 999 折
    # 或設定檔的 5 折判斷（42 不能被 5 整除）都會誤報「約」；n=40 能被 5 整除，抓不到後一種寫錯，所以用 42
    jk42 = CVPlusConformal(DEFAULT, n_folds=999).fit(lambda: SoftSensor(DEFAULT), *_iid_xy(42, 3))
    assert jk42.n_folds_effective_ == 42 and jk42.coverage_floor_is_approx is False
    assert cv.band_kind == "CV+"
    with pytest.raises(RuntimeError):
        CVPlusConformal(DEFAULT).coverage_floor      # 沒 fit
    with pytest.raises(RuntimeError):
        CVPlusConformal(DEFAULT).coverage_floor_is_approx
    small = CVPlusConformal(DEFAULT).fit(lambda: SoftSensor(DEFAULT), *_iid_xy(8, 0))
    assert small.available is False
    with pytest.raises(RuntimeError):
        small.coverage_floor                         # n < cv_plus_min_obs → 不可用
    with pytest.raises(RuntimeError):
        small.coverage_floor_is_approx


@pytest.mark.parametrize("n,k,expect", [
    # (40, 5) 與 K=n 的 jackknife+ 已在 test_cv_plus_coverage_floor_is_honest_not_strict_1_minus_alpha（不重複）
    (60, 5, 1 - 0.2 - 2 * (1 - 1 / 5) / (60 / 5 + 1)),    # 整除：(a) 項較小
    (120, 5, 1 - 0.2 - 2 * (1 - 1 / 5) / (120 / 5 + 1)),
    (23, 5, 1 - 0.2 - (1 - 1 / 5) / (5 + 1)),             # 不整除、各折 4 或 5 筆：代 m=5 較低（取它）
    (121, 5, 1 - 0.2 - 2 * (1 - 1 / 5) / (24 + 1)),       # 不整除、各折 24 或 25 筆：代 m=24 較低（取它）
])
def test_coverage_floor_theorem4_values_and_uneven_folds_take_lower(n, k, expect):
    # WHY：這些就是 summary 與舊精靈第⑦關會顯示的數字。整除時照 Theorem 4；不整除時（兩種折法各折都
    # 差最多 1 筆，定理假設等大、沒直接涵蓋）把 m＝⌊n/K⌋、⌈n/K⌉ 各代入取較低者（近似，NOT VERIFIED）。
    # 底線對 m 不是單調：小 m 時 ⌈n/K⌉ 較低（23,5）、大 m 時 ⌊n/K⌋ 較低（121,5）——只代一個就會報高。
    # 近似時要讓畫面知道（coverage_floor_is_approx；舊精靈第⑦關據此寫「約」），整除時不能寫「約」。
    X, y = _iid_xy(n, 1)
    cv = CVPlusConformal(DEFAULT, n_folds=k).fit(_MeanModel, X, y)
    assert cv.available and cv.n_folds_effective_ == k
    assert cv.coverage_floor == pytest.approx(expect, abs=1e-12)
    assert cv.coverage_floor_is_approx is (n % k != 0)
    assert cv.coverage_floor >= 1 - 0.2 - np.sqrt(2 / n)  # Theorem 4 合併式的保底 1−2α−√(2/n)
    tb = CVPlusConformal(DEFAULT, n_folds=k, fold_mode="time_block").fit(_MeanModel, X, y)
    assert tb.coverage_floor == cv.coverage_floor          # 底線只依 n、K、α，與折法無關


def test_default_interleaved_is_bit_identical_to_pre_change_algorithm():
    # WHY（設計 §2.7：既有呼叫端逐位相同）：簡易設定、舊精靈、已存的模型都走預設折法；加 fold_mode 不得
    # 改到任何一個位元——折分配、out-of-fold 殘差、可信區間、點預測都要和改動前（第 i 筆放第 i mod K 折）
    # 一模一樣；可信區間的算法也不得因 coverage_floor 更正而動（使用者：只改顯示、不改計算）。
    X, y = _iid_xy(53, 4)
    y[[3, 17]] = np.nan                       # 未量測列：先剔除再分折（舊行為）
    Xq = _iid_xy(9, 6)[0]
    ref = _reference_interleaved(_OLSModel, X, y, Xq)
    for cv in (CVPlusConformal(DEFAULT), CVPlusConformal(DEFAULT, fold_mode="interleaved")):
        cv.fit(_OLSModel, X, y)
        lo, hi = cv.predict_interval(Xq)
        assert np.array_equal(cv.fold_of_, ref["fold_of"])
        assert np.array_equal(cv.cv_resid_, ref["resid"]) and np.array_equal(cv.cv_resid_signed_, ref["signed"])
        assert np.array_equal(lo, ref["lo"]) and np.array_equal(hi, ref["hi"])
        assert np.array_equal(cv.predict(Xq), ref["point"])


def test_time_block_mode_uses_shared_array_split_blocks():
    # WHY（設計 §2.7、K10）：fold_mode="time_block" 的折必須就是 np.array_split 的連續塊（與 P2、第⑦關同一個
    # 切法，validation/time_folds），每一點的殘差由「沒看過那一整段」的模型給——依時間殘差變寬、誤報變少
    # 就是從這裡來。K≥n（jackknife+）時兩種折相同。打錯 fold_mode 要 fail loud，不能默默退回交錯。
    X, y = _iid_xy(47, 2)
    tb = CVPlusConformal(DEFAULT, fold_mode="time_block").fit(_OLSModel, X, y)
    expect = np.empty(47, dtype=int)
    for f, idx in enumerate(np.array_split(np.arange(47), 5)):
        expect[idx] = f
    assert np.array_equal(tb.fold_of_, expect)
    for f in range(5):                        # 每折的模型沒看過自己那一整段
        te = tb.fold_of_ == f
        mdl = _OLSModel().fit(X[~te], y[~te])
        assert np.array_equal(tb.cv_resid_signed_[te], y[te] - mdl.predict(X[te]))
    a = CVPlusConformal(DEFAULT, n_folds=999, fold_mode="time_block").fit(_OLSModel, X, y)
    b = CVPlusConformal(DEFAULT, n_folds=999).fit(_OLSModel, X, y)
    assert np.array_equal(a.fold_of_, b.fold_of_)
    (la, ha), (lb, hb) = a.predict_interval(X[:5]), b.predict_interval(X[:5])
    assert np.array_equal(la, lb) and np.array_equal(ha, hb)
    with pytest.raises(ValueError, match="fold_mode"):
        CVPlusConformal(DEFAULT, fold_mode="time-block").fit(_OLSModel, X, y)


def test_cv_plus_unavailable_below_min_obs():
    # WHY：低於 cv_plus_min_obs 時不可用，predict_interval fail loud（不靜默給假區間）。
    X, y = _iid_xy(8, 0)  # < cv_plus_min_obs
    cv = CVPlusConformal(DEFAULT).fit(lambda: SoftSensor(DEFAULT), X, y)
    assert cv.available is False
    with pytest.raises(RuntimeError):
        cv.predict_interval(X[:2])


def test_cv_plus_deterministic():
    # Rule 5：折分配按 index（無 RNG）→ 完全可重現。
    X, y = _iid_xy(100, 5)
    lo1, hi1 = CVPlusConformal(DEFAULT).fit(lambda: SoftSensor(DEFAULT), X, y).predict_interval(X[:10])
    lo2, hi2 = CVPlusConformal(DEFAULT).fit(lambda: SoftSensor(DEFAULT), X, y).predict_interval(X[:10])
    assert np.allclose(lo1, lo2) and np.allclose(hi1, hi2)


def test_jackknife_plus_is_cv_plus_with_k_equals_n():
    # WHY：jackknife+ = CV+ 的 K=n（逐一 LOO）特例；設 n_folds≥n 觸發（capped 至 n）。
    X, y = _iid_xy(40, 7)
    jk = CVPlusConformal(DEFAULT, n_folds=999).fit(lambda: SoftSensor(DEFAULT), X, y)
    assert jk.available
    assert jk.n_folds_effective_ == 40  # capped to n
    lo, hi = jk.predict_interval(X[:5])
    assert np.all(hi > lo)
