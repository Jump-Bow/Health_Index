"""用法：python make_batch.py <key> <base_commit> <baseline_tests> → 產生 batch_<key>.js"""
import json, sys
SP = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad"
MON = SP + r"\p1\monitor\design_final.md"
REN = SP + r"\p1\reentry\design_final3.md ＋ " + SP + r"\p1\reentry\addendum_main.md（優先）"
UIF = SP + r"\p1\uiflow\design_final.md"
COMMON_UI = ("與使用者裁決（p0_context 2026-10-10「畫面流程設計後」Q1–Q3）不同之處以裁決為準；畫面文字白話；偵測器數學不動；"
             "依定稿 §9 的依賴與順序，不提前做其他批次。")
COMMON_MON = ("監控設計中與使用者裁決（p0_context 2026-10-08 各段，含 Q-M1～Q-M3 與主代理裁定「門檻／模型改變時以新設定從游標往前 k−1 窗重算計數、不直接歸零」）"
              "或每線停機門檻（已 commit；設計 p1\stopgap\design_final.md＋addendum_main.md，見 docs/design/data_model_lifecycle.md §6.3.1）不同之處，以裁決與已 commit 的程式為準。")
B = {
 "m1": dict(batch="P1-M1-待辦存放與人的動作", design=MON + "（§7.5、§7.6、§8、§13 批次 1、§14 批次 1）",
   scope=("監控設計批次 1（P1-3）：deploy/filelock.py（可重入、包住整段讀改寫的檔案鎖）；events.py 加鎖、新欄位（全部有預設值、舊 incidents.json 照讀）、"
          "ack／close／reopen、IncidentChanged、snapshot；storage.inspect 改用 snapshot；待辦畫面（認領、關案、重開、處理歷程、兩人同時操作被擋時黃框提示）；CSV 欄位（含關案人，Excel 開啟不亂碼）。"
          "驗收：I6、I7、I8、I9（多程序＋多執行緒各 68 件都在）、I10、I11、I15、L1–L3。" + COMMON_MON +
          "不做：異常期間與去重（批次 2）、監控程序（批次 3）、通知。"),
   behavior=("在自己的暫存工作區與 UI（自己的 port、資料夾、瀏覽器分頁；開兩個分頁）重現：甲認領、乙關案，兩人都查得到歷程；兩個分頁同時關同一件，後者看到黃框而不是覆蓋；"
             "關案後重開，歷程完整；兩個程序同時各寫 68 件，68 件都在；舊格式 incidents.json 照讀；CSV 用 Excel 開不亂碼且有關案人欄。")),
 "m2": dict(batch="P1-M2-異常期間與去重", design=MON + "（§7.1–§7.4、§13 批次 2、§14 批次 2）",
   scope=("監控設計批次 2（P1-2）：deploy/episodes.py（incident_episodes 純函式）；IncidentStore.upsert_episode（時間重疊、after_close 基準、line_alive、時區統一）；"
          "異常證據頁 _run 改用它開案（本批仍由頁面觸發）；7 段持續異常＝7 件；換模型或重播同一段資料不重開舊案，新證據併入時更新嚴重度與主因；alarm_episodes docstring。"
          "驗收：I1、I2、I3（改寫）、I3b、I4（static 重播部分）、I5、I13、I17（混合時區）、I18（刪除競態）。" + COMMON_MON + "不做：監控程序（批次 3）。"),
   behavior="在暫存 UI 重現：同一條線異常證據頁重開／重整多次、換模型後重看，待辦數不變；7 段持續異常就是 7 件；已關的案只有在關案後的新資料仍異常才提醒重開。"),
 "m3": dict(batch="P1-M3-自動監控入口static與workspace", design=MON + "（§6.1–§6.4、§6.6–§6.8、§9.1、§10、§13 批次 3、§14 批次 3）",
   scope=("監控設計批次 3（P1-1 前半、D6）：deploy/monitor.py（run-once／loop／status、單一實例鎖、run 紀錄、exit code、epoch、static 與 workspace 模式、sync、預算、log）；監控表；"
          "首頁監控列與停擺判定；_run 停止開案＋立即檢查；monitor_interval_minutes 判斷規則；備份互斥；套用確認框新句；手冊與 start_monitor.cmd 範本（放 repo 外、.gitignore）；"
          "Q-M2：第一次接手補評的舊資料照開待辦，每件標「補評歷史資料」，首頁提示一次；D6：資料管理套用的線開正式待辦（標離線回播・效能未驗證）、防重播重複開案；"
          "每線停機門檻依 §6.3.1 契約與主代理裁定（改門檻／換模型：新 epoch，但以新設定從游標往前 k−1 窗重算計數，與首頁 _current_window 一致；重算窗不開案；T26 斷言第二次輪詢第一窗的持續告警判定＝新設定整段重算結果）。"
          "批次 2 留下的事項（p0_context「監控批次 2 實作後」(a)–(e)）一併處理；每筆證據必須帶 data_until（已讀到的資料範圍），列為驗收。"
          "驗收：M7、M8、M13、M15–M19、M23、I4、I12、I14、I16、D1、D3、D4、T26、S1；手動：關掉網頁跑 run-once，待辦出現。" + COMMON_MON + "不做：stream 模式、檔案／API 來源（批次 5–7）。"),
   behavior="關掉網頁，在暫存工作區跑 python -m health_index.deploy.monitor run-once，待辦出現且與網頁時間線一致；首頁看得到監控最後執行時間；把監控停掉後首頁標停擺；改某線停機門檻後下一輪的燈號與首頁一致；套用工作區版本的線開出標「離線回播・效能未驗證」的待辦且重跑不重複。"),

 "m4": dict(batch="P1-M4-用自家檔案資料建第一個模型", design=MON + "（§3.3、§5、§13 批次 4、§14 批次 4）",
   scope=("監控設計批次 4（P1-7 檔案部分、D4）：ws- 資料集名稱解析（依環境變數自己找資料管理資料夾，不靠各程式先註冊）、deploy/workspace_datasets.py、registry exists()、"
          "training_problems（與資料管理「建立候選」同一套基準規則）、精靈第①關三種資料選擇（示範資料／資料管理的資料快照／API 拉歷史資料——API 選項本批只顯示、標『之後提供』或隱藏，由批次 7 實作）、"
          "第②關自家資料的確認（穩態、產品合格，填姓名與來源）、第④關說明、資料管理頁「用這份資料建第一個基準」按鈕、provenance／applicable_products、applicable_mask（非穩態不評分）、"
          "acceptance 在『時間有時區、Y 時間全空』時的 TypeError 根因修正、基準含無效值時白話擋下（指名儀表與原檔列號）、_score_current／storage.inspect 找不到資料快照時的訊息。"
          "停機門檻：精靈衝突時同一頁填這條線的門檻已在 P1-0 完成（使用者裁決 Q2 (a)），自家資料（常為每小時一筆）要能走通。"
          "自家資料沒有標準答案：驗收誠實呈現（偵測力未驗證、段外沒有已確認正常資料時寫『未量測』）；啟用規則本批維持嚴格（不能啟用），豁免在批次 4b。"
          "驗收：T-W1–T-W13；手動：用一份每小時一筆的 CSV 從資料管理匯入走到『待啟用』。" + COMMON_MON + "不做：效能未驗證啟用（4b）、資料來源綁定與自動監控（5、6）、API（7）。"),
   behavior="在暫存工作區與 UI：準備一份每小時一筆、含一段穩態與一段停機的 CSV（自己產生，例如由 tep 抽樣轉換時間軸），經資料管理匯入→按『用這份資料建第一個基準』→精靈走到『待啟用』；確認全程白話、停機門檻衝突能在同頁填、驗收卡誠實寫偵測力未驗證、示範資料的既有流程與結果不變。"),
 "m4b": dict(batch="P1-M4b-效能未驗證啟用", design=MON + "（§13 批次 4b、§15 Q-M1）",
   scope=("監控設計批次 4b（使用者裁決 Q-M1＝b）：activation_blockers 只對沒有標準答案（truth=none）的模型豁免『偵測力未驗證』這一條，其他關卡照擋（例如誤報有證據顯示超標）；"
          "啟用要勾『我了解這個模型抓偏移的能力沒有驗證過』並填姓名、理由；activation_mode 與稽核 activate_unverified；首頁、產線頁、每件待辦標『效能未驗證』；"
          "資料管理套用的線（離線回播）標示一致。驗收：T-W5b（四條）、D2b。" + COMMON_MON + "不做：資料來源綁定。"),
   behavior="在暫存 UI：用自家資料建的待啟用模型，沒勾確認或沒填姓名理由不能啟用；勾了並填寫後可啟用，首頁與產線頁標『效能未驗證』；示範資料（有標準答案）的啟用規則不變；誤報有證據超標的自家模型仍被擋。"),
 "m5": dict(batch="P1-M5-檔案資料來源與資料流", design=MON + "（§4.1–§4.4、§4.6、§4.7、§13 批次 5、§14 批次 5）",
   scope=("監控設計批次 5（P1-4 檔案部分）：deploy/ingest.py 檔案部分（SourceSpec、綁定、stream_id、每條資料流一個 SQLite、以時間對帳、更正紀錄、檔案滾動與變短、資料夾上限、(size, mtime)、原始讀取無列數上限）；"
          "st- 資料集解析；資料來源卡（收資料與評分分開顯示）；監控『只收資料』路徑（沒有現役模型的線＝灰色，不是綠燈）；備份含 streams/*.sqlite3；"
          "使用者裁決 Q-M3：自動監控／API 遇到沒宣告的文字（Bad Input、I/O Timeout 等）當無效值（該段無法判讀、下一段照常評分、醒目指出位置），手動匯入檔案維持擋下；每個參數可宣告文字型無效值代碼。"
          "驗收：T-I7–T-I14、T-I16–T-I24、M9、M10、M24、B1。" + COMMON_MON + "不做：stream 評分（6）、API（7）。"),
   behavior="在暫存工作區：建一個持續長大的 CSV（用腳本逐次附加列）與一個會出現新檔的資料夾，綁定到一條線；跑監控 run-once 多次，資料流正確累積；插一格 Bad Input，該段標無法判讀、下一段照常；把檔案截短或換掉，首頁明講而不是默默停住；沒有現役模型的線顯示灰色『只收資料』。"),
 "m6": dict(batch="P1-M6-自動監控stream模式與三處一致", design=MON + "（§6.3、§6.5、§9.1–§9.3、§13 批次 6、§14 批次 6）",
   scope=("監控設計批次 6：tail_segments（真實上一列、carry 跨 epoch 與資料流）、停機門檻衝突檢查（帶綁定契約的 sample_seconds）、contract_problems、斷路與退避、"
          "首頁／產線明細／異常證據讀同一份已存分數、st- 下鑽、監控停擺時燈號變灰『過期』、epoch 標記；"
          "主代理裁定：門檻／模型改變→新 epoch，以新設定從游標往前 k−1 窗重算計數（與 _current_window 一致），重算窗不開案；兩輪之間中斷 ≥ 門檻→新段第一窗計數 0。"
          "批次 5 延後到本批的：有現役模型（或套用版本）又綁了來源的線改用資料流評分（含 D2b：套用線綁來源時用工作區模型評新資料）；P1-4「該段無法判讀、下一段照常評分」要在產品上可見（M11）。每筆證據必須帶 data_until（stream＝游標＝已讀到的列）。驗收：M1–M6、M11、M12、M14、M20–M22、E1–E4、C1（三處一致）、T26（stream）。Q-M1＝b 已裁決，所以自家資料線可以經 4b 啟用後進入評分。" + COMMON_MON + "不做：API（7）。"),
   behavior="在暫存工作區：綁定持續長大的檔案資料流的線（自家資料、經 4b 啟用），關掉網頁讓監控跑多輪，待辦正確開出且與首頁、產線明細、異常證據三處一致；改該線停機門檻後下一輪燈號與首頁一致；停掉監控後燈號變灰過期。"),
 "m7": dict(batch="P1-M7-API資料來源", design=MON + "（§4.1、§4.5、§4.6、§13 批次 7、§14 批次 7）",
   scope=("監控設計批次 7：http_fetch（urllib）、最小 API 設定（第一版只支援寬表＋Basic/Bearer；使用者 Q-M4 規格待 IT 回覆，不臆測）、金鑰只放執行帳號的環境變數並在所有存檔文字逐字遮蔽、網址不准帶查詢字串中的金鑰、"
          "本機模擬服務（測試用）、pull_history→資料快照（精靈第①關第三選項、資料管理 API 分頁）、試抓、監控路徑 retries=0 與同來源斷路。"
          "驗收：T-I1–T-I6、M12（API）、M25、M26。" + COMMON_MON),
   behavior="在暫存工作區起一個本機模擬 API（自己的 port），從精靈第①關選 API 拉一段歷史資料建模到待啟用；綁定 API 來源讓監控 run-once 抓新資料並評分；讓模擬服務暫時失敗，確認記錄並重試、同來源的其他線本輪跳過、不當成沒有新資料；檢查任何存檔與畫面都沒有出現金鑰明文。"),
 "rA1": dict(batch="P1-6-A1-換線回來判定核心", design=REN + "（§10 批次 A1、§9 測試）",
   scope=("P1-6 批次 A1（純加法）：新檔 deploy/reentry.py（training_rows_ok、evidence_of 讀 acceptance['drift'] 的 single/scored 算單側 95% Clopper–Pearson 下限、min_windows_for_clean 與單調化、grade、verdict_text、watch）；"
          "score_timeline 加 acceptance 參數，輸出 reentries、reentry_evidence，並把判定寫進每個點；region 先保留；_capture_legacy 剔除 reentry* 欄位。"
          "使用者裁決：Q-R1 最少 2 段、少於 5 段橘字；Q-R2 停機後回來也算（用每線停機門檻）；Q-R7 保守措辭（≤5% 才寫『乾淨回來了』）。addendum 第 7 點：先實測確認 'drift' 鍵在各建模路徑都有、沒有產品欄的路徑可用，不成立就停下回報。"
          "驗收：T-R1、T-R1b、T-R3、T-R4、T-R4b、T-R5、T-R5b、T-R5s、T-R6（種子 1）、T-R6b、T-R6c、T-R7、T-R8a、T-R9–T-R13。不做：畫面（A2）、首頁（C1）、退場（D）、監控相關（A3、B、C2）。"),
   behavior="用 tep_tp（整段建模、每段 5 窗與 10 窗）、synthetic、steel、ccpp 在暫存目錄重跑 score_timeline：乾淨回歸與殘留各自判定正確、沒換過線的資料不出現回歸段、每段 5 窗時沒有任何一段寫『乾淨回來了』、每段 10 窗且驗收 10/10 時寫『乾淨回來了』；把真值遮罩換成全 False 後判定不變。"),
 "rA2": dict(batch="P1-6-A2-換線回來畫面與CSV", design=REN + "（§10 批次 A2、§8 畫面文字、§9 測試）",
   scope=("P1-6 批次 A2：移除 region；timeline_to_csv 讀 point.reentry_zh（segment、reentry 欄）；workbench.reentry_block（統計列、收合只限原因只有停機的時段不夠段）、reentry_marks、point_colors；"
          "fleet 產線明細與 demo_app 異常證據時間線標出回歸段與判定；修兩處同詞異義文字；tests/truth.py 的 truth_label(gt, frame, start, end) 取代測試裡 region 用法；更新 deploy_guide 與 data_model_lifecycle。"
          "驗收：T-R14–T-R18h（不含 T-R18b）。"),
   behavior="在暫存 UI 開 tep_tp 線的產線明細與異常證據：回歸段有標示與白話判定（含『根據幾個時段』、少於 5 段橘字、『沒看到持續偏移』的理由與三個假設）；拖動門檻滑桿後標示不消失；CSV 有 segment 與 reentry 欄；steel 類沒換線的資料不出現回歸段。"),
 "rC1": dict(batch="P1-6-C1-首頁換線回來觀察中", design=REN + "（§10 批次 C1、§5.2、§9 T-R23a）",
   scope=("P1-6 批次 C1（靜態線）：_score_current 加 _reentry_watch_safe（自己處理例外，出錯時燈號不變）、assets_overview 把 reentry_watch 帶到首頁；首頁顯示『換線回來觀察中』（含只因停機的句型）並寫明『燈號仍是換線前的結果』。驗收：T-R23a（含丟例外時燈號逐位不變）。"),
   behavior="在暫存 UI：tep_tp 線資料最後落在剛換回 A 的段時首頁出現『換線回來觀察中』，燈號與加入前逐位相同；製造 watch 例外時首頁燈號不變。"),
 "rD": dict(batch="P1-6-D-舊畫面8050退場", design=REN + "（§7、§10 批次 D）",
   scope=("P1-6 批次 D（使用者裁決 D7、Q-R4、Q-R6）：刪 frontend/app.py 與 tests/test_frontend.py；改 frontend/__init__.py 的 docstring；api/schemas.py 的 is_reentry／reentry_campaigns 標『舊規則、僅示範』；"
          ":8000 示範服務保留並在文件寫明『讀不到產線、模型、工作區，只是示範用』；依 §7.3 改文件（startup_manual 改短的轉址頁、deploy_guide、functional_design、guides/README、data_model_lifecycle 與操作手冊寫 Q-R7 白話說明）並重產 docs/index.html；"
          "T-R27（tests/test_timeline_layers.py：子分數三層與 L2 鑑別、SPE 上限接對）補上舊測試仍成立的意圖；commit 訊息附 §7.4 逐條去向表。驗收：T-R25、T-R26、T-R27。"),
   behavior="確認 :8050 舊畫面已移除、:8000 示範服務仍可啟動且文件寫明僅示範；docs/index.html 為最新；新版產線頁含舊畫面值得保留的白話說明；grep 全 repo 沒有指向已刪檔案的引用。"),
 "uF0": dict(batch="P1-UI-F0-資料流待辦證據修正", design=UIF + "（§9 F0、§8.1）",
   scope=("畫面流程定稿批次 F0：demo_app._event_evidence_view 的資料流（stream）待辦，改讀待辦已存的欄位與資料流本身的資料（workspace_datasets.stream_rows／st- 名稱），"
          "不再用登錄資料集重算——目前會拿錯資料下鑽（設計者讀碼發現，NOT VERIFIED，先寫測試重現）。驗收：T-I4（先紅後綠）。" + COMMON_UI),
   behavior="在暫存工作區做一條綁檔案資料流、已啟用的線，讓自動監控開出待辦；按待辦卡片「查看異常證據」，確認顯示的儀表、數值與資料流那幾列一致，而不是登錄資料集同列號的資料。"),
 "uG2": dict(batch="P1-UI-G2-畫面殘留", design=UIF + "（§5 V1–V3、V6–V11、V16；§9 G2；§8.3）",
   scope=("畫面流程定稿批次 G2：§5 列出的 P0／P1 畫面殘留 V1–V3、V6–V11、V16（逐項照定稿；例如回退到內容相同的快照仍新增版本號、圖表座標軸缺測試、事件卡時間等，以定稿為準）。"
          "測試編號用 T-V（避免與 P1-6 的 T-R 撞名）。驗收：T-V1–T-V6、T-V8、T-V11–T-V14、T-V16。" + COMMON_UI),
   behavior="在暫存 UI 逐項重現 §5 各殘留項修正前的情境並確認修正後正確（前景分頁不可得時照實寫 NOT VERIFIED）。"),
 "uG3": dict(batch="P1-UI-G3-首頁排序與不留空殼", design=UIF + "（§4、§9 G3、§8.4）",
   scope=("畫面流程定稿批次 G3：§4.1 首頁、產線卡、「下一條需要確認」共用 wb.line_priority(asset) 依嚴重度與未結件數排序；§4.2 建模失敗收回新建的產線（不留空殼），盤點所有會建產線的路徑。"
          "驗收：T-H1–H3、T-E1–E10。依賴 P1-6 C1 與 UI-G1（已完成）。" + COMMON_UI),
   behavior="在暫存 UI：多條不同狀態（告警、待確認、無法判斷、健康、待建模）與不同未結件數的線，首頁與產線卡順序一致且符合規則；在精靈建新線時讓建模失敗（例如選段太短），確認沒有留下空殼產線、畫面說明原因。"),
 "uG1": dict(batch="P1-UI-G1-全站共用元件", design=UIF + "（§1.1–§1.4、§9 G1、§8.2）",
   scope=("畫面流程定稿批次 G1：§1.1 計算中與鎖定規則（只有使用者按的動作鎖頁；導覽觸發的計算只在自己區塊轉圈；長計算只鎖自己的工具；不含 _run 的改動）；"
          "§1.2 目前使用者（使用者裁決 Q1：頁首填一次、自動帶入各處、只存在這個瀏覽器分頁、30 分鐘沒有操作連同帶入的欄位一起清除、兩個精靈清空 callback 改帶入目前使用者；"
          "姓名來源集中在一處，日後 11 月改接 Windows AD 時只換這一處）；§1.3 危險動作（以實際寫入的按鈕 id 定義，紅色、最後按鈕寫明「以 某某 的名義…」，導覽按鈕不得是紅色）；"
          "§1.4 做完一步自動捲到結果（沿用 event-focus 做法）。驗收：§8.2 的測試。" + COMMON_UI),
   behavior="在暫存 UI（前景分頁不可得時照實寫 NOT VERIFIED）：頁首填姓名後到各表單自動帶入；模擬 30 分鐘無操作後姓名與帶入欄位清空；刪除產線等危險按鈕為紅色並寫明名義；長計算期間只有該工具被鎖、導覽仍可用；做完一步畫面捲到結果。"),
 "rA3": dict(batch="P1-6-A3-換線回來待辦欄", design=REN + "（§5.1、§10 批次 A3、§9 T-R18b）",
   scope=("P1-6 批次 A3：workbench.reentry_block 加 incidents／monitor_status 參數與「待辦」欄；residual／drift_later 的段取 episode_note 選中的同一個期間（該段第一個持續異常期間 [start_ts, last_seen_ts]），"
          "在 incidents 裡找同一條線（policy.same_line）、kind=process、資料期間有交集——與 IncidentStore.upsert_episode 的候選條件同一個判斷（若監控批次已有獨立函式就直接用，否則抽成 events.episode_overlaps，行為不變、監控 I1–I5 照綠）；對到多件取最早一件。"
          "顯示：找到寫「待辦 #編號（狀態）」，已結案或 signal=cleared 寫已結案／已解除；找不到寫「尚未開待辦（自動監控上次執行：…）」或「（自動監控還沒有執行過）」，storage 擋寫時沿用監控線狀態的白話原因；絕不寫「已開待辦」除非真的查到。"
          "呼叫端（demo_app 產線頁、證據頁）傳入這條線的待辦與 monitor.status。新加的時間一律依 shown_time 規則（有時區換成台灣時間並標明、沒有時區照原樣並標「資料未標時區」）；"
          "順帶把 P1-6 A2 換線回來區塊與 CSV 的回來時間、判定裡的時間改用同一規則（docs/handoff/post_p2_plan.md 列的待補：自家資料線目前差 8 小時；先寫會紅的測試）。"
          "驗收：T-R18b（含同段第 1 窗與第 20 窗各一件、第 20 窗那件已結案時顯示第 1 件的狀態）＋A2 時間時區測試。" + COMMON_UI),
   behavior="在暫存工作區：一條自家資料線換線回來後殘留偏移、自動監控開過待辦，確認產線頁換線回來區塊的待辦欄顯示正確編號與狀態；監控從未執行的線寫「自動監控還沒有執行過」；時間與同頁其他時間同一時區寫法（台灣時間）。"),
 "uL1": dict(batch="P1-UI-L1-合併產線頁", design=UIF + "（§2.1–§2.5、§2.8、§8.5、§8.11、§9 L1）",
   scope=("畫面流程定稿批次 L1：產線明細與異常證據合併成一頁——line_detail_data(with_timeline=False)、demo.assets_overview(only=pid)、四種線（靜態、即時、套用、套用＋來源）在合併頁的畫法（bound_panel 只一次、全樹 id 不重複）、"
          "_run_view 包裝與 run-key（進線與切分頁不鎖整頁、切回不重算）、移除 scr-results 與 _open_model、導覽只在 bundle 變了才寫、_detail 防過期、_fleet_tick 與簽名（60 秒刷新不再整塊消失）、"
          "「下一條需要確認」按鈕（直接用 UI-G3 已有的 wb.line_priority）、精靈預覽標版本、圖軸時區、完整版 reentry_block（含 P1-6 A3 的待辦欄）、頁名字串與手冊（§2.8 被移除的頁面與按鈕逐條改字串，commit 訊息附清單）。"
          "§8.11 列的既有測試調整逐條寫 WHY；_run 本體與回傳不變。驗收：T-U10–U13、T-U16–U21、T-V7。" + COMMON_UI),
   behavior="在暫存 UI：四種線各開一次合併產線頁，確認只算一次、不鎖整頁、切分頁再切回不重算、60 秒刷新不閃、全頁沒有重複 id；「下一條需要確認」依首頁順序跳；手冊與畫面不再指向已移除的頁面與按鈕。"),
 "uL2": dict(batch="P1-UI-L2-網址與分頁", design=UIF + "（§2.6、§8.6、§9 L2）",
   scope=("畫面流程定稿批次 L2：dcc.Location、_sync_url（唯一寫 url.search 的 callback）、page_state／url_search／parse_search、line_tabs／_line_tabs、line-asset、_shell_state 側欄、_events_for_line 的 tab 與 inc: 來源；"
          "每次導覽歷史剛好多 1 筆、不出現中間狀態，上一頁依序回到前一個畫面；壞網址不拋例外。驗收：T-U1、T-U3–U9、T-U22（T-U3 對所有導覽 callback 參數化）。" + COMMON_UI),
   behavior="在暫存 UI：從首頁進 A 線、再進 B 線、開待辦分頁，按瀏覽器上一頁依序回到 B、A、首頁且畫面上的線與網址一致；直接貼 ?line=P&tab=events 開得到；亂打網址不報錯。"),
 "uL3": dict(batch="P1-UI-L3-從待辦到參數", design=UIF + "（§3、§5 V4／V5、§8.7、§9 L3）",
   scope=("畫面流程定稿批次 L3（P1-8）：從待辦一步到參數——資料層描述數字（偏高偏低、偏多少、單一參數趨勢、單位），畫面依 §3.2–§3.4；套用線也要做到；V4、V5。"
          "資料格式是加法變更（舊待辦檔照讀），紅隊必審。隱性偏移（每個參數都在範圍內、只有關係改變）時文字寫「關係改變」、圖上註記「曲線在範圍內」——偵測停了這條測試也要紅。"
          "驗收：T-I1–I13、T-I2b（T1 路徑切換與點擊計數照實記錄）。" + COMMON_UI),
   behavior="在暫存工作區：開一件待辦→一步看到主因參數的趨勢與偏高偏低；做一個每變數都在範圍內的隱性偏移，確認畫面寫「關係改變」而不是「超出範圍」；舊待辦檔照常顯示。"),
 "uL4": dict(batch="P1-UI-L4-版本時間軸", design=UIF + "（§2.7、§8.8、§9 L4）",
   scope=("畫面流程定稿批次 L4：版本時間軸（模型版本 v 與工作區版本 rN 同一條，用語「工作區版本 rN」）與步驟條（按鈕帶這條線過去；沒有次數欄；讀不到紀錄時不寫「沒做過」）。另外：UI-L3 套用線的主因卡指路暫寫「資料管理 → 驗證與使用版本」，本批完成後改指「模型與版本」分頁；版本頁的「← 監控設定」按鈕（btn-hist-home，L2 過渡期）本批拿掉。驗收：T-U14、T-U15。" + COMMON_UI),
   behavior="在暫存工作區：一條線有兩個模型版本與一次工作區套用，確認時間軸順序、目前使用的標示正確；步驟條按鈕帶到正確的線；紀錄讀不到時不寫「沒做過」。"),
 "uG4": dict(batch="P1-UI-G4-重選與下一步", design=UIF + "（§6 B5-3、B5-4、B5-5、§7、§8.9、§9 G4）",
   scope=("畫面流程定稿批次 G4：B5-3 重讀欄位時保留與新欄位的交集、表頭完全相同時帶入已存資料版本的欄位角色／參數／單位／無效值代碼（橘字提醒、仍要勾核對）；B5-4；B5-5 結果訊息內放「下一步」按鈕。"
          "B5-5 的前提「驗證模式的逐段下鑽能顯示檢查報告的參數排行」NOT VERIFIED：先查，不成立就停下回報（needs_user_decision），不自行擴大範圍。驗收：T-W1–W4。" + COMMON_UI),
   behavior="在暫存工作區走 T4（舊模型檢查新 CSV）與 T5（基準更新→啟用→回退）：同表頭新檔不必重選欄位與單位；每個結果都有下一步按鈕、按了帶到正確畫面並捲到結果。"),
 "rB": dict(batch="P1-6-B-監控寫入換線回來原因與待辦加註", design=REN + "（§4.6、§5.3、§5.4、§10 批次 B）",
   scope=("P1-6 批次 B：monitor.tail_segments 的 between／seen_products 累加器與 segment_causes（含當時門檻）；static 轉存補原因；line_view.reentries／reentry_evidence（依 epoch 模型）；"
          "Incident.reentry 只在 upsert_episode 回傳 created 時寫一次（merged／unchanged 不改、不影響冪等與去重鍵）；drift_later 且起點在第 5 個可判讀時段之後不加註；換線前已有持續異常時改寫 §5.4 的句型。"
          "靜態與資料流共用 boundary_causes。資料格式加法變更（舊待辦照讀）。驗收：T-R19、T-R19b、T-R19c、T-R20、T-R3m、T-R21、T-R22。" + COMMON_MON),
   behavior="在暫存工作區：一條資料流線換線回來殘留偏移，資料分次長大跑自動監控，確認產線頁換線回來判定與一次評分逐段相同；開出的待辦卡片有換線回來加註，之後再跑不重寫；舊待辦照常顯示。"),
 "rC2": dict(batch="P1-6-C2-首頁換線回來觀察中-資料流線", design=REN + "（§5.2、§10 批次 C2、T-R23b）",
   scope=("P1-6 批次 C2：monitor.status 的線狀態給資料流線同樣的 reentry_watch（carry 的目前段起點、原因、本段已評窗數），首頁顯示同 C1 的「換線回來觀察中」；資料流線燈號照監控定稿 M22 讀已存分數、不呼叫 _score_current，燈號逐位不變。"
          "時間依 shown_time 規則。驗收：T-R23b。" + COMMON_MON),
   behavior="在暫存工作區：資料流線剛換回 A、還沒有完整時段時首頁出現觀察提示，燈號與加入前逐位相同；有 2 個完整時段後提示消失。"),
 "uG5a": dict(batch="P1-UI-G5a-用語白話", design=UIF + "（§1.5、§8.9、§9 G5a）",
   scope=("畫面流程定稿批次 G5a：英文與研究用語換白話、正常基準的多種叫法統一；單一來源 wb.TERMS 與 wb.BANNED_VISIBLE、監控設定頁最下方的用語對照收合區（pg-glossary，掃描排除）、手冊詞彙表同步。"
          "動工前先盤點被程式比對與已寫進存檔的中文字串（§1.5 列的 startswith／==／in 比對、待辦證據 label、稽核理由、歷程），這些不改字面；要改畫面說法的先改成鍵值判斷並補變異測試。禁止詞不收單一字母，每條禁止詞都要有變異測試（加回要紅、xmeas16／Y型閥／m³/h 不能紅）。"
          "批次工具（batch_wizard、batch_onboarding、batch_analysis）的字串留給 P2，掃描測試明列排除。順帶把首頁「處理事件 (n)」改成「處理待辦 (n)」（UI-G3 留下）。驗收：T-G1–G3、T-G5、T-G6。" + COMMON_UI),
   behavior="在暫存 UI 走首頁、產線頁、待辦、資料管理、建模精靈，確認畫面沒有 SPE、T²、golden、campaign 等研究用語；用語對照區找得到每個舊叫法；舊待辦紀錄原文照常顯示。"),
 "uG5b": dict(batch="P1-UI-G5b-用語中文統一", design=UIF + "（§1.5、§9 G5b）",
   scope=("畫面流程定稿批次 G5b（使用者裁決 Q3：監控對象一律叫「產線」）：畫面文字的「製程」改「產線」、待辦／時段／上一步等中文說法統一；同 G5a，被程式比對或已寫進存檔的字串不改字面。驗收：T-G4。" + COMMON_UI),
   behavior="在暫存 UI 走過所有頁面，確認監控對象一律叫「產線」，沒有「製程」「製程監控」殘留（被比對與已存紀錄除外，且有列出）。"),
 "fix17a": dict(batch="P1-補測試與小修", design=r"D:\奇美\PIMS資料分析\docs\handoff\post_p2_plan.md（「P1 留下、尚未排批的小問題」一節）",
   scope=("P1 留下的待補測試與小修（docs/handoff/post_p2_plan.md 該節逐條）：P1-6 A2 證據頁與 CSV 是否傳入驗收紀錄、wb.reentry_model_flags、資料流證據頁「沒有判定資料」區塊、UI-G1「試抓不重試」說法、UI-G2 T-V8 開案時間與 _same_evidence 舊紀錄防護——這些程式目前正確，補的測試要確認拿掉功能時會紅（變異測試）。"
          "已確認的錯誤：demo_app._build 在「監控參數至少需選 2 個」提早返回時只回 4 個值、callback 有 5 個輸出（先寫會紅的測試）；頁首沒填目前使用者時，沒存檔與模型檔已存在兩個失敗出口也要提示「寫成未具名」。" + COMMON_UI),
   behavior="在暫存 UI：建模精靈只勾 1 個參數按「建立模型」，畫面顯示「監控參數至少需選 2 個」而不是報錯；頁首沒填姓名時建模失敗的三個出口都有未具名提示。"),
 "p391": dict(batch="P3-9-1-小修與舊程式清理", design=r"D:\奇美\PIMS資料分析\docs\handoff\designs\p3\P3-9_code_hygiene.md（P3-9-1；§4.1、§12 紅隊處理表）",
   scope=("P3-9-1（使用者 2026-10-14：P3 16 題照建議；提前到 UI-G5a 前）：照設計做——文件索引工具改讀手寫的 devlog 彙總標題、輸出 LF、內容沒變不重寫；pyproject 設 pytest testpaths；示範 API 讀 TEP 改用專案資料夾的 data/tep（找不到專案資料夾維持舊行為）；"
          "刪除沒有呼叫端的舊頁首、_mini_btn、demo_app._asset_card 等死碼與 workbench.css 的 #scr-results 死選擇器（通知模組留給 P3-3，不刪）。驗收與測試編號見設計。畫面不得有任何差別。" + COMMON_UI),
   behavior="從別的資料夾啟動示範 API 仍讀得到 TEP；重跑文件索引工具不改動手寫的 docs/devlog/README.md；在暫存 UI 走首頁、產線頁、設定頁，畫面與修改前相同。"),
 "p37a": dict(batch="P3-7-a-拿掉化驗值重複計算", design=r"D:\奇美\PIMS資料分析\docs\handoff\designs\p3\P3-7_compute_cache.md（P3-7-a）",
   scope=("P3-7-a（使用者 P3-7-Q2 (a)：提前到 UI-W 前）：只動 sources.py 的 y_arrivals_until／y_values_asof，化驗值可見性改整批比較；測試 T-CC1；結果必須與修改前逐位元相同（鋼廠同步可得與晚到 60／240 分鐘三種情況都比對）。偵測器數學不動。" + COMMON_UI),
   behavior="在暫存複本量鋼廠示範線完整趨勢的耗時（修改前後各 3 次），並比對兩版輸出（時間線各點與 CSV）逐位元相同。"),
 "uG4b": dict(batch="P1-UI-G4b-檢查報告看單一時段的參數排行", design=r"D:\奇美\PIMS資料分析\docs\handoff\designs\p1\uiflow_G4b_design.md（已經 2 位獨立紅隊並修訂；§12 處理表；探針在 docs/handoff/designs/p1/uiflow_probes/g4b/）",
   scope=("13a UI-G4b（使用者 2026-10-14 裁決 G4-1 選 B）：照設計修訂稿施工——deploy/data_workspace.py 新增 DataWorkspace.report_window、match_rows（用每段的 source_rows 對到 ws- 資料集，起點唯一且逐筆相同才算對上）；"
          "frontend/data_workspace.py 的 report_view 與版面、純函式與 callback（window_choices、pick_window、show_window）；fleet.variable_trend_figure 加 picked；workbench.instrument_card 加 tag_hint、op report_window 與計算中提示、捲動名單加 dm-window-body。"
          "只有觸發的時段才算參數排行（沒觸發或無法判讀只寫判定）；同分時不顯示主因卡與趨勢圖；判定照報告存的、不重算。驗收：T-PR1～T-PR6（新檔 tests/test_report_window_g4b.py）與 test_ui_common_g1 兩處期望；設計列的變異。" + COMMON_UI),
   behavior="在暫存工作區走 T4：匯入新 CSV、用原模型檢查，在檢查報告點一個觸發的時段（點圖或下拉），確認顯示時段、原檔列號、主因卡、參數趨勢與一起偏的參數；點沒觸發的時段只寫判定、不寫「關係改變」；換報告後點舊圖不帶錯時段。"),
}
key, base, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
A = dict(B[key]); A.update(base_commit=base, baseline_tests=n, port_code=8240 + 2 * list(B).index(key), port_behavior=8241 + 2 * list(B).index(key))
SPECS = {'uL2': 'P1-UI-L2.md', 'rB': 'P1-6-B.md', 'uG4': 'P1-UI-G4.md', 'fix17a': 'P1-17a.md'}
if key in SPECS:
    A['spec'] = 'D:\\奇美\\PIMS資料分析\\docs\\handoff\\specs\\' + SPECS[key]
s = open(SP + r"\p0\batch_workflow.js", encoding='utf-8').read()
s = s.replace("const A = args", "const A = " + json.dumps(A, ensure_ascii=False)).replace("name: 'p0-batch-implement'", f"name: 'p1-batch-{key}'")
open(SP + rf"\p1\batch_{key}.js", 'w', encoding='utf-8', newline='\n').write(s)
print('ok', key)
