# 每一批的標準流程

這是 P0／P1 各批實際使用、證明有效的流程。接手者（人或 Codex）照做，每批獨立 commit。

## 0. 開始前

- 讀 `decisions_log.md`（使用者裁決，優先於設計文件）與該批在設計文件的章節（README §2 的表格有對照）。
- 設計沒涵蓋、需要取捨的事：停下來問使用者（白話、附選項與建議）。設計者寫「主代理裁定」的地方視同裁決。
- 確認工作樹乾淨（`git status`），記下起點 commit。

## 1. 先寫測試（Rule 9）

- 新測試放 `tests/`，每條 docstring 寫 **WHY**（為什麼這件事重要、壞掉時使用者會看到什麼）。
- 先在**未改的程式**上跑，確認新測試是紅的（失敗原因要是預期的那一條，不是 import 錯誤）。
- 既有測試若因規則改變要改期望值，逐條在測試內寫明原因；不得刪掉原本「原因要講對」之類的斷言。
- **不寫重複的測試**（使用者 2026-10-14 指示）：寫新測試前先在 `tests/` 搜尋是否已有測試在檢查同一個行為。已有就不再寫一條；行為改變時**改那條既有測試**的期望值（寫 WHY），不另寫一條平行的。新測試只測本批**新增或改變**的行為。判斷「重複」的標準是**同一段程式的同一個行為**：本批新增的分支即使跟既有測試檢查的是同一類防護（例如「重新掛上的按鈕不導覽」），既有測試走不到這個新分支就不算重複，要寫（2026-10-14 UI-L2：依規格刪掉的一例其實守著新分支，變異存活，主代理補回）。回報（與 devlog）裡每條新測試註明「既有測試沒有覆蓋這一點」或「與既有某條的差別」。規格（`specs/`）的測試計畫若與既有測試重複，以本條為準：不寫那條，註明對應的既有測試。

## 2. 實作

- 最小改動（Rule 2/3），沿用既有寫法（Rule 11）；畫面文字白話。
- 不碰偵測器數學（`src/health_index/detectors/`、`health.py`）與 benchmark 判定。
- 任何會 import `frontend.demo_app` 或建立工作區的腳本，先設 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 到暫存目錄並 assert（`tests/conftest.py` 只保護 `tests/`）。
- **不得在 pytest 以外的臨時腳本 import `tests/` 底下的模組**：測試檔常在最上層 import `frontend.demo_app`，在 pytest 外載入就沒有 conftest 的保護（2026-10-14 P1-6 B 收尾時曾因此改到使用者 `data/workspace/catalog.sqlite3` 的檔頭寫入計數 639→640，內容沒變）。要用測試的資料夾具，就寫成 pytest 測試、在暫存複本裡用 pytest 跑。

## 3. 測試範圍：改了什麼就測什麼；commit 前只跑一次全套

- **實作中與修正時**（實作者、驗證者）：只跑**受影響的測試**——本批新增或改動的測試檔，加上 import 或呼叫本批改動的模組／函式的測試檔（用 `grep` 找出清單，回報實際跑了哪些檔與通過數）。不重複跑全套（使用者 2026-10-14 指示：測試修改的部分即可）。
- **commit 前**：由負責 commit 的人跑**一次**全套，當作回歸關卡（CLAUDE.md「綠燈才 commit」）。理由：改共用程式常讓別的檔案的既有測試壞掉，只跑相關測試抓不到——例如 UI-G3 讓 3 個其他檔案的既有測試要改期望值、UI-G2 讓 `test_fwer_rule` 壞掉，都是全套才發現。全套只花時間（約 28 分鐘），不需要額外的人工。

```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="src;." .venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/
```

- 必須全綠。
- 已知會因機器忙碌而偶發失敗的：`tests/test_fwer_rule.py::test_bundle_is_single_source_and_caches_match`（以計時判斷加強檢查開不開）。單獨重跑通過即可，並在報告註明。

## 4. 型別比對（淨新增必須 0）

專案的型別基線本身不是綠的（116 個既有錯誤），規則是「不得新增」：

```
PYTHONPATH=data/engineering_review/typecheck-runtime .venv/Scripts/python.exe -m mypy --cache-dir <暫存>/mypycache --ignore-missing-imports --follow-imports=skip src/health_index frontend tools > <暫存>/mypy.txt
python docs/handoff/tools/mypy_compare.py docs/handoff/tools/mypy_baseline.txt <暫存>/mypy.txt
```

- 輸出要是 `net new 0`。
- `data/engineering_review/typecheck-runtime` 是這台電腦本機的 mypy（2.3.1）安裝，**沒有進版本控制**；在別台電腦請自行安裝 mypy 2.3.1，旗標相同。

## 5. 變異測試（確認新測試真的抓得到錯）

- 把 `src/`（必要時 `frontend/`）複製到暫存目錄，故意把剛做的修正拿掉或改錯，跑相關測試，必須失敗。
- **陷阱**：`pyproject.toml` 的 `[tool.pytest.ini_options] pythonpath = ["src", "."]` 會把 **repo 的 `src`** 放在最前面。在複本做變異時，要從複本根目錄跑 pytest，或加 `-o "pythonpath=<複本>/src ."`，而且**路徑一律用正斜線**（反斜線會被吞掉、退回載入 repo 原程式，變異會假性「存活」）。回報「存活」前先印 `health_index.__file__` 確認載入的是複本。
- **另一個陷阱（2026-10-10 發現）**：暫存路徑含中文字、而且 venv 裡有本專案的 editable 安裝時，`-o pythonpath=…` 也可能載不到複本；請同時設 `PYTHONPATH=<複本>/src;<複本>`，並在複本裡放一個探針測試 assert `health_index.__file__` 在複本內，確認後才相信「存活」。
- `tools/run_mut_example.py` 是範例腳本。

## 6. 獨立複審（專案 CLAUDE.md「審核獨立性」）

- commit 前要有 ≥2 個視角的獨立複審，沒參與實作者重推、不信任實作者結論：
  - 程式審查：diff 對照設計與裁決、既有行為有沒有被破壞、測試是否編碼 WHY（自己做變異驗證）、錯誤處理是否 fail loud（Rule 12）。
  - 行為重現：在**自己的暫存資料夾與 port** 實際跑畫面或命令列，重現該批要解決的情境。
- 複審發現的必改問題修好後再複驗；小問題中會讓使用者看錯、或違反 Rule 12 的也要修。

## 7. 收尾與 commit

- 確認使用者資料沒變（`data/workspace/catalog.sqlite3` 的 sha256 見 README §4；`data/models` 不存在）、改動檔都是 LF、`git diff --check` 乾淨。
- devlog：`docs/devlog/YYYY-MM-DD.md` 加一節（做了什麼／驗證／已知限制，照實寫、不誇大，未驗證的標 NOT VERIFIED），`docs/devlog/README.md` 加或更新條目（**手改**，每日一列、標題彙總當天各批）。有改 `docs/` 文件時重跑 `.venv/Scripts/python.exe tools/build_docs_index.py` 更新搜尋頁 `docs/index.html` 與分類索引，再跑一次加 `--check` 確認通過。P3-9-1 起工具以手寫的 `docs/devlog/README.md` 標題為準（只替還沒有列的新日期補一列、標題取當天檔內第一個 `# `，之後照上句手改成彙總）、輸出 LF、內容沒變的檔不重寫，所以不再需要還原手寫版、轉換行或丟掉只改時間戳的 README。
- 更新 `docs/handoff/README.md` 的狀態表。
- commit 訊息：中文，第一行 `feat|fix(範圍): 白話摘要（批次編號）`，內文寫使用者裁決、做了什麼、驗證（含 pytest 通過數與 mypy 淨新增 0），最後一行「未 [verified]：專案型別關卡基線本身不是綠的」。
- **上傳**：**階段性不推**（使用者 2026-10-14 稍後改回初始指示），只有使用者指示時才推；推的時候：推到私有專案 `jumpbow`（Jump-Bow/Health_Index）的 `fix/p0-2026-10` 與 `main`（只往前接、不強推；`git merge-base --is-ancestor jumpbow/main HEAD` 不成立就停下問）。推之前檢查這次要上去的範圍：沒有 >5 MB 的檔、沒有 `data/` 或 `.sqlite`／`.joblib`／`.xlsx` 等資料檔、沒有真實帳密或金鑰（測試用的假帳密 `pw-Basic-9q8w7e` 除外）。`origin`（jerry88277/Health_Index）是公開專案，**不推**。
