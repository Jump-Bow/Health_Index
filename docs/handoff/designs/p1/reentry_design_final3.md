# P1-6 換線回來的第一段：自動標示＋依計算結果判定；D7 舊畫面（:8050）退場 — 定稿第三版

設計者：reentry/designer3（唯讀；repo 分支 fix/p0-2026-10 @ 3470448＋工作樹未 commit 的每線停機門檻改動，未改 repo、未 commit）。
本檔＝`design_final2.md` 再依**獨立核對者的 GAP 清單**（workflow wf_fc0be8f6-fbd，verdict＝GAPS，12 條）、使用者 2026-10-08 裁決 **Q-R6、Q-R7** 與主代理裁定（Q-R2 收合只限停機、其餘 GAP 照核對者修法）修訂的完整版，可獨立閱讀。**本輪處理表在檔尾 §18**；第二輪處理表在 §17、第一輪在 §16（保留供追溯，其中被本輪改掉的說法以 §18 為準）。
★★＝本輪（第三版）修訂處；★＝第二版修訂處（保留標記供追溯）。
依據：`p0_context.md` 全部裁決（特別是 2026-10-08 各段）、審查報告 §3–§6 與附錄 A2、停機門檻定稿（`p1\stopgap\design_final.md`＋`addendum_main.md`，下稱 **stopgap 定稿**；addendum 優先）、監控定稿（`p1\monitor\design_final.md`，下稱 **監控定稿**；批次 1–7 尚未實作）。下文以函式名定位，不寫行號（引用 HEAD 行號處只為對照紅隊意見）。

試算（全部在 scratchpad，不碰 repo 工作樹與使用者資料）：
- 第一輪：設計者 `reentry\designer\`、紅隊 `rt_stats\`、`rt_ops\`、`rt_simplicity\`、彙總 `reentry\final\`。
- 第二輪紅隊：`rr2_stats\`（`judge.py`、`rule_enum.py`、`horizon.py`、`trial.py`、`gapcheck.py`；腳本開頭把 HEALTH_INDEX_DATA_DIR／MODELS_DIR 指到 `rr2_stats\data|models` 並 assert）、`rr2_scope\`（`head0`／`head` 兩份 git archive）。
- 第二版：`reentry\designer2\`——`judge2.py`（§2.2 規則的參考實作＋漏看估計 DP `clean_prob`）、`enum2.py`（理論窮舉，輸出 `enum2.out`）、`agg2.py`（只讀第一輪與紅隊已存的 result.json／registry.json，套規則與證據分級重算，輸出 `agg2.out`、`agg2.json`）。
- ★★ 本版：`reentry\designer3\`——`calc3.py`／`calc3.out`（Q-R7：驗收偵測率的單側 95% Clopper–Pearson 下限、代入後的漏看估計查表、frequent_singles 在單窗超標率 5／10／20% 時的分佈）、`calc3b.py`／`calc3b.out`（「最少幾個時段」與精確鎖值）、`calc3c.py`／`calc3c.out`（區塊掃描版與逐 n 版比對、單調性檢查）、`calc3d.py`／`calc3d.out`（耗時）、`agg3.py`／`agg3.out`／`agg3.json`（由 `agg2.py` 複製，clean 標籤改用下限重算）。只 import `designer2\judge2.py` 與 scipy（用 repo 的 `.venv` 直譯器跑，但**不 import repo**、不建工作區，所以不需要設 HEALTH_INDEX_*）。
- **本版沒有重新建模**：既有試算已存每段的超標型態與模型驗收紀錄（registry.json 的 `acceptance["drift"]` 有 `scored`、`single`），規則與標籤可以只靠這些重算。

標記：**NOT VERIFIED**＝未實測；**暫定**＝無現場依據的工程預設；**待清理**＝已知要改、本次不改。

---

## 0. 白話摘要

1. **什麼是「換線回來的那一段」**：同一條線做 A，中間**換做別的產品**、或**停機**（同一台機台的資料時間中斷達到這條線的停機門檻；不管班次編號有沒有一起換；★ Q-R2：短停機也算，沿用每條線的停機門檻）、或**維修／過渡**（有模式欄時），之後再回來做**之前做過的**產品的那一段。系統只看資料本身找，不看示範資料的標準答案，也不是「產品代號等於 A 就貼乾淨回歸」。資料開頭第一段（★ 包含「資料一開始先做 B、再做 A」）、某個產品第一次出現、換機台、建模用的那一段都不算。
2. **怎麼判定**：只用告警原本的結果（每段筆數＝模型窗長、連續 2 段超標＝持續告警），看「回來後前 2 個可判讀時段」（下稱**回歸期**；★ Q-R1：最少 2 段，不另設設定）：
   - **還留著偏移**：有持續告警，而且它在回歸期內開始；或回歸期內已經有單次超標、★ 且持續告警在回來後前 5 個時段內**開始**（★★ 第二版寫「確認」，與 §2.2 的規則 onset＜H 矛盾，改為「開始」）。★ 之後若告警已解除（照待辦「異常已解除」同一條規則），改寫「回來時有持續偏移，第 N 段起告警已解除（偏移不一定已消失）」，統計分開計數——試算 250 段中 18 段帶這個旗標，其中 13 段真值仍是殘留（告警偶然中斷一段），所以只說「告警已解除」，不說「已恢復」。
   - **回來後較晚才確認偏移**：其餘有持續告警的情況。畫面只寫事實，**不寫原因**。★★ 之後告警已解除時寫「回來後較晚才確認偏移，第 N 段起告警已解除（偏移不一定已消失）」，統計另列一格。
   - **無法判定**：可判讀時段不到 2 段；回歸期內有超標但沒形成持續告警；★ 或整段的單次超標次數多到「若正常期單次超標率是 5%，機率 < 1%」（★★ 5% 是固定的參考值，**不是**驗收保證的單窗超標率——驗收保證的是持續告警口徑，§2.2-4）。
   - **乾淨**：其餘。但**標籤**依模型偵測力的證據分級：只有模型驗收時抓得到**隱性**偏移、**而且**★★（Q-R7，保守）用驗收偵測率的**單側 95% 信賴下限**（驗收時偏移段 N 個時段抓到幾個，Clopper–Pearson）代入後，估算「跟驗收偏移一樣強的殘留被看成乾淨」的機率 ≤ 5%，才寫「**乾淨回來了**」；否則一律寫「**沒看到持續偏移**（…不能據此說乾淨）」並說明原因與**三個未驗證的假設**（各時段獨立、殘留強度與驗收偏移相當、偵測率只用 N 個時段量得）。★★ 舊版（schema 1）驗收紀錄沒有記錄偵測率用幾個時段量得 → 一律當「未驗證」。每筆都寫「根據幾個時段」，**少於 5 段加橘字「時段太少，把握低」**（Q-R1）。
3. **誠實的試算結論（Rule 12；★★ 本版依 Q-R7 重算）**：判定的可信度等於模型偵測力。tep 試算裡**沒有任何一個真值是殘留的段被寫成「乾淨回來了」**。★★ 改用信賴下限後，**示範資料每段 5 窗的試算，沒有任何一段寫「乾淨回來了」**——驗收偏移段只有 5 個時段，5 個全抓到的下限也只有 55%，回來後要至少 8 個時段才夠；這些段一律寫「沒看到持續偏移」並說明理由，**這是預期結果**（Q-R7）。每段 10 窗、驗收 10/10 的整段建模，9 個真值乾淨段全部寫「乾淨回來了」。**這些數字的統計把握仍很有限**：試算的乾淨段都取自同一個正常資料池的一小段（12 個位置的乾淨段合起來只有約 23 個窗的不重複資料），不能當獨立樣本、不給二項上限；而且示範資料的驗收就是在**被判定的同一段**量的（段外誤報量的是那個乾淨回歸段、偵測率量的是那個殘留段），所以「判定與驗收紀錄一致」是一致性檢查，**不是獨立證據**，到現場不會自動成立。客戶自家資料走的「前後各半」建模（沒有標準答案）：殘留 15 組只有 3 組判出、9 組「沒看到」——在這種模型上本功能只會說「沒看到」，不會說「乾淨」。
4. **不另外開待辦、不改首頁燈號**：「還留著偏移／較晚才確認」本來就有持續告警，自動監控已會開**一件**待辦；本設計只在**那段第一個持續異常期間那一件**待辦上**加註**（開案當下寫入，之後不改；★ 較晚才確認、且在回來 5 個時段之後才開始的不加註）。畫面「待辦」欄**查真正的待辦**，查不到照實寫。
5. **首頁「換線回來觀察中」**（必做）：剛換回來、還沒有 2 個完整時段時，首頁該線加一行灰字，說明「燈號仍是換線前（時間）的結果」。燈號規則一個字不改；★ 這行字算不出來時只少這行字，燈號照舊（獨立的錯誤處理）。
6. **舊的「乾淨回歸」標籤拿掉**：`demo.py` 每窗的 `region` 是照標準答案和產品代號貼的（鋼廠 584 窗標了 351 個「乾淨回歸」）。畫面與 CSV 改用算出來的判定；標準答案只留在測試。
7. **舊畫面 :8050 退場**：刪 `frontend/app.py` 與 `tests/test_frontend.py`（22 條，逐條去向見 §7.4，★ 不再宣稱「意圖都已承接」）。★ 示範 API（:8000，`src/health_index/api/`）**依 Q-R4 保留**，文件寫明「讀不到產線、模型、工作區，只是示範用」；★★ 依 Q-R6，它回傳的 `is_reentry`／`reentry_campaigns` **保留**，在 API 說明、欄位說明、部署指南標明「舊規則、僅示範」（和產線頁判定不同，§7.2）。
8. ★ UCI 氣體資料（Q-R5）：照系統規則（產品欄＝氣體種類，換氣體即換產品），大量短回歸段不判乾淨；不為單一資料改資料規格。★★ 依主代理裁定，**只有「原因只有停機」且時段不夠的段收成一行計數**；換產品的時段不夠段照常逐筆列（表格最多 20 筆，超過時截斷並提示匯出 CSV），所以 UCI 的表格會被大量「無法判定（不到 2 個時段）」佔滿，完整清單看 CSV（§8.1、§11）。

---

## 1. 問題定義：什麼算「換過線」

### 1.1 單一來源：沿用 P0-8 分段，不另立分段規則

時間線、首頁燈號、資料管理、排程共用 `sources.segment_starts`／`segment_ids`（P0-8）與 `demo._timeline_scope`（適用產品＝模型訓練列的產品；不適用的列段號 −1）。本設計**只在分段結果上**判斷「每一段開頭前面發生了什麼」，不改分段規則（Rule 3）。停機門檻一律是**這條線的有效值**（stopgap 定稿 `policy.resolve`；呼叫端照 addendum ③ 必填傳入 `score_timeline`）。

### 1.2 每個可評分段的「開頭原因」（MECE）

對每個段號 ≥ 0 的段（起點列 r），找前一個可評分列 j（往回跳過段號 −1 的列；沒有＝j 不存在）。★ **「之間」只看與 r 同一台機台的列**（有 `machine_id` 欄時；沒有此欄＝全部列同一台）：機台交錯的資料，另一台的時間與產品不屬於這條線的「之間」（紅隊 `rr2_stats\gapcheck.py`：A@m1 → B@m2（時間早 30 天）→ A@m1，全列相鄰時間差最大 43,203 分鐘，會被誤判停機並寫「資料中斷 720 小時」）。

依下表由上而下，**前四列任一成立就不算換線回來**；否則看後三列，任一成立就算：

| 原因代碼 | 判斷（只看資料） | 算不算換線回來 | 理由 |
|---|---|---|---|
| `data_start` 資料開頭 | ★ j 不存在（包含「資料一開始先做 B、再做 A」：B 是不適用的列，A 之前沒有可評分列） | 不算 | 沒有「之前做過 A」；★ 紅隊指出原規則會把它寫成「由 B 換回 A」 |
| `machine_change` 換機台 | j 與 r 機台不同 | 不算（即使同時換產品） | 不是同一條線回來；`tep_fleet` 第二台機的第一段 A |
| ★ `first_run` 第一次做 | j 存在，但 r 的產品在 r 之前的可評分列（同機台）**從未出現** | 不算 | 多產品模型（訓練含 A 與 C）第一次做 C 不是「回頭跑」；單一產品模型時 j 的產品就是 r 的產品，這條永不成立 |
| `baseline` 建模基準段 | 這一段和模型訓練列重疊 | 不算（灰字「建模用的正常基準段不判定」） | 拿訓練資料自己考自己沒有意義 |
| `product_change` 換產品 | j 與 r 的產品不同，或 j+1…r−1（同機台、不適用的列）含 r 以外的產品 | **算** | 問題定義「A → B/C → 回頭跑 A」 |
| `stop` 停機 | j…r（同機台的列）**任一對相鄰列的時間差 ≥ 這條線的停機門檻**（看時間，不看分段碼） | **算**（★ Q-R2：短停機也算） | 與連續計數歸零同一個門檻、同一個不等號（`segment_starts` 用 `dt >= gap*60`，紅隊實測一致）。不用 `codes == SEG_STOP`：班次或模式同時改變時 `segment_starts` 給 `SEG_START`，同產品「班次 1 → 停機 8 小時 → 班次 2」會被漏判 |
| `nonsteady` 維修或過渡 | 有 `mode` 欄、j+1…r−1（同機台）含非穩態模式（監控批次 4 的 `applicable_mask` 把非穩態列設為不適用之後才會出現） | **算** | 維修型回歸 |
| （只有 `campaign_id` 變、同產品、沒有 ≥ 門檻的中斷） | — | 不算 | 沒有換線也沒有停機 |

- 一段可以同時有多個「算」的原因，畫面全部列出。
- **之前做的產品** `prev_products`：j+1…r−1（同機台）中依出現順序、去重、且不等於 r 的產品；沒有中間列時，j 的產品若不同就取它。A→B→A 寫「由 B 換回 A」；A→B→C→A 寫「由 B、C 換回 A」；多產品模型 A→C（C 之前做過）寫「由 A 換回 C」；只有停機時沒有這一項。
- **中斷時間** `gap_minutes`＝j…r（同機台）相鄰列最大的時間差。
- **停機門檻衝突**（門檻 ≤ 取樣間隔，`stop_gap_conflict` 有值）：每一列都會被切成一段，整條線本來就評不了分 → 不做回歸段分析，`reentry_unavailable="stop_gap_conflict"`，畫面沿用 stopgap 定稿的衝突訊息與按鈕。
- ★ **模型沒有可用的訓練列**（★★ 只有這三種：`bundle.training_rows` 缺少、空、或列號超出資料範圍）：此時 `_timeline_scope` 不排除任何產品，B 列也會被評分、拿到段號 ≥ 0，若照做會把 B 段判成「由 A 換回 B」（紅隊 `rr2_stats`）；也無法排除建模段。→ **不做回歸段分析**，`reentry_unavailable="no_training_rows"`、`reentries=[]`，畫面寫「這個模型沒有記錄訓練資料的位置與適用產品，無法判斷哪一段是換回原產品，也無法排除建模用的那一段，所以不判定換線回來的段落。」（取代第一輪的 `reentry_baseline_unknown`：不再「照做但標偏樂觀」，少一個輸出鍵。）★★ `reentry.watch` 在這種情況也回 None（首頁不出觀察提示）。
- ★★ **有合法訓練列、但資料沒有產品欄**（GAP-10）：HEAD 的 `_timeline_scope` 在沒有 `GRADE_LABEL` 欄時同樣回 `applicable=None`、`model_grades=None`，但這**不是**訓練列不合法——不得照字面套用「與 `_timeline_scope` 同一判斷」而誤歸 `no_training_rows`（否則 Q-R2 要算的停機回來段全部不判定，畫面還會寫錯誤的「沒有記錄訓練資料的位置」）。→ 照常做回歸段分析：全部列視為同一個產品（`product=None`），所以 `product_change`、`first_run` 天然不成立，只會出現 `stop`、`nonsteady`；建模段照訓練列排除（`baseline`）。判斷式寫在 `reentry.py`／`score_timeline` 自己（只看 `training_rows`），不改 `_timeline_scope`（Rule 3）。
- **與 P0-8 的關係**：P0-8 已保證每段第一窗連續計數從 0 開始，回歸段的判定天然只看這一段自己的告警。
- **與主代理裁定／addendum ②的關係**：改門檻、換模型是評分口徑改變，**不產生新段**（監控定稿 D-14），不會被當成換線回來；新 epoch 尾端 k−1 窗的重算只取計數、不寫評分紀錄（addendum ②），所以已存分數不會被改寫。

### 1.3 每條線的停機門檻怎麼影響標示

- 標示「停機」用的就是畫面「停機門檻 X 分鐘（本線設定／全系統預設）」那個值；改了門檻，靜態線下次計算時回歸段的切法跟著變；stream 線已存的段落原因保留當時的門檻（§4.6，T-R19c）。已開出的待辦加註記錄當時的門檻（§5.3）。
- 門檻越小，停機越多、回歸段越多；建議值（取樣間隔 4 倍）讓掉 1–2 筆不算停機。
- ★ Q-R2 已裁決：不另設「維修門檻」；★★ **原因只有停機**、且回來後不到 2 個可判讀時段的回歸段收成一行計數（§8.1）；原因含換產品或維修的，即使時段不夠也逐筆列。

---

## 2. 判定規則

### 2.1 輸入（全部來自既有計算，不新增任何偵測數學）

- 這一段的已評分窗（依時間）：`status`（alarm／healthy／unavailable）、`raw_alarm`、`persisted_alarm`——時間線、首頁、待辦用的同一份結果（`score_timeline` 的 `all_points`；stream 線是 `monitor.line_view` 回傳的已存分數）。
- `k`＝`runner.resolve_persistence_k(bundle)`（目前設定 2）；窗長＝`bundle.window`；加強檢查＝模型的 `compute_fwer`。判定不另讀設定、不另算分數。
- ★ **回歸期長度 m＝max(k, 2)**（Q-R1：最少 2 段＝持續告警段數，不另設設定；k＝1 時回歸期仍是 2 段，否則 1 窗就能判乾淨——紅隊 `rr2_stats`）。
- 驗收紀錄（只讀已存的 `acceptance` dict）：`recall_ok`（`drift_recall > 0.5`）、`spc_blind`、模型的 `activation_mode`（Q-M1 效能未驗證啟用）；★★ 偵測率的**命中數與時段數**＝`acceptance["schema"] == 2` 時的 `acceptance["drift"]["single"]`／`["scored"]`（`AcceptanceReport.drift_stats` 經 `schema2_fields()` 存成 `"drift"` 鍵；`drift_recall`＝`single/scored` 四捨五入到 4 位，只供顯示，**分級一律用整數 single、scored**）；★★ 正常期單次超標比例＝主要群組 `acceptance["groups"][primary_group]` 的 `single`／`scored`（只用於 frequent_singles 那句的揭露）。只用來決定**標籤**與說明文字，不改判定代碼。

### 2.2 規則（`reentry.judge`，純函式、確定性）

令「可判讀時段」＝status 不是 unavailable 的窗（第 i 個，0 起算）；「回歸期」＝前 m 個可判讀時段；「單次超標」＝`raw_alarm` 但不屬於持續告警那串。

1. 段內有持續告警：找出第一串持續告警的起點（第 i 個可判讀時段）。
   - i < m → **`residual`**，reason `onset_in_reentry`。
   - ★ 回歸期內有任何單次超標，**且 i < H**（H＝`EARLY_SINGLE_HORIZON`＝5，暫定）→ **`residual`**，reason `early_single`。
   - 其餘 → **`drift_later`**（包含「回歸期有單次超標、但持續告警在第 5 個可判讀時段之後才開始」）。
   - ★ 附帶旗標 `recovered`：最後一串持續告警之後，出現過任何一個可判讀且未超標的時段（無法判讀的時段跳過、不算解除）——與監控定稿 §7.1 `episodes.incident_episodes` 的「解除」同一條規則（正常段＝解除；unavailable 不結束期間）。附帶 `cleared_index`／`cleared_ts`。
2. 沒有持續告警，可判讀時段 < m → **`insufficient`**（`too_short`）。
3. 回歸期內有單次超標（沒形成持續告警）→ **`insufficient`**：下一窗無法判讀 → `interrupted`；已是段尾 → `unconfirmed_tail`；其他 → `single_in_reentry`。
4. ★ 整段單次超標次數 M（含被無法判讀打斷的超標）多於 `max_singles(n)`→ **`insufficient`**（`frequent_singles`）。`max_singles(n)`＝最大的 c 使 P(Binomial(n, p0) ≥ c) ≥ α；n＝可判讀時段數，p0＝`FREQUENT_SINGLES_P0`＝5%（★★ **固定的參考值**，與 `activation.TARGET_FPR` 同值但另設常數；**驗收沒有保證單窗超標率 ≤ 5%**——`activation.fpr_view` 預設用持續告警口徑（persistent／eligible），`fpr_exceeds` 在 `FPR_GATE_RULE="lower"` 下只有 95% 下限 > 5% 才擋，可以啟用的模型單窗原始超標率可能高於 5%，紅隊量到前後各半的樣本外單窗率 3/30＝10%），α＝`FREQUENT_SINGLES_ALPHA`＝1%（暫定）。查表：n＝2–3 → 1；4–9 → 2；10–17 → 3；18–26 → 4；27–30 → 5；50 → 7；100 → 11；200 → 18（`designer2\table.out`、`enum2.out`、`designer3\calc3.out`）。這**不是新的告警**：不開案、不改燈號，只是不說「乾淨」。
5. 其餘 → **`clean`**。回歸期之後懸著的超標（被打斷、段尾未確認）放進 `notes` 揭露。

附帶輸出：`n_windows`、`n_evaluable`、`n_unavailable`、`n_single`、`single_positions`、`onset_index`／`confirm_index`／`onset_ts`／`confirm_ts`、`recovered`／`cleared_index`／`cleared_ts`、`period_starts`、`notes`。

**為什麼這樣（試算核對見 §3.4；「每窗獨立」假設 NOT VERIFIED）**：
- **early_single 併入殘留**（第一輪 S-M3）：殘留的超標常斷斷續續（`.X.XX`），k＝2 時晚兩三段才確認。（第一輪紅隊算的是更早的原規則：n＝10、p＝0.5 時 48.4% 判「較晚」。）第一輪定稿規則在同條件下 19.6% 判「較晚」，本版 31.2%——★ 因為加了 H，本版比第一輪定稿多移了一部分到「較晚」，但**沒有移到 clean**（clean 5.4% → 4.9%）。
- ★ **H＝5 的理由**（第二輪 S2-M3）：沒有時間範圍時，「回來後先正常、第 8 窗才發生的獨立偏移」會因為回歸期剛好有一次隨機單次超標被判「還留著偏移」：正常期單窗超標率 2%／5%／10% 時誤歸 4.0%／9.7%／19.0%，回來第 1 窗有換線暫態（超標率 25%）時 26.5%。加 H 後降為 0.1%／0.6%／2.3%／0.5%（`enum2.out`）。代價：真殘留 p＝0.5、n＝10 時判 residual 由 66.3% 降到 54.7%，移出的部分落在 drift_later（文字本來就中性），不落在 clean。第一輪寫的「約 4%」用的是基準段樣本內 2% 的超標率，**低估**，已改寫。
- **回歸期單次超標不說乾淨**（第一輪 S-M4）：正常期 5 窗中出現 ≥ 2 次單次超標的機率依單窗超標率 2%／5%／10% 為 0.4%／2.3%／8.2%（★ 第一輪只寫了樣本內的 0.4%）。
- ★ **frequent_singles**（第二輪 S2-M2）：原規則只看回歸期，`..X.X.X.X.X`、`..XUXUXU` 都判乾淨，與「回歸期 `.X.X.` 不能叫乾淨」的論證矛盾。★★ 以固定參考值 p0＝5% 校準（**不是**驗收保證，見上）：**如果**真正乾淨的段單窗超標率 ≤ 5%，被誤歸 frequent_singles 的機率 ≤ 0.1%（n ≤ 200 窮舉／模擬）；單窗率較高的模型會較常落入，數字見 §3.4 與 §11-6（10%：n＝50／100／200 時 1.6%／3.3%／3.6%；20%：n＝20／50／100 時 2.8%／5.0%／1.7%——單窗率 20% 時長段落主要是被告警系統本身的持續誤報歸到「較晚才確認」，不是 frequent_singles）。弱殘留 p＝0.3、n＝16 被判 clean 由 17.9% 降到 12.8%。★★ 為了畫面誠實，frequent_singles 那句加上這個模型驗收時在正常資料量到的單次超標比例（有的話，§8.1）。
- ★ **recovered**（第二輪 S2-M4）：`XX......`（回來先 2 段超標、之後幾天都正常，典型換線暫態）原本一直標「還留著偏移」，與事實相反；靜態示範線或監控沒跑時也查不到待辦去更正。用待辦同一條解除規則，不另立數學。

### 2.3 邊界情況（k＝2；`.`正常、`X`單次超標、`U`無法判讀；全部由 `designer2\enum2.py` 以 `judge2.py` 重跑）

| 這段的窗 | 判定（reason，旗標） | 說明 |
|---|---|---|
| （0 窗）、`.`、`X`、`U`、`UX` | 無法判定（too_short） | 不到 2 個可判讀時段 |
| `..`、`.....`、`UU..` | 乾淨 | 回歸期＝前 2 個**可判讀**時段 |
| `X.`、`X....`、`.X.X.`、`.X...` | 無法判定（single_in_reentry） | |
| `.X` | 無法判定（unconfirmed_tail） | stream 進行中文字改「待下一段確認」 |
| `XU.`、`XUX..` | 無法判定（interrupted） | 第四步 Q3 |
| `XX`、`XXXXX`、`XX.XX`、`XXU` | 還留著偏移（onset_in_reentry） | 沒有解除，或解除後又持續告警 |
| ★ `.XX..`、`XX......`、`XXU.` | 還留著偏移（onset_in_reentry，**recovered**） | 標籤「回來時有持續偏移，第 N 段起告警已解除（偏移不一定已消失）」 |
| `X.XXX`、`.X.XX`、★ `X...XX` | 還留著偏移（early_single） | 持續告警在第 5 個時段內開始 |
| `X.XX..` | 還留著偏移（early_single，recovered） | |
| `..XX`、`...XX`、★ `X....XX` | 較晚才確認（drift_later） | ★ 最後一例：回歸期有單次超標，但持續告警第 6 段才開始（H） |
| ★★ `..XX..`、`...XX.` | 較晚才確認（drift_later，**recovered**） | 標籤「回來後較晚才確認偏移，第 N 段起告警已解除（偏移不一定已消失）」；統計列另列一格（§8.1） |
| `....X`、`..X.X`、`..XU..` | 乾淨＋註記 | 回歸期之後的單次超標次數沒有多於正常期預期 |
| ★ `..X.X.X`、`..X.X.X.X.X`、`..XUXUXU` | 無法判定（frequent_singles） | 單次超標多於正常期預期 |

### 2.4 標籤依模型偵測力證據分級（只讀已存的驗收紀錄；★★ 本版依 Q-R7 改用信賴下限）

★★ `reentry.evidence_of(acceptance, *, activation_mode=None, k=2) -> dict`，回傳鍵：`level`、`reason`（unverified 的細分原因，畫面用）、`hits`、`scored`（偵測率的分子分母；沒有＝None）、`drift_recall`（只供顯示）、`recall_lower`（單側 95% Clopper–Pearson 下限）、`min_windows`（§下文「寫『乾淨回來了』最少要幾個時段」；None＝200 個時段內都不會寫）、`normal_single`（`(single, scored)`，主要群組的正常期單次超標；沒有＝None）。

| 等級 | 條件 |
|---|---|
| `verified` | ★★ `acceptance["schema"] == 2` 且 `acceptance["drift"]["scored"] ≥ 1`；`recall_ok is True`；★ `spc_blind is True`（**None 不算**：沒有可比的 SPC 基準時沒驗證到「隱性」）；不是效能未驗證啟用 |
| `unverified` | `recall_ok is None`（沒有標準答案：自家資料、前後各半 no_truth、Q-M1）、★ `spc_blind is None`、沒有驗收紀錄、效能未驗證啟用；★★ **舊 schema（不是 2）或沒有 `drift.scored`**（Q-R7：舊紀錄沒有記錄偵測率用幾個時段量得，一律當未驗證；`reason="legacy_schema"`，畫面另寫一句） |
| `missed` | `recall_ok is False`（且不屬上面的 unverified） |
| `not_hidden` | `recall_ok is True` 但 `spc_blind is False`（且不屬上面的 unverified） |

判斷順序：先看效能未驗證啟用／沒有紀錄／舊 schema／沒有 scored（→ unverified），再看 `recall_ok`、`spc_blind`。

★★ **clean 的標籤（`reentry.grade`）依「保守漏看估計」分級**（第二輪 S2-M1＋使用者 Q-R7）：

1. `recall_lower = activation.fpr_lower95(hits, scored)`——**直接沿用** `activation.py` 既有的單側 95% Clopper–Pearson 下限函式（Rule 11；它的名字有 fpr，但公式就是一般的二項下限 `beta.ppf(0.05, k, n−k+1)`，k＝0 回 0）。
2. `clean_miss(p, n, *, k)`＝在「每個時段獨立、每段以機率 p 超標、沒有無法判讀的時段」的假設下，依 §2.2 規則判成 clean 的機率（確定性動態規劃，`designer2\judge2.clean_prob` 為參考實作）。**代入的 p 是 `recall_lower`，不是點估計 `drift_recall`**（GAP-1：`drift_recall` 只用約 5 個時段量得，點估計 1.0 代入會算出 0%，是誇大）。
3. `min_windows_for_clean(hits, scored, k)`＝最小的 n0，使 n0 ≤ n ≤ 200 的**每一個** n 都有 `clean_miss(recall_lower, n, k) ≤ MAX_MISS_FOR_CLEAN`（5%）；200 內做不到回 None。★★ **擇「單調化」的保守寫法**：只有 `n_evaluable ≥ min_windows` 才寫「乾淨回來了」（n＞200 時看 min_windows 是否不是 None）。理由：漏看估計不隨 n 單調（`max_singles` 跳階時允許多一次單次超標，例如驗收 8/10 時 n＝9 是 4.9%、n＝10 是 5.3%、n＝11 是 3.9%），逐 n 判會出現「9 段寫乾淨、10 段反而不寫」，畫面說「至少 N 段」也講不清楚；單調化後的規則一定滿足 Q-R7「≤ 5% 才寫」（是它的子集，更保守），並讓畫面能說一個固定段數。
   - 計算方式（Rule 6）：同一個 `max_singles` 區塊內漏看估計隨 n 不增（加一段只會讓「保持乾淨」更難；`designer3\calc3c.py` 在 p＝0、0.02…1 × n＝2–200 全部核對，違反 0 次），所以只要算每個區塊的起點，必要時在區塊內二分；`max_singles` 與 `min_windows_for_clean` 加 `functools.lru_cache`。實測單次約 15 毫秒（`calc3d.out`；逐 n 版約 0.7 秒，不採）。每條時間線只算一次（同一個模型）。

| grade | 條件 | 標籤 |
|---|---|---|
| `clean_verified` | verified 且 `min_windows` 不是 None 且 `n_evaluable ≥ min_windows` | **乾淨回來了** |
| `clean_low_power` | verified 但不滿足上一列 | 沒看到持續偏移（根據 N 個時段；這個模型驗收時 S 個時段抓到 H 個，保守估計偵測率至少 L%；用這個數字估算，跟驗收偏移一樣強的殘留約 Y% 會看起來像這樣，所以不能說乾淨；這個模型回來後要至少 M 個時段才會寫「乾淨回來了」） |
| `clean_unverified` | unverified | 沒看到持續偏移（這個模型抓偏移的能力未驗證，不能據此說乾淨）；★★ `legacy_schema` 另寫「這個模型是舊版驗收，沒有記錄偵測率用幾個時段量得，視同未驗證」 |
| `clean_missed` | missed | 沒看到持續偏移（這個模型驗收時漏抓已知偏移，不能據此說乾淨） |
| `clean_not_hidden` | not_hidden | 沒看到持續偏移（驗收用的偏移單一儀表就看得出來，沒驗證到隱性偏移，不能據此說乾淨） |

Y＝`clean_miss(recall_lower, n_evaluable, k)`（四捨五入到整數百分比；< 1% 寫「不到 1%」）；M＝`min_windows`（None 時改寫「這個模型的偵測力證據不足，回來後再多時段也不會寫『乾淨回來了』」）。

**查表**（★★ k＝2；`designer3\calc3.out`、`calc3b.out`；漏看估計＝代入下限後的 `clean_miss`）：

| 驗收偏移段 抓到／時段 | 點估計 | 95% 下限 | n＝2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 15 | 20 | 最少幾個時段（M） |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5/5（示範資料每段 5 窗的典型） | 100% | 54.9% | 20.3% | 20.3% | 14.2% | 11.4% | 8.7% | 6.0% | 3.9% | 2.4% | 2.7% | 0.3% | 0.1% | **8** |
| 4/5 | 80% | 34.3% | 43.2% | 43.2% | 38.1% | 34.8% | 31.5% | 27.8% | 23.9% | 20.0% | 20.7% | 9.1% | 5.2% | **21** |
| 3/5（剛過 recall_ok） | 60% | 18.9% | 65.7% | 65.7% | 63.4% | 61.5% | 59.6% | 57.4% | 55.0% | 52.2% | 52.3% | 41.8% | 35.8% | **63** |
| 10/10（每段 10 窗） | 100% | 74.1% | 6.7% | 6.7% | 3.0% | 2.1% | 1.1% | 0.5% | 0.2% | 0.1% | 0.1% | 0.0% | 0.0% | **4** |
| 9/10 | 90% | 60.6% | 15.5% | 15.5% | 9.8% | 7.6% | 5.3% | 3.4% | 2.0% | 1.1% | 1.2% | 0.1% | 0.0% | **7** |
| 8/10 | 80% | 49.3% | 25.7% | 25.7% | 19.4% | 16.3% | 13.1% | 9.9% | 7.1% | 4.9% | 5.3% | 0.9% | 0.2% | **11**（逐 n 第一次 ≤ 5% 是 9，單調化後 11） |
| 6/10 | 60% | 30.4% | 48.5% | 48.5% | 44.0% | 40.9% | 37.8% | 34.3% | 30.5% | 26.6% | 27.2% | 14.5% | 9.4% | **24** |
| 20/20 | 100% | 86.1% | 1.9% | 1.9% | 0.5% | 0.3% | 0.1% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | **2** |
| 30/30 | 100% | 90.5% | 0.9% | 0.9% | 0.2% | 0.1% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | **2** |

其他：1/1 → 下限 5%、M＝None（200 段內都不會寫）；2/2 → 44；3/3 → 19；2/3 → 127；7/10 → 15；15/20 → 8（`calc3c.out`）。

白話（畫面與操作手冊用）：「驗收時偏移段只量了 5 個時段，就算 5 個都抓到，保守地說偵測率也只能確定在 55% 以上；要讓『跟驗收偏移一樣強的殘留被看成乾淨』的機率壓到 5% 以下，回來後要至少 8 個時段沒有持續告警才夠。驗收時量得越多（例如 20 個時段全部抓到），回來後需要的時段就越少（2 段）。」

- ★★ **與 Q-R1 的關係（Q-R7 已裁決）**：判定**代碼**仍是「2 段就能判」（Q-R1）；「乾淨回來了」這幾個字另受上表約束（Q-R7）。等於依模型而變的最少段數，使用者已同意。時段數 < 5 時仍加 Q-R1 橘字「時段太少，把握低」——例如驗收 20/20、回來 2 段時會寫「乾淨回來了」＋橘字（漏看估計 1.9%，但「各時段獨立、殘留一樣強」兩個假設在時段少時最脆弱）。
- ★★ **畫面註腳一律寫三個未驗證的假設**（Q-R7；§8.1 註腳全文）：① 各時段彼此獨立（連續生產的時段常互相牽連，真實漏看可能更高）；② 如果真的有殘留，強度和驗收時用的已知偏移差不多（現場殘留可能更弱）；③ 偵測率只用驗收時 S 個時段量得（已改用保守的下限，但這 S 個時段彼此相連、不一定獨立，下限本身也可能偏樂觀）。
- DP 假設段內沒有無法判讀的時段（U）；實際段落有 U 時 U 會打斷持續告警計數，估算可能偏樂觀（NOT VERIFIED，列 §13 第三輪紅隊複核點）。
- residual／drift_later／insufficient 是告警事實，標籤不分級；區塊頂端橘字依驗收失敗項目各寫一句（§8.1）。
- 統計列、表格、hover、CSV、待辦加註的文字**全部由 `reentry.verdict_text(item, evidence, *, short=False)` 產生**（只寫一處）。★★ `verdict_text` 不另收 stream 參數：「進行中」與「靜態資料到此為止」的差別由 item 自己帶（`open`、`at_data_end`，§2.5），畫面層不得自己補字（GAP-9）。
- **誠實揭露**（★ 第二輪 S2-M6 加強）：示範資料的驗收是在被判定的同一段量的——tep_tp 位置 200 種子 0 的驗收「段外正常資料」就是被判 clean 的那個回歸段（列 3300–3600），「已知偏移」就是被判 residual 的那段（列 3900–4200）；位置 800（偵測率 0.4）判 `...XX`、1200（偵測率 0）判 `.....`，missed 與漏判完全耦合。所以示範資料上「漏判的組都標 missed」**只是判定與驗收紀錄一致**，不是獨立證據。現場資料的偵測率要日後「已知事件標記」（Q2 已列 P1）才量得到；在那之前自家資料的模型一律是 `unverified`。

### 2.5 多次換線、資料仍在長大、靜態資料

- **多次換線**：每個回歸段各自判定。
- ★★ **item 的兩個狀態欄位（GAP-9）**：`reentries(..., stream: bool = False)`。
  - `open`：**只有 stream**（`monitor.line_view` 呼叫時 `stream=True`）且段落到資料最後一筆時為 True；靜態一律 False。
  - `at_data_end`：**只有靜態**（`score_timeline` 呼叫，`stream=False`）且段落到資料最後一筆時為 True，並帶 `data_end_ts`（資料最後一列時間）；stream 一律 False。
  - 兩者互斥；都 False＝段落已經結束（後面還有別的段）。`verdict_text` 只讀這兩個欄位決定字尾，T-R18 依此斷言。
- **資料仍在長大（stream 線）**：判定是已存分數的純函式，每次看都重算，不另存判定。`open=True` 時：
  - clean、insufficient、★ 帶 `recovered` 的 residual／drift_later 加字尾「（這段還在進行，之後可能改判）」；沒有 recovered 的 residual、drift_later 不加。`unconfirmed_tail` 寫「待下一段確認」。
  - 可能的改判方向：insufficient → 任何判定；clean → drift_later 或 insufficient（frequent_singles）；clean 的**標籤**也可能由「沒看到持續偏移」升為「乾淨回來了」（時段數達到 M）；★ recovered 旗標可以出現或消失（再次持續告警）。判定**代碼** residual 不會變回其他代碼——只對**已存分數**成立（addendum ②：重算的窗不寫評分紀錄）。
  - 一個回歸段跨兩個以上模型版本（epoch）時，照 `line_view` 回傳的那一串窗判定（和畫面、待辦同一份分數），表格加註「本段跨 2 個模型版本（第 N 段起改用 v3）」。★ 證據等級用**回歸期第一個可判讀時段那個 epoch 的模型**的驗收紀錄，不用目前現役模型的（第二輪 S2-S4）。
- **靜態資料**（示範線、`score_timeline`）：`at_data_end=True` 的段不寫「進行中／可能改判」，改寫「截至資料最後一筆（01/03 23:59）」；`unconfirmed_tail` 寫「回來第 2 段單次超標，資料到此為止（截至 01/03 23:59），未能確認是否持續」。

### 2.6 判定「不是」什麼（畫面要明講）

- 不看標準答案、不看產品代號是否等於 A。
- 「乾淨回來了」＝這段資料在這個模型、這套告警規則下回歸期與整段都沒有持續告警、單次超標不多於參考值預期，且模型驗收時抓得到隱性偏移、★★ 用偵測率的保守下限估算、在三個未驗證假設下，跟驗收偏移一樣強的殘留被看成乾淨的機率 ≤ 5%（而且回來後的時段數達到這個模型的最少段數）；不保證之後不偏，也不比模型本身更可信。
- 加強檢查沒開時多一句提醒（D1 已在畫面說明）。

---

## 3. 試算

### 3.1 讀法與統計把握（★ 第二輪 S2-M6 改寫，Rule 12）

- 「位置」＝`tep._TP_GAP`（試算時暫改模組常數）。`tep.generate` 的保時序情境：golden 取正常池 [0, 3000)，乾淨回歸段取 [3000+g, 3300+g)，殘留段取 [3300+2g, 3600+2g) 再注入偏移。**位置 100–1200 的 12 個乾淨段合起來只覆蓋 [3100, 4500)，約 1,400 列＝23 個窗**，彼此大量重疊，約只等於 4–5 段不重疊的資料；殘留段覆蓋 [3500, 6000)，也重疊。**種子只影響偏移注入，不影響乾淨段資料**——同一位置 5 個種子的乾淨段是同一份資料。每段 10 窗的 3 個位置（200／500／800）乾淨段合起來 [3200, 4400)＝20 個窗。
- 因此本版**不給二項上限**（第一輪的「12 個不同乾淨段、95% 上限約 22%」「6 個、39%」「58 組乾淨段 0 組代價」全部撤回）；若硬要算，以約 4–5 段有效樣本計，0 失敗的 95% 上限約 45–53%（5 段 45%、4 段 53%），等於沒有把握。
- 整段建模時基準段的持續告警 0 是**樣本內**數字（訓練列就是那 50 段）。
- 驗收紀錄與判定量在同一段（§2.4），所以下表的「標籤」欄是一致性展示，不是獨立驗證。

### 3.2 tep_tp：乾淨回歸 vs 殘留偏移（★★ 本版標籤依 Q-R7 重算；`designer3\agg3.out`、`agg3.json`）

判定**代碼**與第二版完全相同（Q-R7 只改標籤）；下表「沒看到（a/b，約 Y%）」＝`clean_low_power`，a/b＝驗收偏移段抓到／時段，Y＝代入 95% 下限後的漏看估計。

| 建模方式 | 每段窗數 | 位置 × 種子 | 真值乾淨段 | 真值殘留段 |
|---|---|---|---|---|
| 整段建模（有標準答案；3e） | 5 | 200／400／600／800／1000／1200 × 5（設計者） | 判定全部 clean。標籤：★★ 200、400、600 的 15 組**全部「沒看到持續偏移」**——14 組驗收 5/5（約 11%，這個模型要至少 8 段）、1 組 4/5（位置 400 種子 1，約 35%，要至少 21 段）；★ 1000（5 組）「沒看到…單一儀表就看得出來」（驗收 `spc_blind=False`）；800、1200（10 組）「沒看到…驗收時漏抓」 | 200／600／1000 全部 residual；400：4 組 residual、1 組 `XXX.X` residual＋recovered；800：drift_later 1（`...XX`）、residual＋recovered 1（`.XX..`）、無法判定 1（`.X.X.`）、clean 2（`..X.X`、`....X`，標「漏抓」）；1200：5 組 `.....`，標「漏抓」 |
| 同上（紅隊新位置） | 5 | 100／300／500／700／900／1100 × 2 | ★★ 12 組全部「沒看到持續偏移」（驗收 5/5，約 11%） | 全部 residual |
| 同上，邊界不對齊（資料前切 30／45 列） | 4 | 7 組 | ★★ 5 組「沒看到持續偏移」（4 組驗收 5/5、回來 4 段，約 14%；1 組 4/5，約 38%）、2 組（位置 1000）「單一儀表就看得出來」 | 全部 residual（1 組 recovered） |
| 整段建模 | 10 | 200／500／800 × 3 | **9 組全部「乾淨回來了」**（驗收 10/10 的 8 組：下限 74%、至少 4 段；9/10 的 1 組：下限 61%、至少 7 段；回來 10 段，漏看估計 0.1%／1.2%） | 全部 residual（1 組 recovered） |
| **前後各半（沒有標準答案；自家資料、Q-M1 的實際路徑）** | 5 | 100–1200 × 種子 0，另 200／600／1000 × 種子 1（紅隊 `nt_a/b/c`） | clean 14（全部標「能力未驗證」）、無法判定 1 | **residual 3**、無法判定 3、clean 9（標「能力未驗證」） |
| 前後各半 | 10 | 200／500／800 × 0（紅隊 `nt600`） | clean 3（能力未驗證） | residual（early_single，recovered）1、clean 2（能力未驗證） |
| 自動「穩定優先」短基準（畫面預設；驗收全部未過） | 5 | 6 × 5 | ★★「乾淨回來了」0（第二版 7）；「沒看到」9（5/5 約 11% 4 組、4/5 約 35% 3 組、3/5 約 61% 2 組）、「漏抓」11、residual＋recovered 5（`.XX..`，誤報）、無法判定 5 | residual 11、residual＋recovered 3、drift_later＋recovered 1、無法判定 1、clean 14（全部標「漏抓」） |
| 同上 | 10 | 3 × 3 | ★★「沒看到」3（驗收 8/10 2 組：回來 10 段約 5.3%、這個模型要至少 11 段；6/10 1 組：約 27%）（第二版這 3 組寫「乾淨回來了」）、「單一儀表」3、無法判定 3 | residual 6、residual＋recovered 3 |

- **所有試算中，真值殘留的段沒有一段被寫成「乾淨回來了」**（被判 clean 的殘留段全部標「漏抓」或「能力未驗證」）。這仍是一致性展示（§3.1），不是現場保證。
- ★★ **Q-R7 的代價（照實寫）**：示範資料每段 5 窗、驗收偏移段也只有 5 窗，所以**每段 5 窗的試算沒有任何一段寫「乾淨回來了」**（第二版有 15＋12＋5＋7＝39 組）；它們一律寫「沒看到持續偏移」並說明「驗收只量了 5 個時段、要至少 8 段」。使用者已知並接受（Q-R7：「示範資料每段 5 窗時多半只會顯示『沒看到持續偏移』，這是預期結果」）。只有每段 10 窗、驗收 9/10 以上的整段建模會寫「乾淨回來了」。
- 本版規則相對第一輪定稿的判定代碼變化：只有標記 recovered 的段（標籤改寫，代碼不變）；frequent_singles 與 H 在這些 5–10 窗的段上沒有觸發（段太短，§3.4 的理論成本才是主要依據）。
- 「沒有標準答案的路徑是本功能最弱的地方」維持：殘留段的健康度其實比乾淨段低（紅隊 `nt_a` g200：殘留約 0.70–0.74、乾淨約 0.80–0.93），但沒有越過告警門檻；這是偵測器在前後各半基準下的偵測力問題，不屬本設計範圍，也不能在判定規則裡「補救」（那等於另立一套告警）。
- 耗時：建模約 3 秒（整段）／12 秒（自動選段），`score_timeline` 約 9–10 秒（加強檢查開）；判定本身＜1 毫秒；★★ `min_windows_for_clean` 每個模型約 15 毫秒（區塊掃描＋快取，`calc3d.out`），每條時間線算一次。

### 3.3 synthetic（不需外部檔，測試一定會跑）

第一輪 `final\synth.py` 與第二輪 `rr2_stats` 重跑：模型預設設定下，6 個種子殘留段全部 `XXXXX` → residual；乾淨段種子 0 為 `X....` → 無法判定（single_in_reentry），種子 1–5 `.....` → clean。舊路徑 `build_and_save_model` **沒有驗收紀錄**，證據等級一律 `unverified`——所以 synthetic 只能鎖判定代碼，鎖不住「乾淨回來了」的分級（由 T-R8a 純單元與 T-R7 每段 10 窗負責）。`X....` 是種子 0 偶然出現的型態（第一窗健康度 0.815），不是規則保證。

### 3.4 理論窮舉（★ 第二版新增、★★ 本版補單窗 10%／20%；`designer2\enum2.out`、`designer3\calc3.out`；假設每窗獨立，NOT VERIFIED）

| 情境 | 第一輪定稿規則 | 本版規則 |
|---|---|---|
| 殘留 p＝0.5、n＝5 | clean 15.6%、residual 50.0%、drift_later 9.4%、無法判定 25.0% | clean 15.6%、residual 50.0%（early_single 12.5%）、drift_later 9.4%、無法判定 25.0% |
| 殘留 p＝0.5、n＝10 | clean 5.4%、residual 66.3%、drift_later 19.6% | clean 4.9%、residual 54.7%、drift_later 31.2%、frequent_singles 0.5% |
| 殘留 p＝0.3、n＝16 | clean 17.9% | clean 12.8%、frequent_singles 5.1% |
| 第 8 窗才發生的獨立偏移（之前正常期單窗超標率 2%／5%／10%） | 誤歸 residual 4.0%／9.7%／19.0% | 0.1%／0.6%／2.3% |
| 同上，回來第 1 窗有暫態（25%） | 26.5% | 0.5% |
| 真正乾淨、單窗超標率 5%、n＝10 | — | clean 88.7%、無法判定 9.1%（幾乎全是回歸期單次超標）、frequent_singles 0.0% |
| 真正乾淨、5%、n＝200（模擬 2 萬次，種子 0） | — | clean 56.1%、drift_later 37.6%、frequent_singles 0.0% |
| 真正乾淨、10%、n＝200 | — | clean 9.3%、drift_later 81.9%、frequent_singles 3.6% |
| ★★ 真正乾淨、10%、n＝10／20／50／100（`designer3\calc3.out`，模擬 2 萬次，種子 0） | — | frequent_singles 0.0%／0.4%／1.6%／3.3%；clean 76.2%／68.5%／51.1%／29.8%；drift_later 5.7%／14.1%／33.8%／57.3% |
| ★★ 真正乾淨、20%、n＝10／20／50／100／200 | — | frequent_singles 0.2%／2.8%／5.0%／1.7%／0.1%；clean 49.7%／32.4%／7.3%／0.4%／0%；drift_later 17.6%／38.6%／72.2%／86.9%／90.4%；residual 約 10%（回來前 2 段剛好連續誤報） |

- 最後幾列的 drift_later（與 20% 時約 10% 的 residual）來自**告警系統本身**的持續誤報（正常期偶然連續 2 段超標，同樣會開待辦），不是本設計新增的誤判；「較晚才確認」的文字本來就不寫原因（§11-5）。
- ★★ 單窗超標率高的模型：frequent_singles 只在中等長度（20–100 段）占幾個百分點；更長時主要是被持續誤報歸到「較晚才確認」——這些段**不會**被寫成「乾淨」，但也提醒使用者「較晚才確認」裡混有誤報（§11-5、§11-6）。
- ★★ 漏看估計表（含 Q-R7 的信賴下限）見 §2.4。

### 3.5 沒換過線的資料（不建模，訓練列＝真值正常段；第一輪 `designer\noswitch.json`）

| 資料 | 停機門檻 | 舊 `region` 標「乾淨回歸」 | 新規則找到的換線回來段 | 說明 |
|---|---|---|---|---|
| steel（15 分鐘一筆、只有 A、無中斷） | 30／240 | **351**／584 窗 | **0** | 只有一段（data_start） |
| ccpp（每小時一筆、只有 A） | 30 | — | — | 門檻衝突，整條線評不了分 |
| ccpp | 240 | **96**／159 | **0** | |
| steel_covert／ccpp_covert | 30／240 | 175／48 | 0 | 偏移在同一段內，由一般告警處理 |
| uci_gas_drift（產品欄＝氣體種類） | 240 | 12／67 | 5,667（≥ 2 窗可判定的 12 段） | ★ Q-R5：照系統規則；短段只計數（§8.1） |
| tep_fleet（兩台機台各 A→B→A→C→A） | 30 | 10 | 4（每台 2 段）；第二台第一段 A 因換機台不算 | |
| tep_tp／synthetic | 30 | 5 | 2（都是換產品） | |

- steel、ccpp 只有產品 A、時間完全等間隔，**結構上**就不會有回歸段。這兩條測試的用途是**防止舊 region 規則長回來**，不是「停機路徑在真實有缺口資料上正確」的證據；後者只靠手造資料（T-R3、T-R4）。
- UCI：依 Q-R5 照資料契約處理（換氣體即換產品）。**完成報告不得宣稱「UCI 上不標回歸段」**——它會標，只是幾乎都不足 2 個時段、只計數。本版 `first_run` 規則（第一次出現的氣體不算）會讓數字略少於 5,667，實作時重算並更新本表（NOT VERIFIED）。

---

## 4. 程式改動（函式級；最小改動，偵測器與 `health.py` 不動）

### 4.1 新檔 `src/health_index/deploy/reentry.py`（純函式，不讀檔、不讀設定）

```python
VERDICTS = ("clean", "residual", "drift_later", "insufficient")
REENTRY_CAUSES = ("product_change", "stop", "nonsteady")
LOW_EVIDENCE_WINDOWS = 5      # Q-R1：可判讀時段 < 5 → 橘字「時段太少，把握低」（顯示用常數，不是設定）
EARLY_SINGLE_HORIZON = 5      # 暫定：early_single 只在持續告警起點落在前 5 個可判讀時段內才成立
MAX_MISS_FOR_CLEAN = 0.05     # 暫定：「乾淨回來了」的保守漏看估計上限（Q-R7；與 TARGET_FPR 同為 5% 慣例，意義不同，不共用）
MIN_WINDOWS_CAP = 200         # ★★ min_windows_for_clean 的搜尋上限（超過＝None：不會寫「乾淨回來了」）
FREQUENT_SINGLES_P0 = 0.05    # ★★ 固定參考值（不是驗收保證的單窗超標率；§2.2-4），與 TARGET_FPR 同值、另設常數
FREQUENT_SINGLES_ALPHA = 0.01 # 暫定：單窗率 p0 時出現這麼多單次超標的機率 < 1% 就不說乾淨

def between_summary(frame, j: int | None, r: int) -> dict
    """j（前一個可評分列，None＝不存在）到 r（段起點）之間、只看與 r 同機台的列：
    {'products': [...依出現順序去重], 'modes': [...], 'max_gap_minutes': float | None}。stream 用 carry 累加器得到同格式（§4.6）。
    ★★ 沒有產品欄時 products 一律 []（§1.2）。"""

def boundary_causes(prev: dict | None, cur: dict, between: dict, *, seen_products: set, stop_gap_minutes: float) -> list[str]
    """§1.2 全表（含不算的代碼 data_start／machine_change／first_run）。prev／cur＝{'ts','product','machine'}；
    ★★ product 為 None（沒有產品欄）時 product_change、first_run 一律不成立。
    stop_gap_minutes 刻意沒有預設值（addendum ③：呼叫端一律傳本線有效值）。"""

def training_rows_ok(training_rows, n_rows: int) -> bool              # ★★ 只看訓練列：缺少／空／越界 → False（不看產品欄，GAP-10）
def judge(points: list[dict], *, k: int) -> dict                        # §2.2；m＝max(k, 2)
@functools.lru_cache
def max_singles(n: int) -> int                                          # §2.2-4（p0＝FREQUENT_SINGLES_P0）
def clean_miss(p: float, n: int, *, k: int) -> float                    # §2.4，DP
@functools.lru_cache
def min_windows_for_clean(hits: int, scored: int, k: int) -> int | None # ★★ §2.4：下限用 activation.fpr_lower95；區塊掃描
def evidence_of(acceptance: dict | None, *, activation_mode: str | None = None, k: int = 2) -> dict   # ★★ §2.4 鍵表
def grade(item: dict, evidence: dict) -> str | None                     # clean 的五級；其他判定回 None
def verdict_text(item: dict, evidence: dict, *, short: bool = False) -> str   # 唯一中文來源；★★ 進行中／資料到此為止只讀 item 的 open／at_data_end
def basis_text(item: dict, *, k: int, window: int) -> str               # 「根據」句（§8.1）

def reentries(points: list[dict], frame, segs, *, k: int, stop_gap_minutes: float, stop_gap_source: str | None,
              training_rows, evidence: dict, stream: bool = False) -> list[dict]
    """每個 reentry 段一筆：segment, start_row, end_row, start_ts, first_window_ts, unscored_minutes, causes,
    prev_products, product, prev_product, gap_minutes, prev_alarm, ★★ open（只有 stream）、at_data_end／data_end_ts（只有靜態）,
    stop_gap_minutes, stop_gap_source, ＋judge 的輸出＋grade／label／label_short（依 evidence）。
    training_rows_ok 為 False 時呼叫端不呼叫本函式（§1.2）。"""

def annotate_points(points: list[dict], items: list[dict]) -> None
    """★ 把判定寫進每個 point（畫圖只靠 point 自己的欄位，門檻 slider 重畫也保留，§4.5）：
    reentry（代碼）、reentry_zh（label_short）、reentry_mark（'start'／'period'／None）、reentry_mark_text（只在 start：
    「由 B 換回 A 17:00」）。不是回歸段的窗四個欄位都是 None。"""

def prev_alarm_of(points_of_prev_segment: list[dict]) -> bool          # §5.4
def episode_note(item: dict, episode: dict) -> dict | None              # §5.3
def watch(frame, segs, *, k: int, window: int, stop_gap_minutes: float, training_rows) -> dict | None   # §5.2；★★ training_rows_ok 為 False → None
```

- docstring 註明口徑關係：同一份 `persisted_alarm`，本模組不另定告警；`recovered` 的解除規則＝`episodes.incident_episodes`（監控定稿 §7.1：正常段解除、unavailable 不結束），**不是** `runner.alarm_episodes`（那邊遇 unavailable 就結束）——擇前者，因為使用者在待辦卡片上看到的「異常已解除」用的是它（Rule 7；`runner.alarm_episodes` 不改）。
- ★★ 信賴下限**直接 import `activation.fpr_lower95`**，不另寫 Clopper–Pearson（Rule 11；同一個公式只寫一處）。docstring 註明「該函式名字有 fpr，這裡用於偵測率；假設各時段獨立，驗收偏移段的時段彼此相連時下限偏樂觀」。
- 中文文字放在 deploy 層（與 `demo.stop_gap_conflict_message` 同一慣例），CSV 與畫面共用。

### 4.2 `deploy/demo.py`

- **`score_timeline`**：★ 新增關鍵字參數 `acceptance: dict | None = None, activation_mode: str | None = None`（預設＝`unverified`，保守：沒給就不會寫「乾淨回來了」）。在既有 `scope`、`codes`、`conflict`、`all_points` 之後：
  - 門檻衝突 → `reentry_unavailable="stop_gap_conflict"`；★★ `reentry.training_rows_ok(bundle.training_rows, len(ds.frame))` 為 False（只看訓練列缺少／空／越界；**不**沿用 `_timeline_scope` 的 `applicable is None` 判斷，因為沒有產品欄也會讓它是 None，GAP-10）→ `"no_training_rows"`；兩者 `reentries=[]`。
  - 否則 `evidence = reentry.evidence_of(acceptance, activation_mode=…, k=k)`，`items = reentry.reentries(all_points, ds.frame, segs, k=k, stop_gap_minutes=stop_gap, stop_gap_source=…, training_rows=…, evidence=evidence, stream=False)`（k＝`resolve_persistence_k(bundle, persistence_k)`），`reentry.annotate_points(all_points, items)`，顯示用 `points` 若是另一份 dict 也一併標（依 `start`）。
  - 回傳新增 ★ 三個鍵：`reentries`、`reentry_unavailable`（None 或代碼）、`reentry_evidence`（★★ `evidence_of` 的完整 dict：level、reason、hits、scored、recall_lower、min_windows、normal_single，畫面頂端橘字用）。統計數字由畫面從 `reentries` 算。
  - 批次 A2：移除 `region()` 與每窗 `region`；`gm`、`dm`、`golden_label` 只剩 region 在用 → 一併移除；`gt` 改 `_gt`（只刪因此變死的程式）。
- 呼叫端：`fleet.line_detail_data`、`demo_app._run`、`demo_app._dl_timeline` 傳**該模型紀錄**的 `acceptance` 與 `activation_mode`（用既有的模型紀錄查詢；查不到＝None＝unverified）；`ingest_incidents`、`replay_workspace._capture_legacy`、`tools/verify_workspace_load.py` 不傳。
- **`timeline_to_csv`**：`region` 欄改成 `segment, reentry, reentry_zh`（位置不變），★ 值直接讀 point 的 `segment`、`reentry`、`reentry_zh`（`.get`，缺就空白）——CSV 不自己產生文字（第二輪 R2-S6），也不需要 `evidence` 參數。
- **`timeline_disclosures`**：不改。
- **`_score_current`**（批次 C1）：燈號計算完全不動。★ 在 `extra.update(pending=…, evidence_time=…)` 之後呼叫 `_reentry_watch_safe(b, ds.frame, w, stop, extra)`：這個 helper **自己用 `try/except Exception` 包住** `reentry.watch`，失敗時只寫 `extra["reentry_watch_error"]=str(exc)`、不填 `reentry_watch`、**不往外拋**，所以外層 `except Exception: return None, None, "data_unavailable"` 永遠不會因為它觸發（第二輪 R2-M3：HEAD 上外層 try 會把例外吞成「資料不可得」，健康或告警的線會變灰）。`watch` 的條件：★★ 訓練列合法（`training_rows_ok`；不合法或停機門檻衝突 → None）、**資料最後一列**所在段是回歸段，且這段的★**完整窗數** < m（含 0；只用分段，不知道哪些窗會無法判讀，所以不叫「可判讀」）；回傳 `{since_ts, causes, prev_products, n_windows, m}`，`lamp_ts` 用已有的 `evidence_time`。
- ★ **`assets_overview`**：在既有 `a.update(pending=…, evidence_time=…)` 旁明寫 `a["reentry_watch"] = extra.get("reentry_watch")`、`a["reentry_watch_error"] = extra.get("reentry_watch_error")`（HEAD 只抄 pending／evidence_time／unavailable_reason／stop_gap_conflict，不寫就到不了首頁）。

### 4.3 `frontend/workbench.py`（產線明細與異常證據共用，不各寫一套）

```python
def reentry_block(tl: dict, *, fwer_on: bool | None = None, incidents: list | None = None,
                  monitor_status: dict | None = None, stream: bool = False, max_rows: int = 20) -> html.Div
def reentry_marks(fig, pts, *, x_of) -> None   # ★ 只讀 point 的 reentry_mark／reentry_mark_text；x_of 把窗對到 x
def point_colors(pts) -> list[str]             # 從 fleet.realtime_figure 抽出既有上色式（.get），兩頁共用
```
- ★ 證據等級讀 `tl["reentry_evidence"]`，不再另傳 `acceptance`（`score_timeline` 已用同一份算好標籤，畫面不得自己重分級）。
- ★ **缺欄位與「沒有資料」**（第二輪 R2-M5）：`'reentries' not in tl`（舊格式、假資料、A2 到 B 之間的 stream 線）→ 不顯示統計列與表格，只寫灰字「這份時間線沒有換線回來的判定資料。」**不得寫成「共 0 次」**；`reentries == []` 且沒有 `reentry_unavailable` 才寫「這段資料沒有換線回來的段落」。所有新參數都有預設值；`point_colors`、`reentry_marks`、hover 一律 `.get`。
- `incidents`、`monitor_status`：批次 A3 才用（§5.1）；A2 時不傳，表格沒有「待辦」欄。
- ★ 順手修一處同詞異義（Rule 3 允許的最小文字修改，第二輪 R2-S2）：驗收區「段外資料」標籤的「含換線後乾淨回來的段」改為「含換產品之後的已確認正常資料」；加強檢查說明裡「換線乾淨回來的時段」改為「換線後真值正常的時段」——避免同一頁出現兩種「乾淨回來」（前者是真值正常資料、且不含只因停機的回歸）。

### 4.4 `frontend/fleet.py`

- `line_detail_data`：呼叫 `score_timeline` 時傳模型紀錄的 `acceptance`、`activation_mode`；`realtime` 照既有 `for key in (...)` 迴圈多帶 `reentries`、`reentry_unavailable`、`reentry_evidence`。顯示抽樣 `max_windows=60` 不改。
- `realtime_figure`：上色改用 `wb.point_colors`（結果相同）；hover 的 `customdata[0]` 由 `region` 改為 `p.get("reentry_zh") or ""`；★ 回歸段起點**取代**該處 P0-8 的段落虛線（同一個 x 只畫一條：實線＋標註「由 B 換回 A 17:00」），不另加（第二輪 R2-S10；既有 `test_realtime_figure_marks_segment_breaks_without_changing_traces` 的假點沒有 `reentry_mark`，仍是 1 條虛線，不受影響）；回歸期用 `add_vrect` 淡灰底。只加形狀，不改 trace 陣列。起點窗不在顯示中的回歸段不畫，圖下註明「圖上只畫部分時段，請以上方表格為準」。監控定稿 §9.2 的換模型／改門檻垂直線若剛好與起點同一個 x，合併成一條、兩個標註。
- `_realtime_view(rt, *, fwer_on=None, incidents=None, monitor_status=None)`：★ 新參數一律有預設值的關鍵字參數（既有測試以單一參數呼叫）。在 `timeline_notes` 之後放 `wb.reentry_block(rt, …)`。
- `detail_panel` 的 `workspace_view` 分支（D6 套用線）：固定加灰字（§8.6），不顯示判定。

### 4.5 `frontend/demo_app.py`（異常證據）

- 刪 `_REGION_COLOR`、`_REGION_ZH`。`_timeline_fig(pts, threshold)`：★ **簽名不變**；點的顏色改 `wb.point_colors(pts)`；hover 第三欄改 `p.get("reentry_zh") or ""`；呼叫 `wb.reentry_marks(fig, pts, x_of=時間戳)`——只讀 point 自己的欄位，所以 `_recolor`（門檻 slider）只拿 `tl-store` 的 `pts` 重畫時，起點直線與回歸期底色**天然保留**；`tl-store` 格式不改（不改成 dict，避免撞到 `_recolor`／`_dl_timeline` 用 `isinstance(..., dict)`／`binding_id` 判斷工作區的分支；第二輪 R2-M4 擇 (a)）。
- `_LEGEND`：改為「● 綠＝未超標、黃＝單次超標、紅＝持續告警、灰＝無法判讀；直線＝換線回來的起點、淡灰底＝回來後前 2 個時段（判定看上方表格）」。
- `_run`：呼叫 `score_timeline` 時傳所選模型紀錄的 `acceptance`、`activation_mode`（待啟用的候選模型也一樣；查不到＝None）；時間線狀態文字下方放 `wb.reentry_block(tl)`。
- `_dl_timeline`：傳同樣的 `acceptance`、`activation_mode`；匯出說明加 §8.5 那句。
- workspace 線的封存證據：顯示與產線頁相同的灰字（§8.6）。

### 4.6 接監控定稿（批次 B；監控批次 2、3、4、6 完成之後）
★（P1-6 B 實作）實際欄位與累加器寫法見 `docs/handoff/specs/P1-6-B.md`；與本節不同處列在該規格 §1.3。

- **stream（批次 6 的 `monitor.tail_segments`）**：carry 加累加器 `between`（★ 依機台分開：`{machine: {'products','modes','last_ts','max_gap_minutes'}}`；舊 carry 沒有此鍵＝空）與 `seen_products`（本資料流鏈出現過的可評分產品，依機台）。每來一列：更新該機台的 `last_ts`／相鄰時間差最大值，不適用的列再累加產品、模式；★ **每一個可評分列**處理完都清空該機台的 `between`（與靜態版 `between_summary(frame, j, r)` 的 j＝前一個可評分列一致；第二輪 R2-S5：只在段起點清空會把前一段 A 段內未達門檻的缺口累進 `gap_minutes`）。遇到可評分列且是段起點時，呼叫 `reentry.boundary_causes(carry 的上一個可評分列, 該列, between[該機台], seen_products=…, …)`。每段分數 body 加 `segment_causes`、`prev_products`、`gap_minutes`、★ `stop_gap_minutes`／`stop_gap_source`（**當時**的門檻；表格顯示當時的值，第二輪 S2-S4）。建模資料與即時資料流不重疊 → baseline 一律 False。累加器跨 epoch、跨資料流照監控定稿 §6.3 的 carry 承接規則複製。
- **`monitor.line_view`**：回傳加 `reentries`（用已存分數與每段的 `segment_causes` 重算 `judge`；`prev_alarm` 由前一段已存分數以 `prev_alarm_of` 得；證據等級用回歸期第一個可判讀時段所屬 epoch 的模型驗收紀錄）與 `reentry_evidence`，並對回傳的分數呼叫 `annotate_points`。產線明細與證據頁讀它，三處一致（監控定稿 C1）。本設計之前存的分數沒有 `segment_causes` → 該段「未判定：這段是功能上線前評的，沒有記錄換線原因」，不回填。
- **static（批次 3 的 static 模式）**：`all_points` 轉存分數時，用 `tl['reentries']` 依段號補 `segment_causes`（只有回歸段有；其他段空）。
- **待辦加註（批次 2 的 `incident_episodes`／`upsert_episode`）**：§5.3。`Incident` 加欄位 `reentry: dict | None = None`（有預設，舊檔相容，監控定稿 §7.6 慣例）。

### 4.7 ★ `deploy/replay_workspace.py::_capture_legacy`（批次 A1）

它用 `**point` 原樣封存 `score_timeline` 的每個 point（比照已有的 `'region': 'unknown'`）。A1 之後 point 會帶 `reentry*` 欄位，封存的不可改報告就會帶上判定，與 §8.6「D6 不判定」矛盾（第二輪 R2-S3）。→ 封存前剔除 `reentry`、`reentry_zh`、`reentry_mark`、`reentry_mark_text`；`test_capture_legacy_keeps_timeline_segments` 加斷言（T-R6c）。

### 4.8 ★ 示範 API 的揭露（批次 D；Q-R4 保留）

- `src/health_index/api/schemas.py`：`is_reentry`、`reentry_campaigns` 兩類欄位加 `Field(description=…)`：「舊規則：只看產品代號（產品＝A 且前一段不是 A），不看停機、機台與計算結果；與新版產線頁『換線回來的那一段』判定不同，只供示範。」（只動這兩類欄位的說明，不改回傳值與端點。）
- `health.detect_reentry_campaigns` 列**待清理**（API 仍在用；docstring 已承認抓不到維修型回歸）。

---

## 5. 與待辦、首頁燈號的關係

| 判定 | 一定伴隨的既有事件 | 本設計的處理 |
|---|---|---|
| 還留著偏移／較晚才確認 | 段內有持續告警 → 自動監控依監控定稿 §7.1 開**一件**待辦 | 不另開；只在該段第一個持續異常期間那件加註（§5.3） |
| 無法判定 | 沒有持續告警 → 不開案 | 只在產線頁揭露（與既有 `unconfirmed_segments`、第四步 Q3 同口徑） |
| 乾淨／沒看到持續偏移 | 無 | 無 |

### 5.1 「待辦」欄查真的待辦（批次 A3）

對 residual／drift_later 的段，取 `episode_note` 選中的同一個期間——**該段第一個持續異常期間的 `[start_ts, last_seen_ts]`**（★ 第二輪 R2-S4：第一輪寫「起點到段尾」，會同時對到同段第 20 窗另起的那一件，可能顯示後者的狀態）。在 `incidents` 裡找：同一條線（`policy.same_line`）、`kind="process"`、資料期間與上述區間有交集——**與 `IncidentStore.upsert_episode` 的候選條件同一個判斷**；批次 2 若已寫成獨立函式就直接用，否則本批抽成 `events.episode_overlaps(it, line, kind, start_ts, end_ts)`（行為不變，監控 I1–I5 照綠）。對到多件取**最早**那件（與 upsert「併入最早一件」一致）。顯示：
- 找到：「待辦 #INC-0012（待認領／處理中／已結案／異常已解除，請確認後結案）」。已結案或 `signal="cleared"` 時那一列寫「（已於 10:05 解除／已結案）」。
- 找不到：「尚未開待辦（自動監控上次執行：10/08 10:05）」；從未執行寫「尚未開待辦（自動監控還沒有執行過）」；storage 擋寫時沿用監控線狀態的白話原因。**絕不寫「已開待辦」除非真的查到。**

### 5.2 首頁燈號與「換線回來觀察中」

- 燈號＝最後一個可評分窗是否持續告警（P0-9、2026-10-06 裁決），**不改**。
- `reentry.watch` 看**資料最後一列**所在段（剛換回 A、還沒有完整時段時，燈號窗仍停在換線前的 A；第一輪紅隊 `rt_ops\home_gap.py`）。文字（★ 用「完整時段」，與產線頁的「可判讀時段」區分）：
  - 0 窗：「換線回來觀察中：由 B 換回 A（09:00 起），還沒有完整時段；燈號仍是換線前（08:00）的結果。」
  - 1 窗：「換線回來觀察中：由 B 換回 A（09:00 起），已有 1 個完整時段，至少 2 段才能判定。」
  - 完整窗數已達 2 但其中有無法判讀的：觀察提示消失，產線頁判定仍是「無法判定（不到 2 個可判讀時段）」——★ 已知差異，寫在說明與 §11。
  - `reentry_watch_error` 有值：該線小字灰色「（換線回來觀察提示暫時無法計算）」，燈號照常。
- ★ **static 線（批次 C1）** 經 `_score_current`／`assets_overview`；**stream 線（批次 C2）** 由 `monitor.status` 的線狀態給同樣的 `reentry_watch`（carry 的目前段起點、原因、本段已評窗數）——監控定稿 M22 規定 stream 線首頁燈號讀已存分數、不呼叫 `_score_current`，所以 C1 照不到 stream 線，C2 要等 B 把原因放進 carry（第二輪 R2-M2）。
- 已知限制（既有行為，不在本設計改）：正在做 B（不適用產品）時，燈號同樣是換線前 A 的結果，首頁沒有提示（§11）。

### 5.3 待辦加註（開案時寫一次，之後不改；批次 B）

- 只在 `upsert_episode` 回傳 `created` 的那一次寫 `Incident.reentry`；`merged`／`unchanged` 不改它、不留歷程（不影響 D-19 的冪等與去重鍵）。
- 只加在**該回歸段第一個持續異常期間**（`episode_note`：期間起點落在這一段，且是這段第一串持續告警）；★ drift_later 且起點 ≥ `EARLY_SINGLE_HORIZON`（第 5 個可判讀時段之後）**不加**（第二輪 S2-M3：避免幾週後的異常被加註「發生在換線回來的那一段」）。同段之後的期間不加。
- 內容 `{verdict, reason, since_ts, causes, prev_products, onset_index, confirm_index, stop_gap_minutes, stop_gap_source, prev_alarm}`。
- 開案當下判定就已定案：持續告警那串一出現，residual／drift_later 只取決於它之前的窗。`recovered` 不寫進加註（開案時一定還沒解除；解除由待辦自己的 `signal` 呈現）。
- 卡片文字見 §8.3；之前已開的待辦不回填。D6 套用線不加註（§8.6）。

### 5.4 換線前已經有異常（★ 第二輪 S2-S1 修訂）

`prev_alarm`＝前一個可評分段（j 所在段）的最後一串持續告警**到該段結束都沒有解除**（解除規則同 §2.2 `recovered`；結尾 `XXXU`、`XXX` 成立，`XX.` 不成立）。成立時，表格與待辦加註改寫「換線前做 **C**（前一段的實際產品）時已經有持續異常（待辦 #N，若查得到），換線回來後仍在，不一定是換線造成的」，並拿掉「先查復歸程序」那句。
- 紅隊舉的 `XXX.X` 結尾：依待辦同一條規則，第 4 段已解除、第 5 段是新的單次超標，**不成立**——這裡擇「與待辦口徑一致」，不採紅隊對這一例的期待（Rule 7）；文字照常建議查復歸程序，前一段的單次超標在「根據」句註記「換線前最後一段單次超標」。

---

## 6. `region` 標籤盤點與修法

### 6.1 現有用途（HEAD 3470448；兩輪紅隊逐處核對）

| 位置 | 用途 |
|---|---|
| `demo.score_timeline` 內 `region()` | 每窗：全在真值正常段→golden；含真值偏移→drift；產品＝第一個正常列的產品→**clean_reentry**；否則 other |
| `demo_app._timeline_fig` | 點的顏色（`_REGION_COLOR`）、hover「黃金基準／乾淨回歸／殘留飄移／換產品」 |
| `fleet.realtime_figure` | hover「區段 clean_reentry」（英文代碼原樣） |
| `demo.timeline_to_csv` | `region` 欄 |
| `replay_workspace._capture_legacy` | 存成 `'region': 'unknown'`（封存報告，畫面不讀）——不動；★ 另剔除 `reentry*`（§4.7） |
| 測試：`test_demo`（5 處）、`test_fleet`、`test_y_quality` 用 `p["region"]` 依真值分組；`test_p2_backend` 斷言 CSV 表頭含 `region`；`test_workbench_ui`、`test_monitoring_safety`、`test_storage_safety`、`test_navigation_ui` 的假資料帶 `region=` | |
| `acceptance` 的 `includes_clean_reentry` | 驗收揭露（驗收允許用真值；用 `segments<0` 判斷，不受 region 移除影響）——不改；它沒把停機算進去，**待清理** |
| ★ 文件 | `docs/guides/deploy_guide.md` 範例註解「region: golden/clean_reentry/drift/other」；`docs/design/data_model_lifecycle.md` 已知缺陷兩處（「同基準產品的其他段可能命名 clean_reentry」「無漂移標籤被補為 False 後可能顯示乾淨回歸」） |

### 6.2 修法（擇「移除」，不擇「修正 region」）

- 移除 `region()` 與每窗 `region`；畫面、CSV 改用 `reentry`。不採「把 region 改成要求真的換過線」：仍是用標準答案上色，與 P1-6「由計算結果判定」、報告 A3-A2「結果頁不用標準答案上色」衝突（Rule 7）。
- 測試：新增 ★★ `tests/truth.py::truth_label(gt, frame, start, end)`（只給測試用；GAP-11：舊簽名 `(gt, start, end)` 產生不了 `clean_reentry`，因為那一組要靠產品欄）。內容**原樣搬** HEAD `score_timeline` 內 `region()` 的四分組邏輯：`gm[s:e].all()` → golden；`dm[s:e].any()` → drift；`frame[GRADE_LABEL][s] == 第一個 golden 列的產品` → clean_reentry；否則 other（`gm`／`dm` 由 `gt.golden_mask`／`gt.drift_mask` 轉 bool 陣列，沒有 drift_mask 視為全 False，與 HEAD 相同）。docstring 寫明：「clean_reentry 在這裡是**測試用的真值分組**（同產品、非 golden、非偏移），不是畫面上的換線回來判定，也不檢查有沒有真的換過線。」把 7 處 `p["region"]` 換成 `truth_label(gt, ds.frame, p["start"], p["end"])`：測試端用同一組 kwargs 呼叫 `registry.build(name, …)` 取得 `(ds, gt)`（該測試已用的 seed／drift_strength 照抄），斷言內容不變、不得藉機放寬；`test_p2_backend` 的 CSV 表頭斷言改新欄位；假資料的 `region=` 鍵可留（不影響）。
- 文件：`deploy_guide` 範例註解改「segment／reentry（換線回來判定）」；`data_model_lifecycle` 兩處已知缺陷改為「已於 P1-6 修正：畫面與 CSV 不再用 region，改用計算出的換線回來判定（見新小節）」，並加小節（§7.3）。

---

## 7. D7：舊畫面 :8050 退場（Q-R4：示範 API 保留）

### 7.1 盤點與決定

| 項目 | 決定 | 理由 |
|---|---|---|
| `frontend/app.py`（:8050） | **刪除** | 使用者裁決 D7。紅隊在 git archive 副本實測：刪除後收集剛好少 22 條、沒有任何 import 錯誤；repo、`.claude`、`.codex`、pyproject 都沒有其他引用 |
| `tests/test_frontend.py`（22 條） | **刪除**，逐條去向見 §7.4 | 測的就是 app.py |
| `frontend/__init__.py` docstring | ★ 改寫（原文「經 REST 取後端 /analyze 結果並視覺化」描述的是 app.py） | 第二輪 R2-S1 |
| `src/health_index/api/`（FastAPI :8000）、`tests/test_api.py`、pyproject 的 fastapi／uvicorn／httpx | **保留**（Q-R4） | 文件寫明「讀不到產線、模型、工作區，只是示範用」；★ 並揭露舊換線規則（§7.2） |
| `health.detect_reentry_campaigns` | 不動，列待清理 | API 仍在用 |

### 7.2 ★ 保留 API 帶來的衝突（第二輪 R2-M7；Rule 7 攤開）

`/analyze` 回傳的 `reentry_campaigns`／`is_reentry`，以及 `/fwer`、`/yhealth`、`/yhealth_index`、`/contribution` 的 `is_reentry`，都呼叫 `health.detect_reentry_campaigns`——規則是「產品＝A 且前一段不是 A」，不看停機、不看機台，正是 D7 裁決點名要淘汰的「只看產品代號貼標籤」。依 Q-R4 保留 API，本設計擇「保留＋明確標示」：deploy_guide §2.7、`api/schemas.py` 欄位說明（§4.8）、startup_manual 都寫明「API 的換線回來欄位是舊規則、與產線頁判定不同、只供示範」。★★ 使用者已裁決 Q-R6：**保留這兩類欄位，標明「舊規則、僅示範」**（API 說明、欄位說明、部署指南）；不拿掉、不改回傳值。

### 7.3 文件

| 文件 | 改法 |
|---|---|
| `docs/guides/startup_manual.md` | 改成短頁：「舊 :8050 畫面已於 2026-10 退場；啟動請見部署指南。示範 API（:8000）仍可依部署指南 §2.7 單獨啟動，只是示範用，讀不到產線、模型、工作區；它的換線回來欄位是舊規則。」保留示範資料 A→B→A→C→A 在新版產線頁怎麼看的一小段；★「暫無承接」清單（§7.4 第三類：RBC 的 SPC 越界標記圖、單變數 3σ 管制圖、子分數三層圖、bootstrap 誤差帶、Ŷ／Y 子圖、FWER 圖），寫明 P1-8 完成前不要拿新版做「單一儀表管制圖看不出來」的教育訓練或簡報 |
| `docs/guides/deploy_guide.md` §2.7 | 保留；加「舊版 :8050 畫面已移除（D7）；此 API 讀不到產線、模型、工作區，只是示範用；`is_reentry`／`reentry_campaigns` 是舊的只看產品代號規則，與產線頁判定不同」；★ 範例註解 region 那行改（§6.2） |
| `docs/guides/README.md` | 啟動手冊那一列改「舊畫面已退場（見部署指南）」 |
| `docs/design/functional_design.md` §1、§2 | 架構圖刪 `frontend/app.py`，註明 2026-10 隨 D7 移除；`api/` 保留並註明示範用 |
| ★ `docs/design/requirements_spec.md` | FR-10（Dash 前端：T²/SPE/GSI、Ŷ vs Y、RBC 肇因、漂移嚴重度帶）標「部分隨 D7 退場：新版產線頁／異常證據頁承接健康趨勢與 RBC 排行；SPC 標記圖、單變數管制圖、子分數圖、誤差帶暫無承接（P1-8）」；FR-9 註明保留、示範用 |
| `README.md:49` | 不改（新版仍不必啟動 FastAPI，敘述正確） |
| `tools/build_docs_index.py` | startup_manual 的說明改「舊畫面已退場」，重產 `docs/index.html` |
| `docs/design/data_model_lifecycle.md` | 加「換線回來段判定」小節（定義、規則、證據分級、★★ 偵測率信賴下限與「最少時段數」、三個未驗證假設、與待辦關係、限制）；★ 兩處 region 已知缺陷改「已於 P1-6 修正」（§6.2） |
| 操作手冊 `docs/operator_manual.html` | 產線頁說明加「換線回來的那一段」判讀（§8 文字） |
| `architecture_mindmap.html`、`development_plan.md`、devlog、audits | 不改（歷史快照） |

### 7.4 ★ `tests/test_frontend.py` 22 條逐條去向（第二輪 R2-M6；commit 訊息附此表，不寫「意圖都已承接」）

「承接」欄只寫**已核對存在**的測試名。★★ 規則（GAP-5）：**資料層仍存在的意圖**（子分數與 L2 鑑別、SPE／T² 的上限、Ŷ 與 Y 對照）找不到逐條對應的測試時，批次 D **必須在新測試檔補寫**（T-R27，對 `score_timeline` 或 `window_detail` 斷言），**不得**只改列第三類；只有功能隨舊畫面消失的（圖本身、版面、app.py 專屬的 client 防呆）才列「隨舊畫面退場」或「暫無承接」。本版設計者已讀兩邊測試內容核對 #3、#4、#9、#17（下表標「本版已讀」）；批次 D 實作者仍要逐條再讀一次確認。

| # | 舊測試 | 類別 | 承接 |
|---|---|---|---|
| 1 | `test_fetch_analysis_via_client` | 端點層由 test_api 覆蓋 | `test_api::test_analyze_chain_through_http`（紅隊已核） |
| 2 | `test_health_figure_renders_alarm_discrimination` | 新版承接 | `test_fleet::test_realtime_figure_colors_by_alarm`、T-R14 |
| 3 | `test_subscore_figure_has_three_layers` | ★★ 資料層：**本批補寫** | 本版已讀：舊測試鎖「三層子分數名稱」；`score_timeline` 每個 point 有 `subscores`（`{k: round(v,3) for k, v in s.subscores.items()}`，鍵＝`health.subscores` 的 L1／L2／L4），但 `test_demo::test_score_timeline_carries_mspc_metrics` 只斷言 T²／SPE／GSI，**沒有斷言子分數三層** → T-R27(a)。三層子分數**圖**隨舊畫面退場 |
| 4 | `test_subscore_figure_discriminates_drift` | ★★ 資料層：**本批補寫** | 本版已讀：WHY 是「偏移段的 L2（製程關係偏移）子分數低於 golden，鎖住子分數接錯或 L2／L4 互換」。第二版對到的 `test_realtime_reflects_health_discrimination` 測的是健康度、不是 L2 子分數，**不算承接**（GAP-5）；`test_health.py` 是偵測器層、不經 `score_timeline` → T-R27(a) |
| 5 | `test_fetch_handles_none_inputs` | 隨舊畫面退場 | app.py 專屬的 client 防呆 |
| 6 | `test_analyze_returns_monitored_variables` | 端點層由 test_api 覆蓋 | `test_api::test_analyze_chain_through_http`（紅隊已核 variables） |
| 7 | `test_fetch_analysis_raises_on_backend_error` | 端點層由 test_api 覆蓋 | `test_api::test_analyze_unknown_dataset_404`（紅隊已核 404；client 拋例外的部分隨舊畫面退場） |
| 8 | `test_create_app_layout_has_controls_and_graphs` | 隨舊畫面退場 | 新版版面由 `test_navigation_ui`、`test_direct_ui_startup` 測 |
| 9 | `test_timeline_figure_has_spe_t2_and_limit` | 部分：資料層（★★ 本版已讀） | `test_demo::test_window_detail_surfaces_gsi_rbc_pvalues` 斷言 `window_detail` 的 `mspc` 有 `T2_limit`、`SPE_limit`、偏移窗 `SPE_exceed_frac > 0.3`；端點 `test_api::test_timeline_spe_exceeds_limit_in_drift_not_golden`。舊測試另鎖「上限接錯會被抓」：新版只鎖偏移窗越限多，**沒鎖正常窗越限少**（上限被接成 0 也會過）→ T-R27(b) 補一條；圖隨舊畫面退場 |
| 10 | `test_contribution_figure_ranks_and_marks_spc` | 暫無承接（第三類） | RBC 排行在新版 `test_demo::test_window_detail_surfaces_gsi_rbc_pvalues`；**依 SPC 越界率標記**沒有承接 |
| 11 | `test_contribution_figure_selects_campaign` | 隨舊畫面退場 | |
| 12 | `test_layout_has_timeline_and_contribution_graphs` | 隨舊畫面退場 | |
| 13 | `test_spc_figure_single_var_has_3sigma_band` | 暫無承接（第三類，P1-8） | 端點 `test_api::test_series_shape_and_spc_blind_on_drift` 仍在 |
| 14 | `test_spc_figure_all_overlays_ten_vars` | 暫無承接（第三類，P1-8） | |
| 15 | `test_layout_has_spc_graph` | 隨舊畫面退場 | |
| 16 | `test_health_figure_has_uncertainty_error_bars` | 暫無承接（第三類） | 端點 `test_api::test_analyze_health_band_brackets_point` 仍在 |
| 17 | `test_softsensor_figure_has_yhat_y_and_band` | 部分：資料層（★★ 本版已讀） | `test_demo::test_score_timeline_carries_yhat_vs_actual_y` 斷言 point 有 `yhat_mean`、`yhat_band`、`y_actual_mean` 且部分窗有實際 Y（對應舊測試的 Ŷ 線、實際 Y、可信帶）；Ŷ 偏離 Y 的鑑別與「延遲對齊 0 步」由端點 `test_api::test_softsensor_yhat_deviates_from_y_in_drift`（`y_delay_steps == 0`）承接——`deploy/demo.py` 沒有延遲對齊欄位，這一項隨舊畫面只剩端點層；Ŷ／Y 子圖暫無承接 |
| 18 | `test_layout_has_softsensor_graph` | 隨舊畫面退場 | |
| 19 | `test_yhealth_figure_unavailable_on_synthetic` | 端點層由 test_api 覆蓋 | `test_api::test_yhealth_synthetic_unavailable` |
| 20 | `test_layout_has_yhealth_graph` | 隨舊畫面退場 | |
| 21 | `test_fwer_figure_discriminates_alarm` | 部分：端點層 | `test_api::test_fwer_endpoint_synthetic_discriminates`；FWER 圖暫無承接 |
| 22 | `test_layout_has_fwer_graph` | 隨舊畫面退場 | |

### 7.5 舊畫面上值得搬的白話說明

| 舊文字 | 搬到 |
|---|---|
| 「* ＝換產品後回歸段」、C0／C2／C4 對照 | `reentry_block` 說明＋操作手冊範例（不用 C 編號、不提示範答案） |
| 情境（A → B → 回 A；每支儀表都在規格內但關係變了） | `reentry_block` 開頭 |
| 名詞：回歸段、隱性飄移、單變數 SPC／3σ | `reentry_block` 的「名詞說明」折疊區 |
| ⑤ 單一儀表管制圖示範 | 不搬（P1-8 範圍）；startup_manual 註明暫無承接 |

---

## 8. 畫面文字草稿（白話）

### 8.1 產線明細與異常證據共用區塊「換線回來的那一段」

**開頭說明（灰字）**
> 同一條線改做別的產品、或停機之後，再回來做之前做過的產品的那一段，最容易藏著「每支儀表都在規格內、但儀表之間關係變了」的偏移。系統自動找出這些段落，並只用告警的同一套規則看回來後前 2 個時段與整段的結果。判定只看計算結果，不看產品代號，也不看示範資料的標準答案。

**依模型狀況的提醒（橘字，條件成立才出現；依驗收失敗項目各寫一句）**
- 抓偏移能力未驗證（`unverified`）：「這個模型沒有用已知偏移驗證過抓偏移的能力（例如用自家資料建模），所以這裡只會說『沒看到持續偏移』，不會說『乾淨』。」★★ `reason="legacy_schema"` 時改寫：「這個模型是舊版驗收，沒有記錄偵測率是用幾個時段量得，視同未驗證，所以這裡只會說『沒看到持續偏移』。重新驗收後才可能寫『乾淨回來了』。」
- 漏抓已知偏移（`missed`）：「這個模型驗收時漏抓已知偏移，『沒看到持續偏移』不代表乾淨。」
- 單一儀表就看得出來（`not_hidden`）：「驗收用的偏移單一儀表就看得出來，沒驗證到隱性偏移。」
- ★★ 偵測率的證據有限（`verified` 且 `min_windows` 是 None 或 > 2）：「這個模型驗收時，已知偏移那段只量了 5 個時段（5 個都抓到）。量的時段少，保守地說偵測率只能確定在 55% 以上，所以回來後要**至少 8 個時段**都沒有持續告警，才會寫『乾淨回來了』；不到 8 段時寫『沒看到持續偏移』。」（數字全部由 `evidence_of` 帶：scored、hits、recall_lower、min_windows；None 時最後一句改「再多時段也不會寫『乾淨回來了』，要重新驗收、量更多時段」）
- 誤報偏高（`fpr` 類 blocker）：「這個模型在正常期的誤報有證據偏高，『還留著偏移』可能是誤報。」
- 加強檢查未開：「這個模型的加強檢查沒有開，『每支儀表都正常、只有儀表之間關係走樣』的偏移多半抓不到。」
- 效能未驗證啟用（Q-M1）：與 `unverified` 同一句，另加首頁同款「效能未驗證」標示。
- ★ 沒有訓練列：§1.2 的文字（不顯示統計列與表格）。★★ 沒有產品欄但有訓練列：照常顯示（只會有停機、維修造成的回歸段）。
- 停機門檻衝突：不顯示本區塊，沿用 stopgap 衝突訊息與按鈕。
- ★ 時間線沒有判定資料：「這份時間線沒有換線回來的判定資料。」（不寫 0 次）

**統計列**（★★ 依標籤分開計數；收合的段寫在括號內）
> 共 48 次換線回來：乾淨回來了 1、沒看到持續偏移 1、還留著偏移 1、回來時有偏移、告警已解除 1、較晚才確認偏移 0、較晚才確認、告警已解除 0、無法判定 44（其中 30 次只因停機、回來後不到 2 個時段就又中斷，未逐筆列出）。

★★ 收合規則（Q-R2 原文＋主代理裁定，GAP-4）：**只有**判定 `insufficient(too_short)` **且原因只有 `stop`** 的回歸段收進括號計數、不逐筆列；原因含 `product_change` 或 `nonsteady` 的 too_short 段**照常逐筆列**（每筆仍寫「根據幾個時段」，Q-R1）。逐筆的表格最多 20 筆（新到舊），超過時寫「另有 N 筆較早的紀錄，請匯出 CSV 查看」——UCI 這類大量換產品短段就靠這個截斷（§11-9）。CSV 仍逐窗帶完整代碼。
★★ 「回來時有偏移、告警已解除」＝residual＋recovered；「較晚才確認、告警已解除」＝drift_later＋recovered（GAP-8）；兩者都不併入沒有 recovered 的那一格。

**表格**（新到舊，最多 20 筆；A3 起才有「待辦」欄）。範例假設這條線的模型驗收時偏移段 5 個時段全部抓到（至少 8 段才寫「乾淨回來了」）：

| 回來的時間 | 之前發生什麼 | 判定 | 根據 | 待辦 |
|---|---|---|---|---|
| 01/03 17:00 起（第一個完整時段 17:23 起；17:00–17:22 不足一個時段、未評分） | 由 C 換回 A | 🔴 還留著偏移 | 根據 5 個時段：回來後第 1 段就超標，第 2 段確認持續（17:23–19:22） | 待辦 #INC-0012（處理中） |
| 01/03 07:00 起 | 由 B 換回 A | 🟢 乾淨回來了 | 根據 9 個時段：回來後前 2 段與整段都沒有持續告警 | — |
| 01/02 21:00 起 | 由 B 換回 A | 沒看到持續偏移 | 根據 4 個時段 **時段太少，把握低**（橘）：回來後前 2 段與整段都沒有持續告警；這個模型驗收時 5 個時段抓到 5 個，保守估計偵測率至少 55%，用這個數字估算，跟驗收偏移一樣強的殘留約 14% 會看起來像這樣，所以不能說乾淨（這個模型要至少 8 個時段） | — |
| 01/02 15:00 起 | 由 B 換回 A | 無法判定 | 根據 1 個時段 **時段太少，把握低**（橘）：回來後不到 2 個時段就又換產品 | — |
| 01/02 09:00 起 | 資料中斷 3 小時（停機或資料沒收到；本線停機門檻 240 分鐘） | 🟠 回來時有持續偏移，第 4 段起告警已解除（偏移不一定已消失） | 根據 8 個時段：回來後第 1 段超標、第 2 段確認持續，第 4 段起未再超標 | 待辦 #INC-0010（異常已解除，請確認後結案） |

★ 可判讀時段**少於 5**（4 段以下）時，「根據 N 個時段」後加橘字「時段太少，把握低」（Q-R1，不論判定）；★★ 5 段起不加（GAP-7：第二版範例把 5 段寫成有橘字，錯）。

其他「根據」句型（全部只寫事實；全部由 `verdict_text`／`basis_text` 產生）：
- residual（early_single）：「回來第 1 段單次超標，第 4 段起連續超標、第 5 段確認持續。」
- drift_later：「回來後前 2 段沒有超標，第 4 段起超標、第 5 段確認持續（回來約 4 小時後）；無法判斷是否與換線有關。換線復歸程序與當下設備都要查。」★ 回歸期有單次超標但持續告警在第 5 段之後才開始：「回來第 1 段單次超標；第 9 段起才確認持續（回來約 9 小時後），相隔較久，無法判斷是否與換線有關。」
- ★★ drift_later＋recovered（GAP-8）：標籤「回來後較晚才確認偏移，第 5 段起告警已解除（偏移不一定已消失）」；根據句「回來後前 2 段沒有超標，第 3 段起超標、第 4 段確認持續，第 5 段起未再超標；無法判斷是否與換線有關。」（`..XX..`）
- insufficient（single_in_reentry）：「回來後第 1 段單次超標，未連續，無法確認是否乾淨。」
- ★★ insufficient（unconfirmed_tail），依 item 狀態三選一（GAP-9）：段落已結束（後面還有別的段）「回來第 2 段超標後這段就結束了，未能確認是否持續」；`at_data_end`（靜態）「回來第 2 段單次超標，資料到此為止（截至 01/03 23:59），未能確認是否持續」；`open`（stream）「回來第 2 段單次超標，待下一段確認」（與首頁 pending 同一個詞）。
- insufficient（interrupted，橘字）：「回來後的超標被無法判讀的時段打斷，可能其實持續存在。」
- ★★ insufficient（frequent_singles）：「整段 11 個時段中有 5 次單次超標（未連續），比參考值多（若正常期單次超標率是 5%，11 個時段通常不超過 3 次），不能說乾淨。」有 `normal_single` 時接一句「（這個模型驗收時在正常資料上的單次超標比例是 3/30＝10%，本來就偏高，這一條比較容易出現。）」——比例 ≤ 5% 時只寫比例、不寫「本來就偏高」。
- clean 的 notes：「這段之後還有 1 次超標被無法判讀的時段打斷。」／「最後一段單次超標未能確認。」／「之後有 2 次單次超標（在參考值預期範圍內）。」
- ★ recovered 的 notes：「解除後還有 1 次單次超標。」
- 換線前已有異常（§5.4）：「換線前做 C 時已經有持續異常（待辦 #INC-0009，尚未解除），換線回來後仍在，不一定是換線造成的。」
- ★★ 字尾：`open`（stream）的 clean、insufficient、帶 recovered 的判定加「（這段還在進行，之後可能改判）」；`at_data_end`（靜態）一律加「（截至資料最後一筆 01/03 23:59）」、不寫「可能改判」；兩者都不是時不加。
- 跨模型版本（stream）：「本段跨 2 個模型版本（第 4 段起改用 v3）。」
- 建模基準段：不列入表格；統計列下灰字「建模用的正常基準段不判定」。

**判定規則註腳（灰字；★★ Q-R7 改寫，白話寫三個假設）**
> 判定用的就是告警規則：每段 60 筆（依模型設定），連續 2 段超出正常範圍才算持續告警；換產品或停機就重新計算。回來後前 2 段內有任何超標、或整段單次超標比參考值預期的多，就不會說「乾淨」。
> 「乾淨回來了」只在兩個條件都成立時才出現：模型驗收時證明抓得到「單一儀表看不出來」的偏移；而且回來後沒有持續告警的時段夠多。「夠多」是這樣算的：先看驗收時已知偏移那段量了幾個時段、抓到幾個，取保守的估計（95% 信心下偵測率至少多少），再估算「如果回來後其實還留著跟驗收時一樣強的偏移，這麼多時段都看起來正常的機率」，要在 5% 以下。
> 這個估算用了三個還沒驗證的假設：① 各時段彼此獨立——實際上連續生產的時段常互相牽連，真正漏看的機率可能更高；② 如果真的留有偏移，強度和驗收時用的已知偏移差不多——現場的殘留可能更弱、更難抓；③ 偵測率只用驗收時那幾個時段量得——已經改用保守的估計，但量的時段少、而且彼此相連，保守估計本身也可能偏樂觀。
> 所以「乾淨回來了」說的是這段資料在這個模型下的結果，不保證之後不會偏；寫「沒看到持續偏移」也不代表有問題，只代表證據還不夠說乾淨。

**名詞說明（折疊）**
> 換線回來的那一段：換做別的產品、或停機、維修之後，再回來做之前做過的產品的那一段。
> 隱性偏移：每支儀表單獨看都還在規格內，但儀表之間的關係已經變了；單一儀表的管制圖看不出來。
> 持續告警：連續 2 段超出正常範圍；會變成待辦。只超標 1 段叫「單次超標」，還不算告警。
> 告警已解除：持續告警之後出現一段沒有超標（和待辦的「異常已解除」同一條規則）。只代表告警停了，偏移不一定已經消失，仍要人確認。
> ★★ 偵測率的保守估計：驗收時量的時段越少，偵測率越不確定；系統用「95% 信心下至少多少」來算，所以驗收量的時段少的模型，回來後要更多時段才會說「乾淨回來了」。

### 8.2 圖

- 點的顏色＝計算結果（綠未超標、黃單次超標、紅持續告警、灰無法判讀；兩頁共用 `point_colors`）。
- 回歸段：起點一條實線（fleet 取代該處段落虛線），上方標「由 B 換回 A 17:00」（帶時間，因 fleet 的 x 軸是窗序號）；**只有回歸期**畫淡中性灰底；判定靠表格文字，不靠底色。
- hover：回歸段的窗寫判定短標籤；不是回歸段的窗不寫。
- 圖只畫抽樣後的時段時：「圖上只畫部分時段，太短的換線回來段可能看不到，請以上方表格為準。」
- ★ 異常證據頁拉門檻 slider 重畫時，起點線與底色保留（只靠 point 欄位）。

### 8.3 待辦卡片加註（開案時寫入）

- residual（onset_in_reentry）：「發生在換線回來的那一段（由 B 換回 A，10/08 09:00 起；回來後第 1 個時段就超標）。建議先查換線／維修後的復歸程序。」
- residual（early_single）：「發生在換線回來的那一段（由 B 換回 A，09:00 起；回來第 1 個時段單次超標，第 5 個時段確認持續）。換線復歸程序與當下設備都要查。」
- drift_later（起點在前 5 個時段內）：「發生在換線回來的那一段（由 B 換回 A，09:00 起；回來後前 2 個時段沒有超標，第 4 個時段、約 4 小時後確認持續）。無法判斷是否與換線有關。」★ 起點在第 5 個時段之後：不加註。
- 原因含停機時加「（依當時本線停機門檻 240 分鐘判斷）」。
- `prev_alarm` 成立時改用 §5.4 的句子，不寫復歸程序建議。

### 8.4 首頁
見 §5.2。

### 8.5 CSV 匯出說明（加一句）
> segment 欄是段號（換產品或停機就換段）；reentry 欄是該段「換線回來的那一段」判定代碼（clean／residual／drift_later／insufficient，空白＝不是換線回來的段），reentry_zh 是同一判定的中文（依模型驗收證據與時段數；未驗證、舊版驗收或證據不足的模型不會寫「乾淨回來了」；★★ 「乾淨回來了」用驗收偵測率的保守估計（95% 信心下限）算，三個未驗證假設見產線頁註腳）。

### 8.6 D6 套用線（工作區封存證據）
> 這條線是資料管理套用的離線回播，暫時不判定換線回來的段落（封存報告沒有記錄換產品或停機的原因）。要判定，請用「用這份資料建模」（P1-7）後在自動監控下看。

---

## 9. 測試清單（Rule 9：每條寫 WHY；先紅後綠；★ 依批次分組）

共用規則：
- 夾具在 tmp_path；需要 TEP／steel／ccpp／uci 檔案的測試沿用既有 `skipif`；**import `frontend.demo_app` 或建工作區的測試先把 HEALTH_INDEX_DATA_DIR／MODELS_DIR 設到 tmp_path 並 assert**（記憶規則）。
- repo 沒有 slow marker，不新增；預設套件裡的 tep 測試只跑種子 0，module 範圍 fixture 共用 bundle 與時間線。
- ★ **負向斷言必須先有前置斷言**（第二輪 R2-S7）：凡是「不含『乾淨回來了』」「判定逐位相同」這類斷言，先斷言資料裡確實有對應的判定（例如至少一段 `clean`、同時有 `clean` 與 `residual`），否則功能整個拿掉也會通過。
- 「拿掉功能會紅」欄說明：把該功能的程式刪掉或改回第一輪規則時，哪條斷言會失敗。

### 批次 A1（判定核心；只斷言純函式與 `score_timeline` 輸出，★ 不碰 `reentry_block`、CSV；第二輪 R2-M1）

| 測試 | 內容 | WHY | 拿掉功能會紅 |
|---|---|---|---|
| T-R1 `judge` 邊界表 | §2.3 全表，含 ★ `X...XX`→residual(early_single)、`X....XX`→drift_later、`..X.X`→clean、`..X.X.X`／`..X.X.X.X.X`／`..XUXUXU`→insufficient(frequent_singles)、`.XX..`／`XX......`／`XXU.`→residual＋recovered、★★ `..XX..`／`...XX.`→drift_later＋recovered（`cleared_index`＝4／5）、`XX.XX`／`XXU`→不 recovered；★ k＝1 時 `.`→too_short（m＝max(k,2)） | 「沒看到告警就判乾淨」「回歸期或整段超標過多卻判乾淨」「斷續的殘留被歸成較晚」「很久以後的獨立偏移被歸成殘留」「已解除的寫成還留著」任一回歸都會紅 | 移除 H → `X....XX` 變 residual；移除 frequent_singles → `..X.X.X` 變 clean；移除 recovered → 旗標斷言紅 |
| ★★ T-R1b 漏看估計、信賴下限、最少時段 | `max_singles`：n＝2→1、9→2、10→3、18→4、50→7。`clean_miss`（純 DP，點值）：`(1.0,2)==0`、`(0.52,5)≈0.1382`、`(0.6,7)≈0.0360`、`(0.52,10)≈0.0388`。★★ 下限：`activation.fpr_lower95(5,5)≈0.5493`、`(4,5)≈0.3426`、`(10,10)≈0.7411`、`(8,10)≈0.4931`。★★ 代入：`clean_miss(lower(5,5),2)≈0.2031`、`(…,5)≈0.1142`、`(…,7)≈0.0605`、`(…,8)≈0.0395`；`clean_miss(lower(4,5),10)≈0.2066`；`clean_miss(lower(10,10),3)≈0.0670`、`(…,4)≈0.0302`。★★ `min_windows_for_clean`：(5,5,2)→8、(4,5,2)→21、(3,5,2)→63、(10,10,2)→4、(9,10,2)→7、(8,10,2)→11、(20,20,2)→2、(1,1,2)→None；★★ 不單調鎖值：`clean_miss(lower(8,10),9)≈0.0486`、`(…,10)≈0.0527`（逐 n 會「9 段寫乾淨、10 段不寫」，所以規則用 min_windows＝11）（容差 1e-3；`designer3\calc3b.out`） | 鎖住 Q-R7「用信賴下限」與單調化的 5% 界線（§2.4 表） | 改回點估計 → `min_windows(5,5)` 變 2、斷言紅；改成逐 n 判 → T-R8a 的 8/10、n＝9 那條紅 |
| T-R3 `reentries` 的原因（手造資料） | A(30)→B(10)→A(30)（`prev_products==['B']`）、A→B→C→A（`['B','C']`）、A→（中斷 ≥ 門檻）→A、A→（中斷 < 門檻）→A、同產品且 `campaign_id` 改變的那列同時中斷 ≥ 門檻 → stop、機台 1 的 A→機台 2 的 A、只有 campaign_id 變、與訓練列重疊的段、★ 資料以 B 開頭再做 A → data_start（不是 product_change）、★ 多產品模型（訓練含 A、C）A→C 第一次 → first_run、A→C→A→C 第二次 C → product_change「由 A 換回 C」、★ 機台交錯（A@m1 → B@m2 時間早 30 天 → A@m1）→ 不是 stop、`gap_minutes` 只算 m1 的列；`boundary_causes` 純函式：`between['modes']` 含非穩態 → nonsteady | §1.2 MECE 表逐格鎖住 | 改回看 `SEG_STOP` → 換班次例紅；不分機台 → 交錯例紅；拿掉 first_run／data_start → 對應例紅 |
| T-R4 每線門檻 | 「每 3 分鐘一筆、中間缺 60 分鐘、前後同產品」，門檻 30 → 回歸段（stop）；120 → 不是；同一份資料把缺口那列的 campaign_id 也改掉，結果相同 | 回歸段要用這條線的門檻（2026-10-08 裁決） | 寫死 30 或看分段碼 → 紅 |
| ★ T-R4b 沒有訓練列／★★ 沒有產品欄 | (1) 假 bundle 沒有 `training_rows`，A→B→A：`reentry_unavailable=="no_training_rows"`、`reentries==[]`、所有 point 的 `reentry` 為 None、`reentry.watch(...)` 回 None；前置：同資料給合法訓練列時恰 1 個回歸段。(2) ★★ 有合法訓練列、資料**沒有產品欄**、只有一個 ≥ 門檻的時間缺口（A…缺 60 分鐘…A，門檻 30）：`reentry_unavailable is None`、恰 1 個回歸段、`causes==["stop"]`、`prev_products==[]`；前置：`_timeline_scope(...)["model_grades"] is None`（確認走的正是 GAP-10 那條路徑） | 不得把 B 段判成「由 A 換回 B」；沒有產品欄不得被誤歸 no_training_rows（Q-R2 的停機回來段要算） | (1) 移除此分支 → B 段出現在 reentries；(2) 照字面用 `_timeline_scope` 判斷 → `reentry_unavailable` 變 no_training_rows、紅 |
| T-R5 tep_tp 一致性檢查 | 位置 200、種子 0、整段建模（產品路徑，每段 5 窗）：恰 2 段、都是 product_change；與真值乾淨段重疊者 `clean`、偏移段 `residual`；`evidence_of(acceptance)["level"]=="verified"`。★★ 前置斷言：`acceptance["schema"]==2` 且 `acceptance["drift"]["scored"]==5`、`["single"]==5`（不是就明確失敗並提示先確認上游）。★★ 標籤（Q-R7）：`evidence["min_windows"]==8`；clean 段 `grade=="clean_low_power"`；`verdict_text(clean 段, evidence)` **不含**「乾淨回來了」、含「沒看到持續偏移」「約 11%」「至少 8 個時段」 | ★ WHY：這是「判定與驗收紀錄一致」的一致性檢查——驗收的段外正常資料就是這個乾淨回歸段、偏移就是這個殘留段，不是獨立的 DoD-3 證據；偵測器停止抓隱性偏移時殘留段會變 clean 而紅。★★ 同時鎖住「驗收只量 5 個時段時，5 段的回歸段不說乾淨」（Q-R7 的預期結果） | 偵測失效 → residual 斷言紅；改回點估計 → 會出現「乾淨回來了」而紅 |
| T-R5b 前後各半（no_truth） | 同一份 tep_tp 拿掉 `drift_mask`：★★ 用 `registry.register("_tr5b_notruth", builder, overwrite=True)` 註冊自訂資料集（builder 呼叫 `registry.build("tep_tp", seed=0, …)` 後把 `gt.drift_mask` 換成 None），`try/finally` 或 fixture teardown 裡 `registry._BUILDERS.pop(name, None)` 取消註冊（repo 既有慣例，`test_acceptance.py`、`test_y_quality.py`）。前置斷言至少一段 `clean`；`evidence_of(...)["level"]=="unverified"`；所有 clean 段的 `verdict_text` 不含「乾淨回來了」、含「能力未驗證」 | 自家資料路徑沒有偵測力證據 | 把 unverified 當 verified → 紅 |
| T-R5s synthetic | 種子 0 與 1（`build_and_save_model`）：殘留段 `residual`；種子 1 乾淨段 `clean`；種子 0 乾淨段**前置斷言型態是 `X....`**（不是就明確失敗並提示先確認上游數值），再斷言 `insufficient`／`single_in_reentry` | ★ WHY：TEP 檔不在時仍有 DoD-3 的判定代碼檢查；舊路徑沒有驗收紀錄，標籤分級**不在這裡測**（由 T-R8a） | 拿掉 single_in_reentry → 紅 |
| T-R6 不得用真值 | ★★ synthetic **種子 1**（種子 0 的乾淨段是 `X....`、判 insufficient，前置會失敗；GAP-12）：把 `gt.golden_mask`／`drift_mask` 換成全 False 後重算，`reentries` 判定逐位相同；★ 前置：`reentries` 非空且同時有 clean 與 residual | 畫面判定不得用真值 | 把真值接回判定 → 紅 |
| ★ T-R6b point 標註 | synthetic：每個 point 的 `reentry` 與所屬段的判定相同；`reentry_mark=='start'` 恰在每個回歸段第一個已評分窗、`'period'` 只在回歸期；非回歸段四欄皆 None | 畫圖與 slider 重畫只靠 point 欄位（§4.5） | 不呼叫 `annotate_points` → 紅 |
| ★ T-R6c 封存剔除 | `_capture_legacy` 封存的 point 沒有任何 `reentry*` 鍵，`region=='unknown'` 照舊（擴充既有 `test_capture_legacy_keeps_timeline_segments`） | D6 封存報告不判定（§8.6） | 不剔除 → 紅 |
| T-R7 每段 10 窗 | ★ 用 `registry.register("tp_n600", partial(tep.generate, …, n_per_campaign=600), overwrite=True)` 自訂資料集（`build_model_for_process` 不接受 build kwargs），結束時 `registry._BUILDERS.pop("tp_n600", None)`；位置 200、種子 0、整段建模：乾淨 `clean`、殘留 `residual`。★★ 前置：驗收 `drift.scored==10`、`single==10`（試算 `designer\runs\full600` 為 10/10）、clean 段 `n_evaluable==10`；斷言 `evidence["min_windows"]==4`、clean 段 `grade=="clean_verified"`、`verdict_text` 含「乾淨回來了」、不含「時段太少」 | 回歸段夠長時兩種錯誤都不該發生；★★ 驗收量夠多時段、回來段也夠長時要真的寫得出「乾淨回來了」（防止 Q-R7 改成永遠不說乾淨） | 偵測或規則失效 → 紅；min_windows 算錯變大 → 「乾淨回來了」斷言紅 |
| ★★ T-R8a 證據分級（純單元，不建模） | `evidence_of`：`spc_blind=None`→unverified；`recall_ok=False`→missed；`spc_blind=False`→not_hidden；`activation_mode` 為效能未驗證→unverified；★★ schema 1 形狀的 dict（`recall_ok=True`、`spc_blind=True`、`drift_recall=1.0`、沒有 `drift`）→ unverified、`reason=="legacy_schema"`；schema 2 但 `drift=None` 或 `drift["scored"]==0` → unverified。`verdict_text`（clean 段、verified）：★★ 5/5、n＝5 → 不含「乾淨回來了」、含「約 11%」「至少 8 個時段」；5/5、n＝7 → 不含；5/5、n＝8 → 含；4/5、n＝10 → 不含、含「約 21%」；8/10、n＝9 → **不含**（逐 n 是 4.9%，但單調化規則要 11 段）；8/10、n＝11 → 含；10/10、n＝3 → 不含；10/10、n＝4 → 含「乾淨回來了」**且**含橘字「時段太少，把握低」；20/20、n＝2 → 含＋橘字；1/1 → 不含、含「再多時段也不會寫」；legacy_schema → 含「舊版驗收」；每一級只出現自己那一句 | 判定可信度＝模型可信度；不說沒根據的乾淨（S2-M1、Q-R7） | 拿掉信賴下限（用點估計）→ 5/5、n＝5 那條紅；拿掉單調化 → 8/10、n＝9 那條紅；舊 schema 當 verified → 紅 |
| T-R9 steel | 門檻 30、240：`reentries==[]`，沒有任何窗的 `reentry` 有值 | 防止舊 region 規則（351 段誤標）長回來；steel 結構上沒有回歸段，不能當停機路徑正確的證據（由 T-R3、T-R4 負責） | — （防回歸） |
| T-R10 ccpp | 門檻 30 → `reentry_unavailable=="stop_gap_conflict"`、`reentries==[]`；240 → `[]` | 同上；衝突時不把每一筆當回歸段 | 拿掉衝突分支 → 紅 |
| T-R11 steel_covert／ccpp_covert | `reentries==[]` | 同一段內的偏移由一般告警處理 | — |
| T-R12 uci_gas_drift（Q-R5） | 門檻 240：前置 `reentries` 非空；所有 `n_evaluable < 2` 的段一律 `insufficient(too_short)`；沒有任何 0 個可判讀時段的段被判 `clean` | 沒有計算依據就不說乾淨 | 拿掉 too_short → 紅 |
| T-R13 tep_fleet | 第二台機台的第一段 A 不是回歸段，兩台各 2 段 | 換機台不是同一條線回來 | 拿掉 machine_change → 紅 |

### 批次 A2（畫面、CSV、移除 region）

| 測試 | 內容 | WHY |
|---|---|---|
| T-R14 產線明細 | synthetic 產線：`realtime['reentries']` 與直接 `score_timeline`（同 acceptance）相同；`detail_panel` 文字含「換線回來的那一段」與判定，不含「clean_reentry」「黃金基準」；`realtime_figure`：回歸段起點那個 x 恰 1 條線（取代虛線、帶標註），回歸期底色只蓋回歸期的窗，trace 長度不變 | 主畫面要標出回歸段；不得出現英文代碼或真值標籤；底色不得整段塗色；同一個 x 不疊兩條線 |
| T-R15 異常證據 | `_timeline_fig`：點的顏色只由 raw／persisted／status 決定（改真值顏色不變），與 fleet 同一個 `point_colors`；圖例不含「資料情境標記」；頁面含 `reentry_block`；★ `_recolor(.6, pts)` 回傳的圖仍有起點直線與回歸期底色（第二輪 R2-M4） | 報告 A3-A2；slider 不能讓標記消失 |
| T-R16 CSV | 表頭 `ts,start,end,segment,reentry,reentry_zh,health_index,…`、沒有 `region`；★ 前置：至少一列 `reentry=='clean'`；不傳 acceptance 時 `reentry_zh` 不含「乾淨回來了」；CSV 的 `reentry_zh` 與同一窗 point 的 `reentry_zh` 逐列相同（只寫一處） | 匯出檔不能帶標準答案標籤，也不能在沒有證據時說乾淨 |
| T-R17 原始碼掃描 | `src/`、`frontend/` 不再出現 `['"]clean_reentry['"]`（不誤中 `includes_clean_reentry`）；`score_timeline` 輸出沒有 `region` 鍵 | 防止照產品代號貼乾淨回歸的規則長回來 |
| T-R18 文字條件 | 加強檢查未開／五種 clean 等級／沒有訓練列／門檻衝突／D6 workspace 線（灰字、沒有任何判定字樣）／★★ Q-R1 橘字邊界：n＝4 有「時段太少，把握低」、n＝5 沒有（含 clean_verified 也照規則）／★★ 靜態 `at_data_end` 段寫「截至資料最後一筆」、不寫「可能改判」；`.X` 在 `at_data_end` 寫「資料到此為止」、在段落已結束寫「這段就結束了」、在 `open` 寫「待下一段確認」且不含「結束」／stream `open` 時只有 clean、insufficient、帶 recovered 的帶改判字尾／drift_later 的文字不含「比較像」「多半不是換線」／`.X.XX` 的標籤不含「乾淨」／★ recovered 段標籤含「已解除」、統計列分開計數；★★ `..XX..` 的標籤含「較晚才確認」與「已解除」，統計列計在「較晚才確認、告警已解除」那一格、不計在「回來時有偏移、告警已解除」／★ frequent_singles 句含次數；★★ 有 `normal_single` 時含驗收量到的比例／★★ `clean_low_power` 與區塊註腳含三個假設的關鍵字（「彼此獨立」「強度」「幾個時段」）；`min_windows` > 2 的 verified 模型區塊頂端有「至少 8 個時段」橘字、20/20 模型沒有 | 每種提醒只在條件成立時出現；不給沒有根據的原因；★★ 文字只由 `verdict_text` 依 item 的 `open`／`at_data_end` 產生（GAP-9） |
| T-R18c 換線前已有異常 | 前一段結尾 `XXXU` → 含「換線前做 A 時已經有持續異常」且不含「復歸程序」；結尾 `XX.` → 不含；★ 多產品模型前一段是 C → 句子寫「做 C 時」 | §5.4 |
| T-R18d 邊界不對齊 | synthetic 前面切掉 30 列 → `first_window_ts > start_ts`、`unscored_minutes > 0`，表格含「未評分」 | 回來後最前面那一段正是殘留最明顯的時候，沒評到要講 |
| ★★ T-R18e 表格收合（GAP-4） | (1) 30 次只因停機的 too_short＋12 次換產品的 too_short＋1 次「停機＋換產品」的 too_short＋1 次換產品已判定 → 表格 14 列（13 個 too_short 逐筆、每列含「根據 N 個時段」與橘字）、統計列括號寫「其中 30 次只因停機…未逐筆列出」；(2) 25 次換產品的 too_short＋1 次已判定 → 表格 20 列＋「另有 6 筆較早的紀錄，請匯出 CSV 查看」 | Q-R2 收合只限原因只有停機；換產品的段每筆都要看得到根據幾個時段（Q-R1） |
| ★ T-R18f 缺欄位 | `reentry_block({"points": [...]})`（沒有 `reentries`）→ 含「沒有換線回來的判定資料」、不含「共 0 次」；`fleet._realtime_view(rt)` 單一參數仍可呼叫；point 缺 `reentry`／`status` 時 `point_colors` 不拋例外 | 沒有資料不能說成 0 次（Rule 12）；既有呼叫相容 |
| ★ T-R18h 同詞異義 | 驗收區段外標籤不含「乾淨回來」 | 同一頁不出現兩種「乾淨回來」 |

★ A2 驗收條件：`test_monitoring_safety`、`test_workbench_ui`、`test_navigation_ui`、`test_fleet`、`test_storage_safety`、`test_demo`、`test_y_quality`、`test_p2_backend` 除了 `p["region"]`→`truth_label(gt, ds.frame, p["start"], p["end"])` 的機械式替換（★★ 含為了取得 `(ds, gt)` 而加的一行 `registry.build(name, …)`，kwargs 照抄該測試原本的）與 CSV 表頭那一條外**一行不改仍然全綠**（第二輪 R2-M5；★★ GAP-11：舊簽名做不到 clean_reentry 分組）。

### 批次 A3（待辦欄）

| 測試 | 內容 | WHY |
|---|---|---|
| T-R18b 待辦欄 | 監控從未執行 → residual 那列含「尚未開待辦（自動監控還沒有執行過）」、不含「已開待辦」；有對應待辦 → 顯示編號與狀態；已結案／`signal="cleared"` → 「已結案／已解除」；★ 同段第 1 窗與第 20 窗各一個期間、各一件待辦，第 20 窗那件已結案 → 表格顯示第 1 件的狀態 | 不宣稱不存在的待辦；對應區間與 upsert 一致（第二輪 R2-S4） |

### 批次 C1（首頁觀察中：static 線）

| 測試 | 內容 | WHY |
|---|---|---|
| T-R23a | 資料只長到回歸段起點後 W−1 列（0 窗）→ 該線 `reentry_watch` 有值、文字含「燈號仍是換線前」；1 窗 → 「已有 1 個完整時段」；≥ 2 窗 → 沒有；三種情況下 `health`、`alarm`、`status`、`pending` 與沒有本功能時逐位相同；★ `assets_overview` 的 asset 帶 `reentry_watch`；★ monkeypatch `reentry.watch` 拋例外 → `health／alarm／status／pending` 仍與沒有本功能時逐位相同、`reentry_watch_error` 有值、首頁出現「暫時無法計算」小字 | 觀察期提示要在燈號最容易誤導時出現，且不得改變燈號口徑（2026-10-06 裁決）；提示失敗不得把燈號變灰（第二輪 R2-M3） |

### 批次 D（舊畫面退場、文件、API 揭露）

| 測試 | 內容 | WHY |
|---|---|---|
| T-R25 | `frontend/app.py`、`tests/test_frontend.py` 不存在（`Path.exists()`）；★ 掃描 `docs/guides`、`README.md`、`tools/`：不再把 `frontend/app.py`、`frontend\app.py`、`:8050` 寫成啟動方式（含「已退場」「已移除」的說明句除外） | 退場要完整，文件不能還叫人啟動舊畫面 |
| ★ T-R26 | FastAPI 的 OpenAPI schema 裡 `is_reentry`、`reentry_campaigns` 的 description 含「舊規則」「只看產品代號」 | 保留 API 時，API 使用者要看得到它和產線頁判定不同（Q-R4＋Rule 7） |
| ★★ T-R27 舊意圖的資料層承接（GAP-5） | (a) synthetic（種子 5、drift_strength 1.2，與既有 `test_score_timeline_carries_mspc_metrics` 相同）：`score_timeline` 每個 point 的 `subscores` 鍵＝`{"L1","L2","L4"}`；以 `truth_label` 分組，偏移窗的 L2 子分數平均 **低於** golden 窗（對應舊 #3、#4）。(b) `window_detail` 取一個 golden 窗與一個偏移窗：golden 窗 `SPE_exceed_frac` < 偏移窗、且 golden 窗 `SPE_exceed_frac` < 0.3（對應舊 #9「上限接錯會被抓」：上限被接成 0 時 golden 窗也會全越限而紅）。前置：兩組窗都非空 | 舊畫面拆掉後，「子分數三層、L2 鑑別、SPE 上限接對」這些資料層意圖仍要有測試鎖住；不得只把它們列成「隨舊畫面退場」 |

### 批次 B（監控與待辦加註；監控批次 2、3、4、6 之後）

| 測試 | 內容 | WHY |
|---|---|---|
| T-R19 三處一致 | 資料分次長大餵 `run_once`（不換模型、不改門檻），`line_view(...)['reentries']` 與同資料一次跑 `score_timeline` 的判定、原因、★ `gap_minutes`、`prev_products` 逐段相同；段落進行中依序呈現 insufficient(open) → clean(open) → drift_later；residual 代碼一旦出現就不再變 | 三處一致（監控定稿 C1）；靜態與 stream 共用 `boundary_causes`、同格式 `between` |
| ★ T-R19b 累加器清空時機 | 前一段 A 段內有 20 分鐘缺口（< 門檻 30），之後換 B 再回 A：stream 的 `gap_minutes` 等於靜態值（不是 20） | 第二輪 R2-S5 |
| ★ T-R19c 改門檻之後 | stream 線改門檻後，已存段落的 `segment_causes` 保留舊門檻、表格顯示當時的值；同資料靜態重算用新門檻，兩邊段落可能不同——斷言這個差異存在且畫面註明「依當時本線停機門檻」 | 預期行為要寫明，不能讓人以為是錯（第二輪 S2-S10） |
| T-R20 epoch 與停機 | 兩輪之間的停機（跨輪、≥ 本線門檻）→ 下一段原因 `stop`；換模型、改門檻**不**產生回歸段；回歸段跨兩個 epoch → 判定照 `line_view` 的窗算、表格有「本段跨 2 個模型版本」；★ 證據等級用回歸期第一個時段那個 epoch 的模型（舊模型 verified、新模型 unverified 時標籤仍是舊模型的分級） | 回歸段只由資料決定（D-14、addendum ②）；標籤要對應評分的模型 |
| ★ T-R3m 維修（整合） | 有 `mode` 欄的 A→maintenance→A（監控批次 4 的 `applicable_mask` 生效後）→ 原因 `nonsteady` | 維修型回歸 |
| T-R21 待辦加註 | A→B→A（一回來就持續告警）→ 恰 1 件帶 `reentry={verdict:'residual', causes:['product_change'], prev_products:['B'], stop_gap_minutes:…}`；同一段第 20 窗才開始的另一次持續異常那件不帶；★ drift_later 起點在第 6 個時段的那件不帶；再跑一輪件數不變、檔案位元組不變；改門檻後再跑，已存加註不變 | 判定不另開案（P1-2），加註只寫一次、冪等、可追溯當時門檻；很晚的異常不誤導 |
| T-R22 舊分數 | 沒有 `segment_causes` 的已存分數 →「未判定（功能上線前評的）」，不是 clean | 不回填就不判 |

### 批次 C2（首頁觀察中：stream 線）

| 測試 | 內容 | WHY |
|---|---|---|
| ★ T-R23b | stream 線剛換回來、0 窗時 `monitor.status` 的線狀態有 `reentry_watch`；燈號與監控定稿 M22（讀已存分數）逐位相同 | stream 線不走 `_score_current`（第二輪 R2-M2） |

---

## 10. 實作批次（每批：先補測試→紅→綠；`pytest tests/` 全綠、mypy 淨新增 0（`scratchpad\p4\cmp2.py`）才 commit `[verified]`；commit 前依 CLAUDE.md 派 ≥2 視角獨立紅隊）

★ 依賴寫到批次層級（第二輪 R2-S12）。「監控 N」＝監控定稿 §13 的批次 N；「stopgap」＝工作樹那批每線停機門檻改動（監控批次 0），**必須先 commit**。

| 批 | 範圍 | 測試 | 依賴 |
|---|---|---|---|
| **A1 判定核心（純加法）** | `reentry.py` 全部純函式；`score_timeline` 加 `acceptance`／`activation_mode` 參數、`reentries`／`reentry_unavailable`／`reentry_evidence` 與 point 標註（**region 先保留**）；`_capture_legacy` 剔除 `reentry*` | T-R1、T-R1b、T-R3、T-R4、T-R4b、T-R5、T-R5b、T-R5s、T-R6、T-R6b、T-R6c、T-R7、T-R8a、T-R9–T-R13（★★ 數值依 Q-R7 重算） | stopgap（`policy.resolve`、`score_timeline` 必填門檻） |
| **A2 畫面、CSV、移除 region** | 移除 `region`；`timeline_to_csv`；`workbench.reentry_block`（無待辦欄）／`reentry_marks`／`point_colors`；`fleet`；`demo_app`（圖、圖例、區塊、slider、匯出說明、D6 灰字）；兩處同詞異義文字；`tests/truth.py` 與 7 處測試替換；`deploy_guide` 範例註解、`data_model_lifecycle` 兩處已知缺陷 | T-R14–T-R18h（不含 T-R18b） | A1 |
| **C1 首頁觀察中（static）** | `reentry.watch`；`_score_current` 的 `_reentry_watch_safe`；`assets_overview` 帶 `reentry_watch`；首頁小字 | T-R23a | A1 |
| **D 舊畫面退場＋文件＋API 揭露** | 刪 `frontend/app.py`、`tests/test_frontend.py`；`frontend/__init__.py` docstring；`api/schemas.py` 兩類欄位說明；文件（§7.3）；重產 `docs/index.html` | T-R25、T-R26、★★ T-R27；commit 訊息附 §7.4 逐條去向表（刪 22 條、加 3 條；★★ 不寫「意圖都已承接」，寫「#3、#4、#9 的資料層意圖由 T-R27 補上」） | A2（先有新畫面再拆舊畫面） |
| **A3 待辦欄** | `reentry_block` 的 `incidents`／`monitor_status`；`events.episode_overlaps`（若監控 2 沒有獨立函式） | T-R18b | A2、監控 2（`upsert_episode` 候選條件）、監控 3（`monitor.status` 上次執行時間） |
| **B 監控與待辦加註** | `tail_segments` 的 `between`／`seen_products` 累加器與 `segment_causes`（含當時門檻）；static 轉存補原因；`line_view.reentries`／`reentry_evidence`（依 epoch 模型）；`Incident.reentry`（只在 created 寫） | T-R19、T-R19b、T-R19c、T-R20、T-R3m、T-R21、T-R22 | A3、監控 6（含 2–5；T-R3m 需監控 4 的 `applicable_mask`） |
| **C2 首頁觀察中（stream）** | `monitor.status` 線狀態給 `reentry_watch`（carry 的段起點、原因、已評窗數） | T-R23b | B、C1 |

建議順序：stopgap commit → A1 → A2 → C1 → D →（監控 1–3 完成）A3 →（監控 4–6 完成）B → C2。A1、A2、C1、D 不必等監控批次；監控批次會改 `_run`、`_score_current`，後到的一方照既有結果 rebase，不改對方的測試。

---

## 11. 風險、已知限制與不做的事

**風險／限制**
1. **判定可信度受限於模型偵測力**：整段建模在位置 800／1200 漏判（驗收也漏抓，畫面不說乾淨）；前後各半（自家資料）路徑殘留 15 組中只有 3 組判出（§3.2）。本設計只保證「不說沒根據的乾淨」，不提升偵測力。
2. ★ **試算的統計把握有限**：乾淨段資料彼此重疊（約 4–5 段有效樣本），驗收與判定量在同一段；示範資料上的一致性不是現場證據（§3.1、§2.4）。
3. 回歸段太短（窗數接近 2）時兩種錯誤都容易發生；m＝2 是結構下限，不是統計保證（Q-R1）；時段數 < 5 時畫面橘字；「乾淨回來了」另受 ★★ Q-R7 的「最少時段數」約束（依模型驗收量了幾個時段而變：驗收 5/5 要 8 段、10/10 要 4 段、20/20 要 2 段）。
4. ★★ **「乾淨回來了」估算的三個假設未驗證**（Q-R7；畫面註腳寫明）：各時段獨立（真實資料常自相關，會讓真實漏看比估算高）、殘留強度與驗收偏移相當（現場殘留可能更弱）、偵測率只用 N 個時段量得（已用 Clopper–Pearson 下限處理「量得少」，但下限本身也假設驗收那 N 個時段彼此獨立，偏移段的時段是連續的，所以下限也可能偏樂觀）。另：DP 假設段內沒有無法判讀的時段（§13）。
4b. ★★ **Q-R7 的代價**：驗收偏移段短（示範資料 5 窗）的模型，回來後要 8 段以上才會寫「乾淨回來了」；示範資料每段 5 窗，所以示範線上幾乎只會看到「沒看到持續偏移」（使用者已接受）。現場若驗收偏移段也短，同樣會這樣——要改善只能讓驗收量更多時段（例如日後的「已知事件標記」），不能放寬這條規則。舊版（schema 1）驗收的模型一律「未驗證」，重新驗收前不會寫「乾淨回來了」。
5. 「較晚才確認」分不出真殘留與新發生的偏移，只寫事實；★ 長段生產中，告警系統本身的偶然持續誤報也會落在這一類（單窗超標率 5%、200 窗時約 38%；★★ 10% 時 n＝50／100／200 約 34%／57%／82%；20% 時 n＝20／50 約 39%／72%，§3.4）。
6. 交替超標（`X.X.X.`）在回歸期之後依告警規則不算持續；★ 次數多到參考值少見時改判無法判定（frequent_singles）。★★ p0 是固定參考值 5%，**驗收沒有保證單窗超標率 ≤ 5%**（驗收關卡看的是持續告警口徑的 95% 下限，GAP-2）；單窗率本來就高的模型（前後各半樣本外約 10%）較常落入：單窗 10% 時 n＝20／50／100／200 為 0.4%／1.6%／3.3%／3.6%，20% 時 n＝20／50／100 為 2.8%／5.0%／1.7%（更長時多半已被持續誤報歸到「較晚才確認」，§3.4）。這個模型自己的單窗率會寫在 frequent_singles 那句裡（§8.1），使用者看得到。
7. **窗格線從資料第 0 列起固定切**，跨換線的那一窗不評分：回歸段開頭最多 W−1 列沒被看到，畫面揭露未評分時間；「不足 2 段」是否成立會受格線位置影響。
8. ★ H＝5 之後的「回歸期單次超標＋持續告警」一律歸「較晚」：真殘留 p＝0.5、n＝10 時約 12 個百分點由 residual 移到 drift_later（不移到 clean）。
9. 短停機也算回歸（Q-R2）；★★ 只有「原因只有停機」且不足 2 段的收成計數；換產品的不足 2 段逐筆列，表格只放最新 20 筆——UCI 這種大量換氣體的資料，表格會被「無法判定（不到 2 個時段）」佔滿，有 2 個時段以上可判定的那 12 段若不在最新 20 筆內，要從 CSV 找（主代理裁定的已知代價；統計列的計數仍完整）。
10. 圖上抽樣：長資料只畫部分時段，回歸段起點可能畫不到（表格為準）。
11. D6 套用線本次不判定（封存報告沒有分段原因；監控定稿 §6.6 已揭露格線不同），畫面明講。
12. 正在做不適用產品（B）時，首頁燈號是換線前 A 的結果、沒有提示（既有行為，未改）。
13. 已開出的待辦不回填加註；舊已存分數不回填原因。
14. ★ 首頁觀察提示用「完整窗數」，產線頁用「可判讀時段」；完整窗含無法判讀時兩邊說法不同（§5.2）。
15. ★ stream 線改門檻後，已存段落保留當時門檻，與靜態重算可能不同（T-R19c）。
16. ★ `recovered` 只要求持續告警後出現一段未超標（與待辦同一規則），很弱：試算 250 段中 18 段帶此旗標，13 段真值仍是殘留（例如 `XXX.XXXXX.` 在段尾剛好一段未超標）。所以文字只說「告警已解除（偏移不一定已消失）」，判定代碼仍是 residual／drift_later。

**待清理（已知要改、本次不改）**
- `acceptance.includes_clean_reentry` 沒把停機算進「換線回來」。
- ★ `score_timeline` 的 excluded 原因只看窗內有沒有 `SEG_STOP`：跨「換班次＋中斷 ≥ 門檻」的窗會寫 product_change（產品其實沒換），但回歸段原因寫 stop——同一頁口徑不一（第二輪 S2-S6）。
- ★ `health.detect_reentry_campaigns`（示範 API 的舊換線規則，§7.2）。
- ★ `requirements_spec` FR-10 中暫無承接的圖（§7.4 第三類，P1-8）。

**不做（Rule 2／3）**
- 不改偵測器數學、`health.py`、`segment_starts`／`segment_ids` 規則、告警定義（k、窗長、加強檢查）、首頁燈號規則、`runner.alarm_episodes`。
- 不新增設定值（m＝max(k,2)；不另設維修門檻；`LOW_EVIDENCE_WINDOWS`、`EARLY_SINGLE_HORIZON`、`MAX_MISS_FOR_CLEAN`、`FREQUENT_SINGLES_ALPHA` 都是暫定的程式常數）；不另存判定。
- 不為回歸段另開待辦、不另做通知；不改 `timeline_disclosures`。
- 不在畫面顯示示範資料的標準答案。
- 不改 `replay_workspace` 封存格式（只剔除新欄位）；不改顯示抽樣。
- 不刪示範 API（Q-R4）。

---

## 12. 使用者裁決落點與待決

### 12.1 已裁決（2026-10-08）

| 裁決 | 內容 | 落點 |
|---|---|---|
| Q-R1 | 「乾淨回來了」最少 2 段（＝持續告警段數，不另設設定）；每筆寫根據幾個時段，少於 5 段加橘字「時段太少，把握低」 | §2.1 m＝max(k,2)；§8.1；T-R18（★★ n＝4 有橘字、n＝5 沒有）。判定代碼維持 2 段；「乾淨回來了」幾個字另受 Q-R7 約束（★★ 第二版自行宣布「並存」，核對者指出應交使用者，已由 Q-R7 裁決） |
| Q-R2 | 停機後回來也算回來後的第一段，沿用每條線的停機門檻；只因停機且時段不夠的收成一行計數 | §1.2、§1.3、§8.1。★★ 依主代理裁定，收合**只限原因只有停機**的 too_short 段；換產品（含停機＋換產品、維修）的 too_short 照常逐筆列，沿用 20 筆上限與截斷（第二版把 Q-R5 併進來、改成「too_short 一律收合」，超出 Q-R2 原文，已撤回；T-R18e） |
| Q-R4 | 示範 API :8000 保留，文件寫明「讀不到產線、模型、工作區，只是示範用」；只退場 :8050（app.py、test_frontend.py），意圖仍成立的測試搬到新測試 | §7；★ 另揭露舊換線規則（§7.2、§4.8）；22 條逐條去向（§7.4）。★★ 不再寫「意圖仍成立的部分已有新版或 test_api 承接」：第二版標 NOT VERIFIED 的 4 條中，#9、#17 本版設計者已讀兩邊測試核對（資料層有承接，#9 另補一條）；**#3、#4 的資料層意圖（子分數三層、L2 鑑別）沒有逐條對應，批次 D 補寫 T-R27**；批次 D 實作者仍逐條再讀一次 |
| Q-R5（主代理裁定） | UCI 照系統規則（換氣體即換產品），大量短回歸段不判乾淨；不為單一資料改資料規格 | §3.5、§8.1、T-R12；★★ 收合範圍依主代理裁定只限停機，UCI 的換氣體短段逐筆列、表格截斷（§11-9） |
| ★★ Q-R6 | 示範 API 的 `is_reentry`／`reentry_campaigns` **保留**，標明「舊規則、僅示範」（API 說明、欄位說明、部署指南） | §0-7、§4.8、§7.2、§7.3、T-R26；從待決移除 |
| ★★ Q-R7 | 「乾淨回來了」措辭保守：判定碼仍 2 段；畫面只有在用偵測率單側 95% 信賴下限（drift 的 scored 與命中數，Clopper–Pearson）代入後漏看估計 ≤ 5% 時才寫「乾淨回來了」，否則「沒看到持續偏移」並說明理由（含三個未驗證假設）；舊 schema 1 沒有 scored → 一律未驗證；示範資料每段 5 窗多半只顯示「沒看到持續偏移」是預期結果 | §0-2、§0-3、§2.1、§2.4（查表重算）、§3.2（標籤重算）、§8.1（橘字、表格範例、註腳三假設）、§11-3／4／4b、T-R1b、T-R5、T-R7、T-R8a、T-R18。★★ 實作細節（設計者擇定，Rule 7）：①下限直接用 `activation.fpr_lower95`；②「單調化」——只有回來後時段數 ≥ 這個模型的最少時段數 M（M 以後每個 n 的估計都 ≤ 5%）才寫「乾淨回來了」，比逐 n 判更保守（例如驗收 8/10、回來 9 段估計 4.9%，仍不寫，要 11 段），理由見 §2.4；③命中數與時段數讀 `acceptance["drift"]["single"]／["scored"]`（`drift_stats` 存檔時的鍵名是 `drift`） |
| ★★ 主代理裁定（核對者 GAP） | Q-R2 收合只限停機；其餘 GAP 照核對者修法 | 逐條見 §18 |

### 12.2 待使用者決定

★★ 本輪沒有新的待使用者決定事項。Q-R6、Q-R7 已裁決並寫入；核對者的其餘 GAP 依主代理裁定照修法處理（§18）。Q-R7 的「單調化」是比裁決文字更保守的實作選擇（不會在裁決說可以寫「乾淨回來了」以外的情況寫），列入 §13 第三輪紅隊複核，不另問。

---

## 13. 審核界線（CLAUDE.md 審核獨立性）

- 本版已經過兩輪獨立紅隊（第一輪三視角、第二輪兩視角，皆重跑或重讀程式）與一輪獨立核對（GAP 12 條，本版逐條處理，§18）；第三版的數字由本設計者以 `designer3\calc3*.py`、`agg3.py` 重算（只讀既有結果檔，沒有重新建模）。
- **第二版與本版新增的規則（H、frequent_singles、recovered、★★ 信賴下限與單調化的「乾淨回來了」分級、first_run、同機台時間差、★★ 沒有產品欄的路徑）尚未經第三輪獨立紅隊重推**。依 CLAUDE.md，實作 A1 前／A1 commit 前派 ≥ 2 視角複核以下幾點（「重推、不信任既有結論」）：
  1. 漏看估計 DP（`clean_miss`）與 §2.2 規則（含 frequent_singles、U 的處理）是否一致：DP 假設沒有無法判讀的時段，U 會打斷持續告警計數，實際段落有 U 時估算是否偏樂觀（NOT VERIFIED）。
  2. frequent_singles 用固定參考值 p0＝5% 是否合理（替代：用模型自己驗收量到的單窗超標率）。★★ 本設計擇固定值的理由**改寫**：不是「驗收保證單窗率 ≤ 5%」（那是錯的，GAP-2），而是「不讓判定依賴各模型不同、而且常常只量了幾個時段的單窗率」；代價（單窗率高的模型較常落入）寫在 §11-6，並在畫面那句附上模型自己的單窗率。
  3. `recovered` 用 `incident_episodes` 的解除規則，而 `episodes.py` 尚未實作（監控批次 2）；B 批要加一條測試確認兩者在同一份分數上解除時間相同（NOT VERIFIED）。
  4. §5.1 待辦對應區間與監控批次 2 實作後的 `upsert_episode` 候選條件是否真的一致（NOT VERIFIED，A3 實作時核對）。
  5. §3.5 UCI 數字在 first_run 規則下的實際值（NOT VERIFIED）。
  6. ★★ §7.4 #3、#4、#9、#17：本版設計者已讀兩邊測試（不是獨立核對）；T-R27 的 L2 鑑別在 synthetic 種子 5 上是否真的成立（NOT VERIFIED，A 批跑一次確認再寫死）。
  7. ★★ Q-R7 的實作：`fpr_lower95` 用於偵測率的語意是否正確（k＝命中、n＝時段）；單調化的區塊掃描（`calc3c.py` 只在 p 網格 0–1、間隔 0.02 上核對單調性，NOT VERIFIED 為一般證明，本設計在 §2.4 給了文字論證）；`acceptance["drift"]` 鍵在 schema 2 各建模路徑（整段、前後各半、候選）是否一致存在（NOT VERIFIED）。
  8. ★★ GAP-10 的「沒有產品欄」路徑：`boundary_causes` 在 product＝None 時的行為、`baseline` 排除是否仍正確（只有手造資料 T-R4b(2)，NOT VERIFIED 於真實資料）。

---

## 14. 檔案清單（實作時會動到的）

`src/health_index/deploy/reentry.py`（新；★★ import `activation.fpr_lower95`，`activation.py` 本身不改）、`src/health_index/deploy/demo.py`（`score_timeline`、`timeline_to_csv`、`_score_current`、`_reentry_watch_safe`、`assets_overview`）、`src/health_index/deploy/replay_workspace.py`（`_capture_legacy` 剔除欄位）、`frontend/workbench.py`、`frontend/fleet.py`（`line_detail_data`、`realtime_figure`、`_realtime_view`、`detail_panel`、首頁 `_line_card`）、`frontend/demo_app.py`、`frontend/__init__.py`（docstring）、`src/health_index/api/schemas.py`（欄位說明）、`src/health_index/deploy/monitor.py`（`tail_segments`、`line_view`、`status`；批次 B／C2）、`src/health_index/deploy/events.py`（`Incident.reentry`、`episode_overlaps`；批次 A3／B）、`src/health_index/deploy/episodes.py` 或 `monitor.sync_incidents`（建立時寫加註；批次 B）、`tests/test_reentry.py`（新）、`tests/truth.py`（新；★★ `truth_label(gt, frame, start, end)`）、★★ `tests/test_timeline_layers.py`（新；T-R27）、`tests/test_demo.py`、`tests/test_fleet.py`、`tests/test_y_quality.py`、`tests/test_p2_backend.py`、`tests/test_replay_workspace*.py`（T-R6c 所在檔）、`tests/test_api.py`（只加 T-R26）、`tests/test_monitor*.py`（批次 B／C2）；刪 `frontend/app.py`、`tests/test_frontend.py`；文件 `docs/guides/startup_manual.md`、`docs/guides/deploy_guide.md`、`docs/guides/README.md`、`docs/design/functional_design.md`、`docs/design/requirements_spec.md`、`docs/design/data_model_lifecycle.md`（★★ 小節寫明 Q-R7 的信賴下限、最少時段數與三個假設）、`docs/operator_manual.html`（★★ 加 §2.4 的白話段落）、`tools/build_docs_index.py`（重產 `docs/index.html`）。
注意：`deploy_guide.md`、`data_model_lifecycle.md` 在工作樹已有 stopgap 的未 commit 改動，本設計的文件改動在 stopgap commit 之後做。

---

## 15. 變更摘要

### 15.1 ★★ 第三版相對 design_final2.md

- 「乾淨回來了」（Q-R7）：偵測率改用 `drift.single/scored` 的單側 95% Clopper–Pearson 下限（沿用 `activation.fpr_lower95`）代入漏看估計；採單調化的「最少時段數 M」；舊 schema、沒有 scored 一律未驗證；全文不再把點估計稱為「上限」或寫「不超過 5%」；畫面註腳白話寫三個未驗證假設；查表、試算標籤、T-R1b／T-R5／T-R7／T-R8a 重算（每段 5 窗的示範試算不再出現「乾淨回來了」，T-R5 改斷言「沒看到持續偏移」，「乾淨回來了」改由每段 10 窗的 T-R7 鎖）。
- frequent_singles 的 p0 改稱固定參考值，撤回「驗收允許的單窗超標率上限」；補單窗 10%／20% 的比例；畫面那句附模型自己的單窗率。
- §0-2「確認」→「開始」；§8.1 橘字範例改 4 段、加 n＝4／5 邊界測試；drift_later＋recovered 的標籤與統計格；`open`／`at_data_end` 讓 `verdict_text` 自己分出進行中與靜態資料到此為止。
- Q-R2 收合只限原因只有停機；換產品的 too_short 逐筆列（T-R18e 重寫）。
- 沒有產品欄但有訓練列 → 照常分析停機／維修（`training_rows_ok` 只看訓練列）；`watch` 在 no_training_rows 回 None。
- `truth_label(gt, frame, start, end)` 原樣搬舊 region 分組；T-R6 改種子 1；T-R5b 寫明自訂資料集與取消註冊。
- D7：§7.4 #3、#4、#9、#17 改寫，#3／#4 補 T-R27（#9 加一條上限斷言）；§12.1 不再說過頭。
- Q-R6 寫入已裁決；§12.2 無新待決。

### 15.2 第二版相對 design_final.md（原文保留）

- 判定規則：m＝max(k,2)；early_single 加 H＝5；新增 frequent_singles；新增 recovered 旗標。
- 標籤：verified 需 `spc_blind is True`；clean 再依漏判上限分五級（★★ 第三版改為信賴下限與最少時段數）；文字全部由 `verdict_text` 產生，point 帶 `reentry_zh`，CSV 直接讀。
- 開頭原因：新增 first_run；資料以 B 開頭歸 data_start；時間差、之間產品只看同機台；沒有訓練列 → 不判定（取代 baseline_unknown）。
- 試算：撤回二項上限與「58 組」說法，明寫資料重疊與驗收同段；新增理論窮舉與證據分級後的實際標籤；發現位置 1000 為 not_hidden。
- 程式：`score_timeline` 接 acceptance；`_timeline_fig` 簽名不變、slider 保留標記；watch 獨立錯誤處理並經 `assets_overview` 帶到首頁；`_capture_legacy` 剔除；缺欄位相容；API 欄位揭露。
- 批次：A1 只測純函式層；A3（待辦欄）拆出；C 拆 C1／C2；依賴寫到監控批次層級。
- D7：22 條逐條去向表；文件漏列處補齊；Q-R4 保留 API 並揭露舊規則；新增待決 Q-R6（★★ 第三版已裁決）。

---

## 16. 第一輪紅隊意見處理表（design_final.md §15 原文，供追溯；被第二輪修正處見 §17）

注意：下表「落點」的節號指 design_final.md 的節號；其中 Q-R3 已在第一輪撤回、Q-R1／Q-R2／Q-R4／Q-R5 已由使用者裁決（§12.1），第一輪的 §3.1 統計說法已由 S2-M6 撤回。

### 視角一：統計嚴謹度與成功判準（APPROVE_WITH_CHANGES）

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| S-M1 | DoD-3 數字只代表有標準答案的建模路徑；50 段樣本內；30/30 只有 6 個段；10 窗只到 800；殘留以位置計 | **接受**。§3.1 加「前後各半」兩列並明說這是 D4／Q-M1 的實際路徑；50 段改標樣本內；乾淨改寫為 6 個／12 個不同段與 95% 上限 39%／22%；10 窗註明只到 800；殘留改「12 個位置中 10 個」；新增 T-R5b | §0-3、§3.1、§9 |
| S-M2 | 偵測力未驗證或漏抓時不能說「乾淨回來了」；橘字把失敗原因講錯；T-R8 是套套邏輯 | **接受並加強**。§2.4 證據分級（另加 `not_hidden`：recall 過但驗收偏移不是隱性的）；橘字依失敗項目各一句；統計列、CSV、待辦共用同一文字函式；T-R8 改寫。另揭露「示範資料的 recall 就在同一偏移段上量，漏判組都標 missed 不是獨立證據」 | §2.4、§8.1、§9 T-R8、§11-2 |
| S-M3 | drift_later 系統性歸錯真殘留；畫面用因果說法 | **接受**。規則改為「回歸期內有任何單次超標也算殘留」（reason `early_single`）；重算後 4 組中 3 組改判；畫面句改中性、不寫「比較像」；待辦加註只寫位置；T-R1 加兩例 | §2.2、§2.3、§8.1、§8.3 |
| S-M4 | 回歸期內有單次超標仍判乾淨；只看 2 段把握太低 | **接受**。新增 `single_in_reentry`；「根據 N 個時段」一律顯示，< 5 段橘字（`LOW_EVIDENCE_WINDOWS` 顯示用常數，暫定）；m 維持 k，Q-R1 照樣交使用者。與現場視角 O-S2 衝突，擇此（見 O-S2） | §2.2、§8.1、Q-R1 |
| S-S1 | prev_product 取錯（A→B→A 寫成由 A 換回 A） | **接受**。改 `prev_products`＝中間不適用列的產品；T-R3 斷言 `['B']` | §1.2、T-R3 |
| S-S2 | 窗格線不對齊未揭露 | **接受**。`first_window_ts`／`unscored_minutes`，表格寫未評分時間；列限制；T-R18d | §4.1、§8.1、§11-7 |
| S-S3 | UCI 應交使用者裁決，完成報告不能宣稱已驗證 | **接受**。Q-R5；§3.3 明寫不得宣稱 | §3.3、§12 |
| S-S4 | T-R9／T-R10 結構上一定會過 | **接受**。保留為防舊規則回歸，WHY 改寫；停機路徑證據只靠 T-R3／T-R4 | §3.3、§9 |
| S-S5 | T-R5 的 50 段是樣本內 | **接受**。改斷言驗收紀錄段外 `fpr_ok` | T-R5 |
| S-S6 | stream 回歸段跨 epoch；residual 不變回 clean 的說法要限縮 | **接受**。照 `line_view` 的窗判定＋「跨 N 個模型版本」加註；說法限縮為「已存分數」（addendum ②：重算的窗不寫評分紀錄） | §2.5、T-R20 |
| S-S7 | 靜態最後一段永遠「之後可能改判」 | **接受**（與 O-M7 合併）。靜態改「截至資料最後一筆」 | §2.5、§8.1 |
| S-S8 | §13 drift_later 次數寫錯 | **接受**。更正為 5 次（修訂後 2 次） | §13-4 |

### 視角二：現場落地與操作（APPROVE_WITH_CHANGES）

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| O-M1 | drift_later 的因果說法被試算推翻 | **接受**（與 S-M3 一致）。刪所有「比較像／多半不是換線」；標籤改「回來後較晚才確認偏移」；建議改「換線復歸程序與當下設備都要查」；`.X.XX` 依修訂規則判 residual，標籤不含乾淨（T-R18） | §2.2、§8.1、§8.3 |
| O-M2 | 回歸段＝整段生產，整段加註與底色成雜訊 | **接受**。加註只放該段第一串持續異常那件；底色只畫回歸期＋起點直線；T-R21 加第 20 窗情境 | §5.3、§8.2、T-R14、T-R21 |
| O-M3 | 「已開待辦」是假設 | **接受**。查真待辦（與 `upsert_episode` 同一候選條件，必要時抽成 `events.episode_overlaps`）；查不到照實寫；T-R18b | §5.1 |
| O-M4 | 首頁觀察中觸發條件漏掉剛換回來那段；不該可省略 | **接受**。條件改看資料最後一列所在段（含 0 窗），批次 C 改必做，燈號不動。與簡單性視角 P-S5「建議省略」衝突，擇此：報告把「回歸觀察期標記」列為原型缺少的核心項之一，且紅隊實測這正是燈號仍顯示換線前結果、最容易誤導的時候；燈號計算一行不改（T-R23 逐位比對），P-S5 擔心的 P0-9 路徑風險因此可控。原 Q-R3 因此不再問 | §5.2、§10、T-R23 |
| O-M5 | 換線前 A 已有異常時建議查復歸程序會誤導 | **接受**。`prev_alarm`；文字分支；T-R18c | §5.4、§8.1、§8.3 |
| O-M6 | D6 套用線無聲缺席；§5 與舊 §11-7 矛盾 | **接受**。固定灰字；刪「D6 待辦加註規則相同」，明寫 D6 不加註 | §4.4、§5.3、§8.6 |
| O-M7 | 改判字尾套在不會改的判定；進行中說成已結束 | **接受**。字尾只給 clean、insufficient；進行中 `.X` 寫「待下一段確認」 | §2.5、§8.1、T-R18 |
| O-S1 | 需要一定會跑的 DoD-3 測試 | **接受**。T-R5s（synthetic）；定稿重跑 12 組結果記在 §3.2（實測 `X....` 是 3/12，不是紅隊說的 2/12） | §3.2、T-R5s |
| O-S2 | clean 段回歸期有單次超標時標籤寫「乾淨回來了（第 1 段單次超標）」 | **不採原提案，改採 S-M4**：這種段改判「無法判定（回來後第 1 段單次超標，未連續）」。理由：兩案都解決「黃點旁寫乾淨」的矛盾，但 S-M4 同時處理統計把握（5 窗中 2 次單次超標在正常期機率約 0.4%），且在整段建模的 58 組乾淨段上沒有任何代價（§3.1）；不平均兩案 | §2.2 |
| O-S3 | 表格分開寫回來時間與第一個完整時段 | **接受**（同 S-S2） | §8.1 |
| O-S4 | 「停機 3 小時」改「資料中斷 3 小時（停機或資料沒收到）」 | **接受** | §8.1 |
| O-S5 | 兩套顏色打架 | **接受**。底色統一淡中性灰、只畫回歸期；判定靠文字；不再依判定上底色 | §8.2 |
| O-S6 | max_windows=60 抽樣畫不出底色 | **部分接受**：擇提案中的第二案——不改抽樣，起點不在顯示中的不畫，圖下寫「以表格為準」；起點直線標時間。理由：改抽樣會動到顯示邏輯與既有測試（Rule 3），表格已完整 | §4.4、§8.2 |
| O-S7 | 短停機洗版 | **接受**。表格預設收合「只因停機且時段不足」；T-R18e | §8.1 |
| O-S8 | CSV 代碼看不懂 | **接受**。加 `reentry_zh` 欄（預設保守，不給證據不寫乾淨） | §4.2、§8.5、T-R16 |
| O-S9 | 待辦加註記錄當時門檻 | **接受**（與 P-S4 (a) 合併：開案時寫一次） | §5.3 |
| O-S10 | 待辦已結案／已解除時表格要寫 | **接受**（由 O-M3 的查詢帶出） | §5.1 |
| O-S11 | D7 文件：不相容變更、README:49、startup_manual 寫明⑤沒有承接 | **部分接受**：startup_manual 寫明⑤（接受）；因 API 預設保留（P-M1），deploy_guide §2.7 保留並加註、README:49 敘述仍正確不改；「不相容變更」與 README 改寫移到 Q-R4＝退場時的 §7.2 | §7.2、§7.3 |
| O-S12 | 刪測試數要寫明 | **接受**。預設只刪 22 條（test_frontend），commit 訊息附意圖對照；Q-R4＝退場時另寫 | §10 |

### 視角三：簡單性與既有設計契合（APPROVE_WITH_CHANGES）

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| P-M1 | 刪 API 超出 D7 裁決 | **接受**。預設只刪 app.py 與 test_frontend；API 交 Q-R4（建議保留）；文件清單補 requirements_spec | §7、§12 |
| P-M2 | 用 SEG_STOP 判停機會漏掉同時換班次的停機 | **接受**。改看 j…r 相鄰列時間差；stream 用同一函式；T-R3、T-R4 加變體 | §1.2、§4.1、§4.6 |
| P-M3 | T-R25 的 find_spec 在開發機必敗 | **接受**。改 `git ls-files`（只在 Q-R4＝退場時用）；app.py 用 `Path.exists()` | T-R25、T-R25b |
| P-M4 | T-R17 子字串會撞 `includes_clean_reentry` | **接受**。改掃引號包住的字面值 | T-R17 |
| P-S1 | 批次 A 太大 | **接受**。拆 A1（純加法、region 保留）／A2（移除 region、畫面） | §10 |
| P-S2 | 刪 T-R8、T-R2；控制 TEP 測試耗時 | **T-R2 刪除（接受）**；**T-R8 不刪、改寫**（採 S-M2 的版本：純單元、不建模、非套套邏輯，與本意見的耗時顧慮不衝突）；TEP 測試只跑種子 0、module fixture 共用、T-R6 移到 synthetic；repo 沒有 slow marker，不新增 | §9 |
| P-S3 | 輸出鍵太多；disclosures 重複 | **接受**。只加 3 個鍵＋每窗 `reentry`；不出 `segment_info`／`reentry_summary`；`timeline_disclosures` 不改 | §4.2 |
| P-S4 | 待辦加註會擾動 upsert 去重 | **接受 (a)**：只在 created 寫、merge 不改不留歷程。不採 (b)（顯示時重算）：靜態線每張卡片重跑 `score_timeline` 約 10 秒，成本不可接受（Rule 6） | §5.3 |
| P-S5 | 批次 C 預設省略 | **不接受**（擇 O-M4，理由見 O-M4）；但吸收其顧慮：燈號計算不動、T-R23 逐位比對 | §5.2、§10 |
| P-S6 | 刪依賴前先 grep | **接受**（移到 Q-R4＝退場時的 §7.2） | §7.2 |
| P-S7 | 上色式共用、x 軸兩種 | **接受**。`workbench.point_colors`、`reentry_marks(x_of=…)` | §4.3 |
| P-S8 | static／stream 開頭原因口徑 | **接受第一案**：共用 `boundary_causes`，輸入同格式的 `between`（stream 用 carry 累加器）；T-R19 比對判定與原因 | §4.1、§4.6、T-R19 |
| P-S9 | 文件清單漏 README:49、requirements_spec | **接受**。列入（README 在 API 保留時不需改，理由見 O-S11） | §7.2、§7.3 |

### 我漏的／我審錯的（對帳）
- 漏：停機與換班次同時發生時的漏判（P-M2）；首頁觀察中在 0 窗時不出現（O-M4）；prev_product 取錯（S-S1）；窗格線不對齊（S-S2）；待辦「已開」沒查證（O-M3）；D6 線無聲缺席（O-M6）；自家資料路徑的 DoD-3 沒量（S-M1）。
- 審錯：把 drift_later 寫成「多半不是換線造成」——自己的試算就推翻（S-M3／O-M1）；把 `.X.X.` 判乾淨（S-M4）；T-R8 是套套邏輯、T-R17／T-R25 會紅或不穩（P-M3／P-M4）；把刪 API 當成 D7 的一部分自行定案（P-M1）；§13 次數寫錯（S-S8）。

## 17. 第二輪獨立紅隊處理表（workflow wf_9909eb37-2c2）

兩位紅隊結論都是 APPROVE_WITH_CHANGES。逐條處理；衝突擇一並說明，不平均；與使用者裁決衝突時以裁決為準。★★ 注意：本表中「漏判上限」「與 Q-R1 並存」「too_short 一律收合」「意圖已承接」等說法已由第三版修正，以 §18 為準。

### 視角一：統計與判定規則（rr2_stats）— must_change

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| S2-M1 | 證據分級只看 recall_ok，不看時段數：p＝0.52 時 2／5／10 窗被判 clean 的機率 23%／14%／4.3%；`spc_blind=None` 也算 verified | **接受**。clean 標籤依漏判上限 `clean_miss(drift_recall, n)` ≤ 5% 才寫「乾淨回來了」，否則「沒看到持續偏移（…約 Y% 會看起來這樣）」並註明兩個假設未驗證；`spc_blind is None` 歸 unverified。**與 Q-R1 並存**：判定代碼維持 2 段門檻（使用者裁決），標籤措辭依漏判上限分級；偵測率高的模型在 2–4 段時仍寫「乾淨回來了」＋Q-R1 橘字。**不採**「5% 沿用 TARGET_FPR 常數」：漏判與誤報意義不同，另設同值常數 `MAX_MISS_FOR_CLEAN`。本設計重算（含 frequent_singles 後）：p＝0.52、n＝5 為 13.8%（紅隊 14%）、n＝10 為 3.9%（紅隊未含 frequent_singles 為 4.3%） | §2.4、§8.1 註腳、T-R1b、T-R8a |
| S2-M2 | 回歸期之後再多單次超標或被打斷的超標都判乾淨，與 S-M4 的論證矛盾 | **接受**。新增 `frequent_singles`：以 p0＝TARGET_FPR、α＝1% 的二項尾機率定 `max_singles(n)`；不開案、不改燈號。重算：真正乾淨（≤ 5%）被誤歸 ≤ 0.1%；弱殘留 p＝0.3、n＝16 被判 clean 17.9% → 12.8% | §2.2-4、§2.3、§3.4、T-R1 |
| S2-M3 | early_single 沒有時間範圍；「約 4%」用樣本內超標率且低估 | **接受**。H＝5，但**不沿用** `LOW_EVIDENCE_WINDOWS` 這個名字（兩個用途意義不同），另設同值常數 `EARLY_SINGLE_HORIZON`；超過 H 歸 drift_later；同一 H 用在待辦加註（drift_later 起點超過 H 不加註）。重算：誤歸 4.0%／9.7%／19.0%（p0＝2／5／10%）→ 0.1%／0.6%／2.3%；暫態情境 26.5% → 0.5%（紅隊報 15%，情境設定不同；本設計的暫態＝只有第 1 窗 25%）。代價 residual 66.3% → 54.7%，移到 drift_later、不移到 clean。「約 4%」刪除 | §2.2、§3.4、§5.3、§11-8、T-R1、T-R21 |
| S2-M4 | 「還留著偏移」不區分已解除（`XX......`） | **接受**，但**解除規則擇 `episodes.incident_episodes`**（監控定稿 §7.1：正常段解除、unavailable 不結束），不擇紅隊提的 `runner.alarm_episodes`（遇 unavailable 就 interrupted）——理由：使用者在待辦卡片看到的「異常已解除」用的是前者，兩處要一致（Rule 7）。做成旗標 `recovered`（代碼仍 4 種，不新增代碼），標籤「回來時有持續偏移，第 N 段起告警已解除（偏移不一定已消失）」，統計列分開計數；開段時帶改判字尾。★ 本設計重算：250 段中 18 段帶此旗標，其中 **13 段真值仍是殘留**（告警偶然中斷一段，如 `XXX.XXXXX.`），所以不採紅隊「已恢復」的措辭，只說告警已解除，並列入 §11-16 | §2.2、§2.3、§2.5、§8.1、T-R1、T-R18 |
| S2-M5 | 沒有訓練列時 B 段會被判成「由 A 換回 B」 | **接受並簡化**：訓練列不合法一律 `reentry_unavailable="no_training_rows"`、不判定；同時刪掉第一輪的 `reentry_baseline_unknown`（那一案只處理了建模段偏樂觀，沒處理 B 段） | §1.2、§4.2、§8.1、T-R4b |
| S2-M6 | 統計把握誇大：12 段乾淨資料重疊（約 23 窗），58 組多為重複計數；T-R5 的段外 fpr_ok 與 clean 是同一段；missed 與漏判耦合 | **接受**。撤回所有二項上限與「58 組 0 代價」；明寫資料覆蓋範圍與有效樣本約 4–5 段；T-R5 改名「一致性檢查」並改寫 WHY（拿掉樣本外 fpr_ok 斷言，因為它和 clean 是同一段資料）；§0-3、§2.4、§11-2 寫明「驗收與判定同段，到現場不會自動成立」。本設計核對 `tep.generate`：乾淨段 [3000+g, 3300+g)、殘留段 [3300+2g, 3600+2g)，與紅隊一致 | §0-3、§2.4、§3.1、§11-2、T-R5 |

### 視角一：should_change

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| S2-S1 | prev_alarm 改用前一段最後一個期間狀態；多產品時用前一段實際產品 | **部分接受**：改成「最後一串持續告警到該段結束未解除」（解除規則同 recovered），`XXXU`、`XXX` 成立；文字用前一段實際產品。**不採**紅隊對 `XXX.X` 的期待：依待辦同一條規則它第 4 段已解除，判成立會與待辦卡片矛盾；改在根據句註記「換線前最後一段單次超標」 | §5.4、T-R18c |
| S2-S2 | 資料以 B 開頭應歸 data_start；多產品 A↔C 的「換回」語意 | **接受**。j 不存在一律 data_start；新增 `first_run`（r 的產品在之前的可評分列從未出現）。stream 用 carry 的 `seen_products` | §1.2、§4.6、T-R3 |
| S2-S3 | 停機時間差要排除跨機台相鄰列 | **接受**，並擴大到「之間的產品、模式」也只看同機台（同一理由） | §1.2、§4.1、§4.6、T-R3 |
| S2-S4 | stream 的 segment_causes 存當時門檻；證據用評回歸期那個 epoch 的模型 | **接受** | §2.5、§4.6、T-R19c、T-R20 |
| S2-S5 | watch 只用分段，「完整可判讀窗數」要改「完整窗數」，並說明有 U 時提示消失但判定仍 too_short | **接受**（與 R2-S9 合併） | §4.2、§5.2、§11-14 |
| S2-S6 | excluded 原因只看 SEG_STOP，與回歸段原因口徑不一 | **接受列待清理**（Rule 3：不在本設計改 excluded 規則） | §11 待清理 |
| S2-S7 | T-R5s 標籤斷言不可能失敗；`X....` 是偶然型態 | **接受**。WHY 改為只鎖判定代碼，標籤分級交 T-R8a；種子 0 加型態前置斷言 | §3.3、T-R5s |
| S2-S8 | 「5 窗 2 次約 0.4%」用樣本內率 | **接受**。改寫範圍 0.4%／2.3%／8.2%（單窗 2／5／10%） | §2.2 |
| S2-S9 | m＝max(k, 2) | **接受**（與 Q-R1 一致） | §2.1、T-R1 |
| S2-S10 | T-R19 加改門檻情境 | **接受**，獨立成 T-R19c | §9 |

### 視角二：範圍、相容與可實作性（rr2_scope）— must_change

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| R2-M1 | A1 的測試用到 A2 才有的 `reentry_block`、CSV | **接受**。A1 只斷言純函式與 `score_timeline` 輸出（含 `verdict_text` 字串）；區塊、CSV 斷言全部移到 A2；T-R8 拆成 T-R8a（純單元，A1） | §9、§10 |
| R2-M2 | C 的 stream 部分依賴 B 與監控批次 6（M22：stream 不走 `_score_current`） | **接受**。拆 C1（static，依賴 A1）／C2（stream，依賴 B、C1）；T-R23 拆 a／b | §5.2、§9、§10 |
| R2-M3 | watch 在 `_score_current` 的 try 裡，出錯會讓燈號變灰；`assets_overview` 沒抄 `reentry_watch` | **接受**。`_reentry_watch_safe` 自己捕捉例外、只寫 `reentry_watch_error`；`assets_overview` 明寫抄兩個鍵；T-R23a 加 monkeypatch 拋例外情境；§14 補檔案 | §4.2、§5.2、§14、T-R23a |
| R2-M4 | 門檻 slider 重畫時標記消失；改 tl-store 格式會撞工作區分支 | **接受 (a)**：判定寫進 point 欄位（`annotate_points`），`_timeline_fig` 簽名與 tl-store 格式都不變；T-R15 加 `_recolor` 斷言。不採 (b) 另開 Store：多一個 State、多一處同步 | §4.1、§4.5、T-R6b、T-R15 |
| R2-M5 | A2 要容許缺欄位；「沒有資料」不能寫成 0 次 | **接受**。新參數一律有預設值的關鍵字參數、一律 `.get`；缺 `reentries` 寫「沒有判定資料」；`_run` 查不到模型紀錄＝unverified；A2 驗收條件列出既有測試檔一行不改 | §4.3–§4.5、§9（A2 驗收條件）、T-R18f |
| R2-M6 | D 批 commit 訊息「意圖已承接」說過頭 | **接受**。§7.4 逐條去向表（新版承接／test_api 端點層／隨舊畫面退場／暫無承接），未逐條核對者標 NOT VERIFIED；第三類寫進 startup_manual 與 requirements_spec FR-10 | §7.3、§7.4、§10 |
| R2-M7 | 保留 API 等於繼續提供使用者要淘汰的「只看產品代號」換線標記 | **接受揭露，保留決定照 Q-R4**（使用者裁決優先）：deploy_guide、startup_manual、`api/schemas.py` 欄位說明寫明舊規則；`detect_reentry_campaigns` 列待清理；T-R26。Q-R4 裁決時使用者還沒看到這個衝突，所以把「要不要拿掉這兩個欄位」列為新待決 Q-R6（建議保留＋標示，未答前照建議做） | §4.8、§7.2、§11、§12.2 |

### 視角二：should_change

| # | 意見 | 處理 | 落點 |
|---|---|---|---|
| R2-S1 | 文件漏列：`frontend/__init__.py`、deploy_guide 範例註解、data_model_lifecycle 兩處已知缺陷 | **接受** | §6.1、§6.2、§7.1、§7.3 |
| R2-S2 | 驗收區「含換線後乾淨回來的段」與新標籤同詞異義 | **接受**，並一併改加強檢查說明裡同類的「換線乾淨回來的時段」（同一理由） | §4.3、T-R18h |
| R2-S3 | `_capture_legacy` 會封存 `reentry` | **接受**（剔除所有 `reentry*`，放 A1） | §4.7、T-R6c |
| R2-S4 | 待辦欄區間應用第一個期間的 `[start_ts, last_seen_ts]`、多件取最早 | **接受** | §5.1、T-R18b |
| R2-S5 | `between` 累加器應在每個可評分列清空 | **接受** | §4.6、T-R19b |
| R2-S6 | CSV 的 `reentry_zh` 不能自己另寫文字 | **接受**：point 帶 `reentry_zh`（由 `verdict_text(short=True)` 產生），CSV 直接讀；`timeline_to_csv` 不再需要 `evidence` 參數 | §4.2、T-R16 |
| R2-S7 | 負向斷言補前置斷言；T-R25 加文件掃描 | **接受** | §9 共用規則、T-R5b、T-R6、T-R16、T-R12、T-R25 |
| R2-S8 | T-R7 要用 `registry.register` 自訂資料集並取消註冊 | **接受** | T-R7 |
| R2-S9 | watch「完整窗數」用詞 | **接受**（同 S2-S5） | §5.2 |
| R2-S10 | 回歸段起點直線與 P0-8 虛線疊在同一 x | **接受**：取代該處虛線；與監控定稿的換模型線同 x 時合併標註。既有 `test_realtime_figure_marks_segment_breaks_without_changing_traces` 不受影響（假點沒有 `reentry_mark`） | §4.4、T-R14 |
| R2-S11 | `stop_gap_minutes` 沒有預設值要寫明是刻意的 | **接受** | §4.1 |
| R2-S12 | 依賴寫到批次層級，讓 A1、D 早落地 | **接受**：A1 只依賴 stopgap；A2、C1、D 不等監控；A3 依賴監控 2、3；B 依賴監控 6（含 4）；C2 依賴 B | §10 |

### 使用者裁決（2026-10-08）的處理

| 裁決 | 原 open question | 處理 |
|---|---|---|
| Q-R1 | §12 Q-R1 | 寫入 §2.1、§8.1；刪除 open question；與 S2-M1 並存方式見上 |
| Q-R2 | §12 Q-R2 | 寫入 §1.2、§1.3、§8.1；刪除 open question；收合規則與 Q-R5 合併為「too_short 一律收合、依原因分列」 |
| Q-R4 | §12 Q-R4 | 寫入 §7；刪除 open question 與附加批次 D2、T-R24、T-R25b；新增揭露（R2-M7）與待決 Q-R6 |
| Q-R5 | §12 Q-R5 | 寫入 §3.5、T-R12（原建議 (a)）；刪除 open question |

### 對帳：我漏的／我審錯的（第二輪）

- **漏**：clean 標籤沒考慮時段數（S2-M1）；回歸期之後的頻繁單次超標（S2-M2）；early_single 沒有時間範圍（S2-M3）；已解除的殘留仍標「還留著」（S2-M4）；沒有訓練列時 B 段被當回歸（S2-M5）；跨機台時間差（S2-S3）；資料以 B 開頭（S2-S2）；A1 測試依賴 A2（R2-M1）；C 的 stream 依賴（R2-M2）；watch 例外會讓燈號變灰、首頁拿不到提示（R2-M3）；slider 重畫丟標記（R2-M4）；缺欄位相容與「0 次」說法（R2-M5）；保留 API 的舊規則衝突沒攤開（R2-M7）；`_capture_legacy` 會封存判定（R2-S3）；文件漏列（R2-S1）。
- **審錯**：把重疊資料當獨立樣本給二項上限、把 58 組重複計數當代價為 0、把 T-R5 當獨立 DoD-3 證據（S2-M6）；「約 4%」用樣本內率（S2-M3）；「0.4%」只寫樣本內（S2-S8）；D 批「意圖已承接」（R2-M6）；§5.1 區間與 upsert 不一致（R2-S4）；`between` 清空時機（R2-S5）；T-R5s 的 WHY（S2-S7）；「完整可判讀窗數」（S2-S5）。
- **本輪自己重算時發現**：(1) 位置 1000 的整段模型 `spc_blind=False`，第一輪定稿 §3.1 把它列在「驗收 True」裡、沒注意到它的 clean 標籤其實會是 not_hidden；(2) 第一輪 `final\agg.py` 對 `full600` 的驗收對應取同名資料集的最後一個模型（同一份 registry 有整段與自動選段兩個模型），本版 `agg2.py` 改依建立順序對應；(3) 漏判上限不隨 n 單調（`max_singles` 跳階），原本想在 T-R1b 斷言遞減，改成鎖數值。

---

## 18. ★★ 本輪處理表（第三版；獨立核對 GAP＋使用者裁決 Q-R6／Q-R7＋主代理裁定）

來源：獨立核對者 workflow wf_fc0be8f6-fbd（journal type=result、verdict=GAPS，12 條 gaps）；使用者 2026-10-08 裁決 Q-R6、Q-R7；主代理裁定「Q-R2 收合只限停機、其餘 GAP 照核對者修法」。全部照做，沒有不採的項目；與核對者修法不同之處在「處理」欄寫明。

### 18.1 核對者 GAP

| # | GAP（摘要） | 處理 | 落點 |
|---|---|---|---|
| GAP-1 | 「漏判上限」其實是點估計：drift_recall 只量約 5 窗，5/5 代入算出 0%；T-R5 斷言 5 段寫「乾淨回來了」、§2.4 說偵測率 1.0 時 2–4 段算出 0，都是把點估計說成上限 | **照修法 (a)，使用者 Q-R7 裁決採用**：用 `acceptance["drift"]` 的 `single`／`scored` 算單側 95% Clopper–Pearson 下限（沿用 `activation.fpr_lower95`）代入；schema 1／沒有 scored → unverified。重算：5/5 下限 54.9%，n＝2 為 20.3%、n＝5 為 11.4%；4/5 下限 34.3%，n＝10 為 20.7%（與核對者獨立重算一致）。全文改稱「漏看估計」，不再寫「上限」「不超過 5%」。§2.4 查表改以「抓到／時段」為列並加「最少時段數 M」；§3.2 標籤重算（每段 5 窗的示範試算 0 段「乾淨回來了」，10 窗 9/9）；T-R1b、T-R8a 數值重算；**T-R5 改斷言「沒看到持續偏移」「約 11%」「至少 8 個時段」**，「乾淨回來了」改由每段 10 窗的 **T-R7**（驗收 10/10、M＝4）斷言。**另加（設計者擇定）**：單調化——只有 n ≥ M 才寫，避免估計不單調造成「9 段寫、10 段不寫」，比裁決文字更保守（§2.4、§12.1） | §0-2、§0-3、§2.1、§2.4、§2.6、§3.2、§4.1、§8.1、§11-3／4／4b、T-R1b、T-R5、T-R7、T-R8a、T-R18 |
| GAP-2 | TARGET_FPR 不是「驗收允許的單窗超標率上限」：驗收看持續告警口徑、`lower` 規則只有下限 > 5% 才擋 | **照修法**。p0 改稱固定參考值、另設常數 `FREQUENT_SINGLES_P0`（不再「借用」TARGET_FPR 的意義）；「真正乾淨被誤歸 ≤ 0.1%」改為「**如果**單窗率 ≤ 5%」；§3.4、§11-6 補單窗 10%／20% 的比例（10%：n＝50／100／200 為 1.6%／3.3%／3.6%；20%：n＝20／50／100 為 2.8%／5.0%／1.7%，更長時主要被持續誤報歸到較晚才確認）；畫面 frequent_singles 那句附這個模型驗收量到的單窗率（`normal_single`）；§13-2 的理由改寫 | §0-2、§2.2-4、§2.2 理由、§3.4、§4.1、§8.1、§11-5／6、§13-2、T-R18 |
| GAP-3 | Q-R1 與漏看分級「並存」是設計者自行認定，實質另立依模型而變的最少段數，應交使用者 | **已交使用者並裁決（Q-R7）**；段數依信賴下限重算（5/5→8、10/10→4、9/10→7、8/10→11、4/5→21、3/5→63、20/20→2）並寫進 §2.4 查表與白話；§12.1 Q-R1 列改寫 | §2.4、§12.1 |
| GAP-4 | Q-R2 收合被擴大成「too_short 一律收合」 | **照主代理裁定**：只收合「原因只有 `stop`」的 too_short；換產品、停機＋換產品、維修的 too_short 逐筆列（每筆有「根據幾個時段」），沿用 20 筆上限與截斷；T-R18e 重寫（兩個情境）；UCI 的代價寫進 §0-8、§11-9 | §0-8、§1.3、§8.1、§11-9、§12.1、T-R18e |
| GAP-5 | 批次 D 沒搬任何意圖測試；§12.1「已承接」與 4 條 NOT VERIFIED 矛盾；#4 對到的是另一個意圖 | **照修法**。§7.4 加規則：資料層仍存在的意圖找不到逐條對應時必須補寫、不得改列第三類。本版設計者讀兩邊測試：#9、#17 資料層有承接（#9 另補「正常窗越限少」斷言）；**#3、#4 沒有逐條對應 → 新增 T-R27**（`score_timeline` 子分數三層＋偏移窗 L2 低於 golden；`window_detail` golden 窗越限比例低於偏移窗）。§12.1 改寫，不再說「已承接」 | §7.4、§9 批次 D、§10 D、§12.1、§13-6、§14 |
| GAP-6 | §0-2「確認」與 §2.2 onset＜H 矛盾 | **照修法**：§0-2 改「開始」 | §0-2 |
| GAP-7 | §8.1 範例 5 段卻有橘字 | **照修法**：範例改 4 段（並把該列的數字改成 Q-R7 下的 14%）；T-R18 加 n＝4 有橘字、n＝5 沒有 | §8.1、T-R18 |
| GAP-8 | drift_later＋recovered 的標籤與統計位置沒定義 | **照修法**：標籤「回來後較晚才確認偏移，第 N 段起告警已解除（偏移不一定已消失）」；統計列另列「較晚才確認、告警已解除」一格；§2.3 加 `..XX..`、`...XX.`；T-R1、T-R18 各加一例 | §0-2、§2.3、§8.1、T-R1、T-R18 |
| GAP-9 | `verdict_text` 拿不到進行中／靜態的區別 | **照修法（擇 item 欄位案，不擇加 `stream` 參數）**：`reentries(..., stream=False)` 讓 item 帶 `open`（只有 stream）與 `at_data_end`／`data_end_ts`（只有靜態），兩者互斥；`verdict_text` 只讀 item 決定字尾與 `unconfirmed_tail` 三種句子。理由：item 也要進 CSV 與 point，帶狀態比每個呼叫端記得傳參數不易出錯，`verdict_text` 簽名不變 | §2.4、§2.5、§4.1、§8.1、T-R18 |
| GAP-10 | 沒有產品欄會被誤歸 no_training_rows；watch 在 no_training_rows 沒寫 | **照修法**：新增 `training_rows_ok`（只看訓練列缺少／空／越界）；沒有產品欄但訓練列合法 → 照常分析，只會有 stop／nonsteady，建模段照訓練列排除；`watch` 在 no_training_rows 回 None；T-R4b 加「沒有產品欄、只有停機」並前置確認走的是那條路徑 | §1.2、§4.1、§4.2、§8.1、T-R4b |
| GAP-11 | `truth_label(gt, start, end)` 產生不了 clean_reentry，A2「一行不改」做不到 | **照修法（擇改簽名）**：`truth_label(gt, frame, start, end)`，原樣搬 HEAD `region()` 的四分組；docstring 註明是測試用真值分組；A2 驗收條件允許為取得 `(ds, gt)` 加一行 `registry.build` | §6.2、§9 A2 驗收條件 |
| GAP-12 | T-R6 沒指定種子（種子 0 前置會失敗）；T-R5b 沒寫自訂資料集與取消註冊 | **照修法**：T-R6 用種子 1；T-R5b 用 `registry.register(..., overwrite=True)`＋`registry._BUILDERS.pop(name, None)`（repo 既有慣例）；T-R7 同樣寫明取消註冊 | T-R5b、T-R6、T-R7 |

### 18.2 使用者裁決與主代理裁定

| 裁決 | 處理 | 落點 |
|---|---|---|
| Q-R6（保留 API 的兩類欄位並標舊規則） | 從待決移到已裁決；第二版的預設做法（標示、不改回傳值）即為裁決內容，程式與測試（T-R26）不變 | §0-7、§7.2、§12.1 |
| Q-R7（保守措辭） | 見 GAP-1、GAP-3；畫面註腳白話寫三個假設；橘字新增「舊版驗收」與「偵測率證據有限、要至少 N 段」兩句 | §2.4、§8.1、§11 |
| 主代理裁定（Q-R2 收合只限停機；其餘 GAP 照修法） | 見 GAP-4 與 18.1 其餘各列 | 18.1 |

### 18.3 對帳：我漏的／我審錯的（第三版）

- **審錯（第二版）**：把點估計叫「漏判上限」並寫「機率不超過 5%」（GAP-1）；把 TARGET_FPR 說成驗收保證的單窗率（GAP-2）；自行宣布與 Q-R1「並存」而沒交使用者（GAP-3）；把 Q-R5 的技術裁定併進 Q-R2 擴大收合範圍（GAP-4）；§12.1 說「意圖已承接」與自己的 NOT VERIFIED 矛盾，#4 對錯測試（GAP-5）；§0 與 §2.2「確認／開始」不一致（GAP-6）；§8.1 範例違反自己的橘字規則（GAP-7）。
- **漏（第二版）**：drift_later＋recovered（GAP-8）；`verdict_text` 的進行中／靜態介面（GAP-9）；沒有產品欄的路徑與 watch 的回傳（GAP-10）；`truth_label` 簽名做不到 clean_reentry（GAP-11）；T-R6 種子與 T-R5b 的資料集作法（GAP-12）。
- **本輪重算時自己發現**：(1) `acceptance` 存檔的鍵是 `"drift"`（`AcceptanceReport.drift_stats` 經 `schema2_fields()` 改名），裁決文字的「drift_stats」在 dict 裡找不到——已在 §2.1 寫明鍵名，避免實作者照字面讀到 None 而把所有模型當未驗證；(2) Q-R7 下漏看估計同樣不隨 n 單調（8/10：n＝9 為 4.9%、n＝10 為 5.3%），改採單調化的最少時段數；(3) 逐 n 掃 200 段每個模型約 0.7 秒，區塊掃描＋快取降到約 15 毫秒（`calc3c.py`、`calc3d.py`）；(4) 自動選段每段 10 窗那 3 組在第二版寫「乾淨回來了」，下限下是驗收 8/10（M＝11）與 6/10，應寫「沒看到」——第二版的點估計規則讓它們過關；(5) 製作本檔時曾因 shell heredoc 吃掉反斜線，把兩處路徑寫成控制字元，已修正並以腳本掃描全文確認沒有控制字元（流程問題，不影響設計內容）。
- **仍未經獨立複核**：本版的 Q-R7 實作細節（單調化、鍵名、`fpr_lower95` 用於偵測率）、GAP-10 路徑、T-R27 的 L2 鑑別在 synthetic 上是否成立——列 §13 第 6–8 點，A1 前派第三輪紅隊。
