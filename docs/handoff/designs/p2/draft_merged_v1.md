# P2 定稿設計：品質路徑、批次品質分析、主管數字、通知內容、成績單（P2-1～P2-7）

- 日期：2026-10-10。總設計者整合設計 A（P2-1～3）、B（P2-4）、C（P2-5～7）與三個獨立紅隊（統計嚴謹度、現場落地、簡單性與可交接）。
- 狀態：**設計定稿候選，等使用者裁決 §15 的 U1～U11**。裁決前，§11 批次表中標「等裁決」的批次不能動工；不需裁決的批次可以先做。
- 基準程式：分支 `fix/p0-2026-10` @ `92a666c`（`3ea970c` 已提交 P1-6 A1 的 `deploy/reentry.py`）。工作樹另有別人未提交的 `frontend/demo_app.py`、`tests/test_monitor_stream.py` 改動，行號可能偏移：**一律以「檔案＋函式名」定位，文中行號只是參考**。
- 本設計者唯讀，沒有改 repo。實驗腳本與輸出都在暫存區（附錄 A 有完整清單與重跑方式）。

---

## 0. 給接手者（Codex 或人）：閱讀順序、優先順序與檔案

1. **優先順序**：`docs/handoff/decisions_log.md`（使用者裁決）＞ 本檔 ＞ 隨附的原設計 `design_A.md`、`design_B.md`、`design_C.md`。原設計中與本檔不同的地方一律以本檔為準；本檔沒有重述的實作細節（例如 IndPenSim 欄位清單、精靈元件 id），照原設計的對應章節（本檔都有標章節號）。
2. **主代理放進 repo 時**請一併複製（否則接手者找不到數字出處）：
   - 本檔 → `docs/handoff/designs/p2/design_final.md`
   - `design_A.md`、`design_B.md`、`design_C.md` → `docs/handoff/designs/p2/`
   - 實驗腳本與輸出 → `docs/handoff/designs/p2/experiments/{A,B,C,F,R_stat,RT_field,RT_simp}/`（只複製 `.py`、`.json`、`.log`；不複製 `data/`、`models/`、`hi_data/`、`hi_models/` 等暫存資料夾）
   - 並更新 `docs/handoff/README.md` §2.2，指向本檔 §11 的批次表。
3. 每批照 `docs/handoff/batch_protocol.md`（先寫測試→紅→實作→`pytest tests/` 全綠→mypy 淨新增 0→變異測試→≥2 視角獨立複審→devlog→commit）。本檔 §12 另加 P2 專用規則（種子、信賴界、完整網格）。
4. 跑任何會 import `frontend.demo_app` 或建立工作區的腳本前，先把 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 設到暫存目錄並 assert；不得建立指向 repo `data/` 的連結；不得動使用者資料（`docs/handoff/README.md` §4）。
5. **偵測器數學**：`src/health_index/detectors/`、`health.py`、`interface.py`、`y_health.py` 的公式本輪**一律不改**（U7 選 (b) 才會改 `y_health.py` 的帶寬，見 §4）。會動到判斷數學的只有兩處，都列為使用者裁決：`y_history.py`（G1 門檻怎麼定，U1–U3）與 `batch_avm/`（批次三個計算修正，U9）。
6. 文獻：`docs/literature_crossref.md` 是唯一真相。本設計用到的 CUSUM、常態分數、AR／ARMA 配適、Clopper–Pearson、Bonferroni、留出（交叉）殘差界線、QSAR leverage、Sakoe–Chiba、同等誤報比較、Newey–West 長期變異數等方法，crossref **NOT FOUND**，一律不宣稱文獻背書，只靠本設計的模擬與實測（附腳本）。查得到的：Barber et al. 2021（CV+，VERIFIED，crossref L37）、Nomikos & MacGregor 1994／1995（crossref L53–54；但「新批 F 界線公式出自該文」NOT VERIFIED）、Goldrick et al. 2015／2019（IndPenSim，L65、L70–71；欄位語意細節 NOT VERIFIED）、Rieth et al. 2017（TEP 補充資料，L62）。

---

## 1. 白話摘要（給使用者，30 秒）

| 項目 | 現在的問題（實測） | 這次怎麼改 | 做完怎麼驗收 | 要您決定 |
|---|---|---|---|---|
| P2-1 化驗值偏移檢查（G1） | 只有批次分析用到；連續製程完全沒有。沒有偏移時每 200 筆化驗值就有 37% 機會誤報，化驗值前後相關時（工廠常態）87%～100%。偏移修好後警報還會一直亮好幾百筆。 | 門檻改成「建模時依這條線化驗值的起伏方式，用電腦模擬算出來」，讓誤報接近您設定的值；可以在關案時宣告「已校正，重新開始累計」；接到產線頁與待辦。 | 多種起伏方式的模擬資料、每種數十到數百個新種子：誤報都在設定值附近；偏移仍抓得到；修好後宣告重來就不再亮。 | U1、U2、U3、U4 |
| P2-2 品質預測 | 化驗值本來就預測不了的資料（TEP）照樣畫一條平平的預測線；化驗值稀疏時「實際值和預測比對」從來沒跑過；圖例寫「conformal 約 90%」，實測只有 82%–88%。 | 建模時測預測力，不夠就不畫並講原因；化驗值少時累積 5 筆比一次；圖例照實寫、附實測覆蓋率。 | 可預測資料（化驗值 ≥ 50 筆）上預測線跟著實際值走；預測不了的不畫平線；稀疏資料上比對真的有跑。 | U5、U7 |
| P2-3 預測超出經驗範圍 | 換到產品 B 時下鑽仍顯示「預測 48.85」，沒說不可信。 | 預設收起數字、標「預測不可信」，用實際值與正常範圍列出是哪個參數超出；批次報告同一規則。 | 產品 B 的時段在所有畫面與後端都沒有預測數字。 | U6 |
| P2-4 批次品質分析 | IndPenSim 要自己寫轉檔；正常批 10 批有 8 批被標「需確認」；報告看不到參數；首頁看不到。 | 選單直接有 IndPenSim、依批號切批；修三個「算錯」的地方（不是門檻太嚴）；報告每批寫結論與主要參數；首頁加報告摘要（不亮燈）。 | IndPenSim 不用轉檔就能跑完；正常批 8/10 → 2/10，故障仍 9/10；「每支參數都正常、只有關係變了」的偏移仍抓得到。 | U9、U10 |
| P2-5 主管數字 | 後端有算、畫面不顯示；平均處理時間被「忽略」「刪產線」的案灌大（15 小時被算成 307 小時）。 | 待辦頁上方一列數字（含中位數、件數、各產線小表）；處理時間只算真正處理完的。 | 不用匯出 Excel 就看得到。 | U11 |
| P2-6 通知內容 | 連續製程待辦沒有任何通知內容。 | 每張待辦卡可預覽「接上 Email 後會寄什麼」：時間、產線、產品、偏高偏低（含實際值與正常範圍）、從哪段開始偏、現在還在不在。不寄信。 | 卡片上看得到完整預覽。 | U11 |
| P2-7 成績單 | 官方測試全部「通過」，但正常不亂報是拿建模資料自己考自己、只挑一個會過的種子。 | 一行指令產出成績單：在沒用過的正常資料上量誤報、多個種子全部過才算過、與誤報對等的管制圖比早晚、IndPenSim 與 G1 都有卡；沒過的先列出來。 | 成績單一鍵產出；沒過、證據不足的項目照實列。 | U2、U11 |

**最重要的三件事（請先看）**：
1. G1 的「化驗值本身會慢慢起伏（製程慢變＋化驗誤差）」情況：要把這種起伏當正常（誤報守得住，但小偏移常抓不到），還是當可疑（小偏移抓得到，但誤報會是設定值的 2–4 倍）——U1。
2. 自家資料（檔案、API、資料管理）的線**目前根本沒有化驗值**，所以 P2-1～P2-3 這一輪只會在示範資料上看到效果；自家資料線會明寫「沒有化驗值，不適用」——U8。
3. 成績單會照實出現「未通過／證據不足」（例如 TEP 保時序的正常資料只夠證明誤報 ≤ 8.7%，不夠證明 ≤ 5%），這是資料量限制，不是做壞。

---

## 2. 全案共通規則（每一批都適用）

### 2.1 判斷數學的變更清單（Rule 3：骨架穩定；都要使用者同意）

| 位置 | 變更 | 影響 | 裁決 |
|---|---|---|---|
| `src/health_index/y_history.py`（G1） | 門檻改為模擬校準、校準長度可由呼叫端給、可在指定位置重新累計、狀態語意改「目前是否告警」 | 連續製程 G1（新接）、批次精靈 G1、批次殘差監控（G2，`batch_avm/residual.py` 重用 G1） | U1、U2、U3 |
| `src/health_index/batch_avm/mapping.py`、`applicability.py`、`attribution.py`、`residual.py` | 關係檢查改在原特徵空間＋留出界線（排除離群基準批）、leverage 改 PLS 潛在空間、三處域閘一致 | 只有批次分析；主判斷鏈不受影響 | U9 |
| `src/health_index/y_health.py` | **本輪不改**；U7 選 (b) 時帶寬改 CV+（`detectors/conformal_cv.py` 已有） | 連續製程 Ŷ 帶寬 | U7 |
| `detectors/`、`health.py`、`interface.py` | **不改** | — | — |

### 2.2 統計口徑（全案一致）

- 所有「誤報率／抓到率的信賴界」一律用 **Clopper–Pearson 單側 95%**，程式重用 `deploy/activation.py::fpr_upper95`、`fpr_lower95`（不要另寫）。例：0/59 → 上限 5.0%；0/33 → 8.7%；2/10 → 上限 50.7%；7/10 → 下限 39.3%。
- 「通過／未通過／證據不足」三態：通過＝上限 ≤ 目標；未通過＝下限 > 目標；其餘證據不足（與啟用關卡 Q1(c) 同一套說法）。
- 時段之間前後相關時，信賴界偏樂觀；凡是用相鄰時段算的上限，畫面與成績單都加這句。

### 2.3 種子與容許值（統計紅隊：不得用設計時挑過的種子當測試）

| 用途 | 種子範圍 |
|---|---|
| 設計 A 的實驗 | 50000+、51000+ |
| 總設計者實驗（`F\`） | 70000–72999 |
| 紅隊實驗 | 90000+ |
| **新寫的測試** | **80000–89999**（每條測試寫明用哪一段） |

- 測試的容許值一律**現在就寫死**為信賴界規則（不是「實作者先跑再定」）：例如 G1 誤報「這一格 N 次中誤報 k 次，CP 下限 ≤ 1.5·α 才算過」。
- 已知不達標的格子用 `@pytest.mark.xfail(strict=True, reason="已知限制：…（出處 F\exp_f1_fa.json）")`：哪天實作意外變好，strict 會讓測試失敗，逼人更新文件——不准為了全綠而放寬容許值。

### 2.4 完整網格與執行時間（簡單性紅隊；使用者擔心算力）

- G1 的多種子測試分兩種規模：預設（每次 `pytest tests/` 都跑）＝縮小網格（約 4 格 × 30 種子，約 1 分鐘）；完整網格由環境變數 `HEALTH_INDEX_FULL_GRID=1` 打開（約 5–8 分鐘）。**不用 skip**：預設也一定跑，只是格子少（Rule 12：不得跳過測試卻說通過）。
- 規定：P2-G1 那一批、以及之後任何改到 `y_history.py` 的批，commit 前必須用 `HEALTH_INDEX_FULL_GRID=1` 跑一次，devlog 寫出每格數字。
- 成績單（P2-7）是離線工具，不受 Rule 6 線上成本限制；耗時實測後寫 devlog。

### 2.5 種類對照（全站一張表；三個紅隊一致）

`deploy/notices.py::KIND_ZH = {"process": "製程參數異常", "quality": "品質預測與實際不符", "g1": "化驗值偏移（只看化驗值）"}`。通知、主管數字（`kpi_summary`）、待辦清單（`frontend/fleet.py` 約 L301、`frontend/workbench.py` 的 kind 判斷）都讀這張表；不認得的 kind 顯示「其他（{kind}）」，**不得歸入製程**。

### 2.6 「預測不可信就收起數字」（連續與批次同一規則；U6）

越域、預測力不足、其他產品的預測值：一般畫面、待辦證據、通知、批次報告主表都不顯示數字，寫「預測不可信（不顯示）」與原因；工程師視圖可展開看（其他產品完全不給）。

### 2.7 自家資料線沒有化驗值（U8）

`workspace_datasets.build()` 的 Y 一律 NaN（約 L276、L322）、資料管理寫死 `quality_y='not_evaluated'`（`data_workspace.py` 約 L823）、檔案／API 資料來源（`deploy/ingest.py`）沒有化驗值欄、資料流監控不評 Y。所以 G1、品質預測、越域收數字在自家資料線**都碰不到**。本輪（U8 建議 (a)）這些線的產線頁品質區一律寫「這條線的資料沒有化驗值，化驗值偏移檢查與品質預測不適用」（T4-12）。

---

## 3. P2-1 化驗值偏移檢查（G1）：誤報校準、接到連續製程、重新開始累計、開待辦

> 來源：設計 A §2.1、§3.1–3.4、§4.1–4.3、§5.1、§7 T1–T3；統計紅隊（誤設、長期、成績單判準）、現場紅隊（重新設基準、短歷史、時間換算）、簡單性紅隊（批次短歷史）；總設計者實驗 E-F1。

### 3.1 現況（`92a666c`）

- `YHistoryMonitor`（`src/health_index/y_history.py`）：CUSUM 門檻＝`max(5.0, 1.5 × 歷史 Y 自跑 CUSUM 最大值)`；KS 層固定 p<0.01、連續 2 窗。都沒考慮化驗值前後相關，也沒有「誤報設定值」。告警後 CUSUM 不歸零；`summary.alarm` 的意思是「曾經響過」。
- 使用者：`frontend/batch_wizard.py::monitor_y_channel`（第 ⑨ 步）、`batch_avm/residual.py::fit_residual_monitor`（G2 殘差監控重用）、`batch_avm/lifecycle.py::run_phase`（只有測試在用）。連續製程（`deploy/demo.py`、`monitor.py`、首頁、產線頁）**出現 0 次**。
- 測試 `tests/test_y_history.py` 6 條各只用 1 個種子；換種子後「平穩不誤報」只有 60.5% 通過。
- 測試鎖 `test_pure_y_by_construction_no_detector_imports`：`y_history.py` 只能 import numpy／scipy／`.config` → AR／ARMA 配適要在 `y_history.py` 內自帶。

### 3.2 數據（全部附腳本；「誤報」＝線上 H 筆內至少誤報一次的比例）

**(a) 現行版（C0）**（設計 A `A\exp_p21_g1.py` → `exp_p21_g1_300_C0-C5.json`，300 種子）：m=200、H=200 時，獨立 0.367、φ=0.3 0.870、φ=0.6 0.993、φ≥0.8 1.000；φ=0.6 時 300 次中 238 次在偏移發生前就已經響了。

**(b) 校準版的選擇**。C8＝設計 A 採用版（常態分數、AIC 選 AR(1..3)、係數沿持續性方向推 1 個標準誤、模擬 1000 組取分位、兩層各 α/2）。C8P＝AR 最高階數 min(10, m/10)。C8A＝候選再加 ARMA(1,1)、AIC 選；C8G＝C8A 加守門（ARMA 的 AIC 要比 AR 好至少 2，且 |φ+θ| ≥ 0.2）。總設計者 `F\exp_f1_g1.py`（`F\g1_variants.py`），種子 70000+，100 種子／格，α=0.095（設定 2000 筆一次的舊口徑；新口徑 α=0.10 數字相近），「慢製程＋雜訊」＝AR(1) φ 加等變異白雜訊（統計紅隊提出的誤設情境）：

| 情境（每格 100 種子） | m | C8（只用 AR） | C8P（AR 階數放寬） | **C8A（AR＋ARMA 候選）** | C8G（ARMA 加守門） |
|---|---|---|---|---|---|
| 獨立 | 200 | 0.04 | 0.04 | 0.04 | 0.04 |
| φ=0.6 | 200 | 0.11 | 0.11 | 0.11 | 0.11 |
| φ=0.9 | 200 | 0.09 | 0.09 | 0.09 | 0.09 |
| φ=0.95 | 200 | 0.09 | 0.09 | 0.09 | （同 C8） |
| AR(2) (0.5,0.3) | 200 | 0.09 | 0.09 | 0.05 | 0.08 |
| AR(3) (0.3,0.3,0.2) | 200 | 0.10 | 0.11 | 0.09 | 0.10 |
| **慢製程 φ=0.95＋化驗雜訊** | 200 | **0.37** | 0.22 | **0.07** | 0.28 |
| 慢製程 φ=0.9＋化驗雜訊 | 200 | 0.23 | 0.17 | **0.04** | 0.16 |
| 獨立 | 60 | 0.07 | 0.08 | 0.08 | 0.07 |
| φ=0.6 | 60 | 0.09 | 0.08 | 0.10 | 0.10 |
| φ=0.9 | 60 | 0.16 | 0.17 | 0.17 | 0.16 |
| φ=0.95 | 60 | 0.26 | 0.24 | 0.26 | — |
| AR(2) | 60 | 0.17 | 0.19 | 0.17 | 0.17 |
| AR(3) | 60 | 0.20 | 0.24 | 0.18 | 0.20 |
| 慢製程 φ=0.95＋雜訊 | 60 | 0.56 | 0.52 | 0.42 | 0.56 |
| 慢製程 φ=0.9＋雜訊 | 60 | 0.45 | 0.43 | 0.39 | 0.43 |

（輸出：`F\exp_f1_fa.json`、`F\exp_f1_fa_g.json`；C8 欄與統計紅隊 `R_stat\r1_g1_misspec.json` 的 0.36、設計 A 的 0.06–0.11 一致。100 種子時每格的抽樣誤差約 ±0.03。）

偵測（m=200，偏移從第 50 筆開始，100 種子；格內「偏移前就響／200 筆內漏抓／延遲中位數」）：

| 情境 | C8（只用 AR） | **C8A（AR＋ARMA 候選）** | C8P | C8G |
|---|---|---|---|---|
| 獨立，1σ 階躍 | 1／0／13 | 2／1／13 | 2／0／13 | 1／0／13 |
| 獨立，2σ 階躍 | 1／0／5 | 2／1／5 | 2／0／5 | 1／0／5 |
| 獨立，150 筆內緩漂到 1.5σ | 1／0／77 | 2／1／77 | 2／0／77.5 | 1／0／77 |
| φ=0.6，1σ 階躍 | 0／3／58 | 0／3／58 | 1／2／58 | 0／3／58 |
| φ=0.6，2σ 階躍 | 0／0／15 | 0／0／15 | 1／0／15 | 0／0／15 |
| φ=0.6，緩漂 1.5σ | 0／7／110 | 0／8／109.5 | 1／7／109.5 | 0／7／110 |
| 慢製程φ=0.95＋雜訊，1σ 階躍 | 7／22／56 | **3／64／82** | 5／44／58 | 6／45／62 |
| 同上，2σ 階躍 | 7／0／23 | **3／29／58.5** | 5／9／29.5 | 6／17／25 |
| 同上，緩漂 1.5σ | 7／26／99 | **3／69／124.5** | 5／47／105 | 6／46／103.5 |

（輸出：`F\exp_f1_det.json`、`F\exp_f1_det_g.json`；種子 71000+。）

白話與定稿：
- 化驗值是 AR 型的前後相關（含 AR(2)、AR(3)）、歷史 200 筆時，四種做法誤報都在設定值附近（0.04–0.11），偵測也幾乎一樣。差別只在「**慢製程＋化驗雜訊**」：只用 AR 的 C8 誤報 0.37（設定的約 4 倍），加 ARMA 候選的 C8A 壓回 0.07，但代價是這類資料上的小偏移大多抓不到（1σ 階躍 200 筆內漏抓 64/100、2σ 漏抓 29/100）。這是取捨，不是做壞：化驗值本身會慢慢起伏時，「真的偏了」和「本來就會飄一陣子」在統計上很難分；要嘛接受較多誤報（C8），要嘛接受小偏移抓不到（C8A）。→ **交使用者 U1 決定**；建議 C8A（設定值說話算話，弱點在畫面上逐線揭露）。
- C8P（放寬 AR 階數）與 C8G（ARMA 加守門）都是兩頭不到岸：誤報沒壓住（0.22、0.28），偵測也變差。**不採用**。
- 歷史只有 60 筆時，任何做法在強相依（φ ≥ 0.9、AR(2)/(3)）下誤報都到 0.16–0.26，慢製程＋雜訊下 0.39–0.56：短歷史本來就估不出起伏方式。→ 畫面揭露（§3.7），測試寫成已知限制（T1-1x），成績單照實列。
- 長期變異數校正（Newey–West 一類）在 crossref NOT FOUND，未採用、未實驗。

**(c) 短歷史（批次情境）**：簡單性紅隊（`RT_simp\rt_g1_m20.py` → `rt_g1_m20.json`，200 種子）發現 C8 用「線上 200 筆」校準時，歷史 20 批、線上 40 批的 2σ 階躍 30 批內漏抓 29%、3σ 漏抓 20.5%（現行 C0 都是 0，但 C0 在 40 批內誤報 27.5%）。總設計者 `F\exp_f1_g1.py short`（`F\exp_f1_short.json`，100 種子）確認原因是**校準長度不對**，不是常態分數飽和：

| 歷史 m | 校準長度 | 誤報（40 批內） | 2σ 階躍：30 批內漏抓／延遲中位數 | 3σ 階躍 |
|---|---|---|---|---|
| 20 | 200（現設計） | 0.02 | 30／8 | 19／5 |
| 20 | **40（＝實際測試批數）** | **0.08** | **3／6** | **2／5** |
| 30 | 200 | 0.02 | 11／7 | 5／5 |
| 30 | **40** | **0.10** | **0／5** | **0／4** |

（改用 MAD 標準化代替常態分數，結果相近或略差：m=20、校準 40 時 2σ 漏抓 7／100。）→ 定稿：**校準長度由呼叫端給**（批次＝這次同產品測試批數）；常態分數不改。

**(d) 長期與修好之後**：
- 線上 2000 筆、沒有偏移、不歸零（統計紅隊 `R_stat\r1_g1_misspec.json`）：至少誤報一次的比例 獨立 0.35、φ=0.6 0.40、慢製程＋雜訊 0.85。→ 設定值只能寫成「每 200 筆化驗值內誤報機率 α」，不能寫「平均每 2000 筆一次」。
- 偏移修好後 CUSUM 仍持續告警的筆數（現場紅隊 `RT_field\rt_g1_field.json`，C8，50 種子）：+2σ 持續 40 筆後恢復 → 中位數 95.5 筆（φ=0）／43 筆（φ=0.6）；持續 100 筆後恢復 → 257.5／233.5 筆，p90 340–400 筆。化驗值每 4 小時一筆時，約是修好後還要再紅 16–43 天，會撞上 P1-M2 的「已關案紅框」。→ 定稿加「重新開始累計」（§3.3 的 `score(reset_at=)`、§3.5）。

**(e) tep_tp 示範**（設計 A `A\exp_p21_tep.json`）：正常基準 150 筆 Y，C8 選 AR(1)，h=13.18；乾淨回來段與殘留段（各 15 筆 Y）都不響；人工把 Y 平移 2σ 第 5 筆響。TEP 的 Y=f(X)，**結構上不能證明 G1**；G1 的標準答案用合成儀器漂移（CLAUDE.md）。

### 3.3 P2-G1：`y_history.py` 門檻改為模擬校準【等裁決 U1、U2】

原型：`A\g1_proto.py::G1Calibrated(ns=True, aic=True, conservative=True, z_se=1.0)`（＝C8）與 `F\g1_variants.py::G1V`（variant="C8A"）。正式實作要在 `y_history.py` 內自帶（不得 import `batch_avm`）。

`fit(self, y_golden, *, horizon: int | None = None) -> YHistoryMonitor`
1. `y`＝有限值；`m=len(y)`；`m < g1_min_golden(20)` → 照舊 `ValueError`。保留 `golden_`、`med_`、`mad_sigma_`。
2. **常態分數**：`z(v) = Φ⁻¹((#{歷史 < v} + 0.5) / (m + 1))`（`np.searchsorted(sorted_golden, v, "left")`、`scipy.stats.norm.ppf`）。理由：化驗值右偏時，未轉換版誤報 0.77（設計 A `exp_p21_g1_30.json` C1）。歷史範圍外飽和在 ±Φ⁻¹((m+0.5)/(m+1))。
3. **前後相關模型**（在 `u=z(golden)` 上，不經 Ljung-Box 閘）：
   - AR(p)，p=1..`g1_ar_max_order`(3)，共同樣本最小平方，AIC＝`n·log σ̂² + 2p` 選最小；係數共變異 `cov=σ̂²(XᵀX)⁻¹`；**安全量**：沿 `v=cov·1` 方向推 `g1_ar_se_margin`(1.0) 個標準誤（`phi + margin·v/sqrt(1ᵀcov1)`），不平穩（伴隨矩陣最大特徵值 ≥ 0.98）時依序改推 0.75、0.5、0.25、0 倍。參考 `g1_proto.fit_ar_aic`、`stationary`、`inflate`。
   - 【U1 決定】`g1_dependence_model: str`：`"ar"`（只用上面的 AR，＝C8）或 `"ar_arma"`（＝C8A，建議）：另以條件平方和配 ARMA(1,1)（`scipy.optimize.least_squares`，參數邊界 ±0.98，起點 (0.5,0)、(0.9,−0.5)、(0.2,0.2) 取殘差平方和最小者；殘差從第 4 筆起算，與 AR 的共同樣本對齊），AIC＝`n·log σ̂² + 4`；**比 AR 最佳者的 AIC 小就採用**；採用時 φ 推 1 個標準誤（Gauss–Newton 共變異 `σ̂²(JᵀJ)⁻¹` 的 [0,0]），上限 0.98，θ 照配適值；模擬時用 ARMA(1,1) 產生序列。參考 `F\g1_variants.py::arma11_css`、`G1V.fit`（variant="C8A"）。不加守門（C8G 實驗顯示守門讓誤報與偵測兩頭都變差）。
4. **模擬校準**：H＝`horizon`（None → `config.g1_fa_horizon`=200）；α＝`config.g1_fa_alpha`；R＝`config.g1_calib_reps`(1000)；種子＝`config.random_state` 派生的固定值（確定性）。依配適出的模型各模擬 R 組「歷史 min(m,2000) 筆」＋「線上 H 筆」（各自從平穩狀態開始，邊際尺度以長模擬標準化）；每組跑與 `score` 相同的雙邊 CUSUM（k=`g1_cusum_k`）取 `S_r=max_t max(C+,C−)`，KS 層取 `M_r=max_t min(D_t, D_{t−1})`（名次直接算，見 `g1_proto.ks_D_series`）；`h_cal_=quantile(S,1−α/2)`、`d_cal_=quantile(M,1−α/2)`。效能：名次用 `searchsorted`，勿用 (R,H,m) 廣播；實測約 0.3 秒／次。
5. 存 `self.calibration_ = {"method": "simulated_v1", "dependence": "ar"|"arma", "alpha", "horizon", "phi_fit", "phi_used", "theta", "h", "d", "reps", "seed", "m"}`；`h_eff_ = h_cal_`（相容）。

`score(self, y_online, *, reset_at: Sequence[int] = ()) -> dict`
- CUSUM 輸入改常態分數；`cusum_alarm = C+ > h or C− > h`；KS 層改 `D > d_cal_`（連續 2 窗）；`ks_p` 照算給人看但**不參與判定**，另回 `ks_D`。
- 【新】`reset_at`：線上序列的索引集合；處理到這些索引**之前**把 `C+`、`C−`、KS 視窗、KS 連續計數、onset 追蹤全部歸零（索引落在 NaN 位置照樣生效）。只吃索引，維持純 Y（不 import 其他模組）。
- 【新】`summary` 另加：`alarm_now`（最後一筆**有量測**的點是否在告警）、`n_alarm_episodes`（有量測點中 `g1_alarm` 連續段的段數）、`calibration`。`alarm`（曾經響過）保留給舊呼叫端。
- `onset_idx`、`direction`、`points` 語意不變；`z` 欄位改為常態分數（docstring 註明）。

**設定**（`config.py`，只增欄位）：`g1_calibration="simulated"`（`"legacy"` 走舊公式）、`g1_fa_alpha=0.10`、`g1_fa_horizon=200`、`g1_calib_reps=1000`、`g1_ar_max_order=3`、`g1_ar_se_margin=1.0`、`g1_dependence_model="ar_arma"`（依 U1；選 (a-ii) 時改 `"ar"`）。`g1_cusum_h`、`g1_h_margin`、`g1_ks_alpha` 只在 legacy 用（註解寫明）。docstring「確定性：無 RNG」改為「模擬用固定種子，同輸入同輸出」。

**批次呼叫端**（同一批改，U1 選 (a) 時）：`frontend/batch_wizard.py::monitor_y_channel` 以 `horizon=len(同產品測試批)` 呼叫 `YHistoryMonitor().fit(gy, horizon=...)`；`batch_avm/residual.py::fit_residual_monitor` 加 `horizon: int | None = None` 透傳。

### 3.4 P2-G2：G1 接到連續製程（建模存入模型、時間線、產線頁）【依賴 P2-G1、P2-Q3；U3】

- `deploy/quality_model.py::fit_quality_parts`（P2-Q3 建立）加 G1：有效 Y ≥ 20 就 `YHistoryMonitor(config').fit(y_fit)`（`config'`＝以 `g1_alpha` 覆寫 `g1_fa_alpha` 的 `dataclasses.replace`）；**與品質預測無關**（p+1 擋掉預測時 G1 照建）。`status["g1"]={"built", "reason": None|"no_y"|"too_few_y", "n_y", "need": 20, "calibration", "y_interval_median_hours"}`（最後一項＝正常基準化驗值時間間隔中位數，畫面換算天數用；沒有時間則 None）。
- `ModelBundle` 新增類別屬性 `y_history: object | None = None`（不入指紋）；`build_and_save_model`、`acceptance_from_dataset` 設定它。
- `deploy/demo.py::score_timeline` 新增選填參數 `g1_resets: Sequence[str] = ()`（資料時間字串，呼叫端從 §3.5 的清單讀）；新增私有函式 `_g1_annotate(points, bundle, frame, segs, src, n, resets) -> dict`：
  1. `y_history` 為 None → 時間線 `g1={"available": False, "reason": "old_model"|status 的 reason|"no_y_source"}`（Y 欄全 NaN＝`no_y_source`）。
  2. 化驗值序列＝`src.y_values_asof(n)` 中 `segs >= 0`（模型適用產品、穩態）的列，依列序；**其他產品的化驗值完全不進 G1**。
  3. 跨段（U3 建議 (a)）：同產品各段延續累計（換產品、停機不歸零）；`resets` 中每個時間 → 對應到「第一筆時間晚於它的化驗值」的索引，傳給 `score(reset_at=...)`。U3 選 (b) 時改為每段第一筆也加入 `reset_at`。
  4. 每個 point 加 `g1_state`（"alarm"／"normal"／"no_y_yet"，取列號 < 窗 end 的最後一筆化驗值的判定）、`g1_new_y`、`g1_alarm`（`no_y_yet` 時 None）、`g1_cusum_ratio`（max(C+,C−)/h）、`g1_evidence_id`（`sha256(evidence_id + 最後一筆化驗值的列號與值)`）。
  5. 時間線層級 `g1={"available": True, "n_y", "alarm": <alarm_now>, "n_alarm_episodes", "first_alarm_row/ts", "onset_row/ts", "direction", "calibration", "fa_alpha", "fa_horizon", "cross_segment": "continue"|"reset", "resets": [...], "since_ts"（最後一次重新累計的時間或第一筆）}`。【改】`alarm` 是**目前狀態**，不是「曾經響過」（統計紅隊）。
- 呼叫端傳 `g1_resets`：`frontend/demo_app.py` 產線頁與 `deploy/monitor.py::_static_line`（都已知這條線的 `line_ref`）用 `g1_resets.for_line(data_dir, line)` 取得。
- **不做**：G1 不進首頁燈號、不進 `health_index` 融合（獨立通道）；資料流與資料管理套用的線不評 Y（U8）。
- **畫面**（產線頁品質區；`92a666c` 位置 `frontend/demo_app.py::_run` 的 Ŷ 圖與 `q_line`）：`g1_state=="alarm"` 的窗在實際 Y 點加橘框；估計開始點畫直虛線；`q_line` 下加 G1 文字（§3.7）；建模結果卡（`workbench.acceptance_card`）加一行 G1 是否建立與原因。

### 3.5 P2-G3：「重新開始累計」與 G1 待辦【等裁決 U3、U4】

**重新開始累計的清單**（新模組 `src/health_index/deploy/g1_resets.py`；模組本身與 `for_line`／`add` 在 P2-G2 建立，兩個觸發在 P2-G3）：
- 檔案 `<HEALTH_INDEX_DATA_DIR>/g1_resets.json`，`{"schema_version": 1, "lines": {<line_id>: {"created_at", "display_name", "resets": [{"data_ts", "by", "reason", "at", "source": "incident_close"|"manual", "incident_id"}]}}}`。線的身分用 `policy.line_ref(process)`（`{'id','created_at','display_name'}`，與每線停機門檻同一套，避免 P0-4 的同名撞線）。
- 函式：`for_line(data_dir, line) -> list[str]`（依時間排序）、`add(data_dir, line, data_ts, *, by, reason, source, incident_id=None) -> dict`（必填姓名、理由；`deploy/filelock.py::file_lock`＋`deploy/runner.py::atomic_json_write`；檔案損壞 → 拋例外、不覆寫，P0-3 規則）。
- 觸發一：關閉 kind `g1` 的待辦時，關案框多一個勾選「儀器已校正／已處置：從這次關案時的資料時間起，化驗值偏移檢查重新累計」；勾了就以 `closed_data_until_ts` 呼叫 `add(..., source="incident_close", incident_id=...)`（`deploy/events.py::IncidentStore.close` 本身不改，由呼叫端 `frontend` 的關案 callback 在 close 成功後寫）。
- 觸發二：產線頁品質區按鈕「以目前的化驗值重新開始累計」（填姓名、理由；危險動作樣式依 P1 UI-G1）——給 U4 選「不開待辦」時也有路可走。
- 稽核：每筆都留 by／reason／at；畫面在 G1 文字下列最後一次重新累計的人與時間。

**G1 待辦（kind `g1`）**：照設計 A §4.3（`episodes._FIELDS["g1"]=("g1_alarm","g1_alarm")`、`no_y_yet` 比照無法判讀、`evidence_of`、`_severity_key` 用 `g1_cusum_ratio`；`incident_plans` 預設 kinds 加 `"g1"`、`severity="warning"`、`health=max(0,1−ratio/2)`、`confidence=1.0`、`top_cause`＝§3.7 句子、`count_in_critical_kpi=False`）。待辦證據頁 g1 種類顯示化驗值、正常範圍、偏高偏低、估計開始時間，不顯示製程參數排名。
- 已關案紅框（P1 主代理裁定 after_close）：勾了重新累計的 g1 待辦，之後的 G1 從 0 起算 → 不會因舊累積出紅框（T3-6）。
- 資料管理套用的線（`replay_workspace` 回退快照會原樣封存 point 欄位）：U8 選 (a) 時這些線沒有 Y，不會出 g1 待辦；選 (b) 時比照品質種類「快照有就開」（D6），T3-5 依裁決寫期望值。

### 3.6 P2-G4：判斷規則設定加 G1 誤報設定【U2 選放進設定時】

`deploy/policy.py::SETTINGS` 加 `g1_fa_alpha`（scope=model；標籤「化驗值偏移檢查的誤報設定」；單位 %；允許 1–30%）；建模（`acceptance_from_dataset`、`build_and_save_model`）讀 policy 快照傳給 `fit_quality_parts(g1_alpha=...)`；模型保存建立當時的值（`calibration_` 內）。改設定只影響之後建的模型。

### 3.7 畫面文字（白話）

- 沒有偏移：「化驗值（只看化驗值本身）：目前沒有看到相對正常基準段的偏移。設定：每 200 筆化驗值內，沒有偏移卻誤報的機率約 {α:.0%}（以這條線的化驗頻率，200 筆約 {天數} 天）。」
- 告警中：「⚠ 化驗值偏{高/低}（相對正常基準段），估計約從 {onset} 開始。這項檢查只看化驗值：可能是製程真的偏了，也可能是化驗儀器或取樣方式變了；請先核對化驗紀錄與儀器校正，再看同時段的製程參數待辦。處理完請在關案時勾選『重新累計』，否則這個提醒會再亮一段時間。」
- 正常基準化驗值 < 100 筆：「正常基準段的化驗值只有 {n} 筆，誤報可能比設定值多（模擬上，化驗值前後相關強時約 2 倍，會慢慢起伏時可到 4–5 倍）。」
- 選到「慢慢起伏」模型（`dependence=="arma"`）：「這條線的化驗值本身會慢慢起伏，小於約 2 倍正常波動的偏移常常分不出來（模擬：1 倍的跳動 200 筆內約三分之二抓不到）。」；AR 係數和 ≥ 0.5：「這條線的化驗值前後相關性高，小幅偏移要多累積幾十筆才分得出來。」
- `ar` 模式（U1 選把起伏當可疑）且 ARMA 的 AIC 比 AR 小（建模時仍配一次只為揭露，不用於門檻）：「這條線的化驗值本身會慢慢起伏，誤報可能是設定值的 2–4 倍。」
- 未建立：`too_few_y`「化驗值偏移檢查未建立：正常基準段只有 {n} 筆化驗值，至少要 20 筆。」；`old_model`「這個模型建立時還沒有化驗值偏移檢查；重新建模後才會有。」；`no_y_source` 見 §2.7。
- 跨段：「累計自 {since}，中間換產品 {n} 次（其他產品的化驗值不算）；最後一次重新累計：{人}，{時間}。」
- 待辦種類「化驗值偏移（只看化驗值）」；主因「化驗值偏{高/低}，估計從 {時間} 開始（{n} 筆化驗值）」。
- 判斷規則設定說明：「沒有偏移時，每 200 筆化驗值內最多約多少機率誤報一次。調低會比較少誤報，但小幅偏移要更久才抓到（模擬：10% 時 1 倍標準差的跳動約 13 筆抓到；化驗值前後相關高時約 58 筆）。只影響之後建立的模型。」

### 3.8 測試

共用夾具 `tests/p2_fixtures.py`（§12.1）。容許值規則見 §2.3；「拿掉會紅」＝在未改程式上必紅，或刪掉該段實作必紅。

**T1（`tests/test_g1_calibration.py`，新；P2-G1）**

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| T1-1 | 誤報（涵蓋格）：預設 {獨立、φ=0.6、AR(2)、慢製程φ=0.95＋雜訊}×m=200，種子 80000–80029；完整網格（`HEALTH_INDEX_FULL_GRID=1`）＝m=200 的 {獨立、0.3、0.6、0.9、AR(2)、AR(3)、慢製程0.95＋雜訊、慢製程0.9＋雜訊}＋m=60 的 {獨立、0.3、0.6}，種子 80000–80099。每格 `fpr_lower95(k,N) ≤ 1.5α`；全部格合併 `fpr_upper95(K,N_total) ≤ 1.5α`。（兩個「慢製程＋雜訊」格只在 U1 選 `"ar_arma"` 時屬涵蓋格；選 `"ar"` 時移到 T1-1x） | 驗收原文「沒有漂移時誤報接近設定值；多組模擬資料都通過」；工廠化驗值前後相關是常態 | 現行 φ≥0.3 已 ≥0.85 → 紅；改回固定 h → 紅 |
| T1-1x | 已知限制格（`xfail(strict=True)`）：m=60 的 {φ=0.9、φ=0.95、AR(2)、AR(3)}；U1 選 `"ar"` 時再加慢製程兩格。斷言同 T1-1 | 短歷史＋強相依時係數估不準（F1：m=60 φ=0.9 0.16、φ=0.95 0.26）；寫成可見的已知限制，不准放寬 | 哪天變好 → strict xfail 失敗 → 逼人更新文件 |
| T1-2 | 右偏（Gamma(2)）φ∈{0,0.6}，種子 80100–80129：同 T1-1 規則 | 化驗值常右偏 | 拿掉常態分數 → 0.77 → 紅 |
| T1-3 | 偵測：m=200、種子 80200–80229：獨立緩漂 1.5σ 偵測率 ≥ 0.95、延遲中位數 ≤ 110；獨立 2σ 階躍偵測率 ≥ 0.95、中位數 ≤ 10；φ=0.6 2σ 階躍偵測率 ≥ 0.95、中位數 ≤ 30 | 降誤報不能靠變聾 | h、d 設極大 → 紅 |
| T1-4 | 偏移前（前 50 筆）就響的比例：φ∈{0,0.6} 緩漂情境 ≤ 0.05 | 現行 238/300 在偏移前就響 | 現行 → 紅 |
| T1-5 | 確定性：同輸入 fit 兩次 → `calibration_` 與 `score` 完全相同；`calibration_` 含 alpha、horizon、dependence、phi_used、h、d、seed | Rule 5；可追溯 | 拿掉固定種子 → 紅 |
| T1-6 | `g1_calibration="legacy"` 時 `h_eff_` 等於舊公式 | 能重現舊結果 | 刪 legacy → 紅 |
| T1-7 | 既有 `test_pure_y_by_construction_no_detector_imports` 不改、仍綠 | G1 不看 X | import batch_avm → 紅 |
| T1-8 | 【新】校準長度：m=20、`horizon=40`、獨立、種子 80300–80399：40 筆內誤報 CP 下限 ≤ 1.5α；第 10 筆起 3σ 階躍 30 筆內偵測率 ≥ 0.95（F1：98%）；同設定 `horizon=200` 時偵測率 < 0.9（F1：81%） | 批次歷史常只有 20 批；用錯校準長度會漏抓（簡單性紅隊） | 忽略 horizon → 第二個斷言紅 |
| T1-9 | 【新】重新累計：+2σ 持續 40 筆後恢復，在恢復點 `reset_at=[恢復索引]` → 之後 50 筆 `g1_alarm` 全 False（種子 80400–80419，允許 ≤ 2 個種子例外）；不給 reset_at → 至少 15 個種子在恢復後仍告警 ≥ 20 筆 | 修好之後還一直紅，會撞已關案紅框、通知一直重寄（現場紅隊） | 拿掉 reset 處理 → 紅 |
| T1-10 | 【新】`alarm_now` 與 `n_alarm_episodes`：構造「告警 → 恢復並 reset → 再告警」→ `n_alarm_episodes==2`；最後一筆在告警時 `alarm_now True` | 時間線「目前是否告警」不能被一次舊誤報永久點亮 | 用 `alarm` 代替 → 紅 |
| T1-11 | 【新】長期：沒有偏移、線上 2000 筆、種子 80500–80539、不 reset：每 200 筆的告警段數平均 ≤ 1.5α（總段數 ≤ 1.5α × 40 × 10） | 畫面寫的頻率在長期也不能被超過（統計紅隊） | — |
| T1-12 | 【新】已知限制（`xfail(strict=True)`，U1 選 `"ar_arma"` 時）：慢製程φ=0.95＋雜訊、m=200、1σ 階躍，200 筆內偵測率 ≥ 0.9（F1 實測 0.36） | 「誤報守住」的代價要以可見的形式留在測試裡；哪天偵測變好就逼人更新畫面揭露文字 | — |
| 既有 | `tests/test_y_history.py` 6 條：單一種子版改寫成多種子或保留為額外檢查；`test_step_shift_caught_by_ks_window_layer` 若 KS 層不再出手，改用 2σ 階躍並寫明原因，**不得刪「分布層有貢獻」的意圖**；`test_residual_monitor`、`test_lifecycle_batch`、`test_batch_wizard`、`test_notify`、`test_batch_onboarding`、`test_batch_selection`、`test_whiten` 必須仍綠，有依賴舊靈敏度的斷言逐條寫明原因 | Rule 9 | — |

（附帶量測，不是測試：P2-G1 那批用完整網格另量「拿掉 KS 層時的延遲與漏抓」，寫進 devlog；若 KS 層幾乎沒有貢獻，列為之後簡化的候選交使用者決定——不違反 2026-07-02 CUSUM/KS 裁決，只是揭露。）

**T2（`tests/test_g1_continuous.py`，新；P2-G2）**

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| T2-1 | p=30、正常基準 25 筆 Y（< p+1）→ 沒有品質預測，但 `bundle.y_history` 存在、`y_model_status["g1"]["built"]` True | 參數多時建不出預測，化驗值本身仍要被看 | 現行無 → 紅 |
| T2-2 | `y_only_frame`（X 與 Y 無關、Y 每 10 列一筆）3000 列後 Y +2σ → 有 `g1_alarm` 的窗全在 3000 列之後且 ≥ 1 窗；製程持續告警在 3000 列後為 0 | G1 存在的理由：X 都正常、化驗值自己偏了 | 拿掉 `_g1_annotate` → 紅 |
| T2-3 | 【改】同夾具無偏移、φ=0.6、每次約 240 筆 Y，種子 80600–80619：`g1.n_alarm_episodes>0` 的種子數 k 滿足 `fpr_lower95(k,20) ≤ 1.5α`（預期誤判率：真實誤報 0.10 時這條測試失敗的機率約 0.2%） | 接上管線後誤報仍受控 | 改回 legacy → 紅 |
| T2-4 | A→B→A，B 段 Y +10σ → B 之後的 A 段沒有 `g1_alarm`，`g1["n_y"]` 不含 B 的化驗值 | 不同產品化驗值規格不同 | 拿掉 `segs>=0` 過濾 → 紅 |
| T2-5 | 跨段規則依 U3：(a) 延續：A 段尾緩漂累積在停機後延續；(b) 歸零 | 鎖住裁決 | 換規則 → 紅 |
| T2-6 | 拿掉 `y_history` 的 bundle → `g1.available False`、`reason "old_model"`、不拋錯 | 舊模型不能整頁壞，也不能假裝沒偏移 | 直接取值 → 紅 |
| T2-7 | `assets_overview` 的燈號與加 G1 前相同 | G1 是獨立通道 | 併進燈號 → 紅 |
| T2-8 | 【新】`g1_resets=[恢復點時間]` → 之後 `g1.alarm` 為 False、`since_ts` 等於重設時間；不給 → 仍 True | 重新累計要在三處（產線頁、證據、監控）一致 | 不傳 resets → 紅 |
| T2-9 | 【新】Y 全 NaN 的資料（模擬自家資料線）→ `g1.reason=="no_y_source"` | 不得默默空白（§2.7） | — |

**T3（`tests/test_g1_incidents.py`，新；P2-G3）**

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| T3-1 | `incident_episodes(points, "g1")`：一段 G1 告警 → 一個期間；`no_y_yet` 不結束期間 | 一段偏移一件待辦；沒化驗值不等於恢復 | 沒有 `_FIELDS["g1"]` → 紅 |
| T3-2 | 自動監控 static（暫存工作區）跑兩輪 T2-2 夾具：第一輪開 1 件 kind g1、severity warning、主因含「偏高」與開始時間；第二輪不重開 | 沒人開網頁也要成案；重看不重開 | 沒加 g1 → 0 件 → 紅 |
| T3-3 | 無偏移夾具：0 件 g1 待辦 | 不亂開 | — |
| T3-4 | g1 待辦與同時段品質待辦是兩件 | 不同證據 | 共用 kind → 紅 |
| T3-5 | 資料管理套用的線：依 U8 裁決寫期望值 | 同一份證據在不同模式結果一致 | — |
| T3-6 | 【新】關 g1 待辦並勾「重新累計」→ `g1_resets.json` 多一筆（含姓名、理由、incident_id）；之後同一條線再跑監控：`after_close.count == 0`、50 筆化驗值內沒有新的 g1 待辦；不勾 → after_close 出現 | 工程師校正好儀器關了案，不能馬上又紅框、又重寄（現場紅隊） | 拿掉重設 → 紅 |
| T3-7 | 【新】`g1_resets.add` 缺姓名或理由 → ValueError；檔案損壞 → 拋例外且不覆寫 | 稽核與 P0-3 規則 | — |

---

## 4. P2-2 品質預測（Ŷ）：預測力檢查、稀疏化驗值累積比對、帶寬圖例照實寫

> 來源：設計 A §2.2、§3.5–3.7、§4.4–4.6；統計紅隊 R_stat（r3 檢定力、r4 覆蓋率）。本節為定稿，與設計 A 不同處以【改】標出。

### 4.1 現況與數據（全部附腳本）

**E5 品質預測現況**（`A\exp_p22_softsensor.py` → `A\exp_p22_softsensor.json`）

| 資料 | 模型 | 訓練 Y 筆數 | 帶寬來源 | 訓練列 R² | 基準段外 R² | 段外 Ŷ 標準差／實際 Y 標準差 | 每窗 Y 筆數 | 有做比對的窗 |
|---|---|---|---|---|---|---|---|---|
| ccpp（Y 每列都有） | PLS | 3827 | 用建模資料本身校準的 conformal | 0.929 | 0.928 | 16.53／17.10 | 60 | 159/159 |
| ccpp 每 20 列留 1 筆 Y | GPR | 192 | 2×模型標準差 | 0.947 | 0.932 | 16.75／16.75 | 3 | **0/159** |
| tep_tp（基準 0–3000） | GPR | 150 | 2×模型標準差 | 1.000 | **−0.041** | 0.029／0.406（平線） | 3 | 0/60 |
| tep（預設基準） | GPR | 30 | 2×模型標準差 | 0.990 | **−0.130** | 0.000／0.376（平線） | 3 | 0/20 |

白話：可預測的資料上預測正常；「平線」出現在化驗值本來就預測不了的 TEP。真正的缺口是**沒有檢查預測力、照樣畫線**，以及**化驗值稀疏時比對永遠不跑**（窗內 ≥5 筆才比對，每窗只有 3 筆）。

**E6 預測力（依時間切 5 塊的交叉驗證 R²）**（`A\exp_p22c_skill.py`、`A\exp_p22d_skill_more.py`）：ccpp 0.929、ccpp 稀疏 0.939、tep_tp −0.001、tep −0.038、ccpp 稀疏 Y 打亂（負對照）−0.029、steel 0.910；synthetic（只有 15 筆 Y）換種子 0.224 ↔ 0.867（不穩）。

**【改】預測力閘的檢定力（小樣本）**（統計紅隊 `R_stat\r3_skill_gate.py` → `r3_skill_gate.json`；p=10、X 有時序相關、`make_soft_sensor`、40 個種子；表內＝閘判為「可用」的比例）：

| 真實 R² | n=20 | n=30 | n=50 |
|---|---|---|---|
| 0.0 | 0% | 0% | 0% |
| 0.3 | 0% | 0% | 0% |
| 0.7 | 2.5% | 12.5% | 45% |
| 0.9 | 50% | 75% | 97.5% |

白話：這個閘**不會誤放**預測不了的模型；但化驗值只有 20–30 筆時，真的可預測的模型也有一半到四分之一會被收起來。所以「可預測資料上預測不是平線」這條驗收**只宣稱到化驗值約 50 筆以上**；20–49 筆時預測可能被收起，畫面要講原因（U5）。

**【改】「conformal」帶的實際覆蓋率**（統計紅隊 `R_stat\r4_cp_insample.py` → `r4_cp_insample.json`）：`YHealthIndex.fit` 用同一批資料做 split-CP 校準（`detectors/soft_sensor.py` 自己的 docstring 寫明「in-sample 近似、非嚴格保證」）。GPR、n=300、沒有偏移、5 個種子，段外實際覆蓋率 **0.82–0.88**（名目 0.90）。所以圖例不能寫「約 90%」。

**E7 稀疏化驗值累積比對**（`A\exp_p22b_pool.py` → `A\exp_p22b_pool.json`；ccpp 每 20 列 1 筆 Y，基準段外 95 窗）：現行規則比對 0 次；累積到 5 筆比一次 → 47 次，**正常資料 0 次旗標、0 次持續告警**；只把 Y 平移 3 倍殘差標準差起，第 2 次比對就持續告警。【改】這只量了 ccpp 一份資料、一個種子；P2-Q4 的 T4-5、T4-7 改成多種子（§4.4）。

### 4.2 P2-Q1：帶寬圖例照實寫（不需裁決）

- `deploy/demo.py::score_timeline`：時間線層級新增 `yhat_band_kind`（`"conformal_insample"` 若 `yh.ss_.cp_available`，否則 `"model_std"`）與 `yhat_band_coverage`（讀 `bundle.y_model_status["prediction"]["band_oof_coverage"]`，沒有就 None；P2-Q3 之前一律 None）。
- `frontend/workbench.py` 新增純函式 `band_legend_text(kind: str, coverage: float | None, *, engineer: bool = False) -> str`，三處共用（產線頁 Ŷ 圖 `frontend/demo_app.py::_run` 的帶狀 trace `name=`、工程師視圖 `demo_app.py::_detail`、`workbench.quality_evidence`）：
  - `coverage is None`：「預測範圍（用建模資料本身校準，實際涵蓋多少化驗值**未驗證**）」；`model_std` 另加「；化驗值不到 200 筆，範圍是模型估計 ±2 個標準差」。
  - 有量測值：「預測範圍（用建模資料本身校準；建模時分段實測約 {c:.0%} 的化驗值落在範圍內，目標 90%）」。
  - `engineer=True` 時可在括號後補術語「（split-CP in-sample／GPR 2σ）」；一般視圖不出現「conformal」（G5a 禁止詞）。
  - **任何地方不得寫「約 90%」作為事實**（T4-10）。

### 4.3 P2-Q3：建模時檢查預測力、量帶寬覆蓋率、講清楚「為什麼沒有品質預測」【等裁決 U5、U6】

**新模組** `src/health_index/deploy/quality_model.py`（純函式；兩條建模路徑共用。P2-G2 再把 G1 加進同一函式）：

```python
def fit_quality_parts(X_fit, y_fit, *, config, g1_alpha: float | None = None) -> dict:
    """回傳 {"y_health": YHealthIndex|None, "y_history": None（P2-G2 起才有）, "status": dict}。
    X_fit／y_fit＝正常基準 fit 列（依生產列序）；y_fit 為 fit 結束時已到的 Y（與 acceptance 現行 yfit 同口徑）。"""

def blocked_cv(X, y, *, config, K: int = 5) -> dict:
    """只取有 Y 的列，依列序 np.array_split 成 K 塊；每塊用其他 K−1 塊以 YHealthIndex(config).fit 重建（與正式建模同程序，
    含 in-sample 校準），對留出塊算 ŷ（yh.ss_.predict）與帶寬半寬（yh._band_half）。
    回傳 {"skill_r2": 1−SSE/SST（SST 用全部有 Y 列的平均）, "oof_coverage": mean(|y−ŷ| ≤ 半寬), "n": 有 Y 筆數, "K": K}。"""
```

規則（只用正常基準的 fit 列）：
1. 沒有 Y → `status.prediction={"built": False, "reason": "no_y"}`；Y 筆數 < p+1 → `"too_few_y"`（附 `n_y`、`need=p+1`）；fit 拋例外 → `"fit_failed"`＋例外訊息（不再只 warn）。
2. 建得出來 → `blocked_cv`：
   - Y 筆數 < `config.y_skill_min_obs`（20，**結構下限**：5 塊每塊至少 4 筆才算得出交叉驗證，不是依檢定力訂的）→ `usable` 依 U5（建議 False，`reason="skill_unverified"`）。
   - `skill_r2 < config.y_skill_min`（0.5，暫定）→ `usable=False`、`reason="low_skill"`。
   - 否則 `usable=True`。
   - `status.prediction = {"built": True, "usable", "reason", "skill_r2", "skill_method": "blocked_cv_5", "skill_min", "n_y",
     "band_kind", "band_oof_coverage", "band_target": 0.90}`。【改】`band_oof_coverage` 是統計紅隊要求的量測（只量，不改 `y_health` 數學）。
3. `y_health` 物件一律保留在 bundle（不因 usable=False 丟掉）；「不可用」只影響評分與畫面。
4. 呼叫端：`deploy/demo.py::build_and_save_model`（Y 段，約 L397–407）與 `deploy/acceptance.py::acceptance_from_dataset`（約 L627–645）都改呼叫 `fit_quality_parts`；`ModelBundle`（`deploy/bundle.py`）新增類別屬性 `y_model_status: dict | None = None`（與 `fwer_rule` 同慣例；**不入指紋**）。`build_and_save_model` 回傳 dict 加 `"y_model_status"`。
5. 計算成本：E6 實測 0.02–0.45 秒／模型（建模時一次）。

`score_timeline`（`usable is False` 時；新私有函式 `_prediction_usable(bundle)`；舊 bundle 沒有 `y_model_status` → 視為 True 並在時間線標 `prediction_check="not_checked_old_model"`）：
- 每窗 `yhat_mean=None`、`yhat_band=None`，另存 `yhat_mean_untrusted`（只給工程師展開，U6）。
- 【U6 建議 (a)】`yhat_drift_z=None`、`y_map_health=None`、`y_flagged=None`、`y_quality_raw=False`、`quality_status="prediction_unusable"`；時間線層級 `prediction_usable=False`、`prediction_reason`。品質種類待辦因此不會由這類模型開出；化驗值本身改由 G1 看。
- 驗收：`acceptance._y_holdout_fpr`（約 L238）在 `usable is False` 時回 None，報告加 `y_fpr_reason="prediction_unusable"`；驗收卡寫「品質預測不可用（預測力不足），不量品質側誤報」。

**自家資料線（U8）**：`score_timeline` 遇到資料的 Y 欄全部 NaN（`workspace_datasets.build` 現況一律如此）→ 時間線層級 `quality_source = {"available": False, "reason": "no_y_source"}`；產線頁品質區顯示「這條線的資料沒有化驗值，化驗值偏移檢查與品質預測不適用（自家資料的化驗值路徑另案，見 §15 U8）」。資料流（stream）線的產線頁同樣顯示這句（依線的來源模式判斷）。**不得默默空白**（T4-12）。

### 4.4 P2-Q4：化驗值稀疏時累積比對（不需裁決）

照設計 A §4.5 原樣採用，重點如下（實作細節以設計 A §4.5 為準）：
- 同一段內（`segs` 相同；換產品、停機即清空），依窗序把這一窗內已到的有效化驗值列放進待比對池；池內 ≥ `y_map_min_obs`(5) 筆就用池內這些列呼叫既有 `YHealthIndex.map_health`／`y_flagged`（數學不變），然後清空池。越域窗與預測不可用的模型不放進池、不比對。
- 每窗新增 `y_compare`＝`{"done": True, "rows": [first,last], "n", "ts": [起,迄], "y_actual_mean", "yhat_mean"}`（【改】多存池內實際值平均與預測平均，給 P2-N2 判偏高偏低用）或 `{"done": False, "pending": 池內筆數}`；沒比對的窗沿用上一次比對結果（`y_compare.carried=True`）。
- 持續告警按「比對次數」計（沿用的窗不重算計數）；`y_quality_persisted = (Ŷ 水準連續 k 窗) or (殘差連續 k 次比對)`。
- 新純函式 `demo.quality_comparisons(frame, segs, window, y_avail, *, k_min, skip_rows)`，`score_timeline` 與 `window_detail` 共用；`window_detail` 新增選填參數 `stop_gap_minutes`（給了才算段號；不給＝舊行為，`soft_sensor.compare_scope="window_only"`）。呼叫端（`demo_app.py::_detail`、待辦證據頁、`demo.incident_detail`）傳入這條線的停機門檻。
- 化驗值密（每窗 ≥5 筆）的資料結果與現行逐位相同（T4-6）。

### 4.5 畫面文字（白話）

- 預測力不足（`low_skill`）：「沒有畫預測線：這些製程參數預測不了化驗值（建模時用前後分段測試，預測力 {r2:.2f}，至少要 0.5）。化驗值改由『化驗值偏移』檢查看。」
- 化驗值太少（`skill_unverified`）：「沒有畫預測線：正常基準段只有 {n} 筆化驗值，至少要 20 筆才能確認預測準不準。」【改】n 在 20–49 筆且 `low_skill` 時另加：「化驗值只有 {n} 筆時，這項測試容易低估預測力（模擬上，真的很準的模型也有約一半會被判不足）；累積更多化驗值後重新建模可能就會有預測線。」
- 沒有品質預測（`too_few_y`）：「沒有品質預測：正常基準段只有 {n} 筆化驗值，少於監控參數數＋1（{need} 筆）。可以選較長的正常基準段，或減少監控參數。」（取代「此模型無 Y 軟量測標的」）
- 累積比對：「化驗值較少，每累積 5 筆比對一次預測（這次比對：{起}～{迄}，{n} 筆）。」；尚未湊滿：「比對中：已累積 {k}/5 筆化驗值。」

### 4.6 測試（`tests/test_quality_prediction.py`，新）

共用夾具 `tests/p2_fixtures.py`（新；見 §12.1）。

| 編號 | 測試 | WHY | 拿掉功能會紅 |
|---|---|---|---|
| T4-1 | 可預測資料（`predictable_frame`，Y 每 20 列 1 筆、**基準段 Y ≥ 60 筆**）→ `usable True`、`skill_r2 ≥ 0.8`；基準段外各窗 `yhat_mean` 與窗內實際 Y 的相關 ≥ 0.8，`std(yhat)/std(y) ≥ 0.5` | 驗收原文「可預測資料上預測不是平線」；也鎖住「預測力檢查不誤殺好模型」 | 預測力改用訓練列 R² 或正負號錯 → usable 錯 → 紅 |
| T4-2 | Y 與 X 無關的資料 → `usable False`、`reason "low_skill"`、所有窗 `yhat_mean is None`、時間線 `prediction_reason` 有值 | TEP 平線讓人以為有預測 | 現行無檢查 → 紅 |
| T4-3 | `data/ccpp` 存在才跑（skip 訊息寫明）：ccpp → usable、段外相關 ≥ 0.8 | 真實資料佐證 | 同 T4-1 |
| T4-4 | p=22、基準 18 筆 Y → `reason "too_few_y"`、`need 23`；建模結果卡含「18 筆」「23 筆」 | 建不出預測卻不講原因 | 現行無 `y_model_status` → 紅 |
| T4-5 | 【改】稀疏 Y（每 20 列 1 筆、窗 60）、**種子 80000–80009**：每個種子基準段外 `y_compare.done` 窗數 ≥ 1/3；10 個種子合計正常資料持續告警 0 | 稀疏時比對從沒跑過；正常不亂報要多種子 | 拿掉累積 → 0 次比對 → 紅 |
| T4-6 | 密集 Y（`tests/test_y_quality.py::broken_xy`）：每窗 `y_map_health`、`y_flagged`、`y_quality_persisted` 與改前逐位相同（期望值先用改前程式算好寫進測試） | 既有行為不被累積規則改掉 | 跨窗併池 → 紅 |
| T4-7 | 【改】稀疏 Y、單一筆化驗值 +10 倍殘差，種子 80000–80009 → 每個種子最多 1 次比對旗標、`y_quality_persisted` 全 False | 一筆壞化驗值不能變成持續告警 | 改成重疊的最近 5 筆 → 紅 |
| T4-8 | 稀疏 Y，Y 平移 4 倍殘差標準差 → 第 2 次比對內持續告警 | 比對要真的抓得到映射斷裂 | 拿掉累積 → 紅 |
| T4-9 | 同一窗 `score_timeline` 的 `y_compare` 與 `window_detail(..., stop_gap_minutes=...)` 的相同 | 三處同一口徑（P0-9） | `window_detail` 只用本窗 → 紅 |
| T4-10 | 【改】帶狀 trace 名稱：不含「約 90%」；`band_oof_coverage is None` 時含「未驗證」；有值時含該百分比；一般視圖不含「conformal」 | 圖例暗示有保證、實際覆蓋 0.82–0.88（r4） | 現行寫死「conformal 帶（近似覆蓋）」→ 紅 |
| T4-11 | 預測不可用的模型驗收：`y_holdout_fpr is None`、`y_fpr_reason == "prediction_unusable"`、卡片不寫「未量測」 | 不可用的預測不拿來量誤報，也不能被說成「量不到」 | — |
| T4-12 | 【新】`workspace_datasets` 建的線（Y 全 NaN）：`score_timeline` 的 `quality_source.reason == "no_y_source"`；產線頁品質區文字含「沒有化驗值」 | 自家資料線看不到品質功能時要被告知，不能默默空白（現場紅隊） | 不加 `quality_source` → 紅 |
| T4-13 | 【新】`blocked_cv` 的 `oof_coverage`：iid、GPR、n=300 的夾具上落在 [0.70, 0.97]，且 `status.prediction.band_oof_coverage` 等於它 | 圖例上的覆蓋率必須是量出來的，不是名目值 | 把 coverage 寫死 0.9 → 與量測不符 → 紅（夾具 r4 實測 0.82–0.88） |
| T4-14 | 【新】小樣本閘行為紀錄：真實 R²=0.9、n=20 的夾具，種子 80000–80019，`usable` 比例落在 [0.2, 0.8]（r3 實測 0.5） | 把「小樣本時常被收起」寫成可見的已知行為，日後改閘時會被看到 | 把 `y_skill_min_obs` 拉到 1 或拿掉閘 → 比例 ≈1 → 紅 |
| 既有 | 下列檔案引用 `yhat_mean`／`y_quality_*`／`has_y_health`／`y_map_health`／`yhat_drift`：`test_a13_yhat_extrapolation`、`test_api`、`test_batch_onboarding`、`test_ccpp`、`test_demo`、`test_fit_plan`、`test_incident_episodes`、`test_line_stop_gap`、`test_model_consistency`、`test_monitor_static`、`test_p1_fusion`、`test_policy`、`test_quality_incident`、`test_steel`、`test_workbench_ui`、`test_y_health`、`test_y_quality`（`grep -lE` 於 92a666c）。**P2-Q2、P2-Q3 開工第一步**：在 repo 複本套用新行為、跑這 17 檔，列出會紅的測試寫進該批 devlog；斷言 Ŷ 數值或品質告警的測試改用 `predictable_frame`（Y ≥ 60 筆）並寫明原因，不得刪意圖（Rule 9） | 避免一批變成收不了尾的大批（簡單性紅隊） | — |

---

## 5. P2-3 預測超出經驗範圍時收起數字、列出超出的參數

> 來源：設計 A §2.3、§3.8、§4.6、§5.3；現場與簡單性紅隊（批次報告也要收）。

### 5.1 現況（E8，`A\exp_p23_domain.py` → `A\exp_p23_domain.json`）

tep_tp 模型（基準 0–3000、產品 A）：時間線不評其他產品的窗（P0-8 後正確），**但下鑽 `window_detail(3000, 3060)`（產品 B）仍回 `soft_sensor.yhat_mean=48.8464`、帶寬 0.8403**，可信度 0.0，沒有「不可信」字樣；同一窗 xmeas22 整窗 100% 低於基準最小值。

### 5.2 P2-Q2 改法【等裁決 U6】

照設計 A §4.6 採用，另加下列【改】：
- 越域判定沿用 `confidence < y_extrap_confidence_min`（0.6），不改門檻與 confidence 數學。其他產品＝`window_detail` 用 `model_grades_of(bundle, frame, window)` 與該窗 `GRADE_LABEL` 判斷。
- `score_timeline` 越域窗：`yhat_mean=None`、`yhat_band=None`、`yhat_mean_untrusted=<原值>`、`yhat_drift_z=None`；`quality_status="out_of_domain"`、`y_quality_raw=False`；`episodes._quality_unknown` 加 `p.get("prediction_status") == "out_of_domain"` → 不結束、不計數。
- `window_detail.soft_sensor`：越域、其他產品或預測不可用 → `prediction_hidden ∈ {"other_product","prediction_unusable","out_of_domain"}`（判斷順序同此），`yhat_mean=None`、`band_half_mean=None`、`map_health=None`、`y_flagged=None`，實際值照給；越域與不可用另給 `yhat_mean_untrusted`；**其他產品一律不給任何預測數字**。
- 新函式 `demo.out_of_range_params(bundle, X, *, tag_map=None, top=3) -> dict`（描述性、確定性）：每個參數 `z_j=(窗平均−mspc_.mean_[j])/mspc_.std_[j]`、`outside_j`＝窗內落在正常基準 `bundle.health._golden_[:, j]` 的 [min, max] 以外的比例；`outside_j ≥ 0.5` 或 `|z_j| ≥ 3` 列入，依 |z| 取前 3。【改】每項文字用**實際值與正常範圍**（現場紅隊）：「{參數}：這段平均 {value}{單位}，正常基準段的範圍 {lo}～{hi}（整窗 {outside:.0%} 超出）」，波動倍數只放工程師視圖；單位取法與 P1 UI-L3（uiflow §3.1）的 `direction_text` 相同（自家資料有宣告單位就附，示範資料寫「（未宣告單位）」）。沒有任何參數達標 → `combination_only=True`，文字「沒有單一參數超出正常範圍，是參數之間的組合跟正常時不一樣」。
- 【改】**批次報告一樣收**（簡單性與現場紅隊；與 U6 同一題）：見 §6.6 P2-B3 的 `report_view`。

### 5.3 畫面文字

- 下鑽品質區（越域）：「預測不可信：操作條件超出建模時的範圍，不顯示預測值。超出的參數：① xmeas22：這段平均 2.31（未宣告單位），正常基準段的範圍 75.1～75.9（整窗 100% 超出）② … 實際化驗值：48.72。」工程師視圖另有收合鈕「仍要查看不可信的預測值（僅供參考）」（U6 (a)）。
- 其他產品：「這段是產品 B，不在這個模型的適用範圍，不提供預測值。」
- 只有組合不同：「預測不可信：沒有單一參數超出正常範圍，是參數之間的組合跟正常時不一樣。最接近超出的：…」
- 時間線圖：越域段灰底，標「預測不可信（超出建模範圍）」。

### 5.4 測試（`tests/test_prediction_domain.py`，新）

| 編號 | 測試 | WHY | 拿掉功能會紅 |
|---|---|---|---|
| T5-1 | tep_tp 模型 `window_detail(3000, 3060)` → `yhat_mean is None`、`prediction_hidden == "other_product"`、沒有 `yhat_mean_untrusted`、`json.dumps(d)` 不含 `48.846` | 驗收原文「產品 B 的時段不顯示預測數字」 | 現行 → 紅 |
| T5-2 | 可預測夾具，基準段後把第 2 個參數 +8σ → 該段 `prediction_status out_of_domain`、`yhat_mean None`、`out_of_range[0].variable` 為第 2 參數、文字含「正常基準段的範圍」與實際值 | 數字看似正常會誤導；要指出哪個參數、用現場看得懂的數字 | 拿掉收起或排名 → 紅 |
| T5-3 | 每個參數都在範圍內但相關結構改變、confidence 低 → `combination_only True` | 隱性越域不能空白或亂指 | — |
| T5-4 | 操作員視圖與待辦證據頁輸出的字串不含 `yhat_mean_untrusted` 的值；工程師視圖預設收合 | 預設收起要在畫面層成立 | 畫面直接印 untrusted → 紅 |
| T5-5 | 品質期間中出現越域窗 → 期間不結束、越域窗不累計 | 越域時品質訊號不可信 | 拿掉 `_quality_unknown` 新條件 → 紅 |
| T5-6 | 在域內的窗 `yhat_mean`、`yhat_band` 與改前相同 | 不能誤收正常預測 | — |

---

## 6. P2-4 批次品質分析：IndPenSim 與自家資料可用、報告指名參數、降低正常批誤標、結果進首頁

> 來源：設計 B（全文隨附，`design_B.md`）。**本節是定稿；設計 B 中與本節不同處以本節為準**。未在本節重述的實作細節（例如 IndPenSim adapter 欄位清單、切批函式參數、精靈元件 id），照設計 B 對應章節原樣採用，章節號在每小節標出。基準 HEAD 改為 `92a666c`（設計 B 寫的 f0d2ddf 已過時），行號以函式名為準。

### 6.1 現況（設計 B §1、§2；數字由 B 的腳本產生，現場紅隊抽查 exp1／exp4 JSON 相符）

- 批次精靈只能選 TEP；IndPenSim 要自寫轉檔（`frontend/batch_wizard.py` 資料來源寫死；`adapters/indpensim.load()` 回傳的是給 L5 DTW 的 `BatchDataset`）。
- 正常批大量被標「需確認」：IndPenSim 基準 1–20、測 21–30（同為配方控制）**8/10**（`B\exp1_baseline.json`）。根因三個「算錯」：(1) 預測不可信的距離（pinv leverage）在基準批比特徵少時失真（留一可到 909，界線 3.15）；(2)「參數之間關係」（SPE）在降維後殘差空間是空的，數值只是浮點雜訊（約 1e-29）卻拿來判超限；(3) 界線用建模批自己考自己。
- 報告看不到參數；批次結果不在首頁。

### 6.2 方案比較（「需確認」批數；故障、隱性越高越好）

Q1＝設計 B 建議（SPE 改原特徵空間＋留出界線、leverage 改 PLS 潛在空間、T² 不變）。**Q1r＝本定稿採用**：Q1 但關係檢查界線先**排除離群基準批**（§6.3 第 2 點）。數字出處：IndPenSim 與合成乾淨基準的 Q1 來自 `B\exp4`、`exp8`、`exp11`；Q1r 與「基準含 40σ 離群批」兩列來自總設計者 `F\exp_f2_spe_robust.py` → `F\exp_f2_spe_robust.json`（同一夾具重跑，Q1 欄數字與 B 一致）。

| 資料 | 現況 P0 | 只改 leverage（P1，否決） | Q1 | **Q1r（採用）** |
|---|---|---|---|---|
| IndPenSim 正常 21–30 | 8/10 | 2/10 | 2/10 | **2/10** |
| IndPenSim 1–30 隨機 30 組 20/10 切分（300 次，不獨立） | 187（62%） | 80 | 80（27%） | **80（27%）**；30 組中 22 組排除了 1 批（批 7） |
| IndPenSim 故障 91–100 | 9/10 | 9 | 9（關係檢查 0 批） | **9/10**（關係檢查單獨抓到 8 批） |
| IndPenSim 操作員控制 31–60 | 27/30 | 15 | 15 | 27（其他控制方式，見 U10-Q4） |
| IndPenSim APC 控制 61–90 | 30/30 | 6 | 6 | 30（其他控制方式） |
| TEP 簡易示範乾淨回歸（`B\exp10`） | 10/15 | 2/15 | 2/15 | 2/15（基準無離群批，界線同 Q1；未另跑） |
| 合成正常 1000（乾淨基準） | 754 | 316 | 328 | **328** |
| 合成隱性鏡射 500（乾淨基準；452 批每支參數都在 ±3σ 內） | 482 | **127** | 469 | **469** |
| 合成正常 1000（基準第 3 批某特徵 +40σ） | — | — | 146 | 163 |
| 合成隱性鏡射 500（基準含 40σ 離群批） | — | — | **62**（關係檢查 0） | **429**（關係檢查 424） |

白話：
- Q1 在 IndPenSim 上關係檢查**實際上是關掉的**：基準批 7 的 pH 平均和其他 19 批差很多，它的留出殘差 3004（第二名 27）把界線撐到 3004，所有批都過得了（統計紅隊指出）。合成資料上只要基準裡混一批離群批，隱性偏移就從 469/500 掉到 62/500。
- Q1r 先把「比第二名大 10 倍以上」的基準批排除在界線計算外（模型照樣用它，畫面照樣提示它），IndPenSim 正常批不增加（2/10）、隨機切分不增加（80/300），故障批的關係檢查從 0 批變 8 批；含離群基準時隱性偏移恢復到 429/500。代價：合成正常批多 17/1000 被標（146→163）。
- 「其他控制方式」被標出（27/30、30/30）是**預期**（U10-Q4：三種控制方式當三種產品），不算誤報；P2-B3 的產品過濾會把它們標成「其他產品（不適用此模型）」，不算進需確認。
- 修正後**正常批仍有約 27%（IndPenSim 隨機切分）到 33%（合成）被標「需確認」**，遠高於名目 1%（主因是 T² 自考自）。畫面不得宣稱誤報率；建模時改為**量出並顯示**基準批輪流留出時的「需確認」比例（§6.3 第 4 點）。
- 統計誤差：10 批的 2/10，**單側 95% 上限約 51%**（全案統一用單側 95% Clopper–Pearson；設計 B 寫的 56% 是雙側 97.5%，已更正）。隨機切分的 300 次不是獨立樣本，只當方向佐證。

### 6.3 P2-B1（＝設計 B 的 B4-1）偵測修正【等裁決 U9】

照設計 B §3.1 採用，全部在 `src/health_index/batch_avm/`（`detectors/`、`health.py`、`interface.py` 不動；`tests/test_batch_avm_isolation.py` 照舊守著）。以下為定稿與【改】：

1. `config.py` 新增 `batch_heldout_folds: int = 20`、`batch_heldout_min_golden: int = 5`、【改】`batch_spe_outlier_ratio: float = 10.0`（暫定）。
2. `batch_avm/mapping.py`：
   - `BatchAvmModel` 新增 `spe_space_`（"xstar"｜"mspc"｜"none"）、`spe_lim_x_`、`heldout_spe_`、`golden_hint_`、【改】`spe_limit_excluded_`（被排除在界線外的基準批序號 tuple）。舊模型一律 `getattr(..., 預設)`。
   - `_spe_x(model, Xk)`、`_heldout_spe(Xk, r, config)`（折 f＝`i % K`，K＝`min(n, batch_heldout_folds)`）照設計 B。
   - 【改】`_robust_spe_limit(heldout, *, alpha, ratio) -> (limit, excluded_idx)`：把留出 SPE 由大到小排；當「最大／第二大 ≥ ratio」且剩下的批 ≥ 3，就排除最大那批，重複到不成立；界線＝剩下值的 `np.quantile(·, 1−alpha, method="higher")`。被排除的批**仍留在模型**，只是不參與界線。
   - `fit_batch_model()`：降維且 n ≥ 5 → `spe_space_="xstar"`、`spe_lim_x_`＝`_robust_spe_limit(...)`；`golden_hint_`＝留出 SPE 最大那批的序號、倍數、殘差最大的參數，並記 `excluded_from_limit: bool`。降維但 n < 5 → `"none"`。未降維：`mspc.k_ >= p_kept` → `"none"`，否則 `"mspc"`（行為同現況）。
   - `BatchAvmModel.domain(Xk)`、`score_batches()` 改用 `domain()`、summary 加 `spe_space`、`spe_note`、`golden_hint` 照設計 B。
3. `batch_avm/applicability.py`：leverage 改 PLS 潛在空間（`space_="pls_scores"`、`lev_limit_=3(A+1)/n`）；GPR 滿秩維持現況；其他 `space_="none"`；docstring 第 7–8 行錯誤說法改正。照設計 B §3.1 第 3 點。
4. 【改】**建模時量出並顯示「需確認」的基準比例**（統計紅隊）：`fit_batch_model` 同一組留出折（K＝`min(n, 20)`）裡，每折用其他批建完整模型（mapping＋applicability，同正式程序）評留出批，記 `golden_cv_flag_rate_`＝留出批被標「需確認」的比例與分子分母。成本：n=20 時 20 次建模（設計 B exp8 留一實測整支數秒內；精確耗時實作時量並寫 devlog，n=60 以上 NOT VERIFIED）。第 ⑦ 步顯示「用基準批輪流留出測試：{n} 批中有 {k} 批會被標『需確認』（約 {r:.0%}）。所以『需確認』不等於異常，請對照現場紀錄」。
5. `batch_avm/attribution.py::y_event_attribution()`（約 L77）與 `batch_avm/residual.py`（約 L83）的域閘改讀 `model.domain(Xk)["anomaly"]`；`domain_exit_attribution()` 未降維時的 `spe_over` 也改讀 `domain()`。
6. `frontend/batch_wizard.py`：`_bw_fit` 的 `spe_lim_ == 0` 判斷改 `summary.spe_space == "none"`；顯示 `golden_hint_`（倍數 ≥ 10 時橘字，並寫「批 7 沒有用來定關係檢查的界線」）；`_bw_detail` 不適用時寫「不適用：<原因>」；`score_figure()` 的 `ratios()` 對 None／非有限界線回 None。
7. 【改】**Ŷ 範圍規則（golden y ±5%）不改**，但畫面與設計寫明它有結構性誤標下限約 2/(n+1)（20 批約 10%，B 實測 31/300）：第 ⑦ 步說明加一句「預測超出建模時見過的範圍：基準只有 {n} 批時，正常批也約有 {2/(n+1):.0%} 會落在範圍外」。（設計 B §1.2 第 4 點寫「見 Q6」指錯題號，已更正。）

### 6.4 P2-B2（＝B4-2）IndPenSim 直接可用＋依批號切批【U10-Q4、Q5】

照設計 B §3.3 採用（`adapters/indpensim.load_process()`、`registry._BATCH_BUILDERS`／`batch_available()`、`catalog` 條目、`selection.cut_batches(batch_by=, y_rule=)`、精靈第 ④ 步批法選擇、`convert_cells` transform v2、`batch_onboarding`、`batch_analysis`）。【改】：
- **虛擬時間要標明**（現場紅隊）：IndPenSim 沒有日期，系統排在 2025-01-01 起的時間軸。批次精靈第 ①／⑧ 步、第 ⑨ 步與報告、首頁批次區塊的「開始時間」欄，資料來源是 IndPenSim 時一律加「（虛擬時間，原資料沒有日期）」；依批號切批時第 ⑨ 步與報告的第一欄改顯示批號。
- **依批號切批時可直接輸入批號範圍**（現場紅隊）：第 ①／⑧ 步在批法為「依批號」時多一組輸入「批號 從 __ 到 __」；新純函式 `bw.batch_range_to_time(name, machine, first, last) -> (start, end)`，用切批結果把批號換成時間再走原流程（不改 `do_cut` 的時間介面）。
- 91–100 標為「配方控制（含故障）」只依 repo 文件與數值欄交叉核對；Goldrick 原文**NOT VERIFIED**（U10-Q4 白話寫明）。

### 6.5 P2-B3（＝B4-4）報告指名參數、產品過濾、預測不可信時收起數字

照設計 B §3.5（`batch_cause()`、`score_test_interval` 存 cause／label、`result_summary` 卡片句、`batch_analysis.make_report` schema 2 與 `report_view` 新欄位）採用。【改】：
1. **其他產品的批不評、不進 G1／G2、不進首頁數字**（現場紅隊；與連續路徑 P0-8／T2-4 一致）：`score_test_interval` 評分後，測試批的產品（`batch_grades`）不在模型基準批的產品集合內 → `cause.conclusion="其他產品（不適用此模型）"`、`reasons=["other_product"]`，不算進「需確認」；`monitor_y_channel` 只收**同產品**的測試批的 X* 與 Y（G1／G2 序列不含其他產品）；報告加一行「另有 {N} 批是其他產品，未評」；`home_summary` 的需確認數不含它們。
2. **預測不可信時收起數字**（簡單性與現場紅隊；規則與 U6 同一題）：`cause.reasons` 含 `x_extrapolation` 或 `yhat_range` 的批，`report_view` 與第 ⑨ 步表格的「預測品質」欄寫「不可信（不顯示）」，數字只放在「工程師指標」摺疊區；其他產品的批完全不給預測值。
3. **G1 卡片與 G1 新門檻**：批次 G1 的校準長度＝這次同產品測試批數（P2-G1 的 `horizon`，見 §3.3）；卡片句「從 批 {label} 起偏{高/低}」照設計 B。測試 T-R4 **不得依賴 G1 新門檻下的特定偵測結果**：改用人工注入 +4σ 的批末 Y 階躍（大到任何合理門檻都會響）。
4. G2 卡片「只有 a／b 批可以判斷」照設計 B。

### 6.6 P2-B4（＝B4-3）自家資料（資料管理的資料版本）【U10-Q6】

照設計 B §3.4（`workspace_datasets.quality_y(name)` 從原檔＋`y_column`＋`source_row` 重讀 Y；`build()` 不改；精靈 `load_dataset` 填 Y；時間輸入以台灣時間解讀；資料管理說明文字）。【改】：
- **範圍明寫**：只涵蓋「資料管理」的資料版本；P1-M5／M7 的檔案、API 資料來源**不在範圍**（它們沒有化驗值欄）。
- `quality_y` 與 U8 的關係：若 U8 選 (b)，連續路徑也共用同一個 `quality_y`（§15 U8），T-O2 改成依 U8 的期望值；U8 選 (a) 時 T-O2 照設計 B（連續路徑仍 NaN）。
- **搬家後仍讀得到**：P0-4 的搬移／備份（`deploy/storage.py` 約 L617 已列 `uploads` 表）要帶走原檔；新增 T-O7「用搬移工具搬到新資料夾後 `quality_y` 仍讀得到、sha256 核對通過」。

### 6.7 P2-B5（＝B4-5）批次結果進首頁【U10-Q7】

照設計 B §3.6（`batch_analysis.home_summary` 只讀 report.json、`_home_view` 加 `home-batch` 區塊、「開啟報告」一鍵直達、不改燈號與待辦數）。【改】首頁每列的需確認數旁附「測試 {n} 批」與小字「需確認不等於異常」；其他產品的批不計入（§6.5）。若 P1 UI-L2（網址）已落地，按鈕走 `_sync_url`。

### 6.8 延後項（預設不做，除非使用者在 U10 要做）

- B4-1b 新批 T² 改 F 分配界線（公式出處 NOT VERIFIED；設計 B 建議先查證）。
- B4-6 整批曲線形狀（DTW）併入「需確認」。
- B4-7 用語（等 P1 UI-G5a）；B4-8 簡易設定帶入逐步設定。

### 6.9 測試

照設計 B §6 的 T-D1～T-D13（**T-D11 需要 IndPenSim adapter，移到 P2-B2 那批才加**）、T-I1～T-I9、T-O1～T-O6、T-R1～T-R6、T-H1～T-H4（WHY 與「拿掉會紅」照原文）。【改／新增】：

| 編號 | 測試 | WHY | 拿掉功能會紅 |
|---|---|---|---|
| T-D3（改） | 界線＝`_robust_spe_limit` 的結果；乾淨基準時等於留出 SPE 的 99% 分位（method="higher"） | 同設計 B | 改回 in-sample → 紅 |
| T-D10（改） | 合成：基準第 3 批某特徵 +40σ → `golden_hint_` 指到第 3 批與該參數、倍數 ≥ 10、`spe_limit_excluded_ == (3,)`；**隱性鏡射 100 批（5 seeds 合計 500）偵測 ≥ 80%**（F2 實測 429/500＝86%） | 一批離群基準批不能讓關係檢查失效（統計紅隊） | 拿掉排除規則 → 62/500＝12% → 紅 |
| T-D11（改） | IndPenSim（未下載整檔 skip，訊息寫明）：基準 1–20、測 21–30「需確認」≤ 3/10；91–100 ≥ 8/10；1–30 隨機 30 組（seed 20261010）總計 ≤ 35%；**`spe_limit_excluded_` 含批 7；91–100 中關係檢查單獨超限 ≥ 6 批**（F2 實測 8） | P2-4 驗收；且證明 IndPenSim 上關係檢查真的有作用 | 拿掉排除 → 關係檢查 0 批 → 紅 |
| T-D14（新） | `golden_cv_flag_rate_`：合成乾淨基準 20 批時有值、分母 20；第 ⑦ 步文字含「輪流留出」與比例 | 正常批被標的比例要量出來給人看，不能只寫「畫面不得宣稱誤報率」 | 不算 → 紅 |
| T-I10（新） | IndPenSim（U10-Q4＝a）：基準 1–20、測試 21–100 → 31–90 的 `cause.conclusion` 全為「其他產品（不適用此模型）」、不計入需確認；`y_monitor` 的 G1 序列只含 21–30 與 91–100 的批末值 | 其他產品的批混進 G1 會出現「從批 31 起偏」的假偏移（現場紅隊） | 拿掉產品過濾 → 紅 |
| T-R4（改） | G1 卡片：測試批第 5 批起批末 Y +4σ（人工注入）→ 卡片含「從 批 X 起偏高」；G2 `n_measured=1`、10 批 → 「只有 1／10 批可以判斷」 | 不依賴 G1 門檻細節，只驗卡片句與覆蓋率句 | 移除句子 → 紅 |
| T-R7（新） | leverage 超限的批：`report_view` 主表格字串不含該批 Ŷ 值、含「不可信（不顯示）」；工程師摺疊區含 Ŷ | 批次報告也要「預設收起」（U6） | 主表照印 → 紅 |
| T-I11（新） | IndPenSim 第 ⑨ 步與報告的時間欄含「虛擬時間」；`batch_range_to_time("indpensim","PEN-1",21,30)` 切出恰為批 21–30 | 假時間不能被當真；使用者能直接用批號挑批 | — |
| T-O7（新） | 搬移工具搬資料夾後 `quality_y` 仍可讀、sha256 相符 | 搬家後批次品質不能悄悄讀不到（P0-4 精神） | 搬移沒帶 uploads → 紅 |
| T-H5（新） | 首頁批次區塊文字含「測試 {n} 批」與「需確認不等於異常」；其他產品的批不計入 | 主管看數字要知道分母與意義 | — |

既有測試同步：`tests/test_batch_review_ui.py` 的 `spe_lim == 0` 分支改 `spe_space == "none"`；`tests/test_batch_mapping.py::test_highdim_projection_engages_on_wide_small_n` 改為「`spe_space` 為 xstar 時有限、為 none 時 inf」（設計 B §6）。

---

## 7. P2-5 主管數字：處理時間、誤報件數、效益卡、本月件數、CSV

> 來源：設計 C §1.1、§2.1、§3.1、§4.1（全文隨附 `design_C.md`）。本節為定稿，未重述的細節照設計 C 原文。

### 7.1 現況（`C\exp3_kpi.py` → `C\exp3_result.json`）

後端一直有算平均處理時間、誤報件數、效益估算，但**待辦頁一個都沒顯示**；「效益估算設定」改了沒反應。平均處理時間把「已知情境忽略」「刪產線時系統自動關掉」也算進去：測試資料真實處理平均 15.0 小時，系統算成 307.5 小時。待辦 CSV 已有 BOM 與關案人欄（P1-M1 已做）；時間線 CSV 沒有 BOM。

### 7.2 P2-K1（＝設計 C 的 C1）後端

照設計 C §3.1 第 1–4 點（`events.MTTR_REASONS`、`mttr_included`、`mttr_excluded_reason`、`kpi_summary`、`IncidentStore.stats()` 改用 `mttr_included`、`demo.event_overview(now=, product=)`、`timeline_to_csv` 加 BOM）。【改】：
1. `kpi_summary` 的 `mttr` 另回 `median_hr`、`n`（現場與統計紅隊：一件久案會拉高平均）。
2. **補評歷史資料的待辦不算進處理時間**（現場紅隊：接手後常被成批關掉）：`mttr_excluded_reason` 新增 `"backfill"`（`item.get("backfill")` 為真且已關案）；`kpi_summary.mttr.excluded.backfill` 計數；本月新開仍照設計 C 另列 `opened_backfill`。
3. `month.false_alarm_ratio`＝本月關案中確認誤報件數／本月關案件數（分母 0 → None）。
4. `kpi_summary` 新增 `by_line`：每條線一列 `{product, active, opened_month, closed_month, false_alarm_month, mttr_median_hr, mttr_n}`（只在 `product is None`＝全廠時回）。
5. 新增 `opened_g1`（與 `opened_process`、`opened_quality` 並列；種類對照見 §8.2），未知 kind 計入 `opened_other`。
6. `IncidentStore.stats()` docstring 寫明「畫面只讀 `kpi_summary`；`stats()` 只為相容保留」（簡單性紅隊）。

### 7.3 P2-K2（＝C2）畫面

照設計 C §3.1 第 5–7 點與 §4.1 文字（`workbench.event_kpis`、`demo_app._events_body`、Details 標題）。【改】：平均處理時間格寫「平均 6.4 小時｜中位數 3.1 小時（8 件）」；誤報格加「本月誤報比例 1／9」；全廠時在 5 格下方加一張「各產線」小表（`by_line`，最多 20 列，依未結件數排序）；排除說明加「補評歷史資料的待辦（n 件）」。

### 7.4 測試（`tests/test_event_kpis.py`）

照設計 C §6 的 T5-1～T5-10（本檔以 **TK-1～TK-10** 稱呼，避免與 §5 的 T5-x 撞號）。新增：

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| TK-11 | 3 件完成處置 1h、2h、100h → `mean_hr≈34.3`、`median_hr==2.0`、`n==3`；畫面字串含「中位數 2.0 小時（3 件）」 | 一件久案會讓平均失真，主管要看到中位數與件數 | 不給中位數 → 紅 |
| TK-12 | backfill 已關案 1 件（處理 50h）＋完成處置 1 件（2h）→ `mean_hr==2.0`、`excluded.backfill==1` | 接手時成批關掉的補評案不代表處理速度 | 拿掉 backfill 排除 → 紅 |
| TK-13 | `by_line` 兩條線各自計數正確；`false_alarm_ratio` 分母為 0 時 None | 主管要看得出是哪條線在出狀況 | — |
| TK-14 | kind 為 `g1` 的待辦計入 `opened_g1`；未知 kind 計入 `opened_other`，不計入製程 | 種類不能被歸錯（§8.2） | 未知 kind 落入製程 → 紅 |

---

## 8. P2-6 通知信內容與預覽（不寄信）

> 來源：設計 C §1.2、§2.2、§3.2、§4.2。本節為定稿。

### 8.1 現況

`notify.compose_notifications` 只給批次 G1／G3 用，產品程式**沒有呼叫端**；連續製程待辦沒有任何通知內容；品質種類待辦的 `direction` 固定 None（沒有偏高偏低）。

### 8.2 P2-N1（＝C3）`deploy/notices.py` 與卡片預覽

照設計 C §3.2（`IncidentNotice`、`data_time_text`、`record_time_text`、`unverified_label`、`notice_event`、`incident_notice`；卡片加「通知信預覽（Email 尚未串接，不會寄出）」）。【改】：
1. **種類用明確對照表**（三個紅隊一致）：`notices.KIND_ZH = {"process": "製程參數異常", "quality": "品質預測與實際不符", "g1": "化驗值偏移（只看化驗值）"}`；不認得的 kind 寫「其他（{kind}）」，**不得歸入製程**。`kpi_summary`（§7.2 第 5 點）與待辦清單種類文字（`frontend/fleet.py`、`workbench.py` 的 kind 判斷）共用同一張表（放 `deploy/notices.py`，frontend import 它）。
2. **g1 句型**（與 §3.6 同一句）：主旨「[中] {產線}／產品 {A}：化驗值偏{高/低}」；內文「化驗值相對正常基準段偏{高/低}，估計約從 {時間} 開始（{n} 筆化驗值）。這項檢查只看化驗值本身：請先核對化驗紀錄與儀器校正，再看同時段的製程參數待辦。」不列製程參數排名。
3. **偏高偏低附實際值與正常範圍**（現場紅隊）：直接用 `episodes.direction_text(item["direction"])`；P1 UI-L3（uiflow §3.1）會讓 `direction` 帶 `value`、`normal_mean`、`normal_sd` 與單位，文字變成「這段平均 152.3 kg/h，正常約 120.1」。**P2-N1 排在 UI-L3 之後**；舊待辦沒有這些鍵時照舊顯示波動倍數。
4. **是否仍在異常**：`episode.signal == "cleared"` → 「訊號已解除，尚未關案」；否則「到 {last_seen} 為止仍在異常」。
5. **換線回來的第一段**（現場紅隊；專案核心）：若待辦有 P1-6 批次 B 寫入的回歸段資訊（欄位名以 P1-6 B 落地後為準，設計見 `designs/p1/reentry_design_final3.md` §10 B），加一行「這段是換線（或停機）回來後的第一段：{verdict_text 短句}」。P1-6 B 尚未落地時這一行不出現；**由 P1-6 B 與 P2-N1 兩批中後落地者補測試 TN-10**。
6. **效能未驗證**：照設計 C（`unverified_label`），句子「開這件待辦的模型抓不抓得到偏移沒有驗證過，請對照現場紀錄判斷是否真的有偏移」。
7. 成本（Rule 6）：預覽只在卡片 `Details` 展開時才組（Dash：用 pattern-matching callback 於展開時填內容；做不到時限制只對清單前 50 張卡產生，並在 devlog 寫明）。

### 8.3 P2-N2（＝C4）品質種類的偏高偏低

設計 C 的 `demo.quality_direction(w)`【改】（現場與簡單性紅隊：P2-Q4 改成累積比對後，窗內平均可能不是那次比對的資料）：
- 若 `w["y_compare"]["done"]` 且有 `y_actual_mean`、`yhat_mean`（P2-Q4 存的**池內**平均）→ `diff = y_actual_mean − yhat_mean`，`basis="residual"`，文字「實際化驗值比模型預測高（低）約 |diff|（{起}～{迄} 這次比對、{n} 筆）」。
- 否則若預測被收起（`yhat_mean is None`：越域、預測不可用、其他產品）→ 回 None。
- 否則有 `yhat_drift_z` → `basis="level"`，「預測品質約高（低）於正常 |z| 個波動」。
- 都沒有 → None。
- `incident_plans` 品質分支：`d["direction"] = quality_direction(w)`。**依賴 P2-Q4**（要有 `y_compare`）。

### 8.4 測試（`tests/test_incident_notices.py`）

照設計 C §6 的 T6-1～T6-8（本檔稱 **TN-1～TN-8**）。【改】TN-3（quality_direction）改為：(a) `y_compare.done` 且池內平均 10.8／10.0 → residual、含「比模型預測高」與比對起迄；(b) 只有 `yhat_drift_z=-3.4` → level；(c) `yhat_mean is None`（越域）→ None。新增：

| 編號 | 測試 | WHY | 拿掉會紅 |
|---|---|---|---|
| TN-9 | parametrize kind ∈ {process, quality, g1, "foo"}：主旨與內文的種類文字依 `KIND_ZH`；g1 主旨不含「製程參數」；"foo" 含「其他（foo）」 | g1 被寫成「製程參數異常」會讓現場去查錯地方 | 改回「非 quality 一律製程」→ 紅 |
| TN-10 | （P1-6 B 落地後）待辦帶回歸段資訊 → 內文含「換線（或停機）回來後的第一段」 | 換線回來是本專案核心問題，通知要講 | — |
| TN-11 | `signal` 未解除 → 內文含「仍在異常」；已解除 → 「訊號已解除，尚未關案」 | 收信人要知道現在還在不在 | — |

---

## 9. P2-7 正式成績單（三條成功標準 × 三組資料）

> 來源：設計 C §1.3、§2.3、§3.3、§4.3。本節為定稿；統計、現場、簡單性三個紅隊對 P2-7 的修改全部併入。**不改 `validation/benchmark.py`、`tests/test_benchmark.py`**（舊判定原樣列在「舊判定」欄供對照）。

### 9.1 現況與重現（設計 C §2.3，腳本 `C\exp1_benchmark.py`、`exp4_holdout.py`、`exp5_seeds.py`、`exp2_g1_indpensim.py`）

- 舊 benchmark 四組都「通過」，但 DoD1 是在建模用的列上自己考自己（`benchmark.py` 約 L113）；DoD2 沒比時間；`benchmark.py` 約 L159 寫明「仍 seed 敏感 → 預設用穩健 seed」。
- 改走產品驗收規則：段外正常只有 4 段 → 誤報率 95% 上限 52.7%（證據不足）；tep_tp 沒用過的正常資料最多約 30 段 → 上限約 8.7–9.8%（永遠證據不足）。
- synthetic seed 0：舊判定未通過、產品規則通過；seed 7：「比管制圖早」打平。
- G1 現況：沒有漂移時 100 次有 41 次至少誤報一次。IndPenSim（L5 DTW）：沒用過的正常批 2/70、故障 7/10。

### 9.2 P2-S1（＝C5）沒用過的正常資料（adapter `n_holdout`）

照設計 C §3.3.1。【改】（統計與現場紅隊）：**TEP 打散版的 holdout 必須不放回抽樣**——從 m1d00 pool 中沒被任何段抽到的列（2001 列）不放回抽；`n_holdout` 超過可用列數 → `ValueError("沒用過的正常資料只有 N 列，要求 M 列")`。`DEFAULT_CARDS` 的 tep 改成 `n_holdout=1980`（33 個 60 筆時段；結果必然是證據不足，照實列）。保時序版維持最多 1800 列。

### 9.3 P2-S2（＝C6）連續製程成績卡

照設計 C §3.3.2 的模組 `src/health_index/validation/scorecard.py`（`STATUSES`、`fpr_status`、`matched_spc`、`point_spc`、`continuous_card`、`run_scorecard`、`render_markdown`、`main`）。【改】：

1. **多種子，事先寫定通過規則**（統計紅隊）：`DEFAULT_CARDS` 的種子改為 synthetic 0–19、synthetic_pgn 0–19、tep_tp 0–4、tep 0–4（強度同 v1）。每一項（DoD1、DoD2-1、DoD2-2、DoD2-3、DoD3）逐種子判定；**只有全部種子都通過才標「通過」**；有種子未通過 → 「未通過（{x}/{n} 個種子通過；沒過：{種子清單}）」；有種子是證據不足、其餘通過 → 「證據不足」。v1 原本單一種子的結果只放在「舊判定」欄。
2. **DoD1 的分母合併規則**：synthetic、synthetic_pgn 各種子的資料互相獨立 → 各種子的沒用過正常時段**合併**成一個分子分母再算 CP 上下限（20 個種子 × 約 60 段 ≈ 1200 段，足以證明 ≤ 5%）；tep、tep_tp 各種子共用同一份 m1d00 正常資料（種子只影響注入哪幾欄）→ **不合併**，只用種子 0 的 holdout 判 DoD1，notes 寫明原因。DoD1 的 notes 固定加一句「同一種子內相鄰時段前後相關時，95% 上限偏樂觀」。
3. **DoD2-2「抓得到」的判準統一用信賴界**（統計紅隊）：連續卡的 DoD2-2 依第 1 點逐種子判（每個種子偏移段至少一次持續告警）；IndPenSim 與批次 AVM 卡的「故障批抓到比例」改為 **CP 單側 95% 下限 > RECALL_MIN（0.5）才通過、上限 < 0.5 未通過、其餘證據不足**（7/10 的下限 0.39 → 證據不足）。
4. **DoD2-3「比管制圖早」**：照設計 C（與同等誤報的單變數管制圖比、用確認持續告警的位置、打平算沒比較早）。value 固定寫「管制圖到段尾第 {N} 筆仍未確認（資料到此為止，實際差距可能更大）」，**不寫「至少早 180 筆」這種像精確差值的句子**。`spc_ref_rows` 不在成績單重算：在 `deploy/acceptance.py` 加一個小公開函式 `spc_reference_rows(rep_or_groups) -> np.ndarray`，並把它的結果（`row_runs` 形式）寫進驗收報告 `groups["spc_ref"]`；成績單直接讀，避免兩處定義分岔（簡單性紅隊）。
5. **DoD3 改走產品路徑**（現場、簡單性紅隊；基準 HEAD 92a666c，reentry 已在 3ea970c 提交）：把驗收那顆 bundle 存到 `tempfile.TemporaryDirectory()`（不寫 `HEALTH_INDEX_MODELS_DIR`），呼叫 `demo.score_timeline(bundle_path, name, stop_gap_minutes=<policy 預設>, acceptance=demo._acceptance_dict(rep), n_holdout=..., **spec)`，讀回傳的 `reentries`：
   - 找出與乾淨回歸段、偏移段（`gt.segments` 的真值）列範圍重疊的回歸項目；**找不到 → 未通過，原因「系統沒有認出這段是換線回來」**。
   - 找到 → 乾淨段 `verdict=="clean"` 且偏移段 `verdict=="residual"` 才通過；value 列兩段的判定碼、`grade` 與畫面措辭（`label`）。`grade != "clean_verified"` 時畫面會寫「沒看到持續偏移」——依 Q-R7 這是預期，不算未通過，但 notes 寫明。
   - 刪除設計 C 的「reentry 未合併 → not_applicable」分支與 T7-7 的 skip 條件。
6. `legacy_v1`、`FileNotFoundError → skipped`、輸出檔與 meta 照設計 C。耗時：多種子後預估 10–20 分鐘（離線工具，Rule 6 只限線上路徑）；C8 第一次完整跑實測並寫 devlog。

### 9.4 P2-S3（＝C7）G1 卡與 IndPenSim（L5 DTW）卡

**G1 卡**【改】（三個紅隊一致：判準不得與 G1 設定矛盾）：
- 判準從設定讀：`α = config.g1_fa_alpha`、`H = config.g1_fa_horizon`（§3.3）；成績單印出「G1 設定：每 {H} 筆化驗值內誤報機率 {α:.0%}」。
- DoD1（沒有漂移時誤報與設定一致）：每格 **500 次**（種子 0–499；`instrument_drift.generate` 的歷史 200 筆、線上 H 筆）。**通過**＝CP 單側 95% 上限 ≤ 1.5·α；**未通過**＝CP 下限 > 1.5·α；其餘證據不足。1.5 倍為事先寫定的容許倍數，印在成績單。
- 格子：獨立（φ=0）、φ=0.6、「慢製程＋化驗雜訊」（AR(1) φ=0.95 加等變異白雜訊）。需要 `adapters/instrument_drift.generate` 新增選用參數 `phi: float = 0.0`、`meas_noise: float = 0.0`（預設值下輸出**逐位元不變**，TS-11 鎖）。誤設格的結果依 §3.2 的實測可能是未通過——照實列，不得調整判準讓它變綠。
- DoD2（比管制圖早）：與「**誤報對等**的個別值管制圖」比（統計紅隊）：管制線 L 取「沒有漂移時，H 筆內誤報機率等於 G1 在同格實測誤報率」的值（在同一組無漂移種子上二分搜尋 L）；再用**同一組種子**比緩漂 1.5σ 的確認延遲中位數。G1 中位數 < 管制圖中位數才通過；同時列漏抓數。
- DoD3：不適用（G1 沒有換線回來的結構）。

**IndPenSim 卡**【改】：
- 卡片標題「IndPenSim・整批曲線形狀比對（L5 DTW；不是畫面上的『批次品質分析』）」。
- DoD1 只用**同一種控制方式（配方控制）的批 21–30** 當通過依據（10 批，必然證據不足）；31–60、61–90 另列「其他控制方式（U10-Q4），不算進誤報」。
- DoD2-2 依 §9.3 第 3 點用 CP 下限。

### 9.5 P2-S4（新，原設計 C 附錄 B 的「批次 AVM 卡」）

依賴 P2-B1、P2-B2。用與畫面相同的路徑（`batch_wizard.do_cut`→`convert_cells`→`fit_from_job`→`score_test_interval`）：基準 1–20、測試 21–30 與 91–100（依批號切批）。DoD1＝21–30 被標「需確認」的比例（CP 三態；10 批必然證據不足，並附 `golden_cv_flag_rate_`）；DoD2-2＝91–100 被標「需確認」比例（CP 下限 > 0.5 才通過）；DoD2-1／2-3、DoD3 不適用（附原因）。資料沒下載 → skipped。

### 9.6 P2-S5（＝C8）第一次完整成績單與文件

跑一次完整成績單；把 `scorecard.md` 摘要（含所有未通過、證據不足項目）抄進 devlog；`docs/design/README.md` 與 README 加「成績單怎麼產出」；`docs/design/functional_design.md` 模組清單加 `quality_model.py`、`notices.py`、`scorecard.py`、`g1_resets.py`。

### 9.7 測試（`tests/test_holdout_adapters.py`、`tests/test_scorecard.py`）

照設計 C §6 的 T7-1～T7-13（本檔稱 **TS-1～TS-13**）。【改】：

| 編號 | 改什麼 | WHY |
|---|---|---|
| TS-2（改） | 打散版 holdout 來源列號**沒有重複**、與各段抽到的列交集為空；`n_holdout=2002` → ValueError | 重複列不是新證據（假重複），上限會偏樂觀 |
| TS-7（改） | DoD3：`drift_strength=0` → 未通過；`drift_strength=1.2` → 通過；**變異檢查**：monkeypatch `reentry.reentries` 回空清單 → DoD3 未通過且原因含「沒有認出」；刪除 skip 條件 | 成績單驗的必須是使用者畫面上同一條判定路徑 |
| TS-11（改） | G1 卡：判準 α 讀 `config.g1_fa_alpha`；用 `dataclasses.replace` 改 α 後判準跟著變；DoD2 的管制圖誤報與 G1 實測誤報差 ≤ 0.02（同種子）；`instrument_drift.generate()` 預設參數輸出與改前逐位元相同 | G1 標準不能和 G1 設定各說各話；比早晚前先拉平誤報 |
| TS-12（改） | IndPenSim 卡 DoD1 的批號只有 21–30；31–90 在「其他控制方式」欄；DoD2-2 7/10 → 證據不足 | 其他控制方式不是同一產品；有利與不利的判準要用同一把尺 |
| TS-14（新） | 多種子規則：構造 3 個種子結果（pass、pass、fail）→ 該項「未通過（2/3）」並列出沒過的種子；（pass、insufficient）→ 證據不足 | 一個種子通過不能當結論 |
| TS-15（新） | synthetic DoD1 合併 20 種子的分母 ≥ 59 時可判通過；tep_tp 只用種子 0 且 notes 寫明「種子共用同一份正常資料」 | 合併只能用在真正獨立的資料上 |
| TS-16（新） | 批次 AVM 卡（IndPenSim 未下載 skip）：DoD1 分母 10、狀態證據不足、附 `golden_cv_flag_rate` | P2-7 要有「畫面上那個」批次分析的成績 |

單元測試只跑 synthetic 少數種子（`seeds=range(3)`）與 G1 `runs=40`（數十秒）；完整成績單只在 P2-S5 人工跑一次。

---

## 10. 資料格式變更與相容（彙總）

| 位置 | 變更 | 舊資料怎麼辦 | 批次 |
|---|---|---|---|
| `ModelBundle.y_model_status` | 新增 dict（`prediction`：built／usable／reason／skill_r2／band_kind／band_oof_coverage…；`g1`：built／reason／n_y／calibration／y_interval_median_hours） | 舊 joblib 沒有 → 預測照舊顯示、時間線 `prediction_check="not_checked_old_model"`；不入指紋 | P2-Q3、P2-G2 |
| `ModelBundle.y_history` | 新增（fitted `YHistoryMonitor`） | 舊 joblib 為 None → `g1.reason="old_model"` | P2-G2 |
| `YHistoryMonitor` | 新屬性 `calibration_`；`h_eff_` 改為校準門檻；`points[].z` 改常態分數；`ks_D`；`summary.alarm_now／n_alarm_episodes／calibration`；`fit(horizon=)`、`score(reset_at=)` | `g1_calibration="legacy"` 可重現舊值；舊 pickle 沒有 `calibration_` → 視為 legacy | P2-G1 |
| `config.Config` | `g1_calibration`、`g1_fa_alpha`、`g1_fa_horizon`、`g1_calib_reps`、`g1_ar_max_order`、`g1_ar_se_margin`、`g1_dependence_model`、`y_skill_min`、`y_skill_min_obs`、`batch_heldout_folds`、`batch_heldout_min_golden`、`batch_spe_outlier_ratio` | frozen dataclass 只增；舊 bundle 的 config 缺欄位 → 一律 `getattr(cfg, name, DEFAULT.name)` | 多批 |
| 時間線 points | `g1_state`、`g1_alarm`、`g1_new_y`、`g1_evidence_id`、`g1_cusum_ratio`、`yhat_mean_untrusted`、`y_compare`（含池內 `y_actual_mean`、`yhat_mean`）、`out_of_range`；越域／不可用時 `yhat_mean`、`yhat_band` 為 None | 監控已存的舊分數沒有 → 讀取端一律 `.get()` | P2-Q2～Q4、P2-G2 |
| 時間線層級 | `g1`（`alarm`＝目前狀態）、`prediction_usable`、`prediction_reason`、`prediction_check`、`yhat_band_kind`、`yhat_band_coverage`、`quality_source` | `.get()` | 同上 |
| `score_timeline` 參數 | 新增選填 `g1_resets` | 不給＝不重設 | P2-G2 |
| `window_detail` | 新增選填 `stop_gap_minutes`；`soft_sensor` 加 `prediction_hidden`、`yhat_mean_untrusted`、`out_of_range`、`compare_scope`、`y_compare` | 不給＝舊行為（只用本窗） | P2-Q2、Q4 |
| 待辦 kind | 新增 `"g1"`；品質待辦 `direction` 由 None 變 dict（只有新開或嚴重度更新的） | 舊待辦不變；降版程式讀到未知 kind：明講不支援（同 P1 降版裁決） | P2-G3、P2-N2 |
| 新檔 `<DATA_DIR>/g1_resets.json` | schema_version 1（§3.5） | 沒有檔＝沒有重設；損壞＝拋例外不覆寫 | P2-G2／G3 |
| `policy.SETTINGS` | `g1_fa_alpha`（scope=model） | 舊 policy 檔沒有 → 預設 10% | P2-G4 |
| 驗收報告 | `y_fpr_reason`；`groups["spc_ref"]` 存列號（`row_runs`） | 舊報告沒有 → 卡片照舊；成績單對舊報告不適用 | P2-Q3、P2-S2 |
| `IncidentStore.stats()` | 平均處理時間只算完成處置；新增鍵 `mttr_n`、`ignore`、`process_deleted`、`backfill` | 鍵名不變，數字變小（畫面寫明排除規則） | P2-K1 |
| `demo.event_overview()` | 多回 `kpi` | 純加法 | P2-K1 |
| `timeline_to_csv()` | 開頭 BOM | 程式讀要用 `utf-8-sig` | P2-K1 |
| 批次 transform | v2：`batch_rule`、`y_rule`；batch_id 時 `batch_minutes=None` | v1 視為 minutes＋mean | P2-B2 |
| 批次報告 | `schema_version=2`（每批 `label`、`cause`；summary `spe_space`、`spe_note`、`golden_hint`、`spe_limit_excluded`、`golden_cv_flag_rate`） | 新程式讀 1 與 2；舊程式讀 2 停下明講 | P2-B1、B3 |
| `BatchAvmModel`／`ApplicabilityDomain` | 新屬性（§6.3） | `getattr` 預設；舊模型照舊算法 | P2-B1 |
| `registry` | 新增 `_BATCH_BUILDERS`、`batch_available()`；`available()` 不變 | — | P2-B2 |
| adapters | `synthetic.generate`／`tep.generate` 加 `n_holdout=0`、`holdout_gap_minutes=120`；`TEPGroundTruth.holdout_pool_rows`；`instrument_drift.generate` 加 `phi=0.0`、`meas_noise=0.0` | 預設值下輸出逐位元不變（TS-1、TS-11 鎖） | P2-S1 |
| 新模組 | `deploy/quality_model.py`、`deploy/notices.py`、`deploy/g1_resets.py`、`validation/scorecard.py` | — | — |
| 成績單輸出 | `scorecard.json`（schema 1）、`scorecard.md`（UTF-8 BOM）；`.gitignore` 加 `scorecard_output/` | — | P2-S2 |

---

## 11. 實作批次與順序

- **預設在 P1 剩餘 20 批（`docs/handoff/README.md` §2.1）全部完成後開始**。若要提前，「P1 前置」欄列出每批真正依賴的 P1 批；畫面落點以**後端欄位與函式語意**為準，函式被 P1 搬家時依名稱或欄位找新位置，**不得回退 P1 的改動**。
- 每批照 `batch_protocol.md`，另加 §12 的 P2 規則。commit 訊息帶批次編號（例如「（P2-G1）」）。
- 「等裁決」的批次在使用者回覆 §15 之前不能動工；其餘可先做。

| 順序 | 批次 | 原設計 | 範圍（檔案＋函式） | 驗收測試 | 依賴 | P1 前置 | 等裁決 | 風險 |
|---|---|---|---|---|---|---|---|---|
| 1 | **P2-Q1** 帶寬圖例照實寫 | A P2-2c | `deploy/demo.py::score_timeline`（`yhat_band_kind`、`yhat_band_coverage`）；`frontend/workbench.py::band_legend_text`（新）、`quality_evidence`；`frontend/demo_app.py::_run`、`_detail` | T4-10 | — | — | 不需 | 低 |
| 2 | **P2-Q2** 越域與其他產品收起預測 | A P2-3 | `demo.score_timeline`（越域窗）；`demo.window_detail`（產品檢查、`prediction_hidden`）；`demo.out_of_range_params`（新）；`deploy/episodes.py::_quality_unknown`；`demo_app` 下鑽與工程師展開；`workbench.quality_evidence` | T5-1～T5-6；開工先做 §4.6 的 17 檔試跑清單 | Q1 | UI-L3（`direction_text` 帶實際值與單位）、UI-L1 | U6 | 中（既有測試多） |
| 3 | **P2-Q3** 預測力、覆蓋率、為什麼沒有預測 | A P2-2a | `deploy/quality_model.py`（新：`fit_quality_parts`、`blocked_cv`）；`demo.build_and_save_model`；`deploy/acceptance.py::acceptance_from_dataset`、`_y_holdout_fpr`；`deploy/bundle.py::ModelBundle.y_model_status`；`demo.score_timeline`（`_prediction_usable`、`quality_source`）；`workbench.acceptance_card`；`config`（`y_skill_min`、`y_skill_min_obs`） | T4-1～T4-4、T4-11～T4-14 | Q2 | UI-L1 | U5、U6、U8 | 中高 |
| 4 | **P2-Q4** 稀疏化驗值累積比對 | A P2-2b | `demo.quality_comparisons`（新）；`demo.score_timeline`（池、`y_compare`、按比對次數計持續）；`demo.window_detail(stop_gap_minutes=)`；呼叫端 `demo_app._detail`、證據頁、`demo.incident_detail` | T4-5～T4-9 | Q3 | UI-L1 | 不需 | 中 |
| 5 | **P2-K1** 主管數字後端 | C1 | `deploy/events.py`（`MTTR_REASONS`、`mttr_included`、`mttr_excluded_reason`、`kpi_summary`、`IncidentStore.stats`）；`demo.event_overview`、`demo.timeline_to_csv` | TK-1～TK-7、TK-10～TK-14 | — | — | U11 | 低 |
| 6 | **P2-K2** 主管數字畫面 | C2 | `workbench.event_kpis`（新）；`demo_app._events_body`；效益設定 Details 標題 | TK-8、TK-9 | K1 | UI-G1 | U11 | 低 |
| 7 | **P2-N1** 通知內容與預覽 | C3 | `deploy/notices.py`（新：`KIND_ZH`、`incident_notice` 等）；`workbench.event_list`（展開時才組預覽）；`frontend/fleet.py`、`workbench.py` 種類文字改讀 `KIND_ZH` | TN-1、TN-2、TN-4～TN-9、TN-11 | — | UI-L3；P1-6 B（TN-10，後落地者補） | U11 | 中 |
| 8 | **P2-N2** 品質待辦偏高偏低 | C4 | `demo.quality_direction`（新，讀 `y_compare`）；`demo.incident_plans` 品質分支 | TN-3 | Q4、N1 | — | 不需 | 低 |
| 9 | **P2-G1** G1 門檻模擬校準 | A P2-1a | `src/health_index/y_history.py`（`fit(horizon=)`、常態分數、AR／ARMA、校準、`score(reset_at=)`、`alarm_now`、`n_alarm_episodes`）；`config`；`frontend/batch_wizard.py::monitor_y_channel`、`batch_avm/residual.py::fit_residual_monitor`（`horizon`）；`tests/p2_fixtures.py`（新） | T1-1～T1-12（含 `HEALTH_INDEX_FULL_GRID=1` 一次） | — | — | **U1、U2** | 高（判斷數學；批次 G1／G2 一起變） |
| 10 | **P2-G2** G1 接到連續製程 | A P2-1b | `quality_model.fit_quality_parts`（加 G1）；`ModelBundle.y_history`；`demo.score_timeline(g1_resets=)`、`_g1_annotate`（新）；`deploy/g1_resets.py`（新：`for_line`、`add`）；`deploy/monitor.py::_static_line` 傳 resets；產線頁 G1 顯示；`workbench.acceptance_card` | T2-1～T2-9 | G1、Q3 | UI-L1 | U3、U8 | 中 |
| 11 | **P2-G3** G1 待辦與重新累計 | A P2-1c | `episodes._FIELDS["g1"]`、`evidence_of`、`_severity_key`；`demo.incident_plans`（kinds 加 g1）；`frontend` 關案 callback（勾選→`g1_resets.add`）；產線頁「重新開始累計」按鈕；證據頁 g1 | T3-1～T3-7、TN-9 的 g1 部分 | G2、N1 | UI-G1（姓名來源、危險動作樣式） | U3、U4 | 中 |
| 12 | P2-G4（選）G1 誤報設定進判斷規則 | A P2-1d | `deploy/policy.py::SETTINGS`；建模讀 policy 快照 | TG4-1：改設定只影響之後建的模型、留稽核；模型 `calibration_.alpha` 等於建模當下設定 | G2 | — | U2 選放進設定 | 低 |
| 13 | **P2-B1** 批次三個計算修正 | B4-1 | `batch_avm/mapping.py`（`spe_space_`、`_spe_x`、`_heldout_spe`、`_robust_spe_limit`、`golden_hint_`、`golden_cv_flag_rate_`、`domain()`、`score_batches`）；`batch_avm/applicability.py`；`attribution.py`、`residual.py` 域閘；`config` batch_*；`batch_wizard._bw_fit`、`_bw_detail`、`score_figure` | T-D1～T-D10、T-D12～T-D14（T-D11 移到 B2） | — | — | **U9** | 高（判斷數學） |
| 14 | **P2-B2** IndPenSim＋依批號切批 | B4-2 | `adapters/indpensim.load_process`；`adapters/registry.py`；`deploy/catalog.py`；`batch_avm/selection.cut_batches`；`batch_wizard`（`batch_sources`、`do_cut`、第 ④ 步、`convert_cells` v2、`score_test_interval`、`batch_rule_text`、`batch_range_to_time`、批號標籤、虛擬時間標示）；`batch_onboarding`；`batch_analysis` | T-I1～T-I9、T-I11、T-D11 | B1 | — | U10 | 中 |
| 15 | **P2-B3** 報告指名參數、產品過濾、收起 Ŷ | B4-4 | `batch_wizard.batch_cause`（新）、`score_test_interval`（cause、label、產品過濾）、`monitor_y_channel`（同產品）、`result_summary`；`batch_analysis.make_report`（schema 2）、`report_view` | T-R1～T-R7、T-I10 | B1、B2、G1 | — | U6、U10 | 中 |
| 16 | P2-B4 自家資料 | B4-3 | `deploy/workspace_datasets.quality_y`（新）；`batch_wizard.load_dataset`、`_data_time`；`frontend/data_workspace.py` 說明文字 | T-O1～T-O7 | B2 | — | U8、U10 | 中 |
| 17 | P2-B5 批次結果進首頁 | B4-5 | `batch_analysis.home_summary`（新）；`demo_app._home_view`、`_home_batch`、開啟報告 callback | T-H1～T-H5 | B3 | UI-L2、UI-G3 | U10 | 低 |
| 18 | **P2-S1** 沒用過的正常資料 | C5 | `adapters/synthetic.generate`、`adapters/tep.generate`（不放回）、`TEPGroundTruth.holdout_pool_rows`；`adapters/instrument_drift.generate`（`phi`、`meas_noise`） | TS-1、TS-2；`test_benchmark`、`test_tep`、`test_synthetic` 照過 | — | — | 不需 | 低 |
| 19 | **P2-S2** 連續製程成績卡 | C6 | `validation/scorecard.py`（新）；`deploy/acceptance.py::spc_reference_rows`（新）＋報告存 `groups["spc_ref"]`；`.gitignore` | TS-3～TS-10、TS-13～TS-15 | S1 | P1-6 A1（已完成） | U11 | 中 |
| 20 | **P2-S3** G1 卡與 IndPenSim DTW 卡 | C7 | `scorecard.g1_card`、`indpensim_card` | TS-11、TS-12 | S2、G1 | — | U2 | 中 |
| 21 | **P2-S4** 批次 AVM 成績卡 | 新 | `scorecard.batch_avm_card` | TS-16 | S2、B1、B2、B3 | — | — | 低 |
| 22 | **P2-S5** 第一次完整成績單與文件 | C8 | 跑完整成績單；devlog；`docs/design/README.md`、`functional_design.md` | 無新測試 | 全部 | — | — | 低 |
| 延後 | B4-1b、B4-6、B4-7、B4-8 | B | §6.8 | 設計 B §6 | — | B4-7 等 UI-G5a | U10 | — |

**驗收最小集與可停點**（算力不夠時照此停）：

| 審查報告項目 | 驗收最小集 | 補齊 |
|---|---|---|
| P2-1 | P2-G1、G2、G3 | P2-G4、P2-S3 |
| P2-2 | P2-Q1、Q3、Q4 | — |
| P2-3 | P2-Q2（＋批次部分在 P2-B3） | — |
| P2-4 | P2-B1、B2、B3（「IndPenSim 不用轉檔就能跑完、正常批誤標明顯下降」在此成立） | P2-B4（自家資料）、B5（進首頁） |
| P2-5 | P2-K1、K2 | — |
| P2-6 | P2-N1、N2 | TN-10（等 P1-6 B） |
| P2-7 | P2-S1、S2、S3 | P2-S4、S5 |

每一組做完都是可交付的停點；若必須砍，建議保留順序：Q（品質）→ K、N（主管數字與通知，改動小）→ G（G1）→ B 最小集 → S（成績單）。

---

## 12. 測試總則（P2 專用，補 `batch_protocol.md`）

### 12.1 共用夾具 `tests/p2_fixtures.py`（新，P2-Q3 或 P2-G1 先到者建立）

- `ar_noise(rng, n, phi)`：phi 為數字＝AR(1)、tuple＝AR(p)，邊際變異 1（以長模擬標準化，見 `F\exp_f1_g1.py::ar_unit`）。
- `slow_plus_noise(rng, n, phi=0.95)`：AR(1) 加等變異白雜訊，除以 √2（統計紅隊的誤設情境）。
- `gamma_marginal(x)`：常態分數轉成 Gamma(2) 邊際（右偏）。
- `y_only_frame(seed, n, y_every, phi, shift_at=None, shift_sigma=0, products=None)`：X 與 Y 無關、Y 每 y_every 列一筆；經 `dataframe.from_frame` 暫時註冊到 registry，用完 `registry._BUILDERS.pop`（比照 `tests/test_y_quality.py::broken_xy`）。
- `predictable_frame(seed, y_every, n_golden_y=60)`：Y＝X·w＋小雜訊，正常基準段 Y ≥ 60 筆（避開小樣本閘，§4.1）。
- `full_grid() -> bool`：讀 `HEALTH_INDEX_FULL_GRID`。
- 信賴界一律 `from health_index.deploy.activation import fpr_upper95, fpr_lower95`。

### 12.2 變異測試（每批至少這些；注意 `batch_protocol.md` §5 的 pythonpath 陷阱）

- P2-Q1：圖例改回「conformal 帶（近似覆蓋）」。P2-Q2：拿掉 `window_detail` 產品檢查；拿掉 `_quality_unknown` 越域條件。P2-Q3：預測力改用訓練列 R²；`band_oof_coverage` 寫死 0.9。P2-Q4：池改成重疊最近 5 筆；拿掉累積。
- P2-K1：`mttr_included` 改回只排除 false_alarm；拿掉 backfill 排除。P2-N1：kind 改回「非 quality 一律製程」。P2-N2：`quality_direction` 改讀窗內平均。
- P2-G1：拿掉常態分數；校準改回固定 h；忽略 `horizon`；拿掉 `reset_at`；`alarm_now` 改回 `alarm`。P2-G2：拿掉 `segs>=0` 過濾；不傳 `g1_resets`。P2-G3：關案勾選不寫 resets。
- P2-B1：SPE 改回 Z 空間；leverage 改回 pinv；拿掉離群批排除。P2-B3：拿掉產品過濾；主表照印 Ŷ。
- P2-S1：holdout 改有放回。P2-S2：DoD3 改成只看乾淨段；`reentries` 回空清單時不判未通過；多種子改成「任一通過即通過」。P2-S3：G1 判準寫死 5%。

### 12.3 執行時間預估（Rule 6 揭露；實測寫 devlog）

| 測試群 | 預設 | 完整網格 |
|---|---|---|
| T1（G1 校準） | 約 1–2 分鐘 | 約 6–10 分鐘（約 1500 次 fit × 0.3 秒） |
| T2、T3 | 約 2–4 分鐘（建模＋時間線，20 種子的 T2-3 最久） | — |
| T4、T5 | 約 1–3 分鐘 | — |
| T-D、T-I（IndPenSim 需資料） | 約 1–2 分鐘 | — |
| TS（成績單單元） | 約 1 分鐘 | 完整成績單 10–20 分鐘（只在 P2-S5 跑） |

現有全套約 25 分鐘（`batch_protocol.md` §3）；P2 全部做完預估再加 8–15 分鐘（NOT VERIFIED，實作時量）。

---

## 13. 暫定值總表（真實產線資料上線後都要重校；併入 `docs/handoff/README.md` §2.3「重新校正所有暫定值」）

| 值 | 暫定 | 出處 | 位置 |
|---|---|---|---|
| G1 誤報設定 α（每 200 筆化驗值） | 10% | U2；F1／設計 A E3 | `config.g1_fa_alpha`（U2(b) 時也在判斷規則設定） |
| G1 校準長度 | 連續 200 筆；批次＝同產品測試批數 | F1 short | `g1_fa_horizon`、呼叫端 `horizon` |
| G1 模擬次數 | 1000 | 設計 A（約 0.3 秒） | `g1_calib_reps` |
| G1 AR 安全量 | 1 個標準誤 | 設計 A E1b（C7 vs C8 vs C9） | `g1_ar_se_margin` |
| G1 ARMA 採用規則 | AIC 比 AR 小 | F1（C8A vs C8G） | `g1_dependence_model` |
| G1 測試／成績單容許倍數 | 1.5·α | 統計紅隊建議、本檔寫定 | 測試與 `scorecard` 常數 |
| 預測力門檻 | R² 0.5 | 設計 A E6（可預測 ≈0.9、不可預測 ≈0，0.5 居中） | `y_skill_min` |
| 預測力最少化驗值 | 20 筆（結構下限，非檢定力） | §4.3 | `y_skill_min_obs` |
| 越域列參數 | 整窗 ≥ 50% 超出正常基準範圍或 |z| ≥ 3；前 3 名 | 設計 A | `out_of_range_params` |
| 批次關係檢查離群批倍數 | 10 倍 | 設計 B 提示倍數；F2 | `batch_spe_outlier_ratio` |
| 批次留出折數上限／最少基準批 | 20／5 | 設計 B §2.3 | `batch_heldout_folds`、`batch_heldout_min_golden` |
| 成績單誤報目標 | 5%（沿用 `activation.TARGET_FPR`） | P0 裁決 | `scorecard.FPR_TARGET` |
| 成績單抓到門檻 | CP 下限 > 0.5 | 統計紅隊 | `scorecard.RECALL_MIN` |
| 同等誤報管制圖 | 建模列滑動窗 max|z| 的 95 百分位 | 設計 C | `SPC_MATCHED_QUANTILE` |
| 成績單種子 | synthetic／pgn 0–19、tep／tep_tp 0–4、G1 500 次 | 統計紅隊 | `DEFAULT_CARDS` |

---

## 14. 已知限制與 NOT VERIFIED

**偵測能力的限制（照實揭露，不得美化）**
1. G1：化驗值「慢製程＋化驗雜訊」時，C8A 守住誤報但 1σ 階躍 200 筆內約 64% 抓不到、2σ 約 29%；C8 抓得到但誤報約 3.7 倍（F1）。這是統計本質，U1 二擇一。
2. G1：正常基準化驗值只有 60 筆時，強相依誤報 0.16–0.26、慢製程＋雜訊 0.39–0.56（任何做法都一樣）；20–59 筆只量了獨立資料的批次情境（F1 short、RT_field）。
3. G1：化驗值亂序／晚到不處理（lifecycle §8「首階段限固定快照」，M4 再做）；KS 層的實際貢獻未量（P2-G1 附帶量測）。
4. 預測力閘在化驗值 20–49 筆時常把可預測的模型收起（r3：真實 R²=0.9、n=20 只有 50% 判可用）；門檻 0.5 只在 6 份資料上看過。
5. 稀疏累積比對約要 3 倍殘差標準差才穩定告警（`y_health.map_health` 規則，本輪不改）；更小的純 Y 偏移由 G1 負責。
6. 帶寬覆蓋率量的是「4/5 資料建模、1/5 驗證」的程序，不是保證；名目 90%、實測 0.82–0.88（r4）。
7. 批次：修正後正常批仍約 27%（IndPenSim 隨機切分）～33%（合成）被標「需確認」；Ŷ 範圍規則有約 2/(n+1) 的結構性誤標。
8. TEP 保時序的沒用過正常資料最多約 30 段 → 誤報那一格永遠「證據不足」（上限約 8.7–9.8%）；TEP 打散版不放回後約 33 段 → 也是證據不足。
9. 自家資料（檔案、API、資料管理）的線沒有化驗值（§2.7、U8）。

**NOT VERIFIED（尚未實測或未查證）**
- `blocked_cv` 的 `oof_coverage` 本身未實測；T4-13 的容許範圍 [0.70, 0.97] 是依 r4 的段外覆蓋推估，實作者第一次跑要記錄實測值，落在範圍外要回報、不得放寬。
- 批次 `golden_cv_flag_rate_` 在基準 60 批以上的耗時；留出界線 n=300、p=400 約 0.8 秒（設計 B 換算）。
- Q1r 在 TEP 簡易示範上的數字（基準無離群批時應與 Q1 相同，未另跑）。
- 設計 B 的 exp1／exp4／exp8／exp11 已由紅隊或總設計者核對；其餘（exp2、3、5、6、7、9、10、12）未經第二人重跑。
- 設計 C 的 holdout 經 `acceptance_from_dataset` 整合路徑（`groups["outside"]`）只在實驗中以另外評分驗證（exp4）；四組資料都要在 P2-S2 第一次實作時實測。synthetic_pgn 加 holdout 後改成整段建模的數字未實測。
- 成績單 DoD3 走 `score_timeline` 找回歸段的做法未實跑；多種子成績單的耗時未實測。
- 新批 F 分配界線公式是否出自 Nomikos & MacGregor 1995；IndPenSim 欄位語意與 91–100 的控制方式（Goldrick 原文）。
- P2 全部測試加入後的全套耗時。

**文獻 NOT FOUND**（`docs/literature_crossref.md` 沒有登錄，本設計不引用）：CUSUM、ARL、Shewhart 個別值管制圖、EWMA、常態分數轉換、AR／ARMA 配適與 AIC、Newey–West、Clopper–Pearson、Bonferroni、QSAR leverage 3(p+1)/n、PLS 潛在空間 leverage、留出（交叉）殘差界線、Sakoe–Chiba 帶、同等誤報比較。

---

## 15. 需要使用者決定的事（白話；依重要性排序，每題附建議）

> 互相牽動的題目已合併（原 Q-A2＋Q-C7；Q-A4＋通知種類；Q-A6＋Q-A7＋批次報告收數字）。全部照建議時，可以只回「照建議」。

**U1　化驗值偏移檢查（G1）的門檻要不要改？化驗值本身會慢慢起伏時怎麼辦？**（會動到判斷數學）
- 現況：門檻是固定規則，沒有偏移時每 200 筆化驗值有 37%（前後無關）到將近 100%（前後相關）的機會誤報；批次歷史 20 批時 40 批內誤報 27.5%。
- 改法：建模時依這條線化驗值的起伏方式，用電腦模擬算門檻，讓誤報接近您設定的值；**算門檻用的長度＝實際要看的長度**（連續製程每 200 筆；批次＝這次測試幾批）。全系統一套（批次精靈、殘差監控一起變）。
- 其中一個要您選的取捨：化驗值「製程慢慢變＋化驗本身有誤差」時（工廠常見），
  - (a-i) **把這種起伏當正常（建議）**：誤報守在設定值附近（模擬 7%）；代價是這類線上 1 倍標準差的跳動 200 筆內約三分之二抓不到、2 倍約三成抓不到。畫面會在這類線上明講。
  - (a-ii) 把這種起伏當可疑：小偏移抓得到（1 倍跳動 200 筆內約七成抓到），但誤報會是設定值的約 4 倍（模擬 37%）。
- 其他選項：(b) 只有連續製程用新門檻、批次維持舊的；(c) 不改。
- 建議 **(a) 全系統一套＋(a-i)**：同一份化驗值不該在兩個畫面判得不一樣；「設定值說話算話」，弱點逐線揭露。不管選哪個，正常基準化驗值少於 100 筆時誤報都可能偏高（畫面會講）。

**U2　G1「沒有偏移時多常誤報」設多少？成績單用同一個標準嗎？**
- 說法改成實際算得出來的量：「每 200 筆化驗值內，沒有偏移卻誤報的機率」（以每 4 小時一筆化驗換算，200 筆約 33 天）。選項：5%／**10%**／20%。10% 時：1 倍標準差的跳動約 13 筆抓到（前後相關高時約 58 筆）；5% 時會再慢一些。
- 放哪：(a) 程式固定；(b) **放進「判斷規則設定」**（要填姓名、理由，有稽核；建模時存進模型，只影響之後建的模型）。
- 成績單的 G1 誤報標準**自動讀這個設定**：實測誤報的信賴上限 ≤ 設定值的 1.5 倍才算通過（取代原設計 C 的「≤ 5%」——那會讓照設計做好的 G1 永遠不通過）。
- 建議 **10%、(b)**。

**U3　G1 的累計什麼時候重新開始？**
- (a) **建議**：換產品、停機都接著累計（只略過其他產品的化驗值，跨好幾次換線慢慢偏的儀器也抓得到）；**由人宣告才重新開始**——關 G1 待辦時勾「儀器已校正／已處置，重新累計」，或在產線頁按「以目前的化驗值重新開始累計」（都要填姓名、理由，有紀錄）。
- (b) 每次換產品或停機回來都重新累計（與製程告警規則一致，但每段化驗值少時幾乎抓不到慢偏）。
- (c) 接著累計，不提供重新開始。**不建議**：實測偏移修好後警報還會再亮約 95–260 筆（每 4 小時一筆＝16–43 天），關案後會一直出現「關案後又異常」。

**U4　G1 偏移要不要自動開待辦？**
- (a) **建議**：開，種類「化驗值偏移（只看化驗值）」、嚴重度「警告」；通知與主管數字把它當獨立一類（不會被寫成「製程參數異常」）。前提是 U1 先改門檻，否則待辦會被誤報淹沒。
- (b) 只在產線頁顯示，不開待辦。

**U5　品質預測「準不準」怎麼判？化驗值少時怎麼辦？**
- 建模時用前後分段測試量「預測力」（0＝等於猜平均，1＝完全準）。實測：發電廠 0.93、鋼廠 0.91、TEP 示範約 0。門檻 **0.5**（暫定）。
- 代價（新量測）：化驗值只有 20–30 筆時，真的很準的模型也有一半到四分之一會被判「不足」而收起預測線；50 筆以上幾乎都判得對。預測不了的模型不會被誤放。
- 化驗值少於 20 筆時：(a) **不畫預測線**，寫「化驗值太少，無法確認預測準不準」（建議）；(b) 照畫，但標「預測準不準未驗證」。
- 建議 **0.5、(a)**；被收起時畫面講原因，化驗值本身仍由 G1 看。

**U6　預測不可信時（預測力不足、超出建模範圍、其他產品），品質告警與數字怎麼處理？**（連續製程與批次報告同一規則）
- (a) **建議**：這些時段的品質告警當作「無法判讀」（不開品質待辦，也不把進行中的品質待辦當成已解除）；預測數字預設收起、寫「預測不可信」與超出的參數（用實際值與正常範圍）；工程師視圖可以按「仍要查看（僅供參考）」；其他產品完全不給數字。
- (b) 完全不給任何預測數字（工程師也看不到）。
- (c) 照舊判、照舊顯示。

**U7　預測範圍那條帶子要不要換算法？**
- 現況：圖例寫「conformal 約 90%」，實測只有 82–88%（帶子是用建模資料本身校準的）。
- (a) **建議**：本輪不改算法，圖例照實寫，並在建模時量出實際覆蓋率顯示出來（量不到就寫「未驗證」）。
- (b) 改用專案批次分析已在用的 CV+ 方法（Barber 等 2021，文獻已查證）算帶子：覆蓋率有理論保證（最差約 80%，實務常接近 90%），但會改到品質預測的判斷數學與時間線數字，需另一批與獨立複審。

**U8　自家資料（檔案、API、資料管理）的線要不要這一輪就接化驗值？**
- 現況：這些線**完全沒有化驗值資料**，所以 G1、品質預測、越域收數字都碰不到。
- (a) **建議**：這一輪先只在示範資料上做完，自家資料線的產線頁明寫「這條線的資料沒有化驗值，化驗值偏移檢查與品質預測不適用」；把「自家資料的化驗值路徑」（資料版本保存化驗值與化驗時間、檔案／API 來源宣告化驗欄、資料流裡化驗值晚到與更正的處理）列為下一階段（P3）另外設計——化驗值晚到的處理在設計文件中本來就排在 M4。
- (b) 這一輪讓「資料管理的資料版本」帶出化驗值（與批次分析共用同一個讀取函式），資料管理套用的線與舊方式建的線也評 G1 與品質預測；檔案／API 資料流仍不做。工作量約多 1–2 批，化驗值晚到仍不處理。

**U9　批次分析的三個計算修正要不要做？**（會動到批次的判斷數學，連續監控不受影響）
- 這三個是「算錯」不是「設太嚴」：預測不可信的距離在批數少時失真；「參數之間關係」的檢查在模型壓縮後算不出來卻拿雜訊判；界線用建模批自己考自己。
- (a) **建議**：做，而且關係檢查的界線**先排除明顯離群的基準批**（例如 IndPenSim 的批 7，畫面會指出來並說明它沒用來定界線）：正常批 8/10 → 2/10、示範 10/15 → 2/15、故障 9/10；IndPenSim 上關係檢查從「等於關掉」變成單獨就抓到 8/10 故障批；基準混進一批離群批時，「每支參數都正常、只有關係變了」的偏移仍抓到 86%（不排除只剩 12%）。
- (b) 做，但不排除離群基準批：IndPenSim 上關係檢查實際上關掉，畫面要寫明「目前失效」。
- (c) 不做。
- 不管選哪個：修正後正常批仍約 27–33% 會被標「需確認」，畫面會寫「需確認不等於異常」，並顯示建模時量到的比例。

**U10　批次分析的其他小題（全部照建議即可）**
- IndPenSim 的三種控制方式（配方、操作員、APC）當成三種「產品」：**是**（基準不混；其他控制方式的批標「其他產品，未評」）。註：91–100 批屬配方控制只依專案文件，原論文未查證。
- 依批號切批時每批品質值用：**批內最後一筆化驗**。
- 自家資料品質欄遇到 -9999、-99999、99999：**一律當未量測並列出筆數**。
- 批次結果進首頁：**只列報告摘要與「開啟報告」，不亮燈、不開待辦**。
- 延後：新批 F 分配界線（先查證文獻）、整批曲線形狀比對、簡易設定帶入逐步設定、用語批（等 P1 用語批）。
- 「預測超出建模時見過的範圍」規則不改，畫面寫明「基準 20 批時，正常批也約有 10% 會落在範圍外」。

**U11　主管數字、通知、成績單的小題（全部照建議即可）**
- 平均處理時間只算「完成處置」：不算確認誤報、已知情境忽略、刪產線自動關、缺開案時間的舊紀錄、**補評歷史資料**；同時顯示**中位數與件數**。
- 從某條產線進待辦頁：數字顯示這條線的；全廠時另有各產線小表。
- 「本月」：依台灣時間、系統開案時間；補評歷史資料另列件數。
- 通知：只在卡片預覽，不存待寄清單（Email 接上時再一起設計）。
- 成績單「比管制圖早」：與「誤報對等」的管制圖比判通過，現場常見的 ±3σ 逐點畫法只列數字對照。
- 成績單三態（通過／未通過／證據不足）；**多個種子全部通過才算通過**；抓到率用信賴下限判。
- TEP 保時序的「正常不亂報」只能證據不足：**接受**（要變通過需另下載 Rieth 2017 的 TEP 補充資料，格式未查證）。
- 成績單先用命令列一行指令產出（不做畫面按鈕）。

---

## 16. 紅隊意見處理表

狀態：✅ 接受並已改進本檔；◐ 部分接受（理由）；✗ 不接受（理由）。

### 16.1 統計嚴謹度紅隊

| # | 意見 | 處理 | 本檔位置 |
|---|---|---|---|
| S-M1 | G1 在「慢製程＋化驗雜訊」誤設下誤報 0.36；實驗與測試只用 AR(1–3) | ✅ 實驗加誤設格並評估兩種改法（AR 階數放寬 C8P、ARMA 候選 C8A／C8G）；C8A 守住誤報但小偏移漏抓多 → 交 U1 二擇一（建議 C8A）；測試加誤設格（涵蓋或 strict xfail 已知限制）與 T1-12；Newey–West 標 NOT FOUND 未採用；成績單 G1 卡加誤設格、照實列 | §3.2(b)、§3.3、§3.8、§9.4、§15 U1 |
| S-M2 | 「平均每 2000 筆一次」不是實際校準量；告警後怎麼辦沒定義 | ✅ 設定改「每 200 筆化驗值內誤報機率 α」；`score(reset_at=)`＋人為重新累計；時間線 `alarm`＝目前狀態，另給 `n_alarm_episodes`；T1-9～T1-11 | §3.3、§3.5、§3.8 |
| S-M3 | 圖例「約 90%」誇大（實測 0.82–0.88） | ✅ 量 out-of-fold 覆蓋率存 `band_oof_coverage`，圖例照實寫或「未驗證」；CV+ 交 U7 | §4.2、§4.3、§15 U7 |
| S-M4 | 預測力閘小樣本檢定力沒量；最少 20 筆無根據 | ◐ 檢定力表寫進設計與 U5；驗收只宣稱到約 50 筆；T4-14 記錄小樣本行為。**20 筆保留**，但改稱「結構下限」（5 塊每塊至少 4 筆才算得出交叉驗證），不宣稱是依檢定力訂的；置換檢定版的閘未量誤放與誤收率，**不採用**（Rule 2；要用須先量） | §4.1、§4.3、§4.6、§15 U5 |
| S-M5 | 成績單 G1 判準與 A 的設定矛盾；資料只有獨立；管制圖比較誤報不對等 | ✅ 判準讀 `config.g1_fa_alpha`、CP 上限 ≤ 1.5α、每格 500 次；`instrument_drift.generate` 加 `phi`、`meas_noise`（預設逐位元不變）；DoD2 改與誤報對等的個別值管制圖、同種子比 | §9.4、TS-11 |
| S-M6 | 成績單沿用挑過的單一種子 | ✅ synthetic／pgn 0–19、tep／tep_tp 0–4；全部種子過才通過，列出沒過的種子；v1 單種子只放舊判定欄 | §9.3 |
| S-M7 | tep 打散版 holdout 重複抽樣（假重複） | ✅ 不放回、上限 2001 列、超過 ValueError；TS-2 斷言不重複；notes 加「時段不獨立時上限偏樂觀」 | §9.2、§9.3 |
| S-M8 | IndPenSim 正常批定義兩份設計矛盾；recall 用點估計 | ✅ DoD1 只用 21–30；31–90 另列「其他控制方式」；recall 改 CP 下限；連續卡同規則；批次 AVM 卡（P2-S4）同樣只用 21–30 | §9.3、§9.4、§9.5 |
| S-M9 | 留出 SPE 界線＝最大值，一批離群基準批讓關係檢查失效 | ✅ 選穩健界線（排除倍數 ≥ 10 的離群批）並附合成與 IndPenSim 數字（F2）；T-D10、T-D11 改 | §6.2、§6.3、§15 U9 |
| S-S1 | T1 容許值現在就依 CP 寫死、用新種子 | ✅ 容許值改 CP 規則；測試種子 80000+；F1 用 70000+ 重現 C8 數字 | §2.3、§3.8 |
| S-S2 | m=60 強相依與 m=20–59 未測：驗收「多組都通過」不成立 | ✅ m=60 強相依列 strict xfail 與成績單；m=20／30 在批次情境補量（F1 short）；畫面揭露 | §3.2、§3.8、§14 |
| S-S3 | T2-3 只 5 種子 ≥4/5 太弱 | ✅ 改 20 種子＋CP 規則，寫明預期誤判率約 0.2% | §3.8 T2-3 |
| S-S4 | 延續累計使老線越來越容易響，要和重置規則一起交裁決 | ✅ U3 合併延續與重新累計；`alarm` 改目前狀態後，舊誤報衰減後不再永久點亮 | §15 U3 |
| S-S5 | 批次正常批仍 27–33% 被標，建模時用留一量並顯示 | ✅ `golden_cv_flag_rate_`＋第 ⑦ 步顯示；T-D14 | §6.3 第 4 點 |
| S-S6 | B §1.2「見 Q6」指錯題號；Ŷ 範圍規則結構性誤標 | ✅ 更正；規則不改、畫面寫明下限（U10 末項） | §6.3 第 7 點 |
| S-S7 | 單側／雙側 CP 不一致 | ✅ 全案統一單側 95%；2/10 上限更正為 50.7% | §2.2、§6.2 |
| S-S8 | HEAD 過時、reentry 已提交 | ✅ 基準 92a666c；刪「reentry 未合併→不適用」 | 開頭、§9.3 第 5 點 |
| S-S9 | 「至少早 180 筆」是截斷值 | ✅ 改寫「管制圖到段尾仍未確認（資料到此為止）」 | §9.3 第 4 點 |
| S-S10 | 處理時間顯示中位數與件數 | ✅ | §7.2、§7.3、TK-11 |
| S-S11 | 稀疏累積比對只測 ccpp 一個種子 | ✅ T4-5、T4-7 改 10 個種子 | §4.6 |

### 16.2 現場落地紅隊

| # | 意見 | 處理 | 本檔位置 |
|---|---|---|---|
| F-M1 | 自家資料線完全沒有化驗值 | ✅ 摘要與 U8 明列；本輪建議 (a) 並強制畫面寫「不適用」（T4-12、T2-9）；(b) 為可選 | §1、§2.7、§15 U8 |
| F-M2 | CUSUM 修好後仍持續告警，沒有重設基準 | ✅ `g1_resets.py`（關案勾選＋產線頁按鈕，姓名理由稽核）、`score(reset_at=)`、三處同一清單；U3 加 (a) 建議版；T1-9、T2-8、T3-6 | §3.3、§3.4、§3.5 |
| F-M3 | G1 誤報標準兩份設計矛盾 | ✅ 合成一題 U2；成績單讀設定（採統計紅隊的 1.5 倍容許，而非「上限 ≤ α」——後者在 α 剛好達標時多半判證據不足，對照 500 次的信賴寬度後擇 1.5 倍並印在成績單；Rule 7 擇一） | §9.4、§15 U2 |
| F-M4 | g1 待辦被通知與主管數字歸錯類；品質偏高偏低跟累積比對對不上 | ✅ `KIND_ZH` 全站一張表、未知 kind 不歸製程；`quality_direction` 讀 `y_compare` 池內平均、預測收起時回 None；TN-3、TN-9、TK-14；先後關係寫進批次表 | §2.5、§8.2、§8.3、§11 |
| F-M5 | 批次測試區間沒排除其他產品的批 | ✅ 產品過濾（不評、不進 G1／G2、不進首頁）；T-I10 | §6.5 第 1 點 |
| F-M6 | 批次報告收起數字沒人負責 | ✅ 歸到 P2-B3，與 U6 同題；T-R7 | §2.6、§6.5 第 2 點 |
| F-M7 | DoD3 繞過產品的回歸段判定、依據過時 | ✅ 改走 `score_timeline` 的 `reentries`，找不到就未通過；刪不適用後備；TS-7 變異檢查 | §9.3 第 5 點 |
| F-M8 | tep 打散版重複抽樣卻算通過 | ✅ 同 S-M7 | §9.2 |
| F-M9 | IndPenSim 卡量的是另一個偵測器，與畫面數字打架 | ✅ 卡片標題改名；新增「批次 AVM 卡」P2-S4 為正式批次 | §9.4、§9.5 |
| F-S1 | 誤報與延遲換算成時間 | ✅ 建模存化驗間隔中位數，畫面換算天數 | §3.4、§3.7 |
| F-S2 | 越域參數用實際值、單位、正常範圍 | ✅ 文字改實際值與正常基準範圍；通知沿用 P1 UI-L3 的 `direction_text`（排在 UI-L3 之後） | §5.2、§8.2 第 3 點 |
| F-S3 | 批次短歷史（m=20、30）要進 T1；「每 200 筆」對批次沒意義 | ✅ 批次校準長度＝測試批數；T1-8 | §3.2(c)、§3.3、§3.8 |
| F-S4 | T1 多跑 4–5 分鐘，slow 規則要明文 | ✅ 預設縮小網格、`HEALTH_INDEX_FULL_GRID=1` 完整網格、規定哪些批必跑；不用 skip | §2.4 |
| F-S5 | IndPenSim 虛擬時間要標明；可直接輸入批號 | ✅ | §6.4 |
| F-S6 | 自家資料只涵蓋資料版本；搬家要帶走原檔 | ✅ 範圍明寫；T-O7 | §6.6 |
| F-S7 | 91–100 控制方式 NOT VERIFIED；「需確認不等於異常」；首頁附測試批數 | ✅ | §6.4、§6.7、§15 U10 |
| F-S8 | 主管數字：中位數、件數、backfill、誤報比例、各產線簡表 | ✅ backfill 從處理時間排除並另列 | §7.2、§7.3 |
| F-S9 | 通知補：回歸段、目前是否仍異常、實際值與範圍、效能未驗證 | ✅（回歸段依 P1-6 B 欄位，後落地者補 TN-10） | §8.2 |
| F-S10 | holdout 整合路徑只經實驗驗證 | ✅ 標 NOT VERIFIED | §14 |
| F-S11 | HEAD 過時、工作樹另有改動 | ✅ | 開頭 |
| F-S12 | 25 題裁決太多，要合併、排序、附預設與先後表 | ✅ 合併成 U1–U11，附建議；跨設計先後見 §11 | §11、§15 |

### 16.3 簡單性、可實作性與可交接紅隊

| # | 意見 | 處理 | 本檔位置 |
|---|---|---|---|
| P-M1 | Q-A1 全系統一套在批次短歷史下沒量過、偵測退步 | ✅ 補量（F1 short）並找出原因（校準長度不對，不是常態分數飽和）；採 (a′)：校準長度由呼叫端給，常態分數不改；T1-8；T-R4 改人工注入 | §3.2(c)、§3.3、§6.5 第 3 點 |
| P-M2 | G1 兩把尺 | ✅ 同 F-M3 | §9.4 |
| P-M3 | 通知種類 | ✅ 同 F-M4 | §2.5 |
| P-M4 | DoD3 自己重組判定、前提過期 | ✅ 同 F-M7 | §9.3 |
| P-M5 | 批次報告收數字沒人負責 | ✅ 同 F-M6 | §6.5 |
| P-M6 | 自家資料化驗值範圍沒交使用者；B 的 T-O2 鎖死相反方向 | ✅ U8；T-O2 依 U8 寫期望值 | §6.6、§15 U8 |
| P-M7 | 三份設計共用檔案，沒有合併批次與依賴 | ✅ 合併批次表（22 批＋延後）、依賴邊、P1 前置、可停點；採紅隊建議順序，調整兩處：P2-N2 移到 P2-Q4 之後（要讀 `y_compare`），P2-B3 排在 P2-G1 之後（要用 `horizon`） | §11 |
| P-S1 | A 的既有測試影響清單不完整 | ◐ 用 grep 列出 17 檔寫進 §4.6，並規定 P2-Q2／Q3 開工第一步在複本試跑列出會紅的測試；本設計者唯讀、未在複本實跑（避免在設計階段做實作者的工作） | §4.6 |
| P-S2 | T1 時間與 slow 規則 | ✅ 同 F-S4 | §2.4 |
| P-S3 | KS 層貢獻要量 | ◐ 列為 P2-G1 的附帶量測與揭露，不在設計階段量（不影響門檻決定方式） | §3.8 |
| P-S4 | B 的 469/500 只在合成資料成立，IndPenSim 上關係檢查失效要寫進白話 | ✅ 採穩健界線後 IndPenSim 上關係檢查恢復作用；U9 白話寫明 (b) 會失效 | §6.2、§15 U9 |
| P-S5 | `spc_ref_rows` 在成績單重算會分岔 | ✅ `acceptance.spc_reference_rows` 公開函式＋報告存列號 | §9.3 第 4 點 |
| P-S6 | `stats()` 與 `kpi_summary` 兩處算處理時間 | ✅ docstring 寫明畫面只讀 `kpi_summary` | §7.2 第 6 點 |
| P-S7 | B 範圍大，標驗收最小集與可停點 | ✅ | §11 |
| P-S8 | 暫定值總表 | ✅ | §13 |
| P-S9 | 通知預覽每張卡都組，要限成本 | ✅ 展開時才組，否則限前 50 張 | §8.2 第 7 點 |

### 16.4 總設計者自行加的改動（未經紅隊，需在下一輪獨立複審時重推）

- G1 依賴模型選擇 C8A（不加守門）與 C8G 的比較（F1）；ARMA 候選的實作規格。
- 批次關係檢查穩健界線的具體規則（F2）：反覆排除「最大／第二大 ≥ 10」、至少留 3 批。
- G1 測試與成績單的容許倍數 1.5·α（統計紅隊提議的例子，本檔定為正式值）。
- 成績單 DoD1 的分母合併規則（synthetic 合併、TEP 不合併）。
- 補評歷史資料不算進處理時間（現場紅隊二擇一中的「排除」）。

---

## 附錄 A：實驗腳本、輸出與重跑方式

所有腳本開頭都把 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 設到各自暫存資料夾並 assert；repo 唯讀；IndPenSim 唯讀讀 `data/indpensim/process_only.csv`。直譯器 `D:\奇美\PIMS資料分析\.venv\Scripts\python.exe`，`PYTHONDONTWRITEBYTECODE=1`、`PYTHONIOENCODING=utf-8`。暫存區根目錄＝`C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\p2design\`（放進 repo 後在 `docs/handoff/designs/p2/experiments/`）。

| 資料夾 | 腳本 → 輸出 | 內容 |
|---|---|---|
| `F\`（總設計者） | `exp_f1_g1.py 100 fa` → `exp_f1_fa.json`；`… det` → `exp_f1_det.json`；`… short` → `exp_f1_short.json`；`… fa_g`／`det_g` → `exp_f1_fa_g.json`、`exp_f1_det_g.json`（`g1_variants.py` 為 C8／C8P／C8A／C8G 原型；需 `A\g1_proto.py`） | G1 誤報、偵測、短歷史；各約 5–15 分 |
| `F\` | `exp_f2_spe_robust.py` → `exp_f2_spe_robust.json`（需 `B\pen_bridge.py`） | 批次關係檢查穩健界線；約 2 分 |
| `A\` | 見設計 A 附錄 A（`exp_p21_*`、`exp_p22*`、`exp_p23_domain.py`、`g1_proto.py`） | G1 E1–E4、品質預測 E5–E7、越域 E8 |
| `B\` | 見設計 B §2（exp1–exp12、`pen_bridge.py`） | 批次現況與方案 |
| `C\` | 見設計 C 附錄 A（exp1–exp5、exp2b） | KPI、成績單、G1／IndPenSim 現況 |
| `R_stat\`（統計紅隊） | `r1_g1_misspec.py`、`r2_g1_order.py`、`r3_skill_gate.py`、`r4_cp_insample.py` → 同名 json | 誤設與長期誤報、AR 階數、預測力閘檢定力、in-sample CP 覆蓋率 |
| `RT_field\`（現場紅隊） | `rt_g1_field.py` → `rt_g1_field.json` | 短歷史誤報、修好後持續告警 |
| `RT_simp\`（簡單性紅隊） | `rt_g1_m20.py` → `rt_g1_m20.json` | 批次 m=20／30 的漏抓 |
