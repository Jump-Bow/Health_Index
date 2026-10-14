# 13a UI-G4b 檢查報告看單一時段的參數排行——設計（修訂稿）

- **狀態**：修訂稿（2026-10-14）。初稿經兩位獨立紅隊審查（「技術正確與相容」「現場落地與簡單性」，兩位都是 APPROVE_WITH_CHANGES），本稿依審查意見修訂：must 全部處理、should 處理或寫理由、衝突擇一寫理由；紅隊的事實主張先讀碼或探針查證。處理對照見 §12，我自己漏的與審錯的見 §13。下一步：依本稿寫 `docs/handoff/specs/P1-UI-G4b.md`。
- **使用者裁決**：2026-10-14 G4-1 選 B（`decisions_log.md`「使用者裁決（2026-10-14，UI-G4 規格的兩題）」）：檢查報告要看得出是哪個參數偏了；另開小批、先補設計；用產線頁同一套參數排行。裁決時使用者看到的選項原文（`pending_decisions.md` G4-1 B）是「讓檢查報告可以『點某一段，看這段各參數的偏移排行』，用產線頁已經在用的同一套排行計算」，預估「多 1 個 callback、3–4 條測試」（實際範圍見 §0、§5）。
- **依據的程式**：HEAD `408c26f`（＝`2bb828e` P1-UI-G4＋交接文件）。
  - 初稿撰寫時：與本批有關的 10 個檔和我在任務開始時複製的程式（暫存區 `code\`）逐字相同。
  - **修訂時（2026-10-14）重新比對**：`frontend/data_workspace.py`、`candidate_workspace.py`、`replay_workspace.py`、`api_sources.py`、`src/health_index/deploy/data_workspace.py`、`demo.py`、`workspace_datasets.py`、`alarms.py` 與 HEAD 相同（`git diff HEAD` 為空）。`frontend/demo_app.py`、`fleet.py`、`workbench.py` 在工作樹有 **P1-6 B 尚未 commit 的改動**：`demo_app` 改 `_live_view`、`_live_result`、`_chart_time` 附近；`fleet` 改 `line_detail_data`、`live_realtime`、`detail_panel`；`workbench` 改 `REENTRY_*` 常數、`reentry_block`、`episode_notes`。本批要改的是 `fleet.variable_trend_figure`、`workbench.instrument_card`／`BUSY_*`／`AUTOSCROLL_TARGETS`，不改 `demo_app`——**不重疊**（逐段看過 diff）。
  - 下文一律以函式名定位，行號只供參考。
- **探針**（全部在暫存複本做，`HEALTH_INDEX_DATA_DIR／MODELS_DIR` 指到自己的資料夾並在腳本開頭 assert 不在 repo 的 `data/` 底下；沒有啟動伺服器；沒有建 junction）：程式複本 `scratchpad\g4b\code\`；初稿腳本 `scratchpad\g4b\probe\`（`probe_map.py` 列號對應、`probe_rows.py` 報告欄位、`probe_cost.py`／`probe_cost2.py`／`probe_prof.py`／`probe_light.py` 成本、`probe_fixture.py` 測試夾具可行性、`probe_light_map.py` 本設計做法與產線頁整套逐段比對）；**修訂時加的腳本** `scratchpad\g4b\rev\`（`probe_rev.py`：`fx8` 夾具的持續觸發段、前兩名是否同分、沒觸發的段主因 |z|；`probe_tie.py`：殘差只剩 1 維時每個參數分數是否相同；`probe_map_fast.py`：`two_machines` 夾具改用快速設定後的觸發段與列號）；資料 `scratchpad\g4b\run_*`、`scratchpad\g4b\rev\run*`。主代理放進 repo 時，請把 `probe\*.py` 與 `rev\*.py` 複製到 `docs/handoff/designs/p1/uiflow_probes/g4b/`。
- **使用者資料**：只讀過 `data/workspace/catalog.sqlite3` 的大小與 sha256（`af899543…08f6e`，未變）；`data/models` 不存在。沒有開啟或改寫任何使用者資料。

---

## 0. 白話摘要（給使用者）

**現在的問題**：在「資料管理」用舊模型檢查新的 CSV 之後，報告只畫出每個時段的健康度、哪幾個時段觸發，**看不出是哪個參數偏了**（畫面走查 T4 的死路）。

**做完之後**：

1. 報告的健康度圖上方多一行（只有觸發時才出現）：「有 N 個時段觸發（其中 M 個持續觸發）。點圖上的紅點，或在圖下方『看單一時段是哪些參數偏了』選一個，看是哪些參數偏了。」剛檢查完的報告、以前存的報告都看得到。
2. 滑到圖上的點，提示多一行**台灣時間**（紅點另寫「點一下看這個時段是哪些參數偏了」），和下面結果寫的時間對得起來。
3. **點紅點**，或從下拉選一個時段（**持續觸發的排在最前面**），下方出現這個時段的：
   - 時間、原檔第幾列，以及檢查當時的判定與健康度（照報告存的，不重算）；
   - **主因卡**：主因參數、偏高還是偏低、偏多少；
   - **這個參數的趨勢圖**：這個時段前後各 10 個時段，標出正常範圍；
   - **一起偏的參數前 5 名**與占比；
   - **看完之後可以做什麼**：這個畫面不開待辦、不通知任何人；是儀表或資料問題、是刻意的製程調整、還是確認異常，各怎麼走。
   主因卡與占比表和待辦的異常證據是同一組（產線頁告警列「看這個參數的趨勢」也是這一組）；排行算法和產線頁點時段相同。
4. 「每個參數都還在範圍內、只是彼此關係變了」的隱性偏移，主因卡寫「關係改變」，不會硬說偏高或偏低。
5. **只有觸發的時段才算排行**。點到沒觸發或無法判讀的時段，只寫判定、不算排行——沒觸發的時段如果也算，畫面上的字（「主因參數」「關係改變」）會把一個健康的時段講得像有問題。
6. **不改報告、不開待辦、不動首頁**。實測一個時段約 0.5 秒以內（10 萬列的資料也一樣；伺服器剛啟動後第一次稍慢）。

**這次查清楚的事（您裁決時要求先查）**：

- 報告每個時段記了兩種「列號」：一種是**每個生產段從 0 重新數**的位置（不能拿來對資料，對了會指到別的時段）；另一種是**原檔的實際列號**（每一筆都記了）。本設計用原檔列號去對，對不上就照實說「對不上，不顯示排行」，不猜。實測兩台機台交錯、中途換產品、停機、欄名和模型不同的資料，42 個時段全部對得上。
- 產線頁那套做法會把這個時段整個重算一次，有些資料要等 20–40 秒；本設計只算排行那一步，排出來的結果一模一樣，不到 0.5 秒。兩位審查者都同意這個做法。

**誠實交代**：

- **參數少時，排行常常分不出先後**。模型的參數數只比它內部用的「主要方向」數多 1 時（例如 3 個參數），每個參數的分數在數學上一定相同（已用探針驗證）。這時畫面**不顯示主因卡與趨勢圖**，改寫「這幾個參數分數相同，分不出哪個是主因，請一起核對」。22 個參數的資料，被改動的那個參數明顯排第一。
- 排行是「查核線索」，不是因果判定。
- **觸發的時段多時，要一個一個點**；畫面不會告訴你「這個月哪個參數最常排第一」。要不要做「觸發時段的主因彙總」，等畫面走查（UI-W）實際走過 T4 之後再請您判斷（§9）。
- 同一個報告畫面有**三種時間寫法**：報告上方的資料起訖用匯入時宣告的時區、健康度圖的橫軸是 UTC、新加的部分是台灣時間（圖上提示也加了台灣時間，點圖和結果對得起來）。要不要統一，交畫面走查判斷。
- **範圍比您裁決時看到的預估大**：預估是「多 1 個畫面動作、3–4 條測試」，實際是 3 個畫面動作（換報告時更新選單、點圖、顯示結果）、1 個讀資料的函式、6 條新測試、擴充 2 條既有測試。原因：您選的選項原文是「點某一段」，所以做了點圖；另留下拉，讓圖上點太密或用鍵盤時也選得到；再加上您要求先查清楚的列號核對，以及各種讀不到時的照實說明。若希望更小，可以只留下拉（少 1 個畫面動作與一部分測試）；本設計建議兩種都留。
- 沒有需要您現在決定的事（§9）。

---

## 1. 現況（HEAD `408c26f`，讀碼＋探針）

### 1.1 檢查報告怎麼產生、存什麼

- **產生**：畫面按「用所選模型檢查」→ `frontend/data_workspace.py` 的 callback `evaluate` → `DataWorkspace.evaluate(snapshot_id, registry_path, models_dir, model_id, declaration)`（`src/health_index/deploy/data_workspace.py`）→ `score_snapshot(bundle, frame, mapping, declaration, …)` 逐段評分。
- **保存**：報告整份 JSON 以內容雜湊封存成 `artifacts/<sha256>.json`（`DataWorkspace._seal`），目錄表 `reports` 只存索引（id、標題、資料版本、模型、狀態、路徑、sha256）。讀回用 `DataWorkspace.report(report_id)`，會核對 sha256；**報告不能改**。
- **報告內容**（`probe_rows.py` 實印）：
  - `snapshot`：評分當時資料版本的**整筆紀錄**（含 `summary.machines`、`mapping`、`data_sha256`；G4 之後另有 `header`）。
  - `model`：`id`、`version`、`process_id`、`display_name`、`sha256`、`path`（**評分當時模型檔的封存複本** `artifacts/<sha256>.joblib`，在資料工作區裡）、`x_columns`。
  - `declaration`：`machine`、`product`、`feature_map`（模型欄名 → 資料欄名，D2b 的欄位對應）、`model_units`、`sample_seconds`、`anchor`、核對人與依據。
  - `result.points`：每個時段一筆，內容是 `asdict(WindowScore)`（`start`、`end`、`health_index`、`subscores`、`hard_gates`、`raw_alarm`、`persisted_alarm`、`consecutive`、`fwer`、`status`、`reasons`、`model_version`）＋`segment`（生產段號）＋`timestamp`／`end_timestamp`（UTC ISO）＋**`source_rows`（這個時段每一筆的原檔列號，全部都記）**＋（無法判讀時）`invalid_inputs`。順序＝`score_snapshot` 依資料順序逐生產段（`groupby(…, sort=False)`）逐段附加。
  - `result.segments`：每個生產段（換產品、模式、停機缺口才切）一筆，同樣有 `source_rows` 與 `reason`。
  - 報告**沒有**任何「哪個參數貢獻最多」的欄位（G4 規格 §2.6 已查證）。
- `source_rows` 與 `segment` 從資料管理第一個 commit（`a183377`）起就有：**所有已存的檢查報告都有**（`git log -S`）。

### 1.2 畫面現在長什麼樣

- 「接下來要做什麼？」選「用原模型檢查」時，`dm-existing`（③ 用既有模型檢查）下方是 `dm-existing-reports`「已保存的檢查報告」：`dm-report` 下拉（placeholder「檢查完成後自動保存；重新開啟不會重算」）→ `dcc.Loading(html.Div(id='dm-report-body'))` → 下載 JSON 按鈕。
- `display_report(report_id)` → `report_view(report)`：標題、狀態、模型與資料（資料起訖用 `local_span`，**以匯入時宣告的時區**顯示並附 UTC）、四個數字（可評時間窗、X 觸發窗、持續觸發窗、未納入列數）、品質未判定、無法判讀的時段（依儀表）、分段規則、**一張健康度圖**、核對紀錄與分段原因（JSON）。
- 健康度圖：**每個生產段一條線**（一個 trace），觸發（`raw_alarm` 為真）的點紅色；`customdata` 每點三格（狀態、原列首、原列尾），hover 寫 `%{x}`、健康度、狀態、「原列 a–b」；`x` 是報告存的 UTC 時間字串，橫軸標題「資料時間（UTC；台灣時間＝UTC＋8 小時）」——所以 **hover 的時間也是 UTC**（與橫軸同一個值；瀏覽器實際呈現未另驗）。
- 圖**沒有 id**、點了沒有任何反應；整個報告區**沒有任何逐段下鑽**。
- G4 之後：檢查完成的訊息有兩顆「下一步」，而且 `evaluate` 把 `dm-report.value` 設成剛完成的報告，報告顯示在訊息下方。**重新開啟舊報告時沒有這則訊息**。

### 1.3 時段與原資料列號怎麼對應（使用者裁決要求先查的）

**結論：報告每個時段的 `start`／`end` 不能拿來對資料；要用 `source_rows`。對法已用探針驗證。**

1. **`start`／`end` 是「生產段內」的位置，每段從 0 重新數**：`score_snapshot` 對每個生產段各自呼叫一次 `poll_once`。實印（`probe_rows.py`）：第 20 個時段屬生產段 3，`start/end = 0/20`，原檔列 1002–1040；它在 M1 資料集裡其實是第 500–520 列。直接拿 `start`／`end` 去下鑽，會指到第一個生產段的資料（**錯的參數**）。這也是 L3 在套用線證據頁寫「報告的列號是段內列號，不拿別的資料畫」的原因（`demo_app._event_evidence_view` 註解）。
2. **原檔列號 `source_rows` 是每一筆都記的**，而且在原檔裡不一定連續：兩台機台交錯時，M1 的一個時段是原檔第 2、4、6…40 列。
3. **自家資料集 `ws-<資料版本 id>-m<k>`**（`workspace_datasets.build`，P1-7）＝同一份資料版本（`snapshot_frame`）**篩出第 k 台機台、照原順序、重新編號**；k＝該機台在 `summary.machines` 的序號（1 起算）。`score_snapshot` 評分時也是 `frame[frame.machine_id == machine]`、同樣順序。所以**一個時段的各筆在 `ws-…-m<k>` 裡是連續的一串**，起點就是 `source_rows[0]` 所在的那一列。
4. **探針驗證**（`probe_map.py`）：兩台機台交錯、M1 中途換產品 B 再換回 A、M1 停機 60 分鐘、一格 -9999、資料欄名與模型欄名不同而且 FEED／TEMP **互換**：
   - 把報告各生產段的 `source_rows` 依序接起來 ＝ `ws-…-m1` 的 `source_row` 欄（逐筆相同）；`source_row` 在資料集裡不重複。
   - 42 個時段全部能在 `ws-…-m1` 找到唯一起點、而且該處連續 `len(source_rows)` 列的 `source_row` 與報告逐筆相同。
   - 用這個列號呼叫產線頁的 `demo.window_detail(…, feature_map=declaration.feature_map)` 重算，42 個時段的觸發與 `subscores`（四位小數）**全部與報告相同**。
5. 讀資料用的資料夾：`ws-` 資料集依環境變數 `HEALTH_INDEX_DATA_DIR` 找資料管理資料夾（`workspace_datasets.data_dir()`）；畫面的 `DataWorkspace(data_dir)` 用 `demo_app` 啟動時以同一個 `storage.resolve_dirs(os.environ, …)` 算出的資料夾。**正式執行時兩者相同**；只有測試或手動傳不同資料夾時會不同。初稿為此加的「資料夾一致檢查」在修訂稿刪除（§12 F-N4）：讀不到時的訊息改寫成指名資料夾（§3.4 第 6 步）就夠了。

### 1.4 可沿用的零件（產線頁、待辦證據、驗證區）

- **產線頁點時間線一段**：`demo_app._detail` → `demo.window_detail(bundle_path, name, start, end, tag_map=…, feature_map=…)`：
  1. 讀資料集、依 `feature_map` 改欄名（`frame.rename(columns={資料欄: 模型欄})`）、取 `[start, end)`；
  2. **`poll_once` 重新評分這一段**；
  3. `build_alarm_event(bundle, score, X)` → `top_contributors`＝`hi.mspc_.rbc_spe(X).mean(axis=0)` 由大到小、**分數捨到小數第 4 位**（**只看模型與這一段的資料，與分數無關**）→ `rbc_ranking`；
  4. `direction_of(m.mean_, m.std_, X, 排行第一的欄, variable=…, column_name=…, data_column=feature_map[…])` → 主因偏高偏低、偏多少（L3 的五個鍵）；
  5. 另算 T²／SPE 原始值、可信度、軟測量、判讀一句話。
  - **產線頁一般檢視顯示的是**：判讀、是否觸發與可信度、品質證據、「優先核對的製程參數：X」、偏高偏低一句（`wb.direction_line`）、參數趨勢（`_evidence_trend`）——**沒有主因卡，也沒有占比表**；數字與排行在工程師檢視。
- **主因卡＋占比表這一組**是待辦的異常證據畫面（`demo_app._event_evidence_view`）；產線頁告警列「看這個參數的趨勢」（`_line_evidence`）也是叫它。零件（L3，`171156b`）：`wb.instrument_card(item, unit=)`（主因卡；資料欄名和顯示名稱相同時會加「可請工程師設定位號對照」）、`wb.direction_detail`（偏多少；|z| < 1 時接 `RELATION_TEXT`「異常在於它和其他參數的關係改變——…」）、`wb.contributor_table(ranking)`（表頭「一起偏的參數（前 n 名）」與占比）、`demo.variable_trend(name, column, start, end, pad_rows=)`（只讀那一欄、不載模型）＋`fleet.variable_trend_figure(trend, direction, unit=)`（數值線、正常範圍帶、「最嚴重的一段」淡紅底、其他產品灰底、|z| < 1 時的關係註記；**標題固定「{name} 在異常前後的數值」**）、`wb.declared_unit(name, column)`、`wb.data_span(start_ts, end_ts)`（台灣時間的時段寫法）。
- **套用線的主因**：`monitor._workspace_detail` 用「報告存的分數重建 `WindowScore` ＋`build_alarm_event`＋`direction_of`」，**不重新評分**、以 `source_rows` 取資料——本設計 §3.3 做法的既有先例。
- **驗證區的逐段明細** `replay_workspace` 的 callback `window_detail`（`rv-window` 下拉「查看單一視窗的參數與判定」）：選項值是字串 `'reference:0'`；判定一句（持續告警，請核對製程／原始觸發，尚未達持續告警條件／本窗未觸發；產品品質仍未判定／本窗無法判讀）、各參數原始曲線、JSON；例外一律 `except Exception` 顯示「無法顯示視窗」；**沒有排行**。本設計的下拉沿用它的做法（字串值、一律接住例外），但**判定的字不沿用**（§3.6，§12 F-S7）。

### 1.5 HEAD 與工作樹

- G4 已 commit 為 `2bb828e`（另有交接文件 `408c26f`）；本批建在它之上。
- G4 對本批有影響的部分：
  1. `evaluate` 成功時的訊息與兩顆「下一步」：**本批不動**（指路句改放在 `report_view`，§3.1，§12 F-S9）。
  2. `dm-check-next`、`NEXT_HINTS`、`dm-last-report`、`next_step`：不動。`next_step` 處理 pattern 輸入的寫法（`ctx.triggered_id`＋`ctx.triggered[0]['value']`，重新掛載的按鈕不動作）是本批 `pick_window` 的範本；G4 測試 T-W4b 也查證了「選項外的值寫進 Dropdown 會被清掉」——本批因此讓**每個點都有對應的下拉選項**（§3.1）。
  3. `create_snapshot` 多記 `header`：新報告的 `snapshot` 也會帶 `header`；§3.4 第 4 步比對整筆紀錄，兩邊同時有或同時沒有，不受影響。
  4. `report_view`、`display_report`、`dm-existing-reports` 區塊：G4 沒有改。
- 工作樹裡進行中的 P1-6 B 也改 `workbench.py`、`fleet.py`、`demo_app.py`，但改的函式與本批不重疊（見檔頭）；本批排在它之後（checkpoint 順序），照 P1-6 B 的結果接著改。

### 1.6 修訂時補查的程式事實（紅隊主張逐條讀碼或探針確認）

1. **機台一律是文字**：`normalize_frame` 對機台欄做 `astype(str).str.strip()`；`summary.machines` 是排序過的文字清單；宣告的機台來自同一份清單——數字機台也是文字比對（讀碼確認；初稿列為 NOT VERIFIED，已移出）。
2. **`rows_text` 交錯時的寫法**：傳 `dict(rows=20, source_rows=前 5 筆, last_row=40)`、原檔列 2、4…40 → 「2–40 之間」（讀碼確認：首尾差 +1 ≠ 筆數、筆數 > 給的筆數；初稿列為 NOT VERIFIED，已移出）。
3. **沒觸發的時段主因幾乎都 |z| < 1**：`fx8` 夾具 60 個時段中 53 個沒觸發，主因 |z| 全部 < 1（最大 0.47）（`probe_rev.py`）——照搬主因卡，53 個都會寫「關係改變」。
4. **同分的結構原因**：`rbc_spe` 的殘差投影是 `I − P_k P_kᵀ`；殘差只剩 1 維（參數數 − 主成分數 ＝ 1）時，每個參數的分數在數學上都等於 SPE。探針（3 個參數、2 個主成分）：每列每欄與 SPE 的差最大 2×10⁻¹⁵，窗平均三個都是 0.2597；`argsort` 倒過來的順序是 [0, 2, 1]（`probe_tie.py`）——第一名由浮點誤差決定，等於隨便挑一個（紅隊說「通常是最後一個模型欄」，這次探針是第一欄，所以只能說「任意」）。
5. **例外種類**：`bundle.load` 指紋重放不符拋 `BundleIntegrityError`（繼承 `RuntimeError`）；`rbc_spe` 在 `np.errstate(divide='raise', invalid='raise')` 內，數值退化拋 `FloatingPointError`；取不存在的欄拋 `KeyError`；讀檔失敗 `OSError`；`workspace_datasets` 讀不到拋 `WorkspaceDataUnavailable`（`ValueError` 子類，訊息開頭「找不到這條線的建模資料…」，另有 `why`、`data_dir`、`title` 屬性）。
6. **`window_detail` 的改名衝突**：`rename(columns={資料欄: 模型欄})` 時，若某個模型欄名剛好也是資料裡另一個沒對應的欄，會冒出兩個同名欄（紅隊探針印出 `['A','A','B']`）。`score_snapshot` 允許這種對應。本設計主做法依 `feature_map` 直接取資料欄，不受影響（§3.3-2）。
7. **`fx8`、`two_machines` 夾具的觸發段**（修訂探針）：`fx8` 觸發 48、49、50、51、53、54、57（7 個），其中 49、50、51、54 持續觸發；7 個排行第一都是 TI103、前兩名都不同分、主因 |z| ≤ 0.39。`two_machines` 改用 `fast_config`、`compute_fwer=False` 後：觸發 34–41（8 個，35–41 持續觸發），第 16 個無法判讀；8 個觸發段在資料集裡的起點**全部**和段內位置不同（T-PR2 的鑑別力仍在）。

---

## 2. 目標與不做的事

**目標**（T4「報告看不到是哪個參數」歸零）：

1. 檢查報告上任選一個**觸發的時段**（點圖或下拉），看到與產線頁同一套排行算出的主因卡、參數排行、參數趨勢圖。
2. 列號對應用原檔列號、逐筆核對；對不上、資料或模型被換過、讀不到，**照實說原因、不顯示排行**（Rule 12）。
3. 判定一律照報告保存的（報告是封存證據）；排行只是附加的查核線索。
4. 不改報告格式、不寫任何檔；舊報告照用。
5. 畫面上的字不能把排行講過頭：沒觸發不算、同分不點名、不出現「告警」、標題不寫「異常」與「最嚴重」。

**不做**：

| 項目 | 原因／去向 |
|---|---|
| 沒觸發的時段計算排行 | 健康的時段算出來的排行，搭配主因卡、關係註記、「一起偏的參數」表頭，會把健康講成有問題（§1.6-3；§12 T-M1）。只寫判定與一句「不計算參數排行」。 |
| 檢查完成後自動選「最嚴重的一個時段」並計算 | 報告區的承諾是「重新開啟不會重算」。使用者點了才算（一個時段 <0.5 秒）。 |
| 開報告時預先算好每個時段的排行、或把排行存進報告 | 報告封存不可改；收益只有省 0.5 秒（Rule 2）。 |
| 觸發時段的主因彙總（「這個月哪個參數最常排第一」） | 使用者選的是 B「點某一段」（Rule 2）。列為候選項（每個時段約 0.03–0.1 秒、按需要才算），等 UI-W 實際走過 T4 再請使用者判斷（§9）。 |
| 重新評分那個時段（呼叫 `demo.window_detail` 整套） | 判定已在報告裡；重評分在部分資料上一段 18–37 秒（§7）。 |
| 顯示 T²／SPE 原始值、各層 p-value、軟測量 | 產線頁一般檢視也不顯示；檢查報告只檢查 X。 |
| 位號對照（`tags/<資料集>.json`） | 檢查報告沒有「這是哪個資料集的位號表」的依據；位號表本身是 NOT VERIFIED 的佔位設定。主因卡寫模型欄名，欄名不同時附「資料欄 …」；**主因卡不顯示「可請工程師設定位號對照」**（這個畫面設了也不會變，是走不通的提示；§12 F-S4）。 |
| 驗證區（`rv-window`）也加排行；套用線待辦畫參數趨勢 | 不在裁決範圍。§3.4 的對應方法對驗證報告同樣適用，之後要做可沿用。 |
| 產線頁點段下鑽的用詞（「最嚴重的一段」「在異常前後」，以及點到沒觸發的段時也寫「關係改變」） | 同類問題，但 L3 的 T-I2 釘住現在的寫法，改它屬另一批（Rule 3）。本批新增的 `picked` 參數讓日後只要改一個引數；列入 17a／UI-W 待判斷（§8-8）。 |
| 統一報告健康度圖的時區 | P0 收尾定的寫法、有測試（`test_p0_closeout::test_data_management_report_axis_follows_data_timezone`）。本批只在 hover 加台灣時間（不動橫軸），讓點圖與結果對得起來；三種時間寫法要不要統一交 UI-W。 |
| 新的「下一步」按鈕 | Rule 2。看完之後怎麼走寫成結尾一句白話（§3.6），指路句放在報告圖上方（新舊報告都看得到）。 |
| 改 `replay_workspace`（抽判定一句共用） | 驗證區的字（「持續告警」「本窗」）和檢查報告的說法不同（檢查報告沒有發出告警）；本批自己用一組四個字，不動驗證區（Rule 3；§12 F-S7）。 |
| 偵測器數學、告警計數、開案、啟用關卡、驗收、報告內容 | 一律不動（Rule 3、Rule 5）。 |

---

## 3. 設計

### 3.1 畫面放哪裡、怎麼選

**報告圖上方的指路句**（`report_view` 改）：`result['raw_alarm_windows'] > 0` 時，在健康度圖正上方加一行小字「有 {N} 個時段觸發（其中 {M} 個持續觸發）。點圖上的紅點，或在圖下方「看單一時段是哪些參數偏了」選一個，看是哪些參數偏了。」（N、M＝報告的 `raw_alarm_windows`、`persisted_alarm_windows`）；沒有觸發時不加。圖仍是最外層 Div 的直接子元件（`test_p0_closeout` 依此找圖）。

**選時段的欄位**：在 `dm-existing-reports` 裡，`dcc.Loading(html.Div(id='dm-report-body'))` **之後**、「下載這份報告（JSON）」**之前**加：

```text
看單一時段是哪些參數偏了   [下拉 dm-window：點上圖的紅點，或在這裡選一個時段（持續觸發的排在最前面）]
（小字）點上圖的點，或在這裡選一個時段，看這個時段是哪些參數偏了。只是查看：不改報告、不開待辦。
[dm-window-body：這個時段的判定、主因卡、趨勢圖、一起偏的參數、看完之後怎麼走]
```

兩種選法，結果相同，都寫進 `dm-window.value`、由同一個 `show_window` 計算：

1. **點報告健康度圖上的點**：圖加 pattern id `{'type': 'dm-report-graph', 'report': <報告 id>}`；每個點的 `customdata` 多兩格：第 4 格＝這個時段在 `result.points` 的序號（整數，跨生產段連續編號），第 5 格＝hover 新增那一行的文字（觸發的點：「{shown_time(timestamp)}｜點一下看這個時段是哪些參數偏了」；其他點：「{shown_time(timestamp)}」）。新 callback `pick_window` 把點到的序號寫進 `dm-window.value`。**任何點都能點**（沒觸發的點會顯示判定與「不計算參數排行」），因為下拉列出全部時段——點到的值一定在選項裡（G4 的 T-W4b 查證過：選項外的值會被 Dropdown 清掉）。
2. **從下拉選**：選項由新 callback `window_choices`（Input `dm-report.value`）產生，換報告時清空選擇。順序：**持續觸發**的在最前（依報告順序＝時間）→ 觸發但還沒達到持續觸發的 → 其他（沒觸發、無法判讀，依時間）。選項文字含台灣時間、狀態、健康度（§3.6）。

**選項值用字串**（`'0'`、`'1'`…，＝序號的十進位字串），比照驗證區 `rv-window` 的字串值（Rule 11）；這樣第一個時段（序號 0）在 Python 與瀏覽器兩邊都不會被當成「沒有值」。轉換只用兩個小函式（`window_value`、`window_index`，§3.7）。

`show_window` 是使用者按的短計算：照 G1 §1.1 規則**整頁鎖定**（新 op `report_window`，計算中提示「計算這個時段是哪些參數偏了」），結果區 `dm-window-body` 加進 `wb.AUTOSCROLL_TARGETS`（算完捲到結果最上方）。

### 3.2 顯示什麼（由上而下）

**觸發的時段**（`raw_alarm` 為真）：

| # | 內容 | 來源 | 與既有畫面的關係 |
|---|---|---|---|
| 1 | 標題「這個時段：2026-09-01 14:20～14:39（台灣時間）· 原檔第 852–871 列」 | 報告存的 `timestamp`／`end_timestamp`（`wb.data_span`）、`source_rows`（`rows_text(dict(rows=筆數, source_rows=前 5 筆, last_row=最後一筆))`，與 `invalid_points` 同寫法） | 時間寫法同產線頁（L3 T-I13）；原檔列與 hover 的「原列 a–b」對得起來 |
| 2 | 判定（notice）：標題＝狀態四個字之一（§3.6），內文「健康度 0.430（檢查當時的結果）」 | **報告存的** `persisted_alarm`／`raw_alarm`、`health_index` | 判定不重算 |
| 3a | **不同分時**：主因卡 | `wb.instrument_card({'top_cause': 第一名, 'direction': direction}, unit=單位, tag_hint=False)` | 同一個函式；只關掉位號提示（§3.3-5） |
| 3b | **不同分時**：參數趨勢圖＋小字 | `demo.variable_trend(資料集, direction['data_column'], start, end, pad_rows=10×筆數)`＋`fleet.variable_trend_figure(…, picked=True)` | 同一組函式；`picked` 只改標籤、註記、標題的字（§3.3-4） |
| 3′ | **同分時**（排行第一名和第二名分數相同，含全部為 0）：警示 notice「這幾個參數分數相同，分不出哪個是主因」，**不顯示主因卡與趨勢圖** | `ranking` | 產線頁沒有（L3 已知限制）；本批只在檢查報告這樣做 |
| 4 | 一起偏的參數前 5 名與占比 | `wb.contributor_table(ranking)` | 同一個函式 |
| 5 | 結尾小字兩句：查核提醒＋看完之後怎麼走（§3.6） | 固定字串 | 第一句與待辦證據同一句 |

**沒觸發的時段**（`raw_alarm is False`）：只顯示 1、2；判定內文「健康度 0.912（檢查當時的結果）。這個時段沒有觸發，不計算參數排行；要看是哪些參數偏了，請選觸發的時段（圖上的紅點）。」**不讀資料、不載模型**；不出現「主因參數」「關係改變」「一起偏的參數」。

**無法判讀的時段**（`raw_alarm is None`）：只顯示 1、2；判定內文「{reason_text(point)}。無法判讀的時段沒有參數排行。」（`reason_text` 例如「PRES 5 筆無效值（原檔列 232–236）」）；**不讀資料、不載模型**。

**算不出來**（資料版本讀不到、模型檔被改、對不上、程式環境重算不符、任何其他例外）：`wb.notice('這個時段的參數排行算不出來', 原因, 'warning')`，報告本身照常顯示。趨勢單獨讀不到時，只把趨勢那一格換成「這個參數的趨勢讀不到：…」，其他照顯示（同 L3）。

### 3.3 資料從哪裡讀、怎麼算

1. **新方法 `DataWorkspace.report_window(report_id, index)`**（`src/health_index/deploy/data_workspace.py`；計算與讀檔放 deploy 層，畫面只呈現）。回 `dict(point, dataset, start, end, ranking, direction, feature_map)`；不寫任何檔。步驟見 §3.4。用到的 `workspace_datasets`、`build_alarm_event`、`WindowScore`、`direction_of` 在函式內 import（同 `monitor._workspace_detail` 的寫法，避免循環匯入）。
2. **排行與主因（與裁決紀錄字面不同之處，Rule 7 擇一；兩位審查者都同意）**：
   - 裁決紀錄寫「沿用產線頁同一套參數排行（`demo.window_detail`，D2b 已支援欄位對應）」。
   - **擇**：不呼叫 `demo.window_detail` 本身，改呼叫它裡面算排行與主因的**同一組函式**：以報告存的分數重建 `WindowScore` → `build_alarm_event(bundle, score, X).top_contributors`（就是 `window_detail` 的 `rbc_ranking`）；`direction_of(m.mean_, m.std_, X, cols.index(第一名), variable=第一名, column_name=第一名, data_column=feature_map[第一名])`（就是 `window_detail` 的 `direction`，差在不套位號表，見 §2）。這正是 `monitor._workspace_detail` 的既有做法（Rule 11）。
   - **理由**：(a) 排行只看模型與這個時段的資料（`rbc_spe(X)`），與分數無關；判定報告已存。(b) `window_detail` 會先用 `poll_once` 把那一段**重新評分**；實測 10 萬列×8 參數的資料版本，偏移段一次 18.1 秒（含加強檢查 36.9 秒），19.5 秒花在重抽 200 次的漂移檢定（`drift.mmd_pvalue`，`probe_prof.py`）。同一段改用本做法 0.031 秒，排行第一名相同（`probe_light.py`）。(c) 逐段比對：本做法的 `ranking`、`direction` 與 `window_detail` 的 `rbc_ranking`、`direction` **逐項相同**——兩機台／換產品／停機／欄名互換的報告 41 個時段（`probe_light_map.py`），以及 `fx8` 的觸發段（`probe_fixture.py`）；T-PR2 把這一點釘成測試，日後誰改了產線頁那套排行或偏多少的算法，這條就紅。(d) **`window_detail` 有改名衝突**（§1.6-6）：模型欄名剛好也是資料裡另一個欄時，`rename` 後冒出同名欄、X 欄數變多、被判成無法判讀；主做法依 `feature_map` 直接取資料欄，不受影響。這是主做法較穩的另一個理由。
   - **使用者看到的差別**：沒有；只是等待從「通常不到 1 秒、少數 20–40 秒」變成「不到 0.5 秒」。
   - **備案**（主代理認為要照字面時）：`show_window` 改呼叫 `demo.window_detail(bundle_path, dataset, start, end, feature_map=…)`，用它的 `rbc_ranking`、`direction`；`report_window` 只做列號對應（多回 `bundle_path`）。**限制**：帶著 (d) 的改名衝突；計算中提示改寫「通常 1 秒內，偶爾約 20–40 秒」。`window_detail` 的改名衝突本身（產線頁即時線下鑽傳 `feature_map` 時也會碰到）請主代理另開項目，不在本批修。
3. **單位**：`wb.declared_unit(dataset, direction['data_column'])`（`ws-` 資料集回匯入時宣告的單位；同 L3）。只在不同分、要畫主因卡時查。
4. **趨勢圖**：`demo.variable_trend` 與 `fleet.variable_trend_figure` 都不改算法。`variable_trend_figure` 加**關鍵字參數 `picked=False`**（預設行為逐字不變，L3 的測試照綠）。`picked=True` 時：
   - 淡紅底的標籤由「最嚴重的一段」改 `TREND_PICKED`「選的這個時段」；
   - 隱性偏移的圖上註記由 `TREND_IN_RANGE_NOTE`（「最嚴重那一段的曲線在範圍內…」）改 `TREND_IN_RANGE_NOTE_PICKED`「這個時段的曲線在範圍內，但它和其他參數的關係變了」；`TREND_RELATION_NOTE` 本來就沒寫「最嚴重」，不變；
   - **標題由「{name} 在異常前後的數值」改「{name} 在這個時段前後的數值」**（§12 T-S1、F-S5）。
   - 趨勢區塊用新的小函式 `_window_trend`（`frontend/data_workspace.py`），**不搬** `demo_app._evidence_trend`（那個是給待辦用的：位號反查、舊待辦說明）；兩者共用取數與畫圖。讀不到時的寫法照 `_evidence_trend`（`KeyError` 取 `args[0]`，免得多一對英文引號）。重複的兩句小字照抄同一字面，G5a 盤點字串時一起處理。
5. **主因卡的位號提示**：`wb.instrument_card(item, *, unit=None, tag_hint=True)` 加關鍵字參數 `tag_hint`（預設不變，L3 的測試照綠）；`tag_hint=False` 時不加「可請工程師設定位號對照」。檢查報告傳 `False`（§2）。
6. **判定的字**：`frontend/data_workspace.py` 新純函式 `window_state(point)`，回四個字串之一（§3.6）；下拉選項與判定 notice 共用。不動 `replay_workspace`。

### 3.4 `DataWorkspace.report_window(report_id, index)` 的步驟

1. `report = self.report(report_id)`（核對報告 sha256）。`index` 是 bool、不是整數、或超出 `result.points` 範圍 → `ValueError('找不到這個時段，請重新選擇。')`。
2. `point = points[index]`；`feature_map = report['declaration']['feature_map']`。**`point['raw_alarm']` 不為真（沒觸發或無法判讀）→ 直接回 `dict(point=point, dataset=None, start=None, end=None, ranking=[], direction=None, feature_map=feature_map)`，不讀資料、不載模型。**
3. **資料版本一致**：`self._get('snapshots', report['snapshot']['id']) != report['snapshot']` → `ValueError('資料版本與已保存報告不一致，無法對到這個時段的資料。')`（同 `CandidateWorkspace.context` 的檢查）。
4. **機台序號**：`machines = report['snapshot']['summary']['machines']`；`machine = report['declaration']['machine']` 不在其中 → `ValueError(f'報告記的機台「{machine}」不在這份資料版本裡，無法對到這個時段的資料。')`；否則 `k = machines.index(machine) + 1`，`dataset = workspace_datasets.dataset_name(snapshot_id, k)`。
5. （初稿的「資料夾一致檢查」刪除：正式執行時兩個資料夾一定相同；資料夾不同時，第 6 步改寫後的訊息會指名讀的是哪個資料夾。正確性由第 3 步與第 7 步保證。§12 F-N4。）
6. **讀資料集**：`frame = workspace_datasets.build(dataset)[0].frame`（有程序內快取）。接住 `WorkspaceDataUnavailable as exc` → `ValueError(f'這份報告的資料版本「{title}」讀不到：{exc.why}（資料管理資料夾：{exc.data_dir}）。請確認 HEALTH_INDEX_DATA_DIR 指到當初匯入資料的資料夾，系統不會改用別的資料。')`（`title`＝報告存的資料版本標題，沒有就用 id）——原訊息「找不到這條線的建模資料」在這裡指錯方向（§12 T-N8）。
7. **對列**（模組層純函式 `match_rows(source_row_column, rows) -> (start, end) | None`）：在 `source_row` 欄找 `rows[0]`，**恰好一處**，而且從那裡連續 `len(rows)` 列的 `source_row` 與 `rows` **逐筆相同** → `(start, start + len(rows))`；否則 None → `ValueError(f'報告的這個時段（原檔第 {rows_text(…)} 列）對不上資料版本裡的列，不顯示排行（不猜）。')`。
8. **模型**（用的是**報告封存的那一份**，不是 registry 現在的版本）：
   - `self._bytes(report['model'])` 拋 `ValueError` → `ValueError(f'這份報告封存的模型檔核對沒有通過（{exc}），不計算排行。')`（摘要不符、路徑超出資料夾都會寫出原因）；拋 `OSError` → `ValueError('這份報告封存的模型檔不見了或讀不到，不計算排行。')`；
   - `bundle = load(str(self.root / report['model']['path']))`（模組既有的 `from .bundle import load`）拋 `BundleIntegrityError` → `ValueError('這份報告封存的模型在目前的程式環境重算不出建模時的結果（可能是套件版本變了或檔案損毀），不計算排行。')`。
9. **X**：`cols = list(bundle.x_columns)`；`X = frame[[feature_map[c] for c in cols]].iloc[start:end].to_numpy(dtype=float)`（依報告的欄位對應取資料欄，順序＝模型欄序）。
10. **排行與主因**：照 §3.3-2 重建 `WindowScore`（欄位與 `monitor._workspace_detail` 同一組寫法，`fwer=point.get('fwer')`，缺的鍵給同樣的預設）→ `ranking = [[str(c), float(s)] for c, s in build_alarm_event(bundle, score, X).top_contributors]`；`direction = direction_of(…)`。
11. 回 `dict(point=point, dataset=dataset, start=start, end=end, ranking=ranking, direction=direction, feature_map=feature_map)`。

其他例外（`KeyError`、`FloatingPointError`、`joblib` 讀檔錯誤…）不在這裡逐一改寫，由 `show_window` 一律接住（§3.7）。

### 3.5 舊報告相容

- **報告格式不變**、不加鍵、不回寫；所有已存報告都有 `source_rows`、`segment`、`timestamp`、`feature_map`、封存模型路徑（§1.1）。
- 分段規則調整前的舊報告：分段不同不影響對法——每個時段在機台資料集裡仍是連續的一串，對法只看原檔列。
- 舊報告的資料版本檔或封存模型檔不見了：只有選觸發的時段時顯示「這個時段的參數排行算不出來：…」，報告本身照常（`display_report` 不讀這兩個檔）。
- 若有更早的程式用不同順序評分（目前沒有發現），第 7 步逐筆核對會擋下、照實說。
- 報告圖上方的指路句與 hover 的台灣時間只用報告已有的欄位，舊報告也有。

### 3.6 畫面文字原文

**用詞**：本批新加的字，時間窗一律叫「**時段**」（欄位標題本來就是「單一時段」，產線頁 `BUSY_LABELS['window']` 也寫「這個時段」）；「段」在報告區另指「生產段」（分段規則、每段一條線），不混用（§12 F-S2）。

| 位置 | 文字 |
|---|---|
| 報告圖上方指路句（`raw_alarm_windows > 0` 才有） | 有 {N} 個時段觸發（其中 {M} 個持續觸發）。點圖上的紅點，或在圖下方「看單一時段是哪些參數偏了」選一個，看是哪些參數偏了。 |
| 報告圖 hover 新增一行 | 觸發的點：{shown_time(timestamp)}｜點一下看這個時段是哪些參數偏了；其他點：{shown_time(timestamp)} |
| 欄位標題 | 看單一時段是哪些參數偏了 |
| 下拉 placeholder | 點上圖的紅點，或在這裡選一個時段（持續觸發的排在最前面） |
| 欄位下小字 | 點上圖的點，或在這裡選一個時段，看這個時段是哪些參數偏了。只是查看：不改報告、不開待辦。 |
| 狀態四個字（`window_state`；下拉與判定標題共用） | 持續觸發：請核對製程／觸發（還沒達到持續觸發）／沒有觸發／無法判讀 |
| 下拉選項 | `{shown_time(timestamp)} · {狀態} · 健康度 {hi3}`（無法判讀時健康度「—」） |
| 結果標題（H4） | 這個時段：{data_span} · 原檔第 {rows_text} 列 |
| 判定 notice 內文（觸發） | 健康度 {hi3}（檢查當時的結果） |
| 判定 notice 內文（沒觸發） | 健康度 {hi3}（檢查當時的結果）。這個時段沒有觸發，不計算參數排行；要看是哪些參數偏了，請選觸發的時段（圖上的紅點）。 |
| 判定 notice 內文（無法判讀） | {reason_text(point)}。無法判讀的時段沒有參數排行。（`reason_text` 是空字串時寫「這個時段無法判讀。無法判讀的時段沒有參數排行。」） |
| 同分 notice（warning） | 標題「這幾個參數分數相同，分不出哪個是主因」；內文「排行最前面的 {n} 個參數（{名稱}）分數相同（四捨五入到小數第 4 位後），系統分不出哪一個是主因，請一起核對；參數少的模型常會這樣。各參數的曲線可以在上方「② 查看已保存的資料」選這份報告的資料版本與參數來看。」名稱：最多列 5 個，以「、」連接，超過寫「等」；資料欄名和模型欄名不同時寫「TI103（資料欄 D3）」 |
| 趨勢小字 | 顯示這個時段前後各 10 個時段。曲線在範圍內不代表沒事：系統看的是幾個參數之間的關係。（＋需要時「資料點多，每 {step} 筆畫成一點（平均）。」「灰底是其他產品的時段，正常範圍帶只適用於這個產品。」） |
| 趨勢讀不到 | 這個參數的趨勢讀不到：{原因} |
| 圖標題（picked） | {name} 在這個時段前後的數值 |
| 圖上淡紅底標籤（picked） | 選的這個時段（`fleet.TREND_PICKED`） |
| 圖上隱性偏移註記（picked） | 這個時段的曲線在範圍內，但它和其他參數的關係變了（`fleet.TREND_IN_RANGE_NOTE_PICKED`） |
| 結尾小字第一句 | 先核對資料有效性，再對照當時操作與檢驗紀錄。參數排序提供查核線索，不直接指定調整方向。 |
| 結尾小字第二句（看完之後怎麼走） | 這個畫面不會開待辦，也不會通知任何人。核對後：如果是儀表或資料的問題，修正後重新匯入再檢查；如果是刻意的製程調整、要用這份資料當新基準，就在上方「接下來要做什麼？」選「建立候選並比較」；如果確認是異常，請照現場的通報流程處理。 |
| 算不出來 notice（warning） | 標題「這個時段的參數排行算不出來」；內文＝例外訊息（§3.4 的改寫或原訊息） |
| 計算中提示（`BUSY_LABELS['report_window']`） | 動作「計算這個時段是哪些參數偏了」；通常時間「通常 1 秒內」（出處：本文 §7 實測，寫在該行註解）；整頁鎖定 |

新字串都不含 G5a 預定的禁止詞（SPE、T²、RBC、golden、campaign、「X 參數」等），也**不含「告警」**（檢查報告沒有發出告警；§12 F-S7）。報告原有的「X 觸發窗」由 G5a 統一改。不提監控對象名稱（不受 G5b「產線」影響）。

### 3.7 函式與 callback 一覽

| 名稱 | 位置 | 輸入 → 輸出 | 備註 |
|---|---|---|---|
| `DataWorkspace.report_window(report_id, index)` | deploy `data_workspace.py` | → `dict(point, dataset, start, end, ranking, direction, feature_map)` | §3.4；不寫檔 |
| `match_rows(column, rows)` | 同上（模組層純函式） | → `(start, end)` 或 None | §3.4-7 |
| `window_value(index)` ／ `window_index(value)` | frontend `data_workspace.py`（純函式） | int → `str(index)`；值 → int 或 None | `window_index`：只接受全是數字的字串（或非 bool 的 int），其餘（None、''、'x'、True）→ None。**`'0'` → 0** |
| `window_state(point)` | 同上（純函式） | → 狀態四個字之一 | §3.6 |
| `window_options(result)` | 同上（純函式） | → 下拉選項（value＝`window_value(序號)`；持續觸發 → 觸發 → 其他，同組依報告順序） | §3.1 |
| `window_from_click(click)` | 同上（純函式） | clickData → 序號 int 或 None | 取 `points[0].customdata[3]`；整數（或整數值的浮點數）才算，bool 與其他 → None；**0 回 0** |
| `report_window_view(info, *, unit)` | 同上（純函式） | → `html.Div` | §3.2；`info` 是 `report_window` 的回傳 |
| `_window_trend(dataset, direction, start, end, unit)` | 同上 | → 圖＋小字，或「讀不到」 | §3.3-4 |
| `report_view(report)` | 同上（改） | 圖加 id `{'type': 'dm-report-graph', 'report': report.get('id') or ''}`；`customdata` 每點多第 4、5 格；hovertemplate 尾端加 `<br>%{customdata[4]}`；`raw_alarm_windows > 0` 時圖上方加指路句 | 圖仍是最外層 Div 的直接子元件；沒有 id 的報告（`test_p0_closeout` 的夾具）也能畫 |
| callback `window_choices` | 同上（新） | Input `dm-report.value` → `dm-window.options`、`dm-window.value`（None） | 選項與值同一次回應；沒有報告或讀不到 → `([], None)`（錯誤由 `display_report` 說明）；不設 `prevent_initial_call`（同 `display_report`） |
| callback `pick_window` | 同上（新） | Input `{'type': 'dm-report-graph', 'report': ALL}.clickData`，State `dm-report.value` → `dm-window.value`（allow_duplicate） | `prevent_initial_call=True`。**Dash 傳進來的是 list**，不直接交給 `window_from_click`：比照 G4 `next_step`，`t = ctx.triggered_id` 不是 dict、或 `t['report'] != (State 的報告 id or '')`（換報告載入中點到舊圖）→ `no_update`；否則 `window_from_click(ctx.triggered[0].get('value'))`，None（含重新掛載時 clickData 是 None）→ `no_update`，否則回 `window_value(序號)` |
| callback `show_window` | 同上（新） | Input `dm-window.value`，State `dm-report.value` → `dm-window-body.children` | `prevent_initial_call=True`；`running=wb.busy_controls('report_window')`；`window_index(value)` 是 None 或沒有報告 → `''`（**只在值不是序號時才當沒選，序號 0 照算**）；`report_window` 與畫面組裝**一律 `except Exception`** → 「這個時段的參數排行算不出來」notice（同 `display_report`、驗證區 `window_detail` 的寫法） |
| `variable_trend_figure(…, picked=False)` | `frontend/fleet.py`（加參數） | | 新常數 `TREND_PICKED`、`TREND_IN_RANGE_NOTE_PICKED`；`picked=True` 改標題 |
| `instrument_card(item, *, unit=None, tag_hint=True)` | `frontend/workbench.py`（加參數） | | `tag_hint=False` 不加位號提示 |
| `BUSY_OPERATIONS`／`BUSY_LABELS` 加 `report_window`；`AUTOSCROLL_TARGETS` 加 `dm-window-body` | `frontend/workbench.py` | | `demo_app` 的鎖定 store 與捲動註冊依名單自動產生，不必改 `demo_app`（技術紅隊已確認） |
| 版面 | `frontend/data_workspace.py` `layout()` | `dm-existing-reports` 裡 `dm-report-body` 之後加 `_field('看單一時段是哪些參數偏了', _select('dm-window', placeholder=…), 說明)`、`dcc.Loading(html.Div(id='dm-window-body', role='status'))` | 新 id 全頁唯一 |

`evaluate`、`next_step`、`replay_workspace` **都不改**。

---

## 4. 與 G4、L3、UI-W、G5a、P2（及其他批）的關係與不重複

| 批 | 關係 | 不重複／銜接 |
|---|---|---|
| **G4**（`2bb828e`） | G4 讓檢查完成後報告自動顯示、有「下一步」；但沒做原設計 B5-5 的「逐段看是哪個參數」（前提不成立）。 | 本批補上 B5-5 想解決的事，放在報告區本身。**不改 `evaluate`、`next_step`、`NEXT_HINTS`、`dm-last-report`**；指路句放在 `report_view`（新舊報告都看得到）。G4 的 T-W 測試不受影響。`pick_window` 沿用 `next_step` 處理 pattern 輸入的寫法。 |
| **L3**（`171156b`） | 主因卡、偏多少、單位、趨勢取數與畫圖、一起偏的參數占比全部沿用 L3 的函式。 | 不改 L3 的任何行為；`variable_trend_figure` 與 `instrument_card` 各加一個預設不變的參數。產線頁點段下鑽仍寫「最嚴重的一段」「在異常前後」（§2、§8-8）。 |
| **L3 套用線**（`monitor._workspace_detail`） | 同一種「報告存的分數＋同一組排行函式」做法。 | 不共用程式，只沿用做法；不改 monitor。 |
| **驗證區**（`replay_workspace`） | 下拉沿用字串值、一律接住例外的做法。 | **不改**；判定的字不共用（檢查報告不寫「告警」）。 |
| **UI-W**（走查） | T4「報告看不到是哪個參數」由本批歸零；需要瀏覽器確認的項目見 §10。 | W 照報告口徑計 T4 實數；另請 W 判斷 §8 的 3（三種時間寫法）、8（產線頁用詞）、14（觸發時段主因彙總要不要做）。 |
| **G5a**（用語） | 本批新增字串（§3.6）。 | 新字串先避開禁止詞；G5a 的動態掃描請把 `report_window_view`、`window_options`、`report_view` 的指路句加進掃描對象。 |
| **G5b** | 新字串不提監控對象名稱。 | 不受影響。 |
| **P2** | P2-Q2、P2-Q4 會改 `demo.window_detail`。 | 本批不呼叫 `window_detail`；T-PR2 只比對 `rbc_ranking` 與 `direction`，P2 的改動不會讓它紅；若 P2 改了排行或偏多少的算法，T-PR2 會紅，逼兩邊一致。 |
| **P3-7**（計算快取） | P3-7 設計寫「G4b 若需要快取，沿用 `compute_cache.cached`」。 | 一個時段 <0.5 秒，不需要快取（Rule 2）。§7 附帶發現交 P3-7 參考。 |
| **P3-10**（完整驗收） | R3.4.1★「下鑽：相對倍數排序…前 N 名參數貢獻」。 | 本批讓資料管理的檢查報告也有同一套下鑽，可作為該項的走查證據之一。 |
| **P1-6 B**（進行中、工作樹） | 也改 `workbench.py`、`fleet.py`、`demo_app.py`。 | 改的函式不重疊（檔頭）；本批排在其後。 |
| **17a** | 只改 `demo_app._build`。 | 不衝突；§8-8 的產線頁用詞問題建議列入 17a 或 UI-W。 |

---

## 5. 實作批次

**一批：13a UI-G4b（檢查報告看單一時段的參數排行）**

- **前置**：P1-6 B 已 commit（checkpoint 順序）；依本修訂稿寫 `docs/handoff/specs/P1-UI-G4b.md`。
- **範圍**：§3 全部。
- **範圍與使用者裁決時看到的預估不同**（「多 1 個 callback、3–4 條測試」）：實際 3 個 callback（`window_choices`、`pick_window`、`show_window`）、1 個 deploy 方法、8 個小函式（含 deploy 的 `match_rows`）、6 條新測試、擴充 2 條既有測試，外加 `fleet`／`workbench` 各一個預設不變的參數。理由見 §0；交接檔請照 §0 的白話向使用者說明。若主代理或使用者要縮小：只留下拉（刪 `pick_window`、`window_from_click`、`customdata` 第 4–5 格、圖的 pattern id、T-PR5(c)(d)(f) 的點圖部分、T-PR6 的 pattern 檢查、§10 的點圖項目），其餘不變。
- **改動檔案**：
  - 程式：`src/health_index/deploy/data_workspace.py`（`DataWorkspace.report_window`、`match_rows`）；`frontend/data_workspace.py`（版面、`report_view`、純函式 `window_value`／`window_index`／`window_state`／`window_options`／`window_from_click`／`report_window_view`／`_window_trend`、callback `window_choices`／`pick_window`／`show_window`）；`frontend/fleet.py`（`picked`、兩個常數、picked 標題）；`frontend/workbench.py`（`instrument_card` 的 `tag_hint`、`report_window` op 與提示、捲動目標）。
  - 測試：新檔 `tests/test_report_window_g4b.py`（T-PR1～T-PR6）；既有 `tests/test_ui_common_g1.py` 兩處擴充期望（§6.2）。
  - 文件：`docs/operator_manual.html`（「工程工具／資料管理」的「執行檢查，保存報告供回看」步驟加一段）、`docs/handoff/designs/p1/uiflow_design_final.md`（§6、§7 T4 實作註記）、devlog、交接檔（README §2.2、progress_log、checkpoint、specs/README）、`docs/index.html` 重產。
  - **不動**：`frontend/replay_workspace.py`、`frontend/demo_app.py`、`src/health_index/deploy/demo.py`、`workspace_datasets.py`、`monitor.py`、偵測器與 `health.py`、報告與資料版本的格式；`evaluate`、`next_step`。
- **驗收測試**（WHY 摘要；細節 §6）：
  - **T-PR1**：隱性偏移的檢查報告，選第一個選項（持續觸發），畫面點名被改動的參數、寫「關係改變」——本功能存在的理由；偵測停了或排行、對列壞了都要紅。
  - **T-PR2**：多機台、換產品、停機、欄名互換時，每個觸發的時段都對到當時評分的那幾筆，排行與主因和產線頁那套逐項相同；沒觸發的不讀資料、不載模型。
  - **T-PR3**：資料版本被換、模型檔被改、讀不到、程式環境重算不符、對不上、序號不對，一律照實說、不算。
  - **T-PR4**：畫面不把排行講過頭（沒觸發與無法判讀不算、同分不點名主因、不寫「告警」、趨勢壞了不影響其他、任何例外都有說明、看完有下一步）。
  - **T-PR5**：選時段的方式（下拉順序、換報告清空、點圖帶入正確時段、序號 0、點到舊報告的圖不動作、指路句只在有觸發時出現）。
  - **T-PR6**：接線（輸入輸出、pattern id 的鍵兩邊一致、鎖定與 prevent_initial_call）。
- **行為驗證**（第二位檢查者，隔離複本，port 8460–8469 擇一、只停自己的 PID）：見 §6.5。

---

## 6. 測試計畫

### 6.1 新檔 `tests/test_report_window_g4b.py`

**共用夾具**（每條測試各自建在 `tmp_path` 的子資料夾，`monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', <該工作區>)`，前後 `workspace_datasets.clear_cache()`；import `frontend.demo_app` 的測試照 `tests/test_ui_residue_g2.py` 開頭 assert 不是 repo 的 `data/`；呼叫 callback 用 `__wrapped__`，需要 `ctx` 的照 `test_ui_next_step_g4.py::test_tw4b…` 以 `monkeypatch.setattr(view, 'ctx', SimpleNamespace(triggered_id=…, triggered=[{'value': …}]))`）：

- `fx8`（`probe_fixture.py`、`probe_rev.py` 已驗證，整個建立＋檢查約 1.5 秒）：8 個參數、1,200 列、每分鐘一筆、單一機台與產品；3 個潛在因子＋雜訊、平均 50；第 960 列起把第 4 個參數改成 `100 − 原值`（**與其他參數的關係翻轉，平均與波動不變**）；資料欄名 `D0…D7`、模型欄名 `TI100…TI107`；模型用前 600 列、`p011_fixtures.fast_config()`、視窗 20、`compute_fwer=False`。探針：60 個時段；觸發 48、49、50、51、53、54、57，其中 **49、50、51、54 持續觸發**；7 個觸發段排行第一都是 TI103、前兩名都不同分、主因 |z| ≤ 0.39；前 600 列（第 0–29 個時段）沒有觸發；53 個沒觸發的時段主因 |z| 全部 < 1。
- `two_machines`（`probe_map.py` 的資料，改用 `fast_config`、`compute_fwer=False`，`probe_map_fast.py` 已驗證）：M1、M2 交錯；M1 第 400–499 分鐘產品 B、第 700–759 分鐘停機、第 850 分鐘起隱性偏移；M1 第 330 筆 P1＝-9999（宣告為無效值）；資料欄 `TEMP, FEED, P1`、模型欄 `FEED, TEMP, PRES`、`feature_map={'FEED':'TEMP','TEMP':'FEED','PRES':'P1'}`（互換）。探針：觸發 34–41（35–41 持續觸發）、第 16 個無法判讀；8 個觸發段在資料集裡的起點都和段內位置不同。

| # | 測試函式 | 情境與斷言 | WHY（拿掉功能必紅） |
|---|---|---|---|
| T-PR1 | `test_tpr1_hidden_drift_in_a_check_report_names_the_parameter_that_changed` | `fx8` 經 `DataWorkspace.evaluate` 產生報告；**前提斷言**：至少一個持續觸發、第 0–29 個時段沒有觸發、所選時段每個參數的段平均 \|z\| < 1、排行前兩名不同分。經 callback：`window_choices(rid)` 取**第一個選項**，斷言它的文字含「持續觸發」→ `show_window(value, rid)`。斷言畫面含「主因參數：TI103（資料欄 D3）」與「關係改變」，不含「偏高：這段」「偏低：這段」「位號對照」「告警」；一起偏的參數表第一列 TI103；趨勢圖有「數值」線、淡紅底標籤是「選的這個時段」、圖上註記是 `TREND_IN_RANGE_NOTE_PICKED` 或 `TREND_RELATION_NOTE`（兩者之一）、**標題含「這個時段前後」且不含「異常」**、標題與註記都不含「最嚴重」。 | 本功能存在的理由：每個參數都在範圍內、單變數管制圖看不出來的偏移，檢查報告也要指得出是哪個參數。偵測停了 → 前提紅；排行換算法或對錯列 → 第一名不是 TI103 → 紅；`picked`、`tag_hint` 沒傳 → 字樣紅；排序改了 → 第一個選項不是持續觸發 → 紅。 |
| T-PR2 | `test_tpr2_every_fired_window_maps_to_the_rows_it_was_scored_on_and_ranks_like_the_line_page` | `two_machines` 報告的每個時段 `i`（spy `health_index.deploy.data_workspace.load` 與 `workspace_datasets.build`）：沒觸發或無法判讀 → `ranking == []`、`dataset is None`，而且這次呼叫 spy 0 次；觸發的 → `dataset == ws-<id>-m1`、資料集 `source_row[start:end]` 與 `point['source_rows']` 逐筆相同、`ranking == demo.window_detail(封存模型, dataset, start, end, feature_map=…)['rbc_ranking']`、`direction ==` 其 `direction`。**前提**：至少一個觸發；至少一個觸發的時段 `start != point['start']`。 | 對錯列會點名錯的參數而且畫面看不出來；「和產線頁同一套」由這條保證。沒觸發的時段不該花時間讀資料、載模型。 |
| T-PR3 | `test_tpr3_refuses_instead_of_ranking_other_rows_or_another_model` | 用 `fx8`、**一律選觸發的時段**（沒觸發的會提早返回，測不到核對）：(a) 環境變數改指另一個空資料夾並 `clear_cache()` → `ValueError` 含「讀不到」「這個資料夾裡沒有這份資料版本」與那個資料夾路徑，不含「找不到這條線的建模資料」；(b) 把封存模型檔改一個位元組 → 含「模型檔核對沒有通過」與「摘要不符」；(c) 以 sqlite 改寫目錄表該資料版本的 body（同 `test_ui_next_step_g4::T-W2d` 的寫法）→ 含「資料版本與已保存報告不一致」；(d) `index` 為 `-1`、`len(points)`、`True`、`'3'` → 含「找不到這個時段」；(e) 純函式 `match_rows`：起點不存在、出現兩次、中間缺一筆、順序不同 → None；正常 → `(start, end)`；(f) `monkeypatch` 讓模組的 `load` 拋 `BundleIntegrityError` → 含「重算不出建模時的結果」。 | 拿別的資料或模型算出的排行看起來一樣合理，只有擋下來才不會誤導；讀不到時要講對原因。 |
| T-PR4 | `test_tpr4_panel_never_overstates_the_ranking` | 以 `monkeypatch` 讓 `DataWorkspace.report_window` 回人造的 `info`（不必建模），spy `demo.variable_trend`，呼叫 `show_window`：(a) 無法判讀 → 含「無法判讀」、`reason_text` 的原因、「沒有參數排行」；spy 0 次；(b) **沒觸發**（`raw_alarm=False`，`ranking=[]`）→ 含「這個時段沒有觸發，不計算參數排行」，**不含「異常在於」「關係改變」「主因參數」「一起偏的參數」**；spy 0 次；(c) 觸發、排行前兩名同分（另一案全部 0）→ 含「分不出哪個是主因」與同分的參數名，**不含「主因參數：」**；spy 0 次；不同分 → 不含「分不出」、有「主因參數：」；(d) 標題含 `data_span` 的寫法與「原檔第」；原檔列交錯（2、4…40）→ 含「2–40 之間」；四種狀態各對到 §3.6 的字；**四種情況的畫面都不含「告警」**；(e) `demo.variable_trend` 拋例外 → 仍有主因卡與一起偏的參數表，且含「這個參數的趨勢讀不到」；(f) `report_window` 拋 `ValueError('X')` → 含「這個時段的參數排行算不出來」與「X」；拋 `RuntimeError('Y')` → 同一個 notice 含「Y」，例外沒有漏出 callback；(g) 觸發的時段（同分、不同分兩案）含「不會開待辦」與「建立候選並比較」。 | 排行被當成結論時會誤導：沒觸發的時段不能看起來像有問題；同分不能看起來有唯一主因；無法判讀不能硬算；附屬的趨勢壞了不能讓整塊消失；任何錯誤都要有說明；看完要知道下一步。 |
| T-PR5 | `test_tpr5_picking_a_window_by_list_or_by_click_shows_that_window` | (a) `window_options(result)`：數量＝時段數、value＝`str(序號)`、各狀態字樣與 `shown_time`、健康度三位小數；順序：持續觸發（依報告順序）→ 觸發未持續 → 其他；(b) `window_choices(None) == ([], None)`；換報告時 value 回 None；(c) `report_view(report)` 的圖 id 是 `{'type': 'dm-report-graph', 'report': id}`、每點 `customdata[3]` 等於它在 `result.points` 的序號（含跨生產段的點）、觸發的點 `customdata[4]` 含 `shown_time` 與「點一下看這個時段是哪些參數偏了」、沒觸發的點含 `shown_time` 但不含「點一下」；hovertemplate 含 `%{customdata[4]}`；沒有 id 的報告也能畫；(d) `window_from_click`：正常 → 序號；**序號 0 → 0**；`None`、沒有 points、`customdata` 少於 4 格、`True`、字串 → None；`window_index('0') == 0`、`window_index(None/''/'x'/True)` 是 None；`show_window(None, rid) == ''`；`show_window('0', rid)` 以 0 呼叫 `report_window`（spy）；(e) `report_view`：`raw_alarm_windows > 0` → 含「有 N 個時段觸發（其中 M 個持續觸發）」；`== 0` → 不含「點圖上的紅點」；(f) `pick_window`（`monkeypatch` 的 `ctx`）：傳 `[clickData]`、`triggered_id['report']` 等於 State → 回 `str(序號)`，而且這個值在 `window_options` 的值裡；序號 0 → `'0'`；`triggered_id['report']` 不等於 State → `no_update`；`[None]`（重新掛載）→ `no_update`。 | 點了要算到點的那一個時段：序號錯一格就是另一個時段的排行；第一個時段不能點了沒反應；換報告時舊的選擇與舊圖的點不能帶到新報告；沒觸發時不能引人去找問題。 |
| T-PR6 | `test_tpr6_callback_wiring_matches_the_design` | 從 `ui.app._callback_list` 依獨有輸出找：`dm-window-body.children` → `show_window`（inputs＝`['dm-window.value']`、state＝`['dm-report.value']`、`prevent_initial_call is True`、`running` 鍵含 `ui-busy-report_window`）；`dm-window.options` → `window_choices`（outputs＝`['dm-window.options', 'dm-window.value']`、input＝`dm-report.value`）；`pick_window`：input 的 id 解析後＝`{'type': 'dm-report-graph', 'report': ['ALL']}`、property＝`clickData`，鍵集合＝`report_view` 圖 id 的鍵集合；state＝`dm-report.value`；output 含 `@`（allow_duplicate）且 `prevent_initial_call is True`。 | 直接呼叫函式的測試看不到接線：pattern 的鍵兩邊不一致時點圖沒有反應、漏設 prevent_initial_call 會在載入時報錯，其他測試仍綠。 |

### 6.2 既有測試要改的期望值（行為改變，改既有那條，不另寫平行測試）

| 測試 | 改什麼 | WHY |
|---|---|---|
| `tests/test_ui_common_g1.py::test_tk1_every_long_computation_owns_its_own_lock` | `_OWNERS` 加 `"report_window": "show_window"` | 新的使用者計算要有自己的鎖、鎖在對的 callback。 |
| `tests/test_ui_common_g1.py::test_ts1_every_result_area_registers_autoscroll_and_exists` | 第一個 tuple 加 `"dm-window-body"` | 選時段後結果在畫面外時要捲過去。 |

其餘既有測試不改期望值，預期照綠：`test_line_page_l3.py`（`variable_trend_figure`、`instrument_card` 預設不變）、`test_data_workspace_ui.py`／`test_data_workspace_ui_p011.py`／`test_p0_closeout.py`（`report_view` 只多 id、customdata 兩格、hover 一行、有觸發時多一行指路句；圖仍是直接子元件；這幾條只斷言「含有」既有字樣）、`test_ui_next_step_g4.py`（不動 `evaluate`、`next_step`）、`test_replay_workspace_ui.py`（不動驗證區）、`test_workspace_datasets.py`、`test_monitor_*`。

### 6.3 與既有測試不重複的理由

- `direction_of` 的五個鍵、偏多少的寫法、`instrument_card`／`contributor_table` 的字樣、`variable_trend` 的取數範圍與其他產品灰底、`variable_trend_figure` 的預設註記：L3 的 `test_line_page_l3.py` 已測，本批**不再測這些函式本身**，只測「檢查報告這條路有沒有把正確的列與參數交給它們」（T-PR1、T-PR2）與新參數 `picked`、`tag_hint` 的效果（併在 T-PR1）。
- `ws-` 資料集的機台篩選與解析：`test_workspace_datasets.py` 已測；T-PR2 測的是「報告的時段 → 資料集列號」這個新對應。
- 產線頁隱性偏移（T-I2）走的是待辦與產線頁；T-PR1 走的是資料管理的檢查報告（不同資料流：自家資料、欄位對應、封存模型）。

### 6.4 變異測試（在程式複本做；回報「存活」前印 `health_index.__file__` 確認是複本）

| # | 變異 | 應被哪條抓到 |
|---|---|---|
| M1 | `report_window` 直接用 `point['start']`／`['end']` 當資料集列號 | T-PR2 |
| M2 | 不篩機台（對整份資料版本的列號） | T-PR2 |
| M3 | 機台序號少 1（`k = index`） | T-PR2 |
| M4 | 取 X 時不套 `feature_map`（用模型欄名取資料欄） | T-PR2（互換的欄位排行不同）、T-PR1（資料欄名不同 → 例外） |
| M5 | 排行改成依各參數 \|z\| 排序 | T-PR1、T-PR2 |
| M6 | `direction_of` 的 `data_column` 用模型欄名 | T-PR2、T-PR1（「資料欄 D3」） |
| M7 | `match_rows` 只比對起點、不逐筆比對 | T-PR3 (e) |
| M8 | 讀不到資料版本時不改寫訊息（照原本「找不到這條線的建模資料」） | T-PR3 (a) |
| M9 | 拿掉模型 sha256 核對 | T-PR3 (b) |
| M10 | 拿掉資料版本一致檢查 | T-PR3 (c) |
| M11 | 沒觸發或無法判讀的時段照樣讀資料、載模型、算排行 | T-PR2（spy、`ranking == []`） |
| M12 | 沒觸發的時段畫面照樣放主因卡、趨勢、一起偏的參數 | T-PR4 (b) |
| M13 | 拿掉同分判斷；或同分時仍顯示主因卡 | T-PR4 (c) |
| M14 | 趨勢失敗時整塊改顯示錯誤 | T-PR4 (e) |
| M15 | `_window_trend` 不傳 `picked=True`；或 `picked` 不改標題 | T-PR1 |
| M16 | `window_choices` 換報告時不清 value | T-PR5 (b) |
| M17 | `window_from_click` 取 `customdata[1]`（原檔列）當序號 | T-PR5 (d) |
| M18 | `report_view` 的 customdata 用「生產段內序號」而非全報告序號 | T-PR5 (c)（跨生產段的點） |
| M19 | 拿掉 `report_view` 的指路句；或沒有觸發也顯示 | T-PR5 (e) |
| M20 | `show_window` 拿掉 `running=` | T-K1（擴充後） |
| M21 | `AUTOSCROLL_TARGETS` 拿掉 `dm-window-body` | T-S1（擴充後） |
| M22 | `report_view` 圖 id 的鍵改名而 `pick_window` 沒改 | T-PR6 |
| M23 | 模型不再抓得到隱性偏移（例如訓練時就含翻轉後的資料） | T-PR1 前提 |
| M24 | `window_options` 改回單純依時間排序；或觸發未持續的排在持續觸發之前 | T-PR5 (a)、T-PR1（第一個選項不含「持續觸發」） |
| M25 | `show_window` 只接 `ValueError` | T-PR4 (f)（`RuntimeError` 案） |
| M26 | `window_index`／`window_from_click` 把 0 當成沒有值（例如 `if not v: return None`） | T-PR5 (d)(f) |
| M27 | `pick_window` 不核對 `triggered_id['report']` | T-PR5 (f) |
| M28 | `pick_window` 把整個 list 直接交給 `window_from_click` | T-PR5 (f) |
| M29 | `report_window_view` 呼叫 `instrument_card` 時不傳 `tag_hint=False` | T-PR1（「位號對照」） |
| M30 | 不改寫 `BundleIntegrityError` | T-PR3 (f) |
| M31 | 判定改用驗證區的字（「持續告警，請核對製程」） | T-PR4 (d)、T-PR1（不含「告警」） |

### 6.5 行為驗證（第二位檢查者在隔離環境實際操作）

- 隔離：程式複本、`HEALTH_INDEX_DATA_DIR／MODELS_DIR` 指到自己的暫存資料夾並 assert、port 8460–8469 擇一、記 PID 只停自己的；結束後確認 `data/workspace/catalog.sqlite3` sha256 不變、`data/models` 不存在。
- 資料：照 `fx8` 產生 CSV（另寫腳本、不放進 repo）；建模、啟用（效能未驗證）、資料管理匯入同一份、用原模型檢查。
- 看：
  1. 報告圖上方有「有 7 個時段觸發（其中 4 個持續觸發）…」；hover 紅點有台灣時間與「點一下看這個時段…」，藍點只有台灣時間。
  2. **點一個紅點** → 頁面鎖定提示「計算這個時段是哪些參數偏了」→ 下方出現這個時段（標題的時間與 hover 的台灣時間一致、原檔列與 hover 的「原列」一致）、主因卡寫 TI103 與「關係改變」且沒有「位號對照」、趨勢圖標題「… 在這個時段前後的數值」、淡紅底「選的這個時段」、一起偏的參數第一列 TI103、結尾有「不會開待辦」；畫面捲到結果最上方（前景分頁）；下拉顯示同一個時段。
  3. 下拉第一個選項是「持續觸發」→ 同樣。
  4. 點一個藍點（沒觸發）→ 只有判定與「不計算參數排行」，沒有主因卡。
  5. **先點紅點 A，再從下拉選 B，再點一次紅點 A** → 結果回到 A（同一個點連點兩次 clickData 不變，見 §10）。
  6. 選第一個時段（下拉最後面那群的第一個，序號 0）→ 有反應。
  7. 換另一份報告 → 下拉清空、結果區清空；在新報告載入完成前點舊圖不會帶入舊報告的時段。
  8. 主控台沒有 callback 錯誤、沒有重複 id。
- 記錄每次選時段的等待秒數（計算中提示的已等秒數）。

---

## 7. 成本（Rule 6）

**量測環境**：本機 Windows、`.venv` Python 3.10；暫存複本（HEAD `408c26f` 同內容）。**注意**：`probe_cost2.py`、`probe_prof.py`、`probe_light.py`、`probe_fixture.py` 量測時，另一個探針（10 萬列的完整檢查）正在背景執行，絕對秒數可能偏高。

| 資料版本 | 項目 | 秒數 |
|---|---|---|
| 43,200 列 × 22 參數（CSV 7.8 MB，接近 10 MB 上限；與 L3 量測同規模） | 檢查本身（`evaluate`，不含加強檢查）＊ | 42.0 |
| 〃 | 讀報告 `store.report`（JSON 0.81 MB） | 冷 0.017／暖 0.008 |
| 〃 | 讀 `ws-` 資料集（解析快取沒命中／命中） | 0.271／0.031 |
| 〃 | 對列（在 `source_row` 欄找起點＋逐筆比對） | 0.0001 |
| 〃 | `window_detail`（產線頁整套，重評分；不含／含加強檢查） | 0.19–0.33／0.76–0.89 |
| 〃 | `variable_trend` | 0.040 |
| 〃 | 冷啟動合計（讀報告＋資料集＋對列＋`window_detail`＋趨勢） | 0.63 |
| 100,000 列 × 8 參數（CSV 8.4 MB） | 讀 `ws-` 資料集（冷／暖） | 0.352／0.055 |
| 〃 | `window_detail` 第一段、中間段（不含加強檢查） | 0.12、0.21 |
| 〃 | `window_detail` 第一段、中間段（含加強檢查） | 19.3、19.4 |
| 〃 | `window_detail` **最後一段（偏移段）**（不含／含加強檢查） | **18.1／36.9** |
| 〃 | 同一段，**本設計做法**（核對＋載入封存模型＋取 X＋排行＋偏多少） | **0.031** |
| 〃 | `variable_trend`（最後一段） | 0.070 |
| `fx8` 測試夾具（1,200 列 × 8） | 建資料版本＋建模＋檢查＋逐段比對 | 1.5 |

＊不是本批的成本，列出供對照。

- **剖析**（`probe_prof.py`，10 萬列最後一段）：19.8 秒中 19.5 秒在 `hi.score` → `hard_gates` → `drift.is_drift` → `mmd_pvalue`：資料沒有前後相關時（合成資料是獨立抽樣，`block_len_`＝1）走「整段正常基準 3,000 筆＋這一段 60 筆」的重抽 200 次檢定。只有快篩（KS）先觸發的段才會走到，所以健康段很快、偏移段很慢。實際產線資料多半前後相關，會走另一條較便宜的路——**NOT VERIFIED**（手上沒有真實資料）。
- **本批每選一個觸發時段的成本**（§3.3 做法）：讀報告 ≤0.02 秒＋讀資料集 0.03–0.06 秒（冷 0.27–0.35）＋對列 <1 毫秒＋核對與載入模型約 0.03 秒＋排行與偏多少 <0.01 秒＋趨勢 0.04–0.07 秒＋單位查詢 → **冷約 0.5 秒以內、暖約 0.1–0.2 秒**。**沒觸發或無法判讀的時段只讀報告（≤0.02 秒）**。10 萬列的報告檔沒有實際量到，依 43,200 列報告外推約 2 MB、0.05 秒以內——外推。換報告時 `window_choices` 多讀一次報告。
- **若改用備案（照字面呼叫 `window_detail`）**：通常 0.2–0.9 秒，偏移段在上述資料上 18–37 秒。
- 沒有線上路徑（只在使用者選時段時算），不影響首頁、自動監控、產線頁。
- **附帶發現（不屬本批，請主代理轉記）**：同一份 10 萬列 × 8 參數、尾端 10% 有偏移的合成資料，**檢查本身**（`evaluate`）跑了 30 分鐘以上沒有結束、我停掉了（估計約 1 小時：約 166 個偏移段 × 每段約 19 秒，原因同上）。「用所選模型檢查」的計算中提示沒有寫通常時間。建議記入 `post_p2_plan.md` 或交 P3-7、UI-W 判斷；本批不處理。這個數字只來自合成資料，真實資料 NOT VERIFIED。

---

## 8. 風險與已知限制

1. **排行同分**：結構原因——模型的殘差只剩 1 維（參數數 − 主成分數 ＝ 1）時，每個參數的分數數學上都等於 SPE，一定同分，第一名由浮點誤差決定（§1.6-4）。初稿量到「3 參數模型 9 個觸發段全部同分（其中 1 段全部是 0：觸發來自別的層）」就是這個原因；22 參數時第一名明顯（4.9 vs 0.7）。對策：同分時不顯示主因卡與趨勢，只留同分 notice 與占比表（全 0 時占比「—」）。同分是用 `top_contributors` 捨到小數第 4 位後的值判斷——殘差很小時可能把不同的分數捨成相同，文字因此寫「四捨五入到小數第 4 位後」。也可以改看模型的殘差維度，但那只抓得到結構性同分、抓不到捨入同分，所以不採用（Rule 2）。產線頁同樣的問題（L3 已知限制）不在本批處理。
2. **排行是定位線索、不是因果**：偵測器的原意（`alarms.build_alarm_event` 註解「定位非因果，紅隊 H3」）。排行（reconstruction-based contribution）量的是這個參數和其他參數的關係壞了多少，不是數值離正常多遠；隱性偏移時第一名本身常常不偏，主因卡寫「關係改變」。結尾小字照待辦證據寫「不直接指定調整方向」。
3. **三種時間寫法**：報告上方的資料起訖用匯入時宣告的時區（`local_span`，例如宣告 Asia/Tokyo 就顯示東京時間並附 UTC）、健康度圖橫軸 UTC（P0 收尾的寫法，有測試）、新加的 hover 一行、下拉、標題、趨勢圖是台灣時間。對策：hover 加台灣時間，點圖與結果對得起來；原檔列兩邊都寫。三種要不要統一交 UI-W（§2）。
4. **資料版本檔或封存模型不見了**：選觸發的時段時才顯示原因；報告照看。
5. **資料夾設定不同**（只在測試或手動傳不同資料夾時）：讀資料版本失敗時訊息指名讀的資料夾與 `HEALTH_INDEX_DATA_DIR`（§3.4-6）。不另做資料夾一致檢查（正確性由資料版本一致檢查與逐筆對列保證）。
6. **與裁決紀錄字面不同**（§3.3-2）：結果由 T-PR2 釘住與產線頁那套相同；兩位審查者同意；要照字面時有備案（帶改名衝突的限制）。
7. **重建 `WindowScore` 時舊報告缺鍵**：照 `monitor._workspace_detail` 給預設值；`build_alarm_event` 只在 `status == 'unavailable'` 時提早返回，而沒觸發與無法判讀的時段在 §3.4-2 已先返回，不會走到。
8. **產線頁點段下鑽的用詞**（建議主代理列入 17a 或 UI-W）：(a) 趨勢圖寫「最嚴重的一段」「{name} 在異常前後的數值」，但點的不一定是最嚴重、也不一定有觸發；(b) **點到沒觸發的段時**，`demo_app._detail` 一般檢視的「偏高偏低」一句（`direction_line`，|z| < 1 時寫「異常在於它和其他參數的關係改變」）與 `_evidence_trend`（關係註記、`TREND_NOTE`「顯示最嚴重那一段…」）會把健康的段講得像有問題——與本批 §12 T-M1 同一個問題。L3 的 T-I2 釘住現在的字樣；本批提供 `picked` 參數，修產線頁要改引數、沒觸發時的呈現與 T-I2 期望值。
9. **位號表不套用**：檢查報告寫模型欄名、主因卡不顯示位號提示；有位號表的線，產線頁與檢查報告的名稱會不同。位號表本身是 NOT VERIFIED 的佔位設定。
10. **下拉選項很多**：10 萬列、視窗 20 時最多 5,000 個選項；Dash 4.4.1 的 `dcc.Dropdown` 效能 NOT VERIFIED（W 走查確認；不行再改成只列觸發的時段＋點圖只接紅點，屬規格變更——要同時處理「點到沒列的點」，見 §1.5-2 的 Dropdown 規則）。
11. **點圖的 pattern callback**：圖隨報告重新掛載時不應觸發；以 `prevent_initial_call=True`、`clickData` 為 None 不動作、報告 id 核對三重保護；另一個未驗證點：同一個點連點兩次時 clickData 不變，瀏覽器是否仍觸發 callback（§6.5-5、§10）。
12. **P1-6 B 同時改 `workbench.py`、`fleet.py`、`demo_app.py`**：函式不重疊，排在其後。
13. **10 萬列檢查本身很慢**（§7 附帶發現）：不是本批造成，但使用者在 T4 走一遍時會先碰到它。
14. **觸發時段多時要逐一點選**：畫面不會告訴你哪個參數最常排第一；40 個觸發時段就要點 40 次才知道是不是同一個參數。候選做法「觸發時段的主因彙總表（按需要才算，每個時段約 0.03–0.1 秒）」等 UI-W 走過 T4 再請使用者判斷（§9）。
15. **`window_detail` 的改名衝突**（§1.6-6）：本批主做法不受影響；產線頁即時線下鑽傳 `feature_map` 時可能碰到，請主代理另開項目。

---

## 9. 需要使用者決定的事

**目前沒有；UI-W 走查後可能有一題。**

- 可能的那一題：「觸發時段的主因彙總」（一份報告裡各觸發時段排第一的參數各出現幾次）要不要做（§8-14）。等 W 實際走過 T4、看逐一點選夠不夠用，再白話請使用者判斷。
- 告知（不需回覆）：範圍比裁決時看到的預估大（§0、§5）；建議兩種選法都留，要縮小時只留下拉。
- §3.3-2 的做法選擇（排行與主因呼叫產線頁那套裡面的同一組函式、不重新評分）兩位審查者都同意；使用者看到的排行、主因卡、趨勢圖與產線頁相同，只有等待時間變短；符合使用者裁決時看到的選項原文。若主代理仍認為應照字面，用備案，不必再問使用者。

---

## 10. NOT VERIFIED

1. **瀏覽器行為**：點圖 → 下拉帶入 → 結果顯示；整頁鎖定提示與已等秒數；自動捲到 `dm-window-body`（自動捲動只在前景分頁有效）；圖重新掛載不觸發 `pick_window`；**同一個點連點兩次（中間用下拉選過別的時段）是否仍觸發**；hover 的 `%{x}` 實際呈現（讀碼推定為 UTC，與橫軸同值）與新增的台灣時間一行；序號 0 的選項在 Dash 4.4.1 下拉的實際選取；5,000 個選項的下拉效能。全部留給行為驗證（§6.5）與 UI-W。
2. **真實產線資料的成本與排行品質**：只用合成資料量測；真實資料前後相關時漂移檢定走較便宜的路（推論，未量測）；同分在真實資料上多常見，未知（結構性同分只取決於模型的參數數與主成分數，可在建模時看出；捨入同分未知）。
3. **Excel 10 萬列 × 22 參數**的資料版本：沒有量測；依兩個 CSV 的量測外推，未量測。
4. **量測時有另一個探針在背景跑**：表中秒數可能偏高；相對大小（0.03 vs 18 秒）不受影響。
5. **附帶發現的「10 萬列檢查約 1 小時」**是估計（跑了約 34 分鐘未完成即停止），不是完整量測。

**讀碼確認（初稿列為 NOT VERIFIED，修訂時確認後移出）**：機台一律是文字比對（§1.6-1）；`rows_text` 交錯時寫「2–40 之間」（§1.6-2，並由 T-PR4 (d) 直接斷言）。

---

## 11. 文獻（只引 `docs/literature_crossref.md`）

- 多變量統計製程管制（T²、SPE）的化工原生來源：MacGregor & Kourti, "Statistical process control of multivariate processes", *Control Engineering Practice*, 3(3):403–414, 1995（crossref §2 維度 2，VERIFIED）。用途：說明「每個參數都在範圍內、只有彼此關係變了」為何要用多變量方法看（本功能存在的理由）。
- 偵測與診斷綜述：S. J. Qin, "Survey on data-driven industrial process monitoring and diagnosis", *Annual Reviews in Control*, 36(2):220–234, 2012（crossref §2 維度 5，VERIFIED；crossref 記載其內容為「系統化整理偵測／診斷／可識別性」）。用途：參數排行屬「診斷」，只能當查核線索。**本文不宣稱該綜述專門討論了本系統用的排行算法**。
- 本系統的參數排行算法是 reconstruction-based contribution（程式內 `rbc_spe`）；它的原始文獻**不在** `docs/literature_crossref.md`，標 **NOT FOUND（未收錄於本專案查證表）**，本文不引用。「殘差只剩 1 維時每個參數分數相同」是由程式的投影矩陣 `I − P_k P_kᵀ` 直接推得並以探針驗證（§1.6-4），不是文獻主張。「排行是定位、不是因果」的依據是程式註解（`alarms.build_alarm_event`「定位非因果，紅隊 H3」），不是文獻。

---

## 12. 紅隊意見處理表

代號：**T**＝技術正確與相容（T-M＝must、T-S＝should、T-N＝nit）；**F**＝現場落地與簡單性（F-S＝should、F-N＝nit）。「查證」欄寫我怎麼確認紅隊的事實主張。

| 代號 | 意見摘要 | 查證 | 處理 | 改了哪裡 |
|---|---|---|---|---|
| T-M1 | 沒觸發的時段照搬主因卡、趨勢、「一起偏的參數」表，會對健康的時段寫「關係改變」「主因參數」；「不代表有問題」小字與卡片矛盾；T-PR4(b) 抓不到 | 讀碼：`direction_detail` 在 \|z\|<1 一定接 `RELATION_TEXT`；`variable_trend_figure` 加關係註記、標題「在異常前後」；表頭「一起偏的參數」。探針 `probe_rev.py`：`fx8` 53 個沒觸發的時段主因 \|z\| 全部 <1（最大 0.47）。成立 | **採用最簡單的改法**：沒觸發的時段不計算排行，比照無法判讀，只寫判定與一句「不計算參數排行」；不讀資料、不載模型。T-PR4(b) 加「不含異常在於／關係改變／主因參數／一起偏的參數」；新增變異 M11、M12。產線頁同樣問題轉列 17a／UI-W | §0-5、§2、§3.2、§3.4-2、§3.6、§6.1 T-PR2／T-PR4、§6.4、§8-8 |
| T-S1 | `picked=True` 時圖標題仍寫「{name} 在異常前後的數值」 | 讀碼：`update_layout(title=f"{name} 在異常前後的數值")` 固定。成立 | 採用（雖然 T-M1 採用後被選的時段一定有觸發，但「觸發」不等於檢查報告發出了告警，仍改）：`picked=True` 標題改「{name} 在這個時段前後的數值」；T-PR1 斷言標題不含「異常」 | §3.3-4、§3.6、T-PR1、M15 |
| T-S2 | 錯誤處理只寫 `ValueError`；還有 `BundleIntegrityError`（RuntimeError）、`FloatingPointError`、`KeyError`、`OSError` | 讀碼：`bundle.BundleIntegrityError(RuntimeError)`；`rbc_spe` 在 `np.errstate(raise)` 內；`display_report`、驗證區 `window_detail` 都是 `except Exception`。成立 | 採用：`report_window` 改寫 `BundleIntegrityError`（與 `WorkspaceDataUnavailable`、模型核對）；`show_window` 一律 `except Exception`。T-PR3(f)、T-PR4(f) 加 `RuntimeError` 案；變異 M25、M30 | §3.4-6/8、§3.7、T-PR3、T-PR4 |
| T-S3 | 序號 0 在 Python 是假值；照抄驗證區 `if not value` 會讓第一個時段沒反應 | 讀碼：驗證區用 `'role:0'` 字串所以沒事。成立 | 採用，做法略不同（擇一並說理由）：**選項值改用字串**（`'0'`…，Rule 11 比照 `rv-window`），兩邊都不會把 0 當空值；`window_index`／`window_from_click` 明寫 0 回 0；`show_window` 只在值不是序號時當沒選。T-PR5(d)(f) 加序號 0；變異 M26 | §3.1、§3.7、T-PR5 |
| T-S4 | `pick_window` 的 ALL 輸入是 list；照字面會永遠回 None；圖 id 裡的報告 id 沒用到 | 讀碼：Dash pattern ALL 傳 list；G4 `next_step` 用 `ctx.triggered_id`＋`ctx.triggered[0]['value']`。成立 | 採用：比照 `next_step`；另核對 `triggered_id['report']` 等於 State 的報告 id。T-PR5(f) 以 `monkeypatch` 的 `ctx` 直接呼叫 `pick_window`（`[clickData]`、`[None]`、報告 id 不符）；變異 M27、M28 | §3.7、T-PR5、T-PR6 |
| T-S5 | 同分時主因卡仍寫「主因參數：X」，X 是任意的；殘差 1 維時一定同分；捨入到 4 位可能誤判 | 讀碼＋探針 `probe_tie.py`：殘差投影 `I−P_kP_kᵀ`，3 參數 2 主成分時每欄與 SPE 差 ≤2×10⁻¹⁵、三個都是 0.2597；`argsort` 倒序 [0,2,1]。成立（「通常是最後一個模型欄」這一小點未成立：這次第一名是第一欄，只能說任意） | 採用；同分時**不顯示主因卡與趨勢**（兩位紅隊都列為可選做法；與 F-S1 衝突的擇一理由見 F-S1）。§8-1 寫明結構原因；文字寫「四捨五入到小數第 4 位後」；不改用殘差維度判斷（抓不到捨入同分） | §0、§1.6-4、§3.2、§3.6、§8-1、T-PR4(c)、M13 |
| T-S6 | 備案（照字面呼叫 `window_detail`）有改名衝突；T-PR2 的夾具抓不到 | 讀碼：`frame.rename(columns={v: k …})`；`score_snapshot` 只要求資料欄不重複且在已核對的參數裡。紅隊探針印出 `['A','A','B']`。成立 | 採用：§3.3-2 註明備案的限制，列為主做法較穩的理由；改名衝突本身請主代理另開項目 | §1.6-6、§3.3-2(d)、§8-15 |
| T-N8 | 資料檔不見或摘要不符時，`WorkspaceDataUnavailable` 訊息「找不到這條線的建模資料」指錯方向 | 讀碼：`_message` 開頭即此句；有 `why`、`data_dir`、`title` 屬性。成立 | 採用：`report_window` 接住並改寫成「這份報告的資料版本「…」讀不到：{why}（資料管理資料夾：…）」；T-PR3(a)、M8 | §3.4-6、T-PR3 |
| T-N9 | NOT VERIFIED 第 4、7 點讀碼就能確定 | 讀碼：`normalize_frame` 的 `astype(str).str.strip()`；`rows_text` 的分支。成立 | 採用：移到「讀碼確認」；T-PR4(d) 直接斷言「2–40 之間」 | §1.6-1/2、§10、T-PR4 |
| T-N10 | 同一個畫面其實有三種時間寫法，不是兩種 | 讀碼：`local_span` 用宣告時區並附 UTC。成立 | 採用：§0、§8-3 寫三種，交 UI-W 時三種都看 | §0、§1.2、§8-3 |
| T-N11 | `evaluate` 的指路句不分情況都加；零觸發時像在暗示有參數偏了 | 讀碼成立 | **由 F-S9 取代**：不改 `evaluate`，改在 `report_view` 圖上方、只有觸發時才顯示；T-PR5(e) 補零觸發案 | §3.1、T-PR5(e)、M19 |
| T-N12 | 範圍比使用者看到的預估（1 個 callback、3–4 條測試）大很多；考慮只留一種選段方式，或在交接檔說明 | 數過：3 個 callback、1 個 deploy 方法、8 個小函式、6 條新測試、2 條擴充 | **部分採用**：保留兩種選法（選項原文是「點某一段」；下拉給鍵盤與點太密時用），在 §0、§5、§9 白話說明範圍為什麼變大，並寫明「只留下拉」時要刪哪些；請主代理在交接檔轉述 | §0、§5、§9 |
| T-N13 | 檔頭「與 HEAD 逐字相同」對 `demo_app.py`、`fleet.py`、`workbench.py` 已不成立（P1-6 B 工作樹改動） | `git diff HEAD`：確有 P1-6 B 改動，改的函式與本批不重疊。成立 | 採用：檔頭寫明兩次比對的時間點與不重疊的函式；§1.5 補一句 | 檔頭、§1.5 |
| F-S1 | 同分時 notice 寫分不出先後、主因卡卻點名一個主因；「先偏」把排行講成時間先後；「並看下方趨勢」但趨勢只畫第一個 | 探針（紅隊）：3 參數同分時占比 33%/33%/33%、主因卡照寫「主因參數：TEMP」；讀碼同 T-S5。成立 | 採用，**擇紅隊列的另一做法**：同分時不畫主因卡與趨勢，只留同分 notice 與占比表。**不採**「主因卡不改、notice 放在上方說『不代表 A 就是主因』」：畫面上仍會有粗體「主因參數：A」與 notice 互相矛盾，而且趨勢只畫一個任意參數沒有幫助；也**不採** T-S5 的「改主因卡標題」：要為同分另開 `instrument_card` 的寫法（Rule 2）。拿掉「先偏」；指路到「② 查看已保存的資料」看各參數曲線；名稱附資料欄名（為此 `report_window` 多回 `feature_map`） | §3.2、§3.3-1、§3.6、T-PR4(c) |
| F-S2 | 報告區的「段」指生產段，新功能的「段」指時間窗，會看錯範圍 | 讀碼：分段規則、「每段一條線」；`BUSY_LABELS['window']`「計算這個時段的詳細指標」。成立 | 採用：新字一律「時段」。「（約 N 小時）」**不採**：橫軸本來就顯示實際時間範圍，另算一個數要處理停機與其他產品的缺口（Rule 2） | §3.6（全表）、§3.2 |
| F-S3 | 點圖時 hover 與橫軸是 UTC，下面結果是台灣時間，差 8 小時，值班第一反應是點錯 | 讀碼：`x` 是 UTC 字串、橫軸標題寫 UTC；`shown_time` 轉台灣時間。成立（瀏覽器呈現列 NOT VERIFIED） | 採用：`customdata` 第 5 格放 `shown_time(timestamp)`（觸發的點再加「點一下看…」），hover 加一行；橫軸與 `test_p0_closeout` 不動。T-PR5(c) 斷言 | §3.1、§3.6、T-PR5(c) |
| F-S4 | 主因卡在資料欄＝模型欄時加「可請工程師設定位號對照」，檢查報告不套位號表，是走不通的提示 | 讀碼：`instrument_card` 在 `col == name` 時加；紅隊探針實印。成立 | 採用：`instrument_card(…, tag_hint=True)`，檢查報告傳 False；T-PR1 斷言不含「位號對照」；M29；§2 寫明 | §2、§3.3-5、§3.7、T-PR1 |
| F-S5 | 趨勢圖標題寫「異常」 | 同 T-S1 | 同 T-S1 | 同 T-S1 |
| F-S6 | 「下面的排行只表示…離正常最遠」說錯排行的意義；沒觸發時表頭「一起偏的參數」也會誤導 | 讀碼：`rbc_spe` 量殘差（關係），不是離平均多遠。成立 | **由 T-M1 取代**（衝突擇一）：沒觸發的時段不算排行，這句話整句刪除，不必改寫。§8-2 改寫排行量的是什麼 | §3.2、§3.6、§8-2 |
| F-S7 | 下拉寫「持續觸發／觸發」、判定卻用驗證區的「持續告警」；檢查報告沒有發出告警；為共用一句還要改範圍外的 `replay_workspace` | 讀碼：驗證區四句；報告寫「首頁、現役模型與正式告警均未改動」。成立 | 採用：不抽 `window_verdict`、不動 `replay_workspace`；新 `window_state` 四個字下拉與判定共用；T-PR4(d) 斷言畫面不含「告警」；M31 | §2、§3.3-6、§3.6、§3.7、§5 |
| F-S8 | 看完排行沒有下一步；舊報告重開時也沒有 | 讀碼：G4「下一步」只在剛檢查完的訊息裡。成立 | 採用：不加按鈕，結尾加一句白話（不開待辦、不通知；儀表問題／刻意調整／確認異常各怎麼走）。查證「接下來要做什麼？」確有「建立候選並比較」選項。T-PR4(g) | §3.2-5、§3.6、T-PR4 |
| F-S9 | 指路句只在 `evaluate` 一次性訊息裡：零觸發也寫；重開舊報告看不到 | 讀碼成立 | 採用：`evaluate` 不改；`report_view` 圖上方、有觸發才顯示（含觸發與持續觸發數）。T-PR5(e) 改測 `report_view` | §3.1、§4 G4 列、T-PR5(e)、M19 |
| F-S10 | 觸發的段依時間排最前，第一個常是單獨一次（可能是雜訊），T-PR1 又引導選第一個 | 探針 `probe_rev.py`：`fx8` 第一個觸發是 48（單獨觸發，非持續）。成立 | 採用：持續觸發 → 觸發未持續 → 其他；placeholder 寫「持續觸發的排在最前面」。**數量不放在 placeholder**（要多一個輸出；指路句已寫觸發數）。分隔用的停用選項（nit）**不採**：選項文字已寫狀態，也避免選項裡出現一個不是時段的值。T-PR1 改斷言第一個選項含「持續觸發」；T-PR5(a)、M24 | §3.1、§3.6、T-PR1、T-PR5 |
| F-S11 | 觸發時段多時只能逐一點，報告層級回答不了「這個月是哪個參數偏了」；§9 卻寫沒有要決定的事 | 設計確實沒有彙總。成立 | 採用：本批不做（使用者選 B，Rule 2），§0、§8-14 照實寫限制；彙總表列候選，§9 改成「W 走查後可能有一題」 | §0、§2、§8-14、§9 |
| F-N1 | 同一件事講兩次、偏工程用語 | 成立 | 採用：欄位小字改短；判定內文只留「健康度…（檢查當時的結果）」；沒觸發的說明併進判定內文 | §3.6 |
| F-N2 | §0 有工程字（函式、重抽 200 次、請審查者確認） | 成立（使用者偏好白話） | 採用：§0 改白話；函式名與審查說明移到 §3.3-2、§9 | §0 |
| F-N3 | 「產線頁點一段就看得到主因卡」只對一半：產線頁一般檢視是「優先核對的製程參數」＋偏高偏低＋趨勢；主因卡＋占比表是待辦證據 | 讀碼：`demo_app._detail` 一般檢視；`_event_evidence_view`、`_line_evidence`。成立 | 採用：§0、§1.4 改寫 | §0、§1.4 |
| F-N4 | 資料夾一致檢查只為錯誤訊息好懂，不是正確性必要 | 讀碼：資料版本 id 是 uuid4、紀錄不改；第 3 步＋第 7 步已保證不會算到別的列。成立 | 採用：**刪除**這一步、T-PR3(a) 改測讀不到時的訊息改寫、M8 改成「不改寫訊息」 | §1.3-5、§3.4-5、§8-5、T-PR3、M8 |

**兩位紅隊同意、未變的部分**（技術紅隊重推後確認）：時段 → 原檔列 → 機台資料集的對法；原檔列號在同一檔內不重複；sha256 一路核對；排行就是 `top_contributors`；不重新評分（以 `monitor._workspace_detail` 為先例）；`a183377` 起的報告都能用；與 G4 不衝突；鎖定與捲動的 store 依名單自動產生、不必改 `demo_app`。

---

## 13. 我漏的／我審錯的

**我漏的**：

1. 沒觸發的時段沿用整組零件時，零件本身的字（`RELATION_TEXT`、關係註記、「在異常前後」、「一起偏的參數」）會把健康講成有問題；我只加一句小字，而且 T-PR4(b) 只檢查那句小字在不在，抓不到矛盾（T-M1）。
2. 同分的結構原因（殘差 1 維時數學上一定同分）；我只量到「3 參數 9 段全部同分」卻沒追原因，也沒發現同分時主因卡仍點名一個任意的參數（T-S5、F-S1）。
3. 趨勢圖標題「在異常前後」（T-S1、F-S5）。
4. 例外種類只想到 `ValueError`（T-S2）。
5. 序號 0 是假值（T-S3）。
6. 備案 `window_detail` 的改名衝突（T-S6）。
7. 主因卡的位號提示在檢查報告是走不通的（F-S4）。
8. 「段」在同一區有兩種意思（F-S2）。
9. 點圖那一步就會碰到 UTC 與台灣時間差 8 小時；我把時區整件丟給 UI-W（F-S3）；而且漏了第三種寫法（報告上方用宣告時區，T-N10）。
10. 看完之後沒有下一步；指路句只放在一次性訊息裡（F-S8、F-S9、T-N11）。
11. 排序讓單獨一次觸發排第一（F-S10）。
12. 觸發時段多時要逐一點選的限制，我沒寫，還說沒有要使用者決定的事（F-S11）。
13. 範圍和使用者看到的預估差很多，我沒交代（T-N12）。
14. （自查，紅隊沒提）初稿寫「`fx8` 觸發段 48、49、50、51、53、54、57」又寫「6 個觸發段排行第一都是 TI103」——探針只比對了前 6 個；修訂探針 7 個全查（都是 TI103、都不同分），並查出哪幾個是持續觸發。
15. （自查）點圖時任何點都可能被點到，但若下拉只列部分時段，點到沒列的點會被 Dropdown 清掉（G4 T-W4b 已查證這條規則）；修訂稿因此維持「下拉列出全部時段」，並把「只列觸發的時段」的改法標成要連帶處理這件事（§8-10）。
16. （自查）`two_machines` 夾具改用快速設定後還有沒有觸發段、T-PR2 的鑑別力還在不在，初稿沒驗；修訂探針確認 8 個觸發段、起點全部和段內位置不同。

**我審錯的**：

1. 「下面的排行只表示這一段哪些參數離正常最遠」——排行量的是參數之間的關係壞了多少，不是離平均多遠（F-S6）。
2. §3.7 的 `pick_window` 照字面把 clickData 交給 `window_from_click`，但 Dash 傳進來的是 list，照做點圖會永遠沒反應；圖 id 放了報告 id 卻沒用（T-S4）。
3. 為了共用判定一句，用了驗證區「持續告警」的字，還要改範圍外的 `replay_workspace`（F-S7，Rule 3）。
4. 把「資料夾一致檢查」寫成必要防線；其實只為錯誤訊息好懂（F-N4）。
5. 檔頭「與 HEAD 逐字相同」在修訂時已不成立（T-N13）。
6. §0 用了工程字、寫「請審查者確認」（F-N2）；說「產線頁點一段就看得到主因卡」（F-N3）。
7. NOT VERIFIED 第 4、7 點過度保守，讀碼即可確認（T-N9）。

**紅隊說法中我查證後沒有全盤接受的**（Rule 7，擇一寫理由，見 §12）：「同分時第一名通常是最後一個模型欄」（探針為第一欄，只能說任意）；F-S1 的主做法（保留主因卡＋上方說明）改採其列的另一做法；F-S2 的「約 N 小時」與 F-S10 的分隔選項不採；T-S3 用字串值代替「整數值＋只判 None」；T-N12 保留兩種選法、改以說明處理；F-S6 與 T-N11 分別由 T-M1、F-S9 取代。

---

## 實作註記（13a UI-G4b，2026-10-14）

照本修訂稿施工（沒有另寫 `specs/P1-UI-G4b.md`）。以下幾處是**設計沒列、實作補的防禦**，正常資料走不到，沒有另寫測試：

1. **觸發但排行是空的**：`report_window_view` 在觸發的時段拿到空的 `ranking` 時，判定照寫，下方改顯示「這個時段的參數排行算不出來」notice（內文「這個時段沒有算出參數排行。」），不畫空的主因卡與占比表。依 §3.4，觸發的時段一定會算出排行；這是萬一時的照實說（Rule 12）。
2. **趨勢區沒有可用欄**：`_window_trend` 在資料集、資料欄或列範圍缺任何一個時，只寫「沒有可以畫趨勢的資料欄或時段，不畫趨勢。」，主因卡與占比表照顯示。
3. **資料版本讀不到的訊息句尾**：§3.4 第 6 步的訊息把 `WorkspaceDataUnavailable.why` 句尾的「。」去掉再接「（資料管理資料夾：…）。」，免得出現「。（」兩個標點相連。
4. **標題時間未記錄**：結果標題在 `wb.data_span` 回不出時間時寫「這個時段：時間未記錄」，下拉選項在 `shown_time` 回空時也寫「時間未記錄」；`source_rows` 是空的時不寫「· 原檔第 … 列」。所有已存報告都有時間與原檔列（§1.1），這只防壞掉的報告讓畫面例外。

另：`window_index`、`window_from_click` 除了 §3.7 列的情況，負數也回 None；`window_index` 只接受 ASCII 數字字串。

驗證與已知限制見 `docs/devlog/2026-10-14.md`「13a UI-G4b 檢查報告看單一時段的參數排行」一節。
