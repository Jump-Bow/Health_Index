"""G3 生產驗收報告：部署前回答「這個模型能不能上線？」。

第一性原理（docs/plans/deployment_plan.md §6 G3）：交付流程的「驗收」步驟——使用者選定 golden 建模後，須在
**hold-out golden**（與 fit 用的 golden disjoint、同分布）上確認 golden 誤報率 ≤ 目標，並（若有已知事故段）
確認抓得到、且單變數 SPC 對該事故盲。改造桶6 benchmark 的 DoD 結構為**單模型部署 gate**。

誠實邊界（紅隊 P1 揭露）：hold-out 必須是**時間連續**的代表性 golden 段（非平穩段切分會製造假 FPR，桶5 §3.3）；
自相關資料的窗級變異使 per-sample 標準化偏樂觀（health._severity_health docstring）→ 本報告用**實際窗級
告警率**量測（不靠 per-sample 假設），故能誠實反映 P1 融合在自相關下的真實 golden FPR 與 recall。

2026-10 第三步（P0-5，設計 step3 §3）新路徑（傳 ``policy`` 才走）：驗收改在「基準段外的已確認正常資料」上量誤報，
並列基準段內（後半）、段外、已知偏移三組；分段直接用時間線與首頁同一個 helper（``demo._timeline_scope``：換產品、
停機歸零，其他產品不評分），計數與線上 ``poll_once`` 預設相同（讀 bundle 的加強檢查與持續 k，不寫死 False／k=1）。
兩種計法（單次／持續）的計數都存下，誤報判準與啟用關卡只在 ``activation.py``（唯一真相）。不傳 ``policy`` 時
完全走舊路徑（舊口徑：單次、只看基準段後半），舊行為與既有測試不變。
"""

from __future__ import annotations

from dataclasses import dataclass
import warnings

import numpy as np

from ..health import HealthIndex
from . import activation, fwer_rule, validity
from .activation import fpr_lower95, fpr_upper95  # noqa: F401  （對外沿用 acceptance.fpr_upper95 的名稱）
from .bundle import ModelBundle
from .runner import RunnerState, WindowScore, poll_once, resolve_persistence_k
from .sources import FrameSource

TARGET_FPR = activation.TARGET_FPR
OUTSIDE_MAX_WINDOWS = 100  # 段外評分上界（Rule 6）：取完整連續區段到這個段數為止


def split_golden_indices(indices, fit_fraction: float):
    """Split by rank within the selected rows, never by original row arithmetic."""
    indices = np.asarray(indices, dtype=int)
    if not 0 < fit_fraction < 1 or len(indices) < 2:
        raise ValueError("golden requires >=2 rows and a split fraction in (0, 1)")
    count = int(len(indices) * fit_fraction)
    if count == 0 or count == len(indices):
        raise ValueError("empty training/holdout split")
    return indices[:count], indices[count:]


def _runs(indices, length):
    if indices is None:
        return [(0, length)]
    edges = np.r_[0, np.flatnonzero(np.diff(indices) != 1) + 1, length]
    return [(int(s), int(e)) for s, e in zip(edges[:-1], edges[1:]) if e > s]


def _row_runs(rows) -> list[tuple[int, int]]:
    """遞增列號 → 連續區段 [(起, 迄)]（迄不含）。"""
    rows = np.asarray(rows, dtype=int)
    return [(int(rows[s]), int(rows[e - 1]) + 1) for s, e in _runs(rows, len(rows))] if len(rows) else []


def _group_stats(runs, k: int) -> dict:
    """一個驗收群組的計數（設計 §3.2）。

    Args:
        runs: [(該連續區段的 poll_once 輸出, 該區段每列的段號或 None)]，各區段依時間順序。
        k: 持續告警需連續幾段（模型自己的 persistence_k）。

    Returns:
        windows（全部時段）、not_applicable（跨換線／停機或其他產品，不進任何分母）、unavailable、scored（單次口徑
        分母）、single、eligible（可判定持續告警的時段：同一連續區段、同一段號內前面已有 k−1 個有分數的時段；
        k=1 時等於 scored）、persistent、events（持續告警連成的段落數＝會變成幾筆待辦）。
    """
    st = dict(windows=0, not_applicable=0, unavailable=0, scored=0, eligible=0, single=0, persistent=0, events=0)
    for scores, segs in runs:
        grid, prev_persist = _PersistGrid(k), False
        for s in scores:
            st["windows"] += 1
            if s.status in ("not_applicable", "unavailable"):
                st[s.status] += 1
                grid.reset()
                prev_persist = False
                continue
            eligible, new_segment = grid.step(None if segs is None else int(segs[s.start]))
            if new_segment:
                prev_persist = False
            st["scored"] += 1
            st["eligible"] += int(eligible)
            st["single"] += int(bool(s.raw_alarm))
            if s.persisted_alarm:
                st["persistent"] += 1
                st["events"] += int(not prev_persist)
            prev_persist = bool(s.persisted_alarm)
    return st


class _PersistGrid:
    """「可判定持續告警」的累計規則（``_group_stats`` 與 ``decidable_windows`` 共用，評分前後同一套；3e）：
    同一連續區段、同一段號內，前面已有 k−1 個適用時段的時段才可判定；不適用／無法評分的時段、段號改變都歸零。"""

    def __init__(self, k: int):
        self.k = int(k)
        self.reset()

    def reset(self) -> None:
        self.streak, self.prev_seg = 0, None

    def step(self, seg) -> tuple[bool, bool]:
        """一個適用時段（段號 seg）→ (可判定, 是否新段)。"""
        new_segment = self.prev_seg is not None and seg != self.prev_seg
        if new_segment:
            self.streak = 0  # 段號改變（格線剛好落在段界）＝新段，重新累計
        self.prev_seg = seg
        eligible = self.streak >= self.k - 1
        self.streak += 1
        return eligible, new_segment


def decidable_windows(rows, segments, window: int, k: int) -> int:
    """不評分就能算的「可判定持續告警時段數」（3e，設計 step3e §2.3）：與實際驗收同一套格線與累計規則。

    格線：每個連續列區段從自己的第一列起、每 ``window`` 列一段（同 ``_score_group``）；一段跨段號或含 −1（其他產品）
    → 不適用、累計歸零（同 ``poll_once`` 的 ``segments`` 規則）。評分後的 ``eligible`` 只會因無法評分的時段或段外
    100 段上限而**變少**，不會變多；建模時不比對兩者（長歷史資料超過上限時一定不相等）。
    """
    seg = np.asarray(segments)
    w = int(window)
    total = 0
    for a, b in _row_runs(rows):
        grid = _PersistGrid(k)
        for cur in range(a, b - w + 1, w):
            ids = seg[cur:cur + w]
            if ids.min() < 0 or ids.min() != ids.max():
                grid.reset()
                continue
            total += int(grid.step(int(ids[0]))[0])
    return total


@dataclass
class AcceptanceReport:
    """單一模型的部署驗收結果（不適用判準回 None）。"""

    product: str
    window: int
    n_golden_holdout: int
    holdout_golden_fpr: float  # hold-out golden 窗告警率（目標 ≤ target_fpr）
    golden_floor: float  # hold-out golden 最低窗 HI（可移植性餘裕）
    drift_recall: float | None  # 已知事故段窗告警率（None=無事故標記）
    spc_exceedance_excess: float | None  # 事故段相對 golden 的單變數越界增量（低=SPC 盲）
    # gates
    fpr_ok: bool
    recall_ok: bool | None
    spc_blind: bool | None
    # 增量9 #3：Y 側（軟測量品質維度）hold-out golden 誤報率——None=無 Y/觀測不足，不適用（誠實標）
    y_holdout_fpr: float | None = None
    y_fpr_ok: bool | None = None
    # 紅隊 A10：使用者圈 golden 段（非資料集固定真值）→ True。FPR 在使用者選的段上評，若反覆改段直到過
    # gate＝跨次選擇偏誤（p-hacking）→ 須誠實揭露此 FPR 為「選最佳」估計、非獨立 out-of-sample 保證（Option-A）。
    golden_selected_by_user: bool = False
    selection_disclosure: str | None = None
    # 2026-10 第三步（schema 2，新路徑）：全部有預設值，舊建構方式相容；schema 1＝完全走舊路徑。
    schema: int = 1
    groups: dict | None = None  # {"inside": {...}, "outside": {...}}（§3.5）
    primary_group: str | None = None  # 段外可得＝outside，否則 inside
    drift_stats: dict | None = None
    selection_contamination: dict | None = None
    fwer_rule: dict | None = None  # 3b 起由 D1 規則填入
    policy: dict | None = None  # 建模當下的判斷規則快照
    warnings: tuple = ()
    persistence_k: int | None = None
    target_fpr: float = TARGET_FPR
    blockers: tuple = ()  # 建模當下設定下的 activation_blockers（fpr_ok／passed／verdict 由它衍生）
    # 3e（schema 2 上加法，沒有的舊紀錄視為前後各半）：建模方式、SPC 盲對照的基準、品質（Y）側誤報量在哪一組
    fit_plan: dict | None = None
    spc_ref_group: str | None = None  # "training"（整段建模：訓練列）| "inside"（前後各半：基準段後半）
    y_fpr_group: str | None = None  # "outside"（整段建模）| "inside"（前後各半）
    has_y_health: bool | None = None  # 有品質（Y）模型；它在而 y_holdout_fpr 是 None 時畫面寫「未量測」

    def schema2_fields(self) -> dict:
        """schema 2 的驗收紀錄欄位（``activation_blockers`` 與 registry 快照共用同一份）。"""
        return {
            "schema": 2, "target_fpr": self.target_fpr, "window": self.window, "persistence_k": self.persistence_k,
            "groups": self.groups, "primary_group": self.primary_group,
            "selection_contamination": self.selection_contamination, "drift": self.drift_stats,
            "drift_recall": self.drift_recall, "recall_ok": self.recall_ok,
            "y_holdout_fpr": self.y_holdout_fpr, "y_fpr_ok": self.y_fpr_ok,
            "fwer_rule": self.fwer_rule, "policy": self.policy, "warnings": list(self.warnings),
            "fit_plan": self.fit_plan, "spc_ref_group": self.spc_ref_group, "y_fpr_group": self.y_fpr_group,
            "has_y_health": self.has_y_health,
        }

    @property
    def passed(self) -> bool:
        """所有**適用**判準皆通過（selection_disclosure 只誠實標、不當 gate——A10 採揭露非硬擋）。

        schema 2：沒有任何啟用關卡原因（``activation_blockers``）且 SPC 盲不是 False。
        """
        if self.schema == 2:
            return not self.blockers and self.spc_blind is not False
        checks = [self.fpr_ok]
        for c in (self.recall_ok, self.spc_blind, self.y_fpr_ok):
            if c is not None:
                checks.append(c)
        return all(checks)

    def verdict(self) -> str:
        """**逐判準**人類可讀結論（紅隊 B#3：passed=False 須區分 FPR 失敗 vs recall 失敗 vs SPC，
        避免使用者把『校準不足』與『弱 drift 偵測力不足』誤讀為『模型整體爛』）。

        若 golden 為使用者所選（A10），附選擇偏誤揭露——PASS 也要附，避免把 p-hacking 後的 FPR 當全域保證。
        """
        if self.passed:
            base = "PASS：可部署"
        elif self.schema == 2:  # 逐條列啟用關卡原因（與畫面、關卡同一個來源）
            fails = [b["reason"] for b in self.blockers]
            if self.spc_blind is False:
                fails.append("事故其實單變數 SPC 抓得到（非隱性飄移情境）")
            base = "FAIL：" + "；".join(fails)
        else:
            fails = []
            if not self.fpr_ok:
                fails.append(f"golden 誤報率 {self.holdout_golden_fpr} 過高（校準/golden 平穩性不足，非偵測力問題）")
            if self.y_fpr_ok is False:
                fails.append(f"Y 側品質誤報率 {self.y_holdout_fpr} 過高（軟測量在正常段也報品質飄移，X→Y 校準不足）")
            if self.recall_ok is False:
                fails.append(f"事故 recall {self.drift_recall} 偏低（偵測力不足；弱 drift 需更大窗/full-segment 或更強特徵）")
            if self.spc_blind is False:
                fails.append("事故其實單變數 SPC 抓得到（非隱性飄移情境）")
            base = "FAIL：" + "；".join(fails)
        return base + (f"（{self.selection_disclosure}）" if self.selection_disclosure else "")


def _frame_source(X: np.ndarray, x_columns) -> FrameSource:
    import pandas as pd

    return FrameSource(pd.DataFrame(np.asarray(X, dtype=float), columns=list(x_columns)), x_columns)


def _y_holdout_fpr(bundle, G, y_holdout, golden_indices, y_available_rows, w, target_fpr, skip=None):
    """增量9 #3：Y 側在基準段後半的誤報率（新舊路徑共用同一段程式；內容與原本相同）。回 (y_fpr, y_fpr_ok)。
    skip（A7，設計 R-6）＝與 G 同長度的布林：某一段含被標成卡值等的列 → 跳過這一段（品質側不偷用被標的值）。"""
    y_fpr = y_fpr_ok = None
    yh = bundle.y_health
    if yh is not None and y_holdout is not None:
        yH = np.asarray(y_holdout, dtype=float)
        if len(yH) == len(G):
            flags = []
            starts = [i for s, e in _runs(golden_indices, len(G)) for i in range(s, e - w + 1, w)]
            for i in starts:
                if skip is not None and bool(np.asarray(skip)[i:i + w].any()):
                    continue
                yw = yH[i : i + w]
                if y_available_rows is not None:
                    cutoff = golden_indices[i + w - 1] if golden_indices is not None else i + w - 1
                    yw = np.where(np.asarray(y_available_rows)[i:i + w] <= cutoff, yw, np.nan)
                if int(np.isfinite(yw).sum()) >= bundle.config.y_map_min_obs:
                    flags.append(bool(yh.y_flagged(G[i : i + w], yw)))
            if flags:
                y_fpr = float(np.mean(flags))
                y_fpr_ok = bool(y_fpr <= target_fpr)
    return y_fpr, y_fpr_ok


_DISCLOSURE = (
    "FPR 在使用者圈選的 golden 段上量測；若反覆改選 golden 段直到通過＝跨次選擇偏誤(p-hacking)，"
    "此值為『選最佳』估計、非獨立 out-of-sample 保證——保證範圍僅限此段，上線實際 FPR 可能更高"
)


def _full_fit_disclosure(outside: dict) -> str:
    """整段建模時的 A10 揭露（3e 驗證者）：誤報不在所選基準段上量（它全部用於訓練），``_DISCLOSURE`` 的
    「在使用者圈選的 golden 段上量測…保證範圍僅限此段」與事實相反；改寫實際量在哪裡、證據幾段，選擇偏誤警告照留。"""
    return (f"整段建模：所選基準段全部用於訓練，誤報只在基準段外的已確認正常資料上量測（評分 {outside.get('scored')} 段，"
            f"其中可判定持續告警 {outside.get('eligible')} 段）；若反覆改選基準段直到通過＝跨次選擇偏誤(p-hacking)，"
            "此值為『選最佳』估計、非獨立 out-of-sample 保證，上線實際 FPR 可能更高")


def acceptance_report(
    bundle: ModelBundle,
    golden_holdout: np.ndarray,
    *,
    target_fpr: float = 0.05,
    window: int | None = None,
    drift: np.ndarray | None = None,
    spc_blind_max: float = 0.15,
    compute_fwer: bool = True,
    persistence_k: int = 1,
    y_holdout: np.ndarray | None = None,
    golden_selected_by_user: bool = False,
    golden_indices=None,
    drift_indices=None,
    y_available_rows=None,
    groups: dict | None = None,
    segments: np.ndarray | None = None,
    policy: dict | None = None,
    x_all: np.ndarray | None = None,
    timestamps=None,
    selection_contamination: dict | None = None,
    fit_plan: dict | None = None,
) -> AcceptanceReport:
    """對已建模型在 hold-out golden（+選配事故段）評估部署 gate。

    ``policy`` 為 None＝舊路徑（本 docstring 以下各參數的原意）。**舊口徑（單次、只看基準段後半）待清理**：
    它與使用者裁決的持續口徑相互矛盾（Rule 7），UI 不再使用，已登記 backlog 移除；下方 A11「驗收刻意用 k=1、
    線上 FPR ≤ 驗收」的說法只對舊路徑成立。

    新路徑（2026-10 第三步，傳 ``policy``）：``groups={"inside": 列號, "outside": 列號或 None, "drift": 列號或 None}``
    是 ``x_all``（整份資料的 X）的列號；``segments`` 是時間線同一個 helper 的段號（-1＝不適用）；``policy`` 是建模
    當下的判斷規則快照。評分一律讀 bundle 的加強檢查與持續 k（與線上 ``poll_once`` 預設相同）。
    3e：``fit_plan``（``plan_fit`` 的結果）決定主要群組、SPC 盲對照的基準與品質（Y）側量在哪一組；整段建模時
    ``groups["inside"]`` 為空、``groups["spc_ref"]`` 是訓練列中真值正常的列，``y_holdout``／``y_available_rows``
    對齊段外列。沒有 ``fit_plan`` 視為前後各半。

    Args:
        bundle: 已建並驗證的模型 bundle。
        golden_holdout: 與 fit 用 golden disjoint 的同分布 golden（時間連續代表性段）。
        target_fpr: golden 窗告警率上限（部署 gate）。
        window: 窗長（None→bundle.config.drift_window）。
        drift: 選配已知事故段（有則評 recall 與 SPC 盲）。
        spc_blind_max: 事故段相對 golden 的單變數越界增量上限（低於＝SPC 盲，隱性）。
        compute_fwer: 是否含 AC-6 FWER（is_alarm∨fwer_alarm，與線上 runner 同口徑）。
        persistence_k: 驗收用單窗即計（=1）以量**原始窗 FPR**，不被 persistence 遮蔽。**口徑分工（紅隊 A11，
            刻意非 bug）**：驗收用 k=1（量最保守的原始窗誤報率），線上 runner 用 persistence_k≥2（濾單窗毛刺、
            降實際誤報）→ 兩者數字不同是**設計分工**（驗收更嚴），非脫鉤；線上實際 FPR ≤ 驗收報告的原始窗 FPR。
        golden_selected_by_user: golden 段是否由使用者圈選（非資料集固定真值）。True→附選擇偏誤揭露
            （A10）：FPR 在使用者選段上評，反覆改段直到過 gate＝跨次 p-hacking → 此 FPR 為「選最佳」估計、
            非獨立 out-of-sample 保證。採 Option-A 誠實揭露（不硬擋）。

    Returns:
        AcceptanceReport。
    """
    if policy is not None:
        return _acceptance_report_v2(
            bundle, x_all=x_all, groups=groups or {}, segments=segments, policy=policy, target_fpr=target_fpr,
            window=window, spc_blind_max=spc_blind_max, y_holdout=y_holdout, y_available_rows=y_available_rows,
            golden_selected_by_user=golden_selected_by_user, timestamps=timestamps,
            selection_contamination=selection_contamination, fit_plan=fit_plan)
    hi = bundle.health
    w = int(window or bundle.window or bundle.config.drift_window)
    cols = bundle.x_columns
    G = np.asarray(golden_holdout, dtype=float)

    def score_runs(values, indices):
        scores = []
        for start, end in _runs(indices, len(values)):
            part, _ = poll_once(bundle, _frame_source(values[start:end], cols), RunnerState(), window=w,
                                persistence_k=persistence_k, compute_fwer=compute_fwer)
            scores.extend(part)
        return scores
    gscores = score_runs(G, golden_indices)
    if any(s.status == "unavailable" for s in gscores):
        raise ValueError("holdout contains unavailable windows; acceptance cannot be evaluated")
    if gscores:
        fpr = float(np.mean([s.raw_alarm for s in gscores]))
        floor = float(min(s.health_index for s in gscores))
    else:
        fpr, floor = float("nan"), float("nan")

    recall = spc_excess = None
    recall_ok = spc_blind = None
    if drift is not None:
        D = np.asarray(drift, dtype=float)
        dscores = score_runs(D, drift_indices)
        if any(s.status == "unavailable" for s in dscores):
            raise ValueError("drift contains unavailable windows")
        if dscores:
            recall = float(np.mean([s.raw_alarm for s in dscores]))
            recall_ok = recall > 0.5
            # SPC 盲：事故段相對 golden in-sample 底噪的單變數越界增量（高維安全，比照 benchmark 桶3b）
            gmean, gstd = G.mean(axis=0), G.std(axis=0) + 1e-9
            exc = lambda A: float((np.abs(A - gmean) > 3 * gstd).any(axis=1).mean())  # noqa: E731
            spc_excess = exc(D) - exc(G)
            spc_blind = bool(spc_excess < spc_blind_max)

    # 增量9 #3：Y 側品質維度在 hold-out golden 的誤報率（軟測量在正常段也報品質飄移＝X→Y 校準不足）。
    # 只在有 y_health 且窗內 Y 觀測足夠時可評；稀疏 Y/無 Y → None（不適用，誠實標，比照 recall）。
    y_fpr, y_fpr_ok = _y_holdout_fpr(bundle, G, y_holdout, golden_indices, y_available_rows, w, target_fpr)

    # A10：使用者選段時附選擇偏誤揭露（Option-A 誠實標，不影響 passed）。
    disclosure = _DISCLOSURE if golden_selected_by_user else None

    return AcceptanceReport(
        product=bundle.product,
        window=w,
        n_golden_holdout=int(len(G)),
        holdout_golden_fpr=round(fpr, 4) if np.isfinite(fpr) else fpr,
        golden_floor=round(floor, 4) if np.isfinite(floor) else floor,
        drift_recall=None if recall is None else round(recall, 4),
        spc_exceedance_excess=None if spc_excess is None else round(spc_excess, 4),
        fpr_ok=bool(np.isfinite(fpr) and fpr <= target_fpr),
        recall_ok=recall_ok,
        spc_blind=spc_blind,
        y_holdout_fpr=None if y_fpr is None else round(y_fpr, 4),
        y_fpr_ok=y_fpr_ok,
        golden_selected_by_user=bool(golden_selected_by_user),
        selection_disclosure=disclosure,
    )


def _score_group(bundle, x_all, rows, w, segments, *, cap=None, bad=None):
    """依連續區段逐段 poll_once（每段從自己的第一列起算格線，與資料管理 score_runs 相同）。

    cap：最多評幾段；超過時依時間順序取**完整**的連續區段（不拆區段，持續計數才不被切斷）；第一個區段本身就
    超過時只取它的前段（前段的計數不受截斷影響），否則會一段都評不到。
    回傳 (runs=[(scores, 段號)], 實際評分的列區段, 全部段數, 是否截斷, 收到的警告)。
    bad（A7，設計 R-6）＝與 x_all 同形狀的布林（True＝被標成卡值等的格子）；給了就在複本把它們設成 NaN 再評（只有段外
    群組傳：使用者選的正常段與真值偏移段不檢查卡值，免得建不了模型）。
    """
    cols = bundle.x_columns
    spans = _row_runs(rows)
    total = sum((b - a) // w for a, b in spans)
    capped = False
    if cap is not None and total > cap:
        kept = []
        n = 0
        for a, b in spans:
            m = (b - a) // w
            if n + m > cap:
                if not kept:
                    kept.append((a, a + cap * w))
                break
            kept.append((a, b))
            n += m
        spans, capped = kept, True
    runs, caught = [], []
    for a, b in spans:
        seg = None if segments is None else np.asarray(segments)[a:b]
        with warnings.catch_warnings(record=True) as rec:
            warnings.simplefilter("always")
            xs = x_all[a:b]
            if bad is not None:
                xs = np.array(xs, dtype=float, copy=True)
                xs[np.asarray(bad)[a:b]] = np.nan
            part, _ = poll_once(bundle, _frame_source(xs, cols), RunnerState(), window=w, segments=seg)
        caught += [str(r.message) for r in rec if issubclass(r.category, RuntimeWarning)]
        runs.append((part, seg))
    return runs, spans, total, capped, caught


def _group_dict(source, rows, spans, stats, timestamps):
    rows = np.asarray(rows, dtype=int)
    span = None
    if timestamps is not None and len(rows):
        span = [str(timestamps.iloc[int(rows[0])]), str(timestamps.iloc[int(rows[-1])])]
    return {"source": source, "rows": int(len(rows)), "row_runs": [[a, b] for a, b in _row_runs(rows)],
            "evaluated_runs": [[a, b] for a, b in spans], "time_span": span, **stats}


def _acceptance_report_v2(bundle, *, x_all, groups, segments, policy, target_fpr, window, spc_blind_max,
                          y_holdout, y_available_rows, golden_selected_by_user, timestamps,
                          selection_contamination, fit_plan=None) -> AcceptanceReport:
    """新路徑（設計 §3.1–§3.6）：段內（基準段後半）、段外（已確認正常、扣掉整段選段）、已知偏移三組。

    段內與偏移群組出現無法評分的時段＝使用者選的資料有問題，沿用舊行為拋錯；段外常是整段歷史，無法評分的
    時段排除、計數並揭露，不讓整個驗收失敗。誤報判準只在 activation.activation_blockers。
    3e（設計 step3e §3）：整段建模（``fit_plan["mode"] == "full"``）時沒有段內，段內群組標「不適用」（計數全 None）；
    主要群組由 ``activation.choose_primary`` 決定（與切換門檻同一個判斷）；SPC 盲對照以訓練列中真值正常的列訂基準；
    品質（Y）側改量段外（只在實際評分的段外區段上，與段外 100 段上限一致）。
    """
    if x_all is None:
        raise ValueError("新口徑驗收需要整份資料的 X（x_all）")
    w = int(window or bundle.window or bundle.config.drift_window)
    k = resolve_persistence_k(bundle)
    notes: list[str] = list((getattr(bundle, "fwer_rule", None) or {}).get("warnings") or [])  # D1 校準警告併入揭露
    mode = (fit_plan or {}).get("mode") or "half"
    inside_rows = np.asarray(groups.get("inside", []), dtype=int)
    if mode == "full":
        if len(inside_rows):
            raise ValueError("整段建模沒有基準段內的驗收資料（inside 必須是空的）")
        in_scores: list[WindowScore] = []
        inside: dict = {"source": "full_fit", "rows": 0, "row_runs": [], "evaluated_runs": [], "time_span": None,
                        **{key: None for key in ("windows", "not_applicable", "unavailable", "scored", "eligible",
                                                 "single", "persistent", "events")}}
    else:
        in_runs, in_spans, _, _, caught = _score_group(bundle, x_all, inside_rows, w, segments)
        notes += caught
        in_scores = [s for part, _ in in_runs for s in part]
        if any(s.status == "unavailable" for s in in_scores):
            raise ValueError("holdout contains unavailable windows; acceptance cannot be evaluated")
        inside = _group_dict("holdout_in_selection", inside_rows, in_spans, _group_stats(in_runs, k), timestamps)
    scored_in = [s for s in in_scores if s.status not in ("not_applicable", "unavailable")]
    fpr = float(np.mean([bool(s.raw_alarm) for s in scored_in])) if scored_in else float("nan")
    his = [float(s.health_index) for s in scored_in if s.health_index is not None]
    floor = float(min(his)) if his else float("nan")

    out_rows = groups.get("outside")
    o_spans: list = []
    if out_rows is None:
        if mode == "full":
            raise ValueError("整段建模需要基準段外的已確認正常資料")
        outside: dict = {"source": "unavailable", "rows": None, "row_runs": None, "time_span": None,
                         "windows": None, "not_applicable": None, "unavailable": None, "scored": None,
                         "eligible": None, "single": None, "persistent": None, "events": None, "capped": False,
                         "includes_clean_reentry": None}
    else:
        out_rows = np.asarray(out_rows, dtype=int)
        # A7（設計 R-6）：段外才做卡值檢查；倍數取傳進來的 policy（＝存進模型快照的那一份；不另加 validity=，§11 D15）
        vctx = validity.acceptance_context(policy)
        vf = validity.flags(x_all, columns=list(bundle.x_columns),
                            thresholds=validity.thresholds(bundle, vctx["multiplier"]), ctx=vctx)
        flagged_rows = vf.flagged_rows()
        o_runs, o_spans, total, capped, caught = _score_group(bundle, x_all, out_rows, w, segments,
                                                              cap=OUTSIDE_MAX_WINDOWS, bad=vf.bad(0, len(x_all)))
        notes += caught
        outside = _group_dict("truth_normal", out_rows, o_spans, _group_stats(o_runs, k), timestamps)
        neg = np.flatnonzero(np.asarray(segments) < 0) if segments is not None else np.array([], dtype=int)
        outside["includes_clean_reentry"] = bool(len(neg) and len(out_rows) and out_rows.max() > neg.min())
        outside["capped"] = bool(capped)
        if capped:
            outside["windows_total"] = int(total)
            notes.append(f"段外共 {total} 段，只評了前 {outside['windows']} 段（避免建模等太久）。")
        if outside["unavailable"]:
            notes.append(f"段外有 {outside['unavailable']} 段無法評分（資料缺值、儀表卡值或算不出分數），已排除，不算進誤報分母。")
    primary = activation.choose_primary(mode, outside.get("eligible"), inside.get("eligible"),
                                        outside["source"] != "unavailable")

    drift_rows = groups.get("drift")
    recall = spc_excess = None
    recall_ok = spc_blind = None
    drift_stats = None
    G = x_all[inside_rows] if len(inside_rows) else np.empty((0, x_all.shape[1]))
    # SPC 盲對照的基準：前後各半＝段內（基準段後半）；整段建模＝訓練列中真值正常的列（現場管制線本來就由基準段訂）
    spc_rows = np.asarray(groups.get("spc_ref", []), dtype=int) if mode == "full" else inside_rows
    G_spc = x_all[spc_rows] if len(spc_rows) else np.empty((0, x_all.shape[1]))
    if drift_rows is not None:
        drift_rows = np.asarray(drift_rows, dtype=int)
        d_runs, _, _, _, caught = _score_group(bundle, x_all, drift_rows, w, segments)
        notes += caught
        d_scores = [s for part, _ in d_runs for s in part]
        if any(s.status == "unavailable" for s in d_scores):
            raise ValueError("drift contains unavailable windows")
        st = _group_stats(d_runs, k)
        evaluated = [s for s in d_scores if s.status != "not_applicable"]
        first = next((i + 1 for i, s in enumerate(evaluated) if s.persisted_alarm), None)
        drift_stats = {"rows": int(len(drift_rows)), "row_runs": [[a, b] for a, b in _row_runs(drift_rows)],
                       "windows": st["windows"], "scored": st["scored"], "single": st["single"],
                       "eligible": st["eligible"], "persistent": st["persistent"], "first_persistent_window": first}
        if st["scored"]:
            recall = st["single"] / st["scored"]  # 偵測力沿用單次窗告警率 > 0.5 的定義（Rule 3）
            recall_ok = recall > 0.5
            if len(G_spc):
                D = x_all[drift_rows]
                gmean, gstd = G_spc.mean(axis=0), G_spc.std(axis=0) + 1e-9
                exc = lambda A: float((np.abs(A - gmean) > 3 * gstd).any(axis=1).mean())  # noqa: E731
                spc_excess = exc(D) - exc(G_spc)
                spc_blind = bool(spc_excess < spc_blind_max)

    if mode == "full":  # 使用者裁決 Q-3e-2：品質（Y）側改在段外的已確認正常資料上量（只看實際評分的段外區段）
        y_rows = np.asarray(out_rows, dtype=int)
        keep: np.ndarray = np.zeros(len(y_rows), dtype=bool)
        for a, b in o_spans:
            keep |= (y_rows >= a) & (y_rows < b)
        y_vals = None if y_holdout is None else np.asarray(y_holdout, dtype=float)[keep]
        y_av = None if y_available_rows is None else np.asarray(y_available_rows)[keep]
        y_fpr, y_fpr_ok = _y_holdout_fpr(bundle, x_all[y_rows[keep]], y_vals, y_rows[keep], y_av, w, target_fpr,
                                         skip=flagged_rows[y_rows[keep]])
    else:
        y_fpr, y_fpr_ok = _y_holdout_fpr(bundle, G, y_holdout, inside_rows, y_available_rows, w, target_fpr)
    report = AcceptanceReport(
        product=bundle.product, window=w, n_golden_holdout=int(len(inside_rows)),
        holdout_golden_fpr=round(fpr, 4) if np.isfinite(fpr) else fpr,
        golden_floor=round(floor, 4) if np.isfinite(floor) else floor,
        drift_recall=None if recall is None else round(recall, 4),
        spc_exceedance_excess=None if spc_excess is None else round(spc_excess, 4),
        fpr_ok=False, recall_ok=recall_ok, spc_blind=spc_blind,
        y_holdout_fpr=None if y_fpr is None else round(y_fpr, 4), y_fpr_ok=y_fpr_ok,
        golden_selected_by_user=bool(golden_selected_by_user),
        selection_disclosure=(None if not golden_selected_by_user
                              else _full_fit_disclosure(outside) if mode == "full" else _DISCLOSURE),
        schema=2, groups={"inside": inside, "outside": outside}, primary_group=primary, drift_stats=drift_stats,
        selection_contamination=selection_contamination, fwer_rule=getattr(bundle, "fwer_rule", None), policy=policy,
        warnings=tuple(dict.fromkeys(notes)), persistence_k=int(k), target_fpr=float(target_fpr),
        fit_plan=fit_plan, spc_ref_group="training" if mode == "full" else "inside",
        y_fpr_group="outside" if mode == "full" else "inside", has_y_health=bundle.y_health is not None,
    )
    criteria = activation.criteria_from_values((policy or {}).get("values") or {})
    report.blockers = tuple(activation.activation_blockers(report.schema2_fields(), criteria))
    report.fpr_ok = activation.fpr_ok(list(report.blockers))  # 建模當下設定下的紀錄；畫面與關卡即時重算
    return report


def acceptance_from_dataset(
    name: str,
    *,
    holdout_frac: float = 0.5,
    target_fpr: float = 0.05,
    window: int | None = None,
    created_at: str = "acceptance",
    compute_fwer: bool | None = None,
    features: list[str] | None = None,
    golden=None,
    return_bundle: bool = False,
    product: str | None = None,
    policy: dict | None = None,
    _fit_mode: str | None = None,
    **build_kwargs,
) -> AcceptanceReport | tuple[AcceptanceReport, ModelBundle]:
    """便利：用公開資料集做**時間連續 hold-out 驗收**——golden 前段 fit、後段驗 FPR；drift_mask 段評 recall。

    時間連續 split（非隨機）以保自相關結構（block-aware 的前提，紅隊；亦避免桶5 §3.3 非平穩假象）。
    features：監控特徵子集（None→全用）——與建模子集對齊，使 FAIL gate 驗的是實際上線的子集模型。
    return_bundle：一併回傳實際通過評估的模型；部署者不得再把 hold-out 加回重訓。
    golden：使用者選的 golden 規格（(s,e)/bool mask/'auto'/比例；None→用資料集真值 golden_mask）。**驗收即驗
        實際要上線的模型**——使用者圈一段更平穩的 golden 時，FPR 在該段上評（解決固定 golden_mask 含非平穩
        尾段→恆 FAIL 的脫鉤；季節性/時序資料如 steel/tep_tp 靠此選平穩段過關）。**A10 誠實標**：傳 golden（使用者
        選段）→ 報告附 selection_disclosure，揭露此 FPR 為使用者選段上的估計、反覆改段過 gate＝p-hacking 偏誤。
    compute_fwer：只用於舊路徑（None→True，與改前相同）。
    policy：建模當下的判斷規則快照（``policy.snapshot``）。給了就走新口徑（2026-10 第三步；見模組說明）：段內＝
        基準段後半中真值正常且模型適用的列；段外＝真值正常、模型適用、不在整段選段內的列；偏移＝真值偏移且不在
        選段內的列。沒有真值（``drift_mask is None``）時段外不可得、主要群組退回段內並在報告標明。加強檢查由 D1 規則
        （``fwer_rule.decide``，3b）在擬合後決定，判定與設定快照寫進模型（``bundle.fwer_rule``／``policy_snapshot``），
        驗收就在這個模型上跑（評分讀 ``bundle.compute_fwer``），所以新路徑不接受 compute_fwer（兩個值並存就是兩個真相）。
        **3e（使用者裁決 Q1 (e)，設計 step3e §2–§3）**：建模前先用 ``plan_fit``（只看真值標記與時間分段、不擬合）決定
        建模方式：段外「已確認正常、模型適用、不在選段內」的資料至少有 ``activation.MIN_BLOCKABLE_WINDOWS`` 段可判定
        持續告警、而且選段只含一種產品 → **整段建模**（整段選段訓練，誤報只在段外量，段內不適用）；否則維持前後各半。
        真值在這裡**只**決定「整段 vs 前半」這一個二選一（Rule 7 明確例外：第三步 §3.1「真值只用來評估」的措辭待修正）；
        不決定用哪些列、不改選段、不排除任何訓練列（選段內的已知偏移列照樣進訓練，只揭露）。建模方式隨驗收紀錄
        保存（``fit_plan``）。整段建模後加強檢查仍沒開時**不**改回前後各半（使用者裁決 Q-3e-1；一次建模只擬合一次）。
    _fit_mode：僅供測試與研究的私有參數（``"auto"``＝預設、``"half"``＝強制前後各半，紀錄標 ``forced_half``）；
        舊路徑不接受（建模方式只能有一個來源），不提供強制整段（段外不足時整段等於沒有誤報驗收）。
    """
    if policy is not None and compute_fwer is not None:
        raise ValueError("加強檢查由 D1 規則決定，不接受 compute_fwer")
    if policy is None and _fit_mode is not None:
        raise ValueError("建模方式只在新口徑（policy）由 plan_fit 決定；舊路徑不接受 _fit_mode")
    if policy is None:
        compute_fwer = True if compute_fwer is None else compute_fwer
    from .bundle import build_bundle

    fr, gt, cols, gm = _golden_select(name, golden, features, **build_kwargs)
    plan = None
    if policy is not None:
        plan, fit_idx, hold_idx = _plan_rows(fr, gt, gm, window=window, policy=policy, holdout_frac=holdout_frac,
                                             mode=_fit_mode or "auto")
    else:
        fit_idx, hold_idx = split_golden_indices(np.flatnonzero(gm), holdout_frac)
    Xfit = fr.iloc[fit_idx][cols].to_numpy()
    Xhold = fr.iloc[hold_idx][cols].to_numpy()
    Xdrift = fr.loc[np.asarray(gt.drift_mask), cols].to_numpy() if gt.drift_mask is not None else None
    # 增量9 #3：驗收一併 fit Y 健康（與部署同口徑），使 gate 涵蓋品質維度——含品質飄移/Y 校準爛的模型不再 PASS。
    from ..interface import Y_VALUE

    y_health = y_hold = None
    y_available_rows = avail_all = None
    # 2026-10 P1-7（監控設計 §5.4，根因修正）：Y 一筆觀測都沒有時不建 Y 時鐘。有時區的資料配全空的 y_timestamp 時，
    # 全 NaT 的可得時間沒有時區，與有時區的取樣時間比較會拋 TypeError；沒有 Y 本來就不會建品質模型，結果不變。
    if Y_VALUE in fr.columns and np.isfinite(fr[Y_VALUE].to_numpy(dtype=float)).any():
        ysrc = FrameSource(fr, cols, y_value=Y_VALUE, y_timestamp="y_timestamp" if "y_timestamp" in fr else None)
        yfit = ysrc.y_values_asof(int(fit_idx[-1]) + 1)[fit_idx]
        if ysrc._available is not None:
            avail_all = ysrc._clock.searchsorted(ysrc._available, side="left")
            y_available_rows = avail_all[hold_idx]
        if int(np.isfinite(yfit).sum()) >= max(2, Xfit.shape[1] + 1):  # 同 build_and_save_model 的 n>p 閘
            from ..y_health import YHealthIndex

            try:
                y_health = YHealthIndex().fit(Xfit, yfit)
                y_hold = fr.iloc[hold_idx][Y_VALUE].to_numpy(dtype=float)
            except (ValueError, RuntimeError):
                y_health = y_hold = None
    hi = HealthIndex().fit(Xfit)
    rule = None
    if policy is not None:  # D1：用評分實際的窗長（window 沒給 → config 預設），只看訓練資料
        rule, hi = fwer_rule.decide(hi, int(window or hi.config.drift_window), **fwer_rule.settings_from_policy(policy))
        compute_fwer = bool(rule["enabled"])
    bundle = build_bundle(product or name, hi, cols, golden=Xfit, created_at=created_at,
                          y_health=y_health, window=window, compute_fwer=bool(compute_fwer))
    bundle.training_rows = fit_idx.tolist()
    if policy is not None:
        bundle.fwer_rule, bundle.policy_snapshot = rule, policy
    if policy is not None:
        report = _acceptance_from_frame_v2(bundle, fr, gt, cols, gm, hold_idx, policy, window=window,
                                           target_fpr=target_fpr, y_health=y_health, avail_all=avail_all,
                                           golden_selected_by_user=golden is not None, plan=plan)
        return (report, bundle) if return_bundle else report
    report = acceptance_report(
        bundle, Xhold, target_fpr=target_fpr, window=window, drift=Xdrift, compute_fwer=bool(compute_fwer), y_holdout=y_hold,
        golden_selected_by_user=golden is not None,  # A10：使用者圈段→附選擇偏誤揭露
        golden_indices=hold_idx,
        y_available_rows=y_available_rows,
        drift_indices=np.flatnonzero(gt.drift_mask) if gt.drift_mask is not None else None,
    )
    return (report, bundle) if return_bundle else report


def _golden_select(name: str, golden, features, **build_kwargs):
    """建模與第②關試算共用的選段（同一段程式，試算才會和建模判定相同）：回傳 (frame, gt, 監控欄, 選段 mask)。"""
    from ..adapters import registry

    ds, gt = registry.build(name, **build_kwargs)
    cols = list(gt.x_columns)
    if features:  # 子集驗收：保資料集原欄序，只取選定欄
        cols = [c for c in cols if c in features]
    fr = ds.frame
    if golden is not None:  # 驗收對齊使用者選的 golden（非固定真值段）
        from ..adapters.dataframe import _resolve_golden

        gm = np.asarray(_resolve_golden(golden, len(fr), x_arr=fr[cols].to_numpy(dtype=float)))
    else:
        gm = np.asarray(gt.golden_mask)
    return fr, gt, cols, gm


def _stop_gap(policy: dict | None) -> float:
    from .policy import SETTINGS

    values = (policy or {}).get("values") or {}
    return float(values.get("stop_gap_minutes", SETTINGS["stop_gap_minutes"].default))


def _plan_rows(fr, gt, gm, *, window, policy, holdout_frac, mode):
    """建模、第②關預告與試算共用：``plan_fit`` → (plan, 訓練列, 後半驗收列)。整段建模時後半為空。"""
    from ..config import DEFAULT

    W = int(window or DEFAULT.drift_window)  # 與 D1 的有效窗長相同（window 沒給 → config 預設）
    plan = plan_fit(gm, gt.drift_mask, fr, window=W, stop_gap_minutes=_stop_gap(policy),
                    k=DEFAULT.drift_persistence_k, mode=mode, holdout_frac=holdout_frac)
    gidx = np.flatnonzero(np.asarray(gm, dtype=bool))
    if plan["mode"] == "full":
        return plan, gidx, gidx[:0]
    fit_idx, hold_idx = split_golden_indices(gidx, holdout_frac)
    return plan, fit_idx, hold_idx


FIT_PLAN_VERSION = "3e-2026-10"


def plan_fit(selection, drift_mask, frame, *, window: int, stop_gap_minutes: float, k: int, mode: str = "auto",
             holdout_frac: float = 0.5) -> dict:
    """舊建模精靈的建模方式（3e，設計 step3e §2.1）：建模前呼叫，只看真值標記與時間分段，**不擬合**。

    1. ``mode == "half"`` → 前後各半（``forced_half``，僅供測試與研究）。
    2. 沒有真值（``drift_mask is None``）→ 前後各半（``no_truth``）。
    3. 所選基準段含一種以上產品 → 前後各半（``selection_mixed_products``）：整段建模時模型適用產品取自整段選段，
       混進的少數列會讓另一個產品整個 campaign 變成「段外」，誤報改在別的產品上量。
    4. 假設整段訓練時的段外（已確認正常、模型適用、不在選段內）可判定持續告警的時段數 ``outside_decidable``
       ≥ ``activation.MIN_BLOCKABLE_WINDOWS`` → **整段建模**（``outside_available``）；否則前後各半（段外 0 列
       ``no_outside_rows``，其餘 ``outside_too_short``）。
    分段用時間線與首頁同一個 helper（``demo._timeline_scope``，停機門檻取設定快照）；k 用模型的持續段數（建模方式在
    建模當下凍結，不隨啟用當下可改的誤報計法變動）。``inside_decidable_if_half``／``outside_decidable_if_half`` 是
    「若用前後各半」時的段數，只供揭露、不參與判斷。回傳可 JSON 序列化的 dict（驗收紀錄的 ``fit_plan``）。
    """
    from types import SimpleNamespace

    from ..interface import GRADE_LABEL
    from .demo import _timeline_scope

    if mode not in ("auto", "half"):
        raise ValueError(f"_fit_mode 只接受 'auto' 或 'half'（得 {mode!r}）")
    sel = np.asarray(selection, dtype=bool)
    gidx = np.flatnonzero(sel)
    half_fit, half_hold = split_golden_indices(gidx, holdout_frac)  # 與前後各半同一個切分（不足 2 列照舊拋錯）
    W = int(window)
    products = None
    if GRADE_LABEL in frame.columns:
        counts = frame[GRADE_LABEL].iloc[gidx].value_counts()
        products = {str(g): int(c) for g, c in sorted(counts.items(), key=lambda kv: str(kv[0]))}

    def segments(rows):
        return np.asarray(_timeline_scope(SimpleNamespace(training_rows=rows.tolist()), frame, W,
                                          float(stop_gap_minutes))["segments"])

    seg_half = segments(half_fit)
    e_out = e_out_half = None
    n_out_rows = 0
    if drift_mask is not None:
        dm = np.asarray(drift_mask, dtype=bool)
        seg_full = segments(gidx)
        outside = np.flatnonzero((seg_full >= 0) & ~dm & ~sel)
        n_out_rows = int(len(outside))
        e_out = decidable_windows(outside, seg_full, W, k)
        e_out_half = decidable_windows(np.flatnonzero((seg_half >= 0) & ~dm & ~sel), seg_half, W, k)
        inside_half = half_hold[((seg_half >= 0) & ~dm)[half_hold]]
    else:
        inside_half = half_hold  # 沒有真值：段內不排除任何列（同 _acceptance_from_frame_v2）
    e_in_half = decidable_windows(inside_half, seg_half, W, k)

    if mode == "half":
        fit_mode, reason = "half", "forced_half"
    elif drift_mask is None:
        fit_mode, reason = "half", "no_truth"
    elif products is not None and len(products) > 1:
        fit_mode, reason = "half", "selection_mixed_products"
    elif int(e_out or 0) >= activation.MIN_BLOCKABLE_WINDOWS:
        fit_mode, reason = "full", "outside_available"
    else:
        fit_mode, reason = "half", ("no_outside_rows" if n_out_rows == 0 else "outside_too_short")
    full = fit_mode == "full"
    return {"version": FIT_PLAN_VERSION, "mode": fit_mode, "reason_code": reason,
            "selection_rows": int(len(gidx)), "fit_rows": int(len(gidx) if full else len(half_fit)),
            "holdout_rows": 0 if full else int(len(half_hold)), "selection_products": products,
            "outside_decidable": e_out, "inside_decidable_if_half": int(e_in_half),
            "outside_decidable_if_half": e_out_half, "min_blockable": int(activation.MIN_BLOCKABLE_WINDOWS),
            "window": W, "k": int(k)}


def fit_plan_preview(name: str, *, golden, window: int | None, policy: dict | None,
                     features: list[str] | None = None, holdout_frac: float = 0.5, **build_kwargs) -> dict:
    """第②關「建模方式」預告（3e）：與建模同一個 ``plan_fit``、同一段選段程式；不擬合（約 0.1–0.2 秒）。"""
    fr, gt, _, gm = _golden_select(name, golden, features, **build_kwargs)
    return _plan_rows(fr, gt, gm, window=window, policy=policy, holdout_frac=holdout_frac, mode="auto")[0]


def fwer_preview(name: str, *, golden, window: int | None, policy: dict, features: list[str] | None = None,
                 holdout_frac: float = 0.5, **build_kwargs) -> dict:
    """第②關「試算加強檢查會不會開」：與 ``acceptance_from_dataset`` 新路徑相同的選段、建模方式（``plan_fit``；3e：
    整段建模時在整段模型上計時，不沿用前半模型的秒數）、擬合與 D1 判定，不跑驗收、不存檔。回傳 D1 的 rule。"""
    fr, gt, cols, gm = _golden_select(name, golden, features, **build_kwargs)
    _, fit_idx, _ = _plan_rows(fr, gt, gm, window=window, policy=policy, holdout_frac=holdout_frac, mode="auto")
    hi = HealthIndex().fit(fr.iloc[fit_idx][cols].to_numpy())
    rule, _ = fwer_rule.decide(hi, int(window or hi.config.drift_window), **fwer_rule.settings_from_policy(policy))
    return rule


def _acceptance_from_frame_v2(bundle, fr, gt, cols, gm, hold_idx, policy, *, window, target_fpr, y_health, avail_all,
                              golden_selected_by_user, plan=None) -> AcceptanceReport:
    """新口徑的群組切分（設計 §3.1）。分段直接用時間線與首頁同一個 helper（lazy import 避免 demo↔acceptance 循環）。
    真值只用來評估與決定建模方式（3e：整段 vs 前半這一個二選一，見 ``acceptance_from_dataset``），不參與選段。
    整段建模（``plan["mode"] == "full"``）時沒有段內：hold_idx 為空，SPC 基準取訓練列中真值正常的列，Y 改量段外。"""
    from ..interface import TIMESTAMP, Y_VALUE
    from .demo import _timeline_scope

    w = int(window or bundle.window or bundle.config.drift_window)
    stop_gap = _stop_gap(policy)
    full = (plan or {}).get("mode") == "full"
    seg_all = np.asarray(_timeline_scope(bundle, fr, w, stop_gap)["segments"])
    applicable = seg_all >= 0
    gm = np.asarray(gm, dtype=bool)
    x_all = fr[cols].to_numpy(dtype=float)
    outside_idx: np.ndarray | None
    drift_idx: np.ndarray | None
    contamination: dict[str, int | None]
    excl: dict[str, int | None]
    if gt.drift_mask is not None:
        dm = np.asarray(gt.drift_mask, dtype=bool)
        normal = applicable & ~dm
        inside_idx = hold_idx[normal[hold_idx]]
        outside_idx = np.flatnonzero(normal & ~gm)
        drift_idx = np.flatnonzero(dm & ~gm)
        contamination = {"drift_rows": int((dm & gm).sum()), "other_product_rows": int((gm & ~applicable).sum())}
        # 基準段後半被排除的列（已知偏移／其他產品），擋下訊息據此寫真正原因，而不是「段太短」
        excl = {"holdout_drift_excluded": int(dm[hold_idx].sum()),
                "holdout_other_excluded": int((~applicable[hold_idx] & ~dm[hold_idx]).sum())}
    else:
        inside_idx, outside_idx, drift_idx = hold_idx, None, None
        contamination = {"drift_rows": None, "other_product_rows": int((gm & ~applicable).sum())}
        excl = {"holdout_drift_excluded": None, "holdout_other_excluded": 0}  # 沒有真值：段內不排除任何列
    contamination.update(holdout_rows=int(len(hold_idx)), **excl)
    contamination["products"] = (plan or {}).get("selection_products")
    groups: dict = {"inside": inside_idx, "outside": outside_idx, "drift": drift_idx}
    y_idx = inside_idx
    if full and gt.drift_mask is not None:  # 整段建模：SPC 管制線以訓練列（排除選段內已知偏移）訂；品質（Y）側量段外
        train = np.asarray(bundle.training_rows, dtype=int)
        groups["spc_ref"] = train[~np.asarray(gt.drift_mask, dtype=bool)[train]]
        y_idx = outside_idx if outside_idx is not None else inside_idx
    y_in = avail_in = None
    if y_health is not None:
        y_in = fr.iloc[y_idx][Y_VALUE].to_numpy(dtype=float)
        avail_in = None if avail_all is None else avail_all[y_idx]
    return acceptance_report(
        bundle, x_all[inside_idx], target_fpr=target_fpr, window=window, y_holdout=y_in,
        golden_selected_by_user=golden_selected_by_user, golden_indices=inside_idx, y_available_rows=avail_in,
        groups=groups, segments=seg_all, policy=policy,
        x_all=x_all, timestamps=fr[TIMESTAMP] if TIMESTAMP in fr.columns else None,
        selection_contamination=contamination, fit_plan=plan)
