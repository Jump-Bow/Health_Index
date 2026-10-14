# TF-1 下鑽說法照實：實作規格

> **已審（2 位獨立審查＋修訂，處理 22 點）**：16 點審查意見＋6 點提案修正者意見，逐條處理見文末 §12 審查處理表。修訂重點：**拿掉觸發段的 picked 寫法**（T-I2 一字不動，照提案「已觸發時段的說法不動」）；沒觸發那一句改以「製程參數」為主詞（化驗值已觸發的段不自相矛盾）；T-TF1-2 加正常平均＝0；試用指南改用文字搜尋定位；動工前先看交接 README §0.2 暫行規則。修訂後在暫存複本重跑：先紅 2 條、修正後 23 條全綠、13 個受影響檔全綠、變異 M1–M15 全被抓到（§3.1、§3.5、§5.4）。
>
> 照這份做就好，不必自己重新決定做法。本批**沒有設計檔**（試用優先排程新增的批），本規格就是設計；與 `trial_first_plan.md` 的建議字句不同處都標了「與提案不同」與原因。
> 照做不下去（程式已變、規格有誤、NOT VERIFIED 的前提不成立）：**停下**，在 `docs/handoff/progress_log.md` 記原因並問使用者。

## 0. 依據

| 項目 | 內容 |
|---|---|
| 依據 commit | `afe76b5`＋17a（撰寫開始時在工作樹，撰寫期間已 commit 為 `08e58da`）。修訂時 HEAD 是 `63e27e0`（只改文件：`git diff --stat 08e58da 63e27e0 -- src frontend tests` 為空），程式與 `08e58da` 相同。本規格要改的三個程式檔（`frontend/demo_app.py`、`frontend/workbench.py`、`src/health_index/deploy/episodes.py`）與新測試沿用工具的 `tests/test_line_page_l3.py` 已逐檔核對。下文「檔案:行」以 `08e58da` 為準，行號會變，**一律以函式名定位**。 |
| 動工時機 | 試用優先 A 第一段的第 1 步（`trial_first_plan.md` §3.2 第 1 列）：TF-1 → TF-2 → TF-3 → 檢查點 1。17a 已 commit（`08e58da`）。**先做 §3.0 第 0 步**（交接 README §0.2 的暫行規則），再做相容核對。 |
| 設計來源 | `docs/handoff/trial_first_plan.md` §3.2 第 1 列、§6 第 7 點、§10 TF-1 列；`docs/handoff/designs/p1/uiflow_G4b_design.md` §0-5、§3.6（沒觸發的判定內文）、§8-8 (b)（產線頁點到沒觸發的段）、§12 T-M1；`docs/handoff/post_p2_plan.md`「P1 留下、尚未排批的小問題」裡兩項：UI-L3 收尾「約 10 億」、13a 設計時發現 (1)「產線頁點沒觸發的時段」。 |
| 使用者裁決 | 2026-10-14：(1) 試用優先 A，化驗值（Y）側照 P2；(2) 第一段照提案（TF-1 第一個）；(6) 每批跑一次全套、每批 commit（只存本機、不推）；(7) TF-1～TF-3 先寫小施工圖並經 2 位審查。本批沒有專屬的使用者選擇題。 |
| 相依批次 | 已完成：L3（`171156b`，主因卡、偏多少、參數趨勢）、13a UI-G4b（檢查報告沒觸發時的做法；本批只比照做法，不呼叫它的函式）、17a（`08e58da`，只改 `_build`，與本批不重疊）。**排在後面、會碰到本批的**：R1.1.1.2-a 卡值檢查（改 `demo.window_detail` 與產線頁下鑽，後做的對齊先做的，§9）；UI-G5a 用語盤點（本批新字串要列入，§8.3）；UI-W（觸發段趨勢圖的「最嚴重的一段」，G4b §8-8 (a)，本批不做，§1）。TF-2、TF-3 不碰本批的函式。 |
| 待使用者裁決 | 無。 |
| 預估改動檔案 | 程式：`src/health_index/deploy/episodes.py`（新常數與 `near_constant`、`direction_text` 一個分支）、`frontend/workbench.py`（新常數 `WINDOW_NOT_TRIGGERED`、`direction_detail` 一處）、`frontend/demo_app.py`（只改 `_detail` 一般檢視）。測試：新檔 `tests/test_tf1_drilldown_wording.py`（2 條）；**既有測試一條都不改**（§6）。文件：`docs/operator_manual.html`（兩句）、`docs/guides/restricted_network_trial.md`（有條件，§8.2）、`docs/devlog/<日期>.md`、`docs/devlog/README.md`、`docs/index.html`（工具重產）。交接：§8.5。**不動**：`src/health_index/detectors/`（含 mspc 的 1e-9 下限）、`health.py`、`demo.py`、`monitor.py`、`events.py`、`fleet.py`、`frontend/data_workspace.py`、`acceptance.py`、`demo_app._evidence_trend`、`tests/test_line_page_l3.py`。 |

---

## 1. 目標與不做的事

**白話目標**：「點一段看是哪個參數偏了」是主要功能的最後一步（試用清單 C09、C10）。現在有兩個說法會讓試用者在真實資料上被誤導：

1. **點到沒觸發（綠色）的段，畫面寫得像有問題**。產線頁一般檢視照樣寫「優先核對的製程參數：x02」、偏高偏低一句（主因本身沒偏時是「…異常在於它和其他參數的關係改變」），再畫一張標「最嚴重的一段」「x02 在異常前後的數值」的趨勢圖。改成比照 13a 檢查報告：**製程參數沒觸發時只寫判定與一句「這一段的製程參數沒有觸發，不列參數排行…」，不列主因、不畫主因趨勢**。**點觸發的段，說法一字不動**（`trial_first_plan.md` §3.2 TF-1 列「已觸發時段的說法不動」；觸發段趨勢圖的「最嚴重的一段」見下表）。
2. **正常期間完全不動的參數，之後一動就寫「約高於正常 300000000.0 個波動」**（試用指南寫「約 10 億」）。偵測器為了不除以 0 在正常波動上加了 1e-9，正常期間不動時這個數字只剩下限，換算出來的「幾個正常波動」沒有意義。改寫成「**正常期間幾乎不變動，無法換算成幾個正常波動**」，偏高偏低、這段平均、正常約多少照寫。**z 與偵測都不改**（Rule 5），只改說法。

**本批不做（留給誰）**：

| 項目 | 原因／去向 |
|---|---|
| 工程師視圖（`role-sel`＝「工程師指標」）點沒觸發的段時，照舊列「RBC 肇因排行 (top5)」 | 那一頁明寫是工程師看的完整數字，沒有上述四種字樣；「肇因」這個用詞交 UI-G5a 盤點。 |
| 沒觸發時判讀提示「X 未觸發；品質尚無法判斷」「補足有效品質量測後重新判讀；先追蹤製程趨勢。」、品質證據「請核對原事件與檢驗紀錄」 | 化驗值這一側的用語；`trial_first_plan.md` §11 第 9、26 條已定「研究用語交 G5a 盤點、指南說明」。本批不改（Rule 3）。 |
| 正常期間「幾乎」不動、但不是完全不動的參數（例如兩位小數的值在正常基準段前半只跳過一次） | 它的正常波動是真的算出來的（很小但不是下限），z 照實換算（可能是幾千），本批照舊顯示。真實資料多常見沒驗證（NOT VERIFIED，§10-4）；檢查點 1 走查的髒資料（兩位小數量化）會看到，要改時另開題問使用者。 |
| L3 之前開立、沒有保存正常波動（`normal_sd`）的舊待辦 | 不知道正常波動是不是下限，照舊顯示存的那一句（不猜，Rule 12）。 |
| 參數趨勢圖的正常範圍帶在這種參數上寬度幾乎是 0 | 圖例「正常時大多數資料的範圍」本身是對的（正常時就是那個值），不改 `fleet.py`。 |
| `demo.window_detail` 欄名衝突（`uiflow_G4b_design.md` §8-15；post_p2_plan 13a 設計時發現 (2)） | 不在 `trial_first_plan.md` TF-1 的範圍；原樣留在 post_p2_plan，交 UI-W。 |
| 沒觸發的段仍然呼叫 `demo.window_detail`（13a 檢查報告是「不讀資料、不載模型」） | 產線頁「已觸發／未觸發」本來就是 `window_detail` 算出來的；成本與現在相同（Rule 6 不變差）。只改呈現（§2.1、與提案不同 D1）。 |
| **點觸發的段**時，趨勢圖仍標「最嚴重的一段」「{name} 在異常前後的數值」、說明仍寫「顯示最嚴重那一段的前後各 10 段」（點的不一定是最嚴重那一段，`uiflow_G4b_design.md` §8-8 (a)） | 第一版規格要改用 13a 的 picked 寫法，修訂時**拿掉**（與第一版不同，§11 D4）：(1) `trial_first_plan.md` §3.2 TF-1 列寫「已觸發時段的說法不動」，使用者裁決 (2) 是「照提案」；(2) 提案 §6 第 7 點只准 T-I2 把點段下鑽那一支的圖註常數換成 picked 版本、另外兩支不動，提案修正者並註明「做不到這個限制就拿掉 picked」——審查者在這個限制內實測，「說明句仍寫最嚴重那一段」的變異**沒有測試抓得到**（Rule 9：產線頁會出現圖標「選的這個時段」、說明卻寫「最嚴重那一段」而測試全綠）；要抓到就得在 T-I2 多鎖一句，超出限制；(3) Rule 2、3：T-I2 是「本系統存在的理由」的守門測試，本批不碰它。去向：照 G4b §8-8 原本的安排交 **UI-W**（G4b 已備好 `picked` 參數，改的時候連同 T-I2 一起改、並補「說明句」的斷言）。這個說法不會把健康講成有問題（點的段確實有觸發），只是「最嚴重」不精確。 |
| **化驗值已觸發、製程參數沒觸發**的段：一般檢視不列製程參數排行，也不做 Y→X 歸因 | 使用者裁決 (1)：試用只做製程參數（X）偏移，化驗值（Y）側照 P2（G2「Y 漂移→X 歸因」屬 P2）。這種段卡上方是「品質量測需要確認」、品質證據寫「殘差已觸發品質旗標」，時間線上是綠點（點的顏色只看 X）；所以本批的句子以「製程參數」為主詞（§3.3），與同一張卡的「製程參數：未觸發」一致，不說整段沒觸發（修訂時探針實測全文，§3.3）。真實資料多常遇到 NOT VERIFIED（審查者實測：synthetic 每段只有 3 筆 Y，25 段的 `y_flagged` 全是 None；TEP 沒跑）。 |
| 待辦證據面板、產線頁告警列「看這個參數的趨勢」 | 畫的是這件待辦**最嚴重**的那一段，「最嚴重的一段」「在異常前後」本來就對，照舊。 |
| 資料管理檢查報告（13a） | 沒觸發的時段已是新做法；觸發時的主因卡經 `wb.instrument_card` → `direction_detail` 自動得到第 2 項的新說法，不改 `frontend/data_workspace.py`。 |
| 正常期間不動的參數可能其實是儀表卡住 | 本批只改說法；卡值的判斷屬 R1.1.1.2-a。 |
| 建模時選了正常期間不動的參數，之後只要它一動就幾乎一定告警 | 偵測行為（SPE 很大）是對的，不改；指南 4.1 第 8 條「不要選一直不變的參數」照留。 |
| 試用指南 | 另一位代理正在改；本批依 §8.2 的條件決定改或留給檢查點 1。 |

---

## 2. 現況（`08e58da`）

### 2.1 產線頁點段下鑽（X1）

位置：`frontend/demo_app.py:2688` `_detail(click, role, bundle, name, window, pts=None, run=_UNCHECKED)`（callback：Output `window-detail.children`；Input `timeline.clickData`、`role-sel.value`；State `bundle-store.data`、`dataset.value`、`window.value`、`tl-store.data`、`run-key.data`；`prevent_initial_call=True`、`running=wb.busy_controls("window")`）。本批**不改** callback 註冊。

- `:2720`／`:2724` `d = demo.window_detail(...)`；`d["alarm"]`＝這一段重算的 `score.raw_alarm`（`demo.py:956`）；`d["direction"]`＝排行第一的參數的 `episodes.direction_of(...)`，**不管有沒有觸發都會算**（`demo.py:952–954`）。
- `:2750` `top_var`＝排行第一；`:2751` `label, tone, sop = wb.window_guidance(d)`。
- `:2753–2774` 一般檢視（`role == "operator"`，`role-sel` 預設值）：標題 → `wb.notice(label, sop, tone)` → 「製程參數：已觸發／未觸發；適用域可信度…」 → `wb.quality_evidence(ss)` → **「優先核對的製程參數：{top_var}」** → **「偏高偏低：{wb.direction_line(direction, unit)}」** → **`_evidence_trend(data_name, direction, [start, end], unit=unit)`** → 模型版本 → 「展開上方…選『工程師指標』可看完整數字與參數排行。」
- `:3494` `_evidence_trend(name, direction, window, *, column=None, unit=None)`：說明第一句固定 `wb.TREND_NOTE`（「顯示最嚴重那一段的前後各 10 段。…」，`workbench.py:642`），圖是 `_fleet.variable_trend_figure(trend, direction, unit=unit)`（`picked` 用預設 False → 淡紅底「最嚴重的一段」、標題「{name} 在異常前後的數值」、|z|<1 時註記 `TREND_IN_RANGE_NOTE`「最嚴重那一段的曲線在範圍內…」，`fleet.py:593–638`）。待辦證據（`_stream_evidence_view`、`_event_evidence_view`）也呼叫它，畫的是最嚴重那一段。

**錯在哪裡**（撰寫時在複本實跑，synthetic 線＝`test_line_page_l3.py` 的 `line` 夾具：1,500 列、窗長 60、25 段）：16 段觸發、9 段沒觸發；**9 段沒觸發的主因 |z| 全部 < 1**。點第 [0, 60) 段（正常基準段內）時一般檢視的全文：

> 合成線 · 2026-01-01 21:00～21:59（資料未標時區）這一段／X 未觸發；品質尚無法判斷／補足有效品質量測後重新判讀；先追蹤製程趨勢。／製程參數：未觸發；適用域可信度 0.9385…／…／**優先核對的製程參數：x02**／**偏高偏低：x02 的數值本身沒有明顯偏高或偏低（…約 0.1 個正常波動），異常在於它和其他參數的關係改變**／**顯示最嚴重那一段的前後各 10 段。**…；圖：**標題「x02 在異常前後的數值」、淡紅底「最嚴重的一段」、註記「最嚴重那一段的曲線在範圍內，但它和其他參數的關係變了」**

點觸發的段（例如 [300, 360)）時，「最嚴重的一段」「顯示最嚴重那一段…」「在異常前後」同樣出現，但點的不一定是最嚴重的一段（`uiflow_G4b_design.md` §8-8 (a)）。**本批不改這一點**（§1 不做表；交 UI-W）。

### 2.2 正常期間不動的參數（X2）

- `src/health_index/detectors/mspc.py:40` `self.std_ = X.std(axis=0) + 1e-9`（**不改**）。正常基準段（模型用的是**前半**，`acceptance.py:620–621`）某參數完全不動時 `std_` 只剩 1e-9 加浮點捨入誤差。
- `episodes.direction_of`（`episodes.py:330`）：`z = (這段平均 − 正常平均) / std_`，存 `normal_sd = _sig4(std_)`（例：1e-09、1.011e-09），並存 `text = direction_text(out)`。
- `episodes.direction_text`（`episodes.py:289`）：|z| ≥ 1 →「{name} 約高於正常 {abs(z):.1f} 個波動（這段平均…，正常約…）」。
- `wb.direction_detail`（`workbench.py:665`）：|z| ≥ 1 →「偏高：這段平均…，正常約…，高了…（約 {abs(z):.1f} 個正常波動…）」。
- 自家資料「訓練參數沒有變異」的擋法（`candidate_workspace.training_problems`：`np.ptp(x, axis=0) == 0`）看的是**整段**正常基準段，模型卻用**前半**建——前半不動、後半有一筆不同，就過得了檢查、`std_` 仍是下限。

**撰寫時實測重現（自家資料、真流程）**：每分鐘一筆 3,000 列，閥位 HV900 在第 0–1198 列固定 2.50、第 1199 列 2.51、第 2400 列起 2.80；用第 0–1199 列建模、啟用（效能未驗證）、自動監控跑一輪 → 開出 INC-0001，主因 HV900，`z = 300000000.0`、`normal_sd = 1e-09`，存的句子「**HV900 約高於正常 300000000.0 個波動（這段平均 2.8000，正常約 2.5000）**」。

**浮點捨入誤差**（撰寫時以 numpy 2.2.6 實測 `np.column_stack([亂數3欄, 常數欄]).std(axis=0)` 的常數欄，加 1e-9 前）：

| 列數 | 數值 2.5／150.6333 | 101325.7 | 9876543.21 | 1.23e9 | 最大「誤差 ÷ 數值」 |
|---|---|---|---|---|---|
| 5,760 | 0／1.1e-11 | 3.9e-9 | 7.7e-7 | 1.2e-4 | 1.1e-13 |
| 50,000 | —／8.1e-11 | 9.6e-8 | 8.2e-6 | 1.0e-3 | 9.4e-13 |
| 100,000 | —／3.1e-10 | 2.0e-9 | 1.2e-5 | 2.1e-3 | 2.3e-12 |

所以「正常波動＝1e-9」的相等比較抓不到（150.6333 就是 1.011e-9），「小於 1e-8」的固定門檻在 101325.7（5 萬列 9.6e-8）、1.23e9 都會漏，只用相對門檻在正常平均＝0（閥全關）時會漏。§3.2 的門檻依此訂（與提案不同 D6）。

### 2.3 這兩句話出現在哪裡（都經下列兩個函式，本批只改這兩個函式）

| 畫面 | 走的函式 |
|---|---|
| 待辦卡「偏高偏低：…」（`workbench.py:2484`）、產線頁告警列「偏高偏低：…」（`fleet.py:529`）、產線頁點段下鑽「偏高偏低：…」 | `wb.direction_line` → 有原單位數字時 `episodes.direction_text`（舊紀錄用存的 `text`） |
| 新開待辦存的 `direction.text`（`monitor.py:810`、`:1129`，`demo.window_detail`） | `episodes.direction_of` → `direction_text` |
| 主因卡（待辦證據、資料流待辦證據、資料管理檢查報告） | `wb.instrument_card` → `wb.direction_detail` |

### 2.4 既有測試

| 測試 | 檢查什麼 | 本批 |
|---|---|---|
| `test_line_page_l3.py::test_ti2_hidden_drift_says_relationship_changed_and_the_curve_is_inside_the_normal_band`（T-I2，`:217`） | 隱性偏移時三個畫面（待辦證據面板、告警列面板、點段下鑽）都寫「關係改變」、圖上註記 `TREND_IN_RANGE_NOTE` | **不改，一字不動**（觸發的段說法不動；變異 M4 會讓它紅，§5.4） |
| `test_line_page_l3.py::test_ti9_ti13_window_drill_shows_the_parameter_trend_in_data_time`（`:481`） | 點觸發的段有「偏高偏低：」與一張圖、資料時間、指路 | 不改（仍綠；變異 M4 會讓它紅） |
| `test_line_page_l3.py::test_ti1_large_mean_small_spread_keeps_how_much_consistent_with_z`（T-I1，`:125`） | 含「std_＝1e-9」那一小段：只鎖小數位數（`"這段平均 6.1235，正常約 5.0000" in text`、`direction_detail(...).startswith("偏高：這段平均 6.1235，正常約 5.0000，高了 1.1235（")`） | 不改（新句子仍滿足這兩個斷言，實跑綠）；它不檢查「約 N 個波動」，所以 X2 要新測試 |
| `test_report_window_g4b.py`（T-PR1、T-PR4） | 檢查報告的 picked 與沒觸發 | 不改（仍綠） |
| `test_incident_episodes.py`（I19、`:645`、`:700`）、`test_line_page_l1.py:376/392`、`test_line_page_l3.py:119/446–453/523–524` | 一般情況的「約高於正常 N 個波動」「（約 3.2 個正常波動）」字面 | 不改：一般情況輸出**逐字不變** |

---

## 3. 修改步驟（施工順序）

### 3.0 動工前核對（照做；不符就照下表處理）

0. **交接 README 的動工閘門**：`docs/handoff/README.md` §0.2 有一條暫行規則（「§2.2 標出第一段之前，17a 之後先停…交給 Codex 時若 §2.2 還沒改，先問使用者」）。動工前確認下列**其中一項**成立：(a) README §2.2 已照試用優先 A 列出 TF-1，而且 TF-1 是第一個 ⬜；或 (b) §0.2 那條暫行規則已刪。兩項都不成立 → **不要動工**，照 README §0.2 先問使用者（修訂時兩項都不成立：§2.2 還沒有 TF-1 列，暫行規則還在）。
1. 照 `docs/handoff/README.md` §0.1 核對 git 與使用者資料（sha256、`data/models` 不存在）。
2. `git log --oneline 08e58da..HEAD -- frontend/demo_app.py frontend/workbench.py src/health_index/deploy/episodes.py src/health_index/deploy/demo.py src/health_index/detectors/mspc.py tests/test_line_page_l3.py`，有改動的檔用 `git log -p` 確認下列仍成立（只是行號移動、多了參數、型別說明〔P3-9-2〕不算不相容）：
   - `_detail` 的一般檢視仍是 §2.1 的那幾行（`direction = d.get("direction") or {}`、`unit = wb.declared_unit(...)`、`dline = wb.direction_line(direction, unit)`、清單裡的「優先核對的製程參數」「偏高偏低」「`_evidence_trend(...) if direction else None`」）；`d["alarm"]` 仍是 `window_detail` 回傳的這一段是否觸發。
   - `episodes.direction_text`、`episodes.has_values`、`wb.direction_detail` 仍是 §2.2 的寫法；`mspc.py` 仍是 `X.std(axis=0) + 1e-9`。
   - `tests/test_line_page_l3.py` 仍有 `_graphs`、`_point_ui`、`_text` 與夾具 `line`（新測試 import 它們）。
3. **卡值檢查 R1.1.1.2-a 若已先做**（改了 `window_detail` 回傳或 `_detail` 下鑽）：照「後做的對齊先做的」，本批的改法套在它改過的程式上；若它已改寫一般檢視的同一段而套不上 → 停下回報。其他不相容（函式不見、改名、行為變了）→ **停下**回報（`specs/README.md` 規則 2、3）。

### 3.1 先寫測試（確認紅）

1. 新增 `tests/test_tf1_drilldown_wording.py`，內容照 §5.3 全文。既有測試不改（§6）。
2. 跑：
   ```
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="src;." .venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/test_tf1_drilldown_wording.py tests/test_line_page_l3.py
   ```
   預期（修訂時在 `63e27e0`〔程式＝`08e58da`〕的複本實跑，約 35 秒）：共 23 條，**恰好 2 條紅、21 條綠**：
   - `test_ttf1_1_*`：`AssertionError: ('優先核對', '合成線 · 2026-01-01 21:00～21:59（資料未標時區）這一段…')`（沒觸發的段仍寫優先核對）。
   - `test_ttf1_2_*`：`_COUNT.search` 找到「0 個波動」，訊息裡是 `(2.5, 'HV900 約高於正常 1000000000.0 個波動（這段平均 3.5000，正常約 2.5000）')`。
   - 紅的原因不是上面這兩種（例如 `AttributeError`、import 錯誤）→ 先查是不是斷言順序被改了；行為變了 → 停下。T-I2 在這一步是**綠**的（本批不改它）。

### 3.2 `src/health_index/deploy/episodes.py`

**(1) 新常數與 `near_constant`**：放在 `has_values` 之後、`_unit_part` 之前（兩個空行分隔）：

```python
# TF-1：正常期間幾乎不變動的參數。偵測器（mspc）為了不除以 0，在正常波動上加 1e-9；正常期間完全不動時，存下的正常波動
# 只剩這個下限加上浮點捨入誤差（實測最多約為數值大小的 2.3e-12 倍：10 萬列），z＝差值 ÷ 它，畫面會寫成「約 10 億個波動」。
NEAR_CONSTANT_TEXT = "正常期間幾乎不變動，無法換算成幾個正常波動"
_NEAR_CONSTANT_RATIO = 1e-8  # 正常波動不到數值大小的一億分之一（數值小於 1 時以 1 計）：下限 1e-9 的 10 倍、捨入誤差的 4000 倍以上


def near_constant(direction: dict | None) -> bool:
    """這筆偏高偏低的正常波動是不是只剩偵測器的下限（TF-1）：``normal_sd < 1e-8 × max(1, |normal_mean|)``。
    是 → 「幾個正常波動」沒有意義，畫面改寫 ``NEAR_CONSTANT_TEXT``。只看有保存原單位數字的紀錄（``has_values``）；
    舊紀錄沒有 normal_sd、或欄位不是數字 → False（照舊顯示，不猜）。只改說法，不改 z 與偵測（Rule 5）。"""
    import math
    if not has_values(direction):
        return False
    try:
        sd, mean = float(direction["normal_sd"]), float(direction["normal_mean"])
    except (KeyError, TypeError, ValueError):
        return False
    return math.isfinite(sd) and math.isfinite(mean) and 0 < sd < _NEAR_CONSTANT_RATIO * max(1.0, abs(mean))
```

- 簽名：`near_constant(direction: dict | None) -> bool`（本檔其他函式有型別說明，照周邊寫法）。`import math` 放在函式內（本檔慣例，見 `_sd_decimals`）。
- 門檻的理由見 §2.2 表與 §10-4。`normal_sd` 是 None（`_sig4` 對非有限值回 None）→ `float(None)` 拋 `TypeError` → False。

**(2) `direction_text` 加一個分支**：在 `nums = (...)` 那一段（`if has_values(direction):` 區塊）之後、原本的 `if abs(z) >= 1:` 之前插入：

```python
    if near_constant(direction):  # TF-1：正常期間幾乎不變動，z 是除以下限的結果，不寫「約 N 個波動」
        if abs(z) >= 1:
            return f"{name} {'高' if z > 0 else '低'}於正常（{nums}；{NEAR_CONSTANT_TEXT}）"
        return f"{name} 的數值本身沒有明顯偏高或偏低（{nums}，{NEAR_CONSTANT_TEXT}），異常在於它和其他參數的關係改變"
```

- `near_constant` 為真時一定 `has_values` 為真，`nums` 一定有值。偏高或偏低仍照 z 的正負（不改判斷）；只拿掉「約」與數字。
- 其他情況（一般參數、舊紀錄）**逐字不變**。docstring 不改（Rule 3）。

**畫面文字原文**（`unit` 是 None＝存檔那一句；`"%"`＝畫面查到單位；`""`＝查過、沒宣告）：

| 情況 | `direction_text` 回傳 |
|---|---|
| 升到 2.8、正常 2.5（`unit=None`） | `HV900 高於正常（這段平均 2.8000，正常約 2.5000；正常期間幾乎不變動，無法換算成幾個正常波動）` |
| 同上（`unit="%"`） | `HV900 高於正常（這段平均 2.8000 %，正常約 2.5000 %；正常期間幾乎不變動，無法換算成幾個正常波動）` |
| 同上（`unit=""`） | `HV900 高於正常（這段平均 2.8000，正常約 2.5000，未宣告單位；正常期間幾乎不變動，無法換算成幾個正常波動）` |
| 沒動（2.5、正常 2.5，`unit=None`） | `HV900 的數值本身沒有明顯偏高或偏低（這段平均 2.5000，正常約 2.5000，正常期間幾乎不變動，無法換算成幾個正常波動），異常在於它和其他參數的關係改變` |
| 沒動（`unit=""`） | `HV900 的數值本身沒有明顯偏高或偏低（這段平均 2.5000，正常約 2.5000，未宣告單位，正常期間幾乎不變動，無法換算成幾個正常波動），異常在於它和其他參數的關係改變` |

上表六句修訂時在複本實跑逐字相符。**「未宣告單位」的位置與 `direction_detail` 不同**（`direction_text` 接在數字後面、用逗號：「…正常約 2.5000，未宣告單位，正常期間…」或「…，未宣告單位；正常期間…」；`direction_detail` 放在括號最後、用分號：「…無法換算成幾個正常波動；未宣告單位）」）：這是**沿用既有寫法**——兩個函式在一般情況本來就是這樣（`direction_text` 的 `nums` 已含「，未宣告單位」，`direction_detail` 的 `tail` 是「；未宣告單位」），本批不統一（Rule 3），列入 G5a 盤點（§8.3）。

### 3.3 `frontend/workbench.py`

**(1) 新常數**：緊接在 `WINDOW_TODO_HINT = "到這一頁上方的「待辦」分頁處理。"` 之後（`window_guidance` 之前的兩個空行不變）：

```python
# TF-1：點到製程參數沒觸發的段，一般檢視不列參數排行（比照 13a 檢查報告；沒觸發的段排出來的「主因」「關係改變」會把健康
# 講成有問題）。主詞寫「製程參數」：化驗值已觸發、製程參數沒觸發的段，同一張卡上方寫「品質量測需要確認」，不能說整段沒觸發。
WINDOW_NOT_TRIGGERED = "這一段的製程參數沒有觸發，不列參數排行；要看是哪些參數偏了，請點時間線上黃色或紅色的點（有觸發的時段）。"
```

- **與提案不同（D2）**：提案建議沿用 13a 檢查報告的「這個時段沒有觸發，不計算參數排行」或共用同一常數。不採用：(1) 「**不計算**」在產線頁不實——`window_detail` 不管有沒有觸發都會算排行，工程師視圖照樣列「RBC 肇因排行 (top5)」，所以寫「不列」；(2) 「**這一段**」對齊產線頁這張卡的標題（「…這一段」），13a 報告用的是「時段」選單；(3) 「**黃色或紅色的點**」：產線頁時間線的圖例是黃＝單次超標、紅＝持續告警，兩種都是 `d["alarm"]` 為真（`wb.point_colors`），13a 報告的圖只有紅點；(4) **不共用常數**：13a 那一句是 `frontend/data_workspace.py` `report_window_view` 裡的行內 f-string（不是常數），共用就得改 `data_workspace.py`，而本批不動它（§9），13a 的 T-PR4 也鎖著它的字面；(5) 主詞加「製程參數」：見上方註解與 §1 不做表。兩處同義、字面不同，列入 G5a 盤點由 G5a 決定要不要統一（§8.3）。
- **化驗值已觸發、製程參數沒觸發時的全文**（修訂時在複本用 `test_line_page_l3.py` 的 `line` 夾具、把 `window_detail` 的 `soft_sensor` 改成 `y_flagged=True` 探針實跑；時間線點的顏色是綠）：「…這一段／品質量測需要確認／核對實際量測、預測差異與當時操作紀錄，到這一頁上方的「待辦」分頁處理。／製程參數：未觸發；適用域可信度…／品質量測與預測證據／殘差已觸發品質旗標，請核對量測與製程紀錄。…／**這一段的製程參數沒有觸發，不列參數排行；…**／模型版本…」。主詞一致、不自相矛盾；不另加分支（§1 不做表）。

**(2) `direction_detail`**：函式內的 import 改成 `from health_index.deploy.episodes import NEAR_CONSTANT_TEXT, has_values, near_constant`；`tail = ...` 那一行之後的兩個 `return` 改成（`count` 取代兩處「約 {abs(z):.1f} 個正常波動」，一般情況輸出逐字不變）：

```python
    # TF-1：正常期間幾乎不變動 → 不寫「約 N 個正常波動」（N 是除以偵測器下限的結果，會寫成約 10 億）
    count = NEAR_CONSTANT_TEXT if near_constant(direction) else f"約 {abs(z):.1f} 個正常波動"
    if abs(z) >= 1:
        word = "高" if z > 0 else "低"  # 「高了多少」用存下的兩個數直接相減再依正常波動定位數（不是兩個已捨入的字串相減）
        return (f"偏{word}：這段平均 {_with_unit(v, unit, sd)}，正常約 {_with_unit(m, unit, sd)}，{word}了 "
                f"{_with_unit(abs(v - m), unit, sd)}（{count}{tail}）")
    return (f"數值本身沒有明顯偏高或偏低（這段平均 {_with_unit(v, unit, sd)}，正常約 {_with_unit(m, unit, sd)}，"
            f"{count}{tail}）。" + RELATION_TEXT)
```

- 舊紀錄（`not has_values`）那兩個 `return` 不動。`direction_line`、`instrument_card` **不改**（它們經 `direction_text`／`direction_detail` 自動得到新說法）。

**畫面文字原文**：`偏高：這段平均 2.8000 %，正常約 2.5000 %，高了 0.3000 %（正常期間幾乎不變動，無法換算成幾個正常波動）`；沒宣告單位時括號尾端是「…幾個正常波動；未宣告單位）」；沒動時 `數值本身沒有明顯偏高或偏低（這段平均 2.5000，正常約 2.5000，正常期間幾乎不變動，無法換算成幾個正常波動；未宣告單位）。異常在於它和其他參數的關係改變——…`。

### 3.4 `frontend/demo_app.py`

**(1) `_detail` 一般檢視**（`if role == "operator":` 區塊）：把

```python
        direction = d.get("direction") or {}
```

改成（`unit`、`dline` 兩行不動）：

```python
        # TF-1：製程參數沒觸發的段不列參數排行、不畫主因趨勢（比照 13a 檢查報告）；觸發的段照舊
        triggered = bool(d.get("alarm"))
        direction = (d.get("direction") or {}) if triggered else {}
```

並把 `_card([...])` 清單裡「優先核對」那一個元素改成（下一行的「偏高偏低」與 `_evidence_trend(...)` 那一行**不動**）：

```python
            html.Div(f"優先核對的製程參數：{top_var}") if triggered else html.P(wb.WINDOW_NOT_TRIGGERED, className="pg-help"),
```

- 沒觸發：`direction` 是空的 → `dline` 是 None（`direction_line({})` 回 None）→ 沒有「偏高偏低」、沒有趨勢（`_evidence_trend(...) if direction else None`）；「優先核對」那一格換成 `WINDOW_NOT_TRIGGERED`（`pg-help` 小字，同 13a 的沒觸發說明放在判定之後）。標題、`wb.notice(label, sop, tone)`、「製程參數：未觸發…」、品質證據、模型版本、工程師視圖指路**都不變**。
- 觸發：`triggered` 為真時 `direction`、`dline`、趨勢圖都和現在相同——**畫面逐字不變**（T-I2、T-I9 照舊綠；變異 M4 讓它們紅）。
- `unit = wb.declared_unit(data_name, direction.get("data_column"))` 不改：沒觸發時是 `declared_unit(data_name, None)`，它包了 try、讀不到回 None，不影響畫面。
- 工程師視圖（`role != "operator"` 的 `return _card([...])`）**不改**。

**(2) `_evidence_trend` 不改**。第一版規格要給它加 `picked` 參數、讓觸發段改用 13a 的「選的這個時段」寫法；修訂時拿掉（§1 不做表、§11 D4）。**不要**傳 `picked`、不要改說明句（`wb.TREND_NOTE`）、不要 import 13a 的 `WINDOW_TREND_NOTE`。

### 3.5 跑測試、驗證、文件

1. `tests/test_tf1_drilldown_wording.py`、`tests/test_line_page_l3.py` 全綠（23 條；修訂時實跑 23 passed，約 35 秒）。
2. 受影響的測試檔（`batch_protocol.md` §3；撰寫時在複本實跑 13 個檔共 337 條全綠——其中 2 條讀 `docs/operator_manual.html`，複本一開始沒放手冊而紅、放進去後綠；修訂後〔沒有 picked〕在複本重跑同 13 檔，337 條全綠，見 §10-2）：`tests/test_tf1_drilldown_wording.py tests/test_incident_episodes.py tests/test_incident_lifecycle.py tests/test_line_page_l1.py tests/test_line_page_l3.py tests/test_monitor_static.py tests/test_monitor_stream.py tests/test_p1_fixups_17a.py tests/test_reentry_monitor.py tests/test_report_window_g4b.py tests/test_ui_common_g1.py tests/test_ui_residue_g2.py tests/test_unverified_activation.py`（約 5 分鐘）。
3. commit 前全套一次（`batch_protocol.md` §3，約 28 分鐘）全綠。
4. 型別比對淨新增 0（`batch_protocol.md` §4；撰寫時沒跑，NOT VERIFIED）。
5. 變異測試 §5.4（在複本做）。
6. 獨立複審 ≥2 視角（程式審查＋行為重現 §7）。
7. 文件 §8；兩個 commit（§8.6）。

---

## 4. 資料格式

- **不改任何存檔格式**；不加鍵、不改鍵名、不搬資料。`direction` 仍是 `variable／z／column／data_column／value／normal_mean／normal_sd／text`。
- **新開的待辦**：正常期間不動的參數，`direction.text` 存新句子（§3.2 表）；其他情況與現在逐字相同。
- **已存的待辦**：不改寫檔案。有原單位數字的（L3 起）畫面會依存的 `normal_sd` 重算成新說法（`direction_line`、`direction_detail` 本來就是顯示時重算）；L3 之前的照舊顯示存的句子。
- **不得改字面的字串**（被程式或測試比對、或已寫進存檔；本批只讀不改）：一般情況的「{name} 約高於／低於正常 N 個波動」「{name} 的數值本身沒有明顯偏高或偏低」「異常在於它和其他參數的關係改變」「偏高：這段平均」「（約 N 個正常波動」「；未宣告單位」、`wb.OLD_RECORD_NOTE`、`wb.RELATION_TEXT`、`wb.TREND_NOTE`、`wb.WINDOW_TODO_HINT`、`fleet.TREND_*` 全部、`_dw.WINDOW_TREND_NOTE`、「偏高偏低：」「優先核對的製程參數：」「製程參數：已觸發／未觸發」「展開上方「判讀顯示與門檻試算（選用）」…」、待辦已存的 `direction.text`。本批新字串：`WINDOW_NOT_TRIGGERED`、`NEAR_CONSTANT_TEXT` 與 §3.2 表的句型（測試鎖住，改字要連同測試與手冊）。

---

## 5. 測試計畫

### 5.1 新檔與沿用的工具（不得自己另寫一份）

新檔 `tests/test_tf1_drilldown_wording.py`。從 `tests/test_line_page_l3.py` import `_graphs`、`_point_ui`、`_text` 與夾具 `line`（module scope：synthetic 線經使用者流程建模、啟用、自動監控開待辦）。**不得 import `test_` 開頭的名稱**。其餘用 production 模組（`frontend.demo_app`、`fleet`、`workbench`、`health_index.deploy.demo`、`episodes`、`health_index.detectors.mspc.MSPCModel`）。

**與既有測試的關係（`batch_protocol.md` §1 不寫重複）**：

- T-TF1-1：既有測試（T-I2、T-I9、`test_line_page_l1.py` T-U20）點的都是觸發的段或在計算中，走不到「沒觸發」這個新分支 → 新寫。
- T-TF1-2：既有 T-I1 只在手填 1e-9 時鎖小數位數，不檢查「約 N 個波動」，也沒有用真的偵測器 → 新寫；T-I1 不改（仍綠）。
- 觸發的段：說法不動，T-I2、T-I9 照舊守住（`triggered` 分支若把觸發段誤當沒觸發，兩條都紅＝M4）→ 不改、不另寫。
- 檢查報告的沒觸發與 picked：T-PR1、T-PR4 已測，不重測。
- 只新增這兩條（提案 §6 第 7 點「TF-1 只新增兩個分支的測試，每條都要拿掉這個分支就紅」）：M1–M3 拿掉沒觸發分支 → T-TF1-1 紅；M5、M9 拿掉近常數分支 → T-TF1-2 紅（§5.4）。

### 5.2 每條測試

「目前」＝在 `08e58da`（未改程式）上應紅或綠。

| 測試 | 情境 | 斷言 | WHY | 目前 |
|---|---|---|---|---|
| `test_ttf1_1_untriggered_window_on_the_line_page_is_not_described_as_a_problem` | `line` 夾具；`_point_ui`；**前置**：`demo.window_detail(bundle_path, "synthetic", 0, 60)` 沒觸發且主因 \|z\| < 1；`ui._detail(click, "operator", bundle, "synthetic", 60, pts, run)`（第 [0, 60) 段，run-key 正確） | 畫面文字不含「優先核對」「偏高偏低」「異常在於」「關係改變」「主因」「最嚴重」「在異常前後」「一起偏的參數」（其中「異常在於」「關係改變」「主因」「一起偏的參數」比照 13a T-PR4(b) 的禁字，「主因」涵蓋「主因參數」；其餘四個是產線頁獨有的字樣）；沒有任何圖；含「製程參數：未觸發」與 `wb.WINDOW_NOT_TRIGGERED`；`WINDOW_NOT_TRIGGERED` 逐字等於 §3.3 | 沒觸發的段排出來的第一名本身幾乎不偏，照舊寫會把健康的段講成要查的偏移；判定（未觸發）仍要寫、指路到黃紅點；主詞是「製程參數」 | **紅**（「優先核對」） |
| `test_ttf1_2_parameter_that_never_moved_in_the_normal_period_is_not_given_a_count_of_fluctuations` | 用 `MSPCModel().fit` 建 3 個亂數參數＋1 個常數參數（2.5、150.6333、1.23e9＋0.7、**0.0**；5,760 列），窗內常數參數＋1.0；**前置**：偵測器把它排第一、\|z\| > 1000；再用手填的 `direction_of` 鎖原文；反向兩例（正常波動 2e-5、平均 101325／波動 0.05）；L3 之前的舊紀錄 | 四個顯示處（`d["text"]`、`wb.direction_line(d, "%")`、`wb.direction_detail(d, "%")`、`wb.instrument_card({"direction": d}, unit="%")` 的文字）都沒有「數字＋個（正常）波動」、都有 `NEAR_CONSTANT_TEXT`；`near_constant(d)` 為真；開頭「HV900 高於正常（這段平均 」「偏高：這段平均 」；§3.2、§3.3 的原文逐字相等（含沒動的那一段）；反向兩例照舊寫「約 1.5／2.0 個正常波動」、`near_constant` 為假；舊紀錄 `near_constant` 為假；`NEAR_CONSTANT_TEXT` 逐字 | 「約 300000000.0 個波動」看起來像系統壞了；門檻要蓋到偵測器**實際存下**的值（有捨入誤差；正常平均＝0 時就是下限本身，所以門檻要有 `max(1, …)`），又不能把小但真的在動的參數吃掉 | **紅**（`_COUNT` 找到「0 個波動」） |

既有測試（含 T-I2）**一條都不改**（§6）。

### 5.3 測試檔全文（照抄）

```python
"""TF-1 下鑽說法照實（docs/handoff/trial_first_plan.md §3.2 第 1 列；規格 docs/handoff/specs/TF-1.md）——WHY 測試（Rule 9）。

WHY 總述：「點一段看是哪個參數」是主要功能的最後一步（試用清單 C09、C10）。兩個說法會讓試用者在真實資料上被誤導：
- 產線頁點到**製程參數沒觸發**的段，一般檢視照樣寫「優先核對的製程參數」、偏高偏低一句（主因 |z| < 1 時是「關係改變」）、
  標「最嚴重的一段」「在異常前後」的趨勢圖——把健康的段講成有問題。13a 的探針：60 個時段有 53 個沒觸發，53 個都會
  這樣寫；synthetic 線 25 段裡 9 段沒觸發，9 段都是。改成比照 13a 檢查報告：沒觸發只寫判定與一句「不列參數排行」。
  觸發的段說法不動（T-I2 照舊鎖住「關係改變」與圖註）。
- 正常期間完全不動的參數（例如閥位在正常基準段前半固定），偵測器存的正常波動只剩避免除以 0 的下限 1e-9，之後一動
  就寫「約高於正常 300000000.0 個波動」（試用指南「約 10 億」）。改寫「正常期間幾乎不變動，無法換算成幾個正常波動」，
  偏高偏低、這段平均與正常約多少照寫；z 與偵測都不改（Rule 5）。

設計：docs/handoff/trial_first_plan.md §3.2、§6 第 7 點、§10；docs/handoff/designs/p1/uiflow_G4b_design.md §8-8 (b)；
docs/handoff/post_p2_plan.md「P1 留下、尚未排批的小問題」（UI-L3 收尾、13a 設計時發現 (1)）。
"""
import os
import re
import time
import warnings
from pathlib import Path

import numpy as np

from frontend import demo_app as ui
from frontend import fleet, workbench as wb
from health_index.deploy import demo, episodes
from health_index.detectors.mspc import MSPCModel
from test_line_page_l3 import _graphs, _point_ui, _text, line  # noqa: F401（line 是 pytest 夾具）

_ROOT = Path(__file__).resolve().parents[1]
# conftest 已把資料夾指到暫存目錄；本檔會 import demo_app、建產線，再確認一次不是專案的 data/
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))

# 「約 3.2 個波動」「約 300000000.0 個正常波動」這種「數字＋個波動」；NEAR_CONSTANT_TEXT 的「幾個正常波動」不算
_COUNT = re.compile(r"\d\s*個(正常)?波動")
_NEAR = "正常期間幾乎不變動，無法換算成幾個正常波動"  # 畫面原文（規格 §3.2）


def test_ttf1_1_untriggered_window_on_the_line_page_is_not_described_as_a_problem(line, monkeypatch):
    """T-TF1-1 WHY：製程參數沒觸發的段排出來的第一名只是「這一段裡相對最大」，它本身幾乎都不偏（|z| < 1），照舊寫「優先
    核對的製程參數」「關係改變」「最嚴重的一段」「在異常前後」，值班會把健康的段當成要查的偏移。一般檢視只寫判定（未觸發）
    與一句「這一段的製程參數沒有觸發，不列參數排行、請點黃色或紅色的點」，不畫主因趨勢。禁字比照 13a 檢查報告的
    T-PR4(b)（異常在於、關係改變、主因參數、一起偏的參數）再加產線頁獨有的幾個。既有測試只點觸發的段（T-I2、T-I9），
    走不到這個分支。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    s, e = 0, 60  # synthetic 正常基準段裡的一段
    d = demo.window_detail(bundle["bundle_path"], "synthetic", s, e)
    assert not d["alarm"] and abs(d["direction"]["z"]) < 1, d["direction"]  # 前置：沒觸發；舊寫法會說「關係改變」
    pts = [{"start": s, "end": e, "ts": "2026-01-01 21:00:00", "evaluated_at": "2026-01-01 21:59:00"}]
    click = {"points": [{"x": "2026-01-01 21:00:00", "customdata": [None, None, None, None, s, e - s]}]}
    view = ui._detail(click, "operator", bundle, "synthetic", 60, pts, {"key": wb.run_key(bundle), "at": time.time()})
    text = _text(view)
    for word in ("優先核對", "偏高偏低", "異常在於", "關係改變", "主因", "最嚴重", "在異常前後", "一起偏的參數"):
        assert word not in text, (word, text)
    assert _graphs(view) == []
    assert "製程參數：未觸發" in text and wb.WINDOW_NOT_TRIGGERED in text, text
    assert wb.WINDOW_NOT_TRIGGERED == ("這一段的製程參數沒有觸發，不列參數排行；要看是哪些參數偏了，請點時間線上黃色或紅色的點"
                                       "（有觸發的時段）。")


def _fit_with_a_parameter_that_never_moved(level, rng):
    """3 個會動的參數＋1 個正常基準段完全不動的參數（例如閥位固定），用真的偵測器建模。"""
    X = np.column_stack([rng.normal(size=(5760, 3)), np.full(5760, level)])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # 常數欄讓基準段病態，偵測器照實警告；不是本測試要看的
        return MSPCModel().fit(X)


def test_ttf1_2_parameter_that_never_moved_in_the_normal_period_is_not_given_a_count_of_fluctuations():
    """T-TF1-2 WHY：正常基準段裡完全不動的參數，偵測器存的正常波動只剩避免除以 0 的下限（1e-9，加上浮點捨入誤差），之後
    一動就是「約高於正常 300000000.0 個波動」——看起來像系統壞了，現場也沒辦法拿它判斷。用真的偵測器（不是手填 1e-9）
    確認門檻蓋得到它實際存下的值：數值不是整數時有捨入誤差（150.6333 → 1.011e-9）、數值很大時更大（1.23e9 → 約 1.2e-4，z 約 8000）、
    正常平均＝0（閥全關）時正常波動就是下限本身（只用相對門檻會漏）。
    四個顯示處（待辦存的句子、告警列與待辦卡、主因卡的偏多少、主因卡）都不能寫數字＋「個波動」，偏高偏低與兩個數字照寫。
    反過來，正常波動小但真的在動的參數（0.00002；平均 101325、波動 0.05）照舊寫幾個正常波動——門檻放太寬會吃掉真的數字。
    與 T-I1（test_line_page_l3）的差別：T-I1 手填 1e-9 只鎖小數位數，句子裡的「約 N 個波動」它不檢查。"""
    rng = np.random.default_rng(5)
    for level in (2.5, 150.6333, 1.23e9 + 0.7, 0.0):
        m = _fit_with_a_parameter_that_never_moved(level, rng)
        win = np.column_stack([rng.normal(size=(60, 3)), np.full(60, level + 1.0)])
        assert int(np.argmax(m.rbc_spe(win).mean(axis=0))) == 3  # 前置：偵測器把它排第一（它真的動了）
        d = episodes.direction_of(m.mean_, m.std_, win, 3, variable="HV900", column_name="HV900")
        assert abs(d["z"]) > 1000, (level, d)  # 前置：z 是除以下限（＋捨入誤差）的結果
        shown = (d["text"], wb.direction_line(d, "%"), wb.direction_detail(d, "%"),
                 _text(wb.instrument_card({"direction": d}, unit="%")))
        for s in shown:
            assert not _COUNT.search(s) and _NEAR in s, (level, s)
        assert episodes.near_constant(d), (level, d)
        assert d["text"].startswith("HV900 高於正常（這段平均 ") and wb.direction_detail(d, "%").startswith("偏高：這段平均 ")
    # 文字原文（規格 §3 畫面文字）：沒動的那一段也照寫「沒有明顯偏高或偏低」
    up = episodes.direction_of(np.array([2.5]), np.array([1e-9]), np.array([[2.8]] * 2), 0, variable="HV900",
                               column_name="HV900")
    assert up["text"] == "HV900 高於正常（這段平均 2.8000，正常約 2.5000；正常期間幾乎不變動，無法換算成幾個正常波動）"
    assert wb.direction_detail(up, "%") == ("偏高：這段平均 2.8000 %，正常約 2.5000 %，高了 0.3000 %"
                                            "（正常期間幾乎不變動，無法換算成幾個正常波動）")
    same = episodes.direction_of(np.array([2.5]), np.array([1e-9]), np.array([[2.5]] * 2), 0, variable="HV900",
                                 column_name="HV900")
    assert same["text"] == ("HV900 的數值本身沒有明顯偏高或偏低（這段平均 2.5000，正常約 2.5000，正常期間幾乎不變動，"
                            "無法換算成幾個正常波動），異常在於它和其他參數的關係改變")
    assert wb.direction_detail(same, "").startswith("數值本身沒有明顯偏高或偏低（這段平均 2.5000，正常約 2.5000，"
                                                    "正常期間幾乎不變動，無法換算成幾個正常波動；未宣告單位）。")
    # 反向：小但真的在動 → 照舊寫幾個正常波動
    for mean, sd, x, count in ((0.95231, 2e-5, 0.95234, "1.5"), (101325.0, 0.05, 101325.1, "2.0")):
        d = episodes.direction_of(np.array([mean]), np.array([sd]), np.array([[x]] * 2), 0, variable="p", column_name="p")
        assert not episodes.near_constant(d), d
        assert d["text"].startswith(f"p 約高於正常 {count} 個波動") and f"（約 {count} 個正常波動" in wb.direction_detail(d, "")
        assert _NEAR not in d["text"] + wb.direction_detail(d, "")
    # 舊紀錄（L3 之前，沒有 normal_sd）：不猜，照舊
    assert not episodes.near_constant({"variable": "p", "z": 300000000.0, "text": "p 約高於正常 300000000.0 個波動"})
    assert episodes.NEAR_CONSTANT_TEXT == _NEAR
```

注意：兩條測試都**先**斷言「舊字樣不在」、**後**斷言新常數，在未改的程式上才會紅在預期的那一條（不是 `AttributeError`）。

### 5.4 變異測試（修訂時在 `63e27e0`〔程式＝`08e58da`〕的複本＋§3 修正實跑，M1–M15 共 15 個全被抓到，沒有已知存活的變異）

在複本裡一次改一處、跑「應抓到」那條＋一個探針測試（assert `health_index.__file__`、`frontend.__file__` 在複本內；`PYTHONPATH=<複本>/src;<複本>` 與 `-o "pythonpath=<複本>/src <複本>"` 都設、路徑用正斜線，見 `batch_protocol.md` §5），必須紅；跑完還原。

| # | 檔案與改法（改前 → 改後） | 應被抓到 |
|---|---|---|
| M1 | `demo_app._detail`：`triggered = bool(d.get("alarm"))` → `triggered = True` | T-TF1-1 |
| M2 | `demo_app._detail`：`if triggered else html.P(wb.WINDOW_NOT_TRIGGERED, className="pg-help"),` → `if triggered else None,` | T-TF1-1 |
| M3 | `demo_app._detail`：`direction = (d.get("direction") or {}) if triggered else {}` → `direction = d.get("direction") or {}` | T-TF1-1 |
| M4 | `demo_app._detail`：`triggered = bool(d.get("alarm"))` → `triggered = False`（觸發的段也被當成沒觸發） | T-I2、T-I9 |
| M5 | `episodes.near_constant` 最後一行 → `return False` | T-TF1-2 |
| M6 | `_NEAR_CONSTANT_RATIO * max(1.0, abs(mean))` → `_NEAR_CONSTANT_RATIO * 1.0`（拿掉相對部分） | T-TF1-2（1.23e9） |
| M7 | `_NEAR_CONSTANT_RATIO = 1e-8` → `1e-6`（放太寬） | T-TF1-2（101325／0.05） |
| M8 | `0 < sd < _NEAR_CONSTANT_RATIO * max(1.0, abs(mean))` → `0 < sd <= 1e-9`（只認剛好等於下限） | T-TF1-2（150.6333） |
| M9 | `direction_text`：`if near_constant(direction):  # TF-1` → `if False:  # TF-1` | T-TF1-2 |
| M10 | `direction_text` 沒動那一句：`（{nums}，{NEAR_CONSTANT_TEXT}），異常在於` → `（{nums}，約 {abs(z):.1f} 個正常波動），異常在於` | T-TF1-2 |
| M11 | `direction_detail`：`count = NEAR_CONSTANT_TEXT if near_constant(direction) else f"約 {abs(z):.1f} 個正常波動"` → `count = f"約 {abs(z):.1f} 個正常波動"` | T-TF1-2 |
| M12 | `direction_detail` 最後的 `return`：`f"{count}{tail}）。" + RELATION_TEXT` → `f"約 {abs(z):.1f} 個正常波動{tail}）。" + RELATION_TEXT` | T-TF1-2 |
| M13 | `direction_text`：`{'高' if z > 0 else '低'}於正常（{nums}；` → `{'高' if z < 0 else '低'}於正常（{nums}；`（偏高偏低寫反） | T-TF1-2 |
| M14 | `_NEAR_CONSTANT_RATIO * max(1.0, abs(mean))` → `_NEAR_CONSTANT_RATIO * abs(mean)`（拿掉 `max(1, …)`：正常平均＝0 時漏掉） | T-TF1-2（0.0） |
| M15 | `WINDOW_NOT_TRIGGERED` 的開頭 `"這一段的製程參數沒有觸發，不列參數排行；` → `"這一段沒有觸發，不列參數排行；`（拿掉主詞，化驗值已觸發的段會自相矛盾） | T-TF1-1 |

與第一版的對照：第一版的 M4–M6（picked）隨 picked 拿掉；第一版 M7 → M4、M8–M16 → M5–M13；M14（審查者發現第一版存活）、M15 是修訂新增。

變異腳本思路：每個變異「改前字串」在檔案裡必須恰好出現 1 次（不是就跳過並回報），跑完一定還原。修訂時用的腳本在修訂者的暫存區（不進 repo）；`batch_protocol.md` §5 提到的 `tools/run_mut_example.py` 修訂時在 repo 裡找不到，照本段思路自己寫即可。

---

## 6. 既有測試要改的期望值

**沒有**。第一版要改 T-I2 點段下鑽那一支（picked），已隨 picked 拿掉（§1 不做表、§11 D4、§12 A1／B1）。

- `tests/test_line_page_l3.py::test_ti2_hidden_drift_says_relationship_changed_and_the_curve_is_inside_the_normal_band`（T-I2）**一字不動**：它照舊在三個畫面（含點段下鑽）鎖「關係改變」、不說偏高偏低、`TREND_IN_RANGE_NOTE`、取樣範圍，偵測停了夾具就紅（提案 §6 第 7 點「T-I2 對已觸發時段的核心斷言一字不改」）。本批的 `triggered` 分支若把觸發的段誤當成沒觸發，它會紅（M4）。
- 全套測試若有別的既有測試因本批變紅：**不要改它**，停下回報。

---

## 7. 行為驗證（第二位檢查者在隔離環境實際操作；port **8320**）

撰寫時已在 `08e58da` 複本＋第一版 §3 修正上走過第 1～4 步（VERIFIED，瀏覽器實測，伺服器 PID 已停）；第 5～7 步用函式直接呼叫確認文字（畫面上沒點，NOT VERIFIED 於瀏覽器）。**修訂後有兩處和撰寫時瀏覽器看到的不同**：第 2 步那一句改了主詞（「這一段的製程參數沒有觸發…」）、第 3 步的趨勢圖照舊（拿掉 picked）。修訂時沒有重走瀏覽器（NOT VERIFIED 於瀏覽器）：第 2 步那一句的位置與全文用 synthetic 線函式呼叫確認（§3.3）；第 3 步的圖是沒改的程式（`_evidence_trend`、`fleet.py` 不動），T-I2、T-I9 綠。行為驗證者照下列預期走，看到不同就記下。

### 7.1 隔離、種子資料與啟動

1. 在自己的暫存區建 `<V>`（例如 `%TEMP%\claude\…\tf1_verify`）。**不得**指向 repo `data/`、不得建 junction／symlink。
2. 在 `<V>` 存種子腳本 `verify_tf1_seed.py`（不進版本控制；只用 production 模組，不 import `tests/`）：

```python
"""TF-1 行為驗證用的種子腳本（不進版本控制）。用法：python verify_tf1_seed.py <隔離資料夾>
建一份自家資料版本（每分鐘一筆、3000 列、台灣時間）：HV900（閥位，單位 %）在正常基準段前半完全不動（2.50），基準段最後
一列 2.51（整段有變異，過得了「訓練參數沒有變異」），第 2400 列（2026-09-02 16:00）起改成 2.80；建產線「閥位測試線」、
用第 0–1199 列建模、啟用（效能未驗證）、自動監控跑一輪開待辦。不 import tests/。"""
import os
import sys

root = os.path.abspath(sys.argv[1])
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(root, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(root, "models")
here = os.path.abspath(".")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert not os.path.abspath(os.environ[k]).startswith(os.path.join(here, "data")), (k, os.environ[k])
os.makedirs(os.environ["HEALTH_INDEX_MODELS_DIR"], exist_ok=True)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from health_index.deploy import demo, monitor  # noqa: E402
from health_index.deploy import workspace_datasets as wsd  # noqa: E402
from health_index.deploy.data_workspace import DataWorkspace  # noqa: E402
from health_index.deploy.events import IncidentStore  # noqa: E402

N, G = 3000, 1200
rng = np.random.default_rng(3)
lat, x = np.zeros((N, 2)), np.zeros(2)
for i in range(N):
    x = 0.95 * x + rng.normal(0, 0.3, 2)
    lat[i] = x
K = np.full(N, 2.50)
K[G - 1] = 2.51
K[2400:] = 2.80
t = pd.date_range("2026-09-01 00:00", periods=N, freq="min")
frame = pd.DataFrame({"時間": t.strftime("%Y-%m-%d %H:%M:%S"),
                      "FIC101": (150 + 3 * (lat[:, 0] + 0.3 * rng.normal(size=N))).round(4),
                      "TI205": (80 + lat[:, 1] + 0.3 * rng.normal(size=N)).round(4),
                      "FI503": (120 + 2.5 * (lat[:, 0] + lat[:, 1] + 0.3 * rng.normal(size=N))).round(4),
                      "HV900": K, "產品": "A", "機台": "L1", "模式": "steady", "批次": "C1"})
feats = ["FIC101", "TI205", "FI503", "HV900"]
mapping = dict(timestamp="時間", features=feats, timezone="Asia/Taipei", machine_column="機台", product_column="產品",
               machine=None, product=None, mode_column="模式", campaign_column="批次", mode=None, y_column=None,
               units={"FIC101": "kg/h", "TI205": "C", "FI503": "kg/h", "HV900": "%"}, sample_seconds=60,
               invalid_codes={c: [] for c in feats})
ws, md = os.environ["HEALTH_INDEX_DATA_DIR"], os.environ["HEALTH_INDEX_MODELS_DIR"]
reg = os.path.join(md, "registry.json")
store = DataWorkspace(ws)
rec = store.create_snapshot(store.upload("valve.csv", frame.to_csv(index=False).encode("utf-8"))["id"], mapping,
                            title="閥位測試")
at = "2026-10-14T10:00:00+08:00"
p = demo.create_process(reg, display_name="閥位測試線", dataset=wsd.dataset_name(rec["id"], 1), by="驗證者", at=at)
r = demo.build_model_for_process(reg, md, p["id"], golden=(0, G), window=60, by="驗證者", at=at,
                                 confirmation={"stable": True, "qualified": True, "actor": "驗證者", "note": "TF-1 行為驗證"})
assert r.get("saved"), r
demo.activate_model_for_process(reg, md, ws, r["model"]["id"], by="驗證者", at=at, acknowledge_unverified=True,
                                note="TF-1 行為驗證：自家資料沒有已知偏移可驗證")
assert monitor.run_once(md, ws).exit_code == 0
items = IncidentStore(os.path.join(md, "incidents.json")).list()
print("產線", p["id"], "待辦", [(i["id"], i.get("top_cause"), (i.get("direction") or {}).get("z")) for i in items])
```

3. 在 `<V>` 存啟動腳本 `verify_tf1_server.py`（不進版本控制）：

```python
"""TF-1 行為驗證用的啟動腳本（不進版本控制）。用法：python verify_tf1_server.py <隔離資料夾> <port>（先跑 verify_tf1_seed.py）。"""
import os
import sys

root, port = os.path.abspath(sys.argv[1]), int(sys.argv[2])
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(root, "ws")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(root, "models")
here = os.path.abspath(".")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    assert not os.path.abspath(os.environ[k]).startswith(os.path.join(here, "data")), (k, os.environ[k])
import health_index  # noqa: E402
from frontend import demo_app as ui  # noqa: E402

assert os.path.abspath(ui._DATA_DIR).startswith(root) and os.path.abspath(ui._MODELS_DIR).startswith(root)
print("health_index:", health_index.__file__, "frontend:", ui.__file__, "pid:", os.getpid(), flush=True)
ui.app.run(debug=False, port=port)
```

4. 在受驗的程式根目錄執行（`PYTHONPATH` 用下面的相對寫法即可；若改寫成絕對路徑，Git Bash 下要用 `D:/…` 這種 Windows 寫法，`/d/…` 會讓 Python 找不到、退回 venv 裡的 editable 安裝——撰寫時碰到過。看啟動腳本印出的 `health_index:`、`frontend:` 路徑確認載入的是受驗的程式）：
   - `PYTHONPATH="src;." .venv/Scripts/python.exe <V>/verify_tf1_seed.py <V>` → 印出 `待辦 [('INC-0001', 'HV900', 300000000.0)]`（撰寫時實測；z 本身不變）。
   - `PYTHONPATH="src;." .venv/Scripts/python.exe <V>/verify_tf1_server.py <V> 8320`，背景執行、記下印出的 pid（也用 `netstat -ano | grep :8320` 核對）。結束時**只停這個 PID**。
5. 瀏覽器開 `http://127.0.0.1:8320/`。這個頁面有 pattern id，某些自動化工具的無障礙樹會報錯（17a 規格 §7.1 記過，撰寫時也碰到），請用 `document.querySelector(...)` 或手動點選；點時間線上的點也可以在主控台用 `dash_clientside.set_props("timeline", {clickData: {points: [{curveNumber: 0, pointNumber: i, pointIndex: i, x: t.x[i], y: t.y[i], customdata: t.customdata[i]}]}})`（`t` 是 `document.querySelector('#timeline .js-plotly-plot').data[0]`；撰寫時在 Dash 4.4.1 實測可用）。

### 7.2 操作路徑與預期

1. 首頁「閥位測試線」那一列按「查看製程與異常」→ 產線頁。往下到「完整趨勢與逐段證據」，等時間線出來（50 個點：第 1～40 個綠、第 41 個黃〔2026-09-02 16:00〕、第 42～50 個紅；撰寫時實測，與 `demo.window_detail` 逐段算的「觸發與否」50 段全部一致）。
2. **點一個綠點**（例如第 1 個，2026-09-01 00:00）。**預期**「點選時間窗詳情」（`window-detail`）全文（撰寫時實測；粗體那一句是修訂後的字，修訂時沒在瀏覽器重看）：
   > 閥位測試線 · 2026-09-01 00:00～00:59（台灣時間）這一段／X 未觸發；品質尚無法判斷／補足有效品質量測後重新判讀；先追蹤製程趨勢。／製程參數：未觸發；適用域可信度 0.956（低值須先確認外推風險）／品質尚無法判斷／此模型沒有可用的品質軟量測。／**這一段的製程參數沒有觸發，不列參數排行；要看是哪些參數偏了，請點時間線上黃色或紅色的點（有觸發的時段）。**／模型版本：2026-10-14T10:00:00+08:00／展開上方「判讀顯示與門檻試算（選用）」，選「工程師指標」可看完整數字與參數排行。

   沒有「優先核對」「偏高偏低」「異常在於」「關係改變」「最嚴重」，沒有趨勢圖。（改之前的樣子：同一格有「優先核對的製程參數：…」、偏高偏低一句與一張標「最嚴重的一段」的圖。）
3. **點一個紅點**（例如第 46 個，2026-09-02 21:00）。**預期**：「優先核對的製程參數：HV900」；「**偏高偏低：HV900 高於正常（這段平均 2.8000 %，正常約 2.5000 %；正常期間幾乎不變動，無法換算成幾個正常波動）**」（撰寫時實測）；一張圖，**照舊**標題「HV900 在異常前後的數值」、淡紅底「最嚴重的一段」、圖下說明「顯示最嚴重那一段的前後各 10 段。…」（觸發段的趨勢圖本批不改，§1 不做表）。整塊沒有「約 300000000.0」。（改之前：「HV900 約高於正常 300000000.0 個波動（…）」。）
4. 展開「判讀顯示與門檻試算（選用）」選「工程師指標」，再點同一個綠點 → 工程師視圖**照舊**（有「RBC 肇因排行 (top5)」與各層表格；本批不改）。
5. 上方「待辦」分頁 → INC-0001 卡片的「**偏高偏低：HV900 高於正常（這段平均 2.8000 %，正常約 2.5000 %；正常期間幾乎不變動，無法換算成幾個正常波動）**」。
6. 卡片「查看異常證據」→ 主因卡「主因參數：HV900　可請工程師設定位號對照」＋「**偏高：這段平均 2.8000 %，正常約 2.5000 %，高了 0.3000 %（正常期間幾乎不變動，無法換算成幾個正常波動）**」；趨勢圖**照舊**標題「HV900 在異常前後的數值」、淡紅底「最嚴重的一段」、說明「顯示最嚴重那一段的前後各 10 段。…」。
7. （選做，撰寫時沒走）資料管理用原模型檢查同一份資料版本 → 檢查報告選一個持續觸發的時段 → 主因卡同第 6 步的「偏高：…（正常期間幾乎不變動，無法換算成幾個正常波動）」；選一個沒觸發的時段 → 照舊只有判定與「這個時段沒有觸發，不計算參數排行…」（13a 原有）。
8. 停伺服器（只停自己的 PID）；確認 `data/workspace/catalog.sqlite3` sha256 不變、`data/models` 不存在。

---

## 8. 文件

順序：§8.1 手冊 →（§8.2 指南，有條件）→ §8.3 devlog 與 devlog 索引 → §8.4 重產文件索引 → 第 1 個 commit → §8.5 交接檔 → 第 2 個 commit（§8.6）。

### 8.1 操作手冊 `docs/operator_manual.html`（第 1 個 commit）

兩處，各加一句（只加這兩句，其他不動；兩句都不含 `test_line_page_l1.py::_BANNED` 的字）：

1. 「對照異常發生的時間與證據」那一步：在「…再點選時間線上的點，查看偏移參數、預測品質 Ŷ 與實際量測 Y。」之後、「歷史資料不能當成目前的現場狀態。」之前加：
   > 點到綠色的點（製程參數沒有觸發）時只顯示判定，不列參數排行；要看是哪些參數偏了，請點黃色或紅色的點。
2. 「進入「告警待辦」，認領自己的待辦」那一步：「證據面板最上方是<b>主因參數</b>：偏高或偏低、這段平均與正常值差多少、約幾個正常波動；」改成「…、約幾個正常波動（這個參數在正常期間完全沒動時，寫「正常期間幾乎不變動，無法換算成幾個正常波動」）；」（只在「約幾個正常波動」與「；」之間插入括號）。

### 8.2 試用指南 `docs/guides/restricted_network_trial.md`（給實作者的待辦；**有條件**）

撰寫與修訂時這份指南都有另一位代理未 commit 的改動（行號一直在變）。指南 1.3 節開頭寫明「做好後交新版（檢查點 2）時，本指南會一起更新」。動工時先 `git status --short docs/guides/restricted_network_trial.md`：

- **有別人未 commit 的改動** → **不要改這個檔**。照下面「怎麼找」在當時的指南全文搜尋，把命中的每一處（含下列七處）原樣寫進 devlog「已知限制／留給檢查點 1 指南更新」，並在 `progress_log.md` 那一列註明「指南待檢查點 1 同步（TF-1，共 N 處）」（N 填實際找到的處數）。
- **乾淨** → 在第 1 個 commit 一起改命中的每一處。

**怎麼找（不寫死行號、不寫死處數、不照抄整句）**：那位代理一直在改這份指南（修訂期間「預計在第一段修正」已改成「預計下一版修正」、行號移了二三十行），所以下面只給**定位用的關鍵字**與**要改成什麼**。在指南全文搜尋「1.3 第 11」「1.3 第 12」「第 11～13 條」「第 11 條」「第 12 條」「最嚴重的一段」「10 億」「沒觸發」「約幾個正常波動」。命中的地方如果在講 TF-1 修的兩件事（點沒觸發的段寫得像有問題；正常期間不動的參數寫約 10 億），就照下面更新；只講卡值（1.3 第 13 條）或別的批的命中**不要動**。

**修訂時找到的七處**（括號裡是修訂當下的大約行號，只供參考）：

1. 「先看這裡」的**判讀結果**那一條（含「點沒觸發的時段，畫面也寫得像有問題（1.3 第 11～13 條）」；約 L59）：這句把 11～13 條合寫，第 13 條是卡值、不屬 TF-1。只改 TF-1 那一半：拿掉「點沒觸發的時段，畫面也寫得像有問題」，卡值那一半與它的「預計…修正」保留，括號改成「（1.3 第 13 條）」；句尾加「點沒觸發的時段寫得像有問題、「約 10 億個正常波動」兩件已修正（TF-1，1.3 第 11、12 條）。」
2. 1.3 第 11 條（標題「**點沒觸發（綠色）的時段，也寫得像有問題**」；約 L245）：「之後：…」那一行改成「之後：已修正（TF-1）：點綠色的段只顯示判定，不列參數排行。」；「避開：…」那一行刪掉；「看到：…」那一行開頭加「（TF-1 之前）」。
3. 1.3 第 12 條（標題「**正常期間完全不動的參數，寫成「約 10 億個正常波動」**」；約 L249）：「之後：…」那一行改成「之後：已修正（TF-1）：畫面改寫「正常期間幾乎不變動，無法換算成幾個正常波動」。建模時仍建議不要選一直不變的參數：之後它只要一動就幾乎一定會告警。」；「避開：…」那一行保留。
4. 6.1 節「點時間線上的點：看那一段的主因參數、偏高還是偏低、比正常高多少（約幾個正常波動）、這個參數前後的趨勢。」（約 L919）整句改成「點時間線上黃色或紅色的點（有觸發的時段）：看那一段優先核對的參數、偏高還是偏低、比正常高多少（約幾個正常波動；正常期間完全沒動的參數寫「正常期間幾乎不變動，無法換算成幾個正常波動」）、這個參數前後的趨勢。點綠色的點只顯示判定，不列參數排行。」
5. 同一處往下兩行，「但點**綠色（沒觸發）**的點時，畫面也會寫「關係改變」「最嚴重的一段」，不代表那段有問題（1.3 第 11 條；…）」（約 L921）→ **整句刪掉**（第 4 處已寫「點綠色的點只顯示判定」）。它前一行「淡色帶是…會寫「關係改變」——這正是本系統要抓的隱性偏移。」不動。
6. 第 9 章「正常期間幾乎不變動的參數，證據面板的「約 N 個正常波動」可能出現極大的數字（例如約 10 億）：…（…1.3 第 12 條）。」（約 L1277）整條改成「正常期間完全沒動的參數，畫面寫「正常期間幾乎不變動，無法換算成幾個正常波動」（TF-1 起）；只跳過一兩次的參數仍可能寫出很大的「約 N 個正常波動」。建模時盡量不要選這類參數；它也可能是儀表卡住。」
7. 第 9 章緊接的「點沒觸發的時段，畫面也寫「關係改變」「最嚴重的一段」（…1.3 第 11 條）。」（約 L1278）→ **整條刪掉**。下一條「還沒有卡值檢查…（…1.3 第 13 條）」不動。

以上各處若已被那位代理改成別的寫法：照它的寫法只更新「已修正（TF-1）」的狀態，不重寫整段；devlog 寫明。點**觸發**的段時趨勢圖仍寫「最嚴重的一段」（§1 不做表），指南不用為它加說明。

### 8.3 devlog `docs/devlog/<實作當天>.md` 一節與 devlog 索引（第 1 個 commit）

當天的檔已存在 → 檔尾加一節 `# TF-1 下鑽說法照實（試用優先 A 第一段第 1 步）`；不存在 → 新建，第一行 `# <日期> — 下鑽說法照實（TF-1）`，空一行後寫「設計：docs/handoff/trial_first_plan.md §3.2；規格 docs/handoff/specs/TF-1.md。」。小節「做了什麼／與規格不同之處／驗證／已知限制」，重點（照實寫）：

- 做了什麼：製程參數沒觸發的段，一般檢視不列參數排行、不畫主因趨勢，改寫一句「這一段的製程參數沒有觸發…」；觸發的段說法不動；正常期間不動的參數改寫「正常期間幾乎不變動，無法換算成幾個正常波動」（門檻 `normal_sd < 1e-8 × max(1, |正常平均|)`，理由一句）；z 與偵測不改。
- 測試：新增 2 條（各寫「既有測試沒有覆蓋這一點」）；既有測試不改（T-I2 一字不動、T-I1 不改的理由）。
- 與規格不同之處（若有）。
- 驗證：先紅 2 條、修正後全綠、受影響測試檔與通過數、全套通過數、mypy 淨新增 0、變異 M1–M15 結果、兩位獨立驗證者結論、行為驗證（port 8320）看到的文字。
- 已知限制：§1「不做」表中會影響試用者的六項（點觸發的段趨勢圖仍寫「最嚴重的一段」〔交 UI-W〕、化驗值已觸發而製程參數沒觸發的段不列排行〔照 P2〕、工程師視圖、沒觸發時的化驗值用語、只跳過一兩次的參數、L3 之前的舊待辦）；指南是否已同步（§8.2）；本批新字串列入 G5a 盤點（本節最後一段）。
- 使用者資料：sha256 不變、`data/models` 不存在。

**devlog 索引 `docs/devlog/README.md`**：照 `batch_protocol.md` §7（每日一列、手改彙總標題）。

**G5a 盤點**：devlog 列出下列字串，註明「交 UI-G5a 盤點」：
- 本批新增的畫面字串：`WINDOW_NOT_TRIGGERED`、`NEAR_CONSTANT_TEXT`、§3.2 表的兩個句型。
- **同義、字面不同的兩句**：產線頁 `wb.WINDOW_NOT_TRIGGERED`（「這一段的製程參數沒有觸發，不列參數排行；…請點時間線上黃色或紅色的點…」）與 13a 檢查報告 `frontend/data_workspace.py` `report_window_view` 的行內句子（「這個時段沒有觸發，不計算參數排行；…請選觸發的時段（圖上的紅點）。」，T-PR4 鎖住）。不同的理由見 §3.3 D2；要不要統一由 G5a 決定（統一時要改 `data_workspace.py` 與 T-PR4）。
- `direction_text` 與 `direction_detail` 的「未宣告單位」位置不同（既有寫法，§3.2 表後一段）。
- 產線頁點觸發的段，趨勢圖仍寫「最嚴重的一段」「在異常前後」（G4b §8-8 (a)，交 UI-W；G5a 改字時一併看）。

### 8.4 重產文件索引（§8.1、§8.3 都寫完之後、第 1 個 commit 之前）

照 `batch_protocol.md` §7（P3-9-1 起）：`.venv/Scripts/python.exe tools/build_docs_index.py`，再跑一次加 `--check` 確認通過。`git diff --check` 乾淨；`git status --short` 屬於本批的只有 §8.6 第 1 個 commit 列的檔（工作樹裡其他人的未 commit 檔不算、不要動）。

### 8.5 交接檔（第 2 個 commit）

下面的 `<第 1 個 commit 短雜湊>` 在第 1 個 commit 之後填實際值（7 碼），不得留佔位字串。這些檔撰寫時都有別的代理在改：動工時先看它們的狀態，已有 TF-1 的列就改那一列，沒有就照當時的格式加；不要動別人的段落。

- `docs/handoff/README.md` §2.2 的狀態表：TF-1 那一列狀態改 `✅ <第 1 個 commit 短雜湊>`。**§2.2 沒有 TF-1 列**時（照 §3.0 第 0 步，這種情況應該是 §0.2 暫行規則已刪、或使用者已同意動工）：照表頭加一列（順序欄寫「試用優先 A 第一段第 1 步」、批寫「TF-1」、範圍一句、設計寫「**規格 specs/TF-1.md**」、等裁決寫「—」、狀態 `✅ <短雜湊>`），不要動別人的列，並在 `progress_log.md` 那一列註明「README §2.2 原無 TF-1 列，照表頭補」。
- `docs/handoff/progress_log.md` 表格第一列之前加一列：`| <日期> | Codex（或 Claude） | TF-1 下鑽說法照實 | <第 1 個 commit 短雜湊> | <全套 pytest 通過數> | 新增 2 條、既有測試不改；<獨立複審結論一句>；<指南已同步／待檢查點 1> |`。
- `docs/handoff/checkpoint.md`：改寫成「TF-1 完成（<短雜湊>），下一批 TF-2」（格式照現有內容）。
- `docs/handoff/post_p2_plan.md`「P1 留下、尚未排批的小問題」：「另 UI-L3 收尾發現：正常基準期間完全不變動的參數…並補測試。」那一句後加「→ **TF-1 已處理**（commit `<短雜湊>`）。」；「(1) 產線頁點時間線上**沒觸發**的時段下鑽時…要一起改測試）」那一項後加「→ **TF-1 已處理沒觸發的段**（commit `<短雜湊>`；不列排行。點觸發的段趨勢圖仍寫「最嚴重的一段」，照 G4b §8-8 (a) 交 UI-W）。」；「(2) `demo.window_detail` 欄名衝突」不動。
- `docs/handoff/designs/p1/uiflow_G4b_design.md` §8-8 末尾加一句「→ (b) 已由 TF-1（commit `<短雜湊>`）處理：沒觸發的段不列排行、不畫主因趨勢。(a) 觸發段改用 `picked` 仍留 UI-W（改時連同 T-I2 一起改，並補說明句的斷言）。」
- `docs/handoff/specs/README.md` 狀態表：TF-1 那一列「審查」欄最後加「；已實作 `<短雜湊>`」；沒有這一列就照表頭加一列 `| TF-1 下鑽說法照實 | [TF-1.md](TF-1.md) | 08e58da（修訂時 63e27e0，程式相同） | 2 位獨立審查＋修訂；已實作 <短雜湊> |`。

### 8.6 兩個 commit（前例 17a：`08e58da` 之後接交接同步）

**第 1 個 commit**（程式、測試、產品文件）：`src/health_index/deploy/episodes.py`、`frontend/workbench.py`、`frontend/demo_app.py`、`tests/test_tf1_drilldown_wording.py`、`docs/operator_manual.html`、（§8.2 乾淨時）`docs/guides/restricted_network_trial.md`、`docs/devlog/<日期>.md`、`docs/devlog/README.md`、`docs/index.html`（＋工具改到、確有實質變動的分類 README）。`tests/test_line_page_l3.py` **不在**這個 commit（本批不改它）。
第一行：`fix(drilldown): 點沒觸發的時段不再寫成有問題、正常期間沒動的參數不再寫約 10 億個波動（TF-1）`
內文：依據（試用優先 A 第一段第 1 步、規格 specs/TF-1.md）；做了什麼（兩點＋觸發段不動）；與規格不同之處（若有）；驗證（先紅 2 條、pytest 全套通過數、mypy 淨新增 0、變異 M1–M15、行為驗證 port 8320）；已知限制一兩句；最後一行照 `batch_protocol.md` §7（P3-9-2 未做時是「未 [verified]：專案型別關卡基線本身不是綠的」）。

**第 2 個 commit**（緊接著，交接同步）：§8.5 的檔。第一行：`docs(handoff): 進度同步——TF-1 完成（<第 1 個 commit 短雜湊>），下一批 TF-2`。

不要 `--amend`；兩個 commit 都不上傳（使用者 2026-10-14：只存本機）。

---

## 9. 風險與禁止事項

- **不改**：偵測器數學（`src/health_index/detectors/`，特別是 `mspc.py` 的 `+ 1e-9`）、`health.py`、z 的算法與存法（`direction_of` 不動）、告警與開待辦的判斷、`demo.window_detail`、`monitor.py`、`events.py`、`fleet.py`、`frontend/data_workspace.py`、`demo_app._evidence_trend`、`tests/test_line_page_l3.py`；§4 列的字面；callback 的 Input／Output／State。
- **一般情況的句子必須逐字不變**：`direction_text`、`direction_detail` 只在 `near_constant` 為真時換說法（既有測試 I19、T-I1、`test_line_page_l3.py:446–453/523–524`、`test_line_page_l1.py:392` 會抓到誤改）。
- `near_constant` 只看 `has_values` 的紀錄；**不要**用 |z| 很大來猜（L3 之前的舊紀錄沒有 `normal_sd`，不猜，Rule 12）。門檻常數只有一個 `_NEAR_CONSTANT_RATIO`，`max(1.0, …)` 不能拿掉，不要另加絕對門檻或改成相等比較（§2.2 表、M6–M8、M14）。
- 產線頁沒觸發的判斷**只用 `d["alarm"]`**（與同一張卡的「製程參數：已觸發／未觸發」同一個來源），不要改用時間線點的顏色或 `pts` 裡的欄位，否則同一張卡會自相矛盾。也**不要**為「化驗值已觸發、製程參數沒觸發」另加分支（§1 不做表；句子的主詞「製程參數」已讓它不矛盾）。
- **不要做 picked**：觸發的段趨勢圖照舊（§1 不做表）；不傳 `picked`、不改 `_evidence_trend`、不改 T-I2。
- 不要順手改工程師視圖、`window_guidance` 的字、品質證據的字（Rule 3；交 G5a）。
- 新測試只 import §5.1 列的工具；不得 import `test_` 開頭的名稱；不得在 pytest 以外的腳本 import `tests/`（§7 的腳本只用 production 模組）。
- 任何會 import `frontend.demo_app` 的腳本先設 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 到暫存並 assert（§7 的腳本已含）；伺服器用 port 8320、只停自己的 PID；不碰 `data/`。
- **卡值檢查 R1.1.1.2-a（後做）要對齊本批**：它會改 `demo.window_detail`（加 `validity`、`stored`）與產線頁下鑽說明；`_detail` 一般檢視的「沒觸發不列排行」要保留；它若在下鑽加「儀表卡住」的說明，放在判定之後、不要被 `triggered` 分支吃掉（無法判讀／儀表問題的段不是「沒觸發」）。正常期間不動的參數本身可能就是卡值的例子，`NEAR_CONSTANT_TEXT` 只描述數字、不判斷原因，兩者不衝突。
- 容易做錯：`_text` 會把 `html.P` 的文字串在一起，T-TF1-1 的「主因」「異常在於」禁字要確認沒有出現在其他固定文字裡（修訂時確認：沒觸發的一般檢視全文沒有這兩組字，T-TF1-1 修正後綠）。

---

## 10. 不確定處

1. **型別比對淨新增 0**（NOT VERIFIED：撰寫與修訂時都沒跑 mypy，型別工具在 `data/` 底下，撰寫者不碰 `data/`）。新函式有型別說明，其他改動沿用無型別說明的周邊寫法；有新增錯誤照 `batch_protocol.md` §4 修到 0。
2. **全套測試**（NOT VERIFIED：撰寫時只跑了 §3.5 第 2 點的 13 個受影響檔，337 條全綠；修訂後〔沒有 picked、句子改主詞、T-TF1-2 加 0.0〕在複本重跑同 13 檔，337 條全綠〔另加 1 條確認載入複本的探針〕，約 5 分 20 秒）。全套若有別的既有測試因本批變紅：停下回報，不改期望值（§6）。
3. **即時資料流線的一般檢視**：程式走同一段（`_detail` 的 `live` 分支只決定讀哪份資料），但撰寫時只在沒綁資料來源的線上點過（NOT VERIFIED 於瀏覽器）。行為驗證者若時間允許，可用 `test_monitor_stream.py` 的情境另驗；不需要使用者決定。
4. **門檻 `1e-8 × max(1, |正常平均|)` 在真實資料上**：捨入誤差的上界是在這台電腦 numpy 2.2.6、最多 10 萬列量的（§2.2 表）；真實資料多常出現「只跳過一兩次」的參數（照舊寫很大的 N）沒有驗證；反方向，平均很大、真的在動但波動小於平均一億分之一的儀表（例如平均 101325、波動 0.001 以下）會被說成「正常期間幾乎不變動」，撰寫者判斷現場儀表沒有這種解析度，也沒有驗證（兩者都 NOT VERIFIED）。檢查點 1 走查的髒資料（兩位小數量化）若撞到，記下實際數字，另開題問使用者，不在本批擴大範圍。
5. **時間線點的顏色與 `d["alarm"]` 不一致**：點的顏色來自那次評分存的 `raw_alarm`，下鑽是當下重算。同一個模型、同一份資料時兩者相同（撰寫時 §7 的 50 段逐一相符）；即時線換過模型等情況可能不同（NOT VERIFIED）。不一致時這張卡的「製程參數：未觸發」與點的顏色本來就會不同（本批之前就是這樣），本批只是讓「不列排行」跟著卡上的判定走。看到時記進 devlog，交 UI-W。
6. **TEP 示範資料**（UI-L3 收尾最早發現「約 10 億」的地方，推測是 TEP 有幾個操作變數在正常時不動）：撰寫時沒用 TEP 重跑（NOT VERIFIED，撰寫者不碰 `data/`）。T-TF1-2 用真的偵測器與 §7 的自家資料已重現並驗證修正。
7. **`dash_clientside.set_props` 觸發時間線點擊**：撰寫時在 Dash 4.4.1、port 8320 實測可用（VERIFIED）。之後升級 Dash 做不到時改用手動點選，devlog 寫明；不要為了驗證去改程式。
8. **另外幾位代理同時在改的交接檔與指南**：§8.2、§8.5 寫的是修訂當下的段落；指南在修訂期間就改過字（「預計在第一段修正」→「預計下一版修正」），所以 §8.2 只給關鍵字。動工時以當時內容為準，只改 TF-1 自己的狀態，不動別人的段落。
9. **化驗值已觸發、製程參數沒觸發的段**（§1 不做表）：修訂時只用探針（把 `soft_sensor` 改成 `y_flagged=True`）看過全文；真實資料多常遇到 NOT VERIFIED。試用範圍只做製程參數，這只影響有化驗值模型的線。
10. **修訂後第 2、3 步的畫面**（§7）：沒在瀏覽器重走（NOT VERIFIED 於瀏覽器），由行為驗證者確認。

---

## 11. 審查紀錄

2 位獨立審查者（下稱 A、B；都在暫存複本實跑，沒有接觸撰寫過程）與提案修正者（P）的意見，逐條處理見 §12。衝突擇一說明（Rule 7）。

**撰寫者的選擇與修訂後的狀態**：

| # | 選擇 | 理由 | 在哪 |
|---|---|---|---|
| D1 | 沒觸發的判斷用 `d["alarm"]`，仍呼叫 `window_detail`（不比照 13a「不讀資料、不載模型」） | 同一張卡的「已觸發／未觸發」就是它；成本不變；改成不算要動 callback 的資料來源，超出 Rule 2 | §2.1、§3.4、§9 |
| D2 | 說明寫「這一段的**製程參數**沒有觸發，**不列**參數排行」與「黃色或紅色的點」（與提案的「這個時段沒有觸發，不計算參數排行」「紅點」不同，也不共用常數）。**修訂**：加主詞「製程參數」（A5、B2） | 產線頁其實有算（工程師視圖還看得到排行），寫「不計算」不實；「這一段」對齊產線頁卡片標題；產線頁圖例是黃＝單次超標、紅＝持續告警，兩種都是觸發；13a 那句是 `data_workspace.py` 裡的行內 f-string，共用要改本批不動的檔（T-PR4 也鎖著它）；主詞「製程參數」讓化驗值已觸發的段不自相矛盾。兩句同義、字面不同，交 G5a 盤點 | §3.3、§8.3 |
| D3 | 沒觸發時連「偏高偏低」與趨勢圖一起拿掉，只留判定、品質證據、模型版本、工程師視圖指路 | 偏高偏低那一句在 \|z\|<1 時就是「關係改變」；趨勢圖畫的是排行第一的參數，同樣把健康講成有問題（13a T-M1 同一個結論） | §3.4 |
| D4 | **（修訂：作廢）** 第一版要讓點觸發的段改 `picked=True`、說明沿用 `_dw.WINDOW_TREND_NOTE`、改 T-I2 期望值。**修訂後：不做 picked**，T-I2 一字不動，觸發段的「最嚴重的一段」交 UI-W | 擇 A1 的 (A)、不採 B1 的 (c)：使用者裁決 (2)「照提案」；`trial_first_plan.md` §3.2 TF-1 列「已觸發時段的說法不動」；提案 §6 第 7 點與 P2 的限制「T-I2 只換點段下鑽的圖註常數、另外兩支不動，做不到就拿掉 picked」——在限制內，說明句的變異沒有測試抓得到（A1、B1 都實測），要抓到就得多加斷言（B1 的 (c)），這已不是「只換常數」；Rule 2、3、9 | §1、§3.4、§6、§9 |
| D5 | X2 改在 `episodes.direction_text`（deploy 層，存檔與顯示同一個來源）＋`wb.direction_detail`；`wb.direction_line` 程式不改 | 提案 §6 第 7 點寫「改 `direction_line`」，但它只是轉呼叫 `direction_text`；改源頭讓新開待辦存的句子、待辦卡、告警列、點段下鑽、主因卡、檢查報告一致。不碰偵測器；舊紀錄那兩個 return 不動（P5） | §3.2、§3.3 |
| D6 | 門檻 `normal_sd < 1e-8 × max(1, \|normal_mean\|)` | 實測捨入誤差（§2.2 表）：相等比較、固定 1e-8、純相對三種都會漏；這個門檻比下限大 10 倍、比捨入誤差大 4000 倍以上。代價：平均很大的參數，波動要小於平均的一億分之一才算「不變動」——平均 101325、波動 0.05 時，波動仍是門檻的約 50 倍（測試的反向例）；更細的儀表（例如平均 101325、波動 0.001 以下）會被當成不變動，撰寫者判斷現場儀表沒有這種解析度（NOT VERIFIED，§10-4）。**修訂**：T-TF1-2 加正常平均＝0，`max(1, …)` 才有測試守住（A2，M14） | §2.2、§3.2、M6–M8、M14 |
| D7 | 新句型拿掉「約」與數字：「HV900 高於正常（…；正常期間幾乎不變動，無法換算成幾個正常波動）」；偏高偏低仍依 z 正負 | 不改判斷；「約高於正常」的「約」是修飾數字的 | §3.2 |
| D8 | L3 之前的舊待辦不判斷（沒有 `normal_sd`） | 不猜（Rule 12） | §1、§3.2 |
| D9 | 「只跳過一兩次」的參數照舊 | 它的正常波動是真的；擴大要另訂規則、問使用者 | §1、§10-4 |
| D10 | 工程師視圖、沒觸發時的化驗值用語不改 | Rule 3；交 G5a | §1 |
| D11 | 測試：新寫 2 條；**既有測試一條都不改**（修訂：T-I2 不再改） | §5.1 的重複判斷；提案「TF-1 只新增兩個分支的測試」 | §5、§6 |
| D12 | 13a 設計 §8-15 欄名衝突不收 | 不在 TF-1 的範圍 | §1 |
| D13 | 指南有條件修改（有人在改就留給檢查點 1）；**修訂**：改用關鍵字搜尋定位，列出七處 | 使用者指示：指南由另一位代理在改；修訂期間指南字句已變過 | §8.2 |
| D14 | 兩個 commit（程式＋產品文件、交接同步） | 前例 17a；交接檔要寫第 1 個 commit 的雜湊 | §8.6 |
| D15 | **（修訂新增）** 化驗值已觸發、製程參數沒觸發的段：不另加分支，只靠句子的主詞 | Y→X 歸因照 P2（使用者裁決 (1)）；加分支會讓 Codex 各自發揮（A5） | §1、§3.3、§9 |

---

## 12. 審查處理表

A＝審查者 A（9 點）、B＝審查者 B（7 點）、P＝提案修正者（6 點），共 22 點。「採用」＝已改進正文；「不採用」寫理由。修訂後在暫存複本（`63e27e0` 的 `src`／`frontend`／`tests`，程式＝`08e58da`）重跑：新測試先紅 2 條（紅在 §3.1 寫的那兩條）、修正後 23 passed；13 個受影響檔 337 passed；變異 M1–M15 全被抓到；化驗值已觸發的探針全文見 §3.3。

| # | 嚴重度 | 意見（摘要） | 查證 | 處理 | 改了哪裡 |
|---|---|---|---|---|---|
| A1 | must | picked 寫法與 T-I2 限制衝突；規格與計畫互相矛盾 | 屬實：`trial_first_plan.md` L171「已觸發時段的說法不動」、L494 只准換點段下鑽的圖註常數；第一版 §6 多鎖了待辦兩支與點段下鑽 4 條 | **採用 (A)：拿掉 picked**（理由見 §11 D4）。§3.4(2) 改成「不改 `_evidence_trend`」；§6 改成「沒有要改的既有測試」，T-I2 一字不動；第一版 M4–M6 刪除；§7.2 第 3 步改回照舊的圖；§8.1 第 1 句拿掉趨勢圖那半句；§8.2 第 4 處拿掉「在這一段前後」；§8.3 G5a 清單拿掉 13a 的 picked 字串；G4b §8-8 (a) 交 UI-W | 檔頭、§0、§1、§2.1、§2.4、§3.0、§3.1、§3.4、§5.1、§5.2、§5.4、§6、§7、§8、§9、§11 D4 |
| A2 | should | 拿掉 `max(1, …)` 的變異存活 | 屬實（審查者實測：沒有 0.0 時這個變異 1 passed）；修訂後加 0.0，在複本實跑 M14 被抓到 | **採用**：T-TF1-2 的 level 加 `0.0`（放在最後，不改前三個 level 用到的亂數順序）；§5.4 補 M14 | §5.2、§5.3、§5.4、§9 |
| A3 | should | 沒觸發的說法沒回應「沿用 13a 字面或共用常數」 | 屬實：13a 那句是 `data_workspace.py` `report_window_view` 的行內 f-string（不是常數）；產線頁卡片標題是「…這一段」；13a 報告的圖點只有紅、藍兩色（`data_workspace.py` 的 `report_view`） | **採用（補理由）**；對提案的建議本身是**不採用**（見 P4） | §3.3、§11 D2 |
| A4 | should | T-TF1-1 禁字缺「異常在於」 | 屬實（T-PR4(b) 有、規格沒有） | **採用**：禁字加「異常在於」（放在「優先核對」之後，未改程式時仍先紅在「優先核對」，已實跑確認） | §5.2、§5.3、§7.2 |
| A5 | should | 化驗值旗標觸發、X 沒觸發時同一張卡自相矛盾 | 屬實（`window_guidance` 先看 `y_flagged`；`point_colors` 只看 X）；修訂時探針重現 | **採用（只改字、不加分支）**：句子改成「這一段的**製程參數**沒有觸發…」；§1 不做表加一列（Y→X 歸因照 P2）；M15 守住主詞 | §1、§3.3、§5.3、§5.4、§7.2、§9、§11 D15 |
| A6 | should | §8.2 試用指南的修改清單不完整 | 屬實；修訂時再查，指南已在變（「預計下一版修正」、行號移動） | **採用**：改成關鍵字搜尋定位、列出七處（含 L58 只改 11、12 那一半），不照抄整句 | §8.2、§10-8 |
| A7 | should | 動工閘門：README §0.2 暫行規則規格沒提 | 屬實（README §0.2、§2.2 表頭；§2.2 與 specs/README 都沒有 TF-1 列） | **採用**：§3.0 加第 0 步；§8.5 寫明 §2.2 沒有 TF-1 列時照表頭補 | §0、§3.0、§8.5 |
| A8 | minor | 兩個函式的「未宣告單位」位置不同 | 屬實；一般情況本來就不同（既有寫法） | **採用**：§3.2 表補 `unit=""` 沒動那一格，註明沿用既有寫法、交 G5a | §3.2、§8.3 |
| A9 | minor | 引用核對大致都對；`:443–453` 實為 `:446–453`；任務說明的 HEAD 寫法過時 | 屬實（修訂時 HEAD 已是 `63e27e0`，只改文件） | **採用**：更正行號；§0 補修訂時的 HEAD | §0、§2.4、§9 |
| B1 | should | T-I2 改法超出限制，而且「多鎖待辦面板是為了抓 M6」的理由不成立；建議 (c)：只換常數＋點段下鑽多一條「最嚴重」不在 | 屬實（原斷言本來就抓得到 M6）。(c) 能抓到 M4–M6，但多一條斷言已不是「只換常數」 | **不採用 (c)，改採 A1 的 (A)**（Rule 7 擇一）：理由見 §11 D4。T-I2 一字不動，第一版 §6 的錯誤理由隨之刪除 | 同 A1 |
| B2 | should | 化驗值已觸發、製程參數沒觸發的段，新句子與同一張卡矛盾 | 同 A5 | **採用**（與 A5 合併處理）；句子用「這一段的製程參數沒有觸發…」（與 B2 建議的「製程參數這一段沒有觸發…」同義，語序較順） | 同 A5 |
| B3 | should | 試用指南要同步的地方漏三處 | 同 A6 | **採用**（與 A6 合併處理） | §8.2 |
| B4 | minor | 沒觸發的句子和 13a 不同，要標「與提案不同」並交 G5a；禁字可補「異常在於」 | 屬實 | **採用**：§3.3 標「與提案不同（D2）」；§8.3 G5a 清單明寫兩處同義、字面不同；禁字已補（A4） | §3.3、§8.3 |
| B5 | minor | 引用的章節號過時（計畫 §3.1 → §3.2） | 屬實（計畫第 3 版 §3.1 是「交付 0」，TF-1 在 §3.2 第 1 列） | **採用**：§0、測試檔 docstring、devlog 範本全改 §3.2 | §0、§5.3、§8.3 |
| B6 | minor | 審查者自己留下的副作用：`D:\models`、`D:\ws`、`D:\tmp32ez1t95` | 不是施工圖的問題；修訂者只能改本檔，**沒有刪除也沒有碰這三個資料夾** | **轉交**：請使用者或主代理確認後手動刪除（不是 repo 的檔、不是使用者資料） | —（回報主代理） |
| B7 | minor | 已確認沒問題的部分（對帳用） | — | **不需修改**；其中 (6)「T-I2 的核心斷言沒動」在修訂後更強：T-I2 整條不動 | — |
| P1 | — | T-I2 對已觸發時段的核心斷言一字不改；第 2 版「T-I2 期望值要改」作廢 | 屬實 | **採用**：T-I2 一字不動（§6） | §2.4、§6 |
| P2 | — | 保留 picked 的話只准換點段下鑽的圖註常數，做不到就拿掉 picked | 屬實；在限制內「說明句」的變異抓不到（A1、B1 實測） | **採用「拿掉 picked」**（§11 D4） | 同 A1 |
| P3 | — | 只新增兩個分支的測試，各自「拿掉這個分支就紅」；沒觸發比照 13a 斷言樣式 | 屬實 | **採用**：只新增 T-TF1-1、T-TF1-2；拿掉沒觸發分支 → T-TF1-1 紅（M1–M3），拿掉近常數分支 → T-TF1-2 紅（M5、M9）；禁字含 13a 的四組（「主因」涵蓋「主因參數」） | §5.1、§5.2、§5.4 |
| P4 | — | 沒觸發的說法建議沿用 13a 字面或共用常數，不同要寫理由 | 13a 那句不是常數、在本批不動的 `data_workspace.py` 裡，且有 T-PR4 鎖字面 | **不採用**（寫理由）：「不計算」在產線頁不實、「紅點」漏掉黃點、共用要改本批不動的檔；「這一段」對齊產線頁標題；加主詞「製程參數」避免化驗值已觸發時矛盾。兩處同義句交 G5a 決定要不要統一 | §3.3、§8.3、§11 D2 |
| P5 | — | `direction_line` 被待辦證據共用，舊紀錄要相容；「舊紀錄那兩個 return 不動」符合 | 屬實（`near_constant` 對沒有 `has_values` 的紀錄回 False；T-TF1-2 鎖住） | **採用**（維持） | §3.2、§3.3、§11 D5 |
| P6 | — | 其他沒變：TF-1 排第一、半批～1 批；卡值批對齊 TF-1；指南第 11、12 條與 TF-1 範圍一致 | 屬實 | **採用**（維持）；§9 的卡值對齊一條拿掉 picked 的字樣 | §0、§9 |

**仍是 NOT VERIFIED 的**：型別比對淨新增 0（§10-1）；全套測試（§10-2）；即時資料流線的一般檢視（§10-3）；門檻在真實資料（§10-4）；點的顏色與重算不一致（§10-5）；TEP（§10-6）；化驗值已觸發的段在真實資料多常見（§10-9）；修訂後第 2、3 步的瀏覽器畫面（§10-10）。這些都不擋動工，由實作者與行為驗證者照各條處理。
