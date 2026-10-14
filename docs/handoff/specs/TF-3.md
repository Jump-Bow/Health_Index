# TF-3 即時這一側不誤導：實作規格

> **狀態：已審（2 位獨立審查＋修訂，處理 16 點）**——處理表在文末 §12。修訂者在另一份暫存複本（同一個 `090d65e` 的 `src`／`frontend`／`tests`／`tools`，不含 `data/`）照修訂後的 §3.2～§3.5 重做一遍（`data_workspace.report_view` 與 6-4 沒有重做，沿用撰寫者的試作）：新測試檔 8 條在**未改的程式上 6 紅 2 綠**（綠的是 T-TF3-3、T-TF3-6，都是守現狀）；連同改過的既有測試，未改的程式上恰好 10 紅（不含 6-4）；修訂後全綠；`test_monitor_stream.py`、`test_replay_workspace.py`、`test_api_sources_ui.py`、`test_monitor_collect.py`、`test_monitor_static.py`、`test_reentry_monitor.py` 共 191 條通過；變異 M3、M4、M5、M9、M15 重跑與新增 M19–M24 全被抓到（§5.4）。下面是撰寫者原本的說明（修訂前的數字）。
>
> 撰寫者已在暫存複本（`4dae940`＋TF-2 工作樹＝`090d65e` 的 `src`／`frontend`／`tests`／`tools`，不含 `data/`）照 §3 試作一遍（修訂前的版本）：新測試 7 條在未改的程式上 6 紅 1 綠、改期望值的既有測試 4 條在未改的程式上全紅；試作後全綠；變異 M1–M18 全被抓到（§5.4）；§3.7 第 2 點的 20 個受影響測試檔在試作複本上 451 條通過、12 條略過，失敗的 12 條（`test_workspace_datasets.py` 2 條、`test_batch_onboarding.py` 10 條）在**未改的複本上同樣失敗**（缺 `data/ccpp` 等示範資料，§10-1）。**沒有**跑全套、mypy、瀏覽器（NOT VERIFIED，實作者照 §3.7、§7 做）。
>
> 照這份做就好，不必自己重新決定做法。本批**沒有設計檔**（試用優先排程新增的批），本規格就是設計；(d) 是從 `GAP-R2.1.1_not_monitored_todo.md` §3.3「燈號」第 7 點拆出來先做的。與 `trial_first_plan.md` 第 3 版建議字句不同處標了「與提案不同」與原因。
> 照做不下去（程式已變、規格有誤、NOT VERIFIED 的前提不成立）：**停下**，在 `docs/handoff/progress_log.md` 記原因並問使用者。

## 0. 依據

| 項目 | 內容 |
|---|---|
| 依據 commit | `4dae940`＋TF-2（撰寫開始時在工作樹；撰寫結束前已 commit 為 `090d65e`，HEAD `d639c34` 只改文件。撰寫者逐檔比對 `090d65e` 的 `src`／`frontend`／`tests` 與試作用的複本：**完全相同**）。TF-2 改的是精靈第①②關、匯入頁、`workbench`／`fleet` 的模型資訊、`activation` 一個字串、`candidate_workspace`／`deploy.data_workspace`／`demo`／`workspace_datasets`；本批要改的函式（`monitor` 的 `_workspace_scorer`、`_scorer_grades`、`_stream_line`、`_changes`、`_epoch_note`、`_mark_text`；`frontend/data_sources.py` 的 `_bind_row`、`_form`、`_api_form`；`demo_app._monitor_check_now`；`frontend/data_workspace.py` 的 `report_view`、`_hover_time`）**TF-2 都沒碰**（撰寫時 `git diff` 逐檔核對）。下文「檔案:行」以撰寫時的工作樹（`4dae940`＋TF-2）為準，**一律以函式名定位**。 |
| 動工時機 | 試用優先 A 第一段第 3 步（`trial_first_plan.md` §3.2 第 3 列）：TF-1（`884e788`）→ TF-2 → **TF-3** → 檢查點 1。TF-2 commit 之後動工，先做 §3.0。 |
| 設計來源 | `docs/handoff/trial_first_plan.md` 第 3 版：§2（2026-10-14 實測）、§2.1 第 4、7 件、§3.2 第 3 列 (a)～(d) 與退路、§3.5 第 4 項（同分頁更新移出）、§5 表 Q-M1 列、§6 第 3 點（含 `_scorer_grades` 現況更正、宣告產品從 `report['declaration']['product']` 取得、兩種套用線都測、會受影響的既有測試）、§6 第 7 點、§10 TF-3 列、§11 第 14 條（第三輪更正）、§12 第 7、11、25、27 條、§13 第 7、15、20 條。`docs/handoff/designs/p3/gap/GAP-R2.1.1_not_monitored_todo.md` §1.2 R2.1.1-a 列、§1.3、§3.3「燈號」第 7 點、§3.5、§6.1 TE-10、§6.5。`docs/handoff/designs/p1/uiflow_design_final.md` §1.3 危險動作表（第 67 行）。實測紀錄：`trial_first_plan.md` §2、`docs/handoff/tools/trial_sim/README.md`、試用指南 1.3 第 10、14～17 條與 6.1、6.3、撰寫者暫存區 `trial_first\today\`（伺服器紀錄只有 17a 已修的兩次錯誤，與本批無關）。 |
| 使用者裁決 | 2026-10-14（`decisions_log.md` 末段）：(1) 試用優先 A；(2) 第一段照提案（TF-3 第三個）；(3) 交付「現在＋檢查點 2」（本批的畫面改動到檢查點 2 才交到試用者手上）；(7) TF-1～TF-3 先寫小施工圖並經 2 位審查；第 3 版 §3.8 第 12、13 點（(b) 縮小、(d) 退路與觸發條件、啟用退路前先告訴使用者）；§5 表 Q-M1 列「讓您知道的變動：TF-3 commit 時一起改 `user_choices.md` 的 Q-M1 註記」。 |
| (d) 退路的觸發條件 | 第 3 版 §3.2：「TF-3 施工圖審查後估 (d) 單獨超過 1 批」或「用量到 90% 時 (d) 還沒 commit」。撰寫者估 (d) 約 0.5 批（`monitor.py` 約 28 行、新測試 5 個函式 7 條，試作已全綠；修訂只多 r0 的兩個條件與 T-TF3-6），**不觸發**；審查者若估超過 1 批，依第 3 版先告訴使用者、同意才改成指南規則。 |
| 相依批次 | 無硬依賴。**排在後面、會碰到本批的**：檢查點 1（走查第 7、10 步驗本批，§3.4）；R1.1.2.3-a 停送變灰（同改 `workbench`／首頁摘要，不碰本批函式）；R1.1.1.2-a 卡值（評分摘要加 `stuck_v1`，和本批的規則標記並存，§9）；R2.1.1-e（`_scorer_grades` 的套用線分支改用 `buildable.covered_of`，沿用本批 T-TF3-1，§8.4）；同分頁自動更新（TF-4 或 P3-7，主代理定）；UI-G5a（新字串盤點，§8.3）。 |
| 待使用者裁決 | 無（(a)、(c)、(d) 三個「施工圖擇一」由本規格擇定，§11）。D1 經 2 位審查確認在授權範圍內（第 3 版 §3.2 TF-3 (a)、§10 TF-3 列明寫交施工圖擇一；指南的「要勾確認」只是預告，`decisions_log.md` 沒有這個裁決），**不必停下來問**；交付時順口告訴使用者「畫面是紅框兩步，不是指南原寫的勾確認」（§8.3、§8.5）。 |
| 預估改動檔案 | 程式：`src/health_index/deploy/monitor.py`（常數 `APPLIED_GRADES_RULE`、`_workspace_scorer`、`_scorer_grades`、`_stream_line` 兩處、`_changes`、`_epoch_note`、`_mark_text` 各一個分支）、`frontend/data_sources.py`（常數 `BIND_WARNING`、`_bind_row`、新函式 `_start_value`、`_form`／`_api_form` 各一處預設值與說明、刪掉本批讓它沒有呼叫者的 `wb_button`）、`frontend/demo_app.py`（常數 `F5_HINT`、`_monitor_check_now` 一行）、`frontend/data_workspace.py`（`report_view` 三行、`_hover_time` docstring）。測試：新檔 `tests/test_tf3_live_side.py`（6 個測試函式、8 條）；改 4 條既有測試的期望值、2 條加斷言（§6）。文件：`docs/operator_manual.html`（3 處）、試用指南（留到檢查點 2，§8.2）、`docs/devlog/<日期>.md`、`docs/devlog/README.md`、`docs/index.html`（工具重產）、設計註記 3 份（§8.4）、`docs/design/user_choices.md`（Q-M1 一句）。交接：§8.5。**不動**：`src/health_index/detectors/`、`health.py`、`acceptance.py`、`ingest.py`、`workspace_datasets.py`（`applicable_mask`）、`sources.py`、`replay_workspace.py`、`demo.py`、`_run_view`、`_RUN_FRESH_SECONDS`、`candidate_workspace.axis_time_title` 與 `AXIS_TIME_TITLE`、`fleet._trend_x`（只呼叫）。 |

---

## 1. 目標與不做的事

**白話目標**：自動監控「即時這一側」（綁了資料來源、收新資料評分的線）是主要功能的後半段。今天實測有四件會讓試用者撞牆或被叫錯：

- **(a) 綁資料來源沒有警告**：一綁下去，產線頁就只顯示收進來的新資料、看不到綁定前那份資料（建模或檢查用的資料）的歷史，那份資料裡還沒評過的部分自動監控也不會補評，而且不能解除——試用者還沒試歷史那一半，就只能另建一條線重來。改成：第一次綁定也用現有危險動作的**紅框兩步**（先按「綁定資料來源…」展開紅框，看後果；再按紅色的「以 〔姓名〕 的名義綁定資料來源」）。產線頁「資料來源」與建模精靈第⑤關是同一張卡，一處改兩處生效。
- **(b) 按「立即檢查這條線」之後同一分頁看起來沒更新**：下方「完整趨勢與逐段證據」5 分鐘內不重算（這是既有規則）。**縮小後的做法**：綁了資料來源的線，檢查成功的回饋後面加一句「這一區 5 分鐘內不重算；要看最新結果請按 F5 重新整理。」
- **(c) 時間是 UTC**：「只收這個時間之後」的預設值寫成 `…+00:00`，資料管理檢查報告的健康度圖橫軸也是 UTC，其他地方都是台灣時間；拿報告對照現場紀錄（試用清單 C10）會差 8 小時。改成：預設值以台灣時間寫（`…+08:00`，同一個時刻），報告圖橫軸畫台灣時間、標「時間（台灣時間）」。輸入仍然要寫時差（不猜時區）。
- **(d) 套用的線叫錯人**：資料管理「套用」的線綁了資料來源後，自動監控拿那份檢查報告的模型**評所有產品**；資料一換成別的產品就被報成製程偏移。改成：**只評檢查報告宣告的產品**，其他產品的時段不評分、不開待辦——和同一條線的檢查報告一致，也和建模精靈建的線一樣。**升級前就綁好的套用線也要生效**：升級後第一輪自動換一個評分區段（epoch），首頁小字與時間線寫明「…起只評資料管理宣告的產品 A」。**回退到 r0（原登錄版本快照）的線不在此列**：它的報告是快照紀錄、本來就沒有宣告的產品，照舊用原登錄模型的口徑評（§2.4、§11 D5）。

**本批不做（留給誰）**：

| 項目 | 原因／去向 |
|---|---|
| 綁了資料來源的線，同一分頁自動更新、清掉殘留的舊證據卡與空白小圖 | 第 3 版 §3.2 第 3 列、§3.5 第 4 項：要改「5 分鐘內不重算」的條件，而 P3-7 計算快取以它為前提（T-CC11）；移出第一段，TF-4 或 P3-7（主代理定）。本批**不改** `_run_view`、`_RUN_FRESH_SECONDS`。 |
| 「勾選確認」的做法 | 本規格擇紅框兩步（§11 D1）。試用指南 1.3 第 14 條原寫「預計下一版…要勾確認才能綁」，檢查點 2 改寫（§8.2）。 |
| 「只收這個時間之後」接受沒寫時差的輸入（當成台灣時間） | 本規格擇「只改顯示」（§11 D2）：沒寫時差照舊擋下「時間要寫時差（例如 +08:00），系統不猜時區。」。 |
| 「從某個時間之後重新開始收」的時間欄（`src-rebase-at`） | 沒有預設值，placeholder 已寫「含時差，例如 …+08:00」，不改。 |
| 資料管理「② 查看已保存的資料」曲線（`dm-curve`）、候選比較圖、驗證區圖（`replay_workspace`）的 UTC 橫軸 | 第 3 版只列「檢查報告圖」（C10 拿它對現場紀錄）；其他圖仍標「資料時間（UTC；台灣時間＝UTC＋8 小時）」（有寫換算，不會誤導成沒時差）。未排批；devlog 已知限制列出，交主代理決定要不要併進 G5a 或 TF-4。手冊 03 節「圖與保存摘要用 UTC 顯示」那句照舊成立（講的是資料版本曲線）。 |
| 套用的線在跑別的產品時，首頁燈號沿用換線前的狀態（假綠燈）、「未監控」狀態、`buildable.covered_of` | R2.1.1-e（第 3 版 §3.3、§3.5 第 2 項，先寫施工圖）。本批只讓別的產品**不被評分、不開待辦**。燈號在 R2.1.1-e 之前照舊（試用指南用一句話說明，§8.2）。 |
| 升級前用套用版本評別的產品已開出的待辦 | 不動（GAP-R2.1.1 §3.5：「已開的待辦不動；改版後的新時段才照新範圍」）。 |
| 建模精靈建的線（用自己的現役模型評）、依檢查報告開待辦的那一系（D6，`replay` 系） | 評分範圍與 epoch 都不變（§11 D4；T-TF3-3 守）。 |
| 宣告的產品不在原模型自己記的適用產品裡（拿 A 的模型檢查 C 的資料、又套用） | 照宣告的產品評（和檢查報告一致，§11 D3）；要不要另外擋，屬 R2.1.1 的 covered／燈號設計，本批不加檢查。 |
| 第⑤關與產線頁的其他文字（「之後的新資料從哪裡來？（可以之後再到產線頁設定）」、D7_NOTE、REBASE_NOTE） | 照舊（Rule 3）。 |

---

## 2. 現況（`090d65e`＝`4dae940`＋TF-2）

### 2.1 (a) 第一次綁定是一般按鈕

- `frontend/data_sources.py:177` `_bind_row(pid, where, actor, action, *, bound, info=None, note=None)`：`bound=False`（第一次綁定）時回 `html.Div(fields + [label, wb_button(action, …)])`——設定人、理由兩欄＋一般按鈕「綁定資料來源」，**沒有任何後果說明**；`bound=True`（改綁、改用最新版本）才用 `wb.danger_action(action + "…", 後果, [...])`＋`wb.danger_button`。`src-bind-label` 的 `data={"danger": bound, "action": action}`。
- 呼叫處：`_api_form`（`:212`，API 沒綁時）、`_form`（`:267`，檔案來源）；兩者都經 `source_card`（`:123`），畫面上兩處用它：產線頁「資料來源」一節（`frontend/fleet.py:303`，`where="fleet"`）與精靈第⑤關（`frontend/demo_app.py:2178` `_wizard_source`，`where="wizard"`）。
- 按鈕文字跟著姓名改的 clientside callback（`demo_app.py:3844–3849`）：`if (!(tpl || {}).danger) return no_update`——danger 為 False 時不動。
- `bind_action`（`:290`）不論綁不綁都要求設定人與理由（「請填設定人與理由（會留紀錄）。」），所以第一次綁定本來就留姓名紀錄。
- 這個「沒綁時不紅」是 UI-G1 定稿的決定（`uiflow_design_final.md:67`：危險動作只列「已綁定時的 `src-bind`」），由 `tests/test_ui_common_g1.py::test_td2_red_only_on_buttons_that_write_never_on_navigation` 鎖住（註解「沒綁時不紅（綁新來源不會讓任何資料不再評）」）——它只看了資料流，沒看到歷史那一半。
- 綁了之後的事實（BIND_WARNING 每一句的依據）：`monitor._process_line`（`:541`）綁了來源又有評分模型 → `_stream_line` 只評資料流（收進來的新資料）；產線頁完整趨勢改讀即時評分（`_stream_view`，最近 `STREAM_VIEW_DAYS`＝30 天，`monitor.py:96`），試用指南 6.3 與今天實測都寫「看不到建模那份資料的歷史」；`ingest.py` 沒有解除綁定的函式（`grep unbind\|解除` 無命中），畫面也沒有。
- 綁定前畫面上是哪份資料、評過沒有（審查更正，BIND_WARNING 不能說過頭）：建模精靈的線 → 建模那份資料；沒綁來源時自動監控用固定資料回播（static）評它，持續告警**已經會開成待辦**（`test_monitor_static.py::test_page_no_longer_opens_cases_and_says_who_does`「新開 3 件」）。資料管理套用的線 → 檢查報告那份資料版本（`demo_app._run` 先看即時、其次 `_workspace_head`）；綁定之後依檢查報告開待辦（D6）**照舊**（`_process_line` 先跑 `_workspace_line` 同步，`:559–566`）。所以綁定的後果是「之後只評新資料、那份資料裡還沒評過的部分不會補評」，不是「那段期間的告警不會開成待辦」。

### 2.2 (b) 立即檢查之後

- `frontend/demo_app.py:2492` `_monitor_check_now(n_clicks, bundle)`（Output `monitor-check-result.children`；Input `monitor-check.n_clicks`；State `bundle-store.data`）：跑 `monitor.run_once(..., only=pid, interactive=True)`，成功且有 `created` 時回 `wb.notice("已檢查這條線", text + "。結果已寫入待辦清單。")`（`:2517`）。
- 下方完整趨勢 `_run_view`（`:2691`）：同一條線、同一個模型 `_RUN_FRESH_SECONDS`＝300 秒（`:2666`）內不重算，上方寫「這份結果算於 HH:MM（5 分鐘內回到這條線不重算）」。綁了來源的線，時間線讀自動監控存的分數，所以剛檢查完同一分頁看到的仍是舊的；按 F5 時 `run-key`（記憶體 Store）清空才重算（指南 1.3 第 16 條，今天實測）。
- `monitor` 回傳每條線的 `mode`：綁了來源的線（`_finish_stream`、`_stream_blocked`、`_collect_only_line`）都是 `"stream"`；只收資料的線與被擋下的線沒有 `created`，走「這條線這次沒有評分」那一支。

### 2.3 (c) 兩處 UTC

- `frontend/data_sources.py:208`（API）、`:263`（檔案）：`_input("src-start", pid, where, defaults.get("start_after"), …)`；`defaults["start_after"]` 來自 `ingest.snapshot_defaults`（`ingest.py:2198`：`pd.Timestamp(last).isoformat()`，資料版本存成 UTC，所以是 `2026-09-11T04:59:00+00:00` 這種）。送出時 `_parse_time`（`:280`）要求有時差，`ingest._bind` 用 `_ns()` 換成 UTC 再存（`ingest.py:182`、`:1024`、`:1065`），**所以改成 +08:00 寫法是同一個時刻，存檔不變**。
- `frontend/data_workspace.py:616` `report_view(report)`：健康度圖 `x=[p['timestamp'] …]`（UTC 字串；Plotly 照字串的牆鐘畫、忽略時差，所以畫出來是 UTC），`xaxis_title=cw.axis_time_title(...)`＝「資料時間（UTC；台灣時間＝UTC＋8 小時）」。hover 最後一行 `_hover_time`（`:679`）已是台灣時間。點圖下鑽用 `customdata[3]`（`:728–730`），不用 x。
- 同一頁「看單一時段是哪些參數偏了」的趨勢圖已是台灣時間（`fleet._trend_x`，`fleet.py:552`：有時區 → 台灣時間牆鐘、標「時間（台灣時間）」；沒有時區 → 原樣、標「時間（資料未標時區）」）；產線頁時間線同一口徑（`demo_app.py:2336–2351`）。

### 2.4 (d) 套用的線評所有產品（第三輪複核更正後的現況）

- `src/health_index/deploy/monitor.py:556–566` `_process_line`：有工作區使用版本（`head`）又綁了來源 → `scorer = _workspace_scorer(c, p)` → `_stream_line(..., scorer, report=out)`（D2b）。
- `:975` `_workspace_scorer(c, p)`：讀 `c.ws.current(...)` 的 `binding`、`report`；`role`＝`binding.evidence.role`（`candidate`＝候選模型，否則 `reference`＝原模型）；已讀 `report["declaration"]["feature_map"]`（`:981`）。**宣告的產品就在同一個 `report["declaration"]["product"]`**（`replay_workspace.validate` 的 `d = {**old_declaration, …}`，`old_declaration` 來自原模型檢查報告或候選的 `plan['declaration']`；`deploy/data_workspace.score_snapshot` 在產品空白時擋下「請選擇本次檢查的機台與產品。」，所以**驗證報告**都有）。**例外（審查更正）**：回退到 r0（首次切換前的原登錄版本快照）時，使用版本的證據是 `kind='baseline'`（`replay_workspace.prepare_change` 回退時 `evidence=target['evidence']`），報告是 `_capture_legacy` 存的快照紀錄（鍵只有 id、schema_version、created_at、title、snapshot_id、source_dataset、process_id、artifacts、results、scope、performance、limitations），**沒有 `declaration`**；回退沒有擋「已綁來源的線」（`tests/test_replay_workspace.py::test_activation_rollback_…` 是現有功能）。所以讀不到宣告的產品**會發生**，§3.2(2) 要分開處理。回傳的評分者沒有產品。
- `:997` `_scorer_grades(bundle, scorer, window)`：先回模型檔的 `applicable_products`（有的話）；沒有時 `kind != "model"` → `None`（不排除任何產品）。所以：**候選模型**（`candidate_workspace.py:359` `build_bundle(d['product'], …)` 沒設 `applicable_products`）與**沒記適用產品的原模型**（示範資料、舊模型）→ `None`，評所有產品；**記了適用產品的原模型**（自家資料建模，`demo.py:1495`）→ 用模型自己的清單，可能比宣告的多（例如模型記 A、D，報告宣告 A）。
- `:1298–1310` `_stream_line`：`scoring_key = _digest([kind, id, bundle_model_id, w, w, k, fwer, gap, True, SEGMENT_RULE, every, columns])`；`digest = _digest(["stream", sid, scoring_key])`；**設定摘要沒變就沿用舊 epoch 存的 `settings["grades"]`**（`:1304–1305`），變了才重算 `_scorer_grades` 並 `_stream_plan`（同一條資料流從游標接著評，往前 k−1 段重算連續計數，`:1023`）。評分鍵不含適用產品，也沒有規則版本 → **只改 `_scorer_grades`，升級前已綁的套用線會繼續評所有產品**（第 3 版 §6 第 3 點）。
- `:303` `_changes(old, new)`：只認 mode／model／dataset／binding／stream／停機門檻；認不得的設定變動回空清單 → `_reason` 回 `settings_changed`、`_epoch_note`（`:267`）回 None（首頁與待辦歷程沒有任何說明）、`_mark_text`（`:2007`）寫「評分設定改變」。
- `tail_segments`（`:911`）把 `grades` 交給 `workspace_datasets.applicable_mask`（`isin(grades)`）；不適用的列成不適用段，窗的狀態存 `not_applicable`、不進待辦（`_window_body`）。
- 撰寫時在試作複本實跑（T-TF3-1 的夾具：宣告 A，資料流 60 列 A＋60 列 D〔`t` 偏高 6〕＋40 列 A）：未改的程式三種套用線的 `settings["grades"]` 分別是 `None`、`None`、`['A', 'D']`，D 的時段被評分。

### 2.5 既有測試（會碰到的）

| 測試 | 檢查什麼 | 本批 |
|---|---|---|
| `test_ui_common_g1.py::test_td2_red_only_on_buttons_that_write_never_on_navigation`（`:598`） | 已綁定時 `src-bind` 紅、**沒綁時不紅** | 改期望值（§6-1） |
| `test_ui_common_g1.py::test_td1_two_step_danger_actions_hide_the_final_button_and_name_the_actor`（`:578`）、`_dynamic_views`（`:137`） | 危險框預設收起、最終鈕寫姓名與對象 | 加兩個案例與後果斷言、`_dynamic_views` 加一個畫面（§6-2） |
| `test_ui_common_g1.py::test_tn4_dynamic_forms_are_born_with_the_current_user` | `src-actor` 帶入目前使用者 | 不改（欄位搬進紅框後仍帶入，試作綠） |
| `test_data_sources_ui.py::test_unbound_own_data_line_offers_form_with_snapshot_defaults`（`:35`） | 預設＝建模資料最後一筆，`info["defaults"]["start_after"] in text`（UTC 字串） | 改期望值（§6-3） |
| `test_api_sources_ui.py::test_line_built_from_api_data_binds_the_same_api_and_moves_to_a_new_revision`（`:220`） | API 建的線畫沒綁的 API 卡片、用預設值綁定；**沒有**斷言畫面上 `src-start` 的預設值寫法 | 加斷言（§6-3b；工廠的線走 API，`_api_form` 這一處沒人測） |
| `test_p0_closeout.py::test_data_management_report_axis_follows_data_timezone`（`:328`） | 報告圖有時區 → 標 `cw.AXIS_TIME_TITLE`（UTC 與換算） | 改期望值（§6-4） |
| `test_p0_closeout.py:146`、`:323`、`:348` 一帶（`AXIS_TIME_TITLE` 本身、`rw.figure`、`axis_time_title`） | 其他圖的 UTC 標題 | 不改（常數與函式不動） |
| `test_monitor_static.py::test_page_no_longer_opens_cases_and_says_who_does`（`:139`） | 沒綁來源的線按立即檢查：「新開 3 件」 | 加一個斷言（§6-5） |
| `test_workspace_datasets.py::test_check_now_on_a_line_without_an_active_model_does_not_claim_it_wrote_tasks`、`test_ingest_api.py:618` | 立即檢查沒評分時不說「已寫入」 | 不改（只動成功那一支） |
| `test_monitor_stream.py::test_d2b_applied_line_with_a_source_scores_new_data_with_the_workspace_model`（`:737`；第 3 版 §6 第 3 點、GAP-R2.1.1 §6.5 點名「會受影響」） | 套用線綁來源後用工作區模型評新資料、標「效能未驗證」、三處一致 | **不改**：它的資料流全是宣告的產品 A（`mapping` 的 `"product": "A"`），改後 `grades＝['A']`，評分與待辦逐窗相同；試作實跑綠。與提案不同（第 3 版寫「改那條的期望值並寫 WHY」）：期望值不需要改，新行為由 T-TF3-1 測，不在它身上另加斷言（不重複，`specs/README.md` 規則 6） |
| `test_monitor_stream.py` 其他（M1～M22、E1～E4、C1、C2 等）、`test_reentry*.py`、`test_monitor_collect.py` | 建模精靈建的線的 epoch 與評分 | 不改（評分摘要只對套用的線加標記，試作全綠） |

---

## 3. 修改步驟（施工順序）

### 3.0 動工前核對（照做；不符就照下表處理）

1. 照 `docs/handoff/README.md` §0.1 核對 git 與使用者資料（sha256、`data/models` 不存在）；§0.2 若還有暫行閘門，照它的規定（§2.2 已列出第一段 A1～A9 時照排程）。
2. TF-2 已 commit（撰寫時已是 `090d65e`）。
3. `git log --oneline 090d65e..HEAD -- src/health_index/deploy/monitor.py src/health_index/deploy/replay_workspace.py frontend/data_sources.py frontend/demo_app.py frontend/data_workspace.py frontend/fleet.py tests/test_monitor_stream.py tests/test_replay_workspace.py tests/test_candidate_workspace.py tests/test_ui_common_g1.py tests/test_data_sources_ui.py tests/test_api_sources_ui.py tests/test_p0_closeout.py tests/test_monitor_static.py`，有改動的檔用 `git log -p` 確認下列仍成立（只是行號移動、型別說明〔P3-9-2〕不算不相容）：
   - `_stream_line` 仍是「設定摘要相同 → 沿用 `cur.settings.grades`，不同 → `_scorer_grades` 重算」，`scoring_key` 仍是 §2.4 那一串；`_workspace_scorer` 仍讀 `report["declaration"]`；r0 的快照紀錄仍沒有 `declaration`、回退後證據仍是 `kind='baseline'`（§2.4 例外）。
   - `_bind_row` 沒綁時仍是一般按鈕；`report_view` 仍用 `p['timestamp']` 畫、`cw.axis_time_title` 當標題；`fleet._trend_x(values, kind)` 仍在、回 `(值, 標題)`。
   - 新測試沿用的工具仍在：`test_monitor_stream.py` 的 `_csv`、`_env`、`_epochs`、`_line`、`_run`、`_scores`、`_write`；`test_replay_workspace.py` 的 `apply`、`preview`；`test_candidate_workspace.py` 的 `APPROVAL`、夾具 `case`。
4. **卡值批 R1.1.1.2-a 若已先做**（它也改 `scoring_key`、`_changes`、`_epoch_note`）：照「後做的對齊先做的」，本批的標記**接在它加的那幾項後面**（`[..., columns, *卡值的項目, *rule]`），`_changes`／`_epoch_note` 各自加自己的分支；套不上 → 停下回報。**R2.1.1-e 若已先做**（`_scorer_grades` 的 D2b 分支已改用 `covered_of`）：本批 §3.2(3) 改成確認 `covered_of` 對套用的線回 `[宣告的產品]`、且排在 `applicable_products` 之前，其餘照做。其他不相容 → **停下**回報（`specs/README.md` 規則 2、3）。

### 3.1 先寫測試（確認紅）

1. 新增 `tests/test_tf3_live_side.py`，內容照 §5.3 全文；照 §6 改 4 條既有測試的期望值、2 條加斷言。
2. 跑（Git Bash，repo 根目錄；`HEALTH_INDEX_*` 由 `tests/conftest.py` 指到暫存目錄）：
   ```
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="src;." .venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/test_tf3_live_side.py tests/test_ui_common_g1.py tests/test_data_sources_ui.py "tests/test_api_sources_ui.py::test_line_built_from_api_data_binds_the_same_api_and_moves_to_a_new_revision" "tests/test_p0_closeout.py::test_data_management_report_axis_follows_data_timezone" "tests/test_monitor_static.py::test_page_no_longer_opens_cases_and_says_who_does"
   ```
   預期（撰寫者與修訂者在未改的複本實跑；6-4 那條只有撰寫者跑過）：**恰好 11 條紅**：
   - `test_ttf3_1_*[candidate]`、`[reference]`：`AssertionError: assert None == ['A']`；`[reference_model_says_A_and_D]`：`assert ['A', 'D'] == ['A']`。
   - `test_ttf3_2_*`：`assert (1 == 2)`（升級後沒有換 epoch）。
   - `test_ttf3_4_*`：`AssertionError: Div(children=[Strong('已檢查這條線'), …])`（沒有「按 F5」）。
   - `test_ttf3_5_*`：`Failed: DID NOT RAISE ValueError`。
   - `test_td1_*`：`AssertionError: src-bind` / `assert []`（沒綁時沒有紅框）；`test_td2_*`：`AssertionError: source_unbound`。
   - `test_unbound_own_data_line_*`：`shown in text` 不成立（畫面是 `+00:00`）。
   - `test_line_built_from_api_data_*`：`assert ('…+08:00' in '…')` 不成立（API 表單畫面是 `+00:00`）。
   - `test_data_management_report_axis_*`：`'資料時間（UTC；台灣時間＝UTC＋8 小時）' == '時間（台灣時間）'` 不成立。
   - **綠**：`test_ttf3_3_*`（守「其他線不換 epoch」，現在本來就不換）、`test_ttf3_6_*`（守「回退到 r0 的線照常評」，現在本來就照常評；改錯才會紅）、`test_page_no_longer_opens_*`（現在本來就沒有「按 F5」）。
   - 紅的原因不是上面這些（例如 import 錯誤、夾具報錯）→ 先查 §3.0 第 3 點的工具是不是改了；行為變了 → 停下。

### 3.2 (d) `src/health_index/deploy/monitor.py`

**(1) 常數**：`SEGMENT_RULE = "stop_gap_v1"`（`:83`）的下一行加：

```python
# TF-3 (d)：資料管理套用、又綁了資料來源的線（D2b）只評檢查報告宣告的產品。規則標記進這種線的評分摘要（scoring_key）：
# 升級前就綁好的線，舊 epoch 的摘要沒有它 → 第一輪換新 epoch、重算適用產品；其他線的摘要不變（不換 epoch）。
APPLIED_GRADES_RULE = "declared_product_v1"
```

**(2) `_workspace_scorer`**：`fmap = (report.get("declaration") or {}).get("feature_map") or None` 那一行換成下面四行，回傳 dict 最後加 `"product": product`：

```python
    decl = report.get("declaration") or {}
    fmap = decl.get("feature_map") or None
    product = str(decl.get("product") or "").strip() or None
    # TF-3 (d)：驗證報告不知道宣告的產品就不知道該評哪些時段 → 這條線錯誤，不評（不退回評所有產品）。r0（原登錄版本
    # 快照，evidence kind＝baseline）的報告本來就沒有宣告 → product＝None，照舊用原登錄模型的口徑（審查 must）
    if product is None and (binding.get("evidence") or {}).get("kind") != "baseline":
        raise ValueError("檢查報告沒有宣告的產品")
    return {...原本的鍵...,
            "prefix": evidence_label(binding.get("evidence"), report), "product": product}
```

`_process_line` 已把 `ValueError` 轉成這條線的設定錯誤「資料管理套用的版本無法讀取，新資料這輪不評分：檢查報告沒有宣告的產品」（`:565`，不改）。`product` 不進 `model_info`、不進證據（不改存檔格式以外的東西）。**不得**把 baseline 的判斷拿掉、或改成「讀不到就一律拋錯」：回退到 r0 又綁了來源的線會整條停評（本批之前照常評，退步；T-TF3-6、M22）。

**(3) `_scorer_grades`**：docstring 之後、`prods = getattr(...)` **之前**加（順序是 Rule 7 的擇定，§11 D3；放在後面會被 T-TF3-1 第 3 個參數抓到）：

```python
    if scorer["kind"] == "workspace" and scorer.get("product"):  # TF-3 (d)：套用的線只評宣告的產品（和同一條線的
        return [str(scorer["product"])]                          # 檢查報告一致；模型自己的適用產品不用）；r0 照舊
```

docstring 第一句後補半句：「資料管理套用的版本（`kind="workspace"`、有宣告的產品）一律回 `[宣告的產品]`（TF-3 (d)；r0 沒有宣告，照舊）；」。條件少了 `scorer.get("product")` → r0 的線變成 `['None']`、所有時段不評分（M24）。

**(4) `_stream_line` 評分摘要**：`scoring_key = _digest([...])`（`:1298`）改成：

```python
    # TF-3 (d)：只有「套用、有宣告產品」的線加規則標記；其他線（含 r0）摘要不變、升級後不換 epoch
    rule = [APPLIED_GRADES_RULE] if scorer["kind"] == "workspace" and scorer.get("product") else []
    scoring_key = _digest([scorer["kind"], scorer["id"], model_info["bundle_model_id"], w, w, k, fwer, gap, True,
                           SEGMENT_RULE, every, columns, *rule])
```

**(5) 同函式 `settings`**（`:1309–1310`）：最後加一個鍵（只有套用的線有）：

```python
    settings = {**_settings(eff, c.pstate), "window": w, "step": w, "persistence_k": k, "compute_fwer": fwer,
                "grades": grades, "steady_only": True, "sample_seconds": every,
                **({"grades_rule": APPLIED_GRADES_RULE} if rule else {})}
```

**(6) `_changes`**：`stop_gap_minutes` 那個 `if` 之後、`return out` 之前加：

```python
    if new.get("mode") == "stream" and ns.get("grades_rule") and (
            os_.get("grades_rule") != ns.get("grades_rule") or os_.get("grades") != ns.get("grades")):
        out.append({"item": "grades", "from": os_.get("grades"), "to": ns.get("grades")})
```

舊 epoch 的 `settings` 一律用 `.get` 讀（升級前存的 epoch **沒有** `grades_rule` 這個鍵，不是值為 None）；**不得**寫成要求舊 epoch 有這個鍵（`"grades_rule" in os_ and …`），否則真實升級時不會產生這一項、畫面沒有說明（M20）。

會產生這一項的情況（stream epoch 的 body 沒有 `workspace` 鍵，所以下面都**不會**有 `binding` 一項；工作區評分者的 id＝綁定 id，換版本時產生的是 `model` 一項）：
- 升級後第一輪（舊 epoch 沒有 `grades_rule`）：只有這一項。
- 套用的線第一次綁定（`resolve_epoch` 在 stream 系第一次時拿這條線最後一個 epoch 比對＝`mode="workspace"` 的 `replay` 系 epoch，沒有這個鍵、也沒有 `model` 鍵）：同時有 `mode`、`model` 兩項（`model` 的「原」是「（無）」）。
- 建模精靈的線已綁來源、之後才在資料管理套用：同時有 `model` 一項（原 vN → 工作區 rN）。
- 改套用另一個版本、宣告的產品不同：同時有 `model` 一項（改用 工作區 rN）。宣告的產品相同時沒有這一項。

`_reason` 不改（只有這一項時是 `settings_changed`）。回退到 r0（沒有宣告）的新 epoch 沒有 `grades_rule`，不產生這一項（評分範圍回到原登錄模型的口徑，說明只有既有的換模型句；§10-9）。

**(7) `_epoch_note`**：`elif ch["item"] == "dataset":` 那一支之後加（`opening=True` 時拿掉尾句，比照同函式 `model`、`stop_gap_minutes` 兩支的 `("" if opening else tail)`；審查 should）：

```python
        elif ch["item"] == "grades":
            texts.append(f"{_short(at)} 起只評資料管理宣告的產品 {'、'.join(ch.get('to') or [])}"
                         + ("" if opening else "；其他產品的時段不評分、不開待辦"))
```

畫面文字原文（首頁燈號旁藍色小字、併入的待辦歷程；`_short` 是「MM/DD HH:MM」）：
- 升級後第一輪：「10/15 09:05 起只評資料管理宣告的產品 A；其他產品的時段不評分、不開待辦」。升級前已開、之後併入新時段的待辦，歷程也是這一句（修訂者實跑：升級前開的那件多一筆 `system_merge`，note 就是這句）。
- 套用的線第一次綁定：「10/15 09:05 起評分方式改為「即時資料流」；10/15 09:05 起改用 工作區 r1（原模型） 評分（原 （無））：之後的新資料用新版本評分（連續超標次數用新版本從前幾段重算）；同一段異常併入原待辦，不另開；10/15 09:05 起只評資料管理宣告的產品 A；其他產品的時段不評分、不開待辦」（第二句是既有的換模型句；套用候選模型時是「（候選模型）」）。
- 這個 epoch **新開**的待辦第一筆歷程（`opening=True`）：各句都不帶尾句，最後接既有的 `_OPENED_TAIL`，例如升級後「10/15 09:05 起只評資料管理宣告的產品 A：這段在變更前沒有對應的待辦，用新設定判出持續異常後開立此案」——**不得**出現「不開待辦」（新開的待辦自己說「不開待辦」會自相矛盾；T-TF3-2、M21）。

**(8) `_mark_text`**：`elif ch["item"] == "mode":` 那一支之後加：

```python
        elif ch["item"] == "grades":
            parts.append(f"只評產品 {'、'.join(ch.get('to') or [])}")
```

產線頁時間線換區段處的標註原文：「10/15 09:05 只評產品 A」（升級後第一輪；改套用另一個版本時「10/15 09:05 改用 工作區 r2（原模型）、只評產品 C」）。`_stream_view` 只對同一條資料流鏈的**第 2 個以後**的 epoch 畫標註（`for e in chain[1:]`），所以**套用的線第一次綁定那個 epoch 是鏈頭、時間線上不會有標註**；說明只在首頁小字與待辦歷程。

**行為（epoch 說明）**：
- 升級後第一輪，每條**套用又綁了來源**的線評分摘要多了標記 → 設定摘要不同 → 開新 epoch（`reason="settings_changed"`，`changes=[{"item": "grades", "from": None, "to": ["A"]}]`）。新 epoch 由 `_stream_plan` 決定：同一條資料流 → `start_row`＝舊 epoch 已評到的位置（**已評過、已存的窗不重評、不重存**），游標往前 k−1 段只用來重算連續計數（不存、不開案，既有機制）。`chain_id` 沿用，產線頁時間線是同一條鏈。
- 之後每輪設定摘要相同 → 沿用新 epoch 存的 `grades=["A"]`，不再重算。
- 改套用另一個版本（`binding_id` 變）或改綁資料來源 → 評分摘要本來就會變 → 新 epoch，`_scorer_grades` 照新的宣告重算。
- **建模精靈建的線**（`kind="model"`）評分摘要與 settings 一個字都不變 → 升級後不換 epoch（T-TF3-3）。
- **回退到 r0 又綁了來源的線**（`kind="workspace"`、`product=None`）評分摘要與 settings 也不變 → 升級後不換 epoch、照常用原登錄模型評（T-TF3-6）。
- 已開的待辦不動、不重開、不多開；舊 epoch 已評的分數不重寫（產線頁時間線上，升級前評過的 D 段仍是當時的分數與顏色，換區段處有標註）。升級前那段持續告警結束時，照既有機制併入原待辦（歷程多一筆，note 是新 epoch 的說明句）。T-TF3-2 守這三件。
- 偵測器數學不動：只決定「哪些時段要評」（`applicable_mask` 既有機制）。

### 3.3 (a) `frontend/data_sources.py`：第一次綁定也是紅框兩步

**(1) 常數**：`REBASE_NOTE = (` 之前加（依據寫在註解，§2.1）：

```python
# TF-3 (a)：第一次綁定前的後果（紅框兩步；綁了不能解除，G1 §1.3 的危險動作）。依據：monitor 綁了來源的線只評收進來的新資料
# （_stream_line）、產線頁完整趨勢改讀即時評分（STREAM_VIEW_DAYS）、ingest 沒有解除綁定的功能。綁定前畫面上的資料：建模精靈的線
# 是建模資料、資料管理套用的線是檢查報告的資料版本；之前已評、已開的待辦不受影響（固定資料回播、依檢查報告開的待辦照舊）。
BIND_WARNING = ("綁定之後：(1) 這條線的產線頁「完整趨勢與逐段證據」改成只顯示收進來的新資料，看不到綁定前畫面上那份資料"
                "（建模或檢查用的資料）的歷史；(2) 自動監控之後只評收進來的新資料，那份資料裡還沒評過的部分不會補評；"
                "(3) 綁了就不能解除，畫面上沒有「解除綁定」。要看歷史、要補評，請在綁定之前做完。")
```

（審查更正：原稿 (2) 的括號「那段期間的持續告警不會開成待辦」在兩種常見情況不對——建模精靈的線綁定前，自動監控已用固定資料回播評過、開過待辦；資料管理套用的線綁定後，依檢查報告開待辦照舊。「建模那份資料」對套用的線也不對，改成「綁定前畫面上那份資料（建模或檢查用的資料）」。§2.1。）

**(2) `_bind_row`**：整個函式換成（簽名不變）：

```python
def _bind_row(pid, where, actor, action, *, bound, info=None, note=None):
    """設定人、理由與綁定鈕，一律 G1 §1.3 兩步紅框。沒綁（第一次綁定）＝後果寫 ``BIND_WARNING``（TF-3 (a)：綁了不能解除、
    看不到綁定前那份資料的歷史、還沒評過的不補評）；已綁定（改綁、改用最新版本）＝後果寫舊資料流還沒評到的不再評。``src-bind-label`` 的
    danger 告訴 clientside 跟著姓名改按鈕文字（兩種都是 True）。"""
    from frontend import workbench as wb
    fields = [_input("src-actor", pid, where, actor or "", placeholder="設定人姓名／工號（必填）", width="180px"),
              _input("src-reason", pid, where, placeholder="理由（必填，會留紀錄）", width="300px")]
    label = dcc.Store(id={"type": "src-bind-label", "pid": pid, "where": where}, data={"danger": True, "action": action})
    consequence = (BIND_WARNING if not bound
                   else f"{note} {_backlog_text(info or {})}（只沿用同一條資料流時不受影響）。")
    return wb.danger_action(action + "…", consequence, [
        html.Div(fields, className="pg-toolbar"), label,
        wb.danger_button(action, {"type": "src-bind", "pid": pid, "where": where}, actor)])
```

畫面（檔案來源、API 來源、產線頁、第⑤關都一樣）：表單下方一行收起的「綁定資料來源…」；展開後紅框第一段是 `BIND_WARNING` 全文，接著設定人、理由兩欄，紅色按鈕「以 王小明 的名義綁定資料來源」（姓名空白時「請先填姓名，再綁定資料來源」並停用；文字由既有 clientside callback 跟著姓名改，`danger` 現在一律 True 所以會動）。資料夾、檔名規則、等待秒數、「只收這個時間之後」仍在紅框上方（不收起）。`bind_action`、`_source_action` callback、元件 id 都不改。

**(3) 刪掉 `wb_button`**（`_parse_time` 之前那個 3 行的模組函式）：它唯一的呼叫處就是 `_bind_row` 沒綁那一支（`grep -rn wb_button frontend src tests tools` 只有 `data_sources.py:185` 呼叫、`:275` 定義），本批讓它沒有呼叫者，由本批刪掉（審查 minor：本次改動造成的孤兒由本次清掉，不算「順手改善」；留著反而要在 devlog 解釋）。動工時再 grep 一次，有別的呼叫者 → 保留並在 devlog 記一句。

### 3.4 (c) `frontend/data_sources.py`：「只收這個時間之後」寫台灣時間

**(1) 新函式**：`_parse_time` 之前加：

```python
def _start_value(value):
    """TF-3 (c)：「只收這個時間之後」的預設值改用台灣時間寫（同一個時刻，例如 2026-09-30T23:59:00+08:00）；送出時照舊要有時差
    （``_parse_time``）。沒有時區、讀不懂或空白 → 原樣（不猜）。"""
    import pandas as pd
    if value is None or str(value).strip() == "":
        return value
    try:
        t = pd.Timestamp(value)
    except (TypeError, ValueError):
        return value
    if pd.isna(t) or t.tzinfo is None:
        return value
    return t.tz_convert("Asia/Taipei").isoformat()
```

**(2) 兩個呼叫處**（`_api_form` 的 `:208`、`_form` 的 `:263`）：`_input("src-start", pid, where, defaults.get("start_after"), …)` 的第 4 個參數改成 `_start_value(defaults.get("start_after"))`；同一列的說明文字改成（只多「，以台灣時間（+08:00）寫」）：

- API：「（預設＝建模資料的最後一筆，以台灣時間（+08:00）寫；中間沒人看過的資料也會收進來評；API 一定要有開始時間）」
- 檔案：「（預設＝建模資料的最後一筆，以台灣時間（+08:00）寫；中間沒人看過的資料也會收進來評）」

placeholder「含時差，例如 2026-09-30T23:59:00+08:00」不改。`_parse_time`、`bind_action`、`rebase_action` 不改（沒寫時差仍擋「時間要寫時差（例如 +08:00），系統不猜時區。」）。

### 3.5 (b) `frontend/demo_app.py`：立即檢查後提示按 F5

**(1) 常數**：`@app.callback(Output("monitor-check-result", "children"), …)`（`_monitor_check_now` 的裝飾器）之前加：

```python
# TF-3 (b)：綁了資料來源的線，按「立即檢查這條線」之後，下方完整趨勢 5 分鐘內不重算（_run_view、_RUN_FRESH_SECONDS 不改）
F5_HINT = "這一區 5 分鐘內不重算；要看最新結果請按 F5 重新整理。"
```

**(2) `_monitor_check_now` 最後一行**改成：

```python
    tail = F5_HINT if line.get("mode") == "stream" else ""
    return wb.notice("已檢查這條線", text + "。結果已寫入待辦清單。" + tail)
```

畫面原文（綁了來源的線）：「已檢查這條線／{monitor 的訊息}。結果已寫入待辦清單。這一區 5 分鐘內不重算；要看最新結果請按 F5 重新整理。」。沒綁來源的線、沒評分、剛切換版本、失敗、拿不到鎖的各支都不變。字句照第 3 版 §3.2 第 3 列（已經 2 位複核），不另改。

### 3.6 (c) `frontend/data_workspace.py`：檢查報告圖畫台灣時間

`report_view` 裡：

1. `grouped = {}` 之後、`for k, point in enumerate(...)` 之前加：
   ```python
       # TF-3 (c)：橫軸改台灣時間（與產線頁、單一時段趨勢圖同一個口徑；Plotly 照字串畫、會忽略時差，所以換成台灣時間的牆鐘）
       xs, xtitle = fleet._trend_x([p['timestamp'] for p in result['points']], 'time')
   ```
2. `go.Scatter(x=[p['timestamp'] for p in points], …)` 的 `x` 改成 `x=[xs[k] for k, _p in items]`（`k` 是全報告序號，跨生產段連續；**不得**寫成 `xs[:len(items)]`，第二段以後會錯位，變異 M13）。
3. `figure.update_layout(...)` 的 `xaxis_title=cw.axis_time_title(p['timestamp'] for p in result['points'])` 改成 `xaxis_title=xtitle`。
4. `_hover_time` 的 docstring 最後一句「橫軸與 %{x} 仍是 UTC（P0 收尾，不動）。」改成「橫軸與 %{x} 自 TF-3 起也是台灣時間。」（函式本體不改；hover 第一行 `%{x}` 變成台灣時間的牆鐘，最後一行仍是 `shown_time` 的「…（台灣時間）」）。

畫面：有時區的報告 → 橫軸標題「時間（台灣時間）」、刻度與 hover 第一行是台灣時間；資料沒標時區 → 「時間（資料未標時區）」、照原樣（同 `fleet._trend_x`）。點圖下鑽（`customdata[3]`）、`WINDOW_GUIDE`、分段、顏色都不變。`fleet._trend_x` 是 `fleet` 的私有函式；`data_workspace` 已經 import `fleet`（`:30`／`:36`）並用它的 `variable_trend_figure` 畫同一頁的單一時段趨勢圖，沿用同一個函式讓同一頁兩張圖同口徑（Rule 11）；不要另寫一份。

### 3.7 跑測試、驗證、文件

1. 跑 §3.1 的指令：全綠（20＋ 條）。
2. 受影響測試檔（撰寫時在試作複本：451 通過、12 略過；`test_workspace_datasets.py` 2 條、`test_batch_onboarding.py` 10 條在**未改的複本上同樣失敗**——缺 `data/ccpp` 等，實作者在 repo 裡跑應綠）：
   ```
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="src;." .venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/test_tf3_live_side.py tests/test_monitor_stream.py tests/test_monitor_static.py tests/test_monitor_collect.py tests/test_data_sources_ui.py tests/test_api_sources_ui.py tests/test_ui_common_g1.py tests/test_p0_closeout.py tests/test_workspace_datasets.py tests/test_ingest_api.py tests/test_replay_workspace.py tests/test_replay_workspace_p011.py tests/test_report_window_g4b.py tests/test_data_workspace_ui.py tests/test_data_workspace_ui_p011.py tests/test_reentry.py tests/test_reentry_monitor.py tests/test_reentry_todo.py tests/test_reentry_ui.py tests/test_batch_onboarding.py
   ```
3. 型別比對（`batch_protocol.md` §4）：淨新增 0（NOT VERIFIED，§10-3）。
4. 變異 M1–M24（§5.4）逐個做、確認被抓到、還原。
5. 獨立複審（`batch_protocol.md`）；行為驗證（§7，port 8340）。
6. commit 前跑一次全套（使用者規則：每批一次）。
7. 文件（§8）→ 兩個 commit（§8.6）。

---

## 4. 資料格式

- **自動監控 epoch**（`catalog.sqlite3` 的 `monitor_epochs.body`，寫一次不改）：套用（有宣告產品）又綁了來源的線，新 epoch 的 `settings` 多一個鍵 `grades_rule: "declared_product_v1"`（回退到 r0 的線沒有）；`changes` 可能多一項 `{"item": "grades", "from": <舊 grades 或 None>, "to": ["A"]}`。其他線的 epoch 格式一個字都不變。**舊 epoch**（沒有 `grades_rule`）照舊讀得到：`_changes` 一律 `.get`；`_mark_text`、`_epoch_note` 只多認一個 item。
- **評分摘要**：套用的線多一項標記（只影響 `settings_digest`／`scoring_key` 的雜湊值，不存明文）。
- 評分者 dict 多 `product`（記憶體內，不寫檔；`model_info`、證據、待辦都不含；r0 是 None）。
- 資料來源綁定：`start_after` 存檔不變（`ingest._bind` 一律換成 UTC 存，§2.3）。
- **不得改的字串**（被程式比對、被測試鎖、或已寫進存檔）：
  - `APPLIED_GRADES_RULE` 的值 `"declared_product_v1"`：**commit 之後不得改字**（改字＝所有套用線再換一次 epoch）；規則真的改時才換字（比照卡值設計的 `stuck_v1`）。
  - `SEGMENT_RULE`、既有 `_epoch_note` 各句、`_OPENED_TAIL`、「評分設定改變」、`_MODE_ZH`。
  - `src-bind`、`src-bind-label`、`src-actor`、`src-reason`、`src-start` 等元件 id；`src-bind-label` 的 `action` 字串（clientside 拿它組按鈕文字）。
  - `_parse_time` 的錯誤句（`test_data_sources_ui.py` 比對「時差」）；「已檢查這條線」「結果已寫入待辦清單」「這條線這次沒有評分」「這條線這次沒有寫待辦」（測試比對）。
  - `candidate_workspace.AXIS_TIME_TITLE`、`AXIS_NAIVE_TIME_TITLE` 與 `axis_time_title`（其他圖與 `test_p0_closeout.py` 仍用）；`fleet._trend_x` 的標題字面（產線頁、單一時段趨勢圖、新報告圖共用）。
  - `D7_NOTE`、`API_D7_NOTE`、`REBASE_NOTE`。
- 本批新字串（列入 G5a 盤點）：`BIND_WARNING`、`F5_HINT`、兩處說明的「，以台灣時間（+08:00）寫」、epoch 說明「…起只評資料管理宣告的產品 …；其他產品的時段不評分、不開待辦」、時間線標註「只評產品 …」、線錯誤「檢查報告沒有宣告的產品」。

---

## 5. 測試計畫

### 5.1 新檔與沿用的工具

- 新檔 `tests/test_tf3_live_side.py`（§5.3 全文）。
- 沿用（不得自己另寫一份）：`test_monitor_stream.py` 的 `_csv`、`_env`、`_epochs`、`_line`、`_run`、`_scores`、`_write`；`test_replay_workspace.py` 的 `apply`、`preview`；`test_candidate_workspace.py` 的 `APPROVAL` 與夾具 `case`。`_applied` 是 `test_replay_workspace.py` 夾具 `ready` 的複本，多「先改原模型的適用產品」一步（`ready` 是夾具、不能帶參數，所以複製；它的 10 行若改了，這裡跟著改）。
- 不 import 任何 `test_` 開頭的函式；不得在 pytest 以外 import `tests/`。
- 重複檢查（撰寫時 `grep -rn` `tests/`）：`_scorer_grades`、`_workspace_scorer`、`grades_rule`、`_mark_text`、「按 F5」沒有既有測試；D2b 只有 `test_d2b_applied_line_…`（只有產品 A，不測評分範圍）；`src-bind` 紅框由 T-D1／T-D2 測（**改它們，不另寫**）；「只收這個時間之後」預設值由 `test_unbound_own_data_line_…` 測（**改它**）、API 表單那一處在 `test_line_built_from_api_data_…` 已畫出沒綁的 API 卡片（**在它身上加斷言**，不另寫）；回退到 r0 只有 `test_replay_workspace.py::test_activation_rollback_…`（不跑自動監控、不綁來源，不重複，所以新增 T-TF3-6）；報告圖橫軸由 `test_data_management_report_axis_…` 測（**改它**）；立即檢查的回饋由 `test_page_no_longer_opens_…` 測（**加一個斷言**）。GAP-R2.1.1 §6.1 的 TE-10＝本批 T-TF3-1（e 批沿用，不另寫，§8.4）。

### 5.2 每條測試

| 名稱 | 情境 | 斷言 | WHY | 目前 | 變異目標 |
|---|---|---|---|---|---|
| T-TF3-1 `test_ttf3_1_applied_line_with_a_source_scores_only_the_declared_product`（參數化 3 條：`candidate`、`reference`、`reference_model_says_A_and_D`） | 套用的線（宣告 A），候選模型／原模型／原模型自己記 A、D；綁資料夾來源（有產品欄），資料流 60 列 A＋60 列 D（`t` 偏高 6）＋40 列 A；跑一輪 | stream epoch 是工作區評分、`grades==['A']`；D 的窗全是 `not_applicable`、A 的窗都有評；沒有任何即時待辦 | 換產品不能被報成製程偏移、叫錯人；和同一條線的檢查報告一致；兩種套用線都要（第 3 版 §6 第 3 點）；Rule 7 擇宣告的產品 | 紅 ×3 | M1（模型適用產品優先 → 第 3 條紅）、M2（沒有工作區分支 → 全紅） |
| T-TF3-2 `test_ttf3_2_applied_line_bound_before_the_upgrade_switches_to_the_declared_product_with_a_note` | 同上（候選）；第一輪用「升級前的程式」（評分者沒有 `product` → 不排除任何產品、評分摘要沒有標記；存下的 epoch 和真正升級前同形、**沒有** `grades_rule` 鍵）評 60 列 A＋60 列 D，開出 1 件即時待辦；第二輪用現在的程式，資料流多 60 列 D＋40 列 A | 舊 epoch `grades is None`、沒有 `grades_rule` 鍵；第二輪後共 2 個 stream epoch、新的 `grades==['A']`、`start_row`＝第一輪評到的位置（120，不重評）；`note` 含「只評資料管理宣告的產品 A」與「不開待辦」；`opening=True` 的說明**不含**「不開待辦」；`_mark_text` 含「只評產品 A」；新 epoch 的 D 窗（至少一個）全是 `not_applicable`；舊 epoch 的 D 段分數不變；即時待辦仍是升級前那一件（同一個 id，沒有新開） | 升級前已綁定的套用線也要生效；換區段要有說明、新開待辦的說明不自相矛盾；已評的不重評、已開的待辦不動（第 3 版 §6 第 3 點、§12 第 7 條、GAP-R2.1.1 §3.5） | 紅 | M3（評分摘要沒加標記）、M5（`_changes` 沒有 grades）、M6（`_epoch_note` 沒有那句）、M15（settings 沒存 `grades_rule`）、M18（`_mark_text` 沒有那句）、M20（`_changes` 要求舊 epoch 有 `grades_rule` 鍵）、M21（opening 時不拿掉尾句） |
| T-TF3-3 `test_ttf3_3_lines_scored_by_their_own_model_keep_their_epoch` | 建模精靈式的線（現役模型評）；第一輪把標記換成別的字，第二輪用現在的程式 | 只有 1 個 stream epoch；settings 沒有 `grades_rule` | 標記只對套用的線；其他線升級後不能換 epoch（重算 k−1 段、時間線多一個空的「評分設定改變」） | **綠**（守住現狀） | M4（標記加給所有線） |
| T-TF3-4 `test_ttf3_4_check_now_on_a_bound_line_says_to_press_f5` | 套用又綁來源的線（候選），放 60 列 A，網頁按「立即檢查這條線」（`_monitor_check_now`） | 回饋含「已檢查這條線」「5 分鐘內不重算」「按 F5 重新整理」 | 同一分頁 5 分鐘內不重算，不叫人按 F5 會以為檢查沒結果（指南 1.3 第 16 條） | 紅 | M7（不加提示） |
| T-TF3-5 `test_ttf3_5_applied_version_without_a_declared_product_is_a_line_error_not_all_products` | 假的工作區使用版本（證據不是 baseline），報告的 `declaration` 沒有 `product` | `_workspace_scorer` 拋 `ValueError`（含「宣告的產品」） | Rule 12：讀不到宣告就不能退回「評所有產品」默默評下去 | 紅（DID NOT RAISE） | M17（不擋） |
| T-TF3-6 `test_ttf3_6_bound_line_rolled_back_to_the_original_version_keeps_scoring` | 套用的線（候選）綁了來源，再回退到 r0（原登錄版本快照，報告沒有宣告）；放 60 列 A；跑一輪 | `exit_code==0`（這條線沒有錯誤）；stream epoch 是工作區評分、settings 沒有 `grades_rule`；存下的窗都有評（沒有 `not_applicable`） | (d) 不得造成退步：回退到 r0 是現有功能，本批之前照常評；不能因讀不到宣告整條停評、也不能把 r0 當成宣告產品是 'None' | **綠**（守住現狀） | M22（r0 也拋錯）、M23（標記不看有沒有產品）、M24（`_scorer_grades` 不看有沒有產品） |
| 改 T-D1（§6-2） | 沒綁的檔案來源、API 來源 | 有收起的紅框、最終鈕紅、寫「以 王小明 的名義…綁定資料來源」；紅框含「只顯示收進來的新資料」「不會補評」「不能解除」 | 第一次綁定不可逆，要先看後果 | 紅 | M8（沒綁時一般按鈕）、M9（後果少「不能解除」） |
| 改 T-D2（§6-1） | 同上三種卡片 | 所有 `src-bind` 都有 `danger` | 同上；紅色只給會寫入且不可逆的 | 紅 | M8 |
| 改 `test_unbound_own_data_line_…`（§6-3） | 自家資料的線沒綁 | 卡片上是預設值的台灣時間寫法（`+08:00`，同一個時刻）、沒有 UTC 寫法；說明含「以台灣時間（+08:00）寫」 | 試用者照畫面時間對紀錄，差 8 小時會收錯時段 | 紅 | M10（沒換）、M11（只換時差字尾、牆鐘沒換＝不同時刻） |
| 加斷言 `test_line_built_from_api_data_…`（§6-3b） | API 抓的資料建的線，沒綁的 API 卡片 | 同上：台灣時間寫法、沒有 UTC 寫法、說明含「以台灣時間（+08:00）寫」 | 工廠試點的線是用 API 接進來的（現場部署事實），`_api_form` 是主要路徑 | 紅 | M19（`_api_form` 不換） |
| 改 `test_data_management_report_axis_…`（§6-4） | 沒時區的報告、有時區且兩個生產段的報告 | 沒時區：標題含「資料未標時區」、x 照原樣；有時區：標題「時間（台灣時間）」、兩段各自的 x 是台灣時間 | C10 拿報告對現場紀錄，差 8 小時會對錯時段 | 紅 | M12（x 沒換）、M13（跨段錯位）、M14（標題沒換） |
| 加斷言 `test_page_no_longer_opens_…`（§6-5） | 沒綁來源的線按立即檢查 | 回饋沒有「按 F5」 | 提示只給綁了來源的線（第 3 版 (b)），不叫所有人按 F5 | 綠 | M16（一律加提示） |

### 5.3 測試檔全文（照抄）

```python
"""TF-3 即時這一側不誤導（試用優先 A 第一段第 3 批）WHY 測試（Rule 9）。

WHY：(d) 資料管理「套用」的線綁了資料來源後，自動監控拿那份檢查報告的模型評所有產品——一換產品就被報成製程偏移、
叫錯人；同一條線的檢查報告本來就只評宣告的產品（其他產品標 different_product）。升級前就綁好的這種線，舊的評分區段
（epoch）沿用「不排除任何產品」的設定，也要在升級後第一輪改過來。(b) 綁了資料來源的線按「立即檢查這條線」後，同一分頁
下方 5 分鐘內不重算，畫面要叫人按 F5，不能讓人以為檢查沒有結果。
"""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from health_index.deploy import bundle as bundle_mod, monitor, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.events import IncidentStore
from health_index.deploy.ingest import SourceCatalog
from health_index.deploy.replay_workspace import ReplayWorkspace
from test_candidate_workspace import APPROVAL, case  # noqa: F401（pytest 夾具）
from test_monitor_stream import _csv, _env, _epochs, _line, _run, _scores, _write
from test_replay_workspace import apply, preview

D_SHIFT = 6.0   # 產品 D 的時段 t 偏高 6 個標準差：只要被評分就一定持續超標


def _applied(case, monkeypatch, role, products=None):
    """資料管理套用的線（D2b），宣告產品 A；role＝套用候選模型或原模型；products＝原模型檔自己記的適用產品（None＝沒記）。
    綁一個有產品欄的資料夾來源。同 test_replay_workspace 的 ready 夾具，多了「先改原模型的適用產品」。"""
    old, frame, imported, root = case
    if products is not None:
        b = bundle_mod.load(str(root / "old.joblib"))
        b.applicable_products = list(products)
        bundle_mod.save(b, str(root / "old.joblib"))
    inputs = imported()
    registry = root / "registry.json"
    content = json.loads(registry.read_text())
    content["processes"][0].update(created_at="fixture-process", deleted=False, dataset="fixture", area="test")
    registry.write_text(json.dumps(content))
    w = ReplayWorkspace(old.root)
    c = w.build_candidate(w.prepare(inputs)["id"], inputs, APPROVAL)
    v = dict(source="candidate:" + c["id"], snapshot_id=inputs["snapshot_id"], start=inputs["compare_start"],
             end=inputs["compare_end"], feature_map={s: s for s in ["p", "t", "f"]}, actor="engineer",
             note="mapping checked", confirmed=True)
    monkeypatch.setattr("health_index.deploy.demo.score_timeline", lambda *a, **kw: dict(
        all_points=[dict(health_index=.91, raw_alarm=False, persisted_alarm=False, status="ok", reasons=[], start=0,
                         end=20, ts="2026-08-01T00:00:00Z", evaluated_at="2026-08-01T00:19:00Z")], window=20))
    r = w.validate(v, registry_path=registry, models_dir=root)
    assert r["declaration"]["product"] == "A"
    apply(w, preview(w, r, root, role=role), root)
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(w.root))
    folder = root / "share"
    folder.mkdir()
    cat = SourceCatalog(w.root)
    mapping = {"timestamp": "time", "features": ["p", "t", "f"], "units": {c: "unitless" for c in "ptf"},
               "timezone": "UTC", "sample_seconds": 60, "machine": "M1", "product_column": "prod", "mode": "steady"}
    spec = cat.save_spec({"kind": "file", "title": "P 線匯出檔",
                          "connection": {"folder": str(folder), "pattern": "L1*.csv",
                                         "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1,
                                                   "sheet": None}, "settle_seconds": 0},
                          "mapping": mapping}, by="王小明", reason="測試")
    cat.bind_line(registry, "P", spec["id"], machine="M1", start_after=None,
                  contract={"x_columns": ["p", "t", "f"], "units": {c: "unitless" for c in "ptf"}, "sample_seconds": 60,
                            "timezone": "UTC"}, by="王小明", reason="開始自動監控")
    key = monitor.line_key(policy.line_ref(AssetStore(str(registry)).get_process("P")))
    return SimpleNamespace(w=w, root=root, folder=folder, key=key, env=SimpleNamespace(data=str(w.root)),
                           inc=IncidentStore(str(root / "incidents.json")))


def _feed(folder, products, *, start=0, name="L1.csv", seed=5):
    """每分鐘一筆；products＝每列的產品；產品 D 的列 t 偏高 D_SHIFT。"""
    x = np.random.default_rng(seed).normal(size=(len(products), 3))
    prods = np.array(products)
    x[prods == "D", 1] += D_SHIFT
    frame = pd.DataFrame(x, columns=["p", "t", "f"])
    frame.insert(0, "time", pd.date_range("2026-10-01", periods=len(x) + start, freq="min")[start:]
                 .strftime("%Y-%m-%d %H:%M"))
    frame["prod"] = prods
    (folder / name).write_bytes(frame.to_csv(index=False).encode())


def _stored(a, epoch):
    return _scores(a.env, epoch["id"])


@pytest.mark.parametrize("role, products", [("candidate", None), ("reference", None), ("reference", ["A", "D"])],
                         ids=["candidate", "reference", "reference_model_says_A_and_D"])
def test_ttf3_1_applied_line_with_a_source_scores_only_the_declared_product(case, monkeypatch, role, products):
    """T-TF3-1 WHY（TF-3 (d)、R2.1.1-a）：套用的線綁了資料來源，資料流換成產品 D 時，D 的時段不評分、不開待辦——和同一條線
    的檢查報告（只評宣告的產品 A）一致。候選模型與原模型兩種套用線都要；原模型自己記的適用產品是 A、D 時，仍以宣告的
    A 為準（Rule 7 擇定：宣告的產品）。用模型自己的適用產品、或不排除任何產品，D 的大偏移就會開出待辦（叫錯人）。"""
    a = _applied(case, monkeypatch, role, products)
    _feed(a.folder, ["A"] * 60 + ["D"] * 60 + ["A"] * 40)
    rep = monitor.run_once(str(a.root), str(a.w.root))
    assert rep.exit_code == 0, rep.lines
    stream = [e for e in _epochs(a.env, a.key) if e["mode"] == "stream"]
    assert stream and stream[-1]["model"]["kind"] == "workspace"
    assert stream[-1]["settings"]["grades"] == ["A"]
    scores = _stored(a, stream[-1])
    in_d = [s for s in scores if 60 <= s["start"] < 120]
    in_a = [s for s in scores if s["start"] < 60 or s["start"] >= 120]
    assert in_d and all(s["status"] == "not_applicable" for s in in_d), [(s["start"], s["status"]) for s in in_d]
    assert in_a and all(s["status"] != "not_applicable" for s in in_a)
    live = [it for it in a.inc.list() if it["source_mode"] == "stream"]
    assert live == [], [(it["id"], it.get("title")) for it in live]


def test_ttf3_2_applied_line_bound_before_the_upgrade_switches_to_the_declared_product_with_a_note(case, monkeypatch):
    """T-TF3-2 WHY（TF-3 (d)「升級前已綁定的套用線也要生效」、trial_first_plan §6 第 3 點）：自動監控在設定摘要沒變時沿用
    舊 epoch 存的適用產品；升級前綁好的套用線，舊 epoch 存的是「不排除任何產品」。升級後第一輪必須換新 epoch、改成只評
    宣告的產品，並寫一句換區段的說明；已評過的列不重評、舊 epoch 的分數不改寫、升級前開出的待辦不動也不多開（GAP-R2.1.1
    §3.5）。只改 _scorer_grades、不改評分摘要（或每輪重讀、不換 epoch）都會讓這條線繼續評 D、或畫面沒有說明。
    升級前的程式用「評分者沒有宣告的產品」模擬：評分摘要、settings 與真正升級前存下的 epoch 同形（沒有 grades_rule 鍵）。"""
    a = _applied(case, monkeypatch, "candidate")
    _feed(a.folder, ["A"] * 60 + ["D"] * 60, name="L1_1.csv")
    real = monitor._workspace_scorer
    with monkeypatch.context() as m:  # 升級前的程式：評分者沒有產品 → 不排除任何產品、評分摘要沒有規則標記
        m.setattr(monitor, "_workspace_scorer", lambda c, p: {**real(c, p), "product": None})
        assert monitor.run_once(str(a.root), str(a.w.root)).exit_code == 0
    [old] = [e for e in _epochs(a.env, a.key) if e["mode"] == "stream"]
    assert old["settings"]["grades"] is None and "grades_rule" not in old["settings"]
    [before] = [it for it in a.inc.list() if it["source_mode"] == "stream"]  # 升級前拿 A 的模型評 D 開出的待辦
    old_d = [(s["start"], s["status"]) for s in _stored(a, old) if s["start"] >= 60]
    assert old_d and any(st != "not_applicable" for _, st in old_d)
    reached = max(s["end"] for s in _stored(a, old))
    _feed(a.folder, ["D"] * 60 + ["A"] * 40, start=120, name="L1_2.csv")
    rep = monitor.run_once(str(a.root), str(a.w.root))
    assert rep.exit_code == 0, rep.lines
    stream = [e for e in _epochs(a.env, a.key) if e["mode"] == "stream"]
    assert len(stream) == 2 and stream[-1]["settings"]["grades"] == ["A"]
    new = stream[-1]
    assert int(new["start_row"]) == reached == 120  # 從上次評到的位置接著評，已評的不重評
    assert "只評資料管理宣告的產品 A" in (new.get("note") or "") and "不開待辦" in new["note"]
    opening = monitor._epoch_note(new["reason"], new["changes"], new["started_at"], opening=True, mode="stream")
    assert "只評資料管理宣告的產品 A" in opening and "不開待辦" not in opening  # 新開待辦的第一筆歷程不能說「不開待辦」
    assert "只評產品 A" in monitor._mark_text(new)  # 產線頁時間線換區段處的標註
    d_new = [s for s in _stored(a, new) if 120 <= s["start"] < 180]
    assert d_new and all(s["status"] == "not_applicable" for s in d_new), [(s["start"], s["status"]) for s in d_new]
    assert [(s["start"], s["status"]) for s in _stored(a, old) if s["start"] >= 60] == old_d  # 舊分數不改寫
    assert [it["id"] for it in a.inc.list() if it["source_mode"] == "stream"] == [before["id"]]  # 不重開、不多開


def test_ttf3_3_lines_scored_by_their_own_model_keep_their_epoch(tmp_path, monkeypatch):
    """T-TF3-3 WHY（TF-3 (d) 只對套用的線加規則標記）：建模精靈建的線（用自己的現役模型評）評分範圍沒有變，升級後不能
    因為多了標記而換 epoch（換 epoch 會從游標往前重算 k−1 段的連續計數、產線頁時間線多一個沒有內容的「評分設定改變」）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 120)))
    with monkeypatch.context() as m:
        m.setattr(monitor, "APPLIED_GRADES_RULE", "before_tf3", raising=False)
        assert _run(env).exit_code == 0
    _write(line.folder, _csv(range(0, 180)))
    assert _run(env).exit_code == 0
    stream = [e for e in _epochs(env, line.key) if e["mode"] == "stream"]
    assert len(stream) == 1 and "grades_rule" not in stream[0]["settings"]


def test_ttf3_4_check_now_on_a_bound_line_says_to_press_f5(case, monkeypatch):
    """T-TF3-4 WHY（TF-3 (b)、試用指南 1.3 第 16 條）：綁了資料來源的線按「立即檢查這條線」後，下方「完整趨勢與逐段證據」
    5 分鐘內不重算，同一分頁看到的還是舊的；回饋要叫人按 F5，不能只說「已檢查」讓人以為結果就在下面。"""
    from frontend import demo_app as ui
    a = _applied(case, monkeypatch, "candidate")
    _feed(a.folder, ["A"] * 60)
    reg, inc = str(a.root / "registry.json"), str(a.root / "incidents.json")
    for k, v in (("_MODELS_DIR", str(a.root)), ("_REGISTRY", reg), ("_INCIDENTS", inc), ("_DATA_DIR", str(a.w.root))):
        monkeypatch.setattr(ui, k, v)
    msg = str(ui._monitor_check_now(1, {"process_id": "P", "offline_binding": True}))
    assert "已檢查這條線" in msg and "5 分鐘內不重算" in msg and "按 F5 重新整理" in msg, msg


def test_ttf3_5_applied_version_without_a_declared_product_is_a_line_error_not_all_products():
    """T-TF3-5 WHY（Rule 12、TF-3 (d)）：讀不到宣告的產品就不知道該評哪些時段；不能退回「不排除任何產品」默默評下去
    （那正是要修的叫錯人）。這條線本輪記錯誤、不評分（_process_line 把 ValueError 轉成這條線的設定錯誤）。"""
    view = {"binding": {"id": "b1", "revision": 1, "evidence": None},
            "report": {"artifacts": {"reference": {"path": "m.joblib"}}, "declaration": {"feature_map": None}}}
    c = SimpleNamespace(ws=SimpleNamespace(current=lambda _reg, _pid: view, root=Path("ws")), registry="registry.json")
    with pytest.raises(ValueError, match="宣告的產品"):
        monitor._workspace_scorer(c, {"id": "P"})


def test_ttf3_6_bound_line_rolled_back_to_the_original_version_keeps_scoring(case, monkeypatch):
    """T-TF3-6 WHY（TF-3 (d) 不得造成退步）：回退到 r0（首次切換前的原登錄版本快照）的線，檢查報告是快照紀錄，本來就沒有
    宣告的產品。這種線又綁了資料來源時，照舊用原登錄模型評分（評分範圍＝原模型自己的適用產品，與本批之前相同），
    不能因為讀不到宣告就整條停評，也不加規則標記（升級後不換 epoch）。"""
    a = _applied(case, monkeypatch, "candidate")
    registry = a.root / "registry.json"
    r0 = a.w.history(registry, "P")[-1]
    assert r0["revision"] == 0 and r0["evidence"]["kind"] == "baseline"
    back = a.w.prepare_change(registry, a.root, rollback_id=r0["id"])
    a.w.commit_change(back["id"], registry, a.root, dict(actor="engineer", note="回退到原登錄版本", confirmed=True,
                                                         ack_time_regression=True))
    _feed(a.folder, ["A"] * 60)
    rep = monitor.run_once(str(a.root), str(a.w.root))
    assert rep.exit_code == 0, rep.lines
    stream = [e for e in _epochs(a.env, a.key) if e["mode"] == "stream"]
    assert stream and stream[-1]["model"]["kind"] == "workspace" and "grades_rule" not in stream[-1]["settings"]
    scored = _stored(a, stream[-1])
    assert scored and all(s["status"] != "not_applicable" for s in scored), [(s["start"], s["status"]) for s in scored]
```

修訂者實跑（這一份全文）：未改的複本 6 紅 2 綠；照修訂後的 §3.2～§3.5 改完 8 條全綠（約 8 秒）。

### 5.4 變異測試（撰寫時在試作複本實跑 M1–M18 全被抓到；修訂者對修訂後的測試重跑 M3、M4、M5、M9、M15，新增 M19–M24，全被抓到；其餘沒重跑——抓它們的測試或斷言沒改，實作者照 §3.7 第 4 點逐個做；沒有已知存活的變異）

| # | 變異 | 抓到的測試 |
|---|---|---|
| M1 | `_scorer_grades` 的工作區分支移到 `applicable_products` 之後（模型自己的適用產品優先） | T-TF3-1[reference_model_says_A_and_D] |
| M2 | 拿掉工作區分支（照舊回 None） | T-TF3-1[candidate] |
| M3 | 評分摘要不加 `*rule`（只改 `_scorer_grades`） | T-TF3-2 |
| M4 | `rule = [APPLIED_GRADES_RULE]`（所有線都加） | T-TF3-3 |
| M5 | `_changes` 不產生 `grades` 一項 | T-TF3-2 |
| M6 | `_epoch_note` 沒有 grades 那一句 | T-TF3-2 |
| M7 | `tail = ""`（不加 F5 提示） | T-TF3-4 |
| M8 | `_bind_row` 沒綁時照舊回一般按鈕 | T-D1 |
| M9 | `BIND_WARNING` 少「綁了就不能解除」 | T-D1 |
| M10 | `_start_value` 原樣回傳 | `test_unbound_own_data_line_…` |
| M11 | `_start_value` 用 `tz_localize(None).tz_localize("Asia/Taipei")`（只換字尾，時刻差 8 小時） | `test_unbound_own_data_line_…` |
| M12 | 報告圖 x 照舊用 `p['timestamp']` | `test_data_management_report_axis_…` |
| M13 | 報告圖 x 用 `xs[:len(items)]`（跨生產段錯位） | 同上 |
| M14 | 報告圖標題照舊 `cw.axis_time_title(...)` | 同上 |
| M15 | settings 不存 `grades_rule` | T-TF3-2 |
| M16 | `tail = F5_HINT`（沒綁來源的線也加） | `test_page_no_longer_opens_…` |
| M17 | `_workspace_scorer` 讀不到宣告的產品時不擋 | T-TF3-5 |
| M18 | `_mark_text` 沒有 grades 那一支 | T-TF3-2 |
| M19 | `_api_form` 的 `src-start` 照舊用 `defaults.get("start_after")`（只改 `_form`） | `test_line_built_from_api_data_…`（§6-3b） |
| M20 | `_changes` 的條件多 `"grades_rule" in os_ and`（要求舊 epoch 有這個鍵） | T-TF3-2 |
| M21 | `_epoch_note` 的 grades 分支 `opening=True` 時照樣接「；其他產品的時段不評分、不開待辦」 | T-TF3-2 |
| M22 | `_workspace_scorer` 讀不到產品一律拋錯（拿掉 baseline 的判斷） | T-TF3-6 |
| M23 | `rule = [APPLIED_GRADES_RULE] if scorer["kind"] == "workspace" else []`（不看有沒有產品） | T-TF3-6 |
| M24 | `_scorer_grades` 的工作區分支不看有沒有產品（r0 回 `['None']`） | T-TF3-6 |

---

## 6. 既有測試要改的期望值

每條在測試的 docstring 或註解寫「期望值改變（TF-3 …）」與原因。下面是撰寫時試作的改法（試作後全綠；在未改的程式上 6-1～6-4 與 6-3b 紅）；6-1～6-3、6-3b 照修訂後的寫法由修訂者再跑過（修訂後綠、未改的程式紅）。

**6-1 `tests/test_ui_common_g1.py::test_td2_red_only_on_buttons_that_write_never_on_navigation`**
- 原期望：已綁定時 `src-bind` 紅、**沒綁時不紅**（「綁新來源不會讓任何資料不再評」）。
- 新期望：三種卡片（已綁、沒綁、沒綁的 API）的 `src-bind` 都紅。
- 原因：第一次綁定不可逆，且綁了之後產線頁看不到綁定前那份資料的歷史、還沒評過的不補評——原理由只看了資料流那一半（第 3 版 §3.2 TF-3 (a)、§11 D1）。改法：
  ```python
      # 期望值改變（TF-3 (a)）：第一次綁定也是紅色——綁了不能解除、產線頁看不到綁定前那份資料的歷史、還沒評過的不補評
      # （原寫「沒綁時不紅：綁新來源不會讓任何資料不再評」只看了資料流，沒看到歷史那一半）
      for view in ("source_bound", "source_unbound", "source_api_unbound"):
          assert all("danger" in b.className for b in _by_type(views[view], "src-bind")), view
  ```
  （取代原本 `# 已綁定時的 src-bind 紅、沒綁時不紅…` 那一行註解與兩行斷言。）

**6-2 `tests/test_ui_common_g1.py::_dynamic_views` 與 `test_td1_two_step_danger_actions_hide_the_final_button_and_name_the_actor`**
- `_dynamic_views` 的 dict 在 `"source_unbound"` 之後加一個畫面：`"source_api_unbound": ds.source_card(_source_info(False, tmp_path, api=True), where="fleet", actor=actor),`（`_source_info` 本來就支援 `api=True` 沒綁的情況）。T-N4、T-D2 會一起走到它（試作綠）。
- T-D1 的 `cases` 最後加 `("src-bind", views["source_unbound"], "綁定資料來源"), ("src-bind", views["source_api_unbound"], "綁定資料來源")`；函式最後加：
  ```python
      # TF-3 (a)：第一次綁定的紅框寫明三個後果（只顯示新資料、看不到歷史；還沒評過的不補評；不能解除）
      for view in (views["source_unbound"], views["source_api_unbound"]):
          text = str(_danger_details(view, "src-bind")[0])
          assert "只顯示收進來的新資料" in text and "不會補評" in text and "不能解除" in text
  ```
- 原因：同 6-1；T-D1 本來就是「危險動作要先展開看後果、寫以誰的名義」的測試，第一次綁定加進同一張表，不另寫平行的一條（`specs/README.md` 規則 6）。

**6-3 `tests/test_data_sources_ui.py::test_unbound_own_data_line_offers_form_with_snapshot_defaults`**
- 原期望：`info["defaults"]["start_after"] in text`（畫面上是 UTC 寫法 `…+00:00`）。
- 新期望（取代那一行）：
  ```python
      shown = pd.Timestamp(info["defaults"]["start_after"]).tz_convert("Asia/Taipei").isoformat()
      assert shown.endswith("+08:00") and info["defaults"]["start_after"].endswith("+00:00")
      assert "還沒有綁資料來源" in text and "綁定資料來源" in text and shown in text
      assert info["defaults"]["start_after"] not in text and "以台灣時間（+08:00）寫" in text
  ```
  docstring 最後加：「期望值改變（TF-3 (c)）：預設值以台灣時間寫（同一個時刻、帶 +08:00），不再顯示 UTC 寫法——試用者照畫面時間對操作紀錄，差 8 小時會收錯時段。」
- 第二行的 `endswith("+00:00")` 是確認夾具的預設值真的是 UTC（不然這條測不到換算）；夾具改了時區就停下回報。

**6-3b `tests/test_api_sources_ui.py::test_line_built_from_api_data_binds_the_same_api_and_moves_to_a_new_revision`（加斷言，不改原期望）**
- `assert "src-folder" not in text and TOKEN not in text` 之後、`out = ds.bind_action(` 之前加：
  ```python
      # TF-3 (c)：API 表單的「只收這個時間之後」也以台灣時間寫（同一個時刻、帶 +08:00），不顯示 UTC 寫法——工廠的線走 API
      shown = pd.Timestamp(info["defaults"]["start_after"]).tz_convert("Asia/Taipei").isoformat()
      assert shown.endswith("+08:00") and info["defaults"]["start_after"].endswith("+00:00")
      assert shown in text and info["defaults"]["start_after"] not in text and "以台灣時間（+08:00）寫" in text
  ```
- 原因：§3.4(2) 改兩個呼叫處，6-3 只測檔案來源；`test_ui_common_g1._source_info` 的預設值本來就是 `+08:00`，抓不到 `_api_form` 沒換（M19）。後面 `bind_action` 照舊送 `info["defaults"]["start_after"]`（UTC 寫法，同一個時刻），不改。修訂者實跑：未改的程式上紅在 `shown in text`（夾具的預設值是 `…+00:00`，畫面是 UTC），修訂後綠。不另開測試函式（`specs/README.md` 規則 6）。

**6-4 `tests/test_p0_closeout.py::test_data_management_report_axis_follows_data_timezone`**
- 原期望：有時區 → 標題 `== cw.AXIS_TIME_TITLE`（「資料時間（UTC；台灣時間＝UTC＋8 小時）」）。
- 新期望：有時區 → 標題「時間（台灣時間）」、不含 UTC，x 是台灣時間的牆鐘，兩個生產段各自正確；沒時區 → 標題含「資料未標時區」、x 照原樣。改法：`from frontend import data_workspace as view`（拿掉不再用的 `candidate_workspace as cw`）；內部函式 `report(ts)` 改成 `report(ts, segments=None)`、點的 `segment=(segments or [0] * len(ts))[i]`（`for i, t in enumerate(ts)`）；`axis(rendered)` 換成回整張圖的 `fig(rendered)`；最後四行換成：
  ```python
      naive = fig(view.report_view(report(["2026-01-03 20:00:00", "2026-01-03 21:00:00"])))
      assert "UTC" not in naive.layout.xaxis.title.text and "資料未標時區" in naive.layout.xaxis.title.text
      assert list(naive.data[0].x) == ["2026-01-03 20:00:00", "2026-01-03 21:00:00"]  # 沒有時區：照原樣，不猜
      aware = fig(view.report_view(report(["2026-02-03T13:00:00+00:00", "2026-02-03T14:00:00+00:00"], segments=[0, 1])))
      assert aware.layout.xaxis.title.text == "時間（台灣時間）" and "UTC" not in aware.layout.xaxis.title.text
      assert [list(t.x) for t in aware.data] == [["2026-02-03 21:00:00"], ["2026-02-03 22:00:00"]]  # 兩個生產段各畫各的
  ```
  docstring 最後加：「期望值改變（TF-3 (c)）：有時區時橫軸直接畫台灣時間、標「台灣時間」（與產線頁、單一時段趨勢圖同口徑）——C10 要拿報告對照現場紀錄，差 8 小時會對錯時段。」
- 原因：第 3 版 §3.2 TF-3 (c)。同檔 `:146`、`:323`、`:348` 一帶鎖 `AXIS_TIME_TITLE` 與其他圖，不改。

**6-5 `tests/test_monitor_static.py::test_page_no_longer_opens_cases_and_says_who_does`（加一個斷言，不改原期望）**
- `assert "新開 3 件" in msg and len(s.inc.list()) == 3` 之後加：
  ```python
      assert "按 F5" not in msg  # TF-3 (b)：提示只給綁了資料來源的線；沒綁的線下方完整趨勢算的是同一份固定資料，立即檢查不會改變它
  ```

**不改、但第 3 版或 GAP 點名「會受影響」的**：`test_monitor_stream.py::test_d2b_applied_line_with_a_source_scores_new_data_with_the_workspace_model`——理由見 §2.5（資料流全是宣告的 A，結果不變；試作綠）。實作時紅了 → 不改期望值，停下查（代表評分範圍以外的東西被改到）。

---

## 7. 行為驗證（第二位檢查者在隔離環境實際操作；port **8340**）

撰寫時**沒有開瀏覽器**（NOT VERIFIED 於瀏覽器）；下面的「預期」是撰寫時在試作複本直接呼叫畫面函式、與 §3 的畫面文字原文。看到不同就記下。

### 7.1 隔離、資料與啟動

1. 建 `<V>`（自己暫存區下的**絕對路徑**）。**不得**指向 repo `data/`、不得用相對路徑、不得建 junction／symlink。開始與結束各記一次 `D:\` 根目錄與 repo 根目錄的清單（`D:\tmp` 是使用者原有的），結束時比對沒有多出東西。
2. 產生模擬資料：`mkdir <V>\sim`；repo 根目錄 `.venv\Scripts\python.exe docs\handoff\tools\trial_sim\gen_data.py <V>\sim`、`.venv\Scripts\python.exe docs\handoff\tools\trial_sim\gen_feed2.py <V>\sim docs\handoff\tools\trial_sim`（`trial_sim/README.md`）。
3. 啟動腳本照 TF-2 規格 §7.1 第 4 步（`verify_tf2_server.py` 改名 `verify_tf3_server.py`，內容相同：先設 `HEALTH_INDEX_DATA_DIR=<V>\ws`、`HEALTH_INDEX_MODELS_DIR=<V>\models` 再 import `demo_app`，assert 兩者在 `<V>` 下，印 PID）。工作目錄 `<V>`、`PYTHONPATH` 用 repo 的絕對 Windows 路徑（`D:/奇美/PIMS資料分析/src;D:/奇美/PIMS資料分析`）。背景執行 `… verify_tf3_server.py <V> 8340`，記下 PID；結束時只停這個 PID。
4. 自動監控「跑一輪」用同一組環境變數（`HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 指到 `<V>` 下）在另一個命令跑：`"D:/奇美/PIMS資料分析/.venv/Scripts/python.exe" -m health_index.deploy.monitor run-once`（`docs/guides/deploy_guide.md` 第 175 行的指令；可加 `--line <產線代號>`），或在網頁按「立即檢查這條線」。

### 7.2 操作路徑與預期

**A. 建模精靈建的線（(a)(b)(c) 起點）**

1. 資料管理匯入 `<V>\sim\L1_2026-09.csv`（照 `trial_sim/README.md` 的匯入設定，製程參數 FI503、FIC101 等）→ 監控設定新增監控製程 → 精靈：第②關用「進階：自選連續區間」[0, 5700]（TF-2 規格 §7.2 第 7 步；照預設的自動建議啟用不了）→ 建模 → 啟用（效能未驗證）。**再照同樣步驟建第 2 條線**（同一份資料版本、自己建模、啟用；**不綁**來源），C 段要用它（驗證報告只能套用回報告所用模型的那條線：`validate` 取原模型的 `process_id`、`prepare_change` 取 `report['process_id']`，使用者不能選；第 1 條線綁了來源，不能拿來看「第一次綁定」）。
2. 第⑤關「之後的新資料從哪裡來？」：資料夾、檔名、等待秒數照常；**「只收這個時間之後」預設值是 `2026-09-11T12:59:00+08:00`**（不是 `…04:59:00+00:00`），右邊說明「（預設＝建模資料的最後一筆，以台灣時間（+08:00）寫；中間沒人看過的資料也會收進來評）」。
3. 下面**沒有**一般的「綁定資料來源」按鈕，只有收起的「綁定資料來源…」；點開是紅框，第一段：「綁定之後：(1) 這條線的產線頁「完整趨勢與逐段證據」改成只顯示收進來的新資料，看不到綁定前畫面上那份資料（建模或檢查用的資料）的歷史；(2) 自動監控之後只評收進來的新資料，那份資料裡還沒評過的部分不會補評；(3) 綁了就不能解除，畫面上沒有「解除綁定」。要看歷史、要補評，請在綁定之前做完。」；設定人欄已帶頁首姓名，紅色按鈕「以 〔姓名〕 的名義綁定資料來源」；把姓名清空 → 按鈕變「請先填姓名，再綁定資料來源」並停用。（先**不要**按，留到第 5 步。）
4. 產線頁「趨勢與異常」→「資料來源」一節：同第 2、3 步的畫面（同一張卡）。
5. （第 1 條線）資料夾填 `<V>\feed`（先建好、空的），理由填「TF-3 驗證」，按紅色按鈕 → 「已綁定資料來源／只收 2026-09-11 12:59（台灣時間） 之後的資料。…」（`_bound_message`，既有）。把 `<V>\sim\L1_2026-10a.csv` 複製進 `<V>\feed`。
6. 產線頁下方按「立即檢查這條線」→ **預期**：「已檢查這條線／…。結果已寫入待辦清單。這一區 5 分鐘內不重算；要看最新結果請按 F5 重新整理。」；同一分頁時間線仍是舊的（既有行為，不是本批的範圍）；按 F5 後時間線出現收進來的資料。
7. 沒綁來源的第 2 條線按「立即檢查這條線」→ 回饋**沒有**「按 F5」那句。

**B. 檢查報告圖（(c)）**

8. 資料管理：選 `L1_2026-10a.csv` 匯入的資料版本 →「用原模型檢查」（機台 L1、產品 A，模型選**第 2 條線**的現役版本）→ 報告的健康度圖：**橫軸標題「時間（台灣時間）」**，刻度落在 09-11 13:00 ～ 09-12 18:59 一帶（`L1_2026-10a.csv` 的台灣時間，`trial_sim/README.md`），不是 05:00 ～ 10:59；hover 第一行與最後一行是同一個台灣時間；點紅點仍帶出「看單一時段是哪些參數偏了」（G4b，不變）。「② 查看已保存的資料」的曲線仍標「資料時間（UTC；台灣時間＝UTC＋8 小時）」（本批不改）。

**C. 套用的線（(d)）**——檢查點 1 走查第 10 步同一條路；這條路今天沒有在畫面上走過（`trial_first_plan.md` §2「沒測到的部分」），做不到就照 §10-5 記下、改用 pytest 的 T-TF3-1 為準。

9. 用第 8 步的報告「保留原模型，驗證並換首頁使用的資料」→ 驗證（選 `L1_2026-10a.csv` 的資料版本、核對對應）→ 套用（對象自動是第 2 條線，r1）。
10. 第 2 條線在「資料來源」綁資料夾 `<V>\feed2`（先建好、空的；紅框同第 3 步，(1) 的「綁定前畫面上那份資料」此時是檢查報告的資料版本）。把 `<V>\sim\L1_2026-10b.csv`（09-12 19:00 起 6 小時產品 B／steady、1 小時 B／transition、90 分鐘 A／steady）複製進 `<V>\feed2` → 跑一輪自動監控。
11. **預期**：首頁第 2 條線旁藍色小字「MM/DD HH:MM 起評分方式改為「即時資料流」；MM/DD HH:MM 起改用 工作區 r1（原模型） 評分（原 （無））：之後的新資料用新版本評分（連續超標次數用新版本從前幾段重算）；同一段異常併入原待辦，不另開；MM/DD HH:MM 起只評資料管理宣告的產品 A；其他產品的時段不評分、不開待辦」（§3.2(7)；第一次綁定的 epoch 是鏈頭，時間線上**沒有**換區段標註，§3.2(8)）；產線頁時間線上產品 B 那 6 小時**不評分**（狀態列寫跳過的段與原因，沒有紅點），待辦清單沒有因產品 B 新開的待辦；換線過渡那 1 小時本來就不評分（非穩態，`steady_only`）；換回 A 之後的 90 分鐘照常評。依檢查報告開的待辦（D6）照舊。燈號在產品 B 期間沿用換線前的狀態（R2.1.1-e 才改，§1）。
12. 停伺服器（只停自己的 PID）；確認 `data/workspace/catalog.sqlite3` sha256 不變、`data/models` 不存在、`D:\` 與 repo 根目錄清單和開始時相同。

---

## 8. 文件

順序：§8.1 手冊 →（§8.2 指南留給檢查點 2）→ §8.3 devlog 與 devlog 索引 → §8.4 設計註記與 `user_choices.md` → 重產文件索引 → 第 1 個 commit → §8.5 交接檔 → 第 2 個 commit（§8.6）。

### 8.1 操作手冊 `docs/operator_manual.html`（第 1 個 commit）

三處各加一句（只加這些；新句子不含 `test_line_page_l1.py::_BANNED` 的字，也不含 `test_ui_residue_g2.py` 禁的舊說法，加完跑這兩個測試檔）：

1. 04 節「連續監控模型的五步手順」第 5 步（「完成後按「查看健康指標 →」」）那一段最後加：「第⑤關下方「之後的新資料從哪裡來？」可以綁資料來源（只有用資料管理資料版本建模的線能綁）：按「綁定資料來源…」會展開紅框，寫明綁定之後只顯示收進來的新資料、看不到綁定前那份資料的歷史、那份資料裡還沒評過的部分不會補評、不能解除；填設定人與理由，再按紅色的「以 〔姓名〕 的名義綁定資料來源」才會綁。要看歷史、要補評，請在綁定之前做完。「只收這個時間之後」的預設值以台灣時間（+08:00）寫；自己填時也要寫時差。」
2. 03 節「換線回來的那一段」裡「**即時資料流的產線：**」那一段最後加：「按「立即檢查這條線」之後，下方這一區 5 分鐘內不重算，畫面會提示按 F5 重新整理才看得到這次檢查的結果。資料管理「套用」的線綁了資料來源時，只評套用時檢查報告宣告的產品，其他產品的時段不評分、不開待辦；本功能上線前就綁好的這種線，上線後自動監控第一輪起照這個規則，首頁小字寫「…起只評資料管理宣告的產品 …」。回退到「原登錄版本」的線沒有宣告的產品，照原登錄模型的範圍評。」
3. 資料管理「執行檢查，保存報告供回看」那一步第二段（「要知道是哪些參數偏了：…」）之前加一句：「報告健康度圖的橫軸是台灣時間（資料沒標時區時照原樣，標「資料未標時區」）。」（同節「核對意義，保存資料版本」的「圖與保存摘要用 UTC 顯示」講的是資料版本曲線，照舊。）

### 8.2 試用指南 `docs/guides/restricted_network_trial.md`（**留到檢查點 2**，前例 TF-1、TF-2）

本批不改指南（第 3 版 §3.4：指南跟著程式版本走，檢查點 2 照當時畫面驗過再改）。在 devlog「已知限制／留給檢查點 2 指南更新」與 `progress_log.md` 那一列列出下面各處（**以文字搜尋定位**，行號只供參考；撰寫時在 `4dae940` 的指南找到）。搜尋字：「沒有警告」「勾確認」「不能解除」「F5」「UTC」「+00:00」「只收這個時間之後」「套用」。講別的批（卡值、停送、TF-4）的不要列。

1. 「先看這裡」**綁資料來源**（約 L61）：「綁了不能解除，畫面也還沒有警告」→ 改成畫面在綁之前用紅框寫明（仍不能解除）。
2. 1.3 第 10 條（約 L238–240）「檢查報告圖的橫軸是 UTC…」：報告圖改台灣時間（TF-3）；「② 查看已保存的資料」曲線仍是 UTC 那半句保留。
3. 1.3 第 14 條（約 L259–263）：「畫面也沒有警告」、「之後：預計下一版在綁之前加警告、**要勾確認才能綁**」→ 改成紅框兩步（**畫面是紅框兩步，不是指南原寫的勾確認**，§11 D1；交付時主代理順口告訴使用者）；「另外：資料管理「套用」的線…其他產品的時段也會拿原本那個產品的模型評分…（NOT VERIFIED）。預計下一版修正。」→ 已修正：只評宣告的產品；燈號在跑別的產品時沿用換線前的狀態（R2.1.1-e 前），試用者自己知道在跑哪個產品。
4. 1.3 第 16 條（約 L269–272）：「之後：下一版只會在按「立即檢查這條線」後加一句提示」→ 已加（原文 `F5_HINT`）；同分頁自動更新仍未排進。
5. 1.3 第 17 條（約 L273–276）「「只收這個時間之後」的預設值是 UTC 寫法」→ 已改成台灣時間（+08:00）；「自己填時要寫時差；沒寫會被擋下」保留。
6. 6.1（約 L925–926）「下一版只會在按「立即檢查這條線」後加一句提示要按 F5」→ 已加。
7. 6.3 第 2 步（約 L959）「設定人、理由，按「綁定資料來源」」→ 「按「綁定資料來源…」展開紅框，看過後果，再按紅色的「以 〔姓名〕 的名義綁定資料來源」」；「綁了之後會看到…」清單（約 L972）的 UTC 那一點刪掉或改成「預設值以台灣時間寫」。
8. API 綁定（約 L1046）「「綁定 API 資料來源」→「綁定資料來源」」→ 同第 7 點的紅框兩步。
9. 約 L1081、L1289「報告圖的橫軸是 UTC」→ 台灣時間。

約 L799 的資料版本曲線 UTC、L1040／L1066 的 API 時間參數 ISO UTC：不是本批，不列。

### 8.3 devlog `docs/devlog/<實作當天>.md` 一節與 devlog 索引（第 1 個 commit）

當天的檔已存在 → 檔尾加一節 `# TF-3 即時這一側不誤導（試用優先 A 第一段第 3 步）`；不存在 → 新建（第一行 `# <日期> — 即時這一側不誤導（TF-3）`，空一行後寫「設計：docs/handoff/trial_first_plan.md §3.2；規格 docs/handoff/specs/TF-3.md。」）。小節「做了什麼／與規格不同之處／驗證／已知限制」：

- 做了什麼：(a)～(d) 各一句；三個擇定（紅框兩步、只改顯示、宣告的產品優先＋只對套用〔有宣告產品〕的線加評分摘要標記）各一句理由；回退到 r0 的線照舊（快照沒有宣告）；刪掉本批讓它沒有呼叫者的 `wb_button`；偵測器數學、`_run_view`、綁定的不可逆性不改。
- 與規格不同之處：試用指南 1.3 第 14 條原本預告「要勾確認才能綁」，實際做成紅框兩步（§11 D1，第 3 版授權施工圖擇一），檢查點 2 改寫指南。其他照實寫（沒有就寫「無」）。
- 測試：新增 6 個函式 8 條（各寫「既有測試沒有覆蓋這一點」）；改 4 條既有測試的期望值、2 條加斷言（理由）；`test_d2b_…` 不改的理由；重複檢查對應（§5.1）。
- 驗證：先紅 11 條、修正後全綠、受影響測試檔與通過數、全套通過數、mypy 淨新增 0、變異 M1–M24、兩位獨立驗證者結論、行為驗證（port 8340）看到的文字。
- 已知限制：同分頁自動更新與殘留證據卡（TF-4 或 P3-7）；套用的線在跑別的產品時燈號沿用換線前的狀態（R2.1.1-e）；回退到 r0 又綁來源的線照原登錄模型的範圍評、從套用版本回退時說明只有換模型句（§10-9）；資料版本曲線、候選比較圖、驗證區圖仍是 UTC 橫軸；升級前用套用版本評別的產品已開的待辦不動；§8.2 檢查點 2 指南待辦（逐條原文）。
- **G5a 盤點**：§4 最後一項列的新字串。
- 使用者資料：sha256 不變、`data/models` 不存在。

**devlog 索引 `docs/devlog/README.md`**：照 `batch_protocol.md` §7。重產 `docs/index.html`：`.venv/Scripts/python.exe tools/build_docs_index.py`，再跑 `--check`（前例 TF-1／TF-2 §8.4）。

### 8.4 設計註記與使用者選擇紀錄（第 1 個 commit；短雜湊可在第 2 個 commit 補，devlog 寫明）

- `docs/handoff/designs/p1/uiflow_design_final.md` §1.3 危險動作表「資料來源「重新開始收」、已綁定時改綁」那一列（約第 67 行）後加：「→ TF-3（<短雜湊>）起**第一次綁定也是兩步紅框**（後果：只顯示收進來的新資料、看不到綁定前那份資料的歷史、還沒評過的不補評、不能解除）；T-D2 的「沒綁時不紅」改掉（試用優先 A 第一段，`specs/TF-3.md` §11 D1）。」§12 T-D2 那一列（約第 335 行）同樣補「（TF-3 起含沒綁時的 `src-bind`）」。
- `docs/handoff/designs/p3/gap/GAP-R2.1.1_not_monitored_todo.md`：§1.2 R2.1.1-a 那一列最後、§3.3「燈號」第 7 點最後、§6.1 TE-10 那一列最後，各加「→ 已由 TF-3（<短雜湊>）先做：`_scorer_grades` 對工作區評分者回 `[declaration.product]`，評分摘要加 `APPLIED_GRADES_RULE`（只對有宣告產品的套用線；回退到 r0 的快照沒有宣告，照舊），換區段寫說明；TE-10＝`tests/test_tf3_live_side.py::test_ttf3_1_*`（候選、原模型、原模型記 A、D 三種）與 `test_ttf3_2_*`（升級前已綁定），r0 由 `test_ttf3_6_*` 守。e 批改用 `buildable.covered_of` 時**沿用這兩條、不另寫**，`covered_of` 對套用的線必須排在模型的 `applicable_products` 之前（D3）。」§6.5 那一段的 `test_d2b_…` 加註「（TF-3 實跑：資料流只有宣告的產品，期望值不需改）」。
- `docs/design/user_choices.md` Q-M1「改了會影響什麼」最後一句（「R2.1.1-e 會把 D2b 的線…改成只評宣告的那個產品…（已決定、還沒做；見 R2.1.1-Q2）」）改成「…改成只評宣告的那個產品，與同一條線的檢查報告一致，已開的待辦不動——**已由 TF-3（<短雜湊>）先做**（試用優先 A 第一段，`trial_first_plan.md` §5 Q-M1 列；升級前已綁好的線，升級後第一輪起生效）。」動工時 `git status --short docs/design/user_choices.md`：**有別人未 commit 的改動 → 不要改這個檔**，在 `progress_log.md` 那一列註明「user_choices.md Q-M1 待同步（TF-3）」，交主代理。

### 8.5 交接檔（第 2 個 commit）

下面的 `<短雜湊>`＝第 1 個 commit（7 碼），不得留佔位字串。這些檔有別的代理在改：動工時看狀態，已有 TF-3 的列就改那一列，沒有就照當時格式加；不要動別人的段落。

- `docs/handoff/README.md` §2.2：TF-3（A3）那一列狀態改 `✅ <短雜湊>`。
- `docs/handoff/progress_log.md` 表格第一列之前加一列：`| <日期> | Codex（或 Claude） | TF-3 即時這一側不誤導 | <短雜湊> | <全套 pytest 通過數> | 新增 8 條、改 4 條既有測試期望值＋2 條加斷言；擇定：紅框兩步（畫面是紅框兩步，不是指南原寫的勾確認；交付時告訴使用者）／只改顯示／宣告的產品（r0 照舊）；(d) 退路未觸發；<獨立複審結論一句>；指南待檢查點 2（共 N 處）；<user_choices.md 已改／待同步>；檢查點 1 走查第 7、10 步驗本批 |`。
- `docs/handoff/checkpoint.md`：改寫成「TF-3 完成（<短雜湊>），下一步檢查點 1」。
- `docs/handoff/specs/README.md` 狀態表：TF-3 那一列（審查後由主代理加）「審查」欄最後加「；已實作 `<短雜湊>`」。
- §8.4 若延到這個 commit：補上短雜湊。

### 8.6 兩個 commit（前例 17a、TF-1、TF-2）

**第 1 個 commit**（程式、測試、產品文件）：§0「預估改動檔案」的 4 個程式檔、`tests/test_tf3_live_side.py`、`tests/test_ui_common_g1.py`、`tests/test_data_sources_ui.py`、`tests/test_api_sources_ui.py`、`tests/test_p0_closeout.py`、`tests/test_monitor_static.py`、`docs/operator_manual.html`、§8.4 的設計註記（與 `user_choices.md`，乾淨時）、`docs/devlog/<日期>.md`、`docs/devlog/README.md`、`docs/index.html`。
第一行：`fix(live): 綁資料來源前紅框寫明後果、立即檢查後提示按 F5、「只收這個時間之後」與檢查報告圖改台灣時間、套用的線只評宣告的產品（TF-3）`
內文：依據（試用優先 A 第一段第 3 步、規格 specs/TF-3.md）；做了什麼 (a)～(d)；三個擇定；與規格不同之處（若有）；驗證（先紅 11 條、全套通過數、mypy 淨新增 0、變異 M1–M24、行為驗證 port 8340）；已知限制一兩句；最後一行照 `batch_protocol.md` §7。

**第 2 個 commit**（交接同步）：§8.5 的檔。第一行：`docs(handoff): 進度同步——TF-3 完成（<第 1 個 commit 短雜湊>），下一步檢查點 1`。

不要 `--amend`；兩個 commit 都不推（使用者 2026-10-14：平常每批只存本機）。

---

## 9. 風險與禁止事項

- **偵測器數學不動**：`src/health_index/detectors/`、`health.py`、`acceptance.py`、`poll_once`、`applicable_mask`、`segment_ids`、`tail_segments` 一個字都不改。(d) 只改「哪些時段要評」（`grades`），用的是既有的不適用段機制。
- **綁定的不可逆性不改**：不加「解除綁定」、不改 `ingest.bind_line`／`rebase`／`_bind`、不改 `bind_action` 的必填（設定人、理由）；紅框只是把後果講清楚。
- **「5 分鐘內不重算」不改**：`_run_view`、`_RUN_FRESH_SECONDS`、`run-key` 不動（P3-7 T-CC11 依它）。
- **時區規則不改**：`_parse_time` 仍要求時差（不猜時區）；`shown_time`、`axis_time_title`、`AXIS_TIME_TITLE` 不動；只換「只收這個時間之後」的預設值寫法與檢查報告健康度圖。`_start_value` 必須是 `tz_convert`（同一個時刻），**不得** `tz_localize`（M11：時刻差 8 小時，綁下去會漏收或多收 8 小時的資料）。
- **評分摘要標記只對有宣告產品的套用線**（`kind == "workspace" and scorer.get("product")`）：加給所有線會讓每條即時線升級後換 epoch（M4）；不看產品會讓回退到 r0 的線也換 epoch（M23）。
- **r0 不得停評**：`_workspace_scorer` 只有證據 `kind == "baseline"` 時可以沒有產品，其他讀不到才拋錯（M22）；`_scorer_grades` 的工作區分支要有 `scorer.get("product")`（M24）。`APPLIED_GRADES_RULE` commit 後不得改字（§4）。卡值批之後加 `stuck_v1` 時，兩個標記並存、各自產生自己的 `_changes` 項目；卡值批的規格要對齊本批（它的 `_changes`／`_epoch_note` 分支不得吃掉 `grades`）。
- **`_scorer_grades` 的工作區分支必須在 `applicable_products` 之前**（D3；M1）。R2.1.1-e 換成 `covered_of` 時同樣。
- **被比對或已存檔的字串不改字面**：§4 列的全部。特別是 `src-bind-label` 的 `action`（clientside 組按鈕文字）、「已檢查這條線」「結果已寫入待辦清單」、`_parse_time` 的錯誤句、既有 `_epoch_note` 各句、「評分設定改變」。
- `fleet._trend_x` 只呼叫、不改（產線頁與單一時段趨勢圖共用）；報告圖的 x 用全報告序號 `k` 取（M13）。
- `test_d2b_…` 不改期望值；它紅了就停下查。
- 新測試只 import §5.1 列的工具；不得在 pytest 以外 import `tests/`。
- 任何會 import `frontend.demo_app` 的腳本先設 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 到**自己暫存區下的絕對路徑**並 assert；伺服器用 port 8340、只停自己的 PID；不碰 `data/`；開始與結束比對 `D:\` 與 repo 根目錄清單。
- 不要順手改：資料版本曲線與其他圖的 UTC 橫軸、第⑤關其他字、首頁燈號（R2.1.1-e）、`_reason`。`wb_button` 由本批刪掉（§3.3(3)，本批造成的孤兒），不是順手改。

---

## 10. 不確定處

1. **用示範資料的受影響測試**（NOT VERIFIED）：試作複本沒有 `data/`（撰寫者不碰），`test_workspace_datasets.py::test_tw11b_every_registered_dataset_timeline_scope_is_unchanged`、`::test_window_rows_are_also_shown_as_time`、`test_batch_onboarding.py` 10 條在**未改的複本上同樣失敗**，所以沒驗證到。依改法推斷應全綠（本批不碰它們走的函式），但要實作者在 repo 裡跑。紅了 → 停下回報，不改期望值。
2. **全套沒跑**（NOT VERIFIED）：撰寫時同機另有全套在跑，兩份並跑太慢而中止；只跑了 §3.7 第 2 點的 20 個檔。用 grep 找出所有提到 `_epoch_note`、`_mark_text`、`grades`、`scoring_key`、`_workspace_scorer`、`_scorer_grades`、`source_card`、`_bind_row`、`report_view`、`_monitor_check_now`、`offline_binding` 的測試檔，都在其中。實作者照 §3.7 第 6 點跑全套。
3. **型別比對淨新增 0**（NOT VERIFIED：沒跑 mypy）。新程式都是既有型別（`str`、`list`、`dict`）；`_start_value` 沒有型別說明（同檔 `_parse_time` 也沒有，Rule 11）。有新增錯誤照 `batch_protocol.md` §4 修到 0。
4. **Plotly 照字串的牆鐘畫、忽略時差**（VERIFIED 於程式註解與既有做法：`fleet._trend_x` docstring「Plotly 會忽略字串裡的時差」，產線頁與單一時段趨勢圖照這個做法、L3 以來沒有回報；本批 §7.2 第 8 步在瀏覽器再看一次）。
5. **套用的線在畫面上整條走過**（NOT VERIFIED）：今天的實測沒有走「資料管理套用 → 再綁資料來源」（`trial_first_plan.md` §2）。程式路徑由 T-TF3-1、T-TF3-2（真的跑 `validate`、`commit_change`、`bind_line`、`run_once`）驗過；§7.2 C 段走不通（例如套用的線在「資料來源」那節不能綁）→ 記下畫面原文與步驟，**不算本批失敗**，交檢查點 1 第 10 步與主代理；但看到產品 B 被評分或開待辦 → 停下回報。
6. **真實資料的產品欄寫法**（NOT VERIFIED）：宣告的產品來自資料版本的產品欄值（字串），資料流用同一份欄位對應讀，推斷一致；前後空白不是問題（資料版本與資料流都經 `normalize_frame`，產品欄 `.astype(str).str.strip()`，`data_workspace.py:576–583`）。真正的風險是同一欄有時被讀成整數、有時被讀成浮點數（例如 `1` 與 `1.0`），或沒有產品欄時資料來源填的固定產品和宣告的寫法不同——那樣檔案的時段會全被當成「其他產品」不評分——比照現在建模精靈線的行為（`applicable_mask` 用 `isin`）。檢查點 1 的髒資料走查看到「整條線都沒評分」時記下。
7. **首頁說明句會一直留著**：新 epoch 的 `note` 存在線狀態，首頁藍色小字在這個 epoch 期間一直顯示（和改停機門檻的說明一樣）。若審查或使用者覺得太吵，屬 G5a／R0.4.1 的顯示規則，不在本批改。
8. **(d) 的份量估計**（撰寫者估約 0.5 批，NOT VERIFIED）：審查若估超過 1 批，照第 3 版 §3.2 退路先告訴使用者、同意才改成指南規則（§0）。修訂多了 r0 的兩個條件與 T-TF3-6，修訂者在暫存複本實作 (d) 加測試約半小時，估計不變。
9. **回退到 r0 的線的評分範圍**（審查 must 的延伸；本批不改，記在 devlog 已知限制）：r0 的快照沒有宣告的產品，綁了來源時照舊用原登錄模型的 `applicable_products`，沒記就不排除任何產品（修訂者實跑：回退到 r0 後放 60 列 A＋60 列 D，D 被評、開 1 件待辦——與本批之前相同）。從套用版本（只評 A）回退到 r0 時，新 epoch 的說明只有既有的「…起改用 工作區 r2（原模型） 評分…」，**沒有**說評分範圍放寬（`_changes` 只在新 epoch 有 `grades_rule` 時才比 grades）。r0 是「回到套用前的原狀」，範圍回到原模型的口徑合理；要不要另寫一句說明、或對 r0 也算原模型的訓練列產品，屬 R2.1.1-e 的 covered 設計，交主代理。

---

## 11. 撰寫者的選擇（已審；D5 更正、D9 新增）

| # | 選擇 | 擇定 | 理由（Rule 7：擇一、另一個標記待清理） |
|---|---|---|---|
| D1 | (a) 綁定前確認：「勾選確認」或「紅框兩步」 | **紅框兩步**（沿用 G1 §1.3 `danger_action`） | (1) 這個 app 對不可逆動作的既有慣例就是紅框兩步，同一張卡的改綁、重新開始收已經這樣做（Rule 11）；(2) 第一次綁定本來就必填設定人與理由、留姓名紀錄，紅框的最終鈕再寫「以 〔姓名〕 的名義」，和 UI-G1 一致（第 3 版 §10 TF-3 列也這樣註）；(3) 不加元件、不加 callback 的 State、不改 `bind_action` 的契約——勾選框要在後端也檢查才算數，會讓既有 10 處以上呼叫 `bind_action` 的測試都要補參數（Rule 2、3）；(4) 測試沿用 T-D1／T-D2，不另寫。**代價**：試用指南 1.3 第 14 條已對試用者寫「預計下一版…要勾確認才能綁」，檢查點 2 改寫（§8.2 第 3 點）；UI-G1 定稿「沒綁時不紅」的決定被改掉（§8.4 註記）。**審查結論**：2 位都確認在授權範圍內（第 3 版 §3.2 TF-3 (a)、§10 TF-3 列寫明交施工圖擇一；指南的「勾確認」是預告、不是使用者裁決），不必停下來問；devlog「與規格不同之處」與 `progress_log.md` 那一列寫明「畫面是紅框兩步，不是指南原寫的勾確認」，交付時告訴使用者（§8.3、§8.5）。 |
| D2 | (c) 只改顯示，或也接受沒寫時差的輸入（當成台灣時間） | **只改顯示**（預設值以 `+08:00` 寫；輸入仍要寫時差） | (1) 全系統的規則是「不猜時區」（`_parse_time` 的錯誤句、`shown_time` 的「資料未標時區」、`ingest._ns`），重新開始收也用同一個 `_parse_time`，既有測試鎖「沒寫時差 → 擋」；(2) 資料版本的時區是匯入時宣告的，不一定是台灣（例如選 UTC 的 DCS 匯出），沒寫時差當台灣時間在那種線上會差 8 小時；(3) 試用者看到的是預設值，改成台灣時間寫法就解決今天的誤導；自己填時 placeholder 已示範 `+08:00`。 |
| D3 | (d) 宣告的產品和模型自己的適用產品不同時用哪一個 | **宣告的產品**（`_scorer_grades` 對工作區評分者一律回 `[宣告的產品]`，排在 `applicable_products` 之前） | (1) 和同一條線的檢查報告一致：套用前使用者看過、核可的報告，就是只評宣告的產品（`score_snapshot` 其他產品標 `different_product`）——即時評分若評得比報告多，使用者沒看過那些產品的結果；(2) 宣告是使用者在資料管理親自填的（「本次檢查的機台與產品」），模型的 `applicable_products` 是建模當時的訓練資料推出來的，可能比宣告寬（模型記 A、D，報告只驗了 A）；(3) GAP-R2.1.1 §3.2.1 的 `covered` 對套用的線也定義為 `{declaration.product}`，R2.1.1-e 改用 `covered_of` 時不必改行為；(4) 候選模型沒有 `applicable_products`（`build_bundle(d['product'], …)`），兩種套用線用同一條規則最簡單。另一個選項（用模型自己的適用產品）和建模精靈建的線一致，但對套用的線會評到沒驗證過的產品，且候選模型拿不到，標記待清理：無（不採用）。 |
| D4 | (d) 升級前已綁定的套用線：評分摘要加規則標記，或每輪重讀適用產品；標記加給所有線或只給套用的線 | **評分摘要加規則標記，只給套用的線** | (1) 標記讓舊 epoch 的摘要不同 → 升級後第一輪自動換 epoch，新 epoch 存的 `grades` 就是實際評分範圍（可追溯），`_changes` 產生 `grades` 一項 → 首頁與時間線有說明；每輪重讀則 epoch 存的 `grades`（None）和實際評分範圍不一致、也沒有換區段的說明；(2) 比照卡值設計 `stuck_v1` 的做法（規則版本進評分摘要）；(3) 只給套用的線：建模精靈建的線評分範圍沒變，加給所有線會讓每條即時線升級後換一次 epoch（重算 k−1 段、時間線多一個空的「評分設定改變」），Rule 3。T-TF3-2、T-TF3-3 守住兩邊。 |
| D5 | (d) 讀不到宣告的產品時 | **分兩種**（審查 must 更正）：使用版本是 r0（證據 `kind='baseline'`，原登錄版本快照）→ `product=None`、不拋錯、不加規則標記，照舊用原登錄模型的口徑評；其他（驗證報告）讀不到 → **這條線本輪錯誤、不評**（`ValueError` → 既有的線錯誤） | Rule 12：驗證報告讀不到宣告就退回「評所有產品」，正是要修的叫錯人；驗證報告一定有（`score_snapshot` 擋空白產品），所以實務上不會讓既有的線停評。原稿說「報告一定有、不會發生」漏了 r0：回退到 r0 是現有、有測試的功能，快照紀錄本來就沒有 `declaration`，照原稿改會讓「回退到 r0 又綁了來源」的線每輪都錯誤、整條停評（本批之前照常評＝退步）。r0 就是「回到套用前的原登錄模型」，用原模型的口徑與本批之前一致（T-TF3-6）。 |
| D6 | (b) 提示的範圍 | **只在綁了來源（`mode == "stream"`）且檢查成功、有寫待辦的那一支** | 第 3 版 (b) 只要求綁了來源的線；沒綁的線下方完整趨勢算的是同一份固定資料，立即檢查不會改變它；沒評分、失敗、剛切換版本的各支本來就沒有新結果可看。字句照第 3 版原文（已 2 位複核）。 |
| D7 | (c) 報告圖的時間怎麼換 | **沿用 `fleet._trend_x`**（台灣時間牆鐘字串＋「時間（台灣時間）」標題） | 同一頁的單一時段趨勢圖、產線頁時間線都是這個口徑（Rule 11）；不新增常數、不改 `axis_time_title`（其他圖與測試仍用）。標題由「資料時間（…）」變「時間（…）」和同頁另一張圖一致。 |
| D8 | (d) 換區段的說明放哪裡 | `_epoch_note`（首頁藍色小字、待辦歷程）＋`_mark_text`（產線頁時間線標註） | 第 3 版 §6 第 3 點要「加一句換區段的說明」；`_epoch_note` 對認不得的變動回 None，不加就沒有任何說明（卡值設計 §3.5-G 同樣的發現）。`_mark_text` 不加的話時間線只寫「評分設定改變」，加一支成本很小、有測試。新開待辦的第一筆歷程（`opening=True`）比照同函式既有慣例拿掉尾句（審查 should）。 |
| D9 | `wb_button` 變成沒有呼叫者：保留或刪 | **刪**（§3.3(3)） | 審查 minor：本次改動造成的孤兒由本次清掉，不是「順手改善」相鄰的東西（Rule 3 的本意）；留著要在 devlog 解釋、之後的人還會以為有地方在用。原稿擇「保留」，改掉。 |

---

## 12. 審查處理表（2 位獨立審查，共 16 點：must 1、should 7、minor 8）

查證方式：每點都回到程式或文件原處核對（下表「查證」欄）；會改到測試的點，修訂者在暫存複本照修訂後的規格實作、實跑（§0 狀態列）。

| # | 嚴重度 | 主題 | 查證 | 處理 |
|---|---|---|---|---|
| 1 | should | 新開待辦第一筆歷程寫「不開待辦」，自相矛盾 | 屬實：`_epoch_note` 的 `model`、`stop_gap_minutes` 兩支用 `("" if opening else tail)`；`monitor.py:1804` 每件新開待辦傳 `opening=True` | **採用**：§3.2(7) 程式與原文改；T-TF3-2 加 `opening=True` 不含「不開待辦」的斷言；新增 M21（實跑抓到） |
| 2 | should | T-TF3-2 模擬的舊 epoch 有 `grades_rule` 鍵，和真實舊存檔不同；第 498 行可空集合通過 | 屬實：原稿第一輪換常數，settings 存 `grades_rule: "before_tf3"` | **採用，做法改**：不改 sqlite、也不用 #14 的 None；第一輪把 `_workspace_scorer` 的 `product` 換成 None——在修訂後的程式上這正是升級前的形狀（評分摘要沒有標記、settings 沒有這個鍵，摘要與舊程式相同）；加 `"grades_rule" not in old["settings"]`；D 窗先取出再 `assert d_new and all(...)`；新增 M20（要求舊 epoch 有這個鍵），實跑抓到 |
| 3 | should | §7.2 C 第 9 步套用到新線做不到 | 屬實：`validate` 取原模型的 `process_id`（`replay_workspace.py:435`）、`prepare_change` 取 `report['process_id']`（`:582`）；`_process_line` 是 head 優先 | **採用**：第 1 步另建不綁的第 2 條線；第 7、8、9、10 步改用它；刪「評分者仍是綁定那一支」 |
| 4 | minor | §3.2(6) 的 `binding` 一項、§3.2(8) 第一次綁定的時間線標註與程式不符 | 屬實：stream epoch 沒有 `workspace` 鍵；`_stream_view` 只畫 `chain[1:]` | **採用**：§3.2(6) 改成 `model` 一項並列出四種情況；§3.2(8) 刪第一次綁定例句、註明鏈頭不畫 |
| 5 | minor | BIND_WARNING 的「建模那份資料」對套用的線不準 | 屬實：套用的線綁定前畫的是檢查報告的資料版本 | **採用（改字）**，與 #9 一起改成「綁定前畫面上那份資料（建模或檢查用的資料）」；§2.1 補依據 |
| 6 | minor | `wb_button` 變成沒有呼叫者，規格要明確擇一 | 屬實：`grep -rn wb_button frontend src tests tools` 只有 `data_sources.py:185` 呼叫 | **採用（刪）**：§3.3(3)、§11 D9；§9、§8.3 同步 |
| 7 | minor | D1 紅框兩步與指南寫的「勾確認」不同 | 屬實：`trial_first_plan.md` 授權擇一；`decisions_log.md` 沒有「勾確認」裁決 | **採用**：D1 不變；§0、§8.2 第 3 點、§8.3「與規格不同之處」、§8.5 progress_log 列寫明「畫面是紅框兩步，不是指南原寫的勾確認」 |
| 8 | **must** | D5 會讓回退到 r0 又綁了來源的線整條停評（退步） | 屬實：`_capture_legacy` 的快照紀錄沒有 `declaration`（`replay_workspace.py:535–545`）；回退時 `evidence=target['evidence']`（`:577`）是 `kind='baseline'`；回退不擋已綁來源的線。修訂者實跑：照原稿改，回退後跑一輪 `exit_code==1`（M22） | **採用**：§3.2(2) 只在非 baseline 時拋錯；(3) 工作區分支加 `scorer.get("product")`；(4) 標記也只在有產品時加；§2.4、§4、§9、D5 更正；新增 T-TF3-6（未改的程式綠＝守現狀；M22、M23、M24 都抓到）。T-TF3-6 另寫一個函式、沒有併進 T-TF3-1 的參數化：T-TF3-1 斷言 `grades==['A']`、D 不評，r0 兩者都不成立，硬併要在測試裡分支 |
| 9 | should | BIND_WARNING (2) 的括號「那段期間的持續告警不會開成待辦」不照實 | 屬實：沒綁的線 static 會開案（`test_page_no_longer_opens_…`「新開 3 件」）；套用的線綁定後 D6 照舊（`monitor.py:559–566`） | **採用**：改成「自動監控之後只評收進來的新資料，那份資料裡還沒評過的部分不會補評」；T-D1 斷言改「只顯示收進來的新資料」「不會補評」「不能解除」（M9 實跑仍抓到）；§7.2 第 3 步、§8.1 第 1 點、§8.4 同步 |
| 10 | should | `_api_form` 的預設值換算沒有測試（工廠走 API） | 屬實：`test_api_sources_ui.py` 只拿 `info['defaults']['start_after']` 送 `bind_action`；`_source_info` 的預設值本來就是 `+08:00` | **採用**：§6-3b 在 `test_line_built_from_api_data_…` 加斷言（不另開函式）；新增 M19；§3.1 紅燈清單變 11 條；修訂者實跑未改紅、修訂後綠 |
| 11 | should | 沒測「升級前已開的待辦不動、不重開」 | 屬實：原稿第一輪只有 A，最後「沒有即時待辦」是空斷言 | **採用**：第一輪 60 列 A＋60 列 D 開出 1 件；第二輪後斷言同一個 id、沒有新開，舊 epoch 的 D 段分數不變，`start_row`＝第一輪評到的位置（120）。**不採用其中「歷程數不變」**：實跑發現升級前那段告警在第二輪結束時照既有機制併入原待辦（多一筆 `system_merge`，note 是新 epoch 的說明句），歷程數會變，斷言它不變會誤紅；改斷言 id 不變、沒有新開（§3.2 行為段已寫明） |
| 12 | should | §7 C 段：套用對象、首頁小字少換模型句、過渡段不會評 | 屬實：`_changes` 對舊 workspace epoch 一定產生 `model` 項（實跑歷程「改用 工作區 r1（候選模型） 評分（原 （無））」）；10b 的 B／transition `steady_only` 不評 | **採用**（與 #3 合併）：第 11 步預期改成三句；過渡段改成「本來就不評分（非穩態）」；加「依檢查報告開的待辦照舊」 |
| 13 | minor | §3.2(7)(8) 第一次綁定畫面原文不準 | 同 #4、#12 | **採用**（與 #4 合併）：§3.2(7) 第一次綁定例句補換模型句、註明候選模型時的寫法 |
| 14 | minor | T-TF3-2 模擬方式，建議改 `setattr(…, None)` | 目標屬實；但 `setattr(APPLIED_GRADES_RULE, None)` 時 `rule=[None]` 仍為真，settings 會存 `grades_rule: None`（**鍵存在**），抓不到 `"grades_rule" in os_` 這種變異 | **目標採用、做法不採用**：改用 #2 的做法（鍵不存在，和真實舊存檔同形），M20 實跑抓到 |
| 15 | minor | §10-6 的「A 與 A 」例子不成立 | 屬實：`normalize_frame` 對產品欄 `.astype(str).str.strip()`（`data_workspace.py:576–583`） | **採用**：例子改成「1 與 1.0」與「固定產品和宣告寫法不同」 |
| 16 | minor | D1 不必再問使用者 | 同 #7 | **採用**：§0「待使用者裁決」與 D1 寫明不必停下來問 |

**對帳（我漏的／我審錯的）**：原稿漏了 r0 快照沒有宣告（#8，唯一的 must）；`_epoch_note` 沒比照同函式慣例（#1）；`_changes` 的產生情況與時間線鏈頭寫錯（#4、#13）；BIND_WARNING (2) 說過頭（#9）；API 表單沒測（#10）；升級情境沒測待辦（#11）；行為驗證 C 段走不通（#3、#12）；T-TF3-2 的舊 epoch 不像真的（#2、#14）。修訂者另外發現：r0 的線從套用版本回退時，評分範圍放寬但說明只有換模型句（§10-9，本批不改、交主代理）。

**NOT VERIFIED（修訂後仍未驗）**：全套 pytest、mypy、瀏覽器（§7）；`report_view` 與 6-4 修訂者沒重做（沿用撰寫者試作）；變異 M1、M2、M6–M8、M10–M14、M16–M18 修訂者沒重跑（抓它們的測試沒改）；§7.2 C 段第 11 步的首頁小字原文來自程式與 pytest 實跑（歷程原文），沒在畫面上看過；第 2 條線套用後在「資料來源」那節能不能綁（§10-5）。
