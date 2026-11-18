"""batch-AVM 9 步建模精靈（INC-5，呈現殼）。

9 步（2026-11 AF3 起第①～④關以化驗切批、AF4 改第⑤⑥關；設計 docs/handoff/designs/analyst_flow/design_v1.md 第四版
§0.2、§2.0～§2.5）：
①選資料與標籤（資料來源、機台、化驗項目、線別／產品別／料號別）→ ②整段資料總覽（框選建模區間與排除區間、切批設定，
一改就重算每段幾批）→ ③挑製程參數 → ④切批結果（每一筆化驗一列：用或不用、為什麼；疊圖）→ ⑤每批特徵（中文勾 8 種
統計量，筆數預設不勾；惰性計算+進度；小倍數圖同一參數同一刻度）→ ⑥合格基準（Gold）與依時間分割（分割點在 Gold 之前定；
化驗值走勢圖、框選排除、依化驗值篩選、資料檢查、確認依據與確認人）→ ⑦挑特徵（2026-11 AF5a，設計 §2.6 最小版：參數與化驗值
的關係表、依時間 5 塊的成績與兩個基準、交錯切與依月份分組對照、專家調整；背景計算＋輪詢。AF5b 完整版：「前後期同向」判法與最強
指標 vs T0、疑似重複、全部／PCA 代表參數／逐步迴歸／專家四組並列、穩定度與推薦、從任一組出發）＋建模（只用分割點以前的 Gold 批、
「採用哪一組建模」選的那一組指標）→ ⑧依時間驗證（2026-11 AF6，設計 §2.7、施工圖 W3b：第⑥關分割點以後的驗證用的批考一次第⑦關
建的模型，和「前一批化驗值」「全期平均」兩個基準比；每一次驗證記在伺服器上）→ ⑨查看結果並保存模型（AF6，設計 §2.8：三張摘要卡、
化驗值走勢、點一批看細節；線別、產品別、料號別與版本，存檔與取號在 batch_avm.store）。

架構：本檔為**呈現殼**——計算全在已單元測試的 batch_avm/*（selection/quality/mapping/lab_batches/recipe）與
preprocess/batch_features；callback 為薄殼、核心為本檔可直呼的純函數（tests/test_batch_wizard.py、
tests/test_batch_wizard_lab.py）。以化驗切批一律經 ``recipe.apply_recipe``（W3a §4.9 不變式 3）。
「轉換計算」採 **thread + dcc.Interval 輪詢**（使用者定案的輕量進度方案）；模型/評分等不可 JSON
物件放模組級快取、dcc.Store 只放 token。快取有上限、最近最少用的先擠掉（設計 §2.11）。與現行 5 步精靈並存（Rule 3）。
建模留在第⑦關（W3b §1.3 第 1 點）；第⑧關依時間驗證、第⑨關保存模型（AF6）。呈現一律稱「可信度（CP-band）」，不得稱 RI。
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import secrets
import threading
from collections import OrderedDict
from collections.abc import MutableMapping
from datetime import datetime, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import ALL, Input, Output, State, ctx, dash_table, dcc, html, no_update
try:
    from frontend import batch_overview as bo
    from frontend import workbench as wb
except ImportError:
    import batch_overview as bo  # type: ignore[no-redef]  # 與 demo_app 同一種寫法（script 直跑）；只為不新增型別關卡錯誤
    import workbench as wb

from health_index.adapters import registry
from health_index.batch_avm import feature_select as fs
from health_index.batch_avm import lab_batches as lb
from health_index.batch_avm import store
from health_index.batch_avm.applicability import _param_of
from health_index.batch_avm.attribution import domain_exit_attribution, y_event_attribution
from health_index.batch_avm.lab_source import lab_source
from health_index.batch_avm.mapping import _spe_note, _t2_note, fit_batch_model, score_batches
from health_index.batch_avm.quality import _y_stuck_flags, batch_quality_view, golden_eligibility
from health_index.batch_avm.recipe import (BatchRecipe, apply_recipe, build_recipe, normalize_intervals, recipe_from_dict,
                                           recipe_to_dict, with_features, with_outputs, with_record)
from health_index.batch_avm.residual import fit_residual_monitor, score_residuals
from health_index.batch_avm.selection import cut_batches, machines_in_interval
from health_index.config import DEFAULT
from health_index.deploy import demo as demo_mod
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.data_workspace import _zone, local_span, zone_display
from health_index.deploy.filelock import LockBusy
from health_index.preprocess.batch_features import batch_indicator_matrix, batch_temporal_overlay, _trim_span
from health_index.preprocess.features import detect_steady_segments
from health_index.y_history import YHistoryMonitor

_ACCENT = "#4338ca"
_OK, _BAD = "#16a34a", "#dc2626"
_STATS_ALL = ("mean", "std", "min", "max", "range", "median", "count", "cv")
_META = ("batch", "start", "end", "len")
# 第⑤關統計量的畫面（AF4，設計 §2.4、§0.2）：內部代碼（_STATS_ALL、配方存的 stats）不改，只改畫面的字與排列。畫面順序照使用者
# 列的 7 種，最後是筆數（使用者列的 8 種含筆數；預設不勾，說明見 count_note）。
STAT_ZH = {"mean": "平均", "max": "最大", "min": "最小", "median": "中位數", "std": "標準差", "range": "全距", "cv": "變異係數",
           "count": "筆數"}
STAT_ORDER = ("mean", "max", "min", "median", "std", "range", "cv", "count")
LEVEL_STATS = ("mean", "median", "min", "max")  # 和原始讀值同單位、同水準：同一刻度＝這個參數原始讀值的範圍
SPREAD_STATS = ("std", "range")                 # 和原始讀值同單位的變動幅度：同一刻度＝從 0 到原始讀值的全距
# 「控制限為零」的容許浮點誤差（試用回報 R-20 (a)；只是畫面判斷，不改偵測器數學）。T²／SPE 是標準化後（每個特徵變異數 1）的
# 平方距離：殘差空間 0 維時 SPE 的控制限在數學上是 0，實際算出約 1e-29～1e-31（report.md:657、:660；本機 5 個無關特徵
# 實測 1e-31 量級），是 float64 誤差的平方乘上特徵數；真正有殘差空間時，即使兩個特徵相關 0.999999，殘差方向的變異也約 1e-6。
# 取 1e-9：比浮點雜訊大十幾個數量級、比最小的有意義控制限小約 1000 倍。
ZERO_LIMIT_TOL = 1e-9
# 化驗值明顯離群：離中位數超過 Y_BOUND_K 倍的穩健標準差（1.4826 × MAD）；和資料檢查 batch_avm.quality.batch_quality_view 的
# y_bound_k 預設同值。卡值：連續 Y_STUCK_RUN 批以上完全相同；和 batch_quality_view 的 y_stuck_run 預設同值
Y_BOUND_K = 5.0
Y_STUCK_RUN = 3
GOLD_SUGGEST_MIN = 50  # 建議合格基準至少幾批（設計 §2.5、§6.2：每天一批約 2 個月的運轉；暫定）
# 自動平穩檢查：判得出平穩與否的批裡，超過這個比例被判「曲線不平穩」時，當成判斷方法不適用這種批（修正回合 F12，修正者擇定、
# 待主代理確認）。理由：第②關框的是穩定生產的期間，裡面大多數批應該判得出平穩；一半以上都被判不平穩，多半是方法不適合這種批
# （示範資料每批只有 20 筆製程資料，tep_tp 205 批裡 175 批被判不平穩），不是這些批真的都不正常——照它一鍵排除會排掉大部分批，
# 確認時建模用的批就不夠。
UNSTABLE_MAX_FRAC = 0.5

# 快取被擠掉的 token 和「還沒做」分不出來，訊息要兩種情況都說得通（設計 §2.11；主代理 2026-11-01 擇定 e）
CUT_MISSING = "找不到這份切批結果：可能還沒切批，或同時開了太多份分析、較早的已被釋放。請回第④關重新切批。"
JOB_MISSING = ("找不到這份每批特徵的轉換計算：可能還沒按「轉換計算」，或同時開了太多份分析、較早的已被釋放。"
               "請回第⑤關重新按「轉換計算」。")
MODEL_MISSING = "找不到這個模型：可能還沒建模，或同時開了太多份分析、較早的已被釋放。請回第⑦關重新建立模型。"
SCORE_MISSING = "找不到這次驗證：可能還沒驗證，或同時開了太多份分析、較早的已被釋放。請回第⑧關重新按「驗證」。"
SELECT_MISSING = ("找不到這次的關係表與成績：可能還沒算，或同時開了太多份分析、較早的已被釋放。請在第⑦關重新按"
                  "「計算關係表與成績」。")
# 第⑧關的驗證紀錄（看過驗證成績後改設定的次數，W3b Q6 (c)）存在伺服器上的這個資料夾：register(app, val_log_dir=…) 設定，
# demo_app 傳 MODELS_DIR/batch_validation_logs（batch_analyses 的旁邊）。callback 與 validate_lab_model 每次呼叫時才讀這個模組
# 變數（不在 register 時抓進 closure），測試才能換掉（W3b §3.6、§5.0）
VAL_LOG_DIR: str | None = None


class CacheMiss(KeyError):
    """快取裡找不到（可能還沒做，或被擠掉了）。是 KeyError（``in``／``.get`` 的慣例不變），``str()`` 是白話、不加引號。"""

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


class _Lru(MutableMapping):
    """有上限的快取：最近最少用的先擠掉（設計 §2.11）；取用（``[]``、``get``、``pop``）也算用過，``in`` 不算。找不到時丟
    ``CacheMiss``（白話）。``on_evict``：被擠掉時呼叫（模型擠掉時，連模型的設定一起拿掉）。精靈的 callback 可能同時在幾個
    執行緒跑，所以加鎖。用組合（內部一份 OrderedDict），不繼承 OrderedDict：CPython 的 OrderedDict.popitem 對子類別會回頭
    呼叫被改寫的 ``__getitem__``，順序就亂了。"""

    def __init__(self, maxsize: int, missing: str, on_evict: Callable[[Any], Any] | None = None):
        self._data: OrderedDict = OrderedDict()
        self.maxsize, self.missing, self.on_evict = int(maxsize), missing, on_evict
        self._lock = threading.RLock()

    def __getitem__(self, key):
        with self._lock:
            if key not in self._data:
                raise CacheMiss(self.missing)
            self._data.move_to_end(key)
            return self._data[key]

    def __setitem__(self, key, value):
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                old, _value = self._data.popitem(last=False)
                if self.on_evict is not None:
                    self.on_evict(old)

    def __delitem__(self, key):
        with self._lock:
            del self._data[key]

    def __contains__(self, key) -> bool:
        return key in self._data

    def __iter__(self):
        with self._lock:
            return iter(list(self._data))

    def __len__(self) -> int:
        return len(self._data)


# 模組級快取（呈現層；不可 JSON 物件不入 dcc.Store，只存 token）。上限（設計 §2.11，審查 A 複驗）：含整段資料的切批結果與
# 評分少留（比照 workspace_datasets._CACHE_MAX＝4），轉換計算與模型多留（20）；示範資料集最多 3 份、也給 4。
# 編號的起點每次啟動隨機取（2026-11-01）：編號存在瀏覽器裡，程式重開後開著的舊分頁還拿著舊編號；固定從 1 數會和
# 重開後新發的編號重複，舊分頁就讀到別份分析。上限 2**52：瀏覽器把數字當成 JavaScript 的 Number（2**53 以內才準）。
_token = itertools.count(secrets.randbelow(2**52) + 1)
_DS: MutableMapping = _Lru(4, "示範資料已釋放，請重新載入。")  # dataset name → (ds, gt)；自家資料不放這裡
_CUT: MutableMapping = _Lru(4, CUT_MISSING)      # token → cut_batches 或 apply_recipe 結果
_JOBS: MutableMapping = _Lru(20, JOB_MISSING)    # token → {progress, done, error, cells, xs_cols, xs}
_MODEL_META: MutableMapping = _Lru(20, MODEL_MISSING)  # Frozen transformation and explicit baseline review.
_MODELS: MutableMapping = _Lru(20, MODEL_MISSING, on_evict=lambda key: _MODEL_META.pop(key, None))  # token → (模型, 特徵, X*, y)
_SCORES: MutableMapping = _Lru(4, SCORE_MISSING)  # token → score_batches 結果 + meta
# 第⑦關（AF5a）：token → 關係表與成績的背景計算（progress、done、error、關係表、成績；只放建模用的批的小東西，多留 20 份）
_SELECT: MutableMapping = _Lru(20, SELECT_MISSING)


# ---------- 可測純函數（callback 薄殼呼叫） ----------

def load_dataset(name: str):
    """registry 建構 +（呈現層）快取；同名同參重複載入不重算。自家資料（ws-…）不另外持有：由 workspace_datasets 自己的
    快取管（設計 §2.11：精靈多抓一份會讓那邊的淘汰失效）。先查再拿之間可能被擠掉，所以只拿一次（修正回合 F14）。"""
    if wsd.is_own(name):
        return registry.build(name)
    built = _DS.get(name)
    if built is None:
        built = registry.build(name)
        _DS[name] = built
    return built


def do_cut(name: str, machine: str, start, end, batch_minutes: int) -> int:
    """切批並快取，回 token。"""
    ds, _ = load_dataset(name)
    res = cut_batches(ds.frame, ds.x_columns, machine=machine,
                      start=start or None, end=end or None, batch_minutes=int(batch_minutes))
    res["x_columns"] = list(ds.x_columns)
    res["dataset"] = name
    res["batch_minutes"] = int(batch_minutes)
    res["source_window"] = [start or None, end or None]
    res["timestamps"] = pd.to_datetime(ds.frame["timestamp"]).iloc[res["frame_positions"]].reset_index(drop=True)
    tok = next(_token)
    _CUT[tok] = res
    return tok


# ---------- 第①～④關：以化驗切批（2026-11 AF3；設計 §2.1～§2.3；W3a §1.2 AF3 列） ----------
# 簡易設定（batch_onboarding）照舊用上面的 do_cut（固定時長）；精靈第①～④關只以化驗切批（設計 §1.1）。

DEMO_SOURCES = (("tep_tp", "示範資料：TEP 保時序（單機台）"), ("tep_fleet", "示範資料：TEP 多機台"))
_WS = "ws:"  # 「資料來源」下拉裡資料管理的資料版本：ws:<資料版本代號>（機台在下一格選）
EMPTY_INTERVALS: dict = {"modeling": [], "excluded": []}
LABEL_MAX = 40
LABEL_NOTE = "這三個欄位只當標籤和模型名稱，系統不會用它們篩資料。"
DEMO_NOTE = "示範資料每 20 分鐘一筆化驗，已依此帶入；自家資料預設 24 小時。"
DEMO_ZONE_NOTE = "示範資料不分時區：時間當成 UTC 算，和台灣時間無關。"
NO_LAB_LABEL = "沒有化驗值，請到資料管理重新匯入並宣告化驗欄"
EMPTY_LAB_LABEL = "化驗值欄沒有任何有效的化驗值，請到資料管理確認化驗值欄"
# 原檔時間寫了時差時，匯入可以不選時區；例行時刻要照當地時鐘判斷（W3a §3.2），這一版不在精靈補選（修正回合 F4）
NO_ZONE_LABEL = "沒有記錄時區，判斷不出每天幾點取樣；請到資料管理用原檔重新保存，並選「原始時間的時區」"
NO_DEMO_LABEL = "這台電腦沒有示範資料"
# 精靈裡選好的資料版本後來找不到時（AF3 留給 AF4）：留成一個不能選的選項，瀏覽器的下拉才不會自己把值清掉、第①關寫得出原因。
# 資料管理畫面沒有刪除鈕，找不到通常是資料夾（HEALTH_INDEX_DATA_DIR）換了或從備份還原過
GONE_LABEL = "找不到這份資料版本（資料管理的資料夾可能換了，或從備份還原過）：請改選其他資料來源"
# 九關更新 §3.4（檢視 B8、D1）：第①關沒有可選的資料版本時、載入成功那句的最後
NO_VERSION_NOTE = "還沒有可以用的資料版本：請先到左側「資料管理」匯入資料、選化驗值欄位並保存。"
# 修正回合 1（V3-S3）：沒有可用的資料版本、目前選的是示範資料（這台電腦有示範資料時的預設）時，接在示範資料那兩句後面
DEMO_PICKED = "目前選的是示範資料。"
LOAD_NEXT = "請按「下一步」到第②關看整段資料、框選要用的期間。"
# 九關更新 §3.4（檢視 F9、C8、C11、A10、C10）：頁首九關總覽（收合）、第⑦⑨關開頭對到分析師做法的一行、保存成功時第⑨關的訊息。
# 分析師的 9 步原文在 docs/handoff/designs/analyst_flow/requirements_v1.md §1；對照照設計 §3.4（③ 沒有對應的一步）
QUICK_LABEL = "簡易批次訓練（只有示範資料）"
OVERVIEW_SUMMARY = "第一次用？先看九關各做什麼"
OVERVIEW_TITLE = "九關各做什麼（對照資料分析師的 9 步做法）"
OVERVIEW_HEAD = ("關", "你做什麼", "對到資料分析師做法第幾步")
OVERVIEW_ROWS = (
    ("選資料版本、機台與化驗項目，填線別、產品別、料號別，按「載入這份資料」。",
     "第 2 步：輸入產品別、料號別等資訊"),
    ("看整段資料的圖：框出要拿來訓練的穩定期間、框掉停機與例外；設定每筆化驗配它之前多長的製程資料。",
     "第 1、2、3 步：綁批、看整段資料、先框掉不要的期間"),
    ("勾選要用的製程參數。", "沒有對應的一步：先挑要用的參數"),
    ("每一筆例行化驗值配它之前一段製程資料當一批；每一筆都列出用或不用、為什麼。",
     "第 1 步：一筆化驗值和一段製程資料綁成一批"),
    ("選統計量（統計特徵：平均 mean、標準差 std…），把每一批的一段製程資料變成每批一個數字＝指標（X Indicator）。",
     "第 4 步：選統計特徵"),
    ("看化驗值走勢，排除不正常的批（建模用的批也可以排除不合格的；驗證用的批不依化驗值排除），填確認依據與確認人。",
     "第 3 步：選哪些批當合格基準"),   # F1（R-27 第 1 點）
    ("系統用 PCA 或逐步迴歸自動挑指標，你也可以在「專家調整」勾選加入；依時間考成績，選一組建立模型。",
     "第 5、6 步：挑指標、訓練模型"),
    ("用最後 2 成驗證用的批考一次第⑦關建的模型。",
     "第 7～9 步：用沒看過的資料測模型；別段時間、別條線的資料用歷史分析的「用已存模型驗證其他資料」"),
    ("看每一批的結果與三張卡，填模型名稱與保存人，按「保存模型」；保存時標示線別、產品別、料號別與版本。",
     "第 9 步：看製程指標與化驗值有沒有偏移"),
)
STEP7_ANALYST_NOTE = ("這一關就是資料分析師做法的第 5 步：系統用 PCA 或逐步迴歸自動挑指標，你也可以在下面「專家調整」勾選加入自己的"
                      "意見；指標＝第⑤關算的每批特徵。")
STEP9_ANALYST_NOTE = "對照資料分析師做法第 9 步：製程指標（X）有沒有偏移看第三張卡；化驗值（Y）本身有沒有偏只在工程細節（未校準）。"
SAVED_NOTE = ("這次的結果已保存為模型 v{n}。再按一次不會多存；改了名稱或保存人再按，才會另存內容一樣的下一版。"
              "要建新模型請回第①關重新選資料。")
NO_ZONE_TEXT = ("這份資料版本沒有記錄時區（原檔時間有寫時差時可以不選），判斷不出每天幾點取樣；請到資料管理用原檔"
                "重新保存，並選「原始時間的時區」（會成為新的資料版本，舊的不變）。")
DELAY_HELP = ("可能差 4～8 小時（待確認），可在這裡調整。設了延遲，每一批的時窗整段往前移這麼久"
              "（那份樣品大約是在取樣前這麼久通過製程的）。")
BOX_NOTE = ("框選框的是每一批的時窗（化驗前那一段製程資料），不是化驗點：一批的時窗要整段落在建模區間裡才用，碰到排除區間"
            "就不用；設了延遲時，框的迄之後延遲那麼久以內取樣的化驗也會用到。排除一段時間會影響時窗碰到它的每一批，例如每批 "
            "24 小時時，排除一整天會影響 2 批（那天取樣的，和隔天時窗涵蓋那天的）。沒有框建模區間時，整份資料都算建模區間。")
# AF5b 擇定（設計 §2.6 第 3 點；現場審查）：第⑦關把一段建模區間當成一種操作條件（扣各段平均、前後半各半自扣都以段為準）
BOX_SEGMENT_NOTE = ("每一段建模區間請框操作條件相同的期間，例如開機穩定後到下次停機前；中間調過設定值或換過產品，就分成兩段框。只用排除"
                    "區間挖掉停機時，前後仍算同一段。")
# 九關更新 §3.3（檢視 B4、D2、D4、D5、D6、F6）：第②關圖上下的字。修正回合 1（V3-S5 (a)）：圖的正上方只留參數下拉與 DRAG_SHORT，
# 拖曳與放大的長說明（DRAG_NOTE、ZOOM_NOTE）移到起訖兩格與兩顆鈕的下面，所以兩句裡的「下面兩格」改成「上面兩格」。
# 修正回合 1（V3-S1）：放大再框那句照畫面驗證者的實測定稿（按鈕是英文、加入或刪除後圖回整段、點兩下只取消框）
DRAG_SHORT = "在圖上左右拖曳，框出要拿來訓練的期間（怎麼放大再框，看圖下面的說明）。"
DRAG_NOTE = ("在圖上左右拖曳框出一段時間，起訖會填進上面兩格（當地時間，可手改）；再按「加入建模區間」或「加入排除區間」。"
             "可以加好幾段。")
ZOOM_NOTE = ("要框得準：滑鼠移到圖上，右上角會出現一排英文按鈕；按放大鏡（Zoom），在圖上左右拖曳要放大的那一段，再按虛線方框"
             "（Box Select）換回框選。要回到整段，按最右邊的房子（Reset axes）；框選時在圖上點兩下只會取消圖上的框、不會回到整段。"
             "按「加入建模區間」「加入排除區間」或「刪除」後，圖會回到整段、也換回框選，要再放大請重按放大鏡。放大後圖不會畫得更細"
             "（還是每格最高、最低兩點）；短的停機照記號或停機段清單上的時間，直接在上面兩格打起訖。")
TREND_LABEL = "上圖要看的製程參數（1～4 個；選超過 4 個只畫前 4 個）"
# 修正回合 1（V3-S6 第 4 點）：有運轉狀態欄時停機的列先改成空才畫（overview_figure），選進料流量也看不到它掉下去
TREND_HELP = ("要看停機，選主要進料流量這類一停就掉下去的參數。資料有運轉狀態欄時，停機的列不畫在線上，請看「運轉狀態」那一格的"
              "記號。")
# 圖例名稱不改（檢視 D5 查核）。設計寫「最下面那一條」，但資料有兩種以上產品時最下面是產品色帶，所以寫「運轉狀態」那一條
OVERVIEW_COLORS = ("灰底＝停機；綠底＝建模區間；紅底＝排除區間；「運轉狀態」那一條：綠＝運轉、橘＝轉換（開機後還沒穩，或換線過渡）、"
                   "灰＝停機，資料有運轉狀態欄才有灰底與這一條。灰色菱形＝加測，常是出貨、轉料或重量時多量的，可以當換料的線索"
                   "（不一定是）。")
SETTINGS_TITLE = "切批設定（先用預設值就能往下走；批的範圍、延遲在這裡改）"
# 接在後端「這份資料沒有運轉狀態欄…要靠框選排除。」那句提醒後面（第②④關；檢視 F6 (2)、A4 查核的改寫）
NO_MODE_FIX = ("怎麼補：轉檔時填停機參數再重新匯入（試點指南 2.4 節）；不補的話，停機與開機後那幾天請自己框成排除區間。")
SPLIT_PREVIEW = ("照目前的設定與框選：可用約 {n} 批；依取樣時間最後 {tenths} 成（約 {k} 批，{time} 以後取樣的）會留著驗證、不拿來"
                 "建模，所以這一段也要是正常生產。")
SPLIT_PREVIEW_NONE = "照目前的設定與框選：可用約 {n} 批；可用的批太少，留不出驗證批。"
STOP_LIST_HEAD = "看每一段停機的起訖（{k} 段；點「分鐘」欄名可以依長度排序）"
STOP_LIST_CUT = "共 {k} 段，這裡只列最短的 {m} 段。"
STOP_COLUMNS = (("start", "起（當地）"), ("end", "迄（當地，不含）"), ("span", "停多久"), ("minutes", "分鐘"))
USED_STOP_MARK = "▲ 批內有 {n} 列停機或轉換"
USED_STOP_LEGEND = ("▲＝可用的批，但時窗裡有幾列停機或轉換：合計不到 {tenths} 成所以照用，這幾列也算進這一批的平均、最大、最小、全距、"
                    "標準差；不想用，回第②關把那段時間框成排除區間。")
# 第①關載入時比資料版本記的取樣間隔和製程列實際相隔的中位數（檢視 B12）：記錯時每一批都被判成資料不完整，畫面卻叫人調第②③關
CADENCE_TITLE = "取樣間隔和資料對不上"
CADENCE_TEXT = ("這份資料版本記的取樣間隔是 {rec} 秒，但資料實際每 {act} 秒一列：{what}。請到資料管理用原檔重新保存，"
                "把「預期取樣間隔」改成 {act}。")
CADENCE_TOL = 0.01  # 相差不到 1%（至少 1 秒）算相同
BETWEEN_PREV_TEXT = "這一段從上一筆例行化驗（{prev}）算起，那一筆帶{name}記號；若那時選錯例行，這一段的起點也會差幾十分鐘。"
EARLIER_TEXT = "這筆例行之前 {close}內還有別筆化驗（重量可能在前面，選到的是後面那筆）。"
KIND_ZH = {"routine": "例行", "extra": "加測", "invalid": "無效值代碼", "unclassified": "判斷不出"}
CUT_COLUMNS = (("time", "取樣時間（當地）"), ("value", "化驗值"), ("kind", "分類"), ("used", "使用"),
               ("reason", "原因／說明"), ("marker", "記號"), ("window", "時窗（當地）"),
               ("counts", "有效筆數／應有筆數"), ("steady", "穩態比例"))
# 第④關表的欄寬（像素；修正回合 F9：1280 寬時原本每欄只有 74～87 像素，原因與記號折成 4～6 行）。放不下時表格左右捲動。
CUT_WIDTHS = {"time": 130, "value": 80, "kind": 64, "used": 48, "reason": 280, "marker": 280, "window": 150,
              "counts": 130, "steady": 64}
ZERO_CUT_TEXT = "{mark}切出 0 個可用的批：請回第②關調整設定或框選的建模區間，或在第③關換參數。"
NAMES_SHOWN = 3  # 第④關「不足：」後面最多列幾個參數名，其餘寫「…等 N 個」、全文在滑過的提示框（九關更新 §3.2，檢視 D10）
# 以化驗切批時，第④關疊圖與第⑤關小圖滑過寫那一批的當地取樣時間（九關更新 §3.2，檢視 B7、C12：只寫「P137」「第 137 批」對不到
# 日期，看到異常回不了第②關框掉那一天）；固定時長切批（簡易設定）沒有取樣時間，照舊寫第幾批
BATCH_HOVER = "{time} 取樣的那一批（第 {n} 批）"


def zone_note(timezone, *, demo: bool) -> str:
    """例行時刻用哪個時區算（W3a §1.2 (1)、§10 風險 8、10a）；沒記時區時說怎麼補（不寫「用 None 算」）。"""
    if demo:
        return DEMO_ZONE_NOTE
    if not timezone:
        return NO_ZONE_TEXT
    return (f"例行時刻用 {zone_display(timezone)} 算：這是匯入時填的「原始時間的時區」（原檔時間沒寫時差時用的時區），"
            "不一定是工廠的時鐘；第②④關的圖與表都用這個時區的當地時間。")


def _snapshot_infos() -> list:
    """資料管理的每一份資料版本一筆 snapshot_info（唯讀、不讀整份資料；照 workspace_datasets.options 的順序，新的在前）。"""
    seen: set = set()
    out = []
    for opt in wsd.options():
        parsed = wsd.parse_name(opt["value"])
        if parsed is None or parsed[0] in seen:
            continue
        seen.add(parsed[0])
        info = wsd.snapshot_info(opt["value"])
        if info is not None:
            out.append(info)
    return out


def _lab_items(info: dict) -> dict:
    return (info.get("summary") or {}).get("lab") or {}


def source_options() -> list:
    """第①關「資料來源」（設計 §2.1）：示範資料＋資料管理的資料版本（標題、資料時間、列數、化驗項目）。沒有化驗值、或沒記時區
    （判斷不出每天幾點取樣）的資料版本照列但不能選，並寫明怎麼補。"""
    if demo_mod.demo_data_ready():
        options: list[dict[str, Any]] = [{"label": label, "value": name} for name, label in DEMO_SOURCES]
    else:  # 照列（比照連續監控精靈）但不能選：能選的話一點就是給開發者看的「TEP 資料未就緒…請下載」（AF3 第三輪）
        options = [{"label": f"{label}｜{NO_DEMO_LABEL}", "value": name, "disabled": True} for name, label in DEMO_SOURCES]
    for info in _snapshot_infos():
        summary = info.get("summary") or {}
        lab = _lab_items(info)
        label = f"{info.get('title')}｜{local_span(summary, info.get('timezone'))}｜整份 {int(summary.get('rows') or 0):,} 列"
        value = _WS + str(info["snapshot_id"])
        if not lab:
            options.append({"label": f"{label}｜{NO_LAB_LABEL}", "value": value, "disabled": True})
        elif not any(d.get("samples") for d in lab.values()):
            options.append({"label": f"{label}｜{EMPTY_LAB_LABEL}", "value": value, "disabled": True})
        elif not info.get("timezone"):
            options.append({"label": f"{label}｜{NO_ZONE_LABEL}", "value": value, "disabled": True})
        else:
            options.append({"label": f"{label}｜化驗值 {'、'.join(lab)}", "value": value})
    return options


def initial_source():
    """第①關資料來源的初始值：有示範資料時預選示範資料；沒有時不預選（照 demo_app._initial_dataset：否則一打開就是
    「TEP 資料未就緒…請下載」；修正回合 F12）。進精靈時再改選第一份可選的資料版本（``_bw_sources``）。"""
    return DEMO_SOURCES[0][0] if demo_mod.demo_data_ready() else None


def choose_source(options: list, current):
    """進精靈時資料來源的值：目前的值還可以選就不動（沒有示範資料時，示範資料不算）；否則有示範資料選示範資料，沒有就選第一份
    可選的資料版本，都沒有就不選。使用者指定的資料版本（``ws:…``）一律不換，即使現在不能選或已被刪掉：默默換成別份，使用者會以為
    用的是自己選的那份（AF3 第三輪）；留著，第①關會寫為什麼不能用。"""
    selectable = [o["value"] for o in options if not o.get("disabled")]
    ready = demo_mod.demo_data_ready()
    demo_names = dict(DEMO_SOURCES)
    if str(current or "").startswith(_WS):
        return current
    if current in selectable and (ready or current not in demo_names):
        return current
    if ready:
        return DEMO_SOURCES[0][0]
    return next((v for v in selectable if v not in demo_names), None)


def _snapshot_of(dataset) -> dict | None:
    text = str(dataset or "")
    if not text.startswith(_WS):
        return None
    return wsd.snapshot_info(wsd.dataset_name(text[len(_WS):], 1))


def _spec_text(info: dict, item: str) -> str:
    for decl in ((info.get("mapping") or {}).get("lab") or {}).values():
        if decl.get("item") == item and (decl.get("spec_low") is not None or decl.get("spec_high") is not None):
            lo, hi = decl.get("spec_low"), decl.get("spec_high")
            return f"規格 {'' if lo is None else format(float(lo), 'g')}～{'' if hi is None else format(float(hi), 'g')}"
    return "沒有規格上下限"


def _any_usable_version() -> bool:
    """資料管理裡有沒有至少一份第①關可以選的資料版本（有化驗值、有記時區；source_options 不停用的 ws: 那幾個）。"""
    return any(not o.get("disabled") for o in source_options() if str(o["value"]).startswith(_WS))


def source_choices(dataset) -> dict:
    """第①關選了資料來源之後的「機台」「化驗項目」選項與說明（自家資料只讀資料版本的紀錄，不讀整份資料）。

    Returns:
        dict：machines、machine（預設第一台）、items、item（預設第一個有化驗值的）、note（說明句清單）。
    """
    if dataset in dict(DEMO_SOURCES):
        ds, _gt = load_dataset(dataset)
        machines = [{"label": f" {m['machine']}｜{m['n_rows']:,} 列｜化驗 {m['n_y']:,} 筆｜"
                              f"{m['first'][:16].replace('T', ' ')} ～ {m['last'][:16].replace('T', ' ')}",
                     "value": m["machine"]} for m in machines_in_interval(ds.frame)]
        # 修正回合 1（V3-S3）：全新的工作區進精靈時預設就選了示範資料，沒有可用的資料版本時也要看得到去哪裡補（有可用版本時不變）
        none = [] if _any_usable_version() else [DEMO_PICKED + NO_VERSION_NOTE]
        return dict(machines=machines, machine=machines[0]["value"] if machines else None,
                    items=[{"label": "Y（示範資料的化驗值）", "value": "Y"}], item="Y", note=[DEMO_NOTE, DEMO_ZONE_NOTE, *none])
    if not dataset:
        # 九關更新 §3.4（檢視 B8）：沒有任何一份可以選的資料版本時，說去哪裡補（下拉是空的或全灰，只寫「請先選」會卡住）
        return dict(machines=[], machine=None, items=[], item=None,
                    note=["請先選資料來源。" if _any_usable_version() else NO_VERSION_NOTE])
    info = _snapshot_of(dataset)
    if info is None:
        return dict(machines=[], machine=None, items=[], item=None,
                    note=["找不到這份資料版本：請重新整理，或到資料管理確認它還在。"])
    lab = _lab_items(info)
    machines = []
    for m in info.get("machines") or []:
        per = {item: ((d.get("by_machine") or {}).get(str(m)) or {}) for item, d in lab.items()}
        rows = max((int(v.get("rows", 0)) for v in per.values()), default=0)
        counts = "、".join(f"{item} {int(v.get('valid', 0)):,} 筆" for item, v in per.items())
        machines.append({"label": f" {m}｜{rows:,} 列｜化驗 {counts or '0 筆'}", "value": str(m)})
    items: list[dict[str, Any]] = [{"label": f"{item}（{d.get('unit') or '未填單位'}）｜整份 {int(d.get('samples') or 0):,} 筆"
                       + (f"（另有無效值代碼 {int(d['invalid']):,} 筆）" if d.get("invalid") else "")
                       + f"｜{_spec_text(info, item)}", "value": item, "disabled": not d.get("samples")}
             for item, d in lab.items()]
    first = next((o["value"] for o in items if not o["disabled"]), None)
    return dict(machines=machines, machine=machines[0]["value"] if machines else None, items=items, item=first,
                note=[zone_note(info.get("timezone"), demo=False)])


def labels_ok(line, product, part) -> bool:
    """線別、產品別、料號別都要填、各 1～40 字（設計 §2.1；之後當模型名稱）。"""
    return all(isinstance(x, str) and 1 <= len(x.strip()) <= LABEL_MAX for x in (line, product, part))


def load_source(dataset, machine, item) -> dict:
    """第①關「載入這份資料」：建 LabSource 確認讀得到、算建議的例行間隔，回 JSON 安全的 q1（存 dcc.Store；不存資料本身）。

    Raises:
        ValueError（含 LabUnavailable）、WorkspaceDataUnavailable：沒選、讀不到、沒有化驗值、沒有時區（白話）。
    """
    if not dataset:
        raise ValueError("請先選資料來源。")
    if not machine:
        raise ValueError("請先選機台。")
    demo = dataset in dict(DEMO_SOURCES)
    if demo:
        name = str(dataset)
    else:
        info = _snapshot_of(dataset)
        if info is None:
            raise ValueError("找不到這份資料版本：請重新整理，或到資料管理確認它還在。")
        machines = [str(m) for m in info.get("machines") or []]
        if str(machine) not in machines:
            raise ValueError(f"這份資料版本沒有機台「{machine}」。")
        if not item:
            raise ValueError("請先選化驗項目。")
        name = wsd.dataset_name(str(info["snapshot_id"]), machines.index(str(machine)) + 1)
    src = lab_source(name, None if demo else str(item), machine=str(machine) if demo else None)
    if not src.timezone:  # 下拉裡已不能選（source_options）；舊頁面或直接呼叫時照樣擋
        raise ValueError(NO_ZONE_TEXT)
    rule = lb.default_rule(src)
    suggested = lb.routine_overview(src.samples, cadence_minutes=DEFAULT.lab_cadence_minutes,
                                    timezone=str(src.timezone))["suggested_cadence_minutes"]
    unit_minutes = 60.0 if rule.cadence_minutes >= 60 else 1.0
    valid = src.samples["status"] == "valid"
    times = pd.DatetimeIndex(src.frame["timestamp"])
    return {"source": str(dataset), "name": src.name, "kind": src.kind, "machine": src.machine, "item": src.item,
            "item_unit": src.unit, "timezone": src.timezone, "title": src.title or dict(DEMO_SOURCES).get(name, name),
            "cadence": float(rule.cadence_minutes), "suggested": suggested is not None,
            "unit_minutes": unit_minutes, "unit": "小時" if unit_minutes == 60.0 else "分鐘",
            "rows": int(len(src.frame)), "n_valid": int(valid.sum()), "n_invalid": int((~valid).sum()),
            "first": bo.local_text(times.min(), str(src.timezone)) if len(times) else "—",
            "last": bo.local_text(times.max(), str(src.timezone)) if len(times) else "—",
            # 九關更新 §3.3（檢視 B12）：資料版本記的取樣間隔與製程列實際相隔的中位數（秒；只在畫面比對，不進配方）
            "sample_seconds": float(src.sample_seconds),
            "actual_seconds": bo.row_seconds(src.frame, src.sample_seconds) if len(times) >= 2 else None}


def cadence_warning(q1) -> str | None:
    """第①關載入訊息與第②關頂端的橘框（九關更新 §3.3，檢視 B12）：資料版本記的取樣間隔和製程列實際相隔的中位數不同時的白話；
    相同、示範資料、或舊的 q1 沒有這兩個數時 None。資料比記的稀（例如記 60 秒、實際 600 秒）而且少到不足九成時，每一批都會被判成
    資料不完整（照預設的「每個參數至少要有多少有效資料」）；其他不同時寫應有筆數會算錯。"""
    q1 = q1 or {}
    rec, act = q1.get("sample_seconds"), q1.get("actual_seconds")
    if q1.get("kind") == "demo" or rec is None or act is None or not rec or not act:
        return None
    rec, act = float(rec), float(act)
    if abs(act - rec) <= max(1.0, CADENCE_TOL * rec):
        return None
    what = ("每一批都會被判成資料不完整" if rec / act < float(DEFAULT.lab_per_param_min)
            else "每一批的應有筆數會算錯")
    return CADENCE_TEXT.format(rec=f"{round(rec, 1):g}", act=f"{round(act, 1):g}", what=what)


def lab_source_for(q1: dict):
    """q1 → LabSource（每次重建：自家資料由 workspace_datasets 自己的快取管，精靈不另外持有；設計 §2.11）。"""
    demo = q1.get("kind") == "demo"
    return lab_source(q1["name"], None if demo else q1["item"], machine=q1["machine"] if demo else None)


def _round(x: float) -> float:
    return round(float(x), 3)


def settings_defaults(q1: dict) -> dict:
    """第②關的預設（設計 §2.2、K2；全部暫定）：例行間隔＝相鄰兩筆化驗相隔時間的建議值；每批長度＝例行間隔（算不出建議值時
    用 config 的 lab_window_minutes，AF3 擇定 c）；延遲、容許比例、每個參數的有效比例照 config。單位照 q1（小時或分鐘）。"""
    u = float(q1["unit_minutes"])
    cadence = float(q1["cadence"])
    window = cadence if q1.get("suggested") else float(DEFAULT.lab_window_minutes)
    return {"cadence": _round(cadence / u), "extent": DEFAULT.lab_extent, "window": _round(window / u),
            "delay": _round(DEFAULT.lab_delay_minutes / u), "tol": _round(DEFAULT.lab_routine_tol_frac * cadence / u),
            "perparam": _round(DEFAULT.lab_per_param_min * 100)}


def _setting(settings: dict, key: str, label: str) -> float:
    value = settings.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError(f"請填「{label}」（數字）。")
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"「{label}」要是數字。") from None
    if not np.isfinite(x):
        raise ValueError(f"「{label}」要是有限的數字。")
    return x


def rule_from_settings(q1: dict, settings: dict) -> lb.LabRule:
    """第②關的設定（畫面單位）→ LabRule。設定不合理時白話說明（用畫面上的名稱，不出程式欄名）。"""
    u, unit = float(q1["unit_minutes"]), str(q1["unit"])
    cadence = _setting(settings, "cadence", "例行間隔")
    if cadence <= 0:
        raise ValueError("「例行間隔」要大於 0。")
    extent = settings.get("extent") or DEFAULT.lab_extent
    if extent not in lb.EXTENTS:
        raise ValueError("批的範圍只能是化驗前固定一段時間，或兩次例行化驗之間。")
    window = None
    if extent == "fixed":
        window = _setting(settings, "window", "每批長度")
        if window <= 0:
            raise ValueError("「每批長度」要大於 0。")
    delay = _setting(settings, "delay", "製程到取樣的延遲")
    if delay < 0:
        raise ValueError("「製程到取樣的延遲」不能是負的。")
    tol = _setting(settings, "tol", "例行時刻前後多久內算例行")
    if not 0 < tol < cadence / 2:
        raise ValueError(f"「例行時刻前後多久內算例行」要大於 0、小於例行間隔的一半（{cadence / 2:g} {unit}）。")
    perparam = _setting(settings, "perparam", "每個參數至少要有多少有效資料")
    if not 0 < perparam <= 100:
        raise ValueError("「每個參數至少要有多少有效資料」要大於 0%、不超過 100%。")
    return lb.LabRule(timezone=str(q1["timezone"]), cadence_minutes=cadence * u, extent=extent,
                      window_minutes=None if window is None else window * u, delay_minutes=delay * u,
                      tol_frac=tol / cadence, trailing_periods=DEFAULT.lab_phase_trailing_periods,
                      min_n=DEFAULT.lab_phase_min_n, recent_n=DEFAULT.lab_phase_recent_n, per_param_min=perparam / 100.0,
                      min_steady=DEFAULT.lab_min_steady)


def _boxes(intervals) -> tuple:
    """區間的 dcc.Store → (建模區間清單或 None＝整份, 排除區間清單)；一律傳清單（AF2：不得傳集合）。"""
    iv = intervals or EMPTY_INTERVALS
    modeling = [list(p) for p in iv.get("modeling") or []]
    return (modeling or None), [list(p) for p in iv.get("excluded") or []]


def draft(q1: dict, settings: dict, intervals) -> tuple:
    """第②關的即時批數：不選參數的草稿配方經 apply_recipe 切一次（W3a §4.9 不變式 3）。回 (LabSource, 切批結果)。"""
    src = lab_source_for(q1)
    rule = rule_from_settings(q1, settings)
    modeling, excluded = _boxes(intervals)
    return src, apply_recipe(src, build_recipe(src, rule, (), modeling=modeling, excluded=excluded))


def draft_result(q1: dict, settings: dict, intervals) -> dict:
    return draft(q1, settings, intervals)[1]


def do_lab_cut(q1: dict, settings: dict, intervals, params) -> int:
    """第④關「切批」：照第②關的設定與框選、第③關的參數建配方，經 apply_recipe 切批並快取，回 token。

    下游（第⑤～⑦關）讀的鍵與 cut_batches 相同（W3a §2.3），另補 dataset（資料集名稱）、source_window、``batch_minutes=None``
    （化驗批沒有固定的分鐘數；第⑧、⑨關靠它認出以化驗切批的模型）、cut_kind、配方（recipe，之後 AF6 用）、split（依時間的
    分割點，切批時就定好：分割點在 Gold 之前、只看取樣時間，W3a §4.8；AF4）。參數依資料的欄序排（勾選的先後不影響配方，Rule 5）。
    """
    src = lab_source_for(q1)
    rule = rule_from_settings(q1, settings)
    chosen = [p for p in src.x_columns if p in set(params or [])]
    if not chosen:
        raise ValueError("請先在第③關至少勾選一個製程參數。")
    modeling, excluded = _boxes(intervals)
    recipe = build_recipe(src, rule, chosen, modeling=modeling, excluded=excluded)
    res = apply_recipe(src, recipe)
    res.update(dataset=src.name, batch_minutes=None, source_window=[None, None], cut_kind="lab",
               recipe=recipe_to_dict(recipe))
    res["split"] = lb.time_split(res)
    tok = next(_token)
    _CUT[tok] = res
    return tok


def is_lab_transform(transform: dict) -> bool:
    """這個轉換（第⑤關 convert_cells 記的）是不是以化驗切批：化驗批沒有固定的每批分鐘數（batch_minutes 是 None）。"""
    return (transform or {}).get("batch_minutes", 0) is None


def is_lab_model(model_tok) -> bool:
    """這個模型是不是用以化驗切批的批建的（第⑧、⑨關這一版要白話擋下；主代理 2026-11-01 擇定）。"""
    meta = _MODEL_META.get(model_tok) if model_tok is not None else None
    if not meta:
        return False
    return is_lab_transform(meta.get("transform") or {})


def _finite_or_none(value):
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if np.isfinite(x) else None


def _minutes_text(minutes: float) -> str:
    m = float(minutes)
    return f"{m / 60:g} 小時" if m >= 60 and m % 60 == 0 else f"{round(m, 1):g} 分鐘"


def _names_text(names, *, short: bool = True) -> str:
    """第④關「不足：」後面的參數名（九關更新 §3.2，檢視 D10：60 個參數都不足時全部接上去，那一列高 1,045 像素、表看起來像空的）：
    最多列 NAMES_SHOWN 個，接「…等 N 個」（N＝全部幾個）；``short=False`` 全列（滑過的提示框用，不少資訊）。"""
    names = [str(n) for n in names]
    if not short or len(names) <= NAMES_SHOWN:
        return "、".join(names)
    return "、".join(names[:NAMES_SHOWN]) + f"…等 {len(names)} 個"


def _counts_text(row, params: list, *, short: bool = True) -> str:
    """每個參數的有效筆數／應有筆數（第④關；6 個參數以內全列，多的只列最少的與不足的，全部放在提示框）。不足的參數名最多列
    3 個（``_names_text``）；``short=False`` 是提示框的全文。"""
    counts, expected = row["param_counts"] or {}, f"{float(row['expected_rows']):g}"
    full = "、".join(f"{p} {int(counts.get(p, 0))}/{expected}" for p in params)
    if len(params) <= 6:
        return full
    low = min(params, key=lambda p: counts.get(p, 0))
    text = f"最少 {low} {int(counts.get(low, 0))}/{expected}"
    if row["incomplete_params"]:
        text += "；不足：" + _names_text(row["incomplete_params"], short=short)
    return text


def cut_rows(result: dict, stops: dict | None = None) -> list:
    """第④關的結果表（設計 §2.3）：每筆化驗一列＋每個缺例行的時段一列，依時間排。原因一律用後端的 reason_text；
    「同一天另有加測」的說明一律用後端的 extra_text（EXTRA_TEXT）；兩次例行化驗之間時，上一筆例行帶記號的那一段另標 ◇。
    ``stops``（``bo.used_with_stops``）：可用、但時窗含停機或轉換列的批另標 ▲（九關更新 §3.3，檢視 B2）。"""
    rule = lb.LabRule.from_dict(result["rule"])
    tz, params = rule.timezone, list(result["params"])
    br, slots = result["batch_rows"], result["slots"]
    name = bo.marker_name(result)
    marked = {str(s): str(t) for s, t, f in zip(br["sample_id"], br["local_time"], br["extra_same_period"]) if f}
    close = _minutes_text(min(float(lb.CLOSE_MINUTES), rule.cadence_minutes / 12))
    out: list = []
    for _i, b in br.iterrows():
        routine = b["kind"] == "routine"
        formed = routine and not pd.isna(b["window_start"])
        reason = lb.reason_text(str(b["reason"]), rule, gap_hours=_finite_or_none(b["gap_hours"]), rows=int(b["rows"]))
        reason_tip = reason  # 滑過的提示框：參數名全列（九關更新 §3.2，D10）
        if routine and b["reason"] == "incomplete" and b["incomplete_params"]:
            reason += "（不足：" + _names_text(b["incomplete_params"]) + "）"
            reason_tip += "（不足：" + _names_text(b["incomplete_params"], short=False) + "）"
        others = [r for r in (b["reasons"] if routine else []) if r != b["reason"]]
        if others:
            more = "；另有：" + "；".join(lb.reason_text(r, rule, rows=int(b["rows"])) for r in others)
            reason, reason_tip = reason + more, reason_tip + more
        marks = []
        if bool(b["extra_same_period"]):
            marks.append("◆ " + str(b["extra_text"]))
        prev = b["prev_sample_id"]
        if formed and prev and str(prev) in marked:
            marks.append("◇ " + BETWEEN_PREV_TEXT.format(prev=marked[str(prev)], name=name))
        if routine and bool(b["earlier_close"]):
            marks.append("△ " + EARLIER_TEXT.format(close=close))
        in_window = (stops or {}).get(str(b["sample_id"]))
        if in_window:
            marks.append(USED_STOP_MARK.format(n=sum(in_window)))
        value = _finite_or_none(b["value"])
        steady = _finite_or_none(b["steady_frac"])
        row = {"time": str(b["local_time"]), "value": "—（無效值代碼）" if value is None else format(value, "g"),
               "kind": KIND_ZH.get(str(b["kind"]), str(b["kind"])), "used": "是" if bool(b["usable"]) else "否",
               "reason": reason, "marker": " ".join(marks),
               "window": (f"{bo.local_text(b['window_start'], tz)} ～ {bo.local_text(b['window_end'], tz)}"
                          if formed else "—"),
               "counts": _counts_text(b, params) if formed and params else "—",
               "steady": "—" if not formed or steady is None else f"{steady:.0%}"}
        if formed and params:  # 不顯示的欄（表格只畫 CUT_COLUMNS）：提示框的全文（九關更新 §3.2，D10）
            row["counts_tip"] = _counts_text(b, params, short=False)
        if reason_tip != reason:
            row["reason_tip"] = reason_tip
        out.append((int(pd.Timestamp(b["sample_time"]).value), 0, row))
    day = rule.cadence_minutes == 1440.0
    tol = _minutes_text(rule.tol_frac * rule.cadence_minutes)
    note = "" if result["source"].get("has_mode_column") else f"（{bo.no_mode_note(rule.cadence_minutes)}）"
    for _i, s in (slots[slots["missing"].astype(bool)] if len(slots) else slots).iterrows():
        row = {"time": f"{s['period_start_local']} 起的{'一天' if day else '時段'}", "value": "—", "kind": "缺例行",
               "used": "—", "reason": f"這{'一天' if day else '個時段'}沒有落在例行時刻 ±{tol}內的化驗{note}。", "marker": "",
               "window": "—", "counts": "—", "steady": "—"}
        out.append((int(pd.Timestamp(s["target_time"]).value), 1, row))
    return [row for _t, _k, row in sorted(out, key=lambda x: (x[0], x[1]))]


def rule_text(result: dict, unit_minutes: float, unit: str) -> str:
    """第④關一句話寫出這次照什麼切（設定都是暫定）。"""
    r = result["rule"]

    def shown(minutes) -> str:
        return f"{float(minutes) / float(unit_minutes):g} {unit}"
    extent = (f"化驗前固定 {shown(r['window_minutes'])}" if r["extent"] == "fixed" else "兩次例行化驗之間")
    return (f"這次照：批的範圍＝{extent}（延遲 {shown(r['delay_minutes'])}）；例行間隔 {shown(r['cadence_minutes'])}，"
            f"例行時刻前後 {shown(r['tol_frac'] * r['cadence_minutes'])}內算例行；每個參數至少 {r['per_param_min']:.0%} 有效、"
            f"至少 {r['min_steady']:.0%} 在穩態（全部暫定）。")


def warning_notes(result: dict) -> list:
    """切批的提醒（後端的 warnings 與配方相容提醒），原句照列。"""
    items = list(result.get("warnings") or []) + list(result.get("recipe_warnings") or [])
    # 九關更新 §3.3（檢視 F6 (2)）：「沒有運轉狀態欄」的提醒後面寫怎麼補（原句照列，只接一句）
    return [wb.notice("請留意", w["text"] + (NO_MODE_FIX if w.get("code") == "no_mode_column" else ""), "warning")
            for w in items]


def split_preview(result: dict) -> str:
    """第②關批數那幾句的「最後 2 成留著驗證」（九關更新 §3.3，檢視 B5）：用草稿結果呼叫和第④、⑥關同一個 ``lb.time_split``；這一關
    還沒逐個參數檢查完整度，第④關可能差一兩批，所以寫「約」。時間是這份資料的當地時間。"""
    sp = lb.time_split(result)
    if sp["split_time"] is None:
        return SPLIT_PREVIEW_NONE.format(n=sp["n_candidates"])
    return SPLIT_PREVIEW.format(n=sp["n_candidates"], tenths=f"{float(sp['valid_frac']) * 10:g}", k=sp["n_valid_side"],
                                time=bo.local_text(sp["split_time"], result["rule"]["timezone"]))


def stop_view(source, result: dict) -> list:
    """第②關圖下的字（九關更新 §3.3；檢視 C17、D3、F5）：解析度一句；有運轉狀態欄時，停機段一句＋收合的清單（當地時間的起訖、
    停多久；可依長度排序；超過上限只列最短的幾段並寫明）。用全部資料，不是圖上取樣到的點。"""
    out: list = [html.P(bo.resolution_line(source), className="pg-help")]
    s = bo.stop_summary(source, result["rule"]["timezone"])
    if s is None:
        return out
    out.append(html.P(bo.stop_line(s)))
    if s["k"]:
        rows = [{"start": i["start"], "end": i["end"], "span": i["span"], "minutes": i["minutes"]}
                for i in s["items"]]
        table = dash_table.DataTable(
            data=rows, columns=[{"name": label, "id": key, **({"type": "numeric"} if key == "minutes" else {})}
                                for key, label in STOP_COLUMNS],
            page_size=20, sort_action="native", style_table={"overflowX": "auto"},
            style_cell={"textAlign": "left", "fontSize": "12px"})
        cut = [html.P(STOP_LIST_CUT.format(k=s["k"], m=len(rows)))] if s["truncated"] else []
        out.append(html.Details([html.Summary(STOP_LIST_HEAD.format(k=s["k"])), *cut, table],
                                className="pg-optional-tools pg-help"))
    return out


def batch_local_times(c: dict) -> list | None:
    """每一個可用批的當地取樣時間（照批的順序，也就是 ``c["spans"]`` 的順序；和第⑥關的候選批同一份）。只有以化驗切批的結果有
    （``batch_rows`` 與 ``batch_ids``）；固定時長切批（簡易設定也用）回 None，畫面照舊寫第幾批（九關更新 §3.2）。"""
    br, ids = c.get("batch_rows"), c.get("batch_ids")
    if br is None or ids is None or len(ids) != len(c["spans"]):
        return None
    local_of = {str(s): str(t) for s, t in zip(br["sample_id"], br["local_time"])}
    if any(str(s) not in local_of for s in ids):
        return None
    return [local_of[str(s)] for s in ids]


def overlay_figure(cut_tok: int, param: str, trim_pct: float) -> go.Figure:
    """④ 疊圖：全批 trace + 中位/分位帶（display-only resample）+ trim 區。以化驗切批時滑過寫那一批的當地取樣時間（九關更新
    §3.2）；固定時長切批照舊寫「P{n}」。"""
    c = _CUT[cut_tok]
    j = c["x_columns"].index(param)
    ov = batch_temporal_overlay(c["X"], c["spans"], param=j, trim_frac=trim_pct / 100.0, resample_n=100)
    local = batch_local_times(c)
    fig = go.Figure()
    for tr in ov.traces:
        n = tr["batch"] + 1
        tip = f"P{n}" if local is None else BATCH_HOVER.format(time=local[tr["batch"]], n=n)
        fig.add_scatter(x=tr["t"], y=tr["values"], mode="lines", line={"width": 1, "color": "rgba(67,56,202,0.25)"},
                        name=f"P{n}", showlegend=False, hovertemplate=f"{tip}<extra></extra>")
    if ov.median is not None:
        fig.add_scatter(x=ov.grid, y=ov.band_hi, mode="lines", line={"width": 0}, showlegend=False, hoverinfo="skip")
        fig.add_scatter(x=ov.grid, y=ov.band_lo, mode="lines", line={"width": 0}, fill="tonexty",
                        fillcolor="rgba(21,101,192,0.15)", name="10–90% 帶", showlegend=True)
        fig.add_scatter(x=ov.grid, y=ov.median, mode="lines", line={"width": 2, "color": "#1565c0"}, name="中位軌跡")
    trimmed = f"已修剪頭尾 {trim_pct:.0f}%" if trim_pct else "不修剪頭尾"  # 化驗批不修剪（LabRule.trim_frac＝0）
    fig.update_layout(height=300, margin={"l": 40, "r": 10, "t": 28, "b": 30},
                      title={"text": f"{param}：{len(c['spans'])} 批疊圖（批內進度 0–100%，{trimmed}）",
                             "font": {"size": 13}}, xaxis={"title": "批內進度"}, yaxis={"title": param})
    return fig


def convert_cells(cut_tok: int, params: list, stats: list, trim_pct: float, progress_cb=None) -> dict:
    """⑤ 指標轉換核心：每批特徵＝每個參數 × 每個統計量（含進度回呼）。回 {cells, xs_cols, xs, …}。

    另回 raw_range（每個參數在各批時窗裡原始讀值的最小、最大，第⑤關小倍數圖「同一刻度」用）與 descriptions（點位描述，
    圖的標題用；只有以化驗切批的有）、batch_local（每批的當地取樣時間；只有以化驗切批的有，九關更新 §3.2）——都不在 transform
    裡，簡易設定存的分析檔不變（AF4）。勾了筆數（count）就和其他統計量
    一樣進特徵欄（設計 §0.2）。"""
    c = _CUT[cut_tok]
    cols = [p for p in c["x_columns"] if p in set(params)]
    Xsel = c["X"][:, [c["x_columns"].index(p) for p in cols]]
    xs = batch_indicator_matrix(Xsel, c["spans"], cols, stats=tuple(stats), trim_frac=trim_pct / 100.0)
    cells = []
    for i, p in enumerate(cols):
        for st in stats:
            col = f"{p}__{st}"
            cells.append({"param": p, "stat": st, "values": [None if not np.isfinite(v) else float(v)
                                                             for v in xs[col].to_numpy(dtype=float)]})
        if progress_cb:
            progress_cb(int((i + 1) / max(1, len(cols)) * 100))
    feat_cols = [cc for cc in xs.columns if cc not in _META]
    covered: np.ndarray = np.zeros(len(Xsel), dtype=bool)
    for s, e in c["spans"]:
        covered[s:e] = True
    raw_range: dict = {}
    for k, p in enumerate(cols):
        v = Xsel[covered, k]
        v = v[np.isfinite(v)]
        raw_range[p] = [float(v.min()), float(v.max())] if v.size else None
    descriptions = ((c.get("recipe") or {}).get("features") or {}).get("descriptions") or {}
    out = {"cells": cells, "xs_cols": feat_cols, "xs": xs, "cut_tok": cut_tok, "raw_range": raw_range,
           "descriptions": dict(descriptions),
           "transform": {"version": 1, "params": cols, "stats": list(stats), "trim_pct": float(trim_pct),
                         "batch_minutes": c["batch_minutes"], "dataset": c["dataset"], "machine": c["machine"]}}
    # 每一批的當地取樣時間（九關更新 §3.2：第⑤關小圖滑過用）：有才帶（固定時長切批沒有）；不在 transform 裡，存檔不變
    local = batch_local_times(c)
    if local is not None:
        out["batch_local"] = local
    return out


COUNT_NOTES = {  # 筆數的說明跟著這次切批的「批的範圍」換（設計 §0.2）
    "fixed": ("筆數＝每一批時窗裡這個參數有幾筆有效資料。現在的批是化驗前固定 {window}，筆數只反映缺資料或停機，不建議勾；"
              "勾了就會當成模型的特徵。"),
    "between": ("筆數＝每一批（兩次例行化驗之間那一段）裡這個參數有幾筆有效資料。現在的批是兩次例行化驗之間，筆數代表兩次化驗"
                "隔多久（缺資料時也會變少）；勾了就會當成模型的特徵。"),
    None: ("筆數：批是化驗前固定 N 小時時，筆數只反映缺資料或停機，不建議勾；批是兩次例行化驗之間時，筆數代表兩次化驗隔多久。"
           "勾了就會當成模型的特徵。"),
}


def count_note(rule: dict | None) -> str:
    """第⑤關「筆數」的說明（設計 §0.2）：照這次切批的批的範圍寫；還沒切批時兩種都寫。"""
    r = rule or {}
    extent = r.get("extent")
    if extent == "fixed" and r.get("window_minutes"):
        return COUNT_NOTES["fixed"].format(window=_minutes_text(float(r["window_minutes"])))
    return COUNT_NOTES["between" if extent == "between" else None]


def indicator_title(param: str, stat: str, descriptions: dict) -> str:
    """小倍數圖的標題：「P12 的平均（點位描述）」（設計 §2.4）；沒有描述就只寫前半。"""
    desc = (descriptions or {}).get(param)
    return f"{param} 的{STAT_ZH.get(stat, stat)}" + (f"（{desc}）" if desc else "")


def indicator_range(stat: str, raw) -> list | None:
    """「同一刻度」的 y 軸範圍（設計 §2.4 的「同一指標同一刻度」；試用回報 R-25 ①：每格各自縮放時，很小的抖動看起來像大段差）。
    平均、中位數、最大、最小畫在這個參數原始讀值的範圍上（四種統計量同一個刻度，切換時不跳）；標準差、全距從 0 畫到原始讀值的
    全距；其他（筆數、變異係數）回 None（從 0 起、自動縮放，見 run_charts）。raw＝[最小, 最大]（convert_cells 的 raw_range）。"""
    if not raw or raw[0] is None or raw[1] is None:
        return None
    lo, hi = float(raw[0]), float(raw[1])
    span = hi - lo
    if stat in LEVEL_STATS:
        pad = 0.05 * span if span > 0 else max(0.05 * abs(hi), 1e-9)
        return [lo - pad, hi + pad]
    if stat in SPREAD_STATS:
        return [0.0, 1.05 * span if span > 0 else 1e-9]
    return None


SCALE_OPTIONS = [{"label": " 同一刻度（小變化看起來就小）", "value": "same"},
                 {"label": " 各自縮放（放大看細節）", "value": "own"}]
SCALE_HELP = ("同一刻度：平均、中位數、最大、最小畫在這個參數匯入的每一列（例如 10 分鐘平均）的範圍上，標準差、全距從 0 畫起，"
              "很小的變化看起來就小。各自縮放：每一格放大到自己的範圍，很小的變化也會看起來很大，只用來看細節。")
# 第⑤關的字（九關更新 §3.2；檢視 B10、A6、C8）：使用者拿分析師的原文（mean、std…；X Indicator）問「網頁上看不看得到」。勾選框的
# 字不動（STAT_ZH 也用在小圖標題、統計量下拉與第⑦關，指南逐字引用），框下加一行對照
STAT_EN_NOTE = "平均 mean、最大 max、最小 min、中位數 median、標準差 std、全距 range、變異係數 cv、筆數 count"
STEP5_ANALYST_NOTE = ("這一關就是資料分析師做法的第 4 步：選統計特徵，把每一批的一段製程資料變成每批一個數字。每個參數配一種統計量＝"
                      "一個「指標」（單點製程參數，X Indicator），是第⑦關挑特徵的候選。統計量是對匯入的每一列（例如 10 分鐘平均）算的。")
STATS_NONE = "請至少勾選一種統計量。"  # 一個都沒勾就按「轉換計算」（B13：原本畫面一點反應都沒有）
# 第⑤關小圖可選參數（九關更新 §3.2；檢視 A2、B6、D7、E9、F4）：一次最多 CHART_MAX 格（12 張小圖已 118～259 KB，F4 試算）。下拉
# 內建的「全選」一按就選 60 個、只畫 12 個，會誤會：外層套 NO_SELECT_ALL 藏起動作鈕，字也寫成中文（樣式失效時看得出按了會怎樣）
CHART_MAX = 12
CHART_PARAMS_LABEL = "圖上要看的製程參數（可打字找；一次最多 12 個）"
CHART_DROPDOWN_LABELS = {"select_all": "全選（只會畫前 12 個）", "deselect_all": "全不選", "selected_count": "已選 {num_selected} 個參數",
                         "search": "打參數名或點位描述找", "clear_search": "清除搜尋", "clear_selection": "全部清掉",
                         "no_options_found": "找不到符合的參數"}
CHART_PICK = "請在上面選要看的參數。"
# 以化驗切批。修正回合 1（V3-M1）：小圖只有 181～230 像素寬，一行寫完會把年份和數值切掉——拆成兩行（第④關疊圖夠寬，BATCH_HOVER 不改）
CHART_HOVER = "%{customdata} 取樣<br>第 %{x} 批：%{y:.4g}<extra></extra>"
CHART_HOVER_PLAIN = "第 %{x} 批：%{y:.4g}<extra></extra>"  # 固定時長切批：沒有取樣時間，照舊
# 以化驗切批而且找得到切批結果時，每格在建模側最後一批之後畫一條虛線（檢視 E9：每格只有 120 像素高，說明只寫一次）
CHART_SPLIT_NOTE = ("這裡只畫每個製程指標自己每一批的走勢，不畫化驗值；虛線右邊是留著驗證的批。要對著化驗值看：到第⑦關的"
                    "「一對一看」。")
CHART_X_ONLY_NOTE = "這裡只畫每個製程指標自己每一批的走勢，不畫化驗值。要對著化驗值看：到第⑦關的「一對一看」。"  # 畫不出虛線時
_CHART_SPLIT_LINE = {"dash": "dash", "width": 1, "color": "#64748b"}


def chart_param_options(cut_tok, params) -> list:
    """第⑤關「圖上要看的製程參數」的選項：這次轉換的參數（和 convert_cells 同一個規則：照資料的欄序），字和第③關一樣用
    ``bo.param_label``（名稱（描述，單位））。切批結果找不到時是空的。"""
    c = _CUT.get(cut_tok) if cut_tok is not None else None
    if c is None:
        return []
    feats = (c.get("recipe") or {}).get("features") or {}
    desc, units = feats.get("descriptions") or {}, feats.get("units") or {}
    return [{"label": bo.param_label(p, desc, units), "value": p} for p in c["x_columns"] if p in set(params or [])]


def chart_page(value, options, step: int) -> list | None:
    """「上一組 12 個」（step＝−1）／「下一組 12 個」（step＝+1）：照參數的順序（選項的順序）每 12 個一組，從目前選的第一個參數
    所在的那一組換到前一組或後一組；沒選時兩顆都換到第一組。已經是第一組（或最後一組）時回 None（不動）。"""
    order = [o["value"] for o in options or []]
    if not order:
        return None
    at = [order.index(v) for v in value or [] if v in order]
    if not at:
        group = 0
    else:
        group = min(at) // CHART_MAX + int(step)
        if group < 0 or group * CHART_MAX >= len(order):
            return None
    return order[group * CHART_MAX:(group + 1) * CHART_MAX]


def chart_split(job: dict) -> int | None:
    """第⑤關小圖的分割線：建模用的批有幾批（依取樣時間排在前面；和第⑥關的候選批同一份、同一個順序）。以化驗切批、找得到切批
    結果、而且留得出驗證用的批時才有；固定時長切批、切批結果被擠掉、留不出驗證批時回 None——不畫線、不報錯（檢視 E9）。"""
    try:
        side = gold_candidates(job.get("cut_tok"))["side"]
    except (KeyError, ValueError):  # CacheMiss 是 KeyError；不是以化驗切批是 ValueError
        return None
    cells = job.get("cells") or []
    k = side.count("train")
    if not cells or len(cells[0]["values"]) != len(side) or not 0 < k < len(side):
        return None
    return k


def run_charts(job: dict, stat: str, scale: str = "same", params=None) -> html.Div:
    """第⑤關的小倍數圖（每個參數一格，畫選的那個統計量；最多 CHART_MAX 格）。scale＝'same'（預設，同一刻度）或 'own'（各自縮放）。
    params＝「圖上要看的製程參數」選的參數（九關更新 §3.2）：照選的先後、只畫前 CHART_MAX 個並寫明，空的時候說要選；沒給（None）
    時照舊畫這次轉換的前 CHART_MAX 個。以化驗切批時滑過寫當地取樣時間、建模側最後一批之後畫一條虛線；只畫製程指標，不畫化驗值
    （這一關還沒確認合格基準，畫了就是先看答案）。"""
    stat = stat or "mean"
    have = list(dict.fromkeys(c["param"] for c in job["cells"]))
    picked = None if params is None else [p for p in dict.fromkeys(params) if p in set(have)]
    order = have if picked is None else picked
    by_param = {c["param"]: c for c in job["cells"] if c["stat"] == stat}
    shown = [by_param[p] for p in order[:CHART_MAX] if p in by_param]
    raw, desc = job.get("raw_range") or {}, job.get("descriptions") or {}
    local = list(job.get("batch_local") or [])  # 有才帶（固定時長切批沒有）
    split = chart_split(job)
    charts = []
    for c in shown:
        xs_axis = list(range(1, len(c["values"]) + 1))
        timed = bool(local) and len(local) == len(c["values"])
        f = go.Figure(go.Scatter(x=xs_axis, y=c["values"], mode="lines+markers", marker={"size": 5},
                                 customdata=local if timed else None,
                                 hovertemplate=CHART_HOVER if timed else CHART_HOVER_PLAIN))
        yaxis: dict[str, Any] = {"tickfont": {"size": 9}}
        if scale != "own":
            rng = indicator_range(stat, raw.get(c["param"]))
            if rng is not None:
                yaxis["range"] = rng
            elif stat not in LEVEL_STATS:
                yaxis["rangemode"] = "tozero"
        shapes = ([{"type": "line", "xref": "x", "yref": "paper", "x0": split + 0.5, "x1": split + 0.5, "y0": 0, "y1": 1,
                    "line": _CHART_SPLIT_LINE}] if split is not None else [])
        f.update_layout(height=120, margin={"l": 34, "r": 6, "t": 22, "b": 18},
                        title={"text": indicator_title(c["param"], stat, desc), "font": {"size": 11}},
                        xaxis={"visible": False}, yaxis=yaxis, shapes=shapes)
        charts.append(dcc.Graph(figure=f, config={**wb.GRAPH_CONFIG, "displayModeBar": False}))
    n_params = len(have)
    n_stats = len({c["stat"] for c in job["cells"]})
    name = STAT_ZH.get(stat, stat)
    head = f"✓ 轉換完成：{n_params} 個參數 × {n_stats} 個統計量，共 {len(job['cells'])} 個指標。"
    if not order:
        pick = f"這裡畫「{name}」：{CHART_PICK}"
    elif not shown:  # 統計量下拉被清空、退回「平均」，而這次沒算平均（檢視 B13）
        pick = f"這次轉換沒有算「{name}」：請在上面選一種統計量。"
    elif picked is not None and len(picked) > CHART_MAX:
        pick = (f"這裡畫「{name}」：你選了 {len(picked)} 個參數，一次最多畫 {CHART_MAX} 個，只畫前 {CHART_MAX} 個；換參數或統計量"
                "用上面的選項。每一格的橫軸是批（依取樣時間）。")
    else:
        pick = f"這裡畫「{name}」：你選的 {len(shown)} 個參數；換參數或統計量用上面的選項。每一格的橫軸是批（依取樣時間）。"
    lines = [head + pick]
    if split is not None:
        lines.append(CHART_SPLIT_NOTE)
    elif is_lab_transform(job.get("transform") or {}):
        lines.append(CHART_X_ONLY_NOTE)
    return html.Div([*[html.Div(t, style={"fontSize": "12px", "color": "#51607a"}) for t in lines],
                     html.Div(charts, className="pg-grid",
                              style={"display": "grid", "gridTemplateColumns": "repeat(3,1fr)", "gap": "6px"})])


def start_convert_job(cut_tok: int, params: list, stats: list, trim_pct: float) -> int:
    """⑤ 惰性計算：背景 thread 算、_JOBS 回報進度（dcc.Interval 輪詢）。執行緒直接寫這份工作的狀態，不再回頭查快取
    （AF3：快取有上限，算到一半被擠掉時不能在執行緒裡丟例外）。"""
    tok = next(_token)
    state: dict = {"progress": 0, "done": False, "error": None}
    _JOBS[tok] = state

    def _run():
        try:
            out = convert_cells(cut_tok, params, stats, trim_pct,
                                progress_cb=lambda p: state.__setitem__("progress", p))
            state.update(out)
            state["done"] = True
        except Exception as e:  # 呈現層：錯誤進面板、不炸 server
            state["error"] = str(e) if isinstance(e, CacheMiss) else f"{type(e).__name__}: {e}"
            state["done"] = True

    threading.Thread(target=_run, daemon=True).start()
    return tok


def quality_view_for(cut_tok: int, golden_batches: list, stats: list, trim_pct: float, params=None) -> dict:
    """⑥ DQI：golden=④ 勾選批。"""
    c = _CUT[cut_tok]
    cols = [p for p in c["x_columns"] if params is None or p in params]
    return batch_quality_view(c["X"][:, [c["x_columns"].index(p) for p in cols]], c["y"], c["spans"], cols,
                              golden_batches=golden_batches if golden_batches else None,
                              stats=tuple(stats), trim_frac=trim_pct / 100.0)


def batch_review_rows(cut_tok: int, trim_pct: float) -> list[dict]:
    """Actual sample times, with the same X trim as the frozen training transform."""
    c = _CUT[cut_tok]
    rows = []
    for i, (s, e) in enumerate(c['spans']):
        a, b = _trim_span(s, e, float(trim_pct) / 100.0)
        rows.append(dict(batch=i, start=c['timestamps'].iloc[s].isoformat(),
                         end=c['timestamps'].iloc[e - 1].isoformat(),
                         x_start=c['timestamps'].iloc[a].isoformat() if b > a else None,
                         x_end=c['timestamps'].iloc[b - 1].isoformat() if b > a else None,
                         y=float(c['y'][i]) if np.isfinite(c['y'][i]) else None))
    return rows


def suggest_stable_batches(cut_tok: int, selected: list, params: list, trim_pct: float) -> dict:
    """Advisory SSD on each whole effective batch, never on held-out/future rows.

    cut_batches already separates grade/mode/campaign boundaries. Partial SSD
    spans do not change training spans or qualify the rest of a batch. No fallback.
    """
    c = _CUT[cut_tok]
    cols = [c['x_columns'].index(p) for p in params]
    if not cols:
        raise ValueError('請先選擇製程參數')
    # AF4：第⑥關的提示要分清楚「曲線不平穩」（unstable）和「有缺值或太短、自動判斷不了」（unjudged）——後者不能說成不平穩；
    # 原因寫白話（原本是「有效 X…」）。suggested／excluded 照舊（excluded＝兩者合起來）。
    suggested: list = []
    excluded: dict = {}
    unstable: list = []
    unjudged: dict = {}
    for i in sorted(set(selected or [])):
        s, e = _trim_span(*c['spans'][i], float(trim_pct) / 100.0)
        X = c['X'][s:e][:, cols]
        if not np.isfinite(X).all():
            excluded[i] = unjudged[i] = '製程資料有缺值，無法自動判斷是否平穩'
        elif len(X) < DEFAULT.seg_min_len:
            excluded[i] = unjudged[i] = f'製程資料少於 {DEFAULT.seg_min_len} 筆，無法自動判斷是否平穩'
        else:
            spans = detect_steady_segments(X, method='ssd')
            if (0, len(X)) in spans:
                suggested.append(i)
            else:
                excluded[i] = '整批曲線不平穩（可能有趨勢、突然改變或數值卡住）'
                unstable.append(i)
    return dict(suggested=suggested, excluded=excluded, unstable=unstable, unjudged=unjudged)


def stable_batches_in_time(cut_tok: int, selected: list, start, end) -> list[int]:
    if not start or not end:
        raise ValueError('請填寫選取起訖時間')
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    # AF3（主代理 2026-11-01 擇定）：以化驗切批的批次時間帶時區；手打的起訖沒寫時差時，照這份資料的時區解讀
    # （原本丟 TypeError、畫面出英文）。固定時長切批（沒有 source）照舊。
    zone = (_CUT[cut_tok].get('source') or {}).get('timezone')
    if zone:
        a, b = (x.tz_localize(_zone(zone), ambiguous=False, nonexistent='shift_forward')
                if not pd.isna(x) and x.tz is None else x for x in (a, b))
    if pd.isna(a) or pd.isna(b) or a > b:
        raise ValueError('選取起始時間不得晚於結束時間')
    rows = batch_review_rows(cut_tok, 0)
    return [i for i in sorted(set(selected or []))
            if a <= pd.Timestamp(rows[i]['start']) and pd.Timestamp(rows[i]['end']) <= b]


def quality_timeline_figure(cut_tok, param, trim_pct, selected, suggested, stable):
    """Display real timestamps; color only the exact X rows used by the model."""
    c = _CUT[cut_tok]
    col = c['x_columns'].index(param)
    fig = go.Figure()
    for label, indices, color, trimmed in (
        ('原始批次', range(len(c['spans'])), '#cbd5e1', False),
        ('第④關的可用批（有效 X）', selected or [], '#64748b', True),
        ('自動平穩候選', suggested or [], '#2563eb', True),
        ('已確認穩態', stable or [], '#16a34a', True),
    ):
        xs, ys, batches = [], [], []
        for i in sorted(set(indices)):
            s, e = c['spans'][i]
            if trimmed:
                s, e = _trim_span(s, e, float(trim_pct) / 100.0)
            xs.extend(c['timestamps'].iloc[s:e].astype(str).tolist() + [None])
            ys.extend([float(v) if np.isfinite(v) else None for v in c['X'][s:e, col]] + [None])
            batches.extend([f'P{i + 1}'] * (e - s) + [None])
        fig.add_scatter(x=xs, y=ys, customdata=batches, name=label, mode='lines',
                        line=dict(color=color, width=2 if trimmed else 1), connectgaps=False,
                        hovertemplate='%{customdata}<br>%{x}<br>%{y:.4g}<extra>%{fullData.name}</extra>')
    fig.update_layout(height=350, margin=dict(l=44, r=12, t=15, b=30),
                      xaxis=dict(type='date', title='實際資料時間', rangeslider=dict(visible=True, thickness=.12)),
                      yaxis=dict(title=param), legend=dict(orientation='h', y=1.15),
                      uirevision=f'{cut_tok}:{param}:{trim_pct}')
    return fig


# ---------- 第⑥關：合格基準（Gold）與依時間分割（2026-11 AF4；設計 §2.5；W3a §4.8） ----------
# 分割點在 do_lab_cut 時就定好（只看取樣時間、不看化驗值與 Gold）；這一關預設把第④關的可用批全部當成 Gold，分析師只做排除，
# 最後填確認依據與確認人。之後所有依化驗值算的界限（依化驗值篩選、資料檢查的化驗值離群）與製程特徵的基準都只用分割點以前
# （建模用）的批。以化驗切批才有這一關（固定時長切批只在簡易設定，那邊照舊）。
GOLD_NAME = "合格基準（Gold）"
GOLD_REASONS = {"box": "框選排除", "manual": "人工排除", "spec": "化驗值超出規格（依化驗值篩選）",
                "outlier": "化驗值明顯離群（依化驗值篩選）", "unstable": "曲線不平穩（資料檢查的提示）",
                "lab_error": "化驗錯誤（人工確認）"}   # F1：lab_error 只能由人框選後按「排除框選的批（化驗錯誤）」
GOLD_TAGS = {"box": "框選", "manual": "人工排除", "spec": "超出規格", "outlier": "明顯離群", "unstable": "曲線不平穩",
             "lab_error": "化驗錯誤"}  # 排除清單的短標
# F1（試點回報 R-27 第 1 點；施工圖 specs/F1.md §3.3）：驗證用的批不依化驗值排除——規格外的照樣拿來驗證，明顯離群的只在圖上標出；
# 查過化驗紀錄、確認是化驗錯誤的，人框選後按「排除框選的批（化驗錯誤）」才排除
VALID_OUTLIER_NAME = "驗證用、化驗值明顯離群（只標示）"
VALID_OUTLIER_HOVER = "驗證用｜化驗值明顯離群（只標示，沒有排除）"
LAB_ERROR_DONE = "已排除 {n} 批（化驗錯誤）"
LAB_ERROR_RELABEL = "，另 {j} 批改記成化驗錯誤"
LAB_ERROR_BASIS = "。請在下面「確認依據／紀錄編號」寫查了哪一份化驗紀錄（例如複驗單號）"
FILTER_VALID_HEAD = "；驗證用的批不排除——"
FILTER_VALID_SPEC = "規格外的 {s} 批照樣拿來驗證（{times}）"   # 3.0 版列日期：同一批又明顯離群時，下一句同一個日期，不會讀成兩批
FILTER_VALID_FLAG = ("明顯離群的 {k} 批只在圖上標出（{times}），查過化驗紀錄、確認是化驗錯誤的，框選後按「排除框選的批"
                     "（化驗錯誤）」")
CONFIRM_VALID_BY_VALUE_TEXT = ("驗證用的批不能只因為化驗值在規格外或明顯離群就排除（{times}）。請加回；查過化驗紀錄、確認是化驗錯誤的，"
                               "在圖上框選後按「排除框選的批（化驗錯誤）」。")
DQ_VALID_OUTLIER = ("驗證用的批標 ⚠ 只是提醒、不會排除——明顯離群可能是化驗錯誤，也可能是製程真的變了；查過化驗紀錄、確認是化驗錯誤，"
                    "才在上面的圖框選後按「排除框選的批（化驗錯誤）」。")   # 3.0 版（審查 A 第 2 輪 S3）：⚠ 是「明顯離群」，不是「不合格」
VALID_KEPT_TEXT = "驗證用的批裡有 {k} 批化驗值明顯離群（{times}），沒有排除，第⑧關會把它們當一般的驗證批算。"
# 4.0 版（審查 A 第 3 輪 S7）：明顯離群而指標算不出的批和一般的驗證批一樣不評（SKIPPED_TEXT），「當一般的驗證批算」一定成立
VALID_BOX_OUTLIER_TEXT = ("驗證用的批裡有 {k} 批化驗值{what}，是用框選或人工排除排掉的，不是「化驗錯誤」：{times}。沒有查到化驗紀錄或其他"
                          "無效的原因（例如儀表故障）時請加回；查過化驗紀錄、確認是化驗錯誤的，改用「排除框選的批（化驗錯誤）」。"
                          "第⑧關會另列把它們放回來一起算的成績（時窗和建模用的批共用製程資料的除外）。")
VALID_UNUSUAL_WHAT = {"spec": "在規格外或明顯離群", "outlier": "明顯離群"}   # 3.0 版：有規格時連規格外的一起提醒（A S2、B S4）
# 「目前排除的批」下拉的字（修正回合 F10；Dash 4 預設是英文）。下拉內建的「全選」在這裡等於「全部排除」，太容易誤按：Dash 4 沒有
# 關掉它的參數，外層加 NO_SELECT_ALL，由 assets/workbench.css 藏起整排動作鈕（全部加回用右邊的 ×）；字也寫成中文，樣式失效時
# 看得出按了會怎樣
GOLD_DROPDOWN_LABELS = {"select_all": "全部排除", "deselect_all": "全部加回", "selected_count": "已排除 {num_selected} 批",
                        "search": "搜尋（打日期或化驗值）", "clear_search": "清除搜尋",
                        "clear_selection": "全部加回（清空排除清單）", "no_options_found": "找不到符合的批"}
NO_SELECT_ALL = "pg-no-select-all"
# 第①～④關改了、或重新切了批（bw-cut-token 換了）時，第⑥關的排除清單、原因、確認依據都清空；不能默默清掉（修正回合 F13）
GOLD_RESET_TEXT = ("前面幾關（第①～④關）的設定改了、或重新切了批：先前在第⑥關排除的批、排除原因、確認依據與確認都已清除，"
                   "請重新排除並確認。")
SIDE_ZH = {"train": "建模用", "valid": "驗證用"}
LAB_ONLY_TEXT = "這一關只用於以化驗切批的資料：請回第④關重新切批。"
NO_CUT_TEXT = "請先在第④關切批。"
GOLD_INTRO = ("依第②關框選的穩定期間帶入：第④關切出的可用批（例行化驗、資料夠完整、運轉中、單一產品）全部先當成合格基準（Gold），"
              "你只要排除不正常的批；建模用的批也可以排除不合格的，驗證用的批另有規則（見下面）。")   # F1（R-27 第 1 點）
VALID_NOTE = ("驗證用的批不依化驗值排除：規格外的照樣拿來驗證（規格外不代表化驗值錯了），明顯離群的只在圖上標出；查過化驗紀錄、確認是"
              "化驗錯誤的，才框選後按「排除框選的批（化驗錯誤）」。驗證期在第⑥關排除的批會寫在確認結果裡，第⑧關另算一組把它們放回來"
              "一起算的成績（時窗和建模用的批共用製程資料的除外）；驗證期排除越多，驗證越不公正。例如每批 24 小時時，在第②關框掉驗證期"
              "的一整天會讓 2 批不能用（那天取樣的，和隔天時窗涵蓋那天的），候選少 2 批、分割點也往前 1～2 批；這幾批會算進確認結果的"
              "「驗證期人工排除（框選）」。")   # F1（R-27 第 1 點）：原本寫「驗證用的批也要是合格的」
GOLD_MISSING = "請先在第⑥關確認合格基準：按「檢查資料」，填確認依據與確認人，再按「已核對紀錄：確認合格基準」。"
GOLD_STALE = "第⑥關的合格基準是在別次切批（或改過設定之前）確認的：請回第⑥關重新確認。"


def _lab_cut(cut_tok) -> dict:
    """第⑥關的切批結果（只收以化驗切批的）。找不到時丟 CacheMiss（白話）；沒有切批或不是以化驗切批時丟 ValueError。"""
    if cut_tok is None:
        raise ValueError(NO_CUT_TEXT)
    c = _CUT[cut_tok]
    if c.get("cut_kind") != "lab":
        raise ValueError(LAB_ONLY_TEXT)
    return c


def _clock(c: dict) -> str:
    return "（示範資料不分時區，時間當成 UTC）" if (c.get("source") or {}).get("kind") == "demo" else "（當地時間）"


def gold_candidates(cut_tok) -> dict:
    """第⑥關的候選批＝第④關的可用批（依取樣時間；和 time_split 的候選同一份、同一個順序）。

    Returns:
        dict：ids（批號）、local（取樣時間，當地 YYYY-MM-DD HH:MM）、y（化驗值）、side（'train' 建模用／'valid' 驗證用，照分割點）、
        split（time_split 的結果，Gold 之前定）、tz、clock（時間的說明）、local_of（每筆例行化驗的批號 → 當地取樣時間，含不能用的）。
    """
    c = _lab_cut(cut_tok)
    if c.get("split") is None:  # do_lab_cut 時就定好；舊的切批結果沒有時補算（同一個函式、同樣的結果）
        c["split"] = lb.time_split(c)
    split = c["split"]
    br = c["batch_rows"]
    local_of = {str(s): str(t) for s, t in zip(br["sample_id"], br["local_time"])}
    sampled = {str(s): pd.Timestamp(t) for s, t in zip(br["sample_id"], br["sample_time"])}
    ids = [str(s) for s in c["batch_ids"]]
    cut_at = None if split["split_time"] is None else pd.Timestamp(split["split_time"])
    # 建模用／驗證用照取樣時間判，和 time_split 同一個口徑（修正回合 F8）。y_available_at 現在等於取樣時間，之後可能改成「化驗值
    # 進 PI 的時間」；用它判，分割點前取樣、分割點後才進 PI 的批會被算成驗證用，兩邊就和 time_split 的清單對不上
    side = ["valid" if cut_at is not None and sampled[s] >= cut_at else "train" for s in ids]
    return {"ids": ids, "local": [local_of[s] for s in ids], "y": [float(v) for v in c["y"]], "side": side,
            "split": split, "tz": c["rule"]["timezone"], "clock": _clock(c), "local_of": local_of}


def spec_limits(q1: dict | None) -> tuple | None:
    """第①關選的化驗項目在資料管理宣告的規格上下限（選填）→ (下限或 None, 上限或 None)；沒有規格、示範資料回 None。"""
    if not q1 or q1.get("kind") == "demo":
        return None
    info = _snapshot_of(q1.get("source"))
    for decl in (((info or {}).get("mapping") or {}).get("lab") or {}).values():
        if decl.get("item") == q1.get("item"):
            lo, hi = decl.get("spec_low"), decl.get("spec_high")
            if lo is None and hi is None:
                return None
            return (None if lo is None else float(lo), None if hi is None else float(hi))
    return None


def spec_text(spec) -> str:
    lo, hi = spec
    if lo is not None and hi is not None:
        return f"規格 {lo:g}～{hi:g}"
    return f"規格下限 {lo:g}（沒有上限）" if lo is not None else f"規格上限 {hi:g}（沒有下限）"


def y_outlier_bounds(values, k: float = Y_BOUND_K):
    """化驗值明顯離群的界限：中位數 ± k × 1.4826 × MAD（k 倍的穩健標準差）——和資料檢查（batch_avm.quality.batch_quality_view
    的「化驗值界外」）同一個算法、同一個 k；有效值少於 5 筆回 None（樣本不足不假評，比照資料檢查）。回 (中位數, 容許的差)，
    |y − 中位數| > 容許的差就是離群。第⑥關一律只拿分割點以前（建模用）的批算（設計 §2.5、審查 A S7）。"""
    ref = np.asarray(values, dtype=float)
    ref = ref[np.isfinite(ref)]
    if ref.size < 5:
        return None
    med = float(np.median(ref))
    mad_s = 1.4826 * float(np.median(np.abs(ref - med)))
    return med, max(k * mad_s, 1e-12)


def valid_outliers(cut_tok) -> list:
    """驗證用的候選批裡化驗值明顯離群的批號，依時間（F1；R-27 第 1 點：只標示、不排除）。界限＝y_outlier_bounds(建模用的候選批的
    化驗值)，和資料檢查、依化驗值篩選同一個；有沒有規格都看；算不出界限（建模用少於 5 批）→ []。"""
    g = gold_candidates(cut_tok)
    bounds = y_outlier_bounds([v for v, side in zip(g["y"], g["side"]) if side == "train"])
    if bounds is None:
        return []
    med, thr = bounds
    return [s for s, v, side in zip(g["ids"], g["y"], g["side"]) if side == "valid" and abs(v - med) > thr]


def value_filter(cut_tok, spec) -> dict:
    """「依化驗值篩選」（設計 §2.5）：有規格時排除化驗值在規格外的批（只有一邊的規格就只看那一邊）；沒有規格時排除明顯離群的批，
    界限只用建模用的候選批算。只篩建模用的批；驗證用的批不排除，規格外的列在 spec_kept、明顯離群的列在 flagged（F1，R-27 第 1 點）。
    只回建議排除的批（按了只是幫忙排除，人確認後才算）。

    Returns:
        dict：kind（'spec'／'outlier'）、excluded（建模用的批號，依時間）、bounds（規格 (下限, 上限)，或離群的 (中位數, 容許的差)，
        或 None）、flagged（驗證用而明顯離群的批號，valid_outliers；算不出界限時 []）、spec_kept（有規格時驗證用而規格外的批號；
        沒有規格時 []）。
    """
    g = gold_candidates(cut_tok)
    flagged = valid_outliers(cut_tok)
    if spec is not None:
        lo, hi = spec
        out = [(s, side) for s, v, side in zip(g["ids"], g["y"], g["side"])
               if (lo is not None and v < lo) or (hi is not None and v > hi)]
        return {"kind": "spec", "excluded": [s for s, side in out if side == "train"], "bounds": tuple(spec),
                "flagged": flagged, "spec_kept": [s for s, side in out if side == "valid"]}
    bounds = y_outlier_bounds([v for v, side in zip(g["y"], g["side"]) if side == "train"])
    if bounds is None:
        return {"kind": "outlier", "excluded": [], "bounds": None, "flagged": flagged, "spec_kept": []}
    med, thr = bounds
    return {"kind": "outlier", "bounds": bounds, "flagged": flagged, "spec_kept": [],
            "excluded": [s for s, v, side in zip(g["ids"], g["y"], g["side"]) if side == "train" and abs(v - med) > thr]}


def filter_note(cut_tok, spec) -> str:
    """「依化驗值篩選」會做什麼（按之前就寫清楚）。F1（R-27 第 1 點）：只排除建模用的批。"""
    tail = "按了只是幫忙排除，要你按下方「已核對紀錄：確認合格基準」才算。"
    if spec is not None:
        return (f"有規格上下限（{spec_text(spec)}）：「依化驗值篩選」只排除建模用的批裡化驗值在規格外的批；驗證用的批不排除，規格外的"
                f"照樣拿來驗證，明顯離群的只在圖上標出。{tail}")
    return (f"沒有規格上下限：「依化驗值篩選」只排除建模用的批裡化驗值明顯離群的批，也就是離中位數超過 {Y_BOUND_K:g} 倍穩健標準差的批"
            "（穩健標準差＝1.4826 × MAD，MAD 是各批和中位數差多少的中位數；資料接近常態時，穩健標準差約等於標準差）。和資料檢查同一個"
            f"界限；界限只用建模用的批算，驗證用的化驗值不影響界限。驗證用的批不排除，明顯離群的只在圖上標出。{tail}")


def split_note(cut_tok) -> list:
    """第⑥關開頭的說明：怎麼帶入、分割點在哪裡、建模用與驗證用各幾批、驗證期的排除怎麼算（設計 §2.5；AF2 留給 AF4）。"""
    g = gold_candidates(cut_tok)
    sp = g["split"]
    tenths = f"{float(sp['valid_frac']) * 10:g}"
    if sp["split_time"] is None:
        head = (f"可用的批只有 {sp['n_candidates']} 批，依時間最後 {tenths} 成（暫定）留不出驗證批：全部當建模用，這一版不能驗證"
                "預測力。")
    else:
        head = (f"分割點：{bo.local_text(sp['split_time'], g['tz'])}{g['clock']}。依取樣時間排序，最後 {tenths} 成（暫定）留著驗證："
                f"在這之前取樣的 {sp['n_train_side']} 批是「建模用」、之後的 {sp['n_valid_side']} 批是「驗證用」。分割點在確認合格基準"
                "之前就定好，只看取樣時間、不看化驗值；之後依化驗值算的界限（依化驗值篩選、資料檢查的化驗值離群）與製程特徵的基準"
                "都只用建模用的批。")
    return [GOLD_INTRO, head, VALID_NOTE]


def gold_options(cut_tok, why=None) -> list:
    """「目前排除的批」下拉的選項：每個候選批一個（當地取樣時間、化驗值、建模用／驗證用）；排除了的批在最後寫排除原因，例如
    「（框選）」（修正回合 F10：原本只有在圖上滑過才看得到）。why＝排除的批 → 原因代碼（bw-gold-why）。"""
    g = gold_candidates(cut_tok)
    why = dict(why or {})
    return [{"label": f"{t}｜化驗值 {v:g}｜{SIDE_ZH[side]}"
                      + (f"（{GOLD_TAGS.get(why[s], GOLD_TAGS['manual'])}）" if s in why else ""), "value": s}
            for s, t, v, side in zip(g["ids"], g["local"], g["y"], g["side"])]


def gold_figure(cut_tok, excluded, why=None) -> go.Figure:
    """第⑥關的化驗值走勢圖（設計 §2.5）：每一點是一批的例行化驗值；合格基準、排除兩種顏色，驗證用而明顯離群的另加橘色空心菱形
    （F1）；分割點一條直線，左邊建模用、右邊驗證用；時間是當地時間；拖曳是框選（框到的點再按「排除框選的批」）。形狀一次放進版面
    （只有一條線），不隨批數變慢。"""
    g = gold_candidates(cut_tok)
    out, why = set(excluded or []), dict(why or {})
    fig = go.Figure()
    for name, color, symbol, keep in ((GOLD_NAME, _OK, "circle", False), ("排除", "#94a3b8", "x", True)):
        pick = [i for i, s in enumerate(g["ids"]) if (s in out) == keep]
        notes = [f"{SIDE_ZH[g['side'][i]]}｜" + (GOLD_REASONS.get(why.get(g["ids"][i]), GOLD_REASONS["manual"]) if keep
                                                  else "合格基準") for i in pick]
        fig.add_trace(go.Scatter(x=[g["local"][i] for i in pick], y=[g["y"][i] for i in pick], mode="markers", name=name,
                                 marker={"color": color, "symbol": symbol, "size": 8},
                                 customdata=[[g["ids"][i], n] for i, n in zip(pick, notes)],
                                 hovertemplate="%{x}<br>化驗值 %{y:.4g}<br>%{customdata[1]}<extra>%{fullData.name}</extra>"))
    flagged = [s for s in valid_outliers(cut_tok) if s not in out]   # F1（R-27 第 1 點）：只標示、沒有排除的驗證批
    if flagged:
        at = {s: i for i, s in enumerate(g["ids"])}
        fig.add_trace(go.Scatter(x=[g["local"][at[s]] for s in flagged], y=[g["y"][at[s]] for s in flagged], mode="markers",
                                 name=VALID_OUTLIER_NAME,
                                 marker={"color": "#d97706", "symbol": "diamond-open", "size": 14, "line": {"width": 2}},
                                 customdata=[[s, VALID_OUTLIER_HOVER] for s in flagged],
                                 hovertemplate="%{x}<br>化驗值 %{y:.4g}<br>%{customdata[1]}<extra>%{fullData.name}</extra>"))
    sp = g["split"]
    shapes: list = []
    notes_layout: list = []
    if sp["split_time"] is not None:
        x = bo.local_text(sp["split_time"], g["tz"])
        shapes.append({"type": "line", "xref": "x", "yref": "paper", "x0": x, "x1": x, "y0": 0, "y1": 1,
                       "line": {"color": _BAD, "dash": "dash", "width": 2}})
        # 標在圖裡的頂端（圖上方右側是工具列，滑鼠移上去時會蓋住；畫面走查發現）
        notes_layout += [{"xref": "x", "yref": "paper", "x": x, "y": 0.99, "yanchor": "top", "text": "← 建模用 ",
                          "xanchor": "right", "showarrow": False, "bgcolor": "rgba(255,255,255,0.75)"},
                         {"xref": "x", "yref": "paper", "x": x, "y": 0.99, "yanchor": "top", "text": " 驗證用 →",
                          "xanchor": "left", "showarrow": False, "bgcolor": "rgba(255,255,255,0.75)"}]
    else:
        notes_layout.append({"xref": "paper", "yref": "paper", "x": 0, "y": 0.99, "yanchor": "top", "showarrow": False,
                             "xanchor": "left", "text": "批數太少，沒有留驗證批（全部建模用）",
                             "bgcolor": "rgba(255,255,255,0.75)"})
    # F1：多一條「驗證用、化驗值明顯離群（只標示）」後圖例變長，原本放在圖下（y −0.2）時和橫軸標題疊在一起（1280 寬實測）。照第⑦關一對一圖
    # 的作法釘在整張圖的上緣（yref container、y 1、往下排）：上邊界 40 放得下一列圖例（約 29 像素）；折成兩列時 plotly 自己撐大上邊界
    fig.update_layout(height=340, margin={"l": 48, "r": 12, "t": 40, "b": 30}, shapes=shapes, annotations=notes_layout,
                      dragmode="select", legend={"orientation": "h", "x": 0, "yref": "container", "y": 1, "yanchor": "top"},
                      xaxis={"type": "date", "title": f"取樣時間{g['clock']}"}, yaxis={"title": "化驗值"},
                      uirevision=f"gold:{cut_tok}")
    return fig


def gold_draft_text(cut_tok, excluded) -> str:
    """還沒確認時的合格基準批數（建模用、驗證用各幾批；排除幾批）。建模用的批裡時窗和驗證批重疊（共用製程資料）的，確認時會
    拿掉（time_split 帶目前的 Gold 算，和確認時同一個函式）；確認前就寫出來，確認後的建模用批數才不會默默變少（修正回合 F14）。"""
    g = gold_candidates(cut_tok)
    out = set(excluded or [])
    kept = [side for s, side in zip(g["ids"], g["side"]) if s not in out]
    gone = [side for s, side in zip(g["ids"], g["side"]) if s in out]
    head = (f"目前{GOLD_NAME}{len(kept)} 批：建模用 {kept.count('train')} 批、驗證用 {kept.count('valid')} 批；"
            f"排除 {len(gone)} 批" + (f"（建模用 {gone.count('train')}、驗證用 {gone.count('valid')}）" if gone else ""))
    sp = lb.time_split(_CUT[cut_tok], gold=[s for s in g["ids"] if s not in out])
    if sp["train_dropped_shared_ids"]:
        head += (f"。建模用裡有 {len(sp['train_dropped_shared_ids'])} 批的時窗和驗證批重疊（共用製程資料），確認時會拿掉、"
                 f"不用於建模，實際建模用 {len(sp['train_ids'])} 批")
    return head + "。這還不是確認：要按下方「已核對紀錄：確認合格基準」才算。"


def gold_edit(action: str, cut_tok, selected, excluded, why, reviewed, q1) -> tuple:
    """第⑥關改排除清單（排除框選的批、排除框選的批（化驗錯誤）、加回框選的批、依化驗值篩選、排除曲線不平穩的批）→ (排除的批, 原因,
    訊息)。只改排除清單，不會替人確認。F1（R-27 第 1 點）：「依化驗值篩選」只排除建模用的批；「排除框選的批（化驗錯誤）」把框到的批
    排除、原因記成化驗錯誤（已排除的也改記）。

    Raises:
        ValueError、CacheMiss：沒有框選、資料檢查不是這次切批的、找不到切批結果（白話）。
    """
    g = gold_candidates(cut_tok)
    order = {s: i for i, s in enumerate(g["ids"])}
    out = {s for s in (excluded or []) if s in order}
    reasons = {s: r for s, r in (why or {}).items() if s in out}
    if action in ("bw-gold-box-out", "bw-gold-box-in", "bw-gold-lab-error"):
        picked = []
        for p in (selected or {}).get("points") or []:
            cd = p.get("customdata")
            sid = cd[0] if isinstance(cd, (list, tuple)) and cd else cd
            if isinstance(sid, str) and sid in order and sid not in picked:
                picked.append(sid)
        if not picked:
            raise ValueError("請先在圖上框選要排除（或加回）的批：在化驗值走勢圖上拖曳框出那幾個點。")
        if action == "bw-gold-box-out":
            new = [s for s in picked if s not in out]
            for s in new:
                out.add(s)
                reasons[s] = "box"
            text = f"已排除 {len(new)} 批（框選）" + (f"；另有 {len(picked) - len(new)} 批本來就已排除" if len(new) < len(picked) else "")
        elif action == "bw-gold-lab-error":   # F1（R-27 第 1 點）：人確認是化驗錯誤才排除；已排除的改記成化驗錯誤
            new = [s for s in picked if s not in out]
            relabel = [s for s in picked if s in out and reasons.get(s) != "lab_error"]
            for s in picked:
                out.add(s)
                reasons[s] = "lab_error"
            text = (LAB_ERROR_DONE.format(n=len(new)) + (LAB_ERROR_RELABEL.format(j=len(relabel)) if relabel else "")
                    + LAB_ERROR_BASIS)
        else:
            back = [s for s in picked if s in out]
            for s in back:
                out.discard(s)
                reasons.pop(s, None)
            text = f"已加回 {len(back)} 批" + (f"；另有 {len(picked) - len(back)} 批本來就是合格基準" if len(back) < len(picked) else "")
    elif action == "bw-gold-filter":
        res = value_filter(cut_tok, spec_limits(q1))
        new = [s for s in res["excluded"] if s not in out]
        for s in new:
            out.add(s)
            reasons[s] = res["kind"]
        found, already = len(res["excluded"]), len(res["excluded"]) - len(new)
        if res["kind"] == "spec":
            text = f"依化驗值篩選（{spec_text(res['bounds'])}）：建模用的批裡化驗值在規格外的有 {found} 批"
        elif res["bounds"] is None:
            text = "依化驗值篩選：建模用的批少於 5 批，算不出明顯離群的界限（界限只用建模用的批算），這次沒有排除"
        else:
            med, thr = res["bounds"]
            text = (f"依化驗值篩選（沒有規格上下限，看明顯離群：中位數 {med:.4g} ± {thr:.4g}，界限只用建模用的批算）："
                    f"建模用的批裡明顯離群的有 {found} 批")
        if found:
            text += f"，這次新排除 {len(new)} 批" + (f"（另 {already} 批本來就已排除）" if already else "")
        # F1（R-27 第 1 點）：驗證用的批不排除——規格外的、明顯離群的各寫一句（扣掉已經排除的批；列日期，同一批兩句同一個日期）
        kept_spec = [s for s in res["spec_kept"] if s not in out]
        kept_flag = [s for s in res["flagged"] if s not in out]
        parts = ([FILTER_VALID_SPEC.format(s=len(kept_spec), times=_times(kept_spec, g["local_of"]))] if kept_spec else []) + (
            [FILTER_VALID_FLAG.format(k=len(kept_flag), times=_times(kept_flag, g["local_of"]))] if kept_flag else [])
        if parts:
            text += FILTER_VALID_HEAD + "，".join(parts)
        text += "。這只是幫忙排除，要按下方「已核對紀錄：確認合格基準」才算"
    elif action == "bw-apply-auto":
        if not reviewed or reviewed.get("cut") != cut_tok:
            raise ValueError("請先按「檢查資料」（要檢查目前這次切批的資料），再排除曲線不平穩的批。")
        new = [s for s in reviewed.get("unstable") or [] if s in order and s not in out]
        for s in new:
            out.add(s)
            reasons[s] = "unstable"
        text = f"已排除曲線不平穩的 {len(new)} 批"
    else:
        raise ValueError(f"不認得的動作：{action}")
    ordered = sorted(out, key=order.__getitem__)
    return ordered, {s: reasons.get(s, "manual") for s in ordered}, text + "。"


def _mark(flag) -> str:
    return "—" if flag is None else ("⚠" if flag else "✓")


DQ_COLUMNS = (("time", "取樣時間"), ("side", "建模用／驗證用"), ("y", "化驗值"), ("n", "製程資料筆數"), ("length", "批長異常"),
              ("feature", "製程特徵異常"), ("y_outlier", "化驗值離群"), ("y_stuck", "化驗值卡值"), ("steady", "曲線平穩"))


def _stuck_by_side(y, side) -> list:
    """化驗值卡值在分割點切開算（修正回合 F1；設計 §2.5：之後所有依化驗值算的東西只用分割點以前的批）：建模用、驗證用各自看
    自己那一串的時間順序，另一邊的批當成沒有化驗值、斷開連續段——跨過分割點連在一起算時，只改驗證批的化驗值，建模用那幾批的
    旗標就會跟著變。算法和資料檢查的「化驗值卡值」相同（batch_avm.quality._y_stuck_flags，連續 Y_STUCK_RUN 批以上完全相同）。"""
    y = np.asarray(y, dtype=float)
    present = np.isfinite(y)
    out = [False] * len(y)
    for which in SIDE_ZH:
        mine = np.array([s == which for s in side], dtype=bool)
        for i, flag in enumerate(_y_stuck_flags(y, present & mine, Y_STUCK_RUN)):
            if mine[i]:
                out[i] = flag
    return out


def data_check(cut_tok, stats) -> dict:
    """第⑥關的資料檢查（設計 §2.5：沿用舊精靈的資料檢查——製程特徵異常、批長異常、化驗值界外與卡值——加上自動平穩檢查）。
    製程特徵異常的基準（batch_quality_view 的 golden_batches）與化驗值離群的界限都只用建模用的候選批（設計 §2.5：之後所有依
    化驗值算的東西只用分割點以前的批）；化驗值卡值在分割點切開，建模用、驗證用各自看自己那一串的時間順序（_stuck_by_side）。
    自動平穩檢查判得出的批裡超過 UNSTABLE_MAX_FRAC 被判不平穩時，當成判斷方法不適用這種批（表格寫「不適用」、不給一鍵排除；
    修正回合 F12）。只檢查、不改排除清單。

    Returns:
        dict：rows（表格每批一列）、summary（batch_quality_view 的 summary）、bounds、n_train、reviewed（存進 bw-reviewed：cut、
        unstable〔曲線不平穩的批號〕、unjudged〔有缺值或太短、自動判斷不了的批號 → 原因〕、suggested、excluded、
        auto_applicable〔自動平穩檢查適不適用這種批〕）。
    """
    c = _lab_cut(cut_tok)
    g = gold_candidates(cut_tok)
    if not g["ids"]:
        raise ValueError(ZERO_CUT_TEXT.format(mark=""))
    train = [i for i, side in enumerate(g["side"]) if side == "train"]
    cols = list(c["x_columns"])
    view = batch_quality_view(c["X"], c["y"], c["spans"], cols, golden_batches=train,
                              stats=tuple(stats or ("mean", "std")), trim_frac=float(c["rule"]["trim_frac"]))
    bounds = y_outlier_bounds([g["y"][i] for i in train])
    outlier = [None if bounds is None else bool(abs(v - bounds[0]) > bounds[1]) for v in g["y"]]
    stuck = _stuck_by_side(c["y"], g["side"])
    sug = suggest_stable_batches(cut_tok, list(range(len(g["ids"]))), cols, 0.0)
    unstable = [g["ids"][i] for i in sug["unstable"]]
    unjudged = {g["ids"][i]: why for i, why in sug["unjudged"].items()}
    judged = len(sug["suggested"]) + len(unstable)
    applicable = not (judged and len(unstable) > UNSTABLE_MAX_FRAC * judged)
    shaky = set(unstable)
    rows = []
    for i, b in enumerate(view["per_batch"]):
        sid = g["ids"][i]
        steady = "無法判斷" if sid in unjudged else ("不適用" if not applicable else ("不平穩" if sid in shaky else "平穩"))
        rows.append({"time": g["local"][i], "side": SIDE_ZH[g["side"][i]], "y": format(g["y"][i], "g"), "n": int(b["n"]),
                     "length": _mark(b["n_out_of_family"]), "feature": _mark(b["dqi_x_over"]),
                     "y_outlier": _mark(outlier[i]), "y_stuck": _mark(stuck[i]), "steady": steady})
    reviewed = {"cut": cut_tok, "unstable": unstable, "unjudged": unjudged, "suggested": [g["ids"][i] for i in sug["suggested"]],
                "excluded": {g["ids"][i]: why for i, why in sug["excluded"].items()}, "auto_applicable": applicable}
    return {"rows": rows, "summary": view["summary"], "bounds": bounds, "n_train": len(train), "reviewed": reviewed}


def data_check_view(res: dict) -> html.Div:
    """資料檢查的結果（白話；不出現 DQI、golden、X* 這類字）。"""
    s, n_train, n = res["summary"], res["n_train"], len(res["rows"])
    lines = [f"共 {n} 批（建模用 {n_train}、驗證用 {n - n_train}）。✓＝沒問題、⚠＝要留意、—＝這一項沒算。"]
    lines.append(f"製程特徵異常：這一批的每批特徵和建模用的批差很多就標 ⚠（基準只用建模用的 {n_train} 批）。"
                 if s["dqi_available"] else "製程特徵異常：沒算（建模用的批少於 4 批，或沒有可用的特徵；樣本不足不假評）。")
    if s["x_star_dropped_columns"]:
        lines.append("這些特徵在某些批算不出來（例如變異係數遇到平均接近 0），製程特徵異常先不看它們："
                     + "、".join(indicator_title(col.split("__", 1)[0], col.split("__", 1)[-1], {})
                                for col in s["x_star_dropped_columns"]) + "。")
    lines.append("批長異常：這一批的製程資料列數和多數批差很多。")
    if res["bounds"] is None:
        lines.append("化驗值離群：建模用的批少於 5 批，算不出界限，沒有評。")
    else:
        med, thr = res["bounds"]
        lines.append(f"化驗值離群：中位數 {med:.4g} ± {thr:.4g}，超出就標 ⚠（離中位數超過 {Y_BOUND_K:g} 倍穩健標準差；穩健標準差＝"
                     "1.4826 × MAD，資料接近常態時約等於標準差；界限只用建模用的批算）。")
        lines.append(DQ_VALID_OUTLIER)   # F1（R-27 第 1 點）：驗證用的批的 ⚠ 只是提醒
    lines.append(f"化驗值卡值：連續 {Y_STUCK_RUN} 批以上的化驗值完全相同就標 ⚠（可能是儀器或紀錄卡住；建模用、驗證用分開數，"
                 "不跨過分割點）。")
    table = dash_table.DataTable(
        data=res["rows"], columns=[{"name": label, "id": key} for key, label in DQ_COLUMNS], page_size=20,
        sort_action="native", style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "whiteSpace": "normal", "height": "auto", "fontSize": "12px", "minWidth": "56px"})
    return html.Div([*[html.P(t, className="pg-help", style={"margin": "4px 0"}) for t in lines], table])


def _times(ids: list, local_of: dict, limit: int = 20) -> str:
    shown = "、".join(local_of.get(s, s) for s in ids[:limit])
    return shown + (f" 等 {len(ids)} 批" if len(ids) > limit else "")


def unstable_hint(cut_tok, reviewed: dict) -> list:
    """自動平穩檢查改成提示（設計 §2.5）：「以下 N 批曲線不平穩，要不要排除？」，按了才排除；有缺值或太短的另列，不說成不平穩。
    被判不平穩的批太多（超過 UNSTABLE_MAX_FRAC）時，改寫自動判斷不適用這種批、請看曲線自己決定，不給一鍵排除（修正回合 F12）。"""
    local_of = gold_candidates(cut_tok)["local_of"]
    un, uj = list(reviewed.get("unstable") or []), list((reviewed.get("unjudged") or {}))
    if un and reviewed.get("auto_applicable") is False:
        spans = _CUT[cut_tok]["spans"]
        rows = int(np.median([e - s for s, e in spans])) if spans else 0
        judged = len(un) + len(reviewed.get("suggested") or [])
        lines = [f"自動判斷不適用這種批：判得出的 {judged} 批裡有 {len(un)} 批被判曲線不平穩（超過 {UNSTABLE_MAX_FRAC:.0%}；這次每批"
                 f"約 {rows} 筆製程資料），多半是判斷方法不適合這種批（例如每批只有幾十筆資料），不是這些批真的都不正常，所以這次"
                 "不提供一鍵排除。請看第④關的疊圖或第②關的走勢自己決定；要排除的批，在上面的化驗值走勢圖框選排除。"]
    elif un:
        lines = [f"以下 {len(un)} 批曲線不平穩，要不要排除？取樣時間：{_times(un, local_of)}。按「排除這幾批（曲線不平穩）」才會"
                 "排除；要先看曲線，可回第④關的疊圖或第②關的走勢。"]
    else:
        lines = ["曲線平穩檢查：沒有找到曲線不平穩的批。"]
    if uj:
        lines.append(f"另有 {len(uj)} 批有缺值或太短，自動判斷不了是否平穩，不列入：{_times(uj, local_of)}。")
    return lines


def confirm_gold(cut_tok, excluded, why, basis, by, reviewed) -> dict:
    """確認合格基準（設計 §2.5）：Gold＝候選批扣掉排除的；照分割點分成建模用、驗證用（time_split 帶 Gold；分割點不變）。確認依據
    與確認人都必填（自動檢查不代替品質放行）；要先做過這次切批的資料檢查。回存進 bw-gold 的確認結果（JSON 安全）：cut、gold、
    excluded（批號 → 原因）、basis、by、split（time_split 的結果）、fingerprint（W3a §4.8；和 Gold 確認一起留著，AF6 比對）。

    Raises:
        ValueError、CacheMiss：沒做資料檢查、沒填依據或確認人、驗證用的批的排除原因是依化驗值篩選（F1，R-27 第 1 點）、建模用的
        合格批不到 2 批、找不到切批結果（白話）。
    """
    c = _lab_cut(cut_tok)
    if not reviewed or reviewed.get("cut") != cut_tok:
        raise ValueError("請先按「檢查資料」（要檢查目前這次切批的資料），再確認合格基準。")
    basis, by = str(basis or "").strip(), str(by or "").strip()
    if not basis:
        raise ValueError("請填確認依據（紀錄編號，或核對了哪些檢驗、放行紀錄）：自動檢查不代替品質放行。")
    if not by:
        raise ValueError("請填確認人（姓名或工號）。")
    ids = [str(s) for s in c["batch_ids"]]
    drop = set(excluded or [])
    g = gold_candidates(cut_tok)
    side = dict(zip(g["ids"], g["side"]))
    bad = [s for s in ids if s in drop and side.get(s) == "valid" and (why or {}).get(s) in ("spec", "outlier")]
    if bad:   # F1（R-27 第 1 點）：照送回的原因再擋一次——擋的是 F1 之前開的舊分頁留下的 spec／outlier（「依化驗值篩選」已不會
        #       替驗證用的批記這兩種）；框選、人工排除的規格外或明顯離群批另在確認結果提醒（gold_result，VALID_BOX_OUTLIER_TEXT）
        raise ValueError(CONFIRM_VALID_BY_VALUE_TEXT.format(times=_times(bad, g["local_of"])))
    gold = [s for s in ids if s not in drop]
    split = lb.time_split(c, gold=gold)
    if len(split["train_ids"]) < 2:
        raise ValueError(f"建模用的合格批只有 {len(split['train_ids'])} 批，至少 2 批才建得了模型：請少排除一些，或回第②關多框一段"
                         "穩定生產的期間。")
    return {"cut": cut_tok, "gold": gold, "excluded": {s: (why or {}).get(s, "manual") for s in ids if s in drop},
            "basis": basis, "by": by, "split": split, "fingerprint": split["fingerprint"]}


def gold_result(cut_tok, gold, spec=None) -> list:
    """確認後顯示（設計 §2.5）：Gold N 批 → 建模用、驗證用各幾批與時間範圍；驗證批的段在建模資料裡有沒有；驗證期人工排除
    （框選 a 批、Gold b 批，照 time_split 的清單）；與驗證批共用製程資料、未用於建模的批；批數提醒。回 (文字, 語氣) 的清單。
    F1：驗證用而明顯離群、沒排除的批照算（VALID_KEPT_TEXT）；驗證用而化驗值在規格外（有規格時）或明顯離群、卻用框選或人工排除排掉
    的批，橘色提醒（VALID_BOX_OUTLIER_TEXT）。spec＝spec_limits(q1) 的結果，沒傳＝沒有規格。"""
    g = gold_candidates(cut_tok)
    if not gold or gold.get("cut") != cut_tok:
        return [("還沒確認合格基準：檢查資料、填確認依據與確認人後，按「已核對紀錄：確認合格基準」。確認後這裡會寫建模用、驗證用"
                 "各幾批。", "info")]
    sp, local_of = gold["split"], g["local_of"]
    train, valid = sp["train_ids"], sp["valid_ids"]

    def span(side, ids):
        return f"{SIDE_ZH[side]} {local_of[ids[0]]} ～ {local_of[ids[-1]]}" if ids else ""
    # 時間範圍與時鐘的說明放在同一對括號裡（修正回合 F14：原本「（…）（當地時間）」括號連用、沒有驗證批時寫「（—）」）
    when = "、".join(t for t in (span("train", train), span("valid", valid)) if t)
    out = [(f"✓ 已確認合格基準：Gold {len(gold['gold'])} 批 → 建模用 {len(train)} 批、驗證用 {len(valid)} 批（{when}；"
            f"{g['clock'].strip('（）')}）。確認人 {gold['by']}；確認依據：{str(gold['basis']).rstrip('。')}。", "ok")]
    box, manual = sp["valid_side_box_excluded_ids"], sp["valid_side_excluded_ids"]
    text = f"驗證期人工排除 {len(box) + len(manual)} 批（框選 {len(box)} 批、Gold {len(manual)} 批）"
    if box or manual:
        text += ("：框選＝第②關框掉、或落在兩段建模區間之間而不能用的驗證期例行批" + (f"（{_times(box, local_of)}）" if box else "")
                 + "；Gold＝這一關排除的驗證用的批" + (f"（{_times(manual, local_of)}）" if manual else "")
                 + "。驗證期排除越多，驗證越不公正")
    out.append((text + "。", "info"))
    flag = valid_outliers(cut_tok)   # F1（R-27 第 1 點）
    kept = [s for s in flag if s in set(valid)]
    if kept:
        out.append((VALID_KEPT_TEXT.format(k=len(kept), times=_times(kept, local_of)), "info"))
    spec_out = value_filter(cut_tok, spec)["spec_kept"] if spec is not None else []
    unusual = [s for s in g["ids"] if s in set(flag) | set(spec_out)]
    boxed = [s for s in unusual if (gold.get("excluded") or {}).get(s) in ("box", "manual")]
    if boxed:   # 人看著化驗值走勢圖把規格外或明顯離群的驗證批框掉，正是「依化驗值排除」的手動版（不硬擋，§12 第 3 題選 (a)）
        out.append((VALID_BOX_OUTLIER_TEXT.format(k=len(boxed), what=VALID_UNUSUAL_WHAT["spec" if spec is not None else "outlier"],
                                                  times=_times(boxed, local_of)), "warning"))
    if sp["train_dropped_shared_ids"]:
        out.append((f"與驗證批共用製程資料，未用於建模：{_times(sp['train_dropped_shared_ids'], local_of)}"
                    f"（{len(sp['train_dropped_shared_ids'])} 批；時窗和驗證批重疊，同一列資料不能同時在建模和驗證兩邊）。", "info"))
    c = _CUT[cut_tok]
    br = c["batch_rows"]
    seg = {str(s): (None if pd.isna(k) else int(k)) for s, k in zip(br["sample_id"], br["interval"])}
    if valid and (c.get("intervals") or {}).get("modeling"):
        only = set(sp["valid_only_intervals"])
        used = sorted({int(k) for k in (seg.get(s) for s in valid) if k is not None})
        out.append(("驗證批來自：" + "、".join(f"建模區間 {k + 1}（建模資料裡{'沒有' if k in only else '有'}）" for k in used) + "。",
                    "info"))
        if used and set(used) <= only:
            out.append(("這一段的操作條件在建模資料裡沒出現過，成績差是正常的，代表模型不能外推到新的操作條件。", "warning"))
    elif valid:
        out.append(("驗證批和建模批在同一段（第②關沒有框建模區間，整份資料算一段）。", "info"))
    need = max(DEFAULT.cv_plus_min_obs, DEFAULT.g1_min_golden)
    if len(train) < need:
        out.append((f"建模用只有 {len(train)} 批：可信範圍與化驗值偏移檢查需要至少 {need} 批。", "warning"))
    if len(valid) < DEFAULT.batch_valid_min:
        out.append((f"驗證用只有 {len(valid)} 批：驗證批太少，無法判斷預測力（至少 {DEFAULT.batch_valid_min} 批）。", "warning"))
    if len(gold["gold"]) < GOLD_SUGGEST_MIN:
        about = "；每天一批時約 2 個月的運轉" if float(c["rule"]["cadence_minutes"]) == 1440.0 else ""
        out.append((f"合格基準只有 {len(gold['gold'])} 批：建議至少 {GOLD_SUGGEST_MIN} 批（暫定{about}）。", "warning"))
    return out


def _gold_training_rows(c: dict, cut_tok, gold) -> tuple:
    """以化驗切批的模型只用第⑥關確認的、分割點以前的 Gold 批建（設計 §2.5、§2.7）：從確認結果的 Gold 重算 time_split（不信瀏覽器
    送回來的清單），指紋要和確認時相同。回 (建模批在 spans 的位置, split)。

    Raises:
        ValueError: 沒有確認、確認的是別次切批、指紋不同、建模用不到 2 批（白話，都寫「第⑥關」）。
    """
    if not gold:
        raise ValueError(GOLD_MISSING)
    if gold.get("cut") != cut_tok or not str(gold.get("basis") or "").strip() or not str(gold.get("by") or "").strip():
        raise ValueError(GOLD_STALE)
    split = lb.time_split(c, gold=list(gold.get("gold") or []))
    if split["fingerprint"] != gold.get("fingerprint"):
        raise ValueError(GOLD_STALE)
    where = {str(s): i for i, s in enumerate(c["batch_ids"])}
    rows = [where[s] for s in split["train_ids"]]
    if len(rows) < 2:
        raise ValueError(f"第⑥關確認的建模用合格批只有 {len(rows)} 批，至少 2 批才建得了模型。")
    return rows, split


def _done_job(job_tok, cut_tok) -> dict:
    """第⑤關的轉換結果（要算完、而且是這次切批的）。找不到、沒算完或不是這次切批的都白話擋下。"""
    j = _JOBS.get(job_tok)
    if not j and job_tok is not None:  # 有 token 卻找不到：可能還沒算，或被擠掉了（設計 §2.11；AF3 擇定 e）
        raise ValueError(JOB_MISSING)
    if not j or not j.get("done") or j.get("error"):
        raise ValueError("請先完成 ⑤ 轉換計算")
    if j.get("cut_tok") != cut_tok:
        raise ValueError("轉換資料來源 source 與目前切批不一致，請重新轉換")
    return j


def fit_from_job(job_tok: int, cut_tok: int, golden_batches: list, *, stable_batches=None,
                 qualified_batches=None, review_note: str = "", gold=None, features=None, model: dict | None = None) -> int:
    """⑦ 建模：X*（⑤ 轉換結果）取 golden 批列 × 有限 y → fit，回 model token。

    以化驗切批（AF4，設計 §2.5、§2.7）：只用 ``gold``（第⑥關的確認結果）裡分割點以前的 Gold 批建（golden_batches、
    stable_batches、qualified_batches、review_note 不用）；模型的設定多記 gold（確認人、依據、指紋）。固定時長切批（簡易設定）
    照舊，``gold`` 預設 None、呼叫方式與存下來的設定都不變。``features``（AF5a）：只用這幾個指標（第⑦關最後評分的那一組，
    由 ``adopted_features`` 核對；照第⑤關的欄序）；None＝第⑤關算的全部指標（簡易設定與舊的呼叫方式）。AF6（W3b §3.5）：以化驗
    切批時可信範圍與殘差的基準依時間分塊（``cv_fold_mode="time_block"``），selection／review 照建模用的批與全部 Gold 記（兩者
    一致），模型的設定另記 ``cut_tok``（第⑧關核對用）。``model``（F2）：第⑦關採用成分迴歸／係數縮小時的 ``selection.model``（``{"kind",
    "value", "grid"}``），經 ``fs.model_factory`` 建同一種模型（點預測與可信範圍每一折）；None＝照建模用的批數與指標數選（原本的行為）。
    只有以化驗切批的模型能指定；用指定的做法建不起來時改丟白話的 ``FIT_TUNED_FAILED``（原始錯誤在 ``__cause__``）。

    Raises:
        ValueError: 轉換未完成、或 golden 批中有限 y 不足 2；以化驗切批而沒有第⑥關的確認（或確認不是這次切批的）；
            features 是空的或有第⑤關沒算的指標。
    """
    j = _done_job(job_tok, cut_tok)
    c = _CUT[cut_tok]
    xs = j["xs"]
    feat_cols = j["xs_cols"]
    if features is not None:
        want = {str(f) for f in features}
        feat_cols = [col for col in j["xs_cols"] if col in want]
        if not feat_cols or len(feat_cols) != len(want):
            raise ValueError("建模用的指標是空的，或有指標不在第⑤關算的每批特徵裡：請回第⑦關重新評分。")
    lab = c.get("cut_kind") == "lab"
    if model is not None and not lab:
        raise ValueError("只有以化驗切批的模型能指定模型種類。")
    if lab:  # 只用分割點以前的 Gold 批（設計 §2.5、§2.7）；確認依據與確認人在第⑥關就已必填
        rows, split = _gold_training_rows(c, cut_tok, gold)
        where = {str(s): i for i, s in enumerate(c["batch_ids"])}
        gold_idx = sorted(where[s] for s in gold["gold"])
        # AF6（W3b §1.3 第 14 點；交接 AF4）：selection 與 review 要一致（保存時會寫進存檔）——選了的批＝建模用的批，穩定與合格＝
        # 全部 Gold；驗證用的 Gold 只剩「沒選」一個原因
        review = golden_eligibility(rows, gold_idx, gold_idx, c["y"])
        review_note = str(gold["basis"])
    else:
        review = golden_eligibility(golden_batches, stable_batches, qualified_batches, c["y"])
        rows = review["eligible"]
        if len(rows) < 2 or not review_note.strip():
            raise ValueError("請分別確認至少兩批的穩態及品質合格，並填寫確認依據；未知不視為合格")
    Xg = xs[feat_cols].to_numpy(dtype=float)[rows]
    yg = c["y"][rows]
    ok = np.isfinite(yg)
    if int(ok.sum()) < 2:
        raise ValueError(f"golden 批有限 y 僅 {int(ok.sum())} 筆（<2），無法建映射模型")
    if lab:  # AF6（W3b §3.5 第 1 點；設計 §2.7）：可信範圍與殘差的基準依時間分塊；固定時長那支照舊交錯（簡易設定逐位不變）
        try:  # F2：採用成分迴歸／係數縮小時建同一種模型；保險——第⑦關擋掉沒比過的值，正常走不到 except（cv_plus_folds 改過時才可能）
            m = fit_batch_model(Xg[ok], yg[ok], columns=feat_cols, cv_fold_mode="time_block",
                                make=fs.model_factory(model) if model is not None else None)
        except ValueError as e:
            if model is None:
                raise
            raise ValueError(FIT_TUNED_FAILED) from e
    else:
        m = fit_batch_model(Xg[ok], yg[ok], columns=feat_cols)
    tok = next(_token)
    _MODELS[tok] = (m, feat_cols, Xg[ok], yg[ok])  # 存 golden (X*, y) 供殘差/G1 監控
    training_end = max(c["timestamps"].iloc[c["spans"][i][1] - 1] for i in rows)
    available_end = max(pd.Timestamp(c["y_available_at"][i]) for i in rows)
    # AF6 修正回合 F16：整份批清單只算一次再取建模用的那幾列（原本每一批重算一次整份，O(n²)：兩年規模約 10 秒）；內容逐值相同
    review_rows = batch_review_rows(cut_tok, j['transform']['trim_pct'])
    _MODEL_META[tok] = {"transform": j["transform"].copy(), "review": review, "review_note": review_note.strip(),
                        "training_end": max(training_end, available_end).isoformat(),
                        "baseline": [review_rows[i] for i in rows],
                        "source_window": c.get('source_window', [None, None]),
                        "selection": {"selected": list(golden_batches), "stable": list(stable_batches or []),
                                      "qualified": list(qualified_batches or [])}}
    if lab:  # 第⑥關一次確認「穩定生產、品質合格」（Gold）；只有以化驗切批的模型才多這些鍵，簡易設定存的設定不變
        _MODEL_META[tok]["selection"] = {"selected": list(rows), "stable": list(gold_idx), "qualified": list(gold_idx)}
        _MODEL_META[tok]["gold"] = {"basis": str(gold["basis"]), "by": str(gold["by"]), "gold": list(gold["gold"]),
                                    "excluded": dict(gold.get("excluded") or {}), "split": split,
                                    "fingerprint": split["fingerprint"], "train_rows": list(rows)}
        _MODEL_META[tok]["cut_tok"] = cut_tok  # AF6：第⑧關核對模型是用這次切批建的（不寫進報告，batch_analysis 濾掉）
    return tok


# ---------- 第⑦關：挑特徵（2026-11 AF5a 最小版、AF5b 完整版；設計 §2.6） ----------
# 只用建模用的批（第⑥關確認的合格基準裡、分割點以前、扣掉和驗證批共用製程資料的；伺服器從確認結果重算，不信瀏覽器）：前處理（含
# 疑似重複）、參數與化驗值的關係表（「前後期同向」與最強的指標 vs 完全無關時的 T0）、各組的成績（全部、PCA 代表參數、逐步迴歸、F2 的
# 成分迴歸與係數縮小、匯入候選清單後的「候選清單的…」五組、專家；
# 依時間 5 塊＋兩個基準、交錯切、依月份分組；資料驅動的兩組每一輪只看其他塊重挑）、穩定度與推薦。計算在 batch_avm.feature_select；
# 這裡只切出建模用的那幾列、放背景執行緒算、畫成白話。驗證用的批（分割點以後）的化驗值與製程資料都不進這一關。「建立模型」先留在
# 這一關（主代理擇定；設計把建模搬到第⑧關是 AF6），用「採用哪一組建模」選的那一組。
# F2（§3.5 第 4 點）：系統算的組多兩組、可以匯入候選清單；「從任一組出發」對成分迴歸、係數縮小不成立（出發點不另列它們）
SELECT_INTRO = ("只用建模用的批（第⑥關確認的合格基準裡、分割點以前的批；和驗證批共用製程資料的除外）：先看每個指標和化驗值的關係，"
                "再看系統算的幾組（全部、PCA 代表參數、逐步迴歸、成分迴歸、係數縮小；匯入候選清單後另有「候選清單的…」那幾組）和你調"
                "的那一組依時間考出來的成績與推薦；可以選一組帶入當起點再勾選、按「重新評分」（成分迴歸、係數縮小用的指標和「全部」"
                "相同，候選清單的那兩組也和「候選清單的全部」相同，所以出發點裡不另列）；最後選一組建立模型。驗證用的批（分割點以後）"
                "這一關完全不看，留給之後的驗證。")
SELECT_PROMPT = "請按「計算關係表與成績」。"
FIT_PROMPT = "請先按「計算關係表與成績」看過成績，再選一組、按「建立模型」。"
# AF5a 修正回合 F11：按了「計算關係表與成績」或「重新評分」之後，模型清掉（bw-select 的失效鏈），建模區改寫下一步；重新評分後不再
# 叫人按「計算關係表與成績」（原本一律寫 FIT_PROMPT）。AF5b：建模用「採用哪一組建模」選的那一組
# AF5b 修正回合 1b 第 3 點：和 default_group 一致。它只在「全部」也沒有指標時回 None：算完時前處理後第一個指標一定是代表，「全部」一定
# 有指標；算不完（例如每個指標都幾乎不變）時輪詢不改預設、狀態列寫原因。所以這句不必寫那種情況
FIT_AFTER_TABLE = "看過成績後，在「採用哪一組建模」選一組（預設推薦的那一組；沒有推薦時是「全部」），再按「建立模型」。"
# AF5b 修正回合 F6 跟著改（說明照實）：你剛評的那一組不列入推薦、又有推薦的組時，預設改成推薦的那一組（default_group）
FIT_RESCORED = ("成績改了：看過新的成績，在「採用哪一組建模」選一組（預設你剛評的那一組；它不列入推薦、又有推薦的組時，預設推薦的那一組），"
                "再按「建立模型」。")
# AF5b（AF5a 留下的小字）：建模用的批太少、算不出成績時，不能寫「看過成績後…」
FIT_NO_SCORES = "這次算不出成績（建模用的批太少，見上面的說明）：仍可以按「建立模型」，用下面選的那一組指標建模。"
EXPERT_HELP = ("預設從「全部」出發（匯入候選清單時，還沒評過你調的那一組就改從「候選清單的全部」出發）：取消勾選不要的、或勾回來，"
               "也可以選一組帶入當起點，再按「重新評分」，用同一套方法重算成績、和上面幾組並列（上面的關係表不會變：它只跟建模用的批"
               "有關）。")
# F2（試點回報 R-30 第 3 點；§3.5 第 6 點）：專家組可以匯入候選清單。每一句只在它成立的條件下畫（scores_view、_bw_sel_import）
CAND_LABEL = "候選清單（每行一個點位）："
CAND_PLACEHOLDER = "例如：\nP01\nP02\nP05"          # 一般的例子（1.0 版用了正式區報告裡的代號，B 建議修 14）
CAND_BUTTON = "匯入候選清單並評分"
CAND_HELP = ("現場先給一份可能和化驗值有關的點位時用（例如 15～20 個）：每行貼一個點位名稱，要和第③關列的參數名稱一樣；從 Excel 複製"
             "一欄就可以，同一行 Tab 後面的字（例如描述）不看。按「匯入候選清單並評分」後，這些點位在第⑤關算的指標（和上面「全部」"
             "同一個規則：拿掉幾乎不變的，幾乎一模一樣的只留一個）就是候選清單：系統用和上面同一套的挑法，只在清單裡另外挑一次，列出"
             "「候選清單的…」那幾組；還沒評過你調的那一組時，勾選框也換成清單裡的指標，可以再增減後按「重新評分」。清單如果是看了上面"
             "的關係表、一對一的圖或成績才定的，那幾組的成績會偏樂觀；照製程知識事先定的不受影響。")
CAND_EMPTY = "請在候選清單的框裡貼上點位名稱（每行一個），再按「匯入候選清單並評分」。"
CAND_NO_TABLE = "請先按「計算關係表與成績」，再匯入候選清單。"
CAND_NONE = ("貼上的 {n} 個名稱都對不上第③關選的參數：{names}。請貼點位名稱（和第③關列的一樣，不是描述）；資料裡有、但第③關沒勾的點位，"
             "要回第③關勾選、重算第⑤關。")
CAND_NONE_KEPT = "對上的 {k} 個點位在建模用的批裡，指標都算不出來或幾乎不變（{names}），候選清單是空的。"
CAND_STARTED = "已開始：在候選清單的 {k} 個點位（{m} 個指標）裡用同一套挑法另外算一次；算完會列出「候選清單的…」那幾組。"
CAND_ROWS_TEXT = "候選清單是你匯入的 {k} 個點位（{m} 個指標）：{names}。「候選清單的…」那幾組只在這些指標裡挑，挑法和上面同名的組一樣。"
CAND_UNMATCHED_TEXT = "對不上第③關選的參數、沒有用的：{names}。"
CAND_CASE_TEXT = "大小寫和參數名稱不同、照參數名稱用的：{names}。"
CAND_DROPPED_TEXT = "指標在建模用的批裡都算不出來或幾乎不變、沒有用的：{names}。"
CAND_REPEATED_TEXT = "重複貼的只算一次：{names}。"
CAND_DUP_TEXT = "清單裡幾乎一模一樣的指標只用一個：{pairs}（「和」前面那個沒有用）。"       # 審查 A 建議修 4
CAND_KEPT_CHECKS = ("勾選框沒有換：已經有你評過的「專家（你調的）」。要從候選清單出發，在「從哪一組出發」選「候選清單的全部」，"
                    "按「帶入這一組的指標」。")                                              # B 必修 9（括號不套括號）
CAND_TRIES = "這是這次「計算關係表與成績」之後匯入的第 {n} 份清單：試了幾份再挑成績好的，那幾組的成績也會偏樂觀。"   # A 建議修 3
CAND_NOTE = ("候選清單如果是看了上面的關係表、一對一的圖或成績才定的，挑的時候已經看過全部建模用批的化驗值，「候選清單的…」那幾組的成績會"
             "偏樂觀；照製程知識事先定的不受影響。準不準以第⑧關為準。")
CAND_REC_NOTE = "這一組只用你匯入的候選清單裡的指標；清單如果是看了成績才定的，成績可能偏樂觀，請以第⑧關為準。"   # 2.1 版（A 第 2 輪建議修 3）
FIT_CANDS = ("匯入候選清單後，算完會列出「候選清單的…」那幾組的成績，推薦也會重新比：看過那幾組，在「採用哪一組建模」選一組（預設推薦的"
             "那一組；沒有推薦時是「全部」），再按「建立模型」。")      # 系統的組與專家組不重算；第二次匯入是換掉，所以寫「列出」
CAND_SHOWN = 10   # 名稱最多列幾個，其餘寫 METHOD_MORE（「…等 {k} 個」）
SELECT_FIRST = "請先按「計算關係表與成績」，看過成績再按「建立模型」。"
SELECT_RUNNING = "成績還在算：請等算完、看過成績，再按「建立模型」。"
SELECT_STALE = "第⑥關的合格基準或第⑤關的每批特徵改過了，這次的成績已經不適用：請重新按「計算關係表與成績」。"
# AF5a 修正回合 F5：還在算時又按「計算關係表與成績」或「重新評分」（例如連按兩下）。原本「重新評分」這時寫成 SELECT_STALE 那種
# 「第⑤⑥關改過、要重算」，照做會把手調的勾選蓋回全部
SELECT_BUSY = "上一次的評分還在算，請等算完再按。"
SELECT_NO_TABLE = "上一次的「計算關係表與成績」沒有算完：請重新按「計算關係表與成績」。"
SELECT_DIRTY = "勾選的指標改過了、還沒重新評分：請先按「重新評分」看過成績，再按「建立模型」（模型要用看過成績的那一組）。"
GROUP_NO_EXPERT = "你調的那一組還沒評分：請勾選指標後按「重新評分」，或在「採用哪一組建模」改選其他組。"
GROUP_EMPTY = "「{name}」沒有挑出任何指標，不能用它建模：請在「採用哪一組建模」改選其他組。"
NO_KEPT_TEXT = "建模用的批裡，每一個指標都算不出來（有缺值）或幾乎不變：請回第③關換參數、或回第⑤關換統計量。"
# AF5b 擇定（設計 §2.6 第 1 點「各半自扣」、第 2 點「最穩定的那個指標」、第 3 點畫面；主代理經統計、現場 2 位獨立審查擇定）：「穩定」改叫
# 「前後期同向」（同一個流程裡已有「穩定生產的期間」「曲線平穩」與 AF5b 的「穩定度」）；整體結論看最強的指標有沒有高過 T0，個數當參考
REL_COUNT = "前後期同向 {k} 個指標（完全無關時最多約 {M} 個、平均約 {m:.1f} 個；只當參考）"
REL_TOP = "最強的同向強度 {best:.2f}；完全無關時 {times} 次裡最高的是 {t0:.2f}。"
REL_YES = ("有 {count} 個指標前後期同向，而且同向強度高過完全無關時的最高值（{t0:.2f}）：{names}。這幾個可能和化驗值有關，要和下面依時間"
           "的成績一起看。")
REL_YES_ONE_SEG = "這段期間裡如果停過機或換過操作條件，請先在第②關分開框，再算一次（沒有分段時，無關的參數也比較容易被判前後期同向）。"
REL_NONE = ("目前資料不足以指出哪些參數決定品質：沒有任何指標前後期同向的程度，高過完全無關的資料裡最高的那一個（{t0:.2f}）。這不代表參數"
            "都和品質無關：批數少、化驗值前後批相關時，真的有關也常看不出來。")
# AF5b 修正回合 F4（主代理擇定）：最強的同向強度高過 T0、卻有一個等級相關不到門檻（不算前後期同向）時，REL_NONE 和上一行 REL_TOP 字面上
# 互相矛盾（指標少、批多時 T0 常不到 0.2）
REL_NONE_WEAK = ("目前資料不足以指出哪些參數決定品質：最強的那個指標雖然高過完全無關時的最高值（{t0:.2f}），但前半、後半或全期扣段平均"
                 "後，有一個等級相關不到 {thr:g}（關係太弱），不算前後期同向。這不代表參數都和品質無關：批數少、化驗值前後批相關時，真的"
                 "有關也常看不出來。")
# AF5a 修正回合 F12、AF5b 擇定第 3 點：沒有高過 T0、表裡卻有標「是」的列時，不加這句會被當成「這幾個有關」；字照現場審查寫
REL_NOT_REAL = "表裡標「是」的這 {k} 個，不能只憑這張表就當成和化驗值有關（完全無關的資料上也常出現這麼強的）。"
REL_NOT_REAL_REST = "其他標「是」的 {k} 個沒有高過完全無關時的最高值，不能只憑這張表就當成和化驗值有關。"
REL_HOW = ("「前後期同向」三條都要符合（暫定）：依時間前一半、後一半各算一次等級相關，正負號相同、兩次都至少 {thr:g}；扣掉各段（第②關框"
           "的建模區間）的平均後全期再算一次，仍同號而且至少 {thr:g}。以指標計：同一個參數的平均、標準差各算一個。「同向強度」＝這三個"
           "等級相關裡最小的絕對值（三個不同號時算 0）。「完全無關時」：把化驗值整串依時間錯開 {times} 次（保留化驗值前後批的相關，只打亂"
           "它和參數的對應），每次記下所有指標裡最高的同向強度；整體結論看最強的那個指標有沒有高過這 {times} 次裡最高的那一次。")
REL_WITHIN = "第②關框了兩段以上：前一半、後一半各自扣掉每一段在那一半裡的平均再算（段與段之間的水準差，不會蓋掉段內的關係）。"
REL_OPPOSITE = ("正負號照段內寫（扣掉各段平均後的方向）。標「（全期方向相反）」的：不扣段平均時（全期）的方向剛好相反——段與段之間的水準差"
                "和段內的關係方向不同，只看全期會把方向看反。")
REL_RHO_HELP = "等級相關＝照大小排名後算的相關，在 −1～1 之間：0＝沒有關係，正的＝同向（參數大時化驗值也大），負的＝反向。"
# AF5b 修正回合 F13：框了兩段以上、建模用的批卻全落在其中一段（其他段都在分割點以後）時也是一段，不寫「只框了一段」；後半句
# （REL_ONE_SEG_RISK）在結論已經接了 REL_YES_ONE_SEG 時不再重複（那句的括號裡有）
REL_ONE_SEG = "建模用的批只落在一段建模區間裡（第②關沒有框、只框了一段，或其他段都在分割點以後）：「扣各段平均後」和全期一樣。"
REL_ONE_SEG_RISK = "沒有照操作期分段框時，無關的參數也比較容易被判前後期同向。"
# 修正回合 F10：批數不足時，表裡只列全期（原本寫「下表只看全期」，表裡卻照列前半、後半、扣段平均後，一致度與重疊也照列）
REL_FEW = "建模用的批只有 {n} 批：前後兩半各不到 {m} 批，判不出前後期同向與否，也不比前後兩半的排行（下表只列全期的等級相關）。"
# AF5b 擇定第 3 點：只有一段、但建模用的批中間有長空檔（暫定 7 天）時，建議回第②關分開框
_REL_GAP_TAIL = ("中間有相隔 {days:.0f} 天的空檔（{a}～{b}，當地時間）：如果那段期間停過機或換過操作條件，建議回第②關把每一段運轉期"
                 "分開框成建模區間，再算一次（暫定：相隔 {warn:g} 天以上就提醒）。")
# AF5b 修正回合 1b 第 2 點：有框的那一版也不寫「只有一段建模區間」——框了兩段以上、建模用的批卻只落在其中一段時不對
REL_GAP = "建模用的批只落在一段建模區間裡，但" + _REL_GAP_TAIL
REL_GAP_UNFRAMED = "第②關沒有框建模區間（整份資料算一段），但建模用的批" + _REL_GAP_TAIL  # AF5b 修正回合 F13：完全沒框時
# AF5b 修正回合 F17、F16（主代理擇定：只改字，不改門檻與規則）：「疑似重複」會讓人以為是點位接重複了（走查 big60：420 個指標裡 215 個
# 被標，多半是不同參數的標準差、全距互相相關 0.999，推測是批內短暫停機）；也避開 D6 的「疑似重複訊號」同名。門檻標暫定、不寫「欄序」
# AF5b 修正回合 1b 第 1 點：不寫「表裡排在前面的那個」（關係表照同向、強度排序，和留下哪一個無關）。每一對寫成「X和Y（±r）」：X＝前處理
# duplicates 的鍵（自動挑的組拿掉的，表裡標「和Y幾乎一樣」），Y＝它的 of（留下的代表，表裡不標）——見 relation_view 的 pairs
REL_DUP = ("幾乎一模一樣的指標（兩兩相關至少 {thr:g}，暫定）：{pairs}。可能是同一個訊號接了兩個點位，也可能是同一件事讓它們一起變（例如"
           "批內有短暫停機，好幾個參數的標準差、全距會一起變大）。自動挑的組（全部、PCA 代表參數、逐步迴歸、成分迴歸、係數縮小）每一對"
           "只用「和」後面那個（表裡沒有標「幾乎一樣」的那個）；專家可以勾回來。")
DUP_SHOWN = 6  # 幾乎一樣的那一句最多列幾對（其餘在表裡「幾乎一樣」欄）
REL_BLANK = "表裡空白的格子＝算不出來（例如這一半期間這個指標整段同值）。點欄名可以排序。"
REL_BLANK_FULL = "表裡空白的格子＝算不出來（例如這個指標整段同值）。點欄名可以排序。"  # 批數不足、表裡沒有前後半時（AF5a 留下的小字）
REL_FOOT = "相關不等於因果，排行也不等於「調這個就能改品質」。"
REL_COLUMNS = (("name", "指標"), ("desc", "點位描述"), ("rho", "全期等級相關"), ("sign", "正負號"), ("n", "樣本數"),
               ("first", "前半期"), ("second", "後半期"), ("demeaned", "扣各段平均後"), ("strength", "同向強度"),
               ("stable", "前後期同向"), ("dup", "幾乎一樣"))  # AF5b 修正回合 F17：欄名不寫「疑似重複」
REL_WITHIN_NAMES = {"sign": "正負號（段內）", "first": "前半期（扣各段平均後）", "second": "後半期（扣各段平均後）",
                    "demeaned": "全期扣各段平均後"}  # 兩段以上（各半自扣）時的欄名
_REL_NUMERIC = ("rho", "n", "first", "second", "demeaned", "strength")
_REL_HALVES = ("first", "second", "demeaned", "strength", "stable")  # 批數不足（判不出前後期同向）時不列的欄
# AF5b：四組並列（設計 §2.6 第 2 點）。兩個基準每一組都一樣，寫在表上面一次
GROUP_NAMES = {"all": "全部", "pca": "PCA 代表參數（不看化驗值）", "stepwise": "逐步迴歸", "expert": "專家（你調的）",
               "prev": "專家（上一次）",
               # F2（試點回報 R-30 第 1、3 點）：主畫面用白話名稱（PLS、Ridge 只放工程細節）；組代碼會存進配方 adopted，不得改
               "pls": "成分迴歸（看化驗值）", "ridge": "係數縮小（全部一起用）",
               "cand_all": "候選清單的全部", "cand_pca": "候選清單的 PCA 代表參數", "cand_stepwise": "候選清單的逐步迴歸",
               "cand_pls": "候選清單的成分迴歸", "cand_ridge": "候選清單的係數縮小"}
AUTO_GROUPS = ("all", "pca", "stepwise", "pls", "ridge")                 # 系統算的組（F2 起五組）
CAND_GROUPS = tuple("cand_" + g for g in AUTO_GROUPS)                     # 候選清單裡同一套挑法（F2）
START_GROUPS = ("all", "pca", "stepwise", "cand_all", "cand_pca", "cand_stepwise")   # 「從哪一組出發」（成分迴歸、係數縮小的指標和
                                                                                     # 全部／候選清單的全部一樣，不另列）
STEP_STARTS = ("stepwise", "cand_stepwise")                               # 從這兩組出發的專家組不列入推薦（AF5b；F2 加候選清單的）
SCORE_HEAD = ("哪一組", "指標數（參數數）", "依時間 5 塊 RMSE", "依時間 5 塊 R²", "各塊自己比的 R²", "比前一批化驗值", "比全期平均",
              "交錯切 R²", "依月份分組 R²", "穩定度", "推薦的三條")   # F1（R-26 第 3 點）：多「各塊自己比的 R²」一欄
BASELINE_TEXT = ("兩個最簡單的猜法（每一組都一樣，用同一組 {folds} 塊算）：前一批化驗值 RMSE {lr}、R² {l2}；全期平均 RMSE {mr}、R² {m2}。"
                 "建模用 {n} 批，最早那一批沒有上一批，都不算它（共評 {ne} 批）。")
SCORE_HELP = ("RMSE＝平均猜錯多少（化驗值的單位，越小越好）；R²＝比「猜被評估那些批的平均」好多少（1＝全猜對，0＝一樣，負的＝更差）。"
              "「各塊自己比的 R²」＝5 塊各自和那一塊自己的平均比，再合起來，和第⑧關的 R² 同一種比法；推薦的 (a) 看它。各塊之間整體"
              "水準的差不算進去，所以算出來不會比「依時間 5 塊 R²」高（兩個都只比判斷值大一點點時，印出來可能多 0.01）。"   # F1
              "前一批化驗值＝每一批猜上一批的實測值；全期平均＝猜其他塊的平均。「比前一批化驗值」「比全期平均」＝這一組的 RMSE 比它小"
              "（或大）幾 %。交錯切＝第 1、6、11…批放同一折再考一次（相鄰幾批同時出現在建模與考題裡，類似隨機切）；依月份分組＝同一個月"
              "的批放同一組輪流當考題。這兩欄都只當對照，上線後要預測的是沒看過的期間，請看依時間的成績。")
# AF5b 修正回合 F7（主代理擇定：主畫面不出現「p 值」，專門用語只放工程細節）、F15（{cap}＝「最多 N 個（…）」或批太少時的那句）、
# F16、F17（不寫「欄序」「疑似重複」）
GROUPS_HELP = ("全部＝前處理後全部的指標（幾乎一樣的每一對只留一個，見關係表）。PCA 代表參數＝把指標的變化整理成幾個主要方向，每個方向挑一個"
               "最有代表性的參數；不看化驗值，所以比較不會挑出「看起來很準」的組合，可以當對照。逐步迴歸＝一次加一個最有幫助的指標，明顯有"
               "幫助才加，加進來後變得沒幫助的拿掉，{cap}；它判斷「明顯」的方法假設批與批互不相關，相鄰的批相關時會讓太多指標進來，所以只用"
               "依時間的成績裁判。"
               # F2（§3.5 第 2 點）：全部組都會看到這段，所以只寫做法；「每個指標的係數都往 0 縮」對彼此很像的指標不成立（審查 A 建議修 5）
               "成分迴歸（看化驗值）＝依序找出幾個「指標和化驗值一起變化最多」的成分（每個成分是全部指標的一種加權組合），再用這幾個成分"
               "建線性模型；係數縮小（全部一起用）＝全部的指標一起建線性模型，整組係數一起往 0 縮（彼此很像的指標會分攤係數），縮得越多"
               "越接近「每一批都猜平均」。這兩組都用「全部」那一組的指標、都看化驗值；成分的個數、縮多少，都只用建模用的批、依時間 5 塊"
               "比較誤差來挑（建模用的批不到 10 批時沒辦法比，這兩組不算成績、不能採用）。「候選清單的…」那幾組是同一套挑法，只在你匯入的"
               "候選清單裡挑。")
STEP_TECH = ("逐步迴歸：進入 p < {enter:g}、移出 p > {remove:g}（暫定）；p 值＝如果這個指標其實和化驗值無關，還會看到這麼大幫助的機會，"
             "越小越不像碰巧。巢狀每一輪的上限照那一輪的批數算。")  # 工程細節（F7）
# AF5b 修正回合 F10：「…挑了：…」那幾行在這句的上面（原本寫「下面列的指標」）
NESTED_HELP = ("PCA 代表參數與逐步迴歸的成績，是每一輪只看其他 4 塊重挑一次、再考這一塊算的（考題那一塊不參與挑參數）；交錯切、依月份分組"
               "也一樣每一輪重挑。各組那一行「…挑了：…」列的指標，是用全部建模用的批挑的，也就是用這一組建模時會用的那幾個。")
# F2（§3.5 第 2 點；NESTED_HELP 不改、另加這一句）：有任一個 fs.TUNED_GROUPS 的組算得出成績時才畫（建模用的批不到 10 批時這兩組沒有
# 成績、也沒有「…用了…個成分」那幾行）
TUNED_NESTED_HELP = ("成分迴歸、係數縮小（含候選清單裡的）的成分數與縮多少，在每一輪也只用那一輪建模用的批決定、再考這一塊（考題那一塊"
                     "不參與）；各組那一行「…用了…個成分」「…：縮多少…」寫的，是用全部建模用的批決定的，也就是用這一組建模時會用的。")
# 九關更新 §3.1（E5）：有了一對一的圖，「看了才挑」會變成主要用法；照製程知識事先決定的不受影響（分析師做法第 5 步本來就要專家加意見）
EXPERT_NOTE = ("專家組的成績是固定這一組指標考的。如果這一組是看了上面的關係表、一對一的圖或逐步迴歸的結果才挑的，挑的時候已經看過全部"
               "建模用批的化驗值，成績會偏樂觀；照製程知識事先決定的不受影響。準不準以第⑧關為準。")
EXPERT_REC_NOTE = "這一組是你調的，成績可能偏樂觀，請以第⑧關為準。"  # 推薦落在專家組時，接在推薦句後面（九關更新 §3.1，E5）
# 九關更新 §3.1（C6）：再按一次會不帶上一次的結果重算——專家組設回空的、勾選回到「全部」、模型清掉；只改字，不改鈕
SELECT_RERUN_NOTE = "已經算過時不用再按：再按一次會清掉你的勾選、專家與候選清單那幾列，以及已建的模型。"   # F2：也清候選清單那幾列
SELECT_COUNT = "目前勾了 {k} 個指標（{m} 個參數）"  # 專家勾選清單上方（九關更新 §3.1，D9）
REL_MANUAL = "另有 {m} 批建模用的批在第⑥關被人工排除（框選、手動）。"  # 關係表第一行後面，M > 0 時（九關更新 §3.1，E7）
EXPERT_PENDING = "專家（你調的）：還沒評分——在下面勾選指標、按「重新評分」，會和上面幾組並列。"
_EXPERT_SKIPPED_WHY = ("你調的那一組是從「逐步迴歸」挑的指標出發的：逐步迴歸挑指標時看過全部建模用批的化驗值，固定這一組考出來的成績會"
                       "偏樂觀（「逐步迴歸」那一列才是每一輪只看其他塊重挑、再考的），所以不列入推薦；")
EXPERT_SKIPPED = _EXPERT_SKIPPED_WHY + "仍可以在「採用哪一組建模」選它。"
# AF5b 修正回合 F6：沒有推薦的組時，「採用哪一組建模」照舊預設這一組（default_group），句尾照實寫。修正回合 2 第 2 點：這句只在算完時
# 畫一次，使用者改選以後「目前」就不對了，寫「預設選的是它」
EXPERT_SKIPPED_ALONE = _EXPERT_SKIPPED_WHY + "「採用哪一組建模」預設選的是它（要用它建模，請先看清楚上面的原因）。"
# F2（§3.5 第 5 點）：從「候選清單的逐步迴歸」出發時同一個原因（_EXPERT_SKIPPED_WHY 與既有兩句不改，測試用常數比對）
_EXPERT_SKIPPED_CAND_WHY = ("你調的那一組是從「候選清單的逐步迴歸」挑的指標出發的：逐步迴歸挑指標時看過全部建模用批的化驗值，固定這一組"
                            "考出來的成績會偏樂觀（「候選清單的逐步迴歸」那一列才是每一輪只看其他塊重挑、再考的），所以不列入推薦；")
EXPERT_SKIPPED_CAND = _EXPERT_SKIPPED_CAND_WHY + "仍可以在「採用哪一組建模」選它。"
EXPERT_SKIPPED_CAND_ALONE = _EXPERT_SKIPPED_CAND_WHY + "「採用哪一組建模」預設選的是它（要用它建模，請先看清楚上面的原因）。"
# F2 驗證者 2 建議修：評分之後又匯入了別份清單時，表上「候選清單的逐步迴歸」那一列已經是新清單的，不指那一列
_EXPERT_SKIPPED_OLD_CAND_WHY = ("你調的那一組是從之前那份候選清單的逐步迴歸挑的指標出發的：逐步迴歸挑指標時看過全部建模用批的化驗值，固定這一組"
                                "考出來的成績會偏樂觀，所以不列入推薦（表上「候選清單的…」那幾列已經換成後來匯入的清單）；")
EXPERT_SKIPPED_OLD_CAND = _EXPERT_SKIPPED_OLD_CAND_WHY + "仍可以在「採用哪一組建模」選它。"
EXPERT_SKIPPED_OLD_CAND_ALONE = _EXPERT_SKIPPED_OLD_CAND_WHY + "「採用哪一組建模」預設選的是它（要用它建模，請先看清楚上面的原因）。"
# AF5b 修正回合 F11：「專家（上一次）」那一列看得到、卻不能採用（「推薦的三條」那格寫「—」），說為什麼、怎麼用它
PREV_EXPERT_NOTE = "專家（上一次）只當對照：不能直接採用、也不列入推薦；要用它，請把那些指標勾回來再按「重新評分」。"
STAB_SELECTED = "前後半挑到的參數 {pct:.0%} 相同"
STAB_SELECTED_NONE = "前後半都沒挑出參數，算不出"
STAB_FIXED = "5 塊裡 {w} 塊贏過兩個基準中較好的那個"
RECOMMEND_TEXT = "推薦：{name}。{reason}"
RECOMMEND_NONE = "不推薦任何一組：{reason}"
# F1（R-26 第 3 點）：開頭「推薦規則（暫定）」不得改（截圖工具用它定位）。F2（使用者 2026-11-18 裁決 §12 第 1 題 (d)；定稿附註第 2 點）：
# 沒有一組三條都符合時預設成分迴歸、10 倍那一道（{ratio:g}）、縮到最大的係數縮小不列入推薦
RECOMMEND_RULE = ("推薦規則（暫定）：三條都要符合——(a) 成績：依時間的誤差比兩個最簡單的猜法中較好的那個小 1 成以上，而且「各塊自己比的"
                  " R²」大於 {floor:g}；(b) 穩定：PCA 代表參數、逐步迴歸（含候選清單裡的）前後半挑到的參數至少一半相同，其他組 5 塊裡"
                  "至少 4 塊贏過；(c) 不必降維：建模用的批至少是指標數的 2 倍（下鑽指得出參數）。符合的組裡取誤差最小的，同分取參數少的。"
                  "列入推薦的組裡沒有一組三條都符合時，預設用「成分迴歸（看化驗值）」。它算不出成績時，改在 (c) 成立的組裡推薦依時間成績"
                  "最好的；它依時間的誤差超過那一組（沒有那一組時是「全部」）的 {ratio:g} 倍時也一樣。挑到最大縮小強度的係數縮小不列入推薦。")
# F2（§3.5 第 3 點）：推薦句後面、對 recommend["shrunk"] 的每一組各一句（只寫一定成立的事：比較級）
RIDGE_MAX_NOTE = ("「{name}」挑到的是最大的縮小強度（係數縮得最多，在可選的強度裡最接近「每一批都猜平均」；依時間的比較裡，縮得少的都沒有"
                  "比較準），所以不列入推薦；要用它，仍可以在「採用哪一組建模」選。")
# F2（§3.5 第 3 點；定稿附註第 1 點：「所以不算進推薦」改「所以不能推薦成有預測力」）：recommend["only_c"] 不是空的時一句
# F2 驗證者 2（主代理裁決）：「下鑽時指不出」改「常常指不出」（成分迴歸的「離建模資料太遠」那一項降維後照樣有效；REDUCE_TEXT 不改）
ONLY_C_TEXT = ("「{names}」成績與穩定都符合，只差第 (c) 條（指標比建模用批數的一半多），所以不能推薦成有預測力；要用{it}，在「採用哪一組"
               "建模」選（選了之後，製程指標偏移檢查會先降維，下鑽時常常指不出是哪個參數）。")
REDUCE_TEXT ="指標太多，製程指標偏移檢查會先降維，下鑽時指不出是哪個參數（建模用 {n} 批，少於指標數 {p} 的 {k:g} 倍）。"
# AF5b：四組並列時「差很多」寫成一個警告、列出各組（走查：一組一個時一連三、四個）
GAP_GROUPS_TEXT = ("差很多：模型可能只認得是哪一段期間。交錯切（第 1、6、11…批放同一折，相鄰幾批同時出現在建模與考題裡，類似隨機切）的 R² "
                   "比依時間 5 塊高很多（高出 {warn:g} 以上就提醒，暫定）——{pairs}。上線後要預測的是沒看過的期間，請看依時間的成績。")
MODEL_KIND_TEXT = {"pls": "線性模型（指標多於 30 個、或批數多於 1000 時用；彼此很像的指標也能一起用）",
                   "gpr": "能抓曲線關係的模型（指標 30 個以內、批數 1000 以內時用）",
                   # F2：採用「候選清單的係數縮小」時只用清單裡的指標，不寫「全部指標」（審查 A 第 2 輪建議修 6）
                   "ridge": "線性模型（這一組的指標全部一起用、整組係數往 0 縮）"}
MODEL_KIND_TECH = {"pls": "PLS（偏最小平方迴歸，最多 5 個成分）", "gpr": "GPR（高斯過程迴歸）", "ridge": "Ridge（脊迴歸）"}
# F2（§3.5 第 7 點）：第⑦關挑過值的模型（成分迴歸、係數縮小）的說法；「…用依時間的成績挑的」只在 grid 有 2 個以上的值、而且比過時出現
TUNED_TEXT = {"pls": "線性模型（把指標整理成 {v} 個和化驗值一起變化最多的成分；個數是第⑦關用依時間的成績挑的）",
              "ridge": "線性模型（這一組的指標全部一起用、整組係數往 0 縮；縮多少是第⑦關用依時間的成績挑的）"}
TUNED_TEXT_ONE = "線性模型（把指標整理成 1 個和化驗值一起變化最多的成分；這一組最多只能用 1 個）"      # PLS 的 grid 只有 [1]
TUNED_TECH = {"pls": "PLS（偏最小平方迴歸，{v} 個成分；成分數在 1～{hi} 裡用依時間 5 塊、只用建模用的批比較誤差挑）",
              "ridge": ("Ridge（脊迴歸，縮小強度 λ＝{v:g} × 建模批數、指標先標準化；在 {lo:g}～{hi:g} 裡用依時間 5 塊、只用建模用的批"
                        "比較誤差挑）")}
TUNED_TECH_ONE = "PLS（偏最小平方迴歸，1 個成分；上限是 1：指標數、會變的指標數、設定的上限、內層最少的建模批數 − 1 取小的、至少 1，沒有比）"
TUNED_TECH_FEW = {"pls": "PLS（偏最小平方迴歸；建模用的批不到 10 批，沒有比）", "ridge": "Ridge（脊迴歸；建模用的批不到 10 批，沒有比）"}
TUNED_LINE = {"pls": "{name}用了 {v} 個成分（個數是用全部建模用的批、依時間 5 塊比較誤差，在 1～{hi} 個裡挑的）。",
              "ridge": "{name}：縮多少是用全部建模用的批、依時間 5 塊比較誤差挑的。"}
TUNED_LINE_ONE = "{name}用了 1 個成分（這一組最多只能用 1 個，沒有比）。"
METHOD_MODEL = "模型：{text}。"
GROUP_UNSCORED = "「{name}」這次算不出成績，不能用它建模（原因寫在成績表下面）：請在「採用哪一組建模」改選其他組。"
FIT_TUNED_FAILED = "用這一組的做法建模沒有成功：請在「採用哪一組建模」改選其他組。"


def _tuned_spec(kind, spec) -> list | None:
    """``spec``（selection.model／model_info.tuned／成績表那一組的 tuned）是這個種類、挑過值的設定時回它的 grid，否則 None。"""
    if not isinstance(spec, dict) or spec.get("kind") != kind or kind not in TUNED_TEXT:
        return None
    grid = spec.get("grid")
    return list(grid) if isinstance(grid, list) and grid else None


def model_kind_text(kind, spec=None) -> str:
    """主畫面的模型種類（F2）：挑過值的成分迴歸、係數縮小照存的值寫（grid 有 2 個以上而且比過→「…是第⑦關用依時間的成績挑的」；
    成分數上限只有 1→TUNED_TEXT_ONE；係數縮小只有 1 個值→不寫「挑的」）；成績表那一組沒比過（cv_rmse 是 None）、或舊存檔沒有 spec
    時一律 MODEL_KIND_TEXT（和 F2 之前一字不差）。"""
    grid = _tuned_spec(kind, spec)
    if grid is None or (spec or {}).get("cv_rmse", "—") is None:
        return MODEL_KIND_TEXT.get(kind, kind)
    if len(grid) >= 2:
        return TUNED_TEXT[kind].format(v=int(spec["value"]) if kind == "pls" else spec["value"])
    return TUNED_TEXT_ONE if kind == "pls" else MODEL_KIND_TEXT.get(kind, kind)


def model_kind_tech(kind, spec=None) -> str:
    """工程細節的模型種類（F2）：同 model_kind_text 的前提；成績表那一組沒比過→TUNED_TECH_FEW；grid 有 2 個以上→TUNED_TECH（範圍印
    **存的** grid 的最小、最大，不印現在的設定：設定日後改了，舊模型照存的時候印）；成分數上限只有 1→TUNED_TECH_ONE；其他→
    MODEL_KIND_TECH。"""
    grid = _tuned_spec(kind, spec)
    if grid is None:
        return MODEL_KIND_TECH.get(kind, kind)
    if (spec or {}).get("cv_rmse", "—") is None:
        return TUNED_TECH_FEW[kind]
    if len(grid) >= 2:
        if kind == "pls":
            return TUNED_TECH["pls"].format(v=int(spec["value"]), hi=int(max(grid)))
        return TUNED_TECH["ridge"].format(v=float(spec["value"]), lo=float(min(grid)), hi=float(max(grid)))
    return TUNED_TECH_ONE if kind == "pls" else MODEL_KIND_TECH.get(kind, kind)
LAB_FIT_DONE = "建模已完成。請按「下一步」到第⑧關，用驗證用的批（分割點以後，建模時完全沒用到）考一次這個模型。"
# AF6（W3b §3.5 第 3 點；交接 AF5a；設計 §2.7 K6）：以化驗切批的模型可信範圍依時間分塊算；K 折 CV+ 的理論最壞覆蓋只在批與批可交換時
# 成立，時間相依的資料上不成立，不顯示（固定時長那支照舊顯示算出的底線）
LAB_BAND_TEXT = ("✓ 可信範圍：用建模用的批依時間分 {k} 塊算（時間前後相依時，這個範圍沒有理論保證）；驗證用的批實際有幾成落在範圍內，"
                 "第⑧關會寫。")
LAB_BAND_TECH = "可信範圍的算法：CV+，依時間連續分 {k} 塊（time_block）；K 折 CV+ 的理論最壞覆蓋只在批與批可交換時成立，這裡不顯示。"
# 修正回合 F11：建模用的批不到 10 批時算不出依時間的成績，那句「上面的成績…」就不能寫
LAB_FIT_SCORED = "上面的成績是只用建模用的批、依時間 5 塊算的。"
LAB_FIT_UNSCORED = "建模用的批太少、算不出依時間的成績（見上面的說明），這個模型沒有挑參數用的成績可以參考。"
# 修正回合 F14：模型的殘差檢查（SPE）控制限是 0 時（原本寫「SPE 控制限為零…請增加基準資料及確認特徵變異」：術語，原因也只對一半）。
# 主成分要涵蓋 9 成的變化就得用上全部的方向時，沒有剩下的部分可以檢查，有兩種情形（看 m.reduced_）：沒有先壓維——指標太少或彼此
# 幾乎不相關（例如只用 1 個指標），不是批不夠；先壓維了——建模用的批相對指標太少，先壓成的幾個綜合方向全都用上（畫面走查：
# 44 個指標、建模用 9 批），這時多一些批、或少一些指標可能改善
SPE_ZERO_TITLE = "這個模型用不上殘差檢查（SPE）"
SPE_ZERO_TEXT = ("這組指標太少、或彼此幾乎不相關（例如只用 1 個指標）：要涵蓋大部分的變化就得用上全部的指標，沒有剩下的部分可以做"
                 "「殘差」檢查，第⑨關的 SPE 一欄不會有界限可比。這不是資料不夠；超出建模範圍的檢查（T²）與品質預測照常。")
# P2-B1：「先壓維、壓成的方向全用上」那兩句（固定時長與以化驗切批各一句）拿掉——降維的新模型關係檢查改在原特徵空間，
# 不會再是「主成分全保留」；建模批不到 5 批時改寫 *_SPE_TOO_FEW_TEXT（施工圖 §3.7 第 4 點）
# AF6 修正回合 F13（V2 建議 7）：以化驗切批的模型改用下面的字——AF6 之後第⑨關沒有 SPE 一欄了，主畫面也不出現 SPE、T²（術語放工程
# 細節的 LAB_SPE_ZERO_TECH）；意思和 W3b §1.3 第 12 點一致：主成分全保留時「指標之間的關係變了」由「指標整體離中心多遠」那一項（T²；
# 名稱照工程細節的 CHECK_NAMES，修正回合 2 R2-3）照樣抓得到，第⑧關不會因為這一項把批標出。上面兩句（固定時長的舊路，它的第⑨關
# 還有 SPE 欄）照舊（P2-B1 拿掉了「先壓維」那第三句）
LAB_SPE_ZERO_TITLE = "「指標之間的關係」這一項不另外檢查"
LAB_SPE_ZERO_TEXT = ("這組指標太少、或彼此幾乎不相關（例如只用 1 個指標）：要涵蓋大部分的變化就得用上全部的方向，沒有剩下的部分可以另外"
                     "檢查。「指標之間的關係變了」照樣由「指標整體離中心多遠」那一項抓得到（它看的是全部的方向）；第⑧關不會因為這一項"
                     "把批標出。這不是資料不夠；預測照常。")
LAB_SPE_ZERO_TECH = ("SPE 的控制限是 {lim:.3g}（實際上是 0）：主成分全保留，SPE 沒有剩下的空間可以算；第⑧關不把這一項算進被標出的批數，"
                     "指標之間的關係由 T² 那一項看（先降維時只看保留下來的方向）。")
# P2-B1（施工圖 docs/handoff/specs/P2-B1.md 第 2.2 版 §3.7 第 2～4、12 點）：第⑦關兩項距離檢查的說明。「指標之間的關係」（SPE）與
# 「指標整體離中心多遠」（T²）的界限都改成建模用的批輪流留出算（spe_check_notes、t2_check_notes）；以化驗切批時主畫面不出現 SPE、
# T²、第⑨關（AF6 F13），不寫「99% 分位」，倍數與批數讀模型自己記的設定，不是有限值時換一句不帶數字的話（不得印 inf、nan）
# 修正回合 1 R6（V2 建議修 4）：批不夠時另立標題、照實說「這次沒有檢查」（原本沿用 *_SPE_ZERO_TITLE「不另外檢查／用不上」，像是有別的
# 檢查代替）；{need}＝模型自己記的批數下限
LAB_SPE_TOO_FEW_TITLE = "「指標之間的關係」這一項這次沒有檢查（建模用的批少於 {need} 批）"
SPE_TOO_FEW_TITLE = "這次沒有做殘差檢查（SPE；建模用的批少於 {need} 批）"
LAB_SPE_TOO_FEW_TEXT = ("建模用的批只有 {n} 批（少於 {need} 批，暫定）：沒辦法把批輪流留出來校準界限，「指標之間的關係」這一項這個模型"
                        "不做；「指標整體離中心多遠」的界限也只能用建模用的批自己算，正常的新批也常被標出。多一些建模用的批可以改善；"
                        "預測照常。")
LAB_SPE_NO_RESIDUAL_TEXT = ("有完全重複、或可由其他指標算出的指標（或建模用的批的變化全部落在保留下來的方向上）：這一部分的關係不檢查，"
                            "第⑧關不會因為這一項把批標出。預測照常。")
SPE_TOO_FEW_TEXT = ("建模用的批只有 {n} 批（少於 {need} 批，暫定）：沒辦法把批輪流留出來校準界限，「指標之間的關係」這項檢查這個模型"
                    "不做；「指標整體離中心多遠」的界限也只能用建模用的批自己算。多一些建模用的批可以改善。")
SPE_NO_RESIDUAL_TEXT = ("有完全重複、或可由其他指標算出的指標（或建模用的批的變化全部落在保留下來的方向上）：這一部分的關係不檢查，"
                        "第⑨關的 SPE 一欄不會有界限可比。")
# {after}：有批被排除（SPE 或 T² 任一項）時是 SPE_AFTER_EXCLUDED，沒有時空字串（修正回合 1 D：沒排除也寫「（排除離群批後）」）
SPE_HELDOUT_TEXT = ("「指標之間的關係」這項檢查在原本的每個指標上，看降維時丟掉的那一部分；「指標整體離中心多遠」看保留下來的全部"
                    "方向。兩項的界限都用建模用的批輪流留出來考（{way}，每次用其他段建、考留出的那一段），取留出測試中{after}"
                    "{which}的值。")
SPE_HELDOUT_TEXT_FULL = ("「指標之間的關係」與「指標整體離中心多遠」的界限都用建模用的批輪流留出來考（{way}，每次用其他段建、考留出的"
                         "那一段），取留出測試中{after}{which}的值；不用建模用的批自己考自己，新的正常批比較不會被標出。")
SPE_AFTER_EXCLUDED = "（排除離群批後）"
SPE_WAY_TIME = "依時間切成 {k} 段連續的批"
SPE_WAY_INTERLEAVED = "交錯分成 {k} 份"
SPE_WHICH_MAX = "最大的那一批"
SPE_WHICH_RANK = "第 {rank} 大的那一批（約最大的 {alpha:.0%}）"
# {these}／{them}：一批時「這一批」「它」、兩批以上「這幾批」「它們」（修正回合 1 D；_number_words）
SPE_EXCLUDED_TEXT = ("建模用的批裡，{batches}和其他批差很多（比一般批大 {c:g} 倍以上{top_part}），兩項界限都沒有拿{these}來定（模型照樣"
                     "用{them}）。請對照紀錄確認是否正常；不正常就回第⑥關排除後重建。")
SPE_EXCLUDED_TOP = "；最不像的是{top}，是一般批的 {ratio:.0f} 倍，主要差在「{param}」"
SPE_EXCLUDED_TOP_NOPARAM = "；最不像的是{top}，是一般批的 {ratio:.0f} 倍"
SPE_LIMIT_WARN_TEXT = ("「指標之間的關係」的界限主要由{batches}撐起（是其他建模用的批的 {g:.1f} 倍以上），可能偏鬆、比較抓不到偏移；請對照紀錄確認"
                       "{which}是否正常。")   # 2.1 版：g＝limit_over_ref；兩批一起撐起時兩批都寫
SPE_LIMIT_WARN_TEXT_NOFIG = ("「指標之間的關係」的界限主要由{batches}撐起（其他建模用的批這一項幾乎是 0），可能偏鬆；請對照紀錄確認{which}是否正常。")
SPE_CAPPED_TEXT = ("建模用的批裡在「指標之間的關係」這一項和一般批差 {c:g} 倍以上的有 {n} 批，超過能排除的上限（{cap} 批，建模批數的四分之一）："
                   "這一項的界限不可靠。請先回第⑥關檢查這些批。")
T2_TOO_FEW_TEXT = ("建模用的批只有 {n} 批（少於 {need} 批，暫定）：「指標整體離中心多遠」的界限只能用建模用的批自己算，正常的新批也常被"
                   "標出。多一些建模用的批可以改善。")
T2_EXCLUDED_TEXT = ("建模用的批裡，{batches}在「指標整體離中心多遠」這一項和其他批差很多（比一般批大 {c:g} 倍以上），沒有拿來定這一項的"
                    "界限（模型照樣用{them}）。請對照紀錄確認是否正常。")
T2_LIMIT_WARN_TEXT = ("「指標整體離中心多遠」的界限主要由{batches}撐起（是其他建模用的批的 {g:.1f} 倍以上），可能偏鬆；請對照紀錄確認"
                      "{which}是否正常。")
T2_LIMIT_WARN_TEXT_NOFIG = "「指標整體離中心多遠」的界限主要由{batches}撐起，可能偏鬆；請對照紀錄確認{which}是否正常。"
T2_CAPPED_TEXT = ("建模用的批裡在「指標整體離中心多遠」這一項和一般批差 {c:g} 倍以上的有 {n} 批，超過能排除的上限（{cap} 批）：這一項的"
                  "界限不可靠。請先回第⑥關檢查這些批。")
CHECK_TITLE = "請確認建模用的批"
SPE_CAPPED_TITLE = "「指標之間的關係」的界限不可靠"
T2_CAPPED_TITLE = "「指標整體離中心多遠」的界限不可靠"
# 工程細節（第⑦⑧關、歷史分析；施工圖 §3.7 第 4、10、12 點）
SPE_TECH = "SPE（指標之間的關係）：{note}"
T2_TECH = "T²（指標整體離中心多遠）：{note}"
# 修正回合 1 R5（V2 建議修 3）：寫出是哪一項（golden_hint 是「指標之間的關係」的留出值；T² 沒有這一句），並接在那一項的說明後面
SPE_HINT_TECH = "「指標之間的關係」留出測試的值最大的是{top}（一般批的 {ratio:.1f} 倍{param_part}）。"
SPE_HINT_TECH_NOFIG = "「指標之間的關係」留出測試的值最大的是{top}（其他建模用的批這一項幾乎是 0{param_part}）。"
SPE_HINT_PARAM = "，殘差最大的指標「{param}」"   # 實作者擇定：填指標名（_indicator_name(feature)），句子寫的是「指標」
FIT_ROW_FALLBACK = "建模用的第 {i} 批"
# 計算方法版本（施工圖 §3.6 第 3 點；第⑦⑧關工程細節、歷史分析、審查頁〔AF7〕的工程細節共用；不帶設定的數字）
# 修正回合 1 D（V2「可以不修」第 4 條）：白話、不寫批次代號，（）裡不再套〔〕
ALGORITHM_TEXT = {
    "batch-avm-v1": ("batch-avm-v1（較早的算法：兩項距離檢查的界限用建模用的批自己算；降維的模型，關係檢查只在保留下來的方向上算，"
                     "常常一個方向也不剩；「離建模資料太遠」在全部指標上算，批數少時失真）"),
    "batch-avm-v2": ("batch-avm-v2（「指標之間的關係」與「指標整體離中心多遠」的界限都用建模用的批輪流留出算、和一般批差太多的"
                     "批不拿來定界限；降維的模型，關係在原本的指標上看降維時丟掉的部分、整體距離看保留下來的全部方向；"
                     "「離建模資料太遠」在模型用到的成分上算，批數夠時也在全部指標上算、任一超限就算）"),
}
# 修正回合 1 R3（V2 建議修 1）：以化驗切批、先壓維的模型，三項檢查各在哪裡看（照 P2-B1 的實際行為；原本那句「所以看不出是哪個參數把
# 那一批推出範圍」和下一句的「在原本的每個指標上」、第⑨關寫得出參數都矛盾）。主畫面不寫術語；lab_reduced_note 照模型挑句子
LAB_REDUCED_TEXT = "⚠ 每批 {p} 個指標、建模用只有 {n} 批（批數相對指標太少）：檢查新批有沒有超出建模範圍時，{parts}{degraded}。"
LAB_REDUCED_PARTS = {"t2": "「指標整體離中心多遠」在壓成的 {r} 個綜合方向上看",
                     "spe": "「指標之間的關係」在原本的每個指標上看",
                     "lev_scores": "「離建模資料太遠」在模型用到的成分上看",
                     "lev_full": "「離建模資料太遠」在全部指標上看",
                     "lev_off": "「離建模資料太遠」在目前的批數與指標數下判斷不了，不算進批數"}
LAB_REDUCED_DEGRADED = "；壓成這幾個方向仍留不住大部分的變化，超出建模範圍的檢查可信度下降，建議增加建模用的批"
ALGORITHM_LINE = "計算方法版本：{text}。"
# AF7（施工圖 W3c §3.3 第 7 點；主代理擇定 3）：主畫面（模型清單、標題、歷史分析清單）的計算方法版本一律白話；代碼與「P2-B1」只在
# 工程細節的 algorithm_text（和 P2-B1 §4.5 第 3 點「頁首寫（batch-avm-v1）」不同：使用者偏好白話）
ALGORITHM_SHORT = {"batch-avm-v1": "計算方法第 1 版（較早）", "batch-avm-v2": "計算方法第 2 版"}


def algorithm_text(alg) -> str:
    """計算方法版本的白話（ALGORITHM_TEXT；不認得的照原樣寫）。沒有＝AF6 存的舊結果＝batch-avm-v1。"""
    return ALGORITHM_TEXT.get(alg or "batch-avm-v1", str(alg))


def algorithm_short(alg) -> str:
    """主畫面的計算方法版本（白話；代碼與 P2-B1 只在工程細節的 algorithm_text）；沒有＝batch-avm-v1；不認得的寫「計算方法（{alg}）」。"""
    return ALGORITHM_SHORT.get(alg or "batch-avm-v1", f"計算方法（{alg}）")


def _settings(source) -> dict:
    """模型（或 score_batches 的 summary）記下的建模設定（spe_limit_info 的 settings；施工圖 §4.1）。舊模型、舊結果沒有就讀 DEFAULT
    （畫面上的倍數與批數讀模型自己的設定：日後改了預設值，舊的 v2 模型照樣寫它建模時的值）。"""
    info = (source.get("spe_limit_info") if isinstance(source, dict) else getattr(source, "spe_limit_info_", None)) or {}
    st = info.get("settings") or {}
    return {"folds": int(st.get("folds", DEFAULT.batch_heldout_folds)), "fold_mode": st.get("fold_mode", "interleaved"),
            "min_golden": int(st.get("min_golden", DEFAULT.batch_heldout_min_golden)),
            "median_ratio": float(st.get("median_ratio", DEFAULT.batch_spe_outlier_median_ratio)),
            "warn_gap": float(st.get("warn_gap", DEFAULT.batch_limit_warn_gap)),
            "alpha": float(st.get("alpha", DEFAULT.mspc_alpha))}


def _label_of(labels, i) -> str:
    """建模列 i 的批名；labels 沒有這一列時寫「建模用的第 i+1 批」。"""
    i = int(i)
    return str(labels[i]) if labels is not None and 0 <= i < len(labels) else FIT_ROW_FALLBACK.format(i=i + 1)


def _lead(name: str) -> str:
    """批名直接接在中文字後面時（「最大的是…」「主要由…撐起」），開頭是英數字（取樣時間、P12）就在前面補一個半形空格（修正回合 1 D：
    原本印成「最大的是2026-…」）；開頭是中文字（「建模用的第 3 批」）不補。"""
    s = str(name)
    return " " + s if s[:1].isascii() and s[:1].isalnum() else s


def _number_words(k: int) -> dict:
    """排除了幾批的單複數（修正回合 1 D：一批也寫「這幾批」「它們」）：these＝這一批／這幾批、them＝它／它們。"""
    return {"these": "這一批", "them": "它"} if int(k) == 1 else {"these": "這幾批", "them": "它們"}


def lab_reduced_note(m) -> str:
    """以化驗切批、先壓維的模型在第⑦關的橘字（修正回合 1 R3；純函式）：三項檢查各在哪裡看，照模型實際的算法挑句子——整體距離在壓成的
    r 個方向上；關係檢查有做（spe_space_＝"xstar"）才寫「在原本的每個指標上看」；「離建模資料太遠」照 ad_ 的 space_ 與界限：成分
    （pls_scores／both）或全部指標（features）而且界限 ≤ 1 才說在哪裡看，否則寫判斷不了（ad_ 是 None——化驗值全部一樣——不寫）；
    degraded_ 時接一句可信度下降。"""
    parts = [LAB_REDUCED_PARTS["t2"].format(r=int(m.r_))]
    if getattr(m, "spe_space_", "mspc") == "xstar":
        parts.append(LAB_REDUCED_PARTS["spe"])
    ad = getattr(m, "ad_", None)
    if ad is not None:
        space = getattr(ad, "space_", "features")
        lim = (getattr(ad, "lev_limit_lat_", None) if space in ("pls_scores", "both")
               else ad.lev_limit_ if space == "features" else None)
        if lim is None or not float(lim) <= 1.0:
            parts.append(LAB_REDUCED_PARTS["lev_off"])
        else:
            parts.append(LAB_REDUCED_PARTS["lev_full" if space == "features" else "lev_scores"])
    return LAB_REDUCED_TEXT.format(p=len(m.columns_), n=int(m.n_golden_), parts="；".join(parts),
                                   degraded=LAB_REDUCED_DEGRADED if m.degraded_ else "")


def _fit_row_labels(model_tok, cut_tok) -> list[str]:
    """模型建模列（_MODELS[tok] 的 gx 列順序）→ 給人看的批名（施工圖 §3.7 第 1 點；T-D34）。以化驗切批：第⑥關確認的 train_rows 裡
    化驗值有限的列（和 fit_from_job 的 ok 同一個條件），批名＝那一批取樣的當地時間＋「那一批」；固定時長：review 的 eligible 照同一個
    過濾，批名＝P{row+1}。切批結果找不到（CacheMiss）→「建模用的第 i 批」。長度一定等於建模列數（對不上也寫成「第 i 批」，不硬對）。"""
    n = len(_MODELS[model_tok][2])
    fallback = [FIT_ROW_FALLBACK.format(i=i + 1) for i in range(n)]
    try:
        c = _CUT[cut_tok]
    except (CacheMiss, KeyError):
        return fallback
    meta = _MODEL_META[model_tok]
    y = np.asarray(c["y"], dtype=float)
    if is_lab_model(model_tok):
        rows = [int(r) for r in meta["gold"]["train_rows"] if np.isfinite(y[int(r)])]
        br = c["batch_rows"]
        local_of = {str(s): str(t) for s, t in zip(br["sample_id"], br["local_time"])}
        labels = [f"{local_of.get(str(c['batch_ids'][r]), str(c['batch_ids'][r]))} 那一批" for r in rows]
    else:
        labels = [f"P{int(r) + 1}" for r in meta["review"]["eligible"] if np.isfinite(y[int(r)])]
    return labels if len(labels) == n else fallback


def _which(info: dict, st: dict) -> str:
    rank = int(info.get("rank_from_top") or 1)
    return SPE_WHICH_MAX if rank == 1 else SPE_WHICH_RANK.format(rank=rank, alpha=float(st["alpha"]))


def _warn_parts(info: dict, labels) -> tuple:
    """提示（warn）的批名與「這一批／這兩批」（2.1 版：second_also 時兩批都寫）、倍數（不是有限值 → None）。"""
    names = _label_of(labels, info.get("limit_batch", 0))
    two = bool(info.get("second_also")) and info.get("second_batch") is not None
    if two:
        names += "、" + _label_of(labels, info["second_batch"])
    return _lead(names), ("這兩批" if two else "這一批"), _finite_or_none(info.get("limit_over_ref"))


def spe_check_notes(m, labels, *, lab: bool) -> list:
    """第⑦關「指標之間的關係」（SPE）這一項的說明（施工圖 §3.7 第 2 點的表）。lab＝以化驗切批（主畫面不出現 SPE、T²、第⑨關，接 AF6 F13
    的 LAB_SPE_ZERO_*）；固定時長照舊路（SPE_ZERO_*）。舊模型（spe_space_＝"mspc"）不輸出。純函式。"""
    space = getattr(m, "spe_space_", "mspc")
    if space == "mspc":
        return []
    st = _settings(m)
    if space == "none":
        reason = getattr(m, "spe_reason_", None)
        title = LAB_SPE_ZERO_TITLE if lab else SPE_ZERO_TITLE
        if reason == "too_few":   # 修正回合 1 R6：另立標題（這次沒有檢查，不是「不另外檢查」）
            text = (LAB_SPE_TOO_FEW_TEXT if lab else SPE_TOO_FEW_TEXT).format(n=int(m.n_golden_), need=st["min_golden"])
            title = (LAB_SPE_TOO_FEW_TITLE if lab else SPE_TOO_FEW_TITLE).format(need=st["min_golden"])
        elif reason == "no_residual":
            text = LAB_SPE_NO_RESIDUAL_TEXT if lab else SPE_NO_RESIDUAL_TEXT
        else:  # "full"（主成分全保留）
            text = LAB_SPE_ZERO_TEXT if lab else SPE_ZERO_TEXT
        return [wb.notice(title, text, "warning")]
    info = getattr(m, "spe_limit_info_", None) or {}
    way = (SPE_WAY_TIME if st["fold_mode"] == "time_block" else SPE_WAY_INTERLEAVED).format(k=st["folds"])
    head = SPE_HELDOUT_TEXT if space == "xstar" else SPE_HELDOUT_TEXT_FULL
    after = SPE_AFTER_EXCLUDED if (info.get("excluded") or getattr(m, "t2_limit_excluded_", ())) else ""
    out: list = [html.P(head.format(way=way, which=_which(info, st), after=after), className="pg-help")]
    if info.get("excluded"):
        hint = getattr(m, "golden_hint_", None) or {}
        ratio = _finite_or_none(hint.get("ratio")) if hint else None
        top_part = ""
        if hint and ratio is not None:
            top = _lead(_label_of(labels, hint["batch"]))
            top_part = (SPE_EXCLUDED_TOP.format(top=top, ratio=ratio, param=hint["param"]) if hint.get("param")
                        else SPE_EXCLUDED_TOP_NOPARAM.format(top=top, ratio=ratio))
        batches = "、".join(_label_of(labels, i) for i in info["excluded"])
        out.append(wb.notice(CHECK_TITLE, SPE_EXCLUDED_TEXT.format(batches=batches, c=st["median_ratio"], top_part=top_part,
                                                                   **_number_words(len(info["excluded"]))), "warning"))
    if info.get("warn"):
        names, which, g = _warn_parts(info, labels)
        text = (SPE_LIMIT_WARN_TEXT.format(batches=names, g=g, which=which) if g is not None
                else SPE_LIMIT_WARN_TEXT_NOFIG.format(batches=names, which=which))
        out.append(wb.notice(CHECK_TITLE, text, "warning"))
    if info.get("capped"):
        out.append(wb.notice(SPE_CAPPED_TITLE, SPE_CAPPED_TEXT.format(c=st["median_ratio"], n=int(info.get("n_candidates", 0)),
                                                                     cap=int(info.get("cap", 0))), "alarm"))
    return out


def t2_check_notes(m, labels, *, lab: bool) -> list:
    """第⑦關「指標整體離中心多遠」（T²）這一項的說明（施工圖 §3.7 第 3 點的表；主畫面一律不寫 T²，所以 lab 兩種同字）。建模批 < 5、
    而 SPE 不是 too_few 時寫 T2_TOO_FEW_TEXT（SPE 也是 too_few 時 *_SPE_TOO_FEW_TEXT 已含這一句，不重複）；只被 T² 排除的批、提示、
    上限各一句。舊模型不輸出。純函式。"""
    del lab
    if getattr(m, "algorithm_", "batch-avm-v1") == "batch-avm-v1":
        return []
    st = _settings(m)
    if getattr(m, "t2_space_", "mspc") == "mspc":
        if getattr(m, "t2_reason_", None) == "too_few" and getattr(m, "spe_reason_", None) != "too_few":
            return [wb.notice(CHECK_TITLE, T2_TOO_FEW_TEXT.format(n=int(m.n_golden_), need=st["min_golden"]), "warning")]
        return []
    info = getattr(m, "t2_limit_info_", None) or {}
    out: list = []
    only = sorted(set(getattr(m, "t2_limit_excluded_", ())) - set(getattr(m, "spe_limit_excluded_", ())))
    if only:
        out.append(wb.notice(CHECK_TITLE, T2_EXCLUDED_TEXT.format(batches="、".join(_label_of(labels, i) for i in only),
                                                                  c=st["median_ratio"], them=_number_words(len(only))["them"]),
                             "warning"))
    if info.get("warn"):
        names, which, g = _warn_parts(info, labels)
        text = (T2_LIMIT_WARN_TEXT.format(batches=names, g=g, which=which) if g is not None
                else T2_LIMIT_WARN_TEXT_NOFIG.format(batches=names, which=which))
        out.append(wb.notice(CHECK_TITLE, text, "warning"))
    if info.get("capped"):
        out.append(wb.notice(T2_CAPPED_TITLE, T2_CAPPED_TEXT.format(c=st["median_ratio"], n=int(info.get("n_candidates", 0)),
                                                                   cap=int(info.get("cap", 0))), "alarm"))
    return out


def _hint_tech(hint, labels) -> str | None:
    """工程細節的「留出測試的值最大的是哪一批」（施工圖 §3.7 第 12 點）：hint 是 None → 不寫；ratio 是有限值 → SPE_HINT_TECH，否則
    （中位數 ≈ 0，或存檔後的 null）SPE_HINT_TECH_NOFIG；殘差 1 維時沒有指標名。"""
    if not hint:
        return None
    top = _lead(_label_of(labels, hint.get("batch", 0)))
    feature = hint.get("feature")
    param_part = SPE_HINT_PARAM.format(param=_indicator_name(str(feature))) if feature else ""
    ratio = _finite_or_none(hint.get("ratio"))
    if ratio is None:
        return SPE_HINT_TECH_NOFIG.format(top=top, param_part=param_part)
    return SPE_HINT_TECH.format(top=top, ratio=ratio, param_part=param_part)


def _saved_row_labels(res: dict, recipe) -> list[str] | None:
    """記憶體裡沒有這個模型時的批名（修正回合 1 R4，V2 建議修 2：歷史分析原本寫「建模用的第 i 批」、第⑦⑧關寫取樣時間）：配方的
    split.train_ids（第⑥關確認的建模批，順序＝建模列；例行批的化驗值一定有限，和 _fit_row_labels 的列一一對應）→ 每批取樣的當地時間
    ＋「那一批」，和第⑦⑧關同一種名字。sample_id 是 lab_batches 定的「{化驗項目}@{取樣時間 UTC ISO}#{序號}」；當地時間和 batch_rows
    的 local_time 同一個算法（lb.wall_clock_ns 換成這份資料的時區 res["tz"]，再寫成 %Y-%m-%d %H:%M）。批數和模型的建模批數
    （summary.n_golden）不同、或時間讀不出來 → None（_label_of 寫「建模用的第 i 批」）。"""
    ids = ((recipe or {}).get("split") or {}).get("train_ids")
    tz = res.get("tz")
    n = (res.get("summary") or {}).get("n_golden")
    if not ids or not tz or n is None or len(ids) != int(n):
        return None
    try:
        utc = pd.DatetimeIndex([pd.Timestamp(str(s).rsplit("#", 1)[0].rsplit("@", 1)[1]) for s in ids])
        wall = lb.wall_clock_ns(utc, str(tz))
    except (IndexError, ValueError):
        return None
    return [f"{pd.Timestamp(int(w)).strftime('%Y-%m-%d %H:%M')} 那一批" for w in wall]


def _view_labels(res: dict, recipe=None):
    """validation_view 的批名：第⑧關（記憶體裡還有這個模型與切批）→ _fit_row_labels；歷史分析打開存檔（沒有 _model_tok，recipe＝存檔
    的配方）或模型已被擠掉（用 res["_recipe"]）→ _saved_row_labels；都對不回 → None（_label_of 寫「建模用的第 i 批」）。"""
    if res.get("_model_tok") is not None:
        try:
            return _fit_row_labels(res["_model_tok"], res.get("_cut_tok"))
        except (CacheMiss, KeyError):
            pass
    return _saved_row_labels(res, recipe if recipe is not None else res.get("_recipe"))


def fit_tech_lines(m, labels) -> list:
    """第⑦關建模後的工程細節：兩項距離檢查的白話（SPE_TECH、T2_TECH，字在模型的 spe_note／t2_note）、計算方法版本、留出測試的值最大
    的那一批（施工圖 §3.7 第 4 點；實作者另立成純函式，_bw_fit 與 T-D33 共用；修正回合 1 R5：接在「指標之間的關係」那一行後面）。
    舊模型（第⑦關剛建的模型不會是）照舊 LAB_SPE_ZERO_TECH。"""
    out: list = []
    if getattr(m, "algorithm_", "batch-avm-v1") == "batch-avm-v1":
        if limit_is_zero(m.mspc_.spe_lim_):
            out.append(html.P(LAB_SPE_ZERO_TECH.format(lim=float(m.mspc_.spe_lim_))))
    else:
        out.extend(_check_tech_lines(_spe_note(m), _t2_note(m), _hint_tech(getattr(m, "golden_hint_", None), labels)))
    out.append(html.P(ALGORITHM_LINE.format(text=algorithm_text(getattr(m, "algorithm_", "batch-avm-v1")))))
    return out


def _check_tech_lines(spe_note, t2_note, hint) -> list:
    """工程細節裡兩項距離檢查的三行：SPE_TECH、留出測試的值最大的那一批（R5：屬於「指標之間的關係」，接在它後面）、T2_TECH；沒有的
    不寫。第⑦關（fit_tech_lines）與第⑧關、歷史分析（validation_view）共用。"""
    out: list = []
    if spe_note:
        out.append(html.P(SPE_TECH.format(note=spe_note)))
    if hint:
        out.append(html.P(hint))
    if t2_note:
        out.append(html.P(T2_TECH.format(note=t2_note)))
    return out
# 修正回合 F14：建好模型之後又改勾選（模型用的是評分時那一組，改勾選不會改模型）
SELECT_MODEL_DIFF = "勾選和目前的模型不同，要用新的勾選請重新評分後再建立模型。"
# AF5b 修正回合 F8：建好模型之後又改選「採用哪一組建模」（模型不會跟著換）。修正回合 2 第 5 點：寫在選項正下方的 bw-sel-group-dirty，
# 和 SELECT_MODEL_DIFF（勾選清單下面的 bw-sel-dirty）各自一個元件
SELECT_GROUP_DIFF = "目前的模型是用「{name}」建的；改選組以後，要再按一次「建立模型」才會換。"
# 修正回合 F13：指標多時的整批勾選（420 個指標時，要減到 30 個原本得點 390 下）
BULK_HELP = "指標很多時：先按「全不選」，再選「平均」按「勾選這種統計量」，就只留每個參數的平均。"


def _select_rows(job_tok, cut_tok, gold) -> tuple:
    """第⑦關的前提：第⑤關算完、以化驗切批、第⑥關確認過（伺服器從確認結果重算分割、指紋要相同）。回 (轉換結果, 切批結果,
    建模批在 spans 的位置, split)。

    Raises:
        ValueError、CacheMiss：照 _done_job、_lab_cut、_gold_training_rows（白話；第⑥關的問題都寫「第⑥關」）。
    """
    j = _done_job(job_tok, cut_tok)
    c = _lab_cut(cut_tok)
    rows, split = _gold_training_rows(c, cut_tok, gold)
    return j, c, rows, split


def _select_context(job_tok, cut_tok, split) -> dict:
    """一次第⑦關計算是用哪些東西算的（第⑤關的轉換、切批、建模用的批）：之後建模時要相同才算數。"""
    return {"job": job_tok, "cut": cut_tok, "fingerprint": split["fingerprint"], "train_ids": list(split["train_ids"])}


def select_inputs(job_tok, cut_tok, gold) -> dict:
    """第⑦關要算的東西，**只有建模用的批**（設計 §2.6）：第⑤關全部指標在建模批的值、化驗值、每批的製程列範圍（依時間 5 塊與依月份
    分組拿掉共用製程列的批用）、每批在第②關的第幾個建模區間（「扣各段平均」的段；沒框時一段）、每批取樣時間在這份資料時區的
    年月（依月份分組）。

    Returns:
        dict：X、y、columns、spans、segments、months、ids、times（每批取樣時間，UTC）、timezone、descriptions、context
        （``_select_context``）、framed（第②關有沒有框建模區間；沒框時 segments 全是 0，和「只框一段」分不出來，AF5b 修正回合 F13）。

    Raises:
        ValueError、CacheMiss：照 ``_select_rows``。
    """
    j, c, rows, split = _select_rows(job_tok, cut_tok, gold)
    cols = [str(col) for col in j["xs_cols"]]
    ids = [str(c["batch_ids"][i]) for i in rows]
    br = c["batch_rows"].set_index("sample_id")
    times = pd.DatetimeIndex(br.loc[ids, "sample_time"])
    zone = str(c["rule"]["timezone"])
    return {"X": j["xs"][cols].to_numpy(dtype=float)[rows], "y": np.asarray(c["y"], dtype=float)[rows], "columns": cols,
            "spans": [(int(c["spans"][i][0]), int(c["spans"][i][1])) for i in rows],
            "segments": [-1 if pd.isna(k) else int(k) for k in br.loc[ids, "interval"]],
            "months": list(bo.local_index(times, zone).strftime("%Y-%m")), "ids": ids, "times": times, "timezone": zone,
            "descriptions": dict(j.get("descriptions") or {}), "context": _select_context(job_tok, cut_tok, split),
            "framed": bool((c.get("intervals") or {}).get("modeling"))}


def _long_gap(inputs: dict) -> dict | None:
    """第⑦關的分段提示（設計 §2.6 AF5b 擇定第 3 點，暫定 ``config.select_gap_days_warn``＝7 天）：建模用的批只在一段建模區間裡
    （沒框或只框一段），但相鄰兩批的取樣時間相隔這麼多天以上時，回最長的那一段空檔（天數、前後兩批的當地時間、第②關有沒有框建模
    區間 framed：AF5b 修正回合 F13，沒框時提示不寫「只有一段建模區間」）；否則 None。
    判法把一段當成一種操作條件：中間停過機、只用排除區間挖掉時前後仍算同一段。"""
    if len(set(inputs["segments"])) > 1 or len(inputs["times"]) < 2:
        return None
    t = pd.DatetimeIndex(inputs["times"])
    days = np.diff(t.asi8) / 86_400e9
    i = int(np.argmax(days))
    if days[i] < float(DEFAULT.select_gap_days_warn) - 1e-9:
        return None
    local = bo.local_index(t[[i, i + 1]], inputs["timezone"]).strftime("%Y-%m-%d %H:%M")
    return {"days": float(days[i]), "start": str(local[0]), "end": str(local[1]), "framed": bool(inputs.get("framed"))}


# AF5a 已知限制（交接 README §2.2a「之後」）：150 毫秒內連按兩下時，第二下送出時瀏覽器還沒拿到第一下的結果、鈕也還沒停用，兩下都會
# 開計算。所以伺服器記住同一份資料（同一次轉換、切批、確認的分割）最近一次的計算，那一次還在算就不開新的（鎖住查與記）
_SELECT_START = threading.Lock()
_SELECT_LATEST: MutableMapping = _Lru(20, SELECT_MISSING)


class _SelectRunning(ValueError):
    """同一份資料最近一次的第⑦關計算還在算（SELECT_BUSY）；``tok``＝那一次的 token。畫面遇到連按兩下時改接那一次（見 _bw_sel_start）。"""

    def __init__(self, tok):
        super().__init__(SELECT_BUSY)
        self.tok = tok


def _expert_order(kept: list, features) -> list:
    want = {str(f) for f in features or []}
    if not want:
        raise ValueError("請至少勾一個指標，再按「重新評分」。")
    if not want <= set(kept):
        raise ValueError("勾選的指標裡有不在清單上的：請重新整理這一關再勾。")
    return [col for col in kept if col in want]


def _cand_names(items) -> str:
    """候選清單那幾句的名稱（F2）：前 ``CAND_SHOWN`` 個用「、」接，多的接 ``METHOD_MORE``（「…等 {k} 個」）。不叫 ``_names_text``：
    同名會蓋掉第④關用的那一個（B 必修 2）。"""
    names = [str(v) for v in items or []]
    return "、".join(names[:CAND_SHOWN]) + (METHOD_MORE.format(k=len(names)) if len(names) > CAND_SHOWN else "")


def parse_candidates(text, params) -> dict:
    """F2（試點回報 R-30 第 3 點；§3.5 第 9 點）：貼上的候選清單 → 對上第③關選的參數。每行一個；同一行只取第一個 Tab 之前（Excel 複製
    兩欄時後面是描述）；頭尾空白（含全形空白）去掉；空行略過。先比完全相同；不同時比不分大小寫（casefold），**只有一個參數對得上**
    才算、記進 case_fixed（兩個以上或沒有 → unmatched，不猜）。同一個參數第二次出現（不論完全相同還是大小寫不同）→ 參數名稱記進
    repeated（這一行不再進 case_fixed）。不做全形轉半形或其他正規化（可能把不同的字對到同一個點位；對不上的會照列出來）。

    Returns:
        ``{"matched": 參數（照貼的順序）, "unmatched", "case_fixed", "repeated", "n_names": 非空的行數}``（四個清單都不重複、照第一次
        出現的順序）。
    """
    names = [str(prm) for prm in params]
    exact = set(names)
    folded: dict = {}
    for prm in names:
        folded.setdefault(prm.casefold(), []).append(prm)
    matched: list = []
    unmatched: list = []
    case_fixed: list = []
    repeated: list = []
    n_names = 0
    for line in str(text or "").splitlines():
        name = line.split("\t", 1)[0].strip()
        if not name:
            continue
        n_names += 1
        hit: str | None
        if name in exact:
            hit, fixed = name, False
        else:
            hits = folded.get(name.casefold()) or []
            hit, fixed = (hits[0] if len(hits) == 1 else None), True
        if hit is None:
            if name not in unmatched:
                unmatched.append(name)
            continue
        if hit in matched:
            if hit not in repeated:
                repeated.append(hit)
            continue
        matched.append(hit)
        if fixed and name not in case_fixed:
            case_fixed.append(name)
    return {"matched": matched, "unmatched": unmatched, "case_fixed": case_fixed, "repeated": repeated, "n_names": n_names}


def start_select_job(job_tok, cut_tok, gold, features=None, *, base=None, start=None, candidates=None) -> int:
    """第⑦關的背景計算（設計 §2.6「成本」：背景執行緒＋輪詢，沿用第⑤關）。``base`` 是 None：「計算關係表與成績」——前處理（含疑似
    重複）、關係表、系統的五組（全部、PCA 代表參數、逐步迴歸、成分迴歸、係數縮小，``fs.score_groups``）與推薦；勾選框預設「全部」
    那一組（AF5a：從全部出發），``scores``＝那一組。``base`` 是上一次的 token：「重新評分」——關係表與系統的組沿用（只跟建模用的批有關），只重算
    ``features``（專家那一組）的成績，上一次的專家組留在 ``prev_expert``（四組並列、保留上一組），推薦連專家組一起重算；``start``＝
    專家這一組從哪一組出發（「帶入這一組」記下的，預設全部）；``expert_base``＝評分當時出發那一組的指標（F2）。``candidates``（F2，
    貼上的文字；要有 ``base``）：「匯入候選清單並評分」——對名與清單內的前處理在這裡做，背景只在清單的指標裡另算一次 ``fs.score_groups``
    （多「候選清單的…」五組；系統的組、專家組、歷次評分照留），推薦連它們一起重算；新的清單先放 ``cand_pending``，算成功才換成
    ``candidates``。輸入在這裡（請求的執行緒）先切好；執行緒只算數字、直接寫這份工作的
    狀態，不回頭查快取（快取有上限，算到一半被擠掉時不能在執行緒裡丟例外；比照 start_convert_job）。回 token（``_SELECT``）。

    Raises:
        ValueError、CacheMiss：照 ``select_inputs``；同一份資料的上一次計算還在算（SELECT_BUSY，含連按兩下）、上一次的關係表沒算完
        （SELECT_NO_TABLE）、用的是別次的確認（SELECT_STALE）；沒勾、或勾了清單外的指標（白話）；候選清單沒有 base（CAND_NO_TABLE）、
        是空的（CAND_EMPTY）、都對不上（CAND_NONE）、對上的都沒有指標（CAND_NONE_KEPT）。
    """
    inputs = select_inputs(job_tok, cut_tok, gold)
    pos = {col: i for i, col in enumerate(inputs["columns"])}   # F2：候選清單在請求的執行緒要用
    if candidates is not None and base is None:
        raise ValueError(CAND_NO_TABLE)
    kind = "table" if base is None else ("candidates" if candidates is not None else "rescore")
    state: dict = {"progress": 0, "done": False, "error": None, "context": inputs["context"],
                   "descriptions": inputs["descriptions"], "kind": kind, "history": [],
                   "gap": _long_gap(inputs), "manual_out": _manual_out(cut_tok, gold)}  # manual_out：九關更新 §3.1，只是顯示
    chosen = None
    pool: list = []   # F2：候選清單的指標（prev["kept"] 裡、參數對得上的）
    if base is not None:
        prev = _SELECT[base]
        if not prev.get("done"):
            raise ValueError(SELECT_BUSY)
        if prev.get("relation") is None:
            raise ValueError(SELECT_NO_TABLE)
        if prev.get("context") != inputs["context"]:
            raise ValueError(SELECT_STALE)
    if candidates is not None:
        params = list(dict.fromkeys(_param_of(c) for c in inputs["columns"]))
        parsed = parse_candidates(candidates, params)
        if not parsed["matched"]:
            raise ValueError(CAND_EMPTY if parsed["n_names"] == 0 else
                             CAND_NONE.format(n=parsed["n_names"], names=_cand_names(parsed["unmatched"])))
        matched = set(parsed["matched"])
        pool = [c for c in prev["kept"] if _param_of(c) in matched]
        have = {_param_of(c) for c in pool}
        dropped = [prm for prm in parsed["matched"] if prm not in have]
        if not pool:
            raise ValueError(CAND_NONE_KEPT.format(k=len(parsed["matched"]), names=_cand_names(dropped)))
        pre_c = fs.preprocess(inputs["X"][:, [pos[c] for c in pool]], pool)   # 只在清單裡找幾乎一樣的
        info = {"names": [prm for prm in parsed["matched"] if prm in have], "unmatched": list(parsed["unmatched"]),
                "case_fixed": list(parsed["case_fixed"]), "repeated": list(parsed["repeated"]), "dropped": dropped,
                "features": list(pre_c["auto"]), "duplicates": dict(pre_c["duplicates"]),
                "kept_checks": (prev.get("groups") or {}).get("expert") is not None,
                "n_imports": int((prev.get("candidates") or {}).get("n_imports") or 0) + 1}
        # 專家組、上一次的專家組、歷次評分與勾選框評過的那一組都原樣（不像重新評分那樣把 scores 推進 history）；新的清單先放
        # cand_pending，背景算成功才換成 candidates（不然第 2 份算失敗時 groups 還是第 1 份的、畫面卻印第 2 份的點位）
        state.update(pre=prev["pre"], kept=list(prev["kept"]), relation=prev["relation"], groups=dict(prev.get("groups") or {}),
                     prev_expert=prev.get("prev_expert"), recommend=prev.get("recommend"),
                     expert_start=str(prev.get("expert_start") or "all"), expert_base=prev.get("expert_base"),
                     expert_cands=prev.get("expert_cands"),
                     history=list(prev.get("history") or []), scores=prev.get("scores"), candidates=prev.get("candidates"),
                     cand_pending=info)
    elif base is not None:
        kept = list(prev["kept"])
        chosen = _expert_order(kept, features)
        groups = dict(prev.get("groups") or {})
        # AF5b 修正回合 F11：勾選和目前的專家組相同時（例如只換了出發點再評一次），「上一次」照留原來那組，不被一模一樣的這一次擠掉
        old = groups.get("expert")
        same = old is not None and set(chosen) == {str(col) for col in old.get("features") or []}
        expert_start = str(start or prev.get("expert_start") or "all")
        state.update(pre=prev["pre"], kept=kept, relation=prev["relation"], groups=groups,
                     prev_expert=prev.get("prev_expert") if same else old, recommend=prev.get("recommend"),
                     expert_start=expert_start,
                     history=list(prev.get("history") or []) + ([prev["scores"]] if prev.get("scores") else []),
                     # F2：候選清單照留；專家組評分當時出發那一組的指標（換清單後 expert_changes 照評分當時的起點算，A 建議修 3）
                     candidates=prev.get("candidates"), expert_base=list((groups.get(expert_start) or {}).get("features") or []),
                     # F2 驗證者 2 建議修：評分當時是第幾份候選清單（之後換了清單，scores_view 不再叫人看「候選清單的逐步迴歸」那一列）
                     expert_cands=int((prev.get("candidates") or {}).get("n_imports") or 0))
    key = (job_tok, cut_tok, inputs["context"]["fingerprint"])
    with _SELECT_START:
        last = _SELECT_LATEST.get(key)
        running = _SELECT.get(last) if last is not None else None
        if running is not None and not running.get("done"):
            raise _SelectRunning(last)
        tok = next(_token)
        _SELECT[tok] = state
        _SELECT_LATEST[key] = tok

    def _run():
        try:
            X, y = inputs["X"], inputs["y"]
            tick = lambda f: state.__setitem__("progress", 5 + int(95 * f))  # noqa: E731
            if state["kind"] == "candidates":   # F2：放在 chosen is None 之前（匯入時 features 也是 None）
                info = state["cand_pending"]
                gc = fs.score_groups(X[:, [pos[col] for col in pool]], y, pool, auto=info["features"], spans=inputs["spans"],
                                     months=inputs["months"], progress=tick)
                groups = {**state["groups"], **{"cand_" + g: sc for g, sc in gc.items()}}   # 系統的組與專家組不重算
                skip = ("expert",) if state.get("expert_start") in STEP_STARTS else ()
                state.update(groups=groups, recommend=fs.recommend(groups, skip=skip), candidates=info)
            elif chosen is None:
                pre = fs.preprocess(X, inputs["columns"])
                if not pre["kept"]:
                    raise ValueError(NO_KEPT_TEXT)
                kept_cols = list(pre["kept"])
                Xk = X[:, [pos[col] for col in kept_cols]]
                rel = fs.univariate_table(Xk, y, kept_cols, segments=inputs["segments"])
                state.update(pre=pre, kept=kept_cols, relation=rel, progress=5, expert_start="all")
                groups = fs.score_groups(Xk, y, kept_cols, auto=pre["auto"], spans=inputs["spans"],
                                         months=inputs["months"], progress=tick)
                groups["expert"] = None
                state.update(groups=groups, scores=groups["all"], recommend=fs.recommend(groups))
            else:
                expert = fs.score_feature_set(X[:, [pos[col] for col in chosen]], y, chosen, spans=inputs["spans"],
                                              months=inputs["months"], progress=tick)
                groups = {**state["groups"], "expert": expert}
                # 實作者擇定（待主代理確認）：從逐步迴歸挑的指標出發時，挑的時候看過全部建模用批的化驗值，固定這一組考出來的成績
                # 偏樂觀（走查：逐步迴歸每一輪重挑 R² −0.37，同一組固定考 0.51），不列入推薦；仍可以手動採用
                skip = ("expert",) if state.get("expert_start") in STEP_STARTS else ()   # F2：加候選清單的逐步迴歸
                state.update(groups=groups, scores=expert, recommend=fs.recommend(groups, skip=skip))
            state["done"] = True
        except Exception as e:  # 呈現層：錯誤進面板、不炸 server
            state["error"] = str(e) if isinstance(e, (ValueError, CacheMiss)) else f"{type(e).__name__}: {e}"
            state["done"] = True

    threading.Thread(target=_run, daemon=True).start()
    return tok


def _indicator_name(col: str, descriptions: dict | None = None) -> str:
    param, _, stat = str(col).rpartition("__")
    return indicator_title(param, stat, descriptions or {}) if param else str(col)


def _r(v, digits: int = 3):
    return None if v is None else round(float(v), digits)


def _sign_text(r: dict, within: bool, thr: float) -> str:
    """關係表的正負號：一段時照全期；兩段以上照段內（扣段平均後）寫，和全期方向相反時標出來（AF5b 擇定第 3 點；照全期寫會把段內的
    負相關寫成正，report.md:445 記過這種錯）。AF5b 修正回合 F12（主代理擇定）：那一格照畫面的位數（``_r``，3 位）四捨五入後是 0 時
    寫「—」（顯示 0 卻寫「負」會讓人看錯）；「（全期方向相反）」只標全期和段內的 |等級相關| 都至少 ``thr``（關係表的 0.2）的列——
    兩個都很弱時正負號不同只是雜訊。"""
    v = r["rho_demeaned"] if within else r["rho"]
    if v is None or _r(v) == 0:
        return "—"
    word = "正" if v > 0 else "負"
    full = r["rho"]
    lo = float(thr) - fs.RHO_TOL
    if within and full and (full > 0) != (v > 0) and abs(full) >= lo and abs(v) >= lo:
        return word + "（全期方向相反）"
    return word


def relation_order(rel: dict) -> list:
    """關係表的列順序（設計 §2.6；九關更新 §3.1 從 relation_view 抽出、行為不變，表與「一對一看」的下拉共用同一個排序）：前後期同向的
    在前，再依同向強度（前後兩半夠批時才比）、全期 |等級相關| 由大到小，同分照原順序；全期算不出的排在後面。"""
    rows = rel["rows"]
    halves = bool(rel["available"])
    return sorted(range(len(rows)), key=lambda i: (not rows[i]["stable"],
                                                   -(rows[i].get("strength") or 0.0) if halves else 0.0,
                                                   -abs(rows[i]["rho"]) if rows[i]["rho"] is not None else 1.0, i))


def relation_view(state: dict) -> html.Div:
    """參數與化驗值的關係表（設計 §2.6 第 1 點；AF5b 擇定第 2、3 點）：表頭「前後期同向 k 個指標（完全無關時最多約 M 個、平均約 m
    個；只當參考）」與最強的同向強度 vs T0、白話結論（有指標同向而且高過 T0 才說「可能有關」並列出是哪幾個，只框一段時提醒先分開框；
    否則「目前資料不足以指出哪些參數決定品質」後一定接「這不代表參數都和品質無關」；表裡仍有標「是」的列時加一句不能只憑這張表就當成
    有關）、判法（兩段以上另寫前後半各半自扣）、長空檔提示、疑似重複、前後半排行的一致度與前 10 名重疊（旁寫純碰運氣約幾個）、每個指標
    一列（同向的排前面，再依同向強度、全期 |等級相關|）、表尾那一句。兩段以上時前後半兩欄標「扣各段平均後」，正負號照段內寫、和全期
    相反時標出。前後兩半批數不夠時只列全期的等級相關（AF5a 修正回合 F10）。資料品質旗標（運轉期缺值率、卡值）要等 D6，這一版不顯示。"""
    rel = state.get("relation")
    if rel is None:
        return html.Div()
    null, desc = rel["null"], state.get("descriptions") or {}
    within = bool(rel.get("within"))
    manual = int(state.get("manual_out") or 0)  # 九關更新 §3.1（E7）：只是顯示
    lines = [html.P(f"只用建模用的 {rel['n']} 批（第⑥關確認的合格基準裡、分割點以前的批）；驗證用的批不看。"
                    + (REL_MANUAL.format(m=manual) if manual > 0 else ""), className="pg-help")]
    halves = bool(rel["available"])  # 前後兩半各夠批：判前後期同向、比前後半排行（不夠時只列全期，修正回合 F10）
    times = len(null["shifts"]) or DEFAULT.rank_null_shifts
    gap = state.get("gap")
    told_risk = False  # 結論已經接了 REL_YES_ONE_SEG（括號裡講了「沒有分段時，無關的參數也比較容易…」；AF5b 修正回合 F13）
    if halves:
        lines.append(html.P(REL_COUNT.format(k=rel["k"], M=null["max"], m=null["mean"]),
                            style={"fontWeight": 600, "margin": "4px 0"}))
        lines.append(html.P(REL_TOP.format(best=float(rel.get("max_strength") or 0.0), times=times, t0=float(rel["t0"])),
                            className="pg-help"))
        strong = list(rel.get("strong") or [])
        beats = bool(rel.get("beats_t0"))  # 後端算好的（最強的指標高過 T0），畫面不另判一次
        if beats:
            text = REL_YES.format(count=len(strong), t0=float(rel["t0"]), names="、".join(_indicator_name(c, desc) for c in strong))
            # AF5b 修正回合 F13：有空檔提示時不接——空檔提示已經講了要分開框，而且有日期（同一件事最多講一次）
            if rel["n_segments"] == 1 and not gap:
                text += REL_YES_ONE_SEG
                told_risk = True
            lines.append(wb.notice("結論", text, "warning"))
            if rel["k"] > len(strong):
                lines.append(html.P(REL_NOT_REAL_REST.format(k=rel["k"] - len(strong)), className="pg-help"))
        else:
            # AF5b 修正回合 F4（主代理擇定）：最強的同向強度高過 T0 卻不算前後期同向（有一個等級相關不到門檻）時另寫一句，不能說「沒有
            # 任何指標…高過」（上一行 REL_TOP 才寫了它高過）；比法和後端的 strong 相同：嚴格大於、容許 fs.RHO_TOL 的浮點誤差（修正回合 2：
            # 數學上相等、浮點差最後一位時不算高過）
            weak = (rel.get("max_strength") is not None
                    and float(rel["max_strength"]) > float(rel["t0"]) + fs.RHO_TOL)
            lines.append(wb.notice("結論", REL_NONE_WEAK.format(t0=float(rel["t0"]), thr=rel["min_abs_rho"]) if weak
                                   else REL_NONE.format(t0=float(rel["t0"])), "info"))
            if rel["k"] > 0:  # 修正回合 F12
                lines.append(html.P(REL_NOT_REAL.format(k=rel["k"]), className="pg-help"))
    else:
        lines.append(html.P(REL_FEW.format(n=rel["n"], m=fs.MIN_HALF), style={"fontWeight": 600}))
    lines.append(html.P(REL_HOW.format(thr=rel["min_abs_rho"], times=times), className="pg-help"))
    if halves and within:
        lines.append(html.P(REL_WITHIN, className="pg-help"))
    if halves and rel["n_segments"] == 1:  # 批數不足時表裡沒有「扣各段平均後」那一欄
        lines.append(html.P(REL_ONE_SEG + ("" if told_risk else REL_ONE_SEG_RISK), className="pg-help"))
    if gap:
        lines.append(wb.notice("請留意", (REL_GAP if gap.get("framed") else REL_GAP_UNFRAMED).format(
            days=gap["days"], a=gap["start"], b=gap["end"], warn=DEFAULT.select_gap_days_warn), "warning"))
    rows = rel["rows"]
    if halves and rel["agreement"] is None:
        lines.append(html.P("前後半排行的一致度算不出來（兩半都算得出等級相關的指標不到 3 個）。", className="pg-help"))
    elif halves:
        # 前 N 名重疊：兩半的排名毫無關係時，平均也會重疊 N×N÷（兩半都算得出的指標數）個（修正回合 F12）
        ranked = sum(1 for r in rows if r["rho_first"] is not None and r["rho_second"] is not None)
        lines.append(html.P(f"前後半排行{'（扣各段平均後）' if within else ''}的一致度 {rel['agreement']:.2f}（1＝前後兩半的排名"
                            f"一樣，0＝毫無關係，負的＝相反）；前 {rel['top_n']} 名重疊 {rel['top_overlap']} 個（純碰運氣約 "
                            f"{rel['top_n'] * rel['top_n'] / max(ranked, 1):.1f} 個）。", className="pg-help"))
    pre = state.get("pre") or {}
    dropped = pre.get("dropped") or {}
    if dropped:
        lines.append(html.P("這些指標在建模用的批裡算不出來（有缺值，例如變異係數遇到平均接近 0）或幾乎不變，不列入關係表、也不能"
                            "勾來評分：" + "、".join(_indicator_name(col, desc) for col in dropped) + "。", className="pg-help"))
    dups = pre.get("duplicates") or {}
    if dups:  # 走查：60 個參數時變異係數常和標準差幾乎一樣（平均遠離 0、變動小），一列寫完全部會很長，只列前幾對
        items = list(dups.items())
        pairs = "、".join(f"{_indicator_name(col, desc)}和{_indicator_name(d['of'], desc)}（{d['r']:+.4f}）"
                         for col, d in items[:DUP_SHOWN])
        if len(items) > DUP_SHOWN:
            pairs += f"…等 {len(items)} 個（全部寫在表裡「幾乎一樣」那一欄）"
        lines.append(html.P(REL_DUP.format(thr=DEFAULT.select_dup_min_abs_r, pairs=pairs), className="pg-help"))
    opposite = False
    data = []
    for i in relation_order(rel):
        r = rows[i]
        param = str(r["column"]).rpartition("__")[0]
        sign = _sign_text(r, within and halves, rel["min_abs_rho"])
        opposite = opposite or sign.endswith("（全期方向相反）")
        item = {"name": _indicator_name(r["column"]), "desc": desc.get(param, ""), "rho": _r(r["rho"]), "sign": sign,
                "n": r["n"]}
        if halves:
            item.update(first=_r(r["rho_first"]), second=_r(r["rho_second"]), demeaned=_r(r["rho_demeaned"]),
                        strength=_r(r.get("strength")), stable="是" if r["stable"] else "否")
        if dups:
            d = dups.get(str(r["column"]))
            item["dup"] = f"和{_indicator_name(d['of'], desc)}幾乎一樣" if d else ""
        data.append(item)
    names = REL_WITHIN_NAMES if within and halves else {}
    table = dash_table.DataTable(
        data=data, columns=[{"name": names.get(key, label), "id": key, **({"type": "numeric"} if key in _REL_NUMERIC else {})}
                            for key, label in REL_COLUMNS
                            if (halves or key not in _REL_HALVES) and (dups or key != "dup")],
        page_size=20, sort_action="native", style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "whiteSpace": "normal", "height": "auto", "fontSize": "12px", "minWidth": "56px"})
    notes = [html.P(REL_RHO_HELP, className="pg-help")]
    if within and halves:
        notes.append(html.P(REL_OPPOSITE if opposite else REL_OPPOSITE.split("。")[0] + "。", className="pg-help"))
    return html.Div([*lines, *notes, html.P(PAIR_HINT, className="pg-help"), table,
                     html.P(REL_BLANK if halves else REL_BLANK_FULL, className="pg-help"),
                     html.P(REL_FOOT, style={"fontWeight": 600, "marginTop": "6px"})])


# ---------- 第⑦關：一對一看（九關更新 §3.1；使用者 2026-11-10：一對一顯示化驗值和統計特徵、放第⑦關、驗證批不畫） ----------
# 一個指標對著化驗值看：時間對照（上下兩格、共用時間軸）、散佈圖（每點一批）與每批一列的數字表。資料只從 select_inputs 取（只有建模
# 用的批）：驗證用的批的化驗值與製程資料不進這一區的任何圖、表與數字（第⑧關才是沒看過的考題）。圖旁的數字與判讀只讀第⑦關那次計算
# 存下來的關係表那一列，畫圖時不另算相關；「扣掉各段平均後」和後端算「全期扣各段平均後」那一欄同一個算式（fs._demean、
# fs._segment_index，src 不動）。不畫趨勢線、不印直線的 R²、不裁離群點；不留工具列（不能框選：這張圖不能被當成可以排除批的圖）。
PAIR_TITLE = "一對一看：一個指標和化驗值"
PAIR_PROMPT = "算完關係表後，可以在這裡選一個指標，對著化驗值看圖和每一批的數字。"
PAIR_HINT = "想對著化驗值看某一個指標的圖：往下到「一對一看」。"  # 關係表上方（修正回合 1：畫面整句沒有外引號，用「」）
PAIR_NOT_IN_TABLE = "這個指標不在上面的關係表裡（在建模用的批裡算不出來或幾乎不變）：請在上面重新選一個。"
PAIR_MODE_OPTIONS = [{"label": " 扣掉各段平均後（和關係表同一種看法）", "value": "demeaned"}, {"label": " 原值", "value": "raw"}]
PAIR_HIDDEN = {"display": "none"}  # 兩段以上而且判得出前後半才顯示切換（pair_by_segment），其餘用這個藏起來
PAIR_SHOWN = {"fontSize": "13px", "margin": "4px 0"}
PAIR_DROPDOWN_LABELS = {"search": "打參數名或點位描述找", "clear_search": "清除搜尋", "no_options_found": "找不到符合的參數"}
PAIR_ONLY_TRAIN = "只畫建模用的 {n} 批；驗證用的批不畫（留給第⑧關考試）。"
PAIR_FEW = "點少時巧合也會排成一條斜線，這張圖只能當參考。"  # 建模用的批少於 GOLD_SUGGEST_MIN 時
# 判讀（只讀關係表那一列，擇一）。查核者補的洞（E1）：「方向一樣、只是有一段太弱」的列不得寫成方向相反
PAIR_STRONG = "前後期同向，同向強度 {a} 高過完全無關時的最高值 {b}：可能有關，還不是確定，要和下面依時間的成績一起看。"
PAIR_STABLE = ("前後期同向，但同向強度 {a} 沒有高過完全無關時的最高值 {b}：完全無關的資料也常出現這麼像的圖，不能只憑這張圖當成"
               "有關。")
PAIR_WEAK = "前半期、後半期方向一樣，但至少有一段的關係太弱（等級相關不到 {thr:g}），不算前後期同向。"
PAIR_OPPOSITE = "前半期和後半期的方向相反：圖上看起來的關係，前後對不上。"
# 實作者擇定（偏離設計的六句，待主代理確認）：同向強度是 0、前半期與後半期卻同號時，不同的是全期（扣各段平均後）那一個；照設計寫「前半
# 期和後半期的方向相反」就和同一行印的數字對不上
PAIR_WHOLE_OFF = "前半期、後半期方向一樣，但{whole}的方向和它們不同，不算前後期同向。"
PAIR_MISSING = "這個指標有一段算不出等級相關，判不出。"
# 修正回合 1（V1-S3 第 2 點）：前半期或後半期照畫面位數是 0 時（0 沒有方向）；不寫「方向相反」，也不寫「方向一樣」
PAIR_ZERO = "前半期或後半期看不出方向（等級相關是 0），不算前後期同向。"
PAIR_FEW_HALVES = "建模用的批太少，判不出前後期是不是同向；點少時巧合也會排成一條斜線。"
# 修正回合 1（第 15 點）：預設的散佈圖是扣各段平均後的，「只看全部的點」會被讀成那一張；寫明是原值的
PAIR_FLIP = ("表上這一列標「全期方向相反」：不扣段平均時（全期）的方向剛好相反，段與段之間的水準差和段內的關係方向不同，只看原值的"
             "全部的點會把方向看反。")
PAIR_WARN = ("提醒：看圖挑出來的指標，這一關的成績會偏好看，準不準以第⑧關為準。離群的批請先查紀錄，查得到原因才回第⑥關排除；只因為"
             "不合趨勢就排除，連無關的參數也會被排成有關。")
PAIR_MIXED = "各種顏色合起來的走向，可能和同一種顏色裡面的走向相反；關係表比的是同一段裡面。"  # 兩段以上、散佈圖畫原值時
PAIR_HOW_MOVE = ("兩格一起升降不一定有關：很多參數會一起跟著負載、季節或開停機變。兩格同一天前後一起跳一階，多半是換了操作條件，請回"
                 "第②關把前後分開框。")
# 修正回合 1（V1-S3 第 1 點）：只寫原值範圍（原本另寫「差約 N%」：平均接近 0 時印出上萬 %，零點是人定的單位時也沒有意義）
PAIR_HOW_SCALE = "兩格的刻度各自放大，小變化看起來也會很大：變化多大請看座標上的數字。這個指標在建模用的批裡從 {lo} 到 {hi}。"
PAIR_HOW_COLOR = "顏色與形狀：藍色圓點＝前半期（較早的 {a} 批）、橘色菱形＝後半期（較晚的 {b} 批），切法和關係表的前半期、後半期相同。"
PAIR_HOW_ONE_COLOR = "建模用的批太少、判不出前後半，點都是同一種顏色。"
PAIR_HOW_SEGS = "散佈圖選「原值」時，顏色改成第②關的第幾段建模區間，灰色＝不在任何建模區間；形狀照樣是前半期圓點、後半期菱形。"
PAIR_HOW_WITHIN = ("框了兩段以上：關係表的前半期、後半期兩個數字是各半自己扣平均算的；跨前後半的那一段如果自己在漂，圖上兩種顏色和表"
                   "的這兩個數字會差比較多。散佈圖選「扣掉各段平均後」時，全部的點一起算就是表的「全期扣各段平均後」。")
PAIR_TABLE_HEAD = "只列建模用的 {n} 批（驗證用的批不列）；和上面兩張圖同一份資料。點欄名可以排序。"
# 前半期／後半期（判不出時單色）：名稱、顏色、形狀
_PAIR_HALF = {"first": ("前半期", "#2563eb", "circle"), "second": ("後半期", "#ea580c", "diamond"), None: ("建模用", _ACCENT, "circle")}
_PAIR_OFF_SEG = "#94a3b8"  # 不在任何建模區間（段號 −1）


def pair_choices(state: dict) -> dict:
    """「一對一看」兩個下拉的內容（九關更新 §3.1）：只列關係表裡有的指標；參數照它在關係表排最前面的那一列的先後，每個參數的統計量
    照它們在關係表的先後（``relation_order``）。回 {參數: [統計量…]}（順序就是下拉的順序）；還沒有關係表時是空的。"""
    rel = state.get("relation") or {}
    rows = rel.get("rows") or []
    out: dict = {}
    if rows:
        for i in relation_order(rel):
            param, _, stat = str(rows[i]["column"]).rpartition("__")
            out.setdefault(param, []).append(stat)
    return out


def pair_param_options(state: dict, units: dict | None = None) -> list:
    """「製程參數」下拉的選項：字用 ``bo.param_label``（名稱（描述，單位））、不在後面加任何標記。"""
    desc = state.get("descriptions") or {}
    return [{"label": bo.param_label(p, desc, units or {}), "value": p} for p in pair_choices(state)]


def pair_stat_options(state: dict, param) -> list:
    """「統計量」下拉的選項：這個參數在關係表裡有的統計量（中文），照表的先後；第一個就是這個參數排最前面的那一種。"""
    return [{"label": STAT_ZH.get(s, s), "value": s} for s in pair_choices(state).get(param, [])]


def _pair_units(cut_tok) -> dict:
    """參數的單位（配方記的）；切批結果被擠掉時沒有單位（選項照樣列）。"""
    c = _CUT.get(cut_tok) if cut_tok is not None else None
    return dict((((c or {}).get("recipe") or {}).get("features") or {}).get("units") or {})


def pair_data(select_tok, param, stat, job_tok, cut_tok, gold) -> dict:
    """「一對一看」的資料（九關更新 §3.1）：**只有建模用的批**——從 ``select_inputs`` 取（驗證用的批的化驗值與製程資料不進來），而且
    要和第⑦關這次計算（``_SELECT[select_tok]``）用的是同一批：context 不同就寫 SELECT_STALE、不畫。不另算相關：數字只讀這次計算存下來
    的關係表那一列。

    Returns:
        dict：column、param、stat、row（關係表那一列）、rel（關係表）、gap（長空檔提示）、n、x（指標原值）、y（化驗值）、x_dev、y_dev
        （和所在那一段平均的差：和後端算「全期扣各段平均後」同一個算式 ``fs._demean``，段照 ``fs._segment_index``）、half（每批 'first'／
        'second'，切法同後端：前 ``n_first`` 批；判不出前後半時 None）、seg（第②關的第幾個建模區間，0 起；−1＝不在任何建模區間）、
        framed、times（取樣時間，UTC）、local（當地 YYYY-MM-DD HH:MM）、clock（時間的說明）、stats（這個參數在關係表裡有的統計量）、
        others（統計量 → 每批的值，數字表用）、descriptions、unit（參數的單位）、lab_unit（化驗值的單位）。

    Raises:
        ValueError、CacheMiss：還沒算出關係表或沒選指標（PAIR_PROMPT）、這次計算被擠掉（SELECT_MISSING）、第⑤⑥關改過（SELECT_STALE）、
        指標不在關係表裡（PAIR_NOT_IN_TABLE）；其餘照 ``select_inputs``（CUT_MISSING、JOB_MISSING、GOLD_STALE…）。
    """
    if select_tok is None:
        raise ValueError(PAIR_PROMPT)
    st = _SELECT[select_tok]
    rel = st.get("relation")
    if rel is None or not param or not stat:
        raise ValueError(PAIR_PROMPT)
    inputs = select_inputs(job_tok, cut_tok, gold)
    if st.get("context") != inputs["context"]:
        raise ValueError(SELECT_STALE)
    col = f"{param}__{stat}"
    row = next((r for r in rel["rows"] if str(r["column"]) == col), None)
    pos = {str(c): j for j, c in enumerate(inputs["columns"])}
    if row is None or col not in pos:
        raise ValueError(PAIR_NOT_IN_TABLE)
    y = np.asarray(inputs["y"], dtype=float)
    n = int(y.size)
    if n != int(rel["n"]):  # context 相同時一定相同（防呆）
        raise ValueError(SELECT_STALE)
    X = inputs["X"]
    x = np.asarray(X[:, pos[col]], dtype=float)
    seg = [int(s) for s in inputs["segments"]]
    groups = fs._segment_index(np.asarray(seg), n)
    h = int(rel["n_first"])
    stats = [s for s in pair_choices(st).get(str(param), []) if f"{param}__{s}" in pos]
    c = _CUT.get(cut_tok) or {}
    times = pd.DatetimeIndex(inputs["times"])
    return {"column": col, "param": str(param), "stat": str(stat), "row": row, "rel": rel, "gap": st.get("gap"), "n": n,
            "x": x, "y": y, "x_dev": fs._demean(x, groups), "y_dev": fs._demean(y, groups),
            "half": [("first" if i < h else "second") if rel["available"] else None for i in range(n)],
            "seg": seg, "framed": bool(inputs.get("framed")), "times": times,
            "local": [str(t) for t in bo.local_index(times, inputs["timezone"]).strftime("%Y-%m-%d %H:%M")],
            "clock": _clock(c), "stats": stats,
            "others": {s: np.asarray(X[:, pos[f"{param}__{s}"]], dtype=float) for s in stats},
            "descriptions": dict(inputs.get("descriptions") or {}), "unit": _pair_units(cut_tok).get(str(param)),
            "lab_unit": (c.get("source") or {}).get("unit")}


def _pair_num(v) -> str:
    """關係表那一格的數字，照畫面的位數（``_r``，3 位；DataTable 照數字原樣顯示，−0 顯示成 0）。"""
    if v is None:
        return "—"
    r = _r(v)
    return format(0.0 if r == 0 else r, "g")


def pair_numbers(row: dict, rel: dict) -> str:
    """圖旁第 2 行的前半：關係表裡這一列的數字（同一個來源、同樣位數、同樣的欄名）。前後兩半批數不夠時只有全期那個數。"""
    if not rel.get("available"):
        return f"關係表裡這一列：全期等級相關 {_pair_num(row['rho'])}。"
    within = bool(rel.get("within"))
    names = REL_WITHIN_NAMES if within else {}
    parts = [f"全期等級相關 {_pair_num(row['rho'])}", f"{names.get('first', '前半期')} {_pair_num(row['rho_first'])}",
             f"{names.get('second', '後半期')} {_pair_num(row['rho_second'])}"]
    if within:
        parts.append(f"{names['demeaned']} {_pair_num(row['rho_demeaned'])}")
    parts += [f"前後期同向：{'是' if row['stable'] else '否'}",
              f"同向強度 {_pair_num(row.get('strength'))}，完全無關時最高 {_pair_num(rel.get('t0'))}"]
    return "關係表裡這一列：" + "、".join(parts) + "。"


def pair_verdict(row: dict, rel: dict, gap=None) -> str:
    """圖旁第 2 行的判讀：只讀關係表那一列（後端判好的 stable、strong、strength），擇一——批數不夠判不出、有一段算不出、可能有關
    （建模用的批只落在一段而且沒有空檔提示時接 REL_YES_ONE_SEG，同 relation_view）、判同向但沒高過完全無關時的最高值、前半期或後半期
    照畫面位數是 0（PAIR_ZERO，修正回合 1；修正回合 2 移到「太弱」前面：後端算出的 0 常是浮點誤差的極小值，和另兩個數同號時同向強度
    是極小的正數，排在後面就被「方向一樣」接走，和畫面印的 0 對不上；判同向的列每個數都至少 0.2，不受影響）、方向一樣但太弱、前後半
    方向相反（前後半同號、不同的是全期那一個時改寫 PAIR_WHOLE_OFF）；表上那一列標「全期方向相反」時再多一句。"""
    if not rel.get("available"):
        return PAIR_FEW_HALVES
    r1, r2, rd = row.get("rho_first"), row.get("rho_second"), row.get("rho_demeaned")
    a, b = _pair_num(row.get("strength")), _pair_num(rel.get("t0"))
    if r1 is None or r2 is None or rd is None:
        text = PAIR_MISSING
    elif str(row["column"]) in {str(c) for c in rel.get("strong") or []}:
        text = PAIR_STRONG.format(a=a, b=b) + (REL_YES_ONE_SEG if rel.get("n_segments") == 1 and not gap else "")
    elif row.get("stable"):
        text = PAIR_STABLE.format(a=a, b=b)
    elif _r(r1) == 0 or _r(r2) == 0:  # 修正回合 1（V1-S3）：照畫面位數（_pair_num 同一個 _r）是 0：沒有方向（修正回合 2 移到這裡）
        text = PAIR_ZERO
    elif float(row.get("strength") or 0.0) > 0:
        text = PAIR_WEAK.format(thr=rel["min_abs_rho"])
    elif r1 != 0 and r2 != 0 and (r1 > 0) == (r2 > 0):
        text = PAIR_WHOLE_OFF.format(whole="全期扣各段平均後" if rel.get("within") else "全期")
    else:
        text = PAIR_OPPOSITE
    if _sign_text(row, bool(rel.get("within")), rel["min_abs_rho"]).endswith("（全期方向相反）"):
        text += PAIR_FLIP
    return text


def _pair_unit(d: dict) -> str | None:
    """指標的單位：平均、中位數、最大、最小、標準差、全距和原始讀值同單位；變異係數沒有單位；筆數是筆。"""
    if d["stat"] in LEVEL_STATS + SPREAD_STATS:
        return d.get("unit") or None
    return "筆" if d["stat"] == "count" else None


def _pair_axis(d: dict) -> str:
    unit = _pair_unit(d)
    return f"{d['param']} 的{STAT_ZH.get(d['stat'], d['stat'])}" + (f"（{unit}）" if unit else "")


def _pair_lab_axis(d: dict) -> str:
    return "化驗值" + (f"（{d['lab_unit']}）" if d.get("lab_unit") else "")


def _pair_seg_name(seg: int, framed: bool) -> str:
    if not framed:
        return "整份資料一段"
    return f"建模區間 {seg + 1}" if seg >= 0 else "不在任何建模區間"


def _pair_tag(d: dict, i: int) -> str:
    """滑過時寫的「前半期｜建模區間 1」（參數名與描述不拼進 hovertemplate：名稱裡的 % 或大括號會被當成格式）。"""
    half = _PAIR_HALF[d["half"][i]][0] if d["half"][i] else ""
    return "｜".join(t for t in (half, _pair_seg_name(d["seg"][i], d["framed"])) if t)


def _pair_halves(d: dict) -> list:
    """[(前半期／後半期／建模用, 這一組批的位置)]，判不出前後半時只有一組。"""
    keys = ("first", "second") if d["rel"].get("available") else (None,)
    return [(k, [i for i in range(d["n"]) if d["half"][i] == k]) for k in keys]


def _pair_half_name(key, count: int) -> str:
    word = {"first": "較早的 ", "second": "較晚的 "}.get(key or "", "")
    return f"{_PAIR_HALF[key][0]}（{word}{count} 批）"


def pair_time_figure(d: dict) -> go.Figure:
    """圖 1 時間對照（九關更新 §3.1）：上格＝這個指標每一批的值（一律原值、原單位），下格＝化驗值，共用一條取樣時間軸（當地）；點加
    細線，段與段之間、相隔 ``select_gap_days_warn`` 天以上（和第⑦關的空檔提示同一個門檻）不連線；顏色與形狀＝前半期／後半期（判不出
    時單色）。資料只有建模用的批，所以右端就是最後一個建模用的批。滑過某一批時兩格同時標出那一批：兩格用同一條 x 軸、兩個疊著的
    y 軸（hovermode x unified＋hoversubplots axis；畫面 NOT VERIFIED）。"""
    n = int(d["n"])
    t = pd.DatetimeIndex(d["times"])
    days = np.diff(t.asi8) / 86_400e9 if n > 1 else np.zeros(0)
    warn = float(DEFAULT.select_gap_days_warn) - 1e-9
    lx: list = []
    ltop: list = []
    lbot: list = []
    for i in range(n):
        if i and (d["seg"][i] != d["seg"][i - 1] or days[i - 1] >= warn):
            lx.append(None)
            ltop.append(None)
            lbot.append(None)
        lx.append(d["local"][i])
        ltop.append(float(d["x"][i]))
        lbot.append(float(d["y"][i]))
    fig = go.Figure()
    for vals, axis in ((ltop, "y"), (lbot, "y2")):
        fig.add_trace(go.Scatter(x=lx, y=vals, mode="lines", line={"color": "#cbd5e1", "width": 1}, hoverinfo="skip",
                                 showlegend=False, xaxis="x", yaxis=axis))
    for key, idx in _pair_halves(d):
        _word, color, symbol = _PAIR_HALF[key]
        name = _pair_half_name(key, len(idx))
        tags = [_pair_tag(d, i) for i in idx]
        for vals, axis, tmpl in ((d["x"], "y", "指標 %{y:.4g}｜%{customdata}<extra></extra>"),
                                 (d["y"], "y2", "化驗值 %{y:.4g}<extra></extra>")):
            fig.add_trace(go.Scatter(x=[d["local"][i] for i in idx], y=[float(vals[i]) for i in idx], mode="markers", name=name,
                                     legendgroup=str(key), showlegend=axis == "y", customdata=tags, hovertemplate=tmpl,
                                     marker={"color": color, "symbol": symbol, "size": 7, "opacity": 0.75},
                                     xaxis="x", yaxis=axis))
    # 修正回合 1（V3-S6 第 2 點）：上格只有約 150 像素高，整個指標名當縱軸標題會凸出圖外、伸進下格——縱軸只寫「指標（單位）」，
    # 完整的指標名放上格的小標
    # 修正回合 2（R2-M1）：小標（12 級字、約 15 像素高）貼在上格正上方，圖例原本在 y＝1.1 往下排、和小標的字疊 3～4.5 像素；上邊界加大
    # 放圖例。修正回合 3（RV2-S1）：圖例釘在整張圖的上緣（yref container、y 1、往下排），不跟圖區的高走——照圖區的高算位置時，視窗先
    # 窄後寬、圖例由兩列變回一列後 plotly 仍用舊的上邊界放圖例，整個壓到小標。上邊界 56 放得下一列圖例（約 29 像素）加小標；圖例折成
    # 兩列時 plotly 自己把上邊界撐大
    unit = _pair_unit(d)
    height, margin = 440, {"l": 64, "r": 10, "t": 56, "b": 40}
    fig.update_layout(height=height, hovermode="x unified", hoversubplots="axis", margin=margin,
                      xaxis={"anchor": "y2", "title": {"text": "取樣時間" + str(d.get("clock") or "")},
                             "hoverformat": "%Y-%m-%d %H:%M"},
                      yaxis={"domain": [0.56, 1.0], "title": {"text": "指標" + (f"（{unit}）" if unit else "")}},
                      yaxis2={"domain": [0.0, 0.44], "anchor": "x", "title": {"text": _pair_lab_axis(d)}},
                      legend={"orientation": "h", "x": 0, "yref": "container", "y": 1, "yanchor": "top"},
                      annotations=[{"text": _pair_axis(d), "xref": "paper", "yref": "paper", "x": 0, "y": 1.0,
                                    "xanchor": "left", "yanchor": "bottom", "showarrow": False, "font": {"size": 12}}])
    return fig


def pair_by_segment(rel: dict) -> bool:
    """「一對一看」要不要照段來看（切換、扣各段平均後、依段上色、段的說明）：兩段以上**而且**判得出前後半——和關係表的 ``within and
    halves`` 同一個條件（修正回合 1，V1-S1）。判不出前後半時關係表只列「全期等級相關」（原值），圖也只畫原值、單色。"""
    return bool(rel.get("within")) and bool(rel.get("available"))


def pair_scatter_figure(d: dict, mode: str | None = "demeaned") -> go.Figure:
    """圖 2 散佈圖（九關更新 §3.1）：每點一批，橫軸這個指標、縱軸化驗值；點半透明、不裁離群點、不畫趨勢線。只有一段（或判不出前後
    半，``pair_by_segment``）：原值，顏色與形狀＝前半期／後半期（判不出時單色）。兩段以上、``mode`` 不是 "raw"（預設）：兩軸都是「和
    所在那一段平均的差」（和後端「全期扣各段平均後」同一個算式），顏色與形狀＝前半期／後半期。兩段以上、"raw"：原值，顏色＝第幾段
    建模區間（8 色輪流；不在任何建模區間是灰色），形狀照樣是前半期／後半期。"""
    n = int(d["n"])
    within = pair_by_segment(d["rel"])
    dev = within and mode != "raw"
    xs, ys = (d["x_dev"], d["y_dev"]) if dev else (d["x"], d["y"])
    groups: list = []  # (名稱, 顏色, 每點的形狀, 位置)
    if within and not dev:
        for s in sorted(set(d["seg"]), key=lambda k: (k < 0, k)):
            idx = [i for i in range(n) if d["seg"][i] == s]
            color = bo.PRODUCT_COLORS[s % len(bo.PRODUCT_COLORS)] if s >= 0 else _PAIR_OFF_SEG
            groups.append((f"{_pair_seg_name(s, d['framed'])}（{len(idx)} 批）", color,
                           [_PAIR_HALF[d["half"][i]][2] for i in idx], idx))
    else:
        for key, idx in _pair_halves(d):
            groups.append((_pair_half_name(key, len(idx)), _PAIR_HALF[key][1], [_PAIR_HALF[key][2]] * len(idx), idx))
    tmpl = ("%{customdata[0]}<br>指標 %{customdata[1]:.4g}" + ("，和這一段平均差 %{customdata[2]:+.4g}" if dev else "")
            + "<br>化驗值 %{customdata[3]:.4g}" + ("，和這一段平均差 %{customdata[4]:+.4g}" if dev else "")
            + "<br>%{customdata[5]}<extra></extra>")
    fig = go.Figure()
    for name, color, symbols, idx in groups:
        fig.add_trace(go.Scatter(x=[float(xs[i]) for i in idx], y=[float(ys[i]) for i in idx], mode="markers", name=name,
                                 marker={"color": color, "symbol": symbols, "size": 8, "opacity": 0.6},
                                 customdata=[[d["local"][i], float(d["x"][i]), float(d["x_dev"][i]), float(d["y"][i]),
                                              float(d["y_dev"][i]), _pair_tag(d, i)] for i in idx],
                                 hovertemplate=tmpl))
    gap = "：和這一段的平均差多少"
    fig.update_layout(height=400, margin={"l": 64, "r": 10, "t": 36, "b": 48}, legend={"orientation": "h", "x": 0, "y": 1.12},
                      xaxis={"title": {"text": _pair_axis(d) + (gap if dev else "")}},
                      yaxis={"title": {"text": _pair_lab_axis(d) + (gap if dev else "")}})
    return fig


def _pair_how(d: dict) -> list:
    """「怎麼看這兩張圖」（收合）的每一段。"""
    x = np.asarray(d["x"], dtype=float)
    lo, hi = float(x.min()), float(x.max())
    unit = _pair_unit(d)
    rel = d["rel"]
    lines = [PAIR_HOW_MOVE, PAIR_HOW_SCALE.format(lo=f"{lo:.4g}", hi=f"{hi:.4g}" + (f" {unit}" if unit else "")),
             PAIR_HOW_COLOR.format(a=rel["n_first"], b=rel["n_second"]) if rel.get("available") else PAIR_HOW_ONE_COLOR]
    if pair_by_segment(rel):  # 修正回合 1（V1-S1）：判不出前後半時表裡沒有「各半自己扣平均」的兩欄，不寫
        lines += [PAIR_HOW_SEGS, PAIR_HOW_WITHIN]
    return lines + [REL_FOOT]


def _pair_table(d: dict):
    """每批一列的數字表（收合；「一對一」的另一種讀法：一筆化驗值配它那一批的統計量）：只列建模用的批，每頁 20 列、可排序、不加匯出。"""
    def sig(v) -> float:
        return float(f"{float(v):.6g}")

    stats = list(d["stats"])
    cols = ([("time", "取樣時間" + str(d.get("clock") or "")), ("y", _pair_lab_axis(d)), ("half", "前半期或後半期"),
             ("seg", "第幾段")] + [(f"s_{s}", f"{d['param']} 的{STAT_ZH.get(s, s)}") for s in stats])
    data = []
    for i in range(int(d["n"])):
        item: dict = {"time": d["local"][i], "y": sig(d["y"][i]),
                      "half": _PAIR_HALF[d["half"][i]][0] if d["half"][i] else "—",
                      "seg": _pair_seg_name(d["seg"][i], d["framed"])}
        item.update({f"s_{s}": sig(d["others"][s][i]) for s in stats})
        data.append(item)
    return dash_table.DataTable(
        data=data, columns=[{"name": name, "id": key, **({"type": "numeric"} if key == "y" or key.startswith("s_") else {})}
                            for key, name in cols],
        page_size=20, sort_action="native", style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "whiteSpace": "normal", "height": "auto", "fontSize": "12px", "minWidth": "56px"})


def pair_view(d: dict, mode: str | None = "demeaned") -> html.Div:
    """「一對一看」的輸出區（九關更新 §3.1）：圖旁常駐三行（只畫哪些批；關係表這一列的數字與一句判讀；看圖挑指標與排除批的提醒）、
    時間對照與散佈圖（上下排、不留工具列）、兩段以上畫原值時的一句、「怎麼看這兩張圖」與「看這個參數每一批的數字」（都收合）。"""
    rel, n = d["rel"], int(d["n"])
    framed = pair_by_segment(rel)  # 修正回合 1（V1-S1）：判不出前後半時一律畫原值、不寫段的那一句
    dev = framed and mode != "raw"
    head = PAIR_ONLY_TRAIN.format(n=n) + (PAIR_FEW if n < GOLD_SUGGEST_MIN and rel.get("available") else "")
    out: list = [html.P(head, className="pg-help"),
                 html.P(pair_numbers(d["row"], rel) + pair_verdict(d["row"], rel, d.get("gap")), style=PAIR_SHOWN),
                 html.P(PAIR_WARN, className="pg-help"),
                 dcc.Graph(figure=pair_time_figure(d), config={**wb.GRAPH_CONFIG, "displayModeBar": False}),
                 dcc.Graph(figure=pair_scatter_figure(d, mode), config={**wb.GRAPH_CONFIG, "displayModeBar": False},
                           style={"maxWidth": "560px"})]
    if framed and not dev:
        out.append(html.P(PAIR_MIXED, className="pg-help"))
    out.append(html.Details([html.Summary("怎麼看這兩張圖"), *[html.P(t) for t in _pair_how(d)]],
                            className="pg-optional-tools pg-help"))
    out.append(html.Details([html.Summary("看這個參數每一批的數字"), html.P(PAIR_TABLE_HEAD.format(n=n)), _pair_table(d)],
                            className="pg-optional-tools pg-help"))
    return html.Div(out)


def selection_count(chosen, options) -> str:
    """專家勾選清單上方「目前勾了 N 個指標（M 個參數）」（九關更新 §3.1，D9）；還沒算關係表（清單是空的）時不寫。"""
    if not options:
        return ""
    cols = [str(c) for c in chosen or []]
    return SELECT_COUNT.format(k=len(cols), m=len({c.rpartition("__")[0] for c in cols}))


def _manual_out(cut_tok, gold) -> int:
    """第⑥關被人工排除（框選、手動）的批裡，建模側（分割點以前）有幾批（九關更新 §3.1，E7；只是顯示）。依化驗值篩選、曲線不平穩的
    與驗證側的不算；化驗錯誤（F1）也是在第⑥關由人框選排除的，算。"""
    why = dict((gold or {}).get("excluded") or {})
    if not why:
        return 0
    g = gold_candidates(cut_tok)
    side = dict(zip(g["ids"], g["side"]))
    return sum(1 for s, r in why.items() if r in ("box", "manual", "lab_error") and side.get(str(s)) == "train")


def _vs(model: float, base: float) -> str:
    """模型的 RMSE 和某個基準比：小幾 %／大幾 %（差不到 0.5% 寫差不多）。第⑦關的成績表、第⑧關與審查頁的成績都用它。

    AF7（施工圖 W3c §3.3 第 1 點、§1.4 第 11 點）兩個理由：(1) 差 0.5% 以上一律至少寫 1%（原本四捨五入會印出「大 0%」「小 0%」，
    把數字講到另一側）；(2)「小」那一邊無條件捨去：印「小 10%」一定是 skill_verdict 的「贏 10%」（原本 0.9049 會印「小 10%」、
    結論卻是沒贏）；1e-9 是浮點容許——0.9÷1.0 算出來是 0.0999999…，不加會印成「小 9%」。「大」那一邊照舊四捨五入。代價是有意的：
    「小」那一邊約一半的值比原本少印 1（例如 0.764 原本「小 24%」、現在「小 23%」）。"""
    if not base:
        return "沒辦法比（基準的誤差是 0）"
    d = (float(model) - float(base)) / float(base)
    if abs(d) < 0.005:
        return "差不多"
    if d < 0:
        return f"小 {max(1, math.floor(abs(d) * 100 + 1e-9))}%"
    return f"大 {max(1, round(abs(d) * 100))}%"


def _cell(v, fmt: str) -> str:
    return "—" if v is None else format(float(v), fmt)


def _score_rows(state: dict) -> list:
    """成績表的列（設計 §2.6 第 2 點）：(哪一組的代碼, 顯示名稱, 成績)。系統的五組（F2 起）、候選清單的五組（匯入過才有，F2）、專家組
    （評過才有）、上一次的專家組（再評一次時保留，交接 README §2.2a AF5b）。"""
    groups = state.get("groups") or {}
    rows = [(g, GROUP_NAMES[g], groups[g]) for g in AUTO_GROUPS + CAND_GROUPS + ("expert",) if groups.get(g) is not None]
    if state.get("prev_expert") is not None:
        rows.append(("prev", GROUP_NAMES["prev"], state["prev_expert"]))
    return rows


def _stability_text(s: dict) -> str:
    st = s.get("stability") or {}
    if st.get("kind") == "selected":
        return STAB_SELECTED_NONE if st.get("overlap") is None else STAB_SELECTED.format(pct=float(st["overlap"]))
    if st.get("kind") == "fixed":
        return STAB_FIXED.format(w=int(st.get("wins") or 0))
    return "—"


def _checks_text(c: dict | None) -> str:
    if not c:
        return "—"
    mark = {True: "✓", False: "✗"}
    return f"成績 {mark[bool(c['a'])]}、穩定 {mark[bool(c['b'])]}、不必降維 {mark[bool(c['c'])]}"


def _pick_counts_text(counts: dict) -> str:
    """每個參數在依時間 5 輪裡被挑中幾次：多的排前面、同次數依參數名，最多列 10 個。"""
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    shown = "、".join(f"{p} {c} 次" for p, c in items[:10])
    return shown + (f"…等 {len(items)} 個參數" if len(items) > 10 else "")


def _candidate_lines(cands: dict, desc: dict) -> list:
    """F2（§3.5 第 6、12 點）：成績表下面候選清單那幾句——只在 ``state["groups"]`` 有任一個 ``cand_*`` 組時畫（呼叫端判斷）；各句只在
    它的清單不是空的、已經評過專家組（``kept_checks``）、匯入第 2 份起（``n_imports``）時加。"""
    names = list(cands.get("names") or [])
    out = [html.P(CAND_ROWS_TEXT.format(k=len(names), m=len(cands.get("features") or []), names=_cand_names(names)),
                  className="pg-help")]
    for key, text in (("unmatched", CAND_UNMATCHED_TEXT), ("case_fixed", CAND_CASE_TEXT), ("dropped", CAND_DROPPED_TEXT),
                      ("repeated", CAND_REPEATED_TEXT)):
        if cands.get(key):
            out.append(html.P(text.format(names=_cand_names(cands[key])), className="pg-help"))
    dups = cands.get("duplicates") or {}
    if dups:
        pairs = _cand_names([f"{_indicator_name(c, desc)}和{_indicator_name(d['of'], desc)}" for c, d in dups.items()])
        out.append(html.P(CAND_DUP_TEXT.format(pairs=pairs), className="pg-help"))
    if cands.get("kept_checks"):
        out.append(html.P(CAND_KEPT_CHECKS, className="pg-help"))
    if int(cands.get("n_imports") or 0) >= 2:
        out.append(html.P(CAND_TRIES.format(n=int(cands["n_imports"])), className="pg-help"))
    out.append(html.P(CAND_NOTE, className="pg-help"))
    return out


def _tuned_line(name: str, t: dict) -> str:
    """F2：成分迴歸、係數縮小那一組「…用了 k 個成分」「…：縮多少…」那一行（算得出成績、比過時才畫）。"""
    if t["kind"] == "pls":
        grid = list(t["grid"])
        return (TUNED_LINE["pls"].format(name=name, v=int(t["value"]), hi=max(grid)) if len(grid) >= 2
                else TUNED_LINE_ONE.format(name=name))
    return TUNED_LINE["ridge"].format(name=name)


def scores_view(state: dict) -> html.Div:
    """成績表（設計 §2.6 第 2 點；AF5b 起四組並列，F2 起系統五組、匯入候選清單後另五組）：每一組一列——指標數與參數數、依時間 5 塊的
    RMSE、R²、和兩個基準比小（大）幾 %、交錯切的 R²、依月份分組的 R²、穩定度、推薦的三條；兩個基準（每一組都一樣）寫在表上面一次。
    下面寫推薦哪一組與理由、推薦規則、「差很多」與降維提醒（照各組的數字；F2：批數、指標數一樣的組合成一則）、資料驅動的組挑了哪些
    指標與每個參數被挑中幾次、成分迴歸與係數縮小挑到的值（F2）、算不出成績的組的原因、候選清單（F2）、專家組還沒評時的提示、各種
    挑法的白話（逐步迴歸的 p 值假設批與批獨立，照實寫）。只是挑參數用的成績，不下「有沒有預測力」的結論（那要看驗證批，AF6）。
    F2 的每一句只在它成立的條件下畫（施工圖 §3.5 第 12 點）；舊狀態沒有新鍵時一律不加。"""
    rows = _score_rows(state)
    if not rows:
        return html.Div()
    desc = state.get("descriptions") or {}
    rec = state.get("recommend") or {}
    checks = rec.get("checks") or {}
    skipped = list(rec.get("skipped") or [])
    shrunk = list(rec.get("shrunk") or [])   # F2：舊狀態沒有這個鍵 → 不加
    ok = [(g, name, s) for g, name, s in rows if s.get("available")]
    out: list = []
    if ok:
        t0 = ok[0][2]["time"]
        out.append(html.P(BASELINE_TEXT.format(folds=ok[0][2]["folds"], lr=_cell(t0["last_value"]["rmse"], ".4g"),
                                               l2=_cell(t0["last_value"]["r2"], ".2f"), mr=_cell(t0["mean"]["rmse"], ".4g"),
                                               m2=_cell(t0["mean"]["r2"], ".2f"), n=ok[0][2]["n_batches"],
                                               ne=t0["n_eval"])))
        style = {"border": "1px solid #cbd5e1", "padding": "4px 6px", "fontSize": "12px"}
        body = []
        for g, name, s in ok:
            t, inter, month = s["time"], s["interleaved"], s["month"]
            mr2 = None if month["model"] is None else month["model"]["r2"]
            cells = [name + ("（推薦）" if g == rec.get("group") else ""),
                     f"{s['n_features']} 個指標（{s['n_params']} 個參數）", _cell(t["model"]["rmse"], ".4g"),
                     _cell(t["model"]["r2"], ".2f"),
                     fs.r2_side_text(t.get("r2_within"), DEFAULT.batch_skill_r2_floor),   # F1：沒有這個鍵的舊狀態寫「—」
                     _vs(t["model"]["rmse"], t["last_value"]["rmse"]),
                     _vs(t["model"]["rmse"], t["mean"]["rmse"]), _cell(inter["model"]["r2"], ".2f"), _cell(mr2, ".2f"),
                     _stability_text(s),
                     # F2：縮到最大的係數縮小也標「（不列入推薦）」（和被 skip 的專家組同一個寫法）
                     _checks_text(checks.get(g)) + ("（不列入推薦）" if g in skipped or g in shrunk else "")]
            body.append(html.Tr([html.Td(v, style=style) for v in cells]))
        table = html.Table([html.Thead(html.Tr([html.Th(h, style=style) for h in SCORE_HEAD])), html.Tbody(body)],
                           style={"borderCollapse": "collapse", "margin": "6px 0"})
        out += [html.Div(table, style={"overflowX": "auto"}), html.P(SCORE_HELP, className="pg-help")]
    if state.get("prev_expert") is not None:  # AF5b 修正回合 F11
        out.append(html.P(PREV_EXPERT_NOTE, className="pg-help"))
    groups = state.get("groups") or {}
    cands = state.get("candidates")
    # F2：候選清單那幾句只在 groups 有任一個 cand_* 組時（第一次匯入就算失敗時 groups 沒有 cand_*，不印）
    if cands and any(groups.get(c) is not None for c in CAND_GROUPS):
        out.extend(_candidate_lines(cands, desc))
    for _g, name, s in rows:
        if not s.get("available"):
            out.append(html.P(f"{name}（{s['n_features']} 個指標）：{s['reason']}", className="pg-help"))
    if groups.get("expert") is None and state.get("groups") is not None:
        out.append(html.P(EXPERT_PENDING, className="pg-help"))
    if rec:
        name = GROUP_NAMES.get(rec.get("group") or "", "")
        text = (RECOMMEND_TEXT.format(name=name, reason=rec["reason"]) if rec.get("group")
                else RECOMMEND_NONE.format(reason=rec["reason"]))
        if rec.get("group") == "expert":  # 九關更新 §3.1（E5）：只改字，不改推薦規則
            text += EXPERT_REC_NOTE
        elif str(rec.get("group") or "") in CAND_GROUPS:  # F2：推薦落在候選清單的組
            text += CAND_REC_NOTE
        # (d) 的預設（kind "pls_default"）不是有預測力：照舊用橘框
        out.append(wb.notice("推薦", text, "info" if rec.get("kind") == "predictive" else "warning"))
        if "expert" in skipped:
            # AF5b 修正回合 F6：有推薦的組時「採用哪一組建模」預設推薦的那一組；沒有時照舊預設這一組（見 default_group）。
            # F2：從「候選清單的逐步迴歸」出發時寫那一組的名字
            cand_start = state.get("expert_start") == "cand_stepwise"
            # F2 驗證者 2 建議修：評分之後又匯入了別份清單（expert_cands 對不上），那一列已經是新清單的，改用「之前那份清單」的句子
            at = state.get("expert_cands")
            if cand_start and at is not None and int((cands or {}).get("n_imports") or 0) != int(at):
                text_skip = EXPERT_SKIPPED_OLD_CAND if rec.get("group") else EXPERT_SKIPPED_OLD_CAND_ALONE
            else:
                text_skip = ((EXPERT_SKIPPED_CAND if cand_start else EXPERT_SKIPPED) if rec.get("group")
                             else (EXPERT_SKIPPED_CAND_ALONE if cand_start else EXPERT_SKIPPED_ALONE))
            out.append(html.P(text_skip, className="pg-help"))
        for g in shrunk:   # F2：挑到最大縮小強度的係數縮小
            out.append(html.P(RIDGE_MAX_NOTE.format(name=GROUP_NAMES.get(g, g)), className="pg-help"))
        only = list(rec.get("only_c") or [])
        if only:           # F2：成績、穩定都符合，只差第 (c) 條
            out.append(html.P(ONLY_C_TEXT.format(names="」「".join(GROUP_NAMES.get(g, g) for g in only),
                                                 it="它" if len(only) == 1 else "它們"), className="pg-help"))
        out.append(html.P(RECOMMEND_RULE.format(floor=DEFAULT.batch_skill_r2_floor,
                                                ratio=DEFAULT.recommend_pls_default_max_ratio), className="pg-help"))
    gaps = [(name, s) for _g, name, s in ok if s["gap_warn"]]  # 交錯切自己也是負的時後端不警告（修正回合 F9）
    if gaps:  # 走查：每一組一個警告時一連三、四個，改成一個警告列出各組
        pairs = "；".join(f"{name}：交錯切 {_cell(s['interleaved']['model']['r2'], '.2f')}、依時間 "
                         f"{_cell(s['time']['model']['r2'], '.2f')}（高 {s['gap']:.2f}）" for name, s in gaps)
        out.append(wb.notice("請留意", GAP_GROUPS_TEXT.format(pairs=pairs, warn=DEFAULT.batch_interleave_gap_warn), "warning"))
    # F2（B 建議修 4）：降維提醒照 (批數, 指標數) 合成一則（全部、成分迴歸、係數縮小的指標一樣多時一則；候選清單的另一則）
    reduce: dict = {}
    for _g, name, s in ok:
        if s["reduce_warn"]:
            reduce.setdefault((int(s["n_batches"]), int(s["n_features"])), []).append(name)
    for (n_b, p_f), names in reduce.items():
        out.append(wb.notice("請留意", "、".join(names) + "：" + REDUCE_TEXT.format(n=n_b, p=p_f, k=DEFAULT.hd_min_n_over_p),
                             "warning"))
    month_note = next((s["month"] for _g, _n, s in ok), None)
    if month_note is not None and month_note["model"] is None:
        out.append(html.P(f"依月份分組：{month_note['unavailable']}", className="pg-help"))
    elif month_note is not None:
        out.append(html.P(f"依月份分組：同一個月的批放同一組，{month_note['n_groups']} 組輪流當考題，只當對照。", className="pg-help"))
    for g, name, s in rows:
        if g in fs.SELECTED_GROUPS and s.get("features"):
            line = f"{name}挑了：" + "、".join(_indicator_name(c, desc) for c in s["features"]) + "。"
            counts = (s.get("stability") or {}).get("counts")
            if counts:
                line += f"依時間 {s['folds']} 輪各重挑一次，每個參數被挑中：" + _pick_counts_text(counts) + "。"
            out.append(html.P(line, className="pg-help"))
    for g, name, s in rows:   # F2：成分迴歸、係數縮小挑到的值（算得出成績、而且比過時）
        t = s.get("tuned")
        if g in fs.TUNED_GROUPS and s.get("available") and t and t.get("cv_rmse") is not None:
            out.append(html.P(_tuned_line(name, t), className="pg-help"))
    step = groups.get("stepwise") or {}
    cap = (step.get("detail") or {}).get("cap")
    # AF5b 修正回合 F15：上限只講一次；建模用的批太少、一個都挑不了時不寫「最多 0 個」
    cap_text = (f"最多 {DEFAULT.select_step_max} 個" if cap is None
                else "建模用的批太少，逐步迴歸挑不了指標" if int(cap) < 1
                else (f"最多 {cap} 個（{DEFAULT.select_step_max} 個與建模用批數的 1/{DEFAULT.select_step_batches_per_feature}"
                      "，取小的）"))
    out.append(html.P(GROUPS_HELP.format(cap=cap_text), className="pg-help"))
    out.append(html.P(NESTED_HELP, className="pg-help"))
    if any(g in fs.TUNED_GROUPS and s.get("available") for g, _n, s in rows):   # F2：有任一組算得出成績時才成立
        out.append(html.P(TUNED_NESTED_HELP, className="pg-help"))
    if any(g in ("expert", "prev") for g, _n, _s in rows):
        out.append(html.P(EXPERT_NOTE, className="pg-help"))
    out.append(html.P("這是挑參數用的成績，只用建模用的批；驗證用的批（分割點以後）留給之後的驗證，這一關不看。", className="pg-help"))
    tech = [html.Summary("工程細節"),
            html.P("R²＝1 − Σ(實測−預測)² ÷ Σ(實測−被評估批的平均)²：模型與兩個基準用同一組被評估的批、同一個分母。")]
    if ok:
        t0 = ok[0][2]["time"]
        tech.append(html.P(f"依時間 {ok[0][2]['folds']} 塊與依月份分組時，其他塊裡和考題共用製程資料的批不拿來建模、也不拿來挑參數"
                           f"（依時間 {ok[0][2]['folds']} 輪合計拿掉 {t0['purged']} 批）；交錯切不拿（就是要重現隨機切的成績）。"
                           "全期平均＝其他塊的平均（不扣共用製程資料的批）。"))
    for g, name, s in rows:
        kind = s.get("model_kind")
        if g in fs.TUNED_GROUPS and s.get("tuned") is not None and s.get("available"):
            bits = [f"{name}：模型 {model_kind_tech(kind, s['tuned'])}（每一輪也只用那一輪建模用的批決定；某一輪建模用的批不到 10 批時，"
                    "那一輪用最簡單的）"]
        elif g in fs.TUNED_GROUPS and s.get("tuned") is not None:   # 算不出成績：沒有成績，括號那半句不成立
            bits = [f"{name}：模型 {model_kind_tech(kind, s['tuned'])}"]
        elif g in fs.TUNED_GROUPS and s.get("error"):               # _tuned_failed：錯誤原文只在工程細節
            bits = [f"{name}：計算時的錯誤：{s['error']}"]
        else:
            bits = [f"{name}：模型 {MODEL_KIND_TECH.get(kind, kind) if kind else '—'}（照建模用的批數與指標數選，和用這一組建的模型"
                    "同一種）"]
        detail = s.get("detail") or {}
        if g in ("pca", "cand_pca") and detail.get("n_components"):  # AF5b 修正回合 F16：連規則一起寫（上限先到時，累積變異會不到 90%）
            bits.append(f"用了 {detail['n_components']} 個主成分（累積變異 {float(detail['explained']):.0%}；規則：保留到累積變異 "
                        f"{DEFAULT.pca_var_explained:.0%}、最多 {DEFAULT.select_pca_max} 個，先到先停，暫定）")
        if g in ("stepwise", "cand_stepwise") and detail.get("p_values"):
            bits.append("p 值：" + "、".join(f"{_indicator_name(c, desc)} {p:.2g}" for c, p in detail["p_values"].items()))
        tech.append(html.P("；".join(bits) + "。"))
    tech.append(html.P(STEP_TECH.format(enter=DEFAULT.select_step_enter_p, remove=DEFAULT.select_step_remove_p)))  # F7
    tech.append(html.P("推薦的 (c) 不保證適用範圍的 leverage 檢查有效：它的界限是 3 ×（秩＋1）÷ 批數，指標數超過建模批數約 1/3 時就大於 1、"
                       "檢查失效。PLS 建的模型（例如指標多於 30 個時的「全部」、成分迴歸）另在模型用到的成分上看，界限是 3 ×（成分數＋1）"
                       "÷ 批數。"))
    out.append(html.Details(tech, className="pg-optional-tools pg-help"))
    return html.Div(out)


def feature_options(state: dict) -> list:
    """「專家調整」的勾選框：前處理後留下的每個指標，「P12 的平均（點位描述）」；疑似重複的標出是和哪一個重複（AF5b：只標示、不刪，
    專家可以勾回來）。"""
    desc = state.get("descriptions") or {}
    dups = (state.get("pre") or {}).get("duplicates") or {}
    return [{"label": " " + _indicator_name(col, desc)  # AF5b 修正回合 F17：不寫「疑似重複」
             + (f"（和{_indicator_name(dups[col]['of'], desc)}幾乎一樣）" if col in dups else ""), "value": col}
            for col in state.get("kept") or []]


def group_options(state: dict) -> list:
    """「採用哪一組建模」的選項（AF5b）：有挑出指標的組（系統的五組、候選清單的五組、評過的專家組），推薦的那一組標出來。F2：成分迴歸、
    係數縮小（含候選清單裡的）另要算得出成績——建模用的批不到 10 批時它們的值是沒比過的最簡單的值（採用係數縮小幾乎等於每一批猜
    平均）；成分迴歸某一份批裡指標全都不變時，採用時可信範圍的那一折建不起來。"""
    groups = state.get("groups") or {}
    rec = (state.get("recommend") or {}).get("group")
    return [{"label": f" {GROUP_NAMES[g]}（{groups[g]['n_features']} 個指標）" + ("　← 推薦" if g == rec else ""), "value": g}
            for g in AUTO_GROUPS + CAND_GROUPS + ("expert",) if groups.get(g) is not None and groups[g].get("features")
            and (g not in fs.TUNED_GROUPS or groups[g].get("available"))]


def start_options(state: dict) -> list:
    """「從哪一組出發」的選項（設計 §2.6 第 3 點：從任一組出發勾選加入或移除）：``START_GROUPS`` 裡有挑出指標的（F2：成分迴歸、係數
    縮小的指標和全部／候選清單的全部一樣，不另列）。"""
    groups = state.get("groups") or {}
    return [{"label": GROUP_NAMES[g], "value": g} for g in START_GROUPS
            if groups.get(g) is not None and groups[g].get("features")]


def default_group(state: dict) -> str | None:
    """「採用哪一組建模」的預設（實作者擇定，待主代理確認）：「計算關係表與成績」後是推薦的那一組（沒有推薦時「全部」）；「重新評分」
    後是剛評的專家組（AF5a：用最後評分的那一組）。AF5b 修正回合 F6（主代理擇定，Rule 7）：專家組不列入推薦（``recommend['skipped']``，
    從逐步迴歸出發）而且有推薦的組時，預設推薦的那一組——排除規則就是用來擋「挑的時候看過全部化驗值、成績偏樂觀」的組，預設勾它等於
    把擋下來的又送回去；沒有推薦時照舊預設專家組（畫面那句改寫 EXPERT_SKIPPED_ALONE）。"""
    groups = state.get("groups") or {}
    recommend = state.get("recommend") or {}
    rec = recommend.get("group")
    has_rec = bool(rec and (groups.get(rec) or {}).get("features"))
    if state.get("kind") == "rescore" and (groups.get("expert") or {}).get("features"):
        if not ("expert" in (recommend.get("skipped") or []) and has_rec):
            return "expert"
    if has_rec:
        return rec
    return "all" if (groups.get("all") or {}).get("features") else None


def stat_options(state: dict) -> list:
    """整批勾選的統計量下拉（AF5a 修正回合 F13）：前處理後留下的指標裡有的統計量，中文、照第⑤關的順序。"""
    have = {str(col).rpartition("__")[2] for col in state.get("kept") or []}
    return [{"label": STAT_ZH[s], "value": s} for s in STAT_ORDER if s in have]


def bulk_choice(action: str, stat, value, options) -> list:
    """「專家調整」的整批勾選（AF5a 修正回合 F13：420 個指標時，要減到 30 個原本得點 390 下）：``action``＝all（全選）、none
    （全不選）、add（加勾 ``stat`` 這種統計量的全部指標）、drop（取消這種統計量的全部指標）。照勾選框的順序回新的勾選。"""
    every = [o["value"] for o in options or []]
    if action == "all":
        keep = set(every)
    elif action == "none":
        keep = set()
    else:
        mine = {v for v in every if str(v).rpartition("__")[2] == stat}
        have = set(value or [])
        keep = have | mine if action == "add" else have - mine
    return [v for v in every if v in keep]


def adopted_features(select_tok, chosen, job_tok, cut_tok, gold, group=None) -> tuple:
    """「建立模型」用的指標＝「採用哪一組建模」選的那一組（主代理擇定：第⑦關的「建立模型」先留著；AF5b：用最後採用的那一組）。先查
    第⑤、⑥關（訊息照舊寫「第⑥關」），再查評分：要有、算完、用的是同一次轉換與同一批建模用的批。``group``：
    - ``AUTO_GROUPS``／``CAND_GROUPS``（F2：系統的五組、候選清單的五組）：那一組（全部建模用的批挑出的指標；勾選框不影響）；沒有
      挑出指標時白話擋下；成分迴歸、係數縮小（含候選清單裡的）算不出成績時白話擋下（GROUP_UNSCORED；畫面不列它，這一道擋舊畫面或
      過期的選擇）；
    - "expert"：專家那一組，要評過，而且勾選和評分的那一組相同（先後不算，AF5a）；
    - None（舊的呼叫方式）：勾選框評分過的那一組（還沒重新評分時就是「全部」）。
    回 (那一組指標, 模型設定要記的第⑦關摘要 ``select_summary``)：摘要在這裡就取好（AF5a 修正回合 F7：建模要好幾秒，建完再回頭拿，
    這段時間第⑦關的計算可能已被擠掉，模型建好了畫面卻說沒建）。

    Raises:
        ValueError、CacheMiss：白話（SELECT_FIRST、SELECT_RUNNING、SELECT_STALE、SELECT_DIRTY、GROUP_NO_EXPERT、GROUP_EMPTY 等）。
    """
    _j, _c, _rows, split = _select_rows(job_tok, cut_tok, gold)
    if select_tok is None:
        raise ValueError(SELECT_FIRST)
    st = _SELECT[select_tok]
    if not st.get("done"):
        raise ValueError(SELECT_RUNNING)
    if st.get("context") != _select_context(job_tok, cut_tok, split):
        raise ValueError(SELECT_STALE)
    if st.get("error") or st.get("scores") is None:  # 關係表也沒算完時，「重新評分」用不了（SELECT_NO_TABLE）
        again = "按「重新評分」" if st.get("relation") is not None else "重新按「計算關係表與成績」"
        raise ValueError(f"上一次的評分沒有完成（{st.get('error') or '沒有成績'}）：請{again}。")
    groups = st.get("groups") or {}
    if group in AUTO_GROUPS + CAND_GROUPS:
        s = groups.get(group)
        if not s or not s.get("features"):
            raise ValueError(GROUP_EMPTY.format(name=GROUP_NAMES[group]))
        if group in fs.TUNED_GROUPS and not s.get("available"):
            raise ValueError(GROUP_UNSCORED.format(name=GROUP_NAMES[group]))
        return [str(col) for col in s["features"]], select_summary(st, adopted=group)
    if group == "expert" and groups.get("expert") is None:
        raise ValueError(GROUP_NO_EXPERT)
    if group not in (None, "expert"):
        raise ValueError(f"不認得的組：{group}。請在「採用哪一組建模」重新選一組。")
    scored = [str(col) for col in st["scores"]["features"]]
    if {str(col) for col in chosen or []} != set(scored):
        raise ValueError(SELECT_DIRTY)
    return scored, select_summary(st)


def select_summary(state: dict, adopted: str | None = None) -> dict:
    """模型的設定裡記第⑦關做了什麼（設計 §2.6「資料與存檔」；AF6 寫進配方）：最後採用哪一組（``adopted``；None＝勾選框評分過的
    那一組：評過專家組時是專家，否則是全部）與它的指標、拿掉了哪些、評過的每一組的成績（勾選框評過的歷次、系統的組、候選清單的組與
    專家組）、推薦與理由、專家從哪一組出發又改了哪些（F2：照評分當時出發那一組的指標 ``expert_base``；沒有這個鍵的舊狀態照舊用現在
    那一組的指標）、疑似重複、關係表的同向數、完全無關時的 M、m、T0 與高過 T0 的指標。F2 另記 ``model``（採用成分迴歸、係數縮小時
    ``{"kind", "value", "grid"}``，否則 None；建模與畫面照它）與 ``candidates``（None 或匯入的候選清單）。值一律從伺服器的狀態取。"""
    groups = state.get("groups") or {}
    adopted = adopted or ("expert" if groups.get("expert") is not None else "all")
    s = (groups[adopted] if adopted in AUTO_GROUPS + CAND_GROUPS and groups.get(adopted) is not None
         else state["scores"])
    rel = state["relation"]
    selected = list(s["features"])
    start = str(state.get("expert_start") or "all")
    base = (list(state["expert_base"]) if state.get("expert_base") is not None
            else list((groups.get(start) or {}).get("features") or []))
    t = s.get("tuned") if adopted in fs.TUNED_GROUPS else None
    expert = groups.get("expert")
    changes = (None if expert is None else
               {"start": start, "added": [c for c in expert["features"] if c not in set(base)],
                "removed": [c for c in base if c not in set(expert["features"])]})
    return {"start": start, "selected": selected, "removed": [col for col in state["kept"] if col not in set(selected)],
            "scores": s, "evaluated": list(state.get("history") or []) + [state["scores"]],
            "relation": {"n": rel["n"], "k": rel["k"], "null_max": rel["null"]["max"], "null_mean": rel["null"]["mean"],
                         "t0": rel.get("t0"), "strong": list(rel.get("strong") or []), "beats_t0": rel.get("beats_t0"),
                         "within": rel.get("within")},
            "adopted": adopted, "groups": dict(groups), "recommend": state.get("recommend"), "expert_changes": changes,
            "duplicates": dict((state.get("pre") or {}).get("duplicates") or {}),
            "model": {"kind": t["kind"], "value": t["value"], "grid": list(t["grid"])} if t else None,
            "candidates": state.get("candidates")}


def attribute_batch(model_tok: int, xstar_row) -> dict:
    """⑨ 下鑽歸因：G2（哪個參數推動 Ŷ）+ G3（哪個參數推出適用域）。正確性見 test_attribution。"""
    m = _MODELS[model_tok][0]
    return {"g2": y_event_attribution(m, xstar_row), "g3": domain_exit_attribution(m, xstar_row)}


def monitor_y_channel(model, gx_golden, gy_golden, test_xstar, test_y) -> dict:
    """⑨ Y 側監控：殘差漂移（G2 偵測線）+ 純 Y-vs-歷史（G1）。不足則誠實標 unavailable。"""
    out: dict = {"residual": None, "g1": None}
    ty = np.asarray(test_y, dtype=float)
    try:
        rm = fit_residual_monitor(model, gx_golden, gy_golden)
        rres = score_residuals(rm, model, test_xstar, ty)
        out["residual"] = {**rres["summary"], "null_kind": rres["null_kind"]}
    except ValueError as e:
        out["residual"] = {"unavailable": str(e)}
    gy = np.asarray(gy_golden, dtype=float)
    gy = gy[np.isfinite(gy)]
    if gy.size >= DEFAULT.g1_min_golden:
        out["g1"] = YHistoryMonitor().fit(gy).score(ty)["summary"]
    else:
        out["g1"] = {"unavailable": f"歷史 Y 僅 {gy.size} 筆（< {DEFAULT.g1_min_golden}）"}
    return out


def score_test_interval(name: str, machine: str, tstart, tend, batch_minutes: int,
                        model_tok: int, params: list, stats: list, trim_pct: float) -> int:
    """⑧→⑨ 測試區間切批 → X* → score_batches，回 score token（簡易設定與固定時長切批的模型用）。

    以化驗切批建的模型不走這裡：它在逐步設定的第⑧關按「驗證」（AF6，validate_lab_model）。這裡會用固定時長重切測試區間，
    和建模時的批對不上（示範資料時區出錯、自家資料的測試批沒有化驗值），所以在重切之前白話擋下。"""
    m, feat_cols, gx, gy = _MODELS[model_tok]
    meta = _MODEL_META[model_tok]
    if is_lab_transform(meta["transform"]):
        raise ValueError(LAB_RECUT_TEXT)
    requested = {"version": 1, "params": list(params), "stats": list(stats), "trim_pct": float(trim_pct),
                 "batch_minutes": int(batch_minutes), "dataset": name, "machine": machine}
    if requested != meta["transform"]:
        raise ValueError("測試前處理與建模時不一致（來源、機台、批長、參數、統計、trim 必須相同）")
    cut_tok = do_cut(name, machine, tstart, tend, batch_minutes)
    if _CUT[cut_tok]["timestamps"].iloc[0] <= pd.Timestamp(meta["training_end"]):
        raise ValueError("測試區間必須晚於訓練 training 區間，不能包含建模資料")
    out = convert_cells(cut_tok, params, stats, trim_pct)
    if list(out["xs_cols"]) != list(feat_cols):
        raise ValueError("測試區間的 X* 欄位與建模時不一致（參數/統計選擇需相同）")
    test_xstar = out["xs"][feat_cols].to_numpy(dtype=float)
    res = score_batches(m, test_xstar)
    c = _CUT[cut_tok]
    res["batch_start_times"] = c["batch_start_times"]
    res["y"] = [None if not np.isfinite(v) else float(v) for v in c["y"]]
    res["_model_tok"] = model_tok           # 供下鑽歸因（呈現層快取，不入 dcc.Store）
    res["_xstar"] = test_xstar
    res["test_request"] = {"test_start": tstart or None, "test_end": tend or None}
    res["test_batches"] = batch_review_rows(cut_tok, trim_pct)
    res["y_monitor"] = monitor_y_channel(m, gx, gy, test_xstar, c["y"])  # 殘差(G2)+G1
    tok = next(_token)
    _SCORES[tok] = res
    return tok


def guard_next(step: int, flags: dict) -> tuple[int, str]:
    """步進守門：缺前置就留在原步並回提示（UX 稽核：精靈要有 step guard）。每關可以有幾個前置，依序檢查。

    AF3：第①關＝載入了＋線別、產品別、料號別都填了；第②關＝切批設定算得出批；第④關＝切了、而且至少 1 批可用。"""
    need = {1: (("loaded", "請先選資料來源、機台與化驗項目，再按「載入這份資料」。"),
                ("labels", f"請填線別、產品別、料號別（各 1～{LABEL_MAX} 字；只當標籤和模型名稱，不會用來篩資料）。")),
            2: (("overview", "第②關的切批設定還算不出批：請照設定下方的說明修正。"),),
            3: (("params", "請至少勾選一個製程參數"),),
            4: (("cut", "請先按「切批」。如果剛才切過，可能同時開了太多份分析、較早的已被釋放，請再按一次。"),
                ("cut_batches", ZERO_CUT_TEXT.format(mark="這次"))),
            5: (("converted", "請先完成「轉換計算」"),),
            # AF4（設計 §2.5）：第⑥關改成一次確認合格基準（Gold），確認的要是目前這次切批
            6: (("quality_reviewed", "請先在這一關確認合格基準：按「檢查資料」，填確認依據與確認人，再按「已核對紀錄：確認合格基準」。"),),
            7: (("model", "請先按「建立模型」"),),
            8: (("scored", "請先按「驗證」：用驗證用的批考一次，看過結論再到第⑨關。"),)}  # AF6
    for key, msg in need.get(step, ()):
        if not flags.get(key):
            return step, msg
    return min(step + 1, 9), ""


def limit_is_zero(limit) -> bool:
    """控制限是零（或不可用）：容許浮點誤差（ZERO_LIMIT_TOL；試用回報 R-20 (a)，實際值約 1e-29，用「== 0」「> 0」判斷時永遠不成立）。
    只是畫面判斷，偵測器的數學不動。"""
    try:
        x = float(limit)
    except (TypeError, ValueError):
        return True
    return not (np.isfinite(x) and x > ZERO_LIMIT_TOL)


def score_figure(res: dict) -> go.Figure:
    """⑨ 每批監控圖：T²/limit 與 SPE/limit 比值（>1=超限）+ 異常標記；點擊下鑽。"""
    s = res["summary"]
    n = len(res["batches"])
    xs = list(range(1, n + 1))
    def ratios(key):
        limit = s[f'{key}_lim']
        return [b[key] / limit for b in res['batches']] if not limit_is_zero(limit) else [None] * n
    t2r, sper = ratios('t2'), ratios('spe')
    colors = [_BAD if b["anomaly"] or b.get("g3_ad_alarm") else ("#718096" if b.get("g3_ad_alarm") is None else _OK)
              for b in res["batches"]]
    fig = go.Figure()
    fig.add_scatter(x=xs, y=t2r, mode="lines+markers", name="T²/限",
                    marker={"color": colors, "size": 9}, line={"color": "#94a3b8", "width": 1})
    fig.add_scatter(x=xs, y=sper, mode="lines+markers", name="SPE/限",
                    marker={"color": colors, "size": 9, "symbol": "diamond"}, line={"color": "#cbd5e1", "width": 1})
    fig.add_hline(y=1.0, line={"dash": "dash", "color": _BAD}, annotation_text="控制限")
    unavailable = [name for name, vals in (('T²', t2r), ('SPE', sper)) if all(v is None for v in vals)]
    if unavailable:
        # P2-B1（施工圖 §3.7 第 5 點）：關係檢查不適用（spe_space 是 none）時寫模型自己的原因（spe_note），保留「無法顯示比值」
        tail = ('；' + s['spe_note']) if (s.get('spe_space') == 'none' and s.get('spe_note')) else '；請查看原始統計量。'
        fig.add_annotation(text='、'.join(unavailable) + ' 控制限為零或不可用，無法顯示比值' + tail,
                           xref='paper', yref='paper', x=0, y=1.12, showarrow=False, font=dict(color='#b45309'))
    fig.update_layout(height=320, margin={"l": 40, "r": 10, "t": 24, "b": 30},
                      xaxis={"title": "批次（時間序）"}, yaxis={"title": "統計量 / 控制限"},
                      legend={"orientation": "h"})
    return fig


# ---------- 第⑧關：依時間驗證、第⑨關：查看結果並保存模型（2026-11 AF6；設計 §2.7、§2.8；施工圖 W3b §3.6、§3.7） ----------
# 建模留在第⑦關（W3b §1.3 第 1 點）；第⑧關只用第⑥關分割點以後的驗證用的批（伺服器從確認結果重算，不信瀏覽器），考一次第⑦關建的
# 模型，不重切、不重建模型。每一次驗證先記進伺服器上的驗證紀錄（batch_avm.store；以資料為單位），記成功才給看成績。畫面上的「10%」
# 照 config.recommend_rmse_frac 印（{margin}；W3b §3.1）。主畫面（工程細節以外）不得出現 G1、Ŷ、GSI、leverage、CV+、T²、SPE。
LAB_RECUT_TEXT = "以化驗切批建的模型不能用固定分鐘數重切來評分：請在逐步設定的第⑧關按「驗證」。"
VALIDATE_INTRO = ("驗證用的批＝第⑥關確認的合格基準裡、分割點以後的批，建模時完全沒用到。按「驗證」，第⑦關建的模型猜這些批的"
                  "化驗值，和兩個最簡單的猜法比：「前一批化驗值」（每一批猜依時間上一個合格基準的實測值）、「全期平均」（猜建模用的批的"
                  "平均）。兩個都贏 {margin} 以上（誤差至少小 {margin}，暫定）、而且 R² 大於 {floor:g}（暫定），之後驗證其他資料與即時才顯示"
                  "預測值。這份資料的每一次驗證都會記在伺服器上：看過成績再回頭改設定，次數會被記下來、存進模型（換分頁或重開程式也"
                  "接著數）。")   # F1（R-26）：顯示預測值多一個條件「R² 大於 {floor}」，其餘字不變
VALIDATE_PROMPT = "請按「驗證」。"
FIT_FIRST_TEXT = "請先在第⑦關按「建立模型」。"
LAB_ONLY_MODEL_TEXT = "第⑧關只驗證以化驗切批建的模型：請從第①關重新選資料、切批、建模。"
MODEL_STALE_TEXT = "第⑦關的模型是在別次的每批特徵、合格基準或指標上建的：請回第⑦關重新建立模型，再按「驗證」。"
NO_VALID_TEXT = ("第⑥關沒有留驗證用的批（可用的批太少，或驗證期的批全部被排除）：這一版不能驗證，也不能保存。請回第②關多框一段"
                 "穩定生產的期間，或回第⑥關少排除一些驗證用的批。")
NO_FINITE_VALID_TEXT = "驗證用的批每一批都有指標算不出來（有缺值，例如變異係數遇到平均接近 0）：不能驗證。請回第⑤關換統計量。"
VAL_LOG_UNSET_TEXT = "驗證紀錄的資料夾沒有設定（程式設定錯誤）：這次驗證不算數，請通知工程師。"
VAL_LOG_FAIL_TEXT = "驗證紀錄寫不進去（{e}）：這次驗證不算數、結果不顯示，請再按一次「驗證」。"
VERDICT_TITLE = {"skill": "有預測力", "some_skill": "有一點預測力", "below_last": "預測沒有明顯贏過上一批化驗值",
                 "below_mean": "比上一批化驗值好，但沒有明顯贏過全期平均", "none": "沒有預測力", "too_few": "驗證批太少，不能判斷",
                 "level_only": "贏過兩個最簡單的猜法，但還不能算有預測力"}   # F1（R-26）：兩個都贏、R² 沒有大於門檻
LEVEL_ONLY_NO_R2 = "被評的批化驗值都一樣，算不出 R²"          # verdict_title 括號裡的一段（驗證頁「這次的資料」也用這個標題，不寫「驗證批」）
OLD_RULE_TAG = "舊規則判「{old}」"                            # verdict_title 括號裡的一段（和 R² 那段用「；」接，不括號連用）
FEW_VALID_TEXT = "驗證用只有 {n} 批（少於 {few} 批，暫定）：批數少，結論只能當參考。"
PRED_TEXT = {
    # AF7（W3c §3.3 第 8 點；B 建議修 12）：指審查頁的字改寫「驗證其他資料」（畫面上那一頁叫「驗證」）
    # F1（R-26）：顯示預測值多一個條件「R² 也大於 {floor}」；新結論那一句只寫一定成立的事、一句一個冒號（R² ≤ 0 的白話由成績下面的
    # 原因句與 R2_HELP 說）
    "show": "預測值：兩個最簡單的猜法都贏 {margin} 以上（誤差至少小 {margin}，暫定）、R² 也大於 {floor:g}，之後驗證其他資料與即時會顯示預測值。",
    "level_only": "預測值：不顯示——兩個最簡單的猜法都贏 {margin} 以上，但驗證批的 R² 沒有大於 {floor:g}（暫定），還不能算有預測力。",
    "below_last": "預測值：不顯示——沒有明顯贏過上一批化驗值（贏＝誤差至少小 {margin}，暫定）。",
    "below_mean": "預測值：不顯示——比上一批化驗值好，但沒有明顯贏過全期平均（化驗值前後幾乎不相關時常見）。",
    "none": "預測值：不顯示——兩個最簡單的猜法都沒有明顯贏過（贏＝誤差至少小 {margin}，暫定）。",
    "too_few": "預測值：不顯示——驗證用只有 {n} 批，至少 {vmin} 批才判斷（暫定）。"}
# 修正回合 F14（V2 建議 8）：卡 2 的大字是狀態、小字是後面的說明，小字不再重寫一次狀態；第⑧關的一句＝G2_HEAD＋狀態＋「——」＋說明
#（「未觸發」原本寫成「未觸發（可判斷…）」，改成和其他狀態一樣用破折號接）。修正回合 F3（V2 必修 2、建議 3）：「需確認」不再叫人去
# 第⑨關看（第⑨關沒有逐批的殘差），改寫第一次告警在哪一批、化驗值比預測值偏高還是偏低（G2_ALARM_AT）
G2_HEAD = "製程與品質的關係有沒有變："
G2_TEXT = {
    "off_mean": "模型連全期平均都沒有明顯贏過，關係檢查沒有意義（可判斷 0／{n} 批）。",
    "off_few": "驗證批太少（可判斷 0／{n} 批）。",
    "unavailable": "{reason}（可判斷 0／{n} 批）。",
    "few_judged": "可判斷 {a}／{n} 批，少於 {amin} 批（暫定）{rest}。{alarm}",
    "alarm": "殘差（化驗值減預測值）相對建模時已偏移（可判斷 {a}／{n} 批{rest}）。{at}",
    "healthy": "可判斷 {a}／{n} 批{rest}。"}
# AF7（施工圖 W3c §3.3 第 5 點；B 必修 2）：審查頁的卡 2「不做」時寫建模時的原因（精靈的「驗證批太少（可判斷 0／n 批）」在審查頁會被
# 讀成這段資料的批太少；nv＝建模時的驗證批數、n＝這段資料拿來驗證的批數）
G2_TEXT_AUDIT = {"off_few": "建模時的驗證批太少（建模時 {nv} 批），這一頁不做這項檢查（可判斷 0／{n} 批）。",
                 "off_mean": "建模時沒有明顯贏過全期平均，這一頁不做這項檢查（可判斷 0／{n} 批）。"}
G2_ALARM_AT = "第一次告警在 {at} 那批（化驗值比預測值偏{way}）。"
G2_ALARM_AT_PLAIN = "第一次告警在 {at} 那批。"   # 殘差監控沒有給方向時
G2_REST_OFF = "{k} 批的製程指標和建模資料差太多，殘差不可信"          # n_off_domain 裡卡 3 也算到的批（殘差監控的域閘）
G2_REST_INVALID = "{k} 批只因一項目前無效的檢查被跳過，沒有判斷"      # 修正回合 F4：域閘只因控制限是 0 的 SPE 拿掉的批
G2_REST_WHITEN = "{k} 批因為前後相關的修正要用到前一批，沒有判斷"     # 其餘沒判斷的批（白化吃掉的）
G2_FEW_ALARM = "這 {a} 批裡已有偏移跡象，批數太少不下結論。"
# 殘差監控算不出基準時（建模用的化驗值不到 g1_min_golden 筆）的白話：原本的錯誤字有程式名稱，不放主畫面（實作者擇定）
G2_UNAVAILABLE_FEW = "建模用的批不到 {need} 筆化驗值，算不出殘差的基準"
NUMBERS_HEAD = ("", "誤差 RMSE{unit}", "R²", "批數")
NUMBER_ROWS = (("model", "模型"), ("last_value", "前一批化驗值"), ("mean", "全期平均（建模用的批的平均）"))
COMPARE_TEXT = "模型的誤差比「前一批化驗值」{a}、比「全期平均」{b}。"
R2_HELP = ("R²＝比「猜驗證批自己的平均」好多少（1＝全猜對，0＝一樣，負的＝更差）；三列用同一組驗證批、同一個分母。全期平均猜的是"
           "建模用的批的平均、不是驗證批自己的平均，所以它的 R² 通常是負的；被評的批的化驗值整段比建模用的批高或低時，模型不必猜到"
           "批與批之間的高低也可能兩個都贏，所以還要 R² 大於 {floor:g} 才算有預測力。{margin}、R² {floor:g} 與 R² {r2:g} 都是暫定的判斷值。")
# F1（R-26）加的那半句寫「被評的批的…比建模用的批…」——這一句驗證頁也用，那裡評的是「這段資料」的批，不是模型的驗證期
# （前半句的「驗證批」是原有的字，Rule 3 不動）
# ---- F1（試點回報 R-30 第 2 點、R-26 第 2 點、R-27 第 1 點；施工圖 specs/F1.md §3.5）：成績下面的高低起伏與相關、為什麼還不能算
# 有預測力、驗證期在第⑥關排除的批放回來一起算、不算明顯離群的批（後兩組只供對照，正式結論照確認的合格基準）
PRED_RATIO_TEXT = "預測值的高低起伏是化驗值的 {ratio} 倍（兩者的標準差相比，1＝一樣大）。"
PRED_CORR_TEXT = "預測值與化驗值的相關 {corr}（1＝同高同低，0＝看不出關係，負的＝相反）。"
PRED_CORR_CONST = "預測值幾乎完全不變，相關不另算。"   # 只在 corr 是 None（預測值的標準差 < 1e−9）時用；常數（起伏比 < 門檻）照印相關
PRED_SPREAD_NA = "預測值的高低起伏、預測值與化驗值的相關：算不出來（{why}）。"
PRED_SPREAD_WHY = {"few": "能評的批不到 3 批", "flat": "這幾批的化驗值都一樣"}
PRED_SPREAD_FEW = "能評的批太少，這兩個數只能當參考。"   # 驗證頁的批不叫「驗證批」
# 開頭寫「和化驗值的起伏比起來」：出現的條件只是起伏比小於門檻，一批化驗值打錯（多打一位數）就能把化驗值的起伏撐大，幾乎全猜對的模型
# 也可能落在這裡（F1 §2.7 z1）；原因寫三種可能（起伏比小推不出原因，§2.7 x4）。{pct} 填這一份 pred 記的 const_max（判成常數用的門檻），
# 照設定值原樣印（_pct_exact）
PRED_CONST_TEXT = ("和化驗值的起伏比起來，模型預測幾乎是常數：預測值的高低起伏不到化驗值的 {pct}（暫定）。可能是模型對製程指標的"
                   "反應很小，也可能是這幾批的製程指標本來就變化不大，或化驗值的起伏大多不是這些製程指標帶來的（例如有化驗值明顯"
                   "離群的批）。")
PRED_CONST_CORR = "起伏這麼小時，上面的相關只能當參考。"   # 接在 PRED_CONST_TEXT 後面，只在印了相關時（退化的模型算出的相關像雜訊）
# R² ≤ 0 而相關夠高時，扣掉一個固定的偏差後 R²＝2·相關·起伏比 − 起伏比²（§2.7 w1）；大於 0 → LEVEL_DIR_TEXT（整體偏高或偏低），不大於
# 0 → LEVEL_SWING_TEXT（起伏比它猜對的部分大、只扣固定的偏差不夠）。兩句都只寫「這一版還沒有」，不替報告的 R-29、R-34 打包票（§2.7
# x1）；「被評的這幾批自己的平均」：這兩句驗證頁也用，那一頁的「驗證批」指建模時的驗證批
LEVEL_DIR_TEXT = ("高低方向有抓到一部分（相關至少 {dmin:g}，暫定），但預測值整體偏高或偏低：照原樣用，不比每一批都猜被評的這幾批"
                  "自己的平均好。用最新化驗值校正偏差的做法，這一版還沒有。")
LEVEL_SWING_TEXT = ("高低方向有抓到一部分（相關至少 {dmin:g}，暫定），但預測值的高低起伏比它猜對的部分大，猜錯的部分也跟著上下；"
                    "只把整段扣掉一個固定的偏差，仍不比每一批都猜被評的這幾批自己的平均好。用最新化驗值重新校正的做法，這一版還沒有。")
LEVEL_FLAT_TEXT = "批與批之間的高低猜到的很少（相關不到 {dmin:g}，暫定）。"   # 相關可以到 0.39，不寫「幾乎沒有」
BACK_LEAD = "把驗證期在第⑥關排除的 {k} 批（{why}）放回來一起算（共 {n} 批）："
BACK_LEAD_SOME = ("驗證期在第⑥關排除的 {k} 批（{why}）裡，{s} 批的時窗和建模用的批共用製程資料，不能放回來；把其他 {m} 批放回來"
                  "一起算（共 {n} 批）：")
# {r2}＝_r2_shown（和結論標題的尾巴同一個印法）、{title}＝VERDICT_TITLE（不接尾巴，R² 前面已印）；KEPT_OUT_TEXT 同
ALT_SCORE_TEXT = "模型 R² {r2}，誤差比「前一批化驗值」{a}、比「全期平均」{b}；結論會是「{title}」。這只供對照，正式結論照上面。"
BACK_NONFINITE = "放回來的批裡有 {f} 批的指標算不出來，不評（它們的化驗值仍當下一批的「前一批化驗值」）。"   # 同既有 SKIPPED_TEXT
BACK_NONE = "驗證期在第⑥關排除的 {k} 批，時窗都和建模用的批共用製程資料，不能放回來另算。"
VALID_KEPT_8_TEXT = "驗證用的批裡有 {k} 批化驗值明顯離群（{times}），第⑥關只標示、沒有排除，上面的成績把它們當一般的驗證批算。"
KEPT_OUT_TEXT = ("不算這 {k} 批時（共 {n} 批）：模型 R² {r2}，誤差比「前一批化驗值」{a}、比「全期平均」{b}{spread}；結論會是「{title}」。"
                 "這只供對照，正式結論照上面；查過化驗紀錄、確認是化驗錯誤的，才回第⑥關用「排除框選的批（化驗錯誤）」排除。")
KEPT_OUT_SPREAD = "，預測值的高低起伏是化驗值的 {ratio} 倍"   # 一批離群就能左右這兩個數（§2.7 x4）
KEPT_OUT_CORR = "、相關 {corr}"   # corr 不是 None 就接（常數也接，同 pred_spread_lines）
KEPT_OUT_CONST = "（起伏這麼小，相關只能當參考）"   # 那一組判成常數而且接了相關時，接在 KEPT_OUT_CORR 後面（同 PRED_CONST_CORR 的規則）
KEPT_OUT_NONE = "不算這 {k} 批時沒有能評的批，算不出對照的成績。"
ALT_TECH = ("對照的成績：放回來的批照它的化驗值算，也當下一批的「前一批化驗值」（就是當初沒有排除會怎樣）；不算明顯離群的批時，那幾批"
            "也不當下一批的「前一批化驗值」（和第⑥關排除的批同一個規則）。模型、全期平均一律用建模用的批，不重建。一批化驗值若其實是"
            "錯的，可能讓它那一批的成績與下一批的「前一批化驗值」跟著錯；正式與對照的結論都可能因此往任一邊偏。")
OLD_RULE_TITLE = "舊的判斷規則"
OLD_RULE_SAVED_STATUS = ("這個模型保存時用的是舊的判斷規則，判「{old}」。現在多一個條件：驗證批的 R² 要大於 {floor:g}（暫定），才算"
                         "有預測力。上面的結論與預測值那一句照現在的規則寫，其他數字是保存時算的；拿這個模型驗證其他資料時，預測值收起，"
                         "「製程與品質的關係有沒有變」照舊做。存檔沒有改。")
INTERLEAVE_TEXT = "建模用的批上（第⑦關）：依時間 {k} 塊 R² {t}、交錯切（類似隨機切）R² {i}。"
INTERLEAVE_NONE = "第⑦關沒有依時間與交錯切的成績可以對照（建模用的批太少，或這個模型沒有經過第⑦關的評分）。"
COVER_TEXT = ("可信範圍：驗證用的 {n} 批裡有 {k} 批的化驗值落在範圍內（{pct}；{n} 批時差 1 批就差 {pp} 個百分點）。範圍是照"
              "「蓋住 {target}」算的；時間前後相依時，這個範圍沒有理論保證。")
COVER_WIDTH = "範圍平均寬約是建模用的批化驗值標準差的 {w:.1f} 倍。"
COVER_HIDDEN = "預測值不顯示時，範圍通常很寬（接近整個化驗值的分布），蓋得住不代表預測準。"
COVER_FEW = "可信範圍：建模用的批不到 {need} 批，算不出可信範圍（這個模型只有預測值）。"
COVER_FOLDS = "可信範圍：建模用的批分不出足夠的折，算不出可信範圍（這個模型只有預測值）。"
FLAG_TEXT = "正常的驗證批被標出：驗證用的批都是確認過的合格基準，其中 {m} 批（{pct}）被標「製程指標超出建模範圍」。"
FLAG_WARN = ("正常的驗證批也常被標出，代表模型的界限太緊或製程已經變了：這一版的界限只用建模用的批自己算，指標多、批數少時，"
             "新的正常批本來就常被標出。先看是哪幾批{where}：{times}。")
FLAG_WARN_WHERE = "（第⑨關）"   # 修正回合 F3：歷史分析打開存好的模型時（沒有第⑨關）不寫
# P2-B1（施工圖 §3.7 第 10 點；審查 B 必修 2、建議修 10、第 2 輪建議修 3）：新算法（batch-avm-v2）兩項界限都已留出，警語寫被標出的批
# 大多來自哪一項（白話名 CHECK_PLAIN，不用帶術語的 CHECK_NAMES：警語在主畫面）與常見原因；T² 只能自考自時（建模批 < 5、no_spread）
# 用 FLAG_WARN_V2_T2SELF；舊模型（v1）照舊 FLAG_WARN
# 修正回合 1 R2（V2 必修 2；主代理擇定）：警語照主因分開寫。「輪流留出」只說兩項距離檢查（主因是其中一項時那一項的界限確實是留出
# 來的）；主因是「離建模資料太遠」時用 FLAG_WARN_V2_LEV——它的界限是固定的經驗規則（3 ×（方向數＋1）÷ 建模用的批數，施工圖 §10
# 已知限制 12），不是留出來的；主畫面不寫公式，式子在工程細節（LEV_RULE_TECH）
FLAG_WARN_V2 = ("正常的驗證批也常被標出，大多是「{main}」這一項：這一項的界限是用建模用的批輪流留出來算的，常見的原因是驗證期的製程和"
                "建模期不一樣（時間前後的變化）；建模用的批很少時，正常的新批也比較常被標出。先看是哪幾批{where}：{times}。")
FLAG_WARN_V2_LEV = ("正常的驗證批也常被標出，大多是「離建模資料太遠」這一項：它看這一批是不是落在建模資料沒涵蓋到的地方；這一項的界限"
                    "是固定的經驗規則，指標多、建模用的批少時常會標出。先看是哪幾批{where}：{times}。")
LEV_RULE_TECH = {   # {lim}／{lim_full}：_num3 的三位有效數字
    "features": "leverage（離建模資料太遠）的界限是固定的經驗規則：3 ×（指標數＋1）÷ 建模用的批數＝{lim}，不是留出來的。",
    "pls_scores": "leverage（離建模資料太遠）的界限是固定的經驗規則：3 ×（模型用到的成分數＋1）÷ 建模用的批數＝{lim}，不是留出來的。",
    "both": ("leverage（離建模資料太遠）的界限是固定的經驗規則：模型用到的成分 3 ×（成分數＋1）÷ 建模用的批數＝{lim}、全部指標"
             " 3 ×（指標數＋1）÷ 建模用的批數＝{lim_full}，任一超限就算，不是留出來的。"),
}
FLAG_WARN_V2_T2SELF = ("正常的驗證批也常被標出，大多是「{main}」這一項：{why}，「指標整體離中心多遠」的界限只能用建模用的批自己算，"
                       "新的正常批本來就常被標出。先看是哪幾批{where}：{times}。")
T2SELF_WHY = {"too_few": "建模用的批太少（少於 {need} 批；多一些建模用的批可以改善）",
              "no_spread": "建模用的批在這一項幾乎完全一樣"}
CHECK_PLAIN = {"t2": "指標整體離中心多遠", "spe": "指標之間的關係", "leverage": "離建模資料太遠"}
MANUAL_EXCLUDED_TEXT = "驗證期人工排除 {n} 批（框選 {a} 批、Gold {b} 批）"   # 第⑥關 gold_result 用同一句，字不變
MANUAL_SHARE_TEXT = "，占驗證期 {d} 批的 {pct}"
UNUSED_AFTER_TEXT = ("第②關框選的最後一個建模區間到 {end} 為止，之後還有 {m} 筆例行化驗沒有用（沒拿來建模、也沒拿來驗證）："
                     "把建模區間的結尾往前收，驗證就少考了這一段。")
CHANGES_ZERO = ("看過驗證成績後改設定：0 次（這份資料在這台伺服器上共驗證 {v} 次，設定都相同；之後改了設定再驗證，次數會寫在這裡，"
                "也會存進模型）。")
# 修正回合 2 R2-4（V2 建議 2）：拿掉外層括號、改成分句（裡面的「（Gold）」「（驗證 R² …）」「（台灣時間）」原本套到兩三層）
CHANGES_TEXT = ("看過驗證成績後改設定：{k} 次、試過 {d} 組不同設定。這份資料在這台伺服器上共驗證 {v} 次，誰驗證的都算；改了：{what}；"
                "第一次看到的結論是「{first}」：{first_at}，{first_by}。看過成績再回頭改，驗證就變成挑設定，成績會偏好看。")
CHANGES_AT_VALIDATION = ("這個模型驗證當下是 {k0} 次；到保存時共 {k} 次（之後又有人在這份資料上驗證了別的設定，保存前看過的都算進"
                         "挑選）。")
NO_USER = "沒填目前使用者"
PART_ZH = {"split": "第②關的切批設定或框選、第③關的參數", "gold": "第⑥關的合格基準（Gold）", "stats": "第⑤關的統計量",
           "features": "第⑦關的指標", "model": "第⑦關的模型種類"}   # model：F2 驗證者 2 必修 1（只有採用成分迴歸、係數縮小的指紋有這一項）
VALID_ONLY_TEXT = "驗證用的批全部來自建模資料裡沒出現過的段（第②關框的建模區間）：成績差是正常的，代表模型不能外推到新的操作條件。"
SKIPPED_TEXT = ("驗證用的批裡有 {n} 批的指標算不出來（有缺值，例如變異係數遇到平均接近 0），不評（它們的化驗值仍當下一批的"
                "「前一批化驗值」）：{times}。")
NEXT_TEXT = "看完結論，按「下一步」到第⑨關看每一批並保存模型。"
G1_TECH = ("化驗值本身有沒有偏（未校準，可能常誤報）：驗證用的批裡 {g} 批被標出。這項檢查還沒有校準（化驗值前後批相關時常誤報），"
           "所以不放在主畫面，也不算進上面的批數。")
G1_TECH_NA = "化驗值本身有沒有偏（未校準，可能常誤報）：沒有算（{reason}）。"
G1_TECH_AUDIT = ("化驗值本身有沒有偏（未校準，可能常誤報）：這段資料的批裡 {g} 批被標出。這項檢查還沒有校準（化驗值前後批相關時"
                 "常誤報），所以不放在主畫面，也不算進上面的批數。")   # AF7（W3c §3.3 第 4 點）：審查頁的工程細節
CHECK_NAMES = {"t2": "T²（指標整體離中心多遠）", "spe": "SPE（指標之間的關係）", "leverage": "leverage（離建模資料太遠）"}
# 修正回合 F14（V2 建議 8）：工程細節原本三層括號（名稱的括號、原因的括號、細節表外面再包一層），改成分句；意思不變
CHECK_INVALID = "{name}這項檢查目前無效，不算進批數：{why}。"
CHECK_WHY = {"spe": "控制限是 0，主成分全保留，指標之間的關係已含在 T² 那一項（全空間的距離），SPE 沒有東西可以另外算",
             "leverage": "界限 {lim:.3g} 大於 1，指標數接近或超過建模用的批數"}
# 建模用的批化驗值全部一樣、適用範圍的界限沒有建起來時（mapping.fit_batch_model 的 ad_ 是 None；實作者擇定，W3b 沒寫到）
CHECK_WHY_NO_AD = "界限沒有建起來，建模用的批化驗值全部一樣"
# P2-B1（施工圖 §3.7 第 7 點；審查 B 建議修 9）：無效的原因照實寫——批數不夠、完全重複、主成分全保留是三件不同的事；AF6 存的舊結果
# 在降維的模型上不再寫「主成分全保留」（和同頁的 REDUCED_SPE_TECH 矛盾）
CHECK_WHY_SPE_TOO_FEW = "建模用的批少於 {need} 批，沒辦法留批出來校準界限"
CHECK_WHY_SPE_NO_RESIDUAL = "有完全重複、或可由其他指標算出的指標，這一部分的關係不檢查"
CHECK_WHY_SPE_REDUCED_OLD = "先降維後保留的方向全用上了，沒有剩下的部分可以算（降維時丟掉的方向也看不到，見下一句）"
# 修正回合 1 D（V2「可以不修」第 3 條）：新模型（spe_reason＝"full"）主成分全保留時界限是 inf、不是 0，照實寫原因；「控制限是 0」的
# CHECK_WHY["spe"] 只留給 AF6 存的舊結果（沒有 spe_reason，那時的界限真的是 0）
CHECK_WHY_SPE_FULL = "主成分全保留，沒有剩下的部分可以另外算，指標之間的關係已含在 T² 那一項（全空間的距離）"
CHECK_WHY_LEV_NONE = "這個模型的建模用的批數不足以判斷（批數少於指標數＋2，或指標之間有完全重複）"
CHECK_WHY_LEV_PLS = "界限 {lim:.3g} 大於 1，建模用的批少於 3 ×（模型用到的成分數＋1）"   # 修正回合 1 D：一句不寫兩個冒號
REDUCED_SPE_TECH = ("這個模型先降維：SPE 只在保留下來的方向上算，看不到降維時丟掉的方向（P2 `draft_B.md` §1.2 第 2 點；P2-B1 要修的"
                    "就是這個），所以「有效的檢查都在建模範圍內」在這種情況下比字面上弱。")
LOG_SCOPE_DEMO = ("這是示範資料：名稱固定，這台伺服器上大家用它練習的驗證都記在同一份紀錄裡，次數會一直累加；拿自家資料建模時，"
                  "才是那份資料自己的次數。")
FLAG_TECH = "驗證期被標出的批：{times}。只算有效的檢查：{checks}。"   # 修正回合 F14：括號不套括號
MODEL_TECH = "模型：{kind}；可信範圍：CV+，依時間連續分塊（{k}）；R²＝1 − Σ(實測−預測)² ÷ Σ(實測−驗證批的平均)²。"
LOG_SCOPE_TECH = ("看過驗證成績後改設定的次數以這份資料（資料版本、機台、化驗項目）為單位、記在伺服器上：換分頁、重開瀏覽器或程式都"
                  "接著數；同一段資料重新匯入時，檔案或欄位設定有不同就會變成新的資料版本，從 0 數（完全相同的檔與欄位設定仍是同一個"
                  "資料版本，接著數）；從較舊的備份還原時，次數回到備份當時；兩個人輪流驗證不同設定時，相鄰兩次不同就算一次。")
# 實作者更正（W3b §1.3 第 19 點寫「重新匯入會變成新的資料版本」）：資料管理的資料版本身分＝上傳檔內容＋欄位設定＋解析設定的摘要
# （data_workspace.create_snapshot），完全相同的檔重新匯入拿到同一個資料版本，次數接著數；有任何不同才是新的資料版本
# 第⑨關（W3b §3.7）
SAVE_NOTICE = ("最後一步：保存模型", "看完下面每一批的結果，確認模型名稱與保存人，再按頁尾「保存模型」。保存後回「歷史分析」可再看；"
               "這不會啟動現場監控。同一組線別、產品別、料號別與化驗項目再存一次，版本號加 1，存過的檔不會被覆蓋。")
NAME_HELP = "預設＝線別／產品別／料號別／化驗項目／建模用的批第一天～最後一天；可改，1～100 字。"
SAVE_BY_HELP = "姓名或工號；照頁首的目前使用者帶入，可改。"
CARD_TITLES = ("這個模型能不能預測化驗值", "製程與品質的關係有沒有變", "預測能不能信")
CARD_G3_X = "{m} 批的製程指標超出建模範圍"
CARD_G3_X_NONE = "製程指標都在建模範圍內"
CARD_G3_X_PARTIAL = "有效的檢查都在建模範圍內"
CARD_G3_LEV_INVALID = "目前批數與指標數下，「離建模資料太遠」這項檢查無效，不算進批數。"
# P2-B1（施工圖 §3.7 第 8 點；審查 B 建議修 9）：「指標之間的關係」不檢查的兩種原因（主成分全保留〔full〕照 W3b 不寫、不變灰）
CARD_G3_SPE_INVALID = {"too_few": "目前建模用的批數下，「指標之間的關係」這項檢查無效，不算進批數。",
                       "no_residual": "有完全重複、或可由其他指標算出的指標，「指標之間的關係」這一部分不檢查，不算進批數。"}
CARD_G3_Y_BASE = "（建模用 {n} 批時，正常批也約有 {pct} 會落在這個範圍外，暫定規則）"   # P2 設計 §6.3 第 7 點：約 2/(n+1)
# P2-B1（施工圖 §3.7 第 13 點；審查 B 建議修 8）：U9 給使用者的說明寫了「畫面會寫『需確認不等於異常』」——簡易設定與 v1 報告的
#「預測適用域」卡（result_summary）加這一句
NOT_ABNORMAL = "需確認不等於異常：正常的批也可能被標出，先核對該時段的檢驗與操作紀錄。"
CARD_G3_Y_ON = "預測值超出建模時的範圍：{k} 批。"
CARD_G3_Y_OFF = "預測值收起，這一半不看。"
CARD_G3_WARN = "超過 {frac:.0%}（暫定）：第⑧關寫了可能的原因，先看是哪幾批。"
# AF7（施工圖 W3c §3.3 第 4 點；B 必修 2、5）：審查頁（audit=True）的卡片字。卡 1 的結論是建模時的（大字前加「建模時：」），小字不再
# 寫「之後審查與即時…」；卡 3 的警語不指第⑧關（審查頁沒有第⑧關）
CARD1_AUDIT_PREFIX = "建模時："
CARD1_AUDIT_SHOW = "建模時兩個最簡單的猜法都贏 {margin} 以上、R² 也大於 {floor:g}，這一頁顯示預測值。"   # F1（R-26）
CARD1_AUDIT_TOO_FEW = "建模時的驗證批只有 {n} 批，還沒證明能預測，預測值收起。"
CARD_G3_WARN_AUDIT = "超過 {frac:.0%}（暫定）：這段資料有不少批的製程指標和建模資料不一樣，先看是哪幾批（下圖紅點）。"
RESULT_PROMPT = "請先在第⑧關按「驗證」。"
DETAIL_ROWS = ("取樣時間", "化驗值", "預測值", "製程指標", "哪個參數把這一批推出建模範圍")
# 修正回合 F15（V2 建議 9）：只有 T² 超限、偏離表裡一個指標明顯主導時，「多個指標一起偏」講錯了；也用在 SPE 的第一名不明確時（F2）
PUSH_MULTI = "—（對不到單一參數，看下表）"
# 修正回合 F2（V2 必修 1）：SPE 重建貢獻（RBC）第一名與第二名的相對差不超過這個值＝平手（浮點雜訊；不是新的暫定判斷值）
RBC_TIE_REL = 1e-9
DEV_HEAD = ("指標", "這一批", "建模用的批的平均", "差（原單位）", "幾個標準差", "相對差")
DEV_TITLE = "每個指標偏離建模資料多少（前 10 個；依幾個標準差排）"
DEV_NOTE = ("被標出、但每個指標都只偏一點（幾個標準差都不大）時，是指標之間的關係變了：每個參數單看都正常，合起來不像建模資料——"
            "這正是單一參數的管制圖看不到的偏移。")
PRED_HIDDEN = "不顯示——{reason}"   # 修正回合 F14：理由本身有括號，不再包一層


def _pct(x) -> str:
    return f"{float(x):.0%}"


def _pct_fine(x) -> str:
    """小比例的百分比（修正回合 1 R1，V2 必修 1；主代理擇定）：1% 以上照 _pct 寫整數；小於 1% 寫一位小數——2/(n+1) 在建模批 ≥ 200 時
    小於 1%，取整會印成「0%」，意思反過來變成「正常批不會落在外面」；一位小數仍是 0.0（小於 0.05%）時寫一位有效數字，不寫 0；剛好是 0
    寫「0%」。R1b（主代理擇定）：照批數算的比例都用它（卡 3 的 2/(n+1)、第⑧關被標出、可信範圍蓋住、人工排除）；判斷值與設定
    （margin、1 − alpha）照舊用 _pct。AF7（施工圖 W3c §3.3 第 2 點）：0.995～1 之間無條件捨去到一位小數——249／250 原本四捨五入
    成「100%」，像是全部蓋住；剛好 1 才寫「100%」。"""
    v = float(x)
    if 0.995 <= v < 1:
        return f"{Decimal(repr(v * 100)).quantize(Decimal('0.1'), rounding=ROUND_FLOOR)}%"
    if v >= 0.01:
        return _pct(v)
    s = f"{v * 100:.1f}"
    return (s if float(s) > 0 else f"{v * 100:.1g}") + "%"


def _pp_fine(points) -> str:
    """百分點（COVER_TEXT 的「差 1 批就差幾個百分點」＝100／n）：1 以上照舊取整；小於 1 照 _pct_fine 的規則寫（修正回合 1 R1b：驗證批
    250 批時原本寫「差 0 個百分點」）。"""
    v = float(points)
    return str(int(round(v))) if v >= 1 else _pct_fine(v / 100)[:-1]


def _pred_text(verdict: dict) -> str:
    """「預測值要不要顯示」那一句（PRED_TEXT；「贏 10%」照 verdict 的 margin 印；F1：R² 的門檻照 verdict 記的 r2_floor 印）。"""
    margin = _pct(verdict["margin"])
    floor = verdict.get("r2_floor", DEFAULT.batch_skill_r2_floor)
    if verdict["show_prediction"]:
        return PRED_TEXT["show"].format(margin=margin, floor=floor)
    if verdict["status"] == "too_few":
        return PRED_TEXT["too_few"].format(n=verdict["n_valid"], vmin=verdict["valid_min"], floor=floor)
    return PRED_TEXT.get(verdict["status"], PRED_TEXT["none"]).format(margin=margin, floor=floor)


# ---------- F1（試點回報 R-26、R-27 第 1 點、R-30 第 2 點；施工圖 specs/F1.md §3.5）：存檔裡的結論怎麼讀、成績下面的幾句、兩組對照 ----------
def current_verdict(hold: dict) -> dict:
    """這份 holdout（剛驗證完的，或模型存檔、驗證紀錄裡存的）的結論照 F1 的規則讀（F1 §11 第 5 件）：
    fs.upgrade_verdict(hold["verdict"], hold.get("model"), config=DEFAULT)。F1 之後算的原樣（r2_floor 照存的、rule_changed＝False）；
    F1 之前舊規則判的「有一點預測力」而 R² 沒有大於現在的門檻 → level_only（old_status 記舊的、r2_floor 補現在的；do_g2 不動）。
    回複本，不改 hold（存檔、快取裡的報告都不能被改到）。config 明確傳本模組的 DEFAULT（呼叫當下才讀），測試換得掉門檻。"""
    return fs.upgrade_verdict(hold["verdict"], hold.get("model"), config=DEFAULT)


def _fix2(v) -> str:
    """兩位小數（F1；_corr_text 的第一步）：None →「—」；四捨五入後是「-0.00」的寫「0.00」（相關接近 0 的負數不印負號）。"""
    if v is None:
        return "—"
    s = format(float(v), ".2f")
    return "0.00" if s == "-0.00" else s


def _ratio_text(v, *, floor: bool = False) -> str:
    """起伏比（F1）：None →「—」；小於 0.1 印三位、其他兩位。floor＝判成常數時：無條件捨去，印出來的不會比門檻大（0.0499 印 0.049，
    不印 0.050）；其他四捨五入（一律捨去會把 0.12999999999999998 印成 0.12，2.0 版 sims/v4、v5）。"""
    if v is None:
        return "—"
    x = float(v)
    places = 3 if x < 0.1 else 2
    if floor:
        return str(Decimal(repr(x)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_FLOOR))
    return format(x, f".{places}f")


def _pct_exact(x) -> str:
    """判斷值的百分比照設定值原樣印（F1 5.0 版，審查 A 第 4 輪必修 1）：f"{100 * x:g}%"——0.05 →「5%」、0.025 →「2.5%」、0.1 →「10%」。
    畫面寫「不到化驗值的 X%」，X 一定要是判成常數用的那個值；現有 _pct（f"{x:.0%}"）取整，0.025 會印「2%」，起伏比 0.022 時
    「不到 2%」就說錯。"""
    return f"{100 * float(x):g}%"


def _corr_text(v) -> str:
    """相關的兩位小數（F1；正式那一行與兩組對照共用）：None →「—」；照 _fix2（四捨五入、不印「-0.00」），只有會印到
    DEFAULT.batch_dir_min_corr 另一側時才往正確那一側取到小數 2 位：0.3999 印 0.39，不印 0.40——下面同一塊的原因句寫「相關不到 0.4」；
    0.4 照印 0.40（≥ 0.4 寫「相關至少 0.4」）。dmin 用現在的值：原因句也是畫面當下用它判的。寫法同 fs.r2_side_text，只是比較是「≥」
    （相關至少 dmin 才算）：x < d 而印出來 ≥ d → ROUND_FLOOR；x ≥ d 而印出來 < d（d 不是兩位小數時才會）→ ROUND_CEILING；最後
    「-0.00」寫「0.00」。"""
    if v is None:
        return "—"
    x, d = float(v), float(DEFAULT.batch_dir_min_corr)
    s = _fix2(x)
    if x < d and float(s) >= d:
        s = str(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_FLOOR))
    elif x >= d and float(s) < d:
        s = str(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_CEILING))
    return "0.00" if s == "-0.00" else s


def _r2_shown(status, r2, floor) -> str:
    """結論旁邊的 R²（F1 5.0 版；verdict_title 的尾巴與兩組對照的 {r2} 共用）：None →「—」；一律無條件捨去到小數 2 位（現有的作法：
    0.4996 印 0.49，不跑到 min_r2 以上）；status 是 skill／some_skill 而捨去後 ≤ floor 時改無條件進位（0.004 印 0.01、門檻 0.3 時
    0.302 印 0.31——R² 大於門檻才判得到這兩種，印在門檻上會和預測值那一句的「R² 也大於 0」打架）；最後「-0.00」寫「0.00」。floor＝
    那一份結論記的 r2_floor（F1 之前存的沒有記時，就是換算用的那個門檻）。floor 和 min_r2 差不到 0.02 時可能沒有兩位小數印得進兩者
    之間，所以 config 的註解寫「要比 batch_skill_min_r2 小 0.02 以上」（F1 §10 第 26 點）。"""
    if r2 is None:
        return "—"
    x = float(r2)
    s = str(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_FLOOR))
    if status in ("skill", "some_skill") and float(s) <= float(floor):
        s = str(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_CEILING))
    return "0.00" if s == "-0.00" else s


def reason_line(hold: dict) -> str | None:
    """成績下面「為什麼還不能算有預測力」那一句（F1 §11 第 3 件；兩句都只寫一定成立的事，不寫偏差校正救得了或救不了，§2.7 x1）。
    cur＝current_verdict(hold)、p＝hold.get("pred")、r2＝hold["model"].get("r2")、dmin＝DEFAULT.batch_dir_min_corr。
    - p 是 None（F1 之前存的）、cur["status"] 是 too_few、p["constant"]、p["corr"] 或 p["sd_ratio"] 是 None、r2 是 None、
      或 fs.r2_passes(r2, cur["r2_floor"])（R² 過了「做出這個結論用的」門檻）→ None。
    - r＝p["corr"] ≥ dmin（不論結論是哪一種：報告的例子 §2.3 全期 Y2 是「沒有預測力」）：r2 > 0 → None（門檻設成正的、R² 在 0 和
      門檻之間：下面兩句都是對「不比每一批都猜被評的這幾批自己的平均好」寫的，這時不成立）；q＝p["sd_ratio"] < 2·r → LEVEL_DIR_TEXT
      （扣掉整體偏差後 R²＝2rq − q² > 0：問題在整體水準）；否則 LEVEL_SWING_TEXT（扣掉偏差後仍 ≤ 0；起伏比它猜對的部分大）。
    - r < dmin 而且 cur["status"] 是 level_only → LEVEL_FLAT_TEXT；其他 None。
    三句都只填 dmin。"""
    p = hold.get("pred")
    if p is None:
        return None
    cur = current_verdict(hold)
    r2 = (hold.get("model") or {}).get("r2")
    if (cur["status"] == "too_few" or p.get("constant") or p.get("corr") is None or p.get("sd_ratio") is None or r2 is None
            or fs.r2_passes(r2, cur["r2_floor"])):
        return None
    dmin = float(DEFAULT.batch_dir_min_corr)
    r, q = float(p["corr"]), float(p["sd_ratio"])
    if r >= dmin:
        if float(r2) > 0:
            return None
        return (LEVEL_DIR_TEXT if q < 2 * r else LEVEL_SWING_TEXT).format(dmin=dmin)
    return LEVEL_FLAT_TEXT.format(dmin=dmin) if cur["status"] == "level_only" else None


def pred_spread_lines(hold: dict) -> list:
    """R-30 第 2 點的畫面（第⑧關、驗證頁共用）：hold 沒有 "pred"（F1 之前存的）→ []。sd_ratio 是 None → [PRED_SPREAD_NA]（兩個數都
    沒印，不接 PRED_SPREAD_FEW）；否則一段：起伏比（判成常數時無條件捨去）＋相關（corr 是 None → PRED_CORR_CONST）＋（結論是 too_few
    時）PRED_SPREAD_FEW；constant 時再加一則橘框 PRED_CONST_TEXT（{pct}＝那一份 pred 記的 const_max）＋（印了相關時）PRED_CONST_CORR；
    reason_line 有字時再加那一句。"""
    p = hold.get("pred")
    if p is None:
        return []
    if p.get("sd_ratio") is None:
        return [html.P(PRED_SPREAD_NA.format(why=PRED_SPREAD_WHY.get(str(p.get("reason")), PRED_SPREAD_WHY["flat"])))]
    corr = p.get("corr")
    text = PRED_RATIO_TEXT.format(ratio=_ratio_text(p["sd_ratio"], floor=bool(p.get("constant"))))
    text += PRED_CORR_CONST if corr is None else PRED_CORR_TEXT.format(corr=_corr_text(corr))
    if current_verdict(hold)["status"] == "too_few":
        text += PRED_SPREAD_FEW
    out: list = [html.P(text)]
    if p.get("constant"):
        note = PRED_CONST_TEXT.format(pct=_pct_exact(p.get("const_max", DEFAULT.batch_const_pred_sd_ratio)))
        out.append(wb.notice("請留意", note + (PRED_CONST_CORR if corr is not None else ""), "warning"))
    line = reason_line(hold)
    if line:
        out.append(html.P(line))
    return out


def _alt_holdout(c: dict, xs, split: dict, cols: list, m, valid_alt: list) -> dict | None:
    """另一組驗證批的成績（F1；R-27 第 1 點的對照，只列出、不影響正式結論）。valid_alt＝這一組的驗證批（照 c["batch_ids"] 的順序；
    可含指標算不出的批）。指標算得出的才評；序列照 fs.holdout_sequence——valid_alt 裡的批照時間在序列裡（指標算不出的只當下一批的
    前一批），不在 valid_alt 的不在序列裡；全期平均仍只用建模用的批；模型照用、不重建（每批的預測只看自己那一列，和正式那一次的
    同一批預測值相同）。沒有能評的批 → None。回 {"holdout", "holdout_ids", "evaluated", "nonfinite"}（JSON 安全）。"""
    where = {str(s): i for i, s in enumerate(c["batch_ids"])}
    X = xs[cols].to_numpy(dtype=float)[[where[s] for s in valid_alt]]
    finite = np.isfinite(X).all(axis=1)
    evaluated = [s for s, ok in zip(valid_alt, finite) if ok]
    nonfinite = [s for s, ok in zip(valid_alt, finite) if not ok]
    if not evaluated:
        return None
    yhat = [float(b["yhat"]) for b in score_batches(m, X[finite])["batches"]]
    seq = fs.holdout_sequence(c["batch_ids"], train_ids=split["train_ids"], dropped_ids=split["train_dropped_shared_ids"],
                              valid_ids=valid_alt, evaluated_ids=evaluated)
    y_seq = np.asarray(c["y"], dtype=float)[[where[s] for s in seq["ids"]]]
    hold = fs.holdout_skill(y_seq, seq["eval_idx"], seq["mean_idx"], yhat)
    return {"holdout": hold, "holdout_ids": list(seq["ids"]), "evaluated": evaluated, "nonfinite": nonfinite}


def excluded_back(c: dict, xs, split: dict, cols: list, m, reasons: dict) -> dict | None:
    """「放回來一起算」（F1 §11 第 9 件 (a)）：out＝split["valid_side_excluded_ids"]（驗證期在第⑥關排除的批，任何原因）；沒有 → None。
    shared＝out 裡時窗和 split["train_ids"] 任一批共用製程列的（lb.shares_rows）——不能放回來（模型已經用那一批建了）；back＝out 扣掉
    shared；reasons＝每批的排除原因（模型設定記的確認結果；只拿來寫畫面字，沒有的記 manual）。回 {"ids", "shared", "nonfinite"（只數
    放回來的批）, "reasons", "holdout"（放回來一起算的成績；全部都放不回來或沒有能評的批時 None）, "holdout_ids"}。"""
    out = [str(s) for s in split["valid_side_excluded_ids"]]
    if not out:
        return None
    where = {str(s): i for i, s in enumerate(c["batch_ids"])}
    spans = c["spans"]
    train = [where[str(s)] for s in split["train_ids"]]
    shared = [s for s in out if any(lb.shares_rows(spans[where[s]], spans[j]) for j in train)]
    back = [s for s in out if s not in set(shared)]
    why = {s: str(reasons.get(s, "manual")) for s in out}
    if not back:
        return {"ids": [], "shared": shared, "nonfinite": [], "reasons": why, "holdout": None, "holdout_ids": []}
    keep = set(str(s) for s in split["valid_ids"]) | set(back)
    alt = _alt_holdout(c, xs, split, cols, m, [str(s) for s in c["batch_ids"] if str(s) in keep])
    return {"ids": back, "shared": shared, "nonfinite": [s for s in back if alt is not None and s in alt["nonfinite"]],
            "reasons": why, "holdout": None if alt is None else alt["holdout"],
            "holdout_ids": [] if alt is None else alt["holdout_ids"]}


def outliers_kept_out(c: dict, xs, split: dict, cols: list, m, flagged: list, local_of: dict) -> dict:
    """「不算明顯離群的批」（F1 §11 第 9 件 (b)）：kept＝flagged 裡在 split["valid_ids"] 的批（明顯離群、沒排除，在正式成績裡當一般
    驗證批算的）。kept 是空的 → {"ids": [], "local": [], "holdout": None}；否則那幾批不評、也不當下一批的「前一批化驗值」，回
    {"ids": kept, "local": 取樣時間, "holdout": 那一組的成績或 None}。"""
    valid = [str(s) for s in split["valid_ids"]]
    kept = [str(s) for s in flagged if str(s) in set(valid)]
    if not kept:
        return {"ids": [], "local": [], "holdout": None}
    alt = _alt_holdout(c, xs, split, cols, m, [s for s in valid if s not in set(kept)])
    return {"ids": kept, "local": [local_of[s] for s in kept], "holdout": None if alt is None else alt["holdout"]}


_BACK_REASON_ORDER = ("lab_error", "box", "manual", "unstable", "spec", "outlier")   # 「放回來」那一句列原因的順序


def _alt_parts(hold: dict) -> tuple:
    """兩組對照共用的數字：(R²（_r2_shown，和結論標題的尾巴同一個印法）, 比前一批化驗值, 比全期平均, 結論名稱〔不接尾巴〕)。"""
    v = hold["verdict"]
    r2 = _r2_shown(v["status"], hold["model"].get("r2"), v.get("r2_floor", DEFAULT.batch_skill_r2_floor))
    return (r2, _vs(hold["model"]["rmse"], hold["last_value"]["rmse"]), _vs(hold["model"]["rmse"], hold["mean"]["rmse"]),
            VERDICT_TITLE.get(str(v["status"]), str(v["status"])))


def _spread_brief(p) -> str:
    """「不算這幾批」那一組的起伏比與相關（一批離群就能把正式那一組的這兩個數拉走，§2.7 x4）：p 是 None 或算不出 →「」；判成常數而
    接了相關時再接 KEPT_OUT_CONST（和正式那一組常數時接 PRED_CONST_CORR 同一個規則）。"""
    if p is None or p.get("sd_ratio") is None:
        return ""
    s = KEPT_OUT_SPREAD.format(ratio=_ratio_text(p["sd_ratio"], floor=bool(p.get("constant"))))
    if p.get("corr") is not None:
        s += KEPT_OUT_CORR.format(corr=_corr_text(p["corr"]))
        if p.get("constant"):
            s += KEPT_OUT_CONST
    return s


def alt_lines(res: dict) -> list:
    """第⑧關「驗證期人工排除…」下面的幾句（F1；兩段各自判斷，回 html.P 的清單）。
    - res.get("valid_excluded_back") 是 None（沒有驗證期排除，或 F1 之前存的）→ 這一段不寫；否則各原因的批數照 _BACK_REASON_ORDER
      寫成「化驗錯誤 1 批、框選 1 批」（GOLD_TAGS）。全部都放不回來 → BACK_NONE；有放不回來的批 → BACK_LEAD_SOME，否則 BACK_LEAD，
      接 ALT_SCORE_TEXT；放回來的批有指標算不出的再加 BACK_NONFINITE。
    - res.get("valid_outliers_kept") 有批 → VALID_KEPT_8_TEXT，再接 KEPT_OUT_TEXT（那一組的起伏比與相關，_spread_brief）或 KEPT_OUT_NONE。
    新鍵一律用 .get 讀（F1 之前存的、手組的夾具都沒有）。"""
    out: list = []
    back = res.get("valid_excluded_back")
    if back is not None:
        reasons = dict(back.get("reasons") or {})
        codes = [r if r in GOLD_TAGS else "manual" for r in reasons.values()]
        why = "、".join(f"{GOLD_TAGS[r]} {codes.count(r)} 批" for r in _BACK_REASON_ORDER if codes.count(r))
        hold = back.get("holdout")
        if hold is None:
            out.append(html.P(BACK_NONE.format(k=len(reasons))))
        else:
            shared = list(back.get("shared") or [])
            n = hold["n_valid"]
            lead = (BACK_LEAD_SOME.format(k=len(reasons), why=why, s=len(shared), m=len(back.get("ids") or []), n=n) if shared
                    else BACK_LEAD.format(k=len(reasons), why=why, n=n))
            r2, a, b, title = _alt_parts(hold)
            out.append(html.P(lead + ALT_SCORE_TEXT.format(r2=r2, a=a, b=b, title=title)))
            if back.get("nonfinite"):
                out.append(html.P(BACK_NONFINITE.format(f=len(back["nonfinite"]))))
    kept = res.get("valid_outliers_kept") or {}
    if kept.get("ids"):
        k = len(kept["ids"])
        out.append(html.P(VALID_KEPT_8_TEXT.format(k=k, times="、".join(str(t) for t in kept.get("local") or []))))
        hold = kept.get("holdout")
        if hold is None:
            out.append(html.P(KEPT_OUT_NONE.format(k=k)))
        else:
            r2, a, b, title = _alt_parts(hold)
            out.append(html.P(KEPT_OUT_TEXT.format(k=k, n=hold["n_valid"], r2=r2, a=a, b=b,
                                                   spread=_spread_brief(hold.get("pred")), title=title)))
    return out


def lev_over(b: dict, ad: dict) -> bool:
    """一批的 leverage 有沒有超限（不看這項檢查有不有效）。P2-B1 起每批都有 leverage_over（PLS 在批數夠時是全空間與潛在空間
    兩個量的聯集，一個 leverage > lev_limit 表達不了）；AF6 存的舊結果沒有這個鍵（也沒有 leverage_space）→ 照舊 leverage > lev_limit。
    模型是兩個量的聯集（leverage_space == "both"）而這一批少了 leverage_over → 丟 ValueError（結果被截掉了鍵，不能默默改用只看潛在
    空間的舊式子；Rule 12，施工圖 2.2 版）。"""
    if "leverage_over" in b:
        return bool(b["leverage_over"])
    if ad.get("leverage_space") == "both":
        raise ValueError("這一批的結果少了 leverage_over，但這個模型的「離建模資料太遠」是兩個量的聯集，不能改用舊式子（程式錯誤）。")
    return (b.get("leverage") is not None and ad.get("lev_limit") is not None
            and float(b["leverage"]) > float(ad["lev_limit"]))


def process_flags(b: dict, summary: dict) -> dict:
    """一批的「製程指標超出建模範圍」（W3b §1.3 第 12 點；審查 B 必修 1）：只算有效的檢查。
    t2＝b["t2_over"]；spe_valid＝not limit_is_zero(summary["spe_lim"])，spe＝spe_valid and b["spe_over"]；
    ad＝summary.get("applicability") or {}，lev_valid＝bool(ad.get("leverage_informative"))，lev＝lev_valid and lev_over(b, ad)
    （P2-B1：讀每批的 leverage_over，PLS 是兩個 leverage 的聯集；AF6 存的舊結果沒有這個鍵時照舊 leverage > lev_limit）；
    any＝t2 or spe or lev。G1（化驗值偏移）與「預測值超出範圍」（yhat_in_range、g3_ad_alarm）一律不看。回 {"t2", "spe",
    "leverage", "any", "spe_valid", "lev_valid"}。新模型的條件和 BatchAvmModel.domain() 的 anomaly 逐條相同（T-D27）。"""
    t2 = bool(b.get("t2_over"))
    spe_valid = not limit_is_zero(summary.get("spe_lim"))
    spe = bool(spe_valid and b.get("spe_over"))
    ad = summary.get("applicability") or {}
    lev_valid = bool(ad.get("leverage_informative"))
    lev = bool(lev_valid and lev_over(b, ad))
    return {"t2": t2, "spe": spe, "leverage": lev, "any": bool(t2 or spe or lev), "spe_valid": spe_valid,
            "lev_valid": lev_valid}


def g2_status(res: dict, *, audit: bool = False) -> dict:
    """「製程與品質的關係有沒有變」（W3b §1.3 第 15 點；審查 B 必修 2、複核第 1 條）：可判斷的批數 a＝殘差監控實際判斷的批數；
    沒判斷的 n−a 批分三種寫——殘差監控的域閘拿掉、卡 3 也算到的（off：製程指標和建模資料差太多）、域閘只因控制限是 0 的 SPE
    拿掉的（off_invalid：只因一項目前無效的檢查被跳過；修正回合 F4）與其餘（other：白化吃掉的，前後相關的修正要用到前一批），
    各自大於 0 才寫；不借用卡 3 給 leverage 的白話名。a 少於 batch_g2_min_judged 一律「資料不足」（有偏移跡象時橘色）；a＝0 時
    一定不是綠燈。「需確認」時接第一次告警在哪一批、偏高還是偏低（修正回合 F3）。回 {"label", "tone", "a", "n", "off",
    "off_invalid", "other", "body"（卡 2 的小字：狀態後面的說明）, "text"（第⑧關的一句＝G2_HEAD＋狀態＋「——」＋body）}。
    ``audit``（AF7，W3c §3.3 第 5 點；B 必修 2）：審查頁「不做」時寫建模時的原因（G2_TEXT_AUDIT；nv＝res["holdout"]["n_valid"]，
    審查頁的 holdout 是模型保存時的），其餘逐字不變。"""
    n = len(res["sample_ids"])
    r = (res.get("y_monitor") or {}).get("residual") or {}

    def out(label: str, tone: str, body: str, **counts) -> dict:
        base = {"a": 0, "n": n, "off": 0, "off_invalid": 0, "other": 0, **counts}
        return {**base, "label": label, "tone": tone, "body": body, "text": f"{G2_HEAD}{label}——{body}"}
    if "skipped" in r:
        key = "off_few" if r["skipped"] == "too_few" else "off_mean"
        if audit:
            return out("不做", "unknown", G2_TEXT_AUDIT[key].format(nv=res["holdout"]["n_valid"], n=n))
        return out("不做", "unknown", G2_TEXT[key].format(n=n))
    if "unavailable" in r:
        raw = str(r["unavailable"])
        reason = G2_UNAVAILABLE_FEW.format(need=DEFAULT.g1_min_golden) if "g1_min_golden" in raw else raw.rstrip("。")
        return out("資料不足", "unknown", G2_TEXT["unavailable"].format(reason=reason, n=n))
    a, off_all = int(r.get("n_measured") or 0), int(r.get("n_off_domain") or 0)
    invalid = min(off_all, _off_invalid_only(res))   # 修正回合 F4：域閘只因控制限是 0 的 SPE 拿掉的批，卡 3 不算
    off = off_all - invalid
    other = max(0, n - a - off_all)
    rest = "".join("；" + t for t in ([G2_REST_OFF.format(k=off)] if off > 0 else [])
                   + ([G2_REST_INVALID.format(k=invalid)] if invalid > 0 else [])
                   + ([G2_REST_WHITEN.format(k=other)] if other > 0 else []))
    counts = {"a": a, "off": off, "off_invalid": invalid, "other": other}
    if a < int(DEFAULT.batch_g2_min_judged):
        alarm = bool(r.get("alarm"))
        return out("資料不足", "warning" if alarm else "unknown",
                   G2_TEXT["few_judged"].format(a=a, n=n, amin=DEFAULT.batch_g2_min_judged, rest=rest,
                                                alarm=G2_FEW_ALARM.format(a=a) if alarm else ""), **counts)
    if r.get("alarm"):
        return out("需確認", "alarm", G2_TEXT["alarm"].format(a=a, n=n, rest=rest, at=_first_alarm(res, r)), **counts)
    return out("未觸發", "healthy", G2_TEXT["healthy"].format(a=a, n=n, rest=rest), **counts)


def _off_invalid_only(res: dict) -> int:
    """殘差監控的域閘拿掉、卡 3 卻不算的批數（修正回合 F4，V1 S-1，主代理擇定 (a)）：SPE 的控制限是 0（limit_is_zero）時，只有
    SPE 超限、T² 沒超限的批。域閘＝MSPC 的 T² 或 SPE 超限（residual.score_residuals 用 model.mspc_.is_anomaly，和 score_batches
    的 anomaly 同一個判法、同一組驗證批）；卡 3 只算有效的檢查（process_flags）。P2-B1 起殘差監控讀 BatchAvmModel.domain()（新模型＝
    只算有效的檢查），新模型這裡一律是 0；這個函式只剩 AF6 存的舊結果（舊模型照舊算法）用得到。"""
    if not limit_is_zero((res.get("summary") or {}).get("spe_lim")):
        return 0
    return sum(1 for b in res.get("batches") or [] if b.get("spe_over") and not b.get("t2_over"))


def _first_alarm(res: dict, r: dict) -> str:
    """「需確認」時第一次告警在哪一批（修正回合 F3）：殘差監控收的是驗證用的批（res["sample_ids"] 的順序；離開建模範圍的批是空值、
    留著位置），白化（whiten）回傳同長度的序列、不位移，所以 first_alarm_idx 就是 res["sample_local"] 的第幾個。direction＝up：
    殘差變大＝化驗值比預測值高。沒有 first_alarm_idx（或對不到批）時回空字串，只寫前半句。"""
    i = r.get("first_alarm_idx")
    local = list(res.get("sample_local") or [])
    if i is None or isinstance(i, bool) or not 0 <= int(i) < len(local):
        return ""
    way = {"up": "高", "down": "低"}.get(str(r.get("direction")))
    at = str(local[int(i)])
    return G2_ALARM_AT.format(at=at, way=way) if way else G2_ALARM_AT_PLAIN.format(at=at)


def unused_after_modeling(c: dict) -> dict:
    """第②關框選的最後一個建模區間結尾之後、沒用到的例行化驗（審查 B 建議；W3b §1.3 第 26 點）：沒框 → {"m": 0, "end_local": None}；
    否則 upper＝合併後最後一段的迄，m＝batch_rows 裡例行、時窗有結尾、時窗最後一刻（window_end − 1 奈秒）≥ upper 的筆數（和
    time_split 的框選計數同一個錨點，W3a §4.8）；end_local＝upper 的當地時間。"""
    merged = (c.get("intervals") or {}).get("merged")
    if not merged:
        return {"m": 0, "end_local": None}
    upper = pd.Timestamp(merged[-1][1])
    br = c["batch_rows"]
    rt = br[br["kind"] == "routine"]
    m = 0
    for end in rt["window_end"]:
        if not pd.isna(end) and pd.Timestamp(end) - pd.Timedelta(1, unit="ns") >= upper:
            m += 1
    return {"m": int(m), "end_local": bo.local_text(upper, str(c["rule"]["timezone"]))}


def cut_recipe_for_model(c: dict, meta: dict, cols: list, split: dict) -> dict:
    """這個模型的切批與每批特徵配方（JSON）：切批配方 → 填第⑤關的統計量與模型的特徵欄（with_features）→ 填例行時刻與帶 Gold 的
    分割點（with_outputs；交接 AF4）→ recipe_to_dict。"""
    r = recipe_from_dict(c["recipe"])
    r = with_features(r, list(meta["transform"]["stats"]), list(cols))
    return recipe_to_dict(with_outputs(r, c, split))


def model_recipe(res: dict, meta: dict, *, labels: dict, validation: dict) -> BatchRecipe:
    """保存時：這個模型的配方再填五段模型紀錄（with_record）。selection＝第⑦關的 feature_select 原樣；model 用驗證時記的模型資訊
    （alpha 用模型自己的設定）與這個模型自己的算法（P2-B1：model_info.algorithm；沒有＝AF6 的舊結果＝batch-avm-v1）。"""
    mi = res["model_info"]
    g = meta["gold"]
    return with_record(recipe_from_dict(res["_recipe"]), selection=meta["feature_select"],
                       gold={"ids": list(g["gold"]), "excluded": dict(g["excluded"]), "basis": g["basis"], "by": g["by"]},
                       model={"mapping_kind": mi["mapping_kind"], "cv_fold_mode": mi["cv_fold_mode"],
                              "cv_folds": mi["cv_folds"], "alpha": mi["alpha"], "n_train": res["n_train"],
                              "n_features": mi["n_features"], "reduced": mi["reduced"],
                              "algorithm": mi.get("algorithm", "batch-avm-v1")},
                       labels=labels, validation=validation)


# 九關更新 §3.4（檢視 A5、C9）：歷史分析的模型報告與驗證頁 ① 的「這個模型的做法」（只讀配方）
METHOD_TITLE = "這個模型的做法"
METHOD_RULE = ("批的範圍：{extent}（延遲 {delay}）；例行間隔 {cadence}，例行時刻前後 {tol}內算例行；每個參數至少 {per:.0%} 有效、"
               "至少 {steady:.0%} 在穩態。")
METHOD_FEATURES = "統計量：{stats}；製程參數 {n} 個，每個參數配一種統計量＝一個指標。"
METHOD_ADOPTED = "第⑦關採用「{group}」那一組，共 {k} 個指標：{names}。"
METHOD_MORE = "…等 {k} 個"
METHOD_SHOWN = 10  # 指標列前幾個
METHOD_BOXES = "建模區間：{a}；排除區間 {b} 段；建模用 {n_train} 批、驗證用 {n_valid} 批。"
METHOD_WHOLE = "沒有框，整份資料都算"


def method_lines(recipe_d: dict) -> list[str] | None:
    """存好的模型的配方 → 「這個模型的做法」幾句白話（九關更新 §3.4）：批的範圍與長度、延遲、例行間隔（單位照第①關：例行間隔 1 小時
    以上用小時）、統計量（中文）、參數幾個、第⑦關採用哪一組與幾個指標（列前 METHOD_SHOWN 個）、建模區間與排除區間各幾段、建模用與
    驗證用各幾批。只讀配方的 batch_rule、features、intervals、selection.adopted、model.n_train、validation.current.n_valid；較早版本
    存的模型缺任何一個鍵（或型別不對）→ None（這一段不出現，其餘畫面照舊）。"""
    try:
        r, f = recipe_d["batch_rule"], recipe_d["features"]
        u = 60.0 if float(r["cadence_minutes"]) >= 60 else 1.0
        unit = "小時" if u == 60.0 else "分鐘"

        def shown(minutes) -> str:
            return f"{round(float(minutes) / u, 2):g} {unit}"
        extent = f"化驗前固定 {shown(r['window_minutes'])}" if r["extent"] == "fixed" else "兩次例行化驗之間"
        stats = [str(s) for s in f["stats"]]
        stat_text = "、".join(STAT_ZH.get(s, s) for s in STAT_ORDER if s in stats)
        selected = [str(c) for c in f["selected"]]
        names = "、".join(_indicator_name(c) for c in selected[:METHOD_SHOWN])
        if len(selected) > METHOD_SHOWN:
            names += METHOD_MORE.format(k=len(selected))
        adopted = recipe_d["selection"]["adopted"]
        modeling, excluded = recipe_d["intervals"]["modeling"], recipe_d["intervals"]["excluded"]
        lines = [METHOD_RULE.format(extent=extent, delay=shown(r["delay_minutes"]), cadence=shown(r["cadence_minutes"]),
                                   tol=shown(float(r["tol_frac"]) * float(r["cadence_minutes"])),
                                   per=float(r["per_param_min"]), steady=float(r["min_steady"])),
                METHOD_FEATURES.format(stats=stat_text, n=len(f["params"])),
                METHOD_ADOPTED.format(group=GROUP_NAMES.get(adopted, str(adopted)), k=len(selected), names=names),
                METHOD_BOXES.format(a=f"{len(modeling)} 段" if modeling else METHOD_WHOLE, b=len(excluded or []),
                                    n_train=int(recipe_d["model"]["n_train"]),
                                    n_valid=int(recipe_d["validation"]["current"]["n_valid"]))]
        spec = recipe_d["selection"].get("model")
        if isinstance(spec, dict):   # F2：採用成分迴歸、係數縮小時最後再加一句（放最後：前 4 句的位置不變；舊模型沒有這個鍵）
            lines.append(METHOD_MODEL.format(text=model_kind_text(recipe_d["model"]["mapping_kind"], spec)))
        return lines
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def method_view(recipe_d: dict) -> list:
    """「這個模型的做法」小標＋method_lines 的每一句（html.P）；缺鍵的較早模型 → []（這一段不出現）。"""
    lines = method_lines(recipe_d)
    if lines is None:
        return []
    return [html.H5(METHOD_TITLE, style={"margin": "10px 0 4px"}), *[html.P(s, className="pg-help") for s in lines]]


def seen_of(res: dict, *, entry_id: str, by: str) -> dict:
    """驗證紀錄的一筆（W3b §4.6）：這次驗證的時間、操作人、指紋與 parts、結論代碼、驗證批數、R² 的判斷值與三列成績。F1：另記這個
    結論用的 R² 門檻（r2_floor；_ENTRY_KEYS 不改——多的鍵讀得回來，F1 之前的紀錄沒有這個鍵也照讀，就是靠它分辨要不要換算）。"""
    hold = res["holdout"]
    v = hold["verdict"]
    return {"id": entry_id, "at": res["validated_at"], "by": by, "fingerprint": res["fingerprint"],
            "parts": res["fingerprint_parts"], "status": v["status"], "n_valid": hold["n_valid"], "min_r2": v["min_r2"],
            "model": hold["model"], "last_value": hold["last_value"], "mean": hold["mean"], "r2_floor": v["r2_floor"]}


def validation_history(entries: list, entry_id: str) -> dict:
    """伺服器上這份資料的驗證紀錄（依時間）→ first_seen（第一筆）、current（id＝entry_id 的那一筆，找不到 → None）、changes
    （相鄰兩筆的指紋不同就記一筆：at、by、what〔依 split、gold、stats、features、model 的順序列出 parts 不同的部分〕、fingerprint、
    status；改回原來的設定也算一次——那也是看過成績後的改動；指紋相同不記）、n_changes、n_changes_at_current（算到 current
    那一筆為止；current 是 None → None）、n_settings（不同指紋的個數＝試過幾組不同設定）、n_validations。

    Raises:
        ValueError: entries 是空的。
    """
    if not entries:
        raise ValueError("這份資料還沒有任何驗證紀錄。")
    at = next((i for i, e in enumerate(entries) if e.get("id") == entry_id), None)
    changes: list = []
    upto = None if at is None else 0
    for i in range(1, len(entries)):
        a, b = entries[i - 1], entries[i]
        if a.get("fingerprint") == b.get("fingerprint"):
            continue
        pa, pb = a.get("parts") or {}, b.get("parts") or {}
        changes.append({"at": b.get("at"), "by": b.get("by"), "what": [k for k in PART_ZH if pa.get(k) != pb.get(k)],
                        "fingerprint": b.get("fingerprint"), "status": b.get("status")})
        if at is not None and i <= at:
            upto = len(changes)
    return {"first_seen": entries[0], "current": None if at is None else entries[at], "changes": changes,
            "n_changes": len(changes), "n_changes_at_current": upto,
            "n_settings": len({e.get("fingerprint") for e in entries}), "n_validations": len(entries)}


def validation_record(res: dict, history: dict) -> dict:
    """配方 validation 段（W3b §4.2）：這次驗證的指紋與 parts、紀錄的鍵與這一筆的 id、第一次與這一次的那一筆、看過成績後的改動
    （次數算到保存那一刻；另記算到這次驗證為止的次數）、試過幾組設定、驗證過幾次，以及覆蓋、正常批被標出、G1（未校準）、人工排除、
    框選結尾之後沒用的例行化驗、交錯切對照、指標算不出的批。

    Raises:
        ValueError: history["current"] 是 None（呼叫端翻成 VAL_LOG_STALE_TEXT）。
    """
    cur = history.get("current")
    if cur is None:
        raise ValueError("伺服器上找不到這次驗證的紀錄。")
    return {"fingerprint": res["fingerprint"], "parts": res["fingerprint_parts"],
            "log": {"key": list(res["log_key"]), "entry_id": cur["id"]}, "first_seen": history["first_seen"],
            "current": cur, "changes_after_validation": list(history["changes"]), "n_changes": history["n_changes"],
            "n_changes_at_validation": history["n_changes_at_current"], "n_settings": history["n_settings"],
            "n_validations": history["n_validations"], "coverage": res["coverage"], "valid_flagged": res["valid_flagged"],
            "g1_flagged": {"n": res["g1"]["n_flagged"], "uncalibrated": True}, "manual_excluded": res["manual_excluded"],
            "unused_after_modeling": res["unused_after_modeling"], "interleaved": res["interleaved"],
            "skipped_nonfinite": list(res["skipped_nonfinite"])}


def verdict_title(seen: dict, *, floor: float | None = None) -> str:
    """結論的標題（VERDICT_TITLE）；skill／some_skill 而且有 R² 時接「（驗證 R² r，≥ min）」或「（驗證 R² r，< min）」：min＝
    seen["min_r2"]（不寫死 0.5；審查 A 建議 3），r＝_r2_shown（無條件捨去到小數 2 位，印出來的數不會跑到判斷值的另一側：0.4996 印
    「0.49，< 0.5」、0.5 印「0.50，≥ 0.5」；審查 B 建議）。第⑧關的結論、第⑨關卡 1、「第一次看到的結論」都用這個函式。
    F1（R-26）：F1 之前存的（沒有 r2_floor）照門檻換算（fs.current_status，只換算、不改 seen）；level_only 接「（驗證 R² r，≤ 門檻）」
    （R² 是 None 時接 LEVEL_ONLY_NO_R2）；換算過的另接「舊規則判「…」」，和 R² 那段用「；」接、一對括號。印的門檻：存的 r2_floor；
    沒有時用 floor（呼叫端傳「同一頁上決定收不收預測值的那一份結論」記的門檻），再沒有才用現在的——換算用的也是同一個。"""
    status = seen.get("status")
    model = seen.get("model") or {}
    now = fs.current_status(seen, model, config=DEFAULT, floor=floor)   # F1：F1 之前存的（沒有 r2_floor）照門檻換算；只換算，不改 seen
    fl = float(seen["r2_floor"] if "r2_floor" in seen else (DEFAULT.batch_skill_r2_floor if floor is None else floor))
    title = VERDICT_TITLE.get(str(now), str(now))
    r2 = model.get("r2")
    tail: list = []
    if now in ("skill", "some_skill") and r2 is not None:
        low = float(seen["min_r2"])
        tail.append(f"驗證 R² {_r2_shown(now, r2, fl)}，{'≥' if float(r2) >= low else '<'} {low:g}")
    elif now == "level_only":
        tail.append(LEVEL_ONLY_NO_R2 if r2 is None else f"驗證 R² {_r2_shown(now, r2, fl)}，≤ {fl:g}")
    if now != status:
        tail.append(OLD_RULE_TAG.format(old=VERDICT_TITLE.get(str(status), str(status))))
    return title + (f"（{'；'.join(tail)}）" if tail else "")


def _invalid_line(check: str, vf: dict, *, reduced: bool = False, need: int | None = None) -> str:
    """無效的檢查那一句（工程細節）：原因照實寫（P2-B1，施工圖 §3.7 第 7 點；審查 B 建議修 9）。SPE 照 vf 的 spe_reason：too_few＝批數
    不夠、no_residual＝完全重複、full＝主成分全保留（CHECK_WHY_SPE_FULL；修正回合 1 D：新模型的界限是 inf，不寫「控制限是 0」）；
    沒有這個鍵（AF6 存的舊結果）而模型是降維的（reduced）→ CHECK_WHY_SPE_REDUCED_OLD，沒降維 → CHECK_WHY["spe"] 原句。leverage 照
    lev_space：none＝批數不足以判斷、pls_scores＝成分數的界限大於 1、其他照舊。need＝建模批數的下限（模型自己記的設定；沒給就讀
    DEFAULT；實作者擇定加這個參數）。"""
    if check == "leverage":
        space, lim = vf.get("lev_space"), vf.get("lev_limit")
        if space == "none":
            why = CHECK_WHY_LEV_NONE
        elif space == "pls_scores" and lim is not None:
            why = CHECK_WHY_LEV_PLS.format(lim=float(lim))
        else:
            why = CHECK_WHY["leverage"].format(lim=float(lim)) if lim is not None else CHECK_WHY_NO_AD
    elif check == "spe":
        reason = vf.get("spe_reason")
        if reason == "too_few":
            why = CHECK_WHY_SPE_TOO_FEW.format(need=int(need if need is not None else DEFAULT.batch_heldout_min_golden))
        elif reason == "no_residual":
            why = CHECK_WHY_SPE_NO_RESIDUAL
        elif reason == "full":
            why = CHECK_WHY_SPE_FULL
        elif "spe_reason" not in vf and reduced:
            why = CHECK_WHY_SPE_REDUCED_OLD
        else:
            why = CHECK_WHY["spe"]
    else:
        why = CHECK_WHY[check]
    return CHECK_INVALID.format(name=CHECK_NAMES[check], why=why)


def _numbers_table(res: dict) -> html.Table:
    hold = res["holdout"]
    unit = f"（{res['unit']}）" if res.get("unit") else ""
    style = {"border": "1px solid #cbd5e1", "padding": "4px 6px", "fontSize": "12px"}
    head = [h.format(unit=unit) for h in NUMBERS_HEAD]
    body = [html.Tr([html.Td(v, style=style) for v in (name, _cell(hold[key]["rmse"], ".4g"), _cell(hold[key]["r2"], ".2f"),
                                                          str(hold[key]["n"]))]) for key, name in NUMBER_ROWS]
    return html.Table([html.Thead(html.Tr([html.Th(h, style=style) for h in head])), html.Tbody(body)],
                      style={"borderCollapse": "collapse", "margin": "6px 0"})


def _changes_text(record: dict) -> str:
    k = int(record["n_changes"])
    if k == 0:
        text = CHANGES_ZERO.format(v=record["n_validations"])
    else:
        seen = {w for ch in record["changes_after_validation"] for w in ch.get("what") or []}
        first = record["first_seen"]
        text = CHANGES_TEXT.format(k=k, d=record["n_settings"], v=record["n_validations"],
                                   what="、".join(PART_ZH[w] for w in PART_ZH if w in seen),
                                   first=verdict_title(first), first_at=wb.shown_time(first.get("at")) or "—",
                                   first_by=first.get("by") or NO_USER)
    if record["n_changes_at_validation"] != k:
        text += CHANGES_AT_VALIDATION.format(k0=record["n_changes_at_validation"], k=k)
    return text


def validation_view(res: dict, record: dict, *, saved: bool = False, recipe: dict | None = None) -> html.Div:
    """第⑧關的結果（record＝validation_record 的輸出；歷史分析看 v2 報告也用這個，只讀 JSON 安全的鍵）。由上而下：結論、預測值要不要
    顯示、製程與品質的關係、三列數字表與 R² 的說明、第⑦關的依時間／交錯切對照、可信範圍實際蓋住幾成、正常的驗證批被標出幾批、驗證期
    人工排除與框選結尾之後沒用的例行化驗、看過驗證成績後改設定幾次、提醒、下一步；技術細節收進「工程細節」（W3b §3.6）。
    ``saved``＝歷史分析打開存好的模型（修正回合 F3，V2 必修 2）：那一頁沒有「下一步」也沒有第⑨關，不印 NEXT_TEXT，「先看是哪幾批」
    也不指第⑨關。``recipe``＝存檔的配方（歷史分析傳；修正回合 1 R4：工程細節的批名用它的 split.train_ids 對回取樣時間）。"""
    hold = res["holdout"]
    verdict = current_verdict(hold)   # F1：存檔裡舊規則判的照現在的規則讀（存檔不改）
    margin = _pct(verdict["margin"])
    out: list = [html.P(html.Strong(f"結論：{verdict_title(record['current'], floor=verdict['r2_floor'])}"),
                        style={"margin": "4px 0"})]
    if verdict["rule_changed"]:   # 剛驗證完的不會有；歷史分析打開 F1 之前存的模型才會
        out.append(wb.notice(OLD_RULE_TITLE, OLD_RULE_SAVED_STATUS.format(
            old=VERDICT_TITLE.get(str(verdict.get("old_status")), ""), floor=verdict["r2_floor"]), "warning"))
    if verdict.get("few"):
        out.append(wb.notice("請留意", FEW_VALID_TEXT.format(n=verdict["n_valid"], few=verdict["valid_few"]), "warning"))
    out.append(html.P(_pred_text(verdict)))
    out.append(html.P(g2_status(res)["text"]))
    out.append(html.Div(_numbers_table(res), style={"overflowX": "auto"}))
    out.append(html.P(COMPARE_TEXT.format(a=_vs(hold["model"]["rmse"], hold["last_value"]["rmse"]),
                                          b=_vs(hold["model"]["rmse"], hold["mean"]["rmse"]))))
    out.extend(pred_spread_lines(hold))   # F1（R-30 第 2 點、R-26 第 2 點）
    out.append(html.P(R2_HELP.format(margin=margin, r2=verdict["min_r2"], floor=verdict["r2_floor"]), className="pg-help"))
    inter = res["interleaved"]
    if inter.get("available"):
        out.append(html.P(INTERLEAVE_TEXT.format(k=inter["folds"], t=_cell(inter["time_r2"], ".2f"),
                                                 i=_cell(inter["interleaved_r2"], ".2f"))))
        if inter.get("gap_warn"):  # AF5b 把第⑦關的「差很多」改成一句列各組（GAP_GROUPS_TEXT）：這裡只有採用的那一組
            gap = float(inter["interleaved_r2"]) - float(inter["time_r2"])
            pairs = (f"第⑦關採用的那一組：交錯切 {_cell(inter['interleaved_r2'], '.2f')}、依時間 "
                     f"{_cell(inter['time_r2'], '.2f')}（高 {gap:.2f}）")
            out.append(wb.notice("請留意", GAP_GROUPS_TEXT.format(pairs=pairs, warn=DEFAULT.batch_interleave_gap_warn),
                                 "warning"))
    else:
        out.append(html.P(INTERLEAVE_NONE, className="pg-help"))
    cov, mi = res["coverage"], res["model_info"]
    if cov.get("available"):
        n = int(cov["n"])
        text = COVER_TEXT.format(n=n, k=cov["k"], pct=_pct_fine(cov["frac"]), pp=_pp_fine(100 / n) if n else "0",
                                 target=_pct(1 - float(mi["alpha"])))   # 修正回合 1 R1b：批數的比例與百分點用 *_fine
        if cov.get("width_over_sd") is not None:
            text += COVER_WIDTH.format(w=float(cov["width_over_sd"]))
        if not verdict["show_prediction"]:
            text += COVER_HIDDEN
        out.append(html.P(text))
    else:
        out.append(html.P(COVER_FEW.format(need=DEFAULT.cv_plus_min_obs) if cov.get("reason") == "few" else COVER_FOLDS))
    vf = res["valid_flagged"]
    summary = res.get("summary") or {}
    algorithm = mi.get("algorithm", "batch-avm-v1")
    out.append(html.P(FLAG_TEXT.format(m=vf["n"], pct=_pct_fine(vf["frac"]))))   # 修正回合 1 R1b
    main_key: str | None = None
    if vf.get("warn"):
        where, times = "" if saved else FLAG_WARN_WHERE, _times(list(vf["local"]), {})
        if algorithm == "batch-avm-v1":
            warn_text = FLAG_WARN.format(where=where, times=times)
        else:  # P2-B1：說出被標出的批大多來自哪一項（只算有效的檢查裡批數最多的；同數照 T²、SPE、leverage 的順序）
            raw = vf.get("raw") or {}
            main_key = max([c for c in ("t2", "spe", "leverage") if c in (vf.get("counted") or ["t2"])],
                           key=lambda c: int(raw.get(c) or 0))
            main = CHECK_PLAIN[main_key]
            reason = summary.get("t2_reason")
            if main_key == "leverage":   # 修正回合 1 R2：界限是固定的經驗規則，不說「輪流留出」
                warn_text = FLAG_WARN_V2_LEV.format(where=where, times=times)
            elif main_key == "t2" and reason in T2SELF_WHY:   # 修正回合 1：自考自那一句只說 T²，主因是它時才用
                warn_text = FLAG_WARN_V2_T2SELF.format(main=main, where=where, times=times,
                                                       why=T2SELF_WHY[reason].format(need=_settings(summary)["min_golden"]))
            else:
                warn_text = FLAG_WARN_V2.format(main=main, where=where, times=times)
        out.append(wb.notice("請留意", warn_text, "warning"))
    me = res["manual_excluded"]
    text = MANUAL_EXCLUDED_TEXT.format(n=me["n"], a=len(me["box"]), b=len(me["gold"]))
    if me.get("side"):
        text += MANUAL_SHARE_TEXT.format(d=me["side"], pct=_pct_fine(me["frac"]))   # 修正回合 1 R1b
    if me["n"]:
        text += "：驗證期排除越多，驗證越不公正"
    out.append(html.P(text + "。"))
    alts = alt_lines(res)   # F1（R-27 第 1 點）：放回來一起算、不算明顯離群的批（只供對照）
    out.extend(alts)
    unused = res["unused_after_modeling"]
    if unused.get("m"):
        out.append(html.P(UNUSED_AFTER_TEXT.format(end=unused["end_local"], m=unused["m"])))
    out.append(html.P(_changes_text(record)))
    if res.get("valid_only_all"):
        out.append(wb.notice("請留意", VALID_ONLY_TEXT, "warning"))
    if res.get("skipped_nonfinite"):
        out.append(html.P(SKIPPED_TEXT.format(n=len(res["skipped_nonfinite"]), times=_times(list(res["skipped_local"]), {}))))
    if not saved:
        out.append(html.P(NEXT_TEXT, className="pg-help"))
    g1 = res["g1"]
    tech: list = [html.Summary("工程細節"),
                  html.P(G1_TECH.format(g=g1["n_flagged"]) if g1.get("n_flagged") is not None
                         else G1_TECH_NA.format(reason=str(g1.get("unavailable") or "").rstrip("。"))),
                  html.P(MODEL_TECH.format(kind=model_kind_tech(mi["mapping_kind"], mi.get("tuned")),   # F2：舊結果沒有 tuned
                                           k=f"{mi['cv_folds']} 塊" if mi.get("cv_folds") else "算不出可信範圍")),
                  html.P(ALGORITHM_LINE.format(text=algorithm_text(algorithm))),
                  *([html.P(ALT_TECH)] if alts else []),   # F1：兩組對照怎麼算
                  html.P(FLAG_TECH.format(checks="、".join(CHECK_NAMES[c] for c in vf["counted"]),
                                          times=_times(list(vf["local"]), {}) or "沒有"))]
    reduced = bool(summary.get("reduced"))
    need = _settings(summary)["min_golden"]
    tech += [html.P(_invalid_line(c, vf, reduced=reduced, need=need)) for c in vf["invalid"]]
    raw = vf["raw"]
    tech.append(html.P(f"原始旗標（含無效的檢查）：T² {raw['t2']} 批、SPE {raw['spe']} 批、leverage {raw['leverage']} 批"))
    if algorithm == "batch-avm-v1":
        if mi.get("reduced"):
            tech.append(html.P(REDUCED_SPE_TECH))
    else:  # P2-B1：兩項距離檢查的白話（模型自己的 spe_note、t2_note）與留出測試的值最大的那一批（存檔後倍數是 null 也畫得出來）
        tech.extend(_check_tech_lines(summary.get("spe_note"), summary.get("t2_note"),
                                      _hint_tech(summary.get("golden_hint"), _view_labels(res, recipe))))
        if main_key == "leverage":   # 修正回合 1 R2：主因是「離建模資料太遠」時，界限的式子寫在這裡（主畫面的警語不寫公式）
            ad = summary.get("applicability") or {}
            space = vf.get("lev_space") or ad.get("leverage_space") or "features"
            tech.append(html.P(LEV_RULE_TECH.get(space, LEV_RULE_TECH["features"]).format(
                lim=_num3(vf.get("lev_limit")), lim_full=_num3(vf.get("lev_limit_full")))))
    tech.append(html.P(LOG_SCOPE_TECH + ("" if wsd.is_own(res["log_key"][0]) else LOG_SCOPE_DEMO)))
    out.append(html.Details(tech, className="pg-optional-tools pg-help"))
    return html.Div(out)


def flag_summary(flags: list, batches: list, summary: dict, ids: list, local: list) -> dict:
    """「正常的批被標出」那一段（第⑧關 validate_lab_model 與審查頁 run_audit 共用；AF7 施工圖 W3c §3.3 第 3 點：原樣從
    validate_lab_model 搬出，輸出逐位相同）。flags＝每批的 process_flags；ids、local＝同順序的批號與當地時間。只算有效的檢查
    （process_flags 的 any）；P2-B1（施工圖 §3.6 第 1、4 點）：raw.leverage 數每批的 leverage_over（PLS 是兩個 leverage 的聯集；
    不看這項有不有效，照「原始」的意思）；另記兩項距離檢查與 leverage 用的空間、不檢查的原因（審查頁要讀，P2-B1 §4.5）。"""
    x_out = [bool(f["any"]) for f in flags]
    ad = summary.get("applicability") or {}
    spe_valid, lev_valid = not limit_is_zero(summary.get("spe_lim")), bool(ad.get("leverage_informative"))
    counted = ["t2"] + (["spe"] if spe_valid else []) + (["leverage"] if lev_valid else [])
    lev_lim = ad.get("lev_limit")
    n_flag, n_eval = int(sum(x_out)), len(x_out)
    return {"n": n_flag, "n_valid": n_eval, "frac": n_flag / n_eval,
            "ids": [s for s, f in zip(ids, x_out) if f], "local": [t for t, f in zip(local, x_out) if f],
            "warn": n_flag / n_eval > DEFAULT.batch_valid_flag_frac, "warn_frac": DEFAULT.batch_valid_flag_frac,
            "counted": counted, "invalid": [k for k in ("t2", "spe", "leverage") if k not in counted],
            "raw": {"t2": int(sum(bool(b["t2_over"]) for b in batches)),
                    "spe": int(sum(bool(b["spe_over"]) for b in batches)),
                    "leverage": int(sum(lev_over(b, ad) for b in batches))},
            "leverage_informative": ad.get("leverage_informative"), "lev_limit": lev_lim,
            "spe_space": summary.get("spe_space"), "spe_reason": summary.get("spe_reason"),
            "t2_space": summary.get("t2_space"), "lev_space": ad.get("leverage_space"),
            "lev_limit_full": ad.get("lev_limit_full")}


def validate_lab_model(model_tok, cut_tok, job_tok, gold, *, by: str = "", log_dir=None) -> tuple[int, dict]:
    """第⑧關（設計 §2.7；W3b §3.6）：用第⑥關分割點以後的驗證用的批，考一次第⑦關建的模型；不重切、不重建模型。先記進伺服器上的
    驗證紀錄（W3b §4.6），記成功才放進 _SCORES；回 (token, res)——呼叫端直接用 res，不再從 _SCORES 拿（_SCORES 只有 4 格，中間可能被
    擠掉；審查 A 建議 10）。log_dir 是 None 時用模組變數 VAL_LOG_DIR（呼叫當下才讀）。F1——兩組對照的成績（放回來一起算、不算明顯
    離群的批；valid_excluded_back、valid_outliers_kept，只列出，正式結論照確認的合格基準）。

    Raises:
        ValueError、CacheMiss：白話（FIT_FIRST_TEXT、MODEL_MISSING、LAB_ONLY_MODEL_TEXT、VAL_LOG_UNSET_TEXT、照 _done_job／
        _lab_cut／_gold_training_rows、MODEL_STALE_TEXT、NO_VALID_TEXT、NO_FINITE_VALID_TEXT、VAL_LOG_FAIL_TEXT、紀錄檔壞了時
        store 的那句）。
    """
    if model_tok is None:
        raise ValueError(FIT_FIRST_TEXT)
    m, cols, gx, gy = _MODELS[model_tok]
    meta = _MODEL_META[model_tok]
    if not is_lab_transform(meta["transform"]):
        raise ValueError(LAB_ONLY_MODEL_TEXT)
    log_dir = log_dir or VAL_LOG_DIR
    if log_dir is None:
        raise ValueError(VAL_LOG_UNSET_TEXT)
    j = _done_job(job_tok, cut_tok)
    c = _lab_cut(cut_tok)
    rows, split = _gold_training_rows(c, cut_tok, gold)  # 伺服器從 gold["gold"] 重算、指紋要相同
    g = meta.get("gold") or {}
    if (meta.get("cut_tok") != cut_tok or meta["transform"] != j["transform"]
            or g.get("fingerprint") != split["fingerprint"] or list(g.get("gold") or []) != list(gold["gold"])
            or list(g.get("train_rows") or []) != list(rows)
            or sorted((meta.get("feature_select") or {}).get("selected") or []) != sorted(cols)):
        raise ValueError(MODEL_STALE_TEXT)
    valid = [str(s) for s in split["valid_ids"]]  # 伺服器重算的；瀏覽器送回的 gold["split"] 一律不讀
    if not valid:
        raise ValueError(NO_VALID_TEXT)
    where = {str(s): i for i, s in enumerate(c["batch_ids"])}
    pos = [where[s] for s in valid]
    X_all = j["xs"][cols].to_numpy(dtype=float)[pos]
    y_all = np.asarray(c["y"], dtype=float)[pos]
    finite = np.isfinite(X_all).all(axis=1)
    if not finite.any():
        raise ValueError(NO_FINITE_VALID_TEXT)
    evaluated = [s for s, ok in zip(valid, finite) if ok]
    skipped = [s for s, ok in zip(valid, finite) if not ok]
    Xv, yv = X_all[finite], y_all[finite]
    res = score_batches(m, Xv)
    batches = res["batches"]
    yhat = [float(b["yhat"]) for b in batches]
    seq = fs.holdout_sequence(c["batch_ids"], train_ids=split["train_ids"], dropped_ids=split["train_dropped_shared_ids"],
                              valid_ids=valid, evaluated_ids=evaluated)
    y_seq = np.asarray(c["y"], dtype=float)[[where[s] for s in seq["ids"]]]
    hold = fs.holdout_skill(y_seq, seq["eval_idx"], seq["mean_idx"], yhat)
    verdict = hold["verdict"]
    summary = res["summary"]
    flags = [process_flags(b, summary) for b in batches]  # 只算有效的檢查；G1 與「預測值超出範圍」不算（W3b §1.3 第 12 點）
    x_out = [bool(f["any"]) for f in flags]
    y_out = [b.get("yhat_in_range") is False for b in batches]
    coverage = fs.band_coverage(yv, [b["band_lo"] for b in batches], [b["band_hi"] for b in batches], y_ref=gy)
    coverage["reason"] = None if m.cv_.available else ("few" if m.n_golden_ < DEFAULT.cv_plus_min_obs else "folds")
    gy_f = np.asarray(gy, dtype=float)
    gy_f = gy_f[np.isfinite(gy_f)]
    if gy_f.size >= DEFAULT.g1_min_golden:  # G1 照算、只放工程細節（未校準）
        pts = YHistoryMonitor().fit(gy_f).score(yv)
        g1 = {**pts["summary"], "n_flagged": int(sum(bool(p["g1_alarm"]) for p in pts["points"]))}
    else:
        g1 = {"unavailable": f"建模用的化驗值只有 {gy_f.size} 筆（少於 {DEFAULT.g1_min_golden} 筆）", "n_flagged": None}
    if verdict["do_g2"]:  # 贏全期平均才做（W3b §1.3 第 15 點）
        try:
            rm = fit_residual_monitor(m, gx, gy)
            rr = score_residuals(rm, m, Xv, yv)
            residual: dict = {**rr["summary"], "null_kind": rr["null_kind"]}
        except ValueError as e:
            residual = {"unavailable": str(e)}
    else:
        residual = {"skipped": "too_few" if verdict["status"] == "too_few" else "not_mean"}
    parts = {"split": split["fingerprint"], "gold": list(g["gold"]), "stats": sorted(meta["transform"]["stats"]),
             "features": sorted(cols)}
    tuned = (meta.get("feature_select") or {}).get("model")
    if tuned is not None:   # F2 驗證者 2 必修 1：成分迴歸、係數縮小和「全部」指標相同、模型不同；只在有這個值時加（其他組與舊紀錄的指紋不變）
        parts["model"] = {"kind": tuned["kind"], "value": tuned["value"]}
    fingerprint = hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True,
                                            separators=(",", ":")).encode("utf-8")).hexdigest()
    br = c["batch_rows"]
    local_of = {str(s): str(t) for s, t in zip(br["sample_id"], br["local_time"])}
    # F1（R-27 第 1 點）：兩組對照的成績——放回第⑥關排除的驗證批、不算明顯離群而沒排除的驗證批（只列出，正式結論照確認的合格基準）
    back = excluded_back(c, j["xs"], split, cols, m, dict(g.get("excluded") or {}))
    kept_out = outliers_kept_out(c, j["xs"], split, cols, m, valid_outliers(cut_tok), local_of)
    if (c.get("intervals") or {}).get("modeling"):
        seg = {str(s): (None if pd.isna(k) else int(k)) for s, k in zip(br["sample_id"], br["interval"])}
        used = {seg.get(s) for s in valid} - {None}
        valid_only_all = bool(used) and used <= set(split["valid_only_intervals"])
    else:
        valid_only_all = False
    valid_flagged = flag_summary(flags, batches, summary, evaluated, [local_of[s] for s in evaluated])
    box, gex = list(split["valid_side_box_excluded_ids"]), list(split["valid_side_excluded_ids"])
    side = int(split["n_valid_side"]) + len(box)
    scores = (meta.get("feature_select") or {}).get("scores")
    if not scores or scores.get("available") is not True:  # fit_from_job 直接建的模型 scores 是 None（審查 A 必修 5）
        interleaved = {"available": False, "folds": None, "time_r2": None, "interleaved_r2": None, "gap_warn": False}
    else:
        interleaved = {"available": True, "folds": scores["folds"], "time_r2": scores["time"]["model"]["r2"],
                       "interleaved_r2": scores["interleaved"]["model"]["r2"], "gap_warn": bool(scores["gap_warn"])}
    train = list(split["train_ids"])
    res.update(kind="lab_validation", sample_ids=evaluated, sample_local=[local_of[s] for s in evaluated],
               y=[float(v) for v in yv], x_out=x_out, y_out=y_out, flags=flags, holdout=hold, coverage=coverage, g1=g1,
               y_monitor={"residual": residual, "g1": g1}, holdout_ids=list(seq["ids"]), valid_flagged=valid_flagged,
               manual_excluded={"box": box, "gold": gex, "n": len(box) + len(gex), "side": side,
                                "frac": (len(box) + len(gex)) / side if side else None},
               unused_after_modeling=unused_after_modeling(c), interleaved=interleaved, skipped_nonfinite=skipped,
               valid_excluded_back=back, valid_outliers_kept=kept_out,   # F1（R-27 第 1 點）
               rbc_clear=rbc_clear(m, Xv),  # 修正回合 F2：每一批 SPE 重建貢獻的第一名明不明確（push_param 用；會存進 results）
               skipped_local=[local_of[s] for s in skipped], valid_only_all=valid_only_all, fingerprint=fingerprint,
               fingerprint_parts=parts, log_key=store.log_key(c["dataset"], c["machine"], c["item"]),
               validated_at=datetime.now(timezone.utc).isoformat(), unit=(c.get("source") or {}).get("unit"),
               clock=_clock(c), tz=c["rule"]["timezone"], item=c["item"], machine=c["machine"],
               title=(c.get("source") or {}).get("title"), train_span_local=[local_of[train[0]][:10], local_of[train[-1]][:10]],
               n_train=len(train),
               model_info={"mapping_kind": m.mapping_kind, "cv_fold_mode": m.cv_fold_mode_,
                           "cv_folds": m.cv_.n_folds_effective_ if m.cv_.available else None, "reduced": bool(m.reduced_),
                           "n_features": len(cols), "alpha": float(m.config.cp_alpha),
                           "algorithm": getattr(m, "algorithm_", "batch-avm-v1"),   # P2-B1：這個模型自己的算法
                           "tuned": (meta.get("feature_select") or {}).get("model")})   # F2：None 或第⑦關挑到的值
    res.update(_model_tok=model_tok, _cut_tok=cut_tok, _job_tok=job_tok, _xstar=Xv,
               _recipe=cut_recipe_for_model(c, meta, cols, split))
    entry = seen_of(res, entry_id=uuid4().hex, by=(by or "").strip()[:LABEL_MAX])
    try:  # 記進伺服器上的驗證紀錄；記不到就不給看成績（W3b §4.6）。LockBusy 是 ValueError 的子類，要先接
        entries = store.append_validation(log_dir, res["log_key"], entry)
    except LockBusy:
        raise ValueError(VAL_LOG_FAIL_TEXT.format(e="另一個人正在保存或驗證")) from None
    except OSError as e:
        name = Path(str(e.filename)).name if getattr(e, "filename", None) else type(e).__name__
        raise ValueError(VAL_LOG_FAIL_TEXT.format(e=name)) from None
    # 紀錄檔壞了（store 的 ValueError）照原樣往上拋：檔案壞了，再按一次沒用，不接「請再按一次」
    res["_val_entry_id"] = entry["id"]
    res["_history"] = validation_history(entries, entry["id"])
    tok = next(_token)
    _SCORES[tok] = res
    return tok, res


def lab_result_cards(res: dict, record: dict, *, audit: bool = False) -> html.Div:
    """第⑨關的三張卡（pg-channel-grid；W3b §3.7）：卡 1 能不能預測化驗值；卡 2 製程與品質的關係有沒有變（一律含「可判斷 a／n 批」，
    a＝0 或少於 5 批時一定不是綠燈）；卡 3 預測能不能信（0 批被標出而且 leverage 檢查有效＝綠、leverage 無效＝灰並寫無效、比例
    ≤ 2 成＝橘、超過＝紅；SPE 控制限是 0 時卡上不寫，W3b §1.3 第 12、23 點）。卡片下方「工程細節」：G1（未校準）與無效的檢查。
    ``audit``（AF7 審查頁，W3c §3.3 第 4 點；B 必修 2、5）：卡 1 的結論是建模時的（大字前加「建模時：」；小字：建模時顯示預測值 →
    CARD1_AUDIT_SHOW、建模時驗證批太少 → CARD1_AUDIT_TOO_FEW、其他照 _pred_text 去掉「預測值：」）；卡 2 用 g2_status(audit=True)；
    卡 3 的警語不指第⑧關；工程細節的 G1 寫「這段資料的批」。精靈不傳 audit 時逐字不變。"""
    verdict = current_verdict(res["holdout"])   # F1：存檔裡舊規則判的照現在的規則讀
    show = verdict["show_prediction"]
    pred = _pred_text(verdict)
    # F1：標題讀的驗證紀錄（record["current"]）和決定收不收預測值的這一份結論用同一個門檻（驗證頁兩者是不同的存檔）
    title = verdict_title(record["current"], floor=verdict["r2_floor"])
    if not audit:
        small = pred.replace("預測值：", "", 1)
    else:
        title = CARD1_AUDIT_PREFIX + title
        if show:
            small = CARD1_AUDIT_SHOW.format(margin=_pct(verdict["margin"]), floor=verdict["r2_floor"])
        elif verdict["status"] == "too_few":
            small = CARD1_AUDIT_TOO_FEW.format(n=res["holdout"]["n_valid"])
        else:
            small = pred.replace("預測值：", "", 1)
    cards = [html.Div([html.H4(CARD_TITLES[0]), html.Strong(title), html.Small(small)],
                      className="pg-channel " + ("healthy" if show else "unknown"))]
    s = g2_status(res, audit=audit)
    cards.append(html.Div([html.H4(CARD_TITLES[1]), html.Strong(s["label"]), html.Small(s["body"])],  # 修正回合 F14：小字不重寫狀態
                          className=f"pg-channel {s['tone']}"))
    vf = res["valid_flagged"]
    m, frac = int(vf["n"]), float(vf["frac"])
    lev_bad = "leverage" in (vf.get("invalid") or [])
    spe_reason = vf.get("spe_reason")
    spe_bad = spe_reason in ("too_few", "no_residual")   # P2-B1：照 leverage 無效的規則變灰、寫原因；full 照 W3b 不寫、不變灰
    strong = CARD_G3_X.format(m=m) if m > 0 else CARD_G3_X_PARTIAL if (lev_bad or spe_bad) else CARD_G3_X_NONE
    if m == 0:
        tone = "unknown" if (lev_bad or spe_bad) else "healthy"
    else:
        tone = "warning" if frac <= float(vf["warn_frac"]) else "alarm"
    if show:
        small = CARD_G3_Y_ON.format(k=int(sum(res["y_out"])))
        n_train = res.get("n_train")
        if n_train:   # P2 設計 §6.3 第 7 點：預測值範圍規則的結構性誤標約 2/(n+1)
            small += CARD_G3_Y_BASE.format(n=int(n_train), pct=_pct_fine(2.0 / (int(n_train) + 1)))
    else:
        small = CARD_G3_Y_OFF
    if lev_bad:
        small += CARD_G3_LEV_INVALID
    if spe_bad:
        small += CARD_G3_SPE_INVALID[spe_reason]
    if tone == "alarm":
        small += (CARD_G3_WARN_AUDIT if audit else CARD_G3_WARN).format(frac=float(vf["warn_frac"]))
    cards.append(html.Div([html.H4(CARD_TITLES[2]), html.Strong(strong), html.Small(small)], className=f"pg-channel {tone}"))
    g1 = res["g1"]
    tech = [html.Summary("工程細節"),
            html.P((G1_TECH_AUDIT if audit else G1_TECH).format(g=g1["n_flagged"]) if g1.get("n_flagged") is not None
                   else G1_TECH_NA.format(reason=str(g1.get("unavailable") or "").rstrip("。")))]
    summary = res.get("summary") or {}
    tech += [html.P(_invalid_line(c, vf, reduced=bool(summary.get("reduced")), need=_settings(summary)["min_golden"]))
             for c in vf.get("invalid") or []]
    return html.Div([html.Div(cards, className="pg-channel-grid"), html.Details(tech, className="pg-optional-tools pg-help")])


def lab_validation_figure(res: dict, *, audit: bool = False) -> go.Figure:
    """驗證用的批的化驗值走勢（x＝當地取樣時間、y＝化驗值；每點 customdata＝[i]；製程指標超出建模範圍〔x_out〕的點紅色、其餘綠色）。
    預測值顯示時加「預測值」線與「可信範圍」帶（有可信範圍時）；否則只有化驗值。``audit``（AF7 審查頁，W3c §3.3 第 6 點）：標題寫
    「這段資料的 n 批」（審查頁收不收預測值照 res["holdout"]，也就是模型保存時的結論）。"""
    n = len(res["sample_ids"])
    x = list(res["sample_local"])
    show = current_verdict(res["holdout"])["show_prediction"]   # F1：舊規則存的照現在的規則
    fig = go.Figure()
    if show:
        batches = res["batches"]
        if res["coverage"].get("available"):
            fig.add_scatter(x=x, y=[b["band_hi"] for b in batches], mode="lines", line={"width": 0}, name="可信範圍",
                            legendgroup="band", showlegend=False, hoverinfo="skip")
            fig.add_scatter(x=x, y=[b["band_lo"] for b in batches], mode="lines", line={"width": 0}, fill="tonexty",
                            fillcolor="rgba(67,56,202,0.12)", name="可信範圍", legendgroup="band", hoverinfo="skip")
        fig.add_scatter(x=x, y=[b["yhat"] for b in batches], mode="lines", name="預測值",
                        line={"color": _ACCENT, "dash": "dash", "width": 1.5})
    fig.add_scatter(x=x, y=list(res["y"]), mode="lines+markers", name="化驗值", customdata=[[i] for i in range(n)],
                    marker={"color": [_BAD if f else _OK for f in res["x_out"]], "size": 9},
                    line={"color": "#94a3b8", "width": 1})
    which = f"這段資料的 {n} 批" if audit else f"驗證用的 {n} 批"
    title = f"{which}：化驗值與預測值" if show else f"{which}：化驗值（預測值收起）"
    fig.update_layout(title={"text": f"{title}<br><sup>紅點＝製程指標超出建模範圍</sup>"}, height=360,
                      margin={"l": 50, "r": 10, "t": 60, "b": 40}, xaxis={"title": f"取樣時間{res.get('clock') or ''}"},
                      yaxis={"title": "化驗值"}, legend={"orientation": "h"}, uirevision=f"val:{res.get('fingerprint')}")
    return fig


def push_param(res: dict, i: int) -> str:
    """「哪個參數把這一批推出建模範圍」（W3b §1.3 第 25 點；審查 B 必修 7）：只對到真正超限的那一項——leverage 那項有效而且超限 →
    g3_ad_top；否則 SPE 那項有效而且超限、模型沒降維 → rbc_top（SPE 的重建貢獻最大的指標）；其他（只有 T² 超限、降維後的 SPE、
    對不到參數）→ PUSH_MULTI；沒被標出 → 「—」。g3_ad_top 在預測值超出範圍時也有值、只有 T² 超限時沒降維也有 rbc_top，那都不是
    那一批被標出的原因（mapping.py「指錯參數比不指更糟」）。修正回合 F2（V2 必修 1）：rbc_top 只在第一名明確時才寫
    （res["rbc_clear"][i]，validate_lab_model 用 rbc_clear 算；沒有這個鍵的舊結果一律當不明確）。"""
    f, b = res["flags"][i], res["batches"][i]
    if not f["any"]:
        return "—"
    if f["leverage"] and b.get("g3_ad_top"):
        return str(b["g3_ad_top"])
    clear = list(res.get("rbc_clear") or [])
    if (f["spe"] and not (res.get("summary") or {}).get("reduced") and b.get("rbc_top")
            and i < len(clear) and clear[i] is True):
        descriptions = ((res.get("_recipe") or {}).get("features") or {}).get("descriptions") or {}
        return _indicator_name(str(b["rbc_top"]), descriptions)
    return PUSH_MULTI


def rbc_clear(m, Xv) -> list[bool]:
    """每一批的 SPE 重建貢獻（RBC）有沒有明確的第一名（修正回合 F2，V2 必修 1；主代理擇定，mapping.py 不改）。和 score_batches 的
    rbc_top 同一個算法（model.mspc_.rbc_spe，只在模型沒降維時有）。殘差空間的維度（保留的指標數 − 主成分數）≤ 1 時一律 False：
    1 維時 C̃＝uuᵀ，每個指標的 RBC 都等於 (uᵀx)²，數學上完全相等，誰排第一是浮點雜訊；載重幾乎是 0 的指標分母 C̃_jj 很小，
    相對差可以到 1e-8，所以不能只靠容許差擋。其他情況第一名與第二名的相對差 ≤ RBC_TIE_REL（或第一名是 0）→ False。"""
    n = len(Xv)
    if getattr(m, "reduce_V_", None) is not None:
        return [False] * n
    Xk = m._kept(Xv)
    if Xk.shape[1] - int(m.mspc_.k_) <= 1:
        return [False] * n
    out = []
    for row in np.asarray(m.mspc_.rbc_spe(Xk), dtype=float):
        top = np.sort(row)[::-1]
        out.append(bool(top[0] > 0 and (top[0] - top[1]) / top[0] > RBC_TIE_REL))
    return out


def _signed(v, fmt: str) -> str:
    return "—" if v is None else format(float(v), fmt)


def _num3(v) -> str:
    """工程細節的數：三位有效數字、保留尾端的 0（修正回合 1 D：界限 1.0045 原本印成「1」，像是剛好等於 1）；None 或不是有限值（例如
    存檔後的 null、inf 的界限）寫「—」，不印 nan／inf（P2-B1）。"""
    x = _finite_or_none(v)
    if x is None:
        return "—"
    s = f"{x:#.3g}"
    return s[:-1] if s.endswith(".") else s


def _above(v, lim) -> bool:
    x, y = _finite_or_none(v), _finite_or_none(lim)
    return x is not None and y is not None and x > y


def _lev_text(v) -> str:
    """固定時長那支（_bw_detail）的 leverage：None（這個模型不適用，P2-B1）寫「不適用」，不丟例外。"""
    return "不適用" if v is None else f"{float(v):.3f}"


def lab_batch_detail(res: dict, i: int, *, model=None, audit: bool = False) -> html.Div:
    """第 i 批的細節（W3b §3.7）：取樣時間、化驗值、預測值（預測值不顯示時寫原因）、製程指標在不在建模範圍內、推出範圍的參數；每個
    指標偏離建模資料多少的表（fs.deviation_rank，只用建模用的批）與「指標之間的關係變了」的說明；技術數字收進「工程細節」。
    AF7（W3c §3.3 第 6 點）：``model``＝(模型, 指標欄, 建模用的批的 X*, y)，不是 None 時偏離排行用它（審查頁的模型不在精靈的
    _MODELS 快取）；``audit``＝審查頁：預測值收起的原因是建模時的（建模時驗證批太少 → CARD1_AUDIT_TOO_FEW 那句、其他原因前加
    「建模時」；2.1 版 B 第 2 輪必修 2），工程細節的預測值標「建模時沒有證明能預測，只供驗證」（設計 6b 的字）。"""
    b, f = res["batches"][i], res["flags"][i]
    verdict = current_verdict(res["holdout"])   # F1：舊規則存的照現在的規則
    show = verdict["show_prediction"]
    unit = f" {res['unit']}" if res.get("unit") else ""
    if show:
        pred = (f"{b['yhat']:.4g}（可信範圍 {b['band_lo']:.4g}～{b['band_hi']:.4g}）" if b.get("band_lo") is not None
                else f"{b['yhat']:.4g}（沒有可信範圍）")
    elif audit and verdict["status"] == "too_few":
        pred = PRED_HIDDEN.format(reason=CARD1_AUDIT_TOO_FEW.format(n=verdict["n_valid"]).rstrip("。"))
    else:
        reason = _pred_text(verdict).replace("預測值：不顯示——", "", 1).rstrip("。")
        pred = PRED_HIDDEN.format(reason=("建模時" + reason) if audit else reason)
    rows = [(DETAIL_ROWS[0], str(res["sample_local"][i])), (DETAIL_ROWS[1], f"{float(res['y'][i]):.4g}{unit}"),
            (DETAIL_ROWS[2], pred), (DETAIL_ROWS[3], "超出建模範圍" if res["x_out"][i] else "在建模範圍內"),
            (DETAIL_ROWS[4], push_param(res, i))]
    cell = {"color": "#51607a", "padding": "2px 10px 2px 0"}
    table = html.Table([html.Tr([html.Td(k, style=cell), html.Td(v)]) for k, v in rows], style={"fontSize": "13px"})
    descriptions = ((res.get("_recipe") or {}).get("features") or {}).get("descriptions") or {}
    try:
        _m, cols, gx, _gy = _MODELS[res["_model_tok"]] if model is None else model
        ranks = fs.deviation_rank(res["_xstar"][i], gx, cols)
        style = {"border": "1px solid #cbd5e1", "padding": "3px 6px", "fontSize": "12px"}
        dev: Any = html.Table(
            [html.Thead(html.Tr([html.Th(h, style=style) for h in DEV_HEAD])),
             html.Tbody([html.Tr([html.Td(v, style=style) for v in (
                 _indicator_name(r["column"], descriptions), format(r["value"], ".4g"), format(r["mean"], ".4g"),
                 format(r["diff"], "+.4g"), _signed(r["sigma"], "+.2f"), _signed(r["rel"], "+.1%"))]) for r in ranks])],
            style={"borderCollapse": "collapse", "margin": "4px 0"})
    except (CacheMiss, KeyError):
        dev = html.P(MODEL_MISSING, className="pg-help")
    s = res.get("summary") or {}
    ad = s.get("applicability") or {}
    vf = res.get("valid_flagged") or {}
    v2 = s.get("algorithm", "batch-avm-v1") != "batch-avm-v1"
    reduced, need = bool(s.get("reduced")), _settings(s)["min_golden"]
    # P2-B1（施工圖 §3.7 第 9 點；審查 B 建議修 4、11）：T² 那行只有留出界限時寫「（留出界限）」、降維再寫保留的方向數；自己算的界限寫
    # 原因。SPE 不適用時只接一句原因（不印 nan、不括號套括號）。PLS 兩個 leverage 都算時印兩行，超限與否讀每批的 leverage_over。
    # 修正回合 1 D（V2「可以不修」第 4 條）：兩個括號相連改成一個括號、用頓號；SPE 不適用時那一行就是無效的那一句（原本「SPE —。SPE
    # （…）」寫兩次）；數字用 _num3（三位有效數字、保留尾端的 0）
    t2_tail = ""
    if s.get("t2_space") in ("pca_r", "mspc_heldout"):
        t2_tail = "（留出界限" + (f"、保留的全部 {int(s.get('r') or 0)} 個方向" if s.get("t2_space") == "pca_r" else "") + "）"
    elif s.get("t2_reason") == "too_few":
        t2_tail = f"（建模用的批少於 {need} 批，自己算的界限）"
    elif s.get("t2_reason") == "no_spread":
        t2_tail = "（建模用的批在這一項幾乎完全一樣，自己算的界限）"
    t2_line = f"T² {_num3(b['t2'])}／界限 {_num3(s.get('t2_lim'))}" + t2_tail + ("　超限" if f["t2"] else "")
    if b.get("spe_available") is False:
        spe_line = _invalid_line("spe", vf, reduced=reduced, need=need)
    else:
        spe_line = (f"SPE {_num3(b['spe'])}／界限 {_num3(s.get('spe_lim'))}"
                    + (("（留出界限" + ("、原特徵空間" if s.get("spe_space") == "xstar" else "") + "）") if v2 else "")
                    + ("　超限" if f["spe"] else ""))
        if not f["spe_valid"]:  # 修正回合 F14：接成另一句，不再用括號包住（原本三層括號）
            spe_line += "。" + _invalid_line("spe", vf, reduced=reduced, need=need)
    lev = b.get("leverage")
    lim = ad.get("lev_limit")
    if ad.get("leverage_space") == "both":
        over = bool(lev_over(b, ad))
        full, lim_full = b.get("leverage_full"), ad.get("lev_limit_full")
        lev_lines = [("leverage（模型用到的成分）" + _num3(lev) + "／界限 " + _num3(lim)
                      + ("　超限" if over and _above(lev, lim) else "")),
                     ("leverage（全部指標）" + _num3(full) + "／界限 " + _num3(lim_full)
                      + ("　超限" if over and _above(full, lim_full) else ""))]
    else:
        lev_lines = ["leverage " + _num3(lev) + "／界限 " + _num3(lim) + ("　超限" if f["leverage"] else "")]
    if not f["lev_valid"]:
        lev_lines[-1] += "。" + _invalid_line("leverage", vf, reduced=reduced, need=need)
    band = ("—" if b.get("band_lo") is None else f"{b['band_lo']:.4g}～{b['band_hi']:.4g}")
    tech = [html.Summary("工程細節"),
            html.P(t2_line),
            html.P(spe_line), html.P(f"GSI {b['gsi']:.3g}"), *[html.P(x) for x in lev_lines],
            html.P(f"預測值 Ŷ {b['yhat']:.4g}" + ("" if show else "（建模時沒有證明能預測，只供驗證）" if audit
                                                   else "（沒有證明能預測，只供核對）")),
            html.P(f"可信範圍（CP-band）{band}")]
    return html.Div([table, html.H5(DEV_TITLE, style={"marginTop": "10px"}), dev, html.P(DEV_NOTE, className="pg-help"),
                     html.Details(tech, className="pg-optional-tools pg-help")])


def default_model_name(line, product, part, item, span) -> str:
    """「{線別}／{產品別}／{料號別}／{化驗項目}／{first}～{last}」（span＝建模用的批第一批與最後一批取樣的當地日期；W3b §1.3 第 8
    點），超過 100 字截到 100 字。"""
    text = f"{str(line).strip()}／{str(product).strip()}／{str(part).strip()}／{item}／{span[0]}～{span[1]}"
    return text[:100]


def recipe_differences(recipe: dict, snap: dict) -> list[str]:
    """第⑨關保存前：畫面上目前的設定（snap＝batch_onboarding.advanced_snapshot）和這個模型的配方（res["_recipe"]）哪幾件不同，
    回白話清單（空的＝一致；W3b §3.7）。**不比第⑦關的勾選框**（審查 A 必修 4）：模型的指標在第⑧關已和 feature_select.selected
    核對過，AF5b 採用系統組時勾選框本來就不影響模型，改勾選時失效鏈會清掉模型。"""
    out: list[str] = []
    q1 = snap.get("q1") or None
    data = recipe.get("data") or {}
    if (not q1 or snap.get("dataset") != q1.get("source") or str(snap.get("machine")) != str(q1.get("machine"))
            or (q1.get("kind") != "demo" and snap.get("item") != q1.get("item"))
            or data.get("dataset") != q1.get("name") or str(data.get("machine")) != str(q1.get("machine"))
            or data.get("item") != q1.get("item")):
        out.append("第①關的資料來源、機台或化驗項目")
    try:
        rule = rule_from_settings(q1 or {}, {k: snap.get(k) for k in ("cadence", "extent", "window", "delay", "tol",
                                                                       "perparam")}).to_dict()
    except (ValueError, KeyError, TypeError):
        rule = None
    if rule != recipe.get("batch_rule"):
        out.append("第②關的切批設定")
    try:
        same = normalize_intervals(*_boxes(snap.get("intervals"))) == recipe.get("intervals")
    except (ValueError, TypeError):
        same = False
    if not same:
        out.append("第②關框選的建模區間或排除區間")
    features = recipe.get("features") or {}
    if set(snap.get("params") or []) != set(features.get("params") or []):
        out.append("第③關的參數")
    if set(snap.get("stats") or []) != set(features.get("stats") or []):
        out.append("第⑤關的統計量")
    return out


def _scored(score, model) -> bool:
    """第⑧關有這個模型的驗證（或簡易設定的評分）：守門與頁尾的「下一步」用。"""
    res = _SCORES.get(score) if score is not None else None
    return res is not None and res.get("_model_tok") == model


# ---------- 版面 ----------

def _card(children):
    return html.Div(children, className="pg-panel")


def _bbtn(label, bid, primary=False, **kw):
    return html.Button(label, id=bid, n_clicks=0, className="pg-button primary" if primary else "pg-button", **kw)


_STEP_TITLES = ("① 選資料與標籤", "② 整段資料總覽", "③ 選擇製程參數", "④ 切批結果", "⑤ 計算每批特徵",
                "⑥ 確認合格基準", "⑦ 挑特徵、建立模型", "⑧ 依時間驗證", "⑨ 查看結果並保存模型")

_STEP_HELP = ("選資料來源、機台與化驗項目，填線別、產品別、料號別，再按「載入這份資料」。",
              "看整段資料，框出要用的期間與要排除的例外；切批設定在圖的下面，一改就重算每段有幾批。",
              "選擇要分析的製程參數；之後的每批特徵、模型與品質檢查使用相同參數。",
              "按「切批」：每一筆例行化驗值配它之前一段製程資料當一批；每一筆化驗都列出用或不用、為什麼。",
              "將每批曲線整理成平均值、波動等特徵，讓模型可以學習。按「轉換計算」後等待完成。",
              "分割點已依時間定好；第④關的可用批先全部帶進來當合格基準。看化驗值走勢、檢查資料，排除不正常的批（建模用的批也可以"
              "排除不合格的；驗證用的批不依化驗值排除），再填確認依據與確認人並確認。",   # F1（R-27 第 1 點）
              "只用建模用的批：按「計算關係表與成績」，看每個參數和化驗值的關係表（在「一對一看」選一個指標，對著化驗值看圖與每一批"
              "的數字），與系統算的幾組、你調的那一組依時間的成績和推薦（也可以匯入現場給的候選清單，在清單裡再挑一次）；可以選一組帶入"
              "當起點再勾選、按「重新評分」；最後選一組建立模型。這裡的批次模型供分析測試，尚未發布到現場。",   # F2（§3.5 第 4 點）
              "按「驗證」：用第⑥關分割點以後的驗證用的批，考一次第⑦關建的模型，和兩個最簡單的猜法比；看完結論再到第⑨關保存。"
              "這份資料每一次驗證都記在伺服器上，看過成績再回頭改設定，次數會被記下來。",
              "看每一批的結果，確認模型名稱與保存人，按頁尾「保存模型」。")


def nine_step_overview() -> html.Details:
    """頁首「九關各做什麼」（九關更新 §3.4，檢視 F9）：9 列的表（關｜你做什麼｜對到資料分析師做法第幾步），預設收合；關名就是步驟列
    的 _STEP_TITLES。取代原本的「查看流程與使用時機（原九步訓練）」。"""
    cell = {"padding": "4px 8px", "verticalAlign": "top", "borderTop": "1px solid #e3e8ef"}
    head = html.Tr([html.Th(h, style={**cell, "textAlign": "left"}) for h in OVERVIEW_HEAD])
    body = [html.Tr([html.Td(title, style={**cell, "whiteSpace": "nowrap"}), html.Td(what, style=cell), html.Td(step, style=cell)])
            for title, (what, step) in zip(_STEP_TITLES, OVERVIEW_ROWS)]
    return html.Details([
        html.Summary(OVERVIEW_SUMMARY),
        html.P(OVERVIEW_TITLE, style={"fontWeight": 600, "margin": "6px 0"}),
        html.Table([html.Thead(head), html.Tbody(body)], style={"borderCollapse": "collapse", "fontSize": "13px"}),
        html.P("簡易批次訓練照舊用固定分鐘數切批，只有示範資料；兩者不會自動互相帶入尚未保存的設定。"),
    ], open=False, className="pg-optional-tools pg-help")


def result_summary(res, *, interactive=True):
    """簡易設定第 3 步與歷史分析看 v1 舊報告共用的摘要卡。AF6（W3b Q1 (a)，主代理擇定；使用者 2026-10-31 第 4 題 (c)、設計 §0.1
    第 4 題）：「化驗值本身有沒有偏」（G1）還沒校準、可能常誤報，從主畫面的卡片移到卡片下方的「工程細節」；只動位置與字，計算不動。"""
    batches = res["batches"]
    ym = res.get("y_monitor") or {}
    cards = []
    for title, key in (("X→Y 關係是否改變 · G2", "residual"),):
        label, tone, action = wb.channel_status(ym.get(key))
        cards.append(html.Div([html.H4(title), html.Strong(label), html.Small(action)], className=f"pg-channel {tone}"))
    g1_label, _g1_tone, g1_action = wb.channel_status(ym.get("g1"))
    g1_tech = html.Details([html.Summary("工程細節"),
                            html.P(f"化驗值本身有沒有偏（未校準，可能常誤報）：{g1_label}——{g1_action}")],
                           className="pg-optional-tools pg-help")
    flagged = sum(bool(b.get("g3_ad_alarm")) for b in batches)
    unknown = sum(b.get("g3_ad_alarm") is None for b in batches)
    # P2-B1（施工圖 §3.7 第 13 點；照 U9 兌現）：批數那一句後面加「需確認不等於異常」（簡易設定第 3 步、v1 報告、固定時長的第⑨關共用）
    cards.append(html.Div([html.H4("預測適用域 · G3"), html.Strong(f"{flagged} 批需確認" if flagged else ("資料不足" if unknown else "未觸發")),
                            html.Small(NOT_ABNORMAL + "查看超出適用域的批次與參數，先確認預測是否可採信。" if flagged
                                       else "補足基準量測後重新評估。" if unknown else "目前批次未觸發適用域告警。")],
                          className="pg-channel " + ("alarm" if flagged else "unknown" if unknown else "healthy")))
    risky = [f"P{i + 1}" for i, b in enumerate(batches) if b.get("anomaly") or b.get("g3_ad_alarm")]
    return html.Div([html.Div(cards, className="pg-channel-grid"), g1_tech,
                    wb.notice("下一步：查看需要確認的批次" if risky else "下一步：確認量測覆蓋與驗證限制",
                              "、".join(risky[:20]) + ("：點下方批次展開證據。" if interactive else "：對照下表的時間、量測與預測，核對當時紀錄。") if risky else "未觸發告警不代表量測已全部驗證；資料不足項目請先補足。",
                              "warning" if risky else "info"),
                    html.P(f"本次測試 {len(batches)} 批 · " + ("有預測可信帶" if res["summary"].get("cv_available")
                                                              else "量測不足，無預測可信帶"), className="pg-help")])


def _labeled(label, component, help_text=None):
    """欄位標題＋元件（＋一行說明）；第①②關用。"""
    children = [html.Label(label, htmlFor=component.id, style={"display": "block", "fontSize": "13px"}), component]
    if help_text:
        children.append(html.Div(help_text, className="pg-help"))
    return html.Div(children, style={"minWidth": "200px", "flex": "1 1 220px"})


def _number(bid):
    return dcc.Input(id=bid, type="number", min=0, step="any", debounce=True, style={"width": "120px"})


def _interval_list(intervals, result, timezone) -> list:
    """第②關的區間清單（起、迄、可用批數），每段一顆「刪除」。"""
    items = bo.interval_items(intervals or EMPTY_INTERVALS, result, timezone)
    if not items:
        return [html.P("還沒有框任何區間：整份資料都算建模區間、沒有排除。", className="pg-help")]
    return [html.Div([html.Span(it["text"]),
                      html.Button("刪除", id={"type": "bw-iv-del", "kind": it["kind"], "index": it["index"]}, n_clicks=0,
                                  className="pg-button")], className="pg-toolbar") for it in items]


def cut_table(result: dict, stops: dict | None = None) -> html.Div:
    """第④關的結果表（每筆化驗一列＋缺例行的時段；可點欄名排序）與記號說明。表頭下的篩選列拿掉（修正回合 F9：英文提示、
    又占欄寬）；原因與記號欄給夠寬，放不下時表格左右捲動。``stops``：見 ``cut_rows``。"""
    rows = cut_rows(result, stops)
    name = bo.marker_name(result)
    legend = (f"◆＝{name}（每一列的「記號」欄寫了是哪一筆）；◇＝只在「兩次例行化驗之間」：上一筆例行帶這個記號，這一段的起點"
              "可能也差幾十分鐘；△＝這筆例行之前不久還有別筆化驗。點欄名可以排序（例如點「使用」，不用的排在一起）。")
    if stops:  # 九關更新 §3.3（檢視 B2）
        legend += USED_STOP_LEGEND.format(tenths=f"{round((1.0 - float(result['rule']['min_steady'])) * 10, 3):g}")
    table = dash_table.DataTable(
        data=rows, columns=[{"name": label, "id": key} for key, label in CUT_COLUMNS], page_size=20,
        sort_action="native", style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "whiteSpace": "normal", "height": "auto", "fontSize": "12px",
                    "minWidth": "48px", "maxWidth": "420px"},
        style_cell_conditional=[{"if": {"column_id": key}, "minWidth": f"{px}px", "width": f"{px}px"}
                                for key, px in CUT_WIDTHS.items()],
        tooltip_data=[{"counts": {"value": r.get("counts_tip", r["counts"]), "type": "text"},
                       **({"reason": {"value": r["reason_tip"], "type": "text"}} if "reason_tip" in r else {})}
                      for r in rows], tooltip_duration=None)
    return html.Div([html.P(legend, className="pg-help"), table])


def layout() -> list:
    """batch-AVM 精靈畫面（掛在 demo_app 的 scr-batchwiz）。"""
    row = {"display": "flex", "gap": "12px", "flexWrap": "wrap", "margin": "8px 0"}
    panels = [
        html.Div(id="bwp1", children=_card([
            html.H4(_STEP_TITLES[0], style={"margin": "0 0 8px"}),
            html.Div("選要用的資料：資料管理保存的資料版本（要有化驗值），或示範資料；再選機台與化驗項目。", className="pg-help"),
            html.Div(style=row, children=[
                _labeled("資料來源", dcc.Dropdown(id="bw-dataset", value=initial_source(), clearable=False,
                                              options=[{"label": label, "value": name} for name, label in DEMO_SOURCES])),
                _labeled("機台", dcc.RadioItems(id="bw-machine-radio", options=[], value=None, style={"fontSize": "13px"})),
                _labeled("化驗項目", dcc.Dropdown(id="bw-item", options=[], value=None, clearable=False)),
            ]),
            html.Div(id="bw-src-note", className="pg-help"),
            html.Div(style=row, children=[
                _labeled("線別", dcc.Input(id="bw-line", type="text", maxLength=LABEL_MAX, placeholder="預設帶機台名稱，可改")),
                _labeled("產品別", dcc.Input(id="bw-product", type="text", maxLength=LABEL_MAX)),
                _labeled("料號別", dcc.Input(id="bw-part", type="text", maxLength=LABEL_MAX)),
            ]),
            html.P(LABEL_NOTE, className="pg-help"),
            _bbtn("載入這份資料", "bw-load", primary=True),
            html.Div(id="bw-msg1", style={"fontSize": "13px"}),
        ])),
        # 九關更新 §3.3（檢視 D2）：進第②關第一眼就是圖，框選的起訖與按鈕緊貼圖下；六個設定與直方圖移到下面（元件 id 不動）
        html.Div(id="bwp2", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[1], style={"margin": "0 0 8px"}),
            html.Div(id="bw-cadence-warn"),  # 取樣間隔記錯的橘框（_bw_cadence_warn，檢視 B12）
            _labeled(TREND_LABEL, dcc.Dropdown(id="bw-trend-params", options=[], value=[], multi=True), TREND_HELP),
            html.P(DRAG_SHORT, className="pg-help"),  # 修正回合 1（V3-S5 (a)）：圖的正上方只留這一句短的
            dcc.Graph(id="bw-overview", figure=go.Figure(), config=wb.GRAPH_CONFIG),
            html.Div([dcc.Input(id="bw-box-start", type="text", placeholder="起：YYYY-MM-DD HH:MM（當地）"),
                      dcc.Input(id="bw-box-end", type="text", placeholder="迄：YYYY-MM-DD HH:MM（當地，不含）"),
                      _bbtn("加入建模區間", "bw-add-model"), _bbtn("加入排除區間", "bw-add-exclude")], className="pg-toolbar"),
            html.Div(id="bw-interval-msg", className="pg-help", role="status"),  # 錯誤才是紅字（_bw_intervals）
            html.P(DRAG_NOTE, className="pg-help"),  # 拖曳與放大的長說明：起訖兩格與兩顆鈕的下面（加入後的訊息仍緊貼按鈕）
            html.P(ZOOM_NOTE, className="pg-help"),
            html.Div(id="bw-interval-list"),
            html.Div(id="bw-draft-summary", role="status", style={"fontSize": "13px", "margin": "8px 0"}),
            html.P(OVERVIEW_COLORS, className="pg-help"),
            html.P(BOX_NOTE, className="pg-help"),
            html.P(BOX_SEGMENT_NOTE, className="pg-help"),
            html.H5(SETTINGS_TITLE, style={"margin": "16px 0 4px"}),
            html.Div(id="bw-unit-note", className="pg-help"),
            html.Div(style=row, children=[
                _labeled("例行間隔（暫定）", _number("bw-cadence"), "預設是「相鄰兩筆化驗相隔多久」的常見值。"),
                _labeled("批的範圍（暫定）", dcc.RadioItems(id="bw-extent", value="fixed", style={"fontSize": "13px"}, options=[
                    {"label": " 化驗前固定一段時間（下一格的每批長度）", "value": "fixed"},
                    {"label": " 兩次例行化驗之間（上一筆例行到這一筆）", "value": "between"}])),
                _labeled("每批長度（暫定）", _number("bw-window"), "選「化驗前固定一段時間」時用；預設等於例行間隔。"),
                _labeled("製程到取樣的延遲（暫定）", _number("bw-delay"), DELAY_HELP),
                _labeled("例行時刻前後多久內算例行（暫定）", _number("bw-tol"), "預設是例行間隔的 1/6（24 小時 → 4 小時）。"),
                _labeled("每個參數至少要有多少有效資料（%，暫定）", _number("bw-perparam")),
            ]),
            dcc.Graph(id="bw-hist", figure=go.Figure(), config={**wb.GRAPH_CONFIG, "displayModeBar": False}),
        ])),
        html.Div(id="bwp3", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[2], style={"margin": "0 0 8px"}),
            html.Div("勾選要分析的製程參數（括號裡是點位描述與單位）。", className="pg-help"),
            # 九關更新 §3.2（檢視 B13、D12）：60 個參數時只想留幾個，原本得一個一個點掉 50 幾個
            html.Div([_bbtn("全選", "bw-params-all"), _bbtn("全不選", "bw-params-none")], className="pg-toolbar"),
            dcc.Checklist(id="bw-params", options=[], value=[], inline=True,
                          style={"fontSize": "13px", "maxHeight": "160px", "overflowY": "auto"}),
        ])),
        html.Div(id="bwp4", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[3], style={"margin": "0 0 8px"}),
            html.Div("照第②關的設定與框選、第③關的參數切批：每一筆例行化驗值配它之前一段製程資料當一批，每一筆化驗都列在"
                     "下表；不用的寫原因。加測一律不用。", className="pg-help"),
            _bbtn("切批", "bw-cut", primary=True),
            html.Div(id="bw-msg4", style={"fontSize": "13px", "margin": "6px 0"}),
            html.Div(id="bw-cut-table"),
            html.H5("每批曲線疊圖", style={"marginTop": "16px"}),
            # 修正回合 2：選項是「名稱（描述，單位）」，寫死 260 像素時收合後的字被截掉；跟著格子放寬、最寬 420 像素
            dcc.Dropdown(id="bw-ovparam", options=[], style={"width": "100%", "maxWidth": "420px"}),
            dcc.Graph(id="bw-overlay", config={**wb.GRAPH_CONFIG, "displayModeBar": False}),
            # 第⑥關的候選批＝全部可用批（拿掉「基準候選」勾選與前 60% 預選，設計 §2.0；第⑥關照舊讀這兩個元件）
            dcc.Checklist(id="bw-batches", options=[], value=[], style={"display": "none"}),
            dcc.Input(id="bw-trim", type="hidden", value=0),  # 化驗批不修剪頭尾（LabRule.trim_frac＝0）；第⑤⑥關照舊讀它
        ])),
        html.Div(id="bwp5", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[4], style={"margin": "0 0 8px"}),
            html.Div("勾選每一批要算哪些統計量（每個製程參數各算一次），再按「轉換計算」。完成後可以切換統計量，看每一批的變化。",
                     style={"fontSize": "13px", "color": "#51607a"}),
            html.P(STEP5_ANALYST_NOTE, className="pg-help"),  # 九關更新 §3.2（B10、A6、C8）
            dcc.Checklist(id="bw-stats", value=["mean", "std"], inline=True, style={"fontSize": "13px"},
                          options=[{"label": f" {STAT_ZH[s]}", "value": s} for s in STAT_ORDER]),
            html.Div(STAT_EN_NOTE, className="pg-help"),  # 勾選框的字不動，框下一行中英對照
            html.Div(count_note(None), id="bw-count-note", className="pg-help"),
            html.Div(style={"display": "flex", "gap": "8px", "alignItems": "center", "margin": "8px 0"}, children=[
                _bbtn("轉換計算", "bw-convert", primary=True),
                html.Div(id="bw-prog", style={"fontSize": "13px"}),
            ]),
            dcc.Interval(id="bw-poll", interval=500, disabled=True),
            html.Div(style=row, children=[
                _labeled("圖上畫哪一個統計量", dcc.Dropdown(id="bw-chart-stat", options=[], style={"width": "180px"})),
                # 九關更新 §3.2：選項由 _bw_chart_params 在這次轉換的參數清單確定時填（預設前 12 個）；跟著轉換結果一起被清
                html.Div([html.Label(CHART_PARAMS_LABEL, htmlFor="bw-chart-params",
                                     style={"display": "block", "fontSize": "13px"}),
                          html.Div(dcc.Dropdown(id="bw-chart-params", options=[], value=None, multi=True, searchable=True,
                                                placeholder="選要看的參數", labels=CHART_DROPDOWN_LABELS),
                                   className=NO_SELECT_ALL),
                          html.Div([_bbtn("上一組 12 個", "bw-chart-prev"), _bbtn("下一組 12 個", "bw-chart-next")],
                                   className="pg-toolbar")],
                         style={"minWidth": "260px", "flex": "2 1 320px"}),
                _labeled("刻度", dcc.RadioItems(id="bw-chart-scale", value="same", options=SCALE_OPTIONS,
                                                style={"fontSize": "13px"}), SCALE_HELP),
            ]),
            html.Div(id="bw-runcharts"),
        ])),
        html.Div(id="bwp6", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[5], style={"margin": "0 0 8px"}),
            html.Div(id="bw-split-note", className="pg-help", role="status"),
            html.H5("化驗值走勢（每一點是一批的例行化驗值）", style={"marginTop": "12px"}),
            dcc.Graph(id="bw-gold-chart", figure=go.Figure(), config=wb.GRAPH_CONFIG),
            html.Div(id="bw-gold-draft", role="status", style={"fontSize": "13px"}),
            html.P("在圖上拖曳框出要處理的點（框時間或框數值都可以），再按「排除框選的批」「排除框選的批（化驗錯誤）」或「加回框選的批」。"
                   "查過化驗紀錄、確認是化驗錯誤的批，用「排除框選的批（化驗錯誤）」，排除原因會記成化驗錯誤。", className="pg-help"),
            html.Div([_bbtn("排除框選的批", "bw-gold-box-out"), _bbtn("排除框選的批（化驗錯誤）", "bw-gold-lab-error"),
                      _bbtn("加回框選的批", "bw-gold-box-in"), _bbtn("依化驗值篩選", "bw-gold-filter")],
                     className="pg-toolbar"),   # F1（R-27 第 1 點）：化驗錯誤那一顆
            html.Div(id="bw-gold-filter-note", className="pg-help"),
            html.Div(id="bw-gold-msg", className="pg-help", role="status"),  # 錯誤才是紅字（_bw_gold_edit）
            html.Div([html.Label("目前排除的批（打開清單：取消勾選＝加回；勾選別的批＝加進排除，原因記成「人工排除」）",
                                 htmlFor="bw-gold-excluded", style={"display": "block", "fontSize": "13px"}),
                      html.Div(dcc.Dropdown(id="bw-gold-excluded", options=[], value=[], multi=True,
                                            placeholder="還沒有排除任何批", labels=GOLD_DROPDOWN_LABELS),
                               className=NO_SELECT_ALL)]),
            html.H5("資料檢查", style={"marginTop": "20px"}),
            html.Details([
                html.Summary("資料檢查和合格基準有什麼不同？"),
                html.P("資料檢查只看製程資料能不能用、每批特徵有沒有和建模用的批差很多、化驗值有沒有離群或卡住；曲線平穩只是提示。"
                       "這些都不能取代檢驗或放行紀錄，看過之後由你確認合格基準。"),
            ], className="pg-optional-tools pg-help"),
            _bbtn("檢查資料（製程特徵、批長、化驗值、曲線平穩）", "bw-dqi-btn", primary=True),
            dcc.Loading(html.Div(id="bw-dqi-out", style={"marginTop": "8px"}), delay_show=0),
            html.Div(id="bw-auto-summary", className="pg-help", role="status"),
            _bbtn("排除這幾批（曲線不平穩）", "bw-apply-auto", disabled=True),
            html.H5("確認合格基準", style={"marginTop": "20px"}),
            html.Div(style=row, children=[
                _labeled("確認依據／紀錄編號（必填）", dcc.Input(id="bw-review-note", type="text", style={"width": "100%"},
                                                         placeholder="例如：化驗紀錄、放行紀錄的編號")),
                _labeled("確認人（必填）", dcc.Input(id="bw-confirm-by", type="text", placeholder="姓名或工號")),
            ]),
            _bbtn("已核對紀錄：確認合格基準", "bw-confirm-quality", primary=True),
            html.P("這是你的人工確認；資料檢查、曲線平穩與依化驗值篩選都不會代替品質放行。確認結果記的是按下確認當下的確認人："
                   "之後改確認人欄（或頁首的目前使用者閒置清空）不影響已確認的結果，要換確認人請再按一次確認。", className="pg-help"),
            html.Div(id="bw-gold-confirm-msg", className="pg-help", role="status"),  # 錯誤才是紅字（_bw_gold_confirm）
            html.Div(id="bw-eligible-summary", role="status", style={"fontSize": "13px"}),
            # 第⑥關改成一次確認合格基準後不再顯示；_bw_fit 與 _bw_nav 的 State 還讀這兩個元件（固定時長那支只剩測試走得到）。
            # AF6 起不再比對；元件留給清理批（W3b §1.3 第 5 點）。
            dcc.Dropdown(id="bw-stable", options=[], value=[], multi=True, style={"display": "none"}),
            dcc.Dropdown(id="bw-qualified", options=[], value=[], multi=True, style={"display": "none"}),
        ])),
        html.Div(id="bwp7", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[6], style={"margin": "0 0 8px"}),
            html.P(STEP7_ANALYST_NOTE, className="pg-help"),  # 九關更新 §3.4（檢視 F9 (c)、C8）
            html.Div(SELECT_INTRO,style={"fontSize": "13px", "color": "#51607a", "marginBottom": "6px"}),
            html.Div(style={"display": "flex", "gap": "8px", "alignItems": "center", "margin": "8px 0"}, children=[
                _bbtn("計算關係表與成績", "bw-sel-run", primary=True),
                html.Div(SELECT_PROMPT, id="bw-sel-prog", role="status", style={"fontSize": "13px"}),
            ]),
            html.P(SELECT_RERUN_NOTE, className="pg-help"),  # 九關更新 §3.1（C6）：不改鈕的字與樣式
            dcc.Interval(id="bw-sel-poll", interval=500, disabled=True),
            html.Div(id="bw-sel-msg", className="pg-help", role="status"),  # 錯誤才是紅字（_bw_sel_start）
            html.H5("參數與化驗值的關係", style={"marginTop": "12px"}),
            html.Div(id="bw-sel-relation"),
            # 九關更新 §3.1（使用者 2026-11-10）：一對一看——關係表正下方、成績上面。兩個下拉的選項由 _bw_pair_options、_bw_pair_stats
            # 填（不往 _bw_sel_poll 加輸出）；這幾個元件只當失效鏈的輸出
            html.H5(PAIR_TITLE, style={"marginTop": "16px"}),
            html.Div([html.Span("製程參數：", style={"fontSize": "13px"}),
                      dcc.Dropdown(id="bw-pair-param", options=[], value=None, clearable=False, searchable=True,
                                   placeholder="選一個製程參數（可打字找）", labels=PAIR_DROPDOWN_LABELS,
                                   style={"minWidth": "260px"}),
                      # 修正回合 1（V3-S6 第 1 點）：標籤和下拉包成不換行的一組（1024 寬時標籤留在第一列尾、下拉掉到第二列）
                      html.Div([html.Span("統計量：", style={"fontSize": "13px"}),
                                dcc.Dropdown(id="bw-pair-stat", options=[], value=None, clearable=False, searchable=False,
                                             placeholder="選一種統計量")],
                               style={"display": "inline-flex", "flexWrap": "nowrap", "alignItems": "center", "gap": "6px"})],
                     className="pg-toolbar"),
            dcc.RadioItems(id="bw-pair-mode", options=PAIR_MODE_OPTIONS, value="demeaned", inline=True, style=PAIR_HIDDEN),
            html.Div(PAIR_PROMPT, id="bw-pair-out", style={"fontSize": "13px", "marginTop": "6px"}),
            html.H5("成績（依時間考）", style={"marginTop": "16px"}),
            html.Div(id="bw-sel-scores"),
            html.H5("專家調整：勾選要用的指標", style={"marginTop": "16px"}),
            html.P(EXPERT_HELP, className="pg-help"),
            # F2（試點回報 R-30 第 3 點）：候選清單（框裡的字在重新計算後照留；不是姓名欄，不進 PREFILL_STATIC）
            html.Div([html.Span(CAND_LABEL, style={"fontSize": "13px"}),
                      dcc.Textarea(id="bw-sel-cands", value="", placeholder=CAND_PLACEHOLDER,
                                   style={"width": "100%", "maxWidth": "420px", "height": "96px", "fontSize": "13px"}),
                      _bbtn(CAND_BUTTON, "bw-sel-import")], className="pg-toolbar"),
            html.P(CAND_HELP, className="pg-help"),
            html.Div(id="bw-sel-cands-msg", className="pg-help", role="status"),
            # AF5b（設計 §2.6 第 3 點）：從任一組出發
            html.Div([html.Span("從哪一組出發：", style={"fontSize": "13px"}),
                      dcc.Dropdown(id="bw-sel-from", options=[], value=None, clearable=False, searchable=False,
                                   placeholder="選一組"),
                      _bbtn("帶入這一組的指標", "bw-sel-from-btn")], className="pg-toolbar"),
            # 修正回合 F13：整批勾選（全選、全不選、依統計量勾或取消）
            html.Div([_bbtn("全選", "bw-sel-all"), _bbtn("全不選", "bw-sel-none"),
                      html.Span("依統計量：", style={"fontSize": "13px", "marginLeft": "8px"}),
                      dcc.Dropdown(id="bw-sel-stat", options=[], value=None, clearable=False, searchable=False,
                                   placeholder="選一種統計量"),
                      _bbtn("勾選這種統計量", "bw-sel-add"), _bbtn("取消這種統計量", "bw-sel-drop")],
                     className="pg-toolbar"),
            html.P(BULK_HELP, className="pg-help"),
            html.Div(id="bw-sel-count", role="status", style={"fontSize": "13px"}),  # 九關更新 §3.1（D9）
            dcc.Checklist(id="bw-sel-features", options=[], value=[], inline=True,  # 高度 180 → 360（九關更新 §3.1，D9）
                          style={"fontSize": "13px", "maxHeight": "360px", "overflowY": "auto"}),
            html.Div(id="bw-sel-dirty", className="pg-help", role="status"),  # 建好模型後又改勾選（修正回合 F14）
            _bbtn("重新評分", "bw-sel-rescore"),
            html.H5("建立模型", style={"marginTop": "16px"}),
            # AF5b 修正回合 F6 跟著改（說明照實）：不列入推薦的專家組不預設勾它；修正回合 2 第 4 點：沒有推薦時是「全部」（default_group）
            html.Div("用下面選的那一組指標、只用建模用的批建模（第⑥關確認過的合格基準裡、分割點以前的批；和驗證批共用製程資料"
                     "的除外）。按「計算關係表與成績」後預設推薦的那一組（沒有推薦時是「全部」），按「重新評分」後預設你剛評的那一組（它"
                     "不列入推薦、又有推薦的組時，預設推薦的那一組），按「匯入候選清單並評分」後預設推薦的那一組（沒有推薦時是「全部」）。",
                     style={"fontSize": "13px", "color": "#51607a", "marginBottom": "6px"}),
            _labeled("採用哪一組建模", dcc.RadioItems(id="bw-sel-group", options=[], value=None, style={"fontSize": "13px"})),
            # 建好模型後又改選組（AF5b 修正回合 F8）：放在選項正下方（修正回合 2 第 5 點；勾選那條 bw-sel-dirty 留在勾選清單下面）
            html.Div(id="bw-sel-group-dirty", className="pg-help", role="status"),
            _bbtn("建立模型", "bw-fit", primary=True),
            html.Div(id="bw-fit-pending", className="pg-help", role="status"),
            dcc.Loading(html.Div(id="bw-fit-out", role="status", style={"marginTop": "8px", "fontSize": "13px"}), delay_show=0),
        ])),
        # AF6（W3b §3.6）：第⑧關依時間驗證——一顆「驗證」；測試區間、「評分」與「返回基準選取」拿掉（W3b §1.3 第 4 點）
        html.Div(id="bwp8", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[7], style={"margin": "0 0 8px"}),
            html.Div(VALIDATE_INTRO.format(margin=_pct(1 - DEFAULT.recommend_rmse_frac), floor=DEFAULT.batch_skill_r2_floor),
                     className="pg-help"),
            _bbtn("驗證（用驗證用的批考一次）", "bw-val-run", primary=True),
            dcc.Loading(html.Div(VALIDATE_PROMPT, id="bw-val-out", role="status",
                                 style={"marginTop": "8px", "fontSize": "13px"}), delay_show=0),
        ])),
        # AF6（W3b §3.7）：第⑨關查看結果並保存模型——模型名稱、保存人（必填）、三張摘要卡、化驗值走勢、點一批看細節
        html.Div(id="bwp9", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[8], style={"margin": "0 0 8px"}),
            wb.notice(*SAVE_NOTICE),
            html.Div(style=row, children=[
                _labeled("模型名稱", dcc.Input(id="bw-analysis-name", type="text", maxLength=100, style={"width": "100%"},
                                               placeholder="驗證後會帶入預設名稱"), NAME_HELP),
                _labeled("保存人（必填）", dcc.Input(id="bw-save-by", type="text", maxLength=LABEL_MAX, placeholder="姓名或工號"),
                         SAVE_BY_HELP),
            ]),
            html.Div(id="bw-finish-message", role="status", className="pg-inline-feedback"),
            html.P(STEP9_ANALYST_NOTE, className="pg-help"),  # 九關更新 §3.4（檢視 A10）：三張卡上方；卡片標題不改
            html.Div(RESULT_PROMPT, id="bw-score-summary"),
            html.Label("選一批看細節", htmlFor="bw-inspect"),
            dcc.Dropdown(id="bw-inspect", options=[], placeholder="驗證後選擇批次", clearable=False),
            dcc.Graph(id="bw-scoregraph", config={**wb.GRAPH_CONFIG, "displayModeBar": False}),
            html.Div("點上圖任一批 → 展開那一批的細節", className="pg-help"),
            html.Div(id="bw-detail", style={"marginTop": "8px"}),
        ])),
    ]
    return [
        dcc.Store(id="bw-step", data=1),
        dcc.Store(id="bw-q1"), dcc.Store(id="bw-machine"), dcc.Store(id="bw-cut-token"),
        dcc.Store(id="bw-job"), dcc.Store(id="bw-model"), dcc.Store(id="bw-score-token"),
        dcc.Store(id="bw-reviewed"), dcc.Store(id="bw-intervals", data=EMPTY_INTERVALS), dcc.Store(id="bw-draft"),
        dcc.Store(id="bw-line-auto"),
        dcc.Store(id="bw-name-auto"),  # 第⑨關：上一次自動帶入的模型名稱（AF6；照 bw-line-auto 的做法，自己改過的不蓋掉）
        dcc.Store(id="bw-gold"), dcc.Store(id="bw-gold-why", data={}),  # 第⑥關：確認結果；排除的批 → 原因（AF4）
        dcc.Store(id="bw-select"),  # 第⑦關：關係表與成績的背景計算 token（AF5a）
        dcc.Store(id="bw-sel-start"),  # 第⑦關：專家那一組從哪一組出發（AF5b，「帶入這一組的指標」記下）
        html.Div(style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}, children=[
            html.Div([html.H2("訓練批次品質模型 · 逐步設定"),
                      html.P("每一筆例行化驗值配它之前一段製程資料當一批，挑合格批次、整理每批特徵，再建立品質預測模型與驗證。",
                             className="pg-help"),
                      html.P("完成後：模型與驗證報告保存在「歷史分析」，不會替換監控中的模型。", className="pg-help"),
                      wb.button(QUICK_LABEL, 'bw-quick'),  # 九關更新 §3.4（檢視 C11）：只改字
                      nine_step_overview()]),
        ]),
        html.Div([html.Aside(html.Ol(id="bw-stepbar", className="pg-stepper")),
            html.Div([wb.notice("本步要完成什麼", html.Div(id="bw-step-help")), *panels,
                      html.Div(id="bw-navmsg", className="pg-inline-feedback", role="status"),
                      html.Div([_bbtn("上一步", "bw-prev"), html.Span(id="bw-next-hint", className="pg-form-help"),
                                _bbtn("下一步", "bw-next", primary=True)], className="pg-wizard-footer")],
                     className="pg-wizard-content")], className="pg-wizard-grid"),
    ]


# ---------- callbacks（薄殼） ----------

def register(app, *, val_log_dir) -> None:
    """把精靈 callbacks 掛上 app（demo_app 呼叫）。``val_log_dir``：第⑧關的驗證紀錄放在哪個資料夾（AF6，W3b §3.6、§3.11；demo_app
    傳 MODELS_DIR/batch_validation_logs）；存進模組變數 VAL_LOG_DIR，callback 每次呼叫時才讀（測試換得掉）。"""
    global VAL_LOG_DIR
    VAL_LOG_DIR = val_log_dir

    # ---- 第①關：選資料與標籤（AF3，設計 §2.1） ----
    @app.callback(Output("bw-dataset", "options"), Output("bw-dataset", "value"), Input("screen", "data"),
                  State("bw-dataset", "value"), prevent_initial_call=True)
    def _bw_sources(screen, value):
        """進精靈時重讀資料管理的資料版本（期間可能新存了一份）。值還可以選就不動；沒有示範資料時改選第一份可選的資料版本
        （示範選項照列，比照連續監控精靈；修正回合 F12）。選項與值同一次送出（Dash 4 的下拉選單在選項還沒到時會把值清掉）。
        值不變時一定回 no_update：Dash 不比較新舊值，送回同一個值也算改了，會清掉已載入的資料與之後每一關。"""
        if screen != "batchwiz":
            return no_update, no_update
        options = source_options()
        chosen = choose_source(options, value)
        if str(chosen or "").startswith(_WS) and chosen not in {o["value"] for o in options}:
            # 選好的資料版本後來被刪掉（AF4）：不在選項裡的值瀏覽器會自己清掉，留成不能選的選項，第①關才寫得出原因。值照樣送一次
            # （修正回合 F11）：值不變時第①關不會重跑，「已載入：…」、機台、化驗項目都還在、「下一步」照樣放行，第②關會拿記憶體裡
            # 被刪版本的資料算批數；送回同一個值就會清掉已載入的資料與之後每一關（下面的清除鏈），第①關改寫「找不到…」
            return options + [{"label": GONE_LABEL, "value": chosen, "disabled": True}], chosen
        return options, (no_update if chosen == value else chosen)

    @app.callback(Output("bw-dataset", "options", allow_duplicate=True), Input("bw-dataset", "value"),
                  State("bw-dataset", "options"), prevent_initial_call=True)
    def _bw_drop_gone(value, options):
        """改選別份資料後，被刪掉的資料版本那個灰色的「找不到…」選項拿掉（修正回合 F11）；還選著它時留著（第①關寫得出原因）。"""
        kept = [o for o in options or [] if not (o.get("label") == GONE_LABEL and o.get("value") != value)]
        return no_update if len(kept) == len(options or []) else kept

    @app.callback(Output("screen", "data", allow_duplicate=True), Output("bw-dataset", "options", allow_duplicate=True),
                  Output("bw-dataset", "value", allow_duplicate=True), Output("bw-step", "data", allow_duplicate=True),
                  Input("dm-build-quality", "n_clicks"), State("dm-snapshot", "value"), prevent_initial_call=True)
    def _bw_open_from_data(_n, snapshot_id):
        """資料管理「建品質模型（用化驗值）」→ 精靈第①關、選好這份資料版本（設計 §2.1 審查 B N2）。選項與值同一次送出
        （Dash 4 的下拉選單在選項還沒到時會把值清掉）。重新掛上的按鈕（值 0）不是點擊。"""
        if not ctx.triggered or not ctx.triggered[0].get("value") or not snapshot_id:
            return no_update, no_update, no_update, no_update
        return "batchwiz", source_options(), _WS + str(snapshot_id), 1

    @app.callback(Output("bw-machine-radio", "options"), Output("bw-machine-radio", "value"),
                  Output("bw-item", "options"), Output("bw-item", "value"), Output("bw-src-note", "children"),
                  Input("bw-dataset", "value"))
    def _bw_source_choices(dataset):
        try:
            c = source_choices(dataset)
        except Exception as e:  # 呈現層：讀不到時寫原因、不炸 server
            return [], None, [], None, f"無法讀取這份資料：{e}"
        return c["machines"], c["machine"], c["items"], c["item"], [html.Div(t) for t in c["note"]]

    @app.callback(Output("bw-line", "value"), Output("bw-line-auto", "data"), Input("bw-machine-radio", "value"),
                  State("bw-line", "value"), State("bw-line-auto", "data"), prevent_initial_call=True)
    def _bw_line_default(machine, line, auto):
        """線別預設帶機台名稱、可改（設計 §2.1）：沒填、或還是上一次自動帶入的機台名稱時才換成這台；自己打的不蓋掉。
        記住上一次自動帶入的值（換資料來源時，新的機台清單裡已經沒有舊機台的名稱）。"""
        if machine and (not (line or "").strip() or line == auto):
            return str(machine), str(machine)
        return no_update, no_update

    @app.callback(Output("bw-q1", "data"), Output("bw-msg1", "children"),
                  Output("bw-params", "options"), Output("bw-params", "value"),
                  Output("bw-trend-params", "options"), Output("bw-trend-params", "value"),
                  Output("bw-cadence", "value"), Output("bw-extent", "value"), Output("bw-window", "value"),
                  Output("bw-delay", "value"), Output("bw-tol", "value"), Output("bw-perparam", "value"),
                  Output("bw-unit-note", "children"), Output("bw-intervals", "data"),
                  Output("bw-box-start", "value"), Output("bw-box-end", "value"),
                  Input("bw-load", "n_clicks"),
                  State("bw-dataset", "value"), State("bw-machine-radio", "value"), State("bw-item", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("load"))
    def _bw_load(_, dataset, machine, item):
        """「載入這份資料」：確認讀得到、帶入第②關的預設（照資料）、清掉上一份資料的框選，並列出第③關的參數（附點位描述）。"""
        try:
            q1 = load_source(dataset, machine, item)
            src = lab_source_for(q1)
        except Exception as e:  # 後端的句子多半已有句號，不再多加一個（修正回合 F5）
            return (None, f"無法載入：{str(e).rstrip('。')}。請確認資料來源、機台與化驗項目後重試。", [], [], [], [],
                    *(no_update,) * 6, no_update, no_update, no_update, no_update)
        s = settings_defaults(q1)
        popts = [{"label": " " + bo.param_label(p, src.descriptions, src.units), "value": p} for p in src.x_columns]
        topts = [{"label": bo.param_label(p, src.descriptions, src.units), "value": p} for p in src.x_columns]
        clock = "示範資料不分時區，時間當成 UTC" if q1["kind"] == "demo" else "當地時間"
        cadence = (f"建議的例行間隔 {s['cadence']:g} {q1['unit']}（相鄰兩筆化驗相隔時間的常見值），已帶入第②關。"
                   if q1["suggested"] else
                   f"化驗太少，算不出建議的例行間隔，先用預設的 {s['cadence']:g} {q1['unit']}（第②關可以改）。")
        msg = (f"已載入：{q1['title']}·機台 {q1['machine']}·化驗項目 {q1['item']}：製程資料 {q1['rows']:,} 列"
               f"（{q1['first']} ～ {q1['last']}，{clock}），有效化驗值 {q1['n_valid']:,} 筆"
               + (f"（另有無效值代碼 {q1['n_invalid']:,} 筆）" if q1["n_invalid"] else "") + f"。{cadence}"
               + LOAD_NEXT)  # 九關更新 §3.4（檢視 B8）：那張可以框選的圖在第②關
        wrong = cadence_warning(q1)  # 九關更新 §3.3（檢視 B12）：取樣間隔記錯時載入訊息就寫（記對時訊息照舊是一句字）
        shown = html.Div([html.Div(msg), wb.notice(CADENCE_TITLE, wrong, "warning")]) if wrong else msg
        # 九關更新 §3.3：設定移到圖與批數的下面，「一改就重算」那句跟著改
        unit_note = [html.Div(f"以下時間的單位是「{q1['unit']}」（例行間隔 1 小時以上用小時，以下用分鐘）。設定都是暫定，"
                              "可以改；一改，上面的圖與批數就重算。"),
                     html.Div(zone_note(q1["timezone"], demo=q1["kind"] == "demo"))]
        return (q1, shown, popts, list(src.x_columns), topts, list(src.x_columns[:1]),
                s["cadence"], s["extent"], s["window"], s["delay"], s["tol"], s["perparam"], unit_note,
                {"modeling": [], "excluded": []}, "", "")

    @app.callback(Output("bw-machine", "data"), Input("bw-machine-radio", "value"), prevent_initial_call=True)
    def _bw_machine(v):
        return v

    # ---- 第③關：全選、全不選（九關更新 §3.2，檢視 B13、D12） ----
    @app.callback(Output("bw-params", "value", allow_duplicate=True),
                  Input("bw-params-all", "n_clicks"), Input("bw-params-none", "n_clicks"), State("bw-params", "options"),
                  prevent_initial_call=True)
    def _bw_params_bulk(_all, _none, options):
        """第③關的「全選」「全不選」：照勾選框的順序（和第⑦關的整批勾選同一個函式）。重新掛上的按鈕（值 0）不是點擊。勾選一改，
        照舊經失效鏈要重新切批。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update
        action = {"bw-params-all": "all", "bw-params-none": "none"}.get(str(ctx.triggered_id))
        return no_update if action is None else bulk_choice(action, None, None, options)

    # ---- 第②關：整段資料總覽、框選、切批設定（AF3，設計 §2.2） ----
    @app.callback(Output("bw-window", "disabled"), Input("bw-extent", "value"))
    def _bw_extent(extent):
        return extent == "between"

    @app.callback(Output("bw-box-start", "value", allow_duplicate=True), Output("bw-box-end", "value", allow_duplicate=True),
                  Input("bw-overview", "selectedData"), prevent_initial_call=True)
    def _bw_box(selected):
        """圖上左右框選 → 起訖填進兩格（圖的時間軸就是當地時間；四捨五入到分鐘、可手改）。"""
        rng = (selected or {}).get("range") or {}
        xs = next((v for k, v in rng.items() if str(k).startswith("x") and v), None)
        if not xs or len(xs) != 2:
            return no_update, no_update
        a, b = sorted(pd.Timestamp(v) for v in xs)
        return a.floor("min").strftime("%Y-%m-%d %H:%M"), b.floor("min").strftime("%Y-%m-%d %H:%M")

    @app.callback(Output("bw-intervals", "data", allow_duplicate=True), Output("bw-interval-msg", "children"),
                  Input("bw-add-model", "n_clicks"), Input("bw-add-exclude", "n_clicks"),
                  Input({"type": "bw-iv-del", "kind": ALL, "index": ALL}, "n_clicks"),
                  State("bw-box-start", "value"), State("bw-box-end", "value"), State("bw-intervals", "data"),
                  State("bw-q1", "data"), prevent_initial_call=True)
    def _bw_intervals(_m, _x, _dels, start, end, store, q1):
        """加入建模區間／排除區間（起訖照這份資料的時區解讀、存 UTC）、刪除。重新掛上的刪除鈕（值 0）不是點擊。"""
        t = ctx.triggered_id
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update, no_update
        if not q1:
            return no_update, html.Span("請先在第①關載入資料。", className="pg-inline-feedback")
        store = {"modeling": list((store or {}).get("modeling") or []),
                 "excluded": list((store or {}).get("excluded") or [])}
        if isinstance(t, dict):
            kind, index = t.get("kind"), t.get("index")
            if kind in store and isinstance(index, int) and 0 <= index < len(store[kind]):
                store[kind] = [p for i, p in enumerate(store[kind]) if i != index]
                return store, "已刪除一段區間。"
            return no_update, no_update
        try:
            a, b = bo.to_utc_iso(start, q1["timezone"]), bo.to_utc_iso(end, q1["timezone"])
            if pd.Timestamp(a) >= pd.Timestamp(b):
                raise ValueError("起要早於迄（迄不含）。")
        except ValueError as e:  # 錯誤才是紅字；成功的訊息照一般說明的樣式（修正回合 F15）
            return no_update, html.Span(str(e), className="pg-inline-feedback")
        kind = "modeling" if t == "bw-add-model" else "excluded"
        store[kind] = store[kind] + [[a, b]]
        return store, ("已加入建模區間。" if kind == "modeling" else "已加入排除區間。")

    @app.callback(Output("bw-cadence-warn", "children"), Input("bw-q1", "data"))
    def _bw_cadence_warn(q1):
        """第②關頂端的橘框（九關更新 §3.3，檢視 B12）：資料版本記的取樣間隔和資料實際相隔不同時寫；換了資料（q1 清掉）就收起。"""
        text = cadence_warning(q1)
        return wb.notice(CADENCE_TITLE, text, "warning") if text else ""

    @app.callback(Output("bw-draft", "data"), Output("bw-overview", "figure"), Output("bw-hist", "figure"),
                  Output("bw-draft-summary", "children"), Output("bw-interval-list", "children"),
                  Input("bw-q1", "data"), Input("bw-cadence", "value"), Input("bw-extent", "value"),
                  Input("bw-window", "value"), Input("bw-delay", "value"), Input("bw-tol", "value"),
                  Input("bw-perparam", "value"), Input("bw-intervals", "data"), Input("bw-trend-params", "value"))
    def _bw_draft(q1, cadence, extent, window, delay, tol, perparam, intervals, trend):
        """第②關一改就重算（設計 §2.2 S3）：不選參數的草稿配方經 apply_recipe 切一次，畫總覽圖、直方圖、摘要與區間清單。
        這是換設定自動觸發的計算，不鎖整頁（畫面流程定稿 §1.1）。"""
        if not q1:
            return {"ok": False}, go.Figure(), go.Figure(), "請先在第①關選資料並按「載入這份資料」。", ""
        settings = dict(cadence=cadence, extent=extent, window=window, delay=delay, tol=tol, perparam=perparam)
        try:
            src, res = draft(q1, settings, intervals)
        except Exception as e:  # 設定不合理、讀不到資料：白話說明，第②關不能往下走
            return ({"ok": False, "message": str(e)}, go.Figure(), go.Figure(),
                    wb.notice("這組設定算不出批", str(e), "warning"), _interval_list(intervals, None, q1["timezone"]))
        fig = bo.overview_figure(src, res, trend or [], intervals or EMPTY_INTERVALS)
        hist = bo.histogram_figure(res["overview"], res["rule"]["cadence_minutes"], q1["timezone"],
                                   unit_minutes=q1["unit_minutes"], unit=q1["unit"], demo=q1["kind"] == "demo")
        # 九關更新 §3.3：批數那幾句加最後 2 成留著驗證、照用但含停機的批；圖下加解析度、停機段與清單（全部資料）
        used = bo.used_with_stops_line(bo.used_with_stops(src, res), res)
        summary = html.Div([*[html.P(line) for line in bo.counts_lines(res)], html.P(split_preview(res)),
                            *([html.P(used)] if used else []), *warning_notes(res), *stop_view(src, res)])
        return ({"ok": True, "name": q1["name"], "n_usable": int(res["summary"]["by_reason"].get("usable", 0))},
                fig, hist, summary, _interval_list(intervals, res, q1["timezone"]))

    # ---- 第⑥關：合格基準（Gold）與依時間分割（AF4，設計 §2.5；W3a §4.8） ----
    # 快取有上限：查在不在和拿出來之間可能被擠掉，所以不先查、直接拿，接住 CacheMiss（AF3 修正回合 F14 的做法）。
    @app.callback(Output("bw-gold-excluded", "options"), Output("bw-gold-excluded", "value"), Output("bw-gold-why", "data"),
                  Output("bw-split-note", "children"), Output("bw-gold-filter-note", "children"),
                  Output("bw-review-note", "value"), Output("bw-gold-msg", "children"),
                  Input("bw-cut-token", "data"), State("bw-q1", "data"), State("bw-gold-excluded", "value"),
                  State("bw-gold", "data"), State("bw-review-note", "value"), State("bw-gold-msg", "children"))
    def _bw_gold_reset(tok, q1, excluded=None, gold=None, note=None, shown=None):
        """切了新的批（或切批被清掉）：候選批與分割點照新的切批結果；排除清單、原因、確認依據清空——預設帶入第②關框選期間的
        全部可用批（設計 §2.5）。確認人不清（是誰在做，不是這次切批的設定；姓名欄照目前使用者帶入，畫面流程定稿 §1.2）。
        清掉了東西（排除清單、確認、確認依據）時寫一句 GOLD_RESET_TEXT（修正回合 F13）；之後再切一次批時已經沒有東西可清，
        這句留著，直到使用者在這一關做下一件事（排除、加回、篩選會換掉這一格的字；確認了就收起，_bw_gold_notice_done）。"""
        had = bool(excluded) or bool(gold) or bool(str(note or "").strip())
        msg = GOLD_RESET_TEXT if had else (no_update if shown == GOLD_RESET_TEXT else "")
        try:
            options = gold_options(tok)
            split = [html.P(t, style={"margin": "4px 0"}) for t in split_note(tok)]
            spec_note = filter_note(tok, spec_limits(q1))
        except (ValueError, CacheMiss) as e:
            return [], [], {}, str(e), "", "", msg
        return options, [], {}, split, spec_note, "", msg

    @app.callback(Output("bw-gold-msg", "children", allow_duplicate=True), Input("bw-gold", "data"),
                  State("bw-gold-msg", "children"), prevent_initial_call=True)
    def _bw_gold_notice_done(gold, shown):
        """確認了合格基準，「前面幾關的設定改了…已清除」那句就收起（修正回合 F13）；其他的字不動。"""
        return "" if gold and shown == GOLD_RESET_TEXT else no_update

    @app.callback(Output("bw-gold-excluded", "options", allow_duplicate=True), Input("bw-gold-why", "data"),
                  State("bw-cut-token", "data"), prevent_initial_call=True)
    def _bw_gold_labels(why, tok):
        """排除清單一改，選項的字跟著寫排除原因（修正回合 F10）。找不到切批結果時不動（_bw_gold_reset 會寫原因）。"""
        try:
            return gold_options(tok, why)
        except (ValueError, CacheMiss):
            return no_update

    @app.callback(Output("bw-gold-chart", "figure"), Output("bw-gold-draft", "children"),
                  Input("bw-cut-token", "data"), Input("bw-gold-excluded", "value"), Input("bw-gold-why", "data"))
    def _bw_gold_view(tok, excluded, why):
        """化驗值走勢圖與目前的批數；排除清單一改就重畫（圖上只有一條分割線，不隨批數變慢）。"""
        try:
            return gold_figure(tok, excluded, why), gold_draft_text(tok, excluded)
        except (ValueError, CacheMiss) as e:
            return go.Figure(), str(e)

    @app.callback(Output("bw-gold-why", "data", allow_duplicate=True), Input("bw-gold-excluded", "value"),
                  State("bw-gold-why", "data"), prevent_initial_call=True)
    def _bw_gold_prune(excluded, why):
        """從排除清單直接拿掉（加回）的批，原因一起拿掉；之後再選進來時記成「人工排除」，不沿用舊的原因。從清單直接勾進來的批
        當下就記成「人工排除」（修正回合 F10：選項的字要寫得出原因）。"""
        keep = {s: (why or {}).get(s, "manual") for s in excluded or []}
        return no_update if keep == (why or {}) else keep

    @app.callback(Output("bw-gold-excluded", "value", allow_duplicate=True),
                  Output("bw-gold-why", "data", allow_duplicate=True),
                  Output("bw-gold-msg", "children", allow_duplicate=True), Output("bw-gold-chart", "selectedData"),
                  Input("bw-gold-box-out", "n_clicks"), Input("bw-gold-box-in", "n_clicks"),
                  Input("bw-gold-filter", "n_clicks"), Input("bw-apply-auto", "n_clicks"),
                  Input("bw-gold-lab-error", "n_clicks"),   # F1（R-27 第 1 點）：接在 bw-apply-auto 後面
                  State("bw-cut-token", "data"), State("bw-gold-chart", "selectedData"), State("bw-gold-excluded", "value"),
                  State("bw-gold-why", "data"), State("bw-reviewed", "data"), State("bw-q1", "data"),
                  prevent_initial_call=True)
    def _bw_gold_edit(_out, _in, _filter, _unstable, _lab, tok, selected, excluded, why, reviewed, q1):
        """排除框選的批、排除框選的批（化驗錯誤）、加回框選的批、依化驗值篩選、排除曲線不平穩的批：只改排除清單，不會替人確認
        （設計 §2.5「按了只是幫忙排除，人確認後才算」）。成功的訊息照一般說明的樣式，錯誤才紅字（AF3 留給 AF4）。框選用過就清掉，
        下一次不會誤用舊的框。重新掛上的按鈕（值 0）不是點擊。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update, no_update, no_update, no_update
        action = ctx.triggered_id
        try:
            out, reasons, text = gold_edit(action, tok, selected, excluded, why, reviewed, q1)
        except (ValueError, CacheMiss) as e:
            return no_update, no_update, html.Span(str(e), className="pg-inline-feedback"), no_update
        return out, reasons, text, (None if action in ("bw-gold-box-out", "bw-gold-box-in", "bw-gold-lab-error") else no_update)

    @app.callback(Output("bw-gold", "data"), Output("bw-gold-confirm-msg", "children"),
                  Input("bw-confirm-quality", "n_clicks"),
                  State("bw-cut-token", "data"), State("bw-gold-excluded", "value"), State("bw-gold-why", "data"),
                  State("bw-review-note", "value"), State("bw-confirm-by", "value"), State("bw-reviewed", "data"),
                  prevent_initial_call=True)
    def _bw_gold_confirm(_, tok, excluded, why, note, by, reviewed):
        """確認合格基準：確認依據與確認人都必填、要先做過這次切批的資料檢查；確認結果（含 time_split 與指紋）存進 bw-gold。
        錯誤才紅字。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update, no_update
        try:
            return confirm_gold(tok, excluded, why, note, by, reviewed), ""
        except (ValueError, CacheMiss) as e:
            return no_update, html.Span(str(e), className="pg-inline-feedback")

    @app.callback(Output("bw-eligible-summary", "children"), Input("bw-gold", "data"), Input("bw-cut-token", "data"),
                  State("bw-q1", "data"))
    def _bw_gold_result(gold, tok, q1=None):
        """確認後的結果（或還沒確認的說明）：建模用與驗證用、驗證期人工排除、共用製程資料的批、段、批數提醒。F1：q1 給規格
        （驗證用而規格外的批被框選排除時提醒）；只當 State——第①關一改，失效鏈把 bw-cut-token 清成 None，照樣觸發這裡。"""
        try:
            items = gold_result(tok, gold, spec_limits(q1))
        except (ValueError, CacheMiss) as e:
            return str(e)
        return html.Div([wb.notice("請留意", text, "warning") if tone == "warning" else
                         html.P(text, style={"margin": "4px 0", **({"color": _OK, "fontWeight": 600} if tone == "ok" else {})})
                         for text, tone in items])

    # ---- 第④關：切批結果（AF3，設計 §2.3） ----
    @app.callback(Output("bw-cut-token", "data"), Output("bw-msg4", "children"),
                  Output("bw-batches", "options"), Output("bw-batches", "value"),
                  Output("bw-ovparam", "options"), Output("bw-ovparam", "value"), Output("bw-cut-table", "children"),
                  Input("bw-cut", "n_clicks"),
                  State("bw-q1", "data"), State("bw-cadence", "value"), State("bw-extent", "value"),
                  State("bw-window", "value"), State("bw-delay", "value"), State("bw-tol", "value"),
                  State("bw-perparam", "value"), State("bw-intervals", "data"), State("bw-params", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("cut"))
    def _bw_cut(_, q1, cadence, extent, window, delay, tol, perparam, intervals, params):
        """「切批」：照第②關的設定與框選、第③關的參數，經 apply_recipe 以化驗切批。可用批全部帶到第⑥關當候選（拿掉
        「基準候選」勾選與前 60% 預選，設計 §2.0）；化驗批沒有「丟棄不完整尾批」，每一筆化驗都列在表裡寫原因。"""
        try:
            if not q1:
                raise ValueError("請先在第①關選資料並按「載入這份資料」")
            settings = dict(cadence=cadence, extent=extent, window=window, delay=delay, tol=tol, perparam=perparam)
            tok = do_lab_cut(q1, settings, intervals, params)
            c = _CUT[tok]
            stops = bo.used_with_stops(lab_source_for(q1), c)  # 九關更新 §3.3（檢視 B2）：照用但含停機的批
        except Exception as e:
            return None, f"無法切批：{e}", [], [], [], None, ""
        opts = [{"label": f"P{i + 1}", "value": i} for i in range(len(c["spans"]))]
        # 切出 0 個可用的批時不打勾，和第④關的守門一樣叫人回第②關（修正回合 F13）
        head = (f"✓ 切出 {len(c['spans'])} 個可用的批，全部帶到第⑥關當候選。" if c["spans"]
                else ZERO_CUT_TEXT.format(mark="⚠ "))
        msg = html.Div([html.P(head, style={"fontWeight": 600}),
                        html.P(rule_text(c, q1["unit_minutes"], q1["unit"]), className="pg-help"),
                        *[html.P(line) for line in bo.counts_lines(c)],
                        *[html.P(line) for line in [bo.used_with_stops_line(stops, c)] if line], *warning_notes(c)])
        # 修正回合 1（第 15 點）：疊圖的參數下拉和第③、⑤、⑦關同一種字（名稱（描述，單位））
        feats = (c.get("recipe") or {}).get("features") or {}
        ovopts = [{"label": bo.param_label(p, feats.get("descriptions") or {}, feats.get("units") or {}), "value": p}
                  for p in c["params"]]
        return tok, msg, opts, [o["value"] for o in opts], ovopts, (c["params"] or [None])[0], cut_table(c, stops)

    @app.callback(Output("bw-overlay", "figure"),
                  Input("bw-ovparam", "value"), Input("bw-trim", "value"), Input("bw-cut-token", "data"),
                  prevent_initial_call=True)
    def _bw_overlay(param, trim, tok):
        if not tok or not param:
            return no_update
        c = _CUT.get(tok)
        if c is None or param not in c["x_columns"]:  # 被擠掉、或參數不在這次切批裡
            return go.Figure()
        try:
            return overlay_figure(tok, param, float(trim or 0))
        except CacheMiss:  # 拿到之後才被擠掉
            return go.Figure()

    @app.callback(Output("bw-job", "data"), Output("bw-poll", "disabled"), Output("bw-chart-stat", "options"),
                  Output("bw-chart-stat", "value"),
                  Input("bw-convert", "n_clicks"),
                  State("bw-cut-token", "data"), State("bw-params", "value"), State("bw-stats", "value"),
                  State("bw-trim", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("bw_convert"))  # G1 §1.1：只鎖按下那一下（背景計算照 bw-prog）
    def _bw_convert(_, tok, params, stats, trim):
        if not tok or not params or not stats:
            return None, True, [], None
        job = start_convert_job(tok, params, stats, float(trim or 0))
        return job, False, [{"label": STAT_ZH.get(s, s), "value": s} for s in stats], stats[0]  # 畫面寫中文（AF4）

    @app.callback(Output("bw-count-note", "children"), Input("bw-cut-token", "data"))
    def _bw_count_note(tok):
        """「筆數」的說明跟著這次切批的批的範圍換（設計 §0.2）；還沒切批或找不到時兩種都寫。"""
        c = _CUT.get(tok) if tok is not None else None
        return count_note((c or {}).get("rule"))

    @app.callback(Output("bw-prog", "children", allow_duplicate=True), Input("bw-convert", "n_clicks"),
                  State("bw-stats", "value"), prevent_initial_call=True)
    def _bw_need_stats(n, stats):
        """一個統計量都沒勾就按「轉換計算」（九關更新 §3.2，檢視 B13：原本畫面一點反應都沒有，人會以為沒按到）。不改
        ``_bw_convert`` 的輸出個數（既有測試照位置解包）；重新掛上的按鈕（值 0）不是點擊。"""
        if not n or stats:
            return no_update
        return html.Span(STATS_NONE, className="pg-inline-feedback")

    @app.callback(Output("bw-chart-params", "options"), Output("bw-chart-params", "value"),
                  Input("bw-job", "data"), State("bw-cut-token", "data"), State("bw-params", "value"),
                  prevent_initial_call=True)
    def _bw_chart_params(job, tok=None, params=None):
        """第⑤關「圖上要看的製程參數」（九關更新 §3.2）：按下「轉換計算」、這次轉換的參數清單一確定（bw-job 一換）就填選項，預設
        前 CHART_MAX 個（＝原本的畫面）；不等背景算完。bw-job 被清掉時由失效鏈清這個下拉，這裡不動。"""
        if job is None:
            return no_update, no_update
        opts = chart_param_options(tok, params)
        return opts, [o["value"] for o in opts[:CHART_MAX]]

    @app.callback(Output("bw-chart-params", "value", allow_duplicate=True),
                  Input("bw-chart-prev", "n_clicks"), Input("bw-chart-next", "n_clicks"),
                  State("bw-chart-params", "value"), State("bw-chart-params", "options"), prevent_initial_call=True)
    def _bw_chart_page(_prev, _next, value, options):
        """「上一組 12 個」「下一組 12 個」（檢視 E9：預設 12 個、上限 12 個時，換一組原本得先刪 12 個再加 12 個）。到頭了不動；
        重新掛上的按鈕（值 0）不是點擊。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update
        step = {"bw-chart-prev": -1, "bw-chart-next": 1}.get(str(ctx.triggered_id))
        out = None if step is None else chart_page(value, options, step)
        return no_update if out is None else out

    @app.callback(Output("bw-prog", "children"), Output("bw-poll", "disabled", allow_duplicate=True),
                  Output("bw-runcharts", "children"),
                  Input("bw-poll", "n_intervals"), Input("bw-chart-stat", "value"),
                  State("bw-job", "data"), State("bw-chart-scale", "value"), State("bw-chart-params", "value"),
                  prevent_initial_call=True)
    def _bw_poll(_n, chart_stat, job, scale="same", params=None):
        j = _JOBS.get(job or -1)
        if not j and job is not None:  # 被擠掉了：停止輪詢並說明，不要一直顯示「計算中」（設計 §2.11）
            return JOB_MISSING, True, no_update
        if not j:
            return no_update, no_update, no_update
        if j.get("error"):
            return f"轉換沒有完成：{j['error']}", True, no_update
        if not j["done"]:
            return f"計算中… {j['progress']}%", False, no_update
        return "✓ 100%", True, run_charts(j, chart_stat or "mean", scale or "same", params)

    @app.callback(Output("bw-runcharts", "children", allow_duplicate=True), Input("bw-chart-scale", "value"),
                  State("bw-chart-stat", "value"), State("bw-job", "data"), Input("bw-chart-params", "value"),
                  prevent_initial_call=True)
    def _bw_chart_scale(scale, chart_stat, job, params=None):
        """切換「同一刻度／各自縮放」（試用回報 R-25 ①）或換「圖上要看的製程參數」（九關更新 §3.2）：只重畫小倍數圖；轉換還沒
        完成時不動。"""
        j = _JOBS.get(job or -1)
        if not j or not j.get("done") or j.get("error"):
            return no_update
        return run_charts(j, chart_stat or "mean", scale or "same", params)

    @app.callback(Output("bw-dqi-out", "children"), Output("bw-reviewed", "data"), Output("bw-auto-summary", "children"),
                  Output("bw-apply-auto", "disabled"),
                  Input("bw-dqi-btn", "n_clicks"), State("bw-cut-token", "data"), State("bw-stats", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("dqi"))
    def _bw_dqi(_, tok, stats):
        """第⑥關的資料檢查（照舊：製程特徵、批長、化驗值界外與卡值；基準與界限只用建模用的批）＋自動平穩檢查改成提示
        （設計 §2.5）。只檢查：不改排除清單、不確認。"""
        try:
            res = data_check(tok, stats)
            hint = [html.P(t, style={"margin": "4px 0"}) for t in unstable_hint(tok, res["reviewed"])]
        except (ValueError, CacheMiss) as e:
            return str(e), None, "", True
        except Exception as e:  # 呈現層：算不出來時寫原因、不炸 server
            return f"資料檢查沒有完成：{e}", None, "", True
        # 自動判斷不適用這種批（被判不平穩的太多）時不給一鍵排除（修正回合 F12）
        rv = res["reviewed"]
        return data_check_view(res), rv, hint, not (rv["unstable"] and rv["auto_applicable"])

    # ---- 第⑦關：挑特徵（AF5a，設計 §2.6）：背景計算＋輪詢（沿用第⑤關的做法） ----
    @app.callback(Output("bw-select", "data"), Output("bw-sel-poll", "disabled"), Output("bw-sel-msg", "children"),
                  Output("bw-sel-prog", "children", allow_duplicate=True), Output("bw-sel-run", "disabled"),
                  Output("bw-sel-rescore", "disabled"), Output("bw-fit-out", "children", allow_duplicate=True),
                  Input("bw-sel-run", "n_clicks"), Input("bw-sel-rescore", "n_clicks"),
                  State("bw-job", "data"), State("bw-cut-token", "data"), State("bw-gold", "data"),
                  State("bw-sel-features", "value"), State("bw-select", "data"), State("bw-sel-start", "data"),
                  prevent_initial_call=True, running=wb.busy_controls("bw_select"))  # 只鎖按下那一下（背景計算照 bw-sel-prog）
    def _bw_sel_start(_run, _rescore, job, tok, gold, chosen, sel, start=None):
        """「計算關係表與成績」（前處理、關係表、系統的五組與推薦）或「重新評分」（勾選的那一組＝專家組；關係表與系統的組沿用；
        ``start``＝這一組從哪一組出發，AF5b）。只用建模用的批（伺服器從第⑥關的確認重算）。錯誤才紅字、不換掉上一次的結果。重新掛上的
        按鈕（值 0）不是點擊。AF5a 修正回合 F5：按下當下狀態列就寫「計算中…」、兩顆鈕停用到算完（_bw_sel_poll 恢復）；上一次還在算時
        （例如連按兩下）只說還在算、不開新的計算——AF5b 起伺服器也記住同一份資料最近一次的計算（150 毫秒內連按兩下時，第二下帶的
        bw-select 還是舊的）。F11：建模區寫下一步（重新評分時「成績改了，請再按「建立模型」」；模型由 bw-select 的失效鏈清掉）。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return (no_update,) * 7
        rescore = ctx.triggered_id == "bw-sel-rescore"
        try:
            running = _SELECT.get(sel) if sel is not None else None
            if running is not None and not running.get("done"):
                raise ValueError(SELECT_BUSY)
            if rescore:
                if sel is None:  # 還沒算過關係表：不能默默改成「全部重算」（勾選框也還是空的）
                    raise ValueError("請先按「計算關係表與成績」，再勾選、重新評分。")
                stok = start_select_job(job, tok, gold, chosen, base=sel, start=start)
            else:
                stok = start_select_job(job, tok, gold)
        except _SelectRunning as e:
            # 連按兩下：這一下帶的 bw-select 還是舊的，伺服器上同一份資料的計算是上一下開的、還在算。dash 對同一個 callback 只採用
            # 最新那次請求的結果，上一下的回應會被丟掉——所以這一下要接手那一次的計算（回它的 token、開輪詢），不能只寫紅字：只寫紅字
            # 時畫面停在舊的成績、紅字也不會清（畫面走查實測）
            st = _SELECT.get(e.tok) or {}
            return (e.tok, False, "", f"計算中… {st.get('progress', 0)}%", True, True,
                    FIT_RESCORED if st.get("kind") == "rescore" else FIT_CANDS if st.get("kind") == "candidates"
                    else FIT_AFTER_TABLE)
        except (ValueError, CacheMiss) as e:
            return (no_update, no_update, html.Span(str(e), className="pg-inline-feedback")) + (no_update,) * 4
        return stok, False, "", "計算中… 0%", True, True, FIT_RESCORED if rescore else FIT_AFTER_TABLE

    @app.callback(Output("bw-sel-prog", "children"), Output("bw-sel-poll", "disabled", allow_duplicate=True),
                  Output("bw-sel-relation", "children"), Output("bw-sel-scores", "children"),
                  Output("bw-sel-features", "options"), Output("bw-sel-features", "value"),
                  Output("bw-sel-run", "disabled", allow_duplicate=True),
                  Output("bw-sel-rescore", "disabled", allow_duplicate=True),
                  Output("bw-sel-msg", "children", allow_duplicate=True),
                  Output("bw-sel-stat", "options"), Output("bw-sel-stat", "value"),
                  Output("bw-sel-group", "options"), Output("bw-sel-group", "value"),
                  Output("bw-sel-from", "options"), Output("bw-sel-from", "value"),
                  Output("bw-fit-out", "children", allow_duplicate=True),
                  Output("bw-sel-start", "data", allow_duplicate=True),
                  Output("bw-sel-cands-msg", "children", allow_duplicate=True),
                  Input("bw-sel-poll", "n_intervals"), State("bw-select", "data"), prevent_initial_call=True)
    def _bw_sel_poll(_n, sel):
        """輪詢第⑦關的背景計算：算的時候寫進度；算完畫關係表與成績。「計算關係表與成績」算完時，勾選框列出全部指標（疑似重複的
        標出來）、預設勾「全部」那一組（整批勾選的統計量下拉、「從哪一組出發」也跟著換）；「重新評分」不動勾選（不能把分析師的勾選蓋回
        全部）。「採用哪一組建模」列出有指標的組，預設見 ``default_group``（AF5b）。沒有成績（批數太少）時建模區改寫 FIT_NO_SCORES
        （不寫「看過成績後」）。找不到（被擠掉）時停止輪詢並說明。算完（或找不到）時兩顆鈕恢復、「還在算」之類的紅字清掉（AF5a 修正
        回合 F5）。F2：「匯入候選清單並評分」算完時，還沒評過專家組就把勾選框與出發點換成「候選清單的全部」（等於自動按了一次「帶入這一組
        的指標」）；已經評過時只換出發點的選項（不然預設落在專家組時按「建立模型」會被當成改過勾選而擋下）。最後一個輸出（候選清單旁的
        訊息）算完、算失敗、找不到時清掉，還在算時不動。"""
        st = _SELECT.get(sel) if sel is not None else None
        if st is None:
            if sel is None:
                return (no_update, True) + (no_update,) * 16
            return (SELECT_MISSING, True) + (no_update,) * 4 + (False, False, "") + (no_update,) * 8 + ("",)
        if not st["done"]:
            return (f"計算中… {st['progress']}%", False) + (no_update,) * 16
        prog: Any = (html.Span(f"沒有算完：{st['error']}", className="pg-inline-feedback") if st["error"]
                     else "✓ 完成（只用建模用的批）")
        fresh = st["kind"] == "table" and st.get("kept") is not None
        stats = stat_options(st) if fresh else no_update
        groups = st.get("groups") or {}
        picked = bool(st.get("groups")) and not st["error"]
        start = groups.get("all") or {}
        scored = [s for s in groups.values() if s is not None and s.get("available")]
        fit_note: Any = FIT_NO_SCORES if picked and not scored else no_update
        # F2：匯入候選清單算完（沒有錯、候選清單的全部有指標）
        cand = st["kind"] == "candidates" and not st["error"] and bool((groups.get("cand_all") or {}).get("features"))
        swap = cand and not (st.get("candidates") or {}).get("kept_checks")
        value: Any = (list(groups["cand_all"]["features"]) if swap
                      else list(start.get("features") or st["kept"]) if fresh else no_update)
        from_value: Any = "cand_all" if swap else (("all" if start.get("features") else None) if fresh else no_update)
        return (prog, True, relation_view(st), scores_view(st), feature_options(st) if fresh else no_update,
                value, False, False, "", stats,
                (stats[0]["value"] if stats else None) if fresh else no_update,
                group_options(st) if picked else no_update, default_group(st) if picked else no_update,
                start_options(st) if fresh or cand else no_update, from_value,
                fit_note, "cand_all" if swap else ("all" if fresh else no_update), "")

    # F2（試點回報 R-30 第 3 點；§3.5 第 20 點）：「匯入候選清單並評分」。不掛 running：bw_select 那一把鎖已經是 _bw_sel_start 的（每一把
    # 恰好一個擁有者，tests/test_ui_common_g1.py），連按由伺服器的 _SELECT_LATEST 擋；請求的執行緒裡只有對名與一次前處理，很快
    @app.callback(Output("bw-select", "data", allow_duplicate=True), Output("bw-sel-poll", "disabled", allow_duplicate=True),
                  Output("bw-sel-cands-msg", "children"), Output("bw-sel-prog", "children", allow_duplicate=True),
                  Output("bw-sel-run", "disabled", allow_duplicate=True),
                  Output("bw-sel-rescore", "disabled", allow_duplicate=True),
                  Output("bw-fit-out", "children", allow_duplicate=True),
                  Input("bw-sel-import", "n_clicks"), State("bw-job", "data"), State("bw-cut-token", "data"),
                  State("bw-gold", "data"), State("bw-sel-cands", "value"), State("bw-select", "data"),
                  prevent_initial_call=True)
    def _bw_sel_import(_n, job, tok, gold, text, sel):
        """匯入候選清單：在清單的指標裡用同一套挑法另外算一次（背景），多「候選清單的…」五組；系統的組、專家組與關係表照留。行為照
        「重新評分」那一支：重新掛上的鈕（值 0）不是點擊；上一次還在算 → SELECT_BUSY；還沒算關係表 → CAND_NO_TABLE；連按兩下時接手
        那一次的計算（那一次是匯入時寫它的 CAND_STARTED 與 FIT_CANDS）；錯誤只在候選清單旁寫紅字、不換掉上一次的結果。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return (no_update,) * 7
        try:
            running = _SELECT.get(sel) if sel is not None else None
            if running is not None and not running.get("done"):
                raise ValueError(SELECT_BUSY)
            if sel is None:
                raise ValueError(CAND_NO_TABLE)
            stok = start_select_job(job, tok, gold, base=sel, candidates=text or "")
        except _SelectRunning as e:
            st = _SELECT.get(e.tok) or {}
            cand = st.get("kind") == "candidates"
            pend = st.get("cand_pending") or {}
            started = (CAND_STARTED.format(k=len(pend.get("names") or []), m=len(pend.get("features") or []))
                       if cand else "")
            return (e.tok, False, started, f"計算中… {st.get('progress', 0)}%", True, True,
                    FIT_CANDS if cand else FIT_RESCORED if st.get("kind") == "rescore" else FIT_AFTER_TABLE)
        except (ValueError, CacheMiss) as e:
            return (no_update, no_update, html.Span(str(e), className="pg-inline-feedback")) + (no_update,) * 4
        pend = (_SELECT.get(stok) or {}).get("cand_pending") or {}
        return (stok, False, CAND_STARTED.format(k=len(pend.get("names") or []), m=len(pend.get("features") or [])),
                "計算中… 0%", True, True, FIT_CANDS)

    @app.callback(Output("bw-sel-features", "value", allow_duplicate=True), Output("bw-sel-start", "data"),
                  Input("bw-sel-from-btn", "n_clicks"), State("bw-sel-from", "value"), State("bw-select", "data"),
                  prevent_initial_call=True)
    def _bw_sel_from(_n, start, sel):
        """「帶入這一組的指標」（設計 §2.6 第 3 點：從任一組出發勾選加入或移除；AF5b）：勾選框換成那一組挑出的指標，記下出發點（之後
        「重新評分」時存進專家組，模型設定記專家從哪一組改了什麼）。只改勾選，要按「重新評分」才算數。重新掛上的按鈕（值 0）不是點擊；
        找不到這次的計算、或那一組沒有指標時不動。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update, no_update
        st = _SELECT.get(sel) if sel is not None else None
        s = ((st or {}).get("groups") or {}).get(start) if start in START_GROUPS else None
        if not s or not s.get("features"):
            return no_update, no_update
        return list(s["features"]), start

    @app.callback(Output("bw-sel-features", "value", allow_duplicate=True),
                  Input("bw-sel-all", "n_clicks"), Input("bw-sel-none", "n_clicks"), Input("bw-sel-add", "n_clicks"),
                  Input("bw-sel-drop", "n_clicks"), State("bw-sel-stat", "value"), State("bw-sel-features", "value"),
                  State("bw-sel-features", "options"), prevent_initial_call=True)
    def _bw_sel_bulk(_all, _none, _add, _drop, stat, value, options):
        """整批勾選（AF5a 修正回合 F13）：全選、全不選、勾選或取消某一種統計量的全部指標。只改勾選，要按「重新評分」才算數。
        重新掛上的按鈕（值 0）不是點擊；沒選統計量時「勾選／取消這種統計量」不動。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update
        action = {"bw-sel-all": "all", "bw-sel-none": "none", "bw-sel-add": "add", "bw-sel-drop": "drop"}.get(
            str(ctx.triggered_id))
        if action is None or (action in ("add", "drop") and not stat):
            return no_update
        return bulk_choice(action, stat, value, options)

    @app.callback(Output("bw-sel-dirty", "children"), Input("bw-sel-features", "value"), Input("bw-model", "data"),
                  prevent_initial_call=True)
    def _bw_sel_dirty(chosen, model):
        """建好模型之後又改勾選（AF5a 修正回合 F14）：模型用的是評分時那一組，改勾選不會改模型——要說，免得以為模型跟著換了。
        先後不算改變；沒有模型時不提示（按「建立模型」時另有 SELECT_DIRTY）。AF5b：模型是用系統的一組（全部、PCA 代表參數、逐步
        迴歸）建的時，勾選框本來就和模型無關，不提示。改選「採用哪一組建模」的提示在 ``_bw_sel_group_dirty``（各自一個元件）。"""
        hit = _MODELS.get(model) if model is not None else None
        if hit is None or not is_lab_model(model):
            return ""
        fsel = (_MODEL_META.get(model) or {}).get("feature_select") or {}
        adopted = fsel.get("adopted")
        # 模型是用勾選框那一組建的：專家組，或還沒評過專家組時的「全部」（勾選框預設就是它）；匯入過候選清單時勾選框已換成清單的指標，
        # 不算（F2，審查 B 第 2 輪建議修 1）
        from_checklist = adopted == "expert" or (adopted == "all" and (fsel.get("groups") or {}).get("expert") is None
                                                 and not fsel.get("candidates"))
        if fsel and not from_checklist:
            return ""
        return "" if {str(c) for c in chosen or []} == {str(c) for c in hit[1]} else SELECT_MODEL_DIFF

    @app.callback(Output("bw-sel-group-dirty", "children"), Input("bw-sel-group", "value"), Input("bw-model", "data"),
                  prevent_initial_call=True)
    def _bw_sel_group_dirty(group, model):
        """建好模型之後又改選「採用哪一組建模」（AF5b 修正回合 F8）：模型不會跟著換——和模型記的 ``adopted`` 不同就提示
        SELECT_GROUP_DIFF，選回原組就消失；沒有模型時不提示。修正回合 2 第 5 點（畫面複驗）：寫在選項正下方自己的元件
        （bw-sel-group-dirty），和勾選那條（bw-sel-dirty）各自出現、各自消失，不互相蓋掉。``bw-sel-group`` 的值與意義不變（AF6）。"""
        hit = _MODELS.get(model) if model is not None else None
        if hit is None or not is_lab_model(model):
            return ""
        adopted = ((_MODEL_META.get(model) or {}).get("feature_select") or {}).get("adopted")
        if adopted and group is not None and group != adopted:
            return SELECT_GROUP_DIFF.format(name=GROUP_NAMES.get(adopted, adopted))
        return ""

    @app.callback(Output("bw-sel-count", "children"), Input("bw-sel-features", "value"),
                  State("bw-sel-features", "options"), prevent_initial_call=True)
    def _bw_sel_count(chosen, options):
        """專家勾選清單上方「目前勾了 N 個指標（M 個參數）」（九關更新 §3.1，D9）。"""
        return selection_count(chosen, options)

    # ---- 第⑦關：一對一看（九關更新 §3.1）：選項另開小 callback 填，不往 _bw_sel_poll 加輸出；三個元件與輸出區只當失效鏈的輸出 ----
    @app.callback(Output("bw-pair-param", "options"), Output("bw-pair-param", "value"), Output("bw-pair-mode", "value"),
                  Output("bw-pair-mode", "style"),
                  Input("bw-sel-stat", "options"), Input("bw-select", "data"), State("bw-cut-token", "data"),
                  prevent_initial_call=True)
    def _bw_pair_options(_signal, sel, cut=None):
        """「製程參數」下拉的選項與預設（＝關係表第一列的參數；統計量由 _bw_pair_stats 接著填成那一列的統計量，圖直接出來）。輸入不拿
        整張關係表：``bw-sel-stat`` 的選項只在算完新的關係表時換（_bw_sel_poll 的 fresh 分支）、``bw-select`` 是編號。「重新評分」
        （bw-select 換成 kind＝rescore 的那一次）什麼都不動——不重設選好的指標；按「計算關係表與成績」開始算時清掉（舊的關係表不再
        適用），算完再填。兩段以上而且判得出前後半（``pair_by_segment``：關係表的 within 與 available）才顯示「扣掉各段平均後／原值」，
        預設扣掉各段平均後。"""
        st = _SELECT.get(sel) if sel is not None else None
        if st is not None and st.get("kind") in ("rescore", "candidates"):   # F2：匯入也不重設「一對一看」
            return (no_update,) * 4
        if st is None or not st.get("done") or st.get("relation") is None:
            return [], None, "demeaned", PAIR_HIDDEN
        opts = pair_param_options(st, _pair_units(cut))
        # 修正回合 1（V1-S1）：判不出前後半時不顯示切換（關係表只列全期等級相關，圖一律畫原值）
        return (opts, opts[0]["value"] if opts else None, "demeaned",
                PAIR_SHOWN if pair_by_segment(st["relation"]) else PAIR_HIDDEN)

    @app.callback(Output("bw-pair-stat", "options"), Output("bw-pair-stat", "value"),
                  Input("bw-pair-param", "value"), State("bw-select", "data"), prevent_initial_call=True)
    def _bw_pair_stats(param, sel):
        """「統計量」下拉：只列這個參數在關係表裡有的統計量，換參數時預設成它排最前面的那一種。"""
        st = _SELECT.get(sel) if sel is not None else None
        opts = pair_stat_options(st, param) if st is not None and param else []
        return opts, (opts[0]["value"] if opts else None)

    @app.callback(Output("bw-pair-out", "children"),
                  Input("bw-pair-param", "value"), Input("bw-pair-stat", "value"), Input("bw-pair-mode", "value"),
                  State("bw-select", "data"), State("bw-job", "data"), State("bw-cut-token", "data"), State("bw-gold", "data"),
                  prevent_initial_call=True)
    def _bw_pair_view(param, stat, mode, sel, job, tok, gold):
        """畫「一對一看」：只用建模用的批（``pair_data``）。還沒算、快取被擠掉、第⑤⑥關改過時寫既有的白話、不畫、不丟例外。"""
        try:
            return pair_view(pair_data(sel, param, stat, job, tok, gold), mode)
        except (ValueError, CacheMiss) as e:
            return html.Div(str(e), className="pg-help", role="status")

    @app.callback(Output("bw-model", "data"), Output("bw-fit-out", "children"),
                  Input("bw-fit", "n_clicks"),
                  State("bw-job", "data"), State("bw-cut-token", "data"), State("bw-batches", "value"),
                  State("bw-stable", "value"), State("bw-qualified", "value"), State("bw-review-note", "value"),
                  State("bw-gold", "data"), State("bw-select", "data"), State("bw-sel-features", "value"),
                  State("bw-sel-group", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("fit") + [
                      (Output('bw-fit-pending', 'children'), '正在建立模型，請稍候…', ''),
                      (Output('bw-fit', 'children'), '建模中…', '建立模型'),
                  ])
    def _bw_fit(_, job, tok, golden, stable, qualified, note, gold=None, sel=None, chosen=None, group=None):
        """⑦ 建模。以化驗切批時只用第⑥關確認的、分割點以前的 Gold 批（AF4，``gold``＝bw-gold 的確認結果），而且只用第⑦關採用的那一組
        指標（AF5a 最後評分的那一組；AF5b：``group``＝「採用哪一組建模」選的組，``sel``＝bw-select、``chosen``＝目前的勾選；
        ``adopted_features`` 核對）。固定時長切批（只剩測試會走到）照舊用第⑤關的全部特徵。"""
        try:
            c = _CUT.get(tok) if tok is not None else None
            features, summary = (adopted_features(sel, chosen, job, tok, gold, group) if (c or {}).get("cut_kind") == "lab"
                                 else (None, None))  # 摘要建模前就取好（修正回合 F7）
            spec = (summary or {}).get("model")   # F2：採用成分迴歸、係數縮小時第⑦關挑到的值（伺服器的狀態，不收瀏覽器送的）
            mtok = fit_from_job(job, tok, golden or [], stable_batches=stable, qualified_batches=qualified,
                                review_note=note or "", gold=gold, features=features, model=spec)
            if summary is not None:
                _MODEL_META[mtok]["feature_select"] = summary
            m, feat_cols, _gx, _gy = _MODELS[mtok]
            lab = is_lab_model(mtok)
            # 修正回合 F7：批數照 AF4 的新行為寫；AF5a：模型種類寫白話（技術名稱放在工程細節）
            used = f"建模用 {m.n_golden_} 批" + ("（分割點以前、確認過的合格基準）" if lab else "")
            unavailable = (f"⚠ 建模用的批不到 {DEFAULT.cv_plus_min_obs} 批，算不出可信範圍：只有預測值，沒有可信範圍。"
                           if m.n_golden_ < DEFAULT.cv_plus_min_obs
                           else "⚠ 算不出可信範圍（建模用的批分不出足夠的折）：只有預測值，沒有可信範圍。")
            if lab:  # AF6（W3b §3.5 第 3 點；設計 §2.7 K6）：依時間分塊，不寫 K 折 CV+ 的理論底線（時間相依時不成立）
                band = LAB_BAND_TEXT.format(k=m.cv_.n_folds_effective_) if m.cv_.available else unavailable
            else:
                # 最壞覆蓋依建模批數與折數算（AF1，Theorem 4）；無條件捨去，底線不往上進位；
                # 批數不能被折數整除時是近似 → 寫「約」並明講真正的底線可能更低（統計驗證者推得 K=5、
                # n<49 時最多高估約 9 個百分點，NOT VERIFIED；不寫「偏高」，免得被讀成覆蓋更高）；
                # 理論值的前提（可交換）一併寫出
                band = ((f"✓ 可信帶：CV+（誠實最壞覆蓋{'約' if m.cv_.coverage_floor_is_approx else ''} "
                         f"≥{int(np.floor(m.cv_.coverage_floor * 100 + 1e-9))}%，依建模批數與折數計算"
                         + ("；批數不能被折數整除，這是近似值，批數少時真正的底線可能更低"
                            if m.cv_.coverage_floor_is_approx else "")
                         + "）（批與批可交換時的理論值；前後批相關或製程有變化時，實際可能更低）")
                        if m.cv_.available
                        # AF5a：白話（原本「golden 批的有效 Y 不足 CV+ 門檻——Ŷ 無可信帶，僅點預測」）
                        else unavailable)
            info = [html.Div(f"✓ 模型建立完成：{len(feat_cols)} 個指標、{used}。模型種類："
                             f"{model_kind_text(m.mapping_kind, spec)}。", style={"color": _OK}),
                    html.Div(band, style={"color": "#0f172a" if m.cv_.available else "#b45309"})]
            if m.reduced_ and lab:  # P2-B1 修正回合 1 R3：三項檢查各在哪裡看，照新算法寫（lab_reduced_note）
                info.append(html.Div(lab_reduced_note(m), style={"color": "#b45309"}))
            elif m.reduced_:  # 修正回合 F7：白話（原本「X* 高維小 n：已預投影…」）；固定時長那支照舊
                info.append(html.Div(f"⚠ 每批特徵 {len(feat_cols)} 欄、建模用只有 {m.n_golden_} 批（批數相對特徵太少）：檢查新批有沒有"
                                     f"超出建模範圍時，先把特徵壓成 {m.r_} 個綜合方向再算，所以看不出是哪個參數把那一批推出範圍"
                                     + ("；壓成這幾個方向仍留不住大部分的變化，這項檢查的可信度下降，建議增加建模用的批"
                                        if m.degraded_ else "") + "。",
                            style={"color": "#b45309"}))
            # P2-B1（施工圖 §3.7 第 4 點）：兩項距離檢查改讀模型的 spe_space_／t2_space_（新模型的 mspc_.spe_lim_ 不是判的界限，審查 B
            # 必修 1）；以化驗切批時用 LAB 的標題、主畫面不出現 SPE、T²、第⑨關（AF6 F13）；固定時長的舊路照舊 SPE_ZERO_*
            labels = _fit_row_labels(mtok, tok)
            info.extend(spe_check_notes(m, labels, lab=lab))
            info.extend(t2_check_notes(m, labels, lab=lab))
            # AF5a：以化驗切批的模型不叫人「前往測試區間」（固定時長的舊路照舊）；AF6：下一步是到第⑧關驗證（LAB_FIT_DONE）。沒有
            # 成績時不寫「上面的成績…」（修正回合 F11）
            scored = bool(summary and summary["scores"].get("available"))
            info.append(html.P(LAB_FIT_DONE + (LAB_FIT_SCORED if scored else LAB_FIT_UNSCORED) if lab
                               else '建模已完成，請按下方「前往測試區間 →」。', className='pg-help'))
            tech = [html.Summary("工程細節"),
                    html.P(f"模型：{model_kind_tech(m.mapping_kind, spec)}；"
                           + ("用第⑦關決定的值，和第⑦關評分時同一種。" if spec else
                              "照建模用的批數與指標數選" + ("，和第⑦關評分時同一種。" if lab else "。")))]
            if lab and m.cv_.available:
                tech.append(html.P(LAB_BAND_TECH.format(k=m.cv_.n_folds_effective_)))
            if lab:  # 兩項距離檢查的白話、計算方法版本、留出測試的值最大的那一批（fit_tech_lines；固定時長的舊路照舊不寫）
                tech.extend(fit_tech_lines(m, labels))
            info.append(html.Details(tech, className="pg-optional-tools pg-help"))
            return mtok, html.Div(info)
        except Exception as e:
            failed = wb.notice("建模未完成", str(e), "warning")
            if str(e) == FIT_TUNED_FAILED and e.__cause__ is not None:   # F2：主畫面照舊白話，原始錯誤只放工程細節
                return None, html.Div([failed, html.Details(
                    [html.Summary("工程細節"), html.P(f"建模時的錯誤：{type(e.__cause__).__name__}: {e.__cause__}")],
                    className="pg-optional-tools pg-help")])
            return None, failed

    # ---- 第⑧關：依時間驗證、第⑨關：查看結果並保存模型（AF6，設計 §2.7、§2.8；W3b §3.6、§3.7） ----
    @app.callback(Output("bw-score-token", "data"), Output("bw-val-out", "children"),
                  Input("bw-val-run", "n_clicks"),
                  State("bw-model", "data"), State("bw-cut-token", "data"), State("bw-job", "data"), State("bw-gold", "data"),
                  State(*wb.CURRENT_USER),
                  prevent_initial_call=True, running=wb.busy_controls("score") + [
                      (Output("bw-val-run", "children"), "驗證中…", "驗證（用驗證用的批考一次）")])
    def _bw_validate(_, model, tok, job, gold, user):
        """「驗證」：用第⑥關分割點以後的驗證用的批考一次第⑦關的模型（validate_lab_model；驗證紀錄的資料夾用呼叫當下的
        VAL_LOG_DIR）。重新掛上的按鈕（值 0）不是點擊。錯誤（ValueError、CacheMiss）→ token 清成 None（免得存到舊的驗證結果）、
        紅字寫原因。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update, no_update
        try:
            stok, res = validate_lab_model(model, tok, job, gold, by=user or "")
            return stok, validation_view(res, validation_record(res, res["_history"]))
        except (ValueError, CacheMiss) as e:
            return None, html.Span(str(e), className="pg-inline-feedback")

    @app.callback(Output("bw-score-summary", "children"), Output("bw-scoregraph", "figure"), Input("bw-score-token", "data"))
    def _bw_result_view(stok):
        """第⑨關的三張卡與化驗值走勢。找不到（含被擠掉）要說「找不到這次驗證」，不是「還沒驗證」：用 [] 取，不用 .get。"""
        if stok is None:
            return RESULT_PROMPT, go.Figure()
        try:
            res = _SCORES[stok]
        except CacheMiss:
            return SCORE_MISSING, go.Figure()
        if res.get("kind") != "lab_validation":
            return RESULT_PROMPT, go.Figure()
        return lab_result_cards(res, validation_record(res, res["_history"])), lab_validation_figure(res)

    @app.callback(Output("bw-analysis-name", "value"), Output("bw-name-auto", "data"),
                  Input("bw-score-token", "data"), Input("bw-line", "value"), Input("bw-product", "value"),
                  Input("bw-part", "value"), State("bw-analysis-name", "value"), State("bw-name-auto", "data"),
                  prevent_initial_call=True)
    def _bw_model_name(stok, line, product, part, name, auto):
        """預設模型名稱（W3b §1.3 第 8 點）：有這次驗證、三個標籤合法時，名稱是空的或還是上一次自動帶入的 → 換成預設名稱（自己改過
        的不蓋掉；照 _bw_line_default）。找不到驗證（含被擠掉）或其他情況不動。"""
        if stok is None:
            return no_update, no_update
        try:
            res = _SCORES[stok]
        except CacheMiss:
            return no_update, no_update
        if res.get("kind") != "lab_validation" or not labels_ok(line, product, part):
            return no_update, no_update
        if (name or "").strip() and name != auto:
            return no_update, no_update
        new = default_model_name(line, product, part, res["item"], res["train_span_local"])
        return new, new

    @app.callback(Output("bw-detail", "children"),
                  Input("bw-scoregraph", "clickData"), Input("bw-inspect", "value"), State("bw-score-token", "data"),
                  prevent_initial_call=True)
    def _bw_detail(click, selected, stok):
        res = _SCORES.get(stok) if stok is not None else None
        if res is None:
            return ""
        if res.get("kind") == "lab_validation":  # AF6（W3b §3.7）：第⑧關驗證的結果——點化驗值走勢圖的一點、或下拉選一批
            if ctx.triggered_id == "bw-scoregraph" and click:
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
            if not 0 <= i < len(res["sample_ids"]):
                return ""
            return _card([html.Div(f"{res['sample_local'][i]} 那一批的細節", style={"fontWeight": 500, "marginBottom": "6px"}),
                          lab_batch_detail(res, i)])
        if ctx.triggered_id == "bw-scoregraph" and click:
            i = int(click["points"][0]["x"]) - 1
        elif selected is not None:
            i = int(selected)
        else:
            return ""
        if not 0 <= i < len(res["batches"]):
            return ""
        b = res["batches"][i]
        s = res["summary"]
        y_obs = res["y"][i] if i < len(res.get("y", [])) else None
        band = (f"[{b['band_lo']:.3f}, {b['band_hi']:.3f}]" if b["band_lo"] is not None else "—（無帶）")
        try:
            g2 = attribute_batch(res["_model_tok"], res["_xstar"][i])["g2"]  # G2 敏感度歸因（Y 事件）
        except CacheMiss:  # 評分還在、模型已被擠掉：這一列寫原因，其他照列
            g2 = None
        g2_cause = (MODEL_MISSING if g2 is None else f"{g2['top_param']}（推動 Ŷ {g2['delta_yhat']:+.3f}）"
                    if g2["reliable"] else "⚠ X* 離域，Ŷ 敏感度歸因不可信")
        # G3 正式 AD（leverage + 宣告 Ŷ 範圍，取代 T²/SPE 代理；ad_ 無則 None）
        if b.get("g3_ad_alarm") is None:
            g3_cause = "—（AD 未建：golden Y 範圍退化）"
        elif b["g3_ad_alarm"]:
            g3_cause = f"⚠ {b['g3_ad_top']}（{b['g3_ad_reason']}；leverage {_lev_text(b['leverage'])}）"
        else:
            g3_cause = f"域內未觸發（leverage {_lev_text(b['leverage'])}，Ŷ 在範圍）"
        # P2-B1（施工圖 §3.7 第 6 點）：關係檢查不適用時寫原因（不印 nan／inf）；leverage 不適用時寫「不適用」；新算法的「X 參數
        # 範圍」只算有效的檢查
        spe_cell = (f"不適用：{s.get('spe_note') or ''}" if b.get("spe_available") is False
                    else f"{b['spe']:.2f} / {s['spe_lim']:.2f}" + ("　⚠ 超限" if b["spe_over"] else ""))
        x_title = ("X 參數範圍（只算有效的檢查）" if s.get("algorithm", "batch-avm-v1") != "batch-avm-v1"
                   else "X 參數範圍（T²/SPE）")
        rows = [("時間", res["batch_start_times"][i][:16]),
                ("Ŷ（虛擬量測）", f"{b['yhat']:.3f}　可信帶 {band}"),
                ("實際 Y", f"{y_obs:.3f}" if y_obs is not None and np.isfinite(y_obs) else "未量測"),
                ("T² / 限", f"{b['t2']:.2f} / {s['t2_lim']:.2f}" + ("　⚠ 超限" if b["t2_over"] else "")),
                ("SPE / 限", spe_cell),
                ("GSI", f"{b['gsi']:.2f}"),
                (x_title, "域內；預測仍須對照下列適用域及可信帶" if b["yhat_reliable"] else "超出建模範圍，先確認預測是否可採信"),
                ("G2 哪個參數推動 Ŷ", g2_cause),
                ("G3 哪個參數推出域", g3_cause)]
        return _card([html.Div(f"批 P{i + 1} 細節", style={"fontWeight": 500, "marginBottom": "6px"}),
                      html.Table([html.Tr([html.Td(k, style={"color": "#51607a", "padding": "2px 10px 2px 0"}),
                                           html.Td(v)]) for k, v in rows], style={"fontSize": "13px"})])

    # AF6（W3b §1.3 第 4 點、§3.8）：「返回基準選取」鈕拿掉——新流程的驗證批由分割點定好，不需要回頭減批；在看過驗證成績的地方放
    # 一顆「回去改合格基準」等於鼓勵看著驗證成績調設定（設計 §2.7「只考一次」）。頁尾「上一步」照舊
    @app.callback(Output("bw-step", "data"), Output("bw-navmsg", "children"),
                  Input("bw-next", "n_clicks"), Input("bw-prev", "n_clicks"),
                  State("bw-step", "data"), State("bw-q1", "data"), State("bw-machine", "data"),
                  State("bw-params", "value"), State("bw-cut-token", "data"), State("bw-job", "data"),
                  State("bw-model", "data"), State("bw-score-token", "data"),
                  State("bw-stable", "value"), State("bw-qualified", "value"), State("bw-review-note", "value"),
                  State("bw-reviewed", "data"), State('bw-batches', 'value'),
                  State("bw-line", "value"), State("bw-product", "value"), State("bw-part", "value"),
                  State("bw-draft", "data"), State("bw-gold", "data"),
                  prevent_initial_call=True)
    def _bw_nav(_n, _p, step, q1, machine, params, cut, job, model, score, stable, qualified, note, reviewed, selected,
                line, product, part, draft_state, gold=None):
        if ctx.triggered_id == "bw-prev":
            return max(1, (step or 1) - 1), ""
        if (step or 1) >= 9:  # AF6 修正回合 F12：第⑨關的「下一步」就是「保存模型」，訊息由 _batch_finish 寫進 bw-navmsg，這裡不能清掉
            return no_update, no_update
        j = _JOBS.get(job or -1)
        c = _CUT.get(cut) if cut is not None else None
        if (step or 1) in (5, 6) and cut is not None and c is None:  # 切批被擠掉：直接說，不要叫人去確認穩態（F7）
            return step, CUT_MISSING
        drafted = draft_state or {}
        # AF4（設計 §2.5）：第⑥關＝確認了合格基準（Gold），而且確認的是目前這次切批（改了排除、依據或重做資料檢查，bw-gold 就被
        # 清掉；確認人欄之後再變不算，修正回合 F4）。舊的「穩態 ∩ 品質合格」兩次勾選拿掉了（stable、qualified、note、reviewed、
        # selected 不再用）。
        confirmed = bool(gold) and c is not None and (gold or {}).get("cut") == cut
        flags = {"loaded": bool(q1 and q1.get("name")), "labels": labels_ok(line, product, part),
                 "overview": bool(drafted.get("ok")) and bool(q1) and drafted.get("name") == (q1 or {}).get("name"),
                 "machine": bool(machine), "params": bool(params), "cut": c is not None,
                 "cut_batches": c is not None and len(c["spans"]) > 0,
                 "converted": bool(j and j.get("done") and not j.get("error")),
                 # AF6：第⑧關要有對上這個模型的驗證（W3b §3.8）
                 "quality_reviewed": confirmed, "model": model in _MODELS, "scored": _scored(score, model)}
        return guard_next(step or 1, flags)

    @app.callback([Output(f"bwp{i}", "style") for i in range(1, 10)] + [Output("bw-stepbar", "children"),
                  Output("bw-step-help", "children"), Output("bw-prev", "disabled"), Output("bw-next", "disabled"),
                  Output("bw-next", "children"), Output("bw-next-hint", "children")],
                  Input("bw-step", "data"), Input('bw-model', 'data'), Input('bw-score-token', 'data'),
                  State("bw-select", "data"))
    def _bw_panels(step, model, score=None, sel=None):
        step = step or 1
        styles = [{"display": "block"} if i == step else {"display": "none"} for i in range(1, 10)]
        bar = [html.Li([html.Span("✓" if i < step else str(i), className="pg-step-dot"), t[2:]],
                       className="current" if i == step else "done" if i < step else "",
                       **{"aria-current": "step" if i == step else "false"}) for i, t in enumerate(_STEP_TITLES, 1)]
        ready = model in _MODELS
        scored = _scored(score, model)
        lab = is_lab_model(model)
        # AF5a：以化驗切批的模型下一步的鈕不寫「前往測試區間」（固定時長的舊路照舊）；AF6：第 9 步的鈕寫「保存模型」
        label = (('下一步 →' if lab else '前往測試區間 →') if step == 7 and ready
                 else (('保存模型' if lab else '保存分析並完成') if step == 9 else '下一步 →'))
        # 修正回合 F11：已經算過關係表與成績（例如重新評分把模型清掉了）就不再叫人按「計算關係表與成績」
        first = '請先按「計算關係表與成績」看過成績，再按「建立模型」' if sel is None else '看過成績後，請按「建立模型」'
        st_sel = _SELECT.get(sel) if sel is not None else None
        if st_sel and st_sel.get("done") and st_sel.get("groups") and not any(
                s is not None and s.get("available") for s in st_sel["groups"].values()):
            first = '這次算不出成績（建模用的批太少），可以直接按「建立模型」'  # AF5a 留下的小字：沒有成績時不寫「看過成績後」
        if step == 7 and not ready:
            hint = f'{first}，完成後即可繼續。'
        elif step == 8 and not scored:  # AF6：第⑧關沒有對上這個模型的驗證時「下一步」停用
            hint = '請先按「驗證」，看過結論再按「下一步」。'
        else:
            hint = f'步驟 {step} / 9'
        blocked = (step == 9 and not scored) or (step == 7 and not ready) or (step == 8 and not scored)
        return (*styles, bar, _STEP_HELP[step - 1], step == 1, blocked, label, hint)

    @app.callback(Output("bw-inspect", "options"), Output("bw-inspect", "value"), Input("bw-score-token", "data"))
    def _inspection_choices(stok):
        res = _SCORES.get(stok) if stok is not None else None
        if res is None:
            return [], None
        if res.get("kind") == "lab_validation":  # AF6（W3b §3.7）：當地取樣時間與化驗值；要確認的批標出來，預設選第一個
            show = res["holdout"]["verdict"]["show_prediction"]
            need = [bool(x or (show and yo)) for x, yo in zip(res["x_out"], res["y_out"])]
            options = [{"label": f"{t}｜化驗值 {v:g}" + ("｜需要確認" if n else ""), "value": i}
                       for i, (t, v, n) in enumerate(zip(res["sample_local"], res["y"], need))]
            return options, (next((i for i, n in enumerate(need) if n), 0) if options else None)
        batches = res["batches"]
        options = [{"label": f"P{i + 1} · " + ("需要確認" if b.get("anomaly") or b.get("g3_ad_alarm") else "查看證據"), "value": i}
                   for i, b in enumerate(batches)]
        first = next((i for i, b in enumerate(batches) if b.get("anomaly") or b.get("g3_ad_alarm")), 0)
        return options, first if options else None

    @app.callback(Output("bw-navmsg", "children", allow_duplicate=True),
                  [Input(id, "data") for id in ("bw-q1", "bw-cut-token", "bw-job", "bw-reviewed", "bw-model", "bw-score-token")],
                  prevent_initial_call=True)
    def _clear_navigation_message(*_):
        return ""

    # Each stage only invalidates downstream outputs: a DAG, never a callback cycle.
    def invalidate_stage(inputs, outputs):
        @app.callback([Output(id, prop, allow_duplicate=True) for id, prop, _ in outputs],
                      [Input(id, prop) for id, prop in inputs], prevent_initial_call=True)
        def clear_stage(*values):
            return tuple(value() if callable(value) else value for _, _, value in outputs)

    # AF3：第①關的資料來源、機台、化驗項目一改就要重新載入；第②關的切批設定與框選、第③關的參數一改就要重新切批。
    # 線別、產品別、料號別只是名稱，不在這裡（改了不重切）。
    # AF4（AF3 留給 AF4）：換資料來源、機台或化驗項目時，舊的「已載入：…」一起清掉（畫面不能還寫著已載入上一份）
    invalidate_stage([(id, "value") for id in ("bw-dataset", "bw-machine-radio", "bw-item")],
                     [("bw-q1", "data", None), ("bw-msg1", "children", "")])
    invalidate_stage([("bw-q1", "data"), ("bw-machine", "data"), ("bw-params", "value"), ("bw-intervals", "data"),
                      *[(id, "value") for id in ("bw-cadence", "bw-extent", "bw-window", "bw-delay", "bw-tol", "bw-perparam")]],
                     [("bw-cut-token", "data", None), ("bw-overlay", "figure", go.Figure),
                      ("bw-msg4", "children", "請按「切批」。"), ("bw-cut-table", "children", "")])  # 第一次進來也寫這句（F15）
    invalidate_stage([("bw-cut-token", "data"), ("bw-trim", "value"), ("bw-stats", "value")],
                     [("bw-job", "data", None), ("bw-runcharts", "children", ""),
                      ("bw-prog", "children", "請按「轉換計算」。"),
                      # 九關更新 §3.2：「圖上要看的製程參數」跟著轉換結果一起清（留著就是選上一次轉換的參數）
                      ("bw-chart-params", "options", []), ("bw-chart-params", "value", None)])
    invalidate_stage([("bw-job", "data"), ("bw-batches", "value")],
                     [("bw-reviewed", "data", None), ("bw-dqi-out", "children", "請按「檢查資料」。"),
                      ("bw-auto-summary", "children", ""), ("bw-apply-auto", "disabled", True)])
    # AF4（設計 §2.5）：確認合格基準之後再改排除、確認依據或重做資料檢查，確認就失效（不能拿舊的確認去建模）；確認一改，模型就
    # 要重建。確認人欄不在這裡（修正回合 F4，主代理擇定）：它照頁首的目前使用者帶入，閒置 30 分鐘時頁首清空、這一欄跟著清空，
    # 在這裡就會默默清掉已確認的合格基準與模型；確認結果本身已記下確認人（確認當下仍必填，confirm_gold）
    # F1（R-27 第 1 點）：「排除框選的批（化驗錯誤）」可以只改已排除那幾批的原因、排除清單的值不變——原因改了，舊的確認結果記的就是
    # 舊原因，所以 bw-gold-why 也在這裡（不靠 Dash 對「值相同」會不會觸發下游）
    invalidate_stage([("bw-gold-excluded", "value"), ("bw-gold-why", "data"), ("bw-review-note", "value"),
                      ("bw-reviewed", "data")],
                     [("bw-gold", "data", None), ("bw-gold-confirm-msg", "children", "")])
    # AF5a（設計 §2.6）：第⑦關的關係表與成績只對這一次確認的建模用的批成立——確認一改（或清掉），關係表、成績、勾選一起清掉，
    # 模型也清掉；重新算成績（bw-select 換了）時模型也清掉：模型要用看過成績的那一組重建（第⑤關重新轉換會經資料檢查清掉確認）
    # 修正回合 F5：算到一半確認被改時，停用的兩顆鈕也要恢復（輪詢停了，不會再替它們恢復）。F11：建模區的字由 _bw_sel_start 寫
    # （重新評分時「成績改了…」），bw-select 的失效鏈只清模型，不然會把那句蓋回 FIT_PROMPT
    invalidate_stage([("bw-gold", "data")],
                     [("bw-model", "data", None), ("bw-fit-out", "children", FIT_PROMPT), ("bw-select", "data", None),
                      ("bw-sel-poll", "disabled", True), ("bw-sel-prog", "children", SELECT_PROMPT),
                      ("bw-sel-msg", "children", ""), ("bw-sel-relation", "children", ""),
                      ("bw-sel-cands-msg", "children", ""),   # F2：框裡的字（bw-sel-cands）不清，重新計算後可以直接再匯入
                      ("bw-sel-scores", "children", ""), ("bw-sel-features", "options", []),
                      ("bw-sel-features", "value", []), ("bw-sel-run", "disabled", False),
                      ("bw-sel-rescore", "disabled", False), ("bw-sel-stat", "options", []),
                      ("bw-sel-stat", "value", None), ("bw-sel-group", "options", []), ("bw-sel-group", "value", None),
                      ("bw-sel-from", "options", []), ("bw-sel-from", "value", None), ("bw-sel-start", "data", None),
                      # 九關更新 §3.1：一對一看的兩個下拉、切換與輸出區（留著就是畫舊的批）
                      ("bw-pair-param", "options", []), ("bw-pair-param", "value", None), ("bw-pair-stat", "options", []),
                      ("bw-pair-stat", "value", None), ("bw-pair-mode", "value", "demeaned"),
                      ("bw-pair-mode", "style", PAIR_HIDDEN), ("bw-pair-out", "children", PAIR_PROMPT)])
    invalidate_stage([("bw-select", "data")], [("bw-model", "data", None)])
    # AF6（W3b §3.8）：模型一換，第⑧關的驗證結果與第⑨關的畫面就清掉（測試區間的設定拿掉了）。看過驗證成績後改設定的紀錄在
    # 伺服器上（W3b §4.6），不在任何失效鏈裡
    invalidate_stage([("bw-model", "data")],
                     [("bw-score-token", "data", None), ("bw-score-summary", "children", RESULT_PROMPT),
                      ("bw-scoregraph", "figure", go.Figure), ("bw-detail", "children", ""),
                      ("bw-val-out", "children", VALIDATE_PROMPT), ("bw-finish-message", "children", "")])
    # 九關更新修正回合 1（V2-S1）：「存過沒有」記在那一次驗證結果上——回第⑧關重新驗證（模型沒換）就是新的驗證結果，第⑨關那句
    # 「已保存為模型 v…。再按一次不會多存」要清掉（這時再按會另存一版）。保存不會換 bw-score-token，存好時那句不會被清掉
    invalidate_stage([("bw-score-token", "data")], [("bw-finish-message", "children", "")])
