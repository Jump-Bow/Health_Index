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

（輸出：`F\exp_f1_fa.json`、`F\exp_f1_fa_g.json`；C8 欄與統計紅隊 `R_stat1_g1_misspec.json` 的 0.36、設計 A 的 0.06–0.11 一致。100 種子時每格的抽樣誤差約 ±0.03。）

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
- 偏移修好後 CUSUM 仍持續告警的筆數（現場紅隊 `RT_field\rt_g1_field.json`，C8，50 種子）：+2σ 持續 40 筆後恢復 → 中位數 95.5 筆（φ=0）／43 筆（φ=0.6）；持續 100 筆後恢復 → 257.5／233.5 筆，p90 340–400 筆。化驗值每 4 小時一筆時，約是修好後還要再紅 16–43 天，會撞上 P1-M2 的「已關案紅框」。→ 定稿加「重新開始累計」（§3.3 第 5 點、§3.5）。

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

**批次呼叫端**（同一批改，U1 選 (a′) 時）：`frontend/batch_wizard.py::monitor_y_channel` 以 `horizon=len(同產品測試批)` 呼叫 `YHistoryMonitor().fit(gy, horizon=...)`；`batch_avm/residual.py::fit_residual_monitor` 加 `horizon: int | None = None` 透傳。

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

**重新開始累計的清單**（新模組 `src/health_index/deploy/g1_resets.py`）：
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
| T1-1 | 誤報（涵蓋格）：預設 {獨立、φ=0.6、AR(2)、慢製程φ=0.95＋雜訊}×m=200，種子 80000–80029；完整網格（`HEALTH_INDEX_FULL_GRID=1`）＝m=200 的 {獨立、0.3、0.6、0.9、AR(2)、AR(3)、慢製程0.95＋雜訊、慢製程0.9＋雜訊}＋m=60 的 {獨立、0.3、0.6}，種子 80000–80099。每格 `fpr_lower95(k,N) ≤ 1.5α`；全部格合併 `fpr_upper95(K,N_total) ≤ 1.5α` | 驗收原文「沒有漂移時誤報接近設定值；多組模擬資料都通過」；工廠化驗值前後相關是常態 | 現行 φ≥0.3 已 ≥0.85 → 紅；改回固定 h → 紅 |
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
