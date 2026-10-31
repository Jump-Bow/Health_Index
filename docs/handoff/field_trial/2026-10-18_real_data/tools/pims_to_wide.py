# -*- coding: utf-8 -*-
"""PI DataLink Excel 匯出檔 → Health_Index 可匯入的寬表 CSV（只用 Python 標準庫，不需 numpy／pandas）。

支援兩種常見的 PI DataLink 版面（同一支程式自動判斷，不靠欄位位置）：
  (1) 整理版（每個點位各自一組「時間欄＋數值欄」，第 1 列描述、第 2 列點位或 Number of Values）
  (2) 原始版（PICompDat／PISampDat／PIAdvCalcDat 等陣列公式；**點位以公式第一個參數指到的儲存格為準**，
      不看數值上方那一格的標籤——實測原始檔的標籤與公式錯位，照標籤會把 A 點位的數值當成 B 點位）

規則（全部確定性、寫進報告，不猜）：
  - 時間：Excel 序號（1900 日期系統）→ 當地時間字串，不加時差（匯入時再選時區）。
  - 對齊：輸出固定間隔 step 秒的格點 g。來源本來就是同間隔（整理版 10 分鐘計算值）→ 每筆對到最近的格點；
    來源比格點密（原始版 10 秒壓縮值）→ 預設（--agg mean）g 的值＝ g ≤ t < g+step 內所有樣本的平均（與 PI「計算值－平均」以
    區間起點標時間的語意相同；實測與整理版同點位比對，中位差 0.002）；--agg interp＝格點當時的內插值（PI「取樣值」語意）。
    來源比格點稀疏（例如化驗值，一天一筆）→ 照原值放進所在的格：取樣時間 t 放在 g ≤ t < g+step 那一列（04:03、04:07 都放
    04:00；不四捨五入到最近一列，免得那一列之前的製程資料含取樣之後的幾分鐘），不平均、不補值，其餘列空白；同一格多筆只放
    最早一筆（PI 文字不算一筆）。寬表的時間範圍只看密集點位（製程資料），再套 --start／--end；範圍外的稀疏樣本不放進寬表。
    沒有任何密集點位（例如 --step 設得比資料間隔小）時停下；稀疏點位不能當 --mode-tag。化驗值也照 --digits 位數輸出；撞格與
    範圍外的原值（時間、數值）在 conversion_report.json，並計筆數。哪幾欄是化驗值，匯入時在資料管理選。既有限制：相鄰間隔的
    中位數比格點密的點位，照 --agg 平均或內插；中位數在格點 ±2% 內的點位對到最近格點（化驗若常在 5 分鐘內複驗會被平均，
    現場不會碰到）。
  - 文字（PI 的錯誤字串，例如「[-11059] No Good Data For Calculation」）→ 空白（無法判讀），逐點位計數。
  - 「Tag not found」整欄 → 這組不輸出，列入報告；「Resize to show all values」→ 該點位資料被截斷，列入報告。
  - 同一點位在不同檔重複 → 不合併、報錯（請使用者決定留哪一份）。既有限制：同一點位分在兩份不重疊期間的檔時，也照這條規則
    整欄不輸出（要合併多期請等之後的資料夾匯入）。
  - 依 --max-mb／--max-rows 依「整天」切檔，每份都符合 Health_Index 匯入上限（預設 9.5 MB、100,000 列）。

用法：
  python pims_to_wide.py 檔案1.xlsx [檔案2.xlsx ...] --out 輸出資料夾 [--step 600] [--agg mean|interp] [--digits 6]
         [--start "YYYY-MM-DD HH:MM"] [--end "YYYY-MM-DD HH:MM"] [--exclude 點位,點位] [--include 點位,點位]
         [--mode-tag 點位 --mode-below 數值 --transition-hours 8] [--product 產品名]
"""
from __future__ import annotations

import argparse
import bisect
import csv
import io
import json
import math
import os
import re
import sys
import time
import zipfile
import xml.etree.ElementTree as ET
from array import array
from collections import Counter, defaultdict
from datetime import datetime, timedelta

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
EPOCH = datetime(1899, 12, 30)
TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-\.:/]*[\-\.][A-Za-z0-9_\-\.:/]*$")  # 例：AB-FIC-101.PV、AB-TIC-205D.MV
PI_FUNC = re.compile(r"PI\w*Dat\w*\(|PIArcVal\(|PIExpVal\(|PITimeDat\(|PIAdvCalc", re.I)
REF_RE = re.compile(r"^(?:(?:'[^']+'|[^!(),]+)!)?\$?([A-Z]{1,3})\$?(\d+)$")
NOT_FOUND = "tag not found"
RESIZE = "resize to show all values"
SPARSE = "比格點稀疏（例如化驗值）：照原值放進所在的格 [g, g+step)，不平均、不補值"  # to_grid 稀疏那一支的對齊方式


def col_index(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n


def col_name(i: int) -> str:
    s = ""
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref: str) -> tuple[str, int]:
    i = 0
    while ref[i].isalpha():
        i += 1
    return ref[:i], int(ref[i:])


def first_arg(formula: str) -> str | None:
    """公式第一個參數（_xll.PICompDat(工作表1!$I$1, ...) → 工作表1!$I$1；"AB-TI-101.PV" → 引號內文字）。"""
    m = PI_FUNC.search(formula or "")
    if not m:
        return None
    rest = formula[m.end():]
    depth, out, quote = 0, [], False
    for ch in rest:
        if ch == '"':
            quote = not quote
        if not quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                if depth == 0:
                    break
                depth -= 1
            elif ch == "," and depth == 0:
                break
        out.append(ch)
    return "".join(out).strip()


class Sheet:
    """串流讀取第一張（或指定）工作表：表頭列文字／公式、每欄數值（列號＋值）與文字計數。"""

    def __init__(self, path: str, sheet: str | None, header_rows: int):
        self.path, self.header_rows = path, header_rows
        z = zipfile.ZipFile(path)
        self.ss = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            self.ss = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in root.iter(NS + "si")]
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels}
        sheets = [(s.get("name"), target[s.get(RNS + "id")]) for s in wb.iter(NS + "sheet")]
        self.sheet_names = [s for s, _ in sheets]
        name, tgt = next(((s, t) for s, t in sheets if sheet is None or s == sheet), (None, None))
        if name is None:
            raise SystemExit(f"找不到工作表 {sheet!r}；這個檔有：{self.sheet_names}")
        self.sheet = name
        part = tgt.lstrip("/")
        part = part if part.startswith("xl/") else "xl/" + part
        self.header: dict[str, dict[int, str | None]] = defaultdict(dict)
        self.formula: dict[str, str] = {}
        self.rows: dict[str, array] = defaultdict(lambda: array("i"))
        self.vals: dict[str, array] = defaultdict(lambda: array("d"))
        self.texts: dict[str, Counter] = defaultdict(Counter)
        self.text_rows: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
        self.last_row = 0
        t0 = time.time()
        with z.open(part) as f:
            for _ev, el in ET.iterparse(f, events=("end",)):
                if el.tag != NS + "row":
                    continue
                rn = int(el.get("r"))
                self.last_row = rn
                for c in el.iter(NS + "c"):
                    col, _ = split_ref(c.get("r"))
                    t, v = c.get("t"), c.find(NS + "v")
                    text = v.text if v is not None else None
                    if t == "s" and text is not None:
                        text = self.ss[int(text)]
                    elif t == "inlineStr":
                        ie = c.find(NS + "is")
                        text = "".join(x.text or "" for x in ie.iter(NS + "t")) if ie is not None else None
                    if rn <= header_rows:
                        fm = c.find(NS + "f")
                        if fm is not None and fm.text:
                            self.formula[col] = fm.text
                        self.header[col][rn] = text
                        continue
                    if text is None or text == "":
                        continue
                    if t in (None, "n"):
                        self.rows[col].append(rn)
                        self.vals[col].append(float(text))
                    else:
                        self.texts[col][text] += 1
                        lst = self.text_rows[col][text]
                        if len(lst) < 3:
                            lst.append(rn)
                el.clear()
        self.seconds = time.time() - t0

    def cell_text(self, col: str, row: int) -> str | None:
        v = self.header.get(col, {}).get(row)
        return None if v is None else str(v).strip()


def looks_time(rows: array, vals: array) -> bool:
    if len(vals) < 2:
        return len(vals) == 1 and 20000 < vals[0] < 80000
    lo, hi = min(vals), max(vals)
    if not (20000 < lo and hi < 80000):
        return False
    bad = sum(1 for a, b in zip(vals, vals[1:]) if b < a)
    return bad == 0


def find_side_table(sh: Sheet) -> dict[str, list[str]]:
    """整理版 A～C 欄的對照表（第 2 列寫 NAME／TAG）：描述 → 點位清單（同描述多個點位時都列出）。"""
    name_col = next((c for c, h in sh.header.items() if (h.get(2) or "").strip().upper() == "NAME"), None)
    tag_col = next((c for c, h in sh.header.items() if (h.get(2) or "").strip().upper() == "TAG"), None)
    if not name_col or not tag_col:
        return {}
    names = {r: t for t, rs in sh.text_rows[name_col].items() for r in rs}
    tags = {r: t for t, rs in sh.text_rows[tag_col].items() for r in rs}
    out: dict[str, list[str]] = defaultdict(list)
    for r, n in names.items():
        if r in tags:
            out[n.strip()].append(tags[r].strip())
    return out


def side_table_full(path: str, sheet: str | None) -> list[tuple[str, str, str]]:
    """對照表完整內容（類別、NAME、TAG），text_rows 只留前 3 列，所以另外讀 A～C 前 200 列。"""
    z = zipfile.ZipFile(path)
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        ss = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in root.iter(NS + "si")]
    out, cat = [], ""
    with z.open("xl/worksheets/sheet1.xml") as f:
        for _ev, el in ET.iterparse(f, events=("end",)):
            if el.tag != NS + "row":
                continue
            rn = int(el.get("r"))
            cells = {}
            for c in el.iter(NS + "c"):
                col, _ = split_ref(c.get("r"))
                if col in ("A", "B", "C"):
                    v = c.find(NS + "v")
                    if v is not None and v.text is not None:
                        cells[col] = ss[int(v.text)] if c.get("t") == "s" else v.text
            el.clear()
            if rn >= 3 and cells.get("B") and cells.get("C"):
                cat = cells.get("A", cat) or cat
                out.append((cat, cells["B"].strip(), cells["C"].strip()))
            if rn > 200:
                break
    return out


class Series:
    def __init__(self, tag, desc, src, tcol, vcol, t, v, errors, notes, how):
        self.tag, self.desc, self.src, self.tcol, self.vcol = tag, desc, src, tcol, vcol
        self.t, self.v, self.errors, self.notes, self.how = t, v, errors, notes, how


def extract(sh: Sheet, side: dict[str, list[str]]) -> tuple[list[Series], list[dict]]:
    series, skipped = [], []
    cols = sorted(set(sh.header) | set(sh.rows) | set(sh.texts), key=col_index)
    used = set()
    for col in cols:
        if col in used:
            continue
        nxt = col_name(col_index(col) + 1)
        tr, tv = sh.rows.get(col, array("i")), sh.vals.get(col, array("d"))
        texts = {k.lower(): n for k, n in sh.texts.get(col, {}).items()}
        formula = sh.formula.get(col)
        if formula and PI_FUNC.search(formula) and (NOT_FOUND in texts or NOT_FOUND in (sh.cell_text(col, 2) or "").lower()):
            arg = first_arg(formula)
            skipped.append(dict(src=os.path.basename(sh.path), tcol=col, vcol=nxt, formula=formula[:120],
                                reason=f"PI 回傳 Tag not found（公式第一個參數 {arg} 指到的儲存格不是點位名稱）"))
            used.update({col, nxt})
            continue
        if formula and PI_FUNC.search(formula) and RESIZE in texts and not len(tv):
            arg = first_arg(formula) or ""
            m = REF_RE.match(arg.replace(" ", ""))
            tag = sh.cell_text(m.group(1), int(m.group(2))) if m else arg
            skipped.append(dict(src=os.path.basename(sh.path), tcol=col, vcol=nxt, formula=formula[:120], tag=tag,
                                reason=f"點位 {tag} 的陣列範圍太小（只顯示 Resize to show all values），檔案裡沒有任何數值"))
            used.update({col, nxt})
            continue
        if not looks_time(tr, tv) or nxt not in sh.rows and nxt not in sh.texts:
            continue
        used.update({col, nxt})
        # ---- 點位名稱：公式參數 > 點位樣式的表頭文字 > 對照表 > 描述原文 ----
        how, tag, desc = "", None, None
        heads = [sh.cell_text(c, r) for r in (1, 2) for c in (col, nxt)]
        heads = [h for h in heads if h and not h.lower().startswith("number of values") and not re.fullmatch(r"-?\d+", h)]
        if formula and PI_FUNC.search(formula):
            arg = first_arg(formula) or ""
            m = REF_RE.match(arg.replace(" ", ""))
            if arg.startswith('"'):
                tag, how = arg.strip('"'), "公式內的點位文字"
            elif m:
                rc, rr = m.group(1), int(m.group(2))
                tag = sh.cell_text(rc, rr)
                how = f"公式第一個參數 ${rc}${rr}"
                label = sh.cell_text(nxt, 1) or sh.cell_text(col, 1)
                if label and tag and label != tag:
                    how += f"（注意：數值上方標籤寫的是 {label}，與公式不同，以公式為準）"
        if not tag:
            tagish = [h for h in heads if TAG_RE.match(h)]
            others = [h for h in heads if not TAG_RE.match(h)]
            desc = others[0] if others else None
            if tagish:
                tag, how = tagish[0], "表頭的點位名稱"
            elif desc and side.get(desc):
                cands = side[desc]
                tag = cands[0]
                how = "對照表（NAME→TAG）" + (f"；同描述有多個點位 {cands}，取第一個" if len(cands) > 1 else "")
            elif desc:
                tag, how = desc, "沒有點位名稱，用描述當欄名"
        if not tag:
            tag, how = f"{os.path.basename(sh.path)}!{nxt}", "表頭空白，用檔名與欄位當欄名"
        if desc is None:
            desc = next((h for h in heads if h != tag and not TAG_RE.match(h)), "")
        # ---- 數值：依列號配對時間與數值 ----
        vr, vv = sh.rows.get(nxt, array("i")), sh.vals.get(nxt, array("d"))
        vmap = dict(zip(vr, vv))
        errors = Counter()
        for text, n in sh.texts.get(nxt, {}).items():
            errors[text] += n
        t_out, v_out = array("d"), array("d")
        for r, x in zip(tr, tv):
            t_out.append(x * 86400.0)
            v_out.append(vmap.get(r, math.nan))
        notes = []
        if any(k.lower() == RESIZE for k in errors) or any(k.lower() == RESIZE for k in sh.texts.get(col, {})):
            notes.append("資料被截斷（PI DataLink 陣列範圍太小：Resize to show all values）")
        declared = sh.cell_text(nxt, 2)
        if declared and re.fullmatch(r"\d+", declared) and int(declared) != len(t_out):
            notes.append(f"PI 回報 {declared} 筆，檔案裡只有 {len(t_out)} 筆")
        series.append(Series(tag, desc or "", os.path.basename(sh.path), col, nxt, t_out, v_out, errors, notes, how))
    return series, skipped


def median_step(t: array) -> float:
    if len(t) < 3:
        return math.nan
    d = sorted(t[i + 1] - t[i] for i in range(0, len(t) - 1, max(1, len(t) // 5000)))
    return d[len(d) // 2]


def to_grid(s: Series, step: float, agg: str = "mean",
            span: tuple[int, int] | None = None) -> tuple[dict[int, float], dict]:
    """→ {格點序號: 值}、統計。格點序號 k 代表時間 k*step（自 Excel 紀元起算的秒數）。span＝寬表的格點範圍 (k0, k1)，只用在
    稀疏點位：範圍外的樣本不放進格點，逐筆（時間、數值）列在 outside_samples。"""
    src = median_step(s.t)
    out: dict[int, float] = {}
    info = dict(source_step_s=round(src, 3) if src == src else None)
    if src == src and abs(src - step) <= 0.02 * step:
        offs, dup = [], 0
        for t, v in zip(s.t, s.v):
            k = int(round(t / step))
            offs.append(t - k * step)
            if k in out:
                dup += 1
            out[k] = v
        info.update(method="對到最近的格點", max_offset_s=round(max(abs(o) for o in offs), 1) if offs else None,
                    duplicate_slots=dup)
    elif src == src and src < step and agg == "interp":
        pts = [(t, v) for t, v in zip(s.t, s.v) if v == v]
        if pts:
            j = 0
            for k in range(int(math.ceil(pts[0][0] / step - 1e-9)), int(math.floor(pts[-1][0] / step + 1e-9)) + 1):
                g = k * step
                while j + 1 < len(pts) and pts[j + 1][0] <= g:
                    j += 1
                (t0, v0), nxt = pts[j], pts[j + 1] if j + 1 < len(pts) else None
                out[k] = v0 if (nxt is None or t0 == g) else v0 + (nxt[1] - v0) * (g - t0) / (nxt[0] - t0)
        info.update(method="格點當時的內插值")
    elif src == src and src < step:
        sums, cnts = defaultdict(float), Counter()
        for t, v in zip(s.t, s.v):
            if v != v:
                continue
            k = int(math.floor(t / step + 1e-9))
            sums[k] += v
            cnts[k] += 1
        out = {k: sums[k] / cnts[k] for k in cnts}
        info.update(method="區間平均 [g, g+step)", samples_per_slot_median=sorted(cnts.values())[len(cnts) // 2] if cnts else 0)
    else:
        # 來源比格點稀疏（例如化驗值，一天一筆）：照原值放進所在的格——取樣時間 t 放在 g ≤ t < g+step 那一列（區間起點，與上面
        # 的區間平均同一種格）。不四捨五入到最近一列：04:07 放到 04:10，那一列之前的製程資料就含取樣之後的 3 分鐘。不平均、
        # 不補值；PI 文字（無法判讀）不算一筆、不占格，只有文字的格＝空白（計入無法判讀格數）。時間欄由小到大（looks_time 已
        # 檢查），同一格先到的就是最早一筆；其餘不放進寬表，時間與數值照實列進報告。span 外（寬表的時間範圍外）的樣本
        # 一筆都不放、不算撞格，逐筆列進報告。
        later, outside = [], []
        for t, v in zip(s.t, s.v):
            t = round(t, 3)  # Excel 序號換成秒有不到 1 微秒的誤差（整點 04:00 會讀成 03:59:59.999999），先去掉再分格
            k = int(t // step)
            if span is not None and not span[0] <= k <= span[1]:
                if v == v:
                    outside.append(dict(time=(EPOCH + timedelta(seconds=t)).strftime("%Y-%m-%d %H:%M:%S"), value=v))
            elif v != v:
                out.setdefault(k, v)
            elif k not in out or out[k] != out[k]:
                out[k] = v
            else:
                later.append(dict(slot=(EPOCH + timedelta(seconds=k * step)).strftime("%Y-%m-%d %H:%M:%S"),
                                  time=(EPOCH + timedelta(seconds=t)).strftime("%Y-%m-%d %H:%M:%S"), value=v))
        info.update(method=SPARSE, collisions=len(later), collision_samples=later)
        if span is not None:
            info.update(outside_range=len(outside), outside_samples=outside)
    return out, info


def fmt(x: float, digits: int) -> str:
    if x != x:
        return ""
    s = f"{x:.{digits}g}"
    if "e" in s or "E" in s:
        s = f"{x:.{digits + 6}f}".rstrip("0").rstrip(".")
    return s


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sheet", default=None)
    ap.add_argument("--header-rows", type=int, default=2)
    ap.add_argument("--step", type=float, default=600.0, help="輸出取樣間隔（秒），預設 600＝10 分鐘")
    ap.add_argument("--agg", choices=("mean", "interp"), default="mean",
                    help="來源比格點密時：mean＝區間 [g, g+step) 平均（預設）；interp＝格點當時的內插值")
    ap.add_argument("--digits", type=int, default=6, help="有效位數（建模檔與之後的檔要一樣）")
    ap.add_argument("--start", default=None, help="只輸出這個當地時間以後（含），例 YYYY-MM-DD HH:MM")
    ap.add_argument("--end", default=None, help="只輸出這個當地時間以前（不含）")
    ap.add_argument("--include", default="", help="只輸出這些點位（逗號分隔）")
    ap.add_argument("--exclude", default="", help="不輸出這些點位（逗號分隔）")
    ap.add_argument("--max-mb", type=float, default=9.5)
    ap.add_argument("--max-rows", type=int, default=100000)
    ap.add_argument("--product", default=None, help="加一欄固定產品名（不給就不加，匯入時在畫面填固定值）")
    ap.add_argument("--mode-tag", default=None, help="依這個點位判斷停機（例：主要進料流量）")
    ap.add_argument("--mode-below", type=float, default=None, help="點位值低於這個數＝maintenance")
    ap.add_argument("--transition-hours", type=float, default=0.0, help="停機恢復後幾小時標 transition")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    t_all = time.time()
    log = {"inputs": [], "series": [], "skipped": [], "args": vars(a)}
    all_series: list[Series] = []
    for path in a.inputs:
        sh = Sheet(path, a.sheet, a.header_rows)
        side = find_side_table(sh)
        ser, skipped = extract(sh, side)
        if any(PI_FUNC.search(f or "") for f in sh.formula.values()):
            labels = {sh.cell_text(c, 1) for c in sh.header} - {None}
            labels = {x for x in labels if TAG_RE.match(x)}
            asked = {x.tag for x in ser} | {k.get("tag") for k in skipped}
            missing = sorted(labels - asked)
            if missing:
                log.setdefault("not_queried", {})[os.path.basename(path)] = missing
                print(f"  第 1 列有 {len(missing)} 個點位名稱沒有任何公式去查（公式參照錯位或沒拉到）：{missing}")
        log["inputs"].append(dict(file=os.path.basename(path), sheet=sh.sheet, sheets=sh.sheet_names, rows=sh.last_row,
                                  parse_seconds=round(sh.seconds, 1), pairs=len(ser), skipped=len(skipped),
                                  side_table=sum(len(v) for v in side.values())))
        log["skipped"] += skipped
        all_series += ser
        print(f"讀取 {os.path.basename(path)}：{sh.last_row:,} 列，{len(ser)} 組點位，略過 {len(skipped)} 組，{sh.seconds:.0f} 秒",
              flush=True)
    inc = {x.strip() for x in a.include.split(",") if x.strip()}
    exc = {x.strip() for x in a.exclude.split(",") if x.strip()}
    by_tag: dict[str, list[Series]] = defaultdict(list)
    for s in all_series:
        by_tag[s.tag].append(s)
    dups = {k: v for k, v in by_tag.items() if len(v) > 1}
    dup_same = {}
    for k, group in dups.items():
        gs = [to_grid(x, a.step, a.agg)[0] for x in group]
        common = set(gs[0]).intersection(*gs[1:])
        diff = max((abs(g[i] - gs[0][i]) for g in gs[1:] for i in common
                    if g[i] == g[i] and gs[0][i] == gs[0][i]), default=math.inf)
        scale = max((abs(gs[0][i]) for i in common if gs[0][i] == gs[0][i]), default=1.0) or 1.0
        dup_same[k] = diff <= 0.01 * scale  # 數值幾乎相同＝同一點位被放了兩次：留第一份
    grids, infos, order, sources = {}, {}, [], {}
    for s in all_series:
        rec = dict(tag=s.tag, desc=s.desc, file=s.src, time_col=s.tcol, value_col=s.vcol, how=s.how, n=len(s.t),
                   text_values=dict(s.errors), notes=list(s.notes))
        skip_dup = False
        if s.tag in dups:
            where = [f"{x.src}!{x.vcol}（{x.desc}）" for x in dups[s.tag]]
            if dup_same[s.tag]:
                skip_dup = dups[s.tag][0] is not s
                rec["notes"].append(f"同一點位出現在 {len(where)} 處 {where}，數值幾乎相同：只輸出第一份"
                                    + ("（這一份未輸出）" if skip_dup else "") + "；請現場確認另一個描述對應的點位")
            else:
                skip_dup = True
                rec["notes"].append(f"同一點位出現在 {len(where)} 處 {where}，數值不同：全部不輸出，請確認點位對應")
        if (inc and s.tag not in inc) or s.tag in exc or skip_dup:
            rec["output"] = False
            log["series"].append(rec)
            continue
        g, info = to_grid(s, a.step, a.agg)
        rec.update(info)
        if len(s.t):
            rec["first"] = (EPOCH + timedelta(seconds=s.t[0])).strftime("%Y-%m-%d %H:%M:%S")
            rec["last"] = (EPOCH + timedelta(seconds=s.t[-1])).strftime("%Y-%m-%d %H:%M:%S")
        vals = [x for x in g.values() if x == x]
        rec["blank_slots"] = sum(1 for x in g.values() if x != x)
        rec["constant"] = len(set(vals)) <= 1
        rec["output"] = True
        grids[s.tag], infos[s.tag], sources[s.tag] = g, rec, s
        order.append(s.tag)
        log["series"].append(rec)
    if not order:
        raise SystemExit("沒有可輸出的點位。")
    # 寬表的時間範圍只看密集點位（製程資料）的格（主代理擇定）：化驗匯出的期間比製程長時，範圍外的化驗沒有製程時窗、組不成批，
    # 放進來只會多出好幾個月製程欄全空白的列。沒有任何密集點位時停下（例如 10 分鐘資料配 --step 300，每個點位都比格點稀疏：
    # 舊版會停，不能默默轉出錯位的表；只有化驗值的寬表在資料管理也配不到製程資料）。
    basis = [g for tag, g in grids.items() if infos[tag]["method"] != SPARSE]
    if not basis:
        hidden = [r["tag"] for r in log["series"] if not r.get("output")]
        text = f"這次輸出的 {len(order)} 個點位都比 --step（{a.step:g} 秒）稀疏，沒有製程點位可以決定寬表的時間範圍"
        if hidden:  # 製程點位可能是被 --include／--exclude 拿掉或重複沒輸出：--step 不一定設錯，不給改 --step 的建議
            text += (f"；另有 {len(hidden)} 個點位沒有輸出（同一點位重複，或 --include／--exclude）：{hidden}。"
                     "要轉出寬表，至少要輸出一個製程點位。")
        else:
            text += "：10 分鐘資料請用 --step 600 或更大；若只匯出了化驗值，請和製程資料的檔一起轉（同一個指令放多個檔）。"
        raise SystemExit(text)
    k0 = min(min(g) for g in basis if g)
    k1 = max(max(g) for g in basis if g)

    def k_of(text):
        dt = datetime.strptime(text.strip(), "%Y-%m-%d %H:%M" if len(text.strip()) <= 16 else "%Y-%m-%d %H:%M:%S")
        return int(math.ceil((dt - EPOCH).total_seconds() / a.step - 1e-9))
    if a.start:
        k0 = max(k0, k_of(a.start))
    if a.end:
        k1 = min(k1, k_of(a.end) - 1)
    # 稀疏點位依寬表實際的範圍（已套 --start／--end）重新放格：範圍外的不放進寬表、逐筆列進報告；撞格、無法判讀格數、整段
    # 固定值只算寬表裡的格。第一筆、最後一筆時間用毫秒捨入後的時間（密集點位照舊）。
    for tag in order:
        rec, s = infos[tag], sources[tag]
        if rec["method"] != SPARSE:
            continue
        grids[tag], info = to_grid(s, a.step, a.agg, (k0, k1))
        rec.update(info)
        rec["first"] = (EPOCH + timedelta(seconds=round(s.t[0], 3))).strftime("%Y-%m-%d %H:%M:%S")
        rec["last"] = (EPOCH + timedelta(seconds=round(s.t[-1], 3))).strftime("%Y-%m-%d %H:%M:%S")
        rec["blank_slots"] = sum(1 for x in grids[tag].values() if x != x)
        rec["constant"] = len({x for x in grids[tag].values() if x == x}) <= 1
        rec["notes"].append("照稀疏規則放：兩筆之間是空白，不是缺資料；若這是製程點位（不是化驗值），--step 可能設得太小，"
                            "或匯入時不要選它當製程參數")
        if info["collisions"]:
            rec["notes"].append(f"同一格有多筆：每格只放最早一筆，另外 {info['collisions']} 筆沒放進寬表"
                                "（時間、數值見 conversion_report.json）")
        if info["outside_range"]:
            rec["notes"].append(f"另有 {info['outside_range']} 筆在寬表的時間範圍之外，沒放進寬表"
                                "（時間、數值見 conversion_report.json）")
    # ---- 模式欄（選用；使用者明確宣告的規則）----
    mode = None
    if a.mode_tag:
        if a.mode_tag not in grids or a.mode_below is None:
            raise SystemExit("--mode-tag 要是輸出的點位，並同時給 --mode-below。")
        if infos[a.mode_tag]["method"] == SPARSE:
            raise SystemExit(f"--mode-tag 的點位 {a.mode_tag} 比格點稀疏（例如化驗值），不能用來判斷停機；"
                             "請用製程點位（例如主要進料流量）。")
        mode, last_stop, trans = {}, None, a.transition_hours * 3600 / a.step
        for k in range(k0, k1 + 1):
            x = grids[a.mode_tag].get(k, math.nan)
            if x != x:
                mode[k] = mode.get(k - 1, "maintenance")  # 判斷點位本身無法判讀時沿用前一筆（寫進報告）
            elif x < a.mode_below:
                mode[k] = "maintenance"
                last_stop = k
            elif last_stop is not None and k - last_stop <= trans:
                mode[k] = "transition"
            else:
                mode[k] = "steady"
    # ---- 寫檔（依整天切；每份 ≤ max_mb、≤ max_rows）----
    header = ["時間"] + (["產品"] if a.product else []) + (["模式"] if mode else []) + order
    per_day = int(round(86400 / a.step))
    parts, buf, rows_in, part_start, written = [], io.StringIO(), 0, None, []
    limit = a.max_mb * 1024 * 1024

    def flush(rows_text, first_k, last_k):
        name = f"wide_{(EPOCH + timedelta(seconds=first_k * a.step)):%Y%m%d}_{(EPOCH + timedelta(seconds=last_k * a.step)):%Y%m%d}.csv"
        path = os.path.join(a.out, name)
        with open(path, "w", encoding="utf-8-sig", newline="") as fo:
            w = csv.writer(fo, lineterminator="\r\n")
            w.writerow(header)
            fo.write(rows_text)
        parts.append(dict(file=name, rows=(last_k - first_k + 1), bytes=os.path.getsize(path),
                          first=(EPOCH + timedelta(seconds=first_k * a.step)).strftime("%Y-%m-%d %H:%M:%S"),
                          last=(EPOCH + timedelta(seconds=last_k * a.step)).strftime("%Y-%m-%d %H:%M:%S")))

    head_bytes = len(("\ufeff" + ",".join(header) + "\r\n").encode("utf-8"))
    day_lines, day_bytes, cur_lines, cur_bytes, cur_first = [], 0, [], head_bytes, None
    k = k0
    while k <= k1:
        day_end = min(k1, k + per_day - 1 - (k % per_day))
        lines = []
        for kk in range(k, day_end + 1):
            ts = (EPOCH + timedelta(seconds=kk * a.step)).strftime("%Y-%m-%d %H:%M:%S")
            row = [ts] + ([a.product] if a.product else []) + ([mode[kk]] if mode else []) + \
                  [fmt(grids[t].get(kk, math.nan), a.digits) for t in order]
            lines.append(",".join(row) + "\r\n")
        text = "".join(lines)
        nb = len(text.encode("utf-8"))
        if cur_lines and (cur_bytes + nb > limit or len(cur_lines) + len(lines) > a.max_rows):
            flush("".join(cur_lines), cur_first, k - 1)
            cur_lines, cur_bytes, cur_first = [], head_bytes, None
        if cur_first is None:
            cur_first = k
        cur_lines += lines
        cur_bytes += nb
        k = day_end + 1
    if cur_lines:
        flush("".join(cur_lines), cur_first, k1)
    log["parts"] = parts
    log["duplicates"] = {k: [f"{x.src}!{x.vcol}" for x in v] for k, v in dups.items()}
    log["seconds"] = round(time.time() - t_all, 1)
    with open(os.path.join(a.out, "conversion_report.json"), "w", encoding="utf-8") as fo:
        json.dump(log, fo, ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, "tag_list.csv"), "w", encoding="utf-8-sig", newline="") as fo:
        w = csv.writer(fo)
        w.writerow(["點位", "描述", "來源檔", "時間欄", "數值欄", "點位判定方式", "原始筆數", "來源間隔秒", "對齊方式",
                    "無法判讀格數", "PI文字值(錯誤)", "整段固定值", "輸出", "備註"])
        for r in log["series"]:
            w.writerow([r["tag"], r["desc"], r["file"], r["time_col"], r["value_col"], r["how"], r["n"],
                        r.get("source_step_s"), r.get("method"), r.get("blank_slots"),
                        "；".join(f"{k}×{v}" for k, v in r["text_values"].items()), r.get("constant"),
                        r.get("output"), "；".join(r["notes"])])
    print(f"輸出 {len(order)} 個點位、{len(parts)} 份檔到 {a.out}（{log['seconds']} 秒）")
    for p in parts:
        print(f"  {p['file']}  {p['rows']:,} 列  {p['bytes'] / 1024 / 1024:.2f} MB  {p['first']} ～ {p['last']}")
    if log["skipped"]:
        print(f"略過 {len(log['skipped'])} 組（Tag not found 等），明細見 conversion_report.json")
    if dups:
        print(f"重複點位 {len(dups)} 個（明細見 tag_list.csv 備註）：{list(dups)}")
    sparse = [tag for tag in order if infos[tag]["method"] == SPARSE]
    if sparse:
        print(f"照稀疏規則放的點位 {len(sparse)} 個（比 --step 稀疏，例如化驗值）：{sparse}。兩筆之間是空白，不是缺資料；"
              "若它們是製程點位（不是化驗值），--step 可能設得太小，或匯入時不要選它們當製程參數。")
    crowded = [r for r in log["series"] if r.get("collisions")]
    if crowded:
        print(f"同一格有多筆的稀疏點位 {len(crowded)} 個（每格只放最早一筆，另外 {sum(r['collisions'] for r in crowded)} 筆"
              f"沒放進寬表，明細見 conversion_report.json）：{[r['tag'] for r in crowded]}")
    beyond = [r for r in log["series"] if r.get("outside_range")]
    if beyond:
        print(f"有樣本在寬表時間範圍之外的稀疏點位 {len(beyond)} 個（共 {sum(r['outside_range'] for r in beyond)} 筆"
              f"沒放進寬表，明細見 conversion_report.json）：{[r['tag'] for r in beyond]}")


if __name__ == "__main__":
    main()
