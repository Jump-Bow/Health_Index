# Health_Index — 泛化製程健康度 / 隱性飄移偵測

> **中文導覽：從這裡開始 → [文件導覽](文件導覽.md)**（依「我想……」找文件、英文資料夾的中文對照）。
> 常用：[操作手順](docs/operator_manual.html)｜[限制網路內試用指南](docs/guides/restricted_network_trial.md)｜[現場與 IT 需求詢問單](docs/guides/site_questionnaire.md)｜[使用者選擇紀錄](docs/design/user_choices.md)｜[目前進度](docs/handoff/checkpoint.md)

取成大鄭芳田教授 **AVM（自動虛擬量測）精神**，做一個**泛化於任意多變量連續製程 + 軟量測**的健康度／
隱性飄移偵測器：同一條產線跑產品 A → 換線 B/C 或維修 → 回頭跑 A 時，偵測 **A 有沒有隱性飄移**
（每個感測器都還在單變數規格內、但多變量關係或 X→Y 映射已偏移，單變數 SPC 抓不到），且**早於單變數 SPC**。

產品核心＝**多產線健康儀表板**（點產線→即時記錄／告警歷史／模型資訊；告警下鑽到偏移的 X 參數或 Y 量測）；三目標 G1 純 Y-vs-歷史漂移／G2 Y 漂移→X 歸因／G3 Ŷ 越適用域→X 歸因，各以 SMTP 通知收尾（串接暫緩）。

**偵測為確定性數學**（PCA T²/SPE、MCD、Wasserstein、DTW、conformal），runtime 不呼叫 LLM。

---

## 安裝

專案宣告支援 Python 3.10 以上（以 `pyproject.toml` 為準）。Windows PowerShell 首次安裝：

```powershell
Set-Location 'D:\奇美\PIMS資料分析'
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[api,dev]'
```

已有可用 `.venv` 時不必重建。以下直接使用虛擬環境的 Python，不需要另外啟用環境。

## 30 秒上手：把一張表跑出健康度

```python
import pandas as pd
from health_index.adapters.dataframe import from_frame
from health_index.health import HealthIndex

ds, gt = from_frame(df, x_columns=["t1", "f1", "p1"], golden="auto")  # 任意表→統一契約；自動挑乾淨基準
Xg = ds.frame.loc[gt.golden_mask, list(gt.x_columns)].to_numpy()
hi = HealthIndex().fit(Xg)            # 在 golden 上 fit 並凍結（像建迴歸/異常偵測基準）
print(hi.health_index(X_new))         # 0–1 健康度（1=健康）
print(hi.is_alarm(X_new), hi.fwer_alarm(X_new))   # H8 雙軌 / AC-6 嚴格 FWER
```

## 啟動介面與頁面入口（2026-09-22 任務分區改版）

```powershell
Set-Location 'D:\奇美\PIMS資料分析'
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe .\frontend\demo_app.py
```

注意檔名是 `frontend\demo_app.py`（底線在檔名中），不是 `frontend\demo\_app.py`。也可在專案根目錄執行 `.\.venv\Scripts\python.exe -m frontend.demo_app`。直接執行與模組啟動均支援 `PYTHONPATH='src'`。

瀏覽器開啟 **http://127.0.0.1:8051**。啟動檔與連接埠不變；不必另外啟動 FastAPI。新版首頁仍是製程監控，導覽分成五個工作區，依工作目的進入，不必依序全部完成。

| 工作區 | 什麼時候用 | 操作路徑 |
|---|---|---|
| 日常：製程監控 | 找出需要確認的製程 | 選製程 → 核對資料時間與趨勢 → 查看異常證據與完整趨勢 |
| 日常：告警待辦 | 認領與追蹤尚未處理的事件 | 核對事件 → 查看證據 → 填姓名／工號認領 → 記錄並關案 |
| 工程：監控設定 | 首次建立或維護連續監控基準 | 新增監控製程；已有製程從原列建立／重建基準、查看版本與驗收紀錄 |
| 工程：資料管理 | 換資料、試建基準、驗證與選擇使用版本 | 匯入 → 原模型檢查／候選 → 工程驗證 → 預覽後套用或回退首頁離線版本 |
| 工程：歷史分析 | 研究每批品質預測或時段差異 | 訓練批次品質模型／開始時段差異比較；已保存報告在同區回看 |

**一線操作先讀 [HTML 操作手順](docs/operator_manual.html)**，也可從頁面側欄「操作手順」開啟；可離線閱讀與列印。首頁不再同時攤開各種建模入口，管理、移除與還原集中在「監控設定」。既有模型與事件仍沿用原資料目錄。

**第一次要有可監看的製程：監控設定 → 新增監控製程 → 完成五步連續基準設定。** 已有待建模名冊時從原列「建立監控基準」繼續。只整理名冊可用「只登記製程，稍後建模」。離開設定去看其他頁後，可用「繼續上次的基準設定」返回原進度；查看另一條製程不會替原草稿完成建模。

**批次分析最快體驗：歷史分析 → 訓練批次品質模型 → 用示範資料體驗訓練 → 保存分析並完成。** 保存後回歷史分析並選中報告，不會加入製程監控名冊。自行設定可先看時間曲線、分別確認穩態／品質、填依據，再建立並驗證；進階九步保留逐批選取與調參。第七步會顯示建模結果，第九步按保存才完成。

批次示範及完整測試套件需要先準備 TEP 資料；GitHub 不包含 `data/`。請從 [MMFDD-TEP 原始資料倉庫](https://github.com/Lichen0102/Multi-mode-Fault-Diagnosis-Datasets-with-TE-process) 的 `M1/m1d00.mat`、`M2/m2d00.mat`、`M3/m3d00.mat` 下載原始檔，放到本專案 `data/tep/`，保留檔名。`verify_optional_data.py` 不下載 TEP；缺少上述檔案時，部分批次測試會直接失敗，不會全部自動跳過。詳細步驟見 [資料準備](docs/guides/deploy_guide.md#tep-示範與完整測試的前置資料)。

**換另一份檔案：資料管理 → 加入資料 → 保存資料版本 → 用既有模型檢查。** 需要新基準才建立候選；要讓首頁使用新資料或模型，切換 **「驗證與使用版本」** → 選資料與模型 → 執行工程驗證 → 預覽 → 填理由並確認套用。可回退到已保存版本；首頁與產線圖讀同一份固定結果。只評連續 X、僅離線回播，不新增正式告警；Y／Ŷ、真實效能驗收、批次重用與現場接流仍未完成。原檔、快照、模型、驗證及綁定保存在 `data/workspace`（可由 `HEALTH_INDEX_DATA_DIR` 指定）；Excel 需 `.[api]`。詳見 [資料管理手順](docs/guides/deploy_guide.md#262-工程驗證啟用與回退離線回播)。

目前仍是**歷史資料／模擬模式**，尚未接入現場持續採集。畫面刷新不代表現場資料流入。批次模型及報告位於模型目錄下 `batch_analyses`，與現役連續模型分開；完成分析不等於驗證通過或發布現場。

更新程式後，在原啟動終端按 `Ctrl+C`，重新執行啟動指令，再重新整理瀏覽器（必要時 `Ctrl+F5`）。目前 `debug=False`，不會自動載入程式修改。頁內切換會保留表單進度，但重新整理或服務重啟不保證恢復未保存工作。

完整手順見 [部署使用指南](docs/guides/deploy_guide.md)。本次分區理由及驗證邊界見 [前端設計指南](docs/design/frontend_design_guide.md)。

---

## 判斷鏈（MECE，第一性原理）

```
L1 DQI_x 資料效度閘 → L2 T²/SPE 多變量域相似度 → L3 軟測量 Ŷ + 可信度
→ L4 campaign Wasserstein/KL 分佈漂移 →（批次）L5 DTW → Health Index 0–1 + 告警旗標
```
重點監看「非 A campaign 或維修後第一段 A」的 re-entry 期。資料基準：連續＝**TEP**、批次＝**penicillin/IndPenSim**。

## 文件地圖（依用途）

**從 [文件總覽](docs/README.md) 或 [離線全文搜尋／原文預覽](docs/index.html) 開始。** 文件已按操作、設計、計畫、研究、審查及日誌分組；歷史紀錄有範圍標示。

| 我想… | 看這份 |
|---|---|
| 一線看盤、處理告警、分清各入口 | [HTML 操作手順](docs/operator_manual.html) |
| 用交付系統（建模→模擬→告警→驗收）| [docs/guides/deploy_guide.md](docs/guides/deploy_guide.md) |
| 懂交付計畫與架構決策、已知限制 | [docs/plans/deployment_plan.md](docs/plans/deployment_plan.md) |
| 懂泛化路線圖與缺口分桶 | [docs/plans/generalization_roadmap.md](docs/plans/generalization_roadmap.md) |
| 懂各指標定義（含對 AVM 偏離留痕）| [docs/research/avm_metrics_definitions.md](docs/research/avm_metrics_definitions.md) |
| 查文獻（半導體↔化工，逐筆查證，唯一真相）| [docs/literature_crossref.md](docs/literature_crossref.md) |
| 懂某設計為何「不做」（負面決策）| [門檻校準決策](docs/design/decision_threshold_calibration.md) |
| 懂 batch-AVM 新路徑（Golden 兩關卡／X*=[param×stat]／小n CP／隱性 Y 漂移）| [docs/design/batch_avm_design.md](docs/design/batch_avm_design.md) |
| 每日進度 | `docs/devlog/YYYY-MM-DD.md` |
| 專案規範 | [CLAUDE.md](CLAUDE.md) |

## 開發

```powershell
.\.venv\Scripts\python.exe -m pytest -q     # 在專案根目錄執行；部分外部資料缺少時會 skip
```

外部資料缺失時，可用 `tools/verify_optional_data.py` 取得官方 UCI 測試資料；加 `--indpensim` 另下載約 695 MB 的完整官方 ZIP（解壓 CSV 約 2.57 GB）。工具會保存来源與摘要，不以合成片段代替正式測試資料。本機本次驗證已補齊資料；跨機器重跑仍須先準備資料與依賴。

完整操作、下載、恢復及容量測試的結果與範圍見 [2026-09-24 驗證紀錄](docs/devlog/2026-09-24.md)；可重跑的隔離工具為 `tools/verify_workspace_operations.py`、`tools/verify_workspace_load.py`。請勿將工程測試通過視為真實製程告警效能已驗收。

規範：綠燈才 commit（測試/型別/health 過、訊息帶 `[verified]`）；承載性改動派 ≥2 獨立紅隊複審；
不造假（查不到標 NOT FOUND）。偵測器與 `interface.py` 契約為骨架、保持穩定；只動領域層。

## 成功判準（DoD）
1. golden 期間維持低分（健康，不誤報）。
2. 對「每變數在規格內」的隱性多變量飄移，**早於單變數 SPC** 升高。
3. 區分「乾淨換線後 A 正常回歸」vs「A 回歸但殘留飄移」。

## 已知邊界（誠實標，Rule 12）
- 弱隱性飄移（極弱 / 真實自相關 covert drift）window 級偵測力低，倚賴 FWER + full-segment + 持久化。
- 非平穩 golden 會抬高誤報率（acceptance 報告會 surface）；golden 須選平穩代表性段。
- PI 介接為 stub（`deploy/sources.py::PISource`，NOT VERIFIED）；本機以公開資料集模擬。
