# P1-9 全站共用規則與 P0／P1 畫面殘留 — 設計者 B 初稿

- 對象：repo `D:\奇美\PIMS資料分析`，分支 `fix/p0-2026-10`，HEAD `f0d2ddf`（只讀，未改任何檔）。
- 範圍：報告 §4.3「全站共用規則」＋ §6 P1-9；P0／P1 devlog 記下、屬於畫面的小問題。
- 不在範圍（另有負責者，見 §0.3）：P1-5 以產線為中心的頁面與網址、合併明細與證據、版本排成一條時間軸；P1-8 從待辦一步查到哪支儀表；P1-6 換線回來判定（另一位代理正在實作）；P2 批次工具與績效數字。
- 審核界線（CLAUDE.md 審核獨立性）：本文是設計者自己的推理，**不是終局**。實作前請主代理派 ≥2 視角獨立紅隊（建議：現場操作／簡單性與既有設計契合），重推、不信任本文結論。

---

## 0. 白話摘要（給使用者）

這一批不改任何判斷數學，只把「畫面怎麼講、怎麼按」統一起來：

1. **一張用語表**：畫面上不再出現 golden、campaign、SPE、T²、G1／G2／G3、conformal、Holm 這類英文或研究用語，一律換成白話（例如 golden → 「正常基準段」）。工程師要的對照表放在「監控設定」頁最下方收合的「用語對照」。監控對象統一叫「產線」（製程參數仍叫製程參數），需要處理的工作統一叫「待辦」。
2. **姓名只填一次**：頁首多一個「目前使用者」欄。之後各處要填姓名的欄位都自動帶入，還是可以改；稽核紀錄照實記下表單送出時的名字。理由欄永遠不帶入。
3. **同一種「計算中」**：所有要等的計算（含原本沒鎖的「比較兩段時間」約 6 分鐘、自動挑段、讀 Excel、從 API 抓資料）都用同一個整頁鎖定，提示寫出「正在做什麼、已等幾秒、通常要多久」，算的時候不能重複按。
4. **做完自動捲到結果**：按了按鈕、結果出現在畫面外時，畫面自動捲過去（結果本來就看得到就不動）。
5. **危險動作紅色並再確認一次**：移除產線、回退、啟用為現役、清除設定、資料來源重新開始收。第一下只展開紅框說明後果，第二下才真的執行；要姓名（已帶入）。
6. **首頁排序**：先看燈號，再看未結待辦的最高嚴重度與件數。「綠燈但有 3 件嚴重待辦」的線不會再排到第 18 名。
7. **建模失敗不留空殼產線**：用精靈新增產線時，如果最後沒有存成任何模型版本，系統把這次剛建的產線收回（不是真刪除，留在「已移除」紀錄並寫明原因），首頁不會多一條「待建模」的空線。
8. **P0／P1 留下的畫面小問題**：回退到內容完全相同的版本不再多一個版本號（直接擋下並說明）；4 張圖的時間軸補測試；待辦卡片「開案時間」等幾處仍印原始 UTC 字串，改成台灣時間或標「資料未標時區」；其他幾個小問題逐項列在 §6。

做完後的 8 個任務重走：本批負責的重選與死路歸零；仍剩下的那幾處屬於 P1-5／P1-8（另一位設計者）與 P2 批次工具，§8 逐項列出負責人，不宣稱「全部歸零」。

### 0.1 需要使用者決定的事（建議值見各節）

| 編號 | 要決定什麼 | 建議 | 理由 |
|---|---|---|---|
| Q-B1 | 監控對象統一叫「產線」還是「製程」 | **產線**（「製程參數」保留） | 北極星是「多產線健康儀表板」；P1-6、P1-5 都以「產線頁」為單位；操作手冊已把兩者列為同義詞，只是畫面混用 |
| Q-B2 | 「目前使用者」記在哪裡 | **只記在這個瀏覽器分頁**（關掉分頁就清空） | 控制室共用電腦交班時，若記在整台瀏覽器，下一位的動作可能被記成上一位的名字。頁首與每個確認框都顯示「以 王小明 的名義操作」提醒。若現場是一人一台，可改成記在整台瀏覽器（與現在「啟用人」預填相同） |
| Q-B3 | 綠燈但有未結嚴重待辦的線，要不要排在「無法判斷」的線前面 | **不要**：無法判斷（監控失效）排第 2，綠燈有待辦排第 4 | 無法判斷＝不知道好壞，比「已經有人在追的待辦」更需要先看；但同組內一律依待辦嚴重度與件數 |
| Q-B4 | 建模失敗自動收回的產線，要不要出現在「已移除的產線」清單 | **要**，但另列一行「建模沒完成、自動收回 N 條」並收合 | 稽核可追；不讓它跟人工移除的線混在一起 |
| Q-B5 | 「啟用為現役」用紅色是否太嚇人 | **照使用者原意用紅色＋再確認** | 使用者把「啟用」列為危險動作；登錄版本目前沒有一鍵改回，確實不可輕按 |

### 0.2 與前案衝突（Rule 7，擇一說明）

- **停機門檻設計 T27「輸入框不預填」 vs 本批「姓名帶入」**：T27 要防的是「上一次精靈填的姓名與理由被寫進另一條線的稽核」。帶入「目前使用者」不是沿用上一次的殘值，而是現在操作的人。→ 擇「姓名帶入目前使用者、門檻值與理由仍每次清空」，T27 的期望改成「進精靈時修改人＝目前使用者（沒填就空白），門檻值與理由清空」，測試註明此裁定。**需主代理或使用者確認**後才改測試。
- **3c 的「啟用人預填（activate-actor-last，記在整台瀏覽器）」 vs Q-B2**：合併成同一個「目前使用者」，記法依 Q-B2；`activate-actor-last` 退場（啟用成功時不再另寫）。

### 0.3 與另外兩位的分工與接點

- **P1-6（另一位代理，實作中）**：會改 `demo.score_timeline`、`demo._score_current`、`demo.assets_overview`、`fleet.realtime_figure`、`fleet._realtime_view`、`demo_app._timeline_fig`、`demo_app._run`、`demo_app._LEGEND`、新增 `workbench.reentry_block`／`point_colors`／`reentry_marks`，並刪 `_REGION_COLOR`、`_REGION_ZH`（「黃金基準」「乾淨回歸」等標籤隨之消失）。本設計凡碰到這些函式的批次（B4 用語、B3 圖軸、B2 首頁排序）都**排在 P1-6 的 A2／C1 之後**，以函式名定位、只改本文寫明的那幾行。
- **設計者 A（推定負責 P1-5／P1-8；A 的設計目前尚未出現在 `uiflow\A\`）**：本文的共用元件（危險確認、姓名帶入、計算中、自動捲動、排序鍵）都做成 `frontend/workbench.py` 的函式，A 的產線頁直接呼叫；本文**不做**網址路由、頁面合併、版本時間軸、儀表下鑽。§7「重選與死路」中涉及資料管理流程的帶入（B5）可能與 A 的「模型與版本」分頁重疊，列為 B5 並建議等 A 定稿再決定由誰做。

---

## 1. 用語表（全站一張）

### 1.1 做法

- 單一來源：`frontend/workbench.py` 新增常數 `TERMS`（tuple 清單：`(工程代號或舊叫法, 畫面白話, 一句說明)`）與 `BANNED_VISIBLE`（畫面禁止出現的寫法，正規式，含英文字邊界，避免 `SPEC` 被 `SPE` 誤判）。
- 對照表給工程師：`wb.glossary_panel()` 依 `TERMS` 產生收合區「用語對照（給工程師）」，放在 `demo_app._settings_view()` 最下方（id `pg-glossary`，掃描測試排除這一塊）；`docs/operator_manual.html` 的 `<dl class="glossary">` 改成同一份內容（手冊是靜態檔，改文字即可）。
- 工程師視圖（`role-sel`＝工程師指標）照樣用白話名稱，只是多顯示數字；不在畫面上用「白話（SPE）」這種夾英文的寫法（使用者偏好）。要對代號的工程師看對照表。
- 匯出 CSV 的欄名、JSON 下載內容、資料本身的欄位名（例如 xmeas16）**不在本批範圍**（CSV 屬 P2-5；位號對照屬 P1-8）。
- 保留不換的英文：CSV、Excel、XLSX、API、UTC（時區寫法，使用者裁決 Q6 指定「UTC+08:00」）、PI／DCS、Basic／Bearer（API 設定欄，使用者裁決 Q-M4 用語）。已由使用者或主代理定案的中文用語（現役、啟用為現役（效能未驗證）、離線回播、單次超標、持續告警、待確認、加強檢查、正常基準段）不動。

### 1.2 逐詞對照與要換的畫面

「畫面」欄寫檔案與函式（行號以 HEAD f0d2ddf 為準，實作時以函式名定位）。

| # | 工程代號／舊叫法 | 畫面一律寫 | 要換的畫面（檔案 · 函式） |
|---|---|---|---|
| 1 | golden、golden 段、黃金基準、黃金段、健康樣板、合格基準、訓練候選段、建議基準段 | **正常基準段**（批次：**正常基準批次**） | demo_app `_wizard_view`（②標題「健康樣板」、色帶說明「綠框＝已選 golden」）、`_golden_preview`（讀數「共 N 筆作為 golden」「已建議訓練候選段」）、`_on_dataset`（「建議基準段」）、`_enter_history` 附近重建提示「以新黃金段」、`_build`（技術細節「golden [a,b]」）、`_history_body`（版本表頭「golden」）、`_segview_view`／`_segview_run`；fleet `_model_info_view`（「golden {range}」）；batch_wizard `_bw_fit`、`_bw_panels` 文字；batch_onboarding「合格基準」 |
| 2 | campaign | **生產段**（同一產品連續生產的一段） | demo_app `_wizard_view`（勾選說明、色帶說明）、`_golden_preview`（「已勾選 N 段 campaign」）；data_workspace `layout`（「生產段／campaign 欄位」→「生產段欄位（選填）」）；candidate_workspace、api_sources 欄位標籤 |
| 3 | 窗、時間窗、視窗、資料窗、末窗、窗長 | **時段**、**最後一段資料**、**每段筆數** | demo_app `_detail`（「窗 [3060:3120]」→「第 3060～3120 筆這一段」）、`_event_evidence_view`（「資料窗」）、精靈第③關「評分窗長」；fleet `realtime_figure`（hover「窗 %{x}」、軸「時間窗（近＝右）」→「時段（越右越新）」）；workbench `overview`（「資料末窗」→「最後一段資料」）；replay_workspace `display`（「第 i 窗」→「第 i 段」） |
| 4 | FWER | **加強檢查** | 已大致換完；殘留以掃描測試為準（workbench 內 5 處多為註解，測試只看畫面文字） |
| 5 | SPE（L2 SPE） | **儀表關係偏離度** | demo_app `_timeline_fig`（hover）、`_detail`（工程師分支）、`_segview_view`（警語）；fleet `realtime_figure`（hover）；batch_wizard `score_figure`（線名「SPE/限」）、`_bw_detail` 表格、`_bw_fit` 警告卡 |
| 6 | T² | **操作點偏離度** | demo_app `_detail`；batch_wizard `score_figure`、`_bw_detail`（「X 參數範圍（T²/SPE）」→「製程參數是否在建模範圍內」） |
| 7 | GSI | **與正常資料的相似度** | demo_app `_timeline_fig`（hover）、`_detail` |
| 8 | 限（控制限） | **管制上限** | 同 5、6 |
| 9 | RBC 肇因排行 | **可能偏移的參數排行** | demo_app `_detail` |
| 10 | conformal 帶、校準帶、可信帶、±帶 | **品質預測可信範圍**（沒有校準時加「近似，寬度僅供參考」） | demo_app `_run`（品質圖線名）、`_detail`；workbench `quality_evidence` |
| 11 | Ŷ、Y、X、X→Y | **品質預測值**、**品質實測值（化驗值）**、**製程參數**、**製程參數與品質的關係** | demo_app `_run`（品質圖標題「L3 軟測量：Ŷ 預測 vs 實際 Y」、品質維度文字）、`_detail`、`_build`（「含軟測量 Ŷ」）；workbench `quality_evidence`、`window_guidance`（「X 未觸發」）；data_workspace `report_view`；batch_analysis、batch_wizard、batch_onboarding |
| 12 | 軟測量、軟量測、虛擬量測、L3 | **品質預測** | 同 11 |
| 13 | G1／G2／G3 | **品質實測值自己慢慢偏**／**品質與製程參數的關係改變**／**預測超出建模經驗範圍** | data_workspace `report_view`（「Y、Ŷ、G1／G2／G3 尚未評估」）；batch_wizard `_bw_panels` 結果卡標題「· G1」等、`_bw_detail`「G2 哪個參數推動 Ŷ」「G3 哪個參數推出域」 |
| 14 | 可信、可信度、適用域可信度、外推、離域、X* 離域、AD | **判讀可信度**（低＝資料超出建模經驗範圍，結果僅供參考）、**超出建模經驗範圍** | demo_app `_timeline_fig`（第二條線名）、`_detail`（「可信 0.0」「適用域可信度」）、`_run`（「Ŷ 外推（X 離建模域）」）；fleet `_alarm_history_view`（「可信 …」）；batch_wizard |
| 15 | Holm、Holm 顯著、Holm p、z、偏離 z、雜訊帶、σ | **多次比較校正後仍明顯**、**校正後的巧合機率**、**偏離幾倍正常波動**、**巧合範圍** | demo_app `_segview_view`、`_segview_run`（表頭「Holm p」實際顯示未校正值 → 表頭改「巧合機率（未校正）」並照實）；`_golden_fig` 軸「偏離度 (σ)」→「偏離度（幾倍正常波動）」 |
| 16 | wavelet／ssd／trim、drift 段、保邊際破相關 | **小波法（較慢，約 6 分鐘）**／**穩態偵測法**／**修剪法**、**已知偏移段**、**每支儀表單看都正常、但彼此關係變了** | demo_app `_segview_view`（方法選項與警語） |
| 17 | anchor、視窗起算 | **時段起算時間** | data_workspace（7 處標籤與說明）、candidate_workspace、replay_workspace `contract`、fleet |
| 18 | DQI | **資料品質檢查** | batch_wizard（8 處） |
| 19 | leverage、degraded、PLS、GPR、CV+ | **離建模範圍的距離**、**變化太少**、**線性模型（參數多且互相相關時）**、**非線性模型（參數少時）**、**交叉驗證可信範圍** | batch_wizard `_bw_fit`、`_bw_detail` |
| 20 | SHA256 | **檔案指紋** | replay_workspace `report_view`（artifact_text） |
| 21 | 稽核原始動作碼 create_process、build_model、activate_model、delete_process、restore_process、swap_model | **建立產線、建立模型版本、啟用為現役、移除產線、還原產線、更換模型** | demo_app `_history_body`（稽核表「動作」欄直接印代碼）——用 `wb.AUDIT_ACTION_ZH` 對照，查不到的照原樣並標「（系統代碼）」 |
| 22 | 指紋健康度 | **建模資料自我檢查健康度** | demo_app `_build` 技術細節 |
| 23 | 資料列索引、列 | **資料第幾筆** | demo_app `_golden_fig` 軸與 hover（→ TF-2（090d65e）：預覽圖橫軸改台灣時間刻度；hover 與讀數的列號仍寫「列」，和拉桿、讀數第一句 `[s:e]`、`baseline_span.rows` 同一套，卡值批等料第 2 步靠它） |
| 24 | 上一關、下一關 | **上一步、下一步** | demo_app `_wizard_view`、`_build`（「按『下一關』…」）、`legacy_next` 訊息 |
| 25 | 製程（指監控對象） | **產線**（Q-B1；「製程參數」不變） | workbench `NAV`、`TITLES`、`overview`、`settings_list`、`status_summary`、`event_list`；demo_app `_home_view`、`_settings_view`、`_events_view`（「顯示全部產線」「全部製程」混用）、`_events_for_line`（範圍文字「全部製程」）、`_np_create`、`_history_body`（「製程歷史」）、`_restore_proc` 按鈕；fleet `layout`（「製程明細」「← 全部製程」）、`detail_panel` |
| 26 | 事件、告警事件、案件（指工作項） | **待辦**；「告警」只指燈號訊號 | workbench `overview`（「處理事件 (n)」）、`event_list`（空清單文字）；demo_app `_events_view`（「匯出事件 CSV」）、`_history_body`（「服役期事件」→「這條線的待辦 N 件」） |
| 27 | 健康指標 (1=健康) | **健康度（1＝最健康）** | demo_app `_timeline_fig`、fleet `realtime_figure` 軸標題 |
| 28 | 工作區、工作區 rN | **資料管理版本 rN** | workbench `settings_list`、replay_workspace `current`、demo_app `_history_body`（與 A 的版本時間軸用語對齊後再定，見 §0.3） |
| 29 | re-entry、reentry、PASS、FPR、recall、p-hacking | （禁止詞，目前畫面已無；P1-6 也用中文）**換線回來的那一段**、**通過**、**誤報率**、**抓到率** | 只放進禁止詞清單防回歸 |

### 1.3 不換的地方與理由

- 程式內的變數名、資料鍵、docstring、註解：不改（只改畫面文字，Rule 3）。
- 圖的 `customdata` 結構、callback id：不改（P1-6 與下鑽依賴）。
- `frontend/app.py`（:8050 舊畫面）：P1-6 批次 D 退場，不處理。

---

## 2. 共用元件

全部放在 `frontend/workbench.py`（既有的「呈現用輔助函式」位置，Rule 11），外觀在 `frontend/assets/workbench.css`，行為腳本放 `frontend/assets/pg_autoscroll.js`（Dash 自動載入 assets，不需改啟動程式）。

### 2.1 目前使用者（姓名只輸入一次）

- **頁首欄位**：`wb.shell()` 的 `pg-topbar` 右側（「歷史資料／模擬」標籤左邊）加 `html.Label("目前使用者")` ＋ `dcc.Input(id="current-user", debounce=True, placeholder="姓名／工號")`；`demo_app.app.layout` 的 stores 加 `dcc.Store(id="current-user-store", storage_type="session")`（Q-B2）。一個 callback 雙向同步（輸入 → store；載入頁面時 store → 輸入）。
- **靜態表單帶入**（版面一開始就存在的欄位）：一個 callback `demo_app._prefill_actors`，Input `current-user-store.data`，State 各欄目前值，Output（`allow_duplicate=True`）：`event-actor`、`dm-actor`、`cw-actor`、`rv-v-actor`、`rv-actor`、`wiz-sg-actor`、`wiz-confirm-actor`、`wiz-api-by`、資料管理 API 表單的設定人欄（api_sources 內的姓名欄 id 實作時依原始碼確認）。
  - 規則（純函式 `wb.prefill_value(current, old_user, field_value)`）：欄位是空的，或欄位值等於「上一個目前使用者」（代表沒被人改過）→ 換成新的目前使用者；否則（有人刻意改過）不動。理由、說明、門檻值等**一律不帶入**。
- **動態表單帶入**（callback 產生的 pattern id 欄位）：產生它的函式多收一個 `actor` 參數，`value=actor`：
  - `workbench.activation_panel`／`demo_app._activation_panel`（現有 `last_actor` 參數改由 `current-user-store` 提供；`activate-actor-last` 的寫入退場，見 §0.2）。
  - `workbench` 的判斷規則區（`policy-actor`、`policy-line-actor`）、`demo_app._policy_panel` 傳入。
  - `data_sources._form`／`_rebase_box`（`src-actor`、`src-rebase-actor`），由 `data_sources.register` 內產生表單的 callback 加 State `current-user-store`。
  - §2.4 危險確認框內的姓名欄。
- **稽核照記**：所有寫入仍讀**表單送出當下**那一欄的值（使用者改過就記改過的名字），不直接讀 store——避免「畫面上寫李大華、紀錄卻是王小明」。
- **補上原本不記名的兩處**：`demo_app._build` 呼叫 `demo.create_process(..., by=…)` 與 `demo.build_model_for_process(..., by=…)` 時傳目前使用者（State `current-user-store`）；沒填仍可建模（待啟用版本，不是上線動作），紀錄寫「未具名」並在結果卡小字提醒「頁首沒有填目前使用者，紀錄寫成未具名」。`_np_create` 同樣傳 `by`。
- **修掉跨頁偷讀**：`_del_proc`、`_restore_proc` 不再 State `event-actor`（報告 U9-6），改讀各自確認框內的姓名欄（§2.4）。
- 精靈 T27：`wiz-proc` 改變時 `wiz-sg-actor`、`wiz-confirm-actor` 設成目前使用者（沒填就空白），`wiz-sg-value`、`wiz-sg-reason`、`wiz-confirm-note` 照舊清空（§0.2）。

### 2.2 計算中（同一個鎖定與進度）

- 既有機制保留：`wb.busy_controls(op)`＋`BUSY_OPERATIONS`＋`demo_app` 尾端的彙總 clientside callback（整頁 inert、頂端「計算中」）。
- **補進鎖定的長計算**（每個用自己的 op 名，避免一個短的解鎖另一個長的——沿用既有測試的規則）：

| op 名 | callback（檔案 · 函式） | 現況 | 實測耗時（出處） |
|---|---|---|---|
| `segview` | demo_app `_segview_run` | 只有局部轉圈，可重複送出 | 小波 351.6 秒、穩態 11.9 秒（p2_ux_critic U10） |
| `auto_golden` | demo_app `_auto_golden` | 沒鎖 | 14.7 秒（ux_issues T3） |
| `dataset_preview` | demo_app `_on_dataset` | 沒鎖 | 未量測（NOT VERIFIED；含讀自家資料版本） |
| `upload` | data_workspace `receive` | 只停用讀取鈕 | Excel 10 萬列 15–20 秒（報告 §3.2） |
| `parse` | data_workspace `parse_file` | 沒鎖 | 同上 |
| `save_snapshot` | data_workspace `save_snapshot` | 只停用匯入欄 | 同上 |
| `api_test`、`api_pull` | api_sources 試抓、抓取 callback | 只停用自己的按鈕 | 最壞約 120 秒（devlog 10-10） |
| `wiz_api_pull` | demo_app `_wiz_api_pull` | 只停用自己的按鈕 | 同上 |
| `source_bind` | data_sources `_source_action` | 沒鎖 | 未量測（NOT VERIFIED） |
| `bw_convert` | batch_wizard `_bw_convert`（只鎖「開始」那一下，背景計算照用 `bw-prog` 顯示進度） | 可重複按、每按一次開一個背景執行緒（U10(e)） | — |

- **不鎖的**：每 60 秒自動刷新（`fleet._fleet_detail`、`_fleet_metrics`、首頁 `_home_metrics`）。理由：整頁每分鐘鎖 10–18 秒會讓值班無法操作；這類刷新的等待與「展開的區塊被收起」屬 P1-5（A，產線頁快取）。
- **進度怎麼寫（誠實版）**：Dash 一般 callback 拿不到真正的完成百分比（要另裝背景工作管理，不做，Rule 2）。改成提示寫「正在〔動作名稱〕… 已等待 N 秒（通常約〔時間〕）」：
  - `wb.BUSY_LABELS = {op: (動作名稱, 通常時間文字或 None)}`，涵蓋每一個 `BUSY_OPERATIONS`；彙總 clientside 函式用注入的 JSON 取第一個忙碌中的 op 的文字，並以 `setInterval` 每秒更新秒數（忙碌結束時清掉計時器）。
  - 小波法另在選項旁直接寫「較慢，約 6 分鐘」（§1.2 #16），按下前就知道。
  - 「通常時間」只寫有實測出處的；沒有實測的寫 None（只顯示已等待秒數），不編數字（Rule 12）。

### 2.3 做完一步自動捲到結果

- **宣告式**：結果區容器加屬性 `data-pg-result="按鈕id 按鈕id …"`（pattern id 的按鈕寫成 `type:del-proc` 這種「type:」前綴）。由 `wb.result_area(children, *, id, for_buttons)` 產生，避免各處手寫。
- **行為**（`frontend/assets/pg_autoscroll.js`，約 30 行）：
  1. 捕獲階段監聽 `click`，記下最後按的按鈕 id（JSON id 取 `type`）與時間。
  2. `MutationObserver` 看 `[data-pg-result]` 的內容變動：變動的容器宣告了「最後按的按鈕」，且整頁不在計算中（`.pg-controls.busy` 不存在）→ 若容器頂端不在視窗內，就 `scrollIntoView({block:'start'})` 並把焦點移到容器（`preventScroll`，給鍵盤與讀屏）；捲一次就清掉記錄。
  3. 記錄 15 分鐘後失效（比最長的小波法 6 分鐘長），避免很久以後的自動刷新觸發捲動。自動刷新不是點擊，本來就不會觸發。
- 既有的三個專用捲動（待辦證據 `event-evidence`、判斷規則聚焦 `policy-scroll`、批次簡易流程）保留不動，不併入（Rule 3；它們有各自的條件）。
- **要宣告的結果區**（第一批；名單也是測試的期望值，§9 T-S1）：精靈 `build-result`（`btn-build`）、`fwer-preview-result`（試算鈕）、`golden-readout`（`btn-auto-golden`）；資料管理 `dm-upload-message`、`dm-parse-message`／`dm-preview`、`dm-save-message`、檢查結果 `dm-eval-message`（`dm-evaluate`）、候選 `cw-*` 結果區、驗證 `rv-report-body`、預覽 `rv-plan` 顯示區、套用結果；判斷規則儲存訊息；啟用結果區（`activate-model`）；時段比較 `segview-status`；新增產線 `np-status`。實際元件 id 實作時以原始碼為準。

### 2.4 危險動作：紅色＋再確認一次

- `wb.button(label, id, *, primary=False, danger=False)`：`danger=True` → `className="pg-button danger"`（CSS：紅框紅字；最終執行鈕用紅底白字 `pg-button danger primary`）。
- `wb.danger_action(key, ask_label, go_button, consequence, *, fields=())`：
  - 平常只看到一顆一般外觀的「〔動作〕…」按鈕（id `{"type":"danger-ask","key":key}`）。
  - 按下後展開紅框（id `{"type":"danger-box","key":key}`，預設隱藏）：一句後果（白話、照實）、姓名欄（帶入目前使用者）、需要時的理由欄、紅色最終鈕（**沿用原本的按鈕 id**，所以原本的執行 callback 不用改 Input）、「取消」（`{"type":"danger-cancel","key":key}`）。
  - 一個 MATCH clientside callback 處理展開／收起（只改顯示，不碰資料）。
- 適用清單與改動點：

| 動作 | 檔案 · 函式 | 改動 |
|---|---|---|
| 移除產線 | workbench `settings_list`（「移除…」收合區）；demo_app `_del_proc` | 收合區內換成 `danger_action`，框內加姓名 `{"type":"del-proc-actor","pid"}`、理由 `{"type":"del-proc-reason","pid"}`（必填）；後果寫「這條線會從首頁隱藏，未結的 N 件待辦會被關閉（關案原因：產線移除），之後還原產線這些待辦不會自動重開」。`_del_proc` 改讀這兩欄（依觸發的 pid 取對應那一格），沒填姓名或理由就不執行並在框內說明 |
| 回退／套用使用版本 | replay_workspace `layout`（`rv-commit`）、commit-enable callback（現 `Output('rv-commit','disabled')` 那一支） | 已是兩步（預覽 → 勾選確認 → 套用），不另加框；同一 callback 多輸出按鈕文字與樣式：預覽是回退 →「確認回退到 rN」紅色；是啟用 →「確認套用 rN」紅色（使用者把兩者都列為危險）。 |
| 啟用為現役 | workbench `activation_panel`／demo_app `_activation_panel` 產生的 `activate-model` 鈕 | 包進 `danger_action`；後果寫「設為現役後，首頁、產線頁與自動監控改用 vN；登錄版本目前沒有一鍵改回」 |
| 這條線改回用全系統預設、清除殘留設定 | workbench `_line_rule_block`（`policy-line-reset`、`policy-line-clear`） | 包進 `danger_action`；姓名理由沿用該區既有欄位 |
| 資料來源「重新開始收」、已綁定時改綁 | data_sources `_rebase_box`、`_form` | 包進 `danger_action`；後果照 devlog 10-09 寫「舊資料流還沒評到的 N 列不再評」 |

- 不列為危險：認領、關案（可重開）、重開、儲存判斷規則數值（已有姓名、理由與稽核；改值不是刪除）、還原產線。

---

## 3. 首頁排序規則

### 3.1 規則（`wb.line_priority(asset)` 回傳排序鍵，首頁與「切換其他產線」共用）

1. 先分組（小的在前）：
   1. 需要確認（紅燈 `alarm`）
   2. 無法判斷／過期（`data_unavailable`、`stale`）
   3. 待確認（綠燈但 `pending`：最後一段單次超標）
   4. 綠燈但有未結待辦
   5. 待建模／待啟用（`placeholder`）
   6. 綠燈且沒有未結待辦
2. 同組內：未結待辦的**最高嚴重度**（嚴重 > 警告 > 提示 > 沒有）→ **未結件數**多的在前 → 健康度低的在前（沒有分數的排在有分數之後）→ 名稱。
3. 未結件數讀不到（事件檔讀不到，`active_incidents is None`）：當成「不知道」，排在該組最前並在列上寫「待辦數讀不到」，不當成 0 藏到後面。

### 3.2 改動點

- `demo.assets_overview`：在既有計數未結待辦的迴圈（`active[i["product"]] += 1`）旁，同時記每條線未結待辦的最高嚴重度，`a["active_severity"]`（`critical`／`warning`／`info`／None；事件檔讀不到＝None 且 `active_incidents` 為 None）。只加欄位，不改燈號與其他欄位（與 P1-6 C1 在同一函式的不同行，排在 C1 之後）。
- `workbench.overview`：`assets.sort(key=…)` 換成 `wb.line_priority`；表格上方小字「異常優先顯示」改寫成「排序：需要確認 → 無法判斷 → 待確認 → 有未結待辦 → 待建模 → 其餘；同類再依待辦嚴重度與件數」；每列「動作」欄的「處理待辦 (n)」旁加「最高：嚴重」字樣（讓人看得出為什麼排在前面）。
- `fleet.line_cards`：卡片順序用同一個鍵（原本照資料順序）。

---

## 4. 建模失敗不留空殼產線

### 4.1 盤點：目前哪些路徑會留下空殼（HEAD f0d2ddf，讀碼）

「空殼」＝首頁出現、卻沒有任何模型版本、也不是使用者刻意只登記名稱的產線。

| # | 路徑 | 會不會留空殼 | 說明 |
|---|---|---|---|
| S1 | 精靈新增產線，停機門檻衝突、第①關沒填或缺姓名理由 | 不會 | `_build` 在 `create_process` 之前擋（P1-0） |
| S2 | 精靈新增，自家資料基準段規則或人工確認不過 | 不會 | `own_data_block` 在 `create_process` 之前擋（P1-7） |
| S3 | 精靈新增，已建線後寫這條線的停機門檻失敗（`set_line_policy` 拋錯） | **會** | 訊息自己寫「已建立產線…但停機門檻沒有寫入」 |
| S4 | 精靈新增，`build_model_for_process` 回 `saved=False`（驗收跑不起來 `acceptance_unavailable`、找不到資料版本 `data_unavailable`、基準段規則 `baseline_invalid`／`confirmation_required`） | **會** | 線已建、沒有版本 → 首頁「待建模」 |
| S5 | 精靈新增，模型檔已存在（`artifact_exists`） | **會** | 同上 |
| S6 | 精靈新增，`build_model_for_process` 拋例外（設定快照不屬於這條線、版本不一致、其他未預期錯誤） | **會** | `except Exception` 只回失敗訊息 |
| S7 | S3–S6 之後再按一次「建立模型」 | 沿用同一條（P0 收尾） | 沒有新空殼，但舊空殼一直在；使用者離開精靈就永遠留著 |
| S8 | 監控設定「只登記產線」（`_np_create`） | 刻意的 | 使用者明確要先佔名稱，不算空殼；保留，按鈕文字改「只登記名稱（稍後建模）」讓意圖清楚 |
| S9 | 資料管理「用這份資料建第一個基準」、API 抓歷史資料 | 走 S3–S6 同一個 `_build` | 抓 API 只存資料版本、不建線 |
| S10 | 既有產線（`mode="build"`）重建失敗 | 不是空殼 | 線本來就在；不收回 |

### 4.2 修法：只收回「這一下剛建的、而且一個版本都沒有」的線

- 新增 `demo.discard_new_process(registry_path, data_dir, process_id, *, created_at, by, at, reason, cleared_line_policy=False)`（deploy 層，可單元測試）：
  - 防呆（任一不成立就拋錯、什麼都不做）：產線存在、未刪除、`created_at` 等於這一次建立時的值（P0-2 身分＝代號＋建立時間）、**登錄裡這條線沒有任何模型紀錄（含已刪除的）**。
  - 動作：`AssetStore.soft_delete_process(..., reason="建模沒有完成，系統收回這次新建的產線", by=目前使用者)`（軟刪除、稽核留紀錄，不是永久刪除）；若這一下已寫入這條線的停機門檻，呼叫 `policy.update_line(..., None, by=…, reason="建模沒有完成，收回這次新建的產線")` 清掉，避免留下「沒有產線在使用的設定」殘留。
- `demo_app._build`：記下「這一下是否新建了產線」（`target is None` 且 `create_process` 成功）與是否寫了本線門檻；在 S3–S6 的每個失敗出口呼叫 `discard_new_process`，`wiz-created` 回 `None`（下次按會重新建），失敗訊息最後加「這次沒有留下產線（剛建的已收回，紀錄在『已移除的產線』）」。收回本身失敗時照實寫「產線已建立但沒有模型，請到監控設定移除」，不吞錯（Rule 12）。
- S7 的 P0 收尾行為（同一精靈重建沿用同一條）只在**成功存過版本**之後才成立；失敗後不再沿用（因為已收回）。
- 已移除清單（`workbench.settings_list` 的 removed 區）：原因是自動收回的，另列一行收合「建模沒完成、自動收回 N 條」（Q-B4）。
- 代價：每次失敗後重試會得到新的內部代號（例如 `tep-2`），畫面名稱不變；P0-4 的 `reserved_ids` 本來就會避開舊代號，不會撞名。

---

## 5. （保留）—— 本批不新增其他共用規則

報告 §4.3 另有「每個畫面只有一顆主要按鈕」，不在本次指派清單，不做（§10）。

---

## 6. P0／P1 已記錄的畫面殘留，逐項處理

| # | 問題（出處） | 現況核對（HEAD f0d2ddf） | 處理 |
|---|---|---|---|
| R1 | 回退到內容相同的快照仍新增版本號（devlog 10-07 收尾） | **仍在**：`ReplayWorkspace.prepare_change` 只擋「回退目標就是目前那一筆」（`head['binding_id'] == rollback_id`）；目前那一筆若本身就是「回退到 r0」產生的 r2，再回退到 r0 會照樣產生 r3，內容完全相同 | 新增 `replay_workspace._same_evidence(a, b)`（比 `kind`、`id`、`role`）；`prepare_change` 在現有檢查後加：目前使用中那一筆的證據與這次要套用的證據相同 → 拋「這個版本的內容和目前使用中的 rN 相同（rN 是〔回退到 rM／啟用同一份報告〕產生的），不需要再切換」。啟用路徑（同一份驗證報告、同一個模型角色）同樣適用。畫面 `frontend/replay_workspace.history_label` 與 `current` 的選項：內容相同者標「內容與目前使用中相同」並停用 |
| R2 | 4 張圖的時間軸沒有測試守住（devlog 10-07 收尾） | 4 張分別是 `replay_workspace.register` 內的 `window_detail`、`candidate_workspace.comparison_view`、`candidate_workspace.register` 內的 `preview_plan`、`data_workspace.register` 內的 `curve`；都已呼叫 `axis_time_title`，只是沒測試 | 只補測試（§9 T-R3～R6），不改程式。另發現 2 張**沒有**依資料標時區的圖：`demo_app._timeline_fig`（軸只寫「時間」，P1-6 會改同一函式）、`demo_app._run` 的品質圖（軸「時間」）——改成 `cw.axis_time_title(...)`，排在 P1-6 A2 之後 |
| R3 | 待辦卡片時間是否已全部換成台灣時間（devlog 10-07 收尾） | **沒有全部換**：`workbench.event_list` 的「開案：」直接印 `opened_at`（例如 `…+00:00`）；資料時間已換（`incident_time`）。其他仍印原始字串的：`fleet._alarm_history_view`（`detected_at[:19]`，資料時間）、`fleet._model_info_view`（`created_at[:19]`）、`demo_app._history_body`（版本表 `created_at[:19]`、稽核表 `at[:19]`）、`workbench.activation_panel` 附近（`activated_at[:19]`）、`workbench._audit_line`（`a['at']`）、判斷規則「上次修改」（`updated_at`）、`workbench` 三處線身分的 `created_at` | 紀錄時間（系統時鐘、有時區）一律 `wb.shown_time`；資料時間一律 `wb.incident_time`（期間是沒時差資料時標「資料未標時區」）。批次頁的 `batch_start_times[:16]` 屬示範資料、P2-4 範圍，不動 |
| R4 | 異常證據時段明細的提示「切換導覽列的『工程師指標』」指錯位置（報告 §4.2、U10） | **仍在**：`demo_app._detail` 作業員分支 | 改成「展開上方『判讀顯示與門檻試算』，選『工程師指標』可看完整數字與參數排行」 |
| R5 | 時段明細寫「…並前往告警待辦」卻沒有按鈕（ux T1 死路） | **仍在**：`workbench.window_guidance` 的文字；`demo_app._detail` 沒有按鈕 | `_detail` 兩個分支在 notice 下方加按鈕 `wb.button("前往這條線的待辦", {"type":"ui-events","pid":pid,"source":"detail"})`（沿用既有 `_events_for_line` 路由，不新增路由） |
| R6 | 側欄寫「歷史資料／模擬模式：尚未連接現場資料。畫面刷新不代表持續採集。」、頁首標「歷史資料／模擬」 | **已不正確**：P1-M3 起有自動監控、P1-M5／M7 可接檔案與 API 資料來源 | `wb.shell` 兩處改成「資料來源依產線而定：綁了資料來源的線由自動監控持續收資料；其他線是歷史資料回播」（標籤「依產線而定」）。不做動態判斷（Rule 2） |
| R7 | 待辦「處理中」沒有「改由我負責」按鈕（devlog 10-08 已知限制；store 已支援 ack→ack 換人） | 仍在 | `workbench.event_list` 在 `state == "ack"` 時加「改由我負責」（`{"type":"ack-inc","id":iid}` 沿用既有認領 callback；`demo_app._event_action` 不改，store 已處理換人並留歷程） |
| R8 | 建好一條自家資料線後再按「新增產線」，第①關沿用上次選的資料版本（devlog 10-09 M4） | 仍在 | `demo_app._enter_wizard`：從「新增產線」進來且沒有指定資料版本時，`dataset` 清空；從資料管理「用這份資料建第一個基準」進來照舊帶入 |
| R9 | 第②關通用說明對自家資料仍顯示（devlog 10-09 M4） | 仍在 | `demo_app._wizard_view` 那段說明加 id，由既有 `_on_dataset` 依 `_wsd.is_own(name)` 切換顯示 |
| R10 | 資料管理量測極限確認：改時段重新試抓後勾選框可能還看得到（devlog 10-10） | 仍在 | api_sources 試抓 callback 在時段或設定改變時同時收起勾選框並清勾（比照精靈已做的 `_wiz_api_range_reset`） |
| R11 | 「效益估算設定」輸入框改了沒反應（ux T8 死路、U8(d)） | 仍在 | 先從 `demo_app._events_view` 拿掉這個收合區，`_events_body` 的 `roi-loss` Input 一併移除；P2-5 接回數字時再放回（報告 U8 FIX 的建議做法） |
| R12 | 第④關啟用後上方標題仍寫「還不是現役」（devlog 10-07 3e 收尾） | **已修**（`_wizard_build_head` 依目前狀態重畫，P0 收尾） | 只在 B6 瀏覽器走查確認 |
| R13 | 第②關建模方式預告改參數不重算（devlog 10-07 3e 收尾） | **已修**（`_golden_preview` 的 `window`、`feature-sel` 已是 Input，有測試） | 不處理 |
| R14 | 待辦卡片的資料時間與下鑽窗沿用舊證據、歷程系統動作只寫動詞（devlog 10-08 M2） | 已由監控批次 3 處理（`_worst_evidence`、`incident_time`） | B6 走查確認 |
| R15 | 收尾的畫面改動沒在瀏覽器點過（devlog 10-10） | — | 併入 B6 瀏覽器走查清單 |

不處理（不是小問題或屬別批）：第②關沒有時間輸入（屬 P1-5 或之後）；第④關驗收卡不知道選段方式（要改驗收紀錄格式，非畫面）；沒勾選的參數含無效值擋自動建議（行為規則，非畫面）。

---

## 7. 重選與死路：本批能消掉哪些

只列 B 自己的改動；完整對帳在 §8。

| 編號 | 任務 | 問題 | 改動 |
|---|---|---|---|
| B5-1 | T2、T8 | 版本紀錄頁看不到這條線的待辦，要回首頁重選；進待辦篩選又被重設成「待處理」 | `demo_app._history_body` 頁首加「這條線的待辦（N 件）」按鈕 `{"type":"ui-events","pid":pid,"source":"history"}`；`_events_for_line` 在 `source == "history"` 時篩選設「全部紀錄」（主管看歷史要看全部） |
| B5-2 | T1 | 時段明細沒有待辦按鈕 | 同 R5 |
| B5-3 | T4 | 每月新檔要重選 22 個參數、重打單位；再按一次「讀取欄位與預覽」會清空已選 | `data_workspace.register` 內 `columns`：新欄位清單與目前已選的交集保留（不再一律清空）；新增「與某份已存資料版本欄位完全相同」時帶入那份的角色欄、參數、單位、無效值代碼，訊息寫「已帶入〈標題〉的欄位設定，請核對」，仍要勾核對才能保存 |
| B5-4 | T5 | 剛完成的檢查報告、剛建的候選、候選所用的資料版本，在下一步都要重選 | 用兩個 `dcc.Store`（`dm-last-report`、`dm-last-candidate`）記「這個分頁剛產生的」；`candidate_workspace.candidate_catalog` 在這份資料只有一份檢查報告、或剛完成那份屬於這份資料時自動選上（多份且不是剛做的 → 不選，寫「這份資料有 N 份檢查報告，請選一份」）；`replay_workspace.catalog` 在剛建了候選時自動選上該候選，`rv-snapshot` 帶入候選所用的資料版本 |
| B5-5 | T4、T5 | 檢查完、候選建完後畫面沒指出下一步 | 結果訊息內放「下一步」按鈕（切換 `dm-action` 並帶入剛產生的物件，再由 §2.3 捲過去） |

- T4「單位要宣告兩次」：**不改**。第二次宣告的是「模型訓練時的單位」，是刻意的契約核對（kg/h 與 kg/hr 會被擋正是它的作用）；用資料單位預填等於讓核對失效。P0 已做「同一模型有過報告就帶入」，維持（Rule 7：擇安全，說明理由）。
- B5-3、B5-4、B5-5 與 A 的「模型與版本」分頁（P1-5）可能重疊：建議等 A 定稿；若 A 把資料管理流程搬進產線頁，由 A 直接沿用本節規則，B 不另做。

---

## 8. 8 個任務重走：對帳表（基準：報告 §4.1，重選 12、死路 15）

| 任務 | 報告的重選／死路 | 現況（P0、P1-M1～M7 之後，讀碼判斷，未實走） | 本批（B） | 仍需要誰 |
|---|---|---|---|---|
| T1 交接看盤 | 重選 1：證據頁返回回首頁再選線；死路 2：返回掉回首頁、時段明細沒有待辦按鈕 | 都還在 | 時段明細待辦按鈕（R5）；錯誤提示（R4） | 返回、網址、合併頁 → **A（P1-5）** |
| T2 處理一筆告警 | 重選 1：待辦空清單要回首頁重選；死路 2：稽核頁連不到待辦、告警紀錄列不能點 | 待辦已由自動監控開（P1-M3），空清單問題大致消失；另兩項還在 | 版本紀錄頁 → 這條線待辦（B5-1） | 告警紀錄列點進待辦卡、證據 → **A（P1-8）** |
| T3 新產線從零建 | 死路 1：資料管理沒有建第一個模型的入口 | **已修**（P1-M4「用這份資料建第一個基準」） | 空殼收回（§4） | — |
| T4 用舊模型檢查新 CSV | 重選 1；死路 1：報告沒下一步、看不到哪支參數 | 都還在（P0 只做了模型單位帶入） | B5-3、B5-5 | 逐段下鑽到參數 → **A（P1-8）** |
| T5 更新基準→比較→啟用→回退 | 重選 4；死路 1 | 「驗證後預設選原模型」已修（P0-10），其餘 3 次重選與死路還在 | B5-4、B5-5；回退按鈕文字（§2.4） | 版本時間軸 → **A（P1-5）** |
| T6 批次品質研究 | 重選 3；死路 4 | 都還在（只能選示範資料） | 用語（§1 #13、18、19） | **P2-4**（批次工具接自家資料、帶入設定、歸因進報告） |
| T7 比較換線前後 | 重選 1；死路 1 | 都還在（只能選示範資料） | 計算中鎖定、用語（§2.2、§1 #15–16） | 讀資料版本庫（P1-7 剩下的部分）→ **待指派** |
| T8 主管看版本與績效 | 重選 1；死路 3 | 都還在 | B5-1（重選）；效益輸入框拿掉（R11） | 平均處理時間、誤報數 → **P2-5**；套用線明細的告警紀錄 → **A（P1-5）** |

**本批驗收（B6）**：B 欄每一項在瀏覽器實走後都不再出現（重選與死路的計數規則照報告：重選＝要求再選一次同一個已選過的物件；死路＝按下去回不到原本要去的地方、只能從首頁重來）。整體「降為 0」要 A 與 P2 完成後聯合重走；在那之前，報告寫「本批負責的 N 項歸零，剩 M 項由誰處理」，不寫「8 任務重選 0、死路 0」（Rule 12）。

---

## 9. 測試清單（Rule 9：每條寫 WHY；先紅後綠）

所有會 import `frontend.demo_app` 的測試沿用既有 conftest 的隔離（`HEALTH_INDEX_DATA_DIR`／`MODELS_DIR` 指到 tmp），新檔開頭 assert 不是 repo 的 `data/`。callback 一律用 `app.callback_map[...]["callback"].__wrapped__` 呼叫（既有慣例，`test_data_workspace_ui.py` 等）。

### B1 共用元件（新檔 `tests/test_shared_ui_rules.py`）

- **T-N1** 頁首只有一個「目前使用者」欄，store 是分頁層級。WHY：姓名只輸入一次的前提是有一個唯一的地方填；記在整台瀏覽器會把上一班的名字記進下一班的稽核（Q-B2）。
- **T-N2** `wb.prefill_value`：空欄 → 帶入；等於上一個目前使用者 → 換成新的；有人改成別的名字 → 不動。WHY：「仍可改」——帶入不能蓋掉刻意改的人名。
- **T-N3** 靜態欄位帶入 callback 的 Output 涵蓋所有姓名欄（清單比對 `app.layout` 內 placeholder 含「姓名」的 `dcc.Input`），且**不含**任何理由／說明欄。WHY：漏一欄就又要重打；帶入理由會讓人不看就送出。
- **T-N4** 動態表單：`_activation_panel`、判斷規則區、資料來源表單、危險確認框的姓名欄 `value` 等於傳入的目前使用者。WHY：動態產生的欄位最容易漏帶。
- **T-N5** 精靈新增產線並建模，登錄稽核的 `create_process` 與建模紀錄的操作者＝目前使用者（不是「未具名」）。WHY：原本最關鍵的「建線、建模」反而不記名（U9）。
- **T-N6** `_del_proc`、`_restore_proc` 的 State 不含 `event-actor`。WHY：U9-6 跨頁讀看不到的欄位，記錯人。
- **T-N7** 欄位被改成別人名字後送出，稽核記的是欄位上的名字。WHY：「稽核照記」＝記畫面上看到並送出的值。
- **T-N8**（改既有 T27）進精靈時修改人＝目前使用者、門檻值與理由清空。WHY：見 §0.2 衝突裁定（需確認後才改）。
- **T-K1** 長計算都持有自己的 `ui-busy-*` 鎖：輸出 `segview-status.children`、`auto-runs.data`、`nrows.data`（`_on_dataset`）、`dm-upload-id.data`、`dm-parsed.data`、`dm-save-message.children`、API 試抓／抓取、`src-result.data`、`bw-job.data` 的擁有者 `running` 都是 `ui-busy-<自己的 op>`，且 op 互不重複；彙總 callback 的 Input 恰好是 `BUSY_OPERATIONS`。WHY：小波法 6 分鐘、可重複送出三次，伺服器同時跑三份（U10 實測）。
- **T-K2** `BUSY_LABELS` 的鍵＝`BUSY_OPERATIONS`；有「通常時間」的項目都附出處註解；彙總 clientside 程式碼含注入的標籤 JSON。WHY：提示要說得出在算什麼，不能有 op 沒有名稱；沒實測就不寫時間。
- **T-K3** 每 60 秒刷新的 callback（`_fleet_detail`、`_fleet_metrics`、`_home_metrics`）**沒有** `ui-busy-*`。WHY：每分鐘整頁鎖住會讓值班無法操作。
- **T-S1** §2.3 名單上的每顆按鈕，都有一個 `data-pg-result` 宣告了它；宣告裡的每個 id 都真的存在於版面（或是存在的 pattern type）。WHY：自動捲動靠宣告，漏宣告就不會捲、宣告錯 id 也不會捲。
- **T-S2** `assets/pg_autoscroll.js` 存在，且只在「容器不在視窗內」與「不在計算中」時捲（字串檢查）。WHY：結果本來看得到還亂捲會比不捲更糟。**此條只是存在性檢查，真正行為在 B6 瀏覽器驗證（NOT VERIFIED 前不得宣稱）。**
- **T-D1** §2.4 每個危險動作：最終鈕 class 含 `danger`、放在預設隱藏的 `danger-box` 內；平常可見的是 `danger-ask`。WHY：第一下不能直接執行。
- **T-D2** 全版面（含 §2.4 的動態產生函式輸出）掃描：按鈕文字含「移除、刪除、回退、清除、改回、重新開始收、啟用為現役」者一律有 `danger`。WHY：之後新加的危險按鈕不能漏掉紅色。
- **T-D3** `_del_proc` 沒填姓名或理由 → 不移除、產線仍在；有填 → 移除且稽核記此人。WHY：移除會關掉未結待辦，不能無名、不能一鍵。
- **T-D4** `rv-commit` 文字與樣式跟著預覽：回退 →「確認回退到 rN」、啟用 →「確認套用 rN」，兩者都紅色。WHY：同一顆鍵、文字不變，容易把回退當成啟用按下去（U7-d）。

### B2 首頁排序與空殼（`tests/test_shared_ui_rules.py` 續）

- **T-H1** 八條假資料線（紅燈 0 件、紅燈 2 件警告、無法判斷、過期、待確認、綠燈 3 件嚴重、綠燈 1 件提示、待建模、綠燈 0 件）排序完全等於 §3.1。WHY：報告實測 3 件未結的綠燈線排第 18。
- **T-H2** `assets_overview` 帶事件檔時給 `active_severity`（只算未結；已關案的嚴重不算）；事件檔讀不到時 `active_incidents` 與 `active_severity` 都是 None 且排序把它放在該組最前並顯示「待辦數讀不到」。WHY：排序依據要來自資料層；讀不到不能當 0。
- **T-H3** `fleet.line_cards` 的順序與首頁一致。WHY：兩處順序不同會讓人以為是兩份資料。
- **T-E1～E4** 精靈新增產線，`build_model_for_process` 分別回 `acceptance_unavailable`、`artifact_exists`、拋例外、`set_line_policy` 拋錯 → 使用中的產線數不變、該線在已移除清單且原因是「建模沒有完成」、`wiz-created` 輸出 None、訊息含「這次沒有留下產線」。WHY：P1-9「建模失敗不留空殼」，首頁多一條「待建模」會讓值班以為有線待處理。
- **T-E5** 已寫入本線停機門檻後建模失敗 → 產線收回且本線門檻被清（判斷規則「沒有產線在使用的設定」清單不多一筆），稽核兩筆都記目前使用者。WHY：收回產線卻留下孤兒設定，等於換個地方留空殼。
- **T-E6** 既有產線（`mode="build"`）重建失敗 → 產線不動。WHY：只能收回這一下自己建的。
- **T-E7** `discard_new_process` 在產線有任何模型紀錄（含已刪）、或建立時間不符時拋錯且不改任何檔。WHY：防呆——絕不能收回有模型的線。
- **T-E8** 失敗收回後再按一次建模成功 → 使用中只有一條同名產線。WHY：P0 收尾「同一精靈不得多開同名線」仍要成立。
- **T-E9** 原始碼掃描：`frontend/` 呼叫 `create_process(` 的地方只有 `_build`（有收回）與 `_np_create`（刻意只登記）。WHY：新增呼叫點要自己處理收回，否則空殼會從新路徑回來。

### B3 P0／P1 殘留（`tests/test_shared_ui_rules.py` 或併入對應既有檔）

- **T-R1**（`tests/test_replay_workspace.py` 加）r0 →（啟用）r1 →（回退到 r0）r2 → 再回退到 r0：`prepare_change` 拋「內容相同」，版本數不變；啟用與目前相同的報告＋角色同樣拋。WHY：回退到內容相同的快照只會多一個版本號，讓人以為換了東西（devlog 10-07）。
- **T-R2** `history_label`／`current` 選項：內容相同者停用並標示。WHY：選單不能讓人選一個按下去一定被擋的項目。
- **T-R3～R6** 四張圖（`window_detail`、`comparison_view`、`preview_plan`、`curve`）：沒有時區的資料 → 橫軸含「資料未標時區」、不含「UTC」；有時區 → 含「UTC」與換算。WHY：P0 收尾「不讓人看錯 8 小時」只鎖住了 2 張圖，這 4 張改壞了不會有人發現；實作者要用變異（把 `axis_time_title` 換成常數）確認每條會紅。
- **T-R7** `_timeline_fig` 與品質圖橫軸依資料標時區（P1-6 A2 之後）。WHY：同一頁「最後一段資料」寫「資料未標時區」，圖軸只寫「時間」，兩處說法不一致。
- **T-R8** 待辦卡、產線頁告警紀錄、版本表、稽核表、判斷規則紀錄的渲染文字中，不出現 ISO 寫法（`T\d\d:\d\d` 或 `+00:00`）；有時區的紀錄時間標「（台灣時間）」，沒時差資料的資料時間標「（資料未標時區）」。WHY：devlog 10-07 已記「開案：…+00:00」，看錯 8 小時。
- **T-R9** `_detail`（作業員）不含「導覽列」，含「判讀顯示與門檻試算」。WHY：提示指向不存在的位置（報告 §4.2）。
- **T-R10** `_detail` 兩個分支都有 `{"type":"ui-events","pid":…,"source":"detail"}` 按鈕；`_history_body` 有 `source="history"` 按鈕，且 `_events_for_line` 對 history 來源把篩選設成全部。WHY：T1、T2、T8 的死路與重選。
- **T-R11** 側欄與頁首不含「尚未連接現場資料」。WHY：P1-M3 起已有自動監控，舊句會讓人以為系統沒在收資料。
- **T-R12** 處理中的待辦有「改由我負責」；按下後負責人換成目前使用者、歷程留舊負責人。WHY：交班換人沒有按鈕（devlog 10-08）。
- **T-R13** 從「新增產線」進精靈時 `dataset` 清空；從「用這份資料建第一個基準」進來時照帶。WHY：沿用上一次資料版本會把新產線建到錯的資料上（devlog 10-09）。
- **T-R14** 版面沒有 `roi-loss`，`_events_body` 不以它為 Input。WHY：改了沒反應的輸入框是死路（T8）。

### B4 用語（新檔 `tests/test_glossary.py`）

- **T-G1** `BANNED_VISIBLE` 的每一條都對得到 `TERMS` 的一列；`TERMS` 每列三欄都非空。WHY：對照表是唯一來源，禁止詞找不到對照就沒人知道該寫什麼。
- **T-G2** 靜態版面掃描：走 `app.layout` 全樹（排除 `pg-glossary`），收集 children 字串、`placeholder`、`title`、選單與單選的 label、表頭、圖的軸標題／線名／hovertemplate／annotation，不得命中 `BANNED_VISIBLE`。WHY：使用者要白話；**有人把「golden」加回標籤時這條必須紅**。
- **T-G3** 動態輸出掃描（沿用既有測試的假資料）：`wb.overview`、`fleet.detail_panel`、`wb.event_list`、`_detail`（作業員與工程師兩種）、`_build_scorecard`、`_history_body`、`data_workspace.report_view`、`candidate_workspace.comparison_view`、`replay_workspace.report_view`、P1-6 的 `wb.reentry_block`、batch_wizard 的結果卡與細節表。WHY：多數術語出現在算完才產生的畫面。
- **T-G4** 監控對象只叫「產線」：上述掃描不得出現「製程監控、製程明細、監控製程、此製程、這條製程、全部製程、製程歷史、新增監控製程、移除此製程、還原此製程」（「製程參數」允許）。WHY：同一個東西兩種叫法，主管會以為是兩種（U9-1）。
- **T-G5** 稽核表的動作欄不出現 `create_process` 等原始代碼。WHY：主管讀不懂系統代碼（T8）。
- 實作者另做變異：在 3 個不同檔各加回一個禁止詞，T-G2／G3 都要紅（寫進完成報告，不另寫測試）。

### 既有測試的期望改變

用語與排序會讓既有測試裡比對舊字串的斷言失敗（例如比對「製程」「golden」「處理事件」的地方）。實作者要逐條列出「哪條、原本斷言什麼、改成什麼、意圖為什麼仍成立」，附在 commit 訊息；**不得**為了綠燈把斷言放寬成「不檢查」。

---

## 10. 風險、已知限制與不做的事

### 風險

1. **用語大掃除改動面廣**：B4 會碰十幾個檔的字串，和 P1-6、A 同時進行時容易衝突。對策：B4 排在 P1-6 全部畫面批次（A2、A3、C1、D）之後；以函式名定位、只改字串；每個檔單獨一個 diff 區塊方便複核。
2. **「目前使用者」不是登入**：任何人都能填任何名字，和現在一樣（報告 U9 已指出）；本批只減少重打，不提供身分驗證或權限。畫面要寫明「這是自己填的名字，不是登入」。
3. **自動捲動與經過秒數只能在瀏覽器驗證**：pytest 只能檢查宣告與腳本存在。B6 走查要實測：按鈕結果在畫面外會捲、本來看得到不捲、每分鐘自動刷新不捲、秒數會走。走查前一律標 NOT VERIFIED。
4. **自動收回會讓已移除清單變長、內部代號跳號**：已用另列收合（Q-B4）緩解；代號跳號不影響畫面名稱。
5. **紅色用太多會失去警示作用**：只限 §2.4 清單；T-D2 防的是「漏紅」，不是鼓勵多紅。若使用者覺得「啟用」不該紅，只改清單（Q-B5）。
6. **既有測試大量改期望**：改錯可能讓測試不再守住原意圖；要求逐條說明（§9 末）。
7. **排序改變會讓使用者習慣的位置變動**：首頁小字寫出排序規則。

### 已知限制（照實揭露）

- 「進度」只有已等待秒數與通常時間，沒有真正的完成百分比（批次轉換計算除外，它本來就有）。
- 各長計算的「通常時間」只有 4 項有實測出處，其餘只顯示已等待秒數。
- 8 任務的重選與死路，B 做完後仍有 A（P1-5／P1-8）與 P2 的項目，見 §8。

### 不做的事

- 不改任何偵測數學、告警計數、開案與去重規則、啟用關卡（Rule 5、Rule 3）。
- 不做網址路由、頁面合併、版本時間軸、儀表下鑽、位號對照（P1-5／P1-8，A）。
- 不做批次工具接自家資料、時段比較接資料版本庫（P2-4、P1-7 剩餘）。
- 不接回平均處理時間、誤報數、效益卡，不改 CSV 欄名（P2-5）。
- 不做登入與權限。
- 不做「每個畫面只有一顆主要按鈕」（不在本次指派；建議併入 A 的版面調整）。
- 不碰 `frontend/app.py`（:8050，P1-6 批次 D 退場）。
- 不清 `_mini_btn`／`_asset_card` 等死碼（報告 A2 另列；與本批無關，Rule 3）。

---

## 11. 建議批次（每批：先補測試→確認紅→實作→綠；`pytest tests/` 全綠、mypy 淨新增 0（`scratchpad\p4\cmp2.py`）才 commit `[verified]`；commit 前依 CLAUDE.md 派 ≥2 視角獨立紅隊）

| 批次 | 內容 | 主要檔案 · 函式 | 依賴 |
|---|---|---|---|
| **B1 共用元件** | §2.1 目前使用者（含 `_build` 記名、刪除／還原不再讀 `event-actor`）；§2.2 補鎖與提示文字；§2.3 宣告與腳本；§2.4 危險確認元件與 5 類動作；CSS | workbench `button`／`shell`／新增 `prefill_value`、`danger_action`、`result_area`、`BUSY_LABELS`；demo_app 彙總 clientside、`_prefill_actors`、`_del_proc`、`_restore_proc`、`_build`（只加 `by`）、`_activation_panel`；data_workspace、api_sources、data_sources、candidate_workspace、replay_workspace、batch_wizard 的 `running=`；assets `pg_autoscroll.js`、`workbench.css` | 不依賴 P1-6（`_timeline_fig`、`_run`、`fleet.realtime_figure` 不碰）；T27 改期望需先確認（§0.2） |
| **B2 空殼與排序** | §4 收回；§3 排序 | demo `discard_new_process`、`assets_overview`（只加 `active_severity`）；demo_app `_build`；workbench `overview`、`settings_list`；fleet `line_cards` | `assets_overview` 排在 P1-6 C1 之後；B1 的目前使用者 |
| **B3 P0／P1 殘留** | §6 R1–R11 | replay_workspace（deploy）`prepare_change`；frontend replay_workspace `history_label`／`current`；workbench `event_list`、`_audit_line`、`window_guidance`、`shell`；fleet `_alarm_history_view`、`_model_info_view`；demo_app `_detail`、`_history_body`、`_events_for_line`、`_enter_wizard`、`_events_view`、`_events_body`、`_timeline_fig`／品質圖軸（R2 後半） | R2 後半（`_timeline_fig`、`_run`）排在 P1-6 A2 之後；其餘不依賴 |
| **B4 用語** | §1 全表＋對照表面板＋手冊 | 十幾個 frontend 檔的畫面字串；workbench `TERMS`、`BANNED_VISIBLE`、`glossary_panel`、`AUDIT_ACTION_ZH`；docs/operator_manual.html | 排在 P1-6 全部畫面批次之後；Q-B1 定案 |
| **B5 重選與下一步** | §7 B5-1（無條件做）；B5-3～B5-5（等 A 定稿再決定誰做） | demo_app `_history_body`、`_events_for_line`；data_workspace `columns`；candidate_workspace `candidate_catalog`；replay_workspace `catalog` | B5-1 可併入 B3；其餘依 A |
| **B6 瀏覽器走查** | 隔離環境（`HEALTH_INDEX_DATA_DIR`／`MODELS_DIR` 指到 scratchpad、指定 port、只用自己的 PID 停止）重走 T1–T8，依報告口徑計重選與死路；另驗 §10 風險 3 的四件事與 R12、R14、R15 | — | B1–B5 之後；與 A 的 P1-5／P1-8 完成後再做一次聯合重走 |

建議先做 B1（使用者天天會碰到的姓名、計算中、紅色確認），再 B3（小而確定），B2，最後 B4（面最廣、要等 P1-6）。
