# 功能設計 — Health_Index MVP

> 版本 **v0.3**（對齊 2026-07 產品重定向）· 日期 2026-07-03
> 上游：`docs/design/requirements_spec.md` v0.2；修正依據：`docs/audits/redteam_reconciliation.md`

---

## 1. 系統架構
```mermaid
flowchart LR
    subgraph FE["前端 Plotly Dash :8051（frontend/demo_app.py）"]
        UI[產線總覽 / 產線明細 / 異常證據 / 建模與資料管理]
    end
    subgraph BE["示範 API FastAPI :8000（保留，只是示範用）"]
        API[REST API]
    end
    subgraph CORE["health_index 套件（確定性偵測器）"]
        PIPE[pipeline] --> DET[L1–L4 + 融合]
        ADP[adapters]
    end
    DATA[(synthetic / TEP MMFDD .mat ×12 / CCPP / Steel / UCI Gas Drift / IndPenSim)]
    UI -->|直接呼叫模組| PIPE --> DET
    API -.->|內建示範資料當場重算| PIPE
    PIPE --> ADP --> DATA
    DET --> UI
```
> **2026-10（P1-6 批次 D，使用者裁決 D7、Q-R4、Q-R6）**：舊的 :8050 工程師畫面 `frontend/app.py`（經 HTTP 取 `/analyze` 結果視覺化）已移除；
> 日常畫面是 `frontend/demo_app.py`（:8051），直接呼叫模組。`api/`（:8000）保留，但只是示範用：讀不到產線、模型、工作區；
> 它的 `is_reentry`／`reentry_campaigns` 是舊的「只看產品代號」規則，與產線頁「換線回來的那一段」判定不同。

> **產品核心（north star，2026-07-02 鎖定）**：多產線健康總覽 → 點產線下鑽（線上即時記錄／告警歷史／模型建立資訊）→ 告警展開歸因到 offending X 參數或 Y 量測。現行 demo 5 步精靈（`deploy/demo.py`）將被 9 步 batch-AVM 精靈取代（權威：`docs/design/batch_avm_design.md` ＋ golden-wizard 設計）。

偵測核心是純函式庫，可不經 HTTP 被 pytest / cross-validation 呼叫。

## 2. 套件結構
```
src/health_index/
├── interface.py        # 統一契約（雙軌：穩態 pseudo-run + 逐時刻 lagged）— 骨架穩定
├── config.py           # 單一 config：所有超參(lag/penalty/bandwidth/ε/α/B/seed) + TEP 掃描預設
├── adapters/           # base / registry / synthetic / tep / ccpp / steel / uci_gas_drift / indpensim / dataframe（無 pronto；pyTEP 棄用見 synthetic.py:3）
├── preprocess/         # ruptures 切段 + 穩態 gate / transition·maintenance / X→Y 對齊
│   └── {features.py, batch_features.py}  # batch_features＝INC-1 疊圖+[param×stat] X*、隔離於主 HealthIndex
├── detectors/
│   ├── dqi_x.py        # L1 sanity + FastMCD + DQI_x
│   ├── mspc.py         # L2 PCA→GSI/T²/SPE + RBC + block-bootstrap 控制限
│   ├── soft_sensor.py  # L3 GPR + 可信度(GSI/SFA/ICAD/split-CP)
│   ├── drift.py        # L4 KS→MMD 分層 + 1D-Wasserstein + PSI + block-permutation
│   ├── conformal_cv.py # CV+/jackknife+ 小 n 可信度（TDD-0）
│   ├── highdim.py      # PCA-score 預投影
│   └── batch_dtw.py    # L5
├── health.py           # 融合(對null標準化→加權)+ 單一決策點 + FWER + re-entry 觸發
├── y_health.py         # Y 側健康融合
│                       #（降級階梯分散實作於 health.py / soft_sensor.py / drift 各層與 api/server.py，無獨立 fallback 模組）
├── deploy/             # 含 demo.py 5 步精靈（將被 9 步精靈取代）
├── validation/crossval.py
└── api/{server.py,schemas.py}   # 示範 API（:8000，保留、只是示範用；讀不到產線、模型、工作區）
frontend/                 # demo_app.py（:8051 主畫面）等；舊 app.py（:8050）已於 2026-10 隨 D7 移除
tests/                  # 編碼 WHY；RNG 測試鎖 seed + 容忍帶
```

## 3. 統一資料契約（雙軌 + 凍結基準）— 維持骨架
原始欄（adapter 提供）：`timestamp` / `x_<sensor>` / `grade_label` / `y_value`(多 NaN) / `y_timestamp`。
衍生欄（pipeline 算）：`campaign_id` / `mode`{steady,transition,maintenance} / `run_id` / `is_golden_a` / `y_delay`。
設定（不入列，TEP 掃描定值）：`x_lag_order` / `ssd_penalty` / `mmd_bandwidth` / `sinkhorn_eps` / `cp_alpha` / `perm_B` / `random_state`。

> **已裁決契約擴充**：`machine_id` 將以 RESERVED 欄加入 `interface.py`（Option A，使用者確認）——僅 provenance/選取、非偵測器輸入、additive 向後相容（`docs/design/batch_avm_design.md` §2）；截至目前尚未實作（TDD-7~10 待建）。

## 4. 處理管線
```mermaid
flowchart TD
    A[adapter: 連續流+稀疏Y] --> B[ruptures 切段 → run_id]
    B --> C[穩態 gate + transition/maintenance 排除 → mode]
    C --> D[X→Y 延遲對齊]
    D --> E{is_golden_a?}
    E -->|是| F["在 golden-A 上 fit 並【凍結】PCA/SFA/GPR/null 分佈"]
    E -->|否| G[L1 FastMCD閘 → L2 GSI/T²/SPE/RBC → L3 Ŷ+可信度 → L4 漂移]
    F --> G
    G --> H["融合：各分量→對 golden-A null 尾機率→加權→單一決策點(FWER)"]
    H --> I[(HI 時間軸/旗標/RBC/降級狀態)]
```
> **凍結原則（紅隊 N3）**：所有模型在 golden-A fit 後凍結；permutation 只重排樣本標籤、**不重估模型**，否則 null 偏樂觀。

## 5. REST API
| 方法 | 路徑 | 功能 | 實作狀態 |
|---|---|---|---|
| GET | /health | 健康檢查（煙霧端點）| ✅ M7 |
| GET | /datasets | 列資料集 | ✅ M7 |
| POST | /baseline | 以 golden-A 建並**凍結**基準（回 pca_k, null 分佈摘要, calib 規模）| ⏳ M-later |
| POST | /analyze | 跑判斷鏈 → AnalysisResult（per-campaign 彙總）| ✅ M7 |
| POST | /timeline | 逐樣本 T²/SPE/GSI + 控制限 + campaign 邊界 | ✅ B1 |
| POST | /contribution | per-campaign RBC 肇因 [{variable,rbc,spc_exceedance}] | ✅ B1 |
| POST | /crossval | 跨資料集驗證（含真實集不退化檢核）| ⏳ B2 |
| POST | /softsensor | L3 軟測量：GPR 以 golden (X→Y) 訓練，逐樣本 Ŷ + 可信帶 + 實際 Y | ✅ 已在庫 |
| POST | /fwer | AC-6 單一決策點：per-campaign `fwer_alarm`（Holm 校正 L1/L2/L4）| ✅ 已在庫 |
| POST | /yhealth | Y 分布健康（Y-MSPC：T²/SPE on 多維品質 Y）| ✅ 已在庫 |
| POST | /yhealth_index | 統一 Y 健康指標：映射健康 ⊕ 分布健康 → 單一 0–1 | ✅ 已在庫 |
| POST | /series | 逐樣本原始參數時序 + golden-A 單變數 3σ 管制線（SPC 視圖）| ✅ 已在庫 |

> **命名偏離（B1，Rule 12）**：原訂 `GET /analyze/{job}/health`、`/analyze/{job}/contribution` 為有狀態（job store）。MVP 採**無狀態**（請求帶 seed/drift 重算、無 job 持久層），故實作為無路徑段的 `POST /timeline`、`POST /contribution`；待引入 job store 時再回 RESTful 子資源路徑。L3 端點已建：`POST /softsensor`（`api/server.py:183`），Ŷ vs Y 軟測量時間軸由其提供。

## 6. L4 漂移偵測（重新設計，紅隊重點）
```
1. 空間：PCA 分數空間（捕捉關係型漂移）
2. first-pass：KS-on-score（解析 p-value、零 permutation/調參）— 廉價哨兵
3. 升級：KS 觸發 或 需多維敏感度 → MMD/MMDAgg（permutation；B、bandwidth 版本化）
4. 量級：解析 1D-Wasserstein on score（無 ε）；Sinkhorn 留待真需多維 OT 幾何
5. 標準化：所有量級/統計量先對 golden-A null 標準化（z over null），才可跨 campaign 比較
6. 校準：block-permutation（保短程自相關）；PSI 只算給人看、不入顯著性
7. 決策：不各自宣告 → 交融合層單一決策點 + FWER 控制
```

## 7. Health Index 融合與決策（紅隊 N2/N6）
- 各分量（T²/SPE/RBC-agg/漂移/可信度）先映射為**對 golden-A null 的尾機率或標準化分數**（同尺度、可比）。
- 加權成 0–1（1=健康）；權重在 TEP ground-truth 上校準並**驗單調性**（Rule 9）。
- **唯一告警決策點＝融合分數＋持續性閾值＋FWER 控制**；各 detector 僅作特徵與診斷，不獨立告警，避免多重比較膨脹破壞 AC-1。
- 方向統一：所有子分數「越高越健康」。

## 8. 可信度設計（紅隊 H1/C3）
| 情境 | 可信度來源 |
|---|---|
| 無標籤（多數時刻）| GSI 輸入域相似度 ＋ ICAD（免標籤 conformal p-value）；SFA 未實作（維持 P2 候選）|
| 有 lab-Y 且累積 ≥ 最小 calibration 門檻 | **split-CP** 預測區間 |
| 時序漂移 | **不宣稱 EnbPI/ACI 覆蓋保證**（re-entry 破前提）；僅批次校準 |
| ~~相容對照~~ 已淘汰 | RI 已移除——CP 刻意取代（`soft_sensor.py:3-6`），live code 無 RI，不得稱 RI |
| 小 n（n<200）| CV+/jackknife+（`conformal_cv.py`，自有門檻 `cv_plus_min_obs`、誠實覆蓋 ≥1−2α）（2026-11 更正：K 折 CV+ 的理論最壞底線依批數與折數，比 1−2α 低，見 `conformal_cv.coverage_floor`；1−2α 只對 K＝n 的 jackknife+ 成立）|

## 9. 降級階梯（FR-13）
CP→GSI／MMD→KS／Sinkhorn→1D-Wasserstein／FastMCD 失敗→sample cov+警示；UI 標「降級模式」。

## 10. 確定性與可解釋
超參全在 `config.py`；含 RNG 者鎖 seed＋記錄 B；UI 主訊息＝嚴重度帶＋RBC 肇因，數學量（MMD/p-value/Sinkhorn）當 tooltip。RBC 標「定位非因果、多方向殘留 smearing」。

## 11. 待辦（事件）生命週期與自動監控（2026-10，P1-1～P1-3）
- **一段持續異常＝一件待辦**（`episodes.incident_episodes` → `IncidentStore.upsert_episode`）：去重鍵＝線身分（代號＋建立
  時間）＋種類（製程／品質）＋資料時間重疊；換模型重看、同一段資料重播都併入原案（證據多一筆，嚴重度只升不降），不重開。
  被正常段隔開的異常各自一件；換產品或停機結束期間（不代表已解除）；無法判讀的窗不結束期間（只重置計數）。品質種類的
  「窗內沒有實際 Y」：期間有殘差超界證據時比照無法判讀（不結束、不算解除），只有 Ŷ 水準偏移時 Ŷ 回正常即解除。
- **開案者只有自動監控**（`deploy/monitor.py`）：沒人開網頁也會開；異常證據頁只顯示評分，提供「立即檢查這條線」。
  資料管理套用的線依封存報告開案（標「離線回播・效能未驗證」）。第一次接手補評的舊資料照開，每件標「補評歷史資料」。
  換模型或改停機門檻＝新 epoch：已判過的資料只併入、不回溯開新案（lifecycle §6.3.1）。
- **人的動作**：認領、關案（記關案人）、重開（必填姓名與理由），歷程逐筆保留；多人多程式同時寫有檔案鎖與 `status_rev`
  檢查。訊號解除不自動關案；已關的案只有關案之後才出現的新資料仍超標，才紅框提醒重開。
- 資料時間沒有時差的資料（示範資料）在卡片上照原寫法標「資料未標時區」，不換算成台灣時間。

## 公式依據
L1–L4 公式以 `docs/research/avm_metrics_definitions.md` 為準（GSI=D²/p、T²/SPE、RBC=Alcala&Qin 2009、MMD=Gretton 2012、Sinkhorn=Genevay 2019、CP=Angelopoulos&Bates 2021）。

## 變更紀錄
- v0.2：L4 重設計（KS first-pass/1D-Wasserstein/標準化/block-permutation）、融合單一決策點+FWER、凍結模型原則、可信度雙路(GSI/ICAD/CP)、降級階梯、config 單一超參治理、RBC caveat 上 UI。
- v0.3（2026-07-03）：對齊 2026-07 產品重定向（多產線儀表板／G1-G3／batch-AVM 9 步精靈），修正 stale 事實（pyTEP/PRONTO/RI/CV+ 等）。
- v0.4（2026-10-08）：新增 §11 待辦生命週期與自動監控（P1-1～P1-3；監控設計批次 1–3）。
