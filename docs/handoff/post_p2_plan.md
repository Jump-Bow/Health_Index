# P2 之後的路線圖（暫稱 P3；多數已設計，見文末各波設計的批次）

審查報告的工作清單只編到 P2。以下是 P2 之後還要做的事（寫這份路線圖時都還沒有細部設計；2026-10-14 起 P3-1、P3-7、P3-9、P3-10 與 P3-10 缺口功能、P3-1-f、T7 已設計，見文末；P3-2～6、P3-8、P3-11 仍未設計），來源是：審查報告、使用者裁決中「列為後續」的項目、P0–P2 各批 devlog 的已知限制與 NOT VERIFIED。

**設計進度（2026-10-14）**：P3-1、P3-7、P3-9、P3-10 **設計完成**（`designs/p3/`；每份經 2 位獨立紅隊並修訂，含處理表與對帳）。批次清單見文末「P3 第一波設計的批次」；待決題見 `pending_decisions.md` D（共 16 題）。之後又設計完成 P3-10 缺口功能第一波 5 份、第二波 4 份（`designs/p3/gap/`）、P3-1-f（`designs/p3/P3-1f_stream_events.md`）與 T7（`designs/p1/uiflow_T7_design.md`）；D 節 16 題、E 節 12 題、G 節 15 題都已在 2026-10-14 裁決（見 `decisions_log.md`），排程在交接 README §2.2～§2.4。P3-10 的 64 項原文已歸檔到 `designs/p3/sources/`（LF 正規化 sha256 與設計登記相符）。其餘項目（P3-2～6、P3-8、P3-11）等外部資訊到了再設計。

**接手者注意**：這些項目動工前都要先做設計（現況盤點→設計→≥2 視角獨立紅隊→修訂→需要裁決的問使用者），不能直接照本表寫程式。建議沿用 P1／P2 的做法：設計存進 `designs/p3/`，批次表與狀態加進 `README.md`。

## 建議順序與依賴

| 編號 | 項目 | 為什麼要做 | 需要的輸入 | 依賴 | 建議時機 |
|---|---|---|---|---|---|
| P3-1 | **已知事件標記**：讓工程師標出過去已確認的偏移時段，用來驗證模型抓不抓得到偏移 | 自家資料沒有標準答案，目前只能「效能未驗證」上線（使用者裁決 Q-M1）；有了已知事件，自家資料的模型才能量偵測力、「乾淨回來了」才能在自家資料上成立（P1-6 設計 §11） | 現場的事件紀錄（時間、產線、原因） | P1 完成 | P2 後第一優先（使用者在 2026-10-06 第三步裁決 Q2 已列為後續） |
| P3-2 | **自家資料的化驗值（品質 Y）路徑**：資料版本保存化驗值與化驗時間、檔案／API 來源宣告化驗欄、晚到與更正的化驗值 | 自家資料的線目前完全沒有化驗值，所以化驗值偏移檢查、品質預測、收起不可信預測都用不上（P2 U8） | 化驗資料的實際格式（LIMS 匯出或 API） | P2-Q*、P2-G*；若 P2 U8 選 (b) 則部分提前 | P3-1 之後 |
| P3-3 | **通知信實際寄送**（SMTP） | 專案北極星的 G1／G2／G3 都以 SMTP 通知收尾，目前一直暫緩；P2-N1 只做內容與預覽 | 郵件伺服器、寄件帳號、收件名單與規則 | P2-N1、P2-N2 | 現場要開始自動監控時 |
| P3-4 | **Windows AD 讀取使用者** | 取代 UI-G1 的「頁首填一次姓名」（使用者：11 月測試完後導入） | AD 網域資訊、IT 協助 | UI-G1（姓名來源已集中在一處） | 11 月後 |
| P3-5 | **API 擴充**（長表、PI Web API streamsets、品質旗標、分頁限流、Kerberos） | 第一版只支援寬表＋Bearer／Basic | IT 回覆的 API 規格（`pending_decisions.md` B） | P1-M7 | IT 回覆後 |
| P3-6 | **用工廠真實資料重校所有暫定值** | 停機門檻 30 分鐘、建議值 4 倍、加強檢查門檻 8 段、每段 2 秒、驗收誤報 5%、疑似換檔 5%、比對範圍 2,000 列、每輪 50 檔／10 萬列、G1 誤報設定、預測力門檻 0.5、批次排除 20 倍中位數等，都只用模擬資料定過（P2 §13 暫定值總表） | 真實產線資料（含已知事件更好） | P3-1 | 有真實資料時 |
| P3-7 | **時間線／首頁計算快取** | 整段建模的評分每段約 1.4 秒，慢機可能超過上限；鋼廠示範線產線明細單獨計算約 80 秒、在伺服器內超過 7 分鐘未返回（2026-10-10 實測）；產線多時首頁耗時未量測（使用者 2026-10-07 裁決 Q-3e-3 列為後續；P1-M6 已知限制）；13a 設計另量到：10 萬列合成資料在資料管理「用所選模型檢查」約要 1 小時（每個偏移段的漂移檢定約 19 秒），計算中提示也沒寫大概多久 | 現場產線數與資料量 | P1 完成 | 產線數增加時 |
| P3-8 | **現場部署驗證**：Windows 工作排程器啟動自動監控、網路磁碟上的檔案鎖、紀錄檔輪替 | 這些在開發機上都是 NOT VERIFIED（P1-M1、M3、M5 已知限制） | 現場電腦與共用資料夾 | P1 完成 | 上線前 |
| P3-9 | **程式衛生**（審查報告附錄 A2） | 既有 116 個型別錯誤、死碼（`_mini_btn`、`_asset_card` 等）、示範 API 不讀 `HEALTH_INDEX_*`、通知與 `batch_avm.lifecycle.run_phase` 沒有呼叫端；修完型別錯誤後 commit 才能帶 [verified]；`tools/build_docs_index.py` 已在 P1-6 D 改成跳過 `docs/handoff/`、文件總覽保留交接列，但 `docs/devlog/README.md` 仍是手寫（工具會用各日第一節標題蓋掉彙總多批的標題），所以重跑工具後要把 devlog 索引還原成手寫版，`--check` 也會一直報它過期；修法是讓工具讀每日紀錄的彙總標題（**文件索引工具已在 P3-9-1 改為讀手寫 devlog/README.md**，見 P3-9 設計 §3.6；不採讀每日紀錄彙總標題的做法） | — | 無 | 可穿插；建議在 P3-10 前 |
| P3-10 | **正式上線前的完整驗收**：改用完整 64 項需求標準（審查報告 D5），並補報告第 2 節提到的 4 條 | 現階段用 35＋3 項；上線前要 64 項 | — | P1、P2 完成 | 上線前 |
| P3-11 | **最終驗收與交付**：比照 P0 最終驗收，獨立檢查者把報告原問題逐一以修改前後對照、在畫面走過 8 個任務；更新操作手冊（`docs/operator_manual.html`）與部署指南；問使用者是否上傳、上傳到哪個遠端 | 確認整輪修改真的解決問題，並交付可用的手冊 | — | 全部 | 最後 |

## P2 設計中延後的項目（屬 P3 範圍）

- P2 §6.8 延後：B4-1b、B4-6、B4-7、B4-8（批次分析的 F 分配界線、整批曲線形狀比對、簡易設定帶進逐步精靈、批次用語）。
- 使用者 2026-10-14 決定 P2 全部照建議，所以下列「改選才需要另一輪設計」的情況目前不會發生；之後若改選，仍照 P2 §11.3 另做設計：U7 (b) 預測帶改用 CV+、U8 (b) 資料版本帶化驗值、U10 的部分非建議選項、U11 成績單判準改選。U8 選 (a) 代表自家資料線的化驗值路徑確定留給 P3-2。
- P2 §14 已知限制：原料批讓化驗值水準每隔幾十筆跳一次時，G1 誤報約 2 倍、小偏移約一半抓不到（本輪不處理）。

## P1 留下、尚未排批的小問題

**待補的測試（程式目前正確，但改壞時測試抓不到）**：P1-6 A2 的證據頁與 CSV 是否傳入驗收紀錄、`wb.reentry_model_flags`、即時資料流證據頁的「沒有判定資料」區塊（devlog 2026-10-10 P1-6 A2 一節）；（P1-6 A2 換線回來時間未換時區一項已在 P1-6 A3 修正並補測試，見 devlog 2026-10-11）；UI-G1 的「試抓不重試」說法；UI-G2 的 T-V8 開案時間與 `_same_evidence` 舊紀錄防護。建議在 UI-W 之前補成一個小批次。

**已確認的既有錯誤（同一個小批次一起修，先補測試）**：`frontend/demo_app.py` 的 `_build` 在「監控參數至少需選 2 個」提早返回時只回 4 個值，但 callback 有 5 個輸出（少了 `wiz-created`），使用者少選參數按「建立模型」時 Dash 會報錯、看不到提示（2026-10-11 UI-G3 實作者發現，主代理已對照 callback 輸出確認；非 UI-G3 造成）。另 UI-G3 的小落差：頁首沒填目前使用者時，只有「建模拋例外」的出口提示「寫成未具名」，沒存檔與模型檔已存在兩個出口不提示。另 UI-L3 收尾發現：正常基準期間完全不變動的參數（mspc 的 std_ 只剩 1e-9 下限），待辦的「約 N 個正常波動」會寫成約 10 億——z 本身是既有算法的結果（不改偵測器），只改畫面說法：正常波動低於下限時寫「正常期間幾乎不變動，無法換算成幾個正常波動」，並補測試。另 UI-L4 行為驗證者發現（既有問題，非 L4 造成）：`data/workspace/catalog.sqlite3` 損壞時（換成亂碼位元組），`import frontend.demo_app` 直接因 `sqlite3.DatabaseError` 啟動失敗（`data_workspace.py` 約 927 行，經 `replay_workspace.register`），整個畫面打不開——違反 P0-3「損壞時明講、不整頁錯誤」的精神；應改成啟動照常、相關頁面寫明「資料管理的資料庫讀不了：路徑」，並補測試（只在暫存複本重現，使用者資料未動）。另 UI-L4 收尾發現：版本頁頁首「使用版本無法判斷」的提示（P0-3 既有程式）在工作區封存檔不見時會照抄例外原文（例如「[Errno 2] …」）；L4 已把時間軸的同類提示改白話（只列檔名、不列錯誤碼），這裡與其他頁面直接顯示例外原文的地方一併改白話並補測試。另 13a UI-G4b 設計時發現（既有問題，非 G4b 造成）：(1) 產線頁點時間線上**沒觸發**的時段下鑽時，主因卡也寫「關係改變」、趨勢圖標「最嚴重的一段」「在異常前後」（L3 的 T-I2 釘住現在的寫法，要一起改測試）；(2) `demo.window_detail` 欄名衝突：模型欄名剛好和資料裡另一欄同名時會冒出兩個同名欄、被判成無法判讀（設計 §8-15）。這兩項併入本小批次或交 UI-W 判斷。

見各批 devlog「已知限制」：例如設定頁新增／刪除產線時判斷規則區塊會清掉未儲存的輸入、全廠橫幅把門檻衝突線算進「待建模」、資料流待辦面板的少數措辭（2026-10-10 UI-F0）。建議在 UI-W 走查時一併判斷要不要修。

## P3 第一波設計的批次（設計完成，2026-10-14）

### P3-1 已知事件標記（`designs/p3/P3-1_known_events.md`）

- P3-1-a 事件存放＋手動表單：存放、損壞與兩人同時改的檢查、產線身分、時區、依「最早怎麼發現」判定來源、只用計分欄位算指紋；版本分頁的事件表與新增／修改／撤銷／還原；有標準答案的線預設收合；新產線避開舊事件的代號；操作手冊一節（T-KE-1～9、40）
- P3-1-b1 事件檢查＋結果卡（只顯示，不接啟用關卡）：與產線頁同一格線評分、整段選段、時間點換成一小段、相連事件合成一件、三種結論與正常期門檻、隱性子集、揭露、封存檔、登錄紀錄、spc_excess；事件表「能不能檢查」欄；先量好每次檢查的段數上限（T-KE-10～17、23、26、27、42、44）
- P3-1-b2 接到啟用關卡與標示：沒檢查或結果已變舊一律擋、抓不到依 Q1、基準段含事件硬擋、由啟用程式帶入目前事件狀態、建模時擋重疊；「效能未驗證」改依最新檢查（封存副本保守處理）；待辦旗標只增不減；說明句共用一句、換線回來通用句改字；建模後與事件變更後自動檢查（T-KE-18～22、24、25、28、29、45）
- P3-1-e 固定範本匯入匯出：範本下載、欄名檢查、缺結束時間整批擋下並列出列號、時區、擋掉本系統的匯出檔、去重、產線建立後的列逐件確認、匯出再匯入時重新判定來源（T-KE-50～55）
- 選做 P3-1-c 換線回來寫「乾淨回來了」（等有一條產線的隱性事件達到已驗證再做）
- 選做 P3-1-d2 從待辦帶入事件＋新舊版本比較＋趨勢圖事件底色
- P3-1-f 自動監控收資料期間的事件：**已設計並排程**（`designs/p3/P3-1f_stream_events.md`；拆成 f1、f2，排在核心 e 之後，見文末「第三波設計的批次」與交接 README §2.4）。使用者 2026-10-14 回覆「之後用 API 串接」→ 加做 f；同日 Q-f0 選 (c)「兩種都有」→ 照做。
- P3-1-g 資料管理「套用」的線：**f 做完後再問使用者**要不要做、驗證後標示怎麼寫（Q-f0 選 (c)，`pending_decisions.md` H1）；做的話動工前要補設計並經 ≥2 位獨立紅隊。在那之前套用的線一直標「離線回播・效能未驗證」。
- 選做 P3-1-h 讀維修／化驗系統的原始匯出檔（要先拿到一份真實匯出樣本）

### P3-7 計算快取（`designs/p3/P3-7_compute_cache.md`）

- P3-7-a（小批）化驗值可見性改整批比較：只動 sources.py 的 y_arrivals_until／y_values_asof，加一條 T-CC1；行為驗證比對鋼廠在同步可得與晚到 60／240 分鐘時的位元組。依賴：無；建議提前到 UI-W 走查之前（問題 2）
- P3-7-b（中批）計算快取骨架＋燈號沿用：新檔 compute_cache.py（單一 MEMO、ENABLED 開關、_canon 鍵、file_digest／frame_digest、cached／call、算完再確認鍵）；demo._score_current 改兩行；policy.py、activation.py、workbench.py 各改一句說明文字；conftest 在測試時關掉快取。測試 T-CC2～8a/8b、T-CC13。第一步先量 ws 線的命中路徑。問題 1 選 (b) 時含啟動預熱與 T-CC12。依賴：P1 完成；建議在 P2 之後
- P3-7-c（中批）完整趨勢與 CSV 沿用：_run 加 meta=，只在正常回傳時填；_run_view 狀態列分四種寫法，meta 為空維持現行那句；_dl_timeline 的固定資料線經快取，即時線維持 HEAD 路徑；同步改手冊與部署指南、T-U17 一行。測試 T-CC9～11。依賴：P3-7-b

### P3-9 程式衛生（`designs/p3/P3-9_code_hygiene.md`）

- P3-9-1 小修與舊程式清理（初稿的 c＋e＋d 合併）：(1) 文件索引工具改讀手寫的開發日誌標題、輸出 LF、內容沒變就不重寫；(2) pytest 設 testpaths；(3) 示範 API 讀 TEP 時改用專案資料夾的 data/tep，找不到專案資料夾就維持舊行為；(4) 刪 demo_app 的舊頁首、_STATUS、_mini_btn、_asset_card、_tile，以及 CSS 的兩段 #scr-results；(5) notify.py 與 batch_avm/lifecycle.py 註明「保留，不是死碼」。新測試 T9-7～T9-10。不受使用者決定影響，建議排在 UI-G5a 之前。
- P3-9-2 型別關卡轉綠（初稿的 a＋b 合併）：修好 116 個型別錯誤，其中一般檔 104 個、保護檔 12 個（保護檔依 Q1，建議只加行尾註解）。新增 docs/handoff/tools/type_only_check.py（一次性腳本，比對語法樹、比對變數作用範圍，內建 --selftest 反例）與 load_check.py（載入全部模組）。修改 batch_protocol 的 §4、§4a、§5、§7（判準改成 0 錯誤，加上防止亂加 Any／cast／ignore 的三條規則）、交接 README §3、specs/README，並做出第一個 [verified] commit。時間依 Q2，建議 P1 全部完成、P2 開始前。

### P3-10 完整 64 項驗收（`designs/p3/P3-10_full_acceptance.md`）

- 現在（不算批次）：原始檔歸檔。把暫存區的 tree_full.txt、p2_rows.json、p2_leaves_plain.json、final_tree.md 複製到 docs/handoff/designs/p3/sources/，再從 phase2.json、phase3.json 照固定規則抽出 review_extract.json；一律核對 LF 正規化後的 sha256。主代理在下一個 docs commit 就做，不必等使用者回答。
- P3-10-a 標準入庫（P1、P2 剩最後幾批時）：寫 standard.json。內容包括分級與降為限期的子項、矛盾處理、裁決覆寫（附結構化依據）、6 條新增項、12 筆已知沒涵蓋、待定數值三狀態，並改寫 5 個含研究用語的白話標題，核實預分流裡待核實的 3 項。本批只有文件，以 V-a1～V-a4 檢查，並由 2 位獨立審查者複核。已排程：交接 README §2.3 第 21a 列（P2-S4 之後、P2-S5 之前）；本批同時判定「沒有分數的原因表」放不放在 R0.4.1（C1），決定 R0.4.1-c 做不做。
- P3-10-b 證據帳工具（緊接在 -a 之後）：寫 tools/golive_ledger.py（check、render、skeleton 三個子指令），測試以 TG-1～TG-8 鎖住，並產出帳的骨架與第一份格式確認用的報告。已排程：交接 README §2.3 第 21b 列（緊接 21a）。
- P3-10-c 第一次完整盤點兼補測試（P1、P2 全部完成後）：跑全套測試並輸出 junit；2 個 AI 檢查者逐個必要子項填帳（先試做 10 個子項量速度）；產出報告、缺口清單與第一份例外申請清單。另外替「功能已存在、卻沒有任何測試」的必要子項補測試：這是測試原則的明寫例外，以變異驗證證明有效，測試檔依領域命名。TG-9 檢查報告不含研究用語。
- P3-10-d 正式驗收與簽核（與 P3-11 同一輪、同一個凍結 commit）：全套測試加 junit、型別比對、成績單、以固定種子抽樣的變異、瀏覽器抽查（port 在 8400–8499 中指定）、check --as-of、render；使用者讀報告後只簽一次，簽核寫進 signoff.json 並綁定證據帳的雜湊。
- （不屬於 P3-10，但由 P3-10 的預分流產生）約 9～12 個缺口功能批：狀態表、匯入檢查、卡值與尖峰偵測、資料中斷事件、標籤來源、「還沒建模（已累積 a/b）」、精靈接著做、每週預期誤報、事件類型、環境身分、待辦逾期。各自另做設計，可以和 P1、P2 並行。

## P3-10 缺口功能第一波設計的批次（設計完成，2026-10-14；E 節 12 題已裁決照建議，排程見交接 README §2.2～§2.4）

### R0.4.1 狀態表（色碼集中、灰階可讀）（`designs/p3/gap/GAP-R0.4.1_status_table.md`）

- P3-10-G-R0.4.1-a 狀態表與色碼集中（約 1～1.5 個標準批）：新建 src/health_index/deploy/status_table.py，內容有色調、形狀族、主狀態、變體、徽章（待確認加 ◇、新增追趕中）、退役字。workbench 新增 line_state、status_chip、status_text、badge 與產生 CSS 的函式；STATUS_LABELS 保留成唯讀別名。改 8 個前端檔約 80 處顏色（其中 27 處顏色真的會變、18 處要判斷意思）、29 處狀態字。demo_app._detail 的「無法判斷」改用狀態表的灰；資料管理檢查報告的點改成「只超一段＝琥珀、持續＝紅」。CSS 補上 .warning；直接改手冊第 03 節那張狀態表；寫 user_choices 附錄 A。批次工具三檔不動，由 P2-B3 負責。測試：T-ST1～T-ST6、T-ST12。依賴 UI-G4 已 commit、P3-9-1 之後。建議時機：P1 第 15a 批之後、第 16 批之前（看 Q1）。完成後把 P3-10-a 的 5 筆交接記下來。
- P3-10-G-R0.4.1-b 時段結果一致＋圖上形狀（約半批）：新增 WINDOW_RESULTS（● 未超標、◇ 單次超標、× 持續告警、□ 無法判讀）與 window_result。改用的圖有 demo_app._timeline_fig、replay_workspace.figure（含 hover、表頭、結論句）、data_workspace.report_view，不碰 realtime_figure。_LEGEND 由狀態表產生；stream_asset 過期句的「健康」改成「未超標」；CSV 加一欄 result_zh；改手冊兩段。測試：T-ST7～T-ST9，並改 test_monitor_stream 約 L640 的期望值。建議時機：第 19 批清理之後、P2 開始前，和 P3-9-2 同一段。
- P3-10-G-R0.4.1-c 「沒有分數」的原因清單（約半批到一批）：新增 REASONS 與 no_score 單一出口，15 處出口改走它（demo 7、monitor 6、replay_workspace 2）。_score_current 把儀表無效值（data_quality，附儀表名稱）和讀不到（data_unreadable）分開；加入 data_outage（R1.1.2.3）、other_product（R2.1.1）；附 R3.3.1 逐條對照。產線卡第二行改寫原因類別字，不加〔類別〕前綴。測試：T-ST10（用 AST 規定這三個狀態字只准出現在 no_score 內與比較運算中）、T-ST11。建議時機：P2 之後、P3-10-c 第一次完整盤點之前；若 P3-10-a 改判 C1，這一批取消。已排程：交接 README §2.4「P2 之後」第 3 項（R2.1.1-e 之後；P3-10-a〔§2.3 第 21a 列〕確認 C1 之後才做）。

### R1.1.2.3 資料停送記成事件（`designs/p3/gap/GAP-R1.1.2.3_outage_events.md`）

- P3-10-G-R1.1.2.3-a（約 1 個 P1 一般批次）：停送記成事件（monitor.py 加表、_track_outage、outage_text，並寫死 stream_asset 的判斷順序），首頁與產線頁上方不再沿用停送前的燈號（workbench.overview、fleet._deferred_view、demo_app._live_result），舊黃字改成正確的延遲說明，加結構掃描，M20 改名並改期望值，M2 加一行斷言，另改操作手冊、部署指南、data_model_lifecycle、monitor_design_final 與 user_choices。驗收測試：T-OUT-1～11、T-OUT-13～15、M20、M2。依賴 Q1、Q2 裁決與 P1 全部完成；建議排在 P3-9-2 之後。如果試點的線會綁即時來源，可以提前到 P1-6 C2 之後（代價見 §5）。
- P3-10-G-R1.1.2.3-b（約半批）：產線頁「資料來源」的停送紀錄（data_sources.source_card，只在產線頁顯示；停送中那一筆放在「收資料」下面，不用點開），操作手冊補一句。驗收測試：T-OUT-12。依賴 -a；如果真實產線不綁即時來源，可以延後。

### R2.1.1 未監控與「可建模」提醒（`designs/p3/gap/GAP-R2.1.1_not_monitored_todo.md`）

- P3-10-G-R2.1.1-e（Q2 有答案後排第一；先等 R0.4.1-a、P1-6 C2）：在跑模型不認得的產品時不亮綠燈。新增狀態代碼 other_product 與 watched_elsewhere；產品清單由一個共用函式算（covered_of）；處理約 20 處讀狀態的地方（全廠計數、橫幅、篩選、健康度欄、排序）；套用的線讀報告最後一段；順帶讓 D2b 線只評宣告的產品。程式約 +270 行，測試 TE-1～TE-12 約 350 行，另改既有 T-H1／T-H1c 的期望值。Q2補充 2026-10-14 照建議「要」：標了「不用監控」的產品在跑時，沒有未結待辦就排到後面、不進「需要處理」（TE-13）
- P3-10-G-R2.1.1-a：累積進度。buildable.need_rows/scan/summary；自動監控三條資料流路徑做增量掃描（不改 _write_line）；靜態自家資料線與套用的線算完記住；網頁顯示時依當下登錄重算；首頁一行與「模型與版本」分頁的產品表；_duration_text 改成共用。程式約 +300 行，測試 TB-1～TB-11 約 400 行
- P3-10-G-R2.1.1-b1：「可建模」提醒顯示，以及「不用監控」（可多選）和「由哪條產線監控」兩種標記（product_watch 與稽核）。提醒放首頁那條線、產品表、監控設定頁的完整清單；告警待辦頁只放一行連結。程式約 +200 行，測試 TR-1～TR-6 約 250 行
- P3-10-G-R2.1.1-b2（等 UI-G4 commit 與 GAP-R2.2.4 設計定稿）：去建模。選段設定改為 {auto, product, features}，auto_golden 加 product；精靈預填產品、參數、每段筆數、區域、停機門檻建議值與 API 時段；建模成功後兩條線各記一筆 record_watch_after_build；「更換」誤用提醒；完全沒有模型時走 _build_entry。程式約 +250 行，測試 TR-7～TR-14 約 350 行
- P3-10-G-R2.1.1-d（看 Q3 與 B(1)，只有滾動資料夾才做）：export_snapshot；超過 10 萬列或 10 MB 就拒絕並說明，與 pull_history 相同；預設範圍最多 4×b 筆；綁新線時預設用原資料來源設定。程式約 +150 行，測試 TD-1～TD-5 約 150 行
- （原 c 批取消：套用的線已納入 a 批）

### R2.2.4 建模精靈關掉後接著做（`designs/p3/gap/GAP-R2.2.4_wizard_resume.md`）

- P3-10-G-R2.2.4-a 建模中斷不留孤兒（小、沒有新畫面）：新模組 build_journal.py，建模紀錄寫在 <MODELS_DIR>/_building/，建模期間握檔案鎖；build_model_for_process 加 before_save 參數；_build 寫 J1～J6（J1 寫不了就不建）；服務啟動時 reconcile 處理 R1（已存好的版本照實記下）、R2（孤兒模型檔搬到 _interrupted/、不刪）、R3（空殼產線收回，連同已寫入的停機門檻）；storage.verify 加一行 _interrupted 提醒。測試 T-BJ1～T-BJ8。依賴：17a 已 commit。
- P3-10-G-R2.2.4-b 換關保存、未完成的建模清單、接著做第①～③關、放棄（最大，估計約與 UI-L2、L3 同級）：新模組 wizard_drafts.py（DraftStore、settings_key、resume_payload、close_reason）；新 Store wiz-draft、wiz-settled、drafts-refresh；新 callback _autosave_draft、_wiz_name_resume、_wiz_draft_info、_goto_confirm、_drafts_list、_discard_draft；改 _enter_wizard（Input 加在最後）、_wiz_source、_wiz_bind（輸出個數不變）、_reset_wiz_created、_reset_wiz_stopgap（理由不帶回）、_on_dataset、_golden_modes、_golden_preview、_invalidate_legacy（加入「載入中」判斷與 policy-refresh）、_build（載入中拒建）；改 _URL_NO_WIZARD 文字、手冊、部署指南。測試 T-WD1～T-WD5、T-WR1～T-WR5，另改既有 T-U5 一條。依賴：P3-9-1、G5a、G5b 已 commit。
- P3-10-G-R2.2.4-c 接回已建好的版本（第④／⑤關）：_build 用 record_build 把結果記進草稿（同分頁才寫，被別的分頁改過的照常建模但不寫草稿）；建模紀錄加 draft、settings、key；reconcile 把結果寫進草稿（last_tab=system）；resume_payload 檢查建好的版本；close_reason 加三條規則（已是現役、已不是待啟用、這條線有更新的版本）；_invalidate_legacy 讓接回的版本在指紋相同時不作廢，判斷規則存檔仍作廢；抽出 _built_card（含效能未驗證、設定差異、wizard-build-head 的 id）。測試 T-WD6、T-WD7、T-WR6～T-WR9。依賴：批 a、批 b。

### R2.3.1 每週預期誤報次數（`designs/p3/gap/GAP-R2.3.1_weekly_false_alarms.md`）

- P3-10-G-R2.3.1（一批，初稿的 -a、-b 合併）：驗收紀錄多存三樣東西——取樣間隔（沿用 demo.sample_seconds）、段內／段外實際評分的時間範圍（只看至少有一段完整時段的區段）、段外在基準段之前／之後的段數（新增關鍵字參數 selection_last_row）。重疊檢查拒絕三種情況：段外與訓練列重疊、段外與段內重疊、段內與訓練列重疊；訓練列沒記錄時也拒絕。activation.weekly_view 是現場單位的唯一定義：先判代表性與能不能估，再做換算。建模精靈第④關由 demo_app._build 把兩句話的首屏結論框放在建模標題正下方（pg-notice 樣式，第一句用短句表）。驗收卡表格加時間範圍與外推／內插、加算法說明，刪掉卡片底部的重複提示框；own_data_notes 刪掉前兩條。acceptance_brief 加每週件數或「代表性未驗證」，自家資料舊版本讀 provenance 的取樣間隔。改動檔：acceptance.py、activation.py、workbench.py、demo_app.py、fleet.py、新測試 tests/test_weekly_false_alarms.py（T-WF-1～11）、既有 2 條測試改期望值（test_acceptance_outside T5-3、test_workspace_datasets T-W14），另更新 user_choices 與操作手冊。依賴：UI-G4 已 commit；G5a、G5b 已完成；若 P3-1-b2 已完成，首屏要帶 events。規模估計：程式 170–240 行、測試約 280 行（NOT VERIFIED）。時機依 Q3（建議 G5b 之後、UI-W 之前）。

## 第三波設計的批次（設計完成，2026-10-14；G 節 15 題 2026-10-14 已裁決：Q-f0 選 (c)、R1.1.1.2-Q3 選 (a) 並把等料說明放上網頁、其餘 13 題照建議；排程見交接 README §2.2～§2.4）

### R1.1.3.1 標籤來源（`designs/p3/gap/GAP-R1.1.3.1_label_source.md`）

- 批 1 R1.1.3.1-1 擋下時的訊息與出路（小，約半天～1 天）：新增 LabelProblem 例外與 label_problem_advice（出路句的唯一來源）；normalize_frame 的空白與模式值訊息改成「列號範圍＋原檔時間」；出路依手動匯入、API 抓歷史、檔案資料流、API 資料流分開寫；_classify 機台空白補出路句；同時改試用指南（L535–538、L600、檔案資料來源一節）與操作手冊。測試 T-LS8、T-LS9（含「照訊息的時間重新開始收，真的救得回來」）。已排程：交接 README §2.2 第 17e 列（17d 之後、17f 之前、UI-W 之前；Q1 照建議 (a)）；能不能趕在 11 月試點前完成不保證。
- 批 2 R1.1.3.1-2 資料管理：標籤從哪裡來、分成幾次生產（小，約 1 天）：sources.run_numbers、workspace_datasets.production_runs（列出前 10 次與最後 10 次）、data_workspace.label_sources（與 normalize_frame 同語意）；create_snapshot 新增不進身分的 saved_by（只有手動匯入寫）；save_message(rec, frame=None) 加生產次數，並對人工指定的模式、產品給提醒與出路，未具名時加小字；② 加一個預設收起的區塊，摘要列直接寫重點。API 資料版本的「誰」用最早一筆抓取紀錄。測試 T-LS1～T-LS7。已排程：交接 README §2.3 第 0d 列（0c 之後）。
- 批 3 R1.1.3.1-3 產線頁與綁定表單（小，約半天～1 天）：產線頁「資料來源」一節加一塊可展開的來源說明。示範線寫一句（示範情境內建、全部當穩定生產）；ws- 線與套用線寫一句指向資料管理 ②；綁過資料來源的線依 bindings_history 列出每條資料流（新的在前），檔案資料流的固定值歸給資料版本保存人。綁定表單加一行 label_source_short，人工指定時加橘字提醒。不改任何時間線圖。測試 T-LS12、T-LS13。已排程：交接 README §2.3 第 0e 列（緊接 0d）。
- 批 4 R1.1.3.1-4（只有 Q1 選 (b) 才做；中型；2026-10-14 Q1 選 (a)，不排程，現場問卷回答或真實產線接即時資料之前再問）：標籤空白或看不懂的列標成「情境未知」、其餘照收，手動匯入維持擋下；會動到評分範圍、換線回來、首頁狀態、R2.1.1、R0.4.1-c。做法概要見 §3.7，動工前要補規格並經紅隊。
- 批 3 加做（只有之後改選 J2 才做，約多半批）：產線頁顯示「第幾次生產」，做法是自動監控每輪累加（run_acc），見 §3.8。

### N3 環境身分（`designs/p3/gap/GAP-N3_environment_identity.md`）

- P3-10-G-N3-a1 環境身分核心（約 0.6～0.7 批，推估）：新模組 deploy/environment.py（read 讀時拿同一把鎖、declare、describe、banner_text、basis、same_period、stamp_note、stamp_text、只有兩項的 preflight、指令列 show／declare 加 --confirm）；Incident.opened_env 與 upsert_episode(opened_env=)；監控的 _Ctx／RunReport／執行紀錄 env_code（在 _run_lines 一開頭讀），每輪輸出只在第一輪、身分改變或異常時印，紀錄檔只寫一次；每頁的標示列與右上角標籤；監控設定頁唯讀的環境身分區；狀態表三個徽章；部署指南與試用指南（env.cmd、試點升版先宣告試點、還原後先宣告再開監控）。測試 T-EN1～T-EN6。依賴：R0.4.1-a、UI-G5a／G5b 之後。
- P3-10-G-N3-a2 顯示與匯出（約 0.4 批，推估）：待辦卡片與產線頁告警列的身分小字（比對基準是試點或正式時才加）；待辦 CSV 最後一欄 opened_env；monitor status 第一行顯示環境身分；首頁「自動監控的電腦或資料夾和本畫面不同」黃字（比電腦名稱與資料夾）；操作手冊。測試 T-EN7～T-EN9。依賴 a1。
- P3-10-G-N3-b 併進 P2-K1：kpi_summary(env=) 的主數字、by_env、讀不到時暫停（paused）；demo.event_overview(env=) 過濾效益卡並另列 roi_other；P2-K2 的說明文字。測試 TK-N3 五個情境：正式、效益卡、試點、需重新宣告、讀不到。若 K1 先落地，改成 K1 之後一個約 0.3 批的小批（照 Q1 (a)，a1、a2 排在 K1 之前，所以 N3-b 寫進 K1 的規格）。
- 排程（2026-10-14 Q1 照建議 (a)、Q2 照建議 (b) 指令宣告）：交接 README §2.3 第 4a、4b 列（P2-Q4 之後、P2-K1 之前連做 a1、a2），N3-b 併進第 5 列 P2-K1；從 P3-9-1 之後算，前面約 27 批（2026-10-14 排程後重算：P1 剩 15 批、P1 與 P2 之間 8 批〔0b、0c 各算 2 批〕、P2-Q1～Q4 4 批；推估）。N3-c (ii)、N3-d 不寫程式：部署規定在 a1 寫入，現場確認在 P3-8（§3.7.2）。若 Q2 選 (a) 網頁宣告：照 §3.8，約多 0.3 批，並在 G1 測試名單登記。

### N11 逾期與大量關案可見（`designs/p3/gap/GAP-N11_overdue_visibility.md`）

- P3-10-G-N11-a「逾期」看得到：policy 加三項逾期時限（OPS_KEYS，加在 SETTINGS 最後；P2-G4 之後就排在 g1_fa_alpha 後面）。events 加 overdue_limits、overdue_of（從第一次開案算；有人認領也照算；狀態等於待認領才算「沒人認領」；no_limits 優先於 no_opened_at），close 加 overdue_limits 參數、在關案歷程記 overdue，ack 加 note 參數（認領註記）。notices 加 KIND_ROLE_ZH（兩欄）、role_text、NOT_TODO_ZH；status_table 加 BADGES['overdue']。assets_overview 加 now 參數（沒給就不算），每條線多三個 active_overdue* 欄位，全廠數取各線加總。workbench：event_list（now、limits、limits_error；卡片標記與說明句、『已逾期』篩選、提示框件數、輸入框提示字）、act_on_incident、status_summary（『未結事件』格的小字）、incident_notes、todo_rules_panel、policy_panel（小標題、head、scope_note）。demo_app：_home_metrics 傳 now，另改 evt-filter、_events_body、_event_action、_policy_save。測試：新 tests/test_todo_overdue.py（T-OD-1～9、14），test_policy.py 兩條改期望值；另改手冊與 user_choices。依賴 P2-K1、P2-N1、P2-G3、GAP-R0.4.1-a、UI-G5a／G5b。估計程式約 260～340 行、測試約 300～380 行（NOT VERIFIED）。
- P3-10-G-N11-b 主管數字：kpi_summary 加 overdue_limits、overdue_error 參數。三樣數字：逾期未關（N3 落地時另列其他身分期間的件數）；本月逾期後才關（讀歷程裡每一筆由人關案，任一筆逾期就算一件）；集中關案（從歷程算，同一人 60 分鐘內 5 件以上，被算進來的件相隔 ≤60 分鐘就合成一次；跨月時明細寫這一次的全部件數與其中本月件數）。event_overview 傳參數。event_kpis 在『待處理』『本月關案』兩格加小字、加說明與明細（待辦編號做成按鈕，source 用 kpi: 前綴；效能未驗證件數用 wb.unverified_task_label 算），各產線表多一欄。_events_for_line 認得 kpi: 前綴。測試：test_event_kpis.py 加 T-OD-10～13，T-OD-6 擴充。依賴 N11-a、P2-K1、P2-K2；建議緊接 N11-a。估計程式約 150～210 行、測試約 230～280 行（NOT VERIFIED）。
- 排程（2026-10-14 Q2 照建議 (a)、Q5 照建議 (a)）：P2 全部做完之後、P3-10-c 之前，N11-a → N11-b（交接 README §2.4「P2 之後」第 4 項）。

### R1.1.1.2 卡值與尖峰（`designs/p3/gap/GAP-R1.1.1.2_stuck_spike.md`）

- P3-10-G-R1.1.1.2-a 卡值檢查與儀表問題紀錄（約 1.5 個一般批次）：validity.py（純函式）＋validity_context.py、判斷規則設定「卡值倍數」、資料來源凍結整列規則、資料流 carry 承接卡值起點、靜態時間線／首頁燈號（_current_window_detail）／下鑽（資料流讀已存結果）／資料管理（history 參數、分角色指名、20% 提醒）／段外驗收（段內與偏移群組不檢查）接上、首頁建議下一步與主按鈕、policy_diff_notes 依設定項分開寫、epoch 說明（資料流／靜態分開）、產線頁「儀表問題紀錄」與「誤判時怎麼辦」、CSV 加欄、建模訊息提醒；不改 detectors/、health.py、runner.py、tail_segments、normalize_frame、模型檔格式。測試 T-DQ1～T-DQ16。已排程：交接 README §2.2 第 17f 列（17e 之後、T7 之前、UI-W 之前；Q5 (a)）。2026-10-14 Q3 選 (a) 並要求把等料說明放上網頁：本批另做產線頁「儀表問題紀錄」的等料收合區與首頁卡值原因句的「等料」字（設計 §3.5-A、§3.5-C、§12 後「2026-10-14 裁決後修訂」）；設計原本「修好後到模型與版本切回原版本」經查證沒有這個功能，已更正為「修好後再建一個含它的版本並啟用」。
- P3-10-G-R1.1.1.2-b1 逐支儀表「不檢查卡值」的例外（約 1 個一般批次）：instrument_faults.json 存放（損壞時本輪不評分）、所有線都能標、不限時間、進評分摘要、首頁琥珀提醒。測試 T-KF1、T-KF3、T-KF5、T-KF6、T-KF7。已排程：交接 README §2.2 第 17g 列（與 a 連著；Q5 (a)）；另補等料收合區的 b1 句子（設計 §3.5-C）。
- P3-10-G-R1.1.1.2-b2 已知故障宣告（約 0.5～1 個一般批次）：只有綁了資料來源的線可以宣告；從宣告當下最新一筆資料之後生效（看資料時間，不看電腦時間），解除時留紀錄；建模基準段與宣告期間重疊時擋下；首頁寫「已 N 天」、理由截短。測試 T-KF2、T-KF4、T-KF6。Q3 已在 2026-10-14 選 (a)：照建議等試點後、API 有規格時再做，最晚 P3-10-c 之前；**到 P3-10-c 開始時 API 規格還沒來就不做，照 GAP-R1.1.1.2 §4.3 P3-10 列 (6) 登記限期 P3-5，P3-10-c 不等它**（交接 README §2.4 第 6 項）。`pending_decisions.md` H2（要不要改 (b)）在試點結束時問，不管 b2 做了沒有；另補等料收合區的 b2 句子與展開規則。
- （只有 Q3 選 (b) 時）P3-10-G-R1.1.1.2-c 其他儀表照常監看：另做設計，約 1～2 批。2026-10-14 Q3 選 (a)，不做，除非日後改選（`pending_decisions.md` H2）。

### P3-1-f 資料流期間的已知事件（`designs/p3/P3-1f_stream_events.md`）

- P3-1-f1 資料流期間事件的讀取與歸屬（後端，只存不算、不影響標示）：monitor.stream_coverage／stream_windows／stream_normal（只讀）；known_events.choose_chain、_stream_part（R1～R7、R9～R13 的每件結果與計數）、stream_where、stream_freshness；封存檔 stream（counted=false）；若 b1 沒有待啟用版本指紋規則則一併實作。測試 T-KF-1～8、10、11a、12、13、16、17。依賴：核心 b1、b2（排程在 e 之後；e 與 f 互不依賴，f 設計 §5）。
- P3-1-f2 併入計分與畫面：R8 合成件等待、R12 資料流正常期門檻、R13 偏差加註併入核心三態；讀取出錯改為整次失敗；事件表欄、結果卡、產線頁與版本列提醒文字、操作手冊一段、同步核心設計 §4.4 列。測試 T-KF-9、11b、14、15、18、19。依賴：f1。
- 排程：核心 a → b1 → b2 → e → f1 → f2（交接 README §2.4「P2 之後」第 1 項）。2026-10-14 Q-f0 選 (c)「兩種都有」（非建議）：f1、f2 照做；P3-1-g 在 f2 做完後再問使用者（`pending_decisions.md` H1）。Q-f2 照建議 (a)。

### T7 兩段比較讀自家資料（`designs/p1/uiflow_T7_design.md`）

- T7-a 後端（約 1 個標準批）：新增 demo.compare_target、demo.compare_choices（停機門檻必填，§3.2.3）、reentry.segment_bounds 包裝、workspace_datasets.stream_tail；segment_view 加 10 步把關（自家資料要選時段、兩段不重疊、同產品、排除非穩態與無效值、比較段不超過基準 1/10 只取開頭、穩態偵測法與小波法上限 1,000 筆、最少筆數、切不出穩態段就擋下），不再白算正常段，加 notes、trend 等新鍵，舊的 note 拿掉 Holm 句。改既有 test_segment_view.py（4 條）與 test_line_stop_gap.py T9；新測試 T-SC1–T-SC9、T-SC8b–d、T-SC18–T-SC20。已排程：交接 README §2.2 第 17h 列（UI-W 之前；T7-Q2 (a)）。
- T7-b1 畫面核心（約 1 個標準批）：產線頁上方加「比較兩段時間」按鈕，套用線、沒有現役模型的線改灰字；seg-ctx（session Store）、_open_compare、_segview_sources、_segview_choices；_open_line 加 seg-back（宣告在 State 之後）；回產線與到待辦；各種「無法比較」與「讀不到」的說明；表格依 Q1(a)（差異分數、中文統計名、偏高偏低）；進階選項收起，統計量預設 3 種；計算中提示改字；手冊與試用指南。新測試 T-SC10–T-SC17；改 T-U3、T-U8、G1 running 集合、T-K4 docstring。已排程：交接 README §2.2 第 17i 列（UI-W 之前；表格照 T7-Q1 (a) 拿掉「偏離／雜訊內」判定）。
- T7-b2 圖與文件（約半批）：圖改用 trend 畫差最多的 3 個參數（依平均、中位數挑），加基準範圍帶與兩條平均線、時間軸用資料時間；必要時從 fleet.variable_trend_figure 抽共用小函式（以 13a 落地後的版本為準）；手冊補「圖怎麼看」。新測試 T-SC21。已排程：交接 README §2.2 第 18a 列（UI-W 之後、清理之前；T7-Q2 (a)）。
