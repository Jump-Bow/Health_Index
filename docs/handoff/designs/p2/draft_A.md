# P2 品質路徑設計（設計者 A）：P2-1 G1 接到連續製程、P2-2 品質預測設定、P2-3 預測越域時收起數字

- 狀態：**設計稿，尚未經獨立紅隊**（依 CLAUDE.md「審核獨立性」，回填 repo 前須 ≥2 視角紅隊）。
- 基準程式：分支 `fix/p0-2026-10` @ `92a666c`（含 `3ea970c` P1-6 A1）。本設計者唯讀，未改 repo。
- 實驗腳本與輸出：`scratchpad\p2design\A\`（附錄 A 列出每支腳本、輸出檔、重跑指令）。主代理把本設計放進
  `docs/handoff/designs/p2/` 時，請一併把 `A\*.py`、`A\*.json` 複製到 `docs/handoff/designs/p2/experiments_A/`，
  否則接手者（Codex）找不到數字出處。
- 文獻：本設計不引用任何文獻作為依據；所有門檻與結論都來自本設計的模擬／實測（附腳本）。CUSUM、常態分數轉換、
  AR 模型等方法名稱在 `docs/literature_crossref.md` **查無條目（NOT FOUND）**，不宣稱任何文獻背書。

---

## 0. 給實作者（Codex 或人）的閱讀順序與前提

1. 先讀 `docs/handoff/README.md`、`batch_protocol.md`、`decisions_log.md`（使用者裁決優先於本設計）。
2. 本設計 §11「需要使用者決定的事」**未裁決前**，§10 標「等裁決」的批次不能動工。
3. 本設計假設 P1 剩餘批次（`docs/handoff/README.md` §2.1，特別是 UI-L1 產線頁合併、UI-G5 用語）先完成。
   **畫面落點以「後端欄位契約」為準**（§6 列出每個新欄位與消費者）；文中 UI 函式名以 `92a666c` 為準，若已被 P1 UI 批次
   改名或搬家，依欄位名找新位置，不要為了對上舊函式名而回退 P1 的改動。
4. 偵測器數學：`detectors/`、`health.py`、`y_health.py` 的公式**一律不改**。本設計唯一動到的偵測數學是
   `src/health_index/y_history.py`（G1）的「門檻怎麼決定」（§4.1）；它不在 `detectors/` 內，但屬判斷鏈的偵測數學，
   依專案規則列為使用者裁決 **Q-A1**，未裁決前不得實作 §4.1。
5. 跑任何會 import `frontend.demo_app` 或建立工作區的腳本前，先設 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR`
   到暫存目錄並 assert（`tests/conftest.py` 只保護 `tests/`）。

---

## 1. 一頁摘要（白話）

| 項目 | 現在的問題（實測） | 這次怎麼改 | 做完怎麼驗收 |
|---|---|---|---|
| P2-1 G1「只看化驗值自己有沒有慢慢偏」 | 只有批次精靈用到；連續製程的首頁、產線頁、自動監控完全沒有。沒有偏移時，每 200 筆化驗值有 37% 機會誤報；化驗值前後相關時（工廠常態）誤報 87%～100%。測試只用一組剛好會過的模擬資料。 | 把 G1 的門檻改成「建模時用模擬實際算出來」，讓誤報接近使用者設定的值（建議：平均每 2000 筆化驗值誤報一次）；建模時把 G1 一起存進模型；產線頁顯示 G1；（裁決後）G1 偏移開成待辦。 | 沒有偏移時，在 5 種前後相關強度 × 2 種歷史長度 × 2 種分布形狀、每種數百個種子的模擬資料上，誤報都在設定值附近或以下；漂移與階躍仍抓得到（§7 測試 T1-x）。 |
| P2-2 品質預測（Ŷ） | 在可預測的資料（發電廠 ccpp）上預測其實正常（R² 0.93）；平線出現在**化驗值本來就預測不了**的 TEP（R² ≈ 0），但畫面照樣畫一條「預測線」、不講。化驗值每 20 筆一筆時，「實際值和預測值比對」從來沒跑過（每段只有 3 筆，門檻 5 筆）。圖例寫「conformal 帶」，實際是模型標準差。 | 建模時用「依時間切 5 塊的交叉驗證」量預測力；預測力不足就不畫預測線、明講原因（化驗值仍由 G1 看）。化驗值稀疏時累積到 5 筆才比對一次（較長的比對時段）。圖例照實寫帶寬來源。建模結果說明「為什麼沒有品質預測」。 | 可預測的資料上預測線跟著實際值走（不是平線）；預測不了的資料上不畫平線並寫原因；稀疏化驗值的資料上比對真的有跑。 |
| P2-3 預測超出經驗範圍 | 換到產品 B（或操作點跑出建模範圍）時，下鑽畫面仍顯示「預測 Ŷ 48.8464」，可信度 0.0，沒有「不可信」字樣，也沒說哪個參數超出。 | 預設收起預測數字、標「預測不可信」、列出超出範圍的參數（偏高／偏低、超出正常範圍多少）；其他產品的時段一律不給預測數字。 | 產品 B 的時段在所有畫面與後端回傳都沒有預測數字；越域窗列出超出的參數。 |

---

## 2. 現況盤點（`92a666c`，行號會隨後續修改變動）

### 2.1 G1（`src/health_index/y_history.py::YHistoryMonitor`）

- 門檻決定方式：
  - CUSUM 層：`h = max(config.g1_cusum_h=5.0, config.g1_h_margin=1.5 × 歷史 Y 自跑 CUSUM 的最大值)`（`fit`，L42-55）。
  - KS 層：最近 `g1_ks_window=5` 筆對歷史 Y 做 `scipy.stats.ks_2samp`，p < `g1_ks_alpha=0.01` 且連續
    `g1_ks_persistence=2` 窗才算（`score`，L91-98）。
  - 都沒有考慮化驗值前後相關，也沒有「誤報設定值」。
- 誰在用：`frontend/batch_wizard.py` L283-286（批次精靈第 9 關摘要）、`batch_avm/residual.py`（G2 殘差監控重用 G1，
  殘差先 AR 白化）、`batch_avm/lifecycle.py::run_phase`（產品程式沒有呼叫端，只有測試）。
- 連續路徑：`deploy/demo.py`（`score_timeline`、`window_detail`）、`deploy/runner.py`、`deploy/monitor.py`、
  `frontend/demo_app.py`、`frontend/fleet.py`、`frontend/workbench.py` **出現 0 次**。首頁、產線頁、自動監控都沒有 G1。
  資料管理（`deploy/data_workspace.py` L824）寫死 `g1='not_evaluated'`。
- `ModelBundle`（`deploy/bundle.py`）沒有存歷史 Y，也沒有 G1 欄位。
- 測試 `tests/test_y_history.py` 6 條，每條只用 1 個種子（7／11／13／17／19）。審查時換種子：「平穩不誤報」只有
  60.5% 種子通過（`scratchpad\p3\G2-g1-drift\test_seed_robustness.txt`）。
- 測試鎖：`test_pure_y_by_construction_no_detector_imports` 要求 `y_history.py` 只 import numpy／scipy／`.config`，
  且 import 的模組名不得含 `health`、`detectors`、`deploy`、`preprocess`、`batch_avm`、`interface`。
  → 新程式**不能** import `batch_avm/whiten.py`，AR 配適要在 `y_history.py` 內自帶（約 30 行）。

### 2.2 L3 品質預測（Ŷ）

- 建模（兩條路徑都要改）：
  - `deploy/demo.py::build_and_save_model` L397-407（舊精靈與多數測試走這條）。
  - `deploy/acceptance.py::acceptance_from_dataset` L627-645（`demo.build_model_for_process` → 建模精靈、自家資料建模）。
  - 條件：基準段內有效 Y ≥ p+1（參數數＋1）才 `YHealthIndex().fit`；否則 `y_health=None`，畫面只寫「此模型無 Y 軟量測標的」，
    不講原因（審查 FX6：預設 22 個參數的 TEP 永遠建不出來）。
  - `YHealthIndex.fit`（`y_health.py` L44-50）：`make_soft_sensor`（Y 筆數 > 1000 或 p > 30 → PLS，否則 GPR）→
    `calibrate_cp(X, y)` 用**同一批**資料校準；Y < `cp_min_calibration=200` → `cp_available=False`，帶寬＝2×GPR 標準差。
  - **沒有任何「預測準不準」的檢查。**
- 評分：`demo.score_timeline` L627-718。每窗：`yhat_mean`、`yhat_band`、`yhat_drift_z`、`yhat_drift_reliable`、
  `prediction_status`、`y_actual_mean`、`y_map_health`（**窗內**有效 Y ≥ `y_map_min_obs=5` 才算）、`y_flagged`、
  `y_quality_raw=(|z|≥3) or y_flagged`、`y_quality_persisted`（連續 2 窗；換段歸零）。
- 下鑽：`demo.window_detail` L901-933 的 `soft_sensor` 區塊（只用該窗的 Y）。
- 畫面：`frontend/demo_app.py::_run` L2328-2352（Ŷ 圖，**圖例寫死「conformal 帶（近似覆蓋）」**）；
  `demo_app.py::_detail` L2490-2502（工程師視圖，依 `cp_available` 寫 conformal／std 近似）；
  `frontend/workbench.py::quality_evidence` L130-146（操作員視圖、待辦證據頁 `demo_app.py` L2951）。
- 待辦：`demo.incident_plans` → `episodes.incident_episodes(kind="quality")` → `demo.quality_incident_decision`。
- 自動監控只有 static 模式（`monitor._static_line` 呼叫 `score_timeline`）會有品質欄位；stream／workspace 模式不評 Y。

### 2.3 G3 越域

- 判定：`score_timeline` 的 `yhat_drift_reliable = confidence ≥ config.y_extrap_confidence_min(0.6)`；
  `prediction_status ∈ {in_domain, out_of_domain}`。confidence＝`HealthIndex.confidence`（T² 操作域相似度）。
- 越域時：Ŷ 數字、帶寬照給；Ŷ 水準漂移照樣能觸發品質告警；只有 `n_quality_unreliable` 一行字（含內部代號「A13」）。
- 其他產品：P0-8 後時間線不評其他產品的窗（`excluded_windows`），但 **`window_detail` 不檢查產品**：對產品 B 的列區間
  下鑽仍回 Ŷ（§3.8 實測）。
- 「哪個參數超出」：沒有。下鑽只有 X 告警的 RBC 排名。批次路徑的 `batch_avm/applicability.py`、
  `attribution.domain_exit_attribution` 主路徑不能用（`tests/test_batch_avm_isolation.py` 禁止主路徑 import batch_avm）。
- 可用的現成零件：`bundle.health._golden_`（凍結的正常基準 X，所有 bundle 都有）、`bundle.health.mspc_.mean_/std_`、
  `episodes.direction_of`／`direction_text`（P1-2 已用的「約高於正常 3.2 個波動」白話）。

---

## 3. 問題重現與量測（全部附腳本；環境：`scratchpad\p2design\A\_env.py` 隔離 HEALTH_INDEX_*）

重跑方式見附錄 A。直譯器 `D:\奇美\PIMS資料分析\.venv\Scripts\python.exe`，`PYTHONDONTWRITEBYTECODE=1`。

### 3.1 E1：G1 沒有偏移時的誤報（`exp_p21_g1.py 300 C0,C5` → `exp_p21_g1_300_C0-C5.json`）

模擬：Y＝10＋AR 雜訊（邊際變異 1）；φ＝前後相關強度；歷史 m 筆；線上 200 筆、沒有偏移；每格 300 個種子（50000+s，與校準種子無關）。
數字＝「200 筆化驗值內至少誤報一次」的比例。C0＝現行；C5＝校準版的早期版本（只配 AR(1)；目標約 0.095）。**本設計最後採用 C8（§3.1b）**，C8 與 C5 只差在 AR 階數選法與安全量，獨立與 AR(1) 情境數字相近。

| 情境 | m | C0 現行 | C5 校準版 |
|---|---|---|---|
| 獨立（φ=0） | 200 | 0.367 | 0.043 |
| φ=0.3 | 200 | 0.870 | 0.063 |
| φ=0.6 | 200 | 0.993 | 0.090 |
| φ=0.8 | 200 | 1.000 | 0.080 |
| φ=0.9 | 200 | 1.000 | 0.093 |
| 獨立 | 60 | 0.453 | 0.027 |
| φ=0.3 | 60 | 0.853 | 0.037 |
| φ=0.6 | 60 | 0.993 | 0.080 |
| φ=0.8 | 60 | 1.000 | 0.067 |
| φ=0.9 | 60 | 1.000 | 0.093 |
| 右偏分布 Gamma(2)，φ=0 | 200 | 0.410 | 0.043 |
| 右偏分布，φ=0.6 | 200 | 0.993 | 0.090 |
| 右偏分布，φ=0.6 | 60 | 0.997 | 0.080 |
| AR(2) φ=(0.5,0.3) | 200 | 1.000 | **0.307** |
| AR(2) φ=(0.5,0.3) | 60 | 1.000 | **0.243** |

- C0 的數字與審查報告一致（獨立 0.43、中度相關 0.87、高度相關 ≈1；`scratchpad\p3\G2-g1-drift\ar1_null.txt`）。
- **AR(2) 時 C5 失效**（只配 AR(1) 低估了長期持續性）→ 見 §3.1b 的修正版 C8。

#### 3.1b E1b：AR 階數改用 AIC 選 1–3 階（`exp_p21_quick.py 200 C7,C8,C9` → `exp_p21_quick_C7C8C9_200.log`）

200 種子／格，只看「沒有偏移」的誤報（目標約 0.095）。C7＝AIC 選 1–3 階、不加安全量；**C8＝C7＋沿「係數和增加」方向推 1 個標準誤（本設計採用）**；C9＝推 1.5 個標準誤。

| 情境 | m | C7 | **C8（採用）** | C9 |
|---|---|---|---|---|
| 獨立 | 200 | 0.100 | 0.060 | 0.030 |
| φ=0.3 | 200 | 0.155 | 0.090 | 0.050 |
| φ=0.6 | 200 | 0.160 | 0.110 | 0.080 |
| φ=0.9 | 200 | 0.175 | 0.080 | 0.055 |
| AR(2) (0.5,0.3) | 200 | 0.195 | 0.090 | 0.035 |
| AR(3) (0.3,0.3,0.2) | 200 | 0.220 | 0.110 | 0.050 |
| 獨立 | 60 | 0.095 | 0.065 | 0.025 |
| φ=0.3 | 60 | 0.140 | 0.085 | 0.060 |
| φ=0.6 | 60 | 0.205 | 0.105 | 0.065 |
| φ=0.9 | 60 | 0.300 | **0.165** | 0.105 |
| AR(2) | 60 | 0.340 | **0.180** | 0.130 |
| AR(3) | 60 | 0.435 | **0.235** | 0.170 |

- 歷史化驗值 200 筆時，C8 在 1–3 階相依下誤報都在 0.06–0.11（設定值附近）。
- **歷史只有 60 筆且相依強時，C8 仍會到設定值的約 1.7–2.5 倍**（係數估不準）。處理：畫面在歷史化驗值 < 100 筆時揭露
  「歷史化驗值少，誤報可能高於設定值」；不改用 C9（C9 在 200 筆時過度保守、小偏移更慢）。這是暫定取捨，列入紅隊重推項目（附錄 B）。
- 被放棄的版本與原因：C3（Ljung-Box 閘＋AIC）φ=0.3 時 14.5% 的歷史被判成「獨立」→ 門檻太低，誤報 0.17–0.21
  （`dbg_g1_phi03.py`、`exp_p21_g1_300_partial_C0C3C3b.log`）；C5（只配 AR(1)）AR(2) 時 0.31；C1（未轉常態分數）右偏資料 0.77。

### 3.2 E2：偵測延遲（同 E1 腳本，m=200，300 種子；延遲＝第一次告警在偏移開始後第幾筆）

| 偏移 | φ | C0：偏移前就誤報／漏抓／延遲中位數 | C5：偏移前就誤報／漏抓／延遲中位數 |
|---|---|---|---|
| 緩漂 150 筆內到 1.5σ | 0 | 30／0／63.5 | 3／0／81 |
| 緩漂 1.5σ | 0.6 | **238**／0／21 | 6／34／112 |
| 階躍 1σ | 0 | 30／0／9 | 3／0／14 |
| 階躍 1σ | 0.6 | **238**／0／5.5 | 6／25／52 |
| 階躍 2σ | 0 | 30／0／4 | 3／0／5 |
| 階躍 2σ | 0.6 | **238**／0／4 | 6／0／17 |

**採用版 C8**（`exp_p21_c8_detect.py` → `exp_p21_c8_detect.json`；200 種子，m=200，設定 2000 筆→α=0.095）：

| φ | 實測誤報（200 筆） | 緩漂 1.5σ 偏移前誤報／漏抓／延遲 | 階躍 1σ | 階躍 2σ |
|---|---|---|---|---|
| 0 | 0.05 | 1／0／80 | 1／0／14 | 1／0／5 |
| 0.6 | 0.11 | 3／24／109 | 3／15／50.5 | 3／0／17 |
| AR(2) (0.5,0.3) | 0.09 | 1／**108**／119 | 1／**91**／81 | 1／5／46.5 |

AR(2) 這種「記憶很長」的化驗值，小偏移在 200 筆內約一半抓不到——相鄰化驗值本來就會一起飄一大段，統計上分不出來；
要抓得到只能接受更多誤報（Q-A2 調小 N）。畫面依 §5.1 揭露。

白話：現行版在前後相關的資料上，**300 次裡有 238 次在偏移發生前就已經響了**，「抓得快」是假象。校準版把偏移前的誤報
壓到 2%，代價是前後相關強時，小偏移要多等幾十筆、1σ 以下的偏移有一成左右在 200 筆內抓不到。這是前後相關資料的
本質限制（相鄰化驗值本來就會一起偏一段時間，要更多筆才分得出真偏移），不是校準做壞。

### 3.3 E3：誤報設定值 vs 偵測延遲（`exp_p21_target.py` → `exp_p21_target.json`；C5，200 種子，m=200。C8 在 N=2000 的數字與 C5 相近，見上表）

設定值以「平均每 N 筆化驗值誤報一次」表示；換算 200 筆內誤報機率 α＝1−exp(−200/N)。

| N（α） | φ | 實測 200 筆誤報 | 緩漂 1.5σ 漏抓／延遲 | 階躍 1σ 漏抓／延遲 | 階躍 2σ 延遲 |
|---|---|---|---|---|---|
| 1000（0.181） | 0 | 0.08 | 0／77 | 0／13 | 5 |
| 1000 | 0.6 | 0.14 | 18／102 | 8／45.5 | 15 |
| 2000（0.095） | 0 | 0.04 | 0／80.5 | 0／14 | 5 |
| 2000 | 0.6 | 0.07 | 25／111.5 | 17／53 | 18 |
| 5000（0.039） | 0 | 0.02 | 0／83 | 0／17.5 | 5 |
| 5000 | 0.6 | 0.04 | 47／117 | 31／60 | 23 |

（漏抓＝200 種子中 200 筆內沒抓到的次數。）實測誤報一律在設定值以下（偏保守，原因：AR 係數加了 1 個標準誤的安全量，見 §4.1）。

### 3.4 E4：專案示範資料 tep_tp（`exp_p21_tep.py` → `exp_p21_tep.json`）

- 正常基準段（0–3000 列）有 150 筆 Y；Y 的前後相關（常態分數 lag-1）＝0.236；C8 由 AIC 選 AR(1)，φ_used＝0.326、h＝13.18、d＝0.887（腳本已改用 C8 重跑）。各段分開從頭累計。
- 乾淨回來段（3300–3600，15 筆 Y）與殘留偏移段（3900–4200，15 筆 Y；偏移在 X 側）：現行與校準版都不響。
- 人工把乾淨回來段的 Y 往上平移、X 不動（同審查 FX6 s3）：平移 1σ：現行第 5 筆響、校準版 15 筆內不響；
  平移 2σ：現行第 3 筆、校準版第 5 筆響。
- 注意（CLAUDE.md）：TEP 的 Y=f(X)，結構上不能證明 G1；G1 的 ground truth 用合成儀器漂移（E1–E3）。

### 3.5 E5：品質預測現況（`exp_p22_softsensor.py` → `exp_p22_softsensor.json`；走 `build_and_save_model`＋`score_timeline`）

| 資料 | 模型 | 訓練 Y 筆數 | 帶寬來源 | 訓練列 R² | **基準段外 R²** | 段外 Ŷ 標準差／實際 Y 標準差 | 每窗 Y 筆數 | 有做比對的窗 | 段外帶覆蓋率（名目 0.90） |
|---|---|---|---|---|---|---|---|---|---|
| ccpp（逐時，Y 每列都有） | PLS | 3827 | conformal | 0.929 | **0.928** | 16.53／17.10 | 60 | 159/159 | 0.904 |
| ccpp 每 20 列留 1 筆 Y | GPR | 192 | 2×模型標準差 | 0.947 | **0.932** | 16.75／16.75 | 3 | **0/159** | 0.930 |
| tep_tp（基準 0–3000） | GPR | 150 | 2×模型標準差 | 1.000 | **−0.041** | 0.029／0.406（平線） | 3 | 0/60 | 0.983 |
| tep（預設基準） | GPR | 30 | 2×模型標準差 | 0.990 | **−0.130** | 0.000／0.376（平線） | 3 | 0/20 | 0.850 |

白話：可預測的資料上預測正常、不是平線；「平線」是因為 TEP 的化驗值本來就無法用同一時刻的製程參數預測（審查 s4b：
Ridge、PLS 也一樣），模型背下訓練點（訓練 R²≈1）、遇到新資料就猜平均。真正的缺口是：**沒有檢查預測力、照樣畫線**；
以及**稀疏化驗值時比對永遠不跑**。

### 3.6 E6：建模時量預測力（`exp_p22c_skill.py`、`exp_p22d_skill_more.py`）

依時間順序把正常基準段的化驗值切成連續 5 塊，輪流拿 1 塊驗證、其他 4 塊建模（同一套 `make_soft_sensor`），
算交叉驗證 R²（下稱「預測力」）：

| 資料 | Y 筆數 | p | 預測力 | 對照：§3.5 段外 R² |
|---|---|---|---|---|
| ccpp | 3827 | 4 | 0.929 | 0.928 |
| ccpp 每 20 列 1 筆 | 192 | 4 | 0.939 | 0.932 |
| tep_tp | 150 | 22 | −0.001 | −0.041 |
| tep | 30 | 22 | −0.038 | −0.130 |
| ccpp 稀疏、Y 打亂（負對照） | 192 | 4 | −0.029 | — |
| steel | 14016 | 4 | 0.910 | — |
| synthetic（seed=5, drift 1.2） | **15** | 10 | 0.224 | — |
| synthetic（seed=0） | **15** | 10 | 0.867 | — |

- 預測力與實際段外 R² 吻合；可預測／不可預測分得很開（0.9 vs ≈0）。計算時間 0.02–0.45 秒。
- **只有 15 筆時很不穩**（同一產生器換種子 0.22 ↔ 0.87）→ 少於 20 筆不下結論（§4.4、Q-A5）。

### 3.7 E7：稀疏化驗值「累積到 5 筆才比對一次」（`exp_p22b_pool.py` → `exp_p22b_pool.json`）

ccpp 每 20 列 1 筆 Y 的模型，基準段外 95 窗（每窗 60 列、3 筆 Y）：

- 現行規則（窗內 ≥5 筆才比對）：比對 **0 次**。
- 累積規則：比對 47 次，每次約涵蓋 101 列（約 1.7 窗）；**正常資料 0 次旗標、0 次持續告警**。
- 最後 30% 列只把 Y 平移（X 不動）：平移 1σ_Y、2σ_Y（約 3.9、7.7 倍殘差標準差）→ 第 1 次比對就旗標、第 2 次持續；
  平移 1／2／3／4 倍殘差標準差（4.3）→ 旗標比例 0／0.04／0.35／1.0，3 倍起第 2 次比對就持續告警。
- 白話：比對真的會跑、正常不亂報；靈敏度受既有「殘差超過可信帶」規則限制（約 3 倍殘差標準差才穩定告警），這部分屬
  `y_health.py` 偵測數學，本設計不改（§9）。小於 3 倍的純 Y 偏移由 G1 負責。

### 3.8 E8：越域與其他產品（`exp_p23_domain.py` → `exp_p23_domain.json`）

tep_tp 模型（基準 0–3000、產品 A），產品順序 A(0–3000) B(3000–3300) A(3300–3600) C(3600–3900) A(3900–4200)：

- 時間線：其他產品 10 窗都被排除（不評分、沒有 Ŷ）；模型產品 A 的窗沒有越域窗（covert 偏移在操作範圍內）。
- **下鑽 `window_detail(3000, 3060)`（產品 B）：confidence 0.0，仍回 `soft_sensor.yhat_mean=48.8464`、帶寬 0.8403**。
- 同一窗各參數相對正常基準：xmeas22 z=−287（整窗 100% 低於基準最小值）、xmeas16 −269、xmeas03 −155、xmeas11 −112。

---

## 4. 改法

### 4.1 P2-1a：G1 門檻改由模擬校準（`src/health_index/y_history.py`）【等裁決 Q-A1、Q-A2】

**為什麼**：現行 CUSUM 門檻用「歷史 Y 自跑最大值 ×1.5」、KS 用固定 p<0.01，都假設化驗值前後獨立；工廠化驗值通常前後相關，
誤報因此衝到 87%～100%（§3.1）。改成：建模時依「這份歷史 Y 的前後相關程度」模擬沒有偏移的情況，直接找出讓誤報等於
設定值的門檻。

**演算法（實作規格；原型在 `scratchpad\p2design\A\g1_proto.py::G1Calibrated`，`ns=True` 版）**

`fit(y_golden)`（新增的部分；中位數／MADσ、`golden_` 保留）：

1. `y = 有限值`，`m = len(y)`；`m < g1_min_golden(20)` → 照舊 `ValueError`。
2. **常態分數轉換**（取代 (y−median)/MADσ 作為 CUSUM 輸入）：`z(v) = Φ⁻¹((#{歷史 < v} + 0.5) / (m + 1))`
   （`np.searchsorted(sorted_golden, v, "left")`；`scipy.stats.norm.ppf`）。為什麼：只看名次，化驗值分布偏斜時
   （Gamma 實驗）不會因「平均≠中位數」讓 CUSUM 一直往一邊累積（未轉換的版本在右偏資料誤報 0.77，`exp_p21_g1_30.json` C1）。
   超出歷史範圍時飽和在 ±Φ⁻¹((m+0.5)/(m+1))（m=200 約 ±2.65）——極端跳動要約 4 筆才累積過門檻，比現行慢 1–2 筆（§3.2 階躍 2σ：4→5）。
3. **AR 配適**（在常態分數 `u = z(golden)` 上，**不經 Ljung-Box 閘**——閘會把弱相依判成獨立，§3.1b）：
   - `u` 減平均；p ∈ {1, …, `g1_ar_max_order`=3}，各階都用共同樣本（從第 3 筆起）做最小平方 `u_t = Σφ_i u_{t−i}`，
     AIC＝`n·log(σ̂²) + 2p` 選最小者（至少 1 階：真的獨立時 φ̂≈0，無害）；記 `phi_fit`、係數共變異 `cov = σ̂²·(XᵀX)⁻¹`。
   - **安全量**（`g1_ar_se_margin`=1.0）：沿「讓係數和增加最多」的方向推 1 個標準誤：`v = cov·1`、`se = sqrt(1ᵀ·cov·1)`、
     `phi_used = phi_fit + margin·v/se`；若 `phi_used` 不平穩（伴隨矩陣最大特徵值 ≥ 0.98），依序改推 0.75、0.5、0.25、0 倍。
     為什麼：誤報對相依程度很敏感、而且低估比高估傷得多，只用點估計時誤報 0.10–0.30（§3.1b C7）。
   - 參考實作：`g1_proto.py::fit_ar_aic`、`stationary`、`inflate`（`G1Calibrated(ns=True, aic=True, conservative=True, z_se=1.0)`＝C8）。
4. **模擬校準**（`R = config.g1_calib_reps`，預設 1000；種子 `config.random_state` 派生的固定值 → 確定性）：
   - 依 `phi_used` 模擬 R 組「歷史段 m_sim＝min(m, 2000) 筆」與「線上段 H＝`g1_fa_horizon`(200) 筆」的 AR 序列（兩段各自從平穩狀態開始；
     邊際變異以長模擬估計後標準化）。
   - 每組：以模擬歷史段的名次做常態分數 → 跑與 `score` 相同的雙邊 CUSUM（k＝`g1_cusum_k`=0.5）→ 取 `S_r = max_t max(C+, C−)`；
     KS 層取 `M_r = max_t min(D_t, D_{t−1})`（D＝最近 w=5 筆對模擬歷史段的兩樣本 KS 統計量；可由名次直接算，見原型 `ks_D_series`，
     不需呼叫 scipy）。
   - `h_cal_ = quantile(S, 1 − α/2)`、`d_cal_ = quantile(M, 1 − α/2)`，α＝200 筆內誤報機率（由設定值換算，§4.2/Q-A2）。
     兩層各分 α/2，聯集 ≤ α。
   - 效能：名次用 `searchsorted` 一次算整列（勿用 (R,H,m) 廣播，m 大時會爆）；原型 R=1000、m=200 約 0.2 秒。
   - 存：`self.calibration_ = {"method": "simulated_v1", "alpha": α, "horizon": H, "phi_fit": [...], "phi_used": [...],
     "h": h_cal_, "d": d_cal_, "reps": R, "seed": ..., "m": m}`。
5. 舊屬性 `h_eff_` 保留並設為 `h_cal_`（相容讀取 `h_eff_` 的程式）。

`score(y_online)`（流程不變，只換輸入與門檻）：
- CUSUM 輸入改成常態分數 z；`cusum_alarm = C+ > h_cal_ or C− > h_cal_`。
- KS 層改成 `D > d_cal_`（連續 2 窗）；`ks_p` 欄位保留（仍用 `ks_2samp` 算給人看，**不參與判定**；或改回傳 `ks_D`，二擇一，
  建議兩個都給：`ks_p` 照舊、另加 `ks_D`）。
- `onset_idx`、`direction`、`points` 欄位語意不變；`z` 欄位改為常態分數（docstring 註明）。
- `summary` 另加 `calibration`（同上 dict）。

**設定**（`src/health_index/config.py`，frozen dataclass，只增欄位）：
`g1_calibration: str = "simulated"`（`"legacy"` 走舊公式，供重現舊結果與舊測試對照）、`g1_fa_horizon: int = 200`、
`g1_fa_every: int = 2000`（平均每幾筆誤報一次；α＝1−exp(−H/N)）、`g1_calib_reps: int = 1000`、`g1_ar_max_order: int = 3`、
`g1_ar_se_margin: float = 1.0`。`g1_cusum_h`、`g1_h_margin`、`g1_ks_alpha` 只在 legacy 使用（註解寫明）。

**影響範圍（Q-A1 要讓使用者知道的）**：G1 是全系統一個模組 → 批次精靈第 9 關的 G1 摘要、G2 殘差監控（`residual.py`，殘差已白化，
AR 會配到接近 0，效果≈獨立校準）都會一起變得較不亂報、對小偏移稍慢。`docstring` 開頭「確定性：無 RNG」改為「模擬用固定種子，
同輸入同輸出」（NFR-1）。

### 4.2 P2-1b：G1 接到連續製程（建模存入模型、時間線、產線頁）【依賴 4.1；Q-A2、Q-A3】

**新模組** `src/health_index/deploy/quality_model.py`（純函式，兩條建模路徑共用，避免各寫一份）：

```python
def fit_quality_parts(X_fit, y_fit, *, config, g1_fa_every: int | None = None) -> dict:
    """回傳 {"y_health": YHealthIndex|None, "y_history": YHistoryMonitor|None, "status": dict}。
    y_fit 依列順序（生產時間）排列、為 fit 列在 fit 結束時已到的 Y（與 acceptance 現行 yfit 同口徑）。"""
```

- G1：有效 Y ≥ `g1_min_golden`(20) 就 `YHistoryMonitor(config').fit(y_fit)`（`config'`＝以 `g1_fa_every` 覆寫的 config；
  `dataclasses.replace`）。**與品質預測模型無關**：p+1 門檻擋掉預測模型時，G1 仍要建（FX6：預設 22 個參數建不出預測，
  但化驗值自己還是能看）。
- 品質預測：沿用現行 `n ≥ max(2, p+1)` 條件與 `YHealthIndex().fit`，再做 §4.4 的預測力檢查。
- `status`＝§4.4 的 `y_model_status`，另含 `g1`：`{"built": bool, "reason": None|"no_y"|"too_few_y", "n_y": int, "need": 20,
  "calibration": {...}}`。

**呼叫端**：
- `deploy/demo.py::build_and_save_model`：把 L397-406 的 Y 段換成 `fit_quality_parts(Xg, yg, config=DEFAULT)`；
  `build_bundle(..., y_health=parts["y_health"])` 之後設 `bundle.y_history = parts["y_history"]`、
  `bundle.y_model_status = parts["status"]`；回傳 dict 加 `"y_model_status"`。
- `deploy/acceptance.py::acceptance_from_dataset`：同樣替換 L636-645；`g1_fa_every` 取 `policy` 快照（Q-A2 採放進判斷規則設定時）。
- `ModelBundle`（`deploy/bundle.py`）新增 `y_history: object | None = None`、`y_model_status: dict | None = None`
  （與 `fwer_rule` 同慣例：類別屬性預設 None，舊 joblib 讀出來就是 None；**不入指紋**，不影響 `verify`）。

**評分**：`deploy/demo.py::score_timeline`（在建好 `points` 之後、re-entry 之前）新增私有函式
`_g1_annotate(points, bundle, frame, segs, src, n) -> dict`：

1. `g1 = getattr(bundle, "y_history", None)`；None → 時間線 `g1={"available": False, "reason": "old_model" if 舊模型 else
   bundle.y_model_status["g1"]["reason"]}`，每個 point 不加 G1 欄位以外的東西（`g1_state=None`）。
2. 化驗值序列：`y_all = src.y_values_asof(n)`（快照、所有已到的 Y；lifecycle §8「首階段限固定快照離線計算」），
   只取 `segs >= 0`（模型適用產品、穩態）的列，依列號排序。**其他產品的化驗值完全不進 G1**。
3. 跨段規則（Q-A3）：建議 (a) 同產品各段**延續累計**（換產品、停機不歸零，只略過其他產品的化驗值）；若裁決 (b) 歸零，
   則每段各自呼叫 `g1.score(該段化驗值)`。
4. `res = g1.score(序列)`，把每筆結果對回列號；每個 point 加：
   - `g1_state`：`"alarm"`／`"normal"`／`"no_y_yet"`（這一窗以前還沒有任何化驗值）——取「列號 < 該窗 end 的最後一筆化驗值」的判定。
   - `g1_new_y`：這一窗新到的化驗值筆數（0＝沿用前一筆的狀態，畫面標「沿用」）。
   - `g1_alarm`：`g1_state == "alarm"`（bool；`no_y_yet` 時 None）。
   - `g1_cusum_ratio`：該筆的 `max(C+, C−) / h`（待辦嚴重度排序用，§4.3）；`g1_evidence_id`（§4.3）。
   - 序列要用 `src.y_values_asof(n)` 而不是 `ds.frame[Y_VALUE]`：有 `y_timestamp`（化驗延遲）的資料，以「到資料最後一列為止已到」為準。
5. 時間線層級：`g1 = {"available": True, "n_y": ..., "alarm": bool, "first_alarm_row/ts", "onset_row/ts", "direction",
   "n_alarm_windows", "calibration": g1.calibration_, "fa_every": N, "cross_segment": "continue"|"reset"}`。

**不做**：G1 不進首頁燈號（首頁燈號只看製程持續告警，維持 P0/P1 裁決）、不進 `health_index` 融合（CLAUDE.md：G1 為獨立通道）。
stream／workspace 模式本來就不評 Y，不在本批（§9）。

**畫面**（產線頁的品質區；`92a666c` 位置：`frontend/demo_app.py::_run` L2328-2382 的 Ŷ 圖與 `q_line`）：
- 品質圖加一條「化驗值偏移（G1）」標記：`g1_state=="alarm"` 的窗在實際 Y 點上加橘色框；估計開始點畫一條直虛線。
- `q_line` 下方加一行 G1 文字（§5.1）。
- 建模結果卡（`frontend/workbench.py::acceptance_card`，定義在 L633，品質行在 L740-750 附近）加一行 G1 是否建立與原因（§5.1）。

### 4.3 P2-1c：G1 偏移開成待辦（kind `g1`）【等裁決 Q-A4】

- `deploy/episodes.py`：`_FIELDS["g1"] = ("g1_alarm", "g1_alarm")`（CUSUM 本身已是累積判斷、KS 已有連續 2 窗，不再另加持續窗數）。
  `g1_state == "no_y_yet"` 的窗比照無法判讀（不結束期間、不計數）：在 `incident_episodes` 的 unavailable 判斷加
  `or (kind == "g1" and p.get("g1_alarm") is None)`。`evidence_id_of(p, "g1")`：用新欄位 `g1_evidence_id`
  （`sha256(evidence_id + 最後一筆化驗值列號與值)`，在 `_g1_annotate` 算）。`_severity_key("g1", p)`：用 `g1_cusum_ratio`（越大越嚴重，取負值排序）。
- `deploy/demo.py::incident_plans`：`kinds` 預設加 `"g1"`；g1 分支：`severity="warning"`、`health=round(max(0, 1 − ratio/2), 4)`
  （`ratio = max(C+,C−)/h`，告警時 >1 → health < 0.5）、`confidence=1.0`（實際量測證據）、
  `top_cause = G1_CAUSE`（新常數，§5.1 文字，含偏高／偏低與估計開始時間）、`count_in_critical_kpi=False`。
- `deploy/monitor.py`：`sync_incidents` 經 `incident_plans` 預設 kinds 自動帶入；static 模式 `_static_line` 不需改。
  去重鍵含 kind（`IncidentStore.upsert_episode` 現行即如此），G1 待辦不會併進品質待辦。
- 畫面：待辦清單種類文字（`frontend/fleet.py` L301、`workbench.py` L1509）加 `kind == "g1"` →「化驗值偏移（只看化驗值）」；
  待辦證據頁（`demo_app.py` L2951 一帶）g1 種類顯示 G1 摘要（化驗值、正常範圍、偏高／偏低、估計開始時間），不顯示 X 參數排名
  （G1 與 X 無關；要查原因看同時段的製程待辦）。

### 4.4 P2-2a：品質預測的預測力檢查與「為什麼沒有品質預測」【等裁決 Q-A5、Q-A6】

在 `quality_model.fit_quality_parts` 內（建模時，只用正常基準的 fit 列）：

1. 若 Y 筆數 < p+1 → `y_health=None`，`status.prediction = {"built": False, "reason": "too_few_y", "n_y", "need": p+1}`；
   沒有 Y → `reason="no_y"`；fit 失敗 → `"fit_failed"` 並附例外訊息（不再只 warn）。
2. 建得出來 → **預測力** `skill = blocked_cv_r2(X_fit, y_fit, K=5)`（`exp_p22c_skill.py::blocked_cv_r2` 的寫法：只取有 Y 的列、
   依時間順序 `np.array_split` 成 5 塊、每塊用其他 4 塊以 `make_soft_sensor` 重 fit 後預測、R²＝1−SSE/SST）。
   - Y 筆數 < `config.y_skill_min_obs`(20) → `prediction_usable=False`、`reason="skill_unverified"`（Q-A5 選 (a) 時；選 (b) 則 usable=True 但標「未驗證」）。
   - `skill < config.y_skill_min`(0.5) → `prediction_usable=False`、`reason="low_skill"`。
   - 否則 `prediction_usable=True`。
   - `status.prediction = {"built": True, "usable": bool, "reason", "skill_r2", "skill_method": "blocked_cv_5", "skill_min",
     "n_y", "band_kind": "conformal" if cp_available else "model_std"}`。
3. **`y_health` 一律保留在 bundle**（不因預測力不足而丟掉）——保留讓工程師能看、也讓舊測試的 `has_y_health` 不變；
   「不可用」只影響評分與畫面（下列）。

`score_timeline` 中，`usable is False` 時（新函式 `_prediction_usable(bundle)`；舊模型沒有 `y_model_status` → 視為 True，維持舊行為並在時間線標
`prediction_check="not_checked_old_model"`）：
- 每窗 `yhat_mean=None`、`yhat_band=None`，另存 `yhat_mean_untrusted`（給工程師展開用，見 §4.6/Q-A7）。
- 【Q-A6】Ŷ 水準漂移與殘差比對都不判：`yhat_drift_z=None`、`y_map_health=None`、`y_flagged=None`、`y_quality_raw=False`、
  `quality_status="prediction_unusable"`；`has_y_mapping` 維持 True（模型存在），另加時間線欄位
  `prediction_usable=False`、`prediction_reason`。品質種類待辦因此不會由這類模型開出；化驗值本身改由 G1 看。
- 驗收：`acceptance._y_holdout_fpr`（L238）在 `usable is False` 時回 None，報告加 `y_fpr_reason="prediction_unusable"`；
  驗收卡寫「品質預測不可用（預測力不足），不量品質側誤報」（不是「未量測」）。

### 4.5 P2-2b：化驗值稀疏時累積比對（較長的比對時段）

**規則**（同 `exp_p22b_pool.py::pooled_eval`）：在同一段內（`segs` 相同；換產品、停機即清空），依窗序把「這一窗內、
已到的有效化驗值列」放進待比對池；池內 ≥ `y_map_min_obs`(5) 筆就用**池內這些列**的 X 與 Y 呼叫既有的
`YHealthIndex.map_health`／`y_flagged`（數學不變），然後清空池。越域的窗（§4.6）其化驗值不放進池（外推的預測不比對；Q-A6 選 (b) 時則照放）。預測不可用（§4.4）的模型整個不比對。

- 每窗新增：`y_compare`＝`{"done": bool, "rows": [first,last], "n": 筆數, "ts": [起,迄]}` 或 `{"done": False, "pending": 池內筆數}`。
- **相容**：化驗值密（每窗 ≥5 筆）的資料，池＝該窗化驗值 → 結果與現行逐位相同（測試 T4-6 鎖住）。
- **持續告警改按「比對次數」計**：`y_quality_persisted` 只在有比對的窗更新計數（旗標 +1、沒旗標歸 0），沒比對的窗沿用上一次
  的比對結果（`y_map_health`、`y_flagged` 帶上一次的值，`y_compare.carried=True`），因此同一次比對不會被數成兩窗
  （避免單一離群化驗值造成持續告警），而 `episodes.incident_episodes` 不必改（沿用的窗 `y_map_health` 不是 None，
  不會落入 `_quality_unknown`）。Ŷ 水準漂移（每窗都有）照舊逐窗計數，兩者 OR 成 `y_quality_raw` 時：
  `y_quality_persisted = (Ŷ 水準連續 k 窗) or (殘差連續 k 次比對)`。
- **三處一致（P0-9）**：`window_detail` 也要給同一次比對的結果。新增純函式
  `demo.quality_comparisons(frame, segs, window, y_avail, *, k_min, skip_rows) -> dict[window_start, group]`（從列 0 起以
  `window` 為格、與 `run_replay` 同格線），`score_timeline` 與 `window_detail` 都呼叫它。`window_detail` 因此需要段號：
  新增選填參數 `stop_gap_minutes: float | None = None`；給了就用 `_timeline_scope` 算段號、照規則取該窗對應的比對；
  沒給（舊呼叫端）→ 維持只用該窗化驗值，`soft_sensor.compare_scope="window_only"` 並在畫面註明。
  呼叫端（`demo_app.py::_detail` L2490 前、待辦證據頁 L2940、`demo.incident_detail`）都已有這條線的停機門檻（`_bundle_stop_gap`），一併傳入。

### 4.6 P2-2c／P2-3：帶寬圖例照實寫；越域時收起預測數字、列出超出的參數【P2-3 等裁決 Q-A7】

**圖例（P2-2c）**：`score_timeline` 時間線加 `yhat_band_kind = "conformal" if yh.ss_.cp_available else "model_std"`；
`demo_app.py::_run` L2336 的 `name=` 依它決定（§5.2 文字）。`window_detail.soft_sensor` 已有 `cp_available`，`workbench.quality_evidence`
L145 改用同一組文字常數（放 `workbench.py`，兩處共用，避免再寫不一致）。

**越域判定（P2-3）**：沿用現行 `confidence < y_extrap_confidence_min`（0.6）＝越域（不改門檻、不改 confidence 數學）；另加
「這一窗的產品不是模型適用產品」＝其他產品（`window_detail` 用 `model_grades_of(bundle, frame, window)` 與該窗 `GRADE_LABEL`
判斷；時間線上其他產品的窗本來就被排除）。

**收起數字**：
- `score_timeline` 越域窗：`yhat_mean=None`、`yhat_band=None`、`yhat_mean_untrusted=<原值>`、`prediction_status="out_of_domain"`（既有）、
  Ŷ 水準漂移不判（`yhat_drift_z=None`）；【Q-A6】品質訊號當無法判讀：`quality_status="out_of_domain"`、`y_quality_raw=False`，
  `episodes._quality_unknown` 加一條：`p.get("prediction_status") == "out_of_domain"` → 視為不知道（不結束、不計數、不論期間有沒有殘差證據）。
- `window_detail` 越域、其他產品或預測不可用（§4.4）：`soft_sensor` 回 `{"available": True, "prediction_hidden": "out_of_domain"|"other_product"|"prediction_unusable",
  "yhat_mean": None, "band_half_mean": None, "map_health": None, "y_flagged": None, "y_actual_mean": <實際值照給>, "n_y_obs": ...,
  "out_of_range": [...]}`；越域與預測不可用時另給 `yhat_mean_untrusted`；**其他產品一律不給任何預測數字（含 untrusted）**。判斷順序：其他產品 → 預測不可用 → 越域。
- 圖：Ŷ 線在越域窗斷開（None），該段加灰底與標註「預測不可信」。

**列出超出的參數**（新函式 `demo.out_of_range_params(bundle, X, *, tag_map=None, top=3) -> dict`，deploy 層、描述性、確定性）：
- `g = bundle.health._golden_`（正常基準 X）；每個參數 j：`z_j = (該窗平均 − mspc_.mean_[j]) / mspc_.std_[j]`；
  `outside_j = 該窗落在 [g[:,j].min(), g[:,j].max()] 以外的列比例`。
- 列入「超出」：`outside_j ≥ 0.5` 或 `|z_j| ≥ 3`；依 `|z_j|` 由大到小取前 `top` 個，其餘只計數。
- 每項：`{"variable": tag_map.get(c,c), "z": round(z,1), "outside_frac": round(outside,2), "text": episodes.direction_text(...)}`
  （與 P1-2 待辦主因同一句型）＋「整窗 N% 超出正常基準看過的範圍」。
- 沒有任何參數達標 → `{"combination_only": True, "closest": 前 3 個 |z|}` → 文字「沒有單一參數超出正常範圍，是參數之間的組合跟
  正常時不一樣」。
- 時間線越域窗也帶 `out_of_range`（只帶前 3 名，避免點數多時檔案變大）。

---

## 5. 畫面文字草稿（白話；括號內為顯示條件）

### 5.1 G1（化驗值偏移）

- 產線頁品質區（`g1.available`、沒有偏移）：
  「化驗值（只看化驗值本身）：目前沒有看到相對正常基準段的偏移。這項檢查不看製程參數；設定為平均每 2000 筆化驗值最多誤報一次。」
- （`g1.alarm`）：「⚠ 化驗值偏高（相對正常基準段），估計約從 {onset 時間} 開始。這項檢查只看化驗值本身：可能是製程真的偏了，
  也可能是化驗儀器或取樣方式變了；請先核對化驗紀錄與儀器校正，再看同時段的製程參數待辦。」
- （歷史化驗值 < 100 筆）附一句：「正常基準段的化驗值只有 {n} 筆，誤報可能比設定值多（模擬上最多約 2.5 倍）。」
- （前後相關強時，§4.1 存的 φ_used 係數和 ≥ 0.5）附一句：「這條線的化驗值前後相關性高，小幅偏移要多累積幾十筆才分得出來。」
- （`g1.available=False`，`too_few_y`）：「化驗值偏移檢查未建立：正常基準段只有 {n} 筆化驗值，至少要 20 筆。」
  （`old_model`）：「這個模型建立時還沒有化驗值偏移檢查；重新建模後才會有。」
- 跨段（Q-A3 選延續）：「累計自 {第一筆時間}，中間換產品 {n} 次（其他產品的化驗值不算）。」
- 待辦種類名稱：「化驗值偏移（只看化驗值）」。待辦主因：「化驗值偏{高/低}，估計從 {時間} 開始（{n} 筆化驗值）」。
- 建模結果卡：「化驗值偏移檢查：已建立（正常基準段 {n} 筆化驗值；前後相關 {φ:.2f}）」或未建立原因。
- 判斷規則設定（Q-A2 選放進設定時）：標籤「化驗值偏移檢查的誤報設定」，單位「筆」，說明：「沒有偏移時，平均每多少筆化驗值最多
  誤報一次。調大會比較少誤報，但小幅偏移要更久才抓到（模擬資料上：2000 筆時 1 倍標準差的跳動約 14 筆抓到；5000 筆時約 18 筆；
  化驗值前後相關性高時要 50–60 筆）。只影響之後建立的模型；已建立的模型保留建立當時的值。」

### 5.2 品質預測（Ŷ）

- 圖例（conformal）：「預測可信範圍（conformal，用建模資料校準，約 90%）」；（model_std）：「預測範圍（模型估計 ±2 個標準差；
  化驗值不到 200 筆，不是 conformal 校準，僅供參考）」。
- 預測力不足（`low_skill`）：「沒有畫預測線：這些製程參數預測不了化驗值（建模時以前後分段測試，預測力 {r2:.2f}，至少要 0.5）。
  化驗值改由『化驗值偏移』檢查看。」
- 化驗值太少（`skill_unverified`）：「沒有畫預測線：正常基準段只有 {n} 筆化驗值，至少要 20 筆才能確認預測準不準。」
- 沒有品質預測（`too_few_y`）：「沒有品質預測：正常基準段只有 {n} 筆化驗值，少於監控參數數＋1（{need} 筆）。可以選較長的正常基準段，
  或減少監控參數。」（取代現行「此模型無 Y 軟量測標的」）
- 累積比對：「化驗值較少，每累積 5 筆比對一次預測（這次比對：{起}～{迄}，{n} 筆）。」；尚未湊滿：「比對中：已累積 {k}/5 筆化驗值。」

### 5.3 預測越域（P2-3）

- 下鑽品質區（越域）：「預測不可信：操作條件超出建模時的範圍，不顯示預測值。超出的參數：
  ① xmeas22 約低於正常 287 個波動（整窗 100% 超出正常基準看過的範圍）② … 實際化驗值：48.72。」
  工程師視圖另有收合鈕（Q-A7 選 (a) 時）：「仍要查看不可信的預測值（僅供參考）」。
- （其他產品）：「這段是產品 B，不在這個模型的適用範圍，不提供預測值。」
- （只有組合不同）：「預測不可信：沒有單一參數超出正常範圍，是參數之間的組合跟正常時不一樣。最接近超出的：…」
- 時間線圖：越域段灰底，標註「預測不可信（超出建模範圍）」。

---

## 6. 資料格式變更與相容

| 位置 | 變更 | 舊資料怎麼辦 | 消費者 |
|---|---|---|---|
| `ModelBundle.y_history` | 新增（fitted `YHistoryMonitor`，含 `calibration_`） | 舊 joblib 為 None → 時間線 `g1.available=False, reason="old_model"` | `score_timeline` |
| `ModelBundle.y_model_status` | 新增 dict（`prediction`、`g1`） | None → 預測照舊顯示、`prediction_check="not_checked_old_model"` | `score_timeline`、建模結果卡、`window_detail` |
| `YHistoryMonitor` | 新屬性 `calibration_`；`h_eff_` 意義變為校準門檻；`points[].z` 改為常態分數；新 `ks_D` | `config.g1_calibration="legacy"` 可重現舊值；舊 pickle 裡的舊物件沒有 `calibration_` → 視為 legacy（`getattr` 預設） | 批次精靈、`residual.py` |
| `config.Config` | 新欄位 `g1_calibration`、`g1_fa_horizon`、`g1_fa_every`、`g1_calib_reps`、`g1_ar_max_order`、`g1_ar_se_margin`、`y_skill_min`、`y_skill_min_obs` | frozen dataclass 只增欄位；舊 bundle 存的 config 物件缺欄位 → 讀取一律 `getattr(cfg, name, DEFAULT.name)` | 全部 |
| 時間線 points | 新欄位 `g1_state`、`g1_alarm`、`g1_new_y`、`g1_evidence_id`、`g1_cusum_ratio`、`yhat_mean_untrusted`、`y_compare`、`out_of_range`；越域／不可用時 `yhat_mean`、`yhat_band` 變 None | 自動監控已存的舊分數沒有這些欄位 → 讀取端一律 `.get()` | 產線頁、`episodes`、`monitor` 存分數 |
| 時間線層級 | `g1`、`prediction_usable`、`prediction_reason`、`prediction_check`、`yhat_band_kind` | 舊 dict 沒有 → `.get()` | 產線頁 |
| `window_detail.soft_sensor` | `prediction_hidden`、`yhat_mean_untrusted`、`out_of_range`、`compare_scope`、`y_compare` | 新增選填參數 `stop_gap_minutes`，不給＝舊行為（只用本窗） | 工程師／操作員視圖、待辦證據頁 |
| 待辦 kind | 新增 `"g1"`（Q-A4） | 舊待辦檔沒有 → 不影響；讀到未知 kind 的舊程式：降版不支援（與 P1 停機門檻降版裁決同：明講） | 待辦清單、證據頁 |
| 驗收報告 | `y_fpr_reason`（`prediction_unusable`） | 舊報告沒有 → 卡片照舊 | `workbench.acceptance_card` |
| `policy.SETTINGS` | （Q-A2 選 b）新增 `g1_fa_every`（scope=`model`） | 舊 policy 檔沒有這個 key → 用預設 2000 | 判斷規則設定頁、建模 |
| 資料管理封存報告 | 不變（工作區路徑不評 Y，`data_workspace.py` L824 維持 `not_evaluated`） | — | — |
| `replay_workspace` 回退快照 | `replay_workspace.py` L512-521 用 `score_timeline` 的 `all_points` 建原版本回退快照，只剔除 `reentry*` 欄位，**其他欄位（含品質欄位）原樣封存**；自動監控 workspace 模式（`monitor.py` L837-850）再用這些點經 `incident_plans`（預設 kinds）開案。→ 新增的 `g1_*` 欄位會跟著封存，若 Q-A4 把 `"g1"` 加進預設 kinds，套用版本的線也會從快照開 G1 待辦。實作批 7 時要明確決定並測試：建議與品質種類同規則（快照有就開，D6 已裁決套用的線開正式待辦），並加一條測試鎖住 | 已封存的快照沒有 `g1_*` → 不開 | 資料管理、自動監控 |

---

## 7. 測試清單（每條寫 WHY；「拿掉功能會紅」＝在未改程式上必紅，或刪掉該段實作必紅）

共用測試資料產生器：`tests/p2_fixtures.py`（新）：`ar_noise(rng, n, phi)`（φ 為數字＝AR(1)、tuple＝AR(2)；邊際變異 1）、
`gamma_marginal(x)`、`y_only_frame(seed, n, y_every, phi, shift_at, shift_sigma, products=None)`（X 與 Y 無關、Y 每 y_every 列一筆，
經 `dataframe.from_frame` 註冊到 registry，用完 `registry._BUILDERS.pop`，比照 `tests/test_y_quality.py::broken_xy`）、
`predictable_frame(seed, y_every)`（Y＝X·w＋小雜訊）。

### T1 批次 P2-1a（`tests/test_g1_calibration.py`，新）

| 編號 | 測試 | WHY | 拿掉功能會紅的理由 |
|---|---|---|---|
| T1-1 | `test_false_alarm_near_setting_across_seeds_and_autocorrelation`：φ∈{0,0.3,0.6,0.9}×m∈{60,200}，每格種子 0–59，線上 200 筆無偏移；m=200 每格誤報比例 ≤ 0.18、m=60 每格 ≤ 0.25（短歷史已知偏高，§3.1b），全部合計落在 [0.01, 0.15]（設定 2000 筆 → α≈0.095）。容許值由實作者先在種子 0–59 實測後確認，若實測超出須回報，不得放寬到讓舊版也能過（舊版 ≥ 0.85） | 使用者驗收原文「沒有漂移時誤報接近設定值；多組模擬資料都通過」。工廠化驗值前後相關是常態，只測獨立資料會漏掉主要誤報來源 | 現行 φ=0.3 已 0.85、φ≥0.6 ≈1.0（§3.1）→ 必紅；把校準拿掉改回固定 h 也紅 |
| T1-2 | `test_false_alarm_on_skewed_values`：Gamma(2) 邊際 φ∈{0,0.6}，種子 0–59，誤報 ≤ 0.20 | 化驗值常右偏（濃度、雜質）；只假設常態的校準在右偏資料誤報 0.77 | 拿掉常態分數轉換（改回 (y−median)/MAD）→ 紅（`exp_p21_g1_30.json` C1 φ=0 gamma 0.767） |
| T1-3 | `test_false_alarm_higher_order_dependence`：AR(2) φ=(0.5,0.3) 與 AR(3) φ=(0.3,0.3,0.2)，m=200，種子 0–59，誤報 ≤ 0.18 | 真實製程常有比 AR(1) 更長的記憶；只配 AR(1) 會低估 | 只配 AR(1)（C5）時 AR(2) 0.31 → 紅；拿掉安全量（C7）AR(3) 0.22 → 紅 |
| T1-4 | `test_still_detects_drift_and_step_across_seeds`：φ=0、m=200、種子 0–59：緩漂 1.5σ 偵測率 ≥ 0.95、延遲中位數 ≤ 110；階躍 2σ 偵測率 ≥ 0.95、延遲中位數 ≤ 10；φ=0.6 階躍 2σ 偵測率 ≥ 0.95、延遲中位數 ≤ 30 | 降誤報不能靠「變聾」：門檻設無限大也能讓 T1-1 過 | 把 h、d 設成極大或 α 設成 0 → 紅 |
| T1-5 | `test_no_alarm_before_drift_is_rare`：同 T1-4 的緩漂情境（φ=0 與 φ=0.6），偏移前（前 50 筆）就告警的比例 ≤ 0.05（C8 實測 0.005／0.015） | 現行版在前後相關資料上 79% 在偏移前就響，「抓得快」是假象；偵測測試要同時鎖住這件事 | 現行 φ=0.6 為 238/300 → 紅 |
| T1-6 | `test_calibration_recorded_and_deterministic`：`fit` 兩次同輸入 → `calibration_` 與 `score` 輸出完全相同；`calibration_` 含 alpha、horizon、phi_used、h、d、seed | 判斷要可重現（Rule 5、NFR-1）；事後追溯門檻從哪來 | 拿掉固定種子 → 兩次 h 不同 → 紅 |
| T1-7 | `test_legacy_mode_reproduces_old_thresholds`：`g1_calibration="legacy"` 時 `h_eff_` 等於舊公式 | 保留比對舊結果的能力；確認新舊切換點只有一個 | 刪掉 legacy 分支 → 紅 |
| T1-8 | 既有 `test_pure_y_by_construction_no_detector_imports` 不改，必須仍綠 | G1 的定義＝不看 X；新程式不得為了 AR 配適去 import batch_avm | 若 import `batch_avm.whiten` → 紅 |
| 既有 | `tests/test_y_history.py` 6 條：單一種子測試改寫成 T1-1／T1-4 的多種子版本或保留為額外檢查；`test_step_shift_caught_by_ks_window_layer` 若因 KS 門檻變高而 KS 層不再出手，**不得刪掉「分布層有貢獻」的意圖**：改用 2σ 階躍並在測試內寫明原因 | Rule 9：意圖不能因數字變動被刪 | — |
| 既有 | `tests/test_residual_monitor.py`、`tests/test_lifecycle_batch.py`、`tests/test_batch_wizard.py`、`tests/test_notify.py` 必須仍綠；若有斷言依賴舊的過度靈敏，逐條寫明原因再調整 | G1 是全系統共用 | — |

（T1-1～T1-5 每格 60 種子：總計約 1000 次 `fit`，校準 0.2–0.3 秒／次 → 約 4–5 分鐘；可用 `pytest.mark.slow` 標記但**不得預設跳過**。
若太慢，可把校準結果依 `(round(phi_used,2), m, H, α)` 在測試內快取——只快取在測試裡，正式程式不快取。）

### T2 批次 P2-1b（`tests/test_g1_continuous.py`，新）

| 編號 | 測試 | WHY | 拿掉功能會紅的理由 |
|---|---|---|---|
| T2-1 | `test_build_stores_g1_independent_of_prediction_gate`：p=30 個參數、正常基準 25 筆 Y（< p+1）→ `has_y_health False` 但 `bundle.y_history` 存在、`y_model_status["g1"]["built"] True` | FX6：預設參數多時建不出預測，化驗值本身仍該被監看；G1 本來就不看 X | 現行沒有 `y_history` → 紅 |
| T2-2 | `test_pure_y_shift_caught_on_continuous_timeline`：`y_only_frame`（X 與 Y 無關、Y 每 10 列一筆），3000 列後 Y +2σ、X 不動；`score_timeline` 有 `g1_alarm` 的窗全部在 3000 列之後，且至少 1 窗；製程持續告警在 3000 列後為 0 | 這是 G1 存在的理由：X 都正常、化驗值自己偏了，製程告警抓不到（FX6：同情境品質告警 0 件） | 拿掉 `_g1_annotate` → 沒有 `g1_alarm` → 紅 |
| T2-3 | `test_no_shift_no_g1_alarm_multi_seed`：同 fixture 無偏移，種子 0–4，每個種子 `g1.alarm` 為 False 的比例 ≥ 4/5 | 接上管線後誤報仍受控（不是只有模組單測受控） | 把 `score` 改回 legacy 門檻 → 前後相關的 fixture 會響 → 紅（fixture 用 φ=0.6） |
| T2-4 | `test_other_product_values_never_enter_g1`：A→B→A，B 段 Y 平移 +10σ；B 之後的 A 段沒有 `g1_alarm`，且 `g1["n_y"]` 不含 B 的化驗值筆數 | 不同產品化驗值規格不同，混進來就是假偏移 | 拿掉 `segs>=0` 過濾 → 紅 |
| T2-5 | `test_cross_segment_rule`：依 Q-A3 裁決：(a) 延續：A 段尾的緩漂累積在停機後延續、回來第 1 筆即仍為告警；(b) 歸零：回來後重新累積 | 鎖住使用者裁決 | 改成另一種規則 → 紅 |
| T2-6 | `test_old_bundle_without_g1_says_why`：拿掉 `y_history` 屬性的 bundle → `g1.available False`、`reason "old_model"`、不拋錯 | 舊模型不能整頁壞、也不能假裝「沒有偏移」 | 用 `bundle.y_history` 直接取值 → AttributeError → 紅 |
| T2-7 | `test_g1_does_not_change_home_light`：同 fixture，`assets_overview` 的燈號與加 G1 前相同 | 首頁燈號只看製程持續告警（P0/P1 裁決）；G1 是獨立通道（CLAUDE.md） | 若把 G1 併進燈號 → 紅 |

### T3 批次 P2-1c（`tests/test_g1_incidents.py`，新；等 Q-A4）

| 編號 | 測試 | WHY | 拿掉功能會紅的理由 |
|---|---|---|---|
| T3-1 | `incident_episodes(points, "g1")`：一段 G1 告警 → 一個期間；`no_y_yet` 窗不結束期間 | 一段偏移一件待辦（P1-2 規則）；沒化驗值不等於恢復 | 沒有 `_FIELDS["g1"]` → ValueError → 紅 |
| T3-2 | 自動監控 static（暫存工作區）對 T2-2 fixture 跑兩輪：第一輪開 1 件 kind g1 待辦、severity warning、主因含「偏高」與開始時間；第二輪不重複開 | 沒人開網頁也要成案；同一段資料重看不重開（D6） | `incident_plans` 沒加 g1 → 0 件 → 紅 |
| T3-3 | 無偏移 fixture：0 件 g1 待辦 | 不能為了開案而亂開 | — |
| T3-4 | g1 待辦與同時段的品質待辦是兩件（kind 不同不併） | G1 與品質預測是不同證據（兩封信原則） | 若共用 kind → 紅 |
| T3-5 | 套用版本的線（workspace 模式）：回退快照含 `g1_alarm` 的點時，依 §6「replay_workspace」列的裁定開或不開，並與品質種類一致 | 同一份證據在 static 與 workspace 模式結果不同會讓使用者困惑（P0-9 精神） | 依實作的規則寫期望值 |

### T4 批次 P2-2（`tests/test_quality_prediction.py`，新）

| 編號 | 測試 | WHY | 拿掉功能會紅的理由 |
|---|---|---|---|
| T4-1 | `test_predictable_data_line_tracks_actual`：`predictable_frame`（Y 每 20 列一筆）→ `prediction_usable True`、`skill_r2 ≥ 0.8`；基準段外各窗 `yhat_mean` 與窗內實際 Y 平均的相關 ≥ 0.8，且 `std(yhat_mean)/std(y_actual_mean) ≥ 0.5` | 使用者驗收原文「在可預測的資料上，預測不是一條平線」；也鎖住「預測力檢查不會誤殺好模型」 | 若預測力算錯（例如用訓練列 R² 或正負號錯）使 usable=False → yhat_mean 為 None → 紅 |
| T4-2 | `test_unpredictable_data_no_flat_line`：Y 與 X 無關的 frame（或 tep_tp 基準 0–3000）→ `prediction_usable False`、`reason "low_skill"`、所有窗 `yhat_mean is None`、時間線 `prediction_reason` 有值 | TEP 的平線讓人以為有預測；預測不了就要講 | 現行沒有預測力檢查 → yhat_mean 有值 → 紅 |
| T4-3 | `test_ccpp_real_predictable`（`data/ccpp` 不在則 skip，**skip 訊息寫明**）：ccpp → usable True、段外窗相關 ≥ 0.8 | 真實資料佐證（不只合成） | 同 T4-1 |
| T4-4 | `test_why_no_prediction_model`：p=22、基準 18 筆 Y → `y_model_status.prediction.reason == "too_few_y"`、`need == 23`；建模結果卡文字含「18 筆」「23 筆」 | FX6 blocker：建不出預測卻不講原因、使用者只能猜著砍參數 | 現行沒有 `y_model_status` → 紅 |
| T4-5 | `test_sparse_y_comparisons_actually_run`：`predictable_frame` Y 每 20 列一筆、窗 60 → 基準段外 `y_compare.done` 的窗數 ≥ 窗數的 1/3（現行 0）；正常資料持續告警 0 | 化驗值稀疏時比對永遠不跑（審查：70/70 窗都是 3 筆） | 拿掉累積規則 → 0 次比對 → 紅 |
| T4-6 | `test_dense_y_comparison_unchanged`：`tests/test_y_quality.py::broken_xy`（Y 每列都有）→ 每窗 `y_map_health`、`y_flagged`、`y_quality_persisted` 與改前逐位相同（用改前程式先算好的期望值寫進測試） | 密集化驗值的既有行為不能被累積規則改掉 | 累積規則實作錯（例如跨窗併池）→ 值不同 → 紅 |
| T4-7 | `test_single_outlier_not_persisted`：稀疏 Y、單一筆化驗值 +10 倍殘差 → 最多 1 次比對旗標、`y_quality_persisted` 全 False | 用「沿用上一次比對」而不是「重疊比對」，避免一筆壞化驗值變成持續告警 | 若改成重疊的最近 5 筆 → 連續 2 窗旗標 → 紅 |
| T4-8 | `test_sparse_shift_detected_by_comparison`：稀疏 Y，Y 平移 4 倍殘差標準差 → 第 2 次比對內持續告警 | 比對跑起來之後要真的抓得到映射斷裂 | 拿掉累積 → 0 次比對 → 紅 |
| T4-9 | `test_three_places_same_comparison`：同一窗 `score_timeline` 的 `y_compare` 與 `window_detail(..., stop_gap_minutes=...)` 的 `soft_sensor.y_compare` 相同 | P0-9：三處同一套口徑 | `window_detail` 只用本窗 → 不同 → 紅 |
| T4-10 | `test_band_legend_tells_truth`：`cp_available False` 的模型，產線頁 Ŷ 圖的帶狀 trace 名稱不含「conformal」、含「標準差」；`cp_available True` 時含「conformal」 | 圖例暗示有嚴謹保證、實際沒有（審查 FX6） | 現行寫死「conformal 帶」→ 紅 |
| T4-11 | `test_acceptance_skips_y_fpr_when_unusable`：預測不可用的模型驗收 `y_holdout_fpr is None`、`y_fpr_reason == "prediction_unusable"`、卡片文字不是「未量測」 | 不可用的預測不該被拿來量誤報，也不能被說成「量不到」 | — |
| 既有 | `tests/test_demo.py`、`tests/test_y_quality.py`、`tests/test_fit_plan.py`、`tests/test_ccpp.py`、`tests/test_a13_yhat_extrapolation.py`：synthetic（seed=5）只有 15 筆 Y → 依 Q-A5 會變「預測力未驗證」，`yhat_mean` 會是 None。斷言 `"yhat_mean" in p0` 仍成立；斷言有 Ŷ 數值或品質告警的測試要逐條改 fixture（改用 `predictable_frame`）並寫明原因，**不得刪除意圖** | Rule 9 | — |

### T5 批次 P2-3（`tests/test_prediction_domain.py`，新）

| 編號 | 測試 | WHY | 拿掉功能會紅的理由 |
|---|---|---|---|
| T5-1 | `test_other_product_window_never_shows_prediction`：tep_tp 模型（基準 0–3000）`window_detail(3000, 3060)` → `soft_sensor.yhat_mean is None`、`prediction_hidden == "other_product"`、沒有 `yhat_mean_untrusted`、`json.dumps(d)` 不含 Ŷ 原值字串（48.846） | 使用者驗收原文「產品 B 的時段不顯示預測數字」（§3.8 實測現行會回 48.8464） | 現行 → 紅 |
| T5-2 | `test_out_of_domain_window_hides_number_and_lists_params`：predictable fixture，基準段後某段把第 2 個參數 +8σ（其他不動）→ 時間線該段 `prediction_status out_of_domain`、`yhat_mean None`、`out_of_range[0].variable` 是第 2 個參數、`z > 3`、文字含「高於」 | 越域時數字看似正常會誤導；要指出是哪個參數 | 拿掉收起 → yhat_mean 有值 → 紅；拿掉排名 → 沒有 out_of_range → 紅 |
| T5-3 | `test_combination_only_disclosed`：每個參數都在範圍內但相關結構改變、confidence 仍低的 fixture（或直接呼叫 `out_of_range_params` 傳入人造窗）→ `combination_only True` | 隱性多變量越域時沒有單一參數超出，不能空白或亂指 | — |
| T5-4 | `test_ui_default_hides_untrusted_number`：操作員視圖與待辦證據頁（`workbench.quality_evidence`）輸出的 HTML 字串不含 `yhat_mean_untrusted` 的值；工程師視圖預設收合（Q-A7 選 a 時）| 「預設收起」要在畫面層也成立 | 若畫面直接印 untrusted → 紅 |
| T5-5 | `test_out_of_domain_does_not_end_or_open_quality_episode`：品質期間中出現越域窗 → 期間不結束、越域窗不累計（Q-A6 選 a） | 越域時品質訊號不可信：不能說「已解除」，也不能因外推的預測開新案 | 拿掉 `_quality_unknown` 新條件 → 期間被結束 → 紅 |
| T5-6 | `test_in_domain_unchanged`：在域內的窗 `yhat_mean`、`yhat_band` 與改前相同 | 不能誤收起正常的預測 | — |

### 變異驗證（batch_protocol §5）
每批至少：T1 拿掉常態分數／把校準改回固定門檻；T2 拿掉 `segs>=0` 過濾；T4 把預測力改用訓練列 R²、把累積池改成重疊；
T5 拿掉 `window_detail` 的產品檢查。注意 pythonpath 陷阱（`batch_protocol.md` §5）。

---

## 8. 風險

1. **小偏移變慢（P2-1a）**：前後相關強（φ≈0.6）時，1σ 階躍延遲中位數 14→約 50 筆、200 筆內約 8% 抓不到（§3.2–3.3）。
   緩解：畫面在 φ_used ≥ 0.5 時明講；大偏移（2σ）仍 5–18 筆。這是用「誤報接近設定值」換來的，Q-A2 讓使用者選。
2. **AR 模型不夠描述真實相依**（例如季節性、批次切換造成的長記憶）：誤報可能高於設定值。緩解：§3.1b 測 AR(2)/AR(3)；
   真實產線資料接入後，用「已確認正常的段外化驗值」實測 G1 誤報（P2-7 成績單）。暫定值，標 NOT VERIFIED（真實資料）。
3. **歷史化驗值很少（< 100 筆）且相依強**時 AR 係數估不準，m=60 實測誤報到設定值的 1.7–2.5 倍（§3.1b）；畫面揭露。m=20–59 未實測（NOT VERIFIED）。
4. **常態分數的飽和**：超出歷史範圍很多的單點跳動，CUSUM 最多每筆累積約 2.15，要約 4 筆才響；單點極端值本來不是 G1 的任務
   （單點超規格由一般管制／規格檢查負責），但要在文件寫明。
5. **預測力門檻 0.5 是暫定值**（只在 ccpp／steel／TEP／合成資料上看過，兩群分得很開，0.5 落在中間）；真實資料需重校。
6. **synthetic 示範線**（15 筆 Y）在 Q-A5 (a) 下不再畫預測線，示範效果變差；既有測試要換 fixture（§7）。
7. **累積比對跨很長時間**：化驗值極稀疏時一次比對可能跨數十窗；`y_compare.ts` 一律顯示起迄時間，讓人判斷。
8. **G1 待辦增加工作量**（Q-A4）：設定 2000 筆／次時，每條線每 2000 筆化驗值約多 1 件誤報；化驗值每 4 小時一筆的線約 333 天一件。
9. **舊 bundle**：沒有 G1、沒有預測力狀態；畫面要明講「重新建模後才有」，不得默默當作「沒有偏移」。
10. **P1 UI 批次改名**：本設計的 UI 落點可能已搬家；以 §6 欄位契約為準。

## 9. 不做的事（本輪）

- 不改 `detectors/`、`health.py`、`y_health.py` 的任何公式（包含：CP 用同一批資料校準、2×標準差帶寬、map_health 的
  「超出帶寬才扣分」規則、confidence 只看 T²）。其中「改用交叉驗證殘差當帶寬」「map_health 靈敏度（約 3 倍殘差標準差才穩定告警）」
  是已知可改進點，需另案由使用者決定。
- 不把 G1 接到 stream（資料流）與 workspace（資料管理套用）模式：這兩種模式目前完全不評 Y（`monitor.py`、`data_workspace.py`），
  要接需先設計 Y 的到達、遲到與更正（lifecycle §8「M4 再驗證亂序到達」）。
- 不處理 Y 亂序／晚到對 CUSUM 的影響（lifecycle §8 留到 M4）；本輪 G1 依生產列序、以快照計算。
- 不做 G2（品質偏了→哪個 X）在連續路徑的歸因（不在 P2-1～P2-3 範圍；報告 FX6 另列）。
- 不做多維品質（TEP 的 yq_G／yq_H，dist 分量）。
- 不做 G1 的通知信（P2-6）與首頁燈號。
- 不讓使用者在畫面上逐線調 G1 誤報設定（只有全系統一個值，Q-A2）。
- 不重算已存的待辦或封存報告。

## 10. 建議實作批次（每批可獨立綠燈 commit）

| 順序 | 批 | 內容 | 依賴 | 等裁決 |
|---|---|---|---|---|
| 1 | P2-2c | 帶寬圖例照實寫（`yhat_band_kind`、文字常數共用）＋ T4-10 | 無 | 不需 |
| 2 | P2-3 | 越域／其他產品收起預測、`out_of_range_params`、`window_detail` 產品檢查、`_quality_unknown` 越域條件 ＋ T5 | 無 | Q-A6、Q-A7 |
| 3 | P2-2a | `quality_model.py`（先只放預測力與 `y_model_status`）、兩條建模路徑接上、預測不可用時的評分與驗收、建模結果卡原因 ＋ T4-1～T4-4、T4-11 | 無 | Q-A5、Q-A6 |
| 4 | P2-2b | 稀疏化驗值累積比對、`quality_comparisons`、`window_detail(stop_gap_minutes=)`、呼叫端傳門檻 ＋ T4-5～T4-9 | 批 3（共用 `quality_model.py` 不是必要，但 `score_timeline` 同一段程式，先後做避免衝突） | 不需 |
| 5 | P2-1a | `y_history.py` 模擬校準、config 欄位 ＋ T1 | 無（可與 1–4 平行，但 `y_history.py` 只有這批動） | **Q-A1、Q-A2** |
| 6 | P2-1b | bundle 存 G1、`_g1_annotate`、產線頁 G1、建模結果卡 ＋ T2 | 批 5、批 3（`quality_model.py`） | Q-A3 |
| 7 | P2-1c | kind `g1` 待辦 ＋ T3 | 批 6 | **Q-A4** |
| 8 | （選）P2-1d | 判斷規則設定加 `g1_fa_every`（scope=model）、建模讀 policy 快照 | 批 6 | Q-A2 選 (b) 時 |

每批照 `batch_protocol.md`：先寫紅測試→實作→`pytest tests/` 全綠→mypy 淨新增 0→變異驗證→≥2 視角獨立複審→devlog→commit。

---

## 11. 需要使用者決定的事（白話）

**Q-A1　化驗值偏移檢查（G1）的「門檻怎麼定」要不要改？**（會動到判斷用的數學）
- 現況：門檻用固定規則，沒考慮化驗值前後相關；沒有偏移時，每 200 筆化驗值有 37%（前後無關）到將近 100%（前後相關）的機會誤報。
- 改法：建模時，依這條線歷史化驗值的前後相關程度，用電腦模擬「沒有偏移」幾千次，找出讓誤報剛好等於設定值的門檻。結果每次一樣（固定種子）。
- 影響：誤報降到設定值附近；代價是化驗值前後相關強時，小偏移（1 倍標準差）要多等幾十筆才抓到、約一成在 200 筆內抓不到。
  G1 是全系統一個模組，批次精靈的 G1 與殘差監控也會一起改變。
- 選項：(a) 改，全系統一套；(b) 只有連續製程用新門檻，批次維持舊的；(c) 不改。
- **建議 (a)**：同一件事兩套門檻會讓同一份化驗值在兩個畫面判得不一樣；舊門檻的誤報在批次也一樣高（審查約 9–10%）。

**Q-A2　「沒有偏移時多久誤報一次」設多少？要不要讓人員自己改？**
- 選項：平均每 1000／**2000**／5000 筆化驗值誤報一次（§3.3：2000 時，獨立資料 1 倍標準差的跳動約 14 筆抓到；前後相關強時約 53 筆）。
- 放哪：(a) 程式固定；(b) 放進「判斷規則設定」（要填姓名、理由，有稽核），建模時存進模型，只影響之後建的模型。
- **建議 2000 筆、(b)**：與其他門檻（加強檢查門檻等）同一套管理；真實資料上線後可依實際誤報調整。

**Q-A3　換產品、停機回來後，化驗值偏移的累計要不要歸零？**
- (a) **延續**：只略過其他產品的化驗值，同一產品前後段接著累計。好處：跨好幾次換線慢慢偏的儀器也抓得到（這正是「隱性」偏移）；
  壞處：和製程告警「換線歸零」的規則不同，畫面要說明。
- (b) 歸零：每次回來重新累計。好處：與製程告警規則一致；壞處：每段只有十幾筆化驗值時（TEP 示範每段 15 筆）幾乎抓不到慢偏。
- **建議 (a)**，畫面寫「累計自 {時間}，中間換產品 n 次（其他產品的化驗值不算）」。

**Q-A4　化驗值偏移要不要自動開待辦？**
- (a) 開，種類叫「化驗值偏移（只看化驗值）」，嚴重度「警告」；(b) 只在產線頁顯示，不開待辦。
- **建議 (a)**：您要求無人值守也要成案（D3）；誤報已控制在設定值附近。開之前要先完成 Q-A1 的門檻修正，否則待辦會被誤報淹沒。

**Q-A5　品質預測「準不準」的門檻；化驗值太少、量不出來時怎麼辦？**
- 門檻：建模時用前後分段的測試量「預測力」（0＝等於猜平均，1＝完全準）。實測：發電廠 0.93、鋼廠 0.91，TEP 示範約 0。建議門檻 **0.5**（暫定）。
- 化驗值少於 20 筆時預測力量不準（同一份模擬資料換種子 0.22 或 0.87）：(a) **不畫預測線**，寫「化驗值太少，無法確認預測準不準」；
  (b) 照畫，但標「預測準不準未驗證」。
- **建議 0.5 與 (a)**：沒驗證過的預測線容易被當真；化驗值本身仍由 G1 看（G1 至少要 20 筆）。

**Q-A6　預測不可信時（預測力不足，或操作條件超出建模範圍），品質告警怎麼處理？**
- (a) **不判**：這些時段的「預測品質偏移」「實際值和預測對不上」都當作無法判讀，不開品質待辦、也不把進行中的品質待辦當成已解除；化驗值本身仍由 G1 看。
- (b) 照舊判（現況：越域時預測值照樣可能觸發品質告警）。
- **建議 (a)**：用不可信的預測開出來的品質告警，本身就不可信；批次路徑的殘差監控已經是這樣做（越域的批不納入）。

**Q-A7　預測超出經驗範圍時，要不要讓工程師「展開」看那個不可信的數字？**
- (a) 預設收起，工程師視圖可以按「仍要查看（僅供參考）」；操作員視圖與待辦證據頁看不到；**其他產品的時段一律沒有數字**。
- (b) 完全不給任何預測數字。
- **建議 (a)**：符合「預設收起」的字面，也保留排查用的資訊；其他產品不適用此模型，給數字沒有意義。

---

## 附錄 A：實驗腳本、輸出與重跑方式

位置：`scratchpad\p2design\A\`。每支腳本開頭 `import _env`（設 HEALTH_INDEX_* 到 `A\data`、`A\models` 並 assert；repo 唯讀）。
執行：`cd scratchpad\p2design\A` → `PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 D:\奇美\PIMS資料分析\.venv\Scripts\python.exe <腳本> [參數]`。

| 腳本 | 內容 | 輸出 | 時間 |
|---|---|---|---|
| `g1_proto.py` | G1 校準原型（C1–C9 各變體；正式實作規格見 §4.1） | — | — |
| `exp_p21_g1.py 300 C0,C5` | E1／E2：誤報與偵測延遲（現行 vs 校準） | `exp_p21_g1_300_C0-C5.json`、`.log` | 約 5 分 |
| `exp_p21_g1.py 30` | 早期篩選 C0–C4（含未轉常態分數的 C1 在右偏資料失效） | `exp_p21_g1_30.json` | 2 分 |
| `exp_p21_quick.py 200 C5,C6`／`C7,C8,C9` | 只看誤報的快篩網格（C5/C6 結果見 §3.1 註；C7–C9 見 §3.1b） | stdout／`exp_p21_quick_C7C8C9_200.log` | 5–30 分 |
| `dbg_g1_phi03.py` | 找出 Ljung-Box 閘在 φ=0.3 時 14.5% 判成獨立 → 誤報偏高（因此 C5 起不經閘） | stdout | 1 分 |
| `exp_p21_g1_300_partial_C0C3C3b.log` | 有 Ljung-Box 閘的版本（C3）φ=0.3–0.9 誤報 0.17–0.21（被放棄的原因） | — | — |
| `exp_p21_target.py` | E3：誤報設定 vs 延遲（C5） | `exp_p21_target.json` | 3 分 |
| `exp_p21_c8_detect.py` | 採用版 C8 的誤報與偵測延遲 | `exp_p21_c8_detect.json` | 8 分 |
| `exp_p21_tep.py` | E4：tep_tp 化驗值 | `exp_p21_tep.json` | 10 秒 |
| `exp_p22_softsensor.py` | E5：品質預測現況（ccpp、ccpp 稀疏、tep_tp、tep） | `exp_p22_softsensor.json`；模型在 `A\models\p22\` | 4 分 |
| `exp_p22c_skill.py`、`exp_p22d_skill_more.py` | E6：預測力（連續 5 塊交叉驗證） | `exp_p22c_skill.json`、`exp_p22d_skill_more.json` | 數秒 |
| `exp_p22b_pool.py` | E7：稀疏化驗值累積比對 | `exp_p22b_pool.json` | 1 分（需先跑 exp_p22） |
| `exp_p23_domain.py` | E8：越域與其他產品下鑽 | `exp_p23_domain.json` | 1 分（需先跑 exp_p22） |

審查期的既有證據（未重跑，引用）：`scratchpad\p3\G2-g1-drift\`（G1 獨立／AR 誤報、單一種子測試換種子通過率）、
`scratchpad\p2\FX6\`、`scratchpad\p3\G5-dodcore\FX6.txt`（連續路徑 Y／Ŷ／G1／G3 未接通的實測）。

## 附錄 B：紅隊前自我標記的不確定處（給紅隊重推）

- §4.1 的「兩層各 α/2」是保守的 Bonferroni 分配；兩層相關時實際誤報低於 α（實測偏保守）。是否改為聯合校準（直接取
  max(S/h, M/d) 的分位）可再評估。
- AR 係數「+1 標準誤」的安全量是經驗選擇（C6 不加時 φ=0.9 誤報 0.23）；紅隊可試其他量。
- 預測力門檻 0.5、最少 20 筆：只在 6 份資料上看過（§3.6），NOT VERIFIED（真實產線）。
- G1 用快照（所有已到的化驗值）依生產列序計算；回放「當時看得到什麼」不在本輪（lifecycle §8）。
