# 交接說明：P0／P1／P2 修改計畫與進度（給接手的開發者或 Codex）

本資料夾讓接手者**不靠先前的對話**就能照計畫繼續改程式與測試。Claude 與 Codex 輪流接手時，**兩邊都只更新這裡的同一套檔案**（見 §0.3），這就是兩邊同步的方式。

## 0. Codex（或任何接手者）從這裡開始

### 0.1 第一步：看「目前停在哪裡」

1. 開 `checkpoint.md`：最後一次更新時的分支、最新 commit、正在做哪一批、工作樹有沒有未存檔的改動（有的話 patch 放在哪裡）。
2. `git log --oneline -5` 核對最新 commit 是否與 `checkpoint.md` 一致；不一致就以 git 為準，並先在 `progress_log.md` 補記差異。
3. 確認使用者資料沒被動過（§4 的 sha256）。

### 0.2 第二步：接著做下一批

- 下一批＝§2 狀態表中**第一個 ⬜ 且「等裁決」欄已有答案**的批次。
- 讀 `decisions_log.md`（使用者裁決，優先於設計）→ `next_batches.md` 該批的範圍與驗收（P1 剩餘各批；Claude 交給實作者的同一份指示）→ 該批的設計章節 → 照 `batch_protocol.md` 做。
- 「等裁決」欄還沒有答案的批（P2 的 U1–U11 等，見 `pending_decisions.md`）：**先問使用者**，不要照建議自行決定；可以先做不等裁決的批。
- 設計寫「需要另一輪設計」的情況：停下回報使用者，不要自行展開。

### 0.3 每做完一批（兩邊同步的規則）

1. 照 `batch_protocol.md` 驗證後 commit（每批獨立 commit）。
2. 更新本檔 §2 狀態表（⬜→✅，填 commit）。
3. 在 `progress_log.md` 最上面加一列：日期、誰（Claude／Codex）、批次、commit、測試數、備註。
4. 改寫 `checkpoint.md`（目前停在哪裡、下一批是什麼）。
5. 寫 `docs/devlog/YYYY-MM-DD.md` 一節（做了什麼／驗證／已知限制，照實寫）。
6. 2～4 可以和該批程式放在同一個 commit，或緊接著一個 `docs(handoff)` commit。
7. **問了使用者新的選擇、或使用者改了某個選擇**：同時更新 `decisions_log.md` 與獨立的選擇紀錄 `docs/design/user_choices.md`（總表＋各題詳細；寫明在哪裡生效、想改時怎麼做、難易度）。

### 0.4 用量快用完時（Claude 端規則；Codex 也建議照做）

- 每批開始前先看用量；**本週用量達 95% 時不再開新批**，把 `checkpoint.md` 寫成當下狀態：
  - 正在做的批次、已做到哪一步（測試寫了沒、實作到哪、驗證結果）。
  - 工作樹若有未完成的改動：`git diff > docs/handoff/wip/<批次>.patch`（新檔另列），連同 `checkpoint.md` 一起 commit（只 commit 文件與 patch，不 commit 半成品程式）。
- 接手者看到 `wip/*.patch` 時：先讀 `checkpoint.md` 判斷要套用 patch 繼續，還是從頭重做該批。
- **達 95% 後 Claude 改寫「實作規格」**（使用者 2026-10-11 指示）：不再實作，改為替剩下的批次逐批寫 `specs/<批次>.md`——要改哪些檔案與函式、新的函式簽名與資料流、畫面元件 id 與 callback 的輸入輸出、畫面文字原文、資料格式是否相容、每條測試的情境／斷言／WHY／變異目標、既有測試要改的期望值、行為驗證步驟、不確定處。每份規格都以當時最新 commit 的程式為準，並經獨立檢查者審過「照這份做會不會做出不同架構」。寫完一份就 commit 一份，用完前寫到哪裡記在 `checkpoint.md`。
- **接手者（Codex）的規則**：`specs/` 裡有該批規格時**照規格做**，規格與設計文件不同處以規格為準（規格是對著現在的程式寫的）；照規格做不下去（程式已變、規格有誤、遇到規格標 NOT VERIFIED 的前提不成立）就停下，在 `progress_log.md` 記下原因並問使用者，不要自行換做法。沒有規格的批次照 `next_batches.md`＋設計章節做，動工前先補一份規格。

## 1. 本資料夾的檔案

| 檔案 | 內容 |
|---|---|
| `README.md`（本檔） | 起點、批次狀態表、每批做法摘要、資料安全、使用者偏好 |
| `checkpoint.md` | **目前停在哪裡**（每批結束與用量達 95% 時更新） |
| `specs/` | 各批**實作規格**（Claude 用量達 95% 後撰寫；有規格的批次照規格做，見 §0.4） |
| `progress_log.md` | Claude／Codex 共用的進度紀錄（每批一列，新的在上） |
| `pending_decisions.md` | 還在等使用者決定的事（P2 的 U1–U11、外部資訊），附選項與建議 |
| `post_p2_plan.md` | P2 之後的路線圖（尚未設計的項目、需要的輸入、建議順序） |
| `decisions_log.md` | 使用者所有裁決的原始紀錄，**優先於任何設計文件中不同的地方** |
| `../design/user_choices.md` | **使用者選擇紀錄（獨立文件）**：問過使用者的每個選擇——選項、使用者的選擇與原話、在哪裡生效、想改時怎麼做、改起來多難；另附 Claude 自行判斷的項目與暫定數值 |
| `review_report.txt` | 2026-10-06 審查報告（純文字）；P0／P1／P2 編號、D1–D7 的出處 |
| `next_batches.md` | P1 剩餘各批的範圍、驗收測試編號與行為驗證說明（Claude 每批交給實作者的同一份指示） |
| `batch_protocol.md` | 每批標準流程（先寫測試→實作→全套測試→型別比對→變異驗證→獨立複審→日誌→commit） |
| `designs/` | 各項定稿設計（含紅隊處理表）；P2 另附實驗腳本 `designs/p2/experiments/`；`designs/p1/uiflow_design_final.md` 文中提到的 `design_A.md`／`design_B.md` 是 `designs/p1/uiflow_design_A.md`／`uiflow_design_B.md` |
| `tools/` | 型別檢查基線與比對腳本、變異測試範例 |

設計文件與裁決紀錄裡出現的 `scratchpad\...` 路徑，是當初在對話暫存區的位置；對應關係：`scratchpad\p0\step*\design_final.md`→`designs/p0/`，`scratchpad\p1\stopgap|monitor|reentry|uiflow\...`→`designs/p1/`，`scratchpad\p2design\...`→`designs/p2/`（`design_final.md` 為第二版定稿；`draft_*` 為原稿），`scratchpad\p0\p0_context.md`→`decisions_log.md`。

## 2. 批次狀態表

狀態：⬜ 未開始、🟨 進行中、✅ 完成。

### 2.1 已完成（舊→新）

| commit | 內容 | 設計 |
|---|---|---|
| f62ee32 | P0-1～P0-4 資料與模型不再無聲遺失或悄悄退版 | designs/p0/step1_storage.md |
| b3c2e18 | P0-8／P0-9 換產品與停機重算告警、全站同一套告警定義 | designs/p0/step2_judgement.md |
| f236ca1 | P0-5 驗收改量基準段外＋四項判斷規則設定（3a） | designs/p0/step3_acceptance_activation.md |
| 8d9bb8c | P0-7 加強檢查依基準長度自動決定（3b） | 同上 |
| f4ea66a | P0-10 資料管理驗證（3d） | 同上 |
| e5bf2d6 | P0-6 建模與啟用分開（3c） | 同上 |
| b01db3a | 3e 整段建模、段外驗收 | designs/p0/step3e_full_fit.md |
| 6e92d8e | P0-11 無效值代碼、時區下拉 | designs/p0/step4_import.md |
| 3470448 | P0 最終驗收收尾 | （devlog 2026-10-07） |
| bdb375b | P1-0 停機門檻每條線分開設定 | designs/p1/stopgap_design_final.md＋stopgap_addendum.md |
| 94430e2 | P1-M1 待辦認領／關案／重開、檔案鎖 | designs/p1/monitor_design_final.md（批次 1） |
| ffb15c1 | P1-M2 異常期間與去重 | 同上（批次 2） |
| 9b62a46 | P1-M3 自動監控入口（static／workspace） | 同上（批次 3） |
| 06a74f4 | P1-M4 用自家檔案資料建第一個模型 | 同上（批次 4） |
| d4c9d55 | P1-M4b 效能未驗證啟用 | 同上（批次 4b） |
| e8b3ee6 | P1-M5 檔案資料來源與資料流 | 同上（批次 5） |
| 468f4ff | P1-M6 資料流評分、三處一致 | 同上（批次 6） |
| f0d2ddf | P1-M7 API 資料來源 | 同上（批次 7） |
| 3ea970c | P1-6 A1 換線回來判定核心 | designs/p1/reentry_design_final3.md＋reentry_addendum.md |
| 92a666c | 交接資料第一版 | — |
| 2991f1c | P1-UI-F0 資料流待辦證據不再用別的資料重算 | designs/p1/uiflow_design_final.md §9 F0 |

每批做了什麼、怎麼驗證、已知限制，寫在 `docs/devlog/2026-10-07.md` 起的各日。

### 2.2 P1 剩餘（依序；每批獨立 commit）

| 順序 | 批 | 範圍（細節見設計章節） | 設計 | 等裁決 | 狀態 |
|---|---|---|---|---|---|
| 1 | UI-F0 | 資料流待辦「查看異常證據」改讀已存欄位 | uiflow §9 F0 | — | ✅ |
| 2 | UI-G1 | 全站共用：計算中鎖定、目前使用者（頁首填一次、30 分鐘閒置清除；11 月後改 Windows AD，來源集中一處）、危險動作紅色＋名義、自動捲動 | uiflow §1.1–§1.4、§9 G1 | 已裁決（Q1） | ✅ 2849882 |
| 3 | UI-G2 | P0／P1 畫面殘留（V1–V3、V6–V11、V16） | uiflow §5、§9 G2 | — | ✅ 22edeb2 |
| 4 | P1-6 A2 | 換線回來：畫面、CSV、移除 region | reentry §10 A2 | — | ✅ ad840fe |
| 5 | P1-6 C1 | 首頁「換線回來觀察中」（static 線） | reentry §10 C1 | — | ✅ aa03050 |
| 6 | UI-G3 | 首頁依嚴重度與未結件數排序；建模失敗不留空殼產線 | uiflow §4、§9 G3 | — | ✅ cb5b211 |
| 7 | P1-6 D | 舊畫面 :8050 退場（:8000 示範服務保留並標明僅示範）、文件 | reentry §7、§10 D | 已裁決（D7、Q-R4、Q-R6） | ✅ 319fb07 |
| 8 | P1-6 A3 | 換線回來區塊的待辦欄（併修 A2 時間未換時區） | reentry §10 A3 | — | ✅ 39d5cc8 |
| 9 | UI-L1 | 產線明細與異常證據合併成一頁 | uiflow §2.2–§2.5、§2.8 | — | ✅ 9fb2a81 |
| 10 | UI-L2 | 網址與分頁（dcc.Location、上一頁、可分享連結） | uiflow §2.6；**規格 specs/P1-UI-L2.md** | — | ✅ 71f296e |
| 11 | UI-L3 | 從待辦一步到儀表（偏高偏低、偏多少、單一儀表趨勢） | uiflow §3 | — | ✅ 171156b |
| 12 | UI-L4 | 版本時間軸（v 與 r 同一條）與步驟條 | uiflow §2.7 | — | ✅ 7cf90bc |
| 13 | UI-G4 | 重選與下一步 | uiflow §6；**規格 specs/P1-UI-G4.md** | 已裁決（G4-1 選 B：原設計的按鈕不做、另開 13a；G4-2 選 A：舊資料版本不補） | ✅ 2bb828e |
| 13a | UI-G4b | 檢查報告加「看單一時段的參數排行」（沿用產線頁的 `demo.window_detail`），解決 T4「報告看不到是哪個參數」 | **設計完成**（`designs/p1/uiflow_G4b_design.md`，2 位獨立紅隊並修訂；沒有待決題；直接照設計實作，不另寫規格） | 已裁決（G4-1 選 B） | ⬜ |
| 14 | P1-6 B | 監控寫入回歸段原因、待辦加註 | reentry §10 B；**規格 specs/P1-6-B.md** | — | 🟨 |
| 15 | P1-6 C2 | 首頁觀察中（資料流線） | reentry §10 C2 | — | ⬜ |
| 15a | P3-9-1 | 小修與舊程式清理（文件索引工具讀手寫 devlog 標題、pytest testpaths、示範 API 讀專案的 data/tep、刪死碼）——排在 G5a 前，免得死碼裡的字被盤點進用語批 | `designs/p3/P3-9_code_hygiene.md`（P3-9-1） | 已裁決（P3 照建議） | ⬜ |
| 16 | UI-G5a | 用語（英文與研究用語換白話；先盤點被程式比對、已存檔的字串） | uiflow §1.5 | — | ⬜ |
| 17 | UI-G5b | 用語中文統一（監控對象一律叫「產線」） | uiflow §1.5 | 已裁決（Q3） | ⬜ |
| 17a | 補測試與小修 | P1 留下的待補測試，加上 `_build` 少選參數時回傳值少一個（畫面報錯）、未具名提示不一致（清單見 `post_p2_plan.md`「P1 留下、尚未排批的小問題」） | post_p2_plan.md；**規格 specs/P1-17a.md** | — | ⬜ |
| 17b | P3-7-a | 拿掉化驗值的重複計算（鋼廠完整趨勢約 83→48 秒、結果逐位相同）——排在 UI-W 前 | `designs/p3/P3-7_compute_cache.md`（P3-7-a） | 已裁決（P3-7-Q2 照建議） | ⬜ |
| 18 | UI-W | 8 個操作任務瀏覽器聯合走查，逐任務實數重算重選與死路 | uiflow §8.10 | — | ⬜ |
| 19 | 清理 | 移除舊路徑（with_timeline=True、realtime_figure、"results" 舊名等） | uiflow §9 清理 | — | ⬜ |
| 20 | T7 | 「兩段比較」能讀自家資料版本、從產線頁帶入這條線 | uiflow §0／Q2 | 已裁決（Q2：緊接著做）；**尚無細部設計，動工前先補設計** | ⬜ |

### 2.3 P2（預設在 P1 剩餘全部完成後開始；細節見 `designs/p2/design_final.md` §11；**13 題已裁決：全部照建議**，見 `decisions_log.md` 2026-10-14）

| 順序 | 批 | 範圍 | 裁決（2026-10-14 使用者：P2 全部照建議） | 狀態 |
|---|---|---|---|---|
| 0 | P3-9-2 | 型別關卡轉綠（116 個型別錯誤歸零；偵測器核心 5 檔只加行尾註解；定義 health check；之後 commit 可帶 [verified]）——P1 全部做完、P2 開始前 | 已裁決（P3-9-Q1～Q3 照建議） | ⬜ |
| 1 | P2-Q1 | 預測帶圖例照實寫（覆蓋率） | — | ⬜ |
| 2 | P2-Q2 | 越域與其他產品收起預測、列出超出的參數 | 已裁決（照建議：U6） | ⬜ |
| 3 | P2-Q3 | 預測力、覆蓋率、為什麼沒有預測 | 已裁決（照建議：U5、U6、U8） | ⬜ |
| 4 | P2-Q4 | 稀疏化驗值累積比對 | 已裁決（照建議：U5） | ⬜ |
| 5 | P2-K1 | 主管數字後端（含共用待辦種類表 KIND_ZH） | 已裁決（照建議：U11） | ⬜ |
| 6 | P2-K2 | 主管數字畫面 | 已裁決（照建議：U11） | ⬜ |
| 7 | P2-N1 | 通知內容與預覽（不寄信） | 已裁決（照建議：U11） | ⬜ |
| 8 | P2-N2 | 品質待辦偏高偏低 | — | ⬜ |
| 9 | P2-G1 | 化驗值偏移檢查（G1）門檻模擬校準 | 已裁決（照建議：U1、U2） | ⬜ |
| 10 | P2-G2 | G1 接到連續製程 | 已裁決（照建議：U1、U3） | ⬜ |
| 11 | P2-G3 | G1 待辦與重新累計 | 已裁決（照建議：U3、U4） | ⬜ |
| 12 | P2-G4 | G1 誤報設定進判斷規則（U2 選 (b)，所以這批要做） | 已裁決（照建議：U2） | ⬜ |
| 13 | P2-B1 | 批次三個計算修正 | 已裁決（照建議：U9） | ⬜ |
| 14 | P2-B2 | IndPenSim＋依批號切批 | 已裁決（照建議：U10） | ⬜ |
| 15 | P2-B3 | 批次報告指名參數、產品過濾、收起 Ŷ | 已裁決（照建議：U6、U10） | ⬜ |
| 16 | P2-B4 | 批次用自家資料 | 已裁決（照建議：U8、U10） | ⬜ |
| 17 | P2-B5 | 批次結果進首頁 | 已裁決（照建議：U10） | ⬜ |
| 18 | P2-S1 | 成績單：沒用過的正常資料 | — | ⬜ |
| 19 | P2-S2 | 連續製程成績卡 | 已裁決（照建議：U11） | ⬜ |
| 20 | P2-S3 | G1 卡與 IndPenSim 卡 | 已裁決（照建議：U2） | ⬜ |
| 21 | P2-S4 | 批次 AVM 成績卡 | — | ⬜ |
| 22 | P2-S5 | 第一次完整成績單與文件 | — | ⬜ |

算力不夠時的停點與「選了非建議選項時批次怎麼變」：`designs/p2/design_final.md` §11.2、§11.3。

### 2.4 P2 之後

見 `post_p2_plan.md`。P3-1（已知事件標記）、P3-7（計算快取）、P3-9（程式衛生）、P3-10（完整 64 項驗收）**已設計完成**（`designs/p3/`），批次清單在 `post_p2_plan.md` 文末；**16 題已裁決（2026-10-14：全部照建議）**。排程：
- 提前到 P1：P3-9-1（§2.2 第 15a 列，G5a 前）、P3-7-a（第 17b 列，UI-W 前）。
- P1 與 P2 之間：P3-9-2 型別關卡轉綠（§2.3 第 0 列）。
- P2 之後：P3-1 核心 4 批（a → b1 → b2 → e）＋ **P3-1-f**（使用者 2026-10-14：產線之後用 API 串接；f 動工前補設計）、P3-7-b（含啟動時背景先算燈號）、P3-7-c。
- P3-10：-a 標準入庫、-b 證據帳工具在 P1、P2 剩最後幾批時；-c 第一次完整盤點在 P1、P2 全部完成後；-d 正式驗收與 P3-11 同一輪。缺口功能批（`designs/p3/P3-10_full_acceptance.md` §3.6.3，約 9～12 批）可以和 P1、P2 並行設計：**第一波 5 份設計完成**（`designs/p3/gap/`：R0.4.1 狀態表、R1.1.2.3 資料停送事件、R2.1.1 未監控與可建模提醒、R2.2.4 精靈接著做、R2.3.1 每週預期誤報；批次清單在 `post_p2_plan.md` 文末），排程等 `pending_decisions.md` E 節 12 題；第二波（R1.1.3.1 標籤來源、N3 環境身分、N11 逾期可見、R1.1.1.2 卡值與尖峰）待設計。
- 等外部資訊：P3-2、P3-3、P3-4、P3-5、P3-6、P3-8；以及 `pending_decisions.md` B 的三件事。

## 3. 每批怎麼做（摘要；完整見 batch_protocol.md）

1. 先讀 `decisions_log.md` 與該批設計章節；設計沒涵蓋的取捨**停下問使用者**。
2. **先寫測試**（docstring 寫 WHY；拿掉功能要會紅），確認紅，再實作（Rule 9）。
3. `pytest tests/` 全綠；型別比對淨新增 0。
4. 在程式複本做變異測試（注意 pythonpath 陷阱）。
5. commit 前 ≥2 視角獨立複審（專案 CLAUDE.md「審核獨立性」）。
6. devlog＋本檔狀態表＋progress_log＋checkpoint，再 commit；不加 [verified]（型別基線本身不是綠的）；不上傳。

## 4. 資料安全（一定要遵守）

- 不得修改使用者資料：`data/workspace/`（`catalog.sqlite3` 的 sha256 應為 `af899543cf1631d27ab7b55e4e46519ed3f3ed79819f6440d494c64e0f808f6e`）、`data/models/`（目前不存在）、`%TEMP%\health_index_demo_models`、`C:\Users\Asus\.health_index\`（使用者舊資料，第一次開新版前要照 `docs/guides/deploy_guide.md` §2.5a 用 import-legacy 搬）。
- `tests/conftest.py` 只保護 `tests/`。**任何其他會 import `frontend.demo_app` 或建立工作區的腳本**，先把 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 設到暫存目錄並 assert。
- 不得建立指向 repo `data/` 的連結（junction／symlink）；要用示範資料就複製唯讀副本。
- 測試伺服器用指定 port，結束時**只停自己的 PID**（這台電腦還跑著使用者其他服務，例如 `D:\專案\股票資料` 的 MCP 伺服器）。
- 偵測器數學（`src/health_index/detectors/`、`health.py`）與 benchmark 判定不改；P2 設計中會動到判斷數學的項目（G1 門檻、批次三個計算修正）都列為等使用者裁決。

## 5. 使用者偏好

- 跟使用者說明時一律**白話**、附理由，不用術語（例如 FWER 說「加強檢查」、golden 說「正常基準段」、G1 說「化驗值偏移檢查」）。
- 需要使用者決定的事用選項呈現並附建議；使用者沒空回覆時，記進 `pending_decisions.md`，先做不等裁決的批。
- 不上傳（push），除非使用者要求；要上傳時先問推到哪個遠端（`jumpbow` 或 `origin`）。
