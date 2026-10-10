
---

## 7. P2-5 主管數字：處理時間、誤報件數、效益卡、本月件數、CSV

> 來源：設計 C §1.1、§2.1、§3.1、§4.1（全文隨附 `design_C.md`）。本節為定稿，未重述的細節照設計 C 原文。

### 7.1 現況（`C\exp3_kpi.py` → `C\exp3_result.json`）

後端一直有算平均處理時間、誤報件數、效益估算，但**待辦頁一個都沒顯示**；「效益估算設定」改了沒反應。平均處理時間把「已知情境忽略」「刪產線時系統自動關掉」也算進去：測試資料真實處理平均 15.0 小時，系統算成 307.5 小時。待辦 CSV 已有 BOM 與關案人欄（P1-M1 已做）；時間線 CSV 沒有 BOM。

### 7.2 P2-K1（＝設計 C 的 C1）後端

照設計 C §3.1 第 1–4 點（`events.MTTR_REASONS`、`mttr_included`、`mttr_excluded_reason`、`kpi_summary`、`IncidentStore.stats()` 改用 `mttr_included`、`demo.event_overview(now=, product=)`、`timeline_to_csv` 加 BOM）。【改】：
1. `kpi_summary` 的 `mttr` 另回 `median_hr`、`n`（現場與統計紅隊：一件久案會拉高平均）。
2. **補評歷史資料的待辦不算進處理時間**（現場紅隊：接手後常被成批關掉）：`mttr_excluded_reason` 新增 `"backfill"`（`item.get("backfill")` 為真且已關案）；`kpi_summary.mttr.excluded.backfill` 計數；本月新開仍照設計 C 另列 `opened_backfill`。
3. `month.false_alarm_ratio`＝本月關案中確認誤報件數／本月關案件數（分母 0 → None）。
4. `kpi_summary` 新增 `by_line`：每條線一列 `{product, active, opened_month, closed_month, false_alarm_month, mttr_median_hr, mttr_n}`（只在 `product is None`＝全廠時回）。
5. 新增 `opened_g1`（與 `opened_process`、`opened_quality` 並列；種類對照見 §8.2），未知 kind 計入 `opened_other`。
6. `IncidentStore.stats()` docstring 寫明「畫面只讀 `kpi_summary`；`stats()` 只為相容保留」（簡單性紅隊）。

### 7.3 P2-K2（＝C2）畫面

照設計 C §3.1 第 5–7 點與 §4.1 文字（`workbench.event_kpis`、`demo_app._events_body`、Details 標題）。【改】：平均處理時間格寫「平均 6.4 小時｜中位數 3.1 小時（8 件）」；誤報格加「本月誤報比例 1／9」；全廠時在 5 格下方加一張「各產線」小表（`by_line`，最多 20 列，依未結件數排序）；排除說明加「補評歷史資料的待辦（n 件）」。

### 7.4 測試（`tests/test_event_kpis.py`）

照設計 C §6 的 T5-1～T5-10（本檔以 **TK-1～TK-10** 稱呼，避免與 §5 的 T5-x 撞號）。新增：

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| TK-11 | 3 件完成處置 1h、2h、100h → `mean_hr≈34.3`、`median_hr==2.0`、`n==3`；畫面字串含「中位數 2.0 小時（3 件）」 | 一件久案會讓平均失真，主管要看到中位數與件數 | 不給中位數 → 紅 |
| TK-12 | backfill 已關案 1 件（處理 50h）＋完成處置 1 件（2h）→ `mean_hr==2.0`、`excluded.backfill==1` | 接手時成批關掉的補評案不代表處理速度 | 拿掉 backfill 排除 → 紅 |
| TK-13 | `by_line` 兩條線各自計數正確；`false_alarm_ratio` 分母為 0 時 None | 主管要看得出是哪條線在出狀況 | — |
| TK-14 | kind 為 `g1` 的待辦計入 `opened_g1`；未知 kind 計入 `opened_other`，不計入製程 | 種類不能被歸錯（§8.2） | 未知 kind 落入製程 → 紅 |

---

## 8. P2-6 通知信內容與預覽（不寄信）

> 來源：設計 C §1.2、§2.2、§3.2、§4.2。本節為定稿。

### 8.1 現況

`notify.compose_notifications` 只給批次 G1／G3 用，產品程式**沒有呼叫端**；連續製程待辦沒有任何通知內容；品質種類待辦的 `direction` 固定 None（沒有偏高偏低）。

### 8.2 P2-N1（＝C3）`deploy/notices.py` 與卡片預覽

照設計 C §3.2（`IncidentNotice`、`data_time_text`、`record_time_text`、`unverified_label`、`notice_event`、`incident_notice`；卡片加「通知信預覽（Email 尚未串接，不會寄出）」）。【改】：
1. **種類用明確對照表**（三個紅隊一致）：`notices.KIND_ZH = {"process": "製程參數異常", "quality": "品質預測與實際不符", "g1": "化驗值偏移（只看化驗值）"}`；不認得的 kind 寫「其他（{kind}）」，**不得歸入製程**。`kpi_summary`（§7.2 第 5 點）與待辦清單種類文字（`frontend/fleet.py`、`workbench.py` 的 kind 判斷）共用同一張表（放 `deploy/notices.py`，frontend import 它）。
2. **g1 句型**（與 §3.6 同一句）：主旨「[中] {產線}／產品 {A}：化驗值偏{高/低}」；內文「化驗值相對正常基準段偏{高/低}，估計約從 {時間} 開始（{n} 筆化驗值）。這項檢查只看化驗值本身：請先核對化驗紀錄與儀器校正，再看同時段的製程參數待辦。」不列製程參數排名。
3. **偏高偏低附實際值與正常範圍**（現場紅隊）：直接用 `episodes.direction_text(item["direction"])`；P1 UI-L3（uiflow §3.1）會讓 `direction` 帶 `value`、`normal_mean`、`normal_sd` 與單位，文字變成「這段平均 152.3 kg/h，正常約 120.1」。**P2-N1 排在 UI-L3 之後**；舊待辦沒有這些鍵時照舊顯示波動倍數。
4. **是否仍在異常**：`episode.signal == "cleared"` → 「訊號已解除，尚未關案」；否則「到 {last_seen} 為止仍在異常」。
5. **換線回來的第一段**（現場紅隊；專案核心）：若待辦有 P1-6 批次 B 寫入的回歸段資訊（欄位名以 P1-6 B 落地後為準，設計見 `designs/p1/reentry_design_final3.md` §10 B），加一行「這段是換線（或停機）回來後的第一段：{verdict_text 短句}」。P1-6 B 尚未落地時這一行不出現；**由 P1-6 B 與 P2-N1 兩批中後落地者補測試 TN-10**。
6. **效能未驗證**：照設計 C（`unverified_label`），句子「開這件待辦的模型抓不抓得到偏移沒有驗證過，請對照現場紀錄判斷是否真的有偏移」。
7. 成本（Rule 6）：預覽只在卡片 `Details` 展開時才組（Dash：用 pattern-matching callback 於展開時填內容；做不到時限制只對清單前 50 張卡產生，並在 devlog 寫明）。

### 8.3 P2-N2（＝C4）品質種類的偏高偏低

設計 C 的 `demo.quality_direction(w)`【改】（現場與簡單性紅隊：P2-Q4 改成累積比對後，窗內平均可能不是那次比對的資料）：
- 若 `w["y_compare"]["done"]` 且有 `y_actual_mean`、`yhat_mean`（P2-Q4 存的**池內**平均）→ `diff = y_actual_mean − yhat_mean`，`basis="residual"`，文字「實際化驗值比模型預測高（低）約 |diff|（{起}～{迄} 這次比對、{n} 筆）」。
- 否則若預測被收起（`yhat_mean is None`：越域、預測不可用、其他產品）→ 回 None。
- 否則有 `yhat_drift_z` → `basis="level"`，「預測品質約高（低）於正常 |z| 個波動」。
- 都沒有 → None。
- `incident_plans` 品質分支：`d["direction"] = quality_direction(w)`。**依賴 P2-Q4**（要有 `y_compare`）。

### 8.4 測試（`tests/test_incident_notices.py`）

照設計 C §6 的 T6-1～T6-8（本檔稱 **TN-1～TN-8**）。【改】TN-3（quality_direction）改為：(a) `y_compare.done` 且池內平均 10.8／10.0 → residual、含「比模型預測高」與比對起迄；(b) 只有 `yhat_drift_z=-3.4` → level；(c) `yhat_mean is None`（越域）→ None。新增：

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| TN-9 | parametrize kind ∈ {process, quality, g1, "foo"}：主旨與內文的種類文字依 `KIND_ZH`；g1 主旨不含「製程參數」；"foo" 含「其他（foo）」 | g1 被寫成「製程參數異常」會讓現場去查錯地方 | 改回「非 quality 一律製程」→ 紅 |
| TN-10 | （P1-6 B 落地後）待辦帶回歸段資訊 → 內文含「換線（或停機）回來後的第一段」 | 換線回來是本專案核心問題，通知要講 | — |
| TN-11 | `signal` 未解除 → 內文含「仍在異常」；已解除 → 「訊號已解除，尚未關案」 | 收信人要知道現在還在不在 | — |

---

## 9. P2-7 正式成績單（三條成功標準 × 三組資料）

> 來源：設計 C §1.3、§2.3、§3.3、§4.3。本節為定稿；統計、現場、簡單性三個紅隊對 P2-7 的修改全部併入。**不改 `validation/benchmark.py`、`tests/test_benchmark.py`**（舊判定原樣列在「舊判定」欄供對照）。

### 9.1 現況與重現（設計 C §2.3，腳本 `C\exp1_benchmark.py`、`exp4_holdout.py`、`exp5_seeds.py`、`exp2_g1_indpensim.py`）

- 舊 benchmark 四組都「通過」，但 DoD1 是在建模用的列上自己考自己（`benchmark.py` 約 L113）；DoD2 沒比時間；`benchmark.py` 約 L159 寫明「仍 seed 敏感 → 預設用穩健 seed」。
- 改走產品驗收規則：段外正常只有 4 段 → 誤報率 95% 上限 52.7%（證據不足）；tep_tp 沒用過的正常資料最多約 30 段 → 上限約 8.7–9.8%（永遠證據不足）。
- synthetic seed 0：舊判定未通過、產品規則通過；seed 7：「比管制圖早」打平。
- G1 現況：沒有漂移時 100 次有 41 次至少誤報一次。IndPenSim（L5 DTW）：沒用過的正常批 2/70、故障 7/10。

### 9.2 P2-S1（＝C5）沒用過的正常資料（adapter `n_holdout`）

照設計 C §3.3.1。【改】（統計與現場紅隊）：**TEP 打散版的 holdout 必須不放回抽樣**——從 m1d00 pool 中沒被任何段抽到的列（2001 列）不放回抽；`n_holdout` 超過可用列數 → `ValueError("沒用過的正常資料只有 N 列，要求 M 列")`。`DEFAULT_CARDS` 的 tep 改成 `n_holdout=1980`（33 個 60 筆時段；結果必然是證據不足，照實列）。保時序版維持最多 1800 列。

### 9.3 P2-S2（＝C6）連續製程成績卡

照設計 C §3.3.2 的模組 `src/health_index/validation/scorecard.py`（`STATUSES`、`fpr_status`、`matched_spc`、`point_spc`、`continuous_card`、`run_scorecard`、`render_markdown`、`main`）。【改】：

1. **多種子，事先寫定通過規則**（統計紅隊）：`DEFAULT_CARDS` 的種子改為 synthetic 0–19、synthetic_pgn 0–19、tep_tp 0–4、tep 0–4（強度同 v1）。每一項（DoD1、DoD2-1、DoD2-2、DoD2-3、DoD3）逐種子判定；**只有全部種子都通過才標「通過」**；有種子未通過 → 「未通過（{x}/{n} 個種子通過；沒過：{種子清單}）」；有種子是證據不足、其餘通過 → 「證據不足」。v1 原本單一種子的結果只放在「舊判定」欄。
2. **DoD1 的分母合併規則**：synthetic、synthetic_pgn 各種子的資料互相獨立 → 各種子的沒用過正常時段**合併**成一個分子分母再算 CP 上下限（20 個種子 × 約 60 段 ≈ 1200 段，足以證明 ≤ 5%）；tep、tep_tp 各種子共用同一份 m1d00 正常資料（種子只影響注入哪幾欄）→ **不合併**，只用種子 0 的 holdout 判 DoD1，notes 寫明原因。DoD1 的 notes 固定加一句「同一種子內相鄰時段前後相關時，95% 上限偏樂觀」。
3. **DoD2-2「抓得到」的判準統一用信賴界**（統計紅隊）：連續卡的 DoD2-2 依第 1 點逐種子判（每個種子偏移段至少一次持續告警）；IndPenSim 與批次 AVM 卡的「故障批抓到比例」改為 **CP 單側 95% 下限 > RECALL_MIN（0.5）才通過、上限 < 0.5 未通過、其餘證據不足**（7/10 的下限 0.39 → 證據不足）。
4. **DoD2-3「比管制圖早」**：照設計 C（與同等誤報的單變數管制圖比、用確認持續告警的位置、打平算沒比較早）。value 固定寫「管制圖到段尾第 {N} 筆仍未確認（資料到此為止，實際差距可能更大）」，**不寫「至少早 180 筆」這種像精確差值的句子**。`spc_ref_rows` 不在成績單重算：在 `deploy/acceptance.py` 加一個小公開函式 `spc_reference_rows(rep_or_groups) -> np.ndarray`，並把它的結果（`row_runs` 形式）寫進驗收報告 `groups["spc_ref"]`；成績單直接讀，避免兩處定義分岔（簡單性紅隊）。
5. **DoD3 改走產品路徑**（現場、簡單性紅隊；基準 HEAD 92a666c，reentry 已在 3ea970c 提交）：把驗收那顆 bundle 存到 `tempfile.TemporaryDirectory()`（不寫 `HEALTH_INDEX_MODELS_DIR`），呼叫 `demo.score_timeline(bundle_path, name, stop_gap_minutes=<policy 預設>, acceptance=demo._acceptance_dict(rep), n_holdout=..., **spec)`，讀回傳的 `reentries`：
   - 找出與乾淨回歸段、偏移段（`gt.segments` 的真值）列範圍重疊的回歸項目；**找不到 → 未通過，原因「系統沒有認出這段是換線回來」**。
   - 找到 → 乾淨段 `verdict=="clean"` 且偏移段 `verdict=="residual"` 才通過；value 列兩段的判定碼、`grade` 與畫面措辭（`label`）。`grade != "clean_verified"` 時畫面會寫「沒看到持續偏移」——依 Q-R7 這是預期，不算未通過，但 notes 寫明。
   - 刪除設計 C 的「reentry 未合併 → not_applicable」分支與 T7-7 的 skip 條件。
6. `legacy_v1`、`FileNotFoundError → skipped`、輸出檔與 meta 照設計 C。耗時：多種子後預估 10–20 分鐘（離線工具，Rule 6 只限線上路徑）；C8 第一次完整跑實測並寫 devlog。

### 9.4 P2-S3（＝C7）G1 卡與 IndPenSim（L5 DTW）卡

**G1 卡**【改】（三個紅隊一致：判準不得與 G1 設定矛盾）：
- 判準從設定讀：`α = config.g1_fa_alpha`、`H = config.g1_fa_horizon`（§3.3）；成績單印出「G1 設定：每 {H} 筆化驗值內誤報機率 {α:.0%}」。
- DoD1（沒有漂移時誤報與設定一致）：每格 **500 次**（種子 0–499；`instrument_drift.generate` 的歷史 200 筆、線上 H 筆）。**通過**＝CP 單側 95% 上限 ≤ 1.5·α；**未通過**＝CP 下限 > 1.5·α；其餘證據不足。1.5 倍為事先寫定的容許倍數，印在成績單。
- 格子：獨立（φ=0）、φ=0.6、「慢製程＋化驗雜訊」（AR(1) φ=0.95 加等變異白雜訊）。需要 `adapters/instrument_drift.generate` 新增選用參數 `phi: float = 0.0`、`meas_noise: float = 0.0`（預設值下輸出**逐位元不變**，TS-11 鎖）。誤設格的結果依 §3.2 的實測可能是未通過——照實列，不得調整判準讓它變綠。
- DoD2（比管制圖早）：與「**誤報對等**的個別值管制圖」比（統計紅隊）：管制線 L 取「沒有漂移時，H 筆內誤報機率等於 G1 在同格實測誤報率」的值（在同一組無漂移種子上二分搜尋 L）；再用**同一組種子**比緩漂 1.5σ 的確認延遲中位數。G1 中位數 < 管制圖中位數才通過；同時列漏抓數。
- DoD3：不適用（G1 沒有換線回來的結構）。

**IndPenSim 卡**【改】：
- 卡片標題「IndPenSim・整批曲線形狀比對（L5 DTW；不是畫面上的『批次品質分析』）」。
- DoD1 只用**同一種控制方式（配方控制）的批 21–30** 當通過依據（10 批，必然證據不足）；31–60、61–90 另列「其他控制方式（U10-Q4），不算進誤報」。
- DoD2-2 依 §9.3 第 3 點用 CP 下限。

### 9.5 P2-S4（新，原設計 C 附錄 B 的「批次 AVM 卡」）

依賴 P2-B1、P2-B2。用與畫面相同的路徑（`batch_wizard.do_cut`→`convert_cells`→`fit_from_job`→`score_test_interval`）：基準 1–20、測試 21–30 與 91–100（依批號切批）。DoD1＝21–30 被標「需確認」的比例（CP 三態；10 批必然證據不足，並附 `golden_cv_flag_rate_`）；DoD2-2＝91–100 被標「需確認」比例（CP 下限 > 0.5 才通過）；DoD2-1／2-3、DoD3 不適用（附原因）。資料沒下載 → skipped。

### 9.6 P2-S5（＝C8）第一次完整成績單與文件

跑一次完整成績單；把 `scorecard.md` 摘要（含所有未通過、證據不足項目）抄進 devlog；`docs/design/README.md` 與 README 加「成績單怎麼產出」；`docs/design/functional_design.md` 模組清單加 `quality_model.py`、`notices.py`、`scorecard.py`、`g1_resets.py`。

### 9.7 測試（`tests/test_holdout_adapters.py`、`tests/test_scorecard.py`）

照設計 C §6 的 T7-1～T7-13（本檔稱 **TS-1～TS-13**）。【改】：

| 編號 | 改什麼 | WHY |
|---|---|---|
| TS-2（改） | 打散版 holdout 來源列號**沒有重複**、與各段抽到的列交集為空；`n_holdout=2002` → ValueError | 重複列不是新證據（假重複），上限會偏樂觀 |
| TS-7（改） | DoD3：`drift_strength=0` → 未通過；`drift_strength=1.2` → 通過；**變異檢查**：monkeypatch `reentry.reentries` 回空清單 → DoD3 未通過且原因含「沒有認出」；刪除 skip 條件 | 成績單驗的必須是使用者畫面上同一條判定路徑 |
| TS-11（改） | G1 卡：判準 α 讀 `config.g1_fa_alpha`；用 `dataclasses.replace` 改 α 後判準跟著變；DoD2 的管制圖誤報與 G1 實測誤報差 ≤ 0.02（同種子）；`instrument_drift.generate()` 預設參數輸出與改前逐位元相同 | G1 標準不能和 G1 設定各說各話；比早晚前先拉平誤報 |
| TS-12（改） | IndPenSim 卡 DoD1 的批號只有 21–30；31–90 在「其他控制方式」欄；DoD2-2 7/10 → 證據不足 | 其他控制方式不是同一產品；有利與不利的判準要用同一把尺 |
| TS-14（新） | 多種子規則：構造 3 個種子結果（pass、pass、fail）→ 該項「未通過（2/3）」並列出沒過的種子；（pass、insufficient）→ 證據不足 | 一個種子通過不能當結論 |
| TS-15（新） | synthetic DoD1 合併 20 種子的分母 ≥ 59 時可判通過；tep_tp 只用種子 0 且 notes 寫明「種子共用同一份正常資料」 | 合併只能用在真正獨立的資料上 |
| TS-16（新） | 批次 AVM 卡（IndPenSim 未下載 skip）：DoD1 分母 10、狀態證據不足、附 `golden_cv_flag_rate` | P2-7 要有「畫面上那個」批次分析的成績 |

單元測試只跑 synthetic 少數種子（`seeds=range(3)`）與 G1 `runs=40`（數十秒）；完整成績單只在 P2-S5 人工跑一次。
