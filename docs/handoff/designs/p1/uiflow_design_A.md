# 設計 A：以產線為中心的頁面（P1-5）＋ 從事件到儀表（P1-8）

設計者 A，2026-10-10。唯讀設計，沒有改 repo。基準：分支 `fix/p0-2026-10`、HEAD `f0d2ddf`。
**接在 P1-6（換線回來）之後**：P1-6 定稿（`p1\reentry\design_final3.md`＋`addendum_main.md`）會改 `fleet.line_detail_data`、`fleet.realtime_figure`、`fleet._realtime_view`、`fleet.detail_panel`、`fleet._line_card`、`demo_app._timeline_fig`、`demo_app._run`，並新增 `workbench.reentry_block`／`point_colors`／`reentry_marks`。本設計一律以**函式名**定位，並且**不改 P1-6 寫的任何測試**（見 §4.0、§7）。

偵測器數學不動。沒有新的告警判斷；P1-8 只新增「描述用」的數字（這段平均、正常平均、正常波動），都來自模型已存的統計量或既有欄位。

---

## 0. 白話摘要

- **現在**：一條產線被拆成「產線明細」和「異常證據」兩整頁，各算一次（靜態線各約 13–15 秒）；網址永遠是首頁，按瀏覽器上一頁會離開系統；版本分成「監控設定的 v」和「資料管理的 r」兩套，沒有排在一起；要知道「是哪支儀表、偏高還偏低、偏多少」，得點進證據頁再點時間線，而且**沒有任何地方畫得出那支儀表本身的趨勢**。
- **改成**：
  1. **一條產線一頁**（產線頁），上方有分頁：「趨勢與異常」「待辦」「模型與版本」。明細與證據合成「趨勢與異常」一頁，只算一次。
  2. **網址帶產線與分頁**（例：`/?line=1-tep&tab=events`）：可存書籤、可貼給同事；**瀏覽器上一頁回到上一個畫面**；重新整理留在原畫面。
  3. 「模型與版本」分頁把 v 與 r **排成一條時間軸**，上方步驟條「檢查 → 新模型 → 比較 → 驗證 → 啟用／回退」，每一步一鍵帶著這條線到對應的地方。
  4. **從事件一步到儀表**：待辦卡片與產線頁的告警列直接寫「主因儀表 TIC-205 偏高：這段平均 152.3，正常約 120.1（約 3.2 個正常波動）」，再點一下「看這支儀表的趨勢」就畫出那支儀表在異常前後的曲線、正常範圍與最嚴重的那一段。
- **驗收**：T1 交接任務切換畫面 6 → **2**；從首頁到儀表趨勢 **2 次點擊**（≤3）；上一頁回到上一個畫面。全部用 Dash callback 層的導覽模擬測試驗證（§6），另加一次真瀏覽器煙霧測試。

---

## 1. 現況畫面與跳轉盤點（HEAD f0d2ddf）

### 1.1 畫面（`screen` Store 的值；`demo_app._show_screen` 一次只顯示一個）

| screen | 畫面名稱（頁首） | 內容來源（函式） | 綁哪條線 |
|---|---|---|---|
| home | 製程監控 | `_home_view`、`_home_metrics` → `wb.overview` | 全廠 |
| fleet | 製程監控 / 製程明細 | `fleet.layout`、`fleet._fleet_detail` → `line_detail_data` → `detail_panel` | `fleet-line` |
| results | 製程監控 / 異常證據 | `_results_view`、`_run`（`_live_result`／`_workspace_result`／`score_timeline`）、`_detail`（點窗下鑽） | `bundle-store` |
| events | 告警待辦 | `_events_view`、`_events_body` → `wb.event_list`；`_event_evidence` → `_event_evidence_view` | `evt-product`（可空＝全廠） |
| settings | 監控設定 | `_settings_view`、`_settings_metrics` → `wb.settings_list`、`_policy_panel` | `settings-focus`（可空） |
| history | 監控設定 / 模型版本紀錄 | `_history_view`、`_history_body` | `hist-proc` |
| wizard | 監控設定 / 建立連續監控基準 | `_wizard_view` | `wiz-proc` |
| data | 資料管理（模式：用原模型檢查／建立候選並比較／驗證與使用版本＝套用與回退） | `data_workspace.layout`＋`candidate_workspace`＋`replay_workspace` | `rv-process`（只在驗證模式；不會跟著目前產線，U6-f） |
| analysis／segview／batchquick／batchwiz | 歷史分析與其工具 | `_analysis_view`、`_segview_view`、`batch_*` | 不綁線 |

「回播」＝results 頁（離線回播或即時資料流的分數）；「候選」＝data 的「建立候選並比較」模式。

### 1.2 跳轉（按鈕 → 目的地；寫入的「目前對象」）

| 起點 | 按鈕（id） | 目的地 | 帶線？ |
|---|---|---|---|
| 側欄 | 製程監控（nav-home）／告警待辦（nav-events）／監控設定（nav-settings）／資料管理（nav-data）／歷史分析（nav-analysis） | home／events（清篩選）／settings（清焦點）／data／analysis | 否（刻意清掉） |
| home 列 | 查看製程與異常／查看製程／資料來源（`ui-line`） | fleet | 是 |
| home 列 | 處理事件 (n)（`ui-events` source=home） | events | 是 |
| home 列 | 查看版本與驗收紀錄（`ui-history` home）／完成監控設定、檢查資料與模型、停機門檻（`ui-config`） | history／settings | 是 |
| fleet | ← 全部製程（btn-fleet-home） | home | — |
| fleet | 查看異常證據與完整趨勢（`open-model`） | results（再算一次） | 是（bundle） |
| fleet | 查看與處理此製程事件（`ui-events` fleet）／管理此製程的監控基準（`ui-config` fleet） | events／settings | 是 |
| fleet（套用線） | 驗證／更換／回退使用版本、檢查與回退版本（`ui-validation`） | data（驗證模式） | 是 |
| fleet | 切換其他製程（Details 內 `fleet-open`） | 同頁換線 | — |
| results | ← 製程監控（btn-results-home） | **home（死路：不是回剛才的明細）** | — |
| results | 前往此製程的告警待辦（`ui-events` results） | events | 是 |
| results | 點時間線上的點 | 同頁下鑽（`_detail`） | — |
| events | ← 製程監控（btn-events-home） | home | — |
| events 卡片 | 查看異常證據（`ui-evidence`） | 同頁上方證據區 | — |
| settings 列 | 重建基準／建立監控基準（`build-cta`）、新增監控製程（btn-new） | wizard（套用線→data） | 是 |
| settings 列 | 版本與驗收紀錄（`hist-cta`） | history | 是 |
| settings 列 | 換資料／驗證版本、驗證／更換／回退（`ui-validation`） | data | 是 |
| history | ← 監控設定（btn-hist-home） | settings（不回產線） | — |
| history（套用線） | 查看工作區使用版本（`ui-validation`） | data | 是 |
| wizard ⑤ | 查看健康指標 →（go-results） | results（待啟用版本回播） | 是（bundle） |
| data | 用這份資料建第一個基準（dm-build-first） | wizard | — |

全站沒有 `dcc.Location`（grep 0 筆）：網址永遠是 `/`，上一頁離開系統，重新整理回首頁。

### 1.3 目前的點擊與切換次數（依 HEAD 程式碼走查，計數規則見 §6.1）

| 任務 | 路徑 | 點擊 | 切換畫面 | 備註 |
|---|---|---|---|---|
| T1 交接看盤、兩條紅燈線各找出偏掉的儀表，再進待辦 | home →〔查看製程與異常〕fleet →〔查看異常證據與完整趨勢〕results →〔點紅 ×〕→〔← 製程監控〕home → 線 B 再兩次 →〔前往此製程的告警待辦〕events | 8 | **6** | 與審查報告實走（6 次）相同；監控批次後 fleet 告警列已有主因，但沒有偏高偏低、沒有儀表趨勢 |
| P1-8 首頁到「儀表趨勢」 | — | **做不到** | — | 全系統沒有單支儀表的趨勢圖；只有窗內參數排序表（`_detail`、`_event_evidence_view`） |
| 從待辦卡片到儀表 | events 卡片已寫主因（H4）與「偏高偏低：…約高於正常 3.2 個波動」；〔查看異常證據〕→ 排序表（原始 RBC 數字如 95145.574） | 1 | 0 | 沒有偏多少（原單位）、沒有趨勢；即時資料流的待辦證據用登錄資料集重算（§3.6 既有缺陷） |
| T8 主管看版本 | home → fleet →〔管理此製程的監控基準〕settings →〔版本與驗收紀錄〕history →〔查看工作區使用版本〕data | 4 | 4 | v 與 r 分在兩處，沒有同一條時間軸 |
| 上一頁 | 任一畫面按瀏覽器上一頁 | — | — | 離開系統 |

---

## 2. 目標結構（最小重排）

### 2.1 頁面

```
側欄（不變）：製程監控｜告警待辦｜監控設定｜資料管理｜歷史分析
首頁（全廠總覽）──點一條線──▶ 產線頁
產線頁：頁首「產線：1號反應器　● 需要確認」＋ 分頁列
   ├─ 趨勢與異常   ＝ 原 fleet（摘要、告警列、資料來源、模型資訊）＋ 原 results（完整時間線、點窗下鑽、品質圖、換線回來判定）合成一頁
   ├─ 待辦         ＝ 原 events 頁，篩選鎖在這條線
   └─ 模型與版本   ＝ 原 history 頁 ＋ 新的「v／r 同一條時間軸」與「步驟條」
```

- **只合併不搬家**：「待辦」「模型與版本」分頁仍是原本的 `scr-events`、`scr-history`（同一份元件），只是頁首多了同一條分頁列與產線名稱、網址帶產線。這是最小改法：不搬任何 callback 的元件。
- `scr-results` **移除**，它的元件（`_results_view()` 的 children）移進 `scr-fleet`，放在 `fleet-detail` 之後。
- 「資料」「比較兩段時間」分頁**這一版不做**（資料來源卡已在「趨勢與異常」裡；時段比較只能選示範資料，屬 P1-7 範圍）。
- 監控設定、資料管理、歷史分析維持全站工具頁（4.3 節「監控設定縮成新增產線」不在本批）。

### 2.2 網址格式（根路徑＋查詢字串；`dcc.Location(id="url", refresh=False)`）

| 畫面 | 標準網址（canonical） |
|---|---|
| 首頁 | `/`（查詢字串為空） |
| 產線頁・趨勢與異常 | `/?line=<pid>` |
| 產線頁・待辦 | `/?line=<pid>&tab=events` |
| 產線頁・模型與版本 | `/?line=<pid>&tab=versions` |
| 全廠告警待辦 | `/?page=events` |
| 監控設定／資料管理／歷史分析 | `/?page=settings`／`/?page=data`／`/?page=analysis` |
| 流程中的頁（精靈、時段比較、批次） | `/?page=wizard`／`segview`／`batchquick`／`batchwiz` |

- 用查詢字串、不用路徑：不撞 `/operator-manual`、`/_dash-*`，Flask 不必加路由。pid 一律 `urllib.parse.urlencode` 編碼；參數順序固定 `line, tab` 或 `page`；`tab=trend` 省略。**每個狀態只有一種寫法**（canonical），否則同一畫面會推兩筆歷史、上一頁壞掉（T-U1）。
- 網址鍵用英文短字（`line`、`tab`、`page`）：畫面上不顯示，使用者看到的文字全是中文（開放問題 Q3）。
- 直接開或重新整理：
  - `line=` 找不到（打錯、已刪除）：已刪除的線照開「模型與版本」可還原（沿用 `_history_body` 的還原入口）；完全找不到 → 首頁並顯示「找不到這條產線：<pid>」。
  - `page=wizard` 但記憶體裡沒有進行中的精靈（`wiz-proc` 空）→ 監控設定（精靈的半成品不在網址裡，這一版不承諾保留）。
  - 其他流程頁直接開即可（它們本來就是從空白開始）。

已用隔離探針實測機制（Dash 4.4.1，`scratchpad\p1\uiflow\A\cycle_probe.py`，不 import repo）：同一個 callback 同時 Input／Output `url.search` 與 `screen`（`allow_duplicate`、`prevent_initial_call="initial_duplicate"`），`refresh=False` 時 callback 寫入 `search` 會 pushState；按上一頁兩次依序回到 `?line=A`、首頁，下一頁回到 `?line=A`；直接開 `?line=B` 進到 B；debug 模式沒有錯誤。拆成兩個 callback 的對照組（`cycle_probe_split.py`）在此版本也沒報循環錯誤，但仍採單一 callback（§4.1 理由）。探針程序已依 PID 停止。

---

## 3. 改動點（函式級）

### 3.0 與 P1-6 的銜接原則
- P1-6 的 `wb.reentry_block(tl)` 留在 `_run` 的狀態區（合併後只出現一次）；`_timeline_fig` 簽名不變，P1-6 的回歸段標記照畫。
- `fleet._realtime_view`、`fleet.realtime_figure`、`detail_panel` **預設行為不變**（P1-6 的 T-R14 用預設的 `line_detail_data` 輸出呼叫，照樣通過）。合併頁走新的「延後」資料（§3.3），由**資料**決定畫法，不另開旗標分支。
- 若 P1-6 尚未合入，本設計照樣可做；後到的一方照既有結果 rebase，不改對方測試。

### 3.1 網址與分頁（批次 U1；`frontend/workbench.py`、`frontend/demo_app.py`）

**workbench.py（純函式，放在 NAV／TITLES 旁）**
```python
LINE_TABS = (("trend", "趨勢與異常"), ("events", "待辦"), ("versions", "模型與版本"))
LINE_SCREENS = ("fleet", "results")   # results＝合併前的舊名，只為相容（§3.3）；沒有 callback 再寫入它

def page_state(screen, *, line=None, evt_line=None, hist_line=None) -> dict
    # → {"page": ..., "line": pid|None, "tab": "trend"|"events"|"versions"|None}
    # fleet/results＋line → line/trend；events＋evt_line → line/events；events 無線 → page events；
    # history＋hist_line → line/versions；home → page home；其他 screen → page=<screen>
def url_search(state) -> str           # canonical 查詢字串（首頁＝""）
def parse_search(search) -> dict       # 未知 page／tab → 首頁／trend；容錯不拋例外
def line_tabs(pid, name, status, active) -> html.Div
    # 分頁列：頁首「產線：名稱 ＋ 狀態」＋三個分頁按鈕；目前分頁加 className active、aria-current
```
分頁按鈕的 id（**沿用既有路由 callback，不新增路由**；都帶 source 以免和首頁列的按鈕同 id）：
- 趨勢與異常：`{"type": "line-tab", "pid": pid}` → 加為 `_open_line` 的第二個 Input
- 待辦：`{"type": "ui-events", "pid": pid, "source": "tab"}` → 既有 `_events_for_line`
- 模型與版本：`{"type": "ui-history", "pid": pid, "source": "tab"}` → 既有 `_enter_history`

`shell(old_layout)`：在 `pg-page-subtitle` 與 screens 之間加 `html.Div(id="line-tabs")`。

**demo_app.py**
- `app.layout` children 加 `dcc.Location(id="url", refresh=False)`（shell 會把有 id 的非 scr- 元件收進 stores 區）。
- 新 callback `_sync_url`（**唯一**寫 `url.search` 的 callback）：
  - Inputs：`url.search`、`screen.data`、`fleet-line.data`、`evt-product.data`、`hist-proc.data`
  - State：`wiz-proc.data`
  - Outputs：`url.search`、`screen.data`（dup）、`fleet-line.data`（dup）、`evt-product.data`（dup）、`evt-scope.children`（dup）、`hist-proc.data`（dup）、`bundle-store.data`（dup）
  - `prevent_initial_call="initial_duplicate"`
  - 觸發者是 `url`（含上一頁／下一頁）或初次載入（`triggered_id is None`）：`parse_search` → 目標狀態；與目前狀態相同 → 全部 `no_update`；不同 → 寫狀態（產線頁同時寫 `bundle-store = fleet.line_bundle(...)`），`url.search` 為 `no_update`。
  - 觸發者是狀態：`url_search(page_state(...))`，與目前 `search` 不同才輸出（相同＝`no_update`，不推重複歷史）。
  - 為什麼單一 callback：狀態→網址與網址→狀態放在同一個函式，Dash 會把自己輸出又是自己輸入的那一圈當作已完成而不再觸發；拆成兩個 callback 時兩邊會互相再觸發一次，靠「相同就 no_update」才停，順序依賴瀏覽器端排程（對照探針在此版本沒出錯，但不把正確性押在排程上）。
- 新 callback `_line_tabs(screen, fleet-line, evt-product, hist-proc, registry-refresh)` → `line-tabs.children`／`style`：`page_state(...)["line"]` 有值才顯示；產線名稱與狀態讀 `AssetStore(_REGISTRY).get_process`（讀不到顯示 pid、不拋錯）。
- `_open_line`：多一個 Input（`line-tab`）、多一個 Output `bundle-store`（dup）＝`fleet.line_bundle(...)`。
- `_events_for_line`：`source == "tab"` 時同既有帶線行為（不需改碼，只需確認）。
- `_shell_state`：不改（頁首標題仍是區段名；產線名稱在分頁列）。

### 3.2 產線的「證據模型」（批次 U2；`frontend/fleet.py`、`frontend/demo_app.py`）

- 新純函式 `fleet.line_bundle(registry_path, models_dir, workspace_dir, pid) -> dict | None`：即 `demo_app._open_model` 現在的本體（套用線 → `{"process_id": pid, "offline_binding": True}`；有現役 → `{bundle_path, dataset, process_id, display_name}`；沒有現役 → `None`）。
- 寫 `bundle-store` 的地方一律是**導覽動作本身**（不另設「跟著 fleet-line 走」的衍生 callback，避免把精靈的待啟用版本預覽蓋掉）：`_open_line`、`fleet._fleet_select`（多一個 Output `bundle-store`，dup）、`_sync_url`、`_built_results`。
- `_built_results`（精靈 ⑤「查看健康指標」）：回傳 `(bundle, "fleet", bundle["process_id"])`，即同一條線的產線頁、證據區顯示待啟用版本（既有提示「這是尚未啟用的版本 vN」照列）。
- `_open_model` 與所有 `open-model` 按鈕**移除**（合併後沒有「另一頁」可去）。

### 3.3 合併「產線明細」與「異常證據」（批次 U2）

**fleet.py**
- `line_detail_data(..., with_timeline: bool = True)`：`False` 時**不呼叫** `score_timeline`、也不呼叫 `live_realtime`，`realtime` 改成
  `{"deferred": True, "current_status", "current_health", "pending", "evidence_time", "live": bool(asset.get("stream"))}`（全部來自 `assets_overview` 的 asset，與首頁同一份）。其餘欄位（alarms、model_info、source）照舊。預設 `True`＝既有呼叫與 P1-6 測試不變。
- `_realtime_view(rt)`：`rt.get("deferred")` → 只畫一行摘要＋說明（文字見 §5.1），不畫圖、不放 `reentry_block`（判定在下方證據區）。
- `detail_panel(detail)`：`open-model` 按鈕移除（合併後的 `deferred` 資料本來就沒有點可畫；預設路徑的按鈕也一起移除，見 §7 測試調整）；`查看與處理此製程事件` 移除（由分頁「待辦」取代，同一頁不放兩個去待辦的鈕）。
- `layout()`：`fleet-detail` 之後依序放
  `html.Div(id="line-evidence", role="region", tabIndex=-1)`（P1-8 儀表面板）、
  再放原 `_results_view()` 的元件（由 demo_app 傳入，見下）。
- `_fleet_detail`（tick 不再收合展開區，U3 的「每 60 秒整塊重畫」）：呼叫 `line_detail_data(..., with_timeline=False)`；新增 `State/Output("fleet-detail-key")`＝`hashlib.sha256(json.dumps(d, sort_keys=True, default=str))`；**只有觸發者是 tick 且雜湊相同**時回 `no_update`。延後模式下這個函式只讀名冊、待辦與總覽，不再評分，所以每分鐘重算是輕的。

**demo_app.py**
- `app.layout`：移除 `scr-results`；`_VIEWS` 移除 `"scr-results"`；`scr-fleet` 改為 `html.Div(_fleet.layout() + _results_view(), id="scr-fleet")`（`_results_view` 裡的 `← 製程監控` 按鈕刪除，`btn-results-home` 從 `_route` 移除）。
- `_show_screen`：移除 `scr-results` 輸出；`"results"` 視同 `"fleet"`（相容既有 30 處測試以 `"results"` 呼叫 `_run`；沒有 callback 再寫入 `"results"`，見 §8 待清理）。
- `_run(screen, bundle, name, window)`：條件改 `screen not in wb.LINE_SCREENS`；`bundle is None`（沒有現役的線）回一句「這條線還沒有現役模型，沒有可看的趨勢；請到『模型與版本』分頁」，不再寫「請先建立模型」。結果區裡的「前往此製程的告警待辦」移除（分頁取代）。其餘不動（P1-6 會在這裡放 `reentry_block`）。
- `_detail`（點窗下鑽）：見 §3.5。
- `wb.TITLES["fleet"]` 副標改白話（§5.1）；`TITLES["results"]`、`PARENTS["results"]` 保留但註明「舊名，只供相容」。

### 3.4 版本時間軸與步驟條（批次 U4；`frontend/workbench.py`、`frontend/demo_app.py`）

- 新純函式 `wb.version_timeline(models, bindings, *, current_model_id, head_binding_id) -> list[dict]`：只重排既有紀錄，不新增資料。
  - 每個模型 `m`：`created_at` →「建立 v{n}」（`created_by`、驗收摘要 `acceptance_brief`；`pending_activation` 時加「待啟用」）；有 `activated_at` →「啟用 v{n} 為現役」（`activated_by`、`activation_note`；效能未驗證時加 `UNVERIFIED_TAG`）；舊紀錄沒有 `activated_at` 但是現役 →「v{n}（舊紀錄：建立即為現役）」；`deleted` →「v{n} 已刪除」。
  - 每個工作區版本 `b`（`ReplayWorkspace.history(registry, pid)`）：`action=initial` →「封存原登錄版本快照 r0」；一般套用 →「套用工作區 r{n}（`evidence_label`）」；`action=rollback` →「回退：改用 r{目標} 的內容，記為 r{n}」。執行人與理由取 `approval.actor`／`approval.note`。
  - 依時間排序（同時間：v 先於 r），標出「目前使用」：有工作區使用版本 → head 那一筆；否則現役 v。
- 新純函式 `wb.lifecycle_steps(pid, *, models, bindings, n_checks, n_candidates, n_comparisons, n_validations) -> list[dict]`：五步各 `{key, label, count|None, done, button}`。數字讀不到（listing 拋錯或紀錄沒有線的欄位）→ `None`，畫面寫「—」不寫 0（Rule 12）。各清單用哪個欄位對到這條線（`validations()` 有 `process_id`；檢查報告、候選、比較紀錄的欄位 **NOT VERIFIED**，實作者先查）。
- 步驟按鈕 id `{"type": "ui-step", "pid": pid, "step": s}` → 新 callback `_open_step`：
  - 檢查 → `screen=data`、`dm-action=check`、`dm-model=` 這條線現役模型 id（Dropdown 的選項由 `catalogs` 後到，值是否保留 **NOT VERIFIED**，不行就只切模式並在步驟條寫「請在『已保存的連續模型版本』選 v{n}」）
  - 新模型、比較 → `dm-action=candidate`（沒有任何模型的線 → 精靈 `build-cta` 同路徑）
  - 驗證 → 同既有 `ui-validation`（`dm-action=validate`、`rv-process=pid`）
  - 啟用／回退 → 有待啟用 v → 留在本頁（捲到版本表的啟用欄）；套用線 → 同驗證（回退區在那裡）
- `_history_body`：在既有 head 區之後插入步驟條與時間軸（版本表、稽核表照舊在下方）；`← 監控設定` 按鈕刪除（分頁列與上一頁取代）。

### 3.5 從事件到儀表（批次 U3；P1-8）

**資料層（描述用數字，不是判斷）**
- `episodes.direction_of(mean, std, X, column, *, variable, data_column=None)`：在既有 `{"variable", "z", "text"}` 之外加 `column`（模型欄名）、`data_column`（資料欄名，預設同 column）、`value`（這段平均，有效值）、`normal_mean`、`normal_sd`（模型保存的 `mspc_.mean_`／`std_`，原單位）。四捨五入 4 位有效數字。z 的算法不變。
- `episodes.direction_text`：保留現有開頭「{name} 約高於正常 3.2 個波動」（既有測試斷言這幾個字），有 `value`／`normal_mean` 時在後面加「（這段平均 152.3，正常約 120.1）」；`|z| < 1` 的句子同樣附上。舊紀錄沒有這些欄位 → 照舊。
- 呼叫端：`demo.window_detail`（既有）照傳；`monitor._window_body` 多傳 `data_column=(scorer.get("feature_map") or {}).get(raw, raw)`。待辦的 `direction` 從此帶原單位數字（不重算舊件）。
- 新函式 `demo.variable_trend(name, data_column, start, end, *, pad_rows, max_points=400) -> dict`：讀 `[start−pad, end+pad)` 這段原始資料的那一欄（`st-…` 資料流用 `workspace_datasets.stream_rows`，其餘 `registry.build`），超出資料範圍就截掉；長度超過 `max_points` 用分箱平均降採樣（圖形用）。回傳 `{"x"（時間戳或列號）, "x_kind", "v", "worst": [start, end]}`。不載模型、不評分。`pad_rows = 10 × (end − start)`（前後各 10 段）。`stream_rows` 對超出範圍的行為 **NOT VERIFIED**，實作者先用資料流長度截。

**畫面**
- 新純函式 `fleet.variable_trend_figure(trend, direction) -> go.Figure`：一條數值線；有 `normal_mean`／`normal_sd` 時加「正常平均」虛線與「平均 ± 3 個正常波動」淡底；最嚴重那一段加淡紅底。沒有正常範圍時不畫帶並在圖下寫原因。
- `demo_app._event_evidence_view(incident_id)`（待辦卡片「查看異常證據」與產線頁共用）改成由上而下：
  1. 主因卡（`wb.instrument_card(item)`，新純函式）：主因儀表、偏高或偏低、偏多少（§5.2）。資料取**待辦已存的** `top_cause`／`direction`／`top_contributors`，不重算。
  2. 儀表趨勢圖：`variable_trend` ＋ `variable_trend_figure`。資料來源依最嚴重證據的 `source_mode`：
     - `static` → `evidence["dataset"]`（沒有就 `p["dataset"]`），列號＝`it["window"]`。
     - `stream` → `stream_dataset_name(evidence["stream_id"])`，欄名用 `direction["data_column"]`。**不再拿登錄資料集重算**（見下方既有缺陷）。
     - `workspace` → 不畫（列號是報告段內列號），沿用既有指路文字，但主因卡照樣顯示。
  3. 一起偏的參數（前 5）：名稱＋「在前 5 名中的占比」（分數 / 前 5 名總和，百分比），不再顯示原始分數（審查報告「偏移貢獻 95145.574 沒有正規化」）。
  4. `static` 且是品質種類或舊待辦沒有 `top_contributors` → 沿用既有 `window_detail` 重算路徑（既有測試 `test_a_evidence_drill_follows_the_window_and_model_of_the_cases_worst_evidence` 不變）。
- **既有缺陷（順手發現，未實跑，NOT VERIFIED）**：HEAD 的 `_event_evidence_view` 只特別處理 `workspace`，即時資料流的待辦（`source_mode="stream"`，`window` 是資料流列號）會用 `p["dataset"]` 的列重算，指到不同的資料。上面的 `stream` 分支順便修掉，並補 T-I4。
- 產線頁告警列 `fleet._alarm_history_view`：每件加一行 `direction_text`，「偏移肇因」改成「主因儀表」，加按鈕「看這支儀表的趨勢」`{"type": "line-evidence", "id": iid}`。新 callback `demo_app._line_evidence`：Input 這些按鈕與 `fleet-line`；按鈕 → `line-evidence.children = _event_evidence_view(iid)`；換線 → 清空（不留別條線的面板）。
- 點窗下鑽 `demo_app._detail` 的「一般」檢視：加 `direction_text(d["direction"])` 一行，以及同一張 `variable_trend_figure`（名稱解析沿用 `_detail` 既有的即時線／登錄資料分支）。並把錯的提示「切換導覽列的「工程師指標」」改成「展開上方「判讀顯示與門檻試算（選用）」，選「工程師指標」可看完整排序」。這讓還沒開成待辦的告警也能 2 次點擊看到儀表趨勢（首頁 → 產線頁 → 點紅 ×）。

---

## 4. 目標路徑與點擊次數

計數規則（§6.1 的模擬器照此算）：**點擊**＝使用者按一次按鈕、分頁、圖上的點或展開區；**切換畫面**＝`screen` 的值改變。同頁換線、展開、下鑽只算點擊。

| 任務 | 目標路徑 | 點擊 | 切換 |
|---|---|---|---|
| T1 交接 | 首頁〔A：查看製程與異常〕→ 產線頁（告警列已寫「主因儀表 xx 偏高…」）〔看這支儀表的趨勢〕→〔切換其他產線〕〔B：查看此產線〕（同頁，網址變）→〔分頁：待辦〕 | 5 | **2**（現況 6） |
| 首頁 → 儀表趨勢（已有待辦） | 首頁〔查看製程與異常〕→〔看這支儀表的趨勢〕 | **2** | 1 |
| 首頁 → 儀表趨勢（還沒開成待辦） | 首頁〔查看製程與異常〕→〔點時間線紅 ×〕 | **2** | 1 |
| 從待辦一步到儀表 | 待辦卡片本身寫主因儀表與偏高偏低（0 次）；〔查看異常證據〕→ 偏多少＋趨勢 | 1 | 0 |
| T8 看版本 | 首頁〔查看製程〕→〔分頁：模型與版本〕（時間軸＋步驟條） | 2 | 2（現況 4） |
| 上一頁 | 產線 B → 上一頁 → 產線 A → 上一頁 → 首頁 | — | — |

---

## 5. 畫面文字草稿（白話）

### 5.1 產線頁
- 分頁列：`產線：1號反應器　● 需要確認`　〔趨勢與異常〕〔待辦（2）〕〔模型與版本〕
  （待辦數讀 asset 的 `active_incidents`；讀不到不寫數字）
- 頁首副標（`TITLES["fleet"]`）：「這條產線的狀態、異常與證據都在這一頁；網址可以存成書籤或傳給同事。」
- 摘要（延後模式 `_realtime_view`）：「最後一段：需要確認　健康度 0.520（資料時間 2026-10-09 08:00，台灣時間）。完整趨勢、換線回來的判定與逐段原因在下方「趨勢與異常證據」，計算需要一點時間。」
- 證據區標題：「趨勢與異常證據」；說明：「點時間線上的點，看那一段是哪支儀表、偏高還是偏低。」
- 沒有現役模型：「這條線還沒有現役模型，沒有可看的趨勢；請到「模型與版本」分頁建立或啟用。」
- 網址找不到產線：「找不到這條產線：<pid>。可能已被移除或網址打錯；已移除的產線可到監控設定的「已移除的製程」查看與還原。」

### 5.2 主因卡與儀表趨勢（P1-8）
- 標題：「INC-0007 · 是哪支儀表」
- 「主因儀表：TIC-205（資料欄 xmeas16）」（沒有位號對照時只寫欄名，並小字「可在 tags 對照檔設定現場位號」）
- 偏高：「偏高：這段平均 152.3，正常約 120.1，高了 32.2（約 3.2 個正常波動）」
- 偏低：「偏低：這段平均 87.4，正常約 120.1，低了 32.7（約 3.3 個正常波動）」
- 不明顯：「數值本身沒有明顯偏高或偏低（這段平均 121.0，正常約 120.1，約 0.1 個正常波動）。異常在於它和其他儀表的關係改變——每支儀表都還在正常範圍內也可能發生，這正是本系統要抓的情況。」
- 舊待辦沒有原單位數字：「偏高約 3.2 個正常波動（這件是較早開立的待辦，沒有保存原單位的數字）」
- 圖標題：「TIC-205 在異常前後的數值」；圖例：「數值」「正常平均」「正常時大多數資料的範圍（平均 ± 3 個正常波動）」「最嚴重的一段」
- 圖下說明：「顯示最嚴重那一段的前後各 10 段。曲線在範圍內不代表沒事：系統看的是幾支儀表之間的關係。」
- 一起偏的儀表表頭：「一起偏的儀表（前 5 名）」「在前 5 名中的占比」
- 套用版本的待辦（不畫圖）：沿用既有文字，前面加主因卡。
- 品質種類：「這件是品質量測偏移，不是單一儀表偏移；請看下方品質證據。」

### 5.3 模型與版本
- 步驟條標題：「這條線的模型怎麼更新」；五步：「① 檢查新資料」「② 建新模型（候選）」「③ 和現役比較」「④ 驗證」「⑤ 啟用或回退」
  每步小字：「已做 3 次，最近 2026-10-08」／「還沒做」／「—（讀不到紀錄）」；按鈕：「去檢查」「去建候選」「去比較」「去驗證」「去啟用」或「去回退」
- 時間軸標題：「版本時間軸（監控設定的 v 與資料管理的 r 排在一起）」
- 列：「2026-10-08 14:02　建立 v2（待啟用）　王工程師　驗收：…」「2026-10-08 15:10　啟用 v2 為現役　王工程師　理由：…」「2026-10-09 09:00　套用工作區 r1（離線回播・效能未驗證）　李主任　理由：…」「2026-10-09 11:30　回退：改用 r0 的內容，記為 r2　李主任」；目前使用的那一列加「← 目前使用」

---

## 6. 測試清單（Rule 9：每條寫 WHY；先紅後綠）

### 6.1 導覽模擬器（`tests/test_line_page_nav.py` 新檔內的輔助類別）
用真的 callback 函式、假的 `ctx`（沿用 `test_navigation_ui.trigger` 寫法）。狀態 `{screen, fleet-line, evt-product, hist-proc, bundle-store, search}` 與瀏覽器歷史 `history: list[str]`。
- `click(callback, triggered_id, *args)`：呼叫導覽 callback，把輸出寫回狀態；點擊數 +1；`screen` 改變則切換數 +1。
- 每次狀態改變後呼叫 `_sync_url`（triggered=`screen`），輸出的 `search` 若不同於目前 → `history.append`（＝pushState）。
- `back()`：`history.pop()`，以新的最後一筆呼叫 `_sync_url`（triggered=`url`），寫回狀態。
- `AssetStore`、`fleet.line_bundle` 用 monkeypatch 回固定值（不碰真資料夾）。

### 6.2 P1-5

| # | 測試 | WHY |
|---|---|---|
| T-U1 | 所有狀態 `parse_search(url_search(s)) == s`；所有標準網址 `url_search(parse_search(q)) == q`；`line` 含中文、空白、`&` 時往返不變 | 同一畫面兩種寫法會推兩筆歷史，上一頁要按兩次或卡住；可分享的連結必須能還原同一畫面 |
| T-U2 | 模擬器走 T1（§4）：切換數 ≤ 2、點擊數 ≤ 5；途中每一步 `search` 都帶正確的 `line`／`tab` | 審查驗收「T1 切換 6 → 2 以內」；計數用 callback 輸出算，不靠人工走查 |
| T-U3 | 模擬器：首頁 → A → B（同頁換線）→ 待辦分頁，連按三次上一頁依序回到 B 趨勢、A 趨勢、首頁；每次 `bundle-store.process_id` 等於畫面上的線；再按下一頁回到 A | 審查驗收「上一頁回到上一個畫面」；而且回去時證據區不能留著另一條線的模型（U6-f 的「畫面停在上一條線」） |
| T-U4 | 初次載入 `?line=P&tab=events`（triggered None）→ `screen=events`、`evt-product=P`、`evt-scope` 寫「目前篩選：P 的名稱」；`?line=P` → `screen=fleet`、`bundle-store` 是 P 的現役 | 書籤與貼給同事的連結要直接開到那條線那個分頁 |
| T-U5 | `?line=不存在` → 首頁＋「找不到這條產線」；`?page=wizard` 且 `wiz-proc` 空 → 監控設定；`?page=亂打` → 首頁；都不拋例外 | 壞連結不能整頁錯誤，也不能開一個沒有對象的精靈 |
| T-U6 | 狀態沒變（例如 `registry-refresh` 觸發重畫）時 `_sync_url` 回 `no_update`，歷史長度不變 | 每次刷新都推一筆歷史，上一頁就得按很多次才離開同一畫面 |
| T-U7 | `app.callback_map`：只有 `_sync_url` 輸出 `url.search`；把各 callback 的「輸入→輸出」接成圖（同一 callback 內自己輸出又輸入的屬性拆成兩個節點，照 dash-renderer 的作法），`url.search` 不在跨 callback 的迴圈裡 | 跨 callback 的網址↔狀態迴圈會互相再觸發，順序依賴瀏覽器端排程；這條鎖住「只有一個地方寫網址」 |
| T-U8 | 全 app layout 掛上分頁列後 id 不重複（沿用 `test_live_layout_keeps_progress_stores_and_has_no_duplicate_ids` 的 `ids`）；分頁按鈕與首頁列、產線頁按鈕同時掛著也不撞 id | Dash 對重複 id 直接整頁錯誤；首頁內容一直掛著（只是隱藏） |
| T-U9 | `_line_tabs`：fleet／events（有線）／history 顯示分頁列且 active 正確；全廠待辦（沒有線）不顯示 | 全廠待辦掛著某條線的分頁會讓人以為只看那條線 |
| T-U10 | `line_detail_data(..., with_timeline=False)` 時 `demo.score_timeline`、`fleet.live_realtime` 被 monkeypatch 成拋例外仍成功；`detail_panel` 結果沒有 `open-model`、含「完整趨勢…在下方」 | 合併頁只算一次（現況兩頁各算 13–15 秒）；摘要必須和首頁同一份 asset，不能另算出不同結果 |
| T-U11 | 延後摘要的狀態、健康度、待確認旗標與 `assets_overview` 對這條線的 asset 相同；`_run` 對同一條線的時間線最後一段的持續告警與 asset 一致 | P0-9／監控批次 6 的「三處一致」合併後不能退化成「摘要一套、證據一套」 |
| T-U12 | `_fleet_detail`：tick 觸發且資料相同 → `no_update`；待辦狀態改變後 tick → 重畫 | 現況每分鐘整塊重畫會把使用者展開的「模型資訊」收起來（審查 U3），但有新資料時仍要更新 |
| T-U13 | `_built_results`（精靈 ⑤）→ `screen=fleet`、`fleet-line`＝該線、`bundle-store`＝精靈的待啟用模型；接著同頁換線再換回 → 改成現役（不再是預覽） | 精靈的預覽不能被導覽蓋掉，也不能在之後一直冒充現役 |
| T-U14 | `version_timeline`：v1 建立（舊紀錄無 activated_at、現役）、v2 建立待啟用、v2 啟用、r0 封存、r1 套用、r2 回退到 r0 → 依時間排序、文字分別含「舊紀錄：建立即為現役」「待啟用」「啟用 v2 為現役」「套用工作區 r1」「回退：改用 r0 的內容，記為 r2」，且只有 head 那一列有「目前使用」 | 審查「v 與 r 兩套編號沒有排成同一條時間軸」；主管要一眼看出現在用哪一版、怎麼來的 |
| T-U15 | `lifecycle_steps`：某清單讀不到 → 該步 `count is None`、畫面寫「—」不寫 0；`_open_step` 驗證步 → `(data, validate, pid)`，檢查步 → `dm-action=check` | 不能把「讀不到」寫成「沒做過」（Rule 12）；步驟條要帶著這條線過去，不讓人重選（審查 T5 重選 4 次） |

### 6.3 P1-8

| # | 測試 | WHY |
|---|---|---|
| T-I1 | `direction_of`：`value − normal_mean ≈ z × normal_sd`（四捨五入誤差內）；`text` 仍含「約高於正常 2.0 個波動」並含「這段平均」「正常約」 | 「偏多少」要用原單位講，且必須和既有 z 一致（不能兩個數字各說各話）；舊句型的測試不壞 |
| T-I2 | 用 synthetic 做一段「每支儀表都在正常範圍內、只有相關性翻轉」的窗：模型判超標、主因的 `|z| < 1`，`direction_text` 寫「沒有明顯偏高或偏低…關係改變」，`variable_trend` 的值全在「平均 ± 3 個波動」之內 | 本專案存在的理由：隱性偏移單看一支儀表是正常的；畫面若只說「偏高 0.1 個波動」或用範圍帶讓人以為沒事，就把這個價值丟了。偵測停了這條也會紅（主因、超標由真模型算） |
| T-I3 | `variable_trend`：登錄資料集回傳 `[start−pad, end+pad)` 截在資料範圍內、`worst` 正確；`st-…` 名稱只呼叫 `stream_rows`（monkeypatch `registry.build` 拋例外） | 趨勢必須畫在真的那幾列；資料流不得退回登錄資料 |
| T-I4 | `source_mode="stream"` 的待辦：`_event_evidence_view` 不呼叫 `demo.window_detail`／`registry.build`（拋例外仍成功），主因卡與偏高偏低來自待辦已存欄位，趨勢讀 `stream_dataset_name(stream_id)` | HEAD 的證據頁會用登錄資料集的列重算資料流待辦，指到別的資料（既有缺陷） |
| T-I5 | 模擬器：首頁〔查看製程與異常〕→ 告警列〔看這支儀表的趨勢〕＝2 次點擊；`line-evidence` 含主因儀表名稱、「偏高」或「偏低」、一張 `dcc.Graph`；換線後 `line-evidence` 清空 | 審查驗收「從總覽到儀表趨勢 3 次點擊以內」；別條線的面板不能留著 |
| T-I6 | 待辦卡片本身（`wb.event_list`）含主因與偏高偏低（0 次點擊）；〔查看異常證據〕一次後含偏多少與趨勢圖 | 「從事件一步查到是哪支儀表」 |
| T-I7 | 舊待辦（`direction` 只有 variable／z）：面板寫「沒有保存原單位的數字」、圖沒有範圍帶、不拋例外；`direction=None` 時不寫偏高偏低 | 不得替舊紀錄編出數字（Rule 12）；舊資料仍要能開 |
| T-I8 | 一起偏的儀表表格：占比合計 100%（四捨五入誤差內），輸出不含原始分數字串 | 現場看不懂未正規化的「95145.574」 |
| T-I9 | `_detail` 一般檢視含 `direction_text` 與趨勢圖，不含「切換導覽列」 | 還沒開成待辦的告警也要能 2 次點擊看到儀表；錯的指路提示（審查 T1 #8）要拿掉 |
| T-I10 | `test_a_evidence_drill_follows_the_window_and_model_of_the_cases_worst_evidence` 原樣通過 | static 待辦仍用最嚴重證據的模型與窗重算（既有意圖） |

### 6.4 真瀏覽器煙霧測試（每批完成報告附輸出；隔離資料夾、指定 port、依 PID 停止）
首頁 → A → 分頁待辦 → 上一頁 → 上一頁：網址與畫面依序回到 A、首頁；重新整理停在 A；debug 模式工具列沒有錯誤數；告警列「看這支儀表的趨勢」出圖。

---

## 7. 既有測試要調整的地方（逐條列出，不寫「意圖都承接」）

| 測試 | 調整 | 意圖是否保留 |
|---|---|---|
| `test_navigation_ui::test_line_selection_opens_that_line_without_retraining` | `_open_line` 回傳多一個 `bundle-store`；ctx 的 triggered 以 `ui-line` 為準 | 保留（開那條線、不重訓） |
| `test_navigation_ui::test_resuming_training_cannot_use_the_last_viewed_other_process_model` | `_built_results` 回 `(bundle, "fleet", "A")` | 保留（A 的預覽歸 A） |
| `test_navigation_ui::test_removed_wizard_process_cannot_resume_into_new_orphan_events` | `_built_results` 的 no_update 數 2 → 3 | 保留 |
| `test_workbench_ui::test_remounted_action_button_does_not_route_from_an_old_click` | 刪除 `_open_model` 那一行斷言（函式移除）；另在 T-U8 鎖 `line-tab` 舊點擊不路由 | 意圖由 `_open_line` 的同樣斷言承接 |
| `test_navigation_ui::test_each_screen_has_one_visible_panel_and_one_parent_workspace` | `_show_screen` 輸出少一個；`"results"` 顯示 `scr-fleet` | 保留 |
| `_run("results", …)` 的 30 處 | **不改**（`LINE_SCREENS` 相容） | — |
| P1-6 的 T-R14／T-R15 | **不改**（預設路徑不變） | — |

---

## 8. 風險、不做的事、待清理

**風險**
1. 靜態線打開產線頁仍要算一次完整回播（約 12–15 秒）；切到「待辦」分頁再回來會再算一次（`_run` 以 `screen` 觸發）。比現況（兩頁各算）少一次，但沒有快取。若實測太慢，另案在 `_run` 加「同一個模型、同一條線不重算」的鍵（要動 `_run` 輸出個數與 30 處測試，本批不做）。
2. 監控批次與 P1-6 都在改 `_run`、`fleet.py`；U2、U3 排在 P1-6 A2 之後，衝突時以函式名重新定位、不改對方測試。
3. `realtime_figure` 在合併後的畫面上不再使用（只剩測試與預設路徑）。不刪（Rule 3、P1-6 剛改過），列入待清理。
4. `"results"` 這個舊 screen 名稱只為相容測試存在，列入待清理（之後一次把 30 處測試改成 `"fleet"`）。
5. 網址只帶「頁、線、分頁」：資料管理的模式與已選資料、監控設定的焦點、精靈進度不在網址裡；上一頁回到這些頁時看到的是記憶體裡最後的狀態，重新整理則回到空白（與現況相同）。
6. 「正常範圍帶」用平均 ± 3 個正常波動，只是畫圖；若讓人誤當規格界限，反而削弱「隱性偏移」的說明。已用圖下文字與 T-I2 防守；是否要帶，見開放問題 Q1。
7. Dash 4.4.1 的機制以隔離探針驗證；換 Dash 版本要重跑 T-U7 與 §6.4。

**不做（本批）**
- 「資料」「比較兩段時間」分頁；監控設定縮成「新增產線」；全站「目前產線」帶進監控設定與資料管理（U6）。
- 首頁列直接顯示主因儀表、依嚴重度與未結件數排序、姓名只輸入一次、統一「計算中」、自動捲到結果、危險動作確認、用語表（P1-9）。
- 「計算中」以外的長任務進度；儀表單位（資料版本有宣告單位，但登錄示範資料沒有；本批只寫數字，單位列入後續）。
- 偵測器、告警規則、待辦開立規則一律不動。

---

## 9. 建議批次（每批：先補測試→紅→綠；`pytest tests/` 全綠、mypy 淨新增 0 才 commit；commit 前依 CLAUDE.md 派 ≥2 視角獨立紅隊）

| 批次 | 內容 | 測試 | 依賴 |
|---|---|---|---|
| **U1 網址與分頁** | `wb.page_state`／`url_search`／`parse_search`／`line_tabs`、`shell` 加 `line-tabs`、`dcc.Location`、`_sync_url`、`_line_tabs`、`_open_line` 加分頁輸入與 `bundle-store` 輸出、`fleet.line_bundle` | T-U1–T-U9、T-U13 的導覽部分、§7 前三列 | 無（可先於或平行 P1-6；只碰路由與 shell） |
| **U2 合併明細與證據** | `line_detail_data(with_timeline=False)`、`_realtime_view` 延後摘要、`detail_panel` 移按鈕、`fleet.layout` 收 `_results_view`、移除 `scr-results`／`_open_model`、`_run` 條件與無模型句、`_fleet_detail` tick 雜湊、`_built_results` | T-U10–T-U13、§7 其餘 | U1、**P1-6 A2 之後** |
| **U3 從事件到儀表** | `direction_of`／`direction_text` 加欄位、`monitor._window_body` 傳 `data_column`、`demo.variable_trend`、`fleet.variable_trend_figure`、`wb.instrument_card`、`_event_evidence_view` 改寫（含 stream 修正）、告警列與 `_line_evidence`、`_detail` 一般檢視 | T-I1–T-I10 | U2（`line-evidence` 容器在合併頁）；monitor 部分在監控批次之後（已完成） |
| **U4 版本時間軸與步驟條** | `wb.version_timeline`、`wb.lifecycle_steps`、`_open_step`、`_history_body` 插入 | T-U14、T-U15 | U1 |

建議順序：P1-6 A1 → U1（可與 A2 平行）→ P1-6 A2 → U2 → U3 → U4。

---

## 10. 開放問題（請主代理或使用者裁決）

- **Q1** 儀表趨勢圖要不要畫「正常範圍帶（平均 ± 3 個正常波動）」？帶的好處是一眼看出偏多少；壞處是隱性偏移時曲線常在帶內，可能讓人以為沒事。設計採「畫帶＋圖下明講『在範圍內不代表沒事』」。
- **Q2** 產線頁這一版只做三個分頁（趨勢與異常／待辦／模型與版本），審查報告建議的「資料」「比較兩段時間」延後，可以嗎？
- **Q3** 網址用英文短鍵（`?line=…&tab=events`），畫面文字全中文，可以嗎？（中文鍵會被瀏覽器編成一長串 %E7…，不好貼也不好讀。）
- **Q4** 靜態線每次回到「趨勢與異常」分頁要再算 12–15 秒，接受還是要另案做快取？
- **Q5** 既有缺陷：即時資料流待辦的「查看異常證據」用登錄資料集的列重算（未實跑，依程式碼推得）。本設計在 U3 一起修；若要更早修，可單獨成一個小批次。

## 附：本設計用到的證據
- 程式碼：`frontend/demo_app.py`（`_route`、`_open_line`、`_open_model`、`_built_results`、`_show_screen`、`_run`、`_detail`、`_events_for_line`、`_event_evidence_view`、`_history_body`）、`frontend/fleet.py`（全檔）、`frontend/workbench.py`（NAV／TITLES／shell／overview／settings_list／episode_notes／event_list）、`frontend/replay_workspace.py`（`navigate`、`bound_panel`）、`src/health_index/deploy/episodes.py`（`direction_of`、`direction_text`）、`demo.py`（`window_detail`、`incident_detail`）、`monitor.py`（`_window_body`、`_stream_detail`、evidence 欄位）。
- 審查報告第 4 節與 P1-5、P1-8；`phase1_by_label.json` 的 ux:T1／T2／T8 走查；`p2_ux_critic.txt` U2、U3、U4、U6；`ux_issues.txt`。
- 隔離探針：`scratchpad\p1\uiflow\A\cycle_probe.py`、`cycle_probe_split.py`（結果見 §2.2）。
