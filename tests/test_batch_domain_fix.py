"""P2-B1 批次分析的計算修正（施工圖 docs/handoff/specs/P2-B1.md 第 2.2 版 §5.1；P2 設計 §6.3、使用者 U9 (a)、2026-11-04 兩次 (a)）。

WHY 總述（Rule 9）：「這批是不是離開建模範圍」有兩項距離檢查——「指標之間的關係」（SPE）與「指標整體離中心多遠」（T²）。AF6 之前
兩項的界限都用建模批自己考自己（in-sample 99% 分位），新的正常批天生比建模批分散，現場規模下正常批 6 成～9 成被標出（AF6 觸發量測
S1 0.21、S3 0.26、S4 TEP 0.59；兩年例子 93%）；降維的模型 SPE 的界限是 1e-29 這種浮點雜訊，而且第 k+1～r 主成分兩項都不看；PLS
批數少時 pinv leverage 失真（留一 909 對界限 3.15）。P2-B1 把兩項的界限改成「建模批輪流留出」的值、降維時 SPE 改在原特徵空間、
T² 看保留的全部方向、PLS 的 leverage 在模型用到的成分上算（批數夠時另在全部指標上算、取聯集），並讓結果表、歸因、殘差監控讀
同一個 ``BatchAvmModel.domain()``。這個檔的測試要在「正常批不再被大量標出」的同時，守住「每支指標都在規格內的隱性多變量偏移
仍抓得到」（CLAUDE.md 成功判準 2）——**當 index 停止偵測隱性偏移時仍會通過的測試是錯的**。

夾具照施工圖 §5.0 的程式碼抄進本檔（不 import docs/、scratchpad 的腳本）；種子一律 80000～89999（T-D36 在 test_residual_monitor.py）。
新函式只在測試裡經模組屬性取（``mp._robust_limit`` 等），未改的程式上每條各自紅在「沒有這個屬性」或預期的數字，不是 import 錯誤。
既有測試沒有覆蓋的點寫在每條的 docstring；去重對照見施工圖 §5.2。
"""
import io
import time

import joblib
import numpy as np
import pytest

from frontend import batch_wizard as bw
from health_index.batch_avm import applicability as ap
from health_index.batch_avm import mapping as mp
from health_index.batch_avm import recipe as rc
from health_index.batch_avm.attribution import domain_exit_attribution, y_event_attribution
from health_index.batch_avm.mapping import fit_batch_model, score_batches
from health_index.batch_avm.residual import fit_residual_monitor, score_residuals
from health_index.config import DEFAULT, Config
from health_index.detectors.mspc import MSPCModel
from health_index.validation.time_folds import time_block_folds

COEF = np.array([1.0, 0.8, 0.6])


# ---------- 夾具（施工圖 §5.0，原樣照抄） ----------

def _hetero(n, seed, p=44):
    r = np.random.default_rng(seed)
    L = np.random.default_rng(99).normal(size=(4, p))
    w = np.random.default_rng(98).normal(size=4)
    Z = r.normal(size=(n, 4))
    X = Z @ L + np.geomspace(0.003, 1.0, p) * r.normal(size=(n, p))
    return X, Z @ w + 0.2 * r.normal(size=n)


def _cols(p):
    return [f"p{j // 2}__{'mean' if j % 2 == 0 else 'std'}" for j in range(p)]


def _mirror(X, mu):
    """隱性偏移：前 4 欄對建模批平均鏡射 x' = 2μ − x（每支指標的邊際分布不變、和其他指標的關係反轉）。"""
    Xc = np.array(X, dtype=float).copy()
    Xc[:, :4] = 2 * mu[:4] - Xc[:, :4]
    return Xc


def _mine(n, seed, p=60):        # 審查 A：5 個潛因子、稀疏負荷（約一半是 0）、雜訊標準差 U(0.1, 0.6)、平移 50
    r = np.random.default_rng(seed)
    L = np.random.default_rng(7).normal(size=(5, p)) * (np.random.default_rng(8).random(size=(5, p)) < 0.5)
    sd = np.random.default_rng(9).uniform(0.1, 0.6, size=p)
    F = r.normal(size=(n, 5))
    return F @ L + sd * r.normal(size=(n, p)) + 50.0, F @ np.array([1.0, -0.5, 0.3, 0.0, 0.0]) + 0.3 * r.normal(size=n)


def _mine_top3(p=60):            # R² 最高的 3 支與負荷（和 _mine 同一組 L、sd）；p=60 時是 [43, 38, 58]
    L = np.random.default_rng(7).normal(size=(5, p)) * (np.random.default_rng(8).random(size=(5, p)) < 0.5)
    sd = np.random.default_rng(9).uniform(0.1, 0.6, size=p)
    share = (L ** 2).sum(0) / ((L ** 2).sum(0) + sd ** 2)
    return [int(j) for j in np.argsort(-share)[:3]], L


def _decouple(Xt, mu, sd, idx, seed):   # T-D28 的「拆開」；依 idx 的順序每欄抽一次
    r = np.random.default_rng(seed)
    Xc = Xt.copy()
    for j in idx:
        Xc[:, j] = mu[j] + sd[j] * r.normal(size=len(Xt))
    return Xc


def _ar_batches(n, seed, p=120, phi=0.66):   # T-D35，每個指標各自 AR(1)
    r = np.random.default_rng(seed)
    e = r.normal(size=(n, p)) * np.sqrt(1 - phi ** 2)
    X = np.empty((n, p))
    X[0] = r.normal(size=p)
    for t in range(1, n):
        X[t] = phi * X[t - 1] + e[t]
    return X, X[:, :3] @ np.array([1.0, 0.8, 0.6]) + r.normal(scale=0.7, size=n)


def _dup(n, r):                  # T-D32（審查 A rA\check_dup.py）；a 記了兩次（完全重複）
    a = r.normal(size=n)
    b = r.normal(size=n)
    c = r.normal(size=n)
    return np.c_[a, a.copy(), b, c], a + 0.5 * b + 0.3 * r.normal(size=n)


def _xstar(n, p, seed=0):
    """tests/test_batch_mapping.py::_xstar 的式子（潛因子共線 X* + 線性 y），照抄。"""
    rng = np.random.default_rng(seed)
    Z = rng.normal(size=(n, 3))
    L = rng.normal(size=(3, p))
    X = Z @ L + 0.1 * rng.normal(size=(n, p))
    y = Z @ rng.normal(size=3) + 0.05 * rng.normal(size=n)
    return X, y


def _s1(seed, n=300, p=30):
    """AF6 觸發量測 S1 的式子（每批獨立 X ~ N(0, 1)；y＝前 3 欄的線性組合＋N(0, 0.7)；亂數順序同 p2b1_trigger_probe._exchangeable）。"""
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, p))
    return X, X[:, :3] @ COEF + rng.normal(scale=0.7, size=n)


def _with_outliers(Xg, outliers):
    """在建模批注入離群：(列, 欄, k) → 那一格加 k ×（那一欄的標準差，ddof 1）。"""
    Xo = np.array(Xg, dtype=float).copy()
    for row, col, k in outliers:
        Xo[row, col] += k * Xo[:, col].std(ddof=1)
    return Xo


def _need_confirm(b) -> bool:
    """「需確認」＝anomaly 或 g3_ad_alarm（簡易設定與 v1 報告的定義，施工圖 §5.0）。"""
    return bool(b["anomaly"] or b["g3_ad_alarm"])


def _own_heldout_reduced(Xk, r, folds):
    """測試自己照施工圖 §3.2 第 3 點重算降維模型的留出值（每折重算平均、標準差〔ddof 0、+1e-9〕與 SVD）。"""
    n = len(Xk)
    spe, t2 = np.empty(n), np.empty(n)
    for f in np.unique(folds):
        te = folds == f
        tr = ~te
        nf = int(tr.sum())
        mu = Xk[tr].mean(axis=0)
        sd = Xk[tr].std(axis=0) + 1e-9
        _, sv, vt = np.linalg.svd((Xk[tr] - mu) / sd, full_matrices=False)
        rf = min(r, nf - 1)
        V = vt[:rf].T
        var = np.clip(sv[:rf] ** 2 / (nf - 1), 1e-12, None)
        xs = (Xk[te] - mu) / sd
        z = xs @ V
        spe[te] = ((xs - z @ V.T) ** 2).sum(axis=1)
        t2[te] = ((z ** 2) / var).sum(axis=1)
    return spe, t2


def _own_heldout_unreduced(Xk, k, folds, *, refit_k=None):
    """測試自己照 MSPCModel.fit 的式子重算沒降維的留出值；k 固定（refit_k 給 config 時改成每折重選 k，只供對照）。"""
    n = len(Xk)
    spe, t2 = np.empty(n), np.empty(n)
    for f in np.unique(folds):
        te = folds == f
        tr = ~te
        mu = Xk[tr].mean(axis=0)
        sd = Xk[tr].std(axis=0) + 1e-9
        Xs = (Xk[tr] - mu) / sd
        w, v = np.linalg.eigh(np.atleast_2d(np.cov(Xs, rowvar=False)))
        order = np.argsort(w)[::-1]
        lam = np.clip(w[order], 1e-12, None)
        kk = k
        if refit_k is not None:
            kk = int(MSPCModel(refit_k).fit(Xk[tr]).k_)
        Pk = v[:, order][:, :kk]
        xs = (Xk[te] - mu) / sd
        t = xs @ Pk
        spe[te] = ((xs - t @ Pk.T) ** 2).sum(axis=1)
        t2[te] = ((t ** 2) / lam[:kk]).sum(axis=1)
    return spe, t2


def _info_wo_settings(info):
    return {k: v for k, v in info.items() if k != "settings"}


def _lim_kw():
    return dict(alpha=DEFAULT.mspc_alpha, median_ratio=20.0, warn_gap=3.0)


# ---------- 畫面字的工具（照 tests/test_batch_wizard_lab.py 的寫法） ----------

def _walk(node):
    from dash.development.base_component import Component
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, "children", None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _text(node):
    if isinstance(node, str):
        return node
    return " ".join(str(c.children) for c in _walk(node) if isinstance(getattr(c, "children", None), str))


def _view_res(m, Xq):
    """validation_view／validation_record 讀的鍵（照 validate_lab_model 的結果；summary 與每批來自真的 score_batches，其餘固定）。"""
    out = score_batches(m, Xq)
    s, batches = out["summary"], out["batches"]
    n = len(batches)
    flags = [bw.process_flags(b, s) for b in batches]
    x_out = [bool(f["any"]) for f in flags]
    local = [f"2025-03-{i + 2:02d} 04:00" for i in range(n)]
    ids = [f"純度@2025-03-{i + 1:02d}T20:00:00+00:00#0" for i in range(n)]
    ad = s.get("applicability") or {}
    spe_valid, lev_valid = not bw.limit_is_zero(s.get("spe_lim")), bool(ad.get("leverage_informative"))
    counted = ["t2"] + (["spe"] if spe_valid else []) + (["leverage"] if lev_valid else [])
    k = int(sum(x_out))
    rr = {"rmse": 0.3, "r2": 0.9, "n": n}
    verdict = {"status": "skill", "show_prediction": True, "do_g2": False, "beats_last": True, "beats_mean": True,
               "few": False, "margin": 0.1, "min_r2": 0.5, "valid_min": 10, "valid_few": 20, "n_valid": n}
    res = {**out, "kind": "lab_validation", "sample_ids": ids, "sample_local": local, "y": [50.0] * n, "x_out": x_out,
           "y_out": [False] * n, "flags": flags,
           "holdout": {"model": rr, "last_value": {"rmse": 1.0, "r2": -0.4, "n": n},
                       "mean": {"rmse": 1.5, "r2": -2.0, "n": n}, "n_train": int(m.n_golden_), "n_valid": n,
                       "verdict": verdict},
           "coverage": {"available": False, "reason": "few"}, "g1": {"n_flagged": 0, "alarm": False},
           "y_monitor": {"residual": {"skipped": "not_mean"}, "g1": {"n_flagged": 0}},
           "valid_flagged": {"n": k, "n_valid": n, "frac": k / n, "ids": [i for i, f in zip(ids, x_out) if f],
                             "local": [t for t, f in zip(local, x_out) if f], "warn": True, "warn_frac": 0.2,
                             "counted": counted, "invalid": [c for c in ("t2", "spe", "leverage") if c not in counted],
                             "raw": {"t2": int(sum(bool(b["t2_over"]) for b in batches)),
                                     "spe": int(sum(bool(b["spe_over"]) for b in batches)),
                                     "leverage": int(sum(bw.lev_over(b, ad) for b in batches))},
                             "leverage_informative": ad.get("leverage_informative"), "lev_limit": ad.get("lev_limit"),
                             "spe_space": s.get("spe_space"), "spe_reason": s.get("spe_reason"),
                             "t2_space": s.get("t2_space"), "lev_space": ad.get("leverage_space"),
                             "lev_limit_full": ad.get("lev_limit_full")},
           "manual_excluded": {"box": [], "gold": [], "n": 0, "side": n, "frac": 0.0},
           "unused_after_modeling": {"m": 0, "end_local": None},
           "interleaved": {"available": False, "folds": None, "time_r2": None, "interleaved_r2": None, "gap_warn": False},
           "skipped_nonfinite": [], "skipped_local": [], "valid_only_all": False, "fingerprint": "f" * 64,
           "fingerprint_parts": {"split": "s", "gold": ids, "stats": ["mean"], "features": ["x"]},
           "log_key": ["tep_tp", "M0", "Y"], "validated_at": "2026-11-05T00:00:00+00:00", "unit": "%",
           "n_train": int(m.n_golden_),
           "model_info": {"mapping_kind": m.mapping_kind, "cv_fold_mode": m.cv_fold_mode_, "cv_folds": None,
                          "reduced": bool(m.reduced_), "n_features": len(m.kept_idx_), "alpha": 0.1,
                          "algorithm": getattr(m, "algorithm_", "batch-avm-v1")}}
    entry = {"id": "0" * 32, "at": "2026-11-05T00:00:00+00:00", "by": "王小明", "fingerprint": "f" * 64,
             "parts": res["fingerprint_parts"], "status": "skill", "n_valid": n, "min_r2": 0.5, "model": rr,
             "last_value": res["holdout"]["last_value"], "mean": res["holdout"]["mean"]}
    return res, bw.validation_record(res, bw.validation_history([entry], entry["id"]))


# ---------- §5.1 新測試 ----------

def test_normal_batches_mostly_pass_while_covert_relation_change_is_caught():
    """T-D1 WHY（P2 設計 T-D1；CLAUDE.md 成功判準 1、2）：指標彼此相關、建模批只有 20 批（降維 r=8）時，AF6 之前的 SPE 界限是
    1e-29 的雜訊、T² 的界限是自考自，正常的新批 5 成以上「需確認」（現況 817/1000），現場會被誤報淹沒；但界限一放寬，最容易一起
    放掉的就是隱性偏移（前 4 欄鏡射：每支指標都在建模批 ±3σ 內，只有關係反轉）。兩件必須同時成立；T² 改回自考自時正常批會回到
    358（M-B49）。既有 test_batch_mapping.py 只測 n=30 降維時限值有限、不測正常批的誤報與隱性偏移。"""
    normal = covert = within3 = within3_hit = 0
    for s in range(80000, 80005):
        Xg, yg = _hetero(20, s)
        mu, sd = Xg.mean(axis=0), Xg.std(axis=0, ddof=1)
        m = fit_batch_model(Xg, yg, columns=_cols(44))
        assert m.reduced_                                                    # 前提：降維
        Xn, _ = _hetero(200, s + 100)
        Xt, _ = _hetero(100, s + 300)
        Xc = _mirror(Xt, mu)
        w3 = (np.abs((Xc - mu) / sd) <= 3).all(axis=1)
        normal += sum(_need_confirm(b) for b in score_batches(m, Xn)["batches"])
        hit = np.array([_need_confirm(b) for b in score_batches(m, Xc)["batches"]])
        covert += int(hit.sum())
        within3 += int(w3.sum())
        within3_hit += int((hit & w3).sum())
    assert within3 >= 400, within3                                           # 前提：隱性批幾乎都在 ±3σ 內
    assert normal <= 250, normal
    assert covert >= 425, covert


def test_relation_check_never_uses_floating_point_noise():
    """T-D2 WHY（P2 設計 T-D2）：殘差空間是空的（主成分全保留）、只剩浮點雜訊（資料剛好 3 個方向）、或批不夠留出時，「指標之間的
    關係」沒有東西可以比，不能拿 1e-29 的界限判「關係走樣」（現況 n=60、p=2 時 1000 批正常批被雜訊標出 22 批）；批不夠時 T² 照舊
    用建模批自己的界限，而且要明講。既有 test_batch_review_ui.py::test_zero_spe_limit_is_recognised… 只測畫面把 1e-29 當 0，不測
    後端不再拿它判。"""
    over = 0
    models = []
    for s in range(80600, 80605):                                            # (a) 沒降維、k=p
        rng = np.random.default_rng(s)
        X = rng.normal(size=(60, 2))
        m = fit_batch_model(X, X[:, 0] + 0.1 * rng.normal(size=60))
        out = score_batches(m, rng.normal(size=(200, 2)))
        over += sum(bool(b["spe_over"]) for b in out["batches"])
        models.append((m, out))
    assert over == 0, over
    for m, out in models:
        assert not m.reduced_ and m.mspc_.k_ == 2                            # 前提
        assert (m.spe_space_, m.spe_reason_, m.t2_space_) == ("none", "full", "mspc_heldout")
        s = out["summary"]
        assert s["spe_lim"] == float("inf") and s["spe_note"]
        assert all(np.isnan(b["spe"]) and b["spe_available"] is False for b in out["batches"])
    rng = np.random.default_rng(80601)                                       # (b) 降維、資料剛好 3 個方向
    F = rng.normal(size=(20, 3))
    L = rng.normal(size=(3, 44))
    m = fit_batch_model(F @ L, F @ rng.normal(size=3))
    assert m.reduced_                                                        # 前提
    assert (m.spe_space_, m.spe_reason_, m.t2_space_) == ("none", "no_residual", "pca_r")
    assert not any(b["spe_over"] for b in score_batches(m, rng.normal(size=(50, 3)) @ L)["batches"])
    rng = np.random.default_rng(80602)                                       # (c) 沒降維、k < p、建模批 < 5
    a = rng.normal(size=4)
    X = np.c_[a, a + 0.05 * rng.normal(size=4)]
    m = fit_batch_model(X, a + 0.1 * rng.normal(size=4))
    assert not m.reduced_ and m.mspc_.k_ < 2                                 # 前提
    assert (m.spe_space_, m.spe_reason_) == ("none", "too_few")
    assert (m.t2_space_, m.t2_reason_) == ("mspc", "too_few")
    s = score_batches(m, X + 1.0)["summary"]
    assert s["t2_lim"] == m.mspc_.t2_lim_ and "少於 5 批" in s["t2_note"], s["t2_note"]


def test_reduced_model_checks_discarded_part_with_heldout_limit():
    """T-D3 WHY（P2 設計 T-D3；U9）：降維後的關係檢查要量「投影丟掉的部分」（原特徵空間），界限要用沒見過自己的批定；折要確定性
    （Rule 5：建兩次相同、測試自己照 i % K 重算得到同樣的值），而且照模型的折法（M-B55：交錯的模型不能用連續塊）。n=40 時 K=20 < n，
    抓得到「一律留一」（M-B10）。「只有關係檢查超限」的定義照審查 B 第 2 輪建議修 5（T² 沒超、也不是有效的 leverage 超限）。
    既有測試沒有覆蓋（新算法）。"""
    for n, s in ((20, 80000), (40, 80001)):
        Xg, yg = _hetero(n, s)
        m = fit_batch_model(Xg, yg, columns=_cols(44))
        assert m.reduced_ and m.cv_fold_mode_ == "interleaved"              # 前提
        assert m.spe_space_ == "xstar" and m.spe_reason_ is None
        Xn, _ = _hetero(100, s + 100)
        out = score_batches(m, Xn)
        assert all(b["spe"] > 1e-6 for b in out["batches"])
        info = m.spe_limit_info_
        assert out["summary"]["spe_lim"] == m.spe_lim_x_ == info["limit"]
        assert info["settings"]["fold_mode"] == "interleaved" and info["settings"]["folds"] == min(n, 20)
        Xk = m._kept(Xg)
        own, _t2 = _own_heldout_reduced(Xk, m.r_, np.arange(n) % min(n, 20))
        np.testing.assert_allclose(np.array(m.heldout_spe_), own, rtol=1e-10)
        assert mp._robust_limit(np.array(m.heldout_spe_), **_lim_kw()) == _info_wo_settings(info)
        assert mp._robust_limit(own, **_lim_kw())["limit"] == pytest.approx(m.spe_lim_x_, rel=1e-10)
        assert m.spe_lim_x_ >= float(mp._spe_x(m, Xk).max())                  # 留出界限不比自考自的最大值緊
        again = fit_batch_model(Xg, yg, columns=_cols(44))
        assert again.heldout_spe_ == m.heldout_spe_ and again.spe_limit_info_ == m.spe_limit_info_
    only = 0
    for s in range(80000, 80005):
        Xg, yg = _hetero(20, s)
        m = fit_batch_model(Xg, yg, columns=_cols(44))
        out = score_batches(m, _hetero(200, s + 100)[0])
        ad = out["summary"]["applicability"] or {}
        only += sum(bool(b["spe_over"] and not b["t2_over"]
                         and not (ad.get("leverage_informative") and b["leverage_over"])) for b in out["batches"])
    assert only <= 100, only


def test_pls_leverage_in_latent_space_does_not_reject_left_out_normal_batches():
    """T-D5 WHY（P2 設計 T-D5；IndPenSim 留一 909 對界限 3.15）：正常的基準批換個角度看也是正常批；批數比指標數＋1 的 3 倍少時，
    pinv 的 leverage 在變異極小的方向上被放大，留一就被判「超出經驗」＝距離算法失真（現況 5 個種子 72/100）。PLS 改在模型用到的
    成分上算、界限 3(A+1)/n。既有 test_applicability.py 只測 GPR、n=60、p=5（沒有失真）的路徑。
    (b) 修正回合 1 併入 V1 的補測試（V1 變異 MV27；施工圖 §9 第 4 點）：PLS 只用有化驗值的列建，潛在空間的 leverage 也只能用這些列——
    把沒有化驗值的列也算進去時，n 與界限 3(A+1)/n 都錯（夾具的 y 都有限時抓不到）。"""
    over = 0
    seen = []
    for s in range(80700, 80705):
        Xg, yg = _hetero(20, s)
        for i in range(20):
            keep = np.arange(20) != i
            m = fit_batch_model(Xg[keep], yg[keep], columns=_cols(44))
            out = score_batches(m, Xg[i:i + 1])
            ad = out["summary"]["applicability"]
            over += int(out["batches"][0]["leverage"] > ad["lev_limit"])
            seen.append((m, ad))
    assert over <= 20, over
    for m, ad in seen[:5]:
        assert 19 < 3 * (44 + 1) and m.mapping_kind == "pls"                 # 前提：全空間失真
        assert ad["leverage_space"] == "pls_scores"
        assert ad["lev_limit"] == pytest.approx(3 * (m.ss_.n_components_ + 1) / 19)
    rng = np.random.default_rng(80995)                                       # (b) 三分之一的列沒有化驗值
    X = rng.normal(size=(150, 40))
    y = X[:, 0] + 0.1 * rng.normal(size=150)
    y[::3] = np.nan
    m = fit_batch_model(X, y)
    assert m.mapping_kind == "pls"                                           # 前提
    a = score_batches(m, X[:2])["summary"]["applicability"]
    assert m.ad_.n_lat_ == int(np.isfinite(y).sum()) == 100
    assert a["lev_limit"] == pytest.approx(3 * (m.ss_.n_components_ + 1) / 100)


def test_pls_leverage_contributions_are_exact_and_ignore_unused_directions():
    """T-D6 WHY（P2 設計 T-D6；審查 A 建議修 1、B 必修 5）：「主要參數」是給人去查的，分解要精確（貢獻總和＝leverage − 1/n）；PLS
    沒用到的方向不再算「預測不可信」，改由關係檢查負責——斷言 spe_over 才證明是 SPE 接住、不是別的檢查剛好標出（現況 pinv 的
    leverage 在這個方向是 5.56）。(a) 經 _leverage_parts，applicability_check 用同一個函式（審查 B 必修 5：只測 check 的輸出時，
    分解改用特徵空間 pinv 的變異 M-B20 存活）。既有 test_applicability.py 只測 GPR 的全空間分解。"""
    rng = np.random.default_rng(80500)
    X = rng.normal(size=(60, 40))
    y = 3.0 * X[:, 0] + 0.1 * rng.normal(size=60)
    cols = [f"x{j}__mean" for j in range(40)]
    m = fit_batch_model(X, y, columns=cols)
    assert m.mapping_kind == "pls" and m.reduced_ and 60 < 3 * 41           # 前提
    V = m.reduce_V_
    W = np.asarray(m.ss_.pls_.x_rotations_, dtype=float)
    Q, _ = np.linalg.qr(np.c_[V, W])
    d = np.random.default_rng(80501).normal(size=40)
    d = d - Q @ (Q.T @ d)
    d /= np.linalg.norm(d)
    xq = (m.red_mean_ + m.red_std_ * (10.0 * d)).reshape(1, -1)              # (c)
    b = score_batches(m, xq)["batches"][0]
    assert b["leverage"] == pytest.approx(1.0 / 60, abs=1e-9), b["leverage"]
    assert b["leverage_over"] is False and b["spe_over"] is True
    lev, contrib = ap._leverage_parts(m.ad_, m, X, part="latent")            # (a)
    np.testing.assert_allclose(contrib.sum(axis=1), lev - 1.0 / m.ad_.n_lat_, rtol=1e-8, atol=1e-12)
    out = score_batches(m, X)
    np.testing.assert_allclose(lev, [bb["leverage"] for bb in out["batches"]], rtol=1e-12)
    j = int(np.argmax(np.abs(W[:, 0])))                                      # (b) PLS 權重最大的指標
    q = X.mean(axis=0).copy()
    q[j] += 8.0
    top = ap.applicability_check(m.ad_, m, q.reshape(1, -1))["per_batch"][0]
    assert top["g3_alarm"] and top["top_param"] == f"x{j}", (top, j)


def test_rank_deficient_gpr_says_leverage_not_applicable():
    """T-D8 WHY（P2 設計 T-D8）：GPR 的批數少於指標數＋2 時，pinv 的 leverage 算不出有意義的值；算不出來要明講「不適用」，不能
    顯示失真的值（批數少時被當成「超出經驗」）。G3 只剩「預測值有沒有超出範圍」。既有測試沒有覆蓋（只測滿秩的 GPR）。"""
    rng = np.random.default_rng(80800)
    X = rng.normal(size=(8, 12))
    m = fit_batch_model(X, X[:, 0] + 0.1 * rng.normal(size=8), config=Config(soft_sensor_pls_min_features=100))
    out = score_batches(m, rng.normal(size=(20, 12)))
    assert all(b["leverage"] is None for b in out["batches"])
    assert m.mapping_kind == "gpr"                                           # 前提
    assert all(b["g3_ad_top"] is None for b in out["batches"])
    s = out["summary"]["applicability"]
    assert s["leverage_space"] == "none" and s["leverage_informative"] is False and s["lev_limit"] is None
    assert s["note"]
    assert all(b["g3_ad_alarm"] == (not b["yhat_in_range"]) for b in out["batches"])


def test_domain_gates_agree():
    """T-D9 WHY（P2 設計 T-D9；審查 B 建議修 3）：同一批在結果表、G2 歸因的可信度閘、殘差監控的域閘、G3 歸因裡「是否離開建模範圍」
    必須一致；歸因的 anomaly 不含 leverage 時，結果表說超出範圍、歸因卻說域內（M-B62）。(a) 在現況就成立（守 M-B14、M-B15）；
    (b) 在現況是紅的。既有 test_attribution.py 各自測歸因，不比對四處的判法。
    修正回合 1 併入 V1 的補測試：(c) 批數少、leverage 的界限大於 1（這項檢查無效）時，leverage_over 照樣會亮，但它不能算進任何一處
    （結果表、第⑧關的旗標、殘差監控的域閘）——算進去時卡 2 與卡 3 在小模型上又對不起來（V1 變異 MV1）。(d) 建模時有一欄被丟掉
    （非有限值），domain() 收全部欄、自己套 _kept（施工圖 §9 第 8 點）；呼叫端先套 _kept 再傳時，欄位錯一格、判的批就不同
    （V1 變異 MV14a、MV14b）。"""
    Xg, yg = _hetero(40, 80001)                                              # (a)
    mu = Xg.mean(axis=0)
    m = fit_batch_model(Xg, yg, columns=_cols(44))
    assert m.reduced_                                                        # 前提
    Xn, yn = _hetero(15, 80001 + 100)
    Xt, yt = _hetero(15, 80001 + 300)
    Xq = np.r_[Xn, _mirror(Xt, mu)]
    yq = np.r_[yn, yt]
    out = score_batches(m, Xq)
    anomaly = [b["anomaly"] for b in out["batches"]]
    assert any(anomaly) and not all(anomaly)                                 # 前提：兩種都有
    for x, a in zip(Xq, anomaly):
        assert a == (not y_event_attribution(m, x)["reliable"])
    rm = fit_residual_monitor(m, Xg, yg)
    assert score_residuals(rm, m, Xq, yq)["summary"]["n_off_domain"] == sum(anomaly)
    X, y = _xstar(80, 12, seed=80003)                                        # (b) 沒降維的 GPR、leverage 全空間
    m = fit_batch_model(X, y, columns=_cols(12))
    assert not m.reduced_ and m.mapping_kind == "gpr"                        # 前提
    m.ad_.lev_limit_ = 0.0
    Xq = X[:20]
    out = score_batches(m, Xq)
    lev_only = 0
    for x, b in zip(Xq, out["batches"]):
        r = domain_exit_attribution(m, x)
        assert r["anomaly"] is True and b["anomaly"] is True
        if not b["t2_over"] and not b["spe_over"]:
            lev_only += 1
            _lev, c = ap._leverage_parts(m.ad_, m, x.reshape(1, -1), part="full")
            assert r["top_feature"] == _cols(12)[int(np.argmax(np.abs(c[0])))], r
    assert lev_only > 0                                                      # 前提：有只因 leverage 超限的批
    r = np.random.default_rng(80990)                                         # (c) GPR n=30、p=12：界限 3×13/30＝1.3 > 1
    X = r.normal(size=(30, 12))
    y = X[:, 0] + 0.3 * r.normal(size=30)
    Xq = r.normal(size=(60, 12))
    Xq[:20] *= 3.0
    yq = Xq[:, 0] + 0.3 * r.normal(size=60)
    m = fit_batch_model(X, y, columns=_cols(12))
    out = score_batches(m, Xq)
    s = out["summary"]
    assert s["applicability"]["leverage_informative"] is False               # 前提
    over_only = [b for b in out["batches"] if b["leverage_over"] and not (b["t2_over"] or b["spe_over"])]
    assert over_only                                                         # 前提：有只亮 leverage_over 的批
    assert all(not b["anomaly"] for b in over_only)
    assert [b["anomaly"] for b in out["batches"]] == [bw.process_flags(b, s)["any"] for b in out["batches"]]
    rr = score_residuals(fit_residual_monitor(m, X, y), m, Xq, yq)
    assert [p["off_domain"] for p in rr["points"]] == [b["anomaly"] for b in out["batches"]]
    r = np.random.default_rng(80994)                                         # (d) 第一欄在建模時被丟掉
    X = r.normal(size=(80, 6))
    y = X[:, 1] + 0.1 * r.normal(size=80)
    Xg = X.copy()
    Xg[5, 0] = np.nan
    m = fit_batch_model(Xg, y, columns=_cols(6))
    assert m.kept_idx_ == (1, 2, 3, 4, 5)                                    # 前提
    Xq = r.normal(size=(30, 6))
    Xq[:10, 1:] *= 3.0
    an = [b["anomaly"] for b in score_batches(m, Xq)["batches"]]
    assert any(an) and not all(an)                                           # 前提
    ok = np.isfinite(Xg).all(axis=1)
    rr = score_residuals(fit_residual_monitor(m, Xg[ok], y[ok]), m, Xq, Xq[:, 1])
    assert [p["off_domain"] for p in rr["points"]] == an
    assert [not y_event_attribution(m, x)["reliable"] for x in Xq] == an


def _outlier_case(outliers, seeds=range(80000, 80005)):
    """T-D10、T-D16、T-D17：hetero n=20（降維），建模批注入離群（鏡射中心用注入前的平均）；回每種子 (模型, 隱性批的需確認數)。"""
    rows = []
    for s in seeds:
        Xg, yg = _hetero(20, s)
        mu = Xg.mean(axis=0)
        Xo = _with_outliers(Xg, outliers)
        m = fit_batch_model(Xo, yg, columns=_cols(44))
        Xc = _mirror(_hetero(100, s + 300)[0], mu)
        rows.append((m, sum(_need_confirm(b) for b in score_batches(m, Xc)["batches"])))
    return rows


def test_one_outlier_golden_batch_is_excluded_from_limit_and_named():
    """T-D10 WHY（P2 設計 T-D10；U9 (a)；審查 A Q3 第 4 點）：一批離群的建模批（+40σ）不能讓關係檢查失效、也不能把 T² 的界限撐到
    等於關掉；使用者要看得到是哪一批、差在哪個參數（golden_hint_）。倍數要對全部留出值的中位數算（M-B16：對第二大時倍數錯）。
    既有測試沒有覆蓋。修正回合 1 併入 V1 的補測試（V1 變異 MV22）：存進 report.json 的 spe_note（工程細節、之後的審查頁讀它）也要說
    有批沒拿來定界限；只有一批時照單數寫「它」（V2「可以不修」第 4 條：一批也寫「它們」）。"""
    covert = 0
    for m, hit in _outlier_case([(3, 0, 40.0)]):
        assert m.spe_limit_excluded_ == (3,) and 3 in m.t2_limit_excluded_
        h = m.golden_hint_
        held = np.array(m.heldout_spe_)
        assert h["batch"] == 3 and h["ratio"] == pytest.approx(held[3] / np.median(held), rel=1e-12) and h["ratio"] >= 20
        assert (h["feature"], h["param"], h["excluded_from_limit"]) == ("p0__mean", "p0", True)
        note = mp._spe_note(m)
        assert "有 1 批和一般批差 20 倍以上，兩項界限都沒有拿它來定" in note and "它們" not in note, note
        covert += hit
    assert covert >= 400, covert


def test_robust_limit_rule_on_fixed_vectors():
    """T-D15 WHY（P2 設計 T-D15；U9 (a)；審查 A 第 2 輪必修 2）：排除與提示的規則本身要能直接檢查——(b) 第一版「最大／第二大」
    遮蔽失效；(f) 一次判定（反覆判定會把 205 也排掉）；(e) 提示是 ≥（[1,1,1,1,3] 剛好等於 3）；(i) 第 1 版的「÷ 中位數 ≥ 8」在殘差
    1 維時幾乎每次都亮；(j) T² 先排除 SPE 排掉的批；(k) 第 2 版的「÷ 次大」在兩批一起撐起界限時永遠不亮（U9 答應的「中度離群批
    用橘字提示」在兩批時失效）。既有測試沒有覆蓋（新函式）。修正回合 1 併入 V1 的補測試：(h) 剩下 ≥ 100 批、界限取第 2 大時，提示要
    點名的是界限那一批，不是最大的那一批（V1 變異 MV33：點名錯的批）；(l) 候選剛好等於上限（建模批數的四分之一）時全部排除、
    不算「離群的批太多」（V1 變異 MV7：> 寫成 ≥ 時，五批離群就說界限不可靠）。"""
    from scipy import stats
    rl = mp._robust_limit
    kw = _lim_kw()
    pen = [10.97, 6.39, 26.99, 6.48, 19.18, 3.72, 3003.92, 3.81, 15.8, 2.95, 3.56, 6.32, 8.48, 2.43, 10.9, 4.61, 8.51,
           3.58, 5.09, 18.74]   # IndPenSim 基準 1–20 的留出 SPE（rr_spe_pen.json，四捨五入到 0.01，依批號 1→20）
    a = rl(pen, **kw)                                                                             # (a)
    assert a["excluded"] == (6,) and a["limit"] == 26.99 and a["limit_batch"] == 2
    assert a["limit_over_median"] == pytest.approx(4.2238, abs=1e-3)
    assert a["limit_over_ref"] == pytest.approx(26.99 / 18.74, abs=1e-3) == pytest.approx(1.4402, abs=1e-3)
    assert a["warn"] is False and a["capped"] is False
    assert rl([3000.0, 2500.0] + list(np.linspace(2, 20, 18)), **kw)["excluded"] == (0, 1)        # (b)
    c = rl([1000.0, 1100.0, 1200.0, 1300.0, 1400.0, 1500.0] + list(np.linspace(2, 20, 14)), **kw)  # (c)
    assert c["excluded"] == (1, 2, 3, 4, 5) and c["capped"] is True and c["n_candidates"] == 6
    d = rl(np.linspace(2, 5, 20), **kw)                                                           # (d)
    assert d["excluded"] == () and d["warn"] is False and d["limit_over_ref"] == pytest.approx(1.0674, abs=1e-3)
    e = rl([1.0, 1.0, 1.0, 1.0, 3.0], **kw)                                                       # (e)
    assert e["excluded"] == () and e["limit"] == 3.0 and e["limit_over_ref"] == 3.0 and e["warn"] is True
    assert rl([1.0, 1.0, 1.0, 1.0, 2.9], **kw)["warn"] is False
    assert rl(list(np.arange(1.0, 19.0)) + [205.0, 10000.0], **kw)["excluded"] == (19,)            # (f)
    g = rl(np.zeros(20), **kw)                                                                    # (g)
    assert g["excluded"] == () and g["limit"] == 0.0
    h = rl(np.arange(1.0, 121.0), **kw)                                                           # (h)
    assert h["rank_from_top"] == 2 and h["limit"] == 119.0 and h["limit_batch"] == 118, h
    i = rl(stats.chi2.ppf((np.arange(96) + 0.5) / 96, 1), **kw)                                   # (i)
    assert i["limit_over_median"] == pytest.approx(17.15, abs=0.01) and i["limit_over_median"] > 8
    assert i["limit_over_ref"] == pytest.approx(1.576, abs=1e-3) and i["warn"] is False
    j = np.linspace(2, 5, 20)                                                                     # (j)
    j[5] = 50.0
    assert rl(j, pre_excluded=(5,), **kw)["excluded"] == (5,)
    k = np.linspace(2, 5, 20)                                                                     # (k)
    k[[3, 9]] = 20.0
    kk = rl(k, **kw)
    assert kk["excluded"] == () and kk["limit"] == 20.0 and kk["limit_batch"] == 3 and kk["second_batch"] == 9
    assert kk["limit_over_ref"] == pytest.approx(4.0) and kk["warn"] is True and kk["second_also"] is True
    k[9] = 19.5
    kc = rl(k, **kw)
    assert kc["limit_over_ref"] == pytest.approx(4.0) and kc["warn"] is True and kc["second_also"] is True
    lc = rl(list(np.linspace(2, 20, 15)) + [1000.0, 1100.0, 1200.0, 1300.0, 1400.0], **kw)          # (l) n=20、上限 5、候選 5
    assert lc["excluded"] == (15, 16, 17, 18, 19) and lc["n_candidates"] == 5 and lc["capped"] is False, lc
    for out in (a, c, d, e, g, h, i, kk, kc, lc):                            # 全部是 Python 純量與 tuple（存檔、比對用）
        assert isinstance(out["limit"], float) and isinstance(out["excluded"], tuple)


def test_two_outlier_golden_batches_do_not_mask_each_other():
    """T-D16 WHY（P2 設計 T-D16）：兩批離群建模批互相掩護時，第一版規則（最大／第二大）讓關係檢查完全失效（0/6000）；兩批都要排除、
    隱性偏移照樣抓（至少同種子乾淨基準的一半）。既有測試沒有覆蓋。存檔的 spe_note 兩批時照複數寫（T-D10 是單數那一半）。"""
    clean = sum(hit for _m, hit in _outlier_case([]))
    two = 0
    for m, hit in _outlier_case([(3, 0, 40.0), (8, 1, 40.0)]):
        assert m.spe_limit_excluded_ == (3, 8) and {3, 8} <= set(m.t2_limit_excluded_)
        assert "有 2 批和一般批差 20 倍以上，兩項界限都沒有拿它們來定" in mp._spe_note(m), mp._spe_note(m)
        two += hit
    assert two >= 0.5 * clean, (two, clean)


@pytest.mark.xfail(strict=True, reason=("已知限制：中度離群（5～20 倍）的建模批不會被排除，仍撐大界限，隱性偏移少抓（P2 設計 §14 第 15 點、"
                                        "施工圖 P2-B1 §10 已知限制 6；原型 335 對 461＝72.7%，sims\\run_v2_all.json (d)）"))
def test_known_limit_moderate_outlier_still_loosens_limit():
    """T-D17 WHY：中度離群批（+5σ）不在 20 倍規則的排除範圍內，會把界限撐大、讓隱性偏移少抓；寫成看得見的限制（strict：修好時
    逼人改回一般測試）。"""
    clean = sum(hit for _m, hit in _outlier_case([]))
    mod = sum(hit for _m, hit in _outlier_case([(3, 0, 5.0)]))
    assert mod >= 0.8 * clean, (mod, clean)


def _strip_new(m):
    """模擬 AF6 存的 pickle：拿掉 P2-B1 的新實例屬性（類別預設＝舊算法）。"""
    for k in ("algorithm_", "spe_space_", "spe_reason_", "spe_lim_x_", "heldout_spe_", "spe_limit_info_",
              "spe_limit_excluded_", "golden_hint_", "t2_space_", "t2_reason_", "t2_lim_x_", "t2_var_x_", "heldout_t2_",
              "t2_limit_info_", "t2_limit_excluded_"):
        m.__dict__.pop(k, None)
    return m


def _old_ad(m, Xg, yg):
    """照 AF6 的式子建的 ApplicabilityDomain（全空間 pinv），新欄位不在 __dict__（讀到類別預設）。"""
    Xk = m._kept(Xg)
    ss = m.ss_
    Xs = (Xk - ss.x_mean_) / ss.x_std_
    rank = int(np.linalg.matrix_rank(Xs))
    y = np.asarray(yg, dtype=float)
    y = y[np.isfinite(y)]
    yr = float(y.max() - y.min())
    ad = ap.ApplicabilityDomain(x_mean_=np.asarray(ss.x_mean_, float).copy(), x_std_=np.asarray(ss.x_std_, float).copy(),
                                Ginv_=np.linalg.pinv(Xs.T @ Xs), n_=len(Xs), rank_=rank,
                                lev_limit_=3.0 * (rank + 1) / len(Xs), y_min_=float(y.min() - 0.05 * yr),
                                y_max_=float(y.max() + 0.05 * yr), columns_=[m.columns_[i] for i in m.kept_idx_])
    for k in ("space_", "W_", "center_", "Ginv_lat_", "n_lat_", "lev_limit_lat_", "note_"):
        ad.__dict__.pop(k, None)
    return ad


def test_old_model_objects_keep_old_algorithm():
    """T-D20 WHY（P2 設計 §10 第 788 列；審查 B 必修 4）：AF6 存的品質模型、簡易設定存的檔重開時要照舊算法重算（讀得回來、數字不變）；
    新屬性要是有預設值的 dataclass 欄位，舊 pickle 不跑 __init__，靠類別預設才是舊算法（M-B22、M-B61）。(b) 是 T-D27 (c) 的鏡像：
    舊模型也套新的 anomaly（含 leverage）時，舊結果會整批翻成「超出範圍」（M-B40，第 1 版存活）。既有測試沒有覆蓋。"""
    cases = []
    Xg, yg = _hetero(20, 80002)                                              # 降維 PLS
    m = fit_batch_model(Xg, yg, columns=_cols(44))
    m.ad_ = _old_ad(m, Xg, yg)
    cases.append((m, Xg, yg, np.r_[Xg[:5], _hetero(20, 80102)[0]]))
    rng = np.random.default_rng(80603)                                       # 沒降維 k=p
    X2 = rng.normal(size=(60, 2))
    y2 = X2[:, 0] + 0.1 * rng.normal(size=60)
    m2 = fit_batch_model(X2, y2)
    m2.ad_ = _old_ad(m2, X2, y2)
    cases.append((m2, X2, y2, np.r_[X2[:10], rng.normal(size=(10, 2)) * 3]))
    X3, y3 = _xstar(80, 12, seed=80003)                                      # 沒降維 k<p 的 GPR
    m3 = fit_batch_model(X3, y3, columns=_cols(12))
    m3.ad_ = _old_ad(m3, X3, y3)
    cases.append((m3, X3, y3, np.r_[X3[:10], X3[:10] + 1.5]))
    for m, Xg, yg, Xq in cases:
        _strip_new(m)
        out = score_batches(m, Xq)
        Z = m._mspc_space(m._kept(Xq))
        spe, t2 = m.mspc_.spe(Z), m.mspc_.t2(Z)
        s = out["summary"]
        assert s["algorithm"] == "batch-avm-v1" and s["spe_space"] == "mspc" and s["spe_note"] is None
        assert s["t2_space"] == "mspc" and s["t2_lim"] == m.mspc_.t2_lim_ and s["t2_note"] is None
        assert s["applicability"]["leverage_space"] == "features"
        assert [b["spe"] for b in out["batches"]] == [float(v) for v in spe]
        assert [b["spe_over"] for b in out["batches"]] == [bool(v > m.mspc_.spe_lim_) for v in spe]
        assert [b["t2_over"] for b in out["batches"]] == [bool(v > m.mspc_.t2_lim_) for v in t2]
        assert [b["anomaly"] for b in out["batches"]] == [bool(v) for v in m.mspc_.is_anomaly(Z)]
        Xs = (m._kept(Xq) - m.ad_.x_mean_) / m.ad_.x_std_
        lev = 1.0 / m.ad_.n_ + np.einsum("ij,ij->i", Xs, Xs @ m.ad_.Ginv_)
        np.testing.assert_allclose([b["leverage"] for b in out["batches"]], lev, rtol=1e-12)
        assert [b["leverage_over"] for b in out["batches"]] == [bool(v > m.ad_.lev_limit_) for v in lev]
        for x, a in zip(Xq, m.mspc_.is_anomaly(Z)):
            assert y_event_attribution(m, x)["reliable"] is (not bool(a))
        rm = fit_residual_monitor(m, Xg, yg)
        assert score_residuals(rm, m, Xq, np.zeros(len(Xq)))["summary"]["n_off_domain"] == int(m.mspc_.is_anomaly(Z).sum())
        buf = io.BytesIO()
        joblib.dump(m, buf)
        buf.seek(0)
        assert score_batches(joblib.load(buf), Xq) == out                    # 存檔再讀回來一樣
    m3.ad_.lev_limit_ = 0.0                                                  # (b) 舊模型不套新的 anomaly
    Z = m3._mspc_space(m3._kept(X3))
    out = score_batches(m3, X3)
    assert [b["anomaly"] for b in out["batches"]] == [bool(v) for v in m3.mspc_.is_anomaly(Z)]
    assert not all(b["anomaly"] for b in out["batches"])


def test_algorithm_strings_link_model_and_recipe():
    """T-D21 WHY：模型物件、mapping 的常數與配方的常數三處字串不一致時，存檔會記錯算法、或舊模型讀不回來（MODEL_ALGORITHMS 只能
    往後加，W3b §4.7）。既有 tests/test_batch_recipe.py 只測清單的檢查，不測和模型物件的連動。修正回合 1 併入 V1 的補測試（V1 變異
    MV13a、MV13b）：較新版的程式建的模型（兩項距離檢查的算法字串這一版不認得）要停下明講，不能默默照某一種舊算法判。"""
    X, y = _xstar(40, 6, seed=80004)
    assert fit_batch_model(X, y).algorithm_ == mp.ALGORITHM == rc.MODEL_ALGORITHM == "batch-avm-v2"
    assert mp.BatchAvmModel.algorithm_ == mp.ALGORITHM_V1 == "batch-avm-v1"
    assert rc.MODEL_ALGORITHMS == ("batch-avm-v1", "batch-avm-v2")
    r = np.random.default_rng(80992)
    X = r.normal(size=(60, 4))
    for attr in ("spe_space_", "t2_space_"):
        m = fit_batch_model(X, X[:, 0] + 0.1 * r.normal(size=60))
        setattr(m, attr, "zzz")
        with pytest.raises(ValueError, match="不認得"):
            m.domain(X[:3])


def test_unreduced_relation_check_uses_heldout_limit():
    """T-D22 WHY（使用者 2026-11-04 (a)；審查 A 必修 2、B 必修 3）：沒降維時關係檢查的界限自考自，正常批 1～3 成被標（AF6 觸發量測
    S1 0.21）。留出時每折要固定用完整模型的 k：每折重選 k 時留出值和新批看的方向數不同（M-B45：第 1 版的夾具每折重選的 k 全部相同，
    抓不到；(b) 的前提要求至少一折的 k 不同）。(c) 直接測純函式，k 不只一種。既有測試沒有覆蓋。"""
    flags = []
    models = []
    for s in range(80900, 80910):                                            # (a)
        X, y = _s1(s)
        m = fit_batch_model(X[:240], y[:240], cv_fold_mode="time_block")
        out = score_batches(m, X[240:])
        flags.append(float(np.mean([b["anomaly"] for b in out["batches"]])))
        models.append((m, X[:240]))
    assert max(flags) <= 0.2 and float(np.mean(flags)) <= 0.10, flags
    for m, Xtr in models:
        assert not m.reduced_ and m.spe_space_ == "mspc_heldout" and m.spe_lim_x_ > m.mspc_.spe_lim_
        own, _t2 = _own_heldout_unreduced(m._kept(Xtr), m.mspc_.k_, time_block_folds(240, 20))
        np.testing.assert_allclose(np.array(m.heldout_spe_), own, rtol=1e-10)
    rng = np.random.default_rng(80901)                                       # (b) 每折重選的 k 和完整模型不同
    X = rng.normal(size=(60, 10))
    m = fit_batch_model(X, X[:, :3] @ COEF + rng.normal(scale=0.7, size=60))
    folds = np.arange(60) % 20
    Xk = m._kept(X)
    refit_ks = [int(MSPCModel(m.config).fit(Xk[folds != f]).k_) for f in range(20)]
    assert any(k != m.mspc_.k_ for k in refit_ks), refit_ks                  # 前提
    fixed_spe, fixed_t2 = _own_heldout_unreduced(Xk, m.mspc_.k_, folds)
    np.testing.assert_allclose(np.array(m.heldout_spe_), fixed_spe, rtol=1e-10)
    np.testing.assert_allclose(np.array(m.heldout_t2_), fixed_t2, rtol=1e-10)
    refit_spe, _r = _own_heldout_unreduced(Xk, m.mspc_.k_, folds, refit_k=m.config)
    assert float(np.max(np.abs(refit_spe - fixed_spe) / np.maximum(fixed_spe, 1e-12))) >= 0.1
    Xc = np.random.default_rng(80902).normal(size=(60, 24))                  # (c) 純函式
    for k in (5, 12, 20):
        spe, t2, _top = mp._heldout_unreduced(Xc, k, np.arange(60) % 20)
        own_spe, own_t2 = _own_heldout_unreduced(Xc, k, np.arange(60) % 20)
        np.testing.assert_allclose(spe, own_spe, rtol=1e-10)
        np.testing.assert_allclose(t2, own_t2, rtol=1e-10)


def _hetero240(seeds, outliers=()):
    """T-D23、T-D24：hetero n=240、p=30（沒降維、GPR；time_block）；每種子正常 60 批、隱性 60 批（鏡射）。"""
    rows = []
    for s in seeds:
        Xg, yg = _hetero(240, s, p=30)
        mu = Xg.mean(axis=0)
        m = fit_batch_model(_with_outliers(Xg, outliers), yg, columns=_cols(30), cv_fold_mode="time_block")
        on = score_batches(m, _hetero(60, s + 100, p=30)[0])["batches"]
        oc = score_batches(m, _mirror(_hetero(60, s + 300, p=30)[0], mu))["batches"]
        rows.append((m, on, oc))
    return rows


def test_unreduced_heldout_limit_still_catches_covert_change():
    """T-D23 WHY（CLAUDE.md 成功判準 2；M-B46）：沒降維時把界限改成留出值是放寬，放寬不能把隱性偏移放掉——關係反轉的批（每支
    指標都在範圍內）要照抓，而且主要是「指標之間的關係」那一項抓到（界限放到「留出最大值 × 3」時 spe_over 掉到 510 以下）。
    現況就綠（600、565、21），守變異。既有測試沒有覆蓋。"""
    normal = covert = cov_spe = 0
    for m, on, oc in _hetero240(range(80010, 80020)):
        assert not m.reduced_ and m.mapping_kind == "gpr"                    # 前提
        normal += sum(_need_confirm(b) for b in on)
        covert += sum(_need_confirm(b) for b in oc)
        cov_spe += sum(bool(b["spe_over"]) for b in oc)
    assert covert >= 570 and cov_spe >= 510, (covert, cov_spe)
    assert normal <= 60, normal


def test_unreduced_heldout_limit_excludes_outlier_golden_batch():
    """T-D24 WHY（使用者 2026-11-04 (a)；U9）：沒降維時一批離群的建模批也不能讓兩項檢查失效：兩項界限都不拿它來定，隱性偏移照抓。
    既有測試沒有覆蓋。"""
    covert = 0
    for m, _on, oc in _hetero240(range(80010, 80015), outliers=[(3, 0, 40.0)]):
        assert m.spe_limit_excluded_ == (3,) and 3 in m.t2_limit_excluded_
        covert += sum(_need_confirm(b) for b in oc)
    assert covert >= 285, covert


def test_two_year_scale_unreduced_model_does_not_flag_most_normal_batches():
    """T-D25 WHY（主代理 2026-11-04 交辦；Rule 6）：AF6 的兩年例子 141 批正常驗證批被標 131 批（93%），全部來自自考自的 SPE 界限；
    這是兩年規模的批層級縮小版（每批獨立、p=120、建 564）。批數夠（564 ≥ 3×121）時全空間的 leverage 沒有失真，兩份都算（2.1 版）。
    建模（含留出）要在 2 秒內（只在建模時算一次）。既有測試沒有覆蓋。"""
    rows = []
    for s in range(81100, 81105):
        rng = np.random.default_rng(s)
        X = rng.normal(size=(705, 120))
        y = X[:, :3] @ COEF + rng.normal(scale=0.7, size=705)
        t0 = time.perf_counter()
        m = fit_batch_model(X[:564], y[:564], cv_fold_mode="time_block")
        dt = time.perf_counter() - t0
        out = score_batches(m, X[564:])
        rows.append((m, float(np.mean([b["anomaly"] for b in out["batches"]])), dt))
    fr = [f for _m, f, _t in rows]
    assert max(fr) <= 0.15 and float(np.mean(fr)) <= 0.10, fr
    for m, _f, dt in rows:
        assert m.mapping_kind == "pls" and m.reduced_ is False
        assert m.spe_space_ == "mspc_heldout" and m.t2_space_ == "mspc_heldout" and m.ad_.space_ == "both"
        assert dt <= 2.0, dt


def test_rbc_does_not_name_a_parameter_when_it_cannot_tell():
    """T-D26 WHY（審查 B 必修 6；mapping.py「指錯參數比不指更糟」）：主成分全保留時殘差空間是空的，重建貢獻（RBC）全是浮點雜訊；
    殘差 1 維時每個指標的 RBC 一模一樣；前兩名分不開時誰排第一是雜訊挑的。這些情況不點名參數。(a)「殘差 1 維不點名」併進既有
    test_batch_wizard_lab.py::test_relation_check_names_a_parameter_only_when_one_indicator_clearly_leads（§6 第 5 條）。
    (f) 修正回合 1 R7（V1 建議；主代理擇定，施工圖 §3.2 第 6 點多一個條件）：關係檢查不做（no_residual：兩組完全重複的指標）而殘差
    空間仍 ≥ 2 維時，RBC 是浮點雜訊，會把沒事的重複指標點成「推出範圍的參數」（真因是 c 偏移）；這個值會存進 report.json，之後的
    審查頁讀得到，所以每批的 rbc_top 要是 None、summary 的 rbc_available 是 False。"""
    rng = np.random.default_rng(0)                                           # (b) 主成分全保留
    X = rng.normal(size=(80, 6))
    m = fit_batch_model(X, 3.0 * X[:, 0] + 0.1 * rng.normal(size=80))
    out = score_batches(m, X[:10] + 4.0)
    flagged = [b for b in out["batches"] if b["t2_over"] or b["spe_over"]]
    assert flagged and all(b["rbc_top"] is None for b in flagged)
    assert m.mspc_.k_ == 6                                                   # 前提
    assert mp._rbc_pick([3.0, 3.0 + 1e-12, 1.0], 3) is None                  # (c)
    assert mp._rbc_pick([3.0, 1.0, 0.5], 3) == 0
    assert mp._rbc_pick([3.0, 1.0], 1) is None
    assert mp.RBC_TIE_TOL == bw.RBC_TIE_REL                                  # (d)
    rng = np.random.default_rng(80950)                                       # (e) 殘差 1 維的固定夾具
    X = rng.normal(size=(80, 6))
    X[:, 5] = X[:, 4] + 0.05 * rng.normal(size=80)
    cols = ["a__mean", "a__std", "b__mean", "b__std", "c__mean", "c__std"]
    m = fit_batch_model(X, X[:, 0] + 0.1 * rng.normal(size=80), columns=cols)
    assert not m.reduced_ and len(m.kept_idx_) - m.mspc_.k_ == 1             # 前提
    q = X[:3].copy()
    q[:, 5] = q[:, 4] - 1.0
    for x in q:
        r = domain_exit_attribution(m, x)
        assert r["anomaly"] is True and r["spe_over"] is True                # 前提：關係變了
        assert r["top_feature"] is None and r["top_param"] is None and "對不到單一參數" in r["note"], r
    rng = np.random.default_rng(80961)                                       # (f) a、a、b、b、c：兩組完全重複
    a, b, c = rng.normal(size=(3, 60))
    X = np.c_[a, a.copy(), b, b.copy(), c]
    m = fit_batch_model(X, a + 0.3 * rng.normal(size=60),
                        columns=["a__mean", "a2__mean", "b__mean", "b2__mean", "c__mean"])
    assert not m.reduced_ and m.spe_reason_ == "no_residual" and len(m.kept_idx_) - m.mspc_.k_ >= 2   # 前提
    q = X[:6].copy()
    q[:, 4] += 6.0                                                           # c 偏很遠（T² 超限），重複的關係沒破壞
    out = score_batches(m, q)
    flagged = [b for b in out["batches"] if b["t2_over"] or b["spe_over"]]
    assert flagged                                                           # 前提
    assert all(b["rbc_top"] is None for b in flagged), [b["rbc_top"] for b in flagged]
    assert out["summary"]["rbc_available"] is False


def test_unreduced_pls_checks_both_leverages_when_well_determined():
    """T-D28 WHY（審查 A 第 1 輪必修 1、第 2 輪必修 1 (b)）：兩個 leverage 看不同的事——全部指標上的馬氏距離對「高 R² 感測器之間的
    關係被拆開」「單支感測器偏 1σ」最敏感（SPE 不加權、補不回；60 張單變數 3σ 管制圖只抓 9%、10%）；模型用到的成分上看預測值是不是
    沿模型的方向外推（G3）。只留一個，另一類就漏：只算成分（第 1 版，M-B47）拆開掉到 40%、+1σ 掉到 4%；只算全部指標（第 2 版，
    M-B65）平移的 leverage 超限 0%。U9 的修正只該用在批數少、真的失真的時候。(a) 現況就綠（現況用全空間）；(b) 現況紅。
    既有 test_applicability.py 只測 GPR 路徑與 leverage 的式子。
    (c) 修正回合 1 併入 V1 的補測試（V1 變異 MV3、MV4）：只因全部指標那一份超限的批（拆開高 R² 感測器），「推出範圍的參數」要取
    超限比例較大的那一份的分解——卡 3 的 g3_ad_top 與只因 leverage 離域時 domain_exit_attribution 的 top_param 都要點名被拆開的
    感測器；一律拿成分那一份分解時只有 4～25% 點對（V1 實測）。"""
    top3, L = _mine_top3()
    cols = _cols(60)
    want = {cols[j].rsplit("__", 1)[0] for j in top3}
    tot = {"norm": 0, "dec": 0, "bias": 0, "shift": 0, "shift_lev": 0, "n": 0}
    hit = {"g3": 0, "g3_ok": 0, "att": 0, "att_ok": 0}
    models = []
    for s in range(80040, 80045):
        Xg, yg = _mine(240, s)
        mu, sd = Xg.mean(axis=0), Xg.std(axis=0, ddof=1)
        m = fit_batch_model(Xg, yg, columns=cols)
        models.append(m)
        Xt = _mine(600, s + 300)[0]
        Xb = Xt.copy()
        Xb[:, top3[0]] += sd[top3[0]]
        Xd = _decouple(Xt, mu, sd, top3, s + 500)
        for key, Xq in (("norm", _mine(600, s + 100)[0]), ("dec", Xd), ("bias", Xb), ("shift", Xt + 3.0 * L[0])):
            out = score_batches(m, Xq)
            bs = out["batches"]
            tot[key] += sum(bool(b["anomaly"]) for b in bs)
            if key == "shift":
                tot["shift_lev"] += sum(bool(b.get("leverage_over")) for b in bs)   # .get：(a) 在現況也要能先判
            if key == "dec":                                                 # (c)
                a = out["summary"]["applicability"]
                for i, b in enumerate(bs):
                    if not (b["leverage_full"] > a["lev_limit_full"] and not b["leverage"] > a["lev_limit"]):
                        continue
                    if b["g3_ad_alarm"] and b["yhat_in_range"]:
                        hit["g3"] += 1
                        hit["g3_ok"] += b["g3_ad_top"] in want
                    if b["anomaly"] and not b["t2_over"] and not b["spe_over"]:
                        hit["att"] += 1
                        hit["att_ok"] += domain_exit_attribution(m, Xd[i])["top_param"] in want
        tot["n"] += 600
    n = tot["n"]
    assert tot["dec"] >= 0.9 * n and tot["bias"] >= 0.9 * n and tot["norm"] <= 0.05 * n, tot   # (a)
    for m in models:                                                         # 前提（新屬性；放在 (a) 之後，(a) 在現況就要綠）
        assert m.mapping_kind == "pls" and m.reduced_ is False and m.ad_.space_ == "both"
        s = score_batches(m, _mine(2, 80049)[0])["summary"]["applicability"]
        assert s["lev_limit_full"] <= 1.0 and s["lev_limit"] == pytest.approx(3 * (m.ss_.n_components_ + 1) / 240)
    assert tot["shift"] >= 0.30 * n and tot["shift_lev"] >= 0.15 * n, tot   # (b)
    assert hit["g3"] >= 1400 and hit["att"] >= 800, hit                     # (c) 前提（實測 2844、1669）
    assert hit["g3_ok"] >= 0.7 * hit["g3"] and hit["att_ok"] >= 0.7 * hit["att"], hit   # 實測 89.3%、88.7%


def test_heldout_t2_on_correlated_reduced_model():
    """T-D29 WHY（使用者 2026-11-04 Q3 (a)；主代理指定要降）：指標彼此相關、降維（現場規模 108 批、60 個指標）時，T² 自考自的界限把
    6 成正常批標出（166/270）；隱性偏移要照抓；畫面印的界限要等於判的界限（M-B53）。留出的 T² 和新批的 T² 要用同一個 ddof 與
    方向數（M-B50），所以測試自己照連續塊重算。既有測試只有 test_batch_mapping.py 測 t2_lim 有限而且 > 0，不管它從哪裡來。"""
    normal = covert = 0
    models = []
    for s in range(80030, 80040):
        Xg, yg = _hetero(108, s, p=60)
        mu = Xg.mean(axis=0)
        m = fit_batch_model(Xg, yg, columns=_cols(60), cv_fold_mode="time_block")
        on = score_batches(m, _hetero(27, s + 100, p=60)[0])
        oc = score_batches(m, _mirror(_hetero(27, s + 300, p=60)[0], mu))
        normal += sum(bool(b["anomaly"]) for b in on["batches"])
        covert += sum(_need_confirm(b) for b in oc["batches"])
        models.append((m, Xg, on))
    assert normal <= 27, normal
    assert covert >= 260, covert
    for m, Xg, on in models[:3]:
        assert m.reduced_ and m.r_ == 43 and m.t2_space_ == "pca_r"         # 前提
        Xk = m._kept(Xg)
        _spe, own = _own_heldout_reduced(Xk, m.r_, time_block_folds(108, 20))
        np.testing.assert_allclose(np.array(m.heldout_t2_), own, rtol=1e-10)
        info = mp._robust_limit(np.array(m.heldout_t2_), pre_excluded=m.spe_limit_excluded_, **_lim_kw())
        assert info == _info_wo_settings(m.t2_limit_info_)
        assert on["summary"]["t2_lim"] == m.t2_lim_x_
    m, Xg, on = models[0]                                                    # 每批的 T²＝保留的 r 個方向全部（種子 80030）
    Xk = m._kept(Xg)
    mean, std = Xk.mean(axis=0), Xk.std(axis=0) + 1e-9
    _u, sv, vt = np.linalg.svd((Xk - mean) / std, full_matrices=False)
    V = vt[:m.r_].T
    var = np.clip(sv[:m.r_] ** 2 / (len(Xk) - 1), 1e-12, None)
    xq = (m._kept(_hetero(27, 80030 + 100, p=60)[0]) - mean) / std
    np.testing.assert_allclose([b["t2"] for b in on["batches"]], (((xq @ V) ** 2) / var).sum(axis=1), rtol=1e-10)


def test_t2_sees_the_principal_directions_neither_old_check_saw():
    """T-D30 WHY（審查 A 建議修 1；M-B48）：第 1 版（T² 照舊只看 MSPC 的 k 個方向、SPE 改看原特徵空間）有一塊盲區——降維後保留的
    第 k+1～r 主成分兩項都不看，只落在那裡的偏移 20σ 也抓不到，逐指標管制圖也抓不到（每支指標只偏 ≤ 0.6σ）。T² 看全部 r 個方向後
    補上。現況這個方向由 MSPC 自己的 SPE 看得到（但那個界限是自考自、誤標率 31%）；本條斷言要由 T² 看到。既有測試沒有覆蓋。"""
    Xg, yg = _hetero(40, 80001)
    m = fit_batch_model(Xg, yg, columns=_cols(44))
    ms = m.mspc_
    assert m.reduced_ and m.r_ == 16 and ms.k_ == 15                         # 前提
    mu, sd = Xg.mean(axis=0), Xg.std(axis=0, ddof=1)
    V = m.reduce_V_

    def query(a):
        z = (a * ms.P_[:, ms.k_]) * ms.std_ + ms.mean_
        return (m.red_mean_ + m.red_std_ * (z @ V.T)).reshape(1, -1)
    x12 = query(12.0)
    xs = (m._kept(x12) - m.red_mean_) / m.red_std_
    assert float(ms.t2(m._mspc_space(m._kept(x12)))[0]) < 1e-6              # 前提：MSPC 的 k 個方向看不到
    assert float(((xs - (xs @ V) @ V.T) ** 2).sum()) < 1e-6                  # 前提：落在保留的 r 維裡（原特徵空間的 SPE≈0）
    assert (np.abs((x12 - mu) / sd) <= 3).all()                               # 前提：每支指標都在 ±3σ 內
    b12 = score_batches(m, x12)["batches"][0]
    assert b12["t2_over"] is True and b12["anomaly"] is True
    assert score_batches(m, query(4.0))["batches"][0]["t2_over"] is False


def test_unreduced_t2_uses_heldout_limit_and_shares_exclusions():
    """T-D31 WHY（使用者 Q3 (a)；§1.5 Q7）：沒降維的 T² 也要用沒見過自己的批定界限（現況 S1 式子合計 13/600、兩個種子 4/60）；
    SPE 排除的批 T² 也不拿來定（M-B51）；只在主要方向上偏很遠、關係沒壞的建模批 SPE 不會排除，T² 要自己照 20 倍規則排除
    （M-B52）。既有測試沒有覆蓋。"""
    over = []
    models = []
    for s in range(80900, 80910):                                            # (a)
        X, y = _s1(s)
        m = fit_batch_model(X[:240], y[:240], cv_fold_mode="time_block")
        over.append(sum(bool(b["t2_over"]) for b in score_batches(m, X[240:])["batches"]))
        models.append((m, X[:240]))
    assert max(over) <= 3 and sum(over) <= 8, over
    for m, Xtr in models[:3]:
        assert m.t2_space_ == "mspc_heldout"
        _spe, own = _own_heldout_unreduced(m._kept(Xtr), m.mspc_.k_, time_block_folds(240, 20))
        np.testing.assert_allclose(np.array(m.heldout_t2_), own, rtol=1e-10)
    for s in range(80010, 80015):                                            # (b) 沿第一主成分 +40σ 的建模批
        Xg, yg = _hetero(240, s, p=30)
        mu, sd = Xg.mean(axis=0), Xg.std(axis=0, ddof=1)
        w, V = np.linalg.eigh(np.cov((Xg - mu) / sd, rowvar=False))
        Xo = Xg.copy()
        Xo[3] = Xo[3] + 40.0 * float(np.sqrt(w.max())) * V[:, np.argmax(w)] * sd
        m = fit_batch_model(Xo, yg, cv_fold_mode="time_block")
        assert 3 in m.t2_limit_excluded_ and set(m.spe_limit_excluded_) <= set(m.t2_limit_excluded_), s


def test_exact_duplicate_indicator_is_reported_as_unchecked_relation():
    """T-D32 WHY（審查 A 建議修 3）：完全共線（同一支感測器記了兩次）不是「主成分全保留」：T² 看不到那條關係，畫面不能說「已含在
    整體距離裡」；要照實寫「有完全重複、或可由其他指標算出的指標，這一部分的關係不檢查」（M-B56：歸 full 是錯的）。既有測試沒有
    覆蓋。"""
    Xg, yg = _dup(60, np.random.default_rng(80960))
    m = fit_batch_model(Xg, yg, columns=["a__mean", "a2__mean", "b__mean", "c__mean"])
    assert not m.reduced_ and m.mspc_.k_ < len(m.kept_idx_) and m.mspc_.spe_lim_ <= 1e-9   # 前提
    assert m.spe_space_ == "none" and m.spe_reason_ == "no_residual" and m.golden_hint_ is None
    assert "完全重複" in score_batches(m, Xg[:3])["summary"]["spe_note"]
    labels = [f"批{i}" for i in range(60)]
    text = _text(bw.spe_check_notes(m, labels, lab=True))
    assert bw.LAB_SPE_ZERO_TITLE in text and "完全重複" in text and "已含在" not in text, text
    assert "完全重複" in bw._invalid_line("spe", {"spe_reason": "no_residual"})


def test_no_inf_or_nan_reaches_the_screen():
    """T-D33 WHY（審查 A 建議修 4、B 建議修 1、2）：中位數 ≈ 0 時倍數是 inf，畫面印「inf 倍」；存檔後是 null，歷史分析照舊格式化會丟
    TypeError、整頁掛掉；殘差 1 維時「最不像的建模批主要差在哪個參數」點名的參數和哪一批出事無關（M-B63）。既有測試沒有覆蓋。
    修正回合 1：第⑦關的工程細節要寫計算方法版本（併入 V1 的補測試，V1 變異 MV53）；「留出測試的值最大的是…」要說是哪一項檢查、
    緊接在那一項的說明後面（R5，V2 建議修 3：原本沒寫項目名，又排在 T² 那行後面，讀起來像是 T² 的）。"""
    from frontend import batch_analysis as archive
    Xg, yg = _dup(60, np.random.default_rng(80960))                          # (a) T-D32 的模型
    m = fit_batch_model(Xg, yg, columns=["a__mean", "a2__mean", "b__mean", "c__mean"])
    labels = [f"批{i}" for i in range(60)]
    assert "計算方法版本：batch-avm-v2" in _text(bw.fit_tech_lines(m, labels))
    shown = _text(bw.spe_check_notes(m, labels, lab=True) + bw.t2_check_notes(m, labels, lab=True)
                  + bw.fit_tech_lines(m, labels))
    res, rec = _view_res(m, Xg[:6] + 0.5)
    shown += _text(bw.validation_view(res, rec))
    assert "inf" not in shown and "nan" not in shown, shown
    Xc, yc = _hetero(20, 80000)                                              # (b) 乾淨模型改成倍數不是有限值
    mc = fit_batch_model(Xc, yc, columns=_cols(44))
    assert mc.spe_space_ == "xstar" and mc.golden_hint_ is not None          # 前提
    mc.spe_limit_info_ = {**mc.spe_limit_info_, "limit_over_median": float("inf"), "limit_over_ref": float("inf"),
                          "warn": True}
    mc.golden_hint_ = {**mc.golden_hint_, "ratio": None}
    lab20 = [f"批{i}" for i in range(20)]
    notes = bw.spe_check_notes(mc, lab20, lab=True)
    text = _text(notes)
    assert "其他建模用的批這一項幾乎是 0" in text and "是其他建模用的批的" not in text, text   # 用 SPE_LIMIT_WARN_TEXT_NOFIG
    assert not [w for w in ("inf", "nan", "None") if w in text + _text(bw.fit_tech_lines(mc, lab20))], text
    tech = [p.children for p in bw.fit_tech_lines(mc, lab20)]                # R5：項目名、接在 SPE 那一行後面
    hint = next(i for i, t in enumerate(tech) if "留出測試的值最大的是" in t)
    assert tech[hint].startswith("「指標之間的關係」留出測試的值最大的是") and tech[hint - 1].startswith("SPE（"), tech
    rc_, rec_c = _view_res(mc, _hetero(6, 80100)[0])                         # (c) 存檔後（null）歷史分析照樣畫
    saved = archive.json_safe({k: v for k, v in rc_.items()})
    assert saved["summary"]["golden_hint"]["ratio"] is None and saved["summary"]["spe_limit_info"]["limit_over_ref"] is None
    view = _text(bw.validation_view(saved, archive.json_safe(rec_c), saved=True))
    assert "幾乎是 0" in view and "inf" not in view and "nan" not in view, view
    rng = np.random.default_rng(80950)                                       # (d) T-D26 (e) 的殘差 1 維模型
    X = rng.normal(size=(80, 6))
    X[:, 5] = X[:, 4] + 0.05 * rng.normal(size=80)
    m1 = fit_batch_model(X, X[:, 0] + 0.1 * rng.normal(size=80),
                         columns=["a__mean", "a__std", "b__mean", "b__std", "c__mean", "c__std"])
    assert m1.spe_space_ == "mspc_heldout" and len(m1.kept_idx_) - m1.mspc_.k_ == 1   # 前提
    assert m1.golden_hint_["feature"] is None and m1.golden_hint_["param"] is None
    m1.spe_limit_info_ = {**m1.spe_limit_info_, "excluded": (m1.golden_hint_["batch"],)}  # 讓「最不像的批」那句出現
    text = _text(bw.spe_check_notes(m1, [f"批{i}" for i in range(80)], lab=True))
    assert "最不像的是" in text and "主要差在" not in text, text


def test_time_ordered_models_use_contiguous_heldout_blocks():
    """T-D35 WHY（主代理照審查 A 建議修 2；審查 B 第 2 輪建議修 2）：前後相關的資料上，交錯留出讓被考的那一批的前後鄰居都在建模裡，
    界限偏緊，時間在後的正常批被大量標出（交錯折平均 66.8%）；品質建模流程的驗證一律依時間，以化驗切批的模型要用依時間的連續塊
    （M-B54）。只數兩項留出檢查（leverage 的界限不是留出來的，施工圖 §10 已知限制 12）；單一種子的界限有抽樣起伏，所以用 20 個
    種子合計。既有測試沒有覆蓋。修正回合 1 併入 V1 的補測試（V1 變異 MV11）：存進 report.json 的 spe_note、t2_note（工程細節、
    之後的審查頁讀它）要寫實際用的折法，連續塊的模型寫成「交錯」就說錯了。"""
    blocks = inter = 0
    models = []
    for s in range(81100, 81120):
        X, y = _ar_batches(705, s)
        Xv = X[564:]
        mb = fit_batch_model(X[:564], y[:564], cv_fold_mode="time_block")
        mi = fit_batch_model(X[:564], y[:564], cv_fold_mode="interleaved")
        blocks += sum(bool(b["t2_over"] or b["spe_over"]) for b in score_batches(mb, Xv)["batches"])
        inter += sum(bool(b["t2_over"] or b["spe_over"]) for b in score_batches(mi, Xv)["batches"])
        models.append(mb)
    assert inter >= 0.30 * 2820, inter                                       # 前提：看得見交錯折的問題
    assert blocks <= 112, blocks
    assert all(m.spe_limit_info_["settings"]["fold_mode"] == "time_block" for m in models)
    for m in models[:2]:
        s = score_batches(m, _ar_batches(2, 81199)[0])["summary"]
        assert "依時間切成 20 段連續的批" in s["spe_note"] and "依時間切成 20 段連續的批" in s["t2_note"], s
