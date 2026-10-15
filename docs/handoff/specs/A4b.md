# A4b 檢查點 1 補修（自動建議算不出來時指路、第①關不閃紅字、檢查計算中、英文警告、勾選提示）：實作規格

> **狀態：已審（2 位獨立審查＋修訂，處理 17 點）。** 依 `CLAUDE.md`「審核獨立性」與裁決 7（新問題開小批：施工圖＋2 位獨立審查），已經 2 位沒參與撰寫的審查者重推；修訂者逐條查證後修改，處理結果見文末「審查處理表」。`specs/README.md` 狀態表那一列由主代理加。
>
> 撰寫者已在暫存複本（`git archive d560b8c` 的 `src`／`frontend`／`tests`／`tools`，不含 `data/`、`docs/`；程式與 `324026c` 相同）照 §3 試作一遍：新測試檔 6 條在**未改的複本上 6 紅**（紅在 §3.1 列的那幾句）、試作後 6 綠；變異 M1–M19 全被抓到（§5.4）；18 個受影響測試檔（§3.6 第 2 點）在未改與試作的複本上失敗的集合相同（21 條失敗＋8 個錯誤，都是複本缺 `data/tep`、`docs/` 的那些），只有試作複本多 1 條 `test_data_workspace.py::test_concurrent_import_has_one_visible_snapshot`——兩個複本同時跑、搶 CPU 時出現，單獨重跑 3 次都通過，本批沒碰它測的程式（§10-8）。**沒有**跑全套、mypy、瀏覽器（NOT VERIFIED，實作者照 §3.6、§7 做）。審查者之一另照 §3 在 `324026c` 的暫存複本重現：6 紅→6 綠、畫面文字與 §3.4 一致、峰值 20.0×n²、`_ArrayMemoryError` 是 `MemoryError` 子類。
>
> **修訂後與上面不同之處**（審查處理表）：`_auto_failed` 的措辭、`_golden_preview` 只存字串、`confirm_missing_text` 後半句、`gm-auto` 說明句改了字；N6 改成**不鎖整頁**（§11 D9，既有測試 T-K4 改 1 處期望值）；T-A4b-1、T-A4b-4、T-A4b-6 加了斷言。修訂者在未改的程式（`d560b8c` 暫存複本）上實跑過：T-A4b-1 新加的 6 萬筆反向段落（單獨跑、接在 600 筆與 `_wizard` 之後跑都通過；匯入約 2.3 秒、選段 0.3 秒，選段＝前 30,000 筆、變點計算收到 60,000 筆）與 T-A4b-6 的送出偵測（未改的程式記到 1 次送出，修好後應為 0 次）。**修訂後的整個測試檔、措辭改過的畫面文字、新增變異 M5b、M20、M21 都沒有重跑（NOT VERIFIED）**——實作者照 §3.1、§5.4 跑；跟本規格的預期不同 → 停下回報。
>
> 照這份做就好，不必自己重新決定做法。本批**沒有設計檔**（檢查點 1 之後插入的小批），本規格就是設計。照做不下去（程式已變、規格有誤、NOT VERIFIED 的前提不成立）：**停下**，在 `docs/handoff/progress_log.md` 記原因並問使用者。

## 0. 依據

| 項目 | 內容 |
|---|---|
| 依據 commit | `d560b8c`（程式 `324026c`；`324026c..d560b8c` 只改文件）。**A5（R1.1.2.3-a 資料停送）會先 commit；動工前照 `specs/README.md` 使用規則 2 核對**（§3.0）。撰寫時 A5 在工作樹改 `frontend/demo_app.py`（`_live_result`）、`frontend/workbench.py`（`overview`）、`frontend/fleet.py`、`monitor.py`，**和本批要改的函式不重疊**，但會讓 `demo_app.py` 的行號往後移約 6 行：下文「檔案:行」以 `324026c` 為準，**一律以函式名定位**。 |
| 動工時機 | A5 之後（主代理擇定：插一個小批 A4b）。先做 §3.0。 |
| 設計來源 | `docs/handoff/checkpoints/A4_result.md`：§5 N1、N5、N6、N7、N8、N15；§6 速度數字（「用原模型檢查」114～216 秒）；§11.3「N1 截圖上同時顯示綠字…（同 N8）」；§11.4「N1 的白話說法」（條件是最早一段連續正常資料的列數，不是檔案總列數）。`docs/handoff/specs/TF-2.md` §3.5(3)（`AUTO_UNTRUSTED_TITLE`／`AUTO_UNTRUSTED_TEXT`）、§3.8(2)（黃框＋「系統訊息（回報問題時可附上）」小字的寫法）。畫面流程定稿 G1 §1.1（計算中提示與鎖定：`wb.busy_controls`、`BUSY_LABELS`）。 |
| 使用者裁決 | 2026-10-14 晚間裁決第 2 點（H7 自動選段**先不改**，檢查點 1 實測後再定；`pending_decisions.md` H7）→ 本批**不改自動選段的算法與結果**。裁決 7（新問題開小批：施工圖＋2 位審查）。 |
| 主代理擇定的範圍 | N1（主項：自動建議遇到記憶體不足或其他計算失敗時白話說明並指路「進階：自選連續區間」，沿用 TF-2 黃框與指路句；要不要依列數預判由施工圖擇一 → §11 D1）、N5、N6、N7、N8、N15。N5 主代理判為外觀。N8：撰寫者對程式核對，那一句**不是** TF-2 改過的區塊（`git blame`：`a1833772`，2026-09-26），屬第 2 類（新問題），併入本批。 |
| 相依批次 | 已完成：TF-2（`090d65e`，第②關黃框、`_period_line`、`auto-runs` 依資料集區分）、TF-3（`324026c`）。A5（先 commit，不重疊）。**排在後面、會碰到本批的**：檢查點 2（指南照本批畫面改，§8.2）；UI-G5a（新字串盤點，§8.3）；TF-4 或 UI-W（N14、N18 等不在本批）。 |
| 待使用者裁決 | **不擋本批動工**，交主代理併入 H7 問句問使用者：要不要「依這台電腦的實體記憶體總量，預判太長就先不算、直接請人改用自選連續區間」（§11 D1、§10-2；會在算得出來但較慢的電腦上改變結果，屬 H7）。本批照 D1 只攔截。N6 改成照使用者選擇 #3（超過 1 分鐘的計算不鎖整頁）做（§11 D9），**不需要**另外裁決。 |
| 預估改動檔案 | 程式：`src/health_index/deploy/workspace_datasets.py`（常數 `MANUAL_RANGE_HINT`、例外類別 `AutoSuggestFailed`、`_auto_failed`、`auto_golden` 一處 `try`）、`frontend/workbench.py`（常數 `AUTO_FAILED_TITLE`、`BUSY_LABELS["data_check"]` 一行（時間與 `page_lock`）、`_has_cjk`、`acceptance_card` 兩處）、`frontend/demo_app.py`（`_initial_dataset`、`_wizard_view` 兩處、`_golden_preview` 四處）、`frontend/data_workspace.py`（常數 `CONFIRM_LABEL`、`EVAL_BUSY_TEXT`、`confirm_missing_text`、`layout` 兩處、`evaluate` 的 `running` 與一個檢查）。測試：新檔 `tests/test_a4b_checkpoint1_fixes.py`（6 條）；既有測試改 1 處期望值（`test_ui_common_g1.py::test_tk4_…` 的 `long_ops` 加 `data_check`，§6、§11 D9），其餘不改。文件：`docs/operator_manual.html`（4 處）、試用指南（留到檢查點 2，§8.2）、devlog、`docs/index.html`（工具重產）。**不動**：`src/health_index/detectors/`、`preprocess/segment.py`、`adapters/dataframe.py`（`_auto_select_golden` 與警告字面）、`config.py`、`acceptance.py`（`warnings` 的內容）、`deploy/data_workspace.py`（`score_snapshot` 的訊息）、`demo.py`、`demo_app._build`、`demo_app._fwer_try`、`demo_app._auto_golden`、`demo_app._wiz_bind`／`_wiz_source`、`data_workspace.reset_confirmation`、`interface.py`。 |

---

## 1. 目標與不做的事

**白話目標**：檢查點 1 照預設操作時，有一步會卡住、幾處看了會誤會。本批讓畫面講清楚、指對路，**不改任何計算結果**：

- **N1**：最前面一段連續正常的資料很長（實測 7.5 萬、10 萬列）時，建模精靈第②關照預設的「自動建議」算不出來（電腦記憶體不夠），畫面只有一串英文 `Unable to allocate 21.3 GiB…`。改成黃框「自動建議算不出來」＋白話說明是哪一段、為什麼，並指路「進階：自選連續區間」（與 TF-2「結果不可信」黃框同一句）；英文原文縮成「系統訊息（回報問題時可附上）」小字。按「試算加強檢查會不會開」或「建立模型」時也是同一段白話。記憶體以外的計算失敗同樣白話＋指路。
- **N5**：沒有示範資料時，精靈第①關不再一開頭閃出 TEP 紅字「無法載入資料集…請下載」。
- **N6**：「用所選模型檢查」大檔要算 2～4 分鐘：算的時候藏起上一次的訊息（例如「檢查未完成」）、按鈕下方寫「正在用所選模型檢查…約要 2～4 分鐘」、這個工具的整組欄位與按鈕、上方「選擇資料版本」暫時停用；頂端的計算中提示寫出實測時間，並照 G1 長計算的規則**不鎖整頁**（頂端寫「可以先到其他頁，算完回來看結果。」，§11 D9）。
- **N7**：驗收卡不再直接列出計算套件的英文警告（例如 24 行 `Determinant has increased; this should not happen…`），收進卡片最下方既有的「技術細節」；系統自己寫的中文提醒照舊。
- **N8**：選自動建議時固定顯示的綠字「系統已提出平穩候選段。…」改成不論有沒有建議都成立的灰字說明；「目前沒有自動建議的段（原因見下方）」改橘字。
- **N15**：「用原模型檢查」沒勾「已核對…」時，訊息直接說「請勾選「已核對…」…改過機台、產品、參數對應或單位、取樣間隔、視窗起算時間，或換了模型／資料版本之後，這個勾選會自動清掉，要重新勾選」；姓名或依據也沒填時一起講。沒勾就不送出。

偵測器數學、自動選段的算法與結果、驗收與啟用關卡、勾選被清掉的規則**都不改**（Rule 5、H7）。

**本批不做（留給誰）**：

| 項目 | 原因／去向 |
|---|---|
| 改自動選段的算法（例如長段先降採樣、改成不用 rbf、改挑「最早一整段」） | H7 先不改（使用者 2026-10-14 晚間裁決第 2 點）；A4_result §2 的 H7 問句還沒問使用者。 |
| 計算前依列數、可用記憶體或實體記憶體總量**預判**「太長、算不動」而不算 | **不做（擇定，§11 D1）**：會改到算得出來時的結果（H7 範圍）。依實體記憶體總量預判列為選項，交主代理併 H7 問使用者（§0「待使用者裁決」）；估算式已量好（§10-2）。 |
| 候選比較頁黃框「…的計算提示」把同一類 sklearn 英文警告直接接在一起顯示（`frontend/candidate_workspace.py` `wb.notice(label + ' 的計算提示', '；'.join(state['warnings']), 'warning')`；原文來自 `deploy/candidate_workspace.py`、`fwer_rule.py`） | 不在檢查點 1 照預設的路徑上（主代理範圍只有驗收卡）→ TF-4／UI-W；devlog 已知限制列出。 |
| `_auto_golden`（按「重新自動挑選」）失敗時把例外吞掉、`_golden_preview` 再算一次 | 既有寫法（TF-2 也沒改）。記憶體不足時第一個大陣列就配置失敗，多算一次很快；不改（Rule 3）。 |
| 示範資料（TEP）的自動建議 | 不經 `auto_golden`，資料量固定、算得出來；不改。 |
| 其他用到 rbf 變點偵測的地方（`preprocess/features.py` 的 `ssd`，資料分析「比較歷史時段」的穩態偵測） | 同一個記憶體來源，但不在檢查點 1 照預設的路徑上；大檔會不會出錯沒查（§10-10）。 |
| 精靈第①關「資料從哪裡來？」沒有示範資料時開頭 2～3 秒先顯示「示範資料」再跳成「資料管理裡的資料版本」 | 不是紅字、不會讓人去下載；TF-2 §3.7(2) 寫明 `wiz-source` 初始值不改（§11 D4）。列已知限制。 |
| 產線頁第一次載入 2～3.6 分鐘（A4 §4 第 4 題）、自動監控第一輪超過預算（N11） | 主代理另問使用者／檢查點 2 量。 |
| N2～N4、N9～N14、N16～N19 | 不在本批（主代理分類）。 |
| 「已核對…」勾選被清掉的規則（`reset_confirmation`） | 刻意的（改了核對對象就要重核）；只改沒勾時的說法。 |

---

## 2. 現況（`324026c`）

### 2.1 N1：自動建議的記憶體

- `src/health_index/preprocess/segment.py:40` `detect_change_points(X, *, penalty=None, n_bkps=None, config=DEFAULT)`：`rpt.Pelt(model="rbf", min_size=…).fit(xs).predict(pen=…)`。ruptures 1.1.10（`.venv`）的 `CostRbf.gram` 先用 `scipy.spatial.distance.pdist` 算 n(n−1)/2 個兩兩距離（float64，約 4n² 位元組；S22 的 `shape (2856205990,)`＝75,581×75,580÷2，就是這個陣列），再取中位數（複製一份）、`squareform` 成 n×n、取 `exp`。**撰寫時實測**（`tracemalloc`，n＝2,000、4,000、6,000，8 個參數）：**峰值 20.00×n² 位元組、計算期間常駐 8.00×n² 位元組**，三個 n 都一樣。換算：n＝29,695（S60）峰值約 16.4 GiB（開發機 31.2 GB 算得出來，A4 §5）；n＝75,581 第一個 21.3 GiB 的陣列就配置失敗。numpy 2.2.6 的配置失敗是 `numpy._core._exceptions._ArrayMemoryError`，**`MemoryError` 的子類**（撰寫時實測）。
- `src/health_index/adapters/dataframe.py:25` `_auto_select_golden(...)`：`:79` `bkps = detect_change_points(X, config=config)`。
- `src/health_index/deploy/workspace_datasets.py:563` `auto_golden(name, prefer, *, window=None, features=None)`：找**最早**一段長度 ≥ `need`、每個勾選參數都有變化的乾淨連續區段 `(s, e)`；`e - s < 2*need` 時整段建議、不算變點；否則 `:595-598` 在 `warnings.catch_warnings` 裡呼叫 `_auto_select_golden(x, …)`，`x` 是這一整段（n＝e−s）。例外原樣往外丟。
- 呼叫端（都經 `demo.golden_arg_from_spec`，`demo.py:120`）與畫面：
  - 第②關 `frontend/demo_app.py:1651` `_golden_preview`：`:1693-1696` `except Exception as exc:` → 自家資料 `note = f"無法自動建議：{exc}"`（棕色小字）；`:1699-1700` 讀數「目前沒有自動建議的段（原因見下方）」。讀數區 `golden-readout`（`:614`）整區是綠字（`color: _OK`）。**這就是檢查點 1 看到的畫面**（`walk-g3\SP_S22_auto_suggest_memory_error.jpg`）。
  - 「重新自動挑選」`demo_app.py:1755` `_auto_golden`：`except Exception:` → `runs=[]`（吞掉），之後 `_golden_preview` 因為 `runs` 空的再算一次、顯示同一句。
  - 「試算加強檢查會不會開」`demo_app.py:1779` `_fwer_try` → `demo.fwer_preview` → `except Exception as exc:` → 「試算無法完成：{exc}」（英文）。
  - 「建立模型」`demo_app.py:1885` `_build` → `demo.own_data_block`（在建立產線之前）→ `except Exception as e:` → 「❌ 建模失敗：{e}」（英文；沒有建產線）。
- TF-2 的寫法（要沿用）：`frontend/workbench.py:780-783` `AUTO_UNTRUSTED_TITLE = "自動建議的結果不可信"`、`AUTO_UNTRUSTED_TEXT = ("系統的自動建議沒有把握，…不能啟用。" "請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。")`（T-TF2-1 逐字鎖）；`_golden_preview` `:1720-1722` `html.Div([wb.notice(TITLE, TEXT, "warning"), html.Small(f"系統訊息（回報問題時可附上）：{untrusted}", className="pg-help")])`。

### 2.2 N5：第①關的 TEP 紅字

- `demo_app.py:539`（`_wizard_view` 裡）`dcc.Dropdown(id="dataset", clearable=False, value="tep_tp", …)`。版面在 import 時建好。
- `demo_app.py:1330` `_on_dataset(name, options=None)`（**沒有** `prevent_initial_call`：一開程式就跑）：`:1344-1349` 讀不到 → `html.Span(f"無法載入資料集：{e}", style={"color": _BAD})`。沒有 TEP 檔時 `e` 是「TEP 資料未就緒…請自…下載」。
- 進精靈：`_wiz_bind`（`:1110`，TF-2 (d)：`demo.demo_data_ready()` 為假時把 `wiz-source` 改成 `"workspace"`、`dataset.value` 是 `no_update`）→ `_wiz_source`（`:1153`，G2 V8：新增產線把 `dataset` 清成 `None`）→ `_on_dataset(None, options)` 寫「請在上方下拉選單選擇這條新產線要用的資料…」（棕字）。這一串完成前（2～3 秒），畫面上還是開程式時那句紅字（N5）。
- `demo.demo_data_ready()`（`demo.py:54`，TF-2 (d)）只看 `tep.DEFAULT_DIR` 的三個 `.mat` 在不在。

### 2.3 N6：「用所選模型檢查」計算中

- `frontend/data_workspace.py:573-576`：`dcc.Checklist(id='dm-confirm', options=[{'label': '已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點', …}])`、`wb.button('用所選模型檢查', 'dm-evaluate', primary=True)`、`html.Div(id='dm-eval-message', role='status')`，外層 `html.Fieldset([...], id='dm-eval-fields', className='dm-fieldset')`。
- `:1120-1141` `evaluate(n, snapshot_id, model_id, info, rows, machine, product, cadence, anchor, actor, note, confirmed)`：`running=wb.busy_controls('data_check')`；輸出 `dm-eval-message.children` 等 5 個；失敗 `wb.notice('檢查未完成', str(exc), 'warning')`。
- 計算中提示（G1 §1.1）：`workbench.py:450` `BUSY_LABELS["data_check"] = ("檢查這份資料", None, True)`（`True`＝整頁鎖）；`demo_app.py:3733` `_BUSY_JS` 在頂端 `#ui-busy-message` 寫「正在檢查這份資料… 已等 N 秒。完成後即可繼續操作。」並把 `#pg-controls` 設 `inert`。**檢查點 1 三組描述不一致**（G2：沒有轉圈、按鈕照常能按、還留著紅字；G1、G3：只有分頁標題「Updating…」或轉圈；A4 §9）——頂端提示到底有沒有出現沒人確認過（§10-3）。舊訊息一定還在（`dm-eval-message` 要等這次算完才被新輸出蓋掉）。
- 同檔前例：`save_snapshot`（`:969`）`running=wb.busy_controls('save_snapshot') + [(Output('dm-import-fields', 'disabled'), True, False)]`。Dash 4.4.1 把 `running` 存成 `{"running": {"元件.屬性": 開始值}, "runningOff": {"元件.屬性": 結束值}}`（`dash/_callback.py:748-750`）。

### 2.4 N7：驗收卡的英文警告

- `src/health_index/deploy/acceptance.py:419-427` `_score_group` 收評分時的 `RuntimeWarning` 原文；`:454` 併入建模時加強檢查校準的警告；`:556` 去重後存成 `acc["warnings"]`。sklearn 的 `Determinant has increased; this should not happen: log(det) > log(previous_det) (…)` 每則數字不同，所以去重後仍有 24 則（G2）。
- `frontend/workbench.py:1583` `acceptance_card(acc, criteria)`：`:1664-1665` `for note in acc.get("warnings") or []: parts.append(html.Div(note, style=small_font))`——全部攤在主畫面。卡片最後 `:1745-1748` 已有 `html.Details([html.Summary("技術細節", …), html.Div(f"{verdict}｜判斷規則 v…")])`。
- 中文的警告也走這裡（例如段外無法評分，T5-14 `any("無法評分" in w …)`；加強檢查校準 `src/health_index/health.py` 的「FWER split 校準停用（golden n=… 不足 3·min_samples_per_dim）→ 退回 in-sample null…」——含中文字，照舊在主畫面）。

### 2.5 N8：綠字「系統已提出平穩候選段」

- `demo_app.py:609-611` `html.Div(id="gm-auto", children=[html.Div("系統已提出平穩候選段。請先核對操作與品質紀錄；本流程的自動選段不等於品質放行。", style={"fontSize": "13px", "color": _OK}), _btn("重新自動挑選", …)])`：固定文字，選自動建議時由 `_show_golden_mode`（`:1515`）顯示，不看有沒有算出段。`git blame`：`a1833772`（2026-09-26），**不是 TF-2 改的**。
- 讀數「目前沒有自動建議的段（原因見下方）」也是綠字（`golden-readout` 整區 `_OK`）。

### 2.6 N15：沒勾「已核對…」

- `frontend/data_workspace.py:1114-1118` `reset_confirmation`：`dm-feature-map`（參數對應與單位表）、`dm-eval-machine`、`dm-eval-product`、`dm-model-cadence`、`dm-anchor` 任一改變 → 清空 `dm-confirm`。
- `src/health_index/deploy/data_workspace.py:748-749` `score_snapshot`：`confirmed` 不是 `True`、`actor`、`note` 任一空白 → `ValueError('請填姓名與依據，明確核對舊模型的對象、參數、單位及取樣設定。')`。這個檢查在 `DataWorkspace.evaluate` 先寫「running」工作紀錄、載入模型之後才跑（`:1197-1215`）。`score_snapshot` 另有兩個呼叫端：`candidate_workspace.py:397`（候選比較，用檢查報告存的宣告）、`replay_workspace.py:462`（驗證，自己在 `:427` 先查）。

### 2.7 會碰到的既有測試

| 測試 | 檢查什麼 | 本批 |
|---|---|---|
| `test_tf2_first_import_and_build.py::test_ttf2_1_…` | `AUTO_UNTRUSTED_TEXT` 逐字、黃框只在退化時出現 | 不改（常數不動；試作綠） |
| `test_tf2_first_import_and_build.py::test_ttf2_7_…` | 「無法自動建議」＋點名不動的參數（`auto_golden` 找不到段的 `ValueError`） | 不改：那個 `ValueError` 在 `try` 之前拋出，照舊走 `note`（試作綠） |
| `test_ui_common_g1.py::test_tk1_…`、`test_tk2_…` | `data_check` 恰好一個擁有者；`BUSY_LABELS` 有寫時間的那一行要有「出處」 | 不改：新的時間附出處註解（試作綠） |
| `test_ui_common_g1.py::test_tk4_long_and_startup_computations_only_lock_their_own_tool` | `long_ops` 的 `page_lock` 是 `False`、其餘全部 `True`；長計算頂端寫「其他頁」 | **改 1 處**：`long_ops` 加 `"data_check"`（§6、§11 D9） |
| `test_ui_common_g1.py::test_ts1_…` | `dm-eval-message` 是自動捲動目標 | 不改（`children` 照舊由 `evaluate` 輸出；捲動在瀏覽器確認，§7.2 第 12 步） |
| `test_ui_next_step_g4.py`（`'evaluate'` 的輸出、輸入） | `evaluate` 的 5 個輸出、1 個輸入不變（`state` 不比） | 不改（只加 `running`） |
| `test_data_workspace.py::test_operator_contract_confirmation_is_required_for_legacy_model` | 後端 `score_snapshot` 沒勾時 `match='核對'` | 不改：後端訊息不動 |
| `test_data_workspace_ui.py::test_save_and_evaluate_…` | 勾選後檢查成功 | 不改（試作綠） |
| `test_workbench_ui.py`（T6-6）、`test_assets_demo.py` | 建模結果與啟用區不得出現「波動太大」「自動建議平穩候選段」「長度優先」 | 不改：新字串不含這些字。這兩檔用 TEP，複本跑不了（§10-6） |
| `test_line_page_l1.py::test_tu21_…` | 畫面字串與手冊的禁用字 `_BANNED` | 不改：新字串與手冊新句不含 `_BANNED` 的字。讀 `docs/`，複本跑不了 |
| `test_acceptance_outside.py`、`test_fit_plan.py` | `str(wb.acceptance_card(…))` 含某些字 | 不改：`str()` 也走到 `Details` 裡面 |

---

## 3. 修改步驟（施工順序）

### 3.0 動工前核對（照做；不符就照下表處理）

0. 確認本規格已經過 2 位獨立審查（檔頭狀態）；還是「未審」→ 不要動工，回報主代理。照 `docs/handoff/README.md` §0.1 核對 git 與使用者資料（`data/workspace/catalog.sqlite3` 的 sha256、`data/models` 不存在）。
1. A5 已 commit：`git log --oneline -5`。`git log --oneline 324026c..HEAD -- src frontend tests` 列出的每個 commit 用 `git show --stat` 看；本規格要改的函式若被改過，用 `git log -p` 確認下列仍成立（只是行號移動、多了參數、型別說明不算不相容）：
   - `workspace_datasets.auto_golden` 仍是「`long_runs`／`run`／`e - s < 2 * need` 整段建議／`with warnings.catch_warnings(record=True) as caught:` 裡呼叫 `_auto_select_golden`／之後 `int(mask.sum()) < need or not _varies(...)`」；`_flat_hint` 的時間寫法仍是 `tz_convert("Asia/Taipei").strftime("%Y-%m-%d %H:%M")`。
   - `demo_app._golden_preview` 自動建議那一支仍是 `try: with _w.catch_warnings(...)… except Exception as exc: runs = []; if own: note = f"無法自動建議：{exc}"`；`untrusted = None` 那一行、`warn = (...)`、`extra = [x for x in (period, warn, …` 都在。
   - `demo_app._wizard_view` 裡 `dcc.Dropdown(id="dataset", clearable=False, value="tep_tp", …)`、`html.Div(id="gm-auto", children=[html.Div("系統已提出平穩候選段。…", style={…, "color": _OK}), …])` 都還在。
   - `frontend/data_workspace.py` 的 `evaluate` 仍是 `running=wb.busy_controls('data_check')`、`try:` 第一行 `validate_model_selection(info, model_id, snapshot_id)`；`dm-confirm` 的選項文字仍是上面那句；`dm-eval-fields`、`dm-eval-message` 仍在。
   - `workbench.acceptance_card` 仍有 `for note in acc.get("warnings") or []:` 與最後那個 `html.Summary("技術細節", …)` 的 `Details`；`BUSY_LABELS["data_check"]` 仍是 `("檢查這份資料", None, True)`。
   - `tests/test_ui_common_g1.py::test_tk4_…` 的 `long_ops` 仍是 `("segview", "api_test", "api_pull", "wiz_api_pull", "dataset_preview")`，且仍有 `assert all(v[2] for op, v in wb.BUSY_LABELS.items() if op not in long_ops)`。
   - A5 若改了 `BUSY_LABELS`、`BUSY_OPERATIONS`、`acceptance_card` 或 `_golden_preview`：照「後做的對齊先做的」把本批的改法套上去；套不上 → 停下回報。
2. 名稱沒被別的批用掉（整字比對、跳過二進位檔；**用 `-E` 一個交替式，不要用多個 `-e`**——修訂者在這台電腦的 Git Bash（GNU grep 3.0）實測：`-w` 配多個 `-e` 會誤報 `PREFILL_CONFIRM_LABEL`，`-E` 交替式不會）：
   ```
   grep -rnwIE 'AutoSuggestFailed|MANUAL_RANGE_HINT|AUTO_FAILED_TITLE|dm-eval-busy|CONFIRM_LABEL|EVAL_BUSY_TEXT|_initial_dataset|_has_cjk|confirm_missing_text|_auto_failed' src frontend tests
   ```
   應該沒有結果（修訂時在 `d560b8c`＋A5 工作樹實跑：沒有結果）。`frontend/data_workspace.py` 既有的 `PREFILL_CONFIRM_LABEL` 是另一個名稱，**不算撞名**；若仍出現它（換了別的 grep），忽略它。出現其他結果 → 停下回報。

### 3.1 先寫測試（確認紅）

1. 新增 `tests/test_a4b_checkpoint1_fixes.py`，內容照 §5.3 全文。
2. 跑：
   ```
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="src;." .venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/test_a4b_checkpoint1_fixes.py
   ```
   預期（撰寫時在 `324026c` 的複本實跑，約 8 秒）：**6 條全紅**，紅在：
   - T-A4b-1：`assert "Unable to allocate" not in main`（讀數主畫面是「無法自動建議：Unable to allocate 21.3 GiB…」）。
   - T-A4b-2：`assert _by_id(ui._wizard_view(), "dataset").value is None`（得到 `'tep_tp'`）。
   - T-A4b-3：`assert "系統已提出" not in first.children …`。
   - T-A4b-4：`KeyError: 'dm-eval-message.style'`（`running` 只有 `ui-busy-data_check.data`）。
   - T-A4b-5：`[details] = …` 解包得到 0 個（英文警告不在任何 `Details` 裡）。
   - T-A4b-6：`assert "請勾選「已核對機台…」" in msg`（得到「請填姓名與依據…」）。
   - 紅的原因不是上面這些（例如 import 錯誤、`fixture` 找不到）→ 先查 helper 是否被別的批改名；行為變了 → 停下。

### 3.2 N1 後端：`src/health_index/deploy/workspace_datasets.py`

**(1)** 在 `auto_golden` 之前（`_flat_hint` 之後，前後各空兩行）加：

```python
# A4b N1：自動建議沒有結果時的指路句（與 frontend/workbench.AUTO_UNTRUSTED_TEXT 的後半句同一句；T-A4b-1 鎖兩者一致）
MANUAL_RANGE_HINT = "請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。"


class AutoSuggestFailed(ValueError):
    """A4b N1：自動建議的變點計算本身失敗（記憶體不足或其他錯誤）。訊息＝白話說明＋指路（第②關、試算、建模直接顯示）；
    ``detail``＝原始錯誤文字（第②關放「系統訊息」小字，回報時附上）、``rows``＝送進計算的那段乾淨資料筆數、``memory``＝
    是不是記憶體不足。ValueError 的子類：呼叫端照舊當成使用者看得懂的錯誤。"""
    rows: int = 0
    memory: bool = False
    detail: str = ""


def _auto_failed(fr: pd.DataFrame, s: int, e: int, exc: Exception) -> AutoSuggestFailed:
    """A4b N1：變點計算的例外 → 白話＋指路（只改失敗時的說法；選段的算法與結果不動）。時間寫法同 ``_flat_hint``。
    記憶體：rbf 變點偵測要兩兩配對，約 20×筆數² 位元組（ruptures 1.1.10 實測，規格 A4b §10）。"""
    a, b = (fr[TIMESTAMP].iloc[i].tz_convert("Asia/Taipei").strftime("%Y-%m-%d %H:%M") for i in (s, e - 1))
    where, rows, memory = f"台灣時間 {a}～{b}，列 [{s}:{e}]", e - s, isinstance(exc, MemoryError)
    if memory:
        why = (f"最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；{where}）有 {rows:,} 筆，自動建議要在這一整段上"
               "計算，需要的記憶體超過這台電腦能用的（大約和筆數的平方成正比），所以這次沒有建議。")
    else:
        why = (f"自動建議在最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；{where}，{rows:,} 筆）上計算時出錯，"
               "所以這次沒有建議。")
    err = AutoSuggestFailed(why + MANUAL_RANGE_HINT)
    err.rows, err.memory, err.detail = rows, memory, str(exc) or type(exc).__name__
    return err
```

- 為什麼屬性在建好之後才設（不寫自訂 `__init__`）：例外的 `args` 只有訊息一個，複製或序列化時不會因為缺參數而壞；型別說明放在類別上給 mypy。
- `str(exc) or type(exc).__name__`：`MemoryError()` 沒有訊息時至少寫出類別名。
- 「最早一段夠長、每個勾選參數都有變化」：`auto_golden` 用的是 `long_runs` 裡第一段 `_varies` 為真的區段，不一定是最早一段乾淨資料（最早那段若有參數不動會被跳過）；印出的時間與列號就是送進計算的那一段。
- 時間格式化（`tz_convert`）若出錯，會在 `except` 裡再拋一個英文錯誤；寫法與 TF-2 已審的 `_flat_hint` 相同，自家資料匯入與讀回時已統一成 UTC（`src/health_index/deploy/data_workspace.py` 的 `tz_convert('UTC')` 與 `pd.to_datetime(..., utc=True)`），風險低，本批不另加退路（§10-13）。

**(2)** `auto_golden` 裡把

```python
    with warnings.catch_warnings(record=True) as caught:  # TF-2 (a)：先收下，看最後採用哪一段再決定要不要轉發
        warnings.simplefilter("always")
        mask[s:e] = np.asarray(_auto_select_golden(x, config=DEFAULT, min_frac=(need + 0.5) / (e - s), stacklevel=3,
                                                   prefer=prefer, labels=labels), dtype=bool)
```

改成（內容只多一層縮排與 `try`／`except`）：

```python
    try:  # A4b N1：變點計算本身失敗（大段資料記憶體不足等）→ 白話＋指路；算得出來時結果一筆不變
        with warnings.catch_warnings(record=True) as caught:  # TF-2 (a)：先收下，看最後採用哪一段再決定要不要轉發
            warnings.simplefilter("always")
            mask[s:e] = np.asarray(_auto_select_golden(x, config=DEFAULT, min_frac=(need + 0.5) / (e - s), stacklevel=3,
                                                       prefer=prefer, labels=labels), dtype=bool)
    except Exception as exc:  # noqa: BLE001 - 原文放 AutoSuggestFailed.detail，不吞掉
        raise _auto_failed(fr, s, e, exc) from exc
```

- **只包這一個呼叫**：前面「沒有夠長的乾淨資料…」的 `ValueError`（含 `_flat_hint` 點名不動的參數）照舊原樣拋（T-TF2-7 鎖）；後面「挑出來的子段不夠長就整段」與警告轉發不動。
- docstring 最後加一句：「A4b：變點計算本身失敗（記憶體不足等）拋 ``AutoSuggestFailed``（白話＋指路，原文在 ``detail``）；算得出來時結果不變。」
- 畫面文字原文（S22，照程式推，時間取 `answers.json` 的 `first_time`／`last_time`）：「最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；台灣時間 〔第一筆〕～〔最後一筆〕，列 [0:75581]）有 75,581 筆，自動建議要在這一整段上計算，需要的記憶體超過這台電腦能用的（大約和筆數的平方成正比），所以這次沒有建議。請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。」

### 3.3 `frontend/workbench.py`（N1、N6、N7）

**(1)** 在 `AUTO_UNTRUSTED_TEXT` 之後、`def baseline_period_text` 之前（前後各空兩行）加：

```python
# A4b N1：自動建議的計算本身失敗（記憶體不足等）。內文用後端的白話訊息（結尾是 workspace_datasets.MANUAL_RANGE_HINT）
AUTO_FAILED_TITLE = "自動建議算不出來"
```

`AUTO_UNTRUSTED_TITLE`、`AUTO_UNTRUSTED_TEXT` **不改**（T-TF2-1 逐字鎖；兩句指路一致由 T-A4b-1 鎖）。

**(2)** `BUSY_LABELS` 的 `"data_check"` 那一行改成（同一行附出處，T-K2 要求）：

```python
    "data_check": ("檢查這份資料", "2.8 萬～10 萬列的檔約 2～4 分鐘", False),  # 出處：檢查點 1 實測 114～216 秒（checkpoints/A4_result.md §6）；A4b D9：超過 1 分鐘只鎖自己的工具
```

頂端提示變成「正在檢查這份資料… 已等 N 秒（2.8 萬～10 萬列的檔約 2～4 分鐘）。可以先到其他頁，算完回來看結果。」（`_BUSY_JS` 的組法，不改 JS；`page_lock` 為 `False` 時不設 `#pg-controls` 的 `inert`）。這個工具自己的鎖法見 §3.5(3)。

**(3)** 在 `def acceptance_card` 之前（前後各空兩行）加：

```python
def _has_cjk(text):
    """A4b N7：字串裡有沒有中日韓統一表意文字（系統自己寫給人看的訊息都是中文；計算套件的警告是英文）。"""
    return any("\u4e00" <= ch <= "\u9fff" for ch in str(text))
```

**(4)** `acceptance_card` 裡把

```python
    for note in acc.get("warnings") or []:
        parts.append(html.Div(note, style=small_font))
```

改成

```python
    tech = []  # A4b N7：計算套件的英文警告（不含中文字）收進最下方「技術細節」，不放主畫面；系統自己的中文提醒照舊
    for note in acc.get("warnings") or []:
        if _has_cjk(note):
            parts.append(html.Div(note, style=small_font))
        else:
            tech.append(str(note))
```

並把函式最後的 `Details` 改成（`Summary` 與第一個 `Div` 不動，後面接英文警告）：

```python
    parts.append(html.Details([
        html.Summary("技術細節", style={"fontSize": "12px", "color": "#888", "cursor": "pointer"}),
        html.Div(f"{acc.get('verdict', '')}｜判斷規則 v{pol.get('version', '?')}（建模時讀取：{pol.get('taken_at', '')}）",
                 style={"fontSize": "12px", "color": "#888"}),
        *([html.Div(f"計算套件的英文警告 {len(tech)} 則（原文，回報問題時可附上；上面的數字照常算完）：",
                    style={"fontSize": "12px", "color": "#888", "marginTop": "4px"})]
          + [html.Div(t, style={"fontSize": "12px", "color": "#888"}) for t in tech] if tech else [])]))  # A4b N7
```

- 「上面的數字照常算完」：這些是警告不是錯誤，評分有跑完（`_score_group` 收完警告照常回傳）。**不寫**「不影響結果」（數值上會不會有影響沒查，§10-11）。
- `acc["warnings"]` 的內容與存檔不改，只改顯示。

### 3.4 `frontend/demo_app.py`（N1、N5、N8）

**(1) N5**：在 `_source_options` 之後、`def _wizard_view` 之前（前後各空兩行）加：

```python
def _initial_dataset():
    """A4b N5（TF-2 (d) 殘留）：第①關資料下拉的初始值。沒有示範資料時不預選 tep_tp——否則一開程式 _on_dataset 就去讀
    TEP，第①關先閃出紅字「無法載入資料集：…請下載」，進精靈後 _wiz_bind 改選自家資料才消失。有示範資料時照舊。"""
    return "tep_tp" if demo.demo_data_ready() else None
```

`_wizard_view` 裡 `dcc.Dropdown(id="dataset", clearable=False, value="tep_tp",` 改成 `dcc.Dropdown(id="dataset", clearable=False, value=_initial_dataset(),`（其餘不動）。

- 沒有示範資料時：一開程式 `_on_dataset(None, 示範資料清單)` 寫棕字「請在上方下拉選單選擇這條新產線要用的資料（新增產線不沿用上一次選的資料）。」（既有句子）；進精靈後 `_wiz_source` 清成 `None`、換成資料管理清單，同一句（資料管理還沒有資料版本時換成「資料管理裡還沒有資料版本：…」，既有）。**沒有紅字**。
- 有示範資料時逐位相同（`"tep_tp"`）。`wiz-source` 的初始值 `"demo"` 不改（§11 D4）。
- `_initial_dataset` 在 import 時呼叫一次（版面是靜態的）：程式開著時才放進 TEP 檔，下拉照樣是空的、要人自己選，不會出錯。

**(2) N8**：`_wizard_view` 裡 `gm-auto` 的第一個子元件

```python
                    html.Div("系統已提出平穩候選段。請先核對操作與品質紀錄；本流程的自動選段不等於品質放行。",
                             style={"fontSize": "13px", "color": _OK}),
```

改成

```python
                    # A4b N8：不論有沒有建議都成立的說明（原「系統已提出平穩候選段」綠字，算不出來時互相矛盾）
                    html.Div("自動建議的結果寫在下方（自家資料另寫期間與產品；算不出來時寫原因與改用的方法）。請先核對操作與"
                             "品質紀錄；本流程的自動選段不等於品質放行。", style={"fontSize": "13px", "color": "#51607a"}),
```

（`#51607a` 是同一關其他說明文字用的灰藍色。「重新自動挑選」按鈕不動。期間與產品只對自家資料寫：`_period_line` 第一行 `if not _wsd.is_own(name) …: return None`，所以句子不說示範資料也有。）

**(3) N1、N8**：`_golden_preview`：

- `untrusted = None  # TF-2 (a)…` 那一行之後加：
  ```python
    failed = None  # A4b N1：自動建議的計算本身失敗 → (白話訊息, 原文)；只存字串，不存例外物件（§9）
  ```
- 自動建議那一支，在 `except Exception as exc:  # 自家資料找不到夠長的乾淨資料…` **之前**加一個 `except`（順序要在前：`AutoSuggestFailed` 是 `ValueError`、也是 `Exception`）：
  ```python
            except _wsd.AutoSuggestFailed as exc:  # A4b N1：白話說明＋指路放黃框；英文原文只放「系統訊息」小字
                runs, failed = [], (str(exc), exc.detail)  # 只存字串：存例外物件會經 traceback 留住變點計算配置的大陣列
  ```
  - 為什麼只存字串：例外 →（`from exc`）原始 `MemoryError` → traceback → ruptures `CostRbf.gram` 的 frame，裡面的區域變數 `K`（pdist 結果，約 4×筆數² 位元組）還在；若再把例外存進 `_golden_preview` 的區域變數，例外的 traceback 也含 `_golden_preview` 的 frame，形成循環參照，`K` 要等循環垃圾回收才放掉。pdist 成功、後面（`np.median` 複本、`squareform`、`exp`）才失敗時，伺服器會在使用者改用自選區間、建模時仍佔著數 GB 以上（審查者以同結構模擬實測：存例外物件 → 函式返回後陣列仍在；只存字串 → 立即釋放）。舊寫法 `note = f"無法自動建議：{exc}"` 也只存字串。
- `readout = (...)` 改成：
  ```python
        readout = (f"已建議訓練候選段（{kind}）：{len(runs)} 段、共 {n_sel} 筆（請對照紀錄確認）" if runs
                   else (html.Span("目前沒有自動建議的段（原因見下方）", style={"color": "#946200"})  # A4b N8：不用綠字
                         if own and (note or failed) else "系統會建議平穩訓練候選段"))
  ```
  （`#946200` 是同一函式 `note` 用的橘褐色。「已建議訓練候選段…」與「系統會建議平穩訓練候選段」一字不動。）
- `extra = [x for x in (period, warn,` 之前加 `fail`，並把它放進 `extra`（緊接在 `warn` 之後）：
  ```python
    fail = (html.Div([wb.notice(wb.AUTO_FAILED_TITLE, failed[0], "warning"),
                      html.Small(f"系統訊息（回報問題時可附上）：{failed[1]}", className="pg-help")])
            if failed is not None else None)  # A4b N1
    extra = [x for x in (period, warn, fail,
  ```
- callback 的 Input／Output／State 不改；`_auto_golden`、`_fwer_try`、`_build` 不改（試算與建模顯示的是 `str(例外)`＝白話＋指路，沒有英文原文）。

**畫面文字原文（試作實跑，`_steady_own` 600 筆、變點計算拋 `MemoryError("Unable to allocate 21.3 GiB …")`）**：

> 目前沒有自動建議的段（原因見下方）〔橘字〕／**自動建議算不出來**／最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；台灣時間 2026-09-01 08:00～2026-09-26 07:00，列 [0:600]）有 600 筆，自動建議要在這一整段上計算，需要的記憶體超過這台電腦能用的（大約和筆數的平方成正比），所以這次沒有建議。請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。／系統訊息（回報問題時可附上）：Unable to allocate 21.3 GiB for an array with shape (2856205990,) and data type float64

（撰寫時黃框內文是試作複本實跑 `str(AutoSuggestFailed)` 的原文；修訂時照審查改了開頭措辭，**改字後沒有重跑**，以 §3.2 的程式碼為準。斷言只鎖「600 筆」、標題、指路與系統訊息，時間與措辭沒鎖。）
試算：「試算無法完成：最早一段夠長、每個勾選參數都有變化的連續乾淨資料（…）有 600 筆，…請改用「進階：自選連續區間」…」；建模：「❌ 建模失敗：最早一段…」，沒有建立產線。

### 3.5 `frontend/data_workspace.py`（N6、N15）

**(1)** 在 `UPLOAD_LIMIT_NOTE` 之後、`def layout():` 之前加（`UPLOAD_LIMIT_NOTE` 後空一行、`def layout` 前空兩行）：

```python
# A4b N15：「用所選模型檢查」的核對勾選框原文（沒勾時的提示引用同一句）
CONFIRM_LABEL = '已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點'
# A4b N6：檢查算的時候按鈕下方的提示（出處：檢查點 1 實測 114～216 秒，checkpoints/A4_result.md §6）
EVAL_BUSY_TEXT = '正在用所選模型檢查這份資料；2.8 萬～10 萬列的檔約要 2～4 分鐘，算完結果會出現在這裡。'


def confirm_missing_text(actor, note):
    """A4b N15：沒勾「已核對…」時的提示。改了機台、產品、參數對應或單位、取樣間隔、視窗起算時間（reset_confirmation），
    或換了模型／資料版本（model_mapping 輸出 dm-confirm＝[]），勾選會被清掉（刻意的）；原本只說「請填姓名與依據」，
    人會以為漏的是姓名。姓名或依據也沒填時一起講。欄位名照畫面標籤（「視窗起算時間（含時區）」等）。"""
    need = '請填核對人姓名／工號與核對依據，並勾選' if not str(actor or '').strip() or not str(note or '').strip() else '請勾選'
    return (f'{need}「{CONFIRM_LABEL}」，再按「用所選模型檢查」。改過機台、產品、參數對應或單位、取樣間隔、視窗起算時間，'
            '或換了模型／資料版本之後，這個勾選會自動清掉，要重新勾選。')
```

（`CONFIRM_LABEL` 的「視窗起點」是勾選框原文，不改；提示的後半句用畫面欄位名。）

**(2)** `layout()` 裡：`dcc.Checklist(id='dm-confirm', options=[{'label': '已核對機台／…與視窗起點', 'value': 'confirmed'}], value=[])` 的 label 改成 `CONFIRM_LABEL`（字不變）；`wb.button('用所選模型檢查', 'dm-evaluate', primary=True),` 之後加一行：

```python
                html.Div(EVAL_BUSY_TEXT, id='dm-eval-busy', className='pg-help', style={'display': 'none'}),  # A4b N6
```

（放在 `dm-eval-message` 之前、同一個 `Fieldset` 裡。）

**(3)** `evaluate` 的裝飾器：`prevent_initial_call=True, running=wb.busy_controls('data_check'))` 改成

```python
        prevent_initial_call=True,
        running=wb.busy_controls('data_check') + [  # A4b N6：藏起上一次的訊息、寫計算中；不鎖整頁（D9），只鎖這個工具
            (Output('dm-eval-fields', 'disabled'), True, False),
            (Output('dm-eval-fields', 'className'), 'dm-fieldset pg-tool-busy', 'dm-fieldset'),
            (Output('dm-snapshot', 'disabled'), True, False),
            (Output('dm-eval-message', 'style'), {'display': 'none'}, {}),
            (Output('dm-eval-busy', 'style'), {'display': 'block'}, {'display': 'none'})])
```

- 為什麼改 `style` 不改 `children`：`dm-eval-message.children` 是這個 callback 自己的輸出，`running` 的結束值會和輸出搶同一個屬性（Dash 套用順序沒保證）；`style` 沒有別的 callback 輸出。
- 不鎖整頁之後，這個工具靠三件事鎖住（G1 §1.1 長計算列「只停用該工具自己的送出鈕與輸入欄」）：`dm-eval-fields.disabled`（原生欄位與按鈕；`api_pull` 不鎖整頁時用 `dm-import-fields.disabled` 的前例）；`className` 加 `pg-tool-busy`（`workbench.css`：`opacity:.6; pointer-events:none`，滑鼠點不到 Fieldset 裡的下拉選單與對應表；`segview` 的 `segview-form` 前例，結束值是原本的 `'dm-fieldset'`）；`dm-snapshot.disabled`（②「選擇資料版本」是這個檢查的輸入（`State`），算到一半換掉會讓結果和畫面上的選擇對不上；`segview` 停用 `seg-dataset` 的前例）。修訂時 grep：沒有別的 callback 輸出 `dm-eval-fields` 的任何屬性或 `dm-snapshot.disabled`。
- Output 與 State 不改（`test_ui_next_step_g4.py` 鎖輸出與輸入）。

**(4)** `evaluate` 函式本體 `try:` 裡，`validate_model_selection(info, model_id, snapshot_id)` 之後加：

```python
            if 'confirmed' not in (confirmed or []):  # A4b N15：沒勾就先講清楚（後端訊息只說姓名與依據），不送出
                raise ValueError(confirm_missing_text(actor, note))
```

- 照舊由同一個 `except` 顯示 `wb.notice('檢查未完成', str(exc), 'warning')`（`stop_gap_fix_button` 對一般 `ValueError` 不加按鈕）。
- 沒勾時不呼叫 `store().evaluate`：不載入模型、不寫「running」工作紀錄、不建報告。後端 `score_snapshot` 的檢查與訊息不動（候選比較、驗證兩條路仍靠它）。
- 順序：沒選模型或資料版本的錯（`validate_model_selection`）仍最先；沒勾比後端的其他錯（例如停機門檻衝突）先出現——照表單先查必填的慣例（§11 D8）。

**畫面文字原文（試作實跑）**：

> 檢查未完成／請勾選「已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點」，再按「用所選模型檢查」。改過機台、產品、參數對應或單位、取樣間隔、視窗起算時間，或換了模型／資料版本之後，這個勾選會自動清掉，要重新勾選。

（後半句是修訂時照審查改的，改字後沒有重跑；以上面的程式碼為準。）

姓名空白時開頭換成「請填核對人姓名／工號與核對依據，並勾選「…」」。

### 3.6 跑測試、驗證、文件

1. §3.1 的 6 條全綠（撰寫時試作複本 6 passed，約 8 秒）。
2. 受影響的測試檔（`batch_protocol.md` §3）：`tests/test_a4b_checkpoint1_fixes.py tests/test_tf2_first_import_and_build.py tests/test_workspace_datasets.py tests/test_auto_golden.py tests/test_ui_common_g1.py tests/test_data_workspace_ui.py tests/test_ui_next_step_g4.py tests/test_data_workspace.py tests/test_acceptance_outside.py tests/test_fit_plan.py tests/test_workbench_ui.py tests/test_assets_demo.py tests/test_line_page_l1.py tests/test_p0_closeout.py tests/test_ui_priority_shell_g3.py tests/test_api_sources_ui.py tests/test_p1_fixups_17a.py tests/test_line_stop_gap.py tests/test_unverified_activation.py`（撰寫時在複本約 6.5 分鐘；複本缺 `data/tep`、`docs/`，未改與試作的複本都是 21 失敗＋8 錯誤、集合相同）。在 repo 裡要**全綠**；`test_concurrent_import_has_one_visible_snapshot` 若失敗，先單獨重跑（§10-8）。
3. commit 前全套一次全綠。
4. 型別比對淨新增 0（`batch_protocol.md` §4；撰寫時沒跑，NOT VERIFIED）。
5. 變異測試 §5.4。
6. 獨立複審 ≥2 視角（程式審查＋行為重現 §7）。程式審查必看（測試抓不到或只抓一部分）：
   - `auto_golden` 在呼叫 `_auto_select_golden` 之前**沒有**新增任何依列數或記憶體的條件：diff 搜尋 `psutil`、`virtual_memory`、`GlobalMemoryStatus`、`sysconf`、`e - s` 的比較式（T-A4b-1 的 6 萬筆段落只鎖得住 6 萬列以下的門檻）。
   - `_golden_preview` 的 `failed` 存的是字串（`(str(exc), exc.detail)`），沒有任何地方把例外物件存進區域變數、`Store` 或模組變數（§3.4(3)、§9；測試不鎖）。
7. 文件 §8；兩個 commit（§8.6）。

---

## 4. 資料格式

- **不改任何存檔格式**：模型紀錄、驗收紀錄（`acc["warnings"]` 照舊存原文）、檢查報告、工作紀錄都不變。沒勾「已核對…」時不再留下失敗的工作紀錄（以前會留一筆 `running`→失敗），不影響讀舊資料。
- **不得改的字串**：`AUTO_UNTRUSTED_TITLE`、`AUTO_UNTRUSTED_TEXT`（T-TF2-1）；`adapters/dataframe.py` 的退化警告字面（TF-2 `_untrusted_message` 用「結果不可信」比對）；`auto_golden` 找不到段的訊息與 `_flat_hint`（T-TF2-7）；`_golden_preview` 的「無法自動建議：」前綴（T-TF2-7 比對）、「已建議訓練候選段（…）：…」「系統會建議平穩訓練候選段」「目前沒有自動建議的段（原因見下方）」（只換顏色）；`dm-confirm` 的選項文字（＝`CONFIRM_LABEL`，T-A4b-6 鎖）；後端 `score_snapshot` 的「請填姓名與依據，明確核對…」（`test_operator_contract_…` 用 `match='核對'`）。
- **新字串（G5a 盤點）**：`AUTO_FAILED_TITLE`、`_auto_failed` 兩句、`MANUAL_RANGE_HINT`（與既有句相同）、`gm-auto` 新說明、`EVAL_BUSY_TEXT`、`BUSY_LABELS["data_check"]` 的時間、`confirm_missing_text`、驗收卡「計算套件的英文警告 N 則（原文，回報問題時可附上；上面的數字照常算完）：」。

---

## 5. 測試計畫

### 5.1 新檔與沿用的工具

- 新檔 `tests/test_a4b_checkpoint1_fixes.py`（6 個測試函式、6 條）。沿用：`test_tf2_first_import_and_build` 的 `_steady_own`、`_text`、`_OPTS`；`test_workspace_datasets` 的 `FEATURES`、`W`、`_wizard`；`test_acceptance_outside` 的 `_acc`、`NOW`；`test_ui_next_step_g4` 的 `_evaluated`（都是既有 helper，TF-2 前例：在 pytest 裡 import 別的測試模組）。
- 重複檢查（`specs/README.md` 規則 6）：撰寫時搜尋 `tests/`——「結果不可信」黃框（T-TF2-1）不涵蓋計算失敗；`test_operator_contract_…` 只測後端訊息含「核對」；T-K1／T-K2 只測擁有者與「出處」；沒有測試檢查 `gm-auto` 文字、`dataset` 初始值、驗收卡警告顯示位置、`running` 的其他輸出。**沒有重複**；實作時照規則 6 再搜一次。

### 5.2 每條測試

| 測試 | 情境 | 斷言 | 在 `324026c` | 主要變異 |
|---|---|---|---|---|
| T-A4b-1 `test_ta4b_1_auto_suggestion_that_runs_out_of_memory_says_why_and_points_to_a_manual_range` | 600 筆全程穩態的自家資料；`monkeypatch` 把 `adapters.dataframe.detect_change_points` 換成拋 `MemoryError(S22 原文)`（不真的吃記憶體；`_auto_select_golden` 照舊） | 穩定優先、長度優先的讀數：主畫面沒有英文、有 `AUTO_FAILED_TITLE`、「自選連續區間」、「600 筆」，系統訊息小字是原文；讀數那句是橘字。`auto_golden` 拋 `AutoSuggestFailed`（`ValueError` 子類，`memory`、`rows`、`detail` 正確，訊息結尾＝`MANUAL_RANGE_HINT`＝`AUTO_UNTRUSTED_TEXT` 的結尾）。改拋 `RuntimeError` → `memory` 假、「計算時出錯」、不提記憶體。`_build`（自動建議、每小時資料填停機門檻 240）→「建模失敗」＋指路、沒有英文、沒有建產線；`_fwer_try` →「試算無法完成」＋指路、沒有英文。**反向**：變點正常（`[300]`）時選段 `[0:300]` 不變、沒有新黃框；**6 萬筆的乾淨段**（`_steady_own(n=60_000, sub="big")`，20×筆數² 約 72 GB，任何依列數（6 萬以下）或依記憶體的預判都會觸發）變點計算照舊收到整段 60,000 筆、選段＝前 30,000 筆 | 紅（讀數主畫面有 `Unable to allocate`） | M1–M8、M5b |
| T-A4b-2 `test_ta4b_2_wizard_does_not_preload_demo_data_that_is_not_there` | `demo.demo_data_ready` 換成假／真，重建 `_wizard_view()` | 假：`dataset` 下拉初始值 `None`，`_on_dataset(None, 示範清單)` 不是紅字「無法載入資料集」；真：照舊 `"tep_tp"` | 紅（得到 `'tep_tp'`） | M9、M10 |
| T-A4b-3 `test_ta4b_3_auto_mode_text_does_not_claim_a_suggestion_exists` | `_wizard_view()` 的 `gm-auto` 第一句 | 沒有「系統已提出」、有「核對操作與品質紀錄」、不是綠色 `_OK` | 紅 | M11 |
| T-A4b-4 `test_ta4b_4_model_check_hides_the_old_message_and_says_it_is_computing` | `ui.app._callback_list` 裡輸出 `dm-eval-message.children` 的 callback；`ui.app.layout` | `running` 開始：`ui-busy-data_check` 真、`dm-eval-message.style` 隱藏、`dm-eval-busy.style` 顯示、`dm-eval-fields.disabled` 真、`dm-eval-fields.className` 含 `pg-tool-busy`、`dm-snapshot.disabled` 真；結束值相反（`{}`／隱藏／假／`'dm-fieldset'`／假）；`dm-eval-busy` 預設隱藏、文字＝`EVAL_BUSY_TEXT` 含「2～4 分鐘」；`BUSY_LABELS["data_check"]` 寫時間、`page_lock` 為 `False` | 紅（`KeyError: 'dm-eval-message.style'`） | M12–M14、M21 |
| T-A4b-5 `test_ta4b_5_acceptance_card_folds_library_warnings_into_technical_details` | 真的驗收紀錄（`_acc("synthetic", golden=(0, 300))`）換上 2 則 sklearn 英文警告＋1 則中文提醒 | 英文兩則只在 `Summary` 為「技術細節」的 `Details` 裡（全卡「Determinant」出現次數＝裡面的次數＝2）、寫「計算套件的英文警告 2 則」；中文那則在主畫面、不在裡面；只有中文時不出現那一行 | 紅（英文不在任何 `Details` 裡） | M15、M16 |
| T-A4b-6 `test_ta4b_6_unchecked_confirmation_says_to_tick_it_again` | `_evaluated`（存資料版本、核對、檢查一次成功）後，再按一次「用所選模型檢查」但不勾；再一次姓名空白也不勾 | 第一次：「請勾選「已核對機台…」」＋「重新勾選」、沒有「請填姓名與依據」；第二次：「請填核對人姓名／工號與核對依據，並勾選」＋「重新勾選」；兩次都**沒有呼叫** `DataWorkspace.evaluate`（spy；未改的程式會呼叫 1 次，修訂時實跑）、報告數不變；`CONFIRM_LABEL` 原文不變 | 紅（得到「請填姓名與依據…」） | M17–M19、M20 |

WHY 寫在每條測試的 docstring（§5.3）。

### 5.3 測試檔全文（照抄）

```python
"""A4b 檢查點 1 補修（docs/handoff/checkpoints/A4_result.md §5；規格 docs/handoff/specs/A4b.md）——WHY 測試（Rule 9）。

WHY 總述：檢查點 1 走查照預設操作時撞到、或看了會誤會的幾件事——
- N1：最前面一段連續正常資料很長（實測 7.5 萬、10 萬列）時，第②關照預設的自動建議只出現一串英文記憶體錯誤，
  沒說改用「自選連續區間」——照預設卡住；
- N5：沒有示範資料時，精靈第①關開頭先閃出 TEP「無法載入資料集…請下載」紅字，試用者可能照著去下載；
- N6：「用所選模型檢查」大檔要算 2～4 分鐘，期間畫面還留著上一次的「檢查未完成」，看起來像失敗、會重按；
- N7：驗收卡直接列出 24 行英文程式警告；
- N8：自動建議算不出來時，同一畫面另有綠字「系統已提出平穩候選段」；
- N15：改了機台等欄位後「已核對…」勾選被清掉，錯誤訊息卻只說「請填姓名與依據」。
偵測器數學、自動選段的算法與結果都不改（Rule 5；使用者 H7 暫定「先不改」）：只改失敗時的說法、預設值與計算中的畫面。
"""
from types import SimpleNamespace

import numpy as np
import pytest

from frontend import workbench as wb
from health_index.adapters import dataframe as _df
from health_index.deploy import demo
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.assets import AssetStore
from test_tf2_first_import_and_build import _OPTS, _steady_own, _text
from test_workspace_datasets import FEATURES, W, _wizard

# 檢查點 1 S22（75,581 列）畫面上的原文
_OOM = "Unable to allocate 21.3 GiB for an array with shape (2856205990,) and data type float64"


def _raise(exc):
    def change_points(X, config=None):
        raise exc
    return change_points


def _walk(node):
    if isinstance(node, (list, tuple)):
        for k in node:
            yield from _walk(k)
        return
    if node is None or isinstance(node, (str, int, float)):
        return
    yield node
    yield from _walk(getattr(node, "children", None))


def _by_id(node, cid):
    return next(n for n in _walk(node) if getattr(n, "id", None) == cid)


def test_ta4b_1_auto_suggestion_that_runs_out_of_memory_says_why_and_points_to_a_manual_range(tmp_path, monkeypatch):
    """T-A4b-1 WHY（N1）：檢查點 1 用 7.5 萬列、10 萬列的檔照預設進第②關，自動建議的變點計算要兩兩配對（記憶體約
    20×筆數² 位元組），畫面只剩「無法自動建議：Unable to allocate 21.3 GiB…」——看不懂、也沒說改用「自選連續區間」，
    只有知道答案的人繞得過去。要：主畫面白話說明＋指路（與 TF-2「結果不可信」黃框同一句指路），英文原文只放「系統訊息」
    小字給回報用；建模、試算按下去也是同一段白話（三條路都經 auto_golden）；記憶體以外的計算失敗同樣白話，但不說成記憶體。
    讀數那一句不再是綠字、不和「系統已提出平穩候選段」互相矛盾（N8）。
    不改結果（H7 先不改）：算得出來時選段一筆不變、不出現新黃框；6 萬筆的長段也照舊整段送進變點計算——偷加「太長就
    不算」的預判（依列數或依記憶體）在 600 筆的資料上永遠不會觸發，所以要用長段鎖。用 monkeypatch 讓變點計算拋
    MemoryError 重現，不真的吃掉記憶體；_auto_select_golden 與其他程式都是原本的。"""
    o = _steady_own(tmp_path, monkeypatch)
    ui = _wizard(o, monkeypatch)
    monkeypatch.setattr(_df, "detect_change_points", _raise(MemoryError(_OOM)))
    pv = demo.dataset_preview(o["name"])
    for mode in ("auto", "auto_long"):
        out = ui._golden_preview(mode, [0, 600], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1]
        text = _text(out)
        main, _sep, sysmsg = text.partition("系統訊息（回報問題時可附上）：")
        assert "Unable to allocate" not in main, text  # 主畫面不出現英文
        assert wb.AUTO_FAILED_TITLE in main and "自選連續區間" in main and "600 筆" in main, text
        assert sysmsg.startswith(_OOM), text  # 原文留給回報（試用指南第 8 章）
        hint = next(n for n in _walk(out) if getattr(n, "children", None) == "目前沒有自動建議的段（原因見下方）")
        assert hint.style["color"] == "#946200"  # N8：讀數不是綠字
    with pytest.raises(wsd.AutoSuggestFailed) as info:
        wsd.auto_golden(o["name"], "stable", window=W)
    err = info.value
    assert isinstance(err, ValueError) and err.memory is True and err.rows == 600 and err.detail == _OOM
    assert "Unable" not in str(err) and "記憶體" in str(err) and str(err).endswith(wsd.MANUAL_RANGE_HINT)
    assert wb.AUTO_UNTRUSTED_TEXT.endswith(wsd.MANUAL_RANGE_HINT)  # 兩個黃框同一句指路
    # 記憶體以外的計算失敗：同樣白話＋指路，但不說成記憶體
    monkeypatch.setattr(_df, "detect_change_points", _raise(RuntimeError("boom")))
    with pytest.raises(wsd.AutoSuggestFailed) as info:
        wsd.auto_golden(o["name"], "stable", window=W)
    assert info.value.memory is False and info.value.detail == "boom"
    assert "計算時出錯" in str(info.value) and "記憶體" not in str(info.value)
    # 建模與試算按下去：同一段白話（畫面寫的是例外文字）
    monkeypatch.setattr(_df, "detect_change_points", _raise(MemoryError(_OOM)))
    args = (1, {"mode": "new"}, "A 線", o["name"], "auto", [0, 600], W, [], [], None)
    built = str(ui._build(*args, 240, "李工程師", "每小時一筆", ["stable", "qualified"], "王小明", "9 月品質月報")[1])
    assert "建模失敗" in built and "自選連續區間" in built and "Unable" not in built, built
    assert AssetStore(o["reg"]).list_processes(include_deleted=True) == []  # 沒留下空產線
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="btn-fwer-preview"))
    tried = str(ui._fwer_try(1, o["name"], "auto", W, FEATURES, _OPTS, None, {"mode": "new"}, None, 240, 0))
    assert "試算無法完成" in tried and "自選連續區間" in tried and "Unable" not in tried, tried
    # 反向（不改結果）：算得出來時選段一筆不變，也不出現新黃框
    monkeypatch.setattr(_df, "detect_change_points", lambda X, config=None: [300])
    assert np.flatnonzero(wsd.auto_golden(o["name"], "stable", window=W)).tolist() == list(range(300))
    text = _text(ui._golden_preview("auto", [0, 600], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1])
    assert "共 300 筆" in text and wb.AUTO_FAILED_TITLE not in text, text
    # 反向（不預判）：6 萬筆的乾淨段（20×筆數² 約 72 GB）照舊整段送進變點計算、結果照變點切——依列數或記憶體的預判都會紅
    seen = []

    def half(X, config=None):
        seen.append(len(X))
        return [len(X) // 2]
    big = _steady_own(tmp_path, monkeypatch, n=60_000, sub="big")
    monkeypatch.setattr(_df, "detect_change_points", half)
    assert np.flatnonzero(wsd.auto_golden(big["name"], "stable", window=W)).tolist() == list(range(30_000))
    assert seen == [60_000]


def test_ta4b_2_wizard_does_not_preload_demo_data_that_is_not_there(monkeypatch):
    """T-A4b-2 WHY（N5，TF-2 (d) 殘留）：試用包沒有示範資料，但第①關的資料下拉一開程式就預選 tep_tp，_on_dataset 去讀
    TEP、寫出紅字「無法載入資料集：TEP 資料未就緒…請下載」；進精靈後 2～3 秒才被改成自家資料。試用者可能被嚇到或照著
    去下載。沒有示範資料時不預選；有示範資料時照舊預選 tep_tp（示範流程不變）。"""
    from frontend import demo_app as ui
    monkeypatch.setattr(demo, "demo_data_ready", lambda: False)
    assert _by_id(ui._wizard_view(), "dataset").value is None
    first = _text(ui._on_dataset(None, [{"label": "TEP", "value": "tep_tp"}])[0])
    assert "無法載入資料集" not in first and "請在上方下拉選單選擇" in first, first
    monkeypatch.setattr(demo, "demo_data_ready", lambda: True)
    assert _by_id(ui._wizard_view(), "dataset").value == "tep_tp"


def test_ta4b_3_auto_mode_text_does_not_claim_a_suggestion_exists():
    """T-A4b-3 WHY（N8）：選自動建議時固定顯示綠字「系統已提出平穩候選段」，自動建議算不出來（N1）或找不到段時同一畫面
    互相矛盾。這一句改成不論有沒有結果都成立的說明（結果與原因寫在下方讀數），不用表示成功的綠色。"""
    from frontend import demo_app as ui
    first = _by_id(ui._wizard_view(), "gm-auto").children[0]
    assert "系統已提出" not in first.children and "核對操作與品質紀錄" in first.children, first.children
    assert first.style.get("color") != ui._OK


def test_ta4b_4_model_check_hides_the_old_message_and_says_it_is_computing():
    """T-A4b-4 WHY（N6）：「用所選模型檢查」大檔要 2～4 分鐘（檢查點 1 實測 114～216 秒），期間畫面還留著上一次的
    「檢查未完成」，試用者以為失敗、重按。照 UI-G1 計算中鎖定的寫法（callback 的 running）：算的時候藏起舊訊息、在按鈕
    下方寫「正在檢查…約 2～4 分鐘」、停用這個工具的整組欄位與按鈕和上方的資料版本選單；算完照舊顯示新結果。超過 1 分鐘
    的計算照 G1 §1.1（使用者選擇 #3）不鎖整頁：頂端計算中提示寫出實測時間（附出處）與「可以先到其他頁」。"""
    from frontend import data_workspace as fdw
    from frontend import demo_app as ui
    [c] = [c for c in ui.app._callback_list if "dm-eval-message.children" in c["output"]]
    on, off = c["running"]["running"], c["running"]["runningOff"]
    assert on["ui-busy-data_check.data"] is True  # 既有：頂端提示（同一個擁有者，T-K1）
    assert on["dm-eval-message.style"] == {"display": "none"} and off["dm-eval-message.style"] == {}
    assert on["dm-eval-busy.style"] == {"display": "block"} and off["dm-eval-busy.style"] == {"display": "none"}
    assert on["dm-eval-fields.disabled"] is True and off["dm-eval-fields.disabled"] is False
    assert on["dm-eval-fields.className"] == "dm-fieldset pg-tool-busy" and off["dm-eval-fields.className"] == "dm-fieldset"
    assert on["dm-snapshot.disabled"] is True and off["dm-snapshot.disabled"] is False  # 算到一半不能換資料版本
    busy = _by_id(ui.app.layout, "dm-eval-busy")
    assert busy.style == {"display": "none"} and busy.children == fdw.EVAL_BUSY_TEXT and "2～4 分鐘" in busy.children
    assert "2～4 分鐘" in wb.BUSY_LABELS["data_check"][1] and wb.BUSY_LABELS["data_check"][2] is False  # 不鎖整頁（D9）


def test_ta4b_5_acceptance_card_folds_library_warnings_into_technical_details():
    """T-A4b-5 WHY（N7）：驗收卡把計算套件的英文警告（例如 24 行「Determinant has increased; this should not happen…」）
    直接列在主畫面，看起來像出錯、又看不懂。不含中文的警告收進「技術細節」（原文保留，回報時可附上）；系統自己寫的
    中文提醒（例如段外無法評分）照舊在主畫面。"""
    from test_acceptance_outside import NOW, _acc
    acc, _bundle = _acc("synthetic", golden=(0, 300))
    eng = ["Determinant has increased; this should not happen: log(det) > log(previous_det) (-1.234 > -1.240). "
           "You may want to try with a higher value of support_fraction (current value: 0.502).",
           "Determinant has increased; this should not happen: log(det) > log(previous_det) (-2.000 > -2.010). "
           "You may want to try with a higher value of support_fraction (current value: 0.502)."]
    zh = "基準段外 1 段無法評分（資料有缺），已排除。"
    card = wb.acceptance_card({**acc, "warnings": [*eng, zh]}, NOW)
    full = _text(card)
    [details] = [n for n in _walk(card) if type(n).__name__ == "Details" and "Determinant" in _text(n)]
    inside = _text(details)
    assert full.count("Determinant") == inside.count("Determinant") == 2, full  # 主畫面沒有英文警告
    assert details.children[0].children == "技術細節" and "計算套件的英文警告 2 則" in inside, inside
    assert zh in full and zh not in inside  # 中文提醒照舊在主畫面
    assert "計算套件的英文警告" not in _text(wb.acceptance_card({**acc, "warnings": [zh]}, NOW))  # 沒有就不寫


def test_ta4b_6_unchecked_confirmation_says_to_tick_it_again(tmp_path, monkeypatch):
    """T-A4b-6 WHY（N15）：「用原模型檢查」改了機台、產品、參數對應、單位、取樣間隔、視窗起算時間，或換了模型／資料
    版本，「已核對…」勾選會被清掉（reset_confirmation、model_mapping，刻意的）；按下去的錯誤卻只說「請填姓名與依據…」，
    姓名、依據明明都填了，試用者找不到哪裡錯。沒勾時要直接說「請勾選…」並說明改過欄位要重新勾；姓名或依據也沒填時一起講。
    沒勾就不送出：不呼叫後端（不載入模型、不寫「running」工作紀錄、不建報告）——只比報告數分不出改前改後（舊程式後端
    也拒絕、也不建報告），所以用 spy 鎖「沒有送出」。"""
    from frontend import data_workspace as fdw
    from health_index.deploy.data_workspace import DataWorkspace
    from test_ui_next_step_g4 import _evaluated
    calls, workspace, _sid, _done = _evaluated(tmp_path)
    before = len(workspace.reports())
    orig, sent = DataWorkspace.evaluate, []

    def spy(self, *args, **kwargs):
        sent.append(args[:1])
        return orig(self, *args, **kwargs)
    monkeypatch.setattr(DataWorkspace, "evaluate", spy)
    msg = _text(calls["evaluate"](2, *calls["_eval_args"], "engineer", "fixture contract", [])[0])
    assert "請勾選「已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點」" in msg, msg
    assert "重新勾選" in msg and "請填姓名與依據" not in msg, msg
    msg = _text(calls["evaluate"](3, *calls["_eval_args"], "", "fixture contract", None)[0])
    assert "請填核對人姓名／工號與核對依據，並勾選" in msg and "重新勾選" in msg, msg
    assert sent == [] and len(workspace.reports()) == before  # 沒勾就不送出（修訂時實跑：未改的程式送出 1 次）
    assert fdw.CONFIRM_LABEL == "已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點"  # 勾選框原文不變
```

### 5.4 變異測試（撰寫時在試作複本實跑：每個變異改一處、跑新測試檔、還原；**M1–M19 全被抓到**。修訂新增的 M5b、M20、M21 沒有實跑，NOT VERIFIED）

| # | 變異 | 抓到的測試 |
|---|---|---|
| M1 | `auto_golden` 的 `except Exception` 改成 `except ImportError`（不包例外） | T-A4b-1 |
| M2 | 白話訊息後面接 `str(exc)`（英文進主畫面） | T-A4b-1 |
| M3 | `memory = isinstance(exc, Exception)`（一律說成記憶體） | T-A4b-1 |
| M4 | `MANUAL_RANGE_HINT` 改字（和 TF-2 黃框不一致） | T-A4b-1 |
| M5 | **預判**：`e - s > 500` 時不算、直接拋 `AutoSuggestFailed`（改到算得出來時的結果）——只代表**低門檻** | T-A4b-1（反向那段） |
| M5b | **預判（高門檻）**：`e - s > 40_000` 時不算、直接拋 `AutoSuggestFailed`（依記憶體估算的預判在 6 萬筆也會觸發，同類） | T-A4b-1（6 萬筆那段）；門檻 ≥ 6 萬列的預判測試抓不到，靠 §3.6 第 6 點的程式審查 |
| M6 | `extra` 沒放 `fail`（黃框沒出現） | T-A4b-1 |
| M7 | 讀數「目前沒有自動建議的段」照舊綠字 | T-A4b-1 |
| M8 | `_golden_preview` 的 `except _wsd.AutoSuggestFailed` 改成 `except KeyError`（照舊寫「無法自動建議：…」） | T-A4b-1 |
| M9 | `_initial_dataset` 一律 `"tep_tp"` | T-A4b-2 |
| M10 | `_initial_dataset` 一律 `None`（有示範資料時也不預選） | T-A4b-2 |
| M11 | `gm-auto` 照舊「系統已提出平穩候選段」綠字 | T-A4b-3 |
| M12 | `running` 不藏 `dm-eval-message` | T-A4b-4 |
| M13 | `running` 不顯示 `dm-eval-busy` | T-A4b-4 |
| M14 | `BUSY_LABELS["data_check"]` 照舊 `None` | T-A4b-4 |
| M15 | 英文警告照舊放主畫面（`if True:`） | T-A4b-5 |
| M16 | 中文提醒也收進技術細節（`if False:`） | T-A4b-5 |
| M17 | 沒勾照舊送後端（拿掉 `evaluate` 的檢查） | T-A4b-6 |
| M18 | 姓名空白時不一起講 | T-A4b-6 |
| M19 | 不說要重新勾 | T-A4b-6 |
| M20 | 沒勾時照舊先送後端 `store().evaluate`，失敗後才把訊息換成 `confirm_missing_text`（訊息對、報告數也不變） | T-A4b-6（spy） |
| M21 | `BUSY_LABELS["data_check"]` 的 `page_lock` 照舊 `True`（整頁鎖） | T-A4b-4（另外 T-K4 也會紅） |

實作者在 repo 上重跑這 22 個（`batch_protocol.md` 的變異步驟）；有存活的 → 補斷言，不改規格的行為。另有一個測試**不鎖**、只靠程式審查的變異：`_golden_preview` 把例外物件存成 `failed`（§3.4(3)、§3.6 第 6 點）。

---

## 6. 既有測試要改的期望值

**1 處（修訂時加，§11 D9）**：`tests/test_ui_common_g1.py::test_tk4_long_and_startup_computations_only_lock_their_own_tool` 的 `long_ops` 加 `"data_check"`，成為 `("segview", "api_test", "api_pull", "wiz_api_pull", "dataset_preview", "data_check")`；docstring 的長計算清單補「用原模型檢查（2～4 分鐘，A4b）」。依據：G1 §1.1 長計算列「使用者按下的長計算（通常 ≥ 60 秒）…不鎖整頁」、`docs/design/user_choices.md` 第 3 列「超過 1 分鐘的計算不鎖整頁（只停用那個工具）｜已落地」、檢查點 1 實測 114～216 秒。這是期望值跟著已定的規則走，**不是**放寬：T-K4 其餘斷言（頂端寫「其他頁」、組合控制項不停用、其他 op 全部整頁鎖）照舊。先改這一行再改 `BUSY_LABELS`（紅→綠）；commit 訊息與 devlog 寫明。

**其餘沒有。** 撰寫時在試作複本跑 §3.6 第 2 點的 18 個檔：未改與試作的複本失敗集合相同（只差 §10-8 那條搶 CPU 的併發測試）。逐條看過、預期不受影響的見 §2.7。用 TEP 或 `docs/` 的那幾條（`test_workbench_ui.py`、`test_assets_demo.py`、`test_fit_plan.py` 一部分、`test_line_page_l1.py::test_tu21_…`、`test_workspace_datasets.py` 2 條、`test_acceptance_outside.py` 1 條）複本跑不了，**實作者在 repo 裡確認綠**；若有一條因本批變紅 → 照 §2.7 的理由判斷是不是真的行為改變，是就停下回報、不要自己改期望值。

---

## 7. 行為驗證（第二位檢查者在隔離環境實際操作；port **8360**）

撰寫時**沒有開瀏覽器**（NOT VERIFIED 於瀏覽器）；下面的「預期」是 §3 的畫面文字與試作直接呼叫畫面函式的結果。看到不同就記下。

### 7.1 隔離、資料與啟動

1. 建 `<V>`（自己暫存區下的**絕對路徑**）。**不得**指向 repo `data/`、不得用相對路徑、不得建 junction／symlink。開始與結束各記一次 `D:\` 根目錄與 repo 根目錄的清單（`D:\tmp`、`D:\inside_tmp.html` 是使用者原有的），結束時比對沒有多出東西。
2. 產生資料（在 repo 根目錄；`docs/handoff/tools/trial_sim/README.md`）：`mkdir <V>\sim <V>\speed`；`.venv\Scripts\python.exe docs\handoff\tools\trial_sim\gen_data.py <V>\sim`；`.venv\Scripts\python.exe docs\handoff\tools\trial_sim\gen_dirty.py <V>\speed --set speed`（得到 `speed_22p_fit.xlsx`、`speed_60p_fit.xlsx`、`speed_8p_100k.xlsx` 與 `answers.json`；sha256 照 README 核對，不同時以當次 `answers.json` 為準）。
3. 啟動腳本照 TF-2 規格 §7.1 第 4 步（`verify_tf2_server.py` 改名 `verify_a4b_server.py`，內容相同：先設 `HEALTH_INDEX_DATA_DIR=<V>\ws`、`HEALTH_INDEX_MODELS_DIR=<V>\models` 再 import `demo_app`，assert 兩者在 `<V>` 下，印 PID 與 `demo_data_ready`）。**工作目錄 `<V>`**（沒有 `data/tep`＝試用包的情況），`PYTHONPATH="D:/奇美/PIMS資料分析/src;D:/奇美/PIMS資料分析"`。背景執行 `"D:/奇美/PIMS資料分析/.venv/Scripts/python.exe" <V>/verify_a4b_server.py <V> 8360`，確認印出 `demo_data_ready: False`，記下 PID（`netstat -ano | grep :8360` 核對）。結束時**只停這個 PID**。
4. **記憶體安全**：N1 的步驟會讓伺服器嘗試配置 21～37 GiB。開發機（31.2 GB）在檢查點 1 是立刻失敗（`MemoryError`）。做第 7.2 第 3 步時開著工作管理員看這個 PID 的記憶體：**超過 20 GB 或 60 秒畫面沒有結果** → 立刻停這個 PID，記下「沒有拋錯而是吃記憶體」（＝§10-2 的情況，交主代理），N1 改以 pytest T-A4b-1 為準；不要讓整台電腦卡住。

### 7.2 操作路徑與預期

**A. 第①關（N5）**

1. 瀏覽器開 `http://127.0.0.1:8360/`（資料管理還沒有資料）→ 監控設定 →「新增監控製程」：從按下到畫面穩定的前 5 秒，第①關**不出現**紅字「無法載入資料集」；看到的是棕字「請在上方下拉選單選擇…」或「資料管理裡還沒有資料版本：…」。「資料從哪裡來？」開頭可能先顯示「示範資料」再跳成「資料管理裡的資料版本」（已知，§1）。關掉精靈。

**B. 第②關自動建議算不出來（N1、N8）**

2. 資料管理匯入 `<V>\speed\speed_22p_fit.xlsx`：時間欄「時間」、時區 Asia/Taipei、取樣 60 秒、機台填固定值 `L1`、產品欄「產品」、模式欄「模式」、22 個參數全勾、單位照 `answers.json` 那一份的 `units_by_column`（或全部 `unitless`）→ 保存（約 25～30 秒）。
3. 監控設定 → 新增監控製程 → 選這份資料、參數全選 → 第②關（預設「自動建議：穩定優先」）。**預期**：自動建議那一塊的說明是灰字「自動建議的結果寫在下方（自家資料另寫期間與產品；算不出來時寫原因與改用的方法）。請先核對操作與品質紀錄；本流程的自動選段不等於品質放行。」（**沒有**綠字「系統已提出平穩候選段」）；讀數橘字「目前沒有自動建議的段（原因見下方）」，下面黃框標題「自動建議算不出來」、內文「最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；台灣時間 〔answers.json 的 first_time〕～〔last_time〕，列 [0:75581]）有 75,581 筆，自動建議要在這一整段上計算，需要的記憶體超過這台電腦能用的（大約和筆數的平方成正比），所以這次沒有建議。請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。」，再下面小字「系統訊息（回報問題時可附上）：Unable to allocate 21.3 GiB for an array with shape (2856205990,) and data type float64」。**黃框以外沒有英文**。
4. 改「自動建議：長度優先」→ 同一個黃框。按「重新自動挑選」→ 同一個黃框。按「試算加強檢查會不會開」→「試算無法完成：最早一段夠長、每個勾選參數都有變化的連續乾淨資料（…）有 75,581 筆，…請改用「進階：自選連續區間」…」（沒有英文）。
5. 改「進階：自選連續區間」拉到約 [0:21600]（README：前 15 天正常）→ 讀數「已選連續區間 [0:21600]　約 21600 筆」＋期間一行（TF-2），沒有黃框。不必建模。關掉精靈。

**C. 用原模型檢查（N6、N15；用 10 萬列那份，檢查約 2.75 分鐘）**

6. 匯入 `<V>\speed\speed_8p_100k.xlsx`（同第 2 步的設定，8 個參數）→ 新增監控製程 → 選它、參數全選 → 第②關先確認預設的自動建議同樣出現「自動建議算不出來」（10 萬列，系統訊息是 `Unable to allocate 37.3 GiB …`；照第 4 點的記憶體安全）→ 改自選連續區間 [0:21600] → 勾兩個確認、填核對人與依據 → 第④關建模 → 啟用（「可以啟用」或「效能未驗證」皆可；不能啟用就照實記下，改用 `trial_sim` 的 L1 照 TF-3 規格 §7.2 A 建一條能啟用的線，再用 `<V>\sim\L1_2026-10a.csv` 做第 7～9 步，計算中只會出現幾秒）。
7. 資料管理 → 選 `speed_8p_100k` 那份資料版本 →「用原模型檢查」→ 選剛啟用的版本 → 核對人、依據填好、單位照建模那份 → **先不勾**「已核對…」→ 按「用所選模型檢查」。**預期**：黃色「檢查未完成／請勾選「已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點」，再按「用所選模型檢查」。改過機台、產品、參數對應或單位、取樣間隔、視窗起算時間，或換了模型／資料版本之後，這個勾選會自動清掉，要重新勾選。」；「已保存的檢查報告」沒有多一份。
8. 勾「已核對…」→ 改一下「視窗起算時間」再改回來 → 勾選被清掉（既有）→ 再按 → 同第 7 步的訊息。
9. 勾選 → 按「用所選模型檢查」。**預期（計算中，約 2～3 分鐘）**：第 7 步那個黃框**消失**；按鈕下方灰字「正在用所選模型檢查這份資料；2.8 萬～10 萬列的檔約要 2～4 分鐘，算完結果會出現在這裡。」；③ 整組欄位與按鈕變淡、點不動（下拉、對應表、勾選框、按鈕都試點一下）；②「選擇資料版本」點不動；頂端提示「正在檢查這份資料… 已等 N 秒（2.8 萬～10 萬列的檔約 2～4 分鐘）。可以先到其他頁，算完回來看結果。」並每秒更新；**頁首分頁與其他頁按得動**（不鎖整頁，D9）。
   - **不通過（停下回報，不能只記下）**：按鈕下方那句沒出現、第 7 步的黃框沒藏、或 ③ 的按鈕／欄位、「選擇資料版本」還按得動 → N6 沒修好。這幾項和頂端提示靠同一個 callback 的 `running`，一起沒出現代表 `running` 整個沒套用（檢查點 1 G2 看到的就是這樣：按鈕照常能按、還留著紅字），要查原因。
   - **照實記下、不擋本批**：只有頂端提示沒出現（其他都對）→ 記下，交主代理（G1 的範圍，§10-3）。
10. 算完：按鈕下方那句消失、「檢查完成並已保存報告」與兩顆「下一步」出現，畫面捲到結果（G1 §1.4，既有）；欄位與「選擇資料版本」恢復可用、不再變淡。記下實際秒數。（選做）再檢查一次，算的時候切到「監控設定」再回來：結果照常出現在 ③。

**D. 驗收卡（N7，選做）**

11. （選做，要多產 `--set dirty` 一組，約多 10 分鐘）照檢查點 1 G2 的做法用 `dirty_L2_mode.xlsx` 建模（A4 §5 N7 出現 24 則英文警告的那份）→ 驗收卡主畫面**沒有** `Determinant…`；展開最下方「技術細節」看到「計算套件的英文警告 N 則（原文，回報問題時可附上；上面的數字照常算完）：」與原文。沒有出現英文警告就記「這次沒有警告」，以 pytest T-A4b-5 為準。

**E. 收尾**

12. 停伺服器（只停自己的 PID）；確認 `data/workspace/catalog.sqlite3` sha256 不變、`data/models` 不存在、`D:\` 與 repo 根目錄清單和開始時相同。
13. （選做）在 repo 根目錄另起一次（工作目錄＝repo，`demo_data_ready: True`）：第①關資料下拉照舊預選示範資料。

---

## 8. 文件

### 8.1 操作手冊 `docs/operator_manual.html`（第 1 個 commit）

以文字搜尋定位（撰寫時在 `d560b8c`；A5 也在改這個檔，以當時內容為準）：

1. 「挑合格正常資料作基準」那一條（搜尋「出現「自動建議的結果不可信」時」）：那一句之後加「出現「自動建議算不出來」（最前面一段連續正常的資料很長、電腦記憶體不夠時會這樣）也一樣改用「進階：自選連續區間」；黃框下方的「系統訊息」是系統原文，回報問題時可附上。」
2. 「選原模型，核對適用範圍」那一條（搜尋「填核對人及依據，再勾確認」）：之後加「改了機台、產品、參數對應或單位、取樣間隔、視窗起算時間，或換了模型／資料版本，勾選會自動清掉，要最後再勾一次；沒勾就按，畫面會提醒。」
3. 「執行檢查，保存報告供回看」那一條（搜尋「按「用所選模型檢查」，成功後自動顯示報告」）：「按「用所選模型檢查」」之後加「（2.8 萬～10 萬列的檔約要 2～4 分鐘，算的時候按鈕下方寫「正在用所選模型檢查…」，這一區的欄位與「選擇資料版本」暫時不能改；可以先到其他頁，算完回來看結果）」。
4. 「按「建立模型」，看驗收與警告」那一條（搜尋「看驗收與警告」；修訂時在 `d560b8c` 是第 118 行、A5 工作樹第 121 行）：在那個 `<p>` 的最後（`</p>` 之前，「…都會提醒這一點。」之後）加「驗收卡最下方「技術細節」收著計算套件的英文警告原文，回報問題時可附上。」（修訂時查：手冊沒有「技術細節」「驗收卡」字樣，這一條正好叫人看警告，所以定案加在這裡。）

改完確認新句不含 `_BANNED` 的字（`test_line_page_l1.py`）。

### 8.2 試用指南 `docs/guides/restricted_network_trial.md`（**留到檢查點 2**，前例 TF-1～TF-3）

本批不改指南（指南跟著程式版本走，檢查點 2 照當時畫面驗過再改）。在 devlog「已知限制／留給檢查點 2 指南更新」與 `progress_log.md` 那一列列出下面各處（**以文字搜尋定位**，行號只供參考；撰寫時在 `d560b8c` 的指南找到）。也併進 A4_result §7.3 指南待辦第 2 列（「自動建議不可信或出錯（H7、N1）」）與第 7 列（N15）。

1. 1.3 第 5 條（約 L200，搜尋「「自動建議」可能只挑最前面幾個小時」）：加「最前面一段連續正常的資料很長時（實測 7.5 萬、10 萬列；記憶體越小，越短就會這樣），會出現黃框「自動建議算不出來」，一樣改用「進階：自選連續區間」」。
2. 5.3（約 L846～858，搜尋「選段方式：」「用目前的畫面建模時」）：同上一點；第②關自動建議那一塊的說明已改成「自動建議的結果寫在下方（自家資料另寫期間與產品；…）…」（不再寫「系統已提出平穩候選段」）。
3. 6.8（約 L1075，搜尋「填核對人與依據、勾確認，按「用所選模型檢查」」）：加「改了機台、產品、參數對應或單位、取樣間隔、視窗起算時間，或換了模型／資料版本，勾選會被清掉，最後再勾；大檔約 2～4 分鐘，算的時候按鈕下方寫「正在用所選模型檢查…」、這一區的欄位暫時不能改，不要重按；可以先到其他頁，算完回來看結果」。（A4_result §7.3 第 7 列「最後才勾」照舊保留。）
4. 3 章電腦需求「記憶體」那一列（約 L307，搜尋「最低需求沒有量過」）：加「建模的自動建議要的記憶體約 20×筆數² 位元組（筆數＝最前面一段夠長、每個參數都有變化的連續正常資料的列數；2 萬列約 7.5 GiB、3 萬列約 17 GiB）；記憶體不夠時畫面會說算不出來、請改用自選連續區間；**第②關選自動建議後超過約 N 分鐘畫面沒有結果，就改用「進階：自選連續區間」**」（估算式出處：本規格 §2.1；N 由檢查點 2 在試用電腦或記憶體較小的電腦上量過再填，量不到就寫「量不到，NOT VERIFIED」，不得編數字；超過實體記憶體時會不會變慢而不拋錯，NOT VERIFIED，§10-2）。
5. 第 8 章回報問題（搜尋「回報」）：加「黃框下方的「系統訊息」、驗收卡「技術細節」裡的英文警告，回報時一起附上」。
6. （另一份文件）部署指南 `docs/guides/deploy_guide.md` 「檢查並讀報告」那一步（修訂時約 L398，搜尋「按「用所選模型檢查」，等待顯示保存成功」）：同第 3 點（加 2～4 分鐘、算的時候這一區不能改、勾選會被清掉要最後再勾）。**本批不改**（A5 正在改這個檔；跟指南一起留到檢查點 2）。

沒有示範資料時第①關的紅字（N5）指南沒有寫過（撰寫時搜尋「無法載入資料集」沒有結果），不列。

### 8.3 devlog `docs/devlog/<實作當天>.md` 一節與 devlog 索引（第 1 個 commit）

當天的檔已存在 → 檔尾加一節 `# A4b 檢查點 1 補修（自動建議算不出來時指路等）`；不存在 → 新建（第一行 `# <日期> — 檢查點 1 補修（A4b）`，空一行後寫「依據：docs/handoff/checkpoints/A4_result.md §5；規格 docs/handoff/specs/A4b.md。」）。小節「做了什麼／與規格不同之處／驗證／已知限制」：

- 做了什麼：N1、N5、N6、N7、N8、N15 各一句；擇定「只攔截、不預判」一句理由（§11 D1）；「用原模型檢查」改成不鎖整頁、T-K4 期望值改 1 處的依據（§11 D9；交 G1 的負責人知悉）；自動選段的算法與結果、偵測器數學不改（H7）。
- 與規格不同之處：照實寫（沒有就寫「無」）。
- 測試：新增 6 條（各寫「既有測試沒有覆蓋這一點」）；既有測試沒有改期望值；重複檢查（§5.1）。
- 驗證：先紅 6 條、修正後全綠、受影響測試檔與通過數、全套通過數、mypy 淨新增 0、變異 M1–M19、兩位獨立驗證者結論、行為驗證（port 8360）看到的文字與「用原模型檢查」實際秒數、頂端計算中提示有沒有出現（§10-3）。
- 已知限制：記憶體比開發機小的電腦上，介於「放得進分頁檔、放不進實體記憶體」的長度可能不拋錯而是變慢，第②關沒有計算中提示（§10-2；「依實體記憶體總量預判」待使用者裁決）；沒有示範資料時第①關「資料從哪裡來？」開頭仍會跳一下（§11 D4）；按「重新自動挑選」失敗時會算兩次（既有）；其他用 rbf 變點的地方沒查（§10-10）；候選比較頁的英文計算提示沒收（§1，TF-4／UI-W）；檢查算的時候在 ① 匯入新資料版本會改掉 ② 的選擇（§10-14）；§8.2 檢查點 2 指南待辦（逐條原文，含部署指南第 6 點）。
- **G5a 盤點**：§4 最後一項列的新字串。
- 使用者資料：sha256 不變、`data/models` 不存在。

**devlog 索引 `docs/devlog/README.md`**：照 `batch_protocol.md` §7。重產 `docs/index.html`：`.venv/Scripts/python.exe tools/build_docs_index.py`，再跑 `--check`（前例 TF-1～TF-3）。

### 8.4 設計與檢查點註記（**第 2 個 commit**：要寫第 1 個 commit 的短雜湊，第 1 個 commit 寫不進自己的雜湊）

- `docs/handoff/checkpoints/A4_result.md` §5.1 N1、N5 兩列與 §5.2 N6、N7、N8、N15 四列最後，各加「→ A4b（<短雜湊>）已處理」。這個檔若有別人未 commit 的改動（`git status --short`）→ 不改，在 `progress_log.md` 那一列註明「A4_result 待同步（A4b）」。
- `docs/handoff/pending_decisions.md` H7：**不改**（本批沒有改自動選段，H7 仍待使用者）；只在 devlog 寫「大檔英文錯誤已由 A4b 改成白話指路，H7 問句的『大檔的英文錯誤另外處理』已處理」，交主代理決定要不要改問句。

### 8.5 交接檔（第 2 個 commit）

下面的 `<短雜湊>`＝第 1 個 commit（7 碼），不得留佔位字串。這些檔有別的代理在改：動工時看狀態，已有 A4b 的列就改那一列，沒有就照當時格式加；不要動別人的段落。

- `docs/handoff/README.md` §2.2：A4b 那一列狀態改 `✅ <短雜湊>`（主代理插批時加的列；沒有就照格式加在 A5 之後）。
- `docs/handoff/progress_log.md` 表格第一列之前加一列：`| <日期> | Codex（或 Claude） | A4b 檢查點 1 補修 | <短雜湊> | <全套 pytest 通過數> | 新增 6 條、既有測試期望值不改；擇定只攔截不預判（H7 不改結果）；<獨立複審結論一句>；<頂端計算中提示有沒有出現>；指南待檢查點 2（共 6 處，含部署指南 1 處）；<A4_result 已同步／待同步> |`。
- `docs/handoff/checkpoint.md`：改寫成「A4b 完成（<短雜湊>），下一步〔照 README §2.2 的下一批〕」。
- `docs/handoff/specs/README.md` 狀態表：A4b 那一列（審查後由主代理加）「審查」欄最後加「；已實作 `<短雜湊>`」。

### 8.6 兩個 commit（前例 17a、TF-1～TF-3）

**第 1 個 commit**（程式、測試、產品文件）：§0「預估改動檔案」的 4 個程式檔、`tests/test_a4b_checkpoint1_fixes.py`、`tests/test_ui_common_g1.py`（§6 的 1 處）、`docs/operator_manual.html`、`docs/devlog/<日期>.md`、`docs/devlog/README.md`、`docs/index.html`。
第一行：`fix(ui): 自動建議算不出來時白話說明並指路自選區間、沒有示範資料時第①關不閃紅字、用原模型檢查加計算中提示與勾選提示、驗收卡英文警告收進技術細節（A4b，檢查點 1 補修）`
內文：依據（檢查點 1 A4_result §5、規格 specs/A4b.md）；做了什麼（N1、N5～N8、N15）；擇定（只攔截不預判；用原模型檢查照 G1 不鎖整頁，T-K4 期望值改 1 處與依據）；與規格不同之處（若有）；驗證（先紅 6 條、全套通過數、mypy 淨新增 0、變異 M1–M19、行為驗證 port 8360）；已知限制一兩句；最後一行照 `batch_protocol.md` §7。

**第 2 個 commit**（交接同步）：§8.4 的註記（`A4_result.md` 乾淨時）與 §8.5 的檔。第一行：`docs(handoff): 進度同步——A4b 完成（<第 1 個 commit 短雜湊>）`。

不要 `--amend`；兩個 commit 都不推（使用者 2026-10-14：平常每批只存本機；推送由主代理照使用者指示另做）。

---

## 9. 風險與禁止事項

- **不得改**：`preprocess/segment.py`、`adapters/dataframe.py`（`_auto_select_golden`、`detect_change_points` 的呼叫、警告字面）、`config.py` 的變點參數、`detectors/`、`acceptance.py` 存的 `warnings`、後端 `score_snapshot` 的訊息、`reset_confirmation` 的觸發條件、`_build`／`_fwer_try`／`_auto_golden`（17a 鎖 `_build` 每個出口 5 個值）。
- **不得預判**（依列數、可用記憶體或實體記憶體總量跳過計算）：H7 先不改結果（§11 D1；M5、M5b 會被 T-A4b-1 抓到，門檻更高的靠 §3.6 第 6 點的程式審查）。
- **不得把例外物件存進區域變數、`Store` 或模組變數**（`_golden_preview` 的 `failed` 只存 `(str(exc), exc.detail)`）：存例外物件會經 traceback 留住變點計算已配置的大陣列，要等循環垃圾回收才放掉（§3.4(3)）。
- **`try` 只包 `_auto_select_golden` 那一個呼叫**：包到前面會把「沒有夠長的乾淨資料…」與點名不動參數的訊息換掉（T-TF2-7 紅）；包到後面會把「挑出來的子段不夠長就整段」的判斷也吞掉。
- **英文原文不得進白話訊息**（`str(AutoSuggestFailed)`）：試算與建模直接顯示 `str(例外)`，原文只在第②關「系統訊息」小字。
- `except _wsd.AutoSuggestFailed` 要排在 `except Exception` **之前**。
- **`running` 不得輸出 `dm-eval-message.children`**（和 callback 自己的輸出搶，§3.5(3)）。`dm-eval-fields.className` 的結束值必須是原本的 `'dm-fieldset'`（否則算完整組欄位一直變淡、點不到）。
- `CONFIRM_LABEL` 的字不得改（勾選框原文；指南與手冊引用）。
- `_has_cjk` 判斷「系統自己的提醒」靠「含中文字」：之後若有人寫了全英文的系統提醒，會被收進技術細節（可接受：本專案畫面文字一律中文）。
- 行為驗證時大檔自動建議會嘗試配置數十 GiB：照 §7.1 第 4 步盯記憶體，只停自己的 PID。
- 動工時 A5 已 commit；若 A5 之後又有別的批改到同一批函式，照 §3.0 處理。

---

## 10. 不確定處（NOT VERIFIED）

1. **瀏覽器**：撰寫者沒開瀏覽器；§7 的畫面是照程式與試作推的。Dash 對 `running` 的 `style`／`disabled`／`className` 開始與結束值的套用、`Fieldset` 的 `disabled` 加 `pg-tool-busy` 是否真的讓按鈕、下拉與對應表點不動、`dm-snapshot` 是否點不動、不鎖整頁後頂端提示的文字，都要 §7.2 第 9、10 步確認。
2. **記憶體比開發機小的電腦**（D1 的代價）：峰值約 20×n² 位元組是撰寫時用 `tracemalloc` 在 n＝2,000～6,000、8 個參數量到的（三個 n 都是 20.00、常駐 8.00；審查者在 n＝2,000、3,000 重量也是 20.0），外推到幾萬列沒有量；PELT 本身另外的記憶體沒算。依這個估算（下面都是推算，NOT VERIFIED）：可用記憶體 4／8／12／24 GiB 時，算得完的最長一段約 1.5／2.1／2.5／3.6 萬列；實體記憶體總量 8／16／32 GiB 全部可用時約 2.1／2.9／4.1 萬列（實際可用更少，16 GB 的電腦可用約 10 GiB 時約 2.3 萬列）。超過實體記憶體、但沒超過「記憶體＋分頁檔」上限時，Windows 可能用分頁檔**變得很慢而不是拋 `MemoryError`**（16 GB＋同大小分頁檔約落在 2.3～4.1 萬列；每分鐘一筆的資料一個月是 43,200 列，正好在附近）。這種情況第②關的自動建議**沒有計算中提示**，畫面會停著——也是「照預設卡住」，只攔截解決不了；§7 在 31.2 GB 的開發機驗不到（檢查點 1 兩份大檔都是立刻失敗）。試用電腦記憶體未知（指南 L307「最低需求沒有量過」）。處理：(a) 指南先寫「超過約 N 分鐘沒反應就改用自選連續區間」（§8.2 第 4 點，N 檢查點 2 量）；(b)「依實體記憶體總量預判」列為選項交主代理併 H7 問使用者（§0、§11 D1）；(c) 碰到時照實記下（列數、電腦記憶體、等了多久）。
3. **頂端計算中提示**有沒有出現：檢查點 1 三組描述不一致（A4 §9）。按鈕下方那句、藏舊訊息、停用欄位和頂端提示**靠同一個 callback 的 `running`**；G2 看到「按鈕照常能按、還留著紅字」，可能是那一場 `running` 整個沒套用，若是這樣新加的幾項也一樣不會出現。所以這幾項都要在瀏覽器確認（§7.2 第 9 步的通過與不通過判準）；只有頂端沒出現時照實記、交主代理（G1 的範圍，不在本批修）。
4. 藏起 `dm-eval-message` 之後，算完是否照舊自動捲到結果（`autoscroll_js` 看「可見、沒鎖、頂端不在視窗內」；結束時 `style` 與鎖同一批恢復，推測會捲）：§7.2 第 10 步確認。
5. N5：沒有示範資料時其他畫面不依賴 `dataset` 一開始就是 `tep_tp`（讀程式：用到它的 callback 都是精靈裡的、或在沒有 TEP 時本來就失敗）；§7.2 第 1、13 步確認。
6. 試作複本缺 `data/tep`、`docs/`：用到它們的測試（§6）只能在 repo 裡確認。全套、mypy 沒跑。
7. §7.2 第 3 步 S22 的期間與 `列 [0:75581]` 是照程式推的（速度檔整份是一段乾淨資料，A4_result §11.1 第 12 列）；時間照當次 `answers.json`。
8. `test_data_workspace.py::test_concurrent_import_has_one_visible_snapshot`：兩個複本同時跑時在試作複本失敗一次，單獨重跑 3 次都通過；本批沒改它測的程式（`deploy/data_workspace.py` 的匯入）。repo 全套若失敗，先單獨重跑；仍失敗 → 停下回報（不是本批造成也要記）。
9. `MemoryError` 的子類：numpy 2.2.6 實測 `_ArrayMemoryError` 是 `MemoryError` 的子類；其他版本沒查（`requirements.txt` 沒鎖 numpy 版本）。
10. 其他用 rbf 變點的地方（`preprocess/features.py` 的 `ssd`；資料分析「比較歷史時段」的穩態偵測）大檔會不會同樣出錯沒查。
11. sklearn「Determinant has increased」警告對驗收數字有沒有影響沒查；所以卡片只寫「上面的數字照常算完」，不寫「不影響結果」。
12. 「用原模型檢查」2～4 分鐘是開發機（Ryzen 9 8940HX、Silent 模式）實測；試用電腦可能更久。
13. `_auto_failed` 是在 `except` 裡執行的：時間格式化若出錯（例如時間沒有時區），使用者會看到串接的英文錯誤。自家資料匯入、讀回時都已統一成 UTC，寫法與 TF-2 的 `_flat_hint` 相同，本批不加退路（審查處理表第 17 點）；碰到時照實記下。
14. 不鎖整頁之後（D9），檢查算的時候 ①「加入另一份資料」仍可用：保存新資料版本會把 ②「選擇資料版本」改成新的那份，並清掉 ③ 的對應與勾選（`model_mapping`）；算完的結果訊息、報告仍是原本那份資料的（報告內容寫著它用的資料與模型），只是和 ② 的選擇對不上。也可能和其他頁的計算同時跑（伺服器同時算兩件事，與 G1 已接受的 `segview`、`api_pull` 相同）。沒有在瀏覽器試過；devlog 已知限制列出。

---

## 11. 撰寫者的選擇（已審；D1、D5 依審查修訂，D9 修訂時新增）

| # | 選擇 | 理由（Rule 7：擇一並說明，另一個標記待清理） |
|---|---|---|
| D1 | **N1 只攔截計算失敗，不預判**（不依列數或可用記憶體跳過計算） | (1) H7「先不改」：攔截不改任何算得出來的結果；預判會在「算得出來但較慢」的電腦上把結果改成沒有建議（M5 就是這個）。(2) 三種門檻要分開看：**固定列數**與電腦無關，大記憶體電腦上多擋、小記憶體電腦上少擋；**當下可用記憶體**會因當下開了什麼程式，同一份資料有時有建議、有時沒有（回報難重現），且要讀作業系統（專案沒有 `psutil`）；**實體記憶體總量**在同一台電腦上固定、結果可重現（審查指出，修訂者同意；讀法可不用 `psutil`：Windows `ctypes` 呼叫 `GlobalMemoryStatusEx`、其他系統 `os.sysconf`，都沒測過），但仍會在「算得出來、只是較慢」的電腦上把結果改成沒有建議——改結果屬 H7，所以**列成選項交主代理併 H7 問使用者**（§0），本批不做。(3) 檢查點 1 實測的失敗型態只有「立刻拋 `MemoryError`」（S22、S8），攔截就解決開發機上卡住的那一步。**沒解決的**：試用電腦記憶體較小時，最可能的情況是放得進分頁檔、放不進實體記憶體而變得很慢，第②關沒有計算中提示、畫面停著（§10-2，粗估 16 GB 的電腦約 2.3～4.1 萬列）；本批只在檢查點 2 指南加「超過約 N 分鐘沒反應就改用自選」（§8.2 第 4 點）。 |
| D2 | 白話轉換放在後端（`AutoSuggestFailed`，`ValueError` 子類），不在畫面各處各自翻譯 | 第②關、試算、建模三條路都顯示 `str(例外)`；一處轉白話三處一致，`_build`／`_fwer_try` 不必改（17a 鎖 `_build` 出口）。後端訊息本來就是給人看的中文（`auto_golden` 找不到段的訊息前例）。 |
| D3 | 指路句一份放後端 `MANUAL_RANGE_HINT`，TF-2 的 `AUTO_UNTRUSTED_TEXT` 不動，用測試鎖兩者結尾一致 | 不動 TF-2 已審、逐字鎖的常數（Rule 3）；後端不能 import 前端。 |
| D4 | N5 只改 `dataset` 下拉的初始值；`wiz-source` 的初始值 `"demo"` 不改 | 紅字的來源是一開程式就讀 TEP；`wiz-source` 跳一下不是紅字、不會讓人去下載，而且 TF-2 §3.7(2) 明寫不改。 |
| D5 | N6 用 `running` 改 `style` 藏舊訊息、另加固定一句在按鈕下方、`Fieldset` 停用（加 `pg-tool-busy`）、`dm-snapshot` 停用；頂端提示加實測時間 | 沿用 G1 §1.1 的 `running` 寫法與 `api_pull`、`segview` 前例；改 `children` 會和輸出搶（§3.5(3)）。按鈕下方那句和頂端提示**靠同一個 `running`**，不能當作「頂端沒出現時的退路」；兩者都要在瀏覽器確認（§7.2 第 9 步，有不通過判準）。整頁鎖不鎖見 D9。 |
| D6 | N7 用「含不含中文字」分；收進卡片最下方既有的「技術細節」，不另開一個 | 系統自己的提醒一律中文、套件警告是英文；「收進技術細節」照主代理範圍，用既有區塊不多一個收合。原文保留供回報。 |
| D7 | N8 改固定句子（不看有沒有算出段），不改成動態顯示 | 動態要給 `_golden_preview` 多一個輸出（既有測試直接呼叫、取 3 個值）或改 `_show_golden_mode`；一句不論如何都成立的說明最小（Rule 2、3）。 |
| D8 | N15 在畫面先檢查勾選，後端 `score_snapshot` 不改 | 後端還有候選比較、驗證兩個呼叫端，那裡的「核對」不是這個勾選框，「改了欄位勾選會被清掉」只對這一頁成立。代價：沒勾時這句比後端其他錯（例如停機門檻衝突）先出現——表單先查必填的慣例。 |
| D9 | N6「用原模型檢查」**不鎖整頁**（`BUSY_LABELS["data_check"]` 的 `page_lock` 改 `False`），只鎖這個工具（D5 的三件事）；既有測試 T-K4 的 `long_ops` 加 `data_check`（§6） | 擇 (a) 不擇 (b)「維持整頁鎖、當作例外」：(1) 本批把時間寫成實測 2～4 分鐘，G1 §1.1 長計算列（使用者按下、通常 ≥ 60 秒）與使用者選擇 #3「超過 1 分鐘的計算不鎖整頁（只停用那個工具）｜已落地」都要求不鎖整頁；同一個字典裡寫 2～4 分鐘又整頁鎖，自相矛盾（Rule 7）。(2) 照已落地的使用者選擇做，不必另外裁決；選 (b) 等於推翻使用者選擇，要先問使用者。(3) (b) 能想到的理由（算到一半有人改 ①② 讓結果對不上）已用停用 `dm-snapshot` 處理 ② 的選擇；① 匯入新資料版本的情況列為已知限制（§10-14），結果與報告本身仍正確。代價：既有測試改 1 處期望值（期望值跟著已定的規則走，T-K4 其餘斷言照舊）；devlog 寫明交 G1 的負責人知悉。 |

---

## 審查處理表（2 位獨立審查＋修訂者逐條查證）

17 點都處理了，其中 2 組重複（第 4、9 點；第 3、12 點）合併處理；2 個可選小項不採用（第 2 點的 WHY 測試、第 17 點 (1)），理由寫在表裡。查證欄是修訂者自己在 `d560b8c`＋A5 工作樹或暫存複本確認過的；沒查證的寫 NOT VERIFIED。

| # | 嚴重度 | 審查意見 | 查證 | 處理 | 改了哪裡 |
|---|---|---|---|---|---|
| 1 | must | §3.0 第 2 步的 grep 會比對到既有的 `PREFILL_CONFIRM_LABEL`，照做的人會停工 | 屬實：原指令得到 4 筆加 1 個二進位檔。**審查者給的修正指令（`-rnwI` 配多個 `-e`）在這台電腦的 Git Bash（GNU grep 3.0）也一樣誤報 4 筆**；同一個 `-w` 改用一個 `-E` 交替式就沒有結果 | 採用並改寫：改成 `grep -rnwIE 'A\|B\|…'`（含 `confirm_missing_text`、`_auto_failed`），寫明不要用多個 `-e`、`PREFILL_CONFIRM_LABEL` 不算撞名 | §3.0 第 2 步 |
| 2 | should | `failed = exc` 會經 traceback 留住變點計算配置的大陣列 | 屬實：ruptures 1.1.10 `costrbf.py` 的 `gram` 先 `K = pdist(...)`，之後 `np.median(K)`、`K *= gamma`、`np.exp(squareform(-K))`；結構與審查描述相同（模擬結果是審查者的，修訂者沒重跑） | 採用：`failed` 只存 `(str(exc), exc.detail)`；§9 加禁止事項；§3.6 第 6 點程式審查必看。**可選的 WHY 測試不採用**：要靠 `gc.disable()` 與 CPython 回收時機，修訂者沒在實作上跑過，不放進「照抄」的測試檔；改由程式審查鎖（§5.4 註明這個變異測試不鎖） | §3.4(3)、§3.6、§5.4、§9 |
| 3 | should | H7「不改結果」只鎖住低門檻（M5 是 500 列） | 屬實：測試只用 600 筆 | 採用 (a)＋(b)：T-A4b-1 加 6 萬筆反向段落（spy 斷言變點計算收到整段 60,000 筆、選段＝前 30,000 筆；**在未改的程式上單獨跑、接在 600 筆與 `_wizard` 之後跑都通過**，匯入約 2.3 秒）；新增變異 M5b（門檻 40,000）；§3.6 第 6 點寫明 diff 要搜的字 | §5.2、§5.3、§5.4、§3.6 |
| 4 | should | N6 寫 2～4 分鐘卻整頁鎖，和 G1 §1.1、使用者選擇 #3 衝突，沒擇一說明 | 屬實：`workbench.py` `BUSY_LABELS` 表頭註解、`uiflow_design_final.md` §1.1 長計算列、`user_choices.md` 第 3 列（已落地）、T-K4 的 `long_ops` 與 `assert all(...)` | 採用 (a)：`page_lock` 改 `False`，T-K4 `long_ops` 加 `data_check`（§6 寫依據）；為了守 G1「只停用自己的工具、避免結果和設定對不上」，`running` 另加 `dm-eval-fields.className`（`pg-tool-busy`，`segview` 前例）與 `dm-snapshot.disabled`（`seg-dataset` 前例）；已 grep 沒有別的 callback 輸出這些屬性 | §0、§1、§2.7、§3.3(2)、§3.5(3)、§5.2、§5.3、§6、§7.2 第 9～10 步、§8.1、§8.2、§11 D9 |
| 5 | minor | 手冊第 4 點有條件，要實作者自己判斷 | 屬實：手冊沒有「技術細節」「驗收卡」；「按「建立模型」，看驗收與警告」那一條在 `d560b8c` 第 118 行（A5 工作樹第 121 行），`<p>` 在「可放心使用。」之後還有一句 | 採用：定案加在那個 `<p>` 的最後（`</p>` 之前）；§0 改「4 處」 | §0、§8.1 第 4 點 |
| 6 | minor | 第 1 個 commit 寫不出自己的短雜湊 | 屬實 | 採用：§8.4 整段移到第 2 個 commit | §8.4、§8.6 |
| 7 | minor | 部署指南也寫了「用所選模型檢查」 | 屬實：`deploy_guide.md` 約 L398「按「用所選模型檢查」，等待顯示保存成功」 | 採用：§8.2 第 6 點列為檢查點 2 待辦，寫明本批不改（A5 正在改此檔） | §8.2、§8.3、§8.5 |
| 8 | minor | 「最早一段」不精確（第一段每個參數都有變化的，不一定是最早一段乾淨資料） | 屬實：`auto_golden` 的 `long_runs`／`next(... if _varies(...))` | 採用：措辭改成「最早一段夠長、每個勾選參數都有變化的連續乾淨資料（同一產品；…）」；測試斷言不受影響（只鎖「600 筆」、「記憶體」、「計算時出錯」與指路）。**改字後的畫面原文沒有重跑**（NOT VERIFIED） | §3.2、§3.4、§7.2 第 3～4 步 |
| 9 | should | 同第 4 點（第 2 位審查者），另附重現：6 紅→6 綠、峰值 20.0×n²、`_ArrayMemoryError` 是 `MemoryError` 子類 | 同第 4 點 | 與第 4 點合併（D9）；devlog 寫明交 G1 的負責人知悉；重現結果記到檔頭 | 檔頭、§8.3、§11 D9 |
| 10 | should | 「按鈕下方另加一句，不論頂端有沒有出現都看得到」不成立（同一個 `running`）；§7.2 第 9 步缺不通過判準 | 屬實：所有畫面在 `#pg-controls` 裡、`_BUSY_JS` 鎖定時設 `inert`；新加的幾項附在同一個 `running` | 採用：§7.2 第 9 步加「不通過（停下回報）」與「照實記下、不擋」兩種判準；§10-3、D5 改寫 | §7.2 第 9 步、§10-3、§11 D5 |
| 11 | should | D1 把「當下可用記憶體」和「實體記憶體總量」混為一談；試用電腦最可能是變慢而不是拋錯 | 理由部分屬實（總量在同一台電腦上是確定的）；變慢的區間是推算（NOT VERIFIED） | 採用：(1) D1(2) 分開三種門檻；(2)「依實體記憶體總量預判」列進 §0「待使用者裁決」（不擋動工，交主代理併 H7）；(3) §8.2 第 4 點加「超過約 N 分鐘沒反應就改用自選」，N 由檢查點 2 量，量不到寫 NOT VERIFIED；§10-2 補推算區間 | §0、§1、§8.2 第 4 點、§8.3、§10-2、§11 D1 |
| 12 | minor | T-A4b-1 鎖「不預判」力道不足 | 同第 3 點 | 與第 3 點合併：spy 斷言收到整段；§5.4 寫明 M5 只代表低門檻、≥ 6 萬列的門檻靠程式審查 | §5.3、§5.4 |
| 13 | minor | T-A4b-6「沒勾就不送出」沒被鎖住（報告數分不出改前改後） | 屬實：`store()` 回傳 `DataWorkspace`；修訂者在未改的程式上實跑，類別上的 spy 記到 1 次送出 | 採用：spy 包 `DataWorkspace.evaluate`（照樣呼叫原函式），斷言兩次都沒送出；新增變異 M20 | §5.2、§5.3、§5.4 |
| 14 | minor | N15 訊息的欄位名和畫面對不上、漏了換模型／資料版本 | 屬實：畫面標籤「視窗起算時間（含時區）」「模型訓練時的取樣間隔（秒）」；`model_mapping` 的每個出口最後一項（`dm-confirm`）都是 `[]`，輸入是 `dm-model`、`dm-snapshot` | 採用：後半句改成「…取樣間隔、視窗起算時間，或換了模型／資料版本之後…」；`CONFIRM_LABEL` 不動；手冊、指南對應句一起改 | §1、§3.5(1)、§3.5 畫面原文、§5.3（docstring）、§7.2 第 7 步、§8.1 第 2 點、§8.2 第 3 點 |
| 15 | minor | N8 新句子對示範資料不成立 | 屬實：`_period_line` 第一行 `if not _wsd.is_own(name) …: return None` | 採用：改成「自動建議的結果寫在下方（自家資料另寫期間與產品；算不出來時寫原因與改用的方法）…」；T-A4b-3 不受影響 | §3.4(2)、§7.2 第 3 步、§8.2 第 2 點 |
| 16 | minor | 候選比較頁同類英文警告沒交代 | 屬實：`frontend/candidate_workspace.py` `wb.notice(label + ' 的計算提示', '；'.join(state['warnings']), 'warning')` | 採用：§1「不做」表加一列（→ TF-4／UI-W）；devlog 已知限制 | §1、§8.3 |
| 17 | minor | (1) `_auto_failed` 在 `except` 裡，時間格式化出錯會更糟；(2) §2.4 的中文警告例子是測試裡的假字串 | (1) 屬實但風險低：匯入、讀回都轉成 UTC（`deploy/data_workspace.py` 的 `tz_convert('UTC')`、`pd.to_datetime(..., utc=True)`），寫法同 TF-2 已審的 `_flat_hint`；(2) 屬實：只出現在 `tests/test_fwer_rule.py`，真正的是 `health.py` 的「FWER split 校準停用（…）」 | (1) **不採用**：多一條退路要再配測試（時間沒有時區的資料匯不進來，測試得另造），Rule 2；改列 §10-13，碰到照實記。(2) 採用 | §2.4、§3.2、§10-13 |

**修訂者的 NOT VERIFIED**：修訂後整個測試檔沒有在實作上跑（6 紅→6 綠要實作者重確認）；措辭改過的畫面原文、M5b／M20／M21 沒實跑；第 2 點的記憶體模擬是審查者做的；§10-2 的記憶體區間是由 20×n² 推算；不鎖整頁後的實際畫面（`pg-tool-busy`、`dm-snapshot` 停用、頂端文字）沒開瀏覽器。

**能否交給實作者**：可以，照 §3.0 起做。「依實體記憶體總量預判」要不要做（§0）不擋本批，主代理併 H7 問使用者即可；動工前主代理照檔頭在 `specs/README.md` 狀態表加一列。
