# GAP-R2.1.1　「未監控（已累積 a/b）」與「可建模」提醒設計

- 日期：2026-10-14。來源：`docs/handoff/designs/p3/P3-10_full_acceptance.md` §3.6.3「① R2.1.1『未監控（已累積 a/b）』與『可建模』待辦｜無｜開功能批」；使用者 2026-10-14「P3的16題都先照建議做」（P3-10 Q1 (a)：47 項上線必要、缺口功能批可以和 P1、P2 並行設計）。
- 狀態：**修訂版**（2026-10-14）。初稿已經過兩位獨立紅隊（①技術正確與相容；②現場落地與簡單性），兩位都判「修改後可採用」；意見逐條處理見 §12，我漏掉與審錯的見 §13。修訂後新增的承載性結論（e 批改用新的狀態代碼、資料管理「套用」的線納入、建模後兩邊都記「由哪條線監控」、選段規格帶產品與參數）**還沒有經過第二輪獨立複審**；依 CLAUDE.md「審核獨立性」，主代理回填 `post_p2_plan.md`／`README.md` 或開工前，宜再派獨立檢查者重推修訂處。**2026-10-14 主代理對齊**：和 `GAP-R0.4.1_status_table.md` 修訂版對齊「未監控」的長相——待建模的圖示改成 □（本檔原本寫 ○）、兩個新主狀態的圖示定為 ↹（`other_product`）、※（`watched_elsewhere`），兩份設計放同一段逐字相同的定案（§3.1(3)、§12「對齊-1」）。**同日「對齊-2」**：主代理依 CLAUDE.md 派兩位獨立紅隊（技術與一致性；現場可讀性）複審這次對齊，兩位都實際畫過、轉灰階，結論都是「修改後可採用」。依意見：兩個新主狀態的字改成固定（「↹ 未監控（在跑其他產品）」「＠ 由其他產線監控」，產品與產線名稱寫在下一行小字）、`watched_elsewhere` 的圖示由 ※ 改成 ＠、健康度欄不放換線前的分數、補上標了「不用監控」的產品（排序與篩選新增 §9「Q2 補充」問使用者）、排序計數篩選寫完整（§3.1(3) 定案段、§3.3、§3.4、§12「對齊-2」；逐條處理在 GAP-R0.4.1 §12「對齊-2 逐條」）。**對齊-2 的修訂本身未再經獨立複審**。
- 基準程式：分支 `fix/p0-2026-10` @ `067e863`（HEAD）。程式一律以 HEAD 為準（`git show HEAD:…`、`git grep … HEAD`）；工作樹裡 UI-G4 正在改的 `frontend/`、`src/`、`tests/` 不列入依據。
- 量測：在 `scratchpad\p3gap\R2.1.1\` 用 `git archive HEAD` 做複本，複製 `data/tep`、`ccpp`、`steel`、`uci_gas_drift` 唯讀副本，設自己的 `HEALTH_INDEX_DATA_DIR`／`MODELS_DIR`（同資料夾 `dd\`、`md\`）並 assert，探針確認載入的是複本（`scripts\probe1.py`）。初稿的輸出沒有存檔；修訂時在複本根目錄重跑一次，輸出存成 `probe1_out_rev_body.json`（第一行的載入路徑在 `probe1_out_rev.json`），另量匯出每列位元組數存成 `bytes_per_row_rev.txt`。紅隊另在 `scratchpad\p3gap\rt_R211_tech\scripts\probe_rt.py`、`probe_cost.py` 獨立重量，結果與本檔相符（§7）。沒有啟動伺服器。量測後核對：`data/workspace/catalog.sqlite3` sha256 仍是 `af899543…0f808f6e`，`data/models` 不存在。
- 優先順序：`decisions_log.md` 的使用者裁決 ＞ P3-10 設計 ＞ 本檔 ＞ 64 項原文。唯一例外：§3.1(3) 那段與 GAP-R0.4.1 逐字相同的「未監控相關的三種主狀態」定案，兩份不一致時以 GAP-R0.4.1 §3.2 為準（對齊-2）。

---

## 0. 白話摘要（給使用者）

### 要解決什麼

上線標準 R2.1.1 要求：某條產線的某個產品**還沒有模型在看**時，畫面要寫「未監控」，並顯示「已經累積多少可以建模的資料／需要多少」，**不能看起來像健康**；資料累積夠了，系統要**主動提醒「可以建模了」**，並先幫您挑好正常時段。

我讀程式、實際量測，再經過兩位獨立檢查者挑錯之後，有四件事要先讓您知道：

1. **「完全沒有模型、正在累積資料的新產線」在現在的系統裡幾乎不會出現。** 用自家資料建產線時，建模成功才會留下產線（建模失敗，系統會把剛建的產線收回）；「新增製程」表單也只能選示範資料。所以自家資料的產線一開始就有模型。
2. **真正會發生、而且現在有風險的是：** 一條已經在監控產品 A 的產線，開始生產**沒建過模的產品 D**（新配方，或平常輪流生產的 B、C）。這時 D 的時段**不評分**（這是對的，不能拿 A 的模型評 D），但**首頁仍亮著 A 最後一次的綠燈**，看起來像「健康」，其實這條線此刻沒有人在看。清單說的「把失明當成安全」就是這個情況。
3. **這個問題不只出在用建模精靈建的產線。** 您 2026-10-06 決定真實產線走「資料管理 → 套用」上首頁；這種線在換產品時也會沿用換線前的綠燈。初稿把它排除在外，理由寫錯了（檢查報告本來就記著宣告的產品）。修訂版把它一起納入。
4. **自動監控從 API 收進來的資料，其實已經有路可以建模**：建模精靈第①關有「從 API 抓一段歷史資料」，可以用同一份 API 設定把那段時間抓成資料版本。初稿漏看了這條路，誤以為一定要另外匯出檔案。資料夾來源的原始檔通常還留在資料夾裡，匯入就能建模；只有「只保留最近幾天」的滾動資料夾，原始資料才會不見。

### 做完會怎樣

- 自家資料的產線、資料管理「套用」的產線、綁了即時資料來源的產線，資料裡出現、但還沒有模型在看的產品，在產線頁的「模型與版本」分頁會列出：
  「產品 D：未監控——最長一次連續 3.5 小時（需要連續 7.3 小時）；共 4 次、合計 9.1 小時」
- 首頁每條線只寫**目前在跑、而且沒有模型在看**的那個產品，以及已經夠建模的提醒，不把整張清單塞到首頁。
- 夠了就出現**「可建模」提醒**。它不是異常，不算進待辦件數，也不算進主管數字。提醒放在首頁那條線的小字、產線頁「模型與版本」分頁、「監控設定」頁；值班看的「告警待辦」頁只放一行連結。按〔去建模〕進建模精靈時，資料、參數、產線名稱都已經帶好，正常基準段也已經**只在產品 D 的資料裡**自動建議好。
- 平常就會輪流生產、不打算監控的產品，可以一次勾選多個，按「這些產品不用監控」（填姓名與理由，留紀錄，可撤回），之後不再提醒。
- 「需要多少」不另外發明數字，**和建模精靈「自動建議」的最低要求完全相同**，參數也照這條線現役模型用的那一組。所以系統說「可建模」時，自動建議一定找得到一段符合正常基準段規則的資料；之後建模、驗收仍可能因為別的原因失敗，畫面會照實講原因（Q1）。
- （依您 Q2 的回答）產線改跑模型不認得的產品時，燈號**不再沿用換線前的綠燈**，改成琥珀色「↹ 未監控（在跑其他產品）」，下一行小字寫在跑哪個產品；換線前是紅燈的，紅燈保留。這個產品如果已經有另一條產線在看，就寫灰色「＠ 由其他產線監控」（小字寫是哪條產線），不算進「未監控」。產品標了「不用監控」時琥珀燈仍在（因為真的沒有人在看），只是不再提醒建模；這種線要不要排到後面，另外問您（Q2 補充）。
- 照提醒建好的模型會成為**一條新產線**（例如「L 線（產品 D）」），因為一條產線同時只能有一個現役模型。系統會在兩條線上都記好「哪個產品由哪條線監控」，不會兩邊互相提醒建模、一直循環下去。
- 偵測器的數學一律不動。

### 要花多少

- 實作 4 批：e（燈號，看您 Q2 的回答，建議排第一）、a（累積進度）、b1（提醒與「不用監控」）、b2（去建模）。另有 1 批 d 看情況做：只有真實產線用「只保留最近幾天」的滾動資料夾時才需要。初稿的 c 批（資料管理檢查報告的提示）取消，因為「套用」的線已經納入 a 批。每批規模和 P1 的畫面批差不多（程式加測試約 300～700 行，§7）。
- 執行成本很小（§7 實測）：自動監控每輪只看新收的資料；第一次掃描一條半年長（每分鐘一筆、22 個參數，約 26 萬筆）的資料流約 1 秒。
- 建議時機：P1 全部做完之後、P3-10-c 第一次完整盤點之前。e 批要等您回答 Q2，並排在狀態表批（R0.4.1-a）與 P1-6 C2 之後。

### 需要您決定的（詳見 §9）

- **Q1 累積到多少才提醒「可建模」？** 建議：和建模精靈的最低要求一樣，由系統自動算（每段 60 筆、22 個參數時是 440 筆：每分鐘一筆約 7.3 小時、每 15 分鐘一筆約 4.6 天、每小時一筆約 18 天）。
- **Q2 已在監控的產線改跑模型不認得的產品時，燈號要不要改？要不要提醒建模？** 建議：燈號改成琥珀色「未監控（在跑其他產品）」（紅燈保留），夠了也提醒，可以標「不用監控」。補充小題：標了「不用監控」的產品在跑時，這條線要不要排到後面？建議排到後面。
- **Q3 只保留最近幾天的資料夾來源，要不要能把收到的資料直接存成資料版本？** 建議：等「真實產線的資料怎麼來」這件事確定有這種資料夾，再做。

另外有兩件不用您決定、但先讓您知道的事（§9 末）：「可建模」做成系統提醒，不進待辦清單；資料管理套用、又綁了即時資料的線，改成只評宣告的那個產品。

---

## 1. 需求原文與現況

### 1.1 原文（`docs/handoff/designs/p3/sources/tree_full.txt` 第 49 行 `LEAF`，照錄）

- **id**：R2.1.1（priority：must；★ 原型 35 核心）。所屬節點 R2.1 的切分規則（第 48 行）：「單一節點：範圍鍵是後續所有動作的主鍵。『這個範圍有沒有參照、是哪一種、目前是未監控還是已監控』是同一個問題。」
- **statement**：「每個參照版本都要宣告適用範圍：產線 × 產品（依 R0.1.3 宣告的層級）× 參照類型 × 資料型態（連續或批次）× 變數集合（含各變數的定義版本）。必要時加上運轉區域（夏/冬、高/低負載），並宣告依可觀測變數自動選用區域的規則。參照類型包括：X 多變量基準、軟測量（X→Y 映射與適用域）、G1 的 Y 歷史基準、campaign 間距離分佈；四種都走同一套產生、證明、決定、維持流程。不變量：同一範圍在任一時刻最多只有一個現役版本，由 R2.4.1 的轉移維持。範圍外的資料拒絕評分，不得跨產品或跨產線借用參照。沒有合格參照的範圍，狀態為「未監控」，並顯示累積進度（已累積 a/b），只做不需參照的效度檢查；累積達標時，產生「可建模」待辦，並預填穩定時段。」
- **first_principle**：「不同產線、不同產品本來就不同。借用參照，會把「對象之間的差異」報成飄移，還讓人以為這條線已受監控。季節或負載造成的正常差異是物理事實，單一基準只能二選一：恆誤報，或放寬界限、讓隱性飄移全部看不見，所以分區才是正解。G1 的 Y 歷史與 campaign 間距離分佈，也是「正常」的定義；不當成參照來管理，就會變成沒人核准、會自己滾動的基準。」
- **acceptance**：「用產品 B 的資料呼叫 A 的參照：被拒。以隨機的啟用、回退、退役序列做性質測試：任一時刻、任一範圍的現役版本數都是 0 或 1。新產品顯示「未監控（已累積 12/48 h）」而不是綠燈，達標時出現「可建模」待辦（48 h 為 R0.5.1 的待裁定值）。建立兩個區域版本後，每筆結果都記錄所用的區域版本。G1 的 Y 歷史基準與 campaign 間距離分佈，都有自己的版本 ID，並出現在參照清單中。」
- 審查判定（`sources/p2_rows.json` 第 223 行起）：ms／vs 皆 PARTIAL，IN_SCOPE_M1_M3，impact high。白話缺漏（`sources/p2_leaves_plain.json` 第 162 行起）列有「『未監控（已累積 a/b）』與『可建模』待辦」。
- 相關矛盾（`sources/review_extract.json`，邏輯視角 overlaps）：「沒有分數」的原因語彙散在 7 片葉（含本葉的「未監控（已累積 a/b）」），建議全部併入 R0.4.1 的單一列舉。P3-10 §3.3 C1 已擇一：「未監控」是獨立主狀態，原因表歸 R0.4.1。

### 1.2 子項切分（P3-10 §3.2.1：acceptance 依「。」切）與歸屬

| 子項 | 內容（摘要） | 分級（P3-10 §3.6.2） | HEAD 現況 | 由誰負責 |
|---|---|---|---|---|
| R2.1.1-a | B 的資料呼叫 A 的參照被拒 | 必要 | **部分**：靜態線、建模精靈建的資料流線、資料管理檢查報告都把其他產品的時段排除（`demo.py:_timeline_scope`、`sources.py:segment_ids`、`data_workspace.py:score_snapshot` 的 `different_product`）；但**資料管理套用、又綁了即時資料來源的線（D2b）不排除**：`monitor.py:_scorer_grades` 對工作區評分者回 None，`tail_segments` 把 None 交給 `applicable_mask`，結果所有產品都被評分 | P3-10-c 驗證；D2b 的缺口由本設計 e 批順帶修正（§3.3「燈號」第 7 點；不是偵測器數學）→ 已由 TF-3（324026c）先做：`_scorer_grades` 對工作區評分者回 `[declaration.product]`，評分摘要加 `APPLIED_GRADES_RULE`（只對有宣告產品的套用線；回退到 r0 的快照沒有宣告，照舊），換區段寫說明；TE-10＝`tests/test_tf3_live_side.py::test_ttf3_1_*`（候選、原模型、原模型記 A、D 三種）與 `test_ttf3_2_*`（升級前已綁定），r0 由 `test_ttf3_6_*` 守。e 批改用 `buildable.covered_of` 時**沿用這兩條、不另寫**，`covered_of` 對套用的線必須排在模型的 `applicable_products` 之前（D3）。 |
| R2.1.1-b | 現役版本數 0 或 1 的性質測試 | 必要 | 不變式已有（`assets.py:AssetStore._recompute_current`、`replay_workspace` 的 PRIMARY KEY）；沒有性質測試 | P3-10-c 補測試 |
| **R2.1.1-c** | **新產品顯示「未監控（已累積 a/b）」而不是綠燈；達標出現「可建模」待辦** | **必要** | **沒有**（見 §1.3） | **本設計** |
| R2.1.1-d | 兩個區域版本 | 限期（觸發 LINE2） | 沒有 | 上線後限期 |
| R2.1.1-e | G1 Y 歷史基準與換線間距離分佈有版本 ID | 必要 | G1 基準進模型由 P2-G2；換線間距離分佈不存在（R3.1.5 屬 P3-10 §3.6.3 ②） | P2-G2；R3.1.5 的例外或另案 |

statement 裡的「預填穩定時段」不在驗收句（依 P3-10 §3.2.1 不判定），本設計仍照做（b2 批），因為沒有它，提醒只會把人送進精靈重新挑一次。

### 1.3 HEAD 現況（「路徑:函式」）

**哪些線會「沒有模型」**
- `frontend/demo_app.py:_np_create`（監控設定「新增製程」）：資料源下拉 `np-dataset` 只列 `demo.available_datasets()`（示範資料），建立 placeholder（`assets.py:AssetStore.create_process`，資料集必須已註冊）。
- 自家資料的線只由建模精靈 `_build` 建立；失敗時 `demo.py:discard_new_process` 收回（P1-UI-G3）。所以**自家資料線一建立就至少有一個模型版本**（待啟用或現役），除非之後全部刪除。畫面上**沒有刪除待啟用版本的按鈕**（`demo.delete_model` 在 `frontend/` 沒有呼叫者；`docs/guides/deploy_guide.md` §2.4d「刪除待啟用版本的按鈕尚未提供」）。
- 結論：R2.1.1-c 在本系統的主要情境是「**已監控 A 的線，資料裡出現模型不認得的產品 D**」；「沒有現役模型的線」只剩：只有待啟用版本（首頁「○ 待啟用 vN」；R0.4.1-a 之後是「□ 待啟用（vN）」）、版本都刪了、示範 placeholder。

**模型認得哪些產品**
- 自家資料模型：登錄紀錄 `provenance.applicable_products`（`demo.py:_own_provenance`＝訓練列的產品；`build_model_for_process` 以 `record_build(provenance=…)` 存進登錄，同時寫進 `bundle.applicable_products`）。`provenance.features` 是這個模型用的參數。**不用載入模型檔就讀得到**（`demo.py` 讀 `model_rec["provenance"]` 的前例在 `_score_current` 一帶）。
- 其他模型：`demo.py:model_grades_of`（訓練列的產品）；`_timeline_scope` 據此把其他產品的列標成段號 −1。
- 資料管理套用的版本：檢查報告的 `report["declaration"]["product"]`、`["machine"]`（`data_workspace.py:score_snapshot` 只評宣告的機台與產品，其他產品的段標 `different_product`、不進 `points`）；候選模型也以宣告的產品建（`candidate_workspace.py` 的 `build_bundle(d['product'], …)`）。
- `monitor.py:_scorer_grades`：資料流評分用 `applicable_products`，沒有就用 `model_grades_of`；工作區評分者與算不出來的回 None（不排除任何產品）。

**燈號（R2.1.1-c「而不是綠燈」的缺口）**
- `demo.py:_current_window`：首頁燈號＝「最後一個**可評分**的完整時段」；其他產品的時段跳過。
- `monitor.py:_finish_stream`：資料流線的燈號同樣取 `evaluated = [x for x in points if x.get("status") != "not_applicable"]` 的最後一段。
- `replay_workspace.py:ReplayWorkspace.asset`：套用的線取 `result['points'][-1]`，報告裡只有宣告產品的段，所以也是「沿用換線前的燈號」。
- 結果：線改跑 D 之後，三種線都仍回傳 A 最後一段的 healthy／alarm；首頁只多一個舊的「資料時間」。**沒有任何地方告訴人「這條線現在在跑沒有模型的產品」**（`git grep "其他產品" HEAD -- frontend` 只出現在趨勢圖灰底、告警規則說明與資料管理報告的排除列計數）。
- 讀 `status` 的地方很多（修訂時以 `git grep` 逐處找過，§3.3「燈號」第 6 點列表）：除了狀態字，還有 `demo.assets_overview` 的 `n_monitored`／`plant_status`（全廠橫幅「已監控產線未觸發告警 · N 監控中」，`fleet.line_cards`）、`workbench.overview` 的「需要處理」篩選（畫面上的名稱，value `attention`；對齊-1 誤寫成「需要注意」）、健康度欄、建議下一步、`fleet._STATUS`（另一份燈號字典）、`fleet.next_attention_line`、產線頁是否畫完整趨勢（`fleet.py` 兩處 `status in ("healthy", "alarm")`）。`workbench.status_summary` 只有「製程告警／未結事件／資料待確認／待建模／待啟用」四格，**沒有「未觸發告警」這一格**（初稿寫錯，§13）。
- 探針（§7）：示範資料集 tep、tep_tp、synthetic、uci_gas_drift、ccpp、steel 的最後一列產品都在預設基準段的產品內，所以改燈號（e 批）**不會改變示範線預設模型的首頁燈號**。

**沒有現役模型的線（只收資料）**
- `monitor.py:_process_line` → `_collect_only_line`：綁了資料來源、沒有現役模型的線只收資料；線狀態 `scoring.state="no_active_model"`、`light.tone="gray"`、`light.text="只收資料（不評分）"`（M24，`tests/test_monitor_collect.py::test_m24_bound_line_without_active_model_only_collects_and_is_never_green`）。沒有累積進度。
- `demo.py:assets_overview`：沒有現役模型、沒有工作區使用版本的線 `status="placeholder"`；`frontend/workbench.py:STATUS_LABELS["placeholder"]="待建模"`、`line_priority` 第 4 組、`status_summary` 的「待建模／待啟用」計數。

**「可以建模」的條件（只有精靈自動建議那一條）**
- `src/health_index/deploy/workspace_datasets.py:minimum_rows(window, n_features, config=DEFAULT)`：建模最少列數＝max(3W, 每維最少樣本×p, 30)（`config.min_samples_per_dim`＝10），「精靈前後各半，選段要它的 2 倍」。
- `workspace_datasets.py:clean_runs(frame, columns, cadence)`：同產品、穩態、同生產段與機台、相鄰時間差＝取樣間隔（差超過 1e-6 秒就斷開）、**所給參數**都有效的連續區段。
- `workspace_datasets.py:_varies`：段內每個參數都有變化（ptp > 0），與建模的「訓練參數沒有變異」同一條件。
- `workspace_datasets.py:auto_golden(name, prefer, *, window=None, features=None)`：在**最早**一段長度 ≥ 2×最少列數、每個參數都有變化的乾淨區段裡找；那段短於 4×最少列數時整段建議，否則用 `_auto_select_golden` 在裡面再挑一段（挑出來不合格就改建議整段）。**不限定產品**（最早一段若是 A，就建議 A）。模組說明寫明「不保證一定建得成」（P1-M4 收尾）。
- `demo.py:golden_arg_from_spec(name, spec, *, window)`：自家資料的 `"auto"`／`"auto_long"` 交給 `auto_golden`，**不傳 features**（所以精靈取消勾選參數時，自動建議仍看全部參數；devlog 2026-10-11 已知限制）。呼叫它的有 `own_data_block`、`build_model_for_process`、`resolve_golden_runs`、`fwer_preview`、`fit_plan_preview`。
- 精靈：`frontend/demo_app.py:_golden_preview` 在自動模式下把 `golden-spec` 存成字串 `"auto"`／`"auto_long"`；能不能沿用上次的自動結果（`same`）只比對模式與每段筆數。`_auto_golden`（「重新自動挑段」按鈕）也只帶資料、模式、每段筆數。按「建立模型」時 `_build` 把字串交給 `own_data_block`、`build_model_for_process`，兩者各自再解析一次。
- 既有測試：`tests/test_workspace_datasets.py::test_tw9_auto_suggestion_passes_the_baseline_rules`、`test_auto_suggestion_skips_runs_where_a_parameter_never_changes`、`test_auto_suggestion_passes_the_baseline_rules_when_part_of_the_run_is_flat`。

**收進來的資料能不能建模**
- `workspace_datasets.py:options`：精靈第①關只列 `ws-` 資料版本；`st-<資料流>`（`_build_stream`）只供異常證據頁逐窗下鑽（模組說明 P1-M5）。
- **精靈第①關「從 API 抓一段歷史資料」**（P1-M7）：`demo_app.py:_wiz_api_box`、`_wiz_api_pull` → `frontend/api_sources.py:pull_for_wizard` → `ingest.SourceCatalog.pull_history`，用資料管理裡存的 API 設定（`wiz-api-spec`）與起訖時間（`wiz-api-from`／`wiz-api-to`，文字、含時差）抓一段存成資料版本，`_wiz_source` 接著選上它。上限 10 萬列或 10 MB，超過拋 `too_large` 請人縮短範圍。
- `frontend/demo_app.py:_build_entry`：「為既有產線建模」把資料源鎖定為 `p["dataset"]`（建立時那份資料版本）；這條線有工作區使用版本時改到資料管理。
- `_enter_wizard` 的 `dm-build-first`（資料管理「用這份資料建第一個基準」）：新產線模式，預選那份資料版本的**第 1 個機台**。
- `demo.create_process(…, area=None)` 有區域參數，但 `_build` 建新產線時沒有傳，新線落在「未分區」；新產線的停機門檻用全系統預設，每小時一筆的資料在第①關一定會遇到門檻衝突（P1-0）。
- `ingest.py:StreamSource.frame`／`last_row_info`：資料流列（UTC 時間、機台、產品、模式、生產段、各參數）。原始檔內容只在「有更正的批次」才存（`raw` 表），所以資料流本身無法還原原檔。綁資料來源時 `_bind` 一律建新的資料流（`uuid4`）。

**待辦（告警）資料檔**
- `src/health_index/deploy/events.py:Incident`：必填 `detected_at`、`window`、`health`、`confidence`、`top_cause`、`severity`，關案原因固定為完成處置／確認誤報／已知情境忽略；`IncidentStore.stats` 與 P2-K1 的主管數字以此計算處理時間與誤報比例。「可建模」不是異常，塞進這裡要編造健康度與主因、還會污染誤報比例（§3.1）。

**判斷規則設定**
- `src/health_index/deploy/policy.py:SETTINGS`：6 項，沒有「累積達標量」。P3-10 §3.7 把「累積達標量」列為 `pending`／`calibration`（交 P3-6）。

---

## 2. 目標與不做的事

### 2.1 目標

1. **一個定義**：「可以建模的連續資料」與「需要多少」只有一個定義處，而且和建模精靈的自動建議**同一條件、同一組參數**——系統說「可建模」⇒ 精靈在那個產品的資料裡，自動建議一定找得到符合正常基準段規則的一段。
2. **看得到進度**：自家資料線、資料管理套用的線、資料流線上，資料裡出現、沒有模型在看的產品，在產線頁「模型與版本」分頁（全部）與首頁（只寫目前在跑的那個）顯示「未監控」與「最長一次連續 a／需要連續 b」。
3. **主動提醒**：達標時在首頁那條線、產線頁、「監控設定」頁出現「可建模」提醒；「告警待辦」頁只放一行連結。「去建模」進精靈時資料、參數、產品都已帶好；不想監控的產品可以一次多選標「不用監控」，或標「由哪條產線監控」（姓名、理由、可撤回）。
4. **不是綠燈**（依 Q2）：產線改跑模型不認得的產品時，燈號不沿用換線前的綠燈（e 批）；這個產品若已由別條線監控，寫中性的「＠ 由其他產線監控」（小字寫是哪條產線）。
5. **不會循環**：照提醒建的新產線與原產線互相記好「由哪條線監控」，兩邊都不會反過來提醒對方的產品。
6. **收進來的資料也能建模**：API 來源走精靈既有的「從 API 抓一段」；資料夾來源匯入原始檔；只有滾動資料夾才需要 d 批（依 Q3、B(1)）。

### 2.2 不做的事（以及理由、留給誰）

| 不做 | 理由／留給誰 |
|---|---|
| 改偵測器數學（`detectors/`、`health.py`）、改 `_auto_select_golden` 挑段演算法、改 `clean_runs` 的判定 | Rule 3、Rule 5。本設計只「數」可建模的資料，並讓自動建議可以「限定產品與參數」（新增的選段規格，舊的字串規格行為不變） |
| 讓一條產線同時有多個現役模型（每個產品一個） | 會改登錄的結構（一條線一個現役，`AssetStore._recompute_current`），屬骨架變更。照提醒建的模型成為**一條新產線**；產品階層 R0.1.3 是限期項目（LINE2） |
| 把「可建模」寫進待辦（告警）資料檔 `incidents.json` | §3.1(2)：要編造健康度與主因、污染 P2-K1 誤報比例與處理時間 |
| 示範資料線（tep、tep_tp、synthetic…）的累積進度與提醒（a、b 批） | 示範資料的其他產品段多半是刻意放的短段，提醒只會是示範畫面的雜訊，也會改到大量示範畫面的既有測試。**e 批的燈號規則對示範線照樣適用**（探針顯示預設情況不會改變燈號） |
| 原 c 批：資料管理「用原模型檢查」結果裡另外提示「可建模」 | 「套用」的線已納入 a 批（§3.3），每月匯入、套用的情境由產線頁照常提示；只檢查、沒套用的報告少有人回頭看（Rule 2）。a、b 上線後若有人需要再補 |
| 跨多份資料版本「累加」 | 可建模要的是**一段連續**資料（精靈不能把中間刪掉拼接，`candidate_workspace.training_problems`）；不同檔案之間不連續。每份資料版本、每條資料流各自計算 |
| 寄信或推播「可建模」 | SMTP 暫緩（P3-3）；P2-N1 的通知內容只管待辦 |
| 代表性檢查（夠不夠涵蓋各種運轉狀況） | R2.2.2 另一個缺口（P3-10 §3.6.3「①？」）；本設計的「需要 b」是**最低要求**，畫面不宣稱代表性 |
| 用現有狀態代碼之外的方式另寫顏色 | 新狀態一律加在 R0.4.1 狀態表（§3.1(3)、§4）；本設計定代碼、文字與屬於哪一類狀態，圖示與色調已和 R0.4.1 對齊（§3.1(3) 的定案段） |
| 批次製程（IndPenSim）線 | 批次結果在首頁只是報告摘要、不亮燈（U10） |
| R2.1.1 的其他子項（-a、-b、-d、-e） | 見 §1.2 歸屬表；-a 在 D2b 線上的缺口由 e 批順帶修正 |
| 化驗值（G1）的「新方法累積中」 | R3.1.3；自家資料線這輪沒有化驗值（U8） |
| 修好精靈「取消勾選參數時自動建議仍看全部參數」的既有限制 | Rule 3。本設計只讓**新的**選段規格帶參數；舊的 `"auto"` 字串行為不變。這是 devlog 2026-10-11 記下的已知限制，`post_p2_plan.md` 與 `specs/P1-17a.md` 都還沒有排它；要不要另排一小批由主代理決定 |

---

## 3. 設計

### 3.1 五個關鍵選擇（Rule 7：擇一並說明）

**(1)「需要多少」用系統自己的規則，參數照這條線的現役模型**（Q1 建議）
- 定義：需要 b ＝ `need_rows(p, W, config)` ＝ `2 × workspace_datasets.minimum_rows(W, p, config)` 筆。
  - 參數 F（p＝F 的個數）：這條線**現役模型（或套用版本）用的參數**——自家資料模型取 `provenance.features`，其他模型取 `bundle.x_columns`，套用的線取報告模型參數經 `declaration.feature_map` 對到資料欄名；這條線沒有模型時才用資料的全部參數。理由：替 D 建模時本來就該用同一組儀表；用全部參數時，只要有一個設定值或備用儀表一直不動，所有產品都永遠不會被提醒（§12 T12／F5）。
  - 每段筆數 W：同一個模型的每段筆數；沒有模型時用精靈預設 60。
  - 換算時數＝b × 取樣間隔秒數，用既有的 `_duration_text` 寫法（§3.4）。
- 已累積 a ＝「**最長一次連續**可以建模的資料」的筆數，不是總筆數。理由：精靈只接受連續一段；用總筆數會出現「a ≥ b 卻建不了」的死路。畫面另外寫「共 n 次、合計 x」與斷開的原因，讓人看得出為什麼最長一次那麼短（§12 T11／F7）。
- 「可建模」⇔ 這個產品有一段連續資料長度 ≥ b，**而且段內 F 的每個參數都有變化**——正是 `auto_golden(features=F)` 的條件。
- 「可建模（不含參數 X、Y）」：最長一次連續裡有參數完全沒變化，扣掉它們之後（至少還有 2 個參數）長度已 ≥ 重新算的 b → 照樣提醒，按鈕寫〔去建模（不含 X、Y）〕，進精靈時已經扣好（§12 F5）。
- 另一種做法（固定時數 48 小時，清單示意值）：沒有依據，每小時一筆的線 48 小時只有 48 筆，提醒了精靈卻找不到夠長的一段 → 不採（留在 Q1 (c)）。

**(2)「可建模」是算出來的提醒，不是存起來的待辦**
- 什麼時候出現、什麼時候消失，全部由資料與登錄決定（確定性、可重算）；網頁**每次顯示時**用最新的登錄重算（不等下一輪自動監控，§3.3）。
- 唯一要存的是人的決定（「不用監控」「由產線 L2 監控」）與照提醒建模成功時的流程紀錄，存在產線登錄（§3.2.2），有稽核。
- 另一種做法（放進待辦資料檔，kind＝`model_ready`）：可以沿用認領、關案、歷程，但待辦紀錄必填的健康度、信心、主因都要編造；關案原因只有「完成處置／確認誤報／忽略」，用「忽略」關掉的提醒會被 P2-K1 算進「由人關案」的分母，稀釋誤報比例。不採。
- 代價與詮釋：驗收原文寫「出現『可建模』**待辦**」，本設計做的是「系統提醒」（不認領、不逾期、不算誤報、不算件數）。這是對原文的詮釋，要在 P3-10 §3.3 衝突表加一列（C11），證據帳的 `note_zh` 引用它，免得盤點時被照字面判不通過（§4、§9 末）。

**(3)「在跑模型不認得的產品」用新的狀態代碼，不沿用 `healthy` 再另寫顯示函式**（e 批）
- 選擇：`assets_overview` 直接把狀態改成兩個新代碼之一——`other_product`（「↹ 未監控（在跑其他產品）」）或 `watched_elsewhere`（「＠ 由其他產線監控」）。原本的分數放進 `running_other.prev`，`health` 清成 None（健康度欄寫既有的「尚無有效分數」，換線前的分數只寫在小字）。
- 理由（fail-safe）：HEAD 讀 `status` 的地方約 20 處（§3.3「燈號」第 6 點）。如果狀態維持 `healthy`、靠一個共用顯示函式換字，漏改任何一處都會**默默顯示綠色「未觸發告警」**，而且測不出來；改成新代碼後，漏改的地方會落到「未知」（灰、不是綠），而 `n_monitored`、全廠橫幅這類用 `status in ("healthy", "alarm")` 判斷的地方**自動就不會把它算成監控中**（「需要處理」篩選用 `status != "healthy"`，新代碼自動進來，`watched_elsewhere` 要明寫排除，§3.3「燈號」第 6 點）。狀態代碼只在顯示時算、不寫檔，加代碼不影響已存資料。
- 另一種做法（技術紅隊提的「status 不變、統一經過同一個顯示函式」）：改動處差不多，但失敗時是不安全的方向 → 不採。
- 和狀態表的關係（2026-10-14 主代理對齊）：這裡原本寫「GAP-R0.4.1 第 220 行寫成『R2.1.1 做成 `placeholder` 的變體』，要同步改」；R0.4.1 已照本設計改好（對應的地方是它的 §3.2 主狀態對照與擴充規則、§3.10、§4.3）。本設計擇一——**沒有現役模型的線**照 R0.4.1 原規劃；**有模型、在跑它不認得的產品**是 R0.4.1 狀態表的兩個新主狀態。理由：做成 `healthy` 的變體會帶綠色 ●，違反 R0.4.1 驗收「未監控不得與健康共用顏色或圖示」；做成 `placeholder` 的變體會被排序、按鈕、計數當成「沒有模型」，產線頁也不畫完整趨勢。原本這裡把待建模寫成 ○，和 R0.4.1 修訂版（待建模改 □、形狀族一形一義）矛盾，已改。同日對齊-2 依兩位獨立紅隊複審修訂了這段定案（§12「對齊-2」）。兩份設計逐字相同的定案如下（不一致時以 R0.4.1 為準）：

    **未監控相關的三種主狀態（R0.4.1 與 R2.1.1 對齊定案；主代理 2026-10-14 對齊，同日依兩位獨立紅隊複審修訂（「對齊-2」）；這一段在兩份設計逐字相同，不一致時以 GAP-R0.4.1 §3.2 為準）**

    - `placeholder`（沒有現役模型的線）：照 R0.4.1 原規劃——主狀態「□ 待建模」（有待啟用版本時用變體「□ 待啟用（vN）」），琥珀色調（`warning`）、意思 `no_score`；R2.1.1 a 批的累積進度寫在小字，不改主狀態。
    - `other_product`（有現役模型、在跑它不認得的產品）：主狀態「↹ 未監控（在跑其他產品）」，字固定、不帶產品名；琥珀色調（`warning`）、意思 `no_score`；和 `placeholder` 同屬需求原文的主狀態類別「未監控」。在跑哪個產品寫在下一行小字：資料流線寫「目前在跑產品 {product}」，靜態線與套用的線寫「資料最後一段是產品 {product}」（依 `running_other.basis`）；換線前的結果、健康度與資料時間也只寫在小字，健康度欄不放換線前的分數（R2.1.1 §3.4）。在跑的產品標了「不用監控」時仍是這個主狀態（照實：沒有人在看），小字加「產品 {product} 已標不用監控（{by}，{at}：{reason}）」。
    - `watched_elsewhere`（在跑的產品標了「由產線 L2 監控」，L2 還在、而且 L2 的現役模型認得這個產品；任一條不成立就算 `other_product`）：主狀態「＠ 由其他產線監控」，字固定、不帶產線名；中性灰（`unknown` 色調）、意思 `no_score`，不算「未監控」；小字寫「產品 {product} 由「{line}」監控；這條線此刻不評分」。
    - 前提與優先順序：只有原本算出的狀態是 `healthy`（含待確認）、最後一列是穩態（或沒有模式欄）、covered 不是 None 時，才改成這兩個狀態；`alarm`（紅燈保留）、`data_unavailable`、`stale`、`placeholder` 一律優先、不改（R2.1.1 §3.3「燈號」第 1–3 點）。
    - 圖示：↹（U+21B9）、＠（U+FF20，全形）各登記成一個新的形狀族（意思都是 `no_score`）；8 個主狀態的圖示 ▲●？■□－↹＠ 兩兩不同，(色調, 圖示) 也兩兩不同。兩個都在 13px 實際畫過、轉灰階看過（R0.4.1 §3.2 擴充規則「圖示怎麼選的」）。圖示只畫在畫面上（`status_chip`、`status_inline`、`badge`、圖例）；通知、匯出、主控台、紀錄檔只寫字、不帶圖示（↹ 不在 cp950 字集）。
    - 排序：`other_product` 沒有未結待辦時歸「未監控」組（「有未結待辦」之後、「其餘」之前；組內排在待建模／待啟用之前），有未結待辦或待辦數讀不到時歸「有未結待辦」組；`watched_elsewhere` 比照綠燈：有未結待辦或待辦數讀不到歸「有未結待辦」組，否則歸「其餘」。在跑標了「不用監控」的產品時，排序與「需要處理」篩選依 R2.1.1 §9「Q2 補充」的回答（建議：比照 `watched_elsewhere`）。
    - 計數與篩選：兩者都不算「監控中」。首頁計數格「待建模／待啟用」改名「未監控」，數字＝`placeholder`＋`other_product` 的條數（含在跑標了「不用監控」產品的線），數字下面寫「待建模／待啟用 {n1} · 在跑其他產品 {n2}」（仍是 4 格）；全廠橫幅在 n2 > 0 時加「／{n2} 未監控（在跑其他產品）」；組名「未監控」登在狀態表的 `GROUP_LABELS`。首頁篩選「需要處理」（value `attention`）含 `other_product`、不含 `watched_elsewhere`（有未結待辦時照現行規則進來）；篩選選單加一項「未監控（在跑其他產品）」（value `other_product`）。細節見 R2.1.1 §3.3「燈號」第 6 點。
    - 維護：改這一段時兩檔一起改，改完以 sha256 核對兩段相同。

**(4) 照提醒建的模型是一條新產線，兩條線都記「由哪條線監控」**
- 照提醒建模成功時，同一個動作寫兩邊的登錄（§3.2.2）：原產線 L 記「產品 D 由 L2 監控」；新產線 L2 記「產品 A（L 的模型認得的產品）由 L 監控」，L 已標「不用監控」的產品也照抄到 L2（理由用固定文字「沿用產線 L 的標記」）。這是明確的流程動作，不是推論（§8.2 禁止的是「自動推論」）。
- 理由：L2 看的是同一份資料（同一份資料版本或同一個資料來源），它的模型只認得 D，資料裡的 A 一定夠長；不寫 L2 那一側，L2 一啟用就會提醒「產品 A 可建模」，再按一次就生出「L 線（產品 D）（產品 A）」，可以無限循環（§12 T2／F1）。

**(5) 資料管理「套用」的線納入**
- covered（模型認得的產品）＝`{report.declaration.product}`（單一產品、確定、不必載入模型）；進度用報告那份資料版本、宣告的機台、報告模型的參數計算；最後一列取報告結果最後一段的描述（`result.segments[-1]` 的 product、mode、end），不必另外讀資料。
- 理由：使用者 2026-10-06 第三步 Q2「真實產線維持經資料管理『套用』上首頁」，`docs/guides/deploy_guide.md` §2.4d 也這樣寫；不納入，最可能的真實上線路徑上 R2.1.1-c 不成立（§12 T4／F2）。

### 3.2 資料格式與存放

#### 3.2.1 累積進度（新模組 `src/health_index/deploy/buildable.py`，純函式、確定性、無 I/O）

```python
RULE_VERSION = "buildable-v2"

def need_rows(n_features: int, window: int | None = None, config=DEFAULT) -> int:
    """2 × workspace_datasets.minimum_rows(window or DEFAULT.drift_window, n_features, config)（唯一定義處）。"""

def scan(frame, features, sample_seconds, *, source_id, need, carry=None, row0=0) -> dict:
    """增量掃描：回傳新的 carry。carry=None 或 digest 不符＝從頭。對同一份資料，一次掃完與任意切塊依序掃完結果相同。"""

def summary(carry, *, covered, watch, pending, lines) -> dict:
    """carry＋（顯示當下讀的）模型認得的產品、人的標記、待啟用版本、現有產線 → 畫面用的摘要（見下）。"""

def last_row(frame) -> dict | None:
    """{product, mode, ts}；給 e 批判斷「目前在跑什麼」（靜態線）。"""
```

- 「一段」的定義逐字沿用 `clean_runs`：列有效＝**F 的**所有參數有限值，且（有 `mode` 欄時）`mode=="steady"`；相鄰兩列的產品、生產段（`campaign_id`）、機台任一不同，或時間差與取樣間隔差超過 1e-6 秒 → 斷開。實作**呼叫同一套判定**：把 `clean_runs` 的斷點規則抽成內部小函式，回傳每列「斷開與否＋原因」，`clean_runs` 與 `scan` 共用；`clean_runs` 對外行為逐位不變，由既有 T-W9 守住。
- `carry`（JSON）：

```json
{"rule": "buildable-v2",
 "digest": "<sha256(RULE_VERSION, need, window, 排序後的 F, 取樣間隔, source_id)>",
 "source_id": "ws-…-m1 或 資料流代號", "need": 440, "next_row": 25120,
 "tail": {"start_row": 25001, "start_ts": "…Z", "key": ["D", "c7", "L1"], "last_ts": "…Z", "n": 120,
          "mins": ["..F 個.."], "maxs": ["..F 個.."], "qualified_ts": null},
 "last": {"product": "D", "mode": "steady", "ts": "…Z"},
 "products": {"D": {"runs": 4, "rows": 1960, "last_seen_ts": "…Z",
                    "best": {"n": 210, "span": ["…Z", "…Z"], "flat": []},
                    "first": {"span": ["…Z", "…Z"], "n": 520, "reached_ts": "…Z"},
                    "breaks": {"gap": 3, "invalid": 1, "nonsteady": 0, "segment": 0}},
              "A": {"…": "…"}},
 "logged": ["D"]}
```

  - `products[P]` 隨每列更新，**包含還沒斷開的尾段**（所以 `summary` 不必看 `tail`）；`tail` 的最大最小值只用來接續下一次掃描。
  - `best`＝最長一次連續（含它的 `flat`：段內完全沒變化的參數）；`first`＝**最早**一段合格（長度 ≥ b 且 F 每個參數都有變化）的連續資料，`reached_ts`＝這段第一次同時滿足兩個條件的那一列的資料時間（用段內累計最大／最小值逐列判斷，與切塊無關）。
  - `breaks`＝這個產品的連續資料被什麼切斷過（取樣中斷、無效值、非穩態、同產品換生產段或機台）；換成別的產品不算。
  - `digest` 含 `need`（§12 T9）：改了 `min_samples_per_dim`、每段筆數、參數或取樣間隔時從頭掃，`first`／`reached_ts` 也跟著重算。
- `summary(...)` 回傳（畫面與測試讀這個）：

```json
{"rule": "buildable-v2", "window": 60, "n_features": 22, "sample_seconds": 60.0, "need_rows": 440,
 "covered": ["A"], "last": {"product": "D", "mode": "steady", "ts": "…Z"},
 "products": [{"product": "D",
               "status": "accumulating|buildable|buildable_reduced|ignored|elsewhere|pending_version",
               "best_rows": 210, "runs": 4, "total_rows": 1960, "first_span": null, "last_seen_ts": "…Z",
               "flat_columns": [], "reduced_need_rows": null, "breaks": {"gap": 3, "invalid": 1},
               "watch": null, "note": null}]}
```

  - `covered`（顯示當下讀，§3.2.3）：自家資料模型＝登錄 `provenance.applicable_products`；套用的線＝`{declaration.product}`；其他模型＝`model_grades_of`；**算不出來＝None → 不列任何產品層級的「未監控」**，畫面沿用既有揭露「此模型未記錄訓練產品」。沒有現役模型的線＝空集合。
  - `products` 只列不在 `covered` 裡的產品，依 `last_seen_ts` 由新到舊排（試產一次就不再生產的產品會沉到後面，§12 F14）。
  - `buildable_reduced`：`best.flat` 不空、F 扣掉它們後至少 2 個參數、`best.n ≥ need_rows(p−|flat|)`。只看最長一次連續（Rule 2）；畫面寫「可建模（不含參數 X、Y）」。
  - `elsewhere`：只在 `watch` 指向的產線（代號＋建立時間）還存在時算數；那條線被移除 → 狀態回到 accumulating／buildable，`note`＝「原本記錄由產線 L2 監控，但 L2 已移除」；那條線還沒有現役模型 → 仍是 `elsewhere`，`note`＝「L2 還沒有現役模型」（§12 T13）。
  - `pending_version`：這條線有**比現役新**的待啟用版本，而且它的 `provenance.applicable_products` 含這個產品 → 這個產品不提醒，`note`＝「有待啟用版本 vN 認得這個產品：先決定啟不啟用它（{第一個不能啟用的原因}）」。待啟用版本**沒有** provenance（舊紀錄、示範線）→ 照常提醒，另加註「這條線另有待啟用版本 vN（沒有記錄認得哪些產品）」（§12 T6／F3，衝突擇一見 §12）。

#### 3.2.2 人的標記與流程紀錄：產線登錄的 `product_watch`（b1、b2 批）

- 位置：`models/registry.json` 的製程紀錄加選填鍵（`assets.py:registry_problem` 不檢查多出來的鍵，舊程式照讀）：

```json
"product_watch": {"B": {"state": "ignored", "by": "王小明", "at": "2026-11-02T10:15:00+08:00", "reason": "B 是試產，不監控"},
                  "D": {"state": "elsewhere", "line": {"id": "l-d", "created_at": "…"}, "by": "…", "at": "…",
                        "reason": "照『可建模』提醒建立產線「L 線（產品 D）」", "source": "build_flow"}}
```

- 新方法 `AssetStore.set_product_watch(process_id, products, *, state, by, reason, line=None, source="manual", at=None)`（一次可給多個產品，一次存檔、每個產品一筆稽核）、`clear_product_watch(process_id, product, *, by, reason, at=None)`：姓名與理由必填（空白 → ValueError）；`elsewhere` 必須給一條**存在、不是自己**的產線；稽核動作 `product_watch_set`／`product_watch_clear`，`detail` 記產品、狀態、理由、來源；原子寫入沿用 `_save`。
- 寫入的只有三種明確動作（不自動推論）：
  1. 人在「這些產品不用監控」表單勾選、填理由；表單的選填欄「由哪條產線監控」選了 → `elsewhere`，沒選 → `ignored`（§12 F10）。
  2. 照提醒建模成功（b2 批，`demo.record_watch_after_build`）：原產線 L 上，新模型 `provenance.applicable_products` 裡、L 不認得的產品 → `elsewhere(L2)`；新產線 L2 上，L 認得的產品 → `elsewhere(L)`，L 的 `ignored` 產品照抄（理由固定文字）。新模型認得的產品不含提醒的 D（人在精靈裡改選了別段）→ L 不記 D，畫面講明（§12 T1）。
  3. 撤回（任一種都可撤回；撤回後資料夠了會再提醒）。

#### 3.2.3 計算放在哪裡、網頁讀什麼（a 批）

- **資料流線**（綁了資料來源；有沒有現役模型都算）：自動監控在 `_collect_only_line`、`_stream_blocked`、`_finish_stream` 三條路徑各呼叫一次 `buildable.scan`，只讀 `next_row` 之後的新列（`StreamSource.frame(next_row, n)`），把 `buildable_carry`（含資料流代號）與 `buildable_covered`（評分者當時的適用產品，給舊模型沒有 provenance 時備用）寫進 `monitor_lines.body`。`_collect_only_line` 整份新建 body，要自己帶上掃描結果；`_line_error`、例外路徑本來就複製舊 body。**`_write_line` 不改**（共用函式裡不藏副作用；`_static_line`、`_workspace_line`、idle 的新 body 自然沒有這兩個鍵，解除綁定後進度就消失，§12 T8）。
- `_finish_stream`、`_stream_blocked` 另在線狀態的 `light` 加 `last_row={product, mode, ts}`（`StreamSource.last_row_info()`，實測 0.0007 秒），給 e 批用。
- **靜態自家資料線**（`p["dataset"]` 是 `ws-`，沒有綁資料來源、沒有工作區使用版本）與**套用的線**（有工作區使用版本、沒有綁資料來源）：`demo.assets_overview` 呼叫 `buildable.scan(carry=None)`，結果以 `(DATA_DIR, 快照 id, 機台, digest)` 在程序內記住（資料版本不可變；比照 `workspace_datasets._CACHE` 加鎖、設上限 64 份，§12 T20）。
- **網頁顯示時**一律呼叫 `buildable.summary(carry, covered=…, watch=…, pending=…, lines=…)`，後四者都是當下讀登錄的結果（covered 讀不到 provenance 時才用 `buildable_covered`）。所以按了「不用監控」、啟用了模型、線被移除，提醒**立刻**更新，不必等下一輪自動監控（預設 5 分鐘），自動監控停了也一樣（§12 T7）。存在 body 的東西只有 carry，`monitor.log` 的「已夠建模」那行由自動監控依 carry 寫。
- 網頁只在「這條線目前綁著、而且 carry 的資料流代號等於線狀態 `source.stream_id`」時讀資料流線的進度；換綁新的資料流 → `digest` 不符 → 新資料流從頭掃，舊資料流尾端沒斷的那一段不接續（揭露，§8.1）。
- 示範資料線：不算（a、b 批）。

#### 3.2.4 選段規格帶產品與參數（b2 批）

- 新的選段規格（只有從提醒進精靈時才會產生）：`{"auto": "stable" | "long", "product": "D", "features": ["x1", …] | null}`。
- `demo.golden_arg_from_spec`：只對 `ws-` 資料接受這種規格，交給 `workspace_datasets.auto_golden(name, prefer, window=…, features=spec.features, product=spec.product)`；示範資料遇到這種規格 → ValueError（白話：只有自家資料能限定產品）。舊的 `"auto"`／`"auto_long"` 字串、`{"range"}`、`{"segments"}` 行為逐位不變。
- `auto_golden` 加 `product=None`：只考慮該產品的乾淨區段；None＝原行為（T-W9 等既有測試守住）。
- 因為產品跟著選段規格走，`own_data_block`、`build_model_for_process`、`resolve_golden_runs`、`fwer_preview`、`fit_plan_preview` 都**不必改簽名**，各自解析時都會限定產品（§12 T1）。
- 精靈：`_golden_preview` 在 `wiz-proc.prefill.product` 有值、自動模式時產生這種規格（features＝目前 `feature-sel` 的選擇；全選＝null）；判斷能不能沿用上次自動結果的 `same` 要一起比對 product 與 features；「重新自動挑段」按鈕 `_auto_golden` 加讀 `wiz-proc` 與 `feature-sel`，不弄丟 product。

#### 3.2.5 收進來的資料存成資料版本（d 批，只有滾動資料夾才需要；依 Q3、B(1)）

- 新方法 `ingest.SourceCatalog.export_snapshot(stream_id, start_ts, end_ts, *, title, by, reason) -> dict`：讀資料流 `[start_ts, end_ts]` 的列 → 轉成表格（時間欄 UTC ISO 含時差、機台、產品、模式、生產段、各參數；數值以 `%.17g` 寫出，無效值寫空格）→ `DataWorkspace.upload` → `create_snapshot`（**同一條匯入路徑**，比照 `pull_history`）→ 留 `source_records` kind='export'：`{id, stream_id, binding:{id, revision}, spec:{id, revision, title}, span, rows, snapshot_id, upload_id, by, at, reason, title}`。
- 上限沿用 `pull_history`（Rule 7 擇一：**超過就拒絕並說明**，不自動截斷）：10 萬列，**以及**轉成表格後 10 MB，以先碰到的為準。22 個參數時每列約 457 位元組，10 MB 大約只放得下 23,000 列，所以實際上先碰到的是 10 MB（§7）。畫面預設的範圍＝可用連續資料的開頭起、最多 4×b 筆（夠自動建議在裡面挑段），預設不會碰到上限。
- `ingest.py:snapshot_defaults`：資料版本來自 export 時，另回 `source={spec_id, revision}`，綁資料來源時預設用**原來那份資料來源設定**（比照 `pull_for_snapshot` 的 API 前例）——不能用匯出用的表格欄位去讀原始檔。
- 匯出用的欄位對應（時間欄名、時區寫法、空格當無效值）是否被 `create_snapshot` 接受：**NOT VERIFIED**（§10），d 批規格動工前在 G4 commit 後的 HEAD 查。

### 3.3 流程

**算進度的線與「模型認得的產品」（a 批；e 批先建共用的小函式）**

| 線的種類 | 怎麼認 | covered | 參數 F、每段筆數 W | 資料與最後一列 |
|---|---|---|---|---|
| 靜態自家資料線 | `p["dataset"]` 是 `ws-`、沒綁來源、沒有工作區使用版本 | 現役模型 `provenance.applicable_products`（沒有 → `model_grades_of`） | 現役模型 `provenance.features`、`window` | `p["dataset"]` 的整份資料；最後一列＝`ds.frame` 最後一列（`_score_current` 本來就載入） |
| 套用的線 | 有工作區使用版本、沒綁來源 | `{report.declaration.product}` | 報告模型 `x_columns` 經 `declaration.feature_map` 對到資料欄；報告 `settings.window` | 資料版本 `dataset_name(report.snapshot.id, k)`，k 依 `declaration.machine`；最後一列＝`result.segments[-1]` |
| 資料流線 | 綁了資料來源 | 現役模型同上；D2b（套用＋綁來源）＝`{declaration.product}`；沒有現役模型＝空集合 | 評分者模型的參數與窗長；沒有模型＝資料流全部參數、60 | 自動監控存的 carry；最後一列＝`light.last_row` |
| 示範資料線 | 其他 | e 批用 `model_grades_of`；a、b 批不算 | — | e 批用 `ds.frame` 最後一列 |

這張表的 covered 由一個函式產生（`buildable.covered_of(...)`，e 批建立），a 批的進度、e 批的燈號、`monitor._scorer_grades`（D2b 那一支）都用它，不各寫一份。

**提醒的出現與消失（b1 批）**
- 網頁顯示時算出的 `summary.products[].status` 為 `buildable`／`buildable_reduced` → 這條線的 asset 多一筆 `a["build_ready"]=[{product, best_rows, need_rows, first_span, last_seen_ts, flat_columns}]`。
- `demo.build_reminders(overview)`：從首頁同一份 `assets_overview` 結果彙整全部提醒（「監控設定」頁與「告警待辦」頁那行連結用；不另外評分）。
- 消失條件：現役模型認得這個產品；被標 `ignored`；被標 `elsewhere` 而且目標線還在；這條線有比現役新、認得這個產品的待啟用版本；這條線被移除。撤回標記或目標線被移除 → 再出現。

**去建模（b2 批）**
1. 靜態線、套用的線：〔去建模〕→ `wiz-proc = {"mode": "new", "preset": <資料集>, "prefill": {"product": "D", "prefer": "stable", "features": F 或扣掉不變的參數, "window": W, "from_line": {"id", "created_at"}, "name_hint": "L 線（產品 D）", "area": L 的區域, "stop_gap": L 的停機門檻}}`。資料集：靜態線＝`p["dataset"]`；套用的線＝`dataset_name(report.snapshot.id, k)`（k 依宣告機台，不用 `dm-build-first` 的「第 1 個機台」）。
   - 這條線完全沒有現役模型（covered＝∅）而且資料就是 `p["dataset"]` → 改走既有的 `_build_entry`（為既有產線建模），一樣帶 `prefill.product`（§12 T22）。
2. 資料流線、**API 來源**：同上的新產線模式，另帶 `prefill.api={"spec_id": 綁定的設定, "start": s, "end": e′}`；e′＝可用連續資料開頭起最多 4×b 筆的時間。精靈第①關自動選「從 API 抓」、帶好設定與時段；人按「抓取並存成資料版本」（量測極限的確認照 P0-11 Q5），存好後接著第②關（§12 F4）。
3. 資料流線、**資料夾來源**：〔去建模〕進精靈新產線模式（帶 prefill，沒有 preset），第①關說明「請先到資料管理匯入資料夾 {folder} 裡 {s}–{e} 的檔案，再回來選那份資料版本」。原始檔已不在（滾動資料夾）→ d 批的〔把這段資料存成資料版本並去建模〕（依 Q3）；d 批還沒做時只寫說明，不放會走到死路的按鈕。
4. 精靈：第①關帶入 prefill（名稱、區域、參數、每段筆數；停機門檻帶成這條線的建議值，仍要人填修改人與理由；`_build` 建新產線時把 `area` 傳給 `create_process`）。第②關進入時用選段規格 `{"auto": "stable", "product": "D", "features": …}` 自動建議一次（§3.2.4）。
5. 建模成功（模型建立；不論之後啟不啟用）→ `demo.record_watch_after_build(registry, from_line=L, new_line=L2, model_rec, by, at)` 依 §3.2.2 第 2 點寫兩邊。建模失敗或新線被收回 → 不寫。
6. **防止誤用「更換」**（§12 F12）：產品表 D 那一列只給〔去建模（建新產線）〕。精靈在「為既有產線建模／更換」模式時，若第②關選到的正常基準段的產品不在現役模型 covered 裡，第②關顯示提醒（§3.4），不擋。

**燈號（e 批，依 Q2）**
1. 「目前在跑的產品」＝最後一列的產品與模式（來源見上表）。
2. 條件：原本算出的狀態是 `healthy`（含待確認），最後一列是穩態（或沒有模式欄），產品不在 covered 裡，covered 不是 None。
3. 結果（在 `assets_overview` 裡、算完原本燈號之後決定）：
   - 這個產品被標 `elsewhere`、目標線還在、而且目標線的現役模型認得它 → `status="watched_elsewhere"`；
   - 否則 → `status="other_product"`（目標線沒有現役模型時，小字寫「交給產線「L2」（L2 還沒有現役模型）」）。這個產品標了 `ignored`（「不用監控」）時也是 `other_product`——照實，因為沒有人在看；`running_other.ignored={by, at, reason}`，小字寫出誰、何時、為什麼標；排序與「需要處理」篩選依 §9「Q2 補充」的回答（對齊-2，現場紅隊 must）；
   - 兩者都加 `a["running_other"]={product, since_ts, covered, watched_by, prev, basis, ignored}`，`prev`＝換線前最後一段的狀態、待確認旗標、健康度、資料時間；`basis`＝`"stream"`（資料流線，「目前在跑」來自 `light.last_row`）或 `"data_end"`（靜態線、套用的線、示範線，來自資料或報告結果的最後一段），小字依它寫「目前在跑產品 D」或「資料最後一段是產品 D」；`ignored` 沒標時是 None。`a["health"]=None`、`a["pending"]=False`、`a["alarm"]=False`。
   - 原本是 `alarm` → 維持 `alarm` 紅燈，加 `running_other` 只為小字（紅燈不得被「未監控」蓋掉）。
   - `data_unavailable`、`stale`、`placeholder`（以及 R1.1.2.3 之後的「資料中斷」）→ 不變；它們優先，因為資料停了就不知道現在在跑什麼。
4. 換線前是「待確認」（單次超標）也一起改成 `other_product`（或 `watched_elsewhere`）（Rule 7 擇一，§12 F15）：待確認要等 A 的下一段才能確認，D 在跑時確認不了；小字保留這件事，而且用待確認徽章的樣子（`wb.badge("pending", text=…)`：琥珀字、開頭 ◇）寫「◇ 換線前最後一段單次超標（待確認），要等產品 A 回來才能確認」——灰階下值班找「這條線有事」靠的是 ◇，降組之後不能連它一起消失（對齊-2，現場紅隊）。有未結待辦的線照舊排在「有未結待辦」組。
5. 換線回來（最後一列又是 A）→ `running_other` 消失，回到原本燈號；P1-6 C1／C2 的「換線回來觀察中」不受影響。
6. 讀狀態的地方逐處處理（規格撰寫時對當時 HEAD 再跑一次 `git grep -n "status" HEAD -- frontend/workbench.py frontend/fleet.py frontend/demo_app.py src/health_index/deploy/demo.py` 核對，§10）：

| 位置（HEAD） | 現在 | e 批之後 |
|---|---|---|
| `demo.assets_overview`：`n_monitored`、`plant_status` | healthy＋alarm 算監控中 | 新代碼自然不算；另回 `n_other_product`（含在跑標了不用監控產品的線）、`n_watched_elsewhere` |
| `fleet.line_cards` 全廠橫幅 | 「已監控產線未觸發告警 · N 監控中／…／{n} 待建模／待啟用」 | `n_other_product` > 0 時加「／{n} 未監控（在跑其他產品）」（字取 `wb.status_text("other_product")`）；全部線都在跑其他產品時是「尚無監控中產線」 |
| `workbench.status_summary` | 四格（製程告警、未結事件、資料待確認、待建模／待啟用） | 仍是四格：「待建模／待啟用」那一格改名「未監控」（`GROUP_LABELS`），數字＝`placeholder`＋`other_product` 的條數，數字下面一行「待建模／待啟用 {n1} · 在跑其他產品 {n2}」。不加第 5 格：HEAD `workbench.css` 的 `.pg-metrics` 寫死 `repeat(4,1fr)`，窄螢幕規則也假設 4 格（`nth-child(2)`、`nth-child(n+3)`），第 5 格會單獨掉到第二行（對齊-2，現場紅隊）；`tests/test_assets_demo.py:396` 斷言的「待建模／待啟用」仍在小字裡 |
| `workbench.overview`：狀態欄、健康度欄、建議下一步、主按鈕、「需要處理」篩選（value `attention`，條件 `status != "healthy" or active_incidents`） | 照 `status` | 狀態字照狀態表，狀態框下面加 `wb.running_other_notes(a)` 的小字；健康度欄寫既有的「尚無有效分數」（`health` 是 None；換線前的分數只在小字，§8.2）；下一步見 §3.4；主按鈕同 healthy（「查看製程」）；「需要處理」含 `other_product`、不含 `watched_elsewhere`（兩者有未結待辦時照現行條件進來；在跑標了不用監控的產品時依 §9「Q2 補充」） |
| `frontend/demo_app.py` 首頁篩選選單（`home-filter`：全部製程／需要處理／製程告警／資料無法判斷／待建模／待啟用） | 沒有這一項 | 加一項「未監控（在跑其他產品）」（value `other_product`，字取 `wb.status_text`）；`overview` 本來就比對 `status == value`，判斷不必改 |
| `workbench.line_priority`、`PRIORITY_NOTE` | 6 組；不認得的代碼落在第 2 位（`else` 分支，和無法判斷同組） | 兩個新代碼都要有明確分支（漏寫會排到「無法判斷」那一組）：`other_product` 沒有未結待辦 → 「未監控」組（原「待建模」組的位置，組內 `other_product` 排在待建模／待啟用之前），有未結待辦或待辦數讀不到（`active_incidents is None`）→「有未結待辦」組；`watched_elsewhere` 比照綠燈：有未結待辦或讀不到 →「有未結待辦」組，否則 →「其餘」；在跑標了不用監控的產品時依 §9「Q2 補充」（建議比照 `watched_elsewhere`）。排序說明見 §3.4 |
| `workbench.STATUS_LABELS`／`fleet._STATUS`（R0.4.1-a 之後＝狀態表） | 5 個代碼 | 加兩列（§3.4） |
| `fleet.py` 兩處 `status in ("healthy", "alarm")`（產線頁是否畫完整趨勢與時間線） | 新代碼會被當成沒有模型 | 加上兩個新代碼（有模型，趨勢照畫，D 的時段照舊灰底） |
| `fleet._line_card`、`_realtime_view`、`_deferred_view`、`demo_app._live_result`、`line-asset`→`wb.line_tabs` | 讀狀態字典；`_line_card` 第二行在沒有分數時，除了待建模、停機門檻、過期，一律寫「（資料源不可得）」 | 照狀態表；小字見 §3.4。`_line_card` 第二行對這兩種狀態改寫 `running_other_notes` 的第一句，不得落到「（資料源不可得）」（對齊-2 我自己發現：兩者的 `health` 都是 None） |
| `fleet.next_attention_line` | alarm 或 healthy＋待確認 | 不變（新代碼不在其中；`pending` 已清掉） |

7. **D2b 線的評分範圍**（R2.1.1-a 的缺口，§1.2）：`monitor._scorer_grades` 對工作區評分者改回 `covered_of(...)`＝`[declaration.product]`。其他產品的時段改為不評分、不開待辦，與同一條線的檢查報告一致。這只改「哪些時段要評」，不是偵測器數學；`docs/design/user_choices.md` 的 Q-M1（D2b）要記一筆（§4）。→ 已由 TF-3（324026c）先做：`_scorer_grades` 對工作區評分者回 `[declaration.product]`，評分摘要加 `APPLIED_GRADES_RULE`（只對有宣告產品的套用線；回退到 r0 的快照沒有宣告，照舊），換區段寫說明；TE-10＝`tests/test_tf3_live_side.py::test_ttf3_1_*`（候選、原模型、原模型記 A、D 三種）與 `test_ttf3_2_*`（升級前已綁定），r0 由 `test_ttf3_6_*` 守。e 批改用 `buildable.covered_of` 時**沿用這兩條、不另寫**，`covered_of` 對套用的線必須排在模型的 `applicable_products` 之前（D3）。

### 3.4 畫面文字原文

用語依 UI-Q3（監控對象一律叫「產線」）與 G5a 禁止詞表（不出現 golden、campaign 等）。時數一律用既有的 `_duration_text` 寫法（小於 72 小時寫「x 小時」，否則「x 天（y 小時）」）：b2 或 a 批把它從 `frontend/demo_app.py` 移到 `frontend/workbench.py`（`demo_app` 留同名引用，行為不變；§12 T19）。

**說明文字（產線頁「這條線資料裡的產品」標題旁；首頁欄位的滑鼠提示）**
> 連續可用資料：同一個產品、穩態、取樣沒有中斷（少一筆也算中斷，和停機門檻不同）、這條線的模型用的參數都有值而且有變化的一段連續資料。建模精靈的「自動建議」只在這種資料裡找正常基準段，所以最長一次連續達到需要的長度時，自動建議一定找得到符合正常基準段規則的一段；之後建模與驗收仍可能因為其他原因失敗，會照實說原因。需要的長度＝建模最少筆數的 2 倍（建模時前後各半：前半建模、後半驗收），每段 {W} 筆、{p} 個參數時是 {b} 筆。這只是最低要求，不代表這段資料涵蓋了各種正常運轉狀況。

**首頁每條線的小字（只寫目前在跑的那個產品與已夠的提醒；§12 F6、F8）**
- 目前在跑、還不夠：「產品 {P}：最長一次連續 {a}（需要連續 {b}）」。
- 可建模：「可建模：產品 {P}〔去建模〕」；可建模（不含參數）：「可建模：產品 {P}（不含參數 {cols}）〔去建模〕」；超過 2 個時：「另有 {n} 個產品可建模，見產線頁『模型與版本』」。

**產線頁「模型與版本」分頁新增一區「這條線資料裡的產品」（a、b1 批）**
- 表頭：產品｜狀態｜說明｜動作。依「最後一次出現在資料裡」由新到舊排。
- 狀態與說明：
  - 「監控中（現役 v{n}）」
  - 「未監控」＋「最長一次連續 {a}（需要連續 {b}）；共 {n} 次、合計 {x}；最後一次出現在資料裡：{date}」（「未監控」三個字取狀態表的 `GROUP_LABELS`，同一個意思不另寫；R0.4.1 T-ST2 會擋寫死的字）
    - 每次都太短（n ≥ 2，而且每次都不到 b）時加：「每次連續生產都不到 {b}，照目前條件不會自動夠建模；可以少選參數（每少 1 個約少 {k} 筆）。」
    - 合計 ≥ b 但最長一次不到 b 時加：「連續資料常被切斷：取樣中斷 {g} 次、無效值 {i} 次、非穩態 {s} 次、換生產段 {c} 次（少一筆也算中斷）。」
    - 最長一次已夠長、但參數沒有變化、扣掉後也不夠時：「最長一次連續裡，參數 {cols} 完全沒有變化，自動建議不會用這段。」
  - 「可建模」〔去建模（建新產線）〕；「可建模（不含參數 {cols}）」〔去建模（不含 {cols}）〕
  - 「不用監控（{by}，{at}：{reason}）」〔撤回〕
  - 「由產線 {L2} 監控」；「交給產線 {L2}（{L2} 還沒有現役模型）」；「原本記錄由產線 {L2} 監控，但 {L2} 已移除」
  - 「有待啟用版本 v{n} 認得這個產品：先決定啟不啟用它（{原因}）」；或附註「這條線另有待啟用版本 v{n}（沒有記錄認得哪些產品）」
- 模型認得的產品算不出來時：「這個模型沒有記錄適用產品，無法列出哪些產品沒有模型在看。」
- 表格下方〔這些產品不用監控…〕打開表單（只在這個分頁，不在首頁與告警待辦頁）：
  - 說明：「勾選的產品不用監控：之後不再提醒 {產線} 這些產品可以建模；它們的時段照樣不評分、不開待辦。會留紀錄，可以撤回。如果這個產品其實由別條產線監控，請在下面選那條產線。」
  - 欄位：產品（多選，只列這條線不認得的產品）；由哪條產線監控（選填，下拉列其他產線）；理由（必填）。按鈕：「以 {目前使用者} 的名義標記」（沒填目前使用者時沿用 UI-G1 的提示）。
  - 撤回：「撤回『不用監控』（之後資料夠了會再提醒）」，理由必填。

**「監控設定」頁（工程工具）新增一區「可以建模的產品（{n}）」（b1 批）**
- 每列：「{產線}｜產品 {P}｜可用的連續資料：{s}–{e}（精靈會在這段裡建議正常基準段）｜最後一次出現在資料裡：{date}」〔去建模〕。
- 說明：「這些產品已經累積到夠建模的連續資料，但還沒有模型在看它。建好模型並啟用之前，這些產品的時段不評分、也不會開待辦。」

**「告警待辦」頁（b1 批；在待辦清單之前，只有一行，不算進待辦件數）**
- 「有 {n} 個產品的資料已夠建模（給工程師，不是異常）→ 監控設定」

**資料流線的說明（b2 批）**
- API 來源：〔去建模〕直接可用（見精靈文字）。
- 資料夾來源：「這條線的資料來自資料夾 {folder}。請到『資料管理』匯入 {s}–{e} 的檔案，再按〔去建模〕選那份資料版本。」
- 滾動資料夾、d 批之後：〔把這段資料存成資料版本並去建模〕；完成訊息：「已存成資料版本「{title}」（{rows} 筆，{s}–{e}）。接著在建模精靈裡確認正常基準段。」超過上限：「這段資料超過 10 萬列或 10 MB（與手動匯入同一個上限），沒有存檔；請縮短範圍。」

**建模精靈（b2 批）**
- 第①關上方：「依『可建模』提醒進來：資料已選好（{資料版本標題}），產線名稱先填「{name_hint}」、區域「{area}」，參數與每段筆數照產線「{L}」的模型（{p} 個參數、每段 {W} 筆），都可以改。」
- API 來源：「這條線的資料是自動監控從 API 收進來的：已帶入同一份 API 設定與時段 {s}–{e′}（可用連續資料的開頭起，最多 {k} 筆）。按『抓取並存成資料版本』後接著做。」
- 停機門檻衝突時（第①關既有的欄位）：「產線「{L}」用的停機門檻是 {m} 分鐘（{來源}），已先填入；請填修改人與理由。」
- 第②關：「已依『可建模』提醒，只在產品 {P} 的資料裡用『穩定優先』自動建議了正常基準段（{s}–{e}）；可以改用長度優先或自選。」
- 建模成功：「已記錄：產線「{L}」的產品 {P} 交給新產線「{L2}」；「{L2}」資料裡的產品 {covered} 由「{L}」監控，兩邊都不會再互相提醒。啟用「{L2}」的模型之前，產品 {P} 仍算未監控。」
- 新模型認得的不是 {P}：「這次建的模型認得的是產品 {X}（正常基準段裡的產品），不是 {P}；產線「{L}」仍會提醒 {P}。」
- 更換模式的提醒：「注意：這段正常基準段是產品 {X}，但這條線的現役模型只認得 {covered}。建好並啟用後會取代現役模型，{covered} 就沒有模型在看。要同時監控，請到『模型與版本』分頁的產品表按〔去建模（建新產線）〕。」

**燈號（e 批，依 Q2 (a)）**
- 狀態表兩列（圖示、色調、形狀族、字已和 R0.4.1 對齊，見 §3.1(3) 的定案段；R0.4.1 的 T-ST2／T-ST4／T-ST5／T-ST6 檢查）：`other_product`＝「↹ 未監控（在跑其他產品）」，琥珀；`watched_elsewhere`＝「＠ 由其他產線監控」，中性灰。字固定、不帶名稱：狀態框不換行，名稱放進去會凸出 230px 的產線卡（R0.4.1 §3.2「主狀態的字固定」；對齊-2）。
- 小字（`wb.running_other_notes(a)`：首頁狀態欄與產線卡放在狀態框下面，產線頁上方摘要放在「最後一段：…」之後；產線卡第二行用它的第一句）：
  - other_product 第一句：資料流線（`basis="stream"`）「目前在跑產品 {P}（資料時間 {t}）」；靜態線、套用的線（`basis="data_end"`）「資料最後一段是產品 {P}（資料時間 {t}）」。接著「這條線的模型只認得 {covered}；產品 {P} 的時段不評分、不開待辦。」
  - 換線前的結果（other_product）：「換線前（產品 {prev_product}）最後一段：{prev_label}，健康度 {hi}（資料時間 {t}）。」`{prev_label}` 用 `wb.status_text`（只有字、不帶圖示），免得琥珀列裡出現綠色 ●、又像健康。
  - 換線前是待確認（兩種狀態都加）：`wb.badge("pending", text="換線前最後一段單次超標（待確認），要等產品 {prev_product} 回來才能確認")`，畫出來是琥珀字「◇ 換線前最後一段單次超標（待確認），要等產品 A 回來才能確認」。
  - 標了不用監控（other_product）：「產品 {P} 已標不用監控（{by}，{at}：{reason}）」。
  - 交給的線還沒有現役模型（other_product）：「交給產線「{L2}」（{L2} 還沒有現役模型）」；交給的線已移除：「原本記錄由產線「{L2}」監控，但 {L2} 已移除」。
  - watched_elsewhere：「產品 {P} 由「{L2}」監控；這條線此刻不評分。」（產線名用「」框起來：照提醒建模的預設名「L 線（產品 D）」本身有括號，寫成「產品 D 由「L 線（產品 D）」監控」才讀得順。）
- 換線前是紅燈：「之後換成產品 {P}（這條線的模型不認得，未監控）；紅燈是換線前的持續告警，仍需確認。」
- 健康度欄：兩種狀態都寫既有的「尚無有效分數」（`health` 是 None，HEAD `workbench.overview` 的寫法），**不放換線前的分數**。理由：§8.2 禁止把換線前的健康度當成現在的分數；現場紅隊實測對齊-1 的「—（換線前 A：0.920）」在 784px、1000px 寬的表裡都折成兩行，第二行只剩「0.920）」，看起來就是一個健康的分數（對齊-2）。換線前的分數只寫在上面的小字。
- 建議下一步：other_product＝「看這條線資料裡的產品；需要時替產品 {P} 建模」；watched_elsewhere＝「產品 {P} 的狀態請看產線「{L2}」」。
- 首頁計數格：「待建模／待啟用」那一格改名「未監控」（`GROUP_LABELS`），數字＝待建模／待啟用＋在跑其他產品的條數，數字下面一行「待建模／待啟用 {n1} · 在跑其他產品 {n2}」；仍是 4 格（§3.3「燈號」第 6 點）。
- 全廠橫幅：`n_other_product` > 0 時加「／{n} 未監控（在跑其他產品）」。
- 首頁篩選選單：加「未監控（在跑其他產品）」；「需要處理」含 other_product、不含 watched_elsewhere（§3.3「燈號」第 6 點）。
- 排序說明（R0.4.1-a 之後用狀態表的字組句）：「排序：需要確認 → 無法判斷 → 待確認 → 有未結待辦 → 未監控（在跑其他產品、待建模）→ 其餘；同類先看沒人接的，再看嚴重度與件數」。下面那行圖例（R0.4.1-a 的 `status_legend()`）自動多「↹ 未監控（在跑其他產品）　＠ 由其他產線監控」。

### 3.5 舊資料相容

| 資料 | 改變 | 舊資料怎麼辦 |
|---|---|---|
| `registry.json` 製程紀錄 | 加選填 `product_watch` | 沒有＝空；`registry_problem` 不檢查多出的鍵，舊程式照讀（舊程式看不到標記，也沒有提醒） |
| `catalog.sqlite3` 的 `monitor_lines.body` | 加 `buildable_carry`、`buildable_covered`；`light` 加 `last_row` | 沒有＝下一輪從頭掃一次（第一次升級的成本見 §7）；不建新表。舊程式不讀新鍵，資料流線燈號回到舊行為（沿用換線前燈號） |
| 選段規格 | 新增 `{"auto", "product", "features"}` 這種 dict | 只存在瀏覽器分頁記憶體（`golden-spec`）；R2.2.4 若保存精靈狀態要一起保存（§4） |
| 首頁狀態代碼 | 新增 `other_product`、`watched_elsewhere` | 只在顯示時算、不寫檔；舊的代碼不變 |
| `models/*.joblib`、`policy.json`、`incidents.json` | 不變 | — |
| D2b 線的評分範圍 | 其他產品的時段改為不評分 | 已開的待辦不動；改版後的新時段才照新範圍（與「換模型重評」的既有規則相同：只影響之後評的段） |
| d 批：`source_records`、資料版本 | 加 kind='export'；匯出的是一般資料版本 | 舊程式 `_records` 依 kind 讀，不認得的 kind 不讀；`snapshot_defaults` 新增的 `source` 鍵，舊程式不讀 |

### 3.6 稽核

- 「不用監控」「由哪條產線監控」「撤回」「照提醒建模後自動記錄」：產線登錄的稽核（`product_watch_set`／`product_watch_clear`，誰、何時、理由、產品、狀態、來源 manual／build_flow），兩條線各自一筆。
- 「可建模」何時達到：`reached_ts` 是**資料時間**，由資料決定、可重算；不另記牆鐘時間；畫面顯示「最後一次出現在資料裡」，`reached_ts` 只寫進 `monitor.log`。
- 自動監控：某產品第一次達到時，在 `monitor.log` 寫一行「產線 {L}：產品 {P} 的連續可用資料已夠建模（資料時間 {reached}）」（carry 的 `logged` 清單避免每輪重寫）。
- d 批匯出：`source_records` kind='export'（誰、何時、理由、範圍、資料版本 id）；資料版本本身有 sha256。

---

## 4. 與 P1 剩餘批次、P2、其他 P3 項目的關係（不重複）

| 重疊的事 | 負責 | 本設計怎麼做 |
|---|---|---|
| 精靈「重選與下一步」、`create_snapshot` 加表頭（UI-G4，進行中） | **UI-G4** | b2 改精靈入口與第①②關、d 用 `create_snapshot`：都排在 G4 commit 之後，動工前重讀 G4 改過的地方 |
| 精靈關掉後接著做（**GAP-R2.2.4**） | R2.2.4 | 它保存精靈狀態時，連同 `prefill`（產品、參數、來源產線、API 時段）與 dict 選段規格一起保存；兩批都改 `_on_dataset`、`_golden_preview`、`_auto_golden`。**b2 排在 R2.2.4 設計定稿之後**，誰先 commit，另一批動工前重讀 HEAD |
| 狀態表、色碼集中（**GAP-R0.4.1**） | **R0.4.1-a** | **R0.4.1-a 先做**；e 批在它的狀態表加 `other_product`（「↹ 未監控（在跑其他產品）」，琥珀）、`watched_elsewhere`（「＠ 由其他產線監控」，灰）兩列與 `GROUP_LABELS`（組名「未監控」）、`UNMONITORED`，排序說明、計數格、橫幅、篩選選項都用表的字組句，並改它的 T-ST5 情境、操作手冊狀態表加兩列（R0.4.1 §3.2 擴充規則、§3.8）。原本寫的「要同步改 GAP-R0.4.1 第 220 行」：**已對齊**（主代理 2026-10-14）——R2.1.1 有兩種：沒有現役模型（`placeholder` □ 待建模，累積進度寫在小字）、有模型但在跑它不認得的產品（兩個新主狀態）；兩份設計放同一段逐字相同的定案（本檔 §3.1(3)、R0.4.1 §3.2；不一致時以 R0.4.1 為準）；同日對齊-2 依獨立複審修訂（§12「對齊-2」） |
| 資料中斷記成事件（**GAP-R1.1.2.3**） | R1.1.2.3 | 它也改 `_collect_only_line`、`_finish_stream`、`monitor_lines.body`（`source.outage`），刪掉 `_finish_stream` 以資料時間判斷的提醒，並讓 `stream_asset` 在中斷時回 `data_unavailable`。燈號先後：中斷（無法判斷）優先於 `other_product`。R1.1.2.3-a 與本設計 a 批誰先 commit，另一批動工前重讀 HEAD 的 `monitor.py` |
| 檢查報告看單一時段的參數排行（UI-G4b） | G4b | 不重疊（原 c 批已取消） |
| 資料流線寫回歸段原因、首頁「換線回來觀察中」（P1-6 B、C2） | **P1-6 B、C2** | 都改 `monitor._finish_stream`／`stream_asset`／首頁。e、a 排在 C2 之後；「換線回來」由 C1／C2 負責，e 只管「在跑模型不認得的產品」 |
| 用語、禁止詞、「產線」（UI-G5a、G5b） | **G5a／G5b** | 新字串照 §3.4；建議 e、a、b 都排在 G5b 之後；若提早做，新字串要列進 G5a 的盤點 |
| 待辦的集中定義、逾期（N11 缺口批） | **N11** | 「可建模」是**系統提醒**，不在待辦資料檔、不會逾期；N11-a 的「單一定義處」要把它列為一種、寫明「不認領、不逾期、不算誤報」 |
| R2.1.1「待辦」的詮釋 | **P3-10-a** | 在 P3-10 §3.3 加 C11：「可建模」以系統提醒滿足 R2.1.1 的「待辦」，理由見本檔 §3.1(2)；證據帳 `note_zh` 引用（主代理改 P3-10） |
| 主管數字、種類表 `KIND_ZH`（P2-K1、K2） | **P2-K1** | 提醒不在待辦資料檔，不影響任何主管數字 |
| 通知內容（P2-N1）、寄信（P3-3） | P2-N1、P3-3 | 不做；P3-3 設計時可以考慮要不要寄「可建模」 |
| G1 的基準進模型、新化驗方法累積中（P2-G2、R3.1.3） | P2-G2 | 不重疊（本設計只看製程參數 X；自家資料線沒有化驗值，U8） |
| 批次結果進首頁（P2-B5） | P2-B5 | 同一個首頁卡片加不同小字，依 commit 先後合併 |
| 建模樣本不足拒建（R2.2.1，「①？」待核實） | R2.2.1 | 「需要 b」一律呼叫 `buildable.need_rows` → `minimum_rows`；R2.2.1 若改了建模最少量，`digest` 會變、從頭重算，提醒跟著變 |
| 基準段代表性、同質性（R2.2.2） | R2.2.2 | 本設計不宣稱代表性（畫面寫明「只是最低要求」） |
| 標籤來源、生產段序號（R1.1.3.1） | R1.1.3.1 | 「一段」在生產段（`campaign_id`）改變時斷開；R1.1.3.1 若改了生產段欄位，`clean_runs` 與本設計同時跟著變（共用判定） |
| 首頁燈號背景先算（P3-7-b） | P3-7 | P3-7-b 若快取 `assets_overview` 的結果，新欄位一起被快取；但 `summary` 依登錄現讀（§3.2.3），快取要在登錄改變時失效 |
| 型別關卡轉綠（P3-9-2） | P3-9 | 在 P3-9-2 之後做的批次，新程式不得有型別錯誤 |
| R2.1.1-a、-b、-d、-e 與證據帳 | **P3-10** | 見 §1.2；本設計的測試是 R2.1.1-c 的證據（§6.6） |
| 「累積達標量」的待定數值 | **P3-10-a**（§3.7）、P3-6 | Q1 選 (a)：P3-10 §3.7 那一列改登為「已定（依系統規則）」並引用您的回覆；選 (c)：登為「暫定」，P3-6 重校 |
| 真實產線的資料怎麼來 | **待提供事實 B(1)** | 決定 d 批要不要做（Q3） |
| **文件同步**（§12 T17） | 主代理 | 使用者回答 Q1～Q3 之後：`decisions_log.md` 記裁決；`docs/design/user_choices.md` 新增 GAP-R2.1.1-Q1～Q3，並改 P0-9-Q2 的「在哪裡看得到」與排序說明（e 批）、Q-M1 的 D2b 註記（評分範圍改為宣告產品）、Q2-真實產線（套用的線也會顯示未監控）；P3-10 §3.7「累積達標量」那一列、§3.3 C11；GAP-R0.4.1 第 220 行（之後：主代理 2026-10-14 已對齊，不必再改）；e 批 commit 時另改操作手冊第 03 節狀態表（加兩列，原文在 R0.4.1 §3.8）。e 批的規格要求 commit 時一起改這些文件 |

---

## 5. 實作批次

每批照 `batch_protocol.md`（先寫測試、紅→綠、只跑受影響的測試、commit 前全套一次、型別淨新增 0、變異、≥2 視角獨立複審）。批次規格（`specs/`）由動工前的人對著當時 HEAD 寫。建議順序：**R0.4.1-a →（Q2 有答案後）e → a → b1 → b2 →（依 Q3、B(1)）d**。e 是這份設計最重要的安全價值（沒人在看時不能亮綠燈），而且只需要「模型認得哪些產品」和「最後一列」，所以排第一（§12 F9）。Q2 選 (b) 時沒有 e，共用小函式移到 a 批。

### P3-10-G-R2.1.1-e　在跑模型不認得的產品時，燈號不是綠燈（依 Q2）
- 範圍：`buildable.covered_of`、`buildable.last_row`；`demo.assets_overview` 決定 `other_product`／`watched_elsewhere` 與 `running_other`、`n_other_product`、`n_watched_elsewhere`；`demo._score_current` 回傳最後一列（自己接住例外，算不出來只少這個欄位、燈號照舊）；`monitor._finish_stream`／`_stream_blocked` 寫 `light.last_row`；套用的線讀 `result.segments[-1]`；`monitor._scorer_grades` 的 D2b 分支；§3.3「燈號」第 6 點表格的每一處；狀態表兩列（↹、＠、`GROUP_LABELS`、`UNMONITORED`，§3.1(3)）與 `wb.line_state` 的兩個分支；`wb.running_other_notes`（小字，含產線卡第二行）；計數格改名「未監控」、首頁篩選選單加一項；操作手冊狀態表加兩列，手冊「四項摘要」那一步的格名改成畫面上的字。
- 改動檔案：新 `src/health_index/deploy/buildable.py`（只有 `covered_of`、`last_row`）；`src/health_index/deploy/demo.py`、`monitor.py`；`frontend/workbench.py`、`frontend/fleet.py`、`frontend/demo_app.py`；R0.4.1-a 的狀態表檔（`src/health_index/deploy/status_table.py`）；`docs/operator_manual.html`。
- 驗收測試：TE-1～TE-14（§6.1）；R0.4.1 的 T-ST4（自動涵蓋新列，含寬度上限與「↹、＠ 不出現在狀態表以外」）、T-ST5 (2)（情境加這兩種線，改既有那一條）、T-ST2（比對字自動加）、T-ST6（新 class）；既有測試改期望值見 §6.5。
- 依賴：Q2 回答 (a) 或 (c)，以及「Q2 補充」的回答；R0.4.1-a、P1-6 C2 已 commit；與 R1.1.2.3-a 協調先後。若 R0.4.1-c 已落地，兩個新代碼經 `status_table.no_score()` 設定（不直接寫狀態字串），並把 `"other_product"`、`"watched_elsewhere"` 加進 R0.4.1 T-ST10 的清單（對齊-2，技術紅隊）。
- 行為驗證（第二位檢查者，自己的資料夾、port、PID）：用畫面函式＋假資料畫出兩種新狀態的首頁列、產線卡、分頁列，產品名 12 字以上（例如「ABS-121 高光澤 白色」）、監控線用照提醒建模的預設名（「L 線（產品 D）」）：狀態框不凸出產線卡、分頁列沒被撐寬、小字正常換行；截圖轉灰階：↹、＠ 和 ×（時間線圖例）、●、○、□ 並排看得出不同；黑白列印預覽一次（對齊-2，兩位紅隊）。
- 文件：commit 時一起改 §4「文件同步」那一列的文件。

### P3-10-G-R2.1.1-a　累積進度：計算與顯示
- 範圍：`buildable.need_rows`、`scan`、`summary`；`clean_runs` 的斷點判定抽成共用小函式（對外行為不變）；自動監控三條資料流路徑增量掃描並寫 carry（`_write_line` 不改）；`assets_overview` 對靜態自家資料線與套用的線計算並記憶、顯示時呼叫 `summary`；首頁小字（目前在跑的產品的進度）；產線頁「這條線資料裡的產品」表（不含按鈕）；`_duration_text` 移到 `workbench`。
- 改動檔案：`buildable.py`；`src/health_index/deploy/workspace_datasets.py`（`clean_runs` 內部）；`monitor.py`；`demo.py`；`frontend/workbench.py`（新 `buildable_notes`、`product_table`、`duration_text`）；`frontend/fleet.py` 或 `frontend/demo_app.py`（「模型與版本」分頁掛表）。
- 驗收測試：TB-1～TB-11（§6.2）。
- 依賴：e（或 Q2 (b) 時自己建共用小函式）；建議在 P1-6 C2、UI-G5b 之後；與 R1.1.2.3-a 協調先後。

### P3-10-G-R2.1.1-b1　「可建模」提醒顯示、「不用監控」與「由哪條產線監控」
- 範圍：`a["build_ready"]`、`demo.build_reminders`；首頁那條線的提醒小字；產線頁產品表的狀態、〔不用監控〕表單（多選、選填產線）、〔撤回〕；「監控設定」頁「可以建模的產品」區；「告警待辦」頁一行連結；`AssetStore.set_product_watch`／`clear_product_watch`；`line_priority` 在「待建模」組內把有提醒的線排前（改既有 T-H 測試的期望值）。〔去建模〕按鈕先不放（b2 才有）。
- 改動檔案：`src/health_index/deploy/assets.py`、`demo.py`、`buildable.py`；`frontend/workbench.py`、`frontend/demo_app.py`（設定頁、待辦頁）、`frontend/fleet.py`。
- 驗收測試：TR-1～TR-6（§6.3）。
- 依賴：a 批。

### P3-10-G-R2.1.1-b2　去建模（精靈預填、限定產品與參數的自動建議、建模後兩邊記錄）
- 範圍：選段規格 dict（§3.2.4）、`auto_golden(product=)`；〔去建模〕三種來源（§3.3）；精靈 `prefill`（名稱、區域、參數、每段筆數、停機門檻建議值、API 設定與時段）；`demo.record_watch_after_build`；更換模式的誤用提醒；covered＝∅ 走 `_build_entry`。
- 改動檔案：`src/health_index/deploy/demo.py`、`workspace_datasets.py`、`assets.py`；`frontend/demo_app.py`（`_enter_wizard`、`_wiz_bind`、`_on_dataset`、`_golden_preview`、`_auto_golden`、`_build` 成功出口）、`frontend/workbench.py`、`frontend/fleet.py`。
- 驗收測試：TR-7～TR-14（§6.4）。
- 依賴：b1；UI-G4 已 commit；GAP-R2.2.4 設計定稿（同一塊精靈程式）。

### P3-10-G-R2.1.1-d　滾動資料夾：收進來的資料存成資料版本並去建模（依 Q3、B(1)）
- 範圍：`SourceCatalog.export_snapshot`、kind='export' 紀錄、`snapshot_defaults` 的 `source`；資料夾來源而且原始檔已不在時，提醒的按鈕改為〔把這段資料存成資料版本並去建模〕；資料來源卡綁新線時預設原資料來源設定。
- 改動檔案：`src/health_index/deploy/ingest.py`；`frontend/demo_app.py`（按鈕與精靈入口）、`frontend/data_sources.py`（預設來源）。
- 驗收測試：TD-1～TD-5（§6.4）。
- 依賴：b2；UI-G4 已 commit；**B(1) 確認真實產線有滾動資料夾**。

（初稿的 c 批已取消，§2.2、§12 F16。）

---

## 6. 測試計畫（只測新增或改變的行為）

重複檢查（`git grep … HEAD -- tests`）：`clean_runs`、`minimum_rows`、`model_grades_of`、`_scorer_grades`（除了 D2b 端到端測試）、`last_row_info`、`product_watch`、「可建模」「未監控」都沒有既有測試；`auto_golden` 有 T-W9 與兩條「參數不變」測試（守「不限定產品」的原行為，本設計不重寫，只新增限定產品的分支）；`collect_only`／`no_active_model` 有 M24（守灰燈與「只收資料」字樣，本設計只新增進度欄位）；`line_priority` 有 G3 的 T-H 系列：**新的排序組直接改 `tests/test_ui_priority_shell_g3.py::test_t_h1_home_order_follows_the_priority_rules`（期望順序加新組）與 `test_t_h1c_home_explains_the_order_and_why_each_row_is_there`（排序說明全文），寫 WHY，不另寫平行的一條**（batch_protocol §1；§12 T21）。

### 6.1 e 批（`tests/test_other_product_light_r211.py`）

| 編號 | 情境與斷言 | WHY（壞掉時使用者會看到什麼） | 變異目標 |
|---|---|---|---|
| TE-1 | 靜態自家資料線：A 一直健康，最後一段資料換成穩態的 D → `assets_overview` 的 `status=="other_product"`、`running_other.basis=="data_end"`；首頁狀態欄是「↹ 未監控（在跑其他產品）」、小字有「資料最後一段是產品 D」；健康度欄是「尚無有效分數」、**不含任何數字**；換線前 A 的分數只出現在小字，而且小字裡沒有 ●；產線卡第二行不是「（資料源不可得）」；首頁、產線卡、分頁列、產線頁上方都**沒有**「未觸發告警」 | 失明不能看起來像健康（R2.1.1-c「而不是綠燈」）；換線前的分數不能被讀成現在的分數（§8.2）；產線卡不能叫人去查資料來源 | 拿掉 `running_other` 判斷；任一處沒照狀態表；健康度欄放回換線前的分數；換線前狀態用帶圖示的字；產線卡第二行落回預設 → 紅 |
| TE-2 | A 的最後一段是持續告警，之後換 D → 仍是 `alarm` 紅燈，小字寫換線後在跑 D | 不能用「未監控」把紅燈藏掉 | 紅燈也改 → 紅 |
| TE-3 | 最後一列是換線過渡或維修（非穩態）→ 狀態不變 | 只處理「穩態、產品不同」；非生產狀態另案 | 不看模式 → 紅 |
| TE-4 | covered＝None → 狀態不變 | 不知道就不亂說 | 把 None 當空集合 → 紅 |
| TE-5 | 資料流線（M24 的建法加現役模型）收兩輪，第二輪最後一列是 D → `light.last_row` 有 D、`running_other.basis=="stream"`、小字是「目前在跑產品 D」；首頁、產線頁上方（`_live_result`）、分頁列三處與靜態線同樣的狀態框 | 三處一致（P0-9 精神）；資料流線講「在跑」、靜態線講「資料最後一段」，不混用 | 資料流沒寫 `last_row`、`basis` 寫錯 → 紅 |
| TE-6 | A 回來（最後一列是 A）→ 回到原本燈號；P1-6 的「換線回來觀察中」照常 | 不干擾換線回來判定 | 回來後仍是 other_product → 紅 |
| TE-7 | 計數與篩選：一條在跑 D、一條健康 A、一條待建模 → `n_monitored==1`、`n_other_product==1`；計數格仍是 4 格，「未監控」格值為 2、下面一行「待建模／待啟用 1 · 在跑其他產品 1」；全廠橫幅含「1 未監控（在跑其他產品）」；「需要處理」篩選含在跑 D 的線；篩選選單有「未監控（在跑其他產品）」，選了只剩那一條；只剩在跑其他產品的線時橫幅不是「已監控產線未觸發告警」 | 沒在看的線不能被算進「監控中、沒事」（技術紅隊指出的漏網處）；計數格不能多一格把版面擠亂 | 計數照舊、篩選漏掉、多加第 5 格 → 紅 |
| TE-8 | `watched_elsewhere`：L 在跑 D、D 標 `elsewhere(L2)`、L2 現役模型認得 D → 狀態 `watched_elsewhere`、狀態框「＠ 由其他產線監控」、小字「產品 D 由「L2」監控」；不算進 `n_other_product`、不在「需要處理」、沒有未結待辦時排在「其餘」；**L 有未結待辦（或待辦數讀不到）時排在「有未結待辦」組、而且在「需要處理」裡**；L2 被移除 → 回到 `other_product` 並寫「已移除」；L2 沒有現役模型 → `other_product`，小字「交給產線「L2」（L2 還沒有現役模型）」 | 有人在看的不能寫成沒人看（避免灰燈疲乏）；沒人在看的也不能寫成有人在看（Rule 12）；換線前留下的未結待辦不能被藏到最後（對齊-2，技術紅隊） | 不看目標線是否存在、不看它有沒有現役；有待辦也排到最後 → 紅 |
| TE-9 | 套用的線：報告宣告產品 A、結果最後一段是穩態 D（`different_product`）→ `other_product`，covered＝{A}，小字是「資料最後一段是產品 D」 | 真實產線最可能走的路也不能沿用綠燈（使用者 Q2-真實產線） | 套用的線不判斷 → 紅 |
| TE-10 | D2b：套用＋綁來源的線，資料流裡 D 的時段 → `not_applicable`、不評分、不開待辦；A 的時段照常評分 | 不得跨產品借用參照（R2.1.1-a） | `_scorer_grades` 仍回 None → 紅→ 已由 TF-3（324026c）先做：`_scorer_grades` 對工作區評分者回 `[declaration.product]`，評分摘要加 `APPLIED_GRADES_RULE`（只對有宣告產品的套用線；回退到 r0 的快照沒有宣告，照舊），換區段寫說明；TE-10＝`tests/test_tf3_live_side.py::test_ttf3_1_*`（候選、原模型、原模型記 A、D 三種）與 `test_ttf3_2_*`（升級前已綁定），r0 由 `test_ttf3_6_*` 守。e 批改用 `buildable.covered_of` 時**沿用這兩條、不另寫**，`covered_of` 對套用的線必須排在模型的 `applicable_products` 之前（D3）。 |
| TE-11 | 優先順序：自動監控過期（`stale`）或評分失敗（`data_unavailable`）時，最後一列是 D 也不顯示 other_product | 資料停了就不知道現在在跑什麼 | 先判 other_product → 紅 |
| TE-12 | 換線前是待確認、之後換 D → `other_product`，小字有「換線前最後一段單次超標（待確認），要等產品 A 回來才能確認」，而且這句是待確認徽章的樣子（開頭 ◇、琥珀色調，`wb.badge("pending", text=…)`）；有未結待辦的線仍排在「有未結待辦」組 | 待確認的資訊不能因改狀態而消失；灰階下找「這條線有事」靠的是 ◇（§3.3 第 4 點；對齊-2 現場紅隊） | 拿掉小字、拿掉 ◇ 或改成灰字 → 紅 |
| TE-13 | 在跑標了「不用監控」的產品：L 在跑 B、B 標 `ignored` → 仍是 `other_product`、琥珀「↹ 未監控（在跑其他產品）」，小字有「產品 B 已標不用監控（{by}，{at}：{reason}）」；算進計數格「未監控」；排序組與「需要處理」篩選照 §9「Q2 補充」的回答（選 (a) 時：沒有未結待辦就排「其餘」、不在「需要處理」；有未結待辦照舊在前） | 照實不藏（真的沒有人在看）；也不讓已經有人決定過的事一直佔前排，免得值班學到「琥珀不用理」（對齊-2，現場紅隊 must） | 標了就改成綠燈或灰燈；小字不寫誰標的；照 (a) 卻仍排在前面 → 紅 |
| TE-14 | 排序分支：`other_product` 的 `active_incidents` 是 None → 「有未結待辦」組；是 0 → 「未監控」組，而且排在同組的待建模／待啟用之前；兩個新代碼都不會落到「無法判斷」那一組 | 讀不到不當成 0（G3 慣例）；HEAD `line_priority` 對不認得的代碼排第 2 位，漏寫分支會排錯（對齊-2，技術紅隊） | 把 None 當 0；拿掉新分支 → 紅 |

排序（「未監控」組的位置、兩個新代碼的分支）與排序說明：改既有 T-H1、T-H1c 的期望值（見上），TE-14 只補「讀不到待辦數」與組內順序，不另寫平行的排序測試。

### 6.2 a 批（`tests/test_buildable_r211.py`）

| 編號 | 情境與斷言 | WHY | 變異目標 |
|---|---|---|---|
| TB-1 | 同一份資料（含換產品、換生產段、非穩態、缺一筆、無效值、參數不變段），一次 `scan` 與隨機切成 1～20 塊依序 `scan` 的 carry 與 `summary` 完全相同（固定 3 個種子＋切在段界的情況），含 `breaks`、`runs`、`last_seen_ts` | 自動監控每輪只看新資料；增量算錯，進度會忽大忽小、「可建模」時有時無 | 拿掉 tail 接續、tail 的最大最小值不帶過去 → 紅 |
| TB-2 | 每個產品：狀態為 buildable ⇔ `auto_golden(name, "stable", features=F, product=P)` 不拋例外，建議段全部是 P 的列、落在 `first_span` 內；狀態為 buildable_reduced ⇒ `auto_golden(features=F−flat, product=P)` 不拋例外 | 系統說「可建模」精靈卻說「沒有夠長的乾淨資料」＝死路 | 改成用總筆數、拿掉 `_varies`、拿掉產品限定、F 用全部參數 → 紅 |
| TB-3 | 斷點逐項：產品、生產段、機台不同；非穩態；時間差 ≠ 取樣間隔；F 裡任一參數 NaN → 斷開；**F 以外的欄位 NaN 不斷開**；沒有 `mode` 欄照樣計算；每種斷點計入對的 `breaks` 類別，換產品不計 | 與精靈同一個「一段」；人要看得出被什麼切斷（Rule 12） | 拿掉任一斷點條件、原因記錯類 → 紅 |
| TB-4 | 最長一次連續 ≥ b 但參數 X 全段不變：F 有 3 個以上參數且扣掉 X 後夠長 → `buildable_reduced`、`flat_columns==["X"]`；只剩 1 個參數或扣掉後不夠 → `accumulating`，說明寫出 X | 有參數不變時不能卡死、也不能不講原因 | 不列參數名、不給扣掉後的提醒 → 紅 |
| TB-5 | `need_rows(22)==440`、`need_rows(10)==360`、`need_rows(50)==1000`、`need_rows(22, config=Config(min_samples_per_dim=20))==880`；改 config 後 `digest` 不同 → 從頭掃、`first.reached_ts` 重算 | 「需要多少」只有一個定義處，改建模規則時舊的「夠了」不能留著 | 寫死 48 小時或 360、digest 不含 need → 紅 |
| TB-6 | 自家資料靜態線，模型用 F（不含一直不動的欄位 Z），資料含 D：產品表有 D、沒有 A；Z 不影響 D 是否可建模；首頁只寫目前在跑的產品；示範資料線（tep）沒有 `buildable` | 只有沒人看的產品才列；備用儀表不能讓提醒永遠不出現 | F 用全部參數、把 covered 也列入、對示範線計算 → 紅 |
| TB-7 | 資料流線兩輪收資料：第二輪只讀新列（打樁 `StreamSource.frame` 記錄呼叫範圍），結果等於整條一次掃描；收資料失敗的一輪、`_stream_blocked` 的一輪也照樣掃描並保留；解除綁定後（static body）網頁不再顯示進度；carry 的資料流代號 ≠ 目前的 → 不顯示 | 失敗輪不能把進度清掉；換綁或解綁後不能顯示舊資料流的進度 | 每輪從 0 讀、blocked 不掃、不比資料流代號 → 紅 |
| TB-8 | covered＝None → 不列產品層級的未監控；比現役新的待啟用版本認得 D → 只有 D 是 `pending_version`，B 照常；待啟用版本沒有 provenance → 全部照常、加註；比現役舊的待啟用版本 → 不影響 | 不知道就不亂說；不能讓一個永遠不能啟用的版本把所有提醒蓋住 | 整條線一起蓋、把 None 當空集合 → 紅 |
| TB-9 | 套用的線：covered＝{宣告產品}；進度用報告的資料版本、宣告機台、`feature_map` 對到的資料欄；另一個機台的資料不算 | 真實產線的路徑也要有進度 | 用第 1 個機台、用模型欄名去讀資料 → 紅 |
| TB-10 | 文字：「最長一次連續 a（需要連續 b）；共 n 次、合計 x」；每次都不到 b 時有「照目前條件不會自動夠建模」；合計 ≥ b 但最長不夠時寫出最常見的斷開原因與次數；時數用 `duration_text`（7.3 小時；4.6 天（110 小時）） | 不能讓人以為「累積中」終究會到（死路要講出來） | 寫「已累積」、不寫斷開原因 → 紅 |
| TB-11 | 靜態線與套用的線的記憶：同一個 (DATA_DIR, 快照, 機台, digest) 第二次不重算；換 DATA_DIR 不會拿到別份結果 | 首頁每次刷新不能重算整份資料；測試換資料夾不能串 | 鍵少 DATA_DIR → 紅 |

### 6.3 b1 批（`tests/test_build_reminder_r211.py`）

| 編號 | 情境與斷言 | WHY | 變異目標 |
|---|---|---|---|
| TR-1 | 資料流 D 的連續資料從 b−1 筆變成 b 筆（且參數都有變化）的那一輪起，`build_ready` 出現 D，`monitor.log` 有一行、`reached_ts`＝第 b 筆的資料時間；前一輪沒有；下一輪不重寫 log | 「主動提醒」要在剛好夠的時候出現，不早不晚 | `>=` 改 `>`、不記 logged → 紅 |
| TR-2 | 消失條件逐項：現役模型認得 D；標 `ignored`；標 `elsewhere`（目標線在）；有較新、認得 D 的待啟用版本；產線移除 → 提醒消失。**不跑自動監控**，按「不用監控」後提醒立刻消失；撤回或目標線被移除 → 再出現 | 不能留下過期的提醒，也不能標了就永遠消失；網頁要用當下的登錄 | 漏任一條件、讀存好的 summary → 紅 |
| TR-3 | `set_product_watch` 一次給 B、C：一次存檔、兩筆稽核；沒有姓名或理由、`elsewhere` 指向不存在或自己的線 → ValueError、登錄不變；舊 registry（沒有 `product_watch`）照讀、照提醒 | 人的決定要能追溯；舊資料不能壞 | 不檢查理由、不寫稽核、只寫一筆 → 紅 |
| TR-4 | 提醒不在 `incidents.json`；`active_incidents`、`active_open`、待辦頁件數、`IncidentStore.stats` 與有沒有提醒無關 | 提醒不是異常；不能讓待辦數與主管數字變多 | 把提醒算進件數 → 紅 |
| TR-5 | 位置：首頁那條線有提醒小字；「模型與版本」分頁產品表有〔不用監控〕〔撤回〕；「監控設定」頁有完整清單；「告警待辦」頁只有一行連結、件數標題不含提醒；首頁與「告警待辦」頁**沒有**〔不用監控〕按鈕 | 提醒要被看到，又不能混成異常，也不能讓值班順手把它關掉（現場紅隊） | 在待辦頁放整塊或放〔不用監控〕→ 紅 |
| TR-6 | 表單：選了「由哪條產線監控」→ 寫 `elsewhere(那條線)`；沒選 → `ignored`；產品多選只列這條線不認得的產品 | D 有人在監控時，「不用監控」的語意不對 | 一律寫 ignored → 紅 |

排序（待建模組內有提醒的線排前）：改既有 T-H1 的期望值，不另寫。

### 6.4 b2 批（併入 `tests/test_build_reminder_r211.py`）與 d 批（`tests/test_stream_export_r211.py`）

| 編號 | 情境與斷言 | WHY | 變異目標 |
|---|---|---|---|
| TR-7 | 資料裡 A（與 B）的乾淨段比 D 早出現：從提醒〔去建模〕→ 精靈建好的模型 `provenance.applicable_products == ["D"]`、`training_rows` 全部是 D 的列；第②關預覽、`own_data_block`、`build_model_for_process` 三處解析的選段一致 | 「為 D 建模」實際卻拿 A 的資料建，是技術紅隊抓到的最嚴重問題 | `golden_arg_from_spec` 不傳 product、規格存成字串 → 紅 |
| TR-8 | 選段規格：`same` 比對 product 與 features（換了參數要重算）；「重新自動挑段」後 product 還在；示範資料遇到 dict 規格 → 白話 ValueError；舊的 `"auto"` 字串行為不變 | 中途任一步弄丟產品就會退回「最早一段」 | 拿掉比對、按鈕不帶 wiz-proc → 紅 |
| TR-9 | 建模成功 → L：`product_watch["D"]=elsewhere(L2)`；L2：`product_watch["A"]=elsewhere(L)`、L 的 `ignored` B 照抄；L2 啟用後**沒有** A 的提醒，L2 在跑 A 時是 `watched_elsewhere`、不算未監控；建模失敗（新線被收回）→ 兩邊都不寫；新模型認得的不是 D → L 不記 D、畫面講明 | 不能建好了還互相提醒（循環）；也不能失敗了卻記成「已有人監控」 | 只寫一邊、失敗出口也寫、不看 applicable_products → 紅 |
| TR-10 | 預填：新產線的區域＝L 的區域；停機門檻欄帶 L 的值、修改人與理由仍空白必填；參數與每段筆數照 L 的模型；covered＝∅ 而資料是 `p["dataset"]` → `wiz-proc.mode=="build"` | 新線不能落在「未分區」，也不能每次都卡在停機門檻衝突 | 不傳 area、自動寫入門檻 → 紅 |
| TR-11 | 資料流線、API 來源：〔去建模〕→ `wiz-source=="api"`、`wiz-api-spec`＝綁定的設定、起訖＝可用連續資料開頭起最多 4×b 筆；資料夾來源：說明含資料夾路徑與時段，沒有預選資料版本 | 用現成的 API 抓取，不叫人去原系統匯出（現場紅隊） | 帶錯設定、時段超過 4×b → 紅 |
| TR-12 | 套用的線：〔去建模〕的 `preset`＝`dataset_name(快照, k)`，k 依宣告機台（不是第 1 個） | 多機台資料不能建錯機台 | 用第 1 個機台 → 紅 |
| TR-13 | 更換模式：第②關選段產品不在現役 covered → 顯示「會取代現役模型」提醒；在 covered 內 → 不顯示 | 防止把只認得 A 的現役模型換掉（現場紅隊） | 不顯示 → 紅 |
| TR-14 | 產品表 D 那一列的按鈕只有〔去建模（建新產線）〕，進精靈是 `mode=="new"` | 同上 | 走 build-cta → 紅 |
| TD-1 | 匯出一段資料流：新資料版本的每一列時間（UTC）、產品、模式、生產段、機台、各參數數值與資料流**逐位相同**（含無效值位置） | 用匯出資料建的模型必須等於資料流上真正發生的事 | 用 `%.6g` 寫數值、時區寫錯 → 紅 |
| TD-2 | 匯出的資料版本上 `auto_golden(product=D, features=F)` 找到的段落在 `first_span` 內 | 提醒與精靈一致（延續 TB-2） | — |
| TD-3 | 超過 10 MB（22 個參數、約 2.3 萬列時先碰到）或 10 萬列 → 拒絕、不存檔、訊息請人縮短；預設範圍（最多 4×b 筆）不會碰到上限 | 與 `pull_history` 同一個做法，不能無聲截斷 | 只檢查列數、自動截斷 → 紅 |
| TD-4 | 新線綁資料來源時預設原來那份資料來源設定（不是匯出表格的欄位） | 用匯出欄位讀原始檔會讀錯（死路） | 用匯出欄位 → 紅 |
| TD-5 | 匯出紀錄有誰、何時、理由、範圍、資料版本 id；沒有理由 → 拒絕 | 稽核 | — |

### 6.5 既有測試（e 批可能要改期望值；實作時跑全套確認，每條寫 WHY）

依 `docs/design/user_choices.md` P0-9-Q2 列的燈號相關測試：`tests/test_demo.py`（燈號三條）、`tests/test_workbench_ui.py`、`tests/test_fleet.py`、`tests/test_line_page_l1.py`、`tests/test_line_page_l2.py`（`STATUS_LABELS`；R0.4.1-a 會先改成狀態表）、`tests/test_ui_priority_shell_g3.py`（T-H1、T-H1c）、`tests/test_reentry_home.py`、`tests/test_assets_demo.py`（首頁說明含「待建模」組名）；另外 `tests/test_monitor_stream.py::test_d2b_applied_line_with_a_source_scores_new_data_with_the_workspace_model`（TF-3 實跑：資料流只有宣告的產品，期望值不需改）（D2b 評分範圍，夾具若有其他產品會受影響）與斷言 `light` 欄位完整相等的監控測試（`light` 多了 `last_row`）。只有夾具最後一列是模型不認得的產品、比對排序說明全文、或比對 `light` 全部欄位的測試會受影響；探針顯示示範資料預設情況不受影響（§7）。

### 6.6 給 P3-10 證據帳的對應

- R2.1.1-c「新產品顯示未監控（已累積 a/b）」：TB-6、TB-7、TB-9、TB-10。原文的「已累積 a/b」對應畫面的「最長一次連續 a（需要連續 b）」：a 是最長一次連續，因為精靈只接受連續一段（§3.1(1)）；這個對應寫進證據帳 `note_zh`。
- 「而不是綠燈」：TE-1、TE-2、TE-7、TE-9（e 批之後才成立；Q2 選 (b) 時這半句過不了，要登記例外）。
- 「達標時出現可建模待辦」：TR-1、TR-5，詮釋見 P3-10 §3.3 C11（§4）。
- 「48 h 為待裁定值」：依 Q1 的回答由 P3-10-a 改登（§4）。
- R2.1.1-a 在 D2b 線上的缺口：TE-10。
- 證據範圍（P3-10 §3.8.1 `scope`）：`product`（與資料無關的產品功能）。

---

## 7. 成本（Rule 6）

量測環境：本機、HEAD 複本。初稿 `scratchpad\p3gap\R2.1.1\scripts\probe1.py`；修訂時重跑，輸出 `probe1_out_rev_body.json`；匯出每列位元組 `bytes_per_row_rev.txt`。紅隊另以 `scratchpad\p3gap\rt_R211_tech\scripts\probe_rt.py`、`probe_cost.py` 獨立重量。

| 項目 | 量到的 | 說明 |
|---|---|---|
| 建模最少需要（2×最少列數，每段 60 筆） | 參數 ≤18：360 筆；20：400；22：440；30：600；50：1,000 | `workspace_datasets.minimum_rows`（重跑相同） |
| 換算時數（22 個參數，440 筆） | 每分鐘一筆 7.3 小時；每 15 分鐘 4.6 天（110 小時）；每小時 18.3 天（440 小時） | 計算 |
| 一段判定＋每個參數有變化，43,200×22 | 0.015＋0.004 秒（紅隊 0.016＋0.004） | `clean_runs`＋`_varies` |
| 同上，259,200×22（每分鐘一筆約半年） | 0.088＋0.023 秒（紅隊相同） | 同上 |
| 讀整條資料流，43,200×22（資料流檔 12 MB） | 0.15 秒 | `StreamSource.frame()` |
| 讀整條資料流，259,200×22（75 MB） | 0.95 秒（初稿 0.97、紅隊 1.02） | 只在第一次（或 digest 改變）時從頭掃 |
| 讀最後一列（e 批） | 0.0007 秒 | `last_row_info()` |
| 示範資料最後一列的產品 | tep 1,800 列、tep_tp 4,200 列、synthetic 1,500 列都以 A 結尾、基準段 A；uci_gas_drift 以 gas5 結尾、基準段含 gas1～gas6；ccpp、steel 只有一個產品 A（重跑；紅隊另確認 tep、tep_tp 用穩定優先與長度優先時訓練列都只有 A） | e 批不改示範線預設燈號 |
| 匯出表格每列位元組（22 個參數、`%.17g`） | 約 457 位元組；10 MB 約 22,966 列（紅隊 456） | d 批上限先碰到 10 MB |

- **線上路徑**（自動監控每輪）：增量，只讀新收的列，成本與新列數成正比（每輪通常是幾到幾百列，毫秒級，未個別量測）。**第一次**升級後每條資料流從頭掃一次：半年長約 1.1 秒／條，一年（推估約 52 萬列）約 2 秒／條；每輪預算是監控間隔的一半（預設 2.5 分鐘），10 條線也在預算內。
- **網頁**：靜態自家資料線與套用的線，每份（資料版本、機台、digest）算一次（上限 10 萬列，推估 < 0.05 秒，加上本來就會發生的資料讀取；套用的線第一次要多讀一次那份資料版本，受 `workspace_datasets._CACHE` 只留 4 份影響，多條套用線第一次首頁會較慢，NOT VERIFIED）；記住之後首頁每次只剩 `summary`（純計算、毫秒級）。e 批的最後一列：靜態線用已載入的資料、資料流線讀線狀態、套用的線讀報告結果，都不多讀資料。
- **精靈預選**：沿用既有「自動建議」，畫面寫「通常約 15 秒」（`workbench.py` 計算中鎖定表，出處 14.7 秒，示範資料）；限定產品後只在一段裡找，自家資料上的實際秒數 **NOT VERIFIED**。
- **d 批匯出**：10 MB 以內的表格轉檔＋匯入解析，未量測（NOT VERIFIED）；與手動匯入一份 10 MB 檔同級。
- 程式規模（估計，修訂後）：e 約 +270 行（deploy 150、frontend 120）＋測試 350，另改既有測試期望值數處；a 約 +300＋測試 400；b1 約 +200＋測試 250；b2 約 +250＋測試 350；d 約 +150＋測試 150。

---

## 8. 風險與禁止事項

### 8.1 風險

1. **增量計算邊界算錯**（段跨兩輪、剛好在斷點切開）：TB-1 用隨機切塊對照一次掃完；變異拿掉 tail 接續必紅。
2. **提醒與精靈不一致**：TB-2、TR-7 把兩者綁在同一條件、同一組參數、同一個產品；`clean_runs` 斷點判定抽成共用函式，不准各寫一份。資料流線走 API 抓取時，抓回的資料版本與資料流的列是否逐列相同 **NOT VERIFIED**（兩條轉換路徑不同）；不同時精靈會照實說找不到，不會建錯產品。
3. **「取樣不中斷」很嚴格**：相鄰時間差與取樣間隔差超過 1e-6 秒就斷開（沿用自動建議）。真實資料若時間戳有抖動或常掉一筆，最長一次連續永遠很短。畫面會寫出斷開原因與次數（TB-10），不會只停在「累積中」；真實資料是否落在整齊的時間格上 **NOT VERIFIED**（P3-6／P3-8 現場確認）。
4. **提醒太多**：輪流生產的牌號多時，每個不打算監控的都要標一次（可一次多選，Q2 (a) 的代價）；提醒只在工程師的頁面與首頁那條線的一行小字，不佔值班的待辦頁。
5. **燈號語意變更**（e 批）：首頁多兩種狀態，排序與計數改變；換線期間琥珀燈會變多。用 Q2 讓您決定；紅燈一律保留；有人在看的產品用中性灰，避免「灰燈不用理」。
6. **同一塊程式多批同時改**：UI-G4（精靈、`create_snapshot`）、GAP-R2.2.4（精靈的 `_on_dataset`、`_golden_preview`、`_auto_golden`、`wiz-proc`）、GAP-R1.1.2.3（`_collect_only_line`、`_finish_stream`、`stream_asset`）、GAP-R0.4.1（狀態字、`PRIORITY_NOTE`）、P1-6 B／C2（自動監控、首頁）、G5（字串）、P2-B5（首頁卡片）。§4、§5 已排先後；動工前重讀 HEAD。
7. **同一條實體產線變成多張卡片**：每替一個產品建模，首頁就多一張同一條實體產線的卡片（「L 線」「L 線（產品 D）」），輪流顯示「由產線…監控」。這是「一條產線一個現役模型」骨架下最小的做法；產品階層 R0.1.3（限期）才能合併成一張。
8. **同一個資料來源收兩份**：新產線 L2 要即時監控，得綁同一個資料來源；`_bind` 會建一條新的資料流，同一份資料被兩條線各收一份，API 請求量與儲存空間加倍（揭露；P3-6／P3-8 評估規模時一併考慮）。
9. **資料流換綁**（新的資料流）時，舊資料流尾端沒斷的那一段不接續，進度可能變短（揭露）。
10. **「由產線 L2 監控」的有效性**：只看 L2 是否存在、有沒有現役模型、模型認不認得這個產品；L2 的模型若一直不能啟用，L 會一直寫「交給產線 L2（還沒有現役模型）」並算未監控——這是照實的狀態，不是死路（L2 的啟用區會講不能啟用的原因）。

### 8.2 禁止事項

- 不得把「可建模」寫進 `incidents.json`／`IncidentStore`，不得算進待辦件數或主管數字。
- 不得改 `src/health_index/detectors/`、`health.py`、`adapters/dataframe.py:_auto_select_golden`；`clean_runs` 對外行為不得改變（只能把內部判定抽出共用）；舊的 `"auto"`／`"auto_long"` 選段規格行為不得改變。
- 不得用固定時數當「需要多少」（除非您在 Q1 選 (c)），不得在程式裡出現 48 小時。
- 不得在網頁端重讀整條資料流（M22）；資料流線的進度只讀自動監控存的 carry，`summary` 在網頁用當下的登錄重算。
- 不得自動推論「某產品由另一條線監控」；只記錄人的標記與「照提醒建模成功」這個流程動作。
- 不得改 `monitor._write_line`（不在共用寫入函式裡藏副作用）。
- 不得在 Q2 有答案之前改燈號（e 批）；改了之後紅燈不得被「未監控」蓋掉；不得把在跑其他產品的線算進「監控中」或顯示換線前的健康度當成現在的分數。
- 不得改封存的檢查報告。
- 量測與測試不得碰使用者資料（`data/workspace/`、`data/models/`、`%TEMP%\health_index_demo_models`、`C:\Users\Asus\.health_index`）；會 import `frontend.demo_app` 的腳本先設 `HEALTH_INDEX_*` 並 assert；伺服器用指定 port、只停自己的 PID。

---

## 9. 需要使用者決定的事（白話）

**已裁決（2026-10-14）：Q1～Q3 已在 `pending_decisions.md` E 節照建議回答（`decisions_log.md`「使用者裁決（2026-10-14，P3-10 缺口功能第一波設計的 12 題）」）；「Q2 補充」照建議 (a)「要」——標了「不用監控」的產品在跑時，沒有未結待辦就排到後面、不進「需要處理」，有未結待辦照舊排前面（見 `decisions_log.md`「使用者裁決（2026-10-14，第三波設計 15 題）」）。** 以下保留原文。

偵測器的數學（`detectors/`、`health.py`）**不需要動**，所以沒有這一類的問題。

### Q1　資料累積到多少，才提醒「可以建模了」？

清單只寫了一個示意值「48 小時」，沒有依據；您在 P3-10 Q4 照建議把這種數值歸到「等真實資料再校正」。但這個數字其實可以不用另外發明：

- **(a)（建議）跟建模精靈的最低要求一樣，由系統自動算。** 精靈「自動建議正常基準段」本來就要求一段夠長、乾淨、連續的資料（建模最少筆數的 2 倍，因為前半建模、後半驗收）。參數照這條線現在的模型用的那一組。每段 60 筆、22 個參數時是 440 筆：每分鐘一筆約 7.3 小時、每 15 分鐘一筆約 4.6 天、每小時一筆約 18 天；參數越多要越多（超過 18 個參數後，每多 1 個約多 20 筆）。
  - 理由：系統說「可以建模」時，自動建議一定找得到一段符合規則的資料，不會白跑一趟；改每段筆數、參數或建模規則時自動跟著變；不用等真實資料校正，上線驗收這一小項可以直接驗。
  - 代價：提醒會比較早。用最低量建出來的模型，誤報的 95% 上限比較寬（畫面照常顯示）；連續製程常見的「資料前後相關」情況下，加強檢查多半不會開（要再多約 6～8 倍的資料）。提醒只是說「可以建了」，不是「建了就很好」，建模與驗收仍可能因為其他原因不過，畫面會寫明。
- (b) 等到「加強檢查也能打開」的量（每段 60 筆時約 2,880 筆：每分鐘一筆約 48 小時、每 15 分鐘約 30 天、每小時約 120 天）。
  - 代價：提醒晚很多；每小時一筆的產線要等好幾個月才會被提醒；資料前後不相關的產線其實早就能開加強檢查。
- (c) 固定時數（例如清單的 48 小時），放進「判斷規則設定」可以改，但仍至少要 (a) 的最低要求。
  - 代價：數字沒有依據；多一項設定要維護；每小時一筆的線 48 小時只有 48 筆，實際上還是要等到 (a) 的量；上線驗收這一項會標「暫定」，等真實資料校正。

### Q2　已經在監控的產線，改跑模型不認得的產品時，要怎麼顯示？要不要提醒建模？

現在的情況：產線 L 的模型只認得 A。L 改跑新產品 D 時，D 的資料不評分（正確），但首頁**還亮著 A 最後一次的綠燈**，看起來像健康，其實此刻沒有人在看。資料管理「套用」上首頁的真實產線也一樣。

- **(a)（建議）燈號不再沿用換線前的綠燈，改成琥珀色「↹ 未監控（在跑其他產品）」，下一行小字寫在跑哪個產品；換線前若是紅燈，紅燈保留並加註。產線頁列出 D 的累積進度，夠了提醒「可建模」；不想監控的產品勾選後按「這些產品不用監控」（填姓名與理由、留紀錄、可撤回）就不再提醒。** 照提醒建的模型會成為一條**新產線**（例如「L 線（產品 D）」），因為系統一條產線只有一個現役模型；系統會在兩條線上記好「哪個產品由哪條線監控」，那時首頁寫灰色「＠ 由其他產線監控」，下一行「產品 D 由「L 線（產品 D）」監控」，不算未監控。
  - 理由：「沒有在看」絕對不能長得像「健康」（清單 R2.1.1、R0.4.1 的核心）；新產品（新配方）通常正是您想知道的。
  - 代價（您在畫面上看得到的）：首頁多兩種狀態（琥珀「↹ 未監控（在跑其他產品）」、灰色「＠ 由其他產線監控」），首頁排序與上方計數會變（「待建模／待啟用」那一格改叫「未監控」，把兩種一起算），換線期間琥珀燈變多；**標了「不用監控」的產品在跑時，琥珀燈仍在**（照實：沒有人在看），只是不再提醒建模——要不要排到後面見下面的「Q2 補充」；每替一個產品建模，首頁就多一張同一條實體產線的卡片，要即時監控時同一份資料會被收兩份；一條線有幾個不打算監控的牌號，就要標記幾個（可以一次勾選多個）。
- (b) 只加一行小字「目前在跑 D（未監控）」，燈號照舊；其他產品不提醒。
  - 代價：沒有在看的時候仍是綠燈；上線驗收 R2.1.1 這一小項過不了，要登記例外。
- (c) 燈號改成琥珀色並顯示進度，但只對「完全沒有模型」的產線提醒建模。
  - 代價：照現在的流程，自家資料產線建立時就有模型，所以**實際上幾乎不會出現提醒**；這一小項的「累積夠了出現待辦」要用您的裁決改寫上線標準。

### Q2 補充　標了「不用監控」的產品在跑時，這條線要排在哪裡？（Q2 選 (a) 或 (c) 才需要回答）

這種線的燈號照實是琥珀「↹ 未監控（在跑其他產品）」（真的沒有人在看），下一行小字寫「產品 B 已標不用監控（王小明，11/02：B 是試產）」；上方計數格「未監控」也照樣算它。要問的只有排序和「需要處理」篩選：

- **(a)（建議）排到後面**：比照「＠ 由其他產線監控」——沒有未結待辦時排在最後一組「其餘」，也不出現在「需要處理」篩選；有未結待辦時照舊排在前面。
  - 理由：這是有人留了紀錄、決定過的事。平常就輪流生產 B、C 的線，如果一直排在最前面、一直出現在「需要處理」，值班會學到「琥珀不用理」，連同一個顏色的「◇ 待確認」和真的沒人在看的線也一起被看淡。
  - 代價：這條線在跑 B 的時候排在後面，要看計數格或用篩選選單的「未監控（在跑其他產品）」才會注意到。
- (b) 和其他「在跑其他產品」的線一樣排在前面、出現在「需要處理」。
  - 代價：輪流生產的線大部分時間排在最前面、亮琥珀，容易讓人習慣忽略琥珀。

### Q3　只保留最近幾天的資料夾來源，要不要能把自動監控收到的資料直接存成資料版本來建模？

先說明修訂後的情況：您 2026-10-08 說過「之後很可能是**走 API 要資訊、定期監聽某些線別的資料**」。API 來源的產線，建模精靈本來就能用同一份 API 設定把那段時間抓下來建模，不用新功能；資料夾來源的產線，原始檔多半還在資料夾裡，匯入就能建模。只剩一種情況沒有路：資料夾**只保留最近幾天**（舊檔會被刪掉），等到提醒出現時，那段原始檔可能已經不在了。這件事取決於還在等的事實：**真實產線的資料怎麼來**（待提供事實 B(1)）。

- **(a)（建議）等 B(1) 確定真的有這種滾動資料夾再做（d 批）。** 理由：如果真實產線走 API 或每月匯入檔案，這批用不到。代價：在那之前，遇到滾動資料夾的產線，「可建模」提醒只會說明要到原系統另外匯出那段資料、到資料管理匯入後再建模（多兩步：匯出、匯入）；如果原系統也只保留幾天，就要在資料還在時盡快處理。
- (b) 現在就做。代價：多 1 批（程式加測試約 300 行）；如果真實產線沒有滾動資料夾，這批就用不到。

### 不用您決定、但先讓您知道的兩件事

- **「可建模」做成系統提醒，不放進待辦清單。** 清單原文寫「出現『可建模』待辦」。如果真的開成待辦，要替它編一個健康度與主因，還會拉低「誤報比例」這類主管數字，所以做成提醒：不用認領、不會逾期、不算件數。我會請主代理在上線驗收的對照表記下這個詮釋，免得之後被照字面判不通過。您若希望它出現在待辦清單裡，告訴我即可。
- **資料管理套用、又綁了即時資料的產線，改成只評宣告的那個產品。** 現在這種線會用 A 的候選模型去評其他產品的資料，可能開出誤報待辦；同一條線的檢查報告本來就只評宣告的產品。修正後兩邊一致，也符合清單「不得跨產品借用參照」。已開的待辦不動。

---

## 10. 不確定處（NOT VERIFIED）

| 項目 | 為什麼不確定 | 查證方法 |
|---|---|---|
| 真實產線的資料怎麼來（即時 API、資料夾、每月匯入；資料夾是否滾動） | 待提供事實 B(1) | 使用者／P3-8 |
| 匯出用的欄位對應（UTC 時間欄、空格當無效值）能被 `create_snapshot` 接受 | 沒讀完 `data_workspace.py:create_snapshot` 的對應規格；UI-G4 正在改它 | d 批規格動工前在 G4 commit 後的 HEAD 查；不接受就改成照 `pull_history` 的做法另寫欄位對應 |
| 數值寫成表格再匯入能逐位還原 | 未實作 | TD-1 |
| API 抓回的資料版本與資料流的列逐列相同 | `pull_history` 與資料流收資料是兩條轉換路徑 | b2 批用模擬 API 服務實測；不同時寫進 devlog，畫面照實說 |
| 精靈預填的 callback 鏈（`_wiz_bind` 寫 `wiz-source`、新 callback 寫 `wiz-api-spec`／起訖、`_on_dataset` 寫參數與每段筆數） | 只讀了函式與元件 id；UI-G4、R2.2.4 都會改這一帶 | b2 規格對當時 HEAD 寫 |
| 讀 `status` 的地方是否就是 §3.3 表格那些 | 修訂時以 `git grep` 找到約 20 處；之後的批次可能新增 | e 批規格動工時對 HEAD 再 grep 一次，逐處列進規格 |
| 既有監控測試是否斷言 `light` 欄位完整相等 | 未逐條查 | e 批跑受影響測試時確認，改期望值寫 WHY |
| 狀態表兩個新列的圖示在現場電腦上看得清楚、印得出來，值班第一次看就懂 | 對齊-1 只用字型檔的字元表查過有字形；同日對齊-2 兩位紅隊與我都在瀏覽器實際畫過、轉灰階、量過寬度（證據路徑見 GAP-R0.4.1 §3.2「圖示怎麼選的」），結果把 ※ 換成 ＠、狀態字改成固定。已查證：13px 灰階下 ↹、＠ 和其他圖示（含圖例的 ×）分得開、加 U+FE0F 不變彩色、狀態框不超出產線卡、↹ 不在 cp950（所以圖示只畫在畫面上）。仍未驗證：工廠電腦的字型、瀏覽器、印表機；＠ 在黑白列印下會不會糊成圓圈；值班看不看得懂 ↹、＠（靠首頁圖例與小字） | e 批行為驗證（§5 e）；UI-W 走查、P3-8 現場 |
| 限定產品後的自動建議在自家資料上要幾秒 | 只有示範資料的 14.7 秒出處 | b2 實測寫 devlog |
| 多條套用線第一次載入首頁的時間 | 每條要讀一次資料版本；`_CACHE` 只留 4 份 | a 批實測；太慢就交 P3-7-b 背景先算 |
| 真實資料的時間戳是否落在整齊的取樣格上 | 「一段」要求時間差＝取樣間隔（1e-6 秒內） | P3-6／P3-8 用真實資料看最長一次連續與斷開原因 |
| 「加強檢查要再多約 6～8 倍資料」 | 由 D1 規則（m ≥ 8、前後各半）推算；實際還看資料前後相不相關、精靈最後選的段長 | 不影響本設計；只是 Q1 的說明 |
| 一年長資料流第一次掃描約 2 秒 | 由半年實測線性外推 | a 批實測 |
| 修訂後的設計整體 | 只經過初稿那一輪紅隊；修訂新增的承載性結論沒有獨立複審（「未監控」長相的定案段除外：對齊-2 已經兩位獨立紅隊複審，但對齊-2 的修訂本身未再複審） | 主代理派第二輪獨立檢查者（§0 頂端狀態列） |

---

## 11. 文獻（只引 `docs/literature_crossref.md`）

- 本設計是畫面狀態、提醒與資料計數，**不提出新的偵測方法**，也不宣稱文獻背書。
- 專案精神來源 AVM（Cheng, Huang, Kao 2012，*IEEE T-ASE* 9(1)；對照檔第 13 行，書目 VERIFIED）只作為背景；對照檔**沒有**記載「新產品要累積多少資料才能建模」或「沒有模型時的狀態顯示」→ **NOT FOUND**。
- 「建模最少樣本＝每個參數 10 筆」（`config.min_samples_per_dim`，程式註解出處為「紅隊 H5」）、「建模最少列數 max(3W, 10p, 30)」、「前後各半」：對照檔查不到 → **NOT FOUND**（屬專案既有規則，本設計只沿用、不另外宣稱）。
- 警報管理標準（ISA-18.2 等）與「未監控狀態」可能相關，但對照檔沒有登錄 → **NOT FOUND**，不引用。

---

## 12. 紅隊意見處理表

紅隊：T＝技術正確與相容（APPROVE_WITH_CHANGES），F＝現場落地與簡單性（APPROVE_WITH_CHANGES）。編號依意見順序。「查證」欄是我自己對 HEAD 的確認（`git show HEAD:…`、`git grep … HEAD`）；兩邊衝突時擇一寫理由（Rule 7）。

| # | 嚴重度 | 意見（摘要） | 查證 | 處理 | 改在哪裡 |
|---|---|---|---|---|---|
| T1 | must | 自動模式只存字串 `"auto"`，`own_data_block`、`build_model_for_process` 各自重解析成「最早一段」，建出的可能是 A 的模型；TR-5 只驗第②關 | 屬實：`_golden_preview` 的 `spec = mode`；`golden_arg_from_spec` 只傳 window；`auto_golden` 取最早一段 | 採納：產品（與參數）跟著選段規格走；`same` 比對 product；按鈕不弄丟 product；新測試驗 `applicable_products==["D"]`、訓練列全是 D；`elsewhere` 只替新模型實際認得的產品記錄 | §3.2.4、§3.3 去建模、§3.2.2、TR-7、TR-8、TR-9 |
| T2 | must | 新線看同一份資料，A 會被列成可建模，可以無限循環 | 屬實（新線 dataset＝原線的 `p["dataset"]`） | 採納：同一個流程動作也寫新線的 `product_watch`；e 批遇到 elsewhere 顯示「由產線 L 監控」、不算未監控 | §3.1(4)、§3.2.2、§3.3 燈號、TR-9、TE-8 |
| T3 | must | e 批只換字，很多地方直接讀 status；`status_summary` 根本沒有「未觸發告警」格 | 屬實：`n_monitored`、`plant_status`、`fleet._STATUS`、`next_attention_line`、「需要注意」篩選、健康度欄、`next_steps` 都讀 status；`status_summary` 只有四格 | 採納並擇一：改用**新的狀態代碼**（fail-safe，§3.1(3)），逐處列表；TE-7 改測橫幅、計數、篩選、健康度欄；規模重估 | §3.1(3)、§3.3 燈號第 6 點、TE-1、TE-7、§7 |
| T4 | must | 套用的線（Q2 裁決的真實路徑）同樣沿用綠燈；「套用的模型沒有記錄適用產品」不對 | 屬實：`ReplayWorkspace.asset` 取 `points[-1]`；報告有 `declaration.product`／`machine` | 採納 (a)：納入 a、e 批 | §3.1(5)、§3.3 表、TE-9、TB-9、§2.2 |
| T5 | must | 和 GAP-R0.4.1 對「未監控」長相說法不同 | 屬實：R0.4.1 第 220 行寫「做成 placeholder 的變體」，VARIANTS 沿用主狀態圖示色調 | 採納並擇一：沒有模型＝placeholder（照 R0.4.1）；有模型在跑別的產品＝狀態表兩個新列；R0.4.1-a 先做；R0.4.1 第 220 行交主代理同步（2026-10-14 已同步，見本表「對齊-1」） | §3.1(3)、§4、§5 |
| T6 | should | 待啟用版本整條線蓋住提醒，前提「要載入模型檔」不成立 | 屬實：`record_build(provenance=…)` 存在登錄 | 採納：只蓋待啟用版本認得的產品。**與 F3 衝突**（讀不到 provenance 時：T 說整條蓋、F 說照常提醒加註）→ 擇 F：沒有刪除待啟用版本的按鈕，整條蓋住就是死路；照常提醒最壞只是多建一次，看得到 | §3.2.1 summary、TB-8 |
| T7 | should | summary 存在 body，按「不用監控」要等下一輪才消失 | 屬實（網頁只讀存好的線狀態） | 採納：body 只存 carry，顯示時用當下登錄重算 | §3.1(2)、§3.2.3、TR-2 |
| T8 | should | 在共用的 `_write_line` 帶舊值是隱藏副作用；`_stream_blocked` 也該掃 | 屬實 | 採納：`_write_line` 不改；三條資料流路徑各自掃；比對資料流代號 | §3.2.3、§8.2、TB-7 |
| T9 | should | digest 沒含 b，改建模最少量時 `first`／`reached_ts` 不重算 | 屬實 | 採納：digest 含 need；`need_rows` 加 config 參數 | §3.2.1、TB-5 |
| T10 | should | 「建議的正常時段」其實是整段可用資料；TB-2 與 TD-2 矛盾；「一定找得到可以建模的一段」語氣過強 | 屬實（`auto_golden` 在長段裡再挑；模組說明寫「不保證一定建得成」） | 採納：改寫成「可用的連續資料…精靈會在這段裡建議」；TD-2 改「落在內」；說明改成只保證自動建議找得到 | §0、§2.1、§3.4、TB-2、TD-2、Q1 |
| T11 | should | 少一筆就斷開，人看不出原因 | 屬實（1e-6 秒） | 採納（與 F7 合併）：carry 記斷開原因次數，畫面寫出 | §3.2.1、§3.4、TB-3、TB-10 |
| T12 | should | 一個不動的參數讓所有產品永遠不提醒；精靈自動建議本來就不看參數子集 | 屬實（`golden_arg_from_spec` 不傳 features） | 採納（與 F5 合併）：F 用這條線現役模型的參數，並放進選段規格；舊字串規格不改（Rule 3） | §3.1(1)、§3.2.4、TB-6、TR-8 |
| T13 | should | 記成「由別條線監控」後，那條線被刪掉或模型一直沒啟用，原線不再提醒、畫面仍寫「由 L2 監控」 | 屬實（初稿消失條件只處理原線被移除） | 採納：elsewhere 只在目標線（代號＋建立時間）還在時算數；被移除 → 提醒恢復並寫明；目標線沒有現役模型 → 寫「交給產線 L2（還沒有現役模型）」、e 批算未監控 | §3.2.1 summary、§3.3 燈號第 3 點、TE-8、TR-2 |
| T14 | should | 「B 的資料呼叫 A 的參照被拒」在 D2b 線不成立 | 屬實：工作區評分者 `_scorer_grades` 回 None | 採納兩項：§1.2 改「部分」；e 批順帶修正（同一個 covered 函式），user_choices Q-M1 記一筆 | §1.2、§3.3 燈號第 7 點、TE-10、§4 |
| T15 | should | 10 萬列碰不到，先碰到 10 MB；`pull_history` 是拒絕不是截斷 | 屬實：我實測約 457 位元組／列、10 MB 約 2.3 萬列；`pull_history` 拋 `too_large` | 採納並擇一：沿用 `pull_history`「超過就拒絕並說明」；預設範圍最多 4×b 筆 | §3.2.5、TD-3、§7 |
| T16 | should | 衝突表漏了 GAP-R1.1.2.3 與 GAP-R0.4.1 | 屬實：R1.1.2.3 改 `_collect_only_line`、`_finish_stream`、`stream_asset`；R0.4.1 改 `PRIORITY_NOTE` | 採納：列入並排先後；中斷優先於 other_product | §4、§8.1-6、TE-11 |
| T17 | should | 沒列出回答後要同步哪些文件 | 屬實（README §0.3-7） | 採納 | §4 最後一列、§5 e 批 |
| T18 | should | 「待辦」與「提醒」的詮釋要現在登記 | 合理 | 採納：§3.1(2) 寫明，§9 末告知使用者，P3-10 §3.3 加 C11（主代理） | §3.1(2)、§4、§9 末、§6.6 |
| T19 | nit | 時數寫法另訂一套，違反 Rule 11 | 屬實：`demo_app._duration_text` 已有 | 採納：移到 workbench 共用 | §3.4、TB-10 |
| T20 | nit | 記憶的鍵少 DATA_DIR、沒加鎖 | 屬實（`_CACHE` 前例） | 採納 | §3.2.3、TB-11 |
| T21 | nit | TR-8／TE-7 與 T-H 重複；TB-5 無法直接測 | 屬實 | 採納：改既有 T-H1、T-H1c；`need_rows` 加 config | §6 開頭、§6.1、§6.3、TB-5 |
| T22 | nit | covered＝∅ 時另開新線不自然；新線沒有區域、沒帶停機門檻 | 屬實：`create_process` 有 area 但 `_build` 沒傳 | 採納 | §3.3 去建模第 1、4 點、TR-10 |
| T23 | nit | c 批的機台對應與 elsewhere 寫在哪條線 | 屬實（`dm-build-first` 用第 1 個機台） | 部分採納：c 批取消（見 F16），機台對應規則改用在套用線的〔去建模〕 | §3.3、TR-12 |
| T24 | nit | 新線綁同一個來源會收兩份 | 屬實（`_bind` 用 `uuid4`） | 採納：揭露 | §8.1-8、Q2 代價 |
| T25 | nit | carry 會隨 `monitor.status()` 進 dcc.Store 送到瀏覽器 | **部分不成立**：`a["monitor_line"]` 在伺服器端渲染成畫面，`line-asset` Store 只放 `{pid, status, pending}`；而且 T7 要網頁讀 carry | 不採：理由同左；carry 只多幾十個數字，解析成本可忽略（Rule 2、Rule 3 不改 `status()`） | — |
| T26 | nit | 探針輸出沒存檔 | 屬實 | 採納：重跑並存檔，§7 引用路徑，也引用紅隊的探針 | 檔頭量測列、§7 |
| F1 | must | 新線反向循環、兩張卡輪流灰燈、靜態線永遠灰燈 | 屬實（同 T2） | 採納：雙向記錄（含照抄 ignored）；elsewhere 中性灰、不算未監控；Q2 寫明每個產品多一張卡 | §3.1(4)、§3.2.2、TE-8、TR-9、§9 Q2 |
| F2 | must | 部署指南寫真實產線走「套用」，卻被排除 | 屬實：`deploy_guide.md` §2.4d；`score_snapshot` 的 `different_product` | 採納（同 T4） | 同 T4 |
| F3 | must | 待啟用版本常被 D2 擋下、沒有刪除按鈕，整條蓋住是死路 | 屬實：`delete_model` 前端沒有呼叫者；部署指南也寫按鈕尚未提供 | 採納（衝突擇一見 T6） | §3.2.1、TB-8 |
| F4 | must | 精靈第①關已有「從 API 抓一段」，不必另做匯出、Q3 代價寫少了、沒引用 D3 原話 | 屬實：`_wiz_api_box`、`_wiz_api_pull` → `pull_history` | 採納：API 來源走既有路；資料夾來源說明；d 批縮小為滾動資料夾；Q3 改寫並引用 D3 | §0、§1.3、§3.3 去建模、§5 d、§9 Q3、TR-11 |
| F5 | must | 全部參數算 need 與「有變化」，SP／備用 tag 讓提醒永不出現；不變參數旁沒有按鈕 | 屬實（同 T12） | 採納：用現役模型參數；扣掉不變參數後夠長就提醒〔去建模（不含 X、Y）〕 | §3.1(1)、§3.2.1、TB-4、TB-6 |
| F6 | should | 提醒放 5 處、放在值班的待辦頁，容易被隨手按「不用監控」關掉 | 屬實：`workbench.NAV` 把告警待辦歸「日常工作」、精靈在「工程工具」 | 採納：首頁一行、產品表、監控設定頁完整清單、待辦頁只一行連結；〔不用監控〕只在模型與版本分頁 | §3.4、TR-5 |
| F7 | should | 「已累積」其實是最長一次連續；每次都太短時是死路 | 屬實 | 採納（與 T11 合併）：改「最長一次連續…；共 n 次、合計 x」、加「不會自動夠」與斷開原因 | §3.4、TB-10、§6.6 |
| F8 | should | 牌號多時要逐個標；目標 2 與 §3.4 首頁行數矛盾 | 屬實 | 採納：表單多選；首頁只寫目前在跑的產品與提醒；Q2 代價改寫 | §2.1、§3.2.2、§3.4、§9 Q2 |
| F9 | should | 安全核心 e 排在後面；b 太大、和 G4／R2.2.4 搶同一塊 | 合理 | 採納：e 排第一；b 拆 b1／b2，b2 等 R2.2.4 定稿 | §5、§4 |
| F10 | should | 自己建好 D 的產線後，原線只能選語意不對的「不用監控」 | 屬實（初稿 §3.2.2 與 §3.4 不一致） | 採納：表單加「由哪條產線監控」 | §3.2.2、§3.4、TR-6 |
| F11 | should | 提醒寫的時段和精靈挑的不同，會以為前後不一致 | 屬實（同 T10） | 採納 | §3.4 |
| F12 | should | 工程師可能直接按「更換」在 L 上建 D，把 A 的現役模型換掉 | 屬實：`build-cta` 的更換語意 | 採納：產品表只給建新產線的按鈕；更換模式第②關提醒 | §3.3 第 6 點、§3.4、TR-13、TR-14 |
| F13 | nit | Q2 代價寫工程成本；§0 有批次代號 | 屬實 | 採納 | §0、§9 Q2、§6.5 |
| F14 | nit | 「哪天達到」不是行動資訊，「最後一次出現」才是 | 合理 | 採納：顯示 `last_seen_ts`、依它排序；`reached_ts` 只寫 log。carry 仍保留 `first`（「可用的連續資料」與 TB-2 要用） | §3.2.1、§3.4、§3.6 |
| F15 | nit | 換線前待確認的線改組沒說明 | 屬實 | 採納並擇一：移到 other_product 組、保留小字（理由見 §3.3 第 4 點） | §3.3、TE-12 |
| F16 | nit | 套用的線納入後 c 批價值變小 | 合理 | 採納：取消 c 批 | §2.2、§5 |
| 對齊-1 | must（兩份設計互相矛盾） | 來源：主代理 2026-10-14 對齊。GAP-R0.4.1 修訂版仍寫「R2.1.1 做成 `placeholder` 的變體 `running_other`（琥珀 □）」；本檔 §3.1(3) 寫待建模是 ○，但 R0.4.1 修訂版已把待建模改成 □、規定形狀族一形一義；兩個新主狀態的圖示兩邊都沒定 | 屬實：兩份都在 `408c26f`，工作樹裡沒改過 | 擇本檔的做法（兩個新主狀態），R0.4.1 照改（它的 §12「對齊-1」）；本檔 ○ 改 □；圖示定為 ↹（`other_product`）、※（`watched_elsewhere`），各自新登記一個形狀族、意思 `no_score`（查法與沒選的字元見 R0.4.1 §3.2）；計數與排序用的短名登在狀態表 `GROUP_LABELS`；e 批的改動檔案與驗收測試補上 R0.4.1 的 T-ST 與操作手冊；兩份設計放同一段逐字相同的定案。**未經獨立複審** | 檔頭、§1.3、§2.2、§3.1(3)、§3.4、§4、§5 e、§10 |
| 對齊-2 | must 4、should 13、nit 11（兩位紅隊合計；與本檔有關的見右） | 來源：主代理依 CLAUDE.md「審核獨立性」派兩位沒參與對齊的獨立紅隊（T＝技術與一致性；F＝現場可讀性）複審「對齊-1」的定案與 ↹／※，兩位都實際畫過、轉灰階，結論都是「修改後可採用」。**逐條處理表放在 GAP-R0.4.1 §12「對齊-2 逐條」**（定案段以它為準，這裡不抄第二份）。和本檔直接有關的：T1／F2 狀態框溢出、F1 標了不用監控的產品、F3 健康度欄、T5 排序不對稱、F5 未監控組的位置、F6 待確認小字、F7／T9 名稱與篩選、F8 計數格、F9 預設線名、T7 線種、T12 `no_score` | 事實主張都先查證：HEAD `406a257` 的 `workbench.css`（`.pg-status` 不換行、`.pg-metrics` 4 欄）、`fleet._line_card`（230px、沒有分數時寫「（資料源不可得）」）、`workbench.line_priority`（不認得的代碼排第 2 位）、`overview` 與 `demo_app` 的篩選（畫面叫「需要處理」）、`status_summary`；寬度、圖示由我在 `scratchpad\iconrev\rev\` 重畫重量；健康度欄折行是紅隊量的，我沒重量（照採，因為和 §8.2 一致） | must 全部採用；should 12 條採用、1 條部分採用（滑鼠提示不做，理由在 R0.4.1）；nit 全部採用。本檔改了：定案段（逐字與 R0.4.1 相同，sha256 核對）；§0 與 §9 Q2 的字面、Q2 (a) 的代價補上「標了不用監控，琥珀燈仍在」；**新增 §9「Q2 補充」**（標了不用監控的產品排在哪，建議排後面）；§3.3 第 3、4 點（`basis`、`ignored`、◇ 徽章）與第 6 點表（計數格合成「未監控」仍 4 格、篩選選項、排序分支、產線卡第二行）；§3.4 燈號原文（固定字、小字、健康度欄「尚無有效分數」）；TE-1、5、7、8、9、12 改寫，新增 TE-13、TE-14；§5 e 的依賴（`no_score`、Q2 補充）與行為驗證；§10 | 檔頭、§0、§1.3、§2.1、§2.2、§3.1(3)、§3.3、§3.4、§4、§5 e、§6.1、§9、§10、§12、§13 |

---

## 13. 我漏的／我審錯的（對帳）

**我漏的**
1. 只讓第②關預覽「限定產品」，沒追到建模時兩個函式各自重解析、而且精靈只存字串 `"auto"`——照提醒建的「D 線」可能是用 A 的資料建的（T1）。這是整份設計最嚴重的漏洞。
2. 沒想到新線看同一份資料，會反過來提醒原線的產品、無限循環；還把「要不要反向記錄」丟給紅隊判斷（T2、F1）。也沒處理「由 L2 監控」指向的那條線被移除或一直沒啟用的情況，會把沒人看的產品寫成有人看（T13）。
3. 漏看精靈第①關現成的「從 API 抓一段歷史資料」（P1-M7），因此誤判「收進來的資料一定要另外匯出才能建模」，多設計了 d 批、也讓 Q3 的代價寫錯（F4）。
4. 「需要多少」與「有沒有變化」用全部參數，沒考慮設定值、備用儀表；也沒注意到精靈自動建議本來就不看參數子集（T12、F5）。
5. e 批只改狀態字，沒逐處找讀 `status` 的地方（計數、全廠橫幅、篩選、健康度欄、建議下一步、產線頁畫不畫趨勢）（T3）。
6. 和同時在設計的 GAP-R0.4.1（未監控的長相）、GAP-R1.1.2.3（同一段監控程式）沒對齊（T5、T16）。（之後：修訂時還沿用了待建模的舊圖示 ○、兩個新主狀態的圖示也沒定；2026-10-14 主代理對齊，見 §12「對齊-1」。）
7. 網頁讀存好的摘要，按了標記要等下一輪才消失（T7）；在共用寫入函式裡藏副作用（T8）；digest 沒含需要量（T9）；記憶的鍵少 DATA_DIR（T20）。
8. 只顯示最長一段，沒告訴人為什麼斷開、什麼時候「永遠不會到」（T11、F7）。
9. 提醒放太多處、放在值班頁，還讓「不用監控」容易被誤按；牌號多時要逐一標記（F6、F8）。
10. 「更換」會把現役模型換掉的誤用（F12）；自己建好 D 線後原線無法正確標記（F10）；新線沒有區域、停機門檻、covered＝∅ 的情況（T22）。
11. 沒列出使用者回答後要同步的文件（T17）；「待辦」的詮釋沒登記（T18）；時數寫法沒沿用 `_duration_text`（T19）；測試和既有 T-H 重複（T21）；同一個來源收兩份沒揭露（T24）；探針輸出沒存檔（T26）。
12. 安全核心（e）排在方便功能後面，b 批切得太大（F9）。

**我審錯的（寫進初稿、但與 HEAD 不符的事實或推論）**
1. 寫首頁計數有「未觸發告警」一格——HEAD 的 `status_summary` 沒有這格（T3）。
2. 寫「套用的模型多半沒有記錄適用產品」而排除套用的線——檢查報告就記著宣告的產品，候選也以它建模（T4、F2）。
3. 寫「不用為了判斷待啟用版本認得哪些產品去載入模型檔」——provenance 本來就存在登錄，不必載入（T6、F3）。
4. 寫「系統說可建模時，精靈就一定找得到可以建模的一段」——只能保證自動建議找得到符合規則的一段，之後仍可能失敗（T10）。
5. TB-2 寫建議段「落在 suggest_span 內」、TD-2 卻寫「同一段」，互相矛盾（T10）。
6. §1.2 寫 R2.1.1-a「已有」——D2b 線不排除其他產品（T14）。
7. 寫 d 批「超過 10 萬列就截斷」——10 MB 先碰到，而且前例是拒絕不是截斷（T15）。
8. 寫「收進來的資料只能先匯出成檔案再匯入」——API 來源有現成路徑（F4）。

**紅隊說法經查證後不成立或部分不成立的**
- T25：carry 不會進 dcc.Store 送到瀏覽器（`a["monitor_line"]` 在伺服器端渲染，`line-asset` Store 只放 `{pid, status, pending}`）；而且 T7 的做法需要網頁讀 carry，所以不採。
- 兩位紅隊對「待啟用版本讀不到 provenance 時」的做法相反（T6 整條蓋、F3 照常提醒），擇 F3，理由見 §12 T6。
- 其餘事實主張（`golden_arg_from_spec` 的呼叫者、`_scorer_grades` 對工作區回 None、`ReplayWorkspace.asset` 取最後一點、`pull_history` 的 `too_large`、`delete_model` 沒有前端呼叫者、部署指南兩處原文、R0.4.1 第 220 行、R1.1.2.3 改的函式、`_duration_text`、`_CACHE` 的鍵與鎖、`create_process` 的 area、`_bind` 的 `uuid4`、每列約 456 位元組）都以 HEAD 或實測查證屬實。

**對齊-1 審錯的（對齊-2 兩位紅隊指出、我查證屬實；圖示與顯示路徑的部分見 GAP-R0.4.1 §13 第 24～31 點）**
1. 漏了最常見的現場情境：標了「不用監控」的產品在跑時長怎樣、排在哪裡；§0 與 Q2 只跟使用者說「不再提醒」，沒說琥珀燈會一直在。
2. 健康度欄放「—（換線前 A：0.92）」，違反本檔自己的 §8.2「不得顯示換線前的健康度當成現在的分數」。
3. 排序對 `watched_elsewhere` 沒寫有未結待辦時怎麼排；兩個新代碼在待辦數讀不到時怎麼排也沒寫。
4. 計數格「加一格」沒看 CSS 寫死 4 欄；篩選寫成「需要注意」，畫面上叫「需要處理」；`GROUP_LABELS` 的短名和狀態框開頭的字不一樣。
5. 照提醒建模的預設線名「L 線（產品 D）」放進 `watched_elsewhere` 的字，變成括號套括號；Q2 給使用者看的範例和實際上畫面的字不一樣。

**我這次自己發現的（兩位紅隊都沒提）**
6. 產線卡第二行在沒有分數時，除了待建模、停機門檻、過期，一律寫「（資料源不可得）」（HEAD `fleet._line_card`）；兩個新狀態的 `health` 都是 None，§3.3 表原本只寫「照狀態表」，不特別處理就會叫人去查資料來源。已在 §3.3 表與 TE-1 寫明。
7. 換線前的狀態寫進小字時若照抄「● 未觸發告警」，琥珀列裡會出現綠色 ●；規定用只有字的 `wb.status_text`（§3.4、TE-1）。
8. 健康度欄沒有分數時 HEAD 已有固定寫法「尚無有效分數」，沿用它（Rule 11），不另寫「—」。
