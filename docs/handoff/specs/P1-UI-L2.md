# P1-UI-L2 網址與分頁——實作規格

- **依據 commit**：39d5cc8＋P1-UI-L1（commit 待補）。補記：撰寫期間 L1 已 commit 為 `9fb2a81`（交接同步 `28e58c1`）；本規格引用的
  `frontend/demo_app.py`、`frontend/fleet.py`、`frontend/workbench.py`、`src/health_index/deploy/demo.py`、`tests/test_line_page_l1.py`、
  `tests/test_navigation_ui.py`、`tests/test_workbench_ui.py` 與撰寫時的工作樹逐檔相同（已用 `cmp` 比對）。下文「檔案:行」以 `9fb2a81` 為準；
  行號會變，**以函式名為主**。
- **設計章節**：`docs/handoff/designs/p1/uiflow_design_final.md` §2.1（最後一點：側欄與標題）、§2.6、§8.6、§9 L2；原始設計
  `uiflow_design_A.md` §2.2、§3.1、§6.1、§6.2；探針 `designs/p1/uiflow_probes/cycle_probe.py`、`cycle_probe_split.py`；
  `docs/handoff/next_batches.md` §10（範圍與驗收、行為驗證）。
- **使用者裁決**：`decisions_log.md` 2026-10-10「畫面流程設計後」Q1（目前使用者只記在分頁：可分享網址用新分頁打開要重填，畫面已寫明）、
  Q3（新字串一律寫「產線」）。設計者已自行裁定、本規格照用：網址用英文短鍵（`uiflow_design_final.md` §11 末段）。
- **相依批次**：UI-L1（`9fb2a81`，已完成）、UI-G1（`2849882`，`wb.shell` 已有目前使用者欄）。沒有需要先讀的相依規格。
  後續批次會用到本批：L3（「到待辦處理 INC-xxxx」按鈕用本批的 `inc:` 來源；T-I2b 用本批的導覽）、L4（`ui-step`／`_open_step` 要加進本批 T-U3 的 `_CASES` 與 `_NAV_WRITERS`，否則 `test_tu3_every_callback_that_navigates_has_a_case` 會紅）。
- **預估改動檔案**：`frontend/workbench.py`、`frontend/demo_app.py`、`frontend/fleet.py`、`frontend/assets/workbench.css`、
  `tests/test_line_page_l2.py`（新）、`tests/test_line_page_l1.py`（2 行）、`docs/operator_manual.html`、`docs/guides/deploy_guide.md`（網址格式）、
  `docs/handoff/designs/p1/uiflow_design_final.md`（§2.6 末加一行註記）、`docs/devlog/2026-10-xx.md`、`docs/devlog/README.md`、
  `docs/index.html`（重產）、交接檔（`docs/handoff/README.md` §2.2、`progress_log.md`、`checkpoint.md`）。**`src/` 一個字都不改**。
- **撰寫者自驗（不是獨立審查）**：在暫存複本照本規格做了一份原型（`scratchpad\specs\L2\proto`）：附錄 A 的測試在 `9fb2a81` 上全紅
  （原因是函式／參數不存在，不是 import 錯誤）、原型上全綠；§3 的每個函式與原型逐一比對 AST（去掉 docstring）相同；受影響的既有測試檔在原型上全綠
  （7 條失敗是暫存複本沒有 `data/tep` 與 `docs/`，在未改的複本上同樣失敗，與本批無關）；mypy 對 `src/health_index frontend` 淨新增 0；
  隔離瀏覽器（port 8302）走過 §7 的主要路徑。
- **獨立審查（第 1 輪，兩位）**：架構確定性（NEEDS_CHANGES：2 must）、對照程式碼查證（OK）。處理見 §11；本版已照審查修訂。修訂後在另一份
  暫存複本（`scratchpad\specs\L2fix\copy`，由 repo `git ls-files` 建立再照本規格套用）重驗：附錄 A **52 條**在 `9fb2a81` 全紅、修訂後全綠；
  §5.2 的 41 個變異（M1–M41，含 M18 照 §5.2 的做法實際套用）全部被抓到；§6 列的既有測試檔 159 綠、7 紅（同上，複本缺 `data/tep`、`docs/`）。
  mypy 未對修訂重跑（修訂只改 3 行程式、沒有新型別）。修訂沒有重跑瀏覽器（§7 的新預期依讀碼與審查者的瀏覽器實測寫成，見 §11）。

---

## 0.1 與設計不同之處（擇一並說明理由；照這裡做，不要改回設計原文）

| # | 設計原文 | 本規格 | 理由 |
|---|---|---|---|
| D1 | §2.1「同一條線切換分頁時…頁首標題用產線名稱」 | 三個分頁的頁首標題、副標一律用 `wb.TITLES["fleet"]`（「製程監控 / 產線頁」）；**產線名稱寫在分頁列**「產線：名稱」 | 設計只給 `_shell_state` 加 `evt-product`、`hist-proc`（沒有 `fleet-line`），趨勢分頁的標題本來就是 `TITLES["fleet"]`；三個分頁同一個標題不跳動，名稱只寫一次、`_shell_state` 不必讀登錄檔 |
| D2 | §2.6 `line-asset` Store：`{pid, status, health}` | `{pid, status, pending}` | 分頁列不顯示健康度（摘要就在正下方）；首頁對「最後一段單次超標」會寫「待確認」，分頁列不帶 `pending` 會把它藏掉。只存畫面用得到的（Rule 2） |
| D3 | §2.6 壞網址只寫「`line=` 找不到 → 首頁＋說明」「`page=wizard` 沒有精靈 → 監控設定」 | 另加：(a) 三種情況都在頁首下方 `url-notice` 寫一行說明（精靈那句設計沒寫）；畫面一有變動就清掉說明——包括畫面變得與網址相同時（例：照說明按「新增監控製程」進到精靈，網址本來就是 `?page=wizard`）；(b) **已移除（軟刪除）的線**改開它的「模型與版本」並說明；(c) 網址分支**從不改寫網址列**，壞網址留在網址列 | (a) 不默默換頁（Rule 12）；說明只對它說明的那一刻成立，留著就變成錯的話（審查 must，§11）；(b) 已移除的線在登錄裡找得到，還原入口在「模型與版本」，開趨勢分頁只會看到「找不到此產線」；(c) Dash `dcc.Location` 只能 pushState，若在網址分支改寫網址，按上一頁會回到壞網址又被推回來（上一頁陷阱） |
| D4 | §2.6 `_sync_url` Outputs 清單 | 多一個輸出 `url-notice.children`（新元件，放在 `wb.shell`） | D3 的說明要有地方顯示；這個元件只有 `_sync_url` 寫 |
| D5 | §2.6「狀態→網址相同就 no_update」 | 比的是**解析後的畫面**（`parse_search(search) == page_state(...)`），不是網址字串 | 使用者貼上的網址參數順序不同、空白寫成 `%20` 而標準寫法是 `+`，字串不同但同一個畫面；比字串會多推一筆歷史（變異 M1 驗證） |
| D6 | §8.6 T-U3 參數表含 `ui-step` | 本批不含 `ui-step`；另加 `_built_results`（精靈「查看健康指標」）、`fleet-next`，以及 `_route` 的 `btn-events-home`、`btn-hist-home`、`settings-resume`、`nav-data` 與 `_events_for_line` 的 `evt-clear`（共 21 例）；另一條測試從實際註冊的 callback 找出所有寫導覽 Store 的函式，必須與表 `_NAV_WRITERS` 相同 | `ui-step` 是 L4 才建的步驟條按鈕，現在不存在；L4 規格要把 `_open_step` 加進 T-U3 的 `_CASES` 與 `_NAV_WRITERS`（之後任何批次同理，§9）。T-U3 以 **callback** 為單位：每個寫導覽 Store 的 callback 至少一例；`btn-events-home`、`btn-hist-home`、`evt-clear` 是「離開產線分頁」的出口，所以另列。同一 callback 的其他觸發者不逐一列：`build-cta`、`dm-build-first` 屬 `_enter_wizard`（要先有可建模的線或資料版本，回傳的仍是 `screen="wizard"`／`"data"`），`ui-config`、`home-setup`、`settings-clear` 屬 `_open_settings`（同一個 `return "settings", …`），`_route` 其餘按鈕（`nav-segview`、`home-build-batch` 等）只換 `screen` 的值。`batch_onboarding._batch_finish`（存批次分析後回歷史分析）也寫 `screen`，但要先建批次模型，不放進 `_CASES`（在 `_NAV_WRITERS` 標明例外）；它走的是同一個「畫面→網址」分支，T-U7 鎖住沒有迴圈 |
| D7 | §2.6 分頁列 `line_tabs(pid, name, status, n_todo, active)` | `line_tabs(pid, name, status, n_todo, active, *, pending=False, removed=False)` | D2 的 `pending`；已移除的線只留「模型與版本」分頁（D3-b），否則按「趨勢與異常」是死路 |
| D8 | L1 留下的兩處（L1 devlog「與設計不同之處」） | 沒有現役模型的線，證據區改指「上方『模型與版本』分頁」；手冊的待辦入口改成「產線頁的『待辦』分頁」 | L1 時分頁還不存在才暫時指到別處；L2 有了分頁就照設計 §2.2／§2.8 改回 |
| D9 | 首頁 `wb.overview` 的燈號文字是函式內的區域字典 | 提到模組層 `wb.STATUS_LABELS`（內容一字不改），首頁與分頁列共用 | 分頁列的**基本燈號字**（需要確認／未觸發告警／待建模／無法判斷／過期）要和首頁同一組；複製一份會在 G5a／G5b 改字時分岔（Rule 11；`test_home_and_tab_bar_share_one_set_of_lamp_words` 鎖住）。這是本批唯一的「搬動既有程式」，行為不變。**只共用基本燈號字**：首頁狀態欄另有的「○ 待啟用（vN）」（只有待啟用版本的線）、「停機門檻需設定」（`STOP_GAP_STATUS`）、「換線回來觀察中」小字，分頁列刻意不帶（`line-asset` 不帶 `pending_version`／`stop_gap_conflict`；細節在正下方的摘要）。同一條線首頁可能寫「○ 待啟用（v2）」而分頁列寫「待建模」、首頁寫「停機門檻需設定」而分頁列寫「無法判斷」——列為已知限制（§8）。不採「line-asset 多帶兩個旗標」：要把 `overview` 狀態格的判斷抽成共用函式，動到首頁（Rule 2、Rule 3） |
| D10 | §2.1 草圖、§2.6：分頁列有燈號（三個分頁都一樣） | **燈號只在「趨勢與異常」分頁顯示**；「待辦」「模型與版本」分頁的分頁列只有名稱、（已移除標記）與三個分頁 | `line-asset` 只在趨勢分頁由 `_fleet_detail` 更新（設計不准分頁列另評分）。帶到另外兩個分頁會是舊的——例：首頁 → A（「未觸發告警」）→ 回首頁 → 自動監控對 A 開新案 → 按 A 的「處理事件 (1)」，分頁列寫「未觸發告警」、下面卻列著待處理的案（Rule 12）；直接開 `?line=B&tab=events` 時則根本沒有燈號。只在剛算好的分頁顯示，就不會出現舊燈號，兩種情況也一致（審查 should，§11）。`pending`（待確認）小字同理只在趨勢分頁 |

---

## 1. 目標與不做的事

**白話目標**：網址要帶著「在哪一頁、看哪條產線、哪個分頁」（例：`/?line=1-tep&tab=events`）。這樣：

1. 瀏覽器「上一頁」回到上一個畫面（不再直接離開系統），「下一頁」再回來；
2. 重新整理停在原畫面；
3. 網址可以存成書籤、貼給同事，打開就是那條線那個分頁；
4. 產線頁上方多一條分頁列「產線：1號反應器　需要確認　〔趨勢與異常〕〔待辦（2）〕〔模型與版本〕」（燈號只在「趨勢與異常」分頁出現，D10），
   三個分頁之間切換時側欄固定亮「製程監控」；
5. 網址打錯或產線不見時不報錯，回到首頁並說明原因；離開那個畫面說明就消失。

**本批不做（留給誰）**

- 「資料」「比較兩段時間」分頁、監控設定縮成新增產線、全站目前產線帶進監控設定與資料管理：設計 §2.1 本批不做；比較兩段時間＝T7。
- 資料管理的模式與已選資料、監控設定的焦點、精靈進度、待辦的篩選與搜尋字**不寫進網址**（設計 A §8 風險 5）：上一頁回到這些頁時看到的是記憶體裡最後的狀態，重新整理則回到空白（與現況相同）。
- 版本時間軸、步驟條、拿掉 `← 監控設定`（`btn-hist-home`）：L4。待辦頁的 `← 製程監控`（`btn-events-home`）不動。
- 「到待辦處理 INC-xxxx」按鈕本身、從待辦到參數：L3（本批只讓 `_events_for_line` 認得 `inc:` 來源）。
- 首頁「處理事件 (n)」改名、「製程」改「產線」：G5a／G5b。
- 直接開 `?line=P` 時首頁的初次 callback 先跑一輪：設計 §2.6／§10 列為風險、不處理（實測見 §10-2）。
- 偵測器數學、告警計數、開案與去重、啟用關卡、任何存檔格式：都不動。

---

## 2. 現況（`9fb2a81`）

| 位置 | 現況 | 問題 |
|---|---|---|
| 全站 | `grep -rn "dcc.Location" frontend/` 0 筆 | 網址永遠是 `/`：上一頁離開系統、重新整理回首頁、不能分享 |
| `demo_app.app.layout`（demo_app.py:112–166） | Store：`screen`（116）、`bundle-store`（118）、`hist-proc`（128）、`run-key`（133）…；`wb.shell`（demo_app.py:3507）把有 id、不是 `scr-` 開頭的子元件收進頁面最上方的 stores 區 | 要放在畫面中間的新元件（分頁列、說明列）不能放 `app.layout`，要放 `wb.shell` |
| `screen` 的寫入者 | `_route`（demo_app.py:856–874，主要寫入者）、`_open_line`（877–886）、`_open_settings`（889–903）、`_built_results`（1040–1048）、`_enter_wizard`（1052–1079）、`_enter_history`（1082–1090）、`_events_for_line`（3163–3181）、`replay_workspace.navigate`（replay_workspace.py:537–541）、`batch_onboarding._batch_finish`（batch_onboarding.py:225） | 每個都只改 `screen`／線，沒有任何地方同步網址 |
| `fleet-line` | Store 在 `fleet.layout()`（fleet.py:707）；主要寫入者 `_fleet_select`（fleet.py:739–750），另有 `_open_line`、`_built_results`（allow_duplicate） | — |
| `evt-product`、`evt-scope`、`evt-filter`、`evt-query` | 都在 `_events_view()`（demo_app.py:751–781）；主要寫入者 `_events_for_line` | `_events_for_line` 不看從哪個畫面來、不認得 `inc:` 來源 |
| `_open_line`（demo_app.py:877–886） | Input 只有 `{"type":"ui-line","pid":ALL}` | 沒有分頁列的「趨勢與異常」入口 |
| `_shell_state`（demo_app.py:3156–3160） | Input 只有 `screen`；`wb.PARENTS.get(screen, screen)` 決定側欄 | 在某條線的待辦／版本頁，側欄亮「告警待辦」「監控設定」、標題跳成別區 |
| `fleet._fleet_detail`（fleet.py:766–783） | 只輸出 `fleet-detail.children`；內部 `line_detail_data(..., with_timeline=False)` 已算好這條線的 asset（L1） | 分頁列要燈號，現在沒有便宜的來源（設計：不得另跑 `assets_overview`） |
| `wb.shell`（workbench.py:341–372） | `pg-page-subtitle`（368）之後直接接各畫面 | 沒有分頁列、說明列的位置 |
| `wb.TITLES`（workbench.py:23–35） | `fleet`、`results` 副標「這條產線的狀態、待辦線索與完整趨勢都在這一頁。」 | 沒提到分頁與網址 |
| `wb.overview`（workbench.py:1750 起；1772–1773 區域變數 `labels`） | 首頁燈號文字 | 分頁列要用同一組字（D9） |
| `_run`（demo_app.py:2448–2450） | 沒有現役模型時寫「請按上方『管理此製程的監控基準』建立模型，或到版本紀錄啟用待啟用的版本。」 | L1 暫時寫法（D8） |
| `docs/operator_manual.html` 第 77 行 | 「按首頁該列 處理事件 (件數)，或側欄「告警待辦」再篩選這條線。」 | L1 暫時寫法（D8）；L1 拿掉了產線頁上「去這條線待辦」的按鈕，L2 由分頁取代 |

Dash 版本 4.4.1（`.venv`）。`dcc.Location` 原始碼（`dash/dcc/dash_core_components.js.map` 的 `Location.react.js`）：`refresh=False` 時 callback
改 `search` → `pushState` 一筆；上一頁／下一頁（popstate）→ 元件 `setProps({search})` 觸發以 `url.search` 為 Input 的 callback；
第一次掛上時把 `window.location.search` 填進 `search`（不推歷史）。dash-renderer（`dash_renderer.dev.js` 約 3170 行
「Prune circular callbacks that have completed the loop」）：一個 callback 被自己（直接或經過別的 callback）的輸出再觸發時會被剪掉，
所以「自己輸出又是自己輸入」不會無限迴圈。

---

## 3. 修改步驟（依施工順序）

### 3.0 施工順序總覽

1. 新增 `tests/test_line_page_l2.py`（**附錄 A 全文照抄**）。在未改的程式上跑：52 條全紅，失敗原因是 `AttributeError`（`wb.URL_PAGES`、
   `wb.page_state`、`wb.STATUS_LABELS`、`ui._sync_url`、`ui._line_tabs` 不存在）、`TypeError`（`_open_line`／`_events_for_line`／`_shell_state`
   多給了參數）、`KeyError`（`_fleet_detail` 只回一個值）或 `AssertionError`（T-U7、T-U7b、導覽 callback 表、文字指向分頁：新 callback
   還沒註冊、文字還是 L1 的）。**不得**是收集階段的 import 錯誤（測試檔沒有在模組層引用新名稱）。
2. `frontend/workbench.py`（§3.1）。
3. `frontend/assets/workbench.css`（§3.2）。
4. `frontend/fleet.py`（§3.3）。
5. `frontend/demo_app.py`（§3.4，依小節順序）。
6. 既有測試 `tests/test_line_page_l1.py` 改 2 行（§6）。
7. 跑 `tests/test_line_page_l2.py`（52 綠）→ §6 列的既有測試檔 → 全套 `pytest tests/` → mypy 比對 → 變異測試（§5.2）。
8. 文件（§8）→ 行為驗證（§7）→ 獨立複審 → devlog → commit（照 `batch_protocol.md`）。

### 3.1 `frontend/workbench.py`

**(1) import**：第 2 行 `import json` 之後加一行：

```python
from urllib.parse import parse_qs, urlencode
```

**(2) 副標常數**：在 `TITLES = {` 那一行（約 23 行）**之前**加：

```python
# 畫面流程定稿 L2（§2.6）：產線頁三個分頁共用的副標
LINE_PAGE_SUBTITLE = ("這條產線的趨勢、待辦與模型版本分成三個分頁；網址帶著產線與分頁，可以存成書籤或傳給同事"
                      "（對方要自己填目前使用者）。")
```

並把 `TITLES` 的兩列改成（標題不變，只換副標）：

```python
          "fleet": ("製程監控 / 產線頁", LINE_PAGE_SUBTITLE),
          ...
          "results": ("製程監控 / 產線頁", LINE_PAGE_SUBTITLE),  # 舊名，只供相容（L1）
```

**(3) 網址與分頁的純函式**：在 `run_key` 之後、`def button(` 之前加入下列整段（內容照抄；docstring 可照抄）：

```python
# ---------------- 畫面流程定稿 L2（§2.6）：網址與分頁 ----------------
# 網址鍵與值一旦發出去（書籤、傳給同事）就不能改名：line／tab／page；tab 的值 events／versions（trend 省略）；page 的值就是
# 畫面名（URL_PAGES）。T-U1 用固定字串鎖住。
LINE_TABS = (("trend", "趨勢與異常"), ("events", "待辦"), ("versions", "模型與版本"))
TAB_SCREENS = {"trend": "fleet", "events": "events", "versions": "history"}
URL_PAGES = ("events", "settings", "data", "analysis", "wizard", "segview", "batchquick", "batchwiz")


def _home_state():
    return {"page": "home", "line": None, "tab": None}


def page_state(screen, *, line=None, evt_line=None, hist_line=None):
    """目前畫面 → 網址要表達的狀態 ``{"page", "line", "tab"}``（L2 §2.6；純函式）。產線頁三個分頁——fleet／results＋
    fleet-line、events＋evt-product、history＋hist-proc——是 ``page="line"``；不帶線的告警待辦是 ``page="events"``；不帶線的
    版本頁歸監控設定；URL_PAGES 裡的畫面照名字；其餘（home、沒有線的 fleet、None、未知）是首頁。"""
    if screen in LINE_SCREENS and line:
        return {"page": "line", "line": str(line), "tab": "trend"}
    if screen == "events" and evt_line:
        return {"page": "line", "line": str(evt_line), "tab": "events"}
    if screen == "history":
        if hist_line:
            return {"page": "line", "line": str(hist_line), "tab": "versions"}
        return {"page": "settings", "line": None, "tab": None}
    if screen in URL_PAGES:
        return {"page": screen, "line": None, "tab": None}
    return _home_state()


def url_search(state):
    """狀態 → 標準網址查詢字串（每個狀態只有一種寫法；首頁＝""）。產線代號一律 urlencode（中文、空白、&、+、% 都安全）；
    參數順序固定 line、tab；tab=trend 省略。"""
    state = state if isinstance(state, dict) else {}
    page = state.get("page")
    if page == "line" and state.get("line"):
        pairs = [("line", str(state["line"]))]
        if state.get("tab") in ("events", "versions"):
            pairs.append(("tab", state["tab"]))
        return "?" + urlencode(pairs)
    if page in URL_PAGES:
        return "?" + urlencode([("page", page)])
    return ""


def parse_search(search):
    """網址查詢字串 → 狀態（容錯、不拋例外；None、空字串、亂碼都可以）。有 line 就是產線頁（同時有 page 時以 line 為準；
    重複的鍵取第一個）；tab 不是 events／versions 一律當趨勢；page 不在 URL_PAGES（含空的、亂打的、home）→ 首頁。
    不查登錄：找不到的產線、沒有進度的精靈由 demo_app._url_target 處理。"""
    q = parse_qs(str(search or "").lstrip("?"))
    line = (q.get("line") or [""])[0]
    if line:
        tab = (q.get("tab") or ["trend"])[0]
        return {"page": "line", "line": line, "tab": tab if tab in ("events", "versions") else "trend"}
    page = (q.get("page") or [""])[0]
    if page in URL_PAGES:
        return {"page": page, "line": None, "tab": None}
    return _home_state()


def line_tabs(pid, name, status, n_todo, active, *, pending=False, removed=False):
    """產線頁的分頁列（L2 §2.6）：「產線：名稱」＋燈號（基本燈號字與首頁相同 STATUS_LABELS；首頁另有的「○ 待啟用（vN）」
    「停機門檻需設定」不帶；status=None＝不顯示：沒有這條線已算好的燈號，或不在趨勢分頁）＋三個分頁按鈕（順序固定：
    趨勢、待辦、版本；目前分頁帶 aria-current="page"）。按鈕 id 沿用既有路由（不新增路由 callback）：趨勢 {"type":"line-tab","pid"}
    （_open_line）、待辦 {"type":"ui-events","pid","source":"tab"}（_events_for_line）、版本
    {"type":"ui-history","pid","source":"tab"}（_enter_history）——source="tab" 讓它們和首頁列的同類按鈕不同 id。
    待辦數 n_todo=None＝讀不到，寫「件數讀不到」不寫 0。已移除的線只留「模型與版本」（還原入口在那裡）。
    分頁只換頁，不得用 danger 樣式（T-D2 反向規則）。"""
    head = [html.Strong(f"產線：{name}")]
    if removed:
        head += [html.Span("已移除", className="pg-status unknown"), html.Small("可在「模型與版本」查看紀錄與還原")]
    elif status is not None:
        head.append(html.Span(STATUS_LABELS.get(status, "未知"), className=f"pg-status {status}"))
        if pending:
            head.append(html.Small("待確認：最後一段單次超標"))
    ids = {"trend": {"type": "line-tab", "pid": pid}, "events": {"type": "ui-events", "pid": pid, "source": "tab"},
           "versions": {"type": "ui-history", "pid": pid, "source": "tab"}}
    labels = dict(LINE_TABS)
    labels["events"] = "待辦（件數讀不到）" if n_todo is None else f"待辦（{n_todo}）"
    tabs = [html.Button(labels[key], id=ids[key], n_clicks=0,
                        className="pg-line-tab active" if key == active else "pg-line-tab",
                        **({"aria-current": "page"} if key == active else {}))
            for key, _ in LINE_TABS if not removed or key == "versions"]
    return html.Div([html.Div(head, className="pg-line-tabs-head"),
                     html.Nav(tabs, className="pg-line-tabs-row", **{"aria-label": "這條產線的分頁"})],
                    className="pg-line-tabs")
```

**(4) `shell(old_layout)`**：在 `html.Div(id="pg-page-subtitle", className="pg-page-subtitle"),` 之後、`*screens,` 之前加兩行：

```python
            html.Div(id="url-notice"),  # L2 §2.6：網址打不開指定畫面時的說明（只由 _sync_url 寫；內層 wb.notice 已是 role=status）
            html.Div(id="line-tabs"),  # L2 §2.6：產線頁分頁列（只由 _line_tabs 寫；不是產線頁時是空的）
```

`url-notice` 外層**不加** `role`：裡面放的 `wb.notice()` 本身已是 `role="status"`，外層再加會形成巢狀即時區域，讀屏軟體可能念兩次（T-U8 鎖住）。

**(5) `STATUS_LABELS`（D9）**：在 `def overview(` 之前加：

```python
# 首頁「狀態」欄與產線頁分頁列共用的燈號文字（L2 從 overview 的區域變數提出來，內容一字不改）
STATUS_LABELS = {"alarm": "需要確認", "healthy": "未觸發告警", "placeholder": "待建模", "data_unavailable": "無法判斷",
                 "stale": "過期（自動監控未更新）"}
```

並把 `overview` 裡的

```python
    labels = {"alarm": "需要確認", "healthy": "未觸發告警", "placeholder": "待建模", "data_unavailable": "無法判斷",
              "stale": "過期（自動監控未更新）"}
```

換成一行 `    labels = STATUS_LABELS`（上方原有的 P1-M6 註解保留）。`overview` 其餘不動。

### 3.2 `frontend/assets/workbench.css`

檔尾（第 149 行之後）加兩行（視覺細節 NOT VERIFIED，W 走查再看）：

```css
/* 畫面流程定稿 L2：產線頁分頁列（§2.6）、網址打不開時的說明 */
.pg-line-tabs{margin:-14px 0 20px;border-bottom:1px solid var(--line)}.pg-line-tabs-head{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:6px}.pg-line-tabs-head strong{font-size:16px}.pg-line-tabs-head small{color:var(--amber);font-size:12px}.pg-line-tabs-row{display:flex;gap:4px;flex-wrap:wrap}.pg-line-tab{background:transparent;border:0;border-bottom:3px solid transparent;border-radius:0;padding:8px 14px;min-height:40px;font-size:14px;color:#3e5875;cursor:pointer}.pg-line-tab:hover{background:#eef3f8}.pg-line-tab.active{border-bottom-color:var(--blue);color:var(--ink);font-weight:650}#url-notice:not(:empty){margin:-12px 0 16px}
```

### 3.3 `frontend/fleet.py`

**(1) `layout()`**：在 `dcc.Store(id="fleet-detail-sig"),` 那一行（行尾有 L1 的註解，原樣保留在那一行）之後加：

```python
        dcc.Store(id="line-asset"),  # L2 §2.6：分頁列的燈號＝_fleet_detail 已算好的 asset（{pid, status, pending}）
```

**(2) `register()` 內的 `_fleet_detail`**：decorator 第一行改成兩個輸出，Inputs／State 不變；函式本體改成：

```python
    @app.callback(Output("fleet-detail", "children"), Output("line-asset", "data"),
                  Input("fleet-line", "data"), Input("events-refresh", "data"), Input("fleet-detail-sig", "data"),
                  Input("screen", "data"), Input('registry-refresh', 'data'), Input("src-result", "data"),
                  State(*_wb.CURRENT_USER), prevent_initial_call=True)
    def _fleet_detail(pid, _e, _sig, screen, _r=None, src=None, actor=None):
        """產線頁上方（L1）：延後摘要、告警列、資料來源卡、模型資訊。tick 不再是 Input（改由 _fleet_tick 的簽名決定）。
        L2（§2.6）：另輸出 line-asset＝這條線已算好的燈號 {pid, status, pending}，給分頁列用（分頁列不另評分）。"""
        if screen not in _wb.LINE_SCREENS:
            return no_update, no_update
        if not pid:
            return html.Div("點上方任一產線 → 查看歷史健康記錄／告警歷史／模型資訊。",
                            style={"color": "#51607a", "background": "#f6f7f9", "padding": "14px",
                                   "borderRadius": "10px", "marginTop": "8px"}), None
        try:
            d = line_detail_data(registry_path, models_dir, incidents_path, pid, workspace_dir=workspace_dir,
                                 with_timeline=False)
        except Exception as e:  # 誠實降級，不吞錯
            return html.Div(f"❌ 載入產線失敗：{e}", style={"color": _BAD}), {"pid": pid, "status": None, "pending": False}
        a = d.get("asset") or {}
        return (detail_panel(d, source_result=src, actor=actor),
                {"pid": pid, "status": a.get("status"), "pending": bool(a.get("pending"))})
```

`line-asset` 只有 `_fleet_detail` 寫（主要輸出，不加 allow_duplicate）。`fleet.py` 其他函式不動。

### 3.4 `frontend/demo_app.py`

**(1) `app.layout`**：在 `dcc.Store(id="run-key"),  # L1 …` 那一行**之後**加一行（`wb.shell` 會把它收進 stores 區）：

```python
        dcc.Location(id="url", refresh=False),  # L2 §2.6：網址（只由 _sync_url 寫；refresh=False＝改網址不重新載入整頁）
```

**(2) `_open_line`**：加第二個 Input（`line-tab`），參數順序因此變成 `(clicks, tabs=None, bundle=None)`：

```python
@app.callback(Output("screen", "data", allow_duplicate=True), Output("fleet-line", "data", allow_duplicate=True),
              Output("bundle-store", "data", allow_duplicate=True),
              Input({"type": "ui-line", "pid": ALL}, "n_clicks"), Input({"type": "line-tab", "pid": ALL}, "n_clicks"),
              State("bundle-store", "data"), prevent_initial_call=True)
def _open_line(clicks, tabs=None, bundle=None):
    """首頁 → 產線頁（L1：一併帶這條線下方完整趨勢的 bundle；與目前相同就不寫 bundle-store，回到同一條線不重算）。
    L2：產線頁分頁列的「趨勢與異常」（line-tab）也走這裡。重新掛載的按鈕（值 0）不是點擊。"""
    t = ctx.triggered_id
    if not isinstance(t, dict) or not ctx.triggered[0].get("value"):
        return no_update, no_update, no_update
    if not any((tabs if t.get("type") == "line-tab" else clicks) or []):
        return no_update, no_update, no_update
    new = _fleet.line_bundle(_REGISTRY, _MODELS_DIR, _DATA_DIR, t["pid"])
    return "fleet", t["pid"], (no_update if new == bundle else new)
```

**(3) `_run` 沒有現役模型那句（D8）**：只改說明文字的後半，標題不動：

```python
    if not bundle:  # L1 §2.2：沒有現役模型的線（不再寫「請先建立模型」）；L2：分頁有了，指到「模型與版本」分頁
        return (wb.notice("這條線還沒有現役模型", "沒有可看的趨勢；請按上方「管理此製程的監控基準」建立模型，或到上方「模型與版本」"
                          "分頁啟用待啟用的版本。", "unknown"), go.Figure(), go.Figure(), [])
```

`_run` 其餘一字不改（簽名、回傳四元組、30 處測試照舊）。

**(4) `_shell_state`**：

```python
@app.callback([Output("pg-page-title", "children"), Output("pg-page-subtitle", "children")]
              + [Output(id, "className") for id, *_ in wb.NAV],
              Input("screen", "data"), Input("evt-product", "data"), Input("hist-proc", "data"))
def _shell_state(screen, evt_product=None, hist_proc=None):
    """頁首標題、副標與側欄亮哪一項。L2（§2.1、T-U22）：產線頁的「待辦」「模型與版本」分頁（帶線的 events／history）當產線頁
    處理——標題與副標用 TITLES["fleet"]、側欄固定亮「製程監控」，切分頁時不跳；不帶線的全廠待辦、版本頁照舊。
    evt-product、hist-proc 是 Input（不是 State）：從某條線的待辦按上一頁回到全廠待辦時 screen 不變、只有 evt-product 變。"""
    on_line_tab = screen in ("events", "history") and wb.page_state(
        screen, evt_line=evt_product, hist_line=hist_proc)["page"] == "line"
    key = "fleet" if on_line_tab else screen
    title, subtitle = wb.TITLES.get(key, wb.TITLES["home"])
    section = wb.PARENTS.get(key, key)
    return title, subtitle, *["pg-nav-item active" if target == section else "pg-nav-item" for _, target, *_ in wb.NAV]
```

**(5) `_events_for_line` 與新函式**：把 `_events_for_line` 整個換成下面這段，並在它之後（`_event_evidence` 之前）依序加入
`_events_scope`、三個說明常數、`_url_target`、`_sync_url`、`_line_tabs`：

```python
@app.callback(Output("screen", "data", allow_duplicate=True), Output("evt-product", "data"),
              Output("evt-scope", "children"), Output("evt-filter", "value"),
              Output("evt-query", "value"),
              Input({"type": "ui-events", "pid": ALL, "source": ALL}, "n_clicks"), Input("evt-clear", "n_clicks"),
              Input("nav-events", "n_clicks"), State("screen", "data"),
              prevent_initial_call=True)
def _events_for_line(clicks, clear, _nav=0, screen=None):
    """到告警待辦（全廠或某條線）。L2（§2.6）：screen＝按下時所在的畫面——從產線頁「模型與版本」分頁（history）按「待辦」
    分頁時篩選設「全部紀錄」（主管查處理過的件；取代 B5-1 的按鈕），其餘「待處理」；source 以 "inc:" 開頭（L3「到待辦處理
    INC-xxxx」）→ 搜尋欄填那個編號、篩選「全部紀錄」（已關案的也找得到）。"""
    t = ctx.triggered_id
    if not ctx.triggered or not ctx.triggered[0].get("value"):
        return (no_update,) * 5
    if t in ("evt-clear", "nav-events"):
        return "events", None, _events_scope(None), "active", ""
    if not isinstance(t, dict) or not any(clicks or []):
        return (no_update,) * 5
    source = str(t.get("source") or "")
    if source.startswith("inc:"):
        return "events", t["pid"], _events_scope(t["pid"]), "all", source[len("inc:"):]
    flt = "all" if source == "tab" and screen == "history" else "active"
    return "events", t["pid"], _events_scope(t["pid"]), flt, ""


def _events_scope(pid):
    """告警待辦頁「目前篩選」的文字（_events_for_line 與 _sync_url 共用，L2）：沒有線→「全部製程」（字面不改：
    test_navigation_ui 比對）；有線→「目前篩選：名稱」（登錄讀不到用代號）。"""
    if not pid:
        return "全部製程"
    try:
        name = AssetStore(_REGISTRY).get_process(pid)["display_name"]
    except (KeyError, ValueError):
        name = pid
    return f"目前篩選：{name}"


# L2 §2.6 壞網址的說明（url-notice；畫面文字，沒有程式比對）
_URL_NOT_FOUND = "找不到這條產線：{pid}。可能已被移除或網址打錯；已移除的產線可到監控設定查看與還原。"
_URL_REMOVED = "網址指的是已移除的「{name}」，所以改開它的「模型與版本」：這裡可以查看版本與稽核紀錄，也可以在下方還原。"
_URL_NO_WIZARD = "建模精靈的進度不會存在網址裡（重新整理或用新分頁打開就會清空）；已改開監控設定，請從這裡重新開始。"


def _url_target(want, wiz_proc):
    """網址要的畫面 → 實際要開的畫面與說明（L2 §2.6 壞網址；只讀登錄，不寫任何東西）。回傳 (狀態, (標題, 說明) 或 None)。
    - 產線在登錄裡找不到（KeyError）→ 首頁＋「找不到這條產線…」；
    - 登錄讀不到（其他例外）→ 照網址開那條線、不說明（產線頁各區塊自己會寫讀不到的原因；不在這裡猜成「找不到」，Rule 12）；
    - 已移除（軟刪除）的線、要的不是「模型與版本」→ 改開它的「模型與版本」＋說明；
    - page=wizard 但這個分頁沒有進行中的精靈（wiz-proc 空）→ 監控設定＋說明；
    - 其餘照網址。"""
    if want["page"] == "line":
        try:
            p = AssetStore(_REGISTRY).get_process(want["line"])
        except KeyError:
            return {"page": "home", "line": None, "tab": None}, ("網址打不開指定的畫面",
                                                                _URL_NOT_FOUND.format(pid=want["line"]))
        except Exception:  # noqa: BLE001 —— 讀不到登錄由產線頁說明，這裡不猜
            return want, None
        if p.get("deleted") and want["tab"] != "versions":
            return ({**want, "tab": "versions"},
                    ("這條產線已被移除", _URL_REMOVED.format(name=p.get("display_name") or want["line"])))
        return want, None
    if want["page"] == "wizard" and not wiz_proc:
        return {"page": "settings", "line": None, "tab": None}, ("建模精靈沒有進行中的進度", _URL_NO_WIZARD)
    return want, None


@app.callback(Output("url", "search"),
              Output("screen", "data", allow_duplicate=True), Output("fleet-line", "data", allow_duplicate=True),
              Output("evt-product", "data", allow_duplicate=True), Output("evt-scope", "children", allow_duplicate=True),
              Output("evt-filter", "value", allow_duplicate=True), Output("evt-query", "value", allow_duplicate=True),
              Output("hist-proc", "data", allow_duplicate=True), Output("bundle-store", "data", allow_duplicate=True),
              Output("url-notice", "children"),
              Input("url", "search"), Input("screen", "data"), Input("fleet-line", "data"),
              Input("evt-product", "data"), Input("hist-proc", "data"),
              State("wiz-proc", "data"), State("bundle-store", "data"),
              prevent_initial_call="initial_duplicate")
def _sync_url(search, screen, fleet_line=None, evt_product=None, hist_proc=None, wiz_proc=None, bundle=None):
    """唯一寫網址（url.search）的 callback（L2 §2.6、設計 A §3.1；T-U7 鎖住）。兩個方向放在同一個函式：dash-renderer 把
    「自己的輸出又觸發自己」剪掉，不會無限迴圈；拆成兩個 callback 會互相再觸發，順序依賴瀏覽器端排程（探針對照組）。

    - 觸發者是畫面（screen、fleet-line、evt-product、hist-proc 變了）：目前畫面的狀態與網址**解析後**相同 → 不推網址（不推重複
      歷史；不比字串——參數順序不同、空白寫成 %20 或 + 都是同一個畫面），只清掉 url-notice（畫面動過，說明已不適用：例如照
      「沒有進行中的精靈」的說明按「新增監控製程」進到精靈，網址本來就是 ?page=wizard）；不同才輸出標準網址（pushState 一筆）
      並清掉 url-notice。
    - 觸發者是網址（初次載入 triggered_id=None、上一頁／下一頁、貼上的連結）：解析網址、經 _url_target 擋壞網址；與目前畫面
      相同就只寫 url-notice；不同就寫畫面——產線頁趨勢分頁同時寫 bundle-store（fleet.line_bundle，與目前相同不寫），待辦
      同時寫 evt-scope、evt-filter="active"、evt-query=""（與按「待辦」分頁一致）。**這個分支從不寫網址**：不多推歷史；壞網址
      留在網址列，按上一頁也不會被推回來。
    - 每個畫面輸出與目前值相同就回 no_update（不觸發下游重算，例如 fleet-line 相同就不重畫摘要）。"""
    t = ctx.triggered_id
    now = wb.page_state(screen, line=fleet_line, evt_line=evt_product, hist_line=hist_proc)
    if t not in (None, "url"):  # 畫面 → 網址
        if wb.parse_search(search) == now:
            return (no_update,) * 9 + ("",)  # 狀態＝網址：不推歷史；說明（若有）已不適用，清掉
        return (wb.url_search(now),) + (no_update,) * 8 + ("",)
    target, note = _url_target(wb.parse_search(search), wiz_proc)  # 網址 → 畫面
    out: list = [no_update] * 10
    out[9] = wb.notice(note[0], note[1], "warning") if note else ""
    if target == now:
        return tuple(out)
    page, pid, tab = target["page"], target["line"], target["tab"]
    new_screen = wb.TAB_SCREENS[tab] if page == "line" else page
    out[1] = no_update if new_screen == screen else new_screen
    if new_screen == "fleet":
        out[2] = no_update if pid == fleet_line else pid
        new = _fleet.line_bundle(_REGISTRY, _MODELS_DIR, _DATA_DIR, pid)
        out[8] = no_update if new == bundle else new
    elif new_screen == "events":
        line = pid if page == "line" else None
        out[3], out[4], out[5], out[6] = line, _events_scope(line), "active", ""
    elif new_screen == "history":
        out[7] = no_update if pid == hist_proc else pid
    return tuple(out)


@app.callback(Output("line-tabs", "children"),
              Input("screen", "data"), Input("fleet-line", "data"), Input("evt-product", "data"),
              Input("hist-proc", "data"), Input("line-asset", "data"), Input("registry-refresh", "data"),
              Input("events-refresh", "data"), prevent_initial_call=True)
def _line_tabs(screen, fleet_line=None, evt_product=None, hist_proc=None, asset=None, _r=None, _e=None):
    """產線頁的分頁列（L2 §2.6）：只在產線頁三個分頁顯示（wb.page_state 的 page="line"），其餘回 None（空白）。名稱讀登錄
    （讀不到用代號、不拋錯）；待辦數直接數這條線未結（open＋ack）的待辦，讀不到傳 None（寫「件數讀不到」）；燈號只在趨勢
    分頁顯示，只取 _fleet_detail 已算好的 line-asset，而且 pid 要是這條線（不同或沒有就不顯示）——line-asset 只在趨勢分頁
    更新，帶到待辦／版本分頁會是舊的（規格 §0.1 D10）。**不得另跑 assets_overview**（T-U9）。不鎖整頁、不在 dcc.Loading 裡。"""
    st = wb.page_state(screen, line=fleet_line, evt_line=evt_product, hist_line=hist_proc)
    if st["page"] != "line":
        return None
    pid = st["line"]
    try:
        p = AssetStore(_REGISTRY).get_process(pid)
        name, removed = p.get("display_name") or pid, bool(p.get("deleted"))
    except Exception:  # noqa: BLE001 —— 分頁列只是導覽，讀不到名稱照樣顯示代號
        name, removed = pid, False
    try:
        n_todo = sum(1 for i in IncidentStore(_INCIDENTS).list(product=pid) if i.get("status") in ("open", "ack"))
    except Exception:  # noqa: BLE001 —— 讀不到（損壞、被鎖）寫「件數讀不到」，不寫 0
        n_todo = None
    lamp = asset if st["tab"] == "trend" and isinstance(asset, dict) and asset.get("pid") == pid else {}
    return wb.line_tabs(pid, name, lamp.get("status"), n_todo, st["tab"], pending=bool(lamp.get("pending")),
                        removed=removed)
```

各元件與 callback 一覽（實作完後應該就是這樣）：

| 元件 id | 種類 | 放在哪 | 誰寫 |
|---|---|---|---|
| `url` | `dcc.Location(refresh=False)` | `demo_app.app.layout`（shell 收進 stores 區） | 只有 `_sync_url`（`search`）；瀏覽器上一頁／下一頁由元件自己設 |
| `url-notice` | `html.Div`（不加 `role`；內層 `wb.notice` 已是 `role="status"`） | `wb.shell`，副標之後 | 只有 `_sync_url` |
| `line-tabs` | `html.Div` | `wb.shell`，`url-notice` 之後、各畫面之前 | 只有 `_line_tabs` |
| `line-asset` | `dcc.Store`（記憶體） | `fleet.layout()`，`fleet-detail-sig` 之後 | 只有 `_fleet_detail` |
| `{"type":"line-tab","pid"}` | 分頁按鈕 | `wb.line_tabs` | 被 `_open_line` 讀 |
| `{"type":"ui-events","pid","source":"tab"}` | 分頁按鈕 | `wb.line_tabs` | 被 `_events_for_line` 讀 |
| `{"type":"ui-history","pid","source":"tab"}` | 分頁按鈕 | `wb.line_tabs` | 被 `_enter_history` 讀（`_enter_history` **不改**） |

`_enter_history`、`_open_settings`、`_enter_wizard`、`_built_results`、`_route`、`fleet._fleet_select`、`replay_workspace.navigate`、
`batch_onboarding._batch_finish` **都不改**：它們改 `screen`／線之後，`_sync_url` 的「畫面→網址」分支自動推網址。

---

## 4. 資料格式

- **沒有任何存檔格式改變**：不寫 JSON、不寫 SQLite、不改登錄與待辦檔。新元件 `line-asset` 是記憶體 Store（關分頁就沒了）；`url` 是瀏覽器網址。
- **網址是新的對外格式**（書籤、傳給同事）：鍵 `line`、`tab`、`page`，`tab` 的值 `events`／`versions`（`trend` 省略），`page` 的值就是
  `wb.URL_PAGES` 裡的畫面名。這些一旦發出去就**不得改名**（T-U1 用固定字串鎖住；G5a／G5b 用語批次也不能動它們——網址鍵畫面上看不到）。
  這份格式寫進 `docs/guides/deploy_guide.md`「網址格式」一節（§8），給之後的批次（L3、L4、T7、G5）與 IT（可能從別的系統連進來）看。
- 舊資料怎麼讀：不適用（L2 之前網址永遠是 `/`，沒有舊書籤）。
- **不得改字面的字串**（被程式或測試比對）：`"全部製程"`（`evt-scope`；`test_navigation_ui` 比對；改字面留給 G5b 一併處理）；
  `evt-filter` 的值 `"active"`／`"all"`；`screen` 的各畫面名（同時是網址 `page` 值）；按鈕 id 的 `type` 與 `source` 值（`"home"`、
  `"fleet"`、`"tab"`、`"inc:"` 前綴——L3 依賴 `inc:`）；`wb.TITLES` 的鍵；`wb.STATUS_LABELS` 的內容（D9 只搬家）。
- 本批新寫的畫面字串（白話、用「產線」）都沒有被程式比對，可在用語批次調整：§3.1、§3.4 的 `LINE_PAGE_SUBTITLE`、分頁標籤、
  「產線：」「已移除」「可在「模型與版本」查看紀錄與還原」「待辦（件數讀不到）」、三句 `_URL_*`、`_run` 沒有現役模型那句。

---

## 5. 測試計畫

新檔 `tests/test_line_page_l2.py`，**全文見附錄 A，照抄**（52 條；每條 docstring 寫 WHY）。沿用 `test_line_page_l1.py` 的寫法：
`_ids`／`_text`／`_find`／`_FakeApp`；callback 以模組函式或 `register()` 閉包直接呼叫，`ctx` 以 `SimpleNamespace` monkeypatch
（同 `test_navigation_ui.trigger`）。不建模型、不讀真資料夾（假登錄 `_Store`、假 `fleet.line_bundle`、自己的 `incidents.json`；
`demo.assets_overview`、`demo.score_timeline` 被換成拋例外，導覽途中呼叫就紅）。整檔約 3 秒。

導覽模擬器 `_Browser`（設計 A §6.1）：`s`＝導覽相關元件值，`history`＝瀏覽器歷史。點一個導覽 callback → 一次套用它全部輸出 → 若導覽
Store（screen／fleet-line／evt-product／hist-proc）有輸出就以該 Store 為 triggered 呼叫 `_sync_url` 一次（Dash 同一次回應改到的
Input 只觸發一次）→ `_sync_url` 輸出網址就 pushState（丟掉「下一頁」、加一筆）。`back()`／`forward()`＝改 url 後以 `triggered="url"`
呼叫 `_sync_url`，並回傳它的 10 個輸出（測「與目前相同就不寫」）。各 callback 的輸出順序集中在 `_OUTS`（模擬器照它套用），
T-U7b 對實際註冊的 callback 核對 `_OUTS`，模擬器與正式接線不會各說各話。

**之後的批次（常設規則）**：任何批次新增會寫 `screen`／`fleet-line`／`evt-product`／`hist-proc` 的 callback（例：L4 的步驟條 `_open_step`），
**同一批**要把它加進附錄 A 的 `_CASES`（至少一例）與 `_NAV_WRITERS`（函式名 → 例子名），必要時在 `_Browser` 加一個方法、在 `_OUTS` 加它的
輸出；不加的話 `test_tu3_every_callback_that_navigates_has_a_case` 會紅。

### 5.1 每條測試

| 測試函式 | 情境 | 主要斷言 | WHY（拿掉功能時必紅） | 在 `9fb2a81` |
|---|---|---|---|---|
| `test_tu1_url_round_trip_is_exact_and_keys_never_change`（T-U1） | 首頁、8 個 page、6 種產線代號（含中文、空白、`&`、`+`、`%`、`=`、`?`）× 3 分頁 | `parse_search(url_search(s)) == s`；`url_search(parse_search(q)) == q`；固定字串 `""`、`?line=1-tep`、`&tab=events`、`&tab=versions`、`?page=<名>`；`page_state` 各畫面 → 網址 | 同一畫面兩種寫法會推兩筆歷史；分享連結要還原同一畫面；網址鍵改名會讓書籤失效 | 紅 |
| `test_tu3_every_navigation_pushes_exactly_one_entry_and_back_returns`（T-U3，21 例） | `_CASES`：ui-line、line-tab、ui-events（home／tab）、nav-events、ui-history（tab）、hist-cta、nav-settings、btn-new、ui-validation、nav-home、btn-fleet-home、nav-analysis、fleet-open、fleet-next、go-results、btn-events-home、btn-hist-home、evt-clear、settings-resume、nav-data | 點一下歷史剛好 +1、最後一筆＝標準網址；上一頁回原畫面、筆數不變；回到趨勢分頁時 `bundle-store.process_id`＝畫面上的線；下一頁再回來 | 每點一次推一筆、不推中間狀態；上一頁不能留著另一條線的模型（U6-f）；離開產線分頁的出口（← 製程監控、← 監控設定、顯示全部產線）上一頁也回得去 | 紅 |
| `test_tu3_every_callback_that_navigates_has_a_case` | 從 `app._callback_list` 找出所有寫 `screen`／`fleet-line`／`evt-product`／`hist-proc` 的函式 | 函式集合＝`_NAV_WRITERS` 的鍵；表上的例子名＝`_CASES` 的例子名（一一對應）；`_batch_finish`、`_sync_url` 是標明的例外 | 設計 §8.6 要求「對所有導覽 callback」；之後的批次新增導覽 callback 沒放進 T-U3 就沒人守上一頁 | 紅 |
| `test_tu3_back_walks_b_a_home_with_the_evidence_of_the_line_on_screen` | 首頁 → A → 同頁換 B → B 的待辦分頁；另一段：A 的版本分頁 → 待辦 → 上一頁 | 歷史＝`["", "?line=A", "?line=B", "?line=B&tab=events"]`；上一頁 ×3 依序 B、A、首頁，bundle 跟著線；下一頁回 A；從 B 待辦回 B 趨勢時 `_sync_url` 的 `screen`＝`"fleet"`、`fleet-line` 與 `bundle-store` 是 `no_update`；回 A 版本分頁時 `hist-proc` 是 `no_update` | 報告驗收「上一頁回到上一個畫面」；回到同一條線不重寫 fleet-line（重畫摘要約 0.55 秒）、bundle-store（觸發 `_detail` 0.3 秒整頁鎖）、hist-proc | 紅 |
| `test_tu3_back_to_the_events_tab_resets_filter_and_query_like_the_tab_does` | A 趨勢 → 版本 → 待辦（全部紀錄）→ 打搜尋字 → 趨勢 → 上一頁 | 回到 A 待辦時篩選「active」、搜尋清空、目前篩選「A 線」 | 從網址回到待辦要和按分頁一致（工程紅隊 should） | 紅 |
| `test_tu4_shared_links_open_that_line_and_tab`（T-U4） | 初次載入 `?line=A&tab=events`、`?line=A`、`?line=A&tab=versions`、`?page=data`、中文代號 | 各自的 screen／線／bundle／目前篩選；初次載入不推歷史 | 書籤與分享連結直接開到那條線那個分頁 | 紅 |
| `test_tu5_bad_links_never_raise_and_say_what_happened`（T-U5，14 例 `bad0`–`bad13`） | 不存在的代號、`%zz`、3000 字、`page=wizard` 沒有精靈、亂打 page、`??&&=&line=`、只有 tab、`page=line`、亂打 tab、重複 line、已移除線（三種 tab）、`None` | 不拋例外；落點畫面正確；有說明的寫說明、沒有的不寫；歷史仍只有一筆 | 壞連結不整頁錯誤、不開沒有對象的精靈、不默默回首頁；不形成上一頁陷阱 | 紅 |
| `test_tu5_unreadable_registry_still_opens_the_line_and_lets_the_page_say_why` | 登錄 `get_process` 拋 `ValueError` | 照網址開 A、沒有「找不到」說明 | 讀不到不是找不到（Rule 12） | 紅 |
| `test_tu5_notice_goes_away_when_the_page_it_explained_is_left` | 開 `?page=wizard`（沒有精靈）→ 按「新增監控製程」；開 `?line=不存在` → 按「製程監控」→ 上一頁 → 下一頁 | 進到精靈後說明消失、歷史仍只有 `?page=wizard`；離開壞網址說明消失、上一頁回來說明再出現、下一頁又消失 | 說明只對它說明的那一刻成立；畫面已在精靈卻寫「已改開監控設定」是錯的話（Rule 12，審查 must） | 紅 |
| `test_tu6_same_state_never_pushes_history`（T-U6） | 參數順序顛倒的網址再按同一分頁；同一條線再按 ui-line 與趨勢分頁；首頁再按首頁；直接呼叫 | 歷史不變；`_sync_url` 回 9 個 no_update＋`url-notice=""` | 刷新或重按不能推歷史；比解析後的畫面不是字串；狀態沒變只清說明 | 紅 |
| `test_tu7_only_the_sync_callback_writes_the_url_and_no_cross_callback_loop`（T-U7） | `app._callback_list` 建圖 | 只有一個 callback 輸出 `url.search`；它的輸出經過別的 callback 走不回它的輸入；`prevent_initial_call` 存成 `False`（初次載入會跑）；檢查本身用假迴圈驗證會抓 | 只有一個地方寫網址、沒有跨 callback 迴圈；直接開網址要靠初次載入 | 紅 |
| `test_tu7b_callback_wiring_is_the_contract`（T-U7b） | 讀 `app._callback_list`（`running=` 只存在這裡，`callback_map` 沒有：L1 T-U17 的教訓） | `_sync_url` 的 10 個 Output、5 個 Input、2 個 State 依序相符、`prevent_initial_call is False`、沒有 `running`；`_line_tabs` 的 Output、7 個 Input 依序、沒有 State、`prevent_initial_call is True`、沒有 `running`；`_open_line` 的 Input（ui-line、line-tab）與 State；`_events_for_line` 的 3 個 Input 與 `State("screen")`；`_shell_state` 的 3 個 Input 與前兩個 Output；`_fleet_detail` 的兩個 Output；`_OUTS` 每一項＝實際 Output 順序 | 其他測試直接呼叫函式，裝飾器改錯照樣綠：少了 line-tab 輸入＝分頁按了沒反應；Input 改 State＝上一頁時側欄不更新；兩個 Output 對調＝篩選值寫進搜尋欄；加 `running=`＝每次導覽整頁鎖 | 紅 |
| `test_tu8_tabs_mount_with_unique_ids_and_old_clicks_do_not_route`（T-U8） | 全版面＋分頁列＋首頁列＋產線頁摘要一起掛 | `url`、`url-notice`、`line-tabs`、`line-asset` 各恰好一個；全部 id 不重複；`Location.refresh is False`；`url-notice` 外層沒有 `role`；分頁按鈕沒有 `danger`；三種分頁按鈕值 0 時不導覽 | 重複 id 讓 Dash 整頁錯誤；重畫分頁列不能變成點擊；refresh=True 會整頁重載；巢狀即時區域讀屏念兩次 | 紅 |
| `test_tu9_tab_bar_shows_on_line_pages_only_and_never_scores`（T-U9） | 真的 `IncidentStore`：A 有已關案 1、處理中 1、品質待認領 1；B 1 件 | 四種產線畫面 active 正確、「產線：A 線」「待辦（2）」；「需要確認」**只在 fleet／results**（events／history 沒有，即使 line-asset 是 A 的）；按鈕順序 line-tab、ui-events、ui-history，只有目前分頁有 `aria-current="page"`；不帶線的待辦／版本、首頁、設定回 None；B 不借 A 的燈號；`pending` 在趨勢分頁寫「待確認：最後一段單次超標」、在待辦分頁不寫；已移除線只有 ui-history；待辦檔壞了寫「待辦（件數讀不到）」 | 全廠待辦不能掛某條線的分頁；不另評全廠；讀不到不寫 0；待辦／版本分頁不顯示舊燈號（D10） | 紅 |
| `test_tu9_detail_publishes_the_lamp_it_already_computed` | monkeypatch `fleet.line_detail_data`／`detail_panel` | 第二個輸出＝`{pid, status, pending}`；延後模式；不在產線頁兩個 no_update；載入失敗 status=None | 燈號唯一來源是已算好的 asset，不沿用上一條線 | 紅 |
| `test_home_and_tab_bar_share_one_set_of_lamp_words` | `monkeypatch.setitem(wb.STATUS_LABELS, "alarm", …)` | 首頁 `wb.overview` 與 `wb.line_tabs` 都出現新字 | 兩邊各留一份字典，用語批次只改到一邊（D9） | 紅 |
| `test_tu22_sidebar_stays_on_monitoring_across_the_three_tabs`（T-U22） | `_shell_state` 各組合 | 帶線的 fleet／events／history／results 側欄＝首頁那一組、標題＝`TITLES["fleet"]`；全廠待辦不同；不帶線的版本頁＝監控設定 | 切分頁時側欄與標題不跳 | 紅 |
| `test_events_tab_from_versions_lists_all_records_and_inc_source_targets_one_case` | 直接呼叫 `_events_for_line` | 從 history 按 tab →「all」；從 fleet →「active」；source=home 從 history →「active」；`inc:INC-0007` →「all」＋搜尋 `INC-0007` | 主管從版本頁查歷史要看到已關案；L3 的按鈕要直接篩到那一件 | 紅 |
| `test_no_model_line_and_titles_point_to_the_tabs` | `_run("fleet", None, …)`、`TITLES` | 含「「模型與版本」分頁」、不含「版本紀錄啟用」；副標含「網址」「分頁」；`TITLES["results"] == TITLES["fleet"]` | L1 的暫時指路改回分頁（D8） | 紅 |

### 5.2 變異測試（在暫存複本做，注意 `batch_protocol.md` §5 的 pythonpath 陷阱；每個都要被抓到）

審查修訂後在暫存複本（`scratchpad\specs\L2fix\copy`）逐一實際套用 M1–M41，全被抓到（右欄＝第一個失敗的測試；M18 照表中寫的做法）。
M25–M41 是審查後新增（M25–M29 接線、M30–M32 「與目前相同就不寫」、M33–M35 說明、M36–M40 分頁列細節、M41 新導覽 callback）：

| # | 變異 | 應被抓到 |
|---|---|---|
| M1 | `_sync_url` 畫面分支改成比字串 `str(search or "") == wb.url_search(now)` | `test_tu6…` |
| M2 | 網址分支也輸出 `out[0] = wb.url_search(target)` | `test_tu3…[ui-line]` |
| M3 | 網址分支不寫 `bundle-store` | `test_tu3…[ui-events-tab]`（回到趨勢分頁的 bundle） |
| M4 | `_events_for_line` 一律 `flt = "active"` | `test_tu3_back_to_the_events_tab…`、`test_events_tab_from_versions…` |
| M5 | 拿掉 `inc:` 分支 | `test_events_tab_from_versions…` |
| M6 | `_line_tabs` 燈號不比 pid | `test_tu9_tab_bar…` |
| M7 | `_line_tabs` 另呼叫 `demo.assets_overview(..., only=pid)` | `test_tu9_tab_bar…` |
| M8 | `_shell_state` 一律 `key = screen` | `test_tu22…` |
| M9 | `_open_line` 只看 `clicks`（不看 `tabs`） | `test_tu3…[line-tab]` |
| M10 | `_url_target` 找不到時照網址開 | `test_tu5…[bad0]` |
| M11 | 拿掉精靈防護 | `test_tu5…[bad3]` |
| M12 | 拿掉已移除線改開版本 | `test_tu5…[bad10]` |
| M13 | 網址回到待辦不重設 filter／query | `test_tu3_back_to_the_events_tab…` |
| M14 | `url_search` 不編碼（`"&".join(f"{k}={v}")`） | `test_tu1…` |
| M15 | `parse_search` 遇到未知 page 拋例外 | `test_tu5…[bad4]` |
| M16 | `line-asset` 少了 `pid` | `test_tu9_detail…` |
| M17 | `dcc.Location(refresh=True)` | `test_tu8…` |
| M18 | `_route` 的裝飾器第一行改成 `@app.callback(Output("screen", "data"), Output("url", "search", allow_duplicate=True),`（只改裝飾器；函式本體不改——T-U7 只讀註冊） | `test_tu7…`、`test_tu7b…` |
| M19 | `_sync_url` 改 `prevent_initial_call=True` | `test_tu7…` |
| M20 | 畫面分支不比對、每次都推（刪掉 `if wb.parse_search(search) == now:` 與下一行） | `test_tu5_notice…`、`test_tu6…` |
| M21 | 待辦數連已關案也算 | `test_tu9_tab_bar…` |
| M22 | 分頁「待辦」鈕 `source="home"` | `test_tu8…`（與首頁列撞 id） |
| M23 | `page_state` 不分版本頁有沒有線 | `test_tu1…` |
| M24 | `_fleet_detail` 一律 `a = {}` | `test_tu9_detail…` |
| M25 | `_open_line` 裝飾器拿掉 `Input({"type": "line-tab", "pid": ALL}, "n_clicks")` | `test_tu7b…` |
| M26 | `_shell_state` 的 `Input("evt-product", …)`、`Input("hist-proc", …)` 改成 `State` | `test_tu7b…` |
| M27 | `_events_for_line` 裝飾器拿掉 `State("screen", "data")` | `test_tu7b…` |
| M28 | `_sync_url` 裝飾器加 `running=wb.busy_controls("window")` | `test_tu7b…` |
| M29 | `_sync_url` 裝飾器裡 `evt-filter`、`evt-query` 兩個 Output 對調（函式回傳順序不變） | `test_tu7b…` |
| M30 | 網址分支 `out[8] = new`（不比對目前 bundle） | `test_tu3_back_walks…` |
| M31 | 網址分支 `out[2] = pid`（不比對目前 fleet-line） | `test_tu3_back_walks…` |
| M32 | 網址分支 `out[7] = pid`（不比對目前 hist-proc） | `test_tu3_back_walks…` |
| M33 | 網址分支沒有說明時不清：`... if note else no_update` | `test_tu5_notice…` |
| M34 | 畫面分支推網址時不清說明：`return (wb.url_search(now),) + (no_update,) * 9` | `test_tu5_notice…` |
| M35 | 畫面分支狀態＝網址時全部 no_update（修訂前的寫法 `return (no_update,) * 10`） | `test_tu5_notice…`、`test_tu6…` |
| M36 | `_line_tabs` 燈號不限趨勢分頁（拿掉 `st["tab"] == "trend" and`） | `test_tu9_tab_bar…` |
| M37 | `line_tabs` 拿掉 `aria-current` | `test_tu9_tab_bar…` |
| M38 | `LINE_TABS` 順序改成 待辦、趨勢、版本 | `test_tu9_tab_bar…` |
| M39 | `overview` 留回自己一份燈號字典（`labels = {"alarm": "需要確認", …}` 原文） | `test_home_and_tab_bar_share…` |
| M40 | `wb.shell` 的 `url-notice` 加回 `role="status"` | `test_tu8…` |
| M41 | 在 `_events_scope` 之前新增一個 `@app.callback(Output("screen", "data", allow_duplicate=True), Input("nav-home", "n_clicks"), prevent_initial_call=True)` 的 `_extra_nav`（回 `no_update`），不加進 `_CASES` | `test_tu3_every_callback_that_navigates…` |

做法：照 `docs/handoff/tools/run_mut_example.py`；每個變異只改一處、跑 `tests/test_line_page_l2.py`，回報「存活」前先確認複本裡的探針測試
（`assert "<複本路徑>" in health_index.__file__`）是綠的。寫回原檔時用 `open(..., "w", encoding="utf-8", newline="")`（Windows 上
`Path.write_text` 會把換行改成 CRLF，還原後檔案就不再逐位元相同）。

---

## 6. 既有測試要改的期望值

用 `grep -rn "_open_line\|_events_for_line\|_shell_state\|_fleet_detail\|_enter_history\|TITLES\|line-tab" tests/` 找出。只有一條要改：

| 測試 | 原期望 | 新期望 | 原因（寫進測試註解） |
|---|---|---|---|
| `tests/test_line_page_l1.py::test_tu17_evidence_area_never_locks_the_page_and_is_not_recomputed_on_return`（**該函式最後兩個 assert**，即以 `assert ui._open_line([1], ` 開頭的兩行；不是檔尾——後面還有 T-U18 等測試） | `ui._open_line([1], bundle) == ("fleet", line.pid, no_update)`；`ui._open_line([1], None)[2] == bundle` | `ui._open_line([1], None, bundle) == ("fleet", line.pid, no_update)`；`ui._open_line([1], None, None)[2] == bundle` | 期望值改變（L2 §2.6）：`_open_line` 多一個 Input（分頁列「趨勢與異常」`line-tab`），Dash 依 Inputs 再 States 傳參數，第二個參數變成分頁按鈕的點擊數；意圖不變——回到同一條線不重寫 bundle-store、換線才寫。**註解放在這兩行正上方**（`# 期望值改變（L2 §2.6）：…`，照本格文字）。 |

下列既有測試會碰到改動的函式，**不改、照綠**（原型上已跑過）：

- `test_navigation_ui.py`：`test_line_selection_opens_that_line_without_retraining`（`_open_line([1])`、`([1, 0])`：新參數有預設值）、
  `test_global_events_do_not_keep_an_old_line_or_search`（「全部製程」字面不變）、`test_each_screen_has_one_visible_panel_and_one_parent_workspace`
  （`_shell_state(screen)` 單參數＝不帶線，行為不變）、`test_live_layout_keeps_progress_stores_and_has_no_duplicate_ids`（新 id 不重複）、
  `test_dynamic_management_and_monitoring_actions_do_not_share_ids`。
- `test_workbench_ui.py::test_remounted_action_button_does_not_route_from_an_old_click`（`_events_for_line([1, 0], 0)`、`_open_line([1, 0])` 仍是全 no_update）。
- `test_fleet.py::test_mounted_in_demo_app`（`_open_line` 仍在 callback_map）。
- `test_line_page_l1.py` 其餘：`_page()`／T-U16／T-U18 呼叫 `_fleet_detail` 現在回 `(children, line-asset)`，`_ids`／`_text`／`_find` 都會走 tuple，照綠；
  `test_tu12…` 讀 `_fleet_detail` 的 inputs（沒變）。
- `test_ui_common_g1.py`：`test_tn4c…`（`_by_type` 走 tuple）、`test_tk3…`（`"fleet-detail.children" in c["output"]` 仍成立）、`test_tn3…`（沒有新的姓名欄）、
  `test_td2…`（`_dynamic_views` 不含分頁列；分頁按鈕不紅改由 L2 的 T-U8 檢查，**不改 G1 的測試**）。
- `test_storage_ui.py::test_every_reader_survives_missing_or_corrupt_storage[*-line_detail]`（`str(tuple)`，只比位元組不變）。
- `test_ui_residue_g2.py::test_tv16…`、`test_line_page_l1.py::test_tu21…`（掃手冊的舊說法與禁止詞：§8 的手冊新文字不含它們）。

`_run("results", …)` 30 處：不改（`_run` 本體不變）。P1-6 T-R14／T-R15：不改。

---

## 7. 行為驗證（第二位檢查者在隔離環境實際操作）

**隔離與啟動**（只用自己的資料夾與 port、只停自己的 PID；`docs/handoff/README.md` §4）：

1. 把下面整支腳本存成 `<暫存>\l2bv\make_data.py`（`ROOT` 換成自己的暫存資料夾），從 repo 根目錄以
   `$env:PYTHONPATH = 'src;.'; .\.venv\Scripts\python.exe <暫存>\l2bv\make_data.py` 執行一次，記下印出的三個代號：
   ```python
   """L2 行為驗證的資料：兩條有現役模型的線、一條已移除的線、B 一件待辦。只寫 ROOT 底下，不碰 repo 的 data\。"""
   import os

   ROOT = r"<暫存>\l2bv"                          # 換成自己的暫存資料夾
   REPO = r"D:\奇美\PIMS資料分析"
   ws = os.path.join(ROOT, "data")
   md = os.path.join(ROOT, "models")
   os.environ["HEALTH_INDEX_DATA_DIR"] = ws       # 一定要在 import health_index 之前設
   os.environ["HEALTH_INDEX_MODELS_DIR"] = md
   for d in (ws, md):
       os.makedirs(d, exist_ok=True)
       assert not os.path.abspath(d).lower().startswith(os.path.join(REPO, "data").lower()), d

   import health_index  # noqa: E402
   from health_index.deploy import demo  # noqa: E402
   from health_index.deploy.assets import AssetStore  # noqa: E402
   from health_index.deploy.events import IncidentStore  # noqa: E402

   assert os.path.abspath(health_index.__file__).lower().startswith(os.path.join(REPO, "src").lower()), health_index.__file__
   reg = os.path.join(md, "registry.json")
   at = "2026-07-06T10:00:00+08:00"
   ids = {}
   for name in ("A 線", "B 線"):
       p = demo.create_process(reg, display_name=name, dataset="synthetic", at=at)
       r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=at)
       demo.activate_model_for_process(reg, md, ws, r["model"]["id"], by="驗證者", at=at)
       ids[name] = p["id"]
   g = demo.create_process(reg, display_name="已移除線", dataset="synthetic", at=at)
   AssetStore(reg).soft_delete_process(g["id"], reason="驗證", by="驗證者", at=at)
   IncidentStore(os.path.join(md, "incidents.json")).open_incident(product=ids["B 線"], window=[0, 60], health=.3,
                                                                 confidence=.9, top_cause="驗證用")
   print("A =", ids["A 線"], " B =", ids["B 線"], " 已移除 =", g["id"])
   ```
   （代號由 `create_process` 決定，例如 `synthetic`、`synthetic-2`、`synthetic-3`；下表的 `<A>`、`<B>`、`<已移除線代號>` 用印出的值。）
2. 從 repo 根目錄啟動（**伺服器也要指到同一組資料夾**，否則會用 repo 的預設資料夾）：
   `$env:HEALTH_INDEX_DATA_DIR = '<暫存>\l2bv\data'; $env:HEALTH_INDEX_MODELS_DIR = '<暫存>\l2bv\models'; $env:HEALTH_INDEX_PORT = '8302';
   $env:PYTHONPATH = 'src;.'; $p = Start-Process .\.venv\Scripts\python.exe -ArgumentList 'frontend\demo_app.py' -PassThru; $p.Id`，記下 PID。
3. 結束：只 `Stop-Process -Id <自己的 PID>`；確認 `data\workspace\catalog.sqlite3` sha256 仍是
   `af899543cf1631d27ab7b55e4e46519ed3f3ed79819f6440d494c64e0f808f6e`、`data\models` 不存在。

**操作路徑與預期**（用真的滑鼠點，不要在主控台用 `element.click()` 數歷史：撰寫時發現以程式點擊推的歷史，Chromium 之後的
`history.length` 會少算一筆；真的點擊則每次剛好 +1、上一頁不變）：

| # | 操作 | 預期 |
|---|---|---|
| 1 | 開 `http://127.0.0.1:8302/`，主控台記下 `history.length`＝H；再重新整理一次 | 網址 `/`；頁首標題「製程監控」、副標「日常工作 / 狀態與下一步」；側欄「製程監控」亮；沒有分頁列、沒有說明（兩次載入都一樣：首頁初次載入時 `_shell_state`、`_show_screen` 的載入呼叫沒有被 `_sync_url` 的 no_update 剪掉，§10-8） |
| 2 | 首頁 A 線按「查看製程與異常」或「查看製程」 | 網址 `/?line=<A>`；`history.length`＝H+1；頁首標題「製程監控 / 產線頁」，副標「這條產線的趨勢、待辦與模型版本分成三個分頁；網址帶著產線與分頁，可以存成書籤或傳給同事（對方要自己填目前使用者）。」；分頁列「產線：A 線」〔趨勢與異常〕（底線標示目前）〔待辦（0）〕〔模型與版本〕先出現，**燈號要等上方摘要算完（約 3 秒）才出現**在名稱後面（與首頁同一個基本燈號字，例如「需要確認」；不是少了燈號）；整頁沒有被鎖 |
| 3 | 展開「切換其他製程」，B 線按「查看此產線 →」（或「下一條需要確認的產線」） | `/?line=<B>`；H+2；分頁列「產線：B 線」「待辦（1）」 |
| 4 | 按〔待辦（1）〕 | `/?line=<B>&tab=events`；H+3；側欄仍亮「製程監控」、標題仍是「製程監控 / 產線頁」；篩選「待處理（含認領中）」、目前篩選「目前篩選：B 線」；分頁列沒有燈號（D10，刻意） |
| 5 | 瀏覽器上一頁 ×3 | **通過準則：每一步網址與畫面上的線一致、`history.length` 一直是 H+3**。依序 `/?line=<B>`（B 的摘要與完整趨勢；B 是最後算的那條，完整趨勢不重算）、`/?line=<A>`（A 的摘要與完整趨勢，標題「現役 v1 的完整趨勢」；**A 的完整趨勢會重新計算約 9 秒、只有那一塊轉圈**——`run-key` 只記最後一份，L1 已知限制，不是本批問題，不以「不重算」為準則）、`/`（首頁） |
| 6 | 下一頁 | `/?line=<A>`，A 線 |
| 7 | 在 A 按〔模型與版本〕再按〔待辦（0）〕 | 版本頁網址 `&tab=versions`、分頁列「模型與版本」為目前；切到待辦時篩選是「全部紀錄」；側欄都亮「製程監控」；這兩個分頁的分頁列都沒有燈號（D10） |
| 8 | 停在 A 的趨勢分頁 70 秒以上（經過一次自動刷新） | `history.length` 不變、網址不變 |
| 9 | 新分頁直接貼 `/?line=<B>&tab=events` | 開到 B 的待辦分頁（撰寫時原型約 5–9 秒後才從首頁切過來，見 §10-2；記下實際秒數）；分頁列有「產線：B 線」與「待辦（1）」、**沒有燈號**（D10）；頁首目前使用者是空的（只記在原分頁，Q1） |
| 10 | 貼 `/?line=不存在` | 首頁；頁首下方說明「網址打不開指定的畫面」「找不到這條產線：不存在。可能已被移除或網址打錯；已移除的產線可到監控設定查看與還原。」；網址列仍是 `?line=不存在`；不報錯 |
| 11 | 接著按側欄「製程監控」 | 網址變 `/`、說明消失、`history.length`+1；再按上一頁回到 `?line=不存在`（首頁＋說明），**沒有**被推回 `/` |
| 12 | 貼 `/?line=<已移除線代號>` | 開它的「模型與版本」（有「還原此製程」）；說明「這條產線已被移除」「網址指的是已移除的「已移除線」，所以改開它的「模型與版本」…」；分頁列只有〔模型與版本〕、標「已移除」 |
| 13 | 貼 `/?page=wizard`；接著照說明在監控設定按「新增監控製程」 | 先是監控設定＋說明「建模精靈沒有進行中的進度」「建模精靈的進度不會存在網址裡…」；按下後進到精靈，**說明消失**，網址仍是 `?page=wizard`、`history.length` 不變 |
| 14 | 貼 `/?page=亂打`、`/?line=`、`/??&&=` | 首頁，沒有說明、不報錯 |
| 15 | 重新整理 `/?line=<A>&tab=versions` | 停在 A 的「模型與版本」（分頁列沒有燈號，D10） |
| 16 | 沒有現役模型的線（可再建一條只登記、不建模的線，從監控設定「版本與驗收紀錄」進去再按〔趨勢與異常〕） | 證據區「這條線還沒有現役模型」「…或到上方「模型與版本」分頁啟用待啟用的版本。」 |
| 17 | 全程看瀏覽器主控台 | 沒有新的 callback 錯誤（伺服器不是從 repo 根目錄啟動時，`bq-machine` 讀不到 `data\tep` 的錯誤是既有、與本批無關） |

另外確認：手冊（`/operator-manual`）第 02 節與第 07 節的新文字（§8）出現、不再寫「或側欄「告警待辦」再篩選這條線」。

---

## 8. 文件

**`docs/operator_manual.html`**（三處，原文逐字替換；不得加入 T-U21、T-V16 掃描的舊說法）：

1. 第 02 節第 2 步（約第 75 行）：在「…5 分鐘內回到同一條線不重算）。」與「看完一條，可按上方的…」之間插入：
   `產線頁上方有三個分頁：<span class="key">趨勢與異常</span>、<span class="key">待辦</span>、<span class="key">模型與版本</span>。網址會帶著這條線與分頁，可以存成書籤或貼給同事（對方打開後要自己填目前使用者）；瀏覽器的「上一頁」會回到上一個畫面。`
2. 第 02 節第 4 步（約第 77 行）：`按首頁該列 <span class="key">處理事件 (件數)</span>，或側欄「告警待辦」再篩選這條線。` 換成
   `在產線頁上方按 <span class="key">待辦</span> 分頁（只列這條線；從「模型與版本」分頁切過來時列出全部紀錄，含已關案），或按首頁該列 <span class="key">處理事件 (件數)</span>。`
3. 第 07 節表格（約第 170、173 行）：
   - 「產線頁」列中間格換成：`選一條製程，上方三個分頁：趨勢與異常（目前狀態、告警紀錄、資料來源、模型資訊，下方是完整趨勢與逐段證據）、待辦（只列這條線）、模型與版本。「下一條需要確認的產線」照首頁同一個順序換線。`；第三格原文之後接：`網址帶著產線與分頁，可以存成書籤或傳給同事；網址裡的產線找不到時回到首頁並說明原因。`
   - 「版本與驗收紀錄」列中間格原文之後接：`也是產線頁的「模型與版本」分頁。`

**`docs/guides/deploy_guide.md`**（兩處；這份網址格式是對外契約，給之後的批次與 IT 看）：

1. 第 43 行 `各畫面在同一頁切換，不需要自行輸入 `/batchwiz` 等路徑。` 換成
   `各畫面在同一頁切換，不需要自行輸入 `/batchwiz` 等路徑；網址的查詢字串（例如 `?line=…`）帶著目前畫面，格式見下方「網址格式」。`
2. 第 45 行那一段（「更新後先在原終端按 `Ctrl+C` 停止服務…不要同時啟動兩份。」）之後、`### 2.1 入口如何選` 之前加：

   ```markdown
   #### 網址格式（2026-10，P1-UI-L2）

   網址帶著目前畫面，可以存成書籤或傳給同事；對方打開後要自己在頁首填目前使用者（只記在每個瀏覽器分頁）。

   | 畫面 | 網址 |
   |---|---|
   | 首頁 | `/` |
   | 產線頁：趨勢與異常／待辦／模型與版本 | `/?line=<產線代號>`／`/?line=<產線代號>&tab=events`／`/?line=<產線代號>&tab=versions` |
   | 全廠待辦、監控設定、資料管理、歷史分析 | `/?page=events`／`settings`／`data`／`analysis` |
   | 流程頁 | `/?page=wizard`／`segview`／`batchquick`／`batchwiz` |

   - 產線代號照網址編碼（中文、空白、`&` 都可以）；`tab` 省略就是趨勢與異常。
   - 打不開時不報錯：產線找不到 → 首頁並說明原因；已移除的產線 → 它的「模型與版本」並說明（可在那裡還原）；`page=wizard` 但這個分頁
     沒有進行中的建模 → 監控設定並說明。亂打的 `page`、只有 `tab` → 首頁。壞網址會留在網址列（按上一頁不會被推回來）。
   - 不在網址裡：資料管理的模式與已選資料、監控設定的焦點、建模精靈的進度、待辦的篩選與搜尋字。
   - 鍵（`line`、`tab`、`page`）與值（`events`、`versions`、各頁名）一旦改名，已存的書籤就失效；要改先過 `tests/test_line_page_l2.py` 的 T-U1。
   ```

**設計文件註記**：`docs/handoff/designs/p1/uiflow_design_final.md` §2.6 最後一點（「直接開 `?line=P` 時…不另處理。」）之後加一行：
`- （實作註記）L2 依 docs/handoff/specs/P1-UI-L2.md 實作；與本節不同處（壞網址留在網址列不改寫、已移除的線改開「模型與版本」、line-asset 帶 pending 不帶 health、燈號只在趨勢分頁、三個分頁的頁首標題一律 TITLES["fleet"]、產線名稱在分頁列）見規格 §0.1。`

**devlog**（`docs/devlog/<實作當天>.md` 一節，照實寫）：
- 做了什麼：網址（`dcc.Location`、唯一寫入者 `_sync_url`、`page_state`／`url_search`／`parse_search`）、分頁列（`line_tabs`／`_line_tabs`／`line-asset`）、
  `_shell_state` 側欄、`_events_for_line` 的 tab 與 `inc:` 來源、壞網址說明、L1 留下的兩處文字改指分頁。
- 與設計不同之處：§0.1 D1–D10 逐條；與本規格不同之處（若有）照 `specs/README.md` 規則 4 寫明。
- 驗證：新測試 52 條先紅後綠；變異數與存活數；既有測試改 1 條（逐條原因）；全套 pytest 通過數；mypy 淨新增；行為驗證結果（含 `history.length` 實數、直接開網址等了幾秒）。
- 已知限制（至少寫這些）：
  - 網址只帶頁、線、分頁（資料管理模式、監控設定焦點、精靈進度、待辦篩選與搜尋字不在網址裡；從網址回到待辦時篩選回到「待處理」）。
  - 直接開網址時先顯示首頁幾秒（首頁初次 callback 先跑，§10-2）。
  - 分頁列的燈號只在「趨勢與異常」分頁出現（`line-asset` 只在趨勢分頁更新；待辦／模型與版本分頁不顯示，直接開這兩個分頁的網址也沒有燈號，D10）。
  - 分頁列只用基本燈號字：首頁寫「○ 待啟用（vN）」或「停機門檻需設定」的線，分頁列會寫「待建模」或「無法判斷」（細節看正下方的摘要，D9）。
  - 待辦／模型與版本分頁的待辦數不隨每 60 秒的自動刷新更新（換頁、或在待辦分頁認領／關案／重開時才更新）；趨勢分頁在簽名改變、摘要重畫、
    重寫 `line-asset` 時一併重數（讀碼推論，§10-9 NOT VERIFIED）。
  - 上一頁 A→B→A 會重算 A 的完整趨勢（`run-key` 只記最後一份，L1 已知限制）。
  - 壞網址留在網址列（刻意，避免上一頁陷阱）。
  - L4 要把 `ui-step`（`_open_step`）加進 T-U3 的 `_CASES` 與 `_NAV_WRITERS`。
- `docs/devlog/README.md` 手改；`tools/build_docs_index.py` 重產 `docs/index.html`（照 `batch_protocol.md` §7 的還原步驟）。

---

## 9. 風險與禁止事項

**不得做**

- 不得讓 `_sync_url` 以外的 callback 輸出 `url.search`（T-U7）；不得把網址同步拆成兩個 callback（探針對照組雖沒出錯，正確性會依賴瀏覽器端排程）。
- 網址分支（triggered 是 `None` 或 `"url"`）**不得輸出網址**：會在上一頁時多推一筆、壞網址形成上一頁陷阱（M2）。
- 不得用字串比對網址與畫面（M1）；不得在狀態相同時推網址（M20）；狀態相同時也**不得**回全部 no_update——要清掉 `url-notice`（M35）。
- `_sync_url`、`_line_tabs` 不得加 `running=`；裝飾器的 Inputs／States／Outputs 順序照 §3.4 逐字（T-U7b，M25–M29）。
- `url-notice` 外層不得加 `role`（M40）。
- `dcc.Location` 只能 `refresh=False`（`True` 整頁重載、`"callback-nav"` 會另外觸發 `_dashprivate_pushstate` 事件，都不用）。
- `_line_tabs` 不得呼叫 `demo.assets_overview`／`fleet.fleet_overview`／任何評分（T-U9）；不得加 `running=`（換頁自動觸發的不鎖整頁，§1.1）。
- `url-notice`、`line-tabs` 必須放在 `wb.shell`（放在 `app.layout` 會被 shell 搬到頁面最上方的 stores 區）。
- 分頁按鈕的 `source` 必須是 `"tab"`（`"home"` 會與首頁列撞 id，M22）；分頁按鈕不得用 `danger` 樣式。
- `_open_line` 的參數順序是 `(clicks, tabs=None, bundle=None)`（Dash 依 Inputs 再 States 傳）；改了要同步 §6 的測試。
- `src/` 一個字都不改：偵測器數學（`detectors/`、`health.py`）、告警計數、開案與去重、啟用關卡、`demo.assets_overview` 都不動。
- 使用者資料：見 §7；不建立指向 repo `data\` 的連結；`tests/conftest.py` 只保護 `tests/`，其他腳本自己設環境變數並 assert。

**容易做錯**

- `parse_search` 用 `parse_qs`（會把 `+` 解成空白、`%2B` 解成 `+`）；`url_search` 用 `urlencode`（空白→`+`）。兩者要成對，不要手刻編碼（M14）。
- `page_state` 的 `results`（L1 留下的舊名）要當成產線頁趨勢分頁；沒有線的 `fleet` 當首頁；沒有線的 `history` 當監控設定（M23）。
- 從網址回到待辦要同時寫 `evt-scope`、`evt-filter="active"`、`evt-query=""`（M13）。
- `_shell_state` 的 `evt-product`、`hist-proc` 要是 **Input**：上一頁從某線待辦回到全廠待辦時 `screen` 不變。
- `_fleet_detail` 的兩個輸出在每個出口都要回（不在產線頁 `(no_update, no_update)`、沒有線 `(…, None)`、出錯 `(…, {pid, status: None, pending: False})`）。
- 測試檔不得在模組層引用新名稱（例如 `wb.URL_PAGES`），否則在未改的程式上是收集錯誤，不是「預期的紅」。
- 網址分支寫 `fleet-line`、`hist-proc`、`bundle-store` 前都要和目前值比，相同就 `no_update`（M30–M32）：重寫會重畫摘要或觸發整頁鎖。
- `_line_tabs` 的燈號只在 `st["tab"] == "trend"` 時取（M36）。
- **新增導覽 callback**（任何批次）：同一批把它加進附錄 A 的 `_CASES` 與 `_NAV_WRITERS`（§5 常設規則；M41）。
- **新增產線頁分頁**（例如 T7「比較兩段時間」）：分頁的合法值寫死在好幾處，要一起改，先在 T-U1 加新分頁的固定網址字串（紅）再改程式：
  `wb.LINE_TABS`、`wb.TAB_SCREENS`、`wb.page_state`（新畫面＋線 → `page="line"`、新 tab）、`wb.url_search`（`tab` 允許的值）、
  `wb.parse_search`（`tab` 允許的值）、`demo_app._sync_url`（網址分支 `new_screen` 的那段：要寫哪個 Store、bundle／評分怎麼處理）、
  `wb.line_tabs` 的 `ids`（新按鈕 id 與它的路由 callback）、`_shell_state`（新畫面帶線時當產線頁）、T-U3 的 `_CASES`／`_NAV_WRITERS`、
  T-U9 的按鈕順序斷言、`deploy_guide.md`「網址格式」。

**成本（Rule 6）**：每次導覽多一個 `_sync_url` 請求（讀登錄、`line_bundle`，毫秒級）與一個 `_line_tabs` 請求（讀登錄與待辦檔，毫秒級，
撰寫時沒量大型待辦檔，見 §10-5）。不新增評分。換 Dash 版本要重跑 T-U7 與 §7。

---

## 10. 不確定處

| # | 前提 | 狀態 | 怎麼查；不成立時 |
|---|---|---|---|
| 1 | 同一個 callback 自己輸出又輸入（`screen`、`url.search` 等）不會被自己再觸發；網址分支寫畫面後不會又走畫面分支推網址 | 讀碼查證（`dash_renderer.dev.js` 約 3170 行依 predecessors 剪掉迴圈）＋探針（設計 A §2.2）＋撰寫時原型在瀏覽器實測（真的點擊每次 `history.length`+1、上一頁／下一頁筆數不變、經過 60 秒刷新不變、壞網址後按側欄再上一頁沒有被推回） | §7 第 2–8、11 步。若出現每次導覽 +2、上一頁後筆數變多、或在兩個網址間來回跳：**停下**，在 `progress_log.md` 記下並問使用者，不要改成兩個 callback 或加 replaceState |
| 2 | 直接開網址會在初次載入就切到那個畫面 | 原型實測可以，但約 5–9 秒後才從首頁切過去（兩條 synthetic 線；首頁與其他畫面的初次 callback 先跑）。設計 §10 已列風險、不處理 | §7 第 9 步記實際秒數寫進 devlog。若一直停在首頁不切（不是慢）：停下回報 |
| 3 | 以程式 `element.click()` 推的歷史，Chromium 的 `history.length` 會少算 | 撰寫時觀察到（推測是瀏覽器對沒有使用者手勢的 pushState 的處理），真的點擊沒有這個問題；不影響使用者 | 行為驗證一律用真的點擊數歷史 |
| 4 | 分頁列重畫時新掛上的按鈕觸發 ALL 型 callback，值為 0 時不導覽 | 單元測試 T-U8 鎖住；原型瀏覽器實測沒有看到多餘導覽 | §7 全程看網址有沒有自己跳 |
| 5 | `_line_tabs` 每次換頁讀整份 `incidents.json` 夠快 | NOT VERIFIED（撰寫時只有幾件待辦；L1 量過 `line_signature` 約 12 毫秒，同樣讀待辦檔） | 行為驗證時若待辦檔很大，用瀏覽器 Network 看 `_line_tabs` 請求時間；超過 0.3 秒寫進 devlog 已知限制並回報（不自行加快取） |
| 6 | 分頁列樣式（CSS）好看、手機寬度不擠 | NOT VERIFIED（原型沒有套 CSS） | W 走查；只調 `workbench.css`，不動結構與 id |
| 7 | `IncidentStore.list` 在自動監控寫檔時可能拿不到鎖 | 讀碼推論；`_line_tabs` 已把任何例外當「件數讀不到」 | 不需處理；若行為驗證常看到「件數讀不到」再回報 |
| 8 | 首頁初次載入時，`_shell_state`、`_show_screen` 的載入呼叫不會被 `_sync_url` 剪掉。風險來源：G1 記錄過的 Dash 行為（`test_ui_common_g1.py` T-N9 的說明、`demo_app.py` `_IDLE_JS` 上方註解）——某 callback 的 Input 是另一個「載入時也會跑、卻回 no_update」的 callback 的輸出時，下游的載入呼叫可能被略過；`_sync_url` 在 `/` 載入時對 `screen`、`evt-product`、`hist-proc` 都回 no_update，而 `_shell_state` 的 Input 正好全是這三個 | 架構審查者在自己的暫存複本（port 8317）以 `/` 連續載入實測成立（標題、副標、側欄「製程監控」都在）；本修訂沒有重驗 | §7 第 1 步（含重新整理一次）。不成立（標題或副標空白、側欄沒有亮）：**停下**回報，不要自行把 `_sync_url` 改成載入時寫 `screen`（會影響 T-U6／T-U7）。換 Dash 版本或 `_sync_url` 載入時改回別的值都要重驗 |
| 9 | 趨勢分頁上 `_fleet_detail` 重寫 `line-asset`（即使值相同）會讓 `_line_tabs` 重算、待辦數跟上 | NOT VERIFIED（讀碼推論：Dash 對 callback 寫出的屬性一律觸發下游，不比新舊值；審查者沒有用瀏覽器驗這條路徑） | §7 第 8 步時若同時有新待辦，看分頁列的待辦數是否在摘要重畫後更新；不更新就寫進 devlog 已知限制（不自行加 Input） |

**需要使用者決定的事**：沒有。本規格的取捨（§0.1）都是介面層、可推翻的技術選擇，理由已寫；若使用者希望壞網址改寫成首頁網址（代價是上一頁陷阱或要另寫
clientside replaceState），再另開一批。

---

## 附錄 A：`tests/test_line_page_l2.py` 全文（照抄）

```python
"""畫面流程定稿 L2：網址與分頁——WHY 測試（Rule 9）。

WHY：原本網址永遠是首頁，瀏覽器「上一頁」會直接離開系統、重新整理回首頁，看到的產線也沒辦法存書籤或傳給同事；
產線的「待辦」「模型與版本」各在別的頁、側欄跟著跳。L2 之後：

- 網址帶著頁面、產線與分頁（`/?line=<pid>&tab=events` 等），每一種畫面只有一種寫法；
- 每次導覽瀏覽器歷史剛好多 1 筆，上一頁依序回到前一個畫面，下方完整趨勢用的是畫面上那條線的模型；
- 只有 `_sync_url` 寫網址；從網址回到畫面時不再推歷史（不會出現按上一頁又被推回來的陷阱）；
- 壞網址（找不到的產線、沒有進度的精靈、亂打的頁名）不拋例外、說明原因；
- 產線頁三個分頁（趨勢與異常／待辦／模型與版本）的分頁列：燈號只取已算好的 asset，不另評全廠；側欄固定亮「製程監控」。

這些測試在下列任一情況回來時必須失敗：別的 callback 也寫網址；網址↔畫面的比對用字串；網址分支推歷史；回到上一條線
沒有換回那條線的模型；壞網址拋例外或沒有說明；說明在離開它說明的畫面後還留著；分頁列另跑 assets_overview 或在待辦／版本
分頁顯示舊燈號；側欄在待辦分頁亮「告警待辦」；網址鍵改名；callback 的接線（Input／State／Output 順序、running=）被改掉；
新增的導覽 callback 沒有放進 T-U3。

設計：docs/handoff/designs/p1/uiflow_design_final.md §2.6、§8.6；uiflow_design_A.md §2.2、§3.1、§6.2；規格 specs/P1-UI-L2.md。
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from dash import dcc, html, no_update
from dash.development.base_component import Component

from frontend import demo_app as ui, fleet, replay_workspace as rw, workbench as wb
from health_index.deploy import demo
from health_index.deploy.events import IncidentStore

_ROOT = Path(__file__).resolve().parents[1]
# conftest 已把資料夾指到暫存目錄；這裡再確認一次（本檔會 import demo_app）
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))


# ---------------------------------------------------------------- 共用工具（同 test_line_page_l1）

def _ids(node):
    found = []
    if isinstance(node, Component):
        value = getattr(node, "id", None)
        if value is not None:
            found.append(json.dumps(value, sort_keys=True) if isinstance(value, dict) else value)
        found += _ids(getattr(node, "children", None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            found += _ids(child)
    return found


def _text(node) -> str:
    if node is None:
        return ""
    if isinstance(node, (str, int, float)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return "".join(_text(c) for c in node)
    return _text(getattr(node, "children", None))


def _find(node, kind) -> list:
    out = []
    if isinstance(node, (list, tuple)):
        for c in node:
            out += _find(c, kind)
        return out
    if isinstance(node, kind):
        out.append(node)
    children = getattr(node, "children", None)
    if children is not None and not isinstance(children, (str, int, float)):
        out += _find(children, kind)
    return out


class _FakeApp:
    """取出 register() 內的閉包（同 test_line_page_l1 的做法）。"""

    def __init__(self):
        self.fns = {}

    def callback(self, *args, **kwargs):
        def deco(fn):
            self.fns[fn.__name__] = fn
            return fn
        return deco

    def clientside_callback(self, *args, **kwargs):
        return None


def _boom(*_a, **_k):
    raise AssertionError("導覽與分頁列不得評分或評全廠")


# 假登錄：A、B 有現役模型；N 沒有模型；Gone 已移除；中文代號測編碼。導覽只讀登錄，不碰真資料夾。
_NAMES = {"A": "A 線", "B": "B 線", "N": "沒有模型的線", "Gone": "已移除的線", "反應器 1號&2號": "中文線"}


class _Store:
    def __init__(self, *_a):
        pass

    def get_process(self, pid):
        if pid not in _NAMES:
            raise KeyError(f"找不到製程 '{pid}'")
        return {"id": pid, "display_name": _NAMES[pid], "deleted": pid == "Gone", "dataset": "synthetic"}


def _bundle(_reg, _md, _ws, pid):
    if pid in ("N", "Gone"):
        return None
    return {"process_id": pid, "bundle_path": f"{pid}.joblib", "model_id": f"m-{pid}"}


_NAV_KEYS = ("screen", "fleet-line", "evt-product", "hist-proc")
_SYNC_OUT = ("url", "screen", "fleet-line", "evt-product", "evt-scope", "evt-filter", "evt-query", "hist-proc",
             "bundle-store", "url-notice")
# 各導覽 callback 的輸出＝實際註冊的 Outputs 順序（模擬器照這個順序套用；T-U7b 對 app._callback_list 核對）
_OUTS = {"_open_line": ("screen", "fleet-line", "bundle-store"),
         "_events_for_line": ("screen", "evt-product", "evt-scope", "evt-filter", "evt-query"),
         "_enter_history": ("hist-proc", "screen"),
         "_open_settings": ("screen", "settings-focus", "settings-search", "policy-line-focus"),
         "_enter_wizard": ("wiz-proc", "screen", "wstep"),
         "navigate": ("screen", "dm-action", "rv-process"),
         "_route": ("screen",),
         "_fleet_select": ("fleet-line", "bundle-store"),
         "_built_results": ("bundle-store", "screen", "fleet-line"),
         "_sync_url": _SYNC_OUT}


class _Browser:
    """瀏覽器＋Dash 的最小模擬（設計 A §6.1）：s＝導覽相關的元件值；history＝瀏覽器歷史（_sync_url 輸出網址＝pushState
    一筆）。導覽 callback 一次回應的輸出一起套用，再觸發 _sync_url 一次（Dash 同一次回應改到的 Input 只觸發一次）；
    上一頁／下一頁＝改 url 後以 triggered="url" 呼叫 _sync_url。"""

    def __init__(self, monkeypatch, search="", *, wiz=None):
        self.mp = monkeypatch
        self.s = {"screen": "home", "fleet-line": None, "evt-product": None, "hist-proc": None, "bundle-store": None,
                  "evt-scope": None, "evt-filter": "active", "evt-query": "", "wiz-proc": wiz, "url-notice": None,
                  "url": search}
        self.history, self.pos = [search], 0
        app = _FakeApp()
        fleet.register(app, registry_path=ui._REGISTRY, models_dir=ui._MODELS_DIR, incidents_path=ui._INCIDENTS,
                       workspace_dir=ui._DATA_DIR)
        rw.register(app, data_dir=ui._DATA_DIR, registry_path=ui._REGISTRY, models_dir=ui._MODELS_DIR)
        self.fns = app.fns
        self.sync(None)  # 初次載入（prevent_initial_call="initial_duplicate"）

    def _trigger(self, target, value=1):
        fake = SimpleNamespace(triggered_id=target, triggered=[{"value": value}])
        for mod in (ui, fleet, rw):
            self.mp.setattr(mod, "ctx", fake)

    def sync(self, target):
        self._trigger(target)
        s = self.s
        out = ui._sync_url(s["url"], s["screen"], s["fleet-line"], s["evt-product"], s["hist-proc"], s["wiz-proc"],
                           s["bundle-store"])
        assert len(out) == len(_SYNC_OUT)
        for key, value in zip(_SYNC_OUT, out):
            if value is no_update:
                continue
            if key == "url":  # pushState：丟掉「下一頁」的紀錄，加一筆
                del self.history[self.pos + 1:]
                self.history.append(value)
                self.pos += 1
            s[key] = value
        return out

    def click(self, fn, target, args, value=1):
        self._trigger(target, value)
        outputs = _OUTS[fn.__name__]
        out = fn(*args)
        out = out if isinstance(out, tuple) else (out,)
        assert len(out) == len(outputs), (fn.__name__, out)
        nav = [k for k, v in zip(outputs, out) if v is not no_update and k in _NAV_KEYS]
        for key, value in zip(outputs, out):
            if value is not no_update:
                self.s[key] = value
        if nav:
            self.sync(nav[0])

    def back(self):
        self.pos -= 1
        self.s["url"] = self.history[self.pos]
        return self.sync("url")

    def forward(self):
        self.pos += 1
        self.s["url"] = self.history[self.pos]
        return self.sync("url")

    def view(self):
        s = self.s
        return wb.page_state(s["screen"], line=s["fleet-line"], evt_line=s["evt-product"], hist_line=s["hist-proc"])

    # ---- 各導覽 callback（參數順序＝Dash 的 Inputs 再 States；輸出名稱＝callback 的 Outputs 順序）
    def open_line(self, pid):
        self.click(ui._open_line, {"type": "ui-line", "pid": pid}, ([1], None, self.s["bundle-store"]))

    def tab_trend(self, pid):
        self.click(ui._open_line, {"type": "line-tab", "pid": pid}, ([], [1], self.s["bundle-store"]))

    def tab_events(self, pid, source="tab"):
        self.click(ui._events_for_line, {"type": "ui-events", "pid": pid, "source": source},
                   ([1], 0, 0, self.s["screen"]))

    def nav_events(self):
        self.click(ui._events_for_line, "nav-events", ([], 0, 1, self.s["screen"]))

    def evt_clear(self):
        self.click(ui._events_for_line, "evt-clear", ([], 1, 0, self.s["screen"]))

    def tab_versions(self, pid):
        self.click(ui._enter_history, {"type": "ui-history", "pid": pid, "source": "tab"}, ([], [1]))

    def hist_cta(self, pid):
        self.click(ui._enter_history, {"type": "hist-cta", "pid": pid}, ([1], []))

    def nav_settings(self):
        self.click(ui._open_settings, "nav-settings", (1, 0, [], 0))

    def new_wizard(self):
        self.click(ui._enter_wizard, "btn-new", (1, []))

    def to_data(self, pid):
        self.click(self.fns["navigate"], {"type": "ui-validation", "pid": pid}, ([1],))

    def route(self, target):
        self.click(ui._route, target, ())

    def fleet_open(self, pid, kind="fleet-open"):
        self.click(self.fns["_fleet_select"], {"type": kind, "pid": pid}, ([1], [1], self.s["bundle-store"]))

    def built(self, bundle):
        self.click(ui._built_results, "go-results", (1, bundle))


@pytest.fixture
def nav(monkeypatch, tmp_path):
    """假登錄、假 line_bundle、自己的待辦檔；導覽途中任何評分（score_timeline、assets_overview）都算錯。"""
    monkeypatch.setattr(ui, "AssetStore", _Store)
    monkeypatch.setattr(fleet, "line_bundle", _bundle)
    monkeypatch.setattr(ui, "_INCIDENTS", str(tmp_path / "incidents.json"))
    monkeypatch.setattr(demo, "assets_overview", _boom)
    monkeypatch.setattr(demo, "score_timeline", _boom)
    return lambda search="", **kw: _Browser(monkeypatch, search, **kw)


def _out_parts(c):
    """app._callback_list 的一筆 → 輸出 ["id.prop", ...]（多輸出存成 "..a.b...c.d.."；allow_duplicate 帶 "@雜湊" 後綴）。"""
    o = c["output"]
    parts = o[2:-2].split("...") if o.startswith("..") else [o]
    return [p.split("@")[0] for p in parts]


def _cb(name):
    """函式名 → app._callback_list 的那一筆（running= 只存在 _callback_list，callback_map 沒有：test_line_page_l1 T-U17）。"""
    hits = [c for c in ui.app._callback_list
            if getattr(ui.app.callback_map.get(c["output"], {}).get("callback"), "__name__", None) == name]
    assert len(hits) == 1, (name, len(hits))
    return hits[0]


def _deps(items):
    """Inputs／States → [(id, prop)]；pattern id（Dash 存成 JSON 字串）還原成 dict。"""
    return [(json.loads(i["id"]) if str(i["id"]).startswith("{") else i["id"], i["property"]) for i in items]


# ---------------------------------------------------------------- T-U1：網址往返

_PAGES = ("events", "settings", "data", "analysis", "wizard", "segview", "batchquick", "batchwiz")  # 網址 page 值（契約）
_STATES = ([{"page": "home", "line": None, "tab": None}]
           + [{"page": p, "line": None, "tab": None} for p in _PAGES]
           + [{"page": "line", "line": pid, "tab": tab} for pid in ("A", "1-tep", "反應器 1號&2號", "a+b", "x%y", "q=1?")
              for tab in ("trend", "events", "versions")])


def test_tu1_url_round_trip_is_exact_and_keys_never_change():
    """T-U1 WHY：同一個畫面若有兩種網址寫法，會推兩筆歷史、上一頁要按兩次或卡住；貼給同事的連結必須還原同一個畫面
    （產線代號含中文、空白、&、+、%、= 都一樣）。網址鍵與值（line／tab／page 與各頁名）一旦發出去（書籤、傳給同事）
    就不能改名，所以用固定字串鎖住。"""
    assert wb.URL_PAGES == _PAGES
    for s in _STATES:
        q = wb.url_search(s)
        assert wb.parse_search(q) == s, (s, q)
        assert wb.url_search(wb.parse_search(q)) == q
    assert wb.url_search({"page": "home", "line": None, "tab": None}) == ""
    assert wb.url_search({"page": "line", "line": "1-tep", "tab": "trend"}) == "?line=1-tep"
    assert wb.url_search({"page": "line", "line": "1-tep", "tab": "events"}) == "?line=1-tep&tab=events"
    assert wb.url_search({"page": "line", "line": "1-tep", "tab": "versions"}) == "?line=1-tep&tab=versions"
    assert [wb.url_search({"page": p, "line": None, "tab": None}) for p in _PAGES] == ["?page=" + p for p in _PAGES]
    for screen, kw, want in (("fleet", {"line": "A"}, "?line=A"), ("results", {"line": "A"}, "?line=A"),
                             ("events", {"evt_line": "A"}, "?line=A&tab=events"), ("events", {}, "?page=events"),
                             ("history", {"hist_line": "A"}, "?line=A&tab=versions"), ("history", {}, "?page=settings"),
                             ("home", {}, ""), ("fleet", {}, ""), (None, {}, "")):
        assert wb.url_search(wb.page_state(screen, **kw)) == want, (screen, kw)


# ---------------------------------------------------------------- T-U3：每個導覽 callback

_CASES = [
    ("ui-line", "", None, lambda b: b.open_line("A"), "?line=A"),
    ("line-tab", "?line=A&tab=versions", None, lambda b: b.tab_trend("A"), "?line=A"),
    ("ui-events-home", "", None, lambda b: b.tab_events("A", "home"), "?line=A&tab=events"),
    ("ui-events-tab", "?line=A", None, lambda b: b.tab_events("A"), "?line=A&tab=events"),
    ("nav-events", "?line=A&tab=events", None, lambda b: b.nav_events(), "?page=events"),
    ("ui-history-tab", "?line=A", None, lambda b: b.tab_versions("A"), "?line=A&tab=versions"),
    ("hist-cta", "?page=settings", None, lambda b: b.hist_cta("A"), "?line=A&tab=versions"),
    ("nav-settings", "?line=A", None, lambda b: b.nav_settings(), "?page=settings"),
    ("btn-new", "?page=settings", None, lambda b: b.new_wizard(), "?page=wizard"),
    ("ui-validation", "?line=A", None, lambda b: b.to_data("A"), "?page=data"),
    ("nav-home", "?line=A", None, lambda b: b.route("nav-home"), ""),
    ("btn-fleet-home", "?line=A", None, lambda b: b.route("btn-fleet-home"), ""),
    ("nav-analysis", "", None, lambda b: b.route("nav-analysis"), "?page=analysis"),
    ("fleet-open", "?line=A", None, lambda b: b.fleet_open("B"), "?line=B"),
    ("fleet-next", "?line=A", None, lambda b: b.fleet_open("B", "fleet-next"), "?line=B"),
    ("go-results", "?page=wizard", {"mode": "new"},
     lambda b: b.built({"bundle_path": "A-v2.joblib", "process_id": "A", "model_id": "m-A-v2"}), "?line=A"),
    ("btn-events-home", "?line=A&tab=events", None, lambda b: b.route("btn-events-home"), ""),
    ("btn-hist-home", "?line=A&tab=versions", None, lambda b: b.route("btn-hist-home"), "?page=settings"),
    ("evt-clear", "?line=A&tab=events", None, lambda b: b.evt_clear(), "?page=events"),
    ("settings-resume", "?page=settings", {"mode": "new"}, lambda b: b.route("settings-resume"), "?page=wizard"),
    ("nav-data", "?line=A", None, lambda b: b.route("nav-data"), "?page=data"),
]

# 寫導覽 Store（screen／fleet-line／evt-product／hist-proc）的 callback → 它在 _CASES 的例子。之後任何批次新增這種 callback
# （例：L4 的步驟條 _open_step），同一批要把它加進 _CASES 與這張表（規格 §9；test_tu3_every_callback_that_navigates_has_a_case）。
_NAV_WRITERS = {
    "_route": ("nav-home", "btn-fleet-home", "nav-analysis", "btn-events-home", "btn-hist-home", "settings-resume",
               "nav-data"),
    "_open_line": ("ui-line", "line-tab"),
    "_events_for_line": ("ui-events-home", "ui-events-tab", "nav-events", "evt-clear"),
    "_enter_history": ("ui-history-tab", "hist-cta"),
    "_open_settings": ("nav-settings",),
    "_enter_wizard": ("btn-new",),
    "navigate": ("ui-validation",),
    "_fleet_select": ("fleet-open", "fleet-next"),
    "_built_results": ("go-results",),
    "_batch_finish": (),  # 要先建批次模型，不放進 _CASES（規格 §0.1 D6）；走同一個「畫面→網址」分支，T-U7 鎖住沒有迴圈
    "_sync_url": (),      # 被測者本身
}


@pytest.mark.parametrize("name,start,wiz,act,want", _CASES, ids=[c[0] for c in _CASES])
def test_tu3_every_navigation_pushes_exactly_one_entry_and_back_returns(nav, name, start, wiz, act, want):
    """T-U3 WHY（對所有導覽 callback 參數化）：每按一次導覽，瀏覽器歷史剛好多 1 筆、網址就是新畫面的標準寫法（不會先推
    一個中間狀態）；按上一頁回到原畫面、歷史筆數不變（網址分支不推歷史）；回到產線頁時下方完整趨勢的模型是畫面上那條線的
    （報告 U6-f「畫面停在上一條線」）；下一頁再回來。ui-step（步驟條）在 L4 才有，屆時加進這張表與 _NAV_WRITERS。"""
    b = nav(start, wiz=wiz)
    before, n = b.view(), len(b.history)
    act(b)
    assert len(b.history) == n + 1 and b.history[-1] == want, (name, b.history)
    assert wb.parse_search(want) == b.view()
    b.back()
    assert len(b.history) == n + 1 and b.s["url"] == start
    assert b.view() == before, name
    if before["tab"] == "trend":
        assert b.s["bundle-store"]["process_id"] == before["line"]
    b.forward()
    assert wb.parse_search(want) == b.view() and len(b.history) == n + 1


def test_tu3_every_callback_that_navigates_has_a_case():
    """T-U3 WHY（設計 §8.6「對所有導覽 callback 參數化」；架構審查 should）：之後的批次新增會換頁或換線的 callback 卻沒有
    放進 T-U3，它推不推歷史、上一頁回不回得去就沒有人守。從實際註冊的 callback 找出所有寫導覽 Store 的函式，必須剛好是
    _NAV_WRITERS 的鍵；表上每一例都要在 _CASES 裡，_CASES 每一例都屬於表上某個函式。"""
    nav = {"screen.data", "fleet-line.data", "evt-product.data", "hist-proc.data"}
    found = {getattr(ui.app.callback_map.get(c["output"], {}).get("callback"), "__name__", None)
             for c in ui.app._callback_list if nav & set(_out_parts(c))}
    assert found == set(_NAV_WRITERS)
    listed = [case for cases in _NAV_WRITERS.values() for case in cases]
    assert sorted(listed) == sorted(c[0] for c in _CASES)


def test_tu3_back_walks_b_a_home_with_the_evidence_of_the_line_on_screen(nav):
    """T-U3 WHY（報告驗收「上一頁回到上一個畫面」）：首頁 → A → 同頁換 B → B 的待辦分頁，連按三次上一頁依序回到 B、A、
    首頁；每次回到產線頁，bundle-store（下方完整趨勢用的模型）都是畫面上那條線的；再按下一頁回到 A。
    回到同一條線時 fleet-line、bundle-store、hist-proc 與目前相同就不寫（架構審查 should）：重寫 fleet-line 會重畫摘要
    （評這條線約 0.55 秒），重寫 bundle-store 會觸發 _clear_model_evidence → _detail 的 0.3 秒整頁鎖（L1 已知限制）。"""
    b = nav("")
    b.open_line("A")
    b.fleet_open("B")
    b.tab_events("B")
    assert b.history == ["", "?line=A", "?line=B", "?line=B&tab=events"]
    out = b.back()
    assert b.view() == {"page": "line", "line": "B", "tab": "trend"} and b.s["bundle-store"]["process_id"] == "B"
    assert out[1] == "fleet" and out[2] is no_update and out[8] is no_update   # 同一條線：只換畫面
    b.back()
    assert b.view() == {"page": "line", "line": "A", "tab": "trend"} and b.s["bundle-store"]["process_id"] == "A"
    b.back()
    assert b.view()["page"] == "home"
    assert len(b.history) == 4
    b.forward()
    assert b.view() == {"page": "line", "line": "A", "tab": "trend"} and b.s["bundle-store"]["process_id"] == "A"
    b = nav("?line=A&tab=versions")
    b.tab_events("A")
    out = b.back()
    assert b.view() == {"page": "line", "line": "A", "tab": "versions"} and out[7] is no_update


def test_tu3_back_to_the_events_tab_resets_filter_and_query_like_the_tab_does(nav):
    """T-U3 WHY（工程紅隊 should：網址回到待辦未重設篩選）：從網址回到某條線的待辦時，篩選與搜尋要和按「待辦」分頁一樣
    （待處理、清空搜尋、目前篩選寫這條線），不能留著上一次打的搜尋字，讓人以為這條線沒有待辦。"""
    b = nav("?line=A")
    b.tab_versions("A")
    b.tab_events("A")
    assert b.s["evt-filter"] == "all"           # 從「模型與版本」切過來看全部紀錄
    b.s["evt-query"] = "x1"                      # 使用者打了搜尋字（不是導覽）
    b.tab_trend("A")
    b.back()
    assert b.view() == {"page": "line", "line": "A", "tab": "events"}
    assert (b.s["evt-filter"], b.s["evt-query"], b.s["evt-scope"]) == ("active", "", "目前篩選：A 線")


# ---------------------------------------------------------------- T-U4：直接開網址

def test_tu4_shared_links_open_that_line_and_tab(nav):
    """T-U4 WHY：書籤與貼給同事的連結要直接開到那條線那個分頁（初次載入走網址分支），而且不多推一筆歷史。"""
    b = nav("?line=A&tab=events")
    assert (b.s["screen"], b.s["evt-product"], b.s["evt-scope"], b.s["evt-filter"], b.s["evt-query"]) == \
        ("events", "A", "目前篩選：A 線", "active", "")
    assert b.history == ["?line=A&tab=events"]
    b = nav("?line=A")
    assert (b.s["screen"], b.s["fleet-line"], b.s["bundle-store"]) == ("fleet", "A", _bundle(0, 0, 0, "A"))
    b = nav("?line=A&tab=versions")
    assert (b.s["screen"], b.s["hist-proc"]) == ("history", "A")
    b = nav("?page=data")
    assert b.s["screen"] == "data"
    b = nav("?line=%E5%8F%8D%E6%87%89%E5%99%A8+1%E8%99%9F%262%E8%99%9F")
    assert b.s["fleet-line"] == "反應器 1號&2號"


# ---------------------------------------------------------------- T-U5：壞網址

_BAD = [
    ("?line=不存在", "home", None, "找不到這條產線：不存在"),
    ("?line=%zz", "home", None, "找不到這條產線：%zz"),
    ("?line=" + "x" * 3000, "home", None, "找不到這條產線"),
    ("?page=wizard", "settings", None, "建模精靈"),
    ("?page=亂打", "home", None, None),
    ("??&&=&line=", "home", None, None),
    ("?tab=events", "home", None, None),
    ("?page=line", "home", None, None),
    ("?line=A&tab=亂打", "fleet", "fleet-line", None),
    ("?line=A&line=B", "fleet", "fleet-line", None),
    ("?line=Gone", "history", "hist-proc", "已移除的線"),
    ("?line=Gone&tab=events", "history", "hist-proc", "已移除的線"),
    ("?line=Gone&tab=versions", "history", "hist-proc", None),
    (None, "home", None, None),
]


@pytest.mark.parametrize("search,screen,line_key,notice", _BAD, ids=[f"bad{i}" for i in range(len(_BAD))])
def test_tu5_bad_links_never_raise_and_say_what_happened(nav, search, screen, line_key, notice):
    """T-U5 WHY：壞連結不能整頁錯誤，也不能開一個沒有對象的精靈；找不到的產線回首頁並說明原因（不默默回首頁）；已移除的
    產線只開它的「模型與版本」（還原入口在那裡）；網址分支不推歷史（壞網址留在網址列，按上一頁不會被推回來）。"""
    b = nav(search)
    assert b.s["screen"] == screen
    if line_key:
        assert b.s[line_key] in ("A", "Gone")
    text = _text(b.s["url-notice"])
    if notice:
        assert notice in text
    else:
        assert not text
    assert b.history == [search]


def test_tu5_unreadable_registry_still_opens_the_line_and_lets_the_page_say_why(nav, monkeypatch):
    """T-U5 WHY（Rule 12）：登錄檔讀不到不是「找不到這條產線」——照網址開那條線，由產線頁各區塊寫出讀不到的原因，不在
    這裡猜成打錯網址。"""
    class _Broken(_Store):
        def get_process(self, pid):
            raise ValueError("登錄檔損壞")
    monkeypatch.setattr(ui, "AssetStore", _Broken)
    b = nav("?line=A")
    assert b.s["screen"] == "fleet" and b.s["fleet-line"] == "A" and not _text(b.s["url-notice"])


def test_tu5_notice_goes_away_when_the_page_it_explained_is_left(nav):
    """T-U5 WHY（架構審查 must，Rule 12）：說明只對它說明的那一刻成立。開 ?page=wizard（沒有進行中的精靈）落在監控設定，
    寫「建模精靈沒有進行中的進度…已改開監控設定，請從這裡重新開始」；照說明按「新增監控製程」進到精靈後，網址本來就是
    ?page=wizard（不推歷史），說明卻必須消失——否則畫面已在精靈，上面還寫著「已改開監控設定」。找不到產線的說明：離開時
    消失，上一頁回到壞網址時再出現，下一頁又消失。"""
    b = nav("?page=wizard")
    assert b.s["screen"] == "settings" and "建模精靈" in _text(b.s["url-notice"])
    b.new_wizard()
    assert b.s["screen"] == "wizard" and not _text(b.s["url-notice"])
    assert b.history == ["?page=wizard"]
    b = nav("?line=不存在")
    b.route("nav-home")
    assert b.history == ["?line=不存在", ""] and not _text(b.s["url-notice"])
    b.back()
    assert "找不到這條產線" in _text(b.s["url-notice"])
    b.forward()
    assert not _text(b.s["url-notice"])


# ---------------------------------------------------------------- T-U6：狀態沒變不推歷史

def test_tu6_same_state_never_pushes_history(nav):
    """T-U6 WHY：狀態沒變（再按一次同一個分頁、同一條線、已在首頁再按首頁；網址參數順序不同但同一個畫面）就不能推歷史，
    否則上一頁要按很多次才離開同一個畫面。比的是「解析後的畫面」，不是網址字串。狀態沒變時只清掉說明（url-notice），
    其他一律不動。"""
    b = nav("?tab=events&line=A")
    n = len(b.history)
    b.tab_events("A")
    assert len(b.history) == n
    b = nav("?line=A")
    b.open_line("A")
    b.tab_trend("A")
    assert b.history == ["?line=A"]
    b = nav("")
    b.route("nav-home")
    assert b.history == [""]
    b._trigger("screen")
    assert ui._sync_url("?line=A", "fleet", "A", None, None, None, None) == (no_update,) * 9 + ("",)  # 只清說明


# ---------------------------------------------------------------- T-U7：只有一個地方寫網址、沒有跨 callback 迴圈

def _graph():
    """app._callback_list → [(callback, 輸入節點, 輸出節點)]；節點＝"id.prop"（pattern id 是 Dash 給的 JSON 字串，
    ALL／MATCH 不展開——導覽相關的 Store 都是字串 id）。"""
    return [(c, [f"{i['id']}.{i['property']}" for i in c["inputs"]], _out_parts(c)) for c in ui.app._callback_list]


def _reaches(sync, others):
    s_outs = set(sync[2])
    seen, frontier = set(), [o for _c, ins, outs in others if s_outs & set(ins) for o in outs]
    while frontier:
        node = frontier.pop()
        if node in seen:
            continue
        seen.add(node)
        frontier += [o for _c, ins, outs in others if node in ins for o in outs]
    return seen


def test_tu7_only_the_sync_callback_writes_the_url_and_no_cross_callback_loop():
    """T-U7 WHY：網址↔畫面若有第二個寫入者或跨 callback 的迴圈，兩邊會互相再觸發，順序依賴瀏覽器端排程（探針在 Dash
    4.4.1 沒出錯，但不把正確性押在排程上）。鎖住：只有 _sync_url 輸出 url.search；它的輸出經過「別的」callback 走不回
    它的任何輸入（照 dash-renderer 的作法：同一個 callback 自己輸出又輸入的屬性不算迴圈）；初次載入會跑（直接開網址）。
    換 Dash 版本要重跑本條與瀏覽器走查。"""
    cbs = _graph()
    writers = [x for x in cbs if "url.search" in x[2]]
    assert len(writers) == 1
    sync = writers[0]
    assert "url.search" in sync[1] and sync[0]["prevent_initial_call"] is False
    others = [x for x in cbs if x is not sync]
    assert not (set(sync[1]) & _reaches(sync, others))
    # 檢查本身會抓：加一個「url-notice → screen」的假 callback，就形成跨 callback 迴圈
    fake = ({"output": "screen.data"}, ["url-notice.children"], ["screen.data"])
    assert set(sync[1]) & _reaches(sync, others + [fake])


_ALL = ["ALL"]


def test_tu7b_callback_wiring_is_the_contract():
    """T-U7b WHY（架構審查 must）：其他測試直接呼叫函式，不讀實際註冊的 callback；裝飾器改錯時它們照樣綠，正式畫面卻會壞：
    _open_line 少了 line-tab 輸入＝「趨勢與異常」分頁按了沒反應；_shell_state 的 evt-product／hist-proc 改成 State＝上一頁
    從某條線的待辦回到全廠待辦時側欄與標題不更新；_events_for_line 少了 State(screen)＝從版本分頁切到待辦不再列全部紀錄；
    _sync_url 兩個輸出對調＝篩選值寫進搜尋欄；_sync_url 或 _line_tabs 加 running=＝每次導覽整頁鎖（設計 §1.1）。
    模擬器（_Browser）照 _OUTS 的順序套用輸出，這裡也核對它與實際註冊的一致。"""
    sync = _cb("_sync_url")
    assert _out_parts(sync) == ["url.search", "screen.data", "fleet-line.data", "evt-product.data", "evt-scope.children",
                                "evt-filter.value", "evt-query.value", "hist-proc.data", "bundle-store.data",
                                "url-notice.children"]
    assert _deps(sync["inputs"]) == [("url", "search"), ("screen", "data"), ("fleet-line", "data"),
                                     ("evt-product", "data"), ("hist-proc", "data")]
    assert _deps(sync["state"]) == [("wiz-proc", "data"), ("bundle-store", "data")]
    assert sync["prevent_initial_call"] is False and not sync.get("running")
    tabs = _cb("_line_tabs")
    assert _out_parts(tabs) == ["line-tabs.children"]
    assert _deps(tabs["inputs"]) == [("screen", "data"), ("fleet-line", "data"), ("evt-product", "data"),
                                     ("hist-proc", "data"), ("line-asset", "data"), ("registry-refresh", "data"),
                                     ("events-refresh", "data")]
    assert _deps(tabs["state"]) == [] and tabs["prevent_initial_call"] is True and not tabs.get("running")
    line = _cb("_open_line")
    assert _deps(line["inputs"]) == [({"pid": _ALL, "type": "ui-line"}, "n_clicks"),
                                     ({"pid": _ALL, "type": "line-tab"}, "n_clicks")]
    assert _deps(line["state"]) == [("bundle-store", "data")]
    events = _cb("_events_for_line")
    assert _deps(events["inputs"]) == [({"pid": _ALL, "source": _ALL, "type": "ui-events"}, "n_clicks"),
                                       ("evt-clear", "n_clicks"), ("nav-events", "n_clicks")]
    assert _deps(events["state"]) == [("screen", "data")]
    shell = _cb("_shell_state")
    assert _deps(shell["inputs"]) == [("screen", "data"), ("evt-product", "data"), ("hist-proc", "data")]
    assert _out_parts(shell)[:2] == ["pg-page-title.children", "pg-page-subtitle.children"]
    assert _out_parts(_cb("_fleet_detail")) == ["fleet-detail.children", "line-asset.data"]
    for name, outs in _OUTS.items():
        assert [p.split(".")[0] for p in _out_parts(_cb(name))] == list(outs), name


# ---------------------------------------------------------------- T-U8：分頁列掛上後 id 不重複

def test_tu8_tabs_mount_with_unique_ids_and_old_clicks_do_not_route(monkeypatch):
    """T-U8 WHY：Dash 對重複 id 直接整頁錯誤；首頁內容一直掛著（只是隱藏），分頁按鈕與首頁列、產線頁的按鈕同時掛著也不能撞
    id（分頁的 ui-events／ui-history 帶 source="tab"）。分頁列重畫時新掛上的按鈕（n_clicks=0）不能被當成點擊而導覽。
    分頁是導覽，不得塗紅（T-D2 的反向規則）。網址元件 refresh=False（True 會每次導覽整頁重新載入、記憶體裡的狀態全丟）。
    說明區外層不加 role（內層 wb.notice 已有）。"""
    mounted = _ids(ui.app.layout)
    for i in ("url", "url-notice", "line-tabs", "line-asset"):
        assert mounted.count(i) == 1, i
    [loc] = _find(ui.app.layout, dcc.Location)
    assert loc.refresh is False
    [note] = [d for d in _find(ui.app.layout, html.Div) if getattr(d, "id", None) == "url-notice"]
    assert getattr(note, "role", None) is None   # 裡面的 wb.notice 已是 role="status"；外層再加＝巢狀即時區域、讀屏念兩次
    asset = dict(process_id="A", display_name="A 線", dataset="synthetic", status="alarm", health=.2, version=1,
                 active_incidents=1)
    p = dict(id="A", display_name="A 線", dataset="synthetic", area=None, deleted=False)
    detail = dict(model_info=dict(process=p, models=[], incidents=[], audit=[]), alarms=[],
                  realtime=dict(points=[], current_status="alarm", current_health=.2, n_alarms=0, has_y_mapping=False))
    tabs = wb.line_tabs("A", "A 線", "alarm", 1, "trend")
    every = mounted + _ids(tabs) + _ids(wb.overview(dict(assets=[asset], n_alarm=1))) + _ids(fleet.detail_panel(detail))
    dup = {i for i in every if every.count(i) > 1}
    assert not dup, dup
    for btn in _find(tabs, html.Button):
        assert "danger" not in (btn.className or "")
    for target, call, n in (({"type": "line-tab", "pid": "A"}, lambda: ui._open_line([], [0], None), 3),
                            ({"type": "ui-events", "pid": "A", "source": "tab"},
                             lambda: ui._events_for_line([0], 0, 0, "fleet"), 5),
                            ({"type": "ui-history", "pid": "A", "source": "tab"}, lambda: ui._enter_history([], [0]), 2)):
        monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id=target, triggered=[{"value": 0}]))
        assert call() == (no_update,) * n, target


# ---------------------------------------------------------------- T-U9：分頁列

def test_tu9_tab_bar_shows_on_line_pages_only_and_never_scores(nav, monkeypatch, tmp_path):
    """T-U9 WHY：分頁列只在產線頁（三個分頁）出現，全廠待辦掛著某條線的分頁會讓人以為只看那條線；目前分頁標示正確；
    待辦數直接數這條線未結（待認領＋處理中）的待辦，讀不到寫明「件數讀不到」不寫 0；燈號只取 _fleet_detail 已算好、
    而且是同一條線的 asset（不得為了分頁列另跑 assets_overview——每次導覽評全廠 0.55 秒 × 線數），而且只在趨勢分頁顯示：
    line-asset 只在趨勢分頁更新，帶到待辦／版本分頁會是舊的（例：寫「未觸發告警」，下面卻列著新開的待辦），直接開網址時
    根本沒有（§0.1 D10）；已移除的線只留「模型與版本」。分頁順序固定（趨勢、待辦、版本），目前分頁有 aria-current。"""
    nav("")  # 套用假登錄與 assets_overview／score_timeline 拋例外
    inc = str(tmp_path / "incidents.json")
    monkeypatch.setattr(ui, "_INCIDENTS", inc)
    store = IncidentStore(inc)
    c = store.open_incident(product="A", window=[0, 60], health=.3, confidence=.9, top_cause="x0")
    store.close(c.id, by="王小明", note="已處理")                      # 已關案：不算
    a = store.open_incident(product="A", window=[60, 120], health=.3, confidence=.9, top_cause="x1")
    store.ack(a.id, by="王小明")                                       # 處理中：算
    store.open_incident(product="A", window=[60, 120], health=.3, confidence=.9, top_cause="y1", kind="quality")
    store.open_incident(product="B", window=[0, 60], health=.3, confidence=.9, top_cause="y")  # 別條線：不算
    lamp = {"pid": "A", "status": "alarm", "pending": False}

    def active(view):
        return [b.id for b in _find(view, html.Button) if "active" in (b.className or "")]
    for screen, args, want in (("fleet", ("A", None, None), {"type": "line-tab", "pid": "A"}),
                               ("results", ("A", None, None), {"type": "line-tab", "pid": "A"}),
                               ("events", (None, "A", None), {"type": "ui-events", "pid": "A", "source": "tab"}),
                               ("history", (None, None, "A"), {"type": "ui-history", "pid": "A", "source": "tab"})):
        view = ui._line_tabs(screen, *args, lamp, 0, 0)
        assert active(view) == [want], screen
        assert "產線：A 線" in _text(view) and "待辦（2）" in _text(view)
        assert ("需要確認" in _text(view)) == (screen in ("fleet", "results")), screen   # 燈號只在趨勢分頁
        buttons = _find(view, html.Button)
        assert [btn.id["type"] for btn in buttons] == ["line-tab", "ui-events", "ui-history"]
        assert [getattr(btn, "aria-current", None) for btn in buttons] == [
            "page" if btn.id == want else None for btn in buttons], screen
    for screen, args in (("events", (None, None, None)), ("history", (None, None, None)), ("home", ("A", "A", "A")),
                         ("settings", ("A", None, None))):
        assert ui._line_tabs(screen, *args, lamp, 0, 0) is None, screen
    assert "需要確認" not in _text(ui._line_tabs("fleet", "B", None, None, lamp, 0, 0))   # 別條線的燈號不借用
    pending = {"pid": "A", "status": "healthy", "pending": True}
    assert "待確認：最後一段單次超標" in _text(ui._line_tabs("fleet", "A", None, None, pending, 0, 0))
    assert "待確認" not in _text(ui._line_tabs("events", None, "A", None, pending, 0, 0))
    gone = ui._line_tabs("history", None, None, "Gone", None, 0, 0)
    assert "已移除" in _text(gone) and [b.id["type"] for b in _find(gone, html.Button)] == ["ui-history"]
    Path(inc).write_text("{壞", encoding="utf-8")
    assert "待辦（件數讀不到）" in _text(ui._line_tabs("fleet", "A", None, None, lamp, 0, 0))


def test_tu9_detail_publishes_the_lamp_it_already_computed(monkeypatch):
    """T-U9 WHY：分頁列的燈號唯一來源是 _fleet_detail 已經算好的 asset（line-asset：{pid, status, pending}）；不在產線頁
    時兩個輸出都不動；載入失敗時燈號寫 None（不顯示），不沿用上一條線的。"""
    calls = []
    monkeypatch.setattr(fleet, "line_detail_data", lambda *a, **k: calls.append(k) or
                        {"asset": {"status": "healthy", "pending": True, "health": .9}})
    monkeypatch.setattr(fleet, "detail_panel", lambda d, **k: html.Div("摘要"))
    app = _FakeApp()
    fleet.register(app, registry_path="r", models_dir="m", incidents_path="i", workspace_dir="w")
    out = app.fns["_fleet_detail"]("A", 0, "sig", "fleet", 0, None, "王小明")
    assert out[1] == {"pid": "A", "status": "healthy", "pending": True}
    assert calls[0]["with_timeline"] is False
    assert app.fns["_fleet_detail"]("A", 0, "sig", "events", 0, None, None) == (no_update, no_update)
    monkeypatch.setattr(fleet, "line_detail_data", lambda *a, **k: (_ for _ in ()).throw(OSError("壞")))
    assert app.fns["_fleet_detail"]("A", 0, "sig", "fleet", 0, None, None)[1] == {"pid": "A", "status": None,
                                                                                   "pending": False}


def test_home_and_tab_bar_share_one_set_of_lamp_words(monkeypatch):
    """D9 WHY：首頁狀態欄與分頁列的基本燈號字是同一份（wb.STATUS_LABELS）；各留一份字典時，用語批次（G5a／G5b）只改到
    一邊，同一條線首頁寫一個字、分頁列寫另一個字。（首頁另有的「○ 待啟用（vN）」「停機門檻需設定」分頁列刻意不帶，§0.1 D9。）"""
    monkeypatch.setitem(wb.STATUS_LABELS, "alarm", "請先確認這條線")
    asset = dict(process_id="A", display_name="A 線", dataset="synthetic", status="alarm", health=.2, version=1,
                 active_incidents=0)
    assert "請先確認這條線" in _text(wb.overview(dict(assets=[asset], n_alarm=1)))
    assert "請先確認這條線" in _text(wb.line_tabs("A", "A 線", "alarm", 0, "trend"))


# ---------------------------------------------------------------- T-U22：側欄

def test_tu22_sidebar_stays_on_monitoring_across_the_three_tabs():
    """T-U22 WHY（工程紅隊 should：側欄亮燈與標題跳動）：同一條線切換分頁時，側欄固定亮「製程監控」、頁首標題固定是產線頁；
    不帶線的全廠待辦仍亮「告警待辦」，不帶線的版本頁仍歸「監控設定」。"""
    home = ui._shell_state("home")[2:]
    for args in (("fleet",), ("events", "A", None), ("history", None, "A"), ("results",)):
        out = ui._shell_state(*args)
        assert out[2:] == home, args
        assert tuple(out[:2]) == tuple(wb.TITLES["fleet"]), args
    assert ui._shell_state("events")[2:] != home
    assert ui._shell_state("history")[2:] == ui._shell_state("settings")[2:]


# ---------------------------------------------------------------- 待辦分頁的篩選與 inc: 來源、文字指向分頁

def test_events_tab_from_versions_lists_all_records_and_inc_source_targets_one_case(nav, monkeypatch):
    """WHY（§2.6、取代 B5-1 的按鈕）：從「模型與版本」切到「待辦」的人多半在查歷史（主管看處理過的件），篩選設「全部紀錄」；
    從其他地方進來仍是「待處理」。inc:<編號> 來源（L3 的「到待辦處理 INC-xxxx」按鈕）要直接篩到那一件、含已關案。"""
    nav("")

    def trig(t):
        monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id=t, triggered=[{"value": 1}]))
    trig({"type": "ui-events", "pid": "A", "source": "tab"})
    assert ui._events_for_line([1], 0, 0, "history") == ("events", "A", "目前篩選：A 線", "all", "")
    assert ui._events_for_line([1], 0, 0, "fleet") == ("events", "A", "目前篩選：A 線", "active", "")
    trig({"type": "ui-events", "pid": "A", "source": "home"})
    assert ui._events_for_line([1], 0, 0, "history")[3] == "active"
    trig({"type": "ui-events", "pid": "A", "source": "inc:INC-0007"})
    assert ui._events_for_line([1], 0, 0, "fleet") == ("events", "A", "目前篩選：A 線", "all", "INC-0007")


def test_no_model_line_and_titles_point_to_the_tabs():
    """WHY（L1 留下）：L1 時還沒有分頁，沒有現役模型的線只能指到「版本紀錄」；分頁有了以後要指到上方「模型與版本」分頁，
    不能指向舊的入口。頁首副標寫明網址可以存書籤、傳給同事。"""
    status = _text(ui._run("fleet", None, None, 60)[0])
    assert "「模型與版本」分頁" in status and "版本紀錄啟用" not in status
    assert "網址" in wb.TITLES["fleet"][1] and "分頁" in wb.TITLES["fleet"][1]
    assert wb.TITLES["results"] == wb.TITLES["fleet"]
```

---

## 附錄 B：撰寫時的原型驗證紀錄（給審查者核對，不是實作步驟）

**第 1 版規格（審查前，附錄 A 當時是 43 條、變異 M1–M24）**

- 暫存複本＝`9fb2a81` 的 `frontend`、`src`、`tests`（不含 `data/`、`docs/`）。原型＝照 §3 改的複本。執行一律從複本根目錄、
  `-o "pythonpath=<複本>/src <複本>"`（正斜線）＋`PYTHONPATH`，並放探針測試確認 `health_index.__file__`、`frontend.__file__` 在複本內。
- 附錄 A：未改的複本 43 failed（探針 1 passed）；原型 43 passed。
- 原型上跑 `test_navigation_ui.py`、`test_workbench_ui.py`、`test_fleet.py`、`test_ui_common_g1.py`、`test_line_page_l1.py`（含 §6 的 2 行修改）、
  `test_ui_residue_g2.py`、`test_ui_priority_shell_g3.py`、`test_storage_ui.py`：159 passed、7 failed；7 條（`test_workbench_ui` 5 條讀 `data\tep`、
  `test_tu21`、`test_tv16` 讀 `docs\operator_manual.html`）在未改的複本上同樣失敗，是複本沒有這些檔案。實作者在 repo 跑全套時這些會綠。
- 變異：§5.2 M1–M17、M19–M24 共 23 個逐一套用，全部被抓到；M18 以 T-U7 的假迴圈自我檢查代替（請實作者照做一次）。
- mypy（`src/health_index frontend`，旗標同 `batch_protocol.md` §4）與基線比較：淨新增 0。
- 瀏覽器（Claude 內建瀏覽器、port 8302、資料夾在 scratchpad、兩條 synthetic 線＋一條已移除線；結束時依 PID 停止）：首頁→A→B（切換其他製程）→
  B 待辦分頁每步網址正確；上一頁 ×3 依序 B、A、首頁，下一頁回 A；真的點擊時每次導覽 `history.length`+1、上一頁／下一頁不變；A 的版本→待辦篩選
  「全部紀錄」，從網址回到待辦是「待處理」；停在產線頁 89 秒（經過一次自動刷新）`history.length` 不變；直接開 `?line=<B>&tab=events` 約 5–9 秒後
  切到 B 的待辦；`?line=不存在`、已移除線、`?page=wizard` 的說明與落點正確；壞網址後按側欄「製程監控」推 `/`、說明消失，上一頁回到壞網址沒有被
  推回。原型沒有套 §3.2 的 CSS（按鈕是瀏覽器預設樣式）。使用者資料：`catalog.sqlite3` sha256 不變、`data\models` 不存在。
- 上面「§3 的每個函式與原型逐一比對 AST」的範圍**不含註解**：原型把 `fleet-detail-sig` 那行的 L1 註解搬到了 `line-asset` 那行，AST 比對看不到。
  以 §3.3 的文字為準（L1 註解留在 `fleet-detail-sig` 那一行，`line-asset` 那行用 §3.3 給的註解）。

**審查修訂後的重驗（第 1 輪審查之後；`scratchpad\specs\L2fix`）**

- 兩份複本都由 repo 的 `git ls-files frontend src tests pyproject.toml` 建立（`9fb2a81`＝`28e58c1` 的程式；不含 `data/`、`docs/`），探針測試確認
  `health_index.__file__`、`frontend.__file__` 在複本內，`HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR` 指到 `L2fix\env`。
- `fresh`：以腳本依序取本規格 §3 的程式區塊套用（不手改），附錄 A 原文寫成測試檔，§6 兩行照改。結果：`test_line_page_l2.py` 52 passed；
  `test_line_page_l1.py` 18 條中 17 passed、1 failed（`test_tu21` 讀 `docs\operator_manual.html`，複本沒有 `docs/`，同上）。
- `copy`（與 `fresh` 只差 3 段 docstring／註解，`diff` 核對過）：附錄 A 換回未改的 `frontend` 時 52 failed、0 個收集錯誤（原因見 §3.0-1）；
  修訂前的 §3 程式（第 1 版）上 4 failed（`test_tu5_notice…`、`test_tu6…`、`test_tu8…`、`test_tu9_tab_bar…`），即修訂的三處程式各自有測試守住；
  §6 列的既有測試檔 159 passed、7 failed（同上，複本缺 `data/tep`、`docs/`）。
- 變異 M1–M41 逐一套用（每次只改一處、跑完以 `newline=""` 寫回、`cmp` 確認還原），41 個全部被抓到，第一個失敗的測試如 §5.2 表。
- 沒有啟動伺服器、沒有開瀏覽器；沒有改 repo 任何檔案（本規格除外）。

---

## 11. 審查紀錄

第 1 輪兩位獨立審查（架構確定性與完整性；對照程式碼查證）。事實主張先對照程式碼確認再採用；修訂後在 `scratchpad\specs\L2fix` 重驗（附錄 B 末段）。

| 來源 | 意見摘要 | 處理（採用／不採用＋理由） |
|---|---|---|
| 架構 must 1 | `_sync_url` 畫面分支在「狀態＝網址」時全部 no_update，壞網址的說明會留下來變成錯的話（`?page=wizard` → 按「新增監控製程」進到精靈，說明仍寫「已改開監控設定」） | **採用**。讀碼確認（`parse_search("?page=wizard") == page_state("wizard")`，回 10 個 no_update）；改成 `(no_update,) * 9 + ("",)`。T-U6 最後一行改期望值；新增 `test_tu5_notice_goes_away_when_the_page_it_explained_is_left`（照審查者的寫法）；變異 M33–M35；§7 第 13 步加「按新增監控製程後說明消失」；D3、§9 補寫。說法核對：說明出現的三種情況（找不到、已移除、精靈），網址分支落點都與網址不同，所以「狀態＝網址」只會發生在使用者已經離開那個落點之後；T-U7 鎖住沒有別的 callback 會在網址分支之後立刻改畫面，清說明不會把剛寫的說明清掉 |
| 架構 must 2 | 裝飾器（Inputs／States／Outputs 順序、`prevent_initial_call`、`running=`）沒有任何測試，5 個變異全存活 | **採用**。新增 `test_tu7b_callback_wiring_is_the_contract`（讀 `app._callback_list`，沿用 L1 T-U17 的教訓：`running` 不在 `callback_map`）；另把模擬器各 callback 的輸出順序集中成 `_OUTS`，T-U7b 逐項對實際註冊核對（模擬器與正式接線不會各說各話）。變異 M25–M29 實測被抓到 |
| 架構 should 3 | 網址分支「與目前相同就不寫」沒有測試（`out[8]`、`out[2]`、`out[7]` 三個變異存活） | **採用**。`_Browser.back()／forward()` 回傳 `_sync_url` 的輸出；T-U3 back-walks 加三個 `no_update` 斷言（含版本分頁的 hist-proc）。M30–M32 實測被抓到 |
| 架構 should 4 | T-U3 只有 16 例；離開產線分頁的出口與 `_route` 其他輸入沒測；沒有給之後批次的一般規則 | **採用並加強**。`_CASES` 加審查者給的 5 例（實測全綠）；D6 寫明以 callback 為單位、其他觸發者為何不逐一列。「常設規則」不只寫在文件：新增 `test_tu3_every_callback_that_navigates_has_a_case`，從實際註冊找出所有寫導覽 Store 的函式，必須等於 `_NAV_WRITERS`、且例子與 `_CASES` 一一對應——之後的批次漏加就紅（M41 實測）。§5、§9 寫明規則 |
| 架構 should 5 | 網址格式是對外契約，只存在規格與測試；`deploy_guide.md` 第 43 行已不完整 | **採用**。§8 加 `deploy_guide.md` 兩處（第 43 行改一句、2.1 之前加「網址格式」一節，含改名會讓書籤失效、先過 T-U1）；§0 預估改動檔案、§4 補一句。核對：沒有測試掃 `deploy_guide.md` |
| 架構 nit 6 | `aria-current`、分頁順序、共用燈號字典沒有測試 | **採用**。T-U9 加按鈕順序與 `aria-current` 斷言；新增 `test_home_and_tab_bar_share_one_set_of_lamp_words`（`monkeypatch.setitem`）。M37–M39 實測被抓到 |
| 架構 nit 7 | 「與首頁同一組字」只對基本燈號成立（首頁另有「○ 待啟用（vN）」、`STOP_GAP_STATUS`） | **採用**（與讀碼 should 2 同一件，見下）。讀碼確認 `wb.overview` 的狀態格寫法 |
| 架構 nit 8 | 直接開 `?line=B&tab=events` 時燈號完全不會出現，沒寫進已知限制 | **採用，但改以 D10 處理**：燈號只在趨勢分頁顯示（見讀碼 should 3），待辦／版本分頁本來就沒有燈號，§7 第 4、7、9、15 步與 devlog 照此寫 |
| 架構 nit 9 | `_sync_url` 是新的載入時會跑的 callback，可能讓 `_shell_state`／`_show_screen` 的載入呼叫被剪掉（G1 T-N9 的 Dash 行為） | **採用**。§10 加第 8 列（狀態＝審查者複本實測成立、本修訂未重驗；不成立就停下）；§7 第 1 步預期補副標與側欄，並加一次重新整理 |
| 架構 nit 10 | §6 寫「檔尾兩行」不對、註解位置沒指明 | **採用**。改成「該函式最後兩個 assert（以 `assert ui._open_line([1], ` 開頭）」，註解放在正上方。讀碼確認後面還有 T-U18 等測試 |
| 架構 nit 11 | `url-notice` 外層 `role="status"` 與內層 `wb.notice` 的 `role="status"` 形成巢狀即時區域 | **採用第一種做法**：外層只留 id。讀碼確認 `wb.notice` 回傳 `role="status"`。不採第二種（外層 `aria-live`、內層不重複）：要不用 `wb.notice` 或改它，動到全站共用元件（Rule 3）。T-U8 斷言外層沒有 `role`；M40 |
| 架構 nit 12 | (1) M18 沒有做法；(2) §7 腳本缺 import 與定義；(3) 附錄 B 的 AST 比對不含註解 | **採用**。(1) §5.2 M18 寫明只改 `_route` 裝飾器，並實際套用（T-U7、T-U7b 抓到）；(2) §7 改成可直接執行的完整腳本；(3) 附錄 B 註明，以 §3.3 文字為準 |
| 架構 nit 13 | 分頁合法值寫死在多處，之後加第四個分頁會漏改 | **採用**。§9「容易做錯」加完整清單（含 `_shell_state`、T-U9 順序斷言、`deploy_guide.md`） |
| 架構 確認項 | 行號、原型與規格逐字相同、43 條全綠、手冊原文存在、D1／D3／D5／D7／D9 與裁決不衝突、與 G4 無衝突 | 無需動作 |
| 讀碼 should 1 | §7 第 5 步「A 的完整趨勢 5 分鐘內算過的不重算」與 L1 不符：`run-key` 只記最後一份，A→B→A 會重算 A | **採用**。讀碼確認 `_run_view` 只比 `last["key"]`；L1 devlog 已知限制第 2 點同。第 5 步改以「網址與畫面上的線一致、`history.length` 不變」為通過準則，寫明 A 會重算約 9 秒；devlog 已知限制補一句 |
| 讀碼 should 2 | 「與首頁同一組字」說得太滿（同架構 nit 7）；建議 (a) 照目前做法改寫說明，或 (b) `line-asset` 多帶兩個旗標 | **採用 (a)**。(b) 要把 `overview` 狀態格的判斷抽成共用函式、動到首頁（Rule 2、Rule 3）。`line_tabs` docstring、D9、devlog 已知限制改寫；兩位意見一致 |
| 讀碼 should 3 | `line-asset` 只在趨勢分頁更新，待辦／版本分頁會顯示過期燈號，可能與下方清單矛盾；建議 (a) 只在趨勢分頁顯示燈號，或 (b) 保留並寫進已知限制 | **採用 (a)**，新增 §0.1 D10。與架構 nit 8（只要求寫進已知限制，相當於 (b)）擇一：選 (a)，因為 (b) 等於讓畫面寫出可能與事實相反的燈號（Rule 12），且 (a) 同時消除「直接開網址沒有燈號、從趨勢切過去卻有」的不一致；代價是待辦／版本分頁看不到燈號（首頁與趨勢分頁仍有）。程式只改 `_line_tabs` 一行；T-U9 改斷言（events／history 沒有燈號、`pending` 也沒有）；M36 |
| 讀碼 should 4 | §7 第 2 步燈號要等摘要算完才出現；第 9 步直接開待辦分頁沒有燈號；已知限制沒寫 | **採用**。第 2 步寫明約 3 秒後才出現；第 9、15 步（及 4、7 步）寫明沒有燈號是 D10 的刻意設計 |
| 讀碼 nit 5 | 「待辦數要等下一次換頁或按鈕動作才更新」偏悲觀：趨勢分頁會隨簽名重畫而更新 | **採用並補讀碼**：`_event_action` 寫 `events-refresh`（`_line_tabs` 的 Input），所以待辦分頁上認領／關案／重開也會更新。devlog 已知限制改寫；「趨勢分頁重寫 `line-asset` 一定觸發 `_line_tabs`」列為 §10-9 NOT VERIFIED |
| 讀碼 nit 6 | §7 腳本 `md`、`ws`、import 沒定義（同架構 nit 12(2)） | **採用**（同上） |
| 修訂者自己發現 | §7 第 2 步啟動伺服器時沒有設 `HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR`：照做會讓伺服器用 repo 的預設資料夾（`data\models` 必須不存在） | 第 2 步改成明確設定兩個環境變數再啟動，並寫「伺服器也要指到同一組資料夾」 |

不採用：0 件。需要使用者決定：沒有（D10 是介面層、可推翻的技術選擇；若使用者希望待辦／版本分頁也顯示燈號，要另外決定是否接受「可能是舊的」或為分頁列另評分，後者違反設計 §2.6）。
