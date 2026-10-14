# T7「兩段比較」讀自家資料、從產線頁帶入這條線——設計

- 日期：2026-10-14 初稿；同日依兩位獨立紅隊意見修訂（處理表 §12，自我檢討 §13）。來源：使用者 2026-10-10 畫面流程裁決 Q2（`decisions_log.md`「使用者追加裁決（2026-10-10，畫面流程設計後）」）；`designs/p1/uiflow_design_final.md` §0、§7（T7 列）、§11 Q2；`README.md` §2.2 第 20 列。
- 狀態：**修訂版**。初稿經兩位獨立紅隊（①技術正確與相容；②現場落地與簡單性）審查，兩位結論都是「修改後可行」；must 全部處理，should 處理或寫明不採的理由（§12）。依 CLAUDE.md「審核獨立性」，本檔不自我認證修訂結果；回填 `README.md`／`next_batches.md` 或寫規格前，由主代理決定是否再送一輪複審。
- 基準程式：分支 `fix/p0-2026-10`。初稿動筆時 HEAD 是 `c634464`，修訂時 HEAD 是 `406a257`（`1c55e9a` 之後只有文件 commit：`git diff --name-only 1c55e9a 406a257 -- src frontend tests` 為空）；本設計用到的程式在這段期間沒有改動。工作樹裡 13a（UI-G4b）施工中、尚未 commit（例如 `frontend/fleet.py:variable_trend_figure` 加了 `picked` 參數）；本設計不依賴它，T7-b 動工時以 13a 落地後的程式為準（§4.1）。程式一律以函式名定位。
- 量測：初稿在 `scratchpad\wave3\t7\`（M1–M12）。修訂補量在 `scratchpad\wave3\t7r\`（`git archive HEAD` 的 `src` 複本；`HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR` 指到自己的 `ws\`、`models\` 並 assert；探針確認 `health_index` 從複本載入；腳本 `scripts\p1_rules.py`、結果 `out\p1.txt`；M13、M14）。兩次都沒有 import `tests/` 底下任何模組、沒有啟動伺服器。前後核對：`data/workspace/catalog.sqlite3` sha256 是 `db4e8043…7967`，`data/models` 不存在。
- 優先順序：`decisions_log.md` 的使用者裁決 ＞ `uiflow_design_final.md` ＞ 本檔。

---

## 0. 白話摘要（給使用者）

### 要解決什麼

「歷史分析 → 時段差異比較」（以下叫「兩段比較」）是讓工程師拿兩段時間比一比、看哪些參數差最多的工具。審查時，它在 8 個日常任務的 T7「比較換線前後兩段時間」卡住兩次：

1. **只能選示範資料**：資料來源選單只有兩份 TEP 示範資料，自家的資料版本選不到；產線頁也沒有按鈕過去，要自己重選（審查報告「重選 1」）。試點那台電腦沒有示範資料，所以這一頁在試點時根本打不開（試用指南 §1.2、§9）。
2. **看完沒有下一步**：返回鍵只回「歷史分析」，回不到剛才那條產線（「死路 1」）。

設計時實際把自家資料丟進去算，又發現三件事（都是既有問題，不是新造成的）：

3. **自家資料就算選得到也算不出東西**：自家資料沒有「標好的正常段、偏移段」，現在的程式會拿「空的正常段」去比，表格全部顯示「樣本不足」。所以光把自家資料放進選單不夠，還要能**自己選兩段時間**。
4. **表格的「偏離／雜訊內」判定，算法先天判不出「偏離」**：一次比超過 2 項時永遠寫「雜訊內」，差了 145 倍也一樣（數字細節在 §1.3）。
5. **「小波法約 6 分鐘」幾乎全花在一個沒有被用到的計算上**：程式會順便把正常段也切一次段，但沒有任何畫面用到這個結果。

### 做完會怎樣

- **產線頁上方的按鈕列**（和「管理此製程的監控基準」同一列）多一顆「比較兩段時間」。一進產線頁就能按，不用等下方的完整趨勢算完。按鈕下的小字：「預設拿建模時學的正常資料，和最近一次換線（或停機）回來的那段比；也可以改選別段。只是比較，不會開待辦、不改模型。」
  - 有現役模型的線都有這顆按鈕，包括綁了資料來源（資料夾或 API）的線。
  - 資料管理「套用」的線、還沒有現役模型的線：同一個位置改成一行灰字，說明可以到「歷史分析」自己選兩段。
- **按下去，這條線的資料、模型、時段都已經帶好**：
  - 基準時段預設是「現役 v3 建模時學的正常資料（某時～某時）」。如果建模時選的正常資料太短（例如照精靈的最低要求選），這個選項會標「太短，不能當基準」，系統改預設同產品最長的一段，並寫出原因與「建模時選長一點就能用」。
  - 比較時段列出這條線各段（同產品、穩態），最新在上，標「換線回來（之前做 B）」「停機後回來」；預設是最近一次換線回來的那段。
  - 標題寫「從產線「1號反應器」帶入」，旁邊「← 回到產線：1號反應器」；結果下面有「到「1號反應器」的待辦」。
- **從「歷史分析」直接進來**：可以選資料管理的資料版本、自己選兩段。預設選第一份讀得到的資料（試點電腦沒有示範資料時，預設最新的資料版本）；選到讀不到的資料會寫出原因，不再是一片空白。
- **系統替你把關，擋下或講清楚**：兩段不是同一產品就不比；兩段重疊不比（自己比自己，會看起來沒差）；比較的資料就是模型學過的資料也不比（同樣會看起來沒差）；無效值、換線過渡、維修的資料不算；比較時段太長時只比**開頭一段**並寫明；太短時寫出至少要幾筆。
- **表格**：拿掉「偏離／雜訊內」判定（Q1），改依「差異分數」由大到小排（數字越大差越多；它不是產線頁說的「幾個正常波動」，表格下方會講清楚）。統計量預設只比平均、波動、中位數，其他收在「進階選項」。
- **圖**：畫差最多的 3 個參數（依平均、中位數挑），每個參數畫比較時段的曲線、基準時段的一般範圍，以及兩段各自的平均線；時間軸用資料時間，不用列號。
- **算得更快**：穩態偵測法、小波法不再白算正常段，示範資料從約 6 秒、約 2～6 分鐘變成 1 秒內；比較時段最多算 1,000 筆（實測約 1 秒）。

### 不變的事

偵測器數學、告警、待辦、模型、資料**一律不動**；兩段比較只讀資料、**不寫任何東西**（不存檔、不開待辦、不改模型）。畫面照舊提醒：這張表是逐個參數比，「每個參數都正常、只有參數之間關係變了」的隱性偏移它看不出來，正式判斷看健康指標。

### 要花多少

- **約 2.5 批**（您當初選的是「一小批」；初稿估 2 批；修訂後拆成三批，多出來的是紅隊找到的把關與相容問題）：
  - **T7-a 後端**（約 1 個標準批）：資料與時段選單、比較前的把關、不再白算正常段。
  - **T7-b1 畫面核心**（約 1 個標準批）：產線頁按鈕、帶入、時段選單、回產線與到待辦、各種「無法比較」的說明、表格。做完這批，T7 的「重選」「死路」就歸零。
  - **T7-b2 圖與文件**（約半批）：圖改成上面說的畫法、操作手冊與試用指南補完。
- 機器時間（本機實測，§7）：比一次通常 0.2 秒內；選穩態偵測法、小波法時約 1 秒（最多算 1,000 筆；資料不同可能更久）；產生時段選單約 0.1 秒（讀模型檔、綁資料來源的線沒有量到，NOT VERIFIED）。

### 需要您決定的（詳見 §9）

- **Q1 表格的「偏離／雜訊內」判定怎麼處理？** 建議：**這次拿掉判定，只依差異分數排序**，並寫明「這張表不判斷是不是巧合」。另一個選項是這次就換一種更嚴謹的比法（多約 1 批、要做實驗與審查）。
- **Q2 T7 排在哪裡、先做多少？** 建議：**T7-a、T7-b1 排在畫面走查（UI-W）之前**，走查一次就能把 T7 驗進去；T7-b2（圖與文件）排在 P1 最後。代價：走查晚約 2 批；走查時圖還是舊畫法（看得懂的程度差一些，不影響重選與死路）。這一題也回答 `user_choices.md`「需要再跟您確認的事」第 5 點。

設計者自己決定、不另外問您的取捨列在 §9 最後（例如「資料管理套用的線這次不做帶入」，依您 2026-10-14 的回覆「產線之後用 API 串接」）；您不同意任何一項都可以推翻。（之後：依據已被 Q-f0 (c) 取代，改列 `pending_decisions.md` H3）

---

## 1. 需求原文與現況

### 1.1 需求原文（照錄）

- **使用者 2026-10-10（畫面流程 Q2）**，選項原文：「這輪自己的項目歸零，比較功能緊接著做 (Recommended)」。選項說明（`user_choices.md` UI-Q2）：「這一輪負責的項目都做到不用重選、沒有死路；做完馬上加一個小批次，讓「兩段比較」讀自家資料、從產線頁帶入這條線；批次品質分析（P2-4）、主管數字（P2-5）照原排程。」
- **`decisions_log.md`（2026-10-10）**：「**Q2 範圍**：這一輪自己負責的項目做到「不用重選、沒有死路」；做完**緊接著**加一小批：「兩段比較」能讀自家資料版本、從產線頁帶入這條線（T7）。」
- **`uiflow_design_final.md` §7 T7 列**：「T7 比較換線前後｜1／1｜從產線頁出發要重選資料源；看完沒有下一步｜**沒有負責人**：P1-7 剩下的「時段比較讀資料版本庫、從產線頁帶入本線」→ Q2」。
- **`uiflow_design_final.md` §11 Q2**（節錄）：「T7 比較換線前後（時段比較只能選示範資料、不能從產線頁帶入，目前沒有負責人）……A（建議）：驗收改成「本批負責的項目歸零」，T7 緊接在這一批之後做一個小批次（時段比較讀資料版本庫、從產線頁帶入本線）」。同節與 §0 另列「產線頁的「資料」「比較兩段時間」分頁」為本輪不做（§4.1 記錄 T7 怎麼處理這一項）。
- **審查報告**（`review_report.txt` §4.1 表列）：「T7 比較換線前後兩段時間｜製程工程師｜部分｜步數 8｜切換畫面 2｜重選 1｜死路 1」；§4.2：「建模、批次、比較兩段時間只能選內建示範資料」；§4.3 建議產線頁分頁之一：「比較兩段時間：自動帶入本線」。
- **`README.md` §2.2 第 20 列**：「T7｜「兩段比較」能讀自家資料版本、從產線頁帶入這條線｜uiflow §0／Q2｜已裁決（Q2：緊接著做）；尚無細部設計，動工前先補設計」。
- **相關的後續裁決**：2026-10-14「P3-1-Q4」：「之後會將產線資料使用 API 做串接」→ 真實產線走即時資料流；P3-1-g（資料管理「套用」的線）不做（之後：同日 G 節 Q-f0 選 (c)「兩種都會有」，g 改成 P3-1-f 做完後再問，見 §9 開頭的例外）。2026-10-14「P3-10-Q6」：11 月測試當「試點」。2026-10-06：資料管理分段與時間線、排程用同一個停機規則（「全系統一套規則」）。
- 相關上線標準（P3-10 引用的 64 項原文 `designs/p3/sources/tree_full.txt` R4.1.2 的驗收句，節錄）：「任選本次 campaign 與上季同產品 campaign 疊圖：不經事件頁即可完成。」P3-10 §3.6 把這一項的「兩段疊圖」列為精簡版降級（should），T7 部分支援（§4.3）。

### 1.2 現況（HEAD；「路徑:函式」）

| 位置 | 現況 |
|---|---|
| `frontend/demo_app.py:_segview_view` | 頁名「比較歷史時段的差異」。資料源 `seg-dataset` 的選項＝`demo.available_datasets()`（只有 `tep_tp`、`tep`），預設 `tep_tp`；沒有選時段的地方；返回鍵 `btn-segview-home` 只回「歷史分析」。統計量預設 6 種全勾。版面在 import 時由 `_VIEWS` 迴圈建一次。 |
| `frontend/demo_app.py:_route` | `nav-segview` → `segview`、`btn-segview-home` → `analysis`（寫死，不看從哪裡來）。 |
| `frontend/demo_app.py:_segview_params` | 依資料源填參數勾選（`demo.dataset_overview(name)["x_columns"]`）；**讀不到資料時安靜地回空清單**（試點電腦沒有示範資料時，一進來就是空白的參數與選單，沒有任何說明）。 |
| `frontend/demo_app.py:_segview_run` | 呼叫 `demo.segment_view(name, method, features, stats)`；圖畫參數清單的**前 6 個**（不是差最多的），x 軸是列號；表格前 20 項，「判定」欄依 `significant_holm` 寫「偏離（Holm 顯著）」或「雜訊內」，「段」欄寫 `[起,迄)` 列號；狀態列寫「Holm 顯著 n/m」；`running=` 只鎖這個工具（G1 §1.1，op `segview`，不鎖整頁）。 |
| `frontend/workbench.py:BUSY_LABELS["segview"]` | 「比較歷史時段｜小波法約 6 分鐘、穩態偵測約 12 秒｜不鎖整頁」。 |
| `frontend/fleet.py:detail_panel` | 產線頁上方：按鈕列（`pg-actions`）只有「管理此製程的監控基準」；套用線走另一個分支（`bound_panel`，沒有按鈕列）。 |
| `frontend/demo_app.py:_open_line` | `Input(ui-line)`、`Input(line-tab)`、`State(bundle-store)`；`tests/test_line_page_l1.py:461` 以位置參數呼叫 `_open_line([1], None, bundle)`。Dash 4.4.1 依裝飾器宣告的順序傳參數（`dash/dependencies.py:compute_input_state_grouping_indices`）。 |
| `src/health_index/deploy/demo.py:available_datasets`／`_DEMO_DATASETS` | 只回 `("tep_tp","tep")`。建模精靈「示範資料」來源也用它；`tests/test_demo.py`、`tests/test_assets_demo.py`、`tests/test_workspace_datasets.py` 斷言它只有示範資料——**T7 不改它**。 |
| `src/health_index/deploy/demo.py:segment_view` | 正常段＝`golden` 規格或資料集的 `golden_mask`；比較區＝`query` 或 `drift_mask` 或「後半段」（發警告）。**另外把正常段也切一次段**（`gsegs`，輸出鍵 `golden_segments_local`），`git grep` 確認**沒有任何呼叫端讀這個鍵**。不排除無效值、不看產品、不檢查比較區比正常段長。`note` 寫「已對 N 個[參數×統計]做 Holm 校正（雜訊帶 z≈…）」。 |
| `src/health_index/preprocess/features.py:segment_drift_view` | 每個〔參數×統計〕從正常段抽 `config.w_null_reps`＝50 個「和比較段一樣長」的連續窗當對照，z＝（比較段的統計量 − 對照窗統計量的平均）÷ 對照窗統計量的標準差，巧合機率 p＝(1＋超過的次數)／51，再做 Holm 校正。比較段短於 `max(seg_min_len, int(seg_min_obs_factor·p))` 或比正常段長時整格 NaN。本檔**不改這個檔**。 |
| `src/health_index/deploy/episodes.py:direction_of` | 產線頁 L3 的「約 N 個正常波動」＝（這段平均 − 正常平均）÷ 正常基準的**逐筆**標準差。與上一列的 z 不是同一個量（§3.3）。 |
| `src/health_index/deploy/workspace_datasets.py:build` | `ws-…`（資料版本）、`st-…`（即時資料流）都讀得到，`golden_mask` 全 False、`drift_mask` 是 None（T-W1）。`st-` 一律整條讀入（`_STREAM_CACHE` 以列數當鍵，資料流長大就整條重讀）；只讀一段要用 `stream_rows(name, start, end)`。 |
| `src/health_index/deploy/data_workspace.py`（欄位對應） | 匯入時產品、機台、模式一定有值：選了欄就不可空白，沒選欄就要填固定值（「請指定機台、產品與操作模式，不能自動假設」）。 |
| `src/health_index/deploy/workspace_datasets.py:auto_golden`／`minimum_rows` | 建模精靈的最低要求＝2 × max(3 × 每段筆數, 10 × 參數數, 30)；自家資料一律「前後各半」（`acceptance.plan_fit` 的 `no_truth`），模型實際學的 `_golden_` 只有所選基準的一半。 |
| `src/health_index/deploy/monitor.py:_scorer_grades`／`STREAM_VIEW_DAYS` | 即時線的適用產品：有 `applicable_products` 就用，舊模型改用訓練列在模型資料集上的產品；產線頁即時時間線只讀最近 30 天（`STREAM_VIEW_DAYS`）。 |
| `src/health_index/deploy/demo.py:score_timeline` | 停機門檻不大於取樣間隔（`stop_gap_conflict`）時每一列都是一段、不判定換線回來；訓練列不合法（`reentry.training_rows_ok` False）時也不判定。 |
| `frontend/workbench.py:page_state`／`url_search`／`parse_search` | 兩段比較的網址是 `?page=segview`，不帶產線。 |

### 1.3 現況實測（HEAD 複本；腳本與原始輸出在 `scratchpad\wave3\t7\`、`t7r\`）

| # | 情境 | 結果 |
|---|---|---|
| M1 | 示範 `tep_tp`、`tep`，預設 132 項（22 參數 × 6 統計） | 「明顯」0／132（兩份都是）；最小巧合機率 0.0196；`tep` 最大 \|z\| 20.5、23 格超出雜訊帶，仍全部「雜訊內」 |
| M2 | 只比 2 項（1 參數 × 2 統計） | 「明顯」1／2——證明「不會出現」是比較項數與重抽次數的算術，不是資料沒有差 |
| M3 | 自家資料版本（43,200 筆 × 22 參數，A→B→A，CSV 7.7 MB）不給時段 | 正常段 0 筆、比較區＝後半段 21,600 筆；132 格全部「樣本不足」，只發一個被畫面忽略的警告 |
| M4 | 同上，自選正常段 6,000 筆、比較段 3,000 筆（回來的 A，兩個參數平均偏 1.5 個逐筆標準差） | 0.17 秒；「明顯」0／131；z 最大的是 T07 最小值 −145、T00（**沒有偏移的參數**）最小值 62。注意：這是比例 1/2 的結果；修訂後的規則會截到 1/10，T00 這種現象在 1/10 下會不會消失 NOT VERIFIED |
| M5 | 比較段（10,000 筆）比正常段（3,000 筆）長 | 132 格全部「樣本不足」 |
| M6 | 比較段含 10 筆無效值（T05） | T05 平均的 z＝None，巧合機率卻是 0.0196、標成「明顯」（只比 2 項時）——無效值會變成假的「明顯」 |
| M7 | 正常段是產品 A、比較段是產品 B | 前 4 名 z 約 106～216：產品差異被當成偏移 |
| M8 | 把重抽次數加到「足以做校正」（132 項→2,640 次） | 自家資料 3.8 秒、56／132 項「明顯」（20 個參數，但只有 2 個真的有偏移）；`tep` 2.0 秒、33／132 |
| M9 | **完全沒有偏移**的資料（同分佈前後兩段；獨立或強自相關 φ＝0.9），重抽次數照 M8 加大 | 比較段＝正常段的 1/2：40～42／132 項「明顯」；1/3：25～28；1/5：9～12；1/10：3～4；只比平均、標準差、中位數時 1/10 仍有 1～2 項。對照的「超出雜訊帶」項數：1/2 約 25、1/10 只有 0～2（單一種子） |
| M10 | 切段計算時間（22 參數，合成自家資料） | 穩態偵測法：500 筆 0.09 秒、1,000 筆 1.3 秒、1,500 筆 6.4 秒、2,000 筆 23 秒、6,000 筆 11 分鐘沒算完（約 530 MB）；小波法：500 筆 0.1 秒、1,000 筆 1.2 秒、1,500 筆 7.1 秒 |
| M11 | 示範 `tep_tp`：正常段（3,000 筆）切段 vs 比較段（300 筆）切段 | 穩態偵測法 6.55 秒 vs 0.02 秒；小波法 141 秒 vs 0.01 秒——「約 6 分鐘」幾乎全在沒人用的正常段切段 |
| M12 | 自家資料讀取與列出時段（43,200 筆） | `registry.build` 第一次 0.25 秒、之後 0.03 秒；依產品與停機分段＋標出換線回來 0.025 秒 |
| M13 | （修訂補量）既有 `tests/test_segment_view.py` 的合成資料套用新規則 | 預設每段 300 筆、10 參數：基準 300 筆，比較段截成 30 筆，少於最少 40 筆 → 會被擋下（3 條會壞）；「無 drift」那條（400 列、基準 200）截成 20 筆，同樣被擋。每段 1,000 筆時：基準 1,000、比較段截成 100 筆，去頭尾取中間切出 1 段、60 格全算得出；穩態偵測法（3 參數）切出 1 段。「無 drift」改成 2,000 列、基準 0～1,000 時切出 1 段 |
| M14 | （修訂補量）穩態偵測法、小波法時間：筆數 × 參數數（合成：隨機漫步＋雜訊） | 穩態偵測法 500／1,000／1,500 筆：22 參數 0.08／1.07／6.21 秒，44 參數 0.10／1.14／5.72 秒；小波法：22 參數 0.09／1.10／5.82 秒，44 參數 0.09／1.11／5.72 秒。這份資料上參數加倍、時間幾乎不變，筆數才是主因（與 M10 一致；但資料不同時間不同，例如 M10 的 2,000 筆 23 秒、TEP 3,000 筆 6.5 秒） |
| M15 | （讀碼換算，不是實測）建模精靈最低要求 vs 模型能不能當基準（每段 60 筆） | 10 個參數：最低 360 筆→模型學 180 筆，當基準至少要 400 筆 → 不夠；20 個參數：400→200，要 400 → 不夠；22 個參數：440→220，要 420 → 不夠；30 個參數：600→300，要 500 → 不夠。要讓模型能當基準，建模時選的正常資料約要 800～1,000 筆以上（每分鐘一筆約 14～17 小時；試用指南建議「取幾天」，通常夠） |

M8、M9 是 §9 Q1 的依據：重抽 50 次時「明顯」永遠不會出現（M1），加大重抽次數又會在沒偏移的資料上大量冒出「明顯」（M9）。根本原因是對照用的窗彼此重疊、正常段裡真正獨立的窗只有「正常段長度 ÷ 比較段長度」個，巧合機率的解析度被這個數字卡住，與重抽次數無關（推論；M9 的趨勢與此一致，嚴格證明 NOT VERIFIED）。

---

## 2. 目標與不做的事

### 2.1 目標（驗收以 W 走查的 T7 實數為準）

1. **從產線頁一鍵到兩段比較，不必重選**：資料、基準（現役模型建模時學的正常資料；太短時改同產品最長的一段並寫明）、比較時段（最近一次換線回來的段）都已帶好；預設組合必須是「能比的」。
2. **兩段比較能讀自家資料**：資料管理的資料版本（`ws-…`）可以從選單選；從綁了資料來源的線帶入時讀那條資料流（`st-…`，只讀產線頁同一個 30 天範圍）。
3. **看完有下一步**：「← 回到產線」與「到這條線的待辦」；瀏覽器上一頁照 L2 回到產線頁。
4. **不給錯的答案**：不同產品不比；兩段重疊、比較模型學過的資料不比；無效值、換線過渡、維修不算；比較時段過長只比開頭並寫明；讀不到的資料寫原因；表格不再寫做不到的「判定」，用詞不和產線頁的「幾個正常波動」撞名。
5. **不更慢**：去掉沒人用的正常段切段（M11）；穩態偵測法、小波法最多算 1,000 筆。

### 2.2 不做的事

- 不改偵測器數學（`src/health_index/detectors/`、`health.py`）、告警、待辦、啟用規則；不改 `preprocess/features.py`（比較工具的統計方法；要改列為 Q1 (d)）。
- 不新增產線頁「第四個分頁」：用一顆按鈕（理由 §3.2.1）。
- 不保存、不匯出比較結果（審查建議過「保存這次比較」「匯出差異表」；不在使用者 Q2 的範圍，列為之後可加）。
- 不支援資料管理「套用」的線從產線頁帶入（設計者決定，§9 最後；畫面用灰字指路）；不支援建模精靈「待啟用版本試算」帶入（按鈕在產線頁上方，一律帶現役模型）。
- 不改 `demo.available_datasets()`（建模精靈與三個既有測試依賴它只有示範資料）。
- 不改網址格式：兩段比較仍是 `?page=segview`（§3.2.4）。
- 不做「比較時段的最後一部分」「任選時段起訖」（只能選整段，太長時比開頭）；不做批次工具（P2-4）。
- 不改「加強檢查」「換線回來判定」任何規則；換線回來的標記只是借用同一個判斷式在選單上標字。
- 不做「換線前的那段」動態標字、不做「帶入後自動按比較」、不在表格插「雜訊帶分隔列」（理由見 §12）。

---

## 3. 設計

### 3.1 資料格式與存放

- **不新增任何存檔**。兩段比較只讀：資料（示範、資料版本、資料流）、模型檔（現役模型建模時學的正常資料）、登錄、資料來源綁定、判斷規則設定（停機門檻）。不寫 `data/workspace`、模型資料夾、待辦檔、稽核。
- **瀏覽器端新增 1 個 Store**：`seg-ctx`＝`dcc.Store(storage_type="session")`，內容 `{"pid": "<產線代號>"}` 或 None。只記從哪條產線帶入；資料、模型、時段每次依 pid 重新查（模型換版後不會拿到舊的）。分頁內重新整理仍在、關分頁即清；與「目前使用者」一樣只存在這個分頁，但機制不同：「目前使用者」是使用者自己輸入的欄位（`dcc.Input` 的 `persistence`），`seg-ctx` 是 callback 寫入的值，Dash 的 persistence 不保存 callback 寫入的值，所以要用 Store。
- **`demo.segment_view` 的回傳只加鍵**；既有鍵的意義見 §3.4.2（`query.start／end` 改為「實際比較的範圍」，`golden_segments_local` 回 None）。

### 3.2 流程

#### 3.2.1 從產線頁進來

```
產線頁上方按鈕列（fleet.detail_panel 的 pg-actions；line_detail_data 多回 compare＝demo.compare_target(...)）
   └ 〔比較兩段時間〕 id={"type":"seg-open","pid":P}      （compare.kind 是 static 或 stream 才有）
        → _open_compare：screen="segview"、seg-ctx={"pid":P}（_sync_url 推 ?page=segview 一筆歷史）
        → _segview_sources（Input：screen、seg-ctx、registry-refresh、dm-refresh）
              demo.compare_target(P) → 資料源選單＝示範＋資料版本＋（這條線的資料不在清單就補上），值＝這條線的資料（同一次輸出）
              segview-line＝「從產線「1號反應器」帶入…」＋〔← 回到產線：1號反應器〕
        → _segview_choices（Input：seg-dataset；State：seg-ctx）
              停機門檻＝demo.line_stop_gap(_REGISTRY, _DATA_DIR, P)（與 _bundle_stop_gap 同源；讀不到就明講、不列時段）
              demo.compare_choices(資料, stop_gap_minutes=…, target=compare_target 的結果) → 參數、基準、比較選單與預設、說明
   使用者按〔比較〕→ _segview_run → 先核對現役模型沒換版 → demo.segment_view(..., reference=…, query=…, bundle_path=…)
        → 結果：說明（排除了什麼、只比了哪一段）、表格、圖、〔到「1號反應器」的待辦〕
   〔← 回到產線〕 id={"type":"seg-back","pid":P} → _open_line（多一個 Input，宣告在 State(bundle-store) 之後）→ 產線頁趨勢分頁
   瀏覽器上一頁 → ?line=P（L2 既有行為）
```

- **按鈕不做成第四個分頁**（設計者裁定，可推翻）：分頁要改 `wb.LINE_TABS`、`TAB_SCREENS`、`page_state`、`url_search`、`parse_search`、`_sync_url`、`line_tabs`、`_shell_state`、T-U1、T-U3、T-U9 與部署指南的網址格式（`specs/P1-UI-L2.md` §9「新增產線頁分頁」清單），約多半批；而兩段比較本身是「歷史分析」底下的獨立工具，產線頁只需要把這條線帶過去。使用者裁決原文是「從產線頁帶入這條線」，按鈕即達成。uiflow 定稿列為「之後才做」的「比較兩段時間」分頁，由這顆按鈕取代、就此結案（§4.1）。
- **按鈕位置**：`fleet.detail_panel` 上方按鈕列，「管理此製程的監控基準」右邊。理由：這一區不需要計算、一進產線頁就看得到；下方證據區要等完整趨勢算完（試用指南：第一次打開要等、資料越多越久），而兩段比較用不到時間線。
- **出現條件**：只看 `detail["compare"]["kind"]`（`demo.compare_target`，只讀登錄、工作區使用版本與資料來源綁定，毫秒級）：`static`、`stream` 出現按鈕；`workspace`、`no_model` 出現灰字指路；`removed`、`error`、或 `detail` 沒有 `compare` 鍵（舊呼叫、測試手組的 dict）什麼都不畫。上方這一區一律是現役模型，所以不會遇到「待啟用版本試算」的混淆。
- **停機門檻衝突、模型沒記錄訓練列**：按鈕照樣出現（判斷要讀資料，不是毫秒級）；按下後在選單上方照實說明（§3.2.3），衝突時附「設定這條線的停機門檻」按鈕。

#### 3.2.2 從「歷史分析」進來

- `nav-segview`（「開始時段差異比較」）同時讓 `_open_compare` 把 `seg-ctx` 清成 None（原本的 `_route` 照舊把 screen 設成 `segview`）。
- 資料源選單＝示範資料（`catalog.describe` 標題）＋資料管理的資料版本（`workspace_datasets.options(_DATA_DIR)`，與建模精靈第①關同一份清單：標題｜機台｜資料時間｜參數數｜筆數）。即時資料流不列在這裡（沒有現成的清單函式；從產線頁帶入才會出現）。
- **預設值＝第一份讀得到的資料**：示範資料讀得到（`demo.dataset_overview` 不拋例外，與現在 `_segview_params` 同一個呼叫）就預設 `tep_tp`；讀不到就預設最新的一份資料版本；兩者都沒有就不選，選單上方寫「這台電腦沒有可以比較的資料：示範資料沒有安裝，資料管理也還沒有資料版本。」
- 讀不到的示範資料：選項標「{標題}（這台電腦沒有安裝示範資料）」並停用（`disabled`），不從選單拿掉——讓人知道為什麼選不了。
- 版面（import 時建一次）裡的資料源選項只放示範資料的標題、值為 None，**不在 import 時讀使用者的資料目錄**；進入畫面時由 `_segview_sources` 填（它的 Input 含 `screen`、`dm-refresh`，所以服務不重啟、剛在資料管理匯入的資料版本也看得到）。

#### 3.2.3 基準時段與比較時段（`demo.compare_choices`）

`demo.compare_choices(name, *, stop_gap_minutes, target=None) -> dict`：只讀、不評分。`stop_gap_minutes` 是**沒有預設值的必填關鍵字**，傳 None 拋 `TypeError`（經 `_require_stop_gap`；P1-0 addendum ③，列入 T9 的簽名檢查）。`target`＝`compare_target` 的結果（帶入時），None＝從歷史分析。

回傳 `{"params", "qmin", "ref_min", "reference": [選項], "query": [選項], "default_reference", "default_query", "notes": [說明代碼], "segment_rule": {"stop_gap_minutes", "source"}}`。每個選項 `{"key", "kind", "product", "rows": [起,迄]|None, "n", "n_ok", "start_ts", "end_ts", "reentry": {"causes","prev_products"}|None, "training": bool, "before_range": bool, "feasible": bool}`；模型選項另帶 `model_id`、`version`、`unverified`。**只回代碼與數字，中文句子與選項文字一律由畫面層組**（時間照 `wb.shown_time` 的規則；P1-6 B D-6 同一做法）。`key` 是字串：`"model:<模型 id>"`、`"truth_golden"`、`"truth_drift"`、`"rows:<起>:<迄>"`。

**最少筆數**（兩處共用一個算式）：`qmin`＝`seg_trim_head + seg_trim_tail + max(seg_min_len, int(seg_min_obs_factor × 參數數))`（與 `segment_drift_view` 的 `min_obs` 同一個算式；10～20 個參數 40 筆、22 個參數 42 筆）；`ref_min`＝`SEG_COMPARE_MAX_RATIO`（10）× `qmin`（基準要是比較段的 10 倍以上，§3.2.5 第 7 步）。`n_ok`＝這段穩態、而且預設參數都是有效值的筆數；比較選項要 `n_ok ≥ qmin`，基準選項要 `n_ok ≥ ref_min` 才算「夠長」（`feasible`）。參數以預設（全部）計；使用者之後少勾參數只會讓門檻變低或不變，比較時第 9 步再核一次。

| 情境 | 段落怎麼切 | 基準選項（預設） | 比較選項（預設） |
|---|---|---|---|
| 從產線帶入、靜態線（資料＝模型的資料集） | **與時間線同一套**：`demo._timeline_scope(bundle, frame, bundle.window, stop_gap)`，門檻＝這條線的有效值；段號 −1（別的產品、換線過渡、維修）不列 | ①「現役 vN 建模時學的正常資料」：`len(_golden_)`（有效列）≥ `ref_min` 時是第一項且**預設**；不夠時**停用**並寫原因、不當預設。②各段（只列夠長的）。模型不夠長時，預設＝同產品（與預設比較時段同產品）、最長、夠長、不是預設比較時段的那段；都沒有就不預設＋說明 | 各段，新到舊；用 `reentry.segment_bounds` 標「換線回來（之前做 B）」「停機後回來」「換線過渡或維修後回來」；含訓練列的段標「建模用的那段」。**預設＝最新的換線回來段**；沒有就最新一段非建模段；都沒有就不預設（只有建模用的那段時寫明） |
| 從產線帶入、即時資料流線（資料＝`st-<資料流>`） | **只讀產線頁同一個範圍**：資料流最後一筆的資料時間往前 `monitor.STREAM_VIEW_DAYS`（30）天（`workspace_datasets.stream_tail`，§5）；`segment_starts`／`segment_ids`，適用＝與自動監控同一規則的產品（`monitor._scorer_grades`）＋穩態 | 同上（模型選項的建模資料時間取自模型資料集的訓練列；讀不到寫「未記錄」） | 同上，但沒有「建模用的那段」（資料流不含建模資料，P1-6 B D-7）；範圍內第一段若開始於範圍之前，標「開始於顯示範圍之前」、不標換線回來（與產線頁把它計入「範圍之前開始」同一態度） |
| 從歷史分析、示範資料 | `segment_starts`／`segment_ids`（全系統停機門檻）；只列穩態、夠長的 | 「示範資料標示的正常基準段」**（預設）**＋各段 | 「示範資料標示的已知偏移段」**（預設；沒有就最新一段）**＋各段 |
| 從歷史分析、資料版本（`ws-`） | `segment_starts`／`segment_ids`，門檻＝全系統值（畫面層用 `policy.resolve(_DATA_DIR, "stop_gap_minutes", None)` 取得，選單下方寫明「依全系統停機門檻 N 分鐘分段」；與 `_bundle_stop_gap` 的「未綁產線」同一種揭露）；只列穩態、夠長的 | 各段（**預設＝最早一段夠長的**） | 各段，新到舊（**預設＝與基準同產品、不重疊的最新一段**；沒有就寫「這份資料只有一段同產品、夠長的穩態資料，沒有第二段可以比」） |

照 `score_timeline` 的順序處理兩個「不判定」的情況：

- **停機門檻衝突**（`stop_gap_conflict(frame, stop_gap_minutes=…)` 不是 None）：不列任何時段（否則每一列都是一段，43,200 筆就是 43,200 個選項而且全部太短）；`notes` 加 `stop_gap_conflict`（帶取樣間隔、門檻、來源；畫面用 `stop_gap_conflict_message` 原句，帶入時附 `wb.stop_gap_button(pid, "segview")`）；基準只留模型。
- **訓練列不合法**（靜態線、`reentry.training_rows_ok` 為 False）：照列時段，但不標「換線回來」「建模用的那段」，也無從檢查比較時段是不是模型學過的資料；`notes` 加 `no_training_rows`。

其他：

- **選項數量上限**：每個選單最多列最新的 `SEG_MAX_OPTIONS`＝100 段；更早的段數寫在 `notes`（`older_hidden`）。太短沒列出的段數寫在 `notes`（`short_hidden`，含門檻）。
- **產品是匯入時填的固定值**（資料版本的欄位對應沒有產品欄）：`notes` 加 `product_declared`（灰字一次：「這份資料的產品是匯入時填的固定值（A），系統分不出真的換了產品；請自己確認兩段是同一產品。」）。這時選單只會出現「停機後回來」「換線過渡或維修後回來」，不會有「換線回來（之前做 B）」。
- 換了資料源（不是帶入的那份）時，「現役 vN…」選項消失（模型的參數不一定在這份資料裡），帶入說明改成「已改選其他資料」（§3.3）。

#### 3.2.4 網址與上一頁

- 不改網址格式。兩段比較仍是 `?page=segview`；產線來源存在 `seg-ctx`（session）。重新整理：留在兩段比較、仍記得是哪條線。上一頁／下一頁：L2 既有行為，`seg-ctx` 不跟著網址變（往回走到兩段比較時，看到的是最後一次帶入的線；W 走查確認，NOT VERIFIED）。
- 側欄：從產線帶入時仍亮「歷史分析」（`wb.PARENTS["segview"]="analysis"` 不改；網址是 `?page=segview`、工具屬於歷史分析，標題區已寫「從產線「A」帶入」）。這與 L2「帶線的待辦、版本分頁當產線頁處理」不同，刻意的；W 走查記錄會不會讓人迷路。
- 新的導覽 callback `_open_compare`、`_open_line` 新的觸發者 `seg-back`：同一批加進 `tests/test_line_page_l2.py` 的 `_CASES` 與 `_NAV_WRITERS`（L2 規格 §5 常設規則 M41）。

#### 3.2.5 比較前的把關（`demo.segment_view` 新路徑，依序）

1. **自家資料沒選時段**（`ws-`／`st-`、沒給 `reference` 也沒給 `golden`）→ 擋下：「自家資料沒有標示正常段和偏移段，請在上方選「基準時段」和「比較時段」。」（取代 M3 的 132 格「樣本不足」）。
2. **取兩段的資料**：基準 `model` → 載入模型（`bundle.load`，指紋驗證照舊）取 `bundle.health._golden_`（實際送進 `HealthIndex.fit` 的正常資料，欄序＝`bundle.x_columns`；P2 設計 §5 `out_of_range_params` 也用它當正常基準，Rule 11）；`rows:` → 這份資料的那幾列；`truth_*` → 原本的 `golden_mask`／`drift_mask`。**資料流（`st-`）不呼叫 `registry.build`（會整條讀入），只用 `stream_rows` 讀兩段**。參數＝勾選的參數 ∩（基準是模型時）模型的參數；比較資料缺模型的參數 → 擋下並列出缺哪些。
3. **兩段不得重疊**：基準是一段時，兩段列範圍有交集 → 擋下（等於拿資料的一部分和它自己比，差異系統性偏小，看起來「沒差」）。基準是模型時，比較段和模型的 `training_rows` 有交集（只有靜態線、而且訓練列合法時查得到）→ 擋下並寫出重疊幾筆（比較的就是模型學過的資料，同樣看起來「沒差」）。選擇擋下而不是只提醒：§8.2「不得用沒有差異暗示健康」。
4. **同一產品**：基準是模型 → 比較段的產品要在模型適用產品內（靜態線 `model_grades_of`、資料流 `_scorer_grades` 同一規則）；基準是一段 → 兩段的產品要相同（各自只有一個產品）。不同 → 擋下（M7）。產品無法確認（模型沒記錄適用產品、資料沒有產品欄——自家資料一定有產品欄或固定產品，不會走到這裡）→ 照比，`notes` 加 `product_unknown`（橘字）。
5. **排除換線過渡與維修**：資料有 `mode` 欄時，只留穩態（與 `workspace_datasets.applicable_mask` 同一規則）；計數寫出。
6. **排除無效值**：選定參數任一欄是 NaN 的列，兩段都排除；逐參數寫出筆數（M6：不排除會造出假的「明顯」）。
7. **比較時段的長度上限**：比較段（排除後）超過基準（排除後）的 **1/10** → 只取開頭 ⌊基準÷10⌋ 筆。理由：M5（比基準長就整格算不出）、M9（比例 1/2 時，沒偏移的資料有 25 格超出雜訊帶；1/10 時 0～2 格，單一種子、NOT VERIFIED 於真實資料）。開頭＝換線回來之後最先的那段，正是本專案重點監看的時期（CLAUDE.md「重點監看…re-entry 期」）；但開頭也含回來後的調整期，差異可能來自調整而不是偏移，說明句寫明。設計者裁定、可推翻（§8、§10）。
8. **穩態偵測法、小波法的筆數上限**：比較段再上限 **1,000 筆**（`SEG_CPD_MAX_ROWS`；M14：22、44 個參數都約 1.1 秒；1,500 筆約 6 秒、2,000 筆在 M10 要 23 秒，資料不同差很多，所以留 5～10 倍餘裕）。去頭尾取中間法不受此限。
9. **最少筆數**：比較段（截短後）至少 `qmin` 筆；不夠時：基準 < `ref_min` → 寫「基準時段太短」（因為第 7 步的 1/10 上限，基準不到 `ref_min` 時比較段一定不夠，這時該改的是基準）；否則寫「比較時段太短」。都寫出差多少。
10. **計算**：沿用 `features.detect_steady_segments`（只切比較段）與 `segment_drift_view`（基準＝排除後的資料）、`segment_statistics`；不改它們、不改重抽次數。穩態偵測法、小波法在比較段上切不出任何穩態段 → 擋下：「這段資料用{方法}找不到穩態段，請改用「去頭尾取中間」或選較長的時段。」（不回一張空表格）

**舊呼叫（不給 `reference`；示範資料、`tests/test_segment_view.py` 的合成資料）一樣套用第 2～10 步**（一套規則，Rule 2；第 1 步只對自家資料）：示範 `tep` 的比較段因此從 300 筆變 60 筆，畫面寫明。既有 4 條測試的合成資料因此不夠長，改期望值並寫原因（§6.1；M13 已驗證改後的資料夠）。T7-a 單獨先落地時，舊畫面只顯示 `note`：`note` 會照實寫出截短與排除（§3.4.2），不會悄悄只比 60 筆。

#### 3.2.6 不再白算正常段

`segment_view` 不再對正常段呼叫 `detect_steady_segments`（`golden_segments_local` 回 None）。對照用的窗本來就直接從原始資料抽（函式註解「drift view 用 raw 窗、非此段」），結果逐位不變（T-SC7 鎖住）。

### 3.3 畫面文字原文

（G5a、G5b 會先把這一頁的研究用語換成白話；以下新字串已照 `uiflow_design_B.md` §1.2 的用語表與 Q3「產線」寫。實作時若 G5a 的 `wb.TERMS` 用字不同，以 `wb.TERMS` 為準。統計量一律寫中文名稱：平均、波動（標準差）、最小、最大、全距、中位數。）

**產線頁**
- 按鈕（`wb.compare_button(pid)`，id 與文字單一來源）：「比較兩段時間」
- 按鈕下小字：「預設拿建模時學的正常資料，和最近一次換線（或停機）回來的那段比；也可以改選別段。只是比較，不會開待辦、不改模型。」
- 套用線（`detail_panel` 套用線分支，告警列下方）灰字：「這種產線（資料管理套用的版本）不能直接帶入兩段比較；可以到「歷史分析 → 時段差異比較」選這份資料版本，自己選兩段。」
- 沒有現役模型的線（按鈕列）灰字：「這條線還沒有現役模型，不能直接帶入兩段比較；可以到「歷史分析 → 時段差異比較」選資料版本，自己選兩段。」

**兩段比較頁：標題區**
- 從產線帶入：「從產線「{名稱}」帶入：基準預設用現役 v{N} 建模時學的正常資料。」＋主要按鈕「← 回到產線：{名稱}」；原本的「← 歷史分析」（同一個 id `btn-segview-home`）改成不顯眼的次要連結樣式。
- 帶入後改選別份資料：「已改選其他資料（不是產線「{名稱}」的資料）。」只留「← 回到產線：{名稱}」，不顯示「到…的待辦」。
- 帶入的線讀不到：「讀不到產線「{代號}」的資料：{原因}。可以在下方自己選資料與時段。」（原因直接用 `WorkspaceDataUnavailable.text(...)` 或登錄的錯誤，不改寫）
- 停機門檻讀不到（`PolicyUnreadable`）或登錄找不到這條線（`ValueError`）：「讀不到這條線的停機門檻：{原因}。這次不列出時段（不改用預設值）。」（與 `_run` 同一態度）
- 選的資料讀不到：「讀不到這份資料：{原因}。請改選其他資料。」
- 沒有任何資料：「這台電腦沒有可以比較的資料：示範資料沒有安裝，資料管理也還沒有資料版本。」

**選單**
- 標籤：「基準時段（當作正常的那段）：」「比較時段（要檢查的那段）：」
- 選項：
  - 「現役 v{N} 建模時學的正常資料（{起}～{迄}，{n:,} 筆）」；模型是「啟用為現役（效能未驗證）」時接「（效能未驗證）」；查不到建模資料的時間時括號寫「建模資料的時間：未記錄，{n:,} 筆」。
  - 太短（停用）：「現役 v{N} 建模時學的正常資料（只有 {n:,} 筆，太短，不能當基準；至少要 {m:,} 筆）」
  - 「示範資料標示的正常基準段（{起}～{迄}，{n:,} 筆）」／「示範資料標示的已知偏移段（…）」
  - 一般段：「{產品}｜{起}～{迄}｜{n:,} 筆」，後面依情況加「｜換線回來（之前做 {B、C}）」「｜停機後回來」「｜換線過渡或維修後回來」「｜建模用的那段」「｜開始於顯示範圍之前」
- 選單下方說明（依 `notes` 代碼，`wb.SEG_NOTES` 一個代碼一句）：
  - `stop_gap_conflict`：`stop_gap_conflict_message` 原句＋「這樣每一筆都會被當成一段，沒有時段可以比較。」＋（帶入時）「設定這條線的停機門檻」按鈕
  - `no_training_rows`：「這個模型沒有記錄建模用了哪些資料，所以無法標出哪段是換線回來、哪段是建模用的，也無法檢查比較的資料是不是模型學過的。」
  - `model_too_short`：「建模時選的正常資料太短（模型只學了 {n:,} 筆，當基準至少要 {m:,} 筆），所以基準預設改成「{預設選項}」。建模時選長一點（約 {2m:,} 筆以上）就能用模型當基準。」
  - `no_reference`：「這份資料沒有夠長的正常資料可以當基準（至少要 {m:,} 筆）。」
  - `only_training`：「這條線的資料只有建模用的那段，還沒有新的資料可以比。」
  - `single_segment`：「這份資料只有一段同產品、夠長的穩態資料，沒有第二段可以比。」
  - `short_hidden`：「另有 {k} 段太短（少於 {m} 筆）沒有列出。」
  - `older_hidden`：「更早的 {k} 段沒有列出（只列最近 100 段）。」
  - `stream_range`：「只列最近 {30} 天的資料（與產線頁同一個範圍）；更早的資料目前不能在這裡比較。」
  - `global_stop_gap`：「時段依全系統停機門檻 {N} 分鐘分段（資料中斷這麼久以上就算停機、分成兩段）。」
  - `product_declared`：（§3.2.3 原句）

**比較結果上方（說明，依 `segment_view` 的 `notes` 代碼出現）**
- 比較的是什麼：「比較的是：{資料標題}｜基準：{基準標籤}｜比較：{起}～{迄}（{n:,} 筆）｜方法：{方法白話名}」
- 長度上限：「比較時段排除後有 {n:,} 筆，超過基準（{nref:,} 筆）的十分之一，只比較開頭的 {k:,} 筆（{起}～{迄}）。基準要比比較時段長很多，差異分數才可信。開頭是換線（或停機）剛回來的時期，差異可能來自回來後的調整，不一定是偏移。」
- 方法上限：「穩態偵測法與小波法最多算 1,000 筆（再長會算很久），只比較開頭的 1,000 筆；要比較更長的時段請用「去頭尾取中間」。」
- 無效值：「排除了 {k} 筆有無效值的資料（{參數} {c} 筆、…），兩段都只用有效的資料。」
- 換線過渡與維修：「排除了 {k} 筆換線過渡或維修的資料。」
- 產品無法確認（橘字）：「無法確認兩段是同一個產品（{這個模型沒有記錄適用的產品／資料沒有產品欄}）；請自己確認，不同產品本來就不一樣，會被當成差異。」
- 警語（`demo.SEG_RELATION_NOTE`，單一來源，`note` 與畫面共用）：「這張表逐個參數比；「每個參數都正常、只有參數之間關係變了」的偏移它看不出來，正式判斷請看這條線的健康指標與待辦。」

**擋下（不算，寫原因）**
- 不同產品：「兩段不是同一個產品（基準：{A}，比較：{B}），不能比較：不同產品本來就不一樣，會被當成偏移。請選同一產品的兩段。」
- 重疊：「兩段有重疊，不能比較（等於自己比自己，會看起來沒差）。請選不同的時段。」
- 模型學過的資料：「比較時段裡有 {n:,} 筆是模型建模時學過的資料，不能和模型的正常資料比（會看起來沒差）。請選別段，或把基準改成一段時間。」
- 自家資料沒選時段：「自家資料沒有標示正常段和偏移段，請在上方選「基準時段」和「比較時段」。」
- 比較時段太短：「比較時段排除後只剩 {n} 筆，至少要 {m} 筆（頭尾各去掉 10 筆後，還要不少於 20 筆，也不少於參數的數量）。請選較長的時段。」
- 基準太短：「基準時段太短：只有 {n:,} 筆，至少要 {m:,} 筆才能當比較的基準。請改選「現役 v{N} 建模時學的正常資料」或更長的一段。」（基準本身就是模型、或沒有模型選項時，第二句改「請改選更長的一段。」）
- 切不出穩態段：「這段資料用{方法白話名}找不到穩態段，請改用「去頭尾取中間」或選較長的時段。」
- 缺參數：「這條線的資料沒有模型用到的參數：{清單}。」
- 現役換版：「現役版本已變更為 v{M}，請重新選擇基準。」
- 前綴：擋下時狀態區寫「無法比較：{上面那句}」（取代現在的「❌ 分析失敗：」；非預期的例外仍寫「分析失敗：{訊息}」）。

**表格（依 Q1；以下是建議 (a)）**
- 欄：「參數｜統計｜差異分數（越大差越多）」；比較時段被切成多段時（穩態偵測法、小波法）才多一欄「比較時段」（資料時間起訖；只有一段時起訖已寫在「比較的是」那一行，不重複 20 次）。
- 差異分數寫「偏高 3.2」「偏低 145」；算不出的寫「資料不夠」，排最後。依絕對值由大到小，列前 20 項。
- 表格下方：「差異分數＝比較時段的這個數字，和基準裡同樣長度的片段相比，差了幾個「片段之間的一般差距」。它不是產線頁說的「幾個正常波動」：比較的筆數越多，分數會越大；也沒有算進不同批生產之間本來就有的差異。所以分數大不一定有問題，這張表只用來找「先看哪幾個參數」，不判斷差異是不是巧合。正式判斷請看這條線的健康指標與待辦。」
- 狀態列不再顯示「顯著 n/m」「雜訊帶」；表格與狀態區不出現「偏離」「雜訊內」「明顯」「Holm」「顯著」「正常波動」。

**進階選項**（`html.Details`，預設收起，標題「進階選項（分段法、參數、統計量）」）
- 主畫面只留「資料」「基準時段」「比較時段」與〔比較〕。
- 進階選項裡：分段法（預設「去頭尾取中間」）、參數勾選（預設全選）、統計量（**預設只勾平均、波動（標準差）、中位數**；最小、最大、全距要自己勾，旁邊小字「最小、最大、全距容易被單一尖峰影響，排名容易誤導」）。

**圖（T7-b2）**
- 標題：「差最多的 3 個參數（依「平均」「中位數」的差異分數挑）」；這兩項都沒勾時改「依所選統計量的差異分數挑」。
- 每個參數一小張（上下排列）：藍線＝比較時段；灰底＝基準時段單筆資料的一般範圍（平均 ± 3 個波動，和產線頁同一種畫法；不是規格界限）；灰色虛線＝基準平均；藍色短實線＝比較時段平均。讓「整段往上或往下移」看得出來——差異分數很大時，曲線常常還在灰底裡，靠兩條平均線看出差別。
- x 軸：資料時間（`cw.axis_time_title(...)`，與產線頁同一規則）；示範資料沒有真實時間時照資料的時間欄顯示。
- 畫法沿用產線頁「看這個參數的趨勢」（`fleet.variable_trend_figure` 的範圍帶與圖例寫法，L3；13a 落地後的版本）；必要時抽出共用小函式，不改它現有的輸出。
- T7-b1 期間圖照舊（`traces` 的前 6 個參數、列號；`query.start／end` 已是實際比較的範圍），只把標題的研究用語照 G5a 換掉。

**下一步**
- 「下一步：」＋按鈕「到「{名稱}」的待辦」（id `{"type":"ui-events","pid":P,"source":"seg"}`，沿用 `_events_for_line`：source 不是 `tab`／`inc:` → 篩選「待處理」）。只在從產線帶入、而且選的資料就是那條線的資料時出現。

**歷史分析頁卡片**（`_analysis_view`「這段資料與基準差在哪裡？」）
- 說明改：「選一份資料（示範資料或資料管理的資料版本）與兩個時段，比較參數的曲線、平均與波動，找出差最多的參數。也可以從產線頁的「比較兩段時間」直接帶入那條線。」

**計算中提示**（`wb.BUSY_LABELS["segview"]`）
- 改為「比較兩段時間｜通常幾秒內；穩態偵測法、小波法較慢，時段長時只算開頭 1,000 筆｜不鎖整頁」，出處註解改 T7 量測（M14）。仍只鎖這個工具（page_lock 維持 False）：G1「長計算才不鎖整頁」的理由（6 分鐘）已不適用，但這個工具的時間隨資料而變、沒有保證的上界，刻意維持不鎖整頁；同批把 `tests/test_ui_common_g1.py` T-K4 的 docstring 改成這個理由（只改說明，不改斷言）。G5a 若已把方法選項寫成「小波法（較慢，約 6 分鐘）」，同批改成「小波法（較慢）」。

### 3.4 舊資料與舊行為相容

#### 3.4.1 舊資料
- 沒有新存檔、沒有格式變更；資料版本、資料流、模型檔、待辦檔都只讀。
- 舊模型沒有 `applicable_products`、`training_rows`（示範舊模型）→ 產品無法確認 → 照比、橘字提醒；不判定換線回來（`no_training_rows`）。
- 所有 `HealthIndex` 擬合時都會設 `_golden_`（`health.py` `fit`）；載入舊模型照舊做指紋驗證，失敗照實寫「分析失敗」。
- 帶入的線的資料版本找不到（換了資料夾、被刪）→ 寫 `WorkspaceDataUnavailable` 的原因，不退回別的資料（與建模精靈、產線頁同一態度）。

#### 3.4.2 `segment_view` 回傳
- 新關鍵字：`reference=None`（`{"kind":"model","model_id"}`、`{"kind":"rows","start","end"}`、`{"kind":"truth"}`）、`bundle_path=None`；`query` 沿用（`(起,迄)`）。
- `query`：`start`／`end` **改為實際比較的範圍**（截短後；沒截短時與原本相同）——原意就是「比較區」，截短後比較區就是這一段；`segments`、`n_segments` 不變。加 `requested`（[起,迄]）、`capped`（None 或 `{"reason": "ratio"|"method", "n": 要求筆數, "k": 實際筆數}`）、`dropped`（`{"invalid": {參數: 筆數}, "nonsteady": n}`）、`start_ts`、`end_ts`、`product`。
- `reference`：`{"kind", "model_id", "label_code", "n_selected", "n_used", "dropped", "rows": [起,迄]|None, "start_ts", "end_ts", "product"}`。
- `notes`：說明代碼清單（`{"code": "ratio_cap", "n", "nref", "k"}`、`{"code": "method_cap", "k"}`、`{"code": "invalid", "by_param"}`、`{"code": "nonsteady", "n"}`、`{"code": "product_unknown", "why"}`）；中文句子由畫面層組（時間用 `wb.shown_time`）。
- `note`（既有鍵，舊畫面讀它）：改成 `SEG_RELATION_NOTE`＋只含筆數、不含時間的摘要，例如「只比較了比較時段開頭的 60 筆（要求 300 筆；基準 600 筆的十分之一）。排除了 10 筆有無效值的資料。」；**拿掉 Holm 校正那一句**（Q1 (a)）。T7-b1 起畫面不再顯示 `note`，改顯示 `notes` 組出的句子＋`SEG_RELATION_NOTE`。
- `trend`（T7-a 就算好，T7-b2 畫）：依 §3.3 圖的規則挑出的 3 個參數 `{參數: {"t": [資料時間], "v": [值], "ref_mean", "ref_sd", "q_mean"}}`（比較段降採樣 ≤ 400 點；基準的平均與標準差用排除後的全部基準資料）；另回 `trend_basis`：`"location"`（依平均、中位數挑）或 `"all"`。
- 原有 `traces`（比較區逐參數、列號 x，範圍＝實際比較的範圍）保留（相容；T7-b2 起畫面改用 `trend`）。
- 舊鍵 `golden`（runs、n）在基準是模型時 `runs`＝[]、`n`＝基準筆數。`drift` 的 `significant_holm`、`n_significant`、`chance_band_z` 照算照回（相容），畫面不再顯示。

#### 3.4.3 示範資料的行為差異（照實寫進 devlog）
- `tep_tp` 預設：基準 3,000 筆、比較 300 筆＝剛好 1/10，**比較內容不變**；穩態偵測法約 6 秒 → 1 秒內、小波法約 2～6 分鐘 → 1 秒內。
- `tep` 預設：基準 600 筆、比較 300 筆 → 只比較開頭 60 筆（畫面寫明；22 個參數的最少筆數是 42，夠）。
- 畫面的統計量預設從 6 種改成 3 種（後端預設不變）；表格（Q1 (a)）不再有「偏離／雜訊內」欄。

### 3.5 稽核

- 兩段比較**不寫任何東西**，沒有稽核紀錄要加。按鈕與頁面文字都寫「只是比較，不會開待辦、不改模型」。
- 可追溯性靠畫面：結果上方「比較的是：資料標題｜基準｜比較起訖與筆數｜方法」，截圖即可說明當時比的是什麼。
- 不記「誰看過」：與產線頁、歷史分析其他工具一致。

---

## 4. 與其他批次、設計的關係（不重複）

### 4.1 P1 剩餘批次

| 批次 | 關係 | 處理 |
|---|---|---|
| 13a UI-G4b（工作樹施工中） | 資料管理檢查報告看單一時段的參數排行（`demo.window_detail`）；T7 是兩段的逐參數統計比較。13a 給 `fleet.variable_trend_figure` 加了 `picked` 參數 | 沒有計算交集。用詞分開：G4b「參數排行」、T7「差異分數」。T7-b2 沿用範圍帶畫法時以 13a 落地後的版本為準，不動 `picked` |
| 15 P1-6 C2 | 首頁「換線回來觀察中」（資料流線） | 無交集 |
| 15a P3-9-1 | 刪舊頁首死碼（其中有一個沒掛上的 `nav-segview`）；真正掛上的 `nav-segview` 在歷史分析卡片 | T7 只用掛上的那顆；P3-9-1 先做不影響 |
| 15b R0.4.1-a | 狀態色碼集中；GAP-R0.4.1 §「20 T7」：「T7 新加的顏色由靜態檢查擋」 | T7 新顏色（藍線、灰底、橘字）一律用 R0.4.1-a 的色調常數，不寫十六進位 |
| 16、17 G5a／G5b | 會把這一頁的 golden、Holm、SPE、trim／ssd／wavelet 換白話、「製程」換「產線」 | T7 排在其後；新字串直接用白話與「產線」；被 G5a 掃描測試（T-G1～T-G3）自動涵蓋。小波法「約 6 分鐘」由 T7-b1 改字 |
| 17a 補測試與小修 | 無交集 | — |
| 17b P3-7-a | P3-7 設計 §「T7（兩段比較）：自己的計算、無；若需要沿用，用 `compute_cache.cached`」 | T7 不用快取（比一次 0.2 秒內） |
| 17c R2.2.4-a、17d R2.3.1 | 無交集 | — |
| 18 UI-W | 走查 8 個任務；T7 是其中之一 | Q2 |
| 19 清理 | 移除 `"results"` 舊名、`with_timeline=True` 等 | T7 的按鈕在 `fleet.detail_panel`，不碰 `_run` 狀態區；以函式名 rebase，不衝突 |
| uiflow 定稿 §0、§11 Q2「產線頁的「比較兩段時間」分頁」 | 列為本輪不做、之後再說 | **由 T7 的按鈕取代，結案**（理由 §3.2.1）；「資料」分頁不在 T7 範圍，維持原狀 |

### 4.2 P2 各批

| 批次 | 關係 | 處理 |
|---|---|---|
| P2-Q2 越域列出超出的參數 | 也用 `bundle.health._golden_` 當正常基準（`out_of_range_params`），但看的是單一窗 | 同一個正常基準來源（Rule 11）；不共用函式（用途不同） |
| P2-B4 批次用自家資料 | 批次工具的資料源也要加資料版本 | 都用 `workspace_datasets.options()`，不另寫清單函式；T7 不碰批次工具 |
| P2-K、N、G、S | 無交集 | — |

### 4.3 P3 與缺口設計

| 設計 | 關係 | 處理 |
|---|---|---|
| P3-10 R4.1.2★「任選兩段 campaign 疊圖」（精簡版降 should） | T7 的「基準時段＝一段」＋圖（比較曲線疊基準範圍）部分達成：不經事件頁、從產線頁可完成「本次 vs 上次同產品」 | P3-10 盤點時把 T7 的測試列為 R4.1.2 這一小項的證據；「疊圖」嚴格說是兩條曲線疊在一起，T7 是曲線疊範圍帶——照實標「部分」 |
| GAP-R1.1.3.1 標籤來源與「第幾次生產」（`sources.run_numbers`、`workspace_datasets.production_runs`；草稿在工作樹） | 該設計說 R4.1.2「任選兩段疊圖」要用 `production_runs`。兩者的「一段」不同：「一次生產」**不因停機或模式改變而分開**（該設計 J1）；T7 的「一段」依全系統停機規則**會分開** | T7 維持停機分段（與時間線、換線回來判定同一套，2026-10-06 裁決）。若 R1.1.3.1 先落地，T7 選項文字可加「第 N 次生產」（依段起點列查 `run_numbers`；一次生產可能對到 T7 的幾段）；不在本批，避免依賴未排程的批 |
| P3-1 已知事件標記、P3-1-f | 無交集（T7 不標事件） | — |
| P3-7 計算快取 | 見 4.1 17b | — |
| P3-9-2 型別關卡 | T7 新程式要過型別比對（淨新增 0） | — |
| GAP-R2.1.1、R2.2.4、R2.3.1、R1.1.2.3、N3、N11 | 無交集 | — |

---

## 5. 實作批次

每批照 `batch_protocol.md`：先寫測試（紅）→ 實作 → 只跑受影響的測試 → commit 前全套一次 → 型別淨新增 0 → 變異 → ≥2 視角獨立複審 → devlog／狀態表 → commit（不加 [verified]）。

### T7-a 後端：資料、時段、把關、不白算（約 1 個標準批）

- **範圍**：
  - `demo.compare_target(registry_path, models_dir, data_dir, pid) -> dict`：`{"kind": "static"|"stream"|"workspace"|"no_model"|"removed"|"error", "pid", "name", "dataset", "bundle_path", "model_id", "version", "unverified", "reason"}`。判斷順序：讀登錄（失敗→error）→ 已移除 → `ReplayWorkspace.head` 有使用版本或無法判斷 → workspace（含套用＋綁資料來源的 D2b 線）→ 沒有現役模型 → no_model → `SourceCatalog.binding_for(policy.line_ref(p))` 有綁定 → stream（`dataset＝workspace_datasets.stream_dataset_name(binding["stream_id"])`）→ 其餘 static（`dataset＝cur["dataset"]`）。`unverified`＝`activation.is_unverified(cur)`。唯讀。
  - `demo.compare_choices(name, *, stop_gap_minutes, target=None) -> dict`：§3.2.3。`stop_gap_minutes` 必填、無預設、`_require_stop_gap`。即時線的適用產品呼叫 `monitor._scorer_grades(bundle, {"kind": "model", "record": 現役紀錄}, bundle.window)`（函式內 import，避免循環；跨模組用既有私有函式有前例：`acceptance` 用 `demo._timeline_scope`）。
  - `reentry.segment_bounds(frame, segs, *, training_rows, stop_gap_minutes) -> list[dict]`：`_segment_bounds` 的公開包裝（`{"segment","start_row","end_row","causes","prev_products","product","baseline","start_ts"}`），**不改** `_segment_bounds`、`reentries`。
  - `workspace_datasets.stream_tail(name, days) -> tuple[int, pd.DataFrame]`：資料流最後一筆的資料時間往前 `days` 天的起點列（逐列讀時間二分搜尋，約 log₂(列數) 次 `stream_rows(name, i, i+1)`），再用 `stream_rows` 只讀這一段；回（起點列, 這一段）。
  - `demo.segment_view`：新增關鍵字 `reference=None`、`bundle_path=None`；§3.2.5 的 1～10 步；§3.2.6 不切正常段；§3.4.2 的新鍵與 `note` 新內容。常數（`demo.py` 模組層，附出處註解）：`SEG_COMPARE_MAX_RATIO = 10`（統計可信度的取捨，依 M9，NOT VERIFIED 於真實資料）、`SEG_CPD_MAX_ROWS = 1000`（計算可行性，依 M14）、`SEG_MAX_OPTIONS = 100`、`SEG_RELATION_NOTE`。前三個不放判斷規則設定（§9 最後）。
- **改動檔案**：`src/health_index/deploy/demo.py`、`src/health_index/deploy/reentry.py`（只加包裝）、`src/health_index/deploy/workspace_datasets.py`（只加 `stream_tail`）；新測試檔 `tests/test_compare_periods.py`；**改既有** `tests/test_segment_view.py`（4 條，§6.1）、`tests/test_line_stop_gap.py`（T9 的必填門檻清單加 `compare_choices`）。
- **驗收測試**：T-SC1～T-SC9、T-SC18～T-SC20（§6.2）＋改既有的 5 條。
- **依賴**：P1-6 B（`reentry.py`，已 commit `e6e693b`）。不依賴任何畫面批次。
- **建議時機**：與 T7-b1 相鄰（Q2）。單獨先落地也安全：舊畫面讀的 `note` 會照實寫出截短與排除。

### T7-b1 畫面核心：按鈕、帶入、時段選單、回產線、無法比較的說明、表格（約 1 個標準批）

- **範圍**：
  - `fleet.line_detail_data`：多回 `compare`＝`demo.compare_target(registry_path, models_dir, workspace_dir, process_id)`（`workspace_dir` 是 None 時不算）。`fleet.detail_panel`：按鈕列加 `wb.compare_button(pid)`（kind 是 static／stream）或灰字（no_model）；套用線分支加灰字（workspace）；沒有 `compare` 鍵時什麼都不畫。
  - `demo_app._segview_view`：`seg-ctx`（session Store）、標題下方 `segview-line` 區（帶入說明＋「← 回到產線」，「← 歷史分析」改次要樣式）、`seg-ref`／`seg-query` 兩個選單（外包 `dcc.Loading`）、選單說明區、`segview-next` 區、「進階選項」（`html.Details`，含分段法、參數、統計量；統計量預設 3 種）；資料源選單初始只放示範資料標題、值 None（不在 import 時讀資料目錄）。
  - 新 callback `_open_compare`：Input `{"type":"seg-open","pid":ALL}`、`nav-segview`；Output `screen`（allow_duplicate；只在 seg-open 時寫）、`seg-ctx`。
  - 新 callback `_segview_sources`：Input `screen`、`seg-ctx`、`registry-refresh`、`dm-refresh`；Output `seg-dataset.options`＋`value`（同一次送出，Dash 4 選單在選項還沒到時會清掉值——`_open_step` 註解記錄的行為）、`segview-line`。只在 screen 是 `segview` 時計算，其餘 no_update。
  - `_segview_params` 改為 `_segview_choices`：Input `seg-dataset.value`，State `seg-ctx`；Output 參數勾選的選項與值、`seg-ref`／`seg-query` 的選項與值、選單說明、`segview-line`（改選別份資料時換成「已改選其他資料」）；取門檻（§3.2.1、§3.2.3），呼叫 `demo.compare_choices`（只有選的資料＝帶入那條線的資料時才傳 `target`）；讀不到資料、讀不到門檻都寫原因。不鎖整頁（G1 §1.1：自動觸發的計算只轉圈）。
  - `_segview_run`：多 State `seg-ref`、`seg-query`、`seg-ctx`；基準是 `model:<id>` 時先 `compare_target` 核對現役沒換版；呼叫 `segment_view(..., reference=…, query=…, bundle_path=…)`；狀態區（比較的是、`notes` 組句、警語）、表格（依 Q1）、下一步；圖照舊（§3.3）；`running=` 多停用 `seg-ref`、`seg-query`。
  - `_open_line`：多一個 `Input({"type":"seg-back","pid":ALL}, "n_clicks")`，**宣告在 `State("bundle-store")` 之後**（Dash 4.4.1 依宣告順序傳參數；簽名 `(clicks, tabs=None, bundle=None, back=None)`，`tests/test_line_page_l1.py` 的位置參數呼叫不用改）；「重新掛載的按鈕不是點擊」的判斷依 `t["type"]` 取對應的點擊列表（ui-line→clicks、line-tab→tabs、seg-back→back）。
  - `wb.compare_button`、`wb.SEG_NOTES`（代碼→句子）、灰字常數；`_analysis_view` 卡片說明、`wb.BUSY_LABELS["segview"]`、方法選項文字（§3.3）。
  - 文件：`docs/operator_manual.html`「歷史分析 → 時段差異比較」一節改寫（從產線帶入、兩個時段、把關與「無法比較」怎麼辦、表格怎麼讀、看不出關係改變）；`docs/guides/restricted_network_trial.md` §1.2 表「「兩段比較」與「批次品質分析」用自家資料」一列與 §9 已知限制改寫（兩段比較可用自家資料；批次品質分析仍等 P2-B4），第 7 章清單加一項「兩段比較（自家資料、從產線帶入）」；重產 `docs/index.html`。
- **改動檔案**：`frontend/demo_app.py`、`frontend/workbench.py`、`frontend/fleet.py`、`frontend/assets/workbench.css`（只在需要時）、`docs/operator_manual.html`、`docs/guides/restricted_network_trial.md`、`docs/index.html`；新測試檔 `tests/test_compare_ui.py`；改既有 `tests/test_line_page_l2.py`（`_CASES`、`_NAV_WRITERS` 加 `seg-open`、`seg-back`；T-U8 的 detail 加 `compare`，讓重複 id 檢查涵蓋新按鈕）、`tests/test_ui_common_g1.py`（`_segview_run` running 停用集合加兩個選單；T-K4 docstring 改理由）。
- **驗收測試**：T-SC10～T-SC17（§6.3）＋改既有的 T-U3、T-U8、G1 running 集合、T-K4 docstring。
- **行為驗證（第二位檢查者在隔離環境、自己的 port 實際操作）**：一條自家資料 A→B→A 的靜態線、一條綁了資料夾的即時線各走一次：產線頁一進來就看到「比較兩段時間」→ 資料、基準、比較時段已帶好、換線回來段在最上面 → 比較 → 結果說明照實（含只比開頭的句子）→「到待辦」「回到產線」各按一次 → 瀏覽器上一頁回到兩段比較、再上一頁回到產線頁。另外：用精靈最低要求建模的線，基準預設不是模型、說明寫出原因；套用線、沒有現役模型的線看到灰字；從歷史分析進來看不到帶入說明、可選資料版本；**服務不重啟**，在資料管理新匯入一份資料版本，再進兩段比較看得到它；**沒有示範資料的環境**（資料夾裡沒有 `data/tep`）從歷史分析進來，預設是最新的資料版本、示範資料標「沒有安裝」；選不同產品、重疊的兩段被擋下。記下每一步的秒數（含讀模型檔、即時線產生選單）。
- **依賴**：T7-a；G5a、G5b（用語）；R0.4.1-a（色調）；L2（已完成）；13a（`fleet.py` 同檔，先落地）。
- **建議時機**：依 Q2。建議 17d 之後、UI-W 之前。

### T7-b2 圖與文件（約半批）

- **範圍**：`_segview_run` 的圖改用 `trend`（§3.3「圖」）；必要時從 `fleet.variable_trend_figure` 抽出共用的範圍帶小函式（不改它的輸出）；操作手冊補「圖怎麼看」；重產 `docs/index.html`。
- **改動檔案**：`frontend/demo_app.py`、`frontend/fleet.py`（只在抽共用小函式時）、`docs/operator_manual.html`、`docs/index.html`；`tests/test_compare_ui.py` 加 T-SC21。
- **行為驗證**：回來的 A 有兩個參數平均偏移時，圖上的 3 個參數包含這兩個、兩條平均線看得出上下移；時間軸是資料時間。
- **依賴**：T7-b1。**建議時機**：依 Q2，P1 最後（清理之前）。

---

## 6. 測試計畫（只測新增或改變的行為）

### 6.1 不重複的查證（`git grep … HEAD -- tests`）與要改的既有測試

- `segment_view`：只在 `tests/test_segment_view.py`（結構與 is_advisory、依 \|z\| 排序、穩態偵測法＋參數子集、無 drift 時取後半並警告、主路徑不得引用特徵層），都用合成資料、不給 `reference`。**新規則下前 4 條會壞**（M13），改期望值並在測試內寫原因（batch_protocol §1）：
  - `test_segment_view_structure_and_advisory`、`test_segment_view_cells_sorted_by_abs_z`、`test_segment_view_ssd_method_and_feature_subset`：呼叫加 `n_per_campaign=1000`。註解：「期望值改變（T7）：比較段不得超過基準的十分之一、且至少 40 筆（10 個參數）；預設每段 300 筆時比較段只剩 30 筆會被擋下，所以加長到每段 1,000 筆（基準 1,000、比較截成 100）。意圖不變。」既有斷言（段落在 `query.start`～`end` 內）照用，`start／end` 現在是實際比較的範圍。
  - `test_segment_view_no_drift_falls_back_to_second_half_with_warn`：資料改成 2,000 列、`golden=(0, 1000)`；斷言改成 `query.requested == [1000, 2000]`、`query.start == 1000`、`query.end == 1100`（後半段的開頭十分之一），警告照舊。註解寫同一個原因。
  - `test_main_path_does_not_touch_feature_layer` 不改。
- `stop_gap_minutes` 必填：`tests/test_line_stop_gap.py::test_t9_structural_guards_against_silent_global_value` 的函式清單加 `demo.compare_choices`（關鍵字必填、無預設；傳 None 拋 `TypeError`）。不另寫平行測試。
- `_open_line`：`tests/test_line_page_l1.py:461–462`、`tests/test_navigation_ui.py:64` 以位置參數呼叫；新 Input 宣告在 State 之後，這些呼叫不用改。
- `detail_panel`：多個測試檔手組 `detail` 呼叫它（`test_line_page_l1/l2/l3`、`test_navigation_ui`、`test_reentry_*`、`test_monitor_stream`、`test_unverified_activation`）；沒有 `compare` 鍵時不畫任何新東西，這些測試不受影響。T-U8（重複 id）改成帶 `compare`。
- `seg-dataset`、`segview`：`tests/test_ui_common_g1.py`（busy 擁有者、長計算不鎖整頁、running 停用集合）、`tests/test_line_page_l2.py`（`_PAGES` 含 `segview`）、`tests/test_navigation_ui.py`（歷史分析有 `nav-segview`）。T7-b1 只擴充 running 停用集合與 T-U3、T-U8，不另寫平行測試。
- `available_datasets`：`test_demo.py`、`test_assets_demo.py`、`test_workspace_datasets.py` 斷言只有示範資料——T7 不改它，不碰這三條。
- `compare_target`、`compare_choices`、`segment_bounds`、`stream_tail`、`seg-ctx`、`seg-open`、`seg-back`、`seg-ref`、`seg-query`、`SEG_NOTES`、`T-SC`：0 筆（新名字）。

### 6.2 T7-a（`tests/test_compare_periods.py`）

資料夾具（在 pytest 內；參照 `tests/test_workspace_datasets.py` 的 `own` 寫法，`HEALTH_INDEX_DATA_DIR` 指到 `tmp_path`）：一份 A→B→A 資料版本（每分鐘一筆、22 參數以內；回來的 A 有 2 個參數平均偏 1.5 個逐筆標準差、10 筆無效值、一段換線過渡；**後面那段 A 中間有一個 ≥ 停機門檻的時間缺口**）。靜態線：`demo.create_process`＋`build_model_for_process`（基準選夠長，讓模型能當基準）→ `activate_model_for_process(..., acknowledge_unverified=True, note=理由, by=姓名)`（自家資料必為效能未驗證，P1-M4b）才有現役模型；另一條線用精靈最低要求的基準長度建模並啟用（模型太短的情境）；`no_model` 情境＝只建不啟用。

| # | 測試 | WHY（拿掉功能要紅） | 變異目標 |
|---|---|---|---|
| T-SC1 | 自家資料不給時段 → `ValueError`，訊息含「請在上方選「基準時段」和「比較時段」」（示範資料不給時段照舊算，由 T-SC7 涵蓋，不另寫） | HEAD 會安靜地回 132 格「樣本不足」（M3），使用者以為「沒差」 | 拿掉第 1 步 |
| T-SC2 | 基準＝模型：建模、啟用後 monkeypatch `registry.build`，讓同名資料集的訓練列數值都改變（模擬資料被換掉）；`segment_view` 用到的基準仍逐位等於 `load(bundle_path).health._golden_`（取所選參數），**不等於**重讀的值；`reference.kind=="model"`、`n_used==len(_golden_)` | 「建模時學的正常資料」若改成重讀資料集，資料被換或刪掉時就和模型實際學的不同 | 改用 `training_rows` 重讀（不 monkeypatch 時兩者逐位相同，抓不到） |
| T-SC3 | 回來的 A（2 個參數平均偏移、每個值都在原本範圍內），統計量＝平均、波動、中位數：依 \|差異分數\| 排序後前 2 個**不同的參數**＝那 2 個；`trend` 的 3 個參數包含這 2 個、`trend_basis=="location"`；`note` 含 `SEG_RELATION_NOTE`、不含「Holm」 | 工具存在的理由是指出「差最多的參數」；同時它對隱性（關係）偏移天生鈍，畫面必須說；Q1 (a) 之後不能再說做了校正 | 排序反向；刪警語；`note` 留 Holm 句；`trend` 依最小值挑 |
| T-SC4 | 基準是產品 A 的段、比較段是產品 B → `ValueError` 含兩個產品名；基準是模型、比較段產品不在適用產品內 → 同樣擋下；模型沒記錄產品 → 照算、`notes` 有 `product_unknown` | M7：產品差異 z 約 100～200，會被當成偏移 | 拿掉產品檢查；不提醒 |
| T-SC5 | 含無效值的比較段：沒有任何 cell「z 是 None 但巧合機率不是 None」；`dropped.invalid` 逐參數筆數正確；`notes` 有 `invalid`；換線過渡列被排除並計數 | M6：無效值會造出假的「明顯」 | 不排除 NaN；不排除非穩態 |
| T-SC6 | 比較段長度＞基準 1/10 → 只取**開頭** ⌊基準÷10⌋ 筆、`capped.reason=="ratio"`、`query.start／end` 正確、不是整格 None；≤ 1/10 時不截；穩態偵測法比較段超過方法上限 → 截到上限、`reason=="method"`；去頭尾取中間不受方法上限限制（以 monkeypatch 把 `SEG_CPD_MAX_ROWS` 調成 100，不在測試裡真的算 1,000 筆）；基準 < `ref_min` 時訊息是「基準時段太短」並寫出 m | M5 整格算不出；M9 比例太小時沒偏移也大量超出雜訊帶；M10 超過上限會算很久；基準短時要指出該改基準 | 比例改 1/2；拿掉方法上限；取結尾；訊息不分基準與比較 |
| T-SC7 | `detect_steady_segments` 被 monkeypatch 成記錄呼叫：`segment_view(..., method="ssd")` 只對比較段呼叫一次；`golden_segments_local is None`；合成資料（每段 1,000 筆）預設呼叫的 `drift.cells` 與測試內直接用 `features` 算的對照逐位相同；有 TEP 資料時（沿用 `_TEP_DATA` skipif 慣例）`tep_tp` 預設也逐位相同 | M11：正常段切段沒人用卻占掉幾乎全部時間；拿掉它不得改變結果 | 恢復正常段切段；誤把切段結果拿去當對照 |
| T-SC8 | `compare_choices`（靜態線、模型夠長）：基準第一項是模型且為預設；比較選項新到舊、只含模型適用產品的穩態段；標「換線回來」的段的起點＝同一份資料 `score_timeline(...)["reentries"]` 的 `start_row` 集合；預設＝最新的換線回來段；含訓練列的段標 `training` 且不是預設；**後面那段 A 因停機缺口變成兩個選項**；短於 `qmin` 的段不列、`short_hidden` 計數正確。模型太短的線：模型選項 `feasible` 為 False、不是預設，預設＝同產品最長、夠長、不是預設比較時段的那段，`notes` 有 `model_too_short`（含 n 與 m）。只有建模用的那段時：沒有預設比較時段、`notes` 有 `only_training` | 選單的「換線回來」與產線頁不一致，使用者會比錯段；預設組合若是「不能比的」，按下去就被擋，等於又要重選（審查「重選 1」） | 段落切法改用 `gt.segments`（夾具有停機缺口才殺得掉）；預設改最舊；模型太短仍當預設 |
| T-SC8b | 停機門檻 ≤ 取樣間隔：`query` 為空、`notes` 有 `stop_gap_conflict`、基準只剩模型；模型的 `training_rows` 為 None（monkeypatch 載入結果）：照列時段，但沒有任何選項標換線回來或 `training`、`notes` 有 `no_training_rows`；`stop_gap_minutes=None` → `TypeError` | 照 `score_timeline` 的兩個「不判定」條件；門檻衝突時每一列都是一段，會列出幾萬個選項 | 拿掉衝突判斷；訓練列不合法仍標換線回來 |
| T-SC8c | 從歷史分析：資料版本依傳入的門檻分段（停機缺口變兩段；門檻調大後變一段）、預設＝最早一段夠長的與同產品最新一段、`segment_rule.source=="global"`；示範資料（以 `synthetic` 代替，有標準答案）預設＝標準答案兩項 | 全系統一套停機規則（2026-10-06）；從歷史分析與從產線帶入，同一份資料不能切出不同的段 | 歷史分析改用 `gt.segments`；不揭露門檻來源 |
| T-SC8d | 即時線（monkeypatch `workspace_datasets.stream_tail` 回一段 A→B→A 資料、`monitor._scorer_grades` 記錄呼叫）：只列適用產品；沒有 `training` 標記；範圍內第一段 `before_range` 為 True、不標換線回來；`_scorer_grades` 被呼叫（與自動監控同一規則）；`notes` 有 `stream_range` | 即時線的產品規則與範圍要和自動監控、產線頁一致，否則選單列出別的產品段或對不起來的段 | 只看 `applicable_products`；整條讀入；第一段也標換線回來 |
| T-SC9 | `compare_target`：靜態線→`static`、資料集＝模型資料集；綁了資料來源的線→`stream`、資料集＝`st-<資料流>`；套用線→`workspace`；**套用＋綁資料來源（D2b）→`workspace`**；只建不啟用→`no_model`；已移除→`removed`；登錄讀不到→`error`（不拋例外）；效能未驗證的現役 → `unverified` 為 True | 按鈕出現條件與帶入的資料都靠它；判錯會帶入別的資料 | 對調判斷順序（先 stream 後 workspace：D2b 例才殺得掉） |
| T-SC18 | 兩段重疊：基準段與比較段列範圍有交集 → `ValueError`「兩段有重疊」；基準是模型、比較段含訓練列 → `ValueError` 含重疊筆數；不重疊時照算 | 自己比自己會看起來沒差，違反「不得用沒有差異暗示健康」 | 拿掉重疊檢查；只檢查基準是段的情況 |
| T-SC19 | 穩態偵測法、小波法在比較段上切不出穩態段（monkeypatch `detect_steady_segments` 回 []）→ `ValueError`「找不到穩態段」，不回空表格 | 空表格會被讀成「沒差」 | 回空 cells |
| T-SC20 | `st-` 資料：`segment_view` 不呼叫 `registry.build`（monkeypatch 成拋例外）、`stream_rows` 只被叫兩次且範圍＝兩段；`stream_tail` 回的起點列是「最後一筆時間往前 30 天」的第一列（以小資料流驗證邊界） | 資料流整條讀入的成本沒有上限（`_STREAM_CACHE` 長大就整條重讀） | 改回 `registry.build`；起點差一列 |

### 6.3 T7-b1、T7-b2（`tests/test_compare_ui.py`；改既有三檔）

| # | 測試 | WHY | 變異目標 |
|---|---|---|---|
| T-SC10 | `fleet.detail_panel`：`compare.kind` 是 static、stream → 按鈕列含 `wb.compare_button(pid)` 的 id 與小字；workspace（套用線分支）、no_model → 有灰字、沒有 `seg-open`；removed、沒有 `compare` 鍵 → 都沒有；`line_detail_data` 回的 `compare` 與 `compare_target` 相同 | 審查「從產線頁出發要重選」；按鈕放在不用等計算的地方；套用線不能帶入時要指路 | 套用線也出按鈕；拿掉灰字 |
| T-SC11 | `_open_compare`：seg-open → `("segview", {"pid": P})`；`nav-segview` → `(no_update, None)`；值 0（重新掛載）→ 全 no_update | 從歷史分析進來不能殘留上一條線；重新掛載的按鈕不能導覽 | nav 不清 ctx |
| T-SC12 | `_segview_sources`：有 ctx → 選項含這條線的資料且值＝它（同一次輸出）、`segview-line` 含「從產線「名稱」帶入」與 id `{"type":"seg-back","pid":P}`；`st-` 資料不在清單時補上、標題用 `wb.dataset_title`；沒有 ctx、示範資料讀得到 → 值 `tep_tp`；示範資料讀不到（monkeypatch `dataset_overview` 拋 `FileNotFoundError`）→ 值＝最新的資料版本、示範選項停用並標「沒有安裝」；選項標籤**不含內部代號 `ws-…`**；screen 不是 segview → no_update | 帶入的資料若只設值不給選項，Dash 4 會清掉值；試點電腦沒有示範資料，預設不能選一份讀不到的；內部代號不給使用者看 | 選項與值分兩個 callback；固定預設 `tep_tp`；印內部代號 |
| T-SC13 | `_segview_choices`：選的資料＝帶入那條線的資料時才傳 `target`、門檻來自 `line_stop_gap`（monkeypatch 記錄）；換成別的資料 → 基準選單沒有「現役 v…」、`segview-line` 寫「已改選其他資料」；從歷史分析 → 門檻來自全系統值、說明有「依全系統停機門檻」；`line_stop_gap` 拋 `PolicyUnreadable` → 寫「讀不到這條線的停機門檻」、不呼叫 `compare_choices`；資料讀不到 → 寫「讀不到這份資料：」；模型選項不可行時是停用的 | 模型的參數不一定在別份資料裡；讀不到設定時不能默默改用預設門檻（P1-0）；讀不到資料不能一片空白（Rule 12） | 永遠傳 target；讀不到門檻時用預設值；吞掉例外回空清單 |
| T-SC14 | `_segview_run`：`seg-ref`、`seg-query` 的 key 轉成 `reference`／`query` 傳給 `segment_view`（monkeypatch 記錄）；擋下時狀態區以「無法比較：」開頭、表格清空；`wb.SEG_NOTES` 涵蓋 `compare_choices` 與 `segment_view` 會回的每一個代碼（逐一組句不拋 `KeyError`）；`notes` 每個代碼的句子都出現在狀態區；只有一段比較時段時表格沒有「比較時段」欄；基準 key 的模型 id ≠ 目前現役 → 「現役版本已變更」 | 使用者選的時段要真的被用到；說明句被吞掉就違反 Rule 12；換版後用舊選單會比錯基準 | 忽略選單；丟掉 notes；不核對版本 |
| T-SC15 | 從產線帶入、資料＝那條線時，結果下方有「到「名稱」的待辦」（id source＝`seg`），`_events_for_line` 處理它 → `("events", P, …, "active", "")`；沒有 ctx、或改選了別份資料時沒有這顆 | 審查「看完沒有下一步」（死路 1）；結果不是那條線的就不能指向它的待辦 | 拿掉下一步；改選資料後仍顯示 |
| T-SC16 | 表格依 Q1 (a)：表頭含「差異分數」；表格與狀態區沒有「正常波動」「明顯」「雜訊內」「偏離」「Holm」「顯著」任何一個字；統計欄是中文名稱；差異分數寫「偏高」「偏低」；依絕對值排序；表格下方有「不判斷差異是不是巧合」 | Q1 的裁決要被測試鎖住；判定字回來就是誤導（M1、M9）；和產線頁的「幾個正常波動」撞名會讓人把兩個差一個數量級的數字當同一件事 | 加回判定欄；表頭改回「幾倍正常波動」；印英文統計名 |
| T-SC17 | 統計量勾選的預設值＝平均、波動、中位數；「進階選項」預設收起；主畫面（進階選項外）只有資料、基準、比較與〔比較〕 | 最小、最大、全距容易被單一尖峰帶到前面（M4 的 T00），預設不比；選項少，現場才看得懂 | 預設改回 6 種；進階選項預設展開 |
| T-SC21（T7-b2） | 圖：3 個參數＝依平均、中位數的 \|差異分數\| 挑出的前 3 個（兩項都沒勾時依全部）；每張有基準平均虛線、比較平均短線與範圍帶；x 是資料時間、不是列號；標題寫明挑選依據 | 圖要畫出「整段往上或往下移」，否則曲線在灰底裡、表格分數很大，工程師會拿圖否定表格 | 依最小值挑；拿掉平均線；回到列號 |
| 改 T-U3（`test_line_page_l2.py`） | `_CASES` 加 `seg-open`（產線頁 → 兩段比較，歷史 +1、上一頁回產線）、`seg-back`（兩段比較 → 產線頁，`bundle-store.process_id`＝那條線）；`_NAV_WRITERS` 加 `_open_compare: ("seg-open",)`、`_open_line` 加 `"seg-back"` | L2 常設規則：新導覽沒進 T-U3 就沒人守上一頁 | 新 callback 沒列入時 `test_tu3_every_callback_that_navigates_has_a_case` 紅 |
| 改 T-U8（`test_line_page_l2.py`） | detail 加 `compare={"kind": "static", …}`，重複 id 檢查涵蓋新按鈕 | Dash 遇到重複 id 整頁錯誤 | 按鈕 id 不帶 pid |
| 改 G1 running 集合與 T-K4 docstring（`test_ui_common_g1.py`） | `_segview_run` 的 running 停用集合多 `seg-ref.disabled`、`seg-query.disabled`；T-K4 docstring 改成「時間隨資料而變、沒有保證的上界」 | 算的時候改了時段，結果會和畫面上的選擇對不上；舊理由（6 分鐘）已過時 | 少停用一個 |

不另寫：G5a 的用語掃描（T-G1～T-G3）會掃到新字串；T-K2 會檢查 `BUSY_LABELS` 的時間有出處註解；T-U7（網址沒有迴圈）不受影響（`_open_compare` 只寫 screen，網址仍由 `_sync_url` 寫）。

### 6.4 跑哪些測試

實作中只跑 `test_compare_periods.py`、`test_compare_ui.py`、`test_segment_view.py`、`test_line_stop_gap.py`、`test_line_page_l1.py`、`test_line_page_l2.py`、`test_ui_common_g1.py`、`test_navigation_ui.py`，加上 `grep` 找到 import 或呼叫 `demo.segment_view`／`compare_*`／`reentry`／`workspace_datasets.stream_*`／`fleet.detail_panel`／`fleet.line_detail_data`／`_segview_*`／`_open_line` 的測試檔；commit 前全套一次。

---

## 7. 成本（Rule 6；本機實測，`scratchpad\wave3\t7\out\`、`t7r\out\`）

| 動作 | 何時 | 成本 | 出處 |
|---|---|---|---|
| 產線頁按鈕（`compare_target`） | 每次畫產線頁上方 | 只讀登錄、工作區使用版本與資料來源綁定（與 `line_bundle` 同類，毫秒級） | 讀碼推論 |
| 讀資料版本（43,200 筆 × 22 參數） | 換資料源、按比較 | 第一次 0.25 秒、之後 0.03 秒（快取） | M12 |
| 列出時段（分段＋標換線回來＋可行性） | 換資料源、從產線帶入 | 0.025 秒（43,200 筆；可行性只是計數，未另量） | M12 |
| 讀模型檔取正常資料 | 帶入時（列選單）、基準選「現役 v…」時 | 一次 `bundle.load`（含指紋驗證）；與產線頁同類操作，未單獨量 | NOT VERIFIED（預期 < 1 秒）；T7-b1 行為驗證記秒數 |
| 即時線讀最近 30 天（`stream_tail`） | 從即時線帶入、按比較 | 起點二分搜尋約 log₂(列數) 次單列讀取＋讀一段；未量 | NOT VERIFIED；T7-b1 行為驗證記秒數，超過 5 秒寫進 devlog 已知限制並回報（不自行加快取） |
| 比較（去頭尾取中間，重抽 50 次） | 按比較 | 0.17 秒（基準 6,000、比較 3,000、132 項）；示範 0.1～0.16 秒；截到 1/10 後更少 | M1、M4 |
| 比較（穩態偵測法／小波法） | 按比較 | 比較段 ≤ 1,000 筆：約 1.1 秒（22、44 參數）；示範 `tep_tp` 從 6.55 秒／141 秒 → 約 0.02 秒（不再切正常段） | M10、M11、M14 |

線上路徑（自動監控、首頁、產線頁評分）**完全不受影響**：兩段比較是使用者按了才算，主路徑不得引用特徵層的結構測試（`test_main_path_does_not_touch_feature_layer`）照綠。

---

## 8. 風險與禁止事項

### 8.1 風險

1. **模型常常不能當基準**：照精靈最低要求（或接近）建的模型，學的正常資料只有所選基準的一半，不到當基準的門檻（M15：10～22 個參數時，精靈最低 360～440 筆 → 模型學 180～220 筆，當基準要 400～420 筆）。這時預設改用同產品最長的一段，畫面寫原因；但那一段不是「確認過正常」的資料（沒有人工確認），可信度比模型的正常資料低。建模時選長一點（約 800～1,000 筆以上；試用指南建議「取幾天」）就能避開。
2. **只比開頭**：比較時段長時只比開頭 1/10（或 1,000 筆）。若使用者想看「最近」的狀況，開頭不是他要的；而開頭也含回來後的調整期。畫面寫明起訖與這兩點，W 走查問現場是否需要「比較這段的最後一部分」（之後可加，不在本批）。
3. **1/10 這個比例**：依 M9 單一種子、兩種合成資料選的，不是保證；真實資料可能需要更大比例（§10）。
4. **「差異分數」的意義**：分數相對於「基準裡同長度片段」的起伏；片段彼此重疊，起伏可能被低估（M9 的現象），分數偏大；也不含不同批生產之間本來就有的差異，而且比較筆數越多分數越大。表格下方的說明句就是為了這點；Q1 (a) 不再把它說成「明顯」，表頭也不再叫「正常波動」。
5. **產品是固定值的資料**：匯入時沒有產品欄、填了固定產品的資料，系統分不出真的換了產品；同產品檢查形同虛設。畫面灰字提醒一次（§3.2.3），之後要靠現場資料補產品欄。
6. **私有屬性 `_golden_`、私有函式 `monitor._scorer_grades`**：改名時 T-SC2、T-SC8d 會紅；兩者都只讀、不改。
7. **即時線的換線回來標示**：選單用目前的停機門檻與同一個判斷式重算；產線頁換線回來表是依「當時」的門檻記錄的（P1-6 B D-8）。門檻改過時，兩邊可能差一兩段（§10）。範圍以「資料流最後一筆」往前 30 天，產線頁以「自動監控評到的最後資料時間」往前 30 天，差的是還沒評分的尾端幾筆。
8. **session Store 與上一頁**：`seg-ctx` 不跟著網址走，往回走時顯示最後一次帶入的線（§3.2.4）。
9. **示範 `tep` 行為改變**：比較 300 筆 → 60 筆（§3.4.3）；畫面寫明，devlog 記錄。
10. **T7-b1 到 T7-b2 之間圖是舊畫法**：前 6 個參數、列號；不影響重選與死路，只影響看不看得懂（Q2 的代價）。

### 8.2 禁止事項

- 不改 `src/health_index/detectors/`、`health.py`、`preprocess/features.py`、`config.py` 的 `w_null_reps`（L4 漂移偵測也用它）、`monitor.py`。
- 不改 `demo.available_datasets()`、`workspace_datasets.build` 的「沒有標準答案」（T-W1）。
- 兩段比較不得寫入任何檔案（資料、模型、待辦、稽核、判斷規則）；不得開待辦。
- 不得用「沒有差異」暗示「健康」：保留看不出關係改變的警語；不讓兩段重疊、不拿模型學過的資料和模型比。
- 讀不到停機門檻時不得改用預設值（P1-0 addendum ③）。
- 量測與行為驗證：在 `git archive HEAD` 複本、自己的 `HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR`、指定 port（實作批次另行指定）、只停自己的 PID；不得在 pytest 以外 import `tests/` 底下的模組；不建指向 repo `data/` 的連結。

---

## 9. 需要使用者決定的事

**已裁決（2026-10-14）：Q1 照建議 (a)——拿掉「偏離／雜訊內」判定，只依差異分數排；Q2 照建議 (a)——T7-a、T7-b1 在 UI-W 之前（交接 README §2.2 第 17h、17i 列），T7-b2 在 UI-W 之後、清理之前（第 18a 列）。「設計者自行決定」各項照做（見 `decisions_log.md`「使用者裁決（2026-10-14，第三波設計 15 題）」）。** **例外（2026-10-14 複審後）**：其中「資料管理『套用』的線這次不做『從產線頁帶入』」的依據之一是「P3-1-g 套用線不做」，已被同日 Q-f0 選 (c)「兩種都會有」取代——套用的線會是真實產線的一種，產線頁對它們仍是死路（灰字指路）。這一項改列 `pending_decisions.md` H3，**寫 17i T7-b1 規格之前**問使用者要不要也讓套用的線能帶入（設計估約多半批）；問到之前照本設計（灰字指路）。以下保留原文。

### Q1　表格的「偏離／雜訊內」判定怎麼處理？（會改變比較工具顯示的結論；不動偵測器、告警、待辦）

**現在的問題**：表格每一列寫「偏離（明顯）」或「雜訊內」。這個判定的算法先天有限制——一次比超過 2 項時，永遠判不出「偏離」，差了 145 倍也寫「雜訊內」（細節見 §1.3 M1、M2）。

- **(a) 建議：這次先拿掉判定，表格只依「差異分數」由大到小排。** 表頭寫「差異分數（越大差越多）」，表格下方用白話寫明：分數大不一定有問題、這張表只用來找「先看哪幾個參數」、不判斷是不是巧合，正式判斷看健康指標與待辦。理由：誠實；計算不變、不會更慢；不再和產線頁的「幾個正常波動」用同一個詞。代價：工程師要自己看曲線和數字大小判斷；表格少一欄。
- **(d) 這次就換一種更嚴謹的比法**（例如只用不重疊的片段估計起伏、限制比較項數），讓表格能可信地說「這項明顯不同」。代價：要動比較工具的計算方法、先做實驗與獨立審查，T7 多約 1 批、交付延後。不建議放在這次；選 (a) 之後，(d) 要不要做可以之後再決定。

**為什麼不列另外兩種做法**：「把重抽次數加大，讓判定能出現」——實測在**完全沒有偏移**的兩段上會把 132 項中的 3～42 項標成「明顯」（時段越長越多），會讓人去追不存在的問題（M9）；「維持現狀」——差了 145 倍還寫「雜訊內」，是錯的答案（Rule 12）。

### Q2　T7 排在哪裡、先做多少？（只影響排程，不影響做出來的樣子）

您 2026-10-10 選的是「比較功能**緊接著**做」，目前狀態表把 T7 排在 P1 最後（畫面走查與清理之後）。`user_choices.md`「需要再跟您確認的事」第 5 點也提過這個落差；這題回答後，那一點就一併結案。

- **(a) 建議：T7-a、T7-b1 排在畫面走查（UI-W）之前（第 17d 批之後）；T7-b2（圖與文件）排在 P1 最後、清理之前。** 理由：做完 b1，T7 的「重選」「死路」就歸零，走查一次就能驗進去，「本批負責的項目歸零」的報告不用再補走 T7。代價：走查與清理晚約 2 批；走查時兩段比較的圖還是舊畫法（看得懂的程度差一些）。
- **(b) 三批都排在走查之前。** 走查一次看到完整的 T7。代價：走查與清理晚約 2.5 批。
- **(c) 維持排在最後。** 走查時 T7 照實計「重選 1、死路 1」，T7 做完要另外補走一次這條路。代價：試點期間兩段比較仍然打不開（試點電腦沒有示範資料）。

回答後同步更新：`decisions_log.md`、`docs/design/user_choices.md`（UI-Q2 一題，並從「需要再跟您確認的事」移除第 5 點）、`README.md` §2.2。

### 設計者自行決定、不送使用者的取捨（附理由，可推翻）

- **資料管理「套用」的線這次不做「從產線頁帶入」**（初稿的 Q2）：依您 2026-10-14 的回覆（P3-1-Q4「之後會將產線資料使用 API 做串接」；同時決定 P3-1-g 套用線不做——之後已被同日 Q-f0 (c) 取代，見 §9 開頭的例外與 `pending_decisions.md` H3）與試用指南（試點走「匯入→建模精靈→自動監控」）。這種線的資料是封存的檢查報告、欄名可能和模型不同、也不判定換線回來。代價要講清楚：一條線在資料管理做過一次「套用」（試點中每月拿新檔檢查→建候選→套用的流程就會），產線頁的比較按鈕就不會再出現；畫面改成一行灰字，指路到「歷史分析 → 時段差異比較」選那份資料版本、自己選兩段（基準只能選一段時間，不能選模型）。您若希望套用線也能帶入，約多半批（欄位對照、找出報告用的資料範圍、模型檔取正常資料的方式要另外查證）。
- 按鈕不做成第四個分頁、放在產線頁上方按鈕列（§3.2.1）。
- 比較時段上限＝基準的 1/10、只比開頭（§3.2.5 第 7 步）：這是**統計可信度**的取捨（依 M9，NOT VERIFIED 於真實資料）。
- 穩態偵測法與小波法上限 1,000 筆（第 8 步）：這是**計算可行性**（依 M14）。
- 這兩個上限與選項上限 100 段放程式常數、不放判斷規則設定：它們不影響告警與待辦，只影響這個比較工具；要改時改常數並補量測。
- 不同產品、兩段重疊、比較模型學過的資料：直接擋下而不是只提醒（第 3、4 步）。
- 模型太短時自動改用同產品最長的一段當預設基準，並寫明原因（§3.2.3）。
- 不再白算正常段（§3.2.6）；網址不帶產線、用 session 記來源（§3.2.4）；從產線帶入時側欄仍亮「歷史分析」。
- 表格預設只比平均、波動、中位數，其他收進「進階選項」；圖改畫差最多的 3 個參數並疊基準範圍帶與兩條平均線（沿用產線頁 L3 畫法）。
- 歷史分析的資料版本也照全系統停機門檻分段（與時間線、資料管理同一套規則，2026-10-06 裁決）。

---

## 10. 不確定處（NOT VERIFIED）

| # | 前提 | 狀態 | 怎麼查；不成立時 |
|---|---|---|---|
| 1 | 比例 1/10 足以讓差異分數大致可信 | 只在合成資料、單一種子量過（M9：沒偏移時 0～2 項超出雜訊帶） | T7-a 實作者用 2～3 個種子重跑 M9（腳本 `t7\scripts\p5_clean.py`）並寫進 devlog；超出雜訊帶的項數明顯變多 → 停下回報（不自行改比例） |
| 2 | 「重抽再多也無法讓校正可信」的原因是正常段裡獨立片段太少 | 推論；M9 的趨勢一致，沒有嚴格證明 | 只影響 Q1 的說明；Q1 選 (d) 時由那輪設計驗證 |
| 3 | 即時線讀最近 30 天（`stream_tail`）的時間可接受 | 沒量 | T7-b1 行為驗證記秒數；> 5 秒寫已知限制並回報 |
| 4 | 穩態偵測法、小波法 1,000 筆約 1 秒 | 只量過合成資料（22、44 參數，M14）；時間依資料而變（M10 合成 2,000 筆 23 秒、TEP 3,000 筆 6.5 秒） | 行為驗證記實際秒數；> 10 秒回報 |
| 5 | 讀模型檔取 `_golden_` 的時間 | 沒單獨量 | T7-b1 行為驗證記秒數 |
| 6 | 套用線的模型檔也有 `_golden_` | 沒查（套用線不做帶入，不需要） | 改成要做時先查 |
| 7 | `seg-ctx`（session）在重新整理、上一頁／下一頁的表現 | 沒在瀏覽器試 | T7-b1 行為驗證與 W 走查 |
| 8 | Dash 4 選單「選項與值同一次送出」才不會被清掉值 | 依 `_open_step` 註解記錄的行為，沒有另測 | T-SC12 鎖住輸出形狀；行為驗證看選單有沒有被清空 |
| 9 | 即時線選單上的「換線回來」與產線頁換線回來表一致 | 門檻沒改過時應一致（同一判斷式）；改過門檻時可能差一兩段（§8.1-7） | 行為驗證比對；不一致寫已知限制 |
| 10 | `tep` 示範資料的時間欄是真實時間 | 不是（合成，從 2026-01-01 起）；圖照資料時間顯示 | 不需處理；手冊註明示範資料的時間是虛構的 |
| 11 | 「小波法約 6 分鐘」主要花在正常段切段 | 實測 141 秒（審查時 351.6 秒，機器負載不同）；比較段本身 0.01 秒 | 已驗證主因；確切的舊秒數不再重要 |
| 12 | M4 裡「沒偏移的 T00 靠最小值排到前面」在 1/10 下會不會消失 | 沒量（M4 是比例 1/2） | 不影響設計（預設不比最小值、圖依平均與中位數挑）；T7-a 實作者順便量並寫進 devlog |
| 13 | 試點的線有多少條「模型太短、不能當基準」 | 不知道（看現場建模時選多長） | W 走查與試點回報；很多時考慮在精靈第②關提示「選長一點，之後才能拿模型當比較基準」（另案） |
| 14 | 示範資料用停機規則分段後的段落樣子 | 沒逐段核對（TEP 的時間是否有缺口未查） | T-SC8c 以 `synthetic` 驗證規則；示範資料的選單樣子在行為驗證看一次 |

---

## 11. 文獻

- 本設計**不引入新的統計方法**，只改「拿哪兩段資料去比、怎麼顯示」。
- 特徵層用到的方法在 `docs/literature_crossref.md` 中查不到出處：Holm 多重比較校正 → **NOT FOUND**；區塊（連續窗）重抽的對照分佈 → **NOT FOUND**；巧合機率 (1＋超過次數)／(重抽次數＋1) 的寫法 → **NOT FOUND**。本檔的關鍵結論（重抽 50 次時校正永遠過不了）是算術（1/51 ＞ 0.05/132），不依賴文獻；「重疊片段讓起伏被低估」是實測現象＋推論（§10-2），不引用文獻。
- 背景：MacGregor & Kourti 1995（*Control Engineering Practice* 3(3):403–414）——**書目 VERIFIED**（crossref 維度 2 列）；本頁警語的意思（逐參數比較看不出參數之間關係的改變）是本專案 CLAUDE.md「隱性」定義的白話，**crossref 沒有收錄這篇的這段內容摘述，NOT VERIFIED**，所以不當作出處引用；本設計不依賴其任何公式。

---

## 12. 紅隊意見處理表

紅隊 ①＝技術正確與相容（對照 HEAD 程式、需求原文與 decisions_log 重推）；紅隊 ②＝現場落地與簡單性。兩位結論都是「修改後可行」（APPROVE_WITH_CHANGES）。「查證」欄是我自己對照程式或文件的結果（紅隊的事實主張先查證再採用）。「位置」欄照紅隊審查時的**初稿**編號：初稿的 Q2 已移到 §9 最後（設計者自行決定），初稿的 Q3 現在是 Q2；把關步驟也重新編號（初稿第 5、6、7 步＝現在第 7、8、9 步）。

| # | 紅隊 | 嚴重度 | 位置 | 查證 | 處理 | 改在哪裡 |
|---|---|---|---|---|---|---|
| 1-1 | ① | must | §3.2.5 末段、§6.1「既有 5 條照綠」 | **屬實**。`adapters/synthetic.py:generate` 預設每段 300 筆、10 參數；探針 M13：比較段截成 30 筆＜最少 40 筆，3 條會拋 `ValueError`；「無 drift」那條截成 20 筆也被擋 | 擇 (b) 一套規則：舊呼叫照樣套用；4 條改期望值並寫原因（每段 1,000 筆；無 drift 改 2,000 列），M13 已驗證改後夠長。不擇 (a)：兩套規則會讓示範 `tep` 繼續以 1/2 比例顯示被高估的分數 | §3.2.5 末段、§5 T7-a 改動檔案、§6.1、§6.4 |
| 1-2 | ① | must | §3.2.3、§3.2.5 第 5、7 步、§8.1 | **屬實**。`acceptance.plan_fit` 自家資料必為前後各半；`auto_golden` 下限 2×`minimum_rows`；22 參數時模型學 220 筆＜420 筆 | 採用：每個基準選項先算可行性；模型不夠長時停用、不當預設，預設改同產品最長、夠長、不是預設比較時段的段；`notes` 寫原因；比較時段的預設也只挑夠長的；T-SC8 加例；§8.1 寫出換算 | §1.3 M15、§3.2.3、§3.3 選單說明、§6.2 T-SC8、§8.1-1 |
| 1-3 | ① | must | §3.2.3、§3.2.1、T-SC8 | **屬實**。`score_timeline` 先判 `stop_gap_conflict`、再判 `training_rows_ok`；註解原話「門檻衝突時每一列都是一段」 | 採用：衝突時不列時段、用原句說明並附門檻按鈕；訓練列不合法時照列但不標；短於下限的段不列並計數；每個選單最多 100 段；按鈕照出（判斷要讀資料），按下後明講 | §3.2.1 末段、§3.2.3、§3.3、§6.2 T-SC8、T-SC8b |
| 1-4 | ① | must | §3.3 表頭、圖說明 | **屬實**。`features.segment_drift_view` 的 z 分母是同長度片段統計量的標準差；`episodes.direction_of` 的「正常波動」是逐筆標準差 | 擇 (i) 改名「差異分數」，說明句寫明會隨筆數變大、不含批與批之間的差異、不是「幾個正常波動」；「通常也會到 ±雜訊帶」那句刪掉（只在單一合成資料量過）。不擇 (ii) 改成效果量：最小、最大、全距的「整段 vs 基準」比較會受長度偏差影響，要另定新算法，屬於新方法（Rule 2；§11「不引入新方法」）。圖的誤讀另由 2-2 處理 | §3.3 表格、§8.1-4、§9 Q1、T-SC16 |
| 1-5 | ① | should | §5 `compare_choices` 簽名 | **屬實**。T9 規定評某條線的函式門檻必填；`demo._require_stop_gap` 存在；`_run` 在 `PolicyUnreadable` 時明講不評分 | 採用，但不拆兩個函式：因 1-8 歷史分析的資料版本也要依門檻分段，`compare_choices` 一個函式、門檻必填無預設；畫面層帶線用 `demo.line_stop_gap`、歷史分析用全系統值並揭露；讀不到就明講、不改用預設；T9 清單加入 | §3.2.1、§3.2.3、§3.3 標題區、§5、§6.1、T-SC8b、T-SC13 |
| 1-6 | ① | should | §3.2.3 即時線、§7、T-SC8 | **屬實**。`monitor._scorer_grades` 舊模型改用訓練列產品；`STREAM_VIEW_DAYS`＝30；`_STREAM_CACHE` 鍵含列數 | 採用：適用產品直接呼叫 `monitor._scorer_grades`（同一規則、不改 monitor）；只讀最近 30 天（新 `stream_tail`），`segment_view` 對 `st-` 也只用 `stream_rows`；T-SC8d、T-SC20 | §3.2.3、§3.2.5 第 2 步、§5、§6.2、§7、§8.1-7 |
| 1-7 | ① | should | §3.2.5 | 讀碼推論成立（第 5 步只截開頭，同一段當基準與比較就是自己比自己） | 採用，擇「擋下」：兩段重疊、比較段含模型訓練列都擋下（只提醒的話使用者仍會看到「沒差」） | §3.2.5 第 3 步、§3.3 擋下、T-SC18、§8.2 |
| 1-8 | ① | should | §3.2.3 歷史分析 `ws-` | **屬實**。`workspace_datasets._segments` 只看產品、生產段、狀態；2026-10-06 裁決全系統一套停機規則；R1.1.3.1 草稿 `production_runs` 不因停機分開 | 採用：歷史分析也用 `segment_starts`／`segment_ids`，全系統門檻並揭露；§4.3 記錄與 `production_runs` 的分歧與對齊方式 | §3.2.3、§4.3、T-SC8c |
| 1-9 | ① | should | §3.2.3 vs §3.4.2 時間文字 | **屬實**（初稿前後矛盾） | 採用：後端只回代碼與數字（選項、`notes`），畫面層用 `wb.shown_time` 組句；既有 `note` 只放不含時間的摘要（兼顧 2-12）；T-SC14 改成檢查每個代碼都有句子 | §3.2.3、§3.3、§3.4.2、T-SC14 |
| 1-10 | ① | should | 第 6 步 1,500 筆、提示「最多約 10 秒」 | **屬實**。補量 M14：1,000 筆約 1.1 秒、1,500 筆約 6 秒，44 參數與 22 參數幾乎一樣 | 採用降到 1,000 筆；提示不寫秒數上限；§10-4 門檻改 > 10 秒回報 | §3.2.5 第 8 步、§3.3、§7、§10-4 |
| 1-11 | ① | should | §9 Q2 | **屬實**。decisions_log 2026-10-14 P3-1-Q4；試用指南走匯入＋精靈 | 採用：移到「設計者自行決定」並附出處；代價照 2-8 改寫 | §0、§9 最後 |
| 1-12 | ① | should | T-SC1、T-SC2、T-SC8、T-SC9 | **屬實**（四點都對：資料版本不可變、夾具沒有停機缺口、案例沒有 D2b、T-SC1 後半與 T-SC7 重複） | 全部採用 | §6.2 夾具、T-SC1、T-SC2、T-SC8、T-SC9 |
| 1-13 | ① | should | §3.4.2 note、Q1 (a) | **屬實**。`segment_view` 的 `note` 有 Holm 句；`_segview_run` 狀態列寫「Holm 顯著 n/m」 | 採用：拿掉 Holm 句與「顯著 n/m」；後端鍵保留相容；T-SC3、T-SC16 鎖住 | §3.3 表格、§3.4.2、T-SC3、T-SC16 |
| 1-14 | ① | nit | `_open_line` 新 Input | **屬實**。Dash 4.4.1 `compute_input_state_grouping_indices` 依宣告順序；`test_line_page_l1.py:461` 位置參數呼叫（該檔註解的一般說法「Dash 依 Inputs 再 States 傳參數」與 4.4.1 原始碼不符；在那個情況兩種說法結果相同，但 T7 把 Input 宣告在 State 之後時就不同，以原始碼為準） | 採用：宣告在 State 之後、簽名與重新掛載判斷寫明 | §3.2.1、§5 T7-b1、§6.1 |
| 1-15 | ① | nit | §3.1 seg-ctx 理由 | **屬實**。「目前使用者」是 `dcc.Input(persistence=True, persistence_type="session")` | 採用改寫理由 | §3.1 |
| 1-16 | ① | nit | §9 上限理由、§11 文獻 | **屬實**。crossref 維度 2 只有書目與一般說明 | 採用 | §5、§9 最後、§11 |
| 1-17 | ① | nit | 計算中提示、T-K4 | **屬實**（HEAD T-K4 docstring 寫「6 分鐘的小波法」） | 採用：寫明刻意例外；同批改 docstring | §3.3、§5、§6.3 |
| 1-18 | ① | nit | 第 5 步開頭、第 7 步公式 | 成立 | 採用：說明句加「開頭含調整期」；切不出穩態段時擋下（T-SC19） | §3.2.5 第 7、10 步、§3.3、T-SC19 |
| 1-19 | ① | nit | §6.2 夾具 | **屬實**。`build_model_for_process` 是 `activate=False`；自家資料啟用要 `acknowledge_unverified` | 採用 | §6.2 夾具 |
| 1-20 | ① | nit | 模型選項、key | 成立（`activation.is_unverified` 存在） | 採用：加「（效能未驗證）」；key 改 `model:<模型 id>`，比較前核對現役 | §3.2.3、§3.3、§5、T-SC14 |
| 1-21 | ① | nit | `_segview_sources` 觸發、初始選項 | **屬實**。`dm-refresh` 存在（`frontend/data_workspace.py`）；版面在 import 時建 | 採用：加 `screen`、`dm-refresh`；版面不在 import 時讀資料目錄 | §3.2.2、§5 |
| 1-22 | ① | nit | §3.2.1／§4 | **屬實**（uiflow §0、§11 列「比較兩段時間」分頁為之後；`PARENTS["segview"]="analysis"`） | 採用：§4.1 記結案；側欄擇「維持歷史分析」並寫理由 | §3.2.1、§3.2.4、§4.1 |
| 2-1 | ② | must | 預設基準、第 5、7 步、§8.1 | 與 1-2 同（試用指南 §4.1 最低要求公式屬實） | 與 1-2 一起處理；§0 白話寫明、§8.1 給 10～30 個參數的換算 | §0、§1.3 M15、§3.2.3、§8.1-1 |
| 2-2 | ② | must | 圖與表格的兩種「波動」、圖挑參數 | 屬實（同 1-4）；T00 最小值 z＝62 是 M4（比例 1/2）的結果，1/10 下是否仍然 NOT VERIFIED（§10-12） | 表頭改名依 1-4（「差異分數」，不再用「波動」）；圖加基準平均與比較平均兩條線、灰底說明改「單筆資料的一般範圍」；圖的 3 個參數依平均、中位數挑並在標題寫明；T-SC21 | §3.3 表格與圖、§3.4.2 `trend`、T-SC3、T-SC21 |
| 2-3 | ② | must | 歷史分析預設 `tep_tp`、讀不到資料沒有訊息 | **屬實**。`_segview_params` 例外時回空清單；試用指南 §1.2 第 115 行、§9 第 1052 行；§3.5「TEP 資料未就緒」 | 採用：預設第一份讀得到的資料；讀不到的示範資料停用並標「沒有安裝」；讀不到時寫原因；T-SC12、T-SC13；T7-b1 文件清單加試用指南 | §3.2.2、§3.3、§5 T7-b1、T-SC12、T-SC13 |
| 2-4 | ② | should | 按鈕位置 | **屬實**。證據區要等完整趨勢；`detail_panel` 上方有按鈕列 | 採用：放 `fleet.detail_panel` 按鈕列（「管理此製程的監控基準」旁），條件只看 `compare_target`；也順帶消掉「待啟用試算」與 `children[1]` 位置的顧慮 | §3.2.1、§5、T-SC10 |
| 2-5 | ② | should | 按鈕文字、「換線前的那段」標字 | 按鈕文字的誤導成立 | 部分採用：按鈕改「比較兩段時間」、小字照建議改。**不採**「換線前的那段」標字：它相對於「目前選的比較時段」，使用者一改比較時段就變成錯的標字，要再加一個 callback 重算；選項已依時間新到舊排、寫起訖，換線前那段找得到（Rule 2） | §3.3 產線頁、§2.2 |
| 2-6 | ② | should | 模型選項沒有時間 | 成立 | 採用：靜態線取訓練列起訖；查不到寫「建模資料的時間：未記錄」 | §3.2.3、§3.3 |
| 2-7 | ② | should | 改選別份資料後的標題與待辦鈕 | 成立 | 採用 | §3.3 標題區、下一步、T-SC13、T-SC15 |
| 2-8 | ② | should | Q2 代價、灰字 | **屬實**。試用指南 §1.1 把「拿下一個月的檔…套用」列為可測；`fleet.line_bundle` 有使用版本就走套用 | 採用：代價照實改寫（併入 1-11 移到設計者決定）；套用線、沒有現役模型的線加灰字指路 | §0、§3.3 產線頁、§9 最後、T-SC10 |
| 2-9 | ② | should | Q1 選項、表格分隔列 | 選項部分成立 | 採用：Q1 只留 (a)、(d)，(b)、(c) 移到「為什麼不列」。**不採**「雜訊帶分隔列」：紅隊 ① 指出那個說法只在單一合成資料量過、不含批與批之間的差異、重疊片段會讓分數偏大（1-4），加上分隔列等於換個樣子把判定加回來（Rule 7 擇統計嚴謹度一方） | §9 Q1、§2.2 |
| 2-10 | ② | should | 選項太多、統計量預設 | 成立（M9：只比平均、波動、中位數時沒偏移資料的「明顯」項較少） | 採用：分段法、參數、統計量收進「進階選項」；統計量預設 3 種；T-SC17。「帶入時方法固定」不另做：預設本來就是去頭尾取中間，收進進階選項已足夠 | §3.3 進階選項、§3.4.3、T-SC17 |
| 2-11 | ② | should | 1,500 筆與秒數 | 部分成立 | 秒數上限不寫（採用）；上限依 1-10 降到 1,000 筆。**不採**「筆數 × 參數數」預算：補量 M14 顯示 44 與 22 個參數時間幾乎相同，主因是筆數（Rule 7 擇 ① 的做法） | §3.2.5 第 8 步、§3.3、§7 |
| 2-12 | ② | should | T7-a 提早落地時只比 60 筆卻沒說 | 成立 | 擇 (2)：`note` 加入只含筆數的摘要（不含時間，不違反 1-9）；建議時機仍是與 b1 相鄰 | §3.2.5 末段、§3.4.2、§5 T7-a |
| 2-13 | ② | should | 批數估計、切線 | 成立 | 採用：拆成 T7-a、T7-b1、T7-b2（約 2.5 批），併入 Q2 讓使用者選 | §0、§5、§9 Q2 |
| 2-14 | ② | should | 版面在 import 時建、資料版本清單停在啟動時 | **屬實**（`_VIEWS` 迴圈） | 採用（同 1-21）；行為驗證加「服務不重啟、新匯入看得到」 | §3.2.2、§5 行為驗證 |
| 2-15 | ② | should | 沒有產品欄時永遠橘字 | **前提部分不成立**：匯入時產品一定有值（`data_workspace` 欄位對應：選了欄就不可空白、沒選欄就要填固定值），自家資料不會走到「沒有產品欄」的橘字 | 部分採用：橘字只在模型沒記錄產品、或（示範）資料沒有產品欄時出現；改成處理真正的情況——產品是固定值時灰字提醒一次「分不出真的換了產品」，§8.1 寫明 | §3.2.3、§3.2.5 第 4 步、§8.1-5 |
| 2-16 | ② | nit | 方法上限那句的秒數 | 成立 | 採用 | §3.3 |
| 2-17 | ② | nit | 「太短」訊息兩層比例 | 成立 | 採用 | §3.3 擋下 |
| 2-18 | ② | nit | 英文統計名、正負號 | 成立 | 採用；T-SC16 鎖住 | §3.3、T-SC16 |
| 2-19 | ② | nit | 「比較時段」欄重複 | 成立 | 採用；T-SC14 | §3.3 表格、T-SC14 |
| 2-20 | ② | nit | 兩顆返回鈕 | 成立 | 採用：帶入時「← 歷史分析」改次要連結；側欄見 1-22 | §3.3 標題區、§3.2.4 |
| 2-21 | ② | nit | 只有建模用的那段 | 成立 | 採用；T-SC8 | §3.3、T-SC8 |
| 2-22 | ② | nit | 帶入後自動按比較 | 成立（可選） | **不採**：預設組合使用者應先看一眼（例如模型太短時改了基準）；帶入時選單要讀模型檔（時間未量）；自動計算會在使用者沒按的時候跑。W 走查照實計步數 | §2.2 |
| 2-23 | ② | nit | Q3 與 user_choices 第 5 點 | **屬實**（`user_choices.md` 第 2439 行） | 採用：Q2 註明一併結案，列出要同步的文件 | §9 Q2 |
| 2-24 | ② | nit | §0、Q1 的術語 | 成立 | 採用：§0 第 4 點、Q1 改白話，數字移到 §1.3 | §0、§9 Q1 |

---

## 13. 我漏的／我審錯的

**我審錯的（初稿寫錯、紅隊指出或我修訂時自己發現）**

1. **「既有 5 條測試不改、照綠」是錯的**：我自己的第 5、7 步會讓其中 4 條被擋下（1-1）。我只查了「誰呼叫 `segment_view`」，沒有拿新規則算一次既有測試的資料夠不夠長。修訂時用探針（M13）實際算過。
2. **§8.1 拿「基準 440 筆」說剛好夠，對照錯數字**：440 是精靈要選的基準段長度，模型實際學的是它的一半（1-2、2-1）。結果是主流程的預設組合在最常見的情況下「不能比」，等於沒解決重選。
3. **「波動」一詞撞名**：表格的 z 與產線頁的「幾個正常波動」差一個數量級，我卻用同一個詞，還寫了一句只在單一合成資料量過的「通常也會到雜訊帶」（1-4、2-2）。
4. **自己前後矛盾的兩處**：時間文字說「在畫面層組」，`notes` 與選項卻在後端產生中文含時間（1-9）；§5 寫「驗收 T-SC10～T-SC17」，§6.3 卻沒有定義 T-SC17（修訂後補上 T-SC17）。
5. **把未驗證的上界寫成保證**：「最多約 10 秒」只在一種合成資料上量過（1-10）。
6. **理由寫錯**：`seg-ctx` 與「目前使用者」的保存機制不同（1-15）；1/10 是統計可信度、不是計算可行性（1-16）；MacGregor & Kourti 的內容摘述標成 VERIFIED，其實 crossref 只核過書目（1-16）。
7. **設計了 3 個殺不掉的變異目標，另有一條重複測試**（1-12）：我寫「變異目標」時沒有回頭確認夾具真的能區分兩種做法。
8. **初稿的 Q2 代價句與已有裁決不符**，而且把一個可以依裁決決定的事丟回給使用者（1-11）；同時漏寫了試點中「每月套用」會讓按鈕消失的真正代價（2-8）。
9. **讀碼時沒注意到的程式事實**：舊呼叫的 `_open_line` 位置參數與 Dash 宣告順序（1-14）；`build_model_for_process` 只存成待啟用、夾具少了啟用（1-19）；版面在 import 時建（2-14）。

**我漏的（初稿沒考慮到）**

1. 照 `score_timeline` 的兩個「不判定」條件（門檻衝突、訓練列不合法）處理選單（1-3）。
2. 帶線的函式停機門檻必須必填、讀不到設定時不能默默用預設值（1-5）。
3. 即時線的產品規則、30 天範圍、整條讀入的成本（1-6）；而且 `segment_view` 本身對 `st-` 也會整條讀入（修訂時自己發現，§3.2.5 第 2 步、T-SC20）。
4. 兩段重疊、比較模型學過的資料（1-7）。
5. 從歷史分析與從產線帶入，同一份資料切出不同的段（1-8）。
6. 試點電腦沒有示範資料，兩段比較預設就讀不到、而且沒有任何訊息（2-3）——我知道試用指南列了這一條，卻沒有把它當成 T7 要解決的情境。
7. 按鈕放在要等完整趨勢算完的地方，位置是為了測試好寫，不是為了使用者（2-4）。
8. 舊 `note` 的 Holm 句在選 (a) 之後會和新說明矛盾（1-13）；T7-a 提早落地時舊畫面會悄悄只比 60 筆（2-12）。
9. 修訂時自己補查的：`segment_drift_view` 的最少筆數用 `int` 不是 `⌈⌉`（改成同一個算式）；第 9 步「基準至少 10 倍」其實已由第 7 步的 1/10 上限推得出來，改成只用來決定訊息要叫人改基準還是改比較時段。

**紅隊審錯或我不採的（Rule 7 擇一，理由在 §12）**

- 2-15 的前提「PI 匯出檔沒有產品欄 → 每次比較都有橘字」不成立：匯入時一定要有產品欄或固定產品；改成處理「產品是固定值」這個真正的情況。
- 2-11「筆數 × 參數數」預算：補量顯示參數數不是時間的主因，擇 ① 的 1,000 筆。
- 2-9「雜訊帶分隔列」、2-5「換線前的那段」標字、2-22「帶入後自動比較」：不採，理由見 §12。
- 1-4 的 (ii)「改用效果量」：不採，理由見 §12（最小、最大、全距有長度偏差，等於引入新方法）。
