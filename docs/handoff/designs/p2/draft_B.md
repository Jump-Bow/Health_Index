# 設計 B：P2-4 批次品質分析（IndPenSim／自家資料、指名參數、降低正常批誤標、結果進首頁）

> 設計者 B，2026-10-10。唯讀設計，**沒有改 repo**（`D:\奇美\PIMS資料分析`，分支 `fix/p0-2026-10`，HEAD f0d2ddf；工作樹另有別人未提交的 reentry 改動，與本設計無關）。
> 實驗腳本與輸出全在 `scratchpad\p2design\B\`（以下簡稱 `B\`）。本文要能交給 Codex 獨立照做：每個改動都以「檔案＋函式」定位，每批有驗收測試（寫 WHY、寫「拿掉功能哪條會紅」）。
> **本設計尚未經獨立紅隊**（CLAUDE.md「審核獨立性」）：B4-1 是判斷數學的改動，主代理在交使用者裁決前應派 ≥2 視角（統計嚴謹度／產業落地）重推。

---

## 0. 給使用者的白話摘要（30 秒）

1. **盤尼西林發酵資料（IndPenSim）現在不能直接用**：畫面只能選 TEP。審查者是自己寫轉檔程式才跑起來的。→ 改成在批次分析的資料下拉選單直接出現「盤尼西林發酵批次（IndPenSim）」，並且**依批號切批**（不用再猜「每批幾分鐘」）。資料管理匯入的自家資料也能選（要有品質量測欄；有批號欄就依批號切）。
2. **正常批被大量標「需確認」**：我照審查者的做法重跑，現況正常批 10 批有 **8 批**被標（審查報告寫 G3 7/10，加上其他訊號共 8/10）。原因查清楚了，是三個計算上的毛病，**不是門檻設太嚴**：
   - 「預測不可信（超出經驗）」的距離算法在「基準批比特徵少」時會失真（同一批正常批，拿掉自己再算距離可到 909，界線才 3.15）；
   - 「參數之間關係走樣」那一欄在模型壓縮後其實**算不出來**，數值只是電腦的捨入雜訊（約 10⁻²⁹），卻照樣拿來判超限；
   - 界線是用建模那幾批自己考自己定的，批數少時太嚴。
   → 修正後（B4-1）：IndPenSim 正常批 **8/10 → 2/10**；換 30 種基準組合共 300 次測試 **62% → 27%**；TEP 示範的乾淨回歸 **10/15 → 2/15**；故障批仍抓到 **9/10**；「每支參數都在範圍內、只有參數之間關係變了」的隱性偏移仍抓到 **469/500**（現況 482/500）。
   - 再加兩個**要你決定**的選項（第 9 節 Q2、Q3）：新批的界線改用化工批次監控常用的 F 分配算法，正常批可再降到 1/10、27% → 15%，但故障批會少抓 1 批（pH 故障）；再加「整批曲線形狀比對（DTW）」可把那 1 批補回來（9/10），代價是建模多約 0.5 秒。
3. **報告看不到是哪個參數造成**：每批加「結論／主要參數／說明」三欄，保存後重開也看得到；化驗品質偏移會寫「從第幾批開始、偏高或偏低」。
4. **批次結果不在首頁**：首頁加一個「批次品質分析」區塊，列最近的報告與幾批需確認，點了直接打開報告。**建議不亮燈、不開待辦**（它是事後分析，不是即時監控；第 9 節 Q7）。

---

## 1. 現況盤點（附檔案／函式）

### 1.1 資料進不來
| 項目 | 現況 | 位置 |
|---|---|---|
| 批次精靈資料來源 | 寫死 3 個 TEP | `frontend/batch_wizard.py` `layout()` 的 `bw-dataset` options（約 410–413 行） |
| 簡易設定資料來源 | 寫死 `_SOURCES=('tep_fleet','tep','tep_tp')`，`prepare()` 遇到其他名稱直接拒絕 | `frontend/batch_onboarding.py` 第 17 行、`prepare()` |
| IndPenSim adapter | `indpensim.load()` 回傳 `BatchDataset`（每批一條軌跡，給 L5 DTW 用），不是 `ProcessDataset`；registry 沒有它 | `src/health_index/adapters/indpensim.py`、`adapters/registry.py` `_BUILDERS` |
| 切批 | 只有「固定分鐘」：以選取起點為錨、每 N 分鐘一批；遇產品／mode／campaign 變化也切 | `src/health_index/batch_avm/selection.py` `cut_batches()` |
| 自家資料的 Y | 資料管理匯入時可選「品質量測 Y 欄」，但**只保留原檔、不寫進資料版本**；`workspace_datasets.build()` 一律給 `y_value=NaN` | `deploy/data_workspace.py` `normalize_frame()`（`y_status='not_evaluated'`）、`deploy/workspace_datasets.py` `build()` |
| 自家資料的批號 | 匯入時「生產段／campaign 欄」會存成 `campaign_id` | `normalize_frame()` |

另外實測 IndPenSim 原檔表頭**錯位**（Rule 8 不臆測）：標題寫「1-Raman spec recorded」「2-PAT control(PAT_ref)」的兩欄，內容其實是批號 1–100；標題「1- No Raman spec」那欄值為 1／2（2 只出現在 61–90 批）；「Batch reference」那欄 1–90 為 0、91–100 為 1。因此**不得用這幾欄的表頭名稱取值**；批號沿用既有做法（`Time (h)` 歸零切批，`indpensim.load()` 已如此），控制方式以批號區間（adapter docstring 與 `docs/research/continuous_datasets_survey.md` 的 1–30 配方／31–60 操作員／61–90 APC／91–100 含故障）為準，並用上述數值欄交叉核對（實測一致）。Goldrick 原文對欄位的定義**本次未重查（NOT VERIFIED）**。

### 1.2 正常批被誤標（重現於 HEAD）
`B\exp1_baseline.py` 用精靈自己的純函式（`do_cut`→`convert_cells`→`fit_from_job`→`score_test_interval`），只在程序內註冊一個臨時資料集（不改 repo），設定與審查者 FX5 相同：基準＝第 1–20 批、22 個線上參數 × 平均／標準差、頭尾各修 5%。

| 測試批 | 批數 | 「需確認」 | 只因 T²/SPE | G3（預測不可信） | 其中只因 leverage |
|---|---|---|---|---|---|
| 21–30（同為配方控制的正常批） | 10 | **8** | 2 | 7 | 6 |
| 31–60（操作員控制） | 30 | 27 | 14 | 27 | 24 |
| 61–90（APC 控制） | 30 | 30 | 8 | 30 | 29 |
| 91–100（已知故障） | 10 | 9 | 9 | 9 | 4 |

與審查報告（G3 7/10、T²/SPE 2/10）一致。根因拆解（`B\exp2_variants.py`、`exp3_t2spe.py`、`exp8_spe_xspace.py`）：

1. **G3 leverage 在「基準批比特徵少」時失真**（`batch_avm/applicability.py` `fit_applicability()`／`applicability_check()`）：它在 44 個標準化特徵上用 pinv 算 hat 值，但只有 20 批，所有方向都只由 20 個點撐起，變異極小的方向被 pinv 放大。實測：把每一批基準「拿掉自己」再算，它自己的 leverage 最大到 **909**，界線只有 3.15。docstring 第 7–8 行寫「p≥n 時 lev_limit>1、leverage 幾乎不觸發」——**與實測相反**。
2. **SPE 在降維時根本算不出來**（`batch_avm/mapping.py` `fit_batch_model()`／`score_batches()`）：高維小 n 時 X* 先投影到 r=8 維（`reduce_V_`），再在這 8 維上做 MSPC；MSPC 保留 90% 變異要 k=8 個成分＝全部，殘差空間是空的。SPE 數值約 1e-29（浮點雜訊），界線 9.8e-30，照樣拿來比（21–30 批有 2 批「SPE 超限」純屬雜訊）。現有 `frontend/batch_wizard.py` `_bw_fit` 用 `spe_lim_ == 0` 判斷不可用，雜訊不是 0，漏判。未降維、參數少（k = p）時同樣發生：`n=60,p=2` 的 200 批正常資料有 4–8 批被雜訊判超限（本文 §2 指令 4）。
3. **T² 界線用建模批自己考自己**（`detectors/mspc.py` `MSPCModel.fit()` 的 99% in-sample 分位）：n=20、k=8 時界線 16.9；對新批常用的 F 分配算法約 59.8（`exp3`）。
4. **Ŷ 範圍**（golden y ±5%）：新正常批的預測落在 20 批歷史範圍外的機率理論上約 2/(n+1)≈9.5%，實測 31/300≈10%。這是規則本身的性質，不是錯誤（見 Q6）。

**重要反例（為什麼不能只把 leverage 改掉）**：pinv leverage 雖然對正常批太敏感，但它是降維後**唯一**還看得到「被投影丟掉的方向」的訊號。若只改 leverage、把壞掉的 SPE 關掉（審查分岔線 B6 的做法），合成資料上「每支參數都在範圍內、只有關係反轉」的隱性偏移只抓到 **127/500**（現況 482/500）——正好打掉 DoD #2。所以 B4-1 必須**同時**把 SPE 改在原特徵空間算（量投影丟掉的部分），才能維持 469/500（`B\exp11_covert.py`）。

### 1.3 報告看不到參數、首頁看不到批次
- 存檔報告表格只有「批次／開始時間／實際 Y／預測 Ŷ／狀態」五欄（`frontend/batch_analysis.py` `report_view()`）；`g3_ad_top` 只在 JSON 裡；G2 歸因（`attribute_batch`）只在精靈第 9 步點選時即時算，不存。
- G1／G2 卡片只有三態（`frontend/workbench.py` `channel_status()`），不說從哪批開始、偏高偏低；G2 殘差在故障段只有 1/10 批可判讀卻顯示綠色「未觸發」（審查 FX5）。
- 測試批編號從 P1 重算，第 9 步的「P3」其實是第 4 步清單的 P21（審查 T6）。
- 首頁 `frontend/demo_app.py` `_home_view()`／`_home_metrics()` 只讀 `demo.assets_overview`；批次報告只在「歷史分析」（`batch_analysis.history_layout()`）。
- A3 對帳：B6（SPE 算不出時要明講）→ 本設計 B4-1；B7（第 4 步預選混進別的產品）→ B4-2；B8（批次存檔）→ 沿用新版存檔，只把 schema 升到 2（B4-4）。

---

## 2. 問題重現與量測（腳本、數字、出處）

**執行方式**（只讀 repo；結果寫在 `B\`）：
```
cd D:\奇美\PIMS資料分析            # exp4/6/8/9/10/11 需要（TEP 用相對路徑）
set PYTHONPATH=D:\奇美\PIMS資料分析\src;D:\奇美\PIMS資料分析
.venv\Scripts\python.exe <scratchpad>\p2design\B\expN_xxx.py
```
每支腳本開頭把 `HEALTH_INDEX_DATA_DIR／MODELS_DIR` 設到 `B\data`、`B\models` 並 assert；IndPenSim 唯讀讀 `data\indpensim\process_only.csv`。`B\pen_bridge.py` 是**暫存用**的 IndPenSim→ProcessDataset 轉換（只在程序內註冊），用來模擬 B4-2 要做的 adapter；`exp2` 已斷言「依批號切出的 X*」與「精靈固定時段切出的 X*」在 1–30 批評分結果完全相同。

| 編號 | 腳本 → 輸出 | 量什麼 |
|---|---|---|
| 1 | `exp1_baseline.py` → `exp1_baseline.json` | HEAD 經精靈純函式的現況（上表） |
| 2 | `exp2_variants.py` → `exp2_variants.json` | leverage 各種算法、留一界線（含 LOO leverage 909） |
| 3 | `exp3_t2spe.py` → `exp3_t2spe.json` | T² vs SPE 拆解、k=r=8、SPE≈1e-29、F 界線 59.8 |
| 4 | `exp4_candidates.py` → `exp4_candidates.json` | 修正包 P0/P1/P2 在 IndPenSim 與 TEP 示範；故障批逐批明細 |
| 5 | `exp5_dtw_cost.py` → `exp5_dtw_cost.json` | L5 DTW 成本與偵測數 |
| 6 | `exp6_union_dtw.py` → `exp6_union_dtw.json` | P1/P2 加 DTW 的聯集 |
| 7 | `exp7_synthetic.py`、`exp11_covert.py` → 同名 json | 單元測試用合成資料（含隱性關係反轉） |
| 8 | `exp8_spe_xspace.py` → `exp8_spe_xspace.json` | SPE 改在原特徵空間算＋三種界線（in-sample／Box／留出） |
| 9 | `exp9_golden7.py` → `exp9_golden7.json` | 基準批 7 拿掉後的結果 |
| 10 | `exp10_tep_demo.py` → `exp10_tep_demo.json` | TEP 簡易示範＋留出計算成本 |
| 11 | `exp12_mutation.py` → `exp12_mutation.json` | T-D1 變異檢查：保留舊 leverage 時合成正常批 749/1000、隱性 491/500 |

### 2.1 方案比較（「需確認」批數；越低越好，故障／隱性越高越好）

方案定義：**P0**＝現況。**Q1＝建議的 B4-1**（SPE 改原特徵空間＋留出界線、leverage 改 PLS 潛在空間、T² 不變）。**Q2**＝Q1＋T² 改 F 界線（Q2 選項）。**Q2+DTW**＝再加軌跡形狀（Q3 選項）。**P1**＝只改 leverage、關掉 SPE（被否決，列出來證明為何不能這樣做）。

| 資料（出處） | P0 現況 | P1（否決） | **Q1 建議** | Q2 | Q2+DTW |
|---|---|---|---|---|---|
| IndPenSim 正常 21–30（exp4/exp8） | 8/10 | 2/10 | **2/10** | 1/10 | 1/10（exp6，P2∪DTW） |
| IndPenSim 1–30 隨機 30 組 20/10 切分（exp4/exp8/exp6） | 187/300（62%） | 80 | **80（27%）** | 45（15%） | 51（17%） |
| IndPenSim 故障 91–100 | 9/10 | 9 | **9/10** | 8/10（漏 92、98） | 9/10（DTW 補回 92） |
| IndPenSim 操作員 31–60 | 27/30 | 15 | 15 | 7 | 7 |
| IndPenSim APC 61–90 | 30/30 | 6 | 6 | 4 | 4 |
| TEP 簡易示範乾淨回歸（真值無漂移，exp4/exp10） | 10/15 | 2/15 | **2/15** | 2/15 | 未量 |
| 合成：同分布正常 1000（exp8） | 754 | 316 | **328** | 135 | 未量 |
| 合成：隱性關係反轉 500（452 批每支參數都在 ±3σ 內；exp11） | 482 | **127** | **469** | 465 | 未量 |

- IndPenSim 上 Q1 與 P1 相同，是因為基準批 7 的 pH 平均和其他 19 批差約 48 個標準差，它的留出殘差 3004 撐大了 SPE 界線（`exp8` limits.loo=3004，第二大只有 27）。**拿掉批 7 後**（`exp9`）：Q1 正常 3/10、故障 **10/10**、操作員 29/30、APC 30/30（其他控制方式被看成「超出經驗」，符合 G3 本意）；Q2 正常 1/10、故障 10/10。→ B4-1 一併加「基準批留出檢查提示」，讓使用者看到批 7 並自己決定（不自動剔除）。
- 「操作員 31–60／APC 61–90」不是同一種控制方式；被標出算不算誤報要看 Q4 怎麼定。**驗收只用同控制方式的正常批**（21–30 與 1–30 隨機切分）。
- 統計誤差：10 批的 2/10 本身不確定性很大（Clopper–Pearson 95% 上限約 56%），所以另外用 30 組隨機切分（300 次）量比例；那 300 次不是獨立樣本（同一批會在多組出現），只能當「方向一致」的佐證，不是精確誤報率。

### 2.2 DTW 線上成本（Rule 6；`exp5`，本機實測）
`detectors/batch_dtw.py` `BatchDTW`，設定 `dtw_resample_len=100`、`dtw_band=0.15`（Sakoe-Chiba 帶；文獻在 `literature_crossref.md` **NOT FOUND**）：
- 一對批次 DTW：**1.3 ms**（降採樣到 100 點、帶寬 15 點，純 Python 雙迴圈）。
- 建模：基準 n 批要算 n(n−1) 對（留一校準）。n=20 → **0.52 秒**；n=60 → 約 4.6 秒（以 1.3 ms×3540 換算，**未實測**）。
- 評一批：n 對。n=20 → **27 ms/批**；80 批約 2.2 秒。
- 線上：只在**一批做完後**算一次（IndPenSim 一批 167–290 小時），每批 30 ms 可忽略；**批次進行中（半批）不能用**——整批軌跡比對沒有定義半批版本，維持「離線／批完才算」。
- 偵測（同 22 參數、基準 1–20）：正常 21–30 **0/10**、21–90 2/70；故障 7/10（漏 96、97、98）；但在 1–30 隨機切分上誤報 32/300（11%），比 docstring 說的「k=2≈5%」高（`exp6`）。
- 若 Q3 選要加：基準批上限 60 批（超過時依時間均勻取 60 批當參考，畫面寫明），建模放進既有「轉換計算」背景工作並回報進度。

### 2.3 B4-1 新增計算的成本（`exp10`）
- 留出 SPE 界線：每折重算標準化＋SVD。n=20、p=44 全留一：**2 ms**；n=100、p=200 全留一 1.7 秒；n=300、p=400 全留一 11.8 秒。→ 規定**折數 K=min(n, 20)**（以序號取模，與 CV+ 同風格，確定性）；n=300、p=400 估約 0.8 秒（換算，**未實測**）。只在建模時算一次。
- leverage 改 PLS 空間：A≤5 維，成本可忽略。
- IndPenSim 載入（讀 21 MB 快取檔＋組資料）約 2–3 秒（`exp1` 整支 3.3 秒）。

---

## 3. 改法（依函式）

### 3.1 B4-1 偵測修正（批次路徑；**屬判斷數學，要使用者同意，見 Q1**）
不動 `detectors/`、`health.py`、`interface.py`（Rule 3）；全部在 `src/health_index/batch_avm/`，主判斷鏈完全不受影響（`tests/test_batch_avm_isolation.py` 照舊守著）。

1. `config.py` `Config`（新增欄位，frozen dataclass、additive）：
   - `batch_heldout_folds: int = 20`（留出折數上限）
   - `batch_heldout_min_golden: int = 5`（少於此批數 → SPE 不適用）
2. `batch_avm/mapping.py`
   - `BatchAvmModel` 新增：`spe_space_: str = "mspc"`（"xstar"｜"mspc"｜"none"）、`spe_lim_x_: float = inf`、`heldout_spe_: tuple = ()`、`golden_hint_: dict | None = None`。舊的已存模型沒有這些屬性 → 一律用 `getattr(m, "spe_space_", "mspc")` 讀（舊報告重開不壞）。
   - 新增 `_spe_x(model, Xk) -> np.ndarray`：降維時 `xs=(Xk−red_mean_)/red_std_`，`SPE=‖xs − xs·V·Vᵀ‖²`（V＝`reduce_V_`，p_kept×r）。
   - 新增 `_heldout_spe(Xk, r, config) -> np.ndarray`：折 f＝`i % K`，K＝`min(n, batch_heldout_folds)`；每折用其他列重算 mean/std/SVD（r_f＝min(r, n−|f|−1)），算留出列的 SPE。
   - `fit_batch_model()`：
     - 降維（`need_reduce`）且 n ≥ `batch_heldout_min_golden` → `spe_space_="xstar"`，`spe_lim_x_ = np.quantile(heldout, 1−config.mspc_alpha, method="higher")`，`heldout_spe_` 存起來；`golden_hint_`＝留出 SPE 最大那一批的序號、對第二名的倍數、殘差最大的特徵（取 `__` 前的參數名與統計量）。
     - 降維但 n < 5 → `spe_space_="none"`。
     - 未降維：`mspc.k_ >= p_kept` → `spe_space_="none"`；否則 `"mspc"`（**行為與現況相同**）。
   - 新增 `BatchAvmModel.domain(Xk) -> dict`（t2, spe, t2_over, spe_over, anomaly，皆陣列）：T² 一律走 `mspc_.t2(Z)` 與 `t2_lim_`；SPE 依 `spe_space_`：xstar→`_spe_x` 對 `spe_lim_x_`；mspc→原 `mspc_.spe(Z)` 對 `spe_lim_`；none→`spe=nan`、`spe_over=False`。
   - `score_batches()` 改用 `model.domain()`；每批加 `spe_available`；summary 加 `spe_space`、`spe_note`（白話原因）、`golden_hint`；`spe_lim` 在不適用時寫 `float("inf")`（`json_safe` 存成 None）。
3. `batch_avm/applicability.py`
   - `ApplicabilityDomain` 新增 `space_: str`（"pls_scores"｜"features"｜"none"）、`W_`（x_rotations_）、`center_`（PLS 內部中心，供貢獻分解）。
   - `fit_applicability()`：
     - `model.mapping_kind == "pls"` → `space_="pls_scores"`：T＝`ss_.pls_.transform((Xk_obs−ss_.x_mean_)/ss_.x_std_)`（只用有 y 的列，與 PLS 訓練同一批），`Ginv_=(TᵀT)⁻¹`，`rank_=A`，`lev_limit_=3(A+1)/n`。
     - GPR 且 `rank(Xs)==p_kept` 且 `n ≥ p_kept+2` → `space_="features"`（**現況做法不變**，`tests/test_applicability.py` 全部照過）。
     - 其他 → `space_="none"`（leverage 不算，只看 Ŷ 範圍；summary `leverage_informative=False`，`note`＝「基準批數不足以判斷結構外推，只檢查預測是否超出範圍」）。
     - 修正 docstring 第 7–8 行錯誤說法（改寫為實測：p≥n 時 pinv leverage 對新批會被放大，故改在模型實際使用的潛在空間算）。
   - `applicability_check()`：pls_scores 時 h＝1/n＋t·Ginv·tᵀ；貢獻 `c_j = x̃_j·(M x̃)_j`，M＝W·Ginv·Wᵀ、x̃＝xs−center_，Σc＝h−1/n（精確），取 |c| 最大的特徵→參數。none 時 `leverage=None, leverage_over=False`。舊 AD 物件沒有 `space_` → 當 "features"。
4. `batch_avm/attribution.py` `y_event_attribution()` 第 77 行與 `batch_avm/residual.py` 第 83 行的域閘：由 `model.mspc_.is_anomaly(z)` 改成 `model.domain(Xk)["anomaly"]`（否則降維模型的歸因／殘差閘仍吃到 SPE 雜訊，三處說法不一致）。`domain_exit_attribution()` 未降維時的 `spe_over` 也改讀 `model.domain()`。
5. `frontend/batch_wizard.py`：`_bw_fit` 的 `spe_lim_ == 0` 判斷改成 `summary.spe_space == "none"`；顯示 `golden_hint_`（文字見 §4）；`_bw_detail` 的「SPE / 限」在不適用時寫「不適用：<原因>」；`score_figure()` 的 `ratios()` 對 `None`／非有限界線一律回 None（新報告 JSON 會是 None，現在的 `np.isfinite(None)` 會 TypeError）。

### 3.2 B4-1b（選項，Q2）新批 T² 界線
`config.py` 新增 `batch_t2_limit: str = "insample"`（Q2 通過後預設改 `"f_new"`）、`batch_t2_f_min_dof: int = 5`。`mapping.fit_batch_model()` 在 mspc fit 後：若 `"f_new"` 且 n−k ≥ 5 → `mspc.t2_lim_ = k(n²−1)/(n(n−k))·F_{k,n−k}(1−α)`，`model.t2_limit_kind_="f_new"`；否則維持 in-sample 並記 `"insample"`。**公式出處**：`literature_crossref.md` 第 4、5 列登錄 Nomikos & MacGregor 1995 Technometrics（批次 MSPC 控制限的化工原生來源，Rule 7 優先），但「此公式出現在該文」**NOT VERIFIED**；動工前須查證原文或由使用者接受 NOT VERIFIED 標記。

### 3.3 B4-2 IndPenSim 直接可用＋依批號切批
1. `adapters/indpensim.py` 新增 `load_process(data_dir=DEFAULT_DIR) -> tuple[ProcessDataset, GroundTruth]`（**既有 `load()` 與 25 欄 `BatchDataset` 不動**，`tests/test_indpensim.py` 照舊）：
   - X＝`process_only.csv` 第 2–26 欄中，表頭不含 offline／off-line、且不是線上盤尼西林濃度 `Penicillin concentration(P:g/L)` 的 22 欄（清單見附錄 A）。排除線上 P 的理由：它就是產品本身，批末值與批末化驗值相關係數 0.99997（本次重算）。
   - 批號：`Time (h)` 歸零切批（同 `load()`）；`campaign_id`＝批號字串 "1".."100"。
   - 時間：原資料沒有日期 → 第 1 批從 `2025-01-01 00:00`（**無時區**，與 TEP 一致）開始，`timestamp = 批起點 + Time(h)`；下一批起點＝上一批最後一筆＋12 分鐘（一個取樣間隔）。
   - Y：每批最後一筆有值的 `Offline Penicillin concentration(P_offline…)`，只放在那一列（`y_value`），`y_timestamp`＝該列時間；其他列 NaN。
   - `machine_id`＝"PEN-1"；`grade_label` 依 Q4（建議：1–30「盤尼西林・配方控制」、31–60「盤尼西林・操作員控制」、61–90「盤尼西林・APC 控制」、91–100「盤尼西林・配方控制」）。不加 `mode` 欄（`tests/test_workspace_datasets.py` T-W11b 會檢查）。
   - GroundTruth：`golden_mask`＝1–20 批；`segments`＝每批一段（label＝"批 k"）；`drift_mask`＝`Fault reference` 欄 > 0 的列（實測恰為 91–100）。
   - 只取需要的欄（`usecols`），沿用 `_ensure_cache()`。
2. `adapters/registry.py`：**不放進 `_BUILDERS`**（否則 `registry.available()` 會多一個資料集，`tests/test_workspace_datasets.py::test_tw11b…` 會逐一 build 它，沒下載資料的機器會失敗；連續精靈也不該看到它）。新增 `_BATCH_BUILDERS = {"indpensim": lambda **kw: indpensim.load_process(**kw)}`，`exists()`／`build()` 先查它；新增 `batch_available() -> list[str]`。`available()` 不變。
3. `deploy/catalog.py` `_CATALOG` 加 `"indpensim"`：title「盤尼西林發酵批次（IndPenSim 模擬，示範）」、blurb（見 §4）、`default_window` 60（不用）、`y_label`「批末盤尼西林濃度（g/L）」、新鍵 `batch_rule: "batch_id"`；`describe()` 預設值補 `batch_rule: "minutes"`。
4. `batch_avm/selection.py` `cut_batches()` 新增參數（預設值＝現況行為）：
   - `batch_by: str = "minutes"`｜`"batch_id"`。batch_id：需要 `campaign_id` 欄且不是匯入時的佔位值 `not_provided`（否則 ValueError 白話）；在**整台機台**（不先套時間窗）依時間排序後，以 campaign／產品／mode 變化切批；再只保留**整批落在 [start, end) 內**的批（第一筆 ≥ start、最後一筆 < end）。`batch_minutes` 必須為 None。
   - `y_rule: str = "mean"`｜`"last"`。batch_id 模式預設 `"last"`（批內最後一筆有值的 Y，`y_available_at` 用那一筆的時間），理由見 Q5。
   - 回傳多 `batch_labels`（batch_id：批號；minutes：開始時間 `MM-DD HH:MM`）與 `batch_grades`（每批第一列的產品，沒欄位為 None）。`min_frac` 不完整批規則不變，數量照實回報。
5. `frontend/batch_wizard.py`
   - `batch_sources() -> list[dict]`：示範（tep_fleet、tep、tep_tp、indpensim）＋`workspace_datasets.options()`（標籤前加「資料管理：」）。`bw-dataset` 改由 callback（`screen=="batchwiz"` 時）填選項。
   - `do_cut(name, machine, start, end, rule)`：`rule` 可為正整數（分鐘，舊呼叫照常）或 `"batch_id"`；存進 `_CUT` 的 `batch_rule`、`batch_minutes`（batch_id 時 None）、`y_rule`、`batch_labels`、`batch_grades`。
   - 第 ④ 步加 `dcc.RadioItems(id="bw-batchrule")`（依批號／固定分鐘），預設＝`catalog.describe(name)["batch_rule"]`；自家資料：有宣告批號欄預設依批號，否則固定分鐘且依批號選項 disabled 並附原因。`_bw_cut` 讀它；`invalidate_stage` 把 `bw-batchrule` 加到切批那一層的 Inputs。
   - 第 ④ 步預選改為「**第一段同產品**的前 60% 批」（共用 `batch_onboarding` 的分段規則，抽成 `bw.first_context_batches(cut_tok)`），清單標籤＝`批 {label}（{產品}）`。
   - `convert_cells()` 的 transform 升 `"version": 2`，鍵：`params, stats, trim_pct, batch_rule, batch_minutes, y_rule, dataset, machine`。`score_test_interval(name, machine, tstart, tend, rule, model_tok, params, stats, trim_pct)` 依同樣鍵比對（第 5 個參數名改 `rule`，傳整數時行為同舊）。
   - 新增 `batch_rule_text(transform) -> str`：v1 或 minutes →「每批 N 分鐘」；batch_id →「依批號（每個批號一批）」。
   - 所有畫面上的 `P{i+1}` 改用 `batch_labels`（第 ④ 步清單、第 ⑥ 步選單、第 ⑨ 步檢視選單與圖的 x 軸刻度、`_bw_detail` 標題）。
6. `frontend/batch_onboarding.py`：`_SOURCES` 改用 `bw.batch_sources()`；`prepare(name, machine, rule)`：rule 同上；batch_id 模式分段只看產品與 mode（不看 campaign，否則每批都是一段）；其餘規則（第一段同產品作基準、後面同產品段作測試，否則整批 60/40）不變。版面加批法選擇（與精靈相同元件語意，id `bq-batchrule`）；`bq-minutes` 在依批號時隱藏。`advanced_snapshot`／`_ADVANCED_STATES` 加 `bw-batchrule`，快照鍵與 transform v2 對齊。
7. `frontend/batch_analysis.py`：`report_view()` 的「每批 N 分鐘」改用 `bw.batch_rule_text(t)`；`read_report()` 接受 schema 1 與 2（B4-4 寫 2）。

### 3.4 B4-3 自家資料（資料管理的資料版本）
1. `deploy/workspace_datasets.py` 新增 `quality_y(name) -> QualityY | None`（唯讀，與 `build()` 同一套找資料夾與摘要核對規則）：
   - 讀資料版本紀錄的 `mapping["y_column"]`；沒有 → 回 None。
   - 唯讀讀 `uploads` 表的原檔紀錄、核對 sha256（仿 `_verified_bytes`），用 `data_workspace.read_table(content, suffix, sheets=…, **rec["parse"])` 重讀原表，依 `attrs["source_rows"]` 對到 `build(name)` 每列的 `source_row`。
   - 數值化：能轉數字的保留；空白→NaN；文字→NaN 並計數、記前 5 筆（原檔列號＋文字）；-9999、-99999、99999 是否當無效依 Q6。
   - 回傳 `QualityY(values, times, column, n_values, n_text, text_examples)`，`times`＝該列的資料時間（有值才有）。結果放進程序內快取（鍵同 `_CACHE`，最多 4 份）。
   - 原檔不見或摘要不符 → `WorkspaceDataUnavailable`（白話，附資料夾）。
   - **`build()` 不改**：連續監控對自家資料仍「品質（Y）這一版不評估」。
2. `frontend/batch_wizard.py` `load_dataset(name)`：`workspace_datasets.is_own(name)` 時，`ds` 複製 frame、填 `y_value`／`y_timestamp`（來自 `quality_y`），重建 `ProcessDataset`；`quality_y` 為 None 時照常載入，但 `_bw_load` 訊息與 `fit_from_job` 錯誤都寫明「沒有品質量測欄」（§4）。`_DS` 快取改成最多 6 份、最近最少用先擠掉（Rule 6：自家資料整份 DataFrame）。
3. 時間輸入：資料時間有時差（自家資料是 UTC）時，第 ①⑧ 步輸入的起迄一律當**台灣時間**解讀再換 UTC（與 `workbench.shown_time` 顯示規則一致）；新增 `bw._data_time(text, frame_ts)`，`do_cut`、`stable_batches_in_time`、`score_test_interval` 都經它。顯示一律用 `wb.shown_time`。
4. `frontend/data_workspace.py`：「品質量測 Y 欄位（只保留原檔，不評分）」改為「品質量測欄位（連續監控不使用；批次品質分析會用）」；「生產段／campaign 欄位」的說明加一句「批次製程請選批號欄」。

### 3.5 B4-4 報告指名參數與白話結論
1. `frontend/batch_wizard.py` 新增純函式 `batch_cause(model, score_row, xstar_row) -> dict`：
   - `reasons`（依序）：`x_extrapolation`（leverage 超限）、`yhat_range`（Ŷ 超出範圍）、`x_residual`（SPE 超限，僅可用時）、`x_pattern`（T² 超限）、（Q3 通過時）`trajectory`。
   - `param` 與 `param_source`：leverage 超限 → AD 貢獻最大參數（"leverage"）；否則 Ŷ 超範圍且 `y_event_attribution(...)["reliable"]` → 敏感度最大參數（"sensitivity"）；否則未降維且 SPE／T² 超限 → `domain_exit_attribution` 的 top（"domain"）；其餘 None。
   - `direction`：該特徵標準化值的正負 →「偏高／偏低」；`stat`：`__mean`→「平均」、`__std`→「波動」、其他照統計量白話。
   - `conclusion`：有任一 reason →「需確認」；AD 沒建（golden Y 範圍退化）→「資料不足」；否則「可信」。
   - `text`：白話句（§4 範本）。
2. `score_test_interval()`：評分後逐批算 `cause`、`label`（`batch_labels`）存進 `res["batches"][i]`；`res["y_monitor"]` 不變。
3. `result_summary()`：G1 卡片有告警時加「從 批 {label} 起偏{高/低}」（`summary.onset_idx`／`direction`，onset 為 None 時用 `first_alarm_idx`）；G2（殘差）卡片在 `n_measured < 批數` 時加「只有 a／b 批可以判斷（c 批因參數超出建模範圍不判）」，`n_measured==0` 仍走「資料不足」；兩種適用域並列的矛盾（審查 T6）改成單一「結論」欄。
4. `frontend/batch_analysis.py`：`make_report()` 寫 `schema_version=2`；`report_view()` 表格欄改為「批次｜開始時間｜化驗品質｜預測品質｜結論｜主要參數｜說明」；schema 1 舊報告「主要參數／說明」顯示「（舊版報告未保存）」，結論沿用舊規則；統計量收進「工程師指標」摺疊區。

### 3.6 B4-5 批次結果進首頁
1. `frontend/batch_analysis.py` 新增 `home_summary(folder, *, limit=5) -> dict`：依檔案修改時間取最新 `limit` 份 zip，**只讀 report.json**（不 unpickle），回傳每份：id、標題、建立時間、資料來源標題（`catalog.describe`）、機台、測試批數、需確認批數（`cause.conclusion=="需確認"`；schema 1 用舊規則 `anomaly or g3_ad_alarm`）、G1 狀態；讀不了的檔放 `errors`，不影響其他份。
2. `frontend/demo_app.py`：`_home_view()` 在 `home-metrics` 下方加 `html.Div(id="home-batch")`；新 callback `_home_batch(screen, tick)`（`screen=="home"` 才算）呈現區塊（§4）；每列「開啟報告」按鈕 `{"type":"home-batch-open","id":<analysis_id>}` → 新 callback 設 `screen="analysis"` 與新 Store `batch-open-id`；`batch_onboarding.register` 的 `_batch_history` 多讀 `batch-open-id` 選中該報告（不顯示「已保存」字樣）。若畫面流程設計（`scratchpad\p1\uiflow\design_final.md` L2 網址）已落地，改經 `_sync_url` 帶 `?page=analysis`。
3. 首頁區塊**不改**全廠燈號、監控中產線數、待辦數（Q7）。

### 3.7 B4-6（選項，Q3）DTW 軌跡形狀
`frontend/batch_wizard.py`：`fit_from_job()` 若啟用，於背景工作中以基準批（已選參數、原始軌跡 `c["X"][s:e]`）`BatchDTW().fit(...)`（> 60 批時依時間均勻取 60 批），存 `_MODELS`；`score_test_interval()` 對測試批 `is_deviation()` → `cause.reasons` 加 `trajectory`。結果頁「說明」寫「整批曲線形狀和基準批不同（無法指出單一參數）」。不碰 `detectors/batch_dtw.py`。

### 3.8 B4-7 用語（依畫面流程設計 G5a 的機制）
批次三檔（`batch_wizard`、`batch_onboarding`、`batch_analysis`）字串照 G5a 的 `wb.TERMS`／`wb.BANNED_VISIBLE` 改寫，並把掃描測試的排除清單拿掉這三檔。**G5a 落地後才做**；B4-1～B4-5 新增的字串一開始就避開禁止詞（golden、Ŷ、T²、SPE、G1／G2／G3、conformal、「X 參數」「實際 Y」），統計量只出現在「工程師指標」摺疊區。

### 3.9 B4-8（選項）簡易設定 → 逐步設定帶入
`bq-advanced` 按下時把 proposal 的來源、機台、批法、基準批、確認依據帶進精靈並直接跳第 ④ 步。牽涉 `invalidate_stage` 的清除鏈（改上游值會清下游），需要一個「帶入中」旗標避免被清掉。審查 T6 的「重選 3 次」由此解；P2-4 驗收不依賴它。

---

## 4. 畫面文字草稿（白話）

**第 ① 步資料來源選單**
- 示範：TEP 多機台（連續製程，切成固定時段）／TEP 單機台／TEP 保時序
- 示範：盤尼西林發酵批次 IndPenSim（100 批，含 10 批已知故障）
- 資料管理：〈資料版本標題〉｜機台 〈名稱〉｜〈資料時間〉

**IndPenSim 載入成功**：「已載入盤尼西林發酵 100 批（每批 167–290 小時）。原資料沒有日期，系統依批號把各批接續排在 2025-01-01 起的時間軸上，只為了讓你能用時間挑批。品質＝每批最後一次化驗的盤尼西林濃度（g/L）。製程參數不含線上盤尼西林濃度：它就是產品本身，放進去等於拿答案猜答案。」
**IndPenSim 沒下載**：「找不到盤尼西林發酵資料（data/indpensim/process_only.csv）。請先依『選用資料下載』說明下載，再重新載入。」
**自家資料有品質欄**：「品質量測：欄位『〈欄名〉』，有數值 128 筆；空白或文字當作未量測 37 筆（例如原檔第 15 列『待驗』）。」
**自家資料沒有品質欄**（第 ① 步提示、第 ⑦ 步擋下）：「這份資料版本匯入時沒有指定品質量測欄，無法訓練品質模型。請到資料管理重新匯入，在『品質量測欄位』選出每批的化驗值。」
**時間輸入說明（自家資料）**：「起迄請用台灣時間輸入；畫面上的時間也都是台灣時間。」

**第 ④ 步批法**
- ◉ 依資料裡的批號（每個批號＝一批）　○ 每批固定分鐘數
- 說明：「有真實批號時用批號最準；固定分鐘只適合把連續製程切成時段。」
- 不可用時：「這份資料沒有批號（生產段）欄，只能用固定分鐘切批。要用批號，請到資料管理重新匯入並指定『生產段／批號』欄。」
- 預選說明：「已預選第一段同產品（〈產品〉）的前 60% 批當基準候選；其他產品的批不會預選。」
- 清單標籤：「批 21（盤尼西林・配方控制）」

**第 ⑦ 步建模結果**
- 「建模完成：用 20 批基準。界線是用『每次留幾批出來考』的方式定的——基準批比特徵少時，直接用建模那幾批定界線會太嚴，正常批也常被標出。」
- 關係檢查不適用時：「『參數之間關係』這項檢查不適用：基準批少於 5 批，無法留批出來校準界線。其他檢查照常。」／「…不適用：模型保留了全部成分，沒有剩下可以比的部分。」
- 基準批提示（倍數 ≥ 10 時橘色，10 為暫定值）：「基準批中最不像其他批的是 批 7：主要差在 pH 的平均（差距是第二名的 111 倍）。保留它會讓界線變寬、較不容易抓到偏移。請對照紀錄確認批 7 是否該當正常基準；要排除就回第 ⑥ 步取消勾選後重建。」

**第 ⑨ 步與報告：每批一列**
| 批次 | 開始時間 | 化驗品質 | 預測品質 | 結論 | 主要參數 | 說明 |
|---|---|---|---|---|---|---|
| 批 94 | 2025-… | 3.2 | （不可信，不顯示數字由 P2-3 決定） | 需確認 | 發熱量 | 參數超出建模經驗（發熱量的平均偏高），預測不可信 |

說明句範本：
- x_extrapolation：「參數超出建模經驗（{參數}的{平均/波動}偏{高/低}），預測不可信。」
- yhat_range：「預測品質超出建模時見過的範圍（{lo}–{hi} {單位}），主要由{參數}推動。」（G2 不可靠時省略後半句）
- x_residual：「參數之間的關係和基準批不同，主要在{參數}。」
- x_pattern（降維模型）：「參數組合和基準批不同；這個模型把特徵壓縮成 {r} 個綜合指標，無法指出單一參數。」
- trajectory：「整批曲線形狀和基準批不同（無法指出單一參數）。」
- 可信：「沒有發現異常。」（不寫「品質合格」）

卡片：「化驗品質有沒有慢慢偏：需確認——從 批 96 起偏低」；「參數與品質的關係：只有 1／10 批可以判斷（9 批因參數超出建模範圍不判），目前沒看到變化」。

**首頁區塊**
- 標題「批次品質分析」；副標「這些是保存的事後分析報告，不是即時監控；不會亮燈，也不會開待辦。」
- 每列：「〈報告名〉｜盤尼西林發酵 IndPenSim・PEN-1｜2026-10-12｜測試 10 批：2 批需確認｜化驗品質：沒看到偏移」＋按鈕「開啟報告」
- 沒有報告：整個區塊不顯示。有壞檔：「有 1 份報告讀不到（檔名…），其他照常。」

---

## 5. 資料格式變更與相容

| 項目 | 舊 | 新 | 相容 |
|---|---|---|---|
| 批次 transform（`_MODEL_META.transform`，存在報告 metadata） | version 1：`batch_minutes:int` | version 2：加 `batch_rule`、`y_rule`；batch_id 時 `batch_minutes=None` | 讀取一律經 `batch_rule_text()`；v1 視為 minutes＋mean |
| 報告 `schema_version` | 1 | 2（每批 `label`、`cause`；summary `spe_space`、`spe_note`、`golden_hint`、`applicability.leverage_space`、選項時 `t2_limit_kind`） | 新程式讀 1 與 2；**舊程式讀到 2 會停下並說「分析檔版本或編號不符」**（`read_report` 既有行為，壞檔不影響其他報告；與 P0「降版停下明講」一致） |
| 報告 JSON 中 `spe_lim` | 數字（可能 ~1e-29） | 不適用時 `null` | `score_figure` 把 null 當不可用 |
| 已存 `model.joblib` 裡的 `BatchAvmModel`／`ApplicabilityDomain` | 無新屬性 | 新屬性 | 一律 `getattr(..., 預設)`；舊模型重評照舊算法（只供重現） |
| 資料版本（資料管理） | 不存 Y | **不變**；批次工具從原檔＋`y_column`＋`source_row` 重讀 | 舊資料版本只要匯入時有選 Y 欄就能用 |
| `ProcessDataset`／`interface.py` | — | 不變（IndPenSim 只用既有保留欄） | — |
| `registry.available()` | — | 不變；新增 `batch_available()` | 連續精靈與既有測試不受影響 |
| `Config` | — | 新增 `batch_heldout_folds`、`batch_heldout_min_golden`（選項：`batch_t2_limit`、`batch_t2_f_min_dof`） | frozen dataclass additive |

---

## 6. 測試清單（Rule 9：每條寫 WHY；先紅後綠；「拿掉功能會紅」＝變異測試）

測試資料：合成夾具 `_hetero(n, seed, p=44)`＝4 個潛因子、每特徵雜訊標準差 `np.geomspace(0.003, 1, p)`、y 為潛因子線性組合＋0.2 雜訊（`B\exp8_spe_xspace.py` 的 `gen`，抄進測試）。隱性變化＝把前 4 欄對基準平均鏡射（`x' = 2μ − x`，每支參數分布不變、關係反轉；500 批中 452 批每支參數都在 ±3σ 內）。IndPenSim 測試沿用 `tests/test_indpensim.py` 慣例：資料沒下載整檔 skip，並在 skip 訊息寫明。

### B4-1（新檔 `tests/test_batch_domain_fix.py`；並更新 `tests/test_applicability.py` docstring）
| ID | 測什麼 | WHY | HEAD | 拿掉哪個功能會紅 |
|---|---|---|---|---|
| T-D1 | 合成 5 seeds：同分布正常 1000 批「需確認」（anomaly 或 g3）≤ 40%，**且**隱性鏡射 500 批 ≥ 85% | 正常不亂報＋DoD #2（每支參數在範圍內、關係走樣要抓到）必須同時成立；只顧一邊的改法都是錯的 | 紅（75.4%） | SPE 改回 Z 空間或關掉 → 隱性 25%（P1）紅；leverage 改回 pinv（SPE 已修）→ 正常 74.9% 紅（`B\exp12_mutation.py`） |
| T-D2 | 未降維、k=p（n=60、p=2）：200 批正常資料沒有任何 `spe_over`，`summary.spe_space=="none"`，`spe_note` 非空 | 殘差空間是空的時候 SPE 只是浮點雜訊，不能拿來判「關係走樣」 | 紅（4–8 批） | 移除 k≥p 判斷 → 紅 |
| T-D3 | 降維模型（n=20、p=44）：`spe_space=="xstar"`、SPE 值 > 1e-6、界線＝留出 SPE 的 99% 分位（method="higher"），且界線 ≥ 建模批 in-sample SPE 最大值 | 降維後的關係檢查要量「投影丟掉的部分」；界線要用沒見過的批定，否則正常批大量被標（in-sample 界線實測 IndPenSim 7/10） | 紅 | 界線改回 in-sample → 再加一條：同分布正常批 SPE 單獨超限 ≤ 10%（實測留出 4.6%、in-sample 74.6%）紅 |
| T-D4 | 基準批 n=4、p=44：SPE 不適用、不拋例外、`score_figure` 第二條線全 None 且有說明 | 批數太少無法留出校準時要明講，不能補零當健康（A3 B6） | 紅 | 移除 n<5 判斷 → 拋例外或給出假界線 → 紅 |
| T-D5 | PLS 模型：`applicability.leverage_space=="pls_scores"`、`lev_limit==3(A+1)/n`；合成 hetero 留一 20 批基準，各批被自己以外 19 批的模型判 leverage 超限 ≤ 2 批 | 正常基準批換個角度看也是正常批；留一就被判「超出經驗」表示距離算法失真（IndPenSim 實測 909 對 3.15） | 紅（9–15/20） | 改回 pinv 特徵空間 → 紅 |
| T-D6 | PLS 模型的 leverage 貢獻總和＝h−1/n（相對誤差 < 1e-8）；把一個 PLS 權重最大的特徵往外推，`top_param` 指到它 | 「主要參數」是給人去查的，分解要精確、不能指錯 | 紅（新功能） | 換成任意排序 → 紅 |
| T-D7 | GPR 滿秩（現有 `_model()`，n=60、p=5）：`test_applicability.py` 全部照過 | 小維度路徑的算法不該被這次修改波及（Rule 3） | 綠 | — |
| T-D8 | GPR 不滿秩（n=8、p=12、強制 GPR）：`leverage is None`、`leverage_informative False`、G3 只看 Ŷ 範圍，note 非空 | 算不出來時要明講，不能用失真的值 | 紅 | — |
| T-D9 | 降維模型：`score_batches` 的 `anomaly` 與 `y_event_attribution(...)["reliable"]` 對每批互為反面；`residual.score_residuals` 的 `n_off_domain`＝anomaly 批數 | 同一批在三處的「是否離域」必須一致；不一致會出現「結果說正常、歸因說不可信」 | 紅 | attribution 改回 `mspc_.is_anomaly` → 紅 |
| T-D10 | `golden_hint_`：合成資料把基準第 3 批某特徵加 40σ → hint 指到第 3 批與該參數，倍數 ≥ 10 | 讓使用者看到「撐大界線的基準批」（IndPenSim 批 7），系統不自動剔除 | 紅 | — |
| T-D11 | IndPenSim（skip if 未下載）：基準 1–20、測 21–30「需確認」≤ 3/10；91–100 ≥ 8/10；1–30 隨機 30 組（seed 20261010）總計 ≤ 35% | P2-4 驗收「正常批誤標明顯下降」且故障照抓（HEAD 8/10、62%；Q1 2/10、27%、9/10） | 紅 | 任何一項回退 → 紅 |
| T-D12 | TEP 簡易示範 `batch_onboarding.run_demo()`：測試 15 批「需確認」≤ 4 | 示範段真值無漂移（adapter `drift_mask=0`），示範本身不該讓人以為一半在出事（HEAD 10/15、Q1 2/15） | 紅 | — |
| T-D13 | 隔離：`tests/test_batch_avm_isolation.py` 照過；`detectors/`、`health.py` 無 diff（用 `git diff --stat` 在 CI 腳本檢查不實際，改為 import graph 測試既有即可） | 主判斷鏈不得受影響（Rule 3） | 綠 | — |

既有測試需同步（不改意圖）：`tests/test_batch_review_ui.py::test_small_baseline_can_build_score_and_render_without_zero_limit_failure` 的 `spe_lim == 0` 分支改為 `spe_space == "none"` 分支；`tests/test_batch_mapping.py::test_highdim_projection_engages_on_wide_small_n` 的 `np.isfinite(s["spe_lim"])` 改為「`spe_space` 為 xstar 時有限、為 none 時 inf」。

### B4-1b（選項 Q2）
| T-F1 | `batch_t2_limit="f_new"` 且 n−k ≥ 5：`t2_lim_` 等於公式值、`t2_limit_kind=="f_new"`；n−k < 5 維持 in-sample | 批數太少時 F 分配自由度不足，界線會大到失去作用 | 紅 | 拿掉 n−k 守門 → n−k=1 時 F 分位數上千、界線可達 10⁴ 以上，斷言 kind 與界線上限紅 |
| T-F2 | 合成 hetero 正常 ≤ 20%（實測 13.5%）且隱性鏡射 ≥ 85%（實測 93%） | 同 T-D1 | 紅 | 改回 in-sample → 正常 32.8% 紅 |

### B4-2（新檔 `tests/test_batch_indpensim_source.py`，資料未下載整檔 skip；`tests/test_batch_selection.py` 加合成案例，不需資料）
| ID | 測什麼 | WHY | 拿掉會紅 |
|---|---|---|---|
| T-I1 | `registry.build("indpensim")`：100 個批號；x_columns 恰 22 欄、**不含** `Penicillin concentration(P:g/L)` 與任何 offline／off-line 欄；每批恰 1 筆有限 Y 且等於該批最後一筆化驗值；時間嚴格遞增、批與批不重疊；`drift_mask` 恰為 91–100 批 | 用答案猜答案（相關 0.99997）會讓模型看起來超準；Y 的意義要固定為批末化驗 | 加回線上 P 或改成整批平均 → 紅 |
| T-I2 | `"indpensim" not in registry.available()` 且 `"indpensim" in registry.batch_available()` | 連續精靈不該出現批次資料；`test_tw11b` 不能因沒下載而失敗 | 放進 `_BUILDERS` → 紅 |
| T-I3 | 合成：`cut_batches(batch_by="batch_id")` 依 campaign 切；時間窗切到第 3 批中間 → 第 3 批不納入；`y_rule="last"` 取最後一筆 | 半批不能當一批；批末化驗不能被平均稀釋 | 移除整批過濾 → 紅 |
| T-I4 | 合成：`campaign_id` 全為 `not_provided` 時 `batch_by="batch_id"` 拋 ValueError，訊息含「批號」 | 沒有批號就不能假裝依批號切 | — |
| T-I5 | 精靈 e2e：`do_cut("indpensim","PEN-1",…, "batch_id")`→轉換→基準 1–20→測 21–30 成功；`score_test_interval` 的 transform 比對對批法不一致時拋錯 | 「不用自寫轉檔就能跑完」是驗收字面；換批法評分等於餵錯特徵 | — |
| T-I6 | 第 ④ 步預選：TEP fleet（A→B→A）預選全為第一段產品；IndPenSim（Q4=A）預選只含配方控制批 | 基準混進別的產品會讓真偏移漏抓（A3 B7） | 改回前 60% 全部 → 紅 |
| T-I7 | 簡易設定 `prepare("indpensim","PEN-1","batch_id")`：基準＝第一段同產品的批，測試在其後 | 簡易設定與精靈同一套規則 | — |
| T-I8 | 測試批標籤：IndPenSim 第 ⑨ 步第一批標籤為 "21"（不是 "P1"）；TEP 為開始時間 | 編號前後一致，才不會對錯批（審查 T6） | 改回 P{i+1} → 紅 |
| T-I9 | v1 transform 的舊報告 `report_view` 仍顯示「每批 N 分鐘」 | 舊報告要能看 | — |

### B4-3（`tests/test_batch_own_data.py`，tmp 資料夾＋`DataWorkspace` 建資料版本；設 HEALTH_INDEX_* 到 tmp）
| T-O1 | 有 Y 欄的資料版本：`quality_y` 依 `source_row` 對齊；文字格→NaN 且計數、列號正確 | 品質值必須對到正確那一列；文字不能被當 0 | 
| T-O2 | `workspace_datasets.build(name)` 的 `y_value` 仍全為 NaN | 連續監控不能因此默默開始評品質（現行「這一版不評估」） | 讓 build 也填 Y → 紅 |
| T-O3 | 沒有 Y 欄：精靈第 ⑦ 步拋錯，訊息含「品質量測欄」與「資料管理」 | 不能建出沒有品質的品質模型，也要告訴人怎麼補 | — |
| T-O4 | 原檔被刪：`quality_y` 拋 `WorkspaceDataUnavailable`，訊息含資料夾路徑 | 找不到就明講，不顯示空結果（P0-3 精神） | — |
| T-O5 | 自家資料（UTC）在精靈輸入「2026-09-01 08:00」→ 以台灣時間解讀，切到 UTC 00:00 起的批 | 與畫面顯示一致，不差 8 小時 | — |
| T-O6 | e2e：有批號欄的自家 CSV（6 批基準＋4 批測試）可依批號跑完、保存、重開 | D4 精神：自家資料能用 | — |

### B4-4（`tests/test_batch_report_cause.py`）
| T-R1 | leverage 超限的批：`cause.param` 有值、`param_source=="leverage"`；保存後清空 `bw._MODELS/_SCORES` 再 `read_report`→`report_view` 的文字含該參數 | 報告要在沒有記憶體狀態時也看得到原因（審查 T6 死路） | 不存 cause → 紅 |
| T-R2 | 只有 Ŷ 超範圍且 G2 可靠：`param_source=="sensitivity"`；G2 不可靠：不寫「主要由…推動」 | 不可靠的歸因不能寫成結論（指錯比不指更糟） | — |
| T-R3 | 降維且只有 T² 超限：`param is None`，說明句含「無法指出單一參數」 | 誠實：降維空間不硬指名 | — |
| T-R4 | G1 告警：卡片含「從 批 X 起偏低」；G2 `n_measured=1`、10 批：卡片含「只有 1／10 批可以判斷」 | 綠色「未觸發」不能掩蓋 9 批不能判斷（審查 FX5） | 移除覆蓋率句 → 紅 |
| T-R5 | schema 1 舊報告可開，「主要參數」欄寫「（舊版報告未保存）」 | 舊資料可讀 | — |
| T-R6 | 報告 JSON `spe_lim` 為 null 時 `report_view` 不拋例外 | 新報告格式回放 | 移除 None 處理 → TypeError 紅 |

### B4-5（`tests/test_home_batch.py`）
| T-H1 | `home_summary`：3 份報告（含 1 份壞檔）→ 回 2 份＋1 個 error；monkeypatch `joblib.load` 拋例外仍成功 | 首頁只讀 JSON（不解封模型檔，安全且快）；一份壞不影響其他 | 改成 load_analysis → 紅 |
| T-H2 | 需確認批數＝`cause.conclusion=="需確認"` 的批數（schema 2）；舊規則（schema 1） | 首頁數字與報告一致 | — |
| T-H3 | 有批次報告時 `demo.assets_overview` 的 plant_status、n_alarm、待辦數不變 | 事後分析不得被當成即時告警（Q7） | — |
| T-H4 | 「開啟報告」callback：screen→analysis、`batch-history` 選中該 id、訊息不含「已保存」 | 一鍵直達，不重選（T6） | — |

### B4-6（選項 Q3）
| T-T1 | IndPenSim（skip if 未下載）：基準 1–20，`trajectory` 標出 92 號；21–30 不因 DTW 增加需確認 | 補上 pH 故障（Q2 方案漏掉的那批） | — |
| T-T2 | 基準 70 批時參考批被取到 60 批，畫面字串寫明 | Rule 6：建模時間上限 | 移除上限 → 斷言參考批數紅 |

全部批次：`pytest tests/`（帶路徑）全綠；mypy 以 `scratchpad\p4\cmp2.py` 比對**淨新增 0**。

---

## 7. 風險

1. **留出界線被一批異常基準撐大**（IndPenSim 批 7：3004 對第二名 27）：關係檢查等於失效，但不會誤報。緩解：基準批提示（§3.1、T-D10）讓人看到並自行排除；不自動剔除（Rule 12）。
2. **合成資料上 Q1 的正常誤標仍有 33%**（主要是 T² 自考自），IndPenSim 隨機切分 27%：比現況好很多，但不是「接近名目 1%」。要再降需 Q2（F 界線，公式待查證）。畫面不得宣稱誤報率。
3. **leverage 改在 PLS 空間後，PLS 沒用到的方向不再算「預測不可信」**：這些方向改由關係檢查（SPE）與 T² 負責，T-D1 鎖住「整體仍抓得到」。若 Q1 不同意而只改 leverage（P1），隱性偏移掉到 25%——不能這樣做。
4. **IndPenSim 欄位語意**：表頭錯位已實測；控制方式對應依 repo 文件與數值核對，Goldrick 原文 NOT VERIFIED。
5. **自家資料 Y 從原檔重讀**：XLSX 10 萬列讀取約 15–20 秒（審查 §3.2），只在第一次載入時發生並快取；同機台多版本會吃記憶體（`_DS` 改 LRU 6 份）。
6. **與畫面流程設計（P1-5／G5a）衝突**：首頁版面與網址可能被 L1／L2 改動；B4-5 實作前先看那邊是否已落地，按鈕導覽走 `_sync_url`。B4-7 必須等 G5a。
7. **舊程式讀新報告會停**（schema 2）：可接受（P0 降版規則）。
8. **mypy**：`batch_avm/mapping.py` 已有 16 個既有錯誤，改動時易被誤算成新增；以 `cmp2.py` 檔案＋訊息比對。
9. 時間成本：留出界線 n=300、p=400 約 0.8 秒（換算未實測）；DTW 60 批參考約 4.6 秒（換算未實測）。實作時要在 T-D3／T-T2 附近量一次並寫進 devlog。

---

## 8. 不做的事

- 不改 `detectors/`、`health.py`、`interface.py`、`indpensim.load()`（L5 BatchDataset 與 25 欄測試不動）。
- 不讓批次結果開待辦、不亮首頁燈（除非 Q7 選 b）。
- 不做半批（批次進行中）的預測或 DTW；`batch_avm/lifecycle.py` 的部分批相位不在範圍。
- 不做「已存批次模型拿來評新資料」（A3 B8 留下的事）。
- 不改 G1 本身的誤報（P2-1）、不改「預測不可信時藏數字」（P2-3；本設計表格欄位預留，顯示與否照 P2-3）。
- 不做降維模型的 T² 參數分解（數學上可由投影推回，但與既有「降維不歸因」裁決衝突；若要做另提）。
- 不處理 Raman 光譜欄。
- **另案觀察（未查證）**：主判斷鏈的 `MSPCModel` 在 k=p 時同樣會拿浮點雜訊判 SPE；主鏈 TEP p=22、保留 90% 變異通常 k<p，是否實際發生 **NOT VERIFIED**，建議另開一個小調查，不併入本案。

---

## 9. 建議實作批次（每批可獨立綠燈 commit）

| 批 | 內容 | 依賴 | 驗收測試 |
|---|---|---|---|
| **B4-1** 偵測修正 | §3.1 | Q1 同意 | T-D1～T-D13＋既有同步 |
| B4-1b（選項） | §3.2 F 界線 | Q2＝做；文獻查證 | T-F1、T-F2 |
| **B4-2** IndPenSim＋依批號切批 | §3.3 | Q4、Q5 | T-I1～T-I9 |
| **B4-4** 報告指名參數 | §3.5 | B4-1（cause 用新 domain）、B4-2（標籤） | T-R1～T-R6 |
| **B4-3** 自家資料 | §3.4 | B4-2、Q6 | T-O1～T-O6 |
| **B4-5** 首頁 | §3.6 | B4-4、Q7；看 P1-5 是否落地 | T-H1～T-H4 |
| B4-6（選項） | §3.7 DTW | Q3＝做 | T-T1、T-T2 |
| B4-7 | §3.8 用語 | G5a 落地 | G5a 的掃描與變異測試 |
| B4-8（選項） | §3.9 | B4-2 | 帶入後不被清除、可直接評分 |

每批：先補測試→確認在 HEAD 紅→實作→`pytest tests/` 全綠→mypy 淨新增 0→commit 帶 `[verified]`；B4-1 commit 前依 CLAUDE.md 派 ≥2 視角獨立紅隊。P2-4 的報告驗收（「IndPenSim 不用自寫轉檔就能跑完，正常批誤標明顯下降」）在 **B4-1＋B4-2＋B4-4** 完成時成立；B4-3、B4-5 補齊「自家資料」與「進首頁」。

---

## 10. 需要使用者決定的事（白話）

**Q1　批次分析的三個計算修正要不要做？（B4-1，屬判斷方法）**
這三個是「算錯」不是「設太嚴」：預測不可信的距離算法在批數少時失真；關係檢查在模型壓縮後算不出來卻照樣拿雜訊判；界線用建模批自己考自己。修正只動批次分析，不動連續監控。
- (a) 做（建議）：正常批 8/10 → 2/10、示範 10/15 → 2/15，故障仍 9/10，隱性偏移 469/500。
- (b) 不做：維持現況。
- (c) 只改「預測不可信」那一項：**不建議**，隱性偏移會從 482/500 掉到 127/500。

**Q2　新批的界線要不要改成化工批次監控常用的 F 分配算法？（B4-1b）**
- (a) 做：正常批再降到 1/10、隨機切分 27% → 15%；但 pH 故障那 1 批會漏（8/10），除非 Q3 也做。公式出處要先查證（目前標「未查證」）。
- (b) 不做。
- (c) 先查證文獻，查到再做（建議）。

**Q3　要不要加「整批曲線形狀比對」？（B4-6，DTW）**
- (a) 加進「需確認」（建議，與 Q2 一起）：把 Q2 漏的那批補回（9/10），正常批不增加（21–30 仍 1/10），隨機切分 15% → 17%；建模多約 0.5 秒（20 批），每批評分多 0.03 秒。
- (b) 只顯示、不算進「需確認」。
- (c) 不加。

**Q4　IndPenSim 的三種控制方式（配方、操作員、APC）要不要當成三種「產品」？**
- (a) 當成三種（建議）：基準不會混進不同控制方式；簡易設定會自動用 1–30 批當基準、91–100（同為配方控制、含故障）當測試，正好是「回頭跑 A」的情境。操作員／APC 的批被標「超出經驗」是預期的。
- (b) 全部算同一種：系統會把 1–60 批混成基準，正常與故障更難分。

**Q5　依批號切批時，每批的品質值用哪一筆？**
- (a) 批內最後一筆化驗（建議；設計文件 §7 寫「沒有確定義不能用平均代替放行品質」）。
- (b) 批內平均（現行固定分鐘的做法）。
- (c) 每次讓人選。

**Q6　自家資料的品質欄，遇到 -9999、-99999、99999 怎麼辦？**
目前匯入只對製程參數宣告無效值，品質欄沒有宣告的地方。
- (a) 這三個值一律當「未量測」並列出筆數（建議，和參數預設值一致）。
- (b) 照原值使用。
- (c) 在資料管理加品質欄的無效值宣告（工作量較大）。

**Q7　批次結果進首頁用什麼形式？**
- (a) 首頁加「批次品質分析」區塊，只列報告摘要與「開啟報告」，不亮燈、不開待辦（建議：它是事後分析）。
- (b) 需確認的批開成待辦（要另設去重與結案規則）。
- (c) 不上首頁。

**Q8　「簡易設定 → 逐步設定」要不要帶入已填的設定？（B4-8）**
- (a) 這一輪做（小批，解審查 T6 的重選 3 次）。
- (b) 之後再做（建議：P2-4 驗收不靠它，先把判斷修正與資料來源做好）。

---

## 附錄 A　IndPenSim 22 個製程參數（X）
Aeration rate、Agitator RPM、Sugar feed rate、Acid flow rate、Base flow rate、Heating/cooling water flow rate、Heating water flow rate、Water for injection/dilution、Air head pressure、Dumped broth flow、Substrate concentration、Dissolved oxygen concentration、Vessel Volume、Vessel Weight、pH、Temperature、Generated heat、carbon dioxide percent in off-gas、PAA flow、Oil flow、Oxygen Uptake Rate、Oxygen in percent in off-gas（原表頭全名見 `B\pen_bridge.py` `x_columns()` 的輸出）。排除：Time、線上 Penicillin concentration（產品本身）、PAA／NH3／P／X／Viscosity 的 offline 化驗欄、CER 與 Ammonia shots（表頭第 27 欄之後，與審查 FX5_verify 相同的 22 欄選法；FX5 的 24 欄版多含 CER、Ammonia shots，結論相同）、旗標與參考欄。Substrate concentration 在真實工廠多為化驗值，模擬資料中是逐點值；保留與否 **NOT VERIFIED**（Goldrick 原文未重查），列為實作時可檢討的假設（Rule 1）。

## 附錄 B　文獻狀態（以 `docs/literature_crossref.md` 為準）
- Nomikos & MacGregor 1994 AIChE J、1995 Technometrics（批次 MPCA 與 T²／SPE 控制限）：crossref 第 4、5 列，已登錄。F 分配新批界線公式是否出自該文：**NOT VERIFIED**。
- Goldrick et al. 2015 J. Biotechnol.、2019 Comput. Chem. Eng.（IndPenSim）：crossref 第 70–71 行，已登錄。欄位語意細節：NOT VERIFIED。
- QSAR leverage 界線 3(p+1)/n、PLS 潛在空間 leverage、留出（交叉）殘差界線、Sakoe-Chiba 帶、Iglewicz–Hoaglin 修正 z：crossref **NOT FOUND**。本設計對留出界線的依據是專案既有慣例（`BatchDTW` 留一門檻、CV+ 用 out-of-fold 殘差）與本文實測，不宣稱文獻支持。
