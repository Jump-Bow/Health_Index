# 無人值守監控＋自家資料建模（D3／D4／D6；P1-1～P1-4、P1-7）— 定稿

> 總設計者，2026-10-08。唯讀設計，未改 repo（分支 fix/p0-2026-10 @ 3470448）。
> 合併來源：設計 A（`design_A.md`，資料來源接口＋自家資料建模）、設計 B（`design_B.md`，監控與告警閉環），
> 三視角紅隊（正確性與一致性／現場落地與營運／簡單性與既有設計契合）全部意見，處理表在檔尾（§17）。
> 依賴：停機門檻每條線分開設定的定稿 `scratchpad\p1\stopgap\design_final.md`（下稱 **stopgap 定稿**）。本文所有「某條線的停機門檻」一律用它的解析函式：
> `policy.resolve(data_dir, 'stop_gap_minutes', policy.line_ref(<registry 完整製程紀錄>))`（迴圈內用 `policy.effective(state, …)`），
> 或 `DataWorkspace.stop_gap_for(line)`、`demo.line_stop_gap(registry_path, data_dir, pid)`。**不存在、也不得新增只憑代號查的 `policy.stop_gap_for(data_dir, pid)`。**
> 依據：p0_context.md 全部裁決（特別是 2026-10-08 兩段）、審查報告 §3–§6 與附錄 A2／A3、`data_model_lifecycle.md` §6.2、§6.3、§9.1–9.3、§10、
> 程式（runner.py、sources.py、events.py、demo.py、replay_workspace.py、data_workspace.py、storage.py、assets.py、adapters/registry.py）。
> 標 **NOT VERIFIED** 者未實測；標「暫定」者為無現場依據的工程預設值。

## 修訂重點（相對 A、B 原稿）

1. **換 epoch（換模型、改停機門檻）只把連續計數歸零，不結束異常期間。** 尾段分段一律從真實的上一列（`cursor−1`，或前一條資料流的最後一列）算起，修掉 B 會把一段持續異常拆成兩件、還錯寫「停機或換產品」的錯（紅隊實測 3 個切換點都開出 2 件）。
2. **檔案來源改成以時間為準的對帳**：滾動檔（頭被剪、尾變長）、檔案變短、同時間數值被修正（PI 補值、小數位數不同）都**照常監控、醒目揭露**；只有「看起來像換成另一份資料」才停住該線。取代 A「前面 R 列摘要相同」的列號規則。
3. **待辦去重不再靠快取**（拿掉 B 的 `synced`）；每輪對回看範圍內的期間都呼叫冪等的 `upsert_episode`。回看範圍以**資料時間**計（示範資料 2026-01 在 2026-10 執行仍會開案）。
4. **關案後的紅框只算關案後才出現的新證據**（記 `closed_last_seen_ts`）；換模型重評同一段歷史不會讓每件已關的案都被催重開。
5. **檔案鎖可重入、包住每個公開方法的整段讀改寫**；SQLite 監控表一律在離開 `legacy_write_guard` 之後才寫。
6. **`ws-` 資料集不用各程序自己 `install`**：`adapters.registry.build` 遇到 `ws-`／`st-` 前綴就依環境變數找資料管理資料夾解析。
7. **已綁即時來源的線，首頁、產線明細、異常證據三處讀同一份已存分數**；證據頁逐窗下鑽用資料流本身（`st-<資料流>`），不再回播建模快照。
8. **預設下整條路走不通的事實攤開**：自家資料建的模型照現行 D2 不能啟用 → 不會被自動監控評分。合成一題聯合裁決（§15 Q-M1），裁決前畫面照實寫「只收資料、不評分、不開待辦」。
9. 金鑰只放在執行程式的 Windows 帳號環境變數；`start_monitor.cmd` 範本不得有金鑰、放 repo 外或列入 .gitignore；所有存檔文字逐字遮蔽環境變數的值。
10. 資料流改存「每條資料流一個 SQLite 檔」（不是每次抓取一個 chunk 檔）；資料列、游標、抓取紀錄同一筆交易。
11. 給出 **8 個可各自綠燈 commit 的實作批次**（§13）。

---

## 0. 白話摘要（給使用者）

1. **新增「自動監控」程式**，不開網頁也會跑：由 Windows 工作排程器每 5 分鐘叫一次 `monitor run-once`，或開一個視窗跑 `monitor loop`。每一輪：對每條產線向它綁定的資料來源要新資料 → 用**這條線自己的停機門檻**切段 → 評分 → 開待辦。
2. **資料來源有兩種，用同一套把關**：檔案（Excel／CSV，資料夾定期出現新檔，或同一個檔一直長大、只保留最近幾天的滾動檔都可以）和 API（規格要 IT 提供；先做可設定的接口加本機模擬服務）。API 抓回來的資料跟檔案匯入走同一套檢查（時區、單位、無效值代碼、量測極限）。
3. **建模精靈第一步可以選自家資料**：示範資料、資料管理裡的資料版本、或從 API 抓一段歷史資料。之後選正常段、建模、驗收，全部沿用現在的關卡。資料管理的每份資料版本旁多一顆「用這份資料建第一個基準」。
4. **誠實的限制**：自家資料沒有標準答案，只量得到「你確認正常的那段，後半段會不會亂報」；抓不抓得到偏移量不到。照現行規則（D2），這種模型**不能設為現役**，所以**也不會被自動監控評分**——要讓自家資料的線真的被自動監控，需要你決定（§15 Q-M1）。決定前，這種線綁了資料來源也只會「收資料」，畫面會寫明「還沒有現役模型，不評分、不開待辦」，不會假裝在監控。
5. **進度記在「哪一條線（代號＋建立時間）＋哪個模型＋哪條資料流」**，不是只記產線代號。換模型、改停機門檻，連續超標次數從 0 重算，但**正在進行的那件異常不會因此被拆成兩件**。刪掉重建同名的線，不會接到舊進度。
6. **一段持續異常＝一件待辦**，記開始、確認、最後超標、解除時間；7 段分開的異常就是 7 件。換模型重看、同一段資料重播，都不會重開舊案，只把新證據併進去；新證據更嚴重時更新嚴重度與主因並留紀錄。已關的案只有在**關案之後**還出現新的異常證據，才會紅框提醒「請考慮重開」。
7. **待辦記錄誰認領、誰關案、可以重開、保留歷程**；兩個人或兩個程式同時操作不會互相蓋掉（試算 68 件全部存下）。
8. **壞資料、來源變動不會讓監控默默停掉**：檔案被滾動、變短、某些數值被事後修正，都照常收新資料並在首頁明講；API 連不上會記下並在下一輪自動再試，不會被當成「沒有新資料」。一格未宣告的文字（例如「Bad Input」）怎麼處理要你決定（§15 Q-M3）。
9. **首頁看得到自動監控有沒有在跑**：最後一次執行時間、可能停擺、哪條線抓資料失敗、為什麼；監控停了，即時線的燈號會變成灰色「過期」，不會一直停在綠燈。
10. **資料管理「套用」過的線也會開正式待辦**（依它的檢查報告），重新驗證、換模型、回退都不重複開案。
11. 需要你決定的事共 5 題（§15），最重要的是 Q-M1。

---

## 1. 範圍、依賴與已裁決事項的落點

| 裁決／報告項 | 本設計落點 |
|---|---|
| D3／P1-1：會長大的資料來源＋排程入口＋正式告警三件一起做；資料來源可替換（API、檔案） | §4（資料來源層）、§6（監控程序）、§7（待辦）|
| D4／P1-7：建模可選檔案或 API，選了之後走精靈 | §5；啟用與否受 Q-M1 |
| D6：資料管理「套用」的線開正式待辦，重播去重 | §6.6、§7 |
| D7／P1-6：舊 :8050 退場、回歸段判定搬進新版 | **不在本設計**；本設計只在每段分數存 `segment_start_ts` 供 P1-6 用 |
| P1-2：換模型不重開舊案、新證據更新嚴重度與主因 | §7.2 |
| P1-3：關案人、重開、歷程、並發不蓋掉 | §7.5、§8 |
| P1-4：一格壞文字不讓監控停止、滾動檔不默默停住、檔案變短發警告 | §4.4、§4.5；壞文字待 Q-M3 |
| 停機門檻每條線分開設定（stopgap 定稿 §8.1 介面規定 1–5） | §6.3、§6.4、§6.5、T26 |
| Q2（真實產線資料經套用標「離線回播・效能未驗證」） | §6.6；Q-M1 |
| 第四步 Q3（計數規則不改、被無法判讀打斷要醒目揭露） | §7.1 |
| 第四步 Q4（匯入遇文字擋下並給列號） | 快照匯入不變；監控路徑待 Q-M3 |
| lifecycle §9.2「每次切換建立新 epoch…暖機資料不重開歷史案件」 | §6.4 |

**C4（報告附錄 A3）四個失誤的結構性對策，逐條對照**：
- 只用產線代號記進度 → 所有監控表的鍵由 `policy.line_ref(完整 registry 紀錄)` 產生（含 `created_at`；缺就不監控並明講）；比對一律 `policy.same_line`（§3.1）。
- 重建模型沿用舊連續告警數 → 任何評分設定改變＝新 epoch＋全新 `RunnerState`；`poll_once` 的 identity 不符一律當程式錯誤，不得捕捉後沿用（§6.4）。
- 資料檔滾動或截短靜默略過 → 以時間對帳，滾動／截短／修正都照常收並寫進線狀態與首頁（§4.4）；只有疑似換檔才停住，也是大聲停（§4.4-5）。
- 清單損毀仍回報成功 → 登錄檔或設定檔讀不到 → 整輪不評任何線、exit 2、首頁紅字（§6.2）；`ingest_once` 有任何失敗一定 `ok=False`（§4.3）。

---

## 2. 主要決策（Rule 7：擇一並說明；★＝相對原稿有修訂）

| # | 決策 | 不採的做法與理由 |
|---|---|---|
| D-1 | **資料版本當成資料集**：`adapters.registry` 加前綴解析器；`ws-<快照id>-m<k>` 解析成資料管理快照的第 k 個機台；舊精靈 13 個呼叫點不改 | 逐處改成吃 DataFrame：13 處回歸風險大（Rule 3）。啟動時把每份快照 `register()`：新快照要再註冊、清單會混進示範選單 |
| D-2 ★ | **解析器依環境變數自己找資料管理資料夾**（`storage.resolve_dirs(os.environ, project_root)`），不需要呼叫端先 `install` | A 的 `install(data_dir)`：網頁、監控、storage CLI、API server、測試任何一處忘了呼叫就失聯（正是附錄 A3 C2 的錯），而且是行程全域狀態、測試互相污染 |
| D-3 | **API 抓資料 → 轉 CSV 位元組 → `DataWorkspace.upload()` → `create_snapshot()`**，與手動匯入同一條路 | 另寫 API 專用正規化：兩套把關一定分岔 |
| D-4 ★ | **資料流游標以時間水位為準；檔案以「時間對帳」判斷滾動、變短、修正**（§4.4） | A 原稿「前面已讀 R 列摘要相同」：滾動檔每輪都判失敗 → 該線永久停住（只是從默默停住變成大聲停住）；每輪重新正規化前 R 列還會撞 `MAX_ROWS=100000`（約 69 天後永久停擺） |
| D-5 ★ | **同時間數值不同不停監控**：資料流保留第一次收到的值（＝當時已知，lifecycle §7「不用未來版本」），新值另存更正紀錄並醒目揭露；只有矛盾比例高（疑似換成另一份資料）才停該線 | A 原稿「整批不收、游標不動、等人 rebase」：PI 內插值近「現在」時會被修正、介面斷網補送、重新匯出的浮點寫法不同都會觸發，監控經常停擺，違反 P1-4。與 lifecycle §6.2「同一樣本內容不同時阻擋提交」的衝突：該句是對 Y 樣本；X 的更正 §6.2 第 3 列要求「新修訂連回被更正版本、既有報告不覆寫」——本設計的更正紀錄正是這樣，擇此 |
| D-6 ★ | **每條資料流一個 SQLite 檔**（`DATA_DIR/streams/<stream_id>.sqlite3`）：資料列、游標、更正、抓取紀錄同一筆交易 | A 原稿每次抓取一個 chunk 檔＋原始回傳檔：每 5 分鐘一輪 → 每線一年約 10–20 萬個檔，拖垮備份與搬移工具（P0-4）；chunk 檔與 SQLite 索引兩邊也不是同一筆交易 |
| D-7 ★ | **資料流身分 `stream_id` 與綁定版本分開**：只改逾時、重試、標題等傳輸設定 → 新版本、同一條資料流；改網址、參數、欄位對應、機台、資料夾 → 新資料流，**從目前水位之後接續**；`rebase` → 新資料流，從指定時間重收 | A 原稿任何修改都換 binding_id → B 開新 epoch、整段重評 |
| D-8 | **線與來源的綁定存 DATA_DIR 的 `catalog.sqlite3`**，鍵＝線身分（代號＋建立時間），有版本、修改人、理由 | 寫進 registry.json：沒有交易；codex §9.2 要求來源更換與模型更換分開 |
| D-9 | **自家資料的正常基準段套用資料管理「建立候選」的訓練規則**（抽出 `training_problems`，訊息逐字不變），並要人工確認、填人名與依據 | 沿用舊精靈寬鬆規則：會把含 -9999 或跨停機的段拿去訓練；兩條路規則不同 |
| D-10 | **有 `mode` 欄時，非穩態（換線過渡、維修）的列不適用**，做成共用純函式 `applicable_mask`，時間線、首頁、監控都呼叫它 | 照舊評分：同一份資料在資料管理不評、首頁卻亮紅燈 |
| D-11 | 自家資料第一個模型只做製程參數 X；品質 Y 一律「未評估」 | 硬接 Y 會冒稱 G1／G2／G3 可用 |
| D-12 | **監控＝一次跑一輪的 CLI**（run-once），常駐交給 Windows 工作排程器；另有 `loop` | 寫 Windows 服務／自動建排程：會改系統設定；runner.py 本來就定調「外部排程器驅動」 |
| D-13 | **兩個游標分開**：資料游標屬資料流（鍵＝stream_id）；評分游標屬 epoch（鍵＝線身分＋模型＋資料流＋評分設定摘要） | 只用產線代號、或評分游標掛在資料游標上：換模型沿用舊計數（C4） |
| D-14 ★ | **任何評分設定改變＝新 epoch、計數歸零；但 epoch 邊界不結束異常期間、不造出假的段起點** | B 原稿新 epoch 第一窗一律被標「新段」→ 進行中的異常被當成「停機或換產品」結束，接著另開一件（違反 P1-2） |
| D-15 | **分段只算尾段**（O(新列數)），`poll_once` 一律帶 `segments` | 每輪重算整條資料流：越跑越慢（Rule 6） |
| D-16 | **監控把每段評分存進 SQLite**；有即時來源的線，首頁、產線明細、異常證據三處都讀它 | 網頁各自重算：越來越慢，且三處不是同一次計算 |
| D-17 | **待辦＝由已存分數推得的「持續異常期間」**，開案／併案是確定性、可重跑（冪等） | 在評分迴圈裡即時開案：分數已存、開案前當機 → 那件永遠沒開 |
| D-18 | **待辦去重鍵＝線身分＋種類＋資料時間重疊**，不含模型 | evidence_id 含 model_id：換模型就再開（現況漏洞） |
| D-19 ★ | **不另存「已同步」快取**；每輪對回看範圍內的期間都 `upsert_episode`，內容相同時回 `unchanged` 不寫檔 | B 的 `monitor_lines.synced`：快取在 DATA_DIR、待辦在 MODELS_DIR，只還原其中一邊時快取說「已寫」而待辦其實不在 → 永遠不補開，畫面還顯示已同步（C4「沒寫卻回報成功」翻版） |
| D-20 | **異常期間只有兩種情況結束**：出現正常段（解除）；或真實的分段（停機、換產品、不適用列）。無法判讀的段、換 epoch 都不結束 | 照 `runner.alarm_episodes`（遇 unavailable 就結束）：一格壞值就把一件拆兩件。兩者口徑不同，於兩個函式的說明中互相註明（P0-9 精神） |
| D-21 | **待辦仍存 incidents.json，加可重入檔案鎖＋狀態版本號**；SQLite 遷移標「待清理」 | lifecycle §9.1 偏好 SQLite——Rule 7 擇鎖：incidents.json 牽涉 P0-3／P0-4 剛驗過的破壞矩陣、備份、verify、刪除強制關案，搬家要重驗整套；鎖只動 events.py |
| D-22 ★ | **D6 套用線、自家資料新線能不能用「效能未驗證」的模型即時評新資料：等 Q-M1**；裁決前預設「不能」：套用線依封存報告開案、不評新資料；自家資料新線只收資料 | B10 原稿把這件事直接定案；stopgap 定稿 §8.1-4 與任務文字卻預期套用線會評新資料——兩者衝突，屬使用者政策，不由設計者擇定 |
| D-23 | **沒綁來源的舊線（示範資料）也由監控開待辦**：每個 epoch 用 `score_timeline`（與證據頁同一函式、同一停機門檻）回播一次 | 不管舊線：目前 repo 只有這種線，P1-1「沒人開網頁也會開待辦」對它們不成立 |
| D-24 ★ | **異常證據頁不再「看一眼就開待辦」**，待辦一律由自動監控開；頁面加「立即檢查這條線」 | 這不是新問題：報告 P1-1 的工作項本身就是「由後端評分開待辦，不再靠有人看頁面」，使用者以 D3 裁決「現在就做」，故不再列為待裁決（原 OQ-B1） |

---

## 3. 身分與鍵

### 3.1 線身分
- 一律 `ref = policy.line_ref(<registry 完整製程紀錄>)`、比對一律 `policy.same_line(a, b)`（stopgap 定稿 §1.1；與 `replay_workspace._same` 同一規則）。手上只有 pid 時先 `AssetStore.get_process(pid)`。
- 資料庫鍵字串由唯一的輔助函式產生：`monitor.line_key(ref) -> str`（`f"{id}@{created_at}"`）；`ref['created_at']` 為空 → `ValueError`，這條線不監控並明講（不退回只用 pid）。**不得**在別處自行拼接。
- 監控、資料來源（A）兩邊共用這兩個函式，不另立 `(process_id, created_at)` 兩欄格式。

### 3.2 資料流身分
- `stream_id`（uuid hex）：一條只增不改的資料流。`StreamSource.source_id = stream_id`（`poll_once` identity 會納入 → 換資料流一定要新的 `RunnerState`）。
- 綁定版本（binding revision）與資料流的關係見 D-7；`SourceCatalog.binding()` 回傳 `{binding_id, revision, stream_id, predecessor_stream_id, continues_from_ts, …}`。

### 3.3 資料集名稱
- `ws-<快照 id 32 位小寫十六進位>-m<k>`：資料管理快照第 k 個機台（`summary.machines` 已排序；快照不可變所以 k 穩定）。只含 `[a-z0-9-]`（純中文產線名時 `_slug` 會用它當代號組模型檔名，不能含 `:`、`@`）。
- `st-<stream_id>`：資料流整條（只給異常證據頁的逐窗下鑽用，§9.3）。
- 兩者都在 `adapters.registry.build` 內依前綴解析（D-2）；`available()` 清單不變（示範選單不受影響）。新增 `registry.exists(name)`＝已註冊或前綴可解析，`AssetStore.create_process` 改用它檢查。

---

## 4. 資料來源層（新檔 `deploy/ingest.py`；`sources.DataSource` 協定不動）

### 4.1 資料來源設定 SourceSpec（存 `catalog.sqlite3`，封存 JSON；改版＝新 revision，舊版保留）

第一版只做最小契約（Rule 2；真實規格待 Q-M4）：

```jsonc
{
  "id": "uuid", "revision": 2, "kind": "api",            // "api" | "file"
  "title": "A 線 PI API",
  "connection": {                                          // kind=api
    "url": "https://pims.example/api/history",            // 只接受 http/https；不得含「帳號:密碼@」、不得含查詢字串（一律放 params）
    "params": {"tag_group": "L1"},                         // 值只能是文字，或 {"env": "變數名"}（不寫明文；畫面提醒：放在 params 的金鑰會出現在網址，建議放 header）
    "time_params": {"start": "start", "end": "end", "format": "iso_utc"},   // iso_utc | epoch_s（兩種）
    "headers": {"Authorization": {"env": "PIMS_API_TOKEN", "prefix": "Bearer "}},  // header 值只能引用環境變數
    "response": {"format": "json_records", "records_path": "data.items"},   // 或 {"format": "csv", "encoding": "utf-8-sig", "delimiter": ","}；一列＝一個時間點（寬表）
    "timeout_s": 30, "retries": 2, "backoff_s": 5,         // 只用在網頁的「試抓」「抓歷史資料」；自動監控一律 retries=0（§4.6）
    "settle_seconds": 120                                  // 監控時不抓最近 N 秒（資料可能還沒到齊）
  },
  // kind=file：{"folder": "\\\\plant-share\\exports\\L1", "pattern": "L1_*.csv",
  //            "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1, "sheet": null}, "settle_seconds": 60}
  "mapping": { /* 與 create_snapshot 的 mapping 完全相同：timestamp、features、units、timezone、sample_seconds、
                  machine_column/machine、product_column/product、mode_column/mode、campaign_column、invalid_codes、valid_ranges */ },
  "created_by": "王小明", "created_at": "…", "reason": "依 IT 提供的 API 文件 v1"
}
```

- 不做（Rule 2，等 IT 規格）：分頁接續、回傳筆數上限、四種時間格式、長表（tag, time, value）轉寬表、品質旗標、POST、OAuth／Kerberos／NTLM／用戶端憑證。單次請求最多涵蓋 24 小時（內部常數，不是設定欄），超過自動分段。
- 金鑰：只存環境變數名稱；讀不到 → `auth` 錯誤，訊息只寫變數名稱與「哪個程式讀不到」（網頁／自動監控）。**所有存檔文字（抓取紀錄、錯誤訊息與 detail、`monitor_lines`、`monitor_runs`、CLI 輸出、log）在寫出前把本次從環境變數取得的每個值逐字遮成 `***`**（不只遮已知欄位；urllib 例外訊息內含網址也要遮）。

### 4.2 綁定 SourceBinding 與資料流

`catalog.sqlite3` 新表（`CREATE TABLE IF NOT EXISTS`，`user_version` 維持 1，與 `candidate_records`、`replay_heads` 同為加法）：

```
source_records(kind TEXT, id TEXT PRIMARY KEY, body TEXT)       -- kind: spec | binding | pull（歷史抓取紀錄）
line_sources(line_key TEXT PRIMARY KEY, revision INTEGER, binding_id TEXT)   -- 以 expected_revision 擋兩人同時改
```

綁定紀錄（封存、不可改）：

```jsonc
{"id": "…", "revision": 1, "previous_id": null,
 "line": {"id": "a-line", "created_at": "…", "display_name": "A 線"},   // policy.line_ref
 "spec": {"id": "…", "revision": 2},
 "stream_id": "…", "predecessor_stream_id": null, "continues_from_ts": null,   // D-7
 "machine": "L1",                                // 一條線＝一個機台；其他機台的列忽略並計數
 "start_after": "2026-09-30T15:59:00+00:00",     // 只收這個時間之後（預設＝建模資料最後一筆；Q-M2）
 "contract": {"x_columns": [...], "units": {...}, "sample_seconds": 60, "timezone": "Asia/Taipei", "mapping_sha256": "…"},
 "by": "王小明", "reason": "A 線開始自動監控", "at": "…"}
```

資料流檔 `DATA_DIR/streams/<stream_id>.sqlite3`（只增不改；列號＝`row` 主鍵，可直接當 `RunnerState.cursor`）：

```
rows(row INTEGER PRIMARY KEY, ts TEXT, machine_id TEXT, grade_label TEXT, mode TEXT, campaign_id TEXT,
     source_ref TEXT, x BLOB)                       -- x＝float64 陣列位元組（依 contract.x_columns 順序）；NaN＝無效
cursor(id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER, body TEXT)   -- 水位、各檔已讀紀錄、連續失敗次數
corrections(id INTEGER PRIMARY KEY, ts TEXT, col TEXT, kind TEXT, first REAL, later REAL, source_ref TEXT, run_id TEXT, found_at TEXT)
runs(id TEXT PRIMARY KEY, at TEXT, ok INTEGER, body TEXT)                -- 每次抓取一筆（成功或失敗）＝唯一的抓取紀錄
raw(run_id TEXT PRIMARY KEY, sha256 TEXT, body BLOB)                     -- 只存「歷史抓取」與「有更正／格式問題的批次」的原始回傳（zlib）
```

- 寫入順序：運算在交易外；一筆交易「新增列＋更正＋游標（`version` 必須等於讀到的值）＋抓取紀錄」。兩個寫入者同時處理同一條資料流 → 後到的 `busy`，不重複追加、不遺失。
- 監控的線狀態只存這筆抓取紀錄的 `run_id` 參照，不另存一份抓取細節（避免兩份執行紀錄互相矛盾）。

### 4.3 接口（給監控程序）

```python
FetchFn = Callable[[str, dict, dict, float], tuple[int, str, bytes]]   # (url, params, headers, timeout_s) -> (status, content_type, body)；預設 urllib

class SourceCatalog:                       # 建在 DATA_DIR
    def save_spec(self, spec, *, by, reason, expected_revision=None) -> dict
    def spec(self, spec_id, revision=None) -> dict
    def specs(self) -> list[dict]
    def test_spec(self, spec, *, start, end, fetch=None, environ=None, timeout_s=10) -> dict      # 試抓；不封存、不建快照
    def pull_history(self, spec_id, start, end, *, title, by, fetch=None, environ=None, range_confirmed=False) -> dict
        # → create_snapshot 的快照紀錄；量測極限疑似填成規格界限 → 原樣拋 RangeConfirmationRequired（P0-11 Q5）
    def bind_line(self, registry_path, process_id, spec_id, *, machine, start_after, contract, by, reason, expected_revision=None) -> dict
    def binding(self, registry_path, process_id) -> dict | None        # registry 讀不到 → RegistryUnreadable（不回 None）
    def ingest_once(self, stream_id, *, now=None, fetch=None, environ=None, max_rows=100_000, max_files=50,
                    timeout_s=None, retries=0) -> IngestResult       # 不拋 SourceError；只有程式錯誤才拋
    def stream(self, stream_id, x_columns) -> StreamSource
    def runs(self, stream_id, limit=50) -> list[dict]
    def rebase(self, registry_path, process_id, *, start_after, by, reason) -> dict   # 新資料流，從指定時間重收（有稽核）
    def contract_problems(self, binding, bundle, model_record) -> list[str]          # 白話；有問題監控就不評分

@dataclass
class IngestResult:
    ok: bool                         # 有任何失敗一定 False（絕不「失敗但回報成功」）
    status: str                      # "new_rows" | "no_new_data" | "error" | "busy"
    stream_id: str; run_id: str
    new_rows: int; duplicate_rows: int; late_rows: int; skipped_before_start: int; other_machine_rows: int
    corrections: dict                # {"late_fill": n, "changed": n, "later_missing": n, "examples": [...]}
    removed_head: dict | None        # 滾動：{"file", "until_ts"}
    truncated: dict | None           # 變短：{"file", "last_ts_now", "watermark"}
    pending: dict                    # {"files": [...], "rows": n}（本輪上限內沒讀完的，下一輪接著讀）
    watermark_before: str | None; watermark_after: str | None
    newest_data_ts: str | None
    stream_rows_before: int; stream_rows_after: int   # 新列的列號範圍 [before, after)
    notices: list[str]               # 白話
    suspected_excursion: list[str]   # 量測極限疑似遮住真實偏移的參數
    invalid_counts: dict             # 這批各參數被標成無效的筆數（P0-11 宣告命中）
    error: dict | None               # {"code", "message"（白話、已遮金鑰）, "retryable", "detail"}
    elapsed_s: float

class StreamSource:                  # 滿足 sources.DataSource 協定（runner 唯一依賴）
    x_columns: tuple[str, ...]; source_id: str     # = stream_id
    def __len__(self) -> int
    def x_slice(self, start, end) -> np.ndarray     # 依 row 範圍查詢，不整條載入
    def frame(self, start=0, end=None) -> pd.DataFrame   # timestamp(UTC)、machine_id、grade_label、mode、campaign_id、source_ref、各 X
    def last_row_info(self) -> dict | None          # 最後一列的 timestamp 與 SEGMENT_KEYS 欄（給下一條接續資料流做 carry）
```

錯誤碼（`error.code`）：`unavailable`（逾時、拒絕連線、429／5xx、共用資料夾連不到、檔案被鎖、Excel 寫到一半；retryable）、`busy`（retryable）、`auth`、`config`、`format`（格式不符、找不到 records_path、欄位改名或少欄）、`data_invalid`（`normalize_frame` 擋下）、`history_changed`（只剩 §4.4-5 一種情況）、`too_large`（歷史抓取超過 10 萬列或 10 MB）、`registry_unreadable`／`catalog_unreadable`。畫面白話範例沿用 A 原稿 §4.3 表格。

### 4.4 檔案規則（資料夾與單一長大的檔用同一條；★ 以時間為準）

1. **先看 (size, mtime)**：與上次相同的檔直接跳過，不讀內容、不算摘要。修改時間在 `settle_seconds` 內的檔先不讀（可能還在寫）；CSV 最後一行沒有換行字元時那行這次不讀。
2. **CSV 只是變長**：新大小 ≥ 舊大小，且「檔案前舊大小那段位元組」的 SHA256 等於上次記下的值 → 只解析新增的位元組（帶表頭），只正規化新列。**不重新正規化已讀部分**（避開 `MAX_ROWS`；長到幾百萬列也不會停）。
3. **其他變化（Excel、滾動、重寫）**：用監控專用的原始讀取（把 data_workspace 既有讀檔函式的列數上限做成參數，匯入路徑預設值不變）讀出原始列，先只解析時間欄，再把列分三類：
   - 時間 > 水位 → 新列，照收（每輪至多 `max_rows`，剩的下輪接著收，不跳過）。
   - 時間落在「比對範圍」＝資料流最後 2,000 列的時間區間（暫定）→ 與資料流逐筆對帳（第 4 點）。
   - 更早的列 → 不比對，只計數「未核對的舊列」（Rule 6：比對成本有上限）。
   - 比對範圍內，**檔案第一筆時間之前**的資料流列在檔案裡不見了 → **滾動**（`removed_head`），只寫 notices，不是錯誤。
   - **水位之前、檔案最後一筆之後**的資料流列不見了 → **檔案變短**（`truncated`），橘色警告「L1.csv 變短了：原本收到 10/08 09:59，檔案現在只到 09:00；已收的資料不會刪，之後的新資料照常收」，照常監控。
4. **逐筆對帳（容差）**：同時間、同欄的值相對誤差 ≤ 1e-9（或兩者都是同一個無效值）→ 重複，計 `duplicate_rows`。原本是空值、後來有值 → `late_fill`（晚到補值：資料流不改，原值與新值存 `corrections`）。原本有值、後來變空 → `later_missing`。真正不同 → `changed`：**資料流保留第一次收到的值**，新值存 `corrections`，線狀態橘字「有 N 個數值和第一次收到的不同（例：10/08 09:00 TI101 原本 80.1、檔案現在 80.3，L1_1008.csv 第 61 列），系統沿用第一次收到的值；已評分的結果不變」。比對範圍內資料流有、檔案在同時段卻少了的列，也計入不一致。
5. **只有疑似換成另一份資料才停住**：單批比對格數 ≥ 20 列 × 欄數，且（`changed` 格數＋中段遺失列 × 欄數）／比對格數 > **5%（暫定）**；或欄位對應改變（少欄、改名）→ `history_changed`（或 `format`）、這批不收、`ok=False`、線狀態紅字並給出路「修正來源檔，或到產線頁按『從某個時間之後重新開始收』（需填理由）」。其他線照常。
6. **檔案不見了**：只記 notices（只保留最近幾天的匯出排程很常見），不影響進度。
7. **資料夾第一次綁定、舊檔很多**：每輪最多處理 `max_files`（預設 50）個檔、`max_rows` 列，依檔內第一筆時間排序；剩下的寫進 `pending`，畫面寫「還有 N 個檔等下一輪讀」。
8. **時間 ≤ 水位、但資料流沒有的列**（晚到的較早資料）→ `late_rows`：不插進資料流（列號穩定、已評分的時段不錯位；lifecycle §6.2「不沿用 append-only cursor 倒插」），畫面寫「可另做事後檢查」。≤ `start_after` → `skipped_before_start`，只計數。
9. **正規化＝`normalize_frame(raw, mapping)`**，同一組無效值代碼、量測極限、時區規則；每批內同機台時間必須由早到晚，否則 `data_invalid` 並指名原檔列。監控中「數值逐步越過量測極限」**不擋收資料**，照收（該格無效）並在 `suspected_excursion` 醒目指名（擋了等於停止監控一條可能正在偏移的線）。
10. **未宣告的文字（例如「Bad Input」）**：待 Q-M3。**裁決前沿用第四步 Q4**：該批擋下（`data_invalid`）、指名檔名／列號／參數／文字，該線收不到這格之後的新資料，其他線照常——**這代表裁決前 P1-4「一格壞文字不讓監控停止」尚未成立**，完成報告必須寫明。

### 4.5 API 增量規則
- 請求區間半開 `(水位, now − settle_seconds]`，超過 24 小時自動分段；回傳時間必須由早到晚、各筆欄位一致，否則 `format`。
- API 不會回頭重抓已收的時段，所以 settle 之後才被 historian 修正的值看不到（已知限制，揭露於手冊）。
- 回傳同時間重複的列依 §4.4-4 對帳。

### 4.6 自動監控路徑的重試與斷路（Rule 6）
- 自動監控呼叫 `ingest_once` 一律 `retries=0`、逾時 30 秒（下一輪就是重試）；網頁「立即檢查」逾時 10 秒、不重試。
- **同一輪內同一個 SourceSpec（同網址或同資料夾）第一次 `unavailable` 後，本輪其他共用它的線直接跳過**，線狀態寫「同一個資料來源本輪已連不上，略過」。
- 連續失敗 3 次後，下次嘗試間隔加倍（監控間隔 × 2^(n−3)，上限 60 分鐘，暫定）；線狀態寫連續失敗次數、最後一次成功時間、下次嘗試時間。`no_new_data` 與 `error` 分開顯示（P1-4「暫時失敗不當成沒有新資料」）。

### 4.7 成本估計（Rule 6；每分鐘一筆、22 個參數）

| 項目 | 估計 | 處理 |
|---|---|---|
| 資料流列 | 約 250 位元組／列 → 約 130 MB／線／年 | 單一 SQLite 檔、依列號範圍讀；畫面「資料管理 → 資料來源」顯示每條資料流大小 |
| 原始回傳封存 | 只存歷史抓取與有問題的批次 | 一般批次只記 SHA256 |
| 資料夾掃描 | 每輪只 stat；有變的檔才讀 | 第一次綁定限檔數與列數 |
| Excel 長大的檔 | 每次變動整檔重讀，10 萬列約 15–20 秒（報告 §3.2） | 每次抓取記 `elapsed_s`，超過監控間隔一半在線狀態黃字；手冊建議監控用 CSV |
| 檔案數 | 每條資料流 1 個檔 | 不隨時間增加 |

---

## 5. 自家資料建第一個模型（D4／P1-7）

### 5.1 解析器（新檔 `deploy/workspace_datasets.py`）
- `build(name)`：依 D-2 找 DATA_DIR，讀快照的該機台列：timestamp（UTC）、source_row、machine_id、grade_label、mode、campaign_id、各 X、`y_value`＝NaN、**`y_timestamp`＝NaT**（依 `adapters/dataframe.py` 既有慣例；★ 不用 A 原稿「等於 timestamp」的繞法，改修根因，見 §5.4）。x_columns＝`mapping.features`。GroundTruth：`golden_mask` 全 False、`segments` 依（產品、campaign、模式）、`drift_mask=None`。快取鍵＝(DATA_DIR, 快照 id, data_sha256)。
- 快照找不到或摘要不符 → 白話錯誤「找不到這條線的建模資料：資料管理的資料版本『…』（DATA_DIR：…）」；`_score_current` 填 `unavailable_reason`；`storage.inspect` 對該線列一條 Issue，不擋其他線（P0-3）。
- `st-<stream_id>`：同模組另一個解析器，回傳整條資料流（只供 §9.3 下鑽），快取鍵含目前列數；載入時間寫進結果，批次 6 驗收時量測（Rule 6；超過 2 秒要 surface）。
- `catalog.describe(name)`：`ws-`／`st-` 回傳標題（快照標題·機台／資料流標題）；畫面顯示資料源一律用標題，不印內部名稱。

### 5.2 精靈（`frontend/demo_app.py`）
- 第①關資料來源三選一：示範資料／資料管理的資料版本／從 API 抓一段歷史資料（抓完先存成資料版本）。畫面文字沿用 A 原稿 §6.1（含「自家資料沒有標準答案」藍框）。
- **停機門檻**：依 stopgap 定稿 §3.3 #11、#12、§3.4：用目標線的有效值做 `demo.stop_gap_precheck`；全新線用全系統預設；衝突時在 `create_process` 之前擋下並給三步驟。**若使用者對 stopgap Q2 選 (a)**：同一頁出現「這條線的停機門檻（建議 N，只是建議）＋修改人＋理由」，按建模時依 stopgap 定稿 §8.2(a) 的順序：`create_process` → `update_line`（同一組姓名與理由、帶 `policy-version`）→ `snapshot(line=line_ref(get_process(pid)))` → 建模；任一步失敗照實列出已建立的產線與設定。快照的 `values.stop_gap_minutes` 就是該線實際值（stopgap 定稿 §3.2 已確認，A 原稿 §5.4 的疑問已解）。
- 第②關（自家資料）：選段只有自動建議（穩定優先／長度優先）與自選連續區間；不提供「勾選生產批次」（正常基準段必須連續，D-9）。人工確認兩格必勾＋核對人＋依據。自動建議只在「沒有無效值、穩態、取樣不中斷」且長度 ≥ 2×建模最少列數的最早一段內找。
- `build_model_for_process(..., confirmation=…)`（`ws-` 資料集）：①選段先過 `training_problems`（同一產品、全部穩態、同一 campaign、相鄰時間差＝取樣間隔、沒有無效值、每個參數有變異、長度 ≥ 2×max(3W, min_samples_per_dim×p, 30)），不過就不建模、說真正原因（含「選段含 -9999」，不讓英文 `holdout contains unavailable windows` 浮出）；②沒有確認就擋；③`bundle.applicable_products`、`provenance`（快照 id、機台、mapping 摘要、單位、取樣、時區、確認人與依據）一起存。
- **第④關驗收卡（自家資料）要醒目寫出的限制**（★ 紅隊補）：
  > 正常時段會不會亂報：只量了「你確認正常的基準段後半」——這段和建模資料是同一期間，量到的誤報**偏樂觀**。
  > 基準段外的正常資料：未量測（自家資料沒有標記其他已確認正常的期間），所以建模固定用前後各半。
  > 加強檢查：這次**沒有開**（基準段只用前半，太短）。本系統最主要的用途——抓「每支儀表都在規格內、但彼此關係變了」的隱性偏移——在這個模型上**多半用不上**；要用它，需要一段更長的已確認正常資料。
  > 抓不抓得到偏移：未驗證（沒有已知偏移的期間）。品質（Y）：這一版只用製程參數，未評估。
  （加強檢查若因故有開，第三段改成「加強檢查：已開（…）」，依 D1 規則實際結果顯示。）
- 啟用區：依 Q-M1。裁決前（預設 a）：「目前不能啟用：這份資料沒有已知偏移的時段，無法驗證抓不抓得到偏移。這是自家資料本身的限制，不是操作錯誤，換選段也不會改變。這個版本已存成待啟用；**因為沒有現役模型，這條線就算綁了資料來源，自動監控也只會收資料、不會評分或開待辦**。啟用規則正在等專案負責人決定。」

### 5.3 資料管理（`frontend/data_workspace.py`）
- 資料版本卡片：「用這份資料建第一個基準」（說明沿用 A 原稿 §6.5）。
- 加入資料第 1 步分頁「從 API 取得」（欄位只有 §4.1 的最小契約）；金鑰說明改為：「金鑰放在**執行網頁與自動監控的 Windows 帳號**的使用者環境變數裡，這裡只填變數名稱。設定或修改環境變數後，網頁程式和自動監控都要重新啟動才讀得到。」
- 新增「資料來源」區：列設定、試抓、改版、每條資料流的大小與最近 20 次抓取結果。

### 5.4 既有錯誤先修根因
- `acceptance_from_dataset` 在 Y 全無觀測時不建 Y 時鐘（有時區資料＋全 NaT 的 `y_timestamp` 會在 `searchsorted` 拋 `TypeError`，A 試算實際踩到）。配防回歸測試 T-W13。
- `_timeline_scope` 改呼叫共用 `applicable_mask(frame, grades, *, steady_only=True)`（D-10）：沒有 `mode` 欄的資料行為逐位不變。`sources.SEGMENT_KEYS` 本來就含 `mode`，換模式已會切段；D-10 是**在既有分段之外**再加「非穩態列不適用」。實作時須對 `registry.available()` 每個資料集核對有無 `mode` 欄、時間線是否逐位不變（Rule 12；有改變就 surface，不默默接受）。

---

## 6. 監控程序（新檔 `deploy/monitor.py`）

### 6.1 入口
```python
def main(argv=None) -> int     # python -m health_index.deploy.monitor {run-once|loop|status} [--line PID] [--max-windows N]
def run_once(models_dir, data_dir, *, now=None, only=None, max_windows_per_line=120, fetch=None, environ=None,
             budget_s=None, interactive=False) -> RunReport          # 全部依賴可注入；不 chdir、不 import frontend
def status(models_dir, data_dir, *, now=None) -> dict               # 首頁讀
def line_view(data_dir, line_ref, *, since=None) -> dict            # 產線明細與證據頁讀已存分數（含每段的 epoch、模型版本、停機門檻）
def line_key(ref) -> str
```
- `main()` 才做：解析目錄（`storage.resolve_dirs(os.environ, project_root)`）、`chdir(project_root)`（TEP 用相對路徑，報告 A2；★ 不放在 `run_once`，避免污染網頁與測試行程）、設定輪替 log（`DATA_DIR/logs/monitor.log`，5 MB × 3）。
- 結束碼：0＝全部成功；1＝有線失敗；2＝本輪無法開始（登錄或設定讀不到）；3＝另一個監控正在執行。

### 6.2 每輪流程
1. **單一實例**：非阻塞取 `DATA_DIR/monitor.lock`（§8.1 的 `file_lock(blocking=False)`）。拿不到 → exit 3，不寫任何東西。拿到後把上一筆仍是 `running` 的紀錄改成 `interrupted`，寫入本輪 `running`（含 pid、host、兩個目錄）。
2. **讀全域設定**：`AssetStore(registry).list_processes()`、`state = policy.read(data_dir)`、`storage.inspect(ctx)`。任一讀不到 → 本輪 `failed`、`fatal` 寫白話原因與路徑、**不評任何線**、exit 2。這等同 stopgap 定稿 §8.1-1 對每條線「讀不到就暫停、不改用預設值」（設定檔只有一份，所以是全部線一起暫停）。
3. **逐條線**（`only` 時只處理那條；依上次處理時間輪流）：
   1. `ref = policy.line_ref(p)`；缺 `created_at` → 線狀態 `config`「這條線的登錄紀錄缺少建立時間，無法安全記錄進度，自動監控略過它」。
   2. 有效停機門檻：`eff = policy.effective(state, 'stop_gap_minutes', ref)`；同時記 `policy_version = state['version']`。
   3. 模式（§6.6）：`ReplayWorkspace.head()` 有值 → `workspace`；否則有綁定 → `stream`（有現役模型才評分；沒有 → 只收資料）；否則有現役模型 → `static`；都沒有 → 跳過。`head()` 拋錯 → 線錯誤，不猜。
   4. 決定 epoch（§6.4）→ 收資料／評分 → **一筆 `catalog.sqlite3` 交易**寫入分數＋`monitor_state`（`version` 樂觀檢查；不符 → 該線本輪略過）＋線狀態。
   5. 同步待辦（§7.4）；寫不了（storage 擋、事件檔損壞、鎖逾時、`legacy_write_guard` 說已切到工作區）→ 線狀態 `incidents` 錯誤，**分數照存**，下一輪補（冪等）。
   6. 預算：本輪已用時間超過 `budget_s`（預設＝監控間隔 × 0.5）→ 其餘線本輪不處理，線狀態寫「這次沒輪到，下次優先」。
4. 寫本輪 `done`／`failed`；釋放鎖。

`loop`：`while True: run_once(); sleep(監控間隔)`；每輪各自取鎖。

### 6.3 尾段分段（`tail_segments`；★ 修正）
```python
def tail_segments(src, *, cursor, n, stop_gap_minutes, sample_seconds, grades, steady_only, carry) -> TailSeg
    # TailSeg: seg（長度 n；cursor−1 之前填 −2）、每列的段起點旗標、segment_start_ts、新 carry
```
- **上一列**：`cursor > 0` → 用資料流真實的第 `cursor−1` 列（`frame_tail = src.frame(cursor−1, n)`），**不受 epoch 起點限制**；`cursor == 0` 且這條資料流是接續前一條（D-7）→ 用 `carry.last_row`（前一條資料流最後一列的時間與 `SEGMENT_KEYS` 欄、適用性）當虛擬上一列；否則沒有上一列（真正的第一列＝段起點）。
- `applicable = applicable_mask(frame_tail, grades, steady_only=…)`；`ids = sources.segment_ids(frame_tail, stop_gap_minutes=eff.value, sample_seconds=binding.contract.sample_seconds, applicable=…)`——**一律傳綁定契約的取樣間隔**（★ 尾段只有幾列時，不傳會用尾段時間差的中位數，停機長度會被誤當取樣間隔）。
- `seg[c0:] = where(ids ≥ 0, ids + 1, −1)`（去掉虛擬列）。`poll_once(segments=seg)` 只讀 cursor 之後與 `seg[cursor−1]`，結果與從頭整段重算相同（B 試算 T-1：資料分 18 次不規則長大，67 段逐段相同）。
- **停機門檻衝突**：每輪先 `sources.stop_gap_conflict(frame_tail, stop_gap_minutes=eff.value, sample_seconds=contract.sample_seconds)`；衝突 → 不評分、不開案，線狀態寫 `stop_gap_conflict_message(..., source=eff.source, line_name=…, short=True)`，首頁該列放「設定這條線的停機門檻」按鈕（stopgap 定稿 §3.5）。
- **每段分數的 `new_segment`**＝從上一個已評分窗的最後一列（或上一列）到本窗起點之間有段起點——**只看資料本身的段號，不看 epoch 邊界**。`segment_start_ts` 由尾段內最後一個段起點決定，沒有就沿用 `carry`。
- **carry 跨 epoch 承接**：建新 epoch 時把舊 epoch 的 carry 複製過去；資料流接續（D-7）時把舊資料流的 `last_row_info()` 寫進新 epoch 的 carry。

### 6.4 epoch（`resolve_epoch`）
`settings_digest = sha256([mode, model.id, bundle.model_id, stream_id | dataset | replay_binding_id, window, step, k, compute_fwer, eff.value, grades, steady_only, segment_rule])`
- 沒有 epoch → 新 epoch（`first`），stream：`start_row = 0`。
- digest 相同 → 沿用。
- 不同 → 新 epoch、全新 `RunnerState(cursor=start_row)`（計數 0）。stream：同一條資料流 `start_row`＝舊 epoch 的 cursor（已評的不重評、新模型不重看舊資料，lifecycle §9.2）；換資料流 `start_row = 0`。`reason` 記變了哪一項（`model_changed`／`settings_changed`／`stream_changed`／`mode_changed`）。
- **epoch 記錄**：`stop_gap_minutes`、`stop_gap_source`、`policy_version`（★ stopgap 定稿 §8.1-2；`policy_version` 只記錄、不進 digest，否則無關的設定修改也會開新 epoch）。停機門檻改變造成的新 epoch，線狀態與之後開出或併入的待辦歷程寫「本線停機門檻於 10/08 10:00 由 30 改為 120 分鐘（從之後的資料起用新門檻，連續超標次數從 0 重算）」（stopgap 定稿 §8.1-3）。
- **換 epoch 只把計數歸零，不結束異常期間**（D-14）：期間是否結束只看 §7.1 的資料規則。stopgap 定稿 §8.1-3「下一個窗視為新段」在本設計的意思是「計數從 0 起算」（全新 `RunnerState` 保證），不是「異常期間在此結束」——兩者已對齊。
- 模型：`current_model(pid)`（只看已啟用；待啟用不用）。模型檔讀不到或指紋不符 → 線錯誤，不退回舊 epoch。`poll_once` 拋 `runner identity changed` → 這是程式錯誤（epoch 判定漏了某項設定），線錯誤、**不得捕捉後沿用舊計數**。
- `grades`：有 `bundle.applicable_products` 就用；舊模型用 `_timeline_scope` 同一規則算一次存進 epoch。

### 6.5 stream 模式
1. `res = catalog.ingest_once(stream_id, now=now, fetch=fetch, environ=environ)`（§4.6 的重試與斷路）。`ok=False` → 線狀態寫錯誤，**照樣進第 2 步**（之前收了還沒評的照評）。`notices`、`removed_head`、`truncated`、`corrections`、`late_rows`、`suspected_excursion` 照抄進線狀態。
2. **沒有現役模型**（自家資料線在 Q-M1 裁決前就是這樣）→ 只收資料；線狀態 `no_active_model`：「這條線還沒有現役模型（偵測力未驗證，等待決定），自動監控只收資料：已收到 10/08 09:59，不評分、也不開待辦。」燈號灰色，**不得是綠燈或 ok**。
3. 契約：`catalog.contract_problems(binding, bundle, model_record)` 有問題 → 不評分，線狀態 `contract`（例「TI101 單位：模型 °C、來源 K；本版不自動換算」）。
4. `src = catalog.stream(stream_id, bundle.x_columns)`；讀 `RunnerState`；`tail_segments` → `poll_once(..., segments=seg, max_windows_per_poll=max_windows_per_line)`。
5. 對 `raw_alarm=True` 的段補算 `confidence`、`alarms.build_alarm_event` 的層與 RBC 排行、`direction`（§7.3）；`nonfinite_input` 的段指名儀表與原檔位置（`source_ref`）。
6. 線狀態 `light`＝最後一個 `status != not_applicable` 的段（與 `_current_window` 同定義）。`backlog_windows = (n − cursor) // w`，> 0 時寫「還有 N 段資料等下一輪評分」（不跳過）。
7. 資料停止更新：`now − newest_data_ts > eff.value + 監控間隔` → 黃字提醒（不是錯誤，可能真的停機）。
   - **由 GAP-R1.1.2.3 取代**（2026-10-15，`designs/p3/gap/GAP-R1.1.2.3_outage_events.md` 批 a）：停送改看「最後一次收到新資料的系統時間」並記成事件、首頁燈號改「無法判斷」；這行黃字改成依資料時間的延遲說明，停送中不顯示。

### 6.6 static 與 workspace 模式
- **static**（沒綁來源、有現役模型；目前的示範線）：每個 epoch 算一次 `demo.score_timeline(bundle_path, dataset, stop_gap_minutes=eff.value, stop_gap_source=eff.source, line_name=…)`（與證據頁同一函式、同一停機門檻；T9 掃描涵蓋），`all_points` 轉成段格式存入 `monitor_scores`；之後同一 epoch 不再算。製程待辦用 `persisted_alarm`；品質待辦用 `y_quality_raw`／`y_quality_persisted`（`kind="quality"`，嚴重度沿用 `quality_incident_decision`）。首頁燈對 static 線不改（仍是 `_score_current`，P0-9 已驗證一致）。
- **workspace**（D6：資料管理套用的線）：讀 `ReplayWorkspace.current(registry, pid)` 的封存 `result.points`（不重算）。epoch 鍵＝replay binding id。換段只能從 `segment` 段號看出（`score_snapshot` 不輸出不評分窗），`new_segment` 由段號判斷。主因：載入該報告的模型與資料版本，對最嚴重段跑 `build_alarm_event`；失敗 → `top_cause`＝「（見資料管理報告 {report_id}）」、嚴重度只依健康度且上限「注意」。待辦標題前綴依版本來源：工作區 r≥1 → `OFFLINE_UNVERIFIED`（「離線回播・效能未驗證」）；r0 原登錄版本快照（`_capture_legacy`）→ `BASELINE_REPLAY`（「原登錄版本快照・離線回播」）（★ 與 `ReplayWorkspace.asset` 的標示一致）。報告用的停機門檻與這條線目前有效值不同時，待辦寫「此待辦依驗證報告（停機門檻 a 分鐘）；這條線目前設定 b 分鐘」（stopgap 定稿 §8.1-4 的揭露；是否改用目前值評新資料見 Q-M1）。
- **workspace 線又綁了即時來源**：Q-M1 裁決前不用工作區模型評新資料（D-22），線狀態寫明「這條線使用資料管理套用的版本（離線回播・效能未驗證）：待辦依該份檢查報告開立；新資料只收、不即時評分」。**套用確認框**新增一句（★）：「這條線目前有自動監控在評新資料；套用之後，自動監控會改成依這份檢查報告開待辦，新資料不再即時評分（直到回退或另建模型啟用）。」
- **已知但本次不處理的不一致**（★ 揭露）：資料管理的 `score_snapshot` 以各段自己的起點切窗，時間線與 runner 從第 0 列起用全域列號切窗；同一份 `ws-` 資料在資料管理（workspace 線）與首頁／監控（static、stream 線）看到的窗邊界不同。D-10 只對齊了「非穩態不評分」。寫進 `data_model_lifecycle.md` 已知限制與產線頁說明。

### 6.7 監控表（`catalog.sqlite3`，`CREATE TABLE IF NOT EXISTS`，`user_version` 維持 1）
```sql
monitor_lines (line_key TEXT PRIMARY KEY, version INTEGER NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL);
monitor_epochs(id TEXT PRIMARY KEY, line_key TEXT NOT NULL, body TEXT NOT NULL);            -- 寫一次不改
monitor_state (epoch_id TEXT PRIMARY KEY, version INTEGER NOT NULL, runner TEXT NOT NULL, carry TEXT NOT NULL);
monitor_scores(epoch_id TEXT NOT NULL, start_row INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(epoch_id, start_row));
monitor_runs  (id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, ok INTEGER, body TEXT NOT NULL);
```
- epoch body：B 原稿 §3.2 格式，`binding_id` 改 `stream_id`，加 `policy_version`、`carry_from`。
- 每段分數 body：`asdict(WindowScore)`＋`start_ts`、`end_ts`（UTC 帶時差）、`new_segment`、`segment_start_ts`、`data_product`、`invalid_inputs`；超標段另有 `confidence`、`layers`、`top`（前 5）、`direction`。
- 線狀態 body：B 原稿格式，**拿掉 `incidents_synced`、`synced`**；`last` 加 `ingest_run_id`（參照 §4.2 的抓取紀錄）、`next_try_at`；加 `light.stale`（§9.1）。

### 6.8 計算成本（Rule 6）
沿用 B 原稿 §4.7：stream 每段約 0.07 秒（未開加強檢查）～1.4 秒（開了的整段建模模型）；首次補評每輪最多 120 段、不跳窗；分段 O(新列數)；只對超標段算 RBC；static 每 epoch 一次（tep_tp 約 5.5 秒）；首頁 stream 線一次 SQL；單線耗時超過監控間隔一半 → 首頁黃字。

---

## 7. 待辦（事件）生命週期

### 7.1 由分數推出持續異常期間（新檔 `deploy/episodes.py`，純函式 `incident_episodes(points, kind)`）
- **輸入（★）**：
  - stream：同一條線、**同一條資料流鏈**（資料流與它接續的前後資料流，D-7）所有 epoch 的分數，依資料時間串接（列號互不重疊）。`rebase` 開出的新資料流另起一條鏈（時間可能重疊，靠 §7.2 的時間重疊去重）。
  - static／workspace：**只用目前 epoch**（每個 epoch 都重播同一批資料，交錯排列會錯誤地解除或延長期間）；舊 epoch 的期間早已寫進待辦，新 epoch 的期間靠 §7.2 時間重疊併入。
- **回看範圍（★ 以資料時間為準）**：從「該線已評分的最新資料時間往回 30 天」與「最早一個未解除期間的開始」取較早者；不用牆鐘。
- **規則**（依資料順序；epoch 邊界不中斷）：
  - `new_segment=True` 或 `status=not_applicable` → 進行中的期間結束（`end_reason="segment_end"`，不代表已解除）。
  - `status=unavailable` → 期間不結束，`interrupted_windows += 1`；計數重置事件。
  - 超標（raw）：有進行中的期間 → 延長 `last_seen_ts`，健康度更低就換 `worst`；沒有 → 若 `persisted` 就開始新期間，`start_ts`＝最近一次計數重置事件之後的第一個超標段的開始（計數重置事件＝正常段、unavailable、not_applicable、new_segment、**epoch 起點**；與 `poll_once` 的連續計數一致），`confirmed_ts`＝本段結束。
  - 正常（raw=False）→ 進行中的期間解除（`cleared_ts`、`end_reason="cleared"`）。
- 一直「單次超標→無法判讀→單次超標」從未持續 → 不開案（第四步 Q3：計數規則不改），線狀態與產線頁醒目寫「有 N 次超標被無法判讀的時段打斷，可能其實持續存在」（`data_workspace.interrupted_alarms` 同口徑）。
- 與 `runner.alarm_episodes` 口徑不同（那邊遇 unavailable 就結束）：兩個函式的 docstring 互相註明，`alarm_episodes` 不改（`replay_to_file` 在用）。
- 所有時間在函式入口統一換成 UTC aware；沒時差的字串依既有 `_parse_aware` 規則視為本機時區再換 UTC（★ 示範資料與舊案 `detected_at` 不帶時差、stream 帶時差，混比前先統一）。

### 7.2 開案、併案（`IncidentStore.upsert_episode`，在事件檔鎖內）
```python
def upsert_episode(self, *, line: dict, kind: str, episode: dict, evidence: dict, severity: str, health: float,
                   confidence: float | None, top_cause: str, top_contributors: list, direction: dict | None,
                   n_layers_consistent: int, data_product: str | None, source_mode: str, model_version,
                   now: str, display_name: str, title_prefix: str | None = None,
                   line_alive: Callable[[], bool] | None = None) -> tuple[dict, str]   # "created" | "merged" | "unchanged" | "line_deleted"
```
1. 鎖內先呼叫 `line_alive()`（監控傳入「重讀 registry、這條線存在且未刪除」）；False → 回 `line_deleted`、不寫（★ 修刪除產線競態：`soft_delete_process` 先標刪除、後關未結案；監控若在標刪除之前通過檢查而開案，刪除流程之後的強制關案會關掉它）。
2. 候選＝`policy.same_line(it.line, line)`（舊案無 `line` 欄：`product == pid` 且 `opened_at ≥` 這條線的建立時間）、同 `kind`、資料期間 `[start_ts, last_seen_ts]` 有交集（舊案無 `episode`：`detected_at` 落在新期間內）。
3. 沒有候選 → 開新案（歷程 `system_open`，`by="自動監控"`）；`late_detection_s`＝現在 − `confirmed_ts`。
4. 有候選 → 併入最早那件（其餘記 `related`，不自動合併人已處理的案）：
   - `evidence` 依 `key`（model_id＋epoch_id 或 report_id）更新或新增；`episode` 範圍取聯集；`signal` 依新期間更新。
   - **未關案**：新的最嚴重段更嚴重 → 更新 `health、confidence、severity、top_cause、top_contributors、direction、n_layers_consistent、window`，歷程 `severity_up`（原值、新值、哪個模型、哪段資料時間）。
   - **已關案**：不重開、不改嚴重度與主因（歷程 `system_merge`）。★ 只有新證據裡資料時間 **晚於 `closed_last_seen_ts`** 的超標段才計入 `after_close`（`count`、`last_ts`）；重評同一段歷史只記歷程、不加紅框。舊案關閉時沒有記 `closed_last_seen_ts` → 第一次併入時以該期間的 `last_seen_ts` 建立基準、不計入。
   - 系統更新不改 `status_rev`。
   - 內容與上次相同 → `unchanged`，**不寫檔**。
5. 訊號解除不自動關案：`signal="cleared"`，待辦顯示「異常已解除（資料時間 …），請確認後結案」。

### 7.3 嚴重度、主因、偏高偏低
- 嚴重度＝既有 `events.severity_of`（不改規則），取期間內最嚴重；主因＝最嚴重段 RBC 排行第一（`alarms.build_alarm_event`，與證據頁同一算法），有位號表時顯示位號。
- `direction`：`z = (該段平均 − hi.mspc_.mean_[j]) / hi.mspc_.std_[j]`，是描述、不是另一個告警判斷。★ `|z| ≥ 1`：「約高於（低於）正常 3.2 個波動」；`|z| < 1`：「這個參數的數值本身沒有明顯偏高或偏低（約 0.2 個正常波動），異常在於它和其他參數的關係改變」（隱性多變量偏移常見）。
- 待辦存 `episode.start_ts`、`segment_start_ts`、`data_product`、`line.display_name`、`direction`——日後 SMTP（P2-6）需要的內容。本版不寄信。

### 7.4 同步（`monitor.sync_incidents`，冪等、無快取）
1. 依 §7.1 的輸入與回看範圍算期間。
2. 在 `ReplayWorkspace(data_dir).legacy_write_guard(registry, pid)` 內：`may_write=False`（剛被切到工作區）→ 本輪不寫，下一輪改走 workspace 模式；`storage.inspect(ctx).blocks('open_incident', pid)` → 不寫，線狀態寫 storage 的白話原因。
3. 對每個期間呼叫 `upsert_episode`（事件檔鎖內）；全部 `unchanged` 時不寫檔。
4. **離開 guard 之後**才寫 `monitor_lines`（★ guard 持有 `catalog.sqlite3` 的 `BEGIN IMMEDIATE`，在它裡面用另一個連線寫監控表會被自己擋住）。
5. 鎖的順序固定：先 SQLite 寫鎖、再事件檔鎖；網頁認領／關案只拿事件檔鎖，套用只拿 SQLite 寫鎖 → 不互鎖。
6. 當機發生在「分數已存、待辦未寫」之間 → 下一輪照算、照 upsert → 補開恰好 1 件；從備份把 incidents.json 還原成較舊版本 → 下一輪把缺的補回且不重複。

### 7.5 人的動作（P1-3）
```python
def ack(self, incident_id, *, by, at=None, expected_status_rev=None) -> Incident
def close(self, incident_id, *, note, by, at=None, reason="real", expected_status_rev=None) -> Incident   # 記 closed_by、closed_last_seen_ts；不再改 ack_by
def reopen(self, incident_id, *, by, reason, at=None, expected_status_rev=None) -> Incident              # 新；清 closed_at、mttr_sec、closed_last_seen_ts（舊值留在歷程）
class IncidentChanged(ValueError)   # 「這件待辦剛被 乙 於 10:05 關案…」
```
狀態轉換、`status_rev`、歷程、`mttr_sec` 規則沿用 B 原稿 §5.5。`expected_status_rev=None` 只給系統動作（刪除產線強制關案）。新增 `snapshot()`（加鎖讀全部，給 `storage.inspect` 用；★ 取代 inspect 直接呼叫 `_load`）。

### 7.6 待辦欄位（incidents.json；全部有預設值）
沿用 B 原稿 §3.3，加 `closed_last_seen_ts`、`related`、`title_prefix`、`stop_gap`（`{minutes, source, policy_version}`，stopgap 定稿 §3.3 #6 要求開出的待辦可追溯門檻）。舊案缺欄位一律有預設；舊 `close()` 會把關案人寫進 `ack_by`，舊案關案人顯示「（舊紀錄未記錄關案人；當時的 ack_by 可能是關案人）」。

---

## 8. 並發

### 8.1 檔案鎖（新檔 `deploy/filelock.py`）
```python
@contextmanager
def file_lock(path, *, timeout_s=15.0, blocking=True)    # 鎖 path + ".lock" 的第 0 個位元組
class LockBusy(ValueError)                                # 「另一個程式正在寫入，請稍後再試」
```
- ★ **可重入**：每個正規化後的路徑在本行程有一把 `threading.RLock`，另以執行緒區域變數記深度；深度 0→1 時才拿作業系統鎖（Windows `msvcrt.locking(LK_NBLCK)`＋短暫重試到逾時；POSIX `fcntl.flock`），1→0 才放。同一執行緒巢狀呼叫不會自己卡自己；不同執行緒先在 RLock 上排隊，不靠忙等。
- 程式當機或被關掉時作業系統自動釋放。只在本機磁碟有效（網路磁碟不支援，手冊明講；NOT VERIFIED）。
- `.lock` 檔不打包進備份。

### 8.2 待辦檔
- ★ **鎖包住每個公開方法的整段讀改寫**（`list`、`stats`、`snapshot`、`open_incident`、`record_evidence`、`unseen_windows`、`ack`、`close`、`reopen`、`upsert_episode`）；`_load`／`_save`／`_update`／`_next_id` 是內部函式、假設已持鎖、不自己取鎖。讀也鎖（Windows 上另一個程式開著檔時 `os.replace` 會失敗）。
- B 試算 T-2：現行寫法 68 件只存下 66～67 件；加鎖原型 3 次都是 68 件。

### 8.3 其他寫入者
| 衝突 | 處理 |
|---|---|
| 兩個監控同時跑 | `monitor.lock` 非阻塞；第二個 exit 3 |
| 同一 epoch 兩個寫入者 | `monitor_state.version` 樂觀檢查 |
| 同一條資料流兩個寫入者（監控與網頁「立即檢查」） | 資料流游標 `version` 檢查 → `busy` |
| 監控開案 vs 網頁認領／關案 | 同一把事件檔鎖；系統更新不動 `status_rev` |
| 監控開案 vs 套用 | `legacy_write_guard`；監控表在 guard 外寫 |
| 監控 vs 刪除產線 | `upsert_episode` 鎖內 `line_alive` 檢查＋刪除流程後的強制關案 |
| 監控 vs 備份／import-legacy／acknowledge | 這三個工具先試拿 `monitor.lock`，拿不到 →「自動監控正在執行，請先停用工作排程或關掉監控視窗」；`storage.backup` 對 `DATA_DIR` 下**每個** `*.sqlite3`（含 `streams/`）都用 SQLite backup API 複製並檢查 `-journal`／`-wal`（目前只處理 `catalog.sqlite3`） |

---

## 9. 畫面（白話草稿；未列者沿用 A 原稿 §6、B 原稿 §7）

### 9.1 首頁
- 頂端「自動監控」列：沿用 B 原稿 §7.1 各狀態，修改：
  - 從未執行：「自動監控還沒有執行過。現在沒有人開網頁時，不會評分、也不會開待辦。若已經設定了排程，請確認排程用的 HEALTH_INDEX_DATA_DIR 和本畫面相同（本畫面：D:\…\data\workspace）——兩邊不同時，本畫面讀不到監控的紀錄。」（★ 資料夾不同的盲點）
  - 可能停擺（紅）：加「紀錄檔：D:\…\logs\monitor.log」。
  - 執行中太久：超過 2 倍間隔黃字；超過停擺門檻改紅字。網頁以非阻塞方式試拿 `monitor.lock`：拿得到（程式其實已不在）就顯示「上次執行已中斷（09:40 開始），下一輪會重新執行」，並立即放掉鎖。
  - 「資料夾不同」黃字只在 DATA_DIR 相同、MODELS_DIR 不同時出現得了（文件與手冊寫明此限制）。
- 每條即時線：★ `scored_until_ts` 對應的監控紀錄超過停擺門檻沒更新 → 燈號改灰色「過期：自動監控已超過 15 分鐘沒有更新這條線（最後結果是 10:05 的健康）」，不顯示綠燈。
- 線狀態小字：沿用 B 原稿 §7.2，增修：
  - 滾動：「L1.csv 只保留最近 7 天：舊資料已從檔案移除（正常），新資料照常收。」
  - 變短（橘）：「L1.csv 變短了：原本收到 10/08 09:59，檔案現在只到 09:00。已收的資料不會刪，之後的新資料照常收。」
  - 數值被修正（橘）：見 §4.4-4。
  - 沒有現役模型（灰）：見 §6.5-2。
  - 斷路：「同一個資料來源本輪已連不上，略過；連續失敗 5 次，下次 10:25 再試。最後一次成功：09:45。」
  - 停機門檻衝突：stopgap 定稿 §4.4 短版＋按鈕。

### 9.2 產線明細
- stream 線讀 `monitor.line_view`；跨多個 epoch 時，★ 每段標示是哪個模型版本、哪個停機門檻評的，換模型、改門檻的那一點在圖上畫垂直線並標註（例「10/08 09:12 改用 v3」「10:00 停機門檻 30→120」）。

### 9.3 異常證據頁（★ 三處一致）
- 頁面不再開待辦（D-24）；頂端「這一頁只顯示評分結果，不會開待辦。待辦由自動監控開立（上次 10:05）。［立即檢查這條線］」。
- **stream 線**：時間線改讀 `monitor.line_view`（與首頁、明細同一份已存分數）；點某一窗下鑽 → `window_detail(bundle_path, f"st-{stream_id}", start, end, …)`（資料流列號只增不改，與已存分數的 `start`／`end` 一致）。頁首註明「資料來源：A 線 PI API（即時資料流）」。
- static 線：維持 `score_timeline`（與監控 static 模式同一函式、同一門檻）。
- workspace 線：維持現行封存證據。
- 「立即檢查這條線」：在網頁程式裡呼叫 `monitor.run_once(only=pid, interactive=True)`——逾時 10 秒、不重試、套用全站「計算中」鎖定；拿不到 `monitor.lock` →「自動監控正在執行，請稍後再看結果」。

### 9.4 待辦清單與卡片
沿用 B 原稿 §7.3，修改：
- 偏高偏低依 §7.3 兩種寫法。
- 關案後紅框只在 §7.2 的 `after_close.count > 0` 時出現：「這件已於 10:05 由 乙 關案，但關案之後的資料仍有 4 段異常（最後 11:00）。若問題沒有解決，請按『重開』。」
- 停機門檻改變（歷程與卡片）：「本線停機門檻於 10/08 10:00 由 30 改為 120 分鐘」。
- D6 標題前綴依 §6.6。
- 補評歷史資料：依 Q-M2。

### 9.5 資料來源卡（產線頁、精靈第⑤關）
- ★ 收資料與評分分兩行顯示，不能只寫「抓取成功」：
  > 收資料：A 線 PI API（設定第 2 版）｜機台 L1｜已收到 10/08 09:59｜上次 10:05 成功，新增 5 筆
  > 評分：自動監控 v3｜已評到 10/08 09:00｜還有 0 段等評分
  > （沒有現役模型時）評分：**未進行**——這條線還沒有現役模型，自動監控只收資料、不評分、不開待辦。
- 改綁時說明哪種修改會從目前水位接續、哪種要從頭重收（D-7）。

### 9.6 判斷規則設定新增一列
「自動監控間隔」（分鐘，預設 5，1–1440，`scope='live'`，修改需姓名與理由、有稽核）：說明「這個值要和工作排程器的設定一致（系統讀不到工作排程器）。首頁超過 3 倍這個時間沒有完成一輪，就顯示『可能已停擺』，即時線的燈號變灰。」（停擺倍數 3 為暫定）

---

## 10. 手冊「啟動自動監控（Windows）」（只寫文件，不自動改系統；步驟 NOT VERIFIED）
1. **金鑰（有用 API 時）**：在「執行排程的那個 Windows 帳號」設定使用者環境變數（開始 → 搜尋「編輯您帳戶的環境變數」，或請 IT 用 Credential Manager 等方式提供），變數名稱與資料來源設定裡填的相同。**絕不寫進任何 .cmd、.bat 或專案資料夾的檔案。** 設好之後，網頁程式和自動監控都要重新啟動。
2. **啟動檔**：把手冊附的 `start_monitor.cmd` 範本複製到**專案資料夾以外**（例如 `D:\plant\start_monitor.cmd`；repo 的 `.gitignore` 也加入 `start_monitor.cmd`）。範本只有：`HEALTH_INDEX_MODELS_DIR`、`HEALTH_INDEX_DATA_DIR`（與網頁相同，網路位置一律寫 `\\server\share\…`，不要寫 Z: 這類磁碟機代號）、`PYTHONPATH`、以及
   `"D:\奇美\PIMS資料分析\.venv\Scripts\pythonw.exe" -m health_index.deploy.monitor run-once >> "%HEALTH_INDEX_DATA_DIR%\logs\monitor.log" 2>&1`
   （用 pythonw 避免每 5 分鐘跳出黑視窗；程式起不來時原因會留在 log。）
3. **工作排程器 →「建立工作」**：觸發程序「每 5 分鐘重複、無限期」；動作指向 `start_monitor.cmd`；勾「不論使用者是否登入均執行」（這時磁碟機代號無效，所以第 2 步要用 UNC 路徑，並確認這個帳號有共用資料夾的讀取權限）；「如果工作已在執行」選「不要啟動新的執行個體」；**條件**頁取消「只有在電腦使用 AC 電源時才啟動」（筆電預設勾選），電腦會睡眠時勾「喚醒電腦執行此工作」或調整電源設定（睡眠期間監控會停）。
4. 驗證：開網頁看首頁「自動監控：最後一次 … 完成」；或執行 `… monitor status`；排程器「上次執行結果」非 0 的意思：1 有線失敗、2 無法開始、3 另一個監控正在執行。
5. 手動方式：命令列執行 `… monitor loop`，視窗不要關；關掉後首頁會在 15 分鐘後顯示「可能已停擺」。
6. 備份前先停用工作排程（或關掉監控視窗）；備份工具也會檢查。
7. 已知限制：放在網路磁碟的資料夾不支援（檔案鎖不可靠）；API 在 settle 時間之後才被修正的值不會被重抓。

---

## 11. 改動點（檔案／函式）

| 檔 | 改什麼 | 批次 |
|---|---|---|
| **新** `deploy/filelock.py` | `file_lock`（可重入）、`LockBusy` | 1 |
| `deploy/events.py` | 公開方法整段加鎖；`Incident` 新欄位（皆有預設）；`ack/close` 加 `expected_status_rev`、歷程、`closed_by`、`closed_last_seen_ts`；新增 `reopen`、`snapshot`、`IncidentChanged`；`open_incident`、`unseen_windows`、`record_evidence` 保留 | 1；`upsert_episode` 在 2 |
| `deploy/storage.py` | `inspect` 改用 `IncidentStore.snapshot()` | 1 |
| `frontend/workbench.py`、`frontend/demo_app.py` | `act_on_incident`／`_event_action` 帶 `expected_status_rev`、加重開；`event_list` 歷程與欄位 | 1 |
| `deploy/demo.py` | `incidents_to_csv` 加 `closed_by` 等欄（加在後面） | 1 |
| **新** `deploy/episodes.py` | `incident_episodes`、時間統一、`direction_text` | 2 |
| `frontend/demo_app.py` `_run` | 開案改用 `incident_episodes`＋`upsert_episode`（批次 2，仍由頁面觸發）；批次 3 移除頁面開案、加「立即檢查」 | 2、3 |
| `runner.alarm_episodes` | 只改 docstring 註明口徑不同 | 2 |
| **新** `deploy/monitor.py` | §6、§7.4 | 3（static／workspace）、5（只收資料）、6（stream） |
| `deploy/policy.py` | `SETTINGS['monitor_interval_minutes']` | 3 |
| `deploy/demo.py` `assets_overview` | `monitor` 區塊；stream 線燈號讀 `monitor.status`、過期灰燈 | 3、6 |
| `deploy/storage.py` `backup`、`import_legacy`、`acknowledge`、`_collect` | 試拿 `monitor.lock`；跳過 `*.lock`；每個 `*.sqlite3` 用 backup API | 3、5 |
| `replay_workspace` 套用確認文字（前端） | §6.6 新句 | 3 |
| docs | `deploy_guide.md`（§10）、`data_model_lifecycle.md`（§10 新增 M4 最小版、已知限制）、`functional_design.md`（待辦生命週期）、`model_registry_design.md` 不變式 4 | 3、4 |
| `adapters/registry.py` | 前綴解析器（`ws-`、`st-`）、`exists()`；`available()` 不變 | 4 |
| **新** `deploy/workspace_datasets.py` | §5.1、`applicable_mask`、`auto_golden` | 4 |
| `deploy/assets.py` | `create_process` 用 `exists()`；`record_build(provenance=…)` | 4 |
| `deploy/demo.py` | `golden_arg_from_spec`、`build_model_for_process(confirmation=…)`、`_timeline_scope`（呼叫 `applicable_mask`）、`score_timeline` 的 `nonsteady` 原因、`_score_current` 解析失敗原因 | 4 |
| `deploy/acceptance.py` | Y 全無觀測不建 Y 時鐘（§5.4） | 4 |
| `deploy/candidate_workspace.py` | 抽出 `training_problems`（訊息逐字不變） | 4 |
| `deploy/catalog.py` `describe` | `ws-`／`st-` 標題 | 4 |
| `frontend/demo_app.py`、`fleet.py`、`workbench.py`、`data_workspace.py` | 精靈第①②④關、資料源顯示改標題、「用這份資料建第一個基準」 | 4 |
| `deploy/activation.py`、`assets.activate_model` | 只有 Q-M1 選 (b) 才改 | 4b |
| **新** `deploy/ingest.py` | §4（檔案部分在 5，API 部分在 7） | 5、7 |
| `deploy/data_workspace.py` | 原始讀檔函式的列數上限做成參數（匯入預設不變） | 5 |
| `frontend/fleet.py`、`demo_app._run` | stream 線讀已存分數、`st-` 下鑽、epoch 標記 | 6 |
| `frontend/data_workspace.py` | 「從 API 取得」分頁、資料來源區 | 5（檔案）、7（API） |
| 測試 | 見 §14；stopgap T9 的 AST 掃描清單加入 `tail_segments`、`segment_ids`、`segment_starts`、`stop_gap_conflict`（`stop_gap_minutes` 不得是字面 None），並與「每個 `poll_once(` 都有 `segments=`」「監控表鍵只經 `line_key`」合成一支掃描測試 | 3 起逐批擴充 |
| **不動** | `detectors/`、`health.py`、`interface.py`、`runner.poll_once`／`RunnerState`、`sources.segment_*` 規則、`alarms.py` 算法、嚴重度規則 | — |

---

## 12. 向後相容
- 示範資料：前綴解析器只處理 `ws-`、`st-`；`available()` 不變；`applicable_mask` 的非穩態規則只在有 `mode` 欄時生效 → 時間線、首頁、驗收數字逐位不變（批次 4 以測試核對所有 available 資料集）。
- registry.json：只多 `ws-` dataset、模型 `provenance`（Q-M1 選 b 時另有 `activation_mode`），`_SCHEMA_VERSION` 維持 1。舊程式讀到 `ws-` 線 → 該線灰燈「資料不可得」，不影響其他線。
- `catalog.sqlite3`：新表都是 `CREATE TABLE IF NOT EXISTS`，`user_version` 維持 1；新增 `streams/*.sqlite3`、`logs/`、`monitor.lock`。
- incidents.json：只加欄位；不做一次性改寫；第一次寫入時整檔重寫、舊案內容原樣保留。舊程式讀到新欄位會在 `Incident(**it)` 失敗 → 不支援降版（與 stopgap 定稿同類限制；目前不上傳）。
- 異常證據頁不再開案（行為改變）：畫面明講；既有斷言「點進去會開案」的測試改成斷言「不開案、有立即檢查按鈕」。
- `demo.ingest_incidents`：產品程式沒有呼叫端；不刪（Rule 3），仍在 T9 掃描內，列為死碼待清理。stopgap 定稿 §8.1-1「排程呼叫 `ingest_incidents`」由本設計的 `upsert_episode` 取代，實質相同（同一個門檻、同樣可追溯）；批次 3 同步更新該處文件說明。

---

## 13. 實作批次與順序（每批：先補編碼 WHY 的測試→紅→綠；`pytest tests/` 全綠、mypy 淨新增 0（`scratchpad\p4\cmp2.py`）才 commit `[verified]`；依 CLAUDE.md 審核獨立性，每批 commit 前派 ≥2 視角獨立紅隊複審）

| 批 | 範圍 | 驗收方式 | 依賴 |
|---|---|---|---|
| **0** | stopgap 定稿落地（policy `lines`、`resolve`／`effective`／`line_ref`／`same_line`、AST 掃描 T9、精靈衝突前置檢查） | stopgap 定稿 §7 T1–T25 | 無（另一份設計） |
| **1 待辦存放與人的動作（P1-3）** | `filelock.py`；`events.py` 加鎖、新欄位、`ack/close/reopen`、`IncidentChanged`、`snapshot`；`storage.inspect` 改用 `snapshot`；待辦畫面（認領／關案／重開、歷程、衝突黃框）；CSV 欄位 | I6、I7、I8、I9（多程序＋多執行緒各 68 件）、I10、I11、I15、L1–L3；手動：兩個瀏覽器分頁同時關同一件，第二個看到黃框 | 無（可與 0 並行，但依序 commit） |
| **2 異常期間與去重（P1-2）** | `episodes.py`；`upsert_episode`（時間重疊、`after_close` 基準、`line_alive`、時區統一）；`_run` 改用它（**仍由頁面觸發**，避免本批完成時系統沒有任何開案路徑）；`alarm_episodes` docstring | I1、I2、I3（改寫）、I3b、I4（static 重播部分）、I5、I13、I17（混合時區）、I18（刪除競態） | 1；0（`_run` 的門檻） |
| **3 自動監控入口：static＋workspace（P1-1 前半、D6）** | `monitor.py`（run-once／loop／status、單一實例鎖、run 紀錄、exit code、epoch、static 與 workspace 模式、sync、預算、log）；監控表；首頁監控列與停擺判定；`_run` 停止開案＋立即檢查；`monitor_interval_minutes`；備份互斥；套用確認框新句；手冊與 `start_monitor.cmd` 範本、`.gitignore`；掃描測試合併 | M7、M8、M13、M15、M16、M17、M18、M19、M23（static 回看以資料時間）、I4、I12、I14、I16、D1、D3、D4、T26（static：改門檻→新 epoch、計數歸零、揭露）、S1；手動：關掉網頁跑 `run-once`，待辦出現 | 2、0 |
| **4 用自家檔案資料建第一個模型（P1-7 檔案部分）** | `ws-` 解析（環境變數）、`workspace_datasets`、`exists()`、`training_problems`、精靈第①②④關、資料管理按鈕、`provenance`／`applicable_products`、`applicable_mask`、acceptance Y 時鐘根因、`_score_current`／`storage.inspect` 找不到資料的訊息；停機門檻依 stopgap Q2 的裁決（未裁決＝(b) 三步驟） | T-W1–T-W13；手動：T3 任務用一份 CSV 從匯入走到「待啟用」 | 0（可與 1–3 並行開發，依序 commit） |
| **4b 效能未驗證啟用（只在 Q-M1 選 b）** | `activation_blockers` 只對 `truth=none` 豁免 `drift_unmeasured`；必勾確認＋啟用人＋理由；`activation_mode`、稽核 `activate_unverified`；首頁、產線頁、待辦標「效能未驗證」；workspace 線綁來源時改用工作區模型評新資料（stopgap §8.1-4） | T-W5b（四條）、D2b | 4、Q-M1 |
| **5 檔案資料來源與資料流（P1-4 檔案部分）** | `ingest.py` 檔案部分：spec／binding／`stream_id`、資料流 SQLite、時間對帳、更正紀錄、滾動與變短、資料夾上限、(size, mtime)、原始讀取無列數上限；`st-` 解析；資料來源卡（收資料與評分分開顯示）；監控「只收資料」路徑（沒有現役模型的線）；備份處理 `streams/*.sqlite3`；壞文字依 Q-M3（未裁決＝Q4 擋下） | T-I7–T-I14、T-I16–T-I24、M9、M10、M24（沒有現役模型＝灰色「只收資料」，不是 ok）、B1（備份含資料流） | 3、4 |
| **6 自動監控 stream 模式＋三處一致** | `tail_segments`（真實上一列、carry 跨 epoch 與資料流）、停機門檻衝突檢查（帶 `sample_seconds`）、`contract_problems`、斷路與退避、首頁／明細／證據頁讀已存分數、`st-` 下鑽、過期灰燈、epoch 標記 | M1–M6、M11、M12（檔案來源不可得）、M14、M20、M21、M22、E1–E4（epoch 不拆案）、C1（三處一致）、T26（stream）；**若 Q-M1＝(a)：只能用測試夾具把模型設為現役來驗收，產品上沒有線會進入評分，完成報告必須寫明 P1-7／T3「自動監控」一段未達成** | 5、2 |
| **7 API 資料來源** | `http_fetch`（urllib）、最小 spec、環境變數金鑰與逐字遮蔽、本機模擬服務、`pull_history`→快照（精靈第①關第三選項、資料管理分頁）、試抓、監控路徑 retries=0 與同來源斷路 | T-I1–T-I6、T-I2（擴大）、M12（API）、M25（同來源斷路）、M26（立即檢查逾時） | 5；實際連線依 Q-M4（測試用模擬服務，不受阻） |

先做檔案、後做 API：使用者說目前實際只有檔案。Q-M1 最好在批次 4 開始前答覆（影響 4b 與 6 的驗收說法），Q-M3 在批次 5 開始前，Q-M2 在批次 3 開始前，Q-M4 在批次 7 接真實系統前。

---

## 14. 測試清單（Rule 9：每條寫 WHY；★＝新增或改寫）

### 批次 1：待辦存放
- I6 甲認領、乙關案：`ack_by=甲`、`closed_by=乙`、歷程兩筆。WHY：P1-3 驗收；現行 close 會把乙寫進 ack_by。
- I7 重開必填姓名與理由；重開後再關，`mttr_sec` 依最後一次關案、歷程保留兩次。WHY：關錯要能重開、歷程不丟。
- I8 兩人看同一畫面都按關案：第二人 `IncidentChanged`，含第一人姓名與時間；第一人紀錄不變。WHY：不互相蓋掉。
- ★ I9 68 件不遺失：**兩個程序各 34 件**，以及**同一程序 4 個執行緒各 17 件** → 都是 68 件、68 個不同編號。WHY：報告實測 68→56；Dash callback 跑在多執行緒。
- I10 系統併證據不擋人的操作。WHY：背景更新不能讓人一直按不下去。
- I11 3470448 的舊 incidents.json 可列出、認領、關案；舊欄位不變。WHY：不遷移也要能用。
- I15 刪除產線強制關案有 `closed_by`、歷程。WHY：不能有沒人關的案。
- ★ L1 `close()` 在 1 秒內完成（巢狀讀改寫不會自己卡 15 秒）。WHY：鎖不可重入時 close→_update 會自鎖。
- ★ L2 同時進行認領、關案、`upsert_episode`（批次 2 起加入）各 20 次 → 全部生效、沒有遺失。WHY：讀改寫要在同一把鎖內。
- ★ L3 持鎖中呼叫 `storage.inspect` 不會 LockBusy（同一執行緒重入）。WHY：inspect 在待辦寫入路徑中會被呼叫。

### 批次 2：異常期間與去重
- I1 7 段被正常段隔開的持續異常 → 7 件，各有開始、確認、最後超標、解除。WHY：P1-1 驗收。
- I2 A（異常）→B→A（仍異常）→ 2 件，沒有一件的期間落在 B。WHY：報告 §3.3 代表時間落在 B。
- ★ I3 換模型不重開：v2 開案、關案；v3 重評同一期間 → 件數不變、證據兩筆、歷程 `system_merge`，**`after_close.count` 不變、沒有紅框**。WHY：重評同一段歷史不代表關案後問題仍在；P1-2。
- ★ I3b 關案後同一期間的**更晚資料**繼續超標 → `after_close.count` 增加、紅框出現、不自動重開。WHY：真的仍在持續才提醒。
- I4 static 重播、D6 同一份快照換模型重新驗證、再回退 → 件數不變；第二次以後 incidents.json 位元組不變。WHY：P1-2、D6。
- I5 同一期間後來出現更低健康度、三層一致 → 嚴重度升級、主因換新最嚴重段，歷程 `severity_up`。WHY：P1-2。
- I13 開案後有 `line.display_name`、`data_product`、`direction`、`episode.start_ts`、`segment_start_ts`、`confirmed_ts`、`stop_gap`。WHY：P2-6 通知與門檻可追溯。
- ★ I17 混合時區：舊案 `detected_at` 不帶時差（本機時間）、新期間 UTC 帶時差，指同一時刻 → 併入同一件。WHY：示範資料與 stream 時間格式不同，不統一就重複開案。
- ★ I18 刪除競態：`line_alive` 回 False → `line_deleted`、不寫；檢查通過後才標刪除 → 刪除流程的強制關案把它關掉，最後沒有未結孤兒案。WHY：已刪除的線不該留下未結待辦。
- ★ I19 `|z| < 1` 的主因 → 文字是「關係改變」而不是「偏高 0.2 個波動」。WHY：隱性多變量偏移時排名第一的參數常常本身不偏。

### 批次 3：監控入口（static／workspace）
- M7 registry.json 改壞 → exit 2、`failed`、`fatal` 有白話與路徑、沒有任何分數或待辦寫入。WHY：C4「清單損毀仍回報成功」。
- M8 policy.json 改壞 → exit 2，不改用 30 分鐘。WHY：fail loud（stopgap §8.1-1）。
- M13 子程序持有 `monitor.lock` 時第二個 `run_once` → exit 3、無寫入；殺掉子程序後再跑 → 成功並把舊 running 標 `interrupted`。WHY：排程重疊；當機後鎖要自動釋放。
- M15 在「分數已存、待辦未寫」處注入例外 → 下一輪補開恰好 1 件；再跑一輪 incidents.json 位元組不變。★ 另：把 incidents.json 還原成較舊備份後跑一輪 → 缺的補開、不重複。WHY：冪等；不能靠會和事實脫節的快取。
- M16 監控與網頁用同一個 `resolve_dirs`；MODELS_DIR 不同 → 首頁「資料夾不同」；DATA_DIR 不同 → 首頁「從未執行」訊息含本畫面的 DATA_DIR 路徑。WHY：兩種設錯都要讓人看得出來。
- M17 `run_once` 後 `'frontend' not in sys.modules`、預設 data/workspace 資料庫修改時間不變、目前工作目錄不變。WHY：報告 A2；不污染呼叫者行程。
- M18 只有示範資料的現役線，沒人開網頁，跑一輪就有待辦；再跑一輪沒有新案、檔案不變；`_run` 不寫任何東西。WHY：P1-1。
- M19 停擺與從未執行的各種狀態，含「running 但鎖拿得到＝已中斷」。WHY：使用者要看得到監控有沒有在跑。
- ★ M23 示範資料（時間 2026-01）在 `now=2026-10-08` 執行 → 仍會開案（回看範圍以資料時間計）。WHY：用牆鐘會靜默一件都不開（C4 同類）。
- ★ M27 static 線換模型 → 新 epoch 只用自己的分數算期間；與舊 epoch 同一期間 → 件數不變。WHY：多個 epoch 重評同一批資料不能交錯排列。
- I12 事件檔損毀 → 照存分數、不寫待辦、`ok=False`；還原後下一輪補開。WHY：P0-3＋冪等。
- I14 超標與無法判讀交替、從未持續 → 0 件；`interrupted_alarms > 0`、首頁橘字。WHY：第四步 Q3。
- I16 sync 前把線切到工作區 → 本輪不寫，下一輪改 workspace 模式；★ 在持有 guard 時同步待辦不出現 `database is locked`。WHY：沿用 `legacy_write_guard`；監控表要在 guard 外寫。
- D1 套用的線封存結果有 2 段持續期間 → 2 件、`source_mode=workspace`、前綴「離線回播・效能未驗證」。★ r0 原登錄版本快照 → 前綴「原登錄版本快照・離線回播」。WHY：D6；標示與 asset 一致。
- D3 封存結果兩段之間沒有不評分窗 → 期間在換段處結束。WHY：只有段號改變的情況（B 試算踩到）。
- ★ D4 報告用 30 分鐘、該線目前 120 分鐘 → 待辦寫「驗證報告用 30 分鐘、這條線目前設定 120 分鐘」。WHY：stopgap §8.1-4 揭露。
- T26（static 部分）兩輪之間把 A 線門檻 30→120 → 新 epoch、`reason=settings_changed`、epoch 記 `stop_gap_minutes`／`stop_gap_source`／`policy_version`；之後開出或併入的待辦歷程有「本線停機門檻於 … 由 30 改為 120」。WHY：stopgap §8.1-2、3。
- S1（併入 stopgap T9 的 AST 掃描）：`src/`、`frontend/` 中每個 `poll_once(` 都有 `segments=`；`tail_segments`、`segment_ids`、`segment_starts`、`stop_gap_conflict` 的 `stop_gap_minutes` 都明確給出且不是字面 None；`monitor_*` 表的鍵只經 `line_key`。掃描器自我測試對刻意寫錯的原始碼要報出每一種。WHY：靠結構防止 C4 重犯。

### 批次 4：自家資料建模
- T-W1～T-W12 沿用 A 原稿 §13，修改：
  - ★ T-W1 `y_timestamp` 為 NaT（不是等於 timestamp）。WHY：不在骨架契約上編造 Y 時鐘。
  - ★ T-W8 改為：**全新子程序、只設環境變數**，從 monitor 入口與 storage CLI 都能 `registry.build` 同一個 `ws-` 名稱、取得同一份資料；環境變數指向別的資料夾 → 白話錯誤含路徑。WHY：不得「換一個程式就失聯」（附錄 A3 C2）。
  - ★ T-W10 停機門檻：依 stopgap Q2 裁決（(a)：同頁設定→`create_process`→`update_line`→`snapshot(line)`→建模，驗收紀錄 `sources=='line'`；(b)：建產線前擋下、registry 製程數不變）。WHY：預告、建模、驗收用同一條線的值。
  - ★ T-W11 有 `mode` 欄的資料維修時段在時間線、首頁、驗收都是「不適用（非穩態）」；**`registry.available()` 每個資料集**的時間線與改動前逐位相同（或列出差異並 surface）。WHY：P0-9；示範資料不回歸（Rule 12）。
- T-W13 有時區、Y 全空的資料跑 `acceptance_from_dataset` 不拋 `TypeError`。WHY：試算實際踩到的既有錯誤。
- ★ T-W14 自家資料驗收卡含「基準段內偏樂觀」「加強檢查沒有開、隱性偏移多半抓不到」的文字（加強檢查真的沒開時）。WHY：不讓使用者以為成功判準②有被驗證。
- T-W5（Q-M1 預設 a）自家資料模型 `activate_model` → `ActivationBlocked`，原因含「偵測力未驗證」；示範資料行為不變。WHY：不得默默放寬 D2。
- （批次 4b，只在 Q-M1＝b）T-W5b 四條：只豁免 `drift_unmeasured`；誤報有證據超標、0 段可判定、未達最少時段數仍擋；有標準答案的示範資料不適用豁免；registry 記 `activation_mode="performance_unverified"`、稽核 `activate_unverified`、未勾確認或缺啟用人／理由 → 拒絕。WHY：只放寬使用者同意的那一條。D2b：套用線綁了即時來源 → 用工作區模型評新資料、停機門檻用該線目前有效值、待辦標「效能未驗證」。WHY：stopgap §8.1-4。

### 批次 5：檔案資料來源
- T-I7 資料夾新檔逐一收；同檔不變不重收；舊檔被移走只記 notices、進度不變。
- T-I8 長大的 CSV 多 5 列 → 只收 5 列；最後一行沒換行 → 這次不收、下次收。
- ★ T-I9（改寫）單一檔每輪頭部少 60 列、尾部多 60 列（滾動）→ 照常收、`removed_head` 有值、`ok=True`；檔案截短 → `truncated` 警告、`ok=True`，之後新列照收；中段被大量改寫（> 5%）→ `history_changed`、該批不收、`ok=False`。WHY：P1-4「滾動不默默停住、變短要警告」，且只有像換檔時才停。
- ★ T-I10（改寫）重疊匯出 → `duplicate_rows`；同時間數值不同 → 資料流保留第一次收到的值、`corrections.changed=1`、`ok=True`、線狀態橘字；`rebase` 後從指定時間重收，有稽核。WHY：lifecycle §6.2 X 更正「連回被更正版本、不覆寫」，且不讓監控停擺。
- ★ T-I19 PI 補送：先收到空值、之後檔案同時間有值 → `late_fill`、資料流不變、已評分結果不變。WHY：晚到補值常見，不能停監控也不能改寫已評分的資料。
- ★ T-I20 重新匯出 80.1 對 80.10000000001 → 算重複，不算更正。WHY：浮點寫法差異不是資料修正。
- ★ T-I21 持續長大的單一 CSV 超過 10 萬列（模擬 15 萬列）→ 每輪只正規化新列，不撞 `MAX_ROWS`。WHY：每分鐘一筆約 69 天就會撞上，之後永久停擺。
- ★ T-I22 資料夾 120 個舊檔、`max_files=50` → 三輪收完、不重複不跳過、`pending` 逐輪遞減。WHY：第一次綁定不能一輪卡死，也不能跳檔。
- ★ T-I23 (size, mtime) 未變的檔不讀內容（以計數器或 monkeypatch 開檔函式驗證）。WHY：Rule 6，一年的日檔每 5 分鐘全部重讀是浪費。
- T-I11 晚到較早資料 → `late_rows`，列號不變。WHY：評分游標用列號。
- T-I12 刪除後同名重建 → `binding()` 回 None。WHY：C4「只用代號記進度」。
- T-I13 registry 損壞 → `ok=False`、`registry_unreadable`。WHY：C4「清單損毀仍回報成功」。
- T-I14 兩個執行緒同時 `ingest_once` 同一資料流 → 一個成功、一個 `busy`；列數＝實際新列數。WHY：併寫遺失的教訓。
- T-I15 監控中數值逐步越過量測上限 → 照收（無效）＋`suspected_excursion`。WHY：擋下等於停止監控可能正在偏移的線。
- T-I16 StreamSource 上 `poll_once` 分次（中間 ingest 追加）與一次 FrameSource 結果逐窗相同；換資料流後用舊 RunnerState → identity 不符拋錯。WHY：資料層增量不改評分結果。
- T-I17 綁定契約單位與新設定版本不同 → 綁定被拒，指名參數與兩個單位。WHY：不自動換算。
- T-I18 其他機台列忽略並計數；綁定機台時間倒退 → `data_invalid` 指名原檔列。
- ★ T-I24 只改逾時／重試 → 綁定新版本但 `stream_id` 不變、監控不開新 epoch；改資料夾 → 新 `stream_id`、從目前水位接續、不重評已評過的時段。WHY：不影響資料語意的修改不該重評整段資料。
- M9 注入 `history_changed` → 該線 `ok=False`、白話原因、exit 1；另一條線照常；下一輪不從頭重算。
- M10 滾動檔照常收、照常評分（批次 6 起含評分）。
- ★ M24 綁了來源、沒有現役模型的線 → 監控照收資料，線狀態 `no_active_model`、燈號灰、文字「只收資料、不評分、不開待辦」，**不得**是 ok／綠燈。WHY：不能「看起來有在跑、其實沒有」。
- ★ B1 備份檔包含 `streams/*.sqlite3` 且以 backup API 複製；有 `-wal`／`-journal` 時拒絕。WHY：P0-4 搬移不能漏掉資料流。
- （依 Q-M3）M11 一格文字：(b) 該段 `unavailable` 指名參數與位置、下一段照常評分；未裁決（Q4）→ 該批擋下、指名位置、其他線照常，測試名標「P1-4 待裁決」。

### 批次 6：stream 模式與三處一致
- M1 增量＝回播：B 試算 T-1 的資料（停機跨窗、短缺口、壞值）分不規則大小餵進 `run_once`，`monitor_scores` 與 `run_replay` 逐段相同。WHY：三處同一套結果；尾段從 cursor 而不是 cursor−1 算時會紅。
- M2 一定帶 segments；停機前已持續告警、停機後第一段只是待確認。WHY：P0-8。
- M3 兩條線掛同一份「中間缺 60 分鐘、前後都超標」資料，A 設 120、B 用 30：A 跨缺口持續告警，B 缺口後只有待確認。WHY：每線門檻。
- M4 改門檻＝新 epoch、從游標接續、第一段計數 0、舊分數不重算。
- M5 換模型＝新 epoch；把舊 RunnerState 塞給新模型 → 線錯誤（不是被捕捉後沿用）。WHY：C4。
- ★ E1 持續告警期間啟用 v3 → 待辦仍 1 件、沒有 `segment_end`、新 epoch 第一窗 `new_segment=False`、`episode.start_ts` 不變、歷程記換模型。WHY：紅隊實測 B 原稿在 3 個切換點都開出 2 件。
- ★ E2 持續告警期間把該線門檻 30→120 → 同 E1，歷程記改門檻。WHY：P1-2「一段持續異常一案」、stopgap §8.1-3。
- ★ E3 改資料夾造成新資料流（接續）時正在持續告警 → 仍 1 件（carry 承接上一列）。WHY：換來源不應拆案。
- ★ E4 尾段只有停機前後兩列、未傳 `sample_seconds` 時會誤報衝突 → 監控一律傳契約取樣間隔、不誤報；真的門檻 ≤ 取樣間隔 → 不評分、不開案、線狀態有 stopgap 短版訊息與按鈕。WHY：尾段中位數不是取樣間隔。
- M6 刪除重建同名線 → 新 line_key、沒有 epoch／分數／綁定，舊待辦不併入新線。WHY：C4。
- M12 來源不可得（檔案模式：共用資料夾不存在）→ 「暫時連不上（第 1 次）」、不顯示「沒有新資料」；恢復後收齊、評分段數與一直正常時相同。WHY：P1-4。
- M14 首次 500 段、上限 120 → 本輪 120、`backlog_windows=380`；5 輪後與一次評完逐段相同。WHY：Rule 6、不跳窗。
- M20 資料停止更新 → 黃色、`ok` 仍 True。M21 契約不符 → 不評分、白話原因。
  - M20 **由 GAP-R1.1.2.3 取代**（2026-10-15）：改名 `test_m20_data_that_stopped_arriving_opens_a_stop_event_not_an_error`，`ok` 仍 True，但改成記停送事件、首頁「無法判斷」，不再斷言舊黃字。
- M22 stream 線 `assets_overview` 燈號＝最後一個可評分段判定，且不呼叫 `_score_current`。
- ★ C1 同一個資料時間窗，在首頁、產線明細、異常證據三處的狀態與連續數相同；證據頁下鑽的 X 與 `StreamSource.frame(start, end)` 相同。WHY：P0-9；紅隊指出證據頁原本回播建模快照。
- ★ C2 監控超過停擺門檻未更新 → stream 線燈號灰色「過期」，不是最後一次的綠燈。WHY：綠燈不能當放行依據。
- T26（stream 部分）同 T26 static，另含「設定檔讀不到 → exit 2、不改用預設值」。

### 批次 7：API
- T-I1 API 抓回與同樣資料的 CSV 匯入，正規化結果逐位相同。WHY：同一套把關。
- ★ T-I2（擴大）環境變數沒設 → `auth`，訊息只有變數名稱與「網頁／自動監控讀不到」；設了之後成功，且 pull 紀錄、`runs`、`raw`、`monitor_lines.last.message`、`monitor_runs`、CLI 標準輸出、log、例外訊息都找不到金鑰字串（含放在 params 的金鑰）。WHY：金鑰不得明文進任何紀錄或畫面。
- ★ T-I3 網址含 `user:pass@` 或查詢字串、非 http(s)、header 值不是 `{"env": …}` → `config`。WHY：從設定面擋住明文憑證。
- T-I4 網頁抓歷史：503 兩次後成功 → 呼叫 3 次；401 → 不重試。監控路徑：503 → 只呼叫 1 次、`ok=False`、游標不動。WHY：監控每輪就是重試，不能在同一輪卡住。
- T-I5 回傳時間由晚到早、欄位不一致 → `format`。
- T-I6 請求跨度 > 24 小時自動分段、結果完整不重複。
- ★ M25 三條線共用同一個 API 來源，第一條逾時 → 其餘兩條本輪略過並寫原因；本輪總耗時 ≤ 一次逾時＋少量開銷。WHY：網路一斷所有線一起等，會吃光預算（Rule 6）。
- ★ M26 網頁「立即檢查」遇到不回應的模擬服務 → 10 秒內回來並顯示原因；拿不到 `monitor.lock` → 「自動監控正在執行」。WHY：網頁不能被同步呼叫卡住。

---

## 15. 待使用者決定（只列真正需要你決定的事）

**Q-M1 「效能未驗證」的模型能不能用來自動監控新資料、開待辦？**（合併原 A 的 OQ-1、B 的 OQ-B4）
白話：自家資料（檔案或 API）沒有「已知偏移」的期間，系統量不到新模型抓不抓得到偏移。照你之前定的 D2，這種模型不能設為現役。結果是：**照目前規則，用自家資料建出的模型永遠不會被自動監控評分**，「匯入檔案→建模→綁資料來源→自動監控」整條路走不到底。另外，資料管理「套用」的線（離線回播・效能未驗證）現在只依檢查報告開待辦，新資料進來不會即時評分。
- (a) 維持現狀：都不能。自家資料的線只收資料；套用的線只依報告開待辦。等之後做「已知事件標記」（讓工程師標出已確認的異常期間）才能驗證、才能啟用。
- (b) **（建議）** 都可以，但一律標「效能未驗證」：只豁免「偵測力未驗證」這一條，其他關卡全部保留（誤報有證據超標仍擋、0 段可判定仍擋、未達驗收最少時段數仍擋）；啟用時要勾「我了解抓不抓得到偏移還沒驗證」並填姓名與理由；首頁、產線頁、每件待辦都標「效能未驗證」。套用的線若綁了即時來源，也用它評新資料（停機門檻用這條線目前的設定）。理由：與你對真實產線資料已選的 Q2「可以用、但標清楚」同一精神，且不放寬任何「有證據顯示會亂報」的關卡。
- (c) 先做「已知事件標記」最小版，再決定。工作量較大，且要工廠真的有事件紀錄。
裁決前的做法＝(a)，畫面照實寫「只收資料、不評分、不開待辦」。若維持 (a)，完成報告會寫明 P1-7「T3 新產線從零建監控」只能走到「待啟用＋收資料」。

**Q-M2 自動監控第一次接手一條線時，接手之前的資料要不要開待辦？從哪裡開始收？**（合併原 A 的 OQ-5、B 的 OQ-B3，並涵蓋示範線）
白話：例如 9/30 建模、10/8 才綁資料來源，中間 8 天的資料會一次補評；示範線第一次被監控，整份歷史資料也會一次評完。依報告，照預設建的示範模型在正常期 50 段裡就有 23 段持續告警，可能一次開出十幾件待辦。
- (a) **（建議）** 照開，每件標「補評歷史資料（發現時資料已經過了 X 小時）」，首頁先提示一次；綁資料來源時預設從建模資料的最後一筆之後開始收（中間沒人看過的資料也要看）。理由：你已裁決 D3「沒人看也要開待辦」、D6「套用的線開正式待辦」；不開就等於把沒人看過的異常藏起來。
- (b) 接手之前的資料只評分（產線頁看得到）、不開待辦；待辦只從接手之後的新資料開。
- (c) 接手之前的異常合併成一件「補評歷史資料摘要」待辦。
裁決前的做法＝(a)。

**Q-M3 自動監控收資料時遇到沒宣告的文字（例如 PI 的「Bad Input」「I/O Timeout」），怎麼處理？**（原 A 的 OQ-2；與第四步 Q4 有關）
白話：第四步你決定「匯入時遇到文字就擋下、給原檔列號」。但自動監控如果也擋，同一格文字會讓那條線之後的新資料一直收不進來，等於停止監控（報告 P1-4 要解決的正是這件事）；API 沒有「原檔」可以修，一格文字就可能讓整段時間永遠抓不進來。
- (a) 監控也擋（與 Q4 一致）：該線停住並指名哪個檔、第幾列、哪個參數、什麼文字，其他線照常。**這樣 P1-4 的驗收（塞一格 Bad Input 後下一段照常評分）不會通過。**
- (b) **（建議）** 匯入維持擋下；自動監控與 API 抓取時，沒宣告的文字只把那一格當成無效值（不猜數值），那一段變「無法判讀」，下一段照常評分，並醒目指名位置與文字。另外讓匯入者可以在每個參數的無效值代碼裡直接宣告文字（例如「Bad Input、I/O Timeout」），API 擋下訊息也會提示「請在無效值代碼加上這段文字，或縮短時間範圍」。
裁決前的做法＝(a)（不默默改變你已裁決的 Q4）。

**Q-M4 API 的實際規格（請轉問 IT；批次 7 接真實系統前需要）**
1. 回傳是「每一列一個時間點、各參數各一欄」（寬表），還是「每個 tag 一串值」（長表／巢狀，PI Web API 的 streamsets 屬這種）？第一版只支援寬表；若是長表我們再加轉換。
2. 認證方式：Basic、Bearer 金鑰，還是 Windows 網域登入（Kerberos）？第一版不支援 Kerberos，若是它會是第一個卡關點。
3. 有沒有品質旗標（Good、Bad、Substituted）？要不要把 Bad 當無效值？
4. 時間參數的格式（ISO 時間或 epoch 秒）、時區；單次最多回傳幾筆、有沒有分頁；有沒有限流（每分鐘幾次）。
5. 金鑰能不能放在 header（放網址參數會被代理伺服器或對方的紀錄記下）。

**Q-M5 自家資料建新線時，停機門檻怎麼給？**——這題就是停機門檻設計的 Q2，若已經回答就不必再答；本設計照該答案做（未答前用三步驟：先登記、到設定頁設定、再建模）。

（以下採用工程預設、不另外詢問，之後可依現場經驗調整，皆標「暫定」：檔案矛盾比例停線門檻 5%、比對範圍 2,000 列、資料夾每輪 50 個檔、連續失敗 3 次後退避、停擺＝3 倍監控間隔、監控間隔 5 分鐘、已關的案不自動重開（只紅框提醒）、解除後很快又超標仍算新的一件（符合「7 段＝7 件」驗收）。）

---

## 16. 風險、已知限制與不做的事

**風險**
1. Q-M1 維持 (a) 時，stream 模式在產品上沒有線會用到，只能用測試夾具驗收（Rule 12：完成報告寫明）。
2. 檔案鎖在網路磁碟不可靠；incidents.json 長期變大（1 萬件約 30 MB、每次寫入整檔重寫），屆時依 lifecycle §9.1 搬 SQLite（待清理）。
3. 首次監控示範線可能一次開出多件歷史待辦（Q-M2）。
4. 換模型、改門檻的那一刻若正在累積超標，計數重來（最多晚 k−1 段才確認）；不拆案，畫面寫明。
5. 時間對帳的比例門檻、比對範圍是暫定；疑似換檔判斷可能誤判（高估或低估），兩種方向都會在線狀態揭露。
6. `st-` 整條資料流下鑽的載入時間隨資料流長度增加（批次 6 量測，超過 2 秒要 surface 並改成只讀所需範圍）。
7. Windows 工作排程器步驟、網路磁碟、Kerberos 環境：NOT VERIFIED。
8. 不支援降版（新欄位、新表）。

**不做的事（Rule 2／3）**
- 不寄 Email、不做通知佇列；不做 Windows 服務、不自動建排程、不改系統設定。
- 不改偵測器數學、`poll_once`、`RunnerState`、`alarm_episodes` 行為、`segment_starts` 規則、嚴重度規則、`interface.py`、`sources.DataSource` 協定。
- 不實作 `PISource`；API 不做分頁、長表、品質旗標、OAuth／Kerberos、POST（等 Q-M4）。
- 不自動換算單位、不重取樣、不補值、不刪列拼接；不把晚到資料插回過去；不重抓已收時段。
- 自家資料不做 Y／Ŷ／G1／G2／G3、不接批次九步精靈（P2-4）。
- 不做 D7／P1-6 的回歸段判定（只存 `segment_start_ts`）。
- 不把待辦搬進 SQLite、不刪 `open_incident`／`ingest_incidents`。
- 不做多台電腦同時跑監控。
- 第一版不做「一個 API 設定依產線帶不同參數」（用複製設定）。
- 不修 `score_snapshot` 與時間線的切窗錨點差異（已揭露）。

---

## 17. 紅隊意見處理表

### 視角一：正確性與一致性（APPROVE_WITH_CHANGES）

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| 1-M1 | B：新 epoch 第一窗被標新段 → 持續異常被拆兩件、錯寫「停機或換產品」 | **接受** | D-14；§6.3 上一列一律用真實的 `cursor−1`（或前一條資料流 carry）；§6.4「換 epoch 只歸零計數」；§7.1 epoch 邊界不中斷；測試 E1–E3 |
| 1-M2 | static／workspace 多 epoch 重評同批資料不可交錯；「最近 30 天」基準不清 | **接受** | §7.1 輸入規則（stream 依資料流鏈串接；static／workspace 只用目前 epoch）、回看以資料時間；M23、M27 |
| 1-M3 | `after_close` 因重評同一段歷史而增加 | **接受** | §7.2 `closed_last_seen_ts`；舊案首次併入建基準；I3 改寫、I3b 新增 |
| 1-M4 | 鎖的範圍、可重入、SQLite 巢狀寫鎖 | **接受** | §8.1 可重入（RLock＋深度）；§8.2 鎖包住公開方法整段；`snapshot()` 取代 inspect 直接 `_load`；§7.4-4 監控表在 guard 外寫；L1–L3、I9 多執行緒、I16 |
| 1-M5 | A 檔案規則：滾動／截短會永久停住、長大檔撞 10 萬列 | **接受** | D-4；§4.4 位元組前綴雜湊只正規化新列、時間對帳、滾動與變短照收並警告、只有高比例不一致才停；T-I9 改寫、T-I21 |
| 1-M6 | `install(data_dir)` 換程式就失聯 | **接受** | D-2：解析器依環境變數自己找；拿掉 `install`；T-W8 改為全新子程序測 |
| 1-M7 | A 用只憑代號的 `policy.stop_gap_for` | **接受** | 全文改用 stopgap 定稿函式；OQ-7 併入 stopgap Q2（§15 Q-M5） |
| 1-M8 | stream 線證據頁回播建模快照，三處不一致 | **接受（完整修，不只加說明）** | §9.3：證據頁讀已存分數、`st-` 下鑽；C1。理由：資料流列號只增不改，下鑽可直接用，成本只有 §16 風險 6 |
| 1-M9 | `start_monitor.cmd` 會讓金鑰明文進 repo | **接受** | §10 第 1、2 步；`.gitignore`；monitor status 只顯示「已設定／未設定」 |
| 1-S1 | OQ-2 被 B 寫成已定案、與 Q4 衝突 | **接受** | §4.4-10、Q-M3；裁決前沿用 Q4 並寫明 P1-4 未成立 |
| 1-S2 | A「拋出」與「回 ok=False」矛盾 | **接受** | §4.3：`ingest_once` 不拋 `SourceError` |
| 1-S3 | 只改傳輸設定也換 binding → 整段重評 | **接受** | D-7 `stream_id`；T-I24 |
| 1-S4 | API 重試吃光整輪預算 | **接受** | §4.6 監控 retries=0、同來源斷路、退避；M25 |
| 1-S5 | 每次抓取一個 chunk 檔 | **接受** | D-6 每條資料流一個 SQLite |
| 1-S6 | `|z|<1` 不應寫偏高偏低 | **接受** | §7.3；I19 |
| 1-S7 | epoch 存 `policy_version`、待辦揭露門檻變更 | **接受** | §6.4、§7.6 `stop_gap`；T26 |
| 1-S8 | D6 回退到 baseline 證據時標題不應寫「離線回播・效能未驗證」 | **接受** | §6.6 依版本來源用 `BASELINE_REPLAY`；D1 |
| 1-S9 | 「資料夾不同」警告在 DATA_DIR 不同時偵測不到 | **接受** | §9.1 從未執行訊息附本畫面 DATA_DIR；M16 |
| 1-S10 | 時區統一後再比較 | **接受** | §7.1 入口統一 UTC；I17 |
| 1-S11 | 自家資料驗收卡要醒目寫出加強檢查多半關閉、基準段內偏樂觀 | **接受** | §5.2 第④關文字；T-W14 |
| 1-S12 | `score_snapshot` 與時間線切窗錨點不同要揭露 | **接受（揭露、不修）** | §6.6、§16；不修理由：改切窗會改變已封存報告的口徑，屬另一個 P0-9 類工作項 |
| 1-S13 | I9 要涵蓋同程序多執行緒 | **接受** | I9 |

### 視角二：現場落地與營運（APPROVE_WITH_CHANGES）

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| 2-M1 | 預設下整條路不通；第⑤關會顯示「抓取成功」但其實沒評分 | **接受** | Q-M1 聯合題（合併 OQ-1、OQ-B4；OQ-5／OQ-B3 另成 Q-M2，因為是不同的決定）；§6.5-2、§9.5 收資料與評分分兩行；M24 |
| 2-M2 | 滾動檔會停住 | **接受** | 同 1-M5；M10、T-I9 |
| 2-M3 | 同時間數值不同就停擺（PI 修正、補送、浮點） | **接受** | D-5、§4.4-4/5：容差、晚到補值、保留第一次值＋更正紀錄、只有高比例才停；T-I10、T-I19、T-I20。5% 門檻**不列為待裁決**（改採「暫定」工程值並在 §15 尾段列出）：理由是它不影響任何已裁決規則，低於門檻時照常監控且醒目揭露，高於門檻時大聲停，兩個方向都不會靜默出錯；需要現場資料才調得準 |
| 2-M4 | 換 epoch 造出假段起點 | **接受** | 同 1-M1 |
| 2-M5 | 證據頁看建模快照 | **接受** | 同 1-M8 |
| 2-M6 | 金鑰明文、env 讀取不一致、params 金鑰進網址 | **接受** | §4.1 逐字遮蔽、網址不得帶查詢字串、params 引用 env 時畫面提醒；§5.3、§10 重新啟動說明；T-I2 擴大、T-I3 |
| 2-S1 | 函式名與 stopgap §8.2(a) 順序；snapshot 要帶 line | **接受** | §5.2；T-W10 |
| 2-S2 | `tail_segments` 加進 T9 掃描 | **接受** | §11、S1 |
| 2-S3 | 監控不在同一輪重試；斷路；R-A3 正式採用 | **接受** | §4.3、§4.6 |
| 2-S4 | 資料夾每輪 sha256 全部檔 | **接受** | §4.4-1、§4.4-7；T-I22、T-I23 |
| 2-S5 | chunk 檔數 | **接受** | D-6、§4.7 |
| 2-S6 | 監控停擺時即時線仍顯示綠燈 | **接受** | §9.1 灰色「過期」；C2 |
| 2-S7 | running 太久升紅、非阻塞試拿鎖判斷已中斷 | **接受** | §9.1；M19 |
| 2-S8 | 程式起不來時查不到原因（log） | **接受** | §6.1 輪替 log、§10 導向 log、停擺訊息附 log 路徑 |
| 2-S9 | DATA_DIR 不同的盲點 | **接受** | 同 1-S9 |
| 2-S10 | 工作排程器實務（AC 電源、睡眠、UNC、權限、pythonw） | **接受** | §10（NOT VERIFIED） |
| 2-S11 | OQ-3 具體化；建議先支援長表 | **部分接受**：問題具體化接受（Q-M4）；**長表轉換不先做** | 理由：規格未知時先做長表也是猜（Rule 2、Rule 8「不臆測欄位語意」）；現有檔案匯入路徑也只吃寬表，兩條路一致；IT 回覆後再加 |
| 2-S12 | API 遇文字的處理要寫進 OQ-2 | **接受** | Q-M3 (b) 明寫適用 API 與擋下訊息 |
| 2-S13 | 解除只要 1 段正常 → 告警洪水，建議擺盪併案 OQ | **不接受（本版）** | 理由：使用者已接受的 P1-1 驗收是「7 段異常就是 7 件」，併案會直接違反；本版只在 §15 尾段註明此預設。若現場真的出現洪水，再以實際資料提案（Rule 2） |
| 2-S14 | 第一次監控會開出所有歷史待辦，static 線也要涵蓋 | **接受** | Q-M2 涵蓋示範線 |
| 2-S15 | 「立即檢查」同步跑可能卡住 | **接受** | §9.3 逾時 10 秒、不重試、計算中鎖定；M26 |
| 2-S16 | line_view 跨 epoch 要在圖上標示 | **接受** | §9.2 |
| 2-S17 | R2 應修根因 | **接受** | §5.4；`y_timestamp`＝NaT；T-W1、T-W13 |

### 視角三：簡單性與既有設計契合（APPROVE_WITH_CHANGES）

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| 3-M1 | `policy.stop_gap_for` 不存在且只憑代號；OQ-7 重複 | **接受** | 同 1-M7 |
| 3-M2 | stream 線證據頁與首頁不同資料 | **接受** | 同 1-M8 |
| 3-M3 | 尾段與衝突檢查未傳 `sample_seconds`、未進 T9 | **接受** | §6.3；E4、S1 |
| 3-M4 | `synced` 快取會與待辦脫節 | **接受** | D-19；M15 還原備份測試 |
| 3-M5 | 沒有分批計畫；OQ-1、OQ-2 預設與後果沒寫清楚 | **接受，但 OQ-2 預設擇另一邊** | §13 八批；Q-M1 寫明 (a) 的後果。紅隊三建議 OQ-2 裁決前預設採 A 的提議（只標無效），紅隊一要求若沿用 Q4 就寫明 P1-4 不成立——**兩者衝突，擇紅隊一（沿用 Q4）**：Q4 是使用者已裁決的規則，設計者不得在裁決前默默放寬（Rule 7，與 Q-M1 預設 (a) 同一原則）；代價（P1-4 暫不成立）照實寫進 §4.4-10、§13 批次 5 與完成報告 |
| 3-S1 | API 契約超出最小 | **接受（大部分）** | §4.1：拿掉分頁接續、筆數上限、四種格式（留 iso_utc／epoch_s 兩種）、`max_span_hours` 改內部常數。**保留 `settle_seconds`**：理由是 PI 等系統近「現在」的值會被修正，而本設計不回頭重抓已收時段，沒有它就會把未到齊的值永久收進資料流；只是一個數字 |
| 3-S2 | chunk 與原始回傳檔數 | **接受** | D-6、§4.2 `raw` 只存歷史抓取與有問題的批次 |
| 3-S3 | `source_runs` 與 `monitor_runs`／`monitor_lines.last` 兩份紀錄 | **接受** | §4.2 抓取紀錄唯一；線狀態只存 `ingest_run_id`。`monitor_runs`（每輪摘要）保留：它記的是整輪（目錄、pid、各線耗時），不是抓取細節 |
| 3-S4 | 線身分鍵格式不一 | **接受** | §3.1 `line_ref`／`same_line`＋唯一的 `line_key` |
| 3-S5 | epoch 記 `policy_version`、D6 待辦揭露門檻不同 | **接受** | §6.4、§6.6；D4 |
| 3-S6 | B10 與 stopgap §8.1-4 不一致；套用確認框要寫明監控會停 | **接受** | D-22 改為等 Q-M1；§6.6 套用確認框新句 |
| 3-S7 | B8 與 `alarm_episodes` 口徑不同、未經裁決 | **接受揭露；不列為待裁決** | §7.1 兩函式 docstring 互註。不列題理由：第四步 Q3 已裁決「計數規則不改」，B8 不動計數；它只決定「一格壞值會不會把一件拆成兩件」，而 P1-4 與「一段持續異常一案」都要求不拆 |
| 3-S8 | 刪除產線競態 | **接受** | §7.2-1 `line_alive`；I18 |
| 3-S9 | `run_once` 內 chdir | **接受** | §6.1 只在 `main()`；M17 |
| 3-S10 | R2 繞法在骨架契約上編造語意 | **接受** | 同 2-S17 |
| 3-S11 | `install` 是行程全域狀態 | **接受** | 同 1-M6（拿掉 install） |
| 3-S12 | A7 對所有資料集確認、說明與既有 mode 分段的關係 | **接受** | §5.4；T-W11 |
| 3-S13 | 網址查詢字串明文 | **接受** | §4.1；T-I3 |
| 3-S14 | OQ-5 與 OQ-B3 合併 | **接受** | Q-M2 |
| 3-S15 | S1 掃描與 stopgap T9 合併 | **接受** | §11、S1 |

### 原稿之間的對齊（A、B 互相要求）
| 項 | 處理 |
|---|---|
| R-A1 滾動檔 | 接受，以 §4.4 時間對帳實作（比 B 原提案多了容差與比例門檻） |
| R-A2 Bad Input | 改為 Q-M3，裁決前沿用 Q4 |
| R-A3 不拋例外 | 接受 |
| R-A4 依範圍讀資料流、欄位齊全 | 接受（資料流 SQLite 依 row 範圍查詢） |
| R-A5 `contract_problems` | 接受，放在 `SourceCatalog` |
| R-A6 共用 `applicable_mask` | 接受，放在 `workspace_datasets`，`_timeline_scope` 與監控都呼叫 |
| R-A7 改版換新 binding_id | 改為 D-7：改版一定換 binding 版本，**資料流是否換新依修改內容** |
| A §4.4 B 不得用 `training_rows` 算資料流適用產品 | 接受（§6.4 `grades`） |

### 對帳：我漏的／我審錯的（總設計者自省）
- **我漏的**（合併前兩份原稿都沒發現、由紅隊抓到）：epoch 邊界的假段起點（B 試算讓模型 1 評到切換點之後，掩蓋了錯誤）；`synced` 快取在只還原一邊時會說謊；鎖不可重入會讓 `close()` 自己卡住；`legacy_write_guard` 內另開連線寫監控表會被自己擋住；尾段取樣間隔中位數會把停機誤判成衝突；`install` 重蹈附錄 A3 C2；證據頁看的是另一份資料；手冊把金鑰引導進 repo；刪除產線競態；`|z|<1` 的誤導文字。
- **我審錯的**：A 原稿把「同時間數值不同」一律當要人處理的衝突——看似遵守 lifecycle §6.2，實則套錯了句子（那句是 Y 樣本；X 的更正規則是「連回被更正版本、不覆寫」），而且會讓 P1-4 失敗；B 原稿把「換 epoch＝新段」當成 stopgap §8.1-3 的要求——§8.1-3 要的是計數歸零，不是結束異常期間；B 原稿把 D6 線不即時評分、OQ-2 監控只標無效直接寫成定案——兩者都是使用者政策，改成待裁決並以「不放寬已裁決規則」為預設。
- **衝突擇一（不平均）**：OQ-2 裁決前預設（紅隊一 vs 紅隊三）擇沿用 Q4；長表轉換（紅隊二）擇不先做；告警擺盪併案（紅隊二）擇不做；時間對帳比例門檻（紅隊二要列 OQ）擇暫定工程值＋揭露。理由見各列。

### 未驗證（NOT VERIFIED）
- `ingest.py`、`StreamSource`、資料流 SQLite、`st-` 下鑽載入時間：尚未實作，只有設計；B 試算以「逐步變長的 FrameSource」代替資料流，紅隊 `rt_epoch_split.py` 以同法驗證 epoch 拆案問題與修正方向。
- 可重入鎖與 SQLite 巢狀寫鎖的問題依程式結構推得，未實跑（批次 1、3 的 L1–L3、I16 會實跑）。
- Windows 工作排程器設定、網路磁碟上的鎖、Kerberos 環境、PI 修正值的實際頻率。
- 時間對帳的 5% 門檻與 2,000 列比對範圍：沒有現場資料佐證。
