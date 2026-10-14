# 設計探針與小型結果檔（從 Claude 暫存區搬進 repo）

2026-10-14 整理。來源是 `docs/handoff/codex_readiness.md` §7「只在 Claude 暫存區、要搬進 repo 的東西」。

> **搬家後的位置（主代理 2026-10-14，以這裡為準）**：有 4 組依各自設計指定的位置移出本資料夾，下表寫的 `P2/…`、`P3-1/…`、`P3-1f/…`、`P3-7/…` 請改讀：
> - `P2/RT_field`、`P2/RT_simp` → `docs/handoff/designs/p2/experiments/RT_field`、`RT_simp`（P2 定稿 §0 指定；兩支都讀同層的 `../A/g1_proto.py`，該檔原本就在 `p2/experiments/A/`）
> - `P3-1/` → `docs/handoff/designs/p3/experiments/P3-1/`（P3-1 設計檔頭指定）
> - `P3-1f/` → `docs/handoff/designs/p3/experiments/P3-1f/`（P3-1f 設計檔頭指定）
> - `P3-7/` → `docs/handoff/designs/p3/experiments/P3-7/`（P3-7 設計 §0 指定）
>
> **`R1.1.2.3/probe_outage.py` 已改名為 `probe_outage_DO_NOT_RUN.py.txt`**：它在 pytest 以外 import 測試檔（`test_monitor_stream`），這正是 2026-10-14 改到使用者資料庫檔頭的那種寫法，`batch_protocol.md` §2 已禁止。只當文字參考；要重跑請改寫成 pytest 測試，放在 repo 以外的複本裡跑。

## 0. 白話摘要

- **這是什麼**：各份設計寫數字時，背後有一支小程式（探針）實際量過。這些小程式和它們印出來的結果原本只放在 Claude 的暫存資料夾，換電腦或暫存被清掉就沒了，Codex 也拿不到。這裡把它們**原封不動複製**進 repo。
- **搬了多少**：§7 表上 18 列全部找到，分成 17 個資料夾（iconrev 那列併進 R0.4.1），共 **170 個檔、890,687 bytes（約 870 KB）**。最大的一個檔是 `P3-10/collect_823.txt`，149,505 bytes。
- **找不到的**：沒有。§7 點名的檔都在原處。
- **刻意沒搬的**：截圖（.png）、網頁（.html）、模型檔（.joblib）、示範資料、程式碼複本，以及重跑就會產生的大檔（例如 7.7 MB 的 `incidents_5000.json`）。清單在 §5。
- **怎麼用**：多數 Codex 只要**讀**數字和寫法，不必重跑。真的要重跑時，一定要在 repo 以外的暫存資料夾跑（§2），不要在 repo 裡直接跑。

## 1. 放法與改動

- **位置**：`docs/handoff/designs/probes/<設計代號>/`。資料夾裡面的結構照原暫存區：代號本身那個暫存資料夾的檔放在最上層，同一份設計的修訂版（`*rev`）、紅隊（`rt-*`、`rt_*`）資料夾放成子資料夾，名字不改；原本在 `scripts\`、`probe\`、`out\`、`copy\tests\` 底下的也照放。腳本彼此用相對路徑找檔的地方（例如 `scripts\common.py` 找上一層的 `repo\`），只要把整個代號資料夾一起複製出去就對得上。
- **檔名不改，腳本內容不改**。只做了兩件格式上的事：
  1. 文字檔一律改成 LF 行尾（原檔有 CRLF 的有 60 個，其中 5 支 .py：`tools/make_batch.py`、`P3-7/P3-7-rev/guard2.py`、`T7/scripts/p2_own.py`、`P3-9/ast_same.py`、`P3-1/probe/probe_events.py`）。
  2. 下列 12 個**結果檔**原本是 Windows 主控台的 cp950（Big5）編碼，已轉成 UTF-8（逐字相同，只是編碼不同；轉之前確認整檔都是 cp950，沒有混 UTF-8）：`P3-7/` 的 `measure_ccpp.txt`、`measure_steel.txt`、`measure_tep.txt`、`monitor_round.txt`、`setup_ccpp.txt`、`setup_ccpp2.txt`、`setup_steel.txt`；`R1.1.1.2/R1112-rev/` 的 `out_rev.txt`、`out_rev2.txt`；`T7/out/p2.log`；`P3-10/` 的 `collect.txt`、`collect_823.txt`。
- **和建議位置不同**：§7 原本建議放 `designs/p3/experiments/<編號>/`（P2 放 `designs/p2/experiments/`，批次工具放 `docs/handoff/tools/`），而且有 4 份設計自己寫了目的地。這次依主代理指示統一放 `designs/probes/`，**設計文件裡的路徑還沒改**（其他代理正在改那些檔），由主代理統一改。對照：

| 設計寫的目的地 | 寫在哪 | 現在的位置 |
|---|---|---|
| `docs/handoff/designs/p2/experiments/RT_field/`、`RT_simp/` | `designs/p2/design_final.md` §0 第 1～2 點（L17–L20，**缺就停下、不要開工**） | `probes/P2/RT_field/`、`probes/P2/RT_simp/` |
| `docs/handoff/designs/p3/experiments/P3-1/` | `designs/p3/P3-1_known_events.md` 檔頭 L6 | `probes/P3-1/` |
| `docs/handoff/designs/p3/experiments/P3-1f/` | `designs/p3/P3-1f_stream_events.md` 檔頭 L7 | `probes/P3-1f/` |
| `docs/handoff/designs/p3/experiments/P3-7/` | `designs/p3/P3-7_compute_cache.md` 檔頭 L16 | `probes/P3-7/` |
| `docs/handoff/tools/`（§7 建議） | `codex_readiness.md` §7 第 1 列 | `probes/tools/` |

  特別是 P2：Codex 照 P2 定稿 §0 檢查 `experiments/RT_field` 會找不到而停下。主代理要嘛改那一行，要嘛把兩個資料夾 `git mv` 到 `designs/p2/experiments/`（它們的腳本要找同層的 `A\`，放到那裡反而最順，見 §3 P2 列）。

- **行號**：下表的行號是 2026-10-14 工作樹量的（有幾份設計正被其他代理修改、尚未 commit），之後會漂移，以章節名為準。

## 2. 重跑共同規則（工程細節）

只要讀數字就不必看這節。要重跑時：

1. **不要在 repo 工作樹裡跑**。把整個代號資料夾複製到 repo 外，例如 `%TEMP%\probes\scratchpad\<代號>\`。路徑要符合腳本裡的 assert：
   - 多數腳本 assert 路徑**含 `scratchpad`**；P3-7 的 `scripts\common.py` 另外要含 `P3-7`；`P3-7-rev` 的 `delayed_probe.py`、`dynprobe.py` 要含 `P3-7-rev`；P2 的 `rt_g1_field.py` 要含 `p2design` 與 `RT_field`；R2.2.4 的 `rt_r224_tech\probe\cbmap.py` 要含 `rt_r224_tech`。
   - 幾支 assert 路徑**不含「奇美」**、或**不在 `D:\`**（R2.2.4 的 `recheck.py`、`cbmap.py`、`chain_cost.py`），所以暫存資料夾放在 C 槽的 `%TEMP%` 底下最省事。
2. **程式複本**：需要 HEAD 程式的腳本，在指定的子資料夾放 `git archive HEAD` 解開的複本（各組要的資料夾名不同：`repo\`、`copy\`、`head\`、`src\`，見 §3「怎麼跑」）。示範資料從 repo 的 `data\`（不進 git，同一台電腦上有）複製**唯讀副本**到複本的 `data\` 底下：tep、steel、ccpp、indpensim、uci_gas_drift，依腳本需要。
3. **HEALTH_INDEX_DATA_DIR／HEALTH_INDEX_MODELS_DIR**：多數腳本自己設到自己的暫存資料夾並 assert；少數要呼叫者先設（§3 有註明），設錯會被 assert 擋下。凡會 import `frontend.demo_app` 或建工作區的，都必須先設好（`batch_protocol.md` §2）。
4. **載入路徑**：腳本沒有自己加 `sys.path` 的，要設 `PYTHONPATH=<複本>\src;<複本>`；每支都會 assert `health_index` 從複本載入，設錯會停下，不會誤用 repo 的程式。建議 `PYTHONDONTWRITEBYTECODE=1`、`PYTHONIOENCODING=utf-8`，直譯器用 `.venv\Scripts\python.exe`；設計寫 `python -I` 的照寫。
5. **伺服器**：`R0.4.1/render_probe.py` 會在 127.0.0.1:**8451** 起 Dash；`P3-7/scripts/http_probe.py`、`http_pile.py` 要打 127.0.0.1:**8402** 的隔離伺服器（自己先起）。用完只停自己的 PID。
6. **不要把重跑的輸出帶回 repo**：有些腳本把結果寫在自己旁邊（`P2/RT_simp/rt_g1_m20.json`、`T7/out/`、N11 的 `incidents_*.json`），在複本裡跑才不會蓋掉這裡的原始證據。
7. **跑完核對**（各設計都這樣做過）：`data/workspace/catalog.sqlite3` 的 sha256 沒變、`data/models` 不存在。
8. **寫死的暫存區路徑**：只有 `tools/make_batch.py` 第 3 行 `SP = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad"`，重跑要改成自己的暫存根（它還寫死了 `D:\奇美\PIMS資料分析\docs\handoff\...` 的 repo 路徑，見 §3 第 1 列）。其他寫死的只有系統字型 `C:\Windows\Fonts\*`（`R0.4.1/iconrev/` 的 `cmap_check.py`、`cmapmod.py`、`cmap_rev.py`）與 port。
9. **pytest 不會收到這裡的檔**：`pyproject.toml` 設 `testpaths = ["tests"]`，這裡兩個 `test_probe_*.py` 不在 `tests/`；mypy 關卡只掃 `src/health_index frontend tools`。

## 3. 對照表

`<S>` ＝ `C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad`。「新路徑」都在 `docs/handoff/designs/probes/` 底下。設計檔路徑省略開頭的 `docs/handoff/`。標「另帶」的檔是 §7 沒點名、但設計有點名或腳本執行時需要的（理由見 §4）。

| 組 | 設計引用處（檔名＋章節） | 原暫存區路徑 → 新路徑 | 用途 | 怎麼跑 |
|---|---|---|---|---|
| tools | `next_batches.md` L3（「由 make_batch 匯出」）；`codex_readiness.md` §7 第 1 列、§8 第 1 點 | `<S>\p1\make_batch.py` → `tools/make_batch.py` | 每批工作指示（範圍、行為驗證）的原始字典；`next_batches.md` 是從它匯出的，最後一筆是 `p37a`（17b），15b、17c 以後沒有 | `python make_batch.py <key> <base_commit> <baseline_tests>`。第 3 行 `SP` 寫死舊暫存區；它讀 `<SP>\p0\batch_workflow.js`（Claude 工作流程範本，依指示沒搬）並寫出 `<SP>\p1\batch_<key>.js`，所以**照原樣跑不起來**，當文字參考用。字典裡的 `MON`／`REN`／`UIF` 指向舊暫存區的監控、換線回來、畫面流程設計，對應 repo `designs/p1/` 底下的定稿（未逐字比對） |
| P2 | `designs/p2/design_final.md` §0（L17–L20）、§3.2（L170、L183）、§14（L947）、附錄 A（L1169–L1170）、A.1（L1177–L1179）；同樣內容也在 `draft_merged_v1.md`、`experiments/F/part1_head_g1.md`、`part5_tail.md` | `<S>\p2design\RT_field\`（rt_g1_field.py、rt_g1_field.json）→ `P2/RT_field/`；`<S>\p2design\RT_simp\`（rt_g1_m20.py、rt_g1_m20.json）→ `P2/RT_simp/` | G1「偏移消失後還持續告警多久」、短歷史（m=20、30）的誤報與漏抓數字；T1-9 門檻的依據 | 兩支都把**上一層的 `A\`** 加進 `sys.path`（`g1_proto.py` 在 repo `designs/p2/experiments/A/`）。照附錄 A.1：把 `designs/p2/experiments/*` 和這兩個資料夾一起複製到 repo 外的 `<暫存根>\scratchpad\p2design\`（保留資料夾名）再跑。`rt_g1_field.py` 自設 HEALTH_INDEX_* 到自己資料夾的 `data`、`models` 並 assert；只用 numpy／scipy，不讀資料集。`rt_g1_m20.py` 結果寫回同資料夾的 json |
| R0.4.1 | `designs/p3/gap/GAP-R0.4.1_status_table.md` 檔頭（L6–L7）、§1.3（L131–L172）、§3.2（L332–L337，圖示選擇的證據清單）、§3.3（L345）、§3.6（L398）、§3.7（L419）、§7（L693–L696）、附錄：探針紀錄（L787–L788）、§12（L852、L877） | `<S>\p3gap\R0.4.1\`（scan_probe.py、contrast.py、table_proto.py、render_probe.py；另帶 scan_out_1～3.txt）→ `R0.4.1/`；`<S>\p3gap\R0.4.1rev\`（tst2_probe.py、cmap_probe.py）→ `R0.4.1/R0.4.1rev/`；`<S>\iconrev\rev\`（ink.py；另帶 ink_out.txt、width_out.txt、cmap_rev.py、cmap_rev_out.txt、pngtool.py、cmapmod.py）→ `R0.4.1/iconrev/rev/`；`<S>\iconrev\field\`（cvd_check.py、cvd_out.txt、cmap_check.py、cmap_out.txt、cmap_out2.txt）→ `R0.4.1/iconrev/field/` | 重產色碼命中處數（89 處、排除批次工具後 80 處）與狀態字命中清單（36 處）；T-ST1、T-ST2、T-ST10 掃描規則的原型；對比、灰階、色弱、字型有沒有字形、圖示墨跡與寬度的證據 | `scan_probe.py`、`tst2_probe.py`：`python -I <腳本> <HEAD 複本根>`，只讀檔、不 import 專案。`contrast.py`、`cvd_check.py` 無參數。`table_proto.py <contrast.py 所在資料夾>`。`render_probe.py` 以自己的資料夾為根，旁邊要有 `repo\`（`git archive HEAD frontend src pyproject.toml`）、`data\`、`models\`，自設 HEALTH_INDEX_* 並 assert，起 port 8451。`cmap_probe.py <字型檔…>`；`cmap_check.py`、`cmap_rev.py`（經 `cmapmod.py`）只讀 `C:\Windows\Fonts\`。`ink.py strip_dpr1.png 1` 要同資料夾的 `pngtool.py` 與截圖（截圖沒搬，見 §5） |
| P3-7 | `designs/p3/P3-7_compute_cache.md` 檔頭（L13–L16）、§3.7（L425）、§6（L571–L572）、§7.1（L600–L615）、§7.6（L698）、§10（L828）、§12（L873）、L762 | `<S>\p3design\P3-7\scripts\`（16 支 .py）→ `P3-7/scripts/`；`<S>\p3design\P3-7\`（measure_ccpp.txt、measure_steel.txt、measure_tep.txt；另帶 monitor_round.txt、setup_ccpp.txt、setup_ccpp2.txt、setup_ccpp3.txt、setup_steel.txt、setup_tep_more.txt、tl_cache_steel.txt）→ `P3-7/`；`<S>\p3design\P3-7-rev\`（delayed_probe.py、guard2.py、dynprobe.py）→ `P3-7/P3-7-rev/` | 17b（P3-7-a）化驗值改整批比較是否逐位元相同；T-CC8a／b 守門原型；首頁、時間線、自動監控一輪的成本數字 | `scripts\common.py` 以「scripts 的上一層」為根：要有 `repo\`（`git archive HEAD`，`repo\data\` 放 tep、steel、ccpp 唯讀副本）與 `run\`；自設 HEALTH_INDEX_* 到 `run\data`、`run\models`，assert 路徑含 `scratchpad` 與 `P3-7`，並切到 `repo\`。先跑 `setup_lines.py`（建線；`ccpp_gap.py` 把 ccpp 停機門檻設 240）再跑量測（`measure_line.py <資料集>` 等）。`http_probe.py`、`http_pile.py` 打 port 8402。`P3-7-rev` 三支以自己的資料夾為根：`repo\`、`run\data`、`run\models`；`delayed_probe.py`、`dynprobe.py` 需要 `run\models\ccpp__v3.joblib`（模型檔沒搬，要先用 scripts 建一個 ccpp 模型） |
| R2.2.4 | `designs/p3/gap/GAP-R2.2.4_wizard_resume.md` 檔頭（L6）、§1.2（L73–L77）、§3.5（L394）、§7（L665–L680） | `<S>\p3gap\R2.2.4\probe\`（lock_kill.py；另帶 measure.py、build_cost.py）→ `R2.2.4/probe/`；`<S>\p3gap\r224_rev\probe\`（recheck.py、cbkeys.py、writers.py、chain.py）→ `R2.2.4/r224_rev/probe/`；`<S>\p3gap\rt_r224_tech\probe\`（cbmap.py、chain_cost.py）→ `R2.2.4/rt_r224_tech/probe/` | 程序被強制結束後檔案鎖會放開；callback 寫入者與 `wiz-proc` 的 Input 分析；接著做的連鎖耗時（約 13 秒）；`atomic_json_write` 在 Windows 寫 CRLF；§7 初稿的存草稿、建模耗時 | `R2.2.4\probe` 三支：環境變數 `P3GAP_SP`＝R2.2.4 資料夾，裡面要有 `head\`（`git archive HEAD`＋`data\tep` 唯讀副本）與 `run\`（`build_cost.py` 用 `run2\`）；HEALTH_INDEX_* 由呼叫者設到 run 底下（腳本 assert）；`measure.py`、`build_cost.py` 的工作目錄必須是 `head\`；`lock_kill.py` 會起一個握鎖的子程序再 kill。`r224_rev` 四支：`python <腳本> <r224_rev 資料夾>`，要有 `copy\`（同上）；`recheck.py` 自設 HEALTH_INDEX_* 到 `run\`，其他三支要呼叫者先設。`rt_r224_tech` 兩支同樣傳資料夾，自設到 `run\`。會 import `frontend.demo_app` 的有 `measure.py`、`recheck.py`、`cbkeys.py`、`writers.py`、`cbmap.py` |
| R2.3.1 | `designs/p3/gap/GAP-R2.3.1_weekly_false_alarms.md` 檔頭（L6）、§1.4（L105）、§6.1（L431）、§7（L480–L487）、§12（L587） | `<S>\p3gap\R2.3.1\`（probe_weekly.py、probe_before.py、probe_cost.py）→ `R2.3.1/`；`<S>\p3gap\R2.3.1-rev\probe_rev.py` → `R2.3.1/R2.3.1-rev/` | T-WF-1／2 期望值的實測來源（段外驗收的取樣間隔、每週換算、外推／內插、耗時） | 以腳本自己的資料夾為根：`repo\`（`git archive HEAD`，`repo\data\` 放 tep、steel、ccpp 唯讀副本）、`data\`、`models\`；HEALTH_INDEX_* 自設並 assert。`probe_weekly.py [資料集…]`（預設 tep、tep_tp）。`probe_cost.py` 純 numpy、不 import 專案 |
| R1.1.3.1 | `designs/p3/gap/GAP-R1.1.3.1_label_source.md` 檔頭（L6）、§1.4（L110–L120） | `<S>\wave3\R1.1.3.1\probe\probe_labels.py` → `R1.1.3.1/probe/`；`<S>\wave3\R1.1.3.1-rev\probe\probe_read.py` → `R1.1.3.1/R1.1.3.1-rev/probe/` | 空白／未知標籤時 HEAD 給的訊息；`read_snapshot` 讀約 10 MB 快照的耗時 | 根＝`probe\` 的上一層，要有 `copy\`（`git archive HEAD`）、`data\`、`models\`；HEALTH_INDEX_* 自設並 assert 路徑含 `scratchpad`；用 `python -I` |
| R1.1.1.2 | `designs/p3/gap/GAP-R1.1.1.2_stuck_spike.md` 檔頭（L6）、§1.4（L112–L164）、§3.3（L307）、§7（L645–L648）、L782（紅隊探針） | `<S>\wave3\R1.1.1.2\`（probe_runlen.py、probe_runlen2.py、probe_stuck_tep.py、probe_stuck_long.py、probe_stuck_syn.py、probe_cost.py，與 out_cost.txt、out_runlen.txt、out_runlen2.txt、out_runlen2_full.txt、out_stuck_long.txt、out_stuck_syn.txt、out_stuck_tep.txt）→ `R1.1.1.2/`；`<S>\wave3\R1112-rev\`（probe_rev.py、probe_rev2.py、out_rev.txt、out_rev2.txt）→ `R1.1.1.2/R1112-rev/`；`<S>\wave3\rt-R1112-tech\`（probe_rt.py、probe_rt2.py、out_rt.txt、out_rt2.txt）→ `R1.1.1.2/rt-R1112-tech/` | 各示範資料「同一個值連續出現」的最長長度與三種卡值規則的誤標；HEAD 對單一卡值／尖峰會不會開成製程告警；成本。**`probe_runlen.py` 是設計指定的實作寫法**（§3.3） | 各以自己的資料夾為根：`copy\src`（`git archive HEAD`）、`data_dir\`、`models_dir\`，HEALTH_INDEX_* 自設並 assert。初稿讀 `ro_data\`（`tep\m1d00.mat` 等、`steel\Steel_industry_data.csv`、`indpensim\process_only.csv` 唯讀副本）；`R1112-rev` 讀 `copy\data\`（切到 `copy\`）；`rt-R1112-tech` 讀 `run\data\`（切到 `run\`）。`probe_runlen2.py`、`probe_cost.py` import 同資料夾的 `probe_runlen.py` |
| T7 | `designs/p1/uiflow_T7_design.md` 檔頭（L6）、§1.3（L97）、§7（L498）、§10（L582，`p5_clean.py`；§10 第 1 點指定要重跑） | `<S>\wave3\t7\scripts\`（p1_holm_cost.py、p2_own.py、p3_cpd.py、p4_misc.py、p5_clean.py）→ `T7/scripts/`；`<S>\wave3\t7\out\`（p1～p5 的 .json 與 p2～p5 的 .log）→ `T7/out/`；`<S>\wave3\t7r\scripts\p1_rules.py` → `T7/t7r/scripts/`；`<S>\wave3\t7r\out\p1.txt` → `T7/t7r/out/` | M1–M14 原始輸出：Holm 校正能不能顯著、`segment_view` 成本、自家資料、分段成本、乾淨比較的假顯著率 | t7 五支：`python <腳本> <t7 根>`，根底下要有 `repo\`（`git archive HEAD`＋`repo\data\tep`）、`ws\`（p1）或 `ws2\`（p2～p5）、`models\`；腳本自設 HEALTH_INDEX_*，但不自己加 `sys.path`，要設 PYTHONPATH；`p1_holm_cost.py` assert 工作目錄＝`<根>\repo`；結果寫 `<根>\out\`。`p1_rules.py` 以 `scripts` 的上一層為根，要有 `src\`（HEAD 的 src）、`ws\`、`models\` |
| P3-9 | `designs/p3/P3-9_code_hygiene.md` 檔頭表（L8）、§3.2（L222–L226）、§3.4（L253）、§6.2（L404）、§7（L425）、§10（L509–L511）、附錄 B（L592–L611）、§12（L626–L630） | `<S>\p3design\P3-9\`（v2_build.py、v2_check.py、v2_loadcheck.py、ast_same.py、mypy_head.txt）→ `P3-9/`；`<S>\p3design\P3-9\v2\`（p3-9_v2.diff、d_src.diff、d_fe.diff、d_tools.diff、mypy_proto.txt）→ `P3-9/v2/`；`<S>\p3design\P3-9\rtv\`（`old\`、`new\` 各 a～g.py）→ `P3-9/rtv/old/`、`P3-9/rtv/new/` | P3-9-2 型別試修的完整 diff（`p3-9_v2.diff`；另有拆成 src、frontend、tools 三份的 `d_*.diff`）與修前、修後的 mypy 輸出；「只改型別、沒改行為」比對工具原型（`ast_same.py`、`v2_check.py`）與紅隊給它的 7 組反例（`rtv\`）；載入檢查原型 | `ast_same.py <old_root> <new_root> [路徑…]`；`v2_check.py <old> <new> <相對路徑…>`；`v2_loadcheck.py <程式根> <暫存根>`（HEALTH_INDEX_* 要先設在暫存根底下，否則拒跑）。`v2_build.py <P3-9 根>` 需要 `src\`（b56e010 複本）、`proto\`（初稿試修）、`v2\head\`（823e9dc 複本），這些複本依 §7 沒搬，所以它只當紀錄。diff 的基準是 823e9dc，HEAD 已前進，套用前先 `git apply --check` |
| R1.1.2.3 | `designs/p3/gap/GAP-R1.1.2.3_outage_events.md` 檔頭（L6）、§1.3（L107、L116） | `<S>\p3gap\R1.1.2.3\probe_outage.py` → `R1.1.2.3/`；`<S>\p3gap\R1.1.2.3rev\copy\tests\test_probe_timebase.py` → `R1.1.2.3/R1.1.2.3rev/copy/tests/` | HEAD 的停送判定現況；設計 §6「測試時間基準」規則的實證 | `probe_outage.py` 以自己的資料夾為根：`repo\`（`git archive HEAD`，含 `tests\`）、`data\ws`、`models\`、`tmp\`，HEALTH_INDEX_* 自設並 assert。**注意：它在 pytest 外 `import test_monitor_stream`（複本的測試檔），`batch_protocol.md` §2 現在禁止這種寫法**（規則是之後才加的），重跑請改寫成 pytest 測試在複本裡跑。`test_probe_timebase.py` 要放進 HEAD 複本的 `tests\` 用 pytest 跑：設 `PROBE_ROOT`＝複本根，`TEMP`／`TMP`、`--basetemp`、HEALTH_INDEX_* 都指到複本底下；它 import 同資料夾的 `test_monitor_stream` |
| N3 | `designs/p3/gap/GAP-N3_environment_identity.md` 檔頭（L6）、§1.3（L117、L126）、§12（L684） | `<S>\wave3\n3\probe_cost.py` → `N3/`；`<S>\wave3\n3rev\probe_replace.py` → `N3/n3rev/` | 環境身分檔讀取＋比對的耗時；Windows 上檔案被別的程式開著時 `os.replace` 會出錯（讀檔也要拿鎖的依據） | 都只用標準函式庫、不 import 專案。`python -I probe_cost.py <根>`（根路徑要含 `scratchpad`，寫在 `<根>\data`）；`python -I probe_replace.py <資料夾>`（在該資料夾寫檔）。`probe_cost.py` 裡的 `PLANT-PC01`、`D:\HI\hi_data\workspace` 是假資料 |
| P3-1 | `designs/p3/P3-1_known_events.md` 檔頭（L6）、§1.4（L113、L124）、§3.6（L344）、§3.13（L490–L500）、§10.1（L814）、§12（L882） | `<S>\p3design\p3-1\probe\`（probe_events.py、probe_events2.py、oc.py；另帶 oc.json、out.json、out_truth.json）→ `P3-1/probe/`；`<S>\p3design\p3-1\rev\table.py` → `P3-1/rev/`；`<S>\p3design\rt-p3-1\`（probe_rows.py、oc_rt.py、seq.py、mw.py）→ `P3-1/rt-p3-1/` | 已知事件每段評分約 0.11 秒、0/5 與 5/5 的量測；三態（通過／未通過／證據不足）查表與作業特性 | `probe_events*.py <HEAD 複本根>`（複本內放 `data\tep` 唯讀副本；HEALTH_INDEX_* 由呼叫者設，路徑要含 `scratchpad`；可用 `P31_DS` 換資料集）。`oc.py`、`table.py`、`oc_rt.py`、`seq.py` 只用 scipy／numpy。`probe_rows.py`、`mw.py` 以自己的資料夾為根：`head\`（`git archive HEAD`）、`data_dir\`、`models_dir\`，自設並 assert |
| P3-1f | `designs/p3/P3-1f_stream_events.md` 檔頭（L7）、§1.3（L123–L141）、§3.8（L445）、§7（L623–L627）、§12（L783） | `<S>\wave3\p31f\out\`（probe_attribution.json、probe_sql_cost.json、sample_alarm_body.json）→ `P3-1f/out/`；另帶 `<S>\wave3\p31f\head\tests\test_probe_p31f.py` → `P3-1f/head/tests/`；`<S>\wave3\p31f_rev\`（eqp.py、f9.py）→ `P3-1f/p31f_rev/` | 已存分數怎麼對到模型（歸屬）與依時間讀窗的 SQL 成本；F9 偏差試算 | `eqp.py`、`f9.py`：`python -I`，只用標準函式庫（記憶體內 SQLite）。`test_probe_p31f.py` 要放進 `git archive c634464` 複本的 `tests\` 用 pytest 跑，設 `P31F_OUT`（輸出資料夾）、`P31F_SCRATCH`（複本根）；它 import 同資料夾的 `test_monitor_stream`；輸出就是 `out\` 那三份 json |
| R2.1.1 | `designs/p3/gap/GAP-R2.1.1_not_monitored_todo.md` 檔頭（L6）、§7（L600–L606） | `<S>\p3gap\R2.1.1\scripts\probe1.py` → `R2.1.1/scripts/`；`<S>\p3gap\R2.1.1\`（probe1_out_rev.json、probe1_out_rev_body.json、probe1_err_rev.txt（空檔，表示沒有錯誤輸出）、bytes_per_row_rev.txt）→ `R2.1.1/`；`<S>\p3gap\rt_R211_tech\scripts\`（probe_rt.py、probe_cost.py）→ `R2.1.1/rt_R211_tech/scripts/` | §7 成本數字：建模最少筆數、`clean_runs` 與資料流讀取的耗時、匯出每列位元組數 | `probe1.py`：環境變數 `P3GAP_SP`＝根，根底下要有 `repo\`（`git archive HEAD`，`repo\data\` 放 tep、ccpp、steel、uci_gas_drift 唯讀副本）與 HEALTH_INDEX_* 用的 `dd\`、`md\`（呼叫者設，腳本 assert 在根底下）；設計說修訂時在複本根目錄重跑。紅隊兩支用環境變數 `RT_SP`，`probe_rt.py` assert 工作目錄＝`<RT_SP>\repo` |
| N11 | `designs/p3/gap/GAP-N11_overdue_visibility.md` 檔頭（L6）、§1.4（L117、L130、L140） | `<S>\wave3\N11\probe\probe_cost.py` → `N11/probe/`；`<S>\wave3\N11r\probe\`（close_scan.py、probe_rev.py；另帶 planted_events.py）→ `N11/N11r/probe/` | 逾期計算與成批關案的成本；**`close_scan.py` 是 T-OD-9 兩條 AST 規則的前置掃描** | `probe_cost.py`、`probe_rev.py`：`python -I <腳本> <HEAD 複本根> <暫存資料夾>`，自設 HEALTH_INDEX_* 到暫存資料夾並 assert；會在暫存資料夾產生大型 `incidents_*.json`（5000 件約 7.7 MB），**不要 commit**。`close_scan.py <複本根> [額外檔…]` 只讀原始碼；`planted_events.py` 是埋好的幾種「設成已關」寫法（依檔案內容判斷），當額外檔傳入可確認掃描抓得到 |
| P3-10 | `designs/p3/P3-10_full_acceptance.md` 檔頭（L6）、§7（L800–L823）；`codex_readiness.md` §7 最後一列 | `<S>\p3design\P3-10\`（probe_env.py、leaves_sel.txt、leaves_sel2.txt、phase2_gaps.txt、rt1_overbuilt.txt、collect.txt、collect_823.txt）→ `P3-10/` | 1,685 個（b56e010，`collect.txt`）與 1,738 個（823e9dc，`collect_823.txt`）測試編號的收集輸出；挑出來的需求原文（`leaves_sel*.txt`）、第二階段紅隊找到的缺口（`phase2_gaps.txt`）、過度設計判定（`rt1_overbuilt.txt`）。248 句的統計來源 `tree_full.txt` 已在 repo `designs/p3/sources/` | `python probe_env.py <複本根>`：檢查 HEALTH_INDEX_* 在複本底下、`health_index` 從複本載入。收集清單照設計 §7（L804）寫的 `pytest --collect-only` 指令在複本上重產 |

## 4. §7 沒點名、另外帶進來的檔（23 個）

都很小、都是文字檔。帶進來的理由只有兩種：設計文件點名了它，或同組腳本執行時要用到它。

| 檔（新路徑） | 理由 |
|---|---|
| `R0.4.1/scan_out_1.txt`～`scan_out_3.txt` | `scan_probe.py` 三次執行的輸出（設計 §1.3 的處數與耗時） |
| `R0.4.1/iconrev/rev/ink_out.txt`、`width_out.txt`、`cmap_rev.py`、`cmap_rev_out.txt` | 設計 §3.2（L332–L337）點名的證據 |
| `R0.4.1/iconrev/rev/pngtool.py`、`cmapmod.py` | `ink.py`、`cmap_rev.py` 執行時 import 的同資料夾模組 |
| `P3-7/monitor_round.txt`、`setup_ccpp.txt`、`setup_ccpp2.txt`、`setup_ccpp3.txt`、`setup_steel.txt`、`setup_tep_more.txt`、`tl_cache_steel.txt` | 設計檔頭 L16 寫「兩處的 .py、.txt 都複製」；是 `monitor_round.py`、建線、`tl_cache_probe.py` 的輸出 |
| `R2.2.4/probe/measure.py`、`build_cost.py` | 檔頭寫明是「設計量測」「設計 §7、§6 的故障注入測試成本」；§7 成本表標「初稿」的數字應出自這兩支（未逐筆對照） |
| `P3-1/probe/oc.json`、`out.json`、`out_truth.json` | 設計檔頭 L6 要求 `.py`、`.json` 一起放 |
| `P3-1f/head/tests/test_probe_p31f.py` | 產生 `out\` 三份 json 的初稿探針；設計檔頭 L7 要求 `.py`、`.json` 一起放 |
| `N11/N11r/probe/planted_events.py` | `close_scan.py` 自我檢查用的輸入 |

## 5. 沒有搬的東西與理由

| 東西 | 在哪 | 理由 |
|---|---|---|
| 截圖與網頁：`strip_dpr1.png`、`strip_dpr1.25.png`、`strip1_gray_z6.png`、`strip125_gray_z5.png`、`cand_dpr1.png`、`A_gray_z3.png`、`final_dpr1_gray.png`、`final_emoji_z2.png`、`strip.html`、`cand.html`、`cand_at.html`、`final.html` | `<S>\iconrev\rev\` | 都是 GAP-R0.4.1 §3.2（L337）點名的證據，§7 也要「只挑設計點名的幾張」截圖；但這次依指示只搬腳本與文字結果（.py、.js、.diff、.md、.json、.txt、.csv）。每個 2.8～66 KB，主代理決定要不要補 |
| `index.html` | `<S>\iconrev\field\` | 同上（.html） |
| 整個 `tech\`（`iconcontrast.py`、`cmap_check.py`、`pngtool.py`、截圖、html） | `<S>\iconrev\tech\` | 技術紅隊的資料夾，§7 沒點名；`iconcontrast.py` 要讀截圖才能跑 |
| 模型檔 `ccpp__v3.joblib` 等 `.joblib` | 各組 `run\models\`、`models\` | 依指示不搬模型檔；重跑時用腳本重建 |
| 示範資料副本 | `ro_data\`、`copy\data\`、`repo\data\`、`run\data\`、`data\`、`dd\`、`md\`、`hi_data\` 等 | 依指示不碰資料；資料在本機 `data\`（不進 git） |
| 程式碼複本 | `repo\`、`repo_823\`、`repo_head\`、`copy\`（測試探針除外）、`head\`、`src\`、`proto\`、`v2\head\`、`v2\proto\`、`docs_head\`、`docs_before\`、`mypycache*`；`R2.3.1-rev\`、`R1.1.2.3rev\`、`rt_r224_tech\` 最上層的 `demo_app.py`、`workbench.py` 等複製檔 | 是 repo 程式的複本，不是我們寫的探針 |
| `incidents_*.json` | `<S>\wave3\N11\tmp\` 等 | 重跑會產生的大檔（最大 7.7 MB），超過 `batch_protocol` §7 的 5 MB 上限 |
| `batch_workflow.js`、`batch_*.js`、`make_batch.bak_*.py`、`make_*.py` | `<S>\p0\`、`<S>\p1\` | Claude 工作流程工具與舊備份；§7 只點名 `make_batch.py` |
| P3-9 其他原型：`apply_fixes.py`、`p3-9_type_proto.diff`、`proto_*.diff`、`v2\pytest_head.txt`、`v2\pytest_proto.txt`、`v2\a.md` 等 | `<S>\p3design\P3-9\` | 設計檔頭（L8）提到其中幾個，但 §7 只點名上表那些；需要時可補（都 < 100 KB） |
| `a_new.txt`、`a_old.txt`、`tests_index.txt`、`leaves.txt`、`devlog_*.md`、`decisions_log_HEAD.md` | `<S>\p3design\P3-10\` | 前三個是 collect 清單的排序版或子集；`leaves.txt` 可由 repo 的 `tree_full.txt` 重產；後兩類是 repo 文件的複本 |
| `render_probe.log`、`server.log`、`deps.json`（105 KB）、`crlf_probe.py`、`probe.json`、`n3_src.txt` | 各組最上層 | §7 與設計都沒點名（`n3_src.txt` 是需求樹摘錄，不是探針輸出） |

## 6. 其他注意

- **含本機路徑的檔**（8 個）：`tools/make_batch.py`、`P3-7/` 的 `measure_steel.txt`、`measure_tep.txt`、`setup_ccpp.txt`、`setup_ccpp2.txt`、`setup_steel.txt`、`R2.1.1/probe1_out_rev.json`、`T7/t7r/out/p1.txt` 裡有 `C:\Users\Asus\AppData\Local\Temp\claude\...` 暫存路徑；`P3-10/collect*.txt` 有 `D:\奇美\PIMS資料分析\.venv\...`。只是路徑，沒有金鑰或密碼；內容沒有改。
- **沒有工廠真實資料**：所有輸出都來自示範資料（TEP、鋼廠公開資料、CCPP、IndPenSim、UCI 氣體感測器）或合成資料。
- **腳本內容沒有逐行審查**：這次只複製、沒有執行。腳本寫的是設計當時（各設計檔頭寫的 commit）的程式結構，HEAD 已前進，重跑時函式名或回傳格式可能已變，以設計文字與 HEAD 程式為準。
