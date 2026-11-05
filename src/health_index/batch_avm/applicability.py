"""G3 正式適用域（AD，advisory）：leverage(hat-matrix) + 宣告 Ŷ 有效範圍。

取代 T²/SPE 代理（那量 X 共變結構，不量預測外推/Ŷ 範圍）。兩個**正交**訊號：
- **leverage** h(x)=1/n + x_s^T (Xs^T Xs)^+ x_s（標準化特徵空間，pinv 容 p≥n）；限
  h*=3(rank+1)/n（QSAR 慣例）——X 結構外推。pinv 在標準化特徵空間算 hat 值。批數比指標數＋1 的 3 倍少（或指標之間有完全
  重複）時，變異極小的方向被放大，新批的 leverage 會失真（設計 B exp2 實測留一 909 對界限 3.15）。P2-B1 起：PLS 模型**一律**
  在模型實際用到的 A 個潛在成分上算（界限 3(A+1)/n；看預測值是不是外推）；批數夠時（秩＝指標數而且 3(指標數＋1)/n ≤ 1）
  **另外**照舊在全部指標上算（全空間的馬氏距離，對高 R² 感測器之間的關係被拆開最敏感），兩個任一超限就算超限（審查 A 第 1、
  2 輪必修 1）；GPR 批數夠時照舊、不夠時不適用（只看預測值有沒有超出範圍）。舊模型（沒有 ``space_`` 的物件）照舊算法。
- **宣告 Ŷ 有效範圍** [y_min,y_max]（golden y ±margin）——**T²/SPE 完全偵測不到的響應空間外推**。
G3 觸發＝leverage 超限 OR Ŷ 出範圍；歸因＝leverage 逐特徵貢獻（param 級聚合）。
確定性（無 RNG）；隔離：屬 batch_avm 套件，主告警路徑不得 import。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..config import DEFAULT, Config


def _param_of(feature: str) -> str:
    return feature.rsplit("__", 1)[0] if "__" in feature else feature


LEV_NONE_NOTE = ("建模用的批數不足以判斷結構外推（批數少於指標數＋2，或指標之間有完全重複），只檢查預測值有沒有超出範圍")


@dataclass
class ApplicabilityDomain:
    """已凍結的 AD（leverage 幾何 + Ŷ 範圍）。以 `fit_applicability` 建構。

    P2-B1 的新欄位都有預設值（舊 pickle 讀回來沒有這些屬性 → 拿到類別預設＝舊算法 ``"features"``）：``space_``＝
    ``"both"``（PLS：潛在空間＋全空間，取聯集）｜``"pls_scores"``（PLS：只有潛在空間）｜``"features"``（GPR 滿秩、或舊模型：
    全空間 pinv）｜``"none"``（GPR 批數不足：不適用）。全空間那一份照用 ``Ginv_``、``n_``、``lev_limit_``；潛在空間那一份另放。
    """

    x_mean_: np.ndarray
    x_std_: np.ndarray
    Ginv_: np.ndarray      # (Xs^T Xs)^+（p_kept×p_kept）；"pls_scores"／"none" 時是 (0, 0)
    n_: int
    rank_: int
    lev_limit_: float      # 3(rank+1)/n；"pls_scores"／"none" 時是 inf
    y_min_: float
    y_max_: float
    columns_: list
    space_: str = "features"
    W_: object = None                       # PLS 的 x_rotations_（p_kept×A）
    center_: object = None                  # 有化驗值的建模列標準化後的平均
    Ginv_lat_: object = None                # (TᵀT)^+（A×A）
    n_lat_: int = 0
    lev_limit_lat_: float = float("inf")    # 3(A+1)/n_lat_
    note_: str | None = None


def fit_applicability(model, Xstar_golden, y_golden, *, y_margin: float = 0.05, config: Config = DEFAULT) -> ApplicabilityDomain:
    """以 golden (X*, y) 建 AD：leverage 幾何 + Ŷ 有效範圍（P2-B1：依模型種類與批數選 ``space_``，見類別說明）。

    全空間有沒有失真的判斷用全部列（``full_ok``＝秩＝保留的指標數而且 3(指標數＋1)/n ≤ 1）；PLS 潛在空間那一份只用化驗值有限
    的列（和 PLS 建模的列相同）。

    Raises:
        ValueError: golden 有限 y < 2 或範圍退化（無法定義 Ŷ 有效範圍）。
    """
    Xk = model._kept(np.asarray(Xstar_golden, dtype=float))
    ss = model.ss_
    Xs = (Xk - ss.x_mean_) / ss.x_std_
    n, pk = Xs.shape
    rank = int(np.linalg.matrix_rank(Xs))
    y_all = np.asarray(y_golden, dtype=float)
    y = y_all[np.isfinite(y_all)]
    if y.size < 2 or float(y.max() - y.min()) < 1e-12:
        raise ValueError("golden 有限 Y 範圍退化（<2 筆或全同），無法定義 Ŷ 有效範圍（Rule 12 不假評）")
    yr = float(y.max() - y.min())
    cols = [model.columns_[i] for i in model.kept_idx_]
    full_ok = rank == pk and 3.0 * (pk + 1) / n <= 1.0
    lat: dict = {}
    note = None
    if model.mapping_kind == "pls":
        Xs_o = Xs[np.isfinite(y_all)]
        center = Xs_o.mean(axis=0)
        W = np.asarray(ss.pls_.x_rotations_, dtype=float)
        T = (Xs_o - center) @ W
        lat = dict(W_=W, center_=center, Ginv_lat_=np.linalg.pinv(T.T @ T), n_lat_=int(len(Xs_o)),
                   lev_limit_lat_=float(3.0 * (W.shape[1] + 1) / len(Xs_o)))
        space = "both" if full_ok else "pls_scores"
    elif rank == pk and n >= pk + 2:
        space = "features"
    else:
        space = "none"
        note = LEV_NONE_NOTE
    if space in ("both", "features"):
        Ginv, lev_limit = np.linalg.pinv(Xs.T @ Xs), float(3.0 * (rank + 1) / n)
    else:
        Ginv, lev_limit = np.zeros((0, 0)), float("inf")
    return ApplicabilityDomain(
        x_mean_=np.asarray(ss.x_mean_, dtype=float).copy(),
        x_std_=np.asarray(ss.x_std_, dtype=float).copy(),
        Ginv_=Ginv, n_=int(n), rank_=rank, lev_limit_=lev_limit,
        y_min_=float(y.min() - y_margin * yr), y_max_=float(y.max() + y_margin * yr), columns_=cols,
        space_=space, note_=note, **lat,
    )


def _leverage_parts(ad: ApplicabilityDomain, model, Xstar, *, part: str) -> tuple[np.ndarray, np.ndarray]:
    """回 (每批 leverage, 每批每個指標的貢獻)；``part`` 是 ``"full"``（全空間 pinv：貢獻總和＝leverage − 1/n）或 ``"latent"``
    （PLS 潛在空間：貢獻總和＝leverage − 1/n_lat_）。``applicability_check`` 與歸因共用（審查 B 必修 5）。

    Raises:
        ValueError: 這個 ``space_`` 沒有要的那一份，或 ``space_`` 不認得。
    """
    space = getattr(ad, "space_", "features")
    if space not in ("both", "pls_scores", "features", "none"):
        raise ValueError(f"這一版程式不認得 leverage 的算法「{space}」（模型可能是較新版的程式建的）。")
    Xk = model._kept(np.asarray(Xstar, dtype=float))
    Xs = (Xk - ad.x_mean_) / ad.x_std_
    if part == "full":
        if space not in ("features", "both"):
            raise ValueError(f"這個模型的 leverage 沒有全部指標那一份（{space}）。")
        proj = Xs @ ad.Ginv_
        return 1.0 / ad.n_ + np.einsum("ij,ij->i", Xs, proj), Xs * proj
    if part == "latent":
        if space not in ("pls_scores", "both"):
            raise ValueError(f"這個模型的 leverage 沒有模型用到的成分那一份（{space}）。")
        W = np.asarray(ad.W_, dtype=float)
        G = np.asarray(ad.Ginv_lat_, dtype=float)
        xt = Xs - ad.center_
        t = xt @ W
        lev = 1.0 / ad.n_lat_ + np.einsum("ij,jk,ik->i", t, G, t)
        return lev, xt * (xt @ (W @ G @ W.T))
    raise ValueError(f"leverage 的 part 只能是 full 或 latent（{part}）。")


def applicability_check(ad: ApplicabilityDomain, model, Xstar) -> dict:
    """對每批算 leverage 與 Ŷ-範圍，判 G3 適用域與逐批 leverage 歸因。

    依 ``space_`` 算有的那幾份：``"both"``——每批 ``leverage``＝潛在空間（主要的量，和預測值是不是外推同一件事）、
    ``leverage_full``＝全空間、``leverage_over``＝兩個任一超限（聯集）；``"pls_scores"``——只有潛在空間；``"features"``——現況
    （全空間 pinv）；``"none"``——``leverage`` 是 None、``leverage_over`` 假。``g3_alarm``＝leverage_over 或預測值超出範圍；
    ``top_param``（G3 告警時）取貢獻最大的參數（``"both"`` 時取超限比例〔leverage ÷ 界限〕較大的那一份）。

    Returns:
        dict：per_batch（leverage/leverage_full/leverage_over/yhat/yhat_in_range/g3_alarm/reason/top_param/
        top_feature）、summary（lev_limit〔主要那一份；none 時 None〕/lev_limit_full〔both 時〕/y_range/rank/n_g3_alarm/
        leverage_informative/leverage_space/note）、is_advisory。
    """
    space = getattr(ad, "space_", "features")
    Xk = model._kept(np.asarray(Xstar, dtype=float))
    n = len(Xk)
    yhat = np.asarray(model.ss_.predict(Xk), dtype=float).ravel()
    in_range = (yhat >= ad.y_min_) & (yhat <= ad.y_max_)
    lev = lev_f = contrib = contrib_f = None
    if space == "both":
        lev, contrib = _leverage_parts(ad, model, Xstar, part="latent")
        lev_f, contrib_f = _leverage_parts(ad, model, Xstar, part="full")
        lev_over = (lev > ad.lev_limit_lat_) | (lev_f > ad.lev_limit_)
        lev_limit = float(ad.lev_limit_lat_)
    elif space == "pls_scores":
        lev, contrib = _leverage_parts(ad, model, Xstar, part="latent")
        lev_over = lev > ad.lev_limit_lat_
        lev_limit = float(ad.lev_limit_lat_)
    elif space == "features":
        lev, contrib = _leverage_parts(ad, model, Xstar, part="full")
        lev_over = lev > ad.lev_limit_
        lev_limit = float(ad.lev_limit_)
    elif space == "none":
        lev_over = np.zeros(n, dtype=bool)
        lev_limit = None
    else:
        raise ValueError(f"這一版程式不認得 leverage 的算法「{space}」（模型可能是較新版的程式建的）。")
    g3 = lev_over | (~in_range)
    per_batch = []
    for i in range(n):
        top = None
        if g3[i] and contrib is not None:
            c = contrib[i]
            if contrib_f is not None and lev_f is not None and lev is not None \
                    and float(lev_f[i]) / ad.lev_limit_ > float(lev[i]) / ad.lev_limit_lat_:
                c = contrib_f[i]
            top = ad.columns_[int(np.argmax(np.abs(c)))]
        reason = "＋".join(filter(None, ["leverage" if lev_over[i] else "", "Ŷ範圍" if not in_range[i] else ""])) or "域內"
        per_batch.append({
            "leverage": float(lev[i]) if lev is not None else None,
            "leverage_full": float(lev_f[i]) if lev_f is not None else None,
            "leverage_over": bool(lev_over[i]),
            "yhat": float(yhat[i]), "yhat_in_range": bool(in_range[i]),
            "g3_alarm": bool(g3[i]), "reason": reason,
            "top_param": _param_of(top) if top else None, "top_feature": top,
        })
    return {"per_batch": per_batch, "is_advisory": True, "summary": {
        "lev_limit": lev_limit, "lev_limit_full": float(ad.lev_limit_) if space == "both" else None,
        "y_range": [ad.y_min_, ad.y_max_], "rank": ad.rank_,
        "n_g3_alarm": int(g3.sum()), "leverage_informative": bool(space != "none" and lev_limit is not None and lev_limit <= 1.0),
        "leverage_space": space, "note": getattr(ad, "note_", None),
    }}
