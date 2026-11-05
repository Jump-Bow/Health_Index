# W3c 用已存模型驗證其他資料：審查頁（畫面叫「驗證」）（AF7 施工圖）：實作規格（2.1 版）

> **依據 commit：`dfba520`（P2-B1）**（§0）。**狀態：第 2.1 版定稿（2026-11-05；兩位審查第 3 輪都判「可以定稿」；主代理放進 repo 時另補 2 處，見下一句）**。主代理另補：T-W3c-20 加 `len(res["first_skipped"]) == 2`（審查 B 第 3 輪建議，守 `run_audit` 第 7 步接上 `segments_of`）；§10 已知限制加 `_compatibility` 的「None」那一條（審查 B 第 3 輪：實際只有示範資料的模型對上取樣間隔剛好相同的自家資料才走得到）。以下是 2.1 版的狀態說明（照留）：**2.1 版（撰寫者 2026-11-05）**：第二版經同兩位審查第 2 輪（只看差異），都判「還要修」、必修各 2 條；本版照主代理 2026-11-05 的擇定小改（第 2 輪的必修與建議修全部採用；「可以不修」裡兩件便宜的也做、其他寫進 §10），逐條見 `W3c_v2_1_changes.md`，除了那些地方和第二版逐字相同；沒有新的試算，引用兩位第 2 輪的實測（`…\af7spec\rA\v2_*`、`…\af7spec\rB\v2_*`）。第二版的狀態：第一版經 2 位獨立審查（A：存檔、相容、架構、測試；B：統計、驗證誠實度、畫面），都判「修訂後定稿」；第二版照主代理 2026-11-05 的擇定 1～9 修訂（A 必修 1～10、B 必修 1～8、兩位的建議修全部採用，兩位判「可以不修」的寫進 §10）。每一條怎麼處理、改在哪一節，見 `W3c_v2_changes.md`。第一版 `W3c.md` 照原樣留著。
>
> 撰寫者做了什麼、沒做什麼（Rule 12）：
> - **只寫在暫存夾**（本檔、`W3c_v2_changes.md`、`progress.md`、`sims\s8_v2_checks.*`）；沒有改 repo 的任何檔、沒有 commit、沒有開伺服器；第一版與兩位審查的檔都沒動。
> - 試算腳本：第一版的 `s1`～`s7` 與第二版的 `s8_v2_checks.py`（`C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\cd1f6bee-613c-41b7-972a-cb69a4e9d69d\scratchpad\af7spec\sims\`）。另引用兩位審查的實測（`…\af7spec\rA\`、`…\af7spec\rB\`；§2.7 逐項標出處）。腳本只 import repo 的程式（不 import `tests/`），`HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR` 設成暫存夾的絕對路徑並 assert，`PYTHONDONTWRITEBYTECODE=1`、沒用 `python -I`。數字都是**開發機上、合成或示範資料的**，真實資料 NOT VERIFIED；測試不得 import 這些腳本。
> - `data/workspace/catalog.sqlite3` 的 sha256 一直是 `db4e8043…7967`；`data/models` 不存在；沒碰 `%TEMP%\health_index_demo_models`、`C:\Users\Asus\.health_index\`。
> - 照做就好，不必自己重新決定做法；照做不下去：**停下**，在 `docs/handoff/progress_log.md` 記原因並問使用者。

> **用語**：畫面上的頁名、按鈕與這一頁的字叫「驗證」（例如「用已存模型驗證其他資料」）；本檔叫「審查頁」，程式識別字用 `audit`／`ba-`。主畫面 Y 一律寫「化驗值」；**T²、SPE、leverage、PLS、GPR、golden、Ŷ、G1、G2、G3、GSI、CV+、CP-band、誠實最壞覆蓋、≥80%、`batch-avm-v1`／`batch-avm-v2`、P2-B1** 只能出現在摺起來的「工程細節」裡（W3b 用語規則的聯集；第二版加計算方法的代碼與內部批號，主代理擇定 3）。

**交辦要求 → 本檔章節**：照現在的程式重核設計 §2.9＝§1.2；範圍精簡與留給誰＝§1.3；審查報告存檔（`schema_version=2`＋`kind="batch_audit"`、只有 `report.json`、`model_id`、鎖與讀得回來、清單與讀檔依 `kind` 分支、舊程式停下明講、不改 W3b §4.7）＝§3.1、§3.6、§4；同一套判斷函式＝§3.3、§3.5、§9；「這段資料上的預測成績」不受建模時結論影響＝§3.5 第 7 步；「建模時用過」的比對＝§3.2、§3.5 第 4 步；跨線（橫幅、三格標籤、參數對應表、單位）＝§3.2、§3.5；用語＝本段與 §3.5 常數；測試、變異、行為驗證＝§5、§6、§7；待主代理擇定＝§1.5；工作量＝§11。

---

## 0. 依據

| 項目 | 內容 |
|---|---|
| 依據 commit | **`dfba520`**（`fix(批次判斷): 兩項距離檢查的界限一律改用留出法…（P2-B1）`，分支 `fix/p0-2026-10`；撰寫時工作樹乾淨）。下文「檔案:行」都是這個 commit 的；一律以函式名定位，行號只幫忙找。 |
| 設計 | `docs/handoff/designs/analyst_flow/design_v1.md` 第四版：**§2.9 整節**、§0.1 第 2 題（使用者的「驗證」：`docs/handoff/decisions_log.md:493`、`:497`、`:507`）、§0.1 第 4 題（G1 只在工程細節）、§0.2（試點只試品質建模；畫面寫「化驗值」）、§2.7、§2.8、§3.1 R-18 列、§3.2 D3、§4.1、§4.2 的 2.9 各列、§5.1 AF7 列。 |
| 施工圖 | `docs/handoff/specs/W3b.md` 第 2.1 版（§1.2、§1.3 第 12、15、25 點、§4.4、§4.5、§4.7）；`docs/handoff/specs/P2-B1.md` 第 2.2 版（§3.5、§3.6、**§4.5**、§1.5 Q4；**本檔 §1.4 第 10 點與 P2-B1 §4.5 第 3 點不同**）；`docs/handoff/specs/W3a.md` §4.9、§4.10。 |
| 交接 | `docs/handoff/README.md` §2.2a 第 10 列 AF7、「AF6 留給後面的批」（`:239-258`）、「P2-B1 留給後面的批」（`:260-279`）。 |
| 使用者裁決與主代理擇定 | 2026-10-31：試點只試品質建模；「驗證」＝建完模型後在另一個頁面用沒訓練到的資料驗證；畫面寫「化驗值」；第 4 題 (c)。需求檔 `requirements_v1.md:98`（第 5 題：允許拿 A 線的模型比 B 線）。W3b Q3 (a)。**主代理 2026-11-05（第二版）擇定 1～9**（`W3c_v2_changes.md` 開頭）；Q1～Q6 照第一版的建議（兩位審查都同意；Q3、Q5 依審查改了寫法）。 |
| 相依 | AF6（`e620dc9`）、P2-B1（`dfba520`）、AF2（`apply_recipe`、`lab_batches(keep=KEEPABLE)`）、AF3（`frontend/batch_overview.py`）、D1（化驗表）。 |
| 預估改動檔案 | 程式：新 `src/health_index/batch_avm/audit.py`、新 `frontend/batch_audit.py`；`src/health_index/batch_avm/store.py`、`frontend/batch_analysis.py`、`frontend/batch_onboarding.py`、`frontend/batch_wizard.py`（小改，§3.3）、`frontend/batch_overview.py`（三個小參數）、`frontend/demo_app.py`、`frontend/workbench.py`、`frontend/assets/workbench.css`（1 條）。測試：新 `tests/test_batch_audit.py`；`tests/test_batch_wizard_lab.py` 的 `_predictable_version` 加幾個可選參數（預設逐位不變，§5.0、§6 第 7 條）；既有 4 個檔改期望值（§6 第 1～6 條）。**不改**：`detectors/`、`health.py`、`interface.py`、`src/health_index/y_history.py`、`preprocess/`、`deploy/`；`batch_avm/` 的 `lab_batches.py`、`lab_source.py`、`recipe.py`、`mapping.py`、`applicability.py`、`residual.py`、`feature_select.py`、`selection.py`。 |

## 1. 目標與不做的事

### 1.1 白話摘要（這批做完，分析師看到什麼）

1. 「歷史分析」多一張工具卡「**用已存模型驗證其他資料**」，按了到新頁（網址 `?page=batchaudit`）。
2. **① 選模型**：清單列出保存過的品質模型（名稱、模型 v{n}、線別／產品別／料號別／化驗項目、建模時的結論、「計算方法第 1 版（較早）」或「計算方法第 2 版」、保存日期；新的在前、預設選最新的）。選了之後寫：建模用與驗證用各幾批、建模期間、保存人；**這個模型需要**什麼資料；看過驗證成績後改設定的兩個次數與試過幾組設定（照實寫、說明不是「改了幾次才得到」）；較早計算方法的模型另加一段白話說明（代碼只在工程細節）。
3. **② 選資料**：資料來源、機台、化驗項目（預設和模型同名），按「載入這份資料」；三格「這份資料的線別、產品別、料號別」——同一台機台帶模型的值；**別台機台時線別自動換成這份資料的機台名稱**（先選模型、再載入也一樣；使用者改過的不蓋）。**機台和模型不同時，頁首出現橘色固定橫幅**：「這個模型是用『{模型線別}』建的，現在拿來看『{這份資料的線別}』的資料。…」；三格任一和模型不同另加一句提醒。
4. **③ 參數對應與核對**：一張表，模型的每個參數對到這份資料的哪一欄（同名自動帶入；別條線點位名稱不同時用下拉手選），兩邊的單位；另四行：取樣間隔、取值方式、化驗項目、化驗值的單位。參數或化驗值的單位、取樣間隔、取值方式不同就**不能驗證**（不換算）；單位比對前先統一全形半形與空白（`℃` 等於 `°C`、`t/h ` 等於 `t/h`），大小寫不同就算不同（`mS` 與 `MS` 是不同的單位）；有一邊沒記寫「請自行確認」、不擋。換了模型，對應表重畫。
5. **④ 選時段**：同一個總覽圖，框「要驗證的時段」與「排除區間」，不框＝整份；時間一律照模型的時區寫；同一台機台時，圖上用底色畫出模型的建模期間與驗證期間（近似，§3.2 `model_periods`）。圖下一句寫這份資料的例行化驗與未使用的批數——**和 ⑤ 的同一組數一致**（四項加起來＝例行）；完整度與建模時用過幾批按 ⑤ 才算。滑過化驗點的字照這一頁的說法（照算的批不寫「未使用」、時段不叫「建模區間」）。
6. **⑤ 驗證這段資料**：系統照模型保存的配方重算這段資料（**和建模時同一段程式**），寫：
   - 頁首兩行：「建模時的驗證（後 2 成，N 批）：{結論}」「這次的資料（M 批）：{結論}」；
   - 批數：例行幾筆、拿來驗證幾批（含停機或開機穩定期、跨產品的照算並標示；**沒有運轉狀態欄或產品欄時寫「—」**，不寫 0）、**建模時用過幾批（不算進驗證）**、指標算不出來、停機中、資料不完整、不在時段裡、加測未使用；拿來驗證的少於 10 批、能評預測成績的批少，各寫各的；全是建模用過的批、或全是建模時的驗證批，各自明講；
   - **這段資料上的預測成績**（模型、前一批化驗值、建模用的批的平均三列；結論規則和第⑧關同一個函式；**不受建模時的結論影響**；每一段（框的時段合併後、再被排除區間切開的每一段）的第一批只當下一批的「前一批化驗值」、不評）；可信範圍實際蓋住幾成，接「範圍平均多寬」與「預測值收起時範圍通常很寬，蓋得住不代表準」；
   - 三張摘要卡（和第⑨關同一套函式；卡 1 大字前加「建模時：」；卡 2 建模時沒做關係檢查時寫建模時的原因）、化驗值走勢圖、點一批看細節；**逐批預測值照建模時的結論收起**（建模時驗證批太少時寫「建模時的驗證批只有 n 批，還沒證明能預測，所以預測值收起；這段資料的成績見上表」），只放工程細節並標「建模時沒有證明能預測，只供驗證」；「化驗值本身有沒有偏」只在工程細節、標「未校準，可能常誤報」。
7. **⑥ 保存這次驗證**：填保存人，按「保存這次驗證」→ 存一份驗證紀錄（`kind="batch_audit"`，只有 `report.json`，以 `model_id` 引用模型）。按「驗證」之後又改了模型、資料、時段、對應或標籤時擋下、請重新驗證。「歷史分析」清單列成「驗證｜…」，打開看得到存下來的結果與提醒。
8. **數字的寫法**（第⑦⑧⑨關與審查頁共用 `_vs`、`_pct_fine`；第⑦關的成績表 `frontend/batch_wizard.py:2307-2308` 也用 `_vs`）：「小」那一邊無條件捨去（`小 10%` 一定是真的贏 10%）、差 0.5% 以上至少寫 1%；249／250 寫「99.6%」不寫「100%」。「小」那一邊改成無條件捨去後，約一半的值會比原本少印 1（例如模型÷基準 0.764：原本「小 24%」、現在「小 23%」；A 第 2 輪掃 99,500 點有 49,450 點變），這是有意的改變，第⑦關的成績表也一樣；既有測試唯一的字面斷言（`tests/test_batch_wizard_lab.py:1900` 的「小 50%」「大 25%」）剛好是整數，不受影響。
9. **既有畫面字指這一頁時改寫「驗證」**：第⑧關的說明與「預測值要不要顯示」那一句、歷史分析的舊檔標示（§3.3 第 8 點、§3.6）。

交接 README §2.2a 寫給 AF7 的每一項 → 本檔：

| 交接的項目 | 本檔 |
|---|---|
| （AF6）`store.list_models`、`store.read_model` | §3.1 |
| （AF6）審查頁用同一套判斷：`skill_verdict`、`holdout_sequence`、`holdout_skill`、`band_coverage`、`deviation_rank`、`process_flags` | §3.5 第 5～10 步、§9 |
| （AF6）模型裡兩個「看過驗證成績後改設定」次數與試過幾組設定，照實寫 | §3.5 `CHANGES_SAVED` |
| （AF6）保存成功後可改成留在第⑨關 | **先不做**（Q4 第 4 項） |
| （AF6，延後）「用這個模型的設定建新版本」 | 不在 AF7（W3b Q3 (a)） |
| （P2-B1）「需確認」與卡 2、卡 3 讀 `domain()`、`process_flags`、`lev_over` | §3.5 第 6 步 |
| （P2-B1）不直接顯示 `rbc_top`，一律經 `push_param` | §3.3 第 6 點 |
| （P2-B1）打開舊模型時頁首加一句 | §3.5 `OLD_ALG_NOTE`（**白話，不寫代碼；與 P2-B1 §4.5 第 3 點不同**，§1.4 第 10 點） |
| （P2-B1）清單標算法版本；「（v1）」容易和算法版本混 | §3.3 第 7 點、§3.6、§3.7 |
| （P2-B1）`_vs` 的「小 0%」、99.6% 顯示成「100%」 | §3.3 第 1、2 點 |
| （P2-B1）連續監控的「1 段（0%）」（`frontend/workbench.py:1731`） | **先不做**（連續監控改善，C 組或 UI-G5） |
| （P2-B1 §4.5 第 2 點）載入後算法要和配方一致 | §3.1 `read_model` |

### 1.2 照現在的程式重核設計 §2.9（逐點）

| §2.9 | 原文摘要 | 判定 | 理由（`dfba520`；試算見 §2.7） |
|---|---|---|---|
| 白話 | 選模型、選資料（別段或別條線）；看製程指標有沒有偏、化驗值本身（只放工程細節）、這段資料上準不準、能預測時加預測值與關係檢查；跨線時頁首一直寫著 | **照做** | 零件都有（§2.2）；新的只有參數對應與單位、「建模時用過」的比對、這段資料的「前一批」序列（§3.2）。 |
| 畫面 1 | 清單列名稱、四個標籤、版本、建立時間、預測力結論、建模範圍；「用設定建新版本」；「這個模型需要…」 | **照做，加一項、去一項** | 加計算方法第幾版（白話；P2-B1 §4.5 第 1 點）；「用設定建新版本」不做（W3b Q3 (a)）。清單只讀 `report.json`、不 unpickle。 |
| 畫面 2 | 選資料；三格標籤預設帶模型的值 | **照做，線別預設要改（Q5 (b)）** | 別台機台時線別帶這份資料的機台名稱，否則橫幅自相矛盾；**先選模型、再載入資料也要生效**（第二版：由一個 callback 同時聽模型與載入，§3.5）。 |
| 畫面 3 | 跨線：機台代號比；橘色固定橫幅原文；三格不同另加提醒；存進報告 | **照做** | 配方 `data.machine` 對 `LabSource.machine`；橫幅只由一個 callback 寫（第二版）。 |
| 畫面 4 | 參數對應：同名自動帶入；不同名依描述建議、可改、可存；比照連續監控；單位、取樣間隔、取值方式不同擋下；沒記取值方式寫明、不擋 | **同名帶入、手改、擋下照做；描述建議與存對應先不做（Q2 (b)）；第二版加化驗值單位、單位字串先正規化** | 擋下的條件與字以 `apply_recipe` 的 `_compatibility` 為準（取樣間隔、取值方式、缺參數）；**單位**由審查頁先做（`audit.mapped_source`：只統一全形半形〔NFKC〕與空白，其他照原樣比、大小寫不同算不同；相同的話把模型的寫法帶進去，`_compatibility` 照樣是最後一道），因為 `_compatibility` 逐字比、也不比化驗值單位（主代理擇定 4、5）。自家資料欄名＝PI 點位名（`report.md:857`），跨線一定要手選。 |
| 畫面 5 | 選時段：用第②關同一個總覽元件框選與排除 | **照做** | `batch_overview.overview_figure`＋審查頁自己的起訖格與加入鈕；時間照模型的時區解讀與顯示（第二版）。 |
| 畫面 6 | 沿用第⑨關卡片與下鑽；偏離排行；leverage 無效寫無效；批數摘要；少於 10 批「只能當參考」 | **照做；「開機穩定期」照現有資料能做到的寫；卡 1、卡 2 加審查頁的字（第二版）** | 卡片、圖、細節沿用 `lab_result_cards`、`lab_validation_figure`、`lab_batch_detail`、`g2_status`，加 `audit=True` 換掉指向第⑧關、會自相矛盾的字（§3.3）。「開機穩定期」只有 `lab_batches` 的 `not_steady`（要模式欄；D3 還沒做），字照 `REASON_TEXT['not_steady']`（`lab_batches.py:71`）；沒有模式欄或產品欄時寫「—」並說明。 |
| 畫面 6b | 這段資料上的預測成績；第一批用建模期最後一批；不受建模時結論影響；逐批預測值照第⑧關結論收起；跨線加註；頁首兩行 | **照做；第一批的前一批要改（Q1 (b)），第二版：每一段時段的第一批都不評** | 同一組函式 `fs.holdout_sequence`、`fs.holdout_skill`。建模用的最後一批離這段資料的第一批有幾十批，化驗值前後相關時偏袒模型（`s3`、B `q1_bias`）；框兩段以上時每一段開頭有同樣的問題（B：兩段各 15 批、相關 0.66 時只拿掉整段第一批仍 +3.3%、13.2% 的機會 ≥ +10%；每段都拿掉 1.000）。2.1 版：「段」＝框的時段合併後、再被排除區間切開（相接或重疊的框是同一段；框一段而中間有排除時分兩段——B 第 2 輪：不分的話排除後第一批的前一批隔 12 天，0.66 時 +3.6%、14% 的機會 ≥ +10%）。 |
| 畫面 6c | 只有建模用的批不算進審查；驗證批、Gold 排除、排除區間的批照算並標；全是用過時明講；總覽圖底色；頁名「驗證」 | **照做** | 「排除區間」那一種第二版改成**多切一次**判斷（`apply_recipe` 帶模型的排除區間，讀 `in_excluded`；`select_in_intervals` 只准在 `lab_batches.py`、`recipe.py` 裡呼叫，T-W3a-24 守，A 必修 1）。總覽底色是近似（模型沒存時窗）。 |
| 畫面 7 | 保存審查報告，掛在模型的審查紀錄下 | **存檔照做；「掛在模型下」精簡（Q4 第 3 項）** | 歷史分析清單列出、標「驗證｜」。 |
| 計算 1 | `apply_recipe` 算 X*，和建模同一段程式 | **照做** | `apply_recipe` 已留好 `modeling`、`excluded`、`keep=KEEPABLE`（`recipe.py:390-427`）。`s5`、A `e2`：建模用的批重算 X* 逐位相同。 |
| 計算 2 | 沒有化驗或例行 < 5 筆 → 24 小時時窗、只看製程指標 | **先不做（AF9a，Q4 第 1 項）** | 要另寫一套切批；這一版 0 批時明講。 |
| 計算 3 | 「建模時用過」：機台、取樣時間（容許 1 個取樣間隔）、化驗值；機台不同而時段重疊 → 勾選；早於建模期間照算並標 | **照做；機台不同時只提醒（Q3 (b)），第二版提醒改成 k／m** | 比對用 `np.searchsorted`（不用 `merge_asof`，T-OUT-9 的補值掃描禁止它）。A `e2`：同一份資料用過 64／64、重新匯入成另一份資料版本 64、化驗晚 1 格 64、晚 2 格 0、機台改 L2 時用過 0、一模一樣 64。B `extra_sim` E3：兩條真的不同的線同一時刻取樣，化驗值只記 1 位小數時 9～52% 的批碰巧一模一樣、2 位小數 1～6%——所以 k／m ≥ 0.9 才寫「可能是同一條線」。 |
| 計算 4 | 開機穩定期與跨產品照算並標；只丟停機中與資料不完整 | **照做** | `KEEPABLE`（`lab_batches.py:55`）。 |
| 計算 5 | 剔除含非有限值的批並寫原因 | **照做** | 同 `validate_lab_model` 第 3 步。 |
| 計算 6 | `score_batches`；G1 未校準、只放工程細節 | **照做** | 同第⑧關。 |
| 計算 7 | 這段資料上的預測成績不受收起影響 | **照做（Q1 (b)）** | `holdout_skill`＝`baselines`＋`rmse_r2`＋`skill_verdict`。 |
| 計算 8 | 依第⑧關的結論收起：預測值、G2、G3 的 Y 那一半；leverage 失效寫無效 | **照做；建模時 too_few 的模型也照設計收起（主代理擇定 6）** | 模型報告的 `results.holdout.verdict`。建模時驗證批太少、這段資料的成績很好時也不顯示——用同一段資料的成績決定它自己顯不顯示預測值是循環；畫面寫明原因。「這次驗證過關，以後的驗證可以顯示」**先不做**，之後要問使用者（§1.3）。 |
| 計算 9 | `monitor_y_channel` 移到 `batch_avm` | **先不做（AF9a，Q4 第 5 項）** | 審查頁直接呼叫同一組函式。 |
| 資料與存檔 | `kind="batch_audit"`、只有 `report.json`、引用 `model_id`、記來源、標籤、提醒、對應、時段、結果 | **照做** | §4.1；結果裡的私有鍵帶齊報告要的每一段（第二版，A 必修 10）。 |
| 要改的模組 | 新 `audit.py`、新 `frontend/batch_audit.py`；`demo_app` 新畫面與導頁；工具卡；`workbench` 標題與網址頁 | **照做** | `audit.py` 只放純函式（不切批、不呼叫 `select_in_intervals`）。 |

### 1.3 不做（留給誰）

| 不做 | 留給 | 本批預留 |
|---|---|---|
| 沒有化驗（或例行化驗 < 5 筆）時的 24 小時時窗 | AF9a | 0 批時白話說明（`NO_BATCH_TEXT`） |
| 依點位描述建議對應、存「這個模型對這份資料的對應」 | 之後另排 | 報告記下這次的對應 |
| 「用這個模型的設定建新版本」 | 延後（W3b Q3 (a)） | — |
| 模型報告頁列出它的審查紀錄；從模型報告或第⑨關直接帶入審查頁；保存後留在第⑨關 | 之後另排 | 審查頁預設選最新的模型 |
| `monitor_y_channel` 搬到 `batch_avm` | AF9a | — |
| 機台不同時勾選「這是同一條線嗎」 | 不做（Q3 (b)；AF7b 指南教「每份資料用同一個機台名稱」） | k／m 提醒 |
| **建模時驗證批太少（too_few）的模型：這次驗證過關後，之後的驗證可以顯示預測值** | **之後要問使用者**（主代理擇定 6：現在照設計收起；用同一段資料決定自己顯不顯示是循環） | 畫面寫明收起的原因與「這段資料的成績見上表」 |
| 連續監控畫面的「1 段（0%）」 | 連續監控改善（C 組或 UI-G5） | — |
| D3（停機規則、開機後 N 天）、D2、D5 | 交付之後 | 照現有的模式欄與產品欄標示，沒有時寫「—」 |
| G1 校準（P2-G1） | 下一階段 | 只在工程細節、標「未校準」 |
| 試用指南「建品質模型與審查」一章 | AF7b | — |
| 刪除審查報告；精簡審查報告存的每批結果 | 不做（Rule 2）；精簡見 §10 已知限制 | — |

### 1.4 與設計不同、或設計沒寫到的地方（Rule 7、12）

1. **「這段資料上的預測成績」每一段時段的第一批都不評**（Q1 (b)；第二版加「每一段」，B 必修 8）：序列只用這段資料自己留下的批（依時間；含建模時用過的、指標算不出的），**每一段**的第一批只當同一段下一批的「前一批化驗值」；**段＝這次框的時段合併後、再被排除區間切開的每一段**（`audit.segments_of`；2.1 版，B 第 2 輪建議修 1：不用框的編號 `batch_rows['interval']`——相接或重疊的兩個框是同一段、不多拿掉一批；框一段而中間有排除區間時分成兩段，排除後第一批的前一批不會隔十幾天）；全期平均一律用建模用的批（`gy`）。代價：有 k 段就少評 k 批。停機在同一段裡造成的空檔照第⑧關的做法不另處理（§10）。
2. **參數對應做下拉手選；單位由審查頁先比**（Q2 (b)；主代理擇定 5）：`audit.mapped_source` 把這份資料的欄改成模型的參數名；兩邊都記了單位時，用 `unit_key`（NFKC、去頭尾空白、中間連續空白收成一個；**不做 casefold**）比較：相同 → 把模型的寫法帶進改名後的資料（`_compatibility` 逐字比也會過）；不同 → 擋下，字寫**這份資料的欄名、模型的參數名與兩邊單位的原文**；有一邊沒記 → 照原樣（`_compatibility` 也不擋）。取樣間隔、取值方式、缺參數仍由 `_compatibility` 擋（不另寫一份）。
3. **化驗值的單位也比**（主代理擇定 4）：配方 `data.unit` 對這份資料化驗項目的單位，同一個 `unit_key`；兩邊都記了而不同 → 擋下；只有一邊有 → 寫「有一邊沒記：請自行確認（不擋）」。`_compatibility` 不比這一項（`recipe.py:352-387`），所以在審查頁做。
4. **機台不同時不比對「建模時用過」，提醒改成 k／m**（Q3 (b)；B 建議修 2）：m＝取樣時間在容許內對得上建模用的批的批數（不看機台），k＝其中化驗值也一模一樣的；k／m ≥ 0.9（`SAME_LINE_FRAC`，暫定）才寫「可能是同一條線」，否則寫「不同的線同一時刻取樣、化驗值位數少時常碰巧相同」。同一台機台時另寫「時間對得上、化驗值不同 j 批」（重新匯出時位數不同或化驗值改過，這幾批會照算進驗證）。
5. **線別的預設**（Q5 (b)；第二版的接法，A 必修 9＝B 必修 1）：一個 callback `_ba_labels` 同時以 `ba-model.value` 與 `ba-q.data` 為輸入，三格是空的或還是上一次自動帶入的才換；橫幅只由 `_ba_banner` 寫。
6. **「建模時用過」只用建模用的批的化驗值比對；其他標示只比機台與時間**（同第一版）。
7. **「建模時排除」分兩種**：`gold.excluded`（原因照 `GOLD_REASONS`）與「時窗或取樣時間碰到配方的排除區間」——後者第二版**多切一次**：`apply_recipe(src, build_recipe(src, 模型的規則, (), modeling=None, excluded=模型的排除區間), keep=KEEPABLE)`，讀每筆的 `reasons` 有沒有 `in_excluded`（A 必修 1：`audit.py` 不得呼叫 `select_in_intervals`，T-W3a-24 的守門不改）。用不選參數的配方：`in_excluded` 和參數無關，`s8` 在 tep_tp 上和用模型配方的集合相同；兩年規模 0.09 秒（模型配方 0.66 秒）。
8. **卡片、圖、細節沿用第⑨關的函式，加 `audit=True`**（第二版加卡 1、卡 2、細節的標籤，B 必修 2、5）：卡 1 大字前加「建模時：」、小字不再寫「之後審查與即時…」；卡 2 建模時沒做關係檢查時寫「建模時的驗證批太少（建模時 n 批）」「建模時沒有明顯贏過全期平均」；卡 3 的警語不指第⑧關；工程細節的 G1 寫「這段資料的批」；圖的標題；細節的預測值標「建模時沒有證明能預測，只供驗證」（設計 6b 的字）。精靈不傳 `audit` 時逐字不變。
9. **`flag_summary` 從 `validate_lab_model` 抽出**（同第一版）。
10. **主畫面的計算方法版本一律白話**（主代理擇定 3、Rule 7）：清單、標題與舊模型的說明寫「計算方法第 1 版（較早）」「計算方法第 2 版」；代碼 `batch-avm-v1／v2` 與「P2-B1」只放工程細節（`algorithm_text`）。**這和 P2-B1 §4.5 第 3 點「頁首寫（batch-avm-v1）」不同**，理由：主畫面不出現代碼（使用者偏好白話）。P2-B1 要的「這一版算法下兩張卡的批數可能不同」那一句照寫（白話）。
11. **`_vs`、`_pct_fine`**：`_vs` 差不到 0.5%「差不多」；「小」那一邊 `max(1, floor(|d| × 100 + 1e-9))`（印「小 10%」一定是 `skill_verdict` 的「贏 10%」；`s8` 在 0.85～0.95 掃 200,001 點 0 個不一致），「大」那一邊 `max(1, round(|d| × 100))`（B 建議修 1）；`_pct_fine` 0.995～1 無條件捨去到一位小數（同第一版）。代價是有意的：「小」那一邊約一半的值比原本少印 1（A、B 第 2 輪實測約 49%；例如 0.764 原本「小 24%」、現在「小 23%」），第⑦關的成績表也一樣；既有測試的字面斷言不受影響。
12. **審查頁的模型快取讀不到就重讀檔**（同第一版）。
13. **舊程式讀到審查報告不用改就會停下明講**（`s1`、A `e1` 實測）。
14. **建模時 too_few 的模型照設計收起**（主代理擇定 6）：預測值不顯示、不做關係檢查；`PRED_GATE_TOO_FEW` 寫明原因；這段資料的成績照算（設計 6b）。
15. **④ 的總覽和 ⑤ 的結果一致，而且改對應不重切**（B 建議修 4、A 建議修「成本」）：④ 的草稿用不選參數的配方（和對應無關，`_ba_draft` 不聽 `ba-map`），只寫「在完整度之前就判定」的那幾種原因——時窗不在時段或碰到排除區間、停機中取樣、前面沒有例行或相隔太久——與「其餘幾批」；這三種的批數由 `lab_batches` 的判定先後（`PRECEDENCE`，`lab_batches.py:56-57`：這幾種都排在 `incomplete` 前面）保證和 ⑤ 相同；**「其餘」＝例行 − 這三種**（2.1 版，B 第 2 輪必修 1：不選參數時 `lab_batches` 仍用列數判資料不完整〔`lab_batches.py:1166`〕，用 usable＋not_steady＋cross_product 會漏掉這幾批），所以四項加起來＝例行、「其餘」＝⑤ 的資料不完整＋留下的批（A 第 2 輪 200 組資料實測相同，A 算的就是「例行 − 排在 incomplete 前的五種」；第二版的 `s8` 用的是舊算法，只在 tep 上剛好相等）；完整度、建模時用過、指標算不出來寫明「按 ⑤ 才算」。滑過化驗點的字用 `overview_figure(…, audit=True)` 的審查頁說法（Q7）。
16. **時間一律照模型的時區**（A 建議修「時區一致」）：總覽圖的時間軸本來就用規則的時區（`result['rule']['timezone']`＝模型的規則），起訖格也照它解讀（精靈第②關照資料的時區，兩者同一個時區）；這份資料記錄的時區不同時，`apply_recipe` 的 `timezone_differs` 提醒原文寫在 ④ 與 ⑤。
17. **按「驗證」之後的改動**（A 必修 10）：按「驗證」時先用 `bw.labels_ok` 檢查三格；結果記下當時的設定（模型、資料、時段、對應、三格），「保存這次驗證」時和畫面上的比，不同就擋下（`AUDIT_STALE_TEXT`）。
18. **既有畫面字裡指這一頁的「審查」改寫「驗證」**（B 建議修 12）：`VALIDATE_INTRO`（`frontend/batch_wizard.py:2641`）、`PRED_TEXT["show"]`（`:2656`）、`LEGACY_NOTE`／`LEGACY_TAG`（`frontend/batch_analysis.py:41-42`）。
19. **批數的寫法**（B 建議修 5、6、7）：「拿來驗證的批少」與「能評預測成績的批少」拆成兩句、各寫 n；沒有運轉狀態欄時「批內含停機或開機穩定期」「停機中取樣」寫「—」，只有一種產品或沒有產品欄時「跨產品」寫「—」；拿來驗證的批全是建模時的驗證批時明講「這次的成績不是新的驗證」。
20. **主畫面不出現「None」**（2.1 版，B 第 2 輪建議修 2）：取值方式沒記（`value_kind` 是 None，例如示範資料）時只寫時間標記那一半（「當時值」「時間標在區間起點」；`rc._kind_text` 會印成「None，當時值」）；單位沒記時句子寫「沒有記單位」、表格寫「—」。
21. **建模時能預測、這段資料卻沒有預測力時**（2.1 版，B 第 2 輪建議修 4）：圖旁加 `PRED_WEAK_NOTE`（「建模時能預測，但這段資料上預測值不準…：圖上的預測值只供比對。」），和 `PRED_GATE_TOO_FEW` 對稱。

### 1.5 待主代理擇定

Q1～Q6 已照第一版的建議寫（兩位審查都同意；主代理第二版的擇定以它們為前提）：Q1 (b) 每段第一批不評、Q2 (b) 同名＋下拉、Q3 (b) 只提醒（k／m）、Q4 全照精簡、Q5 (b)、Q6 (a)。第二版新出現一題：

| # | 題目 | 選項 | 建議與理由 |
|---|---|---|---|
| **Q7** | ④ 的總覽怎麼同時做到「和 ⑤ 一致」與「改對應不重切」（主代理擇定 7 的 B 建議修 4、擇定 8 的 A「成本」） | (a) ④ 用不選參數的配方，只寫判定在完整度之前的那幾種原因與「其餘」，其他寫明按 ⑤ 才算（本檔 §1.4 第 15 點）；(b) ④ 用模型的配方（含參數），對應改完按一顆「套用對應」才重算，④ 與 ⑤ 的批數全部相同 | **(a)**。(a) 寫出來的數由判定先後保證和 ⑤ 相同（`s8` 實測），改對應完全不重切，畫面少一顆鈕；(b) 多一顆鈕、多一種「對應改了還沒套用」的狀態要寫字，兩年規模每次套用約 0.7～0.9 秒（A `e3`、`s8`）。 |

## 2. 現況（`dfba520`）

### 2.1 存檔與讀檔

- `src/health_index/batch_avm/store.py`：`SCHEMA_VERSION = 2`、`KIND_MODEL = 'batch_model'`（`:40-41`）；`write_archive`（`:119-142`：一律寫 `report.json`＋`model.joblib`）；`read_json`（`:145-147`）；`next_version`（`:150-180`：只算 `kind==KIND_MODEL`；`tests/test_batch_store.py:139-143` 已鎖審查報告不算）；`check_model_report`（`:183-204`）；`save_model`（`:207-223`）；`load_trusted`（`:226-232`）。沒有 `list_models`、`read_model`、審查報告的寫讀。
- `frontend/batch_analysis.py`：`read_report`（`:113-128`）v2 時 `kind=="batch_model"` → `check_model_report`，其他 kind → `UNKNOWN_KIND_TEXT`；`list_reports`（`:137-152`）；`report_view`（`:266-273`）；`load_analysis`（`:131-134`）；`model_report_view`（`:245-263`，標題「（v{n}）」）；`LEGACY_NOTE`／`LEGACY_TAG`（`:41-42`，「不能拿來審查其他資料」）。
- `frontend/batch_onboarding.py::_batch_history`（`:294-320`）：v2 選項只看 `schema_version == 2`（`:305-306`）、剛存的訊息也只看 `schema_version`（`:312-313`）。
- **`s1`、A `e1` 實測**：`dfba520` 讀 `kind="batch_audit"` → `read_report`、`report_view`、`load_analysis` 都丟「這一版程式不認得這種分析檔（batch_audit）。」；清單列進「部分保存檔無法讀取」；`next_version` 不算它；storage 檢查數得到、備份含它（A）。
- 既有測試鎖住「`batch_audit` 不認得」：`tests/test_batch_store.py:198-202`（§6 第 1 條）。

### 2.2 判斷函式

- `validate_lab_model`（`frontend/batch_wizard.py:3205-3347`）的組法：有限的驗證批 → `score_batches` → `holdout_sequence`＋`holdout_skill` → `process_flags` → `band_coverage(…, y_ref=gy)` → G1 → G2（只在 `do_g2`）→ `valid_flagged`（`:3288-3305`）→ `rbc_clear` → `model_info`。`validation_view`（`:3093-3202`）的可信範圍那句接 `COVER_WIDTH`、`COVER_HIDDEN`（`:3124-3132`）。
- `process_flags`（`:2846-2860`）、`lev_over`（`:2833-2843`）、`g2_status`（`:2863-2898`；`skipped` 時用 `G2_TEXT["off_few"]`「驗證批太少（可判斷 0／{n} 批）。」、`"off_mean"`，n＝`len(res["sample_ids"])`）、`lab_result_cards`（`:3350-3393`；卡 1＝`verdict_title(record["current"])`＋`_pred_text`，`PRED_TEXT["show"]` 寫「之後審查與即時會顯示預測值」`:2656`；卡 3 警語 `CARD_G3_WARN`「…第⑧關寫了可能的原因…」`:2786`；G1 `G1_TECH`「驗證用的批裡…」`:2736-2737`）、`lab_validation_figure`（`:3396-3419`，標題「驗證用的 {n} 批」）、`push_param`（`:3422-3438`）、`lab_batch_detail`（`:3483-3558`；偏離排行讀 `_MODELS`；工程細節的預測值寫「（沒有證明能預測，只供核對）」`:3555`）、`verdict_title`（`:3021-3032`）、`_numbers_table`（`:3066-3074`）、`_vs`（`:2233-2240`；第⑦關成績表 `:2307-2308` 也用）、`_pct_fine`（`:2804-2813`）、`algorithm_text`（`:1692`）、`ALGORITHM_TEXT`（`:1673`，含代碼與「P2-B1」）。
- `feature_select`：`skill_verdict`（`:1023-1063`）、`holdout_sequence`（`:1073-1108`）、`holdout_skill`（`:1111-1131`）、`band_coverage`（`:1134-1161`）、`deviation_rank`（`:1164-1184`）。

### 2.3 `apply_recipe` 的審查介面與它不擋的東西

- `recipe.apply_recipe(…, modeling=…, excluded=…, keep=…)`（`recipe.py:390-427`；docstring 註明 AF7）。`_compatibility`（`:352-387`）：取樣間隔不同、兩邊都記了取值方式而不同、缺參數、**兩邊都有單位而逐字不同**（訊息點的是**模型的參數名**）→ 擋；有一邊沒記取值方式、化驗項目名稱不同、時區不同 → 只提醒。**不比化驗值的單位**；單位是逐字比（`'t/h'` 對 `'t/h '` 也算不同）。
- 回傳 `xs`、`xs_cols`、`recipe_warnings`；`batch_rows` 每筆化驗一列，`reasons`＝照 `PRECEDENCE` 排的全部原因（`lab_batches.py:1172`），`interval`＝時窗最後一刻落在第幾個框的時段（`:994-1026`；`modeling=None` 時全是 0）。

### 2.4 `lab_batches` 留下哪些批、每批的欄

`KEEPABLE`（`:55`）、`PRECEDENCE`（`:56-57`：`no_previous`、`gap_too_long`、`outside_intervals`、`in_excluded`、`sampled_in_shutdown` 都排在 `incomplete` 前面，後面才是 `not_steady`、`cross_product`）、`REASON_TEXT`（`:58-73`）。`batch_rows` 的 `batch`＝留下的批的序號（`:1257-1258`）。分得出「批內含停機或開機穩定期」要模式欄、分得出跨產品要產品欄；D3 還沒做。

### 2.5 畫面：可沿用的與會牽動的既有規矩

- 精靈第①關 `source_options`、`source_choices`、`load_source`、`lab_source_for`（`frontend/batch_wizard.py:273-417`）；第②關 `_boxes`（`:478-482`）、`_bw_box`、`_bw_intervals`（`:4047-4086`）、`_bw_draft`（`:4088-4109`）、`_interval_list`（`:3675-3683`）。`batch_overview.overview_figure`（`:124-212`；滑過的字用 `reason_text`、分類用 `lab_kind`〔`:88-95`，`usable` 以外的例行一律「例行（未使用）」〕；底色 `:204-207`）、`interval_items`（`:299-313`，字寫死「建模區間」）。
- `frontend/demo_app.py`：`scr-batchwiz`、`scr-batchquick`（`:148-149`）、`_route`（`:805-822`）、`_show_screen`（`:1291-1305`）、`_analysis_view`（`:209-225`）、register（`:4183-4184`）、import（`:39-51`）。
- `frontend/workbench.py`：`PARENTS`（`:23-24`）、`TITLES`（`:25-38`）、`URL_PAGES`（`:60`）、`BUSY_OPERATIONS`（`:522-529`）、`COMPOSITE_CONTROLS`（`:530`）、`BUSY_LABELS`（`:537-`）、`PREFILL_STATIC`（`:588-591`）。
- 會跟著動的既有測試規矩：`tests/test_line_page_l2.py` T-U1／T-U3（`:288`、`:316-366`）；`tests/test_ui_common_g1.py` T-K2（`:496`）、T-N3（`:169-`）；`tests/test_workbench_ui.py`（`:115-138`、`:141-170`：callback 的元件都要在初始畫面）；**`tests/test_batch_recipe.py::test_lab_batches_are_cut_only_through_apply_recipe`（T-W3a-24，`:412-427`）：`lab_batches`、`lab_windows`、`classify_lab_samples`、`select_in_intervals`、`assign_routine` 只准在 `lab_batches.py`、`recipe.py` 呼叫，掃 `src/`、`frontend/`**；`tests/test_outage_events.py` T-OUT-9（`:322-348`：補值掃描名單含 `merge_asof`）；`tests/test_batch_avm_isolation.py::_imports_resolved`（`:109`）。
- 測試共用輔助函式的既有寫法：`import lab_fixtures as fx`（`tests/` 在 `sys.path` 上，例如 `tests/test_batch_wizard_lab.py:23`）。

### 2.6 連續監控「用原模型檢查」的對應表

`frontend/data_workspace.py:818-820` 的 `dm-feature-map`；後端 `src/health_index/deploy/data_workspace.py:1247-1258`（取樣間隔不同擋、每個參數一欄、不重複、單位一致、不換算）。審查頁照這個慣例。

### 2.7 試算（開發機；合成或示範資料；**NOT VERIFIED 於真實資料**）

| 出處 | 情境 | 結果 |
|---|---|---|
| `s1`、A `e1` | `dfba520` 讀 `kind="batch_audit"` | 四個入口都停下並寫出 kind；清單列成讀不出；不影響取號；storage 數得到、會進備份。 |
| `s2`、A `m_runner`、B `fixtures_sim` | 批層級 20 種子：像這條線 p=60 建前 150 批（建 120、驗 30），審查後 150 批 | 審查 **none 19、below_last 1**（B 的產生器抽樣順序不同：18／2），從不顯示預測值；建模時 none 11、below_last 9；被標出 96%。 |
| `s2b`、B `extra_sim` E1 | 可預測 p=10／15／20／25／30／40／60 | p=10：skill 20／20；p=15／20／25：19／18／17；**p=30：GPR 退化，skill 2**；p=40、p=60（PLS）：20／20。兩條線 p=10：被標出 B 8.8% 對 A 4.3%（18／20 種子 B 較多）。 |
| B `extra_sim` | 兩條線的 G1 | B 線 0.87% ≤ A 線 1.70%（0～19 號種子）；CUSUM 一報就連著報，種子層級的標準誤是二項的 2.5～5 倍。 |
| B `extra_sim2` E4 | 建模時驗證批太少：建 36、驗 8，審查 73 批（20 種子） | 建模時 too_few 20／20、這段資料 skill 20／20。 |
| A `m_runner` | 格點夾具 `_predictable_version(…, 0)`：建模區間第 1～50 天 | 建 40、驗 9 → too_few；審查第 51～119 天 → skill。 |
| `s3`、B `q1_bias` | Q1：(a) 第一批用建模用的最後一批 vs (b) | 相關 0.66、隔 30 批、這段 10／20／30／60／130 批：(a) 的前一批基準誤差 ×1.106／1.050／1.034／1.017／1.007，≥ +10% 的機會 33%／20%／12.5%／3.5%／0.2%；0.9：×1.35／1.19／1.13／1.07／1.03、60%／48%／39%／24%／9%；(b)÷真值 0.996～1.000（B）。**多段**（兩段各 15 批）：只拿掉整段第一批 +3.3%、13.2%（0.66）、+13%、40%（0.9）；每段第一批都拿掉 1.000（B）。 |
| `s5`、A `e2` | tep_tp（`s5`）與格點自家資料（A）：照提案的審查做法 | 建模用的批重算 X* 逐位相同（tep 120 批、格點 64 批，y 也相同）；用過＝建模用的批、不多認；格點夾具建 64、驗 15、skill，審查第 81～119 天 39 批、skill、第一批 `純度@2025-03-22T20:00:00+00:00#0`；重新匯入成另一份資料版本 64；化驗晚 1 格 64、晚 2 格 0；機台改 L2：用過 0、一模一樣 64；改名再對回 X* 逐位相同；`read_model` 四項核對在真模型上全過。 |
| B `extra_sim` E3 | 兩條真的不同的線、同一時刻取樣，化驗值碰巧一模一樣的比例 | 記 1 位小數：9～52%（每 120 批約 11～62 批）；2 位小數：1～6%，至少碰到 1 批的機會 69～100%。 |
| `s6`、B `display_check` | `dfba520` 的 `_vs`、`_pct_fine` | `_vs(201,200)`＝「大 0%」；模型÷基準 0.9001～0.9049 印「小 10%」但結論是沒贏 10%；`_pct_fine(249/250)`＝「100%」。 |
| **`s8`（第二版）** | 第二版的新寫法 | (1) 單位 `unit_key`：`t/h`＝` t/h `、`℃`＝`°C`、`m³/h`＝`m3/h`、`kg / h`＝`kg  /  h`、`Ｐａ`＝`Pa`、`%`＝`％`、`μS/cm`＝`µS/cm`；`mS`≠`MS`、`t/h`≠`T/h`、`ppm`≠`%`。(2) `_vs` 第二版在 0.85～0.95 掃 200,001 點：印「小 ≥10%」與「贏 10%」0 個不一致；`_vs(0.9,1)`＝「小 10%」、`(0.9049,1)`＝「小 9%」、`(201,200)`＝「大 1%」、`(199,200)`＝「小 1%」；`_pct_fine` 第二版 249／250＝「99.6%」、0.9996＝「99.9%」、1＝「100%」。(3) 多段：`holdout_sequence` 收得下「每段第一批放 dropped」，第二段第二批的前一批是第二段第一批（30.0），不是第一段最後一批（11.0）。(4) tep_tp：草稿（不選參數）與正式（模型配方）在 `incomplete` 之前的原因批數逐一相同、「其餘」98＝98；「建模時排除」那一次用不選參數的配方與模型配方 `in_excluded` 集合相同（16 筆）。(5) 兩年規模不選參數的切批 **0.09 秒**（模型配方 0.66 秒）。 |
| `s7`、A `e3` | 兩年規模的成本 | apply_recipe 0.70～0.94 秒；評分 0.014～0.071 秒；總覽圖 0.12～0.24 秒；載入資料 0.27／0.13 秒（冷／熱）；讀 report.json 並核對 0.01 秒；載入模型 GPR 0.076 秒（壓縮檔 6.5 MB）、PLS 0.036 秒；比對 0.06 秒；成績＋覆蓋＋G1 0.04～0.20 秒；G2 0.04～0.20 秒；**整次約 1.3～1.9 秒**（A），第二版多一次不選參數的切批約 0.09 秒。一份審查報告約 0.44 MB；放 30 份後歷史分析清單 0.02 → 0.39 秒、取號 0.01 → 0.19 秒（A）。另：730 天超過匯入上限 100,000 列、60 參數的 CSV 約 50 MB 超過 10 MB 上傳上限（A；AF7b 已列）。 |

## 3. 修改步驟（依施工順序）

### 3.0 動工前

1. `git log --oneline -1` 確認在 `dfba520` 或之後；有別批改了本檔提到的函式，照 `specs/README.md` 使用規則 2 核對，不相容就停下。
2. 先寫 §5 的新測試、改 §6 的既有測試，在 `dfba520` 上跑，確認紅在預期原因。

### 3.1 `src/health_index/batch_avm/store.py`（加常數與 5 個函式；`write_archive` 的 `payload` 可為 None）

模組說明補一段：「AF7（施工圖 W3c §3.1）：審查報告（`kind="batch_audit"`）也放在 `batch_analyses`，只有 `report.json`；以 `model_id` 引用模型。模型清單只讀 `report.json`、不 unpickle。」

```python
KIND_AUDIT = 'batch_audit'
AUDIT_RESULT_KIND = 'lab_audit'
MODEL_GONE_TEXT = '找不到這個模型（檔案可能被移走、或從較舊的備份還原過）：請重新選一個模型。'
MODEL_MISMATCH_TEXT = '模型檔和它的配方對不上（{what}），不載入；請工程師檢查這個檔。'
MODEL_BROKEN_TEXT = '模型檔讀不出來（{why}），不載入；請工程師檢查這個檔。'
AUDIT_TEXT = '驗證紀錄的內容不對（{what}），請檢查保存檔案。'
AUDIT_KIND_TEXT = '這一版程式不認得這種驗證紀錄（{kind}）。'
AUDIT_BUILD_TEXT = '要寫的驗證紀錄和格式不符（{what}；程式錯誤），沒有保存。'


def write_archive(path: Path, report: dict, payload: bytes | None, *, overwrite: bool) -> None:
    """（既有；W3c 只改一處）payload 是 None 時只寫 report.json（審查報告）；其餘一字不改。"""


def list_models(folder) -> tuple[list[dict], list[str]]:
    """審查頁的模型清單（只讀 report.json、不 unpickle）。掃 folder 的 *.zip（資料夾不存在 → ([], [])）：read_json；不是 dict、
    schema_version 不是 2、kind 不是 KIND_MODEL 的檔不列、也不算錯（v1、審查報告、別的 kind、格式 3 的檔——§10）；是 v2 品質模型卻
    check_model_report 不過、或壞 zip／少了 report.json／JSON 錯 → errors 一筆「{檔名}：{原因}」，其他照列。FileNotFoundError 跳過；
    PermissionError 照 _retry、其他 OSError → 照原樣往上拋（呼叫端接住，§3.5 `_ba_models`）。回 (依 created_at 由新到舊, errors)。"""


def read_model(folder, model_id) -> tuple[dict, dict]:
    """讀一個品質模型給審查頁：report＝check_model_report(read_json(folder, model_id), model_id)（檔不在 → ValueError(MODEL_GONE_TEXT)）；
    payload＝load_trusted(folder, model_id, report['model_sha256'])（摘要不符照 DIGEST_TEXT，是 ValueError、照原樣）；
    zipfile.BadZipFile、KeyError（少了 model.joblib）、EOFError、zlib.error、lzma.LZMAError（照 store._read_member 的清單；2.1 版）、
    pickle.UnpicklingError、AttributeError、ImportError（模型的類別讀不回來）
    → ValueError(MODEL_BROKEN_TEXT.format(why=錯誤種類))（_ba_run 只接 ValueError；A 建議修）。再核對（不符 → ValueError(
    MODEL_MISMATCH_TEXT.format(what=…))，what 依序是「格式」「計算方法」「指標」「建模用的批數」）：payload 是 dict、payload['model'] 是
    4 件組 (m, cols, gx, gy)；getattr(m, 'algorithm_', 'batch-avm-v1') == recipe.model.algorithm（不得補屬性升級舊模型）；set(cols) ==
    set(recipe.features.selected)；len(gy) == len(gx) == len(recipe.split.train_ids)。回 (report, payload)。"""


def check_audit_report(report: dict, audit_id: str) -> dict:
    """審查報告的形狀（讀檔與寫檔前都用；§4.1）。先看 results['kind']：不是 dict 或沒有 kind → AUDIT_TEXT；kind 不是
    AUDIT_RESULT_KIND → ValueError(AUDIT_KIND_TEXT.format(kind=…))（之後的程式可能存別種驗證，例如沒有化驗的版本；不要說成內容不對）。
    其餘：kind == KIND_AUDIT；schema_version == 2；id == audit_id == report['audit_id']；model 是 dict、model_id 是 32 位小寫十六進位、
    version 是 ≥ 1 的整數（布林不算）、name 是非空字串、validation_current 是 dict；data、cross_line 是 dict；title 1～100 字；
    created_at 非空字串；created_by 1～40 字；labels 剛好是 line、product、part 三個鍵、各 1～40 字；mapping 是 {str: str}；period 剛好是
    modeling、excluded 兩個鍵。不符 → ValueError(AUDIT_TEXT.format(what=第一個不符的鍵名))。只查 audit_report_view 會讀的這幾個鍵；
    不查 model_id 指的模型還在不在（W3b §4.4）。回 report。"""


def save_audit(folder, *, audit_id: str, build: Callable[[], dict]) -> dict:
    """在 file_lock(str(Path(folder))) 裡（和 save_model、next_version 同一把鎖）：report = build()；寫檔前確認讀得回來：
    check_audit_report(json.loads(json.dumps(report, ensure_ascii=False, allow_nan=False)), audit_id)；這一步丟的 ValueError 一律換成
    ValueError(AUDIT_BUILD_TEXT.format(what=原句))——是程式錯誤，不叫使用者檢查檔案（A 建議修）；檢查過了才 write_archive(archive_path(
    folder, audit_id), report, None, overwrite=False)，所以失敗時資料夾裡不留檔（write_archive 的暫存檔在 finally 刪掉）。回
    {"id": audit_id}。LockBusy、OSError 照原樣往上拋。"""
```

### 3.2 新 `src/health_index/batch_avm/audit.py`（純函式、確定性；只 import 標準庫、numpy、pandas、`.lab_batches`〔型別與 `LabSource`〕、`.recipe`〔型別〕、`..config`）

模組說明寫：為何存在（設計 §2.9：審查頁的新計算——參數對應與單位、「建模時用過」的比對、這段資料的「前一批」序列——寫成純函式才能在批層級用多種子測）；**本模組不切批，也不呼叫 `lab_batches`、`lab_windows`、`classify_lab_samples`、`select_in_intervals`、`assign_routine`**（只准在 `lab_batches.py`、`recipe.py` 呼叫，T-W3a-24）；切批一律由呼叫端經 `recipe.apply_recipe`；比對用 `np.searchsorted`，不用 `merge_asof`（T-OUT-9）；主路徑不得 import；不 import `frontend`。

```python
TOL_INTERVALS = 1            # 比對「建模時用過」時，取樣時間容許差幾個取樣間隔（設計 §2.9 計算第 3 點）
VALUE_RTOL, VALUE_ATOL = 1e-9, 1e-12
SAME_LINE_FRAC = 0.9         # 機台不同時：時間對得上的批裡，化驗值一模一樣的至少這個比例才寫「可能是同一條線」（暫定；B 建議修 2）
ROLES = ('used', 'valid', 'gold_excluded', 'box_excluded')
MAP_MISSING_TEXT = '這幾個模型的參數還沒有對到這份資料的欄：{names}。'
MAP_DUP_TEXT = '這份資料的「{col}」對到了兩個以上的模型參數（{names}）：一欄只能對一個參數。'
MAP_STRAY_TEXT = '這份資料沒有「{col}」這一欄。'
UNIT_DIFF_TEXT = '這幾個參數的單位和建模時不同：{items}；系統不自動換算，不能驗證。'
UNIT_DIFF_ITEM = '模型的「{param}」（建模時 {mu}）對到這份資料的「{col}」（{du}）'
LAB_UNIT_TEXT = '化驗值的單位和建模時不同：建模時「{a}」、這份資料「{b}」；系統不自動換算，不能驗證。'


def unit_key(unit) -> str | None:
    """單位比對用的寫法（主代理擇定 5）：None 或去掉空白後是空的 → None；否則 NFKC（全形變半形、℃ 變 °C、³ 變 3、µ 變 μ）後，去頭尾
    空白、中間連續空白收成一個。**不做 casefold**（mS 與 MS 是不同的單位）。"""


def unit_status(model_unit, data_unit) -> str:
    """'same'（兩邊都有、unit_key 相同）、'differ'、'one_missing'、'both_missing'。"""


def check_lab_unit(model_unit, data_unit) -> None:
    """化驗值的單位（主代理擇定 4）：unit_status 是 'differ' → ValueError(LAB_UNIT_TEXT，兩邊照原文)；其他不擋。"""


def sample_time_ns(sample_id: str) -> int:
    """批號 {化驗項目}@{取樣時間 UTC ISO}#{同時間序號} → UTC 奈秒（rsplit）。格式不對 → ValueError（程式錯誤）。"""


def requirements(recipe) -> dict:
    """「這個模型需要」：{"sample_seconds", "value_kind", "stamp", "stamp_recorded", "item", "unit", "timezone",
    "params": [{"name", "unit", "description"}…]}（抄配方的 data 與 features；沒有的是 None）。"""


def default_mapping(recipe, columns) -> dict:
    """同名自動帶入：{模型的參數: 同名的欄或 None}，依 features.params 的順序。"""


def mapped_source(source, mapping: dict, recipe):
    """照對應把這份資料的欄改成模型的參數名，並先比單位（主代理擇定 5）。params＝recipe.features['params']、model_units＝
    recipe.features['units']。檢查依序：有參數沒對到（MAP_MISSING_TEXT，列全部）、一欄對到兩個以上參數（MAP_DUP_TEXT）、對到的欄不在
    source.x_columns（MAP_STRAY_TEXT）、單位：每個參數 unit_status(model_units.get(p), source.units.get(col))——'differ' 的全部列進
    UNIT_DIFF_TEXT（UNIT_DIFF_ITEM，兩邊單位照原文）；'same' 的改名後單位寫**模型的原文**（之後 recipe._compatibility 逐字比也會過）；
    'one_missing'、'both_missing' 照這份資料的原樣（_compatibility 也不擋）。對應是恆等而且沒有要改寫的單位 → 回原 source（不複製）；
    否則製程表只留 timestamp、grade_label、mode 與對到的欄並改名，x_columns＝tuple(params)，units、descriptions 跟著換，其他欄位不動
    （dataclasses.replace）。"""


def model_side(recipe, train_y) -> dict:
    """建模那一側：{"machine", "tol_ns"（round(TOL_INTERVALS × data.sample_seconds × 1e9)）, "train": [(sample_id, t_ns, value)…]
    （split.train_ids 配 train_y，長度不同 → ValueError）, "valid": [(sample_id, t_ns)…], "gold_excluded": [(sample_id, t_ns, 原因代碼)…],
    "first_ns"（建模用的第一批）, "last_ns"（驗證用的最後一批，沒有時建模用的最後一批）}。recipe 只讀 data、split、gold 三段
    （測試可以用 SimpleNamespace 傳；A 必修 3）。"""


def model_periods(recipe) -> dict:
    """總覽圖的底色（近似；模型沒有存時窗——A 建議修）：L＝batch_rule.window_minutes（'fixed'）或 cadence_minutes（'between'）、
    d＝delay_minutes；建模用的期間＝[建模用的第一批的取樣時間 − d − L, 最後一批的取樣時間 − d)，驗證用的期間同理（沒有驗證批 → []）。
    回 {"model_train": [[UTC ISO, UTC ISO]], "model_valid": [[…]] 或 []}。"""


def roles(rows, side: dict, *, machine: str, in_model_excluded) -> dict:
    """每一批（apply_recipe 留下的批：rows＝batch_rows 裡 batch 不是空的列，依 batch 序號；要有 sample_id、sample_time、value）在建模
    那一側是什麼。in_model_excluded＝和 rows 同順序的布林（呼叫端多切一次得到，§3.5 第 4 步；A 必修 1）。
    時間比對：建模用的批的時間排序後用 np.searchsorted 找 [t − tol_ns, t + tol_ns] 內的批（不得用 merge_asof）。
    同一台機台（str(machine) == str(side['machine'])）時，每批依 ROLES 的先後取第一個符合的：used（時間在容許內而且化驗值 isclose）、
    valid（時間在容許內的驗證用的批）、gold_excluded（時間在容許內的 gold.excluded，另回原因代碼）、box_excluded（in_model_excluded）。
    不同機台時 role 全是 None。不論機台：early＝t < first_ns；time_matched＝時間在容許內對得上建模用的批的批數（不看機台）；
    same_values＝其中化驗值也相同的批數；time_only＝time_matched − same_values。
    Returns: {"role": […], "reason": […], "early": […], "time_matched": int, "same_values": int, "time_only": int}。"""


def segments_of(window_end, modeling, excluded) -> list[int]:
    """「前一批化驗值」的段（2.1 版，B 第 2 輪建議修 1）：段＝這次框的時段（modeling；None＝整份資料）用 lb._merge 合併後、再扣掉
    排除區間（excluded）切開的每一段，依時間從 0 編號（modeling、excluded 是 run_audit 第 3 步交給 apply_recipe 的同一組；區間先用
    lb._parse_intervals 轉成奈秒；這兩個都不是 T-W3a-24 的五個函式）。window_end 是 batch_rows 的 datetime64[ns, UTC] 欄，用
    pd.DatetimeIndex(…).as_unit('ns').asi8 轉（同 lab_batches.py:1385）。
    每批照時窗最後一刻（window_end − 1 奈秒，和 select_in_intervals 歸段同一個錨點）歸段；留下的批的時窗一定整段在某個時段內、不碰
    排除區間，所以只會落在一段裡（落不到 → ValueError，程式錯誤）。相接或重疊的框是同一段；框一段而中間有排除區間時分成兩段。
    回和 window_end 同順序的段編號。"""


def holdout_parts(seq_ids, scored_ids, model_train_ids, *, period_of=None, skip_first: bool = True) -> dict:
    """「這段資料上的預測成績」的序列，給 fs.holdout_sequence（Q1 (b)；B 必修 8）：order＝['model:' + s for s in model_train_ids]＋
    seq_ids（這段資料留下的全部批，依時間）；train_ids＝前面那一段（只給全期平均）；period_of＝和 seq_ids 同順序的段編號（segments_of
    的輸出；None＝全部同一段）；skip_first 時**每一段的第一批**都不評（這段資料裡、同一段內沒有前一批）；valid_ids＝evaluated_ids＝
    scored_ids 依 seq_ids 的順序、拿掉那幾批；dropped_ids＝seq_ids 裡其他的批（只當下一批的「前一批化驗值」）。scored_ids 要是 seq_ids
    的子集，否則 ValueError。回 {"order", "train_ids", "dropped_ids", "valid_ids", "evaluated_ids", "first_skipped"（被拿掉的批號，
    list）}。skip_first=False 是 Q1 (a)（設計原文，只留給測試對照）。"""
```

`TOL_INTERVALS`、`VALUE_RTOL`、`VALUE_ATOL`、`ROLES`、`sample_time_ns` 讀的批號格式、`unit_key` 的規則寫進 §4.3 不得改；`SAME_LINE_FRAC` 是暫定的顯示門檻。

### 3.3 `frontend/batch_wizard.py`（小改；精靈除第 1、2、8 點的字之外逐字不變）

1. **`_vs`**：`d` 的絕對值 < 0.005 →「差不多」；`d < 0` →「小 {max(1, math.floor(abs(d) * 100 + 1e-9))}%」；否則「大 {max(1, round(abs(d) * 100))}%」。docstring 寫兩個理由（差 0.5% 以上不寫「0%」；「小 10%」一定是 `skill_verdict` 的「贏 10%」，1e-9 是浮點容許——0.9÷1.0 算出來是 0.0999999…）。第⑦關成績表跟著變（§1.1 第 8 點）。
2. **`_pct_fine`**：`0.995 <= v < 1` → `Decimal(repr(v * 100)).quantize(Decimal("0.1"), rounding=ROUND_FLOOR)`＋「%」；其餘照舊。
3. **抽出 `flag_summary(flags, batches, summary, ids, local) -> dict`**（`validate_lab_model:3288-3305` 原樣搬出、改呼叫它；輸出逐位相同）。
4. **`lab_result_cards(res, record, *, audit: bool = False)`**：`audit=True` 時——卡 1 大字＝`CARD1_AUDIT_PREFIX + verdict_title(record["current"])`，小字：建模時顯示預測值 → `CARD1_AUDIT_SHOW`、建模時 too_few → `CARD1_AUDIT_TOO_FEW`（n＝`res["holdout"]["n_valid"]`）、其他 → `_pred_text(verdict)` 去掉「預測值：」（不含「審查」）；卡 2 改呼叫 `g2_status(res, audit=True)`；卡 3 的警語用 `CARD_G3_WARN_AUDIT`；工程細節 G1 那句用 `G1_TECH_AUDIT`。
   ```python
   CARD1_AUDIT_PREFIX = "建模時："
   CARD1_AUDIT_SHOW = "建模時兩個最簡單的猜法都贏 {margin} 以上，這一頁顯示預測值。"
   CARD1_AUDIT_TOO_FEW = "建模時的驗證批只有 {n} 批，還沒證明能預測，預測值收起。"
   CARD_G3_WARN_AUDIT = "超過 {frac:.0%}（暫定）：這段資料有不少批的製程指標和建模資料不一樣，先看是哪幾批（下圖紅點）。"
   G1_TECH_AUDIT = ("化驗值本身有沒有偏（未校準，可能常誤報）：這段資料的批裡 {g} 批被標出。這項檢查還沒有校準（化驗值前後批相關時"
                    "常誤報），所以不放在主畫面，也不算進上面的批數。")
   ```
5. **`g2_status(res, *, audit: bool = False)`**：`audit=True` 而且 `residual` 有 `skipped` 時，標籤照舊「不做」，小字用 `G2_TEXT_AUDIT`（`nv`＝`res["holdout"]["n_valid"]`、`n`＝`len(res["sample_ids"])`）；其餘逐字不變（B 必修 2）。
   ```python
   G2_TEXT_AUDIT = {"off_few": "建模時的驗證批太少（建模時 {nv} 批），這一頁不做這項檢查（可判斷 0／{n} 批）。",
                    "off_mean": "建模時沒有明顯贏過全期平均，這一頁不做這項檢查（可判斷 0／{n} 批）。"}
   ```
6. **`lab_validation_figure(res, *, audit: bool = False)`**：標題換「這段資料的 {n} 批…」。**`lab_batch_detail(res, i, *, model=None, audit: bool = False)`**：`model` 不是 None 時偏離排行用它；`audit=True` 時工程細節的預測值接「（建模時沒有證明能預測，只供驗證）」（設計 6b 的字；精靈照舊「（沒有證明能預測，只供核對）」），**主畫面「預測值」那一列也改**（2.1 版，B 第 2 輪必修 2）：建模時 too_few → `PRED_HIDDEN.format(reason=CARD1_AUDIT_TOO_FEW.format(n=verdict["n_valid"]).rstrip("。"))`（`verdict`＝`res["holdout"]["verdict"]`，和卡 1 同一個批數；「不顯示——建模時的驗證批只有 n 批，還沒證明能預測，預測值收起」），其他不顯示的結論 → 原因前加「建模時」（「不顯示——建模時沒有明顯贏過上一批化驗值（…）」）；推出範圍的參數照舊經 `push_param`。
7. **`ALGORITHM_SHORT`／`algorithm_short(alg)`**（主代理擇定 3）：
   ```python
   ALGORITHM_SHORT = {"batch-avm-v1": "計算方法第 1 版（較早）", "batch-avm-v2": "計算方法第 2 版"}
   def algorithm_short(alg) -> str:
       """主畫面的計算方法版本（白話；代碼與 P2-B1 只在工程細節的 algorithm_text）；不認得的寫「計算方法（{alg}）」。"""
   ```
8. **指這一頁的字改「驗證」**（B 建議修 12）：`VALIDATE_INTRO`（`:2641`）的「之後審查與即時才顯示預測值」→「之後驗證其他資料與即時才顯示預測值」；`PRED_TEXT["show"]`（`:2656`）的「之後審查與即時會顯示預測值」→「之後驗證其他資料與即時會顯示預測值」。

### 3.4 `frontend/batch_overview.py`（三個小參數，預設行為不變）

- `interval_items(…, *, modeling_name="建模區間")`：審查頁傳「要驗證的時段」。
- `overview_figure`：底色迴圈（`:204-207`）多兩種鍵 `('model_train', '#2563eb', 0.08)`、`('model_valid', '#f59e0b', 0.12)`。
- `overview_figure(…, *, audit: bool = False)`、`lab_kind(row, *, audit: bool = False)`（B 建議修 4）：`audit=True` 時，`reason` 是 `usable`、`not_steady`、`cross_product` 的例行化驗歸「例行（在時段內）」（`LAB_STYLES` 加這一項，綠色圓點）；滑過的字用 `AUDIT_HOVER`（下面），其他原因照舊 `reason_text`。
  ```python
  AUDIT_HOVER = {"usable": "時窗在選的時段內（拿不拿來驗證，按「驗證這段資料」才確定）",
                 "not_steady": "批內含停機或開機穩定期：照算，結果僅供參考", "cross_product": "跨產品：照算，結果僅供參考",
                 "outside_intervals": "時窗沒有整段落在選的時段內，未使用", "in_excluded": "時窗或取樣時間碰到排除區間，未使用"}
  ```

### 3.5 新 `frontend/batch_audit.py`（審查頁）

模組說明：為何存在（設計 §2.9；使用者 10/31 第 2 題）、畫面叫「驗證」、判斷一律用第⑧⑨關的同一組函式（列出）、只讀本機自己產生的檔（模型一律 `store.read_model` 核對後才載入）、主畫面不出現術語與代碼。import 同第一版（`batch_avm` 的 `audit`、`lab_batches as lb`、`recipe as rc`、`store`、`feature_select as fs`、`mapping.score_batches`、`residual`、`health_index.y_history.YHistoryMonitor`、`config.DEFAULT`、`deploy.filelock.LockBusy`；`frontend` 的 `batch_wizard as bw`、`batch_overview as bo`、`batch_analysis as archive`、`workbench as wb`）。

**常數**（畫面原文；第二版改過或新加的標「★」）：

```python
PAGE_TITLE = "用已存模型驗證其他資料"
PAGE_INTRO = ("拿一個已保存的品質模型，驗證建模時沒用到的資料：同一條線的別段時間，或別條線。系統照模型保存的做法（切批、每批特徵）"
              "重算這段資料，看三件事：製程指標有沒有超出建模範圍、模型在這段資料上準不準、製程與品質的關係有沒有變。這不會改模型，"
              "也不會產生告警。")
STEP_TITLES = ("① 選模型", "② 選資料", "③ 參數對應與核對", "④ 選時段", "⑤ 驗證這段資料", "⑥ 保存這次驗證")
NO_MODEL_TEXT = "還沒有可以拿來驗證的品質模型：請先在「訓練批次品質模型」的逐步設定建好、驗證並保存模型。"
MODEL_ERRORS = "部分模型檔讀不出來，其他模型仍可使用：{errors}"
MODEL_LIST_FAIL = "模型清單讀不出來（{name}）：請稍後再試；一直這樣請工程師檢查模型資料夾。"                                   # ★
MODEL_OPTION = "{name}｜模型 v{version}｜{line}／{product}／{part}／{item}｜建模時：{verdict}｜{alg}｜保存 {date}"           # ★ alg 白話
MODEL_SUMMARY = "建模用 {n_train} 批（{first}～{last}）、驗證用 {n_valid} 批；建模時的結論：{verdict}。保存人 {by}，{at}。"
NEEDS_TEXT = ("這個模型需要：取樣間隔 {sec:g} 秒；取值方式：{kind}；化驗項目「{item}」（{unit}）；例行時刻用 {tz} 算；製程參數 {n} 個"
              "（各參數的單位見 ③ 的對應表）。")                       # ★ unit 沒記時寫「沒有記單位」
CHANGES_SAVED = ("這個模型保存時的紀錄：看過驗證成績後改設定 {k} 次（驗證當下 {k0} 次）、試過 {d} 組不同設定。這是以建模那份資料為"
                 "單位記的（誰驗證的都算），用來提醒建模時的驗證成績可能偏好看，不是說這個模型改了幾次才得到。")
OLD_ALG_NOTE = ("這個模型用的是較早的計算方法（計算方法第 1 版）：判斷「製程指標有沒有超出建模範圍」的界限，是用建模用的批自己算的，新的"
                "正常批比較容易被標出；要用新的計算方法，請重新建模並驗證。這一版計算方法下，只因「離建模資料太遠」被標出的批，會算進"
                "「製程指標超出建模範圍」，但「製程與品質的關係有沒有變」照常判斷它，兩張卡的批數可能不同。")              # ★ 白話、不寫代碼
BANNER_TITLE = "這是別條線建的模型"
BANNER_TEXT = ("這個模型是用「{model_line}」建的，現在拿來看「{data_line}」的資料。兩條線的設備或儀表不同時，偏移可能來自線的差異，"
               "不一定是製程出問題。")                                                    # 設計 §2.9 第 3 點原文
LABELS_DIFFER = "這份資料的{what}和模型不同（模型：{model}；這份資料：{data}）：請確認拿這個模型來看是合理的。"
LABEL_ZH = {"line": "線別", "product": "產品別", "part": "料號別"}
OVERLAP_SAME_LINE = ("這份資料的機台（{data}）和模型（{model}）不同，但取樣時間對得上建模用的批的 {m} 批裡，有 {k} 批連化驗值都一模一樣："
                     "可能是同一條線（例如重新匯入時改了機台名稱）；這幾批是建模用過的批、會讓成績偏好看，請匯入時用同一個機台名稱，"
                     "或選建模期以後的期間。")                                       # ★ k／m ≥ SAME_LINE_FRAC
OVERLAP_COINCIDENCE = ("取樣時間對得上建模用的批的 {m} 批裡，有 {k} 批化驗值一模一樣；不同的線在同一時刻取樣、化驗值記的位數少時，"
                       "常會碰巧相同，這幾批照算；如果其實是同一條線改了機台名稱、而且重新匯出時化驗值記的位數變少，建模用過的批也會"
                       "落在這裡、照算進成績。")   # ★ 0 < k／m < SAME_LINE_FRAC；2.1 版加後半句（B 第 2 輪建議修 5）
TIME_ONLY_NOTE = ("有 {j} 批的取樣時間對得上建模用的批、但化驗值不同，照算：如果這份資料是重新匯出的（記的位數不同或化驗值改過），這幾批"
                  "其實是建模用過的批，會讓成績偏好看（系統只認化驗值一模一樣的）。")                # ★ 同一台機台、j > 0
LOAD_PROMPT = "請先選資料、按「載入這份資料」。"
MAP_HEAD = ("模型的參數", "這份資料的欄", "建模時的單位", "這份資料的單位", "核對")
MAP_STATUS = {"same": "一致", "differ": "單位不同：不能驗證（系統不換算）", "one_missing": "有一邊沒記單位：請自行確認",
              "both_missing": "兩邊都沒記單位：請自行確認", "none": "沒有對到：請選一欄"}                         # ★
SAMPLE_LINE = "取樣間隔：建模時 {a:g} 秒、這份資料 {b:g} 秒——{v}"            # 一致／不同：不能驗證（系統不重取樣）
KIND_LINE = "取值方式：建模時 {a}、這份資料 {b}——{v}"     # 一致／不同：不能驗證／未記錄，請自行確認（不擋）／兩邊都沒有記錄，請自行確認（不擋）
ITEM_LINE = "化驗項目：建模時「{a}」、這份資料「{b}」{v}"                        # v＝「」或「：請確認是同一種化驗」
LAB_UNIT_LINE = "化驗值的單位：建模時 {a}、這份資料 {b}——{v}"                   # ★ v 用 MAP_STATUS 的同一組字（不同時「不能驗證」）
NO_UNIT = "沒有記單位"   # 2.1 版（B 第 2 輪建議修 2）：句子裡單位沒記時寫這個、表格寫「—」；主畫面不得出現「None」
MAP_HELP = ("同名的參數自動帶入；別條線的點位名稱不同時，請在下拉選這份資料的哪一欄對到模型的參數。參數或化驗值的單位、取樣間隔、取值方式"
            "不同時不能驗證（系統不自動換算）；單位比對時全形半形與多的空白不算不同，大小寫不同算不同。")          # ★
PERIOD_HELP = ("框選要驗證的時段（可以多段），也可以加排除區間；不框＝整份資料。時間照模型的時區 {tz}。綠底＝要驗證的時段、紅底＝排除；"
               "同一台機台時，藍底＝模型建模用的批的期間、橘底＝模型驗證用的批的期間（照批的取樣時間推的，近似）。")      # ★ 由 _ba_draft 寫；tz＝zone_display(…)，不加括號（2.1 版，B 第 2 輪建議修 7）
DRAFT_TEXT = ("這份資料有例行化驗 {routine} 筆：時窗不在選的時段或碰到排除區間 {boxed} 批、停機中取樣 {shutdown} 批、前面沒有例行或"
              "相隔太久 {other} 批，未使用；其餘 {rest} 批的時窗在選的時段內——每個參數的資料夠不夠完整、建模時用過幾批、指標算不出來"
              "幾批，按「驗證這段資料」才算。加測 {extra} 筆未使用。")                                 # ★ 這幾個數和 ⑤ 相同；四項加起來＝例行（2.1 版）
RUN_LABEL = "驗證這段資料"
AUDIT_LABELS_TEXT = "請在 ② 填這份資料的線別、產品別、料號別（各 1～40 字）。"                                  # ★
NO_BATCH_TEXT = ("這段資料切出 0 批可以驗證的批（例行化驗太少、或都不能用，原因見下面的批數）；沒有化驗值時只看製程指標的做法，"
                 "這一版還沒有。")
ALL_USED_TEXT = "這段全是建模用過的批；要驗證沒訓練到的資料，請選建模期之後的期間，或另一份資料版本。"
ALL_VALID_TEXT = ("這次拿來驗證的批全是建模時的驗證批（已考過一次）：這次的成績不是新的驗證；要驗證沒用過的資料，請選驗證期以後的期間，"
                  "或另一份資料版本。")                                                       # ★
COUNTS_TEXT = ("例行化驗 {routine} 筆：拿來驗證 {scored} 批（其中批內含停機或開機穩定期 {not_steady} 批、跨產品 {cross} 批，照算、"
               "結果僅供參考）；建模時用過 {used} 批（不算進驗證）；指標算不出來 {nonfinite} 批；未使用：停機中取樣 {shutdown} 批、製程"
               "資料不完整 {incomplete} 批、不在選的時段或碰到排除區間 {boxed} 批、前面沒有例行或相隔太久 {other} 批；加測 {extra} 筆"
               "未使用。")              # ★ 沒有運轉狀態欄時 not_steady、shutdown 填「—」；沒有產品欄時 cross 填「—」
NO_MODE_NOTE = ("這份資料沒有運轉狀態欄：分不出哪幾批含停機或開機穩定期、哪幾筆是停機中取樣（上面寫「—」）；轉檔時可以用停機參數標出，"
                "之後的停機規則會自動判斷，也可以在 ④ 把停機與開機後的期間框成排除區間。")
NO_PRODUCT_NOTE = "這份資料只有一種產品、或沒有產品欄：分不出跨產品的批（上面寫「—」）。"   # 2.1 版（B 第 2 輪建議修 3）
FEW_SCORED_TEXT = "拿來驗證的只有 {n} 批（少於 {few} 批）：製程指標的結果只能當參考。"                              # ★ n＝scored
FEW_PRED_TEXT = "能評預測成績的有 {m} 批（少於 {few} 批）：預測成績只能當參考。"                                 # ★ m＝audit_holdout.n_valid
SEEN_LINE = "建模時的驗證（後 2 成，{n} 批）：{verdict}"
THIS_LINE = "這次的資料（{m} 批）：{verdict}"
THIS_TOO_FEW = "批數太少，不能判斷"                                         # ★ 設計 6b 的字（第⑧關的「驗證批太少」在這一頁會被誤讀）
THIS_NONE = "這次的資料：沒有可以評預測成績的批（{why}）。"
PRED_HEAD = "這段資料上的預測成績（和兩個最簡單的猜法比；不受建模時的結論影響）"
FIRST_NOTE = "每一段連續的時段（排除區間會把時段切開）的第一批（{times}）在這段資料裡沒有前一批，只當下一批的「前一批化驗值」，不評。"                    # ★ 每一段（2.1 版：段＝合併後的時段扣掉排除區間）
VALID_IN_NOTE = "其中 {v} 批是建模時的驗證批（已考過一次）。"
CROSS_NOTE = "這是別條線的成績。"
PRED_GATE_NOTE = "逐批的預測值照建模時的結論收起：{reason}要看只放在每一批的工程細節，標「建模時沒有證明能預測，只供驗證」。"       # ★ 不套括號
PRED_GATE_TOO_FEW = ("建模時的驗證批只有 {n} 批，還沒證明能預測，所以預測值收起；這段資料的成績見上表。要看只放在每一批的工程細節，"
                     "標「建模時沒有證明能預測，只供驗證」。")                                     # ★ 主代理擇定 6
PRED_WEAK_NOTE = "建模時能預測，但這段資料上預測值不準（{title}）：圖上的預測值只供比對。"   # 2.1 版（B 第 2 輪建議修 4）
G2_GATE_NOTE = "「製程與品質的關係有沒有變」做不做，照建模時的驗證結論（{title}）決定，不看這段資料的成績。"            # ★ title＝VERDICT_TITLE
COVER_TEXT = ("可信範圍：這段資料的 {n} 批裡有 {k} 批的化驗值落在範圍內（{pct}）。範圍是照「蓋住 {target}」算的；時間前後相依時，這個"
              "範圍沒有理論保證。")       # ★ 後面照第⑧關接 bw.COVER_WIDTH 與（預測值收起時）bw.COVER_HIDDEN
ROLE_TEXT = {"used": "建模時用過（不算進驗證）", "valid": "建模時的驗證批（已考過一次）", "gold_excluded": "建模時排除：{reason}",
             "box_excluded": "建模時排除：框選排除", "early": "早於建模期間", "not_steady": "批內含停機或開機穩定期，結果僅供參考",
             "cross_product": "跨產品，結果僅供參考"}
MATCH_TECH = ("建模時用過的比對：同一台機台、取樣時間差不超過 {sec:g} 秒（{k} 個取樣間隔）、化驗值相同；不看資料版本，重新匯入的同一段"
              "資料也認得出來，但化驗值要一模一樣——重新匯出時記的位數不同或化驗值改過，就認不出來、會照算進驗證。")   # ★ 限制寫明
AUDIT_MISSING = "找不到這次驗證的結果：可能同時開了太多份分析、較早的已被釋放。請重新按「驗證這段資料」。"
AUDIT_STALE_TEXT = "驗證之後改了模型、資料、時段、對應或標籤：請重新按「驗證這段資料」，再保存。"                       # ★
DETAIL_FAIL = "這一批的細節讀不出來：{e}"                                                              # ★
SAVE_HELP = "保存這次驗證（模型、這份資料、時段、對應與結果）；之後在「歷史分析」可再看。不會改模型。"
SAVE_BY_TEXT = "請填保存人（姓名或工號，1～40 字）。"
SAVE_FIRST_TEXT = "請先按「驗證這段資料」，再保存。"
SAVE_BUSY_TEXT = "另一個人正在保存，請稍後再按一次"
SAVED_TEXT = "已保存這次驗證：{title}。可到「歷史分析」重新查看。"
AUDIT_LIMITATIONS = ("這是拿已存模型驗證一段資料的紀錄，還沒有接到現場監控。成績只對這段時間成立；每批的統計量看不到批內各參數之間的"
                     "關係（那由連續監控負責）；「化驗值本身有沒有偏」還沒有校準，可能常誤報。")
MODEL_GONE_NOTE = "（這個模型檔目前找不到：可能被移走、或從較舊的備份還原過）"
DETAIL_ROLE = "這一批的標示：{text}"
SAVED_DETAIL_NOTE = "逐批的細節只在剛驗證完的畫面上看得到（歷史分析只存數字）。"
```

**快取**：`_MODELS = bw._Lru(4, store.MODEL_GONE_TEXT)`（`model_id` → (report, payload)；`_model(folder, model_id)` 找不到就 `store.read_model` 重讀放回）；`_RESULTS = bw._Lru(4, AUDIT_MISSING)`。

**純函式**（簽名與第一版相同的只寫改了什麼）：

- `model_options(folder)`：`alg`＝`bw.algorithm_short(…)`（白話）。
- `model_view(report)`：`NEEDS_TEXT` 的 `unit` 沒記時寫「沒有記單位」（`NO_UNIT`）、`kind` 用 `kind_words`（2.1 版：不印「None」）；`OLD_ALG_NOTE`（白話）用 `wb.notice("較早的計算方法", …, "warning")`；工程細節才放 `bw.ALGORITHM_LINE.format(text=bw.algorithm_text(alg))`。
- `mapping_view(recipe, source, mapping)`：核對欄用 `audit.unit_status` 與 `MAP_STATUS`（`mapping[p]` 是 None →「沒有對到」）；另三行照舊、加 `LAB_UNIT_LINE`（`audit.unit_status(recipe.data["unit"], source.unit)`）；`KIND_LINE` 兩邊都沒記時寫「兩邊都沒有記錄，請自行確認（不擋）」、取值方式用 `kind_words`；單位沒記時表格的單位欄寫「—」、`LAB_UNIT_LINE` 的 a／b 寫 `NO_UNIT`（2.1 版，B 第 2 輪建議修 2）。
- `kind_words(value_kind, stamp, stamp_recorded)`（2.1 版）：`stamp_recorded` 假 →「未記錄」；`value_kind` 是 None → 只寫時間標記（`deploy.data_workspace.TIME_STAMP_AT` 有的寫「時間標在…」，`instant` 寫「當時值」）；其他照 `rc._kind_text`。
- `draft_lines(res, *, has_mode)`：④ 的 `DRAFT_TEXT`（`boxed`＝`outside_intervals`＋`in_excluded`、`shutdown`＝`sampled_in_shutdown`〔沒有模式欄時「—」〕、`other`＝`no_previous`＋`gap_too_long`、`rest`＝`summary.n_routine` − boxed − shutdown − other——**不是** `usable`＋`not_steady`＋`cross_product`：不選參數時 `lab_batches` 仍用列數判資料不完整〔`lab_batches.py:1166`〕，那幾批也在「其餘」裡（2.1 版，B 第 2 輪必修 1）；`routine`＝`summary.n_routine`，句子開頭寫「這份資料有例行化驗」）＋`recipe_warnings` 裡 `timezone_differs` 的原文。
- `run_audit(folder, model_id, q, mapping, intervals, labels)`、`audit_view(res, *, model_current, saved=False)`、`audit_choices(res)`、`audit_detail(res, i, model)`、`save_audit(folder, tok, *, by, title, current)`、`audit_report(res, *, audit_id, by, title)`、`audit_report_view(report)`、`default_title(res)`、`settings_key(model_id, q, mapping, intervals, labels)`（下面）。

**`run_audit` 的步驟**（每一步失敗都是白話 `ValueError`）：

1. `model_id` 是空的 →「請先選模型。」；`labels` 三格不過 `bw.labels_ok` → `AUDIT_LABELS_TEXT`（A 必修 10）；`report, payload = _model(folder, model_id)`；`recipe = rc.recipe_from_dict(report["recipe"])`；`m, cols, gx, gy = payload["model"]`。`q` 是空的 → `LOAD_PROMPT`。
2. `raw = bw.lab_source_for(q)`；`audit.check_lab_unit(recipe.data["unit"], raw.unit)`；`src = audit.mapped_source(raw, mapping, recipe)`。
3. `modeling, excluded = bw._boxes(intervals)`；`res = rc.apply_recipe(src, recipe, modeling=modeling, excluded=excluded, keep=lb.KEEPABLE)`（和建模同一段程式；取樣間隔、取值方式、缺參數由 `_compatibility` 擋）。
4. `br = res["batch_rows"]`；`kept = br[br["batch"].notna()].sort_values("batch")`。`same = str(src.machine) == str(recipe.data["machine"])`。**建模時排除區間那一次**：`same` 而且 `recipe.intervals["excluded"]` 不是空的 → `rx = rc.apply_recipe(src, rc.build_recipe(src, recipe.batch_rule, (), modeling=None, excluded=recipe.intervals["excluded"]), keep=lb.KEEPABLE)`，`hit = {sample_id，其 reasons 含 "in_excluded"}`；否則 `hit = set()`；`in_model_excluded = [sid in hit for sid in kept["sample_id"]]`。`side = audit.model_side(recipe, gy)`；`r = audit.roles(kept, side, machine=src.machine, in_model_excluded=in_model_excluded)`。
5. `X = res["xs"][cols].to_numpy(dtype=float)`；`finite`；`used`；`scored`（不是 used 而且 finite，依時間）、`nonfinite`。`kept` 是 0 批 → `AuditEmpty(NO_BATCH_TEXT＋批數那一句)`；`scored` 0 批而且有 used → `AuditEmpty(ALL_USED_TEXT＋…)`；`scored` 0 批而且沒有 used → `AuditEmpty`（「這段資料每一批都有指標算不出來…」＋…）。
6. `sc = score_batches(m, X[scored])`；`flags = [bw.process_flags(b, sc["summary"]) …]`；`x_out`、`y_out`；`valid_flagged = bw.flag_summary(flags, sc["batches"], sc["summary"], scored_ids, scored_local)`。
7. **這段資料上的預測成績**：`period_of = audit.segments_of(kept["window_end"], modeling, excluded)`（2.1 版：不用 `kept["interval"]`）；`parts = audit.holdout_parts(res["batch_ids"], scored_ids, recipe.split["train_ids"], period_of=period_of)`；`try: seq = fs.holdout_sequence(…parts…)`，`ValueError` → `audit_holdout = None`、`audit_skip = "每一段時段只有 1 批可以評，沒有前一批"`；`y_seq`＝`gy` 接 `res["y"]`；`yhat`＝`evaluated_ids` 那幾批的 `yhat`；`audit_holdout = fs.holdout_skill(y_seq, seq["eval_idx"], seq["mean_idx"], yhat)`——不看建模時的結論。
8. 可信範圍：`coverage = fs.band_coverage(y_scored, lo, hi, y_ref=gy)`＋`reason`。
9. G1：`gy` 有限值 ≥ `DEFAULT.g1_min_golden` 時 `YHistoryMonitor().fit(gy).score(y_scored)`；否則 `unavailable`。
10. **依建模時的結論收起**：`saved = report["results"]["holdout"]`；G2：`saved["verdict"]["do_g2"]` → `fit_residual_monitor(m, gx, gy)`＋`score_residuals(rm, m, X_scored, y_scored)`；否則 `{"skipped": "too_few" if saved["verdict"]["status"] == "too_few" else "not_mean"}`。預測值看 `saved["verdict"]["show_prediction"]`；建模時 too_few 也一樣不顯示（主代理擇定 6）。
11. 標示與批數：每個 scored 批的標示（role、reason、early、`not_steady`／`cross_product`）；`counts`（`COUNTS_TEXT` 的欄位，沒有欄時 None→畫「—」）；`has_mode`＝`raw.has_mode_column`、`has_product`＝產品欄有兩種以上值（只有一種時也分不出跨產品，照「—」）；`n_valid_in`；`all_valid`＝scored 全部 role 是 valid。
12. 跨線：`cross_line = {"machine_differs": not same, "model_machine", "data_machine", "labels_differ"（三格和模型 labels 用 `store._norm` 比）, "time_matched": r["time_matched"], "same_values": r["same_values"], "time_only": r["time_only"]}`。
13. 私有鍵（A 必修 10）：`_labels`（三格去頭尾空白）、`_mapping`、`_period`＝`rc.normalize_intervals(modeling, excluded)`、`_data`＝`rc.build_recipe(raw, recipe.batch_rule, ()).data`（鍵＝配方的 `data`）、`_model`＝`{"model_id", "name", "version", "label_key", "labels", "algorithm", "model_sha256", "validation_current": report["validation"]["current"], "n_train": report["results"]["n_train"], "n_valid": saved["n_valid"]}`、`_settings`＝`settings_key(model_id, q, mapping, intervals, labels)`（sha256；模型、`q` 的 name／machine／item、排序後的對應、正規化的時段、去空白的三格）、`_model_id`、`_recipe`、`_xstar`、`_saved`。放進 `_RESULTS`；回 `(tok, res_out)`。

| `res_out` 的鍵（JSON 安全；存進報告的 `results`） | 內容 |
|---|---|
| `kind` | `"lab_audit"`（`store.AUDIT_RESULT_KIND`） |
| `sample_ids`、`sample_local`、`y`、`x_out`、`y_out`、`flags`、`batches`、`summary` | 拿來驗證的批（scored，依時間）與 `score_batches` 的輸出 |
| `holdout`、`model_info`、`n_train` | **模型保存時的**（照抄；決定預測值收不收、G2 做不做、卡 1 與卡 2 的建模時批數） |
| `audit_holdout`、`audit_skip`、`first_skipped`、`first_local` | 這段資料上的預測成績（或 None 與原因）；每一段時段第一批的批號與當地時間（list） |
| `coverage`、`g1`、`y_monitor`、`valid_flagged`、`rbc_clear` | 第 6、8～10 步 |
| `roles`、`role_reasons`、`early` | 每個 scored 批的標示 |
| `counts`、`has_mode`、`has_product`、`n_valid_in`、`all_valid` | 第 11 步 |
| `skipped_nonfinite`、`skipped_local` | 第 5 步 |
| `cross_line` | 第 12 步 |
| `recipe_warnings` | `res["recipe_warnings"]` 原文 |
| `unit`、`clock`、`tz`、`item`、`machine`、`title`、`audited_at`、`fingerprint` | 同第⑧關的意思（`tz`＝模型規則的時區） |
| `_labels`、`_mapping`、`_period`、`_data`、`_model`、`_settings`、`_model_id`、`_recipe`、`_xstar`、`_saved` | 私有（不存進 `results`；`audit_report` 從前五個組 §4.1 的頂層，`_settings` 給保存時核對） |

**畫面**（`audit_view`，由上而下）：

1. `SEEN_LINE`（`n`＝`holdout.n_valid`、`verdict`＝`bw.verdict_title(model_current)`）、`THIS_LINE`（`audit_holdout.verdict.status` 是 too_few 時 `verdict`＝`THIS_TOO_FEW`，否則 `bw.verdict_title({"status", "model", "min_r2"})`）或 `THIS_NONE`；`audit_holdout.verdict.few` 時 `FEW_PRED_TEXT`（`few`＝`valid_few`）。
2. `COUNTS_TEXT`；`has_mode` 假 → `NO_MODE_NOTE`、`has_product` 假 → `NO_PRODUCT_NOTE`；scored < `DEFAULT.batch_valid_min` → `wb.notice("請留意", FEW_SCORED_TEXT, "warning")`；`all_valid` → `wb.notice("請留意", ALL_VALID_TEXT, "warning")`。
3. 跨線：`labels_differ` 每一項一句 `LABELS_DIFFER`；`machine_differs` 而且 `same_values > 0`：`same_values ÷ time_matched ≥ SAME_LINE_FRAC` → `wb.notice("請留意", OVERLAP_SAME_LINE, "warning")`，否則 `OVERLAP_COINCIDENCE`；同一台機台而且 `time_only > 0` → `wb.notice("請留意", TIME_ONLY_NOTE, "warning")`。
4. **6b**：`html.H4(PRED_HEAD)`；`audit_holdout` 是 None 時只寫 `THIS_NONE`，**不畫數字表**；否則 `bw._numbers_table({"holdout": audit_holdout, "unit": res["unit"]})`、`bw.COMPARE_TEXT`（新 `_vs`）、`bw.R2_HELP`、`FIRST_NOTE`（`first_local` 非空）、`VALID_IN_NOTE`（`n_valid_in` > 0）、`CROSS_NOTE`（跨線）；可信範圍 `COVER_TEXT`（`_pct_fine`）＋`bw.COVER_WIDTH`（`width_over_sd` 不是 None）＋`bw.COVER_HIDDEN`（建模時 `show_prediction` 為假），不可用時照第⑧關的 `COVER_FEW`／`COVER_FOLDS`（B 必修 6）。
5. 建模時 `show_prediction` 為假：too_few → `PRED_GATE_TOO_FEW`（`n`＝`holdout.n_valid`），其他 → `PRED_GATE_NOTE`（`reason`＝`bw._pred_text(saved verdict)` 去掉「預測值：不顯示——」）；`G2_GATE_NOTE`（`title`＝`bw.VERDICT_TITLE[saved status]`，不帶 R²）。
6. `bw.lab_result_cards(res, {"current": model_current}, audit=True)`。
7. 圖（剛驗證完時 `ba-graph`）：`bw.lab_validation_figure(res, audit=True)`；建模時 `show_prediction` 為真、這段資料的結論是 none／below_last／below_mean 時，圖旁加 `PRED_WEAK_NOTE`（`title`＝`bw.VERDICT_TITLE[這段資料的 status]`；2.1 版）。
8. 工程細節：`MATCH_TECH`、`recipe_warnings` 原文、`bw.ALGORITHM_LINE`（代碼在這裡）、`skipped_nonfinite` 的時間。**主畫面（Details 以外）不得出現**用語段落列的詞（T-W3c-11、T-W3c-14），也不得有括號套括號（T-W3c-11 用既有 `_paren_depth`）。

**版面**：同第一版（全部元件在初始畫面裡），改兩處：④ 的 `PERIOD_HELP` 改成 `html.Div(id="ba-period-help", className="pg-help")`（由 `_ba_draft` 寫，含時區）；起訖格的 placeholder 寫「起：YYYY-MM-DD HH:MM（圖上的時間）」「迄：…（不含）」。

**callback**（`register(app, *, folder)`；`FOLDER` 模組變數、呼叫時才讀；重新掛上的按鈕〔值 0〕不是點擊）：

| 函式 | Input／State → Output | 行為 |
|---|---|---|
| `_ba_models` | In `screen.data`；St `ba-model.value` → `ba-model.options`、`.value`、`ba-model-msg.children` | `screen != "batchaudit"` → no_update；`model_options(FOLDER)`；**`OSError` → `MODEL_LIST_FAIL`**（檔名或錯誤種類）；沒有模型 → `NO_MODEL_TEXT`；有 errors → `MODEL_ERRORS` |
| `_ba_model_info` | In `ba-model.value` → `ba-model-info.children` | `model_view`（只讀 `report.json`）；`ValueError` → 紅字 |
| `_ba_labels` ★ | In `ba-model.value`、`ba-q.data`；St `ba-line`、`ba-product`、`ba-part`、`ba-labels-auto.data` → `ba-line.value`、`ba-product.value`、`ba-part.value`、`ba-labels-auto.data` | 預設：沒有模型 → no_update；`ba-q` 還沒載入或機台和模型同 → 模型的三格；機台不同 → 線別＝`q["machine"]`、其餘模型的。每一格是空的或等於 `ba-labels-auto` 記的上一次自動值 → 換成預設；**使用者改過的不蓋**；`ba-labels-auto` 記這次的預設（A 必修 9＝B 必修 1） |
| `_ba_sources` | In `screen.data`；St `ba-dataset.value`（2.1 版）→ `ba-dataset.options`、`.value` | `bw.source_options()`、`bw.choose_source(options, 目前的值)`（不帶目前的值，每次進頁都會重設、和已載入的資料不一致） |
| `_ba_choices` | In `ba-dataset.value`；St `ba-model.value` → 機台、化驗項目的選項與值、`ba-source-note.children` | `bw.source_choices`；有和模型同名的化驗項目就預設它 |
| `_ba_load` ★ | In `ba-load.n_clicks`；St `ba-dataset`、`ba-machine`、`ba-item` → `ba-q.data`、`ba-load-msg.children` | `bw.load_source`；**不寫橫幅、不畫對應表** |
| `_ba_map_table` ★ | In `ba-q.data`、`ba-model.value` → `ba-map-table.children` | `mapping_view(recipe, bw.lab_source_for(q), audit.default_mapping(…))`；**換模型也重畫**（A 建議修）；缺一邊 → 空 |
| `_ba_banner` ★ | In `ba-line.value`、`ba-q.data`、`ba-model.value` → `ba-banner.children` | **唯一寫橫幅的 callback**：機台不同 → `wb.notice(BANNER_TITLE, BANNER_TEXT(model_line＝模型 labels.line, data_line＝`ba-line` 的值，空時用機台名稱), "warning")`；同一台或缺一邊 → 空 |
| `_ba_box`、`_ba_intervals` | 照精靈的 `_bw_box`、`_bw_intervals`；`_ba_intervals` 多 St `ba-model.value`，起訖用**模型規則的時區**解讀（`bo.to_utc_iso(…, recipe.batch_rule.timezone)`） | 「已加入要驗證的時段。」 |
| `_ba_draft` ★ | In `ba-q.data`、`ba-intervals.data`、`ba-model.value`（**不聽 `ba-map`**）→ `ba-overview.figure`、`ba-interval-list.children`、`ba-draft-summary.children`、`ba-period-help.children` | `res = rc.apply_recipe(raw, rc.build_recipe(raw, recipe.batch_rule, (), modeling=…, excluded=…), keep=lb.KEEPABLE)`（不選參數、和對應無關）；`bo.overview_figure(raw, res, 前 4 個參數〔先用同名的，沒有就這份資料的前 4 欄〕, {**intervals, **(同一台機台時 audit.model_periods(recipe))}, audit=True)`；`bo.interval_items(…, modeling_name="要驗證的時段")`；`draft_lines(res, has_mode=raw.has_mode_column)`；`PERIOD_HELP.format(tz=zone_display(recipe.batch_rule.timezone))`（2.1 版） |
| `_ba_run` | In `ba-run.n_clicks`；St `ba-model`、`ba-q`、`{"type": "ba-map", "param": ALL}.value`、`.id`、`ba-intervals`、`ba-line`、`ba-product`、`ba-part` → `ba-token.data`、`ba-out.children`；`running=wb.busy_controls("audit")` | `run_audit` → `(tok, audit_view(res, model_current=…))`；`AuditEmpty` → `(None, wb.notice("這段資料不能驗證", str(e), "warning"))`；其他 `ValueError`／`CacheMiss` → `(None, 紅字)` |
| `_ba_graph` | In `ba-token.data` → `ba-graph.figure`、`ba-inspect.options`、`.value` | `bw.lab_validation_figure(res, audit=True)`、`audit_choices` |
| `_ba_detail` | In `ba-graph.clickData`、`ba-inspect.value`；St `ba-token.data` → `ba-detail.children` | `audit_detail(res, i, _model(FOLDER, res["_model_id"])[1]["model"])`（`lab_batch_detail(…, model=…, audit=True)`）；**`ValueError`／`CacheMiss` → `DETAIL_FAIL`**（A 建議修） |
| `_ba_save` ★ | In `ba-save.n_clicks`；St `ba-token`、`ba-save-by`、`ba-title`、`ba-model`、`ba-q`、對應的值與 id、`ba-intervals`、`ba-line`、`ba-product`、`ba-part` → `ba-save-msg.children`；`running=wb.busy_controls("save_audit")` | `ba-token` 是 None → `SAVE_FIRST_TEXT`；`save_audit(FOLDER, tok, by=…, title=…, current=settings_key(…))`：`res["_settings"] != current` → `AUDIT_STALE_TEXT`（A 必修 10）；成功 → `SAVED_TEXT`；錯誤 → 紅字 |

**`save_audit`、`audit_report`、`default_title`、`audit_report_view`**：
- `default_title(res)`＝「{模型名稱}｜{資料標題或資料集名}·{機台}｜{拿來驗證的第一批～最後一批的當地日期}」（**不加「驗證｜」**：清單會加，B 建議修 10＝A 建議修），超過 100 字截掉。
- `save_audit`：檢查 `by`、`title`、`res["_settings"] == current`；同第一版的 dedup 與鎖；`build` 呼叫 `audit_report`；`LockBusy` → `SAVE_BUSY_TEXT`；其他 `OSError` → `archive.SAVE_RETRY_TEXT`；`store.save_audit` 的 `ValueError`（寫檔前檢查不過）照原樣顯示。
- `audit_report_view(report)`：H3 `title`；`wb.notice("驗證紀錄的用途與限制", …)`；模型那一行（名稱、模型 v{n}、`bw.algorithm_short`；`FOLDER` 不是 None 而且 `store.archive_path(FOLDER, model_id)` 不存在 → 接 `MODEL_GONE_NOTE`；`FOLDER` 是 None 時不查、不寫）；資料那一行、三格標籤；第 3 步的跨線提醒（用存下的 `cross_line`：**`same_values` 與 `time_only` 的提醒照樣顯示**，A 建議修）；`audit_view(report["results"], model_current=report["model"]["validation_current"], saved=True)`；`SAVED_DETAIL_NOTE`。

### 3.6 `frontend/batch_analysis.py`

- `read_report`：`sv == 2` 時 `kind == KIND_MODEL` → 照舊；`kind == KIND_AUDIT` → `store.check_audit_report`（未知的 `results.kind` 由它寫「不認得這種驗證紀錄」）；其他 kind → 照舊 `UNKNOWN_KIND_TEXT`。
- `list_reports`：v2 依 kind 查欄位（`batch_model` 照舊；`batch_audit` 查 `created_at`、`title`、`model["model_id"]`）。
- `report_view`：`batch_audit` → 函式內 import `batch_audit`（避免互相 import）→ `audit_report_view`。
- `load_analysis`：`batch_audit` → `ValueError("驗證紀錄沒有模型檔可以載入。")`。
- `model_report_view`：標題 `f"{labels['name']}（模型 v{report['version']}）"`，下一行 `bw.algorithm_short(recipe['model']['algorithm'])`（白話）。
- `LEGACY_NOTE`、`LEGACY_TAG` 的「不能拿來審查其他資料」→「不能拿來驗證其他資料」（B 建議修 12）。

### 3.7 `frontend/batch_onboarding.py::_batch_history`

- v2 而且 `kind == "batch_model"`：`f"{name} · 模型 v{version} · {bw.algorithm_short(r['recipe']['model']['algorithm'])} · {_local_date(created_at)}"`；v2 而且 `kind == "batch_audit"`：`f"驗證｜{r['title']} · {_local_date(r['created_at'])}"`；其他照 v1。
- 剛保存的訊息判斷 `just.get("kind") == "batch_model"`（不只看 `schema_version`；A 建議修）。

### 3.8 `frontend/demo_app.py`、`frontend/workbench.py`、`frontend/assets/workbench.css`

同第一版：新畫面 `scr-batchaudit`、`_route` 的 `nav-batchaudit`、`_show_screen`、「歷史分析」工具卡（字「用已存模型驗證其他資料」）、`_bat.register(app, folder=…)`；`PARENTS`、`TITLES`、`URL_PAGES` 加 `batchaudit`；`BUSY_OPERATIONS`／`BUSY_LABELS` 加 `audit`、`save_audit`；`PREFILL_STATIC` 加 `ba-save-by`；`COMPOSITE_CONTROLS` 加 `ba-model`、`ba-dataset`、`ba-item`、`ba-inspect`；CSS `#ba-banner{position:sticky;top:0;z-index:20}`。

### 3.9 型別與收尾

- `mypy` 淨新增 0。
- `audit.py` 不 import `frontend`、不呼叫 T-W3a-24 的五個函式、不用 `merge_asof`（T-W3c-5 用 AST 掃 import；T-W3a-24、T-OUT-9 照舊守後兩件）。

## 4. 資料格式

### 4.1 審查報告 `report.json`（`schema_version=2`，`kind="batch_audit"`；`MODELS_DIR/batch_analyses/<audit_id>.zip`，只有這一個成員）

```json
{
  "schema_version": 2, "kind": "batch_audit", "id": "<32 hex>", "audit_id": "<同 id>",
  "title": "L1／A／P-1／純度／2025-01-02～2025-03-21｜可預測 0·L2｜2025-03-22～2025-04-30",
  "status": "historical_analysis", "published": false, "limitations": "<AUDIT_LIMITATIONS>",
  "created_at": "<UTC ISO>", "created_by": "王小明",
  "model": {"model_id": "<32 hex>", "name": "…", "version": 3, "label_key": "l1\u001fa\u001fp-1\u001f純度",
            "labels": {<模型的 labels>}, "algorithm": "batch-avm-v2", "model_sha256": "<64 hex>",
            "validation_current": {<模型的 validation.current>}, "n_train": 64, "n_valid": 15},
  "data": {<配方 data 的同一組鍵：kind、dataset、snapshot_id、data_sha256、title、machine、item、unit、sample_seconds、timezone、
            value_kind、value_kind_confirmed、stamp、stamp_recorded、time_source、has_mode_column>},
  "labels": {"line": "L2", "product": "A", "part": "P-1"},
  "cross_line": {"machine_differs": true, "model_machine": "L1", "data_machine": "L2", "labels_differ": ["line"],
                 "time_matched": 0, "same_values": 0, "time_only": 0},
  "mapping": {"P01": "Q01", "P02": "Q02", "P03": "Q03"},
  "period": {"modeling": [["<UTC ISO>", "<UTC ISO>"]], "excluded": []},
  "results": {<res_out 不以 _ 開頭的鍵（§3.5 的表）；kind＝"lab_audit">}
}
```

- 頂層 `model`、`data`、`labels`、`mapping`、`period` 來自 `res_out` 的 `_model`、`_data`、`_labels`、`_mapping`、`_period`；`cross_line` 來自 `results.cross_line`（同一份）。
- 全部經 `archive.json_safe` 再 `json.dumps(allow_nan=False)`；寫檔前 JSON 來回後 `check_audit_report`。
- `results.holdout`＝模型保存時的第⑧關成績；這段資料的在 `results.audit_holdout`。

### 4.2 新舊程式互讀

| 誰讀誰 | 結果 |
|---|---|
| `dfba520` 讀審查報告 | 停下並寫「這一版程式不認得這種分析檔（batch_audit）。」；清單其他照常；不影響取號（`s1`、A `e1`）。 |
| 新程式讀 v1、v2 模型 | `read_model` 核對後照模型自己的算法算；較早的計算方法加白話說明。 |
| 新程式讀審查報告、模型被刪了 | 照樣打開，模型那一行接 `MODEL_GONE_NOTE`。 |
| 新程式讀之後的程式存的別種驗證（`results.kind` 不是 `lab_audit`） | 「這一版程式不認得這種驗證紀錄（{kind}）。」 |
| 新程式讀格式 3 | 照既有 `NEWER_TEXT`；`list_models` 不列格式 3 的模型（§10）。 |
| `storage` | 審查報告算進「已存批次分析 N 個檔案」、會進備份。 |

### 4.3 不得改的字串

`kind` 值 `batch_audit`；`results.kind` 值 `lab_audit`；§4.1 的頂層鍵與 `model`、`cross_line`、`labels`、`period` 的鍵；`audit.ROLES` 的值與 `early`；`TOL_INTERVALS = 1`、`VALUE_RTOL`、`VALUE_ATOL`；`unit_key` 的規則（NFKC、空白、不 casefold）；`sample_time_ns` 讀的批號格式；網址頁值 `batchaudit`；被測試或其他程式讀的元件 id（`ba-model`、`ba-dataset`、`ba-machine`、`ba-item`、`ba-line`、`ba-product`、`ba-part`、`ba-load`、`ba-run`、`ba-token`、`ba-save`、`ba-save-by`、`ba-banner`、`ba-labels-auto`、`nav-batchaudit`、`{"type": "ba-map", "param": …}`）；忙碌 op `audit`、`save_audit`。照舊不得改：W3b §4.7、P2-B1 §4.6、W3a §4.10。

## 5. 測試計畫

### 5.0 規則

- 照 `batch_protocol.md`：先寫測試、在 `dfba520` 上確認紅在預期原因；只跑受影響的測試，commit 前主代理跑一次全套。新模組用 `importlib.import_module` 取。
- **新測試檔 `tests/test_batch_audit.py`**。要走精靈建模與保存的，照既有寫法 `import test_batch_wizard_lab as wl`（和 `import lab_fixtures as fx` 同一種：`tests/` 在 `sys.path` 上，pytest 已載入的同一個模組；不用 `from tests.…`，那會載入第二份——A 判可以不修，§10），用 `wl.pred_root`、`wl.val_logs`（在本檔 `pred_root = wl.pred_root` 這樣掛上夾具）、`wl._predictable_version`、`wl._direct_model`、`wl._validate`、`wl._screen`、`wl._finish`、`wl._to_folder`、`wl._text`、`wl._walk`、`wl._outside_details`、`wl._paren_depth`。
- **`wl._predictable_version` 加可選參數**（預設逐位不變；既有測試照舊綠）：`tweak=None`（化驗值算完、放化驗之前改格點：改名、某幾天某參數歸 0、某天起換產品、拿掉模式欄）與 `tweak_lab=None`（改化驗的當地分鐘與數值：整體晚幾分鐘、四捨五入到幾位、只留前幾筆）；另加 `machine='L1'`（`fx.process_grid(machine=…)`）、`units=None`／`lab=None`／`mode_column='模式'`（給了 `units` 時照 `fx.snapshot_mapping`＋`DataWorkspace` 的三行自己建，補上單位；`fx.UNITS` 沒有 Q 開頭的鍵）。
- 存檔寫 `tmp_path / 'batch_analyses'`；審查頁的 `FOLDER` 用 `monkeypatch.setattr(bat, 'FOLDER', …)`。
- **可預測夾具用 p=10（另加 p=40 走 PLS）**：p=30、120 批時 GPR 退化（`s2`、B E1）。
- **不寫重複的測試**：每條寫和既有哪條不同；`process_flags`、`g2_status`（精靈那一支）、`skill_verdict`、`holdout_sequence`、`band_coverage`、`deviation_rank`、`next_version` 不算審查報告（T-W3b-6）既有測試已鎖，本檔只測審查頁有沒有用對。

### 5.1 新測試（21 條；第二版新增 T-W3c-17～20，改寫 1～15 的多條；2.1 版新增 T-W3c-21，補 T-W3c-3、-9、-11、-17、-20）

| # | 測試（`tests/test_batch_audit.py::`） | 情境 | 斷言 | WHY | `dfba520` |
|---|---|---|---|---|---|
| T-W3c-1 | `test_line_like_model_on_segment_b_never_claims_predictive_power` | `fx.line_like_batches(s)`（n=300、p=60），s＝0～19；模型的資料＝前 150 批（建 120、驗 30），審查後 150 批：`score_batches`→`audit.holdout_parts`→`fs.holdout_sequence`→`fs.holdout_skill` | 20 個種子 `show_prediction` 假、`status` ∈ {none, below_last}；`n_valid == 149`；建模時都不是 skill／some_skill、成績照樣算出來 | 設計 6b：只認得段的模型在 B 段沒有預測力，畫面不能說有。走 `run_audit` 的版本在 T-W3c-17（收起規則的變異在那裡抓）。`s2`、A 實測 none 19、below_last 1 | 紅（`audit` 不存在） |
| T-W3c-2 | `test_predictable_model_on_a_later_period_beats_both_baselines` | `fx.predictable_batches(s, p=10)` 與 `p=40`（PLS），s＝0～19；同上切法 | 兩組各 20 個種子 `status == "skill"`、兩個基準都贏 | 真的有關時要說得出「有預測力」；p=40 守 PLS 那一條路（B 建議修 9：20／20、0.3 秒） | 紅 |
| T-W3c-3 | `test_first_batch_of_every_period_is_not_scored_against_a_stale_previous_batch` | (a) 手排一段：建模 5 批 y＝0；這段 a1～a4＝[10,10,11,12]；(b) 兩段：a1～a3＝[10,10.5,11]、b1～b3＝[30,30.5,31]，`period_of`＝[0,0,0,1,1,1]；(c)、(d) `audit.segments_of`（2.1 版）：(c) 兩個相接的框 [D1, D2)、[D2, D3)；(d) 一個框 [D1, D3)、中間排除 [E1, E2) | (a) `first_skipped == ["a1"]`、前一批猜 [10,10,11]、全期平均猜 [0,0,0]；`skip_first=False` 時 a1 的前一批是 0；(b) `first_skipped == ["a1","b1"]`、評 a2、a3、b2、b3，前一批猜 [10,10.5,30,30.5]（b2 的前一批是 b1，不是 a3）（`s8` 實測）；(c) 兩個框裡的批是同一段（只拿掉第一批）；(d) 排除區間前後的批是不同段 | Q1 (b)：建模用的最後一批、或上一段的最後一批，常在幾十批以前；化驗值前後相關時基準被拉差、偏袒模型（`s3`；B：兩段各 15 批時只拿掉整段第一批仍 13.2% 的機會 ≥ +10%） | 紅 |
| T-W3c-4 | `test_used_in_model_matches_machine_time_within_one_interval_and_value` | **用 `audit.model_side(SimpleNamespace(data=…, split=…, gold=…), y)` 建 side**（取樣間隔 600 秒；建模 3 批、驗證 1 批、Gold 排除 1 批〔`outlier`〕），9 列 `rows`，`in_model_excluded` 只有第 (h) 列是真 | (a) 同時同值 → used；(b) 晚 600 秒同值 → used；(c) 晚 1200 秒 → 不是；(d) 同時不同值 → 不是 used；(e) 機台 L2 同時同值 → role None；(f) → valid；(g) → gold_excluded、`outlier`；(h) → box_excluded；(i) → `early`；同時符合 used 與 box_excluded 取 used；`time_matched`、`same_values`、`time_only` 照手算（機台 L1 那一組：3、2、1；L2：同值的批照數） | 設計計算第 3 點：容許差要經 `TOL_INTERVALS`（手寫 dict 的 side 測不到 M7、M8，A 必修 3：`m_t4b` 實測）；不比值、不比機台都會把別的批當成用過 | 紅 |
| T-W3c-5 | `test_mapping_renames_columns_and_compares_units_before_apply_recipe` | `fx.direct_source`（欄 A、B）＋配方參數 P01、P02 | 改名後 `x_columns`、單位跟著換；恆等對應回同一個物件；缺、重複、不存在各自的字；**單位**：模型 `t/h`、資料 ` t/h ` → 通過、改名後單位是 `t/h`、`apply_recipe` 不擋；`℃` 對 `°C` 通過；`mS` 對 `MS` → 擋、字含「模型的「P01」（建模時 mS）對到這份資料的「A」（MS）」；一邊沒記 → 通過；`check_lab_unit('%', 'ppm')` 擋、`('%', '％')` 不擋、`(None, '%')` 不擋；改名後 `apply_recipe` 的 X* 和原名逐位相同；**用 AST 掃 `audit.py` 的 import**（照 `tests/test_batch_avm_isolation.py::_imports_resolved`）沒有 `frontend`（A 必修 8：原始碼字串比對會被模組說明本身弄紅） | Q2、主代理擇定 4、5：別條線點位名稱不同；單位不同不能默默照算，但全形半形與空白不算不同、大小寫要算不同；擋下時要說得出是這份資料的哪一欄 | 紅 |
| T-W3c-6 | `test_audit_reports_are_saved_report_only_and_read_back_by_kind` | `store.save_audit` 寫一份；另放 v2 模型、v1 | 壓縮檔只有 `report.json`；`read_report` 認得 `batch_audit`；`list_reports` 列出審查報告與模型、v1 照舊；同一個 id 再存 →「不覆蓋」；`check_audit_report` 對缺 `model.model_id`、缺 `model.validation_current`、`cross_line` 不是 dict、標籤 0 字各丟 `AUDIT_TEXT`；`results.kind == "lab_audit_v9"` → `AUDIT_KIND_TEXT`；**`build` 回不合格的報告 → `AUDIT_BUILD_TEXT`、資料夾裡沒有 `.zip` 也沒有 `.tmp`**；`load_analysis` 對審查報告寫「沒有模型檔可以載入」。（「`next_version` 不算審查報告」由既有 T-W3b-6 守、「別的 kind 不認得」由 §6 第 1 條守，不重複） | 審查報告和模型放在同一個資料夾：認錯 kind 會讓歷史分析整頁讀不出；寫檔前不確認讀得回來，存下的檔下次打不開；檢查失敗留下半個檔會被清單當成壞檔 | 紅 |
| T-W3c-7 | `test_model_list_reads_json_only_and_read_model_refuses_mismatched_or_broken_files` | 用 `wl._direct_model`＋`wl._validate`＋`wl._finish` 存一個 v2 模型；放 v1、審查報告、壞的 v2 模型 | `list_models` 只回那個 v2 模型、errors 一筆；`joblib.load` 換成丟例外的版本時 `list_models` 照樣成功；`read_model` 回 (report, payload)；改 `algorithm_`／特徵欄少一個／`gy` 少一筆（各自重存、sha256 一起改）→ `MODEL_MISMATCH_TEXT` 依序含「計算方法」「指標」「建模用的批數」；`model.joblib` 換成不是 joblib 的位元組（sha256 一起改）→ `MODEL_BROKEN_TEXT`（是 `ValueError`）；刪掉檔 → `MODEL_GONE_TEXT` | P2-B1 §4.5：清單不 unpickle；載入後算法、指標、批數要和配方一致；壞檔要變成白話的 `ValueError`（`_ba_run` 只接 `ValueError`；A 建議修） | 紅 |
| T-W3c-8 | `test_audit_page_validates_a_later_period_and_marks_batches_used_in_modeling` | `wl.pred_root`、`wl.val_logs`：`wl._predictable_version(root, 0)`；第②關框第 1～80 天，`_direct_model`、`_validate`、`_finish` 存模型（A 實測：建 64、驗 15、skill）；審查：(1) 第 81～119 天；(2) 整段；(3) 第 1～60 天；(4) 另兩份資料版本 `tweak_lab` 讓化驗整體晚 10 分鐘、晚 20 分鐘，整段 | (1) 用過 0、`audit_holdout` skill、`first_skipped == ["純度@2025-03-22T20:00:00+00:00#0"]`（A 實測）；(2) used＝`len(train_ids)`（64）、驗證批 15 批都在 scored 裡、role 是 valid；**`res["_xstar"]` 裡 role 是 valid 的那幾列和模型檔 `payload["results"]["_xstar"]` 逐位相同**（A 必修 4）；`set(res["sample_ids"]).isdisjoint(train_ids)`、`len(sample_ids) == 留下的 − used − 算不出的`（B 必修 3）；`valid_flagged.n == sum(process_flags(b)["any"])`；批數那句含「建模時用過 64 批（不算進驗證）」；(3) `AuditEmpty`、字含 `ALL_USED_TEXT`；(4) 晚 10 分鐘 → used 64、晚 20 分鐘 → used 0（A 實測）；保存兩次回同一個 id；歷史分析清單有「驗證｜」那一項（只有一個「驗證｜」）、打開看得到 `SEEN_LINE` 與 `THIS_LINE` | 設計 6b、6c、計算第 1、3 點：審查與建模用同一段程式算特徵；用過的批算進去成績偏好看；容許 1 個取樣間隔要在真的資料版本上成立。M13（沒傳審查時段、照模型的建模區間）時 (1) 會改成評到模型自己的驗證批、用過 0 那條照樣抓到（B 判第一版說「0 批」是錯的，已更正） | 紅（`frontend.batch_audit` 不存在） |
| T-W3c-9 | `test_cross_line_banner_labels_mapping_and_units` | 同 T-W3c-8 的模型；另一份資料版本 `wl._predictable_version(root, 1, machine='L2', tweak=改名 P01～P03 為 Q01～Q03, units={'Q01': 't/h', 'Q02': '°C', 'Q03': 'bar'})`；變體：Q01 的單位 `kg/h`；化驗值單位 `ppm` | 不給對應 → 字是 **`MAP_MISSING_TEXT`**（A 必修 7＝B 必修 7）；`default_mapping` 全是 None；給對應 → 跑完；**先選模型、再按「載入這份資料」→ `ba-line` 是 L2、橫幅寫「…現在拿來看『L2』的資料」**；**使用者先把線別改成「二線」再載入 → 不蓋掉**；同一台機台時橫幅是空的；`_ba_load` 不在 `ba-banner` 的 Output 裡（只有 `_ba_banner` 寫）；換模型後 `_ba_map_table` 重畫；保存的報告 `cross_line.machine_differs` 真、`labels.line == "L2"`、`mapping == {"P01": "Q01", …}`；Q01 `kg/h` → 擋下、字含「這份資料的「Q01」（kg/h）」與「模型的「P01」（建模時 t/h）」；化驗值 `ppm` → `LAB_UNIT_TEXT`；**這一頁所有訊息與畫面字不含「審查」**；**載入這份 L2（欄名 Q01～Q03）、還沒選對應時，`_ba_draft` 照樣畫出總覽與 `DRAFT_TEXT`，而且它交給 `apply_recipe` 的配方 `list(recipe.features["params"]) == []`**（用 monkeypatch 包 `rc.apply_recipe` 記下；2.1 版，A 第 2 輪必修 1：用正式配方時 `_compatibility` 會先擋下「沒有配方用到的製程參數」，跨線時 ④ 畫不出來） | 設計 §2.9 第 3、4 點、需求檔第 5 題；Q5 的接法在一般操作順序下要生效（A 必修 9＝B 必修 1）；單位不同不能照算；這一頁叫「驗證」 | 紅 |
| T-W3c-10 | `test_cross_line_flags_more_process_batches_but_not_more_lab_alarms` | 批層級：`fx.predictable_batches(s, p=10)` s＝0～19；B 線 X 加 0.5、y 不動；對照＝A 線後 150 批 | 製程：B 較多的種子 ≥ 15／20、平均 B ≥ 1.5 × A；G1：每個種子的配對差 dᵢ＝B 線報警比例 − A 線，**平均 d ≤ 2 × sd(d) ÷ √20**（種子層級的標準誤；B 建議修 8） | 設計 §4.2「跨線審查」：換線要讓製程差異看得出來，但不應讓化驗值的報警變多。`s2b` 18／20；B 量 G1：0.87% 對 1.70%（二項標準誤會低估 2.5～5 倍）。只測統計性質，沒有對應的變異（§10） | 紅 |
| T-W3c-11 | `test_main_screen_hides_jargon_and_follows_the_saved_verdict` | 手組 `res_out` 三種：(a) 建模時 below_last（不顯示、做 G2）、這段資料 skill；(b) 建模時 skill；(c) **建模時 too_few（驗證 9 批）、這段資料 73 批、skill**；(d)（2.1 版）建模時 skill、這段資料 none；另用 `value_kind` 是 None、單位是 None 的報告（示範資料那種）畫 ① 與 ③ | 主畫面（Details 以外，含 ① `model_view` 與 ③ `mapping_view` 的字）不含用語段落列的詞的**聯集**（B 建議修 9）、沒有括號套括號（`wl._paren_depth` ≤ 1，B 必修 5）；G1 那句在 Details 裡、含「未校準」；(a) 細節預測值「不顯示——…」、工程細節含「建模時沒有證明能預測，只供驗證」、圖沒有預測線、`PRED_GATE_NOTE`、`COVER_HIDDEN` 的字（B 必修 6）、卡 1 大字以「建模時：」開頭；(b) 卡 1 小字是 `CARD1_AUDIT_SHOW`、不含「之後」；(c) 卡 1 小字 `CARD1_AUDIT_TOO_FEW`（9 批）、卡 2 字含「建模時的驗證批太少（建模時 9 批）」而且不含「驗證批太少（可判斷」、`PRED_GATE_TOO_FEW`（9 批）、**這段資料的 skill 不讓預測值顯示**、細節的「預測值」那一列含「建模時」而且不含「驗證用只有」（2.1 版，B 第 2 輪必修 2）；(d) 有 `PRED_WEAK_NOTE`；主畫面不含「None」（B 第 2 輪建議修 2） | 設計計算第 8 點、主代理擇定 6：預測不了還顯示預測值，現場會照錯的數字判斷；試點最常見的就是建模時驗證批太少，卡片不能和 6b 自相矛盾（B 必修 2）；G1 未校準放主畫面會把誤報講成品質問題 | 紅 |
| T-W3c-12 | `test_nonfinite_and_cross_product_batches_are_handled_with_reasons` | `wl._predictable_version(root, 2, tweak=P02 從當地第 99 天 04:00 到第 101 天 04:00 整段是 0〔照 `_predictable_version` 的 day 編號：每天 04:00 換日〕、第 110 天 12:00 起產品 B, mode_column=None)`；`_direct_model(stats=('mean', 'cv'))`，第②關框第 1～80 天（0 與換產品都在建模區間外）；審查第 81～119 天 | 第 100、101 天取樣的那兩批（時窗整段是 0，變異係數是 NaN；整段是 0 仍是有效值，不算資料不完整）進 `skipped_nonfinite`、不丟例外、其餘照評；第 111 天那批跨產品、在 scored 裡、標示含「跨產品，結果僅供參考」；畫面有 `NO_MODE_NOTE`、批數那句「批內含停機或開機穩定期 —」「停機中取樣 —」 | 設計計算第 4、5 點：一批 NaN 讓評分丟錯；跨產品只丟掉使用者就看不到；沒有運轉狀態欄時寫 0 會被讀成「真的沒有」（B 建議修 6） | 紅 |
| T-W3c-13 | `test_too_few_routine_samples_say_the_audit_cannot_run_yet` | `wl._predictable_version(root, 3, tweak_lab=只留前 3 筆)`；模型用 T-W3c-8 的做法另建一個（第 1～80 天） | `run_audit` 丟 `AuditEmpty`、字含「沒有化驗值時只看製程指標的做法，這一版還沒有」 | Q4 第 1 項：沒有化驗時要明講還不能驗證 | 紅 |
| T-W3c-14 | `test_model_list_and_headers_use_plain_words_for_the_algorithm` | 只用 JSON 的報告：`recipe.model.algorithm` v1、v2 | `model_options` 的字含「計算方法第 1 版（較早）」／「計算方法第 2 版」與「模型 v{n}」；`model_options`、`model_view` 在 Details 以外**不含 `batch-avm` 也不含 `P2-B1`**（B 必修 4）、Details 裡有 `algorithm_text`；v1 有 `OLD_ALG_NOTE`；`CHANGES_SAVED` 兩個次數照填；歷史分析清單（`_batch_history`）的品質模型列同一組字 | 主代理擇定 3：主畫面不出現代碼；舊模型兩張卡的批數可能不同要先說；兩個次數照實寫 | 紅 |
| T-W3c-15 | `test_small_and_near_full_percentages_never_round_to_the_wrong_side` | 直接呼叫 | `_vs(201,200)=="大 1%"`、`(199,200)=="小 1%"`、`(1.0049,1)=="差不多"`、**`(0.9049,1)=="小 9%"`、`(0.9,1)=="小 10%"`**；`_pct_fine(249/250)=="99.6%"`、`(0.9996)=="99.9%"`、`(1.0)=="100%"`、`(0.9949)=="99%"` | 交接 P2-B1、B 建議修 1：「小 0%」「100%」「小 10%（其實沒贏 10%）」都把數字講到另一側 | 紅（`s6`） |
| T-W3c-16 | `test_audit_page_is_reachable_and_every_new_control_is_on_the_page` | `demo_app` | `_route("nav-batchaudit")`、`_show_screen("batchaudit")`、`TITLES`、工具卡字 | 新頁要到得了；頁名照使用者的用語。網址、上一頁、帶入使用者、忙碌鎖由既有 T-U1、T-U3、T-N3、T-K2 守（§6 第 4 條） | 紅 |
| T-W3c-17 ★ | `test_a_model_with_too_few_validation_batches_is_scored_but_keeps_predictions_hidden` | `wl._predictable_version(root, 0)`；第②關**只框第 1～50 天**建模保存（A 實測：建 40、驗 9 → too_few）；審查第 51～119 天，**走 `run_audit`** | **先斷言前提** `results.holdout.n_valid < DEFAULT.batch_valid_min`（2.1 版，B 第 2 輪建議修 8：9／10 的邊上，夾具一變要紅在對的原因）；`results.holdout.verdict.status == "too_few"`、`show_prediction` 假；`audit_holdout` 算出來而且是 skill（A 實測）；`y_monitor.residual == {"skipped": "too_few"}`；圖沒有「預測值」線；畫面有 `PRED_GATE_TOO_FEW`（9 批）與卡 2 的建模時原因 | A 必修 2＝B 必修 3：收起規則最容易寫錯的三種（只在能預測時才算成績、`holdout` 放成這段資料的、G2 看這段資料的 `do_g2`）只有在「建模時和這段資料的結論不同」時才看得出來；建 skill 模型的 T-W3c-8 測不到。B 的批層級近似（建 36、驗 8、審查 73 批）20／20 | 紅 |
| T-W3c-18 ★ | `test_same_data_under_another_machine_name_is_flagged_not_silently_counted` | T-W3c-8 的模型；資料版本 `wl._predictable_version(root, 0, machine='L2')`（同一組數）；另一份同機台、`tweak_lab` 把化驗值四捨五入到 1 位小數 | L2：用過 0、`cross_line.time_matched == 64`、`same_values == 64` → 畫面是 `OVERLAP_SAME_LINE`（64／64）；保存後報告存了 `same_values`；**刪掉模型檔再從歷史分析打開 → 模型那一行有 `MODEL_GONE_NOTE`、提醒照樣顯示**；四捨五入那份：用過 0（化驗值不同）、`time_only == 64` → `TIME_ONLY_NOTE` | Q3 (b) 唯一的防線就是提醒，要有測試（A 建議修：實測 k＝64）；重新匯出時位數變了，用過的批會悄悄漏進驗證，要寫出來（B 建議修 2）；W3b §4.4 模型被刪要明講 | 紅 |
| T-W3c-19 ★ | `test_saving_after_changing_settings_is_refused_and_labels_are_checked_when_running` | T-W3c-8 的模型與資料 | 線別空著按驗證 → `AUDIT_LABELS_TEXT`（不是「內容不對」）；驗證後改線別、改時段、改一個對應、換模型，各自按保存 → `AUDIT_STALE_TEXT`、資料夾裡沒有多檔；改回原樣 → 可以保存 | A 必修 10：存下的紀錄要和畫面上看到的結果是同一組設定 | 紅 |
| T-W3c-20 ★ | `test_overview_counts_match_the_results_and_hover_says_this_page` | `wl._predictable_version(root, 4, tweak=P03 在第 90～91 天缺值)`、時段第 81～119 天、排除區間第 95 天；（2.1 版）另一例：`tweak` 拿掉 day＝100（照 `_predictable_version` 的 day 編號：每天 04:00 換日）裡 04:00 那一列以外的列（04:00 那列有化驗，留著 `place_lab` 才放得進、`left == []`）、不框時段 | `_ba_draft` 的 `DRAFT_TEXT` 的 `boxed`、`shutdown`、`other` 和 `run_audit` 的 `counts` 相同、`rest` ＝ `incomplete`＋留下的批（B 建議修 4；2.1 版的算法下由判定先後保證，A 第 2 輪 200 組資料實測相同）；兩例都斷言 `boxed`＋`shutdown`＋`other`＋`rest` ＝ 例行（`summary.n_routine`）；第二例：第 101 天那批（時窗＝day 100）在 ⑤ 是 `incomplete`（列數不夠），④ 把它算在 `rest` 裡（B 第 2 輪必修 1：舊的算法會少數它），`DRAFT_TEXT` 開頭是「這份資料有例行化驗」；`len(res["first_skipped"]) == 2`（時段開頭一批、第 95 天排除區間後一批；守 `run_audit` 第 7 步真的接上 `segments_of`，M48、M49 走 `run_audit` 也會紅；主代理定稿時補，審查 B 第 3 輪建議）；改一個對應的下拉時 `_ba_draft` 不會跑（不是它的 Input）；總覽圖滑過的字對照算的批不含「未使用」、對時段外的批含「選的時段」而不含「建模區間」 | ④ 和 ⑤ 的批數對不上，使用者不知道該信哪一個；改 60 個對應下拉不該每次整份重切（A 建議修） | 紅 |
| T-W3c-21 ★（2.1 版） | `test_batches_in_the_models_excluded_box_are_scored_and_marked` | `wl._predictable_version(root, 0)`；第②關框第 1～80 天、**另加一段排除區間：當地 2025-01-31 00:00～2025-02-02 00:00**（A 原型用的），`_direct_model`、`_validate`、`_finish` 存模型；審查整段（不框、不排除）；另用同一組數、機台 L2 的資料版本（T-W3c-18 那份） | L1：標「建模時排除：框選排除」的批＝建模那次切批（`bw._CUT[tok]["batch_rows"]`）裡原因含 `in_excluded` 的批（A 第 2 輪原型實測 3 批；照時窗推算是第 30、31、32 天取樣的那 3 批，撰寫者推算、測試只比集合不寫死日期），這幾批在 scored 裡、照算；L2：沒有任何批有這個標示 | 設計 6c：被排除的異常批亮起來，不標的話使用者會以為驗證壞了；第二版改成「多切一次」（A 必修 1）後，走 `run_audit` 的夾具模型都沒有排除區間，這條路沒有端到端的測試（A 第 2 輪必修 2：MX1、MX2 在 T-W3c-4、-8 下都是綠的） | 紅 |

### 5.2 變異測試（實作後在暫存複本故意改錯，必須被抓到；照 `batch_protocol.md` §5）

| # | 變異 | 應被哪條抓到 |
|---|---|---|
| M1 | `holdout_parts` 不拿掉第一批（＝Q1 (a)） | T-W3c-3 (a) |
| M2 | 全期平均改用這段資料的平均 | T-W3c-3 (a)、T-W3c-2 |
| M3 | 這段資料的成績只在建模時 `show_prediction` 為真才算 | **T-W3c-17**（A 原型實測：舊測試都綠、補了才紅） |
| M4 | 預測值改看這段資料的結論 | **T-W3c-17**、T-W3c-11 (a)(c) |
| M5 | G2 改看這段資料的 `do_g2` | **T-W3c-17**、T-W3c-11 (c) |
| M6 | 比對不看化驗值 | T-W3c-4 (d) |
| M7 | 比對容許 2 個取樣間隔 | T-W3c-4 (c)（side 經 `model_side`；A `m_t4b`）、T-W3c-8 (4) |
| M8 | 比對容許 0 | T-W3c-4 (b)、T-W3c-8 (4) |
| M9 | 比對不看機台 | T-W3c-4 (e)、T-W3c-18 |
| M10 | 用過的批照樣算進統計 | T-W3c-8 (2)（不相交、批數相減；B 必修 3）、(3) |
| M11 | 驗證批也當成用過 | T-W3c-8 (2) |
| M12 | 審查頁自己算每批特徵 | T-W3c-8 (2)（和模型檔存的驗證批 X* 逐位相同；A 必修 4） |
| M13 | `apply_recipe` 沒傳審查時段 | T-W3c-8 (1) |
| M14 | `keep=('usable',)` | T-W3c-12 |
| M15 | 不剔除非有限值的批 | T-W3c-12 |
| M16 | `mapped_source` 允許一欄對兩個參數 | T-W3c-5 |
| M17 | 細節直接寫 `rbc_top` | 既有 W3b 的 `test_batch_detail_names_only_the_parameter_behind_a_check_that_really_tripped` |
| M18 | 主畫面多一行含 G1 的字 | T-W3c-11 |
| M19 | 機台不同時沒有橫幅、或同一台也有 | T-W3c-9 |
| M20 | 三格標籤、對應沒存進報告 | T-W3c-9 |
| M21 | `read_report` 把 `batch_audit` 當成不認得 | T-W3c-6、T-W3c-8 |
| M22 | `save_audit` 寫入 `model.joblib`，或 `overwrite=True` | T-W3c-6 |
| M23 | `list_models` 把審查報告或 v1 列進來 | T-W3c-7 |
| M24 | `list_models` 先 `joblib.load` | T-W3c-7 |
| M25 | `read_model` 不核對算法 | T-W3c-7 |
| M26 | 0 批時丟別的例外 | T-W3c-13 |
| M27 | `_vs`、`_pct_fine` 改回原寫法 | T-W3c-15 |
| M28 | 清單或標題用代碼、或不寫計算方法 | T-W3c-14 |
| M29 | `flag_summary` 改了 `raw.leverage` 的數法 | 既有 P2-B1 T-D27 (d)(e)、T-D19 (a) |
| M30 ★ | `holdout_parts` 只拿掉整段的第一批（不看 `period_of`） | T-W3c-3 (b) |
| M31 ★ | 線別預設只在換模型時觸發（不聽 `ba-q`） | T-W3c-9 |
| M32 ★ | `_ba_load` 也寫橫幅（用舊的線別） | T-W3c-9（Output 檢查與「先選模型再載入」那一例） |
| M33 ★ | 保存時不比設定 | T-W3c-19 |
| M34 ★ | 單位比對加 casefold | T-W3c-5（`mS` 對 `MS`） |
| M35 ★ | 單位比對不做 NFKC 或不收空白 | T-W3c-5（`℃` 對 `°C`、` t/h `） |
| M36 ★ | 不比化驗值單位 | T-W3c-5、T-W3c-9 |
| M37 ★ | `_vs` 的「小」那一邊改回四捨五入 | T-W3c-15（0.9049） |
| M38 ★ | 卡 2 在審查頁用精靈的字 | T-W3c-11 (c) |
| M39 ★ | 卡 1 沒有「建模時：」或小字寫「之後…」 | T-W3c-11 |
| M40 ★ | 可信範圍那句少了 `COVER_HIDDEN` | T-W3c-11 (a) |
| M41 ★ | `roles` 自己呼叫 `select_in_intervals` | 既有 T-W3a-24（`test_lab_batches_are_cut_only_through_apply_recipe`） |
| M42 ★ | `_ba_draft` 用正式配方（含參數）或聽 `ba-map` | T-W3c-20（聽 `ba-map`）、T-W3c-9（正式配方：跨線時還沒選對應就畫不出來；2.1 版，A 第 2 輪必修 1） |
| M43 ★ | 比對用 `merge_asof` | 既有 T-OUT-9 的補值掃描 |
| M44 ★ | `read_model` 不把 `BadZipFile`、解不開的模型檔轉成 `ValueError` | T-W3c-7 |
| M45 ★ | `save_audit` 檢查不過時留下檔 | T-W3c-6 |
| M46 ★ | 報告沒存 `same_values`、或歷史分析打開時不顯示提醒 | T-W3c-18 |
| M47 ★ | 建模時 too_few 卻因這段資料的成績好而顯示預測值 | T-W3c-17、T-W3c-11 (c) |
| MX1 ★（2.1 版） | 「建模時排除」那一次整個沒切（`hit` 一律空的） | T-W3c-21（A 第 2 輪原型實測：紅） |
| MX2 ★ | 那一次傳成審查的排除區間（不是模型的） | T-W3c-21（同上） |
| M48 ★ | 段用框的編號（`interval`），不合併相接的框 | T-W3c-3 (c) |
| M49 ★ | 排除區間不切段 | T-W3c-3 (d) |
| M50 ★ | 草稿的「其餘」用 usable＋not_steady＋cross_product | T-W3c-20 第二例 |
| M51 ★ | 細節的「預測值」那一列在這一頁用精靈的字 | T-W3c-11 (c) |
| M52 ★ | 沒有 `PRED_WEAK_NOTE` | T-W3c-11 (d) |
| M53 ★ | 取值方式或單位沒記時主畫面印「None」 | T-W3c-11 |

### 5.3 受影響的既有測試檔

`tests/test_batch_audit.py`（新）、`tests/test_batch_store.py`、`tests/test_batch_onboarding.py`、`tests/test_batch_wizard_lab.py`、`tests/test_line_page_l2.py`、`tests/test_ui_common_g1.py`、`tests/test_workbench_ui.py`、`tests/test_batch_avm_isolation.py`、`tests/test_batch_recipe.py`（T-W3a-24）、`tests/test_outage_events.py`（T-OUT-9）、`tests/test_feature_select.py`，以及 import `frontend.batch_overview`、`frontend.batch_analysis` 的測試檔。commit 前一次全套。

## 6. 既有測試要改的期望值（逐條；原因寫進測試的 WHY，原本「原因要講對」的斷言不刪）

1. `tests/test_batch_store.py:198-202`：`kind='batch_audit'` 改成 `kind='batch_report'`、期望「不認得這種分析檔（batch_report）」。原因：AF7 起 `batch_audit` 是認得的 kind；這條守的是「別的 kind 寫不認得」。
2. `tests/test_batch_onboarding.py:298-306`（`test_history_list_dates_are_taiwan_dates_like_the_report`）：假報告補 `kind='batch_model'`、`recipe={'model': {'algorithm': 'batch-avm-v2'}}`（A 必修 6：新的清單字讀這兩個鍵，不補會丟 KeyError、清單是空的）；`labels[0]` 期望改 `'L1／A／P-1／純度 · 模型 v3 · 計算方法第 2 版 · 2026-11-04'`。原因：清單要標計算方法、模型版號和計算方法分開寫，主畫面用白話（主代理擇定 3）。
3. `tests/test_batch_wizard_lab.py:2463`：`' · v3 · '` → `' · 模型 v3 · '`。原因同上。
4. `tests/test_line_page_l2.py`：`_PAGES` 加 `"batchaudit"`；`_CASES` 加 `("nav-batchaudit", "?page=analysis", None, lambda b: b.route("nav-batchaudit"), "?page=batchaudit")`；`_NAV_WRITERS["_route"]` 加 `"nav-batchaudit"`。原因：新網址值不能改（T-U1）；新導覽輸入要守推一筆、上一頁回得去（T-U3）。
5. `tests/test_batch_wizard_lab.py:2471`：`'（v3）' in text3` → `'（模型 v3）' in text3`（A 必修 5；其他含「（v」的命中都在連續監控的測試，不受影響）。原因同第 2 條。
6. `tests/test_batch_wizard_lab.py:2279`：`'之後審查與即時會顯示預測值'` → `'之後驗證其他資料與即時會顯示預測值'`。原因：畫面上這一頁叫「驗證」（設計 6c、B 建議修 12）。
7. `tests/test_batch_wizard_lab.py::_predictable_version`（輔助函式，不是測試）：加 §5.0 的可選參數，預設逐位不變——動工時先跑一次用到它的既有測試確認照舊綠。

## 7. 行為驗證（第二位驗證者照做；畫面另標 NOT VERIFIED-visual）

- 隔離同第一版（自己的暫存資料夾與 port、assert 環境變數、只停自己的 PID、不 import `tests/`，造資料用只靠 numpy／pandas 的腳本）。
- 步驟：
  1. tep_tp 建模保存（框前 3000 列左右）；審查頁 ① 預設選到它，清單與 ① 的字是「計算方法第 2 版」，**看不到 `batch-avm` 與 P2-B1**（工程細節裡才有）。
  2. ② 載入 tep_tp；④ 圖下那一句的「不在選的時段或碰到排除區間」「停機中取樣」「前面沒有例行或相隔太久」和按 ⑤ 之後批數那一句**相同**；滑過化驗點，照算的批不寫「未使用」；按 ⑤：「建模時用過 120 批」（`s5`）、兩行結論都在。
  3. 自己產兩份 CSV（第二份機台 L2、參數改名 Q01～Q03、P01 加 0.5），用第一份建模保存（**只框前 50 天**，得建模時「驗證批太少」的模型）；審查頁**先選模型、再載入第二份**：線別自動是 L2、橫幅寫 L2；③ 下拉選好對應；把 Q01 的單位寫成 ` t/h `（多空白）→ 照樣能驗證；改成 `T/h` → 擋下、字寫 Q01 與 P01；按 ⑤：卡 1「建模時：驗證批太少，不能判斷」、卡 2 寫「建模時的驗證批太少（建模時 n 批）」、6b 有這段資料的成績、預測值收起並寫原因。
  4. 驗證後改線別再按保存 → 擋下；改回 → 保存成功；歷史分析清單「驗證｜…」只有一個「驗證｜」；打開看得到兩行結論與提醒。
  5. 用 `dfba520` 打開同一個 `MODELS_DIR`：清單照常、寫「不認得這種分析檔（batch_audit）」。
  6. 主畫面找不到用語段落列的詞；沒有括號套括號。
- 量時間：兩年規模按「驗證」的總時間（A 量約 1.3～1.9 秒＋第二版多一次不選參數的切批約 0.09 秒）、模型清單 10 個以上時的時間、30 份審查報告時的歷史分析清單（A 量 0.39 秒）。

## 8. 文件

- devlog：做了什麼、主代理擇定 1～9 與 Q7、`s8` 與 A／B 的重點數字（NOT VERIFIED 於真實資料）、行為驗證的時間、已知限制（§10）。
- 設計 `design_v1.md` §2.9 開頭加「（2026-11 AF7 註）」：照 W3c 第二版做；每段第一批不評、對應同名＋手選、單位先正規化並比化驗值單位、機台不同只提醒（k／m）、範圍精簡、線別預設、建模時 too_few 照設計收起（之後問使用者）、主畫面計算方法白話（和 P2-B1 §4.5 第 3 點不同）。§5.1 AF7 列寫範圍變了。
- 交接 README §2.2a：AF7 列；「AF7 留給後面的批」（AF7b：指南教同一條線用同一個機台名稱、框建模區間時留一段驗證、審查頁怎麼用、單位比對的規則；AF9a：沒有化驗時的時窗、`monitor_y_channel` 搬家；之後：描述建議對應、存對應、模型報告頁列審查紀錄、從第⑨關直接帶入、**建模時 too_few 的模型之後驗證過關可否顯示預測值（要問使用者）**、精簡審查報告存的每批結果；連續監控「1 段（0%）」）。
- `docs/handoff/specs/README.md` 狀態表加 W3c 一列；`P2-B1.md` §4.5 第 3 點旁加一句「AF7 擇定主畫面白話，代碼只在工程細節（W3c §1.4 第 10 點）」（主代理放進 repo 時）。

## 9. 風險與禁止事項

- **不得改**：§0 的「不改」清單（含 `src/health_index/y_history.py`）。`batch_wizard.py`、`batch_overview.py` 只照 §3.3、§3.4 改。
- **不得另寫一份判斷**：每批特徵只能經 `apply_recipe`；被標出經 `process_flags`／`flag_summary`；預測成績經 `holdout_sequence`＋`holdout_skill`；覆蓋 `band_coverage`；偏離排行經 `lab_batch_detail`；推出範圍的參數經 `push_param`；G2 經 `fit_residual_monitor`／`score_residuals`；G1 經 `YHistoryMonitor`；取樣間隔、取值方式、缺參數的擋下經 `_compatibility`。單位比對是主代理擇定在審查頁先做的那一步（`audit.mapped_source`、`check_lab_unit`），`_compatibility` 仍是最後一道。
- **不得呼叫**：`audit.py`、`batch_audit.py` 不得呼叫 `lab_batches`、`lab_windows`、`classify_lab_samples`、`select_in_intervals`、`assign_routine`（T-W3a-24）；不得用 `fillna`、`interp`、`nan_to_num`、`merge_asof` 等補值掃描名單裡的函式（T-OUT-9；比對用 `np.searchsorted`）。T-OUT-9 只掃 `src/health_index/`（`tests/test_outage_events.py:375`）：`audit.py` 有它守，`batch_audit.py`（`frontend/`）的這條靠程式審查（2.1 版，A 第 2 輪建議修）。
- **不得改的字串**：§4.3；W3b §4.7；P2-B1 §4.6；W3a §4.10。
- **容易做錯的地方**：第一版的 1～12 照舊，另加：
  13. 單位比對做了 casefold（`mS`／`MS`）或沒做 NFKC（`℃`／`°C`）。
  14. 改名後單位沒換成模型的原文，`_compatibility` 逐字比又把正規化後相同的單位擋下。
  15. Q5 只接在換模型那一支；或兩個 callback 都寫橫幅（allow_duplicate 會讓舊的線別蓋掉新的）。
  16. ④ 的草稿聽 `ba-map`（每改一個下拉整份重切）或用正式配方（數字隨對應變、和 ⑤ 的比法不同）。
  17. `holdout_parts` 只看整段的第一批（多段時偏差回來）。
  18. 建模時 too_few 的模型因為這段資料成績好就顯示預測值（主代理擇定 6：不可以）。
  19. 起訖格用資料的時區解讀、圖用模型的時區（差 8 小時）。
- **成本（Rule 6）**：整次審查約 1.3～1.9 秒＋0.09 秒（A `e3`、`s8`；開發機）；④ 草稿在換資料、換時段、換模型時重算一次（不選參數，兩年規模約 0.1 秒）；審查報告約 0.44 MB，30 份時歷史分析清單 0.39 秒（§10）。
- **隔離**：同第一版。

## 10. 不確定處（NOT VERIFIED、已知限制、何時停下）

- **NOT VERIFIED**：
  1. §2.7 全是開發機、合成或示範資料；真實資料上這一頁多半寫「沒有預測力」。
  2. Q1 的偏差數字是 AR(1) 化驗值的模擬（`s3`、B）。
  3. T-W3c-10 的 G1 那一半：B 只用重寫的產生器量過 0～19 號種子（0.87% 對 1.70%），沒在 `tests/lab_fixtures.py` 本身跑；實作時先量，不符就停下。
  4. 別條線點位名稱不同（Q2）、化驗值位數與同一時刻取樣（Q3；B E3 是假設的位數與變異）都沒有現場資料。
  5. 讀兩年資料版本與載入模型的冷磁碟時間（A：剛寫完的檔可能還在系統快取）。
  6. 比對容許 1 個取樣間隔在 D5 精確時間之後是否仍夠。
  7. 畫面與 sticky 橫幅（NOT VERIFIED-visual）；callback 的實際行為（B：M1、M2、M5 是讀施工圖組字得出的）。
  8. T-W3c-12、-13、-18、-19、-20（含 2.1 版的第二例）的格點夾具沒有試算（T-W3c-21 的夾具 A 第 2 輪在原型上量過：L1 3 批、L2 0 批；T-W3c-8、-17 的兩個模型 A 已實測：建 64／驗 15 skill、建 40／驗 9 too_few，審查各為 skill）；實作時先量，不符就停下。
- **已知限制**（寫進 devlog；畫面上有的已寫在工程細節）：
  1. Gold 排除的批照算、也進「前一批化驗值」的序列（第⑧關不讓它進）。
  2. 建模時的驗證批照算進這段資料的成績（Q6 (a)）；全部是驗證批時畫面明講。
  2b. `recipe._compatibility` 擋下「取值方式不同」時，若一邊的 `value_kind` 是 None，字裡會印「None，…」（既有的字，不是這一頁新寫的）。實際只有「示範資料建的模型」對上「取樣間隔剛好相同的自家資料」才走得到（自家資料沒記取值方式時只提醒、不擋；取樣間隔不同時前面就先擋下）；`recipe.py` 的這一段受保護，本批不改（主代理 2026-11-05 擇定）。
  3. 每一段少評第一批（段＝框的時段合併後、再被排除區間切開；2.1 版）；**停機在同一段裡造成的空檔不另處理**（同第⑧關），空檔後那一批的「前一批」較舊。
  4. 舊模型兩張卡的批數可能不同（畫面有白話說明）。
  5. 同一條線改了機台名稱重新匯入：不比對，只在 k／m 夠高時提醒；化驗值記的位數不同就認不出用過（`MATCH_TECH`、`TIME_ONLY_NOTE` 寫明）。
  6. 「批內含停機或開機穩定期」只分得出有模式欄的資料（沒有時寫「—」）。
  7. 沒有化驗值的資料不能驗證。
  8. 建模時 too_few 的模型在這一頁永遠不顯示預測值、不做關係檢查（主代理擇定 6；之後問使用者）。
  9. 參數多時要逐一選對應，而且不保存（B 對 Q2、Q4 的提醒）。
  10. 單位比對不分大小寫以外的寫法（`t/h` 對 `T/h` 會被擋下，主代理擇定 5 的取捨）。
- **兩位審查判「可以不修」的**（主代理擇定 9；有幾項順帶已被別的修訂處理，照實寫）：
  - A：(1) 容許 1 個取樣間隔只有例行間隔約 1.5 個取樣間隔以內才會認錯鄰批——現場與示範資料都安全；(2) `interval_items` 的「可用 M 批」只數 usable（審查實際留下的批更多）；(3) 單位不同的字只寫模型的參數名——**第二版已改**（主代理擇定 5）；(4) 兩邊都沒記取值方式時 `KIND_LINE` 沒定義——**第二版寫字時順手定了**（「兩邊都沒有記錄，請自行確認（不擋）」）；(5) T-W3c-10 沒有測到 AF7 的程式、也沒有變異對到它；(6) `OLD_ALG_NOTE` 印出代碼——**已由主代理擇定 3 改掉**；(7) `PRED_GATE_NOTE` 引的標籤和細節實際的字不同——**已由 B 必修 5 改掉**；(8) `from tests.test_batch_wizard_lab import …` 會載入第二份模組——第二版改成既有慣例 `import test_batch_wizard_lab as wl`（不多成本），這條照記；(9) 審查報告存完整的每批結果（兩年約 0.44 MB，30 份時清單 0.39 秒），畫面只用幾個鍵，之後可精簡。
  - B：(1) `audit_holdout` 是 None 時數字表要先擋——**第二版寫明不畫數字表**；(2) 驗證批 0 批而且用過與算不出的批混在一起時，「全是用過的批」那句不準（後面接的批數那句照實）；(3) 第一版說 M13「會 0 批」是錯的——**已更正**（T-W3c-8 的 WHY）；(4) T-W3c-8 (1)「第 81 天那批」要看框選邊界——**改寫成 A 實測的批號**；(5) 整段驗證時，關係檢查的白化會跨過用過的批留下的空洞；(6) 覆蓋 0.895 會印成「90%」；(7) 只有線別不同時，三格提醒和橫幅重複；(8) `NEEDS_TEXT` 單位是 None——**第二版寫「沒有記單位」**；(9) `list_models` 不出聲地漏掉格式 3 的模型；(10) 有產品欄時沒有列各產品的批數；(11) `SEEN_LINE` 沒附「第一次驗證的結論」（模型摘要的 `CHANGES_SAVED` 有）。
  - A 第 2 輪：(1) `read_model` 的轉換清單少 `zlib.error`、`lzma.LZMAError`——**2.1 版已補**；(2) `_ba_sources` 要有 `State("ba-dataset", "value")`——**2.1 版已補**；(3) 相鄰或重疊的兩段時段被算成兩段——**已由 B 第 2 輪建議修 1 改掉**（段改用合併後的時段扣掉排除區間）；(4) T-W3c-20 的夾具沒有停機段、固定時長也不會有 `no_previous`／`gap_too_long`，那兩個相等是 0＝0；(5) `DRAFT_TEXT` 開頭那句前後矛盾——**已由 B 第 2 輪必修 1 改掉**。
  - B 第 2 輪：(1) `_vs` 的 1e-9 容許在 0.9 上下 1e-11 以內會和結論不一致（±1 ulp、最多超出 9e-13；隨機 200,000 點 0 個）；(2) k／m ≥ 0.9 的誤判只在化驗值幾乎不變時（批間標準差 ≤ 0.2 個解析度幾乎必誤判、0.3 個 1～19%、≥ 0.5 個 0）；(3) 同一塊 6b 裡，可信範圍的批數是 N、成績表是 N 減段數。
- **何時停下**：
  - T-W3c-1、-2、-10 有種子不符 → 停下回報（不換種子、不放寬）。
  - T-W3c-8 (1) 不是 skill、T-W3c-17 建模時不是 too_few 或這段資料不是 skill → 停下（A 實測過這兩個，若不同表示夾具或程式和撰寫時不同）。
  - `read_model` 對 AF6 或 P2-B1 存的真模型核對不過 → 停下回報。
  - §3.0 第 1 點核對不相容 → 停下。

## 11. 工作量估計（NOT VERIFIED）

第一版估 2.9～3.4 工作單位。第二版另加：4 條新測試與 T-W3c-3、-4、-5、-8、-9、-11 的補強（約 0.3）、`_predictable_version` 的可選參數（約 0.05）、卡 1／卡 2／細節的審查頁字與 `g2_status(audit=True)`（約 0.1）、單位正規化與化驗值單位（約 0.05）、多一次切批與 `holdout_parts` 的分段（約 0.05）、④ 的審查頁說法與草稿改法（約 0.1）、Q5 的接法、橫幅單一來源、保存時比設定、例外接住（約 0.1）。**合計約 3.6～4.2 工作單位**（含 2 位獨立驗證與一輪修正）；本施工圖兩版與兩輪審查約另 1.5 單位。2.1 版另加：T-W3c-21 與 T-W3c-3、-9、-11、-17、-20 的補例（約 0.1）、`segments_of`、草稿的「其餘」、細節那一列與幾句字（約 0.05）——**合計約 3.75～4.35 工作單位**；2.1 版本身與第 3 輪只看必修的確認約另 0.2 單位。

## 12. 給審查者的重點（2.1 版：各自確認第 2 輪的必修收口）

2.1 版：A 看 A 第 2 輪必修 1（T-W3c-9 加的草稿一例、M42）、必修 2（T-W3c-21、MX1、MX2）；B 看 B 第 2 輪必修 1（`draft_lines` 的 `rest` 與開頭那句、T-W3c-20 第二例、M50）、必修 2（`lab_batch_detail(…, audit=True)` 的「預測值」那一列、T-W3c-11 (c)、M51）；其他改的地方見 `W3c_v2_1_changes.md`。以下是第二版的重點：逐條對照 `W3c_v2_changes.md`：A 必修 1～10、B 必修 1～8 是否都改在寫的那一節、改法是否真的收口（特別是 A 必修 1 的多切一次是否不違反 T-W3a-24、A 必修 9＝B 必修 1 的 callback 接法在「先選模型再載入」時是否生效、A 必修 2＝B 必修 3 的 T-W3c-17 是否真的讓 M3～M5 紅、B 必修 8 的 `period_of` 用 `batch_rows['interval']` 是否對〔2.1 版已改用 `segments_of`〕、主代理擇定 5 的單位做法是否讓 `_compatibility` 不會再擋下正規化後相同的單位）；Q7 的取捨；§10「可以不修」的清單有沒有漏。
