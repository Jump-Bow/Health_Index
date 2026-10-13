# P3-7 時間線／首頁計算快取——設計（修訂稿）

- **狀態**：修訂稿（2026-10-14 第二版）。初稿經兩位獨立紅隊複審，一位看技術正確與相容，一位看現場落地與簡單性，兩位結論都是「修改後可採用」。本版逐條處理了他們的意見：處理結果見 §12，我自己漏掉或審錯的地方見 §13。紅隊提出的事實主張都先對照 HEAD 程式查證過，查證結果與紅隊說法有出入的，寫在 §13。
- **依據的程式**：HEAD `823e9dc`。初稿的量測在 `b56e010` 的 `git archive` 複本上做；兩者之間 `src/` **一字未改**（`git diff b56e010 823e9dc -- src` 為空）。`frontend/` 只差 UI-L2（分頁列、網址、`_fleet_detail` 多輸出 `line-asset`），本文量的評分路徑（`_run`、`_run_view`、`_dl_timeline`、`_home_metrics`、`_fleet_metrics`）L2 都沒改到。本輪的探針直接用 HEAD 的 `git archive` 複本。
- **使用者裁決來源**：
  - Q-3e-3（2026-10-07）：接受 tep 整段建模每段約 1.4 秒、慢機可能超過 2 秒上限而不開；「時間線／首頁計算快取」列為後續。
  - 10/6 Q3：加強檢查上限可調，修改有稽核。
  - P1-M6 已知限制：產線多時首頁耗時未量測。
  - UI-L1 已知限制：`run-key` 只記最後一份，A→B→A 會重算。
  - devlog 2026-10-10：鋼廠產線明細單獨約 80 秒，伺服器內超過 7 分鐘未返回。
  - 2026-10-14：先設計不需要外部資訊的 P3 項目。
- **量測**：
  - 全部在暫存複本與隔離資料夾做：`HEALTH_INDEX_DATA_DIR／MODELS_DIR` 指到自己的 scratchpad 目錄，腳本開頭 assert；示範資料用 `data/tep`、`data/steel`、`data/ccpp` 的唯讀副本；伺服器只用 port 8402，結束時只停自己的 PID。
  - 初稿的腳本與輸出在 `scratchpad\p3design\P3-7\scripts\`、`measure_*.txt`。
  - 本輪補了三個探針，放在 `scratchpad\p3design\P3-7-rev\`：`guard2.py` 是 T-CC8a 原型；`dynprobe.py` 是 T-CC8b 原型；`delayed_probe.py` 比對 P3-7-a 在化驗值晚到時是否逐位相同。
  - **主代理放進 repo 時**，請把兩處的 `.py`、`.txt` 複製到 `docs/handoff/designs/p3/experiments/P3-7/`。
  - 使用者資料未動（§8.3）。

---

## 0. 白話摘要（給使用者）

### 要解決什麼

1. **首頁每分鐘把每條線的燈號整個重算一次。**
   - 「固定資料」的線（示範線，以及用自家檔案建模、但沒有綁資料來源的線）資料不會變。停機門檻、模型沒改時，每次算出來的燈號都一樣，卻每 60 秒重算一次。
   - 實測 10 條線，每次刷新約 56 秒，幾乎等於刷新間隔（直接呼叫量 2 次，經伺服器量 4 次，範圍 54.8–58.2 秒）。
   - **這 10 條是刻意做來模擬「線很多」的情況。** 其中 8 條是同一份 tep 示範資料複製出來的，另加鋼廠、發電廠；10 條裡有 9 條在告警狀態，是最貴的情況。告警的線每次要多算幾段，健康的 tep 線估計只要約四分之一的時間。
   - 現在的示範只有幾條線，所以不是每次都要 56 秒。
2. **產線頁下方的完整趨勢要等很久，而且常常重算。**
   - tep 約 26–29 秒；鋼廠約 83 秒，在伺服器內實測 99 秒（各量 1 次）。
   - L1 已經做到「5 分鐘內回到同一條線不重算」。但換到別條線再回來（包括按瀏覽器上一頁）、匯出 CSV、開第二個分頁，都還是整個重算。
3. **鋼廠要 80 秒的原因（這次查出來了）：**
   - 約一半（42 秒）是評分本身。
   - 另一半（40 秒）是**重複計算**：每評一段，程式都從第一筆開始，把每筆化驗值「當時看不看得到」重新檢查一遍，資料越長越慢。
   - 這一半可以改成一次整批比較，**結果一模一樣**，鋼廠會降到約 48 秒。
4. **10/10「伺服器內超過 7 分鐘沒回應」**：原因是舊畫面每分鐘重算整條趨勢，越疊越多。這是由當時的程式推斷的，沒有用當時的程式重跑。10/11 已經改掉了。不過首頁在線很多時仍可能疊上去，這次一起處理。

量測時同一台電腦上還有其他程式在跑，數字可能偏高。細節見 §7。

### 對現場的效果（哪些線受益）

- **受益的線**：固定資料線，也就是示範線，以及用建模精靈拿自家檔案建模、**沒有綁資料來源**的線。
- **不受影響的線**：
  - 綁了資料來源的即時線：本來就讀自動監控存好的分數，不會重算。
  - 走「資料管理 → 套用」的線：讀封存的檢查報告。部署指南寫的是真實產線走這條路。
- **第一項「拿掉重複計算」只對有化驗值的模型有用。** 目前只有示範的鋼廠、發電廠受益；tep 資料短，影響很小。自家資料線在 P3-2 之前沒有化驗值，所以這一項現在主要是讓示範與走查變快。
- **燈號沿用、趨勢沿用這兩項在現場值多少，要看現場有幾條「用精靈建模、沒綁資料來源」的線。** 路線圖原本把這一項排在「產線數增加時」。設計本身不需要現場數字，所以先設計；但**什麼時候做**請您決定（問題 2）。P3-8 現場部署時會重新量測。

### 做完會怎樣

- **首頁、產線頁上方摘要、「切換其他產線」清單**
  - 第一次算完後，只要這條線的停機門檻、模型、資料都沒變，就直接沿用。
  - 原型實測 10 條線從 56 秒降到 0.5 秒（量 1 次）。原型沿用的範圍比正式做法大。
  - 正式做法每次還會重新確認「資料和模型還在不在」，並重算「換線回來觀察中」，**估計 0.5–1.5 秒（未驗證，實作時量）**。
  - 自家資料版本同時用到超過 4 份時，估計每條線再多約 0.3 秒。
- **完整趨勢與匯出 CSV**
  - 同一條線、同一個模型、同樣的停機門檻，第一次算完後再打開，通常都直接沿用。包括換線回來、按上一頁、開第二個分頁、匯出 CSV。
  - 原型實測：鋼廠從 83 秒變 0.1 秒，tep 從 26 秒變 0.05 秒（各量 1 次）。
  - 畫面會寫明是沿用的，例如：「13:20 算好（當時花了 47 秒）；這條線的停機門檻、模型、資料都和當時相同，直接沿用」。
  - 服務重開或暫存滿了被擠掉時，會再算一次，結果相同。
- **鋼廠第一次計算從 83 秒降到約 48 秒。** 這不是快取，是拿掉重複計算（原型量 2 次：47.8、49.3 秒）。
- **沿用的結果和重算的結果一樣**
  - 記住結果時用一把「鑰匙」，裡面包含模型檔內容、資料內容、停機門檻、驗收紀錄等會影響結果的東西。任何一項變了，就會重算。
  - 另有兩道檢查，確認被記住的計算不會偷看鑰匙以外的東西：一道掃描程式碼，一道在執行時記錄開了哪些檔。目前的程式兩道都通過。
  - **但這不能保證以後改程式的人不會繞過去。** 所以之後每一批改評分程式的，都要讓這兩道檢查維持通過。
- **不變的部分**：偵測數學、判斷規則、告警、待辦都不動；自動監控不用這個快取。

### 不會解決的

- **服務重新啟動後，第一次仍要算**，因為快取只放在記憶體裡。見問題 1。
- **每一段評分不會變快。** 快取省的是「同樣的東西算第二次」。
  - 慢電腦上如果加強檢查因為超過每段 2 秒上限而沒開，可以在「判斷規則設定」調高「加強檢查每段計算上限」。修改有稽核，而且只影響之後新建的模型。
  - 預設值由 P3-6 用現場電腦重新校定。這件事不需要因為快取另外做決定。

### 要花多少

- 共 3 批：1 個小批（a：拿掉重複計算），加 2 個中批（b：燈號沿用；c：完整趨勢與 CSV 沿用）。
- 問題 1 如果選建議的 (b)，「服務啟動時先算好」併進 b。
- 全部只放在記憶體，不新增存檔格式，不動偵測數學。
- 需要您決定 2 件事（§9）：服務重開後要不要先算好；這幾批什麼時候做。

---

## 1. 現況盤點（HEAD `823e9dc`）

### 1.1 相關檔案與函式

| 路徑:函式（行號約） | 現在做什麼 | 成本（§7 實測） | 後續批次會不會改到 |
|---|---|---|---|
| `frontend/demo_app.py:_home_metrics`（L286） | Input：`screen`、`events-refresh`、`registry-refresh`、`tick`（60 秒）、`home-search`、`home-filter`。每次都呼叫 `demo.assets_overview`（全廠） | 10 條線 56 秒／次；**在搜尋框打字、切篩選也整個重算** | P2-B5 加首頁批次區塊（不評分） |
| `frontend/fleet.py:_fleet_metrics`（L732，在 `register` 內） | 產線頁「切換其他產線」清單＋「下一條需要確認」。進產線頁與每個 tick 都呼叫 `fleet_overview`（全廠 `assets_overview`） | 與全廠首頁相同；和完整趨勢同時跑時實測 79 秒 | — |
| `frontend/fleet.py:_fleet_detail`（L771）→ `line_detail_data(with_timeline=False)`（L57）→ `assets_overview(only=pid)` | 產線頁上方摘要（L1）；L2 另輸出 `line-asset` 給分頁列 | 一條 tep 線 6.9 秒；鋼廠 0.6 秒 | L3（進行中）在產線頁加描述數字 |
| `frontend/fleet.py:_fleet_tick`（L756）→ `line_signature`（L203） | 每 60 秒只讀簽名，簽名變了才重畫摘要（L1） | 約 12 毫秒（L1 實測） | — |
| `frontend/demo_app.py:_run_view`（L2617）、`_RUN_FRESH_SECONDS=300`（L2592） | 完整趨勢的外殼：`run-key`（這條線＋這個模型）5 分鐘內不重算；**只記最後一份**；狀態列對所有線都寫「這份結果算於 HH:MM（5 分鐘內回到這條線不重算）」 | 命中時 0.0 秒（`no_update`） | — |
| `frontend/demo_app.py:_run`（L2448） | 固定資料線：`demo.score_timeline`（L2473）＋最嚴重窗 `demo.incident_detail`（L2495）。另有多條**提早返回**的路徑：沒有 bundle；即時線 `_live_result`（讀已存分數）；套用線 `_workspace_result`（讀封存報告）；製程已移除；判斷規則讀不到；模擬失敗；計算後發現使用版本找不到；計算期間被切到工作區版本 | tep 26–29 秒＋2.2 秒；鋼廠 83 秒＋0.5 秒；發電廠 10 秒 | P2-Q1～Q4 改 `_run` 的品質區與 `score_timeline` 參數；P2-G2 加 `g1_resets=`；P3-1-c 加 `events=` |
| `frontend/demo_app.py:_dl_timeline`（L2851） | 匯出 CSV：**再呼叫一次** `demo.score_timeline`（L2872），參數與 `_run` 相同。**沒有即時線的分支**：即時線的 `bundle` 照樣帶建模用的 `bundle_path`、`dataset`（`fleet.line_bundle` L153），所以即時線匯出的是建模資料的回播，與畫面上的已存分數不同（既有缺陷，§10）；匯出按鈕所有線都有（L746） | 同完整趨勢 | P2-G2、P3-1-c 加參數 |
| `frontend/demo_app.py:_detail`（L2677） | 點時間線某段時呼叫 `demo.window_detail` | 0.5–2.2 秒／次（只在點的時候） | P2-Q4（`stop_gap_minutes=`）、L3 |
| `src/health_index/deploy/demo.py:assets_overview`（L1670） | 逐線處理：即時線 → `_live_asset` → `monitor.stream_asset`（讀已存分數，M22）；套用線 → 綁定紀錄；**固定資料線 → `_score_current`** | 見上 | P1-6 C2 改即時線的「觀察中」（不走 `_score_current`） |
| `demo._score_current`（L1542） | 讀模型檔（`load`，驗指紋）→ `registry.build` → 停機門檻衝突檢查 → `_current_window`（L1513：先評最後一段，單次超標才補評前 k−1 段）→ `_reentry_watch_safe`（L1591） | tep 告警線 6.3–7.5 秒；鋼廠 0.4 秒；發電廠 0.1 秒 | P2 不改（已查 P2 定稿） |
| `demo.score_timeline`（L557） | 讀模型＋資料 → `run_replay` 評**全部**完整段 → 逐段算 SPE／T²／可信度、品質。只有模型有 Y 映射時（`bundle.y_health`，L619），才每段呼叫 `src.y_values_asof(s.end)`（L681）→ 換線回來判定 | 見 §7 | P2-Q1～Q4、P2-G2（`g1_resets=`、`_g1_annotate`）、P3-1-c（`events=`） |
| `demo.incident_detail`（L1029）、`_NO_DETAIL`（L1026） | 一次 `window_detail`。下鑽拋例外、**或排行為空**時，主因都寫 `_NO_DETAIL`＝「(見窗下鑽)」 | 0.5–2.2 秒 | — |
| `src/health_index/deploy/sources.py:FrameSource.y_arrivals_until`（L89）、`y_values_asof`（L115） | 判斷化驗值「游標當時看得到哪些」：用 **Python 迴圈逐列**比對可得時間。`score_timeline` 每段呼叫一次，總量約「列數² ÷ 窗長」 | 鋼廠 40.1 秒（584 次）、發電廠 2.5 秒 | P2-Q4 的化驗值累積比對會用到化驗值可見性 |
| `src/health_index/deploy/monitor.py:_static_line`（L708） | 自動監控的固定資料線：每個 epoch 呼叫一次 `score_timeline`（**不傳驗收紀錄**），逐段存進 `catalog.sqlite3` 的 `monitor_scores`；網頁**不讀**這份 | 一次 epoch＝一次完整趨勢的成本 | **P1-6 B** 把換線回來的原因一起存進分數；P2-G2 傳 `g1_resets` |
| `monitor.line_view`（L1927）、`stream_asset`（L1950） | 即時線（綁了資料來源）的燈號與趨勢讀已存分數，不重算（M22、C1） | 毫秒級 | P1-6 B、C2 |
| `src/health_index/deploy/workspace_datasets.py:_CACHE`（L52）、`_CACHE_MAX=4`（L53）、`_LOCK`（L57）、`data_dir()`（L94–97，讀 `os.environ`） | 既有的程序內快取：放解析後的自家資料版本，最近最少用的先擠掉，加鎖供 Dash 多執行緒共用 | 命中 0.03 秒；被擠掉後重讀＋sha256＋解析約 0.26 秒（L53 註解，10 MB CSV；XLSX 未量） | —（本設計照這個慣例做，Rule 11） |
| `src/health_index/deploy/policy.py`（L77–83） | `fwer_max_seconds_per_window`「加強檢查每段計算上限」：scope=model、0.1–60 秒、預設 2；修改有稽核；說明文字寫「調高會讓建模、回播、首頁刷新與排程都變慢」 | — | P3-7-b 改說明文字中的「首頁刷新」（§3.8） |
| `src/health_index/deploy/activation.py`（L352–353）、`frontend/workbench.py`（L1449） | 加強檢查因計算上限沒開時的補救與原因文字，分別寫「會讓時間線與首頁變慢」「避免回播、首頁刷新與排程卡住」 | — | P3-7-b 改文字（§3.8） |
| `frontend/fleet.py:line_detail_data(with_timeline=True)`（L57；`score_timeline` 在 L128） | 相容路徑（T-R14），正式畫面不用 | — | **P1「清理」批移除**；本設計不替它加快取 |
| `src/health_index/deploy/replay_workspace.py`（約 L521） | 資料管理「驗證」時呼叫 `score_timeline`（離線、封存報告） | — | 不在頁面路徑，本設計不碰 |

### 1.2 目前的資料流

```
首頁 _home_metrics（每 60 秒、搜尋、篩選）──┐
產線頁 _fleet_metrics（每 60 秒、進線）───────┼─→ assets_overview（全廠）─→ 每條固定資料線 _score_current（重算）
產線頁 _fleet_detail（進線）─────────────────┘   assets_overview(only=這條)─→ _score_current（重算）

產線頁 _run_view ─(run-key 5 分鐘、只記最後一份)→ _run ─→ score_timeline（重算）＋ incident_detail（重算）
匯出 CSV _dl_timeline ─────────────────────────────────→ score_timeline（重算；即時線也走這條，見 §1.1）

即時線（綁資料來源）：首頁、產線頁、趨勢都讀自動監控已存的分數（不重算）
套用線（資料管理套用）：讀封存的檢查報告（不重算）
自動監控（另一個程式）：固定資料線每個 epoch 算一次 score_timeline，存進 monitor_scores（網頁不讀）
```

### 1.3 目前缺什麼

1. 固定資料線的燈號沒有任何沿用：停機門檻、模型、資料都沒變，每分鐘照樣重算（§7.2：10 條線 56 秒／次）。
2. 完整趨勢只靠 `run-key` 記最後一份：A→B→A、瀏覽器上一頁（L2 規格 §5 行為驗證第 5 步已註明 A 會重算）、第二個分頁、匯出 CSV 都重算。
3. 同一份東西被兩個執行緒同時算時，沒有「讓後到的等先到的」：
   - 例如進產線頁時，`_fleet_metrics`（全廠）與 `_fleet_detail`（這條線）會同時算同一條線的燈號。
   - 實測兩份鋼廠趨勢同時算，各自從 83 秒拖到 124 秒與 160 秒（§7.4）。
4. 化驗值可見性的逐列迴圈，讓有化驗值的長資料趨勢慢一倍（鋼廠多花 40 秒）。

---

## 2. 目標與不做的事

### 2.1 目標

- **G-1** 固定資料線的燈號：這條線的停機門檻、模型、資料都沒變時，沿用第一次的結果；首頁、產線頁摘要、「切換其他產線」清單共用同一份。
- **G-2** 完整趨勢與 CSV（固定資料線）：同一份輸入只算一次。跨線來回、上一頁、多分頁、匯出都沿用。
- **G-3** 同一份輸入同時被要求時只算一次：後到的等先到的。
- **G-4** 拿掉化驗值可見性的重複計算（鋼廠 83 → 約 48 秒）。
- **G-5** **結果逐位相同**
  - 沿用的結果與重算的結果，`pickle` 位元組完全相同。
  - 前提是鑰匙涵蓋全部輸入。這個前提由兩道守門把關：T-CC8a 掃程式碼，T-CC8b 在執行時記錄開了哪些檔。另有測試逐位比對。
  - 失敗的結果（資料不見、模型讀不到）一律不沿用。
- **G-6** 畫面照實寫「這份結果幾點算好、算了幾秒、是不是沿用的」（Rule 12：不把舊結果寫成剛算的）。不經快取的路徑維持現行文字。

### 2.2 不做的事（留給誰）

| 不做 | 理由 | 留給 |
|---|---|---|
| 改偵測器數學、讓每一段評分變快（例如減少加強檢查的重抽樣次數） | CLAUDE.md 規定 `detectors/`、`health.py` 不動；那是判斷方法的改變 | 不做（若要做，另做設計並由使用者裁決） |
| 改「加強檢查每段計算上限」的預設值 | 快取不改變每段成本。這個上限本來就能在「判斷規則設定」調（policy.py L77，scope=model，修改有稽核，10/6 Q3） | P3-6 用現場電腦重校預設值 |
| 網頁讀自動監控存的固定資料線分數 | 理由見 §3.2：只有排程在跑才有；程式更新後會沿用舊程式的結果；存的欄位不夠畫完整趨勢 | 不做 |
| 自動監控使用這個快取 | 不同程式；固定資料線每個 epoch 本來就只算一次並存檔 | 不做 |
| 點時段下鑽（`_detail` → `window_detail`）的快取 | 只在點的時候算，每次的時段不同；0.5–2.2 秒 | 不做。UI-G4b（13a）若需要，沿用本設計的 `compute_cache.cached`，不另做一套 |
| 「時段逐窗分數查詢」介面（P3-1 §4.3 提到） | P3-1 只評事件那幾段，比整條時間線便宜；為它另做介面違反 Rule 2 | P3-1 維持自己的做法（§4；請主代理同步改 P3-1 那一列，§10） |
| `_dl_timeline` 即時線匯出的是建模資料回播（既有缺陷） | 不在本項範圍；不在 P3-7 默默修 | 交主代理排進 UI-W、P1「清理」或 P1-6 B（§10）。P3-7-c 只保證不把即時線的匯出寫成「與畫面同一份」 |
| 相容路徑 `line_detail_data(with_timeline=True)` 的快取 | 正式畫面不用，即將移除 | P1「清理」批 |
| 服務重開後也快（存檔） | 多一個要備份排除、清理、程式更新後要認得舊結果的資料夾；網路磁碟上的檔案鎖未驗證 | **問題 1** 選 (c) 才另做一份設計 |
| 首頁搜尋與篩選改成從已算好的總覽過濾 | 有快取後，每按一次只走一次命中路徑；是否夠快要看現場線數 | P3-8 量到太慢再拆 callback（UI 範圍，可交 UI-W 判斷；§10） |
| 現場電腦上的耗時與「最大產線數」 | 本機是 16 核桌機等級，現場電腦未知 | P3-8 照 §7.6 的方法重量；P3-10 R3.5.1 引用 |
| ccpp 示範線的兩個問題：自動建議正常段建模超過 20 分鐘沒完成；預設停機門檻 30 分鐘與每小時一筆的取樣衝突 | 量測途中順帶發現，與快取無關 | 主代理判斷交給 UI-W 走查或 P3-9（§10） |

---

## 3. 設計

### 3.1 總覽

| 層 | 做什麼 | 解決 | 批次 |
|---|---|---|---|
| 拿掉重複計算 | `FrameSource` 的化驗值可見性改成一次整批比較 | 有化驗值的長資料第一次計算：鋼廠 83 → 48 秒。自動監控、建模驗收、下鑽也一起受惠 | P3-7-a |
| 燈號沿用 | `demo._score_current` 的評分部分經 `compute_cache` 沿用；問題 1 選 (b) 時加上啟動預熱 | 首頁、摘要、切換清單每分鐘重算；服務重開後第一個看首頁的人要等 | P3-7-b |
| 完整趨勢沿用 | `_run`、`_dl_timeline`（固定資料線）的 `score_timeline` 與最嚴重窗下鑽經 `compute_cache` 沿用 | A→B→A、上一頁、多分頁、CSV | P3-7-c |

快取只放在網頁伺服器的記憶體裡（同一個程式、多個執行緒共用）。不新增任何存檔，不改任何既有檔案格式。

### 3.2 為什麼不直接讀自動監控已存的分數（固定資料線）

即時線已經這樣做（P1-M6、M22），而且做得對：資料流只增不改、每段只評一次，已存的分數就是唯一的結果。固定資料線的情況不同：

1. **只有排程在跑才有。** 自動監控要靠 Windows 工作排程器；示範環境與尚未設定排程的現場都沒有，網頁仍得自己算。既然「自己算」這條路一定要存在，快取它比另做一條讀取路徑簡單。
2. **程式更新後會沿用舊程式的結果。**
   - 自動監控的 epoch 只在「模型、資料集名稱、停機門檻、分段規則」改變時換新（`monitor._static_line` 的 digest），不含程式版本與資料內容。
   - P2（Q1～Q4、G2）會改時間線的欄位與品質判定。更新後，監控表裡仍是舊程式算的分數；網頁拿它來畫，就和「現在重新算」不同，違反 G-5。
3. **存的內容不夠畫完整趨勢。**
   - 監控呼叫 `score_timeline` 時沒傳驗收紀錄，所以每段的換線回來措辭是「未驗證」版本。
   - 時間線層級的欄位（`n_quality_unreliable`、`golden_yhat_mean`、`warnings`、`unconfirmed_segments`、`reentries`……）沒有存。
   - 要從已存分數重建，就等於另寫一份 `score_timeline` 的後段，兩份實作會漸漸不同（P0-9「三處一致」的教訓）。
4. **P1-6 B 正在改這份存放**（把回來段原因存進分數），同時改兩邊容易衝突。

結論：即時線維持讀已存分數；固定資料線用網頁自己的記憶體快取。燈號的「三處一致」由兩件事保證：同一個函式算；沿用的結果逐位相同。

### 3.3 快取模組 `src/health_index/deploy/compute_cache.py`（新檔）

放在部署層，因為燈號在 `demo._score_current` 裡用到。照 `workspace_datasets._CACHE` 的慣例：程序內、加鎖、最近最少用的先擠掉（Rule 11）。

**依賴方向是單向的。** `demo` 與 `frontend` 呼叫 `compute_cache`，`compute_cache` **不 import `demo`**。要快取的函式由呼叫端當參數傳進來，例如 `compute_cache.call(demo.score_timeline, ...)`。這樣沒有循環匯入，也不需要在執行時檢查函式有沒有被換掉（初稿的 `_original` 已刪除，理由見下方「既有測試」）。

**資料格式與存放**

- 一個 `Memo` 實例 `MEMO`，存放 `鍵（字串）→ (結果的 pickle 位元組, meta)`，其中 `meta = {"computed_at": ISO 時間（伺服器本機時間）, "seconds": 計算秒數}`。
- **存 `pickle` 位元組、不存物件**，理由有三：
  1. 每次取出都是 `pickle.loads` 產生的新物件。呼叫端改回傳的 dict（例如 `_run` 會寫 `tl["stop_gap_unbound"]`）不會汙染快取（原型實測沒有洩漏，§7.3）。
  2. 大小就是位元組數，上限算得精確。
  3. `pickle` 保留型別（tuple、numpy 純量、float 位元），「逐位相同」可以直接比位元組。

  `pickle` 只在同一個程式的記憶體裡進出，**不從磁碟讀 `pickle`**。從共用資料夾讀 `pickle` 等於執行別人放的程式（§8）。
- **上限**（暫定常數；不影響任何判斷，所以不放判斷規則設定）：
  - 總量 64 MiB。
  - 單筆超過總量的 1/4（16 MiB）就不存，照常回傳，計數 `oversize`，`meta["stored"]=False`。
  - 依據：燈號每筆約 365 位元組；趨勢在鋼廠 252 KB、tep 12 KB、發電廠 70 KB（§7.3）；下鑽每筆約 1 KB。64 MiB 約可放 250 份鋼廠大小的趨勢。
  - 燈號每 60 秒就被讀一次，一直排在「最近使用」的前面。除非一分鐘內有超過 64 MiB 的趨勢被打開，否則燈號不會被擠掉。
- **開關 `ENABLED = True`**（模組常數；正式執行一律開著）：
  - `tests/conftest.py` 加一個 autouse fixture 把它設成 False。這個 fixture 在函式內才 import `compute_cache`，排在 conftest 頂端設環境變數之後。
  - T-CC 測試用自己的 fixture 打開它。

**呼叫介面**

```python
class KeyUnavailable(Exception): ...   # 鍵算不出來（檔案讀不到等）→ 不經快取

def cached(kind: str, parts, compute, *, keep=None) -> tuple[object, dict | None]:
    """parts：零參數函式，回傳組鍵用的 dict（摘要在裡面算）。compute：零參數函式，真正的計算。
    keep：結果 → bool；為 False 就不存（例如下鑽的退路結果）。
    回傳 (結果（新物件）, meta)；meta 為 None＝這次沒經快取（ENABLED 為 False，或鍵算不出來）。"""

def call(fn, bundle_path, name, *args, keep=None, **kw) -> tuple[object, dict | None]:
    """fn(bundle_path, name, *args, **kw) 的沿用版，給 score_timeline、incident_detail 用。
    parts = {"fn": fn.__module__ + "." + fn.__qualname__, "model": file_digest(bundle_path), "name": name,
             "data": frame_digest(registry.build(name, **build_kwargs)[0].frame), "args": args, "kw": kw}
    build_kwargs＝kw 中不是 fn 具名參數的部分（依 inspect.signature(fn)；fn 本身也把 **build_kwargs 傳給 registry.build）。"""
```

- `parts()` 若拋出 `KeyUnavailable`、`TypeError`（參數不是 JSON 原生型別）、`OSError`、`ValueError`（`registry.build` 讀不到資料），這次就不經快取，直接 `compute()`。原本的錯誤處理照常進行，錯誤照原樣拋出。

**演算法：`Memo.get_or_compute(key, compute, parts_again, keep) -> (結果, meta)`**

```
with lock:
    命中 → 移到最新、hits+1、回傳 (pickle.loads(blob), meta+{hit: True, waited: False, stored: True})
    有人正在算同一個鍵 → 取得那個 Event（我是等待者）
    否則 → 登記 inflight[key] = Event()，由我來算
等待者：event.wait()，醒來後重新查一次
        有了 → 回傳 (新物件, meta+{hit: True, waited: True, stored: True})
        沒有（先到的失敗了，或結果沒存）→ 自己算
計算者（在鎖外）：t0 → result = compute()（拋例外就照拋，不存）→ blob = pickle.dumps(result)
                → same = (parts_again() == 算前的 parts)   # 計算期間資料檔或模型檔被換掉 → 不存
with lock（try/finally，一定執行）：
    keep(result) 為真、未超過單筆上限、same 為真 → 存入，擠掉超量
    移除 inflight、event.set()
回傳 (pickle.loads(blob), meta+{hit: False, waited: False, stored: 有沒有存})
```

- 計算時不持有鎖，長計算不會卡住其他執行緒；只有查、放、擠在鎖內（與 `workspace_datasets` 相同）。
- 「同一個鍵只算一次」不會鎖死：`compute` 裡不會再呼叫快取（燈號、趨勢、下鑽各算各的）。
- **算完再確認一次鍵**（紅隊 nit）：
  - 算前與算後各算一次模型檔與資料的摘要，不同就不存。
  - 成本是重讀一次資料與摘要：命中自家資料快取時約 0.03 秒，示範資料 0.01–0.1 秒，相對於 7–48 秒的計算可以忽略。
  - 燈號的 `frame` 就是計算用的同一個物件，所以只會重算模型檔摘要（約 1 毫秒）。
- `clear()`：清空全部。`stats()`：依 `kind` 分開列出條目數、位元組、hits、misses、waits、evictions、oversize、unstored，給工程師與 P3-8 量測用。

**鍵**

- `key_of(kind, parts) -> str`：先用 `_canon` 把 `parts` 轉成只含 JSON 原生型別的結構，再 `json.dumps(sort_keys=True, ensure_ascii=False)`。
- `_canon` 只接受 str、bool、int、float、None、list、tuple、鍵為 str 的 dict。
  - tuple 轉成 `{"__tuple__": [...]}`，與 list 分開，避免呼叫端傳 tuple 或 list 時拿到對方的結果。
  - 其他型別一律**拋 `TypeError`，這次不經快取、直接計算**，包括 ndarray、DataFrame、numpy 整數、自訂物件、鍵不是 str 的 dict。
- **為什麼不用初稿的 `default=repr`**：
  - 不同的值會得到同一把鑰匙：陣列與 DataFrame 的 repr 會截斷；`{1: ..}` 與 `{"1": ..}` 會撞鍵。
  - 帶記憶體位址的 repr 則永遠不命中。
  - 以上紅隊已用探針確認。
- 目前所有呼叫的參數都是 JSON 原生型別：字串、數字、None，以及驗收紀錄、標籤對照這類從 JSON 讀進來的 dict。
- json 的 float 寫法分得開 -0.0 與 0.0、1 與 1.0、True 與 1。
- `file_digest(path) -> str`：模型檔內容的 sha256，每次讀檔計算（0.5 MB 約 1 毫秒）；讀不到就拋 `KeyUnavailable`。
  - **用檔案內容、不用登錄的 `fingerprint_hi`**：指紋只涵蓋部分屬性。P2-Q3 的 `y_model_status`、P1-7 的 `applicable_products` 都「不入指紋」，卻會影響結果。
- `frame_digest(frame) -> str`：sha256（欄名與型別的 repr ＋ `pd.util.hash_pandas_object(frame, index=True)` 的位元組）。
  - 用**實際讀到的資料內容**，不用檔名或資料版本代號。示範資料檔被換掉、自家資料版本換成另一份、`build_kwargs` 不同，都會反映在內容上。

**既有測試：為什麼用開關，不用「函式被換掉就不經快取」**

初稿用 `__module__`／`__qualname__` 判斷函式有沒有被換掉，有兩個問題：

1. 擋不住 `functools.wraps` 包出來的計數器（wraps 會複製這兩個屬性）。
2. 既有測試也會換掉**下游**的函式，例如 `demo.poll_once`、`demo.run_replay`、`demo.registry.build`、`reentry.watch`，並在同一條測試裡用相同輸入呼叫兩次。只檢查四個被快取的頂層函式，看不到這些。

改用開關之後，所有既有測試（13 個檔 monkeypatch 了評分相關函式）的行為與 HEAD 完全相同。

- **代價**：既有的整合測試不會走到快取路徑。這部分由開著快取的 T-CC2～T-CC13 補足（§6），而正式執行一律開著。
- 子程序啟動的測試（`test_direct_ui_startup` 等）不經 conftest，快取是開著的：
  - 它們不會用同一份輸入重複評分，所以不受影響。
  - 預熱（問題 1 (b)）在空登錄上什麼都不做（T-CC12）。

### 3.4 鍵的內容與失效條件

**原則**：

- 被快取的計算，除了以下兩樣，不讀任何外部狀態（設定檔、事件檔、化驗值重設檔、登錄、待辦、資料庫、環境變數、時鐘）：
  - 模型檔：`bundle.load`。
  - `registry.build` 的結果。
- 這兩樣都以內容摘要放進鍵。
- `registry.build` 本身會讀環境變數（`workspace_datasets.data_dir()`，L94–97）與資料檔，這些影響都反映在資料內容摘要上。
- 這個原則由兩道守門把關：T-CC8a 是靜態閉包掃描，T-CC8b 在執行時記錄開檔。目前程式兩道都 0 處違規（§6）。
- 守門只能擋住它看得到的寫法（§8.2）。

| 快取 | 鍵包含 | 理由 |
|---|---|---|
| 燈號（`kind="lamp"`，只包 `_current_window(b, frame, w, stop_gap_minutes)`） | `file_digest(模型檔)`（代表 `b`）、`frame_digest(ds.frame)`（代表 `frame`）、實際用的窗長 `w`、停機門檻 | 正好是 `_current_window` 的四個參數。`_score_current` 其餘部分每次照算，包括門檻衝突檢查與原因文字、`pending`／`evidence_time`、「換線回來觀察中」及其中的門檻來源文字。這些都很便宜（合計 0.02–0.05 秒），而且依呼叫當下的情況而定，例如 C1 提示失敗時要寫明原因。留在快取外面，`_score_current` 輸出的每一行就不可能比現在舊 |
| 趨勢（`compute_cache.call(demo.score_timeline, …)`） | 函式名、`file_digest`、資料集名稱、`frame_digest`、**全部參數**：`window`、`compute_fwer`、`persistence_k`、`max_windows`、`stop_gap_minutes`、`stop_gap_source`、`line_name`、`acceptance`、`activation_mode`、`build_kwargs`，以及之後新增的 P2-G2 `g1_resets`、P3-1 `events` | 驗收紀錄與啟用方式決定換線回來的措辭（Q-R7）。全部參數都放進鍵，新增參數不必改快取；參數不是 JSON 原生型別時這次不經快取（慢，但不會錯） |
| 下鑽（`compute_cache.call(demo.incident_detail, …, keep=…)`） | 函式名、`file_digest`、資料集名稱、`frame_digest`、`start`、`end`、`tag_map` 的內容、其餘全部參數（P2-Q4 的 `stop_gap_minutes` 等） | `tag_map` 由 `_run` 從 `models/tags/<產品>.json` 讀進來當參數，所以內容會放進鍵 |

**失效條件（任何一項變了就重算）**

- 啟用新版本、回退、刪除版本（現役模型檔不同）。精靈預覽待啟用版本是另一個模型檔，所以是另一個條目。
- 資料內容（示範資料檔被換掉、自家資料版本不同）。
- 這條線或全系統的停機門檻、門檻來源。
- 驗收紀錄、啟用方式，以及 P3-1-c 傳入的 `events`、P2-G2 傳入的 `g1_resets`。
- 程式更新：記憶體快取跟著服務重開清空。

**不需要放進鍵、改了也不會讓快取結果過時的**

判斷規則共 6 項（policy.py）：

- 停機門檻：在鍵內。
- 加強檢查的兩項（比較樣本段數、每段計算上限）：建模時存進模型，只影響之後新建的模型；舊模型的結果不變。
- 驗收的兩項（最少時段數、誤報計法）：在 `_run` 裡依目前設定組成的提醒（`reentry_model_flags`、`_current_criteria`）屬於快取外面，每次照算。
- 自動監控間隔：與網頁的評分無關。

`_run` 裡其他依目前狀態組成的內容（待辦欄、自動監控說明、儲存空間提醒、使用版本檢查）也都在快取外面，每次照算。

**不快取的**

1. **失敗**：被快取的函式拋出例外。
2. **下鑽的退路結果**：主因為 `demo._NO_DETAIL`（「(見窗下鑽)」）。呼叫端用 `keep=lambda d: d["top_cause"] != demo._NO_DETAIL` 指定，直接引用常數，不複製字串。下鑽出錯可能是暫時的；排行為空時也會回這個字，同樣不存，代價只是下次再算一次。
3. **鍵算不出來**：模型檔或資料讀不到、參數不是 JSON 原生型別。這時直接走原本的路，原本的錯誤處理照常，P0-3「資料不見要明講」不會被舊結果蓋過。
4. **即時線與套用線**：本來就不重算。
5. **`ENABLED` 為 False**（測試）。

資料本身決定的「這一段無法判讀」（`status="unavailable"`）不是失敗，照存：同樣的資料每次都會得到同樣的結果。

### 3.5 燈號沿用（P3-7-b）流程

`demo._score_current` 只改兩行：把模型路徑存成區域變數，以及把 `s = _current_window(b, ds.frame, w, stop)` 改成經快取取得。以下全部不變：

- 簽名與回傳。
- 外層 `try／except Exception → data_unavailable`。
- **讀模型、讀資料、門檻衝突檢查的先後順序**。雙重故障時的原因文字與現在相同。
- 之後的 `pending`／`evidence_time`、「換線回來觀察中」。

```python
stop = _require_stop_gap(stop_gap_minutes)
try:
    path = os.path.join(models_dir, model_rec["path"])
    b = load(path)                                  # 不變（驗指紋；檔案不見→例外→data_unavailable）
    w = getattr(b, "window", None) or window
    ds = registry.build(...)                        # 不變（WorkspaceDataUnavailable 的 unavailable_reason 不變）
    conflict = ...                                  # 不變（衝突→unavailable_reason、拋例外；不會走到快取）
    s = compute_cache.cached(                        # ← 改動
        "lamp",
        lambda: {"model": compute_cache.file_digest(path), "data": compute_cache.frame_digest(ds.frame),
                 "w": w, "stop": stop},
        lambda: _current_window(b, ds.frame, w, stop))[0]
    ...                                             # 以下一字不改（unavailable 判斷、extra、_reentry_watch_safe、回傳）
except Exception:
    return None, None, "data_unavailable"
```

- `_current_window` 在呼叫當下才從 `demo` 的模組名稱空間取得。
- `_current_window` 拋例外時（例如「沒有可評分的完整段」）→ 不存、照拋，外層照舊變 `data_unavailable`。回傳 `status="unavailable"` 的 `WindowScore` 是資料本身決定的結果，照存；`_score_current` 照舊把它變成「資料不可得」。
- 命中時每條線仍要做這些事，以保住「資料或模型不見時一定明講」與 C1 提示的即時性：
  - 讀模型檔（0.02–0.06 秒）
  - 讀資料（示範資料 0.01–0.1 秒；自家資料命中 `workspace_datasets` 快取約 0.03 秒，被擠掉時約 0.26 秒）
  - 算兩個摘要（≤0.01 秒；50 萬列以上未量）
  - 算「換線回來觀察中」（0.01–0.04 秒）
- `assets_overview` 本身不改；`fleet_overview`、`line_detail_data(with_timeline=False)` 自動受惠。
- **實作第一步先量**（§10）：在隔離資料夾量兩種情況，都量兩次 `assets_overview`。結果寫進 devlog，並更新 §0 與 §7.5 的估計。
  - 一條自家資料（ws）線。
  - 5 條以上、各用不同資料版本的 ws 線（測 `workspace_datasets` 快取被擠出時）。
- **問題 1 選 (b) 時**，預熱（§3.9）也在這一批做。
- **同批改三處說明文字**（§3.8 最後一段）。有了燈號快取，「調高加強檢查上限會讓首頁刷新變慢」就不再成立，要改掉。

### 3.6 完整趨勢與 CSV 沿用（P3-7-c）流程

- **`frontend/demo_app.py:_run`**
  - 加關鍵字參數 `meta=None`，與 `_score_current` 的 `extra` 同一個慣例：呼叫端給 dict 就填入。位置參數與四個回傳值不變，既有約 30 處 `_run(...)` 呼叫不用改；唯一要改的是 T-U17 那一行（§6）。
  - L2473 改成 `tl, info = compute_cache.call(demo.score_timeline, bundle["bundle_path"], name, window=None, stop_gap_minutes=…, …)`，參數一字不改。
  - `_detail(p)` 改成 `compute_cache.call(demo.incident_detail, bundle["bundle_path"], name, p["start"], p["end"], tag_map=tag_map, keep=lambda d: d["top_cause"] != demo._NO_DETAIL)[0]`。
  - **只在最後正常回傳之前**寫入 `if meta is not None and info is not None: meta.update(info)`。所有提早返回的路徑一律不填，包括：沒有 bundle、即時線、套用線、製程已移除、判斷規則讀不到、停機門檻無法判斷、模擬失敗、計算後發現使用版本找不到、計算期間被切到工作區版本。這樣錯誤提示旁邊不會出現「沿用」或秒數。
- **`_run_view`**
  - `meta` 有內容時，狀態列用 §3.8 的新文字；`meta` 是空的，就維持現行那句不變。
  - `run-key` 與 5 分鐘不重畫的邏輯不變，避免切分頁時整塊重畫閃一下。
- **`_dl_timeline`**
  - 套用線的分支不變。
  - 新增 `live = _live_view(bundle)`，與 `_run` 同一個判斷。
    - 是即時線 → **HEAD 的路徑與訊息一字不改**：直接 `demo.score_timeline`，舊訊息。缺陷另報，見 §10。
    - 不是即時線 → `compute_cache.call(demo.score_timeline, …)`，參數與 `_run` 相同，所以看過趨勢再匯出會直接命中；匯出訊息改寫（§3.8）。
- 精靈預覽待啟用版本是另一個模型檔，自然是另一個條目。
- `_detail`（點時段）不改。

### 3.7 化驗值可見性改成整批比較（P3-7-a）

`FrameSource.y_arrivals_until(cursor, *, as_of=None)` 的語意、回傳型別（`list[tuple[int, float]]`）、錯誤訊息全部不變，只把逐列迴圈換成：

```python
# cutoff 的算法與 as_of 檢查一字不改（照搬現有程式）
rows = np.flatnonzero(np.isfinite(yv[:limit]))          # 只看有化驗值的列
if self._available is not None and rows.size:
    rows = rows[np.asarray(self._available[rows] <= cutoff)]
return [(int(i), float(yv[i])) for i in rows]
```

`y_values_asof` 改成直接用同一份 `rows` 填陣列；兩者共用新私有函式 `_visible_rows`。

- **為什麼只比有化驗值的列**：
  - 原本逐列比對時，沒有化驗值的列也會比時間，但結果被 `isfinite` 擋掉，不影響回傳。
  - 整批比較時若把這些列也放進去，會碰到一個邊界：資料時間有時區、可得時間全部空白（NaT、沒標時區）時，pandas 的整批比較會拋 `TypeError`；逐列比較只會得到 False（本機實測確認）。自家資料的資料表就是這種情況（`workspace_datasets` L276、L322：`Y_VALUE` 全 NaN、`Y_TIMESTAMP` 全 NaT）。
  - 只比有化驗值的列就不會碰到這個邊界：對有化驗值的列，`FrameSource.__init__` 已保證可得時間不是空白，時區寫法也與資料時間一致。
- **結果逐位相同，證據涵蓋的範圍如下**（紅隊指出初稿只驗到其中一種情況）：
  - **同步可得**：鋼廠、發電廠的 adapter 把 `Y_TIMESTAMP` 設成資料時間（steel.py L162、ccpp.py L165），所以 `_available[rows] <= cutoff` 在 limit 以內永遠成立，整批比較的「排除」分支沒有走到。在這種情況下，以鋼廠、發電廠整條 `score_timeline` 比對，改前改後 `pickle` 位元組相同（§7.3）。
  - **化驗值晚到**（本輪補）：照 `tests/test_model_consistency.py` 的 `delayed` 寫法設 `y_available_at = timestamp + 60／240 分鐘`，在發電廠比對整條 `score_timeline` 與一個 `window_detail`，改前改後 `pickle` 位元組**相同**。對照組顯示，晚到 240 分鐘讓 159 段的 `y_actual_mean` 全部改變，證明排除分支確實有走到。（`delayed_probe.py`；HEAD 寫法 9.6–10.0 秒，設計寫法 7.1–7.6 秒。）
  - 鋼廠的晚到情況還沒跑，列為 P3-7-a 的行為驗證（§5）。
  - 隨機邊界情況（全 NaT、時區有／無、`as_of`、cursor 邊界）由 T-CC1 用舊寫法當參考答案逐筆比對。
- **誰受益**：只有模型有 Y 映射的線。`score_timeline` 只在 `bundle.y_health` 存在時才呼叫 `y_values_asof`（demo.py L619、L681）。建模時化驗值少於「參數數＋1」筆就不建 Y 映射（demo.py L399–401）。自家資料在 P3-2 之前沒有化驗值，所以目前不受益。
- 剩下的成本仍是每段 O(列數) 的 numpy 運算（鋼廠 584 段共 3.7 秒）。要再降，必須改 `score_timeline` 的呼叫方式（只取這一段的列），收益小、改動大，不做（Rule 2）。
- 其他受惠的地方（不另改）：自動監控固定資料線的 epoch、`acceptance.py` 的化驗值（建模驗收）、`window_detail` 的化驗值。

### 3.8 畫面文字（原文）

**產線頁完整趨勢的狀態列**（`_run_view`；只在固定資料線正常算出結果、`meta` 有內容時使用）：

| 情況 | 文字 |
|---|---|
| 這次剛算（`hit=False`） | 「14:05 算好（花了 47 秒）」 |
| 與另一個畫面同時要求，等它算完（`waited=True`） | 「14:05 算好（花了 47 秒；另一個畫面同時要求，等它算完一起用）」 |
| 沿用（`hit=True`） | 「13:20 算好（當時花了 47 秒）；這條線的停機門檻、模型、資料都和當時相同，直接沿用（結果與重算相同）」 |
| 剛算但沒有保留（`stored=False`） | 句尾加「；結果太大沒有保留，下次打開會再算一次」 |
| `meta` 為空（即時線、套用線、錯誤或提示） | **現行那句不變**：「這份結果算於 HH:MM（5 分鐘內回到這條線不重算）」 |

- 不是今天算的，時間寫成「10/13 13:20」。
- 時間用伺服器本機時間，與現行那句同一個口徑。
- 秒數四捨五入到整數；不到 1 秒寫「不到 1 秒」。
- 秒數是時間線本身的計算時間（最主要的成本）。最嚴重窗下鑽另外的 0.5–2 秒不計入。
- **不得出現「設定都沒變」這種說法**：判斷規則的其他項目改了不會重算（§3.4），寫「設定都沒變」會讓剛調過設定的人以為沒存進去。

**匯出 CSV 的訊息**（`_dl_timeline`）：

- **固定資料線**：把「（依匯出當下的設定重新計算；若畫面開啟後有人改過設定，請重新整理畫面再比對）」換成「（與畫面同一份結果；畫面打開後若有人改過這條線的停機門檻、模型或資料，匯出的是新的結果，請重新整理畫面再比對）」。後面說明 CSV 欄位的句子不變。
- **即時線**：HEAD 的訊息一字不改（缺陷另報，§10）。

**操作手冊**（`docs/operator_manual.html` 產線頁那一段）：

把「第一次打開需要一點時間計算……5 分鐘內回到同一條線不重算」換成以下這段：

「第一次打開需要一點時間計算，算的時候只有那一塊在轉圈，其他地方照樣能按。之後只要這條線的停機門檻、模型、資料都沒變，再打開同一條線通常會直接沿用，結果與重算相同；包括換到別條線再回來、按瀏覽器上一頁、匯出 CSV。服務重新啟動、或暫存滿了被擠掉時，會再算一次，結果仍相同。判斷規則的其他項目不會讓這份結果重算：加強檢查的兩項只影響之後新建的模型；驗收的兩項，畫面每次都依目前設定套用。綁了資料來源的線讀的是自動監控存好的分數，不受這段影響。」

**部署指南**（`docs/guides/deploy_guide.md`）加一小段「計算快取」：

- 快取放在網頁服務的記憶體裡，服務重開就清空。
- 總量上限 64 MiB。
- 結果與重算逐位相同，任何輸入變了就自動重算。
- 自動監控不使用這個快取。
- 問題 1 選 (b) 時再加一句：服務啟動後會在背景依序先算各線燈號，線多時需要幾分鐘，那段時間電腦較忙。

**說明文字修正**（P3-7-b 同批；有了燈號快取之後，原文會不正確）：

| 位置 | 原文 | 改成 |
|---|---|---|
| `policy.py` L82 | 「調高會讓建模、回播、首頁刷新與排程都變慢」 | 「調高會讓建模、回播、首頁第一次計算與排程都變慢」 |
| `activation.py` L353 | 「（會讓時間線與首頁變慢）」 | 「（會讓建模、時間線第一次計算與自動監控變慢）」 |
| `frontend/workbench.py` L1449 | 「這是為了避免回播、首頁刷新與排程卡住」 | 「這是為了避免回播、首頁第一次計算與排程卡住」 |

- 以 HEAD 在 tests 裡 `git grep` 過，沒有測試比對這三句原文。
- `deploy_guide.md` L320「開了加強檢查的模型，回播、首頁與時間線每段會變慢」講的是每段成本，仍然正確，不改。

首頁與產線頁上方摘要：**沒有新文字**。燈號逐字相同，沒有需要說明的差別。

### 3.9 服務重開後（依問題 1）

- **(b) 啟動時在背景先算燈號（建議；併進 P3-7-b）**
  - 位置：`frontend/demo_app.py` 的 `if __name__ == "__main__":`，在 `app.run` 之前啟動一個 daemon 背景執行緒（約 20 行）。
  - 做法：逐條、依序呼叫 `demo.assets_overview(..., only=pid)`（L1 的單線版本，**不寫身分紀錄** `storage.remember`），每條線各自接住例外。
  - 只算燈號，不算完整趨勢。
  - 放在 `__main__` 裡，所以測試 import `demo_app` 時不會啟動；空登錄時什麼都不做。
  - 有人在預熱期間打開首頁時，因為「同一個鍵只算一次」，他等的是同一份計算，不會多算。
- **(c) 存檔（不建議）**：若選這項，另做一份設計（代價見問題 1），本設計不列實作細節。

### 3.10 舊資料相容、降版

- 不新增、不修改任何存檔格式。舊的登錄、模型檔、待辦、監控表都不受影響。
- 降版：舊程式沒有快取，行為就是現在的行為，沒有需要遷移的東西。

### 3.11 稽核與可觀察性

- 快取不改任何判斷、不產生紀錄，所以不需要稽核紀錄。可追溯的是畫面上寫的「幾點算好、算了幾秒、是否沿用」。
- `compute_cache.stats()` 給工程師與 P3-8 現場量測用。本設計不做畫面（Rule 2）。
- Rule 6「超出節拍要 surface」：完整趨勢的狀態列寫出計算秒數（§3.8）；首頁的第一次計算仍在 L1 既有的 dcc.Loading 轉圈裡，不另加文字。

---

## 4. 與 P1 剩餘批次、P2 各批、其他 P3 項目的關係

| 批次 | 關係 | 衝突與處理 | 避免重複做（誰負責） |
|---|---|---|---|
| UI-L1（已完成） | `run-key` 5 分鐘不重算、`only=pid` 單線摘要、簽名刷新 | 保留不動；本設計補上 L1 的已知限制「A→B→A 重算」 | `run-key`＝L1；跨線沿用＝P3-7-c |
| UI-L2（已完成 71f296e） | 上一頁 A→B→A 會重算 A（L2 規格 §5 第 5 步已註明） | 無衝突。P3-7-c 之後上一頁回到 A 不重算 | P3-7-c 更新手冊；L2 不需再改 |
| UI-L3（進行中） | 產線頁加主因參數描述數字、單一參數趨勢 | 都在 `demo_app` 與 `window_detail` 附近；P3-7-c 晚於 L3 | L3 新增的計算由 L3 負責成本；若需要沿用，用 `compute_cache.cached`，不另做一套 |
| UI-L4、UI-G4、UI-G5a／b、17a | 只動畫面文字或其他頁 | 只有 `demo_app.py` 的文字衝突 | — |
| UI-G4b（13a） | 檢查報告看單一時段的參數排行（`window_detail`） | 無 | 若要快取，沿用 `compute_cache.cached`（不另做） |
| P1-6 B | 監控固定資料線把回來段原因存進分數；即時線讀已存分數重建判定 | 無：本設計不碰 `monitor.py`、即時線 | 監控存放＝P1-6 B |
| P1-6 C2 | 首頁即時線「觀察中」讀 `monitor.status` | 無：即時線不走 `_score_current` | — |
| UI-W 走查 | 8 個任務實測 | 依問題 2 建議，P3-7-a 在 W 之前做，鋼廠線就不會卡 83 秒 | 走查記錄慢的地方；`_dl_timeline` 即時線缺陷可在此處理（§10） |
| P1「清理」 | 移除 `with_timeline=True`、`realtime_figure` | P3-7 不替相容路徑加快取 | 移除＝清理批 |
| T7（兩段比較） | 自己的計算 | 無 | 若需要沿用，用 `compute_cache.cached` |
| P2-Q1～Q4 | 改 `score_timeline` 的欄位與參數、`_run` 的品質區、`window_detail(stop_gap_minutes=)` | 依問題 2 建議 c 在 P2 之後做，P2 各批不需理會快取。若使用者選提前（問題 2 (b)）：這幾批改 `_run`／`_dl_timeline` 的呼叫時，新參數一律接到 `compute_cache.call(...)`，鍵會自動帶入，不必改快取 | — |
| P2-G2 | `score_timeline(g1_resets=)`、新私有函式 `_g1_annotate`；呼叫端從 `g1_resets.json` 讀 | 參數名 `g1_resets` 不受守門限制（T-CC8a 依解析後的對象判斷，不比對名稱）。`_g1_annotate` 會被 T-CC8a 自動掃到，**不得在其中讀 `g1_resets.json`**。若 c 已落地：`_run` 與 `_dl_timeline` 兩處都把 `g1_resets=` 傳給 `compute_cache.call`，T-CC8a／b 維持綠燈 | 重設清單＝P2-G2 |
| P2-G3 | 關案 callback 寫 `g1_resets`；告警句 | 不經評分路徑；寫入後下次 `score_timeline` 的 `g1_resets` 參數不同，所以自動重算 | — |
| P2-K1／K2／N1／N2／B5、P2-S* | 不經評分路徑（讀待辦、報告） | 無 | — |
| P3-1 已知事件 | P3-1-c（選做）的 `score_timeline(events=)`、`_run`／`_dl_timeline` 多傳 `events`；事件檢查只評事件那幾段 | `events` 是參數，所以在鍵內，事件改了自動重算。`known_events.py` 的純函式可以被評分路徑呼叫，T-CC8a 會追進去掃，只擋讀檔。**不改讀快取**：P3-1 只評事件段，比整條時間線便宜；改讀快取的話，快取沒有時要先算整條，長資料反而更慢 | 事件檢查＝P3-1；本設計不提供「逐窗分數查詢」介面。**交接**：P3-1 §4.3 的 P3-7 列仍寫「P3-7 負責接（模型、資料集、停機門檻、列範圍 → 逐窗分數）」，請主代理改成「P3-1 自己評事件段，不讀 P3-7 快取」。P3-1 §7 的成本（每段約 0.11 秒，自己評）不依賴這個介面（已讀過）。P3-1-c 與 P3-7-c 誰後做，就由誰把 `events=` 接到 `compute_cache.call(...)` |
| P3-6 | 重校暫定值（含加強檢查 2 秒上限的預設值） | 本設計不改上限；現場已可在判斷規則設定調 | 預設值＝P3-6 |
| P3-8 | 現場電腦、網路磁碟、現場線數 | 本設計的耗時都是本機數字；b、c 的現場效益取決於「沒綁資料來源」的線數 | 現場重量＝P3-8（照 §7.6 方法） |
| P3-9 | 型別錯誤、死碼 | 本設計新增程式的型別錯誤淨新增必須是 0；不碰 `_asset_card` 等死碼 | — |
| P3-10 | R3.5.1「週期內算完」引用本設計的量測（P3-10 設計 §4 已點名 P3-7） | 本設計提供網頁端數字與自動監控一輪的數字（§7.2、§7.7），最大產線數仍待定 | 驗收判定＝P3-10 |
| P3-11 | 手冊 | P3-7-c 改手冊產線頁一段 | 最終檢查＝P3-11 |

**建議順序（依問題 2 的建議 (a)；需要使用者同意）**

- **P3-7-a 提前到 UI-W 走查之前**，插在 P1 剩餘批次之間。這一批只動 `sources.py` 一個類別的兩個方法，加一個測試檔。
  - 這會改動 README §2.2 的批次順序（P1 → P2 → P3），**需要使用者同意（問題 2）**。同意後由主代理在 README §2.2 的 UI-W 之前加一列；接手者照「第一個 ⬜」取批時才看得到。
- **P3-7-b、c 照路線圖在 P2 全部完成之後做**：b 先，c 接著做，c 不必等其他 P3 項目。
- 若使用者選 (b)「P2 之前全部做」：照上表 P2-Q、G2 列的接法處理。

---

## 5. 實作批次切分

每批照 `batch_protocol.md` 做：先寫測試、跑受影響測試、commit 前跑一次全套、型別錯誤淨新增 0、變異驗證、≥2 視角獨立複審。偵測器數學、`health.py`、判斷規則（數值與判定）都不動。

| 批次 | 範圍 | 改動檔案 | 驗收測試（＋一句 WHY） | 依賴 |
|---|---|---|---|---|
| **P3-7-a** 化驗值可見性整批比較（小批） | §3.7 | `src/health_index/deploy/sources.py`（`y_arrivals_until`、`y_values_asof`、新私有 `_visible_rows`）；`tests/test_temporal_safety.py`（加一條） | **T-CC1**（加速不得改變「當時看得到哪些化驗值」，否則品質判定與待辦會變）。行為驗證寫進 devlog：鋼廠 `score_timeline` 改前改後的耗時與 `pickle` 位元組比對，**分「同步可得」與「晚到 60／240 分鐘」兩組**（照 `test_model_consistency` 的 `delayed` 寫法），`window_detail` 也比一段 | 無（建議在 UI-W 之前，問題 2） |
| **P3-7-b** 計算快取骨架＋燈號沿用（中批；問題 1 選 (b) 時含預熱） | §3.3、§3.4、§3.5、§3.8 說明文字修正、§3.9 (b) | 新檔 `src/health_index/deploy/compute_cache.py`（`Memo`、`MEMO`、`ENABLED`、`KeyUnavailable`、`key_of`、`_canon`、`file_digest`、`frame_digest`、`cached`、`call`、`clear`、`stats`）；`src/health_index/deploy/demo.py`（`_score_current` 兩行）；`policy.py`、`activation.py`、`frontend/workbench.py`（各一句說明文字）；`tests/conftest.py`（autouse 關閉快取並清空）；新檔 `tests/test_compute_cache.py`；（問題 1 選 (b)）`frontend/demo_app.py` 的 `_warm_lamps` 與 `__main__` 背景執行緒 | **T-CC2**（沿用的燈號必須與重算逐位相同，否則首頁與產線頁不一致）<br>**T-CC3**（任何影響結果的輸入一變就要重算，否則會顯示舊燈號；快取外的部分不能被凍結）<br>**T-CC4**（資料或模型不見時不得用舊結果蓋過，P0-3）<br>**T-CC5**（同時要同一份只算一次，否則多分頁時伺服器被拖垮）<br>**T-CC6**（呼叫端改回傳值不得汙染快取）<br>**T-CC7**（記憶體有上限）<br>**T-CC8a／b**（被快取的計算不得讀鍵以外的外部狀態）<br>**T-CC13**（參數不是 JSON 原生型別時不得撞鍵或命中）<br>（問題 1 (b)）**T-CC12**。<br>實作第一步：ws 線命中路徑量測（§3.5） | P1 完成；建議時機 P2 之後（問題 2） |
| **P3-7-c** 完整趨勢與 CSV 沿用（中批） | §3.6、§3.8 | `frontend/demo_app.py`（`_run` 加 `meta=`、`_run_view` 狀態列、`_dl_timeline`）；`docs/operator_manual.html`、`docs/guides/deploy_guide.md`；`tests/test_compute_cache.py`；`tests/test_line_page_l1.py`（T-U17 一行，§6） | **T-CC9**（換線回來、上一頁、第二個分頁不再重算，而且畫面內容與重算相同）<br>**T-CC10**（匯出的 CSV 必須是畫面上那一份；即時線不得被說成同一份）<br>**T-CC11**（沿用的結果不能寫成剛算的；不經快取的路徑不得出現「沿用」，Rule 12） | P3-7-b |

---

## 6. 測試計畫

**原則**（`batch_protocol.md` §1、使用者 2026-10-14 指示）：

- 只測新增或改變的行為；「重複」＝同一段程式的同一個行為。以下逐條註明與既有測試的差別（以 `git grep` 在 HEAD 查過）。
- **比較方式統一**：
  - 資料（dict、`WindowScore`、asset 清單、時間線）一律比 `pickle.dumps` 的位元組。
  - 圖表比 `fig.to_json()` 字串。
  - 不用 `==` 比含 NaN 的結構：兩個不同物件的 NaN 互不相等，測試會無故紅。
- T-CC2～T-CC13 都用 fixture 打開 `compute_cache.ENABLED`，並在開始時 `clear()`。

| 編號 | 檔案 | 情境與斷言 | WHY | 變異目標（拿掉要紅） | 與既有測試的關係 |
|---|---|---|---|---|---|
| T-CC1 | `tests/test_temporal_safety.py` | 固定種子產生 300 列：化驗值有 NaN、採樣時間與可得時間有晚到與 NaT、時區有／無兩組；另加「資料時間有時區、可得時間全為 NaT、沒有化驗值」一組。cursor 取 0、1、中間、`len`、`len+5`；`as_of` 取無、等於、晚於。新寫法的回傳與測試內保留的**舊逐列寫法**（照抄 HEAD 的迴圈當參考答案）逐筆相同：list 相等；`y_values_asof` 用 `np.array_equal(..., equal_nan=True)` | 加速不得改變「當時看得到哪些化驗值」 | `<=` 改 `<`；不只比有化驗值的列（全 NaT 那組會拋 TypeError）；`limit` 差一 | 既有 `test_temporal_safety` 中呼叫 `y_arrivals_until` 的 4 條（小資料語意：晚到、未來採樣、時區換算、`as_of`）與 `test_runner::test_replay_from_dataset_and_delayed_y` **沿用、不改**。新條目測的是「新寫法與舊寫法在大量隨機資料上逐筆相同」，既有測試走不到整批分支的邊界（全 NaT＋有時區） |
| T-CC2 | `tests/test_compute_cache.py` | 暫存工作區兩條固定資料線（synthetic），其中一條讓最後一段單次超標（走到「補評前 k−1 段」的路徑）。`assets_overview` 連續呼叫兩次：第二次 `demo.poll_once` 呼叫次數為 0（monkeypatch 計數包裝），`stats()` 的 lamp 命中 +2，兩次的 `assets` 的 pickle 位元組相同；`clear()` 後第三次重新計算，結果仍相同 | 沿用的燈號要與重算相同，三處一致才成立 | 快取取出路徑改壞（例如回傳被改過的舊物件） | `test_line_page_l1::test_tu19…`（`only` 與全廠逐欄相同）測的是「單線 vs 全廠」，不是「第二次 vs 第一次」；不重複 |
| T-CC3 | 同上（parametrize） | 先算一次，再分別改以下各項：啟用新版本（另一個模型檔）、資料內容（monkeypatch `registry.build`，讓同名資料改一個值）、本線停機門檻、模型的窗長。每種都未命中（stats misses +1），燈號等於清空快取後的重算。另一組：只改門檻來源（本線設定 ↔ 全系統預設，值相同）→ 燈號命中，但「換線回來觀察中」的文字跟著變（快取外的部分每次照算） | 鍵少一項就會顯示舊燈號（綠燈不能當放行依據）；快取外的部分不能被凍結 | 逐一從鍵拿掉一項；把 `_reentry_watch_safe` 搬進快取 | 新行為，既有沒有 |
| T-CC4 | 同上 | (1) 自家資料線算過一次後刪掉資料檔 → 燈號變 `data_unavailable`，`unavailable_reason` 與 HEAD 文字相同。放回**同一份**檔 → 燈號等於第一次的結果、不是 `data_unavailable`（命中或重算都可以）。放回**改過一個值**的檔 → 未命中（misses +1），結果等於清空後的重算。<br>(2) 模型檔被刪 → `data_unavailable`。<br>(3) 門檻衝突 → 原因文字照舊，快取條目數不變。<br>(4) 資料不足一個完整段（`_current_window` 拋例外）→ 不存 | P0-3：資料不見要明講，不能被舊結果蓋過；失敗不能被記住 | 鍵在讀資料之前算；例外也存 | `test_storage_safety`、`test_line_stop_gap` 的明講原因**沿用**；它們只算一次，走不到「先成功、後失敗」 |
| T-CC5 | 同上 | `Memo` 單元：兩個執行緒同時 `get_or_compute` 同一個鍵，`compute` 內 sleep 0.2 秒並計數 → 計數 1、兩邊結果相等，第二個的 meta `waited=True`。`compute` 拋例外時，兩邊都拿到例外，或第二個自己重算；之後條目數為 0 | 同時進同一條線（多分頁、首頁與切換清單）只算一次；畫面要能照實寫「等另一個畫面算完」 | 拿掉 inflight 等待 | `test_workspace_datasets::test_workspace_cache_is_thread_safe…` 測的是另一個快取（資料版本解析）不會假報找不到；不重複 |
| T-CC6 | 同上 | `compute_cache.call(demo.score_timeline, …)` 取出結果後改它（`tl["stop_gap_unbound"]=True`、改某個點的值），再取一次不受影響；兩次取出的 `WindowScore` 不是同一個物件 | `_run` 會改回傳的 dict | 存物件而不存位元組 | 新 |
| T-CC7 | 同上 | `Memo(max_bytes=小)`：放第 3 份時，最久沒用的被擠掉；超過總量 1/4 的照常回傳、不存，`oversize` +1，`meta["stored"] is False`；計算期間 `parts_again()` 改變 → 不存 | 記憶體有上限（Rule 6）；計算期間資料被換掉時不能存到舊鑰匙下 | 不擠、不檢查單筆、不重算鍵 | 新 |
| T-CC8a | 同上 | **靜態閉包掃描**（`guard2.py` 原型）。<br>**起點**：`demo._current_window`、`score_timeline`、`window_detail`、`incident_detail`。<br>**追蹤**：解析原始碼中的名稱與屬性。解析依據是**該函式所在模組的 globals**，不比對字串；所以參數名、區域變數名（例如 `g1_resets`、`storage`）不算。解析到 `health_index` 套件內的函式就追進去；解析到類別就掃它全部的方法。<br>**數學模組整檔掃**：`health.py`、`y_health.py`、`detectors/*.py`，因為 `bundle.health.confidence` 這類實例方法呼叫靜態追不到。<br>**允許的葉子**：`registry.build`、`bundle.load`（兩者的結果以內容摘要入鍵）。<br>**禁止**解析後指到以下對象：<br>• `open`、`io.open`、`json.load`、`pickle.load(s)`、`np.load`、`np.loadtxt`、`pd.read_*`、`joblib.load`、`sqlite3.connect`、`os.getenv`、`time.time／monotonic／perf_counter`<br>• 屬性 `environ`、`read_text`、`read_bytes`、`now`、`utcnow`、`today`<br>• 類別 `AssetStore`、`IncidentStore`、`ReplayWorkspace`、`SourceCatalog`<br>• `import` 任何讀寫存放的模組（`policy`、`storage`、`monitor`、`ingest`、`events`、`assets`、`replay_workspace`、`filelock`）<br>**失敗訊息**寫明怎麼改：「被快取的計算不得讀 {X}；請由呼叫端讀好、當參數傳入（參數會自動進鍵）」 | 鍵只含參數與模型、資料。被快取的函式偷讀別的東西，快取就會給舊答案 | 在 `score_timeline` 裡加一行 `_policy.resolve(...)` 要紅：原型實測抓到 3 處，即 `score_timeline` 引用 policy，以及追進 `policy._load` 找到的 `io.open`、`json.load`。在 `window_detail` 裡加 `datetime.now()` 要紅 | 新（P1-0 有類似的「白名單外不得取預設值」靜態檢查，對象不同）。**HEAD 試跑：追到 195 個函式，0 處違規**。走到的範圍包括 `episodes.py` 9 個、`alarms.py` 6 個函式（`window_detail` 呼叫 `direction_of`、`engineer_view`），不是整檔 |
| T-CC8b | 同上 | **執行時記錄**（`dynprobe.py` 原型）：在 synthetic fixture 上直接呼叫四個被快取的函式。fixture 要有化驗值與晚到的 `y_available_at`，才會走到化驗值路徑。期間包住 `builtins.open`／`io.open`、`pathlib.Path.read_text／read_bytes`、`sqlite3.connect` 並記錄；另把 `demo.load`、`demo.registry.build` 包成「在允許的葉子內」的計數。斷言：在允許的葉子之外，開檔與連線次數為 0 | 補靜態掃描看不到的路徑（實例方法、動態呼叫） | 在 `score_timeline` 裡加一行讀 `policy.json` 要紅 | 新。原型在 HEAD 的發電廠示範線上：允許的葉子內開了 6 次（模型檔、ccpp.csv），**葉子外 0 次**。紅隊提的另一種做法（兩次呼叫之間改 policy.json 等檔，比對快取與重算）不採，因為它只抓得到我們想到要改的檔 |
| T-CC9 | 同上（`frontend` 測試） | 假登錄＋synthetic 模型。依序 `_run("fleet", bundle_A, …)`、`_run(bundle_B)`、再 `_run(bundle_A)`：第三次 `demo.run_replay` 與 `demo.poll_once` 呼叫次數為 0（計數包裝），趨勢與下鑽各命中 +1。第一次與第三次回傳的 `pts` 的 pickle 位元組相同，兩張圖的 `to_json()` 相同，狀態區文字相同 | A→B→A、上一頁、第二個分頁不再重算，而且畫面一樣 | `_run` 改回直接呼叫 `demo.score_timeline`／`demo.incident_detail` | L1 的 T-U17（5 分鐘內同一份不重算）測的是 `_run_view` 的 `run-key`，不涵蓋換線後回來；不重複 |
| T-CC10 | 同上 | (1) 固定資料線：先 `_run` 再 `_dl_timeline` → `demo.run_replay` 呼叫 0 次；CSV 內容與「清空快取後直接 `demo.score_timeline` 再 `timeline_to_csv`」逐字相同；訊息含「與畫面同一份結果」。<br>(2) 即時線（假綁定資料來源）：`_dl_timeline` 直接呼叫 `demo.score_timeline`（計數 1，快取條目數不變），訊息與 HEAD 相同、不含「同一份」 | 匯出的必須是畫面上那一份；即時線的匯出不是畫面那一份，不能這樣寫（Rule 12） | `_dl_timeline` 的參數與 `_run` 不同（例如少傳 `acceptance`）→ 不命中；即時線也套新訊息 | 既有 `_dl_timeline` 測試（停機門檻寫進 CSV）**沿用**。其訊息斷言若比對到被改的那句，就改期望值並寫 WHY |
| T-CC11 | 同上 | (1) 固定資料線 `_run_view` 第一次：狀態列含「算好」「花了」，不含「沿用」。<br>(2) `run-key` 清掉後再呼叫（模擬換線回來）：狀態列寫第一次的時間與「沿用」，不寫現在的時間（monkeypatch 讓兩次的現在時間不同）。<br>(3) 任何情況都不含「設定都沒變」。<br>(4) 即時線：不拋例外，狀態列是現行那句（含「算於」），不含「沿用」「花了」「不重算」以外的新字樣。<br>(5) 判斷規則讀不到的錯誤路徑：同 (4) | 不能把舊結果寫成剛算的；不經快取的線不能被說成剛算或沿用（Rule 12） | 狀態列改用現在時間；`meta` 為空時套新文字；提早返回時也填 `meta` | 新（現有測試只檢查含「算於」，T-U17） |
| T-CC12 | 同上（只在問題 1 選 (b)） | `_warm_lamps()` 之後，`assets_overview` 的 `demo.poll_once` 呼叫 0 次，燈號與沒預熱時相同；`storage.remember` 沒被呼叫（monkeypatch 成拋例外）；某條線預熱失敗不影響其他線；空登錄時不呼叫任何評分 | 預熱只是提早算，不能改結果、不能寫身分紀錄 | 預熱改用全廠 `assets_overview`（會呼叫 `remember`） | 新 |
| T-CC13 | 同上 | `cached` 的 parts 含以下內容時，每次都呼叫 `compute`、快取條目數為 0：兩個不同、長度 >1000 且 repr 相同的 ndarray；DataFrame；numpy 整數；`{1: x}`。`{1: x}` 與 `{"1": x}` 不得互相命中；tuple 與 list 是不同的鍵 | 用 repr 當鍵會讓不同的值拿到同一份結果，或永遠不命中 | `_canon` 改回 `default=repr` | 新 |

**既有測試要注意的地方**（實作時跑受影響測試，commit 前跑一次全套）：

- **conftest 關掉快取**之後，13 個 monkeypatch 評分相關函式的測試檔，行為與 HEAD 完全相同。例如 `test_policy`「設定壞了不得評分」、`test_monitor_stream`「即時線不得重算資料集」、`test_line_page_l1` T-U17／T-U19、`test_monitoring_safety`、`test_workbench_ui`、`tests/test_reentry_home.py` 的 T-R23a。實作者仍要逐檔跑一次確認；紅了就停下回報，不得為了綠燈改斷言的意圖。
- **唯一要改的既有測試**：`tests/test_line_page_l1.py` T-U17 第 452 行 `monkeypatch.setattr(ui, "_run", lambda *a: ("重算了", None, None, [], ))` 改成 `lambda *a, **k: ...`。
  - WHY：`_run_view` 呼叫 `_run` 時多傳關鍵字參數 `meta`；測試的意圖（超過 5 分鐘才重算）不變。
  - 同一條的 `"算於" in _text(out[0])`：假的 `_run` 不填 `meta`，所以狀態列是現行那句，仍然成立，不用改。
- `test_direct_ui_startup` 等子程序測試：快取開著（不經 conftest）；問題 1 選 (b) 時預熱在空登錄上不做事，不影響啟動檢查。
- `test_fwer_rule::test_bundle_is_single_source_and_caches_match` 的「caches」是驗收快取，與本設計無關；它已知會因機器忙碌偶發失敗（`batch_protocol.md` §3）。
- 受影響測試清單用 `git grep -l -E "score_timeline|_score_current|assets_overview|y_arrivals_until|y_values_asof|incident_detail|fleet_overview|line_detail_data|_run_view|_dl_timeline" -- tests` 取得（HEAD `823e9dc` 為 41 檔，含 `tests/truth.py`）。
  - P3-7-a 只需跑其中用到 `FrameSource`、`score_timeline`、建模驗收的檔。
  - 全套約 28 分鐘，只在 commit 前跑一次。

---

## 7. 成本（Rule 6）

### 7.1 量測環境與方法

- **本機**：AMD Ryzen 9 8940HX（16 核 32 緒）、32 GB、Windows 11；Python 3.10（專案 venv）、numpy 2.2.6、scipy 1.15.3、pandas 2.3.3、Dash 4.4.1。
- **量測期間同一台電腦上有其他代理在跑全套測試**，數字可能偏高，幅度未量。
- **量測次數**：除另註外，每個數字只量 1 次；表中寫成範圍或列出多個數字的是 2–4 次（各列註明）。本輪沒有重跑，因為本機仍有其他代理在跑，重跑也不乾淨。改由 P3-7-b 實作第一步量測、P3-8 現場重量（§10）。
- **線**：在隔離資料夾用建模精靈同一個函式（`demo.build_model_for_process`＋`activate_model_for_process`）建立：
  - tep ×8：自動建議正常段、整段建模、加強檢查開，建模 20–23 秒。**8 條是同一份資料，為了模擬線多而複製**；都在告警狀態。
  - 鋼廠 steel：自動建議，取前 4,204 列，效能未驗證啟用，建模 46 秒；告警狀態。
  - 發電廠 ccpp：每小時一筆。預設 30 分鐘停機門檻與取樣間隔衝突、整條評不了分，所以設本線門檻 240 分鐘、正常段 [0,3000)、效能未驗證啟用；**健康狀態**。
  - 合計 10 條中 9 條告警。告警線的燈號要評 1+k 段並跑加強檢查，是最貴的情況；健康的 tep 線只評 1 段（估約 1.5 秒，未量）。
- **腳本**：
  - `measure_line.py`：逐項拆解＋cProfile。
  - `asof_probe.py`：化驗值部分計時、整批比較原型與逐位比對。
  - `home_scale.py`：全廠首頁與燈號快取原型。
  - `tl_cache_probe.py`：趨勢快取原型。
  - `contention.py`：同一程式多執行緒同時算。
  - `http_probe.py`／`http_pile.py`：對 port 8402 的伺服器直接發 Dash callback 請求。
  - `monitor_round.py`：自動監控一輪。
  - `guard_probe.py`：T-CC8 初版原型。
  - 本輪新增：`guard2.py`、`dynprobe.py`、`delayed_probe.py`。
  - 原型只在量測腳本內 monkeypatch，不改任何程式。

### 7.2 首頁與燈號

| 項目 | tep（告警線） | 鋼廠（告警線） | 發電廠（健康線） |
|---|---|---|---|
| `registry.build` | 0.05 秒 | 0.10 秒 | 0.01 秒 |
| 讀模型檔 `load` | 0.06 秒 | 0.02 秒 | 0.02 秒 |
| `_current_window` | 6.25 秒（評 3 段，每段約 2.1 秒。告警時段其他檢查也變慢，policy 說明寫約 2 倍；整條時間線 20 段平均每段約 1.45 秒，cProfile） | 0.31 秒 | 0.05 秒 |
| `_reentry_watch_safe` | 0.01 秒 | 0.02 秒 | 0.04 秒 |
| `_score_current` 合計 | 6.3–7.5 秒（2 次） | 0.40–0.43 秒（2 次） | 0.09–0.12 秒（2 次） |
| `assets_overview(only=這條)` | 6.9 秒 | 0.6 秒 | 0.24 秒 |
| `line_detail_data(延後)` | 6.7 秒 | 0.5 秒 | 0.17 秒 |

- **10 條線（9 條告警）全廠 `assets_overview`**：
  - 直接呼叫 56.6 秒、56.5 秒，兩次都整個重算。
  - 經伺服器 HTTP：56.1 秒。
  - 每 45 秒發一次、共三次（模擬刷新疊上去）：54.8／58.2／57.3 秒。
  - 本機 16 核上沒有越疊越慢：加強檢查的距離計算在 C 程式裡，可以並行。但伺服器每分鐘約 55 秒都在重算同樣的東西。
  - 核心少的現場電腦：NOT VERIFIED。
- **燈號快取原型**（原型包的是整個 `_score_current`，比正式設計包得多）：
  - 未命中 52.9 秒，等於現在；**命中 0.49 秒**（量 1 次），其中鍵的計算 0.45 秒＝讀資料＋兩個摘要。
  - 三種情況（無快取、未命中、命中）的全部 asset 欄位逐字相同；10 條線的快取共 1,382 位元組。
  - 正式設計只包 `_current_window`，命中時每條線還要讀模型檔（0.02–0.06 秒）與算「換線回來觀察中」（0.01–0.04 秒），**估 10 條約 0.5–1.5 秒**（NOT VERIFIED，P3-7-b 第一步量）。
- **外推**（NOT VERIFIED）：
  - 命中時，每條示範型的固定資料線約 0.05–0.25 秒：50 條約 2.5–12.5 秒、100 條約 5–25 秒，仍在 60 秒刷新內。
  - **自家資料線**另受 `workspace_datasets` 快取影響：同時用到的資料版本超過 4 份時，每次都重讀，每條另加約 0.26 秒（10 MB CSV；XLSX 未量）。
  - 第一次（未命中）＝每條線實際評分時間的總和：tep 型告警線約 6–7.5 秒／條，健康線約為其四分之一（估計）。

### 7.3 完整趨勢

| 項目 | tep | 鋼廠 | 發電廠 |
|---|---|---|---|
| 資料 | 1,800 列、20 段評分、10 段不評分 | 35,040 列、584 段 | 9,568 列、159 段 |
| `score_timeline`（現在） | 26.5–29.4 秒（3 次）。cProfile：`health.score` 29.0 秒中，加強檢查的 `mmd_pvalue` 佔 27.6 秒 | **83.2 秒**（1 次）＝評分 `run_replay` 42.1 秒＋化驗值可見性 `y_values_asof` **40.1 秒**（584 次）＋其他 1.0 秒。cProfile 下 116.6 秒，`y_arrivals_until` 逐列取 pandas 時間（1,025 萬次）佔 58 秒 | 9.8–10.5 秒（3 次）＝評分 7.1 秒＋化驗值 2.5 秒 |
| P3-7-a 整批比較後（原型） | 化驗值部分可忽略 | **47.8／49.3 秒**（2 次；化驗值 3.7 秒）；`pickle` 位元組與改前**相同**（同步可得） | 7.0–7.6 秒（化驗值 0.19 秒）；位元組相同（同步可得、晚到 60 分、晚到 240 分三組） |
| 最嚴重窗 `incident_detail` | 2.24 秒 | 0.50 秒 | （沒有告警） |
| 結果大小（pickle） | 12 KB | 252–258 KB（JSON 773 KB） | 70 KB |
| 趨勢快取原型命中 | **0.045 秒**（鍵 0.042 秒） | **0.095 秒**（鍵 0.094 秒，pickle 還原 0.001 秒） | **0.009 秒** |
| 命中結果與直接重算 | 位元組相同 | 位元組相同 | 位元組相同 |
| 呼叫端改回傳值是否汙染快取 | 否 | 否 | 否 |

- 加上畫圖（Plotly）與狀態區，命中時 `_run` 估計 1 秒內（NOT VERIFIED，未量）。
- 鋼廠另一半的 42 秒是評分本身（加強檢查與距離計算），屬偵測數學，本設計不動；第一次計算只能靠 P3-7-a 降到約 48 秒。

### 7.4 伺服器內（同時計算）

各量 1 次。

| 情境 | 結果 |
|---|---|
| HTTP：進鋼廠產線頁（`_run_view`、`_fleet_metrics` 全廠 10 條、`_fleet_detail` 同時送出） | `_run_view` **98.7 秒**、`_fleet_metrics` 78.7 秒、`_fleet_detail` 1.7 秒 |
| HTTP：5 分鐘內再進同一條 | 0.0 秒（`run-key` 回 `no_update`） |
| HTTP：換到 tep-2 | 33.2 秒 |
| HTTP：再回到鋼廠（A→B→A） | **81.8 秒（整個重算）** |
| 同一程式：鋼廠趨勢＋每 60 秒全廠首頁 | 趨勢 88.1 秒 |
| 同一程式：再加一份 20 秒後開始的同一條趨勢（多分頁或來回） | 兩份各 **123.5 秒、159.9 秒** |

- **10/10「超過 7 分鐘未返回」的機制**：
  - L1 之前，`_fleet_detail` 以 `tick`（60 秒）為 Input（`git show 9fb2a81^:frontend/fleet.py` 約 L537），每次都走 `line_detail_data(with_timeline=True)` → `score_timeline`。
  - 鋼廠一次要 80 秒以上，前一份沒算完下一份又開始；同時算的份數越多，每份越慢（上表：兩份同時算，各慢 1.5–2 倍）。
  - 這是由當時的程式與上表推得，**沒有用當時的程式重跑**（NOT VERIFIED）。HEAD 上這條路已不存在。

### 7.5 設計後的線上成本

| 路徑 | 第一次（未命中） | 之後（命中） | 記憶體 |
|---|---|---|---|
| 首頁／切換清單（每 60 秒、搜尋、篩選） | ＝現在（每條線實際評分時間的總和） | 示範型固定資料線每條約 0.05–0.25 秒（讀模型＋讀資料＋兩個摘要＋「換線回來觀察中」）；自家資料線 NOT VERIFIED（資料版本超過 4 份時每條另加約 0.3 秒以上） | 每條線約 365 位元組 |
| 產線頁上方摘要 | 同上（單線） | 同上（單線） | 同上 |
| 完整趨勢 | 鋼廠約 48 秒（P3-7-a 後）、tep 26–29 秒；未命中時另加一次「算完再確認鍵」（≤0.2 秒） | 0.01–0.1 秒＋畫圖 | 每份 12–258 KB |
| 匯出 CSV（固定資料線） | 看過趨勢後＝命中 | 同上 | — |
| 全部快取 | — | — | 總上限 64 MiB（單筆 ≤16 MiB） |

- **鍵的成本**：
  - `file_digest` 讀整個模型檔（0.4–0.5 MB），約 1 毫秒。
  - `frame_digest` 在鋼廠 35,040 列約數毫秒，已包含在上表鍵計算的 0.094 秒內，其餘是讀資料。
  - 資料 50 萬列以上時的摘要時間 NOT VERIFIED（估 0.1–0.3 秒）。
- **同時要求**：同一個鍵同時被要求時只算一次，§7.4 的「兩份同時算各慢 1.5–2 倍」不會再發生在同一份輸入上。
- **首頁搜尋與篩選**：有快取之後，每按一次仍會對每條線走一次命中路徑。估 10 條 0.5–1.5 秒、100 條 5–25 秒（NOT VERIFIED）；太慢時的做法見 §10。

### 7.6 給 P3-8（現場）與 P3-10（R3.5.1）的量測方法

1. 在現場電腦建隔離資料夾（`HEALTH_INDEX_DATA_DIR／MODELS_DIR` 指過去並 assert），用現場實際的線數與模型；記下其中有幾條是「沒綁資料來源的固定資料線」。
2. **首頁**：直接呼叫 `demo.assets_overview(...)` 兩次（第一次＝未命中、第二次＝命中），各記秒數；或對服務發 `_home_metrics` 的 callback 請求（`http_probe.py` 的做法）。
3. **完整趨勢**：對每種線呼叫 `compute_cache.call(demo.score_timeline, ...)` 兩次，記 `meta["seconds"]` 與命中時間；或在畫面上讀狀態列的「花了 N 秒」。
4. **自動監控**：`monitor.run_once(...)` 連續跑幾輪，記每輪秒數與「本輪新評段數」（§7.7）。
5. 記錄 CPU 核心數與同時在跑的其他程式；判準由 P3-10 定（例如首頁命中 < 刷新間隔的 1/10、第一次 < 刷新間隔）。

### 7.7 自動監控一輪（不在本設計範圍，給 P3-10 參考）

同一組 10 條固定資料線，預設監控間隔 5 分鐘（每輪時間預算＝間隔的一半，150 秒）。用 HEAD 程式（沒有 P3-7-a）讓 `monitor.run_once` 連跑四輪：

| 輪 | 秒數 | 內容 |
|---|---|---|
| 1 | 164.7 | 評了 tep、ccpp、鋼廠、tep-2（第一次評分：整條時間線＋每個異常期間的最嚴重窗下鑽；鋼廠開 43 件待辦）；其餘 6 條「本輪時間預算已用完，下一輪優先處理」 |
| 2 | 172.2 | 評了其餘 6 條 tep；前 4 條本輪沒輪到 |
| 3 | 0.2 | 10 條都讀已存分數（本輪新評 0 段） |
| 4 | 0.2 | 同上 |

- 自動監控的固定資料線本來就是「每個 epoch 算一次、存檔、之後只讀」，等於已經有一份存在 `catalog.sqlite3` 的快取，所以不需要、也不應該共用網頁的快取（§3.2、§2.2）。
- 第一輪超過預算（164.7 > 150 秒），是因為一條線算到一半不會中斷。10 條線要兩輪才全部第一次評完：計算約 5.6 分鐘；照 5 分鐘間隔排程時，約在第 8 分鐘全部完成。
- P3-7-a 會把鋼廠那一份從約 80 秒降到約 45 秒（估計；監控路徑上 NOT VERIFIED）。
- 「最大產線數」與「週期內算完」的判準由 P3-10 定。即時資料流線每輪只評新進的段，成本與本表不同（未量）。

---

## 8. 風險與禁止事項

### 8.1 禁止事項

- **不得改評分結果**：沿用的結果必須與重算的 `pickle` 位元組相同（T-CC2、T-CC9、T-CC10）；P3-7-a 改前改後逐位相同（T-CC1＋devlog 實測，含晚到）。
- 不得動偵測器數學（`src/health_index/detectors/`、`health.py`）、判斷規則（數值與判定）、加強檢查的開關與上限、告警計數、開案與去重。本設計只改三句說明文字（§3.8）。
- 不得快取失敗結果；資料或模型讀不到時，不得拿舊結果頂替（P0-3；T-CC4）。
- 不得在被快取的計算（及其走到的程式）裡讀模型檔與 `registry.build` 以外的外部狀態，包括設定檔、事件檔、化驗值重設檔、登錄、待辦、資料庫、環境變數、時鐘。新功能需要這些時，一律由呼叫端讀好、當參數傳入（T-CC8a／b）。
- 不得把非 JSON 原生型別的值硬轉成字串當鍵（T-CC13）。
- 不得從磁碟讀 `pickle`。
- 不得讓自動監控（`monitor.py`）使用或寫入這個快取；不得改監控表。
- 不得替相容路徑 `line_detail_data(with_timeline=True)` 加快取（清理批移除）。
- 不得在 P3-7 順手修 `_dl_timeline` 即時線的既有缺陷（§10 交主代理）。
- **量測與驗證**：只在暫存複本與隔離資料夾做。不得動 `data/workspace`（`catalog.sqlite3` sha256 `af899543…0f808f6e`）、`data/models`（必須不存在）、`%TEMP%\health_index_demo_models`、`C:\Users\Asus\.health_index`。伺服器用指定 port，只停自己的 PID。

### 8.2 風險

| 風險 | 後果 | 對策 |
|---|---|---|
| 鍵漏了某個會影響結果的輸入 | 顯示舊燈號或舊趨勢（綠燈被當放行依據） | 鍵＝全部參數＋模型檔內容＋資料內容；T-CC3 逐項改輸入；T-CC8a／b 守門 |
| 之後有人在被快取的計算裡讀檔或讀設定 | 同上 | T-CC8a 依解析後的對象追呼叫，T-CC8b 記錄實際開檔；§4 已寫明 P2-G2、P3-1-c 要用參數傳入 |
| 守門看不到的寫法：靜態追不到的實例方法呼叫裡讀檔，而且測試 fixture 沒走到那條路 | 同上 | 數學模組整檔掃；外部存放類別（`AssetStore` 等）一律禁止；T-CC8b 的 fixture 含化驗值與晚到。**無法證明完全沒有漏洞**，§0 已照實寫 |
| 參數不是 JSON 原生型別 | 不會錯，但這次不經快取（慢） | `_canon` 拋 TypeError → 直接計算；`stats()` 可看出 |
| 測試之間互相汙染 | 測試偶發失敗 | conftest 關掉快取並清空；T-CC 測試自己打開並 `clear()` |
| 既有 monkeypatch 測試因快取而改變行為 | 測試紅；或更糟，測試照綠但不再測到原本的東西 | 測試時快取關閉（§3.3）。代價：既有整合測試不走快取路徑，由 T-CC2～T-CC13 補足 |
| 記憶體 | 伺服器變大 | 總上限 64 MiB；單筆上限 16 MiB；擠出最久沒用的 |
| 服務重開後第一次仍慢 | 首頁要等每條固定資料線算完（10 條重線約 55 秒）、鋼廠趨勢約 48 秒 | 問題 1 |
| 每段評分本身慢（加強檢查） | 第一次計算、自動監控每輪仍慢；慢機上加強檢查可能不開 | 不在本設計範圍；判斷規則設定可調上限；P3-6 重校預設值 |
| 現場電腦核心少，或改成多程式部署（gunicorn 多個 worker） | 數字不同；多程式時每個程式各一份快取（仍正確，只是命中率低） | 現行部署是單一程式（部署指南：`python frontend/demo_app.py`）；P3-8 重量；改部署方式時重新評估 |
| `frame_digest` 讀整份資料；自家資料版本多時重讀 | 大量固定資料線、資料很長時命中路徑變慢 | P3-7-b 第一步量 ws 線；太慢時再考慮用自家資料版本已存的 sha256（不必讀資料），屬之後的最佳化 |
| P3-7-a 改到共用程式（建模驗收、自動監控、下鑽都用 `FrameSource`） | 若寫錯，品質判定會改變 | 只改內部寫法，介面與回傳型別不變；T-CC1 用舊寫法當參考答案；行為驗證含晚到；commit 前跑全套測試（含既有化驗值語意測試） |

### 8.3 本次設計工作的資料安全核對

- **2026-10-14 03:22 核對（初稿）**：
  - `data/workspace/catalog.sqlite3` sha256 仍為 `af899543cf1631d27ab7b55e4e46519ed3f3ed79819f6440d494c64e0f808f6e`。
  - `data/models` 不存在。
  - `%TEMP%\health_index_demo_models`、`C:\Users\Asus\.health_index` 沒有讀寫（量測時 `HEALTH_INDEX_MODELS_DIR` 有設，舊位置清單為空）。
  - 沒有留下本設計的 python 程式。
- 伺服器（port 8402）只停了自己的程式（PID 47696，啟動器 45640 隨之結束）；建模用的背景程式也只停了自己的（PID 55380，ccpp 自動建議建模）。
- **本輪**（修訂）：
  - 只在 `scratchpad\p3design\P3-7-rev\` 建了 HEAD 的 `src` 複本、`data/ccpp` 唯讀副本（從初稿的唯讀副本複製）與一個模型檔副本。
  - `HEALTH_INDEX_DATA_DIR／MODELS_DIR` 指到該目錄的 `run\`，腳本開頭 assert。
  - 沒有啟動伺服器，沒有建立連結，沒有讀寫 repo 的 `data/`。

---

## 9. 需要使用者決定的事

### 問題 1：服務重新啟動後，第一次也要快嗎？

**背景**：快取放在網頁服務的記憶體裡，服務重開（更新程式、電腦重開機）就會清空。

- 重開後第一個打開首頁的人，要等每條「固定資料線」的燈號都算完。健康的線每條約 0.1–2 秒；告警的 tep 型線每條約 6–7.5 秒。實測 10 條較重的線約 55 秒，線越多越久。
- 第一次打開某條線的完整趨勢也要等，鋼廠約 48 秒。
- 之後就都很快。
- 綁了資料來源的線、走「套用」的線本來就不重算，不受影響。

**選項**：

- **(a) 只放記憶體，不做別的。**
  - 好處：最簡單。
  - 代價：每次重開後，第一個看首頁的人要等一次。
- **(b) 只放記憶體，再加上「服務一啟動就在背景把各線燈號先算好」（建議）。**
  - 做法：併進燈號那一批，多約 20 行程式和 1 條測試。
  - 代價：每條要計算的線約 0.1–7 秒，依序算完，線多時可能要幾分鐘。電腦重開時自動監控也在跑第一輪，那段時間首頁和自動監控都會比較慢。
  - 有人在算完前打開首頁，等的是同一份計算，不會重複算。
  - 完整趨勢仍是第一次打開時才算。
- **(c) 也把結果存到資料夾，重開也不用重算。**
  - 代價：
    - 工作量約多一倍，要另做一份設計。
    - 多一個要排除在備份外的資料夾。
    - 程式更新後，要能認出舊結果已經作廢。
    - 放在網路磁碟上時，檔案鎖是否可靠還沒驗證。
    - 存檔讀回來未必和重算完全相同；做不到的話就得放棄。

**建議 (b)**：重開不常發生，但每次重開後第一個人都要等，用很小的代價就能避免。(c) 多出來的好處只有「完整趨勢重開後也快」，換來的管理負擔不划算。

### 問題 2：這幾批什麼時候做？

**背景**：

- 原本的順序是 P1 做完 → P2（22 批）→ P3，路線圖把這一項排在「產線數增加時」。
- 三批的性質不同：
  - a（拿掉重複計算）很小，結果逐位相同（已比對），能讓示範的鋼廠線第一次打開從約 83 秒降到約 48 秒。
  - b、c（沿用）改的地方比較多；而 P2 有好幾批會改同一個評分函式的參數。
- b、c 在現場值多少，要看現場有幾條「用精靈建模、沒綁資料來源」的線。真實產線多半是綁資料來源，或走「資料管理 → 套用」，這兩種都不受影響。

**選項**：

- **(a) 只把 a 提前到「畫面走查（UI-W）」之前；b、c 照原順序在 P2 之後做（建議）。**
  - 代價：P1 的順序多插一小批，主代理要同步改交接表；P2 期間首頁與「換線再回來」仍然慢（只影響示範與走查，現場還沒上線）。
- **(b) a、b、c 都在 P1 做完後、P2 之前做。**
  - 好處：P2 期間的畫面驗證比較快。
  - 代價：P2 那幾批改評分函式時要多守一條規則（新參數要經快取傳入，兩道檢查要維持通過）；P2 期間快取若有錯，會混進 P2 的驗證。
- **(c) 全部照原順序，P2 之後才做（a 也不提前）。**
  - 代價：走查時，鋼廠示範線第一次打開要等約 83 秒（伺服器內實測 99 秒）。

**建議 (a)**：a 的好處立刻就有，風險最小。b、c 的現場效益要等知道現場線的組成才清楚；等 P2 做完、評分函式定下來再做最省事，P2 各批也不必顧慮快取。

---

## 10. 不確定處（NOT VERIFIED 與查證方法）

| 項目 | 狀態 | 查證方法 |
|---|---|---|
| 現場電腦（核心少、較慢）上的所有耗時，以及首頁刷新疊加時會不會越來越慢 | NOT VERIFIED（本機 16 核上三次疊加沒有越來越慢） | P3-8 照 §7.6 重量 |
| 量測時其他代理的全套測試對數字的影響；多數數字只量 1 次 | 未量；本輪沒有重跑（本機仍有其他代理在跑） | 在沒有其他程式的電腦重跑 `measure_line.py`、`home_scale.py`；P3-8 |
| 10/10「伺服器內超過 7 分鐘未返回」的確切原因 | 由 L1 之前的程式（`tick` 觸發完整時間線）與 §7.4 的同時計算實測推得；**沒有用當時的程式重跑** | `git worktree` 取 `9fb2a81^`，在隔離資料夾開伺服器，進鋼廠線放 8 分鐘，看請求數與每份耗時 |
| 正式設計命中時：示範型 10 條 0.5–1.5 秒、100 條 5–25 秒 | 原型（包整個 `_score_current`）實測 10 條 0.49 秒；正式設計的數字是外推 | P3-7-b 實作第一步量；50／100 條線在隔離資料夾量 `assets_overview` 兩次 |
| 自家資料（ws）線的命中路徑；資料版本超過 4 份時被擠出 | 未量（0.26 秒來自 `workspace_datasets` L53 註解的 10/9 實測，10 MB CSV；XLSX 未量） | P3-7-b 第一步：隔離資料夾 1 條 ws 線兩次；5 條以上不同資料版本的 ws 線兩次 |
| 命中時 `_run` 含畫圖的總時間（估 1 秒內） | 未量 | 實作 P3-7-c 時量 `_run_view` 兩次 |
| 50 萬列以上資料的 `frame_digest` 時間（估 0.1–0.3 秒） | 未量 | 合成 50 萬列 × 20 欄的資料量一次 |
| 多個瀏覽器分頁同時打開同一條線的實際行為 | 只用執行緒與 HTTP 請求模擬 | P3-7-c 的行為驗證在兩個分頁實際操作 |
| P3-7-a 在鋼廠「化驗值晚到」時逐位相同 | 發電廠已比對（晚到 60／240 分鐘，整條時間線與一段下鑽都逐位相同）；鋼廠未跑 | P3-7-a 行為驗證（§5） |
| T-CC8a／b 修訂規則 | HEAD 上靜態 0 處（195 個函式）、執行時在發電廠示範線 0 次；自家資料路徑與 synthetic fixture 尚未跑 | P3-7-b 實作時；之後每批改評分程式時維持綠燈 |
| 健康的 tep 線燈號約 1.5 秒 | 由 1 段 × 每段約 1.45 秒估計，未量 | P3-7-b 第一步一起量 |
| **順帶發現（不屬本設計，請主代理排）**：`_dl_timeline` 沒有即時線分支。即時線的 `bundle` 帶建模用的 `bundle_path`、`dataset`（`fleet.line_bundle` L153），所以即時線匯出的是建模資料的回播，與畫面上的已存分數（M22）不同；匯出按鈕所有線都有（L746） | HEAD 程式確認（demo_app L2851–2880） | 交主代理排進 UI-W、P1「清理」或 P1-6 B。P3-7-c 只保證不把它寫成「與畫面同一份」（T-CC10 (2)） |
| **交接**：P3-1 §4.3 的 P3-7 列仍寫「P3-7 負責接逐窗分數介面」 | 與本設計不一致（本設計不提供） | 主代理把 P3-1 那一列改成「P3-1 自己評事件段，不讀 P3-7 快取」。P3-1 §7 的成本（每段約 0.11 秒、自己評）不依賴這個介面（已讀過） |
| **後續**：首頁搜尋與篩選每按一次仍對每條線走一次命中路徑 | 估 10 條 0.5–1.5 秒、100 條 5–25 秒（NOT VERIFIED） | P3-8 量到太慢時，把「計算總覽」與「篩選顯示」拆成兩個 callback，搜尋與篩選只過濾已算好的總覽（UI 範圍，可交 UI-W 判斷）；本設計不做 |
| 順帶發現（不屬本設計）：ccpp 示範線用「自動建議」建模超過 20 分鐘沒有完成（本代理停掉了自己的程式）；ccpp 每小時一筆，預設停機門檻 30 分鐘時整條評不了分，要設本線門檻 | 原因未查 | 交主代理判斷是否列入 UI-W 走查或 P3-9 |

資料安全核對見 §8.3。

---

## 11. 文獻

- 本設計不新增、不改變任何偵測或判斷方法，所以沒有需要引用文獻的主張。
- 「結果快取／記憶化」「同一份計算只做一次（single-flight）」「內容摘要當鍵」屬於一般軟體工程做法：`docs/literature_crossref.md` **沒有收錄 → NOT FOUND**（也不需要）。
- 評分成本的來源（加強檢查的重抽樣比對 `DriftDetector.mmd_pvalue`、距離計算 `cdist`）是由程式與 cProfile 得出的事實，不是文獻主張。`docs/literature_crossref.md` 沒有 MMD 或區塊重抽樣的條目 → NOT FOUND（本文也沒有引用這方面的文獻）。

---

## 12. 紅隊意見處理表

- 來源縮寫：**技**＝技術正確與相容；**現**＝現場落地與簡單性。
- 「採納」＝照做；「部分採納」＝問題成立，修法不同或只做一部分，理由寫在處理欄；「不採」＝寫明理由。
- 兩位衝突時依 Rule 7 擇一，見表後「衝突的裁定」。

| 來源 | 意見 | 處理 |
|---|---|---|
| 技 must | T-CC8 禁用名稱含 `g1_resets`，會與 P2-G2 的參數名衝突；只比名稱，鎖住範圍外的函式；抓不到間接讀取；§3.4「不得讀環境變數」不成立 | **採納**，修法依「衝突的裁定 (3)」。<br>• T-CC8a 改成**依函式所在模組 globals 解析名稱**的閉包掃描：參數與區域變數名不算；範圍＝四個被快取函式實際走到的函式＋數學模組整檔；禁止解析後指到 IO 原語、外部存放類別、讀寫存放的模組。<br>• 新增 T-CC8b 執行時記錄開檔（採 (c) 的第一種做法）。<br>• §3.4 原則改寫為「除了模型檔與 `registry.build` 的結果（以內容摘要入鍵）」，並寫明 `registry.build` 會讀環境變數。<br>• §0「保證一字不差」降級為「目前兩道都通過，但不能保證以後不被繞過」。<br>• HEAD 試跑：靜態 195 個函式 0 處、執行時 0 次；插入 `_policy.resolve` 會紅（§6）。<br>• 不採 (c) 的第二種做法（改檔比對），理由見 T-CC8b 列 |
| 技 must | 狀態列只定義了「剛算」「沿用」；`_run` 有多條提早返回的路徑不填 `meta`，照寫會 KeyError，或在即時線寫出不實的「沿用」 | **採納**。`_run` 只在最後正常回傳前填 `meta`；`meta` 為空時狀態列維持現行那句（§3.6、§3.8）。T-CC11 加即時線與錯誤路徑兩個案例 |
| 技 should | 「之後都直接沿用，不重算」過度承諾（擠出、單筆過大、重開、先到的失敗） | **採納**。meta 加 `stored`；沒保留時句尾寫「結果太大沒有保留，下次打開會再算一次」；手冊改「通常直接沿用……服務重開或暫存滿了會再算一次（結果相同）」；CSV 訊息拿掉「不重算」（§3.8、§0） |
| 技 should | `_dl_timeline` 沒有即時線分支，新訊息「與畫面同一份」對即時線是錯的 | **採納**（已查證：L2851–2880、`fleet.line_bundle` L153、按鈕 L746）。P3-7-c 對即時線維持 HEAD 的路徑與訊息，只有固定資料線用新訊息（§3.6、§3.8、T-CC10 (2)）；缺陷交主代理（§2.2、§10），不在 P3-7 修 |
| 技 should | `default=repr` 讓不同的值撞鍵，或永遠不命中 | **採納**。改用 `_canon`：只接受 JSON 原生型別，tuple 加標記，其他型別拋 TypeError → 不經快取（§3.3）；新 T-CC13 |
| 技 should | `__module__`／`__qualname__` 擋不住 `functools.wraps`；compute_cache 與 demo 循環匯入 | **問題成立，修法擇「現」的方案**（衝突的裁定 (1)）：刪掉 `_original`；測試時用開關關掉快取；`compute_cache` 不 import `demo`，要快取的函式由呼叫端傳入。原 T-CC13（換掉就不經快取）刪除，編號改給「鍵型別」測試 |
| 技 should | T-CC4 (1)「放回 → 重新計算」的預期錯誤：放回同一份會命中 | **採納**。改成「放回同一份 → 結果等於第一次、不是 data_unavailable（命中或重算都可以）；放回改過一個值的 → 未命中」 |
| 技 should | P3-7-c 排在 P2-Q4 之後避不開 G2、G3 對 `_run`、`score_timeline` 的改動 | **採納第二種修法**：§4 的 P2-Q、P2-G2 列寫明若 c 已落地時的接法（`g1_resets=`、`events=` 傳給 `compute_cache.call`，T-CC8a／b 維持綠燈）。另依問題 2 建議，c 排在 P2 全部完成之後，這個情況預設不會發生 |
| 技 should | 與 P3-1 的分工對不上 | **採納**。§4 P3-1 列與 §10 加交接項，請主代理改 P3-1 那一列。已讀 P3-1 §7，其成本（每段 0.11 秒、自己評）不依賴這個介面 |
| 技 should | 有選擇偏差與樣本數不足；標題的 0.5 秒是原型數字；7 分鐘在 §0 寫成事實 | **部分採納**。<br>• §0 與 §7.1 寫明 10 條中 9 條告警（最貴的情況）、8 條是複製的、健康線約四分之一。<br>• 每個數字附量測次數。<br>• 標題改用正式設計的估計 0.5–1.5 秒並標未驗證；7 分鐘標「推斷，沒有重跑」。<br>• **沒有在無其他程式的機器上重跑**：本機仍有其他代理在跑，重跑也不乾淨。改列 P3-7-b 第一步量測與 P3-8 重量（§10）。問題 1 的背景改寫成「依線數而定」，不依賴單一數字。<br>• 另更正：紅隊寫「10 條都在告警」，實際是 9 條（§13） |
| 技 should | P3-7-a 的端到端證據沒涵蓋晚到分支（鋼廠、發電廠是同步可得） | **採納**（已查證 steel.py L162、ccpp.py L165）。本輪在發電廠做了晚到 60／240 分鐘比對：時間線與下鑽逐位相同，且 240 分鐘讓 159 段的 `y_actual_mean` 全部改變，證明分支有走到（`delayed_probe.py`）。鋼廠晚到列入 P3-7-a 行為驗證。§3.7 照實寫明證據範圍 |
| 技 should | 問題 2 忽略了判斷規則設定已經可以調上限；policy 說明的「首頁刷新」在快取後不成立 | **採納**（已查證 policy.py L77–83、activation.py L352–353、decisions_log 10/6 Q3）。刪掉原問題 2，§0 改寫「不會解決的」；P3-7-b 同批改三處說明文字，含 workbench.py L1449（§3.8） |
| 技 should | P3-7-a 提前插入會改動已定的批次順序，但沒讓使用者知道 | **採納**。列為新的問題 2（白話，含選項與代價）；§4 寫明同意後由主代理改 README §2.2 |
| 技 nit | 先檢查後使用的時間差：算前的摘要與計算用的資料可能不同 | **採納**。算完再算一次鍵的各項，不同就不存（§3.3 演算法、T-CC7） |
| 技 nit | 用字面字串「(見窗下鑽)」判斷退路結果 | **採納**。呼叫端用 `keep=` 引用 `demo._NO_DETAIL`。另補：排行為空時 HEAD 也回這個字，同樣不存（§3.4） |
| 技 nit | 比較方式前後不一，NaN 會讓 dict 比較無故紅 | **採納**。§6 原則：資料一律比 pickle 位元組，圖表比 `to_json()` |
| 技 nit | tep `_current_window` 6.25 秒與「3 段 × 1.45 秒」對不上 | **採納**。§7.2 改成「每段約 2.1 秒；告警時段其他檢查也變慢（policy 說明約 2 倍）；1.45 秒是整條時間線的平均」 |
| 技 nit | 等別人算完的請求被寫成「這次直接沿用」 | **採納**。meta 加 `waited`，並有專用文字（§3.8）；T-CC5 斷言 |
| 技 nit | 首頁搜尋每打一個字仍要讀每條線 | **採納**，記為後續（§2.2、§7.5、§10）；與「現」nit 合併 |
| 現 must | 畫面寫「設定都沒變」，但判斷規則其他項目改了照樣沿用；工程師剛調上限會以為沒存進去 | **採納**。所有文字改成具體寫「這條線的停機門檻、模型、資料都和當時相同」；手冊加一段說明其他判斷規則（§3.8，已依 policy.py 的 6 項核對）；T-CC11 斷言不得出現「設定都沒變」；§0 同步 |
| 現 should | 問題 2 不需要使用者決定（已裁決＋已可調） | **採納**（與「技」一致）。刪除；§0 保留一句說明 |
| 現 should | §0 沒交代對現場的效果 | **採納**。§0 新增「對現場的效果」一段。機制更正：自家資料表其實有全 NaN 的 Y 欄，`y_value` 不是 None；真正的原因是模型沒有 Y 映射，所以 `score_timeline` 不呼叫 `y_values_asof`（§3.7、§13）。結論不變 |
| 現 should | P3-7-a 插進 P1 只埋在 §4 | **採納 (2)**：列為問題 2 |
| 現 should | P3-7-d 切得太細；c 不必綁 P2-Q4 | **部分採納**。<br>• 預熱併進 b（§5）；c 不再綁 P2-Q4。<br>• 但 c 的建議時機是「P2 之後」（問題 2 (a)），不是紅隊說的「b 之後即可」，理由見衝突的裁定 (2)。使用者可選問題 2 (b) 讓 c 提早 |
| 現 should | 替不建議的 (c) 寫了過多實作細節 | **採納**。刪掉 §3.9 (c) 的技術細節、d1／d2 兩列、T-CC14～17；問題 1 (c) 只留代價，加「另做一份設計」 |
| 現 should | 預熱代價寫得太輕 | **採納**。問題 1 (b) 的代價改寫成依線數而定（每條 0.1–7 秒、依序算、線多時幾分鐘、重開時與自動監控搶 CPU） |
| 現 should | 不經快取的路徑沒有狀態列文字 | **採納**（與「技」must 合併處理） |
| 現 should | `_original` 為測試寫進正式程式，又造成循環依賴 | **採納**：選 (2) 測試開關，並採 (1) 的結構（`compute_cache` 不認得 `demo`）。代價寫進 §3.3、§8.2。刪除 `_original` 與原 T-CC13 |
| 現 should | T-CC8 範圍與 §3.4 矛盾（`_score_current`、`_reentry_watch_safe` 不在快取裡卻被掃），一般名稱會誤報 | **採納**（與「技」must 合併）。起點只有四個被快取函式；禁的是解析後的讀取對象，不是名稱；失敗訊息寫明怎麼改 |
| 現 should | 命中路徑只在示範線量過；ws 線受 `workspace_datasets` 只放 4 份的影響 | **採納**（已查證 L53）。列為 P3-7-b 實作第一步量測（§3.5、§10）；§0、§7.5 的現場數字標 NOT VERIFIED，並加「資料版本超過 4 份時每條約 +0.3 秒」 |
| 現 nit | 狀態列太長 | **採納**。剛算只寫「14:05 算好（花了 47 秒）」；運作說明只放手冊 |
| 現 nit | 三個實例、六個上限常數過多 | **採納**。改成一個 `MEMO`、一個總上限 64 MiB，單筆超過 1/4 不存；`stats()` 依種類分開 |
| 現 nit | §0 第 4 點太長 | **採納**。縮成兩句 |
| 現 nit | 「3 個小批」低估了工作量 | **採納**。改為「1 小批＋2 中批」 |
| 現 nit | 搜尋與篩選的剩餘成本 | **採納**（與「技」nit 合併）：§7.5 寫預估秒數，§10 記後續做法 |

**衝突的裁定（Rule 7，擇一）**

1. **「測試時函式被換掉怎麼辦」**：「技」主張改用身分比對（`_CACHEABLE` 登記表）；「現」主張刪掉檢查、改用測試開關。**擇「現」的開關**。
   - 身分比對只認得四個被快取的頂層函式，但既有測試也會換掉下游的 `poll_once`、`run_replay`、`registry.build`、`reentry.watch`，並在同一條測試裡重複呼叫，身分比對看不到。
   - 開關讓既有測試與 HEAD 完全相同，正式程式也少一段反射邏輯。
   - 代價：既有整合測試不走快取路徑。由開著快取的 T-CC 補足，並寫進 §8.2。
2. **P3-7-c 的時機**：「技」主張「P2-G3 之後，或寫明接法」；「現」主張「b 之後即可」。
   - 我採「技」的第二種做法（寫明接法），因為它與「現」的「後做的那批順手接上」一致。
   - 建議時機另以問題 2 交給使用者，**建議 c 在 P2 之後**。這與「現」的「越早越好」不同，理由：
     - b、c 在現場值多少，要看「沒綁資料來源」的線數，現在未知（路線圖本來就排在產線數增加時）。
     - P2 有多批改評分參數；c 在 P2 之後做，P2 各批就不必遵守快取的接法規則。
   - 代價（P2 期間 A→B→A 仍慢）寫在問題 2。
3. **T-CC8 禁止什麼**：「技」主張禁止匯入或存取外部狀態模組；「現」主張只禁具體的讀取寫法、不禁一般名稱。
   - **擇「現」的方向**：依解析後的讀取對象判斷，並追進被呼叫的函式。
   - 保留「技」的外部存放類別與讀寫存放模組的禁止，因為實例方法的呼叫追不到，只能在引用類別或模組時就擋。
   - 不禁「參數或區域變數叫這個名字」。
   - 原型兩種寫法在 HEAD 上都是 0 處；插入 `_policy.resolve` 時，新寫法同時從「引用 policy」與「追到 `policy._load` 的開檔」抓到。

---

## 13. 我漏的／我審錯的（對帳）

**我漏的（初稿的錯或缺口，兩位紅隊指出、我查證屬實）**

1. T-CC8 的禁用名稱清單沒有對照 P2 定稿：`g1_resets` 正是 P2-G2 的參數名（design_final L238、L777）。照原規格，P2-G2 一落地守門就會紅。
2. T-CC8 的掃描範圍與 §3.4 自相矛盾：`_score_current`、`_reentry_watch_safe` 被刻意留在快取外，卻在掃描清單裡。
3. §3.4 寫「不得讀環境變數」，但 `registry.build` 經 `workspace_datasets.data_dir()` 就會讀 `os.environ`（L94–97）。
4. 沒有盤點 `_run` 的提早返回路徑。照初稿寫，即時線與錯誤路徑的狀態列會出錯或寫出不實的「沿用」。
5. 沒有發現 `_dl_timeline` 沒有即時線分支。初稿的新 CSV 訊息會把既有缺陷變成畫面上的不實陳述。
6. `json.dumps(default=repr)` 會撞鍵或永遠不命中；我寫了「新增參數不必改快取」，卻沒有檢查參數型別。
7. 用 `__module__`／`__qualname__` 判斷函式有沒有被換掉，擋不住 `functools.wraps`；而且 compute_cache 回頭 import demo，造成循環。
8. T-CC4 (1) 的預期寫錯：放回同一份檔會命中，不是重算。
9. 沒有對齊 P3-1 的分工：P3-1 仍把逐窗分數介面派給 P3-7。
10. §0 的數字：標題用了原型的 0.5 秒；沒寫 10 條裡 8 條是複製的、9 條在告警；沒附量測次數；7 分鐘的推斷寫成事實。
11. P3-7-a 的「逐位相同」證據只涵蓋同步可得的情況，晚到分支沒有端到端驗證。
12. 原問題 2 漏了「判斷規則設定已經可以調上限」；也沒發現 policy、activation、workbench 三處說明文字的「首頁刷新」在快取之後會變得不正確。
13. 把 P3-7-a 插進 P1 只寫在 §4，沒讓使用者決定。
14. 畫面文字寫「資料、模型、設定都沒變」，但鍵不含判斷規則的其他項目，這是不實陳述（Rule 12）。
15. 沒有交代對現場的效果：哪些線受益；真實產線多半走套用或即時線；a 只對有化驗值的模型有用。
16. 命中路徑只在示範線量過，沒考慮自家資料版本超過 4 份時的重讀成本。
17. 低估了預熱的代價（線多時要幾分鐘、與自動監控搶 CPU）。
18. 替不建議的選項 (c) 寫了接近實作規格的細節（Rule 2）。
19. 先檢查後使用的時間差（摘要與計算用的資料不是同一次讀取）。
20. `_NO_DETAIL` 只當成「下鑽失敗」描述；其實排行為空時也回這個字（demo.py L1038）。
21. §7.2 的 6.25 秒與「3 段 × 1.45 秒」對不上：1.45 秒是整條時間線的平均，告警段約 2.1 秒。
22. 測試比較方式不一致（dict 相等 vs pickle 位元組），含 NaN 時會無故紅。
23. 等別人算完的請求會被寫成「直接沿用」；首頁搜尋的剩餘成本沒有交代；批次大小寫成「小批」，低估了工作量。

**紅隊審錯或需要更正的（查證後與紅隊說法不同處）**

1. 「技」寫「10 條都在告警狀態」：實際是 9 條。發電廠是健康線（§7.2 表頭），偏向「最貴」的方向不變。
2. 「技」寫 T-CC8 會把「不在快取裡的整個 `episodes.py`、`alarms.py`」鎖住：部分不正確。`window_detail`（經 `incident_detail` 被快取）確實呼叫 `episodes.direction_of`（demo.py L874）與 `alarms.engineer_view`，所以這兩個模組的部分函式在快取路徑上。「整檔掃描範圍過大」這一點成立：新規則只掃實際走到的函式（`episodes` 9 個、`alarms` 6 個）。
3. 「現」寫「自家資料線 `y_value` 為 None，`y_arrivals_until` 直接回 []」：機制不正確。自家資料表有 `Y_VALUE` 欄（全 NaN，workspace_datasets L276、L322），所以 `y_value` 不是 None。真正的原因是：化驗值少於「參數數＋1」筆時不建 Y 映射（demo.py L399–401），而 `score_timeline` 只在模型有 Y 映射時才呼叫 `y_values_asof`（L619、L681）。「a 目前對自家資料線無效」的結論不變。
4. 「技」說 T-CC8b 可以「在兩次呼叫之間改動 policy.json 等檔再比對」：這種做法只抓得到我們想到要改的檔，不採。改用記錄實際開檔，能抓到任何新加的讀檔。
5. 其餘事實主張都經 HEAD 查證屬實，包括：
   - `_run` 的提早返回；`_dl_timeline` L2851–2880；`fleet.line_bundle` L153；匯出按鈕 L746。
   - policy.py L77–83；activation.py L352–353；workbench.py L1449；decisions_log 10/6 Q3、Q-3e-3。
   - `workspace_datasets._CACHE_MAX=4`（約 0.26 秒的重讀成本）；steel.py L162、ccpp.py L165 同步可得。
   - P2 定稿 L238、L777 的 `g1_resets`；deploy_guide L329「真實產線走『資料管理 → 套用』」。
   - P3-1 §4.3 L620 的 P3-7 列；P2 定稿沒有改 `_score_current`／`_current_window`。
