# 第三步修訂設計（定稿）：P0-5 驗收改量基準段外、P0-6 建模與啟用分開、P0-7 加強檢查規則（D1）、P0-10 資料管理驗證，以及判斷規則設定

設計者：step3 designer（唯讀，沒有改 repo 的任何檔案）。日期：2026-10-06。
本文是原設計 `step3\design.md` 處理三位紅隊（統計與偵測正確性、現場流程與裁決忠實度、相容性與簡單性）意見後的**完整版**，可以單獨閱讀。逐條處理結果在檔尾「紅隊意見處理表」。
新的試算只有一支：`step3\designer_final\oc.py`（誤報關卡的操作特性，§0.3）。其餘數字沿用原設計的試算（`step3\designer\`）與兩位紅隊的獨立重算（`step3\rt_stats\`、`step3\rt_compat\`）。
建立在「第一步（P0-1～4）＋第二步（P0-8/9）都完成後」的程式上。本文用函式名稱定位，不寫行號。

---

## 0. 結論與關鍵數字（先看這段）

### 0.1 一句話

建模只存成「待啟用版本」。驗收改在「基準段外的已確認正常資料」上量誤報，並列出基準段內、段外的誤報、時段數（含「可判定持續告警的時段數」）、誤報事件數與 95% 統計上限，預設用持續口徑。加強檢查（FWER）依 D1 規則在建模當下決定，結果寫進模型，驗收和上線用同一個值。只有通過啟用關卡的待啟用版本，才能按「啟用為現役」；關卡用**啟用當下**的判斷規則設定，在模型保存的計數上重新判斷。按鈕不能按時，寫出真正原因，以及**對應這個原因、做得到的補救方式**。資料管理的驗證不能和候選訓練段重疊（時間或連續 ≥ 一段的相同數值），預設範圍改成「訓練段之後的全部新資料」，套用後標示「離線回播・效能未驗證」。

### 0.2 這一版和原設計的主要差別

| # | 改了什麼 | 為什麼（紅隊） |
|---|---|---|
| 1 | 誤報判準只有**一個真相來源**：`activation.activation_blockers` 只從群組統計值推導；`fpr_ok`／`passed`／verdict 都由它衍生。0 時段的群組標「未量測」，不算進比較；`fpr_unmeasured` 定為「**主要群組** 0 時段」 | 統計 M1 |
| 2 | 持續口徑的分母改成「**可判定持續的時段數**」（前面同一段已有 k−1 個可評分時段）；另報「誤報事件數」（會變成幾筆待辦） | 統計 M2 |
| 3 | 分段直接沿用第二步的 `demo._timeline_scope`（與時間線、首頁同一個 helper，含適用產品）；`not_applicable` 不進分母、另計揭露；段外的 `unavailable` 時段排除並揭露，不拋錯 | 統計 M3 |
| 4 | 誤報關卡附**操作特性表**（§0.3），三個選項併成一題交使用者（§12 Q1），附建議；「tep／tep_tp 都不能啟用」改寫成「這次單一實現、時段數很少時的結果」 | 統計 M4、流程 M6 |
| 5 | 啟用關卡的「最少時段數」「誤報計法」用**啟用當下**的設定；加強檢查門檻與計算上限仍凍結在模型；停機門檻是即時設定，只顯示「驗收時 vs 線上目前」的差異 | 流程 M2、相容 M5 |
| 6 | 擋下時每種原因各有**做得到**的補救文字；拿掉所有「改用長度優先／自動建議」的補救引導；拿掉「推薦」字樣 | 流程 M1、M3 |
| 7 | 只有待啟用版本、沒有現役的產線：首頁顯示「○ 待啟用（v3）」與第一個原因，產線明細不再把待啟用版本當現役 | 流程 M4、相容 M2 |
| 8 | `activate_model` 拒絕啟用「版本低於目前現役」的待啟用版本，讓「現役＝最高版已啟用未刪除」恆成立，`_recompute_current` 不會悄悄換現役 | 相容 M1 |
| 9 | 結果頁擋事件的判定縮到最小：只有 bundle 對到 registry 中 `pending_activation is True` 的紀錄才擋；找不到或讀不到時維持現行行為 | 相容 M3 |
| 10 | 資料管理 `prepare_change`（啟用路徑）依報告已存的欄位重查重疊與最少時段，舊報告不能繞過新規則 | 相容 M4 |
| 11 | 驗證預設範圍改成**依時間**判斷：只要新資料的時間範圍涵蓋候選訓練段，就從訓練段之後開始；相同數值改成「**連續** ≥ 一段」才擋 | 流程 M5、統計 should |
| 12 | 批次順序改成 3a → 3b → 3d → 3c；3a、3b 不動存檔關卡（仍用舊鍵 `holdout_golden_fpr`，原意不變）；**3c 要等使用者裁決 Q1 才實作** | 相容 M6、should |
| 13 | 誤報計法改成整數設定 `acceptance_alarm_count`（1＝單次、2＝持續），沿用第二步既有的數字驗證與畫面，不新增選項型設定 | 相容 should |
| 14 | registry 欄位改名 `pending_activation`，畫面一律稱「待啟用版本」，避免和資料管理的「候選（M2）」撞名 | 相容 should |
| 15 | D1 判定在模型的**複本**上做校準與試算；判定「關」時不把校準子模型寫進模型檔（避免檔案無故變大約 1.8 倍） | 相容 should |

### 0.3 誤報關卡的操作特性（給 Q1 用；`designer_final\oc.py`，二項分布、假設各時段獨立）

「放行機率」＝在真實持續誤報率為 p、可驗收時段 n 段時，模型被放行的機率。

**(a) 點估計 ≤ 5% 才放行**（原設計）：n ≤ 19 時等於「一次都不能誤報」。

| 真實誤報率 \ 時段數 | 2 | 4 | 5 | 8 | 16 | 30 | 59 |
|---|---|---|---|---|---|---|---|
| 2%（好模型） | 0.96 | 0.92 | **0.90** | **0.85** | 0.72 | 0.88 | 0.89 |
| 5% | 0.90 | 0.81 | 0.77 | 0.66 | 0.44 | 0.55 | 0.43 |
| 10% | 0.81 | 0.66 | 0.59 | 0.43 | 0.19 | 0.18 | 0.06 |
| 20%（壞模型） | **0.64** | 0.41 | **0.33** | 0.17 | 0.03 | 0.01 | 0.00 |
| 40% | 0.36 | 0.13 | 0.08 | 0.02 | 0.00 | 0.00 | 0.00 |

**(c) 只有 95% 下限 > 5%（有證據顯示超標）才擋**：

| 真實誤報率 \ 時段數 | 2 | 4 | 5 | 8 | 16 | 30 | 59 |
|---|---|---|---|---|---|---|---|
| 2% | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| 5% | 1.00 | 0.99 | 0.98 | 0.99 | 0.96 | 0.98 | 0.97 |
| 10% | 0.99 | 0.95 | 0.92 | 0.96 | 0.79 | 0.82 | 0.62 |
| 20% | **0.96** | 0.82 | **0.74** | 0.80 | 0.35 | 0.26 | 0.04 |
| 40% | 0.84 | 0.48 | 0.34 | 0.32 | 0.02 | 0.00 | 0.00 |

(c) 下「最少幾段誤報才會被擋」：2～5 段時 2 段；8～16 段時 3 段；30 段時 5 段；59 段時 7 段。

**讀法**：時段數不到約 16 段時，**沒有任何規則**能可靠分辨 2% 和 20% 的模型。(a) 會擋掉 10～15% 的好模型、放行 33～64% 的壞模型；(c) 幾乎不擋好模型，但會放行 74～96% 的壞模型。小樣本時真正誠實的資訊是「上限」，所以兩個選項都一律醒目顯示上限，並保留「最少時段數」設定讓使用者自己把關。

### 0.4 新口徑試算（a183377 唯讀複本；窗長 60、持續口徑 k=2、每個連續區段從 0 起算；內建資料沒有時間缺口）

「段內」＝使用者基準段的後半；「段外」＝已確認正常列（模型適用產品、不在已知偏移）扣掉整段使用者基準段。下表的「時段數」是原設計用全部時段當分母的數字；修訂後持續口徑改用「可判定持續的時段數」當分母（每個連續區段少 1 段），**實作時以測試重算為準（NOT VERIFIED 於新分母）**。

| 情境 | 基準段（訓練／驗收） | D1 判定 | 段內 持續／單次／時段數 | 段外 持續／單次／時段數 | 已知偏移（單次） | (a) 能否啟用 | (c) 能否啟用（推論） |
|---|---|---|---|---|---|---|---|
| tep [0,600]（＝tep auto） | [0,300)／[300,600) | 開（iid，實測每段 0.32 秒） | 0／0／5 | **1／2／5** | 5/5 | 不能（段外 1 段） | 可以（1 段的下限約 1%） |
| tep [0,600]，加強檢查關（對照，舊行為） | 同上 | — | 0／0／5 | 0／0／5 | 5/5 | 可以 | 可以 |
| tep_tp「穩定優先」（＝現行 auto） | [510,877)／[877,1245) | 關（自相關 block_len 7，m=2 < 8） | 0／0／6 | **24／31／42**（5 個誤報事件） | 5/5 | 不能 | 不能（下限約 43%） |
| tep_tp「長度優先」／手選 [0,3000] | [0,1500)／[1500,3000) | 開（block_len 41，m=8） | 2／3／25 | 0／0／5 | **0/5** | 不能（段內＋偏移） | 不能（偏移 0/5） |
| tep_tp 整段 [0,3000) 擬合、只用段外驗收（選項 (e)，統計紅隊實測） | [0,3000)／無 | 開（m=16） | — | 0／0／5 | 5/5（持續 4/5） | 可以 | 可以 |
| synthetic [0,300]（不在精靈清單，只供測試） | [0,150)／[150,300) | 開（iid，0.11 秒） | 0／0／2 | 0／0／5 | 5/5 | 可以 | 可以 |

- 0 次誤報時，要證明真實誤報率 ≤ 5%，至少要 59 段可判定的時段（上限 4.95%）；58 段時上限是 5.03%。
- 「tep／tep_tp 在 (a) 下都不能啟用」是**這一次實現、段外只有 5 段**時的結果：tep 被擋，只是因為段外 5 段中有 1 段持續告警；D1 跨 seed 的期望約是 6/100。這不是「這兩個模型一定不好」的證據。
- tep_tp「長度優先」偏移 0/5，主因是舊精靈前後各半切分：只用前半 [0,1500) 擬合時，加強檢查開或關都是 0/5；整段 [0,3000) 擬合時（m=16）開了才 5/5。這是 DoD#2 的實際缺口，D1 規則本身補不了。

### 0.5 三條路徑在目前設計下的後果（給 Q1、Q2 用）

| 路徑 | (a) 原設計 | (c) 建議 | 首頁怎麼標示 |
|---|---|---|---|
| 內建示範資料（舊精靈：tep） | 不能成為現役 | 可以（推論） | 現役：照常；不能啟用時：「○ 待啟用（v1）」＋第一個原因 |
| 內建示範資料（舊精靈：tep_tp） | 不能 | 不能（加 (e) 後整段手選可以） | 同上 |
| 自家資料走舊精靈 | 精靈清單只有 tep／tep_tp，畫面上走不到；API 上沒有已知偏移 → `drift_unmeasured` → 不能 | 同左 | — |
| 自家資料走資料管理（M2 候選 → 工程驗證 → 套用） | 可以套用（不受啟用關卡限制，但要過 P0-10 的重疊與最少時段檢查） | 同左 | 「工作區 r1 · 離線回播・效能未驗證」，**會一直掛著**：沒有已知偏移資料，就沒有任何路徑能變成「已驗證」 |

最後一列是真正的產品問題：真實產線目前只能以「效能未驗證」的身分上首頁。要變成「已驗證」，需要讓使用者標記已知事件（P1），本步驟不做，但要讓使用者在裁決時看到（§12 Q2）。

### 0.6 對第二步介面的依賴（第二步完成後才能實作）

| 依賴 | 第二步實際介面（工作樹中的 `policy.py`、`sources.py`、`runner.py`、`demo.py`；以第二步合併版為準） | 第三步怎麼用 |
|---|---|---|
| 判斷規則設定模組 | `deploy/policy.py`：`Setting` dataclass（`key`／`label`／`unit`／`default`／`help`／`minimum`／`maximum`／`integer`）、`SETTINGS`、`read`、`value`、`update`、`PolicyUnreadable`、`POLICY_FILE` | 新增 4 項（§2）；`Setting` 加一個有預設值的欄位 `scope`（§2.3） |
| 設定畫面 | `frontend/workbench.policy_panel(state, error=None)`、`save_policy(...)`（數字輸入） | 4 項都是數字，直接出現在「判斷規則設定」區塊，不改元件 |
| 分段 | `sources.segment_starts(frame, *, stop_gap_minutes, sample_seconds=None)`、`sources.segment_ids(frame, *, stop_gap_minutes, sample_seconds=None, applicable=None, codes=None)`，`-1`＝不適用 | 經由 `demo._timeline_scope` 間接使用 |
| 時間線分段 helper | `demo._timeline_scope(bundle, frame, window, stop_gap_minutes) -> {segments, codes, model_grades, thin}`（適用產品取 `bundle.training_rows`） | 驗收**直接呼叫同一個 helper**（`acceptance.py` 內 lazy import，避免 demo↔acceptance 循環 import） |
| 計數歸零 | `runner.poll_once(..., segments=…)`：窗跨段或含 `-1` → `status="not_applicable"`、`cons=0`；新段第一窗 `cons=0`；全部不適用時發 RuntimeWarning | 驗收一律傳 `segments`；`not_applicable` 另計；警告收進揭露 |
| 停機門檻值 | `policy.value(data_dir, "stop_gap_minutes")`（預設 30）、`demo.default_stop_gap_minutes()` | 驗收分段用；值存進模型的設定快照（只記錄） |
| 首頁「待確認」 | `assets_overview` 的 `pending`／`evidence_time` 欄位（最後一段單次超標） | 第三步新增的首頁欄位改名 `pending_version`，**不得**重用 `pending` |
| 告警口徑說明 | `workbench.alarm_rule_note(...)` | 驗收卡的口徑說明沿用同一套措辭 |
| 資料管理分段 | `ReplayWorkspace.stop_gap_minutes()`、`score_snapshot(..., stop_gap_minutes=)` | 不改；P0-10 只加驗證前檢查 |
| 第二步契約測試 | step2 §7：`test_acceptance_persisted_count_matches_timeline_across_product_change_and_stop` | 由本步驟 3a 實作（T5-6） |
| `test_policy.py::test_registry_is_extensible_for_step3_settings` | 斷言 `set(policy.SETTINGS) == {"stop_gap_minutes"}` | **期望值會改**：5 項 |

---

## 1. 範圍與原則

- 不改偵測器數學：`health.py`、`detectors/`、`interface.py` 都不動。`HealthIndex._fit_fwer_calibration` 只在建模時於**複本**上多呼叫一次（它本來就會在第一次算 FWER 時被延遲呼叫），不改內容。
- 不動 benchmark／DoD 判定：`validation/*.py` 不呼叫本步驟改到的函式（原設計已 grep 確認）。`_auto_select_golden` 預設行為不變。
- `acceptance_summary` 與 `acceptance_from_dataset` 不帶 `policy` 時維持舊口徑。`acceptance_summary` 的 docstring 改寫成「**舊口徑（單次、只看基準段後半）、待清理、UI 不使用**；它與使用者裁決的持續口徑相互矛盾（Rule 7），已登記 backlog 移除」，並在 `docs/devlog` 的 backlog 加一條。舊的 A11 docstring（「驗收刻意用 k=1、線上 FPR ≤ 驗收」）只對舊路徑成立，同樣加註。
- Rule 3：registry 的不變式全部保留，只多兩條：「現役永不指向待啟用版本」「現役＝最高版、已啟用、未刪除」。
- 唯一權威來源：加強檢查的判定與設定快照以**模型檔（bundle）**為準；registry 與 M2 紀錄裡的同名欄位是快取，有等值測試（T7-4）。

---

## 2. 判斷規則設定

### 2.1 新增 4 項（`deploy/policy.py` 的 `SETTINGS`）

| 鍵 | 畫面名稱 | 範圍 | 預設 | 單位 | 作用範圍（§2.3） | 說明（help，白話） |
|---|---|---|---|---|---|---|
| `fwer_min_cal_windows` | 加強檢查門檻（比較樣本段數） | 整數 1–100 | 8 | 段 | 隨模型凍結 | 資料前後相依時，訓練資料最後三分之一至少要切得出幾段完整時段當比較樣本，才開加強檢查。調低會讓較短的基準段也開，但正常時段誤報可能增加：在模擬資料上，7 段約多 4 個百分點，6 段約多 8 個百分點。8 是用模擬資料（TEP 保時序、每段 60 筆、持續告警口徑）定的暫定值。 |
| `fwer_max_seconds_per_window` | 加強檢查每段計算上限 | 小數 0.1–60 | 2 | 秒 | 隨模型凍結 | 資料前後不相依時，建模當下會先用正常時段試算每段加強檢查要幾秒，超過上限就不開。上限依正常時段估計；出現告警的時段因為其他檢查也會變慢，總時間約為 2 倍。調高會讓建模、回播、首頁刷新與排程都變慢。秒數會因電腦與當下負載不同而不同。 |
| `acceptance_min_windows` | 驗收最少時段數 | 整數 0–1000 | 0 | 段 | 啟用當下判斷 | 誤報率至少要量幾段可判定的正常時段才算數。0＝不設下限，但一律顯示統計上限。設了以後，不足的版本標「誤報未驗證」，不能啟用為現役；資料管理的工程驗證也要求至少這麼多段。參考：0 次誤報要證明 ≤ 5%，需要 59 段。 |
| `acceptance_alarm_count` | 驗收誤報計法 | 整數 1–2 | 2 | 段 | 啟用當下判斷 | 幾段連續超標才算一次誤報。2＝持續告警（連續 2 段超標，會變成待辦，與首頁燈號相同）；1＝單次超標（任何一段超標就算，較嚴）。只影響驗收報告與啟用關卡；首頁燈號一律用持續告警。加強檢查門檻是用持續告警標定的；改成 1 時，誤報會比標定時高（模擬資料上約多 6 個百分點）。 |

- 用整數 1／2 表示計法，而不是新增「選項型」設定：第二步的 `Setting`、`_number`、`update` 的訊息格式（`{old:g}`）與畫面數字輸入框都能直接用，不改型別、不改元件（Rule 2、Rule 11）。畫面名稱與 help 寫清楚 1、2 的意思，滿足「使用者可自行設定持續／單次」的裁決。
- 2 的意思是「與首頁相同的持續口徑」：計數用模型自己的 `config.drift_persistence_k`（目前是 2）。
- `stop_gap_minutes`（第二步，預設 30）不動。
- 「目標誤報率 5%」維持程式常數（`acceptance.TARGET_FPR = 0.05`），**不**開成設定（Rule 2：使用者沒有要求）。

### 2.2 存放與稽核

沿用第二步：`DATA_DIR/policy.json`，有版本號；每次修改記下修改人、時間、理由、修改前後的值；檔案損壞時明講、不退回預設、不覆寫。第三步只新增 `SETTINGS` 條目與 `scope` 欄位，不另寫存放。

### 2.3 三種作用範圍（`Setting.scope`，預設 `"live"`，第二步既有條目行為不變）

| scope | 鍵 | 什麼時候讀 | 「設定不同」時畫面怎麼寫 |
|---|---|---|---|
| `model`（隨模型凍結） | `fwer_min_cal_windows`、`fwer_max_seconds_per_window` | 建模當下，決定 `bundle.compute_fwer`；之後不再讀 | 「此模型建立時的加強檢查門檻是 8 段（目前 7 段）。舊模型不會自動改變；要套用新設定，請重新建模。」 |
| `decision`（啟用當下判斷） | `acceptance_min_windows`、`acceptance_alarm_count` | 每次算啟用關卡、顯示驗收卡、資料管理驗證與套用前 | 不顯示「舊設定」；驗收卡與啟用區一律寫「依目前設定（最少 30 段、持續告警）判斷」；若和建模當時不同，加一行小字「建模當時：最少 0 段」 |
| `live`（即時生效） | `stop_gap_minutes` | 時間線、首頁、排程、資料管理即時讀 | 「驗收時停機門檻是 30 分鐘，線上目前用 45 分鐘；驗收的持續告警數可能和線上不同。要一致，請重新建模。」 |

- 為什麼最少時段數與計法用啟用當下（Rule 7，流程紅隊 vs 相容紅隊擇一）：裁決原文是「設了之後，未達者標『誤報未驗證』→ 不能設為現役」，使用者改了設定就期待生效；而且驗收已存下 single、persistent、scored、eligible 四個計數，不必重算。凍結只該用在會改變模型數學或計分的值。相容紅隊建議的「全部凍結」與統計紅隊建議的「取較嚴者」都不採用：前者違反裁決字面；後者在使用者有理由地調低設定時仍擋，畫面寫「依目前設定 0 段」卻被擋，更難理解。
- 停機門檻存進快照只是紀錄，§8.1 的區塊說明寫明這一項例外：「改停機門檻會立即影響線上，但不會重算已建模型的驗收數字」。

### 2.4 隨模型保存（驗收與上線一致、事後可追溯）

- 建模時讀一次設定，產生**快照**：`{"version": n, "taken_at": ISO, "values": {5 個鍵: 值}}`。
- 權威來源：`ModelBundle.policy_snapshot`（新欄位，預設 None）。快取：registry 模型紀錄 `acceptance["policy"]`、M2 候選 `calibration["policy"]`。
- `policy.diff(snapshot, current_state) -> list[dict]`：回傳 `{key, label, scope, then, now}`，畫面依 scope 套用 §2.3 的文字。
- 設定檔損壞（`PolicyUnreadable`）時，建模、建立候選、工程驗證、啟用都擋下並說明原因，**不**用預設值硬建。理由：用預設值等於無聲改了判斷規則（與第二步同一原則）。

---

## 3. P0-5：驗收在基準段外的正常資料上量

### 3.1 資料流

```
demo_app._build ─(policy 快照)→ demo.build_model_for_process(…, policy=snap)
   └→ acceptance.acceptance_from_dataset(dataset, golden=…, policy=snap, return_bundle=True)   # compute_fwer 不得傳
        ├ sel（使用者基準段）→ split_golden_indices → fit_idx / hold_idx（不變）
        ├ hi = HealthIndex().fit(X[fit_idx])
        ├ W = window or cfg.drift_window（有效窗長，傳給 decide 與評分）
        ├ rule, hi = fwer_rule.decide(hi, W, min_cal_windows=…, max_seconds=…)   # 3b 起；3a 先固定 compute_fwer=False、rule=None
        ├ bundle = build_bundle(..., compute_fwer=rule.enabled)；bundle.training_rows = fit_idx；bundle.fwer_rule、bundle.policy_snapshot
        ├ scope = demo._timeline_scope(bundle, fr, W, snap.stop_gap)        # 與時間線、首頁同一個 helper（lazy import）
        │     seg_all = scope["segments"]；applicable = seg_all >= 0
        ├ 有真值（gt.drift_mask 不是 None）：
        │     truth_normal = applicable & ~drift_mask
        │     inside  = hold_idx ∩ truth_normal
        │     outside = truth_normal & ~sel          （最多 100 個時段，§3.6）
        │     drift   = drift_mask & ~sel
        │   沒有真值：inside = hold_idx；outside 不可得；drift 不可得
        └→ acceptance_report(..., groups={inside, outside, drift}, segments=seg_all, policy=snap)
              每群組：_runs(列號) 分成連續區段 → 每段 poll_once(bundle, 該段, RunnerState(), window=W,
                       segments=seg_all[該段列號], compute_fwer=None, persistence_k=None)
```

- **同一個分段 helper**：驗收直接呼叫 `demo._timeline_scope`，所以適用產品（`training_rows` 內出現過的產品）、停機切段、`-1` 的規則都與時間線、首頁、產線明細相同。`acceptance.py` 在函式內 `from .demo import _timeline_scope`（demo 在模組層 import acceptance，lazy import 避免循環）。不另寫一份。
- **錨定**：每個連續區段從自己的第一列起算格線，與現行 `score_runs` 和資料管理相同；舊時間線從第 0 列起算。計數規則（k、換產品或停機歸零、`not_applicable`）完全相同，只有格線起點不同。T5-6 在格線對齊的資料上要求逐窗相等。
- `compute_fwer=None`、`persistence_k=None`：一律讀 bundle，與線上 `poll_once` 預設相同。**驗收裡不再寫死 False 或 k=1。**
- 真值只用來**評估**，不參與建模或選段（與第二步 `_timeline_scope` 的原則相同）。
- **基準段混到已知偏移或其他產品**：有真值時，段內只取 `hold ∩ truth_normal`；報告加 `selection_contamination = {"drift_rows": …, "other_product_rows": …}`，驗收卡顯示「所選基準段含已知偏移 N 列（已從驗收排除，但訓練用到的前半仍包含它們）」。偏移群組排除選段內的列，不在訓練列上量偵測力。
- **段外會隨選段改變**：段外＝已確認正常資料扣掉使用者選段，選得越長段外越少（tep_tp [0,3000] 只剩乾淨回歸 5 段）。驗收卡在段外那一列加小字「段外資料隨所選基準段不同而不同，不同選段的數字不能直接比較」；A10 的選擇偏誤揭露保留。
- 偵測力（`drift_recall`、`recall_ok`）沿用現行定義：**單次**窗告警率 > 0.5 才算過（D2 的「抓不到已知偏移」以窗層級判定；不改定義是 Rule 3）。另外並列持續口徑：`drift.persistent / drift.eligible`，以及「第一次持續告警出現在偏移開始後第幾段」，只供顯示。驗收卡偵測力那一行寫明「以單次超標計」。

### 3.2 群組統計 `_group_stats(scores, k)`

對每個群組（多個連續區段的 `poll_once` 輸出，各自依序）計算：

| 欄位 | 定義 |
|---|---|
| `windows` | 時段總數（含不評分的） |
| `not_applicable` | `status == "not_applicable"`（跨換線／停機或其他產品）；**不進任何分母**，另計揭露 |
| `unavailable` | `status == "unavailable"`；段內、偏移群組維持現行拋錯；段外**排除並揭露**（§3.6） |
| `scored` | 有分數的時段數（單次口徑的分母） |
| `single` | `raw_alarm` 為 True 的時段數 |
| `eligible` | 「可判定持續告警」的時段數：該時段前面、在同一個連續區段且同一段號內，已經連續有 k−1 個有分數的時段（遇到 `not_applicable`、`unavailable`、區段開頭或段號改變就重新累計）。k=1 時等於 `scored`。這正是 `poll_once` 的 `cons` 能到達 k 的時段 |
| `persistent` | `persisted_alarm` 為 True 的時段數 |
| `events` | 誤報事件數：持續告警的連續段落數（會變成幾筆待辦） |

依計法（`acceptance_alarm_count`）取：`alarms, denom = (single, scored)` 或 `(persistent, eligible)`；`rate = alarms/denom`（denom=0 → None）；`upper95 = fpr_upper95(alarms, denom)`；`lower95 = fpr_lower95(alarms, denom)`。**兩種計法的四個計數都存下**，所以啟用當下改計法不用重算。

例：synthetic 段內 2 時段、0 次、k=2 → eligible=1 → 上限 95%（原設計用 2 當分母算出 77.6%，偏低）。

### 3.3 統計上下限（不引入新依賴）

單側 95%，Clopper–Pearson：

$$U(k,n)=\begin{cases}\text{無法估計} & n=0\\ \mathrm{Beta}^{-1}(0.95;\,k+1,\,n-k) & k<n\\ 1 & k=n\end{cases}\qquad L(k,n)=\begin{cases}0 & k=0\\ \mathrm{Beta}^{-1}(0.05;\,k,\,n-k+1) & k>0\end{cases}$$

k=0 時 $U=1-0.05^{1/n}$（測試交叉檢查閉式）。

```python
from scipy.stats import beta   # scipy 已在 pyproject 依賴中

def fpr_upper95(k: int, n: int) -> float | None:
    """單側 Clopper–Pearson 上限；n=0 回 None。假設各時段獨立；連續製程前後相依時真實不確定性更大，此上限偏樂觀。"""
    if n <= 0: return None
    return 1.0 if k >= n else float(beta.ppf(0.95, k + 1, n - k))

def fpr_lower95(k: int, n: int) -> float | None:
    if n <= 0: return None
    return 0.0 if k <= 0 else float(beta.ppf(0.05, k, n - k + 1))
```

已核對：0/1 → 95.0%，0/2 → 77.6%，0/4 → 52.7%，0/5 → 45.1%，0/6 → 39.3%，0/58 → 5.03%，0/59 → 4.95%，1/4 → 上限 75.1%／下限 1.27%，1/5 → 下限 1.02%，2/24 → 下限 1.50%，24/39 → 下限 47.1%，24/42 → 上限 70.2%／下限 43.3%，31/42 → 上限 84.6%。

持續口徑下的限制（畫面寫明）：持續告警時段彼此相關，上限把每段當成獨立試驗，是近似值。

### 3.4 一個真相：啟用關卡與誤報判準（`deploy/activation.py`，新的輕量模組）

`activation.py` 只吃 dict、不 import 任何偵測器或 sklearn；`acceptance.py`、`assets.py`、`frontend` 都從這裡取，registry 層不會因此變重或出現循環 import。

```python
def activation_blockers(acc: dict | None, criteria: dict) -> list[dict]:
    """依 D2 回傳不能啟用的原因（空＝可以啟用）。criteria＝啟用當下的 {min_windows, alarm_count}。
    只從 acc["groups"]／acc["drift"]／acc["y_fpr_ok"] 推導；fpr_ok／passed／verdict 都由它衍生，不另算。"""
```

| code | 條件 | 白話原因（範例） | 補救（做得到的） |
|---|---|---|---|
| `legacy_acceptance` | `acc` 沒有或 `schema` 不是 2 | 這個版本的驗收是舊格式，沒有量基準段外的正常資料。 | 請重新建模。 |
| `fpr_unmeasured` | **主要群組**的分母 = 0 | 沒有可驗收的正常時段：基準段後半只有 55 筆，不足一段（每段 60 筆），而且這份資料沒有基準段外的已確認正常資料。 | 請選更長的正常基準段：至少 {2W} 筆（W＝每段筆數），後半才切得出 1 段；要量得出持續告警，至少 {4W} 筆。 |
| `fpr_high_outside` | 段外依 Q1 規則超標 | 樣本多（≥ 59）：「基準段外的正常資料 42 段中有 24 段持續告警（57%），共 5 次誤報事件，超過 5%。」樣本少：「基準段外只有 5 段可驗收，其中 1 段持續告警；樣本少，真實誤報率可能在 1%～75% 之間。」 | 樣本多：「基準段可能沒涵蓋這些正常操作狀態；請對照操作紀錄，改選涵蓋更多正常操作狀態的期間。」樣本少：「段外時段數由資料決定，換選段不一定會增加；這是這份資料本身的限制。」 |
| `fpr_high_inside` | 段內依 Q1 規則超標 | 這段正常資料在後半段就誤報：24 段中 2 段持續告警（8%）。 | 「基準段前後半不一致：請改選前後狀態一致的正常期間（對照操作紀錄）。」（→ TF-2（090d65e）起多一句「，或選長一點、確定正常的期間。」） |
| `fpr_unverified` | `min_windows > 0` 且主要群組分母 < `min_windows` | 依目前設定，至少要 30 段可判定的時段；這次只有 5 段（誤報未驗證）。 | 「提供更多已確認正常的資料，或由有權限的人在『判斷規則設定』調整最少時段數（需填理由，會留紀錄）。」 |
| `drift_unmeasured` | `drift_recall is None` | 這份資料沒有已知偏移的時段，無法驗證抓不抓得到偏移（偵測力未驗證）。 | 「這是這份資料本身的限制，不是操作錯誤。」（是否擋，見 §12 Q2） |
| `drift_low` | `recall_ok is False` | 已知偏移的 5 段只抓到 0 段（以單次超標計）。這個模型可能抓不到真正的偏移。 | 「若第①關取消勾選了部分參數，請改回全參數。目前精靈用基準段前半訓練、後半驗收，訓練資料只有一半；若仍抓不到，代表這份基準段訓練出的模型偵測力不足。」 |
| `y_fpr_high` | `y_fpr_ok is False` | 品質（Y）側在基準段後半誤報 12%，超過 5%。 | 「品質預測在正常段也報異常，請確認基準段的品質量測正常。」 |

- 0 時段的非主要群組不產生 blocker，畫面列「未量測」並提示（例：synthetic [0,110] 段內 0 段、段外 8 段 0 次 → 不擋，但寫「基準段後半不足一段，只用段外資料判斷」）。
- `fpr_ok`（存進 dict）＝ 建模當下設定下「沒有 `fpr_*` 類 blocker」；`passed` ＝ 沒有任何 blocker 且 `spc_blind` 不是 False；verdict 逐條列 blocker 原因。三者是**建模當時的紀錄**；畫面與 registry 的關卡一律**即時**呼叫 `activation_blockers(acc, 目前設定)`（§2.3）。
- 「超標」的規則依使用者在 §12 Q1 的裁決寫成程式常數 `FPR_GATE_RULE`（`"point"`＝(a) 或 `"lower"`＝(c)），不是設定（Rule 2）。
- `spc_blind` **不是**啟用條件，維持既有行為（只在 `passed` 與 verdict）。
- **全部原因都是資料限制時**（只有 `fpr_unmeasured` 且沒有段外、`drift_unmeasured`、樣本少的 `fpr_high_outside`），擋下區最後加一句：「這是驗收規則對這份資料的誠實結果，不是操作錯誤；換選段不一定能通過。」

### 3.5 驗收報告的欄位（registry `acceptance` dict；向後相容）

```jsonc
{
  "available": true,
  "schema": 2,                         // 沒有這個鍵＝舊版快照，畫面走舊版顯示（§8.7）
  // ---- 舊鍵：意義不變 ----
  "holdout_golden_fpr": 0.0,           // 段內單次超標率（scored 為分母；原意）；0 時段時為 null（不寫 NaN）
  "drift_recall": 1.0, "recall_ok": true, "spc_blind": true,
  "y_holdout_fpr": null, "y_fpr_ok": null,
  // ---- 由 activation_blockers 衍生（建模當時的紀錄）----
  "fpr_ok": false, "passed": false, "verdict": "…", "estimate_note": "…",
  // ---- 新增 ----
  "target_fpr": 0.05, "window": 60, "persistence_k": 2,
  "groups": {
    "inside":  {"source": "holdout_in_selection", "rows": 368, "row_runs": [[877,1245]], "time_span": ["…","…"],
                "windows": 6, "not_applicable": 0, "unavailable": 0, "scored": 6, "eligible": 5,
                "single": 0, "persistent": 0, "events": 0},
    "outside": {"source": "truth_normal",          // 或 "unavailable"（無真值；其餘欄位為 null）
                "rows": 2565, "row_runs": [[0,510],[1245,3000],[3300,3600]], "includes_clean_reentry": true,
                "windows": 42, "not_applicable": 0, "unavailable": 0, "scored": 42, "eligible": 39,
                "single": 31, "persistent": 24, "events": 5, "capped": false}
  },
  "primary_group": "outside",          // 段外可得就是 outside，否則 inside
  "selection_contamination": {"drift_rows": 0, "other_product_rows": 0},
  "drift": {"windows": 5, "scored": 5, "single": 5, "eligible": 4, "persistent": 4, "first_persistent_window": 2},
  "fwer_rule": { … §4.1 … },           // bundle.fwer_rule 的快取
  "policy": {"version": 3, "taken_at": "…", "values": { … 5 鍵 … }},   // bundle.policy_snapshot 的快取
  "warnings": ["…"]                    // 例：段外有 2 段無法評分已排除；poll_once 全部不適用的警告
}
```

- 比率、上下限**不存**，由畫面與關卡依當下計法即時算（避免兩種口徑的數字同時存在；統計 should、相容 should）。
- 例中的 eligible 數字是示意，實作時以測試重算。
- `time_span` 取 `timestamp` 欄；沒有時間欄就是 null，畫面改顯示列號。

### 3.6 0 時段、無法評分與成本上界

- 段內 0 時段（例如 synthetic [0,110] 的後半只有 55 筆）：記 `windows=0`；新路徑**不再**讓整個驗收 `available=False`。
- 段內、偏移群組出現 `unavailable`：沿用現行拋錯（`acceptance_unavailable`，不存檔），因為這是使用者選的資料，應該修正後重來（Rule 3）。
- 段外出現 `unavailable`：排除、計數、寫進 `warnings` 與驗收卡（「段外有 2 段無法評分，已排除」）。段外常是整段歷史，不能因一段壞資料就整個驗收失敗。
- 段外成本上界：常數 `OUTSIDE_MAX_WINDOWS = 100`。超過時依時間順序取**完整的連續區段**直到 100 段為止（不拆區段，才不破壞持續計數），`capped: true`，驗收卡寫「段外共 N 段，只評了前 100 段（避免建模等太久）」。舊精靈的 tep／tep_tp 都不會碰到（最多 42 段）；這是 `acceptance_from_dataset` 作為通用 API 的保護。

### 3.7 改動點（以函式定位）

| 檔案／函式 | 改動 |
|---|---|
| `deploy/activation.py`（新） | `activation_blockers`、`FPR_GATE_RULE`、`fpr_view(group, alarm_count)`（回 alarms／denom／rate／upper95／lower95，畫面共用）、`remedy(code, ctx)` |
| `acceptance.fpr_upper95`、`fpr_lower95` | 新增（§3.3） |
| `acceptance._group_stats(scores, k)` | 新增（§3.2） |
| `acceptance.AcceptanceReport` | 新增選填欄位（全部有預設值，舊建構方式相容）：`schema=1`、`groups=None`、`primary_group=None`、`drift_stats=None`、`selection_contamination=None`、`fwer_rule=None`、`policy=None`、`warnings=()`。`schema==2` 時 `fpr_ok`／`passed`／`verdict()` 改由 `activation_blockers` 衍生；`schema==1` 完全走舊路徑 |
| `acceptance.acceptance_report` | 新增選填 `groups`、`segments`、`policy`；`policy is None` 時完全走舊路徑 |
| `acceptance.acceptance_from_dataset` | 新增 `policy=None`；`compute_fwer` 預設改成 `None`（舊路徑 None→True，行為不變）；給了 policy 又明確給 `compute_fwer` → ValueError「加強檢查由 D1 規則決定，不接受 compute_fwer」 |
| `demo._acceptance_dict` | schema 2 輸出 §3.5；`holdout_golden_fpr` 非有限值寫 null |
| `demo.build_model_for_process` | 新增 `policy=None`（None→`policy` 預設值）。**3a、3b 的存檔關卡維持舊鍵判斷**：`holdout_golden_fpr` 為 null 或 > 0.05，或 `y_fpr_ok is False` → 不存檔（與今天相同的行為，只是擋下訊息改寫成真正原因）。3c 才改成一律存成待啟用（§6） |
| `demo.acceptance_summary` | 不改程式；docstring 標「舊口徑、待清理、UI 不用」（§1） |

---

## 4. P0-7：加強檢查依 D1 規則在建模時決定

### 4.1 新模組 `src/health_index/deploy/fwer_rule.py`

```python
RULE_VERSION = "D1-2026-10"

def decide(hi: HealthIndex, window: int, *, min_cal_windows: int = 8, max_seconds: float = 2.0) -> tuple[dict, HealthIndex]:
    """D1：建模當下決定 bundle.compute_fwer；只用訓練資料，不看真值。
    在 hi 的複本上校準與試算：判定開 → 回傳已校準的複本；判定關 → 回傳原本的 hi（不帶校準子模型，模型檔不變大）。"""
```

判定步驟：
1. `n_fit = len(hi._golden_)`（實際送進 fit 的列數），`W = window`（呼叫端傳**有效窗長**：`window or bundle.window or cfg.drift_window`），`block_len = int(hi.drift_.block_len_)`。
2. `probe = copy.deepcopy(hi)`；在 `warnings.catch_warnings(record=True)` 內呼叫 `probe._fit_fwer_calibration()`。這和第一次算 FWER 時延遲呼叫的是同一個函式，數學不變；`config.random_state` 固定，所以結果與上線時相同。收到的警告（例如「FWER split 停用」）放進回傳的 `warnings`，**不吞掉**；呼叫端（驗收、M2 `_calibration`）要合併進自己的揭露。
3. `probe._fwer_split_` 為 False → 關，`reason_code="no_split"`。
4. `block_len > 1`（block 路徑）：`n_cal = len(probe._fwer_cal_)`，`m = n_cal // W`（等同 D1 公式 `floor((n_fit − floor(2·n_fit/3)) / W)`，統計紅隊已逐情境核對相同）。`m ≥ min_cal_windows` → 開（`block_enough`），否則關（`block_short`）。
5. `block_len ≤ 1`（iid 路徑）：在 `probe._golden_[-W:]` 上試算 `probe.score(·, compute_fwer=True)` 的時間。第一次 > 2×上限時立刻停；否則量 3 次取中位數。中位數 ≤ `max_seconds` → 開（`iid_fast`），否則關（`iid_slow`）。
6. block 路徑也量一次時間，**只記錄、不參與判定**（D1 原文只規定 iid 要量）。
7. 回傳 `(rule, probe if enabled else hi)`。

回傳的 rule：

```jsonc
{"rule_version": "D1-2026-10", "enabled": false, "path": "block",          // block | iid | no_split
 "reason_code": "block_short", "block_len": 7, "n_fit": 367, "n_cal": 123, "m": 2,
 "threshold_m": 8, "seconds_per_window": 0.144, "seconds_samples": [0.15, 0.14, 0.14],
 "max_seconds": 2.0, "calibrated_basis": "persistent",
 "machine": {"platform": "Windows-11…", "cpu_count": 8, "omp_threads": null},
 "warnings": ["…"]}
```

- 「需要多長才會開」：`need_fit = 3·m_min·W − 2`；W=60、m_min=8 時 `need_fit = 1438`。舊精靈前後各半，選段要 `need_sel = 2·need_fit = 2,876` 筆；M2 候選整段訓練，訓練段要 1,438 筆。畫面寫精確數字「2,876」（不四捨五入，與測試一致）。
- `forecast(n_selected, window, *, half: bool, min_cal_windows) -> dict`：純算術，回傳 `need_fit`、`need_sel`、`m_if_block`，供第②關的被動提示。
- **iid 計時不完全可重現**（風險 §11.1-3）：不改成確定性的運算量代理，因為使用者裁決的上限單位就是「每段秒數」，代理仍要逐機校準成秒。改為：判定結果凍結在模型、量到的秒數與機器資訊一併保存、help 寫明「告警時段約 2 倍」與「依電腦與負載不同」。

### 4.2 接線

| 地方 | 改動 |
|---|---|
| `acceptance.acceptance_from_dataset`（新路徑） | fit 後 `rule, hi = fwer_rule.decide(hi, W, …)`，`build_bundle(compute_fwer=rule["enabled"])`；設 `bundle.fwer_rule`、`bundle.policy_snapshot`；驗收在同一個 bundle 上跑，`compute_fwer=None` |
| `bundle.ModelBundle` | 新欄位 `fwer_rule: dict \| None = None`、`policy_snapshot: dict \| None = None`。dataclass 預設值成為類別屬性，舊 joblib 讀出來就是 None（與 `window` 同一模式）。**不進指紋** |
| `runner.poll_once`、`demo.score_timeline`、`window_detail`、首頁 | **不改**：本來就讀 `bundle.compute_fwer` |
| `candidate_workspace.build_candidate`（M2） | 改成 `rule, health = fwer_rule.decide(health, w, …)`，用**候選自己的訓練段**決定，不再沿用 `plan['settings']['compute_fwer']`（plan 保留原模型的設定，只供顯示）。`probe` 檢查不變（決定開但算不出 p 值時，仍拒絕發布）。`calibration` 加 `fwer_rule`、`policy`；`rule["warnings"]` 併入 `calibration["warnings"]`。使用者裁決選這個做法，與 codex §10.2「沿用原模型」衝突（§11.1-5） |
| `candidate_workspace.compare`、`replay_workspace.validate` | 兩版 `settings` **只有** `compute_fwer` 不同時不再拋錯，報告加 `settings_diff = {"compute_fwer": {"reference": false, "candidate": true}}`。`window`／`step`／`persistence_k`／`sample_seconds`／`anchor` 不同仍拒絕（窗無法逐一配對，理由寫進錯誤訊息） |
| `candidate_workspace.prepare`（plan 預覽） | plan 加 `fwer_forecast`（`forecast(len(training), w, half=False, …)`），預覽顯示「依目前長度，若資料前後相依，加強檢查不會開（約需 1,438 筆）」，不附任何「改用…」 |
| `candidate_workspace._calibration` | 透傳 `fwer_rule`；舊紀錄沒有就回 None |
| `demo.fwer_preview(dataset, golden_spec, window, features)`（新） | 第②關「試算加強檢查」按鈕用：與建模相同的選段、切分、fit，再呼叫 `decide`；回傳 rule。成本約 fit 0.4 秒＋校準＋最多 3 段試算 |

### 4.3 畫面說明的共用函式

`frontend/workbench.fwer_note(rule, *, acc=None, alarm_count=2, policy_diff=None) -> html.Div`，用在精靈第④關、版本紀錄、產線明細、M2 候選資訊、比較／驗證報告五處。文字見 §8.4。`acc` 給了時，「已開啟」說明**先引用這個模型自己的段外數字**，模擬資料的平均值放括號。

---

## 5. 自動選段：「穩定優先」（現行）與「長度優先」（新增）

### 5.1 規則

- **穩定優先**（`"auto"`，不變）：`_auto_select_golden` 取**最早**的乾淨平穩區段（段內漂移 < `golden_auto_ramp_max`、不是死感測器、長度 ≥ min_len）。
- **長度優先**（`"auto_long"`，新增）：用同一組變點和同一套乾淨準則。
  1. 從頭找相鄰、**同產品**、各自都乾淨平穩的區段，合併成連續區段（不要求每一小段都夠長）。
  2. 取**最早**一個「合併後長度 ≥ min_len、而且合併後漂移也 < 上限」的合併區段，整段當基準。
  3. 都沒有就退回穩定優先的結果，並提示「沒有可延長的平穩段」。
- 保留「最早」：golden-A 的語義是最早的乾淨基準；只往後延伸，不跳到較晚的區段（`_auto_select_golden` docstring 記錄過「全資料最長」誤選後段偏移的實證）。
- 實作：`adapters/dataframe._auto_select_golden(..., prefer="stable", labels=None)`；`prefer="stable"` 是預設，行為逐位不變。`demo.golden_arg_from_spec(name, "auto_long")` 用 `grade_label` 當 `labels`，回傳 bool mask，`_resolve_golden`、`acceptance_from_dataset` 不用改。

### 5.2 試算（原設計 `designer/cpd.py`、`ramp.py`）

| 資料 | 穩定優先 | 長度優先 | D1 |
|---|---|---|---|
| tep_tp | [510,1245) 735 筆 | [0,3000) 3000 筆（8 個變點區段全部乾淨，合併後漂移 0.085 < 0.5；在 3000 被產品 B 切斷） | m=8，會開 |
| tep | [0,600) | [0,600)（下一段是產品 B） | iid，與長度無關 |
| synthetic | [0,300) | [0,300) | iid |

長度優先在 tep_tp 上 D1 會開，但偏移仍是 0/5（§0.4），**加強檢查開了不代表能通過驗收**；畫面不把它當補救方式推薦。窗長改成 70 時，n_fit 1500 → m=7 → 不會開。

### 5.3 UI（精靈第②關）

- `golden-mode` 選項：「自動建議：穩定優先（預設）」（`auto`）、「自動建議：長度優先」（`auto_long`）、兩個進階選項不變。不寫「推薦」；兩者差異只在 §8.2 的選項說明。
- `_golden_preview` 加 `State("window","value")`；讀數後面附 `forecast` 的**被動提示**（只在長度不足時出現，條件句）。
- 新按鈕「試算加強檢查會不會開」→ `demo.fwer_preview` → 顯示一行判定（開／不開與原因）。被動提示寫「按『試算』可確認這條線實際會不會開」。這解決「iid 資料（如 tep）也看到『不會開』」的誤導：被動提示只是長度條件，按鈕給的是與建模相同的真實判定。
- `_auto_golden`（「重新自動挑選」）依目前模式呼叫 `auto` 或 `auto_long`。

---

## 6. P0-6：建模與啟用分開

### 6.1 registry 表示「待啟用」

| 欄位 | 意義 | 舊資料 |
|---|---|---|
| `pending_activation` | `True`＝已建立、尚未啟用 | **沒有這個鍵＝已啟用過**（舊模型都是建好就設為現役） |
| `activated_at` / `activated_by` / `activation_note` / `activation_criteria` | 啟用當下寫入（criteria＝啟用時的最少時段數與計法） | 舊資料沒有，畫面顯示「（舊版，建立即啟用）」 |

不用 `candidate` 這個名字：資料管理（M2）已有「候選」，而且規則相反（M2 候選可經套用上首頁；registry 待啟用版本必須過啟用關卡）。畫面一律稱「待啟用版本」。

不變式（`docs/design/model_registry_design.md` 既有條目全部保留）：

1. 現役是衍生值：model 是現役 ⇔ `id == process.current_model_id`。
2. **新增**：`current_model_id` 永遠不指向 `pending_activation is True` 的紀錄。
3. **新增**：現役＝同製程「最高版、已啟用（非待啟用）、未刪除」的版本。由 `activate_model` 的版本檢查保證（見下），所以 `_recompute_current` 的「取最高版」在加上「排除待啟用」後仍然正確，刪除不相干版本或還原製程都不會悄悄換現役。（既有的 `restore_model` 不重算現役，這個既有行為不變。）
4. `next_version` 單調；軟刪除只翻旗標、不刪檔；不變。
5. `_SCHEMA_VERSION` 維持 1；新欄位是加法。舊程式不檢查版本號，提高版本號也擋不住舊程式，所以不提高（§11.1-6）。

`AssetStore` 的改動：
- `_recompute_current`：`live = [m … if not m["deleted"] and not m.get("pending_activation")]`。
- `record_build(..., activate: bool = True)`：預設維持今天的行為（`tools/verify_workspace_*`、`test_assets.py` 不用改）。`activate=False` 時寫 `pending_activation=True`，不動 `current_model_id`，稽核動作 `build_pending`，細節「v3 golden=[…]，待啟用」。
- `activate_model(model_id, *, by, at, note="", criteria)`（新增；`criteria` 必填、不給預設值）：
  - `by` 空白 → ValueError「請填寫啟用人姓名／工號」。
  - 模型或製程已刪除 → ValueError。
  - 不是待啟用 → ValueError「只有待啟用的版本可以啟用」。
  - 目前現役版本號 > 這個版本 → ValueError「較新的 v3 已是現役，較舊的待啟用版本不能啟用；要退回請先刪除 v3」。
  - `activation_blockers(m["acceptance"], criteria)` 不是空的 → `ActivationBlocked(blockers)`（ValueError 子類），訊息逐條列原因。
  - 通過：`pending_activation=False`、寫啟用欄位、`current_model_id=mid`、稽核 `activate_model`（細節「v3 取代 v2；依最少 0 段、持續告警；理由…」）。
  - **關卡放在 registry 層**。呼叫端可以傳入任何 criteria，但 criteria 會寫進稽核，可追溯（registry 不知道 `DATA_DIR`，不自己讀設定檔）。
- `history`、`list_models`、`current_model`：不改。

### 6.2 demo 層

- `build_model_for_process`（3c）：
  - 誤報／Y 誤報**不再擋存檔**；驗收能跑完就存檔、`record_build(activate=False)`。
  - 回傳 `{saved: True, pending: True, model, build, acceptance, activation: {allowed, blockers}}`（blockers 用當下設定算）。
  - 驗收跑不起來時維持 `saved=False`、`block_reason="acceptance_unavailable"`，附白話原因。`artifact_exists` 不變。
- `activate_model_for_process(registry_path, models_dir, data_dir, model_id, *, by, at, note="")`（新增）：
  - `storage.require_writable(ctx, 'registry_write')`；`policy.read(data_dir)` 取 criteria（損壞 → 擋並說明）。
  - 製程已綁定工作區使用版本 → ValueError「此製程已有工作區使用版本，請從『資料管理』更換」（與 `_build` 對綁定線的既有處理一致）。
  - `bundle.load(verify=True)` 確認模型檔存在、指紋相符；再呼叫 `AssetStore.activate_model`；之後 `storage.remember`。
- `assets_overview`：對 placeholder 製程（沒有現役），若有未刪除的待啟用版本，加 `pending_version = {"version": 3, "allowed": False, "first_reason": "…"}`（設定讀不到時只給版本號）。**不新增燈號**，綠／紅分母照舊不含 placeholder。欄名不用 `pending`（第二步已用於「待確認」）。
- `data_workspace.read_model_catalog`：每筆加 `is_pending`。`DataWorkspace.evaluate` 拒絕待啟用版本：「此版本尚未啟用，不能作為原模型；請先在監控設定啟用」。下拉選單把它列成停用選項。
- `replay_workspace._capture_legacy`：製程沒有現役但有待啟用版本時，錯誤訊息改成真正原因：「這條線還沒有啟用的現役模型（另有待啟用 v3），請先在監控設定啟用」。

### 6.3 UI

- **第④關 `_build`**：
  - 移除「⛔ 這段基準資料波動太大…」和「最快解法：改回自動建議平穩候選段」。
  - 一律顯示「已存成待啟用版本」卡：驗收卡（§8.3）＋加強檢查一行摘要（可展開 §8.4）＋啟用區（§8.5）。
  - 被擋時，加強檢查說明**不顯示**「想開啟」那段（只留在可展開的說明裡），避免和擋下原因並排被誤讀成補救方式。
  - 新增 `wizard-pending` Store（`process_id`、`model_id`、`allowed`）；輸入 `activate-actor`（必填，預填上次輸入的值，存在 `dcc.Store(storage_type="local")`）、`activate-note`（選填）、按鈕 `btn-activate`。新 callback `_activate` → `demo.activate_model_for_process` → `registry-refresh`。
  - wizard 的 bundle Store 多帶 `model_id`。
- **第⑤關**：「待啟用版本已保存。啟用前，首頁顯示原本的現役版本；沒有現役時顯示『待啟用』。下一步可以回播歷史資料看它的表現；回播待啟用版本不會建立事件。每次建模都會留下一個版本，可在『版本與驗收紀錄』查看。」
- **結果頁 `_run`**（相容 M3，縮小判定）：新 helper `_pending_model(bundle)`：有 `process_id` 時讀 `AssetStore(_REGISTRY).list_models(pid, include_deleted=True)`，用 `model_id`（有的話）或模型檔名對到紀錄；**只有**對到且 `pending_activation is True` 才回傳該紀錄。沒有 `process_id`、找不到對應、registry 讀不到（交給既有的 storage 擋板）→ 回 None，維持現行行為。回傳非 None 時 `events_blocked=True`、status 在 msg 之後加說明（§8.5）。從歷史頁回播舊的已啟用版本，行為不變。
- **版本紀錄頁 `_history_body`**：
  - 版本表加「狀態」欄：現役（綁定工作區的線沿用既有規則寫「原登錄版本」，不得出現「← 現役」）／待啟用（可啟用｜未通過）／曾啟用／已刪除。
  - 待啟用列加「啟用為現役」按鈕（pattern id `{"type":"activate-model","mid":…}`），不能啟用時停用並列出原因與補救。
  - 「驗收快照」欄改用 `workbench.acceptance_brief(acc)`，新舊格式都能顯示。
- **監控設定清單 `settings_list`**：有待啟用版本時，「基準狀態」加一行「另有待啟用 v3（未通過：…）」。
- **首頁卡片與產線明細**（`demo_app` 製程卡、`fleet`）：placeholder 且有 `pending_version` 時，狀態文字「○ 待啟用（v3）」＋第一個原因，建議下一步「查看待啟用版本的驗收原因」（連到版本紀錄）；沒有時照舊「○ 待建模」。總覽計數文字改「N 待建模／待啟用」。
- **產線明細 `fleet._model_info_view`**（相容 M2）：`cur` 為 None 時**不退回** `models[-1]`，改顯示「現役：無（另有待啟用 v3）」；有現役時改用 `acceptance_brief`、加 `fwer_note`、「另有 N 個待啟用版本」、`policy.diff` 的提示。

---

## 7. P0-10：資料管理驗證

| 項目 | 改動點 | 行為 |
|---|---|---|
| 不得與候選訓練段重疊 | `replay_workspace.validate` | 在評分**之前**計算 `independence`（只讀訓練段與驗證段）。`time_overlap_rows > 0` → ValueError：「驗證範圍和候選的訓練資料在時間上重疊 N 列（訓練 a～b），不能拿訓練資料驗證自己。請把開始時間設在 c 之後。」相同數值改成看**連續**：`identical_training_run_max`＝驗證段中「連續、而且每列都與訓練資料某列數值完全相同」的最長長度；≥ W → ValueError：「這份資料有連續 N 列與候選訓練資料數值完全相同，可能是同一批資料重新匯入，不能當作獨立驗證。」總數 `identical_training_rows` 照舊計算，只標註不擋。理由：量化或卡值的感測器在長期資料中偶然出現零散相同列很常見，用總數會誤擋 |
| 最短長度依最少時段數 | `replay_workspace.validate` | `ready` 加條件：`common_valid_windows ≥ max(1, 目前 acceptance_min_windows)`。報告加 `checks`（`{code, ok, text}`）與 `min_windows`。 |
| 舊報告不能繞過新規則 | `replay_workspace.prepare_change`（啟用路徑；**不含**回退） | 只讀報告、不改封存。`independence.time_overlap_rows > 0` → 擋；有 `identical_training_run_max` 且 ≥ W → 擋；**沒有** `checks` 欄位（新規則前的報告）且 `independence.status == 'training_overlap'` → 擋「此報告建立於新規則前，與訓練資料重疊，請重新驗證」；`summary.common_valid_windows < max(1, 目前 acceptance_min_windows)` → 擋「目前設定要求至少 N 段，請重新驗證或調整設定」。錯誤訊息列出不通過的檢查；舊報告沒有 `checks` 時退回原本的文字。全部用 `.get` |
| 預設驗證範圍 | `frontend/replay_workspace.setup` | **依時間判斷**（不看是不是同一份快照）：來源有候選、而且所選機台資料的時間範圍和候選訓練段（t0～t1）有重疊 → 開始＝t1 之後 `(W+1)×取樣間隔` 的第一筆，結束＝最後一筆；t1 之後沒有資料 → 不帶預設，顯示「這份資料沒有訓練段之後的新資料」。沒有重疊（或只用原模型）→ 整份資料。說明見 §8.8 |
| 「要用哪個模型」預設 | `frontend/replay_workspace.display` | `rv-role` 預設：報告有 `candidate` 就選 `candidate`，否則 `reference` |
| 首頁資料時間不得無聲倒退 | `replay_workspace.prepare_change`、`commit_change` | plan 加 `time_regression`。`new_end`＝證據最後一窗的 `end_timestamp`；`old_end`＝目前 head 證據的最後一窗，沒有 head 時取原登錄快照的最後一窗 `evaluated_at`。兩者都有時區而且 `new_end < old_end` → `{current_end, new_end, seconds}`；其中一個沒有時區 → `{comparable: false}`，只顯示說明。`commit_change`：plan 有倒退時，`approval.get("ack_time_regression") is not True` → ValueError。回退同樣適用 |
| 「套用」不是現役 | `replay_workspace.asset`、`frontend/replay_workspace.prepare`、`layout` | `version_label` 改成「工作區 r{n} · 離線回播・效能未驗證」（保留「工作區 r1」開頭與既有用詞「離線回播」，`test_storage_safety` 斷言 `startswith`；storage 的兩個錯誤標籤同樣加後綴）。預覽與確認框加說明（§8.8）。首頁 `workbench.overview` 的「建議下一步」欄對綁定線加橘色 Small「離線回播・效能未驗證」 |

---

## 8. 畫面文字草稿（白話；醒目方式寫在括號）

### 8.1 判斷規則設定（監控設定頁，第二步的區塊內）

各項說明見 §2.1 的 help。區塊底部：

> 加強檢查的兩項設定只影響之後建立的模型；已建立的模型保留建立當時的值，畫面會標示。驗收最少時段數與誤報計法在每次「啟用」與資料管理驗證時，都用目前的值判斷。停機門檻立即影響線上，但不會重算已建模型的驗收數字。已保存的報告不會改變。

### 8.2 第②關：兩種自動建議

> **自動建議：穩定優先（預設）**：從資料最前面找第一段「沒有漸變、儀表正常」的平穩區間。段落較短，但通常最乾淨。
> **自動建議：長度優先**：從同一個起點開始，把後面相鄰、同產品、同樣平穩的區間接起來，盡量拉長。基準段較長，能涵蓋更多正常操作狀態，也較容易達到加強檢查需要的長度；但可能包含好幾種操作狀態，請對照操作紀錄確認整段都是正常生產。
> 兩者都只是統計建議，不等於品質放行；加強檢查開了也不代表一定能通過驗收。

選段讀數後面的被動提示（黃色小字；只在長度不足時出現）：

> 依目前長度（735 筆、每段 60 筆），若這條線的資料前後相依（連續製程常見），加強檢查不會開：建模用的正常基準段約需 2,876 筆以上。按「試算加強檢查會不會開」可確認這條線實際的判定。

試算結果（按鈕後）：

> 試算結果：加強檢查**會開**（這條線的資料前後不相依，每段約 0.32 秒，未超過上限 2 秒）。
> 試算結果：加強檢查**不會開**（資料前後相依，比較樣本只有 2 段，門檻 8 段）。

### 8.3 第④關：驗收卡（`_build_scorecard`，新格式）

標題列：「✅ 已存成待啟用版本：TEP 保時序 B 線（v3）」；右側徽章「可以啟用」（綠）或「不能啟用」（紅）。

**誤報：正常時會不會亂報**（小字：依目前設定，計法＝持續告警：同一產品連續 2 段（每段 60 筆）都超標才算，會變成待辦；換產品或停機 30 分鐘以上就重新計數）

| 驗收資料 | 時段數（可判定持續的） | 誤報（持續） | 誤報事件 | 95% 上限 | 結果 |
|---|---|---|---|---|---|
| 基準段外的已確認正常資料（第 0–510、1245–3000、3300–3600 列，含換線後乾淨回來的段） | 42（39） | 24 段（62%） | 5 次 | **75%** | ✗ 超標 |
| 基準段後半（只用同一段正常資料的後半檢查，可能偏樂觀；第 877–1245 列） | 6（5） | 0 段 | 0 次 | **45%** | ✓ 樣本少 |

（表中百分比依 eligible 示意，實作以測試重算。）

- 「95% 上限」表頭旁固定一行小字：「真實誤報率很可能不超過這個數字（95% 信心）」。
- 上限用 20px 粗體；上限 > 20% 時橘色。
- 「結果」欄：可判定時段 < 59 時，通過寫「✓ 樣本少」（中性灰），不寫單純的 ✓；0 時段寫「未量測」。
- 表下：「單次超標（供參考）：段外 31 段、段內 0 段」；段外列小字「段外資料隨所選基準段不同而不同，不同選段的數字不能直接比較」。
- 有排除或上限截斷時：「段外有 2 段無法評分，已排除」「段外共 180 段，只評了前 100 段（避免建模等太久）」。
- 所選段含已知偏移：「所選基準段含已知偏移 120 列（已從驗收排除，但訓練用到的前半仍包含它們）」。

醒目框（`pg-notice warning`；任一群組可判定時段 < 59 時顯示）：

> **樣本有限：** 基準段後半只測了 5 段可判定的時段。0 次誤報只表示真實誤報率「很可能不超過 45%」；要證明不超過 5%，需要 59 段都不誤報。這個上限假設每段互相獨立；連續製程前後相依時，實際不確定性更大。

沒有真值的資料（醒目框）：

> **這份資料沒有已確認正常的對照資料。** 誤報率只能用基準段後半檢查（同一段正常資料，可能偏樂觀）；上線後請用確認正常的時段再驗證。

設了最少時段而不足（紅色徽章「誤報未驗證」緊跟在「誤報」標題後）：

> 誤報未驗證：依目前設定，至少要 30 段可判定的時段；這次只有 5 段。依規定不能啟用為現役。

計法設成「單次」時：

> 目前驗收計法是「單次超標」（較嚴）。首頁燈號仍用持續告警。

**偵測力：抓不抓得到已知偏移**（小字：以單次超標計）

- 「✓ 已知偏移 5 段中有 5 段超標（100%）；持續告警 4 段，第 2 段起持續告警」
- 「✗ 已知偏移 5 段只有 0 段超標——這個模型可能抓不到真正的偏移」
- 「偵測力未驗證：這份資料沒有已知偏移的時段」（醒目框）

**加強檢查**：一行摘要＋可展開的 §8.4 說明。

技術細節（收合）：`verdict`、設定版本「判斷規則 v3（2026-10-06 王工程師修改）」、`warnings`。

### 8.4 加強檢查說明（`workbench.fwer_note`）

**【未開啟】自相關、長度不足**

> 這個模型的「加強檢查」沒有開，是系統依正常基準段長度自動判斷的，不是故障。
> 原因：這條線的資料前後相依（連續製程常見）。加強檢查要從訓練資料的最後三分之一，切出至少 {m_min} 段完整時段（每段 {W} 筆）當比較樣本。這次只切得出 {m} 段（訓練資料 {n_fit} 筆，其中最後 {n_cal} 筆可用）。樣本這麼少就開，正常生產時也會常亮燈：在模擬資料上，比較樣本只有 {m} 段的模型開啟後，正常時段的持續告警平均多出約 {lookup} 個百分點。
> 代價：每個儀表都還在規格內、但儀表之間的關係慢慢走樣的隱性偏移，這個模型可能較晚發現，甚至抓不到。
> 要開啟需要的長度：建模用的正常基準段約 {need_sel} 筆以上（其中前半 {need_fit} 筆用來訓練）。加強檢查開啟不代表能通過驗收。（被擋時這一段只放在展開內容）
> 驗收報告和上線監控用的是同一個設定（都沒開），兩邊的告警數字口徑一致。

`{lookup}` 依 m 查表（D1 表，tep_tp 保時序、持續口徑），查不到時寫「約 4–16」：

| m | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| 文字 | 「幾乎沒有差別，因為不開時本身就已經大量亮燈（約 95%）」 | 約 6 | 約 16 | 約 4–16 | 約 16 | 約 14 | 約 8 | 約 4 |

**【已開啟】自相關、長度足夠**

> 這個模型的「加強檢查」已開啟：除了一般檢查，還會比對儀表之間的關係有沒有慢慢走樣，用來抓「每個儀表都在規格內」的隱性偏移。
> 依據：正常基準段夠長，訓練資料最後三分之一切得出 {m} 段完整時段，達到 {m_min} 段的門檻。
> 這個模型自己的驗收：段外 {o_alarms}/{o_denom} 段誤報（上限 {o_up}）。（模擬資料上，達門檻的模型開啟後正常時段持續告警平均只多約 2 個百分點。）
> 每段加強檢查約需 {t} 秒；出現告警的時段約 2 倍。驗收報告和上線監控用的是同一個設定（都已開）。

**【已開啟】iid**

> 依據：這條線的資料前後不相依，加強檢查的統計比較不受基準段長度影響。建模時用正常時段試算每段約 {t} 秒，未超過上限 {cap} 秒；出現告警的時段約 2 倍。
> 這個模型自己的驗收：段外 {o_alarms}/{o_denom} 段誤報（上限 {o_up}）。（在 TEP 模擬資料上，開啟後換線乾淨回來的時段持續告警平均約多 4 個百分點。）

**【未開啟】iid、太慢**

> 原因：建模時試算每段加強檢查要 {t} 秒，超過設定上限 {cap} 秒。這是為了避免回播、首頁刷新與排程卡住。基準段長度本身不是問題；計算量主要隨訓練筆數增加。代價同上。
> 上限 {cap} 秒低於預設 2 秒時，再加一行（橘色）：「加強檢查是因為『判斷規則設定』的計算上限被調低而關閉（{by} 於 {at} 修改）。」

**【未開啟】無法切出比較樣本**

> 原因：訓練資料太短，切不出獨立的比較樣本；開啟後誤報無法控制。

**每則都附的註腳（小字）**：

> 門檻（{m_min} 段）與上限（{cap} 秒）是暫定值。門檻是用模擬資料（TEP 保時序、每段 60 筆）在「持續告警」口徑下實測的；其他窗長、真實產線尚未驗證，上線後請持續觀察誤報。計算秒數會因電腦與負載不同而不同。可在「監控設定 → 判斷規則設定」調整。

**計法為「單次」時加一行**：

> 目前驗收計法是「單次超標」，但加強檢查門檻是用持續告警標定的；在模擬資料上，達門檻的模型單次誤報約多 6 個百分點。

**舊模型（沒有 `fwer_rule`）**：

> 這個模型建於加強檢查規則上線前，加強檢查{已開／未開}是當時的固定設定，沒有依長度判斷的紀錄。

**M2 比較、驗證報告（兩版設定不同；醒目黃框，放在報告最上方）**：

> **兩版加強檢查設定不同**：原模型「未開」、候選「已開」（候選依自己的訓練段長度判斷）。兩邊的觸發數不同，可能是加強檢查造成的，不一定代表基準改變；請分開解讀。

### 8.5 啟用區（第④關與版本紀錄頁）

可以啟用：

> 這個待啟用版本符合啟用條件（依目前設定：最少 0 段、持續告警）。啟用後，首頁、產線明細與異常證據改用 v3；目前的 v2 保留為歷史版本。
> 【啟用人姓名／工號（必填，預填上次）】【理由（選填）】［啟用為現役］

不能啟用（按鈕灰色 disabled，原因紅色條列，每條後面接對應的補救，見 §3.4 表）：

> **不能啟用為現役（依目前設定判斷），原因：**
> • 基準段外只有 5 段可驗收，其中 1 段持續告警；樣本少，真實誤報率可能在 1%～75% 之間。→ 段外時段數由資料決定，換選段不一定會增加；這是這份資料本身的限制。
> 這個版本已保存，可在「版本與驗收紀錄」查看。

全部原因都是資料限制時，最後加：「這是驗收規則對這份資料的誠實結果，不是操作錯誤；換選段不一定能通過。」
**不再**出現「波動太大」，也**不再**出現任何「改用自動建議／長度優先」的補救。

較舊的待啟用版本（已有較新的現役）：按鈕停用，寫「較新的 v3 已是現役，這個版本不能再啟用」。

結果頁回播待啟用版本時（status 中、msg 之後）：

> 這是尚未啟用的版本 v3：只回播歷史資料，不建立事件。

### 8.6 設定差異提示（版本紀錄、產線明細、精靈重開）

依 §2.3 的 scope：

> 此模型建立時的加強檢查門檻是 8 段（目前 7 段）。舊模型不會自動改變；要套用新設定，請重新建模。
> 驗收時停機門檻是 30 分鐘，線上目前用 45 分鐘；驗收的持續告警數可能和線上不同。要一致，請重新建模。

### 8.7 舊版驗收快照的顯示（`workbench.acceptance_brief`）

> 舊版驗收（只看基準段後半，單次超標）：誤報 0.0、抓到已知偏移 100%。此版本建立時沒有量基準段外的正常資料，也沒有統計上限。

### 8.8 資料管理

驗證範圍欄位下方：

> 預設驗證**訓練段之後的全部新資料**（從 2026-09-10 10:05 到最後一筆）。訓練段之前的 1,200 筆不在預設範圍內，如需要請另外驗證。不能拿候選的訓練資料驗證自己。
（沒有重疊時）> 預設驗證整份新資料。

重疊被擋：見 §7 的錯誤訊息。

時間倒退預覽（紅框）：

> **首頁資料時間會倒退**：目前首頁根據的是 2026-09-10 15:39（台灣時間）的資料，這次套用的資料只到 2026-09-10 09:59。套用後，首頁會改看較早的時段，較晚時段已出現的告警不會再顯示。確定要這樣做，請勾選下面的確認。
> ☐ 我了解首頁資料時間會倒退到較早的時段

時區不可比較：

> 原版本的資料時間沒有時區，無法判斷這次套用會不會讓首頁資料時間倒退，請自行核對。

套用預覽（藍框）：

> 套用後，首頁會標示「離線回播・效能未驗證」。這不是監控設定裡的「現役模型」，也沒有通過上線驗收（誤報率與偵測力都未知）。

確認勾選框：

> 已核對預覽：這是離線回播，效能未驗證，不是現役模型。

首頁綁定線（「建議下一步」欄，橘色 Small）：「離線回播・效能未驗證」。

---

## 9. 測試清單

### 9.1 新增（先紅後綠；每條寫 WHY）

**3a 驗收與設定**

| # | 測試（建議檔案） | 內容 | WHY（這條不成立時會漏掉哪個真實失敗） |
|---|---|---|---|
| T5-1 | `test_acceptance.py::test_upper_lower95_match_closed_form_and_clopper_pearson` | U(0,1)=0.95、U(0,6)=1−0.05^(1/6)、U(0,59)<0.05<U(0,58)、U(24,42)=0.7017；L(1,4)=0.0127、L(24,42)=0.4333；n=0→None；k=n→1.0 | 小樣本唯一誠實的說法是上限；公式錯了會無聲地過度安心（R2.3.1「0/6 過關」） |
| T5-2 | `test_acceptance_outside.py::test_outside_baseline_normal_exposes_auto_segment_false_alarms` | tep_tp auto 新路徑：段外 persistent 24、events 5、blocker `fpr_high_outside`；舊路徑**明確傳 `compute_fwer=False`** 仍 0.0／PASS | FX1／FX2：只看選段後半就過關，真值正常期卻大量告警 |
| T5-3 | `…::test_no_ground_truth_falls_back_to_inside_and_says_so` | `from_frame`（`drift_mask=None`）：`outside.source=="unavailable"`、`primary_group=="inside"`；驗收卡含「只用同一段正常資料的後半檢查」 | 自家資料沒有真值時，若默默只量段內，就回到舊的偏樂觀口徑 |
| T5-4 | `…::test_both_counts_stored_and_basis_switch_needs_no_rescore` | tep [0,600]：段外 single、persistent、scored、eligible 都在 dict；`activation_blockers(acc, {alarm_count:1})` 與 `{alarm_count:2}` 用不同分子分母 | 計法可在啟用當下切換；只存一種會逼得重算或混用口徑 |
| T5-5 | `…::test_min_windows_from_current_settings_marks_unverified` | 建模時 min=0；以 `criteria={min_windows:30}` 判斷 → `fpr_unverified`、文字含「依目前設定」；min=0 → 無此 blocker，上限照列 | 裁決：設了下限之後，未達者不能設為現役 |
| T5-6 | `test_acceptance_outside.py::test_acceptance_persisted_count_matches_timeline_across_product_change_and_stop`（第二步 §7 契約） | from_frame：A 120 → B 60 → A 120（中間停機 2 小時，落在格線上），w=20：驗收段外持續窗數＝`score_timeline` 的持續窗數；突變一：不傳 segments → 不等；突變二：segments 不帶 applicable → 不等 | 驗收和上線必須同一套計數規則與適用範圍 |
| T5-7a | `test_assets_demo.py::test_no_measurable_window_names_the_real_reason` | 沒有真值的短基準（後半 < 1 段）：blocker `fpr_unmeasured`，文字含「不足一段」；`_build` 不含「波動太大」「自動建議平穩候選段」 | t8：0 窗時用錯的理由擋下，還引導改走 auto |
| T5-7b | `…::test_inside_unmeasured_but_outside_measured_is_one_truth` | synthetic [0,110]：段內 0、段外 8 段 0 次 → 無 `fpr_*` blocker；`acc["fpr_ok"] is True` 且與 blockers 一致；畫面含「基準段後半未量測」 | 統計紅隊 M1：兩套判準互相矛盾，閘門與驗收卡會給相反結論 |
| T5-8 | `test_workbench_ui.py::test_legacy_records_render_everywhere` | 舊 acc（無 schema）、schema_version 1 的舊驗證報告、沒有 `fwer_rule`／`policy` 的舊 M2 候選、沒有 `pending_activation` 的舊 registry：`acceptance_brief`、`_history_body`、`fleet._model_info_view`、資料管理報告畫面都不拋 KeyError，顯示「舊版驗收」 | 舊資料仍在用，畫面不能因新欄位整頁失效 |
| T5-9 | `test_policy.py::test_step3_settings_defaults_ranges_scope` | 四鍵預設 8／2.0／0／2；`acceptance_alarm_count=3` 與 1.5 被拒且檔案不變；`scope` 正確；修改有稽核 | 這四個值直接改變判定；存成無意義的值會無聲改規則 |
| T5-10 | `test_workbench_ui.py::test_scorecard_shows_bounds_basis_and_small_sample` | 驗收卡含「95% 上限」與固定小字「很可能不超過」、「✓ 樣本少」、「持續告警」、「59 段」；偵測力行含「以單次超標計」；不足時含「誤報未驗證」 | 裁決：上限要醒目、口徑要說明 |
| T5-11 | `test_acceptance.py::test_persistent_denominator_excludes_structurally_impossible_windows` | 一個連續區段 2 時段 0 次、k=2 → eligible 1、上限 0.95；跨段（not_applicable 隔開）時各段第 1 段不計；k=1 時 eligible=scored | 統計紅隊 M2：醒目的上限算錯就是醒目地低估 |
| T5-12 | `…::test_false_alarm_events_count_persistent_runs` | 手造序列 raw=[1,1,1,0,1,1,0]，k=2 → persistent 3、events 2 | 主管關心的是會變成幾筆待辦，不是窗數 |
| T5-13 | `…::test_selection_with_known_drift_is_excluded_and_disclosed` | 手選段含已知偏移列：段內排除它們、`selection_contamination.drift_rows>0`；偏移群組不含選段列 | 統計 should：選段被污染會灌高段內誤報、在訓練列上量偵測力 |
| T5-14 | `…::test_outside_unavailable_windows_excluded_not_raised` | monkeypatch 讓段外一段分數非有限：驗收照常完成、`unavailable==1`、不進分母、warnings 有說明；段內同樣情況仍拋錯 | 段外是長歷史，一段壞資料不能讓整個驗收失敗，也不能被當成沒告警 |
| T5-15 | `…::test_outside_cap_keeps_whole_runs` | 段外 > 100 段：只評完整區段到 ≤ 100 段、`capped True`、畫面有揭露 | 通用 API 對長歷史的成本上界（Rule 6） |
| T5-16 | `…::test_holdout_golden_fpr_keeps_legacy_meaning_and_json_safe` | `holdout_golden_fpr`＝段內 single/scored；0 時段為 None，`json.dumps(..., allow_nan=False)` 不拋 | 同一個鍵兩種口徑會被沒經過新畫面的讀取端無聲混用 |
| T5-17 | `test_assets_demo.py::test_save_gate_unchanged_until_3c`（3c 改期望） | 3a／3b：tep_tp auto 仍存檔並成為現役（舊鍵判斷），但 `acc` 已含 `fpr_high_outside` | 每批綠燈 commit 都不能讓示範流程倒退 |

**3b 加強檢查規則與長度優先**

| # | 測試 | 內容 | WHY |
|---|---|---|---|
| T7-1 | `test_fwer_rule.py::test_block_threshold_boundary_matches_calibration_split` | tep_tp fit 1438 列 → m=8 開；1437 → m=7 關；`m == len(cal)//W ==` D1 公式 | 規則的 m 與 health.py 實際切的校準段必須同一真相 |
| T7-2 | `…::test_iid_time_cap_decides_and_is_recorded` | synthetic：`max_seconds=1e-6` → 關、`iid_slow`、有 `seconds_samples` 與 `machine`；`max_seconds=60` → 開 | 裁決 iid 依時間決定；沒有紀錄就無法追溯 |
| T7-3 | `…::test_no_split_turns_off` | 極短 golden → `_fwer_split_ False` → 關 | in-sample 校準下 FWER 不保證誤報 |
| T7-4 | `…::test_bundle_is_single_source_and_caches_match` | `build_model_for_process(tep)`：`bundle.compute_fwer == bundle.fwer_rule.enabled == registry acc.fwer_rule.enabled`；`policy_snapshot` 等於 registry 快取；驗收段的 `poll_once` 不傳 compute_fwer 時結果與驗收相同 | 四處存放必須同值，否則驗收與上線再度脫鉤 |
| T7-5 | `…::test_settings_diff_by_scope` | 建模後把門檻改成 7、停機門檻改成 45、最少時段改成 30：模型 `threshold_m==8`；產線明細含「建立時的加強檢查門檻是 8 段」與「線上目前用 45 分鐘」；**不含**最少時段的「舊設定」字樣（它是啟用當下判斷） | 停機門檻是即時設定，寫成「舊設定」是不實的一致性宣稱 |
| T7-6 | `test_candidate_workspace.py::test_candidate_fwer_uses_its_own_training_length` | 原模型 `compute_fwer=False`；候選 block 路徑且 m≥8 → 候選開、`calibration.fwer_rule.m>=8`；plan settings 仍記原模型 False | 裁決 M2 依候選自己的長度；沿用原模型會讓長段候選漏抓 |
| T7-7 | `…::test_compare_and_validate_accept_different_fwer_and_flag_it` | compute_fwer 不同：不拋錯、`settings_diff`、畫面含「兩版加強檢查設定不同」；window 不同仍拋錯 | 不能因設定不同拒絕比較；窗無法配對時合併結果是錯的 |
| T7-8 | `test_assets_demo.py::test_auto_long_extends_earliest_clean_run_within_product` | tep_tp：`auto`→[510,1245)；`auto_long`→[0,3000)；不跨產品；synthetic 兩者都 [0,300) | 長度優先不能跨產品，也不能改變既有預設 |
| T7-9 | `test_fwer_rule.py::test_page_text_lookup_and_no_misleading_remedy` | m=2 文字含「約 16」、不含「8–16」；m=3 含「約 4–16」；每則含「持續告警」「暫定」；**不含**「長度優先」；被擋時 `_build` 輸出不含「想開啟」段 | D1 驗證者指出數字不符；流程紅隊 M3：不再引導改自動選段 |
| T7-10 | `test_workbench_ui.py::test_golden_readout_warns_when_too_short_for_fwer` | tep_tp auto（735 筆）讀數含「不會開」與「2,876」、不含「長度優先」；auto_long（3000 筆）不含「不會開」 | 裁決：所選段太短時提示 |
| T7-11 | `test_fwer_rule.py::test_long_baseline_rule_recovers_covert_drift`（DoD#2 守門） | tep_tp 整段 fit [0,3000)（m=16）：規則開，偏移持續告警 ≥ 1；強制關時為 0 | 長基準下只有加強檢查抓得到隱性偏移；規則判錯會無聲失去 DoD#2 |
| T7-12 | `…::test_decide_forwards_split_warnings` | 觸發「FWER split 停用」：`rule.warnings` 有，M2 `calibration.warnings` 也有 | `catch_warnings` 會吞掉揭露 |
| T7-13 | `…::test_decide_off_does_not_store_calibration` | 判定關：回傳的 hi 沒有 `_fwer_cal_` 等校準屬性、存檔大小與舊行為相同；判定開：有 | 判定關時模型檔無故變大 1.8 倍（備份與封存跟著變大） |
| T7-14 | `test_acceptance_outside.py::test_policy_path_rejects_explicit_compute_fwer_and_uses_effective_window` | `policy=…` 又傳 `compute_fwer=True` → ValueError；`window=None` 時 decide 收到 cfg.drift_window | 兩個值並存就是兩個真相 |
| T7-15 | `test_workbench_ui.py::test_fwer_preview_matches_build_decision` | 同一選段：`fwer_preview` 的 `enabled`／`reason_code` 與建模後 `bundle.fwer_rule` 相同 | 預覽和實際判定不同，提示就是誤導 |

**3d 資料管理**

| # | 測試 | 內容 | WHY |
|---|---|---|---|
| T10-1 | `test_replay_workspace.py::test_validation_overlapping_training_is_blocked` | 訓練段範圍 → ValueError「重疊」；另一份資料連續 ≥ W 列相同 → ValueError「同一批」；**零散**相同列總數 ≥ W 但最長連續 < W → 不擋、標註 | FX3：拿訓練段驗證照樣能啟用；量化感測器的零散相同列不該誤擋 |
| T10-2 | `…::test_validation_requires_current_min_windows` | policy min=10、驗證 5 窗 → `technical_ready False`、checks 含「至少 10 段」、`prepare_change` 錯誤訊息列出 | FX3_verify：1 窗的驗證就能啟用 |
| T10-3 | `test_replay_workspace_ui.py::test_default_range_starts_after_training_by_time` | 同快照候選 → 從訓練結束後開始；**另一份快照、時間涵蓋訓練段** → 同樣從訓練結束後開始，說明含「訓練段之前的 N 筆」；另一份快照、全在訓練段之後 → 整份 | 流程紅隊 M5：預設值不能踩到自己的關卡；G1-xlsx-ui：預設範圍沒納入偏移段 |
| T10-4 | `…::test_role_defaults_to_validated_candidate` | 有候選的報告 → `rv-role` 預設 `candidate` | 預設勾舊模型容易套錯 |
| T10-5 | `test_replay_workspace.py::test_time_regression_needs_explicit_ack` | r2 末窗較晚、r3 較早：plan 有 `time_regression`；未勾確認時拋錯、head 不變；勾了才成功 | 首頁資料時間倒退，會把後面的偏移蓋掉 |
| T10-6 | `test_storage_safety.py`（延伸）或 `test_workbench_ui.py::test_binding_is_labelled_unverified_offline` | `version_label` 以「工作區 r1」開頭且含「離線回播・效能未驗證」；首頁列含同字串 | 套用不是現役，不能讓主管以為驗證過 |
| T10-7 | `test_replay_workspace.py::test_prepare_change_rechecks_old_reports` | 3d 前格式、`training_overlap` 的報告 → `prepare_change` 擋「請重新驗證」；`common_valid_windows` 低於目前設定 → 擋；回退不受影響；封存檔位元組不變 | 相容 M4：舊報告會繞過新關卡 |

**3c 建模／啟用分開（等使用者裁決 Q1 後實作）**

| # | 測試 | 內容 | WHY |
|---|---|---|---|
| T6-1 | `test_assets.py::test_pending_build_does_not_change_current` | `record_build(activate=False)`：current 不變、`pending_activation True`、稽核 `build_pending` | D2：建模不能隱含啟用 |
| T6-2 | `test_assets.py::test_recompute_never_selects_pending` | v1 現役、v2 待啟用；刪 v1 → current None；restore_process 也不選 v2 | 新不變式 |
| T6-3 | `test_assets.py::test_legacy_registry_without_pending_field` | 舊 JSON 讀進來現役不變；`activate_model` 對它拋「只有待啟用的版本可以啟用」 | 舊資料照舊運作 |
| T6-4 | `test_assets.py::test_activate_is_gated_in_registry_layer` | 有 blocker → `ActivationBlocked`、檔案位元組不變；無 → current 改變、稽核含 actor、理由與 criteria；`by` 空白 → 拒絕 | 關卡放在 UI 會被繞過 |
| T6-5 | `test_assets_demo.py::test_build_never_activates_and_reports_blockers` | tep_tp auto：saved、pending、新製程 current None、`activation.allowed False` 含 `fpr_high_outside`；synthetic (0,300)：allowed，啟用後 current 為該版本 | D2 主線 |
| T6-6 | `test_workbench_ui.py::test_blocked_message_is_the_real_reason_with_feasible_remedy` | `_build` 對 tep_tp auto：含「基準段外」「誤報事件」與對應補救；不含「波動太大」「自動建議平穩候選段」「長度優先」；按鈕 disabled | R2.4.2；流程 M1／M3 |
| T6-7 | `test_monitoring_safety.py::test_pending_replay_opens_no_incidents` | `_run` 用待啟用版本 bundle：事件檔位元組不變，status 含「尚未啟用的版本」 | 預覽不能產生正式待辦 |
| T6-7b | `…::test_unknown_or_activated_bundle_keeps_existing_event_behavior` | 沒有 process_id 或 registry 找不到紀錄：行為與現在相同（既有 `test_ui_rereading_alarm_retains_summary_without_reopening` 保持綠） | 相容 M3：擋事件的判定不能擴大 |
| T6-8 | `test_data_workspace.py::test_pending_version_cannot_be_reference_model` | `evaluate` 拒絕待啟用；下拉停用；`_capture_legacy` 訊息含「請先在監控設定啟用」 | 否則可經資料管理繞過 D2；錯誤訊息要說真正原因 |
| T6-9 | `test_assets.py::test_current_is_highest_activated_and_never_silently_changes` | 啟用 v3 後啟用 v2 → 拒絕；啟用 v3、刪 v1 → current 仍 v3 | 相容 M1：現役只因明確動作改變 |
| T6-10 | `test_fleet.py::test_model_info_never_shows_pending_as_current` | 只有待啟用：不含「現役 v」，含「現役：無（另有待啟用 v1）」 | 相容 M2 |
| T6-11 | `test_assets_demo.py::test_home_shows_pending_not_unbuilt_after_blocked_build` | 建模被擋後：首頁卡含「待啟用」與第一個原因、不含「待建模」；綠紅分母不變 | 流程 M4：使用者以為建模失敗而一再重建 |
| T6-12 | `test_assets_demo.py::test_activation_refused_on_workspace_bound_line` | 綁定工作區的線：`activate_model_for_process` 拒絕，訊息指向資料管理 | 現役改變不會反映到綁定線的首頁，會讓人誤以為生效 |
| T6-13 | `test_assets_demo.py::test_demo_datasets_follow_user_ruling`（依 Q1 裁決寫） | 對 `demo.available_datasets()` 每個資料集用預設選段建模，`activation.allowed` 符合裁決（建議 (c)：tep 可、tep_tp 穩定優先不可；若不可，畫面要明講是資料限制） | 相容 M6：各批綠燈掩蓋了整條示範流程的倒退 |
| T6-14 | `test_assets_demo.py::test_activation_uses_current_settings` | 建模時 min=0，之後改 30 → 啟用被擋 `fpr_unverified`、文字含「依目前設定」；改回 0 → 可啟用 | 流程 M2：設定頁寫 30，關卡不能用 0 |

所有涉及 `demo_app`／工作區的測試沿用 conftest 的暫存 `HEALTH_INDEX_DATA_DIR`／`MODELS_DIR`。T5-2、T6-5、T7-1、T7-11 用 tep_tp，每條約 5–15 秒。

### 9.2 期望值會改的既有測試

| 測試 | 現在的斷言 | 為什麼舊斷言在新規則下是錯的 | 改成 | 批次 |
|---|---|---|---|---|
| `test_policy.py::test_registry_is_extensible_for_step3_settings` | `set(policy.SETTINGS) == {"stop_gap_minutes"}` | 第三步依裁決加 4 項 | 5 項的集合 | 3a |
| `test_assets_demo.py::test_save_gate_unchanged_until_3c`（本步驟 3a 新增） | 存檔並成為現役 | 3c 起建模不再啟用 | 存成待啟用 | 3c |
| `test_assets_demo.py::test_subset_low_recall_warns_not_blocks` | saved、recall_ok False（「允許上線＋警告」） | D2：抓不到已知偏移不能設為現役 | saved、pending、`activation.allowed False`、含 `drift_low`；docstring WHY 改寫為 D2 | 3c |
| `test_assets_demo.py::test_create_build_overview_healthy` | 建模後首頁 healthy/alarm、version 1 | 建模不再啟用 | 建模後是 placeholder＋`pending_version`；`activate_model_for_process` 之後才 healthy/alarm | 3c |
| `test_assets_demo.py::test_swap_model_bumps_version_and_current` | 第二次建模後 current 指 v2 | 同上 | 建 v2 後 current 仍 v1；啟用 v2 後指 v2 | 3c |
| `test_assets_demo.py::test_model_history_merges_versions_acceptance_incidents` | 稽核含 `build_model` | 新動作名稱 | 含 `build_pending`（啟用後再含 `activate_model`） | 3c |
| `test_fleet.py::_built_line`（共用 helper） | 建模即現役 | 同上 | helper 內建模後呼叫 `activate_model_for_process` | 3c |
| `test_fleet.py::test_line_detail_uses_model_window_and_matches_home`（第二步新增） | 建模後直接用 `asset['bundle_path']` 與 realtime | 建模後沒有現役，asset 沒有 bundle | 建模後先啟用（synthetic 可啟用）再斷言 | 3c |
| `test_replay_workspace.py::test_renamed_copy_of_training_is_not_independent` | 拿訓練段驗證得到 `training_overlap` 報告 | P0-10：重疊就擋 | `pytest.raises(ValueError, match="重疊")` | 3d |
| `test_replay_workspace.py::test_another_snapshot_and_renamed_training_values_keep_honest_provenance` | 另一份資料 120 列相同 → 報告 `identical_training_rows==120` | 120 列連續相同 ≥ W=20 → 擋 | `pytest.raises(ValueError, match="同一批")`；另加零散相同列不擋的情況 | 3d |

**3c 開工前必做**：`grep -n "build_model_for_process\|_run(\|record_build\|current_model(" tests/ tools/ frontend/` 重列所有呼叫點，逐條寫明舊斷言為何是錯誤行為後才改；不能只靠本表。

**可能改變、需實跑確認（NOT VERIFIED）**：
- `test_candidate_workspace.py`、`test_replay_workspace.py` 其餘測試：fixture 候選（iid、120 列）在 3b 後依 D1 開加強檢查；相容紅隊實測 5 窗 p 值都有限、不會出現 `fwer_unavailable`，所以 `common_valid_windows==5` 這類斷言推論成立；原始告警數可能改變，沒有斷言鎖住。
- `test_model_consistency.py::test_registry_saves_the_same_model_that_was_accepted`（`calls == [150]`）：`decide` 只呼叫 `_fit_fwer_calibration`（在複本上），不呼叫 `HealthIndex.fit`，相容紅隊確認不受影響。
- `test_storage_safety.py` 以 `_build` 走 UI 的測試：被 mock 的 `build_model_for_process` 回 `{}`；新 `_build` 一律用 `.get`。
- 3b 後 synthetic 的精靈模型依 D1 開 FWER，全套測試會變慢多少沒有量。

**確定不改**：`test_acceptance.py` 全部（舊路徑）、`test_demo.py::test_acceptance_reflects_user_golden`、`test_acceptance_summary_wired`、`test_assets.py` 既有 12 條（`record_build` 預設 `activate=True`）、`test_benchmark.py`、`test_monitoring_safety.py::test_ui_rereading_alarm_retains_summary_without_reopening`。

---

## 10. 實作批次（每批可獨立綠燈 commit；順序 3a → 3b → 3d → 3c）

| 批 | 內容 | 不含 | 綠燈判準 |
|---|---|---|---|
| **3a 驗收口徑與設定** | `policy.py` 加四鍵與 `scope`（`fwer_*` 先只存不用）；`activation.py`；`acceptance` 新路徑（同一分段 helper、段外群組、eligible 分母、事件數、上下限、未量測、排除與上界）；`_acceptance_dict` schema 2；`build_model_for_process(policy=)`；`_build_scorecard` 新卡；**存檔關卡維持舊鍵**，只把擋下訊息改成真正原因 | D1、registry 拆分 | T5-1～T5-17 綠；§9.2 第 1 列；pytest 全綠；mypy 不新增錯誤 |
| **3b 加強檢查規則與長度優先** | `fwer_rule.py`（複本校準、警告轉交、機器資訊）；bundle 兩個新欄位；驗收接 D1；M2 `build_candidate` 改用候選自己的長度；compare／validate 放行並標示；`fwer_note` 五處；`auto_long`；第②關提示與試算按鈕；`policy.diff` 依 scope | registry 拆分 | T7-1～T7-15 綠；benchmark 測試不變；精靈在 tep／tep_tp 預設選段仍可建出現役（舊關卡） |
| **3d 資料管理驗證** | 重疊（時間、連續相同）、最少時段（目前設定）、`prepare_change` 重查、依時間的預設範圍、role 預設、時間倒退確認、「離線回播・效能未驗證」 | — | T10-1～T10-7 綠；§9.2 的 3d 列 |
| **3c 建模／啟用分開** | **前置條件：使用者已裁決 §12 Q1（以及 Q2、Q3）**。`AssetStore` 的 `pending_activation`、`activate_model`（版本檢查、criteria）、`_recompute_current`；`build_model_for_process` 不再擋存檔；`activate_model_for_process`；精靈第④⑤關、版本紀錄啟用、設定清單、首頁「待啟用」、產線明細不退回、`_run` 縮小判定、資料管理排除待啟用與錯誤訊息；`FPR_GATE_RULE` 依裁決 | — | T6-1～T6-14 綠；§9.2 的 3c 列；**手動走一次**示範流程（建模 → 看原因 → 能啟用的就啟用 → 首頁），結果寫進 devlog |

- 3b 與 3d 都改 `replay_workspace.validate` 與 `tests/test_replay_workspace.py`，所以依序做，不平行。
- 3a、3b 不改存檔關卡：每批結束時，精靈在內建資料上都還能建出現役模型（行為與今天相同），只是驗收卡已顯示新口徑；這段期間「驗收卡寫不能啟用、但模型已是現役」的落差，在 3a commit 訊息與 devlog 寫明，3c 消除。
- 文件（與程式同批 commit）：`docs/design/data_model_lifecycle.md` §7.2／§10.2 補「D1 規則；M2 候選依自己的長度，與 §10.2 原文衝突，依使用者裁決擇此」；§11 補「建模存待啟用、啟用另一步」；`docs/design/model_registry_design.md` 補兩條新不變式；`docs/guides/deploy_guide.md` 補設定說明與「不要用 2026-10 之前的程式開新資料」；devlog backlog 登記移除 `acceptance_summary`、「真實產線的已知事件標記」（P1）、「刪除待啟用版本」（P1）。

---

## 11. 風險、運算成本、不做的事

### 11.1 風險

1. **小樣本的二元關卡**（§0.3）：段外只有 5 段時，沒有規則能可靠分辨好壞模型。用哪條規則交使用者（Q1）；兩種規則都醒目顯示上限，並保留最少時段數設定。
2. **示範資料能否走完建模→啟用取決於 Q1**：(a) 下 tep、tep_tp 都不能；(c) 下 tep 推論可以（NOT VERIFIED 於新分母，由 T6-13 鎖定）；tep_tp 穩定優先在任何規則下都不能（段外 24 段持續告警）。
3. **iid 計算時間不完全可重現**：接近上限時，重建可能翻轉。判定凍結在 bundle，驗收和上線不會分歧；秒數與機器資訊一併保存。建模機器快、部署機器慢時，上線會比上限慢。告警時段總時間約 2 倍（統計紅隊實測：n_fit 600 時正常段 1.17 秒、告警段 2.1–2.4 秒，主因是既有的 MMD 檢查）。
4. **D1 門檻的外部效度**：證據全部來自 tep_tp 一條非平穩序列、W=60；其他窗長、真實產線 NOT VERIFIED。畫面標「暫定」。
5. **M2 候選依自己的長度決定 FWER，與 codex §10.2 衝突**（Rule 7）：依使用者裁決擇前者，§10.2 原文標記待清理；比較報告醒目標示兩版設定不同。
6. **registry 降版風險**：舊版程式讀新 registry 時，`read_model_catalog` 會把待啟用版本列為可用原模型、`record_build` 直接改現役、`_recompute_current` 可能把待啟用版本推上現役。舊程式不檢查版本號，提高 `_SCHEMA_VERSION` 擋不住；新程式的工具輸出提示也到不了舊程式。只能在部署指南寫明。
7. **真實產線永遠是「效能未驗證」**（§0.5）：沒有已知偏移資料就沒有路徑變成已驗證。交使用者（Q2）；已知事件標記列 P1。
8. **長度優先可能涵蓋多種操作狀態**：畫面提醒對照操作紀錄；只往後延伸，不跳到較晚的區段。
9. **計算上限可以把加強檢查關掉**：把每段計算上限調到低於實測秒數（例如 tep 0.32 秒），加強檢查就會關，誤報可能變少而通過關卡。設定修改有稽核，畫面在加強檢查說明與啟用區標示「因計算上限被調低而關閉」。要不要擋，交使用者（Q3）。
10. **待啟用版本會累積**：每次建模用掉一個版本號，版本紀錄可能從 v1 跳到 v7。第⑤關已說明；刪除待啟用版本的按鈕列 P1（目前畫面沒有任何刪除單一版本的入口可沿用）。
11. **3a～3c 之間的落差**：驗收卡顯示「不能啟用」，但舊關卡已讓模型成為現役（§10）。

### 11.2 運算成本（Rule 6）

實測於 a183377 複本，`OMP_NUM_THREADS=1`，單機無其他負載；原設計 `cost.py`、`cost_steel.py`，以及統計紅隊 `timing.py`、相容紅隊 `size.py`。

| 項目 | 數字 | 說明 |
|---|---|---|
| 驗收要評的時段數 | tep_tp auto：6+42+5=53；tep [0,600]：5+5+5=15；tep_tp [0,3000]：25+5+5=35 | 段外上界 100 段 |
| 每段成本 | 關 FWER：tep 0.04 秒、tep_tp 0.09 秒；開 FWER：tep 0.29–0.34 秒（iid，n_fit 300）、tep_tp 0.13 秒（block，n_fit 1500）、steel_covert 0.14 秒 | 告警時段約 2 倍 |
| 舊精靈建模總時間（推估） | 約 5 秒（tep_tp auto、tep [0,600]、tep_tp 長度優先） | 推估，沒有端到端量測 |
| D1 額外成本 | 複本 deepcopy＋校準 0.02–0.9 秒，加上 iid 最多試算 3 段 | ccpp_covert（iid，n_fit 1913）每段 6.3 秒，第一次 > 4 秒就停 |
| 第②關試算按鈕 | 約 fit 0.4 秒＋D1 額外成本 | 只在按下時跑 |
| 模型檔大小 | 判定開時約 1.8 倍（synthetic 30→50 KB、tep 124→212 KB、tep_tp 1500 列 537→986 KB）；判定關時不變（複本做法） | 載入時間沒有明顯變化 |
| 線上影響 | tep 依規則從關變開，首頁、時間線每段 0.04 → 0.3 秒；tep 時間線 30 段約 9 秒（原約 1.3 秒） | 開 FWER 的告警線變多時，60 秒節拍的餘裕會縮小；快取列 P1 |

### 11.3 不做的事

- 不改偵測器數學、`health.py`、`interface.py`、benchmark。
- 不把目標誤報率 5% 開成設定；不做「每週預期誤報次數」換算（P1）；不做段外 Y 側誤報。
- 不改偵測力的判定定義（單次窗 > 0.5）；持續口徑只並列顯示。
- 不做「自核」「例外放行」「試用期」（R2.4.2 其餘驗收句，P1）。
- 不改候選建議 `suggest` 的比較範圍。
- 不做舊模型的重新驗收或遷移；舊現役模型照舊運作，畫面標「舊版驗收」。
- 不改 `demo.acceptance_summary` 的程式（只改 docstring、登記移除）。
- 不新增「刪除待啟用版本」按鈕（P1）。
- 不把 synthetic 加進精靈清單（與 `available_datasets` 只列 CSTR 的既有決定衝突；Q1 選項中說明）。
- 不改用確定性的運算量代理取代計算秒數（§4.1）。

---

## 12. 待使用者決定（3c 實作前要先裁決）

已由設計自行決定、不再請使用者裁決的原題（理由見紅隊處理表）：原 Q2（改用啟用當下設定）、Q5（計算上限只用在 iid，依 D1 原文）、Q6（改成連續 ≥ 一段才擋）、Q7（長度優先語義依裁決實作）、Q8（單次口徑不重新標定，畫面註明）、Q9（時區不可比較時只提示）。

- **Q1（最重要，合併原 Q3）：時段很少時，誤報關卡怎麼判？** 背景：§0.3 的表——段外只有 5 段時，沒有規則能可靠分辨好壞模型。
  - (a) 每組的誤報比率 ≤ 5% 才放行（原設計）。5 段以下等於「一次都不能誤報」：好模型約 1 成被擋，壞模型（真實 20%）約 1/3 被放行。內建示範資料**沒有任何一條**能建出可啟用的模型。
  - **(c)【建議】只有「有證據顯示超標」（95% 下限 > 5%）才擋**，其餘放行但醒目顯示上限。好模型幾乎不會被擋，但小樣本時壞模型多半也會被放行，所以要靠醒目的上限與「最少時段數」設定把關。這和您「小樣本不設下限、一律顯示上限」的裁決一致。內建 tep 推論可以啟用；tep_tp 穩定優先仍被擋（段外 24 段持續告警，下限約 43%）。
  - (c)＋(e)：再加上「資料有已確認正常的段外資料時，舊精靈用整段基準擬合、只用段外驗收」。tep_tp 手選 [0,3000) 依紅隊實測可以通過（段外 0/5、偏移 5/5），也補上「前後各半切分讓隱性偏移抓不到」的缺口；代價是精靈有兩種切法、改動較大，tep 在 (e) 下的結果尚未實測。
  - 建議：(c)；(e) 列為下一步再評估。
- **Q2（合併原 Q1、Q4）：沒有已知偏移的資料（真實產線）怎麼上首頁？** 目前設計：舊精靈遇到這種資料會因「偵測力未驗證」不能啟用（精靈清單目前只有示範資料，所以畫面上碰不到）；真實產線走資料管理「套用」上首頁，不受啟用關卡限制（但要過重疊與最少時段檢查），首頁一直標「離線回播・效能未驗證」，沒有任何路徑能變成已驗證。
  - **(i)【建議】維持目前設計**，把「已知事件標記」（讓使用者標出確認的偏移時段，用來驗證偵測力）列為 P1。
  - (ii) 「偵測力未驗證」改成不擋、只醒目標示；
  - (iii) 資料管理的「套用」也要通過啟用關卡（真實產線會因偵測力未驗證全部擋下）。
- **Q3：使用者把「加強檢查每段計算上限」調低、因此讓加強檢查關閉時，要不要擋啟用？** 調低會讓加強檢查關掉、誤報變少，可能因此通過關卡（例如 tep 調到 0.3 秒以下）。
  - **【建議】不擋**：修改已留稽核（誰、何時、理由），並在加強檢查說明與啟用區用橘色標示「因計算上限被調低而關閉」。
  - 替代：調低到低於預設時，該模型不能啟用；或把設定下限提高（例如 0.5 秒）。

---

## 附錄 A：試算重現

- 原設計試算：`scratchpad\p0\step3\designer\`（`env.py` 設 `HEALTH_INDEX_DATA_DIR`／`MODELS_DIR` 並 assert；`sys.path` 指向 `p0\d1\code\src`；輸出一律寫 `env.HERE`）。`exp3.py`（§0.4）、`cpd.py`／`ramp.py`（§5.2）、`cost.py`／`cost_steel.py`（§11.2）。
- 本次新增：`scratchpad\p0\step3\designer_final\oc.py`（§0.3 操作特性與 §3.3 上下限數值），直譯器 `D:\奇美\PIMS資料分析\.venv\Scripts\python.exe`，只用 scipy，不讀 repo 資料。
- 紅隊獨立重算：`scratchpad\p0\step3\rt_stats\`（`verify.py`、`checks2.py`、`timing.py`，真管線 `build_bundle`＋`poll_once`）、`scratchpad\p0\step3\rt_compat\`（`m2probe.py`、`size.py`）。
- 獨立性：本設計已經過 3 位未參與設計的紅隊複審（統計、現場流程、相容性），處理結果在下表。修訂後的文字未再經紅隊複審；§0.4 新分母下的數字、§0.5 的 (c) 欄、T6-13 的期望都是推論，**NOT VERIFIED**，要由實作時的測試鎖定。

---

## 紅隊意見處理表

結果欄：接受＝照改；部分接受＝改了一部分，理由寫明；不接受＝理由寫明（Rule 7）。

### 統計與偵測正確性（紅隊一）

| # | 意見 | 結果 | 處理 |
|---|---|---|---|
| S-M1 | fpr_ok／passed 與 activation_blockers 在部分群組 0 時段時矛盾；T5-7 期望不對 | 接受 | §3.4：只有 `activation_blockers` 一個真相，`fpr_ok`／`passed`／verdict 由它衍生；0 時段群組標「未量測」不比較；`fpr_unmeasured`＝**主要群組** 0 時段（擇此、不擇「所有群組」：主要群組才是關卡依據）。T5-7 拆成 T5-7a（沒有真值的短基準）與 T5-7b（synthetic [0,110] 段內未量測、段外 8/0 → 不擋但提示） |
| S-M2 | 持續口徑分母含結構上不可能的時段 | 接受 | §3.2 `eligible`；CP 上限與最少時段都用它；畫面列「時段數（可判定持續的）」；新增 `events`；T5-11、T5-12 |
| S-M3 | 分段沒傳 applicable、not_applicable 未定義、段外 unavailable 不該拋錯 | 接受 | §3.1 直接呼叫第二步 `demo._timeline_scope`（與時間線同一 helper；它不傳 sample_seconds，與時間線一致）；`not_applicable` 不進分母另計；段外 `unavailable` 排除揭露（§3.6）；T5-6 加「不帶 applicable」突變；T5-14 |
| S-M4 | Q3 沒附操作特性；§0.2 結論寫成定論；加選項 (e) | 接受 | §0.3 兩張操作特性表；§0.4 改寫成「這一次實現、段外 5 段」；§12 Q1 加 (c)＋(e)，附建議 |
| S-s1 | iid 計時：牆鐘不確定，建議確定性代理；寫明告警窗約 2 倍 | 部分接受 | 接受：help 與 §11.1-3 寫明約 2 倍、保存機器資訊。不接受代理：使用者裁決的上限單位就是「每段秒數」，代理仍需逐機校準成秒；判定已凍結在模型，驗收與上線不會分歧 |
| S-s2 | 啟用關卡用快照會讓提高最少時段數失效，建議取較嚴者 | 部分接受 | 接受「不能只用快照」；改用**啟用當下**設定（同流程 M2）。不採「較嚴者」：使用者有理由地調低設定時仍會被擋，畫面寫「依目前設定 0 段」卻擋下，更難理解 |
| S-s3 | 段內污染：應取 hold ∩ truth_normal 並提示 | 接受 | §3.1、§3.5 `selection_contamination`、T5-13；偏移群組也排除選段列 |
| S-s4 | 段外隨選段縮小，不同選段不可比 | 接受 | §3.1、§8.3 小字；A10 揭露保留 |
| S-s5 | recall 口徑混用 | 部分接受 | 並列持續口徑偵測力（eligible 分母）與「第幾段起持續告警」；偵測力行寫明「以單次超標計」。判定定義不改（Rule 3；D2 的「抓不到」以窗層級判定） |
| S-s6 | `holdout_golden_fpr` 不要改意義 | 接受 | §3.5 維持段內單次；依口徑的比率不存、即時算；T5-16 |
| S-s7 | 段外評分成本無上界 | 接受 | §3.6 `OUTSIDE_MAX_WINDOWS=100`，取完整區段、揭露；T5-15。用時段數而不用時間預算，因為時間預算不確定 |
| S-s8 | `decide` 吞掉 FWER split 警告 | 接受 | §4.1 步驟 2 轉交；M2 併入；T7-12 |
| S-s9 | decide 要用有效窗長；新路徑拒絕 compute_fwer | 接受 | §3.1、§3.7、§4.1；T7-14 |
| S-s10 | T5-2 舊路徑要明確 compute_fwer=False；T7-10 數字 2,880 vs 2,876 | 接受 | T5-2 改寫；全文改用精確數字 2,876 |
| S-s11 | identical 改連續；另一份資料的預設範圍應從訓練段之後開始 | 接受 | §7（連續最長段、時間判斷預設範圍）；T10-1、T10-3 |
| S-s12 | 停機門檻存進快照只是紀錄，「不回溯」要寫例外 | 接受 | §2.3 live scope；§8.1、§8.6；T7-5 |

### 現場流程與裁決忠實度（紅隊二）

| # | 意見 | 結果 | 處理 |
|---|---|---|---|
| F-M1 | 示範資料走不完；「重新選段」是做不到的指引；計算上限後門 | 接受 | §3.4 每個原因各有做得到的補救，全部是資料限制時明講「不是操作錯誤」；§0.5 後果矩陣；Q1 建議 (c) 讓 tep 有一條路徑（推論，T6-13 鎖定）；後門寫進 §11.1-9、§8.4 標示、§12 Q3。不採「事先標註內建資料不能通過」：會把一次實現的結果寫死，改由 T6-13 依裁決鎖定 |
| F-M2 | Q2 快照違反最少時段裁決字面 | 接受 | §2.3：最少時段、計法用啟用當下；加強檢查兩項凍結；停機門檻即時。與相容 C-M5「全部凍結」衝突，擇本項（理由 §2.3）；T6-14 |
| F-M3 | 擋下時仍引導改長度優先 | 接受 | §6.3、§8.2、§8.4：拿掉所有「改用長度優先」補救；被擋時不顯示「想開啟」；加「加強檢查開啟不代表能通過驗收」；T7-9、T7-10、T6-6 |
| F-M4 | 只有候選的線首頁仍「待建模」 | 接受 | §6.2 `pending_version`、§6.3 首頁「○ 待啟用（v3）」＋第一個原因；不新增燈號；T6-11 |
| F-M5 | 另一份資料涵蓋訓練期時預設範圍會撞重疊檢查 | 接受 | §7 依時間判斷；§8.8；T10-3 |
| F-M6 | Q1/Q3/Q4 互相牽動；9 題無建議 | 接受 | §0.5 後果矩陣；§12 只留 3 題、合併並附建議；其餘由設計決定並寫明 |
| F-s1 | iid 說明引用平均值與本模型段外數字矛盾 | 接受 | §4.3、§8.4 先引用本模型段外數字 |
| F-s2 | 「會一直誤報」對 1/5 過度斷言 | 接受 | §3.4 依樣本多寡用不同語氣 |
| F-s3 | 0/6 顯示 ✓ 易略過上限；偵測力口徑要寫明 | 接受 | §8.3「✓ 樣本少」、偵測力行「以單次超標計」；T5-10 |
| F-s4 | 第②關「不會開」在 iid 上誤導 | 接受 | §5.3 試算按鈕（與建模同一判定）＋條件句被動提示；T7-15 |
| F-s5 | 「推薦」字樣 | 接受 | 改「穩定優先（預設）」 |
| F-s6 | 批次順序讓精靈存不了檔 | 接受 | §10：3a、3b 不改存檔關卡；順序 3a→3b→3d→3c |
| F-s7 | 版本號累積；提供刪除候選 | 部分接受 | 第⑤關說明「每次建模都會留下一個版本」；刪除按鈕不做（目前畫面沒有刪除單一版本的入口可沿用，新增是新功能；Rule 2），列 P1 |
| F-s8 | 選項型設定需要補 UI | 接受（改做法） | 改用整數 `acceptance_alarm_count`（同相容 C-s4），不需新 UI |
| F-s9 | 告警窗較慢，上限名不副實 | 接受 | help、§8.4、§11.1-3 寫明約 2 倍 |
| F-s10 | 白話用詞 | 接受 | 「時間外推」→「只用同一段正常資料的後半檢查（可能偏樂觀）」；「校準時段數」→「比較樣本段數」；「證據末窗」→「資料只到…」；「可判讀時段」→「可判定的時段」 |
| F-s11 | 95% 上限的解釋要固定顯示 | 接受 | §8.3 表頭固定小字 |
| F-s12 | 啟用人姓名預填 | 接受 | §6.3 `dcc.Store(storage_type="local")`（只存瀏覽器本機，per-viewer 便利） |
| F-notes | 誤報高擋下不是 D2 原文 | 接受 | Q1 背景已說明；`fpr_high_*` 是保留舊「誤報不過不存檔」的意圖，移到啟用關卡 |

### 相容性與簡單性（紅隊三）

| # | 意見 | 結果 | 處理 |
|---|---|---|---|
| C-M1 | `_recompute_current` 會悄悄換現役 | 接受 (a) | §6.1：`activate_model` 拒絕版本低於現役的待啟用版本，「現役＝最高版已啟用未刪除」恆成立；T6-9。不選 (b)：(b) 要改兩個既有函式的重算時機，且讓 `restore_process` 的既有語義分叉 |
| C-M2 | 產線明細把候選顯示成現役 | 接受 | §6.3 不退回 `models[-1]`；T6-10 |
| C-M3 | `_run` 擋事件判定太寬 | 接受 | §6.3 `_pending_model` 只在對到 `pending_activation is True` 時擋；其他情況行為不變；T6-7b、既有測試列入「確定不改」 |
| C-M4 | 舊驗證報告可繞過新關卡 | 接受 | §7 `prepare_change` 依已存欄位重查（啟用路徑；不含回退）；T10-7 |
| C-M5 | 停機門檻被當成凍結值 | 接受 | §2.3 scope；但最少時段與計法依流程 F-M2 改成啟用當下（與本項「凍結」建議衝突，擇 F-M2，理由 §2.3） |
| C-M6 | 3c 會讓示範主線全斷，測試抓不到 | 接受 | §10：3c 以使用者裁決 Q1 為前置；T6-13 依裁決鎖定內建資料的結果；`_capture_legacy` 訊息改真正原因；3c 綠燈加手動走一次示範流程 |
| C-s1 | §9.2 沒列全 | 接受 | 補 `test_fleet::test_line_detail_uses_model_window_and_matches_home`；3c 開工前 grep 重列 |
| C-s2 | 3a 不要先改存檔關卡 | 接受 | §3.7、§10 |
| C-s3 | `holdout_golden_fpr` 維持原意；rate None 時 round 拋錯 | 接受 | §3.5（非有限寫 null）；T5-16 |
| C-s4 | 選項型設定工作量；改整數 k | 接受 | §2.1 `acceptance_alarm_count` 1–2 |
| C-s5 | activation_blockers 放輕量模組 | 接受 | §3.4 `deploy/activation.py` |
| C-s6 | 四處存放要指定權威；模型檔變大 | 接受 | §1、§2.4 以 bundle 為準、其餘為快取（T7-4）；§4.1 複本校準，判定關時不變大（T7-13）；開時約 1.8 倍寫進 §11.2 |
| C-s7 | 與 M2「候選」撞名；綁定線不得標「現役」 | 接受 | 欄位改 `pending_activation`，畫面稱「待啟用版本」；版本表沿用 bound 規則 |
| C-s8 | 首頁只有候選仍「待建模」 | 接受 | 同 F-M4 |
| C-s9 | 「離線展示」另立新詞 | 接受 | 「工作區 r1 · 離線回播・效能未驗證」 |
| C-s10 | 3b、3d 會衝突 | 接受 | 依序 3a→3b→3d→3c |
| C-s11 | 舊驗收路徑 docstring 要寫「待清理」並登記 backlog | 接受 | §1、§10 文件 |
| C-s12 | 舊紀錄一律 `.get`；加舊報告與舊候選的畫面測試 | 接受 | T5-8 擴大到四個畫面；§7 `prepare_change` 舊報告退回原文字 |
| C-s13 | 降版風險：storage verify 偵測並提示 | 不接受（只寫文件） | 風險發生在**舊程式**讀新資料；新程式的工具輸出到不了舊程式，提高 `_SCHEMA_VERSION` 也擋不住（舊 `_load` 不檢查版本）。部署指南寫明，§11.1-6 揭露 |
| C-notes | 第二步 `Setting` 沒有 choices | 接受 | 改用整數設定後不需要 choices；只加有預設值的 `scope` 欄位 |
