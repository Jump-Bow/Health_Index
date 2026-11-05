"""殘差 Y 漂移監控 WHY 測試（Rule 9，設計 §7/§10-4；G2 偵測線）。

marquee WHY——殘差 e=y−ŷ 的獨特價值＝**分離兩種情境**（G1 做不到）：
- 「製程移動、映射完好」：X 與 y 一起移（y 仍跟著 X）→ raw-Y 監控（G1）會響，**殘差必須安靜**
  ——此時該查製程，不是模型/量測關係。
- 「X→Y 關係斷裂」：X 分佈沒變、y 卻逐漸偏離 ŷ → **殘差必須響**（G2：接歸因查哪個 X）。
護欄：null 用 CV+ **out-of-fold 有號殘差**（in-sample null 偏窄→誤報，誠實分級 null_kind）；
**不對殘差差分**（Kaneko&Funatsu TD 會把漂移抵消——差分正是本監控的反面）；未量測≠正常。
"""

import numpy as np
import pytest

from health_index.batch_avm.mapping import fit_batch_model
from health_index.batch_avm.residual import fit_residual_monitor, score_residuals
from health_index.y_history import YHistoryMonitor

_COLS = [f"p{i}" for i in range(6)]


def _golden(n=80, seed=0):
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, 6))
    y = 3.0 * X[:, 0] + 0.1 * rng.normal(size=n)
    return X, y


def test_mapping_break_alarms_residual():
    Xg, yg = _golden()
    m = fit_batch_model(Xg, yg, columns=_COLS)
    rm = fit_residual_monitor(m, Xg, yg)
    rng = np.random.default_rng(1)
    Xq = rng.normal(size=(120, 6))                        # X 分佈沒變
    creep = np.linspace(0.0, 0.8, 120)                    # y 逐漸偏離映射（8×σe）
    yq = 3.0 * Xq[:, 0] + 0.1 * rng.normal(size=120) + creep
    res = score_residuals(rm, m, Xq, yq)
    assert res["summary"]["alarm"] is True
    assert res["channel"] == "residual(G2)"


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "已知限制（P2-B1，兩件照實寫）：(1) 殘差監控本身在這個夾具的誤報率約 3 成——沒有任何移動時 40 個種子有 8～14 個會響"
    "（三組種子）；(2) P2-B1 的域閘只排除真的超出範圍的批，製程移動時多判斷了 x0 偏遠的批，GPR 在那裡有很小的系統偏差"
    "（被判斷批的殘差平均隨 x0 上升），殘差監控因此多響一點（x0 +2：三組各 40 個種子，P2-B1 的閘比 AF6 的閘多響 0～4 個；"
    "這組種子量到 88 批、在第 81 批響；sims\\check_q5_v21.json、check_q5_guard_v21.json）。WHY 不變：製程移動、關係沒變時"
    "殘差監控不該響；誤報率與對製程移動的反應修好時，這條要改回一般測試（strict 會逼人改）。守門在 T-D36。"))
def test_process_move_with_intact_mapping_stays_quiet_but_g1_fires():
    # 分離性：X 整體移 +2（製程移動），y 完全跟著映射 → 殘差安靜；raw-Y（G1 視角）則會響。
    # 期望值改變（P2-B1，施工圖 §6 第 6 條、§1.5 Q5）：域閘改讀 BatchAvmModel.domain()（只算有效的檢查、T² 用留出界限）後，這組種子
    # 的殘差監控會響，標 xfail（理由見上）。G1 那一句移到 T-D36 (a)（這條在第一個斷言就失敗，後面的斷言不會跑）；raises=AssertionError：
    # 其他種類的錯（例如程式丟例外）不會被 xfail 吞掉。
    Xg, yg = _golden(seed=2)
    m = fit_batch_model(Xg, yg, columns=_COLS)
    rm = fit_residual_monitor(m, Xg, yg)
    rng = np.random.default_rng(3)
    Xq = rng.normal(size=(100, 6))
    Xq[:, 0] += 2.0                                       # 製程移動
    yq = 3.0 * Xq[:, 0] + 0.1 * rng.normal(size=100)      # 映射完好
    res = score_residuals(rm, m, Xq, yq)
    assert res["summary"]["alarm"] is False               # 殘差安靜＝關係沒斷


def test_process_move_keeps_residuals_unbiased_and_only_g1_tracks_it():
    """T-D36 WHY（P2-B1 施工圖 §1.5 Q5，主代理 2026-11-05 擇定 (ii)；審查 B 第 2 輪建議修 1、審查 A 第 2、3 輪）：殘差監控存在的理由
    是分得出「製程移動、關係沒變」（化驗值監控 G1 響、殘差監控 G2 不該響）和「關係改變」。既有那條改成 xfail 之後，殘差監控整個壞成
    對製程移動敏感（每次都響）時要有測試會紅；那一組種子上殘差沒有系統偏差（WHY 的機制，雙邊：大的負偏差也要擋）。(b) 不守「域閘
    放寬的小副作用」本身——P2-B1 的閘和 AF6 的閘差 0～4 個種子，在 40 個種子的抽樣誤差裡，計數守門守的是種子的運氣；閘本身有沒有作用
    由 T-D9、T-D27 (c) 守。餘裕：原型 15/40 對門檻 30。和既有那條不重複：那條斷言「這組種子殘差監控不響」，本條斷言殘差沒有偏差、
    G1 響、G2 對移動的反應遠小於 G1。"""
    Xg, yg = _golden(seed=2)                                                  # (a) 原本那組種子（照既有那條，釘住同一個 WHY）
    m = fit_batch_model(Xg, yg, columns=_COLS)
    rm = fit_residual_monitor(m, Xg, yg)
    rng = np.random.default_rng(3)
    Xq = rng.normal(size=(100, 6))
    Xq[:, 0] += 2.0
    yq = 3.0 * Xq[:, 0] + 0.1 * rng.normal(size=100)
    res = score_residuals(rm, m, Xq, yq)
    judged = np.array([not p["off_domain"] for p in res["points"]], dtype=bool)
    e = yq - np.asarray(m.ss_.predict(m._kept(Xq)), dtype=float).ravel()
    assert judged.sum() > 0
    assert abs(float(e[judged].mean())) <= 3 * 0.1 / np.sqrt(int(judged.sum())), (float(e[judged].mean()), int(judged.sum()))
    assert YHistoryMonitor().fit(yg).score(yq)["summary"]["alarm"] is True   # 化驗值監控：製程確實移了
    g2 = g1 = 0
    for s in range(82000, 82040):                                             # (b)(c) 40 個種子、x0 +2
        Xg, yg = _golden(seed=s)
        m = fit_batch_model(Xg, yg, columns=_COLS)
        rm = fit_residual_monitor(m, Xg, yg)
        rq = np.random.default_rng(s + 100)
        Xq = rq.normal(size=(100, 6))
        Xq[:, 0] += 2.0
        yq = 3.0 * Xq[:, 0] + 0.1 * rq.normal(size=100)
        g2 += int(bool(score_residuals(rm, m, Xq, yq)["summary"]["alarm"]))
        g1 += int(bool(YHistoryMonitor().fit(yg).score(yq)["summary"]["alarm"]))
    assert g1 == 40, g1
    assert g2 <= 30, g2


def test_null_kind_prefers_cv_out_of_fold():
    Xg, yg = _golden()
    m = fit_batch_model(Xg, yg, columns=_COLS)            # n=80 ≥ cv_plus_min_obs → CV+ 可用
    rm = fit_residual_monitor(m, Xg, yg)
    assert rm.null_kind == "cv_oof"                       # out-of-fold 有號殘差（誠實 null）


def test_unmeasured_positions_preserved():
    Xg, yg = _golden(seed=4)
    m = fit_batch_model(Xg, yg, columns=_COLS)
    rm = fit_residual_monitor(m, Xg, yg)
    rng = np.random.default_rng(5)
    Xq = rng.normal(size=(30, 6))
    yq = 3.0 * Xq[:, 0] + 0.1 * rng.normal(size=30)
    yq[::3] = np.nan                                      # 每三批一筆未量測
    res = score_residuals(rm, m, Xq, yq)
    pts = res["points"]
    assert len(pts) == 30
    assert pts[0]["y"] is None and pts[1]["y"] is not None  # 位置保留、未量測不評


def test_fail_loud_when_golden_y_insufficient():
    rng = np.random.default_rng(6)
    X = rng.normal(size=(30, 6))
    y = 3.0 * X[:, 0] + 0.1 * rng.normal(size=30)
    y[10:] = np.nan                                       # 有限 y 僅 10 筆 < g1_min_golden
    m = fit_batch_model(X, y, columns=_COLS)
    with pytest.raises(ValueError, match="歷史"):
        fit_residual_monitor(m, X, y)


def _predictable_with_break(seed, n_tr=228, n_va=57, p=12, rho=0.3, noise=0.3):
    """批層級「可預測」＋「X→Y 斷裂」（設計 §4.1；tests/lab_fixtures.py 是 AF2 才做，這裡只到批層級）。

    X* 12 欄、批與批之間 AR(1)（ρ=0.3）；y＝前 3 欄的線性組合＋雜訊（化驗值前後幾乎不相關）；
    斷裂版：驗證期的 y 改成和另 3 欄有關（X 本身不變）。228／57 批≈300 天扣缺日後的前 8 成／後 2 成。
    用 12 欄而不是 30 欄：GPR 在 30 欄時常配不好這個線性關係（AF1 實作時試 8 個種子，一半以上的
    out-of-fold 殘差標準差是雜訊的 2～5 倍），斷裂會被模型本身的誤差蓋掉——那不是 G2 基準的問題，
    這裡要隔離的是基準本身。
    """
    rng = np.random.default_rng(seed)
    n = n_tr + n_va
    e = rng.normal(size=(n, p))
    X = np.empty((n, p))
    X[0] = e[0]
    for t in range(1, n):
        X[t] = rho * X[t - 1] + np.sqrt(1 - rho * rho) * e[t]
    beta = np.array([1.0, -0.8, 0.6])
    y = X[:, :3] @ beta + noise * rng.normal(size=n)
    y_break = X[n_tr:, 3:6] @ beta + noise * rng.normal(size=n_va)
    return X[:n_tr], y[:n_tr], X[n_tr:], y[n_tr:], y_break


@pytest.mark.parametrize("seed", range(5))
def test_time_block_g2_baseline_still_catches_real_break_and_stays_quiet_on_clean(seed):
    # WHY（設計 §2.7、§4.2；審查 A S12）：新流程 G2（X→Y 關係有沒有變）的基準＝依時間分塊 CV+ 的
    # out-of-fold 殘差。時間相依時它比交錯折寬（AF1 關卡第 3 步實測帶寬 1.4～1.7 倍），所以誤報變少；
    # 但寬到真的斷裂也抓不到，G2 就沒用了。同一個夾具、5 個種子：乾淨的驗證期不報，關係斷裂的驗證期要報。
    # 「部分斷裂」（原關係還在、另外多了 3 個參數的一半影響）是 AF1 變異測試後加的：只有「整組換掉」時，
    # 基準放大 3 倍也照樣報、測試抓不到「基準太寬」；部分斷裂在基準放大 2～3 倍時 5 個種子有 2～3 個漏報。
    Xtr, ytr, Xva, yva, y_break = _predictable_with_break(seed)
    y_partial = yva + 0.5 * (Xva[:, 3:6] @ np.array([1.0, -0.8, 0.6]))
    m = fit_batch_model(Xtr, ytr, columns=[f"p{i}" for i in range(12)], cv_fold_mode="time_block")
    rm = fit_residual_monitor(m, Xtr, ytr)
    assert m.cv_.fold_mode == "time_block" and rm.null_kind == "cv_oof"  # 基準確實是依時間分塊的 oof 殘差
    assert score_residuals(rm, m, Xva, yva)["summary"]["alarm"] is False        # 乾淨：不報
    assert score_residuals(rm, m, Xva, y_break)["summary"]["alarm"] is True     # 整組換掉：要報
    assert score_residuals(rm, m, Xva, y_partial)["summary"]["alarm"] is True   # 部分斷裂：也要報


def test_deterministic():
    Xg, yg = _golden(seed=7)
    m = fit_batch_model(Xg, yg, columns=_COLS)
    rm = fit_residual_monitor(m, Xg, yg)
    rng = np.random.default_rng(8)
    Xq = rng.normal(size=(40, 6))
    yq = 3.0 * Xq[:, 0] + 0.1 * rng.normal(size=40)
    assert score_residuals(rm, m, Xq, yq) == score_residuals(rm, m, Xq, yq)
