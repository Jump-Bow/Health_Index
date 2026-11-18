"""INC-3 batch-AVM 映射模型 + X* MSPC WHY 測試（Rule 9）——精靈第 7/9 關計算核心。

marquee WHY：
- **PLS 主力**：X* 高維共線（模型分析裁決 GPR+PLS+split-CP、零新模型；p>30 路由 PLS）。
- **CV+ 是批次尺度唯一可信帶**：golden 批數（數十~百）遠低於 split-CP 的 cp_min_calibration=200，
  沒有 CV+ 批次路徑就沒有任何有保證的區間。
- **X* MSPC 必須走 highdim 預投影**（整合紅隊 must-fix #7）：naive cov 在 n<p 時奇異、λ floor 1e-12
  → T² 垃圾限。若小 n 寬 X* 不啟動預投影或算出非有限限值，本檔測試必須失敗。
- **RBC 僅在未降維時提供**：降維 score 空間的貢獻無法命名 [param×stat]——誠實回 None 而非錯誤歸因
  （風險稽核：指錯參數比不指更糟）。
"""

import numpy as np
import pytest

from health_index.batch_avm.mapping import fit_batch_model, score_batches


def _xstar(n, p, seed=0):
    """潛因子共線 X* + 線性 y（chemometrics 典型形態）。"""
    rng = np.random.default_rng(seed)
    Z = rng.normal(size=(n, 3))
    L = rng.normal(size=(3, p))
    X = Z @ L + 0.1 * rng.normal(size=(n, p))
    y = Z @ rng.normal(size=3) + 0.05 * rng.normal(size=n)
    return X, y


def test_pls_selected_for_wide_xstar():
    X, y = _xstar(60, 40)
    m = fit_batch_model(X, y)
    assert m.mapping_kind == "pls"  # p=40>30 → PLS 主力（設計 §5）


def test_cvplus_band_available_at_batch_scale():
    # WHY：n=60 批 << cp_min_calibration=200 → split-CP 必不可用；CV+ 必須可用且區間有限。
    # 回報的最壞覆蓋底線要誠實（AF1 更正）：不是 split-CP 的 1−α，K 折 CV+ 也不是 1−2α——60 批、5 折依
    # Theorem 4 是 1−0.2−2(1−1/5)/(60/5+1) ≈ 0.677（舊版寫 0.80 是把保證講大了，設計 §1.4 第 6 點）。
    X, y = _xstar(60, 10, seed=1)
    m = fit_batch_model(X, y)
    res = score_batches(m, X)
    s = res["summary"]
    assert s["cv_available"] is True and s["band_kind"] == "CV+"
    assert s["coverage_floor"] == pytest.approx(1 - 0.2 - 2 * (1 - 1 / 5) / (60 / 5 + 1), abs=1e-12)
    assert s["coverage_floor"] < 0.8 < 0.9  # 誠實：低於 1−2α，更不是 ≥1−α
    b0 = res["batches"][0]
    assert b0["band_lo"] is not None and b0["band_hi"] > b0["band_lo"]


def test_cv_fold_mode_is_passed_to_cvplus_and_reported():
    # WHY（設計 §2.7）：新流程要用依時間分塊的 CV+（可信帶與 G2 殘差基準都來自它）。參數沒透傳到 CV+ 時，
    # 新流程會默默用交錯折，可信帶與殘差基準偏窄（試用回報實測會高估，report.md:467-474）。summary 要寫明
    # 用了哪種折，審查時才知道這個模型的可信帶怎麼來的。改動前存下的模型沒有這兩個屬性 → 當交錯（原行為），
    # 而且覆蓋底線照樣算得出來（舊模型檔仍能評分）。
    X, y = _xstar(60, 10, seed=1)
    m_tb = fit_batch_model(X, y, cv_fold_mode="time_block")
    assert m_tb.cv_.fold_mode == "time_block" and m_tb.cv_fold_mode_ == "time_block"
    assert score_batches(m_tb, X)["summary"]["cv_fold_mode"] == "time_block"
    m_old = fit_batch_model(X, y)
    assert m_old.cv_.fold_mode == "interleaved" and m_old.cv_fold_mode_ == "interleaved"
    del m_old.__dict__["cv_fold_mode_"]            # 模擬改動前存下的模型（沒有這兩個屬性）
    del m_old.cv_.__dict__["fold_mode"]
    s_old = score_batches(m_old, X)["summary"]
    assert s_old["cv_fold_mode"] == "interleaved"
    assert s_old["coverage_floor"] == pytest.approx(1 - 0.2 - 2 * (1 - 1 / 5) / (60 / 5 + 1), abs=1e-12)


def test_mapping_recovers_y_heldout():
    X, y = _xstar(120, 20, seed=2)
    m = fit_batch_model(X[:80], y[:80])
    yhat = np.array([b["yhat"] for b in score_batches(m, X[80:])["batches"]])
    yt = y[80:]
    r2 = 1 - np.sum((yt - yhat) ** 2) / np.sum((yt - yt.mean()) ** 2)
    assert r2 > 0.5


def test_xstar_mspc_flags_shifted_batches():
    # WHY（第 9 關「隱性飄移」訊號）：X* 域偏移批必須被 fresh MSPC 抓到；golden 自身誤報率貼 α。
    X, y = _xstar(80, 12, seed=3)
    m = fit_batch_model(X, y)
    res_g = score_batches(m, X)
    fpr = np.mean([b["anomaly"] for b in res_g["batches"]])
    assert fpr <= 0.05  # 經驗限 α=0.01，容忍餘裕
    shifted = X[:10] + 6.0
    res_s = score_batches(m, shifted)
    hits = sum(b["anomaly"] for b in res_s["batches"])
    assert hits >= 9


def test_highdim_projection_engages_on_wide_small_n():
    # WHY（must-fix #7）：n=30 < p=80 → 必須預投影；限值/分數皆有限，RBC 誠實 None。
    X, y = _xstar(30, 80, seed=4)
    m = fit_batch_model(X, y)
    assert m.reduced_ is True
    res = score_batches(m, X)
    s = res["summary"]
    assert s["reduced"] is True
    assert np.isfinite(s["t2_lim"]) and np.isfinite(s["spe_lim"]) and s["t2_lim"] > 0
    for b in res["batches"]:
        assert np.isfinite(b["t2"]) and np.isfinite(b["spe"])
        assert b["rbc_top"] is None  # 降維空間不歸因（不指錯參數）


def test_rbc_names_offending_param_in_full_space():
    # WHY（第 9 關下鑽「哪個參數」）：全空間時 RBC top 必須命中被注入偏移的參數欄族。
    cols = ["a__mean", "a__std", "a__min", "a__max", "b__mean", "b__std", "b__min", "b__max"]
    X, y = _xstar(80, 8, seed=5)
    m = fit_batch_model(X, y, columns=cols)
    q = X[:6].copy()
    q[:, :4] += 6.0  # 只偏移參數 a 的統計欄
    res = score_batches(m, q)
    tops = [b["rbc_top"] for b in res["batches"] if b["anomaly"]]
    assert len(tops) >= 5
    assert sum(1 for t in tops if t and t.startswith("a__")) >= 4


def test_nan_column_dropped_consistently():
    X, y = _xstar(50, 10, seed=6)
    X[3, 7] = np.nan
    m = fit_batch_model(X, y, columns=[f"c{i}" for i in range(10)])
    assert m.dropped_columns == ["c7"]
    res = score_batches(m, X)  # 同形狀輸入照樣可評（fit 時的欄遮罩自動套用）
    assert len(res["batches"]) == 50


def test_deterministic():
    X, y = _xstar(60, 15, seed=7)
    r1 = score_batches(fit_batch_model(X, y), X)
    r2 = score_batches(fit_batch_model(X, y), X)
    assert r1 == r2


# ================================================================ F2：係數縮小（Ridge）與「採用時模型種類跟著組走」（施工圖 specs/F2.md §5.1）
# 新東西（mapping.RidgeSensor、ridge_predictions、RIDGE_CONST_STD、feature_select.model_factory、fit_batch_model(make=…)）一律在
# 測試函式裡經模組取：未改的程式上紅在 AttributeError／TypeError（不是 import 錯誤）。


def test_ridge_sensor_is_least_squares_with_shrinkage_and_keeps_the_soft_sensor_interface():
    """T-F2-3 WHY（試點回報 R-30 第 1 點）：Ridge 模型會存進 model.joblib 給驗證頁與之後的即時用，算法要和第⑦關挑強度用的同一套
    （``ridge_predictions``；不然第⑦關挑到的強度不是建出來的那個模型的）；λ 要乘建模批數（建模批多寡不改變挑到的強度的意思：整份複製
    一次，係數不變）；幾乎不變的欄不能被除以接近 0 的標準差放大（係數 0、動了它預測不變）；適用範圍與下鑽讀 ``x_mean_``、``x_std_``，
    要和軟測量同一個寫法；沒量到的化驗值不用。既有測試沒有覆蓋（新類別）。"""
    from health_index.batch_avm import feature_select as fs
    from health_index.batch_avm import mapping as mp
    rng = np.random.default_rng(1)
    X = rng.normal(size=(80, 6)) * np.array([1, 2, 3, 4, 5, 6]) + 10
    y = X @ np.array([0.5, -0.2, 0.1, 0.0, 0.3, 0.05]) + rng.normal(size=80)
    Xn = np.random.default_rng(2).normal(size=(20, 6)) * np.array([1, 2, 3, 4, 5, 6]) + 10
    # (a) 強度幾乎是 0：就是含截距的最小平方（標準化後）
    Z = (X - X.mean(0)) / (X.std(0) + 1e-9)
    A = np.c_[np.ones(80), Z]
    ols = A @ np.linalg.lstsq(A, y, rcond=None)[0]
    assert np.abs(mp.RidgeSensor(1e-9).fit(X, y).predict(X) - ols).max() < 1e-6          # 量到 3.5e−9
    # (b) 縮得很多：接近每一批都猜平均
    assert mp.RidgeSensor(1e3).fit(X, y).predict(X).std() / y.std() < 0.01               # 量到 0.0009
    # (c) λ＝強度 × 建模批數：整份複製一次，係數不變（強度 0.1；λ 不乘批數的變異差 8.7e−4）
    c1 = mp.RidgeSensor(0.1).fit(X, y).coef_
    c2 = mp.RidgeSensor(0.1).fit(np.r_[X, X], np.r_[y, y]).coef_
    assert np.abs(c1 - c2).max() < 1e-9, np.abs(c1 - c2).max()                           # 量到 8.9e−16
    # (d) 幾乎不變的欄：係數 0、動了它預測不變（不擋的變異動 1.3e6）
    X2 = X.copy()
    X2[:, 2] = 7.0 + 1e-12 * np.random.default_rng(5).normal(size=80)
    m = mp.RidgeSensor(0.1).fit(X2, y)
    assert m.coef_[2] == 0.0
    X3 = X2.copy()
    X3[:5, 2] = 8.0
    assert np.abs(m.predict(X3) - m.predict(X2)).max() < 1e-9
    # (e) 和軟測量同介面的部分
    m = mp.RidgeSensor(0.1).fit(X, y)
    np.testing.assert_array_equal(m.x_mean_, X.mean(0))
    np.testing.assert_array_equal(m.x_std_, X.std(0) + 1e-9)
    assert m.method == 'ridge' and m.penalty == 0.1
    # (f) 沒量到的化驗值不用；有限的不到 2 筆時白話 ValueError
    yh = y.copy()
    yh[[3, 7]] = np.nan
    keep = np.setdiff1d(np.arange(80), [3, 7])
    with_nan = mp.RidgeSensor(0.1).fit(X, yh).predict(Xn)
    assert np.abs(with_nan - mp.RidgeSensor(0.1).fit(X[keep], y[keep]).predict(Xn)).max() < 1e-12
    with pytest.raises(ValueError):
        mp.RidgeSensor(0.1).fit(X[:3], np.array([1.0, np.nan, np.nan]))
    # (g) 第⑦關挑強度用的 ridge_predictions 和建出來的模型同一套式子
    for g in (0.001, 0.1, 10.0):
        a = mp.ridge_predictions(X, y, Xn, [g])[0]
        b = mp.RidgeSensor(g).fit(X, y).predict(Xn)
        assert np.abs(a - b).max() < 1e-9, g                                             # 量到 ≤ 1.8e−15
    # (h) 「幾乎不變」的門檻和前處理同一個
    assert mp.RIDGE_CONST_STD == fs.NEAR_CONSTANT_STD


def test_fit_batch_model_builds_the_model_it_is_given_and_keeps_the_size_rule_otherwise():
    """T-F2-4 WHY（試點回報 R-30 第 1 點：「採用時模型種類跟著組走」）：建出來的點預測與可信範圍（CV+ 每一折）都要是採用的那一種，
    下游（適用範圍、下鑽、殘差監控、存檔）照樣能用；不給時一點都不能變（照建模用的批數與指標數選 PLS 或 GPR）。只看點預測的測試，在
    可信範圍仍用大小規則的模型時也會綠。既有測試沒有覆蓋（新參數）。"""
    import io

    import joblib

    from health_index.batch_avm import feature_select as fs
    from health_index.batch_avm import mapping as mp
    from health_index.batch_avm.attribution import y_event_attribution
    from health_index.batch_avm.residual import fit_residual_monitor
    from health_index.detectors.soft_sensor import PLSSoftSensor
    rng = np.random.default_rng(0)
    X = rng.normal(size=(60, 8)) * np.arange(1, 9) + 5
    y = X[:, 0] * 0.8 - 0.3 * X[:, 3] + rng.normal(scale=0.5, size=60)
    cols = [f'P{j:02d}__mean' for j in range(8)]                                         # 照大小規則會是 GPR
    # (a) 成分迴歸：點預測與 CV+ 每一折都是 2 個成分的 PLS；適用範圍在成分上看（秩 8＝指標數、3 × 9 ÷ 60 ≤ 1）
    mpls = fit_batch_model(X, y, columns=cols, cv_fold_mode='time_block', make=fs.model_factory({'kind': 'pls', 'value': 2}))
    assert mpls.mapping_kind == 'pls' and mpls.ss_.n_components_ == 2
    assert mpls.cv_.models_ and all(isinstance(e, PLSSoftSensor) and e.n_components_ == 2 for e in mpls.cv_.models_)
    assert mpls.ad_.space_ == 'both'
    # (b) 係數縮小：點預測與 CV+ 每一折都是 RidgeSensor；下游照用
    mr = fit_batch_model(X, y, columns=cols, cv_fold_mode='time_block', make=fs.model_factory({'kind': 'ridge', 'value': 0.1}))
    assert mr.mapping_kind == 'ridge' and isinstance(mr.ss_, mp.RidgeSensor)
    assert mr.cv_.models_ and all(isinstance(e, mp.RidgeSensor) for e in mr.cv_.models_)
    assert mr.ad_.space_ == 'features'
    sr = score_batches(mr, X)
    assert all(np.isfinite(b['yhat']) and b['band_lo'] is not None for b in sr['batches'])
    assert np.isfinite(y_event_attribution(mr, X[0])['delta_yhat'])
    fit_residual_monitor(mr, X, y)
    # (c) 存讀一次（model.joblib 靠類別名與模組路徑讀回），預測逐位相同
    for m in (mpls, mr):
        buf = io.BytesIO()
        joblib.dump(m, buf)
        buf.seek(0)
        back = joblib.load(buf)
        assert [b['yhat'] for b in score_batches(back, X)['batches']] == [b['yhat'] for b in score_batches(m, X)['batches']]
    # (d) 不給 make：照大小規則（6～8 個指標 → GPR），和給 make=None 逐位相同
    m0 = fit_batch_model(X, y, columns=cols, cv_fold_mode='time_block')
    m1 = fit_batch_model(X, y, columns=cols, cv_fold_mode='time_block', make=None)
    assert m0.mapping_kind == 'gpr' and m1.mapping_kind == 'gpr'
    b0, b1 = score_batches(m0, X)['batches'], score_batches(m1, X)['batches']
    assert [(b['yhat'], b['band_lo'], b['band_hi']) for b in b0] == [(b['yhat'], b['band_lo'], b['band_hi']) for b in b1]
