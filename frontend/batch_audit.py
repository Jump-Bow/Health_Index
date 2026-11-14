"""審查頁：用已存模型驗證其他資料（2026-11 AF7；施工圖 docs/handoff/specs/W3c.md 第 2.1 版 §3.5；設計 design_v1.md §2.9）。

為何存在：使用者 2026-10-31 第 2 題「建完模型後，在另一個頁面用沒訓練到的資料驗證」——拿一個精靈第⑨關保存的品質模型，驗證建模時
沒用到的資料（同一條線的別段時間，或別條線）：製程指標有沒有超出建模範圍、模型在這段資料上準不準、製程與品質的關係有沒有變。
**畫面上這一頁叫「驗證」**（使用者的用語）；程式識別字用 audit／ba-，文件叫「審查頁」。

- 判斷一律用第⑧⑨關的同一組函式，不另寫一份：每批特徵 ``recipe.apply_recipe``（和建模同一段程式；取樣間隔、取值方式、缺參數由它的
  相容檢查擋下）；被標出 ``bw.process_flags``／``bw.flag_summary``；預測成績 ``fs.holdout_sequence``＋``fs.holdout_skill``（結論規則
  ``skill_verdict``）；可信範圍 ``fs.band_coverage``；關係檢查 ``residual.fit_residual_monitor``／``score_residuals``；化驗值本身
  ``YHistoryMonitor``；卡片、圖、細節 ``bw.lab_result_cards``／``lab_validation_figure``／``lab_batch_detail``（``audit=True``）。新的
  計算（參數對應與單位、「建模時用過」、這段資料的「前一批化驗值」序列）在 ``health_index.batch_avm.audit``（純函式）。
- 預測值顯示與否、做不做關係檢查照**模型保存時**的結論（``report.results.holdout``；主代理擇定 6：建模時驗證批太少的模型也收起）；
  「這段資料上的預測成績」照算、不受建模時的結論影響（設計 6b）。
- 只讀本機自己產生的檔、不開上傳端點；模型一律經 ``store.read_model`` 核對摘要、算法、指標與建模用的批數後才載入；清單只讀
  report.json。
- 主畫面（工程細節以外）不出現術語與計算方法的代碼（施工圖開頭的用語規則；T-W3c-11、-14）；Y 一律寫「化驗值」。
- 確定性、無 LLM（Rule 5）。本檔不呼叫以化驗切批的五個函式（T-W3a-24 掃 frontend/），不用補值寫法（T-OUT-9 只掃 src/，這裡靠程式
  審查）。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import ALL, MATCH, Input, Output, State, ctx, dcc, html, no_update

try:
    from frontend import batch_analysis as archive
    from frontend import batch_overview as bo
    from frontend import batch_wizard as bw
    from frontend import workbench as wb
except ImportError:
    import batch_analysis as archive  # type: ignore[no-redef]  # 與 demo_app 同一種寫法（script 直跑）
    import batch_overview as bo  # type: ignore[no-redef]
    import batch_wizard as bw  # type: ignore[no-redef]
    import workbench as wb  # type: ignore[no-redef]

from health_index.batch_avm import audit
from health_index.batch_avm import feature_select as fs
from health_index.batch_avm import lab_batches as lb
from health_index.batch_avm import recipe as rc
from health_index.batch_avm import store
from health_index.batch_avm.mapping import score_batches
from health_index.batch_avm.residual import fit_residual_monitor, score_residuals
from health_index.config import DEFAULT
from health_index.deploy.data_workspace import TIME_STAMP_AT, zone_display
from health_index.deploy.filelock import LockBusy, file_lock
from health_index.y_history import YHistoryMonitor

# ---------------------------------------------------------------- 畫面原文（施工圖 §3.5；主畫面不出現術語與代碼）
PAGE_TITLE = "用已存模型驗證其他資料"
PAGE_INTRO = ("拿一個已保存的品質模型，驗證建模時沒用到的資料：同一條線的別段時間，或別條線。系統照模型保存的做法（切批、每批特徵）"
              "重算這段資料，看三件事：製程指標有沒有超出建模範圍、模型在這段資料上準不準、製程與品質的關係有沒有變。這不會改模型，"
              "也不會產生告警。")
STEP_TITLES = ("① 選模型", "② 選資料", "③ 參數對應與核對", "④ 選時段", "⑤ 驗證這段資料", "⑥ 保存這次驗證")
NO_MODEL_TEXT = "還沒有可以拿來驗證的品質模型：請先在「訓練批次品質模型」的逐步設定建好、驗證並保存模型。"
MODEL_ERRORS = "部分模型檔讀不出來，其他模型仍可使用：{errors}"
MODEL_LIST_FAIL = "模型清單讀不出來（{name}）：請稍後再試；一直這樣請工程師檢查模型資料夾。"
MODEL_OPTION = "{name}｜模型 v{version}｜{line}／{product}／{part}／{item}｜建模時：{verdict}｜{alg}｜保存 {date}"
# 修正回合 1 B3（V2 建議修 3）：名稱就是精靈的預設名稱（已含線別／產品別／料號別／化驗項目）時不重寫這四格——寬 1280 時收起的下拉
# 在「計…」就被截掉，看不到計算方法與保存日期
MODEL_OPTION_SHORT = "{name}｜模型 v{version}｜建模時：{verdict}｜{alg}｜保存 {date}"
MODEL_SUMMARY = "建模用 {n_train} 批（{first}～{last}）、驗證用 {n_valid} 批；建模時的結論：{verdict}。保存人 {by}，{at}。"
NEEDS_TEXT = ("這個模型需要：取樣間隔 {sec:g} 秒；取值方式：{kind}；化驗項目「{item}」（{unit}）；例行時刻用 {tz} 算；製程參數 {n} 個"
              "（各參數的單位見 ③ 的對應表）。")
CHANGES_SAVED = ("這個模型保存時的紀錄：看過驗證成績後改設定 {k} 次（驗證當下 {k0} 次）、試過 {d} 組不同設定。這是以建模那份資料為"
                 "單位記的（誰驗證的都算），用來提醒建模時的驗證成績可能偏好看，不是說這個模型改了幾次才得到。")
OLD_ALG_NOTE = ("這個模型用的是較早的計算方法（計算方法第 1 版）：判斷「製程指標有沒有超出建模範圍」的界限，是用建模用的批自己算的，新的"
                "正常批比較容易被標出；要用新的計算方法，請重新建模並驗證。這一版計算方法下，只因「離建模資料太遠」被標出的批，會算進"
                "「製程指標超出建模範圍」，但「製程與品質的關係有沒有變」照常判斷它，兩張卡的批數可能不同。")
BANNER_TITLE = "這是別條線建的模型"
BANNER_TEXT = ("這個模型是用「{model_line}」建的，現在拿來看「{data_line}」的資料。兩條線的設備或儀表不同時，偏移可能來自線的差異，"
               "不一定是製程出問題。")                                                    # 設計 §2.9 第 3 點原文
# 修正回合 1 B1（V2 建議修 1）：機台不同、這份資料的線別卻填得和模型的一樣時改寫兩個機台（BANNER_TEXT 會寫成「用「L1」建的，現在拿來
# 看「L1」的資料」，自相矛盾）
BANNER_MACHINE_TEXT = ("這個模型是用機台「{model_machine}」的資料建的，現在拿來看機台「{data_machine}」的資料。兩條線的設備或儀表不同時，"
                       "偏移可能來自線的差異，不一定是製程出問題。")
LABELS_DIFFER = "這份資料的{what}和模型不同（模型：{model}；這份資料：{data}）：請確認拿這個模型來看是合理的。"
LABEL_ZH = {"line": "線別", "product": "產品別", "part": "料號別"}
OVERLAP_SAME_LINE = ("這份資料的機台（{data}）和模型（{model}）不同，但取樣時間對得上建模用的批的 {m} 批裡，有 {k} 批連化驗值都一模一樣："
                     "可能是同一條線（例如重新匯入時改了機台名稱）；這幾批是建模用過的批、會讓成績偏好看，請匯入時用同一個機台名稱，"
                     "或選建模期以後的期間。")
OVERLAP_COINCIDENCE = ("取樣時間對得上建模用的批的 {m} 批裡，有 {k} 批化驗值一模一樣；不同的線在同一時刻取樣、化驗值記的位數少時，"
                       "常會碰巧相同，這幾批照算；如果其實是同一條線改了機台名稱、而且重新匯出時化驗值記的位數變少，建模用過的批也會"
                       "落在這裡、照算進成績。")
TIME_ONLY_NOTE = ("有 {j} 批的取樣時間對得上建模用的批、但化驗值不同，照算：如果這份資料是重新匯出的（記的位數不同或化驗值改過），這幾批"
                  "其實是建模用過的批，會讓成績偏好看（系統只認化驗值一模一樣的）。")
LOAD_PROMPT = "請先選資料、按「載入這份資料」。"
MAP_HEAD = ("模型的參數", "這份資料的欄", "建模時的單位", "這份資料的單位", "核對")
MAP_STATUS = {"same": "一致", "differ": "單位不同：不能驗證（系統不換算）", "one_missing": "有一邊沒記單位：請自行確認",
              "both_missing": "兩邊都沒記單位：請自行確認", "none": "沒有對到：請選一欄"}
SAMPLE_LINE = "取樣間隔：建模時 {a:g} 秒、這份資料 {b:g} 秒——{v}"
KIND_LINE = "取值方式：建模時 {a}、這份資料 {b}——{v}"
ITEM_LINE = "化驗項目：建模時「{a}」、這份資料「{b}」{v}"
LAB_UNIT_LINE = "化驗值的單位：建模時 {a}、這份資料 {b}——{v}"
NO_UNIT = "沒有記單位"   # 句子裡單位沒記時寫這個、表格寫「—」；主畫面不得出現「None」（2.1 版，B 第 2 輪建議修 2）
MAP_HELP = ("同名的參數自動帶入；別條線的點位名稱不同時，請在下拉選這份資料的哪一欄對到模型的參數。參數或化驗值的單位、取樣間隔、取值方式"
            "不同時不能驗證（系統不自動換算）；單位比對時全形半形與多的空白不算不同，大小寫不同算不同。")
PERIOD_HELP = ("框選要驗證的時段（可以多段），也可以加排除區間；不框＝整份資料。時間照模型的時區 {tz}。綠底＝要驗證的時段、紅底＝排除；"
               "同一台機台時，藍底＝模型建模用的批的期間、橘底＝模型驗證用的批的期間（照批的取樣時間推的，近似）。")
DRAFT_TEXT = ("這份資料有例行化驗 {routine} 筆：時窗不在選的時段或碰到排除區間 {boxed} 批、停機中取樣 {shutdown} 批、前面沒有例行或"
              "相隔太久 {other} 批，未使用；其餘 {rest} 批的時窗在選的時段內——每個參數的資料夠不夠完整、建模時用過幾批、指標算不出來"
              "幾批，按「驗證這段資料」才算。加測 {extra} 筆未使用。")
RUN_LABEL = "驗證這段資料"
AUDIT_LABELS_TEXT = "請在 ② 填這份資料的線別、產品別、料號別（各 1～40 字）。"
NO_BATCH_TEXT = ("這段資料切出 0 批可以驗證的批（例行化驗太少、或都不能用，原因見下面的批數）；沒有化驗值時只看製程指標的做法，"
                 "這一版還沒有。")
ALL_USED_TEXT = "這段全是建模用過的批；要驗證沒訓練到的資料，請選建模期之後的期間，或另一份資料版本。"
ALL_VALID_TEXT = ("這次拿來驗證的批全是建模時的驗證批（已考過一次）：這次的成績不是新的驗證；要驗證沒用過的資料，請選驗證期以後的期間，"
                  "或另一份資料版本。")
COUNTS_TEXT = ("例行化驗 {routine} 筆：拿來驗證 {scored} 批（其中批內含停機或開機穩定期 {not_steady} 批、跨產品 {cross} 批，照算、"
               "結果僅供參考）；建模時用過 {used} 批（不算進驗證）；指標算不出來 {nonfinite} 批；未使用：停機中取樣 {shutdown} 批、製程"
               "資料不完整 {incomplete} 批、不在選的時段或碰到排除區間 {boxed} 批、前面沒有例行或相隔太久 {other} 批；加測 {extra} 筆"
               "未使用。")
NO_MODE_NOTE = ("這份資料沒有運轉狀態欄：分不出哪幾批含停機或開機穩定期、哪幾筆是停機中取樣（上面寫「—」）；轉檔時可以用停機參數標出，"
                "之後的停機規則會自動判斷，也可以在 ④ 把停機與開機後的期間框成排除區間。")
NO_PRODUCT_NOTE = "這份資料只有一種產品、或沒有產品欄：分不出跨產品的批（上面寫「—」）。"
FEW_SCORED_TEXT = "拿來驗證的只有 {n} 批（少於 {few} 批）：製程指標的結果只能當參考。"
FEW_PRED_TEXT = "能評預測成績的有 {m} 批（少於 {few} 批）：預測成績只能當參考。"
SEEN_LINE = "建模時的驗證（後 2 成，{n} 批）：{verdict}"
THIS_LINE = "這次的資料（{m} 批）：{verdict}"
THIS_TOO_FEW = "批數太少，不能判斷"
THIS_NONE = "這次的資料：沒有可以評預測成績的批（{why}）。"
PRED_HEAD = "這段資料上的預測成績（和兩個最簡單的猜法比；不受建模時的結論影響）"
FIRST_NOTE = "每一段連續的時段（排除區間會把時段切開）的第一批（{times}）在這段資料裡沒有前一批，只當下一批的「前一批化驗值」，不評。"
VALID_IN_NOTE = "其中 {v} 批是建模時的驗證批（已考過一次）。"
CROSS_NOTE = "這是別條線的成績。"
PRED_GATE_NOTE = "逐批的預測值照建模時的結論收起：{reason}要看只放在每一批的工程細節，標「建模時沒有證明能預測，只供驗證」。"
PRED_GATE_TOO_FEW = ("建模時的驗證批只有 {n} 批，還沒證明能預測，所以預測值收起；這段資料的成績見上表。要看只放在每一批的工程細節，"
                     "標「建模時沒有證明能預測，只供驗證」。")
PRED_WEAK_NOTE = "建模時能預測，但這段資料上預測值不準（{title}）：圖上的預測值只供比對。"
# F1（試點回報 R-26；施工圖 specs/F1.md §3.6）：F1 之前存的模型或驗證紀錄，結論照現在的規則讀（存檔不改）
OLD_RULE_MODEL_STATUS = ("這個模型保存時用的是舊的判斷規則，判「{old}」。現在多一個條件：驗證批的 R² 要大於 {floor:g}（暫定），才算"
                         "有預測力。這一頁照現在的規則把預測值收起；「製程與品質的關係有沒有變」照舊做。存檔沒有改。")
OLD_RULE_RECORD = ("這份驗證紀錄是用舊的判斷規則存的，那時建模時的結論是「{old}」。現在多一個條件：驗證批的 R² 要大於 {floor:g}"
                   "（暫定）；這一頁的結論、預測值與圖照現在的規則顯示，其他數字是當時算的。存檔沒有改。")
G2_GATE_NOTE = "「製程與品質的關係有沒有變」做不做，照建模時的驗證結論（{title}）決定，不看這段資料的成績。"
COVER_TEXT = ("可信範圍：這段資料的 {n} 批裡有 {k} 批的化驗值落在範圍內（{pct}）。範圍是照「蓋住 {target}」算的；時間前後相依時，這個"
              "範圍沒有理論保證。")
ROLE_TEXT = {"used": "建模時用過（不算進驗證）", "valid": "建模時的驗證批（已考過一次）", "gold_excluded": "建模時排除：{reason}",
             "box_excluded": "建模時排除：框選排除", "early": "早於建模期間", "not_steady": "批內含停機或開機穩定期，結果僅供參考",
             "cross_product": "跨產品，結果僅供參考"}
MATCH_TECH = ("建模時用過的比對：同一台機台、取樣時間差不超過 {sec:g} 秒（{k} 個取樣間隔）、化驗值相同；不看資料版本，重新匯入的同一段"
              "資料也認得出來，但化驗值要一模一樣——重新匯出時記的位數不同或化驗值改過，就認不出來、會照算進驗證。")
AUDIT_MISSING = "找不到這次驗證的結果：可能同時開了太多份分析、較早的已被釋放。請重新按「驗證這段資料」。"
AUDIT_STALE_TEXT = "驗證之後改了模型、資料、時段、對應或標籤：請重新按「驗證這段資料」，再保存。"
DETAIL_FAIL = "這一批的細節讀不出來：{e}"
SAVE_HELP = "保存這次驗證（模型、這份資料、時段、對應與結果）；之後在「歷史分析」可再看。不會改模型。"
SAVE_BY_TEXT = "請填保存人（姓名或工號，1～40 字）。"
SAVE_FIRST_TEXT = "請先按「驗證這段資料」，再保存。"
SAVE_BUSY_TEXT = "另一個人正在保存，請稍後再按一次"
SAVED_TEXT = "已保存這次驗證：{title}。可到「歷史分析」重新查看。"
AUDIT_LIMITATIONS = ("這是拿已存模型驗證一段資料的紀錄，還沒有接到現場監控。成績只對這段時間成立；每批的統計量看不到批內各參數之間的"
                     "關係（那由連續監控負責）；「化驗值本身有沒有偏」還沒有校準，可能常誤報。")
MODEL_GONE_NOTE = "（這個模型檔目前找不到：可能被移走、或從較舊的備份還原過）"
DETAIL_ROLE = "這一批的標示：{text}"
SAVED_DETAIL_NOTE = "逐批的細節只在剛驗證完的畫面上看得到（歷史分析只存數字）。"
# 施工圖沒有給原文、實作者補的字（第一版 W3c 或同頁的寫法）
TITLE_TEXT = "名稱最多 100 字。"                                                              # 第一版 W3c §3.5
PICK_MODEL_TEXT = "請先選模型。"                                                               # §3.5 run_audit 第 1 步
ALL_NONFINITE_TEXT = "這段資料每一批都有指標算不出來（有缺值，例如變異係數遇到平均接近 0）：不能驗證。"  # §3.5 run_audit 第 5 步
AUDIT_SKIP_TEXT = "每一段時段只有 1 批可以評，沒有前一批"                                       # §3.5 run_audit 第 7 步
SKIPPED_TECH = "指標算不出來、沒有拿來驗證的批（化驗值仍當下一批的「前一批化驗值」）：{times}。"
NO_INTERVAL_TEXT = "還沒有框任何時段：整份資料都要驗證、沒有排除。"
PICK_MODEL_FIRST = "請先在 ① 選模型（起訖照模型的時區解讀）。"
LOAD_FAIL_TEXT = "無法載入：{e}。請確認資料來源、機台與化驗項目後重試。"
# 修正回合 1 S7（V1）：起訖是 bw.load_source 照這份資料記錄的時區算的，和 ④ 的圖軸（照模型的時區）可能差 8 小時，所以寫明是哪個時區；
# 時區照這一頁的寫法（zone_display），不放進括號（固定時差的寫法自己帶括號，同 PERIOD_HELP）
LOADED_TEXT = ("已載入：{title}·機台 {machine}·化驗項目 {item}：製程資料 {rows:,} 列、有效化驗值 {n:,} 筆；資料時間 {first} ～ {last}，"
               "是這份資料記錄的時區 {tz} 的時間。")
# 修正回合 1 B4（V2 建議修 4）：② 的時區說明是這一頁自己的（精靈的 bw.zone_note 寫「第②④關的圖與表都用這個時區」——這一頁沒有
# 「關」，而且 ④ 照的是模型的時區）；兩邊相同時一句話
ZONE_SAME_TEXT = "這份資料記錄的時區和模型的時區相同，都是 {zone}：④ 的圖與表、起訖格都用這個時區的時間。"
ZONE_DIFF_TEXT = ("這份資料記錄的時區是 {data}；④ 的圖與表、起訖格照模型的時區 {model}，和這份資料不同：同一個時刻，④ 寫的時間和"
                  "這份資料原本的時間會差幾小時。")
ZONE_NO_MODEL_TEXT = "這份資料記錄的時區是 {data}；④ 的圖與表、起訖格照模型的時區（在 ① 選了模型才知道）。"
# 修正回合 2（主代理）：示範資料的 ② 說明不用精靈的 bw.DEMO_NOTE（「已依此帶入；自家資料預設 24 小時」講的是精靈第②關帶入的切批
# 預設）；這一頁照模型保存的切批設定算，沒有帶入任何東西
DEMO_SOURCE_NOTE = "示範資料每 20 分鐘一筆化驗；這一頁照模型保存的切批設定算。"
DRAFT_FAIL_TITLE = "這份資料切不出批"
READ_FAIL_TEXT = "剛好讀不到檔案（{name}）：請稍後再按一次；一直這樣請工程師檢查。"

# ---------------------------------------------------------------- 快取與資料夾
# 模型：model_id → (report, payload)，讀不到（含被擠掉）就重讀檔；結果：token → run_audit 的 res（含私有鍵）。上限照精靈的 4。
_MODELS: Any = bw._Lru(4, store.MODEL_GONE_TEXT)
_RESULTS: Any = bw._Lru(4, AUDIT_MISSING)
FOLDER: str | None = None   # register(app, folder=…) 設定（MODELS_DIR/batch_analyses）；callback 呼叫時才讀，測試換得掉


class AuditEmpty(ValueError):
    """這段資料沒有可以驗證的批（0 批、全是建模用過的批、每一批都有指標算不出來）：訊息是白話、後面接批數那一句。"""


def _red(text) -> html.Span:
    return html.Span(str(text), className="pg-inline-feedback")


def _os_name(e: OSError) -> str:
    return Path(str(e.filename)).name if getattr(e, "filename", None) else type(e).__name__


def _local_date(created_at) -> str:
    """清單的日期照台灣時間（同 batch_onboarding._local_date；存檔時間記 UTC）。"""
    return str(wb.shown_time(created_at) or created_at)[:10]


def _report(folder, model_id) -> dict:
    """模型的 report.json（只讀 JSON、不 unpickle；store._model_report 的白話錯誤）。"""
    return store._model_report(folder, model_id)


def _model(folder, model_id) -> tuple[dict, dict]:
    """(report, payload)：快取有就用，沒有（含被擠掉）就 store.read_model 重讀、核對後放回。"""
    try:
        return _MODELS[model_id]
    except bw.CacheMiss:
        pass
    pair = store.read_model(folder, model_id)
    _MODELS[model_id] = pair
    return pair


# ---------------------------------------------------------------- ① 選模型

def _default_named(report: dict) -> bool:
    """名稱就是精靈第⑨關的預設名稱（bw.default_model_name：線別／產品別／料號別／化驗項目／建模期間），而且這四格都完整寫在名稱裡
    （預設名稱超過 100 字會被截掉）時為真：下拉就不再重寫這四格（修正回合 1 B3）。名稱改過、或報告沒記建模期間 → 假（照舊寫四格）。"""
    lab = report["labels"]
    span = (report.get("results") or {}).get("train_span_local")
    if not isinstance(span, (list, tuple)) or len(span) != 2:
        return False
    head = "／".join(str(lab[k]).strip() for k in ("line", "product", "part")) + f"／{lab['item']}／"
    name = str(lab["name"])
    return name == bw.default_model_name(lab["line"], lab["product"], lab["part"], lab["item"], span) and name.startswith(head)


def model_options(folder) -> tuple[list[dict], str | None, list[str]]:
    """① 的下拉：store.list_models（只讀 report.json）→ 每個模型一項 MODEL_OPTION（建模時的結論＝verdict_title(validation.current)；
    計算方法白話＝bw.algorithm_short；日期照台灣時間）；名稱就是預設名稱時用 MODEL_OPTION_SHORT（不重寫四格，修正回合 1 B3）；
    值＝model_id；新的在前、預設最新的。回 (options, 預設值或 None, errors)。OSError（資料夾讀不到）照原樣往上拋（_ba_models 接）。"""
    reports, errors = store.list_models(folder)
    options = []
    for r in reports:
        lab = r["labels"]
        option = MODEL_OPTION_SHORT if _default_named(r) else MODEL_OPTION
        options.append({"label": option.format(
            name=lab["name"], version=r["version"], line=lab["line"], product=lab["product"], part=lab["part"],
            item=lab["item"], verdict=bw.verdict_title(r["validation"]["current"]),
            alg=bw.algorithm_short(r["recipe"]["model"]["algorithm"]), date=_local_date(r["created_at"])), "value": r["id"]})
    return options, (options[0]["value"] if options else None), errors


def kind_words(value_kind, stamp, stamp_recorded) -> str:
    """取值方式的白話（2.1 版）：沒記錄 →「未記錄」；value_kind 是 None（示範資料）→ 只寫時間標記（「時間標在…」或「當時值」，
    不印「None」）；其他照 recipe._kind_text。"""
    if not stamp_recorded:
        return "未記錄"
    if value_kind is None:
        return f"時間標在{TIME_STAMP_AT[stamp]}" if stamp in TIME_STAMP_AT else "當時值"
    return rc._kind_text(value_kind, stamp)


def _dash(value) -> Any:
    return "—" if value is None else value


def model_view(report: dict) -> html.Div:
    """① 選了之後（只讀 report.json）：建模用與驗證用幾批、建模期間、建模時的結論與保存人（MODEL_SUMMARY）；這個模型需要什麼資料
    （NEEDS_TEXT；單位沒記寫「沒有記單位」、取值方式用 kind_words）；保存時記的兩個「看過驗證成績後改設定」次數與試過幾組設定
    （CHANGES_SAVED）；較早的計算方法另加白話說明（OLD_ALG_NOTE，主代理擇定 3：不寫代碼）；代碼只在工程細節（ALGORITHM_LINE）。"""
    labels, recipe_d = report["labels"], report["recipe"]
    res = report.get("results") or {}
    span = res.get("train_span_local") or ["—", "—"]
    hold = res.get("holdout") or {}
    validation = report.get("validation") or {}
    alg = (recipe_d.get("model") or {}).get("algorithm") or "batch-avm-v1"
    recipe = rc.recipe_from_dict(recipe_d)
    need = audit.requirements(recipe)
    out: list = [
        html.P(MODEL_SUMMARY.format(n_train=_dash(res.get("n_train")), first=span[0], last=span[1],
                                    n_valid=_dash(hold.get("n_valid")),
                                    verdict=bw.verdict_title(validation.get("current") or {}), by=labels["created_by"],
                                    at=wb.shown_time(labels["created_at"]) or "—")),
        html.P(NEEDS_TEXT.format(sec=float(need["sample_seconds"]), kind=kind_words(need["value_kind"], need["stamp"],
                                                                                    need["stamp_recorded"]),
                                 item=need["item"], unit=need["unit"] or NO_UNIT, tz=zone_display(recipe.batch_rule.timezone),
                                 n=len(need["params"])))]
    if isinstance(hold.get("verdict"), dict) and isinstance(hold.get("model"), dict):   # F1：舊規則存的模型照現在的規則讀
        cur = bw.current_verdict(hold)
        if cur["rule_changed"]:
            out.append(wb.notice(bw.OLD_RULE_TITLE, OLD_RULE_MODEL_STATUS.format(
                old=bw.VERDICT_TITLE.get(str(cur.get("old_status")), ""), floor=cur["r2_floor"]), "warning"))
    out += [
        html.P(CHANGES_SAVED.format(k=_dash(validation.get("n_changes")), k0=_dash(validation.get("n_changes_at_validation")),
                                    d=_dash(validation.get("n_settings"))), className="pg-help"),
        *bw.method_view(recipe_d)]  # 九關更新 §3.4（檢視 A5、C9）：白話「這個模型的做法」；較早的模型缺鍵時不出現
    if alg == "batch-avm-v1":
        out.append(wb.notice("較早的計算方法", OLD_ALG_NOTE, "warning"))
    out.append(html.Details([html.Summary("工程細節"), html.P(bw.ALGORITHM_LINE.format(text=bw.algorithm_text(alg)))],
                            className="pg-optional-tools pg-help"))
    return html.Div(out)


# ---------------------------------------------------------------- ② 選資料

def zone_text(data_zone, model_zone) -> str:
    """② 的時區說明（修正回合 1 B4，和 S7 的 LOADED_TEXT 一起）：這份資料記錄的時區，以及 ④ 的圖與表、起訖格照模型的時區（規則的
    時區；比法同 recipe._compatibility 的 timezone_differs，不分大小寫）；兩者相同時一句話（ZONE_SAME_TEXT）。還沒選模型 →
    ZONE_NO_MODEL_TEXT；這份資料沒記時區 → 精靈的 NO_ZONE_TEXT（這種資料版本載入不了，那句也沒有「關」）。"""
    if not data_zone:
        return bw.NO_ZONE_TEXT
    if not model_zone:
        return ZONE_NO_MODEL_TEXT.format(data=zone_display(data_zone))
    if str(data_zone).casefold() == str(model_zone).casefold():
        return ZONE_SAME_TEXT.format(zone=zone_display(model_zone))
    return ZONE_DIFF_TEXT.format(data=zone_display(data_zone), model=zone_display(model_zone))


def source_notes(dataset, notes, model_zone) -> list[str]:
    """② 的說明（bw.source_choices 的 note）：精靈的說明照用，換掉兩句（精靈的 zone_note、DEMO_NOTE 本身不改）——時區那一句
    （bw.zone_note、示範資料的 bw.DEMO_ZONE_NOTE）換成這一頁的 zone_text（修正回合 1 B4）；示範資料的 bw.DEMO_NOTE（「已依此帶入」講的是
    精靈第②關帶入的切批預設）換成 DEMO_SOURCE_NOTE（修正回合 2）。這份資料記錄的時區：示範資料是 UTC（同 lab_source），資料管理的
    資料版本讀它的紀錄（不讀整份資料）。"""
    demo = dataset in dict(bw.DEMO_SOURCES)
    zone = "UTC" if demo else (bw._snapshot_of(dataset) or {}).get("timezone")
    wizard = bw.DEMO_ZONE_NOTE if demo else bw.zone_note(zone, demo=False)
    mine = {wizard: zone_text(zone, model_zone), bw.DEMO_NOTE: DEMO_SOURCE_NOTE}
    return [mine.get(text, text) for text in notes]


def banner(model_line, data_line, model_machine, data_machine) -> html.Div:
    """機台和模型不同時頁首的橘色橫幅（_ba_banner 與歷史分析的 audit_report_view 共用這一個來源；修正回合 1 B1）：寫兩邊的線別
    （BANNER_TEXT，設計 §2.9 第 3 點原文）；這份資料的線別和模型的一樣（store._norm 比，同三格提醒的比法）時改寫兩個機台的名稱
    （BANNER_MACHINE_TEXT），不然會寫成「用「L1」建的，現在拿來看「L1」的資料」。"""
    if store._norm(data_line) == store._norm(model_line):
        text = BANNER_MACHINE_TEXT.format(model_machine=model_machine, data_machine=data_machine)
    else:
        text = BANNER_TEXT.format(model_line=model_line, data_line=data_line)
    return wb.notice(BANNER_TITLE, text, "warning")


# ---------------------------------------------------------------- ③ 參數對應與核對

def map_cells(param, col, units) -> tuple[str, str]:
    """對應表一列的「這份資料的單位」與「核對」兩格（換了下拉時 _ba_map_row 重寫這兩格）。units＝{"model": 參數→單位,
    "data": 欄→單位}。沒有對到 →（「—」、「沒有對到：請選一欄」）。"""
    units = units or {}
    if not col:
        return "—", MAP_STATUS["none"]
    data_unit = (units.get("data") or {}).get(col)
    return (data_unit or "—"), MAP_STATUS[audit.unit_status((units.get("model") or {}).get(param), data_unit)]


def _kind_line(recipe, source) -> str:
    data = recipe.data
    a = kind_words(data.get("value_kind"), data.get("stamp"), data.get("stamp_recorded"))
    b = kind_words(source.value_kind, source.stamp, source.stamp_recorded)
    mine, theirs = bool(source.stamp_recorded), bool(data.get("stamp_recorded"))
    if mine and theirs:   # 條件和 recipe._compatibility 相同：兩邊都記了而取值方式或時間標記不同＝擋下
        same = source.value_kind == data.get("value_kind") and source.stamp == data.get("stamp")
        verdict = "一致" if same else "不同：不能驗證"
    elif mine != theirs:
        verdict = "未記錄，請自行確認（不擋）"
    else:
        verdict = "兩邊都沒有記錄，請自行確認（不擋）"
    return KIND_LINE.format(a=a, b=b, v=verdict)


def mapping_view(recipe, source, mapping: dict) -> html.Div:
    """③ 的表與四行（只是預覽；擋下與否以「驗證這段資料」時的 audit.mapped_source、check_lab_unit 與 apply_recipe 為準）：每個參數
    一列——模型的參數（點位描述）、這份資料的哪一欄（下拉，pattern id {"type": "ba-map", "param": p}）、兩邊的單位（沒記寫「—」）、
    核對（MAP_STATUS）；取樣間隔、取值方式、化驗項目、化驗值的單位四行；MAP_HELP。"""
    params = list(recipe.features["params"])
    model_units = recipe.features.get("units") or {}
    model_desc = recipe.features.get("descriptions") or {}
    units = {"model": dict(model_units), "data": dict(source.units)}
    style = {"border": "1px solid #cbd5e1", "padding": "4px 6px", "fontSize": "12px"}
    options = [{"label": bo.param_label(c, source.descriptions, source.units), "value": c} for c in source.x_columns]
    rows = []
    for p in params:
        col = mapping.get(p)
        data_unit, status = map_cells(p, col, units)
        rows.append(html.Tr([
            html.Td(bo.param_label(p, model_desc, {}), style=style),
            html.Td(dcc.Dropdown(id={"type": "ba-map", "param": p}, options=options, value=col, clearable=True,
                                 placeholder="選一欄"), style={**style, "minWidth": "220px"}),
            html.Td(model_units.get(p) or "—", style=style),
            html.Td(data_unit, id={"type": "ba-map-du", "param": p}, style=style),
            html.Td(status, id={"type": "ba-map-st", "param": p}, style=style)]))
    table = html.Table([html.Thead(html.Tr([html.Th(h, style=style) for h in MAP_HEAD])), html.Tbody(rows)],
                       style={"borderCollapse": "collapse", "margin": "6px 0"})
    a, b = float(recipe.data["sample_seconds"]), float(source.sample_seconds)
    item_a, item_b = str(recipe.data.get("item")), str(source.item)
    lab = audit.unit_status(recipe.data.get("unit"), source.unit)
    lines = [SAMPLE_LINE.format(a=a, b=b, v="一致" if a == b else "不同：不能驗證（系統不重取樣）"),
             _kind_line(recipe, source),
             ITEM_LINE.format(a=item_a, b=item_b, v="" if item_a == item_b else "：請確認是同一種化驗"),
             LAB_UNIT_LINE.format(a=recipe.data.get("unit") or NO_UNIT, b=source.unit or NO_UNIT, v=MAP_STATUS[lab])]
    return html.Div([html.P(MAP_HELP, className="pg-help"), html.Div(table, style={"overflowX": "auto"}),
                     *[html.P(line) for line in lines]])


# ---------------------------------------------------------------- ④ 選時段

def draft_lines(res: dict, *, has_mode: bool) -> list:
    """④ 圖下的批數（Q7 (a)；2.1 版 B 第 2 輪必修 1）：草稿用不選參數的配方切，只寫「在完整度之前就判定」的幾種原因——這幾種的批數由
    lab_batches 的判定先後（PRECEDENCE：都排在 incomplete 前面）保證和 ⑤ 相同；「其餘」＝例行 − 這三種（不是可用＋含停機＋跨產品：
    不選參數時 lab_batches 仍用列數判資料不完整，那幾批也在「其餘」裡），所以四項加起來＝例行。沒有運轉狀態欄時停機中取樣寫「—」。
    另接 apply_recipe 的 timezone_differs 提醒原文（時區一致，§1.4 第 16 點）。"""
    s = res["summary"]
    by = s.get("by_reason") or {}
    routine = int(s["n_routine"])
    boxed = int(by.get("outside_intervals", 0) + by.get("in_excluded", 0))
    shutdown = int(by.get("sampled_in_shutdown", 0))
    other = int(by.get("no_previous", 0) + by.get("gap_too_long", 0))
    lines = [DRAFT_TEXT.format(routine=routine, boxed=boxed, shutdown=shutdown if has_mode else "—", other=other,
                               rest=routine - boxed - shutdown - other, extra=int(s["n_extra"]))]
    lines += [str(w["text"]) for w in res.get("recipe_warnings") or [] if w.get("code") == "timezone_differs"]
    return lines


def _interval_list(intervals, result, timezone_name) -> list:
    """④ 的時段清單（起、迄、例行與可用批數），每段一顆「刪除」（pattern id {"type": "ba-iv-del", …}）。"""
    items = bo.interval_items(intervals or bw.EMPTY_INTERVALS, result, timezone_name, modeling_name="要驗證的時段")
    if not items:
        return [html.P(NO_INTERVAL_TEXT, className="pg-help")]
    return [html.Div([html.Span(it["text"]),
                      html.Button("刪除", id={"type": "ba-iv-del", "kind": it["kind"], "index": it["index"]}, n_clicks=0,
                                  className="pg-button")], className="pg-toolbar") for it in items]


# ---------------------------------------------------------------- ⑤ 驗證這段資料

def counts_text(counts: dict) -> str:
    """COUNTS_TEXT；沒有運轉狀態欄或產品欄時那幾格是 None，寫「—」（寫 0 會被讀成「真的沒有」；B 建議修 6）。"""
    return COUNTS_TEXT.format(**{k: ("—" if v is None else v) for k, v in counts.items()})


def settings_key(model_id, q, mapping, intervals, labels) -> str:
    """按「驗證」時的設定（A 必修 10）：模型、這份資料（q 的 name／machine／item）、排序後的對應、正規化的時段、去頭尾空白的三格 →
    sha256。保存時和畫面上的比，不同就擋下（AUDIT_STALE_TEXT）。"""
    q = q or {}
    try:
        period: Any = rc.normalize_intervals(*bw._boxes(intervals))
    except (ValueError, TypeError):
        period = {"raw": intervals}
    labels = labels or {}
    doc = {"model": model_id, "data": [q.get("name"), q.get("machine"), q.get("item")],
           "mapping": sorted([str(k), None if v is None else str(v)] for k, v in (mapping or {}).items()),
           "period": period, "labels": [str(labels.get(k) or "").strip() for k in ("line", "product", "part")]}
    return hashlib.sha256(json.dumps(doc, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def run_audit(folder, model_id, q, mapping, intervals, labels) -> tuple[int, dict]:
    """⑤（設計 §2.9「計算」；施工圖 §3.5 的 13 步）：照模型保存的配方重算這段資料（和建模同一段程式），算製程指標、這段資料上的預測
    成績（不受建模時的結論影響）、可信範圍、化驗值本身、關係檢查（照建模時的結論做不做）、每批的標示、批數與跨線提醒。結果放進
    _RESULTS；回 (token, res)（res 含私有鍵 _labels、_mapping、_period、_data、_model、_settings、_model_id、_recipe、_xstar、_saved）。

    Raises:
        AuditEmpty: 0 批、全是建模用過的批、每一批都有指標算不出來（訊息後面接批數那一句）。
        ValueError: 白話——沒選模型、三格標籤不對、沒載入資料、模型檔讀不出或對不上、化驗值或參數的單位不同、對應不完整、
            apply_recipe 的相容檢查（取樣間隔、取值方式、缺參數）。
    """
    if not model_id:
        raise ValueError(PICK_MODEL_TEXT)
    labels = labels or {}
    if not bw.labels_ok(labels.get("line"), labels.get("product"), labels.get("part")):
        raise ValueError(AUDIT_LABELS_TEXT)
    report, payload = _model(folder, model_id)
    recipe = rc.recipe_from_dict(report["recipe"])
    m, cols, gx, gy = payload["model"]
    if not q:
        raise ValueError(LOAD_PROMPT)
    raw = bw.lab_source_for(q)                                                       # 第 2 步
    audit.check_lab_unit(recipe.data["unit"], raw.unit)
    src = audit.mapped_source(raw, mapping or {}, recipe)
    modeling, excluded = bw._boxes(intervals)                                         # 第 3 步：和建模同一段程式
    res = rc.apply_recipe(src, recipe, modeling=modeling, excluded=excluded, keep=lb.KEEPABLE)
    br = res["batch_rows"]                                                            # 第 4 步
    kept = br[br["batch"].notna()].sort_values("batch")
    ids = [str(s) for s in res["batch_ids"]]
    if ids != [str(s) for s in kept["sample_id"]]:
        raise ValueError("留下的批和切批結果的順序對不上（程式錯誤）。")
    same = str(src.machine) == str(recipe.data["machine"])
    hit: set = set()
    if same and recipe.intervals["excluded"]:   # 建模時排除區間那一次：多切一次（不選參數），讀 in_excluded（A 必修 1）
        rx = rc.apply_recipe(src, rc.build_recipe(src, recipe.batch_rule, (), modeling=None,
                                                  excluded=recipe.intervals["excluded"]), keep=lb.KEEPABLE)
        hit = {str(s) for s, rs in zip(rx["batch_rows"]["sample_id"], rx["batch_rows"]["reasons"]) if "in_excluded" in list(rs)}
    side = audit.model_side(recipe, gy)
    r = audit.roles(kept, side, machine=src.machine, in_model_excluded=[s in hit for s in ids])
    X = res["xs"][list(cols)].to_numpy(dtype=float)                                   # 第 5 步（照模型的欄名取）
    finite = np.isfinite(X).all(axis=1)
    used = [role == "used" for role in r["role"]]
    scored = [i for i in range(len(ids)) if not used[i] and finite[i]]
    nonfinite = [i for i in range(len(ids)) if not used[i] and not finite[i]]
    reasons = [str(x) for x in kept["reason"]]
    summary_cut = res["summary"]
    by = summary_cut.get("by_reason") or {}
    has_mode = bool(raw.has_mode_column)
    has_product = int(raw.frame["grade_label"].astype(str).nunique()) > 1
    counts = {"routine": int(summary_cut["n_routine"]), "scored": len(scored),
              "not_steady": sum(reasons[i] == "not_steady" for i in scored) if has_mode else None,
              "cross": sum(reasons[i] == "cross_product" for i in scored) if has_product else None,
              "used": int(sum(used)), "nonfinite": len(nonfinite),
              "shutdown": int(by.get("sampled_in_shutdown", 0)) if has_mode else None,
              "incomplete": int(by.get("incomplete", 0)),
              "boxed": int(by.get("outside_intervals", 0) + by.get("in_excluded", 0)),
              "other": int(by.get("no_previous", 0) + by.get("gap_too_long", 0)), "extra": int(summary_cut["n_extra"])}
    if not ids:
        raise AuditEmpty(NO_BATCH_TEXT + counts_text(counts))
    if not scored:
        raise AuditEmpty((ALL_USED_TEXT if any(used) else ALL_NONFINITE_TEXT) + counts_text(counts))
    Xs = X[scored]                                                                    # 第 6 步
    sc = score_batches(m, Xs)
    batches, summary = sc["batches"], sc["summary"]
    flags = [bw.process_flags(b, summary) for b in batches]
    x_out = [bool(f["any"]) for f in flags]
    y_out = [b.get("yhat_in_range") is False for b in batches]
    local_of = {str(s): str(t) for s, t in zip(br["sample_id"], br["local_time"])}
    scored_ids = [ids[i] for i in scored]
    scored_local = [local_of[s] for s in scored_ids]
    y_all = np.asarray(res["y"], dtype=float)
    y_scored = y_all[scored]
    valid_flagged = bw.flag_summary(flags, batches, summary, scored_ids, scored_local)
    period_of = audit.segments_of(kept["window_end"], modeling, excluded)            # 第 7 步（每一段的第一批不評）
    parts = audit.holdout_parts(ids, scored_ids, (recipe.split or {})["train_ids"], period_of=period_of)
    audit_holdout, audit_skip = None, None
    try:
        seq = fs.holdout_sequence(parts["order"], train_ids=parts["train_ids"], dropped_ids=parts["dropped_ids"],
                                  valid_ids=parts["valid_ids"], evaluated_ids=parts["evaluated_ids"])
    except ValueError:
        audit_skip = AUDIT_SKIP_TEXT
    else:
        yhat_of = {s: float(b["yhat"]) for s, b in zip(scored_ids, batches)}
        y_seq = np.r_[np.asarray(gy, dtype=float), y_all]
        audit_holdout = fs.holdout_skill(y_seq, seq["eval_idx"], seq["mean_idx"], [yhat_of[s] for s in parts["evaluated_ids"]])
    coverage = fs.band_coverage(y_scored, [b["band_lo"] for b in batches], [b["band_hi"] for b in batches], y_ref=gy)  # 第 8 步
    coverage["reason"] = None if m.cv_.available else ("few" if m.n_golden_ < DEFAULT.cv_plus_min_obs else "folds")
    gy_f = np.asarray(gy, dtype=float)                                                # 第 9 步（未校準，只放工程細節）
    gy_f = gy_f[np.isfinite(gy_f)]
    if gy_f.size >= DEFAULT.g1_min_golden:
        pts = YHistoryMonitor().fit(gy_f).score(y_scored)
        g1 = {**pts["summary"], "n_flagged": int(sum(bool(p["g1_alarm"]) for p in pts["points"]))}
    else:
        g1 = {"unavailable": f"建模用的化驗值只有 {gy_f.size} 筆（少於 {DEFAULT.g1_min_golden} 筆）", "n_flagged": None}
    saved = report["results"]["holdout"]                                              # 第 10 步：照建模時的結論收起
    cur = bw.current_verdict(saved)                                                   # F1：舊規則存的照現在的規則（存檔、快取不改）
    hold = saved if "r2_floor" in saved["verdict"] else {**saved, "verdict": cur}    # F1：存下的審查報告一律帶門檻
    if cur["do_g2"]:
        try:
            rm = fit_residual_monitor(m, gx, gy)
            rr = score_residuals(rm, m, Xs, y_scored)
            residual: dict = {**rr["summary"], "null_kind": rr["null_kind"]}
        except ValueError as e:
            residual = {"unavailable": str(e)}
    else:
        residual = {"skipped": "too_few" if cur["status"] == "too_few" else "not_mean"}   # 和現在同一個規則
    roles_s = [r["role"][i] for i in scored]                                          # 第 11 步
    model_labels = {k: str(report["labels"][k]) for k in ("line", "product", "part")}
    data_labels = {k: str(labels.get(k) or "").strip() for k in ("line", "product", "part")}
    cross_line = {"machine_differs": not same, "model_machine": str(recipe.data["machine"]), "data_machine": str(raw.machine),
                  "labels_differ": [k for k in ("line", "product", "part")
                                    if store._norm(model_labels[k]) != store._norm(data_labels[k])],
                  "time_matched": r["time_matched"], "same_values": r["same_values"], "time_only": r["time_only"]}  # 第 12 步
    used_mapping = {p: str(mapping[p]) for p in recipe.features["params"]}
    period = rc.normalize_intervals(modeling, excluded)
    fingerprint = hashlib.sha256(json.dumps([model_id, q.get("name"), q.get("machine"), q.get("item"), used_mapping, period],
                                            ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    out: dict = {
        "kind": store.AUDIT_RESULT_KIND, "sample_ids": scored_ids, "sample_local": scored_local,
        "y": [float(v) for v in y_scored], "x_out": x_out, "y_out": y_out, "flags": flags, "batches": batches, "summary": summary,
        "holdout": hold, "model_info": report["results"]["model_info"], "n_train": report["results"]["n_train"],
        "audit_holdout": audit_holdout, "audit_skip": audit_skip, "first_skipped": list(parts["first_skipped"]),
        "first_local": [local_of[s] for s in parts["first_skipped"]],
        "coverage": coverage, "g1": g1, "y_monitor": {"residual": residual, "g1": g1}, "valid_flagged": valid_flagged,
        "rbc_clear": bw.rbc_clear(m, Xs),
        "roles": roles_s, "role_reasons": [r["reason"][i] for i in scored], "early": [bool(r["early"][i]) for i in scored],
        "batch_reason": [reasons[i] for i in scored],
        "counts": counts, "has_mode": has_mode, "has_product": has_product,
        "n_valid_in": int(sum(role == "valid" for role in roles_s)), "all_valid": all(role == "valid" for role in roles_s),
        "skipped_nonfinite": [ids[i] for i in nonfinite], "skipped_local": [local_of[ids[i]] for i in nonfinite],
        "cross_line": cross_line, "label_values": {"model": model_labels, "data": data_labels},
        "recipe_warnings": list(res["recipe_warnings"]),
        "tol_seconds": float(audit.TOL_INTERVALS * float(recipe.data["sample_seconds"])),
        "unit": raw.unit, "clock": bw._clock({"source": {"kind": raw.kind}}), "tz": recipe.batch_rule.timezone,
        "item": raw.item, "machine": raw.machine, "title": raw.title,
        "audited_at": datetime.now(timezone.utc).isoformat(), "fingerprint": fingerprint}
    out.update(  # 第 13 步：私有鍵（不存進 results；audit_report 從前五個組報告頂層，_settings 給保存時核對）
        _labels=data_labels, _mapping=used_mapping, _period=period,
        _data=rc.build_recipe(raw, recipe.batch_rule, ()).data,
        _model={"model_id": model_id, "name": report["labels"]["name"], "version": report["version"],
                "label_key": report["label_key"], "labels": report["labels"],
                "algorithm": (recipe.model or {})["algorithm"],
                "model_sha256": report["model_sha256"], "validation_current": report["validation"]["current"],
                "n_train": report["results"]["n_train"], "n_valid": saved["n_valid"]},
        _settings=settings_key(model_id, q, mapping, intervals, labels), _model_id=model_id, _recipe=report["recipe"],
        _xstar=Xs, _saved={})
    tok = next(bw._token)
    _RESULTS[tok] = out
    return tok, out


def audit_marks(res: dict, i: int) -> list[str]:
    """第 i 批（拿來驗證的批）的標示：建模那一側的角色（建模時的驗證批、建模時排除與原因）、早於建模期間、批內含停機或開機穩定期、
    跨產品（ROLE_TEXT；設計 6c）。"""
    out: list[str] = []
    role = (res.get("roles") or [None] * (i + 1))[i]
    if role == "gold_excluded":
        code = (res.get("role_reasons") or [None] * (i + 1))[i]
        out.append(ROLE_TEXT["gold_excluded"].format(reason=bw.GOLD_REASONS.get(str(code), bw.GOLD_REASONS["manual"])))
    elif role:
        out.append(ROLE_TEXT[role])
    if (res.get("early") or [False] * (i + 1))[i]:
        out.append(ROLE_TEXT["early"])
    kind = (res.get("batch_reason") or [None] * (i + 1))[i]
    if kind in ("not_steady", "cross_product"):
        out.append(ROLE_TEXT[kind])
    return out


def audit_view(res: dict, *, model_current: dict, saved: bool = False) -> html.Div:
    """⑤ 的結果（剛驗證完與歷史分析共用；只讀 JSON 安全的鍵）。由上而下：建模時與這次的兩行結論；批數與提醒；跨線提醒；這段資料上的
    預測成績與可信範圍（6b）；收起的原因；模型是較早的計算方法時的說明（OLD_ALG_NOTE，修正回合 1 B5）；三張卡（第⑨關同一套函式，
    audit=True）；歷史分析打開時（saved）另畫化驗值走勢；工程細節。
    主畫面（工程細節以外）不得出現術語、括號不套括號（T-W3c-11）。"""
    hold = res["holdout"]
    seen = bw.current_verdict(hold)   # F1：F1 之前存的驗證紀錄照現在的規則讀（存檔不改）
    ah = res.get("audit_holdout")
    ah_now = None if ah is None else bw.current_verdict(ah)
    cl = res.get("cross_line") or {}
    mi = res.get("model_info") or {}
    # F1：模型的驗證紀錄（model_current）和決定收不收預測值的那一份（seen）用同一個門檻換算
    out: list = [html.P(html.Strong(SEEN_LINE.format(n=hold["n_valid"],
                                                     verdict=bw.verdict_title(model_current, floor=seen["r2_floor"]))),
                        style={"margin": "4px 0"})]
    none_text = THIS_NONE.format(why=res.get("audit_skip") or AUDIT_SKIP_TEXT)
    if ah is None:                                                                    # 1.
        out.append(html.P(html.Strong(none_text), style={"margin": "4px 0"}))
    else:
        v = ah["verdict"]
        title = THIS_TOO_FEW if v["status"] == "too_few" else bw.verdict_title(
            {"status": v["status"], "model": ah["model"], "min_r2": v["min_r2"],
             **({"r2_floor": v["r2_floor"]} if "r2_floor" in v else {})})
        out.append(html.P(html.Strong(THIS_LINE.format(m=ah["n_valid"], verdict=title)), style={"margin": "4px 0"}))
        if v.get("few"):
            out.append(wb.notice("請留意", FEW_PRED_TEXT.format(m=ah["n_valid"], few=v["valid_few"]), "warning"))
    if seen["rule_changed"]:   # 只有 F1 之前存的驗證紀錄才會（F1 之後的 run_audit 存的 holdout 一律有 r2_floor）
        out.append(wb.notice(bw.OLD_RULE_TITLE, OLD_RULE_RECORD.format(
            old=bw.VERDICT_TITLE.get(str(hold["verdict"].get("status")), ""), floor=seen["r2_floor"]), "warning"))
    out.append(html.P(counts_text(res["counts"])))                                   # 2.
    if not res.get("has_mode"):
        out.append(html.P(NO_MODE_NOTE, className="pg-help"))
    if not res.get("has_product"):
        out.append(html.P(NO_PRODUCT_NOTE, className="pg-help"))
    n_scored = len(res["sample_ids"])
    if n_scored < int(DEFAULT.batch_valid_min):
        out.append(wb.notice("請留意", FEW_SCORED_TEXT.format(n=n_scored, few=int(DEFAULT.batch_valid_min)), "warning"))
    if res.get("all_valid"):
        out.append(wb.notice("請留意", ALL_VALID_TEXT, "warning"))
    out.extend(html.P(str(w["text"]), className="pg-help") for w in res.get("recipe_warnings") or []
               if w.get("code") == "timezone_differs")                                # 時區不同的提醒寫在 ④ 與 ⑤（§1.4 第 16 點）
    shown = res.get("label_values") or {}                                              # 3. 跨線
    for key in cl.get("labels_differ") or []:
        out.append(html.P(LABELS_DIFFER.format(what=LABEL_ZH.get(key, key), model=(shown.get("model") or {}).get(key, "—"),
                                               data=(shown.get("data") or {}).get(key, "—"))))
    if cl.get("machine_differs") and int(cl.get("same_values") or 0) > 0:
        m, k = int(cl.get("time_matched") or 0), int(cl["same_values"])
        if m and k / m >= audit.SAME_LINE_FRAC:
            out.append(wb.notice("請留意", OVERLAP_SAME_LINE.format(data=cl.get("data_machine"), model=cl.get("model_machine"),
                                                                 m=m, k=k), "warning"))
        else:
            out.append(html.P(OVERLAP_COINCIDENCE.format(m=m, k=k)))
    elif not cl.get("machine_differs") and int(cl.get("time_only") or 0) > 0:
        out.append(wb.notice("請留意", TIME_ONLY_NOTE.format(j=int(cl["time_only"])), "warning"))
    out.append(html.H4(PRED_HEAD))                                                    # 4. 這段資料上的預測成績（6b）
    if ah is None:
        out.append(html.P(none_text))
    else:
        v = ah["verdict"]
        out.append(html.Div(bw._numbers_table({"holdout": ah, "unit": res.get("unit")}), style={"overflowX": "auto"}))
        out.append(html.P(bw.COMPARE_TEXT.format(a=bw._vs(ah["model"]["rmse"], ah["last_value"]["rmse"]),
                                                 b=bw._vs(ah["model"]["rmse"], ah["mean"]["rmse"]))))
        out.extend(bw.pred_spread_lines(ah))   # F1（R-30 第 2 點、R-26 第 2 點）
        out.append(html.P(bw.R2_HELP.format(margin=bw._pct(v["margin"]), r2=v["min_r2"],
                                            floor=(ah_now or {}).get("r2_floor", DEFAULT.batch_skill_r2_floor)),
                          className="pg-help"))
        if res.get("first_local"):
            out.append(html.P(FIRST_NOTE.format(times=bw._times(list(res["first_local"]), {})), className="pg-help"))
        if res.get("n_valid_in"):
            out.append(html.P(VALID_IN_NOTE.format(v=res["n_valid_in"])))
        if cl.get("machine_differs"):
            out.append(html.P(CROSS_NOTE))
    cov = res["coverage"]
    if cov.get("available"):
        text = COVER_TEXT.format(n=cov["n"], k=cov["k"], pct=bw._pct_fine(cov["frac"]), target=bw._pct(1 - float(mi["alpha"])))
        if cov.get("width_over_sd") is not None:
            text += bw.COVER_WIDTH.format(w=float(cov["width_over_sd"]))
        if not seen["show_prediction"]:
            text += bw.COVER_HIDDEN
        out.append(html.P(text))
    else:
        out.append(html.P(bw.COVER_FEW.format(need=DEFAULT.cv_plus_min_obs) if cov.get("reason") == "few" else bw.COVER_FOLDS))
    if not seen["show_prediction"]:                                                   # 5. 收起的原因（照建模時的結論）
        if seen["status"] == "too_few":
            out.append(html.P(PRED_GATE_TOO_FEW.format(n=hold["n_valid"])))
        else:
            out.append(html.P(PRED_GATE_NOTE.format(reason=bw._pred_text(seen).replace("預測值：不顯示——", "", 1))))
    out.append(html.P(G2_GATE_NOTE.format(title=bw.VERDICT_TITLE.get(str(seen["status"]), str(seen["status"]))),
                      className="pg-help"))
    if (mi.get("algorithm") or "batch-avm-v1") == "batch-avm-v1":   # 修正回合 1 B5：較早的計算方法（同 ① 的說明；沒記＝AF6 的舊模型）
        out.append(wb.notice("較早的計算方法", OLD_ALG_NOTE, "warning"))  # 歷史分析打開紀錄時也看得到「兩張卡的批數可能不同」
    out.append(bw.lab_result_cards(res, {"current": model_current}, audit=True))     # 6.
    if saved:                                                                         # 7. 圖（剛驗證完時在 ba-graph）
        out.append(dcc.Graph(figure=bw.lab_validation_figure(res, audit=True), config={**wb.GRAPH_CONFIG, "displayModeBar": False}))
    if seen["show_prediction"] and ah_now is not None and ah_now["status"] in ("none", "below_last", "below_mean", "level_only"):
        out.append(wb.notice("請留意", PRED_WEAK_NOTE.format(title=bw.VERDICT_TITLE[ah_now["status"]]), "warning"))
    tech: list = [html.Summary("工程細節"),                                            # 8.
                  html.P(MATCH_TECH.format(sec=float(res.get("tol_seconds") or 0.0), k=audit.TOL_INTERVALS)),
                  *[html.P(str(w["text"])) for w in res.get("recipe_warnings") or []],
                  html.P(bw.ALGORITHM_LINE.format(text=bw.algorithm_text(mi.get("algorithm"))))]
    if res.get("skipped_nonfinite"):
        tech.append(html.P(SKIPPED_TECH.format(times=bw._times(list(res.get("skipped_local") or []), {}))))
    out.append(html.Details(tech, className="pg-optional-tools pg-help"))
    return html.Div(out)


def audit_choices(res: dict) -> tuple[list, int | None]:
    """選一批看細節的下拉：「{當地時間}｜化驗值 {值}」＋（有標示時）「｜{標示}」＋（製程指標超出建模範圍，或預測值顯示而且超出範圍時）
    「｜需要確認」；預設第一個要確認的、沒有就第 0 批。"""
    show = bw.current_verdict(res["holdout"])["show_prediction"]   # F1：舊規則存的照現在的規則
    need = [bool(x or (show and yo)) for x, yo in zip(res["x_out"], res["y_out"])]
    options = []
    for i, (t, v, n) in enumerate(zip(res["sample_local"], res["y"], need)):
        marks = audit_marks(res, i)
        options.append({"label": f"{t}｜化驗值 {v:g}" + (f"｜{'、'.join(marks)}" if marks else "") + ("｜需要確認" if n else ""),
                        "value": i})
    return options, (next((i for i, n in enumerate(need) if n), 0) if options else None)


def audit_detail(res: dict, i: int, model) -> html.Div:
    """第 i 批的細節：這一批的標示（DETAIL_ROLE；沒有就不寫）＋第⑨關同一個細節（bw.lab_batch_detail(…, model=…, audit=True)：
    偏離排行用這個模型、預測值照建模時的結論收起）。model＝(模型, 指標欄, 建模用的批的 X*, y)。"""
    marks = audit_marks(res, i)
    head = [html.P(DETAIL_ROLE.format(text="、".join(marks)))] if marks else []
    return html.Div(head + [bw.lab_batch_detail(res, i, model=model, audit=True)])


# ---------------------------------------------------------------- ⑥ 保存這次驗證

def default_title(res: dict) -> str:
    """「{模型名稱}｜{資料標題或資料集名}·{機台}｜{拿來驗證的第一批～最後一批的當地日期}」（不加「驗證｜」：清單會加；B 建議修 10），
    超過 100 字截掉。"""
    data = res.get("_data") or {}
    local = list(res.get("sample_local") or [])
    span = f"{str(local[0])[:10]}～{str(local[-1])[:10]}" if local else "—"
    text = f"{(res.get('_model') or {}).get('name')}｜{data.get('title') or data.get('dataset')}·{res.get('machine')}｜{span}"
    return text[:100]


def audit_report(res: dict, *, audit_id: str, by: str, title: str) -> dict:
    """審查報告的 report.json（施工圖 §4.1；archive.json_safe 後，NaN 與 inf 變 null）：頂層 model、data、labels、mapping、period
    來自 res 的私有鍵，cross_line 和 results.cross_line 同一份；results＝res 裡不以 _ 開頭的鍵。"""
    return archive.json_safe({
        "schema_version": store.SCHEMA_VERSION, "kind": store.KIND_AUDIT, "id": audit_id, "audit_id": audit_id,
        "title": title, "status": "historical_analysis", "published": False, "limitations": AUDIT_LIMITATIONS,
        "created_at": datetime.now(timezone.utc).isoformat(), "created_by": by, "model": res["_model"], "data": res["_data"],
        "labels": res["_labels"], "cross_line": res["cross_line"], "mapping": res["_mapping"], "period": res["_period"],
        "results": {k: v for k, v in res.items() if not k.startswith("_")}})


def save_audit(folder, tok, *, by: str, title: str, current: str) -> str:
    """⑥：res＝_RESULTS[tok]（CacheMiss 照原樣）；保存人 1～40 字（SAVE_BY_TEXT）、名稱 ≤ 100 字（空的用 default_title）；按「驗證」
    之後改了設定（res["_settings"] != current）→ AUDIT_STALE_TEXT（A 必修 10）。在 file_lock(<folder>) 裡查同一個驗證結果、同一組
    保存人與名稱存過沒有，有就回同一個 id（連按兩下不多存；鎖可重入，store.save_audit 裡同一把鎖只加深度）；否則
    store.save_audit（寫檔前確認讀得回來、只有 report.json、不覆蓋），記下。回 audit_id。

    Raises:
        ValueError: 上面三句；LockBusy → SAVE_BUSY_TEXT；其他 OSError → archive.SAVE_RETRY_TEXT（附檔名）；store.save_audit 寫檔前
            檢查不過的那句照原樣。
        CacheMiss: 這次驗證的結果被擠掉（AUDIT_MISSING）。
    """
    res = _RESULTS[tok]
    by = (by or "").strip()
    if not by or len(by) > bw.LABEL_MAX:
        raise ValueError(SAVE_BY_TEXT)
    title = (title or "").strip() or default_title(res)
    if len(title) > 100:
        raise ValueError(TITLE_TEXT)
    if res.get("_settings") != current:
        raise ValueError(AUDIT_STALE_TEXT)
    dedup = by + "\x1e" + title
    try:
        with file_lock(str(Path(folder))):
            done = res.setdefault("_saved", {}).get(dedup)
            if done:
                return done
            audit_id = uuid4().hex
            store.save_audit(folder, audit_id=audit_id,
                             build=lambda: audit_report(res, audit_id=audit_id, by=by, title=title))
            res["_saved"][dedup] = audit_id
            return audit_id
    except LockBusy:   # LockBusy 是 ValueError 的子類，要先接
        raise ValueError(SAVE_BUSY_TEXT) from None
    except OSError as e:
        raise ValueError(archive.SAVE_RETRY_TEXT.format(name=_os_name(e))) from None


def audit_report_view(report: dict) -> html.Div:
    """歷史分析打開審查報告（只讀 JSON）：名稱、用途與限制、機台不同時的橫幅（同頁首那一句）、模型那一行（名稱、模型 v{n}、計算方法
    白話；FOLDER 有設定而模型檔已不在時接 MODEL_GONE_NOTE——W3b §4.4）、資料那一行、三格標籤、存下的結果（audit_view(saved=True)：
    跨線、用過與時間對得上的提醒照存下的 cross_line 顯示）、SAVED_DETAIL_NOTE。"""
    model, data, labels = report["model"], report.get("data") or {}, report["labels"]
    cross = report.get("cross_line") or {}
    gone = FOLDER is not None and not store.archive_path(FOLDER, model["model_id"]).exists()
    out: list = [html.H3(report["title"]),
                 wb.notice("驗證紀錄的用途與限制", report.get("limitations") or AUDIT_LIMITATIONS, "warning")]
    if cross.get("machine_differs"):   # 和頁首同一個來源（banner；修正回合 1 B1）
        out.append(banner((model.get("labels") or {}).get("line", "—"), labels["line"], cross.get("model_machine"),
                          cross.get("data_machine")))
    out += [html.P(f"模型：{model['name']}·模型 v{model['version']}·{bw.algorithm_short(model.get('algorithm'))}"
                   + (MODEL_GONE_NOTE if gone else ""), className="pg-help"),
            html.P(f"資料：{data.get('title') or data.get('dataset')}·機台 {data.get('machine')}·化驗項目 {data.get('item')}；"
                   f"保存人 {report['created_by']}；保存時間 {wb.shown_time(report['created_at'])}", className="pg-help"),
            html.P(f"這份資料的線別 {labels['line']}　產品別 {labels['product']}　料號別 {labels['part']}", className="pg-help"),
            audit_view(report["results"], model_current=model["validation_current"], saved=True),
            html.P(SAVED_DETAIL_NOTE, className="pg-help")]
    return html.Div(out)


# ---------------------------------------------------------------- 版面

def layout() -> list:
    """審查頁（掛在 demo_app 的 scr-batchaudit）。callback 用到的元件全部在初始畫面裡（test_workbench_ui）；動態產生的只有對應表的
    下拉與時段的刪除鈕（pattern id）。"""
    row = {"display": "flex", "gap": "12px", "flexWrap": "wrap", "margin": "8px 0"}
    return [
        html.Div(id="ba-banner"),                       # 機台不同時的橘色固定橫幅（只由 _ba_banner 寫；CSS sticky）
        html.H2(PAGE_TITLE), html.P(PAGE_INTRO, className="pg-help"),
        bw._card([html.H4(STEP_TITLES[0], style={"margin": "0 0 8px"}),
                  dcc.Dropdown(id="ba-model", options=[], value=None, clearable=False, placeholder="選一個已保存的品質模型"),
                  html.Div(id="ba-model-msg", role="status", className="pg-help"),
                  html.Div(id="ba-model-info", style={"fontSize": "13px"})]),
        bw._card([html.H4(STEP_TITLES[1], style={"margin": "0 0 8px"}),
                  html.Div(style=row, children=[
                      bw._labeled("資料來源", dcc.Dropdown(id="ba-dataset", options=[], value=None, clearable=False)),
                      bw._labeled("機台", dcc.RadioItems(id="ba-machine", options=[], value=None, style={"fontSize": "13px"})),
                      bw._labeled("化驗項目", dcc.Dropdown(id="ba-item", options=[], value=None, clearable=False))]),
                  html.Div(id="ba-source-note", className="pg-help"),
                  html.Div(style=row, children=[
                      bw._labeled("這份資料的線別", dcc.Input(id="ba-line", type="text", maxLength=bw.LABEL_MAX,
                                                         placeholder="預設帶模型的；別台機台時帶這份資料的機台名稱")),
                      bw._labeled("產品別", dcc.Input(id="ba-product", type="text", maxLength=bw.LABEL_MAX)),
                      bw._labeled("料號別", dcc.Input(id="ba-part", type="text", maxLength=bw.LABEL_MAX))]),
                  html.P(bw.LABEL_NOTE, className="pg-help"),
                  wb.button("載入這份資料", "ba-load", primary=True),
                  html.Div(LOAD_PROMPT, id="ba-load-msg", role="status", style={"fontSize": "13px"})]),
        bw._card([html.H4(STEP_TITLES[2], style={"margin": "0 0 8px"}), html.Div(id="ba-map-table")]),
        bw._card([html.H4(STEP_TITLES[3], style={"margin": "0 0 8px"}),
                  html.Div(id="ba-period-help", className="pg-help"),
                  dcc.Graph(id="ba-overview", figure=go.Figure(), config=wb.GRAPH_CONFIG),
                  html.Div([dcc.Input(id="ba-box-start", type="text", placeholder="起：YYYY-MM-DD HH:MM（圖上的時間）"),
                            dcc.Input(id="ba-box-end", type="text", placeholder="迄：YYYY-MM-DD HH:MM（圖上的時間，不含）"),
                            wb.button("加入要驗證的時段", "ba-add-period"), wb.button("加入排除區間", "ba-add-exclude")],
                           className="pg-toolbar"),
                  html.Div(id="ba-interval-msg", className="pg-help", role="status"),
                  html.Div(id="ba-interval-list"),
                  html.Div(id="ba-draft-summary", role="status", style={"fontSize": "13px", "margin": "8px 0"})]),
        bw._card([html.H4(STEP_TITLES[4], style={"margin": "0 0 8px"}),
                  wb.button(RUN_LABEL, "ba-run", primary=True),
                  dcc.Loading(html.Div(id="ba-out", role="status", style={"marginTop": "8px", "fontSize": "13px"}), delay_show=0),
                  dcc.Graph(id="ba-graph", figure=go.Figure(), config={**wb.GRAPH_CONFIG, "displayModeBar": False}),
                  html.Label("選一批看細節", htmlFor="ba-inspect"),
                  dcc.Dropdown(id="ba-inspect", options=[], value=None, placeholder="驗證後選擇批次", clearable=False),
                  html.Div("點上圖任一批 → 展開那一批的細節", className="pg-help"),
                  html.Div(id="ba-detail", style={"marginTop": "8px"})]),
        bw._card([html.H4(STEP_TITLES[5], style={"margin": "0 0 8px"}), html.P(SAVE_HELP, className="pg-help"),
                  html.Div(style=row, children=[
                      bw._labeled("保存人（必填）", dcc.Input(id="ba-save-by", type="text", maxLength=bw.LABEL_MAX,
                                                         placeholder="姓名或工號")),
                      bw._labeled("名稱（選填）", dcc.Input(id="ba-title", type="text", maxLength=100,
                                                       placeholder="不填＝模型名稱｜資料·機台｜日期"))]),
                  wb.button("保存這次驗證", "ba-save", primary=True),
                  html.Div(id="ba-save-msg", role="status", style={"fontSize": "13px", "marginTop": "6px"})]),
        dcc.Store(id="ba-q"), dcc.Store(id="ba-token"), dcc.Store(id="ba-intervals", data=bw.EMPTY_INTERVALS),
        dcc.Store(id="ba-labels-auto"), dcc.Store(id="ba-map-units"),
    ]


# ---------------------------------------------------------------- callbacks（薄殼）

def _screen_mapping(values, ids) -> dict:
    """對應表的下拉（pattern ALL 的值與 id）→ {模型的參數: 這份資料的欄或 None}。"""
    return {str((cid or {}).get("param")): value for cid, value in zip(ids or [], values or [])}


def register(app, *, folder) -> None:
    """把審查頁的 callbacks 掛上 app（demo_app 呼叫）。``folder``＝MODELS_DIR/batch_analyses（和精靈第⑨關、歷史分析同一個資料夾）；
    存進模組變數 FOLDER，callback 每次呼叫時才讀（測試換得掉）。重新掛上的按鈕（值 0）不是點擊。"""
    global FOLDER
    FOLDER = folder

    @app.callback(Output("ba-model", "options"), Output("ba-model", "value"), Output("ba-model-msg", "children"),
                  Input("screen", "data"), State("ba-model", "value"), prevent_initial_call=True)
    def _ba_models(screen, value):
        """進這一頁時重讀模型清單（只讀 report.json）：目前的值還在就不動，否則預設最新的。"""
        if screen != "batchaudit":
            return no_update, no_update, no_update
        try:
            options, default, errors = model_options(FOLDER)
        except OSError as e:
            return no_update, no_update, _red(MODEL_LIST_FAIL.format(name=_os_name(e)))
        if not options:
            return [], None, NO_MODEL_TEXT
        chosen = value if value in {o["value"] for o in options} else default
        return options, (no_update if chosen == value else chosen), (MODEL_ERRORS.format(errors="；".join(errors)) if errors else "")

    @app.callback(Output("ba-model-info", "children"), Input("ba-model", "value"))
    def _ba_model_info(model_id):
        if not model_id:
            return ""
        try:
            return model_view(_report(FOLDER, model_id))
        except (ValueError, OSError) as e:
            return _red(str(e))

    @app.callback(Output("ba-line", "value"), Output("ba-product", "value"), Output("ba-part", "value"),
                  Output("ba-labels-auto", "data"),
                  Input("ba-model", "value"), Input("ba-q", "data"),
                  State("ba-line", "value"), State("ba-product", "value"), State("ba-part", "value"),
                  State("ba-labels-auto", "data"), prevent_initial_call=True)
    def _ba_labels(model_id, q, line, product, part, auto):
        """三格「這份資料的線別、產品別、料號別」的預設（Q5 (b)；A 必修 9＝B 必修 1）：同時聽換模型與載入資料（先選模型、再載入也
        生效）。預設＝模型的三格；這份資料的機台和模型不同時，線別＝這份資料的機台名稱。每一格是空的或還是上一次自動帶入的才換，
        使用者改過的不蓋；ba-labels-auto 記這次的預設。"""
        if not model_id:
            return no_update, no_update, no_update, no_update
        try:
            report = _report(FOLDER, model_id)
        except (ValueError, OSError):
            return no_update, no_update, no_update, no_update
        defaults = {k: str(report["labels"][k]) for k in ("line", "product", "part")}
        if q and str(q.get("machine")) != str(report["recipe"]["data"]["machine"]):
            defaults["line"] = str(q.get("machine"))
        auto = auto or {}
        values = []
        for key, value in (("line", line), ("product", product), ("part", part)):
            values.append(defaults[key] if not str(value or "").strip() or value == auto.get(key) else no_update)
        return (*values, defaults)

    @app.callback(Output("ba-dataset", "options"), Output("ba-dataset", "value"), Input("screen", "data"),
                  State("ba-dataset", "value"), prevent_initial_call=True)
    def _ba_sources(screen, value):
        """進這一頁時重讀資料來源（期間可能新存了一份）；值還可以選就不動（照精靈的 choose_source）。值不變時回 no_update（送回
        同一個值也算改了，會清掉已載入的資料）。選好的資料版本後來找不到時留成一個不能選的選項（同精靈）。"""
        if screen != "batchaudit":
            return no_update, no_update
        options = bw.source_options()
        chosen = bw.choose_source(options, value)
        if str(chosen or "").startswith(bw._WS) and chosen not in {o["value"] for o in options}:
            options = options + [{"label": bw.GONE_LABEL, "value": chosen, "disabled": True}]
        return options, (no_update if chosen == value else chosen)

    @app.callback(Output("ba-machine", "options"), Output("ba-machine", "value"), Output("ba-item", "options"),
                  Output("ba-item", "value"), Output("ba-source-note", "children"),
                  Input("ba-dataset", "value"), Input("ba-model", "value"))
    def _ba_choices(dataset, model_id):
        """機台、化驗項目的選項（bw.source_choices）；有和模型同名的化驗項目就預設它。② 的時區說明用這一頁自己的（source_notes；
        修正回合 1 B4：寫這份資料記錄的時區與 ④ 照模型的時區），所以也聽換模型（施工圖原本是 State）；**只換了模型時只重寫說明**，
        機台與化驗項目不動——動了會經 _ba_unload 清掉已載入的資料。"""
        only_model = wb.triggered_props() == {"ba-model.value"}
        report = None
        if model_id:
            try:
                report = _report(FOLDER, model_id)
            except (ValueError, OSError):
                report = None
        try:
            c = bw.source_choices(dataset)
        except Exception as e:  # 呈現層：讀不到時寫原因、不炸 server（同精靈 _bw_source_choices）
            if only_model:
                return no_update, no_update, no_update, no_update, f"無法讀取這份資料：{e}"
            return [], None, [], None, f"無法讀取這份資料：{e}"
        model_zone = report["recipe"]["batch_rule"]["timezone"] if report else None
        note = [html.Div(t) for t in source_notes(dataset, c["note"], model_zone)]
        if only_model:
            return no_update, no_update, no_update, no_update, note
        item = c["item"]
        want = report["labels"]["item"] if report else None
        if want and any(o["value"] == want and not o.get("disabled") for o in c["items"]):
            item = want
        return c["machines"], c["machine"], c["items"], item, note

    @app.callback(Output("ba-q", "data"), Output("ba-load-msg", "children"), Input("ba-load", "n_clicks"),
                  State("ba-dataset", "value"), State("ba-machine", "value"), State("ba-item", "value"),
                  prevent_initial_call=True)
    def _ba_load(_n, dataset, machine, item):
        """「載入這份資料」（bw.load_source：確認讀得到，回 JSON 安全的 q；不存資料本身）。不寫橫幅、不畫對應表（它們聽 ba-q）。"""
        try:
            q = bw.load_source(dataset, machine, item)
        except Exception as e:  # 同精靈 _bw_load：讀不到的原因寫出來
            return None, _red(LOAD_FAIL_TEXT.format(e=str(e).rstrip("。")))
        return q, LOADED_TEXT.format(title=q["title"], machine=q["machine"], item=q["item"], rows=int(q["rows"]),
                                     first=q["first"], last=q["last"], n=int(q["n_valid"]), tz=zone_display(q["timezone"]))

    @app.callback(Output("ba-q", "data", allow_duplicate=True), Output("ba-load-msg", "children", allow_duplicate=True),
                  Input("ba-dataset", "value"), Input("ba-machine", "value"), Input("ba-item", "value"),
                  prevent_initial_call=True)
    def _ba_unload(*_):
        """改了資料來源、機台或化驗項目，已載入的那一份就清掉（同精靈第①關的清除鏈；實作者補，施工圖沒寫）：不然畫面寫著這一份、
        按「驗證」算的是上一份。"""
        return None, LOAD_PROMPT

    @app.callback(Output("ba-map-table", "children"), Output("ba-map-units", "data"), Input("ba-q", "data"),
                  Input("ba-model", "value"))
    def _ba_map_table(q, model_id):
        """③ 的對應表：換資料或換模型都重畫（A 建議修）；同名自動帶入。缺一邊 → 空。"""
        if not q or not model_id:
            return "", None
        try:
            recipe = rc.recipe_from_dict(_report(FOLDER, model_id)["recipe"])
            source = bw.lab_source_for(q)
        except (ValueError, OSError) as e:
            return _red(str(e)), None
        units = {"model": dict(recipe.features.get("units") or {}), "data": dict(source.units)}
        return mapping_view(recipe, source, audit.default_mapping(recipe, source.x_columns)), units

    @app.callback(Output({"type": "ba-map-du", "param": MATCH}, "children"),
                  Output({"type": "ba-map-st", "param": MATCH}, "children"),
                  Input({"type": "ba-map", "param": MATCH}, "value"), State({"type": "ba-map", "param": MATCH}, "id"),
                  State("ba-map-units", "data"), prevent_initial_call=True)
    def _ba_map_row(col, cid, units):
        """換了一列的下拉，那一列的「這份資料的單位」與「核對」跟著換（實作者補：施工圖的對應表只在換資料或模型時重畫，手選之後
        這兩格會停在「沒有對到」）。只改那一列、不重切（④ 的草稿不聽對應）。"""
        return map_cells((cid or {}).get("param"), col, units)

    @app.callback(Output("ba-banner", "children"), Input("ba-line", "value"), Input("ba-q", "data"), Input("ba-model", "value"))
    def _ba_banner(line, q, model_id):
        """唯一寫橫幅的 callback：這份資料的機台和模型不同時，頁首橘色橫幅（banner：BANNER_TEXT，設計 §2.9 第 3 點原文；data_line＝
        線別那一格，空的時候用機台名稱；線別和模型的一樣時改寫兩個機台，修正回合 1 B1）；同一台機台或缺一邊 → 空。"""
        if not q or not model_id:
            return ""
        try:
            report = _report(FOLDER, model_id)
        except (ValueError, OSError):
            return ""
        model_machine = str(report["recipe"]["data"]["machine"])
        if str(q.get("machine")) == model_machine:
            return ""
        data_line = str(line or "").strip() or str(q.get("machine"))
        return banner(report["labels"]["line"], data_line, model_machine, q.get("machine"))

    @app.callback(Output("ba-box-start", "value"), Output("ba-box-end", "value"), Input("ba-overview", "selectedData"),
                  prevent_initial_call=True)
    def _ba_box(selected):
        """圖上左右框選 → 起訖填進兩格（圖的時間軸是模型時區的當地時間；四捨五入到分鐘、可手改；照精靈 _bw_box）。"""
        rng = (selected or {}).get("range") or {}
        xs = next((v for k, v in rng.items() if str(k).startswith("x") and v), None)
        if not xs or len(xs) != 2:
            return no_update, no_update
        a, b = sorted(pd.Timestamp(v) for v in xs)
        return a.floor("min").strftime("%Y-%m-%d %H:%M"), b.floor("min").strftime("%Y-%m-%d %H:%M")

    @app.callback(Output("ba-intervals", "data"), Output("ba-interval-msg", "children"),
                  Input("ba-add-period", "n_clicks"), Input("ba-add-exclude", "n_clicks"),
                  Input({"type": "ba-iv-del", "kind": ALL, "index": ALL}, "n_clicks"),
                  State("ba-box-start", "value"), State("ba-box-end", "value"), State("ba-intervals", "data"),
                  State("ba-model", "value"), prevent_initial_call=True)
    def _ba_intervals(_p, _x, _dels, start, end, current, model_id):
        """加入要驗證的時段／排除區間（起訖照**模型規則的時區**解讀、存 UTC；圖也照它畫，§1.4 第 16 點）、刪除。照精靈 _bw_intervals。"""
        t = ctx.triggered_id
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update, no_update
        current = {"modeling": list((current or {}).get("modeling") or []),
                   "excluded": list((current or {}).get("excluded") or [])}
        if isinstance(t, dict):
            kind, index = t.get("kind"), t.get("index")
            if kind in current and isinstance(index, int) and 0 <= index < len(current[kind]):
                current[kind] = [p for i, p in enumerate(current[kind]) if i != index]
                return current, "已刪除一段區間。"
            return no_update, no_update
        if not model_id:
            return no_update, _red(PICK_MODEL_FIRST)
        try:
            zone = _report(FOLDER, model_id)["recipe"]["batch_rule"]["timezone"]
            a, b = bo.to_utc_iso(start, zone), bo.to_utc_iso(end, zone)
            if pd.Timestamp(a) >= pd.Timestamp(b):
                raise ValueError("起要早於迄（迄不含）。")
        except (ValueError, OSError) as e:
            return no_update, _red(str(e))
        kind = "modeling" if t == "ba-add-period" else "excluded"
        current[kind] = current[kind] + [[a, b]]
        return current, ("已加入要驗證的時段。" if kind == "modeling" else "已加入排除區間。")

    @app.callback(Output("ba-overview", "figure"), Output("ba-interval-list", "children"),
                  Output("ba-draft-summary", "children"), Output("ba-period-help", "children"),
                  Input("ba-q", "data"), Input("ba-intervals", "data"), Input("ba-model", "value"))
    def _ba_draft(q, intervals, model_id):
        """④ 的總覽（Q7 (a)；B 建議修 4、A「成本」）：草稿用不選參數的配方切（和對應無關，**不聽 ba-map**：改 60 個下拉不整份重切；
        跨線時還沒選對應也畫得出來），只寫判定在完整度之前的幾種原因與「其餘」（draft_lines）；圖用審查頁的說法（audit=True）、同一台
        機台時加模型的建模與驗證期間的底色（近似）。時間照模型的時區。"""
        if not model_id:
            return go.Figure(), "", PICK_MODEL_TEXT, ""
        try:
            recipe = rc.recipe_from_dict(_report(FOLDER, model_id)["recipe"])
        except (ValueError, OSError) as e:
            return go.Figure(), "", _red(str(e)), ""
        zone = recipe.batch_rule.timezone
        help_text = PERIOD_HELP.format(tz=zone_display(zone))
        if not q:
            return go.Figure(), _interval_list(intervals, None, zone), LOAD_PROMPT, help_text
        try:
            raw = bw.lab_source_for(q)
            modeling, excluded = bw._boxes(intervals)
            res = rc.apply_recipe(raw, rc.build_recipe(raw, recipe.batch_rule, (), modeling=modeling, excluded=excluded),
                                  keep=lb.KEEPABLE)
        except (ValueError, KeyError, OSError) as e:   # 取樣間隔或取值方式不同、讀不到資料、區間不合理：白話說明
            return (go.Figure(), _interval_list(intervals, None, zone), wb.notice(DRAFT_FAIL_TITLE, str(e), "warning"),
                    help_text)
        params = [p for p in recipe.features["params"] if p in raw.x_columns][:4] or list(raw.x_columns[:4])
        shades = dict(intervals or bw.EMPTY_INTERVALS)
        if str(raw.machine) == str(recipe.data["machine"]):
            shades.update(audit.model_periods(recipe))
        figure = bo.overview_figure(raw, res, params, shades, audit=True)
        summary = html.Div([html.P(line) for line in draft_lines(res, has_mode=bool(raw.has_mode_column))])
        return figure, _interval_list(intervals, res, zone), summary, help_text

    @app.callback(Output("ba-token", "data"), Output("ba-out", "children"), Input("ba-run", "n_clicks"),
                  State("ba-model", "value"), State("ba-q", "data"), State({"type": "ba-map", "param": ALL}, "value"),
                  State({"type": "ba-map", "param": ALL}, "id"), State("ba-intervals", "data"),
                  State("ba-line", "value"), State("ba-product", "value"), State("ba-part", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("audit"))
    def _ba_run(_n, model_id, q, values, ids, intervals, line, product, part):
        """「驗證這段資料」（run_audit）。擋下時 token 清成 None（免得存到舊的結果）、寫原因。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update, no_update
        try:
            tok, res = run_audit(FOLDER, model_id, q, _screen_mapping(values, ids), intervals,
                                 {"line": line, "product": product, "part": part})
        except AuditEmpty as e:
            return None, wb.notice("這段資料不能驗證", str(e), "warning")
        except (ValueError, bw.CacheMiss) as e:
            return None, _red(str(e))
        except OSError as e:   # 讀檔重試後仍讀不到（實作者補：不讓整頁出錯，附檔名）
            return None, _red(READ_FAIL_TEXT.format(name=_os_name(e)))
        return tok, audit_view(res, model_current=res["_model"]["validation_current"])

    @app.callback(Output("ba-graph", "figure"), Output("ba-inspect", "options"), Output("ba-inspect", "value"),
                  Input("ba-token", "data"))
    def _ba_graph(tok):
        """化驗值走勢（第⑨關同一張圖，audit=True）與「選一批看細節」。找不到（含被擠掉）→ 空圖。"""
        if tok is None:
            return go.Figure(), [], None
        try:
            res = _RESULTS[tok]
        except bw.CacheMiss:
            return go.Figure(), [], None
        options, value = audit_choices(res)
        return bw.lab_validation_figure(res, audit=True), options, value

    @app.callback(Output("ba-detail", "children"), Input("ba-graph", "clickData"), Input("ba-inspect", "value"),
                  State("ba-token", "data"), prevent_initial_call=True)
    def _ba_detail(click, selected, tok):
        """點走勢圖的一點、或下拉選一批 → 那一批的細節（偏離排行用這個模型；讀不出 → DETAIL_FAIL，A 建議修）。"""
        if tok is None:
            return ""
        if ctx.triggered_id == "ba-graph" and click:
            pt = (click.get("points") or [{}])[0]
            k = (pt.get("customdata") or [pt.get("pointIndex", pt.get("pointNumber"))])[0]
        elif selected is not None:
            k = selected
        else:
            return ""
        try:
            i = int(k)
        except (TypeError, ValueError):
            return ""
        try:
            res = _RESULTS[tok]
            if not 0 <= i < len(res["sample_ids"]):
                return ""
            model = _model(FOLDER, res["_model_id"])[1]["model"]
            return bw._card([html.Div(f"{res['sample_local'][i]} 那一批的細節", style={"fontWeight": 500, "marginBottom": "6px"}),
                             audit_detail(res, i, model)])
        except (ValueError, bw.CacheMiss) as e:
            return _red(DETAIL_FAIL.format(e=str(e).rstrip("。")))
        except OSError as e:
            return _red(DETAIL_FAIL.format(e=READ_FAIL_TEXT.format(name=_os_name(e)).rstrip("。")))

    @app.callback(Output("ba-save-msg", "children"), Input("ba-save", "n_clicks"),
                  State("ba-token", "data"), State("ba-save-by", "value"), State("ba-title", "value"),
                  State("ba-model", "value"), State("ba-q", "data"), State({"type": "ba-map", "param": ALL}, "value"),
                  State({"type": "ba-map", "param": ALL}, "id"), State("ba-intervals", "data"),
                  State("ba-line", "value"), State("ba-product", "value"), State("ba-part", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("save_audit"))
    def _ba_save(_n, tok, by, title, model_id, q, values, ids, intervals, line, product, part):
        """「保存這次驗證」：和按「驗證」時的設定比（模型、資料、時段、對應、三格；不同 → AUDIT_STALE_TEXT），存一份審查報告。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update
        if tok is None:
            return SAVE_FIRST_TEXT
        current = settings_key(model_id, q, _screen_mapping(values, ids), intervals,
                               {"line": line, "product": product, "part": part})
        try:
            shown = (title or "").strip() or default_title(_RESULTS[tok])
            save_audit(FOLDER, tok, by=by, title=title, current=current)
        except (ValueError, bw.CacheMiss) as e:
            return _red(f"保存未完成：{str(e).rstrip('。')}。")
        return SAVED_TEXT.format(title=shown)

    @app.callback(Output("ba-token", "data", allow_duplicate=True), Output("ba-out", "children", allow_duplicate=True),
                  Output("ba-graph", "figure", allow_duplicate=True), Output("ba-detail", "children", allow_duplicate=True),
                  Output("ba-save-msg", "children", allow_duplicate=True),
                  Input("ba-model", "value"), Input("ba-q", "data"), prevent_initial_call=True)
    def _ba_clear(*_):
        """換了模型或資料，⑤⑥ 上一份的結果一起清掉（修正回合 1 B2；照精靈的失效鏈 invalidate_stage）：不然畫面還留著上一份的結果、
        走勢圖、細節與「已保存這次驗證：…」，容易被當成新的這一份（保存本來就會被設定比對擋下）。「選一批看細節」由 _ba_graph 跟著
        token 清掉。施工圖 §9 第 15 點（兩個 callback 寫同一個輸出時，晚到的舊值會蓋掉新值）：這一支**只聽換模型與換資料**，按
        「驗證」「保存」觸發的 callback 一路下去都碰不到它；按「驗證」的計算中整頁鎖住，使用者換不了模型或資料。"""
        return None, "", go.Figure(), "", ""
