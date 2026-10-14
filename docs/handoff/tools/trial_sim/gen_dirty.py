"""產生「髒」的模擬自家產線匯出檔（試用優先 A 檢查點 1 用；docs/handoff/trial_first_plan.md §3.4）。

gen_data.py 是乾淨版（8 個參數、CSV、產品與模式欄完美）；這支補真實資料最可能撞的牆：60 個以上參數、.xlsx
（超過 10 MB、剛好在 10 MB 以內、沒有尺寸資訊）、只有 RUN／STOP 文字沒有模式欄、停機期間照樣有值、開機升溫、
保持前值（卡值）、線性插補、量化（兩位小數、整數、0.5）、常數欄與開關欄、慢漂移、小幅與大幅關係改變、資料中斷、
產品欄空白或寫 RUN／STOP（另出兩份）。另出速度量測用的檔與一份含產品 D 的乾淨格式檔。
每個情境埋在哪幾列、預期系統怎麼反應，寫在輸出資料夾的 answers.json（欄位說明見同資料夾 README.md）。

用法（在 repo 根目錄；輸出資料夾要先建好，不要放在 repo 裡）：
    .venv\\Scripts\\python.exe docs\\handoff\\tools\\trial_sim\\gen_dirty.py 輸出資料夾 [--set all|dirty|speed|feed]
        [--params 64] [--cadence 60] [--days 45] [--seed 11] [--transition-hours 8]
        [--speed-params 22,60] [--rows100k-params 8]

只用 numpy、pandas、openpyxl（專案已有）。亂數種子固定；.xlsx 的壓縮檔時間與文件屬性固定，同版本套件重跑逐位元
相同。確定性，不呼叫任何模型（Rule 5）。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent

# 與 src/health_index/deploy/data_workspace.py、policy.py 相同（2026-10-14 讀程式 891f4f8；那邊改了這裡要跟著改）
MAX_BYTES = 10 * 1024 * 1024    # 上傳上限（DataWorkspace.upload、畫面 dcc.Upload max_size）
MAX_ROWS = 100_000              # 匯入列數上限（read_table／normalize_frame）
UNZIP_MAX = 80 * 1024 * 1024    # .xlsx 解壓後總大小上限（DataWorkspace.upload：「Excel 解壓後過大」）
STOP_GAP_MINUTES = 30           # 停機門檻預設（policy.py stop_gap_minutes）
FIT_MARGIN = 0.985              # 「剛好在上限以內」：目標是上限的 98.5%
ZIP_TIME = (2026, 1, 1, 0, 0, 0)
DOC_TIME = datetime(2026, 1, 1)
START = pd.Timestamp("2026-08-01 00:00:00")   # 台灣當地時間，不寫時差（和 gen_data.py 同一種寫法）
SHEET = "Sheet1"

# ---------------------------------------------------------------- 參數
ANCHOR, PARTNER = "FIC1101.PV", "FI1503.PV"     # 關係改變的那一對（同 gen_data 的 FIC101／FI503）
STUCK, CODE_COL, FLAT_FIRST = "PI1407.PV", "PI1405.PV", "TI1210.PV"
QINT, QHALF, COMPRESSED = "LI1302.PV", "AI1506.PV", "TI1608.PV"
SP_COL, SW_RUN, SW_DUTY = "FIC1101.SP", "XV1301.ST", "HS1302.ST"
NON_PV = (SP_COL, SW_RUN, SW_DUTY)
SPECIAL = {  # 名稱: (種類, A 的基準值, scale, 對 5 個潛在因子 t1..t5 的負荷)
    ANCHOR: ("flow", 150.0, 3.0, (1, 0, 0, 0, 0)),
    PARTNER: ("flow", 120.0, 2.5, (1, 0, 0, 0, 0)),
    STUCK: ("press", 2.5, 0.05, (0.7, 0.7, 0, 0, 0)),
    CODE_COL: ("press", 3.2, 0.06, (0, 0.8, 0.5, 0, 0)),
    FLAT_FIRST: ("temp", 72.0, 0.9, (0, 1, 0, 0, 0)),
    QINT: ("level", 50.0, 1.2, (0, 0, 1, 0, 0)),
    QHALF: ("analyzer", 7.0, 0.4, (0.4, 0, 0, 0.8, 0)),
    COMPRESSED: ("temp", 95.0, 1.0, (0.5, -0.5, 0, 0, 0)),
}
PREFIXES = ["FI", "TI", "PI", "LI", "AI", "TIC", "PIC", "FIC", "TI", "FI", "PI", "TI"]
KIND = {"FI": "flow", "FIC": "flow", "TI": "temp", "TIC": "temp", "PI": "press", "PIC": "press", "LI": "level",
        "AI": "analyzer"}
NOISE = 0.35
SMALL_A, SMALL_B = 0.673, 0.740   # 小幅關係改變：FI1503 對 t1 的負荷 1 → 0.673，另加獨立因子 t5（0.740），邊際變異不變；
#                                   理論相關係數 0.89 → 0.60（實際量到的寫進 answers.json）
DRIFT_N, DRIFT_MAIN, DRIFT_GOLDEN = 6, 2.0, 1.5   # 慢漂移：6 支溫度，單位＝各自的 scale
DUTY_HOURS = 30                   # HS1302.ST 每 30 小時切換一次（備用泵輪替）
COMPRESS_DEV = 0.8                # TI1608.PV 壓縮死區（× scale），匯出時兩個存檔點之間線性插補
TRIP_HOLD_MIN = 30                # 產品欄寫 RUN 的那一份：開機後前 30 分鐘產品欄寫 RUN

# ---------------------------------------------------------------- 時間表（小時；None＝補到 --days）
#  (代號, 小時, 產品, 狀態, 種類)  狀態 GAP＝這段時間沒有列（資料中斷）
DIRTY_PLAN = [
    ("S00", 36, "B", "RUN", "normal_flat_first"),
    ("S01", 4, "B", "STOP", "stop"),
    ("S02", 3, "A", "RUN", "warmup"),
    ("S03", 120, "A", "RUN", "golden"),
    ("S04", 36, "A", "RUN", "slowdrift"),
    ("S05", 6, "A", "STOP", "stop"),
    ("S06", 3, "A", "RUN", "warmup"),
    ("S07", 24, "A", "RUN", "normal"),
    ("S08", 36, "A", "RUN", "corr_small"),
    ("S09", 12, "A", "RUN", "normal"),
    ("S10", 6, "A", "RUN", "stuck"),
    ("S11", 12, "A", "RUN", "normal_code"),
    ("S12", 36, "A", "RUN", "corr_large"),
    ("S13", 1.5, "A", "GAP", "gap"),
    ("S14", 24, "A", "RUN", "normal_interp"),
    ("S15", 40 / 60, "A", "STOP", "stop"),
    ("S16", 2, "A", "RUN", "warmup"),
    ("S17", 24, "A", "RUN", "normal_shortgap"),
    ("S18", 3, "A", "STOP", "stop"),
    ("S19", 2, "B", "RUN", "warmup"),
    ("S20", 24, "B", "RUN", "normal"),
    ("S21", 3, "B", "STOP", "stop"),
    ("S22", 2, "A", "RUN", "warmup"),
    ("S23", None, "A", "RUN", "normal"),
]
INTERP_HOURS = (8, 10)        # S14 裡全部量測值線性插補的時段（段內第幾小時）
CODE_HOURS = (6, 6.25)        # S11 裡 PI1405.PV 寫 -9999 的時段
SHORTGAP_HOURS = (12, 12 + 10 / 60)   # S17 裡沒有列的 10 分鐘
BLANK_HOURS = (2, 5, 9)       # 產品欄空白那一份：S09 裡另外各空一格的時刻（段內第幾小時）

SPEED_PLAN = [
    ("P00", 15 * 24, "A", "RUN", "golden"),
    ("P01", 24, "A", "RUN", "corr_large"),
    ("P02", 12, "A", "RUN", "normal"),
    ("P03", 12, "A", "RUN", "shift"),
    ("P04", None, "A", "RUN", "normal"),
]
SHIFT_N, SHIFT_SIZE = 3, 4.0  # 速度檔的平均值偏移：3 支參數各加 4×scale
UNIT = {"flow": "m3/h", "temp": "degC", "press": "bar", "level": "%", "analyzer": "pH", "switch": "unitless"}
T1_MIN = 0.5                  # 「靠 t1 的參數」：對潛在因子 t1 的負荷絕對值 ≥ 這個值（走查判主因用；A4 清單 §7 第 1 條）


# ---------------------------------------------------------------- 產生數值
def param_table(n_params: int, profile: str, rng) -> list[dict]:
    """profile＝dirty：8 支特殊量測值＋常數設定值＋2 支開關＋其餘一般量測值，共 n_params 欄；speed：全部是量測值。"""
    specials = list(SPECIAL) if profile == "dirty" else [ANCHOR, PARTNER]
    n_generic = n_params - len(specials) - (len(NON_PV) if profile == "dirty" else 0)
    temps = sum(KIND[PREFIXES[i % len(PREFIXES)]] == "temp" for i in range(max(n_generic, 0)))
    if n_generic < SHIFT_N or (profile == "dirty" and temps < DRIFT_N):
        raise SystemExit(f"--params 太少（{profile}）")
    out = []
    for name in specials:
        kind, base, scale, load = SPECIAL[name]
        out.append(dict(name=name, kind=kind, base=base, scale=scale, load=np.asarray(load, float), generic=False))
    for i in range(n_generic):
        p = PREFIXES[i % len(PREFIXES)]
        kind = KIND[p]
        if kind == "flow":
            base, scale = rng.uniform(80, 220), rng.uniform(2, 4)
        elif kind == "temp":
            base, scale = rng.uniform(60, 180), rng.uniform(0.8, 1.5)
        elif kind == "press":
            base = rng.uniform(1, 8)
            scale = base * rng.uniform(0.02, 0.04)
        elif kind == "level":
            base, scale = rng.uniform(40, 60), rng.uniform(1.5, 2.5)
        else:
            base, scale = rng.uniform(5, 9), rng.uniform(0.08, 0.15)
        load = rng.normal(0, 0.25, 5)
        load[4] = 0.0
        load[i % 4] = rng.choice([-1.0, 1.0])
        out.append(dict(name=f"{p}{2001 + i}.PV", kind=kind, base=round(float(base), 1), scale=round(float(scale), 3),
                        load=load, generic=True))
    if profile == "dirty":
        for name in NON_PV:  # 數值在 build 最後一步直接寫（設定值 150、開關 0／1），這裡只佔欄位
            out.append(dict(name=name, kind="switch", base=0.0, scale=0.0, load=np.zeros(5), generic=False))
    for p in out:
        p["base_b"] = p["base"] + 2.5 * p["scale"] * rng.choice([-1.0, 1.0])
    return out


def timeline(plan, cadence: int, total_rows: int):
    """時間表 → 每列的時間、段號、產品、狀態、段內小時；GAP 段只往後推時間。另回傳每段的起訖時間。"""
    step = pd.Timedelta(seconds=cadence)
    t, n_done = START, 0
    ts, seg, prod, status, hrs, spans = [], [], [], [], [], []
    for k, (sid, hours, product, st, kind) in enumerate(plan):
        n = int(round(hours * 3600 / cadence)) if hours is not None else max(total_rows - n_done, 0)
        spans.append(dict(id=sid, start=t, end=t + n * step, rows=0 if st == "GAP" else n))
        if st == "GAP":
            t += n * step
            continue
        ts.append(t + np.arange(n) * step)
        seg.append(np.full(n, k))
        prod.append(np.full(n, product, dtype=object))
        status.append(np.full(n, st, dtype=object))
        hrs.append(np.arange(n) * cadence / 3600.0)
        t += n * step
        n_done += n
    return (pd.DatetimeIndex(np.concatenate(ts)), np.concatenate(seg), np.concatenate(prod), np.concatenate(status),
            np.concatenate(hrs), spans)


def latent(n: int, rng) -> np.ndarray:
    e = rng.normal(0, 0.2, (n, 5))
    t = np.empty((n, 5))
    x = np.zeros(5)
    for i in range(n):
        x = 0.98 * x + e[i]
        t[i] = x
    return t


def stop_values(p: dict, v0: float, h: np.ndarray, rng) -> np.ndarray:
    """停機期間照樣有值（固定間隔匯出）：流量接近 0、溫度往 30 降、壓力往低處降、液位慢慢飄、分析儀停在原值附近。"""
    s, m = p["scale"], len(h)
    if p["kind"] == "flow":
        return np.abs(rng.normal(0, 0.02 * s, m))
    if p["kind"] == "temp":
        return 30 + (v0 - 30) * np.exp(-h / 2.0) + rng.normal(0, 0.1 * s, m)
    if p["kind"] == "press":
        lo = 0.1 * p["base"]
        return lo + (v0 - lo) * np.exp(-h / 0.5) + rng.normal(0, 0.1 * s, m)
    if p["kind"] == "level":
        return v0 + np.cumsum(rng.normal(0, 0.05 * s, m))
    return v0 + rng.normal(0, 0.3 * s, m)


def compress(x: np.ndarray, minutes: np.ndarray, dev: float, max_gap: float = 8 * 60) -> np.ndarray:
    """PI 式死區壓縮後再固定間隔匯出：只留和上一個存檔點差超過 dev 的點（與最長 8 小時一點），其餘線性插補。"""
    keep = [0]
    for i in range(1, len(x)):
        if abs(x[i] - x[keep[-1]]) > dev or minutes[i] - minutes[keep[-1]] >= max_gap:
            keep.append(i)
    if keep[-1] != len(x) - 1:
        keep.append(len(x) - 1)
    return np.interp(minutes, minutes[keep], x[keep])


def formula_mode(ts: pd.DatetimeIndex, status: np.ndarray, hours: float) -> np.ndarray:
    """試用指南 4.1 第 5 條的 Excel 公式（2026-10-14 更正版）逐列照算：
    F＝最近一次 STOP 轉回 RUN 的時間（第一列的上一列是表頭，不算轉回）；
    G＝STOP→maintenance；不是 RUN→待確認；F 有值且距今未滿 hours 小時→transition；其他→steady。
    用整數分鐘比較（Excel 用日期序號的浮點數相減，剛好滿 hours 小時那一列可能不同，NOT VERIFIED）。"""
    minutes = (ts - START).total_seconds().to_numpy() / 60.0
    out = np.empty(len(ts), dtype=object)
    restart, prev = None, None
    limit = hours * 60
    for i, st in enumerate(status):
        if st == "RUN" and prev == "STOP":
            restart = minutes[i]
        if st == "STOP":
            out[i] = "maintenance"
        elif st != "RUN":
            out[i] = "待確認"
        elif restart is not None and minutes[i] - restart < limit:
            out[i] = "transition"
        else:
            out[i] = "steady"
        prev = st
    return out


def build(plan, params, cadence, total_rows, rng, *, golden_drift=False):
    """產生一整條時間軸（數值已量化）。回傳 dict：ts、seg、prod、status、hrs、X（列×參數）、spans、索引資訊。"""
    ts, seg, prod, status, hrs, spans = timeline(plan, cadence, total_rows)
    n, names = len(ts), [p["name"] for p in params]
    col = {nm: j for j, nm in enumerate(names)}
    kinds = {k: plan[k][4] for k in range(len(plan))}
    seg_hours = {k: plan[k][1] for k in range(len(plan))}
    t = latent(n, rng)
    load = np.stack([p["load"] for p in params])
    scale = np.array([p["scale"] for p in params])
    base = np.where((prod == "B")[:, None], np.array([p["base_b"] for p in params])[None, :],
                    np.array([p["base"] for p in params])[None, :])
    noise = rng.normal(0, NOISE, (n, len(params)))
    X = base + scale * (t @ load.T + noise)
    pv = [j for j, p in enumerate(params) if p["name"] not in NON_PV]
    drift_cols = [col[p["name"]] for p in params if p["generic"] and p["kind"] == "temp"][:DRIFT_N]
    shift_cols = [col[p["name"]] for p in params if p["generic"]][:SHIFT_N]
    jp = col.get(PARTNER)
    # 1) 關係改變、慢漂移、平均值偏移（都在「正常運轉值」上改）
    for k, kind in kinds.items():
        rows = np.flatnonzero(seg == k)
        if not rows.size:
            continue
        frac = hrs[rows] / float(seg_hours[k]) if seg_hours[k] else np.zeros(rows.size)
        if kind in ("corr_small", "corr_large"):
            a, b = (SMALL_A, SMALL_B) if kind == "corr_small" else (-1.0, 0.0)
            p = params[jp]
            X[rows, jp] = p["base"] + p["scale"] * (a * t[rows, 0] + b * t[rows, 4] + noise[rows, jp])
        if kind == "golden" and golden_drift:
            X[np.ix_(rows, drift_cols)] += (frac * DRIFT_GOLDEN)[:, None] * scale[drift_cols]
        if kind == "slowdrift":
            off = (DRIFT_GOLDEN if golden_drift else 0.0) + frac * DRIFT_MAIN
            X[np.ix_(rows, drift_cols)] += off[:, None] * scale[drift_cols]
        if kind == "shift":
            X[np.ix_(rows, shift_cols)] += SHIFT_SIZE * scale[shift_cols]
    # 2) 停機與開機升溫（照時間順序：升溫從停機最後一列的值接回正常運轉值）
    for k, kind in kinds.items():
        rows = np.flatnonzero(seg == k)
        if not rows.size or kind not in ("stop", "warmup"):
            continue
        s, e = rows[0], rows[-1] + 1
        h = hrs[rows]
        if kind == "stop":
            v0 = X[s - 1] if s > 0 else X[s]
            for j in pv:
                X[s:e, j] = stop_values(params[j], v0[j], h, rng)
        else:
            tau = seg_hours[k] / 3.0
            X[s:e, pv] = X[s:e, pv] + (X[s - 1, pv] - X[s, pv])[None, :] * np.exp(-h / tau)[:, None]
    # 3) 卡值、只在最早一段不動、全部線性插補
    info = {}
    for k, kind in kinds.items():
        rows = np.flatnonzero(seg == k)
        if not rows.size:
            continue
        s, e = rows[0], rows[-1] + 1
        if kind == "stuck" and STUCK in col:
            X[s:e, col[STUCK]] = X[s - 1, col[STUCK]]
            info["stuck"] = (s, e)
        if kind == "normal_flat_first" and FLAT_FIRST in col:
            X[s:e, col[FLAT_FIRST]] = X[s, col[FLAT_FIRST]]
        if kind == "normal_interp":
            a = s + int(np.searchsorted(hrs[rows], INTERP_HOURS[0]))
            b = s + int(np.searchsorted(hrs[rows], INTERP_HOURS[1]))
            w = (np.arange(a, b) - (a - 1)) / float(b - (a - 1))
            X[a:b, pv] = X[a - 1, pv][None, :] + w[:, None] * (X[b, pv] - X[a - 1, pv])[None, :]
            info["interp"] = (a, b)
    minutes = (ts - START).total_seconds().to_numpy() / 60.0
    if COMPRESSED in col:
        j = col[COMPRESSED]
        X[:, j] = compress(X[:, j], minutes, COMPRESS_DEV * params[j]["scale"])
    # 4) 量化：流量不為負；全部兩位小數；LI1302 整數、AI1506 0.5
    flows = [j for j in pv if params[j]["kind"] == "flow"]
    X[:, flows] = np.maximum(X[:, flows], 0.0)
    X = np.round(X, 2)
    if QINT in col:
        X[:, col[QINT]] = np.round(X[:, col[QINT]])
    if QHALF in col:
        X[:, col[QHALF]] = np.round(X[:, col[QHALF]] * 2) / 2
    # 5) 無效值代碼、開關、設定值
    for k, kind in kinds.items():
        rows = np.flatnonzero(seg == k)
        if kind == "normal_code" and rows.size and CODE_COL in col:
            a = rows[0] + int(np.searchsorted(hrs[rows], CODE_HOURS[0]))
            b = rows[0] + int(np.searchsorted(hrs[rows], CODE_HOURS[1]))
            X[a:b, col[CODE_COL]] = -9999.0
            info["code"] = (a, b)
    if SW_RUN in col:
        X[:, col[SW_RUN]] = (status == "RUN").astype(float)
    if SW_DUTY in col:
        X[:, col[SW_DUTY]] = ((minutes // 60) // DUTY_HOURS % 2).astype(float)
    if SP_COL in col:
        X[:, col[SP_COL]] = 150.0
    # 6) 短缺口：拿掉 S17 裡 10 分鐘的列（停機門檻以下的掉筆）
    keep = np.ones(n, bool)
    for k, kind in kinds.items():
        rows = np.flatnonzero(seg == k)
        if kind == "normal_shortgap" and rows.size:
            h = hrs[rows]
            keep[rows[(h >= SHORTGAP_HOURS[0]) & (h < SHORTGAP_HOURS[1])]] = False
            info["shortgap_after"] = ts[rows[h < SHORTGAP_HOURS[0]][-1]]
    # 位置換成拿掉短缺口之後的列號
    new_index = np.cumsum(keep) - 1
    info = {key: (int(new_index[v[0]]), int(new_index[v[1] - 1]) + 1) if isinstance(v, tuple) else v
            for key, v in info.items()}
    return dict(ts=ts[keep], seg=seg[keep], prod=prod[keep], status=status[keep], hrs=hrs[keep], X=X[keep],
                spans=spans, info=info, names=names, col=col, drift_cols=[names[j] for j in drift_cols],
                shift_cols=[names[j] for j in shift_cols])


# ---------------------------------------------------------------- 寫檔
def xlsx_bytes(header: list, columns: list, n: int, *, sized: bool) -> bytes:
    """openpyxl 串流寫法（write_only，本身不寫 <dimension>）；sized＝True 時補上 <dimension>，和 Excel 存的檔一樣
    有尺寸資訊。壓縮檔時間與文件屬性固定（可重現）。"""
    wb = Workbook(write_only=True)
    wb.properties.created = DOC_TIME
    wb.properties.modified = DOC_TIME
    ws = wb.create_sheet(SHEET)
    ws.append(header)
    for row in zip(*(c[:n] for c in columns)):
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    dim = f'<dimension ref="A1:{get_column_letter(len(header))}{n + 1}"/>'.encode() if sized else None
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            body = src.read(item.filename)
            if item.filename == "docProps/core.xml":
                body = _fixed_core(body)
            if dim is not None and item.filename == "xl/worksheets/sheet1.xml":
                k = body.find(b"</sheetPr>", 0, 4096)
                if k < 0 or b"<dimension" in body[:4096]:
                    raise SystemExit("openpyxl 的工作表格式和預期不同，沒辦法補尺寸資訊")
                k += len(b"</sheetPr>")
                body = body[:k] + dim + body[k:]
            info = zipfile.ZipInfo(item.filename, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = item.external_attr
            dst.writestr(info, body)
    return out.getvalue()


def _fixed_core(body: bytes) -> bytes:
    """docProps/core.xml 的建立／修改時間固定成 2026-01-01（openpyxl 存檔時會寫當下時間）。"""
    import re
    return re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:)", rb"\g<1>2026-01-01T00:00:00Z\g<2>", body)


def unzipped(data: bytes) -> int:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return sum(i.file_size for i in z.infolist())


def fit_rows(make, n_max: int, label: str):
    """放得進匯入上限的最大列數：壓縮後 ≤ 10 MiB、解壓後 ≤ 80 MiB、≤ 10 萬列。先寫 6000 列估每列大小，再逼近。
    回傳 (列數, 檔案位元組, 哪一個上限先到)。"""
    cap = min(n_max, MAX_ROWS)
    n0 = min(cap, 6000)
    b = make(n0)
    n = int(min(cap, FIT_MARGIN * MAX_BYTES * n0 / len(b), FIT_MARGIN * UNZIP_MAX * n0 / unzipped(b)))
    for _ in range(6):
        b = make(n)
        size, unz = len(b), unzipped(b)
        r_size, r_unz = FIT_MARGIN * MAX_BYTES / size, FIT_MARGIN * UNZIP_MAX / unz
        ratio = min(r_size, r_unz)
        if size <= MAX_BYTES and unz <= UNZIP_MAX and (ratio < 1.012 or n >= cap):
            if ratio < 1.012:
                binding = "壓縮後 10 MiB" if r_size <= r_unz else "解壓後 80 MiB"
            else:
                binding = "10 萬列" if cap == MAX_ROWS else "時間表長度（--days 太短）"
            return n, b, binding
        n = int(min(cap, n * ratio))
        print(f"  {label}：調整列數 → {n:,}", flush=True)
    raise SystemExit(f"{label}：找不到剛好放得進上限的列數")


def save(path: Path, data: bytes):
    path.write_bytes(data)
    print(f"  寫出 {path.name}：{len(data):,} bytes（{len(data) / 1024 / 1024:.2f} MiB），解壓後 "
          f"{unzipped(data) / 1024 / 1024:.1f} MiB" if path.suffix == ".xlsx" else f"  寫出 {path.name}：{len(data):,} bytes",
          flush=True)


def file_record(path: Path, data: bytes, rows: int, cols: int, purpose: str, *, sized=None, ts=None, binding=None):
    rec = dict(file=path.name, purpose=purpose, rows=rows, cols=cols, bytes=len(data),
               mib=round(len(data) / 1024 / 1024, 2), sha256=hashlib.sha256(data).hexdigest())
    if path.suffix == ".xlsx":
        book = load_workbook(io.BytesIO(data), read_only=True)
        ws = book[book.sheetnames[0]]
        rec.update(unzipped_bytes=unzipped(data), unzipped_mib=round(unzipped(data) / 1024 / 1024, 1),
                   has_dimension=bool(sized), openpyxl_max_row=ws.max_row, openpyxl_max_column=ws.max_column,
                   within_import_limits=len(data) <= MAX_BYTES and unzipped(data) <= UNZIP_MAX and rows <= MAX_ROWS)
        book.close()
    if ts is not None and rows:
        rec.update(first_time=_t(ts[0]), last_time=_t(ts[rows - 1]))
    if binding:
        rec["binding_limit"] = binding
    return rec


def _t(x) -> str:
    return pd.Timestamp(x).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- 髒資料
def dirty(out: Path, args) -> dict:
    rng = np.random.default_rng(args.seed)
    params = param_table(args.params, "dirty", rng)
    total = int(args.days * 86400 / args.cadence)
    names_sorted = sorted(p["name"] for p in params)
    D = build(DIRTY_PLAN, params, args.cadence, total, rng)
    Dd = build(DIRTY_PLAN, params, args.cadence, total, np.random.default_rng(args.seed + 1000), golden_drift=True)
    ts, n_all = D["ts"], len(D["ts"])
    mode = formula_mode(ts, D["status"], args.transition_hours)
    times = [x.to_pydatetime() for x in ts]
    xcols = {nm: _pycol(D["X"][:, D["col"][nm]], nm) for nm in names_sorted}
    xcols_d = {nm: _pycol(Dd["X"][:, Dd["col"][nm]], nm) for nm in names_sorted}

    def table(*, with_mode=True, product=None, x=None):
        head = ["時間", "產品", "狀態"] + (["模式"] if with_mode else []) + names_sorted
        cols = [times, list(D["prod"]) if product is None else product, list(D["status"])]
        cols += [list(mode)] if with_mode else []
        cols += [(x or xcols)[nm] for nm in names_sorted]
        return head, cols

    head, cols = table()
    print(f"髒資料：{len(names_sorted)} 個參數、每 {args.cadence} 秒一筆、整條時間軸 {n_all:,} 列", flush=True)
    n_fit, data_fit, binding = fit_rows(lambda n: xlsx_bytes(head, cols, n, sized=True), n_all, "髒資料（有模式欄）")
    events_end = int(np.flatnonzero(D["seg"] == len(DIRTY_PLAN) - 1)[0]) + int(round(24 * 3600 / args.cadence))
    if n_fit < events_end:
        print(f"注意：放得進上限的 {n_fit:,} 列比埋好的情境（到第 {events_end:,} 列）短，後面的情境不在這幾份檔裡。"
              "answers.json 會逐項標出。", flush=True)
    files = []

    def put(name, data, rows, purpose, *, sized, h, binding=None):
        save(out / name, data)
        files.append(file_record(out / name, data, rows, len(h), purpose, sized=sized, ts=ts, binding=binding))

    put("dirty_L2_mode.xlsx", data_fit, n_fit, "主檔：已照指南公式加模式欄、剛好放得進匯入上限（建模、看歷史、量速度用）",
        sized=True, h=head, binding=binding)
    put("dirty_L2_mode_nodim.xlsx", xlsx_bytes(head, cols, n_fit, sized=False), n_fit,
        "同主檔，但沒有尺寸資訊（串流寫法；openpyxl 讀到的 max_row 是 None）", sized=False, h=head)
    over = xlsx_bytes(head, cols, n_all, sized=True)
    put("dirty_L2_mode_over10mb.xlsx", over, n_all, "同主檔，時間軸整條（超過 10 MB 上限，只用來看上傳框的反應）",
        sized=True, h=head)
    if len(over) <= MAX_BYTES:
        print("注意：over10mb 這份沒有超過 10 MiB（--days 太短？）", flush=True)
    if binding == "解壓後 80 MiB":
        per = len(data_fit) / n_fit
        n_u = int(min(n_all, MAX_ROWS, FIT_MARGIN * MAX_BYTES / per))
        if n_u > n_fit:
            data_u = xlsx_bytes(head, cols, n_u, sized=True)
            if len(data_u) <= MAX_BYTES and unzipped(data_u) > UNZIP_MAX:
                put("dirty_L2_mode_unzip80.xlsx", data_u, n_u,
                    "同主檔，壓縮後在 10 MB 以內、但解壓後超過 80 MB（看「Excel 解壓後過大」）", sized=True, h=head)
    h_raw, c_raw = table(with_mode=False)
    put("dirty_L2_raw.xlsx", xlsx_bytes(h_raw, c_raw, n_fit, sized=True), n_fit,
        "同主檔但沒有模式欄，只有 RUN／STOP 的「狀態」欄（PI 原樣匯出）", sized=True, h=h_raw)
    h_d, c_d = table(x=xcols_d)
    put("dirty_L2_golden_drift.xlsx", xlsx_bytes(h_d, c_d, n_fit, sized=True), n_fit,
        "正常基準段本身有慢漂移的版本（數值另抽亂數；看能不能啟用）", sized=True, h=h_d)
    prod_blank, blank_rows = _product_blank(D)
    h_b, c_b = table(product=prod_blank)
    put("dirty_L2_prod_blank.xlsx", xlsx_bytes(h_b, c_b, n_fit, sized=True), n_fit,
        "同主檔，產品欄有空白（停機期間整段空白＋幾格零星空白）", sized=True, h=h_b)
    prod_code, code_rows = _product_runstop(D)
    h_c, c_c = table(product=prod_code)
    put("dirty_L2_prod_runstop.xlsx", xlsx_bytes(h_c, c_c, n_fit, sized=True), n_fit,
        "同主檔，產品欄在停機期間寫 STOP、開機後 30 分鐘寫 RUN", sized=True, h=h_c)
    for f in files:
        if f["file"] != "dirty_L2_mode_over10mb.xlsx" and f["file"] != "dirty_L2_mode_unzip80.xlsx" \
                and not f["within_import_limits"]:
            raise SystemExit(f"{f['file']} 超過匯入上限（{f['mib']} MiB）；請回報，不要直接用")
    return dict(files=files, n_fit=n_fit, n_all=n_all, events_end_row=events_end,
                answers=_dirty_answers(D, Dd, params, mode, n_fit, n_all, args, blank_rows, code_rows))


def _pycol(values: np.ndarray, name: str) -> list:
    if name in (SW_RUN, SW_DUTY):
        return [int(v) for v in values]
    return values.tolist()


def _product_blank(D):
    prod = list(D["prod"])
    rows = []
    for k, (sid, *_r) in enumerate(DIRTY_PLAN):
        if sid == "S05":
            rows += np.flatnonzero(D["seg"] == k).tolist()
        if sid == "S09":
            r = np.flatnonzero(D["seg"] == k)
            rows += [int(r[np.searchsorted(D["hrs"][r], h)]) for h in BLANK_HOURS]
    for i in rows:
        prod[i] = None
    return prod, rows


def _product_runstop(D):
    prod = list(D["prod"])
    rows = []
    for k, (sid, hours, product, st, kind) in enumerate(DIRTY_PLAN):
        r = np.flatnonzero(D["seg"] == k)
        if st == "STOP":
            sel = r
            label = "STOP"
        elif kind == "warmup":
            sel = r[D["hrs"][r] < TRIP_HOLD_MIN / 60]
            label = "RUN"
        else:
            continue
        for i in sel:
            prod[i] = label
        rows.append(dict(segment=sid, product_written=label, rows=_rng(sel)))
    return prod, rows


def _rng(rows) -> list | None:
    rows = list(rows)
    return [int(rows[0]), int(rows[-1])] if rows else None


# ---------------------------------------------------------------- 速度檔
def speed(out: Path, args) -> list:
    files = []
    plans = [(int(p), None) for p in args.speed_params.split(",") if p.strip()] + [(args.rows100k_params, MAX_ROWS)]
    for n_params, fixed_rows in plans:
        rng = np.random.default_rng(args.seed + n_params)
        params = param_table(n_params, "speed", rng)
        names = sorted(p["name"] for p in params)
        S = build(SPEED_PLAN, params, args.cadence, MAX_ROWS, rng)
        times = [x.to_pydatetime() for x in S["ts"]]
        head = ["時間", "產品", "模式"] + names
        cols = [times, list(S["prod"]), ["steady"] * len(times)] + [S["X"][:, S["col"][nm]].tolist() for nm in names]
        if fixed_rows:
            name = f"speed_{n_params}p_100k.xlsx"
            data, n, binding = xlsx_bytes(head, cols, fixed_rows, sized=True), fixed_rows, None
            purpose = f"速度量測：{n_params} 個參數、10 萬列（匯入列數上限）"
        else:
            name = f"speed_{n_params}p_fit.xlsx"
            print(f"速度檔：{n_params} 個參數", flush=True)
            n, data, binding = fit_rows(lambda k: xlsx_bytes(head, cols, k, sized=True), len(times), name)
            purpose = f"速度量測：{n_params} 個參數、放得進匯入上限的最大列數"
        save(out / name, data)
        rec = file_record(out / name, data, n, len(head), purpose, sized=True, ts=S["ts"], binding=binding)
        rec["scenarios"] = _speed_scenarios(S, n)
        rec["units_by_column"] = _units(params)
        files.append(rec)
    return files


def _speed_scenarios(S, n_rows):
    out = []
    what = {"golden": "正常（建模基準段從這裡選）", "corr_large": f"{PARTNER} 和 {ANCHOR} 的關係反向（大幅隱性偏移）",
            "normal": "正常", "shift": f"平均值偏移：{'、'.join(S['shift_cols'])} 各升高 {SHIFT_SIZE}×scale（顯性）"}
    for k, (sid, hours, product, st, kind) in enumerate(SPEED_PLAN):
        r = np.flatnonzero(S["seg"] == k)
        r = r[r < n_rows]
        if r.size:
            out.append(dict(id=sid, rows=_rng(r), time=[_t(S["ts"][r[0]]), _t(S["ts"][r[-1]])], truth=what[kind]))
    return out


# ---------------------------------------------------------------- 乾淨格式的產品 D 檔（套用的線用）
def feed_d(out: Path) -> dict:
    """gen_data.py 同一套欄位與數值模型（8 個參數、CSV、有機台與模式欄）；資料時間接在 L1_2026-10c 之後。
    產品 D 用 gen_data 的 B 基準值再加一組偏移（gen_data.block 只分 A／非 A）。"""
    sys.path.insert(0, str(HERE))
    import gen_data as g  # noqa: E402  和 gen_feed2.py 同一種做法；g.rng 固定種子 7
    state, T, parts = np.zeros(2), pd.Timestamp("2026-09-14 00:00:00"), []
    shift_d = np.array([5.0, 3.0, 4.0, 3.0, 5.0, 3.0, 3.0, -4.0])
    plan = ((180, "A", "steady", None), (60, "A", "transition", None), (360, "D", "steady", shift_d),
            (60, "D", "transition", shift_d), (180, "A", "steady", None))
    spans = []
    for minutes, prod, mode, sh in plan:
        df, y, state = g.block(T, minutes, prod, mode, state, shift=sh)
        parts.append(g.lab(df, y))
        spans.append((T, minutes, prod, mode))
        T = T + pd.Timedelta(minutes=minutes)
    frame = pd.concat(parts, ignore_index=True)
    data = frame.to_csv(index=False, lineterminator="\n").encode("utf-8-sig")
    path = out / "L1_feed_D.csv"
    save(path, data)
    rec = file_record(path, data, len(frame), frame.shape[1],
                      "乾淨格式（同 gen_data.py 欄位）的新資料：A → 產品 D → A，給資料管理「套用」的線綁資料夾後放進去",
                      ts=pd.to_datetime(frame["時間"]))
    row, scen = 0, []
    for T0, minutes, prod, mode in spans:
        scen.append(dict(rows=[row, row + minutes - 1], time=[_t(T0), _t(T0 + pd.Timedelta(minutes=minutes - 1))],
                         product=prod, mode=mode))
        row += minutes
    rec["scenarios"] = scen
    return rec


# ---------------------------------------------------------------- answers.json
def _dirty_answers(D, Dd, params, mode, n_fit, n_all, args, blank_rows, code_rows):
    seg, ts, hrs, X, col = D["seg"], D["ts"], D["hrs"], D["X"], D["col"]
    by_id = {sid: k for k, (sid, *_r) in enumerate(DIRTY_PLAN)}

    def rows_of(sid):
        return np.flatnonzero(seg == by_id[sid])

    def where(rows):
        rows = np.asarray(rows)
        if not rows.size:
            return dict(rows=None)
        a, b = int(rows[0]), int(rows[-1])
        return dict(rows=[a, b], excel_rows=[a + 2, b + 2], time=[_t(ts[a]), _t(ts[b])],
                    in_files=("全部" if b < n_fit else ("只有 over10mb" if a >= n_fit else f"主檔只到第 {n_fit - 1} 列")))

    golden = rows_of("S03")
    golden_steady = golden[mode[golden] == "steady"]
    g = X[golden_steady]
    gmin, gmax, gsd = g.min(axis=0), g.max(axis=0), g.std(axis=0)

    def corr(rows):
        return round(float(np.corrcoef(X[rows, col[ANCHOR]], X[rows, col[PARTNER]])[0, 1]), 3)

    def inside(rows):
        pv = [col[p["name"]] for p in params if p["name"] not in NON_PV + (CODE_COL,)]
        frac = ((X[np.ix_(rows, pv)] >= gmin[pv]) & (X[np.ix_(rows, pv)] <= gmax[pv])).mean(axis=0)
        return dict(min_over_params=round(float(frac.min()), 4), partner=round(float(frac[pv.index(col[PARTNER])]), 4))

    s04 = rows_of("S04")
    drift_end = {nm: round(float((X[s04[-60:], col[nm]].mean() - g[:, col[nm]].mean()) / gsd[col[nm]]), 2)
                 for nm in D["drift_cols"]}
    repeat = {nm: round(float(np.mean(np.diff(g[:, col[nm]]) == 0)), 3) for nm in D["names"] if nm not in NON_PV}
    top_repeat = dict(sorted(repeat.items(), key=lambda kv: -kv[1])[:8])
    restarts = []
    for sid in ("S02", "S06", "S16", "S19", "S22"):
        r = rows_of(sid)
        if r.size:
            j = int(r[0])
            while j < len(mode) and mode[j] == "transition":
                j += 1
            restarts.append(dict(segment=sid, true_warmup=where(r), formula_transition=where(range(int(r[0]), j))))
    seg_list = []
    for k, (sid, hours, product, st, kind) in enumerate(DIRTY_PLAN):
        span = D["spans"][k]
        item = dict(id=sid, status=st, product=product, kind=kind, hours=None if hours is None else round(hours, 3))
        if st == "GAP":
            item.update(gap=dict(after_row=int(np.flatnonzero(seg < k)[-1]), no_rows_from=_t(span["start"]),
                                 no_rows_until=_t(span["end"] - pd.Timedelta(seconds=args.cadence))))
        else:
            r = rows_of(sid)
            item.update(where(r))
            item["formula_mode_counts"] = {m: int((mode[r] == m).sum()) for m in ("steady", "transition", "maintenance")
                                           if (mode[r] == m).any()}
        item.update(SEGMENT_TEXT[kind] if sid not in SEGMENT_OVERRIDE else SEGMENT_OVERRIDE[sid])
        seg_list.append(item)
    info = D["info"]
    sub = [
        dict(id="X-stuck", column=STUCK, **where(range(*info["stuck"])), **SUB_TEXT["stuck"]),
        dict(id="X-code", column=CODE_COL, value=-9999, **where(range(*info["code"])), **SUB_TEXT["code"]),
        dict(id="X-interp", columns="全部量測值（.PV）", **where(range(*info["interp"])), **SUB_TEXT["interp"]),
        dict(id="X-shortgap", no_rows_after=_t(info["shortgap_after"]), minutes=10, **SUB_TEXT["shortgap"]),
        dict(id="X-flat-first", column=FLAT_FIRST, **where(rows_of("S00")), **SUB_TEXT["flat_first"]),
    ]
    columns = [dict(column=SP_COL, **COLUMN_TEXT["sp"]), dict(column=SW_RUN, **COLUMN_TEXT["sw_run"]),
               dict(column=SW_DUTY, hours=DUTY_HOURS, **COLUMN_TEXT["sw_duty"]),
               dict(column=QINT, distinct_values_in_golden=int(np.unique(g[:, col[QINT]]).size), **COLUMN_TEXT["qint"]),
               dict(column=QHALF, distinct_values_in_golden=int(np.unique(g[:, col[QHALF]]).size),
                    **COLUMN_TEXT["qhalf"]),
               dict(column=COMPRESSED, deadband=round(COMPRESS_DEV * params[col[COMPRESSED]]["scale"], 3),
                    **COLUMN_TEXT["compressed"]),
               dict(column="全部量測值", **COLUMN_TEXT["round2"], repeat_ratio_in_golden_top8=top_repeat)]
    s08, s12 = rows_of("S08"), rows_of("S12")
    dd_golden = np.flatnonzero(Dd["seg"] == by_id["S03"])
    dd_gs = dd_golden[mode[dd_golden] == "steady"]
    half = len(dd_gs) // 2
    dd_shift = {nm: round(float((Dd["X"][dd_gs[half:], Dd["col"][nm]].mean() - Dd["X"][dd_gs[:half], Dd["col"][nm]].mean())
                                / Dd["X"][dd_gs[:half], Dd["col"][nm]].std()), 2) for nm in Dd["drift_cols"]}
    return dict(
        file_scenarios=FILE_SCENARIOS, segments=seg_list, sub_scenarios=sub, columns=columns,
        restarts=restarts,
        product_blank_file=dict(file="dirty_L2_prod_blank.xlsx", blank_rows_count=len(blank_rows),
                                blank_rows_first_last=_rng(sorted(blank_rows)),
                                isolated_blank_rows=sorted(blank_rows)[-len(BLANK_HOURS):], **FILE_TEXT["prod_blank"]),
        product_runstop_file=dict(file="dirty_L2_prod_runstop.xlsx", written=code_rows, **FILE_TEXT["prod_runstop"]),
        golden_drift_file=dict(file="dirty_L2_golden_drift.xlsx", drift_columns=Dd["drift_cols"],
                               second_half_minus_first_half_in_sd=dd_shift, **FILE_TEXT["golden_drift"]),
        measured=dict(
            golden_steady_rows=where(golden_steady),
            corr_anchor_partner=dict(golden=corr(golden_steady), small_change_S08=corr(s08), large_change_S12=corr(s12)),
            inside_golden_min_max=dict(S08=inside(s08), S12=inside(s12),
                                       note="每支量測值落在正常段（S03 模式 steady 的列）最小～最大值之內的比例；"
                                            "min_over_params＝最低的那一支（PI1405 有 -9999、不計）"),
            slowdrift_S04_last_hour_in_sd=drift_end,
            t1_group=_t1_group(params),
        ),
        recommended=dict(RECOMMENDED, units_by_column=_units(params)),
        default_flow_prediction=DEFAULT_FLOW,
    )


def _units(params) -> dict:
    """每個參數建議填的單位（依種類；走查時照填，或用主控台設單位表）。和 RECOMMENDED.units 同一套。"""
    return {p["name"]: UNIT[p["kind"]] for p in sorted(params, key=lambda p: p["name"])}


def _t1_group(params) -> dict:
    """「靠 t1 的參數」名單（讀負荷，不看資料）：大幅與小幅關係改變只改 FI1503.PV 對 t1 的負荷，所以它和這群參數的關係
    都會變。走查判 S08、S12 的主因：主因卡前 3 名有 FI1503.PV 或這群裡的任一支（A4 清單 §7 第 1 條）。"""
    rows = [dict(column=p["name"], loading_t1=round(float(p["load"][0]), 3)) for p in params
            if p["name"] not in NON_PV and abs(float(p["load"][0])) >= T1_MIN]
    rows.sort(key=lambda r: (-abs(r["loading_t1"]), r["column"]))
    return dict(threshold=T1_MIN, changed=PARTNER, columns=rows,
                note=f"對潛在因子 t1 的負荷絕對值 ≥ {T1_MIN} 的量測值（含 {PARTNER} 本身）；由產生程式的負荷直接列出")


# 文字（白話；expect＝依目前程式與計畫判準預期系統怎麼反應；basis＝依據；status＝驗證狀態）
P = "trial_first_plan.md"
PROBE = "探針（2026-10-14，891f4f8：直接呼叫 auto_golden 用的函式重現選段，沒走 build 與畫面；畫面 NOT VERIFIED）"
SEGMENT_TEXT = {
    "normal": dict(truth="正常", expect="不該持續告警（每天幾件照實記，C10 的「確定正常的期間」）", basis="計畫 §3.4",
                   status="NOT VERIFIED"),
    "stop": dict(truth="停機（RUN／STOP 寫 STOP）；停機期間照樣有值（固定間隔匯出）：流量接近 0、溫度往 30 降、壓力往低處降",
                 expect="照指南公式標 maintenance → 不評分、不開待辦；若整份選「穩定生產」或沒換成模式欄，這段會被拿去評分",
                 basis="指南 4.1 第 1、5 條；workspace_datasets.applicable_mask（只有 steady 適用）", status="讀程式"),
    "warmup": dict(truth="開機升溫（真的不穩約這麼多小時）；之後才是正常",
                   expect="指南公式把開機後 8 小時標 transition（比真的升溫長，見 restarts）→ 不評分",
                   basis="指南 4.1 第 5 條（2026-10-14 更正的公式）", status="讀程式"),
    "golden": dict(truth="正常、平穩（建模的正常基準段從這裡選；模式 steady 的列）",
                   expect="用「自選連續區間」選這一段（recommended.golden_rows）→ 建模；驗收只剩「偵測力未驗證」時能以效能未驗證啟用",
                   basis="指南 5.3～5.6", status="NOT VERIFIED"),
    "slowdrift": dict(truth=f"正常但慢慢漂移：{DRIFT_N} 支溫度在 36 小時內線性升高到約 {DRIFT_MAIN}×scale（現場視為可接受）",
                      expect="照實記錄：有沒有告警、從第幾小時開始、主因參數是不是這幾支（系統不知道這是可接受的）",
                      basis=f"{P} §3.4「照實記錄、不算通過與否」", status="NOT VERIFIED"),
    "corr_small": dict(truth=f"小幅隱性偏移：{PARTNER} 和 {ANCHOR}（及其他靠 t1 的參數）的關係變弱，相關係數約 0.9 → 0.6；每支都還在正常範圍內",
                       expect="照實記錄抓到幾段（60 筆一段）；抓不到也不算不通過，照 §7.3 第 2 題問使用者",
                       basis=f"{P} §3.4、§7.3 第 2 題", status="NOT VERIFIED"),
    "stuck": dict(truth=f"{STUCK} 保持前值（斷線時 PI 保持最後一個值）6 小時；製程本身正常",
                  expect="檢查點 1 還沒有卡值檢查：照實記會不會開製程待辦、主因參數是不是它（卡值設計的探針：卡 60 筆就會開，NOT VERIFIED on this data）；"
                         "檢查點 2：整條線變灰、指出這支儀表、不開製程待辦",
                  basis=f"{P} §3.4 檢查點 1 髒資料、檢查點 2 第 1 點", status="NOT VERIFIED"),
    "normal_code": dict(truth=f"正常；其中 {CODE_COL} 有 15 分鐘寫 -9999（斷線代碼，見 sub_scenarios X-code）",
                        expect="匯入時預設的無效值代碼 -9999 命中，保存訊息逐參數列出命中筆數；那幾段無法判讀",
                        basis="指南 4.3 第 5、6 步；normalize_frame（宣告的代碼標成 NaN）", status="讀程式；畫面 NOT VERIFIED"),
    "corr_large": dict(truth=f"大幅隱性偏移（同 gen_data）：{PARTNER} 對 t1 的負荷反向，和 {ANCHOR} 的相關係數約 +0.9 → -0.9；每支都還在正常範圍內",
                       expect="必須逐段吻合：這段持續告警、主因參數含 FI1503.PV（或同一群靠 t1 的參數）",
                       basis=f"{P} §3.4 通過標準「埋的大偏移逐段吻合」", status="NOT VERIFIED"),
    "gap": dict(truth="資料中斷 90 分鐘（這段時間沒有列）",
                expect=f"超過停機門檻 {STOP_GAP_MINUTES} 分鐘 → 切段、不跨段評分（C12）；自動建議的乾淨段在這裡斷開",
                basis="sources.segment_starts（SEG_STOP）；workspace_datasets.clean_runs", status="讀程式"),
    "normal_interp": dict(truth="正常；其中 2 小時是線性插補（PI 收不到資料、匯出時兩端連直線；見 X-interp）",
                          expect="系統多半看不出來（每支都在範圍內、關係不變）、不告警；檢查點 2 的卡值檢查也抓不到（值不是同一個）→ 已知限制候選",
                          basis="推論", status="NOT VERIFIED"),
    "normal_shortgap": dict(truth="正常；其中 10 分鐘沒有列（停機門檻以下的掉筆；見 X-shortgap）",
                            expect="不切段，只計數揭露（短缺口）；但自動建議與建模的正常基準段不能跨過它（訊息「…不可跨缺口或 campaign。」）",
                            basis="sources.segment_starts（SEG_SHORT_GAP）；candidate_workspace.training_problems",
                            status="讀程式"),
    "normal_flat_first": dict(truth=f"產品 B 正常（檔案從產品 B 開始）；{FLAT_FIRST} 只在這一段從頭到尾同一個值",
                              expect="見 default_flow_prediction：全選時自動建議擋下並點名不動的參數；照提示取消後自動建議挑這一段（產品 B），讀數要寫「產品 B」",
                              basis="workspace_datasets.auto_golden、_flat_hint（TF-2 (c)(f)）", status=PROBE),
}
SEGMENT_OVERRIDE = {
    "S20": dict(truth="換線生產 B", expect="模型是 A：B 的時段不評分、不開待辦（產線頁照實記）", basis="applicable_mask",
                status="讀程式"),
    "S23": dict(truth="換回 A，乾淨（之後一直正常到檔尾）",
                expect="「換線回來的那一段」表有一列、判定不該是殘留偏移；之後正常期每天幾件持續告警照實記",
                basis="指南 C11", status="NOT VERIFIED"),
}
SUB_TEXT = {
    "stuck": dict(truth="保持前值（卡值）", expect="同 S10"),
    "code": dict(truth="斷線代碼 -9999", expect="同 S11"),
    "interp": dict(truth="全部量測值線性插補（實際沒有資料）", expect="同 S14"),
    "shortgap": dict(truth="10 分鐘沒有列", expect="同 S17"),
    "flat_first": dict(truth="只在最早一段乾淨資料（S00，產品 B）裡不動；其他時候正常變動",
                       expect="全選擋下時被點名；只取消設定值與開關時，自動建議默默跳過 S00 改挑 A；自選 S00 全選建模時擋下"
                              "「訓練參數沒有變異：FIC1101.SP、TI1210.PV、XV1301.ST 在這段從頭到尾同一個值。…」",
                       basis="auto_golden（只在每支都有變化的最早一段裡找）、candidate_workspace.training_problems（TF-2 (f)）",
                       status=PROBE),
}
COLUMN_TEXT = {
    "sp": dict(truth="設定值，整份 150（常數欄）",
               expect="單位表「原檔最小＝最大」；選了的話自動建議擋下並點名、自選時「訓練參數沒有變異：FIC1101.SP …」；指南 4.1 第 8 條：不要選",
               basis="TF-2 (f)", status=PROBE),
    "sw_run": dict(truth="開關（RUN＝1、STOP＝0），每一段穩態裡都不動", expect="同設定值：選了會被點名「沒有變異」",
                   basis="TF-2 (f)", status=PROBE),
    "sw_duty": dict(truth="開關（備用泵輪替，每 30 小時切換 0／1），和製程無關",
                    expect="段內有變化，不會被點名；選了的話切換時刻可能被當成偏移（照實記）；指南 4.1 第 8 條：不要選",
                    basis="推論", status="NOT VERIFIED"),
    "qint": dict(truth="量化到整數（液位）", expect="檢查點 1 沒有特別反應；檢查點 2 看卡值誤判", basis=f"{P} §3.4 檢查點 2",
                 status="NOT VERIFIED"),
    "qhalf": dict(truth="量化到 0.5（分析儀）", expect="同上", basis=f"{P} §3.4 檢查點 2", status="NOT VERIFIED"),
    "compressed": dict(truth="PI 壓縮（死區）後固定間隔匯出：整份是折線", expect="同上（卡值誤判觀察對象）",
                       basis=f"{P} §3.4 檢查點 2", status="NOT VERIFIED"),
    "round2": dict(truth="全部兩位小數；壓力類（數值小）量化最粗、相鄰兩筆常常一樣",
                   expect="檢查點 2「卡值不誤判」用這份資料的正常期量", basis=f"{P} §3.4 檢查點 2", status="NOT VERIFIED"),
}
FILE_TEXT = {
    "prod_blank": dict(truth="停機 S05 整段產品欄空白（現場問卷 Q-D5 問的情況）＋ S09 三格零星空白",
                       expect="保存時擋下「產品 的對象／產品／狀態不可空白。」，不寫列號（照 Excel 篩選找）；檢查點 2（R1.1.3.1-1）之後應寫列號範圍與時間",
                       basis="normalize_frame（欄有空白就擋）；指南 4.3 第 6 步",
                       status="探針（2026-10-14，891f4f8：read_table＋normalize_frame 直接呼叫，訊息原文相符；畫面 NOT VERIFIED）"),
    "prod_runstop": dict(truth="停機期間產品欄寫 STOP、開機後 30 分鐘寫 RUN（某些匯出把狀態寫進產品欄）",
                         expect="不會被擋（系統只擋空白，不認得哪些字是產品）；資料版本的產品多出 RUN、STOP；那幾列本來就是 maintenance／transition，不評分；"
                                "「換線回來」表可能多出列（NOT VERIFIED）。R1.1.3.1-1 的「系統看不懂的代碼」對產品欄抓不到這種情況（讀程式推論）",
                         basis="normalize_frame（只擋空白）",
                         status="探針（2026-10-14，891f4f8：normalize_frame 通過，summary.products＝A、B、RUN、STOP；畫面 NOT VERIFIED）"),
    "golden_drift": dict(truth=f"S03 正常基準段本身有慢漂移：{DRIFT_N} 支溫度 120 小時內線性升高到 {DRIFT_GOLDEN}×scale，S04 再接著升",
                         expect="照實記錄能不能啟用（前後各半：後半整體偏高，驗收的誤報關卡可能擋下「95% 下限 > 5%」）；被擋時照 §7.3 第 1 題問，不先改做法",
                         basis=f"{P} §3.4、§7.3 第 1 題", status="NOT VERIFIED"),
}
FILE_SCENARIOS = [
    dict(file="dirty_L2_mode_over10mb.xlsx", truth="超過 10 MB",
         expect="拖進去或選檔後畫面沒有任何反應（不會出現「檔案已接收」）；上傳框旁固定寫「檔案超過 10 MB 時不會有任何反應：請切成較短期間"
                "或加大取樣間隔；.xlsx 約比 CSV 小三成。」",
         basis="frontend/data_workspace.py UPLOAD_LIMIT_NOTE（TF-2 (e)）", status="讀程式；畫面 NOT VERIFIED"),
    dict(file="dirty_L2_mode_nodim.xlsx", truth="沒有尺寸資訊（openpyxl 讀到的 max_row 是 None）",
         expect="照常讀進來，不再出現英文「'>' not supported…」；讀取比有尺寸的同一份慢（兩次探針約 1.5～1.8 倍）",
         basis="data_workspace.read_table（TF-2 (e) 擇「照常讀」）",
         status="探針（2026-10-14，891f4f8：read_table＋normalize_frame 通過、列數欄數與主檔相同；畫面 NOT VERIFIED）"),
    dict(file="dirty_L2_raw.xlsx", truth="沒有模式欄，只有「狀態」欄（RUN／STOP）",
         expect="把「狀態」選成操作模式欄位 → 保存時擋下「模式僅接受 steady、transition、maintenance；請先確認原始狀態定義。」（不寫列號）；"
                "不選模式欄、「無模式欄位時，這份資料的模式」選「已確認是穩定生產」→ 存得進去，但停機與開機段也會被評分（指南 4.1 第 5 條說"
                "不要這樣選）；正確做法是照指南的 Excel 公式加模式欄（結果＝dirty_L2_mode.xlsx 的「模式」欄）",
         basis="normalize_frame；指南 4.1 第 5 條", status="探針（兩種選法的結果都相符；畫面 NOT VERIFIED）"),
    dict(file="dirty_L2_mode.xlsx", truth="主檔（模式欄＝指南公式的結果）",
         expect="匯得進去；保存訊息逐參數列出 PI1405.PV 命中 -9999 共 15 筆；時間換算核對的第一筆／最後一筆＝files 的 first_time／last_time",
         basis="normalize_frame；指南 4.3", status="探針（normalize_frame 通過、declared_invalid＝{PI1405.PV: 15}；畫面 NOT VERIFIED）"),
    dict(file="（沒有產生）解壓後超過 80 MB、壓縮後在 10 MB 以內的檔",
         truth="上傳還有一道「Excel 解壓後過大」（80 MB）；這份資料 10 MB 時解壓約 69 MB，碰不到，所以沒有產生",
         expect="真實資料的壓縮比不同時可能先碰到這一道（畫面有訊息「Excel 解壓後過大，請分成較小的資料表。」）",
         basis="DataWorkspace.upload", status="NOT VERIFIED（真實資料）"),
]
RECOMMENDED = dict(
    machine="整份資料的固定機台填 L2（檔案沒有機台欄）",
    timezone="Asia/Taipei", sample_seconds="60（--cadence 改了就照改）",
    product_column="產品", mode_column="模式（只有 dirty_L2_raw.xlsx 沒有；那一份見 dirty.file_scenarios 裡 file＝dirty_L2_raw.xlsx 那一項）",
    units="每個參數都要填；隨便填但同一套要一致（例如流量 m3/h、溫度 degC、壓力 bar、液位 %、分析 pH、開關與設定值 unitless）",
    invalid_codes="保留預設 -9999、-99999、99999（PI1405.PV 會命中 -9999）",
    deselect=[SP_COL, SW_RUN, SW_DUTY],
    deselect_why="指南 4.1 第 8 條：設定值、開關不要選。「照預設」那一輪則全選不改（見 default_flow_prediction）",
    golden_rows="自選連續區間：measured.golden_steady_rows（S03 裡模式 steady 的列；產品 A、沒有缺口）；拉桿與讀數寫成 [起:迄]、"
                "不含迄，所以是 [2880:9780]（預設參數時）。緊接著的 S04 是慢漂移，不要拉進去",
)
DEFAULT_FLOW = [
    dict(step="第①關全選（預設，64 欄全勾）→ 第②關自動建議（穩定優先、長度優先都一樣）",
         predict=f"擋下「沒有夠長的乾淨資料可以自動建議：需要一段連續 1,280 筆以上…請改用「自選連續區間」，或匯入更長的資料。」，"
                 f"最後一句點名最早一段夠長的乾淨資料（S00，台灣時間 2026-08-01 00:00～2026-08-02 11:59，列 [0:2160]，產品 B）裡"
                 f"從頭到尾同一個值的參數：{SP_COL}、{FLAT_FIRST}、{SW_RUN}，請在第①關取消勾選後再自動建議",
         basis="workspace_datasets.auto_golden、_flat_hint（TF-2 (f)）", status=PROBE),
    dict(step="照提示取消那 3 個（61 個參數）→ 自動建議",
         predict="挑 S00 整段 [0:2160]（產品 B；這段不到最少列數 1,220 的 2 倍，整段建議、不發「結果不可信」）；讀數要寫「產品 B」。"
                 "照預設建出來的是產品 B 的模型（檔案從 B 開始，§3.4 要測的正是這一點）。後果（讀程式，NOT VERIFIED）：模型的"
                 "適用產品取自訓練列（只有 B），啟用後這條線只評 B，A 的時段（九成以上，含 S12 大幅偏移）都不評分——不擋、但結果錯",
         basis="auto_golden（TF-2 (c)）；demo 建模寫 applicable_products；monitor._scorer_grades", status=PROBE),
    dict(step=f"只取消 {SP_COL}、{SW_RUN}（{FLAT_FIRST} 留著，62 個參數）→ 自動建議",
         predict="跳過 S00（TI1210.PV 在那段不動；畫面不會說為什麼跳過），改在 A 的乾淨段 [2880:11940]（S03 的 steady＋S04 慢漂移）裡找；"
                 "穩定優先、長度優先都退回最前面 1,240 列 [2880:4120]（約 20.7 小時），並發「結果不可信」警告（TF-2 (a) 要照實顯示）",
         basis="auto_golden、adapters.dataframe._auto_select_golden", status=PROBE),
    dict(step=f"照指南 4.1 第 8 條取消設定值與兩個開關（{SP_COL}、{SW_RUN}、{SW_DUTY}；61 個參數）→ 自動建議",
         predict="同上：[2880:4100]（1,220 列，約 20.3 小時，產品 A）＋「結果不可信」；建出來能不能啟用 NOT VERIFIED（乾淨資料的 [0:360] 啟用不了）",
         basis="同上", status=PROBE),
]


def main():
    ap = argparse.ArgumentParser(description="產生檢查點 1 的髒資料（見 README.md「髒資料（檢查點 1）」）")
    ap.add_argument("out", help="輸出資料夾（要先建好；不要放在 repo 裡）")
    ap.add_argument("--set", default="all", choices=["all", "dirty", "speed", "feed"])
    ap.add_argument("--params", type=int, default=64, help="髒資料的參數欄數（含 1 欄設定值、2 欄開關；預設 64）")
    ap.add_argument("--cadence", type=int, default=60, choices=[60, 120], help="取樣間隔秒數（60 或 120）")
    ap.add_argument("--days", type=float, default=None, help="整條時間軸天數（預設：60 秒 45 天、120 秒 90 天）")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--transition-hours", type=float, default=8, help="模式欄公式：開機後幾小時內標 transition（指南例子 8）")
    ap.add_argument("--speed-params", default="22,60", help="速度檔的參數數（逗號分開；各出一份放得進上限的最大列數）")
    ap.add_argument("--rows100k-params", type=int, default=8, help="10 萬列那一份的參數數")
    args = ap.parse_args()
    out = Path(args.out)
    if not out.is_dir():
        raise SystemExit(f"輸出資料夾不存在：{out}（請先建好）")
    repo = HERE.parents[3]
    if out.resolve().is_relative_to(repo.resolve()):
        raise SystemExit("輸出資料夾在 repo 裡；請放到 repo 外（尤其不要放進 data/）")
    if args.days is None:
        args.days = 45 if args.cadence == 60 else 90
    answers = dict(
        generator=dict(script="docs/handoff/tools/trial_sim/gen_dirty.py", args={k: v for k, v in vars(args).items()
                                                                                    if k != "out"},
                       python=sys.version.split()[0], numpy=np.__version__, pandas=pd.__version__,
                       openpyxl=openpyxl.__version__),
        conventions=dict(
            time="台灣當地時間，不寫時差；.xlsx 的「時間」欄是 Excel 日期時間儲存格，CSV 是 YYYY-MM-DD HH:MM:SS 文字",
            rows="rows＝資料列，從 0 起算、不含表頭（＝建模精靈拉桿的列號，一台機台時）；excel_rows＝Excel 列號（表頭在第 1 列，所以＋2）",
            limits=dict(max_bytes=MAX_BYTES, max_rows=MAX_ROWS, unzip_max=UNZIP_MAX, stop_gap_minutes=STOP_GAP_MINUTES,
                        source="data_workspace.py、policy.py（891f4f8 讀程式）"),
            status_words="讀程式＝讀目前程式推得；探針＝直接呼叫專案函式（沒走畫面）；NOT VERIFIED＝要到走查才知道",
            mode_formula=f"模式欄＝指南 4.1 第 5 條的公式（STOP→maintenance；STOP 轉回 RUN 之後 {args.transition_hours} 小時內→transition；其他 RUN→steady）",
        ),
        files=[],
    )
    if args.set in ("all", "dirty"):
        res = dirty(out, args)
        answers["files"] += res["files"]
        answers["dirty"] = dict(n_rows_main=res["n_fit"], n_rows_timeline=res["n_all"],
                                scenarios_end_row=res["events_end_row"], **res["answers"])
    if args.set in ("all", "speed"):
        answers["files"] += speed(out, args)
    if args.set in ("all", "feed"):
        answers["files"].append(feed_d(out))
        answers["feed_D"] = dict(
            file="L1_feed_D.csv", product_d_base="gen_data 的 B 基準值＋[5,3,4,3,5,3,3,-4]×scale",
            truth="A 正常 3 小時 → 換線（A transition 1 小時）→ 產品 D 6 小時（沒建過模）→ D transition 1 小時 → A 正常 3 小時",
            expect="資料管理「套用」的線（宣告產品 A）綁資料夾後放這份：D 的時段不評分、不開待辦；A 的時段照常評分；首頁燈號照實記（R2.1.1-e 還沒做）",
            basis=f"{P} §3.4 檢查點 1 第 10 步；TF-3 (d)", status="NOT VERIFIED",
            start_after_note="綁定時「只收這個時間之後」用預設（建模那份資料的最後一筆）即可：這份從 2026-09-14 00:00 起，晚於 gen_data 的所有檔")
    path = out / "answers.json"
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(answers, fh, ensure_ascii=False, indent=1, default=_json_default)
        fh.write("\n")
    print(f"寫出 {path.name}", flush=True)
    for f in answers["files"]:
        print(f"  {f['file']:<32} {f['rows']:>7,} 列 {f['cols']:>3} 欄 {f['mib']:>6.2f} MiB"
              + (f"  解壓 {f['unzipped_mib']:>5.1f} MiB  max_row={f['openpyxl_max_row']}" if 'unzipped_mib' in f else ""))


def _json_default(x):
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating,)):
        return float(x)
    if isinstance(x, (pd.Timestamp, datetime)):
        return _t(x)
    raise TypeError(type(x))


if __name__ == "__main__":
    main()
