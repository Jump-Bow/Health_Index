# TF-2 第一次匯入與建模不撞牆：實作規格

> **狀態：已審（2 位獨立審查＋修訂，處理 17 點；依裁決 7，審查處理表在文末 §12）。** 撰寫者已在暫存複本（`fe99dd3` 的 `src`／`frontend`／`tests`）照 §3 試作一遍：新測試 7 條＋改期望值的既有測試 3 條**在未改的程式上全紅**、試作後全綠；變異 M1–M27 全被抓到（§5.4）；20 個受影響測試檔在複本上 495 條通過，其餘 31 條在**未改的複本上同樣失敗**（複本沒有 `data/tep` 示範資料、沒有 `docs/`，與本批無關；這 31 條要實作者在 repo 裡跑，§10-1）。
> 修訂者把審查後新增的改法（§3.4(3) 退化警告只在最後採用的不是整段時轉發、§3.7(3) `_wiz_source`、§3.8 的 `name`／`same`、`_OWN_RULE`、列號寫成 `[a:b]`）套在審查者的試作複本上重跑：§5.3 的 7 條全綠；新增變異 M28–M35 全被抓到；`test_workspace_datasets.py`、`test_ui_priority_shell_g3.py`、`test_p0_closeout.py`、`test_ui_residue_g2.py`、`test_auto_golden.py`、`test_ui_common_g1.py`、`test_api_sources_ui.py` 145 條通過，另 3 條失敗與未改的複本相同（缺 `data/ccpp`、`data/tep`、`docs/`）。新的 7 條在未改的複本上照 §3.1 全紅、紅在同一句。修訂後**沒有**重跑 §6 的 3 條、其餘受影響測試檔、全套與 mypy（NOT VERIFIED，實作者照 §3.1、§3.9 跑）。
>
> 照這份做就好，不必自己重新決定做法。本批**沒有設計檔**（試用優先排程新增的批），本規格就是設計；與 `trial_first_plan.md` 第 3 版建議字句不同處都標了「與提案不同」與原因。
> 照做不下去（程式已變、規格有誤、NOT VERIFIED 的前提不成立）：**停下**，在 `docs/handoff/progress_log.md` 記原因並問使用者。

## 0. 依據

| 項目 | 內容 |
|---|---|
| 依據 commit | `fe99dd3`＋TF-1（已 commit 為 `884e788`：只改 `demo_app._detail`、`workbench.py` 的 `WINDOW_NOT_TRIGGERED`／`direction_detail`、`episodes.py`，與本批要改的函式不重疊）。下文「檔案:行」以 `fe99dd3` 為準，TF-1 在 `demo_app.py` 只改 `_detail`（約第 2756～2770 行，+6／−2，在精靈程式之後），**一律以函式名定位**。 |
| 動工時機 | 試用優先 A 第一段第 2 步（`trial_first_plan.md` §3.2 第 2 列）：TF-1 → **TF-2** → TF-3 → 檢查點 1。先做 §3.0。 |
| 設計來源 | `docs/handoff/trial_first_plan.md` 第 3 版 §2（今天實測）、§2.1 前 10 件第 1、2、3、5 件、§3.2 第 2 列 (a)～(f)、§6 第 1 點（T-17a-6b）、§6 第 7 點第 3 小點（拉桿保留列號、版本表 golden 欄由 a2 定）、§10 TF-2 列、§12 第 6、11、16、17 條。實測紀錄：`trial_first_plan.md` §2、`docs/handoff/tools/trial_sim/README.md`「2026-10-14 實測怎麼用」、試用指南 1.3 第 1～8 條。 |
| 使用者裁決 | 2026-10-14（`decisions_log.md` 末三段）：(1) 試用優先 A；(2) 第一段照提案（TF-2 第二個）；(3) 交付「現在＋檢查點 2」（本批的畫面改動到檢查點 2 才交到試用者手上）；(5) R1.1.1.2-a 加兩個小功能（版本表顯示原版本的參數與每段筆數、「退回上一個啟用過的版本」）；(7) TF-1～TF-3 先寫小施工圖並經 2 位審查。本批沒有專屬的使用者選擇題。 |
| 相依批次 | 已完成：P1-7／P1-M4（自家資料當資料集、`auto_golden`）、3e（建模方式預告）、17a（`_build` 每個出口回 5 個值，T-17a-6b）。TF-1（先做，不重疊）。**排在後面、會碰到本批的**：R1.1.1.2-a（a2 改版本表、等料說明第 2 步；本批存下的 `baseline_span` 給它用，§10-3）；TF-4（拉桿刻度改時間、自選區間預設範圍不跨換線）；UI-G5a（本批新字串列入盤點，§8.3）。 |
| 待使用者裁決 | 無。 |
| 預估改動檔案 | 程式：`src/health_index/deploy/activation.py`（一個字串）、`data_workspace.py`（`read_table` 一處）、`candidate_workspace.py`（`training_problems` 一處＋docstring 一句）、`workspace_datasets.py`（`import warnings`、`_flat_hint`、`auto_golden` 兩處〔找段；退化警告只在最後採用的不是整段時轉發〕＋docstring 一句、`selection_span`）、`demo.py`（`demo_data_ready`、`golden_arg_from_spec` 等 6 處傳 `features`、`_baseline_span`、`build_model_for_process` 一處）、`frontend/workbench.py`（兩個常數＋`baseline_period_text`）、`frontend/fleet.py`（`_model_info_view` 一行）、`frontend/data_workspace.py`（`_save_message` 一句、`UPLOAD_LIMIT_NOTE`＋版面一行）、`frontend/demo_app.py`（`_OWN_RULE` 一句、`_wiz_bind`、`_wiz_source` 兩行、`_golden_fig`＋`_golden_time_axis`、`_golden_preview`、`_untrusted_message`、`_period_line`、`_auto_golden`、`_reset_wiz_confirm`）。測試：新檔 `tests/test_tf2_first_import_and_build.py`（7 條）；改 3 條既有測試的期望值（§6）。文件：`docs/operator_manual.html`（4 處）、`docs/guides/restricted_network_trial.md`（有條件，§8.2）、devlog、`docs/index.html`（工具重產）。**不動**：`src/health_index/detectors/`、`adapters/`（含 `dataframe.py` 的警告字面）、`health.py`、`acceptance.py`、`assets.py`、`monitor.py`、`ingest.py`、`demo_app._build`、`demo_app._detail`（TF-1）、`interface.py`。 |

---

## 1. 目標與不做的事

**白話目標**：試用者從「匯入第一份檔」走到「建出第一個能啟用的模型」，照畫面預設操作撞到牆時，畫面要講清楚是哪裡、怎麼繞。**這不等於不再撞牆**：預設的「自動建議」在 trial_sim 這類變點很密的資料上仍只挑最前面 6 小時，建出來的模型仍啟用不了；本批讓畫面照實說、指路改用「進階：自選連續區間」（今天手選 [0:5700] 啟用得了）。改自動選段的算法不在本批（§10-11）。六件事：

- **(a)** 自動建議退回「只用最前面 N 筆」（後端已發「結果不可信」警告）時，第②關照實顯示，並指路「進階：自選連續區間」；最後採用的是整段乾淨資料時不喊（§3.4(3)）。
- **(b)** 驗收因「基準段後半持續告警」擋下時，補救多一句「或選長一點、確定正常的期間」。
- **(c)** 第②關讀數多一行「期間：台灣時間 起～迄，列 [a:b]，產品 X」；預覽圖刻度改台灣時間；產線頁「模型資訊」寫出建模時選的正常基準段。**拉桿本身仍用列號**（照第 3 版擇定）。
- **(d)** 找不到示範資料時，第①關預設改選「資料管理裡的資料版本」。
- **(e)** 匯入頁：第一次保存不再寫「和沒宣告的版本不同」；上傳框旁固定寫明 10 MB 上限的後果與做法；沒有尺寸資訊的 .xlsx 照常讀（不再出現英文錯誤）。
- **(f)** 「沒有變異」寫出是哪幾個參數；**第①關取消勾選後自動建議只看勾選的參數**（否則取消勾選也走不出去，§2.6）。

偵測器數學、自動選段的算法、驗收與啟用關卡**都不改**（Rule 5）：只改說法、預設值，以及自動建議看哪些參數。

**本批不做（留給誰）**：

| 項目 | 原因／去向 |
|---|---|
| 拉桿刻度改台灣時間 | 第 3 版 §3.5 TF-4。拉桿與版本表 golden 欄、等料第 2 步同一套列號（§6 第 7 點）。 |
| **版本表 golden 欄改成時間或加時間** | **不改（擇定，理由見 §11 D3）**：第 3 版 §6 第 7 點與 §12 第 6 條明寫「版本表 golden 欄要不要另外加時間，由卡值批 a2 的施工圖決定」；a2 正好要在同一張版本表加兩欄（原版本的參數、每段筆數）並改等料第 2 步，本批先動會讓 a2 的施工圖過期。本批改在建模時把選的正常基準段（列號、時間、產品）存進模型紀錄 `provenance.baseline_span`（§4），a2 要顯示時間**不必重讀資料**（解掉第 3 版寫的「成本未知」）。另：撰寫時發現 golden 欄其實是**訓練用的前半**，不是選的整段（§10-3），a2 要知道。 |
| 「自選連續區間」預設範圍不跨換線 | TF-4（要先問使用者預設怎麼定）。 |
| 同一分頁匯入第二份檔時名稱與設定沿用上一份 | TF-4。 |
| 改自動選段的算法（「最早」一段、不管產品、變點太密就退回最前面 N 筆） | 第 3 版 §3.2：「不改自動選段的算法，只把已經知道的警告講出來」。讀數寫產品（c）讓試用者看得出挑到哪個產品。退化時改建議「最早一段整段乾淨資料」是便宜的替代做法，但屬改算法，交主代理／使用者裁決（§10-11）。§3.4(3) 只決定**警告要不要轉發**，選出來的段一筆不變。 |
| 偵測 `dcc.Upload` 超過大小的事件、畫面跳錯誤訊息 | Dash 的 `dcc.Upload` 超過 `max_size` 時在瀏覽器端直接丟掉、不觸發 callback（撰寫時沒在瀏覽器確認，NOT VERIFIED，§10-5）；第 3 版 §10：「做不到就只放固定說明」。本批只放固定說明。 |
| 沒有尺寸資訊的 .xlsx 改成中文錯誤「請用 Excel 打開再另存」 | **擇「照常讀」（§11 D7）**：資料本身沒問題；列數、欄數上限照舊由讀完後的檢查把關（已實測，§5 T-TF2-6）。 |
| 第①關「資料管理裡還沒有資料版本：…或改選示範資料」（沒有任何資料版本時）在沒有示範資料時仍提示改選示範資料 | 只在一份資料版本都沒有時出現；試用指南的順序是先匯入（C04～C06）再建模。不改（Rule 3），列入 G5a 盤點。 |
| 精靈建模結果的「建模摘要／技術細節」那一行（`golden [a, b]，N 樣本…`） | 收合在細節裡、讀數已寫期間；本批只改產線頁「模型資訊」（第 3 版「模型資訊也寫期間」）。 |
| 示範資料（TEP）第②關的讀數與預覽圖 | 示範資料的時間是合成的（2026-01-01 起、沒有時差），沒有操作日誌可對照；讀數期間一行只對自家資料、預覽圖刻度只在時間有時差時才換（§3.8）。(a) 的「結果不可信」照實顯示對示範資料**也生效**（§11 D2）。 |
| 「無 Y 軟量測」「品質尚無法判斷」等化驗值用語 | 第 3 版 §11 第 26 條：交 G5a、指南說明。 |

---

## 2. 現況（`fe99dd3`）

### 2.1 今天的實測（試用走查，模擬資料 `trial_sim`）

- 匯入 `L1_2026-09.csv`（每分鐘一筆、15,000 列），建模勾 6 個參數。「自動建議：穩定優先」只挑第 0～360 列（6 小時）；伺服器紀錄 `scratchpad\trial_first\today\ui_err.log` 有 10 次 `RuntimeWarning: golden='auto'：無長度≥360 的段（變點過密，n=5760）→ 退回前 360 樣本為 golden（結果不可信）。`（`demo.py:126`，`dataframe.py:84` 發出）；畫面讀數只寫「已建議訓練候選段（穩定優先）：1 段、共 360 筆（請對照紀錄確認）」。
- 用它建模（`l1__v1`，`golden_range=[0, 180]`）：擋下原因 `fpr_high_inside`「基準段後半 2 段中有 2 段持續告警（100%）…95% 下限 22% 已超過 5%」，補救「基準段前後半不一致：請改選前後狀態一致的正常期間（對照操作紀錄）。」（撰寫時用暫存區的 `registry.json` 以 `activation.activation_blockers` 重算，逐字相符）。
- 改「自選連續區間」第 0～5700 列（`l1__v2`）：只剩「偵測力未驗證」，以「效能未驗證」啟用。**版本表 golden 欄寫 `[0, 2850]`**（訓練用的前半，§10-3）。
- 撰寫時在暫存區重跑（`trial_sim` 產生的同一份檔、6 個參數、預設無效值代碼）：兩種自動建議都退回前 360 筆、都發同一則警告；第一次保存訊息「因為多了無效值宣告，這是一個新的資料版本（和沒宣告的版本不同）。已記錄你宣告的代碼 FI503：-99999、-9999、99999；…這份資料裡沒有符合的數值。」；加一欄全程 50.0 的設定值 SP100 後，自動建議「沒有夠長的乾淨資料可以自動建議：…段內每個參數都有變化的資料。請改用「自選連續區間」，或匯入更長的資料。」（不說是 SP100），**只勾原本 6 個參數時，`auto_golden(..., features=6 個)` 才找得到段**，但畫面從不傳 `features`（§2.6）。

### 2.2 (a) 自動建議的警告被吞掉

- `frontend/demo_app.py:1623` `_golden_preview(mode, rng, segs, auto_runs, pv, window=60, feats=None, feat_opts=None, wp=None, created=None, sg_value=None, _policy_refresh=0)`（Output `golden-preview.figure`、`golden-readout.children`、`golden-spec.data`）。自動建議那一支在 `auto_runs`（`auto-runs` store）沒有可用的 runs 時呼叫 `demo.resolve_golden_runs(...)`，用 `warnings.catch_warnings(record=True)` 收警告，**只認「沒有可延長」**（長度優先退回穩定優先），其餘（含「結果不可信」）丟掉。
- `demo_app.py:1699` `_auto_golden(_n, name, mode="auto", window=None)`（按「重新自動挑選」；Output `auto-runs.data`、`golden-mode.value`）**不收警告**（印到伺服器紀錄），存 `{runs, n_selected, mode, window}`。之後 `_golden_preview` 用存的 runs、不重算，所以也看不到警告。
- 警告來源 `src/health_index/adapters/dataframe.py` `_auto_select_golden` 的四則退化警告，都含「結果不可信」（`:72` 序列太短、`:84` 變點過密退回前 N、`:100` 未偵測到變點、`:116` 無乾淨段取漂移最小）。自家資料經 `workspace_datasets.auto_golden`（`:548`）在最早一段夠長的乾淨資料內呼叫它。
- `auto_golden`（`:574-580`）先呼叫 `_auto_select_golden`（警告當場發出），挑出來的子段不夠長或有參數沒動時**改建議整段乾淨資料**；「未偵測到變點」那一則本來就回整段。這兩種情況警告講的是被換掉（或沒有問題）的結果，照實顯示會變成「讀數寫整段、黃框說只能先給前 N 筆」（審查者在試作複本實測：trial_sim 把 TI606 第 0～399 列設成定值，讀數「共 5760 筆」＋黃框＋「退回前 360 樣本」）→ §3.4(3)。
- `auto-runs` 不記是哪一份資料：`same` 只比 mode、window（`:1645-1647`），唯一的寫入者 `_auto_golden`（`:1696`）也沒存資料集名稱；換資料版本或在同一頁新增產線時，會沿用上一份資料按「重新自動挑選」存的 runs（既有 bug）。本批讓 runs 多帶出黃框與期間一行，會在 B 的畫面上顯示 A 的列號、時間與黃框（審查者實測）→ §3.8(2)(4) 一起修。另：`golden-mode` 在新精靈不會重設（只有 `_golden_modes`、`_auto_golden` 會改它），§7.2 第 9 步明寫切回自動建議。

### 2.3 (b) 補救句

`src/health_index/deploy/activation.py:292` `activation_blockers` 裡 `("inside", "fpr_high_inside", "基準段前後半不一致：請改選前後狀態一致的正常期間（對照操作紀錄）。")`。選段混到偏移或其他產品時改用 `selection_contamination_text`（不受本批影響）。這句只在顯示時算，不存檔（`assets.py`、`events.py`、`monitor.py` 都沒有存 `remedy`）。

### 2.4 (c) 選段只有列號

- 讀數（`_golden_preview`）：自動建議「已建議訓練候選段（{kind}）：{len(runs)} 段、共 {n_sel} 筆（請對照紀錄確認）」（`:1663`）；自選「已選連續區間 [{s}:{e}]　約 {e - s} 筆」（`:1669`）。
- 預覽圖 `demo_app.py:1469` `_golden_fig(pv, runs)`：x＝`pv["series_x"]`（列號；超過 500 列時是分箱中點），橫軸標題「資料列索引」，綠框與色帶用列號。`pv` 來自 `demo.dataset_preview`，已有 `series_t`（每個預覽點那一列的資料時間字串；自家資料是 UTC，例如 `2026-08-31 16:15:00+00:00`）。
- 拉桿 `golden-range`（`dcc.RangeSlider`，marks 是 0、一半、全長的列號；`_on_dataset` 設定），值是 `[起, 迄)`（不含迄，與 `_resolve_golden((s, e))` 相同）。
- 產線頁模型資訊 `frontend/fleet.py:655` `_model_info_view(history)`：`:679` 「{label}｜golden {golden_range}｜{accs}｜建於…」。`golden_range` 是 `bundle.training_rows` 的首尾（`demo.py` `build_model_for_process` 末段）：**前後各半時只有前半**。
- 已有的時間寫法：`workbench.data_span(start_ts, end_ts)`（`:759`，有時差→台灣時間、同一天只寫一次日期、沒有時差→「資料未標時區」）、`demo_app._chart_time`（有時差→台灣時間牆鐘字串）。

### 2.5 (d) 第①關預設示範資料

`demo_app.py:514` `dcc.RadioItems(id="wiz-source", value="demo", ...)`；`:1110` `_wiz_bind(wp, created=None, triggered=None)` 新製程那一支：`source = "workspace" if _wsd.is_own((wp or {}).get("preset")) and not taken_back else no_update`。示範資料清單 `demo.available_datasets()` 只看登記的名稱，不看檔案在不在；TEP 檔在 `adapters/tep.py` `DEFAULT_DIR = os.path.join("data", "tep")`（相對於啟動資料夾），`tep._PLAN` 用 `m1d00`、`m2d00`、`m3d00` 三個 `.mat`。試用包沒有 `data/`（指南：示範資料依授權不上傳）。

`_wiz_source`（`_wiz_bind` 之後）由 `wiz-source.value`、`wiz-proc.data` 等觸發；G2 V8「從新增產線進來一律清空」靠 `triggered == "wiz-proc"`（`ctx.triggered_id`，Dash 4.4.1 只回第一個觸發者）。沒有 preset 時 `_wiz_bind` 原本回 `no_update`，只有 wiz-proc 一個觸發；本批改預設後兩個輸入會同一次觸發，若 wiz-source 排在前面就會走 `current in values`、沿用上一條線的資料 → §3.7(3)。

### 2.6 (f) 「沒有變異」不說是誰，取消勾選也沒用

- 建模：`src/health_index/deploy/candidate_workspace.py:85` `training_problems(...)`，`:104` `'訓練參數沒有變異，請確認感測器或改選資料範圍。'`（資料管理「建立候選」與建模精靈共用，`demo.own_data_block` 呼叫）。
- 自動建議：`workspace_datasets.auto_golden(name, prefer, *, window=None, features=None)`（`:548`）只在「段內每個參數都有變化」（`_varies`，`:543`）的最早一段找；找不到就拋「沒有夠長的乾淨資料可以自動建議：…段內每個參數都有變化的資料。請改用「自選連續區間」，或匯入更長的資料。」——不說是哪個參數。
- **`auto_golden` 有 `features` 參數，但沒有任何呼叫端傳**：`demo.golden_arg_from_spec(name, spec, *, window=None, **build_kwargs)`（`demo.py:113`）只傳 `window`；`resolve_golden_runs`（`:183`）、`fwer_preview`（`:158`）、`fit_plan_preview`（`:170`）、`own_data_block`（`:1334`，`:1348`）、`build_model_for_process`（`:1399`，`:1433`）都經它。所以第①關取消勾選設定值之後，預覽、按鈕、建模的自動建議仍看全部參數，照樣找不到段；只有改用「自選連續區間」走得出去。

### 2.7 (e) 匯入頁

- `frontend/data_workspace.py:252` `_save_message(rec)`：宣告了但 0 命中時 `:269` 「因為多了無效值宣告，這是一個新的資料版本（和沒宣告的版本不同）。已記錄你宣告的{declared_text(mapping)}；這份資料裡沒有符合的數值。」。第一次保存時根本沒有「沒宣告的版本」（預設就帶 `-9999、-99999、99999`）。
- `:452–453` `dcc.Upload(id='dm-upload', ..., max_size=MAX_BYTES, accept='.csv,.xlsx')`，旁邊沒有說明。`MAX_BYTES = 10 * 1024 * 1024`（`deploy/data_workspace.py:35`）。
- `src/health_index/deploy/data_workspace.py:872` `read_table(...)`，`:916` `if (max_rows is not None and ws.max_row > max_rows + header + 1) or ws.max_column > MAX_COLUMNS:`。沒有尺寸資訊的 .xlsx（openpyxl `write_only` 等串流寫法）`ws.max_row`、`ws.max_column` 都是 `None` → `TypeError: '>' not supported between instances of 'NoneType' and 'int'`（撰寫時實測重現；pandas 照常讀得出 5×3）。手動匯入與自動監控收資料（`ingest.py`）共用 `read_table`。

### 2.8 既有測試（會碰到的）

| 測試 | 檢查什麼 | 本批 |
|---|---|---|
| `test_workspace_datasets.py::test_tw7b_candidate_prepare_messages_are_unchanged` | `training_problems` 的訊息逐字（含「訓練參數沒有變異，請確認感測器或改選資料範圍。」） | **改期望值**（§6-1） |
| `test_data_workspace_ui_p011.py::test_save_message_lists_per_column_hits_runs_and_new_version` | 0 命中時含「新的資料版本」 | **改期望值**（§6-2） |
| `test_workspace_datasets.py::test_baseline_confirmation_is_cleared_when_the_selected_segment_changes` | 改選段的各種觸發清掉第②關人工確認 | **加 3 種觸發與 1 個接線**（§6-3） |
| `test_workspace_datasets.py::test_auto_suggestion_skips_runs_where_a_parameter_never_changes`、`..._passes_the_baseline_rules_when_part_of_the_run_is_flat` | `match="每個參數都有變化"`、建議段過得了基準段規則 | 不改（原句保留在新訊息開頭；實跑綠） |
| `test_workbench_ui.py::test_golden_readout_warns_when_too_short_for_fwer`（T7-10）等用 `tep_tp`／`tep` 的第②關測試 | 讀數含「735」「1,438」、**不含「長度優先」** | 不改；新警告字不含「長度優先」與數字。用 TEP，撰寫時在複本跑不了（NOT VERIFIED，§10-1） |
| `test_p1_fixups_17a.py::test_t17a_6b_every_return_in_build_matches_the_callback_outputs` | `_build` 每個 return 都是 5 個值 | 不改；**本批不改 `_build`**（沒有新出口） |
| `test_p0_closeout.py`、`test_ui_priority_shell_g3.py` 的 `_wiz_bind` | 收回時不重設、從資料管理進來預選自家資料 | 不改（實跑綠；收回照舊 `no_update`） |
| `test_api_sources_ui.py` 的 `_wiz_source`（第 76～98 行） | 剛抓好的資料、從資料管理帶入、切換來源 | 不改（直接呼叫時傳 `triggered` 或不在 callback 裡，§3.7(3) 新加的判斷不生效；修訂者在試作複本實跑 12 passed） |
| `test_line_page_l1.py` T-U21 | 掃 `frontend/*.py` 畫面字串與 `operator_manual.html` 的禁用字 | 不改；新字串與手冊新句不含 `_BANNED` 的字（本批兩者都改，列進 §3.9） |
| `test_ui_common_g1.py` T-N8 等 | `_reset_wiz_confirm` 直接呼叫（6 個位置參數＋`current_user=`） | 不改（新參數放在 `current_user` 之前、有預設值；實跑綠） |

---

## 3. 修改步驟（施工順序）

### 3.0 動工前核對（照做；不符就照下表處理）

0. **交接 README 的動工閘門**：`docs/handoff/README.md` §0.2 有暫行規則（「17a 之後只做 TF-1，做完先停」）。確認下列**其中一項**成立：(a) README §2.2 已列 TF-2、而且 TF-2 是下一個 ⬜；或 (b) 暫行規則已刪、§2.2 照第 3 版第一段排好。兩項都不成立 → **不要動工**，照 README §0.2 先問使用者。另確認本規格已經過 2 位獨立審查（檔頭狀態）；還是「未審」→ 不要動工，回報主代理。
1. 照 `docs/handoff/README.md` §0.1 核對 git 與使用者資料（`data/workspace/catalog.sqlite3` 的 sha256、`data/models` 不存在）。
2. TF-1 已 commit（`884e788`）：`git log --oneline -5` 看得到它。`git log --oneline fe99dd3..HEAD -- src frontend tests` 列出的 commit 逐個用 `git show --stat` 看：除了 TF-1（`demo_app._detail`、`workbench.WINDOW_NOT_TRIGGERED`／`direction_detail`、`episodes.py`、`tests/test_tf1_drilldown_wording.py`），本規格要改的函式若被別的批改過，用 `git log -p` 確認下列仍成立（只是行號移動、多了參數、型別說明〔P3-9-2〕不算不相容）：
   - `_golden_preview` 自動建議那一支仍是「`stored`／`same`／`runs`／`catch_warnings(record=True)`／只認『沒有可延長』」的寫法；`_auto_golden` 仍回 `{**r, "mode", "window"}`。
   - `golden_arg_from_spec` 的自家資料分支仍是 `_wsd.auto_golden(name, ..., window=window)`；`auto_golden` 仍有 `features=None` 參數、仍用 `clean_runs` 與 `_varies`，仍是先 `_auto_select_golden`、再「挑出來的子段不夠長或有參數沒動就改建議整段」。
   - `_wiz_source` 的分支順序仍是 `wiz-pulled` → `bound in values` → `triggered == "wiz-proc"` → `current in values` → `values[0]`；`wb.triggered_props()` 仍在（不在 callback 裡回空集合）。
   - `training_problems` 仍有 `np.any(np.ptp(x, axis=0) == 0)` 那兩行；`read_table` 仍有 `ws.max_row > max_rows + header + 1` 那一行。
   - `workbench.data_span` 與 `ordered_incidents` 仍相鄰（新函式插在它們之間）。
3. **卡值檢查 R1.1.1.2-a 若已先做**（不照排程時才會發生）：它改版本表與 `_build`。照「後做的對齊先做的」，本批的改法套在它改過的程式上；`_build` 若多了出口，本批仍不改 `_build`。套不上 → 停下回報。

### 3.1 先寫測試（確認紅）

1. 新增 `tests/test_tf2_first_import_and_build.py`，內容照 §5.3 全文。
2. 改 §6 的 3 條既有測試。
3. 跑：
   ```
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="src;." .venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/test_tf2_first_import_and_build.py tests/test_data_workspace_ui_p011.py::test_save_message_lists_per_column_hits_runs_and_new_version "tests/test_workspace_datasets.py::test_tw7b_candidate_prepare_messages_are_unchanged" "tests/test_workspace_datasets.py::test_baseline_confirmation_is_cleared_when_the_selected_segment_changes"
   ```
   預期（撰寫時在 `fe99dd3` 複本實跑）：**10 條全紅**，紅在：
   - T-TF2-1：`assert "結果不可信" in text and "退回前 120 樣本" in text`（讀數沒有警告）。
   - T-TF2-2：`high["remedy"] == ...`（舊補救句）。
   - T-TF2-3：`assert "期間：2026-09-04 06:00（台灣時間）～…" in text`。
   - T-TF2-4：`_wiz_bind(...)[4] == "workspace"`（得到 `no_update`）。
   - T-TF2-5：`"不會有任何反應" in _text(box)`。
   - T-TF2-6：`read_table` 拋 `TypeError: '>' not supported between instances of 'NoneType' and 'int'`（就是這個 bug）。
   - T-TF2-7：`assert ("最早一段夠長的乾淨資料（台灣時間 2026-09-03 21:00～…" in msg`。
   - §6 三條：舊字串／`feature-sel` 觸發在自選區間時被清空。
   - 紅的原因不是上面這些（例如 import 錯誤、`AttributeError`）→ 先查是不是斷言順序被改了；行為變了 → 停下。

### 3.2 (b) `src/health_index/deploy/activation.py`

`activation_blockers` 裡 `fpr_high_inside` 那一組的補救字串改成（其他兩組與判斷不動）：

```python
            ("inside", "fpr_high_inside", "基準段前後半不一致：請改選前後狀態一致的正常期間（對照操作紀錄），"
                                           "或選長一點、確定正常的期間。")):  # TF-2 (b)
```

- 畫面文字原文（精靈啟用區、版本紀錄頁的「不能啟用」原因）：「基準段前後半不一致：請改選前後狀態一致的正常期間（對照操作紀錄），或選長一點、確定正常的期間。」
- 只加在 `fpr_high_inside`：`fpr_unmeasured` 的補救本來就寫「請選更長的正常基準段：至少 N 筆…」；選段混到偏移或其他產品時仍先講那件事（`selection_contamination_text`，選長不一定有用），不加。

### 3.3 (e) 匯入頁

**(1) `src/health_index/deploy/data_workspace.py` `read_table`**：把

```python
            if (max_rows is not None and ws.max_row > max_rows + header + 1) or ws.max_column > MAX_COLUMNS:
```

改成（下一行 `raise ValueError('Excel 表格超過列／欄限制，請縮小範圍。')` 不動）：

```python
            # TF-2 (e)：沒有尺寸資訊的 .xlsx（串流寫法）兩者是 None：照常讀，列數／欄數由讀完後的檢查把關
            rows_n, cols_n = ws.max_row, ws.max_column
            if ((max_rows is not None and rows_n is not None and rows_n > max_rows + header + 1)
                    or (cols_n is not None and cols_n > MAX_COLUMNS)):
```

- 讀完後原有的 `if (max_rows is not None and len(frame) > max_rows) or len(names) > MAX_COLUMNS or frame.empty:`（「請提供 1–N 列且不超過 256 欄的資料。」）照舊把關（T-TF2-6 鎖住）。上傳時的解壓後 80 MB 上限（`upload`）也照舊。
- 自動監控收資料（`ingest`）同一個函式，一起受益；不另改 `ingest.py`。

**(2) `frontend/data_workspace.py` `_save_message`**：0 命中那一句改成

```python
        body = (f'已記錄你宣告的{declared_text(mapping)}；這份資料裡沒有符合的數值，沒有任何一筆被標為無效。')  # TF-2 (e)
```

- 畫面文字原文（trial_sim 第一次保存，撰寫時試作實跑）：「資料版本已保存／已記錄你宣告的代碼 FI503：-99999、-9999、99999；FIC101：-99999、-9999、99999；LI402：-99999、-9999、99999；PI310：-99999、-9999、99999；TI205：-99999、-9999、99999；TI606：-99999、-9999、99999；這份資料裡沒有符合的數值，沒有任何一筆被標為無效。」
- **與 P0-11 審查 F-S8「0 命中也是新版本，要講清楚」衝突，擇本批（Rule 7，§11 D6）**：第一次保存時那個「沒宣告的版本」不存在，這句話是錯的；只有「同一份檔先不宣告存過、再宣告存一次」才成立，現場幾乎碰不到（單位表預設就帶代碼）。步驟 4.3 設計檔的那句範例標待清理（§8.4）。
- 有命中、沒宣告兩支不動。`api_sources.py` 也呼叫 `save_message`，同樣受益，不另改。

**(3) `frontend/data_workspace.py` 上傳框說明**：在 `def layout():` 之前加常數（前後各空兩行）：

```python
# TF-2 (e)：dcc.Upload 超過 max_size 時瀏覽器端直接丟掉、不觸發 callback，畫面沒有任何反應；只能事先講
UPLOAD_LIMIT_NOTE = (f'檔案超過 {MAX_BYTES // (1024 * 1024)} MB 時不會有任何反應：請切成較短期間或加大取樣間隔；'
                     '.xlsx 約比 CSV 小三成。')
```

並在 `layout()` 裡 `dcc.Upload(id='dm-upload', ...)` 那一個元素之後、`dcc.Loading(html.Div(id='dm-upload-message', ...))` 之前加一行：

```python
                    html.P(UPLOAD_LIMIT_NOTE, className='pg-help'),
```

- 畫面文字原文：「檔案超過 10 MB 時不會有任何反應：請切成較短期間或加大取樣間隔；.xlsx 約比 CSV 小三成。」（照第 3 版 §3.2 建議字句；「小三成」的依據是第二輪紅隊探針 43,200 列×63 欄 .xlsx 12.0 MiB、CSV 約 17.6 MiB，真實 PI 數值 NOT VERIFIED，§10-6）。
- 不改 `receive` callback、不改上限。

### 3.4 (f) 「沒有變異」寫出參數

**(1) `src/health_index/deploy/candidate_workspace.py` `training_problems`**：把

```python
    if np.any(np.ptp(x, axis=0) == 0):
        problems.append('訓練參數沒有變異，請確認感測器或改選資料範圍。')
```

改成

```python
    flat = [c for c, r in zip(columns, np.ptp(x, axis=0)) if r == 0]  # 條件與搬出前相同（ptp == 0）
    if flat:  # TF-2 (f)：寫出是哪幾個參數（真實資料常夾雜設定值、開關狀態）
        problems.append(f'訓練參數沒有變異：{"、".join(flat)} 在這段從頭到尾同一個值。請確認感測器或改選資料範圍；'
                        '這種參數若本來就不會動（例如設定值、開關狀態），建模時不要選它（建模精靈第①關取消勾選）。')
```

- 條件等價（有 NaN 的欄 `ptp` 是 NaN、`NaN == 0` 為假，與原本相同）；檢查順序不變。
- 這句在資料管理「建立候選」也會出現（那裡的參數是原模型的、不能取消勾選），所以寫「建模時不要選它（建模精靈第①關取消勾選）」，不寫「請取消勾選」（§11 D9）。
- docstring「從 ``prepare`` 原樣搬出，訊息逐字不變、檢查順序不變」之後加「（TF-2 (f) 起「沒有變異」寫出參數名，其餘逐字不變）」。
- 畫面文字原文（試作實跑，精靈第④關）：「❌ 建模失敗：選的正常基準段不符合規則：訓練參數沒有變異：SP100 在這段從頭到尾同一個值。請確認感測器或改選資料範圍；這種參數若本來就不會動（例如設定值、開關狀態），建模時不要選它（建模精靈第①關取消勾選）。自家資料的正常基準段必須是…這次沒有建立產線，也沒有建模。」

**(2) `src/health_index/deploy/workspace_datasets.py`**：在 `_varies` 之後、`auto_golden` 之前加（前後各空兩行）：

```python
def _flat_hint(fr: pd.DataFrame, cols: list, x_all: np.ndarray, long_runs: list) -> str:
    """TF-2 (f)：自動建議找不到段時，指出最早一段夠長的乾淨資料裡從頭到尾沒動的參數（自動建議挑最早符合的一段，
    取消勾選這幾個之後那一段就符合）。沒有夠長的乾淨資料、或那一段每個參數都有動 → ''（照舊只講條件）。"""
    if not long_runs:
        return ""
    s, e = long_runs[0]
    flat = [c for c, r in zip(cols, np.ptp(x_all[s:e], axis=0)) if r == 0]
    if not flat:
        return ""
    a, b = (fr[TIMESTAMP].iloc[i].tz_convert("Asia/Taipei").strftime("%Y-%m-%d %H:%M") for i in (s, e - 1))
    return (f"最早一段夠長的乾淨資料（台灣時間 {a}～{b}，列 [{s}:{e}]）裡，{'、'.join(flat)} 從頭到尾同一個值；"
            "這種參數若本來就不會動（例如設定值、開關狀態），請在第①關取消勾選後再自動建議。")
```

並在 `auto_golden` 裡把

```python
    run = next(((s, e) for s, e in clean_runs(fr, cols, cadence) if e - s >= need and _varies(x_all[s:e])), None)
```

改成兩行，`raise` 的訊息尾端接上 `_flat_hint(...)`（原句一字不動）：

```python
    long_runs = [(s, e) for s, e in clean_runs(fr, cols, cadence) if e - s >= need]
    run = next(((s, e) for s, e in long_runs if _varies(x_all[s:e])), None)
    if run is None:
        raise ValueError(f"沒有夠長的乾淨資料可以自動建議：…（原句不動）…"
                         "請改用「自選連續區間」，或匯入更長的資料。" + _flat_hint(fr, cols, x_all, long_runs))
```

- 為什麼只看**最早**一段夠長的乾淨資料：`auto_golden` 挑的就是最早符合的一段；取消勾選這幾個參數後，參數變少、需要的長度只會相同或更短（`minimum_rows`），那一段一定符合（T-TF2-7 鎖住）。
- `TIMESTAMP` 欄：自家資料一律存 UTC（`normalize_frame` 以 `utc=True` 解析），`tz_convert` 不會遇到沒有時差的值。
- 列號寫成 `[起:迄]`（不含迄），與讀數第一句「已選連續區間 [s:e]」、拉桿同一套（§11 D4）。
- `auto_golden` 的 docstring 最後加一句：「TF-2：features＝第①關勾選的參數（None＝全部），「段內每個參數都有變化」只看這些；退化警告只在最後採用的不是整段乾淨資料時轉發（§3.4(3)）。」
- 畫面文字原文（試作實跑，trial_sim＋SP100，第②關「無法自動建議：」之後）：「沒有夠長的乾淨資料可以自動建議：需要一段連續 360 筆以上（每段 60 筆、7 個參數，前後各半）、同一產品與生產段、穩態、取樣不中斷、沒有無效值、段內每個參數都有變化的資料。請改用「自選連續區間」，或匯入更長的資料。最早一段夠長的乾淨資料（台灣時間 2026-09-01 00:00～2026-09-04 23:59，列 [0:5760]）裡，SP100 從頭到尾同一個值；這種參數若本來就不會動（例如設定值、開關狀態），請在第①關取消勾選後再自動建議。」

**(3) `auto_golden`：最後採用整段乾淨資料時不轉發退化警告（TF-2 (a)，審查補）**。檔頭 import 區加 `import warnings`（`from urllib.parse import quote` 之後）。把

```python
    mask[s:e] = np.asarray(_auto_select_golden(x, config=DEFAULT, min_frac=(need + 0.5) / (e - s), stacklevel=3,
                                               prefer=prefer, labels=labels), dtype=bool)
    if int(mask.sum()) < need or not _varies(x_all[mask]):  # 挑出來的子段會被基準段規則擋下：改建議整段（整段符合）
        mask[:] = False
        mask[s:e] = True
    return mask
```

改成（上面那一行註解「既有的退化警告照常往上拋…」改成「退化警告先收下，看最後採用哪一段再決定要不要轉發（TF-2 (a)）；結果一律落在這段乾淨資料內、長度 ≥ need」）：

```python
    with warnings.catch_warnings(record=True) as caught:  # TF-2 (a)：先收下，看最後採用哪一段再決定要不要轉發
        warnings.simplefilter("always")
        mask[s:e] = np.asarray(_auto_select_golden(x, config=DEFAULT, min_frac=(need + 0.5) / (e - s), stacklevel=3,
                                                   prefer=prefer, labels=labels), dtype=bool)
    if int(mask.sum()) < need or not _varies(x_all[mask]):  # 挑出來的子段會被基準段規則擋下：改建議整段（整段符合）
        mask[:] = False
        mask[s:e] = True
    if not mask[s:e].all():  # TF-2 (a)：最後採用的不是整段乾淨資料 → 退化警告照原樣轉發（字面不動，畫面照實顯示）
        for c in caught:
            warnings.warn(c.message, stacklevel=2)
    return mask
```

- 為什麼：最後採用整段乾淨資料時（挑出來的子段被換掉，或「未偵測到變點」本來就回整段），警告講的是被換掉的結果；整段本身已符合同產品、同生產段、穩態、不中斷、沒有無效值、每個參數都有變化（`clean_runs`＋`_varies`）。讀數寫整段、黃框卻說「只能先給上面這一段」會自相矛盾，還會把人從好的建議推去手選（審查 must，§11 D17）。**選出來的段一筆不變**，只決定警告要不要轉發。
- 轉發：`c.message` 是警告物件，`warnings.warn` 沿用它的類別（`RuntimeWarning`）與原文；`stacklevel=2` 指向 `auto_golden` 的呼叫端，與原本 `_auto_select_golden(..., stacklevel=3)` 指的位置相同。長度優先的「沒有可延長」同樣處理（最後是整段時不轉發：整段已是最長）。
- 這段乾淨資料太短、不切段（`e - s < 2 * need`）那一支不動（本來就不發警告）。示範資料不經 `auto_golden`，警告照舊（§11 D2）。
- `warnings.catch_warnings` 不是執行緒安全的（既有寫法，本批多一處；§10-12）。

**(4) 自動建議看勾選的參數** → §3.6。

### 3.5 (c) 期間：後端與模型資訊

**(1) `workspace_datasets.py`**：檔尾（`auto_golden` 之後，空兩行）加：

```python
def selection_span(name: str, start: int, end: int) -> dict | None:
    """第②關讀數與模型資訊的期間（TF-2 (c)）：第 start～end 列（不含 end；與精靈拉桿同一套列號）的第一筆與最後一筆
    資料時間（UTC ISO 字串）與依出現順序的產品。範圍空或超出這個機台的資料 → None（不猜）。只讀快取的整份資料
    （``_resolve``），不另讀檔（Rule 6）。"""
    _rec, _machine, part = _resolve(name)
    s, e = int(start), int(end)
    if not 0 <= s < e <= len(part):
        return None
    ts = part["timestamp"]
    return {"rows": [s, e], "start": ts.iloc[s].isoformat(), "end": ts.iloc[e - 1].isoformat(),
            "products": list(dict.fromkeys(str(g) for g in part["grade_label"].iloc[s:e]))}
```

- `_resolve` 回的是這個機台的列（`reset_index`），順序與 `build(name)` 的資料集相同，列號就是拉桿的列號。名稱格式錯拋 `KeyError`、資料不見拋 `WorkspaceDataUnavailable`（`ValueError` 的子類）：呼叫端處理（下面兩處都包起來）。

**(2) `src/health_index/deploy/demo.py`**：在 `_own_provenance` 之後、`build_model_for_process` 之前加：

```python
def _baseline_span(dataset: str, garg) -> dict | None:
    """自家資料建模時選的正常基準段（TF-2 (c)）：garg 是 (起, 迄) 或已解析的 bool mask（自家資料一定連續，
    ``own_data_block`` 已擋）。回 ``workspace_datasets.selection_span``；讀不到回 None（模型資訊照舊，不猜）。"""
    from . import workspace_datasets as _wsd
    if isinstance(garg, tuple):
        s, e = int(garg[0]), int(garg[1])
    else:
        idx = np.flatnonzero(np.asarray(garg, dtype=bool))
        if not idx.size:
            return None
        s, e = int(idx[0]), int(idx[-1]) + 1
    try:
        return _wsd.selection_span(dataset, s, e)
    except (KeyError, ValueError, OSError):
        return None
```

並在 `build_model_for_process` 的 `if own:` 區塊，`provenance = _own_provenance(dataset, bundle, confirmation or {})` 之後加三行（`bundle.applicable_products = ...`、`bundle.provenance = provenance` 照舊在後面）：

```python
        span = _baseline_span(dataset, garg)  # TF-2 (c)：建模時選的正常基準段（列號與精靈拉桿相同）、資料時間、產品
        if span is not None:
            provenance["baseline_span"] = span
```

- 存的是**選的整段**（`garg`），不是 `golden_range`（訓練用的前半）。格式見 §4。

**(3) `frontend/workbench.py`**：在 `data_span` 之後、`ordered_incidents` 之前加（前後各空兩行；兩個常數是 §3.8 用的）：

```python
# TF-2 (a)：自家資料自動建議收到後端「結果不可信」的警告（adapters/dataframe.py：變點太密只能先用最前面 N 筆等）
AUTO_UNTRUSTED_TITLE = "自動建議的結果不可信"
AUTO_UNTRUSTED_TEXT = ("系統的自動建議沒有把握，只能先給上面這一段；用它建出來的模型可能通不過驗收、不能啟用。"
                       "請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。")


def baseline_period_text(span):
    """正常基準段的期間一句（TF-2 (c)；第②關讀數與模型資訊共用）：「2026-09-01 00:00～05:59（台灣時間），列 [0:360]，
    產品 A」。時間依 data_span（沒有時差的資料標「資料未標時區」）；列號寫成 [起:迄]，與精靈拉桿、讀數第一句同一套
    （含起、不含迄）。"""
    s, e = span["rows"]
    return f"{data_span(span['start'], span['end'])}，列 [{s}:{e}]，產品 {'、'.join(span['products'])}"
```

（註解開頭寫「自家資料」是撰寫時的措辭；警告對示範資料也顯示，§11 D2。實作時可把「自家資料」三字拿掉，只改註解。）

**(4) `frontend/fleet.py` `_model_info_view`**：把

```python
        lines.append(html.Div(f"{label}｜golden {cm.get('golden_range')}｜{accs}｜"
```

改成（後面那一行「建於…」不動）：

```python
        span = (cm.get("provenance") or {}).get("baseline_span")  # TF-2 (c)：L3 之前／示範資料沒有 → 照舊
        period = f"｜正常基準段 {wb.baseline_period_text(span)}" if span else ""
        lines.append(html.Div(f"{label}｜golden {cm.get('golden_range')}{period}｜{accs}｜"
```

- `wb` 在這個函式裡已經 `from frontend import workbench as wb`（同一個 `if shown is not None:` 區塊的開頭）。
- 畫面文字原文（試作實跑，trial_sim 第 0～5700 列建模後）：「待啟用 v1（尚未啟用，不是現役）｜golden [0, 2850]｜正常基準段 2026-09-01 00:00（台灣時間）～2026-09-04 22:59（台灣時間），列 [0:5700]，產品 A｜驗收（前後各半，持續告警）：…」。`golden [0, 2850]` 是訓練用的前半（既有寫法，不改；§10-3）。

### 3.6 (f) 自動建議只看勾選的參數：`src/health_index/deploy/demo.py`

1. `golden_arg_from_spec(name: str, spec, *, window: int | None = None, features=None, **build_kwargs)`：新增 `features`（**明確的關鍵字參數**，不能留在 `**build_kwargs` 裡：那會傳到 `registry.build`，自家資料的 `build` 收到參數就拋 `TypeError`）。docstring 最後加一段：

   ```
   features（TF-2 (f)）：第①關勾選的參數（None＝全部）。自家資料的自動建議只看這些參數（取消勾選一直不動的參數後，
   自動建議才找得到段）；示範資料不看，行為不變。
   ```

   自家資料分支改成 `return _wsd.auto_golden(name, "long" if spec == "auto_long" else "stable", window=window, features=features)`。示範資料的分支**不用** `features`。
2. `fwer_preview`：`golden_arg_from_spec(name, golden_spec, window=window, features=features, **build_kwargs)`（排版可拆成先 `garg = ...` 再 `return _preview(name, golden=garg, ...)`）。
3. `fit_plan_preview`：`else golden_arg_from_spec(name, golden_spec, window=window, features=features, **build_kwargs))`。
4. `resolve_golden_runs(name: str, spec, *, window: int | None = None, features=None, **build_kwargs) -> dict`：`arg = golden_arg_from_spec(name, spec, window=window, features=features, **build_kwargs)`。
5. `own_data_block`：`garg = (golden if isinstance(golden, (np.ndarray, tuple)) else golden_arg_from_spec(dataset, golden, window=window, features=features))`（畫面 `_build` 先呼叫它、傳的是規格字串 `"auto"`）。
6. `build_model_for_process`：`garg = golden_arg_from_spec(dataset, golden, window=int(window), features=features)`。

- `demo.py:297`（分段分析）的 `golden_arg_from_spec(name, golden, **build_kwargs)` **不改**（不是精靈）。
- 行為：自家資料、取消勾選時，自動建議需要的長度用勾選的參數數算（`minimum_rows(w, len(cols))`），「段內每個參數都有變化」只看勾選的參數。全選（`features=None`）時與現在逐位相同。

### 3.7 (d) 第①關預設

**(1) `demo.py`**：在 `available_datasets` 之後加：

```python
def demo_data_ready() -> bool:
    """示範資料（TEP）的檔案在不在（TF-2 (d)）：與 ``registry.build`` 讀檔同一個路徑（``tep.DEFAULT_DIR``，相對於
    啟動資料夾）、同一組檔名；只看檔案在不在，不讀內容（Rule 6）。試用包沒有示範資料（依授權不上傳）。"""
    from ..adapters import tep
    return all(os.path.isfile(os.path.join(tep.DEFAULT_DIR, f + ".mat")) for f in {p[0] for p in tep._PLAN})
```

（`os` 已在檔頭 import。用 `tep._PLAN` 是為了與讀檔同一組檔名；不另寫一份檔名清單。）

**(2) `frontend/demo_app.py` `_wiz_bind`** 新製程那一支：把

```python
        source = "workspace" if _wsd.is_own((wp or {}).get("preset")) and not taken_back else no_update
```

改成

```python
        # TF-2 (d)：試用包沒有示範資料時，預設改選「資料管理裡的資料版本」（收回時照舊不重設，G3）
        own_first = _wsd.is_own((wp or {}).get("preset")) or not demo.demo_data_ready()
        source = "workspace" if own_first and not taken_back else no_update
```

- 有示範資料時行為不變（回 `no_update`）。收回（`taken_back`）時照舊不重設（G3：重設會連鎖重跑 `_on_dataset`、清掉選擇與人工確認）。
- 版面的初始值 `value="demo"` 不改：進精靈一定先觸發 `wiz-proc`，`_wiz_bind` 會設好。`_wiz_source` 由 `wiz-proc` 觸發時照 G2 V8 把資料源清空、請人自己選；改預設後 `wiz-source` 也會同一次觸發，見 (3)。
- 「示範資料」選項照舊列出（不刪、不停用）。

**(3) `frontend/demo_app.py` `_wiz_source`（審查補）**：在取 `triggered` 的那段 `try/except` 之後（仍在 `if triggered is None:` 裡）加兩行：

```python
        if "wiz-proc.data" in wb.triggered_props():  # TF-2 (d)：沒有示範資料時 _wiz_bind 也改寫 wiz-source，兩個輸入
            triggered = "wiz-proc"  # 同一次觸發；以「新增產線」為準（G2 V8），不靠 Dash 排的順序
```

- 為什麼：Dash 4.4.1 的 `ctx.triggered_id` 只回第一個觸發者；本批讓沒有示範資料時每次「新增監控製程」都同時改到 `wiz-proc` 與 `wiz-source`，若 Dash 把 `wiz-source` 排在前面，就會走 `current in values`，把新產線建到上一條線的資料上（G2 V8 要防的事）。看「觸發者裡有沒有 wiz-proc」就不靠順序（§11 D19）。
- `wb.triggered_props()`（既有，`frontend/workbench.py`）不在 callback 裡回空集合：直接呼叫（測試傳 `triggered=` 或不傳）時不生效，`test_api_sources_ui.py` 等不受影響。只放在 `if triggered is None:` 裡。
- 其餘分支不動：`wiz-pulled`、`bound in values` 仍在前面（剛抓好的資料、從資料管理帶 preset 進來的仍優先）。
- 若 Dash 分成兩次觸發（先 wiz-proc、再 wiz-source 單獨一次），這兩行救不了（第二次會走 `values[0]`）；依 dash_renderer 會合併同一 callback 的 changedPropIds 推斷不會發生（NOT VERIFIED，§10-13），§7.2 第 4、9 步在瀏覽器檢查。

### 3.8 第②關：`frontend/demo_app.py`（(a)(c)(f)）

**(1) `_golden_fig`**：在 `fig.update_layout(...)` 之後、`return fig` 之前加一行 `_golden_time_axis(fig, pv)`，並在 `_golden_fig` 之後加：

```python
GOLDEN_AXIS_TIME = "時間（台灣時間；停機沒有資料的期間不佔寬度）"


def _golden_time_axis(fig, pv):
    """TF-2 (c)：預覽圖橫軸刻度改寫台灣時間。座標仍是列號（綠框、色帶、拉桿同一套），只換刻度文字與滑鼠提示。
    只在每個預覽點的時間都有時差時才換（自家資料一律存 UTC）；示範資料的時間沒有時差（合成的日期），照舊「資料列索引」
    （shown_time 規則：不猜時區）。"""
    import pandas as pd
    xs, ts = pv.get("series_x") or [], pv.get("series_t") or []
    if not xs or len(ts) != len(xs):
        return
    if any(pd.isna(pd.Timestamp(t)) or pd.Timestamp(t).tzinfo is None for t in ts):
        return
    shown = [_chart_time(t)[:16] for t in ts]
    k = min(6, len(xs))  # 6 個刻度，取在預覽點上（每個預覽點的時間就是那一列的資料時間）
    picks = sorted({round(i * (len(xs) - 1) / max(k - 1, 1)) for i in range(k)})
    fig.data[0].update(customdata=shown,
                       hovertemplate="%{customdata}（台灣時間）<br>列 %{x}<br>偏離度 %{y} σ<extra></extra>")
    fig.update_xaxes(title=GOLDEN_AXIS_TIME, tickmode="array", tickvals=[xs[i] for i in picks],
                     ticktext=[shown[i] for i in picks])
```

- 為什麼座標不改成時間：綠框、色帶、拉桿都是列號；改座標要把每一個區間都換算成時間，而且停機沒有列的期間會變成空白（與「列號＝第幾筆」的拉桿對不上）。只換刻度文字＝看得到日期、其他不動。代價：橫軸間距依筆數、不依時間，標題寫明。
- `_chart_time` 定義在檔案較後面，執行時才呼叫，沒問題。不用 numpy（`demo_app.py` 檔頭沒有 import numpy）。
- 畫面（試作實跑，trial_sim）：橫軸標題「時間（台灣時間；停機沒有資料的期間不佔寬度）」，刻度「2026-09-01 00:15」「2026-09-03 02:15」「2026-09-05 04:15」…（預覽點是 30 列一箱的中點，所以是 00:15）。

**(2) `_golden_preview`**：

- 在 `note = None` 之後加：
  ```python
    untrusted = None  # TF-2 (a)：後端「結果不可信」警告原文
    all_feats = [o["value"] for o in (feat_opts or [])]
    features = None if (not feats or set(feats) == set(all_feats)) else feats
    fkey = sorted(features) if features else None  # TF-2 (f)：自家資料的自動建議依第①關勾選的參數
  ```
  並刪掉 `if n_sel:` 裡原本算 `all_feats`、`features` 的兩行（改用上面的；值相同）。
- 自動建議那一支：
  ```python
        same = (stored.get("mode", "auto") == mode and stored.get("name") == pv["name"]  # TF-2：換資料不沿用
                and (not own or (stored.get("window") == int(window or 60) and stored.get("features") == fkey)))
        runs = stored.get("runs", []) if same else []
        untrusted = stored.get("untrusted") if same and runs else None
  ```
  `catch_warnings` 裡改成 `runs = demo.resolve_golden_runs(pv["name"], mode, window=int(window or 60), features=features)["runs"]`，「沒有可延長」那個 `if` 之後加 `untrusted = _untrusted_message(caught)`。`except` 那一支不動。
  `name` 對示範資料也比（換示範資料同樣不該沿用）；舊的 store 沒有 `name` → 當作不同、重算（只多算一次）。這是既有 bug（§2.2），本批要改 `same` 這一行，順手修（§11 D18）。
- `extra = [...]` 改成（`period`、`warn` 放在最前面）：
  ```python
    period = _period_line(pv["name"], runs) if mode in ("auto", "auto_long", "range") else None  # TF-2 (c)
    warn = (html.Div([wb.notice(wb.AUTO_UNTRUSTED_TITLE, wb.AUTO_UNTRUSTED_TEXT, "warning"),
                      html.Small(f"系統訊息（回報問題時可附上）：{untrusted}", className="pg-help")])
            if untrusted and runs else None)  # TF-2 (a)
    extra = [x for x in (period, warn,
                         html.Div(note, style={"fontSize": "12px", "color": "#946200"}) if note else None,
                         plan_line, length_hint) if x is not None]
  ```
- 讀數的第一句（「已建議訓練候選段…」「已選連續區間 [s:e]　約 N 筆」「已勾選…」）**一字不動**（既有測試鎖「735」「3000」「900」等數字）；勾選生產批次（示範資料）沒有期間一行。
- callback 的 Input／Output／State **不改**。
- **建模方式預告的捷徑不動**：`if n_sel:` 裡 `plan_spec` 那段（含 `features is None` 條件：只有全選時才直接用已算好的 runs）照舊；取消勾選時仍把規格字串交給 `fit_plan_preview` 依子集重算（§3.6 第 3 步讓它和建模一致）。不要把捷徑擴到子集（會改變預告的計算路徑）。

**(3)** 在 `_golden_preview` 之後、`_auto_golden` 的 `@app.callback` 之前加兩個函式：

```python
def _untrusted_message(caught):
    """TF-2 (a)：自動選段的警告裡第一則「結果不可信」的原文（adapters/dataframe.py 的退化警告）；沒有回 None。"""
    return next((str(c.message) for c in caught if "結果不可信" in str(c.message)), None)


def _period_line(name, runs):
    """TF-2 (c)：第②關讀數下方的期間一行（自家資料、恰好一段時）；讀不到回 None（讀數只寫原本那一句，不猜）。"""
    if not _wsd.is_own(name) or len(runs or []) != 1:
        return None
    try:
        span = _wsd.selection_span(name, int(runs[0][0]), int(runs[0][1]))
    except Exception:  # noqa: BLE001 - 只影響說明文字
        return None
    return html.Div("期間：" + wb.baseline_period_text(span)) if span else None
```

**(4) `_auto_golden`**：callback 加兩個 State（放在 `State("window", "value")` 之後）：`State("feature-sel", "value"), State("feature-sel", "options")`；簽名 `def _auto_golden(_n, name, mode="auto", window=None, feats=None, feat_opts=None):`；函式本體改成：

```python
    import warnings as _w
    mode = mode if mode in ("auto", "auto_long") else "auto"
    all_feats = [o["value"] for o in (feat_opts or [])]
    features = None if (not feats or set(feats) == set(all_feats)) else feats
    caught: list = []
    try:
        with _w.catch_warnings(record=True) as caught:  # TF-2 (a)：警告存進 auto-runs，第②關照實顯示
            _w.simplefilter("always")
            r = demo.resolve_golden_runs(name, mode, window=int(window or 60), features=features)
    except Exception:
        r = {"runs": [], "n_selected": 0}
    return {**r, "name": name, "mode": mode, "window": int(window or 60),
            "features": sorted(features) if features else None, "untrusted": _untrusted_message(caught)}, mode
```

（docstring 不動。`running=wb.busy_controls("auto_golden")` 不動：`test_ui_common_g1.py` 的 `_OWNERS` 鎖著它。）

**(5) `_reset_wiz_confirm`**：callback 在 `Input("window", "value")` 之後加 `Input("feature-sel", "value")`（`State(*wb.CURRENT_USER)` 仍在最後）；簽名 `def _reset_wiz_confirm(_wp, _name, mode=None, _rng=None, _auto=None, _window=None, _feats=None, current_user=None):`；把

```python
    keep = {"golden-range"} if auto else {"window"}  # 這兩種觸發不改變選到的段
```

改成

```python
    # 這些觸發不改變選到的段（TF-2 (f)：自動建議依勾選的參數，改勾選會改變建議段；自選區間不會）
    keep = {"golden-range"} if auto else {"window", "feature-sel"}
```

- 自動建議時改勾選 → 建議段可能變 → 清掉人工確認（P1-M4 收尾 (7) 的規則：確認的是「這一段」）；自選區間時改勾選 → 段不變 → 不清（免得人白填）。

**(6) `_OWN_RULE`（第②關自家資料的規則說明，使用者看得到）**：「段內每個參數都有變化」改成「段內勾選的每個參數都有變化」，其餘一字不動。`_golden_preview` 捷徑那兩行註解（「與建模同一套、全參數」）不改：TF-2 之後仍正確（只有全選時才走捷徑）。

**畫面文字原文（試作實跑，trial_sim `L1_2026-09.csv`、6 個參數、每段 60 筆、自動建議：穩定優先）**：

> 已建議訓練候選段（穩定優先）：1 段、共 360 筆（請對照紀錄確認）／**期間：2026-09-01 00:00～05:59（台灣時間），列 [0:360]，產品 A**／**自動建議的結果不可信**／**系統的自動建議沒有把握，只能先給上面這一段；用它建出來的模型可能通不過驗收、不能啟用。請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。**／**系統訊息（回報問題時可附上）：golden='auto'：無長度≥360 的段（變點過密，n=5760）→ 退回前 360 樣本為 golden（結果不可信）。**／建模方式：前後各半（前半 180 筆訓練、後半 180 筆檢查誤報）／…／依目前長度（360 筆、每段 60 筆），若這條線的資料前後相依（連續製程常見），加強檢查不會開：…

自選連續區間第 0～5700 列：

> 已選連續區間 [0:5700]　約 5700 筆／**期間：2026-09-01 00:00（台灣時間）～2026-09-04 22:59（台灣時間），列 [0:5700]，產品 A**／建模方式：前後各半（前半 2,850 筆訓練、後半 2,850 筆檢查誤報）／…

（「系統訊息」是後端警告原文，含研究用語 `golden='auto'`；保留是為了試用者回報時附上原文〔指南第 8 章〕，交 G5a 盤點，§8.3。列號試作時用「～」連接，依審查改成和讀數第一句、拉桿同寫法的「列 [起:迄]」，§11 D4；其餘是試作實跑原文。）

### 3.9 跑測試、驗證、文件

1. §3.1 那 10 條全綠（撰寫時複本實跑 20 passed：新檔 7＋p011 檔 12＋兩條 T-W，約 5 秒）。
2. 受影響的測試檔（`batch_protocol.md` §3）：`tests/test_tf2_first_import_and_build.py tests/test_workspace_datasets.py tests/test_data_workspace_ui_p011.py tests/test_unverified_activation.py tests/test_ui_common_g1.py tests/test_ui_priority_shell_g3.py tests/test_p0_closeout.py tests/test_line_stop_gap.py tests/test_workbench_ui.py tests/test_fleet.py tests/test_fwer_rule.py tests/test_ui_residue_g2.py tests/test_data_workspace.py tests/test_data_workspace_ui.py tests/test_data_workspace_invalid.py tests/test_data_workspace_time.py tests/test_ingest_file.py tests/test_ingest_api.py tests/test_p1_fixups_17a.py tests/test_assets_demo.py tests/test_fit_plan.py tests/test_demo.py tests/test_candidate_workspace.py tests/test_line_page_l1.py tests/test_api_sources_ui.py tests/test_auto_golden.py`（最後三個是審查後補的：手冊與畫面字串的禁用字、`_wiz_source`、`auto_golden` 的警告；撰寫時在複本約 6 分鐘；複本沒有 `data/tep`、`docs/`、`tools/`，31 條失敗與 `test_ingest_api.py` 收集失敗在未改的複本上相同，§10-1）。在 repo 裡要**全綠**。
3. commit 前全套一次（約 28 分鐘）全綠。
4. 型別比對淨新增 0（`batch_protocol.md` §4；撰寫時沒跑，NOT VERIFIED）。
5. 變異測試 §5.4。
6. 獨立複審 ≥2 視角（程式審查＋行為重現 §7）。
7. 文件 §8；兩個 commit（§8.6）。

---

## 4. 資料格式

- **模型紀錄新增一個加法欄位**：自家資料的模型，`provenance`（登錄 `registry.json` 的模型紀錄與模型檔 `bundle.provenance` 同一份）多一個鍵 `baseline_span`：
  ```json
  {"rows": [70, 190], "start": "2026-09-03T22:00:00+00:00", "end": "2026-09-08T21:00:00+00:00", "products": ["A"]}
  ```
  `rows`＝建模時選的正常基準段（含起、不含迄；**與精靈拉桿同一套列號、是選的整段**，不是 `golden_range` 的前半）；`start`／`end`＝第一筆與最後一筆的資料時間（UTC ISO）；`products`＝段內產品（依出現順序）。讀不到資料時不寫這個鍵。
  - 舊紀錄（沒有這個鍵）：模型資訊照舊，不猜（T-TF2-3 鎖住）。示範資料的模型沒有 `provenance`，不受影響。
  - `provenance` 不入指紋（`demo.py` 既有註解「不入指紋」）；沒有任何程式比對整個 `provenance`（撰寫時 `grep provenance` 確認：只讀 `snapshot_title`、`dataset`、`applicable_products` 等個別鍵）。
- **`auto-runs`（`dcc.Store`，只在這個分頁的記憶體）**多三個鍵 `name`（資料集名稱）、`features`（排序過的參數清單或 `None`）、`untrusted`（警告原文或 `None`）。舊的 store 內容沒有這些鍵：`name` 讀不到＝當作別份資料、重算；`features` 讀成 `None`（＝全選，與現在相同），`untrusted` 讀成 `None`。
- 其他存檔格式**不改**（資料版本、報告、待辦、設定）。
- **不得改字面的字串**（被程式或測試比對；本批只讀不改）：`adapters/dataframe.py` 四則警告裡的「結果不可信」（`_untrusted_message` 比對它）與「沒有可延長」；「沒有夠長的乾淨資料可以自動建議：…請改用「自選連續區間」，或匯入更長的資料。」整句（測試 `match="每個參數都有變化"`）；「已建議訓練候選段（」「已選連續區間 [」「已勾選 」三種讀數第一句；「訓練參數沒有變異」開頭；「Excel 表格超過列／欄限制，請縮小範圍。」「請提供 {limit}且不超過 {MAX_COLUMNS} 欄的資料。」；`wb.notice` 的結構。本批新字串：`AUTO_UNTRUSTED_TITLE`、`AUTO_UNTRUSTED_TEXT`、`GOLDEN_AXIS_TIME`、`UPLOAD_LIMIT_NOTE`、「期間：」一行（列號寫「列 [a:b]」）、`_OWN_RULE` 改的「段內勾選的每個參數都有變化」、「｜正常基準段 」、`_flat_hint` 句型、新的「訓練參數沒有變異：…」與 0 命中保存訊息、`fpr_high_inside` 新補救句（測試鎖住，改字要連同測試與手冊）。

---

## 5. 測試計畫

### 5.1 新檔與沿用的工具

新檔 `tests/test_tf2_first_import_and_build.py`。從 `tests/test_workspace_datasets.py` import `FEATURES`、`W`、`_build`、`_line_with_gap`、`_mapping`、`_own_with`、`_values`、`_wizard` 與夾具 `own`（**不得 import `test_` 開頭的名稱**）。其餘用 production 模組。不在 pytest 以外 import `tests/`。

**與既有測試的關係（`specs/README.md` 規則 6：不寫重複）**：

- (a)：沒有任何測試檢查「結果不可信」顯示在畫面（`test_auto_golden.py` 只測後端警告本身）→ 新寫 T-TF2-1（含最後採用整段時不喊、換資料不沿用 `auto-runs`）。
- (b)：`test_unverified_activation.py` T-W5b-1 只比對擋下的代碼、不比對補救句 → 新寫 T-TF2-2（一條斷言）。
- (c)：沒有測試檢查讀數的期間、預覽圖刻度、模型資訊的期間 → 新寫 T-TF2-3。
- (d)：`test_ui_priority_shell_g3.py` T-E12 測「從資料管理進來預選自家資料」與收回不重設；沒有「找不到示範資料」→ 新寫 T-TF2-4（含與 G2 V8 同一次觸發時仍清空）。
- (e)：保存訊息已有 `test_save_message_lists_per_column_hits_runs_and_new_version` → **改它的期望值**（§6-2），不另寫；上傳框說明、無尺寸 .xlsx 沒有測試 → 新寫 T-TF2-5、T-TF2-6。
- (f)：訊息已有 T-W7b → **改期望值**（§6-1）；人工確認清除已有 `test_baseline_confirmation_is_cleared_…` → **加觸發**（§6-3）；自動建議的參數名稱與「取消勾選後找得到段」沒有測試 → 新寫 T-TF2-7（原句「每個參數都有變化」已由 `test_auto_suggestion_skips_runs_…` 鎖，T-TF2-7 不重複斷言）。

### 5.2 每條測試

「目前」＝在 `fe99dd3`（未改程式）上應紅或綠（撰寫時複本實跑）。

| 測試 | 情境 | 斷言 | WHY | 目前 |
|---|---|---|---|---|
| `test_ttf2_1_auto_suggestion_that_fell_back_says_so_and_points_to_a_manual_range` | 600 列每小時一筆全程穩態的自家資料、每段 20 筆（需要 120 筆）；把 `dataframe.detect_change_points` 換成每 50 列一個變點（`_auto_select_golden` 與警告都是原程式）；**前置**：`auto_golden` 退回前 120 列並發「退回前 120 樣本…結果不可信」；另一份同型資料 PRES 前 120 筆是定值 | 一載入的讀數含警告原文、`AUTO_UNTRUSTED_TITLE`、「自選連續區間」、「，列 [0:120]，產品 A」，不含「長度優先」；`_auto_golden` 存的 `untrusted` 含「結果不可信」、runs `[[0, 120]]`，用存的 runs 重畫仍有標題；反向（只有一個變點 300）：`untrusted is None`、讀數沒有警告；反向（沒有變點、回整段）：`untrusted is None`、runs `[[0, 600]]`；PRES 前 120 筆定值時 `auto_golden` 回整段、沒有轉發警告，把上一份資料存的 `auto-runs` 帶過來也不沿用（「共 600 筆」、沒有黃框）；`AUTO_UNTRUSTED_TEXT` 逐字 | 今天的走查：警告被吞掉，照預設建模被擋、不知道為什麼；兩條路徑都要；沒有退化、或最後採用整段時不得喊（會被學會忽略，還會把人從好的建議推去手選）；換資料不能顯示上一份的段與黃框 | **紅** |
| `test_ttf2_2_failed_acceptance_also_suggests_a_longer_normal_period` | 今天 `l1__v1` 形狀的驗收紀錄（後半 3 段、2 段持續告警） | `fpr_high_inside` 的補救逐字等於新句 | 段太短也是原因 | **紅** |
| `test_ttf2_3_selection_shows_taiwan_time_and_product_and_the_model_keeps_the_period` | `own` 夾具（480 列、每小時一筆、第 440 列起產品 B）；自選 [70, 190]、[400, 470]；建模 (70, 190) | 讀數第一句不動、期間一行逐字（台灣時間、列 [70:190]、產品 A）；跨產品寫「產品 A、B」；`selection_span` 空範圍、超出範圍回 None；預覽圖標題 `GOLDEN_AXIS_TIME`、第一個刻度「2026-09-01 08:00」、刻度位置與綠框仍是列號；示範資料（synthetic）照舊「資料列索引」、沒有刻度文字；模型紀錄 `baseline_span` 逐字；模型資訊含「｜正常基準段 …，列 [70:190]，產品 A｜」；拿掉 `baseline_span` 的舊紀錄沒有「正常基準段」 | 拿操作日誌、品質月報對照期間與產品；列號仍要和拉桿一致；舊紀錄不猜 | **紅** |
| `test_ttf2_4_wizard_defaults_to_own_data_when_the_demo_data_is_missing` | `own` 夾具；`tep.DEFAULT_DIR` 指到空資料夾，再放三個空 `.mat`；`wb.triggered_props` 換成固定集合 | 沒有示範資料：新製程 `_wiz_bind(...)[4] == "workspace"`、`demo_data_ready() is False`；收回時 `no_update`；有了檔案：`True`、照舊 `no_update`；`wiz-proc` 與 `wiz-source` 同一次觸發時 `_wiz_source` 清空資料下拉、只改資料來源時照舊 | 試用包沒有示範資料；收回不能重設（G3）；改預設後仍要照 G2 V8 清空，不靠觸發順序 | **紅** |
| `test_ttf2_5_upload_box_says_what_happens_above_the_size_limit` | `fdw.layout()` 裡 `dm-file-box` | 含「不會有任何反應」與 `UPLOAD_LIMIT_NOTE`；常數逐字、數字取自 `MAX_BYTES`、含「10 MB」 | 超過上限時畫面完全沒反應 | **紅** |
| `test_ttf2_6_xlsx_without_size_information_is_read_normally` | openpyxl `write_only` 寫的 .xlsx（**前置**：`max_row is None`） | 5 列×3 欄照常讀、值正確；12 列配 `max_rows=10` 仍拋「請提供 1–10 列」 | 英文錯誤試用者看不懂；上限不能因此放寬 | **紅**（TypeError，就是這個 bug） |
| `test_ttf2_7_no_variance_names_the_parameter_and_unchecking_it_lets_the_suggestion_work` | `own` 的資料、第 61～199 列（最早一段夠長的乾淨資料）PRES 定值 | 自動建議的錯誤加上「最早一段…（台灣時間 2026-09-03 21:00～2026-09-09 15:00，列 [61:200]）裡，PRES 從頭到尾同一個值；…」（原句由既有測試鎖），不點名 FEED、TEMP；`training_problems` 新訊息逐字；只勾 FEED、TEMP 時 `resolve_golden_runs`、`golden_arg_from_spec("auto_long")` 找到 61～200；畫面：全選時「無法自動建議…PRES…」，存的空結果在改勾選後不沿用（「共 139 筆」、「，列 [61:200]，產品 A」、停機門檻 240 時「建模方式：前後各半」且沒有「無法預告」）、存的只勾兩個的結果在勾回全部後不沿用；畫面 `_build`（只勾兩個、自動建議）建得成、`baseline_span.rows == [61, 200]`、`golden_range == [61, 130]`；`auto-runs` callback 有 `feature-sel` 的 State；`_OWN_RULE` 寫「勾選的每個參數」；按「試算加強檢查」（`_fwer_try`，停機門檻 240）得到試算結果、不是「試算無法完成」 | 真實資料最可能撞的牆；取消勾選要真的有用（預覽、按鈕、建模、試算、預告同一套） | **紅** |

### 5.3 測試檔全文（照抄）

```python
"""TF-2 第一次匯入與建模不撞牆（docs/handoff/trial_first_plan.md §3.2 第 2 列；規格 docs/handoff/specs/TF-2.md）——WHY 測試（Rule 9）。

WHY 總述：2026-10-14 用模擬資料從匯入走到建模，照預設操作會撞到的牆都在這裡：
- 自動建議只挑了最前面 6 小時（後端其實發了「結果不可信」的警告，畫面沒顯示），建出來的模型啟用不了；
- 選段只看得到「第幾列」，拿操作日誌、品質月報對不起來，也看不出挑到哪個產品；
- 試用包沒有示範資料，精靈第①關卻預設選示範資料；
- 第一次保存就寫「和沒宣告的版本不同」，其實沒有那個版本；檔案超過 10 MB 時畫面完全沒反應；串流寫法的 .xlsx 出現英文錯誤；
- 真實資料夾雜設定值、開關狀態，「訓練參數沒有變異」卻不說是哪一個，取消勾選之後自動建議也照樣找不到段。
偵測器數學不動（Rule 5）：本批只改說法、預設值與自動建議看哪些參數。
"""
import io
import os
import warnings
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from dash import no_update

from frontend import data_workspace as fdw
from frontend import fleet, workbench as wb
from health_index.adapters import dataframe as _df
from health_index.adapters import tep
from health_index.deploy import activation, demo
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.assets import AssetStore
from health_index.deploy.candidate_workspace import training_problems
from health_index.deploy.data_workspace import MAX_BYTES, DataWorkspace, read_table
from test_workspace_datasets import (FEATURES, W, _build, _line_with_gap, _mapping, _own_with, _values,  # noqa: F401
                                     _wizard, own)

_ROOT = Path(__file__).resolve().parents[1]
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))
_OPTS = [{"label": c, "value": c} for c in FEATURES]


def _text(node):
    out = []

    def walk(n):
        if n is None:
            return
        if isinstance(n, (str, int, float)):
            out.append(str(n))
            return
        if isinstance(n, (list, tuple)):
            for k in n:
                walk(k)
            return
        walk(getattr(n, "children", None))
    walk(node)
    return "／".join(out)


def _steady_own(tmp_path, monkeypatch, n=600, flat_head=0, sub="3"):
    """一份全程穩態、同一產品、同一生產段、每小時一筆的資料版本（乾淨資料夠長，自動建議會真的去切段挑選）。
    flat_head＞0：PRES 在最前面這幾筆是定值（真實資料常見：某個參數只在開頭不動）。"""
    ws, md = tmp_path / f"ws{sub}", tmp_path / f"models{sub}"
    md.mkdir()
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(ws))
    z = np.random.default_rng(23).normal(size=(n, 2))
    pres = 3 + z[:, 1]
    pres[:flat_head] = 3.0
    t = pd.date_range("2026-09-01 08:00", periods=n, freq="h")
    frame = pd.DataFrame({"時間": t.strftime("%Y-%m-%d %H:%M:%S"), "FEED": 10 + z[:, 0],
                          "TEMP": 50 + 0.97 * z[:, 0] + 0.25 * z[:, 1], "PRES": pres,
                          "產品": "A", "機台": "L1", "模式": "steady", "批次": "C1"})
    store = DataWorkspace(ws)
    up = store.upload("steady.csv", frame.to_csv(index=False).encode("utf-8"))
    rec = store.create_snapshot(up["id"], _mapping(), title="A 線 穩態")
    return dict(ws=ws, md=md, reg=str(md / "registry.json"), rec=rec, name=wsd.dataset_name(rec["id"], 1))


def test_ttf2_1_auto_suggestion_that_fell_back_says_so_and_points_to_a_manual_range(tmp_path, monkeypatch):
    """T-TF2-1 WHY：試用走查時「自動建議：穩定優先」找不到夠長的平穩段（變點太密），後端退回「最前面 N 筆」並發出
    「結果不可信」的警告，但第②關的讀數只寫「共 360 筆（請對照紀錄確認）」——照預設建下去，驗收擋下、模型啟用不了，
    試用者不知道為什麼、也不知道該怎麼辦。警告要照實顯示（含原文，回報時可附上），並指路到「自選連續區間」。
    兩條路徑都要：資料一載入就算的那次（_golden_preview），以及按「重新自動挑選」存進 auto-runs 的那次（_auto_golden）。
    沒有退化時不得出現（否則每次都喊不可信，試用者會學會忽略它）；最後採用的是整段乾淨資料時也不得出現（後端的警告
    講的是被換掉的那個結果，讀數卻寫整段：自相矛盾，還會把人從好的建議推去手選）。退化是真的走偵測器的退化分支：
    只把變點偵測換成固定很密的變點，_auto_select_golden 與它的警告文字都是原本的程式。換了資料版本，上一份資料按
    「重新自動挑選」存下的結果不得沿用（會在 B 的畫面上顯示 A 的段、期間與黃框）。"""
    o = _steady_own(tmp_path, monkeypatch)
    ui = _wizard(o, monkeypatch)
    dense = lambda X, config=None: list(range(50, len(X), 50))  # noqa: E731
    monkeypatch.setattr(_df, "detect_change_points", dense)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        mask = wsd.auto_golden(o["name"], "stable", window=W)
    assert np.flatnonzero(mask).tolist() == list(range(120)), "前置：退回最前面 120 筆"
    assert any("退回前 120 樣本" in str(c.message) and "結果不可信" in str(c.message) for c in caught)
    pv = demo.dataset_preview(o["name"])
    args = ([0, 600], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)
    text = _text(ui._golden_preview("auto", *args)[1])
    assert "結果不可信" in text and "退回前 120 樣本" in text, text  # 後端原文照實顯示
    assert wb.AUTO_UNTRUSTED_TITLE in text and "自選連續區間" in text and "長度優先" not in text  # T7-10：不拿長度優先當補救
    assert "，列 [0:120]，產品 A" in text, text  # 自動建議也寫出期間與產品（前 10 件第 3 件：看得出挑到哪個產品）
    dense_stored, mode = ui._auto_golden(1, o["name"], "auto", W, FEATURES, _OPTS)
    assert mode == "auto" and "結果不可信" in dense_stored["untrusted"] and dense_stored["runs"] == [[0, 120]]
    text = _text(ui._golden_preview("auto", [0, 600], [], dense_stored, pv, W, FEATURES, _OPTS, {"mode": "new"}, None,
                                    None)[1])
    assert wb.AUTO_UNTRUSTED_TITLE in text, "按「重新自動挑選」之後也要看得到"
    # 反向：變點不密、挑得到夠長的平穩段 → 不喊不可信
    monkeypatch.setattr(_df, "detect_change_points", lambda X, config=None: [300])
    stored, _mode = ui._auto_golden(1, o["name"], "auto", W, FEATURES, _OPTS)
    assert stored["untrusted"] is None and stored["runs"] == [[0, 300]]
    text = _text(ui._golden_preview("auto", *args)[1])
    assert "結果不可信" not in text and wb.AUTO_UNTRUSTED_TITLE not in text
    # 反向：最後採用的是整段乾淨資料 → 不喊。(1) 未偵測到變點（後端回整段並發「未偵測到變點…結果不可信」）
    monkeypatch.setattr(_df, "detect_change_points", lambda X, config=None: [])
    stored, _mode = ui._auto_golden(1, o["name"], "auto", W, FEATURES, _OPTS)
    assert stored["untrusted"] is None and stored["runs"] == [[0, 600]]
    # (2) 變點很密、退回的前 120 筆裡 PRES 不動 → auto_golden 改建議整段乾淨資料（試用走查同型）
    f = _steady_own(tmp_path, monkeypatch, flat_head=120, sub="flat")
    ui = _wizard(f, monkeypatch)
    monkeypatch.setattr(_df, "detect_change_points", dense)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        mask = wsd.auto_golden(f["name"], "stable", window=W)
    assert mask.all() and len(mask) == 600 and not any("結果不可信" in str(c.message) for c in caught)
    # 換資料：上一份資料按「重新自動挑選」存的結果（[[0, 120]]＋不可信）不沿用到這一份
    text = _text(ui._golden_preview("auto", [0, 600], [], dense_stored, demo.dataset_preview(f["name"]), W, FEATURES,
                                    _OPTS, {"mode": "new"}, None, None)[1])
    assert "共 600 筆" in text and wb.AUTO_UNTRUSTED_TITLE not in text and "結果不可信" not in text, text
    assert wb.AUTO_UNTRUSTED_TEXT == ("系統的自動建議沒有把握，只能先給上面這一段；用它建出來的模型可能通不過驗收、不能啟用。"
                                      "請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。")


def test_ttf2_2_failed_acceptance_also_suggests_a_longer_normal_period():
    """T-TF2-2 WHY：自動建議只挑 6 小時、後半 2 段都持續告警時，擋下的補救只寫「改選前後狀態一致的正常期間」——
    試用者看不出「段太短」也是原因。補一句「或選長一點、確定正常的期間」。"""
    acc = {"available": True, "schema": 2, "window": 60, "persistence_k": 2, "primary_group": "inside",
           "groups": {"inside": dict(source="holdout_in_selection", rows=180, windows=3, not_applicable=0, unavailable=0,
                                     scored=3, eligible=2, single=3, persistent=2, events=1),
                      "outside": {"source": "unavailable"}},
           "drift": None, "drift_recall": None, "recall_ok": None, "y_fpr_ok": None,
           "fit_plan": {"mode": "half", "reason_code": "no_truth"}}  # 試用走查 l1__v1 的形狀（後半 2 段都持續告警）
    crit = {"min_windows": 0, "alarm_count": 2}
    [high] = [b for b in activation.activation_blockers(acc, crit) if b["code"] == "fpr_high_inside"]
    assert high["remedy"] == "基準段前後半不一致：請改選前後狀態一致的正常期間（對照操作紀錄），或選長一點、確定正常的期間。"


def test_ttf2_3_selection_shows_taiwan_time_and_product_and_the_model_keeps_the_period(own, monkeypatch):
    """T-TF2-3 WHY：選段的讀數、預覽圖橫軸只有「第幾列」，工程師沒辦法拿操作日誌、品質月報對照期間；自動建議挑的是
    「最早」一段乾淨資料、不管產品，讀數也看不出挑到哪個產品（檔案從產品 B 開始時就會用 B 建模）。讀數加一行
    「期間：台灣時間 起～迄，列 [a:b]，產品 X」，列號與拉桿相同（拉桿本身仍用列號：卡值批的等料說明靠它，刻度改時間延到
    TF-4）；預覽圖刻度改台灣時間，但座標仍是列號（綠框、拉桿同一套）。建好的模型在產線頁「模型資訊」寫出建模時選的期間
    （存在模型紀錄，之後不必重讀資料）。示範資料沒有真實的日期，不改（照舊「資料列索引」）。"""
    ui = _wizard(own, monkeypatch)
    pv = demo.dataset_preview(own["name"])
    fig, readout, spec = ui._golden_preview("range", [70, 190], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None,
                                            None)
    text = _text(readout)
    assert spec == {"range": [70, 190]} and "已選連續區間 [70:190]　約 120 筆" in text  # 原本那一句不動
    assert "期間：2026-09-04 06:00（台灣時間）～2026-09-09 05:00（台灣時間），列 [70:190]，產品 A" in text, text
    cross = _text(ui._golden_preview("range", [400, 470], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None,
                                     None)[1])
    assert "，列 [400:470]，產品 A、B" in cross, cross  # 跨到產品 B 看得出來
    assert wsd.selection_span(own["name"], 70, 70) is None and wsd.selection_span(own["name"], 0, 10 ** 6) is None
    assert fig.layout.xaxis.title.text == ui.GOLDEN_AXIS_TIME and fig.layout.xaxis.ticktext[0] == "2026-09-01 08:00"
    assert fig.layout.xaxis.tickvals[0] == pv["series_x"][0] and fig.layout.shapes[-1].x0 == 70  # 座標仍是列號
    demo_fig = ui._golden_fig(demo.dataset_preview("synthetic"), [[0, 300]])
    assert demo_fig.layout.xaxis.title.text == "資料列索引" and demo_fig.layout.xaxis.ticktext is None
    # 建好的模型：紀錄存下選的期間；產線頁「模型資訊」寫出來
    p = _line_with_gap(own)
    r = _build(own, p["id"], golden=(70, 190))
    assert r["saved"], r
    m = AssetStore(own["reg"]).list_models(p["id"])[-1]
    assert m["provenance"]["baseline_span"] == {"rows": [70, 190], "start": "2026-09-03T22:00:00+00:00",
                                                "end": "2026-09-08T21:00:00+00:00", "products": ["A"]}
    info = _text(fleet._model_info_view(demo.model_history(own["reg"], p["id"])))
    assert "｜正常基準段 2026-09-04 06:00（台灣時間）～2026-09-09 05:00（台灣時間），列 [70:190]，產品 A｜" in info, info
    old = demo.model_history(own["reg"], p["id"])
    for x in old["models"]:
        x["provenance"].pop("baseline_span")
    assert "正常基準段" not in _text(fleet._model_info_view(old))  # 舊紀錄：照舊，不猜


def test_ttf2_4_wizard_defaults_to_own_data_when_the_demo_data_is_missing(own, tmp_path, monkeypatch):
    """T-TF2-4 WHY：試用包沒有示範資料（依授權不上傳），精靈第①關卻預設選「示範資料」，選了就讀不到。找不到示範資料
    時改預設「資料管理裡的資料版本」；有示範資料時照舊。建模失敗被收回時照舊不重設（G3：重設會連鎖清掉選擇）。
    改預設之後，「新增產線」與資料來源會同一次觸發第①關的資料下拉：仍要照 G2 V8 清空、請人自己選，不沿用上一條線
    的資料（否則新產線會建到上一條線的資料上），不能靠 Dash 排觸發者的順序。"""
    ui = _wizard(own, monkeypatch)
    monkeypatch.setattr(tep, "DEFAULT_DIR", str(tmp_path / "no_tep"))
    assert ui._wiz_bind({"mode": "new"}, None, triggered="wiz-proc")[4] == "workspace"
    assert demo.demo_data_ready() is False
    assert ui._wiz_bind({"mode": "new"}, {"attempts": 1}, triggered="wiz-created")[4] is no_update  # 收回：不重設
    (tmp_path / "no_tep").mkdir()
    for f in ("m1d00", "m2d00", "m3d00"):
        (tmp_path / "no_tep" / f"{f}.mat").write_bytes(b"")
    assert demo.demo_data_ready() is True
    assert ui._wiz_bind({"mode": "new"}, None, triggered="wiz-proc")[4] is no_update  # 有示範資料：照舊
    monkeypatch.setattr(ui.wb, "triggered_props", lambda: {"wiz-source.value", "wiz-proc.data"})
    assert ui._wiz_source("workspace", {"mode": "new"}, own["name"])[1] is None  # 同一次觸發：照 G2 V8 清空
    monkeypatch.setattr(ui.wb, "triggered_props", lambda: {"wiz-source.value"})
    assert ui._wiz_source("workspace", {"mode": "new"}, own["name"])[1] == own["name"]  # 只改資料來源：照舊


def _find(node, cid):
    if getattr(node, "id", None) == cid:
        return node
    kids = getattr(node, "children", None)
    for k in (kids if isinstance(kids, (list, tuple)) else [kids]):
        if k is not None and not isinstance(k, (str, int, float)):
            hit = _find(k, cid)
            if hit is not None:
                return hit
    return None


def test_ttf2_5_upload_box_says_what_happens_above_the_size_limit():
    """T-TF2-5 WHY：檔案超過 10 MB 時 dcc.Upload 在瀏覽器端直接丟掉、不觸發任何 callback，畫面完全沒反應；參數一多，
    一個月的檔就會超過。上傳框旁固定寫明會怎樣、怎麼辦（數字取自同一個上限常數，不另寫一份）。"""
    box = _find(fdw.layout(), "dm-file-box")
    assert box is not None and "不會有任何反應" in _text(box)  # 先斷言字樣（未改的程式紅在這裡，不是 AttributeError）
    assert fdw.UPLOAD_LIMIT_NOTE in _text(box)
    assert fdw.UPLOAD_LIMIT_NOTE == (f"檔案超過 {MAX_BYTES // (1024 * 1024)} MB 時不會有任何反應：請切成較短期間或加大取樣間隔；"
                                     ".xlsx 約比 CSV 小三成。")
    assert "10 MB" in fdw.UPLOAD_LIMIT_NOTE


def test_ttf2_6_xlsx_without_size_information_is_read_normally():
    """T-TF2-6 WHY：某些匯出工具用串流寫法產生 .xlsx，檔案裡沒有表格尺寸；讀取時出現英文錯誤「'>' not supported
    between instances of 'NoneType' and 'int'」，試用者無從判斷。照常讀（列數、欄數上限改由讀完後的檢查把關，
    不能因此放寬）。手動匯入與自動監控收資料共用 read_table。"""
    from openpyxl import Workbook, load_workbook

    def stream_xlsx(rows):
        book = Workbook(write_only=True)
        sheet = book.create_sheet("S")
        sheet.append(["時間", "FEED", "TEMP"])
        for i in range(rows):
            sheet.append([f"2026-09-01 08:{i:02d}:00", 10.0 + i, 50.5])
        buf = io.BytesIO()
        book.save(buf)
        return buf.getvalue()

    content = stream_xlsx(5)
    assert load_workbook(io.BytesIO(content), read_only=True)["S"].max_row is None  # 前置：真的沒有尺寸資訊
    frame = read_table(content, ".xlsx", sheet="S")
    assert list(frame.columns) == ["時間", "FEED", "TEMP"] and len(frame) == 5 and frame.iloc[4, 1] == 14
    with pytest.raises(ValueError, match="請提供 1–10 列"):
        read_table(stream_xlsx(12), ".xlsx", sheet="S", max_rows=10)  # 上限仍然有效


def test_ttf2_7_no_variance_names_the_parameter_and_unchecking_it_lets_the_suggestion_work(tmp_path, monkeypatch):
    """T-TF2-7 WHY：真實資料（60 個以上點位）夾雜設定值、開關狀態，這些參數在任何一段都不動。現在自動建議只說「需要…段內
    每個參數都有變化的資料」、建模只說「訓練參數沒有變異」，都不說是哪一個；而且第①關取消勾選之後，自動建議仍然看
    全部參數，照樣找不到段——照畫面操作走不出去。要寫出參數名稱與那一段的期間，並且讓自動建議（預覽、按鈕、建模同一套）
    只看勾選的參數（改勾選時清掉第②關人工確認，見 test_workspace_datasets 的 test_baseline_confirmation_is_cleared_…）。"""
    v = _values()
    v[61:200, 2] = 3.0  # 最早一段夠長的乾淨資料（列 61–199）PRES 是定值
    name, rec = _own_with(tmp_path, monkeypatch, v)
    with pytest.raises(ValueError) as e:
        wsd.auto_golden(name, "stable", window=W)
    msg = str(e.value)  # 原句「…段內每個參數都有變化…」由 test_auto_suggestion_skips_runs_… 鎖（不重複）
    assert ("最早一段夠長的乾淨資料（台灣時間 2026-09-03 21:00～2026-09-09 15:00，列 [61:200]）裡，PRES 從頭到尾同一個值；"
            "這種參數若本來就不會動（例如設定值、開關狀態），請在第①關取消勾選後再自動建議。") in msg, msg
    assert "FEED" not in msg.split("裡，")[-1] and "TEMP" not in msg.split("裡，")[-1]
    ds, _gt = demo.registry.build(name)
    assert training_problems(ds.frame.iloc[61:200], product="A", cadence=3600, columns=FEATURES, summary=rec["summary"],
                             minimum=120) == [
        "訓練參數沒有變異：PRES 在這段從頭到尾同一個值。請確認感測器或改選資料範圍；這種參數若本來就不會動"
        "（例如設定值、開關狀態），建模時不要選它（建模精靈第①關取消勾選）。"]
    keep = ["FEED", "TEMP"]
    assert demo.resolve_golden_runs(name, "auto", window=W, features=keep)["runs"] == [[61, 200]]
    long_mask = demo.golden_arg_from_spec(name, "auto_long", window=W, features=keep)
    assert np.flatnonzero(long_mask).tolist() == list(range(61, 200))
    o = dict(ws=tmp_path / "ws2", md=tmp_path / "models_f", reg=str(tmp_path / "models_f" / "registry.json"), name=name)
    o["md"].mkdir()
    ui = _wizard(o, monkeypatch)
    pv = demo.dataset_preview(name)
    full = _text(ui._golden_preview("auto", [0, 480], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1])
    assert "無法自動建議" in full and "PRES 從頭到尾同一個值" in full
    stored, _m = ui._auto_golden(1, name, "auto", W, FEATURES, _OPTS)  # 全選時按「重新自動挑選」：沒有段
    assert stored["runs"] == [] and stored["features"] is None
    # 每小時一筆的新線：第①關停機門檻沒填時「建模方式」只寫門檻衝突、不預告；這裡填 240（與下面 _build 同值）
    sub = _text(ui._golden_preview("auto", [0, 480], [], stored, pv, W, keep, _OPTS, {"mode": "new"}, None, 240)[1])
    assert "共 139 筆" in sub and "無法自動建議" not in sub, sub  # 取消勾選後重算，不沿用全選時存的結果
    assert "，列 [61:200]，產品 A" in sub and "建模方式：前後各半" in sub and "無法預告" not in sub, sub  # 預告同一套
    assert "勾選的每個參數都有變化" in ui._OWN_RULE  # 第②關的規則說明跟著改
    stored, _m = ui._auto_golden(1, name, "auto", W, keep, _OPTS)
    assert stored["runs"] == [[61, 200]] and stored["features"] == keep
    back = _text(ui._golden_preview("auto", [0, 480], [], stored, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1])
    assert "無法自動建議" in back and "共 139 筆" not in back  # 再勾回全部：不沿用只勾兩個時存的段
    # 建模（畫面同一條路：_build → own_data_block → build_model_for_process）：只勾 FEED、TEMP 用自動建議 → 建得成
    out = ui._build(1, {"mode": "new"}, "F 線", name, "auto", [0, 480], W, keep, _OPTS, None,
                    240, "李工程師", "每小時一筆，依停機紀錄", ["stable", "qualified"], "王小明", "9 月品質月報")
    pid = (out[4] or {}).get("process_id")
    assert pid, _text(out[1])
    m = AssetStore(o["reg"]).list_models(pid)[-1]
    assert m["provenance"]["baseline_span"]["rows"] == [61, 200] and m["golden_range"] == [61, 130]
    cb = next(v for k, v in ui.app.callback_map.items() if k.startswith("..auto-runs.data"))
    assert {"feature-sel"} <= {s["id"] for s in cb["state"]}  # 按「重新自動挑選」也依勾選的參數
    # 「試算加強檢查會不會開」也同一套（放最後：要假裝是按鈕觸發，會蓋掉 ctx）
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="btn-fwer-preview", triggered=[{"value": 1}]))
    tried = _text(ui._fwer_try(1, name, "auto", W, keep, _OPTS, None, {"mode": "new"}, None, 240))
    assert "試算結果" in tried and "試算無法完成" not in tried, tried
```

注意：撰寫時試作版本的 import 寫成一行、`golden_arg_from_spec(...auto_long...)` 寫在同一個 `assert` 裡、`load_workbook` 分兩次 import；上面只是換行與合併 import，邏輯相同。實作者照上面的版本寫，跑 §3.1 確認先紅。審查後修訂的版本（本節）已在審查者的試作複本＋§3.4(3)、§3.7(3)、§3.8 修訂上實跑：7 passed（約 4 秒）。

### 5.4 變異測試（撰寫時在 `fe99dd3` 複本＋§3 試作實跑，M1–M27 共 27 個全被抓到；M28–M35 是審查後補的，修訂者在審查者的試作複本＋修訂上實跑，8 個全被抓到；沒有已知存活的變異）

在複本裡一次改一處、跑「應抓到」那條（加探針確認 `health_index.__file__`、`frontend.__file__` 在複本內；`PYTHONPATH=<複本>/src;<複本>` 與 `-o "pythonpath=<複本>/src <複本>"` 都設、cwd 在複本），必須紅；跑完還原。「改前字串」在檔案裡必須恰好出現 1 次（不是就跳過並回報）。

| # | 檔案與改法（改前 → 改後） | 應被抓到 |
|---|---|---|
| M1 | `_golden_preview`：`untrusted = _untrusted_message(caught)` → `untrusted = None` | T-TF2-1 |
| M2 | `_auto_golden`：`"untrusted": _untrusted_message(caught)` → `"untrusted": None` | T-TF2-1 |
| M3 | `_golden_preview`：`untrusted = stored.get("untrusted") if same and runs else None` → `untrusted = None` | T-TF2-1 |
| M4 | `_golden_preview`：`if untrusted and runs else None)` → `if runs else None)`（每次都喊） | T-TF2-1（反向） |
| M5 | `activation.py`：新補救句拿掉「，或選長一點、確定正常的期間」 | T-TF2-2 |
| M6 | `_period_line`：最後一行 → `return None` | T-TF2-3 |
| M7 | `selection_span`：`ts.iloc[e - 1]` → `ts.iloc[e]`（迄多算一列） | T-TF2-3 |
| M8 | `_golden_fig`：刪掉 `_golden_time_axis(fig, pv)` | T-TF2-3 |
| M9 | `_golden_time_axis`：刪掉「時間沒有時差就不換」那兩行（示範資料也被換） | T-TF2-3（synthetic） |
| M10 | `build_model_for_process`：`provenance["baseline_span"] = span` → `pass` | T-TF2-3 |
| M11 | `fleet._model_info_view`：`period = ...` → `period = ""` | T-TF2-3 |
| M12 | `_wiz_bind`：拿掉 `or not demo.demo_data_ready()` | T-TF2-4 |
| M13 | `_wiz_bind`：拿掉 `and not taken_back` | T-TF2-4（收回） |
| M14 | `_save_message`：改回舊句 | `test_save_message_lists_per_column_hits_runs_and_new_version`（§6-2） |
| M15 | `frontend/data_workspace.py`：刪掉 `html.P(UPLOAD_LIMIT_NOTE, ...)` | T-TF2-5 |
| M16 | `read_table`：拿掉 `rows_n is not None and` | T-TF2-6 |
| M17 | `training_problems`：拿掉 `{"、".join(flat)} 在` | T-TF2-7 |
| M18 | `_flat_hint`：`if not flat:` → `if True:` | T-TF2-7 |
| M19 | `golden_arg_from_spec`：自家資料分支拿掉 `features=features` | T-TF2-7 |
| M20 | `_golden_preview`：`resolve_golden_runs(...)` 拿掉 `features=features` | T-TF2-7 |
| M21 | `_golden_preview`：`same` 拿掉 `and stored.get("features") == fkey` | T-TF2-7（勾回全部） |
| M22 | `_auto_golden`：`resolve_golden_runs(...)` 拿掉 `features=features` | T-TF2-7 |
| M23 | `build_model_for_process`：`golden_arg_from_spec(...)` 拿掉 `features=features` | T-TF2-7（畫面建模） |
| M24 | `own_data_block`：`golden_arg_from_spec(...)` 拿掉 `features=features` | T-TF2-7（畫面建模） |
| M25 | `_reset_wiz_confirm`：自動建議的 `keep` 加 `"feature-sel"` | `test_baseline_confirmation_is_cleared_…`（§6-3） |
| M26 | `_reset_wiz_confirm`：自選區間的 `keep` 拿掉 `"feature-sel"` | `test_baseline_confirmation_is_cleared_…`（§6-3） |
| M27 | `resolve_golden_runs`：拿掉 `features=features` | T-TF2-7 |
| M28 | `_golden_preview`：`if mode in ("auto", "auto_long", "range")` → `if mode == "range"`（期間只在自選區間寫） | T-TF2-1 |
| M29 | `fwer_preview`：`golden_arg_from_spec(...)` 拿掉 `features=features` | T-TF2-7（試算） |
| M30 | `fit_plan_preview`：`golden_arg_from_spec(...)` 拿掉 `features=features` | T-TF2-7（建模方式預告） |
| M31 | `auto_golden`：`if not mask[s:e].all():` → `if True:`（最後採用整段也轉發） | T-TF2-1（反向） |
| M32 | `_golden_preview`：`same` 拿掉 `and stored.get("name") == pv["name"]` | T-TF2-1（換資料） |
| M33 | `_wiz_source`：`if "wiz-proc.data" in wb.triggered_props():` → `if False:` | T-TF2-4 |
| M34 | `selection_span`：`0 <= s < e <= len(part)` → `0 <= s <= e <= len(part)` | T-TF2-3 |
| M35 | `_OWN_RULE`：「段內勾選的每個參數都有變化」改回「段內每個參數都有變化」 | T-TF2-7 |

`demo_data_ready` 本身（`all`／`any`、少一個檔名）沒有變異：T-TF2-4 只放「全沒有」與「全有」兩種情況。試用包是整個 `data/` 不存在，這兩種就是現場會遇到的；只缺其中一個檔的情況現場不會發生（NOT VERIFIED，不另測）。

---

## 6. 既有測試要改的期望值

1. **`tests/test_workspace_datasets.py::test_tw7b_candidate_prepare_messages_are_unchanged`**
   - 原：`assert training_problems(flat, minimum=30, **kw) == ["訓練參數沒有變異，請確認感測器或改選資料範圍。"]`
   - 新：
     ```python
    assert training_problems(flat, minimum=30, **kw) == [  # TF-2 (f)：寫出是哪個參數，其餘訊息與順序不變
        "訓練參數沒有變異：Y 在這段從頭到尾同一個值。請確認感測器或改選資料範圍；這種參數若本來就不會動"
        "（例如設定值、開關狀態），建模時不要選它（建模精靈第①關取消勾選）。"]
     ```
   - 原因（寫進 docstring 最後一句）：「TF-2 (f)：『沒有變異』改成寫出是哪個參數（真實資料常夾雜設定值、開關狀態）；其他訊息與檢查順序仍不得改。」本條其他斷言不動。
2. **`tests/test_data_workspace_ui_p011.py::test_save_message_lists_per_column_hits_runs_and_new_version`**
   - 原：`assert '新的資料版本' in zero and '沒有符合' in zero and '-9999' in zero`
   - 新：
     ```python
    # TF-2 (e)：第一次保存時並沒有「沒宣告的版本」，不再說「新的資料版本（和沒宣告的版本不同）」
    assert '新的資料版本' not in zero and '沒宣告的版本' not in zero
    assert '沒有符合' in zero and '沒有任何一筆被標為無效' in zero and '-9999' in zero
     ```
   - docstring 的「宣告了但 0 命中也是新版本，要講清楚」改成「宣告了但 0 命中時要講清楚沒有任何一筆被標為無效；第一次保存時沒有『沒宣告的版本』，不提（TF-2 (e)，取代 P0-11 審查 F-S8）」。測試名稱不改（Rule 3）。
3. **`tests/test_workspace_datasets.py::test_baseline_confirmation_is_cleared_when_the_selected_segment_changes`**（行為擴充，不是改錯）
   - 「清空」那組 tuple 最後加 `("feature-sel", "auto"), ("feature-sel", "auto_long")`；「不清」那組加 `("feature-sel", "range")`；最後的接線集合加 `"feature-sel"`：
     ```python
                          ("golden-range", "range"), ("auto-runs", "auto"), ("window", "auto"), ("window", "auto_long"),
                          ("feature-sel", "auto"), ("feature-sel", "auto_long")):  # TF-2 (f)：自動建議依勾選的參數
        assert fire(trigger, mode) == cleared, (trigger, mode)
    for trigger, mode in (("golden-range", "auto"), ("window", "range"), ("feature-sel", "range")):
        assert fire(trigger, mode) == (ui.no_update,) * 3, (trigger, mode)
    ...
    assert {"wiz-proc", "dataset", "golden-mode", "golden-range", "auto-runs", "window", "feature-sel"} <= wired
     ```
   - docstring 加一句：「TF-2 (f)：自動建議改依第①關勾選的參數，自動建議時改勾選也會改變建議段（清空）；自選區間時不會（不清）。」

全套測試若有別的既有測試因本批變紅：**不要改它**，停下回報。

---

## 7. 行為驗證（第二位檢查者在隔離環境實際操作；port **8330**）

撰寫時**沒有開瀏覽器**（NOT VERIFIED 於瀏覽器）；下面的「預期」是撰寫時在試作複本用同一份資料、同一組設定**直接呼叫畫面函式**得到的全文（§3.3～§3.8 的「畫面文字原文」）。看到不同就記下。

### 7.1 隔離、資料與啟動

1. 建 `<V>`（自己暫存區下的**絕對路徑**，例如 `C:\Users\<你>\AppData\Local\Temp\claude\…\tf2_verify`）。**不得**指向 repo `data/`、不得用相對路徑（今天有代理用相對路徑在 `D:\` 根目錄留下 `models`、`ws` 資料夾）、不得建 junction／symlink。
2. 產生模擬資料（`docs/handoff/tools/trial_sim/README.md`）：`mkdir <V>\sim`，在 repo 根目錄 `.venv\Scripts\python.exe docs\handoff\tools\trial_sim\gen_data.py <V>\sim`。
3. 在 `<V>` 存 `verify_tf2_files.py`（不進版本控制；只用 pandas、openpyxl，不 import `tests/`）：

```python
"""TF-2 行為驗證用的檔案（不進版本控制）。用法：python verify_tf2_files.py <V>
產生：sp.csv（L1_2026-09.csv 加一欄全程 50.0 的設定值 SP100）、stream.xlsx（前 2,000 列，openpyxl 串流寫法、沒有表格尺寸）。"""
import os
import sys

import pandas as pd
from openpyxl import Workbook

root = os.path.abspath(sys.argv[1])
fr = pd.read_csv(os.path.join(root, "sim", "L1_2026-09.csv"), encoding="utf-8-sig")
fr.assign(SP100=50.0).to_csv(os.path.join(root, "sp.csv"), index=False, encoding="utf-8-sig")
book = Workbook(write_only=True)
sheet = book.create_sheet("L1")
sheet.append(list(fr.columns))
for row in fr.head(2000).itertuples(index=False):
    sheet.append([None if pd.isna(v) else v for v in row])
book.save(os.path.join(root, "stream.xlsx"))
print("ok", os.listdir(root))
```

4. 在 `<V>` 存 `verify_tf2_server.py`（同 TF-1 規格 §7.1 第 3 步的寫法，port 參數化）：

```python
"""TF-2 行為驗證用的啟動腳本（不進版本控制）。用法：python verify_tf2_server.py <V> <port>
從 <V> 啟動（工作目錄沒有 data/tep＝試用包的情況）。"""
import os
import sys

root, port = os.path.abspath(sys.argv[1]), int(sys.argv[2])
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(root, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(root, "models")
os.makedirs(os.environ["HEALTH_INDEX_MODELS_DIR"], exist_ok=True)
import health_index  # noqa: E402
from frontend import demo_app as ui  # noqa: E402
from health_index.deploy import demo  # noqa: E402

assert os.path.abspath(ui._DATA_DIR).startswith(root) and os.path.abspath(ui._MODELS_DIR).startswith(root)
print("health_index:", health_index.__file__, "frontend:", ui.__file__, "pid:", os.getpid(),
      "cwd:", os.getcwd(), "demo_data_ready:", demo.demo_data_ready(), flush=True)
ui.app.run(debug=False, port=port)
```

5. **工作目錄設成 `<V>`**（不是 repo 根目錄：要模擬沒有示範資料），`PYTHONPATH` 用 repo 的**絕對路徑、Windows 寫法**（Git Bash 下 `PYTHONPATH="D:/奇美/PIMS資料分析/src;D:/奇美/PIMS資料分析"`；`/d/…` 會讓 Python 退回 venv 裡的 editable 安裝，TF-1 規格 §7.1 第 4 步記過）。背景執行 `"D:/奇美/PIMS資料分析/.venv/Scripts/python.exe" <V>/verify_tf2_server.py <V> 8330`，確認印出的 `health_index:`、`frontend:` 在 repo 裡、`demo_data_ready: False`，記下 pid（`netstat -ano | grep :8330` 核對）。結束時**只停這個 PID**。
6. 瀏覽器開 `http://127.0.0.1:8330/`。拉桿要設確切的值時，可在主控台用 `dash_clientside.set_props("golden-range", {value: [0, 5700]})`（TF-1 規格 §7.1 第 5 步記過 `set_props` 在 Dash 4.4.1 可用；拉桿這一個沒試過，NOT VERIFIED，做不到就手拉到讀數寫「列 [0:5700]」附近）。

### 7.2 操作路徑與預期

1. **資料管理 → ① 加入另一份資料**：上傳框下方小字「檔案超過 10 MB 時不會有任何反應：請切成較短期間或加大取樣間隔；.xlsx 約比 CSV 小三成。」
2. 上傳 `<V>\sim\L1_2026-09.csv`，照 `trial_sim/README.md` 的匯入設定（`utf-8-sig`、Asia/Taipei、60 秒、機台／產品／模式欄、Y 欄「化驗值」），**製程參數只勾 FIC101、TI205、PI310、LI402、FI503、TI606 六個**（與撰寫時探針相同），單位表的無效值代碼用預設值，資料版本名稱「L1 第1份」→ 保存。**預期**：「資料版本已保存」＋「已記錄你宣告的代碼 FI503：-99999、-9999、99999；FIC101：…；TI606：-99999、-9999、99999；這份資料裡沒有符合的數值，沒有任何一筆被標為無效。」，**沒有**「和沒宣告的版本不同」。
3. （選做）上傳 `<V>\stream.xlsx`，選工作表 L1 → 按「讀取欄位與預覽」：**預期**正常出預覽，**沒有**「解析失敗：'>' not supported…」。不用保存。
4. **監控設定 → 新增監控製程**：第①關「資料從哪裡來？」**預設選「資料管理裡的資料版本」**，**資料下拉一開始是空的、要人自己選**（G2 V8；看到自動選上某份資料就停下回報，§3.7(3)）；下拉選「L1 第1份…」；參數全選（6 個）。（選做）選了資料後關掉精靈、再按一次「新增監控製程」：下拉仍是空的。
5. 第②關（自動建議：穩定優先）：讀數全文同 §3.8 的第一段原文（含「期間：2026-09-01 00:00～05:59（台灣時間），列 [0:360]，產品 A」、黃框「自動建議的結果不可信」、「系統訊息（回報問題時可附上）：golden='auto'：無長度≥360 的段（變點過密，n=5760）→ 退回前 360 樣本為 golden（結果不可信）。」）。預覽圖橫軸標題「時間（台灣時間；停機沒有資料的期間不佔寬度）」、刻度是日期時間；滑鼠移到曲線上第一行是台灣時間、第二行「列 …」。按「重新自動挑選」後黃框仍在。
6. 勾兩個確認、填核對人與依據 → 第③關 60 → 第④關「建立模型」。**預期**：存成待啟用 v1；啟用區不能啟用，原因含「基準段後半 2 段中有 2 段持續告警…」，補救「基準段前後半不一致：請改選前後狀態一致的正常期間（對照操作紀錄），或選長一點、確定正常的期間。」（撰寫時用今天 `l1__v1` 的驗收紀錄重算原因，補救句是 T-TF2-2 鎖的字；整頁沒在瀏覽器看過）。
7. 回第②關改「進階：自選連續區間」設 [0, 5700]：讀數「已選連續區間 [0:5700]　約 5700 筆」下一行「期間：2026-09-01 00:00（台灣時間）～2026-09-04 22:59（台灣時間），列 [0:5700]，產品 A」。重新勾確認 → 第④關建 v2：只剩「偵測力未驗證」，可「啟用為現役（效能未驗證）」（照今天實測）。拉桿刻度仍是列號（不是本批的範圍）。
8. 產線頁「查看使用的模型與建立資訊」：v2 那一行含「｜golden [0, 2850]｜正常基準段 2026-09-01 00:00（台灣時間）～2026-09-04 22:59（台灣時間），列 [0:5700]，產品 A｜」。
9. 回資料管理匯入 `<V>\sp.csv`（同樣設定，**多勾 SP100**，SP100 的無效值代碼清空），名稱「SP 測試」→ 回監控設定，**在同一頁再按一次「新增監控製程」**：第①關資料來源預設「資料管理裡的資料版本」、**資料下拉是空的**（G2 V8，第二次新增產線也一樣；看到上一條線的「L1 第1份」被選上就停下回報）→ 選「SP 測試」、全選 7 個參數 → 第②關**先切回「自動建議：穩定優先」**（第 7 步改成了自選區間，新精靈不會重設選法）→ **預期**：「目前沒有自動建議的段（原因見下方）」＋「無法自動建議：沒有夠長的乾淨資料可以自動建議：…最早一段夠長的乾淨資料（台灣時間 2026-09-01 00:00～2026-09-04 23:59，列 [0:5760]）裡，SP100 從頭到尾同一個值；這種參數若本來就不會動（例如設定值、開關狀態），請在第①關取消勾選後再自動建議。」（§3.4 原文）；**不得**出現 L1 的「共 360 筆」、期間或黃框（`auto-runs` 依資料集區分，§3.8(2)）。回第①關取消勾選 SP100 → 第②關**預期**：出現自動建議（共 360 筆）與黃框（同第 5 步）；若先勾了第②關的確認，取消勾選後確認被清空。
10. 停伺服器（只停自己的 PID）；確認 `data/workspace/catalog.sqlite3` sha256 不變、`data/models` 不存在、`D:\` 根目錄沒有多出資料夾。
11. （選做）在 repo 根目錄另起一次（工作目錄＝repo，`demo_data_ready: True`）：第①關預設照舊是「示範資料」。

---

## 8. 文件

順序：§8.1 手冊 →（§8.2 指南，有條件）→ §8.3 devlog 與 devlog 索引 → §8.4 設計註記 → 重產文件索引 → 第 1 個 commit → §8.5 交接檔 → 第 2 個 commit（§8.6）。

### 8.1 操作手冊 `docs/operator_manual.html`（第 1 個 commit）

四處各加一句（只加這些，其他不動；新句子不含 `test_line_page_l1.py::_BANNED` 的字，也不含 `test_ui_residue_g2.py` 禁的舊說法）：

1. 「連續監控模型的五步手順」第 1 步「選資料源、命名製程並選參數」那一段最後加：「沒有示範資料時（例如試用包），資料來源預設是「資料管理裡的資料版本」。設定值、開關狀態這類一直不動的參數不要勾：自動建議會找不到段、建模會擋下，訊息會寫出是哪個參數。」
2. 同一處第 2 步「挑合格正常資料作基準」那一段最後加：「讀數下方寫出這一段的期間（台灣時間）、列號與產品，請拿操作日誌、品質月報對照；自動建議挑的是最早一段乾淨資料，不管是哪個產品。出現「自動建議的結果不可信」時，改用「進階：自選連續區間」，選一段確定正常、同一產品、連續的期間。拉桿仍以列號表示，和讀數的「列 [起:迄]」相同（含起、不含迄）。」
3. 「加入檔案，讀取預覽」那一段「選 CSV／XLSX（10 MB 內）」之後加：「超過 10 MB 時畫面不會有任何反應（上傳框下方有寫）：請切成較短期間或加大取樣間隔；同樣的資料存成 .xlsx 約比 CSV 小三成。」
4. 同一段（第 1 步）若有提到保存訊息「新的資料版本」：撰寫時手冊沒有這句（`grep 沒宣告` 無命中），不用改；實作時再 `grep` 一次確認。

### 8.2 試用指南 `docs/guides/restricted_network_trial.md`（給實作者的待辦；**有條件**）

指南跟著程式版本走（第 3 版 §3.4 檢查點 1 第 3 點）；整體改寫在檢查點 2 做一次。動工時先 `git status --short docs/guides/restricted_network_trial.md`：

- **有別人未 commit 的改動** → **不要改這個檔**。照下面「怎麼找」在當時的指南全文搜尋，把命中的每一處原樣寫進 devlog「已知限制／留給檢查點 2 指南更新」，並在 `progress_log.md` 那一列註明「指南待檢查點 2 同步（TF-2，共 N 處）」。
- **乾淨** → 在第 1 個 commit 一起改命中的每一處。

**怎麼找（不寫死行號；指南一直在改）**：全文搜尋「和沒宣告的版本不同」「10 MB」「沒有任何反應」「沒反應」「示範資料」「最前面幾」「不可信」「第幾列」「列號」「資料列索引」「not supported」「不管產品」「沒有變異」「完全沒變化」「一直不變」。命中的地方在講 TF-2 修的六件事就照下面更新；講別的批（卡值、TF-1、TF-3、TF-4）的不要動。

**撰寫時（`fe99dd3`）找到的處所**（括號是大約行號，只供參考）：

1. 「先看這裡」**建模與啟用**（約 L58）：「自動建議可能只挑幾小時、選段只看得到列號、某個參數完全沒變化時不說是哪一個」→ 這三件 TF-2 已修（下一版畫面會講），改成「建模畫面在自動建議不可信時會提醒、讀數寫出期間與產品、沒有變異會寫出參數名（下一版）」，其他半句不動。
2. 1.3 第 1 條（第一次保存）、第 3 條（10 MB）、第 4 條（示範資料）、第 5 條（自動建議只挑幾小時）、第 8 條（自動建議不管產品）：各條的「之後：…」改成「之後：已修正（TF-2）：{新畫面一句}」，「看到：…」開頭加「（TF-2 之前）」；「避開：…」保留（第 5 條的避開仍有用）。新畫面一句：第 1 條「改寫成「已記錄你宣告的…；這份資料裡沒有符合的數值，沒有任何一筆被標為無效。」」；第 3 條「上傳框下方固定寫明超過 10 MB 不會有反應與怎麼辦；超過時仍然沒有反應」；第 4 條「找不到示範資料時，預設選「資料管理裡的資料版本」」；第 5 條「出現黃框「自動建議的結果不可信」與系統訊息原文，並指路「進階：自選連續區間」；驗收擋下時補救多一句「或選長一點、確定正常的期間」；照預設的自動建議仍可能只挑幾小時、建出來的模型啟用不了」（第 5 條寫「已修正一部分（TF-2）」，不寫「已修正」）；第 8 條「讀數下方寫出期間與產品（挑段的方法不改）」。
3. 1.3 第 6 條（看不到日期）：「之後：」改成「之後：已修正一部分（TF-2）：讀數下方「期間：台灣時間 起～迄，列 [a:b]，產品 X」、預覽圖刻度改台灣時間；拉桿刻度仍是列號（TF-4）。」換算公式那段保留（拉桿仍要用）。
4. 1.3 第 7 條的「**時間中斷在預覽圖上看不出來**」小點：加一句「（TF-2 起）預覽圖刻度是時間，中斷處左右兩個刻度的時間會跳開；橫軸間距仍依筆數。」其餘不動（預設範圍跨換線仍是 TF-4）。
5. 4.1 第 8 條（參數怎麼選）：句尾加「選到某段完全沒動的參數時，自動建議與建模的訊息會寫出參數名（TF-2 起），取消勾選即可。」
6. 4.1 第 9 條（10 MB）：「超過 10 MB 時…畫面也完全沒有反應」那一點後加「（TF-2 起上傳框下方有固定說明）」。
7. 4.1 的「出現「解析失敗」，下面是一行英文 `'>' not supported…`」那一點（約 L739）：改成「TF-2 之前的版本會出現…；TF-2 起照常讀。」並保留另存的做法給舊版本。
8. 4.3 第 6 步「第一次保存時，常會寫「因為多了無效值宣告…」」（約 L790）：改成新句與「意思只是：預設帶的代碼在這份檔裡沒有出現」。
9. 第 5 章第①關的引言框（約 L829–830「第①關預設選的是「示範資料…」」）：改成「找不到示範資料時，第①關預設選「資料管理裡的資料版本」（TF-2 起）」，刪掉「預計下一版改成…」。
10. 第 5 章選段那幾點（約 L849「用目前的畫面建模時，請用「進階：自選連續區間」…自動建議可能只挑最前面幾小時」、L851「拉桿、讀數、預覽圖橫軸都是「第幾列」」）：前者加「畫面出現「自動建議的結果不可信」時就是這個情況」；後者改成「拉桿是「第幾列」（從 0 起算）；讀數下方寫出台灣時間的期間與產品，預覽圖刻度也是台灣時間（TF-2 起）」。
11. 第 8 章故障排除表「拖進檔案…沒出現「檔案已接收」…」那一列（約 L666）：原因欄加「（上傳框下方有說明）」。

各處若已被別人改成別的寫法：照它的寫法只更新「已修正（TF-2）」的狀態，不重寫整段；devlog 寫明。

### 8.3 devlog `docs/devlog/<實作當天>.md` 一節與 devlog 索引（第 1 個 commit）

當天的檔已存在 → 檔尾加一節 `# TF-2 第一次匯入與建模不撞牆（試用優先 A 第一段第 2 步）`；不存在 → 新建（第一行 `# <日期> — 第一次匯入與建模不撞牆（TF-2）`，空一行後寫「設計：docs/handoff/trial_first_plan.md §3.2；規格 docs/handoff/specs/TF-2.md。」）。小節「做了什麼／與規格不同之處／驗證／已知限制」：

- 做了什麼：(a)～(f) 各一句；自動建議改依第①關勾選的參數（只有自家資料）；模型紀錄多 `baseline_span`；偵測器、自動選段算法、驗收與啟用關卡不改。
- 測試：新增 7 條（各寫「既有測試沒有覆蓋這一點」）；改 3 條既有測試的期望值（理由）。
- 驗證：先紅 10 條、修正後全綠、受影響測試檔與通過數、全套通過數、mypy 淨新增 0、變異 M1–M35、兩位獨立驗證者結論、行為驗證（port 8330）看到的文字。示範資料：記下 `tep_tp`、`tep` 第②關有沒有出現「自動建議的結果不可信」與警告原文（§10-2）。
- 已知限制：**照預設的自動建議在 trial_sim 這類變點很密的資料上仍只挑最前面幾小時、建出來的模型啟用不了**（本批只讓畫面照實說、指路自選區間；退化時改建議整段的取捨交主代理／使用者，§10-11）；`warnings.catch_warnings` 不是執行緒安全的，多人同時操作時黃框偶爾可能閃（§10-12，NOT VERIFIED）；§1 不做表裡會影響試用者的（拉桿刻度、預設範圍跨換線、版本表 golden 欄、超過 10 MB 仍沒有反應、只有一份資料版本都沒有時的「改選示範資料」）；`golden` 欄是訓練用的前半（§10-3，交 a2）；指南是否已同步（§8.2）。
- **G5a 盤點**：本批新字串（§4 最後一句列的那些）；「系統訊息（回報問題時可附上）」後面是後端原文，含 `golden='auto'` 等研究用語（刻意照實顯示）；模型資訊一行同時有「golden [a, b]」（前半）與「正常基準段 …列 [a:b]」（整段），G5a 改「golden」字面時一併處理；`_OWN_RULE` 改的那一句；hover 與讀數寫「列」和 `uiflow_design_B.md` 第 23 條（「資料第幾筆」）的衝突（§8.4）。
- 使用者資料：sha256 不變、`data/models` 不存在。

**devlog 索引 `docs/devlog/README.md`**：照 `batch_protocol.md` §7。

### 8.4 設計註記（第 1 個 commit）

- `docs/handoff/designs/p0/step4_import.md` §5.3「只宣告、沒有命中」那一行範例後加：「→ TF-2（<第 1 個 commit 短雜湊>）起改成「已記錄你宣告的…；這份資料裡沒有符合的數值，沒有任何一筆被標為無效。」（第一次保存時沒有「沒宣告的版本」；取代審查 F-S8 的「0 命中也是新版本，要講清楚」）。」——短雜湊在第 2 個 commit 補（這一處放到第 2 個 commit 改也可以，devlog 寫明）。
- `docs/handoff/designs/p0/step3_acceptance_activation.md` 擋下原因表 `fpr_high_inside` 那一列的補救句後加：「→ TF-2（<第 1 個 commit 短雜湊>）起多一句「，或選長一點、確定正常的期間。」」。
- `docs/handoff/designs/p1/uiflow_design_B.md` 第 23 條（`_golden_fig` 軸與 hover 的「資料列索引、列」改「資料第幾筆」）那一列後加：「→ TF-2（<第 1 個 commit 短雜湊>）：預覽圖橫軸改成台灣時間刻度；hover 與讀數的列號仍寫「列」（和拉桿、讀數第一句 `[s:e]`、`baseline_span.rows` 同一套，卡值批等料第 2 步靠它）。本批擇「列」（Rule 7），本條待清理，字面交 G5a。」
- 後兩處的短雜湊同樣在第 2 個 commit 補（或整處放到第 2 個 commit 改，devlog 寫明）。

### 8.5 交接檔（第 2 個 commit）

下面的 `<短雜湊>`＝第 1 個 commit（7 碼），不得留佔位字串。這些檔有別的代理在改：動工時看狀態，已有 TF-2 的列就改那一列，沒有就照當時格式加；不要動別人的段落。

- `docs/handoff/README.md` §2.2：TF-2 那一列狀態改 `✅ <短雜湊>`（沒有 TF-2 列時照表頭補一列，`progress_log.md` 註明）。
- `docs/handoff/progress_log.md` 表格第一列之前加一列：`| <日期> | Codex（或 Claude） | TF-2 第一次匯入與建模不撞牆 | <短雜湊> | <全套 pytest 通過數> | 新增 7 條、改 3 條既有測試期望值；<獨立複審結論一句>；<指南已同步／待檢查點 2>；交 a2：版本表 golden 欄是訓練用的前半，等料第 2 步請改用 provenance.baseline_span.rows（specs/TF-2.md §10-3）；tep_tp／tep 第②關黃框：<有（原文）／無>（§10-2） |`。
- `docs/handoff/checkpoint.md`：改寫成「TF-2 完成（<短雜湊>），下一批 TF-3」。
- `docs/handoff/specs/README.md` 狀態表：TF-2 那一列「審查」欄最後加「；已實作 `<短雜湊>`」（審查後由主代理加的列）。
- §8.4 若延到這個 commit：補上短雜湊。

### 8.6 兩個 commit（前例 17a、TF-1）

**第 1 個 commit**（程式、測試、產品文件）：§0「預估改動檔案」的程式檔、`tests/test_tf2_first_import_and_build.py`、`tests/test_workspace_datasets.py`、`tests/test_data_workspace_ui_p011.py`、`docs/operator_manual.html`、（§8.2 乾淨時）`docs/guides/restricted_network_trial.md`、`docs/handoff/designs/p0/step4_import.md`、`designs/p0/step3_acceptance_activation.md`、`designs/p1/uiflow_design_B.md`（§8.4）、`docs/devlog/<日期>.md`、`docs/devlog/README.md`、`docs/index.html`（`.venv/Scripts/python.exe tools/build_docs_index.py`，再跑 `--check`）。
第一行：`fix(wizard): 自動建議不可信時照實說、選段寫出期間與產品、沒有示範資料時預設選自家資料、「沒有變異」寫出參數、匯入頁三處說法（TF-2）`
內文：依據（試用優先 A 第一段第 2 步、規格 specs/TF-2.md）；做了什麼 (a)～(f)；與規格不同之處（若有）；驗證（先紅 10 條、全套通過數、mypy 淨新增 0、變異 M1–M35、行為驗證 port 8330）；已知限制一兩句；最後一行照 `batch_protocol.md` §7（P3-9-2 未做時是「未 [verified]：專案型別關卡基線本身不是綠的」）。

**第 2 個 commit**（交接同步）：§8.5 的檔。第一行：`docs(handoff): 進度同步——TF-2 完成（<第 1 個 commit 短雜湊>），下一批 TF-3`。

不要 `--amend`；兩個 commit 都不推（使用者 2026-10-14：平常每批只存本機）。

---

## 9. 風險與禁止事項

- **不改**：偵測器數學（`src/health_index/detectors/`）、`adapters/`（含 `dataframe.py` 四則警告的字面——`_untrusted_message` 靠「結果不可信」比對）、`health.py`、`acceptance.py`、自動選段的算法（最早一段、變點、退回前 N）、驗收與啟用關卡（`activation_blockers` 只改一個補救字串）、`assets.py`、`monitor.py`、`ingest.py`、`interface.py`、`demo_app._build`（本批**不碰**，T-17a-6b 不受影響；若因故要改，每個 return 仍要 5 個值）、`demo_app._detail`（TF-1）。
- **讀數第一句一字不動**：「已建議訓練候選段（…）：N 段、共 N 筆（請對照紀錄確認）」「已選連續區間 [s:e]　約 N 筆」——T7-10 等測試鎖數字（「735」「3000」「900」「2,876」）。新資訊只能加在下一行。
- **警告不得提「長度優先」**（T7-10 WHY：流程紅隊 M3 不讓長度優先當補救）。
- **拉桿不改**（marks、值、tooltip 都仍是列號）：卡值批等料第 2 步與 TF-4 依它。
- `golden_arg_from_spec` 的 `features` 必須是明確的關鍵字參數；**示範資料分支不得用它**（示範資料的行為、`dataset_overview` 的建議段、TEP 測試都不變）。全選（`features=None`）時自家資料逐位不變。
- `auto-runs` 舊內容沒有 `name`／`features`／`untrusted` 鍵：一律 `.get`，不得 `[...]`。
- **建模方式預告的捷徑（`plan_spec` 那段、`features is None` 條件）不動**（§3.8(2)）。
- `auto_golden` 只改警告要不要轉發，**選出來的段一筆不動**；`_wiz_source` 只加 §3.7(3) 那兩行。
- `_period_line`、`_baseline_span`、`_golden_time_axis` 讀不到就不寫（不猜、不拋錯到畫面）；`selection_span` 的例外不能讓第②關整個壞掉。
- `provenance.baseline_span` 只在自家資料、讀得到時寫；不改 `golden_range` 的意義（仍是訓練列首尾，a2 與既有測試靠它）。
- 不要順手改第①關「資料管理裡還沒有資料版本：…或改選示範資料」、精靈建模結果的技術細節行、版本表、檢查報告圖的 UTC（TF-3 (c)）。
- 新測試只 import §5.1 列的工具；不得 import `test_` 開頭的名稱；不得在 pytest 以外 import `tests/`（§7 的腳本只用 production 模組）。
- 任何會 import `frontend.demo_app` 的腳本先設 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 到**自己暫存區下的絕對路徑**並 assert；伺服器用 port 8330、只停自己的 PID；不碰 `data/`。
- **後做的卡值批 R1.1.1.2-a（a2）要對齊本批**：版本表若要顯示正常基準段，用 `provenance.baseline_span`（不必重讀資料）；等料第 2 步的列號要用 `baseline_span.rows`，不是 golden 欄（§10-3）。

---

## 10. 不確定處

1. **用 TEP 的受影響測試**（NOT VERIFIED）：撰寫的複本沒有 `data/tep`（撰寫者不碰 `data/`），`test_workbench_ui.py`（含 T7-10）、`test_fit_plan.py`、`test_assets_demo.py`、`test_fwer_rule.py`、`test_demo.py`、`test_workspace_datasets.py` 的 TEP 情境等 31 條在**未改的複本上同樣失敗**，所以沒驗證到。依改法推斷應全綠（示範資料不走期間一行、預覽圖時間沒有時差不換刻度、`features` 只進自家資料分支），但要實作者在 repo 裡跑。紅了 → 停下回報，不改期望值。
2. **示範資料會不會也出現「自動建議的結果不可信」**（NOT VERIFIED）：(a) 對所有資料生效（§11 D2）。`tep_tp`／`tep` 的自動建議若觸發 `dataframe.py` 的退化警告（例如「未偵測到變點」），第②關會多一個黃框；T7-10 只鎖數字與「長度優先」，推斷仍綠。**做法（擇定，不必等人）**：照 D2 照實顯示、繼續做；在 devlog 與 `progress_log.md` 那一列記下 `tep_tp`、`tep` 第②關有沒有黃框與警告原文（可在 pytest 裡直接呼叫 `_golden_preview` 看，或行為驗證時在開發機上看）。**只有既有 TEP 測試變紅時才停下**，在 `progress_log.md` 記原因並問使用者；不改期望值、不改算法。
3. **版本表 golden 欄是訓練用的前半，不是選的整段**（VERIFIED，撰寫時讀程式＋今天的 `registry.json`：選 [0, 5700] 存成 `golden_range=[0, 2850]`；`l1__v1` 選 360 筆存成 [0, 180]）。`GAP-R1.1.1.2_stuck_spike.md` 等料說明第 2 步寫「同一列的「golden」欄寫著原版本用的列號範圍…選「進階：自選連續區間」設成這個範圍」——照做會只用一半的期間建模（自家資料一律前後各半），和原版本不同。`trial_first_plan.md` §6 第 7 點「拉到讀數的列號和版本表 golden 欄相同」同樣不成立。**本批不改**（a2 的範圍），只存下 `baseline_span.rows`（選的整段，與讀數、拉桿同一套）讓 a2 有正確的數字可用；回報主代理轉給 a2 施工圖（§8.5 progress_log 一句）。
4. **型別比對淨新增 0**（NOT VERIFIED：沒跑 mypy）。新函式都有型別說明；`_auto_golden` 的 `caught` 先宣告 `list`（試作時寫成 `caught = []`，mypy 可能嫌和 `catch_warnings` 的回傳型別不同；規格已改成 `caught: list = []`）。有新增錯誤照 `batch_protocol.md` §4 修到 0。
5. **`dcc.Upload` 超過 `max_size` 是否真的完全沒事件**（NOT VERIFIED：沒在瀏覽器試）：指南 4.1 第 9 條與今天的走查都寫「完全沒有反應」；本批只加固定說明，不依賴它。
6. **「.xlsx 約比 CSV 小三成」**（NOT VERIFIED on 真實 PI 資料）：依據是第二輪紅隊的探針（43,200×63：12.0 MiB vs 約 17.6 MiB）。檢查點 1 量「放得進 10 MB 的最大列數」時對照；差很多時改字（連同 T-TF2-5）。
7. **畫面上沒走過**（NOT VERIFIED 於瀏覽器）：§7 的預期是函式直接呼叫的全文；拉桿用 `set_props` 設值沒試過。黃框（`wb.notice(..., "warning")`）的樣式沿用既有元件。
8. **`_flat_hint` 只看最早一段夠長的乾淨資料**：真實資料若每一段都有不同的參數不動（例如換產品後換一組設定值），訊息只點名最早那一段的；取消勾選後若下一次又找不到，訊息會點名下一批（每次都講實話，只是可能要來回幾次）。真實資料多常見 NOT VERIFIED，檢查點 1 的髒資料（一欄常數設定值、一欄只在最早那段不動的參數）會碰到，記下次數。
9. **`demo_data_ready` 只看三個檔在不在**：檔案在但損壞時仍回 True（第①關照舊預設示範資料、選了會讀不到）。試用包是整個 `data/` 不存在，不會遇到；不另處理。
10. **`selection_span` 的成本**：每次拉拉桿多讀一次快取（`_resolve`：查 SQLite 目錄＋快取命中；2026-10-09 實測快取命中約 0.03 秒）。第②關原本每次就要跑建模方式預告（`fit_plan_preview`，貴得多），推斷不影響手感（NOT VERIFIED on 10 萬列）。
11. **（給主代理）預設自動建議仍建不出可啟用的模型**：審查在未改的複本重現（trial_sim `L1_2026-09.csv`、6 個參數、每段 60 筆）：兩種自動建議都是 `[[0, 360]]`、都退化；畫面原本只寫「共 360 筆」，警告只印到伺服器紀錄。便宜的替代做法：`auto_golden` 遇到退化（最後採用的是退回的前 N 筆）時，比照既有「子段沒變化就改建議整段」改建議**最早一段整段乾淨資料**（今天手選的 [0:5700] 就是這種段，啟用得了）。這屬改自動選段的算法，第 3 版 §3.2 寫明本批不改，所以**本批不做**；Rule 7：交主代理擇一說明或交使用者裁決（若採用，另開小批，T-TF2-1 退化情境的期望值要跟著改）。
12. **`warnings.catch_warnings` 不是執行緒安全的**（NOT VERIFIED）：Dash 多執行緒時，`_fwer_try`、`_golden_preview`、`_auto_golden` 與 §3.4(3) 同時跑，可能互相收走對方的警告，黃框偶爾會閃（該出現的沒出現，或反之）。既有寫法（「沒有可延長」早就這樣收），本批多兩處；列為已知限制，不在本批改。
13. **`_wiz_source` 分兩次觸發**（NOT VERIFIED）：§3.7(3) 只處理同一次觸發；依 dash_renderer 合併同一 callback 的 changedPropIds（`mergeWith(Math.max)`）推斷不會分兩次。§7.2 第 4、9 步在瀏覽器檢查；看到自動選上就停下回報。

---

## 11. 撰寫者的選擇（已審；D17～D20 是審查後修訂加的）

| # | 選擇 | 理由 | 在哪 |
|---|---|---|---|
| D1 | (a) 警告的字：白話標題＋說明＋**後端原文**（小字「系統訊息（回報問題時可附上）」） | 「照實顯示」；指南第 8 章要試用者回報訊息原文；原文含研究用語，所以另寫白話說明在前、原文放小字，交 G5a | §3.5(3)、§3.8 |
| D2 | (a) 對所有資料生效（不限自家資料）；比對字串「結果不可信」 | 後端認定不可信就照實講（Rule 12）；沿用既有「沒有可延長」的比對寫法（Rule 11）；示範資料是否觸發 NOT VERIFIED（§10-2） | §3.8 |
| D3 | **版本表 golden 欄不改**；改存 `provenance.baseline_span`，產線頁「模型資訊」寫期間 | 第 3 版 §6 第 7 點、§12 第 6 條：版本表 golden 欄由 a2 定；a2 要在同一張表加兩欄、改等料第 2 步，先動會讓它過期。存下來讓 a2 不必重讀資料；而且 golden 欄是前半（§10-3），存選的整段才對得上讀數與拉桿 | §1、§3.5、§4 |
| D4 | (c) 讀數第一句不動、下一行加「期間：…，列 [a:b]，產品 X」；列號用拉桿的半開區間（含起、不含迄），寫成和讀數第一句「已選連續區間 [s:e]」同一種寫法；時間的迄是最後一筆 | 既有測試鎖第一句的數字；列號要和拉桿、`baseline_span.rows` 一致（等料步驟要能照設）；時間寫最後一筆才是現場看得到的時間。**與提案不同**：第 3 版建議用「～」連接列號，審查指出「～」會被讀成含迄、同一行又和含迄的時間混用，改成 `[a:b]` | §3.5(3)、§3.8 |
| D5 | (c) 預覽圖**座標不改**、只換刻度文字與滑鼠提示；只在時間有時差時換（示範資料照舊） | 綠框、色帶、拉桿都是列號；改座標要換算每個區間、停機期間會變空白而和拉桿對不上；示範資料是合成日期、沒有時差（不猜） | §3.8(1) |
| D6 | (e) 0 命中保存訊息拿掉「這是一個新的資料版本（和沒宣告的版本不同）」，改「沒有任何一筆被標為無效」（與 P0-11 審查 F-S8 衝突，擇本批） | 第一次保存時那個版本不存在，句子是錯的；「同一份檔先不宣告、再宣告」才成立，現場幾乎碰不到；加判斷要掃整個目錄、要改兩個呼叫端（Rule 2）。F-S8 標待清理（§8.4） | §3.3(2) |
| D7 | (e) 沒有尺寸資訊的 .xlsx **照常讀**（不改成「請用 Excel 另存」） | 資料本身沒問題，多一步另存沒必要；上限仍由讀完後的檢查把關（已測）；自動監控收 .xlsx 也一起好 | §3.3(1) |
| D8 | (f) **自動建議改依第①關勾選的參數**（自家資料；預覽、按鈕、建模、試算、預告同一套） | 只寫參數名、卻叫人「取消勾選」而取消後照樣找不到段，是死路（§2.6，撰寫時實測）；`auto_golden` 本來就有 `features` 參數，只是沒人傳；全選時逐位不變 | §3.6、§3.8 |
| D9 | (f) `training_problems` 的句子寫「建模時不要選它（建模精靈第①關取消勾選）」而不是「請取消勾選」 | 這句也出現在資料管理「建立候選」，那裡的參數是原模型的、不能取消 | §3.4(1) |
| D10 | (f) 自動建議的錯誤只點名**最早一段夠長的乾淨資料**裡不動的參數，附那一段的台灣時間與列號 | 自動建議挑最早符合的一段；取消這幾個後那一段一定符合（需要的長度只會變短）；不做「最少要取消哪幾個」的搜尋（Rule 2） | §3.4(2) |
| D11 | (f) 改勾選時：自動建議清人工確認、自選區間不清 | P1-M4 收尾 (7) 的規則：確認的是「這一段」；自選區間改勾選段不變 | §3.8(5)、§6-3 |
| D12 | (d) 用檔案在不在判斷「找不到示範資料」，路徑與檔名取自 `tep` 模組；只改預設、不藏選項 | 與讀檔同一個來源，不另寫一份；不讀內容（Rule 6）；選項照留，有示範資料的開發機行為不變 | §3.7 |
| D13 | (b) 只加在 `fpr_high_inside` | `fpr_unmeasured` 本來就叫人選更長；混到偏移或其他產品時選長沒用 | §3.2 |
| D14 | 上傳框說明照第 3 版建議字句，數字取自 `MAX_BYTES` | 不另寫一份上限 | §3.3(3) |
| D15 | 不拆批（第 3 版 §12 第 11 條已擇定）；兩個 commit（程式＋產品文件、交接同步） | 前例 17a、TF-1 | §8.6 |
| D16 | 測試：新寫 7 條；保存訊息、`training_problems` 訊息、人工確認清除三件**改既有測試**，不另寫 | `specs/README.md` 規則 6（不寫重複） | §5.1、§6 |
| D17 | (a) `auto_golden` 最後採用整段乾淨資料時不轉發退化警告（審查 must；擇「改」，不採「不處理、列已知限制」） | 整段已符合基準段規則；照轉會讓讀數（整段）與黃框（只能先給前 N 筆）自相矛盾、把人推離好的建議。只決定警告要不要轉發，選段不變（不違反「不改算法」） | §3.4(3) |
| D18 | `auto-runs` 依資料集區分（存 `name`、`same` 比對；示範資料也比）；舊 store 沒有 `name` 當作不同 | 既有 bug，但本批讓它多帶出黃框與期間（B 的畫面顯示 A 的段）；本批本來就要改 `same` 那一行，修它最便宜（不採「重新整理頁面＋列已知限制」） | §3.8(2)(4) |
| D19 | `_wiz_source` 看「觸發者裡有沒有 wiz-proc」決定照 G2 V8 清空（兩行），並在 §7.2 瀏覽器檢查 | 本批改預設造成兩個輸入同一次觸發；不靠 Dash 的觸發順序。兩位審查一位給「改程式」、一位給「行為驗證」，兩者不衝突，都做 | §3.7(3)、§7.2 |
| D20 | `_OWN_RULE` 改「段內勾選的每個參數都有變化」；`auto_golden`、`training_problems` 的 docstring 各加一句；`_golden_preview` 捷徑註解、`workspace_datasets` 模組 docstring 不改 | 使用者看得到的說明不能變得不實；捷徑註解在 TF-2 之後仍正確；模組 docstring 的「每個參數」指參與的參數，仍成立（Rule 3） | §3.4、§3.8(6) |

---

## 12. 審查處理表（2026-10-14，2 位獨立審查；修訂者逐條對程式查證）

| # | 嚴重度 | 審查意見 | 查證 | 處理 | 改在哪 |
|---|---|---|---|---|---|
| 1 | must | (a) 黃框誤喊：`auto_golden` 已改建議整段、或「未偵測到變點」回整段時，黃框仍說「只能先給上面這一段」，讀數卻是整段 | 屬實（讀 `workspace_datasets.py:574-580`、`dataframe.py:95-104`；審查探針把 TI606 第 0～399 列設成定值重現） | **採用**：最後採用整段時不轉發（選段不變）；T-TF2-1 加兩個反向情境（沒有變點；PRES 前 120 筆定值）；M31 | §2.2、§3.4(3)、§5、D17 |
| 2 | must | `auto-runs` 不記資料集：換資料後沿用上一份的段、黃框、期間；`golden-mode` 新精靈不重設，§7.2 第 9 步重現不出來 | 屬實（`same` 只比 mode／window；`_auto_golden` 是唯一寫入者；`golden-mode` 只被 `_golden_modes`、`_auto_golden` 改） | **採用**：`_auto_golden` 存 `name`、`same` 比對（示範資料也比；舊 store 當作不同）；T-TF2-1 加「上一份存的帶到下一份不沿用」；§7.2 第 9 步明寫切回自動建議；M32 | §2.2、§3.8(2)(4)、§4、§7.2、D18 |
| 3 | must | 自動建議的「期間／產品」一行沒有測試（只拿掉自動建議那一支，7 條照綠） | 屬實（審查變異實測） | **採用**：T-TF2-1 斷言「，列 [0:120]，產品 A」、T-TF2-7 斷言「，列 [61:200]，產品 A」；M28 | §5.3、§5.4 |
| 4 | should | (a)(c) 自動建議快取沒以資料集為鍵 | 同 2 | 併入 2（擇 (i) 修，不採「重新整理頁面＋列已知限制」） | — |
| 5 | should | §3.6 第 2、3 步（`fwer_preview`／`fit_plan_preview` 傳 features）沒有測試或變異 | 屬實。**審查建議的斷言照抄會失敗**：每小時一筆的新線在第①關停機門檻沒填時，`_fit_plan_hint` 先回門檻衝突說明、不呼叫 `fit_plan_preview`（`demo_app.py:1586-1589`），斷言「建模方式：前後各半」會紅、M30 也抓不到；直接呼叫 `demo.fwer_preview(...)` 用的是全系統預設停機門檻，和畫面不同 | **採用（改寫）**：`sub` 那次傳停機門檻 240（與 `_build` 同值），斷言「建模方式：前後各半」且沒有「無法預告」；試算改呼叫 `_fwer_try`（比照 `test_line_stop_gap.py` 換 `ctx`，門檻 240），斷言有「試算結果」、沒有「試算無法完成」；M29、M30 | §5.3、§5.4 |
| 6 | should | 同 5（另一位） | 同 5 | 併入 5；順帶 `selection_span` 空範圍、超出範圍回 None（T-TF2-3，M34） | §5.3、§5.4 |
| 7 | should | (d) 改預設後 `_wiz_source` 同時被兩個輸入觸發，G2 V8 改靠觸發順序 | 屬實（`ctx.triggered_id` 只回第一個；分支順序如審查所述）；Dash 實際排的順序 NOT VERIFIED | **採用兩種做法**：`_wiz_source` 看 `wb.triggered_props()` 有沒有 wiz-proc（兩行）＋T-TF2-4 斷言＋M33；瀏覽器檢查見 8 | §2.5、§3.7(3)、§10-13、D19 |
| 8 | should | (d) 與 G2 V8 的交互沒有行為驗證 | 屬實（§7.2 第 4 步沒檢查下拉是空的） | **採用**：第 4 步（第一次；選做：關掉再進）、第 9 步（同一頁第二次）都檢查下拉是空的，自動選上就停下回報 | §7.2 |
| 9 | should | §10-2：示範資料出現黃框時 Codex 該怎麼做沒寫清楚 | 屬實 | **採用**：照 D2 顯示、繼續做；devlog 與 progress_log 記 `tep_tp`／`tep` 有沒有黃框與原文；只有既有 TEP 測試變紅才停下問使用者 | §8.3、§8.5、§10-2 |
| 10 | should | §1「照畫面預設操作不再撞牆」說過頭 | 屬實（審查在未改的複本重現：兩種自動建議都是 [[0, 360]]） | **採用**：§1 改寫、明寫預設仍建不出可啟用的模型；替代做法（退化時改建議整段）列 §10-11 交主代理／使用者，本批不做；devlog 已知限制、指南第 5 條寫「已修正一部分」 | §1、§8.2、§8.3、§10-11 |
| 11 | minor | 改完會變得不實的畫面字句與 docstring | 屬實 | **採用**：`_OWN_RULE` 改「段內勾選的每個參數都有變化」（新字串、G5a；T-TF2-7 斷言、M35）；`auto_golden`、`training_problems` docstring 各加一句；`golden_arg_from_spec` 已在 §3.6 加；`_golden_preview` 捷徑註解不改（TF-2 之後仍正確） | §3.4、§3.8(6)、§4、D20 |
| 12 | minor | 預告捷徑可能被順手擴大 | 屬實 | **採用**：§3.8(2)、§9 寫明 `plan_spec` 那段不動 | §3.8(2)、§9 |
| 13 | minor | (a) 退化後改建議整段時，黃框和綠框對不上 | 屬實（同 1） | **採用 (i)**：與 1 同一改法（不採「列已知限制」） | §3.4(3) |
| 14 | minor | 列號含起不含迄，和同一行含迄的時間混用 | 屬實 | **採用**：改成和讀數第一句、拉桿同寫法的「列 [a:b]」（與第 3 版提案的「～」寫法不同，D4）；`_flat_hint`、`baseline_period_text`、測試、§7、手冊、指南的字面跟著改 | §1、§3.4、§3.5、§3.8、§5、§7、§8、D4 |
| 15 | minor | 受影響測試漏 `test_line_page_l1.py`；`step3_acceptance_activation.md`、`uiflow_design_B.md` 第 23 條的衝突沒標；`training_problems` docstring | 屬實（`git grep` 兩處；`test_line_page_l1.py` 第 535–560 行掃畫面字串與手冊） | **採用**：§3.9 加 `test_line_page_l1.py`（另補 `test_api_sources_ui.py`、`test_auto_golden.py`）；§8.4 加兩處註記（uiflow 第 23 條：本批擇「列」，Rule 7，交 G5a）；docstring 同 11 | §2.8、§3.9、§8.4、§8.6 |
| 16 | minor | 其他：(1) T-TF2-7 重複斷言原句；(2) `catch_warnings` 不是執行緒安全的；(3) `trial_first_plan.md` §6 寫「TF-2（`_build` 的新出口）」；(4) TF-1 已 commit | (1)(2)(4) 屬實；(3) 屬實（工作樹第 562 行），但不是本檔 | (1) 拿掉 `"每個參數都有變化" in msg`；(2) §10-12、devlog 已知限制；(3) **不在本檔改**，轉主代理更正排程（本批不改 `_build`）；(4) §0、§3.0 寫 `884e788` | §5.3、§10-12、§0、§3.0 |
| 17 | minor | 引用核對：§0「第 2700 行附近」不準 | 屬實（`git show 884e788`：`_detail` 約第 2756～2770 行，+6／−2）；審查的其餘核對都相符 | **採用** | §0 |

**我漏的／審錯的（對帳）**：撰寫時漏了 1、2、3、5、7、10（兩件 must 同一類：只測了「有警告就有黃框」，沒測「最後採用的結果和警告是否一致」「存下的結果是哪一份資料的」）；審查對 5 給的斷言照抄會失敗（停機門檻衝突時不預告），已改寫並實跑。

**修訂後的驗證**（在審查者的試作複本副本上套 §3.4(3)、§3.7(3)、§3.8 的修訂，只改暫存區）：§5.3 的 7 條 passed；M28–M35 全被抓到；受影響的 7 個測試檔 145 passed，另 3 條失敗與未改的複本相同（缺 `data/ccpp`、`data/tep`、`docs/`）。新的 7 條在未改的複本上全紅、紅在 §3.1 寫的那一句。沒有重跑：§6 的 3 條、其餘受影響測試檔、全套、mypy（NOT VERIFIED，實作者照 §3.1、§3.9 跑）。修訂本身沒有再經獨立審查，要不要再審由主代理決定。
