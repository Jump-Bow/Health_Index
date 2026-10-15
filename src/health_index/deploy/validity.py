"""評分前的資料效度檢查（GAP-R1.1.1.2-a，使用者 10/14 Q1 (a)：不動偵測器）。

逐參數的卡值（``stuck``）、整列的資料來源凍結（``frozen_row``）；被標的格子由 ``ValiditySource`` 換成 NaN 交給
``runner.poll_once``，沿用既有「有非有限值 → 這段無法判讀」。純函式：不讀檔，不 import ``policy``、``storage``、
``frontend``、``json``、``sqlite3``（被快取的評分路徑會用到，P3-7 T-CC8a）。規則只看完全相同的數字（``==``），沿用
``detectors.dqi_x.sanity_check`` 的語意，文獻 crossref NOT FOUND（工程規則）。

規則（使用者 10/14 Q2，暫定）：一支儀表連續相同的筆數 ≥ max(5, ceil(倍數 × 它在模型建模用的正常資料〔``health._golden_``〕
裡最長停過的筆數)) → 卡值；正常資料裡整欄沒變過的參數不檢查（分不出卡住或本來就不動）。所有模型參數同時和前一列相同、
連續筆數達到整列的門檻（同一規則，用整列的最長停留）→ 那幾列每一格都是資料來源凍結。連續筆數不在段界、停機、換產品、
輪次、資料管理範圍的邊界歸零（設計 R-1a，跨段累計）；分輪計算靠 ``Flags.state_at`` 的承接值接上。

會被存檔或比對的結果一律只含 JSON 原生型別（``monitor._json`` 用 ``default=str``，numpy 純量會被存成字串，
``np.bool_(False)`` 變成 ``"False"``——非空字串為真）。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Sequence

import numpy as np

RULE = "stuck_v1"            # 規則版本：改規則就改字（進評分摘要 → 新 epoch）
MIN_SAMPLES = 5              # 需求原文的 k（暫定，Q2；P3-6 重校）
DEFAULT_MULTIPLIER = 2.0     # policy.SETTINGS["stuck_multiplier"].default 引用它（不要反過來）
KIND_CODES = {"invalid": 1, "stuck": 2, "frozen_row": 3}   # b2 加 "known_fault": 4；數字大＝顯示優先
KIND_NAMES = {v: k for k, v in KIND_CODES.items()}
QUALITY_KINDS = ("stuck", "frozen_row")                    # 有這些種類才加明細、才改原因句（b2 加 known_fault）
ROW = "*row*"                # 整列規則在門檻與承接紀錄裡的鍵
KIND_ZH = {"stuck": "卡值", "frozen_row": "資料來源凍結", "invalid": "無效值（空白、無效值代碼或超出量測極限）"}


def default_context() -> dict:
    """沒有工作區（舊路徑、單元測試）時的評分設定：預設倍數、沒有例外與宣告（常數，不讀檔）。"""
    return {"rule": RULE, "multiplier": DEFAULT_MULTIPLIER, "exempt": [], "faults": []}


def acceptance_context(snapshot: dict | None) -> dict:
    """建模驗收用：倍數取建模當下的判斷規則快照（``policy.snapshot``，隨模型保存）；不套用例外與宣告（快照沒記，
    驗收才可重現）。舊快照沒有這個鍵 → 預設值。"""
    m = ((snapshot or {}).get("values") or {}).get("stuck_multiplier", DEFAULT_MULTIPLIER)
    return {"rule": RULE, "multiplier": float(m), "exempt": [], "faults": []}


def run_lengths(col) -> np.ndarray:
    """每列「到這一列為止、與前一列完全相同的連續筆數」（1＝自己一個）；兩格都要有限才算相同（NaN 斷開）。"""
    col = np.asarray(col, dtype=float)
    n = len(col)
    same: np.ndarray = np.zeros(n, dtype=bool)
    same[1:] = (col[1:] == col[:-1]) & np.isfinite(col[1:]) & np.isfinite(col[:-1])
    idx = np.arange(n)
    last_break = np.where(~same, idx, 0)
    np.maximum.accumulate(last_break, out=last_break)
    return idx - last_break + 1


def _row_run_lengths(G: np.ndarray) -> np.ndarray:
    n = len(G)
    same: np.ndarray = np.zeros(n, dtype=bool)
    if n > 1:
        same[1:] = np.all((G[1:] == G[:-1]) & np.isfinite(G[1:]) & np.isfinite(G[:-1]), axis=1)
    idx = np.arange(n)
    last_break = np.where(~same, idx, 0)
    np.maximum.accumulate(last_break, out=last_break)
    return idx - last_break + 1


def _rule(longest: int, n: int, m: float) -> dict:
    na = bool(longest >= n)
    return {"k": None if na else int(max(MIN_SAMPLES, math.ceil(m * longest))), "longest": int(longest),
            "not_applicable": na}


def thresholds(bundle: Any, multiplier: float, *, columns: Sequence[str] | None = None) -> dict:
    """每個參數（與整列）的卡值門檻。每次評分算一次，不快取（成本見設計 §7）。

    ``columns``＝資料欄名（與 ``bundle.x_columns`` 同序、同長度；資料流與資料管理的欄名可能和模型欄名不同）。
    沒有訓練列（``health._golden_``）→ 全部不檢查並標 ``no_golden``（設計 R-1a：不退回固定筆數）。"""
    m = float(multiplier)
    if m < 1:
        raise ValueError("卡值倍數不能小於 1")
    model_cols = [str(c) for c in bundle.x_columns]
    cols = list(columns) if columns is not None else model_cols
    if len(cols) != len(model_cols):
        raise ValueError("卡值檢查的資料欄與模型參數個數不同")
    cols = [str(c) for c in cols]
    G = getattr(getattr(bundle, "health", None), "_golden_", None)
    none = {"k": None, "longest": None, "not_applicable": True}
    if G is None or len(G) == 0:
        return {"multiplier": m, "n_train": 0, "columns": {c: dict(none) for c in cols}, "row": dict(none),
                "no_golden": True}
    G = np.asarray(G, dtype=float)
    if G.ndim != 2 or G.shape[1] != len(cols):
        raise ValueError("模型的訓練列與參數個數對不上，無法算卡值門檻")
    n = int(len(G))
    out = {c: _rule(int(run_lengths(G[:, j]).max()), n, m) for j, c in enumerate(cols)}
    return {"multiplier": m, "n_train": n, "columns": out, "row": _rule(int(_row_run_lengths(G).max()), n, m)}


def lookback(th: dict) -> int:
    """資料流沒有承接值時要往前多讀幾列（最大的門檻 − 1；全部不檢查 → 0）。"""
    ks = [int(v["k"]) for v in list((th or {}).get("columns", {}).values()) + [(th or {}).get("row") or {}]
          if v.get("k") is not None]
    return max(ks) - 1 if ks else 0


def _seed_ok(item: Any, first_row: int) -> bool:
    return isinstance(item, dict) and item.get("row") is not None and int(item["row"]) == int(first_row) - 1


@dataclass
class Flags:
    """``flags`` 的結果（列號一律是全域列號：第 ``first_row`` ～ ``first_row + n − 1`` 列）。"""

    columns: list
    first_row: int
    n: int
    kinds: np.ndarray        # (n, p) int8：0＝可用；KIND_CODES
    start: np.ndarray        # (n, p) 該格所屬那串相同值的第一列（全域列號）
    exact: np.ndarray        # (n, p) 起點是否確定
    row_start: np.ndarray    # (n,) 整列相同那串的第一列
    row_exact: np.ndarray    # (n,)
    values: np.ndarray       # (n, p) 原值
    timestamps: list | None  # 長度 n 的資料時間字串
    seed: dict               # 生效的承接值（since_ts 用）

    def _i(self, row: int) -> int:
        i = int(row) - self.first_row
        if i < 0 or i >= self.n:
            raise ValueError(f"第 {row} 列不在資料檢查的範圍內（第 {self.first_row}～{self.first_row + self.n - 1} 列）")
        return i

    def _span(self, start: int, end: int) -> tuple[int, int]:
        s, e = int(start) - self.first_row, int(end) - self.first_row
        if s < 0 or e > self.n or e < s:
            raise ValueError(f"資料檢查只涵蓋第 {self.first_row}～{self.first_row + self.n - 1} 列，"
                             f"不能取第 {start}～{end - 1} 列")
        return s, e

    def kind_at(self, row: int, j: int) -> str | None:
        code = int(self.kinds[self._i(row), int(j)])
        return KIND_NAMES.get(code) if code else None

    def bad(self, start: int, end: int) -> np.ndarray:
        """(end−start, p) 布林：種類是卡值或資料來源凍結（不含原本就是 NaN 的無效值）。"""
        s, e = self._span(start, end)
        return self.kinds[s:e] >= KIND_CODES["stuck"]

    def flagged_rows(self) -> np.ndarray:
        """每列是否有任何卡值／資料來源凍結的格子（驗收的品質側用）。"""
        return (self.kinds >= KIND_CODES["stuck"]).any(axis=1)

    def _ts(self, key: str, start_row: int) -> str | None:
        if start_row < self.first_row:
            return (self.seed.get(key) or {}).get("since_ts")
        i = start_row - self.first_row
        if self.timestamps is None or i >= self.n:
            return None
        return None if self.timestamps[i] is None else str(self.timestamps[i])

    def state_at(self, row: int) -> dict:
        """給下一輪承接（JSON）：每欄 ``{row, start_row, since_ts, value, exact}``、整列 ``{row, start_row, since_ts, exact,
        columns}``。該格（或該列任一格）不是有限值 → 下一列開始的串是確定的（``start_row = row + 1``）。"""
        i = self._i(row)
        out: dict = {}
        finite = np.isfinite(self.values[i])
        for j, c in enumerate(self.columns):
            if not finite[j]:
                out[c] = {"row": int(row), "start_row": int(row) + 1, "since_ts": None, "value": None, "exact": True}
            else:
                s = int(self.start[i, j])
                out[c] = {"row": int(row), "start_row": s, "since_ts": self._ts(c, s),
                          "value": float(self.values[i, j]), "exact": bool(self.exact[i, j])}
        if not finite.all():
            out[ROW] = {"row": int(row), "start_row": int(row) + 1, "since_ts": None, "exact": True,
                        "columns": list(self.columns)}
        else:
            s = int(self.row_start[i])
            out[ROW] = {"row": int(row), "start_row": s, "since_ts": self._ts(ROW, s), "exact": bool(self.row_exact[i]),
                        "columns": list(self.columns)}
        return out

    def detail(self, start: int, end: int) -> dict:
        """``[start, end)`` 內被標的格子（含無效值）：``{欄: {rows, kind, kinds, first_row, last_row, [since_ts,
        since_exact, since_row, value]}}``；最優先的種類是卡值／資料來源凍結時，起點取這一段裡第一個該種類格子所屬那串的
        起點，``value``＝那一格的數值。沒有被標格子 → ``{}``。"""
        s, e = self._span(start, end)
        out: dict = {}
        for j, c in enumerate(self.columns):
            k = self.kinds[s:e, j]
            hit = np.flatnonzero(k > 0)
            if not hit.size:
                continue
            top = int(k.max())
            kind = KIND_NAMES[top]
            counts = {KIND_NAMES[int(code)]: int((k == code).sum()) for code in sorted(set(int(x) for x in k[hit]))}
            item: dict = {"rows": int(hit.size), "kind": kind, "kinds": counts,
                          "first_row": int(self.first_row + s + hit[0]), "last_row": int(self.first_row + s + hit[-1])}
            if kind in QUALITY_KINDS:
                i0 = s + int(np.flatnonzero(k == top)[0])
                if kind == "frozen_row":
                    st, ex, key = int(self.row_start[i0]), bool(self.row_exact[i0]), ROW
                else:
                    st, ex, key = int(self.start[i0, j]), bool(self.exact[i0, j]), c
                item.update(since_ts=self._ts(key, st), since_exact=ex, since_row=st, value=float(self.values[i0, j]))
            out[c] = item
        return out

    def flagged_rows_of(self, column: str, start: int, end: int) -> list[int]:
        s, e = self._span(start, end)
        j = self.columns.index(column)
        return [int(self.first_row + s + i) for i in np.flatnonzero(self.kinds[s:e, j] >= KIND_CODES["stuck"])]


def _runs(same: np.ndarray, first_row: int, seed_ok: np.ndarray, seed_start: np.ndarray,
          seed_exact: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(起點, 起點是否確定)；``same`` 為 (n,) 或 (n, p)，第 0 列已含承接（承接不生效時第 0 列一律 False）。"""
    n = same.shape[0]
    idx = np.arange(n).reshape((n,) + (1,) * (same.ndim - 1))
    brk = np.where(~same, idx, -1)
    last = np.maximum.accumulate(brk, axis=0)
    start = np.where(last >= 0, first_row + last, seed_start)
    exact = np.where(last > 0, True, np.where(last == 0, seed_ok, seed_exact))
    return start.astype(np.int64), exact.astype(bool)


def flags(X, *, columns: Sequence[str], thresholds: dict, ctx: dict, first_row: int = 0,
          timestamps: Sequence[Any] | None = None, seed: dict | None = None) -> Flags:
    """資料第 ``first_row``～``first_row + n − 1`` 列（依時間順序、同一機台）的卡值與資料來源凍結旗標。

    ``seed``＝上一次 ``Flags.state_at(first_row − 1)``：只對 ``row == first_row − 1`` 的欄生效；整列另外要
    ``columns`` 相同才生效（整列連續筆數取決於模型的參數集合）。沒有生效的欄（與整列）從第 ``first_row`` 列重新數、
    起點標「不確定」（看不到前一列，可能更早就開始了）。``ctx["rule"]``：``RULE``；``"none"`` 只給測試用（不標卡值與
    整列，只標原本的 NaN）；其他值 → ValueError。``ctx["exempt"]`` 裡的欄不做逐支卡值（整列照做）。"""
    rule = (ctx or {}).get("rule")
    if rule not in (RULE, "none"):
        raise ValueError(f"不認得的卡值規則：{rule}")
    cols = [str(c) for c in columns]
    X = np.array(X, dtype=float, copy=True)
    if X.ndim != 2 or X.shape[1] != len(cols):
        raise ValueError("卡值檢查的資料欄數與參數清單不同")
    n, p = X.shape
    if timestamps is not None and len(timestamps) != n:
        raise ValueError("卡值檢查的時間欄長度與資料列數不同")
    first_row = int(first_row)
    seed = dict(seed or {})
    F = np.isfinite(X)
    eff = np.array([_seed_ok(seed.get(c), first_row) for c in cols], dtype=bool)
    s_val = np.array([(seed.get(c) or {}).get("value") if eff[j] else None for j, c in enumerate(cols)], dtype=object)
    same = np.zeros((n, p), dtype=bool)
    if n > 1:
        same[1:] = F[1:] & F[:-1] & (X[1:] == X[:-1])
    if n:
        for j in range(p):
            v = s_val[j]
            same[0, j] = bool(eff[j] and v is not None and F[0, j] and X[0, j] == float(v))
    s_start = np.array([int((seed.get(c) or {}).get("start_row", first_row)) if eff[j] else first_row
                        for j, c in enumerate(cols)], dtype=np.int64)
    s_exact = np.array([bool((seed.get(c) or {}).get("exact", False)) if eff[j] else False
                        for j, c in enumerate(cols)], dtype=bool)
    start, exact = _runs(same, first_row, eff[None, :], s_start[None, :], s_exact[None, :])
    seed_row = seed.get(ROW)
    row_eff = bool(_seed_ok(seed_row, first_row) and list((seed_row or {}).get("columns") or []) == cols)
    same_row = same.all(axis=1) if p else np.zeros(n, dtype=bool)
    if n and not row_eff:
        same_row[0] = False
    sr: dict = seed_row if row_eff and isinstance(seed_row, dict) else {}
    r_start, r_exact = _runs(same_row, first_row, np.array(row_eff),
                             np.array(int(sr["start_row"]) if row_eff else first_row),
                             np.array(bool(sr.get("exact", False)) if row_eff else False))
    kinds = np.where(~F, KIND_CODES["invalid"], 0).astype(np.int8)
    if rule == RULE and n:
        col_th = (thresholds or {}).get("columns") or {}
        missing = [c for c in cols if c not in col_th]
        if missing:
            raise ValueError(f"卡值門檻沒有這些欄：{missing}")
        exempt = set(str(c) for c in ((ctx or {}).get("exempt") or []))
        idx: np.ndarray = np.arange(n)[:, None] + first_row
        run = idx - start + 1
        k = np.array([np.inf if col_th[c].get("k") is None or c in exempt else float(col_th[c]["k"]) for c in cols])
        stuck = F & (run >= k[None, :])
        kinds[stuck] = KIND_CODES["stuck"]
        k_row = ((thresholds or {}).get("row") or {}).get("k")
        if k_row is not None:
            run_r = np.arange(n) + first_row - r_start + 1  # 斷開的列（含有 NaN 的列）自己是 1，不會達到門檻
            kinds[run_r >= int(k_row), :] = KIND_CODES["frozen_row"]
    ts = None if timestamps is None else [None if t is None else str(t) for t in timestamps]
    used = {c: seed[c] for j, c in enumerate(cols) if eff[j]}
    if row_eff:
        used[ROW] = seed_row
    return Flags(columns=cols, first_row=first_row, n=int(n), kinds=kinds, start=start, exact=exact,
                 row_start=r_start, row_exact=r_exact, values=X, timestamps=ts, seed=used)


def rebase_state(state: dict, offset: int) -> dict:
    """承接值的列號整批減 ``offset``（接續的新資料流第 0 列接著算，§3.13(4)）；其他鍵（含整列的 ``columns``）照抄。"""
    out = {}
    for key, item in (state or {}).items():
        item = dict(item)
        for f in ("row", "start_row"):
            if item.get(f) is not None:
                item[f] = int(item[f]) - int(offset)
        out[key] = item
    return out


class ValiditySource:
    """包住 ``FrameSource`` 或 ``monitor._View``：``x_slice`` 把被標成卡值／資料來源凍結的格子換成 NaN（複本，原始資料
    不改），交給 ``poll_once`` 判成無法判讀；其他屬性（``y_values_asof``、``frame``…）照原來的資料源。"""

    def __init__(self, inner: Any, flags: Flags):
        self._inner, self._flags = inner, flags
        self.x_columns = tuple(inner.x_columns)          # 模型欄名（poll_once 比對 bundle.x_columns）
        self.source_id = getattr(inner, "source_id", None)  # runner 的 identity 不變（舊 runner 狀態照樣接得上）

    def __len__(self) -> int:
        return len(self._inner)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") or name in ("_inner", "_flags"):
            raise AttributeError(name)
        return getattr(self._inner, name)

    def x_slice(self, start: int, end: int) -> np.ndarray:
        if int(start) < self._flags.first_row:
            raise ValueError(f"資料檢查只涵蓋第 {self._flags.first_row} 列以後，評分範圍不能早於它")
        X = np.array(self._inner.x_slice(start, end), dtype=float)
        if len(X):
            X[self._flags.bad(int(start), int(start) + len(X))] = np.nan
        return X

    def flagged_rows_of(self, column: str, start: int, end: int) -> list[int]:
        return self._flags.flagged_rows_of(column, start, end)

    def detail(self, start: int, end: int) -> dict:
        return self._flags.detail(start, end)


# ---------------------------------------------------------------- 首頁與紀錄用的摘要

def _when(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.astimezone()


def _order(item: dict) -> tuple:
    row = item.get("since_row")
    t = _when(item.get("since_ts"))
    return (0 if row is not None else 1, int(row) if row is not None else 0,
            t.timestamp() if t is not None else float("inf"))


def quality_of(invalid_inputs: dict | None, *, n_columns: int) -> dict | None:
    """一段的明細（資料流 ``{rows, source_refs, kind…}``、時間線、資料管理 ``{source, …, kind…}``；鍵是欄）→ 首頁用的
    ``data_quality``（只有卡值、資料來源凍結；純無效值 → None，首頁照 HEAD 原字）。"""
    items = [(str(k), v) for k, v in (invalid_inputs or {}).items() if isinstance(v, dict)]
    frozen = [v for _k, v in items if v.get("kind") == "frozen_row"]
    if frozen:
        f = min(frozen, key=_order)
        return {"kind": "frozen_row", "columns": [], "n_columns": int(n_columns), "since_ts": f.get("since_ts"),
                "since_exact": bool(f.get("since_exact")), "since_row": f.get("since_row"), "value": None}
    stuck = [(str(v.get("source") or k), v) for k, v in items if v.get("kind") == "stuck"]
    if not stuck:
        return None
    stuck.sort(key=lambda kv: (_order(kv[1]), kv[0]))
    first = stuck[0][1]
    return {"kind": "stuck", "columns": [c for c, _v in stuck], "n_columns": int(n_columns),
            "since_ts": first.get("since_ts"), "since_exact": bool(first.get("since_exact")),
            "since_row": first.get("since_row"),
            "value": float(first["value"]) if len(stuck) == 1 and first.get("value") is not None else None}


def short_time(value: Any) -> str:
    """與 ``monitor._short`` 同寫法：轉本機時區 ``%m/%d %H:%M``；讀不懂原樣；None →「未記錄」（不 import monitor）。"""
    if value is None or str(value).strip() == "":
        return "未記錄"
    dt = _when(value)
    return dt.astimezone().strftime("%m/%d %H:%M") if dt is not None else str(value)


def num(v: Any) -> str:
    return f"{float(v):.10g}"


def duration_text(seconds: Any) -> str | None:
    if seconds is None:
        return None
    s = float(seconds)
    if s < 120 * 60:
        return f"約 {round(s / 60)} 分鐘"
    if s < 48 * 3600:
        return f"約 {round(s / 3600)} 小時"
    return f"約 {s / 86400:.1f} 天"


def _since(dq: dict, fmt: Callable[[Any], Any]) -> str:
    head = "從" if dq.get("since_exact") else "至少從"
    if dq.get("since_ts"):
        return f"{head} {fmt(dq['since_ts'])} 起"
    return f"{head}第 {dq.get('since_row')} 列起"


def _names(columns: Sequence[str]) -> str:
    cols = list(columns)
    return "、".join(cols[:3]) + (f" 等 {len(cols)} 支" if len(cols) > 3 else "")


def quality_text(dq: dict, *, kind: str, fmt: Callable[[Any], Any] = short_time, n_bad: int | None = None,
                 latest_ts: Any = None, ongoing: bool = True) -> str:
    """首頁原因句（``reason``）、建議下一步（``next_step``）、資料流線燈號旁琥珀小字（``notice``）。畫面不自己組字。

    ``ongoing``（只用於 ``notice``）：最後一個評過的段仍是這個無法判讀的段。False（之後已恢復評分，或已換成不含它的
    版本）時不寫「恢復變動之前，之後的段也會無法判讀」——綠燈旁寫這句和燈號打架（驗證者 r1 行為重現；字句待主代理裁定）。"""
    frozen = dq.get("kind") == "frozen_row"
    names = _names(dq.get("columns") or [])
    since = _since(dq, fmt)
    if kind == "reason":
        if frozen:
            return (f"最後一段無法判讀：{dq.get('n_columns')} 個參數同時停在同一個值（{since}），多半是資料來源"
                    "（歷史庫或匯出程式）凍結、不是儀表本身。")
        cols = dq.get("columns") or []
        if len(cols) == 1 and dq.get("value") is not None:
            c = cols[0]
            return (f"最後一段無法判讀：{c} 卡值（同一個值 {num(dq['value'])}，{since}）。{c} 的值恢復變動之前，之後的段也會"
                    "無法判讀。儀表其實正常、或要等料／維修很久時，請製程工程師看產線頁「儀表問題紀錄」的做法。")
        return (f"最後一段無法判讀：{names} 卡值（{since}）。儀表其實正常、或要等料／維修很久時，請製程工程師看產線頁"
                "「儀表問題紀錄」的做法。")
    if kind == "next_step":
        return "請先確認資料來源有沒有在更新" if frozen else f"請儀電確認 {names}（卡值）"
    if kind == "notice":
        head = (f"有 {n_bad} 段無法判讀（最近一段 {fmt(latest_ts)}：" +
                ("全部參數同時不動，多半是資料來源凍結）；" if frozen else f"{names} 卡值）；"))
        if not ongoing:
            return head + "之後的段已恢復評分。"
        if frozen:
            return head + "資料恢復變動之前，之後的段也會無法判讀。"
        return head + f"{names} 的值恢復變動之前，之後的段也會無法判讀。"
    raise ValueError(f"不認得的字句種類：{kind}")


def drill_text(detail: dict, *, n_columns: int, fmt: Callable[[Any], Any] = short_time) -> str:
    """下鑽的 verdict 說明（設計 §3.5-D）。``detail`` 空 → HEAD 原字。"""
    if not detail:
        return "資料缺漏或非有限值"
    parts = []
    frozen = [v for v in detail.values() if isinstance(v, dict) and v.get("kind") == "frozen_row"]
    if frozen:
        f = min(frozen, key=_order)
        parts.append(f"{n_columns} 個參數同時不動（資料來源凍結，{_since(f, fmt)}）")
    for c, v in detail.items():
        if not isinstance(v, dict):
            continue
        name = str(v.get("source") or c)
        kinds = v.get("kinds") or {"invalid": v.get("rows", 0)}
        if v.get("kind") == "stuck":
            parts.append(f"{name} 卡值 {kinds.get('stuck', v.get('rows'))} 筆（同一個值 {num(v['value'])}，"
                         f"{_since(v, fmt)}）" if v.get("value") is not None else
                         f"{name} 卡值 {kinds.get('stuck', v.get('rows'))} 筆（{_since(v, fmt)}）")
        elif kinds.get("stuck"):
            parts.append(f"{name} 卡值 {kinds['stuck']} 筆")
        if kinds.get("invalid"):
            parts.append(f"{name} {kinds['invalid']} 筆無效值")
    return "；".join(parts) or "資料缺漏或非有限值"


def csv_text(invalid_inputs: dict | None) -> str:
    """CSV 一格：``"欄:種類;欄:種類"``（依欄名排序；種類是英文代碼；沒有 kind 的舊明細算 invalid）。"""
    pairs = sorted((str((v or {}).get("source") or k), str((v or {}).get("kind") or "invalid"))
                   for k, v in (invalid_inputs or {}).items())
    return ";".join(f"{c}:{k}" for c, k in pairs)


# ---------------------------------------------------------------- 儀表問題紀錄（設計 R-5）

def _point_ts(pt: dict, *names: str) -> Any:
    for n in names:
        if pt.get(n) is not None:
            return pt[n]
    return None


def _keys(inv: dict) -> dict:
    """一段明細 → {(欄或 None, 種類): 明細}；有任何資料來源凍結 → 只有一個 (None, frozen_row) 鍵。"""
    items = [(str(k), v) for k, v in (inv or {}).items() if isinstance(v, dict)]
    frozen = [v for _k, v in items if v.get("kind") == "frozen_row"]
    if frozen:
        return {(None, "frozen_row"): min(frozen, key=_order)}
    return {(str(v.get("source") or k), str(v.get("kind") or "invalid")): v for k, v in items}


def _earlier(a: Any, b: Any) -> bool:
    ta, tb = _when(a), _when(b)
    return ta is not None and tb is not None and ta < tb


def episodes(points: Sequence[dict], *, previous: Sequence[dict] | None = None, limit: int = 20,
             monitored: Callable[[dict], Any] | None = None, current: dict | None = None) -> dict:
    """依時間順序的時段結果 → 「儀表問題紀錄」``{items, more}``（每筆 ``{column, kind, since_ts, since_exact, since_row,
    end_ts, ongoing, value, rows, end_reason, replaced_by}``）。不評分（``not_applicable``）的點跳過、不中斷紀錄（跨停機與
    換線累計）。換成不含這支儀表的版本（``monitored(點)`` 是集合而且不含它）不是恢復：結束、``end_reason="not_monitored"``。
    ``previous``＝上一輪的 items：進行中的同一筆沿用較早的起點（每輪不變）；``current``（靜態線整份重評）＝目前模型的
    資料欄與版本，上一輪中不在目前模型的欄的紀錄照抄（進行中的改成 not_monitored）。"""
    open_: dict = {}
    done: list = []
    for pt in points:
        if pt.get("status") == "not_applicable":
            continue
        keys = _keys(pt.get("invalid_inputs") or {})
        mon = monitored(pt) if monitored is not None else None
        for key in list(open_):
            if key not in keys:
                rec = open_.pop(key)
                rec["ongoing"] = False
                if key[0] is not None and mon is not None and key[0] not in mon:
                    rec["end_reason"], rec["replaced_by"] = "not_monitored", pt.get("model_label")
                done.append(rec)
        end = _point_ts(pt, "end_ts", "evaluated_at")
        for key, item in keys.items():
            kind = key[1]
            rows = int((item.get("kinds") or {}).get(kind, item.get("rows", 0)) or 0)
            if key in open_:
                open_[key]["end_ts"] = end
                open_[key]["rows"] += rows
                continue
            if kind in QUALITY_KINDS:
                since = (item.get("since_ts"), bool(item.get("since_exact")), item.get("since_row"))
            else:
                since = (_point_ts(pt, "start_ts", "ts"), True,
                         item.get("first_row") if item.get("first_row") is not None else pt.get("start"))
            open_[key] = {"column": key[0], "kind": kind, "since_ts": since[0], "since_exact": since[1],
                          "since_row": None if since[2] is None else int(since[2]), "end_ts": end, "ongoing": True,
                          "value": float(item["value"]) if kind == "stuck" and item.get("value") is not None else None,
                          "rows": rows, "end_reason": None, "replaced_by": None}
    out = done + list(open_.values())
    prev = [dict(p) for p in (previous or []) if isinstance(p, dict)]
    seen: set = set()
    for rec in out:  # 設計 B-15：同一筆（每個鍵最早的一筆）沿用上一輪進行中那筆較早的起點（最早幾段超出回看範圍時不跳）
        key = (rec["column"], rec["kind"])
        if key in seen:
            continue
        seen.add(key)
        p = next((x for x in prev if x.get("ongoing") and (x.get("column"), x.get("kind")) == key), None)
        if p is None:
            continue
        if rec["since_ts"] is None or (_earlier(p.get("since_ts"), rec["since_ts"])
                                       and not _earlier(p.get("end_ts"), rec["since_ts"])):
            rec.update(since_ts=p.get("since_ts"), since_exact=bool(p.get("since_exact")), since_row=p.get("since_row"))
    if current is not None:  # 靜態線：舊版本期間、目前模型沒有的欄 → 照抄（從點算不出來）
        cols = set(current.get("columns") or [])
        for p in prev:
            if p.get("column") is None or p.get("column") in cols:
                continue
            if p.get("ongoing"):
                p.update(ongoing=False, end_reason="not_monitored", replaced_by=current.get("label"))
            out.append(p)
    ongoing = [r for r in out if r.get("ongoing")]
    ended = sorted((r for r in out if not r.get("ongoing")), key=lambda r: _end_key(r.get("end_ts")))
    ordered = ongoing + ended
    return {"items": ordered[:limit], "more": max(0, len(ordered) - limit)}


def _end_key(value: Any) -> tuple:
    """已結束紀錄的排序鍵：結束時間新到舊，沒有時間的排最後。"""
    t = _when(value)
    return (t is None, -(t.timestamp() if t is not None else 0.0))


def quality_summary(points: Sequence[dict], *, thresholds: dict | None, sample_seconds: Any, scope: str,
                    previous: dict | None = None, days: int | None = None,
                    monitored: Callable[[dict], Any] | None = None, current: dict | None = None) -> dict:
    """線狀態的 ``quality``（產線頁「儀表問題紀錄」只讀它，不在頁面重算）。"""
    return {"rule": RULE, "multiplier": thresholds["multiplier"] if thresholds else None, "thresholds": thresholds,
            "sample_seconds": None if sample_seconds is None else float(sample_seconds), "scope": scope, "days": days,
            **episodes(points, previous=(previous or {}).get("items"), monitored=monitored, current=current)}


def quality_since(summary: dict | None) -> dict:
    """進行中紀錄的起點 ``{欄或 ROW: {kind, ts, exact, row}}``（資料流 ``light.quality_since``，首頁原因句每輪不跳）。"""
    out = {}
    for r in (summary or {}).get("items") or []:
        if r.get("ongoing"):
            out[ROW if r.get("column") is None else str(r["column"])] = {
                "kind": r.get("kind"), "ts": r.get("since_ts"), "exact": bool(r.get("since_exact")), "row": r.get("since_row")}
    return out
