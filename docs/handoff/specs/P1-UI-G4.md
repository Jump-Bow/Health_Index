# P1-UI-G4 重選與下一步：實作規格

> 照這份做就好，不必自己重新決定做法。規格與設計文件不同的地方以本規格為準（每一處都標了「與設計不同」與原因）。
> 照做不下去（程式已變、規格有誤、NOT VERIFIED 的前提不成立）：**停下**，在 `docs/handoff/progress_log.md` 記原因並問使用者。

## 0. 依據

| 項目 | 內容 |
|---|---|
| 依據 commit | `39d5cc8`＋P1-UI-L1（commit 待補；工作樹已完成、已獨立驗證）。撰寫完成時 L1 已 commit 為 `9fb2a81`，與撰寫時讀的工作樹相同（`git status` 乾淨）；審查修訂（§11）時對照 `28e58c1`（＝`9fb2a81`＋交接文件，程式相同）。下文的「檔案:行」都以這份程式為準，行號會變，**一律以函式名定位**。 |
| 動工時機 | README §2.2 順序：UI-L2 → UI-L3 → UI-L4 → **UI-G4**。定稿 §9：G4 只依賴 G1，使用者指示提前時也可以先做（§3.0-1）。動工前先做 §3.0 的相容檢查。 |
| 設計章節 | `docs/handoff/designs/p1/uiflow_design_final.md` §6（B5-3、B5-4、B5-5）、§7（T4、T5 兩列）、§8.9（T-W1–W4）、§9 表格 G4 列；`docs/handoff/designs/p1/uiflow_design_B.md` 的 B5 原始核對（任務指示寫 §6，實際在 B 稿 **§7** 表格 B5-1～B5-5；B 稿 §6 是 R1–R15 殘留，與本批無關）；`docs/handoff/next_batches.md` §13（範圍與驗收、行為驗證）。 |
| 使用者裁決 | 2026-10-10 **Q2**（這一輪自己負責的項目做到「不用重選、沒有死路」）、**Q3**（新字串寫「產線」；本批新字串不提監控對象名稱，不受影響）；P0-11 **Q1**（無效值代碼預先帶入、由匯入者核對；本批帶入「同一來源上一次的宣告」，仍要匯入者核對並勾選）、P0-11 **Q5**（量測極限疑似規格界限要勾確認；本批**不帶入量測極限**，Q5 關卡一字不改）。 |
| 設計者已裁定（視同裁決） | 定稿 §6：帶入單位與無效值代碼「不送使用者」；T4「單位要宣告兩次」（資料單位與模型訓練單位）維持不改。 |
| 相依批次 | UI-G1（2849882）：§1.4 自動捲動 `wb.AUTOSCROLL_TARGETS`／`wb.autoscroll_js`、目前使用者帶入。沒有需要先讀的相依規格。 |
| 待使用者裁決（都不擋本批） | **G4-1**：B5-5「逐段看是哪個參數」的前提查證不成立（§2.6、§10-1）——本批**不做這顆按鈕**，B5-3、B5-4 與 B5-5 的「下一步」按鈕照做。**G4-2**：本批之前保存的資料版本要不要也能被帶入（§10-9）——本批不做，建議不補。兩題的白話題目照 §8 寫進 `pending_decisions.md`。 |
| 審查 | 2026-10-11 兩位獨立審查（架構確定性與完整性、對照程式碼查證），處理見 §11。 |
| 預估改動檔案 | 程式：`src/health_index/deploy/data_workspace.py`（只有 `create_snapshot`）、`frontend/workbench.py`、`frontend/data_workspace.py`、`frontend/candidate_workspace.py`、`frontend/replay_workspace.py`、`frontend/api_sources.py`。測試：新檔 `tests/test_ui_next_step_g4.py`（既有測試不改期望值，§6）。文件：`docs/operator_manual.html`、`docs/handoff/designs/p1/uiflow_design_final.md`（§6 註記）、`docs/devlog/<日期>.md`、`docs/devlog/README.md`、`docs/handoff/README.md`、`docs/handoff/progress_log.md`、`docs/handoff/checkpoint.md`、`docs/handoff/pending_decisions.md`（G4-1、G4-2 兩題）、`docs/handoff/post_p2_plan.md`（一條）、`docs/index.html`（重產）。**不動** `demo_app.py`、`fleet.py`、偵測器與 `health.py`。 |

---

## 1. 目標與不做的事

**白話目標**：工程師每月收到新 CSV、用舊模型檢查、必要時建新基準再啟用或回退（報告 T4、T5）時：

1. 新檔的欄名與順序和某一份已保存的資料版本**完全相同**，而且「製程參數 X」還沒選（例如下個月重新打開頁面），系統就帶入那一份的欄位選擇、製程參數、單位、儀表無效值代碼，橘字提醒「請逐欄核對」，**要勾核對才能保存**（B5-3 後半）。之後再按「讀取欄位與預覽」，只要帶入的參數還在，橘字與勾選框都留著——關卡不會因為重讀而消失。「存 API 設定並抓成資料版本」也守同一個關卡。
2. 再按一次「讀取欄位與預覽」時，已選而且新欄位清單裡還有的，**保留**（這些參數的單位、代碼與量測上下限也一起保留，換讀另一個檔也一樣）；讀取失敗時畫面上的選擇照舊（B5-3 前半）。同一個頁面接著匯入下一個檔、參數還選著時，沿用畫面上的選擇，**不帶入**（使用者自己選的優先）。
3. 剛完成的檢查報告到「建立候選」時**自動選好**；剛建（或剛比較完）的候選與它用的資料版本到「驗證」時**自動選好**（B5-4）。檢查完成本身不改驗證區的選擇。
4. 「保存資料版本」「檢查完成」「比較完成」三種結果訊息裡放「下一步」按鈕：按下切到下一步、帶好剛產生的東西、捲到那一步（B5-5）。

**本批不做（留給誰）**：

| 項目 | 原因／去向 |
|---|---|
| B5-5「逐段看是哪個參數」按鈕 | 前提不成立（§2.6），**等使用者裁決**（`pending_decisions.md` G4-1，§10-1）；不自行擴大範圍。 |
| B5-1 版本頁到待辦的按鈕 | 定稿 §6：不做按鈕，由 L2 的分頁取代（已排在 L2）。 |
| 帶入量測下限／上限、時區、預期取樣間隔、固定機台／產品、無模式欄位時的模式、資料版本名稱 | 定稿 §6 只列「欄位角色、參數、單位、無效值代碼」。量測極限有 Q5 確認關卡；模式是「這份檔案是不是穩定生產」的逐檔聲明，不能沿用。畫面上逐項寫明沒有帶入。（重讀時「保留交集」會連已填的量測上下限一起留著，那是使用者自己填的，不是帶入；手冊與已知限制寫明，§8、§10-10。） |
| 本批之前保存的資料版本也能被帶入（補記表頭，或讀欄位時回頭讀舊版本原檔的表頭） | 補記會改使用者資料（`catalog.sqlite3`），不做。不改資料、改成讀欄位時回頭讀舊版本原檔的表頭：只讀表頭本身很快（CSV 只要第一列），但要另寫一個與 `read_table` 同規則的表頭讀取函式（CSV 編碼與分隔符、Excel 工作表與表頭列、去頭尾空白），每次讀欄位都要對每一份沒有表頭紀錄的舊版本開一次原檔（Excel 要用 openpyxl 開檔；版本多時累加，未量測），還要處理原檔讀不到的情況並補測試——為控制本批範圍不做。代價：升級後，每一種固定格式的檔案第一次匯入時仍要自己選一次（之後就會帶入）。要不要另外補做列入 `pending_decisions.md` G4-2（建議不補）。 |
| API「沿用已存的 API 設定」帶入欄位對應 | 那條路畫面已寫明不帶入（`undeclared_text_note`）；API 試抓只套用「重讀保留交集」。 |
| 「候選已建立」「驗證報告已保存」「已套用 rN」加下一步按鈕 | 下一步就在同一區塊下方，訊息已寫明（§2.4）；設計的按鈕是「切 dm-action」，這三種不換 dm-action。 |
| T4「單位宣告兩次」 | 設計者裁定維持（契約核對）。 |
| 建好一條線後再按「新增產線」名稱欄沿用上一條（devlog 2026-10-10 UI-G2 建議併入 G4） | 不在定稿 §6 範圍，本批不做（不提前做其他批次）。17a 的範圍沒有這一項，所以本批交接時把它寫進 `post_p2_plan.md`「P1 留下、尚未排批的小問題」，交 UI-W 判斷（§8）。 |
| 偵測器數學、告警計數、開案與去重、啟用關卡、驗收 | 一律不動（Rule 3、Rule 5）。 |

---

## 2. 現況（`39d5cc8`＋L1 工作樹，讀碼）

### 2.1 資料管理頁的結構與元件 id

`frontend/data_workspace.py:layout()`（310–453）由上到下：

1. Store：`dm-upload-id`、`dm-parsed`、`dm-refresh`、`dm-model-info`（312–313）。
2. ① `dm-import-section`（html.Details）：上傳、`dm-parse`「讀取欄位與預覽」、`dm-parse-message`、`dm-preview`、H3「確認資料的意義」（338）、角色選單 `dm-time`／`dm-machine-col`／`dm-product-col`／`dm-mode-col`／`dm-campaign-col`／`dm-y-col`、`dm-features`、單位表 `dm-units`、`dm-range-confirm-box`（384–386）、`dm-save`（387）、`dm-api-save`、`dm-save-message`。
3. ② `dm-source-preview`：`dm-snapshot`「選擇資料版本」、`dm-build-first`、曲線。
4. 「接下來要做什麼？」`dm-action`（RadioItems，值 `check`／`candidate`／`validate`，408–415）。
5. ③ `dm-existing`（Section，第一個子元件是 H2「③ 用既有模型檢查」，416–439）、`dm-existing-reports`（440–446）。
6. `cw.layout()`＝`cw-panel`（`frontend/candidate_workspace.py:73–127`，第一個 Section 的第一個子元件是 H2「③ 用新資料建立候選模型」）。
7. `rw.layout()`＝`rv-panel`（`frontend/replay_workspace.py:183–242`，第一個 Section 的第一個子元件是 H2「③ 驗證資料與模型」）。

顯示切換：`data_workspace.register` 內 `choose_action`（533–538：`dm-existing`、`dm-existing-reports`、`cw-panel` 的 style）與 `replay_workspace.register` 內 `show`（354–356：`rv-panel` style、`dm-source-preview` style、`dm-import-section.open`），兩者都以 `dm-action.value` 為 Input。`dm-action.value` 目前只有 `replay_workspace.navigate`（537–541，allow_duplicate）會寫。

所有畫面在同一份版面裡（`demo_app.py:155` `html.Div(_dw.layout(), id="scr-data", …)`，切畫面只改 style），所有 `dcc.Store` 都沒有設 `storage_type`（記憶體）：切到精靈再回來，資料管理畫面上的選擇與 Store 都還在；**按 F5 重新整理才清空**（頁首「目前使用者」也是）。

### 2.2 讀欄位（B5-3 現況）

- `parse_file`（557–578）：成功 → `dm-parsed`＝`{upload_id, parse, columns, numeric, edges, raw_range}`；失敗 → `dm-parsed`＝None。API 試抓 `api_sources.register` 內 `test`（306–335）也寫 `dm-parsed`：`{api: True, digest, columns, …, upload_id: None, parse: None}`，失敗或沒有資料時寫 None。
- `columns`（580–587）：Input 只有 `dm-parsed`。輸出 7 個選單的 options＋`dm-time`、`dm-machine-col`、`dm-product-col` 依欄名自動挑（`time`／`timestamp`／`時間` 等）、**`dm-features` 一律 `[]`**。`dm-mode-col`、`dm-campaign-col`、`dm-y-col` 的值不輸出。
  **錯在哪裡**：每按一次「讀取欄位與預覽」（改表頭列、換工作表、讀錯重讀）製程參數就被清空，22 個參數要重選（T4 重選）；讀取失敗也清空。
- `units`（594–604）：Input `dm-features`，State `dm-units`、`dm-parsed`；同名參數保留已填的單位、代碼、上下限，新參數單位空白、代碼預設 `DEFAULT_CODES_TEXT`。→ 只要 `dm-features` 保留，單位就跟著保留。
- `DataWorkspace.create_snapshot`（`src/health_index/deploy/data_workspace.py:1018–1055`）：資料版本紀錄 `rec` 有 `mapping`（角色、features、units、invalid_codes、valid_ranges…）、`parse`、`upload_id`、`summary`，**沒有記原檔表頭**（全部欄名），所以現在無法判斷「新檔表頭與某份已存版本完全相同」。身分 `identity`＝`(upload, mapping, parse, data_digest)` 的雜湊（1047），`INSERT OR IGNORE` 去重。
- 無效值代碼存法：`canonical_mapping` → `_invalid_rule` 正規化成「數字 float 由小到大、再文字（如 `Bad Input`）依字母」；沒宣告的參數不出現在 `invalid_codes`。單位表那一格的文字由 `split_codes` 解析（「、」逗號分號分隔；整段非數字當一個文字代碼）。
- 保存出口有兩個，存的是同一份畫面上的欄位設定：「保存資料版本」`save_snapshot`（610–638）與「存 API 設定並抓成資料版本」`api_sources.register` 內 `save`（353–381；`mapping_states` 15 個 State，交給 `save_and_pull` 解包）。

### 2.3 自動選取（B5-4 現況）

- `candidate_workspace.register` 內 `candidate_catalog`（245–252）：Input `dm-snapshot`、`dm-refresh`、`screen`；只輸出 `cw-reference`／`cw-candidate`／`cw-comparison` 的 options。**`cw-reference.value` 沒有任何 callback 會寫**（T5 重選 (1)：每次都要自己選檢查報告）。
- `reference_info`（254–266）：`cw-reference` 沒選 → 「先選原模型檢查報告」。
- `invalidate_plan`（292–296）：Input `dm-snapshot.value`、`cw-reference.value`、四個時間欄；任一改變就清掉已預覽的範圍（`cw-plan`）與勾選，`cw-prepare-message` 寫「請重新預覽範圍：資料或時間已變更；上一次確認已清除。」。
- `fit_candidate`（327–340）成功會寫 `cw-candidate.value`（選上剛建的候選這部分已經對了；本批只在尾端加一個輸出，§3.5.6）。
- `replay_workspace.register` 內 `catalog`（358–368）：Input `dm-refresh`、`registry-refresh`、`screen`；只輸出 `rv-source`／`rv-snapshot`／`rv-report`／`rv-process` 的 options。**`rv-source.value`、`rv-snapshot.value` 沒有 callback 會寫**（T5 重選 (2) 候選、(3) 資料版本）。`setup`（370–385）在這兩個值改變時算預設驗證範圍與欄位對應；`changed_contract`（396–398）在這兩個值改變時清掉核對勾選 `rv-v-confirm`。
- `tests/test_storage_ui.py` 以假 app 直接呼叫 `catalog(0, 0, 'data')`（不在 callback 裡）。

### 2.4 結果訊息（B5-5 現況）

| 結果 | 容器 | 現在的訊息 | 下一步 |
|---|---|---|---|
| 保存資料版本（檔案） | `dm-save-message`（`save_snapshot` 610–638） | `save_message(rec)` | 沒有按鈕 |
| 保存資料版本（API） | 同上（`api_sources` 的 `save`，353–381） | 「已從 API 抓成資料版本」＋`save_message(rec)` | 沒有按鈕 |
| 檢查完成 | `dm-eval-message`（`evaluate` 765–784） | 「檢查完成並已保存報告」 | **沒有任何下一步（T4、T5 死路）** |
| 候選建立 | `cw-fit-message`（`fit_candidate`） | 「候選已保存，未啟用：下一步：在下方按「用較晚資料比較」」 | 同區塊下方，已指出 |
| 比較完成 | `cw-compare-message`（`compare_candidate` 361–371） | 「比較已保存」 | 只有報告內一句「下一步：切換「驗證與使用版本」」，要自己捲回上方切換、再選來源與資料 |
| 驗證完成 | `rv-validate-message` | 「驗證報告已保存：請往下查看結果，再決定是否套用到首頁」 | 同區塊下方 ⑤ |
| 套用／回退 | `rv-commit-message` | 「已套用工作區 rN」 | 回退在同區塊 |

### 2.5 自動捲動（G1）

`frontend/workbench.py:240–245` `AUTOSCROLL_TARGETS`；`demo_app.py:3355–3360` 對每個 target 註冊一個 clientside callback（Input：該容器 `children`、`pg-controls.className`；輸出 `pg-scroll-<id>` Store，由 `wb.shell` 依名單自動產生，`workbench.py:345`）。`autoscroll_js` 三個條件：**容器所屬畫面可見**（`getClientRects().length`）、不在整頁鎖定、頂端不在視窗內；條件在 `requestAnimationFrame` 裡判斷，判斷時看不到就不捲、也不再等。內容是空字串時不捲（`pending[id] = !!children …`）。
**對本批的影響**：「下一步」若只改 `dm-action`，區塊要等 `choose_action`／`show` 從伺服器回來才顯示，捲動那一刻區塊還是隱藏的 → 不會捲。所以 `next_step` 必須在**同一次回應**裡把目的區塊設成顯示（§3.4.9）。`scrollIntoView({block:'start'})` 把容器頂端對齊視窗頂端，容器上方的東西（例如區塊標題）會被捲出視窗——所以提示區放在區塊標題**之前**（§3.4.3）。

### 2.6 B5-5 前提查證：「驗證模式的逐段下鑽能顯示檢查報告的參數排行」——**不成立**

逐條讀碼（本規格撰寫時查證）：

1. 驗證區的逐段下鑽是 `replay_workspace.register` 內 `window_detail`（428–446），Input `rv-window`、`rv-report`；`rv-report` 是**工程驗證報告**（`store.validation(identity)`），不是資料管理的「檢查報告」（`DataWorkspace.reports()`）。要拿檢查報告去下鑽，使用者得先在驗證區填核對人與依據、勾選，再按「執行工程驗證並保存」**重新評分整份資料**，才有驗證報告可選。
2. 下鑽內容：判定一句、該段每個模型參數的**原始曲線**（`for c, source in feature_map.items(): add_trace(block[source])`），以及一段 JSON（`subscores`、`hard_gates`、`fwer`、`reasons`、`source_rows`）。**沒有參數排行、沒有偏高偏低**。
3. 驗證與檢查的每段結果都來自 `score_snapshot`（`data_workspace.py:808` `point = {**asdict(score), …}`）；`WindowScore`（`src/health_index/deploy/runner.py:44–59`）沒有任何「哪個參數貢獻最多」的欄位。
4. 全系統唯一有參數排行的下鑽是產線頁的 `demo_app._detail`（2672）→ `demo.window_detail(bundle_path, name, start, end, feature_map=…)`（`demo.py:803`，RBC 排行），對象是登錄的模型與資料集，不是檢查報告。

結論：照設計字面做（切到驗證區並預選這份檢查報告）**看不到是哪個參數**，T4「報告看不到是哪個參數」的死路仍在。依 next_batches §13「不成立就停下回報、不自行擴大範圍」：本批不做這顆按鈕，列入使用者裁決（G4-1，§10-1）；其餘照做（範圍收窄，交接時照實寫，§8）。

### 2.7 相關既有測試（grep 結果）

| 測試 | 怎麼碰到本批 |
|---|---|
| `tests/test_data_workspace_ui.py::test_save_and_evaluate_return_selectable_evidence_in_the_same_response` | 直接呼叫 `save_snapshot`（21 個位置參數）與 `evaluate`，用 `result[0]`、`[1]`、`[3]` |
| `tests/test_data_workspace_ui_p011.py`（`_save`、`test_units_table_prefills_default_codes_keeps_inputs_and_shows_raw_extremes` 等） | `save_snapshot` 22 個位置參數；`units(features, old, parsed)` 3 個參數 |
| `tests/test_candidate_workspace_ui.py::test_callbacks_register_without_duplicate_output_conflict` | `fit_candidate` 失敗時 `result[3]` 為真 |
| `tests/test_line_stop_gap.py`（約 900 行） | `evaluate(...)[0]`；同一個 app 先 `dw.register` 再 `cw.register` |
| `tests/test_storage_ui.py::test_every_reader_survives_missing_or_corrupt_storage[catalog-*]` | 假 app 直接呼叫 `catalog(0, 0, 'data')` |
| `tests/test_ui_common_g1.py::test_ts1_every_result_area_registers_autoscroll_and_exists` | 逐一檢查 `wb.AUTOSCROLL_TARGETS` 在版面且恰好註冊一次 |
| `tests/test_ui_common_g1.py::test_tk1_every_long_computation_owns_its_own_lock` | `api_pull` 的鎖擁有者是 `save`（本批不改 `running=`） |
| `tests/test_data_workspace_invalid.py`（BASELINE identity）、`tests/test_data_workspace_time.py`（OLD identity） | 鎖住資料版本身分；本批加的表頭不得進身分 |

沒有任何既有測試直接呼叫 `api_sources` 的 `save` callback、`choose_action` 或 `show`（grep `tests/`）。

---

## 3. 修改步驟（依施工順序）

### 3.0 動工前檢查（任何一條不符就停下回報，不要自己換做法）

1. `git log --oneline` 記下目前 HEAD；`git status` 乾淨。正常照 README §2.2 在 UI-L4 之後做，L2–L4 已 commit，照 2、3 做相容檢查。若使用者指示提前做（定稿 §9：G4 只依賴 G1），L2–L4 還沒 commit 也可以做：2、3 照做，並在 `progress_log.md` 記一筆「提前做、L2–L4 尚未 commit」。
2. 以函式名確認下列仍存在、簽名與 §2 相同：`data_workspace.register` 內 `choose_action`、`columns`、`units`、`save_snapshot`、`evaluate`；`candidate_workspace.register` 內 `candidate_catalog`、`reference_info`、`invalidate_plan`、`fit_candidate`、`compare_candidate`；`replay_workspace.register` 內 `show`、`catalog`、`setup`；`api_sources.register` 內 `save`（含 `mapping_states` 15 個）；`DataWorkspace.create_snapshot`；`wb.AUTOSCROLL_TARGETS`、`wb.button`。
3. 對下列每個「元件.屬性」grep 目前有沒有 callback 輸出它：`cw-reference.value`、`rv-source.value`、`rv-snapshot.value`、`dm-mode-col.value`、`dm-campaign-col.value`、`dm-y-col.value`、`dm-check-next`、`cw-next`、`rv-next`、`dm-prefill*`、`dm-last-report`、`dm-last-candidate`。
   - 依據工作樹上都**沒有**。若 L2–L4 已經有人輸出其中一個：本批新增的那個 Output 一律加 `allow_duplicate=True`；該 callback 原本沒有 `prevent_initial_call` 的（`columns`、`candidate_catalog`、`catalog`），改成 `prevent_initial_call='initial_duplicate'`，並在 devlog「與規格不同之處」記一筆（T-W4e 的 (4) 照樣成立：Dash 在 `_callback_list` 對 `'initial_duplicate'` 也記 `False`）。
   - 若 L4 的步驟條（`_open_step`）已經在切資料管理時寫 `cw-reference`／`rv-source`／`rv-snapshot` 的值、或已有 `{'type': 'dm-next', …}` 按鈕：**停下回報**（兩批的帶入規則要先對齊）。
4. 確認 `dm-action` 的選項值仍是 `check`／`candidate`／`validate`，`rv-source` 的值仍以 `candidate:`／`report:` 開頭。

### 3.1 先寫測試、確認紅

照 §5 建 `tests/test_ui_next_step_g4.py`，在未改的程式上跑，確認 §5 標「紅」的都紅、而且紅的原因是「功能還沒有」——斷言失敗、找不到 callback 名稱（`KeyError`，例如 `next_step`）、`wb.next_buttons` 等屬性不存在（`AttributeError`），或 callback 參數個數不對（`TypeError`，例如以 7 個目前選擇呼叫舊的 `columns(parsed)`）都屬預期；**不是** import 錯誤。標「綠」的（防退化）照綠。

### 3.2 `src/health_index/deploy/data_workspace.py`：`DataWorkspace.create_snapshot` 記表頭

- 位置：`rec = dict(id=uuid4().hex, identity=identity, …)`（1048–1049）。
- 改動：在 `rec` 加一個鍵 `header=list(raw.columns)`（`raw` 是同一個函式開頭 `self.read_upload(upload_id, **parse)` 的結果；`read_table` 已把欄名轉成去頭尾空白的字串，和 `parse_file` 存進 `dm-parsed['columns']` 的是同一套規則）。
- **不得**把 `header` 放進 `identity` 的雜湊（`_json(dict(upload=…, mapping=spec, parse=parse, data_digest=digest))` 一字不改）。
- `INSERT OR IGNORE` 不改：同身分的舊紀錄（本批之前存的、沒有 header）照樣回傳舊 body，不補寫。
- docstring 末尾加一句：「2026-10 畫面流程定稿 G4（§6 B5-3）：另記原檔表頭 ``header``（欄名清單，依原檔順序；不在身分裡，舊紀錄沒有這個鍵）供『表頭完全相同就帶入欄位設定』比對。」
- API 抓歷史資料（`ingest.pull_history`）與精靈 API 抓取都經過 `create_snapshot`，自動一起記。
- 鍵名 `header`（欄名清單）與 `parse['header_row']`（表頭所在列，整數）不同，不要混用。

### 3.3 `frontend/workbench.py`

1. import：`from dash import dcc, html, Output` 改成 `from dash import Output, ctx, dcc, html`；另加 `from dash.exceptions import MissingCallbackContextException`。
2. `AUTOSCROLL_TARGETS`（240）在尾端加三個：`"dm-check-next", "cw-next", "rv-next"`；上方註解加一句「G4：資料管理『下一步』捲到目的區塊最上方（區塊標題之前）的『接續上一步』提示（`data_workspace.next_step` 寫）」。`wb.shell` 會自動多三個 `pg-scroll-*` Store，`demo_app` 的註冊迴圈不必改。
3. 在 `autoscroll_js` 之後、`window_guidance` 之前新增一個區塊（照抄）：

```python
# ---------------- 畫面流程定稿 G4 §6 B5-5：資料管理結果訊息內的「下一步」 ----------------
# 鍵＝產生結果的動作（按鈕 id 的 from）；值＝((要切到的 dm-action, 按鈕文字), …)。
NEXT_STEPS = {
    "save": (("check", "下一步：用原模型檢查這份資料"),),
    "check": (("candidate", "下一步：用這份資料建立候選（新基準）"),
              ("validate", "下一步：保留原模型，驗證並換首頁使用的資料")),
    "compare": (("validate", "下一步：驗證這個候選並選擇首頁使用版本"),),
}


def next_buttons(source, *, ref, snapshot):
    """結果訊息內的「下一步」按鈕列（§6 B5-5）。按下由 data_workspace.next_step 切換「接下來要做什麼？」、帶入剛產生的
    物件（ref＝資料版本／檢查報告／候選的 id，snapshot＝它所屬的資料版本 id）並捲到那一步。id 帶 from：同一頁上檢查結果
    與比較結果都有「驗證」按鈕，不能撞 id。"""
    return html.Div([button(label, {"type": "dm-next", "action": action, "from": source, "ref": ref, "snapshot": snapshot},
                            primary=True) for action, label in NEXT_STEPS[source]], className="pg-actions")


def triggered_props():
    """這次 callback 是被哪些輸入觸發的（{'dm-last-report.data', …}）。不在 callback 裡（測試或其他程式直接呼叫，例如
    test_storage_ui 呼叫 replay_workspace.catalog）回空集合、不拋例外。"""
    try:
        return set(ctx.triggered_prop_ids)
    except MissingCallbackContextException:
        return set()
```

（已查證：Dash 4.4.1 的 `ctx.triggered_prop_ids` 存在；不在 callback 裡時拋 `MissingCallbackContextException`。）

### 3.4 `frontend/data_workspace.py`

**3.4.1 import**：`from dash import Input, Output, State, ctx, dash_table, dcc, html, no_update` 改成加上 `ALL`。

**3.4.2 模組層新增**（放在 `interrupted_notice` 之後、`layout()` 之前；照抄）：

```python
# ---------- 畫面流程定稿 G4（§6 B5-3、B5-5）：重讀欄位保留、同表頭帶入、下一步 ----------
ROLE_IDS = ('dm-time', 'dm-machine-col', 'dm-product-col', 'dm-mode-col', 'dm-campaign-col', 'dm-y-col', 'dm-features')
ROLE_KEYS = ('timestamp', 'machine_column', 'product_column', 'mode_column', 'campaign_column', 'y_column', 'features')
PREFILL_CONFIRM_LABEL = '我已逐欄核對帶入的欄位角色、參數、單位與無效值代碼'
PREFILL_DETAIL = ('這份檔案的欄位名稱與順序，和這份已保存的資料版本完全相同，所以帶入了它的：時間、機台、產品、操作模式、'
                  '生產段與品質量測欄位的選擇，選了哪些製程參數，以及各參數的單位與儀表無效值代碼。沒有帶入、請自己確認：'
                  '資料版本名稱、原始時間的時區、預期取樣間隔、整份資料的固定機台與產品、無模式欄位時的模式、量測下限與上限。'
                  '逐欄核對後，勾選保存按鈕上方的「' + PREFILL_CONFIRM_LABEL + '」才能保存；再讀一次欄位時，只要帶入的參數還在，'
                  '這段提醒與勾選框都會留著。')
NEXT_TARGETS = {'check': 'dm-check-next', 'candidate': 'cw-next', 'validate': 'rv-next'}
NEXT_HINTS = {  # 按下時「已嘗試帶入」，不宣稱一定選上（之後使用者可能換掉，或選項裡找不到）——請使用者先核對
    ('check', 'save'): '接續剛保存的資料。按下時已把上方「選擇資料版本」設成剛保存的那份，請先核對選到的是不是它。'
                       '接著在下方選「已保存的連續模型版本」，核對參數對應、單位與取樣設定，填核對依據並勾選後按「用所選模型檢查」。',
    ('candidate', 'check'): '接續剛完成的檢查。按下時已把上方「選擇資料版本」設成剛檢查的資料，並讓下方「這份資料的原模型'
                            '檢查報告」選那份報告；請先核對兩處選到的是不是它們（報告欄空著時請自己選）。確認後按「帶入建議時間」。',
    ('validate', 'check'): '接續剛完成的檢查。按下時已把「要驗證的模型來源」設成那份檢查報告（保留原模型）、「本次驗證資料」'
                           '設成剛檢查的資料版本；選項裡找不到時不會更改，請先核對兩處選到的是不是它們。再確認時間範圍與參數'
                           '對應，填核對依據並勾選後按「執行工程驗證並保存」。',
    ('validate', 'compare'): '接續剛完成的比較。按下時已把「要驗證的模型來源」設成這個候選、「本次驗證資料」設成它建立時用的'
                             '資料版本；選項裡找不到時不會更改，請先核對兩處選到的是不是它們。再確認時間範圍與參數對應，'
                             '填核對依據並勾選後按「執行工程驗證並保存」。',
}


def codes_text(values):
    """已保存的無效值代碼（數字是 float、文字是 str）→ 單位表「儀表無效值代碼」那一格的寫法（與 split_codes 可以來回）。
    沒宣告 → ''（**不是**預設代碼：上次刻意刪掉預設代碼的參數，帶入後也要是空的）。"""
    return '、'.join(v if isinstance(v, str) else number_text(v) for v in values or [])


def prefill_source(records, header):
    """新檔表頭與哪一份已存資料版本**完全相同**（§6 B5-3）：欄名與順序都相同才算。records＝DataWorkspace.snapshots()
    （新的在前），回最新一份相符的紀錄；沒有 → None。本批之前保存的資料版本沒有記表頭（沒有 'header' 鍵），永遠不相符。"""
    header = list(header or [])
    if not header:
        return None
    return next((r for r in records or [] if r.get('header') == header), None)


def column_choices(parsed, current, records, previous=None):
    """讀完欄位後各角色選單要選什麼、帶入提醒怎麼處理（§6 B5-3；純函式，columns callback 的本體）。

    parsed＝dm-parsed（不可為 None）；current＝ROLE_IDS 各選單目前的值（同順序）；records＝DataWorkspace.snapshots()；
    previous＝畫面上現有的帶入（dm-prefill）。回 (values, prefill)：values 與 ROLE_IDS 同順序；prefill＝新的帶入來源
    （dict）、沿用的 previous（**同一個物件**；columns 據此讓四個帶入輸出不動）或 None（收起提醒）。
    1. 檔案上傳（有 upload_id、不是 API 試抓），而且目前選的製程參數在新欄位清單裡**一個都沒有**（含還沒選），
       而且有一份已存資料版本的表頭與這次完全相同 → 帶入最新那一份的欄位角色與製程參數；單位與代碼放在 prefill，
       由 units_table 帶入單位表。
    2. 其他情況 → 保留目前選擇中仍在新欄位清單裡的（交集，不再一律清空）；時間、機台、產品沒有可保留的值時，
       照原本規則依欄名自動挑。這時畫面上已有帶入（previous），而且保留下來的製程參數裡還有帶入的參數 → 沿用 previous
       （帶入的單位與代碼還在單位表裡，「要勾核對才能保存」不能因為重讀而消失）；帶入的參數一個都不在了 → None。"""
    names = list(parsed.get('columns') or [])
    current = list(current) + [None] * (len(ROLE_IDS) - len(current))
    kept_features = [c for c in (current[6] or []) if c in names]
    source = None
    if parsed.get('upload_id') and not parsed.get('api') and not kept_features:
        source = prefill_source(records, names)
    if source is not None:
        mapping = source.get('mapping') or {}
        features = [c for c in mapping.get('features') or [] if c in names]
        values = [mapping.get(k) if mapping.get(k) in names else None for k in ROLE_KEYS[:6]] + [features]
        units, codes = mapping.get('units') or {}, mapping.get('invalid_codes') or {}
        prefill = dict(snapshot_id=source['id'], title=source.get('title') or '',
                       units={c: str(units.get(c) or '') for c in features},
                       codes={c: codes_text(codes.get(c)) for c in features})
        return values, prefill
    pick = lambda choices: next((c for c in names if c.lower() in choices), None)  # 與原本 columns 的規則相同
    auto = [pick(['time', 'timestamp', '時間']), pick(['machine', 'machine_id']), pick(['product', 'grade_label'])]
    values = [current[i] if current[i] in names else (auto[i] if i < 3 else None) for i in range(6)] + [kept_features]
    carried = set((previous or {}).get('units') or {})
    return values, (previous if previous and carried & set(kept_features) else None)


def prefill_note(prefill):
    """帶入時的橘字提醒（§6 B5-3）；沒有帶入 → ''。"""
    if not prefill:
        return ''
    return html.Div([html.P(f"已從「{prefill['title']}」帶入欄位設定，請逐欄核對。", style={'color': ORANGE, 'fontWeight': 600}),
                     html.P(PREFILL_DETAIL, className='pg-help')])


def prefill_unconfirmed(prefill, confirm, button='保存資料版本'):
    """帶入的設定還沒勾核對 → 擋下保存的說明文字；不必擋 → None（§6 B5-3，P0-11 Q1「由匯入者核對」）。
    「保存資料版本」（save_snapshot）與「存 API 設定並抓成資料版本」（api_sources 的 save）共用：兩個出口存的是同一份
    畫面上的欄位設定。button＝要再按的那顆按鈕的文字。"""
    if not prefill or 'confirmed' in (confirm or []):
        return None
    return (f"這次的欄位設定是從「{prefill.get('title') or '已保存的資料版本'}」帶入的。請逐欄核對欄位角色、製程參數、單位與"
            f"無效值代碼，勾選「{PREFILL_CONFIRM_LABEL}」後再按一次「{button}」。本次未保存。")


def units_table(features, old, parsed=None, prefill=None):
    """單位表（units callback 的本體；純函式）。同名參數保留已填的單位、代碼、上下限（原本行為）；沒填過、而且這次是
    帶入的參數 → 單位與代碼取帶入來源（上下限不帶）；其餘 → 單位空白、代碼預設 DEFAULT_CODES_TEXT（原本行為）。
    原檔最小／最大一律依這次的 parsed 重算。（名稱刻意不叫 unit_rows：save_snapshot 的參數已叫 unit_rows。）"""
    previous = {r['source']: r for r in old or []}
    extremes = (parsed or {}).get('raw_range') or {}
    carried = prefill or {}

    def extreme(column, k):
        v = extremes.get(column)
        return f'{number_text(v[k])}（第 {v[k + 1]} 列）' if v else '—'
    rows = []
    for c in features or []:
        if c in previous:
            p = previous[c]
            unit, codes, low, high = p.get('unit', ''), p.get('codes', DEFAULT_CODES_TEXT), p.get('low', ''), p.get('high', '')
        elif c in (carried.get('units') or {}):
            unit, codes, low, high = carried['units'][c], (carried.get('codes') or {}).get(c, ''), '', ''
        else:
            unit, codes, low, high = '', DEFAULT_CODES_TEXT, '', ''
        rows.append(dict(source=c, unit=unit, codes=codes, raw_min=extreme(c, 0), raw_max=extreme(c, 2), low=low, high=high))
    return rows


def section_styles(action):
    """「接下來要做什麼？」選了哪一項 →（③ 用既有模型檢查 dm-existing、已保存的檢查報告 dm-existing-reports、
    候選區 cw-panel）的 style。choose_action 與 next_step 共用同一份規則（下一步要在同一次回應裡讓區塊顯示，捲動才看得到）。"""
    hidden = {'display': 'none'}
    if action == 'validate':
        return hidden, hidden, hidden
    return (hidden, hidden, {}) if action == 'candidate' else ({}, {}, hidden)
```

**3.4.3 `layout()`** 四處（不動其他元件）：

1. 第一行 Store 列（312–313）`dcc.Store(id='dm-model-info'), dcc.Download(id='dm-download'),` 之後加一行：
   `dcc.Store(id='dm-prefill'), dcc.Store(id='dm-last-report'), dcc.Store(id='dm-last-candidate'),  # G4 §6 B5-3／B5-4（只存在這個分頁的記憶體）`
2. `html.H3('確認資料的意義'),`（338）之後加 `html.Div(id='dm-prefill-note', role='status'),`。
3. `dm-range-confirm-box` 那個 Div（384–386）之後、`wb.button('保存資料版本', 'dm-save', primary=True)` 之前加：
   `html.Div([dcc.Checklist(id='dm-prefill-confirm', options=[{'label': PREFILL_CONFIRM_LABEL, 'value': 'confirmed'}], value=[])], id='dm-prefill-box', style={'display': 'none'}),`
   （在 `dm-save` 與 `dm-api-save` 兩顆按鈕上方；API 模式只藏 `dm-save`，勾選框照樣看得到。）
4. `dm-existing` 那個 Section 的**第一個子元件**、`html.H2('③ 用既有模型檢查'),`（417）**之前**加 `html.Div(id='dm-check-next', role='status'),`（§2.5：捲動把提示對齊視窗頂端，提示在標題之前，標題才會跟著露出來）。

**3.4.4 `choose_action`**：本體改成 `return section_styles(action)`（裝飾器不變，行為不變）。

**3.4.5 `columns`**（取代 580–587；刪掉區域變數 `role_ids`，改用模組層 `ROLE_IDS`）：

```python
@app.callback([Output(i, 'options') for i in ROLE_IDS] + [Output(i, 'value') for i in ROLE_IDS]
              + [Output('dm-prefill', 'data'), Output('dm-prefill-note', 'children'),
                 Output('dm-prefill-box', 'style'), Output('dm-prefill-confirm', 'value')],
              Input('dm-parsed', 'data'), *[State(i, 'value') for i in ROLE_IDS], State('dm-prefill', 'data'))
def columns(parsed, time=None, machine=None, product=None, mode=None, campaign=None, y=None, features=None,
            previous=None):
    """讀完欄位：重讀時保留交集、表頭與已存資料版本完全相同時帶入（畫面流程定稿 G4 §6 B5-3，規則見 column_choices）。
    讀取失敗或試抓沒有資料（dm-parsed＝None）→ 全部不動：保留畫面上的選擇，不清空。
    沿用畫面上的帶入（帶入的參數還在）→ 橘字、勾選框與勾選狀態都不動：重讀不能讓「要勾核對才能保存」消失。"""
    if not parsed:
        return [no_update] * (2 * len(ROLE_IDS) + 4)
    try:
        records = store().snapshots()
    except Exception:  # 資料工作區讀不到：不帶入，照交集規則（讀不到的原因由頁面頂端 dm-catalog-message 說明）
        records = []
    values, prefill = column_choices(parsed, (time, machine, product, mode, campaign, y, features), records, previous)
    names = list(parsed.get('columns') or [])
    if prefill is not None and prefill is previous:
        carried = [no_update] * 4
    else:  # 新的帶入（要重新核對）或收起提醒
        carried = [prefill, prefill_note(prefill), {} if prefill else {'display': 'none'}, []]
    return [names] * len(ROLE_IDS) + values + carried
```

- 沒有 `prevent_initial_call`（同原本）；啟動時 `dm-parsed` 是 None → 全部 `no_update`（選單的初始 options 本來就是 `[]`）。
- Dash 傳參順序：Input `dm-parsed`，再 7 個角色選單的值（`ROLE_IDS` 順序），最後 `dm-prefill`。
- 產生新的帶入或收起提醒時把 `dm-prefill-confirm` 清成 `[]`（新的帶入要重新核對）；沿用時不動（未勾的仍未勾、已勾的仍勾著）。
- `prefill is previous` 用 `is`（同一個物件）判斷沿用，不用 `==`：重新帶入同一份（例如先把參數全部取消再讀）內容會相同，但那是新的帶入，要清勾選重新核對。

**3.4.6 `units`**：裝飾器多一個 State，本體改呼叫純函式：

```python
@app.callback(Output('dm-units', 'data'), Input('dm-features', 'value'), State('dm-units', 'data'), State('dm-parsed', 'data'),
              State('dm-prefill', 'data'))
def units(features, old, parsed=None, prefill=None):
    return units_table(features, old, parsed, prefill)
```

（`tests/test_data_workspace_ui_p011.py` 以 3 個參數呼叫，第 4 個預設 None，行為與原本逐欄相同。）
`columns` 每次都會輸出 `dm-features.value`；已讀碼查證 dash-renderer 對回應裡的**每個**屬性都觸發下游 callback（`dash_renderer.dev.js` executedCallbacks「Add callbacks for modified inputs」用 `keys(props)`，不比對值是否相同），所以保留同一組參數時 `units` 仍會重跑、原檔最小／最大跟著新檔更新（瀏覽器行為驗證再確認，§10-4）。`units` 讀到的 `dm-prefill` 是 `columns` 同一次回應寫入後的值（Dash 先套用整個回應再呼叫下游）。

**3.4.7 `save_snapshot`**（610–638）：

- 裝飾器的 State 清單尾端（`('dm-range-confirm','value')` 之後）加 `('dm-prefill','data'), ('dm-prefill-confirm','value')`。
- 簽名尾端加參數：`…, unit_rows, range_confirm=None, prefill=None, prefill_confirm=None)`（既有測試以 21、22 個位置參數呼叫，不受影響）。
- 在 `validate_preview(parsed, upload_id, parse)` 之後、組 `spec` 之前加：

```python
            blocked = prefill_unconfirmed(prefill, prefill_confirm)  # §6 B5-3：帶入的設定要匯入者逐欄核對並勾選
            if blocked:
                raise ValueError(blocked)
```

  （由既有的 `except Exception` 接住 → `wb.notice('尚未保存', …, 'warning')`，其餘輸出 `no_update`，與其他擋下原因同一個出口。）
- 成功時第一個輸出由 `save_message(rec)` 改成 `html.Div([save_message(rec), wb.next_buttons('save', ref=rec['id'], snapshot=rec['id'])])`；其他五個輸出不變。
- 保存成功後**不**清 `dm-prefill`／勾選（帶入提醒仍正確；沒有新增輸出）。

**3.4.8 `evaluate`**（765–784）：

- 裝飾器 Outputs 尾端加 `Output('dm-last-report', 'data')`（這個屬性的主要擁有者，不加 allow_duplicate）。
- `if not n: return (no_update,) * 5`。
- 成功回傳改成：

```python
            return (html.Div([wb.notice('檢查完成並已保存報告', '下方報告固定使用本次資料及模型。首頁、現役模型與正式告警均未改動。'),
                              wb.next_buttons('check', ref=report['id'], snapshot=snapshot_id)]),
                    report['id'], uuid4().hex, report_choices(store().reports()), dict(id=report['id'], snapshot_id=snapshot_id))
```

- 失敗回傳尾端加一個 `no_update`（訊息、`stop_gap_fix_button` 不變）。
- `dm-last-report` 只有候選區 `candidate_catalog` 讀（§3.5.4）；驗證區**不**讀（§3.6.2：檢查完成不改驗證區的選擇）。

**3.4.9 新 callback `next_step`**（放在 `choose_action` 之後）：

```python
@app.callback(Output('dm-action', 'value', allow_duplicate=True),
              *[Output(NEXT_TARGETS[a], 'children') for a in ('check', 'candidate', 'validate')],
              Output('dm-existing', 'style', allow_duplicate=True), Output('dm-existing-reports', 'style', allow_duplicate=True),
              Output('cw-panel', 'style', allow_duplicate=True), Output('rv-panel', 'style', allow_duplicate=True),
              Output('dm-source-preview', 'style', allow_duplicate=True),
              Output('dm-import-section', 'open', allow_duplicate=True),
              Output('dm-snapshot', 'value', allow_duplicate=True), Output('dm-last-report', 'data', allow_duplicate=True),
              Output('rv-source', 'value', allow_duplicate=True), Output('rv-snapshot', 'value', allow_duplicate=True),
              Input({'type': 'dm-next', 'action': ALL, 'from': ALL, 'ref': ALL, 'snapshot': ALL}, 'n_clicks'),
              State('dm-snapshot', 'value'), State('rv-source', 'options'), State('rv-snapshot', 'options'),
              State('rv-source', 'value'), State('rv-snapshot', 'value'), prevent_initial_call=True)
def next_step(clicks, current_snapshot=None, source_options=None, snapshot_options=None, current_source=None,
              current_rv_snapshot=None):
    """結果訊息內的「下一步」（畫面流程定稿 G4 §6 B5-5）：切換「接下來要做什麼？」、在同一次回應裡讓目的區塊顯示
    （與 choose_action／replay_workspace.show 同一份規則），在目的區塊最上方寫「接續上一步」（§1.4 自動捲動的目標），
    並重新帶入剛產生的物件：建立候選＝資料版本＋檢查報告（dm-last-report，由 candidate_catalog 選上）；用原模型檢查＝
    資料版本；驗證＝直接寫驗證區的來源與資料版本（rw.pick_source：選項裡沒有就不動、與目前相同就不寫）。
    重新掛載的按鈕（n_clicks 0）不動作。"""
    t = ctx.triggered_id
    if not isinstance(t, dict) or not ctx.triggered[0].get('value'):
        return (no_update,) * 14
    action, source, ref, snapshot = t.get('action'), t.get('from'), t.get('ref'), t.get('snapshot')
    text = NEXT_HINTS.get((action, source))
    if text is None:
        return (no_update,) * 14
    hint = wb.notice('接續上一步', text)
    hints = [hint if a == action else '' for a in ('check', 'candidate', 'validate')]
    bring_snapshot = snapshot if action in ('check', 'candidate') and snapshot != current_snapshot else no_update
    last_report = dict(id=ref, snapshot_id=snapshot) if (action, source) == ('candidate', 'check') else no_update
    if action == 'validate':  # 檢查報告＝保留原模型；比較＝那個候選
        picked = rw.pick_source(('report:' if source == 'check' else 'candidate:') + str(ref), snapshot,
                                [o['value'] for o in source_options or []], [o['value'] for o in snapshot_options or []],
                                current_source, current_rv_snapshot)
    else:
        picked = (no_update, no_update)
    return (action, *hints, *section_styles(action), *rw.panel_state(action), bring_snapshot, last_report, *picked)
```

- 14 個輸出，順序：`dm-action.value`、`dm-check-next.children`、`cw-next.children`、`rv-next.children`、`dm-existing.style`、`dm-existing-reports.style`、`cw-panel.style`、`rv-panel.style`、`dm-source-preview.style`、`dm-import-section.open`、`dm-snapshot.value`、`dm-last-report.data`、`rv-source.value`、`rv-snapshot.value`（T-W4e 逐字比對）。
- 沒有 `running=`（只是切換與帶入，不計算；不鎖整頁）。
- 為什麼要直接寫顯示樣式：見 §2.5。`choose_action`／`show` 之後也會因 `dm-action` 改變而寫同樣的值（冪等）。
- 為什麼要「重新」帶入：產生當下的自動選取（§3.5、§3.6）之後，使用者可能換過資料版本、另外做了檢查或建了別的候選；按鈕代表「這一份」，按下時要回到這一份。
- 驗證區的值直接由這裡寫（不經 `dm-last-report`）：檢查完成不能改驗證區的選擇（§3.6.2），只有按「下一步：保留原模型，驗證…」時才帶入那份報告。選項（`rv-source`、`rv-snapshot` 的 options）在檢查／比較完成時已由 `catalog` 因 `dm-refresh` 重算，不必同一次回應再寫選項。
- 「下一步」的提示文字不宣稱一定選上（`NEXT_HINTS` 註解）；提示不會自動清除（§10-11）。

### 3.5 `frontend/candidate_workspace.py`

**3.5.1 import**：`from dash import Input, Output, State, dcc, html, no_update`（不變；`no_update` 已有）。

**3.5.2 `layout()`**：第一個 Section 的**第一個子元件**、`html.H2('③ 用新資料建立候選模型'),`（77）**之前**加 `html.Div(id='cw-next', role='status'),`。

**3.5.3 新純函式**（放在 `choices` 之後）：

```python
def auto_reference(report_ids, snapshot_id, current, last_report, *, fresh):
    """「這份資料的原模型檢查報告」要不要自動選（畫面流程定稿 G4 §6 B5-4）。回要寫入的值，或 no_update（不動）。

    report_ids＝這份資料（snapshot_id）的檢查報告 id；last_report＝dm-last-report（{id, snapshot_id}，剛完成或剛按「下一步」
    的那份）；fresh＝這次是 dm-last-report 改變觸發的。
    1. fresh 而且剛完成的那份屬於這份資料 → 選它（剛完成的優先，即使原本選了別份）。
    2. 目前選的仍是這份資料的報告 → 不動（不蓋掉使用者手動選的）。
    3. 剛完成的那份屬於這份資料 → 選它。
    4. 這份資料只有一份報告 → 選它。
    5. 其他（沒有、或多份且不是剛完成的）→ 目前有值就清成 None，沒值就不動；說明由 reference_info 寫。"""
    last = (last_report or {}).get('id') if (last_report or {}).get('snapshot_id') == snapshot_id else None
    last = last if last in report_ids else None
    if fresh and last:
        return no_update if last == current else last
    if current in report_ids:
        return no_update
    if last:
        return last
    if len(report_ids) == 1:
        return report_ids[0]
    return no_update if current is None else None
```

**3.5.4 `candidate_catalog`**（245–252）：

```python
@app.callback(Output('cw-reference', 'options'), Output('cw-candidate', 'options'), Output('cw-comparison', 'options'),
              Output('cw-reference', 'value'),
              Input('dm-snapshot', 'value'), Input('dm-refresh', 'data'), Input('screen', 'data'),
              Input('dm-last-report', 'data'), State('cw-reference', 'value'))
def candidate_catalog(snapshot_id, refresh, screen, last_report=None, current=None, triggered=None):
    w = store()
    reports = [r for r in w.reports() if r['snapshot_id'] == snapshot_id]
    refs = [...原本的寫法不變...]
    fresh = 'dm-last-report.data' in (wb.triggered_props() if triggered is None else set(triggered))
    value = auto_reference([r['id'] for r in reports], snapshot_id, current, last_report, fresh=fresh)
    return refs, choices([c for c in w.candidates() if c['snapshot_id'] == snapshot_id]), choices(w.comparisons()), value
```

- `triggered` 是給測試直接傳的關鍵字參數（Dash 不會傳；同 `demo_app._wiz_bind` 的寫法）。
- 不加 `prevent_initial_call`（同原本；啟動時 current 為 None、沒有報告 → `no_update`）。
- options 與 value 在同一次回應（避免 Dropdown 收到選項外的值把它清掉）。
- **已知且預期**：自動選上報告（`cw-reference.value` 被寫）會觸發既有的 `invalidate_plan`（§2.3），候選區「預覽範圍」下方顯示「請重新預覽範圍：資料或時間已變更；上一次確認已清除。」。**不改 `invalidate_plan`**：參考報告換了，之前預覽的範圍與勾選本來就不該沿用（同一條既有規則也在換資料版本時清除）。`auto_reference` 與目前相同時回 `no_update`，所以每次 `dm-refresh` 不會觸發這個清除。

**3.5.5 `reference_info`**（254–266）只改「沒選報告」那一支：

```python
if not report_id or not snapshot_id:
    try:
        n = len([r for r in store().reports() if r['snapshot_id'] == snapshot_id]) if snapshot_id else 0
    except Exception:
        n = 0
    if n >= 2:
        return wb.notice(f'這份資料有 {n} 份檢查報告，請選一份',
                         '剛完成的檢查會自動選上；這份資料只有一份檢查報告時也會自動選上。其他時候請自己選要沿用哪一份'
                         '（各份可能用了不同的原模型或核對設定）。'), [], None
    return wb.notice('先選原模型檢查報告', '若沒有選項，請先用原模型檢查上方所選資料，保存報告後再回來。'), [], None
```

**3.5.6 `fit_candidate`**（327–340）：Outputs 尾端加 `Output('dm-last-candidate', 'data')`（主要擁有者）；成功回傳尾端加 `dict(id=candidate['id'], snapshot_id=snapshot_id)`；失敗回傳尾端加 `no_update`。訊息文字不變（「下一步：在下方按「用較晚資料比較」」已指出下一步，§1）。

**3.5.7 `compare_candidate`**（361–371）：Outputs 尾端加 `Output('dm-last-candidate', 'data', allow_duplicate=True)`（已有 `prevent_initial_call=True`）。成功回傳改成：

```python
            return (html.Div([wb.notice('比較已保存', '下方結果只描述差異；沒有自動評定較佳模型或啟用。'),
                              wb.next_buttons('compare', ref=candidate_id, snapshot=candidate['snapshot_id'])]),
                    choices(w.comparisons()), report['id'], uuid4().hex,
                    dict(id=candidate_id, snapshot_id=candidate['snapshot_id']))
```

失敗回傳尾端加 `no_update`。（比較完成也重新記一次「剛處理的候選」：驗證區自動帶入指向這個候選。）
`comparison_view` 內原本那句「下一步：切換「驗證與使用版本」」不改（重開舊比較報告時仍適用）。

### 3.6 `frontend/replay_workspace.py`

**3.6.1 `layout()`**：第一個 Section 的**第一個子元件**、`html.H2('③ 驗證資料與模型'),`（187）**之前**加 `html.Div(id='rv-next', role='status'),`。

**3.6.2 新純函式**（放在 `selection` 之後；照抄）：

```python
def panel_state(action):
    """「接下來要做什麼？」→（驗證區 rv-panel 的 style、② 查看已保存的資料 dm-source-preview 的 style、① 加入另一份資料
    是否展開）。show 與 data_workspace.next_step 共用同一份規則。"""
    return ({}, {'display': 'none'}, False) if action == 'validate' else ({'display': 'none'}, {}, True)


def pick_source(value, snapshot_id, source_values, snapshot_values, current_source=None, current_snapshot=None):
    """驗證區「要驗證的模型來源」「本次驗證資料」要寫入的值（畫面流程定稿 G4 §6 B5-4／B5-5；純函式）。回 (來源值,
    資料版本值)，不動的是 no_update。選項裡沒有（已刪或讀不到）→ 兩個都不動；與目前相同 → 那一個不寫（寫了會讓 setup
    重設驗證範圍、changed_contract 清掉核對勾選）。auto_source 與 data_workspace.next_step 共用。"""
    if value not in (source_values or []) or snapshot_id not in (snapshot_values or []):
        return no_update, no_update
    return (no_update if value == current_source else value, no_update if snapshot_id == current_snapshot else snapshot_id)


def auto_source(last_candidate, triggered, source_values, snapshot_values, current_source=None, current_snapshot=None):
    """驗證區自動帶入剛建好或剛比較完的候選與它建立時用的資料版本（畫面流程定稿 G4 §6 B5-4）。只在 dm-last-candidate
    這次有改變時帶入；其他觸發（dm-refresh 等每次寫入都會有）一律不動，以免蓋掉使用者手動選的來源與資料。
    剛完成的檢查報告**不**在這裡帶入：檢查完成不改驗證區的選擇；要驗證那份報告時按檢查結果裡的「下一步：保留原模型，
    驗證…」，由 data_workspace.next_step 直接帶入。"""
    if 'dm-last-candidate.data' not in triggered or not last_candidate:
        return no_update, no_update
    return pick_source('candidate:' + last_candidate['id'], last_candidate['snapshot_id'], source_values, snapshot_values,
                       current_source, current_snapshot)
```

**3.6.3 `show`**（354–356）：本體改成 `return panel_state(action)`（裝飾器不變）。

**3.6.4 `catalog`**（358–368）：

```python
@app.callback(Output('rv-source', 'options'), Output('rv-snapshot', 'options'), Output('rv-report', 'options'),
              Output('rv-process', 'options'), Output('rv-source', 'value'), Output('rv-snapshot', 'value'),
              Input('dm-refresh', 'data'), Input('registry-refresh', 'data'), Input('screen', 'data'),
              Input('dm-last-candidate', 'data'), State('rv-source', 'value'), State('rv-snapshot', 'value'))
def catalog(_r, _rr, screen, last_candidate=None, current_source=None, current_snapshot=None, triggered=None):
    if screen != 'data': return (no_update,) * 6
    sources = …（原本兩行不變）
    processes = …（原本 try/except 不變）
    snapshots = choices(store.snapshots())
    picked = auto_source(last_candidate, wb.triggered_props() if triggered is None else set(triggered),
                         [o['value'] for o in sources], [o['value'] for o in snapshots], current_source, current_snapshot)
    return (sources, snapshots, choices(store.validations()), processes, *picked)
```

- `tests/test_storage_ui.py` 的 `catalog(0, 0, 'data')` 照樣可呼叫（不在 callback 裡 → `triggered_props()` 回空集合 → 不帶入）。
- **不**以 `dm-last-report` 為 Input（設計 B5-4 只寫候選；檢查完成不改驗證區，見 `auto_source` docstring）。
- 不加 `prevent_initial_call`（同原本）。

### 3.7 `frontend/api_sources.py`：`save` 加帶入核對關卡、成功訊息加下一步

1. `register` 開頭的 import（`try` 與 `except ImportError` 兩支都改）：`declaration_fields, preview_extras, save_message, snapshot_choices` 改成 `declaration_fields, preview_extras, prefill_unconfirmed, save_message, snapshot_choices`。
2. `save` 的裝飾器：`State("dm-api-reason", "value"), *mapping_states,` 之後加 `State("dm-prefill", "data"), State("dm-prefill-confirm", "value"),`（`mapping_states` 本身不改，`save_and_pull` 的解包不受影響）。
3. `save` 本體：`if not n: …` 之後改成：

```python
        form = _form(values[:len(_FIELDS)])
        start, end, by, reason = values[len(_FIELDS):len(_FIELDS) + 4]
        tail = len(_FIELDS) + 4 + len(mapping_states)
        mapping_values = values[len(_FIELDS) + 4:tail]
        prefill, prefill_confirm = (list(values[tail:]) + [None, None])[:2]  # G4：直接呼叫（測試）沒傳＝沒有帶入
        blocked = prefill_unconfirmed(prefill, prefill_confirm, "存 API 設定並抓成資料版本")
        if blocked:  # 畫面流程定稿 G4 §6 B5-3：與「保存資料版本」同一個關卡（存的是同一份畫面上的欄位設定）
            return (wb.notice("尚未保存", blocked, "warning"), no_update, no_update, no_update, no_update, no_update, no_update)
        out = save_and_pull(…原本的呼叫不變…)
```

4. 成功訊息 `msg = html.Div([wb.notice("已從 API 抓成資料版本", out["text"]), save_message(rec)])`（379）改成
   `msg = html.Div([wb.notice("已從 API 抓成資料版本", out["text"]), save_message(rec), wb.next_buttons("save", ref=rec["id"], snapshot=rec["id"])])`。其他不動。

為什麼 API 出口也要擋：API 試抓本身不會產生帶入（§3.4.2 規則 1），但使用者可能先上傳檔案得到帶入（未勾核對），再切到「從 API 取得」試抓欄名重疊的資料——帶入的參數保留下來（§3.4.5 沿用），單位與代碼仍是帶入的；只擋檔案出口等於留一個不用核對的出口。

### 3.8 收尾順序

1. 跑新測試全綠；再跑 §2.7 列的既有測試檔，全綠（**不得改它們的期望值**；紅了代表沒照規格把新輸出／新參數接在尾端，回頭修實作）。
2. 全套測試、型別比對（淨新增 0）、變異測試（§5.3）、獨立複審（≥2 視角）、行為驗證（§7）、文件（§8），照 `batch_protocol.md`。

---

## 4. 資料格式

| 項目 | 變更 | 舊資料怎麼讀 |
|---|---|---|
| `data/workspace/catalog.sqlite3` 的 `snapshots.body` | **加法**：新存的資料版本多一個鍵 `header`（list[str]，原檔欄名，依原檔順序）。不在 `identity` 裡，`identity`、`data_sha256` 與改動前逐位元相同（`test_data_workspace_invalid`、`test_data_workspace_time` 的基準照綠；T-W2d 直接比對舊公式）。 | 本批之前的紀錄沒有 `header`：照常讀、照常用；只是不會被拿來「帶入欄位設定」（G4-2）。**不回填、不改寫**任何既有紀錄。舊版程式讀新紀錄：多一個鍵，沒有程式會因此失敗（`read_snapshot`、`workspace_datasets`、`storage` 都只讀需要的鍵）。 |
| 瀏覽器 Store `dm-prefill`（`{snapshot_id, title, units, codes}`）、`dm-last-report`、`dm-last-candidate`（`{id, snapshot_id}`） | 新增；`dcc.Store` 預設（記憶體），重新整理就清空，不寫檔。 | — |
| 待辦檔、稽核、登錄、驗收紀錄、工作區 binding、API 設定 | 不變 | — |

**不得改字面的字串**（被程式比對、被既有測試斷言、或已寫進存檔）：

- `dm-action` 選項值 `check`／`candidate`／`validate`（`section_styles`、`panel_state`、`NEXT_TARGETS`、`replay_workspace.navigate` 都比對）。
- `rv-source` 值的前綴 `candidate:`／`report:`（`ReplayWorkspace.source` 解析；`pick_source`、`next_step` 組字）。
- 勾選框的值 `confirmed`、`DEFAULT_CODES_TEXT`（`-9999、-99999、99999`）。
- 既有訊息標題：「資料版本已保存」「檢查完成並已保存報告」「候選已保存，未啟用」「比較已保存」「尚未保存」「檢查未完成」「已從 API 抓成資料版本」（既有測試斷言）。
- 本批新字串（§3.3、§3.4.2、§3.5.5）照寫，G5a／G5b 之前不改。

---

## 5. 測試計畫

### 5.1 新檔 `tests/test_ui_next_step_g4.py`

**檔頭**：模組 docstring 寫 WHY 總述（T4 每月重選參數與單位、重讀欄位清空、檢查完沒有下一步、T5 三次重選；使用者裁決 Q2「不用重選、沒有死路」；P0-11 Q1「帶入的設定由匯入者核對」）。因為會 import `frontend.demo_app`（T-W4c、T-W4e），照 `tests/test_ui_residue_g2.py` 開頭加：

```python
from frontend import demo_app as ui
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
assert not os.path.abspath(ui._MODELS_DIR).startswith(os.path.join(_ROOT, "data"))
assert not os.path.abspath(ui._DATA_DIR).startswith(os.path.join(_ROOT, "data"))
```

**沿用的 fixture 與 helper**：
- `from test_replay_workspace import ready, case  # noqa: F401`（pytest fixtures；`case` 由 `test_candidate_workspace` 定義、`test_replay_workspace` 已 import，同 `test_replay_workspace_ui.py` 的寫法）。
- `from p011_fixtures import FEATURES, UNITS, fx3_frame, spec`。
- `from health_index.deploy.data_workspace import DataWorkspace, _digest, _json, canonical_mapping`；`from frontend import api_sources, workbench as wb, data_workspace as view, candidate_workspace as cw, replay_workspace as rw`。
- **資料夾規則**：`case`、`ready` 兩個 fixture 用 `tmp_path` **本身**（寫 `workspace/`、`old.joblib`、`registry.json`）。本檔自己的 helper **一律接收明確的子資料夾**，不得直接用 `tmp_path`，否則同一條測試同時用 fixture 與 helper 時 `registry.json` 互相覆蓋（審查時實測：`evaluate` 丟「找不到可使用的模型版本」）。固定用：`_sept_oct(tmp_path / 'sep')`、`_evaluated(tmp_path / 'ev')`、`_dw_calls(tmp_path / 'nb')`（只要 callback、不需要資料時）、T-W2d 用 `tmp_path / 'id'`。
- 本檔自己的 helper（照下列名稱）：
  - `_dw_calls(root, registry=None, models=None)`：`Dash(__name__)`＋`view.register(app, data_dir=root, registry_path=registry or root / 'registry.json', models_dir=models or root)`，回 `{v['callback'].__name__: v['callback'].__wrapped__ for v in app.callback_map.values()}`（`view.register` 內也註冊 cw、rw、api 的 callback）。
  - `_rw_calls(w, root)`：同 `tests/test_replay_workspace_ui.py::_calls`。
  - `_cw_calls(root)`：`cw.register(app, data_dir=root)`，同上取名。
  - `_walk(node)`、`_text(node)`：同 `tests/test_ui_residue_g2.py`。
  - `_ids(node)`：走全樹收集 `id`；dict id 轉成 `tuple(sorted(id.items()))`。
  - `_next_ids(node)`：只收 `type == 'dm-next'` 的 dict id。
  - `_split(out)`：`columns` 的回傳 → `(out[:7], out[7:14], out[14:18])`（options、values、帶入的四個輸出）。
  - `_output_parts(c)`：同 `tests/test_ui_common_g1.py::_output_parts`（`c["output"].strip(".").split("...")`，每段去掉 `@` 之後）。
  - `_sept_oct(base)`：`w = DataWorkspace(base / 'ws')`；上傳 `fx3_frame()` 為 `sep.csv`、建資料版本 `rec_sep = w.create_snapshot(u1['id'], spec(invalid_codes={'FEED': ['-9999'], 'TEMP': ['99999', 'Bad Input']}), title='9 月 FX3')`；再上傳 `f = fx3_frame(); f['時間'] = pd.date_range('2026-10-01 08:00', periods=len(f), freq='min').strftime('%Y-%m-%d %H:%M:%S')` 為 `oct.csv`（`u_oct`）；回 `(w, rec_sep, u_oct)`。
  - `_oct_parsed(calls, u_oct)`：`calls['parse_file'](1, u_oct['id'], None, 1, 'utf-8-sig', ',')[0]`。
  - `_save_oct(calls, parsed_oct, u_oct, rows, *tail)`：`calls['save_snapshot'](1, parsed_oct, u_oct['id'], None, 1, 'utf-8-sig', ',', '10 月 FX3', '時間', 'Asia/Taipei', 60, '機台', None, '產品', None, None, 'steady', None, None, list(FEATURES), rows, *tail)`（`tail`＝`range_confirm, prefill, prefill_confirm` 依需要給）。
  - `_evaluated(base)`：`base.mkdir(parents=True, exist_ok=True)`；照 `tests/test_data_workspace_ui.py::test_save_and_evaluate_return_selectable_evidence_in_the_same_response` 的前半，把其中的 `tmp_path` 全部換成 `base`（工作區 `base / 'workspace'`、模型 `base / 'model.joblib'`、`base / 'registry.json'`、`models_dir=base`）：建模型、registry、上傳、`save_snapshot`、`model_mapping`、`evaluate`；回 `(calls, workspace, snapshot_id, completed)`（`completed`＝`evaluate` 的回傳）。
  - `_ok_api(rec, seen)`：給 `monkeypatch.setattr(api_sources, 'save_and_pull', …)` 用的假函式：`seen.append(1)` 後回 `{'kind': 'ok', 'snapshot': rec, 'loaded': {'id': 'x', 'revision': 1}, 'text': '抓了 300 筆'}`。
  - `_api_save(calls, *tail)`：`calls['save'](1, None, None, *([None] * (len(api_sources._FIELDS) + 4 + 15)), *tail)`。

**常數**：`ROLES = ('dm-time', 'dm-machine-col', 'dm-product-col', 'dm-mode-col', 'dm-campaign-col', 'dm-y-col', 'dm-features')`、`HEADER = ['時間', 'FEED', 'TEMP', 'PRES', '產品', '機台']`、`HIDDEN = {'display': 'none'}`（測試裡寫死，不 import `view.ROLE_IDS`，讓「還沒實作」時的紅是斷言失敗、不是屬性錯誤）；T-W4e 的 `WIRING`（本節表格下方）。

| # | 測試函式 | 情境 | 斷言 | WHY（拿掉功能必紅） | 目前工作樹 |
|---|---|---|---|---|---|
| T-W1 | `test_tw1_rereading_columns_keeps_the_selection_that_still_exists` | `_dw_calls(tmp_path / 'nb')`（空工作區）。目前選擇：時間 `時間`、機台 `機台`、產品 `產品`、模式 `模式`、生產段 None、品質 `Q`、參數 `['FEED','TEMP','PRES']`。新欄位 `['時間','FEED','TEMP','產品','機台','模式','Q','NEW']`（`PRES` 不見了），`parsed = dict(upload_id='u2', parse={…}, columns=新欄位)`，`columns(parsed, *current)`。另一例：時間欄改名 `Time`、品質欄不見。 | `_split` 後：7 個 options 都等於新欄位；values＝`['時間','機台','產品','模式',None,'Q',['FEED','TEMP']]`；帶入四個輸出＝`[None, '', HIDDEN, []]`。另一例：時間＝`Time`（自動挑）、品質＝None、參數保留。 | 每月重讀欄位（改表頭列、換工作表）不能把 22 個參數清空要重選（報告 T4 重選）；不在新檔的才拿掉。 | 紅 |
| T-W1b | `test_tw1b_failed_reread_keeps_everything_on_screen` | 同上目前選擇，`columns(None, *current)` | 回傳 18 個全是 `no_update` | 讀取失敗（表頭列打錯、編碼錯）不能把畫面上的選擇清掉，否則修好再讀還要重選。 | 紅 |
| T-W1c | `test_tw1c_kept_parameters_keep_units_and_refresh_raw_extremes` | `units(['FEED','TEMP'], 舊表（FEED 單位 t/h、代碼 -9999、下限 0；TEMP 單位 C）, parsed_new（raw_range 新值）)` | FEED／TEMP 的單位、代碼、上下限保留；原檔最小／最大是新 `raw_range` 的值 | 交集保留要連單位一起留；原檔最小／最大要跟著新檔，否則看不出新檔有沒有 -9999。 | 綠（防退化） |
| T-W2 | `test_tw2_same_header_prefills_roles_parameters_units_and_codes` | `w, rec_sep, u_oct = _sept_oct(tmp_path / 'sep')`；`calls = _dw_calls(w.root)`（與 `_sept_oct` 同一個工作區）；`parsed_oct = _oct_parsed(calls, u_oct)`；`columns(parsed_oct, *[None] * 7)`；再 `units(FEATURES, [], parsed_oct, prefill)` | `rec_sep['header'] == HEADER`；values＝`['時間','機台','產品',None,None,None,['FEED','TEMP','PRES']]`；`prefill == {'snapshot_id': rec_sep['id'], 'title': '9 月 FX3', 'units': UNITS, 'codes': {'FEED': '-9999', 'TEMP': '99999、Bad Input', 'PRES': ''}}`（**沒有其他鍵**）；提醒文字含「已從「9 月 FX3」帶入欄位設定，請逐欄核對」且第一段 style 是 `{'color': '#c2410c', 'fontWeight': 600}`；勾選框 style＝`{}`、值＝`[]`；單位表三列的單位＝UNITS、代碼同上、**PRES 代碼是 ''（不是預設代碼）**、上下限 ''。 | 同一個 PI 匯出範本每月的檔，不必重選欄位與單位（T4）；上次刻意不宣告代碼的參數，帶入後不能又被補上預設代碼（會把合法值標成無效）。 | 紅 |
| T-W2b | `test_tw2b_prefilled_settings_need_the_check_before_save` | 接 T-W2 的 rows 與 prefill，`_save_oct(calls, parsed_oct, u_oct, rows, None, prefill, [])`；再以 `['confirmed']` 重送 | 未勾：訊息含「尚未保存」與「逐欄核對」，`len(w.snapshots()) == 1`。已勾：訊息含「資料版本已保存」；`len(w.snapshots()) == 2`；最新一份 `mapping['invalid_codes'] == {'FEED': [-9999.0], 'TEMP': [99999.0, 'Bad Input']}`、`mapping['units'] == UNITS`、`header == HEADER`；訊息裡有 `{'type':'dm-next','action':'check','from':'save','ref':新 id,'snapshot':新 id}`。 | 帶入是別份資料的設定，要匯入者逐欄核對並明確勾選（P0-11 Q1「由匯入者宣告」）；沒勾就存等於讓系統替人宣告。 | 紅 |
| T-W2c | `test_tw2c_no_prefill_when_header_differs_selection_survives_or_api` | 同一個含 `rec_sep` 的工作區，`columns` 分別給：(a) 欄名相同但順序不同；(b) 多一欄 `NEW`；(c) 目前參數 `['FEED']`（新欄位裡有）；(c2) 目前參數 `['OLD_ONLY']`（新欄位裡沒有）；(d) `dict(api=True, upload_id=None, columns=HEADER)`。純函式：(e) `view.prefill_source([{'id':'old','title':'舊','mapping':{}}], HEADER)`；(f) `view.prefill_source([B, A], HEADER)`（兩筆都有 `header=HEADER`） | (a)(b)(c)(d) 帶入輸出＝`[None, '', HIDDEN, []]`；(c) values 參數＝`['FEED']`；(c2) **有帶入**（`prefill['snapshot_id'] == rec_sep['id']`）；(e) None；(f) 回 B（最新）。 | 「完全相同」才帶入（欄位錯位會把別欄當參數）；正在編輯的選擇不能被蓋掉；API 試抓不帶入（那條路畫面寫明不帶）；舊版本沒有表頭不能亂比；取最新一份。 | 紅 |
| T-W2d | `test_tw2d_header_is_not_part_of_the_version_identity` | `w = DataWorkspace(tmp_path / 'id')`；上傳 `fx3_frame()` 為 `fx3.csv`；`rec1 = w.create_snapshot(u['id'], spec())`。舊公式：`old = _digest(_json(dict(upload=u['id'], mapping=canonical_mapping({**spec(), 'header_row': 1}), parse=dict(sheet=None, header_row=1, encoding='utf-8-sig', delimiter=','), data_digest=rec1['data_sha256'])).encode())`。模擬本批之前的紀錄：`sqlite3.connect(w.db)` 執行 `UPDATE snapshots SET body=?, identity=? WHERE id=?`（body＝`_json` 寫回**拿掉 `header`** 的 rec1，identity＝`old`），commit、close；再 `rec2 = w.create_snapshot(u['id'], spec())` | `rec1['header'] == HEADER`；**`rec1['identity'] == old`**；`rec2['id'] == rec1['id']`、`'header' not in rec2`；`len(w.snapshots()) == 1` | 加記表頭不能改變資料版本身分：升級前存的舊紀錄（身分不含表頭）在升級後重存同一份檔、同一組設定，不能變成兩個版本。 | 紅（`header` 斷言） |
| T-W2e | `test_tw2e_reread_after_prefill_keeps_the_check_before_save` | `w, rec_sep, u_oct = _sept_oct(tmp_path / 'sep')`；`calls = _dw_calls(w.root)`；`parsed_oct = _oct_parsed(calls, u_oct)`；`first = columns(parsed_oct, *[None] * 7)`；`values, p = first[7:14], first[14]`；`rows = units(values[6], [], parsed_oct, p)`。(1) 重讀同一份：`again = columns(parsed_oct, *values, p)`。(2) 不勾保存：`_save_oct(calls, parsed_oct, u_oct, rows, None, p, [])`。(3) 換成帶入參數都不在的檔：`parsed_x = dict(upload_id='ux', parse=dict(sheet=None, header_row=1, encoding='utf-8-sig', delimiter=','), columns=['時間', 'A', 'B'])`，`cleared = columns(parsed_x, *values, p)`。(4) API 出口：`seen = []`、`monkeypatch.setattr(api_sources, 'save_and_pull', _ok_api(rec_sep, seen))`；`_api_save(calls, p, [])`，再 `_api_save(calls, p, ['confirmed'])`。 | (1) `again[7:14] == values`；`again[14:18]` 四個都 `is no_update`（橘字、勾選框、勾選狀態不動）；`view.column_choices(parsed_oct, values, w.snapshots(), p)[1] is p`。(2) 訊息含「尚未保存」與「逐欄核對」，`len(w.snapshots()) == 1`。(3) `cleared[14:18] == [None, '', HIDDEN, []]`、`cleared[13] == []`。(4) 未勾：`[0]` 含「尚未保存」與「逐欄核對」、`seen == []`；已勾：`seen == [1]`、`[0]` 含「已從 API 抓成資料版本」。 | 帶入後再按一次「讀取欄位與預覽」（改表頭列、手滑雙擊）不能讓「要勾核對才能保存」消失——單位與無效值代碼仍是帶入的，沒勾就能存等於系統替人宣告（P0-11 Q1）；帶入的參數都不在了才收起；API 存檔是同一份表單的另一個出口，關卡要一樣。 | 紅 |
| T-W3 | `test_tw3_check_report_just_finished_is_selected_for_the_candidate_step` | `case` fixture：`old, frame, imported, root = case`；`inputs = imported()`（一份報告 R1，資料版本 S）；`calls = _cw_calls(old.root)`。第二份報告 R2：再呼叫一次 `imported()`——同一份檔案與設定，資料版本去重回同一個 S，`evaluate` 另存一份新報告，取它的 `report_id`（先斷言兩次的 `snapshot_id` 相同）。 | 只有 R1 時：`candidate_catalog(S, None, 'data', None, None, triggered=set())` 長度 4、`[3] == R1`。有 R1、R2：(i) `triggered={'dm-last-report.data','dm-refresh.data'}`、last＝`{'id': R2, 'snapshot_id': S}`、current＝R1 → `[3] == R2`；(ii) `triggered={'dm-refresh.data'}`、同 last、current＝R1 → `[3] is no_update`；(iii) `triggered={'dm-snapshot.value'}`、last None、current None → `[3] is no_update`；(iv) last＝`{'id': R2, 'snapshot_id': 'OTHER'}`（屬於別份資料）、`triggered={'dm-last-report.data'}`：current＝None → `[3] is no_update`；current＝R1 → `[3] is no_update`；`reference_info(None, S)` 文字含「這份資料有 2 份檢查報告，請選一份」。 | T5 重選 (1)：剛做的檢查報告到候選步驟還要再選一次；但使用者手動選的不能被每次刷新蓋掉；多份時不能亂猜。 | 紅 |
| T-W3b | `test_tw3b_validation_step_gets_the_new_candidate_and_its_data` | `ready` fixture：`w, v, root, inputs, c = ready`；`catalog = _rw_calls(w, root)['catalog']`；`S = inputs['snapshot_id']`；`last = {'id': c['id'], 'snapshot_id': S}` | (i) `catalog(0, 0, 'data', last, None, None, triggered={'dm-last-candidate.data','dm-refresh.data'})` 長度 6、`[4] == 'candidate:' + c['id']`、`[5] == S`，且兩值都在 `[0]`、`[1]` 的選項裡；(ii) 同上但 `triggered={'dm-refresh.data'}` → `[4]`、`[5]` 都 `no_update`；(iii) current 已是 `'candidate:' + c['id']`、`S` → 兩個都 `no_update`；(iv) 不存在的候選 id → 兩個都 `no_update`；(v) `catalog(0, 0, 'data')`（不在 callback 裡）不拋例外、`[4:] == (no_update, no_update)`；(vi) 純函式：`rw.pick_source('report:' + inputs['report_id'], S, (i) 的 [0] 選項值, (i) 的 [1] 選項值)` == `('report:' + inputs['report_id'], S)`；`rw.pick_source('report:nope', S, 同上)` 兩個都 `no_update`。 | T5 重選 (2)(3)：剛建的候選與它用的資料版本到驗證步驟還要再選；每次 dm-refresh 都帶入會蓋掉手動選擇並重設驗證範圍；選項外的值會被 Dropdown 清掉。 | 紅 |
| T-W3c | `test_tw3c_results_record_what_was_just_made` | `calls_ev, _, snapshot_id, completed = _evaluated(tmp_path / 'ev')`；`case` fixture 建候選：`inputs = imported()`、`plan = old.prepare(inputs)`，`out = _cw_calls(old.root)['fit_candidate'](1, plan['id'], S, R1, train_start, train_end, compare_start, compare_end, '', 'engineer', 'note', ['stable','qualified'])`，再 `compare_candidate(1, out[2], S)` | `evaluate` 成功：長度 5、`completed[4] == {'id': completed[1], 'snapshot_id': snapshot_id}`；失敗（`validate_model_selection` 擋下，例如 `info=None`）`[4] is no_update`。`fit_candidate` 成功 `out[4] == {'id': out[2], 'snapshot_id': S}`；失敗（`plan_id=None`）`[4] is no_update`。`compare_candidate` 成功 `[4] == {'id': out[2], 'snapshot_id': S}`；失敗（不存在的候選 id）`[4] is no_update`。 | 「剛產生的物件」要被記下來，自動選取才有依據；失敗不能記（會選到不存在或錯的東西）。 | 紅 |
| T-W4 | `test_tw4_result_messages_carry_next_step_buttons_with_the_new_object` | 本測試內用同樣的 helper 重建（每條測試各自獨立）：保存＝`_sept_oct(tmp_path / 'sep')`＋`rows = units(list(FEATURES), [], parsed_oct)`＋不帶入的 `_save_oct(calls, parsed_oct, u_oct, rows)`；檢查＝`_evaluated(tmp_path / 'ev')`；比較＝`case` fixture＋`fit_candidate`＋`compare_candidate`（同 T-W3c）；失敗訊息＝`save_snapshot` 給錯的 `upload_id`、`evaluate` 給 `info=None`、`compare_candidate` 給不存在的候選 id。API：`monkeypatch.setattr(api_sources, 'save_and_pull', _ok_api(rec, []))`，`_api_save(calls)` | 保存（檔案、API）：`_next_ids` 恰好 `[{'type':'dm-next','action':'check','from':'save','ref':rec id,'snapshot':rec id}]`；檢查：恰好兩顆（`candidate`、`validate`，`from='check'`、`ref=報告 id`、`snapshot=資料版本 id`），按鈕文字＝§3.3 的 `NEXT_STEPS`；比較：恰好一顆（`validate`、`from='compare'`、`ref=候選 id`）；所有失敗訊息 `_next_ids == []`。 | T4、T5「檢查完沒有下一步」的死路；按鈕要指名是哪一份，按了才帶得對。 | 紅 |
| T-W4b | `test_tw4b_next_step_switches_shows_scrolls_and_brings_the_object` | `next_step = _dw_calls(tmp_path / 'nb')['next_step']`；每例 `monkeypatch.setattr(view, 'ctx', SimpleNamespace(triggered_id={'type':'dm-next','action':…,'from':…,'ref':…,'snapshot':'S'}, triggered=[{'value': 1}]))`；`SRC = [{'label':'r','value':'report:R'}, {'label':'c','value':'candidate:C'}]`、`SNAP = [{'label':'s','value':'S'}]` | (i) `candidate`／`check`、ref `R`：`next_step([1], 'OTHER', SRC, SNAP, None, None)` 長度 14；`[0]=='candidate'`；`[1]==''`、`[3]==''`、`_text([2])` 含「接續剛完成的檢查」；`[4:7] == view.section_styles('candidate')`；`[7:10] == rw.panel_state('candidate')`；`[10]=='S'`；`[11]=={'id':'R','snapshot_id':'S'}`；`[12]`、`[13]` 是 `no_update`。(ii) 同上但目前資料版本已是 `S` → `[10] is no_update`。(iii) `validate`／`compare`、ref `C` → `[0]=='validate'`、`_text([3])` 含「接續剛完成的比較」、`[10]`、`[11]` 是 `no_update`、`[12]=='candidate:C'`、`[13]=='S'`、`[4:10]` 是 validate 那組（`rv-panel` 顯示、`dm-import-section` 收起）。(iv) `check`／`save`、ref `S` → 提示在 `[1]`、`[10]=='S'`（目前 `'OTHER'`）、`[11]`、`[12]`、`[13]` 是 `no_update`。(v) `triggered=[{'value': 0}]`（重新掛載）→ 14 個 `no_update`。(vi) `validate`／`check`、ref `R`、目前 `'OTHER'` → `[0]=='validate'`、`_text([3])` 含「接續剛完成的檢查」、`[10]`、`[11]` 是 `no_update`、`[12]=='report:R'`、`[13]=='S'`。(vii) 同 (vi) 但來源選項只有 `candidate:C` → `[12]`、`[13]` 都 `no_update`（提示仍在 `[3]`）；同 (vi) 但目前驗證區已是 `'report:R'`、`'S'` → `[12]`、`[13]` 都 `no_update`。 | 按了要真的帶到正確區塊、帶好那一份、捲過去；區塊要在同一次回應顯示，否則捲動那一刻區塊還隱藏、不會捲；驗證只帶驗證區、不碰候選區的報告；選項外的值不能寫（Dropdown 會清掉、提示卻說帶了）；重新掛載的舊按鈕不能自己跳頁。 | 紅 |
| T-W4c | `test_tw4c_hint_areas_sit_at_the_top_of_their_sections_and_autoscroll` | 走 `view.layout()`、`cw.layout()`、`rw.layout()`；`ui.app._callback_list`；`calls = _dw_calls(tmp_path / 'nb')` 的 `choose_action`、`show` | `dm-check-next` 是 id `dm-existing` 那個 Section 的**第一個子元件**；`cw-next`、`rv-next` 分別是 `cw-panel`、`rv-panel` 底下**第一個 `html.Section` 的第一個子元件**（在 H2 之前）；三者都在 `wb.AUTOSCROLL_TARGETS`，各恰好一個 clientside callback 以「該 id.children＋pg-controls.className」為 Input（同 T-S1 的找法）。字面：`view.section_styles('check') == ({}, {}, HIDDEN)`、`('candidate') == (HIDDEN, HIDDEN, {})`、`('validate') == (HIDDEN, HIDDEN, HIDDEN)`；`rw.panel_state('validate') == ({}, HIDDEN, False)`、`panel_state('check') == panel_state('candidate') == (HIDDEN, {}, True)`。對 `check`／`candidate`／`validate`：`choose_action(a) == view.section_styles(a)`、`show(a) == rw.panel_state(a)`。 | 捲動靠這三個提示區；放錯區塊會捲到看不到的地方，放在標題之後標題會被捲出視窗；下一步與手動切換要顯示同一組區塊——「哪個動作顯示哪些區塊」原本沒有任何測試守。 | 紅 |
| T-W4d | `test_tw4d_next_buttons_never_duplicate_ids_on_the_data_page` | 組一棵樹：`view.layout()`＋`wb.next_buttons('save', ref='S', snapshot='S')`＋`wb.next_buttons('check', ref='R', snapshot='S')`＋`wb.next_buttons('compare', ref='C', snapshot='S')` | `_ids` 沒有重複；`wb.NEXT_STEPS` 的鍵＝`{'save','check','compare'}`、每個 action 都在 `NEXT_TARGETS` 裡、每個 `(action, from)` 都在 `view.NEXT_HINTS` 裡 | 保存、檢查、比較的訊息同時掛在頁面上（不同區塊），id 撞了 Dash 會報錯、按鈕失靈；每顆按鈕都要有對應的提示。 | 紅 |
| T-W4e | `test_tw4e_callback_wiring_matches_the_spec` | 從 `ui.app._callback_list` 依「獨有的輸出」各找出**恰好一個** callback，並以 `ui.app.callback_map[c['output']]['callback'].__name__` 核對名稱：`dm-check-next.children`→`next_step`、`dm-prefill-note.children`→`columns`、`cw-reference.options`→`candidate_catalog`、`rv-process.options`→`catalog`、`dm-eval-message.children`→`evaluate`、`cw-fit-message.children`→`fit_candidate`、`cw-compare-message.children`→`compare_candidate`、`dm-units.data`→`units`；另以 callback 名稱找 `save_snapshot` 與 `save`（名稱在本 app 唯一）。clientside callback 在 `callback_map` 裡沒有 `callback` 鍵，用 `(ui.app.callback_map.get(c['output']) or {}).get('callback')` 先略過（同 `test_line_page_l1` 的寫法）；「獨有的輸出」只比 `_output_parts(c)`，自動捲動的 clientside callback 是以這些容器為 Input，不會被找到。 | (1) `WIRING` 列出的每個 callback：`_output_parts(c)` 逐項等於 `outputs`；`[f"{i['id']}.{i['property']}" for i in c['inputs']]` 等於 `inputs`、state 同理等於 `state`（值是 None 的不比）。(2) next_step 恰好一個 input，`property == 'n_clicks'`，`json.loads(id) == {'type': 'dm-next', 'action': ['ALL'], 'from': ['ALL'], 'ref': ['ALL'], 'snapshot': ['ALL']}`，鍵集合＝`_next_ids(wb.next_buttons('save', ref='S', snapshot='S'))[0]` 的鍵集合。(3) next_step、evaluate、fit_candidate、compare_candidate：`c['output']` 含 `@`（有 allow_duplicate）而且 `c['prevent_initial_call'] is True`；next_step 沒有 `running` 鍵。(4) columns、candidate_catalog、catalog 的 `c['prevent_initial_call'] is False`（載入時要跑，與原本相同）。(5) `save_snapshot` 與 `save` 的 state 最後三個＝`['dm-range-confirm.value', 'dm-prefill.data', 'dm-prefill-confirm.value']`。 | 直接呼叫函式的測試看不到接線：輸出宣告順序與回傳順序不一致、按鈕 id 的鍵和 pattern 對不上（瀏覽器裡按了沒反應）、漏設 prevent_initial_call、驗證區又接回 dm-last-report，全部其他測試仍會綠。 | 紅 |

**T-W4e 的 `WIRING`**（測試檔內照抄；`ROLES` 見上方常數）：

```python
WIRING = {
    'next_step': dict(
        outputs=['dm-action.value', 'dm-check-next.children', 'cw-next.children', 'rv-next.children',
                 'dm-existing.style', 'dm-existing-reports.style', 'cw-panel.style', 'rv-panel.style',
                 'dm-source-preview.style', 'dm-import-section.open', 'dm-snapshot.value', 'dm-last-report.data',
                 'rv-source.value', 'rv-snapshot.value'],
        inputs=None,  # pattern，(2) 另外檢查
        state=['dm-snapshot.value', 'rv-source.options', 'rv-snapshot.options', 'rv-source.value', 'rv-snapshot.value']),
    'columns': dict(
        outputs=[f'{i}.options' for i in ROLES] + [f'{i}.value' for i in ROLES]
                + ['dm-prefill.data', 'dm-prefill-note.children', 'dm-prefill-box.style', 'dm-prefill-confirm.value'],
        inputs=['dm-parsed.data'], state=[f'{i}.value' for i in ROLES] + ['dm-prefill.data']),
    'units': dict(outputs=['dm-units.data'], inputs=['dm-features.value'],
                  state=['dm-units.data', 'dm-parsed.data', 'dm-prefill.data']),
    'candidate_catalog': dict(
        outputs=['cw-reference.options', 'cw-candidate.options', 'cw-comparison.options', 'cw-reference.value'],
        inputs=['dm-snapshot.value', 'dm-refresh.data', 'screen.data', 'dm-last-report.data'],
        state=['cw-reference.value']),
    'catalog': dict(
        outputs=['rv-source.options', 'rv-snapshot.options', 'rv-report.options', 'rv-process.options',
                 'rv-source.value', 'rv-snapshot.value'],
        inputs=['dm-refresh.data', 'registry-refresh.data', 'screen.data', 'dm-last-candidate.data'],
        state=['rv-source.value', 'rv-snapshot.value']),
    'evaluate': dict(
        outputs=['dm-eval-message.children', 'dm-report.value', 'dm-refresh.data', 'dm-report.options',
                 'dm-last-report.data'],
        inputs=['dm-evaluate.n_clicks'], state=None),  # state 原本 11 個，不改、不比
    'fit_candidate': dict(
        outputs=['cw-fit-message.children', 'cw-candidate.options', 'cw-candidate.value', 'dm-refresh.data',
                 'dm-last-candidate.data'],
        inputs=['cw-fit.n_clicks'], state=None),
    'compare_candidate': dict(
        outputs=['cw-compare-message.children', 'cw-comparison.options', 'cw-comparison.value', 'dm-refresh.data',
                 'dm-last-candidate.data'],
        inputs=['cw-compare.n_clicks'], state=['cw-candidate.value', 'dm-snapshot.value']),
}
```

（已讀碼查證 Dash 4.4.1：`_callback_list` 的 `output` 是 `..id.prop...id.prop..`，allow_duplicate 的那一項在 `.prop` 後加 `@<雜湊>`（`_utils.create_callback_id`）；inputs／state 是 `{'id', 'property'}`，dict id 由 `stringify_id` 轉成鍵排序的 JSON 字串、萬用字元寫成 `["ALL"]`；`prevent_initial_call` 記成 `prevent_initial_call is True` 的布林值，`'initial_duplicate'` 也記 `False`。）

### 5.2 不寫成 pytest、但要在行為驗證確認的（§7）

自動捲動實際有沒有捲、Dropdown 是否保留同一次回應帶入的值、`units` 在參數不變時是否重跑、新按鈕掛上時 `next_step` 不動作（§10-2～§10-4）。pytest 無法驗證瀏覽器行為，**行為驗證前一律寫 NOT VERIFIED**。

### 5.3 變異測試（在程式複本做；照 `batch_protocol.md` §5 的 pythonpath 陷阱處理，回報「存活」前印 `health_index.__file__` 確認是複本）

| # | 變異 | 應被哪條抓到 |
|---|---|---|
| M1 | `column_choices` 的參數改回一律 `[]` | T-W1 |
| M2 | 只保留參數、六個角色一律重挑 | T-W1（模式、品質欄） |
| M3 | 拿掉 `columns` 的 `if not parsed` 保留 | T-W1b |
| M4 | `prefill_source` 改成比對 `set`（不看順序） | T-W2c (a) |
| M5 | 帶入條件拿掉「目前參數一個都不在新欄位」 | T-W2c (c) |
| M6 | 帶入條件拿掉「不是 API」 | T-W2c (d) |
| M7 | `codes_text` 對沒宣告的參數回 `DEFAULT_CODES_TEXT` | T-W2（PRES 代碼） |
| M8 | `save_snapshot` 拿掉帶入核對檢查 | T-W2b |
| M9 | `header` 放進 `identity` 的雜湊 | T-W2d（主：`rec1['identity'] == old` 與重存後仍一筆）；另 `test_data_workspace_invalid`、`test_data_workspace_time` 的身分基準 |
| M10 | `create_snapshot` 不寫 `header` | T-W2、T-W2d |
| M11 | `prefill_source` 取最舊一份 | T-W2c (f) |
| M12 | `auto_reference` 忽略 `fresh`（目前有效就保留） | T-W3 (i) |
| M13 | `auto_reference` 每次都改成最新一份（dm-refresh 觸發也改） | T-W3 (ii) |
| M14 | `auto_reference` 多份時選第一份 | T-W3 (iii) |
| M15 | `reference_info` 拿掉「這份資料有 N 份…」 | T-W3 |
| M16 | `auto_source` 不看 `triggered` | T-W3b (ii) |
| M17 | `auto_source` 帶候選但資料版本回 `no_update` | T-W3b (i) |
| M18 | `pick_source` 不檢查是否在選項內 | T-W3b (iv)(vi)、T-W4b (vii) |
| M19 | `evaluate` 不寫 `dm-last-report` | T-W3c |
| M20 | `fit_candidate`／`compare_candidate` 不寫 `dm-last-candidate` | T-W3c |
| M21 | `next_step` 不輸出顯示樣式（改回只寫 `dm-action`） | T-W4b |
| M22 | `next_step` 不重新帶入（`dm-snapshot`、`dm-last-report`、`rv-source`、`rv-snapshot` 都 `no_update`） | T-W4b (i)(iii)(vi) |
| M23 | `next_step` 拿掉 `value` 為 0 的防護 | T-W4b (v) |
| M24 | 提示一律寫進 `dm-check-next` | T-W4b (i) |
| M25 | 檢查／比較／保存成功訊息拿掉下一步按鈕 | T-W4 |
| M26 | 失敗訊息也放下一步按鈕 | T-W4 |
| M27 | 從 `AUTOSCROLL_TARGETS` 拿掉 `cw-next` | T-W4c |
| M28 | `choose_action` 改回自己算、candidate 時不藏 `dm-existing` | T-W4c |
| M29 | `next_buttons` 的 id 拿掉 `from` | T-W4（逐字比對 id）、T-W4e (2) |
| M30 | `columns` 在沿用帶入時改回清空（四個輸出寫 `None`、`''`、隱藏、`[]`） | T-W2e (1) |
| M31 | 沿用條件拿掉交集檢查（`previous` 有值就一律沿用） | T-W2e (3) |
| M32 | API `save` 拿掉帶入核對 | T-W2e (4) |
| M33 | `section_styles` 的 candidate 分支不藏 `dm-existing` | T-W4c（字面） |
| M34 | `next_step` 的 Output 宣告中 `rv-source.value`、`rv-snapshot.value` 對調 | T-W4e (1) |
| M35 | `next_buttons` 的 id 拿掉 `snapshot` 鍵 | T-W4e (2)、T-W4 |
| M36 | `(validate, *)` 不寫 `rv-source`／`rv-snapshot` | T-W4b (iii)(vi) |
| M37 | `(validate, check)` 也寫 `dm-last-report` | T-W4b (vi) |
| M38 | `catalog` 加回 `dm-last-report` 的 Input 與帶入 | T-W4e (1) |
| M39 | 提示區放回 H2 之後 | T-W4c |

---

## 6. 既有測試要改的期望值

**沒有**。新輸出一律接在尾端、新參數一律有預設值，下列既有測試照原樣綠（實作後逐一跑過；任何一條紅了代表沒照規格做，回頭修實作，**不得改測試期望值**）：

| 測試 | 為什麼照綠 |
|---|---|
| `test_data_workspace_ui.py::test_save_and_evaluate_return_selectable_evidence_in_the_same_response` | `save_snapshot` 以 21 個位置參數呼叫（`range_confirm`、`prefill`、`prefill_confirm` 預設 None → 不檢查帶入）；成功訊息仍含「資料版本已保存」；`evaluate` 的 `[0]`、`[1]`、`[3]` 位置不變（新輸出在 `[4]`），訊息仍含「檢查完成並已保存報告」。 |
| `test_data_workspace_ui_p011.py` 的 `_save` 系列、`test_units_table_prefills_default_codes_keeps_inputs_and_shows_raw_extremes` | `save_snapshot` 22 個參數；`units` 3 個參數，`prefill` 預設 None，結果逐欄相同；`blocked[4]`、`saved[4]`、`saved[5]` 位置不變。 |
| `test_candidate_workspace_ui.py::test_callbacks_register_without_duplicate_output_conflict` | `fit_candidate` 失敗時 `[3]`（`dm-refresh`）位置不變。 |
| `test_line_stop_gap.py`（`evaluate(...)[0]`、同一 app 重複註冊 cw） | `[0]` 不變；重複註冊與原本一樣只覆蓋 `callback_map`。 |
| `test_storage_ui.py::test_every_reader_survives_missing_or_corrupt_storage[catalog-*]` | `catalog(0, 0, 'data')` 不在 callback 裡 → `wb.triggered_props()` 回空集合、不帶入、不拋例外；仍不寫任何檔。 |
| `test_ui_common_g1.py::test_ts1_every_result_area_registers_autoscroll_and_exists` | 第二個迴圈會連新加的三個 target 一起檢查（在版面、恰好註冊一次），照綠。 |
| `test_ui_common_g1.py::test_tk1_every_long_computation_owns_its_own_lock` | API `save` 的 `running=` 不改，`api_pull` 的擁有者仍是 `save`。 |
| `test_data_workspace_invalid.py`、`test_data_workspace_time.py` 的身分基準 | `header` 不在身分裡。 |

---

## 7. 行為驗證（第二位檢查者在隔離環境實際操作；port **8307**）

**隔離**：
1. 在自己的暫存區建程式複本（`git ls-files`＋工作樹改動），從複本根目錄啟動；`PYTHONPATH=<複本>/src;<複本>`，先印 `health_index.__file__` 確認在複本內。
2. `HEALTH_INDEX_DATA_DIR=<暫存>/data`、`HEALTH_INDEX_MODELS_DIR=<暫存>/models`、`HEALTH_INDEX_PORT=8307`；啟動腳本開頭 assert 兩個目錄都不在 repo 的 `data/` 底下。不得建立指向 repo `data/` 的連結。
3. 啟動：`.venv/Scripts/python.exe frontend/demo_app.py`（在複本根目錄）；記下 PID，結束時**只停這個 PID**。
4. 結束後確認 `data/workspace/catalog.sqlite3` sha256＝`af899543cf1631d27ab7b55e4e46519ed3f3ed79819f6440d494c64e0f808f6e`、`data/models` 不存在。

**操作提醒**：「下一步」按鈕的 DOM id 是 JSON 字串（鍵依字母排序，例如 `{"action":"check","from":"save","ref":"<id>","snapshot":"<id>","type":"dm-next"}`），某些自動化工具的無障礙樹會報錯或點不到；請手動點選，或在主控台執行 `[...document.querySelectorAll('button')].find(b => b.textContent.includes('下一步：用原模型檢查')).click()`（換成要按的按鈕文字）。

**準備資料**（在暫存區另寫腳本產生，不放進 repo）：兩份**表頭完全相同**的 CSV（UTF-8），欄位依序 `時間, FEED, TEMP, PRES, 產品, 機台`，各 2,000 列、每分鐘一筆；9 月份從 `2026-09-01 08:00`、10 月份從 `2026-10-01 08:00`；`FEED = 10 + z1`、`TEMP = 50 + 0.97·z1 + 0.25·z2`、`PRES = 3 + z2`（z 為常態亂數，固定種子），產品 `A`、機台 `R-101`。另做一份把 `FEED` 與 `TEMP` 欄對調的 `oct_swapped.csv`。

**T4（舊模型檢查新 CSV）**：
1. 資料管理 → 上傳 9 月檔 → 讀取欄位與預覽 → 名稱填「9 月 FX3」，選時間、機台、產品欄、三個參數，單位填 `t/h`、`C`、`bar`，把 PRES 的無效值代碼刪空、TEMP 改成 `99999、Bad Input`，模式選「已確認是穩定生產」→ 保存。預期：「資料版本已保存」，下方有按鈕「下一步：用原模型檢查這份資料」。
2. 建原模型（只是為了有原模型，不屬本批驗收）：按「用這份資料建第一個基準」→ 精靈帶著 9 月版本 → 依畫面選一段正常期間（例如自選區間第 1–1,500 列）並勾人工確認 →「建立模型」（存成待啟用）→ 在啟用區勾「我了解這個模型抓偏移的能力沒有驗證過」、填啟用人與理由 →「啟用為現役（效能未驗證）」。操作細節同 devlog 2026-10-09 P1-M4／P1-M4b 的手動走查；欄位名稱以當時畫面為準。
3. **按 F5 重新整理**（模擬下個月重新打開頁面；同一個分頁裡上次選的參數還留在畫面上，帶入不會觸發——見第 8 步；重新整理後頁首「目前使用者」也會清空，需要時再填）→ 資料管理 → 上傳 10 月檔 → 讀取欄位與預覽。預期：橘字「已從「9 月 FX3」帶入欄位設定，請逐欄核對。」與下一段說明（列出帶入與沒有帶入的項目）；時間／機台／產品欄與三個參數已選；單位表三列單位已填、PRES 代碼空白、TEMP 代碼 `99999、Bad Input`、量測上下限空白；保存按鈕上方出現勾選框「我已逐欄核對帶入的欄位角色、參數、單位與無效值代碼」（未勾）。
4. 不勾就按保存。預期：「尚未保存：這次的欄位設定是從「9 月 FX3」帶入的。…本次未保存。」
5. 仍不勾，再按一次「讀取欄位與預覽」。預期：參數、單位、代碼都還在，**橘字與勾選框仍在、仍未勾**；再按保存 → 仍「尚未保存」。勾選後按保存 →「資料版本已保存」＋「下一步：用原模型檢查這份資料」。
6. 把「表頭所在列」改成 60 再讀 → 出現解析失敗，參數、單位、橘字與勾選框**都仍在**（勾選仍勾著）；改回 1 再讀 → 仍在。
7. 把「製程參數 X」全部取消 → 上傳 `oct_swapped.csv` → 讀取。預期：**不**帶入（欄位順序不同），橘字消失、勾選框收起。
8. 不重新整理：在 `oct_swapped.csv` 的畫面選 FEED、TEMP 兩個參數並把單位填 `x1`、`x2` → 再上傳 10 月檔 → 讀取。預期：沒有橘字（參數還選著，不帶入）；參數仍是 FEED、TEMP，單位仍是 `x1`、`x2`（沿用畫面上的，不是 9 月的 `t/h`、`C`）。
9. 按第 5 步保存訊息裡的「下一步：用原模型檢查這份資料」（訊息仍在 ① 區塊下方）。預期：「接下來要做什麼？」切到「用原模型檢查」，「選擇資料版本」是 10 月版本，畫面捲到「③ 用既有模型檢查」區塊最上方：「接續上一步」提示在最上面、區塊標題緊接在下方（標題沒有被捲出視窗）。選模型、填核對依據、勾選 → 用所選模型檢查。預期：「檢查完成並已保存報告」，下方兩顆按鈕「下一步：用這份資料建立候選（新基準）」「下一步：保留原模型，驗證並換首頁使用的資料」。
10. 按「保留原模型，驗證並換首頁使用的資料」。預期：切到「驗證與使用版本」、捲到「③ 驗證資料與模型」最上方的提示；「要驗證的模型來源」已是「保留原模型｜…」那份報告、「本次驗證資料」是 10 月版本；不用再選。

**T5（基準更新 → 比較 → 驗證 → 啟用 → 回退）**：
1. 檢查結果訊息在「③ 用既有模型檢查」區塊裡（驗證模式時被藏起來）：把「接下來要做什麼？」切回「用原模型檢查」，在檢查結果訊息按「下一步：用這份資料建立候選（新基準）」。預期：切到「建立候選並比較」、捲到「③ 用新資料建立候選模型」最上方的提示；「這份資料的原模型檢查報告」已選好剛完成的那份。**已知且預期**：「預覽範圍」下方可能顯示「請重新預覽範圍：資料或時間已變更；上一次確認已清除。」（報告被自動選上時既有的清除規則，§3.5.4；不是錯誤）。
2. 帶入建議時間 → 預覽 → 填依據、勾兩項 → 建立候選 → 用較晚資料比較。預期：「比較已保存」＋按鈕「下一步：驗證這個候選並選擇首頁使用版本」。
3. 按下 → 切到驗證區、捲到提示；「要驗證的模型來源」＝「候選｜…」、「本次驗證資料」＝10 月版本，驗證範圍從訓練段之後開始。執行工程驗證 → 預覽使用 → 套用（r1）→ 回退到 r0。
4. 計數：檢查報告、候選、資料版本這三樣在下一步**都沒有重選**（報告 T5 的 (1)(2)(3)）。
5. 檢查不改驗證區：在「驗證與使用版本」把「要驗證的模型來源」手動選成第 2 步的候選 → 切到「用原模型檢查」，用同一份 10 月資料再檢查一次（產生第 2 份報告）→ 切回「驗證與使用版本」。預期：來源仍是剛才手動選的候選（檢查完成只帶入候選區）。
6. 多份報告：接第 5 步，切到「建立候選並比較」，預期自動選上剛完成的第 2 份。再按 F5 重新整理（清掉這個分頁記住的「剛完成」）→ 資料管理 → 選 10 月版本 → 切到「建立候選並比較」。預期：報告欄空著，提示「這份資料有 2 份檢查報告，請選一份」。（不重新整理、只把資料版本換走再換回，會因為仍記得剛完成的那份而自動選上它，這是預期行為。）

**全程**：瀏覽器主控台沒有 duplicate id、callback 錯誤；所有「下一步」按下後只捲一次、畫面停在目的區塊最上方；新的結果訊息出現（新按鈕掛上）時，畫面不會自己切換步驟。T4 的「報告看不到是哪個參數」此批**仍在**（等裁決 G4-1，照實記錄）。

---

## 8. 文件

**`docs/operator_manual.html`「工程工具／資料管理」一節**（以現有步驟標題為錨點，加在該步驟**第一個普通 `<p>` 的末尾**（`</p>` 之前）；有 `class="outcome"` 的段落不加；用語照抄）：

- 「加入檔案，讀取預覽」：加「再按一次「讀取欄位與預覽」（例如改了表頭列或換了工作表）時，已選而且新檔還有的欄位會保留，不會整個清空；這些參數的單位、無效值代碼與量測上下限也一起保留（換讀另一個檔案也一樣，請核對）。讀取失敗時畫面上的選擇照舊。」
- 「核對意義，保存資料版本」：加「新檔的欄位名稱與順序和某一份已保存的資料版本完全相同時（例如每月同一個 PI 匯出範本），系統會帶入那一份的欄位選擇、製程參數、單位與儀表無效值代碼，並以橘字寫「已從「…」帶入欄位設定，請逐欄核對」；時區、取樣間隔、固定機台與產品、模式、量測上下限與名稱不會帶入。要勾選「我已逐欄核對帶入的欄位角色、參數、單位與無效值代碼」才能保存（「存 API 設定並抓成資料版本」也一樣）；之後再讀一次欄位，只要帶入的參數還在，這個勾選框就會留著。帶入只在「製程參數 X」還沒選時發生：同一個頁面接著匯入下一個檔、參數還選著時，沿用畫面上的選擇，不會帶入。本功能上線前保存的資料版本沒有記錄表頭，不會被拿來帶入；上線後保存過一次同格式的檔案，下次就會帶入。保存後可按「下一步：用原模型檢查這份資料」。」
- 「執行檢查，保存報告供回看」：加「檢查完成的訊息下方有兩顆「下一步」：「用這份資料建立候選（新基準）」與「保留原模型，驗證並換首頁使用的資料」，按下會切到那一步、捲過去，並帶好這份報告與資料（請核對選到的是不是它們）。」
- 「切換「建立候選並比較」」：加「剛完成的檢查報告會自動選上；這份資料只有一份檢查報告時也會自動選上；有多份而且不是剛完成的，會寫「這份資料有 N 份檢查報告，請選一份」。」
- 「用較晚資料比較，保存供工程師審查」：加「比較完成後可按「下一步：驗證這個候選並選擇首頁使用版本」。」
- 「選模型來源及本次資料」：加「剛建好或剛比較完的候選，會自動帶入「要驗證的模型來源」與「本次驗證資料」（候選帶它建立時用的資料版本）；按檢查完成訊息裡的「下一步：保留原模型，驗證並換首頁使用的資料」時，會帶入那份檢查報告與它的資料。手動改過的選擇，之後畫面重新整理資料或另外做檢查都不會被蓋掉。」

**設計文件註記**：`docs/handoff/designs/p1/uiflow_design_final.md` §6 表格下方的條列最後加一條：
「> 實作註記（G4，<commit>）：B5-5「逐段看是哪個參數」的前提查證不成立——驗證區的逐段下鑽只對工程驗證報告，內容是各參數原始曲線與 JSON，沒有參數排行（見 `docs/handoff/specs/P1-UI-G4.md` §2.6）；本批未做，待使用者裁決（`pending_decisions.md` G4-1）；W 走查時 T4「報告看不到是哪個參數」照實計 1 項死路。B5-3 只比對本批之後保存、記有表頭的資料版本（舊版本要不要補比對：G4-2）；帶入後重讀欄位，只要帶入的參數還在，核對勾選框就留著，API 存檔也守同一個關卡。B5-4 的驗證區自動帶入照設計只對候選；「下一步：保留原模型，驗證」由按鈕直接帶入那份檢查報告。」

**devlog**（`docs/devlog/<日期>.md` 一節＋`README.md` 條目）重點：
- 做了什麼：B5-3（交集保留、讀取失敗保留、同表頭帶入＋橘字＋核對勾選、重讀時沿用帶入關卡、API 存檔同一關卡、`create_snapshot` 記表頭）、B5-4（`dm-last-report`／`dm-last-candidate`、`candidate_catalog` 與 `replay_workspace.catalog` 自動選取、多份報告的說明）、B5-5（三種結果的下一步按鈕、`next_step`、三個「接續上一步」捲動目標）。
- 與設計不同之處：照 §10 末尾「與設計不同之處」10 條逐條抄進 devlog 的「與設計不同之處」。
- 驗證：新測試數、先紅後綠、變異結果（含存活的照實寫）、全套與型別比對、兩位複審、行為驗證的實際畫面文字。
- 已知限制（照實寫）：舊資料版本不帶入（G4-2）；帶入後到勾核對前改了內容不會清勾選，已勾的勾選在重讀時也保留；帶入後把帶入的參數全取消但沒重讀時，勾選框仍在、仍要勾；同一個頁面連續匯入不帶入（沿用畫面）；重讀保留量測上下限（換檔也保留）；`next_step` 換回資料版本時會觸發資料版本相關的重新計算；自動選上報告會觸發既有的「請重新預覽範圍」；驗證區與候選區的自動選取在背景各讀一次資料版本（§9 成本）；「接續上一步」提示不會自動清除（文字已不宣稱一定選上）；B5-5「逐段看是哪個參數」未做、T4 該死路仍在（G4-1）。

**交接**（照做，不要只靠 devlog 提醒）：
1. `docs/handoff/README.md` §2.2 G4 狀態欄寫：`✅ <commit>（B5-5「逐段看是哪個參數」未做，待裁決 G4-1；T4 該死路仍在）`。
2. `docs/handoff/progress_log.md` 最上面加一列，備註欄寫「needs_user_decision：G4-1（B5-5 逐段看參數）、G4-2（舊資料版本帶入）」。
3. `docs/handoff/checkpoint.md` 改寫；「等使用者的事」加一條「G4-1、G4-2（見 pending_decisions C 節；不擋後續批次）」。
4. `docs/handoff/pending_decisions.md`：若使用者還沒裁決，在 B 節之後新增一節，**標題與內文照抄**（白話、不寫函式名）：

```markdown
## C. UI-G4 的兩題（G4-1、G4-2；不擋其他批次）

**G4-1　檢查報告要不要能看出「是哪個參數偏了」？**
- 現況：用舊模型檢查新資料後，報告只告訴您每段時間整體的健康度與有沒有告警，看不出是哪個參數偏高或偏低。原設計想在檢查完成後放一顆「逐段看是哪個參數」，跳到「驗證與使用版本」去看；但查過程式，那裡的逐段明細只畫各參數的原始曲線，沒有「哪個參數影響最大」的排行，而且要先填姓名與依據、把整份資料重新驗證一次才看得到。所以這顆按鈕這次沒有做。
- A：先不做。「檢查報告看不出是哪個參數」這個卡關照實記為未解決，最後的畫面走查時計入。
- B（建議）：另開一個小批次、先補設計，讓檢查報告可以「點某一段，看這段各參數的偏移排行」，用產線頁已經在用的同一套排行計算。要先確認報告裡記的「原檔第幾列」怎麼對到排行計算用的資料（還沒查證）。預估多一個畫面動作、3–4 條測試。
- C：照原設計做按鈕（跳到驗證區並選好這份報告）。看到的仍只是各參數的原始曲線、沒有排行，還要多重新算一次，卡關沒有消失——不建議。
- 建議 **B**：B 要另開小批、先補設計，不會在 G4 裡做。

**G4-2　升級前存的資料版本，要不要也能「帶入欄位設定」？**
- 現況：新檔的欄名與順序和某份已存資料版本完全相同時，系統會帶入那份的欄位選擇、參數、單位與無效值代碼。要比對欄名，資料版本得記下原檔的欄名；這是這次升級才開始記的，所以升級前存的版本不會被拿來帶入。
- A（建議）：不補。每一種固定格式的檔案，升級後第一次匯入時自己選一次；存檔後，下個月起就會帶入。不用動您已存的資料。
- B：另做一個小批次：讀欄位時，對升級前存的版本回頭打開原檔、只讀表頭那一列來比對（不改已存的資料）。代價：要多寫一個讀表頭的功能與測試；已存版本多、或是 Excel 檔時，每次按「讀取欄位與預覽」可能要多等一些時間（沒量測）。
- 建議 **A**：只影響升級後的第一次，B 多出來的程式與等待不划算。
```

5. `docs/handoff/post_p2_plan.md`「P1 留下、尚未排批的小問題」一節最後一段（「見各批 devlog「已知限制」…建議在 UI-W 走查時一併判斷要不要修。」）之前加一段：「（UI-G4 交接時補記）建好一條線後再按「新增產線」，產線名稱欄仍帶著上一條線的名稱，可能建出同名線（devlog 2026-10-10 UI-G2「留給後續」，原建議併入 UI-G4；G4 規格判斷不在定稿 §6 範圍、未做；17a 的範圍也沒有這一項）——交 UI-W 判斷要不要修。」
6. 改了 `docs/` 照 `batch_protocol.md` §7 重產 `docs/index.html`。

---

## 9. 風險與禁止事項

**禁止**：
- 不得改偵測器數學（`src/health_index/detectors/`、`health.py`）、告警計數、開案與去重、啟用關卡、驗收、`score_snapshot`。
- 不得把 `header` 放進資料版本身分；不得回填或改寫任何既有資料版本紀錄（使用者資料 `data/workspace` 一律不碰）。
- 不得帶入量測下限／上限，不得自動勾選任何核對或確認框（`dm-prefill-confirm`、`dm-range-confirm`、`dm-confirm`、`rv-v-confirm`、`cw-confirm`）；Q5 的 `RangeConfirmationRequired` 流程一字不改。
- 「下一步」只切換、帶入、捲動，**不得**自動執行檢查、建候選、比較、驗證或套用。
- `next_step` 不得加 `running=`（不是計算）；`catalog`、`candidate_catalog` 不得在每次 `dm-refresh` 都改選取值。
- 驗證區不得因檢查完成而改選取（`catalog` 不以 `dm-last-report` 為 Input；只在候選剛建好／剛比較完，或按「下一步：…驗證…」時帶入）。
- 不改 `invalidate_plan`（§3.5.4）；不改 `autoscroll_js`（G1 共用）；捲動不了就停下回報（§10-2）。
- 不做 B5-5「逐段看是哪個參數」、不擴大到檢查報告的逐段下鑽（等裁決 G4-1）。

**容易做錯的地方**：
- 新 Output 一定接在既有 Output 的**尾端**、新 State／參數接在尾端並給預設值（否則既有測試的位置索引會錯）。Dash 傳參順序是「全部 Input 依宣告順序，再全部 State」：`columns(parsed, 7 個角色值, previous)`、`candidate_catalog(snapshot_id, refresh, screen, last_report, current)`、`catalog(_r, _rr, screen, last_candidate, current_source, current_snapshot)`、`next_step(clicks, current_snapshot, source_options, snapshot_options, current_source, current_rv_snapshot)`。
- 下拉選單的值與選項要在同一次回應寫（`columns`、`candidate_catalog`、`catalog` 都是）；只寫值、選項晚到，Dropdown 會把值清掉（既有測試註解記過的瀏覽器回歸）。`next_step` 寫 `rv-source`／`rv-snapshot` 的值時選項早已存在，而且先用 `pick_source` 確認值在選項裡。
- `codes_text` 對沒宣告的參數回 `''`，不是預設代碼。
- `prefill_source` 比的是**有序**清單；`records` 已是新的在前，取第一筆。
- 帶入條件三個都要成立：檔案上傳（不是 API）、目前參數一個都不在新欄位、表頭完全相同。沿用條件：沒有新的帶入、畫面上已有帶入、保留下來的參數裡還有帶入的參數；判斷沿用用 `is`，不用 `==`（§3.4.5）。
- API `save` 的 `values` 切片：`mapping_values` 只取 `mapping_states` 那 15 個，後面兩個是帶入與勾選（直接呼叫沒傳時補 None）。
- `next_step` 的 14 個輸出順序照 §3.4.9；`allow_duplicate=True` 的 callback 必須 `prevent_initial_call=True`。
- 按鈕 id 一定要帶 `from`（同頁有兩顆 `validate`）。
- 純函式叫 `units_table`，不要叫 `unit_rows`（`save_snapshot` 的參數已叫 `unit_rows`）。

**運算成本（Rule 6）**：
- `columns` 每次讀取多一次 `DataWorkspace.snapshots()`（讀 sqlite 全部資料版本的 body；相對於讀檔本身 10 萬列 15–20 秒可忽略）。
- 檢查完成後候選區 `reference_info`（讀這份資料與模型）、建候選或比較完成後驗證區 `setup`（讀資料版本、算預設範圍），自動選取會在背景觸發，各約數秒內（未量測，NOT VERIFIED）；不鎖整頁、區塊隱藏時也會算。行為驗證若發現明顯卡頓，記入 devlog「已知限制」，不在本批優化。
- `next_step` 本身不計算。

---

## 10. 不確定處（NOT VERIFIED 與待裁決）

1. **B5-5 前提——已查證不成立（需要使用者決定，G4-1）**。證據見 §2.6。本批不做這顆按鈕；實作者**不得**自行用其他方式補上。給使用者的選項（白話版照 §8 寫進 `pending_decisions.md`）：
   - A：這一批不做；T4「報告看不到是哪個參數」的死路照實記為未解決，W 走查計入。
   - B（建議，另開小批、先補設計）：檢查報告加「看單一時段的參數排行」，沿用產線頁同一套 `demo.window_detail(bundle_path, dataset, start, end, feature_map=…)`（D2b 已支援欄位對應）。要先查證：檢查報告每段只存原檔列號 `source_rows`，`window_detail` 用的是資料集列號，兩者怎麼對應（NOT VERIFIED）；預估多 1 個 callback、3–4 條測試。
   - C：照設計字面做按鈕（切到驗證區並預選這份檢查報告）。使用者要再填姓名、依據、勾選並重新驗證整份資料，才看得到各參數原始曲線，**仍看不到排行**——不建議（多一次重算、死路沒消）。
   - 範圍收窄（只略過這顆按鈕、其餘照做）與 next_batches §13「不成立就停下回報」的關係：停下的是這顆按鈕，回報走 G4-1；交接時狀態表照實寫（§8 交接 1–3）。
2. **自動捲動實際會不會捲**（NOT VERIFIED）：依 §2.5 的推理，`next_step` 在同一次回應寫顯示樣式與提示內容，`requestAnimationFrame` 判斷時區塊已顯示。G1 的自動捲動在前景分頁本身也還沒實測（devlog 2026-10-10）。行為驗證 §7 確認；若按「下一步」切過去了但沒捲：**停下回報**，不要改 `autoscroll_js`、不要另寫捲動腳本。
3. **Dropdown 保留帶入的值**（讀碼＋既有測試註解，瀏覽器 NOT VERIFIED）：`dm-features`（多選）、`dm-mode-col` 等、`cw-reference`、`rv-source`、`rv-snapshot`（`catalog` 帶候選時）都是選項與值同一次回應；`next_step` 寫 `rv-source`／`rv-snapshot` 時選項早已在畫面上。行為驗證 §7 T4-3、T4-10、T5-1、T5-3 確認；被清掉就停下回報。
4. **參數不變時 `units` 會重跑**（讀 dash-renderer 4.4.1 原始碼確認「回應裡每個屬性都觸發下游」，瀏覽器 NOT VERIFIED）：行為驗證 T4-5、T4-6 重讀時「原檔最小／最大」要依這次的檔重算；換一份原檔極值不同的檔、參數不變時（T4-8），要跟著變；沒變就停下回報（代表要改成由 `columns` 一併輸出單位表，屬規格變更）。
5. **L2–L4 是否改到本批的函式或輸出**：依據工作樹上沒有衝突；動工前照 §3.0 檢查，衝突的處理規則寫在 §3.0-3。
6. **背景成本**（§9）：沒有量測，行為驗證時順便觀察。
7. 已查證（不必再查）：`ctx.triggered_prop_ids` 在 Dash 4.4.1 存在、不在 callback 裡拋 `MissingCallbackContextException`；`create_snapshot` 的 `raw.columns` 與 `parse_file` 的 `columns` 出自同一個 `read_table`；`CandidateWorkspace.reports()` 每筆有 `snapshot_id`；`ingest.pull_history` 經 `create_snapshot`（API 資料版本也會記表頭）；`ReplayWorkspace` 繼承 `CandidateWorkspace`→`DataWorkspace`，`rv-source` 選項裡的報告與 `DataWorkspace.reports()` 同一份；Dash `_callback_list` 的格式（§5.1 `WIRING` 下方）；所有畫面同一份版面、Store 都是記憶體（§2.1）。
8. **自動選上報告會清掉候選區已預覽的範圍**（讀碼確認，§2.3、§3.5.4）：已知且預期，不改 `invalidate_plan`；行為驗證 T5-1 看到「請重新預覽範圍」不是錯誤。
9. **本批之前的資料版本不帶入（G4-2，等使用者決定，建議不補）**：理由見 §1 表格。若使用者選 B（讀欄位時回頭讀舊版本原檔的表頭）：另開小批、先補規格（表頭讀取函式與 `read_table` 同規則、成本量測、原檔讀不到的處理），不在本批做。
10. **重讀保留量測上下限**（讀碼確認）：「保留交集」讓 `units_table` 沿用畫面上已填的上下限，換讀另一個檔也一樣。擇「接受並在手冊寫明請核對」（另一案：記下上一份上傳、換檔時清掉上下限，要多一個 Store 與規則，Rule 2 不做）；Q5 的越界確認照常會在保存時把疑似規格界限的情況擋下來。
11. **「接續上一步」提示不會自動清除**：提示只在按「下一步」時寫入；之後使用者換資料版本、換報告或另做檢查，舊提示仍在。擇「提示文字不宣稱一定選上、請使用者核對」（另一案：加一個 callback 在相關選單手動改變時清空提示，多一個 callback 與測試，Rule 2 不做）。

### 與設計不同之處（摘要；devlog 照抄）

1. B5-5「逐段看是哪個參數」不做：前提查證不成立，待使用者裁決（G4-1）。
2. B5-3 為了能比對表頭，在資料版本紀錄加 `header`（加法、不進身分）；**本批之前保存的資料版本不會被帶入**（不回填使用者資料；讀欄位時回讀舊版本原檔表頭要另寫讀取函式並承擔每次開檔的成本，本批不做，G4-2）。升級後每一種固定格式的檔案第一次匯入要自己選一次。
3. B5-3「完全相同」定為欄名與順序都相同。
4. B5-3 只在「目前選的參數在新欄位清單裡一個都沒有（含還沒選）」時帶入，否則保留交集——設計沒寫兩者同時成立時怎麼辦，擇「不蓋掉正在編輯的選擇」。帶入後再重讀，只要帶入的參數還在，橘字與核對勾選框就沿用（設計「仍要勾核對才能保存」不因重讀而失效）。
5. B5-3 只對檔案上傳帶入；API 試抓只做交集保留。「存 API 設定並抓成資料版本」與「保存資料版本」守同一個帶入核對關卡（畫面上還留著檔案的帶入時）。
6. B5-3 讀取失敗時保留畫面上的選擇（設計只寫「不再一律清空」，這是同一意圖的延伸）。
7. B5-4 驗證區的自動帶入照設計只對候選（剛建好，以及剛比較完也重新記一次）；檢查完成**不**改驗證區。B5-5「下一步：保留原模型，驗證」需要的報告與資料版本，由按鈕直接寫入驗證區。只在「剛產生／按下一步」時帶入，其他刷新不動。
8. B5-5「下一步」按鈕只放在保存資料版本、檢查完成、比較完成三種結果；候選建立、驗證完成、套用的下一步在同一區塊下方，不加按鈕。
9. B5-5 捲動沿用 §1.4 的同一套自動捲動，但捲到目的區塊最上方（區塊標題之前）新增的「接續上一步」提示；`next_step` 在同一次回應裡直接寫各區塊的顯示樣式（與 `choose_action`／`show` 共用純函式），否則捲動時區塊還隱藏。提示文字不宣稱一定選上，請使用者核對。
10. B5-5 按鈕按下時重新帶入那一份物件（id 帶 `ref`、`snapshot`），不只靠產生當下的自動選取。

---

## 11. 審查紀錄

2026-10-11 兩位獨立審查者（「架構確定性與完整性」＝審 1、「對照程式碼查證」＝審 2），皆 NEEDS_CHANGES。每條事實主張都先對照程式碼確認後才採用。兩位意見衝突處擇一並寫理由（Rule 7）。

| 來源 | 意見摘要 | 處理（採用／不採用＋理由） |
|---|---|---|
| 審 1 must、審 2 must | 帶入後再按「讀取欄位與預覽」，`kept_features` 非空走交集分支，`dm-prefill` 被清成 None、勾選框收起，但單位與代碼仍是帶入的，`save_snapshot` 不再擋——核對關卡被繞過；§7 T4-5 還把「橘字與勾選框消失」寫成預期。審 2 另指出 API 存檔出口本來就不擋。 | **採用**（讀碼確認：`units` 的「同名保留」分支會留住帶入的單位與代碼；`save_snapshot` 只看 `prefill`）。衝突擇一：機制採審 2（`columns` 多一個 State `dm-prefill`，沿用時四個帶入輸出一律 `no_update`，勾選狀態不動），條件採審 1 的交集（保留下來的參數裡還有帶入的參數才沿用；都不在了才收起，否則提醒會變成過時的假關卡）。**不採**審 1 的「再加 State `dm-prefill-confirm`、已勾就照舊清掉」：沿用時勾選狀態本來就不動，已勾的保留同樣安全，少一個 State（Rule 2）。API 出口擇「同一個關卡」（審 2 兩案之一）：新函式 `prefill_unconfirmed` 兩個出口共用。改 §1、§3.4.2（`column_choices` 加 `previous`）、§3.4.5、§3.4.7、§3.7、§7 T4-5、新增 T-W2e、M30–M32、§10 與設計不同之處 #4、#5。審 1 要求的「T-W2c 補一例」併入 T-W2e (1)（含純函式 `column_choices(...)[1] is p`）。 |
| 審 1 must、審 2 should | §7 T4-3 在同一分頁不會出現帶入：第 1 步選的參數還留在畫面上，`kept_features` 非空。 | **採用**（讀碼確認：所有畫面同一份版面、只切 style，Store 都是記憶體，§2.1）。T4-3 改成先按 F5；新增 T4-8 驗證「同一分頁、參數還選著時不帶入、沿用畫面上的單位」；§1、手冊、devlog 已知限制寫明。 |
| 審 1 should | 所有新 callback 只有直接呼叫的測試，接線（輸出順序、pattern 鍵、prevent_initial_call）寫錯全部照綠。 | **採用**：新增 T-W4e 與 `WIRING` 常數（逐字列出 8 個 callback 的 outputs／inputs／state）、M34、M35、M38；Dash `_callback_list` 格式讀 dash 4.4.1 原始碼確認後寫進 §5.1。 |
| 審 1 should、審 2 should | T-W2d 抓不到 M9：兩次都用新程式算身分，含同一個 header，仍相同。審 2 在複本實測 M9 存活。 | **採用**：T-W2d 加 `rec1['identity'] == 舊公式`，並把 sqlite 的 identity 欄也寫成舊公式值再重存；M9 改成由 T-W2d 主抓。 |
| 審 1 should、審 2 should | `_evaluated(tmp_path)` 與 `case` fixture 共用 `tmp_path/registry.json`、`workspace/`，互相覆蓋（審 2 實測 `evaluate` 報找不到模型）。 | **採用**（讀碼確認 `case` 寫 `tmp_path/registry.json`）：§5.1 加「資料夾規則」，helper 一律接收子資料夾，固定用 `tmp_path/'sep'`、`'ev'`、`'nb'`、`'id'`。 |
| 審 1 should、審 2 nit | 「接續上一步」提示宣稱已發生的事實，之後換選擇或選取失敗時變成不真；提示放在 H2 之後，捲動後標題被捲出視窗。 | **採用**：擇審 1 的 (a)（提示改成「按下時已嘗試帶入，請核對」，Rule 2，不加清除 callback，§10-11）；提示區移到各區塊 H2 之前（審 2），T-W4c 鎖住「第一個子元件」、M39。 |
| 審 1 should | 狀態表把 G4 填 ✅ 會讓人以為 T4 已歸零。 | **採用**：§8 交接 1–3 指定 README 狀態文字、progress_log 備註 needs_user_decision、checkpoint「等使用者的事」；設計註記寫明 W 走查 T4 計 1 項死路。 |
| 審 1 should、審 2 should | §8「照 §下表 deviations（同 StructuredOutput 的清單）」指向不存在的東西。 | **採用**：改成「照 §10 末尾『與設計不同之處』10 條逐條抄」。 |
| 審 1 should | `pending_decisions.md` 沒指定節、題號、白話。 | **採用**：§8 交接 4 給出整節原文（C 節、G4-1、G4-2，不寫函式名）。 |
| 審 1 should | 不補記表頭的理由「回讀原檔一份 15–20 秒」站不住（只讀表頭是毫秒級），且沒比較「只讀表頭」的做法。 | **採用**：理由改寫為「要另寫與 `read_table` 同規則的表頭讀取函式、每次讀欄位對每份舊版本開檔（Excel 較慢，未量測）、處理讀不到」，擇 (a) 本批不做；代價照實寫（每種格式升級後第一次要自己選）；列 G4-2 讓使用者選（建議不補）。 |
| 審 1 should | `candidate_catalog` 自動選報告會觸發既有 `invalidate_plan`，候選區顯示「請重新預覽範圍」，驗證者可能誤判。 | **採用**（讀碼確認 `invalidate_plan` 以 `cw-reference.value` 為 Input）：§3.5.4、§7 T5-1、§10-8 寫明已知且預期，明確不改 `invalidate_plan` 並說理由。 |
| 審 1 should | 驗證區在每次檢查完成都被改成剛完成的報告，蓋掉使用者在驗證區的選擇；設計 B5-4 只寫候選。 | **採用**（讀碼確認 `setup` 重設範圍、`changed_contract` 清勾選）：`catalog` 拿掉 `dm-last-report` Input，`auto_source` 只處理候選；`(validate, *)` 的按鈕由 `next_step` 直接寫 `rv-source`／`rv-snapshot`（共用新純函式 `pick_source`，檢查選項、相同不寫）。**不採**審 1 的「15 個輸出」：`next_step` 已不需要寫 `dm-last-candidate`（驗證區直接寫），所以是 14 個；`dm-last-report` 也只在「建立候選」時寫。新增 T4b (vi)(vii)、§7 T5-5、M36、M37。 |
| 審 1 should | 「新增產線名稱欄沿用上一條」說留給 17a 或 UI-W，但沒有文件接住。 | **採用**（讀 `specs/P1-17a.md`：17a 不含此項，28e58c1 之後加進 post_p2_plan 的項目交 UI-W）：§8 交接 5 寫進 `post_p2_plan.md`，交 UI-W。 |
| 審 1 nit | 手冊錨點「加在 `<p>` 最後」有兩種讀法。 | **採用**：指定「第一個普通 `<p>` 的末尾，不加在 outcome 段」。 |
| 審 1 nit | `prefill['upload_id']` 沒有程式使用。 | **採用**：刪掉，T-W2 斷言同步（並斷言「沒有其他鍵」）。 |
| 審 1 nit | T-W3 (iv) 沒寫預期值。 | **採用**：current＝None、R1 兩例都 `is no_update`（照 `auto_reference` 逐行推過）。 |
| 審 1 nit | T4-2「照 P1-M4 現有流程」路徑不一致。 | **採用**：寫出最短路徑，並註明細節同 devlog 2026-10-09 P1-M4／M4b、欄位名以當時畫面為準。 |
| 審 2 should | T-W4c 只比對 `choose_action == section_styles`，兩邊同時錯也照綠；既有測試沒有任何一條守可見性。 | **採用**（grep `tests/` 確認沒有）：T-W4c 加字面期望、M33。 |
| 審 2 should | T-W4b 少了 `validate/check`；T-W3c 的 `[1]` 寫法易誤讀。 | **採用**：T-W4b (vi)（依新輸出排列）、T-W3c 改寫成 `completed[1]`。 |
| 審 2 should | 重讀保留交集會靜默沿用上一份檔手填的量測上下限。 | **採用 (a)**（審 2 建議）：接受並在手冊、§1、§10-10、devlog 寫明請核對；不做 (b)（多一個 Store 與規則，Rule 2）。 |
| 審 2 nit | §3.0-1 把「L2–L4 已 commit」當停下條件，但設計 G4 只依賴 G1。 | **採用**：§0、§3.0-1 改成「正常照順序；使用者指示提前時也可做，progress_log 記一筆」。 |
| 審 2 nit | 行為驗證沒提醒 pattern id 的按鈕不好用自動化點。 | **採用**：§7 加操作提醒（JSON 字串 id、主控台點法）。 |
| 審 2 nit | (1) §3.1 沒列 `TypeError`／`KeyError` 的紅；(2) 新純函式 `unit_rows` 與 `save_snapshot` 參數同名；(3) catalog 行號應為 359–369。 | (1) **採用**。(2) **採用**：規格尚未實作，直接改名 `units_table`（§9 註明）；`header` 鍵名維持（§3.2 註明與 `header_row` 不同）。(3) **不採用**：讀碼 `replay_workspace.py:358` 是 `catalog` 的 `@app.callback`、368 是 `return`，358–368 含裝飾器是對的；規格本來就以函式名定位。 |

> 實作註記（2026-10-14，G4 收尾）：`candidate_catalog` 實際有 **5** 個輸出（本規格 §3.5.4 與 T-W4e 寫 4 個）——收尾時加了 `cw-reference.placeholder`，讓報告下拉的提示字依有無報告說對的話（新增 `candidate_workspace.reference_placeholder`）。T-W2e、T-W3 另各加一例（X1、X3 變異）。見 devlog 2026-10-14 P1-UI-G4 一節。
