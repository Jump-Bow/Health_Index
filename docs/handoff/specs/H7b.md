# H7b 自動建議先估算記憶體（太長、這台電腦算不動就不開始算，改中文說明並指路）：實作規格

> **狀態：已審（2 位獨立審查＋修訂，處理 16 點）。** 依 `CLAUDE.md`「審核獨立性」與裁決 7（新問題開小批：施工圖＋2 位獨立審查）；16 點逐條處理見文末「審查處理表」（must 1、should 8、minor 7；其中 4 組是兩位審查者重複提出）。`specs/README.md` 狀態表那一列由主代理加。
>
> 撰寫者在暫存複本（`git archive a3145d5` 的 `src`／`frontend`／`tests`／`tools`／`pyproject.toml`，不含 `data/`、`docs/`；程式與 `4114ea3` 相同）照 §3 試作一遍；修訂者在另一份同樣的複本照**修訂後**的 §3 重做（從本檔的程式碼區塊直接抽出套用）：
> - 先寫測試（§3.1：新測試檔 5 條＋§6 的 1 處）、程式沒改：**6 failed、5 passed**，6 條都紅在 `AttributeError: … has no attribute '_physical_memory_bytes'`（名稱還不存在；行為上的紅由 §5.4 的變異證明）。
> - 改程式後：新測試檔＋整個 `test_a4b_checkpoint1_fixes.py` **11 passed**（約 10 秒）。只改程式、`test_a4b` 不照 §6 改：`test_ta4b_1_…` 紅在 6 萬筆那段（`AutoSuggestFailed`），與撰寫者看到的相同。
> - 變異 M1–M17 全被抓到（M15「讀成可用記憶體」、M16「估算用整份筆數」原稿抓不到，審查後由 T-H7b-5、T-H7b-4 抓到，§5.4）。
> - 撰寫者另跑受影響測試檔 9 個：195 passed、9 failed，9 條失敗在未改的程式上同樣失敗（複本缺示範資料，§5.5）；修訂後的改動（`ImportError`、讀不到時的句子、2 條新測試）不碰那些檔，修訂者沒有重跑。**都沒有**跑全套、mypy（mypy 在 `data/` 底下，不得碰；§3.4 第 3 點）、瀏覽器（NOT VERIFIED，實作者與第二位檢查者照 §3.4、§7 做）。
>
> 照這份做就好，不必自己重新決定做法。本批**沒有設計檔**（A4b 之後插入的小批），本規格就是設計。照做不下去（程式已變、規格有誤、NOT VERIFIED 的前提不成立）：**停下**，在 `docs/handoff/progress_log.md` 記原因並問使用者。

## 0. 依據

| 項目 | 內容 |
|---|---|
| 依據 commit | `a3145d5`（程式 `4114ea3`）＋A8（將 commit）；**動工前照 `specs/README.md` 使用規則 2 核對**（§3.0）。撰寫時 A8 在工作樹改 `frontend/demo_app.py`（第 33 行加一個 import，其餘在 `_timeline_fig` 之後）、`frontend/workbench.py`、`frontend/fleet.py`、`demo.py`、`monitor.py`、`validity_context.py`，**沒有碰** `workspace_datasets.py` 與 `_golden_preview`（`git diff HEAD` 的區塊標頭核對）。下文「檔案:行」以 `4114ea3` 為準，**一律以函式名定位**。 |
| 使用者裁決 | 2026-10-16 H7b：「**H7b  依照這邊說明建議，先估算**」＝選 (a)：自動建議開始計算前依筆數估算記憶體，超過就不算、改中文說明並指路「進階：自選連續區間」；只在算不動的電腦上改變行為，算得動時結果與現在逐位相同（`pending_decisions.md` H7b）。H7（自動選段先不改）仍成立。 |
| 背景 | `specs/A4b.md` §2.1（20×n² 實測）、§10-2、§11 D1（當時只攔截、不預判）；`checkpoints/A4_result.md` §5 N1、§6（開發機 31.2 GB）；`docs/devlog/2026-10-15.md` A4b 一節與 commit `43c6fad` 訊息（31 GB 開發機選大檔時配置 23～39 GB 準備換頁；變點計算在第①關選資料時就開始、沒有計算中提示；重新自動挑選失敗算兩次）；`checkpoints/A9_checkpoint2.md` §3（3-3～3-7）；`checkpoints/A9_guide_updates.md` U-21、U-40、U-56、U-58、U-79 第 5 點、U-87 第 3 題、K-16。 |
| 相依 | A4b（`43c6fad`）的 `AutoSuggestFailed`、`MANUAL_RANGE_HINT`、第②關黃框「自動建議算不出來」與「系統訊息」小字（本批沿用，不改畫面程式）。 |
| 動工時機 | A8 之後、A9（檢查點 2）之前（交接 README §2.2 H7b 列）。A9 的 §3 那一步要拿本批的畫面字當預期（§8.3）。 |
| 預估改動檔案 | `src/health_index/deploy/workspace_datasets.py`（唯一的程式檔）；`tests/test_h7b_memory_estimate.py`（新）；`tests/test_a4b_checkpoint1_fixes.py`（§6，1 處）；`docs/operator_manual.html`（1 句）；devlog 與交接檔。**不改 `frontend/`**。 |

## 1. 目標與不做的事

**白話**：建模第②關照預設的「自動建議」，要在最前面一段連續正常的資料上做一種兩兩比對的計算，要的記憶體大約是「筆數的平方 × 20 位元組」。7.5 萬筆約要 106 GB，比一般電腦大很多。A4b 只在電腦真的報錯時改成中文說明；但記憶體大的電腦（開發機 31 GB）不會馬上報錯，而是拿硬碟當記憶體（換頁），畫面停在第①關、整台電腦被拖慢。本批在**開始算之前**先用筆數估算，估計要用的記憶體超過這台電腦記憶體的 60%，就**不開始算**，直接在第②關的黃框寫：這段有幾筆、估計要多少記憶體、這台電腦有多少、所以沒有開始計算，請改用「進階：自選連續區間」。算得動的資料，結果與現在一筆不差。

**不做（留給誰）**

| 不做 | 理由／留給 |
|---|---|
| 改 `frontend/`（第②關黃框、`_golden_preview`、`_auto_golden`） | A4b 的黃框已能顯示 `AutoSuggestFailed`，訊息與小字都由後端給（§11 D3）；A8 正在改 `demo_app.py`，不碰可免衝突（Rule 3）。 |
| 「重新自動挑選」失敗時算兩次 | 不修（§11 D5）：被估算擋下時兩次都只做估算，不配置大陣列。 |
| 設定檔或畫面上讓人調比例 | 不做（§11 D7，Rule 2）。 |
| 依「當下可用記憶體」判斷 | 不做（§11 D6）：同一份資料有時有建議、有時沒有，回報難重現（A4b D1(2)）。 |
| 算得動、但很久（筆數在門檻以下，變點計算本身慢） | 不在本批（H7b 只問記憶體）。撰寫者校正時看到：亂數資料、只有 1 個變點時，4,000 筆就要 63 秒、2,000 筆 5 秒（§2.2），約 n^3.6 成長；照這樣外推，1.6 萬筆約 2.7 小時、2.27 萬筆約 9.6 小時（推算，NOT VERIFIED，§10-3）。自動建議算的「最早一段夠長的穩態乾淨資料」本來就是變點少、PELT 剪枝差的情況，真實資料不一定比較快。交主代理考慮另開（計算中提示，或依時間／筆數的上限）；檢查點 2 §3-2 記 S60 到讀數的秒數。 |
| 同時有好幾個自動建議在算（伺服器多執行緒；算的時候再改選項或按鈕，就再開始一次） | 不在本批（§11 D10）：H7b 只問單次估算，這個問題在本批之前就有；§10-8 記風險，指南提醒「算的時候不要再改選項」（§8.2）。要不要加鎖讓計算排隊，交主代理另開。 |
| 示範資料（`tep_*` 等）與資料流（`st-`）的自動選段 | 不經 `auto_golden`（`demo.golden_arg_from_spec` 只對 `ws-` 走 `auto_golden`）；示範資料大小固定、開發機跑過；試用包沒有示範資料。 |
| 其他用 rbf 變點的地方（`preprocess/features.py` 的 `ssd`：資料分析「比較歷史時段」的穩態偵測、批次精靈的逐批次判穩） | 讀程式：「比較歷史時段」自家資料進不去；批次精靈那一支沒追到（§10-6）。 |
| 改自動選段的算法、偵測器數學、驗收與啟用 | H7「先不改」；Rule 5。 |
| 試用指南、部署指南、檢查點 2 清單 | 交 A9（§8.2、§8.3）。 |

## 2. 現況（`4114ea3`）

### 2.1 資料流：哪幾條路會開始算

- `src/health_index/deploy/workspace_datasets.py:592` `auto_golden(name, prefer, *, window, features)`：取最早一段「夠長（≥ `need`＝2×建模最少列數）、每個勾選參數都有變化」的乾淨資料 `[s:e]`；`e - s < 2 * need`（`:619`）時整段建議、**不算變點**；否則 `:625` 的 `try` 起在 `warnings.catch_warnings` 裡呼叫 `adapters.dataframe._auto_select_golden(x, …)`，它呼叫 `preprocess.segment.detect_change_points`（ruptures `Pelt(model="rbf")`），送進去的正好是 `e - s` 筆。A4b 在 `:630` 把例外轉成 `AutoSuggestFailed`（`_auto_failed`，`:576`）。
- 呼叫 `auto_golden` 的只有 `deploy/demo.py:137` `golden_arg_from_spec`（`ws-` 名稱、`spec in ("auto", "auto_long")`），它又被下列呼叫：`resolve_golden_runs`（`:194`）、`fwer_preview`（`:169`）、`fit_plan_preview`（`:181`；第②關只在有選段時呼叫）、`own_data_block`（`:1395`）、`build_model_for_process`（`:1478`）、`segment_view`（`:263`）。
- **第①關選資料就開始算**（A4b 行為驗證看到的那一支）：`frontend/demo_app.py:1668` `_golden_preview`（callback 裝飾器在 `:1660`）的 Input 有 `preview-store`；選資料 → `preview-store` 更新 → `golden-mode` 預設 `"auto"` → `:1706` `demo.resolve_golden_runs(…)` → `auto_golden`。這時人還在第①關（第②關的讀數在隱藏的 `wp2` 裡）。`:1711` 已會接 `AutoSuggestFailed` 放黃框、只存字串。
- 「重新自動挑選」`demo_app.py:1779` `_auto_golden`：`except Exception` 吞掉 → `auto-runs` 的 `runs` 是空的 → `_golden_preview`（Input `auto-runs`）看到沒有 runs 再算一次（＝「失敗算兩次」）。
- 建模 `_build`、試算 `_fwer_try` 都經 `golden_arg_from_spec` → `auto_golden`，A4b 的 T-A4b-1 已鎖兩者顯示 `AutoSuggestFailed` 的白話。
- 「重建基準」（等料說明第 1 步）：`_wiz_bind` 把這條線的資料版本帶進第①關 → 同上一條。
- 不會算變點、不必擋（`git grep` 於 `4114ea3`：`detect_change_points` 只在 `adapters/dataframe.py`（`_auto_select_golden`）與 `preprocess/features.py`（ssd）被呼叫；`_auto_select_golden` 對自家資料只在 `auto_golden` 裡呼叫）：資料管理「建立候選」（`candidate_workspace`，依時間切段）；`acceptance`、`build_and_save_model`、`segment_view`、`own_data_block` 只收 `golden_arg_from_spec` 解析好的引數；「比較歷史時段」的資料下拉只有 `demo.available_datasets()`（示範資料），自家資料進不去。

**結論**：在 `auto_golden` 裡、呼叫 `_auto_select_golden` 之前判斷，上面每一條路（含第①關、重建）都擋得到，不必改畫面程式（§11 D3、D4）。

### 2.2 記憶體與時間（撰寫者實測，2026-10-16，開發機）

- 讀法：Windows `kernel32.GlobalMemoryStatusEx`（結構 64 位元組）在開發機回 `ullTotalPhys`＝33,517,477,888 位元組＝31.22 GiB（`A4_result.md` §6 寫「31.2 GB」，一致）；`ullAvailPhys` 當時 13.61 GiB；這台的 Python 沒有 `os.sysconf`（Windows 本來就沒有）。`psutil` 沒裝（`grep -rnIE 'psutil|GlobalMemoryStatus|SC_PHYS_PAGES|virtual_memory' src frontend tools requirements.txt pyproject.toml` 沒有結果）。
- 係數校正（`detect_change_points` 原樣，獨立子程序、亂數資料中間一個平均值跳動；n ≤ 8,000，峰值最多 1.3 GB，沒有換頁）：

| n | 參數 | 範圍 | 秒 | tracemalloc 峰值 ÷ n² | 程序私有記憶體峰值增量 ÷ n² | 計算後常駐 ÷ n² |
|---|---|---|---|---|---|---|
| 2,000 | 8 | 整個 `detect_change_points` | 5.1 | 20.03 | 20.14 | — |
| 2,000 | 60 | 同上 | 4.1 | 20.24 | — | — |
| 4,000 | 8 | 同上 | 63.1 | 20.02 | 20.08 | — |
| 4,000 | 60 | 同上 | 62.7 | 20.12 | 20.17 | — |
| 8,000 | 8 | 只到 `CostRbf.gram`（記憶體峰值所在；PELT 本身太久沒跑） | 0.9 | 20.01 | 20.06 | 8.01 |
| 8,000 | 60 | 同上 | 1.2 | 20.06 | 20.10 | 8.06 |

  結論：**峰值 20×n² 位元組**（A4b 的 20.00 重現；與參數個數無關；程序層級的私有記憶體也是 20×n²，不只是 Python 看得到的部分）。程序本身在計算前就有約 1.56 GiB 私有記憶體（只 import `health_index`、numpy、scipy、ruptures 的子程序；Dash 伺服器會更多，沒量）。幾萬筆沒有實測（不在開發機上做：會換頁）；峰值固定是 20×n² 已由原始碼推導確認（§10-1）。
- 換算（20×n² 對照實體記憶體 60%）：開發機（31.22 GiB）算得動的最長＝**31,710 筆**；S60（29,695 筆）峰值 16.4 GiB＝52.6%，**算得動**；S22（75,581 筆）估計 106.4 GiB、S8（10 萬筆）186.3 GiB，擋下。實體記憶體 16 GiB 約 22,700 筆、8 GiB 約 16,050 筆、32 GiB 約 32,100 筆。Windows 讀到的總量略少於標示（開發機標 32 GB、讀到 31.22 GiB），所以實際上：標 32 GB 約 3.1 萬筆、16 GB 約 2.1～2.2 萬筆（15.7 GiB → 22,488；內顯分走記憶體到 14 GiB → 21,236）、8 GB 約 1.5～1.6 萬筆（7.4～7.8 GiB → 15,439～15,851）。換成天數（每分鐘一筆）：2.2 萬筆約 15 天、1.6 萬筆約 11 天、3.1 萬筆約 22 天（推算；開發機以外沒量）。

### 2.3 目前錯在哪裡

A4b 只在 `_auto_select_golden` 拋例外時說明。Windows 配置記憶體時只看「實體記憶體＋分頁檔」的上限（開發機 52.38 GiB），在上限內的配置會成功，接著寫入時開始換頁：A4b 行為驗證看到 23～39 GB、畫面停住、沒有訊息（`43c6fad` 訊息「已知限制（重要）」）。開發機的分頁檔目前 `PeakUsage` 20,089 MB（撰寫時讀 `Win32_PageFileUsage`，可能就是那次留下的）。

### 2.4 會碰到的既有測試

- `tests/test_a4b_checkpoint1_fixes.py::test_ta4b_1_…` 最後一段「反向（不預判）」：6 萬筆乾淨段要照舊整段送進變點計算——本批之後在 2 TiB 以下的電腦上會被擋，**要改**（§6）。
- 其他碰 `auto_golden`／`golden_arg_from_spec`／`resolve_golden_runs`／`_golden_preview` 的測試檔（`git grep -ln` 於 `4114ea3`）：`test_assets_demo.py`、`test_demo.py`、`test_line_stop_gap.py`、`test_p0_closeout.py`、`test_tf2_first_import_and_build.py`、`test_ui_common_g1.py`、`test_workbench_ui.py`、`test_workspace_datasets.py`。它們的自家資料都 ≤ 600 筆（6 萬筆只有 T-A4b-1；`git grep -nE "[0-9]{2}_000|[0-9]{5,}" HEAD -- tests` 核對），估算 ≤ 7.2 MB，任何電腦都算得動，期望值不變。

## 3. 修改步驟（施工順序）

### 3.0 動工前核對（照做；不符就照下表處理）

0. 確認本規格已經過 2 位獨立審查（檔頭狀態）；還是「初稿（未審）」→ 不要動工，回報主代理。照 `docs/handoff/README.md` §0.1 核對 git 與使用者資料（`data/workspace/catalog.sqlite3` 的 sha256、`data/models` 不存在）。
1. A8 已 commit：`git log --oneline -5`。`git log --oneline 4114ea3..HEAD -- src frontend tests` 列出的每個 commit 用 `git show --stat` 看；下列若被改過，用 `git log -p` 確認仍成立（行號移動、多了參數、型別說明不算不相容）：
   - `workspace_datasets.auto_golden` 仍是「`run = next(…)`／`if e - s < 2 * need:` 整段建議並 `return mask`／下一行 `x = fr.iloc[s:e][cols].to_numpy(dtype=float)`／`try:` 裡呼叫 `_auto_select_golden`／`except Exception as exc: raise _auto_failed(fr, s, e, exc) from exc`」；`AutoSuggestFailed` 仍有 `rows`、`memory`、`detail`；`MANUAL_RANGE_HINT` 原文不變。
   - `demo_app._golden_preview` 仍有 `except _wsd.AutoSuggestFailed as exc:` → `failed = (str(exc), exc.detail)`，`fail = (html.Div([wb.notice(wb.AUTO_FAILED_TITLE, failed[0], "warning"), html.Small(f"系統訊息（回報問題時可附上）：{failed[1]}", …)])`。A8 改了這一段 → 停下回報（本批靠它顯示）。
   - `demo.golden_arg_from_spec` 對 `ws-` 名稱的 `"auto"`／`"auto_long"` 仍呼叫 `_wsd.auto_golden`。
   - `tests/test_a4b_checkpoint1_fixes.py::test_ta4b_1_…` 最後一段仍是「`# 反向（不預判）：6 萬筆…`／`seen = []`／`def half(X, config=None):`／`big = _steady_own(tmp_path, monkeypatch, n=60_000, sub="big")`」。
2. 名稱沒被別的批用掉（整字比對；用 `-E` 一個交替式，A4b §3.0 第 2 點的經驗）：
   ```
   grep -rnwIE '_physical_memory_bytes|_memory_too_small|_auto_refused|CPD_BYTES_PER_ROW2|MEMORY_PERCENT|FALLBACK_PHYSICAL_BYTES|test_h7b_memory_estimate' src frontend tests tools
   ```
   應該沒有結果（撰寫時在 `a3145d5`＋A8 工作樹實跑：沒有結果）。有 → 停下回報。

### 3.1 先寫測試（確認紅）

1. 新增 `tests/test_h7b_memory_estimate.py`，內容照 §5.3 全文。
2. 同時照 §6 改 `tests/test_a4b_checkpoint1_fixes.py` 的 1 處（原 §3.3，審查後併到這裡）。
3. 跑：
   ```
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="src;." .venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/test_h7b_memory_estimate.py tests/test_a4b_checkpoint1_fixes.py
   ```
   預期（修訂時在 `4114ea3` 的複本實跑）：**6 failed、5 passed**——新檔 5 條全紅，T-A4b-1 紅，`test_a4b_checkpoint1_fixes.py` 其他 5 條綠。紅法全是 `AttributeError: … has no attribute '_physical_memory_bytes'`：T-H7b-1、T-H7b-2、T-H7b-4 與 T-A4b-1 紅在 `monkeypatch.setattr(wsd, "_physical_memory_bytes", …)`（`monkeypatch.setattr` 預設 `raising=True`，名稱還不存在就拋；T-A4b-1 是走到最後「反向」那段才紅），T-H7b-3、T-H7b-5 紅在直接呼叫（T-H7b-5 只在 Windows 跑，其他系統是 skipped）。紅在別處（import 錯誤、`_steady_own`／`_wizard` 找不到）→ 先查 helper 是否被別的批改名；行為變了 → 停下。名稱錯誤的紅不能證明測試鎖得住行為，所以 §3.4 第 4 點的變異一定要做。**不要**為了讓 T-A4b-1 在改程式前變綠而改用 `raising=False`：名稱以後被改掉時要大聲失敗。

### 3.2 `src/health_index/deploy/workspace_datasets.py`（唯一的程式檔）

1. 匯入：`import sqlite3` 與 `import threading` 之間加 `import sys`（照檔頭的字母順序）。
2. `class AutoSuggestFailed` 的 docstring 改成（類別本體不動）：
   ```python
       """A4b N1：自動建議的變點計算本身失敗（記憶體不足或其他錯誤）；H7b 起也包括「事先估算這台電腦算不動、沒有開始算」。
       訊息＝白話說明＋指路（第②關、試算、建模直接顯示）；``detail``＝原始錯誤文字（H7b 的事先估算放估算式；第②關放「系統
       訊息」小字，回報時附上）、``rows``＝送進計算的那段乾淨資料筆數、``memory``＝是不是記憶體不足。ValueError 的子類：
       呼叫端照舊當成使用者看得懂的錯誤。"""
   ```
3. 在 `_auto_failed` 之後、`def auto_golden` 之前加（照抄；試作過）：
   ```python
   # H7b（使用者 2026-10-16「H7b  依照這邊說明建議，先估算」）：變點計算開始前依筆數估算記憶體，算不動就不算
   # rbf 變點偵測的記憶體峰值＝20×筆數² 位元組（ruptures 1.1.10、numpy 2.2.6、scipy 1.15.3 的原始碼推導＋實測，與參數
   # 個數無關；升級這三個套件時要重量；規格 H7b §10-1）
   CPD_BYTES_PER_ROW2 = 20
   MEMORY_PERCENT = 60  # 估算峰值超過實體記憶體總量的這個百分比就不算（規格 H7b §11 D2）
   FALLBACK_PHYSICAL_BYTES = 8 * 2**30  # 讀不到實體記憶體總量時當成 8 GiB（規格 H7b §11 D1）


   def _physical_memory_bytes() -> int | None:
       """H7b：這台電腦的實體記憶體總量（位元組）；讀不到回 None。Windows 用 ``GlobalMemoryStatusEx``，其他系統用
       ``os.sysconf``（專案沒有 psutil，不加套件）。每次重讀（微秒級，不快取）。"""
       try:
           if sys.platform == "win32":
               import ctypes
               from ctypes import wintypes

               class _MemoryStatusEx(ctypes.Structure):
                   _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                               ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                               ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                               ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                               ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

               status = _MemoryStatusEx()
               status.dwLength = ctypes.sizeof(_MemoryStatusEx)
               if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                   return None
               total = int(status.ullTotalPhys)
           else:
               total = int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
       except (AttributeError, ImportError, OSError, ValueError):
           return None
       return total if total > 0 else None


   def _memory_too_small(rows: int) -> tuple[int, int | None] | None:
       """H7b：變點計算 rows 筆的估算峰值（``CPD_BYTES_PER_ROW2``×rows²）超過實體記憶體的 ``MEMORY_PERCENT``% →
       (估算位元組, 實體記憶體位元組；讀不到為 None，以 ``FALLBACK_PHYSICAL_BYTES`` 比較)；算得動 → None。整數比較。"""
       total = _physical_memory_bytes()
       est = CPD_BYTES_PER_ROW2 * rows * rows
       if est * 100 <= MEMORY_PERCENT * (FALLBACK_PHYSICAL_BYTES if total is None else total):
           return None
       return est, total


   def _auto_refused(fr: pd.DataFrame, s: int, e: int, est: int, total: int | None) -> AutoSuggestFailed:
       """H7b：事先估算算不動 → 白話＋指路（沒有開始計算）。段落寫法同 ``_auto_failed``；GB＝1024³ 位元組（與 Windows
       「設定 → 系統 → 關於」括號裡的「可用」數字一致；工作管理員右上角是安裝量，會大一點）。"""
       a, b = (fr[TIMESTAMP].iloc[i].tz_convert("Asia/Taipei").strftime("%Y-%m-%d %H:%M") for i in (s, e - 1))
       rows = e - s
       if total is None:
           fb = f"{FALLBACK_PHYSICAL_BYTES / 2**30:,.0f} GB"
           machine = f"這台電腦的記憶體大小讀不到，先當成 {fb} 估算，超過 {fb} 的 {MEMORY_PERCENT}%"
           have = f"實體記憶體讀不到（以 {FALLBACK_PHYSICAL_BYTES:,} 位元組估算）"
       else:
           machine = f"超過這台電腦記憶體（{total / 2**30:,.1f} GB）的 {MEMORY_PERCENT}%"
           have = f"實體記憶體 {total:,} 位元組"
       why = (f"最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；台灣時間 {a}～{b}，列 [{s}:{e}]）有 {rows:,} 筆，"
              f"自動建議要在這一整段上計算，估計要用約 {est / 2**30:,.1f} GB 記憶體（大約和筆數的平方成正比），{machine}；"
              "算下去電腦可能變得很慢或停住，所以沒有開始計算。")
       err = AutoSuggestFailed(why + MANUAL_RANGE_HINT)
       err.rows, err.memory = rows, True
       err.detail = (f"事先估算（沒有開始計算）：{CPD_BYTES_PER_ROW2} × {rows:,}² ＝ {est:,} 位元組；{have}；"
                     f"上限 {MEMORY_PERCENT}%")
       return err
   ```
   - 錯誤處理：`_physical_memory_bytes` 只接 `AttributeError`（非 Windows 沒有 `windll`、沒有 `os.sysconf`）、`ImportError`（精簡過的 Python 沒有 `_ctypes`，`import ctypes` 失敗；不接的話會在第②關變成英文的「無法自動建議：No module named '_ctypes'」、所有大小的自動建議都壞掉）、`OSError`、`ValueError`（`sysconf` 名稱不支援）；這幾種都走 8 GiB 退路。其他例外照常拋（Rule 12，不默默吞）。
   - `sys.platform == "win32"` 不要改成 `os.name == "nt"`：mypy 只認 `sys.platform` 的分支（`ctypes.windll`、`os.sysconf` 在 typeshed 裡依平台定義）。
4. `auto_golden` docstring 最後一句（`A4b：…算得出來時結果不變。"""`）改成兩句：
   ```
       A4b：變點計算本身失敗（記憶體不足等）拋 ``AutoSuggestFailed``（白話＋指路，原文在 ``detail``）；算得出來時結果不變。
       H7b：變點計算開始前依筆數估算記憶體（約 20×筆數² 位元組），超過這台電腦實體記憶體的 60% 就不算、拋
       ``AutoSuggestFailed``（``detail`` 寫估算）；算得動時結果逐位不變。"""
   ```
5. `auto_golden` 本體：在 `if e - s < 2 * need:` 那一段的 `return mask` **之後**、`x = fr.iloc[s:e][cols].to_numpy(dtype=float)` **之前**加三行：
   ```python
       big = _memory_too_small(e - s)  # H7b：開始算之前估算；算不動 → 不配置任何大陣列，白話＋指路（算得動時以下照舊）
       if big is not None:
           raise _auto_refused(fr, s, e, *big)
   ```
   - **位置是承載性的**：放在整段建議之前會把「本來就不算變點」的短段也擋掉（M8）；放在 `try` 裡會被 `except Exception` 包成 `_auto_failed`（說成「計算時出錯」，且 `detail` 變成中文估算之外的東西）。估算的筆數是 `e - s`（送進變點計算的筆數），**不是** `len(fr)`（整份資料；真實檔案開頭常有開機或無效值，最早的乾淨段比整份短很多，用 `len(fr)` 會擋掉算得動的資料——T-H7b-4 鎖）。
   - `_auto_select_golden`、`detect_change_points`、`_auto_failed`、`MANUAL_RANGE_HINT` 一字不改。
6. 模組 docstring 不改（Rule 3；`auto_golden` 的 docstring 已寫）。

**畫面上會看到的原文**（開發機、S22，照程式推；時間取 `answers.json` 的 `first_time`／`last_time`）：
- 第②關讀數橘字「目前沒有自動建議的段（原因見下方）」，黃框標題「自動建議算不出來」（A4b 既有），內文：「最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；台灣時間 〔第一筆〕～〔最後一筆〕，列 [0:75581]）有 75,581 筆，自動建議要在這一整段上計算，估計要用約 106.4 GB 記憶體（大約和筆數的平方成正比），超過這台電腦記憶體（31.2 GB）的 60%；算下去電腦可能變得很慢或停住，所以沒有開始計算。請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。」
- 小字：「系統訊息（回報問題時可附上）：事先估算（沒有開始計算）：20 × 75,581² ＝ 114,249,751,220 位元組；實體記憶體 33,517,477,888 位元組；上限 60%」
- S8（10 萬筆）：「…有 100,000 筆，…估計要用約 186.3 GB 記憶體…」、「…20 × 100,000² ＝ 200,000,000,000 位元組；…」。
- 試算：「試算無法完成：〔同一段白話〕」；建模：「建模失敗：〔同一段白話〕」（A4b 的包裝字，照實記）。

### 3.3 `tests/test_a4b_checkpoint1_fixes.py`（§6 的 1 處；已併入 §3.1 第 2 點）

在 §3.1 跟新測試檔一起改。三種狀態（修訂時在複本實跑）：
- 這一處改了、程式還沒改：**紅**在新加的 `monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 2 ** 41)`，`AttributeError`（名稱還不存在；同 §3.1 的紅法，不能拿來證明行為）。
- 程式也改了（§3.2）：綠。
- 只改程式、不改這一處：紅在 6 萬筆那段（`AutoSuggestFailed`：估計 67.1 GB，超過 31.2 GB 的 60%；撰寫者試作看到的就是這樣）。

### 3.4 跑測試、驗證

1. 新測試 5 條（T-H7b-5 只在 Windows 跑）、`test_a4b_checkpoint1_fixes.py` 6 條：全綠。
2. 受影響測試檔（§2.4 的 8 個＋新檔＋`test_a4b_checkpoint1_fixes.py`＋`test_auto_golden.py`）：
   ```
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="src;." .venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/test_h7b_memory_estimate.py tests/test_a4b_checkpoint1_fixes.py tests/test_workspace_datasets.py tests/test_tf2_first_import_and_build.py tests/test_auto_golden.py tests/test_demo.py tests/test_p0_closeout.py tests/test_line_stop_gap.py tests/test_assets_demo.py tests/test_ui_common_g1.py tests/test_workbench_ui.py
   ```
   照 `batch_protocol.md`：commit 前跑一次全套。
3. mypy：照 `batch_protocol.md` 的指令與 `mypy_compare.py`，淨新增 0（撰寫者與修訂者都沒跑過：mypy 裝在 `data/` 底下，不得碰）。新增的 `ctypes` 那段若有淨新增（例如 `_fields_`、`windll`）：**停下回報**主代理，不自行加 `type: ignore`、不改寫法。
4. 變異：照 §5.4 在 repo 以外的複本做（A4b devlog 的做法：從複本根目錄跑、`-o pythonpath` 用 Windows 正斜線寫法的**絕對路徑**，先印 `health_index.__file__` 確認載入的是複本——撰寫時用 Git Bash 的 `/c/…` 寫法，Python 會退回 venv 的 editable 安裝、載入 repo 的程式）。
5. 程式審查（獨立審查者照這幾點看 diff）：(a) 判斷在 `e - s < 2 * need` 的 `return` 之後、`try` 之前；(b) 估算用 `e - s`（T-H7b-4 也鎖）；(c) 比的是 `ullTotalPhys`（不是 `ullAvailPhys`、不是分頁檔；T-H7b-5 也鎖，這裡當雙重保險）；(d) 整數比較 `est * 100 <= MEMORY_PERCENT * total`（等於時算得動）；(e) `frontend/` 沒有改；(f) `_auto_select_golden`、`detect_change_points`、`_auto_failed` 沒有改。
6. 行為驗證 §7（port 8395）。
7. 使用者資料：`data/workspace/catalog.sqlite3` sha256 不變、`data/models` 不存在。

### 3.5 兩個 commit（前例 A4b §8.6）

**第 1 個 commit**（程式、測試、產品文件）：`workspace_datasets.py`、`tests/test_h7b_memory_estimate.py`、`tests/test_a4b_checkpoint1_fixes.py`、`docs/operator_manual.html`、`docs/devlog/<日期>.md`、`docs/devlog/README.md`、`docs/index.html`。
第一行：`fix(wizard): 自動建議開始計算前先估算記憶體——這台電腦算不動就不開始算，改中文說明並指路自選連續區間；算得動時結果不變（H7b）`
內文：依據（使用者 2026-10-16 H7b 裁決原話、規格 specs/H7b.md）；做了什麼；擇定（60%、讀不到當 8 GiB、只改後端、重新自動挑選不修）；T-A4b-1 改 1 處與 WHY；驗證（先紅、全套通過數、mypy 淨新增 0、變異、行為驗證 port 8395 的秒數與記憶體高峰）；已知限制一兩句；最後一行照 `batch_protocol.md` §7（`[verified]` 與否）。
**第 2 個 commit**（交接同步，§8.4）：第一行 `docs(handoff): 進度同步——H7b 完成（<第 1 個 commit 短雜湊>）`。
不要 `--amend`；兩個都不推。

## 4. 資料格式

- 不改任何存檔格式；不寫檔、不建資料夾。`AutoSuggestFailed` 不加欄位（`rows`、`memory`、`detail` 沿用）。
- 不得改的字串：`MANUAL_RANGE_HINT`（`wb.AUTO_UNTRUSTED_TEXT` 的結尾，T-A4b-1 鎖兩者一致）、`AUTO_FAILED_TITLE`、「系統訊息（回報問題時可附上）：」（畫面程式在用）。
- 新字串（交 UI-G5a 盤點）：`_auto_refused` 的兩種說法（讀得到／讀不到）與 `detail` 的估算句。

## 5. 測試計畫

### 5.1 新檔與沿用的工具

新檔 `tests/test_h7b_memory_estimate.py`。沿用 `test_tf2_first_import_and_build.py` 的 `_OPTS`、`_steady_own`、`_text` 與 `test_workspace_datasets.py` 的 `FEATURES`、`W`（＝20）、`_wizard`（A4b 前例）。重複檢查（specs/README 規則 6）：`tests/` 裡沒有任何測試檢查「依記憶體事先不算」（§3.0 第 2 點的 grep；A4b 的 T-A4b-1 只測「真的報錯時」與「6 萬筆照舊算」，後者由 §6 改成假的大記憶體）；T-H7b-1 對第②關畫面的斷言只留本批特有的部分（系統訊息是估算、沒有呼叫變點計算），A4b 已鎖的橘字、建模與試算的包裝字不重測。

**不真的配置大陣列**：一律 `monkeypatch` 假的實體記憶體（`wsd._physical_memory_bytes`、`wsd.FALLBACK_PHYSICAL_BYTES`）與小筆數（600、500、200 筆）；變點計算換成只記筆數的假函式；T-H7b-4 另把 `wsd.clean_runs` 換成固定回 `[(100, 600)]`。T-H7b-3 只讀記憶體大小；T-H7b-5 把 `ctypes.windll.kernel32` 換成假的（不呼叫 Windows）。

### 5.2 每條測試

| 名稱 | 情境 | 斷言 | 在目前程式上 | 抓哪些變異 |
|---|---|---|---|---|
| T-H7b-1 `test_th7b_1_too_long_for_this_computer_is_refused_before_computing_and_points_to_a_manual_range` | 600 筆穩態自家資料（`need`＝120，會算變點）；假記憶體 11,999,999 位元組（估算 7,200,000 ＞ 60%） | `auto_golden` 拋 `AutoSuggestFailed`（`ValueError` 子類、`memory`、`rows`＝600）、變點計算**沒被呼叫**；訊息有「600 筆」「記憶體」「沒有開始計算」「60%」、結尾＝`MANUAL_RANGE_HINT`、沒有英文；`detail` 以「事先估算」開頭、含 7,200,000 與 11,999,999；第②關（`_golden_preview`，第①關選資料時就跑這一支）穩定優先、長度優先都出 A4b 黃框＋指路＋「600 筆」，小字是估算。**邊界**：12,000,000（剛好 60%）→ 照舊算、選段＝前 300 筆、變點計算收到 600 筆。**反向**：200 筆（切不出兩段，本來就不算變點）在 1 位元組的假記憶體上照舊整段建議 | 紅（名稱不存在） | M1–M5、M8、M9、M13、M14 |
| T-H7b-2 `test_th7b_2_unreadable_memory_assumes_8_gib_instead_of_skipping_the_estimate` | 讀不到記憶體（`None`） | 純函式邊界：16,052 筆算得動、16,053 筆擋下並回 `(20×16,053², None)`；600 筆照舊算（讀不到≠一律不算）；把退路改成 11,999,999 位元組時 600 筆擋下、訊息與 `detail` 都寫「讀不到」 | 紅（名稱不存在） | M1–M4、M6、M7、M9、M11–M13 |
| T-H7b-3 `test_th7b_3_this_computer_memory_is_actually_read` | 真的讀這台電腦 | 不是 `None`，介於 1 GiB 與 2^50 位元組 | 紅（名稱不存在） | M10 |
| T-H7b-4 `test_th7b_4_estimate_counts_the_rows_sent_to_the_calculation_not_the_whole_file` | 600 筆檔、乾淨段換成 `[(100, 600)]`（500 筆）；假記憶體 10,000,000 位元組（60%＝6,000,000；500 筆估 5,000,000 算得動、整份 600 筆估 7,200,000 會擋） | 照舊算、變點計算收到 500 筆 | 紅（名稱不存在） | M16 |
| T-H7b-5 `test_th7b_5_compares_total_physical_memory_not_what_is_free_right_now`（只在 Windows；其他系統 skipped） | 假的 `kernel32.GlobalMemoryStatusEx`：先斷言結構長度有填，再把總量／可用量／分頁檔寫成 111／7／222 GiB | 讀到 111 GiB | 紅（名稱不存在） | M10、M15、M17 |

### 5.3 測試檔全文（照抄）

```python
"""H7b 自動建議開始計算前先估算記憶體（使用者 2026-10-16 裁決「H7b  依照這邊說明建議，先估算」；規格 docs/handoff/specs/H7b.md）——WHY 測試（Rule 9）。

WHY 總述：A4b 只在變點計算真的報錯時改成中文並指路；但記憶體夠大的電腦（開發機 31 GB）選 7.5 萬、10 萬列的檔時不報錯，
而是要了 23～39 GB 開始換頁，中文說明出不來、畫面停在建模第①關（選資料那一下就開始算）。使用者裁決：開始算之前依筆數
估算（約 20×筆數² 位元組），超過這台電腦實體記憶體的 60% 就不算，直接中文說明並指路「進階：自選連續區間」；算得動時
結果與現在逐位相同（H7「自動選段先不改」仍成立）。測試用 monkeypatch 假的記憶體大小與小筆數，不真的配置大陣列。
偵測器數學、自動選段的算法都不改（Rule 5）。
"""
import ctypes
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from frontend import workbench as wb
from health_index.adapters import dataframe as _df
from health_index.deploy import demo
from health_index.deploy import workspace_datasets as wsd
from test_tf2_first_import_and_build import _OPTS, _steady_own, _text
from test_workspace_datasets import FEATURES, W, _wizard

# 600 筆：估算峰值＝20×600²＝7,200,000 位元組；60% 門檻的邊界＝實體記憶體 12,000,000 位元組（剛好等於時算得動）
_EST_600 = 7_200_000


def _spy(seen, cut=300):
    def change_points(X, config=None):
        seen.append(len(X))
        return [cut]
    return change_points


def test_th7b_1_too_long_for_this_computer_is_refused_before_computing_and_points_to_a_manual_range(tmp_path, monkeypatch):
    """T-H7b-1 WHY：開發機選大檔時沒有報錯、而是換頁停住，A4b 的「失敗才說明」出不來。要：變點計算**開始之前**依筆數估算，
    超過這台電腦實體記憶體的 60% 就不呼叫變點計算（不配置任何大陣列），直接拋 AutoSuggestFailed（白話：筆數、估計要多少
    記憶體、這台電腦有多少、所以沒有開始算；結尾＝指路句），第②關照 A4b 的黃框顯示（第①關選資料就會走到這裡，三條路
    都經 auto_golden）。門檻是使用者照建議同意的數字：剛好等於 60% 算得動、少 1 位元組就不算——比例或係數寫錯都會紅。
    反向（算得動時結果逐位不變）：邊界上照舊整段送進變點計算、選段照變點切；乾淨資料不夠切兩段時本來就不算變點，
    記憶體再小也照舊整段建議，不能被擋。"""
    o = _steady_own(tmp_path, monkeypatch)
    ui = _wizard(o, monkeypatch)
    seen: list = []
    monkeypatch.setattr(_df, "detect_change_points", _spy(seen))
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 11_999_999)
    with pytest.raises(wsd.AutoSuggestFailed) as info:
        wsd.auto_golden(o["name"], "stable", window=W)
    err = info.value
    assert seen == []  # 沒有開始算（拿掉預判 → 變點計算被呼叫，這裡紅）
    assert isinstance(err, ValueError) and err.memory is True and err.rows == 600
    text = str(err)
    assert "600 筆" in text and "記憶體" in text and "沒有開始計算" in text and f"{wsd.MEMORY_PERCENT}%" in text, text
    assert text.endswith(wsd.MANUAL_RANGE_HINT) and "Unable" not in text, text
    assert err.detail.startswith("事先估算") and f"{_EST_600:,}" in err.detail and "11,999,999" in err.detail, err.detail
    # 第②關（第①關選資料時就會算這一支）：A4b 的黃框＋指路，系統訊息小字是估算，不是英文
    pv = demo.dataset_preview(o["name"])
    for mode in ("auto", "auto_long"):
        out = _text(ui._golden_preview(mode, [0, 600], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1])
        main, _sep, sysmsg = out.partition("系統訊息（回報問題時可附上）：")
        assert wb.AUTO_FAILED_TITLE in main and "自選連續區間" in main and "600 筆" in main, out
        assert sysmsg.startswith("事先估算"), out
    assert seen == []
    # 邊界：剛好 60% → 算得動，結果與現在逐位相同
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 12_000_000)
    assert np.flatnonzero(wsd.auto_golden(o["name"], "stable", window=W)).tolist() == list(range(300))
    assert seen == [600]
    # 乾淨資料切不出兩段（200 筆 < 2×120）：本來就不算變點，記憶體再小也照舊整段建議
    short = _steady_own(tmp_path, monkeypatch, n=200, sub="short")
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 1)
    assert np.flatnonzero(wsd.auto_golden(short["name"], "stable", window=W)).tolist() == list(range(200))
    assert seen == [600]


def test_th7b_2_unreadable_memory_assumes_8_gib_instead_of_skipping_the_estimate(tmp_path, monkeypatch):
    """T-H7b-2 WHY：讀不到這台電腦的記憶體大小時，若當成「不估算」就回到換頁停住的老問題；若當成「一律不算」又會讓
    小資料也沒有建議。擇定：當成 8 GiB 估算（算得動的最長約 16,052 筆），訊息照實寫「讀不到」。"""
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: None)
    assert wsd._memory_too_small(16_052) is None
    assert wsd._memory_too_small(16_053) == (20 * 16_053 ** 2, None)
    o = _steady_own(tmp_path, monkeypatch)
    seen: list = []
    monkeypatch.setattr(_df, "detect_change_points", _spy(seen))
    assert np.flatnonzero(wsd.auto_golden(o["name"], "stable", window=W)).tolist() == list(range(300))
    assert seen == [600]  # 讀不到不等於一律不算
    monkeypatch.setattr(wsd, "FALLBACK_PHYSICAL_BYTES", 11_999_999)
    with pytest.raises(wsd.AutoSuggestFailed) as info:
        wsd.auto_golden(o["name"], "stable", window=W)
    assert seen == [600]
    assert "讀不到" in str(info.value) and str(info.value).endswith(wsd.MANUAL_RANGE_HINT), str(info.value)
    assert "讀不到" in info.value.detail, info.value.detail


def test_th7b_3_this_computer_memory_is_actually_read():
    """T-H7b-3 WHY：讀法寫錯（例如 Windows 結構少一欄、沒填長度）時會靜靜回 None、每台電腦都被當成 8 GiB——開發機
    31 GB 上今天算得出來的 2.9 萬列（S60）會變成沒有建議，結果被改掉卻沒人發現。執行測試的這台電腦一定讀得到。"""
    total = wsd._physical_memory_bytes()
    assert total is not None and 2 ** 30 <= total < 2 ** 50, total


def test_th7b_4_estimate_counts_the_rows_sent_to_the_calculation_not_the_whole_file(tmp_path, monkeypatch):
    """T-H7b-4 WHY：真實工廠的檔案開頭常有開機或無效值，最早一段乾淨資料比整份檔短很多；變點計算只算那一段，估算也只能
    看那一段。拿整份檔的筆數估算，會把其實算得動的資料擋掉、結果被改——其他測試的乾淨段就是整份檔，抓不到這種錯。"""
    o = _steady_own(tmp_path, monkeypatch)
    seen: list = []
    monkeypatch.setattr(_df, "detect_change_points", _spy(seen))
    monkeypatch.setattr(wsd, "clean_runs", lambda fr, cols, cadence: [(100, 600)])
    # 60%＝6,000,000：送進計算的 500 筆估 5,000,000（算得動）；整份 600 筆估 7,200,000（會被擋）
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 10_000_000)
    wsd.auto_golden(o["name"], "stable", window=W)
    assert seen == [500]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 的讀法（GlobalMemoryStatusEx）")
def test_th7b_5_compares_total_physical_memory_not_what_is_free_right_now(monkeypatch):
    """T-H7b-5 WHY：比的是實體記憶體總量（規格 §11 D6），同一台電腦每次結果相同、回報可重現。誤讀成「當下可用量」
    或分頁檔時，開發機忙的時候今天算得出來的 S60 會被靜靜擋掉、結果被改，T-H7b-3（只看數字合不合理）抓不到。
    假的 kernel32 讓三個欄位各給不同的值，只有讀總量才對；沒填結構長度（Windows 會讀取失敗）也在這裡紅。"""
    def fake(ref):
        st = ref._obj
        assert st.dwLength == ctypes.sizeof(st), st.dwLength
        st.ullTotalPhys, st.ullAvailPhys, st.ullTotalPageFile = 111 * 2**30, 7 * 2**30, 222 * 2**30
        return 1

    monkeypatch.setattr(ctypes.windll, "kernel32", SimpleNamespace(GlobalMemoryStatusEx=fake))
    assert wsd._physical_memory_bytes() == 111 * 2**30
```

### 5.4 變異測試（每個變異改一處、跑新測試檔＋T-A4b-1、還原；撰寫時跑 M1–M15，修訂時在另一份複本照修訂後的 §3 重跑 M1–M17，全被抓到；每個變異紅的條數與下表一致，M1、M2、M5、M8～M10、M13～M17 另核對了是哪幾條，也與下表相同）

| # | 變異 | 被誰抓到（實跑） |
|---|---|---|
| M1 | 拿掉預判（`big = None`） | T-H7b-1、T-H7b-2 |
| M2 | `MEMORY_PERCENT = 50` | T-H7b-1、T-H7b-2 |
| M3 | `MEMORY_PERCENT = 70` | T-H7b-1、T-H7b-2 |
| M4 | `CPD_BYTES_PER_ROW2 = 8`（拿常駐量當峰值） | T-H7b-1、T-H7b-2 |
| M5 | `<=` 改 `<`（剛好 60% 也不算） | T-H7b-1 |
| M6 | 讀不到就不估算（`if total is None: return None`） | T-H7b-2 |
| M7 | 退路改 16 GiB | T-H7b-2 |
| M8 | 判斷移到 `if e - s < 2 * need` 之前 | T-H7b-1（200 筆那段） |
| M9 | 拋一般 `ValueError`（不是 `AutoSuggestFailed`） | T-H7b-1、T-H7b-2 |
| M10 | 沒填 `dwLength`（讀取失敗、靜靜回 None） | T-H7b-3、T-H7b-5 |
| M11 | 讀不到時訊息不說「讀不到」 | T-H7b-2 |
| M12 | 讀不到就一律不算 | T-H7b-2 |
| M13 | `detail` 留空 | T-H7b-1、T-H7b-2 |
| M14 | `memory` 旗標 False | T-H7b-1 |
| M15 | 讀 `ullAvailPhys`（可用）而不是 `ullTotalPhys`（總量） | T-H7b-5（審查後新增；原稿抓不到） |
| M16 | 估算用 `len(fr)` 而不是 `e - s` | T-H7b-4（審查後新增；原稿抓不到） |
| M17 | 讀 `ullTotalPageFile`（實體＋分頁檔）而不是 `ullTotalPhys` | T-H7b-5（審查後新增） |

另外靠程式審查、測試未必抓得到的：判斷放進 `try` 裡（會被包成 `_auto_failed`；T-H7b-1 的 `detail` 斷言會紅，但改寫法不同時未必）。

### 5.5 受影響測試檔（撰寫時在試作複本實跑）

§3.4 第 2 點的指令去掉 `test_ui_common_g1.py`、`test_workbench_ui.py`（只是有呼叫點，沒跑）在試作複本上跑 9 個檔：**195 passed、9 failed**（3 分 37 秒）。9 條失敗是 `test_workspace_datasets.py` 的 `test_tw11b_every_registered_dataset_timeline_scope_is_unchanged`、`test_window_rows_are_also_shown_as_time`，`test_demo.py::test_acceptance_reflects_user_golden`，`test_assets_demo.py` 的 6 條——同 9 條在**未改的程式**（複本把 `workspace_datasets.py` 換回 `4114ea3`）上同樣失敗（`FileNotFoundError`：複本沒有 `data/tep`、`data/ccpp`；另兩條 `KeyError`／`TypeError` 也是示範資料讀不到之後的連帶），與本批無關。實作者在 repo 裡（有示範資料）跑應全綠；`test_ui_common_g1.py`、`test_workbench_ui.py` 沒跑（NOT VERIFIED）。

## 6. 既有測試要改的期望值

`tests/test_a4b_checkpoint1_fixes.py::test_ta4b_1_auto_suggestion_that_runs_out_of_memory_says_why_and_points_to_a_manual_range`：

- 原期望：任何電腦上，6 萬筆乾淨段都照舊整段送進變點計算（「依列數或記憶體的預判都會紅」）。
- 新期望：**在假的 2 TiB 記憶體上**，6 萬筆照舊整段送進變點計算、選段＝前 30,000 筆（依列數的固定門檻仍會紅）。
- 原因（寫進測試的 WHY）：使用者 2026-10-16 H7b 裁決改成「依這台電腦實體記憶體事先估算」，A4b 時的「不預判」被取代；「算得動時結果不變」由這一段（大記憶體）與 T-H7b-1 的邊界一起鎖。不是放寬：依列數的預判仍鎖得住，依記憶體的估算改由 `test_h7b_memory_estimate.py` 鎖。
- 改法（docstring 一段、反向註解一段、加一行 monkeypatch；其餘不動）：

docstring 的
```
    不改結果（H7 先不改）：算得出來時選段一筆不變、不出現新黃框；6 萬筆的長段也照舊整段送進變點計算——偷加「太長就
    不算」的預判（依列數或依記憶體）在 600 筆的資料上永遠不會觸發，所以要用長段鎖。用 monkeypatch 讓變點計算拋
    MemoryError 重現，不真的吃掉記憶體；_auto_select_golden 與其他程式都是原本的。"""
```
改成
```
    不改結果（H7 先不改）：算得出來時選段一筆不變、不出現新黃框；6 萬筆的長段在記憶體夠大的電腦上也照舊整段送進變點
    計算——H7b（使用者 2026-10-16）起只依這台電腦的實體記憶體事先估算（另見 test_h7b_memory_estimate.py），依列數的
    固定門檻在 600 筆的資料上永遠不會觸發，所以要用長段、假的大記憶體鎖。用 monkeypatch 讓變點計算拋 MemoryError 重現，
    不真的吃掉記憶體；_auto_select_golden 與其他程式都是原本的。"""
```
反向那段的
```
    # 反向（不預判）：6 萬筆的乾淨段（20×筆數² 約 72 GB）照舊整段送進變點計算、結果照變點切——依列數或記憶體的預判都會紅
    seen = []
```
改成
```
    # 反向（記憶體夠大時不預判）：假的 2 TiB 記憶體上（H7b 的估算算得動），6 萬筆的乾淨段（20×筆數² 約 72 GB）照舊整段
    # 送進變點計算、結果照變點切——依列數的預判會紅
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 2 ** 41)
    seen = []
```

## 7. 行為驗證（第二位檢查者在隔離環境實際操作；port **8395**）

第二位檢查者＝主代理另派、沒參與實作的檢查者；實作者本人不做（前例 A4b：行為驗證由第二位檢查者做，devlog 2026-10-15）。

撰寫時**沒有開瀏覽器**（NOT VERIFIED 於瀏覽器）；下面的「預期」是 §3.2 的程式推出來的文字。看到不同就記下。

### 7.1 隔離、資料與啟動

1. 建 `<V>`（自己暫存區下的**絕對路徑**）。**不得**指向 repo `data/`、不得用相對路徑、不得建 junction／symlink。開始與結束各記一次 `D:\` 根目錄與 repo 根目錄的清單（`D:\tmp`、`D:\inside_tmp.html` 是使用者原有的），結束時比對沒有多出東西。不得在 pytest 以外 import `tests/`。
2. 產生資料（在 repo 根目錄）：`mkdir <V>\speed`；`.venv\Scripts\python.exe docs\handoff\tools\trial_sim\gen_dirty.py <V>\speed --set speed`（得到 `speed_22p_fit.xlsx`、`speed_60p_fit.xlsx`、`speed_8p_100k.xlsx`、`answers.json`；sha256 照 `docs/handoff/tools/trial_sim/README.md` 核對，不同時以當次 `answers.json` 為準）。
3. 啟動腳本照 TF-2 規格 §7.1 第 4 步（`verify_tf2_server.py` 改名 `verify_h7b_server.py`，內容相同：先設 `HEALTH_INDEX_DATA_DIR=<V>\ws`、`HEALTH_INDEX_MODELS_DIR=<V>\models` 再 import `demo_app`，assert 兩者在 `<V>` 下，印 PID、`health_index:`、`frontend:` 與 `demo_data_ready`）。**工作目錄 `<V>`**，`PYTHONPATH="D:/奇美/PIMS資料分析/src;D:/奇美/PIMS資料分析"`（Windows 寫法；`/d/…` 會載入 venv 的 editable 安裝）。背景執行 `"D:/奇美/PIMS資料分析/.venv/Scripts/python.exe" <V>/verify_h7b_server.py <V> 8395`，確認 `health_index:`、`frontend:` 在 repo 裡、`demo_data_ready: False`，記下 PID（`netstat -ano | grep :8395` 核對）。結束時**只停這個 PID**。
4. **看門狗（必做；本批之前同一步會配置 23～39 GB）**：另開背景指令，每 2 秒記一次**這個 PID** 的 `PrivateMemorySize64`、`WorkingSet64` 與全機 `FreePhysicalMemory`，寫 `<V>\evidence\mem.txt`（PowerShell：`Get-Process -Id <PID>`、`Get-CimInstance Win32_OperatingSystem`）。下列任一成立就**只停自己的伺服器 PID**、記「看門狗停止」與秒數：這個 PID 的私有記憶體超過 **8 GB**；全機可用實體記憶體低於 **4 GB**；選資料後 **3 分鐘**沒有出現第②關的結果。看門狗停止＝本批沒做到（停下回報，不能只記下）。看門狗本身結束時也只停它自己。
5. 記這台電腦的實體記憶體：`powershell -c "Get-CimInstance Win32_ComputerSystem | Select TotalPhysicalMemory"`，與（在第 3 步同樣的 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 指向 `<V>` 的環境下）`.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, r'D:\奇美\PIMS資料分析\src'); from health_index.deploy import workspace_datasets as w; print(w._physical_memory_bytes(), w._memory_too_small(29_695), w._memory_too_small(75_581))"`（只讀、不配置）。**預期**（開發機）：第一個數字和 `TotalPhysicalMemory` 相同或相差在 1% 內；`_memory_too_small(29_695)` 是 `None`（S60 照舊算）；`(114249751220, <總量>)`（S22 擋下）。開發機以外的電腦照實記。另記 Windows「設定 → 系統 → 關於」那一行（開發機預期「32.0 GB（31.2 GB 可用）」之類：大字是安裝量，括號裡的「可用」才和黃框的 31.2 GB 對得上；工作管理員右上角也是安裝量），交 A9 決定指南怎麼寫（§10-5）。

### 7.2 操作路徑與預期

1. 瀏覽器開 `http://127.0.0.1:8395/` → 資料管理匯入 `<V>\speed\speed_22p_fit.xlsx`：時間欄「時間」、時區 Asia/Taipei、取樣 60 秒、機台填固定值 `L1`、產品欄「產品」、模式欄「模式」、22 個參數全勾、單位照 `answers.json` 的 `units_by_column`（或全部 `unitless`）→ 保存（約 25～30 秒）。記下這時看門狗的私有記憶體（基準）。
2. 監控設定 → 新增監控製程 → 第①關選這份資料（**計時起點＝選資料那一下**）、參數全選 → 按下一步到第②關（預設「自動建議：穩定優先」）。**預期**：
   - 選資料後幾秒內（記秒數）第②關就有結果；看門狗的私有記憶體比基準多不到 1 GB（記高峰）；電腦沒有變慢。
   - 讀數橘字「目前沒有自動建議的段（原因見下方）」；黃框標題「自動建議算不出來」；內文照 §3.2「畫面上會看到的原文」（列 [0:75581]、75,581 筆、約 106.4 GB、31.2 GB、60%、沒有開始計算、指路句）；小字「系統訊息（回報問題時可附上）：事先估算（沒有開始計算）：20 × 75,581² ＝ 114,249,751,220 位元組；實體記憶體 33,517,477,888 位元組；上限 60%」。**黃框以外沒有英文**。
   - **不通過（停下回報）**：沒有黃框、出現 `Unable to allocate`、記憶體漲超過看門狗門檻、或畫面停住。
3. 改「自動建議：長度優先」→ 同一個黃框。按「重新自動挑選」→ 同一個黃框，記憶體不漲（兩次都只估算）。按「試算加強檢查會不會開」→「試算無法完成：…」同一段白話（沒有英文、不漲記憶體）。
4. 改「進階：自選連續區間」拉到約 [0:21600]（README：前 15 天正常）→ 讀數「已選連續區間 [0:21600]　約 21600 筆」＋期間一行，沒有黃框。不必建模。關掉精靈。
5. （選做，S8）匯入 `speed_8p_100k.xlsx`（同第 1 步、8 個參數）→ 新增監控製程選它 → 第②關同樣黃框，「100,000 筆」「約 186.3 GB」。
6. **不做 S60**（29,695 筆會真的算，峰值約 16.4 GiB，時間沒量；由檢查點 2 §3-2 做，預期與本批之前相同：挑 `[0:1200]`＋黃框「自動建議的結果不可信」，**不出現**本批的說明）。第 7.1 第 5 步的 `_memory_too_small(29_695) is None` 是本批在開發機上的替代核對。
7. 收尾：停伺服器與看門狗（只停自己的 PID）；確認 `data/workspace/catalog.sqlite3` sha256 不變、`data/models` 不存在、`D:\` 與 repo 根目錄清單和開始時相同。

## 8. 文件

### 8.1 操作手冊 `docs/operator_manual.html`（第 1 個 commit；一句）

「挑合格正常資料作基準」那一條（搜尋「出現「自動建議算不出來」（最前面一段連續正常的資料很長、電腦記憶體不夠時會這樣）」，A4b 加的句子）：在那一句（「…回報問題時可附上。」）之後加：
「資料很長、這台電腦算不動時（估計要用的記憶體超過電腦記憶體的 60%），系統不會開始計算，直接出現同一個黃框，寫出這段有幾筆、估計要用多少記憶體、這台電腦有多少；一樣改用「進階：自選連續區間」。」
A8 也在改這個檔：以 A8 commit 後的內容為準，只加這一句。改完確認新句不含 `_BANNED` 的字（`test_line_page_l1.py`）。

### 8.2 試用指南（**交 A9**，本批不改；前例 TF-1～TF-3、A4b）

本批不改 `docs/guides/restricted_network_trial.md`、`docs/guides/deploy_guide.md`。在 devlog「檢查點 2 指南待辦」列下面各點，A9 照 `checkpoints/A9_guide_updates.md` 的條目改（「H7b 選 (a) 且小批完成」那一支）：

1. **U-21**（1.3 第 5 條）：「自動建議算不出來」那句改成兩種情況都寫——電腦真的報錯（A4b），或系統**事先估算**算不動、沒有開始計算（本批；黃框寫筆數、估計要多少記憶體、這台電腦有多少）；刪「畫面停住」；換算句改用本批的門檻（估計要用的記憶體＝20×筆數² 位元組，超過電腦記憶體的 60% 就不算：標 32 GB 的電腦約 3.1 萬筆以上、16 GB 約 2.1～2.2 萬筆以上、8 GB 約 1.5～1.6 萬筆以上就會出現；試用者用天數想：每分鐘一筆時，最前面一段連續正常的資料超過約 15 天（16 GB）、約 11 天（8 GB）、約 22 天（32 GB）；推算，NOT VERIFIED 於開發機以外，§2.2）。「1～3 分鐘」那句照 U-21 原註只用在報錯情況。另加一句：第②關還沒出結果時（正在算），不要再改選法、勾選參數，也不要按「重新自動挑選」、試算、建模——每改一次伺服器就多開始一次計算，記憶體會疊上去（§10-8）。依賴裡的「H7b 沒答時判不通過」改成「H7b 已做（<短雜湊>）」。
2. **U-40**（2.0 表「記憶體」那一列）：刪「也可能畫面停在建模第①關、沒有訊息…超過約〔N〕分鐘…」；改成「記憶體不夠時（估計要用的超過電腦記憶體的 60%）畫面會直接說沒有開始計算、請改用自選連續區間」＋上一點的換算；〔N〕不再需要。
3. **U-56**（5.3）：刪「超過約〔N〕分鐘還停在第①關…照 1.3 第 5 條收拾」；其餘照 U-56。
4. **U-58**（5.3 條件式）：**不加**（U-58 自己寫「H7b 選 (a) 並完成小批時不加」）。
5. **U-79 第 5 點**、**K-16**：「大檔的線『重建基準』時一樣可能停住」改成「重建基準時一樣會出現『自動建議算不出來』的黃框（本批也擋這一條路），改用自選連續區間」；K-16 刪「畫面停在建模第①關、沒有訊息」與「H7b 沒答時判不通過」，改寫成上面的門檻與換算；K-16 仍保留「算得動但很久」的已知限制（§10-3），並加「算的時候不要再改選項」那一句（§10-8）。
6. **U-87 第 3 題**：問句改「建模第②關寫『自動建議算不出來』？」、答案只留「改用自選連續區間；黃框寫了筆數與記憶體；2.0 記憶體」，刪「選了資料之後畫面一直停在第①關沒反應…關掉 start_ui 視窗重開」那半句（若檢查點 2 §3-2 量到 S60 很久，另由 A9 判斷要不要保留「算得動但很久」的出路）。
7. 第 8 章回報問題：黃框下方「系統訊息」現在也可能是中文的估算句，照樣一起附上（A4b-5 那一點的補充）。

### 8.3 檢查點 2 清單（**交主代理／A9**，本批不改 `checkpoints/A9_checkpoint2.md`）

- §3 背景與「準備」第 0 列：H7b 已 commit（<短雜湊>），以本規格 §3.2「畫面上會看到的原文」為預期。
- 3-3（S22）、3-4（S8）：預期改成「事先估算的黃框」（§3.2 原文；記憶體不漲）；(ii)「換頁停住」出現＝**不通過**（§16 第 1 類；`A9_checkpoint2.md` §3「H7b 選 (a) 且小批已 commit」那一點已寫）。
- 3-5a、3-5b、3-6：只有 3-3／3-4 出現 (ii) 時才有意義；照本批應不必做（主代理定）。〔N〕的定義（S60 秒數 × 3）不再用於指南。
- 3-7（大檔的線重建基準）：預期改成同一個黃框、不漲記憶體。
- 3-2（S60）：照舊；**另記到讀數的秒數**（§10-3 的「算得動但很久」）。選 S60 之前記全機 `FreePhysicalMemory` 與分頁檔 `PeakUsage`（`Win32_PageFileUsage`），算的時候記伺服器 PID 的記憶體高峰、算完再讀一次 `PeakUsage`，記有沒有換頁。3-2 換頁＝比例要調低的證據：照 `decisions_log` H7b「調估算的比例」交使用者決定（§11 D2）。3-2 進行中**不要動任何選項**（避免疊兩次計算，§10-8）；不另做「計算中再勾一個參數」的疊加測試——在開發機上會換頁（S60 常駐 6.6 GiB＋另一次峰值 16.4 GiB≈23 GiB），疊加由讀程式推論即可。

### 8.4 devlog 與交接

- devlog `docs/devlog/<實作當天>.md` 一節 `# H7b 自動建議先估算記憶體（大檔算不動就不開始算）`：做了什麼（一段白話）；擇定（§11 D1～D10 各一句）；與規格不同之處（沒有就寫「無」）；測試（新增 5 條；T-A4b-1 改 1 處與 WHY；重複檢查）；驗證（先紅、受影響測試、全套、mypy、變異 M1–M16、行為驗證的秒數與記憶體高峰）；已知限制（§10-3 算得動但很久、§10-2 比總量不比可用、§10-8 同時好幾個計算時 60% 不是上限、§1 批次精靈的 rbf 那一支沒追到）；檢查點 2 指南待辦（§8.2 七點）；G5a 新字串（§4）。devlog 索引與 `docs/index.html` 照 `batch_protocol.md` §7。
- 第 2 個 commit：`docs/handoff/README.md` §2.2 H7b 列狀態改 `✅ <短雜湊>`；`progress_log.md` 加一列；`checkpoint.md` 改寫下一步（A9）；`specs/README.md` 狀態表 H7b 列（審查後由主代理加）最後加「；已實作 `<短雜湊>`」；`pending_decisions.md` H7b 若主代理還沒標「已答」→ 照當時格式標「已答（2026-10-16），已實作 <短雜湊>」，有別人未 commit 的改動就不改、在 `progress_log.md` 註明。

## 9. 風險與禁止事項

- **不得改**：偵測器數學、`_auto_select_golden`、`detect_change_points`、`_auto_failed`、`MANUAL_RANGE_HINT`、`AUTO_FAILED_TITLE`、`frontend/` 任何檔（A8 在改；本批不需要）。
- **不得加套件**（`psutil` 等）：試用包離線安裝，多一個套件就要多帶一個 wheel（Rule 2）。
- **不得在測試裡真的配置大陣列**、不得在行為驗證以外讓伺服器處理大檔；校正係數一律 n ≤ 8,000 或在記憶體上限下跑。
- **不得改成比「可用記憶體」**（§11 D6；T-H7b-5 鎖）、不得加快取（測試靠每次重讀換掉假值；同一個伺服器程序內總量也不會變）。
- 本批不加鎖、不改同時計算的行為（§11 D10）。
- 容易做錯：判斷位置（§3.2 第 5 點）；`e - s` 不是 `len(fr)`（T-H7b-4 鎖）；浮點比較（`0.6 * total` 在邊界上可能差 1，所以用整數 `est * 100 <= 60 * total`）；`sys.platform` 不要改 `os.name`（mypy）；Git Bash 的 `/c/…`、`/d/…` 路徑給 Windows 的 Python 會被當成不存在而退回 editable 安裝（§3.4 第 4 點、§7.1 第 3 步）。
- 行為驗證只停自己的 PID（使用者另有 Python 服務在跑）；HEALTH_INDEX_* 一律用絕對路徑。

## 10. 不確定處（NOT VERIFIED）

1. **20×n² 套到幾萬筆**（審查後：由原始碼確認，幾萬筆未實測）：ruptures 1.1.10 `CostRbf.gram` 依序配置 pdist（4n²）、中位數的暫時複本（4n²，用完就釋放）、`-K`（4n²）、squareform（8n²）、`np.exp`（8n²）；配置 exp 輸出那一刻 K、squareform 結果與輸出同時存在＝**20n²**，算完常駐 8n²（`_gram`）。每個陣列都正比於 n²，沒有依大小切換的分支（修訂者讀 `.venv` 裡的原始碼核對）；n ≤ 8,000 實測吻合（§2.2；另一位審查者用 tracemalloc 只跑到 gram，n＝3,000、6,000 × 參數 8、60：峰值 19.999n²、常駐 8.000n²）。PELT 本身另外的記憶體是每個候選切點存一個小 dict（約 n/jump × 段數個項目），遠小於 n²。係數綁 ruptures 1.1.10、numpy 2.2.6、scipy 1.15.3：試用包 `restricted_network_trial.md` 釘 `ruptures==1.1.10`，但 `requirements.txt`、`pyproject.toml` 只寫 `>=1.1`；升級時要重量。碰到估算 ≤ 60% 卻換頁的情況 → 照實記（筆數、電腦記憶體、記憶體高峰），交主代理考慮調比例（`decisions_log` H7b「調估算的比例：🟡」）。
2. **60% 夠不夠保守**：估算只算**一次**變點計算本身；伺服器程序本身（撰寫時量到光 import 就約 1.56 GiB 私有記憶體，Dash 伺服器載入資料後更多，沒量）、作業系統、瀏覽器、其他程式都沒算進去，而且比的是**總量**不是當下可用量（§11 D6）。開發機 31.2 GB 在門檻上（31,710 筆）峰值 18.7 GiB，留 12.5 GiB 給其他；16 GB 的電腦留約 6.3 GiB；8 GB 的電腦（Windows 讀到 7.4～7.8 GiB，60% 約 4.4～4.7 GiB）只留約 3 GiB 給作業系統、伺服器與瀏覽器——**接近門檻時（約 1.54～1.59 萬筆）建 gram 那幾秒可能短暫變慢（換頁）**，峰值過後常駐量是 8×n²＝總量的 24%。60% 也不保證開發機忙的時候不換頁：撰寫時開發機當下可用只有 13.61 GiB，比 S60 的峰值 16.4 GiB 還小（§11 D2 (1)）。哪台電腦從哪個筆數開始換頁，沒量。另一種規則「比例＋固定保留」（例如 min(60%×總量, 總量−5 GiB)，只影響總量 12.5 GiB 以下的電腦）本批不做，要改交主代理或使用者決定。
3. **算得動但很久**：門檻以下的筆數，變點計算本身可能要很久。撰寫者的兩點（亂數資料、1 個變點：2,000 筆 5.1 秒、4,000 筆 63.1 秒）約 n^3.6 成長；照這樣外推，1.6 萬筆約 2.7 小時、2.27 萬筆約 9.6 小時、3.17 萬筆約 32 小時（只適用這種資料，推算）。ruptures 的 PELT 每次算一段的代價要掃過那段的 gram 子矩陣（段長²），剪枝差時就是這樣成長；自動建議算的「最早一段夠長的穩態乾淨資料」本來就是變點少、剪枝差的情況，真實資料不一定比較快（S60 很快，是因為「變點過密」，A4_result C3）。第②關沒有計算中提示，畫面一樣會看起來停住。本批不處理（H7b 只問記憶體）；檢查點 2 §3-2 記 S60 的秒數；要不要做計算中提示或依時間／筆數的上限，交主代理另開。
4. **其他平台**：`os.sysconf` 那一支沒在任何電腦上跑過（開發機是 Windows）；Linux 容器裡 `SC_PHYS_PAGES` 回的是主機的記憶體、不是容器的上限。試用電腦是 Windows（指南），所以只影響開發者。
5. **GB 的寫法**：以 1024³ 位元組為 1 GB，與 Windows「設定 → 系統 → 關於」**括號裡的「可用」數字**一致（開發機 33,517,477,888 位元組＝31.2 GB，與 `A4_result.md` §6 一致）；同一頁的大字與工作管理員記憶體頁右上角是**安裝量**（開發機 32.0 GB，審查者以 `GetPhysicallyInstalledSystemMemory` 讀到 32.00 GiB）。黃框不寫「可用」二字（會和「當下可用量」混淆，§11 D6、D9）；試用者對數字時看哪裡，交 A9 寫進指南（§7.1 第 5 步記開發機的那一行）。試用電腦上是否對得上，行為驗證只在開發機看。
6. **其他用 rbf 變點的地方**（審查後讀程式）：`detect_change_points` 只在 `_auto_select_golden` 與 `preprocess/features.py` 的 ssd 被呼叫（§2.1）。「比較歷史時段」的資料下拉只有 `demo.available_datasets()`（示範資料），自家資料進不去。批次精靈 `frontend/batch_wizard.py` 的 `suggest_stable_batches` 對每個批次跑 ssd（資料由 `registry.build`，逐批次、P2），自家資料能不能進來、批次會不會大到換頁：**沒追到**（NOT VERIFIED，同 A4b §10-10）。
7. 8 GiB 的退路（§11 D1）只在讀不到時用；Windows 上 `GlobalMemoryStatusEx` 什麼情況會失敗沒查（撰寫時在開發機一次成功）。
8. **同時有好幾個計算時，60% 不是上限**（審查後新增；讀程式推論，沒在瀏覽器上跑）：估算一次只看一個計算。`app.run(debug=False, …)`（`demo_app.py` 最後）用 Flask 預設的多執行緒（flask 3.1.3 `app.py:655` `options.setdefault("threaded", True)`），Dash 也不會停掉伺服器上已經在跑的計算。`_golden_preview` 不留結果（`auto-runs` 只有按「重新自動挑選」才寫），它的 12 個 Input 任一個改變（勾參數、窗長、選法、`policy-refresh`、`wiz-proc`…）就重算一次；它沒有 `running=`，算的時候「重新自動挑選」、試算、建模都還按得到（`_auto_golden`、`_fwer_try`、`_build` 都走到 `auto_golden`）。所以算得動的大檔在算的那幾分鐘裡，試用者再改一個選項，就會有第二個計算同時在跑：每個各自通過 60% 的檢查，加起來可能換頁。開發機上 S60：一個的常駐 6.6 GiB＋另一個的峰值 16.4 GiB≈23 GiB，超過 60%（18.7 GiB）；16 GB 的電腦在 2.27 萬筆時約 3.8＋9.6＝13.4 GiB。另外：有取消勾選部分參數時，同一次 callback 會**依序**算兩次（`resolve_golden_runs` 一次、`fit_plan_preview("auto")` 再一次），記憶體不疊、時間加倍。這個問題在本批之前就有（本批沒有讓它變糟）；本批的處理見 §11 D10。

## 11. 撰寫者的選擇（擇一並寫理由，Rule 7；已經 2 位獨立審查，修訂見文末「審查處理表」）

| # | 擇定 | 理由（與沒選的） |
|---|---|---|
| D1 | **讀法**：Windows 用 `ctypes` 呼叫 `GlobalMemoryStatusEx` 的 `ullTotalPhys`；其他系統用 `os.sysconf("SC_PAGE_SIZE") × os.sysconf("SC_PHYS_PAGES")`；每次重讀、不快取。**讀不到 → 當成 8 GiB**（算得動的最長 16,052 筆），訊息照實寫「讀不到，先當成 8 GB 估算」。 | 專案沒有 `psutil`，試用包離線，加套件要多帶 wheel（Rule 2）；WMI／PowerShell 子程序慢、可能被公司政策擋。讀不到時的三個選法：「不估算」＝回到換頁停住（本批要解的問題）；「一律不算」＝小資料也沒有建議（改到算得動的結果）；「保守假設」＝只在長資料上不算。假設值選 8 GiB 而不是 4 GiB（Windows 11 最低需求，NOT VERIFIED）：伺服器光 import 就約 1.56 GiB（§2.2），4 GiB 的電腦本來就跑不太動這套；8 GiB 是一般辦公電腦的常見下限（NOT VERIFIED）。實際上 Windows 讀不到的機會很小（§10-7），這條主要保護「讀法寫錯」——那由 T-H7b-3、T-H7b-5 鎖。`import ctypes` 失敗（`ImportError`）也走這條退路（審查後補）。 |
| D2 | **門檻**：估算峰值 20×筆數² 位元組 **＞ 實體記憶體總量的 60%** 就不算；剛好等於算得動；用整數比較。 | (1) 下限：開發機上今天算得動的 S60（29,695 筆，峰值 16.4 GiB＝52.6%）不能被擋，否則「算得動時結果逐位不變」在開發機上就破了、檢查點 2 §3-2 的預期也變了 → 比例要 > 52.6%。這個下限是為了**保住開發機上檢查點 1 的結果**（算不算得動依總量判斷），**不保證開發機忙的時候不換頁**：撰寫時開發機當下可用只有 13.61 GiB，比 S60 的峰值還小（§10-2）；檢查點 2 §3-2 記有沒有換頁（§8.3）。(2) 上限：估算只算變點計算本身，伺服器、作業系統、瀏覽器都要留空間（§10-2）；70～80% 在 16 GB 的電腦上只留 3～5 GiB，峰值時幾乎一定換頁。(3) 60% 是滿足 (1) 的最小整數成數，S60 還有約 14% 的餘裕。50% 會擋掉 S60（不選）。依據是推算與開發機一台的數字（NOT VERIFIED，§10-2）；**60% 是撰寫者選的數字**，使用者同意的是「超過一定比例就不算」、「只在算不動的電腦上改變行為」（`pending_decisions.md` H7b (a)）；60% 也會擋掉一部分其實不會換頁的資料（例如 32 GB 的電腦約 3.2～3.4 萬筆，推算）。所以**要告知使用者**（審查後由「可另告知」改）：主代理在 commit 前或併在 H7b 完成回報裡，用白話說「每分鐘一筆的資料，最前面一段連續正常的資料超過約 15 天（16 GB 電腦）或約 11 天（8 GB 電腦）就不會有自動建議、要自選區間；11 月試用電腦的記憶體多大還不知道」，並問比例要不要調。係數 20 用峰值不用常駐的 8：換頁就發生在峰值那幾秒（A4b 行為驗證：配置當下就開始要 23～39 GB）。 |
| D3 | **判斷放在後端** `workspace_datasets.auto_golden`：整段建議的 `return` 之後、`x = …` 與 `try` 之前；沿用 A4b 的 `AutoSuggestFailed`（`memory=True`）與 `MANUAL_RANGE_HINT`，新增 `_auto_refused` 寫白話（筆數、估計要多少、這台電腦有多少、所以沒有開始算）；`detail` 放中文估算式（第②關「系統訊息」小字照舊顯示它）。**不改 `frontend/`**。 | 第②關、第①關選資料、重新自動挑選、試算、建模、重建基準全部經 `auto_golden`（§2.1），放這裡一次擋全部；估算的筆數正好是送進變點計算的 `e - s`。放在畫面層要改 3～4 個 callback，且 A8 正在改 `demo_app.py`（衝突）。不重用 `_auto_failed`：它說「計算時出錯／需要的記憶體超過這台電腦能用的」，這裡是「沒有開始計算」，混用會讓回報分不出是哪一種。`detail` 不留空：小字是「回報問題時可附上」，估算式就是回報要的資訊。 |
| D4 | **第①關選資料就開始算的那一支**：不另外改，靠 D3 擋到；由 T-H7b-1 直接呼叫 `_golden_preview`（就是那一支 callback）鎖住。 | 那一支是 `_golden_preview` → `resolve_golden_runs` → `golden_arg_from_spec` → `auto_golden`（§2.1），判斷在 `auto_golden` 裡、配置大陣列之前，所以不會換頁；估算前做的事（讀快取的資料、`clean_runs`）都和筆數成正比，10 萬筆約零點幾秒（NOT VERIFIED 於瀏覽器，§7.2 第 2 步記秒數）。 |
| D5 | **「重新自動挑選」失敗算兩次：不修**。 | 被估算擋下時兩次都只做估算（不配置大陣列，幾乎不花時間）；真的報錯（A4b）時第一個大陣列就配置失敗，也很快。還會算兩次的只剩「估算說算得動、算到後面才出錯」，很少見。修要改 `_auto_golden` 與 `_golden_preview`（`auto-runs` 多存一個失敗欄位），A8 正在改同一個檔（Rule 3）。 |
| D6 | **比總量，不比當下可用量**。 | A4b D1(2)：可用量隨當下開了什麼程式變，同一份資料有時有建議、有時沒有，回報難重現；總量在同一台電腦上固定、結果可重現。代價寫在 §10-2。審查後由 T-H7b-5 鎖（假的 kernel32 讓總量、可用量、分頁檔各給不同的值）。 |
| D7 | **不在設定或畫面提供調整**（比例、係數、退路都是程式常數）。 | Rule 2：試用階段沒有人需要調；多一個設定就多一個要驗證、要寫進指南的東西。現場真的需要不同比例 → 改常數（＋T-H7b-1 的邊界值）另開小批，`decisions_log` H7b 已記「調估算的比例：🟡」。 |
| D8 | **測試**：monkeypatch 假的實體記憶體與退路值、小筆數（600、500、200），變點計算換成只記筆數的假函式；邊界用 11,999,999／12,000,000 位元組（600 筆）與 16,052／16,053 筆（8 GiB 退路）；乾淨段比整份短（T-H7b-4，換掉 `clean_runs`）；一條真的讀這台電腦（只讀）；一條用假的 kernel32 鎖「讀總量」（T-H7b-5，只在 Windows）。 | Rule 9：拿掉預判（M1）、比例或係數寫錯（M2～M5、M7）、讀不到時的退路錯（M6、M11、M12）、讀法壞掉（M10）、讀成可用量（M15）、估算用整份筆數（M16）都會紅（§5.4 實跑）；不配置任何大陣列，開發機不會換頁。T-H7b-5 不用「配置 64 MiB 前後讀兩次、總量要相同」的寫法（另一位審查者的提議）：那要靠當下可用量真的變動，不確定；假的 kernel32 是確定性的。 |
| D9 | **畫面的 GB＝1024³ 位元組**，小數一位；黃框寫「這台電腦記憶體（31.2 GB）」，不加「可用」二字。 | 1024³ 的寫法與 Windows「設定 → 系統 → 關於」括號裡的「可用」數字一致（開發機 31.2 GB 對得上）；同一頁的大字與工作管理員右上角是安裝量（32.0 GB），會差一點（§10-5，審查後更正：原稿誤寫「工作管理員也一致」）。不照審查者的提議寫成「Windows 可用 31.2 GB」：「可用」容易被讀成「當下還空著多少」，正好是 D6 刻意不用的量；看哪裡對數字交 A9 寫進指南。`detail` 寫完整位元組數，回報時不會有單位誤會。 |
| D10 | **同時有好幾個計算（§10-8）：本批不改程式**，只在 §10-8 記風險、指南（§8.2 U-21、K-16）提醒「第②關還沒出結果時不要再改選項或按鈕」、檢查點 2 §3-2 進行中不動選項。（審查後新增；兩位審查者一位建議不改程式交主代理，一位提了「加鎖」與「只改文件」兩案交擇一。） | 沒選「在 `auto_golden` 加模組層級的鎖、讓變點計算排隊」：(1) 使用者的裁決只問單次估算，這個問題在本批之前就有、本批沒有讓它變糟（Rule 2、Rule 3）；(2) 鎖是整個伺服器共用的：一條線的大檔在算（S60 級的資料、或 §10-3 那種要算幾小時的），另一條線的第②關、試算、建模也會跟著靜靜等，沒有計算中提示，看起來就是停住——這是新的毛病，最多 10 條線的現場比單機示範更容易碰到；(3) 排隊的計算不會被取消，試用者連改三次就要排三次，總時間照樣疊；(4) 要加雙執行緒測試，時序測試比本批其他測試脆。真正的解法要一起考慮計算中提示、取消或「同一份資料算過就重用」，與 §10-3 合併，交主代理決定要不要另開小批。 |

## 審查處理表（2026-10-16；審查者甲＝可施工性與引用核對、審查者乙＝門檻依據與測試意圖；修訂者沒參與撰寫與審查）

| # | 審查者 | 嚴重度 | 題目 | 處理 | 改了哪裡／不採用的理由 |
|---|---|---|---|---|---|
| 1 | 甲 | must | §3.3：T-A4b-1 改完、程式還沒改時「仍綠」是錯的 | 採用 | 實際紅在 `monkeypatch.setattr` 的 `AttributeError`（`raising=True`）。§3.3 併入 §3.1（第 2、3 點），§3.3 改寫成三種狀態；寫明不准改用 `raising=False`。修訂者實跑：6 failed、5 passed，紅法全是 `AttributeError`。 |
| 2 | 甲 | should | M15（讀成可用記憶體）其實可用假 kernel32 鎖住 | 採用 | 新增 T-H7b-5（獨立一條、非 Windows skipped；不併進 T-H7b-3，因為真的讀那一條所有平台都要跑）。假函式先斷言 `dwLength`，再把總量／可用量／分頁檔寫成 111／7／222 GiB。§5.2、§5.3、§5.4（M10、M15、新增 M17 分頁檔都由它抓到）、§3.4 第 5 點 (c) 留著當雙重保險、§9、§11 D6、D8。 |
| 3 | 甲 | should | 估算用 `e - s` 不是 `len(fr)`：沒有測試 | 採用 | 新增 T-H7b-4（獨立一條，不塞進已經很長的 T-H7b-1）：`clean_runs` 換成 `[(100, 600)]`、假記憶體 10,000,000，斷言變點計算收到 500 筆。§3.2 第 5 點、§5.4 M16、§9。 |
| 4 | 甲 | should | §10-2 漏了：同時跑好幾次計算時 60% 不是上限 | 採用（不改程式） | §10-8 新增（NOT VERIFIED，讀程式推論）、§1 新增一列、§11 D10、§8.2 U-21／K-16 加提醒、§8.3 3-2 進行中不動選項。**不採用**「檢查點 2 §3-2 另記：計算中再勾一個參數，記憶體會不會疊上去」：在開發機上故意疊加會換頁（S60 常駐 6.6＋峰值 16.4≈23 GiB），正是本批要避免的；疊加由讀程式就能推出。 |
| 5 | 甲 | should | 60% 對試用電腦的影響要白話告訴使用者 | 採用 | §11 D2 由「可另告知」改「要告知」，寫好白話句（每分鐘一筆，約 15 天／16 GB、約 11 天／8 GB；11 月試用電腦記憶體未知；問比例要不要調）。審查者寫「約 16 天」是用 16 GiB 算；標 16 GB 的電腦 Windows 讀到的較少（15.7 GiB → 22,488 筆≈15.6 天），所以寫「約 15 天」。由主代理在 commit 前或完成回報裡告知。 |
| 6 | 甲 | minor | §10-1、§10-6 可讀程式定案；§2.1 補「建立候選」 | 採用（§10-6 部分） | §10-1 改寫（修訂者讀 `.venv` 的 ruptures 1.1.10 `costrbf.py` 核對 4＋4＋4＋8＋8 的配置順序）；§2.1 加「不會算變點」一點（修訂者 `git grep` 核對 `detect_change_points` 只有兩處呼叫）。§10-6：「比較歷史時段」照審查者定案；但修訂者另外發現 `frontend/batch_wizard.py` 的 `suggest_stable_batches` 也跑 ssd，資料來源沒追到，仍標 NOT VERIFIED。 |
| 7 | 甲 | minor | 實作者仍得自己決定的三處 | 採用 | (a) §3.4 第 3 點：mypy 有淨新增就停下回報，不加 `type: ignore`；(b) §7 開頭寫明第二位檢查者＝主代理另派（前例 A4b）；(c) §10-5、§7.1 第 5 步記「設定 → 關於」那一行，交 A9。 |
| 8 | 乙 | should | 兩個自動建議同時在算時 60% 不夠；(a) 加鎖或 (b) 只改文件，擇一 | 擇 (b) | 理由見 §11 D10：裁決只問單次估算、問題本批之前就有；鎖是全伺服器共用，一條線的大檔在算時別條線的第②關、試算、建模也會靜靜等（最多 10 條線的現場更容易碰到）；排隊不取消，總時間照疊；雙執行緒測試脆。(b) 的文件部分全做（同 #4）。加鎖或其他解法交主代理另開。 |
| 9 | 乙 | should | M15 可用「配置 64 MiB 前後讀兩次、總量要相同」鎖住 | 目的採用、寫法不採用 | 用 #2 的假 kernel32：確定性；乙的寫法要靠當下可用量真的變動，結果不確定。重複的測試不另加（測試範圍規則）。 |
| 10 | 乙 | should | `e - s` 沒有測試鎖住 | 採用（與 #3 合併） | 數字與 #3 相同（`[(100, 600)]`、10,000,000 位元組）。 |
| 11 | 乙 | should | D2 的下限「S60 算得動」不是安全依據 | 採用 | §11 D2 (1) 改寫成「保住開發機上檢查點 1 的結果，不保證開發機忙的時候不換頁」；§10-2 補同一點；§8.3 3-2 加記 `FreePhysicalMemory`、分頁檔 `PeakUsage`、記憶體高峰與有沒有換頁，換頁＝比例要調低的證據、交使用者。 |
| 12 | 乙 | minor | 20×n² 可由原始碼推出 | 採用（與 #6 合併） | §10-1、§2.2；`CPD_BYTES_PER_ROW2` 的註解補 numpy 2.2.6、scipy 1.15.3 與「升級要重量」（修訂者核對 `.venv` 的版本）。 |
| 13 | 乙 | minor | 讀不到記憶體時 `ImportError` 沒接住 | 採用 | §3.2 第 3 點 `except (AttributeError, ImportError, OSError, ValueError)`、錯誤處理說明、§11 D1。 |
| 14 | 乙 | minor | 8 GB 電腦的餘裕 | 採用（只改文件） | §10-2 寫明「接近門檻時建 gram 那幾秒可能短暫變慢」；「比例＋固定保留」是另一種規則，本批不做，交主代理或使用者。 |
| 15 | 乙 | minor | 算得動但可能要幾小時 | 採用（只改文件） | §10-3、§1 那一列補外推（約 n^3.6：1.6 萬筆約 2.7 小時、2.27 萬筆約 9.6 小時、3.17 萬筆約 32 小時；修訂者重算，推算、NOT VERIFIED）與「穩態長段剪枝差」；交主代理考慮另開。 |
| 16 | 乙 | minor | GB 數字與指南換算、讀不到時的句子 | 採用（訊息加「可用」二字除外） | (1) §11 D9、§10-5 更正：與「設定 → 關於」括號裡的「可用」一致，工作管理員右上角是安裝量。**不採用**把黃框改成「Windows 可用 31.2 GB」：「可用」容易被讀成「當下還空著多少」，正是 D6 刻意不用的量；看哪裡對數字交 A9 寫進指南。(2) §8.2 U-21、§2.2 換算改成「32 GB 約 3.1 萬、16 GB 約 2.1～2.2 萬、8 GB 約 1.5～1.6 萬筆」並附天數。(3) 讀不到時改成「先當成 8 GB 估算，超過 8 GB 的 60%」（§3.2 第 3 點；T-H7b-2 只斷言「讀不到」，修訂後實跑綠；M11 的變異照新句子改寫後仍被抓到）。 |

**對帳（撰寫者漏的／錯的）**：錯的——§3.3「改程式前仍綠」、§11 D9「與工作管理員一致」、§5.4「M15 與 `len(fr)` 測試抓不到」（其實抓得到）。漏的——同時有好幾個計算（§10-8）、`ImportError`、開發機忙時 S60 本身就可能換頁（D2 措辭）、算得動但可能要幾小時的量級（§10-3）、批次精靈的 ssd（§10-6）。審查者的數字修訂者重算過（門檻筆數、天數、時間外推、S60 常駐 6.6 GiB；乙寫的 7.05 GiB 與 23.5 GiB 修訂者算不出來，採 8×29,695²＝6.6 GiB、合計約 23 GiB）。

**仍 NOT VERIFIED**：§10-1 幾萬筆實測、§10-2 哪台電腦從哪個筆數開始換頁、§10-3 真實資料要算多久、§10-4 非 Windows 讀法、§10-5 試用電腦上的 GB 數字、§10-6 批次精靈那一支、§10-7 讀取失敗的情況、§10-8 同時計算（讀程式推論）、mypy、瀏覽器行為驗證（§7）、`test_ui_common_g1.py`／`test_workbench_ui.py`（§5.5）。
