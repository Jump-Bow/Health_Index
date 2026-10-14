# P1 剩餘各批的工作指示（給接手者）

> 這是 Claude 每批交給實作者的範圍與行為驗證說明（原本在 Claude 暫存區的 `make_batch.py`），匯出到這裡讓 Codex 照同一份指示做。
> 每批流程照 `batch_protocol.md`；狀態以 `README.md` §2.2 為準（已完成的批次不要重做）。設計與裁決衝突時以 `decisions_log.md` 的使用者裁決為準。
> UI-W、清理沒有列在這裡（照 `designs/p1/uiflow_design_final.md` §8.10、§9）；T7 已設計（`designs/p1/uiflow_T7_design.md`），拆成 17h T7-a、17i T7-b1（UI-W 前）、18a T7-b2（UI-W 後、清理前），條目見下。

## 7 P1-6 D（P1-6-D-舊畫面8050退場）

- **設計**：docs/handoff/designs/p1/reentry_design_final3.md ＋ docs/handoff/designs/p1/reentry_addendum.md（優先）（§7、§10 批次 D）
- **範圍與驗收**：P1-6 批次 D（使用者裁決 D7、Q-R4、Q-R6）：刪 frontend/app.py 與 tests/test_frontend.py；改 frontend/__init__.py 的 docstring；api/schemas.py 的 is_reentry／reentry_campaigns 標『舊規則、僅示範』；:8000 示範服務保留並在文件寫明『讀不到產線、模型、工作區，只是示範用』；依 §7.3 改文件（startup_manual 改短的轉址頁、deploy_guide、functional_design、guides/README、data_model_lifecycle 與操作手冊寫 Q-R7 白話說明）並重產 docs/index.html；T-R27（tests/test_timeline_layers.py：子分數三層與 L2 鑑別、SPE 上限接對）補上舊測試仍成立的意圖；commit 訊息附 §7.4 逐條去向表。驗收：T-R25、T-R26、T-R27。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：確認 :8050 舊畫面已移除、:8000 示範服務仍可啟動且文件寫明僅示範；docs/index.html 為最新；新版產線頁含舊畫面值得保留的白話說明；grep 全 repo 沒有指向已刪檔案的引用。

## 8 P1-6 A3（P1-6-A3-換線回來待辦欄）

- **設計**：docs/handoff/designs/p1/reentry_design_final3.md ＋ docs/handoff/designs/p1/reentry_addendum.md（優先）（§5.1、§10 批次 A3、§9 T-R18b）
- **範圍與驗收**：P1-6 批次 A3：workbench.reentry_block 加 incidents／monitor_status 參數與「待辦」欄；residual／drift_later 的段取 episode_note 選中的同一個期間（該段第一個持續異常期間 [start_ts, last_seen_ts]），在 incidents 裡找同一條線（policy.same_line）、kind=process、資料期間有交集——與 IncidentStore.upsert_episode 的候選條件同一個判斷（若監控批次已有獨立函式就直接用，否則抽成 events.episode_overlaps，行為不變、監控 I1–I5 照綠）；對到多件取最早一件。顯示：找到寫「待辦 #編號（狀態）」，已結案或 signal=cleared 寫已結案／已解除；找不到寫「尚未開待辦（自動監控上次執行：…）」或「（自動監控還沒有執行過）」，storage 擋寫時沿用監控線狀態的白話原因；絕不寫「已開待辦」除非真的查到。呼叫端（demo_app 產線頁、證據頁）傳入這條線的待辦與 monitor.status。新加的時間一律依 shown_time 規則（有時區換成台灣時間並標明、沒有時區照原樣並標「資料未標時區」）；順帶把 P1-6 A2 換線回來區塊與 CSV 的回來時間、判定裡的時間改用同一規則（docs/handoff/post_p2_plan.md 列的待補：自家資料線目前差 8 小時；先寫會紅的測試）。驗收：T-R18b（含同段第 1 窗與第 20 窗各一件、第 20 窗那件已結案時顯示第 1 件的狀態）＋A2 時間時區測試。與使用者裁決（decisions_log.md 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；依定稿 §9 的依賴與順序，不提前做其他批次。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存工作區：一條自家資料線換線回來後殘留偏移、自動監控開過待辦，確認產線頁換線回來區塊的待辦欄顯示正確編號與狀態；監控從未執行的線寫「自動監控還沒有執行過」；時間與同頁其他時間同一時區寫法（台灣時間）。

## 9 UI-L1（P1-UI-L1-合併產線頁）

- **設計**：docs/handoff/designs/p1/uiflow_design_final.md（§2.1–§2.5、§2.8、§8.5、§8.11、§9 L1）
- **範圍與驗收**：畫面流程定稿批次 L1：產線明細與異常證據合併成一頁——line_detail_data(with_timeline=False)、demo.assets_overview(only=pid)、四種線（靜態、即時、套用、套用＋來源）在合併頁的畫法（bound_panel 只一次、全樹 id 不重複）、_run_view 包裝與 run-key（進線與切分頁不鎖整頁、切回不重算）、移除 scr-results 與 _open_model、導覽只在 bundle 變了才寫、_detail 防過期、_fleet_tick 與簽名（60 秒刷新不再整塊消失）、「下一條需要確認」按鈕（直接用 UI-G3 已有的 wb.line_priority）、精靈預覽標版本、圖軸時區、完整版 reentry_block（含 P1-6 A3 的待辦欄）、頁名字串與手冊（§2.8 被移除的頁面與按鈕逐條改字串，commit 訊息附清單）。§8.11 列的既有測試調整逐條寫 WHY；_run 本體與回傳不變。驗收：T-U10–U13、T-U16–U21、T-V7。與使用者裁決（decisions_log.md 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；依定稿 §9 的依賴與順序，不提前做其他批次。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存 UI：四種線各開一次合併產線頁，確認只算一次、不鎖整頁、切分頁再切回不重算、60 秒刷新不閃、全頁沒有重複 id；「下一條需要確認」依首頁順序跳；手冊與畫面不再指向已移除的頁面與按鈕。

## 10 UI-L2（P1-UI-L2-網址與分頁）

- **設計**：docs/handoff/designs/p1/uiflow_design_final.md（§2.6、§8.6、§9 L2）
- **範圍與驗收**：畫面流程定稿批次 L2：dcc.Location、_sync_url（唯一寫 url.search 的 callback）、page_state／url_search／parse_search、line_tabs／_line_tabs、line-asset、_shell_state 側欄、_events_for_line 的 tab 與 inc: 來源；每次導覽歷史剛好多 1 筆、不出現中間狀態，上一頁依序回到前一個畫面；壞網址不拋例外。驗收：T-U1、T-U3–U9、T-U22（T-U3 對所有導覽 callback 參數化）。與使用者裁決（decisions_log.md 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；依定稿 §9 的依賴與順序，不提前做其他批次。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存 UI：從首頁進 A 線、再進 B 線、開待辦分頁，按瀏覽器上一頁依序回到 B、A、首頁且畫面上的線與網址一致；直接貼 ?line=P&tab=events 開得到；亂打網址不報錯。

## 11 UI-L3（P1-UI-L3-從待辦到參數）

- **設計**：docs/handoff/designs/p1/uiflow_design_final.md（§3、§5 V4／V5、§8.7、§9 L3）
- **範圍與驗收**：畫面流程定稿批次 L3（P1-8）：從待辦一步到參數——資料層描述數字（偏高偏低、偏多少、單一參數趨勢、單位），畫面依 §3.2–§3.4；套用線也要做到；V4、V5。資料格式是加法變更（舊待辦檔照讀），紅隊必審。隱性偏移（每個參數都在範圍內、只有關係改變）時文字寫「關係改變」、圖上註記「曲線在範圍內」——偵測停了這條測試也要紅。驗收：T-I1–I13、T-I2b（T1 路徑切換與點擊計數照實記錄）。與使用者裁決（decisions_log.md 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；依定稿 §9 的依賴與順序，不提前做其他批次。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存工作區：開一件待辦→一步看到主因參數的趨勢與偏高偏低；做一個每變數都在範圍內的隱性偏移，確認畫面寫「關係改變」而不是「超出範圍」；舊待辦檔照常顯示。

## 12 UI-L4（P1-UI-L4-版本時間軸）

- **設計**：docs/handoff/designs/p1/uiflow_design_final.md（§2.7、§8.8、§9 L4）
- **範圍與驗收**：畫面流程定稿批次 L4：版本時間軸（模型版本 v 與工作區版本 rN 同一條，用語「工作區版本 rN」）與步驟條（按鈕帶這條線過去；沒有次數欄；讀不到紀錄時不寫「沒做過」）。驗收：T-U14、T-U15。與使用者裁決（decisions_log.md 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；依定稿 §9 的依賴與順序，不提前做其他批次。 另外：UI-L3 套用線的主因卡指路暫寫「資料管理 → 驗證與使用版本」，本批完成後改指「模型與版本」分頁（devlog 2026-10-14 L3；設計 §3 實作註記）；版本頁的「← 監控設定」按鈕本批拿掉（L2 過渡期，devlog 2026-10-14 L2）。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存工作區：一條線有兩個模型版本與一次工作區套用，確認時間軸順序、目前使用的標示正確；步驟條按鈕帶到正確的線；紀錄讀不到時不寫「沒做過」。

## 13 UI-G4（P1-UI-G4-重選與下一步）

- **設計**：docs/handoff/designs/p1/uiflow_design_final.md（§6 B5-3、B5-4、B5-5、§7、§8.9、§9 G4）
- **範圍與驗收**：畫面流程定稿批次 G4：B5-3 重讀欄位時保留與新欄位的交集、表頭完全相同時帶入已存資料版本的欄位角色／參數／單位／無效值代碼（橘字提醒、仍要勾核對）；B5-4；B5-5 結果訊息內放「下一步」按鈕。B5-5 的前提「驗證模式的逐段下鑽能顯示檢查報告的參數排行」NOT VERIFIED：先查，不成立就停下回報（needs_user_decision），不自行擴大範圍。驗收：T-W1–W4。與使用者裁決（decisions_log.md 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；依定稿 §9 的依賴與順序，不提前做其他批次。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存工作區走 T4（舊模型檢查新 CSV）與 T5（基準更新→啟用→回退）：同表頭新檔不必重選欄位與單位；每個結果都有下一步按鈕、按了帶到正確畫面並捲到結果。

## 13a UI-G4b（檢查報告看單一時段的參數排行）

- **來源**：使用者 2026-10-14 裁決 G4-1 選 B（`decisions_log.md`）。
- **範圍**：在資料管理的檢查報告（舊模型檢查新 CSV 的結果）加「看單一時段的參數排行」，沿用產線頁同一套 `demo.window_detail`（D2b 已支援欄位對應），讓 T4「報告看不到是哪個參數」不再是死路。
- **動工前先補設計**（現況盤點→設計→≥2 視角獨立審查→規格）：要查檢查報告的時段與原資料列號怎麼對應、計算成本、畫面放哪裡、與 G4 的「下一步」按鈕如何銜接。設計與規格存 `designs/p1/`、`specs/`。

## 14 P1-6 B（P1-6-B-監控寫入換線回來原因與待辦加註）

- **設計**：docs/handoff/designs/p1/reentry_design_final3.md ＋ docs/handoff/designs/p1/reentry_addendum.md（優先）（§4.6、§5.3、§5.4、§10 批次 B）
- **範圍與驗收**：P1-6 批次 B：monitor.tail_segments 的 between／seen_products 累加器與 segment_causes（含當時門檻）；static 轉存補原因；line_view.reentries／reentry_evidence（依 epoch 模型）；Incident.reentry 只在 upsert_episode 回傳 created 時寫一次（merged／unchanged 不改、不影響冪等與去重鍵）；drift_later 且起點在第 5 個可判讀時段之後不加註；換線前已有持續異常時改寫 §5.4 的句型。靜態與資料流共用 boundary_causes。資料格式加法變更（舊待辦照讀）。驗收：T-R19、T-R19b、T-R19c、T-R20、T-R3m、T-R21、T-R22。監控設計中與使用者裁決（decisions_log.md 2026-10-08 各段，含 Q-M1～Q-M3 與主代理裁定「門檻／模型改變時以新設定從游標往前 k−1 窗重算計數、不直接歸零」）或每線停機門檻（已 commit；設計 docs/handoff/designs/p1/stopgap_design_final.md＋docs/handoff/designs/p1/stopgap_addendum.md，見 docs/design/data_model_lifecycle.md §6.3.1）不同之處，以裁決與已 commit 的程式為準。★ 實作以 specs/P1-6-B.md 為準（§1.3 D-1、D-2：欄位是 segment_reentry、累加器是 reentry.fold，monitor.tail_segments 不改）。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存工作區：一條資料流線換線回來殘留偏移，資料分次長大跑自動監控，確認產線頁換線回來判定與一次評分逐段相同；開出的待辦卡片有換線回來加註，之後再跑不重寫；舊待辦照常顯示。

## 15 P1-6 C2（P1-6-C2-首頁換線回來觀察中-資料流線）

- **設計**：docs/handoff/designs/p1/reentry_design_final3.md ＋ docs/handoff/designs/p1/reentry_addendum.md（優先）（§5.2、§10 批次 C2、T-R23b）
- **範圍與驗收**：P1-6 批次 C2：monitor.status 的線狀態給資料流線同樣的 reentry_watch（carry 的目前段起點、原因、本段已評窗數），首頁顯示同 C1 的「換線回來觀察中」；資料流線燈號照監控定稿 M22 讀已存分數、不呼叫 _score_current，燈號逐位不變。時間依 shown_time 規則。驗收：T-R23b。監控設計中與使用者裁決（decisions_log.md 2026-10-08 各段，含 Q-M1～Q-M3 與主代理裁定「門檻／模型改變時以新設定從游標往前 k−1 窗重算計數、不直接歸零」）或每線停機門檻（已 commit；設計 docs/handoff/designs/p1/stopgap_design_final.md＋docs/handoff/designs/p1/stopgap_addendum.md，見 docs/design/data_model_lifecycle.md §6.3.1）不同之處，以裁決與已 commit 的程式為準。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存工作區：資料流線剛換回 A、還沒有完整時段時首頁出現觀察提示，燈號與加入前逐位相同；有 2 個完整時段後提示消失。

## 15a P3-9-1（小修與舊程式清理；提前到 G5a 前）

- **設計**：docs/handoff/designs/p3/P3-9_code_hygiene.md（P3-9-1；§4.1 排程理由；§12 紅隊處理表）
- **範圍與驗收**：照設計 P3-9-1：文件索引工具改讀手寫的 devlog 彙總標題、輸出 LF、內容沒變不重寫（之後每批不必手動還原 `docs/devlog/README.md`）；pyproject 設 pytest `testpaths`；示範 API 讀 TEP 改用專案資料夾的 data/tep（找不到專案資料夾維持舊行為）；刪除沒有呼叫端的舊頁首、`_mini_btn`、`demo_app._asset_card` 等死碼（注意：通知模組留給 P3-3，不刪）；`frontend/assets/workbench.css` 的 `#scr-results` 死選擇器一併清。使用者裁決：P3 16 題照建議（decisions_log 2026-10-14）。驗收與測試編號見設計。
- **行為驗證**：從別的資料夾啟動示範 API 仍讀得到 TEP；重跑文件索引工具不改動手寫的 devlog 索引；畫面上看不到任何差別（刪的是沒掛上畫面的程式）。

## 15b R0.4.1-a（狀態表與色碼集中；P3-10 缺口功能）

- **設計**：docs/handoff/designs/p3/gap/GAP-R0.4.1_status_table.md（§5 a 批；範圍 §3.1～§3.8 的 a 部分）
- **範圍與驗收**：照設計 a 批；驗收測試 T-ST1～T-ST6、T-ST12（§6.1）。使用者裁決：E 節 12 題照建議（decisions_log.md 2026-10-14）。完成後照設計 §5 a 批「交接」記下給 P3-10-a 的 5 筆。
- **行為驗證**：照設計 §5 a 批「行為驗證」（主狀態截圖轉灰階、每個狀態有圖示＋可讀的字）。

## 16 UI-G5a（P1-UI-G5a-用語白話）

- **設計**：docs/handoff/designs/p1/uiflow_design_final.md（§1.5、§8.9、§9 G5a）
- **範圍與驗收**：畫面流程定稿批次 G5a：英文與研究用語換白話、正常基準的多種叫法統一；單一來源 wb.TERMS 與 wb.BANNED_VISIBLE、監控設定頁最下方的用語對照收合區（pg-glossary，掃描排除）、手冊詞彙表同步。動工前先盤點被程式比對與已寫進存檔的中文字串（§1.5 列的 startswith／==／in 比對、待辦證據 label、稽核理由、歷程），這些不改字面；要改畫面說法的先改成鍵值判斷並補變異測試。禁止詞不收單一字母，每條禁止詞都要有變異測試（加回要紅、xmeas16／Y型閥／m³/h 不能紅）。批次工具（batch_wizard、batch_onboarding、batch_analysis）的字串留給 P2，掃描測試明列排除。順帶把首頁「處理事件 (n)」改成「處理待辦 (n)」（UI-G3 留下）。驗收：T-G1–G3、T-G5、T-G6。與使用者裁決（decisions_log.md 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；依定稿 §9 的依賴與順序，不提前做其他批次。第三波設計請本批一併處理：`alarms._LAYER_SEMANTICS` 的 L1 提示「感測器凍結/斷訊/超界」改字（GAP-R1.1.1.2 §4.1；本批在 17f 之前，所以由本批改）；「模式／狀態」兩種說法、「生產段／第幾次生產／時段」幾個詞、表單「生產段／campaign 欄位」的禁止詞（GAP-R1.1.3.1 §4）（與交接 README §2.2 第 16 列同字）。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存 UI 走首頁、產線頁、待辦、資料管理、建模精靈，確認畫面沒有 SPE、T²、golden、campaign 等研究用語；用語對照區找得到每個舊叫法；舊待辦紀錄原文照常顯示。

## 17 UI-G5b（P1-UI-G5b-用語中文統一）

- **設計**：docs/handoff/designs/p1/uiflow_design_final.md（§1.5、§9 G5b）
- **範圍與驗收**：畫面流程定稿批次 G5b（使用者裁決 Q3：監控對象一律叫「產線」）：畫面文字的「製程」改「產線」、待辦／時段／上一步等中文說法統一；同 G5a，被程式比對或已寫進存檔的字串不改字面。驗收：T-G4。與使用者裁決（decisions_log.md 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；依定稿 §9 的依賴與順序，不提前做其他批次。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存 UI 走過所有頁面，確認監控對象一律叫「產線」，沒有「製程」「製程監控」殘留（被比對與已存紀錄除外，且有列出）。

## 17a 補測試與小修（P1-補測試與小修）

- **設計**：docs/handoff/post_p2_plan.md（「P1 留下、尚未排批的小問題」一節）
- **範圍與驗收**：P1 留下的待補測試與小修（docs/handoff/post_p2_plan.md 該節逐條）：P1-6 A2 證據頁與 CSV 是否傳入驗收紀錄、wb.reentry_model_flags、資料流證據頁「沒有判定資料」區塊、UI-G1「試抓不重試」說法、UI-G2 T-V8 開案時間與 _same_evidence 舊紀錄防護——這些程式目前正確，補的測試要確認拿掉功能時會紅（變異測試）。已確認的錯誤：demo_app._build 在「監控參數至少需選 2 個」提早返回時只回 4 個值、callback 有 5 個輸出（先寫會紅的測試）；頁首沒填目前使用者時，沒存檔與模型檔已存在兩個失敗出口也要提示「寫成未具名」。與使用者裁決（decisions_log.md 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；依定稿 §9 的依賴與順序，不提前做其他批次。
- **行為驗證（第二位檢查者在隔離環境實際操作）**：在暫存 UI：建模精靈只勾 1 個參數按「建立模型」，畫面顯示「監控參數至少需選 2 個」而不是報錯；頁首沒填姓名時建模失敗的三個出口都有未具名提示。

## 17b P3-7-a（拿掉化驗值的重複計算；提前到 UI-W 前）

- **設計**：docs/handoff/designs/p3/P3-7_compute_cache.md（P3-7-a）
- **範圍與驗收**：照設計 P3-7-a（`sources.py` 的 `y_arrivals_until`／`y_values_asof`；T-CC1；鋼廠同步與晚到 60／240 分鐘逐位元比對）。使用者裁決 P3-7-Q2 (a)。
- **行為驗證**：鋼廠完整趨勢約 83→48 秒，數字逐位相同。

## 17c R2.2.4-a（建模中斷不留孤兒；P3-10 缺口功能）

- **設計**：docs/handoff/designs/p3/gap/GAP-R2.2.4_wizard_resume.md（§5 P3-10-G-R2.2.4-a；§3.5）
- **範圍與驗收**：照設計 a 批；驗收測試 T-BJ1～T-BJ8（§6.1）；依賴 17a 已 commit。使用者裁決：E 節照建議。
- **行為驗證**：照設計 §5 a 批「行為驗證」（建模途中只停自己的 PID、重新啟動後沒有空殼產線、再建模成功）。

## 17d R2.3.1（每週預期誤報次數；P3-10 缺口功能）

- **設計**：docs/handoff/designs/p3/gap/GAP-R2.3.1_weekly_false_alarms.md（§5；範圍 §3.1～§3.6）
- **範圍與驗收**：照設計（一批）；驗收測試 T-WF-1～T-WF-11（§6），既有測試改期望值見 §6.5。使用者裁決：E 節照建議。
- **行為驗證**：照設計 §5 末段（一位複審者在自己的 port 用示範資料與一份自家資料各建一個模型，看第④關首屏、橘框、卡片與版本表）。

## 17e R1.1.3.1-1（標籤空白或看不懂時，擋下的訊息與出路；P3-10 缺口功能）

- **設計**：docs/handoff/designs/p3/gap/GAP-R1.1.3.1_label_source.md（§5 批 1；範圍 §3.3 批 1 第 1～6 點；畫面文字 §3.4 批 1）
- **範圍與驗收**：照設計批 1；驗收測試 T-LS8、T-LS9（§6.1）。使用者裁決 R1.1.3.1-Q1 (a)（照建議）。
- **行為驗證**：設計批 1 沒有另列；照 T-LS9 的情境在畫面與自動監控各走一次（訊息寫出列號範圍與原檔時間、找誰、怎麼救；照訊息的時間「重新開始收」後真的收得進來）。

## 17f R1.1.1.2-a（卡值檢查與儀表問題紀錄；P3-10 缺口功能）

- **設計**：docs/handoff/designs/p3/gap/GAP-R1.1.1.2_stuck_spike.md（§5 a；範圍 §3.4 第 1–15 點；等料說明見 §3.5-C 與 §12 後「2026-10-14 裁決後修訂」）
- **範圍與驗收**：照設計 a 批；驗收測試 T-DQ1～T-DQ16，以及 2026-10-14 稍後加的 T-RB1～T-RB6。使用者裁決：G 節 Q1、Q2、Q4、Q5 照建議，Q3 選 (a)（並要求把等料說明放上網頁）；2026-10-14 16:26 依據更正後重新確認，選「(a)＋補兩個小功能（建議）」：版本表顯示每個版本的參數與每段筆數、「退回上一個啟用過的版本」按鈕（設計 §5 a「2026-10-14 稍後裁決」）。原寫「使用者確認 R1.1.1.2-Q3 之前不寫死等料文字」已解除。**例外批：先寫施工圖並經 2 位獨立審查**，施工圖要逐條擇定設計 §12 後「2026-10-14 裁決後修訂」第二條的疑點 1～9。
- **行為驗證**：設計 §5 a 第 1～7 點，含等料收合區與「只監控部分參數＋每窗筆數不是預設值」的線照補救步驟在畫面上走一次（第 7 點：建頂替版本、修好後按退回、套用的線看不到按鈕）。

## 17g R1.1.1.2-b1（逐支儀表「不檢查卡值」的例外；P3-10 缺口功能）

- **設計**：同 17f（§5 b1；範圍 §3.4 第 16–18 點；另補 §3.5-C 等料收合區的 b1 句子）
- **範圍與驗收**：照設計 b1 批；驗收測試 T-KF1、T-KF3、T-KF5、T-KF6、T-KF7（卡值設計的編號，`KF` 後面沒有連字號；和 P3-1-f 的 T-KF-1～19 是不同組）。使用者裁決 R1.1.1.2-Q5 (a)：與 17f 連著做。
- **行為驗證**：設計 §5 b1「行為驗證」。

## 17h T7-a、17i T7-b1、18a T7-b2（兩段比較讀自家資料、從產線頁帶入這條線）

- **設計**：docs/handoff/designs/p1/uiflow_T7_design.md（§5 各批）
- **範圍與驗收**：照設計 §5：17h T7-a（T-SC1～T-SC9、T-SC8b～d、T-SC18～T-SC20，改既有 5 條）；17i T7-b1（T-SC10～T-SC17，改 T-U3、T-U8、G1 running 集合、T-K4 docstring；表格照 T7-Q1 (a) 拿掉「偏離／雜訊內」判定）；18a T7-b2（T-SC21；UI-W 之後、清理之前，T7-Q2 (a)）。**17i 寫規格前先問 `pending_decisions.md` H3**（套用的線要不要也能從產線頁帶入）；選 (a) 的話，套用的線在 UI-W 照實記成死路。
- **行為驗證**：設計 §5 各批「行為驗證」。
