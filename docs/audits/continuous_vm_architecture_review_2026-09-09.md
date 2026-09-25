# 連續化工虛擬量測：架構現況與完善路徑

**核心判斷：專案已有實質的數學後端、歷史回放、模型管理及事件介面；目前最需要補的是連續製程的時間語義、建模到部署的一致性，以及提前預警的實證驗收。** 單純增加模型種類，或把現有九步精靈接上 PI，都不足以完成目標。

「資料選取 → temporal 清理 → 穩定良品選取 → 建模 → 歷史驗證 → 即時監控 → 提前告警 → 工程師調整」是合理的產品流程。需要在前端加上**定義量測對象與預測時間**，在末端加上**實測 Y 回流、處置成效確認及模型再驗收**，並將流程中的每個判斷變成可追溯的資料與上線條件。

分析對象是工作區當前程式，HEAD 為 `15cb246`，最近一筆提交與 devlog 為 2026-07-21。本文是獨立分析與建議，沒有修改現有設計裁決、偵測器或資料契約。文中「已實作」指有原始碼及相應測試；「未接通」指零件存在但目標呼叫鏈未串連；「NOT VERIFIED」指尚無足以支持該效果的證據。

## 1. 從開發紀錄還原的架構

六月的主線是連續 raw-X 偵測、軟量測、回放、模型版本與事件管理；七月新增了獨立的 batch-AVM 特徵、九步精靈、G1/G2/G3、批次 runner 和相位生命週期。這是兩條並存路徑，不能將各自的功能清單相加，便認定「在精靈建好的同一模型已經在產線持續運行」。[六月交付紀錄](<D:/奇美/PIMS資料分析/docs/devlog/2026-06-15.md>)、[七月精靈紀錄](<D:/奇美/PIMS資料分析/docs/devlog/2026-07-03.md>)、[最近進度](<D:/奇美/PIMS資料分析/docs/devlog/2026-07-21.md>)。

```mermaid
flowchart TD
    DATA[資料 adapters / registry / DataFrame] --> OLD[原五步建模與部署路徑]
    DATA --> NEW[九步 batch-AVM 精靈]
    OLD --> HI[raw-X HealthIndex：L1 / L2 / L4]
    OLD --> YHI[YHealthIndex：PLS 或 GPR / 品質殘差]
    HI --> BUNDLE[ModelBundle / AssetStore / 版本紀錄]
    YHI --> BUNDLE
    BUNDLE --> RUN[deploy runner / 歷史回放]
    RUN --> FLEET[Fleet / 事件介面]
    NEW --> STAR[固定時長切窗 / 每參數統計 X*]
    STAR --> MODEL[BatchAvmModel / CV+ / X* MSPC / AD]
    MODEL --> CACHE[精靈記憶體快取 / 測試區間結果]
    MODEL -.已有函式，產品入口尚未串連.-> BR[batch runner / lifecycle]
    BR --> GOALS[G1 / G2 歸因 / G3 / 通知 payload]
    PI[PI 實際資料源：stub] -.待接通.-> RUN
    MODEL -.待建立同一模型的版本化部署流程.-> BUNDLE
```

圖中的虛線是整合缺口，不表示應讓 batch 模組直接匯入主 HealthIndex。既有隔離有測試保護，宜在外層協調資料、模型與事件，保留兩種計算路徑的責任邊界。[隔離契約](<D:/奇美/PIMS資料分析/tests/test_batch_avm_isolation.py>)。

| 架構層 | 已有能力 | 現況邊界 |
|---|---|---|
| 資料入口 | 公開資料集 adapters、通用 DataFrame、選時間／機台／參數 | 現場 PI 尚未實作；資料時間與品質 metadata 未完整驗證 |
| 前處理 | 延遲估計與對齊、PELT／SSD／wavelet 段分析、trim、批統計 | 分散於 API、advisory 視圖與 batch 路徑，未形成一致的線上前處理 |
| 連續偵測 | DQIx、PCA T²/SPE/GSI、分佈漂移、HI、Holm 分支與 persistence | HI 主體融合 L1/L2/L4；L3 另行處理，L5 不是連續主線的必經步驟 |
| 虛擬量測 | PLS/GPR、預測區間、YHealthIndex、batch CV+ 與模型比較 | 連續部署的校準與驗收尚未承載完整的時間泛化證據 |
| 三目標 | 純 Y 的 G1、殘差監控與歸因、G3 適用域、AR 白化 | 已接 batch 結果頁與相位函式；continuous runner 仍主要處理 X |
| 交付與操作 | 序列化、版本紀錄、回放、Fleet、ACK／結案／誤報紀錄 | 九步模型尚存記憶體；線上事件與模型回饋未閉合 |

原始碼入口：[HealthIndex](<D:/奇美/PIMS資料分析/src/health_index/health.py:35>)、[連續部署建模](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:304>)、[九步精靈](<D:/奇美/PIMS資料分析/frontend/batch_wizard.py:1>)、[BatchAvmModel](<D:/奇美/PIMS資料分析/src/health_index/batch_avm/mapping.py:31>)。

## 2. 第一性原理：先把系統要回答的問題分清楚

### 2.1 量測對象與時間，先於演算法

一筆虛擬量測至少要回答：「哪條線、哪種產品、哪項品質、哪個物料時段，以及此刻能取得什麼資料？」可概括為：

\[
\widehat{Y}_{t+h\mid t}=f\bigl(\phi(X_{\leq t},\text{當時已知製程狀態})\bigr)
\]

`h=0` 是估計當前品質；`h>0` 是預測未來品質。兩者的特徵、標籤與驗收方式不同。若目標是四小時物料的品質平均，目標本身也須定義平均的物料範圍。現在每批 Y 平均、批內 trim 與全批 X* 不能自動代表任何一種現場品質。

**物理停留／輸送延遲和化驗報告延遲必須分開。** 前者決定哪段 X 影響這次樣品；後者決定何時可以使用這筆 Y。已知採樣時間後，不應再把整段實驗室等待時間當成物理 lag 位移。

例如 12:00 取樣、14:00 報告：14:00 才能用實測值檢查當時模型，但它對應的是 12:00 樣品及其上游歷史。把它和 14:00 製程值相配，可能將正常延遲誤判成映射漂移。這是對本專案的時間契約建議，不是對現場停留時間的猜測。

AVM 原始系統的重點包含品質推估及模型更新／部署；成大原始研究資料支持其在 TFT-LCD/CVD 場景的成果，並不等於證明本專案的連續化工實作已有效。[Cheng、Huang、Kao，2012，成大研究紀錄](https://researchoutput.ncku.edu.tw/en/publications/developing-an-automatic-virtual-metrology-system/)。化工 soft sensor 的資料特性、建模與維護則已有獨立文獻脈絡。[Kadlec、Gabrys、Strandt，2009](https://www.sciencedirect.com/science/article/pii/S0098135409000076)。兩筆均已列入專案文獻帳。

### 2.2 用判斷對象分工，避免把不同告警混成健康分數

| 問題 | 證據 | 系統應如何表達 |
|---|---|---|
| 資料能否使用？ | 缺值、凍結、品質旗標、時間錯位 | 資料失效／暫不可判 |
| 製程 X 與正常關係是否改變？ | T²、SPE、分佈漂移 | 製程偏移訊號 |
| 實测 Y 是否偏離歷史？ | 只用已到達的實測 Y | G1：觀測品質趨勢偏移 |
| X→Y 映射是否仍成立？ | 已對齊的 Y−Ŷ、區間覆蓋 | 映射／量測不一致，另做 G2 診斷 |
| 本次 Ŷ 是否可採信？ | X 域、Y 響應範圍、校準適用性 | G3 或其他預測可信度警訊 |
| 品質是否接近不合格？ | Ŷ／區間與已確認的品質規格 | 品質風險提示，須驗收其可靠性 |

這些是**責任分工**，不是聲稱統計量彼此獨立。L1 的距離分數與 L2 都用 X，可能重複反映同一異常；G1 和 G3 也可以同時發生。保留各自語意與事件關聯，才能符合 MECE 的分析目的。

還有一個不可迴避的資訊限制：如果兩種情境的可觀測 X 完全相同，只有尚未回報的 Y 不同，任何只看 X 的演算法都無法提前區分兩者。因此可承諾的是「對 X 已含前兆或適用域已變的風險預警」，不能承諾在所有純 Y 漂移發生前都知道。G1 發現的是**觀測 Y 偏移**；仍須分辨實際品質變差、化驗儀器偏差及取樣問題。

### 2.3 Control Limit、品質規格與模型範圍是三件事

建議將本次需求中的 Control Limit 先解讀為「現場既有單變量 X 管制圖的界限」，待現場確認。它不能與產品品質 LSL/USL、T²/SPE 門檻、模型訓練 Y 範圍互換。

感測器各自未超限，不代表它們的關係正常；Y 超出歷史分布，也不必然已違反產品規格；Ŷ 超出模型範圍，則表示推估需要保留。**提前預警可以早於既有單變量 CL，但仍要有自己經驗收的決策門檻。**

## 3. 依八個互不重複的責任範圍檢查缺口

每項改善只有一個主要歸屬：資料語義、資料處理、基準資格、預測建模、驗收、持續執行、告警裁決、處置回饋。共用的時間／版本 metadata 是各層交接契約，不另增一個偵測維度。

### A. 資料語義：先定義一筆觀測代表什麼

**已有：** `timestamp`、`grade_label`、`y_value`、`y_timestamp` 及 `machine_id` 等契約欄位；batch 選取保留原始位置，也會依時間排序。

**缺口：** raw 契約主要檢查欄位存在，沒有強制時間唯一、有序、時區一致、取樣間隔與品質旗標。`y_timestamp` 在文件中被描述為採樣時間，在資料源註解中又被用來表達到達時間；`FrameSource.y_arrivals_until` 實際只按列索引及有限 Y 回傳，完全未讀取傳入的時間欄。[契約驗證](<D:/奇美/PIMS資料分析/src/health_index/interface.py:71>)、[資料源](<D:/奇美/PIMS資料分析/src/health_index/deploy/sources.py:45>)。

**需要完善：** 在 adapter／外層補足來源、樣品識別、sample_time、result_available_at、target_time／target_interval、品質狀態及單位映射，並明定轉換規則。這是 additive 契約候選，仍須按專案規範審查後實作。先選一條線、一個產品、一項 Y 建出可逐筆追溯的對應表。

**驗收出口：** 同一採樣事件無論正常到達、延遲、補登或更正，都能對回原始 X 與當時模型；在結果尚未可得時，歷史回放不得使用它。

### B. Temporal 資料處理：修復資料，不抹掉真實異常

**已有：** DataFrame 預設拒收 NaN/inf；有可選填補、段分析與 trim。這些護欄不應被說成缺失。

**缺口：** 可選 `median` 用整份輸入資料估計，`ffill` 又接 `bfill` 補開頭。若資料含未來測試期，可能造成資料洩漏。九步精靈的 temporal 主體是固定比例剪頭尾、疊圖及手選批次，不等同完整的時間清理。[填補](<D:/奇美/PIMS資料分析/src/health_index/adapters/dataframe.py:163>)、[疊圖與轉換](<D:/奇美/PIMS資料分析/frontend/batch_wizard.py:67>)。

本次確定性案例只改動後半段資料，前半段同一缺值的填補竟從 **2 變成 100**。此外，聚合函式按參數取有限值計算，可能使兩個感測器的平均值實際來自不同有效時刻；若只保留彙總值，會失去對齊與缺口的含義。[有限值聚合](<D:/奇美/PIMS資料分析/src/health_index/preprocess/batch_features.py:36>)。

**需要完善：** 保留 immutable raw 層及清理前後差異；重複／亂序／時間缺口先明確處理。填補器只在訓練段 fit，線上採固定、因果的 transform；長缺口及過期值應回 unavailable。對尖峰先分辨資料故障與真實製程變化，不能因為會造成告警就刪除。時序圖需保留缺口與實際時間。

**驗收出口：** 改動未來資料，不得改變當時已產生的特徵／預測；資料失效時，系統顯示不可判或降級，不能以填補後的綠燈代表正常。

### C. 基準資格：穩態、良品與代表性須分別成立

**已有：** 自動挑最早平穩段、手選 golden、DQI 視圖、批長護欄及可選池化同質性檢查。

**缺口一：平穩不等於良品。** 自動 golden 的假設是最早平穩 regime 為正常；一段穩定生產的次級品也可能符合。Y 的 median/MAD 界限能提示異常值，但不是產品放行／次級品判定。[自動基準](<D:/奇美/PIMS資料分析/src/health_index/adapters/dataframe.py:30>)、[Y 品質提示](<D:/奇美/PIMS資料分析/src/health_index/batch_avm/quality.py:26>)。

**缺口二：畫面提示沒有成為建模條件。** 第六步 DQI 沒有列入 `guard_next` 必要條件；`fit_from_job` 只取所選 golden 及有限 Y，未消費 DQI 拒收結果、品質放行狀態或剔除理由。[建模入口](<D:/奇美/PIMS資料分析/frontend/batch_wizard.py:131>)、[步進守門](<D:/奇美/PIMS資料分析/frontend/batch_wizard.py:200>)。這是目前 advisory 的既定行為；但要達成「排除次級品後才建模」，必須升級成明確的建模資格規則。

**缺口三：固定切窗可能混產品與狀態。** `cut_batches` 以機台、時間為主，沒有按 grade／maintenance 切斷。稽核案例中 A 品兩筆 Y=0、B 品兩筆 Y=10 被放入同一窗，成為 Y=5；這筆平均不代表純 A 或純 B。[切窗](<D:/奇美/PIMS資料分析/src/health_index/batch_avm/selection.py:106>)。

**需要完善：** 建基準資格表，分開記錄「資料有效」、「同產品／同操作模式」、「穩態」、「實測品質合格」、「已確認正常」及納入／排除理由。未有 Y 的時段可以用於 X 監控，但不能直接稱為已確認良品映射樣本。剔除次級品是從正常基準排除，原始資料仍保留，供盲測與故障分析。

同時區分兩種資料集合：**正常偵測基準**維持健康參照；**映射模型訓練集**則要有足夠且已驗證的 X→Y 變異。兩者可大量重疊，但若只剩極窄的最佳良品，可能沒有足夠資訊學到品質敏感度。是否擴大映射訓練範圍，須由有效操作域及獨立驗收決定，不自動混入次級品。

**驗收出口：** 平穩次級品、停機、換牌號、已知量測失效不能成為正常 golden；每個保留樣本均可追溯資格。正常產品範圍內的工況覆蓋不足時，要顯示限制。

### D. 預測建模：讓特徵與量測物理對應成立

**已有：** PLS/GPR、時間延遲估計與 `delay_align_train`；API 的 `/softsensor` 已用 golden 估計 delay，並有對齊改善留出預測的測試。不能列為「尚無延遲對齊」。[API 接線](<D:/奇美/PIMS資料分析/src/health_index/api/server.py:207>)、[對齊測試](<D:/奇美/PIMS資料分析/tests/test_align.py:84>)。

**缺口一：部署未沿用。** `build_and_save_model → YHealthIndex.fit` 仍把同列 X、Y 直接訓練；batch 路徑則是固定窗 X* 對窗內 Y 平均。全域單一 lag、位置索引也不足以自行處理跨 campaign 接縫、非等間隔及可變停留時間。[部署建模](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:343>)、[Y 模型](<D:/奇美/PIMS資料分析/src/health_index/y_health.py:48>)、[對齊限制](<D:/奇美/PIMS資料分析/src/health_index/preprocess/align.py:75>)。

**缺口二：X* 聚合有不可逆的資訊損失。** 每參數 mean/std/min/max/range/median/count/cv 都不記錄批內跨感測器的時間配對。本次案例將相關係數從 +1 改成 −1，X* 仍完全一樣。因此後面的 PLS、GPR 或 X* SPE 都不可能從相同輸入找回已丟失的差異。原設計本來也明確要求此類 drift 由 raw-X L2 負責。[設計紅線](<D:/奇美/PIMS資料分析/docs/design/batch_avm_design.md:17>)。

**缺口三：中途模型的基準不匹配。** `lifecycle` 已能在中途算 Ŷ/G3，但部分批 X* 使用全批模型與門檻，原碼已標 `partial_basis=True`，尚未校準成同等可信的告警。[相位限制](<D:/奇美/PIMS資料分析/src/health_index/batch_avm/lifecycle.py:9>)。連續反應器的固定四小時窗是分析設計，不是天然 batch boundary；不能假設全批／半批的分布可交換。

**建議選擇：** 以連續 raw-X／因果歷史窗的軟量測作主線，保留 batch-AVM 作有明確區間品質或真正批次資料的分支。外層讓 raw-X 關係監控和品質映射共用資料 provenance，不改動隔離骨架。先用既有 PLS/GPR，比較合理 lag／歷史窗與靜態基線；若要中途推估，需用歷史資料的同一「當時可見部分」建模／驗收。沒有證據前，不優先增加深度模型或把 DTW 套在連續穩態上。

**驗收出口：** 在鎖定的未來時段證明預測精度；在保持各變數邊際分布、只破壞關係的情境中，raw-X 分支仍能發現異常；中途預測全程只看當時可得資料。

### E. 歷史驗收：要驗即將部署的東西

**已有：** 時間連續 holdout、FPR 與 recall、SPC-blind 指標；另有 repeated/nested CV 及外層區間覆蓋 harness。這些是可沿用的基礎。

**缺口一：驗收 artifact 不同。** 現有部署先以 golden 的一部分建模型驗收，再以全部 golden 重訓並保存。報告實際屬於訓練程序的估計，沒有對保存後那一包模型做完全未見資料的驗收。程式已揭露此差異，但「資料更多所以 FPR 是保守上界」不能當成一般保證。[驗收切分](<D:/奇美/PIMS資料分析/src/health_index/deploy/acceptance.py:222>)、[揭露文字](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:674>)、[保存流程](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:853>)。

**缺口二：模型品質與告警品質未同時驗收。** `AcceptanceReport` 主要記錄告警率，沒有最終 Ŷ 的 MAE/RMSE、偏差、區間寬度與實際覆蓋。`YHealthIndex.fit` 又使用同一訓練資料校準 CP；這不是獨立 split calibration，程式也已有註記。[驗收欄位](<D:/奇美/PIMS資料分析/src/health_index/deploy/acceptance.py:24>)、[同集校準](<D:/奇美/PIMS資料分析/src/health_index/y_health.py:51>)。

**缺口三：OOF 不等於沒有看未來。** CV+ 及 harness 用交錯／打散折。雖然不使用被評估那一筆來訓練，仍可能使用其後的時間資料；不能直接當成連續上線證據。需要以時間／campaign 外層阻隔，且所有填補、特徵、lag、模型選擇與校準都在各自訓練範圍完成。[CV+ 分折](<D:/奇美/PIMS資料分析/src/health_index/detectors/conformal_cv.py:76>)、[CV harness](<D:/奇美/PIMS資料分析/src/health_index/validation/cv_harness.py:67>)。

**缺口四：上線條件不夠區分用途。** 舊部署 FPR 有硬擋，但驗收 unavailable 可繼續保存；低 recall 只提示。九步精靈可任選測試區間，未強制禁止與 golden 重疊，也沒有正式 promotion。分析探索可以允許這些操作，正式監控應有不同狀態。[部署 gate](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:859>)、[測試區間入口](<D:/奇美/PIMS資料分析/frontend/batch_wizard.py:181>)。

**缺口五：轉換規格與來源未綁定模型。** `score_test_interval` 只比較特徵欄名，仍可傳入不同 `batch_minutes`／`trim_pct`。重新切批的 callback 也沒有清除舊 job／model；`fit_from_job` 分別讀 job 的 X* 與 cut 的 Y，未核對來源一致。靜態呼叫鏈顯示：當批數相容時，有可能把不同切批版本的 X*、Y 配在一起；此項尚未以實際 UI 點擊重現，不能當成已觀察的使用者事故。[重新切批](<D:/奇美/PIMS資料分析/frontend/batch_wizard.py:390>)、[取 X*／Y](<D:/奇美/PIMS資料分析/frontend/batch_wizard.py:141>)、[僅欄名檢查](<D:/奇美/PIMS資料分析/frontend/batch_wizard.py:181>)。

**需要完善：** 採時間向前的 train／calibration／validation／最後盲測；依特徵回看長度、標籤區間及製程記憶設必要 gap。上游資料／選取／trim／統計變更時，失效下游 job／model；job 與模型綁定同一份來源及轉換規格。最後凍結特徵、模型、門檻與判決模式，以同一 artifact 驗收；若再訓練就是新候選版本。保留探索模型，但區分 draft、shadow、validated、active 等狀態；沒有充分驗收的能力不得顯示為已驗證。

**驗收出口：** 一個模型版本對應一套來源資料、切分、特徵規格與測試證據；歷史回放和線上使用相同前處理、FWER 開關、窗長、步長與持續性規則。

### F. 持續執行：讓同一模型真的一直工作

**已有：** `poll_once`、`poll_batches`、相位狀態機及 JSON 狀態存載，正常序列下可增量與續跑。外部排程器驅動是合理設計，不必改寫成複雜常駐框架。

**缺口：** 九步模型只在 `_MODELS` 記憶體快取；它沒有接到 AssetStore／ModelBundle／active model。batch runner 與 lifecycle 有函式及測試，但產品程式呼叫點未接成持續服務；continuous runner 只讀 X，未跑完整的晚到 Y/G1/G2。Fleet 的「即時」仍由 dataset 重建／回放而來，PI 類直接拋出 NotImplementedError。[模型快取](<D:/奇美/PIMS資料分析/frontend/batch_wizard.py:38>)、[X runner](<D:/奇美/PIMS資料分析/src/health_index/deploy/runner.py:85>)、[batch runner](<D:/奇美/PIMS資料分析/src/health_index/batch_avm/runner.py:58>)、[Fleet 資料來源](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:897>)、[PI stub](<D:/奇美/PIMS資料分析/src/health_index/deploy/sources.py:91>)。

**需要完善：** 先完成一條資料源到 worker、prediction store、事件 store 的窄流程；UI 讀取已計算結果。模型包綁定特徵／時間規格、欄位／單位、訓練範圍、校準、有效域、版本與驗收。預測及殘差需保留 target_time、issued_at、model_id；晚到 Y 應核對當時發出的 Ŷ，不用現在模型重算後冒充當時預測。

續跑狀態須綁 source、model、時間 watermark 及 Y 處理狀態。現有 cursor JSON 證明正常存載，不等於中斷瞬間、多 worker 或模型切換可一致復原；事件／狀態提交需有原子性及可重入設計。先採單 worker，完成補登、斷線與重啟驗收後再擴線。[狀態寫入](<D:/奇美/PIMS資料分析/src/health_index/deploy/runner.py:126>)。

**驗收出口：** 關閉瀏覽器後仍持續評分；來源延遲可辨識；重啟不漏窗、不重發；Y 補登能回對正確模型與樣品。再量測指定線數、tag 數、節拍下的延遲及 backlog；目前即時 SLA 為 **NOT VERIFIED**。

### G. 告警裁決：把「提早」和「少誤報」變成可量測結果

**已有：** HI／單層硬閘、Holm 分支、block-aware 校準、持續告警；G1 CUSUM/KS、G2 殘差及 G3 AD；不能說缺少漂移演算法或自相關處理。

**缺口一：證據不等於時間提前量。** 現有驗收算 drift 窗的告警比例與 SPC 越界比例增量；沒有比較首次有效告警和現場 CL 首次觸發的時間。偵測能力在長窗口成立，也不代表工程師來得及介入。[現有比較](<D:/奇美/PIMS資料分析/src/health_index/deploy/acceptance.py:130>)。

**缺口二：整體誤報需要實測。** `alarm` 是 HI／硬閘與 FWER 分支的聯集；Holm 分支的 α 不能直接當成整體聯集、跨時間或跨產線的誤報率。目前 UI 驗收、UI 回放與總覽均關閉 `compute_fwer`，這三者是同模式；但是直接採用 headless runner 的預設值會開啟它，形成尚未鎖定的整合風險，不是已證實 UI 正在使用另一種策略。`HealthIndex.score` 的 FWER 失敗又只設 `pvalues=None`，未輸出清楚的失效狀態。[聯集判決](<D:/奇美/PIMS資料分析/src/health_index/health.py:200>)、[UI 驗收模式](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:658>)、[回放預設](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:392>)。raw-window FPR 和持續後事件率都應保留，各自回答不同問題。

**缺口三：可靠性欄位仍不一致。** batch 的 `yhat_reliable` 只看 T²/SPE，G3 AD 另出欄位；CP 可用性、部分批、資料降級也分散表達。AD 的 Y 範圍是 golden 最小／最大值外加範圍的 5%，不是品質規格，也不是已校準的失效機率。[評分欄位](<D:/奇美/PIMS資料分析/src/health_index/batch_avm/mapping.py:196>)、[AD 範圍](<D:/奇美/PIMS資料分析/src/health_index/batch_avm/applicability.py:54>)。

**缺口四：互動回放可能跳過計算窗。** 長資料的 `score_timeline` 會增加 step，並非只減少圖上點數；窗間可能未評分，持續性也跨越非相鄰窗。現行已提供 `coverage_frac`／`persistence_spans_gaps` 及警語，應保留這些揭露。但提前量與事件驗收須完整計分，完成後才降採樣顯示，不能直接使用抽樣回放結果。[抽樣計算](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:411>)、[既有揭露](<D:/奇美/PIMS資料分析/src/health_index/deploy/demo.py:505>)。

**需要完善：** 決策輸出至少分「可判／不可判」、「製程偏移」、「觀測 Y 偏移」、「預測不可信」及事件嚴重度，並攜帶觸發依據及降級原因。保留 G1/G3 可並發的裁決；不把它們平均成一個模糊分數。小漂移門檻依完整事件策略回放校準，將現有暫緩的每目標驗收指標列為上線前必要項。

**驗收出口：** 用相同資訊可得時間計算偵測延遲、有效提前量、事故級召回及每運轉天誤報事件數；不得用只在歷史完整資料下才存在的訊號宣稱提早。

### H. 工程師處置與模型回饋：告警後要能確認發生什麼

**已有：** 事件認領、結案、誤報標記與紀錄；有 RBC／敏感度歸因、模型歷史；有通知 payload，SMTP 按既有決策暫緩。

**缺口：** 部分事件由開啟 results 後回放歷史、挑嚴重窗口開案；事件 store 只防同 product/kind 的 active 重複，舊事件結案後同一歷史窗仍可能重開。事件沒有完整 model_id 關聯，不能可靠對照當時模型、參數與後續實測結果。[開案入口](<D:/奇美/PIMS資料分析/frontend/demo_app.py:779>)、[事件資料結構及去重](<D:/奇美/PIMS資料分析/src/health_index/deploy/events.py:22>)。

batch 的事件鏈另有更直接的時間錯配風險：`run_phase` 接受累計 `y_online`，卻用「累計歷史任一點曾告警」的 `summary.alarm` 當成本批 G1，再以本批 X 做 G2 歸因。舊告警留在累計序列時，即使當前點已正常，下一批仍可能重發並錯置歸因。這是確定性的程式邏輯推導，未計入六個動態案例。[累計 Y 契約與本批裁決](<D:/奇美/PIMS資料分析/src/health_index/batch_avm/lifecycle.py:111>)、[任一歷史點告警摘要](<D:/奇美/PIMS資料分析/src/health_index/y_history.py:117>)。

**需要完善：** 分開「目前告警狀態」、「新事件」與「歷史曾告警」，以事件真正對應的時段選取歸因 X。每個事件連到原始趨勢、樣品／預測、當時版本、門檻、X 診斷與 Y 證據；以來源事件識別及時間去重。工程師記錄確認原因、動作、時間、後續 Y 與是否恢復，區分製程漂移、量測錯誤、正常新工況及誤報。RBC／敏感度排名是檢查線索，不能直接當成可操控變數或調整方向的因果證明。

正常 golden 保持凍結，避免把慢漂移學成正常。另建候選模型，用已確認資料做 champion/challenger 比較與再驗收，通過後切換版本，可回退。SMTP 接入是傳輸最後一段；即使暫不發信，線上事件與回饋資料仍需完整。

**驗收出口：** 一筆告警可完整追溯到資料、模型、處置與後續品質；重放不重開舊案；處置紀錄能支援模型改善，而非直接自動污染基準。

## 4. 建議的下一輪優先序

這些是新情境下的里程碑建議，不覆寫既有 M0–M10／batch backlog 的完成紀錄。多產線擴展、SMTP 及其他模型種類，排在單線閉合證據之後。

| 順序 | 交付 | 完成條件 |
|---|---|---|
| P0-1 觀測與目標定義 | 一線／一產品／一項 Y 的資料字典、時間對齊表、實際 CL／規格來源 | 每筆樣品能對回製程物料時段與可得時間；未知項顯式標示 |
| P0-2 資格與因果前處理 | 原始資料保留、訓練內 fit 的清理／lag、正常良品資格與理由 | 次級品／換牌號／停機不污染 golden；未來資料不改過去特徵 |
| P0-3 同一模型的盲測 | raw-X 監控＋既有 PLS/GPR、獨立校準、時間阻隔驗收 | 同一 artifact 同時通過預測、漂移與提前量條件；不足則 shadow |
| P1-1 單線持續服務 | 資料增量→worker→預測／事件保存→晚到 Y 回流→UI | 關瀏覽器仍跑；重啟、補登、更正不漏不重；版本可追溯；開放 active 前可退回已驗證版本 |
| P1-2 告警與工程閉環 | G1/G2/G3 狀態、事件去重、確認／處置／追蹤 | 前兆告警可理解、可定位、可結案；誤報及處置成效可統計 |
| P2 擴線與維運 | 多機台路由、跨線誤報治理、效能預算、通知傳輸 | 先在單線達標，再在指定負載與線數驗收 |

**最小可交付切片：** 一條線的一項 Y，輸入真實帶時間／品質狀態的 X 與 lab Y；以凍結模型做逐時回放；輸出當時可得的 Ŷ、可信度與告警；Y 到達後核對原預測；工程師可確認並追溯。這個切片成功，才有依據擴展九步精靈和多產線，而非先擴大功能清單。

## 5. 如何證明「在 Control Limit 前提醒工程師」

先選定現場既有 CL、規則、採樣節拍與比較對象。SPC 門檻應在可用基準期凍結；不能為了示範隱性漂移而事後調寬。

\[
\text{偵測延遲}=t_{\text{有效告警發出}}-t_{\text{已知漂移起點}}
\]

\[
\text{CL 提前量}=t_{\text{既有 CL 首次觸發}}-t_{\text{有效告警發出}}
\]

\[
\text{可用介入時間}=t_{\text{需避免的品質事件}}-t_{\text{有效告警發出}}-T_{\text{確認與調整}}
\]

以**告警真正發出的時間**計算，包含窗收集、持續性、計算與傳輸延遲。若試驗結束時 SPC 從未觸發，應標為「觀察期內未觸發」與截尾結果，另報偵測延遲；不能把提前量填無限大。如果事故起點或品質事件未知，該項也應為不可評，不造出真值。

| 驗收情境 | 應證明的行為 |
|---|---|
| 未見過的正常良品時段 | 預測誤差、偏差及區間寬度符合用途；誤報事件率可接受 |
| 平穩次級品／不合格樣品 | 不被收入正常 golden；保留為測試／分析資料 |
| X 每變數均在 CL 內，但關係改變 | raw-X 分支仍能偵測，並報可得時間下的延遲 |
| X 看似正常，觀測 Y 慢漂移 | Y 到達後 G1 有效；不誇稱 Y 尚未可得時已確認 |
| 正常 X 變動且 X→Y 映射仍準 | 殘差不應任意宣稱映射失效 |
| X 域外、Ŷ 看起來仍正常 | 正確顯示模型不可信，不能以 Ŷ 平穩當綠燈 |
| A→B→A 正常回歸／殘留異常回歸 | 兩者能區分；不混 transition／不同 grade 的正常基準 |
| 維修後同 grade 回歸 | 可辨識 maintenance context，不只依 grade 改變推論 re-entry |
| 延遲 Y、補登／更正、來源斷線與重啟 | 正確可得時間、對齊、去重及不可判狀態 |
| 中途預測與部分窗口 | 與相同可見歷史的資料校準，或顯示尚未驗證 |

報告至少同時包含：MAE/RMSE 與 bias、區間實際覆蓋與寬度、樣品數／正常運轉時間、事故級召回與延遲分布、CL 提前量、每運轉天誤報事件數、資料不可用比例、不同產品／機台／re-entry 分層表現。正常樣本少或事件少時給出不確定性範圍，不能以零次誤報當永久保證。

**尚需現場提供的四項條件：** Y 的定義與時間對應、實際 CL／品質規格、工程師最低介入時間、可接受的誤報／漏報代價。本文不自行指定通用的「提前 30 分鐘」或「FPR 5% 即可上線」。

## 6. 證據、複審與需更正的既有說法

### 6.1 本次執行證據

本次重跑 **13 個相關測試檔，共 104 passed、4 warnings，33.89 秒**，涵蓋時間對齊、批特徵／品質／選取、九步精靈、兩種 runner、批相位、G1／殘差、CV harness、驗收及段分析。兩則 warning 為小批數高維降維不足，另兩則為 GPR 優化／核參數邊界提示。這些警告與本報告的資料量／適用性限制相符；沒有當作全套無警告通過。

**沒有重跑全套 569 個測試、型別檢查或實際 PI/SMTP/UI 互動驗證。** 569 是 7 月 devlog 歷史結果，不是本次結果；本次沒有 production code 變更或 commit。

另外新增可重現的[六個稽核案例](<D:/奇美/PIMS資料分析/docs/audits/continuous_vm_audit_probes.py>)，執行 **6 passed，1.01 秒**。這六個 assertions 證明的是「現有限制可重現」，不是宣告系統行為符合上線需求，也不列入正式功能驗收數。

| 案例 | 確定性觀察 |
|---|---|
| Y 時間欄改到 2099 年 | 同一列仍被 `y_arrivals_until(1)` 回傳 |
| 四分鐘窗跨 A/B 品 | 仍被切成一窗，Y=0 與 Y=10 混成 5 |
| 只改未來段資料 | 早期缺值的 median 填補從 2 變為 100 |
| 感測器關係反轉 | 相關係數 +1→−1，八種逐參數 X* 統計完全相同 |
| 重複且亂序的 timestamp | raw 契約可接受；此結論不否定 batch 另有排序 |
| 第六步無品質通過狀態 | `guard_next(6,{})` 仍前進到建模步驟 |

執行命令可由下列相對專案根目錄的指令重現；第一行為既有功能測試，第二行為限制稽核：

```powershell
.venv/Scripts/python.exe -m pytest -q tests/test_align.py tests/test_batch_features.py tests/test_batch_quality.py tests/test_batch_selection.py tests/test_batch_wizard.py tests/test_runner.py tests/test_batch_runner.py tests/test_lifecycle_batch.py tests/test_y_history.py tests/test_residual_monitor.py tests/test_cv_harness.py tests/test_acceptance.py tests/test_features.py
.venv/Scripts/python.exe -m pytest -q -s docs/audits/continuous_vm_audit_probes.py
```

### 6.2 獨立複審對帳

依專案 AGENTS.md，兩個未接觸主分析推理的獨立視角，分別從統計／驗證與部署／工程流程讀原始碼，要求「重推、不信任既有結論、audit-the-audit」。以下是對帳後保留及更正的判斷。

**我漏的：**

- UI 驗收與 UI 回放均關閉 FWER，但 headless runner 預設開啟；若未鎖定同一策略就接線，將改變所驗收的行為。`score` 的 FWER 例外也可能不顯示降級。
- 原部署驗收後會 refit 全 golden；保存模型與被驗收模型不是同一 artifact。
- 原 G1/事件閉環零件均已存在；真正需補的是 continuous 串接、當時版本、晚到 Y 及歷史事件去重。
- CV+ 的理論下界不能直接照現有 docstring；原始論文對有限 K 另有修正。
- 二次複審補出：回放可能跳過計算窗；九步轉換的資料來源／規格未與模型綁定；batch G1 把歷史曾告警拿來判本批；單線 active 前就應具備版本回退。

**我審錯／應收回的候選判斷：**

- 不採「沒有時間對齊／G1／G3／headless runner／CV harness／AR 白化」；皆已有實作。
- 不採「TEP batch 端到端完全未跑」：目前已有 `tep_fleet` 的管線可達性與九步整合測試，本次也通過。它們主要驗數量、欄位及可執行性，**仍不足以證明 TEP 上的預測精度、提前量與誤報目標**。[整合測試](<D:/奇美/PIMS資料分析/tests/test_batch_wizard.py:58>)。
- 不採「前端只有 mock」或「沒有工程師處置流程」；後端接線、ACK／結案確實存在。
- 不採「CV+ quantile 一定有錯」：小樣本無法產生所需有限分位數時，程式會停用；可用範圍內的秩公式與原文一致。須修正的是 coverage 聲稱與適用條件。
- 收回初稿容易造成的「目前 UI 驗收與 UI 線上模式不同」印象：已核實 UI 兩者均關閉 FWER，差異是直接採用 headless 預設值時的整合風險。
- 不把初次沙箱無法啟動 Python 當成專案環境損壞；經核准在沙箱外執行後測試可正常完成。

### 6.3 文獻與文件誠信的明確修正

`literature_crossref.md` 是引用清單的權威；但書目／DOI 查證不等於程式採用的每一條定理均正確。此次沿用已收錄的 Barber 等論文，重新閱讀作者原稿：**Theorem 4 對等大 K-fold CV+ 的下界是**

\[
1-2\alpha-\min\left\{\frac{2(1-1/K)}{n/K+1},\frac{1-K/n}{K+1}\right\},
\]

而非所有 K 一律為 `1−2α`；K=n 的 jackknife+ 才消除此修正。原文也要求交換性及相應的演算法／分折條件；連續漂移資料不能無條件套用。程式固定 `coverage_floor=1−2α` 的標示應列修正候選，不據此判定實際覆蓋已達保證。[作者稿，第 9 頁 Theorem 4](https://stat.cmu.edu/~ryantibs/papers/jackknife.pdf)、[現行程式](<D:/奇美/PIMS資料分析/src/health_index/detectors/conformal_cv.py:48>)。此處未直接改動 crossref 或 production code。

其他待統一處包括：README／AGENTS 的「健康低分」敘述與 code 的 `HI=1 為健康` 方向衝突；舊文件仍有 machine_id／G3／runner 未實作的註記；「五維鏈全部串連」容易誤導為 HI 融合全部五層；`formal AD` 只表示已有定義與函式，不能表示其化工適用域已通過現場驗收。建議以模組／產品呼叫鏈／效果驗收三層分開記錄狀態。

### 6.4 主要來源

| 類型 | 可追溯來源 | 本文用途 |
|---|---|---|
| 開發狀態 | [2026-07-21 devlog](<D:/奇美/PIMS資料分析/docs/devlog/2026-07-21.md>)、[2026-07-17 devlog](<D:/奇美/PIMS資料分析/docs/devlog/2026-07-17.md>)、[2026-07-03 devlog](<D:/奇美/PIMS資料分析/docs/devlog/2026-07-03.md>) | 已做事項、暫緩事項與歷史驗證邊界 |
| 架構設計 | [batch-AVM 設計](<D:/奇美/PIMS資料分析/docs/design/batch_avm_design.md>)、[連續製程分段資料](<D:/奇美/PIMS資料分析/docs/research/continuous_process_segmentation.md>) | 原始問題定義；不把當時的設計／文獻摘要當現行 code |
| 文獻權威清單 | [literature_crossref.md](<D:/奇美/PIMS資料分析/docs/literature_crossref.md>) | 限定對外引用的文獻身分 |
| AVM 原始研究 | Cheng, F.-T., Huang, H.-C., Kao, C.-A. (2012), *Developing an Automatic Virtual Metrology System*, IEEE T-ASE 9(1):181–188，DOI 10.1109/TASE.2011.2169405；[成大原始研究紀錄](https://researchoutput.ncku.edu.tw/en/publications/developing-an-automatic-virtual-metrology-system/) | 確認 AVM 原始目的與原部署場景；IEEE 頁需互動驗證，未聲稱讀到 IEEE 全文 |
| 化工 soft sensor | Kadlec, P., Gabrys, B., Strandt, S. (2009), *Data-driven Soft Sensors in the Process Industry*, C&CE 33(4):795–814，DOI 10.1016/j.compchemeng.2008.12.012；[出版社頁](https://www.sciencedirect.com/science/article/pii/S0098135409000076) | 建模與維護脈絡；本次可得為摘要／預覽，非全文逐段審核 |
| 預測區間理論 | Barber, R. F., Candès, E. J., Ramdas, A., Tibshirani, R. J. (2021), *Predictive inference with the jackknife+*, Ann. Statist. 49(1):486–507，DOI 10.1214/20-AOS1965；[作者原稿](https://stat.cmu.edu/~ryantibs/papers/jackknife.pdf) | 有限 K 下界、交換性與分位數條件；定位依作者稿頁碼／定理號 |
| 實作與重現 | 各段就近連結的 source/test 行；[六個限制案例](<D:/奇美/PIMS資料分析/docs/audits/continuous_vm_audit_probes.py>) | 架構事實與確定性案例，而非只信 devlog |

本報告沒有宣稱原始 AVM 文獻證明了本專案的化工效果，也沒有將合成漂移或 TEP 的模擬／注入情境當成真實產線物理失效。上線成效仍以鎖定模型、正確時間語義及真實資料的回放／shadow 驗收為準。
