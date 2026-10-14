# P1-5／P1-8／P1-9 操作流程定稿（合併設計 A＋B，處理三視角紅隊）

- 總設計者定稿，2026-10-10。唯讀設計，沒有改 repo、沒有改任何資料。基準：分支 `fix/p0-2026-10`、HEAD `f0d2ddf`；工作樹另有 P1-6 實作者未 commit 的 `reentry.py`、`demo.py`、`replay_workspace.py`、`tests/test_reentry.py`、`tests/test_replay_workspace.py`。
- 來源：`design_A.md`（產線頁、網址、從事件到參數）、`design_B.md`（全站共用規則、殘留）、三視角紅隊（現場操作、工程可行與相容、簡單性與範圍），處理表在檔尾 §13。
- 接在 P1-6 換線回來（`p1\reentry\design_final3.md`＋`addendum_main.md`）之後；**一律以函式名定位**。
- 偵測器數學、告警計數、開案與去重規則、啟用關卡一律不動（Rule 3、Rule 5）。
- 審核界線：本文仍是設計者推理。每一批 commit 前依 CLAUDE.md 派 ≥2 視角獨立紅隊；L3 會在待辦檔的 `direction` 新增選填鍵（§3.1），**屬資料格式變更，該批紅隊必須明確審這一點**。

---

## 0. 白話摘要（給使用者）

**這一批要解決的事**：一條產線的資料被拆成兩整頁、各算一次；網址永遠是首頁，按上一頁就離開系統；版本分成 v 和 r 兩套沒有排在一起；看得到「主因是哪個參數」，卻看不到它偏高偏低、偏多少，也畫不出它的趨勢；全站按鈕、姓名、等待、用語各做各的。

**做完之後**：

1. **一條產線一頁**，上方三個分頁：「趨勢與異常」「待辦」「模型與版本」。原本的「產線明細」和「異常證據」合成「趨勢與異常」，只算一次。上方摘要馬上出來；下方完整趨勢約 10 秒，算的時候**只有那一塊在轉圈，整頁照樣能按**。5 分鐘內切回同一條線不重算。
2. **網址帶產線與分頁**，可以存書籤、傳給同事；**瀏覽器上一頁會回到上一個畫面**。
3. **從待辦到參數**：告警列與待辦卡直接寫「主因參數 TIC-205 偏高：這段平均 152.3 kg/h，正常約 120.1（約 3.2 個正常波動）」，再按一下就畫出這個參數在異常前後的曲線。
4. **版本排成一條時間軸**（v 與 r 一起），上方步驟條「檢查 → 新模型 → 比較 → 驗證 → 啟用／回退」，每一步一鍵帶著這條線過去。
5. **全站規則**：頁首填一次「目前使用者」，各處自動帶入（閒置自動清空，危險動作的按鈕上直接寫是誰）；危險動作用紅色，沒有任何關卡的再多確認一次；你自己按下的長計算鎖住畫面並顯示已等幾秒，超過 1 分鐘的只鎖那個工具、可以先去看別頁；做完自動捲到結果；首頁先排「需要確認且沒人接」的線；建模失敗不留空殼產線；一張用語表。

**誠實交代**：這一批做完，報告「8 個任務重選 0、死路 0」**只有本批負責的部分會歸零**。T6（批次品質研究）、T7（比較換線前後）、T8 的處理時間數字，以及「資料管理套用的線畫參數趨勢」不在這一批，§7 逐項列出誰負責，需要你決定（開放問題 Q2）。

---

## 1. 全站規則（先定好，產線頁與其他頁都照用）

### 1.1 計算中與鎖定（解決 A、B 互相矛盾的鎖定規則）

規則一句話：**你自己按下去的動作才鎖整頁；因為換頁、換線自動觸發的計算只在那一塊轉圈；超過 1 分鐘的計算只鎖那個工具。**

| 類別 | 鎖法 | 適用（op 名 · 函式） |
|---|---|---|
| 使用者按下的短計算（通常 < 60 秒） | 整頁鎖（既有 `pg-controls.inert`）＋頂端「正在〔動作〕… 已等 N 秒（通常約〔時間〕）」 | 既有 `BUSY_OPERATIONS` 中除 `replay` 外全部；新增 `auto_golden`（`_auto_golden`，14.7 秒）、`upload`／`parse`／`save_snapshot`（`data_workspace` 的 `receive`／`parse_file`／`save_snapshot`，10 萬列 15–20 秒）、`source_bind`（`data_sources._source_action`，未量測）、`bw_convert`（只鎖按下那一下）、`line_evidence`（新 `_line_evidence`，§3.3） |
| 使用者按下的長計算（通常 ≥ 60 秒）與初次載入就會跑的計算 | **不鎖整頁**：只停用該工具自己的送出鈕與輸入欄；頂端同一條提示寫「正在〔動作〕… 已等 N 秒。可以先到其他頁，算完回來看結果。」 | `segview`（`_segview_run`，小波法 351.6 秒；連同方法與參數欄一起停用，避免結果和畫面上的設定對不上）、`api_test`／`api_pull`（`api_sources`，最壞約 120 秒）、`wiz_api_pull`（`_wiz_api_pull`）、`dataset_preview`（`_on_dataset`：沒有 `prevent_initial_call`，整頁鎖會讓程式一開就鎖住；只停用第①、②關的選單） |
| 換頁、換線、刷新自動觸發的計算 | **不鎖**；用該區既有的 `dcc.Loading` | `_run`（合併後的證據區，§2.3）、`_fleet_detail`、`_fleet_metrics`、`_home_metrics` |

- `wb.BUSY_LABELS = {op: (動作名稱, 通常時間文字或 None, page_lock: bool)}`，鍵集合等於 `BUSY_OPERATIONS`。只寫有實測出處的時間（上表括號），其餘 None（只顯示已等秒數），不編數字（Rule 12）。
- 彙總 clientside callback（`demo_app` 尾端）：注入 `BUSY_LABELS` 的 JSON；**只有 page_lock 為真的 op 忙碌時**才設 `inert`；提示文字取第一個忙碌中的 op；`setInterval` 每秒更新秒數，忙碌結束清掉計時器。
- `_run` 移除 `running=wb.busy_controls("replay")`，`replay` 從 `BUSY_OPERATIONS` 刪除（沒有其他擁有者；若既有測試列舉它，逐條在 commit 訊息說明）。
- **過期回應（已讀碼查證，未在瀏覽器實跑）**：dash-renderer 4.4.1（`.venv\Lib\site-packages\dash\dash-renderer\build\dash_renderer.dev.js`）的 requestedCallbacks 觀察者對同一 callback 的重複請求「給較新的優先」，並把執行中、等待中的舊請求自 `executing`／`watched` 移除（約 3187–3240 行）；舊請求回來時，executedCallbacks 在 `watched` 找不到就丟棄結果（約 2880–2890 行）。所以「計算中按上一頁或換線」最後顯示的是最新那條線。**伺服器端舊請求仍會算完（約 10 秒 CPU）**，見 §10 的 Rule 6 成本。瀏覽器煙霧測試仍要實測一次（§8.10）。

### 1.2 目前使用者（姓名只輸入一次）

- **頁首欄位**：`wb.shell` 的 `pg-topbar` 加「目前使用者」`dcc.Input(id="current-user", debounce=True, persistence=True, persistence_type="session", placeholder="姓名或工號")`，旁邊小字「自己填的名字，不是登入」。用 Dash 內建 persistence，不另寫雙向同步（Rule 2）。只記在這個分頁（Q1 選項 A）。
- **閒置自動清空**：沿用既有 `tick`（每 60 秒），加一個 clientside callback：第一次執行時在 `document` 掛 `click`／`keydown` 監聽記下最後操作時間；閒置 ≥ `wb.USER_IDLE_MINUTES`（暫定 30，等 Q1）且欄位有值 → 清空，頁首顯示「已閒置 30 分鐘，請重新填寫目前使用者」。
- **帶入規則**（純函式 `wb.prefill_value(current, previous, field)`）：欄位空白，或欄位值等於「上一位目前使用者」（代表沒人改過）→ 換成目前使用者（清空時也一起清空）；有人刻意改成別的名字 → 不動。理由、說明、門檻值、勾選框**一律不帶入**。需要 `dcc.Store(id="current-user-prev")` 記上一位（簡單性紅隊建議拿掉，不採：沒有它，換班或閒置清空後，各表單會留著上一位的名字，正是要防的冒名）。
- **一個帶入 callback** `demo_app._prefill_actors`：Input `current-user.value`；State `current-user-prev`、各欄目前值；Output（`allow_duplicate=True`）：
  - 靜態欄位：`event-actor`、`dm-actor`、`cw-actor`、`rv-v-actor`、`rv-actor`、`wiz-sg-actor`、`wiz-confirm-actor`、`wiz-api-by`、api_sources 的設定人欄（實作者依原始碼確認 id）。
  - 已掛在畫面上的動態欄位用 pattern `ALL`：`activate-actor`、`policy-actor`、`policy-line-actor`、`src-actor`、`src-rebase-actor`、`del-proc-actor`（新）。
  - 之後才產生的動態表單：產生它的函式多收 `actor` 參數（`_activation_panel` 原 `last_actor` 改由 `current-user` 提供；`activate-actor-last` 的寫入退場）、`_policy_panel`、`data_sources` 產生表單的 callback 加 State `current-user`。
- **精靈的清空 callback 不再把名字抹掉**（工程紅隊 must 8）：`_reset_wiz_confirm`、`_reset_wiz_stopgap` 加 `State("current-user","value")`（有預設值的參數，既有測試不改呼叫），清空時修改人／確認人＝目前使用者，理由、核對勾選、門檻值照舊清空。這取代停機門檻設計 T27「修改人不預填」：T27 防的是上一條線的殘值，這裡帶的是現在操作的人（Rule 7 擇此，列入 Q1 說明讓使用者知情）。
- **稽核照記**：所有寫入讀**表單送出當下**那一欄的值，不直接讀頁首。
- **補記名**：`_build` 呼叫 `create_process`、`build_model_for_process` 傳 `by=` 目前使用者；沒填照樣可建模（待啟用版本不是上線動作），紀錄「未具名」並小字提醒。`_np_create` 同。
- **修跨頁偷讀**：`_del_proc`、`_restore_proc` 不再 State `event-actor`，改讀各自確認框內的姓名欄（§1.3）。
- **已知取捨（寫進畫面說明）**：可分享網址用新分頁打開要重填名字；Chrome「複製分頁」會連名字一起帶過去。

### 1.3 危險動作

危險動作以**會執行寫入的按鈕 id** 定義（不以文字掃描，避免把導覽按鈕塗紅）：

| 動作 | 按鈕 id | 處理 |
|---|---|---|
| 移除產線 | `{"type":"del-proc","pid"}` | 現況沒有任何關卡 → `wb.danger_action` 兩步：先按「移除…」展開紅框（後果：「這條線會從首頁隱藏，未結的 N 件待辦會被關閉（關案原因：產線移除），之後還原產線這些待辦不會自動重開」）＋姓名（必填、已帶入）＋理由（**選填**；不新增必填要求）→ 紅色最終鈕「以 王小明 的名義移除 1號反應器」 |
| 這條線改回全系統預設、清除殘留設定 | `policy-line-reset`、`policy-line-clear` | 兩步紅框；姓名與理由沿用該區既有欄位 |
| 資料來源「重新開始收」、已綁定時改綁 | `src-rebase`、已綁定時的 `src-bind` | 兩步紅框；後果「舊資料流還沒評到的 N 列不再評」→ TF-3（324026c）起**第一次綁定也是兩步紅框**（後果：只顯示收進來的新資料、看不到綁定前那份資料的歷史、還沒評過的不補評、不能解除）；T-D2 的「沒綁時不紅」改掉（試用優先 A 第一段，`specs/TF-3.md` §11 D1）。 |
| 啟用為現役 | `{"type":"activate-model","pid"}` | **不再加一層**（已有姓名、理由必填，未驗證還要勾「我了解」）：按鈕改紅色、文字帶版本與名字「以 王小明 的名義把 v4 設為現役」，後果寫在按鈕正上方 |
| 套用／回退使用版本 | `rv-commit` | **不再加一層**（已是預覽→勾選→套用）：既有 commit-enable callback 依預覽改文字與紅色：「以 王小明 的名義回退到 r0」或「以 王小明 的名義套用 r2」 |

- 按鈕上的名字由一個 MATCH clientside callback 跟著姓名欄即時更新（只改文字，不碰資料）；姓名空白時最終鈕停用並寫「請先填姓名」。
- 不列為危險：認領、關案（可重開）、重開、儲存判斷規則數值（已有姓名、理由、稽核）、還原產線，以及所有只換頁的按鈕（「檢查與回退版本」「驗證／更換／回退使用版本」、步驟條「去回退」「去啟用」等）。
- 判斷規則**全系統值**儲存前，按鈕上方顯示「會影響 N 條線（另有 M 條線用自己的設定，不受影響）」（N、M 取 `assets_overview` 既有的 `n_line_stop_gap`），不塗紅。

### 1.4 做完一步自動捲到結果（沿用既有 `event-focus` 做法，Rule 11）

- 不新增全域點擊監聽腳本。把既有 `event-focus` 的 clientside 函式通用化成 `wb.autoscroll_js`，`demo_app` 對每個結果區各註冊一個 clientside callback：Input 該容器的 `children` 與 `pg-controls.className`；條件＝所屬畫面可見、不在整頁鎖定中、容器頂端不在視窗內 → `scrollIntoView({block:'start'})` 並 `focus({preventScroll:true})`。自動刷新不會改這些容器，所以不會亂捲。
- 結果區名單（也是 T-S1 的期望值）：精靈 `build-result`、`fwer-preview-result`、`golden-readout`；資料管理 `dm-upload-message`、`dm-parse-message`／`dm-preview`、`dm-save-message`、`dm-eval-message`、候選結果區、`rv-report-body`、`rv-plan`、套用結果；判斷規則儲存訊息；啟用結果區；`segview-status`；`np-status`；**產線頁 `line-evidence`、`window-detail`**；既有 `event-evidence`、`policy-scroll` 照舊。實際元件 id 以原始碼為準。

### 1.5 用語（一張表，但不碰被程式比對、已寫進存檔的字串）

- 單一來源 `wb.TERMS`（舊叫法、畫面白話、一句說明）與 `wb.BANNED_VISIBLE`（禁止詞正規式）；工程師用的「用語對照」收合區放在監控設定頁最下方（`pg-glossary`，掃描排除）；`docs/operator_manual.html` 的詞彙表同步。逐詞對照沿用 `design_B.md` §1.2，以下是本定稿的改動：
  - **#28 不改**：「工作區 rN」保留，統一寫成「**工作區版本 rN**」並在對照表說明「在資料管理驗證後套用的版本」。理由：`workbench.version_cells` 以 `startswith("工作區")` 決定橘字標示；`monitor` 寫進待辦檔的證據標籤是「工作區 rN（原模型）」；舊待辦會一直顯示舊字。改名要先改成鍵值判斷並處理舊紀錄，成本高、收益小（Rule 2）。A 的時間軸一律寫「工作區版本 rN」。
  - **儀表與參數擇一：用「參數」**（「製程參數」「主因參數」），沿用 `direction_text` 與 B 的 TERMS（Rule 11）。有位號對照時寫「主因參數：TIC-205（資料欄 xmeas16）」。A 的「主因儀表」「和其他儀表的關係」一律改「參數」；「可在 tags 對照檔設定」改「可請工程師設定位號對照」。
  - 監控對象叫「產線」還是「製程」：等 Q3；本定稿的新字串一律寫「產線」。
  - 禁止詞**不收單一字母**（X、Y、z 會誤中單位、檔名、位號、使用者取的名字）；只收有語境的寫法，例如「X 參數」「實際 Y」「Ŷ」「golden」「campaign」「SPE」「T²」「GSI」「G1／G2／G3」「conformal」「Holm」「re-entry」。每一條要有變異測試：故意加回一處要紅；用 `xmeas16`、`Y型閥`、單位 `m³/h` 當正常文字時不能紅。
  - 新增禁止詞（防舊說法回來）：「產線明細」「製程明細」「異常證據頁」「查看異常證據與完整趨勢」「才會記錄持續告警待辦」「持續告警會建立事件」「不建立正式告警」。（待辦卡上的「查看異常證據」按鈕仍存在，不列禁止。）
- **被程式比對或已寫進存檔的中文字串不改字面**。G5a 動工前先盤點：`frontend/`、`src/` 中與中文字面比對的地方（`startswith(`、`== "`、`in (`、`"…" in`；已知 `workbench.version_cells`、`activation.py` 比 `basis == "持續告警"`、`demo_app._wizard_build_*` 一帶比對「沒有可延長」、`ingest` 比對 notices），以及會寫進 JSON 的字串（待辦證據 label、稽核理由、歷程）。要改畫面說法的，先改成以鍵值判斷、畫面另外對照，並補變異測試。deploy 層錯誤訊息若要改，逐條列出並附對應的 `pytest.raises(match=...)` 測試。掃描測試排除已存紀錄的原文，也斷言不回寫既有 JSON。
- 批次工具（`batch_wizard`、`batch_onboarding`、`batch_analysis`）的字串**併到 P2-4**（T6 本來就排在那裡，免得改兩次）；在那之前掃描測試明列排除這三個檔，排除清單寫在測試裡。

---

## 2. 產線頁（P1-5）

### 2.1 結構

```
側欄（不變）：製程監控｜告警待辦｜監控設定｜資料管理｜歷史分析   （「製程」字樣等 Q3）
首頁（全廠總覽）──點一條線──▶ 產線頁
產線頁頁首：「產線：1號反應器　● 需要確認」　〔趨勢與異常〕〔待辦（2）〕〔模型與版本〕
   ├─ 趨勢與異常 ＝ 原 fleet（延後摘要、告警列、資料來源、模型資訊）＋ 原 results（完整時間線、點段下鑽、品質圖、換線回來判定）
   ├─ 待辦       ＝ 原 events 畫面，篩選鎖在這條線
   └─ 模型與版本 ＝ 原 history 畫面 ＋ 版本時間軸 ＋ 步驟條
```

- 「待辦」「模型與版本」仍是原本的 `scr-events`、`scr-history`（不搬元件），只是多了同一條分頁列與網址。
- `scr-results` 移除，`_results_view()` 的元件移進 `scr-fleet`（`fleet-detail` 之後）；`← 製程監控`（`btn-results-home`）刪除。`← 全部產線`（`btn-fleet-home`）保留。
- **本批不做**：「資料」「比較兩段時間」分頁、「監控設定縮成新增產線」、全站目前產線帶進監控設定與資料管理（列入 Q2）。
- 同一條線切換分頁時，側欄固定亮「製程監控」、頁首標題用產線名稱：`_shell_state` 多收 `evt-product`、`hist-proc`（有預設值），`page_state` 有線就當產線頁處理。

### 2.2 四種線在合併頁怎麼畫（解決重複 `bound_panel` 與重複 id）

`fleet.line_detail_data(..., with_timeline: bool = True)`；正式畫面一律 `with_timeline=False`（延後模式）：不呼叫 `score_timeline`、`live_realtime`，摘要欄位全部取自這條線的 asset。

| 線的種類 | 上方（`_fleet_detail` → `detail_panel`，延後模式） | 下方證據區（`_run`） |
|---|---|---|
| 靜態（有現役模型） | 延後摘要、告警列（含主因卡，§3.3）、資料來源卡、模型資訊 | 完整時間線、品質圖、換線回來判定（§2.4） |
| 即時資料流（`asset.stream`） | 同上 | `_live_result`（自動監控已存的分數） |
| 套用線（工作區版本，沒綁來源） | 延後摘要（取 asset）、**告警列**（新增：`demo.model_history(...)["incidents"]`，含主因卡；主因卡不畫趨勢並指路到那份驗證報告）、資料來源卡；**不畫 `bound_panel`** | `_workspace_result` → `bound_panel`（**只此一份**） |
| 套用線＋綁了來源（D2b） | 同上一列，**另外畫 `bound_panel`**（因為證據區走 `_live_result`、不會畫它） | `_live_result` |

- 規則：`bound_panel` 在合併頁**恰好一次**；`{'type':'ui-validation','pid'}`、`{'type':'rv-bound-export','id'}` 不重複。T-U16 對四種線各渲染一次（`fleet-detail` 輸出＋`run-status` 輸出，一起走全樹），斷言 id 不重複。
- `detail_panel` 移除 `open-model` 按鈕（兩處）與「查看與處理此製程事件」（由分頁取代，同一頁不放兩個去待辦的鈕）；`_open_model` 函式與其 callback 刪除。
- 沒有現役模型的線：證據區寫「這條線還沒有現役模型，沒有可看的趨勢；請到『模型與版本』分頁建立或啟用。」
- 精靈 ⑤「查看健康指標」（`_built_results`）：回 `(bundle, "fleet", pid)`；**上方摘要標題寫「現役 v3」，證據區標題寫「待啟用 v4 的試算（上方摘要是現役 v3；啟用前首頁與待辦不用這個版本）」**。同頁換線再換回 → 改回現役（T-U13）。

**延後摘要的單線 asset（不再每次評全廠）**：`demo.assets_overview` 加關鍵字參數 `only: str | None = None`（預設行為不變）；給值時在逐線迴圈前只留這條線，且**不呼叫 `storage.remember`**（保守，避免只看一條線時改到身分紀錄）。`line_detail_data` 延後模式改呼叫 `fleet_overview(..., only=pid)`。T-U19：三條線時 `_score_current` 只被呼叫一次，回傳的 asset 與全廠版本對這條線逐欄相同。此函式 P1-6 C1、G3（排序）也會改 → 排在 C1 之後。

### 2.3 證據區只算一次、不鎖整頁、切回分頁不重算

- **保留 `_run` 本體**（簽名與回傳四元組不變，30 處測試照舊呼叫 `ui._run("results", …)`），只把條件改成 `screen not in wb.LINE_SCREENS`（`LINE_SCREENS = ("fleet","results")`，`results` 只為相容）。
- **Dash 註冊改成薄包裝** `_run_view(screen, bundle, name, window, last=None)`：Outputs＝`_run` 的四個＋`run-key.data`（新 `dcc.Store`）；**沒有 `running=`**（§1.1）。
  - `screen` 不在產線頁 → 五個都 `no_update`（不清空；畫面隱藏著）。
  - `key = wb.run_key(bundle)`（`process_id`、`bundle_path`、`dataset`、`model_id`、`offline_binding` 排序後的 JSON）。`last` 的 key 相同且算於 5 分鐘內 → 全部 `no_update`（切回分頁、上一頁回到同一條線不重算）。
  - 否則呼叫 `_run`，狀態區外面包一行小字「這份結果算於 10:05（5 分鐘內回到這條線不重算）」，`run-key` 寫 `{key, at}`。
- **導覽只在 bundle 真的變了才寫**：`_open_line`、`_fleet_select`、`_sync_url` 加 `State("bundle-store")`（有預設值），算出的 bundle 與目前相同 → `bundle-store` 輸出 `no_update`。
- **點段下鑽不對到過期結果**：`_detail` 加 `State("run-key")`、`State("bundle-store")`（有預設值）；兩者的 key 不同（新的回播還在算）→ 回「這條線的結果還在計算，算完再點」，不下鑽。
- 證據區每塊既有的 `dcc.Loading`（`run-status`、`timeline`、`ymap`、`window-detail`）照用；計算中舊圖被遮住，不會看到別條線的圖。
- `_run` 的狀態區刪除「前往此製程的告警待辦」（分頁取代）。
- 圖軸時區（原 B 的 R2 後半）：`_timeline_fig` 與品質圖橫軸改 `cw.axis_time_title(...)`，與頁面「資料未標時區」一致（T-V7）。

### 2.4 換線回來判定在合併頁的位置（與 P1-6 對帳）

- 正式畫面只剩**一份**換線回來區塊：在 `_run` 的狀態區，呼叫 P1-6 A3 之後的**完整版** `wb.reentry_block(tl, fwer_on=…, incidents=…, monitor_status=…)`，參數值與 P1-6 在 `fleet._realtime_view` 傳的完全相同（實作者以函式名對照 A3 的 commit 取得）。延後摘要不放 `reentry_block`，但**照樣顯示 P1-6 C1 的「換線回來觀察中」**（asset 的 `reentry_watch` 或 `reentry_watch_error`）。
- 因此 L1 排在 P1-6 **A2、C1、A3 之後**。
- 新測試 T-U18：synthetic A→B→A 線，以正式畫面組合（延後的 `detail_panel` ＋ `_run_view` 的狀態區）渲染，「換線回來的那一段」恰好出現一次、含待辦欄，判定與 `score_timeline(...)["reentries"]` 相同；摘要含 C1 觀察提示（0 窗情境）。
- P1-6 的 T-R14 仍走 `with_timeline=True` 的相容路徑，會繼續綠燈但正式畫面不再用這條路（Rule 9 風險）。處理：L1 的 commit 訊息與 devlog 寫明「T-R14 現在只守相容路徑；正式畫面的意圖由 T-U18 承接」，並列入**待清理**：W 走查之後的清理批把 `with_timeline=True` 預設路徑、`fleet.realtime_figure`、非延後版 `_realtime_view` 與 `"results"` 舊名一起移除，T-R14 改成測合併頁或刪除（屆時逐條說明）。不寫「不改對方測試」就結案。

### 2.5 每 60 秒刷新（不再整塊消失 10–18 秒）

- `tick` 從 `_fleet_detail` 的 Input 移除。新增 `_fleet_tick`（不在任何 `dcc.Loading` 內）：Input `tick`；State `screen`、`fleet-line`、`fleet-detail-sig`；在產線頁時呼叫新純函式 `fleet.line_signature(registry, incidents, workspace_dir, models_dir, pid)`，與上次不同才寫 `fleet-detail-sig`。`_fleet_detail` 改以 `fleet-detail-sig` 為 Input。
- `line_signature` 只讀不算：這條線的登錄紀錄（含 `current_model_id`）、工作區使用版本的 binding id、這條線的待辦（id、狀態、嚴重度、`last_seen_ts`）、`monitor.status(...)["lines"]` 中這條線的上次執行紀錄（排程開了新待辦或收了新資料就會變）。`monitor.status` 的成本與鍵名 **NOT VERIFIED**，實作者先量；超過 0.2 秒就改讀這條線的監控狀態檔修改時間。
- `fleet-detail` 的 `dcc.Loading` 設 `overlay_style={"visibility":"visible","opacity":0.6}`、`delay_show=500`：真的有新資料要重畫時，舊內容半透明留著，不會整塊消失。
- 資料沒變時 `_fleet_detail` 根本不會被觸發，展開的「模型資訊」不會被收起（T-U12）。
- `_fleet_metrics`（「切換其他產線」清單）維持每 tick 算全廠（既有行為，不是新增成本），另多一個輸出 `fleet-next.children`：依首頁同一排序鍵（G3 之前用 `wb.overview` 現有排序，G3 之後改 `wb.line_priority`）找出目前這條線之後下一條「需要確認或待確認」的線，畫「下一條需要確認的產線：2號反應器 →」（id `{"type":"fleet-open","pid":…}`，沿用 `_fleet_select`）。沒有下一條就不畫。

### 2.6 網址與上一頁（`dcc.Location`）

沿用 `design_A.md` §2.2、§3.1 的機制（隔離探針已驗證，工程紅隊讀碼認可）：

| 畫面 | 標準網址 |
|---|---|
| 首頁 | `/` |
| 產線頁・趨勢與異常／待辦／模型與版本 | `/?line=<pid>`／`&tab=events`／`&tab=versions` |
| 全廠待辦、監控設定、資料管理、歷史分析 | `/?page=events`／`settings`／`data`／`analysis` |
| 流程頁 | `/?page=wizard`／`segview`／`batchquick`／`batchwiz` |

- 唯一寫網址的 callback `_sync_url`（Inputs：`url.search`、`screen`、`fleet-line`、`evt-product`、`hist-proc`；State：`wiz-proc`、`bundle-store`；Outputs 含 `url.search`、`screen`、`fleet-line`、`evt-product`、`evt-scope`、**`evt-filter`、`evt-query`**（從網址回到待辦時與 `_events_for_line` 帶線行為一致）、`hist-proc`、`bundle-store`；`prevent_initial_call="initial_duplicate"`）。狀態→網址相同就 `no_update`，不推重複歷史。
- 網址鍵用英文短字（畫面看不到；中文鍵會被編成一長串 %E7…）。
- 壞網址：`line=` 找不到 → 首頁＋「找不到這條產線：<pid>。可能已被移除或網址打錯；已移除的產線可到監控設定查看與還原。」；`page=wizard` 但沒有進行中的精靈 → 監控設定。
- 分頁列 `wb.line_tabs(pid, name, status, n_todo, active)`，由 `_line_tabs` 產生：名稱讀 `AssetStore.get_process`；待辦數直接數 `IncidentStore` 這條線的 open＋ack；**燈號只取 `_fleet_detail` 已算好的 asset**（`_fleet_detail` 多輸出 `line-asset` Store：`{pid, status, health}`），pid 不同或沒有就不顯示燈號。**不得另跑 `assets_overview`**（T-U9 以 monkeypatch 拋例外鎖住）。
- 分頁按鈕 id：趨勢 `{"type":"line-tab","pid"}`（加為 `_open_line` 的 Input）；待辦 `{"type":"ui-events","pid","source":"tab"}`；版本 `{"type":"ui-history","pid","source":"tab"}`。`_events_for_line` 加 `State("screen")`（有預設值）：從「模型與版本」分頁切到「待辦」時篩選設「全部紀錄」（主管看歷史；取代 B5-1 的按鈕）。
- 直接開 `?line=P` 時，首頁的初次 callback 仍會先跑一輪（約 0.55 秒 × 靜態線數），列入風險，不另處理。
- （實作註記）L2 依 docs/handoff/specs/P1-UI-L2.md 實作；與本節不同處（壞網址留在網址列不改寫、已移除的線改開「模型與版本」、line-asset 帶 pending 不帶 health、燈號只在趨勢分頁、三個分頁的頁首標題一律 TITLES["fleet"]、產線名稱在分頁列）見規格 §0.1。

### 2.7 版本時間軸與步驟條（L4）

- `wb.version_timeline(models, bindings, *, current_model_id, head_binding_id)`：照 `design_A.md` §3.4，用語改為「工作區版本 rN」；目前使用那一列標「← 目前使用」。
- `wb.lifecycle_steps(...)` **第一版不算次數**（簡單性紅隊；A 自己把欄位對應標了 NOT VERIFIED）：五顆帶這條線過去的按鈕，加上能從現有紀錄判斷的兩種狀態「有待啟用版本 v4」「目前使用工作區版本 r2」。
- `_open_step`：照 A §3.4（檢查、新模型、比較、驗證、啟用／回退）；檢查步預選模型的 Dropdown 值能否保留 NOT VERIFIED，不行就只切模式並在步驟條寫「請在『已保存的連續模型版本』選 v3」。
- `_history_body` 插入步驟條與時間軸；`← 監控設定`（`btn-hist-home`）刪除（分頁列與上一頁取代）。

### 2.8 被移除的頁面與按鈕 → 要改的字串（L1 動工前逐條確認，commit 訊息附清單）

| 被移除或改名 | 引用它的地方（HEAD f0d2ddf，grep 結果） | 改成 |
|---|---|---|
| 「異常證據」整頁、「產線明細／製程明細」頁名 | `demo_app.py` 174（首頁說明）、1937、1940、2019、2073、2077（啟用結果「首頁、產線明細與異常證據」）、954（即時線說明）；`fleet.py` 277、440、459–460；`workbench.py` 26、30（`TITLES`）、334、337、464、788、1135–1136、1143 | 「首頁、產線頁」；分頁名「趨勢與異常」「待辦」「模型與版本」 |
| 「查看異常證據與完整趨勢」（`open-model`） | `fleet.py` 416、430；手冊 75、80、163 | 刪除；手冊改「產線頁的『趨勢與異常』分頁」 |
| 「前往此製程的告警待辦」「查看與處理此製程事件」 | `demo_app._run` 狀態區；`fleet.detail_panel`；手冊 77 | 刪除；手冊改「產線頁的『待辦』分頁」 |
| 「開啟證據頁回播歷史」「開啟結果會記錄持續告警事件」等舊行為 | 手冊 59、80、94、163、215 | 依現行行為改寫（見 §5 V16） |

docstring 與註解不在範圍。

---

## 3. 從待辦到參數（P1-8，L3）

### 3.1 資料層（描述用數字，不是判斷）

- `episodes.direction_of(mean, std, X, column, *, variable, data_column=None)`：既有 `{"variable","z","text"}` 之外加 `column`、`data_column`、`value`（這段有效值平均）、`normal_mean`、`normal_sd`（模型保存的 `mspc_.mean_`／`std_`，原單位），4 位有效數字；z 算法不變。
- **擇「開案時存」不擇「畫面當下算」**（簡單性紅隊建議後者，不採）：(1) 待辦存的主因名稱已套用位號對照，畫面無法可靠地反查回資料欄；(2) 當下算要每次載入模型；(3) 存下來的 value 與 z 出自同一次計算，T-I1 才能保證兩個數字不各說各話。代價：待辦檔 `direction` 多 5 個**選填鍵**，舊紀錄沒有就照舊顯示（T-I7）。這是資料格式的加法變更，L3 紅隊必須審。
- 呼叫端列全（工程紅隊）：`demo.window_detail`（demo.py 約 885）、`monitor._workspace_detail`（約 805）、`monitor._window_body`（約 1120，多傳 `data_column=(scorer.get("feature_map") or {}).get(raw, raw)`）。
- `direction_text`：保留現有開頭（既有測試斷言），有原單位數字時接「（這段平均 152.3 kg/h，正常約 120.1）」。**單位**：自家資料版本有宣告單位就附上（取得函式由實作者在 `workspace_datasets` 找，NOT VERIFIED）；示範資料沒有單位就寫「（未宣告單位）」。
- `demo.variable_trend(name, data_column, start, end, *, pad_rows, max_points=400)`：照 A §3.5；`st-…` 資料流只用 `workspace_datasets.stream_rows`（超出範圍行為 NOT VERIFIED，先用資料流長度截）。**實作者用最大的自家 Excel 資料版本實測耗時**並寫進完成報告；超過 3 秒就改成只讀需要的那一欄，做不到就照實揭露。

### 3.2 畫面

- `wb.instrument_card(item)`：主因參數、偏高或偏低、偏多少（§3.4 文字）。資料取待辦**已存的** `top_cause`／`direction`／`top_contributors`，不重算。
- `fleet.variable_trend_figure(trend, direction)`：數值線；有正常平均與波動時加「正常平均」虛線與淡底，**圖例寫「正常時大多數資料的範圍（平均 ± 3 個正常波動，不是規格界限）」**；最嚴重那一段淡紅底；主因 |z| < 1（隱性偏移）時圖上加註「曲線在範圍內，但它和其他參數的關係變了」。
- `_event_evidence_view(incident_id)`（待辦卡與產線頁共用），由上而下：主因卡 → 參數趨勢（依最嚴重證據的 `source_mode`：static 用 `evidence["dataset"]`／`p["dataset"]`；stream 用 `stream_dataset_name(stream_id)`；workspace 不畫，主因卡照顯示並指路到那份驗證報告）→ 一起偏的參數前 5 名（「在前 5 名中的占比」，不顯示原始分數）→ static 品質種類或舊待辦沒有 `top_contributors` 時沿用既有 `window_detail` 重算（既有測試不變）。
- 面板底部加「到待辦處理 INC-0007」（產線頁，id `{"type":"ui-events","pid","source":"inc:INC-0007"}`；`_events_for_line` 遇 `inc:` 前綴就把 `evt-query` 設成這個編號、篩選設「全部紀錄」）；待辦頁上則加「回到 INC-0007 的卡片」（clientside 捲到 `evt-card-INC-0007`；`wb.event_list` 的卡片加這個 id）。現場紅隊指出面板放在清單最上方、看完要捲回去找卡，這兩顆按鈕解決它。
- 產線頁告警列 `fleet._alarm_history_view`：每件加主因卡的一行、「偏移肇因」改「主因參數」、按鈕「看這個參數的趨勢」`{"type":"line-evidence","id":iid}`；新 callback `_line_evidence`（Input 這些按鈕與 `fleet-line`；op `line_evidence` 整頁鎖，因為是使用者按的；換線就清空）。空清單文字改「這條線目前沒有待辦。待辦由自動監控開立，看這一頁不會新增待辦。」
- 點段下鑽 `_detail`：一般檢視加 `direction_text` 與同一張趨勢圖；**時段用資料時間顯示**（「09:00～10:00 這一段」，沿用 `incident_time`／`shown_time` 的時區規則；列號只在工程師視圖）；`_run` 的「② 最嚴重」那行同樣改用資料時間。錯的提示「切換導覽列的『工程師指標』」改「展開上方『判讀顯示與門檻試算（選用）』，選『工程師指標』可看完整數字與參數排行」（原 B 的 R4，只由這裡修）。`window_guidance` 的「…並前往告警待辦」改「…到這一頁上方的『待辦』分頁處理」（原 B 的 R5 改為改文字，不加按鈕；分頁已在同一頁上方）。

### 3.3 套用線

告警列照樣有主因卡（主因、偏高或偏低）；**不畫趨勢**，寫「這件依資料管理的驗證報告開立，報告的列號是報告內的列號，這裡不拿別的資料畫圖；逐段證據請到『模型與版本』分頁的使用版本查看」。從總覽到這裡 2 次點擊（首頁 → 產線頁 → 看這個參數）；**趨勢圖對這類線做不到**，列入 §7 與 Q2。

### 3.4 文字草稿

- 「主因參數：TIC-205（資料欄 xmeas16）」；沒有位號對照時只寫欄名並小字「可請工程師設定位號對照」。
- 偏高：「偏高：這段平均 152.3 kg/h，正常約 120.1，高了 32.2（約 3.2 個正常波動）」；偏低同理。
- 不明顯：「數值本身沒有明顯偏高或偏低（這段平均 121.0，正常約 120.1，約 0.1 個正常波動）。異常在於它和其他參數的關係改變——每個參數都還在正常範圍內也可能發生，這正是本系統要抓的情況。」
- 舊待辦：「偏高約 3.2 個正常波動（這件是較早開立的待辦，沒有保存原單位的數字）」。
- 圖下：「顯示最嚴重那一段的前後各 10 段。曲線在範圍內不代表沒事：系統看的是幾個參數之間的關係。」
- 品質種類：「這件是品質量測偏移，不是單一參數偏移；請看下方品質證據。」

> 實作註記（L3，2026-10-14）：(1) §3.1 的「4 位有效數字」改為依正常波動決定位數（存到波動的千分之一、畫面顯示到百分之一；最多 4 位小數、存檔 5 位；數值很小時改用有效位數）——平均大、波動小的參數用 4 位有效數字會寫出「高了 0（約 1.4 個正常波動）」，且待辦檔的數字事後補不回來。(2) §3.2「曲線在範圍內」只看最嚴重那一段、且那一段確實全在範圍帶內才寫；有點超出時改寫「這段平均沒有明顯偏離正常，異常在於它和其他參數的關係改變」；其他產品的時段灰底並註明範圍帶不適用。(3) 單位不存進待辦，顯示時查（資料流用 `ingest.SourceCatalog.stream_units`）。(4) §3.3 套用線指路暫沿用「資料管理 → 驗證與使用版本」，L4 完成後改指「模型與版本」分頁。細節見 devlog 2026-10-14。

---

## 4. 首頁排序、建模失敗不留空殼（G3）

### 4.1 排序（`wb.line_priority(asset)`，首頁、產線卡、「下一條需要確認」共用）

1. 分組：需要確認（紅燈）→ 無法判斷／過期 → 待確認（最後一段單次超標）→ 綠燈但有未結待辦 → 待建模／待啟用 → 綠燈且沒有未結待辦。
2. 同組內：**有「待認領」的排在只有「處理中」的前面**（沒人接的先看）→ 未結待辦最高嚴重度 → 未結件數 → 健康度低的在前 → 名稱。
3. 待辦數讀不到（`active_incidents is None`）：排在該組最前並寫「待辦數讀不到」，不當成 0。
- `demo.assets_overview` 在既有計數迴圈旁多給 `active_open`（待認領件數）、`active_severity`（open＋ack 的最高嚴重度）；只加欄位，排在 P1-6 C1 之後。
- 首頁說明改「排序：需要確認 → 無法判斷 → 待確認 → 有未結待辦 → 待建模 → 其餘；同類先看沒人接的，再看嚴重度與件數」；每列「處理待辦 (n)」旁加「最高：嚴重」「1 件沒人接」。
- 「無法判斷」排在「綠燈但有待辦」之前（原 Q-B3，設計者裁定不送使用者：無法判斷＝監控失效、不知道好壞，比已有人追的待辦更需要先看；畫面已寫出排序規則）。

### 4.2 建模失敗收回新建的產線

沿用 `design_B.md` §4（盤點 S1–S10、`demo.discard_new_process` 的防呆與動作、`_build` 在 S3–S6 每個失敗出口收回），以下為本定稿的修改：

- 已移除清單**不另列一行**（原 Q-B4 拿掉，簡單性紅隊）：原因直接寫在該列「建模沒有完成，系統收回（同一次精靈第 2 次嘗試）」。
- 稽核理由帶「同一次精靈第 N 次嘗試」（`wiz-proc` 記嘗試次數），讓「寫入、清除、寫入、清除」看得出是同一次重試（工程紅隊）。
- 失敗訊息改寫：S3 原文「可到監控設定設定後，再從製程清單按建立監控基準」會指向已收回的線 → 改「這次沒有留下產線（剛建的已收回）。請修正上面的問題後再按一次建立模型」；並寫明「重試會用新的內部代號（畫面名稱不變）」。
- 不採「重試時還原上一條」（簡單性紅隊建議）：還原與收回會在稽核再多兩筆，而且要判斷「上一條是不是同一次精靈建的」，比換新代號複雜；代號跳號只在內部，畫面名稱不變。
- 收回本身失敗時照實寫「產線已建立但沒有模型，請到監控設定移除」，不吞錯。

---

## 5. P0／P1 畫面殘留（G2，測試編號改用 T-V，避免與 P1-6 的 T-R 撞名）

沿用 `design_B.md` §6 的核對結果，以下為定稿的歸屬：

| # | 內容 | 定稿處理 | 批次 |
|---|---|---|---|
| V1 | 回退到內容相同的快照仍多一個版本號 | 照 B 的 R1（`prepare_change` 比 `kind`、`id`、`role`；選單停用並標示） | G2（**排在 P1-6 A1 commit 之後**：A1 正在改 `replay_workspace.py` 與 `tests/test_replay_workspace.py`） |
| V2 | 4 張圖時間軸沒測試 | 只補測試，實作者用變異確認會紅 | G2 |
| V3 | 卡片「開案：」等仍印原始 UTC 字串 | 照 B 的 R3 | G2 |
| V4 | 「切換導覽列的工程師指標」 | 移到 L3（只由 `_detail` 那裡修一次） | L3 |
| V5 | 時段明細寫「前往告警待辦」沒有按鈕 | 改文字指向「待辦」分頁（§3.2） | L3 |
| V6 | 側欄、頁首「尚未連接現場資料」 | 照 B 的 R6 | G2 |
| V7 | 處理中沒有「改由我負責」 | 照 B 的 R7（姓名取 `event-actor`，已帶入） | G2 |
| V8 | 新增產線沿用上次資料版本 | 照 B 的 R8 | G2 |
| V9 | 第②關通用說明對自家資料仍顯示 | 照 B 的 R9 | G2 |
| V10 | 量測極限勾選框改時段後仍可見 | 照 B 的 R10 | G2 |
| V11 | 效益估算輸入框改了沒反應 | 照 B 的 R11（先拿掉，P2-5 再接回） | G2 |
| V12–V15 | 已修或只需走查 | 併入 W | W |
| **V16（新）** | 會誤導「會不會開待辦」的舊說法 | 逐句改成現行行為：`fleet._alarm_history_view` 空清單文字（§3.2）；`demo_app` 啟用結果「回播現役版本時，持續告警會建立事件」→「待辦由自動監控開立；看產線頁不會新增待辦」；`replay_workspace.bound_panel` 的「不建立正式告警」→「看這一頁不會重新評分；自動監控會依這份報告開待辦（標『離線回播・效能未驗證』）」；手冊 80、163 同步。禁止詞加入這三句舊說法 | G2（`fleet._alarm_history_view` 那句若 L3 已改寫則以 L3 為準） |

---

## 6. 重選與下一步（G4，原 B5；設計 A 已確定不做，由本批接下）

| 編號 | 任務 | 改動 |
|---|---|---|
| B5-1 | T2、T8 | **不做按鈕**：由產線頁「待辦」分頁取代；「從版本分頁進待辦時篩選設全部紀錄」由 §2.6 處理（L2） |
| B5-3 | T4 | `data_workspace.register` 的 `columns`：重讀欄位時保留與新欄位清單的交集（不再一律清空）；新檔表頭與某份已存資料版本**完全相同**時，帶入那份的欄位角色、參數、**單位、無效值代碼**，橘字「已從〈資料版本標題〉帶入欄位設定，請逐欄核對」，仍要勾核對才能保存 |
| B5-4 | T5 | `dm-last-report`、`dm-last-candidate` 兩個 Store；`candidate_catalog` 在剛完成的那份或唯一一份時自動選上；`replay_workspace.catalog` 自動選剛建的候選並帶入它用的資料版本 |
| B5-5 | T4、T5 | 結果訊息內放「下一步」按鈕（切 `dm-action` 並帶入剛產生的物件，再由 §1.4 捲過去）；**檢查完成另有「逐段看是哪個參數」**：切到「驗證與使用版本」並預選這份檢查報告，沿用那裡既有的逐段下鑽。前提「驗證模式的逐段下鑽能顯示檢查報告的參數排行」NOT VERIFIED，實作者先查；不成立就停下回報，列入使用者裁決，不自行擴大範圍 |

- 帶入單位與無效值代碼：簡單性紅隊建議交使用者裁決，**不送**：P0-11 Q1 已裁定「預先帶入預設代碼、由匯入者核對」；同一來源上一次的宣告比通用預設更可靠，仍要匯入者逐欄核對並勾選，符合「由匯入者宣告」。
- T4「單位要宣告兩次」（資料單位與模型訓練單位）：維持不改（契約核對，B §7 理由）。
> 實作註記（G4，2026-10-14）：B5-5「逐段看是哪個參數」的前提查證不成立——驗證區的逐段下鑽只對工程驗證報告，內容是各參數原始曲線與 JSON，沒有參數排行（見 `docs/handoff/specs/P1-UI-G4.md` §2.6）；本批未做。使用者 2026-10-14 裁決 G4-1 選 B：另開 UI-G4b（檢查報告加「看單一時段的參數排行」，沿用 `demo.window_detail`，動工前先補設計與規格）；在 UI-G4b 完成前，W 走查時 T4「報告看不到是哪個參數」照實計 1 項死路。B5-3 只比對本批之後保存、記有表頭的資料版本（使用者裁決 G4-2 選 A：舊版本不補）；帶入後重讀欄位，只要帶入的參數還在，核對勾選框就留著，API 存檔也守同一個關卡。B5-4 的驗證區自動帶入照設計只對候選；「下一步：保留原模型，驗證」由按鈕直接帶入那份檢查報告。
> 實作註記（13a UI-G4b，2026-10-14）：G4-1 選 B 已落地（設計 `docs/handoff/designs/p1/uiflow_G4b_design.md`，經 2 位獨立紅隊修訂）。不切到驗證區，而是在資料管理「已保存的檢查報告」裡加「看單一時段是哪些參數偏了」：點報告健康度圖上的點，或從下拉選一個時段（持續觸發的排在最前面），下方顯示這個時段的時間與原檔列、檢查當時的判定（照報告存的，不重算）、主因卡（主因參數、偏高偏低；隱性偏移寫「關係改變」）、主因參數在這個時段前後的趨勢、一起偏的參數前 5 名與占比，結尾一句「看完之後怎麼走」。排行與主因用產線頁 `demo.window_detail` 裡面的同一組函式（以報告存的分數重建 `WindowScore` → `build_alarm_event(...).top_contributors`＋`direction_of`，與 `monitor._workspace_detail` 同一做法），**不呼叫 `window_detail` 重新評分**——這是與裁決紀錄字面「沿用 `demo.window_detail`」不同之處（Rule 7 擇一）：結果逐項相同（`tests/test_report_window_g4b.py` T-PR2 釘住），等待從部分資料的 18–37 秒降到 0.5 秒內，也避開 `window_detail` 的改名衝突。時段對資料用原檔列號 `source_rows` 逐筆核對（報告的 start／end 是生產段內位置，不能拿來對資料）；資料版本或封存模型被改、讀不到、對不上時照實說、不顯示排行。只有觸發的時段才算排行；同分時不點名主因。**T4「報告看不到是哪個參數」的死路已解**（行為驗證者在隔離複本以瀏覽器走過 T4）；W 走查仍照實數計。尚待 W 判斷：同一報告畫面三種時間寫法要不要統一、觸發時段多時要不要「主因彙總」（G4b 設計 §8-3、§8-14）。

---

## 7. 8 個任務對帳（報告 §4.1：重選 12、死路 15；依 HEAD 讀碼歸屬，W 走查以實數重算）

| 任務 | 報告 重選／死路 | 項目 | 負責 |
|---|---|---|---|
| T1 交接看盤 | 1／2 | 重選：證據頁返回回首頁、再選線；死路：返回掉回首頁；時段明細寫「前往待辦」卻沒按鈕 | L1（合併、無證據頁）＋L2（上一頁）；L3（V5 改文字指向分頁） |
| T2 處理告警 | 1／2 | 重選：待辦空清單要回首頁重選（P1-M3 已由自動監控開待辦，大致消失；「查看與處理此製程事件」空清單由分頁取代）；死路：稽核頁連不到待辦、告警列不能點 | L2（分頁）；L3（告警列「看這個參數」「到待辦處理」） |
| T3 從零建線 | 0／1 | 資料管理沒有建第一個模型的入口 | **已修**（P1-M4）；G3 空殼收回 |
| T4 舊模型檢查新 CSV | 1／1 | 重選：每月重選參數與單位、重讀欄位清空；死路：報告看不到是哪個參數、沒有下一步 | G4（B5-3、B5-5；B5-5 的逐段下鑽前提 NOT VERIFIED） |
| T5 基準更新→啟用→回退 | 4／1 | 重選 (1) 檢查報告、(2) 候選、(3) 資料版本、(4) 模型角色（(4) 已由 P0-10 修）；死路：檢查完沒有下一步 | G4（B5-4、B5-5）；L4（步驟條從正確的起點出發） |
| T6 批次品質研究 | 3／4 | 簡易設定切九步精靈要重填、結果不進首頁與待辦、只能選示範資料等 | **P2-4**（不在本批） |
| T7 比較換線前後 | 1／1 | 從產線頁出發要重選資料源；看完沒有下一步 | **沒有負責人**：P1-7 剩下的「時段比較讀資料版本庫、從產線頁帶入本線」→ Q2 |
| T8 主管看版本與績效 | 1／3 | 重選：版本頁到待辦要回首頁；死路：效益輸入框沒作用、套用線明細看不到告警紀錄、處理時間等數字要匯出才看得到 | L2（分頁）；G2（V11）；L1（套用線告警列）；**P2-5**（處理時間、誤報數） |

**本批（P1-5、P1-8、P1-9）驗收**：W 走查依報告口徑逐任務回報**實數**，寫成「本批負責的 N 項歸零，剩 M 項由誰處理」，不寫「8 任務重選 0、死路 0」（Rule 12）。估計（讀碼，未實走）：T1、T2、T3 歸零；T4、T5 歸零的前提是 B5-5 查證成立；T6、T7、T8 的處理時間數字仍在。另外兩項 P1-8 剩餘：套用線的參數趨勢圖。

---

## 8. 測試清單（Rule 9：每條寫 WHY；先紅後綠；依批次分組）

所有 import `frontend.demo_app` 的測試沿用 conftest 的隔離（`HEALTH_INDEX_DATA_DIR`／`MODELS_DIR` 指到 tmp），新檔開頭 assert 不是 repo 的 `data/`。callback 以模組函式或 `app.callback_map[...]["callback"].__wrapped__` 呼叫（既有慣例）。

### 8.1 F0 資料流待辦證據
| # | 測試 | WHY |
|---|---|---|
| T-I4 | `source_mode="stream"` 的待辦：`_event_evidence_view` 在 `demo.window_detail`、`registry.build` 被 monkeypatch 成拋例外時仍成功；顯示的主因、一起偏的參數、偏高偏低來自待辦已存欄位；寫明「這件是即時資料流的待辦：顯示開案時保存的證據，不重算」。**先確認在 HEAD 會紅** | HEAD 會拿登錄資料集的列重算資料流待辦，指到別的資料（Rule 12、監控批次 6 三處一致） |

### 8.2 G1 共用元件
| # | 測試 | WHY |
|---|---|---|
| T-N1 | 頁首只有一個 `current-user`，`persistence_type == "session"` | 只記在分頁，換班關分頁就清空 |
| T-N2 | `prefill_value`：空欄→帶入；等於上一位→換新（含清空）；被改成別人→不動 | 帶入不能蓋掉刻意改的人名；換班不能留上一位 |
| T-N3 | 帶入 callback 的 Output 恰好涵蓋「靜態 id 結尾 `-actor`／`-by`、pattern type 結尾 `actor`」的全部欄位（以 id 規則掃 `app.layout` 與動態產生函式），且不含任何理由、說明、門檻值欄 | 用 placeholder 找會漏 `cw-actor`、`dm-actor`、`rv-v-actor`、`rv-actor` |
| T-N4 | 動態表單（`_activation_panel`、判斷規則區、資料來源表單、危險確認框）產生時姓名＝傳入的目前使用者 | 動態欄位最容易漏帶 |
| T-N5 | 精靈新增產線並建模，`create_process` 與建模紀錄的操作者＝目前使用者 | 建線、建模原本不記名 |
| T-N6 | `_del_proc`、`_restore_proc` 的 State 不含 `event-actor` | 跨頁讀看不到的欄位會記錯人 |
| T-N7 | (a) 欄位被改成別人後送出，稽核記欄位上的名字；(b) 帶入後閒置清空（直接呼叫清空邏輯），所有帶入欄一起變空，危險動作最終鈕停用並寫「請先填姓名」 | 稽核記的是送出時看得到的名字；閒置後不能沿用上一班 |
| T-N8 | 設好目前使用者後改 `golden-range`：`wiz-confirm-actor`＝目前使用者、`wiz-confirm-note` 為空、核對未勾；進精靈時 `wiz-sg-actor`＝目前使用者、門檻值與理由清空 | 既有清空 callback 會抹掉帶入的名字（工程紅隊 must 8）；T27 的意圖（不沿用上一條線的值）仍成立 |
| T-K1 | 每個長計算都有自己的 `ui-busy-*`，op 不重複；彙總 callback 的 Input 恰好是 `BUSY_OPERATIONS` | 短的不能解鎖長的；小波法可重複送出三份 |
| T-K2 | `BUSY_LABELS` 鍵＝`BUSY_OPERATIONS`；有通常時間的項目附出處註解；clientside 程式碼含注入的 JSON | 提示說得出在算什麼；沒實測不寫時間 |
| T-K3 | `_fleet_detail`、`_fleet_tick`、`_fleet_metrics`、`_home_metrics` 沒有 `ui-busy-*` | 每分鐘整頁鎖會讓值班無法操作 |
| T-K4 | page_lock 為假的 op（`segview`、`api_test`、`api_pull`、`wiz_api_pull`、`dataset_preview`）：clientside 函式在只有它們忙碌時不設 `inert`；`_segview_run` 的 running 停用方法與參數欄 | 6 分鐘的計算不能讓整個分頁看不到告警；程式一開不能就鎖住 |
| T-D1 | §1.3 兩步動作：最終鈕 class 含 `danger`、在預設隱藏的紅框內；最終鈕文字含姓名與對象 | 第一下不能直接執行；按下前必然看到是以誰的名義 |
| T-D2 | 危險 id 清單（`del-proc`、`activate-model`、`policy-line-reset`、`policy-line-clear`、`src-rebase`、`rv-commit`、已綁定時的 `src-bind`（TF-3 起含沒綁時的 `src-bind`））都有 `danger`；**反向**：`ui-validation`、`ui-step`、`ui-history`、`ui-events`、`line-tab`、`hist-cta` 不得有 `danger` | 會執行的不能漏紅；只換頁的塗紅會讓紅色失去警示作用 |
| T-D3 | `_del_proc` 沒填姓名不移除；有填就移除且稽核記此人；理由空白也可移除 | 移除會關掉未結待辦，不能無名；不新增必填理由 |
| T-D4 | `rv-commit` 文字與樣式跟著預覽（回退／套用＋版本＋姓名），兩者都紅；`activate-model` 紅色且文字含版本與姓名，不包兩步紅框 | 同一顆鍵容易把回退當套用；已有關卡的不再多一層 |
| T-S1 | §1.4 名單上每個結果區都有註冊捲動 callback，id 存在於版面 | 漏註冊就不會捲 |
| T-S2 | `wb.autoscroll_js` 含「畫面可見」「不在鎖定中」「頂端不在視窗內」三個條件（字串檢查）；**行為只在 W 瀏覽器驗證，之前標 NOT VERIFIED** | 結果本來看得到還亂捲比不捲更糟 |

### 8.3 G2 殘留
T-V1（`tests/test_replay_workspace.py`，P1-6 A1 commit 之後加）、T-V2（選單停用）、T-V3～V6（4 張圖時區，變異確認）、T-V8（不出現 ISO 寫法與 `+00:00`）、T-V11（側欄頁首不含「尚未連接現場資料」）、T-V12（改由我負責）、T-V13（新增產線清空資料版本）、T-V14（沒有 `roi-loss`）、T-V16（`bound_panel`、啟用結果、告警列空清單不含三句舊說法）。各條 WHY 同 `design_B.md` §9 B3 對應條目。

### 8.4 G3 排序與空殼
T-H1（八條假資料線排序完全等於 §4.1，含「紅燈 2 件都處理中」排在「紅燈 1 件待認領」之後）、T-H2（`active_open`／`active_severity` 只算未結；讀不到為 None 且排該組最前並寫「待辦數讀不到」）、T-H3（產線卡與首頁順序一致）、T-E1～E9（同 B §9，T-E4 的訊息斷言改為新句子、不含「再從製程清單按建立監控基準」；新增 T-E10：稽核理由含「第 2 次嘗試」）。

### 8.5 L1 合併產線頁
| # | 測試 | WHY |
|---|---|---|
| T-U10 | `line_detail_data(..., with_timeline=False)` 在 `score_timeline`、`live_realtime` 拋例外時仍成功；`detail_panel` 沒有 `open-model`、沒有「查看與處理此製程事件」 | 合併頁只算一次 |
| T-U11 | 延後摘要的燈號、健康度、待確認與 `assets_overview` 對這條線的 asset 相同；`_run` 時間線最後一段的持續告警與 asset 一致 | 三處一致不能退化成「摘要一套、證據一套」 |
| T-U12 | `_fleet_tick`：簽名不變 → `no_update`，`_fleet_detail` 不會被觸發；新開一件待辦後 → 簽名改變；`fleet-detail` 的 Loading 有可見的 overlay_style | 每分鐘整塊消失 10–18 秒、展開區被收起（報告 U3） |
| T-U13 | `_built_results` → `screen=fleet`、`bundle-store`＝待啟用版本，證據區標題含「待啟用 v4」、摘要含「現役 v3」；同頁換線再換回 → 現役 | 同一頁兩個模型要講清楚；預覽不能一直冒充現役 |
| T-U16 | 靜態、即時、套用、套用＋來源四種線各渲染一次合併頁（`fleet-detail` 輸出＋`run-status` 輸出），全樹 id 不重複；套用線 `bound_panel` 恰好一次、告警列含主因與偏高或偏低 | 重複 id 讓 Dash 報錯、ALL 輸入對不準；套用線也要做到 P1-8 |
| T-U17 | `_run_view` 沒有 `ui-busy-*` 輸出；同一條線「待辦→趨勢與異常」第二次觸發時 `demo.score_timeline` 被 monkeypatch 成拋例外也只回 `no_update`；`_open_line` 對同一條線不重寫 `bundle-store` | 進線、切分頁不能整頁鎖 10 秒；切回不重算 |
| T-U18 | §2.4：正式畫面組合下換線回來區塊恰好一次、含待辦欄、與 `score_timeline` 的 `reentries` 相同；摘要含 C1 觀察提示 | T-R14 只守相容路徑；正式畫面上判定消失時要有測試會紅 |
| T-U19 | `assets_overview(..., only=pid)`：三條線時 `_score_current` 只呼叫一次、asset 與全廠版逐欄相同、沒有呼叫 `storage.remember` | 延後摘要不能每次評全廠（0.55 秒 × 線數） |
| T-U20 | `_detail` 在 `run-key` 與目前 bundle 不同時回「還在計算」，不下鑽 | 計算中點到的是上一條線的點 |
| T-U21 | 原始碼與手冊掃描：`frontend/`（畫面字串）與 `docs/operator_manual.html` 不含 §1.5 新增的禁止詞 | 手冊與畫面不能指向不存在的頁面與按鈕 |
| T-V7 | `_timeline_fig`、品質圖橫軸依資料標時區 | 同一頁說法要一致 |

### 8.6 L2 網址與分頁
T-U1（網址往返不變，含中文、空白、`&`）、T-U3（**對所有導覽 callback 參數化**：`_open_line`、`_events_for_line`、`_enter_history`、`_open_settings`、`_enter_wizard`、`replay_workspace.navigate`、`_route`、`_fleet_select`、`line-tab`、`ui-step`；每點一次歷史剛好多 1 筆、不出現中間狀態；連按上一頁依序回到 B、A、首頁，`bundle-store.process_id` 等於畫面上的線；從網址回到待辦時 `evt-filter`、`evt-query` 與帶線行為一致）、T-U4（直接開 `?line=P&tab=events`）、T-U5（壞網址不拋例外）、T-U6（狀態沒變不推歷史）、T-U7（只有 `_sync_url` 寫 `url.search`，跨 callback 圖沒有網址迴圈）、T-U8（分頁列掛上後全版面 id 不重複）、T-U9（`_line_tabs` 顯示條件與 active 正確；`demo.assets_overview` 被 monkeypatch 拋例外仍成功；燈號只在 `line-asset` 的 pid 相同時顯示）、T-U22（側欄在產線頁三個分頁都亮「製程監控」）。WHY 同 `design_A.md` §6.2。

### 8.7 L3 從待辦到參數
T-I1、T-I2（**隱性偏移**：每個參數都在範圍內、只有相關翻轉，模型判超標、主因 |z|<1，文字寫「關係改變」、趨勢值全在範圍帶內、圖上有「曲線在範圍內」註記；偵測停了這條也會紅）、T-I3、T-I5、T-I6、T-I7、T-I8、T-I9、T-I10，WHY 同 `design_A.md` §6.3；另加：
| # | 測試 | WHY |
|---|---|---|
| T-I2b（T1 路徑） | 導覽模擬器走 T1：首頁〔A〕→〔看這個參數的趨勢〕→〔下一條需要確認的產線〕→〔看這個參數的趨勢〕→〔待辦分頁〕：切換 ≤ 2、點擊 ≤ 5；另走「上一頁回首頁再點 B」：切換 = 4，照實記錄不設上限 | 報告驗收 T1 切換 6→2；常走的路也要誠實計數 |
| T-I11 | `_event_evidence_view` 在產線頁有「到待辦處理 INC-xxxx」，`_events_for_line` 對 `inc:` 來源設 `evt-query` 與全部紀錄；待辦頁版本有「回到 INC-xxxx 的卡片」且卡片有對應 id | 看完證據要能直接處理那一件，不必捲回去找 |
| T-I12 | `direction_text` 附單位：自家資料有宣告時含單位、示範資料含「未宣告單位」 | 只有數字現場讀不懂 |
| T-I13 | `_detail` 一般檢視與「② 最嚴重」行用資料時間，不含「窗 [」 | 列號對值班沒有意義 |

### 8.8 L4 版本時間軸
T-U14（時間軸文字與「目前使用」，用語「工作區版本 rN」）、T-U15（步驟條按鈕帶線過去；沒有次數欄；讀不到紀錄時不寫「沒做過」）。

### 8.9 G4 重選與下一步、G5 用語
- G4：T-W1（重讀欄位保留交集）、T-W2（表頭完全相同時帶入角色、參數、單位、代碼並橘字提示，未勾核對不能保存）、T-W3（剛完成的檢查報告與候選在下一步自動選上；多份且不是剛做的不選並說明）、T-W4（結果訊息有「下一步」按鈕且帶入物件）。
- G5a：T-G1、T-G2、T-G3（動態掃描加入 A 的 `instrument_card`、`variable_trend_figure`、`line_tabs`、`version_timeline` 與 P1-6 的 `reentry_block`）、T-G5（稽核動作欄不出現系統代碼）；每條禁止詞的變異測試；T-G6：被比對的字串盤點清單中的每一處，換字後對應的邏輯測試會紅（例：把「工作區」換字，`version_cells` 的測試要紅）。
- G5b：T-G4（「產線」統一，等 Q3）。

### 8.10 W 瀏覽器聯合走查（隔離資料夾、指定 port、只用自己的 PID 停止）
首頁→A→待辦分頁→上一頁→上一頁（網址與畫面依序回到 A、首頁；`history.length` 每次導覽只多 1）；重新整理停在 A；**回播計算中按上一頁或換線，最後顯示的是正確的線**；回播期間告警列與分頁可以按；`tick` 後展開的模型資訊不收起；自動捲動四種情況（畫面外會捲、本來看得到不捲、自動刷新不捲、秒數會走）；閒置清空；危險動作按鈕上的名字；T1–T8 依報告口徑逐任務計實數。

---

## 9. 實作批次與順序（每批：先補測試→確認紅→實作→綠；`pytest tests/` 全綠、mypy 淨新增 0（`scratchpad\p4\cmp2.py`）才 commit `[verified]`；commit 前派 ≥2 視角獨立紅隊）

P1-6 自己的順序（定稿 §10）：A1（實作中）→ A2 → C1 → D → A3 → B → C2。

| 批 | 範圍 | 驗收（測試） | 依賴 |
|---|---|---|---|
| **F0 資料流待辦證據修正** | `demo_app._event_evidence_view` 的 stream 分支改讀待辦已存欄位、不重算 | T-I4（先紅後綠） | 無。最先做（P1-6 A1 不碰 frontend） |
| **G1 共用元件** | §1.1 鎖定規則（`BUSY_LABELS`、page_lock、彙總 clientside；**不含** `_run` 的改動）；§1.2 目前使用者、帶入、閒置清空、兩個精靈清空 callback、`_build`／`_np_create` 記名、刪除與還原改讀確認框；§1.3 危險動作；§1.4 捲動通用化；CSS | T-N1–N8、T-K1–K4、T-D1–D4、T-S1–S2 | F0 之後；不依賴 P1-6（不碰 `_run`、`_timeline_fig`、`fleet`） |
| **G2 殘留** | §5 V1–V3、V6–V11、V16 | T-V1–V6、T-V8、T-V11–V14、T-V16 | V1 排在 **P1-6 A1 commit 之後**；其餘不依賴 |
| **G3 排序與空殼** | §4 | T-H1–H3、T-E1–E10 | **P1-6 C1 之後**（`assets_overview`）；G1（記名） |
| **L1 合併產線頁** | §2.2–2.5、§2.8：`with_timeline=False`、`assets_overview(only=)`、四種線的畫法、`_run_view` 包裝與 `run-key`、移除 `scr-results`／`_open_model`、導覽只在 bundle 變了才寫、`_detail` 防過期、`_fleet_tick` 與簽名、「下一條需要確認」、精靈預覽標版本、圖軸時區、完整版 `reentry_block`、頁名字串與手冊 | T-U10–U13、T-U16–U21、T-V7；§8.11 既有測試調整 | **P1-6 A2、C1、A3 之後**；G1（鎖定規則） |
| **L2 網址與分頁** | §2.6：`dcc.Location`、`_sync_url`、`page_state`／`url_search`／`parse_search`、`line_tabs`、`_line_tabs`、`line-asset`、`_shell_state` 側欄、`_events_for_line` 的 tab 與 `inc:` 來源 | T-U1、T-U3–U9、T-U22 | L1、G1（兩批都改 `wb.shell`：G1 先，L2 照結果 rebase） |
| **L3 從待辦到參數** | §3 全部；V4、V5 | T-I1–I13、T-I2b | L1、L2；不依賴 P1-6 B（改 `monitor` 的不同函式；若同時進行以函式名 rebase）。**資料格式加法變更，紅隊必審** |
| **L4 版本時間軸** | §2.7 | T-U14、T-U15 | L2 |
| **G4 重選與下一步** | §6 B5-3、B5-4、B5-5 | T-W1–W4 | G1（捲動）；B5-5 查證不成立就停下回報 |
| **G5a 用語（英文與研究用語、正常基準 7 種叫法、被比對字串盤點）** | §1.5 | T-G1–G3、T-G5、T-G6、變異測試 | L1–L4、G4，**以及 P1-6 所有會加畫面字串的批次（A2、C1、D、A3、B、C2）之後** |
| **G5b 用語（中文統一：產線、待辦、時段、上一步）** | §1.5 | T-G4 | G5a、Q3 定案 |
| **W 聯合走查** | §8.10 | 走查報告（逐任務實數） | 全部之後 |
| 清理（另案） | 移除 `with_timeline=True` 預設路徑、`realtime_figure`、非延後 `_realtime_view`、`"results"` 舊名（30 處測試改 `"fleet"`）、T-R14 改測合併頁或刪除 | 逐條說明 | W 之後 |

**建議總順序**：P1-6 A1 →（F0、G1 可與 A1 收尾平行）→ P1-6 A1 commit → G2 → P1-6 A2 → P1-6 C1 → G3 → P1-6 D → P1-6 A3 → L1 → L2 → L3 → L4 → G4 → P1-6 B → P1-6 C2 → G5a →（Q3）G5b → W → 清理。G4 也可以提早到 G2 之後的任何時間（不碰 P1-6 與產線頁）。

### 8.11 既有測試要調整的地方（L1／L2，逐條列入 commit 訊息）
- `test_navigation_ui::test_line_selection_opens_that_line_without_retraining`：`_open_line` 多一個 `bundle-store` 輸出；意圖保留。
- `test_navigation_ui::test_resuming_training_cannot_use_the_last_viewed_other_process_model`：`_built_results` 回 `(bundle, "fleet", "A")`；意圖保留。
- `test_navigation_ui::test_removed_wizard_process_cannot_resume_into_new_orphan_events`：no_update 數 2→3；意圖保留。
- `test_workbench_ui::test_remounted_action_button_does_not_route_from_an_old_click`：刪 `_open_model` 那一行；意圖由 `_open_line`／`line-tab` 的同樣斷言承接。
- `test_navigation_ui::test_each_screen_has_one_visible_panel_and_one_parent_workspace`：`_show_screen` 少一個輸出，`"results"` 顯示 `scr-fleet`。
- `_run("results", …)` 30 處：**不改**（`_run` 本體與回傳不變）。
- P1-6 T-R14、T-R15：不改；T-R14 列待清理（§2.4）。

---

## 10. 風險、成本（Rule 6）、不做的事

**運算成本（實測出處：工程紅隊 `rt_eng\time_overview.py`，tep_tp，2026-10-10）**

| 動作 | 成本 | 本設計後 |
|---|---|---|
| 進一條靜態線（`score_timeline`） | 8.8–9.8 秒 | 每條線、每個模型 5 分鐘內只算一次；不鎖整頁 |
| 延後摘要（`_score_current`） | 0.54–0.6 秒／線 | 只算這一條（`only=`） |
| 每 60 秒刷新 | 原本每分鐘重評這條線整段 | 只讀簽名；有變才重畫 |
| 「切換其他產線」清單 | 0.55 秒 × 靜態線數／分鐘 | 不變（既有）；線多時會隨線數增加 |
| 快速連續換線 | 每次 ~10 秒 CPU | 瀏覽器只顯示最後一條；**伺服器端舊請求照樣算完**，連點 3 條線＝3 份同時計算 |
| 直接開 `?line=P` | 首頁初次 callback 先跑一輪 | 不處理，列風險 |

**風險**
1. 5 分鐘不重算：即時線在這 5 分鐘內不會自動更新證據區（摘要與告警列仍隨簽名更新）；狀態區寫明「算於幾點」。
2. 「目前使用者」不是登入；閒置清空只降低冒名機會，不能防故意冒名（畫面寫明）。
3. 自動捲動、秒數、過期回應的實際行為只能在瀏覽器驗證；W 前一律 NOT VERIFIED。
4. L3 改待辦檔格式（加法）；舊紀錄相容由 T-I7 鎖住。
5. 用語替換牽動大量既有測試（`golden` 測試約 825 行、「窗」約 232 行）；G5 要逐條說明改了哪條、意圖為什麼仍成立，不得放寬成不檢查。
6. 換 Dash 版本要重跑 T-U7 與 W。

**不做（本批）**：產線頁「資料」「比較兩段時間」分頁；監控設定縮成新增產線；全站目前產線帶進監控設定與資料管理；時段比較讀資料版本庫（T7）；批次工具接自家資料（P2-4）；處理時間、誤報數、效益卡（P2-5）；套用線的參數趨勢圖；登入與權限；「每個畫面只有一顆主要按鈕」；偵測器、告警規則、開案規則。

---

## 11. 開放問題（只列需要使用者決定的）

- **Q1 「目前使用者」帶入姓名的規則**（控制室共用電腦，名字可能被下一班沿用）。A（建議）：頁首填一次，各處自動帶入；閒置 30 分鐘自動清空（已帶入的欄位一起清掉）；危險動作的最後按鈕直接寫「以 王小明 的名義…」；只記在這個瀏覽器分頁。B：一般表單帶入，但危險動作（移除產線、啟用、套用／回退、清除設定、重新開始收）與核對聲明的姓名每次手打。C：同 A，但閒置分鐘數改成 15 或 60。附帶告知：精靈裡的修改人、確認人也會帶入目前使用者（原停機門檻設計規定不預填，那是防上一條線的殘值；這次帶的是現在操作的人）。
- **Q2 P1-9 驗收範圍**。這一批做完仍會剩：T6 批次品質研究（排 P2-4）、T7 比較換線前後（時段比較只能選示範資料、不能從產線頁帶入，目前沒有負責人）、T8 的處理時間與誤報數字（排 P2-5）、資料管理套用的線畫參數趨勢圖、產線頁的「資料」「比較兩段時間」分頁與「監控設定縮成新增產線」。A（建議）：驗收改成「本批負責的項目歸零」，T7 緊接在這一批之後做一個小批次（時段比較讀資料版本庫、從產線頁帶入本線），其餘照上列排程。B：這一批就把 T7 一起做（多一批，交付延後）。C：接受縮小範圍，T7 也延到 P2。
- **Q3 監控對象統一叫「產線」還是「製程」**。建議「產線」（「製程參數」保留不變）：北極星是多產線儀表板，產線頁、換線回來都以產線為單位。影響約 190 處畫面字串、70 多處測試，只在最後的用語批次（G5b）處理。

設計者已自行裁定、不送使用者的取捨（附理由，可推翻）：網址用英文短鍵；參數趨勢圖畫正常範圍帶並寫明不是規格界限；超過 1 分鐘的計算不鎖整頁；「無法判斷」排在「綠燈但有待辦」前；啟用與回退不再加一層確認；移除產線理由選填；帶入單位與無效值代碼；「工作區版本 rN」不改名；用「參數」不用「儀表」。

---

## 12. 我漏的／我審錯的（對帳，總設計者對兩份原設計）

- A 把正式畫面改走延後模式，卻沒注意 `_run` 帶整頁鎖、由導覽觸發 → 合併後每次進線鎖 10 秒（三視角都抓到）。
- A 沒處理套用線（`bound_panel` 重複、沒有告警列），而 B 又把這項指給 A → 兩邊互相以為對方做。
- A 的 tick 修法只擋重畫，沒擋 `dcc.Loading` 隱藏；「延後模式很輕」不成立（仍評全廠）。
- A 的測試分到做不綠的批次（T-U2、T-U3、T-U13）→ 本定稿改成「先合併、再網址」，T1 路徑測試放 L3。
- B 的姓名帶入會被兩個既有清空 callback 抹掉；用 placeholder 找欄位會漏 4 欄。
- B 以文字掃描定義危險按鈕，會把導覽按鈕塗紅；整頁鎖套到 6 分鐘的小波法與初次載入。
- B 的用語表假設「只改畫面字串」，實際有字串被邏輯比對、已寫進待辦檔。
- B 的禁止詞若含單一字母會誤報。
- 兩份都沒把報告的 12＋15 項逐項分配負責人；T7 沒有人負責。
- B 的殘留測試編號 T-R* 與 P1-6 撞名 → 改 T-V*。
- 兩份都漏了會誤導「會不會開待辦」的三句舊說法與手冊段落。

---

## 13. 紅隊意見處理表

### 13.1 現場操作紅隊（APPROVE_WITH_CHANGES）— must_change
| # | 意見 | 處理 | 位置 |
|---|---|---|---|
| 1 | 合併頁一進頁整頁鎖 12–15 秒 | 接受：`_run` 不鎖整頁、局部轉圈；5 分鐘同線同模型不重算；過期回應經讀 dash-renderer 原始碼確認會丟棄（瀏覽器另測）；T-U17；煙霧測試加「回播期間告警列可按」 | §1.1、§2.3、§8.10 |
| 2 | 套用線兩份 `bound_panel`、沒有告警列 | 接受：四種線畫法表，`bound_panel` 恰好一次；套用線加告警列與主因卡；T-U16 | §2.2、§3.3 |
| 3 | T-R14 變成守死路 | 接受：T-U18 在正式畫面鎖判定恰好一次與 C1 提示；commit 與 devlog 註明，列待清理並指定清理批 | §2.4、§9 |
| 4 | 移除頁面後字串與手冊指錯 | 接受：盤點表（grep 結果逐行）；禁止詞加入；T-U21 | §2.8、§1.5 |
| 5 | 姓名帶入造成稽核失真 | 接受 (a) 閒置清空（分鐘數送 Q1）、(b) 最終鈕帶名字、(c) T-N7 加清空情境 | §1.2、§1.3、§8.2 |
| 6 | T-D2 把導覽按鈕塗紅 | 接受：以執行型 id 清單定義＋反向斷言 | §1.3、T-D2 |
| 7 | 長計算整頁鎖 6 分鐘 | 接受：page_lock 屬性；≥ 60 秒只鎖自己；T-K4 | §1.1 |
| 8 | 驗收達不到、互相以為對方做 | 接受：B5-3～B5-5 由 G4 接；12＋15 對帳表；T7 沒人負責送 Q2；W 回報實數 | §6、§7、Q2 |
| 9 | 漏改誤導開待辦的舊說法 | 接受：V16 逐句改、手冊同步、禁止詞 | §5、§1.5 |

### 13.2 現場操作紅隊 — should_change
| 意見 | 處理 |
|---|---|
| T-U3 參數化所有導覽 callback | 接受（§8.6） |
| T1 依賴收合的「切換其他製程」；以 HEAD 重算基準 | 接受：加「下一條需要確認的產線 →」；T-I2b 兩條路徑都計數；基準改用 HEAD（約 4 次切換），點擊上限改 5（有下一條鈕）；A 原本漏算 B 線那一下 |
| 精靈 ⑤ 同頁兩個模型 | 接受：摘要與證據區標題都寫版本（T-U13） |
| tick 仍會轉圈、全廠重算 | 接受：`_fleet_tick`＋簽名＋overlay（§2.5） |
| 偏多少沒有單位 | 接受：有宣告就附，沒有寫「未宣告單位」（T-I12） |
| 範圍帶圖例 | 接受（§3.2） |
| 證據面板離卡片更遠 | 接受：「回到卡片」與「到待辦處理」兩顆按鈕（T-I11） |
| 用語對齊 | 接受：「工作區版本 rN」、「參數」、「產線」；去掉「tags」 |
| R5／B5-1 與分頁擇一 | 接受：擇分頁；R5 改文字、B5-1 不做按鈕，篩選規則掛在分頁 |
| 自動捲動加入 `line-evidence`、`window-detail`，只在可見時捲 | 接受（§1.4） |
| 啟用三層確認 | 接受：只紅色＋按鈕文字（§1.3） |
| 紅燈內待認領優先 | 接受（§4.1） |
| 時段明細改資料時間 | 接受（§3.2、T-I13） |
| 分頁層級記名與可分享網址的取捨 | 接受：畫面說明＋W 走查（§1.2） |
| 重試稽核循環 | 接受：理由帶「第 N 次嘗試」並揭露（§4.2） |
| 全系統值影響 N 條線預覽 | 接受（§1.3 末） |
| 單一字母禁止詞 | 接受（§1.5） |
| T-R1 檔案衝突 | 接受：V1 排在 P1-6 A1 commit 之後 |

### 13.3 工程可行與相容紅隊（APPROVE_WITH_CHANGES）— must_change
| # | 意見 | 處理 | 位置 |
|---|---|---|---|
| 1 | 合併頁每次導覽鎖 9–13 秒 | 接受：(1) 非產線頁回 no_update 不清空、(2) 導覽只在 bundle 變了才寫、(3) `run-key` 不改 `tl-store` 格式、(4) 不鎖整頁；過期回應已讀碼查證；T-U17 | §2.3 |
| 2 | tick 修法不完整、延後模式不輕 | 接受：tick 移出 Loading、只讀簽名、overlay 可見；`assets_overview(only=)`；T-U12、T-U19 | §2.2、§2.5 |
| 3 | 分頁列燈號沒有便宜來源 | 接受：燈號取 `_fleet_detail` 的 `line-asset`，待辦數數 IncidentStore；T-U9 鎖不得呼叫 `assets_overview` | §2.6 |
| 4 | 套用線重複 `bound_panel` | 接受（同 13.1 #2） | §2.2 |
| 5 | P1-6 銜接：只剩陽春版區塊、測試變死路、沒排 A3 | 接受：L1 排在 A3 之後並用完整版 `reentry_block`；T-U18；T-R14 待清理 | §2.4、§9 |
| 6 | 批次各自綠燈不成立 | 接受：改成先合併（L1）再網址（L2），T-U3 放 L2、T-U13 放 L1、T1 路徑放 L3 | §9 |
| 7 | 資料流待辦證據拿錯資料，不能等最後 | 接受：獨立 F0 最先做；`direction_of` 呼叫端列全三處 | §8.1、§3.1 |
| 8 | 帶入的名字被清空 callback 抹掉 | 接受：兩個 reset callback 加 State 並改填目前使用者；T-N8 | §1.2 |
| 9 | T-N3 以 placeholder 找欄位會漏 | 接受：以 id 規則 | T-N3 |
| 10 | T-D2 塗紅導覽按鈕 | 接受（同 13.1 #6） | §1.3 |
| 11 | 開程式就鎖、小波法鎖 6 分鐘 | 接受：`dataset_preview` 歸只鎖自己；小波法設計者裁定不鎖整頁（不送使用者：純介面取捨，整頁鎖 6 分鐘會讓值班看不到告警，沒有任何好處勝過它） | §1.1 |
| 12 | A／B 重疊衝突擇一 | 接受：R4 歸 L3；R5、B5-1 不做按鈕；擇「參數」；去 tags；G5a 排在 L4 之後並掃 A 的新函式 | §1.5、§5、§6、§9 |

### 13.4 工程可行與相容紅隊 — should_change
| 意見 | 處理 |
|---|---|
| 側欄亮燈與標題跳動 | 接受（§2.1、T-U22） |
| 網址回到待辦未重設篩選 | 接受（`_sync_url` 多輸出 `evt-filter`、`evt-query`） |
| 直接開網址首頁先跑一輪 | 接受：列風險（§10） |
| `_line_evidence` 鎖與捲動 | 接受：op `line_evidence` 整頁鎖；`line-evidence` 列入捲動名單 |
| 煙霧測試驗 `history.length` | 接受（§8.10） |
| `variable_trend` 大檔耗時 | 接受：實測並寫進完成報告，必要時只讀一欄（§3.1） |
| 目前使用者用 Input persistence | 接受（§1.2）；「上一位」Store 保留（理由見 §1.2） |
| S3 訊息、代號跳號 | 接受（§4.2）；不採「建模成功才建線」：要改 deploy 層建模前置條件（`build_model_for_process` 需要已存在的產線），超出本批 |
| 核對人欄帶入會讓聲明一按就過 | 送 Q1（選項 B 包含「核對聲明與危險動作不帶入」）；預設照帶入、勾選框永不預勾 |
| P1-9 驗收達不到要先告知 | 接受（§7、Q2） |
| 單字母禁止詞 | 接受（§1.5） |
| B1 與 U1 都改 `shell` | 接受：G1 先、L2 後 rebase（§9） |

### 13.5 簡單性與範圍紅隊（APPROVE_WITH_CHANGES）— must_change
| # | 意見 | 處理 | 位置 |
|---|---|---|---|
| 1 | 合併頁整頁鎖、A 與 B 規則矛盾 | 接受：統一規則寫在 §1.1，A、B 都照用；T-U17、T-K3 | §1.1 |
| 2 | 用語替換碰到被比對、已存檔的字串 | 接受：不改字面、先盤點、鍵值判斷＋變異測試；「工作區」不改名；掃描排除已存紀錄並斷言不回寫 | §1.5、T-G6 |
| 3 | A、B 衝突與同一函式兩邊改 | 接受：歸屬與順序表（§9）；R5、B5-1 不做；R4 只由 L3；T-D2 改 id；用語先定再寫新字串 | §9 |
| 4 | P1-9 驗收先向使用者說明 | 接受（§7、Q2） | — |
| 5 | T-R14 守的路徑畫面看不到 | 接受（同 13.1 #3） | §2.4 |
| 6 | 資料流證據拆獨立小批 | 接受（F0） | §9 |

### 13.6 簡單性與範圍紅隊 — should_change
| 意見 | 處理 |
|---|---|
| 步驟條次數延後 | 接受（§2.7） |
| `direction_of` 新欄位改成畫面當下算 | **不採**：理由見 §3.1（位號名稱無法反查資料欄、每次要載模型、兩個數字要出自同一次計算）；改為明列資料格式加法變更、L3 紅隊必審、T-I7 相容 |
| T1 是 6 次點擊 | 接受：重新計數（T-I2b） |
| 精靈 ⑤ 兩個模型 | 接受（T-U13） |
| 啟用、回退不再包一層；移除理由必填要先問 | 接受：不再包一層；移除理由改選填，不新增要求（不必問） |
| `prefill_value` 簡化為只填空欄 | **不採**：換班或閒置清空後會留上一位名字（§1.2） |
| 捲動沿用 `event-focus` 做法 | 接受（§1.4） |
| B4 拆 a／b；批次工具字串併 P2-4 | 接受（§1.5、§9） |
| B5-3 帶入單位與代碼交使用者 | **不採**：P0-11 Q1 已裁定預先帶入、由匯入者核對；同來源上次宣告比通用預設可靠（§6） |
| Q-B4 另列拿掉；重試還原沿用 | 前者接受；後者不採（理由見 §4.2） |
| T-R1 檔案衝突 | 接受（V1 排在 A1 commit 之後） |
| A、B 以函式名定位並排在 P1-6 A2 之後 | 接受：L1 更排在 A3 之後；G3 在 C1 之後；G5a 在 P1-6 全部畫面批次之後 |
