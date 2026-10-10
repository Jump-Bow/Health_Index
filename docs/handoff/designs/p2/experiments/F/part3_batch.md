
---

## 6. P2-4 批次品質分析：IndPenSim 與自家資料可用、報告指名參數、降低正常批誤標、結果進首頁

> 來源：設計 B（全文隨附，`design_B.md`）。**本節是定稿；設計 B 中與本節不同處以本節為準**。未在本節重述的實作細節（例如 IndPenSim adapter 欄位清單、切批函式參數、精靈元件 id），照設計 B 對應章節原樣採用，章節號在每小節標出。基準 HEAD 改為 `92a666c`（設計 B 寫的 f0d2ddf 已過時），行號以函式名為準。

### 6.1 現況（設計 B §1、§2；數字由 B 的腳本產生，現場紅隊抽查 exp1／exp4 JSON 相符）

- 批次精靈只能選 TEP；IndPenSim 要自寫轉檔（`frontend/batch_wizard.py` 資料來源寫死；`adapters/indpensim.load()` 回傳的是給 L5 DTW 的 `BatchDataset`）。
- 正常批大量被標「需確認」：IndPenSim 基準 1–20、測 21–30（同為配方控制）**8/10**（`B\exp1_baseline.json`）。根因三個「算錯」：(1) 預測不可信的距離（pinv leverage）在基準批比特徵少時失真（留一可到 909，界線 3.15）；(2)「參數之間關係」（SPE）在降維後殘差空間是空的，數值只是浮點雜訊（約 1e-29）卻拿來判超限；(3) 界線用建模批自己考自己。
- 報告看不到參數；批次結果不在首頁。

### 6.2 方案比較（「需確認」批數；故障、隱性越高越好）

Q1＝設計 B 建議（SPE 改原特徵空間＋留出界線、leverage 改 PLS 潛在空間、T² 不變）。**Q1r＝本定稿採用**：Q1 但關係檢查界線先**排除離群基準批**（§6.3 第 2 點）。數字出處：IndPenSim 與合成乾淨基準的 Q1 來自 `B\exp4`、`exp8`、`exp11`；Q1r 與「基準含 40σ 離群批」兩列來自總設計者 `F\exp_f2_spe_robust.py` → `F\exp_f2_spe_robust.json`（同一夾具重跑，Q1 欄數字與 B 一致）。

| 資料 | 現況 P0 | 只改 leverage（P1，否決） | Q1 | **Q1r（採用）** |
|---|---|---|---|---|
| IndPenSim 正常 21–30 | 8/10 | 2/10 | 2/10 | **2/10** |
| IndPenSim 1–30 隨機 30 組 20/10 切分（300 次，不獨立） | 187（62%） | 80 | 80（27%） | **80（27%）**；30 組中 22 組排除了 1 批（批 7） |
| IndPenSim 故障 91–100 | 9/10 | 9 | 9（關係檢查 0 批） | **9/10**（關係檢查單獨抓到 8 批） |
| IndPenSim 操作員控制 31–60 | 27/30 | 15 | 15 | 27（其他控制方式，見 U10-Q4） |
| IndPenSim APC 控制 61–90 | 30/30 | 6 | 6 | 30（其他控制方式） |
| TEP 簡易示範乾淨回歸（`B\exp10`） | 10/15 | 2/15 | 2/15 | 2/15（基準無離群批，界線同 Q1；未另跑） |
| 合成正常 1000（乾淨基準） | 754 | 316 | 328 | **328** |
| 合成隱性鏡射 500（乾淨基準；452 批每支參數都在 ±3σ 內） | 482 | **127** | 469 | **469** |
| 合成正常 1000（基準第 3 批某特徵 +40σ） | — | — | 146 | 163 |
| 合成隱性鏡射 500（基準含 40σ 離群批） | — | — | **62**（關係檢查 0） | **429**（關係檢查 424） |

白話：
- Q1 在 IndPenSim 上關係檢查**實際上是關掉的**：基準批 7 的 pH 平均和其他 19 批差很多，它的留出殘差 3004（第二名 27）把界線撐到 3004，所有批都過得了（統計紅隊指出）。合成資料上只要基準裡混一批離群批，隱性偏移就從 469/500 掉到 62/500。
- Q1r 先把「比第二名大 10 倍以上」的基準批排除在界線計算外（模型照樣用它，畫面照樣提示它），IndPenSim 正常批不增加（2/10）、隨機切分不增加（80/300），故障批的關係檢查從 0 批變 8 批；含離群基準時隱性偏移恢復到 429/500。代價：合成正常批多 17/1000 被標（146→163）。
- 「其他控制方式」被標出（27/30、30/30）是**預期**（U10-Q4：三種控制方式當三種產品），不算誤報；P2-B3 的產品過濾會把它們標成「其他產品（不適用此模型）」，不算進需確認。
- 修正後**正常批仍有約 27%（IndPenSim 隨機切分）到 33%（合成）被標「需確認」**，遠高於名目 1%（主因是 T² 自考自）。畫面不得宣稱誤報率；建模時改為**量出並顯示**基準批輪流留出時的「需確認」比例（§6.3 第 4 點）。
- 統計誤差：10 批的 2/10，**單側 95% 上限約 51%**（全案統一用單側 95% Clopper–Pearson；設計 B 寫的 56% 是雙側 97.5%，已更正）。隨機切分的 300 次不是獨立樣本，只當方向佐證。

### 6.3 P2-B1（＝設計 B 的 B4-1）偵測修正【等裁決 U9】

照設計 B §3.1 採用，全部在 `src/health_index/batch_avm/`（`detectors/`、`health.py`、`interface.py` 不動；`tests/test_batch_avm_isolation.py` 照舊守著）。以下為定稿與【改】：

1. `config.py` 新增 `batch_heldout_folds: int = 20`、`batch_heldout_min_golden: int = 5`、【改】`batch_spe_outlier_ratio: float = 10.0`（暫定）。
2. `batch_avm/mapping.py`：
   - `BatchAvmModel` 新增 `spe_space_`（"xstar"｜"mspc"｜"none"）、`spe_lim_x_`、`heldout_spe_`、`golden_hint_`、【改】`spe_limit_excluded_`（被排除在界線外的基準批序號 tuple）。舊模型一律 `getattr(..., 預設)`。
   - `_spe_x(model, Xk)`、`_heldout_spe(Xk, r, config)`（折 f＝`i % K`，K＝`min(n, batch_heldout_folds)`）照設計 B。
   - 【改】`_robust_spe_limit(heldout, *, alpha, ratio) -> (limit, excluded_idx)`：把留出 SPE 由大到小排；當「最大／第二大 ≥ ratio」且剩下的批 ≥ 3，就排除最大那批，重複到不成立；界線＝剩下值的 `np.quantile(·, 1−alpha, method="higher")`。被排除的批**仍留在模型**，只是不參與界線。
   - `fit_batch_model()`：降維且 n ≥ 5 → `spe_space_="xstar"`、`spe_lim_x_`＝`_robust_spe_limit(...)`；`golden_hint_`＝留出 SPE 最大那批的序號、倍數、殘差最大的參數，並記 `excluded_from_limit: bool`。降維但 n < 5 → `"none"`。未降維：`mspc.k_ >= p_kept` → `"none"`，否則 `"mspc"`（行為同現況）。
   - `BatchAvmModel.domain(Xk)`、`score_batches()` 改用 `domain()`、summary 加 `spe_space`、`spe_note`、`golden_hint` 照設計 B。
3. `batch_avm/applicability.py`：leverage 改 PLS 潛在空間（`space_="pls_scores"`、`lev_limit_=3(A+1)/n`）；GPR 滿秩維持現況；其他 `space_="none"`；docstring 第 7–8 行錯誤說法改正。照設計 B §3.1 第 3 點。
4. 【改】**建模時量出並顯示「需確認」的基準比例**（統計紅隊）：`fit_batch_model` 同一組留出折（K＝`min(n, 20)`）裡，每折用其他批建完整模型（mapping＋applicability，同正式程序）評留出批，記 `golden_cv_flag_rate_`＝留出批被標「需確認」的比例與分子分母。成本：n=20 時 20 次建模（設計 B exp8 留一實測整支數秒內；精確耗時實作時量並寫 devlog，n=60 以上 NOT VERIFIED）。第 ⑦ 步顯示「用基準批輪流留出測試：{n} 批中有 {k} 批會被標『需確認』（約 {r:.0%}）。所以『需確認』不等於異常，請對照現場紀錄」。
5. `batch_avm/attribution.py::y_event_attribution()`（約 L77）與 `batch_avm/residual.py`（約 L83）的域閘改讀 `model.domain(Xk)["anomaly"]`；`domain_exit_attribution()` 未降維時的 `spe_over` 也改讀 `domain()`。
6. `frontend/batch_wizard.py`：`_bw_fit` 的 `spe_lim_ == 0` 判斷改 `summary.spe_space == "none"`；顯示 `golden_hint_`（倍數 ≥ 10 時橘字，並寫「批 7 沒有用來定關係檢查的界線」）；`_bw_detail` 不適用時寫「不適用：<原因>」；`score_figure()` 的 `ratios()` 對 None／非有限界線回 None。
7. 【改】**Ŷ 範圍規則（golden y ±5%）不改**，但畫面與設計寫明它有結構性誤標下限約 2/(n+1)（20 批約 10%，B 實測 31/300）：第 ⑦ 步說明加一句「預測超出建模時見過的範圍：基準只有 {n} 批時，正常批也約有 {2/(n+1):.0%} 會落在範圍外」。（設計 B §1.2 第 4 點寫「見 Q6」指錯題號，已更正。）

### 6.4 P2-B2（＝B4-2）IndPenSim 直接可用＋依批號切批【U10-Q4、Q5】

照設計 B §3.3 採用（`adapters/indpensim.load_process()`、`registry._BATCH_BUILDERS`／`batch_available()`、`catalog` 條目、`selection.cut_batches(batch_by=, y_rule=)`、精靈第 ④ 步批法選擇、`convert_cells` transform v2、`batch_onboarding`、`batch_analysis`）。【改】：
- **虛擬時間要標明**（現場紅隊）：IndPenSim 沒有日期，系統排在 2025-01-01 起的時間軸。批次精靈第 ①／⑧ 步、第 ⑨ 步與報告、首頁批次區塊的「開始時間」欄，資料來源是 IndPenSim 時一律加「（虛擬時間，原資料沒有日期）」；依批號切批時第 ⑨ 步與報告的第一欄改顯示批號。
- **依批號切批時可直接輸入批號範圍**（現場紅隊）：第 ①／⑧ 步在批法為「依批號」時多一組輸入「批號 從 __ 到 __」；新純函式 `bw.batch_range_to_time(name, machine, first, last) -> (start, end)`，用切批結果把批號換成時間再走原流程（不改 `do_cut` 的時間介面）。
- 91–100 標為「配方控制（含故障）」只依 repo 文件與數值欄交叉核對；Goldrick 原文**NOT VERIFIED**（U10-Q4 白話寫明）。

### 6.5 P2-B3（＝B4-4）報告指名參數、產品過濾、預測不可信時收起數字

照設計 B §3.5（`batch_cause()`、`score_test_interval` 存 cause／label、`result_summary` 卡片句、`batch_analysis.make_report` schema 2 與 `report_view` 新欄位）採用。【改】：
1. **其他產品的批不評、不進 G1／G2、不進首頁數字**（現場紅隊；與連續路徑 P0-8／T2-4 一致）：`score_test_interval` 評分後，測試批的產品（`batch_grades`）不在模型基準批的產品集合內 → `cause.conclusion="其他產品（不適用此模型）"`、`reasons=["other_product"]`，不算進「需確認」；`monitor_y_channel` 只收**同產品**的測試批的 X* 與 Y（G1／G2 序列不含其他產品）；報告加一行「另有 {N} 批是其他產品，未評」；`home_summary` 的需確認數不含它們。
2. **預測不可信時收起數字**（簡單性與現場紅隊；規則與 U6 同一題）：`cause.reasons` 含 `x_extrapolation` 或 `yhat_range` 的批，`report_view` 與第 ⑨ 步表格的「預測品質」欄寫「不可信（不顯示）」，數字只放在「工程師指標」摺疊區；其他產品的批完全不給預測值。
3. **G1 卡片與 G1 新門檻**：批次 G1 的校準長度＝這次同產品測試批數（P2-G1 的 `horizon`，見 §3.3）；卡片句「從 批 {label} 起偏{高/低}」照設計 B。測試 T-R4 **不得依賴 G1 新門檻下的特定偵測結果**：改用人工注入 +4σ 的批末 Y 階躍（大到任何合理門檻都會響）。
4. G2 卡片「只有 a／b 批可以判斷」照設計 B。

### 6.6 P2-B4（＝B4-3）自家資料（資料管理的資料版本）【U10-Q6】

照設計 B §3.4（`workspace_datasets.quality_y(name)` 從原檔＋`y_column`＋`source_row` 重讀 Y；`build()` 不改；精靈 `load_dataset` 填 Y；時間輸入以台灣時間解讀；資料管理說明文字）。【改】：
- **範圍明寫**：只涵蓋「資料管理」的資料版本；P1-M5／M7 的檔案、API 資料來源**不在範圍**（它們沒有化驗值欄）。
- `quality_y` 與 U8 的關係：若 U8 選 (b)，連續路徑也共用同一個 `quality_y`（§13），T-O2 改成依 U8 的期望值；U8 選 (a) 時 T-O2 照設計 B（連續路徑仍 NaN）。
- **搬家後仍讀得到**：P0-4 的搬移／備份（`deploy/storage.py` 約 L617 已列 `uploads` 表）要帶走原檔；新增 T-O7「用搬移工具搬到新資料夾後 `quality_y` 仍讀得到、sha256 核對通過」。

### 6.7 P2-B5（＝B4-5）批次結果進首頁【U10-Q7】

照設計 B §3.6（`batch_analysis.home_summary` 只讀 report.json、`_home_view` 加 `home-batch` 區塊、「開啟報告」一鍵直達、不改燈號與待辦數）。【改】首頁每列的需確認數旁附「測試 {n} 批」與小字「需確認不等於異常」；其他產品的批不計入（§6.5）。若 P1 UI-L2（網址）已落地，按鈕走 `_sync_url`。

### 6.8 延後項（預設不做，除非使用者在 U10 要做）

- B4-1b 新批 T² 改 F 分配界線（公式出處 NOT VERIFIED；設計 B 建議先查證）。
- B4-6 整批曲線形狀（DTW）併入「需確認」。
- B4-7 用語（等 P1 UI-G5a）；B4-8 簡易設定帶入逐步設定。

### 6.9 測試

照設計 B §6 的 T-D1～T-D13、T-I1～T-I9、T-O1～T-O6、T-R1～T-R6、T-H1～T-H4（WHY 與「拿掉會紅」照原文）。【改／新增】：

| 編號 | 測試 | WHY | 拿掉功能會紅 |
|---|---|---|---|
| T-D3（改） | 界線＝`_robust_spe_limit` 的結果；乾淨基準時等於留出 SPE 的 99% 分位（method="higher"） | 同設計 B | 改回 in-sample → 紅 |
| T-D10（改） | 合成：基準第 3 批某特徵 +40σ → `golden_hint_` 指到第 3 批與該參數、倍數 ≥ 10、`spe_limit_excluded_ == (3,)`；**隱性鏡射 100 批（5 seeds 合計 500）偵測 ≥ 80%**（F2 實測 429/500＝86%） | 一批離群基準批不能讓關係檢查失效（統計紅隊） | 拿掉排除規則 → 62/500＝12% → 紅 |
| T-D11（改） | IndPenSim（未下載整檔 skip，訊息寫明）：基準 1–20、測 21–30「需確認」≤ 3/10；91–100 ≥ 8/10；1–30 隨機 30 組（seed 20261010）總計 ≤ 35%；**`spe_limit_excluded_` 含批 7；91–100 中關係檢查單獨超限 ≥ 6 批**（F2 實測 8） | P2-4 驗收；且證明 IndPenSim 上關係檢查真的有作用 | 拿掉排除 → 關係檢查 0 批 → 紅 |
| T-D14（新） | `golden_cv_flag_rate_`：合成乾淨基準 20 批時有值、分母 20；第 ⑦ 步文字含「輪流留出」與比例 | 正常批被標的比例要量出來給人看，不能只寫「畫面不得宣稱誤報率」 | 不算 → 紅 |
| T-I10（新） | IndPenSim（U10-Q4＝a）：基準 1–20、測試 21–100 → 31–90 的 `cause.conclusion` 全為「其他產品（不適用此模型）」、不計入需確認；`y_monitor` 的 G1 序列只含 21–30 與 91–100 的批末值 | 其他產品的批混進 G1 會出現「從批 31 起偏」的假偏移（現場紅隊） | 拿掉產品過濾 → 紅 |
| T-R4（改） | G1 卡片：測試批第 5 批起批末 Y +4σ（人工注入）→ 卡片含「從 批 X 起偏高」；G2 `n_measured=1`、10 批 → 「只有 1／10 批可以判斷」 | 不依賴 G1 門檻細節，只驗卡片句與覆蓋率句 | 移除句子 → 紅 |
| T-R7（新） | leverage 超限的批：`report_view` 主表格字串不含該批 Ŷ 值、含「不可信（不顯示）」；工程師摺疊區含 Ŷ | 批次報告也要「預設收起」（U6） | 主表照印 → 紅 |
| T-I11（新） | IndPenSim 第 ⑨ 步與報告的時間欄含「虛擬時間」；`batch_range_to_time("indpensim","PEN-1",21,30)` 切出恰為批 21–30 | 假時間不能被當真；使用者能直接用批號挑批 | — |
| T-O7（新） | 搬移工具搬資料夾後 `quality_y` 仍可讀、sha256 相符 | 搬家後批次品質不能悄悄讀不到（P0-4 精神） | 搬移沒帶 uploads → 紅 |
| T-H5（新） | 首頁批次區塊文字含「測試 {n} 批」與「需確認不等於異常」；其他產品的批不計入 | 主管看數字要知道分母與意義 | — |

既有測試同步：`tests/test_batch_review_ui.py` 的 `spe_lim == 0` 分支改 `spe_space == "none"`；`tests/test_batch_mapping.py::test_highdim_projection_engages_on_wide_small_n` 改為「`spe_space` 為 xstar 時有限、為 none 時 inf」（設計 B §6）。
