# GAP-R1.1.2.3 資料中斷（畫面叫「資料停送」）記成一件事件（有開始、恢復時間）設計

- 日期：2026-10-14 初稿；同日第二版（依兩位獨立紅隊修訂）。來源：`designs/p3/P3-10_full_acceptance.md` §1.3（R1.1.2.3 列）、§3.6.3「① 新功能：R1.1.2.3 資料中斷記成一件事件（有恢復時間）」、§3.7（待定數值）；使用者 2026-10-14 裁決 P3-10 Q1 (a)（R1.1.2.3 屬 47 項上線必要）、Q4 (a)（待定數值分四類；「資料中斷多久算中斷」屬作業規定，P3-8 部署時問現場與 IT），並說缺口功能批可以和 P1、P2 並行設計。
- 狀態：**第二版**。初稿已經兩位沒參與本設計的獨立紅隊重推（A＝技術正確與相容、B＝現場落地與簡單性），兩位都判「核可但要改」；每條意見的處理見 §12，我漏的與審錯的見 §13。**第二版的修訂本身沒有再經獨立複審**：主代理要把本檔當定稿引用前，依 CLAUDE.md「審核獨立性」決定要不要再派一輪（至少抽查 §12 標「採用」的項目是否真的改到）。
- 基準程式：分支 `fix/p0-2026-10` @ `067e863`（HEAD）。程式一律以 `git show HEAD:<路徑>` 為準；工作樹裡 UI-G4 正在改的 `frontend/workbench.py`、`src/health_index/deploy/data_workspace.py`、`tests/test_ui_next_step_g4.py` 等不列入依據。
- 本設計者唯讀，只寫本檔。探針：初稿在 `scratchpad\p3gap\R1.1.2.3\`；第二版的時間基準探針在 `scratchpad\p3gap\R1.1.2.3rev\copy\tests\test_probe_timebase.py`（`git archive HEAD` 複本；`TEMP`／`TMP`、pytest `--basetemp`、`HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR` 都指到該資料夾，探針 assert `health_index.__file__` 與兩個環境變數都在該資料夾內）。沒有啟動伺服器。量測後核對：`data/workspace/catalog.sqlite3` 的 sha256 仍是 `af899543…0f808f6e`，`data/models` 不存在。
- 用語：需求原文叫「資料中斷事件」；**畫面一律叫「資料停送」**（理由見 §0、§3.4 開頭）；程式識別字用 `outage`。
- 優先順序：`decisions_log.md` 裡的使用者裁決 ＞ 本檔 ＞ 需求原文。

---

## 0. 白話摘要（給使用者）

### 要解決什麼

綁了資料來源的產線（自動監控每隔幾分鐘去共用資料夾或 API 收新資料），如果來源**停了、不再送新資料**，現在系統只會：

- 在線狀態加一行黃字「最後一筆資料是…，已超過停機門檻沒有新資料」；
- **首頁燈號照樣停在停送前最後一次的結果**（例如綠色「未觸發告警」）；
- 資料恢復之後黃字消失，**系統裡沒有留下「曾經停送過、從幾點到幾點」的紀錄**。

探針實測（§1.3）：來源停送 2 小時，自動監控每輪都正常完成，首頁那條線仍是綠色、健康度 0.99；恢復後資料庫裡找不到任何紀錄。

上線標準 R1.1.2.3（47 項必要之一）要求：資料停送超過時限，要記一件事件、寫下最後資料時間；恢復時自動記下恢復時間；並且要有測試證明系統沒有拿舊值補空檔去計算。

**為什麼畫面上叫「資料停送」、不叫「資料中斷」**：畫面上「資料中斷」已經用在另一件事——資料本身的時間斷了多久算「停機」（停機門檻、趨勢圖上的「因資料中斷（停機）K 段未評分」）。這次要記的是「系統多久沒收到新資料」，兩件事常常不同時發生：資料晚到但後來補齊時，會有一筆停送，趨勢圖卻沒有斷段；歷史檔裡本來就有空檔時，趨勢圖有停機，卻沒有停送。用同一個詞，兩邊對照時會以為系統算錯。

### 做完會怎樣

1. **每次停送記成一筆紀錄**：從幾點起沒收到新資料、最後一筆資料是幾點的、系統幾點發現、原因（連得上但沒新資料／連不上資料來源／收資料失敗）。恢復時自動補上恢復時間。另外附記「停送期間的資料後來有沒有補到」——這不是上線標準要求的，但它說明這次停送有沒有在趨勢圖上變成一段「停機」，兩種說法才對得起來。
2. **停送中，首頁那條產線變灰色「無法判斷」**，寫「資料停送：08:05 起沒有收到新資料（最後一筆資料 08:00）。現在的狀態未知；停送前最後一段：健康。」不再顯示停送前的綠燈或紅燈。原本是紅燈的線，狀態下面加紅字「停送前：持續告警」，待辦照舊開著。這是您核可的上線標準裡兩句話的要求——「資料中斷的線……主狀態不是健康」「無法判斷時……不得沿用上一筆結果」——所以沒有另外問您；不同意可以提出。
   - 連帶的變化：全廠頂端「製程告警」的數字會少算這條線，改算進「資料待確認」。
3. **首頁的建議依原因分開寫**（沒有新資料 → 請負責匯出的人確認；連不上 → 確認這台電腦連得到共用資料夾或 API）；按鈕跟「過期」一樣到產線頁，產線頁最上面就寫停送原因。
4. **產線頁「資料來源」多一段「資料停送」**：停送中的那一筆直接顯示在「收資料」那一行下面（不用點開）；過去的紀錄收在下面，點開看。
5. **系統不補值**：本來就沒有補值（探針確認資料流沒有多出任何一列）。這次加一條自動檢查，擋下「用常見函式庫寫法」加進來的補值；手寫算式的補值它抓不到，所以它是警報線、不是保證。真正證明「沒有補出資料列」的是既有測試（再加一行斷言列數）。另外要請您知道：**如果真實的資料來源自己送來「內插補出來的值」**（例如 PI 歷史庫的內插值），系統看到的是「有收到資料」，既不會記停送，補出的值也會進入計算——這要在 P3-5 跟 IT 確認資料來源取「實際記錄值」或帶品質旗標，本項做不到。
6. **舊黃字改成正確的說法，不刪**：舊字「…沒有新資料」說錯了（它看的是資料本身的時間，資料一直有進來也會出現）。改成「最新一筆資料的時間是…，落後超過…分鐘：燈號是那個時間的狀態」；停送中不顯示（上面已經寫了）。
7. 偵測數學、分段、評分一律不動；停送不開待辦（照 Q2 建議）。

### 要花多少、什麼時候有

- 2 個小批次：-a（監控＋首頁＋產線頁上方的說法，約 1 個 P1 一般批次）、-b（產線頁的停送紀錄清單，約半批）。
- 建議時機：P1 全部做完、型別關卡轉綠（P3-9-2）之後（§5）。照目前排程推估，**大概趕不上 11 月試點**（推估，NOT VERIFIED）。試點期間來源若停了，首頁仍顯示停送前的燈號，只有一行黃字「…已超過停機門檻沒有新資料」——請讓試點負責人知道。您回答「真實產線會不會接即時資料流」（等外部資訊 B 第 1 項）時，如果試點的線會綁即時來源，可以把 -a 提前到 P1-6 C2 之後（§5）。
- 如果真實產線都走資料管理「套用」、不綁即時來源，這功能只在模擬來源上用得到；-b 可以等您回答 B 第 1 項再排。
- 執行成本（實測）：自動監控每輪每條綁了來源的線多不到 1 毫秒；停送開始、原因改變、恢復時各寫一次約 8 毫秒。

### 需要您決定的（詳見 §9）

您 10/14 已決定「資料中斷多久算中斷」這種數字由 P3-8 部署時問現場與 IT，所以這裡**只問做法、不問數字**。數字問到之前，這一項的上線驗收標「等數字」（BLOCKED），功能照常運作。

- **Q1 停送時限用哪種做法？** 建議 (a)：先共用這條產線的停機門檻＋一輪自動監控間隔（預設 35 分鐘），不多一個設定。代價：如果真實來源是定期整批送、間隔比停機門檻長（例如每小時一個檔），每批之間首頁會變灰約 25 分鐘；那時改做 (b)，**不要用調大停機門檻來解**。
- **Q2 停送要不要開成待辦？** 建議不開。

---

## 1. 需求原文與現況

### 1.1 原文（`docs/handoff/designs/p3/sources/tree_full.txt` 第 35 行，LEAF R1.1.2.3，照錄）

- **statement**：沒有資料的時段記為「無觀測」，不得用前值填補後當成觀測進入統計。每個來源都追蹤最後到達時間；超過宣告時限（R0.5.1）就產生「資料中斷」系統事件，恢復時自動記錄恢復時間。中斷期間的判定輸出見 R3.3.1，畫面呈現見 R4.1。
- **first_principle**：前值填補會製造零變異，讓 T² 假性偏低（假健康），或讓 SPE 假性偏高。斷線最常發生在擾動的時候（停電、DCS 異常），這正是最不該被假綠燈掩蓋的時刻。
- **acceptance**：讓某線的 X 停送超過時限：產生資料中斷事件，記有最後資料時間；恢復後，事件記下恢復時間。測試確認被填補的值不會進入任何統計量的輸入。
- priority：must。白話標題（`p2_leaves_plain.json`）：「無觀測不填補、追蹤最後到達時間、資料中斷事件與恢復紀錄」；審查判定兩位都是 PARTIAL（`p2_rows.json`）；35 核心之一（`review_extract.json` `minimum_viable_set`）。
- P3-10 的處理：級別「必要」；§3.3 C8 劃界——**來源有送、但值不可信**歸 R1.1.1.2（無效值、凍結、尖峰）；**來源沒送**歸本項。§3.7 把「中斷時限」列為 `pending`、`class=operating_rule`（P3-8 部署時問現場與 IT），使用者 2026-10-14 對 P3-10 Q4 選 (a) 認可這個分法（Q4 第 3 類原文含「資料中斷多久算中斷」）。**本設計只決定時限怎麼算（§9 Q1），不改這個數值的狀態**（§4.3）。
- R0.5.1 原文另列「資料中斷與看門狗的逾時」是政策數值，驗收要求「任一事件……查得到當時引用的參數表版本」（P3-10 §3.6.2 把版本與核准人降為限期）；本設計仍在事件裡記參數表版本（§3.2），成本只是一個欄位。

相關葉（只引驗收句裡跟本項有關的部分）：

- R3.3.1：「無法判斷」原因包含「資料中斷」；「無法判斷時，不得輸出健康分數，也不得沿用上一筆結果」。
- R4.1.1：「資料中斷的線顯示『最後資料 hh:mm』，主狀態不是健康」。
- R4.1.2：「趨勢圖上的資料缺口顯示為缺口」（不在本項範圍，§4）。

### 1.2 現況（HEAD `067e863`）

| 位置（路徑:函式） | 現在做什麼 | 和本項的關係 |
|---|---|---|
| `deploy/ingest.py:SourceCatalog._commit`（L1444） | 收資料成功寫資料流游標：`watermark`、`last_success_at`、**`last_new_data_at`（真的收到新列時＝本輪時間 `at`，吃注入的 `now`，L1484–1485）**、`consecutive_failures`、`last_error` | 「每個來源追蹤最後到達時間」**已經有**（P1-M5 起）；`stream_info`（L1197）讀得到，欄位一定存在（新資料流時值是 `None`） |
| `deploy/ingest.py:SourceError`（L113）、`ingest_once` | 失敗代碼：`unavailable`、`busy`、`auth`、`config`、`format`、`data_invalid`、`history_changed`、`too_large`、`registry_unreadable`、`catalog_unreadable`（`changed` 只在設定函式） | 停送的「原因」要依代碼分（§3.1）；只有 `unavailable` 是「連不上」 |
| `deploy/ingest.py:_FileRound`、`_check_order`、`_ApiRound` | 新列只收時間晚於水位的列（`is_new = t > wm`，L1859），同一機台時間必須由早到晚、不重複（否則 `data_invalid`），每讀完一檔把水位推到該檔最後一列（L2052）；API 回傳必須由早到晚（L728） | 資料流裡的列依資料時間遞增追加：本輪新列的第一列＝最早的新資料（讀程式確認，§10-1） |
| 只有 `monitor.py:_collect`（L649）呼叫 `ingest_once`（`git grep`） | 收資料只在自動監控持有 `monitor.lock` 時發生 | 「本輪新增列數 > 0」就等於「游標的 `last_new_data_at` 變新」 |
| `deploy/monitor.py:_process_line`（L541）→ `_collect`（L619） | 綁了來源的線每輪先收資料；失敗是 `ok=False`、`error.code`＝上面的代碼；略過（同一來源本輪已連不上、或連續失敗退避）是 `status="skipped"`、`error.code="skipped"` | 停送判斷接在這裡（每條綁了來源的線、不論有沒有模型都會經過） |
| `deploy/monitor.py:_stream_progress`（L583–589） | 讀游標失敗回 `{}`（和「新資料流、欄位是 None」不同） | 用 `info == {}` 判斷「這輪讀不到游標」（§3.1） |
| `deploy/monitor.py:_finish_stream`（L1377–1381） | `now − newest_data_ts > 停機門檻 + 監控間隔` → 線狀態 `notices` 加黃字「最後一筆資料是…，已超過這條線的停機門檻…沒有新資料…可能是停機，或來源停止匯出」（依**資料時間**算；監控設計 §6.5-7，設計者決定） | 本設計**改寫字句、停送中不顯示**（§3.1 Rule 7、§3.4-G） |
| `deploy/monitor.py:_collect_only_line`（L677） | 沒有現役模型的線只收資料；沒有任何資料停止的提醒 | 也要記停送（「每個來源」） |
| `deploy/monitor.py:_stream_blocked`（L1336） | 契約不符（燈號狀態 `contract`）或停機門檻不大於取樣間隔（`stop_gap_conflict`）→ 不評分、燈號灰色寫原因 | 這兩種「設定擋住、根本沒在評分」的狀態，首頁維持原訊息（§3.3） |
| `deploy/sources.py:stop_gap_conflict`（L175） | 有宣告取樣間隔時，`sample_seconds ≥ 停機門檻×60` 就是衝突 | 停送判斷用同一條規則決定「不記」（§3.1） |
| `deploy/monitor.py:stream_asset`（L1955） | 判斷順序：過期（L1972，用 `now` 比 `updated_at`）→ 本輪 `error`／`config` 失敗（L1978）→ `alarm`（L1982）→ `pending`／`healthy` → `stop_gap_conflict`（L1986）→ `unavailable` → 其他 | **來源停了、監控照跑時，燈號沿用上一段**（違反 R3.3.1、R4.1.1）；停送分支要插在 L1978 之後、L1982 之前（§3.3） |
| `stream_asset` 的三個畫面呼叫端：`demo._live_asset`（L1746）、`fleet._monitor_signature`（L200）、`demo_app._live_result`（L1003） | **都不傳 `now`**，用電腦真實的現在判斷「過期」 | 測試的時間基準要照 §6 開頭，否則一律先落入「過期」 |
| `deploy/monitor.py:_finish`（L487）、`KEEP_RUNS`（L82） | 監控執行紀錄 `monitor_runs` 只留最近 4032 輪（每 5 分鐘一輪約 14 天） | 長期回查要用資料流檔的抓取紀錄 `runs`（`ingest.py` 沒有任何 `DELETE`，不清除）（§3.6） |
| `deploy/monitor.py:tail_segments`、`sources.segment_ids` | 資料時間缺口 ≥ 這條線的停機門檻 → 切段（不評分跨段的窗、連續計數歸零，P0-8） | 恢復後資料沒補到時，缺口自然變成「停機切段」，不需要改 |
| `deploy/ingest.py:StreamSource` | 資料流只存真的收到的列（列號只增不改） | 「不填補」在資料流層成立（§1.3 實測；既有 M2、M12 守住，§3.7） |
| `adapters/dataframe.py:_impute_x`、`from_frame(impute=None)` | 函式庫層可選 `median`／`ffill` 填補，預設 `None`＝有缺值就報錯；`git grep -n "impute=" HEAD -- src frontend tools` 只找到 `dataframe.py` 自己錯誤訊息裡的字 | 「不填補」目前成立，但沒有結構檢查守住（§3.7） |
| `preprocess/batch_features.py:batch_temporal_overlay` | 批次疊圖把各批重取樣到共同進度格（`np.interp`），文件寫明 display-only | 只供顯示；掃描白名單（§3.7） |
| `detectors/batch_dtw.py:BatchDTW._prep`（L38–46） | 手寫線性內插，把整批軌跡重取樣到固定點數，內插值進 L5 DTW 距離 | 批次長度對齊、不是填時間缺口；deploy、frontend 沒有使用（`git grep` 只有 `adapters/indpensim.py` 的說明文字提到）；掃描抓不到算術式內插（§3.7） |
| `deploy/sources.py:PISource`（L293，stub） | 說明裡的現場檢查表寫「X 取 **interpolated**」 | 真實來源若送內插值，停送看不到、補出的值進統計（§8.1-5，交 P3-5） |
| `frontend/workbench.py:overview`（L2192） | `data_unavailable` 主按鈕「檢查資料與模型」→ 監控設定（L2231）；`stale` 主按鈕「查看製程」→ 產線頁（L2228）；`stop_gap_conflict` 的判斷排在兩者之前（L2226）；綁了來源、狀態不是紅綠的線另有次要鈕「資料來源」（也到產線頁，L2238–2241）；同一格已有「資料末窗 {evidence_time}」與 `monitor_line_notes`（L2094）的「收資料：已收到 {watermark}（上次…）」 | 停送時的按鈕、建議、時間寫法（§3.4-A、C） |
| `frontend/workbench.py:status_summary`（L891）、`deploy/demo.py:assets_overview`（L1897–1901） | 「製程告警」與 `plant_status` 只數 `status=="alarm"`；「資料待確認」只數 `data_unavailable` | 告警線停送時全廠數字會變（§8.1-2） |
| `frontend/workbench.py:line_priority`（L2149） | 分組：紅燈 0 → 無法判斷／過期 1 → 待確認 2 → … | 停送的線排第 1 組 |
| `frontend/fleet.py:_deferred_view`（L479）、`_deferred_realtime`（L48）、`line_detail_data`（L277） | 產線頁最上面寫「最後一段：{燈號}　健康度…（資料時間…）」，再寫 `stale_reason`（＝`unavailable_reason`）；`detail_panel`（L730）裡「資料來源」是第三節（在趨勢、告警紀錄之後） | 停送時「最後一段：○ 資料源不可得」說錯（最後一段其實判得出來，§3.4-D） |
| `frontend/fleet.py:_monitor_signature`（L188） | 產線頁 60 秒刷新的簽名含 `notices` 與 `stream_asset` 結果（`light_now`），不含每輪都變的執行時間 | 停送文字不得含「已經 N 分鐘」之類每輪會變的字（§8.2） |
| `frontend/data_sources.py:card_data`、`source_card`（L36、L123） | 產線頁「資料來源」卡（`where="fleet"`，`fleet.py` L295）；建模精靈也用（`where="wizard"`，`demo_app.py` L2172） | 停送紀錄只放 `where=="fleet"`（§3.4-E） |
| `frontend/demo_app.py:_live_result`（L973） | 產線頁「完整趨勢與逐段證據」的即時線摘要「{名稱}：最後一段 {燈號}（資料時間…）」 | 停送時同樣說錯（§3.4-D） |
| `deploy/reentry.py`（L455、L880）、`workbench.alarm_rule_note` | 「資料中斷 3 小時（停機或資料沒收到…）」「停機後回來觀察中：資料中斷 N」「或停機（資料中斷達停機門檻…）」 | 「資料中斷」已指資料時間的缺口 → 新功能改叫「資料停送」 |
| `tests/test_monitor_stream.py` | M2（L194）：第一輪 0–59 分、第二輪 0–59＋105–134 分，斷言第 60 列是新段、待確認、連續計數 1；M12（L423）：連不上後恢復，逐窗與一直正常的線相同、共 12 段；M20（L475）：守住舊黃字、本輪不是失敗 | M2、M12 已守住「收資料不補缺口列」（§3.7）；M20 要改 |

### 1.3 探針實測（HEAD 複本）

初稿探針（`scratchpad\p3gap\R1.1.2.3\probe_outage.py`），情境沿用 `tests/test_monitor_stream.py` 的夾具（檔案來源、每分鐘一筆、窗長 10、停機門檻預設 30 分鐘、監控間隔 5 分鐘）：

| 步驟 | 結果 |
|---|---|
| R1：寫入第 0–59 分鐘，資料時間 00:59，於 01:09 跑一輪 | 正常評分；`last_new_data_at`＝01:09 |
| R2：檔案不變，於 02:59 跑一輪（停送 2 小時） | 本輪 `exit 0`、`ok=True`；線狀態只有一則黃字「最後一筆資料是 10/08 00:59，已超過這條線的停機門檻 30 分鐘沒有新資料…」；**`stream_asset` → `status=healthy`、`health=0.99`、沒有理由**（首頁綠燈）。註：這一步直接呼叫 `stream_asset` 並傳入注入的 `now`（推得：不傳 `now` 會先落入「過期」，見下一張表） |
| R3：寫入第 0–59、180–239 分鐘（資料時間跳過 2 小時），於 04:09 跑一輪 | 黃字消失；`catalog.sqlite3` 只有原本 13 張表，**沒有任何停送紀錄**；資料流 120 列（**沒有補出任何一列**）；第 60 列起的段標新段，沒有任何一段跨過缺口 |
| 成本 | 每輪 `run_once` 0.07–0.19 秒（單線）；`stream_info` 0.47 ms；新表「找這條線有沒有停送中」0.04 ms（表內 5,000 筆、有索引）；插入＋更新＋提交 8.0 ms（Windows 寫檔同步）；讀最近 20 筆 0.08 ms |

第二版時間基準探針（`scratchpad\p3gap\R1.1.2.3rev\copy\tests\test_probe_timebase.py`，HEAD 沒有停送功能，只看「過期」會不會先被觸發）：

| 注入時間 | 首頁 `assets_overview` | `fleet.line_signature`（沒有新資料的兩輪） |
|---|---|---|
| (A) 夾具慣用的 2026-10-08（`_local(69)`、`_local(179)`、`_local(180)`、`_local(181)`） | `status=stale`，理由「過期：自動監控已超過 15 分鐘沒有更新這條線（…；更新於 10/08 03:01）」 | **每輪都變**（理由裡的「更新於」每輪不同） |
| (B) 真實現在往前後推（現在−120、現在、＋1、＋2 分鐘） | `status=healthy`（沒有落入過期） | 不變 |

另見：(B) 的第一輪注入時間早於綁定時間（綁定用真實時間），收資料與評分照常（`exit 0`）。

### 1.4 對照驗收句的缺口

| 驗收句 | 現況 | 缺口 |
|---|---|---|
| 停送超過時限：產生資料中斷事件，記有最後資料時間 | 只有一則每輪重算的黃字，沒有事件 | **要新做**（§3.1–§3.3） |
| 恢復後，事件記下恢復時間 | 恢復後黃字消失，什麼都沒留 | **要新做** |
| 測試確認被填補的值不會進入任何統計量的輸入 | 程式沒有補值（§1.2、§1.3）；M2、M12 間接守住資料流層，但沒有結構檢查 | **補結構檢查＋在 M2 加一行明確斷言**（§3.7） |
| （statement）每個來源追蹤最後到達時間 | 已有 `last_new_data_at` | 只缺使用它的地方 |
| （statement）中斷期間的判定輸出（R3.3.1）、畫面（R4.1） | 燈號沿用上一段 | 本設計一併處理即時線（§3.4）；其餘見 §4 |
| （R0.5.1）宣告時限 | 待定（`operating_rule`） | 引用它的子項在 P3-8 問到數字前判 BLOCKED（§4.3） |

---

## 2. 目標與不做的事

### 2.1 目標

1. 綁了資料來源的每一條產線（有現役模型的即時線、資料管理套用＋綁來源的線、只收資料的線），自動監控每輪判斷「多久沒有收到新資料」，超過時限記一筆**停送事件**；收到新資料時自動記下**恢復**。
2. 停送中，即時線首頁燈號改成「無法判斷」並寫明從幾點起、最後資料幾點；不沿用停送前的結果；停送前是持續告警的，用紅色小字讓人看得到。
3. 產線頁看得到停送中的那一筆與過去紀錄；首頁建議依原因寫、按鈕到產線頁。
4. 一條結構檢查（警報線）＋既有測試的明確斷言，守住「統計量的輸入不得來自補值」。
5. 偵測數學、分段規則、評分、待辦一律不變。

### 2.2 不做的事（以及留給誰）

| 不做 | 理由／留給 |
|---|---|
| 沒有綁資料來源的線（示範固定資料、資料管理「套用」但沒綁來源）的停送事件 | 這些線沒有「資料進來」這件事；資料檔裡的時間缺口已經用停機門檻切段並顯示「因資料中斷（停機）K 段未評分」。是否算本項「不適用」由 P3-10-c 判定 |
| 停機門檻不大於取樣間隔（門檻衝突）的線的停送事件 | 這時「停機門檻＋監控間隔」比資料本身的間隔還短，每兩筆之間都會開關一次，紀錄沒有意義（§3.1）。有模型的線首頁本來就引導去設門檻；只收資料的線（不做門檻衝突檢查）在產線頁資料來源卡寫明「暫不記錄」（§3.4-E）。設好門檻後自動開始記 |
| 綁定（或改綁）之後一直沒收到任何資料以外的「設定錯誤」偵測 | 這種情況也會記成停送（§3.1 起算點用綁定時間）；原因寫收資料的錯誤代碼，不另做診斷 |
| 自動監控本身停了（排程沒跑）的事件 | 已有首頁「自動監控可能已經停了」與即時線灰色「過期」；「系統不可用區間記進各線歷史」屬 R4.2.3（限期，P3-8） |
| 停送開成待辦、寄通知信 | Q2 建議不開；寄信屬 P3-3 |
| 停送後積壓資料的「追趕中（已補到 hh:mm）」徽章 | R3.5.1；現有「還有 N 段資料等下一輪評分」照舊 |
| 趨勢圖把停送時段畫成灰底 | R4.1.2「缺口顯示為缺口」由 P3-10-c 核對；本項不改圖 |
| 資料延遲的告警（資料一直有進來，但資料時間落後很多） | 不算停送。本設計只把舊黃字改成正確說法（§3.4-G），不改燈號；要更多（例如延遲多久算異常）屬 R3.5.1 |
| 讓人在停送事件上加註（例如「計畫停機」）、暫停監看、解除綁定 | 計畫停機屬 R1.1.3.2 干預事件（限期）；HEAD 沒有「解除綁定」（`git grep unbind\|解除綁定` 無結果），暫停監看沒有任何設計。代價見 §8.1-6，之後由 R1.1.3.2 的功能批一併評估 |
| 偵測「來源送來的是內插或保持前值的資料」 | 依 C8 屬 R1.1.1.2（來源有送、值不可信）；真實來源的取值方式交 P3-5／Q-M4（§8.1-5） |
| 全廠頂端加「其中 N 條停送前是持續告警」 | 列內已有紅字「停送前：持續告警」（§3.4-A）；頂端再加一個數字是投機功能（Rule 2）。只在 §9 告知數字會變 |
| 停送紀錄的保存期限與清除 | 目前不清除；保存期限屬 R1.2.1／P3-8 作業規定 |
| 改 `detectors/`、`health.py`、分段規則、停機門檻語意 | 不需要；本項全部在監控層與畫面 |

---

## 3. 設計

### 3.1 規則：什麼時候算停送、什麼時候算恢復

**擇一（Rule 7）：「有沒有停送」以「最後一次真的收到新資料的系統時間」（到達時間）判斷，不以資料時間判斷。**

- 原文寫「每個來源都追蹤**最後到達時間**」。
- 以資料時間判斷，會把「資料一直有進來、只是時間標記落後」（歷史庫匯出延遲、時區或時鐘設定）誤當成沒有新資料。現有黃字就是這種算法：`tests/test_line_page_l1.py` 的 T-U12 情境裡，資料時間 10/08、系統時間是執行當天，每一輪都出現「已超過停機門檻沒有新資料」，其實資料剛收到。
- 另一種（資料時間）**不再用來說「沒有新資料」**：`_finish_stream` L1377–1381 那行改寫成「資料時間落後多少、燈號是那個時間的狀態」（§3.4-G），停送中不顯示。這不是把兩種算法平均：兩者回答不同的問題——「來源有沒有停」（到達時間，本項）與「燈號是不是舊的」（資料時間，延遲提醒）。舊字句的錯誤在用詞，不在它提醒的那件事。

**時限**：Q1 建議 (a)＝這條產線目前的停機門檻（`policy.effective(…, "stop_gap_minutes", ref)`）＋自動監控間隔（`monitor_interval_minutes`）。開事件時把兩個值、門檻來源與修改時間、參數表版本存進事件（之後改設定不回頭改舊事件）。若 Q1 選 (b)，只有「時限從哪裡來」不同，其餘設計不變（§9）。時限這個數值的狀態維持 `pending`（`operating_rule`），P3-8 問 IT 後再定（§4.3）。

**門檻衝突的線不記**：宣告的取樣間隔（綁定契約 `binding["contract"]["sample_seconds"]`；沒有時用資料來源設定欄位對應的 `sample_seconds`，建立資料來源時必填）≥ 停機門檻×60 秒時（與 `sources.stop_gap_conflict` 同一條規則），不開新事件；摘要寫 `not_tracked`（§3.2）。已經開著的事件照下面的規則，收到新資料才關。

**每一輪、每條綁了來源的線（在 `_collect` 組好結果之後）**：

```
info = 本輪收資料「之前」讀的資料流游標（_stream_progress；讀失敗＝{}）
到達了 = 本輪收資料成功 且 新增列數 > 0
原因(kind, code)（沒到達時）：
    收資料成功、新增 0 列                       → ("no_new_data", None)
    失敗、error.code == "unavailable"           → ("unreachable", "unavailable")
    略過：同一來源本輪已連不上（c.down）         → ("unreachable", "unavailable")   # c.down 只在 unavailable 時登記
    略過：連續失敗退避中                         → 依 info["last_error"]["code"]：unavailable → unreachable；其他 → ("fetch_failed", 該代碼)
    其他失敗代碼（config、data_invalid、catalog_unreadable、registry_unreadable、auth、format、too_large、
                history_changed、busy）            → ("fetch_failed", 代碼)
有停送中的事件：
    到達了      → 結束事件（恢復）
    沒到達      → (kind, code) 和事件最後一筆原因不同才追加；否則不寫
沒有停送中的事件：
    到達了 或 門檻衝突 → 不動
    沒到達 且 info == {} → 不開；摘要寫「這一輪讀不到資料流游標，停送無法判斷」
    起算點 = info["last_new_data_at"]；是 None → 這次綁定的時間 binding["at"]
    本輪時間 − 起算點 > 時限 → 開一件事件
```

- 「新增列」只算真的追加進資料流的列（`out["new_rows"]`）；晚到補值（更正紀錄）、其他機台的列都不算到達。收資料成功但「有檔還在寫」（`pending`）也算沒到達，原因仍是 `no_new_data`（畫面另有「有 N 個檔還在寫」那一行）。
- 這個定義成立的前提：只有自動監控（持有 `monitor.lock`）呼叫 `ingest_once`（§1.2，`git grep` 確認）。之後若有別的程式也收資料，改成比較游標的 `last_new_data_at`。
- 網頁「立即檢查這條線」走同一條路（`run_once(only=…, interactive=True)`），結果相同；它不受退避限制，所以那一輪原因依真實的收資料結果。
- 改綁（`bind_line` 換來源或「從某個時間之後重新開始收」）會建新資料流，新游標的 `last_new_data_at` 是 `None`，起算點用改綁時間（`since_kind=bound_at`）。原本已在停送中的事件繼續開著，直到新資料流收到資料才結束（事件記下恢復時的資料流）。新事件的 `last_data_ts` 取綁定紀錄 `predecessor_stream_id` 那條資料流的水位（開事件時用 `stream_info` 讀一次；讀不到就 `null`），標 `last_data_kind="before_rebind"`，畫面寫「改綁前最後一筆」——不用 `continues_from_ts`，因為舊資料流沒有資料時它會退成 `start_after`（人設的時間，不是資料時間，`ingest.py` L1053）。
- `binding["at"]` 是綁定當下的真實時間（`ingest.py:_bind` L1066 用 `_now_iso()`，不吃注入的 `now`）；測試要用真實時間加減（§6 時間基準）。

**恢復時記下**：

- `recovered_at`＝發現收到新資料的那一輪的時間（精確度一輪；正常是 5 分鐘內）。
- `first_data_ts_after`＝本輪新列的第一列的資料時間：`c.sources.stream(sid, ()).frame(r, r + 1)`，`r`＝`info["rows"]`（收資料前的列數）。資料流依時間遞增追加（§1.2，讀程式確認），所以第一列就是最早的新資料。
- `data_gap_minutes`＝`first_data_ts_after − last_data_ts`。用**恢復那一輪這條線的停機門檻**（`eff["value"]`，與切段用同一個值）判斷，並把這個值存成 `recovery_stop_gap_minutes`：**缺口 < 門檻**＝`backfilled=true`「停送期間的資料後來有補到，照常評分」；**≥ 門檻**＝`backfilled=false`「資料本身的時間也斷了：這段當成停機、不評分，恢復後第一段當成『停機後回來』」（就是既有的停機切段與 P1-6 Q-R2，不另外處理）。`last_data_ts` 是 `null` 時三個欄位都是 `null`。
- 若這條線上一次被自動監控處理的時間（`monitor_lines.updated_at`）距離本輪超過停擺門檻（3 倍監控間隔），`recovery_note` 寫「自動監控在 A 到 B 之間沒有處理這條產線，實際恢復時間可能更早」（Rule 12：恢復時間是「發現」時間，不是真正恢復時間）。

**不做防抖**（Rule 2）：停送一結束就關、再停又開新的一件。一批一批匯出的來源會反覆開關，這是 Q1 (a) 的代價（§9），解法是改做 Q1 (b)，不是調大停機門檻。

**錯誤處理**：`_track_outage` 接住 `sqlite3.Error`、`SourceError`、`OSError`、`ValueError`（讀游標、讀第一筆新資料、讀前一條資料流水位、寫表都可能拋），一律降級成摘要 `{"open": null, "error": …}` 並 `log.warning` 寫進紀錄檔，不讓這條線本輪失敗；其他例外照舊由 `_process_line_safe` 記成這條線本輪失敗（程式錯誤要大聲失敗，Rule 12）。

### 3.2 資料格式與存放

**擇一（Rule 7）：存在 `DATA_DIR/catalog.sqlite3` 的新表 `monitor_outages`，鍵是產線（`line_key`）。**

- 不放待辦檔（`incidents.json`）：待辦是「偵測到異常、要人處理」，會進誤報與處理時間統計（P2-K1）、通知內容（P2-N1）、逾期（N11）；停送是系統事件。見 Q2。
- 不放資料流檔（`streams/<id>.sqlite3`）：改綁會換資料流，一件停送可能跨兩條資料流；時限用的停機門檻、監控間隔是線層設定，只有監控知道。
- 和其他監控表同一個做法：`monitor.py:_DDL` 加 `CREATE … IF NOT EXISTS`（`user_version` 維持 1），只有自動監控（持有 `monitor.lock`）寫；網頁只讀。備份工具用 SQLite 備份整個 `catalog.sqlite3`（`storage.py:backup`），新表自動包含。

```sql
CREATE TABLE IF NOT EXISTS monitor_outages(id TEXT PRIMARY KEY, line_key TEXT NOT NULL, opened_at TEXT NOT NULL,
                                           closed_at TEXT, body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS monitor_outages_line ON monitor_outages(line_key, closed_at);
CREATE UNIQUE INDEX IF NOT EXISTS monitor_outages_open ON monitor_outages(line_key) WHERE closed_at IS NULL;
```

- **一條線同時最多一件停送中**，由兩件事保證：只有持有 `monitor.lock` 的自動監控寫入；部分唯一索引 `monitor_outages_open` 在資料庫結構上擋下第二件（初稿寫「寫入前在同一筆交易內查」不成立：Python `sqlite3` 的 `with con:` 不會在 SELECT 前開交易）。
- `id`＝`uuid4().hex`（32 碼，與 `run_id`、`epoch` 同一個做法）；畫面需要短編號時取前 8 碼顯示，不當主鍵。

`body`（JSON，`schema: 1`；時間一律 ISO 8601 帶時差）：

```json
{
  "schema": 1,
  "id": "3f9c1a2b…（32 碼）",
  "line": {"id": "…", "display_name": "…", "created_at": "…"},
  "line_key": "代號@建立時間",
  "source": {"kind": "x_stream", "stream_id": "…", "binding_id": "…", "title": "A 線匯出檔"},
  "since": "2026-10-14T08:05:00+08:00",
  "since_kind": "last_arrival",
  "last_data_ts": "2026-10-14T00:00:00+00:00",
  "last_data_kind": "stream",
  "threshold": {"minutes": 35.0, "stop_gap_minutes": 30.0, "stop_gap_source": "global",
                "stop_gap_updated_at": null, "interval_minutes": 5.0, "policy_version": 3},
  "detected_at": "2026-10-14T08:45:00+08:00",
  "detected_run_id": "…",
  "detected_ingest_run_id": "…",
  "causes": [{"kind": "no_new_data", "code": null, "at": "2026-10-14T08:45:00+08:00"}],
  "recovered_at": null,
  "recovered_run_id": null,
  "recovered_ingest_run_id": null,
  "recovered_stream_id": null,
  "first_data_ts_after": null,
  "data_gap_minutes": null,
  "recovery_stop_gap_minutes": null,
  "backfilled": null,
  "recovery_note": null
}
```

- `since_kind`：`last_arrival`（最後一次收到新資料）或 `bound_at`（綁定／改綁之後一直沒收到，`since`＝綁定時間）。
- `last_data_ts`／`last_data_kind`：開事件時資料流的 `watermark`（`stream`）；新資料流還沒有資料時取前一條資料流的水位（`before_rebind`）；都沒有是 `null`。
- `threshold`：`stop_gap_source` 是 `policy.effective` 的 `line`（本線設定）或 `global`（全系統預設）；`policy_version`＝`int(c.pstate.get("version", 0))`（與 `_settings`、`_stream_body` 同一個值，R0.5.1）。
- `detected_ingest_run_id`／`recovered_ingest_run_id`：該輪 `out["ingest_run_id"]`（略過輪沒有收資料，是 `null`）。
- `causes`：依出現順序；`kind` 是 `no_new_data`（連得上，但沒有新資料）、`unreachable`（連不上，或因此被略過）、`fetch_failed`（其他收資料失敗）；`code` 是收資料的錯誤代碼。只在 (kind, code) 改變時追加（不是每輪寫）。
- `source.kind`：目前只有 `x_stream`；留給 P3-2 的化驗值來源沿用同一張表（§4）。
- `closed_at`（欄）＝`recovered_at`；停送中為 `NULL`。
- 刪掉重建同名產線：`line_key` 含建立時間，舊線停送中的事件不再更新，照實留著（查詢只看同一個 `line_key`；之後的跨線彙總 R4.1.3／R4.2.3 要排除已刪除的線）。

**線狀態摘要**（`monitor_lines.body` 的 `source.outage`；每輪隨收資料摘要寫）：

```json
{"open": true, "id": "3f9c1a2b…", "since": "…", "since_kind": "last_arrival", "last_data_ts": "…",
 "last_data_kind": "stream", "detected_at": "…", "cause": "no_new_data", "cause_code": null,
 "threshold_minutes": 35.0, "stop_gap_minutes": 30.0, "interval_minutes": 5.0}
```

- 沒有停送中＝`{"open": false}`；門檻衝突不記＝`{"open": false, "not_tracked": "stop_gap_conflict", "sample_seconds": 3600.0, "stop_gap_minutes": 30.0}`；本輪讀不到游標但資料庫可讀＝照資料庫現況寫（有停送中就是上面那個樣子）並加 `"error": "…"`；資料庫讀不到＝`{"open": null, "error": "…"}`。
- **只放固定的時間點與設定值**，不放「已經多久」與連續失敗次數（否則每輪都變，產線頁 60 秒刷新會每輪重畫；`fleet._monitor_signature`，L1 §2.5）。

**唯讀查詢**：`monitor.outages(data_dir, line_ref, *, limit=20) -> {"tracked": bool, "items": [body…], "error": str | None}`——排序 `ORDER BY (closed_at IS NULL) DESC, rowid DESC`（停送中的排最前，其餘依寫入先後新到舊；不用 ISO 文字比時間，因為注入的時間可能時差寫法不同）；`catalog.sqlite3` 或 `monitor_outages` 表不存在 → `tracked=False`（不是「沒有停送」）；讀不到 → `error`。

### 3.3 流程（程式改動點）

| 函式 | 改動 | 批 |
|---|---|---|
| `monitor.py:_DDL` | 加上表與兩個索引 | -a |
| `monitor.py:_process_line` | 呼叫 `_collect(c, binding, key=key, ref=ref, eff=eff)`（原本只傳 binding） | -a |
| `monitor.py:_collect` | 兩條路（略過／真的收）都組好結果後，`out["outage"] = _track_outage(c, key, ref, eff, binding, info, out)`（`info` 是本來就在收資料前讀的游標） | -a |
| `monitor.py:_track_outage`（新） | §3.1 的規則與錯誤處理；寫表用 `with c.con:` 一筆交易；回傳 §3.2 的摘要 | -a |
| `monitor.py:outage_text`（新） | `outage_text(summary_or_event, *, kind, verdict=None, evidence_time=None, fmt=_short) -> str`；`kind` 是 `reason`（§3.4-A）、`notice`（B）、`next_step`（C）、`headline`（D）、`record`（E）。所有停送字句都由它產生，畫面不自己組字；`fmt` 讓畫面傳 `wb.shown_time`（monitor 不 import frontend） | -a（`record` 在 -b） |
| `monitor.py:_collect_only_line` | 停送中時，`notices` 加 §3.4-B 的句子（只收資料的線首頁不是即時燈號，靠小字；簽名含 `notices`，開與關時各變一次） | -a |
| `monitor.py:_finish_stream` | L1377–1381 的黃字改寫成 §3.4-G，並且只在**沒有停送中**時顯示（停送的說明由 `stream_asset` 的理由顯示，不重複） | -a |
| `monitor.py:stream_asset` | **判斷順序寫死**：過期（L1972）→ 本輪 `error`／`config` 失敗（L1978）→ **停送**（新，插在 L1978 那段之後、L1982 `if state == "alarm"` 之前）→ 原本的 `alarm`／`pending`／`healthy`／`stop_gap_conflict`／`unavailable`／其他。停送分支條件：`source.outage.open is True` 且燈號狀態是評分結果（`alarm`、`pending`、`healthy`、`unavailable`、`none`）；契約不符（`contract`）、門檻衝突（`stop_gap_conflict`）這兩種「設定擋住、根本沒在評分」的狀態維持原訊息（要做的事是修設定）。停送分支回傳 `status="data_unavailable"`、`health`／`alarm` 為空、`pending=False`、`evidence_time` 保留（停送前最後一段的資料時間）、`unavailable_reason`＝`outage_text(kind="reason", fmt=_short)`、`data_outage`＝摘要＋`before`（停送前最後一段的狀態：`alarm`／`pending`／`healthy`／`unavailable`，`none` 時是 `None`）。「過期」優先：自動監控停了就不知道來源怎樣；本輪評分失敗優先：那是要先修的事 | -a |
| `frontend/workbench.py:overview` | asset 有 `data_outage` 時：主按鈕走「過期」那一支（同一個字、`ui-line` 到產線頁；不新增字串，保留既有次要鈕「資料來源」）；建議下一步＝`outage_text(kind="next_step")`；「建議下一步」格裡的理由改用 `outage_text(kind="reason", fmt=shown_time)`（不用 `unavailable_reason` 的 `_short` 版，與同格「資料末窗」同一種時間寫法）；狀態欄 `before=="alarm"` 時加紅色小字「停送前：持續告警」；不顯示 `reentry_watch_note`（理由：它是在說明燈號，停送中沒有燈號） | -a（→ A5 實作擇定，主代理 2026-10-15 接受（Rule 7）：主按鈕已是 `{"type":"ui-line","pid":pid}` 到產線頁時（過期、停送）**不再加次要鈕「資料來源」**——兩顆去同一處，而且共用同一個 id 會讓 Dash 只認一顆、按了沒反應（行為驗證實測；「過期」從 P1-M6 起就有同一缺陷，一併修好）；還沒有資料的佔位線照舊保留「資料來源」鈕。T-OUT-13 與 C2 改斷言同一列按鈕 id 不重複。見 devlog 2026-10-15。） |
| `frontend/fleet.py:_deferred_realtime`、`line_detail_data`、`_deferred_view` | 把 asset 的 `data_outage` 帶進 `rt`；`_deferred_view` 有 `data_outage` 時第一行改成 `outage_text(kind="headline", fmt=wb.shown_time)`，理由那行改用 `kind="reason"`。`_realtime_view` 的即時分支是舊路徑（批次 19 清理會移除）；實作時若仍在用，照同一規則改 | -a |
| `frontend/demo_app.py:_live_result` | asset 有 `data_outage` 時，摘要句改成「{產線名稱}：」＋`outage_text(kind="headline", fmt=wb.shown_time)`，顏色同「無法判斷」（橘）；下方理由用 `kind="reason"` | -a |
| `frontend/data_sources.py:card_data`、`source_card` | `card_data` 加 `outages`＝`monitor.outages(...)`；**只在 `where=="fleet"`（產線頁）顯示**：停送中的那一筆直接放在「收資料」那一行下面；已恢復的紀錄放收合區（§3.4-E）。建模精靈（`where=="wizard"`）不顯示：精靈是建模用，停送紀錄是監看用，放進去只是多一段要讀的字 | -b |

不改：`ingest.py`（`last_new_data_at` 已有）、`tail_segments`／`segment_ids`、`runner.py`、`demo.py`（`assets_overview` 照舊把 `stream_asset` 的欄位併進 asset）、`events.py`、`policy.py`（Q1 選 (a) 時）。

### 3.4 畫面文字原文

時間：monitor 層產生的字（線狀態 `notices`、`stream_asset` 的 `unavailable_reason`）用 `monitor._short`（本機時間「10/14 08:05」），與其他監控提醒一致；畫面層呼叫 `outage_text(…, fmt=wb.shown_time)`（「2026-10-14 08:05（台灣時間）」，資料未標時區時照寫），與同一格的「資料末窗」一致。`since`、`detected_at`、`recovered_at` 是系統時間；`last_data`、`first_after`、`evidence_time` 是資料時間。用語一律「產線」（使用者 Q3），事件一律「資料停送」。

**A. 首頁「建議下一步」格裡的理由（即時線，`kind="reason"`）**

- 起算點是最後一次收到新資料：
  「資料停送：{since} 起沒有收到新資料（最後一筆資料 {last_data}{cause_clause}）。現在的狀態未知；停送前最後一段：{verdict}。」
- 綁定之後一直沒收到：
  「資料停送：{since} 綁定（或改綁）資料來源之後一直沒有收到資料{（改綁前最後一筆 {last_data}）}{cause_clause}。現在的狀態未知。」
- `{cause_clause}`：`no_new_data` 不寫；`unreachable`＝「；連不上資料來源」；`fetch_failed`＝「；收資料失敗，原因見『收資料』那一行」。
- `{verdict}` 沿用「過期」那一句的對照：持續告警／待確認（單次超標）／健康／無法判讀；`before` 是 `None` 時整個「停送前最後一段」子句不寫。
- 不另寫「（資料時間 {evidence_time}）」：同一格已有「資料末窗 {evidence_time}」。R4.1.1 要的「最後資料 hh:mm」由 `{last_data}` 提供。
- 狀態欄字樣沿用 `wb.STATUS_LABELS["data_unavailable"]`「無法判斷」（狀態表與色碼集中由 R0.4.1 缺口批處理，§4）；`before=="alarm"` 時下方紅色小字「停送前：持續告警」（比照既有「待確認：最後一段單次超標」的放法）。這不是沿用上一筆結果當目前狀態（R3.3.1），只是讓斷線前在告警的線不被灰色蓋過。

**B. 只收資料的線，首頁小字與線狀態 `notices`（`kind="notice"`）**

「資料停送：{since} 起沒有收到新資料（最後一筆資料 {last_data}）；超過這條產線的停機門檻 {gap} 分鐘＋自動監控間隔 {interval} 分鐘。原因：{cause}。」

- `{cause}`：`no_new_data`＝「連得上資料來源，但沒有新資料（可能是停機，或來源停止匯出）」；`unreachable`＝「連不上資料來源（見「收資料」那一行）」；`fetch_failed`＝「收資料失敗（見「收資料」那一行）」。
- 不得含「不會即時評分」（`_stream_line` 以這幾個字過濾套用線的舊提醒；P1-6-B 規格 L669 也列為不得改字面）。

**C. 首頁建議下一步與按鈕（即時線停送中，`kind="next_step"`）**

- 建議下一步（依原因）：
  - `no_new_data`：「請負責資料匯出的人確認來源是否還在匯出（計畫停機可以不處理）」
  - `unreachable`：「請確認這台電腦連得到資料來源（共用資料夾或 API）；錯誤見產線頁「資料來源」的「收資料」那一行」
  - `fetch_failed`：「收資料失敗：原因見產線頁「資料來源」的「收資料」那一行」
- 主按鈕：與「過期」同一個（HEAD 是「查看製程」，UI-G5b 後依定稿用語），`{"type": "ui-line", "pid": pid}` 到產線頁；產線頁最上面（§3.4-D）就寫停送原因。保留既有次要鈕「資料來源」。不新增按鈕字串。（→ A5 實作擇定，主代理 2026-10-15 接受（Rule 7）：主按鈕已是 `{"type":"ui-line","pid":pid}` 到產線頁時（過期、停送）**不再加次要鈕「資料來源」**——兩顆去同一處，而且共用同一個 id 會讓 Dash 只認一顆、按了沒反應（行為驗證實測；「過期」從 P1-M6 起就有同一缺陷，一併修好）；還沒有資料的佔位線照舊保留「資料來源」鈕。T-OUT-13 與 C2 改斷言同一列按鈕 id 不重複。見 devlog 2026-10-15。）

**D. 產線頁上方摘要與「完整趨勢」摘要（`kind="headline"`）**

「資料停送，目前狀態未知（停送前最後一段：{verdict}，資料時間 {evidence_time}）」

- `fleet._deferred_view` 第一行用這句（後面照舊接版本）；`demo_app._live_result` 前面加「{產線名稱}：」。顏色同「無法判斷」（橘）。下方照舊顯示 A 的理由。
- 取代原本的「最後一段：○ 資料源不可得」「最後一段 無法判斷」：最後一段其實判得出來，現在不知道的是「目前」。

**E. 產線頁「資料來源」卡的「資料停送」（-b，`where=="fleet"`，`kind="record"`）**

- **停送中的一筆**（紅字，直接放在「收資料」那一行下面，不收起來）：「資料停送中：{since} 起沒有收到新資料（最後一筆資料 {last_data}）；系統在 {detected_at} 判定（停機門檻 {gap} 分鐘＋自動監控間隔 {interval} 分鐘）。原因：{causes}。」
- 收合區標題：「資料停送紀錄（最近 {n} 件已恢復）」；沒有紀錄：「資料停送紀錄：目前沒有（只記錄這項功能上線之後的停送）」；`tracked=False`：「資料停送紀錄：自動監控更新後還沒有執行過，下一輪開始記錄。」；讀不到：「資料停送紀錄讀不到：{error}（這不代表沒有停送）」；門檻衝突不記：「這條產線的停機門檻（{gap} 分鐘）不大於資料的取樣間隔（{every}），資料停送暫不記錄；請先設定停機門檻。」
- 已恢復一筆（灰字）：「{since} → {recovered_at} 恢復（約 {duration}）：最後一筆資料 {last_data}；恢復後第一筆資料 {first_after}。{gap_text}原因：{causes}。{note}」
  - `{gap_text}`：補到＝「停送期間的資料後來有補到（資料本身的時間只差 {gapdur}，短於當時的停機門檻 {gap} 分鐘），照常評分。」；沒補到＝「資料本身的時間也斷了約 {gapdur}（達到當時的停機門檻 {gap} 分鐘）：這段當成停機、不評分，趨勢圖上算在「因資料中斷（停機）未評分」，恢復後第一段當成「停機後回來」。」；`null` 時不寫。
  - `{causes}` 以「→」連接：「連得上但沒有新資料」「連不上資料來源」「收資料失敗（{code}）」。
  - `{note}`：§3.1 的「自動監控在 A 到 B 之間沒有處理這條產線，實際恢復時間可能更早。」
  - `{duration}`／`{gapdur}`：「N 分鐘」「N 小時 M 分」「N 天 M 小時」（只在已恢復的紀錄出現，停送中不寫經過時間）。

**F. 操作手冊（`docs/operator_manual.html` 首頁狀態一節加一段；-a 寫首頁部分，-b 補最後一句）**

「首頁某條產線顯示「無法判斷」，並寫「資料停送：…起沒有收到新資料」：這條產線綁的資料來源，超過停機門檻加一輪自動監控間隔沒有送來新資料。系統不會拿舊資料或補值假裝正常，所以燈號不是綠色；停送前最後一段若是持續告警，狀態下方有紅字「停送前：持續告警」，待辦照舊開著。請照「建議下一步」處理：沒有新資料，請負責匯出的人確認；連不上，請確認這台電腦連得到共用資料夾或 API。確認是計畫停機或大修，可以不處理——資料恢復後，系統自動記下恢復時間，燈號回到依新資料評分（目前沒辦法把它標成計畫停機，停送期間這條產線會一直排在首頁前面）。「資料停送」看的是系統多久沒收到新資料；趨勢圖上的「資料中斷（停機）」看的是資料本身的時間有沒有斷，兩者不一定同時出現。」
-b 補：「產線頁「資料來源」可以看到停送中的那一筆，以及過去每次停送的開始、恢復時間與資料有沒有補到。」

**G. 改寫後的延遲黃字（`_finish_stream`，即時線 `notices`；只在沒有停送中時顯示）**

「最新一筆資料的時間是 {newest}，落後自動監控這一輪超過 {gap+interval} 分鐘（停機門檻 {gap} 分鐘＋監控間隔 {interval} 分鐘）：燈號是那個資料時間的狀態，不是現在。資料一直有收到的話，可能是匯出端延遲，或匯出端與這台電腦的時鐘、時區設定不同。」

- 只含資料時間與設定值，不含經過時間：只在收到新資料或改設定時變，簽名不會每輪變。

### 3.5 舊資料相容與升降版

- **升版**：第一次自動監控執行時建表。在這之前 `monitor.outages` 回 `tracked=False`，畫面寫「下一輪開始記錄」，不寫「沒有停送」。
- **升版當下已經停很久的來源**：第一輪就開一件，`since` 取游標裡已有的 `last_new_data_at`（真實的最後到達時間），`detected_at` 是升版後第一輪；兩個時間都照寫，不假裝更早發現。
- **舊線狀態**（沒有 `source.outage`）：`stream_asset` 視同沒有停送；下一輪就會寫上。
- **降版**：舊程式不認得新表（不讀不寫）、線狀態的 `source.outage` 多一個鍵（舊畫面不讀）；舊程式會恢復原本那行黃字。再升版時沿用表內資料；降版期間發生的停送可能不完整（降版期間沒有記錄），照實。降版時舊程式建表用的 `_DDL` 沒有新表，不影響已存在的表。
- **資料流檔、待辦檔、判斷規則檔、模型**：都不改格式。
- **刪掉重建同名產線**：見 §3.2 末。

### 3.6 稽核

- 事件只由自動監控（持有 `monitor.lock`）新增與更新，沒有任何畫面或命令可以改或刪；更新只有三種時點：開、原因改變、恢復。
- 每件記開與關的監控輪次（`detected_run_id`、`recovered_run_id`，對到 `monitor_runs`——**只保留最近 4032 輪、約 14 天**，`KEEP_RUNS`）與收資料紀錄（`detected_ingest_run_id`、`recovered_ingest_run_id`，對到該資料流檔的抓取紀錄 `runs`，`ingest.py` 不清除）。**回查當時收資料的錯誤訊息請用 `ingest_run_id`**；略過輪沒有收資料，是 `null`，那時的原因看游標的 `last_error`。
- 時限的設定值（停機門檻、來源、修改時間、監控間隔、參數表版本）隨事件存下；恢復時另存當時的停機門檻（`recovery_stop_gap_minutes`）。之後改設定不改舊事件。
- 系統事件沒有「修改人」；之後加人工註記（R1.1.3.2）時再加姓名與理由。

### 3.7 「不填補」的保證（驗收第 3 句）

1. **結構掃描（警報線，不是證明）**（新測試 T-OUT-9，沿用 `tests/test_monitor_static.py::test_s1_structural_scan_and_its_self_test` 的寫法：AST 掃描＋掃描器自我測試）。範圍 **`src/health_index/`**（frontend 不算統計量，只有預覽表把空格顯示成空白字串，不納入，免得每加一個顯示用表格都要改白名單）。不得出現：`.ffill(`、`.bfill(`、`.pad(`、`.interpolate(`、`.fillna(`、`.asfreq(`、`.resample(`、`np.interp(`、`np.nan_to_num(`、`merge_asof(`、`import scipy.interpolate`／`from scipy import interpolate`／`from scipy.interpolate import …`，以及任何呼叫帶關鍵字 `method=` 且值是 `ffill`／`bfill`／`pad`／`nearest`（例如 `reindex(method="ffill")`）。白名單逐條寫理由：
   - `adapters/dataframe.py:_impute_x`（`.fillna(medians)`、`.ffill()`）：函式庫的明示選項（預設不填、填時發警告）；**另外斷言** `src/`、`frontend/`、`tools/` 沒有任何呼叫端傳 `impute`（這一條三個資料夾都掃，因為畫面可能直接呼叫 `from_frame`）。
   - `preprocess/batch_features.py:batch_temporal_overlay` 的 `np.interp`：批次疊圖只供顯示（文件已寫 display-only），不是健康指數或告警的輸入。
   - 掃描器自我測試：一段刻意寫錯的原始碼，每一種寫法都要被抓到；docstring 與註解裡的字（例如 `sources.py:PISource` 說明裡的 interpolated）不算。
   - **它抓不到的**：手寫的補值算式（迴圈 `x[i] = x[i-1]`、`np.where(np.isnan(x), prev, x)`、手寫線性內插）。測試 docstring 與本節都寫明「這是防止回退的警報線」，不宣稱涵蓋「任何統計量的輸入」。
2. **資料流層（正面證據）**：既有 `test_monitor_stream.py::test_m2_stop_between_rounds_restarts_the_count`（L194）已守住——收資料時若補出缺口列，第 60 列會變成補出來的 01:00、不是新段、計數也會延續，M2 立刻紅；M12（L423）也守住「恢復後逐窗與一直正常的線相同、共 12 段」。本項**不另寫平行測試**（batch_protocol §1），只在 M2 加一行明確斷言並寫 WHY：資料流列數＝真的寫入的 90 列（第 0–59、105–134 分鐘）。
3. **已知不涵蓋、寫明理由的兩處**：
   - `detectors/batch_dtw.py:BatchDTW._prep`：手寫線性內插把整批軌跡重取樣到 `dtw_resample_len` 點，內插值進 L5 DTW 距離。這是完整批軌跡的長度對齊、不是填時間缺口；deploy、frontend 沒有使用 `BatchDTW`；掃描抓不到算術式內插。P3-10-c 盤點「任何統計量的輸入」時列為「性質不同：批次長度對齊」，不改偵測器數學。
   - 上游的內插：真實 PI／API 若回傳歷史庫的內插或保持前值的資料，斷線時每輪照樣「有新列」，既不會開停送，補出的值也會進 T²／SPE（first_principle 擔心的情況）。依 C8 屬 R1.1.1.2；交 P3-5／Q-M4：真實來源要取「實際記錄值」或帶品質旗標，內插或替代的值當無效值處理（§4.3、§8.1-5）。
4. 無效值、文字當無效值（Q-M3）造成的缺值：既有測試已守住「該段無法判讀、不補值」（`test_monitor_stream.py::test_m11_bad_text_makes_that_window_unreadable_and_the_next_is_scored`、`test_data_workspace_invalid`、`test_text_invalid_codes`），本項不重寫；這部分依 C8 屬 R1.1.1.2。

---

## 4. 與其他工作的關係與不重複

### 4.1 P1 剩餘批次（`README.md` §2.2、`next_batches.md`）

| 批次 | 重疊處 | 由誰負責 |
|---|---|---|
| 13 UI-G4（進行中）、13a UI-G4b | 都改 `frontend/workbench.py`；與停送無功能重疊 | 本項 -a 在 P1 全部完成之後（G4 早已 commit） |
| 14 P1-6 B | 改 `monitor.py`（`tail_segments`、static 轉存）；「停機後回來」原因寫進分數 | 回來段原因＝P1-6 B；停送事件＝本項。兩者不互相引用（之後若要在回來段原因寫「對應停送 …」，另議） |
| 15 P1-6 C2 | 首頁資料流線「換線回來觀察中」（`reentry_watch_note`）讀 `monitor.status`；驗收要「燈號逐位不變」 | C2 先做；本項只在停送中改燈號，C2 的情境沒有停送，不受影響。**停送中不顯示觀察中小字**（它在說明燈號，停送中沒有燈號；§3.3 overview 列）。本項 -a 排在 C2 之後，避免同時改 `monitor.py` |
| 16–17 UI-G5a／G5b | 盤點並改畫面用語 | 本項新字串一開始就用「產線」「資料停送」、不用研究用語；排在 G5b 之後，免得被盤點兩次；主按鈕沿用「過期」那一支的字（G5b 改了就跟著改） |
| 18 UI-W | 8 個任務走查不含資料停送 | 不要求 UI-W 走停送；本項 -a／-b 各自做行為驗證 |
| 19 清理 | 移除 `with_timeline=True` 等舊路徑 | 若 `_realtime_view` 即時分支已移除，-a 只改 `_deferred_view` |
| 17a、17b、20、15a | 無 | — |

### 4.2 P2（`designs/p2/design_final.md`）

| 批次 | 重疊處 | 由誰負責 |
|---|---|---|
| P2-K1／K2 主管數字、`KIND_ZH` | Q2 選 (a) 時無：停送不是待辦、不進主數字 | Q2 若選 (b)：K1 的 `KIND_ZH` 要加一種、誤報與處理時間要排除它（屬本項改選後的工作，見 §9） |
| P2-N1 通知內容 | 無（不寄信） | 寄停送通知屬 P3-3 |
| P2-Q2 越域當無法判讀 | 都產生「無法判斷」，但在不同層（品質預測 vs 首頁即時線燈號） | 各自負責；R0.4.1 狀態表批把兩種原因並列 |
| P2-B5 批次進首頁 | 改 `workbench.overview` | 檔案衝突小；誰後做誰合併 |
| P2-G2（`monitor._static_line` 加 G1） | 不同函式 | — |

### 4.3 P3 其他項目

| 項目 | 關係 | 誰負責 |
|---|---|---|
| P3-10-a（標準入庫） | §3.7 待定數值表的「中斷時限」 | **狀態維持 `pending`、`class=operating_rule`**（使用者 10/14 Q4 (a)）；本設計 Q1 只決定「怎麼算」。`basis` 寫「計算方式依 GAP-R1.1.2.3 Q1 的使用者回答；數值等 P3-8 問 IT」。引用它的子項（R1.1.2.3 驗收句 1）在那之前判 BLOCKED |
| P3-10-c（盤點） | 證據帳：R1.1.2.3 三句驗收對到 §6 的測試；R4.1.1「最後資料 hh:mm、主狀態不是健康」在即時線由 M20、T-OUT-7、T-OUT-13 提供證據；固定資料線與沒綁來源的套用線是否「不適用」由 P3-10-c 判；「任何統計量的輸入」把 `BatchDTW._prep` 列為性質不同（§3.7-3）；R4.1.2「缺口顯示為缺口」不在本項 | P3-10-c |
| 缺口批 R0.4.1（狀態表） | 「無法判斷（資料停送）」要進狀態表的原因清單 | R0.4.1 批負責文字、顏色集中；本項先用既有 `data_unavailable`＋`data_outage` 欄（機器可讀），誰後做誰對齊 |
| 缺口批 R1.1.1.2（卡值、尖峰） | C8 劃界：來源有送、值不可信（含整列空白、一直送同一個值、上游內插值）歸它；沒送歸本項 | 各自負責，不重複偵測。**2026-10-14 排程後補（寫 0b 規格時要補進規格）**：R1.1.1.2-a 排在前（交接 README §2.2 第 17f 列，P1），本項（§2.3 第 0b 列）後做：同改 `stream_asset`、`overview` 的按鈕時 rebase 到 17f 之後；產線頁「停送紀錄」的欄位順序對齊 17f 的「儀表問題紀錄」（儀表或來源／問題／期間／說明；GAP-R1.1.1.2 §3.5-C、§4.3）。**2026-10-14 試用優先 A 第一段排定後再改**（`trial_first_plan.md` 第 3 版 §6 第 5 點）：**-a 在前**（交接 README §2.2 A5，第一段後半第一批），17f（A7）後做時 rebase 到 -a 之後；**-b 照舊在 17f 之後**（§2.3 第 0b 列），同改 `stream_asset`、`overview` 時 rebase 到 17f 之後並對齊上面的欄位順序。上一句「R1.1.1.2-a 排在前…rebase 到 17f 之後」只對 -b 成立 |
| 缺口批 R3.4.2（事件類型）、N11（待辦逾期） | 都是「待辦」；本項不是待辦 | Q2 若選 (b) 才相關 |
| 缺口批 N3（環境身分） | 無 | — |
| R1.1.3.2（干預事件，限期） | 計畫停機標記、可能的「暫停監看」 | 由那個功能批決定要不要讓停送事件引用它（§8.1-6） |
| P3-2（自家化驗值） | 化驗值來源也是「一個來源」，原文要求每個來源追蹤到達 | P3-2 設計時沿用本表（`source.kind` 加 `lims`），不另做一套 |
| P3-3（寄信） | 停送要不要寄信 | P3-3 決定；資料來源是本表 |
| P3-5（API 擴充）、N9（斷線 6 小時後一次湧入）、Q-M4 | 本項會記到那次停送與恢復（`backfilled=true`），積壓照現有規則分幾輪評。**交接**：真實來源要取「實際記錄值」或帶品質旗標，內插或替代的值當無效值處理；`sources.py:PISource` 說明裡的「X 取 interpolated」與 R1.1.2.3 衝突，P3-5 改寫該檢查表 | 追趕政策與推播規則仍屬 P3-5／P3-8（P3-10 §3.5.1） |
| P3-6（重校） | 停機門檻重校會連動停送時限（Q1 (a)） | P3-6；改停機門檻前看 §9 Q1 的代價 |
| P3-7（快取） | 即時線本來就讀已存線狀態、不快取（P3-7 §1） | 無 |
| P3-8（現場） | 真實來源停送的現場見證（P3-10 證據類型「現」）；自動監控停擺的看門狗（R4.2.3）；**問 IT：每個來源多久放一次新資料（整批匯出的間隔）**，據此定停送時限的數字，若間隔比停機門檻長就改做 Q1 (b)；**問現場：計畫停機時匯出是否也停**（Q2 理由的前提） | P3-8 |
| P3-1（已知事件） | 已知事件是人標的生產異常；停送是系統事件 | 無 |
| R4.1.3 交接摘要、R4.2.3 不可用區間（皆限期） | 之後可讀本表（排除已刪除產線的事件，§3.2） | 各自的功能批 |

---

## 5. 實作批次

使用者還沒回答 §9 的 Q1、Q2 前不動工（README §0.2：等裁決的批先問）。回答後同步 `decisions_log.md` 與 `docs/design/user_choices.md`（README §0.3-7）。

### P3-10-G-R1.1.2.3-a 停送記成事件＋首頁與產線頁上方不沿用燈號

- **2026-10-15 動工前補遺**：本批已提前到試用優先 A 第一段第 5 步（交接 README §2.2 A5）。動工前要擇定的選擇、提前的代價、與 `324026c` 程式的對照，寫在下一小節「P3-10-G-R1.1.2.3-a 動工前補遺」；**與本小節或本檔其他各節不同處，以補遺為準**。
- **範圍**：§3.1 規則、§3.2 表與摘要、§3.3 表中標 -a 的各列（`monitor.py` 全部；`workbench.overview`、`fleet` 的上方摘要、`demo_app._live_result`）、§3.4-A、B、C、D、F（首頁部分）、G；§3.7 的結構掃描與 M2 加一行。
- **改動檔案**：`src/health_index/deploy/monitor.py`；`frontend/workbench.py`、`frontend/fleet.py`、`frontend/demo_app.py`；`tests/test_outage_events.py`（新）；`tests/test_monitor_stream.py`（M20 改名改期望值、M2 加一行，各寫 WHY）；文件：`docs/operator_manual.html`（§3.4-F 首頁部分）、`docs/guides/deploy_guide.md` 自動監控一節加一句「綁了資料來源的產線超過停機門檻＋監控間隔沒收到新資料，會記一件資料停送、首頁燈號變灰；資料時間落後很多時另有黃字說明燈號是那個時間的狀態」、`docs/design/data_model_lifecycle.md` L457 那段改寫（停送改由事件處理、黃字改成延遲說明，指向本設計）、`docs/handoff/designs/p1/monitor_design_final.md` §6.5-7（L364）與 M20（L699）各加一行「由 GAP-R1.1.2.3 取代」；`docs/design/user_choices.md`：「先認識幾個詞」加「資料停送」、P0-8-Q1 與 B-停機門檻每條線的「改了會影響什麼」加一句「（Q1 選 (a) 時）改停機門檻也會改資料停送的時限」、Q-M4 加「真實來源要取實際記錄值或帶品質旗標」、附錄 A（Claude 自行判斷）加三項：畫面用語「資料停送」、舊黃字改寫保留、門檻衝突的線不記停送；重產 `docs/index.html`（batch_protocol §7）；devlog、README 狀態表、progress_log、checkpoint。
- **驗收測試**：T-OUT-1～T-OUT-11、T-OUT-13～T-OUT-15、改寫後的 M20、M2 加的斷言（§6）。
- **行為驗證**（第二位檢查者、隔離資料夾、自己的 port 與 PID）：建一條綁檔案來源的產線（有現役模型）與一條只收資料的產線，`monitor run-once` 數輪；停止寫檔超過 35 分鐘（用 `now` 注入或真的等；注入時照 §6 時間基準）→ 瀏覽器首頁那條線變「無法判斷」、理由寫最後資料時間、建議下一步依原因、按鈕到產線頁，產線頁最上面寫「資料停送，目前狀態未知」；只收資料的線出現小字；再寫入新資料 → 燈號回到依新資料評分、`catalog.sqlite3` 的 `monitor_outages` 有一筆已恢復的紀錄；把來源資料夾改名模擬連不上 → 建議下一步改成「確認這台電腦連得到資料來源」；60 秒自動刷新期間（停送持續）產線頁不重畫。
- **依賴**：Q1、Q2 裁決；P1 全部完成（含 P1-6 B、C2、UI-G5b）。
- **建議時機**：P1 全部完成、P3-9-2（型別關卡轉綠）之後、P2-Q1 之前；或 P2 進行中任何不改 `monitor.py` 的批次之間。理由：(1) `monitor.py` 在 P1-6 B、C2 後才穩定；(2) 型別關卡轉綠後本批 commit 可以帶 `[verified]`；(3) 用語定稿後才寫新字串。
- **提前的選項**（不是建議，視 B 第 1 項的答案）：如果 11 月試點的線會綁即時來源，可以把 -a 提前到 P1-6 C2 之後、UI-G5a 之前；代價是新字串會被 G5a／G5b 再盤點一次，commit 不能帶 `[verified]`（型別關卡還沒轉綠），且要與當時的 P1 批次協調 `workbench.py`。

### P3-10-G-R1.1.2.3-a 動工前補遺（2026-10-15）

- **為什麼有這一節**：-a 已提前到試用優先 A 第一段第 5 步（交接 README §2.2 A5；`trial_first_plan.md` 第 3 版 §3.3 第 5 步、§3.7、§6 第 5 點、§10）。`codex_readiness.md` 第 18 列評 D1（時段用字、上方摘要顏色、`_track_outage` 的回傳沒定）；交接 README §0.4：「有選擇沒定的批，動工前把決定寫進該批設計」。本節逐條擇定，實作者照本節做，不必自己決定會影響畫面或存檔的做法。**本節與本檔其他各節不同處，以本節為準**（本節對著 `324026c` 的程式寫，其他各節對著 `067e863`）；優先順序仍是 `decisions_log.md` ＞ 本節 ＞ 本檔其他各節。
- **依據**：分支 `fix/p0-2026-10`，HEAD `a6f0f0d`；程式＝`324026c`（`git diff 324026c a6f0f0d -- src frontend tests` 沒有差異）。下面的行號一律是 `324026c` 的。撰寫時只讀檔與 `git log`／`git diff`，**沒有跑程式、測試，也沒有開畫面**。
- **已裁決、不再問**：Q1 (a)、Q2 (a)（`decisions_log.md`「使用者裁決（2026-10-14，P3-10 缺口功能第一波設計的 12 題）」：「Q2 (a) 不開待辦，只記停送紀錄、首頁變灰並寫起始時間與建議」）；提前到第一段（同檔「使用者裁決（2026-10-14 稍後：卡值確認、第一段、交付、最優先、推送）」第 2 點）。§5 開頭「使用者還沒回答 Q1、Q2 前不動工」已不適用。
- **複審狀態**：本節是撰寫者自己的擇定，**還沒有經獨立檢查**。計畫 §3.7 要求顏色（補-2）與回傳格式（補-4、補-5）至少給 1 位沒參與的檢查者看過；本檔第二版也還沒複審（§10 第 14 項），建議同一位檢查者順便抽查 §12 標「採用」的項目是否真的改到。

**白話（給使用者）**：資料停送時，首頁那條線的狀態字是「無法判斷」、灰色（和現在的「無法判斷」一樣），理由那一行以「資料停送：」開頭，寫出最後一筆資料的時間，以及停送前最後一段的結果（用字和「過期」那一句相同，例如「健康」）。告警中的線，狀態下面加紅字「停送前：持續告警」。產線頁上方與「完整趨勢」的第一行改成「資料停送，目前狀態未知（停送前最後一段：…）」，也是灰色。「人工放檔時，放完約 35 分鐘後變成這樣屬正常」這一句寫在操作手冊與檢查點 2 的試用指南，**首頁不寫**（理由見補-9；您要首頁也寫，說一聲即可，約多 0.1 批）。

#### 擇定清單

**補-1 停送句裡「停送前最後一段」的時段結果用字**

- 擇定：沿用「過期」那一句現在的字——`alarm`＝「持續告警」、`pending`＝「待確認（單次超標）」、`healthy`＝「健康」、`unavailable`＝「無法判讀」；燈號狀態是 `none`（還沒有可評分的時段）時 `before` 為 `None`，那一段子句不寫（§3.4-A；headline 見補-6）。
- 做法：把 `monitor.stream_asset` 第 2138 行的區域對照表提成模組常數 `_VERDICT_ZH`（內容一字不改），過期句與 `outage_text` 都從它取。`demo_app._live_result` 第 932 行的對照（「需要確認（持續告警）」等）不動：那是燈號字，不是時段結果字。
- 理由：(1) 首頁「建議下一步」格與產線頁上方第二行，「過期」與「停送」會輪流出現在同一個位置，兩套字會讓人以為是兩種結果；(2) R0.4.1-b（P1 與 P2 之間第 0a 列，在本批之後）本來就要把過期句改成狀態表的時段結果字（「健康」→「未超標」、「待確認（單次超標）」→「單次超標」；GAP-R0.4.1 §3.9、§4.3 的 R1.1.2.3 列），共用一個常數，0a 只改一處、兩句一起換，不會漏改。
- 不採「現在就用 0a 的字」：狀態表與圖例（R0.4.1-a、-b）都還沒做，畫面上會同時有三套字（過期句「健康」、首頁狀態欄「未觸發告警」、停送句「未超標」）。

**補-2 顏色**

- 擇定：**灰**，不新增任何色碼：
  - 首頁狀態欄：不改。`pg-status data_unavailable` 在 `frontend/assets/workbench.css` 已經是灰（字 `#4b5a6b`、底 `#e9edf2`，和 R0.4.1 狀態表「無法判斷」同一個色調）。
  - 產線頁上方摘要第一行（`fleet._deferred_view`）：用這個函式本來就依狀態取的 `_STATUS["data_unavailable"]` 的色（`#888`，灰；`fleet.py` 第 25 行）。
  - 「完整趨勢與逐段證據」的摘要句（`demo_app._live_result`）：停送時改用 `_fleet._STATUS["data_unavailable"][1]`（同一個灰；`demo_app` 第 38、46 行已 import `fleet as _fleet`）；不是停送的其他非紅綠狀態照舊 `#b26a00`。
  - 兩處理由那一行：照舊（`fleet` `#946200`、`demo_app` `#b26a00`）。
  - 首頁狀態欄下的「停送前：持續告警」：`wb.RED`（`#b42332`，狀態表的告警色）。
- 理由：(1) 使用者的用字就是灰：`decisions_log.md` Q2 (a)「首頁變灰」、`trial_first_plan.md`「使用者已裁決」第 2 條「R1.1.2.3-a 停送變灰」，本檔 §0 第 2 點、§9 也是對使用者說「變灰色」；(2) §3.3 的 `demo_app` 列與 §3.4-D 寫「顏色同『無法判斷』（橘）」只對 `_live_result` 成立——`_deferred_view` 的「無法判斷」現在就是灰，那句寫錯了；(3) 這套程式裡琥珀／橘是「待確認、單次超標、要注意」，「現在狀態未知」用它會讀成待確認；R0.4.1-a 會把「無法判斷」定成灰，`#b26a00` 在它的退役色清單裡，現在用橘、15b 又要改一次。
- 代價：`_live_result` 裡停送是灰、其他「無法判斷」仍是橘，到 R0.4.1-a（交接 README §2.2 第 15b 列）統一。`#888` 對白底約 3.5:1（計算值，低於 4.5:1），是 `fleet` 現有「無法判斷／過期」的顏色，不是本批新加的退步，由 R0.4.1-a 換掉。

**補-3 狀態字與理由句的開頭**

- 狀態欄字樣：`wb.STATUS_LABELS["data_unavailable"]`「無法判斷」，不加變體（不寫「無法判斷（資料停送）」）。理由：GAP-R0.4.1 §3.2 定案停送的主狀態仍是 `data_unavailable`，原因代碼 `data_outage` 由 R0.4.1-c 登記；交接 README §2.2 A5 與計畫 §3.3 第 5 步都寫「狀態顯示『無法判斷』」。產線頁分頁列讀同一個狀態，不改。
- 理由句：§3.4-A 兩個範本都以「資料停送：」開頭，一字不改。首頁「建議下一步」格與產線頁兩處用 `shown_time` 的寫法（補-6）；`stream_asset` 回的 `unavailable_reason` 是 `_short` 的寫法，給本批沒改的讀者（產線卡，見「對照時發現的」第 2 點）。

**補-4 `_track_outage` 的呼叫與回傳**

- 呼叫：`_process_line` 第 565 行改成 `_collect(c, binding, key=key, ref=ref, eff=eff)`（三個必填的關鍵字參數；`_collect` 沒有別的呼叫者，`grep` 確認）。`_collect` 的兩個出口（略過：第 650–657 行；真的收：第 676–683 行）都先把要回傳的 dict 組好（下稱 `out`），再 `out["outage"] = _track_outage(c, key, ref, eff, binding, info, out, skip=…)` 後回傳。`skip`＝`"down"`（第 643 行 `spec_id in c.down` 那一支）、`"backoff"`（第 645 行那一支）或 `None`，**只當參數傳、不寫進 `out`**（`out` 會整包存成線狀態的 `source`）。`skip="down"` 記 (`unreachable`,`unavailable`)；`"backoff"` 依 `info["last_error"]["code"]`（§3.1）。
- 回傳：**只回摘要**（不回事件本體），存在線狀態的 `source.outage`。五種形狀，鍵固定、不多不少：
  - **S1 停送中**：`{"open": True, "id", "since", "since_kind", "last_data_ts", "last_data_kind", "detected_at", "cause", "cause_code", "threshold_minutes", "stop_gap_minutes", "interval_minutes"}`。值照事件本體：`cause`／`cause_code`＝`causes[-1]` 的 `kind`／`code`；三個數值＝`threshold` 的 `minutes`、`stop_gap_minutes`、`interval_minutes`（float）；時間是事件裡的 ISO 字串，不轉格式。這一輪讀不到游標（`info == {}`）時多一個 `"error"`（字同 S4）。
  - **S2 沒有停送中**：`{"open": False}`。**恢復的那一輪也回 S2**（不帶剛關掉的事件編號：畫面只需要知道現在有沒有停送中；已恢復的紀錄由 -b 讀表）。
  - **S3 門檻衝突、而且沒有停送中**：`{"open": False, "not_tracked": "stop_gap_conflict", "sample_seconds": float, "stop_gap_minutes": float}`，不論本輪有沒有收到新資料（-b 的資料來源卡據此寫「暫不記錄」）。已經有停送中時回 S1、不帶 `not_tracked`（收到新資料才關，§3.1）。
  - **S4 沒有停送中、本輪沒收到新資料、讀不到游標**：`{"open": False, "error": "這一輪讀不到資料流游標，停送無法判斷"}`。
  - **S5 接住 §3.1「錯誤處理」的四種例外**：`{"open": None, "error": f"{type(exc).__name__}: {exc}"}`，並 `log.warning`（含 `line_key`）；寫表在 `with c.con:` 裡，失敗時整筆回滾。
- 同一輪的判斷先後：有停送中 → 收到新資料就關（S2），沒收到就照 §3.1 決定要不要追加原因（S1）；沒有停送中 → 門檻衝突（S3）→ 收到新資料（S2）→ 讀不到游標（S4）→ 超過時限就開事件（S1）→ 其他（S2）。
- 理由：(1) `fleet._monitor_signature` 的 `light_now` 會帶 `data_outage`（＝S1 加 `before`，補-5），所以摘要只放開事件時固定下來的值，只在開、原因改變、恢復時變（T-OUT-11）；(2) `stream_asset` 只認 `open is True`：S4、S5 是「不知道有沒有停送」，就不改燈號（維持本批之前的行為），和 §3.1「降級、不讓這條線本輪失敗」一致；(3) `skip` 不存檔：線狀態不多一個每輪都會變、畫面又用不到的欄位。

**補-5 `stream_asset` 的停送分支**

- 位置：第 2147–2149 行（本輪 `error`／`config` 失敗）之後、第 2151 行 `if state == "alarm":` 之前。過期（第 2141 行）仍在最前，不動。
- 條件：`((body or {}).get("source") or {}).get("outage")` 的 `open is True`，而且燈號狀態是 `alarm`、`pending`、`healthy`、`unavailable`、`none` 之一（`contract`、`stop_gap_conflict`、`collect_only` 不套用）。
- 回傳：`{**base, "status": "data_unavailable", "unavailable_reason": outage_text(o, kind="reason"), "data_outage": o}`，其中 `o = {**摘要, "before": state if state != "none" else None}`。`base` 已有 `stream=True`、`health=None`、`alarm=None`、`pending=False`、`evidence_time`＝燈號的 `evidence_time`（停送前最後一段的資料時間）。**不回** `reentry_watch`、`reentry_watch_error`、`stop_gap_conflict`。
- 其他分支一字不改（過期句只改成從 `_VERDICT_ZH` 取字，字面相同）。

**補-6 `outage_text`**

- 簽名：`outage_text(summary: dict, *, kind: str, evidence_time=None, fmt=_short) -> str`。§3.3 寫的 `verdict=None` **不加**：停送前的字只有一個來源，由 `summary["before"]` 經 `_VERDICT_ZH` 取（呼叫端不能傳別的字進來）。
- `kind`（-a）：`reason`（§3.4-A）、`notice`（B）、`next_step`（C）、`headline`（D）；其他值拋 `ValueError`（程式錯誤，大聲失敗）。`record` 屬 -b。
- 時間：每個時間都寫成 `fmt(值) or "未記錄"`（`wb.shown_time(None)` 回 `None`、`_short(None)` 回「未記錄」，統一成「未記錄」）。數字用 `:g`。
- 字面照 §3.4-A～D，另定兩處：
  - `reason`、`since_kind == "last_arrival"`、`before is None`：「資料停送：{since} 起沒有收到新資料（最後一筆資料 {last_data}{cause_clause}）。現在的狀態未知。」
  - `headline`、`before is None`：「資料停送，目前狀態未知」（括號整段不寫）；`before` 有值時照 §3.4-D，`{evidence_time}` 由呼叫端傳。
- `fmt`：monitor 層（`stream_asset` 的 `unavailable_reason`、只收資料的線的 `notices`）用 `_short`；畫面層（首頁理由、`_deferred_view`、`_live_result`）一律 `fmt=wb.shown_time`。

**補-7 首頁 `workbench.overview`（第 2286 行）**

- 主按鈕：第 2322 行 `elif state == "stale":` 改成 `elif state == "stale" or a.get("data_outage"):`——同一個字「查看製程」、同一個去處（`ui-line`）。次要鈕「資料來源」的條件（第 2332–2335 行）不變，停送的線本來就符合。（→ A5 實作擇定（主代理 2026-10-15 接受）：主按鈕已到產線頁時不再加次要鈕「資料來源」，避免同 id 按了沒反應；見 §3.3 該列註記與 devlog 2026-10-15。）
- 建議下一步：`a.get("data_outage")` 時，那一格第一個元素用 `monitor.outage_text(a["data_outage"], kind="next_step")`，取代 `next_steps["data_unavailable"]`「先查資料來源與模型載入紀錄」。
- 同一格的理由（第 2354 行）：停送時改放 `outage_text(…, kind="reason", fmt=shown_time)`，不放 `unavailable_reason`（同一句的 `_short` 寫法，不重複）。其他元素與順序不動（「資料末窗 …」照舊出現）。
- 狀態欄：`a["data_outage"]["before"] == "alarm"` 時 `status_cell = html.Div([status_cell, html.Small("停送前：持續告警", style={"color": RED})])`，放在第 2340 行 `pending` 那段之後（停送分支 `pending=False`，兩者不會同時出現）。
- 「換線回來觀察中」：第 2342 行改成停送時不呼叫 `reentry_watch_note`（明寫，不靠 `stream_asset` 沒回那兩個鍵）。
- 不改：`STATUS_LABELS`、`line_priority`（停送屬第 1 組）、`status_summary`、`monitor_line_notes`。`monitor` 用函式內 import（照本檔第 1170 行既有寫法）。

**補-8 產線頁**

- `fleet._deferred_realtime`（第 47 行）多回 `"data_outage": asset.get("data_outage")`（`line_detail_data` 第 86、114 行兩個呼叫處都經過它）。
- `fleet._deferred_view`（第 487 行）：有 `data_outage` 時，第一行（第 495 行）的字改成 `outage_text(o, kind="headline", evidence_time=rt.get("evidence_time"), fmt=wb.shown_time)` 接原本的版本 `ver`，顏色與字級沿用這一行的 `col`（灰）與樣式；第 499 行那一行改放 `kind="reason"`（`fmt=wb.shown_time`，樣式照舊）；第 501 行「換線回來觀察中」停送時不放。
- `demo_app._live_result`（第 901 行）：`asset.get("data_outage")` 時，第 936 行的 `msg` 改成 `f"{title}：" + outage_text(…, kind="headline", evidence_time=asset.get("evidence_time"), fmt=wb.shown_time)`，第 937–938 行的顏色改補-2 的灰；第 959 行那一行改放 `kind="reason"`（樣式照舊）。第 910–915 行「還沒有任何評分段」的早退不改（那時 `before` 是 `None`，首頁與上方摘要照樣顯示停送）。
- **不改**：`_realtime_view` 的即時分支（第 455–458、469–470 行）與 `live_realtime`（第 264 行）——正式畫面唯一的呼叫是 `line_detail_data(…, with_timeline=False)`（第 903–904 行），只走 `_deferred_view`；它們只剩 `with_timeline=True` 的舊呼叫與單元測試，留給批次 19 清理（§3.3 寫「實作時若仍在用，照同一規則改」，查證結果是正式畫面沒在用）。產線卡 `_line_card`（第 365 行）也不改（見「對照時發現的」第 2 點）。

**補-9 人工放檔那一句**（計畫 §3.4 檢查點 2「人工放檔」通過標準、§3.7、§10）

- 擇定：**畫面不加**。寫在 (1) 本批的操作手冊段落（§3.4-F 首頁部分，「確認是計畫停機或大修，可以不處理」之後加一句：「人工放檔（把匯出檔手動放進資料夾）時，放完約『停機門檻＋自動監控間隔』（預設 35 分鐘）後出現這個是正常的；下一次放檔、收到新資料就恢復。」）；(2) 檢查點 2 的試用指南（計畫 §3.4 檢查點 2 的指南清單已列）。檢查點 2 的通過標準是「畫面的建議文字或指南至少一處」，(2) 就滿足。
- 理由：(1) 畫面要只對資料夾來源寫，摘要得多存一個來源種類（存檔多一欄）；不分種類寫，API 來源也會看到「人工放檔」；(2) 試點、正式上線的來源預期是持續匯出（API 或排程匯出），首頁常駐「…出現屬正常」會讓人習慣性忽略真的停送；人工放檔預期只在試用時發生，試用者手上有指南。**(2) 的前提 NOT VERIFIED**：試點的線會不會綁持續更新的來源是詢問單 Q-C12，還沒問到（計畫 §7.2 第 5 題、`decisions_log.md` 2026-10-14「複核後補列」）；若答案是試點只用人工放檔，(2) 不成立，改成首頁也寫（約 0.1 批，見下一點），並回報使用者。
- 想改成畫面也寫：約 0.1 批（摘要加來源種類、`next_step` 的 `no_new_data` 句加一句、T-OUT-13 加斷言）。

**補-10 改寫後的延遲黃字（§3.4-G）**

- 第 1505–1509 行的判斷照舊（資料時間落後超過停機門檻＋監控間隔），字改成 §3.4-G，**只在 `source.outage` 的 `open` 不是 `True` 時加**（S5 `open=None` 時照樣顯示：不知道有沒有停送，就不藏）。時間用 `_short`，數字用 `:g`。

**補-11 試用指南：本批不改**

- 照 TF-3 的前例（`specs/TF-3.md` §8.2：試用指南跟著交付節奏，留到檢查點 2）。本批在 `progress_log.md` 列「檢查點 2 指南待辦」：`docs/guides/restricted_network_trial.md` 第 280、974 行引用的舊黃字（改成 §3.4-G 的字，並接著說明約 35 分鐘後會變成停送）、停送的說明、人工放檔那一句（補-9）。計畫 §3.4 檢查點 2 的指南清單已經涵蓋，這裡只是把行號交過去。

**補-12 新字串交 UI-G5a 盤點**（交接 README §2.2 第 16 列「本批要盤點 A1～A9 新加的字串」）

- 本批 devlog 列出全部新字串：`outage_text` 的四種（§3.4-A～D，含原因子句與三句建議）、§3.4-G 延遲黃字、「停送前：持續告警」、操作手冊段落（§3.4-F 加補-9 那一句）、`deploy_guide.md` 那一句。
- 新字串照 §3.4 一律用「產線」；同一畫面的按鈕「查看製程」、標題「製程狀態」等到 UI-G5b 才統一，這段期間會混用（§4.1 第 16–17 列已預期）。

**補-13 既有測試受影響時**

- 時間基準照 §6 開頭六點。除 M20 之外，若有既有測試因為「注入的時間相隔超過時限、中間又沒有新資料」而開出停送，讓燈號或提醒的斷言失敗：先照 §3.1 判斷那個情境是不是真的停送——是，就改期望值並在測試寫 WHY；那條測試不是在測停送（例如退避），就把注入時間改到不超過時限並寫 WHY。兩種都列在 commit 訊息。**不准為了讓測試過而改 §3.1 的規則或 `stream_asset` 的判斷順序**（§6 開頭第 1 點的風險）。

#### 提前做的代價（計畫 §6 第 5 點要求寫進本節）

1. **依賴放寬**：上面 -a 小節的「依賴」寫「P1 全部完成（含 P1-6 B、C2、UI-G5b）」；改用同一小節的「提前的選項」（P1-6 C2 之後、UI-G5a 之前）。P1-6 B（`e6e693b`）、C2（`1966c88`）已完成；UI-G5a、G5b、P3-9-2 都還沒做。
2. **主按鈕字面**：G5b 之前是現在的「查看製程」；停送和過期共用那一支，G5b 改字時一起改，不另追。
3. **新字串由 G5a 再盤點一次**（補-12）。
4. **commit 不帶 `[verified]`**：P3-9-2（型別關卡轉綠）排在 P1 與 P2 之間；照 TF-3 的做法，mypy 淨新增 0 才 commit，commit 訊息寫明「未 [verified]：型別基線仍有既有錯誤（P3-9-2 處理）」。
5. **時程說法過時**：本檔 §0、§8.1-8、§10 第 11 項的「大概趕不上 11 月試點」已不適用：-a 在第一段，照計畫 §3.7 推估在檢查點 2（約 10/21～10/24，NOT VERIFIED）之前完成。
6. **檢查點 1（A4）在本批之前**：走查看到的是舊行為（停送時首頁沿用燈號＋舊黃字），屬預期，不記成缺口；停送由檢查點 2 驗。
7. **之後要對齊本批的批**（本批 commit 之後）：
   - A7 卡值批（R1.1.1.2-a，含 a2）：rebase 到本批之後；施工圖在本批 commit 後做一次相容核對（行號與判斷順序：過期 → 本輪失敗 → 停送 → 其他；GAP-R1.1.1.2 §4.3 已寫停送分支在它的 `unavailable` 之前；`_finish_stream` 的提醒也兩批同改，延後黃字只在 `source.outage.open` 不是 `True` 時加，補-10）。首頁主按鈕那一支（補-7）卡值批會再加自己的條件。
   - A8 b1（R1.1.1.2-b1，原 17g；`codex_readiness.md` 第 18 列點名）：照交接 README §2.2 A8 列在 A7 commit 後做相容核對；它的「宣告檔損壞時本輪不評分」與首頁琥珀提醒同樣落在 `stream_asset`、`overview`，判斷順序同上。
   - 15b R0.4.1-a：狀態表收停送的灰、「停送前：持續告警」的紅；重數狀態字與顏色（計畫 §6 第 6 點）。
   - 15c R2.1.1-e：同改 `stream_asset`，順序同上（它的 `other_product` 只在原本算出 `healthy` 時套用，`data_unavailable` 優先；GAP-R0.4.1 §3.2 對齊定案）。
   - 0a R0.4.1-b：只改 `_VERDICT_ZH` 一處（補-1）。
   - 0b -b（停送紀錄）：照舊在 A7 之後，欄位順序對齊 A7 的「儀表問題紀錄」（§4.3）。
   - R0.4.1-c：登記原因代碼 `data_outage`。
8. **行為驗證多一步**：綁定資料來源要走 TF-3 的紅框兩步（展開看後果、填姓名，再按紅色按鈕）。

#### 與 TF-1～TF-3 改過的程式的交界（對照 `324026c`）

- 計畫 §6 第 5 點寫「它和 TF-3 都改 `workbench.py` 與產線頁上方摘要（`fleet`）」，**與事實不符**：`git show --stat 324026c` 顯示 TF-3 改的是 `monitor.py`、`demo_app.py`、`data_sources.py`、`data_workspace.py`，沒有改 `workbench.py`、`fleet.py`。改這兩檔的是 TF-1（`884e788`：`workbench.direction_detail` 與 `triggered_props` 附近）與 TF-2（`090d65e`：`workbench.data_span` 附近、`fleet._model_info_view`），都是下鑽說法與建模期間的寫法，**不在**本批要改的 `overview`、`_deferred_view`、`_deferred_realtime`、`_monitor_signature` 裡。本節照 `324026c` 的行號寫（補-5～補-8），不必另外對齊。
- 本檔基準 `067e863` 之後，本批要改的函式有改過的只有：P1-6 B（`e6e693b`）改了 `_live_result`；C2（`1966c88`）改了 `_finish_stream` 的參數（加 `reentry_watch`、`reentry_watch_error`）並在 `stream_asset` 加 `_watch_fields`——§4.1 已預期（C2 先做）。（獨立檢查更正：原寫 `_finish_stream` 的參數是 P1-6 B 改的，`git show` 查是 C2。）
- TF-3 在 `monitor.py` 改的（`_workspace_scorer`、`_scorer_grades`、`_stream_line` 的評分鍵、`_changes`、`_epoch_note`、`_mark_text`）本批都不碰。執行時有一處交會：套用的線讀不到宣告的產品時，`_workspace_scorer` 拋 `ValueError`，`_process_line` 回 `_line_error(…, "config", …)`；這發生在 `_collect` 之後，所以停送事件照常寫進表。**但線狀態不是「保留上一輪」**（獨立檢查更正）：同一輪第 567 行 `_workspace_line` 已經用 `_finish_line`（第 1854–1865 行）把線狀態覆寫成 `mode="workspace"` 的版本，沒有 `source`、也沒有 `light`，`_line_error` 只改 `last`。所以這一輪 `source.outage` 整個不在（§8.1-9「保留上一輪的線狀態」對這條路徑也不成立），首頁走 `stream_asset` 第 2132–2135 行（`mode` 不是 `stream`），理由是「自動監控還沒有評過這條線收進來的新資料…」，不是「本輪沒有評分」；另有 `monitor_line_notes` 的紅字「自動監控：資料管理套用的版本無法讀取…」。狀態仍是「無法判斷」，不會沿用綠燈，所以本批不改；修好後下一輪 `_track_outage` 從表讀回停送中的事件，摘要照常出現。（這條路徑上首頁還會出現 `_workspace_line` 的「新資料不會即時評分」琥珀色小字（`_stream_line` 第 1303 行的過濾在這條路徑沒跑到），是 TF-3／D2b 既有行為，不屬本批。）
- TF-3 (b) 的「5 分鐘內不重算」：同一分頁下方「完整趨勢」最多 5 分鐘仍是事件開關之前的摘要句，上方摘要（60 秒簽名）已經變了；按 F5 就一致。任何燈號變化都是這樣（既有行為），本批不另處理。

#### 對照時發現、本檔其他各節沒寫的（照實告知；本批不改）

1. **產線頁頂端的全廠橫幅數字也會變**：`demo.assets_overview` 第 1931 行的 `n_placeholder` 把 `data_unavailable` 也算進「待建模／待啟用」。停送的線在產線頁橫幅會讓「監控中」−1、（告警線）「告警」−1、「待建模／待啟用」+1。這是所有「無法判斷」的線現在就有的行為（§8.1-2 只寫了首頁頂端）；R2.1.1-e 會把這一格改成「未監控」、R0.4.1-a 會重數。寫進本批 devlog 與檢查點 2 的已知限制。
2. **產線卡**（產線頁上方的卡片格，`fleet._line_card`）：停送的線顯示「○ 資料源不可得」「（資料源不可得）」，下一行才是「資料停送：…」的理由（`_short` 寫法）。原因是「連得上但沒有新資料」時，「資料源不可得」不精確。§3.3 沒有列這個函式；本批不改（產線卡的字由 R0.4.1-a 從狀態表重畫），檢查點 2 走查照實記。
3. `_collect_only_line`（第 686 行）的線狀態現在沒有 `notices` 這個鍵；本批只在停送中（S1）時加 `notices`＝[§3.4-B 的句子]，其他時候照舊不放（簽名在開、關時各變一次；T-OUT-8、T-OUT-11）。

#### 仍 NOT VERIFIED

1. 本節所有行號與「沒改過」的判斷：只讀 `324026c` 的檔案與 `git log`／`git diff`，沒有跑程式、測試或畫面。
2. 除 M20 外有沒有既有測試會因注入時間而開出停送：用注入時間跑自動監控的測試有 9 個檔；`test_monitor_stream.py` 讀過的兩段（第 555–569 行退避、第 632 行過期）推得不受影響，其餘沒有逐條讀。以 commit 前全套為準（補-13）。
3. 產線頁全廠橫幅數字的變化（上一段第 1 點）是讀程式推得。
4. `#888` 對白底約 3.5:1 是用 sRGB 公式算的，沒有在畫面量。
5. §10 原列各項照舊（第 11 項改看第一段進度，見「提前做的代價」第 5 點）。
6. 本節與本檔第二版都還沒有獨立複審（見本節開頭）。

### P3-10-G-R1.1.2.3-b 產線頁停送紀錄

- **範圍**：§3.3 表中 `data_sources.py` 列；§3.4-E；§3.4-F 補最後一句。
- **改動檔案**：`frontend/data_sources.py`、`src/health_index/deploy/monitor.py`（只加 `outage_text(kind="record")` 與 `monitor.outages`，若 -a 沒有先加）、`docs/operator_manual.html`、`tests/test_outage_events.py`（加 T-OUT-12）；重產 `docs/index.html`。
- **驗收測試**：T-OUT-12。
- **行為驗證**：瀏覽器（隔離資料、指定 port、自己的 PID）走：首頁停送中的產線 → 產線頁「資料來源」看到停送中的一筆（在「收資料」下面、不用點開）→ 恢復後重新整理，收合區看到已恢復的一筆（含補到／沒補到兩種字）；建模精靈的資料來源卡沒有這一段；60 秒自動刷新期間展開的紀錄不被收起。
- **依賴**：-a。
- **建議時機**：緊接 -a；如果真實產線都不綁即時來源（B 第 1 項），可以延後。

若想少一次全套測試與複審，-a、-b 可以合成一批（約 1.5 個 P1 一般批次）；建議分開，-a 是使用者會直接看到的行為，先做；-b 的清單只在有人去翻紀錄時才用得到。

---

## 6. 測試計畫（只測新增或改變的行為）

新測試全放 `tests/test_outage_events.py`，夾具沿用 `tests/test_monitor_stream.py` 的 `_env`、`_line`、`_write`、`_csv`、`_run`、`_local`、`_body`、`_set_gap`、`_rebound`（import，不複製）。每條 docstring 寫 WHY，回報註明「既有測試沒有覆蓋這一點」或差別。

**時間基準（每條測試都要照做；紅隊 A-1，§1.3 第二版探針實證）**：

1. 首頁、產線頁與 60 秒簽名的三個呼叫端（`demo._live_asset` L1746、`fleet._monitor_signature` L200、`demo_app._live_result` L1003）呼叫 `stream_asset` 都**不傳 `now`**，用電腦真實的現在判斷「過期」。夾具慣用的 `_local(...)` 是 2026-10-08，經過這些呼叫端一律先變「過期」，理由裡的「更新於 …」每輪不同。照字面寫的測試要嘛必紅、要嘛驗到過期分支；**最大的風險是實作者為了讓測試過，把停送排到過期前面**，正好違反 T-OUT-7(1)。
2. **直接呼叫 `stream_asset` 的測試**（M20、T-OUT-7）一律傳 `now=<最後一輪注入的時間>`。
3. **經過 `demo.assets_overview`／`wb.overview`／`fleet.line_signature`／`fleet` 產線頁／`demo_app._live_result` 的測試**（T-OUT-11、T-OUT-13、T-OUT-14、T-OUT-15）一律用「真實現在」推出的注入時間：R1＝現在−120 分（收到資料）、R2＝現在（開事件）、R3、R4＝現在＋1、＋2 分。探針確認 R1 早於綁定時間不影響收資料與評分。
4. 第 3 點的每條測試都加一句 `assert a["status"] != "stale"`（或比較簽名前先斷言不是過期），避免走錯分支還通過。
5. `since_kind=bound_at` 的情境（T-OUT-15）必須用真實時間：`binding["at"]` 是 `_now_iso()` 的真實時間，不吃注入的 `now`。
6. 只讀資料庫或線狀態、不經過上述呼叫端的測試（T-OUT-1～6、8、10）可以照夾具用 `_local(...)`。

**不重複的查證**（`git grep` HEAD，並逐條讀了相近測試的情境）：

- `git grep -n "last_new_data_at" HEAD -- tests` → 無：沒有任何測試用到「最後到達時間」。
- `git grep -n "outage\|資料中斷事件\|停送" HEAD -- tests` → 無。
- `git grep -n "ffill\|填補\|interpolate" HEAD -- tests` → `test_adapters_registry.py`、`test_temporal_safety.py` 測 `from_frame(impute=…)` 的函式庫行為；`test_demo.py:477` 只是造測試資料時用 `interpolate`。沒有結構掃描。
- **初稿漏查**：「收資料不補缺口列」已由 M2（L194）、M12（L423）守住（同一段程式 `_FileRound`→`_commit`→`tail_segments` 的同一個行為），所以初稿的 T-OUT-9b 刪除，改在 M2 加一行斷言（§3.7-2）。
- 其他相近的既有測試與差別：M3（每線門檻：資料時間缺口的評分行為，不涉及事件）、M12（連不上寫「暫時連不上」，不涉及事件）、M14（積壓分輪評）、C2（自動監控停了 → 過期，與「來源停了、監控照跑」不同分支）、M22（燈號讀已存分數）、L1 T-U12 兩條（沒有新資料的一輪簽名不變；情境沒有停送）、`test_monitor_stream.py::test_repeated_failures_back_off_and_say_when_the_next_try_is`（退避，不涉及事件原因）、E3／`_rebound` 系列（改綁後計數與待辦，不涉及事件）。

| 編號 | 情境與斷言 | WHY | 變異目標（拿掉或改錯要紅） |
|---|---|---|---|
| M20（改名、改期望值） | 改名 `test_m20_data_that_stopped_arriving_opens_a_stop_event_not_an_error`。第 0–59 分鐘、`_local(69)` 一輪；`_local(179)` 再一輪：本輪 `exit 0`、`last.ok` 仍為真；線狀態**沒有**舊字「沒有新資料」，也沒有 §3.4-G 的延遲黃字（停送中不顯示）；`source.outage.open` 為真、`last_data_ts` 是資料時間 00:59；`monitor.stream_asset(body, interval=5, now=_local(179))` → `status=="data_unavailable"`（並斷言不是 `stale`）、`health is None`、理由含「資料停送」 | docstring 保留原 WHY「這一輪不是失敗」；補改變的理由：來源停了，首頁不能再沿用停送前的綠燈（「不得沿用上一筆結果」「資料中斷的線主狀態不是健康」） | `stream_asset` 不看停送 → 紅；停送中照樣放延遲黃字 → 紅 |
| M2（加一行） | 原情境不變，加 `assert len(SourceCatalog(env.data).stream(line.binding["stream_id"], FEATURES)) == 90` | 補 WHY：R1.1.2.3 驗收句 3 在資料流層的明確證據——停機缺口內不能多出補出來的列 | 收資料時補缺口列 → 紅（原有斷言也會紅） |
| T-OUT-1 | M20 兩輪後 `monitor_outages` 剛好 1 件停送中：`id` 是 32 碼、`since`＝01:09、`last_data_ts`＝00:59 的資料時間、`detected_at`＝02:59、`threshold.minutes`＝35、`threshold.policy_version`＝目前參數表版本、`detected_ingest_run_id`＝該輪線狀態的 `last.ingest_run_id`、`causes`＝[`no_new_data`]；03:20 再一輪仍是 1 件、內容不變；直接 INSERT 第二件同一 `line_key`、`closed_at` 為 NULL 的列 → `sqlite3.IntegrityError` | 驗收句 1；探針證實現在什麼都不留；一條線同時只能有一件 | 拿掉 `_track_outage` → 紅；每輪開新件 → 紅；每輪改寫事件 → 紅；拿掉部分唯一索引 → 紅 |
| T-OUT-2 | 接著寫入第 180–239 分鐘、04:09 一輪：`recovered_at`＝04:09、`recovered_ingest_run_id` 有值、`first_data_ts_after`＝03:00（資料時間）、`data_gap_minutes`≈121、`recovery_stop_gap_minutes`＝30、`backfilled`＝false；再一輪不開新件 | 驗收句 2；沒補到要讓人知道那段沒評分 | 不關事件 → 紅；`first_data_ts_after` 取錯列 → 紅 |
| T-OUT-3 | 同 T-OUT-2 但補寫第 60–239 分鐘（資料連續）：`backfilled`＝true、`data_gap_minutes`＝1。另一例：停送開著時把這條線停機門檻改成 180，再寫入第 180–239 分鐘恢復 → `recovery_stop_gap_minutes`＝180、`backfilled`＝true（121 < 180，與切段同一個門檻） | 「停送了但資料後來補到」和「沒補到」對評分的意義不同；判斷要和時間線用同一個門檻，否則紀錄和趨勢圖矛盾 | `backfilled` 寫反或改用固定值 → 紅；改用開事件時的門檻 → 紅 |
| T-OUT-4 | 這條線停機門檻設 120：停送 110 分鐘不開、130 分鐘開（`threshold.minutes`＝125、`stop_gap_source`＝`line`）；另一條用全系統 30：40 分鐘就開。第三條宣告取樣間隔 3600 秒（欄位對應與契約的 `sample_seconds`）、門檻 30：停送 2 小時不開事件、摘要 `not_tracked=="stop_gap_conflict"` | 時限＝這條線的門檻＋監控間隔（Q1 (a)）；門檻衝突的線開關沒有意義 | 改用全系統預設 → 紅；漏加監控間隔 → 紅；拿掉衝突檢查 → 紅 |
| T-OUT-5 | 每輪都有新列進來，但資料時間落後本輪時間 3 小時：連續 5 輪都不開事件；線狀態有 §3.4-G 的延遲黃字（含「燈號是那個資料時間的狀態」），沒有舊字「沒有新資料」 | 原文「最後到達時間」；以資料時間判斷會把延遲誤當停送（Rule 7 擇一的理由）；延遲說明要講對 | 起算點改用 `watermark` → 紅；延遲黃字沒改字 → 紅 |
| T-OUT-6 | (i) 來源資料夾改名（連不上）超過時限：開事件、`causes`＝[(`unreachable`,`unavailable`)]；連續失敗進入退避、被略過的輪原因不變；資料夾改回但沒新資料 → 追加 (`no_new_data`)；寫入新列 → 恢復。(ii) 另一條線：在同一個檔尾端追加一列時間早於上一列的資料（`_check_order` 擋下，`data_invalid`，之後每輪同樣失敗）超過時限：開事件、`causes`＝[(`fetch_failed`,`data_invalid`)]，§3.4-B／A 的字含「收資料失敗」、**不含「連不上」**；退避略過輪仍記 `fetch_failed`（依游標 `last_error.code`） | 連不上、設定或資料錯也都是沒到達；原因要講對，才不會叫錯人（Rule 12） | 只在收資料成功時判斷 → 紅；所有失敗都寫成「連不上」→ 紅；退避略過輪一律記 `unreachable` → 紅；原因每輪覆寫、丟掉歷程 → 紅 |
| T-OUT-7 | 以實跑（M20 情境）得到的線狀態為底，改欄位後直接呼叫 `stream_asset(body, interval=5, now=…)`：(1) 停送中、`now`＝`updated_at`＋16 分 → `stale`；(2) 停送中、`last`＝`{"ok": False, "stage": "config", …}` → 理由是失敗原因、不是停送；(3) 燈號狀態 `stop_gap_conflict`（或 `contract`）且停送中 → 原本的訊息、`stop_gap_conflict` 欄保留、沒有 `data_outage`；(4) 停送前最後一段是持續告警 → 不是 `alarm`、`data_outage.before=="alarm"`、理由含「停送前最後一段：持續告警」 | 判斷順序：自動監控停了就不知道來源；評分本身失敗要先修；設定擋住的線要做的是修設定；告警線斷線不能維持紅燈假裝知道現況 | 調換任兩個判斷的順序 → 紅；丟掉 `before` → 紅 |
| T-OUT-8 | 沒有現役模型、只收資料的線：停送超過時限 → 開事件、`notices` 有 §3.4-B 句子（含「停機門檻 30 分鐘＋自動監控間隔 5 分鐘」）、首頁狀態仍是待建模 | 原文「每個來源」：還沒建模的線收資料停了，累積就停了 | 只對有模型的線判斷 → 紅 |
| T-OUT-9（初稿 9a） | 結構掃描與掃描器自我測試（§3.7-1）；另斷言 `src/`、`frontend/`、`tools/` 沒有呼叫端傳 `impute`。docstring 寫明「防止回退的警報線，正面證據是 M2、M12」 | 驗收句 3：常見的補值寫法一旦進產品路徑，偏移會被補值遮住（first_principle） | 在 `deploy/` 任一處加 `.ffill()` 或 `reindex(method="ffill")` → 紅；自我測試的寫錯原始碼漏抓任一種 → 紅 |
| T-OUT-10 | 舊 `catalog.sqlite3`（沒有新表）：`monitor.outages` 回 `tracked=False`（不是空清單＋tracked=True）；舊線狀態沒有 `source.outage` → `stream_asset` 結果與改版前逐欄相同；跑一輪後表存在 | Rule 12：還沒開始記不能說成「沒有停送」；升版不能改舊線燈號 | `tracked` 恆為真 → 紅 |
| T-OUT-11 | 依時間基準第 3 點：R2 開事件後連跑 R3、R4（沒有新資料）：`fleet.line_signature` 不變；開事件那一輪、恢復那一輪各變一次；每次比較前斷言不是 `stale` | L1 §2.5「沒變就不重畫」：停送文字若帶「已經 N 分鐘」或失敗次數，排程每輪重畫、展開的區塊被收起 | 摘要或理由加入經過時間 → 紅 |
| T-OUT-12（-b） | `source_card(where="fleet")`：停送中一筆在「收資料」那一行之後、**不在** `Details` 裡、紅字、含 §3.4-E 字句；已恢復兩筆（補到／沒補到）各自的 `gap_text` 在收合區；`recovery_note`；沒有紀錄、`tracked=False`、讀不到、門檻衝突四種狀態字句各不相同；`where="wizard"` 沒有這一段 | 停送要在產線頁一眼看到；讀不到不能寫成「沒有停送」 | 讀不到時顯示「目前沒有」→ 紅；停送中那一筆收進收合區 → 紅 |
| T-OUT-13 | 依時間基準第 3 點，首頁 `wb.overview(demo.assets_overview(...))`：停送中的即時線（停送前是持續告警）→ 狀態「無法判斷」、紅色小字「停送前：持續告警」、主按鈕與「過期」那一支同字同去處（`ui-line`）、次要鈕「資料來源」仍在、建議下一步是 `no_new_data` 那一句、理由用 `shown_time` 的寫法、沒有「換線回來觀察中」小字；`n_alarm` 不算它、`status_summary` 的「資料待確認」算它；資料夾改名後建議下一步換成 `unreachable` 那一句；另一條沒有停送的 `data_unavailable` 線維持「檢查資料與模型」；斷言兩條都不是 `stale` | 停送時「檢查資料與模型」去監控設定是繞路；建議要依原因；告警線斷線不能被灰色蓋過；全廠數字的變化是已告知使用者的行為 | 把所有 `data_unavailable` 都改成這個按鈕 → 紅；拿掉紅字 → 紅；建議不分原因 → 紅（→ A5 實作擇定（主代理 2026-10-15 接受）：主按鈕已到產線頁時不再加次要鈕「資料來源」，避免同 id 按了沒反應；見 §3.3 該列註記與 devlog 2026-10-15。） |
| T-OUT-14 | 依時間基準第 3 點：`fleet._deferred_view`（產線頁上方）與 `demo_app._live_result` 在停送中的摘要句是 §3.4-D（「資料停送，目前狀態未知（停送前最後一段：…」），不是「最後一段：○ 資料源不可得」「最後一段 無法判斷」 | 最後一段其實判得出來，現在不知道的是「目前」 | 拿掉任一處的分支 → 紅 |
| T-OUT-15 | 用 `_rebound` 改綁到另一個資料夾、真實時間：(1) 停送開著時改綁 → 事件繼續開著，新資料流收到資料後恢復、`recovered_stream_id`＝新資料流；(2) 改綁時沒有停送、之後新資料流一直沒資料超過時限 → `since_kind=="bound_at"`、`since`＝改綁時間、`last_data_kind=="before_rebind"`、`last_data_ts`＝舊資料流水位 | 改綁會換資料流，一件停送可能跨兩條；改綁後的線不能少了「最後資料時間」（R4.1.1） | 改綁時把事件關掉 → 紅；`last_data_ts` 取 `continues_from_ts` 或留空 → 紅 |

既有測試預期會受影響、要改期望值的只有 M20（`git grep` 讀線狀態 `notices` 的測試只有它依賴舊字句；`tests/test_ingest_*.py`、`test_monitor_collect.py` 裡的「沒有新資料」是收資料那一行的字，本設計不改）；首頁列文字類測試是否有連帶影響 NOT VERIFIED，以 commit 前全套為準（batch_protocol §3）。

P3-10 證據帳對應：驗收句 1 → T-OUT-1（＋M20）；句 2 → T-OUT-2、T-OUT-3；句 3 → M2（加的斷言，資料流層正面證據）、M12、T-OUT-9（結構警報線）；statement「追蹤最後到達時間」→ T-OUT-5；R4.1.1、R3.3.1（即時線）→ M20、T-OUT-7、T-OUT-13、T-OUT-14；宣告時限（R0.5.1）→ BLOCKED 直到 P3-8 定數字；現場見證 → P3-8。

---

## 7. 成本（Rule 6）

實測（§1.3；開發機、本機磁碟）：

| 動作 | 次數 | 實測 | 估計影響 |
|---|---|---|---|
| 讀資料流游標（`stream_info`；`_collect` 本來就在收資料前讀一次） | 每輪每條綁來源的線 0 次 | — | 不增加 |
| 查這條線有沒有停送中（部分唯一索引） | 每輪每條綁來源的線 1 次 | 0.04 ms（表內 5,000 筆） | 可忽略 |
| 門檻衝突檢查 | 每輪每條綁來源的線 1 次 | 數字比較（讀資料來源設定只在契約沒有 `sample_seconds` 時） | 可忽略 |
| 寫事件（開、原因改變、恢復） | 每件 2～3 次 | 8.0 ms（含寫檔同步） | 一件約 25 ms |
| 恢復時讀一列取第一筆時間 | 每件 1 次 | 未單獨量（同 `frame` 讀 1 列，估計 < 1 ms，NOT VERIFIED） | 可忽略 |
| 改綁後開事件時讀前一條資料流水位 | 每件最多 1 次 | `stream_info` 0.47 ms | 可忽略 |
| 產線頁讀最近 20 筆 | 每次開資料來源卡 | 0.08 ms | 可忽略 |
| 首頁 `stream_asset` 多一個判斷 | 每條即時線 | 字典判斷 | 可忽略 |

- 20 條綁來源的線：每輪多不到 20 ms；預設監控間隔 5 分鐘、本輪時間預算 2.5 分鐘，不構成節拍風險。網路磁碟上的寫入成本 NOT VERIFIED（P3-8）。
- 儲存：每件約 0.5～1 KB。正常一條線一個月幾件；最壞是「每小時整批匯出」的來源配 Q1 (a)：每條線每天 24 件、一年約 8,760 件，20 條線約 17.5 萬件、約 175 MB，查詢有索引不受影響。這種情況表示來源節奏和時限不合，**要改做 Q1 (b)，不是調大停機門檻**（§9）。暫不設保存期限（R1.2.1 作業規定）。
- 沒有重指標；不需要降採樣或改離線。

---

## 8. 風險與禁止事項

### 8.1 風險

1. **整批匯出的來源反覆開關**（Q1 (a) 的代價）：匯出間隔大於「停機門檻＋監控間隔」時，每批之間都會記一件停送，首頁那條線每批之間變灰（每小時一批時約 25 分鐘），告警中的線每小時掉出「需要確認」那一組。處理：改做 Q1 (b)。**不要調大停機門檻**：那會讓較長的真停機被當成掉筆、連續告警跨過停機繼續累計、「停機後回來」不再判定（使用者 P0-8-Q1、P1-6 Q-R2 的決定都跟著變）。真實來源的匯出方式未知（Q-M4、P3-8）；使用者說過「實際只能用文件檔案」，定期匯出檔可能就是真實情況。
2. **告警中的線斷線**：首頁從「需要確認」那一組（第 0 組）移到「無法判斷」那一組（第 1 組，仍在待確認之前）；狀態欄有紅字「停送前：持續告警」，待辦照舊開著、件數照算。**全廠頂端「製程告警」數字減 1、「資料待確認」加 1，`plant_status` 可能從告警變成資料待確認**（`n_alarm` 只數 `status=="alarm"`）。斷線最常發生在擾動的時候（first_principle），這正是頂端數字最受注意的時候。這是「不得沿用上一筆結果」的直接結果，已在 §9 告知。
3. **恢復時間是「發現」時間**：精確度一輪；自動監控停過時更不準，畫面照寫（§3.1）。
4. **本機時鐘**：到達時間用執行自動監控那台電腦的時鐘；時鐘被大幅調整時可能誤開或延後開。不處理，列入 P3-8 現場檢查（Windows 時間同步）。
5. **上游內插值看不到**：真實來源若回傳歷史庫的內插或保持前值的資料（`PISource` 說明裡的檢查表正寫著 X 取 interpolated），斷線時每輪照樣有新列，既不開停送、補出的值也進 T²／SPE。本設計的兩道防線（停送事件、結構掃描）都擋不到。交 P3-5／Q-M4（§4.3）。
6. **計畫停機、大修、不再更新的來源**：停送期間這條線一直灰色排在首頁第 1 組，沒辦法標成計畫停機（R1.1.3.2 限期），HEAD 也沒有「解除綁定」。綁到一次性匯出資料夾的線，升版後會一直是灰的。值班人員看久了可能習慣忽略灰燈。操作手冊寫明「確認是計畫停機可以不處理」；之後由 R1.1.3.2 的功能批評估要不要「暫停監看」。
7. **只對綁了來源的線有效**：真實產線若都走資料管理「套用」、不綁即時來源（`pending_decisions.md` B 第 1 項還沒有答案），這個功能在真實產線上不會被用到，驗收只能在模擬來源上做。
8. **試點時程**：照目前排程，-a 大概在 11 月試點之後（推估）。試點期間來源停了，首頁仍顯示停送前的燈號，只有一行黃字。
9. `_line_error` 路徑（本輪在收資料之後才出錯，例如套用版本讀不到）會保留上一輪的線狀態，`source.outage` 可能慢一輪；`stream_asset` 對 `error`／`config` 失敗先顯示失敗原因，不受影響；`source` 階段失敗的少見路徑可能顯示上一輪的停送摘要（下一輪更正）。

### 8.2 禁止事項

- 不改 `src/health_index/detectors/`、`health.py`、`runner.py`、`tail_segments`／`segment_ids`、停機門檻的語意與預設值、`benchmark.py`。
- 不在資料流或評分輸入補任何列或值；不新增 `impute`、`ffill` 之類的呼叫（T-OUT-9 守住常見寫法）。
- 不開待辦、不改 `incidents.json` 格式、不寄信（除非 Q2 選 (b) 並另做那部分設計）。
- 不新增判斷規則設定（除非 Q1 選 (b)）。
- 停送文字不得含每輪會變的內容（經過時間、連續失敗次數）；不得含「不會即時評分」；停送中不顯示延遲黃字。
- 畫面上不把新功能叫「資料中斷」（那個詞留給資料時間的缺口）。
- 不改既有表的欄位；只新增 `monitor_outages`。網頁只讀這張表。
- 實作與驗證遵守 README §4：不得動 `data/workspace/`（`catalog.sqlite3` sha256 `af899543…0f808f6e`）、`data/models`（必須不存在）、`%TEMP%\health_index_demo_models`、`C:\Users\Asus\.health_index`；任何 import `frontend.demo_app` 或建工作區的腳本先設 `HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR` 並 assert；伺服器用指定 port、只停自己的 PID。

---

## 9. 需要使用者決定的事（白話，依重要性）

先說明兩件事：

- 您 10/14 回答 P3-10 Q4 時，同意「資料中斷多久算中斷」這種數字屬於工廠與 IT 的作業規定，在 P3-8 部署時問現場與 IT。所以這裡**只問做法，不問數字**。數字問到之前，這一項的上線驗收標「等數字」，功能照常運作。
- 本項不需要動偵測數學，沒有那一類的題目。

### Q1 系統多久沒收到新資料，算一次「資料停送」？用哪一種做法算？

先講兩個數字的差別：

- **停機門檻**（您 10/06 定的，預設 30 分鐘、每條產線可另設）看的是「資料本身的時間」有沒有斷：相鄰兩筆資料差超過門檻，就當成停機，連續告警次數歸零。
- **停送時限**看的是「系統多久沒收到新資料」（收到的時刻）。
- 兩個數字看的是不同的鐘。來源每幾分鐘就送一次時，兩者差不多；但如果來源是「每小時整批送一次」，資料本身每分鐘一筆、沒有斷，系統卻每小時才收到一次。

- **(a) 建議：先共用停機門檻，再加一輪自動監控的間隔**（預設 30＋5＝35 分鐘；某條產線另設了停機門檻，就跟著它）。
  - 理由：少一個設定、少一段畫面；真實來源多久送一次還不知道（要等 IT），現在多一個設定也不知道要填多少；之後要改成 (b) 大約半批工作，不必重做。先共用是為了簡單，不是因為兩者相同。
  - 代價：如果真實來源是定期整批送、間隔比停機門檻長（例如每小時一個檔、停機門檻 30 分鐘），**每一批之間首頁那條產線會變灰大約 25 分鐘**，告警中的產線每小時會從「需要確認」掉到「無法判斷」，一年每條產線約 8,760 筆停送紀錄。到時候請改做 (b)。**不要用「調大停機門檻」來解**：那會讓真的停機不被切開、連續告警跨過停機繼續累計、停機後回來的那一段也不再特別判斷（您 10/06 和換線回來的決定都會跟著變）。P3-8 問到 IT 的匯出節奏時，會再跟您確認一次。
- **(b) 另外設一個「資料停送時限」**（全系統預設，每條產線可另設；改的時候要填姓名與理由，留紀錄）。
  - 適合：已經知道來源是整批送、或送的時間很不規律。和停機切段互不影響。
  - 代價：多一個設定與一段畫面，工作量約多半批；現在填的數字也只是暫定，一樣要等 P3-8 問 IT。

### Q2 資料停送要不要開成一件「待辦」？

- **(a) 建議：不開待辦**。停送記在這條產線的「資料停送紀錄」；停送中首頁那條產線變灰色「無法判斷」，寫明從幾點開始、建議找誰；恢復時自動記下恢復時間。
  - 理由：待辦是給「偵測到製程異常、要有人處理」用的，會算進誤報件數、處理時間這些主管數字。計畫停機時，如果資料匯出也跟著停（現場是不是這樣，要在 P3-8 確認），每次都會開待辦，大家會習慣性地按掉，反而讓真的異常被忽略。
  - 代價：停送沒有「負責人」，要靠有人看首頁（上線前會有書面巡檢規定，P3-10 的 N11-e）；之後寄信功能（P3-3）做好時，可以再決定要不要寄停送通知。
- **(b) 也開一件待辦**（種類「資料停送」、嚴重度「提示」，恢復時系統自動關案並註明）。
  - 代價：工作量多約半批到一批；主管數字、通知內容、待辦種類表都要多一種，並且要從誤報統計排除；計畫停機也會開。

### 不另外問、但請您知道的（可以推翻）

1. **停送中首頁燈號改成灰色「無法判斷」**，不再顯示停送前最後一次的綠燈或紅燈，理由裡寫停送前最後一段是什麼；原本是紅燈的線，狀態下面有紅字「停送前：持續告警」，待辦照舊開著。這是您核可的上線標準要求的（「資料中斷的線……主狀態不是健康」「無法判斷時……不得沿用上一筆結果」）。連帶地，**全廠頂端的「製程告警」數字會少算這條線、改算進「資料待確認」**——斷線常發生在製程擾動的時候，那時頂端的告警數字會變少，請不要只看頂端數字。
2. **畫面上叫「資料停送」，不叫「資料中斷」**：「資料中斷」在畫面上已經是指「資料本身的時間斷了（停機）」。兩件事常常不同時發生，用同一個詞會讓人以為系統算錯。
3. **舊黃字改寫、不刪**：現在那行「…已超過停機門檻沒有新資料」說錯了（資料有進來、只是時間標記落後也會出現）。改成「最新一筆資料的時間是…，落後超過…分鐘：燈號是那個時間的狀態」，停送中不顯示。資料時間落後很多時，燈號不會變灰（那不是停送），只有這行黃字提醒。
4. **計畫停機或大修時**，如果資料也停送，這條產線會一直灰色排在首頁前面；目前沒辦法把它標成計畫停機，也沒有「解除綁定」。綁到一次性匯出資料夾的產線會一直是灰的。之後由「干預事件」那一項（R1.1.3.2）處理。
5. **停機門檻不大於資料間隔的產線不記停送**（例如每小時一筆、門檻 30 分鐘）：這種線每兩筆之間都會被當成停送，紀錄沒有意義。有模型的線本來就要先設門檻才能評分，首頁已經引導去設；只收資料的線，產線頁「資料來源」會寫明「暫不記錄，請先設定停機門檻」。設好之後自動開始記。
6. **如果真實來源送來的是「內插補出來的值」**，系統會當成有收到資料，既不記停送，補出的值也會進入計算。這要在 P3-5 請 IT 改成送實際記錄值或帶品質旗標。

---

## 10. 不確定處（NOT VERIFIED 與查證方法）

| # | 內容 | 查證方法 |
|---|---|---|
| 1 | 資料流依資料時間遞增追加（本輪新列的第一列＝最早的新資料）：**讀程式確認**（`is_new = t > wm` L1859、`_check_order` 擋時間倒退、`_take_new` 每檔推進水位 L2052、API 回傳要求由早到晚 L728），未實跑恢復情境 | T-OUT-2 會抓到取錯列 |
| 2 | 除 M20 外沒有其他既有測試依賴舊黃字或首頁列的小字數量 | `git grep` 只找到 M20 讀 `notices` 的這句；首頁列整段文字比對的測試未逐條讀，以 commit 前全套為準 |
| 3 | 真實來源的匯出節奏（決定 Q1 (a) 會不會反覆開關） | IT 回覆 API 規格（Q-M4）、P3-8 現場 |
| 4 | 真實產線會不會綁即時來源（決定本功能在真實產線上有沒有用） | `pending_decisions.md` B 第 1 項 |
| 5 | 寫入成本 8 ms 是開發機本機磁碟；網路磁碟未量 | P3-8 |
| 6 | 備份包含新表：讀 `storage.py:backup` 確認用 SQLite 備份整個 `catalog.sqlite3`，沒有實際跑「備份→還原→事件還在」 | -a 行為驗證可加一步（選做） |
| 7 | 結構掃描的白名單完整：以 `git grep` 找到的位置推得（§1.2），AST 掃描尚未實作、未在 HEAD 上跑過 | T-OUT-9 第一次跑時若抓到白名單外的呼叫，停下回報，不自行加白名單 |
| 8 | 探針只跑檔案來源；API 來源的停送判斷走同一段程式，未實測 | -a 可用 `tests/test_ingest_api.py` 的假抓取函式補一例（選做，不列必要） |
| 9 | `_line_error` 在 `source` 階段的線狀態慢一輪（§8.1-9） | 讀程式推得，未實測 |
| 10 | 計畫停機時匯出是否也跟著停（Q2 (a) 理由的前提；PI／DCS 歷史庫停機時通常照樣記錄） | P3-8 問現場 |
| 11 | -a 趕不上 11 月試點：依 README §2.2 剩餘批數推估 | 依實際進度 |
| 12 | 時間基準探針只在 HEAD（沒有停送功能）上跑，證明的是「不會先落入過期、簽名在沒有新資料的輪不變」；停送分支本身要等實作後由 T-OUT-11、T-OUT-13 驗 | 實作時 |
| 13 | 改綁後讀 `predecessor_stream_id` 水位的做法未實跑 | T-OUT-15 |
| 14 | 第二版的修訂本身沒有再經獨立複審 | 主代理依 CLAUDE.md 決定是否再派一輪 |

---

## 11. 文獻（只引 `docs/literature_crossref.md`）

- 「資料中斷記成系統事件、恢復時記錄恢復時間」的做法：**NOT FOUND**（crossref 沒有對應條目）。本設計依需求原文與既有監控設計，不宣稱有文獻支持。
- 需求 first_principle「前值填補製造零變異，讓 T² 假性偏低、SPE 假性偏高」：**NOT FOUND**（crossref 沒有登錄這個說法；是需求本身的推理）。T² 與 SPE 本身的出處可引 crossref 已查證的 Nomikos & MacGregor 1994／1995、MacGregor & Kourti 1995（§2 第 2、5 維度，VERIFIED），但那些條目沒有登錄任何關於填補的結論，本設計不引申。專案內另有實測紀錄：`adapters/dataframe.py:from_frame` 說明寫紅隊實測中位數填補讓偏移段健康度約 +0.20——這是專案內部證據，不是文獻。
- 製程資料品質閘（L1 DQI_x）的出處：Huang & Cheng 2011，*IEEE T-SM* 24(3):445–454（crossref §1 引用 2，VERIFIED；定義為以 PCA 抽特徵、Euclidean 距離整合的資料品質指標）。它處理的是「有送來的資料品質好不好」，依 C8 屬 R1.1.1.2，不是本項；這裡只列出以免混淆。

---

## 12. 紅隊意見處理表

紅隊 A＝技術正確與相容（audit-the-audit），B＝現場落地與簡單性。兩位都判 APPROVE_WITH_CHANGES。「查證」欄是我自己對 HEAD 重查的結果（紅隊的事實主張先查證才採用）。

| 編號 | 等級 | 意見（摘要） | 查證 | 處理 | 改在哪裡 |
|---|---|---|---|---|---|
| A-1 | must | 測試沒寫時間基準：三個呼叫端不傳 `now`，夾具 2026-10-08 → 一律先過期、簽名每輪變；實作者可能把停送排到過期前面 | 讀 `demo.py` L1746、`fleet.py` L200、`demo_app.py` L1003 確認不傳 `now`；`stream_asset` 過期理由含「更新於」；**探針實證**（§1.3 第二版）：固定時間 → stale、簽名每輪變；真實現在推算 → 不過期、簽名不變 | **採用** | §6 開頭「時間基準」6 點；M20、T-OUT-7 傳 `now`；T-OUT-11、13、14、15 用真實現在、加 `!= "stale"`；§1.2、§1.3 |
| A-2 | should | T-OUT-9b 與 M2 重複（同一段程式同一行為），違反 batch_protocol §1 | 讀 M2（L194）：第 60 列新段、待確認、計數 1，補缺口列必紅；M12（L423）也守住 | **採用**：刪 T-OUT-9b；M2 加一行列數斷言並寫 WHY | §3.7-2、§6 表與「不重複的查證」、證據帳 |
| A-3 | should | 收資料失敗不只「連不上」，原因要依錯誤代碼分 | 讀 `SourceError` 說明（L113）與 `_collect`：代碼清單屬實；略過輪 `code="skipped"` | **採用並細化**：三類 `no_new_data`／`unreachable`／`fetch_failed`＋`code`。**與紅隊不同的一點**：紅隊寫「退避略過輪記 unreachable」，但退避可能是 `config`、`data_invalid` 連續失敗造成的，所以退避輪改依游標 `last_error.code` 分類；同來源本輪連不上的略過輪才固定記 unreachable（`c.down` 只在 `unavailable` 登記） | §3.1 虛擬碼、§3.2 `causes`、§3.4-A／B／C／E、T-OUT-6 |
| A-4 | should | 「不填補」說大了：(a) 掃描抓不到手寫補值；(b) `batch_dtw._prep` 手寫內插沒點名；(c) 上游 PI／API 內插值兩道防線都擋不到 | (a) 屬實；(b) 讀 L38–46 屬實，`git grep` 確認 deploy、frontend 不用 `BatchDTW`；(c) 讀 `PISource` L299 屬實 | **採用** | §0 第 5 點、§3.7-1／3、§2.2、§4.3 P3-5 列、§8.1-5、§9 第 6 點 |
| A-5 | should | Q1 理由把「資料時間」與「到達時間」兩件事說成一件；整批匯出時每小時開關；調大停機門檻有副作用 | 讀 `user_choices` P0-8-Q1（L539–）：調大門檻改變切段與計數；試算每小時一批：灰約 25 分鐘、每線每年 8,760 筆 | **採用**（與 B-2 合併）；並採「(a) 但等 IT 回覆再確認」的寫法 | §0、§9 Q1、§7、§8.1-1 |
| A-6 | should | 「資料中斷」撞名 | `git grep`：`reentry.py` L455、L880、`alarm_rule_note`、user_choices L57 都用「資料中斷」指資料時間缺口；「停送」HEAD 沒有人用 | **採用選項 (1)**（與 B-5 一致）：畫面一律「資料停送」 | 全文畫面用語、§0、§3.4、§8.2、§9 第 2 點 |
| A-7 | should | 門檻不大於取樣間隔的線每小時開關；`overview` 的門檻衝突判斷排在前面，與「主按鈕＝查看資料來源」衝突 | 讀 `overview` L2226 屬實；`stop_gap_conflict` 有宣告間隔時只比 `sample_seconds ≥ gap×60`（`sources.py` L175） | **採用建議**：門檻衝突的線不開事件（同一條規則，契約或資料來源設定的 `sample_seconds`）；`stream_asset` 停送分支也不蓋過 `stop_gap_conflict`／`contract` 狀態 | §3.1、§3.2 `not_tracked`、§3.3、§3.4-E、T-OUT-4、T-OUT-7(3) |
| A-8 | should | `stream_asset` 判斷順序沒寫死 | 讀 L1972、L1978、L1982 | **採用** | §3.3 `stream_asset` 列、T-OUT-7(2) |
| A-9 | should | 告警線斷線時全廠「製程告警」減 1、「資料待確認」加 1，設計只講排序 | 讀 `demo.py` L1897–1901、`workbench.status_summary` L891 屬實 | **採用揭露**；可選的「其中 N 條停送前是告警」**不採**：列內已有紅字（B-8），頂端再加數字是投機功能（Rule 2） | §0 第 2 點、§2.2、§8.1-2、§9 第 1 點、T-OUT-13 |
| A-10 | should | 事件沒記 `policy_version`；`monitor_runs` 只留約 14 天，長期回查要 `ingest_run_id` | 讀 `_settings` L700、`KEEP_RUNS` L82；`ingest.py` 沒有 `DELETE` | **採用**：`threshold` 加 `policy_version`、`stop_gap_updated_at`；開／關各存 `ingest_run_id` | §3.2、§3.6、T-OUT-1、T-OUT-2 |
| A-11 | should | `data_model_lifecycle.md` L457、`monitor_design_final.md` L364、L699 會和程式不符 | 三處原文屬實 | **採用**：-a 改寫 L457、另兩處加註「由 GAP-R1.1.2.3 取代」 | §5 -a 改動檔案 |
| A-12 | nit | 8 碼 16 進位編號碰撞機率約 59% | 試算 n≈8.8 萬、N＝2³²：1−e^(−n²/2N)≈0.59，屬實 | **採用**：`uuid4().hex` | §3.2 |
| A-13 | nit | `with con:` 不會在 SELECT 前開交易，「同一筆交易內查」不成立 | 讀 `_db` 用預設 `isolation_level`（舊式交易控制只在 DML 前隱式開交易），屬實 | **採用**：加部分唯一索引；文字改「monitor.lock＋部分唯一索引」 | §3.2、T-OUT-1 |
| A-14 | nit | 讀游標失敗回 `{}` 與「新資料流 None」易混；恢復時讀第一筆可能拋 `SourceError`／`OSError`／`ValueError` | 讀 `_stream_progress` L583–589、`stream_info` L1197（欄位一定存在） | **採用** | §3.1 虛擬碼與「錯誤處理」、§3.2 摘要 |
| A-15 | nit | 拿掉舊黃字後沒有任何延遲提醒，要告知 | 屬實（初稿 §9 只講好處） | **以 B-6 選項 (1) 取代**：改寫保留，不刪（見下方衝突 3） | §3.1、§3.4-G、§9 第 3 點 |
| A-16 | nit | 改綁後 `last_data_ts` 是 null，少了「最後資料 hh:mm」 | 讀 `_bind` L1044–1066：`continues_from_ts` 在舊資料流沒水位時會退成 `start_after` | **採用並改做法**：取 `predecessor_stream_id` 那條資料流的水位（不用 `continues_from_ts`，理由見 §3.1） | §3.1、§3.2 `last_data_kind`、T-OUT-15 |
| A-17 | nit | 判斷補到／沒補到用哪個停機門檻沒寫 | 切段用評分當下的設定（`_stream_line` 的 `gap`） | **採用**：用恢復那一輪的 `eff["value"]` 並存成 `recovery_stop_gap_minutes` | §3.1、§3.2、T-OUT-3 |
| A-18 | nit | ISO 文字排序遇時差寫法不同會錯 | 屬實（注入時間可能是不同時差寫法） | **採用**：`(closed_at IS NULL) DESC, rowid DESC` | §3.2 |
| A-19 | nit | `source_card` 也用在建模精靈（L2172） | 屬實 | **採用**：只在 `where=="fleet"` 顯示，寫理由 | §3.3、T-OUT-12 |
| A-20 | nit | M20 改期望值後函式名不符 | 屬實 | **採用**：改名，保留原 WHY | §6 M20 |
| A-21 | nit | §4.3 說裁決後「已裁定」、§9 說「暫定」，前後不一；建議 decided | 屬實（初稿不一致） | **一致化，但不採 decided**：依使用者 10/14 Q4 (a) 維持 `pending`／`operating_rule`（見下方衝突 1） | §1.1、§4.3、§9 開頭 |
| A-22 | nit | 同一列兩種時間寫法（`_short` vs `shown_time`） | 讀 `shown_time`（「2026-10-14 08:05（台灣時間）」）與 `_short`（「10/14 08:05」）屬實 | **部分採用**：`outage_text` 接 `fmt`，首頁、產線頁、資料來源卡用 `shown_time`；monitor 層存的 `notices`（只收資料的線 B 句、延遲黃字）沿用 `_short`，與其他所有監控提醒一致——全面改 `notices` 時間寫法超出本項（Rule 3） | §3.3、§3.4 開頭 |
| A-23 | nit | C2 的「換線回來觀察中」小字和停送並列沒處理 | `reentry_watch_note` 已在 HEAD（C1），C2 會給資料流線 | **採用**：停送中不顯示，理由寫明 | §3.3 overview 列、§4.1 第 15 列、T-OUT-13 |
| B-1 | must | Q1 請使用者決定「中斷時限」的值，與使用者 10/14 Q4 (a)（屬作業規定、P3-8 問現場與 IT）衝突，沒寫出來 | 讀 decisions_log L169、P3-10 §3.7 L536、Q4 第 3 點 L898：屬實 | **採用**：Q1 只問做法；數值維持 `pending`／`operating_rule`；刪「改成已裁定」；P3-8 列加「問 IT 匯出節奏」；§9 開頭一句白話 | §0、§1.1、§4.3、§9 |
| B-2 | must | Q1 (a) 理由與代價誤導：「同一件事」錯；「調大停機門檻」會傷核心偵測 | 同 A-5；user_choices 原話「實際只能用文件檔案」屬實 | **採用** | §9 Q1、§8.1-1、§7 |
| B-3 | should | 首頁會有兩顆去同一處的按鈕；「查看資料來源」承諾的位置到不了（資料來源是產線頁第三節） | 讀 `overview` L2238–2241、`detail_panel` L765–768 屬實；另查到產線頁最上面 `_deferred_view` 會顯示理由 | **採用最簡單改法**：主按鈕走「過期」那一支（不新增字串），保留次要鈕；產線頁最上面寫停送原因（§3.4-D） | §3.3、§3.4-C、T-OUT-13 |
| B-4 | should | 兩批中間狀態矛盾（首頁變灰但按鈕繞路、「最後一段 無法判斷」） | 屬實 | **採用**：§3.4-C、D 搬進 -a；T-OUT-13、14 跟著移 | §5 |
| B-5 | should | 「資料中斷」撞名，改叫「資料停送」 | 同 A-6 | **採用** | 同 A-6 |
| B-6 | should | 拿掉舊黃字後資料延遲沒有提示；選 (1) 改寫保留或 (2) 刪除並寫代價 | 讀 L1377–1381；新字句只含資料時間與設定值，只在新資料到達或改設定時變 | **採用選項 (1)** | §3.1、§3.3、§3.4-G、T-OUT-5、M20 |
| B-7 | should | 計畫停機、不再更新的來源、沒有解除綁定的代價沒講 | `git grep unbind\|解除綁定` 無結果，屬實 | **採用** | §2.2、§3.4-F、§8.1-6、§9 第 4 點 |
| B-8 | should | 告警線斷線後紅燈變灰，「停送前：持續告警」藏在小字最後面 | 讀 `overview` 既有「待確認：最後一段單次超標」做法 | **採用**：狀態欄紅色小字 | §3.3、§3.4-A、T-OUT-7(4)、T-OUT-13 |
| B-9 | should | 「建議下一步」格內時間太多 | 讀 `overview`（資料末窗）與 `monitor_line_notes`（收資料：已收到…）屬實 | **採用**：刪「（資料時間 {evidence_time}）」；保留 `{last_data}`（R4.1.1） | §3.4-A |
| B-10 | should | 建議下一步不分原因 | — | **採用**（三類原因各一句，與 A-3 一致） | §3.4-C、T-OUT-13 |
| B-11 | should | §0 漏了試點時程與「不綁即時來源就用不到」 | 讀 README §2.2 剩餘批數；decisions_log Q6 (a)；pending_decisions B 第 1 項 | **採用**；並在 §5 列出提前的選項（附代價） | §0、§5、§8.1-7／8 |
| B-12 | should | 停送中那一筆被收在收合區 | — | **採用**：直接放在「收資料」下面 | §3.4-E、T-OUT-12 |
| B-13 | nit | 掃描範圍限 `src/health_index/`；加 `method=` ffill 等；寫明只是警報線 | `git grep` 確認 frontend 只有預覽表 `.fillna("")` | **採用**；`merge_asof`、`scipy.interpolate` 一併加入。「正面證據是 T-OUT-9b」改為 M2（見衝突 2） | §3.7-1、T-OUT-9 |
| B-14 | nit | Q2 理由「計畫停機時資料也常常會停」沒查證 | 屬實（沒有現場出處） | **採用** | §9 Q2、§10-10、§4.3 P3-8 列 |
| B-15 | nit | §0 直接寫 R 編號；Q1 理由引用將被刪的黃字 | 屬實 | **採用**：§0、§9 改引白話原句；刪黃字那句 | §0、§9 |
| B-16 | nit | `backfilled`、`first_data_ts_after`、`data_gap_minutes`、`causes` 可先不做（Rule 2） | `causes` 是講對原因的必要欄位（A-3） | **不採**（見衝突 4）；`causes` 保留 | §0 第 1 點註明是附加資訊 |

**衝突處理（Rule 7，擇一說理由）**：

1. **時限的狀態：A-21 建議 `decided`，B-1 要求維持 `pending`。擇 B-1**。使用者 10/14 Q4 (a) 明說這類數字屬作業規定、P3-8 問現場與 IT；decisions_log 優先於設計。Q1 只決定「怎麼算」，不等於決定了數值。A-21 指出的前後不一致照樣修掉（兩處都寫 pending）。
2. **初稿 T-OUT-9b：A-2 要刪，B-13 把它當正面證據。擇刪除（A-2）**。它與 M2 是同一段程式的同一個行為，batch_protocol §1 禁止平行測試；正面證據改由 M2（加一行列數斷言）與 M12 提供，B-13 要的「掃描只是警報線、另有正面證據」照樣成立。
3. **舊黃字：A-15 只要求告知「之後沒有延遲提醒」，B-6 給兩個選項。擇 B-6 選項 (1)：改寫保留**。改寫和刪除的程式量差不多；舊字句錯在用詞（「沒有新資料」），它提醒的事（燈號是舊資料的狀態）是對的、有用的；刪掉等於拿掉一個能力再用文字道歉。這不違反 §3.1 的 Rule 7 擇一：停送判斷仍只用到達時間，延遲黃字回答的是另一個問題。
4. **補到／沒補到的欄位：B-16 建議先不做，A-17 建議改準。擇保留並照 A-17 改準**。理由：(1) 初稿唯一的前提「資料流依時間遞增追加」已讀程式確認（§10-1），不再是 NOT VERIFIED；(2) 兩位紅隊都指出「停送」與「停機」容易混淆，這幾個欄位正是唯一能告訴使用者「這次停送有沒有在趨勢圖上變成停機」的地方（§3.4-E 的 `gap_text`）；(3) 成本是恢復時讀一列、幾行程式與 T-OUT-3。§0 第 1 點註明它是附加資訊、不是上線標準要求的。
5. **主按鈕：初稿 §3.4-C「查看資料來源」與 A-7 的 T-OUT-13 修正都以它為前提；B-3 建議改走「過期」那一支。擇 B-3**：不新增字串、不新增捲動機制；產線頁最上面已經寫停送原因（§3.4-D），使用者按了就看得到。
6. **退避略過輪的原因：A-3 寫「記 unreachable」。部分採用**：退避可能由非連線錯誤造成，依游標 `last_error.code` 分類才講得對（Rule 12）。

---

## 13. 我漏的／我審錯的

**我漏的**

1. 測試的時間基準（A-1）。我自己的探針是直接呼叫 `stream_asset` 並傳 `now`，卻沒想到首頁、簽名、產線頁三個呼叫端都不傳；照初稿寫的 T-OUT-11、13 必紅，還可能誘導實作者把停送排到過期前面。
2. 初稿 T-OUT-9b 和既有 M2 重複（A-2）。「不重複的查證」只搜關鍵字（last_new_data_at、outage、ffill），沒有逐條讀相近測試的情境。
3. 使用者 10/14 對 P3-10 Q4 的裁決（B-1）。我讀過 P3-10 §3.7，知道「中斷時限」列為作業規定，卻在 Q1 請使用者決定數值、還寫「裁決後改成已裁定」，沒有告訴使用者這和他的決定衝突——違反「decisions_log 優先於設計」。
4. 收資料失敗的原因種類（A-3）。把所有 `ok=False` 寫成「連不上資料來源」，會把「本機資料夾設錯」「檔案時間倒退」說成來源停了（Rule 12）。
5. 「不填補」的範圍（A-4）：沒寫明掃描抓不到手寫補值；漏了 `batch_dtw._prep`；漏了上游內插值這個兩道防線都擋不到的情況。
6. 「資料中斷」已經在畫面上指資料時間缺口（A-6、B-5）。我在 §2.2 自己寫了「因資料中斷（停機）K 段未評分」，卻沒發現新功能用同一個詞。
7. 門檻衝突的線（A-7）：每兩筆之間都會開關一次；`overview` 的門檻衝突判斷排在主按鈕之前，和我寫的按鈕規則衝突。
8. 全廠頂端數字會變（A-9）；告警線斷線後紅燈被灰色蓋過、紅色資訊藏在小字最後（B-8）。
9. 稽核欄位（A-10）：沒記參數表版本；以為 `run_id` 永遠對得到 `monitor_runs`，其實只留約 14 天。
10. 會和程式不符的三份設計文件（A-11）；沒排進改動檔案。
11. 首頁按鈕會和既有的次要鈕「資料來源」重複，而且「資料來源」在產線頁第三節（B-3）；兩批之間的中間狀態矛盾（B-4）。
12. 拿掉舊黃字等於拿掉延遲提醒，給使用者的段落只講好處（A-15、B-6）。
13. 計畫停機、沒有解除綁定的代價（B-7）；「建議下一步」格內時間過多（B-9）；建議不分原因（B-10）；停送中那一筆收在收合區（B-12）。
14. §0 沒告訴使用者試點時程與「不綁即時來源就用不到」（B-11）。
15. 改綁後少了最後資料時間（A-16）；補到／沒補到用哪個門檻沒寫（A-17）；排序（A-18）；精靈也用資料來源卡（A-19）；M20 函式名（A-20）；`reentry_watch_note` 並列（A-23）。
16. **修訂時自己發現、紅隊沒提的**：
    - 產線頁最上面的 `fleet._deferred_view` 也寫「最後一段：{燈號}」（停送時會是「最後一段：○ 資料源不可得」），和初稿 T-OUT-14 修的 `demo_app._live_result` 是同一個錯；初稿 §3.3 還寫「不改 `fleet.py`」。已加進 -a 與 T-OUT-14。
    - 契約不符（燈號狀態 `contract`）的線，初稿的停送分支也會蓋過「契約不符」的原因；改成只在燈號是評分結果時套用（§3.3）。
    - 初稿 §10-1 標 NOT VERIFIED 的「資料流依時間遞增追加」其實讀程式就能確認（§1.2）。
    - 刪掉重建的產線會留下永遠「停送中」的舊事件；寫明照實留著、跨線彙總要排除（§3.2）。
    - 初稿把「改綁時事件延續」寫進規則，卻沒有任何測試；加 T-OUT-15。
    - `sources.py:PISource` 說明裡的檢查表（X 取 interpolated）本身就和 R1.1.2.3 衝突；交 P3-5 改寫（§4.3）。

**我審錯的**

1. Q1 (a) 的理由「同一件事不必有兩個數字」是錯的（A-5、B-2）：我在 §3.1 自己用 Rule 7 說明兩者是不同的鐘，給使用者的理由卻說成同一件事；代價的處理方法「調大停機門檻」會讓真停機不切段、連續告警不歸零、停機後回來不判定，傷到核心偵測。
2. §3.2「寫入前在同一筆交易內查」不成立（A-13）。
3. 8 碼編號當主鍵：用我自己估的最壞件數，碰撞機率約 59%（A-12）。
4. §4.3「已裁定」與 §9「暫定」前後不一（A-21），而且兩者都不對（應為待定，見 §12 衝突 1）。
5. §3.2 範例的 `stop_gap_source: "default"`：`policy.effective` 回的是 `line` 或 `global`，沒有 `default`。
6. §0 第 4 點「以後有人在程式裡加了補值會被測試擋下」說過頭（A-4、B-13）。
7. Q2 (a) 理由「計畫停機時資料也常常會停」是沒查證的推測，被我當成理由（B-14）。
8. §9 Q1 (a) 理由裡「現在畫面上的黃字提醒也是用這個時間」：那行黃字是本設計要改的東西，拿來當理由站不住（B-15）。
