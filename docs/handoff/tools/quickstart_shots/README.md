# 品質建模圖文手順：原稿、組檔腳本、圖與截圖工具

給之後**改手順的字**、**重拍截圖**的人。產出是 `docs/guides/quality_quickstart.html`（程式用 `/guides/quality_quickstart.html` 送出；左下角「操作手順」頁最上面連得到）。

- 那個 HTML 是**組出來的**：不要直接改它。改字改這裡的原稿 `quality_quickstart.src.html`，再跑組檔腳本。
- 程式只送那一個檔、現場網路不連外，所以圖用 data URI 內嵌（WebP），不引用任何外部的字型、樣式、腳本或圖；整個檔要小於 5 MB。
- 圖全部是模擬資料（`docs/handoff/tools/trial_sim/gen_lab.py` 預設種子）的實際畫面，headless Edge 照手順的步驟真的點一遍截的。
- 這一版：程式 `8a9b324`（F1：「有預測力」多一個 R² 大於 0 的條件、驗證用的批不依化驗值排除、標出幾乎是常數的預測），2026-11-15。上一版：程式 `b2e08d9`（九關更新），2026-11-11。

## 1. 檔案

| 檔 | 用途 |
|---|---|
| `quality_quickstart.src.html` | 手順原稿。圖的位置寫 `<img {{img:名稱}} alt="…">`（名稱不含編號，例如 `w2_added.marked`） |
| `build_quickstart.py` | 組檔：把佔位換成內嵌的圖，輸出 `docs/guides/quality_quickstart.html`；順便檢查不連外、小於 5 MB、看得到的字裡沒有這台電腦的路徑或使用者名稱、LF 無 BOM。只用 Python 標準庫 |
| `check_quotes.py` | 核對原稿裡「」括起來的畫面字，在 `frontend/`、`src/`（與轉檔工具）的字串常數找得到；找不到的再對截圖當下畫面上的字（`shots/manifest.json`）。只用標準庫、不 import 專案程式 |
| `shots/` | 手順用到的 33 張圖（都是有註記的 `.marked.webp`）與那一次截圖的 `manifest.json` |
| `annotations.json` | 每張圖要畫的紅框與編號圈（編號要和原稿裡那一步的編號一致） |
| `env.sh` | 其他 `.sh` 共用的路徑：`REPO`、工作資料夾 `WORK`、`PY`、`PORT` |
| `make_data.sh`、`snapshot.sh`、`run_all.sh`、`srv.sh`、`serve.py`、`stop.ps1` | 產生練習資料、複製程式快照、一行重拍、起停截圖用的伺服器 |
| `tool/shoot.mjs` | 主流程（每一步做什麼、等什麼、截哪一段） |
| `tool/cdp.mjs`、`tool/page_helpers.js`、`tool/x.mjs` | 極簡 CDP 客戶端、注入頁面的小工具、探索用的小指令 |

**不在這裡的**（都在工作資料夾 `WORK`，不進 repo）：程式快照 `code/`、練習資料 `sim/` 與 `rt/pi/`、伺服器的工作區 `rt/hi_data/`、Edge 的 `edge_profile/`、每次截的圖 `shots/`、紀錄 `logs/`。

## 2. 只改字：重組手順

```bash
# 在 repo 根目錄（Git Bash；Windows 命令提示字元把 / 換成 \ 即可）
.venv/Scripts/python.exe docs/handoff/tools/quickstart_shots/build_quickstart.py          # 寫出 docs/guides/quality_quickstart.html
.venv/Scripts/python.exe docs/handoff/tools/quickstart_shots/build_quickstart.py --check  # 只檢查、不寫檔
.venv/Scripts/python.exe docs/handoff/tools/quickstart_shots/check_quotes.py --manifest docs/handoff/tools/quickstart_shots/shots/manifest.json
```

- 組檔印出「圖 N 張…；輸出 X MB」；有問題（找不到圖、超過 5 MB、外部連結、隱私字）就不寫檔、結束碼 1。
- `check_quotes.py` 印出「程式字串找得到／只在截圖畫面字找得到／找不到」；有找不到的就回結束碼 1（下面三句是預期的）。2026-11-15 這一版（F1）：引文 339 處（238 句）：程式 221、畫面 14、找不到 3（2026-11-11 那一版：322 處、230 句，程式 214、畫面 14、找不到 2）。找不到的三句是執行時才拼起來的，人工對過：「正在處理（精靈換關不會保存，按保存鈕時才保存）…」（`frontend/demo_app.py` 頁首忙碌字的 `'正在' + 動作 + '…'` 加 `frontend/workbench.py` 的 `save_batch`）；「有一點預測力（驗證 R² r，< 0.5）」（`frontend/batch_wizard.py` 的 `VERDICT_TITLE` 加結論標題那一行 f-string，`verdict_title`）；「贏過兩個最簡單的猜法，但還不能算有預測力（驗證 R² r，≤ 0）」（同一個 `VERDICT_TITLE` 的 `level_only` 加 `verdict_title` 裡 `level_only` 那一行 f-string `驗證 R² {…}，≤ {門檻}`，門檻預設 0）。
- 不是畫面字的「」不要用（例如試點指南的章節直接寫「試點指南第 5.2 節」而不加引號）；程式改了字，手順跟著改。
- 這個檔不連到試點指南 `.md`（程式不送 `.md`，連結會壞）；提到時寫章節名。

## 3. 重拍截圖

需要：Git Bash、Node 24（內建 `fetch`／`WebSocket`，不裝套件）、電腦上已裝的 Microsoft Edge、repo 的 `.venv`。不下載任何東西；伺服器只聽 `127.0.0.1`。

```bash
cd docs/handoff/tools/quickstart_shots
export QS_WORK=/d/某處/quickstart_shots_work   # 選用；預設是系統暫存資料夾底下的 quickstart_shots_work（不可以在 repo 裡面）
bash make_data.sh      # 第一次：產生練習資料並核對 sha256（5 個檔都要 OK）
bash snapshot.sh       # 把 repo 工作樹的 src/、frontend/、data/tep 複製成 WORK/code（換程式後都要重跑）
bash run_all.sh        # 清空 WORK/rt/hi_data → 起伺服器（8921）→ 走流程截圖 → 停伺服器、關 Edge
```

- 跑一次約 4 分半（開發機；2026-11-11 用這個資料夾的腳本跑兩次：34 張、0 錯誤、273 秒與 270 秒；2026-11-15 在 F1 的程式上跑一次：34 張、0 錯誤、274 秒，`QS_WORK` 指到撰寫者自己的暫存夾、`PORT=8942`；兩次的練習資料 5 個檔的 sha256 都和參考值相同）。結果在 `WORK/shots/`：`NN_名稱.webp`（原樣）、`NN_名稱.marked.webp`（有註記）、`manifest.json`（每張做了什麼、等了幾秒、畫面上的關鍵句子、隱私檢查、註記找不找得到）。
- 中斷時：`manifest.json` 的 `ok` 是 `false`、`errors` 寫在哪一步等不到什麼；`WORK/shots/error_at_failure.png` 是當下的畫面；伺服器紀錄在 `WORK/logs/server.txt`。程式改了畫面的字、元件 id 或版面時，`tool/shoot.mjs` 的等待條件（`W(…)` 裡的字）或截圖範圍（`top`／`bottom`）可能要跟著改。
- 加拍的四張（停機段清單、放大再框、保存後再進第⑨關、驗證頁⑤走勢圖）失敗時只記進 `errors`，不中斷主流程。
- 拍好後把手順用到的圖換進來、重組：

```bash
source env.sh
rm -f shots/*.webp
for n in $(grep -o '{{img:[^}]*}}' quality_quickstart.src.html | sed 's/{{img:\(.*\)}}/\1/' | sort -u); do cp "$WORK"/shots/[0-9][0-9]_"$n".webp shots/; done
cp "$WORK/shots/manifest.json" shots/
"$PY" build_quickstart.py && "$PY" check_quotes.py --manifest shots/manifest.json
```

- **每一張要放進手順的圖都要自己看過**：沒有載入中、沒有空白、字清楚、編號和原稿一致；`manifest.json` 每張的 `privacy_hits` 是空的、`loading_at_capture` 沒有在算。
- 截圖用的伺服器設了 `HEALTH_INDEX_IMPORT_ROOT`（在 `WORK/rt/pi`），所以資料管理「可以讀的資料夾」那一行和照試點指南安裝的人看到的不完全一樣；手順不把那一行當重點。

### 流程中填的值（手順「練習資料」那張表；照這樣填，數字才會和圖一樣）

| 地方 | 值 |
|---|---|
| 頁首「目前使用者」 | `A01` |
| 第 1 份 | 資料夾 `…\pi\L1_2025-02\converted`（圖上換成示意路徑 `D:\HI_trial\pi\…`）；`L1 第1份`／`時間`／`Asia/Taipei`／`600`；固定機台 `L1`、固定產品 `A`、操作模式欄位 `模式` |
| 化驗值 | `L1-LAB-Y1`→`Y1`、`%`；`L1-LAB-Y2`→`Y2`、`ppm`；勾取值方式的確認 |
| 製程參數 X 與單位表 | 60 個製程點位；單位與點位描述照 `units_L1.csv`（工具用程式填，等同人工） |
| 第①關 | 產品別 `A`、料號別 `P-1` |
| 第②關 | 拖曳後起訖改成 `2025-03-05 08:00`～`2025-06-13 00:00`，加入建模區間 |
| 第⑤關 | 統計量用預設（平均、標準差）；圖上看 6 個參數 |
| 第⑥關 | 確認依據 `化驗紀錄 LAB-2025-練習`、確認人 `A01` |
| 第⑦關 | 專家：從「逐步迴歸」帶入、多勾 `L1-PIC-1301.PV 的平均`、重新評分；採用預設（推薦的逐步迴歸）建模 |
| 第⑨關 | 名稱用預設、保存人 `A01` |
| 第 2 份 | F5；`…\pi\L1_2025-06\converted`、`L1 第2份`、`600`、`L1`、`A`；勾兩個確認 |
| 驗證頁 | 資料來源 `L1 第2份`；④ 起訖 `2025-06-13 00:00`～`2025-10-21 00:00`；保存人 `A01` |

模擬資料的關鍵數字（2026-11-15 這一次，F1 的程式；和 2026-11-11 那一次相同的就不另寫）：例行化驗 124 筆、框選後可用 87 批、建模 70 批／驗證 17 批；第⑦關推薦「逐步迴歸」，推薦理由仍是「…但前後不穩定，還不能當成有預測力…」那一句（F1 新加的「各塊自己比的 R²」：全部 0.89、PCA 代表參數 0.78、逐步迴歸 0.81、專家 0.91，都大於 0，所以理由沒換成「…但各塊自己比的 R² 是…」那一句）；第⑧關「有預測力（驗證 R² 0.94，≥ 0.5）」，「模型的誤差比…」那一行下面「預測值的高低起伏是化驗值的 1.06 倍…相關 0.98…」；驗證頁「這次的資料（124 批）：有預測力（驗證 R² 0.91，≥ 0.5）」，高低起伏 0.82 倍、相關 0.97。模擬資料的驗證期沒有明顯離群的批、第⑥關也沒有排除，所以第⑥關的橘色菱形與圖例、第⑧關的「放回來一起算」「不算這幾批」在這份手順的圖上都不會出現。會不同的：保存日期與時間、資料版本選項裡的 8 碼代號。

## 4. 每張圖是手順的哪一步

編號是 2026-11-11 那一次的順序；組檔用名稱找，編號變了不影響。

| 檔 | 手順的哪一節 | 拍的是什麼 |
|---|---|---|
| `01_dm_folder_list.marked.webp` | 匯入 A | 選從本機資料夾匯入、貼資料夾、列出檔案（路徑已換成示意路徑） |
| `02_dm_meaning.marked.webp` | 匯入 B | 確認資料的意義七格 |
| `03_dm_lab.marked.webp` | 匯入 C | 取值方式的確認、化驗值欄位、化驗值設定表 |
| `04_dm_units.marked.webp` | 匯入 D | 製程參數 X、單位表 |
| `05_dm_saved.marked.webp` | 匯入 E | 合併並保存、下一步（建品質模型）、建品質模型（用化驗值） |
| `06_w1_loaded.marked.webp` | 第①關 | 產品別、料號別、載入、已載入那句、下一步 |
| `07_w2_overview.marked.webp` | 第②關 | 一進來的整段總覽 |
| `08_w2_drag.marked.webp` | 第②關 框一段 | 真的滑鼠拖曳、起訖兩格自動填入 |
| `09_w2_added.marked.webp` | 第②關 框一段 | 加入建模區間、清單、最後 2 成那句 |
| `10_w2_stops.marked.webp` | 第②關 停機段清單 | 解析度一句、停機段摘要、展開的清單 |
| `11_w2_zoom.marked.webp` | 第②關 放大再框 | 真的點放大鏡、拖曳放大最短那段停機前後 3 天、點虛線方框；工具列 Zoom、Box Select、Reset axes |
| `12_w3_params.marked.webp` | 第③關 | 參數清單（預設全勾）、下一步 |
| `13_w4_cut.marked.webp` | 第④關 | 切批、摘要、表格（翻到第 2 頁） |
| `14_w5_convert.marked.webp` | 第⑤關 | 統計量、轉換計算、圖上要看的參數、小圖與虛線 |
| `15_w6_gold.marked.webp` | 第⑥關 上半 | 分割點、化驗值走勢圖 |
| `17_w6_confirm.marked.webp` | 第⑥關 下半 | 確認依據、確認人、確認、綠字結果 |
| `18_w7_relation.marked.webp` | 第⑦關 | 計算關係表與成績、完成、關係表 |
| `19_w7_pair.marked.webp` | 第⑦關 一對一看 | 兩個下拉、只畫建模用、關係表這一列與判讀、提醒、兩張圖 |
| `20_w7_pair_table.marked.webp` | 第⑦關 一對一看（收合） | 每一批的數字表 |
| `21_w7_scores.marked.webp` | 第⑦關 成績與推薦 | 成績表、推薦句 |
| `22_w7_build.marked.webp` | 第⑦關 專家調整與建模 | 從哪一組出發、帶入、目前勾了幾個、重新評分、採用哪一組、建立模型 |
| `23_w8_validate.marked.webp` | 第⑧關 | 驗證、結論 |
| `24_w9_save.marked.webp` | 第⑨關 | 模型名稱、保存人、保存模型 |
| `25_ha_saved.marked.webp` | 第⑨關（保存後） | 已保存模型 v1、用已存模型驗證其他資料、這個模型的做法 |
| `26_w9_saved.marked.webp` | 第⑨關（收合） | 保存後再進精靈的第⑨關綠字 |
| `27_dm2_prefill.marked.webp` | 測試資料 B-1 | 第 2 份帶入設定的提醒 |
| `28_dm2_saved.marked.webp` | 測試資料 B-1 | 核對勾選、合併並保存、保存訊息 |
| `29_va_model.marked.webp` | 測試資料 B-2 | 驗證頁①選模型、這個模型的做法 |
| `30_va_data.marked.webp` | 測試資料 B-3 | 驗證頁②選資料、載入、③對應表開頭 |
| `31_va_period.marked.webp` | 測試資料 B-4 | 驗證頁④框時段、加入要驗證的時段、時段清單 |
| `32_va_result.marked.webp` | 測試資料 B-5 | 驗證頁⑤兩行結論、成績表、三張卡 |
| `33_va_chart.marked.webp` | 測試資料 B-5（收合） | 驗證頁⑤下面的走勢圖、選一批看細節 |
| `34_va_saved.marked.webp` | 測試資料 B-5 | 驗證頁⑥保存這次驗證 |

沒有放進手順的：`16_w6_check`（第⑥關檢查資料的結果表；手順用文字帶過，省檔案大小）。

## 5. 註記（annotations.json）

- 鍵＝圖名，不含編號（例如 `"w2_added"`）。每一項：`{"id": 元件 id}`、`{"text": 畫面上的字, "within": 外層 id, "tag": "button,label"}` 或 `{"selector": CSS}`；`n`＝編號圈；`kind: "circle"` 只畫編號；`note`＝紅框旁的小字；`pad`＝紅框外擴幾像素（預設 3；輸入格上面緊貼著標籤字時用 `0`，免得紅框上緣壓到標籤）；`pos`＝編號圈先試的位置（`left`｜`tl`｜`above`｜`right`｜`below`；輸入格上面有標籤字時用 `right`，免得編號圈蓋到標籤；右邊緊鄰按鈕時用 `below` 或 `tl`，免得編號圈蓋到按鈕的字）。改了註記要重拍後逐張看：編號圈不要蓋到畫面上的字。
- **改了編號，原稿裡那一步的編號（`<span class="n">1</span>`）要一起改**。
- 註記只畫在截圖當下（注入一層浮層，截完移除），不影響原樣那一張、不送東西給伺服器。只想重畫註記也要整個重跑（沒有捷徑）。

## 6. 隱私

- 截圖前把工作資料夾的路徑換成示意路徑 `D:\HI_trial\…`（只改畫面上的字），`manifest.json` 的 `masked_in_shot` 寫了每張換過的字（只有第 1 張有）。
- 每張截圖前後各做一次隱私檢查（整頁的字、輸入格的值、圖上的字）：不得出現這台電腦的使用者名稱、家目錄、暫存資料夾、工作資料夾、repo 的路徑與 repo 路徑裡的非英數資料夾名，也不得出現一般的使用者資料夾寫法；要多擋的字放環境變數 `QS_PRIVACY_EXTRA`（逗號分隔）。有就不存那張圖，寫進 `errors`。
- 組檔腳本再查一次看得到的字（不含圖）。圖本身用人看：模擬資料、代號 `A01`，沒有真實的製程數值、化驗值、點位名、日期、人名。

## 7. 已知的坑（做這套工具時踩到的，已處理）

1. CDP `Page.captureScreenshot` 的 `clip` 是文件座標；截圖前先把要截的範圍捲到視窗頂，並把視窗高度設成範圍高度。
2. 遮路徑會讓版面移動：一定要「先遮、再量範圍、再截」。
3. headless 用程式點的按鈕會畫出黑色焦點框：截圖前先 `blur`。拖曳框選後，起點那一點的 plotly 滑過提示框會留在圖上：截圖前 `H.unhoverAll()`。
4. 精靈頁尾（上一步／下一步）黏在視窗底：精靈的圖多留 92 像素給它。
5. 等畫面要看對元件：第⑤關「✓ 轉換完成」在 `bw-runcharts`；第⑥關確認結果在 `bw-eligible-summary`；第⑦關要等 `bw-sel-poll` 停下來、兩張一對一的圖畫出來。條件寫錯會白等到逾時（3 分鐘）。
6. Dash 4 的勾選清單是虛擬捲動（只畫看得到的列）：用 `dash_clientside.set_props` 設值（等同人工勾選），`manifest` 的 `note` 有寫。下拉多選、單位表也是用程式設值。
7. 拖曳框選的日期有幾小時的誤差：拖完再把兩格改成整點，之後的數字才固定。
8. 圖右上角的工具列只在滑鼠停在圖上時出現：放大再框那張用真的滑鼠點 `Zoom`、`Box Select`，截圖時滑鼠停在圖的左上角（`spec.hover`），拍完點 `Reset axes`。
9. Windows PowerShell 5.1 讀沒有 BOM 的 .ps1 用系統編碼：`stop.ps1` 只用英文。
10. 停行程只停自己的：伺服器照 `WORK/logs/server.txt` 第一行的 PID（先核對指令列是 `serve.py` 而且帶這個 `--work`）；Edge 照指令列含 `WORK/edge_profile`。
11. 驗證次數記在伺服器上：`run_all.sh` 每次先清空 `WORK/rt/hi_data`，圖上才一律是「共驗證 1 次」「模型 v1」。

## 8. 畫面本身的現象（寫手順時留意）

- 第②關一進來，圖在畫面下面，要往下捲（滑鼠滾輪轉幾下）（已知限制；截圖是整段截的，看不出來，手順有寫）。
- 第⑦關預設的一對一指標是關係表第一列（這份資料是 `L1-TI-1205.PV 的平均`）；它在模擬資料裡和進料高度相關，設計上 Y1 只由進料、反應溫度、反應壓力決定（`docs/handoff/tools/trial_sim/README.md`）。手順寫「系統排在第一的」，不要寫成「真正有關的參數」。
- 資料管理的單位表很寬，「點位描述」要左右捲才看得到；第③關的參數清單沒有限高。

## 9. 沒做到／沒驗證的（NOT VERIFIED）

- 只在開發機、headless Edge、寬 1280、縮放 100% 截過；別的寬度、別的瀏覽器、高 DPI 沒試。手順本身在 headless Edge 看過 1280 與 390 寬、點圖看原尺寸、列印（列印時自動展開全部說明，全文 48 頁；流程地圖與打勾清單各從新的一頁開始、各在一頁內；只印清單 1 頁）。
- 手順讀者在限制網路電腦上照手順產生的練習資料，是不是和圖逐位元相同：沒試（不同套件版本）。交付的程式資料夾裡有沒有 `docs/handoff/tools/trial_sim/`：沒確認。
- 現場真實資料、正式區的電腦與瀏覽器：都還沒驗證。
