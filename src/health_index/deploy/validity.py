"""評分前的資料效度檢查（GAP-R1.1.1.2-a，使用者 10/14 Q1 (a)：不動偵測器）。

逐參數的卡值（``stuck``）、整列的資料來源凍結（``frozen_row``）；被標的格子由 ``ValiditySource`` 換成 NaN 交給
``runner.poll_once``，沿用既有「有非有限值 → 這段無法判讀」。純函式：不讀檔，不 import ``policy``、``storage``、
``frontend``、``json``、``sqlite3``（被快取的評分路徑會用到，P3-7 T-CC8a）。規則只看完全相同的數字（``==``），沿用
``detectors.dqi_x.sanity_check`` 的語意，文獻 crossref NOT FOUND（工程規則）。S1 起，相同數字的一串若是一格一格的階梯（直線補值
加四捨五入、或很慢的單向變化），不算卡值（``stair``；緊鄰樓梯的頭尾兩串有逐格上限）。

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

RULE = "stuck_v2"            # 規則版本：改規則就改字（進評分摘要 → 新 epoch）。S1：直線補值加四捨五入造成的階梯不算卡值
RULE_NOTES = {"stuck_v2": "直線補值加四捨五入造成的「階梯」不再算卡值"}
STAIR_UNIT_TOL = 0.01        # 「正好一格」的相對容差（只為浮點誤差；不給畫面調）
QUANTUM_FLOOR = 1e-9         # 最小單位的浮點殘渣下限（乘 max(1, max|x|)；數值精度常數，不給畫面調）
MIN_SAMPLES = 5              # 需求原文的 k（暫定，Q2；P3-6 重校）
DEFAULT_MULTIPLIER = 2.0     # policy.SETTINGS["stuck_multiplier"].default 引用它（不要反過來）
KIND_CODES = {"invalid": 1, "stuck": 2, "frozen_row": 3}   # b2 加 "known_fault": 4；數字大＝顯示優先
KIND_NAMES = {v: k for k, v in KIND_CODES.items()}
QUALITY_KINDS = ("stuck", "frozen_row")                    # 有這些種類才加明細、才改原因句（b2 加 known_fault）
ROW = "*row*"                # 整列規則在門檻與承接紀錄裡的鍵
KIND_ZH = {"stuck": "卡值", "frozen_row": "資料來源凍結", "invalid": "無效值（空白、無效值代碼或超出量測極限）",
           "stair": "一格一格的慢慢變化（不算卡值）"}   # S1：stair 不是 KIND_CODES 的一種（照常評分）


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


def quantum(g) -> float | None:
    """建模用的正常資料裡不同數值之間最小的差（有限值去重排序後的相鄰差）；比浮點殘渣下限小的差丟掉。
    整欄沒變過、或丟掉後沒有差 → None（這欄不判階梯，照舊判卡值）。S1 D2。"""
    g = np.asarray(g, dtype=float)
    g = g[np.isfinite(g)]
    if g.size < 2:
        return None
    u = np.unique(g)
    d = np.diff(u)
    d = d[d > QUANTUM_FLOOR * max(1.0, float(np.abs(u).max()))]
    return float(d.min()) if d.size else None


def thresholds(bundle: Any, multiplier: float, *, columns: Sequence[str] | None = None) -> dict:
    """每個參數（與整列）的卡值門檻。每次評分算一次，不快取（成本見設計 §7）。

    ``columns``＝資料欄名（與 ``bundle.x_columns`` 同序、同長度；資料流與資料管理的欄名可能和模型欄名不同）。
    沒有訓練列（``health._golden_``）→ 全部不檢查並標 ``no_golden``（設計 R-1a：不退回固定筆數）。
    S1：每欄另存 ``quantum``（最小單位，階梯判斷用；整列不加）。"""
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
        return {"multiplier": m, "n_train": 0, "columns": {c: {**none, "quantum": None} for c in cols}, "row": dict(none),
                "no_golden": True}
    G = np.asarray(G, dtype=float)
    if G.ndim != 2 or G.shape[1] != len(cols):
        raise ValueError("模型的訓練列與參數個數對不上，無法算卡值門檻")
    n = int(len(G))
    out = {c: {**_rule(int(run_lengths(G[:, j]).max()), n, m), "quantum": quantum(G[:, j])} for j, c in enumerate(cols)}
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
    stair: np.ndarray        # (n, p) 布林：S1 本來會判卡值、但是一格一格的階梯（不算卡值，照常評分）
    quantum: list            # 每欄的最小單位（float 或 None＝這欄不判階梯）
    _stair_runs: list        # 每欄的 _StairRuns（承接用；None＝這欄不判階梯）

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

    def _stair_state(self, i: int, j: int) -> dict:
        """S1：第 i 格所屬那串的進來那步、前一串全長、前一串的進來那步（JSON 原生型別；不判階梯的欄一律 0／None／0）。"""
        runs = self._stair_runs[j]
        if runs is None:
            return {"stair_in": 0, "prev_len": None, "prev_in": 0}
        return runs.carry(i)

    def state_at(self, row: int) -> dict:
        """給下一輪承接（JSON）：每欄 ``{row, start_row, since_ts, value, exact, stair_in, prev_len, prev_in}``、整列
        ``{row, start_row, since_ts, exact, columns}``。該格（或該列任一格）不是有限值 → 下一列開始的串是確定的
        （``start_row = row + 1``）。S1 的三個鍵見 ``_stair_state``（該格不是有限值 → 0／None／0）。"""
        i = self._i(row)
        out: dict = {}
        finite = np.isfinite(self.values[i])
        for j, c in enumerate(self.columns):
            if not finite[j]:
                out[c] = {"row": int(row), "start_row": int(row) + 1, "since_ts": None, "value": None, "exact": True,
                          "stair_in": 0, "prev_len": None, "prev_in": 0}
            else:
                s = int(self.start[i, j])
                out[c] = {"row": int(row), "start_row": s, "since_ts": self._ts(c, s),
                          "value": float(self.values[i, j]), "exact": bool(self.exact[i, j]), **self._stair_state(i, j)}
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

    def stair_detail(self, start: int, end: int) -> dict:
        """S1：``[start, end)`` 內有階梯格子（本來會判卡值、但不算）的欄 → ``{欄: {rows, first_row, last_row, since_row,
        since_ts, since_exact, quantum}}``。起點：從這一段裡第一個階梯格子往前找連續的階梯格子，最早一格；一路找到這份
        結果的第一列仍是階梯 → 用那串的起點（可能早於第一列，承接的情況）。沒有 → ``{}``。"""
        s, e = self._span(start, end)
        out: dict = {}
        for j, c in enumerate(self.columns):
            hit = np.flatnonzero(self.stair[s:e, j])
            if not hit.size:
                continue
            i = s + int(hit[0])
            while True:  # 往前找連續的階梯格子（每次只看同一串，不逐格迴圈；Rule 6）
                lo = max(0, int(self.start[i, j]) - self.first_row)
                gap = np.flatnonzero(~self.stair[lo:i, j])
                if gap.size:
                    ib = lo + int(gap[-1]) + 1
                    break
                if lo == 0 or not self.stair[lo - 1, j]:
                    ib = lo
                    break
                i = lo - 1
            if ib == 0:
                st, ex = int(self.start[0, j]), bool(self.exact[0, j])
            else:
                st, ex = self.first_row + ib, True
            out[c] = {"rows": int(hit.size), "first_row": int(self.first_row + s + hit[0]),
                      "last_row": int(self.first_row + s + hit[-1]), "since_row": st, "since_ts": self._ts(c, st),
                      "since_exact": ex, "quantum": self.quantum[j]}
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
    stair = np.zeros((n, p), dtype=bool)
    quanta: list = [None] * p
    stair_runs: list = [None] * p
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
        # S1：一格一格的階梯不算卡值（舊門檻沒有 quantum 鍵 → 這欄不判階梯，與 A7 相同）
        for j, c in enumerate(cols):
            q = col_th[c].get("quantum")
            if q is None:
                continue
            quanta[j] = float(q)
            sd = seed.get(c) if eff[j] else None
            stair_runs[j] = _StairRuns(X[:, j], F[:, j], same[:, j], start[:, j], first_row, float(q),
                                       sd if isinstance(sd, dict) else None)
            stair[:, j] = stair_runs[j].cells(stuck[:, j], run[:, j], float(k[j]))
        kinds[stuck & ~stair] = KIND_CODES["stuck"]
        k_row = ((thresholds or {}).get("row") or {}).get("k")
        if k_row is not None:
            run_r = np.arange(n) + first_row - r_start + 1  # 斷開的列（含有 NaN 的列）自己是 1，不會達到門檻
            frozen = run_r >= int(k_row)
            kinds[frozen, :] = KIND_CODES["frozen_row"]
            stair[frozen, :] = False  # 整列凍結蓋過階梯（S1 §9 第 7 點 (c)）
    ts = None if timestamps is None else [None if t is None else str(t) for t in timestamps]
    used = {c: seed[c] for j, c in enumerate(cols) if eff[j]}
    if row_eff:
        used[ROW] = seed_row
    return Flags(columns=cols, first_row=first_row, n=int(n), kinds=kinds, start=start, exact=exact,
                 row_start=r_start, row_exact=r_exact, values=X, timestamps=ts, seed=used, stair=stair, quantum=quanta,
                 _stair_runs=stair_runs)


def _unit_step(d, q: float) -> np.ndarray:
    """相鄰兩串的差 → +1（正好上一格）／−1（正好下一格）／0（其他；含 NaN）。容差 ``STAIR_UNIT_TOL`` 只為浮點誤差。"""
    tol = STAIR_UNIT_TOL * q
    with np.errstate(invalid="ignore"):
        d = np.asarray(d, dtype=float)
        return np.where(np.abs(d - q) <= tol, 1, np.where(np.abs(d + q) <= tol, -1, 0)).astype(np.int64)


class _StairRuns:
    """S1 D1：一欄（這一段資料）切成一串一串相同的值；只在要用到的串上算「進來那一步、出去那一步、全長」（Rule 6：
    資料雜訊大時幾乎每列一串，整欄逐串算會讓 flags 變慢數倍；逐格只看本來會判卡值的格子）。

    一串相同的值：(a) 進來那一步與出去那一步都正好一格、方向相同（夾在中間）→ 整串；(b) 緊鄰一串「夾在中間、全長達到
    門檻 k」的串、兩串之間那一步就是一格 → 只放行從貼著它那一側算起的前「它的全長＋k」格。全長與位置都含承接之前的列
    （``start`` 是全域列號、``run`` 是全域位置）；這一段最後一串的出去那步還不知道 → 0（不算階梯）。``seed``＝生效的
    承接值（舊承接沒有 S1 的鍵 → 當 0／None：保守，可能判卡值）。"""

    def __init__(self, x: np.ndarray, fin: np.ndarray, same: np.ndarray, start: np.ndarray, first_row: int, q: float,
                 seed: dict | None):
        n = len(x)
        self.x, self.fin, self.start, self.first_row, self.q = x, fin, start, int(first_row), q
        self.rs = np.r_[0, np.flatnonzero(~same[1:]) + 1].astype(np.int64)   # 這一段裡每串的第一列（相對位置）
        self.ends = np.r_[self.rs[1:], n].astype(np.int64)                    # 每串最後一列＋1
        s = seed or {}
        if n and same[0]:                                                       # 第一串接續承接那串
            e0, pl, pe = int(s.get("stair_in") or 0), s.get("prev_len"), int(s.get("prev_in") or 0)
        elif n and s.get("value") is not None and fin[0]:                      # 不接續，但承接那格有值
            e0 = int(_unit_step(np.array([x[0] - float(s["value"])]), q)[0])
            pl = first_row - int(s["start_row"]) if s.get("start_row") is not None else None
            pe = int(s.get("stair_in") or 0)
        else:
            e0, pl, pe = 0, None, 0
        self.e0, self.pl, self.pe = e0, None if pl is None else int(pl), pe

    def e(self, r: np.ndarray) -> np.ndarray:
        """第 r 串的進來那一步（+1／−1／0）；r 超出這一段（出去那步還不知道）→ 0；第 0 串用承接。"""
        r = np.asarray(r, dtype=np.int64)
        out = np.zeros(r.shape, dtype=np.int64)
        ok = (r >= 1) & (r < len(self.rs))
        a = self.rs[r[ok]]
        adj = self.fin[a] & self.fin[a - 1]                                     # 跨 NaN 不算一步
        with np.errstate(invalid="ignore"):
            out[ok] = np.where(adj, _unit_step(self.x[a] - self.x[a - 1], self.q), 0)
        out[r == 0] = self.e0
        return out

    def length(self, r: np.ndarray) -> np.ndarray:
        """第 r 串的全長（第一串接續承接時含之前的列）。"""
        r = np.asarray(r, dtype=np.int64)
        return (self.ends[r] - 1) + self.first_row - self.start[self.rs[r]] + 1

    def cells(self, stuck: np.ndarray, run: np.ndarray, k: float) -> np.ndarray:
        """本來會判卡值的格子裡，屬於階梯的那些（布林，長度＝這一段）。"""
        col: np.ndarray = np.zeros(len(stuck), dtype=bool)
        idx = np.flatnonzero(stuck & self.fin)
        if not idx.size:
            return col
        m = len(self.rs)
        rid = np.searchsorted(self.rs, idx, "right") - 1
        u, back = np.unique(rid, return_inverse=True)
        e, out = self.e(u), self.e(u + 1)                                       # 進來那一步、出去那一步
        L = self.length(u)
        interior = (e != 0) & (e == out)
        has_p = u >= 1
        up = np.where(has_p, u - 1, 0)
        Lp = np.where(has_p, self.length(up), -1 if self.pl is None else self.pl)
        ep = np.where(has_p, self.e(up), self.pe)
        prev_il = (ep != 0) & (ep == e) & (Lp >= k) & (e != 0)                  # 前一串夾在中間而且夠長
        has_n = u + 1 < m
        un = np.where(has_n, u + 1, u)
        Ln = self.length(un)
        next_il = has_n & (out != 0) & (out == self.e(u + 2)) & (Ln >= k)      # 後一串夾在中間而且夠長
        cap_p = Lp + k                                                          # 前一串全長＋k
        cap_n = Ln + k                                                          # 後一串全長＋k
        pos = run[idx]
        rpos = L[back] - pos + 1                                                # 離這串尾端的位置
        ok = interior[back] | (prev_il[back] & (pos <= cap_p[back])) | (next_il[back] & (rpos <= cap_n[back]))
        col[idx[ok]] = True
        return col

    def carry(self, i: int) -> dict:
        """第 i 格（這一段的相對位置）所屬那串：給下一輪承接的三個鍵。"""
        r = int(np.searchsorted(self.rs, i, "right")) - 1
        if r >= 1:
            pl: int | None = int(self.length(np.array([r - 1]))[0])
            pe = int(self.e(np.array([r - 1]))[0])
        else:
            pl, pe = self.pl, self.pe
        return {"stair_in": int(self.e(np.array([r]))[0]), "prev_len": pl, "prev_in": pe}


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

    def stair_detail(self, start: int, end: int) -> dict:
        return self._flags.stair_detail(start, end)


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
        keys = {**_keys(pt.get("invalid_inputs") or {}),  # S1：階梯（stair_inputs）記成另一種紀錄
                **{(str(k), "stair"): v for k, v in (pt.get("stair_inputs") or {}).items() if isinstance(v, dict)}}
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
            if kind in QUALITY_KINDS or kind == "stair":
                since = (item.get("since_ts"), bool(item.get("since_exact")), item.get("since_row"))
            else:
                since = (_point_ts(pt, "start_ts", "ts"), True,
                         item.get("first_row") if item.get("first_row") is not None else pt.get("start"))
            open_[key] = {"column": key[0], "kind": kind, "since_ts": since[0], "since_exact": since[1],
                          "since_row": None if since[2] is None else int(since[2]), "end_ts": end, "ongoing": True,
                          "value": float(item["value"]) if kind == "stuck" and item.get("value") is not None else None,
                          "rows": rows, "end_reason": None, "replaced_by": None}
            if kind == "stair":  # 只在階梯紀錄加（沒有階梯時紀錄逐位元不變）
                open_[key]["quantum"] = item.get("quantum")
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
    ordered = []
    for group in ([r for r in out if r.get("kind") != "stair"], [r for r in out if r.get("kind") == "stair"]):
        # S1：階梯排在同類最後——歷史庫斷一次就有十幾筆，不能把要處理的卡值紀錄擠掉（沒有階梯時排序不變）
        ongoing = [r for r in group if r.get("ongoing")]
        ended = sorted((r for r in group if not r.get("ongoing")), key=lambda r: _end_key(r.get("end_ts")))
        ordered += ongoing + ended
    res = {"items": ordered[:limit], "more": max(0, len(ordered) - limit)}
    cut = sum(1 for r in ordered[limit:] if r.get("kind") == "stair")
    if cut:
        res["more_stair"] = cut
    return res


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
        if r.get("kind") == "stair":  # S1：首頁原因句的起點只給卡值與凍結（同一支同時有兩種紀錄時不被階梯蓋掉）
            continue
        if r.get("ongoing"):
            out[ROW if r.get("column") is None else str(r["column"])] = {
                "kind": r.get("kind"), "ts": r.get("since_ts"), "exact": bool(r.get("since_exact")), "row": r.get("since_row")}
    return out


# ---------------------------------------------------------------- S1：階梯（一格一格的慢慢變化）的紀錄與畫面字句

def _span_of(item: dict) -> tuple[float | None, float]:
    """(起點, 終點) 的 epoch 秒；進行中的終點＝無限遠；讀不懂 → 起點 None（那一筆不算）。"""
    lo, hi = _when(item.get("since_ts")), _when(item.get("end_ts"))
    if lo is None:
        return None, 0.0
    if item.get("ongoing"):
        return lo.timestamp(), math.inf
    return (None, 0.0) if hi is None else (lo.timestamp(), hi.timestamp())


def stair_context(item: dict, items: Sequence[dict], *, thresholds: dict | None, sample_seconds: Any) -> tuple[int, bool]:
    """產線頁卡值那一列的加註（S1 D8，純函式；只對 ``kind == "stuck"`` 有意義，其他回 ``(0, False)``）：
    (同期間別支儀表的階梯紀錄筆數——只在這筆卡值**完全落在**那些階梯時段裡才回，否則 0；同一支緊接著有階梯紀錄)。
    容許＝這支的卡值門檻 k × 取樣間隔（拿不到 → 0）；任一時間讀不懂 → 那一筆不算。"""
    if item.get("kind") != "stuck":
        return 0, False
    try:
        tol = float(((thresholds or {}).get("columns") or {})[item["column"]]["k"]) * float(sample_seconds)
    except (KeyError, TypeError, ValueError):
        tol = 0.0
    lo, hi = _span_of(item)
    if lo is None:
        return 0, False
    S = []
    for it in items:
        if it is item or it.get("kind") != "stair" or it.get("column") == item.get("column"):
            continue
        s_lo, s_hi = _span_of(it)
        if s_lo is not None and s_lo <= hi and lo <= s_hi:  # 期間重疊（進行中＝到無限遠）
            S.append((s_lo, s_hi))
    inside = bool(S) and lo >= min(x for x, _y in S) - tol and hi <= max(y for _x, y in S)
    n = len(S) if inside else 0
    then = False
    if hi != math.inf:
        for it in items:
            if it is item or it.get("kind") != "stair" or it.get("column") != item.get("column"):
                continue
            t = _when(it.get("since_ts"))
            if t is not None and lo <= t.timestamp() <= hi + tol:
                then = True
                break
    return n, then


def stuck_beside_stair(points: Sequence[dict]) -> dict:
    """報告用（S1 D8，純函式）：``{卡值欄: 同時段別支階梯欄數的最大值}``，只收「每一個有這欄卡值的點，都有別支儀表的
    ``stair_inputs``」的欄（卡值完全落在補值時段裡）。"""
    best: dict = {}
    bad: set = set()
    for pt in points:
        stuck = {c for (c, kind) in _keys(pt.get("invalid_inputs") or {}) if kind == "stuck" and c is not None}
        st = {str(c) for c, v in (pt.get("stair_inputs") or {}).items() if isinstance(v, dict)}
        for c in stuck:
            others = st - {c}
            if not others:
                bad.add(c)
            else:
                best[c] = max(best.get(c, 0), len(others))
    return {c: n for c, n in best.items() if c not in bad}


def stair_note(item: dict) -> str:
    q = item.get("quantum")
    step = f"（每格 {num(q)}）" if q is not None else ""
    return (f"同一個值連續好幾筆之後，只往同一個方向變一格{step}，一格一格走。可能是歷史庫缺資料、匯出時用直線補起來又四捨五入，"
            "也可能是製程本身很慢地一路往同一個方向變（例如緩慢漂移）。系統不當成卡值，這支儀表的值照常用來評分"
            "（同一時段若有別支儀表卡值，那個時段仍無法判讀）。")


def stair_alarm_note(started: str) -> str:   # stair 那一列：同期間有沒解除的持續告警
    return (f"同期間有沒解除的持續告警（{started} 起）：這段的值可能是補出來的，告警可能來自補值。請先對照歷史庫的原始紀錄："
            "是補值就以前後真實資料為準；是製程真的在變，就照常處理那件待辦。")


def stair_not_monitored_note(label: str | None) -> str:
    return f"之後改用不含這支儀表的 {label or '版本'}，沒有再檢查它。"


STAIR_HOWTO_TITLE = "看到「一格一格的慢慢變化」：是什麼問題、資料要怎麼處理"
STAIR_WHAT = ("多半不是儀表卡住，而是下面兩種情況之一：(1) 匯出的資料不是量到的原始值——歷史庫在這段時間沒有記錄（或記錄很少），"
              "匯出時用前後兩點連直線補出中間的值，再四捨五入到固定的小數位數；直線很平時，同一個值會連續出現幾十筆，再往上或往下"
              "變一格。(2) 製程本身很慢地一路往同一個方向變，儀表又只顯示到固定的小數位數。舊規則會把它當成卡值、整段變灰；現在這支"
              "儀表的值照常用來評分，只在這裡記一筆。少數情況分不出來：最小單位很粗的儀表（例如只到 0.5 或整數）真的卡住、而卡住前後"
              "剛好同方向各差一格時，也會被記成這一種——所以請照第 1 點用原始紀錄確認。")
STAIR_STEPS = (
    "先確認是哪一種：到歷史庫（或 DCS 趨勢）看這支儀表這段時間的原始紀錄。只有零星幾筆或沒有紀錄＝匯出時補的值（照第 2、3 點）；"
    "一直有紀錄、而且一路往同一個方向慢慢變＝製程真的在變（照第 4 點）；一直有紀錄、而且值都一樣＝真的卡住（照第 5 點）。",
    "是補值時，可以的話請匯出端（歷史庫或匯出程式的負責人）改成：歷史庫沒有資料的時段，數值欄留空白、不要用直線補值（時間與"
    "機台、產品、模式、生產段欄照常填，這幾欄空白會被擋下），並保留原本的小數位數。改了匯出方式之後，建模用的資料也要用新方式"
    "重新匯出、重建基準（建模資料和之後收的資料要用同一種匯出方式）。留空白的時段會照實顯示「無法判讀」。",
    "只能這樣匯出時，照常使用即可，但要知道：補值那段的值是直線算出來的，偏移分數會偏向正常（看不到那段時間開始的偏移）、"
    "分佈那一層可能偏向異常，這段的分數只供參考，判斷請以前後真實資料為準；最小單位很粗的儀表（例如只到 0.5 或整數）卡值檢查"
    "也比較不靈——真的卡住時，模擬估計約 3～5 成會被記成這一種而沒有標卡值（現場未驗證）。",
    "是製程真的在變時，這不是匯出問題，請當成製程變化處理：看這段期間時間線有沒有偏移告警、下鑽看是哪些參數在變。這段期間如果"
    "時間線有偏移告警，或前後真實資料也一路往同一個方向走，也請照這一點處理。",
    "是真的卡住時：系統不會回頭改判，這段的分數與待辦請當成不可信，並請儀電確認這支儀表。",
)


def stuck_near_stair_note(n: int, columns: Sequence[str] | None = None) -> str:
    head = (f"{'、'.join(columns)} 在同一段時間被判卡值（那些時段無法判讀），而同一時段有 {n} 支儀表是一格一格的慢慢變化："
            "這幾支也可能是補值" if columns else
            f"這支的卡值期間完全落在同一期間 {n} 支儀表一格一格慢慢變的時段裡：這支也可能是補值")
    return (head + "（補值的前後兩點四捨五入後剛好同一個值、或往上一格又回來時，系統分不出和卡住的差別）。請先對照歷史庫的原始紀錄："
            "這段沒有紀錄＝補值，不用請儀電；一直有紀錄而且值都一樣＝真的卡住，請儀電確認。")


def stuck_then_stair_note() -> str:
    return ("這支儀表緊接著被記成一格一格的慢慢變化：前面這段卡值可能是同一段補值的開頭（自動監控當時還沒收到後面的資料，"
            "已評過的時段不回頭重評）。請先對照歷史庫的原始紀錄再決定要不要請儀電確認。")


def stair_drill_text(st: dict) -> str:   # 下鑽：這一段有 stair_inputs 時
    names = list(st)
    shown = "、".join(names[:3]) + (f" 等 {len(names)} 支" if len(names) > 3 else "")
    return (f"這段有儀表的值一格一格慢慢變（{shown}；多半是匯出時的直線補值，也可能是製程很慢地往同一個方向變），照常用來評分。"
            "若是補值：補出來的值會讓偏移分數偏向正常、分佈那一層可能偏向異常，這段的分數只供參考，請以前後真實資料為準。"
            "怎麼確認與處理，見產線頁「儀表問題紀錄」。")


STAIR_RULE_TEXT = ("同一個值重複之後，只往同一個方向一格一格變（每次正好變一個最小單位）的「階梯」，多半是直線補值加四捨五入、"
                   "或很慢的單向變化，不算卡值：這一串前後兩次變動都正好一格、方向相同；或緊鄰著這樣一串（那串達到門檻），"
                   "這時只放行「那串的長度＋門檻」那麼多筆，超過的照判卡值。最小單位取建模用的正常資料裡不同數值之間最小的差。")
STAIR_NO_QUANTUM = "最小單位估不出來，這支不判階梯（照舊判卡值）"
