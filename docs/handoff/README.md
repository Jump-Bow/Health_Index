# 交接說明：P0／P1／P2 修改計畫與進度（給接手的開發者或 Codex）

本資料夾讓接手者**不靠先前的對話**就能照計畫繼續改程式與測試。內容：

| 檔案 | 內容 |
|---|---|
| `README.md`（本檔） | 目前進度、剩下的批次順序、每批的做法與驗收、資料安全規則 |
| `decisions_log.md` | 專案負責人（使用者）所有裁決的原始紀錄，**優先於任何設計文件中不同的地方** |
| `review_report.txt` | 2026-10-06 審查報告（純文字版）；P0／P1／P2 編號、D1–D7 裁決題的出處 |
| `batch_protocol.md` | 每一批的標準流程（先寫測試→實作→全套測試→型別比對→變異驗證→獨立複審→日誌→commit） |
| `designs/` | 各項定稿設計（含紅隊處理表）；見下方「設計文件對照」 |
| `tools/` | 型別檢查基線與比對腳本、變異測試腳本範本 |

設計文件與裁決紀錄裡出現的 `scratchpad\...` 路徑，是當初在對話暫存區的位置；對應到本資料夾的檔案見下表。

## 1. 分支與已完成的工作

- 工作分支：`fix/p0-2026-10`（從 codex 新版 `a183377` 開出）。**尚未上傳（push）**，使用者指示「先不上傳」；要上傳時先問使用者推到哪個遠端（`jumpbow` 或 `origin`）。
- 已完成並 commit（舊→新）：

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

每一批做了什麼、怎麼驗證、已知限制，寫在 `docs/devlog/2026-10-07.md`～`2026-10-10.md`。

## 2. 剩下的批次（依序；每批獨立 commit）

狀態欄：⬜ 未開始、🟨 進行中、✅ 完成（接手者每完成一批就更新本表與 devlog）。

### 2.1 P1 剩餘

| 順序 | 批 | 範圍（細節見設計文件章節） | 設計 | 狀態 |
|---|---|---|---|---|
| 1 | UI-F0 | 資料流待辦「查看異常證據」改讀待辦已存欄位與資料流本身資料，不用登錄資料集重算 | uiflow §9 F0、§8.1 | ⬜ |
| 2 | UI-G1 | 全站共用：計算中鎖定規則、目前使用者（頁首填一次、30 分鐘閒置清除；日後改 Windows AD）、危險動作紅色＋名義、做完一步自動捲動 | uiflow §1.1–§1.4、§9 G1 | ⬜ |
| 3 | UI-G2 | P0／P1 畫面殘留（V1–V3、V6–V11、V16） | uiflow §5、§9 G2 | ⬜ |
| 4 | P1-6 A2 | 換線回來：畫面（產線明細、證據時間線）、CSV、移除 region | reentry §10 A2 | ⬜ |
| 5 | P1-6 C1 | 首頁「換線回來觀察中」（static 線） | reentry §10 C1 | ⬜ |
| 6 | UI-G3 | 首頁依嚴重度與未結件數排序；建模失敗不留空殼產線 | uiflow §4、§9 G3 | ⬜ |
| 7 | P1-6 D | 舊畫面 :8050 退場（:8000 示範服務保留並標明僅示範）、文件 | reentry §7、§10 D | ⬜ |
| 8 | P1-6 A3 | 換線回來區塊的待辦欄 | reentry §10 A3 | ⬜ |
| 9 | UI-L1 | 產線明細與異常證據合併成一頁 | uiflow §2.2–§2.5、§2.8 | ⬜ |
| 10 | UI-L2 | 網址與分頁（dcc.Location、上一頁、可分享連結） | uiflow §2.6 | ⬜ |
| 11 | UI-L3 | 從待辦一步到儀表（偏高偏低、偏多少、單一儀表趨勢） | uiflow §3 | ⬜ |
| 12 | UI-L4 | 版本時間軸（v 與 r 同一條）與步驟條 | uiflow §2.7 | ⬜ |
| 13 | UI-G4 | 重選與下一步 | uiflow §6 | ⬜ |
| 14 | P1-6 B | 監控寫入回歸段原因、待辦加註 | reentry §10 B | ⬜ |
| 15 | P1-6 C2 | 首頁觀察中（資料流線） | reentry §10 C2 | ⬜ |
| 16 | UI-G5a | 用語（英文與研究用語換白話；先盤點被程式比對、已存檔的字串） | uiflow §1.5 | ⬜ |
| 17 | UI-G5b | 用語中文統一（監控對象一律叫「產線」——使用者裁決 Q3） | uiflow §1.5 | ⬜ |
| 18 | UI-W | 8 個操作任務瀏覽器聯合走查，逐任務實數重算重選與死路 | uiflow §8.10 | ⬜ |
| 19 | 清理 | 移除舊路徑（with_timeline=True、realtime_figure、"results" 舊名等） | uiflow §9 清理 | ⬜ |
| 20 | T7 | 「兩段比較」能讀自家資料版本、從產線頁帶入這條線（使用者裁決 Q2：緊接著做） | uiflow §0／Q2 | ⬜ |

### 2.2 P2

見 `designs/p2/design_final.md` 的「實作批次與順序」表（設計完成後補入本節）。

### 2.3 P2 之後（尚未設計）

- 通知信實際寄送（SMTP；設計上一直暫緩，P2-6 只做內容與預覽）。
- 11 月後「目前使用者」改從 Windows AD 讀取（UI-G1 已把姓名來源集中在一處）。
- IT 回覆 API 規格後擴充（長表、PI Web API streamsets、品質旗標、分頁限流、Kerberos）——見 monitor 設計 §15 Q-M4。
- 用工廠真實資料重新校正所有暫定值（停機門檻 30 分鐘、建議值 4 倍、加強檢查門檻 8 段、每段 2 秒、誤報 5%、疑似換檔 5% 等）。
- 正式上線前改用完整 64 項需求驗收（審查報告 D5）。
- 程式衛生（審查報告附錄 A2）：既有 116 個型別錯誤、死碼、示範 API 不讀 HEALTH_INDEX_*。
- 最後：比照 P0 的「最終驗收」，請獨立檢查者把報告原問題逐一以修改前後對照，並在畫面走過 8 個任務；更新操作手冊；問使用者是否上傳。

## 3. 每批怎麼做

照 `batch_protocol.md`。重點：

1. 先讀 `decisions_log.md`（裁決優先於設計）與該批的設計章節。
2. **先寫測試**（每條 docstring 寫 WHY；拿掉功能要會紅），確認紅，再實作（Rule 9）。
3. `pytest tests/` 全綠；型別比對淨新增 0。
4. 在程式複本做變異測試，確認新測試抓得到錯（注意 pythonpath 陷阱，見 batch_protocol）。
5. commit 前做 ≥2 個視角的獨立複審（專案 CLAUDE.md「審核獨立性」）。
6. 寫 devlog（`docs/devlog/YYYY-MM-DD.md`＋README 條目），更新本檔狀態表，再 commit。commit 訊息用中文、寫清楚做了什麼與驗證；**不加 [verified]**（專案型別關卡基線本身不是綠的）。
7. 設計沒涵蓋、需要取捨的事，**停下來問使用者**（白話、附選項與建議），不要自行決定。

## 4. 資料安全（一定要遵守）

- 不得修改使用者資料：`data/workspace/`（目前 `catalog.sqlite3` 的 sha256 應為 `af899543cf1631d27ab7b55e4e46519ed3f3ed79819f6440d494c64e0f808f6e`）、`data/models/`（目前不存在）、`%TEMP%\health_index_demo_models`、`C:\Users\Asus\.health_index\`（使用者舊資料，第一次開新版前要照 `docs/guides/deploy_guide.md` §2.5a 用 import-legacy 搬）。
- `tests/conftest.py` 只保護 `tests/` 底下的測試。**任何其他會 import `frontend.demo_app` 或建立工作區的腳本**，一定要先把 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 設到自己的暫存目錄並 assert。
- 不得建立指向 repo `data/` 的連結（junction／symlink）；要用示範資料就複製唯讀副本。
- 啟動測試用的伺服器要用指定 port，結束時**只停自己的 PID**（這台電腦還跑著使用者其他的服務，例如 `D:\專案\股票資料` 的 MCP 伺服器）。
- 偵測器數學（`src/health_index/detectors/`、`health.py`）與 benchmark 判定不改；要改先問使用者。

## 5. 使用者偏好

- 跟使用者說明時一律**白話**、附理由，不用術語（例如 FWER 說「加強檢查」、golden 說「正常基準段」）。
- 需要使用者決定的事用選項呈現並附建議。
- 不上傳（push），除非使用者要求。
