# W3b 建模與保存：第⑧關依時間驗證、第⑨關結果與保存模型（AF6 施工圖）：實作規格

> **依據 commit：`bd3834c`（AF5a）**（§0）。**狀態：第 2.1 版定稿（撰寫者 2026-11-04 改；主代理逐條核對後定稿）。** 第一版經 2 位獨立審查、第二版經同兩位複核（都判「小改後定稿」；審查 A 認為改完不必再派一輪完整複核），第 2.1 版照主代理的清單小改。Q1～Q7 都已擇定（§1.4），沒有待主代理擇定的題；要問使用者的一題見 §10。每一條清單項怎麼處理、各版差在哪，見 §13（13.1 第二版、13.2 第 2.1 版）。
>
> 撰寫者做了什麼、沒做什麼（Rule 12）：
> - **只改本檔**、`specs/README.md` 狀態表 W3b 那一列；第 2.1 版另照主代理清單在 `docs/handoff/designs/p2/design_final.md:787`（相容表「批次報告」列）加一句（Q7）。沒有改程式、測試、`data/`，沒有 commit、沒有啟動伺服器。
> - 第一版查程式行為的試算腳本在暫存區 `C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\cd1f6bee-613c-41b7-972a-cb69a4e9d69d\scratchpad\w3b\`（`probe_tep.py`、`probe_p2b1.py`、`probe_p2b1_mean.py`、`probe_predictable_grid.py`、`grid_out.json`）。第二版引用兩位審查的查證與模擬：審查 A（存檔與架構）`C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\cd1f6bee-613c-41b7-972a-cb69a4e9d69d\scratchpad\w3b_rA\`（`probe_lock.py`、`probe_json.py`）；審查 B（統計、驗證誠實度、畫面讀法）`C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\cd1f6bee-613c-41b7-972a-cb69a4e9d69d\scratchpad\w3b_rB\`（`rb_*.py` 與同名 `.json`）。腳本只 import repo 的程式（不 import `tests/`），`HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR` 指到暫存區、`PYTHONDONTWRITEBYTECODE=1`、沒用 `python -I`。數字都是**開發機、合成或示範資料上的**（§2.7、§2.8）；測試不得 import 這些腳本。第二版撰寫者只讀程式核對事實，沒有另跑試算。第 2.1 版另引用兩位複核的查證：審查 A `C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\cd1f6bee-613c-41b7-972a-cb69a4e9d69d\scratchpad\w3b_rA\r2\probe_storage_logs.py`（兩個鎖檔、備份與數檔的實測）、審查 B `C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\cd1f6bee-613c-41b7-972a-cb69a4e9d69d\scratchpad\w3b_rB\r2\`（`r2_trigger_v2.json`：照第二版規格重跑 P2-B1 判定式；`r2_g2_whiten.json`：白化讓卡 2 少判斷幾批）；撰寫者同樣沒有另跑試算。
> - `data/workspace/catalog.sqlite3` 的 sha256 修訂前後都是 `db4e8043…7967`；`data/models` 不存在。
> - 照做就好，不必自己重新決定做法。照做不下去（程式已變、規格有誤、NOT VERIFIED 的前提不成立）：**停下**，在 `docs/handoff/progress_log.md` 記原因並問使用者。

> **用語**：畫面與後端會顯示在畫面上的訊息，Y 一律寫「化驗值」（使用者 2026-10-31 裁決）；「量測」只留給儀表。G1／G2／G3、Ŷ、GSI、leverage、CV+、CP-band、T²、SPE 這些詞只能出現在摺起來的「工程細節」裡（設計 §2.8 審查 B S16）。程式識別字照現有的（`lab…`、`bw-…`）。

**交辦要求 → 本檔章節**：第⑧關做什麼、用哪些批、怎麼算、畫面原文＝§3.6；兩個基準都贏 10%、G2／G3 條件、G1 只在工程細節＝§3.2、§3.6、§3.7；覆蓋率＝§3.2、§3.6；「驗證期人工排除 N 批」「看過驗證成績後改過設定 K 次」＝§3.6、§4.6；模型在哪一關建＝§1.3 第 1 點、§3.5；第⑦關交給第⑧關的介面（不受 AF5b 影響）＝§2.5；保存格式、版本號與鎖、sha256、v1 舊檔、`model_id`＝§3.4、§3.9、§4；簡易設定的檔怎麼共存＝§4.5、Q2；`_batch_finish`、`advanced_snapshot`、`_ADVANCED_STATES`＝§3.10；不得改的＝§9；測試計畫與變異＝§5；既有測試要改的期望值＝§6；行為驗證＝§7；文件＝§8；NOT VERIFIED、要問使用者的與待主代理擇定＝§10、§1.4；P2-B1 觸發量測＝§3.12。章節順序照 `specs/README.md` 的固定章節，另加第 11 章（工作量）、第 12 章（給複核者）、第 13 章（處理紀錄）。

---

## 0. 依據

| 項目 | 內容 |
|---|---|
| 依據 commit | **`bd3834c`**（`feat(建模): 精靈第⑦關挑特徵最小版…（AF5a）`，分支 `fix/p0-2026-10`）。下文「檔案:行」都是這個 commit 的；一律以函式名定位，行號只幫忙找。 |
| 設計 | `docs/handoff/designs/analyst_flow/design_v1.md` 第四版：**§0.1 第 4 題**（G1 不在主畫面、收進工程細節、標「未校準，可能常誤報」；「AF6 改舊的 `result_summary` 時，歷史分析看舊報告的畫面一起變」）、**§0.2**（為準）、§2.0（第⑧⑨關與簡易設定共用 `_batch_finish`；AF3 註）、§2.5（驗證期人工排除「框選 a 批、Gold b 批」、看過驗證成績後改設定的次數）、**§2.7 整節**、**§2.8 整節**、§2.9 第 6 點（無效時寫無效）、§2.11（設定只增欄位、快取）、§4.2 的 2.0、2.7、2.8 列、「依時間驗證＋基準＋交錯並列」列與「第⑧關主畫面不含 G1」列、§5.1 AF6 列、§5.4 第 13 列（P2-B1 觸發）、§7.1 第 16 點（P2-B1 提前時要重核）。本檔用設計的節號。 |
| 施工圖 | `docs/handoff/specs/W3a.md` §4.8（`time_split`：`fingerprint` 不收 Gold、`stats`、`selected`，「看過成績後改特徵的次數要 W3b 另外數，或併進同一個指紋（待 W3b 定）」）、§4.9（`BatchRecipe`：「W3b／AF6 在同一個 dataclass 加 `selection`、`gold`、`model`、`labels`、`validation`」；`split` 欄寫「AF4 確認 Gold 後填」，實際沒填）、§4.10（不得改的字串）。 |
| 交接 | `docs/handoff/README.md` §2.2a 末段寫給 AF6 的每一項（AF3、AF4、AF5a 各自留給 AF6 的清單；本檔逐項處理，見 §1.1 末的對照表）。 |
| devlog | `docs/devlog/2026-11-01.md` AF3 節（主代理擇定第 1 點：⑧⑨先擋下）、`docs/devlog/2026-11-02.md`（AF4：分割在 Gold 之前、`bw-gold` 存分割與指紋、`selection`／`review` 不一致、`bw-stable`／`bw-qualified` 留成隱藏）、`docs/devlog/2026-11-03.md`（AF5a：第⑦關「建立模型」先留在第⑦關、`feature_select` 記採用組與成績、「✓ 可信帶：CV+…」那句留給 AF6）。 |
| 使用者裁決 | 2026-10-31：試點只試品質建模、畫面寫「化驗值」、第 4 題 (c) G1 收進工程細節、第 5 題 `coverage_floor` 只改顯示。2026-10-14 U9（P2-B1 的內容；`docs/design/user_choices.md`）。主代理 2026-11-01 擇定（F-65）：AF3～AF6 之間第⑧⑨關白話擋下，AF6 改成依時間自動用最後 2 成驗證、驗證完才能保存。 |
| 主代理擇定（2026-11-03 第一版審查後；2026-11-04 第二版複核後） | Q1 (a)、Q2 (a)、Q3 (a)、Q4 (a′)、Q5（照審查 B 必修 3）、Q6 (c)（§1.4）；兩位審查的必修全部照做、建議修照做或寫明不做的理由（§13.1）。第 2.1 版：Q7 定為 (a)，P2 的路照主代理清單的字寫進本檔與 P2 設計相容表；其餘照清單小改（§13.2）。 |
| 相依 | AF5a（`bd3834c`）、AF1（CV+ `fold_mode`、`coverage_floor`）、AF2（`time_split`、配方）、AF4（第⑥關確認結果 `bw-gold`）。**AF5b 還沒 commit**：本檔只讀 §2.5 表裡的鍵（`_MODEL_META[tok]['feature_select']` 的 `selected`、`scores`）。AF5b 在工作樹加的 `feature_select.adopted`、`groups`、`recommend`、元件 `bw-sel-group`、`adopted_features(…, group=None)`、config `recommend_rmse_frac`：**以 AF5b commit 後的程式為準，動工前照 `specs/README.md` 使用規則 2 核對**；§2.5 的鍵名或意義變了就停下回報。 |
| 修訂時的工作樹 | 修訂期間工作樹有主代理的 AF5b 擇定（`design_v1.md`、`decisions_log.md`）與 AF5b 實作中的改動（`frontend/batch_wizard.py`、`src/health_index/batch_avm/feature_select.py`、`src/health_index/config.py`、`tests/test_batch_wizard_lab.py`、`tests/test_feature_select.py`），都不是本檔改的、本檔也沒動（第 2.1 版修訂時 AF5b 仍沒有 commit）。下文的行號一律是 `bd3834c` 的（讀 `git show bd3834c:<檔>`）。 |
| 預估改動檔案 | 程式：`frontend/batch_wizard.py`（主要）、`frontend/batch_analysis.py`、`frontend/batch_onboarding.py`、`frontend/workbench.py`（2 處）、`frontend/assets/workbench.css`（1 條規則）、`frontend/demo_app.py`（1 行）、`src/health_index/batch_avm/feature_select.py`（加 5 個函式）、`src/health_index/batch_avm/recipe.py`（加 5 個欄位與 3 個函式）、新 `src/health_index/batch_avm/store.py`、`src/health_index/config.py`（只加欄位）。實驗腳本：新 `docs/handoff/designs/analyst_flow/experiments/p2b1_trigger_probe.py`（＋跑出的 `.json`）。測試：新 `tests/test_batch_store.py`；`tests/test_feature_select.py`、`tests/test_batch_recipe.py`、`tests/test_batch_wizard_lab.py` 加測試；既有 6 個檔改期望值或呼叫方式（§6）。**不改**：`detectors/`（含 `conformal_cv.py`）、`health.py`、`interface.py`、`batch_avm/selection.py::cut_batches`、`lab_batches.py`、`lab_source.py`、`mapping.py`、`applicability.py`、`residual.py`、`y_history.py`、`preprocess/`、`deploy/`。 |

## 1. 目標與不做的事

### 1.1 白話摘要（這批做完，分析師看到什麼）

1. **第⑦關**照舊用最後評分的那一組指標、只用建模用的批建模（AF5a；AF5b 之後是採用的那一組），但以化驗切批的模型改用「依時間分塊」算可信範圍（設計 §2.7；交接 AF4 留給 AF6）。建模完成那段話不再寫「誠實最壞覆蓋 ≥…%」（K 折 CV+ 的理論底線在時間相依的資料上不成立），改寫「可信範圍用建模用的批依時間分 5 塊算；時間前後相依時沒有理論保證；驗證批實際有幾成落在範圍內，第⑧關會寫」。
2. **第⑧關「依時間驗證」**（取代舊的「選測試區間、評分」）：一顆「驗證（用驗證用的批考一次）」。系統拿第⑥關分割點以後、確認過的合格基準（驗證用的批，建模時完全沒用到；**伺服器自己重算，不信瀏覽器**）給第⑦關的模型猜，不重切、不重建模型。畫面寫：
   - **結論**（標題一行）：有預測力／有一點預測力／預測沒有明顯贏過上一批化驗值／比上一批化驗值好，但沒有明顯贏過全期平均／沒有預測力／驗證批太少，不能判斷；驗證批 10～19 批時另寫「批數少，只能當參考」。
   - **預測值要不要顯示**：「前一批化驗值」「全期平均」兩個最簡單的猜法都贏 10% 以上（誤差至少小 10%，暫定）才顯示。「前一批化驗值」的序列＝合格基準依時間排（含與驗證批共用製程資料、沒拿去建模的批；Gold 排除的批不算）。**製程與品質的關係有沒有變（G2）**：贏全期平均 10% 才做，一律寫「可判斷 a／n 批」，沒判斷的批分成「製程指標和建模資料差太多」與「前後相關的修正要用到前一批」兩種寫，可判斷的批少於 5 批（暫定）時寫「資料不足」、不給綠燈（有偏移跡象時用橘色）。
   - 數字表（模型、前一批化驗值、全期平均三列的誤差與 R²、批數），旁邊一列第⑦關的「依時間 5 塊 vs 交錯切」對照與「差很多」警語。
   - **可信範圍實際蓋住幾成**（驗證批上實測，寫「時間前後相依時，這個範圍沒有理論保證」、範圍平均有多寬；預測值不顯示時加一句「蓋得住不代表預測準」；不寫理論底線）。
   - **正常的驗證批被標出幾批**（只算**有效的**製程指標檢查：無效的檢查在工程細節寫「這項檢查目前無效，不算進批數」；超過 2 成寫警語，並說明「這一版的界限只用建模用的批自己算，指標多、批數少時，新的正常批本來就常被標出」）。「化驗值本身有沒有偏」（G1）的批數只在工程細節，標「未校準，可能常誤報」。
   - **驗證期人工排除 N 批（框選 a 批、Gold b 批）**，占驗證期幾成；第②關框選的最後一個建模區間之後還有幾筆例行化驗沒用；**看過驗證成績後改設定 K 次、試過 d 組不同設定**（以這份資料為單位、記在伺服器上：換分頁、重開瀏覽器或程式都接著數，誰驗證的都算；第一次看到的結論是什麼、改了什麼）。都寫在結論旁，也會存進模型。
3. **第⑨關「查看結果並保存模型」**：三張摘要卡（這個模型能不能預測化驗值、製程與品質的關係有沒有變〔可判斷 a／n 批〕、預測能不能信〔比例 ≤ 2 成橘色、超過紅色；「離建模資料太遠」這項檢查無效時寫出來、不給綠燈〕）；化驗值走勢圖（能預測時加預測值與可信範圍；製程指標超出建模範圍的批標紅）；點一批看細節（白話＋「每個指標偏離建模資料多少」排行與「指標之間的關係變了」的說明；「哪個參數把這一批推出建模範圍」只寫真正超限的那一項，對不到就寫「—（多個指標一起偏，看下表）」；技術數字收進工程細節）。填**模型名稱**（預設「線別／產品別／料號別／化驗項目／建模用的批第一天～最後一天」，可改，1～100 字）與**保存人**（必填），按頁尾「保存模型」→ 存成一個壓縮檔，回「歷史分析」並寫「已保存模型 v{n}：{名稱}」。
4. **保存格式**（`report.json` 的 `schema_version=2`、`kind="batch_model"`）：線別、產品別、料號別、化驗項目、名稱、版本、`model_id`（uuid）、保存人與時間、完整配方（資料來源、切批規則、框選、參數、統計量、採用的指標、分割點、合格基準與依據、模型種類與折法、驗證結果、第一次看到的結論、看過成績後改了幾次）、`model.joblib` 的 sha256。**同一組（線別、產品別、料號別、化驗項目）再存一次版本 +1**，在檔案鎖裡取號與寫入；存過的檔不覆蓋；寫檔前先確認存下去讀得回來；載入模型前核對 sha256。v1 舊檔（簡易設定、舊版逐步設定）照常列出，標「固定分鐘數切批（不能拿來審查其他資料）」。驗證紀錄另存在 `MODELS_DIR/batch_validation_logs/`（會進備份、不算進「已存批次分析 N 個檔案」）。
5. **P2-B1 觸發量測**（設計 §5.4 第 13 列；主代理擇定 Q5）：做完 AF6 跑一次實驗腳本，量「驗證期正常批被標出」的比例（每個情境至少 40 個種子、報分布與拆解，另加「現場規模」情境與 TEP 隨機切的對照組；判定式與門檻跑之前就寫死）。觸發時**回報主代理並附原因**（哪個情境、主要來自哪一項、P2-B1 原設計修不修得到），不自動把 P2-B1 提前。審查 B 的重推：**一定會觸發**（TEP 單獨就 0.586），但大部分來自「沒降維時 SPE 的界限用建模批自己考自己」，P2-B1 原設計修不到（§2.8、§10）。

交接 README §2.2a 寫給 AF6 的每一項 → 本檔：

| 交接的項目 | 本檔 |
|---|---|
| （AF3）第⑧、⑨關對以化驗切批建的模型改成依時間自動用最後 2 成驗證、驗證完再保存；測「精靈第⑨關也能保存」 | §3.6、§3.10；T-W3b-13、§6 第 1 條 |
| （AF3）`advanced_snapshot` 改成比對配方 | §3.9 `check_lab_current`、§3.10 |
| （AF3）第⑨關精靈那一支在模型被擠掉時的「。。」與「結果仍保留在此頁」 | §3.10（`SAVE_RELEASED_TEXT`，去句號；不先用 `is_lab_model` 擋） |
| （AF3）第⑧關「本步要完成什麼」（`_STEP_HELP[7]`） | §3.8 |
| （AF4）配方的 `split` 欄 | §3.6 `cut_recipe_for_model`（`with_outputs`） |
| （AF4）`selection` 三組與 `review.per_batch` 不一致；`current_snapshot` 不等於 `advanced_snapshot` | §3.5 第 2 點（改成一致）、§3.9（不再用 `current_snapshot` 比對精靈） |
| （AF4）看過驗證成績後改設定的次數（指紋已和 Gold 確認一起留著） | §3.6、§4.6（Q6 (c)：存在伺服器上） |
| （AF4）第⑦關對化驗切批的模型改用 `time_block` 折 | §3.5 第 1 點 |
| （AF4）第⑧關返回句在紅字容器、會回到第④關 | §3.8（拿掉 `bw-back-golden` 那顆鈕；理由見 §1.3 第 4 點） |
| （AF5a）「✓ 可信帶：CV+（誠實最壞覆蓋…）」那句 | §3.5 第 3 點 |
| （AF5a）配方的 `features` 欄（`feature_select` 已記採用組與成績） | §3.6（`with_features`）、§3.9（`selection` 段） |
| （任務）`_ADVANCED_STATES` 拿掉隱藏的 `bw-stable`、`bw-qualified` | §3.10（只從清單拿掉；元件留著的理由見 §1.3 第 5 點） |
| （設計 §5.1 AF6 列）「用設定建新版本」 | **不在 AF6 做**（Q3 (a)，主代理擇定延後）；交接 README 與設計 §5.1 的 AF6 列要寫明範圍變了（§8） |

### 1.2 不做（留給誰）

| 不做 | 留給 | 本批預留 |
|---|---|---|
| 審查頁（拿模型看別段、別條線）、「拿這個模型審查其他資料 →」按鈕、審查報告（`kind="batch_audit"`，以 `model_id` 引用模型）、模型清單與讀單一模型（`store.list_models`、`store.read_model`） | AF7 | `model_id`、`label_key`、`store.check_model_report`、`store.load_trusted`；`fs.skill_verdict`、`fs.holdout_sequence`、`fs.holdout_skill`、`fs.band_coverage`、`fs.deviation_rank`、`bw.process_flags` 審查頁同一套用 |
| **「用這個模型的設定建新版本」**（把配方帶回精靈各關） | 延後（Q3 (a)，主代理擇定；AF7 之後另排） | 配方完整（四個標籤、全部設定、Gold 依據）；同標籤 +1 的取號；驗證紀錄以資料為單位（帶回設定再建一版時次數接著數） |
| PCA、逐步迴歸、推薦、四組並列 | AF5b（進行中） | 第⑦關→第⑧關的介面只讀 `feature_select.selected`、`.scores`（§2.5） |
| 即時（綁定名冊、最近 24 小時） | AF9a | `store` 的讀檔與摘要核對 |
| P2-B1（批次降維模型的 SPE、leverage 修正） | P2-B1（觸發與否由主代理依 §3.12 的量測與原因決定） | 配方 `model.algorithm` 與認得的算法清單 `MODEL_ALGORITHMS`（舊模型照舊算法讀得回來）、§3.12 的量測 |
| 沒降維時 SPE 界限改用留出法 | **要另問使用者**（不在 U9 同意的 P2-B1 範圍內；§10） | §3.12 的量測拆解 |
| G1 校準（P2-G1） | 下一階段 | G1 計數放在工程細節、標「未校準」 |
| 簡易設定的畫面與切批 | 不改（例外只有 Q1 (a)、Q2 (a)，見 §9） | `do_cut`、`convert_cells`、`fit_from_job`（固定時長那支）、`score_test_interval` 照舊 |
| 試用指南「建品質模型」一章、部署指南九步表改寫 | AF7b | 本批只改掉指南裡已經不對的幾句（§8） |
| 刪除模型 | 不做（沒有被要求，Rule 2；設計 §2.8） | — |

### 1.3 與設計不同、或設計沒寫到的地方（Rule 7、12）

1. **模型留在第⑦關建，第⑧關只驗證**（設計 §2.7 把「建模」放在第⑧關；交辦要求擇一）。擇定：**留在第⑦關**。理由：(a) AF5a 主代理已擇定「第⑦關的『建立模型』先留著、用最後評分的那一組」，畫面、失效鏈（`bw-select` 一換就清模型）、`adopted_features` 的核對、14 條相關測試都建在這上面，搬到第⑧關要拆一半 AF5a 的成果（Rule 3）；(b) 設計要的兩件事——「存下來的模型只用建模批建」「驗證批只考一次」——和按鈕放在哪一關無關：前者 `fit_from_job` 已用伺服器重算的 `train_ids`（`_gold_training_rows`），後者靠第⑧關不重建模型、看過成績後再改設定一律計數（§4.6）；(c) 建模 8～10 秒（兩年資料，AF5a devlog）放在第⑦關，第⑧關的「驗證」1 秒內，分開按比較不會讓人以為「驗證」很慢。銜接：第⑧關讀第⑦關的模型（`bw-model`）與它的設定（`_MODEL_META`），先核對模型是用**目前這次**轉換、確認與指標建的（§3.6 的步驟 2）。兩位審查都同意。
2. **第⑧關的標題**由「⑧ 驗證後段資料」改成「⑧ 依時間驗證」（設計寫「⑧ 建模與依時間驗證」；建模不在這一關，見上一點）。
3. **「前一批化驗值」基準的序列（Q4 (a′)，主代理 2026-11-03 擇定，照審查 B）**：序列＝**建模側的 Gold**（`train_ids`＋`train_dropped_shared_ids`：與第一個驗證批共用製程列、沒拿去建模的批也在內）接**驗證側的 Gold**（`valid_ids`，指標算不出來的也在內），依取樣時間排；模型與兩個基準只評指標算得出的驗證批；全期平均只用 `train_ids`。Gold 排除的批（驗證側 `valid_side_excluded_ids`）不在序列裡。和第⑦關一致：`fs.time_cv` 拿掉共用製程列的批只影響建模，基準仍取陣列裡緊鄰的上一批。第一版的 (a) 先把交界那批拿掉，第一個驗證批的「上一批」變成兩批前：審查 B 量到只有交界被拿掉一批時，基準誤差變大 1.3%（前後相關 0.66、驗證 27 批）到 3.9%（0.9、12 批），再加驗證期 Gold 排除 2 批時 4.1%～12.8%，已大於 10% 的判斷值本身（`rb_q4.json`）。不選 (b)（時間上真正的上一筆例行化驗）：Gold 用化驗值排除的批（規格、離群、在化驗值圖上框掉）會被拿來當下一批的基準，27 批裡混進一個 5σ 的化驗錯值，基準誤差就大約 54%，嚴重偏袒模型（審查 B）。**已知限制（只揭露，不改算法；審查 B 複核）**：可用批以外的例行批（例如製程資料不完整、停機中的那一批）也不在序列裡——它的化驗值是有效的，但緊接它的下一批，「前一批化驗值」會變成兩批前，影響大小和交界被拿掉一批差不多。
4. **拿掉第⑧關「返回基準選取」鈕**（`bw-back-golden`；交接 AF4 留給 AF6「返回句在紅字容器、會回到第④關」）。理由：那顆鈕是舊流程「沒有較晚資料可測試時減少基準批次」用的；新流程的驗證批由分割點定好，不需要回頭減批；在看過驗證成績的地方放一顆「回去改合格基準」，等於鼓勵看著驗證成績調設定（設計 §2.7「只考一次」）。頁尾「上一步」照舊。代價：`_bw_nav` 少一個輸入，測試裡 11 處呼叫要拿掉第 3 個位置參數、1 處切片改位置、1 處（按「返回基準選取」那一行）刪掉（§6 第 7 條）。
5. **`bw-stable`、`bw-qualified` 只從 `_ADVANCED_STATES` 拿掉，元件本身留著**（AF4 devlog 寫「AF6 改成比對配方時再拿掉」）。理由：`_bw_fit` 與 `_bw_nav` 的 State 還讀它們（固定時長那支只剩測試走得到），拿掉元件要改兩個 callback 的位置參數與約 20 處測試呼叫，對使用者沒有差別（Rule 3）；留給清理批（交接 §2.2 第 19 列）。`frontend/batch_wizard.py:2134-2135` 那句註解「AF6 改成比對配方時一起拿掉」改成「AF6 起不再比對；元件留給清理批（W3b §1.3 第 5 點）」（審查 A 建議 13）。
6. **保存模組的函式名**：設計 §2.8 列 `save_model`、`list_models`、`load_trusted`、`next_version`。本檔做 `save_model`、`next_version`、`load_trusted`、`check_model_report`、`write_archive`、`label_key`、`archive_path`、`read_json`，以及驗證紀錄的 `log_key`、`log_path`、`append_validation`、`read_validations`；**`list_models`、`read_model` 留給 AF7**（第一個要「只列模型」「讀一個模型」的地方是審查頁；第一版的 `read_model` 這一批沒有呼叫端，拿掉，Rule 2；審查 A 建議 4）。v2 的壓縮檔名＝`model_id`（一個 uuid 同時是檔名與身分；設計沒寫兩者是否相同）。
7. **保存人**：設計 §2.8 的 `labels.created_by` 沒說從哪來。本檔在第⑨關加一格「保存人（必填）」`bw-save-by`，照慣例帶入頁首的目前使用者（`wb.PREFILL_STATIC`；稽核記的是送出時看得到的那一欄，T-N7）。
8. **預設名稱的日期**：設計寫「{建模區間最早日}～{最晚日}」。第②關可能沒框建模區間（整份資料），所以本檔用**建模用的批（`train_ids`）第一批與最後一批取樣的當地日期**——就是模型實際用到的期間。
9. **保存成功後回「歷史分析」**（照現有行為），在那裡寫「已保存模型 v{n}：{名稱}」。設計寫「成功後顯示「v{n} 已保存」與兩顆按鈕（審查、回歷史分析）」；審查頁還沒做（AF7），留下來只剩一顆「回歷史分析」，和直接回去一樣。AF7 加審查鈕時可改成留在第⑨關。
10. **模型算法版本另記、認得的算法是一張只能往後加的清單**：設計 §2.8 寫「配方記 batch-AVM 計算的版本字串（本流程起為 `"lab-v1"`）」。`lab-v1` 已是配方的**切批**算法（`recipe.algorithm`，W3a §4.10 不得改）；P2-B1 改的是模型的 SPE／leverage，和切批無關。本檔另記 `recipe.model.algorithm`：新存的模型寫 `MODEL_ALGORITHM = 'batch-avm-v1'`；讀檔時檢查的是「在這一版認得的清單 `MODEL_ALGORITHMS = ('batch-avm-v1',)` 裡」。P2-B1 落地時清單加一個、`MODEL_ALGORITHM` 改成新的，舊模型照舊算法讀得回來（設計 §2.8「舊模型照舊算法」；審查 A 必修 6：第一版寫「不等於 `MODEL_ALGORITHM` 就擋」，升版後歷史分析會整排讀不出來）。
11. **畫面警語與 P2-B1 觸發是兩個設定**（Q5，主代理擇定）：畫面上「正常的驗證批也常被標出」的警語門檻是 `config.batch_valid_flag_frac=0.2`（暫定）；P2-B1 觸發門檻寫死在實驗腳本（`TRIGGER_FRAC = 0.2`，設計 §5.4「任一超過 20%」），寫進 json，**不進 config**。設計 §2.11 列的 `batch_p2b1_trigger_frac` 不加：產品程式不讀它；放在 config，日後調畫面警語時可能默默改到這次的判定（審查 A 建議 16）。第一版把兩者合成一個欄位，改回分開。
12. **「製程指標超出建模範圍」只算有效的檢查**（設計沒寫是哪幾個旗標；審查 B 必修 1）：`t2_over` **或**（SPE 的控制限不是零 **而且** `spe_over`）**或**（`applicability.leverage_informative` 為真 **而且** leverage 超過 `lev_limit`）。SPE 是不是零沿用 AF4 的 `limit_is_zero`（`ZERO_LIMIT_TOL=1e-9`）。化驗值偏移（G1）與「預測值超出範圍」（Ŷ 那一半）不算。理由：指標數接近或超過建模批數時，新批的 leverage 會爆大（審查 B：每批獨立、120 個指標、建模 108 批，正常批 99.8% 被標出；60 個指標 40%），而程式自己已判定這項檢查無效（`leverage_informative` False＝界限大於 1）；主成分全保留時 SPE 只剩浮點雜訊（3 個指標時仍有 1%～3% 的新批被雜訊標出）。照算無效的檢查等於把雜訊講成製程問題（設計 §2.9 第 6 點「無效時寫無效」）。被排除的檢查在工程細節寫「這項檢查目前無效，不算進批數」。卡 3 上分兩種：**leverage 無效**時照設計 §2.9 第 6 點在卡上用白話寫「目前批數與指標數下，「離建模資料太遠」這項檢查無效，不算進批數」，而且不給綠燈（不顯示「都在範圍內」那種未觸發）；**SPE 控制限是 0**（主成分全保留，k＝p）時卡上不寫、也不因此變灰——這時 T² 就是全空間的距離，指標之間的關係變了（例如兩個參數本來同向、變成反向）T² 照樣抓得到，SPE 只是沒有東西可以另外算，寫「「指標之間的關係」這項檢查無效」會把本專案的核心能力講反（審查 B 複核；指標少時一定會遇到，3 個指標必定、格點夾具 6 個指標很可能）。第一版 §2.7 的「製程指標超出 2～3 批」只算了 T²／SPE（`anomaly`），沒算 leverage，和第一版本點的定義也不同（審查 B）；以本點為準。
13. **驗證期有指標算不出來的批**（例如變異係數遇到平均接近 0；第⑦關只依建模用的批去掉算不出的指標）：不評（模型與兩個基準都不評），另列出來（設計 §2.9 對審查頁的同一原則，`detectors/mspc.py:68-70` 遇到非有限值會丟錯）；它們的化驗值**仍在**「前一批化驗值」的序列裡（第 3 點）。
14. **AF4 的 `selection`／`review` 不一致改成一致**（交接 AF4）：以化驗切批的模型，`selection.selected`＝建模用的批（`train_rows`）、`stable`＝`qualified`＝全部合格基準；`review`＝`golden_eligibility(train_rows, Gold, Gold, y)`（驗證用的 Gold 只剩「not_selected」一個原因）。保存時這份設定會寫進 `report.json`，不能留著互相矛盾的紀錄（Rule 12）。
15. **G2 只在「贏全期平均」時才算，而且一律寫「可判斷 a／n 批」**（設計寫「不做」；審查 B 必修 2）：沒贏時不呼叫殘差監控，結果寫原因（可判斷 0／n 批）；有做時 a＝殘差監控實際判斷的批數（`score_residuals` 的 `summary.n_measured`）。沒判斷的 n−a 批有兩種原因，各自大於 0 才寫，不借用卡 3 給 leverage 的白話名（審查 B 複核）：(1) `n_off_domain` 批被殘差監控的域閘拿掉（照 `residual.py` 現有的規則：T² 或 SPE 超過控制限，SPE 控制限是 0 時也照算；本批不改 `residual.py`），寫「製程指標和建模資料差太多，殘差不可信」；(2) 其餘的批——化驗值前後相關時殘差監控會先白化（扣掉前後相關的修正），吃掉第一批與每個被拿掉的批的下一批——寫「前後相關的修正要用到前一批，沒有判斷」（審查 B：四種前後相關的夾具各 40 次全部做了白化，沒判斷的批中位數比真的離範圍的多 3～5 批、最多多 12／27 批，`w3b_rB\r2\r2_g2_whiten.json`）。a 少於 `config.batch_g2_min_judged=5`（暫定）一律寫「資料不足」、不用綠燈；少於 5 批而且有偏移跡象時用橘色、不用灰色（免得提示被埋掉；審查 B 複核：少於 6 批時 KS 那一層本來就不會報）。理由：只贏全期平均時驗證批多半超出建模範圍，「像這條線」夾具可判斷的批中位數只有 1／27、10 次裡 3 次是 0 批，第一版的對應會在這時顯示綠色「未觸發」（`rb_g2_domain.json`）。G1 一律算（只放工程細節）。
16. **同一次驗證重複按「保存模型」不另存一版**：同一個驗證結果、同一組標籤、名稱與**保存人**再按一次，回同一個檔（避免連按兩下多一版）；重新按「驗證」或換了保存人再存才是新版本（審查 A 建議 1：第一版的鍵沒含保存人，換了保存人仍回第一個人的檔）。查「存過沒有」與記下「存好了」在同一個檔案鎖裡做（不會兩個執行緒都以為沒存過）。設計只寫「同一組標籤再存一次，版本加 1」。
17. **檔案鎖與驗證紀錄的位置**：模型 `file_lock(<batch_analyses 資料夾>)` → 鎖檔在資料夾**旁邊**（`MODELS_DIR/batch_analyses.lock`）；驗證紀錄放在 `MODELS_DIR/batch_validation_logs/`（`batch_analyses` 的旁邊、不在裡面），鎖檔 `MODELS_DIR/batch_validation_logs.lock`。理由（審查 A 逐條查證）：`storage` 的檢查會數 `batch_analyses` 裡的**所有**檔（`deploy/storage.py:606-608` 的「已存批次分析 N 個檔案」、`:275-277` 的舊位置判定），鎖檔或紀錄放裡面會被數進去；備份與匯入跳過名字結尾 `.lock`、`.tmp` 的檔（`storage.py:745`、`:887`），其他檔（含 `batch_validation_logs/*.json`）都會進備份、都會被匯入。`file_lock` 只建鎖檔所在的那一層，**不會**建出 `batch_analyses/`（審查 A 實測），所以寫檔前要自己建資料夾（§3.4 `write_archive`）。
18. **v1 舊檔沒有記 sha256，照常載入**（設計 §2.8「sha256 不符就拒絕載入」）：沒有記錄就沒有東西可比；擋下會讓已存的分析全部打不開。新寫的檔一律記（簡易設定的檔也記，Q2 (a)）。
19. **看過驗證成績後改設定的紀錄存在伺服器磁碟上（Q6 (c)，主代理擇定，照審查 B）**：依「資料版本＋機台＋化驗項目」分開（`store.log_key`），一律在檔案鎖裡讀寫；每次按「驗證」記一筆（時間、指紋、結論、操作人〔頁首目前使用者〕）。次數以這份資料為單位：換分頁、重開瀏覽器、程式重開都接著數；誰驗證的都算（驗證批被誰看過都算用掉了，以資料為單位才是保守而誠實的數法）。已知限制：同一段資料重新匯入會變成新的資料版本，次數從 0 數；從較舊的備份還原時回到備份當時；兩個人輪流驗證不同設定時，次數會比各自改的多（相鄰兩次不同就算一次）；示範資料的名稱固定，試點伺服器上大家練習的次數會一直累加（工程細節白話提醒）。存進模型的有三個數（第 2.1 版）：算到保存那一刻的 K（主代理擇定：保存之前看過的設定都屬於挑選的一部分）、**算到這次驗證為止的 K**（審查 A 複核：AF7 審查頁才能兩個都照實寫，不被讀成「這個模型是改了幾次才得到的」），以及**試過幾組不同設定 d**（不同指紋的個數；審查 B 複核：那才是跟挑選偏差有關的數）。第一版的瀏覽器分頁紀錄（`bw-val-log`）拿掉。
20. **第⑨關的圖改成化驗值走勢**（舊的是每批 T²／SPE 與控制限的比值）：T²、SPE 收進每一批細節的工程細節。舊的 `score_figure` 照舊給簡易設定與 v1 歷史分析用。
21. **v1 的標示字**：設計 §2.8 寫「標『舊版歷史分析（示範資料、沒有模型標籤，不能拿來審查其他資料）』」。簡易設定之後仍會寫 v1（Q2 (a)），新存的不是「舊版」；所以清單標「固定分鐘數切批（不能拿來審查其他資料）」、打開時寫 `LEGACY_NOTE`（「簡易設定或舊版逐步設定存的…」）。意思和設計相同。
22. **兩個「沒贏」的結論改字**（審查 B 建議）：`below_last`「預測沒有明顯贏過上一批化驗值」、`below_mean`「比上一批化驗值好，但沒有明顯贏過全期平均」（設計 §2.7 寫「預測不如上一批化驗值」「…但不如全期平均」）。理由：審查 B 的 141 個 `below_mean` 結果裡有 85 個（60%）模型誤差其實小於或等於全期平均，只是沒小到 10%，寫「不如」說錯了。設計 §4.2「結論必須是『沒有預測力』或『預測不如上一批化驗值』」那一列照結論代碼（`none`、`below_last`）判（T-W3b-18）。
23. **卡 3 的顏色**（審查 B 建議）：沒有批被標出而且 leverage 檢查有效＝綠（SPE 控制限是 0 不影響顏色，第 12 點）；沒有批被標出、但 leverage 檢查無效＝灰（寫「有效的檢查都在建模範圍內」，設計 §2.9 第 6 點「無效時寫無效、不顯示未觸發」）；被標出的比例 ≤ 2 成（`batch_valid_flag_frac`）＝橘色提醒（新 CSS `.pg-channel.warning`，用既有的 `--amber`）；超過才紅色。理由：驗證批全是確認過的合格批，這一版的界限下正常情況就常有一部分被標出，少量時用紅色會讓人以為出事。
24. **驗證批 10～19 批時加「批數少，只能當參考」**（審查 B 建議；`config.batch_valid_few=20`，暫定）：沒有真實關係時被判成顯示預測值的比例，驗證 10／15／20／27 批分別是 8%／6%／4%／0%（「像這條線」），弱關係的抓到率 26%／41%／48%／57%（`rb_nvalid_curve.json`）。
25. **「哪個參數把這一批推出建模範圍」只對到真正超限的那一項**（審查 B 必修 7）：leverage 那項有效而且超限 → `g3_ad_top`；否則 SPE 那項有效而且超限、模型沒降維 → `rbc_top`（SPE 的重建貢獻最大的指標）；其他（只有 T² 超限、降維後的 SPE、對不到參數）→「—（多個指標一起偏，看下表）」。理由：`g3_ad_top` 在預測值超出範圍時也會給 leverage 貢獻最大的參數，即使 leverage 沒超限、預測值本身已收起；`mapping.py` 自己寫明「指錯參數比不指更糟」。
26. **驗證期人工排除另寫比例，並揭露第②關框選結尾之後沒用的例行化驗**（審查 B 建議；設計沒寫）：「驗證期人工排除 N 批（框選 a 批、Gold b 批），占驗證期 d 批的 x%」；第②關有框建模區間、最後一個區間結尾之後還有 M 筆例行化驗時，寫「之後還有 M 筆例行化驗沒有用」。理由：分析師在第②關看過整段化驗值，把建模區間的結尾往前收，目前不會被任何計數記到。第⑥關那一句的字不變（既有測試鎖住）。
27. **`batch_skill_margin` 和 AF5b 的 `recommend_rmse_frac` 是同一個「贏 10%」**（審查 B 建議）：一個判斷值只留一個欄位。AF5b 還沒 commit，**待 AF5b 定稿後對齊**：本檔先寫 `batch_skill_margin`；動工時若 AF5b 已 commit `recommend_rmse_frac`（＝1 − margin），AF6 不加 `batch_skill_margin`，`skill_verdict` 改讀 `1 − config.recommend_rmse_frac`（§3.1）。

### 1.4 主代理擇定（Q1～Q6：2026-11-03；Q7：2026-11-04，第 2.1 版）

| # | 題目 | 擇定 | 本檔改在哪 |
|---|---|---|---|
| Q1 | 舊的 `result_summary`（簡易設定第 3 步與歷史分析看 v1 舊報告共用）的「量測品質是否偏移 · G1」卡 | **(a) 收進工程細節**：主畫面剩 G2、G3 兩張，G1 放在卡片下方摺起來的「工程細節」、標「未校準，可能常誤報」。這是交辦「簡易設定的畫面與行為不得改」的例外：只動卡片位置與字，不動計算；依據是使用者 2026-10-31 第 4 題 (c)、設計 §0.1 第 4 題。 | §3.7（`result_summary`）、§9（例外清單）、§8（`docs/guides/deploy_guide.md:89`）、T-W3b-14 (h) |
| Q2 | 簡易設定存的檔 | **(a) 維持 `schema_version=1`，多記一個鍵 `model_sha256`**，載入時有就核對 | §3.9 `save_analysis`、§4.5、§9（例外清單）、T-W3b-8 (d) |
| Q3 | 「用這個模型的設定建新版本」 | **(a) 延後**（不在 AF6 做） | §1.2、§8（交接 README 與設計 §5.1 的 AF6 列要寫明範圍變了） |
| Q4 | 「前一批化驗值」基準的序列 | **(a′)**（照審查 B）：建模側 Gold（含因共用製程列拿掉的）＋驗證側 Gold（含指標算不出的），依時間排；模型只評指標有限的批；全期平均只用 `train_ids`。不選 (b)：化驗錯值會被拿來當下一批的基準 | §1.3 第 3 點、§3.2（`holdout_sequence`、`holdout_skill`）、§3.6 步驟 3～4、T-W3b-2、M8～M10、M49～M52 |
| Q5 | P2-B1 觸發量測 | **照審查 B 必修 3**：種子至少 40、報分布；加「現場規模」情境（可交換、p＝120 與 60、135 批：建 108、驗 27）；json 記拆解（T²、SPE、leverage、是否降維、n/p、`leverage_informative`）與 TEP 隨機切對照組；判定式與門檻跑之前寫死在腳本、寫進 json；觸發時回報主代理並附原因，不自動提前 P2-B1；沒降維時 SPE 界限改用留出法另問使用者；畫面警語與觸發門檻分成兩個設定 | §1.3 第 11 點、§3.12、§10 |
| Q6 | 「看過驗證成績後改設定」的紀錄放在哪 | **(c)**（照審查 B）：伺服器磁碟，依資料版本、機台、化驗項目分開，一律加檔案鎖；記每次驗證的時間、指紋、結論、操作人；位置與備份、數檔照審查 A 的 storage 查證（鎖與 `.tmp` 被備份跳過、資料夾裡的檔都會被數）；已知限制：重新匯入同一段資料會變成新的資料版本，次數從 0 數 | §1.3 第 17、19 點、§3.4、§3.6、§3.9、§4.6、§5（T-W3b-12、T-W3b-17）、§7 第 5 步、§10 |
| Q7（第二版新提） | P2 設計（`docs/handoff/designs/p2/design_final.md:787` 相容表「批次報告」列）規劃把批次報告升成 `schema_version=2`（每批 `label`、`cause`；P2-B1、B3），和本檔的 v2（`kind="batch_model"`）撞號 | **(a)**（第 2.1 版照主代理清單）：本檔照設計 §2.8 用 `schema_version=2`＋`kind` 區分（`read_report`、`report_view` 都依 `kind` 分支）。**P2-B1／B3 的新批次報告用 `schema_version=2`＋自己的 `kind`（例如 `batch_report`），或另取版本號；不得用沒有 `kind` 的 2，也不要只多加鍵（P2 相容表要求舊程式讀到新批次報告要停下明講）**。理由（審查 A 複核）：只多加鍵、版本仍是 1 時，舊程式會照舊把每批的預測值印出來，而 P2-B3（U6）要的是把不可信的預測值收起來。第二版建議裡的「多加鍵（像 Q2 (a)）」拿掉；設計 §7.1 第 16 點（P2-B1 提前時要重核）時照這句做 | §8；`design_final.md:787` 那一列已加同一句（第 2.1 版，給讀 P2 設計的 P2-B1 實作者） |

## 2. 現況（`bd3834c`）

### 2.1 第⑦關怎麼建模、建模完寫什麼

- `frontend/batch_wizard.py::fit_from_job`（`:1370-1425`）：以化驗切批時（`c["cut_kind"]=="lab"`）由 `_gold_training_rows`（`:1337-1355`；從 `bw-gold` 的 Gold 重算 `time_split`、指紋要相同、回 `train_ids` 在 `spans` 的位置）取建模用的批，`fit_batch_model(Xg[ok], yg[ok], columns=feat_cols)`（`:1407`）——**沒有傳 `cv_fold_mode`，CV+ 用預設 interleaved**。模型的設定 `_MODEL_META[tok]` 有 `transform`（`version/params/stats/trim_pct/batch_minutes=None/dataset/machine`）、`review`（`golden_eligibility(rows, rows, rows, y)`，`:1395`）、`review_note`、`training_end`、`baseline`、`source_window`、`selection`（以化驗切批時三組都是全部 Gold 的位置，`:1419-1421`）、`gold`（`basis/by/gold/excluded/split/fingerprint/train_rows`，`:1422-1424`）；`_bw_fit` 另加 `feature_select`（`:2703-2704`，`select_summary` 的輸出）。→ `selection` 說驗證用的 Gold 也「選了、穩定、合格」，`review.per_batch` 卻把它們標成未選、未確認穩定與品質（交接 AF4）。
- `_bw_fit`（`:2684-2746`）建完寫：模型種類（白話）、`✓ 可信帶：CV+（誠實最壞覆蓋{約} ≥{floor}%…）（批與批可交換時的理論值…）`（`:2715-2725`，固定時長與化驗切批共用）、降維提醒、SPE 控制限為 0 的提示、`LAB_FIT_DONE`（`:1485`：「建模已完成。這一版第⑧關還不能驗證以化驗切批建的模型…」）＋`LAB_FIT_SCORED`／`LAB_FIT_UNSCORED`、工程細節。`tests/test_batch_review_ui.py::test_fit_callback_shows_computed_cvplus_floor_not_fixed_80` 鎖固定時長那支的「誠實最壞覆蓋」字樣；`tests/test_batch_wizard_lab.py:1421-1424` 寫明 CV+ 那句「AF6 換掉」。

### 2.2 第⑧關

- 版面（`:2173-2183`）：`bw-tstart`、`bw-tend`、`bw-score-btn`（「評分」）、`bw-msg8`、`bw-test-help`、`bw-back-golden`（「返回基準選取」）。
- `_bw_score`（`:2748-2768`）：以化驗切批的模型直接回 `LAB_TEST_TEXT`（`:96`）；固定時長的模型照 `score_test_interval`（`:1827-1859`，用 `do_cut` 固定時長重切測試區間，`:1835-1836` 對化驗切批的模型再擋一次）。`_test_start`（`:2883-2900`）、`_bw_msg8_reset`（`:2902-2907`）對這種模型寫 `LAB_TEST_TEXT`、停用「評分」。`_bw_nav`（`:2815-2848`）第 8 步遇到化驗切批的模型只回 `LAB_TEST_TEXT`（`:2831-2832`）；`bw-back-golden` 回第④關並寫 `BACK_GOLDEN_TEXT`（`:2827-2828`，放在 `bw-navmsg` 的紅字容器 `pg-inline-feedback` 裡）。`guard_next` 第 8 步的字是「請先完成 ⑧ 的「評分」」（`:1876`）；`_STEP_HELP[7]`（`:1942`）寫「用模型沒學過的較晚資料…」。
- 失效鏈：`invalidate_stage([("bw-model","data"),("bw-tstart","value"),("bw-tend","value")], …)`（`:2956-2958`）清 `bw-score-token`、`bw-score-summary`（「請以目前設定完成評分。」）、`bw-scoregraph`、`bw-detail`。

### 2.3 第⑨關與保存

- 版面（`:2184-2195`）：提示「最後一步：保存這次分析」、`bw-analysis-name`（選填、`maxLength=100`）、`bw-finish-message`、`bw-score-summary`（`result_summary` 三張卡：G1「量測品質是否偏移 · G1」、G2、G3，`:1945-1964`）、`bw-inspect`、`bw-scoregraph`（`score_figure`：每批 T²／SPE 與控制限的比值，`:1893-1917`）、`bw-detail`（`_bw_detail`，`:2770-2813`：時間、Ŷ、可信帶、實際 Y、T²、SPE、GSI…，技術詞直接在主畫面）。頁尾第 9 步的鈕寫「保存分析並完成」（`_bw_panels`，`:2865-2866`）。
- 保存是 `frontend/batch_onboarding.py::_batch_finish`（`:241-272`，簡易設定的「保存分析並完成」`bq-save` 與精靈的 `bw-next` 共用一個 callback）：精靈那一支遇到化驗切批的模型回 `LAB_SAVE_TEXT`（`:254-255`）；否則 `archive.validate_current(model, score, advanced_snapshot(values))`（`:264`），比的是 `current_snapshot`（`frontend/batch_analysis.py:45-50`：`transform`＋`selection`＋`test_request`＋`review_note`＋`source_window`）和 `advanced_snapshot`（`batch_onboarding.py:310-316`：讀 `_ADVANCED_STATES` 的 `bw-dataset`、`bw-params`、`bw-stats`、`bw-trim`、`bw-tstart`、`bw-tend`、`bw-batches`、`bw-stable`、`bw-qualified`、`bw-review-note`、`bw-machine`，`:304-307`）。以化驗切批的模型 `selection` 是全部 Gold、畫面上的 `bw-batches/bw-stable/bw-qualified` 是空的，**永遠比不上**（交接 AF4）。失敗訊息 `f'保存未完成：{e}。結果仍保留在此頁，可修正後重試。'`（`:271`）：`e` 本身有句號時變「。。」；模型被擠掉時「結果仍保留」不對（交接 AF3）。
- `frontend/batch_analysis.py`：`save_analysis`（`:74-92`）寫 `MODELS_DIR/batch_analyses/<id>.zip`（`report.json`＋`model.joblib`，暫存檔 uuid 名、`os.replace`；`id` 是評分 token 上 `setdefault` 的 uuid → 同一次評分再存一次回同一個 id）；`read_report`（`:95-100`）**只收 `schema_version==1`**；`load_analysis`（`:103-107`）**不核對摘要**就 `joblib.load`；`list_reports`（`:110-122`）逐檔讀、壞檔進 `errors`；`report_view`（`:125-155`）只認 v1。歷史分析的清單與開啟在 `batch_onboarding.py::_batch_history`（`:274-292`：選項「{title} · {日期} · {機台}」、保存後訊息「已保存模型與驗證結果…」）、`_batch_open`（`:294-301`）。`demo_app.py:4184` 把資料夾設成 `os.path.join(_MODELS_DIR, 'batch_analyses')`。
- 沒有版本號、沒有標籤、沒有檔案鎖。

### 2.4 配方

- `src/health_index/batch_avm/recipe.py::BatchRecipe`（`:44-55`）：`data`、`batch_rule`、`features`、`intervals`、`routine_used`、`split`、`recipe_version=2`、`algorithm='lab-v1'`；`:55` 註明「W3b／AF6 在這裡加 selection、gold、model、labels、validation」。`_KEYS`（`:36`）、`recipe_to_dict`（`:174-179`）、`recipe_from_dict`（`:182-223`：鍵不多不少、版本、算法、型別）、`with_outputs`（`:326-335`：填 `routine_used` 與 `split`、numpy 轉 Python）。
- 精靈的切批結果 `_CUT[tok]["recipe"]`（`do_lab_cut`，`:486-506`）是 `build_recipe(src, rule, chosen, modeling, excluded)`——**`stats` 與 `selected` 是空的、`split` 是 None**；`_CUT[tok]["split"]` 是不帶 Gold 的 `time_split`。第⑤關的 `transform.stats` 與第⑦關的 `feature_select.selected` 都沒有寫回配方（交接 AF4、AF5a）。
- `tests/test_batch_recipe.py:277-278`（T-W3a-23）用 `{**d, 'labels': {}}` 當「不認得的項目」的例子。

### 2.5 第⑦關交給第⑧關的東西（**介面：AF5b 不得破壞**）

第⑧⑨關只讀下面這些；AF5b 改第⑦關時要保留它們的鍵與意義，其他鍵（AF5a 的 `start`、`removed`、`evaluated`、`relation`；AF5b 工作樹加的 `adopted`、`groups`、`recommend`、`expert_changes`）原樣存進配方的 `selection`、第⑧⑨關不讀。AF5b 的 `adopted`、`groups`、`recommend`、元件 `bw-sel-group`：**以 AF5b commit 後的程式為準，動工前照使用規則 2 核對**（§3.0）。第⑦關的勾選框 `bw-sel-features` 與 AF5b 的 `bw-sel-group` 第⑧⑨關**都不讀**：模型的指標在第⑧關和 `feature_select.selected` 核對（§3.6 步驟 2），採用系統組時勾選框本來就不影響模型（審查 A 必修 4）。

| 從哪裡 | 鍵 | 意義 |
|---|---|---|
| `_MODELS[model_tok]` | `(m, feat_cols, gx, gy)` | 模型（`BatchAvmModel`）、模型的特徵欄（第⑤關的欄序）、建模用的批的 X*、化驗值 |
| `_MODEL_META[model_tok]["transform"]` | `params`、`stats`、`batch_minutes`（化驗切批時 None） | 第⑤關的轉換 |
| `_MODEL_META[model_tok]["gold"]` | `gold`、`excluded`、`basis`、`by`、`split`、`fingerprint`、`train_rows` | 第⑥關的確認與伺服器重算的分割 |
| `_MODEL_META[model_tok]["feature_select"]` | **`selected`**（list[str]，＝`feat_cols` 的集合）、**`scores`**（`fs.score_feature_set` 對這一組的輸出，或 None：讀 `available`、`folds`、`time.model.r2`、`interleaved.model.r2`、`gap_warn`；**`scores` 是 None 或 `available` 為 False 時一個鍵都不讀**，見 §3.6 的 `interleaved` 欄） | 第⑦關採用的那組指標與它的評分摘要 |

### 2.6 後端零件（不改，只呼叫）

- `fs.baselines(y, eval_idx, mean_idx)`（`feature_select.py:61-92`：上一批＝陣列裡的前一個、位置 0 沒有上一批 → NaN；y 含非有限值、索引是布林遮罩或非整數、越界、`mean_idx` 空的或和 `eval_idx` 重疊都丟 `ValueError`，既有 `test_baselines_fail_loud_on_leaky_or_invalid_input` 等兩條鎖住）、`fs.rmse_r2`（`:291-306`，R² 分母＝被評估批自己的平均；長度不同、空的、非有限值丟 `ValueError`；「第⑧關、審查頁也用這個函式」）。
- `mapping.fit_batch_model(..., cv_fold_mode=...)`（`mapping.py:68-158`，AF1 已透傳；`BatchAvmModel.config` 是建模時的 `Config`）、`score_batches`（`:161-231`：每批 `yhat`、`band_lo/hi`、`t2`、`spe`、`gsi`、`t2_over`、`spe_over`、`anomaly`（＝兩者之一）、`rbc_top`（**只在沒降維而且 `anomaly` 時**有值，`:190-194`）、`leverage`、`yhat_in_range`、`g3_ad_alarm`、`g3_ad_top`；summary 的 `t2_lim`、`spe_lim`、`reduced`、`applicability`〔`lev_limit`、`leverage_informative`〕、`cv_fold_mode`）。
- `applicability.applicability_check`（`applicability.py:67-96`）：`leverage_informative`＝`lev_limit ≤ 1`；`top_param` 在 leverage 超限**或**預測值超出範圍時都會給（貢獻最大的參數），所以 `g3_ad_top` 有值不代表 leverage 超限（§1.3 第 25 點）。
- `residual.fit_residual_monitor`／`score_residuals`（G2；基準＝CV+ 的 out-of-fold 有號殘差，`residual.py:53-56`，time_block 時就是依時間的殘差；域閘＝`mspc_.is_anomaly`〔T² 或 SPE 超限〕的批不評，`:80-94`；summary 承 `YHistoryMonitor` 的 `alarm`、`n_measured`〔實際判斷的批數〕，另加 `n_off_domain`；AF1 的 `tests/test_residual_monitor.py:110` 已鎖「變寬後仍抓得到斷裂」）。
- `y_history.YHistoryMonitor`（G1；`fit` 要 ≥ `g1_min_golden`＝20 筆，`score` 的 `points[i]["g1_alarm"]`、`summary.n_measured`，`y_history.py:117-121`）。
- `conformal_cv.CVPlusConformal(fold_mode="time_block")`（AF1；`n_folds_effective_`、`available`）。
- `deploy/filelock.file_lock(path, *, timeout_s=15.0)`（`filelock.py:84-121`）：鎖 `path + ".lock"`；同一執行緒可重入、不同執行緒先在同一把 `RLock` 上排隊、跨程式用作業系統鎖；只建鎖檔所在的資料夾；鎖檔用完不刪；逾時丟 `LockBusy`（`ValueError` 子類，訊息「另一個程式正在寫入，請稍後再試（{路徑}）。」）。
- `deploy/data_workspace._read_settled`（`data_workspace.py:56-69`：讀剛換名的檔，Windows 上短暫的 `PermissionError` 照 0.02、0.04…秒重試 6 次、約 0.6 秒，仍失敗照原樣丟出）——`store` 照同一個時間表另寫一份（不 import `deploy/data_workspace`）。
- `batch_wizard.limit_is_zero`（`batch_wizard.py:1883`，`ZERO_LIMIT_TOL=1e-9`，`:74`）；`wb.channel_status`（`workbench.py:514-519`：`n_measured == 0` → 資料不足）；`wb.CURRENT_USER`（`workbench.py:584`，`("current-user", "value")`；所有 callback 一律 `State(*wb.CURRENT_USER)` 讀頁首目前使用者）。
- `deploy/storage`（審查 A 逐條查證）：備份 `_collect` 與匯入跳過名字結尾 `.tmp`、`.lock` 的檔（`storage.py:745`、`:887`），`MODELS_DIR` 底下其他檔都打包、都匯入；「已存批次分析 N 個檔案」數 `batch_analyses` 裡的全部檔（`:606-608`）；舊位置判定也數那個資料夾裡的檔（`:275-277`）；`_model_file_lines` 只看 `MODELS_DIR` 最上層的 `*.joblib`（`:566-583`）；**沒有還原指令**（還原是手動解壓）。

### 2.7 撰寫者試算（暫存區腳本，開發機；**NOT VERIFIED** 於真實資料）

| 腳本 | 情境 | 結果 |
|---|---|---|
| `probe_tep.py` | 示範資料 `tep_tp`、精靈預設設定、5 個參數 × 平均、標準差（10 個指標，走 GPR） | 可用 205 批 → 建模用 164、驗證用 41（共用製程列 0 批）；time_block 建模 0.27 秒、驗證評分 0.003 秒；驗證 RMSE：模型 0.3558、前一批化驗值 0.4904、全期平均 0.3558（模型≈全期平均）→ 只贏前一批 → **「比上一批化驗值好，但沒有明顯贏過全期平均」**；可信範圍蓋住 95%（time_block 與 interleaved 的寬度比 0.998）；製程指標超出建模範圍 28／41（tep_tp 最後 2 成是另一個產品段；這個數用的是第一版的定義，見下）；G1 0 批；**`apply_recipe` 照最終配方重算的 `batch_ids` 與 X* 和第⑤關的轉換逐值相同**；`joblib` 4 件組 1.28 MB；畫面存的區間字串和配方正規化後相同（審查 A 另以 `bd3834c` 的副本重現：`_MODEL_META` 經 `json_safe` 可 `allow_nan=False` 寫出〔74 KB〕、配方 JSON 來回相等、`rule_from_settings` 與區間正規化經瀏覽器 JSON 來回後等於配方、殘差與 G1 的輸出 JSON 安全）。 |
| `probe_predictable_grid.py`（`grid_out.json`） | 「可預測」10 分鐘格點版（120 天、台灣時區、每天 04:00；P01 每天一個偏移 N(0,1)；化驗值＝50＋2×（化驗前 24 小時 P01 平均 −10）＋N(0,0.5)），5 種子 | 建模用 96、驗證用 23；R² 0.90～0.95；模型誤差÷前一批 0.13～0.20、÷全期平均 0.21～0.27 → **5 種子都是「有預測力」**；覆蓋 0.87～1.00；製程指標超出 2～3 批（9%～13%；**只算了 T²／SPE〔`anomaly`〕，沒算 leverage**，和第一版 §1.3 第 12 點的定義不同；第二版的定義見 §1.3 第 12 點，審查 B 指出）。「化驗值只跟自己前後相關」（AR(1) 0.9、和參數無關）：模型＝全期平均（比值 1.000）、輸前一批（1.15～3.48 倍）→ **5 種子都是「沒有預測力」**。「弱關係」（係數 0.6、雜訊 1）種子間不一致（2 個「有一點預測力」、3 個「比上一批化驗值好，但沒有明顯贏過全期平均」）→ 不拿來當測試夾具。 |
| `probe_p2b1.py`、`probe_p2b1_mean.py` | P2-B1 觸發的試量（第一版的做法） | 「可預測」批層級（n=300、前 240 建、後 60 驗，20 種子）：30 個指標平均 0.192（最多 0.383）、10 個 0.072、3 個 0.021；TEP 前 3000 列以化驗切批（建模用 120、驗證用 29）：平均＋標準差 44 個指標 0.586（PLS、leverage 檢查無效）、只用平均 22 個指標 0.207（GPR）。審查 B 逐位重現；拆解見 §2.8。 |

### 2.8 審查 B 的模擬（`w3b_rB\`，批層級照規格重寫、偵測器用 repo 的；合成或示範資料，開發機；**NOT VERIFIED** 於真實資料）

| 量什麼 | 結果（引用） |
|---|---|
| P2-B1 試算的拆解（`rb_p2b1_decomp.json`） | 「可預測」p=30（建 240、驗 60）：被標出 0.192，其中 SPE 0.169、T² 0.032、leverage 0，沒降維；40 種子 0.210、20 種子裡 8 個 > 0.2。p=3：0.021，SPE 0.009 全是浮點雜訊（主成分全保留）。TEP 平均＋標準差 44 個指標：0.586（SPE 0.517、T² 0.103、leverage 0〔界限 1.125，無效〕），沒降維；建模批自己考自己時只有 0.033。TEP 只用平均 22 個指標：0.207（T² 0.172、SPE 0.069）。 |
| TEP 隨機切對照（`rb_np_sweep.json`） | 同一批候選隨機切 50 次：44 個指標平均 0.52（50 次全部 > 0.2）、22 個指標 0.139 → 超標**不是**時間前後變化造成的，是界限用建模批自己算。可交換資料（完全沒有時間變化）：p=10、建 108：11.5%；p=30：55%；p=44：79%；p=60、建 430：37%。 |
| P2-B1 原設計的粗略原型（`rb_p2b1_proto.json`；審查 B 對 P2 設計 B §3.1 的讀法，沒做離群批排除） | 每批獨立、p=120、135 批（降維、PLS、leverage 無效）：現在 0.993（幾乎全是 leverage）→ 0.033；p=60：0.404（T² 0.044、SPE 0.256、leverage 0.193）→ 0.081；沒降維的 p=30：0.57 → 0.57、TEP 規模 p=44：0.786 → 0.786（不變）。 |
| 第⑧關結論分布（`rb_verdict_*.json`，40 種子，驗證 27 批，另註者除外） | 可預測 p=10：有預測力 40／40；可預測 p=30、建 108：37／40「比上一批好，但沒有明顯贏過全期平均」（GPR 在 30 維、108 批時退化成猜平均）；弱關係 R²≈0.34：顯示預測值 27／40；「像這條線」p=60：0／80 顯示，結論全部是 `none`（61）或 `below_last`（只贏全期平均，19）（n=300：31、9；n=135：30、10）；化驗值只跟自己前後相關（ρ＝0～0.9）：0／160 顯示；X、Y 各自漂、彼此無關：0／40 顯示。有預測力時覆蓋 0.92；沒有預測力時範圍寬約 3.5 倍化驗值標準差、覆蓋照樣 0.89～0.94（有預測力約 1.7 倍）。 |
| 卡 2 實際評到幾批（`rb_g2_domain.json`） | 只贏全期平均、做了關係檢查時：「像這條線」10／10 次可判斷不到一半，中位數 1／27，3 次是 0 批，全部回報沒有告警；有真實關係的夾具可判斷 81%～93%。 |
| 驗證批數的影響（`rb_nvalid_curve.json`） | 沒有真實關係時被判成顯示預測值的比例：驗證 10／15／20／27 批＝8%／6%／4%／0%（像這條線）；弱關係的抓到率 26%／41%／48%／57%。 |
| 「前一批化驗值」的序列（`rb_q4.json`） | 見 §1.3 第 3 點。 |
| 照第二版規格重跑 P2-B1 判定式（`w3b_rB\r2\r2_trigger_v2.json`；第 2.1 版加） | 每批獨立的夾具 40 種子、TEP 隨機切 50 次、flag 用畫面的定義：S1 可預測 p=30：0.210（20／40 種子 > 0.2，主因 SPE、沒降維）；S2 p=120：0.011（0／40；原始 leverage 0.994 已被當成無效不算，**數字低不代表這個規模下檢查有效**）；S3 p=60：0.260（25／40，主因降維空間的 SPE）；S4 TEP：0.586（主因 SPE、沒降維）；C1 對照組：0.52（50／50）；`triggered`＝True。同一情境的種子不是全部降維就是全部沒降維。預期的判定表見 §3.12 第 4 點。 |
| 白化讓卡 2 少判斷幾批（`w3b_rB\r2\r2_g2_whiten.json`；第 2.1 版加） | 化驗值前後相關的四種夾具（弱關係、中等關係、像這條線、只跟自己相關）各 40 次全部做了白化；沒判斷的批中位數比真的離範圍的多 3～5 批、最多多 12／27 批（例：0 批離範圍時仍只判斷 26／27 批）；沒有前後相關的「可預測」夾具不做白化。 |

## 3. 修改步驟（依施工順序）

### 3.0 動工前

1. `git log --oneline -1` 確認在 `bd3834c` 或之後；之後若有 AF5b 的 commit，照使用規則 2 核對：§2.5 的介面（`feature_select.selected`、`.scores` 的鍵與意義）、本檔提到的函式名與參數（`adopted_features`、`select_summary`、`fit_from_job(features=…)`、`_bw_fit` 的參數順序）、AF5b 的 `feature_select.adopted`／`groups`／`recommend`、元件 `bw-sel-group`、config `recommend_rmse_frac`（§3.1 的對齊）。**不相容就停下回報**；相容時，本檔的行號以 `git show bd3834c:<檔>` 對照、以函式名為準。
2. 先寫 §5 的新測試、改 §6 的既有測試，在 `bd3834c` 上跑，確認紅在預期原因（新函式／新模組不存在、新 callback 不存在、舊字串）。新模組 `batch_avm.store` 在測試裡用 `importlib.import_module` 取，收集時不失敗。

### 3.1 `src/health_index/config.py`（只加欄位，接在 `rank_null_shifts` 之後；全部暫定）

```python
    # --- 精靈第⑧關依時間驗證（2026-11 AF6；設計 §2.7、§2.11；施工圖 W3b；全部暫定，畫面標「暫定」）---
    batch_skill_margin: float = 0.10      # 「贏」＝驗證批的誤差（RMSE）至少比基準小這個比例（兩個基準都贏才顯示預測值）；
                                          # 和 AF5b 的 recommend_rmse_frac 是同一個判斷值，待 AF5b 定稿後只留一個（W3b §1.3 第 27 點）
    batch_skill_min_r2: float = 0.5       # 兩個基準都贏而且驗證 R² ≥ 這個值才寫「有預測力」（否則「有一點預測力」；沿用 P2 設計的暫定值）
    batch_valid_few: int = 20             # 驗證批 ≥ batch_valid_min 但少於這個數：結論旁寫「批數少，只能當參考」
    batch_valid_flag_frac: float = 0.2    # 畫面警語：正常的驗證批被標「製程指標超出建模範圍」超過這個比例就寫警語、卡 3 用紅色
                                          # （P2-B1 觸發門檻另外寫死在實驗腳本，不讀這裡；W3b §1.3 第 11 點）
    batch_g2_min_judged: int = 5          # 「製程與品質的關係有沒有變」可判斷的批少於這個數 → 寫「資料不足」、不用綠燈
```

**和 AF5b 對齊（待 AF5b 定稿）**：動工時若 AF5b 已 commit `recommend_rmse_frac`（「依時間的 RMSE ≤ 兩個基準中較好者的這個倍數」＝贏兩個基準各 10%），就**不加** `batch_skill_margin`：`skill_verdict` 的「贏」改成 `model.rmse <= config.recommend_rmse_frac × base.rmse`，T-W3b-1 (j) 改成 `Config(recommend_rmse_frac=0.8)`，畫面的「10%」照 `1 − recommend_rmse_frac` 印；devlog 記一句。AF5b 沒有這個欄位（或意義不同）時照上面加 `batch_skill_margin`。

### 3.2 `src/health_index/batch_avm/feature_select.py`（加 5 個純函式；模組說明補「AF6 加第⑧關的判斷」一句）

```python
def skill_verdict(model: dict, last_value: dict, mean: dict, *, n_valid: int, config: Config = DEFAULT) -> dict:
    """第⑧關的結論（設計 §2.7 K5「兩件事分開判」）：輸入是三個 ``rmse_r2`` 的結果（同一組驗證批）。

    「贏」＝``base.rmse > 0 and model.rmse <= (1 − config.batch_skill_margin) × base.rmse``（剛好 10% 算贏；不另加浮點容許：
    RMSE 的比值不像第⑦關的等級相關那樣常常剛好落在門檻上，加了容許反而讓「剛好 10%」的變異測不出來）。

    Returns:
        ``{"status", "show_prediction", "do_g2", "beats_last", "beats_mean", "few", "margin", "min_r2", "valid_min",
        "valid_few", "n_valid"}``：
        - n_valid < ``config.batch_valid_min`` → status ``"too_few"``，show_prediction＝do_g2＝False（beats_* 照算、只當紀錄）；
        - 兩個都贏 → ``"skill"``（model.r2 不是 None 而且 ≥ ``batch_skill_min_r2``）或 ``"some_skill"``；show＝True、do_g2＝True；
        - 只贏全期平均 → ``"below_last"``；show＝False、do_g2＝True；
        - 只贏前一批化驗值 → ``"below_mean"``；show＝False、do_g2＝False；
        - 都沒贏 → ``"none"``；show＝False、do_g2＝False。
        ``few``＝status 不是 too_few 而且 n_valid < ``config.batch_valid_few``（畫面寫「批數少，只能當參考」）。
    """


def holdout_sequence(order, *, train_ids, dropped_ids, valid_ids, evaluated_ids) -> dict:
    """第⑧關「前一批化驗值」的序列（W3b Q4 (a′)，主代理 2026-11-03 擇定）：序列＝``order``（依取樣時間排好的批號，例如切批結果
    的 ``batch_ids``）裡屬於 ``train_ids``、``dropped_ids``（建模側與驗證批共用製程列、沒拿去建模的 Gold）或 ``valid_ids``（驗證側
    的 Gold，指標算不出的也在內）的批，順序照 ``order``。Gold 排除的批不在序列裡（化驗值可能是錯值，不能當下一批的基準）。

    Returns:
        ``{"ids": 序列的批號, "eval_idx": evaluated_ids 在序列裡的位置（照序列的順序）, "mean_idx": train_ids 在序列裡的位置}``。

    Raises:
        ValueError: 任一批號不在 ``order`` 裡或重複；``train_ids``、``dropped_ids``、``valid_ids`` 互相重疊；``evaluated_ids`` 不是
            ``valid_ids`` 的子集；``train_ids`` 或 ``evaluated_ids`` 是空的；序列的第一批是要評的批（沒有上一批）。
    """


def holdout_skill(y_seq, eval_idx, mean_idx, yhat, *, config: Config = DEFAULT) -> dict:
    """第⑧關的成績：驗證批上的模型與兩個基準（設計 §2.7「計算」；W3b Q4 (a′)）。``y_seq``＝``holdout_sequence`` 的序列的化驗值
    （全部要有限）；``yhat``＝``eval_idx`` 那些批的預測值（同順序）。基準＝``baselines(y_seq, eval_idx, mean_idx)``（前一批化驗值
    ＝序列裡的前一個；全期平均＝``mean_idx``〔建模用的批〕的平均）；三者用 ``rmse_r2``（R² 分母＝被評的驗證批自己的平均）。

    Returns:
        ``{"model", "last_value", "mean"（各為 rmse_r2）, "n_train"（＝len(mean_idx)）, "n_valid"（＝len(eval_idx)）,
        "verdict"（skill_verdict）}``。

    Raises:
        ValueError: 照 ``baselines``、``rmse_r2``（含非有限值、長度不同、空的、索引越界或重疊）。
    """


def band_coverage(y, lo, hi, *, y_ref) -> dict:
    """驗證批上實際落在可信範圍內的比例（設計 §2.7 K6；兩端都算在內），以及範圍有多寬（審查 B 建議：沒有預測力的模型範圍寬到
    接近整個化驗值的分布，覆蓋照樣高）。``lo``／``hi`` 有任何 None（CV+ 不可用、沒有可信範圍）→ ``available`` False。寬度的
    分母用 ``y_ref``＝**建模用的批**的化驗值（第 2.1 版，審查 B 複核：驗證期只有幾十批，驗證期比較平穩時好模型的範圍會看起來很寬）。

    Returns:
        ``{"available", "k"（落在內的批數或 None）, "n", "frac"（或 None）, "mean_width"（hi − lo 的平均或 None）,
        "width_over_sd"（mean_width ÷ y_ref 的標準差〔ddof=0〕；標準差 < NEAR_CONSTANT_STD 或不可用 → None）}``。

    Raises:
        ValueError: y、lo、hi 長度不同；y_ref 是空的或含非有限值。
    """


def deviation_rank(x_row, X_train, columns, *, top: int = 10) -> list[dict]:
    """這一批每個指標偏離建模用的批多少（設計 §2.8「各 X 指標偏離建模資料多少」排行，試用回報 R-23 的呈現原則；不受降維影響）。
    平均、標準差（ddof=0）只用建模用的批。每個指標：``sigma``＝(x − 平均) ÷ 標準差（標準差 < ``NEAR_CONSTANT_STD`` → None）、
    ``diff``＝x − 平均（原單位）、``rel``＝diff ÷ 平均的絕對值（絕對值 < 1e−12 → None）。依 sigma 的絕對值由大到小（None 排最後，
    同分依欄序），回前 ``top`` 個：``{"column", "value", "mean", "diff", "sigma", "rel"}``。
    """
```

### 3.3 `src/health_index/batch_avm/recipe.py`（加 5 個欄位、3 個函式；切批與 `apply_recipe` 一行不改）

1. 常數：
   - `MODEL_ALGORITHM = 'batch-avm-v1'`（**新存的模型**寫這個）；`MODEL_ALGORITHMS = ('batch-avm-v1',)`（**這一版認得的**；只能往後加，P2-B1 落地時加新的一個、`MODEL_ALGORITHM` 換成新的；§1.3 第 10 點、§4.7）。
   - `RECORD_KEYS = ('selection', 'gold', 'model', 'labels', 'validation')`；`_KEYS` 接上 `RECORD_KEYS`。
   - `_GOLD_KEYS = ('ids', 'excluded', 'basis', 'by')`；`_MODEL_KEYS = ('mapping_kind', 'cv_fold_mode', 'cv_folds', 'alpha', 'n_train', 'n_features', 'reduced', 'algorithm')`；`_LABEL_KEYS = ('line', 'product', 'part', 'item', 'name', 'version', 'model_id', 'created_at', 'created_by')`；`_VALIDATION_KEYS = ('fingerprint', 'parts', 'log', 'first_seen', 'current', 'changes_after_validation', 'n_changes', 'n_changes_at_validation', 'n_settings', 'n_validations', 'coverage', 'valid_flagged', 'g1_flagged', 'manual_excluded', 'unused_after_modeling', 'interleaved', 'skipped_nonfinite')`；`_LOG_KEYS = ('key', 'entry_id')`。
2. `BatchRecipe` 在 `split` 之後加 `selection: dict | None = None`、`gold`、`model`、`labels`、`validation`（都預設 None；`:55` 的註解改成「W3b／AF6：存成模型時填，第三類（只是紀錄），`apply_recipe` 不讀」）。模組說明的第三類補上這五段。
3. `recipe_to_dict` 多輸出這五個鍵（`copy.deepcopy`）。
4. `recipe_from_dict`：`_exact_keys(d, _KEYS, '配方')` 自然收新鍵；在 `routine_used`／`split` 的型別檢查之後，每一段要是一組設定或 None（「配方的 {k} 要是一組設定或空的。」），再 `_check_record(sections, data=…, features=…, split=…, routine_used=…)`，通過才放進 `BatchRecipe`。
5. `_check_record`（私有；`with_record` 與 `recipe_from_dict` 共用，全部白話 `ValueError`）：
   - 五段全是 None → 通過（切批配方，例如第②關的草稿、第④關的配方）。
   - 有任何一段不是 None → 五段都要是 dict，否則「存成模型的配方要五段（selection、gold、model、labels、validation）都有，不能只記一部分。」；而且 `split`、`routine_used` 要是 dict、`features.stats`、`features.selected` 不能是空的，否則「存成模型的配方少了分割點、例行時刻或每批特徵的做法。」
   - `selection`：要有 `selected`（list[str]）與 `scores`（dict 或 None）；`set(selected) == set(features.selected)` 而且沒有重複，否則「配方的 selection.selected 和 features.selected 不同（第⑦關採用的指標要和模型的特徵一樣）。」；其他鍵不檢查（第⑦關的紀錄，AF5b 會加）。
   - `gold`：鍵剛好是 `_GOLD_KEYS`（`_exact_keys`）；`ids` 非空 list[str]、`excluded` 是 {str: str}、兩者不相交；`basis`、`by` 是非空字串。
   - `model`：鍵剛好是 `_MODEL_KEYS`；`mapping_kind` ∈ {'pls', 'gpr'}；`cv_fold_mode` ∈ {'interleaved', 'time_block'}；`cv_folds` 是 None 或 ≥ 2 的整數；`alpha` 在 (0, 1)；`n_train` ≥ 2 的整數；`n_features` ＝ `len(features.selected)`；`reduced` 是布林；**`algorithm not in MODEL_ALGORITHMS`** →「這一版程式不認得模型算法「{}」。」。
   - `labels`：鍵剛好是 `_LABEL_KEYS`；`line`、`product`、`part` 去頭尾空白後 1～40 字；`item == data['item']`（否則「配方的 labels.item 要和資料來源的化驗項目相同。」）；`name` 1～100 字；`version` 是 ≥ 1 的整數（布林不算）；`model_id` 是 32 位小寫十六進位；`created_at` 非空字串；`created_by` 1～40 字。
   - `validation`：鍵剛好是 `_VALIDATION_KEYS`；`fingerprint` 是 64 位十六進位；`changes_after_validation` 是 list、`n_changes == len(changes_after_validation)`；`n_validations` 是整數（布林不算）而且 ≥ `n_changes + 1`；`n_changes_at_validation` 是 0～`n_changes` 的整數；`n_settings` 是 1～`n_changes + 1` 的整數；`current` 是 dict 而且 `current['fingerprint'] == fingerprint`；`first_seen` 是 dict；`log` 的鍵剛好是 `_LOG_KEYS`、`log['key']` 是 3 個字串的 list、`log['entry_id']` 是 32 位小寫十六進位而且等於 `current['id']`。
6. 新函式：

```python
def with_features(recipe: BatchRecipe, stats, selected) -> BatchRecipe:
    """回新配方：features.stats＝第⑤關的統計量、features.selected＝模型的特徵欄（W3b；交接 AF4、AF5a 的 features 欄）。照
    build_recipe 的檢查（_names、_check_features：stats ⊂ STATS、selected ⊂ 參數 × 統計量、不重複；集合擋下）。"""


def with_record(recipe: BatchRecipe, *, selection, gold, model, labels, validation) -> BatchRecipe:
    """回新配方：填五段模型紀錄（每段先 _plain：numpy 轉 Python、tuple 轉 list），再 _check_record。apply_recipe 不讀這五段。"""


def normalize_intervals(modeling, excluded) -> dict:
    """畫面存的區間 → 配方的寫法 {"modeling": None 或 [[UTC ISO, UTC ISO], …], "excluded": […]}（與 build_recipe 同一個
    _iso_intervals）；第⑨關比對「畫面上的框選和模型的配方一樣嗎」用。"""
```

### 3.4 新 `src/health_index/batch_avm/store.py`（模型壓縮檔與驗證紀錄的寫、讀、取號；只 import 標準庫、`joblib`、`..deploy.filelock`、`.recipe`）

模組說明寫：為何存在（設計 §2.8：版本號在鎖內取號、存過的檔不覆蓋、載入前核對摘要；W3b Q6 (c)：看過驗證成績後改設定的紀錄存在伺服器上；AF9a 即時入口不能 import `frontend`，所以放在 `batch_avm`）、方向「批次 → 共用」、主路徑不得 import（隔離測試照舊）、只讀本機自己產生的檔（不開上傳端點）、鎖檔與資料夾的位置（§1.3 第 17 點：鎖在資料夾旁邊，因為 `storage` 會數資料夾裡的每個檔）。

```python
SCHEMA_VERSION = 2
KIND_MODEL = 'batch_model'
ID_PATTERN = re.compile(r'[a-f0-9]{32}')
SHA_PATTERN = re.compile(r'[a-f0-9]{64}')
LOG_SCHEMA_VERSION = 1
_open = zipfile.ZipFile          # 測試換成「第一次丟 PermissionError」的版本（T-W3b-16）
_RETRY_ATTEMPTS, _RETRY_FIRST = 6, 0.02   # 照 data_workspace._read_settled：0.02、0.04…秒，最多約 0.6 秒


def label_key(line, product, part, item) -> str:
    """版本號依這個鍵各自計數（設計 §2.8：線別＋產品別＋料號別＋化驗項目，正規化後相接）。每一項：NFKC（全形英數字變半形）、
    去頭尾空白、連續空白收成一個、casefold；四項用 '\\x1f' 相接。例：(' L1 ', 'Ａ', 'P-1', '純度') 與 ('l1', 'a', 'p-1', '純度') 相同。"""


def archive_path(folder, analysis_id) -> Path:
    """<folder>/<id>.zip；id 不是 32 位小寫十六進位 → ValueError('無效的分析編號。')（沿用 batch_analysis._path 的字）。"""


def _retry(fn):
    """呼叫 fn()；**只有 PermissionError** 照 _RETRY_FIRST 起加倍的間隔重試，共 _RETRY_ATTEMPTS 次，仍失敗照原樣丟出（和
    data_workspace._read_settled 一樣；第 2.1 版，審查 A 複核：永久性的錯誤多等 0.6 秒也沒用）。其他 OSError
    （含 FileNotFoundError）不重試、直接丟出，呼叫端也不跳過（只有 next_version 跳過 FileNotFoundError，見下）。壞 zip
    （zipfile.BadZipFile）、少了成員（KeyError）不是 OSError，不重試，由呼叫端決定。理由：Windows 上剛換名的檔被別人讀時會短暫
    PermissionError（devlog 2026-10-31 `_seal` 第 2 種情況實測；防毒這類外部程式短暫鎖檔也是）；跳過這種檔會算出重複的版本號
    （審查 A 必修 3）。"""


def _read_member(path: Path, member: str) -> bytes:
    """_retry(lambda: 用 _open(path) 開壓縮檔、讀 member)。只讀需要的那一個成員（next_version 掃描時不讀 model.joblib）。"""


def write_archive(path: Path, report: dict, payload: bytes, *, overwrite: bool) -> None:
    """寫一個壓縮檔：report.json（json.dumps(..., ensure_ascii=False, allow_nan=False)）＋model.joblib（payload 原樣），
    ZIP_DEFLATED。**開頭一律 path.parent.mkdir(parents=True, exist_ok=True)**（v1、v2 共用；file_lock 不會建出 batch_analyses/，
    新安裝第一次保存就是 v2；審查 A 必修 2）。暫存檔一律 path.with_suffix(f'.{uuid4().hex}.tmp')（＝<id>.<uuid>.tmp，名字結尾
    一律 .tmp，備份與匯入跳過；照現有 save_analysis 的寫法），寫完換名，暫存檔在 finally 刪掉。overwrite=True（v1 簡易設定，照舊）
    → os.replace；overwrite=False（v2 模型）→ 目的地已存在就 ValueError('這個模型檔已經存在，不覆蓋。')，否則 os.rename。
    **「先查存在、再換名」只有在鎖裡才安全**（POSIX 的 os.rename 會默默蓋掉同名檔；Windows 會拒絕），呼叫端一律持有
    file_lock(資料夾)。"""


def read_json(folder, analysis_id) -> dict:
    """讀壓縮檔裡的 report.json（_read_member，有重試；不檢查版本；JSON 錯誤照原樣往上拋）。"""


def next_version(folder, key: str) -> int:
    """掃 folder 的 *.zip（資料夾不存在 → 1），只看 schema_version==2、kind==KIND_MODEL、label_key==key 的 report.json，回最大
    version＋1（沒有就 1）。**跳過**：壞 zip、少了 report.json、JSON 錯誤、不是 dict、缺 schema_version／kind／label_key／version
    或 version 不是 ≥ 1 的整數、FileNotFoundError（掃描到讀取之間被刪掉：鎖裡的寫入都用新檔名或在鎖裡覆寫，找不到檔不會是
    「暫時的」；被刪掉的版本號會再被用到，和手動刪檔一樣，§4.4）。**不跳過**：PermissionError（_retry 重試約 0.6 秒後仍失敗）與
    其他 OSError（不重試）→ 往上拋（呼叫端翻成「保存未完成：剛好讀不到已存的檔案（檔名）…請再按一次保存」）。成本 O(檔數)：
    每個檔只讀 report.json。"""


def check_model_report(report: dict, analysis_id: str) -> dict:
    """v2 報告的形狀與前後一致（讀檔與寫檔前都用）：kind==KIND_MODEL；id==analysis_id==model_id==labels.model_id；version 是 ≥1
    的整數而且等於 labels.version 與 recipe.labels.version；labels == recipe['labels']；validation == recipe['validation']；
    title == labels.name；created_at == labels.created_at；label_key == label_key(labels 的四項)；model_sha256 是 64 位十六進位；
    recipe_from_dict(report['recipe']) 通過。不符 → ValueError('分析檔內容前後不一致，請檢查保存檔案。')（recipe_from_dict 的
    白話照原樣）。回 report。"""


def save_model(folder, *, key: str, model_id: str, payload: bytes, build: Callable[[int], dict]) -> dict:
    """在 file_lock(str(Path(folder))) 裡（鎖檔＝<folder>.lock，在資料夾旁邊；W3b §1.3 第 17 點）：v = next_version(folder, key)；
    report = build(v)；report['model_sha256'] = sha256(payload)；**寫檔前確認讀得回來**：check_model_report(json.loads(json.dumps(
    report, ensure_ascii=False, allow_nan=False)), model_id)，再核對 schema_version==2、version==v、label_key==key（不符 → ValueError，
    是程式錯誤，不寫檔；審查 A 建議 6）；write_archive(archive_path(folder, model_id), report, payload, overwrite=False)。取號與寫入
    在同一個鎖裡（設計 §2.8，審查 A 複驗 A2-S-lock）。回 {"id", "model_id", "version"}。LockBusy、OSError 照原樣往上拋（呼叫端翻成
    白話）。"""


def load_trusted(folder, analysis_id, sha256: str | None) -> Any:
    """_read_member(…, 'model.joblib') 讀位元組；sha256 不是 None 時先比對，不符 → ValueError('模型檔和保存時記的摘要不符（可能
    被改過或損壞），不載入。')；再 joblib.load（只用在本機自己產生的檔）。"""


# ---- 看過驗證成績後改設定的紀錄（W3b Q6 (c)；§4.6）----

def log_key(dataset, machine, item) -> list[str]:
    """[資料集名稱, 機台, 化驗項目]（都轉字串）。自家資料的資料集名稱是 ws-<資料版本 32 位十六進位>-m<機台序號>，所以已經依資料
    版本分開；示範資料是固定名稱（例如 tep_tp）。"""


def log_path(folder, key: list[str]) -> Path:
    """<folder>/<sha256(json.dumps(key, ensure_ascii=False, separators=(',', ':'))) 前 32 位>.json。"""


def append_validation(folder, key: list[str], entry: dict) -> list[dict]:
    """在 file_lock(str(Path(folder))) 裡（鎖檔＝<folder>.lock，在資料夾旁邊）：讀 log_path（_retry；沒有檔＝空）→ 檢查
    {"schema_version": LOG_SCHEMA_VERSION, "key": key, "entries": list} → entries 加上 entry → folder.mkdir(parents=True,
    exist_ok=True) → 寫 <name>.<uuid>.tmp（json.dumps(..., ensure_ascii=False, allow_nan=False)）→ os.replace（**暫存檔在
    finally 刪掉**，照 write_archive；第 2.1 版）→ 回全部 entries（含這一筆，依時間）。**壞檔**＝不是 UTF-8 的 JSON（例如寫入
    亂碼）、不是 dict、schema_version 不是 LOG_SCHEMA_VERSION（例如 2）、key 和這份資料不同、entries 不是 list → ValueError(
    '這份資料的驗證紀錄檔讀不出來或內容不對（{檔名}），沒有覆寫；請工程師檢查，或從備份還原這個檔。')，**檔案一個位元組都不動**
    （Rule 12：不悄悄重來、次數歸零；T-W3b-20）。LockBusy、OSError 照原樣往上拋。"""


def read_validations(folder, key: list[str]) -> list[dict]:
    """同一個鎖裡讀（讀寫都在鎖裡：Windows 上 os.replace 碰到別的執行緒開著的檔會 PermissionError）；沒有檔 → []；壞檔（同
    append_validation 的定義）照同一句丟 ValueError，不動檔案。"""
```

### 3.5 `frontend/batch_wizard.py`：第⑦關（小改）

1. `fit_from_job`：以化驗切批時 `fit_batch_model(Xg[ok], yg[ok], columns=feat_cols, cv_fold_mode="time_block")`；固定時長那支照舊（不傳，interleaved；簡易設定逐位不變）。以化驗切批時 `_MODEL_META[tok]` 多記 `"cut_tok": cut_tok`（不寫進報告，§3.9 會濾掉；第⑧關核對用；固定時長那支不加，簡易設定存的設定不變）。
2. 同一處，以化驗切批時：`gold_idx`（全部 Gold 的位置）不變，改成 `review = golden_eligibility(rows, gold_idx, gold_idx, c["y"])`、`selection = {"selected": list(rows), "stable": list(gold_idx), "qualified": list(gold_idx)}`（§1.3 第 14 點）。`review` 的計算要移到 `gold_idx` 算好之後；`review_note`、`gold` 鍵不變。
3. `_bw_fit` 的「可信帶」那句：**以化驗切批的模型**改成下面三種之一（固定時長那支一字不改，`test_fit_callback_shows_computed_cvplus_floor_not_fixed_80` 照舊綠）：
   - CV+ 可用：`LAB_BAND_TEXT.format(k=m.cv_.n_folds_effective_)`，`LAB_BAND_TEXT = "✓ 可信範圍：用建模用的批依時間分 {k} 塊算（時間前後相依時，這個範圍沒有理論保證）；驗證用的批實際有幾成落在範圍內，第⑧關會寫。"`
   - 建模用的批 < `cv_plus_min_obs`：照舊「⚠ 建模用的批不到 20 批，算不出可信範圍：只有預測值，沒有可信範圍。」
   - 其他不可用：照舊「⚠ 算不出可信範圍（建模用的批分不出足夠的折）：只有預測值，沒有可信範圍。」
   工程細節多一行 `LAB_BAND_TECH = "可信範圍的算法：CV+，依時間連續分 {k} 塊（time_block）；K 折 CV+ 的理論最壞覆蓋只在批與批可交換時成立，這裡不顯示。"`（CV+ 可用時）。
4. `LAB_FIT_DONE = "建模已完成。請按「下一步」到第⑧關，用驗證用的批（分割點以後，建模時完全沒用到）考一次這個模型。"`（`LAB_FIT_SCORED`、`LAB_FIT_UNSCORED` 照舊接在後面）。
5. 模組說明（`:1-19`）：第⑦關「建模也在 AF6 搬到第⑧關」那句改成「建模留在第⑦關（W3b §1.3 第 1 點）；第⑧關依時間驗證、第⑨關保存模型（AF6）」；第⑧⑨關「這一版沿用…白話擋下」整句刪掉。

### 3.6 `frontend/batch_wizard.py`：第⑧關「依時間驗證」

**模組變數**：`VAL_LOG_DIR: str | None = None`（驗證紀錄的資料夾；`register(app, *, val_log_dir)` 設定，`demo_app` 傳 `os.path.join(_MODELS_DIR, 'batch_validation_logs')`，§3.11）。callback 與 `validate_lab_model` **每次呼叫時才讀**這個模組變數（不在 `register` 時抓進 closure），測試才能用 `monkeypatch.setattr(bw, 'VAL_LOG_DIR', …)` 換掉（§5.0）。

**常數**（刪 `LAB_TEST_TEXT`、`LAB_SAVE_TEXT`、`BACK_GOLDEN_TEXT`；改 `SCORE_MISSING`）：

```python
SCORE_MISSING = "找不到這次驗證：可能還沒驗證，或同時開了太多份分析、較早的已被釋放。請回第⑧關重新按「驗證」。"
LAB_RECUT_TEXT = "以化驗切批建的模型不能用固定分鐘數重切來評分：請在逐步設定的第⑧關按「驗證」。"
VALIDATE_INTRO = ("驗證用的批＝第⑥關確認的合格基準裡、分割點以後的批，建模時完全沒用到。按「驗證」，第⑦關建的模型猜這些批的"
                  "化驗值，和兩個最簡單的猜法比：「前一批化驗值」（每一批猜依時間上一個合格基準的實測值）、「全期平均」（猜建模用的批的"
                  "平均）。兩個都贏 10% 以上（誤差至少小 10%，暫定），之後審查與即時才顯示預測值。這份資料的每一次驗證都會記在伺服器上："
                  "看過成績再回頭改設定，次數會被記下來、存進模型（換分頁或重開程式也接著數）。")
VALIDATE_PROMPT = "請按「驗證」。"
FIT_FIRST_TEXT = "請先在第⑦關按「建立模型」。"
LAB_ONLY_MODEL_TEXT = "第⑧關只驗證以化驗切批建的模型：請從第①關重新選資料、切批、建模。"
MODEL_STALE_TEXT = "第⑦關的模型是在別次的每批特徵、合格基準或指標上建的：請回第⑦關重新建立模型，再按「驗證」。"
NO_VALID_TEXT = ("第⑥關沒有留驗證用的批（可用的批太少，或驗證期的批全部被排除）：這一版不能驗證，也不能保存。請回第②關多框一段"
                 "穩定生產的期間，或回第⑥關少排除一些驗證用的批。")
NO_FINITE_VALID_TEXT = "驗證用的批每一批都有指標算不出來（有缺值，例如變異係數遇到平均接近 0）：不能驗證。請回第⑤關換統計量。"
VAL_LOG_UNSET_TEXT = "驗證紀錄的資料夾沒有設定（程式設定錯誤）：這次驗證不算數，請通知工程師。"
VAL_LOG_FAIL_TEXT = "驗證紀錄寫不進去（{e}）：這次驗證不算數、結果不顯示，請再按一次「驗證」。"
VERDICT_TITLE = {"skill": "有預測力", "some_skill": "有一點預測力", "below_last": "預測沒有明顯贏過上一批化驗值",
                 "below_mean": "比上一批化驗值好，但沒有明顯贏過全期平均", "none": "沒有預測力", "too_few": "驗證批太少，不能判斷"}
FEW_VALID_TEXT = "驗證用只有 {n} 批（少於 {few} 批，暫定）：批數少，結論只能當參考。"
PRED_TEXT = {
    "show": "預測值：兩個最簡單的猜法都贏 10% 以上（誤差至少小 10%，暫定），之後審查與即時會顯示預測值。",
    "below_last": "預測值：不顯示——沒有明顯贏過上一批化驗值（贏＝誤差至少小 10%，暫定）。",
    "below_mean": "預測值：不顯示——比上一批化驗值好，但沒有明顯贏過全期平均（化驗值前後幾乎不相關時常見）。",
    "none": "預測值：不顯示——兩個最簡單的猜法都沒有明顯贏過（贏＝誤差至少小 10%，暫定）。",
    "too_few": "預測值：不顯示——驗證用只有 {n} 批，至少 {vmin} 批才判斷（暫定）。"}
G2_TEXT = {
    "off_mean": "製程與品質的關係有沒有變：不做——模型連全期平均都沒有明顯贏過，關係檢查沒有意義（可判斷 0／{n} 批）。",
    "off_few": "製程與品質的關係有沒有變：不做——驗證批太少（可判斷 0／{n} 批）。",
    "unavailable": "製程與品質的關係有沒有變：資料不足——{reason}（可判斷 0／{n} 批）。",
    "few_judged": "製程與品質的關係有沒有變：資料不足——可判斷 {a}／{n} 批，少於 {amin} 批（暫定）{rest}。{alarm}",
    "alarm": ("製程與品質的關係有沒有變：需確認——殘差（化驗值減預測值）相對建模時已偏移（可判斷 {a}／{n} 批{rest}）；"
              "第⑨關看是哪幾批。"),
    "healthy": "製程與品質的關係有沒有變：未觸發（可判斷 {a}／{n} 批{rest}）。"}
G2_REST_OFF = "{k} 批的製程指標和建模資料差太多，殘差不可信"          # n_off_domain 批（殘差監控的域閘）
G2_REST_WHITEN = "{k} 批因為前後相關的修正要用到前一批，沒有判斷"     # 其餘沒判斷的批（白化吃掉的）
G2_FEW_ALARM = "這 {a} 批裡已有偏移跡象，批數太少不下結論。"
NUMBERS_HEAD = ("", "誤差 RMSE{unit}", "R²", "批數")
NUMBER_ROWS = (("model", "模型"), ("last_value", "前一批化驗值"), ("mean", "全期平均（建模用的批的平均）"))
COMPARE_TEXT = "模型的誤差比「前一批化驗值」{a}、比「全期平均」{b}。"
R2_HELP = ("R²＝比「猜驗證批自己的平均」好多少（1＝全猜對，0＝一樣，負的＝更差）；三列用同一組驗證批、同一個分母。全期平均猜的是"
           "建模用的批的平均、不是驗證批自己的平均，所以它的 R² 通常是負的。10% 與 R² {r2:g} 都是暫定的判斷值。")
INTERLEAVE_TEXT = "建模用的批上（第⑦關）：依時間 {k} 塊 R² {t}、交錯切（類似隨機切）R² {i}。"
INTERLEAVE_NONE = "第⑦關沒有依時間與交錯切的成績可以對照（建模用的批太少，或這個模型沒有經過第⑦關的評分）。"
COVER_TEXT = ("可信範圍：驗證用的 {n} 批裡有 {k} 批的化驗值落在範圍內（{pct}；{n} 批時差 1 批就差 {pp} 個百分點）。範圍是照"
              "「蓋住 {target}」算的；時間前後相依時，這個範圍沒有理論保證。")
COVER_WIDTH = "範圍平均寬約是建模用的批化驗值標準差的 {w:.1f} 倍。"
COVER_HIDDEN = "預測值不顯示時，範圍通常很寬（接近整個化驗值的分布），蓋得住不代表預測準。"
COVER_FEW = "可信範圍：建模用的批不到 {need} 批，算不出可信範圍（這個模型只有預測值）。"
COVER_FOLDS = "可信範圍：建模用的批分不出足夠的折，算不出可信範圍（這個模型只有預測值）。"
FLAG_TEXT = "正常的驗證批被標出：驗證用的批都是確認過的合格基準，其中 {m} 批（{pct}）被標「製程指標超出建模範圍」。"
FLAG_WARN = ("正常的驗證批也常被標出，代表模型的界限太緊或製程已經變了：這一版的界限只用建模用的批自己算，指標多、批數少時，"
             "新的正常批本來就常被標出。先看是哪幾批（第⑨關）：{times}。")
MANUAL_EXCLUDED_TEXT = "驗證期人工排除 {n} 批（框選 {a} 批、Gold {b} 批）"   # 第⑥關 gold_result 用同一句，字不變
MANUAL_SHARE_TEXT = "，占驗證期 {d} 批的 {pct}"
UNUSED_AFTER_TEXT = ("第②關框選的最後一個建模區間到 {end} 為止，之後還有 {m} 筆例行化驗沒有用（沒拿來建模、也沒拿來驗證）："
                     "把建模區間的結尾往前收，驗證就少考了這一段。")
CHANGES_ZERO = ("看過驗證成績後改設定：0 次（這份資料在這台伺服器上共驗證 {v} 次，設定都相同；之後改了設定再驗證，次數會寫在這裡，"
                "也會存進模型）。")
CHANGES_TEXT = ("看過驗證成績後改設定：{k} 次、試過 {d} 組不同設定（這份資料在這台伺服器上共驗證 {v} 次，誰驗證的都算；改了：{what}；"
                "第一次看到的結論是「{first}」，{first_at}，{first_by}）。看過成績再回頭改，驗證就變成挑設定，成績會偏好看。")
CHANGES_AT_VALIDATION = ("這個模型驗證當下是 {k0} 次；到保存時共 {k} 次（之後又有人在這份資料上驗證了別的設定，保存前看過的都算進"
                         "挑選）。")
NO_USER = "沒填目前使用者"
PART_ZH = {"split": "第②關的切批設定或框選、第③關的參數", "gold": "第⑥關的合格基準（Gold）", "stats": "第⑤關的統計量",
           "features": "第⑦關的指標"}
VALID_ONLY_TEXT = "驗證用的批全部來自建模資料裡沒出現過的段（第②關框的建模區間）：成績差是正常的，代表模型不能外推到新的操作條件。"
SKIPPED_TEXT = ("驗證用的批裡有 {n} 批的指標算不出來（有缺值，例如變異係數遇到平均接近 0），不評（它們的化驗值仍當下一批的"
                "「前一批化驗值」）：{times}。")
NEXT_TEXT = "看完結論，按「下一步」到第⑨關看每一批並保存模型。"
G1_TECH = ("化驗值本身有沒有偏（未校準，可能常誤報）：驗證用的批裡 {g} 批被標出。這項檢查還沒有校準（化驗值前後批相關時常誤報），"
           "所以不放在主畫面，也不算進上面的批數。")
G1_TECH_NA = "化驗值本身有沒有偏（未校準，可能常誤報）：沒有算（{reason}）。"
CHECK_NAMES = {"t2": "T²（指標整體離中心多遠）", "spe": "SPE（指標之間的關係）", "leverage": "leverage（離建模資料太遠）"}
CHECK_INVALID = "{name}：這項檢查目前無效（{why}），不算進批數。"
CHECK_WHY = {"spe": "控制限是 0：主成分全保留，指標之間的關係已含在 T² 那一項（全空間的距離），SPE 沒有東西可以另外算",
             "leverage": "界限 {lim:.3g} 大於 1：指標數接近或超過建模用的批數"}
REDUCED_SPE_TECH = ("這個模型先降維：SPE 只在保留下來的方向上算，看不到降維時丟掉的方向（P2 `draft_B.md` §1.2 第 2 點；P2-B1 要修的"
                    "就是這個），所以「有效的檢查都在建模範圍內」在這種情況下比字面上弱。")
LOG_SCOPE_DEMO = ("這是示範資料：名稱固定，這台伺服器上大家用它練習的驗證都記在同一份紀錄裡，次數會一直累加；拿自家資料建模時，"
                  "才是那份資料自己的次數。")
FLAG_TECH = "驗證期被標出的批（只算有效的檢查：{checks}）：{times}。"
MODEL_TECH = "模型：{kind}；可信範圍：CV+，依時間連續分塊（{k}）；R²＝1 − Σ(實測−預測)² ÷ Σ(實測−驗證批的平均)²。"
LOG_SCOPE_TECH = ("看過驗證成績後改設定的次數以這份資料（資料版本、機台、化驗項目）為單位、記在伺服器上：換分頁、重開瀏覽器或程式都"
                  "接著數；同一段資料重新匯入會變成新的資料版本，從 0 數；從較舊的備份還原時，次數回到備份當時；兩個人輪流驗證不同"
                  "設定時，相鄰兩次不同就算一次。")
```

`gold_result`（第⑥關）的「驗證期人工排除…」改用同一個 `MANUAL_EXCLUDED_TEXT.format(...)`（輸出逐字相同；既有 `test_batch_wizard_lab.py:1059`、`:1077` 的斷言不變）；比例與 `UNUSED_AFTER_TEXT` 只在第⑧關與歷史分析寫。

**純函式**：

```python
def validate_lab_model(model_tok, cut_tok, job_tok, gold, *, by: str = "", log_dir=None) -> tuple[int, dict]:
    """第⑧關（設計 §2.7；W3b §3.6）：用第⑥關分割點以後的驗證用的批，考一次第⑦關建的模型；不重切、不重建模型。先記進伺服器上的
    驗證紀錄（§4.6），記成功才放進 _SCORES；回 (token, res)——呼叫端直接用 res，不再從 _SCORES 拿（_SCORES 只有 4 格，中間可能被
    擠掉；審查 A 建議 10）。log_dir 是 None 時用模組變數 VAL_LOG_DIR。

    Raises:
        ValueError、CacheMiss：白話（FIT_FIRST_TEXT、MODEL_MISSING、LAB_ONLY_MODEL_TEXT、VAL_LOG_UNSET_TEXT、照 _done_job／
        _lab_cut／_gold_training_rows、MODEL_STALE_TEXT、NO_VALID_TEXT、NO_FINITE_VALID_TEXT、VAL_LOG_FAIL_TEXT、紀錄檔壞了時
        store 的那句）。
    """
```

步驟：
1. `model_tok is None` → `FIT_FIRST_TEXT`。`m, cols, gx, gy = _MODELS[model_tok]`、`meta = _MODEL_META[model_tok]`（找不到丟 `CacheMiss`）。`is_lab_transform(meta["transform"])` 不成立 → `LAB_ONLY_MODEL_TEXT`。`log_dir = log_dir or VAL_LOG_DIR`；還是 None → `ValueError(VAL_LOG_UNSET_TEXT)`。
2. `j = _done_job(job_tok, cut_tok)`、`c = _lab_cut(cut_tok)`、`rows, split = _gold_training_rows(c, cut_tok, gold)`（伺服器從 `gold["gold"]` 重算、指紋要相同）。下列任一不成立 → `MODEL_STALE_TEXT`：`meta["cut_tok"] == cut_tok`、`meta["transform"] == j["transform"]`、`meta["gold"]["fingerprint"] == split["fingerprint"]`、`list(meta["gold"]["gold"]) == list(gold["gold"])`、`list(meta["gold"]["train_rows"]) == list(rows)`、`sorted((meta.get("feature_select") or {}).get("selected") or []) == sorted(cols)`。
3. `valid = list(split["valid_ids"])`（**伺服器重算的**；瀏覽器送回的 `gold["split"]` 一律不讀）；空的 → `NO_VALID_TEXT`。`where = {sid: i}`（`c["batch_ids"]`）；`Xv = j["xs"][cols].to_numpy(dtype=float)[valid 的位置]`、`yv = c["y"][同]`；`finite = np.isfinite(Xv).all(axis=1)`；`skipped`＝不 finite 的批號；全部不 finite → `NO_FINITE_VALID_TEXT`；`evaluated`＝finite 的批號（依時間）；`ids`、`Xv`、`yv` 只留 finite 的（§1.3 第 13 點）。
4. `res = score_batches(m, Xv)`；`yhat` 取自 `res["batches"]`；`seq = fs.holdout_sequence(c["batch_ids"], train_ids=split["train_ids"], dropped_ids=split["train_dropped_shared_ids"], valid_ids=valid, evaluated_ids=evaluated)`；`y_seq = c["y"][seq["ids"] 在 c["batch_ids"] 的位置]`；`hold = fs.holdout_skill(y_seq, seq["eval_idx"], seq["mean_idx"], yhat)`；`verdict = hold["verdict"]`（Q4 (a′)：交界因共用製程列拿掉的批、指標算不出來的驗證批的化驗值都在序列裡；Gold 排除的批不在）。
5. `flags = [process_flags(b, res["summary"]) for b in res["batches"]]`；`x_out[i] = flags[i]["any"]`（§1.3 第 12 點：只算有效的檢查，G1 與「預測值超出範圍」不算）；`y_out[i] = b.get("yhat_in_range") is False`。
6. `coverage = fs.band_coverage(yv, [b["band_lo"] …], [b["band_hi"] …], y_ref=gy)`（寬度的分母＝建模用的批的化驗值），另記 `reason`：`m.cv_.available` 為 False 時 `"few"`（`m.n_golden_ < DEFAULT.cv_plus_min_obs`）或 `"folds"`。
7. G1：`gy` 有限值 ≥ `DEFAULT.g1_min_golden` 時 `pts = YHistoryMonitor().fit(gy).score(yv)`，`g1 = {**pts["summary"], "n_flagged": sum(p["g1_alarm"] for p in pts["points"])}`；否則 `{"unavailable": f"建模用的化驗值只有 {n} 筆（少於 {DEFAULT.g1_min_golden} 筆）", "n_flagged": None}`。
8. G2：`verdict["do_g2"]` 為真時 `rm = fit_residual_monitor(m, gx, gy)`、`rr = score_residuals(rm, m, Xv, yv)`，`residual = {**rr["summary"], "null_kind": rr["null_kind"]}`（含 `alarm`、`n_measured`、`n_off_domain`；`ValueError` → `{"unavailable": str(e)}`）；為假時 `{"skipped": "too_few" if verdict["status"] == "too_few" else "not_mean"}`，不呼叫殘差監控。
9. 指紋（§4.6）：`parts = {"split": split["fingerprint"], "gold": list(meta["gold"]["gold"]), "stats": sorted(meta["transform"]["stats"]), "features": sorted(cols)}`；`fingerprint = sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()`（和 `time_split` 同一種寫法）。
10. `valid_only_all`：第②關有框建模區間（`c["intervals"]["modeling"]`）時，驗證用的批所屬原框段（`batch_rows.interval`）非空而且全部在 `split["valid_only_intervals"]` 裡；沒框時 False。
11. `recipe = cut_recipe_for_model(c, meta, cols, split)`（下面）。
12. `res.update(...)`（下表），`res["_model_tok"] = model_tok`、`res["_cut_tok"] = cut_tok`、`res["_job_tok"] = job_tok`、`res["_xstar"] = Xv`、`res["_recipe"] = recipe`。
13. **記進伺服器上的驗證紀錄**：`entry = seen_of(res, entry_id=uuid4().hex, by=(by or "").strip()[:LABEL_MAX])`；`entries = store.append_validation(log_dir, res["log_key"], entry)`；例外分三種（第 2.1 版，審查 A 複核）：`LockBusy` → `ValueError(VAL_LOG_FAIL_TEXT.format(e="另一個人正在保存或驗證"))`（`LockBusy` 是 `ValueError` 子類，要先接）；其他 `OSError` → `ValueError(VAL_LOG_FAIL_TEXT.format(e=檔名))`（`Path(e.filename).name`，沒有檔名時寫錯誤種類 `type(e).__name__`）；`ValueError`（紀錄檔壞了）→ **照原樣往上拋 store 的那句**（「…沒有覆寫；請工程師檢查，或從備份還原這個檔。」），不接「請再按一次」——檔案壞了，再按一次沒用。三種都**不放進 `_SCORES`、不回結果**（沒記到的驗證不能讓人看到成績）。成功：`res["_val_entry_id"] = entry["id"]`、`res["_history"] = validation_history(entries, entry["id"])`（畫面用；保存時從紀錄重讀，§3.9）。
14. `tok = next(_token)`；`_SCORES[tok] = res`；回 `(tok, res)`。

| `res` 的鍵（JSON 安全；存進報告的 `results`） | 內容 |
|---|---|
| `kind` | `"lab_validation"` |
| `sample_ids`、`sample_local`、`y`、`x_out`、`y_out`、`flags` | 驗證用的批（finite 的）：批號、當地取樣時間（`batch_rows.local_time`）、化驗值、兩個旗標、`process_flags` 的結果 |
| `holdout`、`coverage`（多 `reason`）、`g1`、`y_monitor`＝`{"residual": …, "g1": g1}` | 步驟 4～8 |
| `holdout_ids` | `seq["ids"]`（基準序列的批號，依時間；紀錄用） |
| `valid_flagged` | `{"n": sum(x_out), "n_valid", "frac", "ids", "local", "warn": frac > DEFAULT.batch_valid_flag_frac, "warn_frac": DEFAULT.batch_valid_flag_frac, "counted": [算進去的檢查，依 t2、spe、leverage], "invalid": [無效而沒算的檢查], "raw": {"t2": t2_over 的批數, "spe": spe_over 的批數, "leverage": leverage 超過界限的批數}, "leverage_informative": ad.get("leverage_informative"), "lev_limit": ad.get("lev_limit")}`（`raw` 照原始旗標數，無效的也數：給工程細節與 P2-B1 的討論用；審查 A 建議 17、審查 B 必修 1） |
| `manual_excluded` | `{"box": split["valid_side_box_excluded_ids"], "gold": split["valid_side_excluded_ids"], "n": 兩者合計, "side": split["n_valid_side"] + len(box), "frac": n ÷ side（side 0 → None）}`（伺服器重算的；`side`＝驗證期的例行批：可用的候選加上只因框選不能用的批） |
| `unused_after_modeling` | `unused_after_modeling(c)` 的結果（下面） |
| `interleaved` | 從 `meta["feature_select"]["scores"]`：**`scores` 是 None 或 `scores["available"]` 不是 True → 一律 `{"available": False, "folds": None, "time_r2": None, "interleaved_r2": None, "gap_warn": False}`**（審查 A 必修 5：`fit_from_job` 直接建的模型 `scores` 是 None；不可用時 `score_feature_set` 沒有 `time`／`interleaved` 鍵）；可用時 `{"available": True, "folds", "time_r2": scores["time"]["model"]["r2"], "interleaved_r2": scores["interleaved"]["model"]["r2"], "gap_warn": bool(scores["gap_warn"])}`（§2.5 只讀這幾個） |
| `skipped_nonfinite`、`skipped_local` | 步驟 3 拿掉的批 |
| `valid_only_all` | 步驟 10 |
| `fingerprint`、`fingerprint_parts`、`log_key`、`validated_at` | 步驟 9；`log_key`＝`store.log_key(c["dataset"], c["machine"], c["item"])`（`c["dataset"]`＝`do_lab_cut` 記的資料集名稱：自家資料是 `ws-<資料版本>-m<機台序號>`）；`validated_at`＝UTC ISO |
| `unit`、`clock`、`tz`、`item`、`machine`、`title` | `c["source"]["unit"]`、`_clock(c)`、`c["rule"]["timezone"]`、`c["item"]`、`c["machine"]`、`c["source"]["title"]` |
| `train_span_local`、`n_train` | 建模用的批第一批、最後一批的當地日期（`YYYY-MM-DD`）、`len(split["train_ids"])` |
| `model_info` | `{"mapping_kind": m.mapping_kind, "cv_fold_mode": m.cv_fold_mode_, "cv_folds": m.cv_.n_folds_effective_ if m.cv_.available else None, "reduced": bool(m.reduced_), "n_features": len(cols), "alpha": float(m.config.cp_alpha)}`（`alpha` 用模型自己的設定，不用 `DEFAULT`；審查 A 建議 7） |

```python
def process_flags(b: dict, summary: dict) -> dict:
    """一批的「製程指標超出建模範圍」（W3b §1.3 第 12 點；審查 B 必修 1）：只算有效的檢查。
    t2＝b["t2_over"]；spe_valid＝not limit_is_zero(summary["spe_lim"])，spe＝spe_valid and b["spe_over"]；
    ad＝summary.get("applicability") or {}，lev_valid＝bool(ad.get("leverage_informative"))，lev＝lev_valid and b["leverage"] 不是
    None and ad.get("lev_limit") 不是 None and b["leverage"] > ad["lev_limit"]；any＝t2 or spe or lev。G1（化驗值偏移）與
    「預測值超出範圍」（yhat_in_range、g3_ad_alarm）一律不看。回 {"t2", "spe", "leverage", "any", "spe_valid", "lev_valid"}。"""


def g2_status(res: dict) -> dict:
    """「製程與品質的關係有沒有變」（W3b §1.3 第 15 點；審查 B 必修 2、複核第 1 條）：n＝len(res["sample_ids"])；
    r＝res["y_monitor"]["residual"]。r 有 skipped → {"label": "不做", "tone": "unknown", "a": 0, "n", "text": G2_TEXT["off_few" 或
    "off_mean"]}；r 有 unavailable →「資料不足」、unknown、a 0、G2_TEXT["unavailable"]；否則 a＝r["n_measured"]、off＝
    r["n_off_domain"]、other＝n − a − off（白化吃掉的批，不會是負的）；rest＝依序把 G2_REST_OFF（off＞0 時）、G2_REST_WHITEN（other
    ＞0 時）各自前面加「；」接起來（a＝n 時是空字串，不寫「其餘」；不用卡 3 給 leverage 的白話名「離建模資料太遠」）。a < DEFAULT.
    batch_g2_min_judged →「資料不足」、G2_TEXT["few_judged"]，tone＝r["alarm"] 為真時 warning（橘色、{alarm}＝G2_FEW_ALARM）、否則
    unknown（{alarm} 空字串）；r["alarm"] →「需確認」、alarm；否則「未觸發」、healthy。回 {"label", "tone", "a", "n", "off", "other",
    "text"}。a＝0 時一定不是 healthy。"""


def unused_after_modeling(c: dict) -> dict:
    """第②關框選的最後一個建模區間結尾之後、沒用到的例行化驗（審查 B 建議；§1.3 第 26 點）：c["intervals"]["merged"] 是 None
    （沒框）→ {"m": 0, "end_local": None}；否則 upper＝merged 最後一段的迄，m＝batch_rows 裡 kind=='routine'、window_end 不是 NaT、
    （window_end − 1 奈秒）≥ upper 的列數（和 time_split 的框選計數同一個錨點，W3a §4.8）；end_local＝upper 的當地時間（_clock 的
    寫法）。回 {"m", "end_local"}。"""


def cut_recipe_for_model(c: dict, meta: dict, cols: list, split: dict) -> dict:
    """這個模型的切批與每批特徵配方（JSON）：recipe_from_dict(c["recipe"]) → with_features(stats=meta["transform"]["stats"],
    selected=cols) → with_outputs(c, split)（routine_used 與 split，交接 AF4）→ recipe_to_dict。"""


def model_recipe(res: dict, meta: dict, *, labels: dict, validation: dict) -> BatchRecipe:
    """保存時：recipe_from_dict(res["_recipe"]) → with_record(
        selection=meta["feature_select"],
        gold={"ids": list(meta["gold"]["gold"]), "excluded": dict(meta["gold"]["excluded"]),
              "basis": meta["gold"]["basis"], "by": meta["gold"]["by"]},
        model={"mapping_kind": mi["mapping_kind"], "cv_fold_mode": mi["cv_fold_mode"], "cv_folds": mi["cv_folds"],
               "alpha": mi["alpha"], "n_train": res["n_train"], "n_features": mi["n_features"],
               "reduced": mi["reduced"], "algorithm": recipe.MODEL_ALGORITHM},   # mi＝res["model_info"]
        labels=labels, validation=validation)。"""


def seen_of(res: dict, *, entry_id: str, by: str) -> dict:
    """驗證紀錄的一筆（§4.6）：{"id": entry_id, "at": res["validated_at"], "by": by, "fingerprint", "parts": res["fingerprint_parts"],
    "status": verdict.status, "n_valid": holdout.n_valid, "min_r2": verdict.min_r2, "model", "last_value", "mean"（三個 rmse_r2）}。"""


def validation_history(entries: list, entry_id: str) -> dict:
    """伺服器上這份資料的驗證紀錄（依時間）→ {"first_seen": entries[0], "current": id＝entry_id 的那一筆（找不到 → None）,
    "changes": [...], "n_changes", "n_changes_at_current"（算到 current 那一筆為止的改動數；current 是 None → None）,
    "n_settings"（全部紀錄裡不同指紋的個數＝試過幾組不同設定）, "n_validations": len(entries)}：相鄰兩筆的指紋不同就記一筆改動
    {"at", "by", "what"（依 split、gold、stats、features 的順序列出 parts 不同的部分）, "fingerprint", "status"}（改回原來的設定也算
    一次：那也是看過成績後的改動）；指紋相同不記。entries 是空的 → ValueError。"""


def validation_record(res: dict, history: dict) -> dict:
    """配方 validation 段（§4.2）：fingerprint、parts、log＝{"key": res["log_key"], "entry_id": history["current"]["id"]}、
    first_seen、current、changes_after_validation＝history["changes"]、n_changes（算到保存那一刻）、n_changes_at_validation＝
    history["n_changes_at_current"]（算到這次驗證為止；第 2.1 版）、n_settings、n_validations、coverage、valid_flagged、
    g1_flagged＝{"n": g1["n_flagged"], "uncalibrated": True}、manual_excluded、unused_after_modeling、interleaved、skipped_nonfinite。
    history["current"] 是 None → ValueError（呼叫端翻成 VAL_LOG_STALE_TEXT）。"""


def verdict_title(seen: dict) -> str:
    """VERDICT_TITLE[seen["status"]]；skill／some_skill 且 seen["model"]["r2"] 不是 None 時接「（驗證 R² {r}，≥ {min}）」或
    「（驗證 R² {r}，< {min}）」：min＝seen["min_r2"] 的 :g（不寫死 0.5；審查 A 建議 3），r＝R² 無條件捨去到小數 2 位
    （decimal.Decimal(repr(r2)).quantize(Decimal("0.01"), rounding=ROUND_FLOOR)），印出來的數不會跑到判斷值的另一側（0.4996 印
    「0.49，< 0.5」、0.5 印「0.50，≥ 0.5」；審查 B 建議）。第⑧關的結論、第⑨關卡 1、「第一次看到的結論」都用這個函式。"""


def validation_view(res: dict, record: dict) -> html.Div:
    """第⑧關的結果（record＝validation_record 的輸出；歷史分析看 v2 報告也用這個，只讀 JSON 安全的鍵）。由上而下：
    1. 粗體「結論：{verdict_title(record["current"])}」；verdict.few 時 wb.notice("請留意", FEW_VALID_TEXT, "warning")；
    2. PRED_TEXT；3. g2_status(res)["text"]；4. 數字表（NUMBERS_HEAD，unit 有就寫「（{unit}）」；三列 NUMBER_ROWS 的 RMSE（.4g）、
    R²（.2f，None 寫 —）、批數）＋COMPARE_TEXT（用既有 _vs）＋R2_HELP；5. INTERLEAVE_TEXT 或 INTERLEAVE_NONE；
    interleaved.gap_warn 時 wb.notice("請留意", GAP_TEXT…, "warning")（既有 GAP_TEXT）；6. COVER_TEXT（pct 照 .0%、pp＝100 ÷ n
    取整數、target 照 1 − model_info.alpha 的 .0%）＋COVER_WIDTH（width_over_sd 不是 None 時）＋COVER_HIDDEN（show_prediction 為假
    時），或 COVER_FEW（need＝cv_plus_min_obs）／COVER_FOLDS；7. FLAG_TEXT；warn 時 wb.notice("請留意", FLAG_WARN（times＝前 20 個
    當地時間，多的寫「等 N 批」，用既有 _times 的寫法）, "warning")；8. MANUAL_EXCLUDED_TEXT＋（side＞0 時）MANUAL_SHARE_TEXT
    （pct 照 .0%）＋（N＞0 時「：驗證期排除越多，驗證越不公正」）＋「。」；unused_after_modeling.m＞0 時 UNUSED_AFTER_TEXT；
    9. CHANGES_ZERO 或 CHANGES_TEXT（v＝n_validations、d＝n_settings；what＝全部 changes 的 what 去重、依 PART_ZH 的順序、用「、」接；
    first＝verdict_title(first_seen)、first_at＝wb.shown_time(first_seen["at"])、first_by＝first_seen["by"] 或 NO_USER）；
    n_changes_at_validation 和 n_changes 不同時接 CHANGES_AT_VALIDATION（k0＝n_changes_at_validation；歷史分析看存檔時才會不同）；
    10. valid_only_all 時 wb.notice("請留意", VALID_ONLY_TEXT, "warning")；11. 有 skipped 時 SKIPPED_TEXT；12. NEXT_TEXT；
    13. html.Details「工程細節」：G1_TECH／G1_TECH_NA、MODEL_TECH（kind 用既有 MODEL_KIND_TECH）、FLAG_TECH（checks＝counted 用
    CHECK_NAMES 的字以「、」接）、valid_flagged.invalid 裡每一項一行 CHECK_INVALID（why＝CHECK_WHY）、原始旗標的批數
    （「原始旗標（含無效的檢查）：T² {t2} 批、SPE {spe} 批、leverage {lev} 批」）、model_info.reduced 時 REDUCED_SPE_TECH、
    LOG_SCOPE_TECH（res["log_key"][0] 不是自家資料〔workspace_datasets.is_own 為假，即示範資料〕時接 LOG_SCOPE_DEMO）。主畫面
    （Details 以外）不得出現 G1、Ŷ、GSI、leverage、CV+、T²、SPE、誠實最壞覆蓋、≥80%。"""
```

**版面**（取代 `bwp8` 的內容）：

```python
html.Div(id="bwp8", style={"display": "none"}, children=_card([
    html.H4(_STEP_TITLES[7], style={"margin": "0 0 8px"}),
    html.Div(VALIDATE_INTRO, className="pg-help"),
    _bbtn("驗證（用驗證用的批考一次）", "bw-val-run", primary=True),
    dcc.Loading(html.Div(VALIDATE_PROMPT, id="bw-val-out", role="status",
                         style={"marginTop": "8px", "fontSize": "13px"}), delay_show=0),
])),
```

拿掉 `bw-tstart`、`bw-tend`、`bw-score-btn`、`bw-msg8`、`bw-test-help`、`bw-back-golden`。第一版的 `dcc.Store(id="bw-val-log")` **不加**（Q6 (c)：紀錄在伺服器上）。

**callback**（取代 `_bw_score`、`_test_start`、`_bw_msg8_reset`，三者刪掉）：

```python
@app.callback(Output("bw-score-token", "data"), Output("bw-val-out", "children"),
              Input("bw-val-run", "n_clicks"),
              State("bw-model", "data"), State("bw-cut-token", "data"), State("bw-job", "data"), State("bw-gold", "data"),
              State(*wb.CURRENT_USER),
              prevent_initial_call=True, running=wb.busy_controls("score") + [
                  (Output("bw-val-run", "children"), "驗證中…", "驗證（用驗證用的批考一次）")])
def _bw_validate(_, model, tok, job, gold, user):
    """「驗證」：重新掛上的按鈕（值 0）不是點擊。tok, res = validate_lab_model(model, tok, job, gold, by=user)（log_dir 用呼叫當下的
    VAL_LOG_DIR）；成功 → (tok, validation_view(res, validation_record(res, res["_history"])))；錯誤（ValueError、CacheMiss）→
    (None, html.Span(str(e), className="pg-inline-feedback"))——驗證失敗時清掉舊的驗證結果，免得存到舊的。"""
```

### 3.7 `frontend/batch_wizard.py`：第⑨關「查看結果並保存模型」

**常數**：

```python
SAVE_NOTICE = ("最後一步：保存模型", "看完下面每一批的結果，確認模型名稱與保存人，再按頁尾「保存模型」。保存後回「歷史分析」可再看；"
               "這不會啟動現場監控。同一組線別、產品別、料號別與化驗項目再存一次，版本號加 1，存過的檔不會被覆蓋。")
NAME_HELP = "預設＝線別／產品別／料號別／化驗項目／建模用的批第一天～最後一天；可改，1～100 字。"
SAVE_BY_HELP = "姓名或工號；照頁首的目前使用者帶入，可改。"
CARD_TITLES = ("這個模型能不能預測化驗值", "製程與品質的關係有沒有變", "預測能不能信")
CARD_G3_X = "{m} 批的製程指標超出建模範圍"
CARD_G3_X_NONE = "製程指標都在建模範圍內"
CARD_G3_X_PARTIAL = "有效的檢查都在建模範圍內"
CARD_G3_LEV_INVALID = "目前批數與指標數下，「離建模資料太遠」這項檢查無效，不算進批數。"
CARD_G3_Y_ON = "預測值超出建模時的範圍：{k} 批。"
CARD_G3_Y_OFF = "預測值收起，這一半不看。"
CARD_G3_WARN = "超過 {frac:.0%}（暫定）：第⑧關寫了可能的原因，先看是哪幾批。"
RESULT_PROMPT = "請先在第⑧關按「驗證」。"
DETAIL_ROWS = ("取樣時間", "化驗值", "預測值", "製程指標", "哪個參數把這一批推出建模範圍")
PUSH_MULTI = "—（多個指標一起偏，看下表）"
DEV_HEAD = ("指標", "這一批", "建模用的批的平均", "差（原單位）", "幾個標準差", "相對差")
DEV_TITLE = "每個指標偏離建模資料多少（前 10 個；依幾個標準差排）"
DEV_NOTE = ("被標出、但每個指標都只偏一點（幾個標準差都不大）時，是指標之間的關係變了：每個參數單看都正常，合起來不像建模資料——"
            "這正是單一參數的管制圖看不到的偏移。")
PRED_HIDDEN = "不顯示（{reason}）"
```

（第一版的 `CARD_G2_OFF`、`CARD_G2`、`LEV_INVALID` 不加：卡 2 改用 `g2_status`；leverage 無效時在卡 3 用 `CARD_G3_LEV_INVALID`〔設計 §2.9 第 6 點〕，SPE 控制限是 0 時卡上不寫〔§1.3 第 12 點〕，兩種都在工程細節用 `CHECK_INVALID` 寫。第二版的 `CARD_G3_INVALID`、`CHECK_PLAIN` 拿掉。）

**純函式**：

```python
def lab_result_cards(res: dict, record: dict) -> html.Div:
    """三張卡（pg-channel-grid）：
    卡 1：strong＝verdict_title(record["current"])、small＝PRED_TEXT 那一句（去掉「預測值：」）；tone＝show_prediction 時 healthy、
          否則 unknown。
    卡 2：s＝g2_status(res)；strong＝s["label"]、small＝s["text"] 去掉「製程與品質的關係有沒有變：」（一律含「可判斷 a／n 批」）；
          tone＝s["tone"]（a＝0 或 a < batch_g2_min_judged 時一定不是 healthy；審查 B 必修 2）。
    卡 3：m＝valid_flagged.n、frac＝valid_flagged.frac、lev_bad＝"leverage" in valid_flagged.invalid（只看 leverage：SPE 控制限是
          0 不算，§1.3 第 12 點）；strong＝CARD_G3_X（m＞0）、CARD_G3_X_PARTIAL（m＝0 而且 lev_bad）或 CARD_G3_X_NONE；tone＝m＝0
          而且不是 lev_bad → healthy、m＝0 而且 lev_bad → unknown（設計 §2.9 第 6 點：無效時不顯示未觸發）、0 < frac ≤
          valid_flagged.warn_frac → warning（橘色，新 CSS，§3.11）、超過 → alarm；small＝(CARD_G3_Y_ON if show_prediction else
          CARD_G3_Y_OFF)＋（lev_bad 時）CARD_G3_LEV_INVALID＋（alarm 時）CARD_G3_WARN。
    卡片下方 html.Details「工程細節」：G1_TECH／G1_TECH_NA（標「未校準，可能常誤報」）、valid_flagged.invalid 每一項一行 CHECK_INVALID。"""


def lab_validation_figure(res: dict) -> go.Figure:
    """驗證用的批的化驗值走勢（x＝當地取樣時間、y＝化驗值；每點 customdata＝[i]；製程指標超出建模範圍〔x_out〕的點紅色、其餘綠色）。
    show_prediction 時加「預測值」線與「可信範圍」帶（coverage.available 時）；否則只有化驗值。標題
    「驗證用的 {n} 批：化驗值與預測值」或「驗證用的 {n} 批：化驗值（預測值收起）」，副標「紅點＝製程指標超出建模範圍」；
    x 軸「取樣時間{clock}」、y 軸「化驗值」；uirevision＝f"val:{fingerprint}"。"""


def push_param(res: dict, i: int) -> str:
    """「哪個參數把這一批推出建模範圍」（W3b §1.3 第 25 點；審查 B 必修 7）：f＝res["flags"][i]、b＝res["batches"][i]。
    not f["any"] → "—"；f["leverage"] 而且 b["g3_ad_top"] → b["g3_ad_top"]（參數名）；否則 f["spe"] 而且 not res["summary"]["reduced"]
    而且 b["rbc_top"] → _indicator_name(b["rbc_top"])；其他 → PUSH_MULTI。g3_ad_top 只在 leverage 那項有效而且超限時用（預測值
    超出範圍時它也有值，但那不是製程指標超限的原因）。"""


def lab_batch_detail(res: dict, i: int) -> html.Div:
    """第 i 批的細節：DETAIL_ROWS 五列（預測值：show 時「{yhat:.4g}（可信範圍 {lo:.4g}～{hi:.4g}）」或「{yhat:.4g}（沒有可信範圍）」，
    否則 PRED_HIDDEN，reason＝PRED_TEXT 去掉「預測值：不顯示——」；製程指標「超出建模範圍」／「在建模範圍內」〔x_out〕；推出範圍的
    參數＝push_param(res, i)），DEV_TITLE＋表（fs.deviation_rank(res["_xstar"][i], _MODELS[res["_model_tok"]][2],
    _MODELS[...][1])，指標名用 _indicator_name；_MODELS 找不到時表換成 MODEL_MISSING 一句）＋DEV_NOTE（html.P，pg-help），
    html.Details「工程細節」：T²／界限、SPE／界限（spe_valid 為假時接 CHECK_INVALID）、GSI、leverage／界限（lev_valid 為假時接
    CHECK_INVALID）、預測值（show 為 False 時加「（沒有證明能預測，只供核對）」）、可信範圍。"""


def default_model_name(line, product, part, item, span) -> str:
    """「{線別}／{產品別}／{料號別}／{化驗項目}／{first}～{last}」（span＝train_span_local），超過 100 字截到 100 字。"""


def recipe_differences(recipe: dict, snap: dict) -> list[str]:
    """第⑨關保存前：畫面上目前的設定（snap＝batch_onboarding.advanced_snapshot）和這個模型的配方（res["_recipe"]）哪幾件不同，
    回白話清單（空的＝一致）。逐項（每項一個字串，依序）：
    "第①關的資料來源、機台或化驗項目"：snap["q1"] 是 None，或 snap["dataset"] != q1["source"]、str(snap["machine"]) !=
        str(q1["machine"])、（q1 不是示範資料時）snap["item"] != q1["item"]、recipe.data 的 dataset／machine／item 和 q1 的
        name／machine／item 不同；
    "第②關的切批設定"：rule_from_settings(q1, 六個設定).to_dict() != recipe["batch_rule"]（rule_from_settings 丟 ValueError 也算不同）；
    "第②關框選的建模區間或排除區間"：recipe.normalize_intervals(*_boxes(snap["intervals"])) != recipe["intervals"]；
    "第③關的參數"、"第⑤關的統計量"：snap 的 params／stats 與 recipe.features 的 params／stats 當集合比。
    **不比第⑦關的勾選框**（bw-sel-features；審查 A 必修 4）：模型的指標在第⑧關已和 feature_select.selected 核對過，AF5b 採用
    系統組時勾選框本來就不影響模型，改勾選時失效鏈會清掉模型。"""
```

**`result_summary`（Q1 (a)）**：G1 那張卡移到卡片格子下方的 `html.Details([html.Summary("工程細節"), …])`，字改成「化驗值本身有沒有偏（未校準，可能常誤報）：{label}——{action}」（`label`、`action` 照舊用 `wb.channel_status(ym.get("g1"))`）；主畫面剩 G2、G3 兩張卡（標題、字、tone 不變）。其他（下一步提示、「本次測試 N 批 · 有預測可信帶」）不動；計算一行不改。

**版面**（取代 `bwp9` 的內容）：

```python
html.Div(id="bwp9", style={"display": "none"}, children=_card([
    html.H4(_STEP_TITLES[8], style={"margin": "0 0 8px"}),
    wb.notice(*SAVE_NOTICE),
    html.Div(style=row, children=[
        _labeled("模型名稱", dcc.Input(id="bw-analysis-name", type="text", maxLength=100, style={"width": "100%"},
                                       placeholder="驗證後會帶入預設名稱"), NAME_HELP),
        _labeled("保存人（必填）", dcc.Input(id="bw-save-by", type="text", maxLength=LABEL_MAX, placeholder="姓名或工號"),
                 SAVE_BY_HELP),
    ]),
    html.Div(id="bw-finish-message", role="status", className="pg-inline-feedback"),
    html.Div(RESULT_PROMPT, id="bw-score-summary"),
    html.Label("選一批看細節", htmlFor="bw-inspect"),
    dcc.Dropdown(id="bw-inspect", options=[], placeholder="驗證後選擇批次", clearable=False),
    dcc.Graph(id="bw-scoregraph", config={"displayModeBar": False}),
    html.Div("點上圖任一批 → 展開那一批的細節", className="pg-help"),
    html.Div(id="bw-detail", style={"marginTop": "8px"}),
])),
```

另加 `dcc.Store(id="bw-name-auto")`（上一次自動帶入的名稱；照 `bw-line-auto` 的做法）。

**callback**：

```python
@app.callback(Output("bw-score-summary", "children"), Output("bw-scoregraph", "figure"), Input("bw-score-token", "data"))
def _bw_result_view(stok):
    """第⑨關的卡片與圖：stok 是 None → (RESULT_PROMPT, go.Figure())；res＝_SCORES[stok]，CacheMiss → (SCORE_MISSING, go.Figure())
    （用 [] 取，不用 .get：被擠掉要說「找不到」，不是「還沒驗證」）；不是 lab_validation 的結果 → (RESULT_PROMPT, go.Figure())；
    否則 (lab_result_cards(res, validation_record(res, res["_history"])), lab_validation_figure(res))。"""

@app.callback(Output("bw-analysis-name", "value"), Output("bw-name-auto", "data"),
              Input("bw-score-token", "data"), Input("bw-line", "value"), Input("bw-product", "value"), Input("bw-part", "value"),
              State("bw-analysis-name", "value"), State("bw-name-auto", "data"), prevent_initial_call=True)
def _bw_model_name(stok, line, product, part, name, auto):
    """預設名稱：有這次驗證、三個標籤合法時，名稱是空的或還是上一次自動帶入的 → 換成 default_model_name（自己改過的不蓋掉）；
    其他情況 no_update。找不到驗證（含被擠掉）→ (no_update, no_update)。"""
```

`_inspection_choices(stok)`：以 `lab_validation` 的結果時，選項 `f"{sample_local[i]}｜化驗值 {y[i]:g}"`＋（`x_out[i]` 或 `show_prediction and y_out[i]` 時）`"｜需要確認"`，預設選第一個要確認的、沒有就 0；找不到或其他照舊回 `([], None)`。

`_bw_detail(click, selected, stok)`：以 `lab_validation` 的結果時，`i`＝點圖時 `click["points"][0]["customdata"][0]`、否則 `selected`；回 `_card([html.Div(f"{sample_local[i]} 那一批的細節"), lab_batch_detail(res, i)])`；超出範圍、找不到、不是 `lab_validation` → `""`。

### 3.8 `frontend/batch_wizard.py`：導覽、守門、失效鏈

- `_STEP_TITLES[7] = "⑧ 依時間驗證"`、`_STEP_TITLES[8] = "⑨ 查看結果並保存模型"`。
- `_STEP_HELP[7] = "按「驗證」：用第⑥關分割點以後的驗證用的批，考一次第⑦關建的模型，和兩個最簡單的猜法比；看完結論再到第⑨關保存。這份資料每一次驗證都記在伺服器上，看過成績再回頭改設定，次數會被記下來。"`；`_STEP_HELP[8] = "看每一批的結果，確認模型名稱與保存人，按頁尾「保存模型」。"`
- `guard_next` 第 8 步：`(("scored", "請先按「驗證」：用驗證用的批考一次，看過結論再到第⑨關。"),)`。
- `_bw_nav`：拿掉 `Input("bw-back-golden", "n_clicks")` 與參數 `_g`、`bw-back-golden` 那一支、第 8 步遇到化驗切批模型回 `LAB_TEST_TEXT` 那一支（`:2831-2832`）；`flags["scored"] = _scored(score, model)`，`_scored(score, model)`＝`_SCORES.get(score)` 不是 None、`_model_tok == model`。新簽名：`_bw_nav(_n, _p, step, q1, machine, params, cut, job, model, score, stable, qualified, note, reviewed, selected, line, product, part, draft_state, gold=None)`。
- `_bw_panels`：第 9 步的鈕 `"保存模型" if is_lab_model(model) else "保存分析並完成"`；第 8 步沒有對上這個模型的驗證時「下一步」停用、提示「請先按「驗證」，看過結論再按「下一步」。」；其他照舊。
- 失效鏈：`invalidate_stage([("bw-model", "data")], [("bw-score-token", "data", None), ("bw-score-summary", "children", RESULT_PROMPT), ("bw-scoregraph", "figure", go.Figure), ("bw-detail", "children", ""), ("bw-val-out", "children", VALIDATE_PROMPT), ("bw-finish-message", "children", "")])` 取代 `:2956-2958`。看過驗證成績後改設定的紀錄在伺服器上（§4.6），不在任何失效鏈裡。
- 版面頂端的說明（`:2211-2217`）第二段改成：「第⑧關用分割點以後的驗證用的批考一次第⑦關建的模型，第⑨關保存模型（線別、產品別、料號別與版本）。簡易批次訓練照舊用固定分鐘數切批。兩者不會自動互相帶入尚未保存的設定。」
- `:2134-2135` 的註解（`bw-stable`／`bw-qualified` 留成隱藏那段）的「AF6 改成比對配方時一起拿掉」改成「AF6 起不再比對；元件留給清理批（W3b §1.3 第 5 點）」。
- `score_test_interval`：`is_lab_transform` 那一行改丟 `ValueError(LAB_RECUT_TEXT)`（其餘不動）。
- `register(app, *, val_log_dir)`：第一行 `global VAL_LOG_DIR; VAL_LOG_DIR = val_log_dir`（§3.6 模組變數）；其他照舊。

### 3.9 `frontend/batch_analysis.py`

常數：

```python
MODEL_LIMITATIONS = ("這是品質模型與它的驗證結果，還沒有接到現場監控。成績只對建模與驗證那段時間的操作條件成立；每批的統計量看不到"
                     "批內各參數之間的關係（那由連續監控負責）；「化驗值本身有沒有偏」這項檢查還沒有校準，可能常誤報。")
LEGACY_TITLE = "這是固定分鐘數切批的歷史分析"
LEGACY_NOTE = "簡易設定或舊版逐步設定存的：每批按固定分鐘數切，沒有線別、產品別、料號別與配方，不能拿來審查其他資料。"
LEGACY_TAG = "固定分鐘數切批（不能拿來審查其他資料）"
VALIDATE_FIRST_TEXT = "這個模型還沒有驗證（或驗證的是別的模型）：請回第⑧關按「驗證」，再保存。"
SNAPSHOT_DIFF_TEXT = "畫面上的{what}和這個模型不同（改了還沒重新建模）：請重新建立模型、到第⑧關按「驗證」，再保存。"
VAL_LOG_STALE_TEXT = "伺服器上找不到這次驗證的紀錄（紀錄檔被移走、還原過或損壞）：請回第⑧關重新按「驗證」，再保存。"
LABELS_TEXT = "請回第①關填線別、產品別、料號別（各 1～40 字）。"
SAVE_BY_TEXT = "請填保存人（姓名或工號，1～40 字）。"
NAME_TEXT = "模型名稱最多 100 字。"
SAVE_BUSY_TEXT = "另一個人正在保存或驗證，請稍後再按一次保存"        # 不加句號：_batch_finish 兩支都會接「。」；鎖可能是被驗證佔住
SAVE_RETRY_TEXT = "剛好讀不到已存的檔案（{name}），請再按一次保存"    # 同上；審查 A 必修 3；讀紀錄檔失敗也會走到這裡，所以寫「檔案」、附檔名
UNKNOWN_KIND_TEXT = "這一版程式不認得這種分析檔（{kind}）。"
NEWER_TEXT = "這個分析檔是較新版的程式存的（格式 {n}），這一版讀不懂；請更新程式。"
```

函式：
- **刪** `validate_current`（沒有呼叫端了）。`current_snapshot` 留著（`make_report` 用）。
- `_path` 改呼叫 `store.archive_path`。
- `save_analysis`（v1，簡易設定）：內容與 `id` 規則照舊；寫檔改成在 `file_lock(str(Path(folder)))` 裡（和 v2 的取號排隊：v1 同一次評分再存一次會 `os.replace` 同一個檔，Windows 上碰到 `next_version` 正在讀它會丟 `PermissionError`）：**Q2 (a)**：`report["model_sha256"] = sha256(payload_bytes)`，再 `store.write_archive(path, report, payload_bytes, overwrite=True)`（`write_archive` 會先建資料夾）。`LockBusy` → `ValueError(SAVE_BUSY_TEXT)`（簡易設定那支的訊息照舊接「。結果仍保留在此頁…」，不會變成「。。」）。
- `read_report(folder, id)`：`report = store.read_json(folder, id)`（有重試）；`sv = report.get("schema_version")`；`sv == 2`：`report.get("kind") == store.KIND_MODEL` → `store.check_model_report(report, id)`，其他 kind → `ValueError(UNKNOWN_KIND_TEXT.format(kind=report.get("kind") or "沒有標種類"))`（AF7 的 `batch_audit` 也在這個資料夾、也是 2，程式回退時不會被說成「前後不一致」；沒有 `kind` 的 v2 不印成「（None）」；審查 A 建議 5、複核）；`sv` 是大於 2 的整數（布林不算）→ `NEWER_TEXT`；其他照舊（`!= 1` 或 id 不符 →「分析檔版本或編號不符，請檢查保存檔案。」）。
- `load_analysis(folder, id)`：`report = read_report(...)`；`return store.load_trusted(folder, id, report.get("model_sha256"))`（v2 一定有、`check_model_report` 已核對它是 64 位十六進位；v1 舊檔沒有就不比，§1.3 第 18 點）。
- `list_reports`：每檔的欄位檢查依版本：v1 照舊（`created_at`、`title`、`metadata.transform.machine`）；v2 查 `created_at`、`labels["name"]`、`version`；讀不出或不認得的進 `errors`（照舊）。
- `check_lab_current(model, score, snap) -> tuple`：`score is None` → `VALIDATE_FIRST_TEXT`；`res = bw._SCORES[score]`（`CacheMiss`）；`res.get("kind") != "lab_validation" or res.get("_model_tok") != model` → `VALIDATE_FIRST_TEXT`；`entry = bw._MODELS[model]`、`meta = bw._MODEL_META[model]`（`CacheMiss`；**不先用 `is_lab_model` 擋**：模型被擠掉時 `_MODEL_META` 一起被拿掉，`is_lab_model` 會回 False，訊息會說錯；審查 A 必修 1）；`what = bw.recipe_differences(res["_recipe"], snap)`；`snap["cut"] != res["_cut_tok"] or snap["job"] != res["_job_tok"]` → `what.append("第④關的切批或第⑤關的每批特徵")`；`(snap["gold"] or {}).get("fingerprint") != meta["gold"]["fingerprint"] or list((snap["gold"] or {}).get("gold") or []) != list(meta["gold"]["gold"])` → `what.append("第⑥關的合格基準")`；`what` 非空 → `ValueError(SNAPSHOT_DIFF_TEXT.format(what="、".join(what)))`；回 `(entry, meta, res)`。
- `save_lab_model(folder, model, score, snap, *, title, log_dir) -> str`（回壓縮檔 id＝`model_id`）：
  1. `entry, meta, res = check_lab_current(model, score, snap)`。
  2. 來源寫死（審查 A 建議 2）：`line, product, part = ((snap.get(k) or "").strip() for k in ("line", "product", "part"))`、`by = (snap.get("save_by") or "").strip()`、`title = (title or "").strip()`。`bw.labels_ok(line, product, part)` 不過 → `LABELS_TEXT`；`by` 是空的或超過 40 字 → `SAVE_BY_TEXT`；`item = res["_recipe"]["data"]["item"]`；`name = title or bw.default_model_name(line, product, part, item, res["train_span_local"])`，超過 100 字 → `NAME_TEXT`。
  3. 驗證紀錄（Q6 (c)）：`log_dir` 是 None → `ValueError(bw.VAL_LOG_UNSET_TEXT)`；`entries = store.read_validations(log_dir, res["log_key"])`；`entries` 是空的，或 `history = bw.validation_history(entries, res["_val_entry_id"])` 的 `current` 是 None → `VAL_LOG_STALE_TEXT`。次數算到**保存這一刻**：這份資料在這之後（任何人、任何分頁）又驗證過別的設定，也算進去（以資料為單位，§4.6）。
  4. `key = store.label_key(line, product, part, item)`；`dedup = "\x1e".join([key, name, by])`（含保存人；審查 A 建議 1）。
  5. 以下 5～7 在 `file_lock(str(Path(folder)))` 裡（可重入：`store.save_model` 內同一把鎖只加深度）——「查有沒有存過」與「記下存好了」在同一個鎖裡，兩個執行緒不會都以為沒存過：`done = res.setdefault("_saved", {}).get(dedup)`；有就直接回 `done`（§1.3 第 16 點）。
  6. `validation = json_safe(bw.validation_record(res, history))`（先 `json_safe`，頂層與配方裡的兩份才會一樣）；`model_id = uuid4().hex`；`created_at = datetime.now(timezone.utc).isoformat()`；`payload`＝`joblib.dump(dict(model=entry, metadata=_meta_for_report(meta), results={k: v for k, v in res.items() if k not in ("_model_tok", "_saved", "_recipe", "_cut_tok", "_job_tok", "_history", "_val_entry_id")}))` 的位元組（`_xstar` 留著：重新評分要用）。`_meta_for_report(meta)`＝`meta` 去掉 `cut_tok`。
  7. `build(version)`：`labels = dict(line=line, product=product, part=part, item=item, name=name, version=version, model_id=model_id, created_at=created_at, created_by=by)`；`recipe = rc.recipe_to_dict(bw.model_recipe(res, meta, labels=labels, validation=validation))`；回 `json_safe(dict(schema_version=2, kind="batch_model", id=model_id, model_id=model_id, title=name, status="historical_analysis", published=False, limitations=MODEL_LIMITATIONS, created_at=created_at, version=version, label_key=key, labels=labels, recipe=recipe, validation=validation, metadata=_meta_for_report(meta), results={k: v for k, v in res.items() if not k.startswith("_")}))`。`out = store.save_model(folder, key=key, model_id=model_id, payload=payload, build=build)`；`res["_saved"][dedup] = out["id"]`；回 `out["id"]`。
  8. 例外：`LockBusy`（`store.save_model` 或步驟 5 的鎖、`read_validations` 的鎖）→ `ValueError(SAVE_BUSY_TEXT)`；其他 `OSError`（`PermissionError` 重試後仍讀不到，或不重試的其他錯誤；審查 A 必修 3）→ `ValueError(SAVE_RETRY_TEXT.format(name=Path(e.filename).name if getattr(e, "filename", None) else type(e).__name__))`（附檔名：一直讀不到的檔會讓每次保存都失敗，沒有檔名工程師找不到是哪個；審查 A 複核）；`ValueError`（含紀錄檔壞了時 store 的那句）、`CacheMiss` 照原樣往上拋。（`LockBusy` 是 `ValueError` 子類，要先接。）
- `report_view(report, *, saved=False)`：`schema_version == 2` **而且 `kind == store.KIND_MODEL`** → `model_report_view(report)`；`schema_version == 2` 而 `kind` 不是 → `ValueError(UNKNOWN_KIND_TEXT.format(kind=report.get("kind") or "沒有標種類"))`（和 `read_report` 同一個判法：AF7 加 `batch_audit` 時不用回頭改；審查 A 複核）；其他照舊，`saved=True` 時最上面多 `wb.notice(LEGACY_TITLE, LEGACY_NOTE, "info")`（簡易設定第 3 步呼叫時 `saved=False`，畫面只差 Q1 (a) 的 G1 卡）。
- `model_report_view(report)`：`html.H3(f"{labels['name']}（v{version}）")`、`wb.notice("模型用途與限制", report["limitations"], "warning")`、`html.P(f"線別 {line}　產品別 {product}　料號別 {part}　化驗項目 {item}", className="pg-help")`、`html.P(f"資料：{recipe.data.title 或 dataset}·機台 {machine}；建模用 {results.n_train} 批（{span[0]}～{span[1]}）、驗證用 {holdout.n_valid} 批；保存人 {created_by}；保存時間 {wb.shown_time(created_at)}", className="pg-help")`、`bw.validation_view(report["results"], report["validation"])`、`html.Details([html.Summary("查看配方（切批與每批特徵的做法）"), html.Pre(json.dumps(recipe, ensure_ascii=False, indent=2))], className="pg-optional-tools pg-help")`。
- 模組說明補一段：v2（`kind="batch_model"`）的寫讀在 `batch_avm.store`，這裡組報告與畫面；驗證紀錄在 `MODELS_DIR/batch_validation_logs/`。

### 3.10 `frontend/batch_onboarding.py`

```python
# 精靈第⑨關那一支讀的元件（AF6：比對配方；W3b §3.10）。(snapshot 的鍵, 元件, 屬性)；_ADVANCED_STATES 照這個順序。
# 不讀第⑦關的勾選框（bw-sel-features）與 AF5b 的 bw-sel-group：模型的指標在第⑧關已核對（W3b §3.7 recipe_differences）。
_ADVANCED = (('dataset', 'bw-dataset', 'value'), ('machine', 'bw-machine-radio', 'value'), ('item', 'bw-item', 'value'),
             ('q1', 'bw-q1', 'data'), ('cadence', 'bw-cadence', 'value'), ('extent', 'bw-extent', 'value'),
             ('window', 'bw-window', 'value'), ('delay', 'bw-delay', 'value'), ('tol', 'bw-tol', 'value'),
             ('perparam', 'bw-perparam', 'value'), ('intervals', 'bw-intervals', 'data'), ('params', 'bw-params', 'value'),
             ('stats', 'bw-stats', 'value'), ('cut', 'bw-cut-token', 'data'), ('job', 'bw-job', 'data'),
             ('gold', 'bw-gold', 'data'), ('line', 'bw-line', 'value'), ('product', 'bw-product', 'value'),
             ('part', 'bw-part', 'value'), ('save_by', 'bw-save-by', 'value'))
_ADVANCED_STATES = [(cid, prop) for _key, cid, prop in _ADVANCED]


def advanced_snapshot(values) -> dict:
    """精靈畫面目前的設定（AF6：保存前和模型的配方比對，batch_analysis.check_lab_current）。"""
    return {key: value for (key, _cid, _prop), value in zip(_ADVANCED, values)}
```

- `_batch_finish`：拿掉 `LAB_SAVE_TEXT` 那一支（`:254-255`）與第一版寫的「`is_lab_model` 不成立就擋」——**精靈那一支不先擋，直接交給 `archive.save_lab_model`**（審查 A 必修 1）：`saved = archive.save_lab_model(folder, model, score, advanced_snapshot(values), title=advanced_title, log_dir=bw.VAL_LOG_DIR)`，成功照舊回 `('analysis', saved, '', '')`。例外：簡易設定那一支一字不改；精靈那一支：`isinstance(e, bw.CacheMiss)` → `'保存未完成：' + SAVE_RELEASED_TEXT`，`SAVE_RELEASED_TEXT = "找不到這個模型或它的驗證結果（可能同時開了太多份分析、較早的已被釋放，或程式重新啟動過）：請回第⑦關重新建立模型、到第⑧關按「驗證」，再保存。"`（不寫「結果仍保留在此頁」）；其他 → `f'保存未完成：{str(e).rstrip("。")}。結果仍保留在此頁，可修正後重試。'`（交接 AF3：不再「。。」）。未驗證或驗證的是別的模型 → `check_lab_current` 回 `VALIDATE_FIRST_TEXT`；`_MODELS`／`_MODEL_META`／`_SCORES` 被擠掉 → `CacheMiss` → `SAVE_RELEASED_TEXT`。
- `_batch_history`：選項依版本——v2：`f"{r['labels']['name']} · v{r['version']} · {r['created_at'][:10]}"`；v1（含沒有 `schema_version` 的）：原本的字＋`f" · {archive.LEGACY_TAG}"`。剛保存的是 v2 時訊息改成 `f"已保存模型 v{r['version']}：{r['labels']['name']}。可在下方重新查看；還沒有接到現場監控。"`；v1 照舊。
- `_batch_open`：`archive.report_view(archive.read_report(folder, analysis_id), saved=True)`。
- 模組說明（第 1 行）不動；`_ADVANCED_STATES` 上方的註解換成上面那段。

### 3.11 `frontend/workbench.py`（2 處）、`frontend/assets/workbench.css`（1 條）、`frontend/demo_app.py`（1 行）

- `PREFILL_STATIC` 接上 `"bw-save-by"`（註解「2026-11 AF6：批次精靈第⑨關「保存人」」；T-N3 照 id 結尾 `-by` 掃版面，不加會紅）。
- `BUSY_LABELS["score"] = ("用驗證用的批驗證模型", None, True)`（op 名不變：`_bw_score` 刪掉後由 `_bw_validate` 用；一個 op 只給一個 callback）。
- `workbench.css` 在 `.pg-channel.healthy{…}` 後面加 `.pg-channel.warning{border-top:3px solid var(--amber)}`（卡 3 的橘色，§1.3 第 23 點；`--amber` 已有）。
- `demo_app.py:4183`：`_bw.register(app, val_log_dir=os.path.join(_MODELS_DIR, 'batch_validation_logs'))`（§1.3 第 17 點；`batch_analyses` 的旁邊）。

### 3.12 P2-B1 觸發量測：新 `docs/handoff/designs/analyst_flow/experiments/p2b1_trigger_probe.py`（＋同名 `.json`；Q5，主代理擇定）

寫法照同資料夾的 `cvplus_fold_probe.py`：開頭 assert `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 是專案以外的絕對路徑；`sys.path` 放 `src`、repo；只讀 `data/tep/*.mat`；**不 import `tests/`、不 import `frontend`**（「只算有效的檢查」照 §3.6 `process_flags` 的式子在腳本裡重寫，`ZERO_LIMIT_TOL = 1e-9` 同值）。

1. **跑之前就寫死、寫進 json 的常數**（不看結果調；審查 A 建議 16、審查 B 必修 3）：`TRIGGER_FRAC = 0.2`（設計 §5.4 第 13 列「任一超過 20%」；P2-B1 觸發專用，和畫面警語的 `config.batch_valid_flag_frac` 是兩個設定）、`N_SEEDS = 40`、`N_RANDOM_SPLITS = 50`、`FORMULA = "triggered = 任一個量測情境（對照組除外）的 flag_mean > TRIGGER_FRAC；flag＝W3b §1.3 第 12 點（只算有效的檢查）"`。
2. **情境**（`trigger=True` 的才算進判定）：
   - S1「可預測」：照 `tests/lab_fixtures.py::predictable_batches` 的式子在腳本裡重寫（X ~ N(0,1)，n=300、p=30；y＝X[:, :3]@(1.0, 0.8, 0.6)＋N(0, 0.7)），種子 0～39；前 240 批建（`fit_batch_model(..., cv_fold_mode="time_block")`）、後 60 批驗。
   - S2「現場規模，指標比批多」：可交換的夾具（X 每批獨立 N(0,1)、y 同 S1 的式子），p=120（60 參數 × 2 統計量）、n=135、前 108 建、後 27 驗，種子 0～39。
   - S3「現場規模」：同 S2，p=60。
   - S4 TEP 正常段（保時序，設計 §4.1）：`lab_source('tep_tp')`、`default_rule`、`build_recipe(src, rule, src.x_columns, ('mean', 'std'), modeling=[[第 0 列時間, 第 3000 列時間]])`、`apply_recipe`、`time_split`、只用 `train_ids` 建、`valid_ids` 評；去掉建模用的批裡有非有限值的欄；一次（確定性）。
   - C1 TEP 隨機切（**對照組，trigger=False**）：S4 的候選批隨機分成同樣的建模／驗證批數，種子 0～49（隨機切不拿掉共用製程列；只用來看超標是不是時間前後變化造成的）。
3. **每個情境每個種子記**：`flag`（畫面的定義）、`t2`（`t2_over` 的比例）、`spe`（原始 `spe_over` 的比例）、`spe_valid`（控制限不是 0）、`lev`（原始 leverage 超過界限的比例）、`lev_informative`、`reduced`、`mapping_kind`、`n_train`、`n_valid`、`p`、`n_over_p`（`n_train ÷ p`）。**情境彙總**：每種子的值全部列出、平均、中位數、最小、最大、超過 `TRIGGER_FRAC` 的種子數，拆解各項的平均，`reduced` 與 `lev_informative` 為真的比例。
4. **判定與原因**（寫進 json）：`triggered` 照 `FORMULA` 算。`reasons`：每個 `flag_mean > TRIGGER_FRAC` 的情境一筆 `{scenario, flag_mean, main（t2／spe／leverage 裡有效而且平均最大的那一項）, reduced_share, p2b1_covers, p2b1_note}`，`p2b1_covers`（第 2.1 版加上看主因，審查 B 複核：P2-B1 不動 T²）：
   - `"yes"`：`main == "spe"` **而且**降維的比例 ≥ 一半 →「P2-B1 原設計修得到：降維時 SPE 改在原特徵空間、用留出界限」；
   - `"no_unreduced"`：`main == "spe"` 而降維的比例 < 一半 →「P2-B1 原設計修不到：沒降維時 SPE 照舊用建模批自己考自己的界限（P2 設計 §6.3 第 2 點『行為同現況』；改用留出法不在使用者 U9 同意的範圍，要另問使用者，W3b §10）」；
   - `"no_t2"`：`main == "t2"` →「P2-B1 原設計修不到：P2-B1 不動 T²」；
   - `"check_leverage"`：`main == "leverage"`（有效的 leverage）→「要實際量：P2-B1 改 leverage 的計算空間（P2 設計 §6.3 第 3 點），效果沒有量過」。

   「一半」這個分界：審查 B 的情境裡同一情境的種子不是全部降維就是全部沒降維。另外每個 `lev_informative` 比例 < 1 的情境一筆 `{scenario, lev_invalid_share, note: "leverage 檢查無效（指標數接近或超過建模批數），畫面不算它；P2-B1 改 PLS 潛在空間後才有效"}`。對照組 C1 的平均另記（`control_flag_mean`）。

   **審查 B 照第二版規格重跑的預期**（`w3b_rB\r2\r2_trigger_v2.json`；NOT VERIFIED，AF6 照本節正式量）：

   | 情境 | flag 平均 | 超過 0.2 的種子 | 主因 | 降維 | `reasons` 會寫 |
   |---|---|---|---|---|---|
   | S1 可預測 p=30 | 0.210 | 20／40 | SPE | 否 | 修不到（`no_unreduced`） |
   | S2 p=120 | 0.011 | 0／40 | — | 是 | 只有 leverage 無效的附記 |
   | S3 p=60 | 0.260 | 25／40 | SPE（降維空間） | 是 | 修得到（`yes`） |
   | S4 TEP | 0.586 | — | SPE | 否 | 修不到（`no_unreduced`） |
   | C1 對照組 | 0.52 | 50／50 | SPE | 否 | （不算進判定） |

   `triggered`＝True。**S2 用畫面的定義只有 0.011，是因為原始 leverage 0.994 已被當成無效不算；數字低不代表這個規模下檢查有效**（P2-B1 改 PLS 潛在空間後才有效；第 2.1 版照主代理清單加）。
5. AF6 實作完跑一次，數字寫進 devlog；`triggered` 為真時**回報主代理並附 `reasons`**——本批**不自動**把 P2-B1 提前、不改排程、不改偵測器（排程由主代理定；審查 B 的重推：一定會觸發，S4 單獨就 0.586，但大部分修不到，§2.8）。

### 3.13 型別與收尾

- `mypy` 淨新增 0（`batch_protocol.md` 的指令）。`store.py` 的 `build` 型別 `Callable[[int], dict]`。
- 刪掉的名字（`LAB_TEST_TEXT`、`LAB_SAVE_TEXT`、`BACK_GOLDEN_TEXT`、`validate_current`、`_bw_score`、`_test_start`、`_bw_msg8_reset`）在 repo 裡 `grep` 不到（文件除外：devlog、設計的歷史紀錄照留）。第一版提過、第二版不做的名字（`bw-val-log`、`record_validation`、`store.read_model`、`LEV_INVALID`、`CARD_G2`）不要出現；第二版提過、第 2.1 版拿掉的 `CARD_G3_INVALID`、`CHECK_PLAIN` 也不要出現。

## 4. 資料格式

### 4.1 `report.json`（`schema_version=2`，`kind="batch_model"`；`MODELS_DIR/batch_analyses/<model_id>.zip`）

```json
{
  "schema_version": 2, "kind": "batch_model", "id": "<32 hex>", "model_id": "<同 id>",
  "title": "<名稱＝labels.name>", "status": "historical_analysis", "published": false, "limitations": "<MODEL_LIMITATIONS>",
  "created_at": "<UTC ISO＝labels.created_at>", "version": 3, "label_key": "l1\u001fa\u001fp-1\u001f純度",
  "labels": {"line": "L1", "product": "A", "part": "P-1", "item": "純度", "name": "…", "version": 3,
             "model_id": "<同 id>", "created_at": "<同上>", "created_by": "王小明"},
  "recipe": {"recipe_version": 2, "algorithm": "lab-v1", "data": {…}, "batch_rule": {…},
             "features": {"params": […], "units": {…}, "descriptions": {…}, "stats": ["mean", "std"], "selected": ["P01__mean", …]},
             "intervals": {…}, "routine_used": {…}, "split": {<time_split 帶 Gold 的結果>},
             "selection": {"selected": […], "scores": {…} 或 null, "…AF5a／AF5b 的其他鍵": "原樣"},
             "gold": {"ids": […], "excluded": {"<批號>": "manual"}, "basis": "…", "by": "…"},
             "model": {"mapping_kind": "gpr", "cv_fold_mode": "time_block", "cv_folds": 5, "alpha": 0.1, "n_train": 96,
                       "n_features": 6, "reduced": false, "algorithm": "batch-avm-v1"},
             "labels": {<同上>}, "validation": {<同下>}},
  "validation": {"fingerprint": "<64 hex>", "parts": {"split": "…", "gold": […], "stats": […], "features": […]},
                 "log": {"key": ["ws-<32 hex>-m1", "M1", "純度"], "entry_id": "<32 hex＝current.id>"},
                 "first_seen": {<驗證紀錄的一筆，§4.6>}, "current": {<驗證紀錄的一筆>},
                 "changes_after_validation": [{"at", "by", "what": ["gold"], "fingerprint", "status"}],
                 "n_changes": 1, "n_changes_at_validation": 1, "n_settings": 2, "n_validations": 3, "coverage": {"available", "k", "n", "frac", "mean_width", "width_over_sd", "reason"},
                 "valid_flagged": {"n", "n_valid", "frac", "ids", "local", "warn", "warn_frac", "counted", "invalid", "raw",
                                   "leverage_informative", "lev_limit"},
                 "g1_flagged": {"n": 0, "uncalibrated": true},
                 "manual_excluded": {"box": […], "gold": […], "n", "side", "frac"},
                 "unused_after_modeling": {"m": 0, "end_local": null},
                 "interleaved": {"available", "folds", "time_r2", "interleaved_r2", "gap_warn"}, "skipped_nonfinite": []},
  "model_sha256": "<64 hex>",
  "metadata": {<_MODEL_META 去掉 cut_tok>},
  "results": {<第⑧關驗證結果不以 _ 開頭的鍵（§3.6 的表）>}
}
```

- `labels`、`validation` 在頂層與 `recipe` 裡各一份、內容相同（設計 §2.8 兩處都列；頂層給清單用）；`title`＝`labels.name`、`created_at`＝`labels.created_at`。讀檔與寫檔前都核對（`check_model_report`）。
- 全部經 `json_safe`（NaN → null）再 `json.dumps(allow_nan=False)`；`validation` 先 `json_safe` 再放進兩處。
- `n_changes`、`changes_after_validation`、`n_settings` 算到**保存那一刻**；`n_changes_at_validation` 算到**這次驗證為止**（§4.6）；`current` 是這個模型那一次驗證的那一筆。

### 4.2 配方新增的五段（第三類：只是紀錄，`apply_recipe` 不讀；W3a §4.9 不變式 2）

鍵與檢查見 §3.3 第 5 點。**五段要嘛全空（切批配方）、要嘛全有（存成模型的配方）**；全有時 `split`、`routine_used` 也要有、`features.stats`／`selected` 不能空。`recipe_version` 仍是 2（第一次落檔就在 AF6；W3a §4.9）。`model.algorithm` 要在這一版認得的 `MODEL_ALGORITHMS` 裡（§1.3 第 10 點）。

### 4.3 `model.joblib`

照 v1 的結構（設計 §2.8 審查 A N5）：`dict(model=(BatchAvmModel, 特徵欄, 建模用的批的 X*, 化驗值), metadata=…, results=…)`；v2 的 `results` 去掉 `_model_tok`、`_saved`、`_recipe`、`_cut_tok`、`_job_tok`、`_history`、`_val_entry_id`，留 `_xstar`（驗證用的批的 X*，重新評分用）。sha256 記在 `report.json` 的 `model_sha256`，`joblib.load` 之前比對（`store.load_trusted`）。大小：GPR 時約隨建模批數平方長（試算 164 批 1.28 MB；兩年 535 批推估 10～20 MB，NOT VERIFIED，AF6 量）。

### 4.4 版本號、鎖、身分、備份還原

- **版本號**：同一個 `label_key`（線別、產品別、料號別、化驗項目正規化後相接，§3.4）各自從 1 數；在 `file_lock(<batch_analyses 資料夾>)` 裡掃描最大值＋1、組報告、核對讀得回來、寫檔（同一個鎖）。v1 檔、`kind` 不是 `batch_model` 的檔（例如 AF7 的 `batch_audit`）、壞檔不算；暫時讀不到的檔（`PermissionError` 等）重試約 0.6 秒，仍讀不到就整次保存失敗、請使用者再按一次（不跳過，跳過會算出重複的版本號）。
- **鎖檔位置與檔名**：模型 `MODELS_DIR/batch_analyses.lock`（資料夾旁邊）、檔名 `<model_id>.zip`；驗證紀錄 `MODELS_DIR/batch_validation_logs.lock`、檔名 `<sha256(key) 前 32 位>.json`（§4.6）。鎖的路徑一改，不同版本的程式就不再互斥（§4.7 不得改）。
- **不覆蓋**：v2 檔名＝新的 uuid；寫入前已存在就擋（`write_archive(overwrite=False)`，在鎖裡先查再換名）。
- **身分**：`model_id`（uuid）。之後審查報告、即時綁定一律引用 `model_id`，不靠版本號（有人手動刪掉最新版的檔，下一次存會再拿到同一個版本號，`model_id` 仍不同；T-W3b-9）。
- **重複按保存**：同一個驗證結果（`_SCORES` 的 token）、同一個 `label_key`、名稱與保存人 → 回同一個 id，不另存（§1.3 第 16 點）。
- **備份還原的影響**（審查 A 建議 15）：`storage` 沒有還原指令（手動解壓）。從較舊的備份還原時，之後存的模型檔與驗證紀錄會消失；同一組標籤的版本號會從較小的數字接著發，和已經被人記下或引用過的版本號重複（身分靠 `model_id`，不會指錯，但 AF7 審查報告引用的 `model_id` 會找不到，審查頁要寫「找不到這個模型」）；看過驗證成績後改設定的次數回到備份當時。寫進部署指南的還原段（§8）。

### 4.5 舊檔與簡易設定的檔（v1）

- 讀：`read_report` 收 1 與 2（2 依 `kind` 分支：只認 `batch_model`，其他 kind 寫「這一版程式不認得這種分析檔」）；v1 的檢查照舊。清單（歷史分析）照列，選項後面加 `LEGACY_TAG`；打開時頂端多一塊 `LEGACY_NOTE`。
- 載入：v1 有 `model_sha256` 就核對（Q2 (a) 之後新存的簡易設定檔），沒有就照舊載入（§1.3 第 18 點）。
- 簡易設定照舊寫 v1（Q2 (a)：多一個鍵 `model_sha256`；寫檔改在資料夾鎖裡，可能要等最多 15 秒，或寫「另一個人正在保存或驗證，請稍後再按一次保存」，§9）；`id` 的規則（同一次評分再存一次回同一個 id、`os.replace`）不變。
- 新舊程式互讀：舊程式（`bd3834c`）的 `read_report` 遇到 v2 → 「分析檔版本或編號不符」，`list_reports` 把它列進 `errors`、其他照常（不會讀錯）；舊程式讀多了 `model_sha256` 的 v1 不受影響（審查 A 已核對 `read_report`、`list_reports`、`report_view`）；新程式讀 v1 照舊。
- AF7 的審查頁只列 `schema_version==2 and kind=="batch_model"`。

### 4.6 伺服器上的驗證紀錄（Q6 (c)；`MODELS_DIR/batch_validation_logs/<sha256(key) 前 32 位>.json`）

```json
{"schema_version": 1, "key": ["ws-<32 hex>-m1", "M1", "純度"],
 "entries": [{"id": "<32 hex>", "at": "<UTC ISO>", "by": "王小明", "fingerprint": "<64 hex>",
              "parts": {"split": "…", "gold": […], "stats": […], "features": […]},
              "status": "skill", "n_valid": 23, "min_r2": 0.5, "model": {"rmse", "r2", "n"}, "last_value": {…}, "mean": {…}}]}
```

- **位置與備份、數檔**（照審查 A 的 storage 查證寫死）：放在 `batch_analyses` 的**旁邊**、不在裡面——「已存批次分析 N 個檔案」與舊位置判定只數 `batch_analyses` 裡的檔（`storage.py:606-608`、`:275-277`），紀錄放裡面會被數成分析；`*.json` 會進備份、會被匯入（`_collect` 只跳過 `.tmp`、`.lock`）；鎖檔 `batch_validation_logs.lock` 與暫存檔 `*.tmp` 被備份與匯入跳過。舊位置只有驗證紀錄、沒有模型時不算「舊位置有資料」（紀錄沒有模型就沒有用處）。
- **一律在檔案鎖裡讀寫**（`store.append_validation`、`read_validations`）；寫法：暫存檔再 `os.replace`（讀寫都在鎖裡，Windows 上不會碰到別的執行緒開著的檔）。紀錄檔讀不出來或內容不對（寫入亂碼〔不是 UTF-8 的 JSON〕、不是 dict、`schema_version` 不是 1、`key` 和這份資料不同、`entries` 不是 list）→ 驗證與保存都停下、畫面直接寫 store 那一句（寫明是哪個檔、「請工程師檢查，或從備份還原這個檔」，**不接「請再按一次」**），檔案一個位元組都不動，不悄悄重來（次數會被歸零；T-W3b-20）。
- **每次按「驗證」記一筆**（`seen_of`）：時間、操作人（頁首目前使用者，`State(*wb.CURRENT_USER)`；沒填就是空字串，畫面寫「沒填目前使用者」）、指紋、`parts`、結論代碼與三列成績。驗證算完、**記成功之後**才顯示成績；記不進去就不顯示（`VAL_LOG_FAIL_TEXT`）。
- **指紋**＝`sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":")))`，`parts`：`split`＝第⑥關重算的 `time_split` 指紋（W3a §4.8：已收例行規則、延遲、批的範圍、參數、建模與排除區間、候選、分割點、驗證比例）、`gold`＝合格基準的批號（依時間）、`stats`＝第⑤關的統計量（排序）、`features`＝第⑦關的指標（排序）。這就是 W3a §4.8 留給 W3b 定的「看過成績後改特徵也要數」：Gold、統計量、指標併進第⑧關自己的指紋，`time_split` 的指紋不改（W3a §4.10 不得改）。不收：確認依據與確認人、模型名稱、三個標籤、保存人（不影響結果）。
- **K（看過驗證成績後改設定的次數）**＝這份資料的紀錄裡，相鄰兩筆指紋不同的次數（`validation_history`）：改回原來的設定也算一次（那也是看過成績後的改動）；同一組設定重按不加；換一份資料（鍵不同）分開數。**以資料為單位**：換分頁、重開瀏覽器、程式重開都接著數；誰驗證的都算（驗證批被誰看過都算用掉了）。第⑧關畫面上的 K 算到這次驗證為止；**存進模型的 K 算到保存那一刻**（保存時重讀紀錄，§3.9 第 3 步），另記**算到這次驗證為止的 K**（`n_changes_at_validation`；AF7 審查頁兩個都照實寫，第 2.1 版）。**試過的設定數 d**＝紀錄裡不同指紋的個數（`n_settings`；相鄰兩次不同算一次之外另寫，那才是跟挑選偏差有關的數，第 2.1 版）。
- 存進模型：`validation.log`（鍵與這次驗證那一筆的 id）、`first_seen`（這份資料第一次驗證的那一筆）、`current`（這個模型的那一筆）、`changes_after_validation`、`n_changes`、`n_changes_at_validation`、`n_settings`、`n_validations`。
- **已知限制**（寫在工程細節的 `LOG_SCOPE_TECH`、§10）：同一段資料重新匯入會變成新的資料版本（資料集名稱裡的資料版本代號不同），次數從 0 數；從較舊的備份還原時回到備份當時；兩個人輪流驗證不同設定時，相鄰兩次不同就算一次，次數會比各自改的多（保守；試過的設定數 d 不受影響）；示範資料（例如 `tep_tp`）名稱固定，試點伺服器上大家練習的次數會一直累加（工程細節的 `LOG_SCOPE_DEMO` 白話提醒）；這是揭露、不是防弊（能改伺服器檔案的人改得掉）。

### 4.7 不得改的字串（被程式比對、或寫進存檔）

`schema_version` 值 2；`kind` 值 `batch_model`；`report.json` 的全部頂層鍵（§4.1）；配方的五段名與各段的鍵（§3.3）；`MODEL_ALGORITHM` 值 `batch-avm-v1`；**`MODEL_ALGORITHMS` 只能往後加，不能刪或改已有的值**（刪了，存過的模型就讀不回來；審查 A 必修 6）；`label_key` 的正規化與分隔字元；驗證結論代碼 `skill`、`some_skill`、`below_last`、`below_mean`、`none`、`too_few`；`res["kind"]` 值 `lab_validation`；指紋 `parts` 的四個鍵與算法；**鎖檔位置**（模型 `<batch_analyses 資料夾>.lock`、紀錄 `<batch_validation_logs 資料夾>.lock`，都在資料夾旁邊）與**檔名**（`<model_id>.zip`、`<sha256(json.dumps(key, ensure_ascii=False, separators=(",", ":"))) 前 32 位>.json`）——一改，新舊程式就不再互斥、找不到同一份紀錄（審查 A 建議 12）；驗證紀錄檔的結構（`schema_version` 1、`key`、`entries` 與每筆的鍵）；元件 id `bw-val-run`、`bw-val-out`、`bw-save-by`、`bw-name-auto`。照舊不得改：W3a §4.10 全部（含 `time_split` 的 `fingerprint` 算法、`recipe_version` 值 2、`algorithm` 值 `lab-v1`）。

## 5. 測試計畫

### 5.0 規則

- 照 `batch_protocol.md`：先寫測試、在 `bd3834c` 上確認紅在預期原因（新函式 → `AttributeError`；新模組 → 在測試裡 `importlib.import_module`，紅在 `ModuleNotFoundError`；新 callback → `StopIteration`〔`callback()` 找不到〕；舊字串 → 斷言失敗）。只跑受影響的測試（§5.3），commit 前主代理跑一次全套。
- 建資料版本的測試一律 `monkeypatch.setenv('HEALTH_INDEX_DATA_DIR', tmp)`＋`wsd.clear_cache()`（照 `gold_ws`）；保存一律寫 `tmp_path`。
- **驗證紀錄要隔離**：每條會按「驗證」或呼叫 `validate_lab_model` 的測試都 `monkeypatch.setattr(bw, 'VAL_LOG_DIR', str(tmp_path / 'logs'))`（`tests/test_batch_wizard_lab.py` 加一個 fixture `val_logs` 做這件事）。理由：紀錄依資料累計、存在伺服器上；共用 conftest 的資料夾時，示範資料 `tep_tp`（名稱固定）的次數會跨測試累加。
- **既有測試的鎖檔**（審查 A 複核）：`tests/test_batch_onboarding.py:47-48`、`:174`、`:184` 的 `save_analysis(tmp_path, …)` 改在鎖裡寫之後，會在 `tmp_path` 外面多一個 `<tmp_path>.lock`。它落在 pytest 的暫存根目錄裡（系統暫存區，`pyproject.toml` 沒有改 `basetemp`，pytest 只留最近幾次），不在 repo、不在 `data/`；每條測試的 `tmp_path` 名字不同，鎖檔不會互相影響：**無害，這幾處不改**（Rule 3）。新測試一律用子資料夾（`tmp_path / 'batch_analyses'`、`tmp_path / 'logs'`），鎖檔落在 `tmp_path` 裡面。
- **不寫重複的測試**（使用者規則；審查 A 建議 9）：每條都寫「既有測試沒有覆蓋」或和哪條不同；本檔改既有測試的地方在 §6。第一版的 4 處重複已拿掉：§6 第 1 條 (d) 的「存得進去」（T-W3b-13 測）、§6 第 4 條的「不重切」（T-W3b-10 測）、T-W3b-2 的非有限值與空輸入（既有 `test_baselines_fail_loud_on_leaky_or_invalid_input` 測）、T-W3b-5 的「不認得的統計量」（既有 T-W3a-23 測）。
- 新夾具（`tests/test_batch_wizard_lab.py` 裡，照 `_line_version` 的寫法；`tests/lab_fixtures.py` 說明寫「10 分鐘格點版由要走精靈的測試自己組」）：

```python
PRED_DAYS = 120

def _predictable_version(root, seed, *, related=True):
    """「可預測」（related=True）／「化驗值只跟自己前後相關」（related=False）的 10 分鐘格點版自家資料版本（台灣時區、每天 04:00
    例行，第 1～119 天各一筆）。參數 P01～P03（process_grid 的 params=('P01','P02','P03')）。P01 每個「化驗前 24 小時」（當地
    04:00 到隔天 04:00，day＝⌊(當地時間 − 04:00)／1 天⌋，照 _line_version）加一個 N(0, 1) 的偏移（rng.normal(size=PRED_DAYS)）。
    related=True：第 d 天的化驗值＝50 ＋ 2 ×（第 d−1 天 04:00 起那 24 小時 P01 的平均 − 10）＋ N(0, 0.5)；related=False：化驗值＝
    50 ＋ fx.ar1(rng, PRED_DAYS − 1, 0.9)（和參數無關）。回 (q1, rec)。撰寫者在 LabSource 層試過同一組式子 5 個種子（§2.7）。"""
```

### 5.1 新測試（20 條）

| # | 測試（檔::名稱） | 情境 | 斷言 | WHY | `bd3834c` |
|---|---|---|---|---|---|
| T-W3b-1 | `test_feature_select.py::test_skill_verdict_needs_both_baselines_beaten_by_ten_percent_before_showing_predictions` | 直接給三個 `rmse_r2` 的 dict | (a) 模型 0.9、兩基準 1.0、R² 0.6、n 25 → `skill`、show、do_g2、`few` False；(b) 同上 R² 0.4 → `some_skill`、show；(c) R² 剛好 0.5 → `skill`；(d) 模型 0.901（贏 9.9%）→ `none`、不 show、不 g2；(e) 前一批 0.95、全期 1.0 → `below_last`、不 show、**g2**；(f) 前一批 1.0、全期 0.95 → `below_mean`、不 show、不 g2；(g) n 9 用 (a) 的數 → `too_few`、不 show、不 g2、`few` False，但 `beats_last`、`beats_mean` 仍是 True；(h) 基準 rmse 0 → 不算贏；(i) R² None、兩個都贏 → `some_skill`；(j) `Config(batch_skill_margin=0.2)` 時 0.85 對 1.0 不算贏（AF5b 的 `recommend_rmse_frac` 已 commit 時照 §3.1 改成 `Config(recommend_rmse_frac=0.8)`）；(k) n 15 用 (a) 的數 → `skill` 而且 `few` True；n 20 → `few` False | 門檻寫反或漏判，畫面就會把雜訊說成預測力；前後不相關時「前一批化驗值」比全期平均還差，只贏它不算數（設計 §2.7、§4.2「兩件事分開判」列）；驗證批 10～19 批時誤判率 6%～8%，要寫「只能當參考」（§1.3 第 24 點）。既有測試沒有覆蓋（新函式）。 | 紅（`AttributeError`） |
| T-W3b-2 | `test_feature_select.py::test_holdout_baseline_sequence_keeps_gold_purged_at_the_boundary_but_not_excluded_batches` | `order=[b1,b2,b3,b4,v1,x,v2,v3]`、`train_ids=[b1,b2,b3]`、`dropped_ids=[b4]`（交界那批因共用製程列沒拿去建模）、`valid_ids=[v1,v2,v3]`、x 是 Gold 排除的批；化驗值 b1～b4＝1、2、3、4，v1、x、v2、v3＝10、99、12、14 | (a) `holdout_sequence` 的 `ids==[b1,b2,b3,b4,v1,v2,v3]`（沒有 x）、`eval_idx==[4,5,6]`、`mean_idx==[0,1,2]`；(b) `holdout_skill(y_seq, …, yhat=[11,12,13])`：前一批化驗值猜 [4, 10, 12]（v1 的上一批是交界被拿掉的 b4、v2 的上一批是 v1 不是 x）、全期平均猜 [2.0]×3（只用 b1～b3）；模型 RMSE √(2/3)、R² 0.75（分母＝驗證批自己的平均 12）；前一批 R² 1−44/8；全期平均 R² 1−308/8；`n_train` 3、`n_valid` 3；(c) `evaluated_ids=[v1,v3]`（v2 的指標算不出來）→ `eval_idx==[4,6]`，`yhat=[11,13]` 時前一批化驗值猜 [4, 12]（v3 的上一批仍是 v2 的化驗值）；(d) `evaluated_ids` 含 b1、批號不在 `order` 裡、`train_ids` 與 `valid_ids` 重疊 → 各丟 ValueError | Q4 (a′)：交界那批被拿掉時第一個驗證批的「上一批」不能變成兩批前（基準誤差會變大 1.3%～3.9%，再加驗證期排除時到 12.8%，大於 10% 的判斷值本身）；Gold 排除的批的化驗值可能是錯值，不能當下一批的基準；全期平均只用建模批（含驗證批＝看到答案）；R² 的分母照 K5（設計 §2.7「計算」）。既有 `test_last_value_is_previous_batch_across_split…` 測的是 `baselines` 本身，沒測第⑧關怎麼組序列。非有限值與空輸入由既有 `test_baselines_fail_loud_on_leaky_or_invalid_input` 測（不重複）。 | 紅 |
| T-W3b-3 | `test_feature_select.py::test_band_coverage_counts_batches_inside_the_band_including_the_edges` | y [1,2,3,4]、lo [0,2,3.5,3]、hi [2,2,4,3.9]、`y_ref`（建模用的批）[0, 2] | k＝2（第 2 批剛好在邊上算在內）、frac 0.5、`mean_width` 0.85、`width_over_sd` 0.85（分母是 `y_ref` 的標準差 1，**不是** y 的 √1.25）；lo 有 None → `available` False、k、frac、寬度都 None；`y_ref` 全部一樣 → `width_over_sd` None；長度不同、`y_ref` 是空的 → ValueError | 可信範圍要顯示「實際蓋住幾成」（設計 §2.7 K6）；邊上不算或 None 當 0，數字就不對；沒有預測力的模型範圍寬到接近整個化驗值的分布，覆蓋照樣高，要寫寬度（審查 B）；寬度的分母用驗證期的幾十批，驗證期比較平穩時好模型也會看起來很寬（審查 B 複核）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-4 | `test_feature_select.py::test_deviation_rank_orders_indicators_by_standard_deviations_not_raw_units` | 建模用 3 欄：a 平均 0 標準差 1、b 平均 100 標準差 10、c 全是 5；這一批 [0.5, 130, 5] | 順序 b（sigma 3.0、diff 30、rel 0.3）、a（0.5）、c（sigma None 排最後）；`top=1` 只回 b；標準差用 ddof=0（斷言數值） | 用原單位排，大數值的參數永遠排前面（設計 §2.8、R-23）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-5 | `test_batch_recipe.py::test_model_recipe_sections_round_trip_and_cannot_be_half_filled` | `_t22()` 的資料、`build_recipe` → `with_features` → `with_outputs` → `with_record`（合法的五段） | JSON 來回相等；`apply_recipe` 的 `batch_ids`、`spans`、`xs` 和只有 `with_features` 的配方逐值相同（五段不參與計算）；下列各丟 ValueError 而且字對：只填 labels（其他 None）→「五段」；labels 少 `created_by` →「少了」；labels 多一個鍵 →「不認得」；`labels.item` 和資料不同；version 0；`model.algorithm='batch-avm-v9'` →「不認得模型算法」；`selection.selected` 和 `features.selected` 不同；`validation.n_changes` 和清單長度不同；`n_validations` 小於 `n_changes + 1`；`validation.log.entry_id` 和 `current.id` 不同；有五段而 `split` 是 None。另外 `monkeypatch.setattr(rc, 'MODEL_ALGORITHMS', ('batch-avm-v1', 'batch-avm-v2'))`、`MODEL_ALGORITHM='batch-avm-v2'`：`algorithm='batch-avm-v1'` 的配方**照樣讀得回來** | 存成模型的配方是審查與「建模時用過」的依據：記了一半、和模型的特徵對不上、或默默收下不認得的欄位，之後會用錯的做法重算（W3a §4.9、設計 §2.8）；P2-B1 升版後舊模型要照舊算法讀得回來（審查 A 必修 6）。既有 T-W3a-23 只測切批配方（「不認得的統計量」由它測，不重複）。 | 紅 |
| T-W3b-6 | `test_batch_store.py::test_versions_count_per_normalised_label_key_and_skip_other_files` | `folder = tmp_path / 'batch_analyses'`（**還不存在**）；`save_model` 用測試裡的最小 `build`（合法的 v2 報告：測試自己組一份配方能過 `recipe_from_dict` 的五段） | 第一次保存就成功（資料夾自己建出來）；`label_key(' L1 ','Ａ','P-1','純度') == label_key('l1','a','p-1','純度')`；同鍵存兩次 → v1、v2；化驗項目不同 → 另一個 v1；資料夾裡另放一個 v1 檔、一個壞檔（文字檔改名 .zip）、一個 report.json 不是 dict 的 zip、**一個 schema 2、同一個 `label_key`、`kind='batch_audit'`、version 9 的 zip** → 再存同鍵是 v3（不是 v10）；鎖檔是 `tmp_path / 'batch_analyses.lock'`（在資料夾旁邊），資料夾裡只有 .zip（沒有 .lock、.tmp） | 版本號依「線別＋產品別＋料號別＋化驗項目」各自數；全形、大小寫、空白不同的同一條線若數成兩條，版本號就分岔（設計 §2.8）；新安裝第一次保存就是 v2，資料夾不存在會 FileNotFoundError（審查 A 必修 2：`file_lock` 不建資料夾）；審查報告也放在這個資料夾，不能被算成模型的版本（審查 A 必修 7 (d)）。既有測試沒有覆蓋（新模組）。 | 紅（`ModuleNotFoundError`） |
| T-W3b-7 | `test_batch_store.py::test_two_threads_saving_the_same_labels_get_different_versions` | 兩條執行緒、`threading.Barrier`；`build` 裡 `time.sleep(0.2)` 拉長取號到寫檔的時間 | 兩個版本號是 {1, 2}；兩個壓縮檔都讀得出、`report.json` 的 version 和回傳相同；資料夾裡沒有 .tmp | 掃描最大版本與寫入不在同一個鎖裡時，兩人同時保存會拿到同一個版本號（設計 §2.8 審查 A 複驗 A2-S-lock、§4.2「保存的並發」列）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-8 | `test_batch_store.py::test_tampered_or_inconsistent_model_files_are_refused_and_never_overwritten` | 存一個 v2；複製幾份後各改一處 | (a) 重寫壓縮檔、只把 `model.joblib` 換成另一份 → **`archive.load_analysis(folder, id)`** 丟 ValueError「摘要不符」（不只直接呼叫 `store.load_trusted`）；(b) `archive.read_report` 擋下：頂層 `labels.name` 改掉（和 `recipe.labels` 不同）、`id` 和 `model_id` 不同、`title` 和 `labels.name` 不同、**頂層 `created_at` 和 `labels.created_at` 不同**（第 2.1 版補，M69 才抓得到只拿掉 `created_at` 比對的錯法）→「前後不一致」；`schema_version` 3 →「較新版的程式存的（格式 3）」；schema 2 而 `kind='batch_audit'` →「不認得這種分析檔（batch_audit）」；(c) `write_archive(已存在的路徑, overwrite=False)` → ValueError「不覆蓋」、原檔位元組不變；(d) v1 舊檔（沒有 `model_sha256`）`archive.load_analysis` 照常讀得出；v1 有 `model_sha256` 而不符 → 擋下（Q2 (a)）；(e) `save_model` 的 `build` 回一份 `labels` 和 `recipe.labels` 不同的報告 → ValueError、資料夾裡沒有新檔 | 不核對摘要就載入，等於信任被改過的檔；`load_analysis` 對 v2 傳 None 摘要的錯法只有從它進去才抓得到（審查 A 必修 7 (a)）；存過的檔被覆蓋，審查紀錄會指到不同的模型（設計 §2.8、§4.2「保存」列）；前後不一致的檔不能讀、也不能寫出去（審查 A 必修 7 (b)、建議 5、6、17）。既有 `test_quick_demo_result_can_be_saved_and_reopened_without_caches` 只測 v1 能讀回。 | 紅 |
| T-W3b-9 | `test_batch_store.py::test_model_id_not_version_identifies_a_model` | 同鍵存 v1、v2；手動刪掉 v2 的檔；再存 | 新的那個拿到 v2；三個 `model_id` 互不相同；用 v1、新 v2 的 id 各自 `read_json` 讀到自己的內容 | 審查報告、即時綁定以 `model_id` 引用；版本號可能重複（手動刪檔、從舊備份還原），拿版本號當身分會指錯模型（設計 §2.8「身分」、§4.2「審查報告以 model_id 引用」）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-10 | `test_batch_wizard_lab.py::test_step8_validates_once_on_the_batches_after_the_split_without_recutting_or_refitting` | `gold_ws`（60 天）＋`val_logs`；第②關排除第 56 天整天（驗證期 2 批只因框選不能用）、第⑥關排除一個驗證用的批（manual）；⑤⑥⑦照 `_ready`／`_select`／`_bw_fit` 走完；`bw.do_cut`、`bw.fit_batch_model` monkeypatch 成呼叫就丟 AssertionError（建模之後才換） | `tok, res = bw.validate_lab_model(model, cut, job, gold, by='王小明')`：`res is bw._SCORES[tok]`；`sample_ids == 伺服器重算的 valid_ids`（`lb.time_split(c, gold=store['gold'])`）；瀏覽器送回的 `store['split']['valid_ids']` 改成只剩 3 批 → 結果照舊；`store['gold']` 少一個驗證批 → `_bw_validate` 回紅字 `MODEL_STALE_TEXT`、token None；`yhat` 等於 `score_batches(模型, X_valid)`；`res['holdout']` 等於用 `fs.holdout_sequence(c['batch_ids'], …)`＋`fs.holdout_skill` 自己算的；`_MODELS[model]` 是同一個物件、`n_golden_` 不變；畫面有「驗證期人工排除 3 批（框選 2 批、Gold 1 批），占驗證期」；`tmp_path/'logs'` 裡有一個紀錄檔、一筆、`by=='王小明'`；`model=None` → `FIT_FIRST_TEXT` | 第⑧關只能用分割點以後、建模完全沒用到的批考一次；拿瀏覽器的清單、重切（舊第⑧關配不到化驗值）、或驗證時重建模型，驗證批就可能混進建模、或考的不是存下來的那個模型（設計 §2.5、§2.7）。既有 `test_lab_cut_feeds…` 只測「擋下」；「不重切」只在這條測（§6 第 4 條不重複）。 | 紅（沒有 `_bw_validate`） |
| T-W3b-11 | `test_batch_wizard_lab.py::test_step8_shows_predictions_only_when_both_baselines_are_beaten_and_keeps_g1_in_engineering_details` | `_predictable_version(related=True, seed=0)`；`related=False, seed=0`；`related=True` 但第②關只框前 45 天（驗證 8 批）；都加 `val_logs` | 可預測：`status=='skill'`、show、do_g2，主畫面有「結論：有預測力」「之後審查與即時會顯示預測值」「可判斷」；只跟自己相關：status ∈ {`none`, `below_last`}（設計 §4.2）、不 show，有「預測值：不顯示」；第②關只框 45 天：`too_few`、「驗證批太少，不能判斷」、「不做——驗證批太少（可判斷 0／8 批）」。三種的主畫面（`_outside_details`）都**沒有** G1、Ŷ、GSI、leverage、CV+、T²、SPE、誠實最壞覆蓋、≥80%；都有「時間前後相依時，這個範圍沒有理論保證」；工程細節有「化驗值本身有沒有偏（未校準，可能常誤報）」；正常的驗證批被標出的比例 ≤ 0.2 時沒有 `FLAG_WARN`、把 `valid_flagged.frac` 改成 0.3、`warn` 改成 True 重畫 `validation_view` 時有，而且有「這一版的界限只用建模用的批自己算」 | 「兩件事分開判」是這一關存在的理由：預測不了還顯示預測值，現場會照著錯的數字判斷；G1 未校準時放主畫面，會把誤報講成模型或製程的問題（設計 §2.7、§0.1 第 4 題、§4.2「第⑧關主畫面不含 G1」列）；K 折 CV+ 的理論底線在時間相依時不成立，不能寫（設計 §2.7 K6）；警語要說出已知原因，不讓分析師去找不存在的製程問題（審查 B 必修 1）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-12 | `test_batch_wizard_lab.py::test_step8_counts_settings_changed_after_seeing_validation_per_data_on_the_server` | `gold_ws`＋`val_logs`：A 驗證（by 王小明）→ B：第⑥關多排除一個建模用的批、重建、驗證 → C：第⑤關多勾「最大」、重做⑥⑦、驗證 → D：改回 A 的設定、驗證 → E：D 的模型再按一次驗證（by 李小華）→ G：「另一個分頁」用 C 的設定重建、驗證 → 用 E 的 token 保存（照 T-W3b-13 的保存做法）→ 清空 `bw._SCORES`、`bw._MODELS`、`bw._MODEL_META`（模擬程式重開）→ 用 A 的設定重建、驗證 → F：另一份資料版本驗證；另外 `store.append_validation` monkeypatch 成丟 `LockBusy`、`bw.VAL_LOG_DIR` 設成 None 各按一次 | K：A 0（`CHANGES_ZERO`，共驗證 1 次）、B 1（what＝['gold']）、C 2（what 含 'stats'、'features'）、D 3、E 3（共驗證 5 次）、G 4；**保存的模型 `validation.n_changes == 4`**（算到保存那一刻，含 E 之後別的分頁的 G）、**`n_changes_at_validation == 3`**（算到 E 為止）、**`n_settings == 3`**（A、B、C 三組；D、E 和 A 相同、G 和 C 相同）、`current` 是 E 那一筆、`first_seen` 是 A 那一筆；「程式重開」後再驗證 → 5（G→A′ 不同；紀錄在磁碟上，接著數）；F 自己 0（A 那一份資料仍是 5，互不影響）；「程式重開」後那次的畫面寫「看過驗證成績後改設定：5 次、試過 3 組不同設定（這份資料在這台伺服器上共驗證 … 次，誰驗證的都算；改了：第⑥關的合格基準（Gold）、第⑤關的統計量、第⑦關的指標；第一次看到的結論是「…」…王小明）」；用 `tep_tp` 驗證時工程細節有 `LOG_SCOPE_DEMO`、自家資料沒有；紀錄檔在 `tmp_path/'logs'/` 裡、鎖檔是 `tmp_path/'logs.lock'`、每筆有 `by`；`LockBusy` → 紅字「驗證紀錄寫不進去」、token None、`_SCORES` 沒有多一筆；`VAL_LOG_DIR` None → `VAL_LOG_UNSET_TEXT` | 反覆看驗證結果再調設定，驗證就變成調參，成績會偏高（設計 §2.5、§2.8「驗證後改動」、§4.2 列）；只看 `time_split` 的指紋會漏掉 Gold、統計量、指標的改動（W3a §4.8）；記在分頁或記憶體裡，開新分頁、程式重開就從 0 數，存進模型的紀錄會說得比它知道的多（審查 B 必修 5、Q6 (c)）；沒記到的驗證不能讓人看到成績；只記到保存那一刻的 K，審查頁會把它讀成「這個模型是改了 4 次才得到的」，試過幾組設定才是跟挑選偏差有關的數（審查 A、B 複核）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-13 | `test_batch_wizard_lab.py::test_step9_saves_a_versioned_model_that_recomputes_the_same_xstar_and_reopens` | `_predictable_version(seed=1)`＋`val_logs`；第①關標籤 L1／A／P-1；走到第⑧關驗證；`_bw_model_name` 帶預設名稱；`_batch_finish`（`quick.ctx` 的 `triggered_id='bw-next'`、step 9、`_ADVANCED_STATES` 照畫面值；`_batch_finish` 綁的是 conftest 的暫存資料夾，所以照既有 `save_analysis` 的做法把 `archive.save_lab_model`、`archive.list_reports` monkeypatch 成改用 `tmp_path`）；資料夾裡先放一個 v1 檔（`save_analysis` 存的） | 回 `('analysis', id, '', '')`；`read_report` 的 `schema_version` 2、`kind`、`version` 1、`labels`；`recipe_from_dict(report['recipe'])` 通過；`recipe.split == 伺服器重算的 split`、`features.stats == ['mean','std']`、`features.selected == 模型的特徵欄`、`gold.ids`、`model.cv_fold_mode=='time_block'`、`model.alpha == 模型的 config.cp_alpha`、`validation.n_changes == 0`；**`apply_recipe(bw.lab_source_for(q1), recipe_from_dict(report['recipe']))` 的 `batch_ids` 相同、`xs[selected]` 在建模用的批的列和 `gx` 逐值相同、在驗證用的批的列和 `results` 的 X* 逐值相同**；`archive.load_analysis` 讀回的模型對驗證批的預測和報告的 `yhat` 相同；同一次驗證再按一次 → 同一個 id；**同一次驗證換保存人再存 → 另一個 id、`version` 2**；把料號別改成 P-2 再存 → 另一個 id、`version` 1；重新驗證後用 P-1 存 → `version` 3；`_batch_history` 的選項有「· v3 ·」、訊息「已保存模型 v3：…」，**v1 檔的選項後面有 `LEGACY_TAG`**、`_batch_open` 打開它有 `LEGACY_NOTE` | 「精靈第⑨關也能保存」（設計 §4.2 第 2.0 列 AF3 更正）；照同一套做法算（使用者要求，設計 §4.2「照配方重算」列）：配方漏記統計量、採用的指標或分割點，之後審查就算出不同的批或特徵；版本與身分（設計 §2.8）；v1 舊檔仍列得出來、標舊版（設計 §4.2 保存列；審查 A 必修 7 (c)）；換了保存人卻回第一個人的檔，紀錄就記錯人（審查 A 建議 1）。既有測試沒有覆蓋（AF3 起精靈那一支一律擋下）。 | 紅 |
| T-W3b-14 | `test_batch_wizard_lab.py::test_step9_views_hide_what_the_validation_did_not_earn` | 手組的 `lab_validation` 結果 dict（6 批；幾種 verdict、殘差、旗標）與 `validation_record`＋假的 `_MODELS` 項目（給 `deviation_rank` 的建模用的批） | (a) show False：卡 1「沒有預測力」、卡 3 有「預測值收起，這一半不看」、圖只有化驗值一條 trace；(b) show True：圖有「預測值」與「可信範圍」；(c) do_g2 False：卡 2「不做」＋「可判斷 0／6 批」；(d) 殘差 `n_measured` 0、`n_off_domain` 6、`alarm` False（每一批都被域閘拿掉）→ 卡 2「資料不足」、class 不含 `healthy`、有「6 批的製程指標和建模資料差太多」；`n_measured` 3（< 5）、`alarm` False →「資料不足」、`unknown`；同上而 `alarm` True → class 含 `warning`（橘色）、有「已有偏移跡象」；`n_measured` 6、`n_off_domain` 0、`alarm` False →「未觸發」、healthy、「可判斷 6／6 批」，**不出現「其餘」「差太多」「前後相關」**；另組 27 批、`n_measured` 26、`n_off_domain` 0 → 有「1 批因為前後相關的修正要用到前一批，沒有判斷」、**沒有**「製程指標和建模資料差太多」；各種情況都不出現「離建模資料太遠」（那是卡 3 給 leverage 的白話名）；(e) 卡 3：沒有批被標出 → healthy；1／6 批 → class 含 `warning`；2／6 批 → `alarm` 而且有 `CARD_G3_WARN`；(f) `valid_flagged.invalid==['leverage']`、沒有批被標出：卡 3 是「有效的檢查都在建模範圍內」、class 不含 `healthy`、小字有「「離建模資料太遠」這項檢查無效，不算進批數」；工程細節有「這項檢查目前無效，不算進批數」；`valid_flagged.invalid==['spe']`（控制限是 0）、沒有批被標出：卡 3 是「製程指標都在建模範圍內」、healthy、**卡上沒有「指標之間的關係」也沒有「無效」**，工程細節有 SPE 那一行 `CHECK_INVALID`（「已含在 T² 那一項」）；主畫面沒有 GSI、leverage、Ŷ、CP-band、T²、SPE；細節：show False 時「預測值」那一列是「不顯示（…）」、工程細節有「沒有證明能預測，只供核對」；有「P01 的平均」與幾個標準差的表；(g) `_inspection_choices` 的選項寫當地時間與化驗值，要確認的批有「需要確認」；(h)（Q1 (a)）`result_summary` 的主卡片沒有「G1」、工程細節裡有「未校準」；(i) `verdict_title`：R² 0.4996、`min_r2` 0.5 →「0.49，< 0.5」；R² 0.5 →「0.50，≥ 0.5」；`min_r2` 0.6、R² 0.55 →「< 0.6」；(j) `validation_view`：結論字照新的 `VERDICT_TITLE`（「沒有明顯贏過」）；`few` 時有「批數少，只能當參考」；R2_HELP 有「通常是負的」；show False 時有 `COVER_HIDDEN`、有寬度的倍數；有「占驗證期」；`unused_after_modeling.m` 3 時有「之後還有 3 筆例行化驗沒有用」；`n_changes_at_validation` 3、`n_changes` 4 時有「這個模型驗證當下是 3 次；到保存時共 4 次」、CHANGES_TEXT 有「試過 … 組不同設定」；`model_info.reduced` True 時工程細節有「SPE 只在保留下來的方向上算」 | 沒有證明能預測還顯示預測值、沒贏全期平均還做關係檢查、沒評到幾批還給綠燈，現場會被誤導（設計 §2.8、§2.9「收起與降級」、審查 B 必修 2）；正常批少量被標出用紅色會讓人以為出事（審查 B 建議）；技術詞要收進工程細節（審查 B S16）；印出的 R² 和「≥／<」要在同一側（審查 B 建議）；化驗值前後相關時白化少判的批被說成「離建模資料」，會和卡 3 互相矛盾；主成分全保留時 T² 已經看得到指標之間的關係，卡上寫「這項檢查無效」等於把核心能力講反（審查 B 複核）。既有 `test_step7_views_pick_each_sentence_from_the_numbers` 只測第⑦關。 | 紅 |
| T-W3b-15 | `test_batch_wizard_lab.py::test_step8_counts_only_valid_process_checks_not_g1_or_prediction_range` | (a) 直接呼叫 `process_flags`；(b) `gold_ws`＋`val_logs` 走到第⑦關，`bw.score_batches` monkeypatch 成回固定旗標（驗證批第 i 批：i 除以 4 餘 0 → `t2_over`；餘 1 → leverage 1.6 ＞ 界限 1.5 但 `leverage_informative` False；餘 2 → `yhat_in_range` False、`g3_ad_alarm` True；餘 3 → 都沒有；`spe_lim` 1.0、`band_lo/hi` None、`yhat` 0），`bw.YHistoryMonitor` 換成每一點都 `g1_alarm` 的替身 | (a) leverage 超過界限而 `leverage_informative` False → `any` False；True 時 → True；`spe_over` 而 `spe_lim` 1e−29 → `spe` False、`spe_valid` False；`spe_lim` 3.0 → True；`t2_over` → True；只有 `yhat_in_range` False 與 `g3_ad_alarm` True → `any` False；(b) `x_out == [i 除以 4 餘 0]`；`valid_flagged.n` 等於那幾批的數目；`valid_flagged.invalid == ['leverage']`、`raw['leverage']` 等於餘 1 的批數；`g1.n_flagged` 等於驗證批數（G1 照算，只是不算進批數） | 「正常的驗證批被標出」把程式自己判定無效的檢查、未校準的 G1、預測值超出範圍也算進去，現場規模下正常批 99%～100% 被標，分析師會去找不存在的製程問題（審查 B 必修 1；設計 §2.9 第 6 點）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-16 | `test_batch_store.py::test_versions_do_not_skip_a_file_that_is_briefly_unreadable` | 同鍵先存一個 v1；`store._open` monkeypatch 成第一次開那個檔丟 `PermissionError`、之後照常；`time.sleep` 換成不等 | `next_version` 回 2（沒有跳過那個檔）；`read_json` 同樣重試後讀得到；改成每次都丟 `PermissionError` → `next_version` 丟 `PermissionError`（不回 1）；改成丟 `PermissionError` 以外的 `OSError`（例如 `OSError(5, …)`）→ 第一次就丟出、`time.sleep` 一次都沒被叫（第 2.1 版：只重試 `PermissionError`）、也不跳過；掃描到讀取之間檔被刪掉（`FileNotFoundError`）→ 跳過、回 1 | Windows 上剛換名的檔被別人讀時會短暫 `PermissionError`（devlog 2026-10-31 `_seal`）；跳過這種檔會算出重複的版本號，正是鎖要防的事；存完馬上回歷史分析時清單也會讀不到剛存的檔（審查 A 必修 3）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-17 | `test_batch_wizard_lab.py::test_save_failures_say_what_happened_and_what_to_do` | 照 T-W3b-13 走到可以保存（`val_logs`）；分別 monkeypatch | (a) `store.save_model` 丟 `LockBusy` → `save_lab_model` 丟 ValueError 而且 `str(e) == SAVE_BUSY_TEXT`；經 `_batch_finish` 的訊息是「保存未完成：另一個人正在保存或驗證，請稍後再按一次保存。結果仍保留在此頁，可修正後重試。」（沒有「。。」）；(b) 丟 `PermissionError(13, …, 'x.zip')` → 訊息含「剛好讀不到已存的檔案（x.zip）」與「請再按一次保存」；(c) 驗證後把 `tmp_path/'logs'` 裡的紀錄檔刪掉 → `VAL_LOG_STALE_TEXT`；(d) 簡易設定那一支：`archive.save_analysis` 拿鎖時丟 `LockBusy`（monkeypatch `file_lock`）→ 訊息沒有「。。」 | 兩句錯誤訊息沒有測試（審查 A 建議 11）；「有人在存」「剛好讀不到」「紀錄不見了」要做的事不同，訊息要分開說；簡易設定改在鎖裡寫之後多了「等鎖」這條路（§9）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-18 | `test_feature_select.py::test_line_like_lines_never_earn_predictions_when_validated_in_time_order` | `tests/lab_fixtures.py::line_like_batches(seed)`（預設 n=300、p=60）種子 0～9；前 240 批 `fit_batch_model(..., cv_fold_mode="time_block")`、後 60 批 `score_batches` 取預測值；`holdout_sequence`（批號照順序、沒有拿掉的批）＋`holdout_skill` | **前提**（第 2.1 版）：每個種子 `fs.interleaved_cv(X, y)['model']['r2'] > 0.3`（交錯切時陷阱存在，設計 §4.2「證明陷阱存在」；和既有 AF5a 測試同一個量法，夾具被改掉時這條會紅、不會空過）；10 個種子的結論都 ∈ {`none`, `below_last`}，而且 `show_prediction` 都是 False | 設計 §4.2「依時間驗證＋基準＋交錯並列：這個功能存在的理由」列：化驗值和每個製程指標都無關、模型只能靠認得是哪一段猜得準時，依時間的驗證不能說它有預測力（交錯切時 R² 會在 0.3 以上，陷阱存在）。審查 B 模擬 p=60 時 80／80 次在允許的結論內，這條不會不穩（審查 B 必修 6；複核實跑種子 0～9 是 7 個 `none`、3 個 `below_last`，那 3 個讓 M3 抓得到）。AF5a 只測了第⑦關；T-W3b-11 的「只跟自己相關」是純 AR，沒有換段結構。執行時間約 1 秒（審查 B 複核實跑約 0.3 秒；加上交錯切的前提另算，實作時量）。 | 紅 |
| T-W3b-19 | `test_batch_wizard_lab.py::test_batch_detail_names_only_the_parameter_behind_a_check_that_really_tripped` | 手組的 `lab_validation` 結果（5 批）＋假的 `_MODELS` 項目 | `push_param`：(A) 只有 T² 超限、`g3_ad_top='P02'`（預測值超出範圍給的）、**也帶 `rbc_top='P04__mean'`**（實際的 `score_batches` 在只有 T² 超限、沒降維時也會給 `rbc_top`；第 2.1 版）→「—（多個指標一起偏，看下表）」；(B) leverage 有效而且超限、`g3_ad_top='P01'` →「P01」；(C) SPE 有效而且超限、沒降維、`rbc_top='P03__mean'` →「P03 的平均」；(D) 同 (C) 但 `summary.reduced` True →「—（多個…）」；(E) 沒有被標出 →「—」；`lab_batch_detail` 有 `DEV_NOTE`（「指標之間的關係變了」） | 「哪個參數把這一批推出建模範圍」指到不相干的參數比不指更糟（`mapping.py` 的原則；審查 B 必修 7）；每個指標都只偏一點時，正是單一參數看不到的隱性偏移（本專案要抓的），要寫出來（審查 B 建議）；只有 T² 超限時 `rbc_top` 也有值，沒放進夾具的話「有 `rbc_top` 就用」這種錯法測不出來（審查 B 複核）。既有測試沒有覆蓋。 | 紅 |
| T-W3b-20 | `test_batch_wizard_lab.py::test_a_broken_validation_log_stops_validation_and_saving_without_rewriting_it` | `gold_ws`＋`val_logs` 走到第⑧關先驗證一次（紀錄檔有一筆、拿到 token）；再把紀錄檔換成三種壞檔，各做一次：(1) 寫入亂碼（不是 UTF-8 的位元組）；(2) 合法的 JSON，但 `key` 是別份資料的；(3) `schema_version` 2 | 每一種：再按「驗證」→ `_bw_validate` 回紅字（`pg-inline-feedback`）、token None，訊息是 store 那句（含檔名與「請工程師檢查，或從備份還原這個檔」），**沒有**「請再按一次」；紀錄檔的位元組和換壞之後完全相同（沒被覆寫、沒被重建）；`_SCORES` 沒有多一筆；用先前那次驗證的 token 呼叫 `save_lab_model` 也丟 ValueError（同一句），模型資料夾裡沒有新的 .zip | 紀錄檔壞了時「驗證與保存都停下、不覆寫、次數不歸零」是保護 K 的那一道（§4.6）；「遇到壞檔就當成空的重來」這種錯法只有這條抓得到（T-W3b-12、T-W3b-17 只測了鎖忙、沒設資料夾、紀錄檔被刪掉）；檔案壞了，再按一次沒用，訊息不能叫人再按（審查 A 複核）。既有測試沒有覆蓋。 | 紅 |

### 5.2 變異測試（實作後在暫存複本故意改錯，必須被抓到；照 `batch_protocol.md` §5：正斜線路徑、探針確認載入的是複本）

| # | 變異 | 應被抓到 |
|---|---|---|
| M1 | `skill_verdict` 的 `<=` 改 `<`（剛好 10% 不算贏） | T-W3b-1 (a) |
| M2 | 贏的條件改成 `model <= (1 + margin) × base` | T-W3b-1 (d) |
| M3 | `show_prediction = beats_last or beats_mean` | T-W3b-1 (e)(f)、T-W3b-11、T-W3b-18 |
| M4 | `do_g2 = beats_last` | T-W3b-1 (e)(f) |
| M5 | 拿掉 `too_few` 那一支 | T-W3b-1 (g)、T-W3b-11 |
| M6 | R² 門檻 `>=` 改 `>` | T-W3b-1 (c) |
| M7 | 寫死 0.10，不讀 config | T-W3b-1 (j) |
| M8 | 全期平均用建模＋驗證全部的批 | T-W3b-2 (b) |
| M9 | 第一個驗證批的上一批用它自己 | T-W3b-2 (b) |
| M10 | R² 分母用建模用的批的平均 | T-W3b-2 (b) |
| M11 | `band_coverage` 改成嚴格不等式 | T-W3b-3 |
| M12 | `deviation_rank` 依原單位差的絕對值排 | T-W3b-4 |
| M13 | `recipe_from_dict` 讀到 labels 時忽略（放 None） | T-W3b-5（來回不等）、T-W3b-13 |
| M14 | 拿掉「五段要一起」的檢查 | T-W3b-5 |
| M15 | `_check_record` 不比 `selection.selected` 與 `features.selected` | T-W3b-5 |
| M16 | `label_key` 不做 NFKC／casefold | T-W3b-6 |
| M17 | `label_key` 少了化驗項目 | T-W3b-6 |
| M18 | `next_version` 移到 `file_lock` 外面 | T-W3b-7 |
| M19 | `next_version` 不看 `kind` | T-W3b-6（`batch_audit` version 9 的檔 → 拿到 v10） |
| M20 | `load_trusted` 不比 sha256 | T-W3b-8 (a) |
| M21 | `write_archive(overwrite=False)` 改 `os.replace` 不查存在 | T-W3b-8 (c) |
| M22 | v2 的檔名用 `label_key`＋版本（不是 uuid） | T-W3b-9 |
| M23 | `validate_lab_model` 讀 `gold['split']['valid_ids']`（瀏覽器的） | T-W3b-10 |
| M24 | `validate_lab_model` 不比 `meta['gold']['gold']` 與 `gold['gold']` | T-W3b-10 |
| M25 | 驗證時用建模＋驗證的批重建模型 | T-W3b-10（`fit_batch_model` 丟錯） |
| M26 | 驗證時用 `do_cut` 重切 | T-W3b-10 |
| M27 | 驗證把 Gold 排除的驗證批也算進去 | T-W3b-10 |
| M28 | `fit_from_job` 不傳 `cv_fold_mode="time_block"` | §6 第 5 條（`cv_fold_mode_`）、T-W3b-13（`model.cv_fold_mode`） |
| M29 | `fit_from_job` 的固定時長那支也傳 time_block | §6 第 9 條 |
| M30 | G1 計數寫在主畫面 | T-W3b-11 |
| M31 | 可信範圍那句接回「誠實最壞覆蓋」 | T-W3b-11、§6 第 6 條 |
| M32 | 指紋的 `parts` 少了 `gold` | T-W3b-12（B 不加 1） |
| M33 | 指紋的 `parts` 少了 `features` | T-W3b-12 |
| M34 | 同一個指紋重按也 +1 | T-W3b-12（E） |
| M35 | 驗證紀錄改存在記憶體（模組 dict 或 `_Lru`），不寫磁碟 | T-W3b-12（「程式重開」後接著數、紀錄檔存在） |
| M36 | 紀錄的鍵不分資料 | T-W3b-12（F） |
| M37 | 配方不填 `features.stats`（照 `c["recipe"]` 原樣） | T-W3b-13 |
| M38 | 配方不填 `split` | T-W3b-5（五段要有 split）、T-W3b-13 |
| M39 | 版本號一律 1 | T-W3b-13 |
| M40 | 標籤取第①關載入時的值，不取保存當下畫面的值 | T-W3b-13（P-2） |
| M41 | 重複保存不認同一次驗證（每次都新存） | T-W3b-13 |
| M42 | `check_lab_current` 不比延遲（`rule_from_settings`） | §6 第 2 條 |
| M43 | `check_lab_current` 不比框選 | §6 第 2 條 |
| M44 | `check_lab_current` 不比 Gold | §6 第 2 條 |
| M45 | 第⑨關卡 3 在 show False 時照樣寫預測值超出範圍 | T-W3b-14 (a) |
| M46 | 細節在 show False 時照樣寫預測值 | T-W3b-14 (f) |
| M47 | `_batch_finish` 精靈那一支的例外訊息不去句號 | §6 第 1 條、T-W3b-17 (a) |
| M48 | 精靈那一支被擠掉時照舊寫「結果仍保留在此頁」 | §6 第 1 條 (e) |
| M49 | `holdout_sequence` 不含 `dropped_ids`（交界那批被拿掉） | T-W3b-2 (b)（v1 猜 3 不是 4） |
| M50 | `holdout_sequence` 不含指標算不出的驗證批 | T-W3b-2 (c)（v3 猜 10 不是 12） |
| M51 | `holdout_sequence` 把 Gold 排除的批放進序列 | T-W3b-2 (a)(b) |
| M52 | 全期平均用 `train_ids`＋`dropped_ids` | T-W3b-2 (b)（猜 2.5 不是 2） |
| M53 | `x_out` 算進無效的 leverage | T-W3b-15 |
| M54 | `x_out` 算進 G1 | T-W3b-15 (b) |
| M55 | `x_out` 算進預測值超出範圍（例如改用 `g3_ad_alarm`） | T-W3b-15 |
| M56 | `x_out` 算進控制限是 0 的 SPE | T-W3b-15 (a) |
| M57 | 卡 2 在可判斷的批少於 5 時照殘差監控給綠燈 | T-W3b-14 (d) |
| M58 | 卡 2／`G2_TEXT` 不寫「可判斷 a／n 批」 | T-W3b-14 (c)(d)、T-W3b-11 |
| M59 | `write_archive` 拿掉 `mkdir` | T-W3b-6（資料夾還不存在） |
| M60 | `next_version` 遇到 `PermissionError` 跳過該檔 | T-W3b-16 |
| M61 | `_retry` 不重試（第一次就丟） | T-W3b-16 |
| M62 | `_check_record` 改回 `!= MODEL_ALGORITHM` | T-W3b-5（升版後舊算法讀不回） |
| M63 | `interleaved` 欄在 `scores` 是 None 時直接讀鍵 | §6 第 1 條 (d)（TypeError） |
| M64 | `push_param` 一律用 `g3_ad_top` | T-W3b-19 (A) |
| M65 | `verdict_title` 的 R² 四捨五入 | T-W3b-14 (i) |
| M66 | `verdict_title` 寫死 0.5 | T-W3b-14 (i)（`min_r2` 0.6） |
| M67 | `save_model` 不先核對讀得回來就寫 | T-W3b-8 (e) |
| M68 | `read_report` 對 schema 2 不看 `kind` | T-W3b-8 (b) |
| M69 | `check_model_report` 不比 `title`／`created_at`（兩個各拿掉一次） | T-W3b-8 (b)（`title`、`created_at` 不一致各一個案例） |
| M70 | 驗證紀錄寫不進去仍顯示成績 | T-W3b-12 |
| M71 | 存進模型的 K 只算到這次驗證（保存時不重讀紀錄） | T-W3b-12（保存時是 4 不是 3） |
| M72 | 卡 3 在 0 < 比例 ≤ 2 成時用紅色 | T-W3b-14 (e) |
| M73 | 去重的鍵不含保存人 | T-W3b-13 |
| M74 | `_batch_finish` 精靈那一支先用 `is_lab_model` 擋 | §6 第 1 條 (e)（被擠掉時訊息變成「只保存以化驗切批」） |
| M75 | leverage 檢查無效、沒有批被標出時卡 3 照樣給綠燈 | T-W3b-14 (f) |
| M76 | 紀錄檔壞了時當成空的重來（覆寫或另開一份） | T-W3b-20（位元組不變） |
| M77 | 紀錄檔壞了時保存照存 | T-W3b-20 |
| M78 | 紀錄檔壞了時的訊息接「請再按一次」（套進 `VAL_LOG_FAIL_TEXT`） | T-W3b-20 |
| M79 | 卡 2 把白化少判的批寫成「製程指標和建模資料差太多」（不拆兩種） | T-W3b-14 (d)（26／27、0 批離範圍） |
| M80 | 卡 2 在 a＝n 時照寫「其餘」那一段 | T-W3b-14 (d)（6／6） |
| M81 | SPE 控制限是 0 也讓卡 3 寫「無效」或變灰 | T-W3b-14 (f) |
| M82 | `push_param` 有 `rbc_top` 就用（不看 SPE 有沒有超限） | T-W3b-19 (A) |
| M83 | `COVER_WIDTH` 的分母用驗證批的化驗值標準差 | T-W3b-3 |
| M84 | `_retry` 也重試 `PermissionError` 以外的 `OSError` | T-W3b-16（`time.sleep` 被叫） |
| M85 | 存進模型沒有「算到這次驗證為止的 K」，或兩個 K 弄反 | T-W3b-12（3 與 4） |
| M86 | 試過的設定數用 K＋1 算 | T-W3b-12（是 3 不是 5） |
| M87 | 少於 5 批而有偏移跡象時用灰色 | T-W3b-14 (d) |

### 5.3 受影響的既有測試檔（實作中與修正時要跑）

`tests/test_batch_wizard_lab.py`、`tests/test_batch_wizard.py`、`tests/test_batch_onboarding.py`、`tests/test_batch_review_ui.py`、`tests/test_batch_recipe.py`、`tests/test_feature_select.py`、`tests/test_batch_store.py`（新）、`tests/test_workbench_ui.py`（失效鏈、busy op、CSS）、`tests/test_ui_common_g1.py`（`PREFILL_STATIC`）、`tests/test_batch_avm_isolation.py`（新模組 `store`）、`tests/test_outage_events.py`（不補值掃描涵蓋新程式）、`tests/test_lab_batches.py`、`tests/test_batch_mapping.py`、`tests/test_residual_monitor.py`、`tests/test_line_page_l2.py`（callback 登記）、`tests/test_workflow_safety.py`（`score_test_interval`）、`tests/test_storage_tool.py`、`tests/test_storage_safety.py`（`batch_analyses` 與鎖檔位置、`batch_validation_logs`）。

## 6. 既有測試要改的期望值（逐條；原因寫進測試的 WHY，原本「原因要講對」的斷言不刪）

| # | 測試 | 原期望 | 新期望 | 原因 |
|---|---|---|---|---|
| 1 | `test_batch_onboarding.py::test_ninth_step_saves_before_returning_and_failure_keeps_results` 的 (c)（`:126-138`） | 精靈那一支遇到化驗切批的模型回 `bw.LAB_SAVE_TEXT`；`LAB_SAVE_TEXT` 含「之後的版本會改成…」 | (c) 化驗切批的模型**還沒驗證**（`score` 用簡易設定那一次的）→ `refused[3]` 以「保存未完成：」開頭、含 `archive.VALIDATE_FIRST_TEXT` 的字、不含「。。」，不存；(d)（只當 (e) 的準備；「存得進去」由 T-W3b-13 測，不重複）同一個模型補上第⑦關的採用組（`bw._MODEL_META[m]['feature_select'] = {'selected': list(cols), 'scores': None}`：這條直接呼叫 `fit_from_job`、沒經過第⑦關的「建立模型」，§2.5 的介面要測試自己給）、`monkeypatch.setattr(bw, 'VAL_LOG_DIR', str(tmp_path / 'logs'))`、按 `bw.validate_lab_model` 驗證 → 不丟例外、`res['interleaved'] == {"available": False, "folds": None, "time_r2": None, "interleaved_r2": None, "gap_warn": False}`（`scores` 是 None；M63）；(e) 把這個模型從 `bw._MODELS` 與 `bw._MODEL_META` **一起**拿掉（照 `_MODELS` 的 `on_evict`）再存 → 訊息是「保存未完成：」＋`SAVE_RELEASED_TEXT`，沒有「結果仍保留在此頁」、沒有「只保存以化驗切批」。(a)(b) 不變 | AF6：第⑧關能驗證以化驗切批建的模型了，兩邊共用 `_batch_finish` 的意圖不變。交接 AF3 的「。。」與「結果仍保留」。審查 A 必修 1：只拿掉 `_MODELS` 時 `_MODEL_META` 還在，測不到真正被擠掉的情況（真的被擠掉時兩個一起不見，先用 `is_lab_model` 擋會說錯原因）。 |
| 2 | `test_batch_onboarding.py::test_advanced_finish_rejects_configuration_changed_before_invalidation`（`:78-87`） | 用簡易設定的模型改 `current_snapshot` 的鍵，`validate_current` 擋下 | 改寫：用 `tep_tp` 以化驗切批建模、補上採用組並驗證（照第 1 條 (d) 的做法），`snap = quick.advanced_snapshot(畫面值)`；`archive.check_lab_current` 原樣通過；逐一改 `delay`、`intervals`（加一段排除）、`params`、`stats`、`gold`（指紋改掉）、`cut`、`dataset` → 各自丟 ValueError、訊息點名那一關（「第②關的切批設定」「第②關框選…」「第③關的參數」「第⑤關的統計量」「第⑥關的合格基準」「第④關的切批…」「第①關…」）；另外斷言 `('bw-sel-features', 'value')` 不在 `quick._ADVANCED_STATES` 裡 | 意圖不變（設定在失效鏈清掉結果之前就改了，保存要擋）；比對的對象改成配方（交接 AF3「`advanced_snapshot` 改成比對配方」）；`validate_current` 刪掉；第⑦關的勾選框不比（審查 A 必修 4：AF5b 採用系統組時勾選框不影響模型，比了會把每個採用系統組的模型擋下）。 |
| 3 | `test_batch_recipe.py::test_recipe_rejects_unknown_fields_bad_rules_and_newer_versions`（`:277-278`） | `{**d, 'labels': {}}` → 「配方有這一版不認得的項目」 | 改用 `{**d, 'owner': {}}` | AF6 起 `labels` 是配方的欄位（W3a §4.9 預留）；意圖（不認得的欄位擋下）不變。`labels` 半套的情況由 T-W3b-5 測。 |
| 4 | `test_batch_wizard_lab.py::test_lab_cut_feeds_steps_5_to_7_and_step_8_refuses_instead_of_recutting`（`:494-552`） | 第⑧關 `_test_start`、`_bw_msg8_reset`、`_bw_score` 回 `LAB_TEST_TEXT`；`score_test_interval` 丟「最後 2 成」；`_bw_nav` 第 8 步回 `LAB_TEST_TEXT`；「返回基準選取」回第④關；示範資料的 `_test_start` 不丟 TypeError | **改名** `test_lab_cut_feeds_steps_5_to_8_and_step_8_validates`；這條的模型直接由 `fit_from_job` 建，照第 1 條 (d) 補上採用組、`val_logs`；`_bw_validate(1, model, tok, job, gold, '王小明')`（`bw.ctx` 設成按下 `bw-val-run`）回 token、`_SCORES[token]['kind'] == 'lab_validation'`；`score_test_interval` 遇到這種模型丟 ValueError、match `'第⑧關按「驗證」'`；`_bw_nav(1, 0, 8, …)` 還沒驗證時回第 8 步與「請先按「驗證」」、驗證後回 `(9, '')`；示範資料 `tep_tp` 的模型 `_bw_validate` 也不丟例外（舊程式在時區丟 TypeError 的那一處）；刪掉 `bw-back-golden` 與 `LAB_TEST_TEXT` 的斷言；**拿掉 `do_cut` 的 monkeypatch 與「不重切」的斷言**（T-W3b-10 測，不重複；審查 A 建議 9） | 第⑧關從「擋下」變成「依時間驗證」（設計 §2.7、F-65）。 |
| 5 | `test_batch_wizard_lab.py::test_step7_model_is_built_only_from_confirmed_gold_batches_before_the_split`（`:1112-1167`） | （沒有斷言折法與 `selection`） | 加：`m.cv_fold_mode_ == 'time_block'`；`meta['selection']['selected'] == rows == meta['review']['eligible']`、`set(meta['selection']['stable']) == set(Gold 的位置)`；驗證用的 Gold 在 `review.per_batch` 的 `reasons == ['not_selected']` | 交接 AF4：第⑦關對化驗切批的模型改用依時間分塊（設計 §2.7）；`selection` 與 `review` 會寫進存檔，不能互相矛盾。 |
| 6 | `test_batch_wizard_lab.py::test_step7_computes_in_the_background_with_progress_and_its_words_are_plain`（`:1421-1431`） | 註解說 CV+ 那句不在範圍；`head` 不含 GPR…前往測試區間 | 拿掉那行註解；`head`（第⑦關建模完成的主畫面）另外不含 `CV+`、`誠實最壞覆蓋`、`≥80%`，含「依時間分 5 塊」「沒有理論保證」；`'第⑧關' in head` 照舊（新的 `LAB_FIT_DONE`） | 交接 AF5a「✓ 可信帶：CV+（誠實最壞覆蓋…）那句」AF6 換掉（設計 §2.7 K6：不顯示理論底線）。 |
| 7 | `_bw_nav` 的呼叫：`test_batch_review_ui.py:156`、`:160`；`test_batch_wizard.py:217`；`test_batch_wizard_lab.py:225`（`base` 的前三個 `[1, 0, 0]` → `[1, 0]`）、**`:231`（切片 `[*base[:4], None, *base[5:]]` → `[*base[:3], None, *base[4:]]`；審查 A 建議 8）**、`:283`、`:286`、`:289`、`:1098`（兩次）、`:1099`（`:539`、`:541` 在第 4 條一起改寫：`:539` 拿掉第 3 個參數、`:541`「返回基準選取」那一行刪掉） | 第 3 個位置參數是 `bw-back-golden` 的 n_clicks | 拿掉第 3 個位置參數（切片跟著移一格） | `bw-back-golden` 拿掉（§1.3 第 4 點）；只改呼叫方式，每條的期望不變。漏改一處會變成「把 step 當成 n_clicks」，不是紅在預期原因（§9）。 |
| 8 | `test_batch_wizard.py::test_wizard_callbacks_survive_an_entry_released_between_check_and_use`（`:332`） | `_test_start(7)[1] == bw.MODEL_MISSING` | 改成（`bw.ctx` 照同一條測試的寫法 monkeypatch 成 `triggered_id='bw-val-run', triggered=[{'value': 1}]`）`_bw_validate(1, 7, 5, 5, {'cut': 5}, '王小明')` 不丟例外、第 1 個輸出是 None、第 2 個輸出含 `bw.MODEL_MISSING`；另加 `_bw_result_view(8)` 回 `(bw.SCORE_MISSING, 空的 Figure)`、`_bw_model_name(8, 'L1', 'A', 'P-1', '', None) == (no_update, no_update)`（都在 `_GoneBetweenCheckAndUse` 之下） | `_test_start` 刪掉；意圖（先查後取之間被擠掉不丟例外、寫白話）不變，改由第⑧⑨關新的 callback 承擔（審查 A 建議 10：新 callback 也要涵蓋）。 |
| 9 | `test_batch_review_ui.py::test_fit_callback_shows_computed_cvplus_floor_not_fixed_80` | （固定時長的模型） | 加：`m.cv_fold_mode_ == 'interleaved'` | 鎖住「簡易設定／固定時長那支逐位不變」（Rule 3）；化驗切批那支改 time_block 時不能連帶改到這裡。 |
| 10 | `test_workbench_ui.py::test_configuration_edits_invalidate_the_right_downstream_results`（`:53-54`） | `"bw-score-token" in cleared_after("bw-tstart")`、`"bw-model" not in cleared_after("bw-tstart")` | `"bw-score-token" in cleared_after("bw-model")`、`"bw-model" not in cleared_after("bw-score-token")` | `bw-tstart` 拿掉（第⑧關沒有測試設定了）；意圖改成「模型一換，驗證結果就清掉；驗證結果換了，模型不清」。 |
| 11 | `test_batch_wizard.py::test_guard_next_blocks_missing_prereq` | （沒有第 8 步） | 加：`guard_next(8, {"scored": False})` 停在 8、訊息含「驗證」 | 第 8 步的字改了（交接 AF3 `_STEP_HELP[7]` 那一組）；守門的意圖不變。 |

## 7. 行為驗證（第二位驗證者照做；畫面另標 NOT VERIFIED-visual）

1. 隔離：`HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 指到暫存區並 assert（不在專案裡）；自己的 port（例如 8798）；只停自己的 PID；結束時 `data/workspace/catalog.sqlite3` 的 sha256 仍是 `db4e8043…7967`。
2. 造資料：在暫存區寫一支腳本，照 §5.0 `_predictable_version(related=True, seed=0)` 的式子產生 CSV（欄：時間〔當地、沒寫時差〕、P01、P02、P03、模式、產品、機台、Y1〔只有每天 04:00 那一列有值〕）；另一份 `related=False`。從「資料管理」上傳，宣告 Y1＝化驗項目「純度」、單位 %，時區台灣，取值方式時間加權平均、標在區間起點並勾確認。
3. 走精靈 ①→⑦（頁首目前使用者填「驗證者甲」；標籤 L1／A／P-1；②不框；③全選；⑤平均、標準差；⑥不排除、確認；⑦計算、建立模型）。看第⑦關建模完成那段：有「✓ 可信範圍：用建模用的批依時間分 5 塊算（時間前後相依時，這個範圍沒有理論保證）…」，**沒有**「誠實最壞覆蓋」。
4. 第⑧關按「驗證」：看到「結論：有預測力（驗證 R² 0.9x，≥ 0.5）」、「預測值：兩個最簡單的猜法都贏 10% 以上…」、「製程與品質的關係有沒有變：…（可判斷 a／23 批…）」、三列數字表與「全期平均…R² 通常是負的」、「建模用的批上（第⑦關）：依時間 5 塊 R² …、交錯切…」、「可信範圍：驗證用的 23 批裡有 … 批的化驗值落在範圍內（…；23 批時差 1 批就差 4 個百分點）。…沒有理論保證。範圍平均寬約是…倍。」、「正常的驗證批被標出：…」、「驗證期人工排除 0 批（框選 0 批、Gold 0 批），占驗證期 23 批的 0%。」、「看過驗證成績後改設定：0 次（這份資料在這台伺服器上共驗證 1 次…）」；主畫面沒有 G1、Ŷ、GSI、leverage、CV+；打開工程細節才有「化驗值本身有沒有偏（未校準，可能常誤報）」與次數的範圍說明。
5. 次數以資料為單位、存在伺服器上：回第⑥關多排除一個建模用的批、確認、第⑦關重算並建模、第⑧關再驗證：「看過驗證成績後改設定：1 次（…改了：第⑥關的合格基準（Gold）；第一次看到的結論是「有預測力…」，…，驗證者甲）」。重新整理頁面，照第 5 步同樣的設定從第①關重做到第⑧關再驗證：仍是 1 次（指紋相同不加；共驗證 3 次）。**開一個新分頁**照做：仍是 1 次、共驗證 4 次（不從 0 數）。**停掉自己的程式（只停自己的 PID）再啟動**、照做：仍是 1 次、共驗證 5 次。看 `HEALTH_INDEX_MODELS_DIR/batch_validation_logs/` 裡有一個 `.json`、旁邊有 `batch_validation_logs.lock`。
6. 第⑨關：三張卡（卡 2 寫「可判斷 a／n 批」；卡 3 的顏色照比例）、圖（化驗值、預測值、可信範圍；紅點）、點一批看細節（「每個指標偏離建模資料多少」表與「指標之間的關係變了」那句、「哪個參數把這一批推出建模範圍」、工程細節）；名稱自動帶「L1／A／P-1／純度／2025-01-02～…」、保存人帶頁首的目前使用者。按「保存模型」→ 回歷史分析，訊息「已保存模型 v1：…」，清單有「… · v1 · …」。回精靈第⑨關再按一次 → 仍是同一份（清單沒有多一筆）。把保存人改成「驗證者乙」→ 存 → v2。把料號別改 P-2 → 存 → 另一筆 v1。改回 P-1、第⑧關重按驗證、存 → v3。打開 v3：標籤、版本、驗證結論、次數、「查看配方」。
7. 用 `related=False` 那份走一次：「結論：沒有預測力」（或「預測沒有明顯贏過上一批化驗值」）、「預測值：不顯示…」、「不做——模型連全期平均都沒有明顯贏過…（可判斷 0／n 批）」、可信範圍那句有「蓋得住不代表預測準」；第⑨關卡 3「預測值收起」、細節裡預測值「不顯示（…）」。
8. 在暫存區用腳本改一個已存的 v2 壓縮檔的 `model.joblib`（重寫 zip），呼叫 `archive.load_analysis` → 「模型檔和保存時記的摘要不符…」。
9. 簡易設定：「用示範資料體驗訓練」→ 保存照常（v1，`report.json` 多一個 `model_sha256`），歷史分析清單後面有「· 固定分鐘數切批（不能拿來審查其他資料）」，打開有 `LEGACY_NOTE`；簡易設定第 3 步只差 G1 那張卡移到工程細節（Q1 (a)）。
10. 程式停掉之後：`python -m health_index.deploy.storage verify`（隔離目錄）照常，「已存批次分析 N 個檔案」只數 `batch_analyses` 裡的 .zip（不含鎖檔、不含驗證紀錄）；`backup` 到暫存區，打開備份 zip：有 `models/batch_analyses/<id>.zip` 與 `models/batch_validation_logs/<…>.json`，沒有 `.lock`、`.tmp`。
11. 速度（Rule 6，記進 devlog）：第⑧關驗證（含寫紀錄）、第⑨關保存（含檔案大小）、打開「歷史分析」清單（放 50 個 v2 檔時；每個都讀並核對配方，AF5b 會讓 `selection.groups` 變大；審查 A 建議 17）在 120 天資料與「兩年、60 參數」規模各量一次；清單超過 2 秒回報。
12. P2-B1 觸發量測：照 §3.12 跑一次，數字與 `triggered`、`reasons` 寫進 devlog；`triggered` 為真時回報主代理並附原因。

## 8. 文件

- devlog（`docs/devlog/<日期>.md`）AF6 節：做了什麼、主代理對 Q1～Q7 的擇定、與本檔不同之處（Rule 12）、驗證、P2-B1 觸發量測的數字、`triggered` 與原因、存檔大小與速度、已知限制（看過驗證成績後改設定的次數的範圍、備份還原的影響）。
- 設計 `design_v1.md`（AF5b 的擇定已在工作樹裡，AF6 在它 commit 之後改）：§2.7 開頭加「（2026-11 AF6 註）建模留在第⑦關，第⑧關只驗證（W3b §1.3 第 1 點）；『前一批化驗值』的序列照 W3b Q4 (a′)；兩個『沒贏』的結論改寫『沒有明顯贏過』；『製程指標超出建模範圍』只算有效的檢查；可判斷的批少於 5 批時卡 2 寫資料不足」；§2.8 加「（2026-11 AF6 註）保存模組 `batch_avm/store.py`、鎖在資料夾旁、v2 檔名＝`model_id`、認得的算法清單 `MODEL_ALGORITHMS`、驗證紀錄在 `MODELS_DIR/batch_validation_logs/`（Q6 (c)）」；§2.11 加「`batch_p2b1_trigger_frac` 不加進 config：P2-B1 觸發門檻寫死在實驗腳本（W3b §1.3 第 11 點）」；§4.2 第 2.0 列「精靈第⑨關也能保存」改成已由 AF6 測、「依時間驗證＋基準＋交錯並列」列補「第⑧關由 T-W3b-18 測」；**§5.1 AF6 列標已實作，並寫明範圍變了：「用設定建新版本」不在 AF6（主代理擇定 Q3 (a)，延後）**；§5.4 第 13 列補「量法與回報見 W3b §3.12：觸發時回報主代理附原因，不自動提前」。
- `docs/design/user_choices.md`：F-65 的狀態改「已由 AF6 取代（第⑧關依時間驗證、第⑨關可保存）」；主代理對 Q1～Q7 的擇定與本檔 §1.3 裡 Claude 自己定的值（10%、R² 0.5、畫面警語 2 成、驗證批至少 10 批沿用、少於 20 批「只能當參考」、可判斷至少 5 批）編進附錄（接續 F-65）；「沒降維時 SPE 界限改用留出法」列成要問使用者的新題（§10）。
- 交接 `docs/handoff/README.md` §2.2a：AF6 列的狀態，**寫明範圍變了（「用設定建新版本」延後，Q3 (a)）**；「AF6 留給後面的批」：`list_models`、`read_model` 給 AF7；`bw-stable`／`bw-qualified` 元件給清理批；Q3 延後的那一項；P2-B1 量測的結果、原因與排程影響（主代理定）；「沒降維時 SPE 改用留出法」等使用者回答；**給 P2-B1／B3（Q7 (a)）：新批次報告用 `schema_version=2`＋自己的 `kind`（例如 `batch_report`），或另取版本號；不得用沒有 `kind` 的 2，也不要只多加鍵（P2 相容表要求舊程式讀到新批次報告要停下明講）**；`recommend_rmse_frac` 與 `batch_skill_margin` 對齊的結果。
- 指南（只改已經不對的句子；章節改寫是 AF7b）：
  - `docs/guides/restricted_network_trial.md` 第 183、341、898、1540 行的「這一版還走不完（第⑧關還不能驗證、也不能保存）」改成「這一版可以建模、依時間驗證並保存模型；拿保存的模型審查其他資料的頁面在之後的版本」。
  - `docs/guides/deploy_guide.md`：**第 89 行**簡易設定第 4 步「查看 G1／G2／G3、資料不足與降維限制…」改成「查看 G2／G3、資料不足與降維限制（「化驗值本身有沒有偏」G1 收在工程細節：還沒校準，可能常誤報）…」（Q1 (a)）；§2.2 的註（第 99 行）「第⑧、⑨關這一版還不能驗證、保存…」改成「第⑧關改成用分割點以後的驗證用的批驗證、第⑨關保存模型（線別、產品別、料號別與版本）」；九步表第⑧、⑨列（第 112、113 行）加註「舊寫法，交付時改寫」；第 392 行「按「保存分析並完成」後…保存為 `batch_analyses/<分析編號>.zip`」那段補一句「逐步設定存的品質模型是 `batch_analyses/<模型編號>.zip`（有線別、產品別、料號別與版本）；看過驗證成績後改設定的紀錄在 `batch_validation_logs/`，兩者都會進備份。從較舊的備份還原時，之後存的模型與紀錄會不見、版本號會重複出現」（審查 A 建議 15）。
- 程式註解：`frontend/batch_wizard.py:2134-2135`（§3.8；審查 A 建議 13）。
- `docs/handoff/designs/p2/design_final.md:787`（相容表「批次報告」列）：第 2.1 版已照主代理清單加上 Q7 那一句（P2-B1 的實作者讀的是 P2 設計，不一定讀交接 README；審查 A 複核），AF6 不用再改。
- `docs/literature_crossref.md`：不加條目（本批沒有新的文獻主張；依時間交界拿掉共用製程列的做法、「重複使用驗證集會讓成績偏高」都查無條目〔NOT FOUND〕，只當推理用，W3a §4.8）。

## 9. 風險與禁止事項

- **不得改**：`detectors/`（含 `conformal_cv.py`：只經 `fit_batch_model(cv_fold_mode=…)` 透傳）、`health.py`、`interface.py`、`batch_avm/selection.py::cut_batches`、AF2 的後端行為（`lab_batches.py`、`lab_source.py` 一行不改；`recipe.py` 只加欄位與函式，`build_recipe`、`apply_recipe`、`with_outputs`、`_compatibility` 不動）、`mapping.py`、`applicability.py`、`residual.py`、`y_history.py`、`preprocess/`、`deploy/`。
- **簡易設定的畫面與行為不得改；例外只有下面三項**（主代理擇定，計算一行不改）：
  1. **Q1 (a)**：`result_summary` 的「量測品質是否偏移 · G1」卡移到卡片下方的「工程細節」、字改成「化驗值本身有沒有偏（未校準，可能常誤報）…」——只動卡片的位置與字，不動計算。依據：使用者 2026-10-31 第 4 題 (c)、設計 §0.1 第 4 題（「AF6 改舊的 `result_summary` 時，歷史分析看舊報告的畫面一起變」）。
  2. **Q2 (a)**：v1 報告多記 `model_sha256`，載入時有就核對。
  3. **v1 改在資料夾的檔案鎖裡寫**（和 v2 取號排隊，§3.9）：簡易設定保存可能要等最多 15 秒，或寫「保存未完成：另一個人正在保存或驗證，請稍後再按一次保存。…」（審查 A 建議 14）；`write_archive` 先建資料夾、暫存檔名照舊。
  `prepare`、`run`、`run_demo`、`_bq_*` 其他畫面與行為不改。
- **不得改的字串**：§4.7；W3a §4.10。
- **偵測器確定性**（Rule 5）：第⑧關沒有亂數；GPR 的 `random_state` 照產品設定；檔案的 uuid 與時間只是身分與紀錄。
- **容易做錯的地方**：
  1. 第⑧關用到**瀏覽器送回的**分割或 Gold（M23、M24）：一律從 `gold["gold"]` 伺服器重算，再和模型記的比。
  2. 第⑧關不小心重建模型或重切（M25、M26）。
  3. 驗證紀錄記在記憶體或瀏覽器（M35）、沒記到就顯示成績（M70）、保存時不重讀紀錄（M71）。
  4. `time_split` 的指紋被改去收 Gold（W3a §4.10 不得改）：要數 Gold 的改動，用第⑧關自己的 `parts`。
  5. Windows 的 `os.replace` 碰上另一個執行緒正在讀的同名檔會丟 `PermissionError`（`data_workspace._seal` 的教訓）：v2 一律新檔名＋鎖內 `os.rename`；`next_version` 在鎖內讀檔、遇到 `PermissionError` 重試約 0.6 秒、仍失敗整次保存失敗（不跳過）；v1 的覆寫也在同一個鎖裡；驗證紀錄的讀寫全在它自己的鎖裡。歷史分析的清單（`list_reports`）在鎖外讀（有重試）；剛好在它讀同一個檔時 v1 覆寫，是那一次 v1 保存失敗（畫面寫「保存未完成」、再按一次就好；AF6 之前就是這樣，不在本批處理）。POSIX 的 `os.rename` 會默默蓋掉同名檔，「先查存在再換名」只在鎖裡做。
  6. `json.dumps(allow_nan=False)`：報告一定先 `json_safe`；`validation` 先 `json_safe` 再放進頂層與配方兩處（不然兩份不一樣，讀檔時被當成「前後不一致」）。
  7. `_ADVANCED_STATES` 的元件都要在畫面上（`test_initial_layout_has_the_machine_selector_required_by_callbacks` 掃 Input／State／Output）；拿掉 `bw-tstart` 等元件時，所有輸入、狀態、輸出、失效鏈一起拿。
  8. `bw-save-by` 一定要進 `PREFILL_STATIC`（T-N3）。
  9. 刪掉的 callback 的 busy op（`score`）由 `_bw_validate` 接手；一個 op 不得給兩個 callback（`test_workbench_ui` 的 owners 檢查）。
  10. `_bw_nav` 拿掉一個輸入後，所有測試呼叫的位置參數與切片要對（§6 第 7 條），漏一處會變成「把 step 當成 n_clicks」而不是紅在預期原因。
  11. 「製程指標超出建模範圍」照算無效的檢查、G1 或預測值超出範圍（M53～M56）。
  12. `_batch_finish` 精靈那一支先用 `is_lab_model` 擋（M74）：模型被擠掉時原因會說錯。
  13. `VAL_LOG_DIR` 在 `register` 時抓進 closure：測試換不掉，示範資料的次數會跨測試累加。
  14. **兩把鎖不巢狀**：保存時先在紀錄的鎖裡讀完紀錄、放掉，再拿模型的鎖；驗證時只拿紀錄的鎖。不會互相等。
  15. 紀錄檔壞了時當成空的重來、或叫人「再按一次」（M76～M78）：壞檔一律停下、不動檔案、照實寫 store 那句。
  16. 卡 2 把沒判斷的批全說成「離建模資料」（M79、M80）：白化吃掉的批要分開寫；也不要借用卡 3 給 leverage 的白話名。
  17. SPE 控制限是 0 時在卡 3 寫「無效」或變灰（M81）：這時 T² 已經涵蓋指標之間的關係。
- **成本（Rule 6）**：第⑧關（score_batches＋殘差監控＋G1＋寫一筆紀錄）在 41 批驗證時 0.003 秒＋監控（試算），兩年資料預估 1 秒內（NOT VERIFIED）；紀錄檔每份資料一個、每次驗證多約 1 KB；保存：鎖內掃描 O(檔數)、只讀每個檔的 `report.json`、寫檔 O(檔案大小)；打開歷史分析時每個 v2 檔都讀並核對配方（§7 第 11 步量）；GPR 模型檔約隨建模批數平方長（§4.3），10 條線 × 多個版本時資料夾與備份會變大，AF6 量實際大小，超過每個 20 MB 時回報。
- **隔離**：`store.py` 只 import 標準庫、`joblib`、`..deploy.filelock`、`.recipe`；主路徑不得 import 它（既有隔離測試）；不補值掃描（`test_outage_events`）涵蓋新程式：不得用 `fillna`、`interp`、`nan_to_num`…。

## 10. 不確定處（NOT VERIFIED、要問使用者的、待主代理擇定）

- **待主代理擇定**：沒有（Q1～Q6 已擇定；Q7 第 2.1 版照主代理清單定為 (a)，§1.4）。
- **要問使用者**（主代理擇定 Q5：不在使用者 U9 同意的 P2-B1 範圍內）：**沒降維的模型，SPE（指標之間的關係）的界限要不要改用留出法**（建模批輪流留出、用沒看過自己的批定界限）。P2 設計 §6.3 第 2 點的 P2-B1 只對降維的模型用留出界限，沒降維「行為同現況」（界限用建模批自己考自己）；審查 B 的量測顯示超標大部分來自這一塊（TEP 44 個指標 0.586、其中 SPE 0.517；P2-B1 原設計原型不變），同一空間改用 20 折留出界限後降到 2%～6%（審查 B 的原型，NOT VERIFIED）。這屬於判斷數學，AF6 量完、主代理附原因回報後由使用者決定；工作量超出 P2-B1 的 2.5～3 單位多少，NOT VERIFIED。
- **NOT VERIFIED**：
  1. §2.7、§2.8 的試算全是合成或示範資料；真實資料上第⑧關多半是「沒有預測力」或「預測沒有明顯贏過上一批化驗值」（設計 §4.4），這裡無法執行。
  2. 「可預測」格點夾具 5 個種子在 LabSource 層都是「有預測力」、「只跟自己相關」都是「沒有預測力」（§2.7）；經 D1（資料版本）與精靈走同一組式子時，數字可能略有不同。**實作時先量種子 0～4**：T-W3b-11 用的種子 0 不符合斷言就停下回報（不換種子湊）。
  3. P2-B1 觸發的判定式（§3.12）是撰寫者照主代理擇定 Q5 寫的；數字是審查 B 的重推，AF6 照 §3.12 正式量。判定照畫面的定義（只算有效的檢查），所以「指標比批多時 leverage 無效」這件事不會讓比例變高，另外列在 `reasons`（現場規模 p=120 時畫面的比例很低、但 leverage 檢查整個無效：審查 B 複核重跑 S2 只有 0.011、原始 leverage 0.994；§3.12 的預期表）。
  4. 兩年資料的驗證時間、模型檔大小、歷史分析清單的時間（§4.3、§7 第 11 步、§9）；T-W3b-18 的執行時間（約 1 秒，審查 B 實跑 0.3 秒；交錯切的前提另算）。
  5. 10%、R² 0.5、畫面警語 2 成、驗證批至少 10 批、少於 20 批「只能當參考」、可判斷至少 5 批，都是暫定判斷值（設計 §6.2）。
  6. `label_key` 的 NFKC＋casefold 會把「Ａ線」與「a線」當同一條；現場若真的用大小寫區分兩條線（不太可能），版本會合在一起（設計沒問過）。
  7. 看過驗證成績後改設定的次數（§4.6 的已知限制）：重新匯入同一段資料從 0 數、從較舊的備份還原時回到備份當時、兩個人輪流驗證時比各自改的多；這是揭露、不是防弊。
  8. 舊檔沒有 `model_sha256` 時照常載入（§1.3 第 18 點）：被改過的舊檔擋不住。
  9. 「取樣時刻每天浮動時，約一半的模型交界會被拿掉一批」取決於現場實際浮動多少（審查 B，沒有資料）；Q4 (a′) 不論多少都對。
  10. GPR 在 30 維、約 100 批時退化成猜平均（審查 B 的觀察，既有軟測量的性質，不在本批範圍）：會影響現場「沒有預測力」該怎麼解讀，建議主代理另記。
  11. 畫面互動與外觀（NOT VERIFIED-visual）。
- **碰到時怎麼判斷、何時停下**：
  - AF5b 先 commit 而 `feature_select` 的 `selected`／`scores` 改了名字或意義 → 停下回報（§2.5）；`recommend_rmse_frac` 已 commit → 照 §3.1 對齊、devlog 記一句。
  - `_bw_nav`、`_bw_fit` 的參數順序被別的批改過 → 照函式名對照，位置對不上就停下。
  - 驗證批「每一批都算不出指標」在示範資料上就出現（`NO_FINITE_VALID_TEXT`）→ 停下回報（代表第⑦關的前處理和驗證批不相容，要另定）。
  - 「可預測」夾具在精靈路徑上不是 `skill` → 停下（見 NOT VERIFIED 第 2 點）；T-W3b-18 有種子不在允許的結論內 → 停下回報（不換種子湊）。
  - 驗證紀錄檔讀不出來（`ValueError`）→ 驗證與保存都停下、寫明哪個檔（不悄悄重來）。
  - P2-B1 觸發 → 回報主代理並附原因；**不改排程、不改偵測器**。

## 11. 工作量估計（NOT VERIFIED）

設計 §5.1 估 AF6 3 工作單位。第一版估 3.5～4（新模組 `store.py` 約 0.3、看過成績後改設定的計數約 0.2、P2-B1 量測腳本約 0.2、既有測試 11 處改動約 0.2）。第二版另加：驗證紀錄改存伺服器（約 0.2～0.3）、只算有效的檢查與卡 2 的可判斷批數與偏離參數的對法（約 0.2）、新測試 5 條（T-W3b-15～19，約 0.3）、P2-B1 量測加情境與拆解（約 0.1～0.2）。合計約 4.3～5 工作單位（含 2 位獨立驗證與一輪修正）。第 2.1 版多一條測試（T-W3b-20）與幾處畫面字、判定式，約再加 0.1：合計約 4.4～5.1 工作單位。

## 12. 給複核者的重點（請重推，不要相信本檔的結論）

第 2.1 版不再派完整複核（審查 A 複核：改完可以定稿）；實作的驗證者重推時，除了下面第二版的重點，另看第 2.1 版改的：卡 2 沒判斷的批怎麼拆（`n_off_domain`＋白化吃掉的＝n−a）、卡 3 對 SPE 控制限是 0 的處理、紀錄檔壞了時的三條路（壞檔、鎖忙、其他讀寫錯誤；T-W3b-20）、`p2b1_covers` 看主因、存進模型的兩個 K 與試過的設定數 d。

第一版的重點（洩漏、結論規則、指紋與 K、保存、配方五段、與設計不同的點、測試）兩位審查已看過；第二版請複核的地方（兩位複核都已看過；以下是第二版當時的字，和第 2.1 版不同的地方以正文為準）：

1. **Q4 (a′)**：`holdout_sequence` 的序列與第⑦關 `fs.time_cv` 是不是同一個定義；T-W3b-2 的數字；Gold 排除的批不進序列、指標算不出的驗證批進序列，有沒有漏掉別種「不在序列」的批。
2. **只算有效的檢查**（§1.3 第 12 點、`process_flags`）：和 `residual.py` 的域閘（照算 SPE 控制限是 0 的情況）不一致的地方，畫面字有沒有自相矛盾（卡 2 說「離建模資料太遠、不判斷」、卡 3 說「都在範圍內」）。
3. **P2-B1 的判定式**（§3.12）：用畫面的定義算比例、無效的 leverage 只列在 `reasons`，是不是量到了該量的東西；「一半以上的種子降維」當作「P2-B1 修得到」的分界合不合理。
4. **卡 2 的規則**：可判斷的批少於 5 批時一律「資料不足」（照清單字面，有偏移跡象時只在小字寫），會不會藏住該看的告警。
5. **伺服器上的驗證紀錄**：兩把鎖的順序、壞檔時擋下驗證、存進模型的 K 算到保存那一刻（含之後別人的驗證）、兩個人輪流驗證時的算法；`VAL_LOG_DIR` 的測試隔離。
6. **`store`**：重試的範圍（`FileNotFoundError` 跳過、其他 `OSError` 重試後丟出）、寫檔前核對讀得回來、`read_report` 依 `kind` 分支、`MODEL_ALGORITHMS`。
7. **測試**：每條新測試在對應的變異下會不會紅；拿掉的 4 處重複是不是真的重複；T-W3b-12 的流程做不做得到（`_SCORES` 只有 4 格：E 的 token 在 G 之後還在）；T-W3b-18 會不會不穩。
8. **Q7**：P2 設計的批次報告 v2 計畫和本檔撞號，建議 (a) 是否妥當。

## 13. 處理紀錄

### 13.1 第二版（主代理 2026-11-03 的修訂清單，逐條）

（這一節是第二版當時的紀錄；第 2.1 版改過的地方以 §13.2 為準。）

「照改」＝照清單的意思改；「照改＋細節」＝照改，另外補了清單沒寫的細節（理由寫在同一格）。清單裡沒有不同意的項目。

| 清單項 | 怎麼處理 | 改在哪 |
|---|---|---|
| 主代理擇定 Q1 (a) | 照改：G1 卡收進工程細節；寫成交辦「簡易設定不得改」的例外（只動卡片位置與字、不動計算；依據使用者 2026-10-31 第 4 題 (c)、設計 §0.1）；部署指南第 89 行列入要改的文件 | §1.4、§3.7（`result_summary`）、§8、§9 例外第 1 項、T-W3b-14 (h) |
| 主代理擇定 Q2 (a) | 照改（第一版已照建議寫）：維持 schema 1、多記 `model_sha256` | §1.4、§3.9 `save_analysis`、§4.5、§9 例外第 2 項、T-W3b-8 (d) |
| 主代理擇定 Q3 (a) | 照改：延後；交接 README 與設計 §5.1 的 AF6 列寫明範圍變了 | §1.1 對照表末列、§1.2、§1.4、§8 |
| 主代理擇定 Q4 (a′) | 照改：新函式 `holdout_sequence`（建模側 Gold 含共用製程列拿掉的、驗證側 Gold 含指標算不出的、依時間；Gold 排除的不在）；`holdout_skill` 改收序列；模型只評指標有限的批；全期平均只用 `train_ids`；不選 (b) 的理由照審查 B；T-W3b-2 補「交界那批被拿掉」與「指標算不出」兩個案例，變異 M49～M52 | §1.3 第 3、13 點、§3.2、§3.6 步驟 3～4、T-W3b-2、§5.2 |
| 主代理擇定 Q5 | 照改：種子 40、報分布；加現場規模 p=120、p=60（135 批：建 108、驗 27）；json 記拆解（T²、SPE、leverage、是否降維、n/p、`leverage_informative`）與 TEP 隨機切對照組；判定式與門檻跑之前寫死、寫進 json；觸發時回報主代理附原因、不自動提前；沒降維的留出法另問使用者；畫面警語與觸發門檻分成兩個設定（觸發門檻寫死在腳本、不進 config） | §1.1 第 5 點、§1.3 第 11 點、§3.1、§3.12、§10 |
| 主代理擇定 Q6 (c) | 照改：紀錄存在 `MODELS_DIR/batch_validation_logs/`（`batch_analyses` 旁邊，所以不被數成分析；`.json` 會進備份、會被匯入；鎖檔在資料夾旁邊、被備份跳過），依資料版本＋機台＋化驗項目分檔，讀寫一律在檔案鎖裡；每次驗證記時間、指紋、結論、操作人（頁首目前使用者）；記成功才顯示成績；存進模型的次數算到保存那一刻；已知限制（重新匯入從 0 數、還原舊備份、兩人輪流）寫明；第一版的 `bw-val-log` 拿掉 | §1.3 第 17、19 點、§3.4、§3.6 步驟 13、§3.8、§3.9 第 3 步、§3.10、§3.11（`demo_app`）、§4.6、§4.7、§7 第 5、10 步、§10；T-W3b-12、T-W3b-17 (c)；M35、M70、M71 |
| 審查 A 必修 1 | 照改：精靈那一支不先用 `is_lab_model` 擋，直接交給 `check_lab_current`；§6 第 1 條 (e) 改成 `_MODELS`、`_MODEL_META` 一起拿掉 | §3.9 `check_lab_current`、§3.10、§6 第 1 條、M74 |
| 審查 A 必修 2 | 照改：`write_archive` 開頭一律建資料夾（v1、v2 共用）；T-W3b-6 用還不存在的 `tmp_path / 'batch_analyses'`、鎖檔斷言改成 `tmp_path / 'batch_analyses.lock'`；變異「拿掉 mkdir」 | §3.4、T-W3b-6、M59 |
| 審查 A 必修 3 | 照改＋細節：壞 zip、JSON 錯、缺鍵、不是 dict → 跳過；其他 `OSError`（含 `PermissionError`）照 `_read_settled` 的時間表重試約 0.6 秒、仍失敗丟出、翻成「保存未完成：…請再按一次保存」；`read_json` 共用同一個重試；補測試。**細節**：`FileNotFoundError`（掃描到讀取之間檔被刪掉）跳過、不重試——檔案真的不在，等也不會出現，跳過也不會算出重複的版本號；清單的「OSError 重試」本意是不跳過「暫時讀不到」的檔，這一種不是暫時的 | §3.4（`_retry`、`_read_member`、`next_version`、`read_json`）、§3.9（`SAVE_RETRY_TEXT`）、T-W3b-16、T-W3b-17 (b)、M60、M61 |
| 審查 A 必修 4 | 照改：保存前不比第⑦關的勾選框；`_ADVANCED` 拿掉 `bw-sel-features` | §2.5、§3.7 `recipe_differences`、§3.10、§6 第 2 條 |
| 審查 A 必修 5 | 照改：`scores` 是 None 或不可用時 `interleaved` 寫死成清單給的 dict，畫面寫 `INTERLEAVE_NONE`（字改成兩種原因都說得通） | §3.6（`res` 表、`INTERLEAVE_NONE`）、§6 第 1 條 (d)、M63 |
| 審查 A 必修 6 | 照改：`MODEL_ALGORITHMS`（認得的清單）與 `MODEL_ALGORITHM`（新存的）分開，檢查改 `not in MODEL_ALGORITHMS`；§4.7 寫明清單只能往後加 | §1.3 第 10 點、§3.3、§4.2、§4.7、T-W3b-5、M62 |
| 審查 A 必修 7 | 照改：(a) T-W3b-8 用 `archive.load_analysis` 讀被改過的 v2；(b) 擋頂層 labels 和 recipe.labels 不同、id 和 model_id 不同、schema 3（另加 `kind` 不認得、title 不一致）；(c) v1 舊檔列得出來、標舊版，併進 T-W3b-13；(d) T-W3b-6 加「schema 2、同一個 label_key、kind='batch_audit'、version 9」的檔 | T-W3b-6、T-W3b-8、T-W3b-13、M19、M68、M69 |
| 審查 B 必修 1 | 照改：`x_out` 只算有效的檢查（`process_flags`；SPE 是不是零沿用 `limit_is_zero`）；被排除的檢查在工程細節寫「這項檢查目前無效，不算進批數」；`FLAG_WARN` 加清單那句；`valid_flagged` 另記原始的三項；補測試抓「算進無效 leverage」「算進 G1」「算進預測值超出範圍」（另加「算進控制限是 0 的 SPE」） | §1.3 第 12 點、§3.6（`process_flags`、`FLAG_WARN`、`CHECK_INVALID`、`valid_flagged`）、§2.7 註明、T-W3b-15、M53～M56 |
| 審查 B 必修 2 | 照改：卡 2 與 `G2_TEXT` 一律寫「可判斷 a／n 批」；a＝0 或少於 5（暫定，`batch_g2_min_judged`）寫「資料不足」、不用綠燈；補「所有批都被拿掉時卡 2 不是綠燈」的測試 | §1.3 第 15 點、§3.1、§3.6（`g2_status`、`G2_TEXT`）、§3.7 卡 2、T-W3b-14 (c)(d)、T-W3b-11、M57、M58 |
| 審查 B 必修 3、4、5 | 即 Q5、Q4 (a′)、Q6 (c)，見上 | — |
| 審查 B 必修 6 | 照改：`line_like_batches` 種子 0～9、`fit_batch_model(time_block)` 接 `holdout_skill`，斷言結論 ∈ {none, below_last} 而且不顯示預測值 | T-W3b-18（新） |
| 審查 B 必修 7 | 照改：leverage 超限才用 `g3_ad_top`；SPE 超限而且沒降維用 `rbc_top`；其他寫「—（多個指標一起偏，看下表）」 | §1.3 第 25 點、§3.7 `push_param`、T-W3b-19（新）、M64 |
| 審查 A 建議 1（去重的鍵） | 照改：鍵加保存人；「查有沒有存過」與「記下存好了」放進同一個檔案鎖（審查 A 也指出兩步不是原子的） | §1.3 第 16 點、§3.9 第 4～5 步、T-W3b-13、M73 |
| 審查 A 建議 2（來源寫死） | 照改：`line`、`product`、`part`、`by` 從 `snap` 的固定鍵取；`(title or "").strip()` | §3.9 第 2 步 |
| 審查 A 建議 3（`verdict_title`） | 照改：簽名改成一個參數（`seen`，第⑧關的結論與「第一次看到的結論」同一種形狀）、門檻讀 `seen["min_r2"]`；`seen_of` 多記 `min_r2` | §3.6、M66 |
| 審查 A 建議 4（`read_model` 死碼） | 照改：拿掉，留給 AF7 | §1.2、§1.3 第 6 點、§3.4 |
| 審查 A 建議 5（`read_report` 依 kind） | 照改 | §3.9、§4.5、T-W3b-8 (b)、M68 |
| 審查 A 建議 6（寫檔前確認讀得回來） | 照改：`save_model` 對 JSON 來回後的報告跑 `check_model_report`，不過就不寫 | §3.4、T-W3b-8 (e)、M67 |
| 審查 A 建議 7（`alpha`） | 照改：`model_info.alpha`＝`m.config.cp_alpha`，配方與畫面都用它 | §3.6、T-W3b-13 |
| 審查 A 建議 8（`:231` 切片） | 照改 | §1.3 第 4 點、§6 第 7 條 |
| 審查 A 建議 9（4 處重複） | 照改：四處各留一邊 | §5.0、§6 第 1、4 條、T-W3b-2、T-W3b-5 |
| 審查 A 建議 10（擠掉測試、`(token, res)`） | 照改：§6 第 8 條涵蓋 `_bw_validate`、`_bw_result_view`、`_bw_model_name`；`validate_lab_model` 回 `(token, res)` | §3.6、§3.7、§6 第 8 條 |
| 審查 A 建議 11（兩句錯誤訊息的測試） | 照改：`SAVE_BUSY_TEXT`、`VAL_LOG_STALE_TEXT`（另加 `SAVE_RETRY_TEXT`、紀錄寫不進去）；`VAL_LOG_STALE_TEXT` 的意思隨 Q6 (c) 改成「伺服器上找不到這次驗證的紀錄」 | T-W3b-17（新）、T-W3b-12 |
| 審查 A 建議 12（§4.7 鎖檔與檔名） | 照改（驗證紀錄的鎖與檔名也列） | §4.4、§4.7 |
| 審查 A 建議 13（文件與註解） | 照改：部署指南第 89 行；`batch_wizard.py:2134-2135` 的註解改「留給清理批」 | §1.3 第 5 點、§3.8、§8 |
| 審查 A 建議 14（§9 例外補保存可能要等） | 照改 | §4.5、§9 例外第 3 項 |
| 審查 A 建議 15（備份還原的影響） | 照改：寫進 §4.4、§10，部署指南的保存段補一句 | §4.4、§8、§10 |
| 審查 A 建議 16（P2-B1 門檻寫死在腳本） | 照改 | §1.3 第 11 點、§3.12 |
| 審查 A 建議 17（小事） | 照改：`valid_flagged.warn_frac`；`check_model_report` 比 `title`／`created_at`；§1.3 第 6 點補 `check_model_report`；暫存檔名寫死一種（照現有 `path.with_suffix(f'.{uuid}.tmp')`，結尾一律 `.tmp`）；POSIX 的 `os.rename` 會覆蓋、先查再換名只在鎖裡做；打開歷史分析時讀並核對全部 v2 報告的時間交付前量 | §1.3 第 6 點、§3.4、§3.6、§7 第 11 步、§9 |
| 審查 B 建議（「不如」改「沒有明顯贏過」） | 照改（`PRED_TEXT` 的 below_last 同步） | §1.3 第 22 點、§3.6、T-W3b-14 (j) |
| 審查 B 建議（預測值不顯示時的寬度對照） | 照改：`band_coverage` 多回 `mean_width`、`width_over_sd`；畫面寫寬度的倍數，預測值不顯示時加「蓋得住不代表預測準」；同一條建議的後半（「27 批時差 1 批就是 4 個百分點」）也寫進 `COVER_TEXT` | §3.2、§3.6、T-W3b-3、T-W3b-14 (j) |
| 審查 B 建議（卡 3 ≤ 2 成用橘色） | 照改：新 CSS `.pg-channel.warning`（用既有 `--amber`） | §1.3 第 23 點、§3.7、§3.11、T-W3b-14 (e)、M72 |
| 審查 B 建議（偏離排行加「指標之間的關係變了」） | 照改：`DEV_NOTE` | §3.7、T-W3b-19 |
| 審查 B 建議（`R2_HELP` 補全期平均的 R² 通常是負的） | 照改 | §3.6、T-W3b-14 (j) |
| 審查 B 建議（人工排除寫比例、揭露最後一個建模區間之後沒用的例行化驗） | 照改：第⑧關與歷史分析多寫比例與 `UNUSED_AFTER_TEXT`（新函式 `unused_after_modeling`）；第⑥關那句字不變（既有測試鎖住） | §1.3 第 26 點、§3.6、T-W3b-14 (j) |
| 審查 B 建議（驗證批 10～19 批「只能當參考」） | 照改：`batch_valid_few=20`、`skill_verdict` 多回 `few` | §1.3 第 24 點、§3.1、§3.2、§3.6、T-W3b-1 (k) |
| 審查 B 建議（`recommend_rmse_frac` 與 `batch_skill_margin` 只留一個） | 照改：寫成「待 AF5b 定稿後對齊」，並寫好兩種情況各怎麼做 | §1.3 第 27 點、§3.1、§10 |
| 審查 B 建議（0.5 邊界的印法） | 照改：R² 無條件捨去到小數 2 位 | §3.6 `verdict_title`、T-W3b-14 (i)、M65 |
| 審查 B 建議（§2.7 註明「超出建模範圍」的算法） | 照改 | §2.7 |
| 審查 B 建議（選做：工程細節列「把 Gold 排除的批也算進來時的結論」） | 不做（照清單） | — |
| 其他：依據 commit | 照做：維持 `bd3834c` | 檔頭、§0 |
| 其他：AF5b 介面 | 照改：`adopted`、`groups`、`recommend`、`bw-sel-group` 寫成「以 AF5b commit 後的程式為準，動工前照使用規則 2 核對」 | §0 相依列、§2.5、§3.0 |
| 其他：specs README | 照改：W3b 那一列改成「第二版，依 2 位審查修訂，待複核」 | `specs/README.md` |

撰寫者自查時另外改的（清單沒列，Rule 12 照實寫）：
- `G2_TEXT` 與卡 2 不寫「沒判斷的批製程指標超出建模範圍」，改寫「離建模資料太遠」：殘差監控的域閘照 `residual.py` 現有的規則（SPE 控制限是 0 時也照算），和卡 3「只算有效的檢查」的定義不同，照第一稿寫兩張卡會互相矛盾。
- 卡 3 在有檢查無效時仍用白話寫「…這項檢查無效，不算進批數」、不給綠燈（`CARD_G3_X_PARTIAL`、`CARD_G3_INVALID`；M75）：清單只要求在工程細節寫，但設計 §2.9 第 6 點要卡片的 X 那一半寫「這項檢查無效」、不顯示「未觸發」；只放工程細節的話，leverage 無效、其他都沒超限時卡 3 會是綠色「都在範圍內」。第一版的矛盾（照算無效的 leverage 又寫它無效）已由必修 1 拿掉，所以留在卡上不再矛盾。
- `SAVE_BUSY_TEXT`、`SAVE_RETRY_TEXT` 不加句號：`_batch_finish` 兩支都會接「。」，簡易設定那支不用改程式也不會出現「。。」。
- 第⑥關的「驗證期人工排除…」字不變（`test_batch_wizard_lab.py:1059`、`:1077` 鎖住），比例只加在第⑧關。
- 新提出 Q7：P2 設計的批次報告 `schema_version=2` 計畫和本檔撞號（§1.4）。
- 行號更正（審查 A 的程式事實核對）：`storage.py:274-277` → `:275-277`、`mspc.py:67-70` → `:68-70`。
- §0 的改動檔案多 `frontend/assets/workbench.css`、`frontend/demo_app.py`；不改清單加 `applicability.py`；§2.6 補 `limit_is_zero`、`wb.channel_status`、`wb.CURRENT_USER`、`_read_settled`、`file_lock` 的逾時與執行緒行為、storage 的查證；新增 §2.8（審查 B 的模擬數字）。
- `deploy_guide.md` 第 392 行的保存段補一句（v2 檔與驗證紀錄、備份還原），因為 Q6 (c) 多了一個資料夾。
- 第一版提過、第二版不做的名字（`bw-val-log`、`record_validation`、`store.read_model`、`LEV_INVALID`、`CARD_G2`）寫進 §3.13，免得照第一版的人加回去。

### 13.2 第 2.1 版處理紀錄（主代理 2026-11-04 的清單，兩位複核都判「小改後定稿」；逐條）

「照改」＝照清單的意思改；「照改＋細節」＝照改，另外補了清單沒寫的細節（理由寫在同一格）。清單裡沒有不同意的項目。

| 清單項 | 怎麼處理 | 改在哪 |
|---|---|---|
| 審查 A 1（壞掉的驗證紀錄檔要有測試） | 照改：新測試 T-W3b-20，寫入亂碼、`key` 不符、`schema_version` 2 各一次；斷言 `_bw_validate` 回紅字、檔案位元組不變、`save_lab_model` 也擋下（另斷言 `_SCORES` 沒多一筆、沒有新的 .zip）；變異 M76～M78。§3.4 寫明「壞檔」的定義與「一個位元組都不動」 | §3.4、§4.6、T-W3b-20、§5.2 |
| 審查 A 2（Q7 給 P2 的路） | 照改：Q7 定為 (a)，寫成「P2-B1／B3 的新批次報告用 `schema_version=2`＋自己的 `kind`（例如 `batch_report`），或另取版本號；不得用沒有 `kind` 的 2，也不要只多加鍵（P2 相容表要求舊程式讀到新批次報告要停下明講）」；第二版的「多加鍵（像 Q2 (a)）」拿掉；同一句寫進 `design_final.md:787` 那一列 | 檔頭、§0、§1.4 Q7 列、§8、§10；`docs/handoff/designs/p2/design_final.md:787` |
| 審查 A 3（紀錄檔壞了時的畫面） | 照改：`ValueError`（壞檔）照原樣顯示 store 那句、不接「請再按一次」；`LockBusy` 與其他 `OSError` 才用 `VAL_LOG_FAIL_TEXT` | §3.6 步驟 13 與 `validate_lab_model` 的說明、§4.6、T-W3b-20、M78 |
| 審查 A 小事：`SAVE_RETRY_TEXT` | 照改：寫「檔案」、附檔名（`Path(e.filename).name`，沒有檔名時寫錯誤種類） | §3.9 常數與 `save_lab_model` 第 8 步、T-W3b-17 (b) |
| 審查 A 小事：鎖忙的訊息 | 照改：`SAVE_BUSY_TEXT` 改「另一個人正在保存或驗證，請稍後再按一次保存」；驗證時鎖忙，`VAL_LOG_FAIL_TEXT` 的 {e} 也寫「另一個人正在保存或驗證」 | §3.6 步驟 13、§3.9、§4.5、§9 例外第 3 項 |
| 審查 A 小事：`report_view` 看 `kind` | 照改：`schema_version == 2` 而且 `kind == KIND_MODEL` 才畫成模型；其他 kind 丟和 `read_report` 同一句；沒有 `kind` 時寫「沒有標種類」（不印「（None）」） | §3.9（`read_report`、`report_view`） |
| 審查 A 小事：`_retry` | 照改：只重試 `PermissionError`，其他 `OSError` 直接丟出、呼叫端不跳過；`next_version` 跳過 `FileNotFoundError` 照第二版（審查 A 複核已同意：鎖裡的寫入不會讓檔「暫時不見」）；T-W3b-16 補「其他 `OSError` 第一次就丟、不等」的案例、變異 M84 | §3.4、T-W3b-16、§5.2 |
| 審查 A 小事：`append_validation` 的暫存檔 | 照改：寫明在 finally 刪掉 | §3.4 |
| 審查 A 小事：M69 | 照改：T-W3b-8 (b) 補頂層 `created_at` 和 `labels.created_at` 不一致的案例；M69 寫成兩個各拿掉一次 | T-W3b-8、§5.2 |
| 審查 A 小事：另記「算到這次驗證為止的 K」 | 照改：配方 `validation` 段加 `n_changes_at_validation`（`validation_history` 回 `n_changes_at_current`）；歷史分析兩個不同時寫 `CHANGES_AT_VALIDATION`；變異 M85 | §1.3 第 19 點、§3.3、§3.6、§4.1、§4.6、T-W3b-12、T-W3b-14 (j) |
| 審查 A 小事：示範資料的次數會累加 | 照改：工程細節加 `LOG_SCOPE_DEMO`（資料集不是自家資料時才寫） | §1.3 第 19 點、§3.6、§4.6、T-W3b-12 |
| 審查 A 小事：既有測試在 `tmp_path` 外產生鎖檔 | 寫明無害、不改：列出 `tests/test_batch_onboarding.py:47-48`、`:174`、`:184`，鎖檔落在 pytest 的暫存根目錄（`pyproject.toml` 沒有改 `basetemp`）；新測試一律用子資料夾 | §5.0 |
| 審查 B 1（卡 2 的「其餘的批」） | 照改＋細節：n−a 拆成 `G2_REST_OFF`（`n_off_domain` 批「製程指標和建模資料差太多，殘差不可信」）與 `G2_REST_WHITEN`（其餘「因為前後相關的修正要用到前一批，沒有判斷」），各自大於 0 才寫，不再借用 leverage 的白話名；T-W3b-14 (d) 補 6／6（不能出現「其餘」）與 26／27、0 批離範圍（不能說有批離範圍）兩個案例；變異 M79、M80。**細節**：清單講 few_judged／healthy 兩句，`alarm` 那句有同一個問題，一起改 | §1.1、§1.3 第 15 點、§2.8、§3.6（`G2_TEXT`、`g2_status`）、T-W3b-14 (d)、§5.2、§9 |
| 審查 B 2（主成分全保留、SPE 控制限是 0） | 照改：清單的兩種寫法擇「卡上乾脆不寫」（理由：卡上少一句、少一種顏色規則，畫面最不會讀錯；工程細節照舊寫 `CHECK_WHY`，字改成「已含在 T² 那一項」）；也不因此變灰；leverage 無效的寫法不變。`CARD_G3_INVALID`、`CHECK_PLAIN` 換成只給 leverage 的 `CARD_G3_LEV_INVALID`；T-W3b-14 (f) 補 SPE 那一種、變異 M81 | §1.1、§1.3 第 12、23 點、§3.6 `CHECK_WHY`、§3.7、§3.13、T-W3b-14 (f)、§9 |
| 審查 B 3（`p2b1_covers` 看主因） | 照改＋細節：`"yes"` 要 `main == "spe"` 而且降維；另寫 `no_unreduced`、`no_t2`、`check_leverage` 三種的字（清單只說加條件，其他主因要有字可寫） | §3.12 第 4 點 |
| 審查 B 其他：S2 那一句與預期判定表 | 照改：§3.12 第 4 點加審查 B 重跑的預期表（S1 修不到、S2 只有附記、S3 修得到、S4 修不到、`triggered`＝True）與「S2 只有 0.011 是因為原始 leverage 0.994 被當成無效；數字低不代表檢查有效」；§2.8 加一列 | §2.8、§3.12、§10 |
| 審查 B 其他：§1.3 第 3 點的揭露 | 照改：可用批以外的例行批（製程資料不完整、停機中）的下一批，基準會變成兩批前；只揭露，不改算法 | §1.3 第 3 點 |
| 審查 B 其他：「試過 d 組不同設定」 | 照改：`n_settings`（不同指紋的個數）存進模型、寫進 `CHANGES_TEXT`；變異 M86 | §1.1、§1.3 第 19 點、§3.3、§3.6、§4.1、§4.6、T-W3b-12 |
| 審查 B 其他：少於 5 批而有偏移跡象 → 橘色 | 照改；變異 M87 | §1.1、§1.3 第 15 點、§3.6 `g2_status`、T-W3b-14 (d) |
| 審查 B 其他：T-W3b-18 | 照改：加前提 `fs.interleaved_cv(X, y)['model']['r2'] > 0.3`（和既有 AF5a 測試同一個量法、在全部 300 批上算，夾具文件記的 10 個種子 0.38～0.81 也是這樣量的）；時間改成約 1 秒（交錯切的前提另算） | T-W3b-18、§10 第 4 點 |
| 審查 B 其他：T-W3b-19 (A) | 照改：只有 T² 超限的那一批也帶 `rbc_top`；變異 M82 | T-W3b-19、§5.2 |
| 審查 B 其他：`COVER_WIDTH` 的分母 | 照改：`band_coverage` 加 `y_ref`（建模用的批的化驗值）；字改成「建模用的批化驗值標準差的 … 倍」；T-W3b-3 改期望值、變異 M83 | §3.2、§3.6、T-W3b-3、§5.2 |
| 審查 B 其他：降維的模型補一句 | 照改：工程細節加 `REDUCED_SPE_TECH`（SPE 只在保留下來的方向上算，引 P2 `draft_B.md` §1.2 第 2 點，撰寫者已核對原文） | §3.6、T-W3b-14 (j) |
| README 那一列 | 照改：「第 2.1 版，定稿候選」（主代理逐條核對後改成「第 2.1 版定稿」，檔頭同） | `specs/README.md` |

撰寫者自查時另外改的（清單沒列，Rule 12 照實寫）：
- `band_coverage` 新參數 `y_ref` 是空的或含非有限值時丟 `ValueError`（新輸入的檢查；T-W3b-3 補一個案例）。
- `_retry` 的說明不寫「同名資料夾」那個例子：在 Windows 上開一個資料夾當檔案讀，丟的也是 `PermissionError`，照樣會重試，寫那個例子會說錯。
- `report_view` 遇到 schema 2 而 kind 不認得時丟和 `read_report` 同一句，不畫成舊報告。
- 檔頭、§0、§1.4 標題、§10（沒有待擇定）、§11（工作量加約 0.1）、§12（給實作驗證者看第 2.1 版改的地方；不再派完整複核）、§3.13（`CARD_G3_INVALID`、`CHECK_PLAIN` 不要出現）跟著改；§13.1 加一句「以 §13.2 為準」。
- §3.12 第 4 點的子清單與預期表前後各加一個空行（否則 Markdown 會把它們和上一段黏在一起）。
