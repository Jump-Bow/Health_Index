# P3-9 程式衛生：型別關卡轉綠、死碼、文件索引工具、示範 API（設計修訂版）

| 項目 | 內容 |
|---|---|
| 來源 | `docs/handoff/post_p2_plan.md` P3-9 列；審查報告（`docs/handoff/review_report.txt`）附錄 A1、A2；`designs/p3/P3-1_known_events.md` §4.3、§4.4 第 6 點轉來的「登錄檔沒有檔案鎖」（§2.2） |
| 程式基準 | **HEAD `823e9dc`**（分支 `fix/p0-2026-10`；之後的 `43d4c8f` 只改文件，程式與測試相同）。初稿原型在 `b56e010` 做；UI-L2（`71f296e`）之後在 `823e9dc` 重跑：mypy 仍是 116 個，「檔案＋訊息」集合與 `b56e010` 相同，只有 `demo_app.py` 行號後移（UI-L2 讓該檔多 168 行）；`71f296e` 的 commit 內文也記錄「116 errors 皆為既有」。修訂版原型（v2）直接在 `823e9dc` 的複本重做 |
| 狀態 | 設計修訂版：已經 2 視角獨立紅隊（技術正確與相容、現場落地與簡單性），處理見 §12、對帳見 §13 |
| 設計期證據 | 暫存區 `scratchpad\p3design\P3-9\`：初稿原型（`mypy_head.txt`、`proto\`、`apply_fixes.py`、`ast_same.py`、`p3-9_type_proto.diff`）；修訂版原型 `v2\`（`head\`＝`823e9dc` 複本、`proto\`＝試修複本、`mypy_proto.txt`、`p3-9_v2.diff`、`pytest_head.txt`／`pytest_proto.txt`）、`v2_build.py`（試修腳本）、`v2_check.py`（只差註解與變數作用範圍比對）、`v2_loadcheck.py`（載入檢查原型）；比對工具反例 `rtv\`（7 組）。全部 `HEALTH_INDEX_*` 指向暫存；TEP 用唯讀副本；未啟動伺服器 |
| 使用者資料 | 全程未動：`data/workspace/catalog.sqlite3` sha256 開頭 `af899543cf16`（與 README §4 相同）；`data/models` 不存在 |

---

## 0. 白話摘要（給使用者）

**一句話**：這項做完，值班人員與工程師在畫面上**看不到任何差別**；好處都在開發端——存檔紀錄能標「已驗證」、出問題時有明確可以退回的版本、文件索引不必每批人工還原、示範 API 從哪個資料夾啟動都讀得到資料。

**要解決什麼**

1. **型別檢查一直沒過**：程式裡有 116 處「寫給檢查工具看的型別說明」不完整或對不上。專案規則是「測試、型別檢查、健康檢查都過才能在存檔紀錄標『已驗證』」，所以到現在每一次存檔都只能寫「未驗證」。
2. **幾段沒人用的舊程式**：舊版首頁卡片、舊頁首、幾個沒有任何地方呼叫的小函式，以及樣式檔裡指向已經不存在的頁面的設定。
3. **文件索引工具會蓋掉手寫的開發日誌目錄**：每一批收尾都要人工還原，還要手動把換行格式轉回來。
4. **示範用的 API（:8000）從別的資料夾啟動，就讀不到 TEP 示範資料**，錯誤訊息還會叫人重新下載。
5. **通知信組裝程式與批次分階段監控程式「沒有人呼叫」**：查過了，這兩個是留給之後「真正寄信」（P3-3）用的，**不刪**，只在程式裡註明。

**查到的結果**

- 116 個型別錯誤**沒有一個是現在會讓畫面、計算或告警出錯的 bug**；另有 4 處「只有在目前不會發生的輸入下才會壞」，已確認目前的呼叫方式碰不到。
- 在複本試修後型別錯誤歸零；**除了型別說明以外，程式一個字都沒變**：其中 11 個檔只多了註解（拿掉註解後逐字相同，最容易驗），其餘 20 個檔用比對工具、「每個變數的作用範圍不變」檢查、載入檢查確認；相關測試修改前後結果相同。
- 紅隊發現第一版比對工具有漏洞（有幾種寫法執行時會出錯，工具卻判成「沒變」）。已補上檢查規則，並確認這次試修的實際內容沒有踩到（§3.2）。

**切成 2 批**

| 批 | 做什麼 | 什麼時候 |
|---|---|---|
| P3-9-1 小修與舊程式清理 | 文件索引工具、示範 API 讀 TEP、刪沒用的舊程式、測試設定 | 不用等你決定；建議排在 P1 的「用語白話」（UI-G5a）之前（理由：那批要盤點畫面字串，舊程式裡的字會讓人白改） |
| P3-9-2 型別關卡轉綠 | 修好 116 個型別錯誤、定義「health check」、改每批流程，之後存檔能標「已驗證」 | 依 §9 Q2 |

**要花多少**：2 個小批，總量約等於 2 個一般批次（原型已做好，大部分是照表改）；每批照例跑一次全套測試（約 28 分鐘）。線上計算可忽略。

**需要你決定 3 件事**（§9）：

1. 偵測器核心檔裡的 12 個型別錯誤怎麼處理——建議**只在那 12 行行尾加說明註解，程式本身一個字都不動**。
2. 型別修正什麼時候做——建議 **P1 全部做完、P2 開始前**。
3. 專案規則裡的「health check」指什麼——建議 **所有程式模組都載入得了**（約 2.5 秒）。

另外：P3-1 設計交過來的「模型登錄檔沒有檔案鎖」不屬於程式衛生，**本項不做**，建議由 P3-1 承接（§2.2）。

---

## 1. 現況盤點（以 HEAD `823e9dc` 為準）

### 1.1 型別檢查關卡現在怎麼運作

| 項目 | 現況 |
|---|---|
| 指令 | `docs/handoff/batch_protocol.md` §4：`PYTHONPATH=data/engineering_review/typecheck-runtime .venv/Scripts/python.exe -m mypy --cache-dir <暫存>/mypycache --ignore-missing-imports --follow-imports=skip src/health_index frontend tools` |
| 版本 | mypy 2.3.1（`data/engineering_review/typecheck-runtime`，本機安裝、**不在版本控制**）；型別推論受 venv 內 numpy 2.2.6 的型別描述影響（本設計實測） |
| 規則 | 「淨新增 0」：`docs/handoff/tools/mypy_compare.py` 以「檔案＋訊息」逐筆計數比對 `docs/handoff/tools/mypy_baseline.txt`（117 個，a183377 時的輸出）。只印總數與淨新增數，**不列出是哪幾個**。任何新錯誤都會讓淨新增 > 0，所以「新寫的程式型別寫錯會被擋」**現在就成立** |
| HEAD 實測 | **116 errors / 31 files（checked 93 source files）**，約 4.6 秒；與基線比對淨新增 0 |
| commit | 每批最後一行寫「未 [verified]：專案型別關卡基線本身不是綠的」（batch_protocol §7）；目前沒有任何 commit 帶 `[verified]`，CLAUDE.md 的「回退到 last-green」沒有正式的點可退 |
| CLAUDE.md 規則 | 「unit test → 型別 → health check 全過才 `git commit`，訊息帶 `[verified]`」。**「health check」沒有正式定義**；devlog 2026-06-10 的用法是「py_compile / import health check」 |
| 沒檢查到的 | 沒標型別的函式本體 mypy 預設不檢查（輸出中的 `annotation-unchecked` 提示）。若加 `--check-untyped-defs`，原型修完後另有 46 個（本設計不處理，見 §2.2） |

### 1.2 116 個錯誤分類

（逐檔逐行與修法見**附錄 A**；行號以 `b56e010` 為準，`823e9dc` 只有 `demo_app.py` 迴圈那 2 個後移 5 行；實作時以「檔案＋訊息」對照）

| 類 | 數量 | 是什麼 | 屬於哪一大類 |
|---|---:|---|---|
| A 雙路 import | 16 | `frontend/` 六個檔用 `try: from frontend import X` / `except ImportError: import X` 支援兩種啟動方式；mypy 把備援那行當成重複定義（`no-redef`）。`demo_app.py:50–51`、`data_workspace.py:32` 已有同寫法加 `# type: ignore[no-redef]` 的慣例 | 型別說明不足（mypy 無法表達的寫法） |
| B numpy 推論 | 21 | `np.zeros/empty/ones/full/arange(..., dtype=...)`、`.astype(float)` 在 numpy 2.2.6 型別描述＋mypy 2.3.1 下推不出型別（`var-annotated`）；`np.quantile` 被判成純量（`drift.py:209`）。實測最小例子 `m = np.zeros(n, dtype=bool)` 就會報 | **第三方型別描述（stub）** |
| C 用 `object` 當「任意型別」 | 35 | `BatchAvmModel` 8 個擬合後欄位標 `object`（`batch_avm/mapping.py:44–51`）→16 個；`ModelBundle.y_health: object \| None`（`deploy/bundle.py:66`、`:116`）→ bundle 3 個＋`demo.py` 10 個；估計器工廠 `Callable[[], object]`（`conformal_cv.py:52`、`cv_harness.py:31`）→4 個；`homogeneity.py:54` 的 `per_cell` 推成 `dict[str, object]` →2 個 | 型別說明不足 |
| D `None` 由流程保證、mypy 看不出 | 21 | 例：`runner.py:146` `r = None`，失敗時 `continue`，之後 `r["alarm"]` 一定有值（7 個）；`alarms.py:114,117` 由呼叫端保證（2 個，見下）；`demo.py:1387` `training_rows` 由 `acceptance.py:652` 保證設定；`notify.py:66` 只有 `g3` 為真時才會走到 | 型別說明不足（其中 4 個屬「邊界輸入才會壞」，見下） |
| E 推論太窄／變數重用／標註寫錯 | 23 | dict 字面值被推成 `dict[str, str \| None]` 之後塞 float（`demo.py:1012`）；同名變數在兩個分支是不同型別（`features.py:109` 的 `e` 是 int、`:118` 是陣列）；`for s, e in ...` 重用了 `except ... as e` 的名字（`demo_app.py`，`823e9dc` 第 3124、3126 行）；`sources.py:274` 標註寫了未匯入的 `"GroundTruth"`；`batch_wizard.py:172` `_trim_span(*Any, x)` 被 mypy 誤判參數太多 | 型別說明不足（`sources.py:274` 為標註寫錯，執行時不受影響） |

**三大類對應**

| 大類 | 數量 | 說明 |
|---|---:|---|
| 真的 bug（目前可觸發） | **0** | 逐一讀過 116 處：沒有一處在目前的呼叫方式下會讓結果不同或拋錯 |
| 　└ 邊界輸入才會壞（目前碰不到） | 4（D 類 3 處＋`alarms.py:117`） | `batch_avm/whiten.py:100`：`max_order < 1` 時 `best` 仍是 None → TypeError；唯一呼叫端 `residual.py:61` 用預設 3。`adapters/tep.py:185`：若 `_PLAN` 改成 drift 段排在 golden 段前面，`ref` 會是 None；`_PLAN`（`tep.py:71–77`）第一段固定是 golden。`tools/verify_optional_data.py:295`：JUnit 根元素若是 `<testsuite>` 而不是 `<testsuites>` 就 AttributeError；實測 pytest 9.1.1 輸出 `<testsuites>`。**`deploy/alarms.py:117`**（紅隊補）：`runner.py:137–138` 的 `not_applicable` 窗 `health_index` 是 None、且不會在 `alarms.py:96` 提早返回，直接傳進來會 `round(None, 4)` TypeError；目前呼叫端都擋掉：`monitor.py:1095` 先排除 `not_applicable`、只在 `raw_alarm` 時呼叫，`demo.incident_detail` 呼叫 `poll_once` 不傳 segments（不會產生 `not_applicable`），`monitor._workspace_detail` 整段包在 `try` 內、失敗退回「見資料管理報告」 |
| 　└ 標註本身寫錯（執行不受影響） | 1（E 類） | `deploy/sources.py:274` `"GroundTruth"` 未匯入；檔案有 `from __future__ import annotations`，執行時不求值；只有呼叫 `typing.get_type_hints` 才會出錯（專案程式沒有人呼叫；第三方會讀標註的情況見 §3.2） |
| 型別說明不足（自家程式） | 95 | A 16＋C 35＋D 21＋E 23 |
| 第三方型別描述 | 21 | B |

**受保護的檔案**（CLAUDE.md／batch_protocol：偵測器數學與 benchmark 判定不改）裡的錯誤共 **12 個**：`detectors/conformal_cv.py` 6、`detectors/dqi_x.py` 2、`detectors/drift.py` 1、`health.py` 2、`validation/benchmark.py` 1。其餘 104 個在 26 個一般檔。

### 1.3 死碼與「沒有呼叫端」的程式

（`deadscan.py`：掃 `src/ frontend/ tools/ tests/` 所有頂層函式／類別的名稱出現次數；再人工對照文件。行號為 `823e9dc`，實作時以名稱為準）

| 程式 | 位置（`823e9dc`） | 實況 | 結論 |
|---|---|---|---|
| `_mini_btn` | `frontend/demo_app.py` 約 246–250 | 只被 `_asset_card` 用 | 死碼 |
| `_asset_card` | 約 253–280 | 全 repo 0 個呼叫（devlog 2026-10-11 已記「沒有呼叫端，未動」） | 死碼 |
| `demo_app._STATUS` | 約 242–243 | 只被 `_asset_card` 用（`fleet.py:24` 另有同名、仍在用的表，不動） | 死碼 |
| `_tile` | 約 528–532 | 全 repo 0 個呼叫 | 死碼 |
| 舊頁首 | 約 136–152（`app.layout` 中沒有 id 的那個 `html.Div`：「ProcessGuard」「製程健康監控」字樣、`role-sel` 單選、`nav-fleet`／`nav-batchwiz`／`nav-segview`／`nav-events`／`nav-home` 按鈕） | `wb.shell`（`demo_app.py` 約 3641 行 `app.layout = wb.shell(app.layout)`）只取有 id 的子元件，這個 Div 從不掛上畫面；`nav-fleet`、`nav-batchwiz` 全 repo 只出現在這裡；`nav-segview`、`nav-events`、`nav-home`、`role-sel` 的 callback 依賴的是另外真正掛上的同 id 元件（`823e9dc` 重新 `git grep` 確認） | 死碼 |
| `#scr-results` 選擇器 | `frontend/assets/workbench.css` 第 18 行 `#scr-results>div:first-child,`（與 `#scr-history` 共用一條規則）、第 26 行 `.pg-controls #scr-results .pg-optional-tools label{margin-right:20px}`（`823e9dc` 行號未變） | `scr-results` 元素在 P1 UI-L1 移除（`tests/test_line_page_l1.py` 已鎖「不再掛上」），這兩個選擇器比對不到任何東西 | 死碼 |
| `notify.compose_notifications` | `src/health_index/notify.py` | 只被 `batch_avm/lifecycle.py` 用；`lifecycle.run_phase`／`due_phases` 只有 `tests/test_lifecycle_batch.py` 用 | **保留**：北極星 G1／G3 以通知收尾；P3-3（寄信）是消費端。P2-N1 另建 `deploy/notices.py` 給連續製程待辦，兩者並存的取捨留給 P3-3 設計（§4.4） |
| `deploy/demo.replay_preview` | `demo.py:426` | 程式與測試 0 個呼叫 | **保留**：`docs/guides/deploy_guide.md:26` 寫成對外程式介面的範例 |
| 其他「只有測試在用」的 17 個函式 | 如 `validation/benchmark.run_benchmark`、`crossval.cross_validate`、`deploy/lifecycle.rebuild_model` 等 | 驗證工具或程式庫介面 | 不在本項範圍（不是死碼） |
| `src/health_index/deploy/__pycache__/cli.cpython-310.pyc` | 本機未追蹤檔（被 `.gitignore` 的 `__pycache__/` 排除；2026-10-14 仍在） | 審查者分岔線留下、沒有對應原始檔 | 本機清理，不進 commit（§3.5） |

這些死碼裡的中文字（「製程健康監控」「● 健康」「○ 待建模」等）還在原始碼裡。P1 的 UI-G5a／G5b 要先盤點並改畫面字串（含禁止詞掃描、「製程」改「產線」），**死碼若還在，會進到盤點清單**，讓實作者白改或誤以為畫面上還有這些字——這是 P3-9-1 排在 UI-G5a 之前的理由（§4.1）。

### 1.4 文件索引工具（`tools/build_docs_index.py`）

- 資料流：`collect()` 掃 `docs/**`（跳過 `docs/handoff/`），`.md` 的標題取**檔內第一個 `# ` 標題**（`:109–110`）→ `indexes()` 產生 `docs/README.md`、6 個分類 README、`docs/index.html` → `main()` **每個檔都重寫**（`:194` `path.write_text(value, encoding='utf-8')`，Windows 寫成 CRLF）；`--check` 比對內容。各分類 README 頁尾固定寫「此目錄由 `tools/build_docs_index.py` 產生」（`:141`）。
- 實測：在 `43d4c8f` 的文件複本跑 `--check`，回報 `docs/devlog/README.md` 過期（在 `823e9dc` 紅隊實測是 3 個檔過期——索引是否過期取決於上一批收尾有沒有重跑，數字會變）。執行後手寫彙總的列被改掉（例如 2026-10-11 手寫彙總 4 批 → 只剩 UI-G3；2026-10-09 P1-M3～M6 → 只剩 M3；2026-10-08 P1-0、M1、M2 → 只剩 P1-0），所有產出檔變成 CRLF。
- 因此 batch_protocol §7 與各規格（如 `specs/P1-17a.md` §8.5）都要求「備份手寫 devlog 索引→跑工具→蓋回→CRLF 轉 LF→丟掉只有時間戳改變的 README」。

### 1.5 示範 API（`src/health_index/api/server.py`）

- `_prepare()`（`:84–107`）呼叫 `tep.generate(...)` 時不傳 `data_dir`（`dataset_id` 為 `tep` 或 `tep_tp` 都是），用預設 `tep.DEFAULT_DIR = os.path.join("data", "tep")`（`adapters/tep.py:59`，**相對於啟動時的工作資料夾**）。從專案根目錄以外啟動 → `FileNotFoundError: TEP 資料未就緒（缺 data\tep\m1d00.mat）…請下載`，誤導使用者重下載（設計期在暫存複本跑測試時就重現了這個訊息）。
- 自動監控指令列已處理同一問題：`deploy/monitor.py:1994–1996` `_project_root()` 取 `Path(__file__).resolve().parents[3]`，**並檢查 `<root>/src/health_index` 是資料夾，不成立就回傳 None**（非 editable 安裝時不亂猜）；`:2044` 起找到才 `os.chdir`（註解「報告 A2」）；網頁與測試行程刻意不 chdir。
- 「不讀 `HEALTH_INDEX_*`」：使用者裁決 **Q-R4**（`decisions_log.md`）——:8000 保留、文件寫明「讀不到產線、模型、工作區，只是示範用」；P1-6 D 已把這句寫進 API 說明（`server.py:56–60`）。所以這一點**依裁決是預期行為**。

### 1.6 審查報告 A2 其他項目的現況

| A2 項目 | 現況（HEAD） | 本設計處理 |
|---|---|---|
| `import frontend.demo_app` 會開資料庫並寫入 | **仍然如此**（實測：在空的暫存 `HEALTH_INDEX_DATA_DIR` 下載入後出現 `catalog.sqlite3`）。唯一來源是 `frontend/replay_workspace.py:352` `register()` 裡的 `store = ReplayWorkspace(data_dir)`（建構子建表；其他 register 都是延遲建立） | **不做**（§2.2） |
| 8 個測試檔 import 前沒設環境變數 | P0 步驟一後 `tests/conftest.py` 在收集前強制指到暫存，並在 session 結束比對 `data/models`、`data/workspace` | 已解決，不做 |
| pyproject 沒設 `testpaths` | 仍未設（`pyproject.toml` 只有 `pythonpath`） | **做**（P3-9-1） |
| 舊頁首、`_mini_btn`、`_asset_card`、`cli.cpython-310.pyc` | 見 §1.3 | **做**（P3-9-1） |
| API 不讀 `HEALTH_INDEX_*`、TEP 相對路徑 | 見 §1.5 | 前者依 Q-R4 不做；後者**做**（P3-9-1） |
| 通知與 `run_phase` 沒有呼叫端 | 見 §1.3 | 保留並註明（P3-9-1） |
| 「乾淨回歸」`region` 規則不檢查換線 | P1-6 A2（ad840fe）已移除 `region` | 已解決 |

### 1.7 P1 剩餘／P2 會改到的同一批檔案

| 檔案 | P3-9 改的地方 | 之後還會改它的批次 |
|---|---|---|
| `frontend/demo_app.py` | 2：行尾註解（`:44–49`、兩個迴圈行），不增行、不改字；1：刪舊頁首、`_STATUS`、`_mini_btn`、`_asset_card`、`_tile`（約 −60 行） | P1 剩餘多數畫面批（UI-L3 起，含 17a 規格引用 `_build`）；P2：Q1、Q2、Q4、K2、B5 |
| `src/health_index/deploy/demo.py` | 2：5 處 cast／標註＋頂端 1 行 import | P1-6 B（規格引用 `demo.py:715`）；P2：Q1～Q4、K1、N2、G2、G3 |
| `deploy/acceptance.py`、`bundle.py` | 2：標註、cast、`TYPE_CHECKING` 匯入 | P2：Q3、G2、S2 |
| `batch_avm/mapping.py` | 2：8 個欄位 `object`→`Any` | P2-B1（新增欄位） |
| `frontend/batch_wizard.py`、`batch_onboarding.py`、`batch_analysis.py` | 2：行尾註解與 1 個模組層標註 | P2：G1、B2、B3、B4、B5 |
| `frontend/data_workspace.py`、`candidate_workspace.py` | 2：行尾註解（不增行） | P1：UI-G4（規格引用行號） |
| `deploy/runner.py`、`alarms.py`、`sources.py` | 2：cast、`TYPE_CHECKING` 匯入 | UI-G4 規格引用 `runner.py:44`（讀取，不改） |
| `adapters/tep.py` | 2：1 個 cast | P2-S1（`generate` 不放回抽樣） |
| `api/server.py` | 2：1 行區域型別宣告；1：傳 `data_dir` | 無 |
| `frontend/assets/workbench.css` | 1：刪兩段選擇器 | 之後畫面批 |
| `tools/build_docs_index.py` | 1 | 無（各批只「執行」它） |
| `src/health_index/notify.py`、`batch_avm/lifecycle.py` | 2：notify 1 處 cast；1：模組說明加一句 | P2-G1 會改 `y_history.py`（lifecycle 間接用），不改這兩檔 |

（「1」＝P3-9-1、「2」＝P3-9-2）

---

## 2. 目標與不做的事

### 2.1 目標

1. 型別關卡 **0 錯誤**（依 §9 Q1 的選擇決定保護檔怎麼處理），之後 commit 依 CLAUDE.md 帶 `[verified]`。
2. 修型別**不改任何執行行為**，並有可重複、機械化的證明（§3.2），證明的範圍與限制寫清楚。
3. 刪除 §1.3 列為「死碼」的程式；把「保留」的寫清楚，不讓下一位審查者再當成死碼。
4. 文件索引工具不再蓋掉手寫開發日誌目錄、輸出 LF、內容沒變就不重寫；batch_protocol §7 的人工還原步驟取消。
5. 示範 API 從任何資料夾啟動都讀得到 TEP 示範資料（專案資料夾找得到時）。
6. 定義 CLAUDE.md 的「health check」（§9 Q3），讓 `[verified]` 有明確門檻。

### 2.2 不做的事（與留給誰）

| 不做 | 理由 | 留給 |
|---|---|---|
| 修型別時順便加 None 檢查、改流程、改函式簽名的意義 | 本項的承諾是「行為不變」；要改行為就是另一件事，要先寫測試 | 有需要時另案（例如 4 個「邊界輸入才會壞」若要改成清楚的錯誤訊息） |
| 開 `--check-untyped-defs`（另 46 個） | Rule 2；不屬於現行關卡 | 不排；需要時另提 |
| 讓 import 時不建立資料庫（`replay_workspace.register` 改延遲） | 首次啟動時 `catalog.sqlite3` 何時出現，與 P0 存放安全檢查（`storage.inspect`／`verify` 會提醒「資料工作區沒有 catalog.sqlite3」、manifest 比對）互動，改了要重驗 P0 整套情境；效益只是避免「忘了設環境變數的腳本」碰到檔頭計數；已有 `tests/conftest.py` 與 batch_protocol §2 的規定保護 | P3-8 現場部署驗證時再評估 |
| **模型登錄檔（`deploy/assets.py` 的 `AssetStore`）沒有檔案鎖**（P3-1 設計 §4.3 表、§4.4 第 6 點寫「記在 P3-9」） | 查證（HEAD）：`_load`／`_save`（`assets.py:96–119`）只用暫存檔＋`os.replace` 防「寫一半」，**沒有上鎖**；只有 `soft_delete_process` 關待辦時借用待辦檔的鎖（`:297–299`）。會同時寫的是：同一個網頁行程裡兩個人同時操作（`demo_app.py` 以 `app.run` 啟動，Flask 預設多執行緒；建產線、建模、啟用、刪除／還原都寫 registry），以及 P3-1 要新增的「事件檢查」寫入；**自動監控目前只讀 registry**（`monitor.py:450`、`:1666`），不是寫入者（紅隊此點的描述有誤，結論不變）。這是**並發正確性**問題，不是程式衛生；要決定哪些方法上鎖、讀要不要鎖、與待辦檔鎖的先後順序（避免互等），需要另一輪設計與並發測試 | **建議 P3-1 承接**：P3-1 會新增寫入 registry 的動作，鎖要和它一起設計（P3-1 第一批之前的前置小批，或併入 P3-1 第一批），沿用 `deploy/filelock.file_lock` 與 `events.py` 的寫法；網路磁碟上同一把鎖是否可靠仍由 P3-8 驗證。**請主代理同步修正 P3-1 設計那兩處文字**；若不同意由 P3-1 承接，至少在 `post_p2_plan.md` 另列一列，不能讓兩份設計互相指向對方而沒人做 |
| 示範 API 讀 `HEALTH_INDEX_*` | 使用者 Q-R4 已裁決「只是示範、讀不到產線」 | 不做 |
| `demo_app` 從其他資料夾啟動 | 部署指南第 38、340 行已規定 `Set-Location` 到專案資料夾 | P3-8 |
| 刪 `notify.py`、`batch_avm/lifecycle.py`、`demo.replay_preview` | 見 §1.3 | P3-3（寄信）；`replay_preview` 留在部署指南 |
| P1「清理」批的項目（`with_timeline=True`、`realtime_figure`、非延後 `_realtime_view`、`"results"` 舊名與 30 處測試、T-R14） | 那些是 L1 刻意留下、目前仍走得到的相容路徑，要連測試一起改 | **P1「清理」批**（`uiflow_design_final.md` §9 表「清理」列；§4.1） |
| 改 mypy 版本或旗標 | 會讓「錯誤數」失去可比性 | 不做（除非 §9 Q1 選 (b)） |
| 逐份改已寫好的實作規格（`specs/*.md`） | 規格本來就要求「以函式名對照」；P3-9 的改動不改任何函式名與行為 | 在 `specs/README.md` 加一段說明（§3.4 第 5 點的原文） |

---

## 3. 設計

### 3.1 修型別的原則（Rule 2、Rule 3、Rule 7）

**允許的寫法**（優先順序由上而下）：

1. **加或改型別說明**：區域變數 `x: np.ndarray = ...`、函式參數／回傳、模組層與類別欄位的標註（`object` → 具體型別或 `Any`）、`if TYPE_CHECKING:` 裡的匯入（只放在模組最外層）。
2. **`typing.cast("型別字串", 原運算式)`**：只用在「程式流程已保證不是 None／一定是某型別」的地方，旁邊用一句註解寫出保證來自哪一行（或哪幾個呼叫端）。**型別一律寫成字串**（`cast` 的第一個參數執行時會被求值；寫成字串才不會求值，也不會因只在 `TYPE_CHECKING` 匯入的名字而在執行時出錯）。
3. **`# type: ignore[代碼]  # 原因`**（逐行、必寫代碼與原因）：限 mypy 無法表達或誤判的寫法——雙路 import 16 處（沿用 `demo_app.py:50` 既有格式）、`batch_wizard.py:172` 的 `*Any` 展開 1 處、**同名變數重用 5 處**（`features.py` 的 `e` 2 行、`demo_app.py` 迴圈的 `e` 2 行、`verify_optional_data.py` 的 `source` 1 行），以及 §9 Q1 選 (d) 時保護檔的 12 行。`# type: ignore` 必須是該行第一段註解（mypy 只認第一段），原有註解接在原因後面。

**初稿的「區域變數改名」取消**（紅隊：比對工具的改名對應無法偵測「只改一半」，而這 3 處的舊名字在同一函式別處仍在用，漏改一處會讀到另一個變數或執行出錯）。改用逐行 ignore 後，這些行拿掉註解與 HEAD 逐字相同，比對工具不再需要「改名對應」功能。

**禁止**：`assert`、新增 `if ... raise`、改預設值、改計算順序、改名、`@overload`（會多出函式定義）、函式內的 `if TYPE_CHECKING:` 匯入、函式內只有標註沒有給值的 `x: T`（會讓 x 變成區域變數，見 §3.2）、整檔或整模組忽略（除非 Q1 選 (b)）、`# type: ignore` 不寫代碼或原因。

**`object` 該換成什麼**（Rule 7 擇一）：擬合後才有值、到處直接取屬性的欄位（`BatchAvmModel` 8 個、`ModelBundle.y_health`）用 **`Any`**，旁邊註解真正的類別。理由：換成精確型別 `X | None` 會讓所有取用處都要再加 None 判斷（那是改行為）或一長串 cast；原本的 `object` 本來就沒有提供任何檢查。代價：這 9 個欄位之後的取用不會被檢查（與現況相同）。估計器工廠：一般檔 `cv_harness.py` 的 `Factory` 別名**不改**（它是模組層的執行時物件），改在兩個呼叫處 `cast("Any", 工廠())`；保護檔 `conformal_cv.py:52` 依 Q1。

### 3.2 怎麼證明「修型別沒有改行為」

**證明的範圍**（紅隊 must，照實寫）：下列檢查證明的是「**在本節規則範圍內**，執行時會跑的程式沒變」；規則外的已知限制列在本節最後。不是「無條件證明一字不變」。

**第 0 層：只差註解的檔案——逐字比對**。把修改前後的檔案拆成 Python 詞元（tokenize），丟掉註解後逐一比較；相同就代表語法樹（含行號）相同、編出來的程式碼相同。不需要任何抹除規則。v2 原型：31 個改動檔中 **11 個屬於這一類**（5 個保護檔〔Q1 選 (d) 時〕、`features.py`、`demo_app.py`、`batch_analysis.py`、`batch_wizard.py`、`candidate_workspace.py`、`data_workspace.py`），全部「拿掉註解後逐字相同、語法樹含行號相同」。

**第 1 層：其餘檔案——語法樹比對＋變數作用範圍比對（工具 `docs/handoff/tools/type_only_check.py`，一次性開發腳本）**。

(1) 語法樹比對：把修改前後的每個檔解析成語法樹，抹掉「只有型別檢查器會讀、執行時不起作用」的部分後逐字比對。

| 抹掉 | 根據（Python 3.10.11 實測）與條件 |
|---|---|
| 函式內的區域變數標註 `x: T = v` 當成 `x = v`；函式內**只有** `x: T`（沒給值）則刪掉 | PEP 526：區域變數標註不求值（實測 `x: 未定義的名字 = 1` 可執行）。**但** `x: T` 會讓 x 成為該函式的區域變數（PEP 526 明文；實測反例 (a)：原本讀全域 X，加了 `X: int` 後 UnboundLocalError）——所以必須同時通過下面 (2) 的作用範圍比對 |
| 函式參數與回傳標註、模組層 `x: T = v` 的標註 | 只在檔案有 `from __future__ import annotations`（PEP 563：存成字串不求值）**而且**檔案沒有匯入 `fastapi`／`pydantic` 時抹掉；否則算差異。要改的檔中，`api/server.py`（FastAPI）只改函式內的區域宣告，簽名不動 |
| 類別欄位標註的「內容」（保留欄位存在與否） | **只在**檔案有 PEP 563、沒有匯入 `pydantic`／`fastapi`、且類別不繼承 `BaseModel` 時抹掉；否則算差異（紅隊反例 (d)：沒有 PEP 563 時類別建立當下就求值，換成不存在的名字 NameError；反例 (e)：pydantic 欄位 `seed: int` 改 `seed: str`，同一請求改版後 ValidationError——兩者初稿工具都判「相同」，本設計已實測重現）。欄位名稱、預設值、`ClassVar`／`InitVar`／`KW_ONLY`／`Final` 與欄位增減一律算差異（dataclass 用類別標註決定欄位） |
| `cast("字串", v)` → `v`；因此產生的 `x = x` 刪掉 | `typing.cast` 原始碼就是 `return val`。只抹「從 typing 匯入的 cast」（`from typing import cast` 或 `typing.cast`）；第一個參數不是字串常數就算差異。`x = cast("T", x)` 在 x 原本是全域時會讓 x 變區域（反例 (b)）——由 (2) 抓 |
| 模組最外層的 `if TYPE_CHECKING:`（沒有 else）整塊 | 執行時 `TYPE_CHECKING` 為 False。**函式內**的 `if TYPE_CHECKING: import json` 會讓 json 變區域（反例 (c)）——一律算差異（§3.1 禁止），(2) 也抓得到 |
| `typing` 匯入：**只准新增，不准刪** | 匯入會綁定名字（可能蓋掉同名變數）。舊檔有的 typing 匯入名字，新檔必須都還在（反例 (f)：刪掉仍在執行時用到的 `from typing import NamedTuple`，NameError）；新增的名字不得出現在抹除後的執行程式裡 |
| 註解（含 `# type: ignore[...]`） | 不進語法樹 |

不支援改名（沒有 `--alias`）：任何改名都算差異。

(2) 變數作用範圍比對（初稿沒有，紅隊 must）：用 Python 內建的 `symtable` 對修改前後每個作用範圍（模組、類別、每個函式）列出每個名字是「區域／全域／自由變數／參數」；**舊檔每個名字的分類在新檔必須相同**，新增的名字只能是 `typing`／`TYPE_CHECKING` 匯入的名字或只出現在標註裡的名字。v2 實測：這一層抓到反例 (a)(b)(c)(d)(f) 與「只改一半的改名」(g)；(e) 抓不到（pydantic 欄位型別改了，名字分類不變）——由 (1) 的類別欄位規則負責。兩層要一起用。

(3) 自我檢查 `--selftest`：工具內建 §6.2 列的允許寫法與反例，**每次使用前先跑**，允許寫法要判「相同」、每個反例都要判「差異」，輸出記在 devlog。

**v2 原型結果（`823e9dc` 複本）**：31 個改動檔：11 個只差註解；其餘 20 個用初稿語法樹比對（未加 alias）全部相同（`93 equivalent, 0 different`）；`v2_check.py` 的作用範圍比對：**31 個檔沒有任何既有名字改變分類**，新增的名字只有 `cast`、`Any`、`TYPE_CHECKING`，以及 `TYPE_CHECKING` 區塊裡匯入的 `pd`、`GroundTruth`。紅隊另用自己的工具交叉檢查初稿原型的 31 個檔，結論相同（原型的實際改動沒踩到漏洞，問題在工具本身）。

**已知限制（fail loud）**：標註內容在執行時會被讀的情況——專案自己的程式沒有呼叫 `typing.get_type_hints`、`__annotations__`、`inspect.signature`（`git grep` 已查）；第三方會讀：`dataclasses`（欄位，已由類別欄位規則處理）、`pydantic`／FastAPI（已由簽名與類別欄位規則處理）、**Dash 4.4.1 的 MCP 模組**會對 callback 呼叫 `typing.get_type_hints`（`dash/mcp/primitives/tools/callback_adapter.py:359`；`dash.py:612` 預設關閉，可由設定或環境變數開啟）。本專案沒有開啟，P3-9 也沒有改任何 callback 的標註；若日後開啟 Dash MCP，標註寫錯的名字（如初稿的 `sources.py:274`）會在那時出錯，屆時要另行檢查。

**第 2 層：載入檢查**（§9 Q3 建議的 health check 定義）：在暫存的 `HEALTH_INDEX_*` 下載入 `health_index` 與 `frontend` 的**全部模組**，並編譯 `tools/*.py`。原型 `v2_loadcheck.py`：環境變數沒指到暫存就拒絕執行（結束碼 1）；`823e9dc` 複本與 v2 試修複本都是 86 個模組＋2 個套件、5 個工具檔、0 失敗、約 2.4～2.5 秒。初稿只載入 3 個入口，實測只載到 75 個模組，**有 13 個沒載到**（含 P3-9 會改的 `notify`、`validation.benchmark`、`validation.cv_harness`、`adapters.dataframe`、`batch_avm.lifecycle`），所以改成全部載入。

**第 3 層：測試結果與修改前相同**：commit 前跑一次全套（batch_protocol §3），通過數、略過數與修改前一批一致。設計期在 `823e9dc` 複本與 v2 試修複本放 TEP 唯讀副本，跑 19 個相關測試檔＋1 條確認載入的是複本的探針：**兩邊都是 187 passed、0 failed、0 skipped**（HEAD 複本 174 秒、試修複本 166 秒；探針兩邊都通過）。19 個檔＝`test_alarms`、`test_api`、`test_batch_avm_isolation`、`test_batch_mapping`、`test_batch_onboarding`、`test_batch_selection`、`test_bundle`、`test_dqi_x`、`test_drift`、`test_features`、`test_homogeneity`、`test_notify`、`test_lifecycle_batch`、`test_runner`、`test_whiten`、`test_conformal_cv`、`test_cv_harness`、`test_segment`、`test_benchmark`（含 TEP 的 DoD 測試）。初稿在缺 TEP 的複本跑，19 個案例兩邊都沒跑到、沒有證明力（紅隊指出），本次已補。全套仍待實作時跑

**第 4 層（只在 Q1 選 (a) 時需要）**：`validation.benchmark.run_benchmark` 修改前後輸出逐位元相同（沿用 devlog 2026-10-07 (h) 的做法）。耗時 NOT VERIFIED。Q1 選 (d) 時保護檔屬第 0 層（拿掉註解逐字相同），不需要這一層。

### 3.3 各類修法（v2 原型已實作並驗證）

| 類 | 修法 | 原型結果 |
|---|---|---|
| A 雙路 import（16） | 備援那行行尾加 `# type: ignore[no-redef]  # script 直跑的備援 import（與套件 import 同名）；mypy 無法表達`（不增行） | 0 錯 |
| B numpy（21） | 一般檔加 `: np.ndarray`；保護檔依 Q1 | 0 錯 |
| C `object`（35） | §3.1 的 `Any`／`cast("Any", 工廠())`；`homogeneity.py:54` `per_cell: list[dict[str, Any]]`；保護檔 `conformal_cv.py` 依 Q1 | 0 錯 |
| D None 由流程保證（21） | 字串 cast＋一句保證來源註解（附錄 A 逐處列出）；保護檔依 Q1 | 0 錯 |
| E（23） | 區域標註（`rec: dict[str, Any]`、`m: dict[str, Any]`、`segment_bounds: tuple[tuple[int, int, int, str], ...]`、`dependencies: dict[str, str \| None]`、`SOURCES: dict[str, dict[str, Any]]`、`report: dict[str, Any]`、`_PROPOSALS: dict`）；`server.py` 在 `if` 前宣告 `gt: tep.TEPGroundTruth \| syn.SyntheticGroundTruth`（gt 原本就是該函式的區域變數，作用範圍比對確認不變）；`sources.py` 以 `TYPE_CHECKING` 匯入 `..adapters.base.GroundTruth` 並去掉引號與 `noqa`；`demo.py:1369` `cast("tuple[AcceptanceReport, ModelBundle]", ...)`＋`TYPE_CHECKING` 匯入（原型用 `tuple[Any, Any]`，精確版 NOT VERIFIED）；同名變數重用 5 行逐行 ignore；`batch_wizard.py:172` 一個 ignore | 0 錯 |

**v2 原型總量**（Q1 (d)）：31 個檔、+103／−86 行；新增 `# type: ignore[代碼]` 34 個（一般檔 22：雙路 import 16、同名重用 5、`*Any` 1；保護檔 12）、字串 cast 15 個；mypy `Success: no issues found in 93 source files`（約 4.6 秒）。Q1 選 (a) 時保護檔改用初稿原型的修法（+14／−12 行，初稿已驗證 mypy 0 錯），一般檔相同。

### 3.4 關卡轉綠後的流程（P3-9-2 一起改文件）

1. **`[verified]` 的條件**（commit 前全部要過，任一步沒做就不得標，Rule 12）：
   1. 全套 `pytest tests/` 全綠（batch_protocol §3 原指令）。§3 列的已知偶發失敗測試（`test_fwer_rule::test_bundle_is_single_source_and_caches_match`，計時判斷）單獨重跑通過、並在 commit 內文註明者，**仍可標** `[verified]`（Rule 7 擇一：與 §3 現行規則一致；它是機器忙碌造成的計時誤差，不是邏輯錯）。
   2. mypy（§4 原指令、原旗標）輸出最後一行 `Success: no issues found in N source files`。
   3. **載入檢查**（＝CLAUDE.md 所稱 health check，§9 Q3；與 :8000 的 `/health` 端點、產品名 Health Index 都無關）：
      ```
      HEALTH_INDEX_DATA_DIR=<暫存>/lc/data HEALTH_INDEX_MODELS_DIR=<暫存>/lc/models PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe docs/handoff/tools/load_check.py
      ```
      `load_check.py`（約 30 行，照 `v2_loadcheck.py`）：兩個 `HEALTH_INDEX_*` 沒設或不在暫存資料夾 → 印原因、結束碼 1；確認載入的 `health_index`、`frontend` 在 repo 內；`pkgutil.walk_packages` 載入兩個套件的全部模組；`py_compile` 編譯 `tools/*.py`（輸出放暫存）；任一失敗 → 列出模組與錯誤、結束碼 1。DoD 三條成功判準不放這裡：已由全套測試裡的 `tests/test_benchmark.py` 涵蓋。
2. **batch_protocol 要改的地方**：
   - §4 改成「型別檢查：0 錯誤」：只留 mypy 指令，判準是輸出 `Success`；記錄 mypy 2.3.1、numpy 2.2.6（換版導致錯誤數變動 → 另開一批處理，不在功能批順手改）。`mypy_compare.py` 與 `mypy_baseline.txt` 留在 `docs/handoff/tools/` 當歷史紀錄，**不再寫進每批流程**（基線歸零後 mypy 自己就會列出每個錯誤）。
   - §4 加三條防誤用規則（紅隊：關卡變 0 之後，最省事的「過關」做法是亂加 Any／cast／ignore）：
     1. 新增的 `# type: ignore` 必須寫代碼與原因：`# type: ignore[代碼]  # 原因`。
     2. 新增的 `cast` 第一個參數必須是字串，旁邊寫保證來自哪一行（或哪些呼叫端）。
     3. commit 內文或 devlog 列出本批新增的 ignore／cast／`Any` 標註數量與理由；複審者用 `git diff <起點> | grep -nE "type: ignore|cast\(|: Any|-> Any"` 逐條檢查。
   - 新增 §4a「載入檢查（CLAUDE.md 所稱 health check）」：上面的指令與說明。
   - §5 加一行：「只加型別說明的批次可用 `docs/handoff/tools/type_only_check.py` 證明執行程式沒變；用前先跑 `--selftest`（每個反例都要判差異），輸出記在 devlog。」（需要時才用，不是每批必做）
   - §7 最後一行改成：「§3 全套、§4 `Success`、§4a 載入檢查全部通過，才在第一行尾加 `[verified]`；任一步沒跑或沒過就寫『未 [verified]：<原因>』。」並加入上面第 1.1 點的偶發失敗規則。
3. `docs/handoff/README.md` §3 第 3、6 點同步改寫（「型別比對淨新增 0」→「型別 0 錯誤＋載入檢查」；「不加 [verified]」→ 照 batch_protocol §7）。
4. CLAUDE.md 不改（它已經寫了規則；本設計只是讓規則做得到；「health check」的定義寫在 batch_protocol §4a，依 Q3）。
5. `specs/README.md` 加一段（原文，紅隊建議）：「P3-9 的兩批改動不算使用規則 2 的『不相容改動』，不需停下：P3-9-1 刪除 `demo_app.py` 沒有掛上畫面的舊頁首與 `_STATUS`、`_mini_btn`、`_asset_card`、`_tile`（之後行號往前移約 60 行），並讓文件索引的三個人工步驟不再需要；P3-9-2 只加型別說明、字串 `cast`、檔頭 `typing`／`TYPE_CHECKING` 匯入與行尾 `# type: ignore[代碼]` 註解。一律以函式名對照。P3-9-2 之後，各規格最後一行的『未 [verified]』改照 `batch_protocol.md` §7 新規定。」

### 3.5 死碼清理與保留標記（P3-9-1）

- 刪除：`demo_app.py` 的舊頁首（`app.layout` 中沒有 id、含「ProcessGuard」字樣的那個 `html.Div`）、`_STATUS`、`_mini_btn`、`_asset_card`、`_tile`；`workbench.css` 第 18 行去掉 `#scr-results>div:first-child,`（保留 `#scr-history>div:first-child{flex-wrap:wrap;gap:12px}`）、第 26 行去掉 `.pg-controls #scr-results .pg-optional-tools label{margin-right:20px}`。
  - 不連帶刪任何仍有使用的常數（`_OK`、`_BAD`、`_ACCENT`、`_btn` 都還有 10～30 處使用）。
  - 原本給異常證據頁的 `.pg-optional-tools label` 間距，L1 合併後已經不作用；若 UI-W 走查認為需要，另以 `#scr-fleet` 處理（不在本批）。
  - 網頁標題 `title="ProcessGuard 製程健康監控"`（約第 75 行）**是活的**，不在本批刪改範圍（屬 UI-G5b 用語）。
- 保留並註明：`notify.py` 模組說明、`batch_avm/lifecycle.py` 模組說明各加一句「產品程式目前沒有呼叫端（2026-10 審查 A2）；保留給 P3-3 寄信與批次線上監控，不是死碼」。
- 本機清理：刪除未追蹤的 `src/health_index/deploy/__pycache__/cli.cpython-310.pyc`（被 `.gitignore` 排除，不進 commit）；devlog 記一行。
- 歷史文件（`docs/audits/system_issues_review.md`、`docs/devlog/2026-06-16.md`、`2026-10-11.md`）提到 `_asset_card` 的地方不改（紀錄當時的狀態）。

### 3.6 文件索引工具（P3-9-1）

Rule 7 擇一：devlog 標題來源採 **手寫的 `docs/devlog/README.md`**，不採路線圖 `post_p2_plan.md` P3-9 列寫的「讓工具讀每日紀錄的彙總標題」。理由：(1) 不必改任何歷史 devlog（Rule 3）；(2) batch_protocol §7 本來就規定「手改 README、標題彙總當天各批」，只是工具會蓋掉；(3) 每日檔裡各批都用 `# ` 開頭，改成「第一個標題＝彙總」要動既有檔。被放棄的做法標記：**請主代理在 `post_p2_plan.md` P3-9 列註明「改採讀手寫 devlog/README.md（見 P3-9 設計 §3.6）」**，以免接手者照路線圖去做。

- `devlog_titles()`（新）：讀 `docs/devlog/README.md` 每列 `| [標題](YYYY-MM-DD.md) |`，得到「檔名→標題」。
- `collect()`：devlog 的 `.md` 若在表內就用表內標題；不在表內（新的一天）才退回檔內第一個 `# ` 標題，並照日期排進表裡（`--check` 會先回報過期，fail loud）。
- devlog 分類 README 的頁尾改成「列表由 `tools/build_docs_index.py` 補齊；每日標題以本檔手寫為準」（其他分類頁尾不變），避免「此目錄由工具產生」讓人以為手改會被蓋掉。
- `main()`：內容沒變就不寫；要寫時 `newline='\n'`（`.gitattributes` 規定 LF）。
- `pyproject.toml` `[tool.pytest.ini_options]` 加 `testpaths = ["tests"]`。
- 原型實測（初稿，`b56e010` 文件複本）：修後重跑，`docs/devlog/README.md` 與 HEAD 逐位元相同、`--check` 通過；新增一個沒有索引列的日期檔，`--check` 回報過期、執行後以檔內標題加在最上面；產出為 LF。紅隊在 `823e9dc` 重跑也得到 devlog README 逐位元相同。頁尾改字後，devlog README 會多改這一行。
- **一次性變動**：實作時重產一次，`docs/index.html` 與分類 README 會一起帶上「當時已累積的過期內容」（例如 3 天的搜尋標題改成手寫彙總、新增日誌的計數），大小視當時而定，不寫死數字。
- batch_protocol §7 刪去「還原手寫版、CRLF 轉 LF、`git checkout --` 丟掉只改時間戳的 README」三步；`specs/README.md` 的說明見 §3.4 第 5 點。

### 3.7 示範 API（P3-9-1）

- `server.py` 加小函式 `_tep_data_dir()`（每次呼叫時計算）：`root = Path(__file__).resolve().parents[3]`；**`(root / "src" / "health_index").is_dir()` 成立才回傳 `str(root / "data" / "tep")`，否則回傳 `tep.DEFAULT_DIR`**（相對路徑，與現況相同）。這兩行條件照抄 `monitor.py:_project_root()`（紅隊：初稿少了這個檢查，非 editable 安裝時 `parents[3]` 會指到 site-packages 上層，連「在專案根目錄啟動」都會讀不到 TEP，反而退步）。不直接 import `monitor`（會把整個監控模組拉進示範 API）。`_prepare()` 呼叫 `tep.generate(..., data_dir=_tep_data_dir())`（`tep`、`tep_tp` 兩種都是）。
- Rule 7：不採 monitor 的 `os.chdir`，因為 API 模組會被 TestClient 與網頁行程載入，改工作資料夾會污染呼叫端。
- 只改 TEP（API 唯一讀檔的資料集；`synthetic` 不讀檔）。不改 API 說明文字（Q-R4 的「只是示範」照舊）。

### 3.8 畫面、資料格式與舊資料相容

- 畫面：無變化（舊頁首從未掛上；CSS 選擇器比對不到元素）。
- 資料格式：無變化。`BatchAvmModel`、`ModelBundle` 只改欄位標註內容，欄位名稱、順序、預設值不變；joblib 存的是物件內容與類別名稱，不含標註，**舊模型檔照常可讀**（比對工具的類別欄位規則確認欄位沒有增減）。
- 文件：`docs/index.html` 與分類 README 一次性重產（§3.6）；`docs/devlog/README.md` 只多頁尾一行。

### 3.9 稽核

- 每批 devlog 記：mypy 輸出最後一行、`type_only_check --selftest` 與比對輸出（每個檔分成「只差註解／型別等價／差異」）、載入檢查輸出、全套測試通過數與修改前比較、新增 ignore／cast／Any 數量與理由、使用者資料 sha256。
- 第一個帶 `[verified]` 的 commit 內文寫明「自本 commit 起型別關卡為 0；之前的 commit 都不是 verified」。
- 之後若有批次無法全過，照實寫「未 [verified]：<原因>」，不得省略。

---

## 4. 與 P1 剩餘、P2、其他 P3 的關係

### 4.1 與 P1「清理」、UI-G5a／G5b 的分工（不重複）

分界原則：**P1「清理」＝L1 刻意留下、今天仍走得到的相容路徑（要連測試一起改）；P3-9-1＝今天就走不到或比對不到的東西（不需要改測試）**。

| 項目 | 負責 | 備註 |
|---|---|---|
| `fleet.line_detail_data(with_timeline=True)` 預設路徑 | P1「清理」 | P3-9 不碰 `fleet.py` |
| `fleet.realtime_figure`、非延後 `fleet._realtime_view` | P1「清理」 | |
| `"results"` 舊名（`wb.LINE_SCREENS`、`_run`／`_show_screen`、`test_storage_ui` 等 30 處 `_run("results", …)`） | P1「清理」 | |
| T-R14 改測合併頁或刪除 | P1「清理」 | |
| `workbench.css` 兩段 `#scr-results` 選擇器 | **P3-9-1** | P3-9-1 排在 P1「清理」之前，清理批動工時這兩段已不存在，不會兩邊都改（初稿「清理批不得順手刪」這條限制只寫在本設計、清理批的實作者看不到，紅隊指出；改成先做就不需要這條限制） |
| `demo_app` 舊頁首、`_STATUS`、`_mini_btn`、`_asset_card`、`_tile` | **P3-9-1** | 排在 UI-G5a 之前，讓 G5a／G5b 的字串盤點看不到這些死碼（§1.3 最後一段） |
| 型別錯誤 | **P3-9-2** | P1「清理」要刪的程式裡沒有任何型別錯誤（`fleet.py` 0 個），兩邊不重疊 |

順序（Rule 7 擇一；兩位紅隊意見不同：一位建議提前到 G5a 之前，一位建議取消本批、併入 P1「清理」）：**採「提前到 UI-G5a 之前，並與文件索引工具、示範 API 合成一批」**。理由：(1) 併入清理批（第 19 批）時間在 G5a／G5b（第 16、17 批）之後，死碼字串仍會進盤點，還得另在 next_batches §16／§17 加排除說明；(2) 與另兩個小修合批，流程成本（全套測試＋≥2 位複審）只付一次，回應「切太細」的意見；(3) 初稿怕「規格引用的 `demo_app.py` 行號移動」——規格本來就要求以函式名對照，UI-L2 一批就讓該檔多了 168 行，−60 行不是特例。

若使用者不同意在 P1 中途插入這一批：改排在 P1 全部完成後，**並請主代理在 `next_batches.md` §16、§17 各加一行**「舊頁首、`_STATUS`／`_mini_btn`／`_asset_card`／`_tile` 是死碼，由 P3-9-1 刪除，G5a／G5b 不改、不列入盤點」。

### 4.2 與 P1 其他剩餘批

- **當時進行中的 P1 批**：P3-9 各批都等它 commit 後再開始；開工時以當時 HEAD 重跑 mypy，錯誤清單依「檔案＋訊息」對照附錄 A（行號會移動；batch_protocol 規定不得淨新增，所以數量不會多於 116；若有附錄 A 沒有的錯誤 → 違反「不得淨新增」，停下回報）。
- **已寫好規格的批（17a、P1-6 B、UI-G4）**：P3-9-1 讓 `demo_app.py` 少約 60 行；P3-9-2 讓少數檔案頂端多 1～5 行（新增 `from typing import ...` 或 `TYPE_CHECKING` 區塊），`demo_app.py` 行數不變。`specs/README.md` 的說明（§3.4 第 5 點）明寫這些不算「不相容改動」，Codex 不必停下來問。Q2 選 (b) 時，P3-9-2 在這三批之後，不會碰到它們。
- **17a**：修 `_build` 少一個回傳值的真 bug（mypy 抓不到，因為 callback 沒標型別）；與 P3-9 無重疊。
- **UI-W、T7**：無重疊。

### 4.3 與 P2

- P3-9-2 在 P2 之前完成時（§9 Q2 (a) 或 (b)），P2 各批照「0 錯誤」規則：例如 P2-B1 在 `BatchAvmModel` 新增擬合後欄位時沿用 `Any`；P2-Q3 在 `ModelBundle` 新增欄位時要寫對型別。P2 設計寫的「mypy 淨新增 0」在 0 基線下等於「0 錯誤」，不必改 P2 設計。P2 的實作規格還沒寫，之後會直接對著修好的程式寫。
- P2-N1 新建 `deploy/notices.py`（連續製程待辦的通知內容），與 `notify.py`（批次 G1／G3）並存；P3-9 不合併（§4.4）。
- P2-G1 改 `y_history.py`，`lifecycle.run_phase` 間接受影響；P3-9-1 只改 `lifecycle.py` 的模組說明，不衝突。
- P2-S1 改 `tep.generate`（不放回抽樣）；P3-9-1 只多傳 `data_dir`，相容。

### 4.4 與其他 P3 項目

| 項目 | 關係 |
|---|---|
| P3-1 已知事件 | **登錄檔檔案鎖建議由 P3-1 承接**（§2.2）；請主代理同步修正 P3-1 設計 §4.3 表「P3-9 程式衛生」列與 §4.4 第 6 點。P3-1 若在 P3-9-2 之後做，新程式要維持 0 錯誤 |
| P3-3 寄信 | `notify.compose_notifications`（批次）與 `deploy/notices.py`（連續，P2-N1）是兩個消費來源；要不要合併由 P3-3 設計決定（Rule 7：P3-9 只標出，不合併） |
| P3-8 現場部署 | 承接「import 時建立資料庫」與「`demo_app` 從其他資料夾啟動」的評估（§2.2）；網路磁碟上的檔案鎖可靠度（含之後登錄檔的鎖） |
| P3-10 完整驗收 | P3-10 設計（`designs/p3/P3-10_full_acceptance.md`）已列「型別錯誤清零：P3-9，建議排在 P3-10-e 之前」；本設計同意，**P3-9-2 是 P3-10-e 的前置**（Q2 三個選項都在 P3-10 之前） |
| P3-7 等新功能 | 若在 P3-9-2 之後做，新程式要維持 0 錯誤 |
| P3-11 最終交付 | 交付時的 commit 帶 `[verified]` 依賴 P3-9-2 |

---

## 5. 實作批次切分

初稿 5 批（a～e）合併成 **2 批**（紅隊：每批都要跑全套與 ≥2 位複審，c、d、e 都很小，流程成本比改動本身大；a、b 是同一套方法）。

| 批 | 範圍 | 改動檔案 | 驗收（測試編號＋一句 WHY） | 時間與依賴 |
|---|---|---|---|---|
| **P3-9-1** 小修與舊程式清理（原 c＋e＋d） | §3.5、§3.6、§3.7 | `tools/build_docs_index.py`、`pyproject.toml`、新 `tests/test_docs_index_tool.py`、`src/health_index/api/server.py`、`tests/test_api.py`（加 1 條）、`frontend/demo_app.py`、`frontend/assets/workbench.css`、`src/health_index/notify.py`、`src/health_index/batch_avm/lifecycle.py`（模組說明各一句）、`docs/handoff/batch_protocol.md` §7、`specs/README.md`、`docs/index.html` 與分類 README（重產一次） | T9-7（手寫 devlog 標題保留）、T9-8（新日期檔自動加列且 `--check` 先報過期）、T9-9（LF、內容沒變不重寫）、T9-10（從別的資料夾啟動也用專案的 `data/tep`；找不到專案資料夾時維持舊行為）；驗收步驟 C1 在 repo 根目錄不帶參數跑 `pytest --collect-only -q` 只收 `tests/`；D1 刪除前 `git grep` 每個名字只剩定義；D2 刪除前後 `demo_app.app.layout`（shell 之後）收集到的 id 與元件型別集合相同（一次性腳本，輸出記 devlog）；D3 `git grep scr-results -- frontend` 只剩測試；沿用既有 `test_line_page_l1`、`test_fleet::test_mounted_in_demo_app`、`test_navigation_ui`。初稿的 D4（開伺服器截圖比對）取消：D2 已證明掛上的畫面元件不變 | 不受 Q1／Q2 影響。**建議排在 UI-G5a 之前**（§4.1）；需要當時進行中的 P1 批先 commit |
| **P3-9-2** 型別關卡轉綠（原 a＋b） | §3.1–3.4：116 個錯誤（一般檔 104＋保護檔 12，保護檔依 Q1）；比對工具與載入檢查腳本；改流程文件；第一個 `[verified]` commit | 附錄 A 的 26 個一般檔＋5 個保護檔（依 Q1）；新 `docs/handoff/tools/type_only_check.py`、`docs/handoff/tools/load_check.py`；`docs/handoff/batch_protocol.md`（§4、§4a、§5、§7）、`docs/handoff/README.md` §3、`specs/README.md` | V1 mypy `Success`；V2 `type_only_check --selftest` 全過，再比對修改前後：保護檔必須「只差註解」（Q1 (d)），其餘「只差註解」或「型別等價」，**0 差異**；V3 載入檢查；V4 全套測試通過數與前一批相同；（只在 Q1 選 (a)）V5 `run_benchmark` 前後逐位元相同 | **§9 Q1、Q2**；Q1 選 (b) 時保護檔不改、改在 `pyproject.toml` 加 `[tool.mypy]` 對這 5 個模組 `ignore_errors = true` 並寫明；選 (c) 時本批只修 104 個、不轉綠、不改 `[verified]` 規則 |

每批照 batch_protocol（先寫測試→紅→實作→全套→型別→變異→≥2 視角獨立複審→devlog→commit）。P3-9-2 沒有新行為可測，以 V2 的工具自我檢查代替變異測試（§6.2）。

---

## 6. 測試計畫（只測新增或改變的行為）

### 6.1 新測試（pytest）

初稿的 T9-1～T9-6（比對工具的 pytest）**取消**：工具改成 `docs/handoff/tools/` 的一次性開發腳本（沿用 `mypy_compare.py`、`run_mut_example.py` 的慣例，Rule 11），檢查改由工具內建的 `--selftest` 負責（§6.2）。編號保留，不重編。

| 編號 | 檔案 | 情境與斷言 | WHY | 變異目標（拿掉要紅） |
|---|---|---|---|---|
| T9-7 | `tests/test_docs_index_tool.py` | 在 `tmp_path` 複製 `tools/build_docs_index.py` 與 `tools/docs_index_template.html`，建最小 `docs/`（含 6 個分類資料夾）：devlog 有兩天，手寫 README 的標題與檔內第一個 `# ` 不同 → 用子行程執行工具後 README 的表格列逐位元不變、`--check` 結束碼 0 | 工具曾把彙總多批的標題蓋成第一批的標題（2026-10-08／09／11 實測），每批都要人工還原 | 拿掉「優先用手寫標題」→ 紅 |
| T9-8 | 同上 | 再加一個沒有索引列的日期檔 → `--check` 結束碼非 0 且列出 `docs/devlog/README.md`；執行後新列在最上面、標題取檔內第一個 `# ` | 新的一天仍要被索引；漏了要大聲講 | 讓新檔被略過 → 紅 |
| T9-9 | 同上 | 產出檔不含 `\r\n`；第一次執行後用 `os.utime` 把每個產出檔的修改時間設成很舊的固定值，再執行一次 → 修改時間仍是那個值 | Windows 上寫成 CRLF、每次重寫，讓每個索引都看起來被改過（紅隊：直接比兩次修改時間，在時間解析度粗或執行很快時測不出「每次都重寫」） | 拿掉 `newline='\n'` → 在 Windows（本專案平台）紅；拿掉「沒變不寫」→ 紅 |
| T9-10 | `tests/test_api.py`（加在既有檔） | (1) `monkeypatch.chdir(tmp_path)`；把 `server.tep.generate` 換成只記下 `data_dir` 後拋自訂例外的替身；POST `/analyze`（`dataset_id="tep"`）→ 記下的路徑等於 **`str(Path(__file__).resolve().parents[1] / "data" / "tep")`**（由測試檔位置算，不讀 server 的常數，避免同義反覆）。(2) `monkeypatch.setattr(server, "__file__", str(tmp_path / "a" / "b" / "c" / "d" / "server.py"))`（`parents[3]` 底下沒有 `src/health_index`）→ 記下的路徑等於 `tep.DEFAULT_DIR` | 從別的資料夾啟動示範 API 時，TEP 會報「資料未就緒，請下載」誤導使用者重下載；找不到專案資料夾時不能亂猜（非 editable 安裝） | 改回不傳 `data_dir` → (1) 紅；拿掉 `src/health_index` 檢查 → (2) 紅 |

### 6.2 比對工具的自我檢查（`type_only_check.py --selftest`，取代 T9-1～T9-6）

每組是一對內嵌的舊／新程式；「相同」組要判相同，「差異」組要判差異。任一組不符 → 結束碼 1。每次用工具前先跑，輸出記 devlog；複審者另在自己的複本做一次偷改，確認工具會紅。

| 組 | 內容（舊 → 新） | 期望 | 拿掉哪條規則會不符 |
|---|---|---|---|
| S1 | PEP 563 檔：加參數／回傳標註、區域 `x: T = v`、模組層 `X: T = v`、模組最外層 `if TYPE_CHECKING:` 匯入、新增 `from typing import cast, Any` | 相同 | 拿掉「區域標註當成指定」等抹除規則 |
| S2 | `cast("np.ndarray", v)`；x 原本就是區域變數時 `x = cast("dict", x)` | 相同 | 拿掉 cast 抹除 |
| S3 | dataclass 欄位 `y: object = None` → `y: Any = None`（PEP 563、無 pydantic） | 相同 | 類別欄位規則寫太嚴 |
| S4 | 只加 `# type: ignore[代碼]  # 原因` | 相同，並歸類為「只差註解」 | 「只差註解」分類 |
| S5 | 改常數；加 `assert r is not None`；改預設值；對調兩行；改 docstring | 差異（各一組） | 抹除範圍過大 |
| S6 | `cast(np.ndarray, v)`（非字串）；檔內自己定義的 `def cast(...)` | 差異 | 「非字串算差異」「只抹 typing 的 cast」 |
| S7 | 反例 (a)：函式內加 `X: int`（X 原本讀全域） | 差異 | 作用範圍比對 |
| S8 | 反例 (b)：`R = cast("dict", R)`（R 原本是全域） | 差異 | 作用範圍比對 |
| S9 | 反例 (c)：函式內 `if TYPE_CHECKING: import json` | 差異 | 「函式內 TYPE_CHECKING 算差異」＋作用範圍比對 |
| S10 | 反例 (d)：無 PEP 563 的檔，類別欄位標註改成不存在的名字 | 差異 | 類別欄位規則的 PEP 563 條件 |
| S11 | 反例 (e)：pydantic 模型欄位 `seed: int` → `seed: str` | 差異 | 類別欄位規則的 pydantic 條件（作用範圍比對抓不到這組） |
| S12 | 反例 (f)：刪掉仍在執行時用到的 `from typing import NamedTuple` | 差異 | 「typing 匯入只准新增」 |
| S13 | 反例 (g)：改名只改一半（`e=[1,2]; y=e` → `hf=[1,2]; y=e`） | 差異 | 不支援改名＋作用範圍比對 |
| S14 | 增刪欄位、改成 `ClassVar[...]`；無 PEP 563 時改參數標註；FastAPI 端點參數標註改變 | 差異（各一組） | 對應規則 |

設計期已在 `rtv\` 實測反例 (a)～(g) 共 7 組：初稿工具全部判「相同」、實際執行全部出錯（UnboundLocalError、NameError、pydantic ValidationError）；`v2_check.py` 的作用範圍比對抓到 (a)(b)(c)(d)(f)(g)，抓不到 (e)（所以需要 S11 的類別欄位規則）。

### 6.3 與既有測試不重複（`git grep` 結果）

- `git grep -n "build_docs_index\|devlog/README" HEAD -- tests` → 只有 `tests/test_timeline_layers.py:89`（只確認工具檔存在、內容不寫舊畫面入口），**沒有測工具行為**。新工具與新測試檔不可含 `:8050`／`frontend/app.py` 字樣（該測試會掃 `tools/*.py`）。
- `git grep -n "chdir\|data_dir" HEAD -- tests/test_api.py` → 無；既有 TEP 測試（`test_api.py:46–113`）在有資料時照跑，**沿用**，本批不改它們。
- `git grep -l "import ast\|ast.parse" HEAD -- tests` → 6 個檔都是「某模組不得 import 某模組」之類的隔離檢查，沒有型別修正等價比對（工具也不放進 tests/）。
- P3-9-2 不寫行為測試（行為不變）；以全套測試**沿用既有**作回歸，並以工具自我檢查＋比對作證明。
- P3-9-1 的刪死碼不寫新測試；**沿用** `tests/test_line_page_l1.py`（`scr-results` 不再掛上）、`tests/test_fleet.py`（app layout 可組建）、`tests/test_navigation_ui.py`（導覽）。
- `testpaths` 不寫單元測試（設定檔；以驗收步驟 C1 實跑確認）。

---

## 7. 成本（Rule 6）

| 項目 | 量測方法 | 結果 |
|---|---|---|
| 線上路徑 | `python -m timeit "cast('dict', r)"` vs `"r"` | 每次 cast 多約 **31 奈秒**（38.2 vs 7.0 ns）。線上路徑每段評分只經過少數幾次（例如 `runner.poll_once` 每窗 1 次、`alarms.build_alarm_event` 每件告警 2 次），整段評分約 1.4 秒（P3-7 引用的實測）→ 可忽略。行尾註解沒有執行成本 |
| 其他執行行為 | 比對工具＋作用範圍比對 | 不變（§3.2 範圍內） |
| mypy 一次 | 本機、空快取 | 約 4.6 秒（`823e9dc`，修前修後相近） |
| `type_only_check` | 初稿原型（只有語法樹比對）掃 281 個 .py | 約 5.4 秒（含 Python 啟動）；加上作用範圍比對與自我檢查後 NOT VERIFIED（預期同一量級） |
| 載入檢查 | `v2_loadcheck.py`，88 個模組名＋5 個工具檔 | 約 2.4～2.5 秒 |
| 全套測試 | `71f296e` commit 內文 | 1754 passed；約 28 分鐘（batch_protocol 既有數字，未重量） |
| `run_benchmark` 前後比對 | — | 只在 Q1 選 (a) 時需要；**NOT VERIFIED**（實作時在 repo 跑並記錄耗時） |
| 檔案大小 | 原型 | 程式 +103／−86 行（型別，Q1 (d)）；P3-9-1 約 −60 行；`docs/index.html` 一次性變動大小視當時累積的過期內容而定 |

---

## 8. 風險與禁止事項

### 8.1 風險

| 風險 | 對策 |
|---|---|
| cast 把「目前保證不是 None」寫死；日後流程改了，mypy 不再提醒 | 每個 cast 旁寫出保證來自哪一行或哪些呼叫端（附錄 A）；cast 只用在附錄 A 列的 15 處；日後改到那些保證的人看得到註解 |
| `Any` 讓 9 個擬合後欄位不被檢查 | 與現況相同（原本的 `object` 也沒有提供檢查）；註解寫出真正類別 |
| 關卡變 0 之後，後續各批（含 Codex 做的 P1 剩餘與 P2 的 22 批）用 Any／cast／ignore 硬過關 | batch_protocol §4 的三條防誤用規則＋複審者 grep 逐條檢查（§3.4 第 2 點） |
| numpy／mypy 換版本讓錯誤數變動 | batch_protocol §4 記版本；換版時另開一批，不在功能批順手改 |
| 實作時程式已比 `823e9dc` 新 | 以「檔案＋訊息」對照附錄 A；出現附錄 A 沒有的新錯誤 → 違反「不得淨新增」，停下回報 |
| 規格引用的行號移動 | `specs/README.md` 明寫 P3-9 的改動不算不相容、以函式名對照（§3.4 第 5 點） |
| 比對工具本身有漏洞，讓偷改過關 | 作用範圍比對＋類別欄位規則＋typing 匯入規則；`--selftest` 每次使用前跑；複審者在自己的複本做一次偷改確認工具會紅；§3.2 列已知限制 |
| 保護檔被修改 | §9 Q1 交使用者決定；建議 (d)：拿掉註解後逐字相同 |
| 刪死碼時誤刪仍在用的東西 | 刪除前 `git grep` 只剩定義；刪除前後 layout id／型別集合相同 |
| 登錄檔沒有檔案鎖（P3-1 轉來） | 本項不做；建議 P3-1 承接（§2.2），避免兩份設計互指而沒人做 |

### 8.2 禁止事項

- 型別批（P3-9-2）不得改任何執行邏輯；`type_only_check` 有任何「差異」就不得 commit；不得改名。
- 不得用整檔 `# type: ignore`、`ignore_errors`、改 mypy 旗標讓數字變好看（Q1 選 (b) 時的設定除外，且要寫明）。
- 不得在 P3-9 順手改 P1「清理」批的項目。
- 不得刪 `notify.py`、`batch_avm/lifecycle.py`、`demo.replay_preview`。
- 不得動使用者資料（`data/workspace/`、`data/models/`、`%TEMP%\health_index_demo_models`、`C:\Users\Asus\.health_index\`）；任何會載入 `frontend.demo_app` 的腳本（含載入檢查）先設暫存 `HEALTH_INDEX_*` 並 assert；不建立指向 repo `data/` 的連結；伺服器用指定 port、只停自己的 PID。
- 跳過任何一步就不得標 `[verified]`（Rule 12）。

---

## 9. 需要使用者決定的事（依重要性）

（裁決後請主代理同步記到 `decisions_log.md` 與 `docs/design/user_choices.md`，見交接 README §0.3 第 7 點）

### Q1（最重要）偵測器核心檔裡的 12 個型別錯誤怎麼處理？

**背景**：專案規則說「偵測器的數學檔（`detectors/`、`health.py`）和成績判定檔（`validation/benchmark.py`）不要動」。這 5 個檔裡有 12 個型別錯誤，都已逐一確認**不是 bug**（是型別檢查工具看不懂的寫法）。不處理的話，型別檢查永遠不會全過，存檔永遠不能標「已驗證」。

| 選項 | 好處 | 代價 |
|---|---|---|
| **(d) 只在那 12 行行尾加說明註解，程式本身一個字都不動（建議）** | 最接近「不動」：拿掉註解後檔案逐字相同、連行號都一樣，用最簡單的比對就能證明，不需要比對工具、也不需要重跑成績判定比對；這 5 個檔以後新寫錯的型別仍抓得到 | 這 12 行的型別檢查關掉（每行註明原因）；檔案字面上多了 12 段註解 |
| (a) 修，加「給檢查工具看的型別說明」與少數型別轉換說明 | 這 12 處也恢復型別檢查 | 程式碼字面約 14 行改動（會進程式結構，不只是註解）；要用比對工具證明，並把成績判定的輸出修改前後逐位元比對（耗時未量） |
| (b) 把這 5 個檔排除在型別檢查外 | 不動這 5 個檔 | 以後這 5 個檔新寫錯的型別抓不到（這 5 檔依規定很少改、每次改都要你決定，所以實際影響小）；要改型別檢查的設定檔 |
| (c) 不修也不排除 | 不動任何東西 | 型別檢查永遠剩 12 個錯，存檔永遠不能標「已驗證」，P3-9 的主要目標達不到 |

**為什麼建議 (d)**：12 個都不是 bug，修它們沒有實質好處；(d) 讓計算程式「拿掉註解後一模一樣」，最容易驗、最守得住「偵測器不要動」的原意，同時保留以後的檢查能力。兩位獨立紅隊都傾向 (d)。

### Q2 型別修正（P3-9-2）什麼時候做？

**背景**：原型已經做好，約一個批次的工作量。先講清楚早做能得到什麼：「新寫的程式型別寫錯會被擋下」**現在就做得到**（每批都檢查「不得新增」）；早做真正多得到的只有兩件——存檔能標「已驗證」，以及出問題時有一個正式的「最後一次全綠」版本可以退回。下面的批數不含現在進行中的 UI-L3（它不論選哪個都不能標）。

| 選項 | 好處 | 代價 |
|---|---|---|
| (a) 現在進行中的 UI-L3 存檔後，下一批就做 | P1 剩下 11 批與 P2 的 22 批都能標「已驗證」 | 畫面上看得到的 UI-L4 之後各批延後一批；型別修正會動到 3 份已寫好的 P1 規格（17a、P1-6 B、UI-G4）引用的檔案——只加型別說明、已在規格說明檔寫明「不算不相容」，但仍可能讓接手者多確認一次 |
| **(b) P1 全部做完、P2 開始前（建議）** | 不打斷 P1 的畫面工作、不動已寫好的 P1 規格；P2 的 22 批（會改計算的那些）都能標「已驗證」、有正式回退點；P2 的規格還沒寫，之後直接對著修好的程式寫 | P1 剩下 11 批照舊只能寫「未驗證」——這只是標記：每批照樣要全套測試全綠、型別不得新增，品質關卡不變 |
| (c) 照原路線圖：P2 做完後、P3-10 之前 | 不插隊 | 33 批（P1 的 11＋P2 的 22）都不能標「已驗證」；P2 改計算的期間沒有正式回退點 |

**為什麼建議 (b)**：早做的實際好處只有「標記」與「回退點」，而回退點在 P2（會改判斷計算）時最有價值；P1 剩下的大多是畫面批，現在插隊的代價（延後畫面、動到已寫好的規格）比好處大。初稿建議 (a)，是把「新程式型別寫錯會被擋」誤當成早做才有的好處，本次更正（§13）。

**附註：P3-9-1（小修與舊程式清理）不受這題影響**，建議排在 P1 的 UI-G5a 之前（理由見 §4.1）；代價是 P1 中途多一個小批。你若不希望 P1 中途插入，可改排在 P1 全部完成後，代價是要在 UI-G5a／G5b 的範圍說明裡多寫一行「舊程式不列入盤點」。

### Q3 專案規則裡的「health check」指什麼？

**背景**：專案規則寫「單元測試、型別、health check 全過才能標『已驗證』」，但沒有定義 health check。它決定以後每個「已驗證」代表什麼。（這裡的 health check 是開發流程的一步，和 8000 埠的 `/health` 網址、產品名 Health Index 都無關，文件裡改稱「載入檢查」以免混淆。）

| 選項 | 好處 | 代價 |
|---|---|---|
| **(a) 所有程式模組都載入得了，工具檔都能編譯（建議）** | 約 2.5 秒；涵蓋全部 88 個模組，任何一個檔「一載入就出錯」都會現形 | 不會真的開網頁；畫面操作與計算對不對，靠全套測試（成績判定的三條成功判準已在全套測試裡） |
| (b) 只載入三個入口（網頁、示範 API、自動監控） | 約 2 秒（紅隊實測 2.13 秒） | 實測有 13 個模組沒被載到，其中幾個正是會改的檔 |
| (c) 真的啟動 8051 網頁與 8000 示範 API，打開首頁與 `/health` | 最接近現場 | 每批多約 1～2 分鐘（估計，未量測），要選 port、只停自己的程式，容易和你電腦上其他服務衝突；畫面行為已由全套測試與複審者的實際操作涵蓋 |

**為什麼建議 (a)**：最便宜、涵蓋最完整、不碰你電腦上的其他服務；devlog 2026-06-10 的歷史用法（「py_compile / import health check」）也是這個意思。

---

## 10. 不確定處（NOT VERIFIED 與查證方法）

| 項目 | 狀態 | 查證方法 |
|---|---|---|
| v2 原型在 `823e9dc` 複本做；之後的 commit 可能改到同一批檔案 | NOT VERIFIED（對未來程式） | 實作時重跑 mypy，以附錄 A 的「檔案＋訊息」對照；用 `v2_build.py` 的同樣規則重做 |
| 原型只跑了 19 個相關測試檔，沒跑全套 | NOT VERIFIED | 實作批 commit 前照 batch_protocol 跑一次全套 |
| 正式版 `type_only_check.py`（語法樹＋作用範圍＋類別欄位＋typing 匯入規則＋`--selftest`）尚未寫成一支 | 原型分散在 `ast_same.py`（語法樹）與 `v2_check.py`（只差註解、作用範圍）；反例 7 組已實測 | P3-9-2 實作；`--selftest` 的 S1～S14 全過才可使用 |
| `run_benchmark` 前後逐位元相同 | 只在 Q1 選 (a) 時需要；NOT VERIFIED | 實作時在 repo 跑（讀資料唯讀），比對 JSON 輸出 |
| numpy 型別推論結果依 numpy 2.2.6＋mypy 2.3.1；別台電腦 | 本機已驗證；別台 NOT VERIFIED | batch_protocol §4 記版本；別台先確認版本 |
| CLAUDE.md 的「health check」＝載入檢查 | 待 §9 Q3 | 依使用者裁決寫進 batch_protocol §4a |
| 4 個「邊界輸入才會壞」目前碰不到 | 已讀程式確認呼叫端；pytest 9.1.1 的 JUnit 根元素已實測 | 若日後呼叫方式改變，另案改成清楚的錯誤訊息（要先寫測試） |
| `demo.py:1369` 精確型別 `tuple[AcceptanceReport, ModelBundle]` | NOT VERIFIED（原型用 `tuple[Any, Any]`） | 實作時 mypy 確認；不過就退回 `tuple[Any, Any]` |
| Dash MCP 開啟時會讀 callback 標註 | 已確認 Dash 4.4.1 有此程式、預設關閉；本專案未開啟 | 若日後開啟，另行檢查所有 callback 標註 |
| 刪舊頁首後 layout 完全相同 | 已確認沒有 callback 依賴其中的 id（`823e9dc` 重查）；layout 集合比對 NOT VERIFIED | P3-9-1 驗收步驟 D2 |
| `import` 時建立資料庫的副作用：改成延遲建立是否會觸發 P0 存放安全的誤報 | NOT VERIFIED（本設計決定不做） | P3-8 若要處理，需在暫存資料夾重跑 `tests/test_storage_*` 的全部情境與 `verify` 指令 |
| 登錄檔檔案鎖由誰承接 | 本設計建議 P3-1；P3-1 設計目前寫「記在 P3-9」 | 主代理同步兩份設計（§2.2） |

---

## 11. 文獻

本項為程式衛生，不涉及偵測方法。`docs/literature_crossref.md` 中查無 mypy、靜態型別、死碼相關條目：**NOT FOUND**。

§3.2 的語意依據是 Python 語言規格（PEP 526 區域變數標註不求值、但會讓名字成為區域變數；PEP 563 延後求值；`typing.cast` 回傳原值）與第三方套件原始碼（Dash 4.4.1、pydantic 2.13.5），**不屬文獻主檔範圍**；本設計不把它們當文獻引用，而是在 Python 3.10.11 上逐條實測（§3.2、§6.2）。

---

## 附錄 A：116 個錯誤逐檔修法（行號以 `b56e010` 為準；`823e9dc` 只有 `demo_app.py` 迴圈 2 行後移 5 行；實作時以「檔案＋訊息」對照；★＝保護檔）

| 檔案:行 | 類 | 修法（v2 原型已驗證，除另註） | 保證來源／備註 |
|---|---|---|---|
| `frontend/candidate_workspace.py:16` | A | 行尾 `# type: ignore[no-redef]  # …` | 沿用 `demo_app.py:50` 格式 |
| `frontend/batch_wizard.py:26` | A | 同上 | |
| `frontend/batch_analysis.py:24,25` | A | 同上 | |
| `frontend/data_workspace.py:29,30,31` | A | 同上 | |
| `frontend/batch_onboarding.py:12,13,14` | A | 同上 | |
| `frontend/demo_app.py:44,45,46,47,48,49` | A | 同上 | 不增行 |
| `src/health_index/preprocess/segment.py:34,78,115` | B | `: np.ndarray` | |
| ★`src/health_index/detectors/conformal_cv.py:76,79,80` | B | Q1 (d)：行尾 `# type: ignore[var-annotated]  # numpy 型別描述推不出 dtype（第三方 stub）`；Q1 (a)：`: np.ndarray`（初稿已驗證） | |
| `src/health_index/batch_avm/selection.py:28` | B | `: np.ndarray` | |
| `src/health_index/adapters/steel.py:141` | B | `: np.ndarray` | |
| `src/health_index/adapters/ccpp.py:142,150` | B | `: np.ndarray` | |
| ★`src/health_index/detectors/dqi_x.py:64,66` | B | Q1 (d)：`# type: ignore[var-annotated]  # …`；(a)：`: np.ndarray` | |
| `src/health_index/validation/cv_harness.py:63,69,78` | B | `: np.ndarray` | |
| `src/health_index/adapters/dataframe.py:88,186` | B | `: np.ndarray` | 同檔 `:107,122,194` 在未標型別的函式內，不改 |
| ★`src/health_index/health.py:296,297` | B | Q1 (d)：`# type: ignore[var-annotated]  # …`；(a)：`: np.ndarray` | |
| `src/health_index/deploy/demo.py:142` | B | `: np.ndarray` | |
| ★`src/health_index/detectors/drift.py:209` | B | Q1 (d)：`:209` 行尾 `# type: ignore[index]  # np.quantile 傳入陣列時回傳陣列；stub 判成純量`；(a)：`:208` 改 `edges = cast("np.ndarray", np.quantile(...))` | (a) 加標註不行（純量指定給陣列） |
| `src/health_index/batch_avm/mapping.py:163–174,206–210`（16） | C | `:44–51` 八個欄位 `object` → `Any`（加 `from typing import Any`） | dataclass 欄位名、預設值不變；檔案有 PEP 563、無 pydantic |
| `src/health_index/deploy/bundle.py:94,143,157` | C | `:66` `y_health: Any = None`、`:116` 參數 `y_health: Any = None` | 註解真正類別 `YHealthIndex \| None` |
| `src/health_index/deploy/demo.py:674,677,690,691,904,907,911,912,913,921`（10） | C | 隨 `bundle.y_health: Any` 一起消失，本檔不改 | |
| ★`src/health_index/detectors/conformal_cv.py:84,91` | C | Q1 (d)：`# type: ignore[attr-defined]  # make_estimator 標 Callable[[], object]；實際回傳 sklearn 估計器`；(a)：`:52` `make_estimator: Callable[[], Any]` | |
| `src/health_index/validation/cv_harness.py:85,193` | C | `cast("Any", make_estimator()).fit(...)`、`cast("Any", candidates[sel]()).fit(...)` | `Factory` 別名不改（§3.1） |
| `src/health_index/batch_avm/homogeneity.py:84`（2） | C | `:54` `per_cell: list[dict[str, Any]] = ...` | |
| `src/health_index/notify.py:66,67` | D | `cast("dict", g3).get(...)`（兩處，不新增變數） | `fired` 含 G3 ⇔ `g3 and g3.get("alarm")`（`:52`） |
| ★`src/health_index/detectors/conformal_cv.py:123` | D | Q1 (d)：`# type: ignore[index]  # 上方 if not self.available: raise 保證 cv_resid_ 不是 None`；(a)：`R = cast("np.ndarray", self.cv_resid_)[:, None]` | `:114` `if not self.available: raise`；`available` 檢查 `cv_resid_ is not None`（`:98`） |
| `src/health_index/batch_avm/whiten.py:100` | D（邊界） | `cast("tuple[float, int, np.ndarray]", best)` | `max_order ≥ 1` 時迴圈至少一次；唯一呼叫端 `residual.py:61` 用預設 3；`max_order < 1` 時修前修後都是同一個 TypeError |
| `src/health_index/adapters/tep.py:185` | D（邊界） | `cast("np.ndarray", ref)` | `_PLAN`（`:71–77`）第一段是 golden |
| `src/health_index/adapters/steel.py:149` | D | `cast("np.ndarray", drift_mask)[d0:n] = True` | `:148` 剛指定為陣列 |
| `src/health_index/deploy/runner.py:164,170,171,172,176,178,179`（7） | D | `:164` 前一行加 `r = cast("dict", r)` | `reason` 為空 ⇔ `hi.score` 成功（`:147–157`）；r 原本就是該函式的區域變數（`:146`），作用範圍比對確認不變 |
| `src/health_index/deploy/alarms.py:114,117` | D（`:117` 屬邊界） | `cast("bool", score.raw_alarm)`、`round(cast("float", score.health_index), 4)`；**註解改寫成**：「呼叫端不傳 not_applicable／unavailable 窗：unavailable 在 `:96` 提早返回；`monitor.py:1095` 先排除 not_applicable 且只在 raw_alarm 時呼叫；`demo.incident_detail` 不傳 segments；`monitor._workspace_detail` 有 try 退回」 | 初稿寫「其餘窗由 `runner.py:166–181` 填 bool／float」不完整（漏了 `runner.py:137–138` 的 not_applicable 窗），紅隊指出 |
| `src/health_index/deploy/acceptance.py:635` | D | `cast("pd.Index", ysrc._clock).searchsorted(...)`；`TYPE_CHECKING` 匯入 pandas | `sources.py:69–81`：有 Y 時間才設 `_available`，且無 `_clock` 會先拋錯。初稿誤寫 `pd.DatetimeIndex` |
| `src/health_index/deploy/demo.py:623` | D | `cast("tuple[float, float]", bundle.y_reference)` | `:622` 已檢查不是 None |
| `src/health_index/deploy/demo.py:1388,1389` | D | `rows = cast("list[int]", bundle.training_rows)` | `acceptance_from_dataset` 設定（`acceptance.py:652`） |
| ★`src/health_index/validation/benchmark.py:152` | D | Q1 (d)：`# type: ignore[operator]  # ch 為 None ⇔ clean_seg 為 None，此處已先判斷`；(a)：`cast("float", ch)` | `ch` 為 None ⇔ `clean_seg` 為 None（`:114`；`Segment` 是一般 dataclass，非 None 必為真值） |
| `tools/verify_optional_data.py:295` | D（邊界） | `cast("ET.Element", suite)` | pytest 9.1.1 的 JUnit 根是 `<testsuites>`（實測） |
| `src/health_index/deploy/demo.py:1012,1016` | E | `:1003` `rec: dict[str, Any] = {...}` | |
| `src/health_index/deploy/demo.py:1369` | E | `cast("tuple[AcceptanceReport, ModelBundle]", acceptance_from_dataset(..., return_bundle=True))`；`TYPE_CHECKING` 匯入兩個類別 | 原型用 `tuple[Any, Any]`；精確版 NOT VERIFIED（實作時 mypy 確認） |
| `src/health_index/deploy/demo.py:1392`（2） | E | `:1388` `m: dict[str, Any] = {...}` | |
| `src/health_index/api/server.py:99,101` | E | `:90` 前加 `gt: tep.TEPGroundTruth \| syn.SyntheticGroundTruth` | 區域宣告；gt 原本在各分支都有指定，作用範圍不變；FastAPI 簽名不動 |
| `src/health_index/adapters/steel.py:154` | E | `:150` `segment_bounds: tuple[tuple[int, int, int, str], ...] = ...` | 與 `SteelGroundTruth.segment_bounds`（`:49`）一致 |
| `src/health_index/adapters/ccpp.py:157` | E | `:152` 同上 | `:54` |
| `src/health_index/preprocess/features.py:118,119` | E | **不改名**：`:118` 行尾 `# type: ignore[assignment]  # 與 trim 分支的 e（int）同名；兩分支各自 return，不會混用`；`:119` `# type: ignore[attr-defined]  # 同上：此分支的 e 是陣列`（原註解接在後面） | 初稿改名 `hf_energy`，紅隊指出漏改風險，取消 |
| `src/health_index/deploy/sources.py:274` | E（標註寫錯） | `if TYPE_CHECKING: from ..adapters.base import GroundTruth`（模組最外層）；回傳標註去引號、去 `noqa` | `registry.build` 回傳 `tuple[ProcessDataset, GroundTruth]`（`registry.py:179`） |
| `frontend/batch_onboarding.py:16` | E | `_PROPOSALS: dict = {}` | |
| `frontend/batch_wizard.py:172` | E | 行尾 `# type: ignore[call-arg]  # mypy 把 *Any 視為佔滿位置參數（誤判）` | `c['spans'][i]` 為 (s, e)（`:150`、`:211` 同樣解包） |
| `frontend/demo_app.py:3119,3121`（`823e9dc`：3124、3126） | E | **不改名**：兩個 `for s, e in ...:` 行尾 `# type: ignore[misc]  # 與上方 except ... as e 同名；except 結束時 e 已被刪除，這裡重新指定不影響` | 與上方 `except ... as e` 同名 |
| `tools/verify_optional_data.py:243` | E | **不改名**：行尾 `# type: ignore[assignment]  # source 在上方 copyfileobj 迴圈已是另一種檔案物件；兩處各自在 with 內用完` | `:227` 已用 `source` 當另一型別 |
| `tools/verify_optional_data.py:335` | E | `:330` `dependencies: dict[str, str \| None] = {}` | |
| `tools/verify_optional_data.py:389,391,393,394` | E | `:34` `SOURCES: dict[str, dict[str, Any]] = {` | |
| `tools/verify_optional_data.py:395` | E | `:387` `report: dict[str, Any] = {...}` | |

合計：A 16、B 21、C 35、D 21、E 23＝116；保護檔（★）12。

## 附錄 B：設計期量測指令（可重現）

```
# 1) HEAD 複本與 mypy（暫存區）
git archive HEAD src frontend tools pyproject.toml | tar -x -C <暫存>/v2/head   # 823e9dc
cd <暫存>/v2/proto && PYTHONPATH=D:/奇美/PIMS資料分析/data/engineering_review/typecheck-runtime \
  D:/奇美/PIMS資料分析/.venv/Scripts/python.exe -m mypy --cache-dir <暫存>/v2/mypycache \
  --ignore-missing-imports --follow-imports=skip src/health_index frontend tools   # 修前 116 errors / 31 files

# 2) v2 試修（一般檔取初稿原型、改名改 ignore、notify 直接 cast、保護檔只加行尾 ignore）與重跑
python -I v2_build.py <暫存>/P3-9 && (同上 mypy) > v2/mypy_proto.txt   # Success: no issues found in 93 source files

# 3) 只差註解＋作用範圍比對；語法樹比對（不加 alias）
python -I v2_check.py head proto <31 個改動檔>   # 11 個 comment_only=True；31 個 binding_changes=0
python -I ast_same.py head proto                  # 93 equivalent, 0 different

# 4) 反例（rtv\old、rtv\new 各 7 組 a～g）
python -I ast_same.py old new <x>.py   # 初稿工具：全部 1 equivalent
python -I old/<x>.py; python -I new/<x>.py   # 新版全部執行失敗
python -I v2_check.py old new a.py b.py c.py d.py e.py f.py g.py   # a b c d f g 有 binding_changes；e 沒有

# 5) 載入檢查（HEALTH_INDEX_* 指向 v2\lc；未設時拒絕執行）
python -I v2_loadcheck.py head <暫存>/v2/lc ; python -I v2_loadcheck.py proto <暫存>/v2/lc
# 各 86 modules + 2 packages、5 tools、0 failures、約 2.4～2.5 秒

# 6) 相關測試（head、proto 各一次；data/tep 為唯讀副本；PYTHONPATH 與 -o pythonpath 都指向複本；探針確認載入的是複本）
pytest -p no:cacheprovider -q <19 個測試檔> tests/test_zz_probe.py
```

---

## 12. 紅隊意見處理表

來源：「技術」＝技術正確與相容（audit-the-audit）紅隊；「現場」＝現場落地與簡單性紅隊。事實主張都先對照 HEAD 程式查證（結果寫在處理欄）。

| 來源 | 意見 | 處理 |
|---|---|---|
| 技術 must 1 | 比對工具有漏洞：(a) 函式內 `X: int` 讓全域變區域；(b) `R = cast("dict", R)`；(c) 函式內 `if TYPE_CHECKING: import`；(d) 無 PEP 563 的類別欄位標註；(e) pydantic 類別欄位；(f) 刪掉仍在用的 typing 匯入——工具都判相同、實際執行失敗；另「沒人呼叫 get_type_hints」只查了自家程式 | **採納**。自行在 `rtv\` 重現 (a)～(f)＋改名漏改 (g)：初稿工具全部判相同、執行全部出錯。§3.2 改寫：加作用範圍比對（抓 a b c d f g）、類別欄位只在 PEP 563＋無 pydantic／fastapi 時抹、typing 匯入只准新增、函式內 TYPE_CHECKING 與 bare 標註列為禁止；`--selftest` 收進全部反例（§6.2 S7～S13）；「證明一字不變」改為「在規則範圍內證明」並列已知限制；查證 Dash 4.4.1 `callback_adapter.py:359` 確有 `get_type_hints`、`dash.py:612` 預設關閉，寫進限制 |
| 技術 must 2 | `--alias` 無法偵測只改一半的改名；3 處改名建議改用逐行 ignore | **採納**。3 處改名全部改成逐行 `# type: ignore[代碼]  # 原因`（共 5 行），拿掉 alias 功能、刪 T9-6；v2 原型這 3 檔拿掉註解後與 HEAD 逐字相同，mypy 0 錯 |
| 技術 must 3 | 基準過時：UI-L2 已 commit、HEAD 是 `823e9dc`、UI-L3 進行中；Q2(a) 的時間點已過；行號位移 | **採納**。查證屬實（另：HEAD 之後又到 `43d4c8f`，只改文件）。表頭改 `823e9dc`；在 `823e9dc` 重做 v2 原型；附錄 A 註明行號以 `b56e010` 為準、以檔案＋訊息對照；§4.2 改成「當時進行中的 P1 批」；Q2 重寫（批數 11＋22） |
| 技術 must 4 | P3-1 把「AssetStore／registry 沒有檔案鎖」交給 P3-9，P3-9 全文沒提 | **採納**，§2.2 加一列、§4.4、§8.1、§10 同步：不在 P3-9 做，建議 P3-1 承接，請主代理同步 P3-1 文字。**更正紅隊一處事實**：自動監控目前只讀 registry（`monitor.py:450`、`:1666`），同時寫入的是網頁行程內的多個操作（Flask 多執行緒）與 P3-1 新增的寫入；結論（需要鎖）不變。承接者選 P3-1 而非紅隊建議的 P3-8：P3-8 要等現場資訊，會拖延；P3-1 新增寫入，鎖要一起設計 |
| 技術 should 1 | health check 只載 3 個入口，13 個模組沒載到（含會改的檔）；沒 assert 環境變數；應在 §9 加題確認定義 | **採納**。自行比對紅隊的清單確認 13 個；載入檢查改成全部模組＋編譯工具檔、環境變數不在暫存就拒絕（`v2_loadcheck.py` 實測 2.4～2.5 秒、拒絕路徑結束碼 1）；§9 加 Q3；註明 DoD 由 `tests/test_benchmark.py` 涵蓋 |
| 技術 should 2 | Q1 少了「只加逐行 ignore」選項 | **採納並改為建議**（兩位紅隊一致）。v2 原型實測：5 個保護檔拿掉註解逐字相同、語法樹含行號相同，mypy 0 錯 |
| 技術 should 3 | `_TEP_DIR` 少了 monitor 的 `src/health_index` 檢查與退路；T9-10 期望值不可讀 server 常數 | **採納**。§3.7 改成每次呼叫計算、照抄 monitor 的條件、不成立退回 `tep.DEFAULT_DIR`；T9-10 期望值由測試檔位置算，並加第 (2) 種情境鎖住退路 |
| 技術 should 4 | P3-9-d 排在清理之後，但 G5a／G5b 會先盤點字串，死碼字串會被白改 | **採納「提前到 G5a 之前」**（與現場紅隊建議衝突，擇一理由見 §4.1）；舊頁首確有「製程健康監控」等字（`823e9dc` 第 140–141 行附近） |
| 技術 should 5 | `alarms.py:114,117` 保證來源寫錯：`not_applicable` 窗 health_index 是 None、不會提早返回 | **採納**。查證屬實（`runner.py:137–138`、`monitor.py:1095`、`demo.incident_detail` 不傳 segments、`_workspace_detail` 的 `try`）。附錄 A 的註解改寫成呼叫端保證；§1.2 邊界輸入 3 → 4 |
| 技術 nit 1 | `acceptance.py:635` 寫 `pd.DatetimeIndex` 並標已驗證，但原型是 `pd.Index` | **採納**。查證原型 diff 第 224 行確為 `pd.Index`，附錄 A 改回 |
| 技術 nit 2 | `mypy_compare.py` 不會列出是哪幾個錯誤 | **採納**。查證屬實；§3.4 改成基線歸零後只看 mypy `Success`，`mypy_compare` 退出流程、留作歷史 |
| 技術 nit 3 | T9-9 用修改時間判斷「沒重寫」可能測不出 | **採納**。改用 `os.utime` 先設成舊值再比 |
| 技術 nit 4 | `docs/index.html` +238 bytes 寫死；HEAD 索引本身已過期；devlog 頁尾「由工具產生」易誤會 | **採納**。不寫死數字（另查：`43d4c8f` 時只剩 devlog README 過期，再次說明數字會變）；devlog 分類頁尾改字（§3.6） |
| 技術 nit 5 | 路線圖 P3-9 列仍寫「讀每日紀錄的彙總標題」 | **採納**，§3.6 請主代理在 `post_p2_plan.md` 註明（本設計只能改自己的檔） |
| 技術 nit 6 | 「11 檔前後相同」中 19 個案例因缺 TEP 兩邊都沒跑到，沒有證明力 | **採納並補做**：v2 在 HEAD 複本與試修複本放 TEP 唯讀副本，重跑 19 個相關測試檔（§3.2 第 3 層） |
| 技術 nit 7 | 已知偶發失敗單獨重跑通過能不能標 `[verified]` 沒寫死 | **採納**，§3.4 第 1.1 點寫死「可以，須在 commit 內文註明」，理由：與 batch_protocol §3 一致 |
| 現場 must 1 | Q2 前提過時、批數算錯（L3 之後剩 11 批；(c) 不是 32） | **採納**。查證 README §2.2：UI-L3 🟨，之後 11 批，P2 22 批；Q2 全部重寫 |
| 現場 should 1 | 早做的好處寫過頭（mypy_compare 已擋新錯誤）；(a) 的代價漏寫；建議重新評估改推 (b) | **採納，建議改為 (b)**。查證 `mypy_compare.py` 以檔案＋訊息計數，新錯誤必使淨新增 > 0。Q2 背景與 §0 照實改寫；(a) 列出延後畫面批與動到已寫好規格兩個代價 |
| 現場 should 2 | Q1 代價寫得不對稱；少了 (d) | **採納**。(b) 的代價改照實（12 個都不是 bug、這 5 檔很少改）；(a) 補上 benchmark 比對與耗時未知；加 (d) 並建議 |
| 現場 should 3 | 比對工具放 `tools/`＋6 條 pytest 過度設計；依慣例放 `docs/handoff/tools/`、一次性、不寫 pytest；Q1 (d) 時甚至可不要工具 | **部分採納**（與技術 must 1 要求「補強並把反例列為變異目標」衝突，擇一）：工具移到 `docs/handoff/tools/`、一次性、不寫 pytest、batch_protocol §5 只寫「需要時可用」；**但保留並補強**，反例改放在工具內建 `--selftest`。不採「整個不要工具、改人工讀 diff」：作用範圍改變這類問題（反例 a、b、c）讀 diff 很難看出，而原型已有、成本低 |
| 現場 should 4 | 批次切太細；清理批看不到「不得順手刪」的限制；D4 截圖過度 | **採納**：5 批合成 2 批（§5）；P3-9-1 排在清理之前，限制自然不需要；D4 取消。不採「把死碼併入 P1 清理批」（理由見 §4.1，與技術 should 4 擇一） |
| 現場 should 5 | 關卡變 0 後各批可能亂加 Any／cast／ignore 過關，應寫成之後各批都遵守的規則 | **採納**，batch_protocol §4 加三條（§3.4 第 2 點）；§8.1 加風險列 |
| 現場 should 6 | specs/README 那一行沒處理規則 2、3，Codex 會停下來問 | **採納**，照紅隊建議的內容寫成原文（§3.4 第 5 點），並涵蓋 P3-9-1 |
| 現場 nit 1 | §0 第 2 點塞滿工程數字；工作量說法自相矛盾；缺一句「現場看不到差別」 | **採納**，§0 重寫 |
| 現場 nit 2 | 「health check／健康檢查」與 :8000 `/health`、產品名撞名 | **採納**，改稱「載入檢查（CLAUDE.md 所稱 health check）」並說明無關；查證 `deploy_guide.md:472` 與 `server.py` 說明確有「健康檢查」 |
| 現場 nit 3 | 基線歸零後 §4 不該兩道指令做同一件事 | **採納**（同技術 nit 2） |

## 13. 我漏的／我審錯的（對帳）

**我漏的**

1. 比對工具的作用範圍問題（PEP 526 的 bare 標註、`x = cast(.., x)`、函式內 TYPE_CHECKING 匯入）、無 PEP 563 時的類別欄位、pydantic 類別欄位、刪 typing 匯入——初稿全部沒想到；且「沒人讀標註」只查了自家程式，漏了 dataclasses／pydantic／Dash MCP。
2. 改名對應（`--alias`）無法偵測「只改一半」。
3. 設計寫完時 HEAD 已前進（UI-L2 commit），基準、Q2 的時間點、批數都過時。
4. P3-1 交過來的登錄檔檔案鎖，兩份設計平行撰寫，P3-9 漏接。
5. 死碼字串會進 G5a／G5b 的字串盤點（排序問題）。
6. 關卡歸零後的防誤用規則（Any／cast／ignore）沒有寫成之後各批的規則。
7. specs/README 的提醒沒處理「規則 2、3 停下來問」。
8. Q1 少了最接近「不動」的選項 (d)。

**我審錯的**

1. 規則表把「函式內只有 `x: T` 可刪」當成無害（實際會改變作用範圍）。
2. 「三個入口涵蓋各模組，載入時的錯誤會現形」——實測 13 個模組沒載到。
3. Q2 把「新程式型別寫錯會被擋」當成早做才有的好處（現在就有），因而推薦 (a)；本次改推 (b)。
4. Q1 代價寫得不對稱（把 (b) 寫成「藏錯」，但 12 個都不是 bug）。
5. `server.py` 寫「與 monitor 同一個定位方式」，其實少了 `src/health_index` 的檢查與退路。
6. `alarms.py` 的保證來源寫錯（漏了 `not_applicable` 窗），邊界輸入應為 4 處不是 3 處。
7. `acceptance.py:635` 寫 `pd.DatetimeIndex` 並標「原型已驗證」，原型實際是 `pd.Index`。
8. 寫 `mypy_compare.py`「會列出是哪幾個錯誤」——它只印數字。
9. 寫死 `docs/index.html` +238 bytes——索引是否過期隨時間變化。
10. 比對工具與 6 條 pytest、5 個批次：對一次性的工作過度設計（Rule 2、Rule 11）。

**紅隊審錯或需更正的**（Rule 12：照實記）

1. 技術 must 4 說「網頁和自動監控兩個行程同時寫 registry」：自動監控目前只讀 registry；實際的同時寫入來自網頁行程內的多個操作與 P3-1 新增的寫入。結論（需要鎖）不變。
2. 技術 nit 4 說 HEAD 有 3 個索引檔過期、重產多 8.8 KB：在 `823e9dc` 成立；`43d4c8f`（另一批文件 commit 重跑過工具）只剩 devlog README 過期。不影響處理（不寫死數字）。
3. 其餘事實主張（mypy 116 個集合相同、13 個未載入模組、Dash MCP、pydantic 反例、P1 剩餘批數、`pd.Index`、`mypy_compare` 只印數字、偶發失敗規則、`deploy_guide.md:472`）逐條查證屬實。

**本次對帳後我自己另外更正的**

- 初稿「cast 18 處」：Q1 (d) 下保護檔 3 處改為 ignore，變成 15 處。
- 初稿原型 `notify.py` 用新變數 `g3d`：v2 已改成直接 `cast("dict", g3).get(...)`，不新增名字。
- `# type: ignore` 必須是該行第一段註解（mypy 只認第一段）——v2 原型照此寫、mypy 0 錯。
