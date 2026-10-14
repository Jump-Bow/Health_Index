"""產生模擬「自家產線」匯出檔（寬表、每分鐘一筆、台灣時間不帶時差）。

隱性偏移的 ground truth：FI503 原本與 FIC101 同向（共用潛在因子 t1），偏移後改成反向（-t1），
每支儀表的邊際分布不變（都在原本範圍內），只有彼此關係變了——單變數 SPC 看不到。
另有一段平均值偏移（顯性）給對照。Y（化驗值）每 4 小時一筆，第二份檔後段有儀器漂移（G1）。
"""
import sys
import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
OUT = sys.argv[1]

PARAMS = ["FIC101", "TI205", "PI310", "LI402", "FI503", "TI606", "PI707", "AI808"]
BASE_A = np.array([150.0, 80.0, 1.0, 50.0, 120.0, 65.0, 2.5, 7.0])
BASE_B = np.array([170.0, 85.0, 1.2, 55.0, 135.0, 70.0, 2.7, 6.5])
SCALE = np.array([3.0, 1.0, 0.03, 2.0, 2.5, 0.8, 0.05, 0.1])


def latent(n, state):
    t = np.zeros((n, 2))
    x = state
    for i in range(n):
        x = 0.98 * x + rng.normal(0, 0.2, 2)
        t[i] = x
    return t, x


def block(start, minutes, product, mode, state, drift=None, shift=None):
    t, state = latent(minutes, state)
    t1, t2 = t[:, 0], t[:, 1]
    sign5 = np.ones(minutes)
    if drift == "corr":
        sign5[:] = -1.0  # FI503 與 FIC101 關係反向（邊際分布不變）
    elif drift == "corr_ramp":
        sign5 = np.linspace(1.0, -1.0, minutes)
    load = np.stack([t1, t2, t1 + t2, t2, sign5 * t1, 0.5 * t1 - 0.5 * t2, t2 - 0.3 * t1, 0.4 * t1], axis=1)
    noise = rng.normal(0, 0.35, (minutes, len(PARAMS)))
    base = BASE_A if product == "A" else BASE_B
    X = base + SCALE * (load + noise)
    if shift is not None:
        X = X + shift * SCALE
    times = pd.date_range(start, periods=minutes, freq="1min")
    df = pd.DataFrame(X.round(4), columns=PARAMS)
    df.insert(0, "模式", mode)
    df.insert(0, "產品", product)
    df.insert(0, "機台", "L1")
    df.insert(0, "時間", times.strftime("%Y-%m-%d %H:%M:%S"))
    # Y＝X 的線性函數（化驗值，每 4 小時一筆）
    y = 0.6 * (X[:, 0] - 150) / 3 + 0.4 * (X[:, 4] - 120) / 2.5 + 0.3 * (X[:, 1] - 80) + 95 + rng.normal(0, 0.2, minutes)
    return df, y, state


def lab(df, y, every=240, ydrift=None):
    col = np.full(len(df), np.nan)
    idx = np.arange(0, len(df), every)
    vals = y[idx].copy()
    if ydrift is not None:
        vals = vals + ydrift(idx)
    col[idx] = vals.round(3)
    df["化驗值"] = col
    return df


def build_file1():
    state = np.zeros(2)
    parts = []
    T = pd.Timestamp("2026-09-01 00:00:00")
    plan = [  # (分鐘, 產品, 模式, 偏移)
        (4 * 1440, "A", "steady", None),          # 第 1–4 天：正常 A（建模用）
        (120, "A", "transition", None),
        (int(1.5 * 1440), "B", "steady", None),   # 換線生產 B
        (120, "B", "transition", None),
        (int(1.5 * 1440), "A", "steady", None),   # 乾淨換回 A
        (360, "A", "maintenance", None),          # 停機維修 6 小時
        (720, "A", "steady", None),               # 維修後 A 正常 12 小時
        (int(1.5 * 1440), "A", "steady", "corr"), # 隱性偏移（關係反向）1.5 天
    ]
    for minutes, prod, mode, dr in plan:
        df, y, state = block(T, minutes, prod, mode, state, drift=dr)
        parts.append(lab(df, y))
        T = T + pd.Timedelta(minutes=minutes)
    # 第 11 天起：資料中斷 3 小時（沒有列，模擬停機漏送），再回來 A 正常 1 天
    T = T + pd.Timedelta(hours=3)
    df, y, state = block(T, 1440, "A", "steady", state)
    parts.append(lab(df, y))
    T = T + pd.Timedelta(minutes=1440)
    return pd.concat(parts, ignore_index=True), state, T


def build_feed(state, T):
    parts = []
    # 新資料：正常 12 小時 → 隱性偏移 12 小時 → 平均值偏移（顯性）6 小時；化驗值後段儀器漂移
    for minutes, dr, sh in ((720, None, None), (720, "corr", None), (360, None, np.array([0, 0, 0, 0, 0, 0, 0, 4.0]))):
        df, y, state = block(T, minutes, "A", "steady", state, drift=dr, shift=sh)
        parts.append(lab(df, y, ydrift=(lambda idx: 1.5) if dr == "corr" else None))
        T = T + pd.Timedelta(minutes=minutes)
    return pd.concat(parts, ignore_index=True), state, T


if __name__ == "__main__":
    f1, state, T = build_file1()
    f1.to_csv(f"{OUT}/L1_2026-09.csv", index=False, encoding="utf-8-sig")
    feed, state, T = build_feed(state, T)
    feed.to_csv(f"{OUT}/L1_2026-10a.csv", index=False, encoding="utf-8-sig")
    print(len(f1), f1["時間"].iloc[0], f1["時間"].iloc[-1])
    print(len(feed), feed["時間"].iloc[0], feed["時間"].iloc[-1])
    # 單變數檢查：隱性偏移段每支儀表是否仍在正常段的 [min,max] 內
    golden = f1.iloc[: 4 * 1440][PARAMS]
    drift = f1[(f1["模式"] == "steady")].iloc[-1440 - 2160:-1440][PARAMS]
    inside = ((drift >= golden.min()) & (drift <= golden.max())).mean()
    print("隱性偏移段落在正常段範圍內的比例：", inside.round(3).to_dict())
    print("相關 FIC101~FI503 正常段", round(golden.corr().loc["FIC101", "FI503"], 3), "偏移段", round(drift.corr().loc["FIC101", "FI503"], 3))
