# P2 設計 C：主管數字、通知內容、正式成績單（P2-5、P2-6、P2-7）

設計者 C｜2026-10-10｜對象 repo `D:\奇美\PIMS資料分析`，分支 `fix/p0-2026-10`（HEAD f0d2ddf；工作樹另有 P1-6 未提交的
`src/health_index/deploy/reentry.py`、`tests/test_reentry.py`）｜本文件唯讀產出，沒有改 repo。
實驗腳本與原始輸出：`scratchpad\p2design\C\`（下稱 `C\`）。本文件寫成「不看對話也能照做」：每個改動都以檔案＋函式定位，
每批附驗收測試（每條寫 WHY、拿掉功能會紅）。給 Codex 實作時，**以本文件第 9 節的批次順序**進行。

---

## 0. 三十秒摘要（白話）

| 項目 | 現在的狀況（已實測） | 這次要做的 |
|---|---|---|
| P2-5 主管數字 | 後端其實一直有算平均處理時間、誤報件數、效益估算，但**待辦頁一個都沒顯示**；「效益估算設定」輸入框改了也沒反應。平均處理時間還把「已知情境忽略」「刪產線時系統自動關掉」的案也算進去：測試資料裡真實處理平均 **15.0 小時**，系統算成 **307.5 小時**。 | 待辦頁上方加一列數字（待處理、本月新開、本月關案、誤報、平均處理時間、效益估算）；平均處理時間只算「完成處置」；匯出 CSV 已不亂碼、已有關案人（核對過），時間線 CSV 也補上不亂碼。 |
| P2-6 通知內容 | 現有的通知組裝（`notify.compose_notifications`）只給批次 G1／G3 用，而且**整個產品沒有任何地方呼叫它**；連續製程的待辦沒有任何通知內容。 | 新增「由待辦產生通知信內容」的純函式，內容含時間、產線、產品、偏高或偏低、從哪個時段開始偏；每張待辦卡片可以預覽「如果接上 Email 會寄出什麼」。**不寄信**。 |
| P2-7 成績單 | 官方測試（benchmark）全部顯示通過，但「正常不亂報」是拿建模用的資料自己考自己；「比管制圖早」從沒比過時間；沒有 IndPenSim、沒有 G1。改用產品自己的驗收規則在沒用過的資料上量：誤報都是 0，但多數組只考了 4 段，**誤報率 95% 上限 52.7%**，證據其實不夠；G1 在沒有漂移時 **100 次裡有 41 次至少誤報一次**。 | 新增一鍵成績單（命令列一行），三組資料（TEP、IndPenSim、合成 G1）＋舊合成資料逐條列「通過／未通過／證據不足／不適用／資料沒下載」；舊 benchmark 判定**一個字都不改**，照原樣列在成績單的「舊判定」欄供對照。 |

---

## 1. 現況盤點（附檔案／函式）

### 1.1 P2-5 主管數字

| 位置 | 現況 |
|---|---|
| `src/health_index/deploy/events.py` `IncidentStore.stats()`（約 L760） | 回傳 total/open/ack/closed/false_alarm/active/mean_mttr_sec/mean_mttr_hr。平均處理時間只排除 `close_reason == "false_alarm"`，**沒有排除 `ignore`、`process_deleted`**（`REASON_ZH` L45 已有這四種）。舊紀錄缺 `opened_at` 時，`close()`（L691）會用 `detected_at`（資料時間）當起點算 `mttr_sec`，與牆鐘相減沒有意義，但仍被 `stats()` 平均進去。 |
| `events.IncidentStore.close()` | `mttr_sec = closed_at − (opened_at or detected_at)`。重開（`reopen()`，L719）會清掉 `mttr_sec`，再關一次時從**第一次開案**重算（重開過的案只算一件）。 |
| `src/health_index/deploy/roi.py` `estimate_roi()` | 只算 `severity == "critical" and close_reason == "real"`（紅隊 A17），正確，不需改。 |
| `src/health_index/deploy/demo.py` `event_overview()`（約 L1123） | 回 `{"incidents", "stats", "roi"}`。 |
| `frontend/demo_app.py` `_events_body()`（約 L2548） | 呼叫 `demo.event_overview(..., avg_loss_per_unplanned_stop=roi_loss)`，但只把 `ov` 交給 `wb.event_list(...)`。 |
| `frontend/workbench.py` `event_list()`（約 L1476） | **只用 `overview["incidents"]`**，`stats`、`roi` 完全沒顯示。`roi-loss` 輸入框（`demo_app.py` L746）是 callback 的 Input，但結果不顯示，所以「改了沒反應」。 |
| 7 月版 `git show 15cb246:frontend/demo_app.py` L992–1053 | 有「交接班摘要」＋五格（未結、處理中、已關閉、誤報、平均 MTTR）＋ROI 卡；新版移除，這是報告 §1「新版退步」。 |
| `demo.incidents_to_csv()`（約 L1166） | **已核對**：開頭有 BOM（`"\ufeff"`），欄位尾端有 `closed_by`、`reopen_count`、`status_rev`、`history`；既有測試 `tests/test_incident_lifecycle.py::test_csv_has_closer_history_and_opens_in_excel` 鎖住。P2-5 這部分**不用改**。 |
| `demo.timeline_to_csv()`（約 L1187） | **沒有 BOM**；`reasons` 欄內容是中文 → Excel 直接開會亂碼。 |
| `frontend/replay_workspace.py` `csv_report()`（L240） | 已有 BOM，不用改。 |
| P1-M1／M2 新欄位 | `closed_by`、`history`、`reopen_count`、`status_rev`、`episode`、`backfill`、`late_detection_s`、`line`、`data_product`、`kind`。舊紀錄這些欄位缺漏時 dataclass 預設值照讀（events.py 模組說明）。 |

### 1.2 P2-6 通知內容

| 位置 | 現況 |
|---|---|
| `src/health_index/notify.py` `compose_notifications()` | 只處理批次的 G1／G2／G3（`batch_index`），規則「G1×G3 同窗兩封信」。呼叫端：`src/health_index/batch_avm/lifecycle.py` `run_phase()`（L148、L179）。`run_phase` 在產品程式中**沒有呼叫端**，只有 `tests/test_lifecycle_batch.py` 用（與報告附錄 A2 一致，已用 grep 重查）。 |
| `src/health_index/deploy/alarms.py` `AlarmSink`／`ConsoleSink`／`FileSink`／`dispatch()` | 產品程式**沒有呼叫端**（只有 `build_alarm_event` 被 `demo.py` L880、`monitor.py` L796/L1114 用來算主因）。 |
| 連續製程待辦（`events.Incident`） | 已有通知需要的原料：`line.display_name`、`data_product`、`kind`、`severity`、`top_cause`、`top_contributors`、`direction`（製程種類才有，`episodes.direction_of`／`direction_text`）、`episode.start_ts`／`confirmed_ts`／`last_seen_ts`／`segment_start_ts`／`naive_time`、`detected_at`、`opened_at`、`backfill`、`late_detection_s`、`title_prefix`（效能未驗證）、`evidence[*].performance_unverified`、`after_close`、`history`（含 `severity_up`）。**沒有任何函式把它們組成通知內容。** |
| 品質種類的偏高偏低 | `demo.incident_plans()`（約 L1056）品質分支把 `direction` 設為 `None`（L1084–1086），所以品質待辦沒有「偏高或偏低」。原料在最嚴重窗 `w`：`y_actual_mean`、`yhat_mean`（`score_timeline` L686–694）、`yhat_drift_z`（有正負號）。 |
| 時間顯示規則 | `frontend/workbench.py` `shown_time()`（L43）、`incident_time()`（L63）：有時差 → 台灣時間並標「（台灣時間）」；沒時差（`episode.naive_time`）→ 原寫法加「（資料未標時區）」，不猜。後端（src/）沒有同一套格式化函式。 |
| 效能未驗證標示 | `workbench.unverified_task_label()`（L1407），常數在 `deploy/activation.py` L38、L47、L48。 |
| 產線頁網址 | 目前沒有 `dcc.Location`（grep 確認），通知裡無法放直達連結（P1-5 尚未做）。 |

### 1.3 P2-7 官方測試（benchmark）

| 位置 | 現況與判定 |
|---|---|
| `src/health_index/validation/benchmark.py` `evaluate_dataset()` | 用 `golden_mask` 全段 `HealthIndex().fit(Xg)`，然後：DoD1＝**在同一批 fit 列上**算 `health_index(Xg) > 0.8`（自己考自己）；DoD2＝漂移段整段 `fwer_alarm` 或 HI 低 0.15（**沒有時間**），SPC 盲＝漂移段「任一儀表超 3σ 的列比例」比 golden 多不到 0.15；DoD3＝乾淨段整段 HI > 0.8 且 `fwer_alarm` 為否。整段一次判，不是產品用的「每 60 筆一段、連續 2 段才算」。 |
| `_DEFAULT_SPECS` | synthetic(seed 5)、synthetic_pgn(seed 5)、tep(seed 0)、tep_tp(seed 0)。沒有 IndPenSim、沒有 G1。 |
| `run_benchmark()` | 資料缺 → `RuntimeWarning` 後略過（不會變成「未通過」）。 |
| `tests/test_benchmark.py` | 10 條，鎖上述判定。**本設計不改這個檔、不改 `benchmark.py`**（不得改判定美化結果，Rule 12）。 |
| 產品自己的驗收規則 | `deploy/acceptance.py` `acceptance_from_dataset(name, policy=...)`（3e 新口徑）：段外已確認正常資料夠 → 整段建模、只用段外量誤報（`groups["outside"]`）；偏移群組給 `drift_stats.first_persistent_window`；誤報判準與 95% 上下限在 `deploy/activation.py`（`fpr_upper95`、`fpr_lower95`、`TARGET_FPR=0.05`、`CONFIDENT_WINDOWS=59`）。**成績單直接重用這條路**（同一套「時段、持續 2 段」定義），不另立一套。 |
| 換線回來判定 | `deploy/reentry.py` `judge(points, k)`（P1-6 批次 A1，**目前在工作樹、未提交**）：用同一份 `raw_alarm`／`persisted_alarm` 判 `clean`／`residual`／`drift_later`／`insufficient`。 |
| G1 | `src/health_index/y_history.py` `YHistoryMonitor`；資料 `adapters/instrument_drift.py` `generate()`（純 y，刻意不走 ProcessDataset）。 |
| IndPenSim | `adapters/indpensim.py` `load()` → `BatchDataset`；偵測器 `detectors/batch_dtw.py` `BatchDTW`（`tests/test_indpensim.py` 用參考批 1–20、正常 hold-out 21–40、故障 91–100）。 |
| 文獻（`docs/literature_crossref.md`，唯一真相） | 有：Downs & Vogel 1993（TEP）、Goldrick et al. 2015／2019 與 Mendeley npt257bjxn（IndPenSim）、Nomikos & MacGregor 1994／1995（批次 MSPC、T²／SPE 控制限）、MacGregor & Kourti 1995、Qin 2012、Rieth et al. 2017（TEP 補充模擬資料）。**NOT FOUND**：ARL／平均連串長度、Shewhart 個別值管制圖、EWMA、CUSUM、Clopper–Pearson、Bonferroni、「同等誤報預算下比較偵測延遲」的出處。本設計用到的這些方法一律標「教科書方法，crossref 未登錄（NOT FOUND）」，不引用任何文獻。 |

---

## 2. 問題重現與量測（附腳本與數字）

全部腳本開頭把 `HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR` 設到 `C\hi_data`、`C\hi_models` 並 assert；不 import
`frontend.demo_app`（exp3 只 import `frontend.workbench` 檢查 `event_list` 輸出）。執行方式：
`cd D:\奇美\PIMS資料分析`；`PYTHONPATH=D:\奇美\PIMS資料分析\src;D:\奇美\PIMS資料分析`；`.venv\Scripts\python.exe C\<腳本>`。
exp1、exp2 曾同時執行，表中秒數只當參考。

### 2.1 P2-5（`C\exp3_kpi.py` → `C\exp3_result.json`）

暫存事件檔放 6 件：L1 完成處置 2 小時；L2 誤報 6 分鐘；L3「已知情境忽略」15 天；L4「產線已刪除」系統關案 35 天；
L5 先關 1 小時、重開、再關（從開案算 28 小時）；L6 品質未結。

| 量 | 結果 |
|---|---|
| `stats()["mean_mttr_hr"]` | **307.5**（把忽略 15 天、刪產線 35 天都平均進去） |
| 只算完成處置（L1 2h、L5 28h） | **15.0** |
| `stats()["false_alarm"]` | 1（正確） |
| ROI `n_critical_events` | 2（L1、L5，正確） |
| `incidents_to_csv` 開頭 BOM／表頭有 `closed_by` | 是／是（P1-M1 已做，核對通過） |
| `wb.event_list(ov, ...)` 輸出含「平均處理」「MTTR」「效益」等字樣 | **否**（畫面不顯示任何績效數字） |

### 2.2 P2-6（以 grep 與閱讀重現）

- `grep -rn "compose_notifications\|run_phase"`：只有 `notify.py`、`batch_avm/lifecycle.py` 與 `tests/`。
- `grep -rn "dispatch(\|ConsoleSink\|FileSink"`：src、frontend、tools 都沒有呼叫端。
- 品質待辦 `direction`：`demo.incident_plans` 品質分支固定 `None`；`tests/test_incident_episodes.py` 只對製程種類斷言 `direction`。

### 2.3 P2-7

**(a) 現行 benchmark（v1）**（`C\exp1_benchmark.py` → `C\exp1_result.json` 的 `v1`）：四組都 `passed=True`。
synthetic golden 0.928／clean 0.925／drift 0.277；tep_tp golden 0.916／clean 0.936／drift 0.734（drift 只靠 fwer 抓，
與 benchmark.py 內註解一致）。

**(b) 同一份資料改走產品驗收規則**（同檔 `product`；`acceptance_from_dataset(name, policy=policy.snapshot(None))`）：

| 資料 | 建模方式 | 段外正常（＝乾淨回歸段）持續告警 | 95% 上限 | 偏移段持續告警 | 健康度確認位置 | 同等誤報管制圖 | ±3σ 逐點管制圖 |
|---|---|---|---|---|---|---|---|
| synthetic | 整段 | 0／4 段（單次 0／5） | **52.7%** | 4／4 | 偏移後第 120 筆 | 300 筆內沒確認 | 第 21 筆就叫；正常段每窗單次 60%、持續 40% |
| tep | 整段 | 0／4（單次 1／5） | **52.7%** | 4／4 | 第 120 筆 | 沒確認 | 第 2 筆；正常段每窗單次 100%、持續 80% |
| tep_tp | 整段 | 0／4（單次 0／5） | **52.7%** | 4／4 | 第 120 筆 | 沒確認 | 第 5 筆；正常段每窗單次 100%、持續 80% |
| synthetic_pgn | 前後各半 | 0 段可判定 | 無法估計 | 1 段、無法確認持續 | — | — | 啟用關卡 `fpr_unmeasured`（每段只有 80 筆，不到 2 個 60 筆時段） |

說明：「同等誤報管制圖」＝每支儀表用建模列的平均與標準差算 |z|，一窗取所有儀表所有點的最大 |z|，管制線取建模列
上這個值的 95 百分位（每窗單次誤報約 5%），同樣「連續 2 窗」才算；「±3σ 逐點」＝任何一支儀表任何一點超過 ±3σ。
健康度最快只能在第 k×W＝2×60＝**120 筆**確認（持續告警的結構下限）。

**(c) 加上「沒用過的正常資料」後的誤報**（`C\exp4_holdout.py` → `C\exp4_result.json`；模型＝(b) 的同一顆）：

| 資料 | 沒用過的正常資料怎麼來 | 段數（可判定） | 持續告警 | 95% 上限 | 單次超標 |
|---|---|---|---|---|---|
| tep_tp | m1d00 保時序平穩區中 drift 段之後再隔 200 列的連續 1800 列（建模、乾淨、偏移都沒碰） | 30（29） | 0 | **9.8%** | 0／30 |
| tep（打散版） | m1d00 平穩 pool 中沒被任何段抽到的 2001 列，再 iid 抽 3600 列（有重複列，獨立性弱，須揭露） | 60（59） | 0 | **4.95%** | 3／60 |
| synthetic | 同 seed 的亂數在 5 段之後再抽一段 A（已驗證前段逐位元相同：`synthetic_replay_matches_golden=True`） | 60（59） | 0 | **4.95%** | 1／60 |

結論：要證明「誤報 ≤ 5%」至少要 59 段 0 誤報（`activation.CONFIDENT_WINDOWS`）。tep_tp 的官方資料**最多只有約 30 段**沒用過的
正常資料，所以 tep_tp 的誤報這一格在現有資料下只能是「證據不足」，不能寫通過。

**(d) 換種子**（`C\exp5_seeds.py` → `C\exp5_result.json`）：

- synthetic seed 0–9：產品路徑每個種子都是乾淨回歸 0 持續告警、偏移第 2 段確認；同等誤報管制圖 9／10 個種子在偏移段
  內沒確認，**seed 7 在第 2 段同時確認（打平，不算比較早）**。v1 benchmark 在 **seed 0 未通過**（乾淨段整段 `fwer_alarm`
  為真 → `clean_not_flagged=False`），但產品路徑同一份資料乾淨段只有 1 段單次超標、0 持續。也就是說舊判定與產品規則在
  同一份資料上會給相反答案，成績單必須以產品規則為準、舊判定只列對照。
- tep_tp seed 0–4：全部同上；管制線固定 3.72（種子只影響注入哪幾欄）。

**(e) G1 與 IndPenSim**（`C\exp2_g1_indpensim.py` → `C\exp2_result.json`；種子 0–99；IndPenSim 同等誤報包絡另見 `C\exp2b_indpensim_envelope.py`）：

| G1（合成儀器漂移，每次歷史 200 筆、線上 200 筆） | G1（`YHistoryMonitor`） | ±3σ 個別值管制圖 |
|---|---|---|
| 沒有漂移時，100 次中「至少誤報一次」的次數 | **41**（95% 上限 49.7%） | 53 |
| 緩漂 1.5σ：漂移開始後到第一次告警的中位數（90 百分位） | 66 筆（87） | 86 筆（125）；4 次沒抓到 |
| 緩漂 1.0σ | 73 筆（116） | 95 筆（135）；18 次沒抓到 |
| 階躍 1σ | 8 筆（23） | 25 筆（75） |
| 漂移開始前就告警（前 50 筆平穩期） | 6／100 | 21／100 |
| G1 比管制圖早的次數（緩漂 1.5σ） | 73／100 | — |

| IndPenSim（L5 `BatchDTW`，參考批 1–20） | DTW | 單變數管制圖（逐時間點 ±3σ 包絡） | 同等誤報包絡（留一法 95 百分位，標準差下限 0.05–0.25） |
|---|---|---|---|
| 沒用過的正常批 21–90 被判異常 | **2／70**（95% 上限 8.7%） | 70／70 | 6–7／70 |
| 依操作模式：21–30 配方／31–60 操作員／61–90 APC | 0／10、1／30、1／30 | 10、30、30 | — |
| 故障批 91–100 抓到 | **7／10** | 10／10 | 6–7／10 |

注意：IndPenSim 有些變數在參考批的同一時間點完全相同（配方固定），逐點標準差為 0，±3σ 包絡沒有定義，會把每一批都判
異常（上表 70／70 就是這個原因）；同等誤報包絡加了標準差下限才有意義。IndPenSim 的故障（91–100）單變數就看得到大半
（6–7／10），**不是**「每支儀表都在規格內」的隱性偏移，所以「比管制圖早／管制圖看不到」對 IndPenSim 不適用；DTW 是
整批結束後判，也沒有批內時間可比。

---

## 3. 改法

### 3.1 P2-5：主管數字

**後端（`src/health_index/deploy/events.py`）**

1. 新增模組層常數與函式（放在 `class IncidentStore` **之前**，避開類別內 `list` 方法遮蔽型別註記的既有問題）：
   ```python
   MTTR_REASONS = ("real",)   # 平均處理時間只算「完成處置」
   def mttr_included(item: dict) -> bool:
       """已關案、close_reason 為 real、有 mttr_sec、而且有 opened_at（舊紀錄缺 opened_at 時 mttr 是用資料時間算的，不可信）。"""
   def mttr_excluded_reason(item: dict) -> str | None:
       """已關案但不算進平均處理時間的原因碼：false_alarm／ignore／process_deleted／no_opened_at；算進去或未關案回 None。"""
   def kpi_summary(items: list[dict], *, now: str | None = None, product: str | None = None) -> dict:
       """待辦頁績效列（P2-5）：純函式、確定性（給 now 時）。"""
   ```
   `kpi_summary` 回傳（全部白話以外的原始數字，文字只在 workbench 產生）：
   ```
   {"scope": product or None,
    "active": n, "open": n, "ack": n,
    "month": {"label": "2026-10", "opened": n, "opened_process": n, "opened_quality": n, "opened_backfill": n,
              "closed": n, "closed_false_alarm": n, "no_opened_at": n},
    "false_alarm_total": n, "closed_total": n,
    "mttr": {"mean_hr": float|None, "n": n, "excluded": {"false_alarm": n, "ignore": n, "process_deleted": n, "no_opened_at": n}}}
   ```
   - 月份一律以**台灣時間**（Asia/Taipei）判斷：`opened_at`／`closed_at` 先用既有 `_parse_aware()`（沒時差視為本機時區）轉成
     aware，再 `pd.Timestamp(...).tz_convert("Asia/Taipei")`（與 `workbench.shown_time` 同一個換算方式，不用 zoneinfo，
     避免 Windows 缺 tzdata）。`now` 為 None 時用 `datetime.now().astimezone()`。
   - 「本月新開」用 `opened_at`（系統發現的時間，不是資料時間）；沒有 `opened_at` 的舊紀錄計入 `no_opened_at`、不算進本月。
   - `opened_backfill`＝其中 `backfill=True` 的件數（第一次接手補評會一次開很多件，主管要分得出來）。
   - 「本月關案」用 `closed_at`；`closed_false_alarm`＝本月關案中 `close_reason=="false_alarm"`。
   - `product` 有給時只算 `item["product"] == product` 的件（與 `IncidentStore.list(product=)` 同一個鍵）。
   - 重開過的案：只看目前狀態（`reopen()` 已清掉舊關案欄位），所以一件只算一次；`mttr_sec` 沿用 `close()` 的定義
     （第一次開案到最後一次關案）。
2. 修改 `IncidentStore.stats()`：`mttrs` 改用 `mttr_included(it)`（取代只排除 `false_alarm`）；**既有鍵與意義不變**
   （`closed` 仍是已關案且有 `mttr_sec` 的件數，`tests/test_events.py::test_false_alarm_excluded_from_mttr_and_roi`
   斷言 `closed == 2` 照過），另外**加**鍵 `mttr_n`、`ignore`、`process_deleted`。docstring 寫明排除規則。

**`src/health_index/deploy/demo.py`**

3. `event_overview(store_path, *, avg_loss_per_unplanned_stop=..., now=None, product=None)`：多回 `"kpi": kpi_summary(incs, now=now, product=product)`；
   `roi` 在給 `product` 時只用該產線的件（`estimate_roi` 本身不改）。`incidents` 仍回全部（清單的篩選留在 `wb.event_list`）。
4. `timeline_to_csv()`：回傳值前面加 `"\ufeff"`（與 `incidents_to_csv` 同一做法）。docstring 補一句「開頭帶 BOM，Excel 直接開中文不亂碼」。

**畫面（`frontend/workbench.py`、`frontend/demo_app.py`）**

5. `workbench.event_kpis(kpi, roi, *, scope_name)`（新函式，放在 `event_list` 之前）：沿用 `status_summary()` 的
   `pg-metrics`／`pg-metric` 樣式，一列 5 格＋一張效益卡＋一行小字說明（文字見第 4.1 節）。`mean_hr` 為 None → 顯示「—」與
   「還沒有完成處置的待辦」。
6. `demo_app._events_body()`：`demo.event_overview(_INCIDENTS, avg_loss_per_unplanned_stop=..., product=product)`；在
   `wb.event_list(...)` 之前放 `wb.event_kpis(ov["kpi"], ov["roi"], scope_name=names.get(product) if product else None)`。
   **績效數字不跟著「篩選狀態」與搜尋框變**（只跟產線範圍走，見決定 Q-C2）。事件檔損毀／遺失時維持現狀只顯示提醒，不顯示數字。
7. `roi-loss` 的 Details 標題文字改成「效益估算設定（選填，改了上方效益卡會跟著變）」。

### 3.2 P2-6：通知內容（只做內容與預覽，不寄信）

**新模組 `src/health_index/deploy/notices.py`**（純函式、確定性、不 import 偵測器、不 import `smtplib`／`socket`；放 deploy 層
是因為它讀的是待辦紀錄。`notify.py` 的批次 G1／G3 規則不動）：

```python
NOTICE_EVENTS = ("opened", "escalated", "after_close")

@dataclass(frozen=True)
class IncidentNotice:
    incident_id: str
    event: str            # opened｜escalated｜after_close
    subject: str
    body: str             # 純文字，多行
    fields: dict          # 結構化欄位（之後 SMTP 範本或其他通道用）：line, product, kind, severity, cause,
                          # direction_text, start_text, confirmed_text, worst_text, last_seen_text, opened_text, flags

def data_time_text(item: dict, value) -> str | None   # 規則同 workbench.incident_time（見下）
def record_time_text(value) -> str | None             # 規則同 workbench.shown_time
def unverified_label(item: dict) -> str | None        # 規則同 workbench.unverified_task_label
def notice_event(item: dict) -> str                   # 卡片預覽用：已關案且 after_close.count>0 → after_close；
                                                      # 歷程有 severity_up → escalated；其餘 opened
def incident_notice(item: dict, *, event: str = "opened", line_name: str | None = None) -> IncidentNotice
```

- `data_time_text`／`record_time_text`／`unverified_label` 是 `workbench.incident_time`／`shown_time`／`unverified_task_label`
  的後端版本（之後 Email 由排程程式寄，不能 import frontend）。**不改 workbench**（Rule 3），改用「同輸入同輸出」的對照
  測試鎖住兩邊一致（T6-2、T6-5）。
- 內容規則（缺欄位的舊紀錄一律寫「未記錄」，不丟例外）：
  - 產線：`line_name`（呼叫端由登錄查 display_name）→ `item["line"]["display_name"]` → `item["product"]`。
  - 產品：`item["data_product"]` → `item["episode"]["data_product"]` → 「未記錄」。
  - 種類：`kind=="quality"` →「品質量測偏移」，其餘「製程參數異常」。
  - 嚴重度：`events.SEVERITY_ZH`。主因：`top_cause`，另列 `top_contributors` 前 3 名的名稱。
  - 偏高或偏低：`item["direction"]["text"]` → `episodes.direction_text(item["direction"])` → 「未記錄（開案時沒有記錄偏高偏低）」。
    主旨用短語：`z ≥ 1`「偏高」、`z ≤ −1`「偏低」、`|z| < 1`「關係改變」、品質 `basis=="residual"` 依 `diff` 正負「量測偏高／偏低」、無則不加。
  - 從哪個時段開始偏：`episode.start_ts`（第一個超標時段的開始）、`episode.confirmed_ts`（確認持續異常）；
    有 `segment_start_ts` 時加一句「這段生產從 … 開始（換產品或停機之後的同一段）」。
  - 最嚴重時段 `detected_at`、最後一次超標 `episode.last_seen_ts`；`signal=="cleared"` 加「訊號已解除，尚未關案」。
  - 開案（系統）時間 `opened_at`（用 `record_time_text`）。
  - 標示：`unverified_label(item)` 有值 → 橘字同義句「開這件待辦的模型抓不抓得到偏移沒有驗證過」；`backfill` →
    「補評歷史資料（發現時資料已經過了 X）」，X 用 `late_detection_s`（格式同 `workbench._duration_text`，在 notices 內實作同規則）。
  - 查看方式：「請到『待辦與處置紀錄』搜尋編號 {id}」（P1-5 有網址後改成連結，見第 8 節）。
  - `escalated`：主旨前加「【升級】」，內文加最後一筆 `severity_up` 的「嚴重度 中 → 高、主因 A → B」（與 `events._system_detail` 同說法）。
  - `after_close`：主旨前加「【關案後又異常】」，內文加「已關案（關案人 …），關案之後的資料又有 N 段異常，請考慮重開」。

**品質種類的偏高偏低（`src/health_index/deploy/demo.py`）**

- 新函式 `quality_direction(w: dict) -> dict | None`（放在 `quality_incident_decision` 旁）：
  - 有殘差證據（`w["y_map_health"] is not None` 且 `y_actual_mean`、`yhat_mean` 都有）：`diff = y_actual_mean − yhat_mean`，
    回 `{"variable": "品質量測值", "basis": "residual", "diff": round(diff, 4), "z": None, "text": "實際量測值比模型預測高（低）約 |diff|（時段平均）"}`。
  - 否則有 `yhat_drift_z`：回 `{"variable": "預測品質", "basis": "level", "z": round(z, 2), "text": "預測品質約高（低）於正常 |z| 個波動"}`。
  - 都沒有 → None。
- `incident_plans()` 品質分支：`d["direction"] = quality_direction(w)`（其餘欄位不變）。這只影響**新開**或**嚴重度更新**的品質待辦
  （`upsert_episode` 只在 created／severity_up 寫 `direction`），舊待辦不會被改寫、去重鍵不變（不含 direction）。
- `workbench.episode_notes()` 不用改：它已經先讀 `direction["text"]`。

**畫面**

- `workbench.event_list()` 每張卡片在 `history` 之前加：
  `html.Details([html.Summary("通知信預覽（Email 尚未串接，不會寄出）"), html.Pre(subject + "\n\n" + body, className="pg-notice-preview")], className="pg-help")`，
  事件用 `notices.notice_event(item)`，產線名用 `names.get(item["product"])`。

**未來 SMTP 的接點（本次不做，寫進文件）**：`monitor.sync_incidents()` 內 `inc.upsert_episode(...)` 回傳 `created` → `incident_notice(rec, event="opened")`；
`merged` 且這次歷程最後一筆是 `severity_up` → `escalated`；已關案且 `after_close.count` 增加 → `after_close`。去重鍵建議
`(incident_id, event, status_rev 或 after_close.count)`，屬 SMTP 批次的設計。

### 3.3 P2-7：正式成績單

**原則**：(1) 不改 `validation/benchmark.py` 與 `tests/test_benchmark.py`；(2) 成績單用產品自己的驗收規則（`acceptance_from_dataset(policy=...)`、
`activation`、`reentry.judge`），同一套「時段、持續 2 段」；(3) 每格只有五種結果：通過／未通過／證據不足／不適用／資料沒下載，
沒過的一律列出、不隱藏；(4) 判準常數集中在成績單模組頂端並標「暫定」。

**3.3.1 Adapter：沒用過的正常資料（`n_holdout`，預設 0＝完全不變）**

- `src/health_index/adapters/synthetic.py` `generate(..., n_holdout: int = 0, holdout_gap_minutes: int = 120)`：
  在 `plan` 的 5 段**全部抽完之後**再用同一個 `rng` 抽一段 `("A", W, zeros, "holdout")`（公式與其他段相同），附加在最後；
  既有 5 段逐位元不變（實驗 4 已驗證重演一致）。`campaign_bounds` 多一個 `(start, end, "A")`；`golden_mask`、`drift_mask` 在這段為 False；
  時間戳：原本 `n` 列不變，附加段從 `ts[n-1] + holdout_gap_minutes 分鐘` 起每分鐘一筆（讓它是「停機後回來」的新段，
  與偏移段不會被接成同一段）；Y 依同一 `y_every` 規則抽樣。`n_holdout < 0` → ValueError。
- `src/health_index/adapters/tep.py` `generate(..., n_holdout: int = 0, holdout_gap_minutes: int = 120)`：
  - 保時序（`time_preserving=True`）：從 m1d00 連續游標 `file_cursor["m1d00"] + _TP_GAP` 起取 `n_holdout` 列（實驗 4：
    最多 1800 列）；不夠 → `ValueError("沒用過的正常資料只有 N 列，要求 M 列")`（fail loud，不默默少給）。
  - 打散版：先記下 m1d00 pool 被 golden／clean／drift 抽到的列號，從**沒被抽到的列**以獨立的 `np.random.default_rng(seed + 10_000)`
    iid 抽 `n_holdout` 列（不動原本 `rng` 的序列，原本各段逐位元不變）。
  - `TEPGroundTruth` 加選用欄位 `holdout_pool_rows: tuple | None = None`（打散版記抽樣來源列號、保時序記來源區間），只給測試核對不重疊。
  - 兩模式都加時間缺口（同 synthetic）。
- `registry` 不用改（builder 都是 `**kw` 透傳）；`synthetic_pgn` 透過 `synthetic.generate` 一起支援。共用 `adapters/base.GroundTruth` **不改**。

**3.3.2 新模組 `src/health_index/validation/scorecard.py`**

```python
STATUSES = ("pass", "fail", "insufficient", "not_applicable", "skipped")
STATUS_ZH = {"pass": "通過", "fail": "未通過", "insufficient": "證據不足", "not_applicable": "不適用", "skipped": "資料沒下載，未評"}
# 暫定判準（都要在成績單上印出來）
FPR_TARGET = activation.TARGET_FPR          # 5%
RECALL_MIN = 0.5                            # 沿用驗收 recall_ok（> 50%）
SPC_BLIND_MAX = 0.15                        # 沿用 benchmark／驗收 spc_blind_max
SPC_MATCHED_QUANTILE = 0.95                 # 同等誤報管制圖：建模列滑動窗最大|z| 的 95 百分位
G1_RUNS, G1_RUN_LEN = 100, 200              # G1：100 個種子、每次線上 200 筆
INDPENSIM_REF, INDPENSIM_NORMAL, INDPENSIM_FAULTY = range(0, 20), range(20, 90), range(90, 100)

@dataclass(frozen=True)
class Check:
    dod: str; item: str; status: str; value: str; reason: str | None; basis: dict
@dataclass(frozen=True)
class DatasetCard:
    dataset: str; title: str; kind: str; spec: dict; checks: tuple; legacy_v1: dict | None; notes: tuple; seconds: float

def fpr_status(k: int, n: int, target: float = FPR_TARGET) -> str      # upper95 ≤ target → pass；lower95 > target → fail；n=0 或其餘 → insufficient
def matched_spc(X, fit_rows, eval_rows, window, k, *, quantile=SPC_MATCHED_QUANTILE) -> dict  # {limit_z, first_window, first_row}
def point_spc(X, fit_rows, eval_rows) -> dict                            # ±3σ 逐點：first_row、每點超標率
def continuous_card(name, spec, *, n_holdout) -> DatasetCard
def g1_card(*, seeds=range(G1_RUNS)) -> DatasetCard
def indpensim_card(*, data_dir=indpensim.DEFAULT_DIR) -> DatasetCard
def run_scorecard(*, only: tuple | None = None, now: str | None = None) -> dict   # {"meta", "cards", "summary"}
def render_markdown(result: dict) -> str
def main(argv: list[str] | None = None) -> int                            # python -m health_index.validation.scorecard --out DIR [--only ...]
```

`DEFAULT_CARDS`（與 v1 規格相同的種子與強度，另加 holdout 列數）：

| 卡片 | 規格 | n_holdout |
|---|---|---|
| synthetic | seed 5, drift 1.2 | 3600 |
| synthetic_pgn | seed 5, drift 1.2 | 3600 |
| tep | seed 0, drift 1.0 | 3600 |
| tep_tp | seed 0, drift 0.7 | 1800（資料上限） |
| indpensim | 參考 1–20、正常 21–90、故障 91–100 | — |
| g1 | instrument_drift，seed 0–99 | — |

**連續製程卡 `continuous_card`**（每項都用產品驗收路徑同一顆模型）：

1. `rep, bundle = acceptance_from_dataset(name, policy=policy.snapshot(None), return_bundle=True, n_holdout=..., **spec)`。
   `policy.snapshot(None)` 是程式預設值（不讀使用者的 policy.json），寫進 `meta.policy_values`。
2. **DoD1 正常不亂報（沒用過的正常資料）**：`o = rep.groups["outside"]`；口徑取 `activation.criteria_from_values(policy values)["alarm_count"]`
   （預設 2＝持續告警）；分子分母與上下限一律用 `activation.fpr_view(o, alarm_count)`（畫面與啟用關卡共用的同一個函式，不自己算）；
   `status = fpr_status(view["alarms"], view["denom"])`（內部也用 `activation.fpr_upper95`／`fpr_lower95`）；value 例：
   「持續告警 0／63 段，誤報率 95% 上限 4.6%；單次超標 3／65 段」。basis 記 `rows`、`row_runs`、`includes_clean_reentry`、
   `capped`。另附一行**舊判定**對照（v1 `golden_health` 是在建模資料上算的，標「自己考自己，不作為通過依據」）。
3. **DoD2-1 偏移確實是隱性的**：`rep.spc_blind`（越界增量 < 0.15）→ pass／fail；None → not_applicable。
4. **DoD2-2 抓得到**：`rep.drift_stats["persistent"] ≥ 1` → pass；0 → fail；偏移段可判定持續的段數為 0（例如 synthetic_pgn
   偏移段只有 1 個 60 筆時段）→ insufficient（reason：「偏移段只有 N 個時段，持續告警至少要 k 個」）。
5. **DoD2-3 比管制圖早**：`hi_row = drift_stats["first_persistent_window"] × W`（**確認持續告警**的位置，不是第一個單次超標）；
   `m = matched_spc(X, spc_ref_rows, drift_rows, W, k)`，`spc_ref_rows` 用驗收同一個定義（`acceptance._acceptance_from_frame_v2`
   內的 `groups["spc_ref"]`，但它**沒有存進報告**，所以在成績單重算：整段建模＝`bundle.training_rows` 扣掉 `gt.drift_mask` 為真的列；
   前後各半＝`rep.groups["inside"]["row_runs"]` 展開的列）。`hi_row` 為 None → fail；`m.first_row` 為 None → pass（value：「健康度在偏移開始後
   第 120 筆確認；同等誤報的管制圖到段尾第 300 筆都沒確認，至少早 180 筆」）；`hi_row < m.first_row` → pass；否則 fail
   （同時確認＝「沒有比較早」）。basis 另附 `point_spc`：逐點 ±3σ 的第一筆與它在沒用過正常資料上的每點／每窗超標率，
   value 第二行寫「現場常見的 ±3σ 逐點畫法在第 5 筆就叫，但在沒用過的正常資料上每 60 筆有 X% 會叫，不能拿來比早晚」。
   `matched_spc` 校準：在 `spc_ref_rows` 上以步長 1 的滑動窗取「窗內所有儀表所有點的最大 |z|」，管制線取其 95 百分位；評估時
   從 `eval_rows` 第一列起每 W 列一窗，窗內最大 |z| 超線＝單次，連續 k 窗＝確認（與 `_PersistGrid` 同累計規則；每個連續列區段
   各自起算）。
6. **DoD3 分得出乾淨回歸與殘留**：用驗收同一套分段（`demo._timeline_scope(bundle, fr, W, stop_gap)["segments"]`）把乾淨回歸段列、
   偏移段列各自 `acceptance._score_group(...)`，`WindowScore` 轉 dict（`dataclasses.asdict`）後丟 `reentry.judge(points, k=k)`。
   乾淨段 `verdict=="clean"` **且** 偏移段 `verdict=="residual"` → pass；否則 fail，value 列出兩段的判定碼與理由（`reason`）。
   另在 notes 揭露畫面措辭：`ev = reentry.evidence_of(demo._acceptance_dict(rep), k=k)`、`g = reentry.grade(乾淨段的 judge 結果, ev)`；
   `g == "clean_verified"` 時畫面會寫「乾淨回來了」，其餘寫「沒看到持續偏移」（每段 5 窗多半是後者，依 Q-R7 這是預期，不算未通過）。
   **依賴**：`reentry.py` 必須已提交（P1-6 批次 A1）。實作時若尚未提交，本項先回 `not_applicable`（reason「換線回來判定模組尚未合併」），
   **不得**退回自己另寫一套判定。
7. `legacy_v1 = asdict(evaluate_dataset(name, **spec))`（**不帶 n_holdout**，與 v1 完全相同的呼叫）＋`passed`，原樣存放。
8. `FileNotFoundError`（資料沒下載）→ 整張卡 `skipped`，每項 `skipped`。

**G1 卡 `g1_card`**（`instrument_drift.generate` 只吃 y，不走 ProcessDataset）：

- DoD1：`drift_total_sigma=0`、`n_stable=50, n_drift=150`，`YHistoryMonitor().fit(y_golden).score(y_online)["summary"]["alarm"]`，
  數「至少誤報一次的次數 / 100」→ `fpr_status`（口徑：每 200 筆線上化驗值為一次；**暫定，見 Q-C7**）。現況 41／100 → fail。
- DoD2：緩漂 1.5σ（另附 1.0σ、階躍 1σ 於 basis）；G1 延遲＝`first_alarm_idx − drift_start`（負值＝漂移前就告警，計入
  「漂移前誤報」不計入延遲）；管制圖＝個別值 ±3σ（歷史 Y 的平均、標準差）。pass 條件：**G1 延遲中位數 < 管制圖延遲中位數，
  且 G1 沒漂移時的誤報次數 ≤ 管制圖**（先確定 G1 不是靠比較吵才比較早）。現況 66 < 86、41 ≤ 53 → pass。
- DoD3：not_applicable（「G1 只看化驗值自己有沒有慢慢偏，沒有換線回來的結構」）。
- notes：「資料是合成儀器漂移（專案指定的 G1 標準答案），不是真實儀器」；「沒有漂移時的誤報標準屬『每目標驗收指標』，使用者
  2026-07 定調暫緩，此處為暫定」。

**IndPenSim 卡 `indpensim_card`**（L5 `BatchDTW`；P2-4 的批次 AVM 路徑完成後另加一張「批次 AVM」卡，本設計不做）：

- DoD1：`BatchDTW().fit(batches[0:20])`，`is_deviation` 在批 21–90 → `fpr_status(flagged, 70)`；basis 依操作模式分三組。現況 2／70 → insufficient（上限 8.7%）。
- DoD2-2 故障批抓得到：91–100 被判異常比例 > `RECALL_MIN` → pass。現況 7／10 → pass。
- DoD2-1／DoD2-3：not_applicable，reason「IndPenSim 的故障單變數也看得到大半（同等誤報包絡 6–7／10），不是隱性偏移；DTW 是整批
  判定，沒有批內時間可比」，basis 附同等誤報包絡的數字（`matched_envelope`：參考批留一法 max|z| 的 95 百分位，標準差下限 0.1）。
- DoD3：not_applicable（「每批獨立，沒有換線回來的結構」）。

**輸出與一鍵**

- `python -m health_index.validation.scorecard --out <資料夾>`（`--out` 省略時寫到目前目錄下 `scorecard_output\YYYYmmdd-HHMMSS\`，
  並在 `.gitignore` 加 `scorecard_output/`）；`--only synthetic,g1` 只跑指定卡（測試與快速檢查用）。
- 寫出 `scorecard.json`（UTF-8）與 `scorecard.md`（UTF-8 加 BOM，記事本與 Excel 外的編輯器都不亂碼）。
- `meta`：產生時間、git commit（`git rev-parse HEAD`，失敗寫「未知」）、`bundle._versions()`、`policy.snapshot(None)["values"]`、
  每個資料檔的 sha256（`data/tep/m1d00.mat` 等、`data/indpensim/process_only.csv`；2.57GB 原檔不雜湊）、各卡耗時、全部判準常數。
- `summary`：通過、未通過、證據不足、不適用、未評各幾項；**標題只有在「沒有未通過、沒有證據不足、沒有未評」時才寫「三條成功標準
  全部通過」**，否則寫「還有 N 項沒過、M 項證據不足、K 組資料沒評」並在最上方列出這些項目。
- 預估耗時（exp1／exp2 的量測加總）：約 1–2 分鐘（Rule 6：離線工具，不進線上路徑）。

---

## 4. 畫面與輸出文字草稿（白話）

### 4.1 待辦頁績效列（P2-5）

標題列下方、篩選列上方：

```
[全廠｜或：產線 反應器一線] 的處理績效（不受上方「篩選狀態」影響）
┌待處理────┐┌本月新開────────────┐┌本月關案──────┐┌誤報（累計）┐┌平均處理時間──────────┐
│ 5 件      ││ 12 件                ││ 9 件           ││ 3 件        ││ 6.4 小時              │
│待認領 2、 ││製程 10、品質 2；      ││其中確認誤報 1 件││             ││依 8 件完成處置的待辦   │
│處理中 3   ││含補評歷史資料 4 件    ││                ││             ││                        │
└──────────┘└────────────────────┘└──────────────┘└───────────┘└──────────────────────┘
平均處理時間＝系統開案到關案的時間，只算「完成處置」的待辦；不算確認誤報（3 件）、已知情境註記忽略（1 件）、
產線刪除時系統自動關掉的（2 件）、缺開案時間的舊紀錄（0 件）。重開過的待辦從第一次開案算到最後一次關案。
「本月」依台灣時間，按系統開案時間計（不是資料時間）；補評歷史資料是第一次接手時補評舊資料開的，不是本月才發生。

效益估算（情境假設，不是實際損益）
完成處置的高嚴重度待辦 2 件 → 假設其中一半真的避免了非計畫停車（1.0 次）→ 估計省下 1,000,000 元
假設：每次非計畫停車損失 1,000,000 元（可在下方「效益估算設定」修改）、避免比例 0.5。上線後請以實際避免的停車回填校正。
```

平均處理時間沒有資料時：「—（還沒有完成處置的待辦）」。

### 4.2 通知信預覽（P2-6）

卡片上可展開的區塊標題：「通知信預覽（Email 尚未串接，不會寄出）」。範例（製程）：

```
主旨：[高] 反應器一線／產品 A：製程參數異常－xmeas07 偏高

反應器一線（產品 A）出現持續的製程參數異常，嚴重度：高。
・從哪個時段開始偏：2026-10-09 08:00（台灣時間）這個時段開始超標，09:00 確認為持續異常。
  這段生產從 2026-10-09 06:30（台灣時間）開始（換產品或停機之後的同一段）。
・偏高或偏低：xmeas07 約高於正常 3.2 個波動。
・最先要查的參數：xmeas07、xmeas09、xmeas21。
・最嚴重的時段：2026-10-09 09:00（台灣時間）；最後一次超標：2026-10-09 10:00（台灣時間）。
・系統開案時間：2026-10-09 10:05（台灣時間）。
・注意：開這件待辦的模型抓不抓得到偏移沒有驗證過，請對照現場紀錄判斷是否真的有偏移。   ← 只有效能未驗證時出現
請到「待辦與處置紀錄」搜尋編號 INC-0007 查看異常證據並處理。
```

（範例時間為示意，實作用待辦紀錄的實際時間。）品質種類的偏高偏低句型：「實際量測值比模型預測高約 0.82（時段平均）」或
「預測品質約低於正常 3.4 個波動」。資料沒有時差時，每個資料時間後面寫「（資料未標時區）」而不是「（台灣時間）」。
升級：主旨前加「【升級】」，內文第一行「嚴重度 中 → 高，主因 xmeas09 → xmeas07」。關案後又異常：主旨前加「【關案後又異常】」，
內文「這件待辦已由 王小明 關案，關案之後的資料又有 2 段異常，請考慮重開」。

### 4.3 成績單 `scorecard.md`（P2-7）開頭範例

```
# 三條成功標準成績單（2026-10-xx 產生，程式版本 abc1234）

還有 2 項沒過、4 項證據不足（下面先列）。成績單用的是產品上線驗收同一套規則：每 60 筆一個時段、連續 2 個時段超標才算告警，
誤報只在建模和驗收都沒用過的正常資料上量。

## 沒過或證據不足的項目
- 合成 G1（儀器漂移）｜成功標準① 正常不亂報｜未通過：沒有漂移時，100 次（每次 200 筆化驗值）有 41 次至少誤報一次。
- TEP 保時序｜成功標準① 正常不亂報｜證據不足：沒用過的正常資料只有 33 段，0 次持續告警，但要 59 段才能證明誤報 ≤ 5%（目前只能說 ≤ 8.7%）。
- …

## 各組資料
### TEP 保時序（最接近真實工廠）
| 成功標準 | 項目 | 結果 | 數字 |
| ① 正常不亂報 | 沒用過的正常資料 | 證據不足 | 持續告警 0／33 段，95% 上限 8.7% |
| ② 比管制圖早 | 偏移是隱性的 | 通過 | 單一儀表越界只比正常多 −1.2 個百分點 |
| ② | 抓得到 | 通過 | 偏移段 4／4 段持續告警 |
| ② | 比管制圖早 | 通過 | 偏移開始後第 120 筆確認；同等誤報的管制圖到第 300 筆都沒確認，至少早 180 筆 |
| ③ 分得出乾淨與殘留 | 換線回來判定 | 通過 | 乾淨回歸段：clean；殘留偏移段：residual（畫面措辭：沒看到持續偏移） |
| 舊判定（對照，不作為通過依據） | v1 benchmark | 通過 | 正常期健康度 0.916（在建模資料上自己考自己） |

判準（暫定）：誤報目標 5%（95% 上限 ≤ 5% 才算通過、下限 > 5% 算未通過、其餘證據不足）；抓到＝偏移段至少一次持續告警；
「比管制圖早」與同等誤報的單變數管制圖比（每窗誤報約 5%、同樣連續 2 窗）…
```

表中數字為示意，實際以產出為準（tep_tp 的「33 段」＝乾淨回歸 4 段可判定＋holdout 29 段的估計）。

---

## 5. 資料格式變更與相容

| 變更 | 相容做法 |
|---|---|
| `IncidentStore.stats()` 的 `mean_mttr_*` 改為只算完成處置 | 鍵名不變；新增鍵 `mttr_n`、`ignore`、`process_deleted`。數字會變小（排除忽略、刪產線關案、缺開案時間），績效列小字寫明。舊紀錄不遷移。 |
| `demo.event_overview()` 多回 `kpi` | 純加法；既有呼叫端不受影響。 |
| `timeline_to_csv()` 開頭加 BOM | 只影響下載檔；`tests/test_p2_backend.py::test_timeline_to_csv_has_header` 用 `in` 斷言，照過。若有人用程式讀這份 CSV 要用 `utf-8-sig`（寫進 docstring）。 |
| 品質待辦 `direction` 由 None 變成 dict（`variable`、`basis`、`z`、`diff`、`text`） | 只有新開或嚴重度更新的品質待辦會寫；舊品質待辦維持 None，卡片與通知寫「未記錄」。去重鍵不含 direction，不會重開。 |
| 新增 `deploy/notices.py` | 不寫檔、不改任何儲存格式。 |
| `synthetic.generate`／`tep.generate` 新參數 `n_holdout=0`、`holdout_gap_minutes=120`；`TEPGroundTruth.holdout_pool_rows=None` | 預設值下輸出逐位元不變（T7-1 鎖住）；共用 `GroundTruth`、`interface.py` 不動。 |
| 新增 `validation/scorecard.py` 與輸出 `scorecard.json`／`scorecard.md` | 新檔；JSON 帶 `schema: 1`，日後改格式要遞增。 |

---

## 6. 測試清單（每條 WHY；拿掉功能會紅）

慣例：`tests/` 下新檔；UI 測試沿用 `tests/test_storage_safety.py` 的 `_patch_ui(monkeypatch, models, data)` 與 conftest 的暫存目錄。
「拿掉會紅」欄寫的是用來檢查測試有效的突變（mutation）。

### P2-5（`tests/test_event_kpis.py`）

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| T5-1 | `test_mttr_only_counts_real_handling`：完成處置 2h、忽略 15 天、刪產線關案 35 天、誤報 6 分 → `stats()["mean_mttr_hr"] == 2.0`、`kpi_summary(...)["mttr"]["n"] == 1`、`excluded` 三類各 1 | 平均處理時間是給主管看「真的處理一件要多久」；忽略與系統自動關案混進去，實測從 15 小時被灌成 307 小時 | `mttr_included` 改回只排除 false_alarm |
| T5-2 | `test_mttr_skips_legacy_without_opened_at`：直接寫一筆沒有 `opened_at`、`close_reason="real"`、`mttr_sec` 有值的舊紀錄 → 不算入平均、`excluded["no_opened_at"]==1` | 舊紀錄的處理時間是用資料時間算的，資料時間可能是好幾年前，平均會被一筆拉爆 | 拿掉 opened_at 條件 |
| T5-3 | `test_reopened_case_counted_once`：關→重開→再關 → `mttr["n"]==1`，值＝最後關案−第一次開案 | 重開不能讓一件變兩件，也不能用第一次的錯誤關案時間 | `kpi_summary` 改成讀歷程每次關案 |
| T5-4 | `test_month_uses_taiwan_time`：`opened_at` 為 `2026-09-30T16:30:00+00:00`（台灣 10/01 00:30）、`2026-09-30T23:30:00+08:00`、`2026-10-01T00:10:00+08:00`，`now="2026-10-15T12:00:00+08:00"` → `month["opened"]==2` | 工廠月報以台灣日期為準；用 UTC 會把月初半夜的案算到上個月 | 月份改用 UTC 或字串前 7 碼 |
| T5-5 | `test_month_separates_backfill_and_kind`：2 件 backfill、1 件品質 → `opened_backfill==2`、`opened_quality==1` | 第一次接手補評會一次開很多件，主管要分得出是不是本月真的變多 | 拿掉 backfill 欄 |
| T5-6 | `test_false_alarm_counts_follow_reopen`：誤報關案後重開 → `false_alarm_total==0` | 重開表示不是誤報，留著會讓誤報數字失真（與 `test_incident_lifecycle.py` L78 同義，這裡鎖 kpi） | kpi 改讀歷程中的 close reason |
| T5-7 | `test_kpi_product_scope`：兩條線各 1 件 → `kpi_summary(..., product="L1")` 只算 L1；`event_overview(product=)` 的 roi 也只算 L1 | 從產線頁進待辦時，數字要是這條線的 | 忽略 product 參數 |
| T5-8 | `test_event_page_shows_kpis_without_export`（UI）：暫存事件檔放 T5-1 的資料，`ui._events_body('events', 0, 2_000_000, 'active')` 的字串含「平均處理時間」「2.0 小時」「誤報」「本月新開」「估計省下 1,000,000」（完成處置的高嚴重度 1 件 × 0.5 × 2,000,000）；把 `roi_loss` 改 1_000_000 → 「估計省下 500,000」 | 報告驗收句「主管不必匯出 Excel 就看得到這些數字」；效益輸入框要真的有作用 | 拿掉 `wb.event_kpis` 那一行或不傳 roi |
| T5-9 | `test_kpis_ignore_status_filter`：`status='closed'` 與 `'active'` 兩次呼叫的績效列文字相同 | 篩選清單不能讓績效數字跟著變（否則主管看到的是篩過的數字） | 把 kpi 改成用篩過的清單算 |
| T5-10 | `test_timeline_csv_opens_in_excel`：`demo.timeline_to_csv(pts)` 以 `"\ufeff"` 開頭，且 `pts` 的中文 reasons 原樣在內 | 時間線 CSV 有中文原因欄，沒有 BOM 時 Excel 直接開會亂碼 | 拿掉 BOM |
| 既有 | `tests/test_incident_lifecycle.py::test_csv_has_closer_history_and_opens_in_excel` | 待辦 CSV 的 BOM 與關案人欄（P1-M1 已做），本批核對、不改 | — |

### P2-6（`tests/test_incident_notices.py`）

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| T6-1 | `test_notice_has_required_facts`（parametrize 五項）：用 `upsert_episode` 建一件製程待辦（display_name「反應器一線」、data_product「A」、direction z=3.2、episode start/confirmed/segment_start、opened_at）→ `subject+body` 依序含：產線名、「產品 A」或「（產品 A）」、「偏高」與「約高於正常 3.2 個波動」、開始時段的台灣時間字串、開案時間 | 使用者要求通知一定要有：時間、產線、產品、偏高或偏低、從哪個時段開始偏；缺一項就無法靠信件決定要不要去現場 | 任一欄位不寫進 body |
| T6-2 | `test_notice_time_matches_card`：四種輸入（aware、naive、`episode.naive_time=True` 的 UTC 存檔值、None）→ `notices.data_time_text(item, v) == workbench.incident_time(item, v)`、`record_time_text(v) == workbench.shown_time(v)` | 通知和畫面差 8 小時會讓人找錯時段；沒時差的資料不得標成台灣時間（P0 收尾規則） | notices 改成一律轉台灣時間 |
| T6-3 | `test_quality_direction_in_notice`：`demo.quality_direction` 對 (a) `y_map_health=0.4, y_actual_mean=10.8, yhat_mean=10.0` 回 basis residual、text 含「比模型預測高」；(b) 只有 `yhat_drift_z=-3.4` 回 level、「約低於正常 3.4」；(c) 都沒有回 None；並用 `incident_plans` 跑一個品質期間，確認計畫的 `direction` 不是 None | 品質待辦原本沒有偏高偏低，通知就少了一項必要內容 | `incident_plans` 品質分支改回 None |
| T6-4 | `test_notice_legacy_record`：只有舊欄位（id、product、detected_at、severity、top_cause、status）的紀錄 → 不丟例外，body 含「未記錄」 | 舊 incidents.json 不遷移，預覽不能讓整頁壞掉 | 改用 `item["episode"]["start_ts"]` 直接取值 |
| T6-5 | `test_notice_flags_unverified_and_backfill`：`title_prefix="離線回播・效能未驗證"`、證據帶 `performance_unverified` 的兩種案，`notices.unverified_label == workbench.unverified_task_label`，body 含「沒有驗證過」；`backfill=True, late_detection_s=7200` → 含「補評歷史資料」「2.0 小時」 | 效能未驗證、補評歷史資料是使用者裁決要「每件都標」的，信件也要標，不然收信人會當成確定的新異常 | 拿掉這兩段 |
| T6-6 | `test_notice_events`：歷程有 `severity_up`（warning→critical、主因 A→B）→ `notice_event=="escalated"`，主旨有「【升級】」、內文「中 → 高」；已關案且 `after_close.count=2` → `after_close`、內文「又有 2 段異常」 | 升級與關案後又異常是兩種要通知的情況，內容要分得出來 | `notice_event` 一律回 opened |
| T6-7 | `test_notice_pure_and_sends_nothing`：同輸入兩次結果相等；`inspect.getsource(notices)` 不含 `smtplib`、`socket`、`requests`、`urllib` | SMTP 串接暫緩（使用者裁決），預覽不得意外寄信或連網；確定性（Rule 5） | 加入任何傳輸程式 |
| T6-8 | `test_event_card_has_notice_preview`：`str(wb.event_list(ov, names, "all"))` 含「通知信預覽（Email 尚未串接，不會寄出）」與 T6-1 的主旨 | 驗收句「Email 自動通知接上前完成」＝現在就能在畫面看到會寄什麼 | 拿掉卡片上的 Details |
| 既有 | `tests/test_notify.py`、`tests/test_lifecycle_batch.py`、`tests/test_batch_avm_isolation.py` | 批次 G1×G3 兩封信規則與隔離不變 | — |

### P2-7（`tests/test_holdout_adapters.py`、`tests/test_scorecard.py`）

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| T7-1 | `test_synthetic_holdout_keeps_existing_rows`：`generate(seed=5, drift_strength=1.2)` 與加 `n_holdout=600` 比：前 1500 列 frame 完全相等、`campaign_bounds[:5]` 相同、新段標籤 "A"、`golden_mask`／`drift_mask` 在新段全 False、新段第一筆時間與前一筆相差 ≥ 120 分鐘 | 加了沒用過的正常資料不能偷偷改動原本的資料，否則新舊成績不可比；時間缺口讓它成為獨立的一段，不會和偏移段接在一起算連續告警 | 把 holdout 抽樣放到原本 5 段之前，或拿掉時間缺口 |
| T7-2 | `test_tep_holdout_unused_rows`（缺 .mat 時 skip）：tep_tp `n_holdout=1800` 的來源區間與 golden、clean、drift 不重疊；`n_holdout=5000` → ValueError；打散版 `holdout_pool_rows` 與各段抽到的列號交集為空，且原本各段逐位元不變 | 「沒用過」必須真的沒用過；資料不夠要明講，不能默默少給 | 從 golden 區間取 holdout，或超量時截斷不報錯 |
| T7-3 | `test_fpr_status_three_states`：`fpr_status(0, 59)=="pass"`、`(0, 30)=="insufficient"`、`(10, 60)=="fail"`、`(0, 0)=="insufficient"` | 只考 4 段沒誤報不等於誤報 ≤ 5%（上限 52.7%）；樣本不足不得標通過 | 改成點估計 ≤ 5% 就通過 |
| T7-4 | `test_scorecard_dod1_uses_unseen_rows`：`continuous_card("synthetic", ...)` 的 DoD1 basis `row_runs` 全部在乾淨回歸段或 holdout 段內，與 `bundle.training_rows` 無交集 | 報告指出舊 benchmark「正常不亂報」是拿建模資料自己考自己 | DoD1 改用 golden 列 |
| T7-5 | `test_matched_spc_is_budget_matched`：p=22、W=60 的獨立常態資料（無偏移）：`matched_spc` 在另一段同分布資料上每窗單次超標率 ≤ 0.15；同資料 ±3σ 逐點規則的每窗超標率 ≥ 0.5 | 比早晚之前要先把兩邊的誤報拉平，否則越吵的管制圖永遠「比較早」 | `matched_spc` 改用固定 3σ |
| T7-6 | `test_earlier_uses_confirmation_row_and_ties_fail`：構造 drift_stats `first_persistent_window=2`、W=60 → `hi_row==120`；管制圖第 120 筆也確認 → fail（「沒有比較早」）；管制圖沒確認 → pass | 「早」要用會變成待辦的持續告警位置比，不能拿單次超標充數；打平不算早（實測 synthetic seed 7 就是打平） | 改用第一個單次超標或 `<=` |
| T7-7 | `test_dod3_turns_red_without_drift`：synthetic `drift_strength=0` 跑 `continuous_card` → DoD3 為 fail（偏移段不是 residual）；`drift_strength=1.2` → pass（`reentry.py` 未合併時本測試 skip，原因寫明） | 拿掉偏移時成績單必須變紅，證明這格真的在分辨，不是一律通過 | DoD3 改成只看乾淨段 |
| T7-8 | `test_report_lists_failures_first`：用假的 `DatasetCard`（含 fail、insufficient、skipped 各一）呼叫 `render_markdown` → 標題不含「全部通過」，「沒過或證據不足的項目」區塊依序列出這三項 | Rule 12：成績單不得只列通過項；沒評的資料不能看起來像通過 | 標題只看 fail |
| T7-9 | `test_missing_dataset_is_skipped`：`continuous_card("tep", {...}, data_dir="data/__none__")` → 卡片 `skipped`、summary 的未評數 1 | v1 遇資料缺只發警告就略過，「全過」會遮蔽涵蓋率縮水 | 把 FileNotFoundError 吞掉當通過 |
| T7-10 | `test_legacy_v1_unchanged`：scorecard 卡片的 `legacy_v1` 與 `evaluate_dataset("synthetic", seed=5, drift_strength=1.2)` 的欄位逐一相等 | 不得改舊判定美化結果；舊判定要原樣留作對照 | scorecard 改用帶 n_holdout 的資料算舊判定 |
| T7-11 | `test_g1_card_counts_runs_not_points`：`g1_card(seeds=range(20))` 的 DoD1 basis `runs==20`、`runs_with_alarm` 等於逐一呼叫 `YHistoryMonitor` 的結果；DoD2 的 pass 條件包含「G1 誤報不多於管制圖」（構造一個假結果：G1 較早但誤報較多 → fail） | G1 要先證明不是靠比較吵才比較快；誤報要以「一段期間至少誤報一次」計，不是每筆 | 拿掉誤報比較條件 |
| T7-12 | `test_indpensim_card_uses_unseen_batches`（缺資料 skip）：DoD1 basis 的批號是 21–90、不含參考批 1–20；DoD2-1／DoD2-3 為 not_applicable 且 reason 非空 | 參考批不能拿來量誤報；不適用要寫出原因，不能空白 | DoD1 用 1–40 |
| T7-13 | `test_cli_writes_files`：`main(["--out", tmp, "--only", "synthetic,g1"])` 回 0，`scorecard.json` 可讀、`schema==1`、`scorecard.md` 以 BOM 開頭；兩次執行去掉 `meta.generated_at`、`seconds` 後 JSON 相同 | 一鍵產出、可重現（確定性） | 輸出含亂數或時間戳在判定內 |

不跑整套成績單的單元測試（耗時）；T7-4／T7-7／T7-10 只跑 synthetic（數秒）。完整成績單在批次 C8 由人工執行一次，把輸出
`scorecard.md` 的摘要抄進 devlog。

---

## 7. 風險

1. **平均處理時間數字會變小**：排除後與舊數字不同，使用者可能以為效率變好。→ 績效列小字列出排除件數（4.1 節）。
2. **時間格式兩份實作**（workbench 與 notices）：日後只改一邊會不一致。→ T6-2、T6-5 對照測試；兩份都在 docstring 互相指名。
3. **tep_tp 誤報永遠「證據不足」**：現有官方資料只有約 30 段沒用過的正常資料（上限約 8.7–9.8%）。這是資料量限制，不是程式問題；
   成績單寫明。若要變通過，需要更多 TEP 保時序正常資料（Q-C8）。
4. **打散版 TEP 的 holdout 有重複列**（從 2001 列 iid 抽 3600 列）：上限 4.95% 偏樂觀。→ notes 揭露；保時序版才是主要依據。
5. **「同等誤報管制圖」是本設計選的比較方式**（crossref NOT FOUND）：若使用者要求和現場畫法比，結論會相反（逐點 ±3σ 第 2–21 筆就叫）。
   → 兩種都列、以同等誤報判通過，並請使用者裁決（Q-C5）。
6. **「比管制圖早」的解析度只有一個時段（60 筆）**：健康度最快第 120 筆確認；管制圖同樣在第 2 段確認就打平（synthetic seed 7）。
   成績單用單一種子（與 v1 相同），種子敏感性只在 notes 揭露（exp5：synthetic 10 個種子 9 個比較早、1 個打平）。
7. **DoD3 依賴 P1-6 的 `reentry.py`**：尚未提交。→ 批次 C6 排在 P1-6 A1 合併之後；未合併時該格為不適用並寫原因，不另寫判定。
8. **G1 判準未定**（使用者曾定調「每目標驗收指標」暫緩）：成績單的 G1 誤報標準是暫定（Q-C7）。G1 目前未通過，P2-1（另一位設計者）
   會改 G1；成績單只量，不改 G1。
9. **IndPenSim 逐點包絡在配方固定的變數上沒有定義**：同等誤報包絡加標準差下限（0.1，標準化單位），下限值會影響數字（0.05–0.25 → 6–7／70）。
   只放在 basis 當背景，不作為通過依據。
10. **成績單耗時**：約 1–2 分鐘；不進線上路徑（Rule 6 離線工具）。
12. **加了 holdout 會改變 synthetic_pgn 的建模方式**：沒有 holdout 時段外可判定 0 段 → 前後各半；有 holdout → 整段建模（`plan_fit` 規則）。
    其他三組本來就是整段建模，模型不變（exp1／exp4 用的是同一顆）。synthetic_pgn 加 holdout 後的數字**未實測**（NOT VERIFIED），C6 實作時
    第一次跑要記錄；它的偏移段只有 80 筆（1 個時段），DoD2「抓得到」預期是「證據不足」。
11. **品質待辦加 direction 後，`severity_up` 會把 direction 從 None 改成 dict**：屬預期（嚴重度更新本來就會換主因與方向）；歷程不另記。

---

## 8. 不做的事

- 不寄信、不建立寄件佇列、不設收件人、不做寄信去重（SMTP 串接仍暫緩；接點寫在 3.2 節末）。
- 不把 `notify.compose_notifications` 接到連續製程（它是批次 G1／G3 的規則；G1 接連續製程是 P2-1 的範圍，接上後再決定 G1 待辦的通知格式）。
- 不刪 `alarms.py` 的 `AlarmSink`／`dispatch`（沒有呼叫端，但刪死碼不在本批範圍；列入程式衛生待辦）。
- 通知內不放網址（P1-5 產線頁網址完成後再加；目前寫「到待辦頁搜尋編號」）。
- 不改 `validation/benchmark.py`、`tests/test_benchmark.py`、任何偵測器（detectors/、health.py）、任何門檻與 `config.py`。
- 不改 G1 演算法（P2-1）、不做批次 AVM 的 IndPenSim 路徑（P2-4）；P2-4 完成後再加「批次 AVM」成績卡。
- 不做 EWMA、ARL 比較（crossref 沒有出處，Rule 2）。
- 不做處理中時間（MTTA）、個人績效、逾期統計；不把績效存檔（每次即時算）。
- 不做成績單的畫面按鈕（先命令列，Q-C9）。

---

## 9. 建議實作批次（每批可獨立綠燈 commit）

每批流程：先寫測試（紅）→ 實作（綠）→ `pytest tests/` 全綠（基線以當時 HEAD 為準）→ mypy 不新增錯誤（指令與比對工具見
`scratchpad\p0\p0_context.md` 第 11–12 行）→ commit 訊息帶 `[verified]`，結尾附 attribution。

| 批次 | 內容 | 檔案 | 測試 | 依賴 |
|---|---|---|---|---|
| **C1** P2-5 後端 | `events.mttr_included`／`mttr_excluded_reason`／`kpi_summary`、`stats()` 修正、`demo.event_overview(now, product)`、`timeline_to_csv` BOM | `deploy/events.py`、`deploy/demo.py` | T5-1～T5-7、T5-10 | 無 |
| **C2** P2-5 畫面 | `workbench.event_kpis`、`demo_app._events_body` 顯示、Details 標題文字 | `frontend/workbench.py`、`frontend/demo_app.py` | T5-8、T5-9 | C1 |
| **C3** P2-6 通知內容與預覽 | `deploy/notices.py`、`workbench.event_list` 加預覽 | 新檔＋`frontend/workbench.py` | T6-1、T6-2、T6-4～T6-8 | 無（可與 C1 並行） |
| **C4** P2-6 品質偏高偏低 | `demo.quality_direction`、`incident_plans` 品質分支 | `deploy/demo.py` | T6-3（＋重跑 `test_incident_episodes.py`、`test_quality_incident.py`、`test_monitor_*.py`） | C3 |
| **C5** P2-7 沒用過的正常資料 | `synthetic.generate`／`tep.generate` 的 `n_holdout`、`TEPGroundTruth.holdout_pool_rows` | `adapters/synthetic.py`、`adapters/tep.py` | T7-1、T7-2（＋重跑 `test_benchmark.py`、`test_tep.py`、`test_synthetic.py` 確認不變） | 無 |
| **C6** P2-7 連續製程成績卡＋輸出 | `validation/scorecard.py`（`fpr_status`、`matched_spc`、`point_spc`、`continuous_card`、`render_markdown`、`run_scorecard`、`main`）、`.gitignore` | 新檔 | T7-3～T7-10、T7-13（只 synthetic） | C5；DoD3 需 P1-6 A1 已提交 |
| **C7** P2-7 G1 與 IndPenSim 卡 | `g1_card`、`indpensim_card`，併入 `DEFAULT_CARDS` | `validation/scorecard.py` | T7-11、T7-12 | C6 |
| **C8** 文件與第一次成績 | 跑一次完整成績單；devlog 記數字；`docs/design/README.md` 與 README 加「成績單怎麼產出」；`docs/design/functional_design.md` 模組清單加 `notices.py`、`scorecard.py` | docs | 無新測試 | C1～C7 |

---

## 10. 需要使用者決定的事（白話，附選項與建議）

**Q-C1 平均處理時間要算哪些待辦？**
- (a) 只算「完成處置」（建議）：誤報、已知情境忽略、刪產線時系統自動關掉的、缺開案時間的舊紀錄都不算。
- (b) 「已知情境忽略」也算進去。
- 理由：忽略的案常常放很久才關（實測一件 15 天），會把平均拉高到看不出真實處理速度。另外，**重開過的案**建議沿用現狀：從第一次開案算到最後一次關案（不扣掉中間關著的時間），要扣的話需另做。

**Q-C2 從某條產線進待辦頁時，上方數字顯示誰的？**
- (a) 顯示這條線的，並標「產線 某某」（建議）；回到全部時顯示全廠。
- (b) 永遠顯示全廠。

**Q-C3 「本月件數」怎麼算？**
- (a) 按系統開案時間、台灣時間的月份，補評歷史資料另外寫幾件（建議）。
- (b) 按資料時間（異常實際發生的時間）。補評歷史資料會被算到很久以前的月份，本月看起來較少。

**Q-C4 通知要不要先存成「待寄清單」？**
- (a) 不要，只在卡片上預覽（建議；SMTP 接上時再一起設計寄送與去重）。
- (b) 現在就把每次「開案／升級／關案後又異常」存成待寄清單檔（多一個檔案要維護與相容）。

**Q-C5 「比管制圖早」跟哪一種管制圖比？**
- (a) 同等誤報的管制圖：先把管制線調到正常時每 60 筆約 5% 會叫，再比誰先確認（建議用這個判通過）。
- (b) 現場常見畫法：任何一支儀表任何一點超過 ±3σ。實測它在偏移開始後第 2–21 筆就叫，但正常時每 60 筆有 60–100% 會叫，等於一直在叫。
- (c) 兩種都列，以 (a) 判通過（建議）。

**Q-C6 誤報這一格的「通過」標準？**
- (a) 三種結果：95% 上限 ≤ 5% 才通過、下限 > 5% 才未通過、其餘「證據不足」（建議；與啟用關卡同一套說法）。
- (b) 只要量到的誤報率 ≤ 5% 就通過（現有資料每組只考 4 段也會「通過」，報告批評的就是這個）。

**Q-C7 G1 沒漂移時的誤報標準（先前「每目標驗收指標」您定調暫緩）**
- (a) 暫定：每 200 筆化驗值為一期，至少誤報一次的機率 ≤ 5%（建議；成績單標「暫定」）。目前 G1 是 41%，會顯示未通過。
- (b) 每筆化驗值誤報 ≤ 0.27%（等同 3σ 管制圖的每點誤報率）。
- (c) 暫不評 G1 誤報，只列數字、標「標準未定」。

**Q-C8 TEP 保時序的「正常不亂報」永遠只能「證據不足」，要不要補資料？**
- (a) 接受，成績單寫明原因（建議）。
- (b) 另外下載 Rieth et al. 2017 的 TEP 無故障補充資料（crossref 有登錄來源；檔案大小與格式**未查證**，需要寫新的轉檔），讓 TEP 正常資料夠 59 段以上。

**Q-C9 成績單從哪裡一鍵產出？**
- (a) 先用命令列一行指令（建議）。
- (b) 也在畫面加按鈕（約 1–2 分鐘，要做「計算中」鎖定與下載）。

**Q-C10 IndPenSim 故障批「抓得到」的門檻**
- 暫定沿用驗收的「超過一半」（目前 7／10，通過）。若要更嚴（例如 ≥ 80%），目前會是未通過。建議先用暫定值，P2-4 完成後再一起訂。

---

## 附錄 A：實驗檔案

| 檔案 | 內容 |
|---|---|
| `C\exp1_benchmark.py` → `C\exp1_result.json` | v1 benchmark 四組；產品驗收路徑同四組；兩種管制圖比較 |
| `C\exp2_g1_indpensim.py` → `C\exp2_result.json` | G1 100 個種子（無漂移、緩漂 1.5σ／1.0σ、階躍 1σ）；IndPenSim DTW 與逐點包絡 |
| `C\exp2b_indpensim_envelope.py`（輸出抄在檔頭與 2.3(e)） | IndPenSim 同等誤報包絡（標準差下限 0.05／0.1／0.25） |
| `C\exp3_kpi.py` → `C\exp3_result.json` | P2-5 重現（平均處理時間 307.5 vs 15.0、畫面無數字、CSV BOM） |
| `C\exp4_holdout.py` → `C\exp4_result.json` | 沒用過的正常資料（tep_tp 1800 列、tep 3600、synthetic 3600）上的誤報與上限 |
| `C\exp5_seeds.py` → `C\exp5_result.json` | synthetic 10 個種子、tep_tp 5 個種子；v1 與產品路徑差異；管制圖打平案例 |

## 附錄 B：與其他設計者的交界

- P2-1（G1 接連續製程、降誤報）：成績單 G1 卡只量 `YHistoryMonitor`；P2-1 改了演算法後重跑成績單即可，不用改成績單（判準常數除外）。
  若 P2-1 產生 G1 種類的待辦，`notices.incident_notice` 需加一種 `kind`（屆時補句型與測試）。
- P2-4（批次 AVM 用 IndPenSim）：完成後在 `scorecard.DEFAULT_CARDS` 加一張「批次 AVM」卡（正常批被標「預測不可信」的比例當 DoD1）。
- P1-5（產線頁網址）：完成後 `notices` 的「請到待辦頁搜尋編號」改成連結。
- P1-6（換線回來）：成績單 DoD3 直接用 `reentry.judge`；若 P1-6 之後把回歸判定寫進待辦，通知可加一行「這是換線回來的第一段」。
