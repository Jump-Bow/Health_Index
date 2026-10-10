"""第二輪複核（總設計者）：用設計者原型 G1V（與統計紅隊自寫的 g1impl 是不同實作）交叉重跑紅隊的關鍵 G1 主張。
種子 95000+（不與 50000+/70000+/80000+/90000+ 重疊）。α=0.10、H=200、m=200。
part=tie：解析度平手的誤報（left vs 中位名次＋KS 精確上確界）；part=unit：近單位根／隨機漫步（C8A）；part=long：長期 2000 筆、告警段數與遲滯。
"""
import _env  # noqa
import json, math, sys, time
import numpy as np
from scipy import stats
from multiprocessing import Pool
from g1_variants import G1V

ALPHA = 0.10


def ar1(rng, n, phi, burn=500):
    e = rng.normal(size=n + burn); x = np.zeros_like(e)
    for t in range(1, n + burn):
        x[t] = phi * x[t - 1] + e[t]
    return x[burn:] * math.sqrt(1 - phi * phi)


def gen(rng, n, kind):
    if kind == "iid":
        return rng.normal(size=n)
    if kind == "ar0.6":
        return ar1(rng, n, 0.6)
    if kind.startswith("slow"):  # slow{phi}: (AR1 + 等變異白雜訊)/√2
        return (ar1(rng, n, float(kind[4:])) + rng.normal(size=n)) / math.sqrt(2)
    if kind == "rw":
        return np.cumsum(0.1 * rng.normal(size=n)) + rng.normal(size=n)
    if kind.startswith("q"):
        a, b = kind[1:].split("_", 1)
        return np.round(gen(rng, n, b) / float(a)) * float(a)
    raise ValueError(kind)


class G1T(G1V):
    """mid=True：常態分數用中位名次；KS 用兩階梯函數的精確上確界（窗內值 x 用 G(x)，下一值前用 G(x⁻)）。"""
    def __init__(self, variant, mid, **kw):
        super().__init__(variant, alpha=ALPHA, **kw); self.mid = mid

    def zs(self, v):
        m = len(self.gs0)
        c = np.searchsorted(self.gs0, v, "left").astype(float)
        if self.mid:
            c = 0.5 * (c + np.searchsorted(self.gs0, v, "right"))
        return stats.norm.ppf((c + 0.5) / (m + 1))

    def D(self, win):
        gs, w = self.gs0, len(win)
        win = np.sort(win)
        if not self.mid:
            G = np.searchsorted(gs, win, "left") / len(gs)
            i = np.arange(w + 1) / w
            return float(np.maximum(np.abs(i - np.r_[0.0, G]), np.abs(i - np.r_[G, 1.0])).max())
        u = np.unique(win)
        Fw = np.searchsorted(win, u, "right") / w           # F_w(x)（含等於）
        Gr = np.searchsorted(gs, u, "right") / len(gs)      # G(x)
        Gl = np.searchsorted(gs, u, "left") / len(gs)       # G(x⁻)
        Fw_prev = np.r_[0.0, Fw[:-1]]                        # F_w 在 x 之前的值
        return float(max(np.abs(Fw - Gr).max(), np.abs(Fw_prev - Gl).max()))

    def states(self, yo, resets=()):
        """逐點告警狀態（不在告警後歸零；與 §3.3 score 相同的語意）。"""
        z = self.zs(yo); cp = cn = 0.0; prev = None; out = np.zeros(len(yo), bool); buf = []
        for t in range(len(yo)):
            cp = max(0.0, cp + z[t] - self.k); cn = max(0.0, cn - z[t] - self.k)
            buf.append(yo[t]); buf = buf[-self.w:]
            ks = False
            if len(buf) == self.w:
                Dt = self.D(np.array(buf))
                ks = prev is not None and min(Dt, prev) > self.d
                prev = Dt
            out[t] = cp > self.h or cn > self.h or ks
        return out


def episodes(a, M=1):
    """告警段數；M>1：連續 M 筆未告警才算結束（遲滯）。"""
    n, inside, quiet = 0, False, 0
    for v in a:
        if v:
            if not inside:
                n += 1; inside = True
            quiet = 0
        elif inside:
            quiet += 1
            if quiet >= M:
                inside = False
    return n


def one(args):
    part, kind, variant, mid, s = args
    rng = np.random.default_rng(95000 + s)
    if part == "long":
        x = gen(rng, 200 + 2000, kind)
        g = G1T(variant, mid).fit(10 + x[:200])
        a = g.states(10 + x[200:])
        return {"e1": episodes(a, 1), "e5": episodes(a, 5), "any": bool(a.any()), "pts": int(a.sum())}
    x = gen(rng, 400, kind)  # 歷史與線上相連
    g = G1T(variant, mid).fit(10 + x[:200])
    a = g.states(10 + x[200:])
    return {"fa": bool(a.any()), "arma": bool(g.theta != 0.0), "phi": float(np.sum(g.phi))}


if __name__ == "__main__":
    part, NS = sys.argv[1], int(sys.argv[2])
    if part == "tie":
        grid = [(k, "C8A", mid) for k in ("q0.5_iid", "q1_iid", "q0.5_ar0.6", "iid") for mid in (False, True)]
    elif part == "unit":
        grid = [(k, v, False) for k in ("slow0.95", "slow0.99", "rw") for v in ("C8", "C8A")]
    else:
        grid = [(k, "C8A", False) for k in ("iid", "ar0.6", "slow0.95")]
    out = {}; t0 = time.time()
    with Pool(6) as pool:
        for kind, v, mid in grid:
            res = pool.map(one, [(part, kind, v, mid, s) for s in range(NS)])
            key = f"{kind}_{v}_{'mid' if mid else 'left'}"
            if part == "long":
                out[key] = {"per200_e1": sum(r["e1"] for r in res) / NS / 10, "per200_e5": sum(r["e5"] for r in res) / NS / 10,
                            "max_e1": max(r["e1"] for r in res), "max_e5": max(r["e5"] for r in res),
                            "any": sum(r["any"] for r in res) / NS, "n": NS}
            else:
                out[key] = {"fa": sum(r["fa"] for r in res), "n": NS, "arma": sum(r["arma"] for r in res),
                            "phi_med": float(np.median([r["phi"] for r in res]))}
            print(key, out[key], round(time.time() - t0), flush=True)
    json.dump(out, open(f"lead_g1_{part}.json", "w"), indent=1)
