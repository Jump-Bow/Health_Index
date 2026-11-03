"""batch-AVM 9 步建模精靈（INC-5，呈現殼）。

9 步（2026-11 AF3 起第①～④關以化驗切批、AF4 改第⑤⑥關；設計 docs/handoff/designs/analyst_flow/design_v1.md 第四版
§0.2、§2.0～§2.5）：
①選資料與標籤（資料來源、機台、化驗項目、線別／產品別／料號別）→ ②整段資料總覽（框選建模區間與排除區間、切批設定，
一改就重算每段幾批）→ ③挑製程參數 → ④切批結果（每一筆化驗一列：用或不用、為什麼；疊圖）→ ⑤每批特徵（中文勾 8 種
統計量，筆數預設不勾；惰性計算+進度；小倍數圖同一參數同一刻度）→ ⑥合格基準（Gold）與依時間分割（分割點在 Gold 之前定；
化驗值走勢圖、框選排除、依化驗值篩選、資料檢查、確認依據與確認人）→ ⑦挑特徵（2026-11 AF5a，設計 §2.6 最小版：參數與化驗值
的關係表、依時間 5 塊的成績與兩個基準、交錯切與依月份分組對照、專家調整；背景計算＋輪詢。AF5b 完整版：「前後期同向」判法與最強
指標 vs T0、疑似重複、全部／PCA 代表參數／逐步迴歸／專家四組並列、穩定度與推薦、從任一組出發）＋建模（只用分割點以前的 Gold 批、
「採用哪一組建模」選的那一組指標）→ ⑧選測試時間區間 → ⑨映射與監控結果（GSI/可信度 CP-band/隱性飄移，點擊下鑽粗→細）。

架構：本檔為**呈現殼**——計算全在已單元測試的 batch_avm/*（selection/quality/mapping/lab_batches/recipe）與
preprocess/batch_features；callback 為薄殼、核心為本檔可直呼的純函數（tests/test_batch_wizard.py、
tests/test_batch_wizard_lab.py）。以化驗切批一律經 ``recipe.apply_recipe``（W3a §4.9 不變式 3）。
「轉換計算」採 **thread + dcc.Interval 輪詢**（使用者定案的輕量進度方案）；模型/評分等不可 JSON
物件放模組級快取、dcc.Store 只放 token。快取有上限、最近最少用的先擠掉（設計 §2.11）。與現行 5 步精靈並存（Rule 3）。
第⑧⑨關這一版沿用；第⑧關遇到以化驗切批建的模型白話擋下（它會用固定時長重切測試區間），AF6 改成依時間自動驗證（主代理
2026-11-01 擇定），建模也在 AF6 搬到第⑧關。呈現一律稱「可信度（CP-band）」，不得稱 RI。
"""

from __future__ import annotations

import itertools
import secrets
import threading
from collections import OrderedDict
from collections.abc import MutableMapping
from typing import Any, Callable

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
from health_index.batch_avm.attribution import domain_exit_attribution, y_event_attribution
from health_index.batch_avm.lab_source import lab_source
from health_index.batch_avm.mapping import fit_batch_model, score_batches
from health_index.batch_avm.quality import _y_stuck_flags, batch_quality_view, golden_eligibility
from health_index.batch_avm.recipe import apply_recipe, build_recipe, recipe_to_dict
from health_index.batch_avm.residual import fit_residual_monitor, score_residuals
from health_index.batch_avm.selection import cut_batches, machines_in_interval
from health_index.config import DEFAULT
from health_index.deploy import demo as demo_mod
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.data_workspace import _zone, local_span, zone_display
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
SCORE_MISSING = "找不到這次評分：可能還沒評分，或同時開了太多份分析、較早的已被釋放。請回第⑧關重新評分。"
SELECT_MISSING = ("找不到這次的關係表與成績：可能還沒算，或同時開了太多份分析、較早的已被釋放。請在第⑦關重新按"
                  "「計算關係表與成績」。")
# 第⑧、⑨關這一版不能驗證、保存以化驗切批建的模型（舊第⑧關用固定時長重切測試區間：示範資料出錯、自家資料的測試批沒有
# 化驗值）；主代理 2026-11-01 擇定白話擋下，AF6 改成依時間自動驗證。句子不寫「下一批」（下一批是 AF4）。
LAB_TEST_TEXT = "這一版第⑧關還不能驗證以化驗切批建的模型；之後的版本會改成自動用依時間最後 2 成的批驗證。"
LAB_SAVE_TEXT = ("這一版還不能保存以化驗切批建的模型：第⑧關還不能驗證這種模型；之後的版本會改成自動用依時間最後 2 成的批"
                 "驗證，驗證完再保存。")
# 第⑧關「返回基準選取」：第④關已沒有「基準候選」勾選（設計 §2.0），用哪些批由第②關的框選與第⑥關的確認決定（修正回合 F8）
BACK_GOLDEN_TEXT = "已回到第④關。要調整用哪些批建模，請到第②關改框選的建模區間，或到第⑥關重新確認合格基準。"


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
        return dict(machines=machines, machine=machines[0]["value"] if machines else None,
                    items=[{"label": "Y（示範資料的化驗值）", "value": "Y"}], item="Y", note=[DEMO_NOTE, DEMO_ZONE_NOTE])
    if not dataset:
        return dict(machines=[], machine=None, items=[], item=None, note=["請先選資料來源。"])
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
            "last": bo.local_text(times.max(), str(src.timezone)) if len(times) else "—"}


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


def _counts_text(row, params: list) -> str:
    """每個參數的有效筆數／應有筆數（第④關；6 個參數以內全列，多的只列最少的與不足的，全部放在提示框）。"""
    counts, expected = row["param_counts"] or {}, f"{float(row['expected_rows']):g}"
    full = "、".join(f"{p} {int(counts.get(p, 0))}/{expected}" for p in params)
    if len(params) <= 6:
        return full
    low = min(params, key=lambda p: counts.get(p, 0))
    text = f"最少 {low} {int(counts.get(low, 0))}/{expected}"
    if row["incomplete_params"]:
        text += "；不足：" + "、".join(row["incomplete_params"])
    return text


def cut_rows(result: dict) -> list:
    """第④關的結果表（設計 §2.3）：每筆化驗一列＋每個缺例行的時段一列，依時間排。原因一律用後端的 reason_text；
    「同一天另有加測」的說明一律用後端的 extra_text（EXTRA_TEXT）；兩次例行化驗之間時，上一筆例行帶記號的那一段另標 ◇。"""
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
        if routine and b["reason"] == "incomplete" and b["incomplete_params"]:
            reason += "（不足：" + "、".join(b["incomplete_params"]) + "）"
        others = [r for r in (b["reasons"] if routine else []) if r != b["reason"]]
        if others:
            reason += "；另有：" + "；".join(lb.reason_text(r, rule, rows=int(b["rows"])) for r in others)
        marks = []
        if bool(b["extra_same_period"]):
            marks.append("◆ " + str(b["extra_text"]))
        prev = b["prev_sample_id"]
        if formed and prev and str(prev) in marked:
            marks.append("◇ " + BETWEEN_PREV_TEXT.format(prev=marked[str(prev)], name=name))
        if routine and bool(b["earlier_close"]):
            marks.append("△ " + EARLIER_TEXT.format(close=close))
        value = _finite_or_none(b["value"])
        steady = _finite_or_none(b["steady_frac"])
        row = {"time": str(b["local_time"]), "value": "—（無效值代碼）" if value is None else format(value, "g"),
               "kind": KIND_ZH.get(str(b["kind"]), str(b["kind"])), "used": "是" if bool(b["usable"]) else "否",
               "reason": reason, "marker": " ".join(marks),
               "window": (f"{bo.local_text(b['window_start'], tz)} ～ {bo.local_text(b['window_end'], tz)}"
                          if formed else "—"),
               "counts": _counts_text(b, params) if formed and params else "—",
               "steady": "—" if not formed or steady is None else f"{steady:.0%}"}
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
    return [wb.notice("請留意", w["text"], "warning") for w in items]


def overlay_figure(cut_tok: int, param: str, trim_pct: float) -> go.Figure:
    """④ 疊圖：全批 trace + 中位/分位帶（display-only resample）+ trim 區。"""
    c = _CUT[cut_tok]
    j = c["x_columns"].index(param)
    ov = batch_temporal_overlay(c["X"], c["spans"], param=j, trim_frac=trim_pct / 100.0, resample_n=100)
    fig = go.Figure()
    for tr in ov.traces:
        fig.add_scatter(x=tr["t"], y=tr["values"], mode="lines", line={"width": 1, "color": "rgba(67,56,202,0.25)"},
                        name=f"P{tr['batch'] + 1}", showlegend=False, hovertemplate=f"P{tr['batch'] + 1}<extra></extra>")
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
    圖的標題用；只有以化驗切批的有）——都不在 transform 裡，簡易設定存的分析檔不變（AF4）。勾了筆數（count）就和其他統計量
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
    return {"cells": cells, "xs_cols": feat_cols, "xs": xs, "cut_tok": cut_tok, "raw_range": raw_range,
            "descriptions": dict(descriptions),
            "transform": {"version": 1, "params": cols, "stats": list(stats), "trim_pct": float(trim_pct),
                          "batch_minutes": c["batch_minutes"], "dataset": c["dataset"], "machine": c["machine"]}}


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
SCALE_HELP = ("同一刻度：平均、中位數、最大、最小畫在這個參數原始讀值的範圍上，標準差、全距從 0 畫起，很小的變化看起來就小。"
              "各自縮放：每一格放大到自己的範圍，很小的變化也會看起來很大，只用來看細節。")


def run_charts(job: dict, stat: str, scale: str = "same") -> html.Div:
    """第⑤關的小倍數圖（每個參數一格，畫選的那個統計量；最多 12 格）。scale＝'same'（預設，同一刻度）或 'own'（各自縮放）。"""
    stat = stat or "mean"
    cells = [c for c in job["cells"] if c["stat"] == stat]
    shown = cells[:12]
    raw, desc = job.get("raw_range") or {}, job.get("descriptions") or {}
    charts = []
    for c in shown:
        xs_axis = list(range(1, len(c["values"]) + 1))
        f = go.Figure(go.Scatter(x=xs_axis, y=c["values"], mode="lines+markers", marker={"size": 5},
                                 hovertemplate="第 %{x} 批：%{y:.4g}<extra></extra>"))
        yaxis: dict[str, Any] = {"tickfont": {"size": 9}}
        if scale != "own":
            rng = indicator_range(stat, raw.get(c["param"]))
            if rng is not None:
                yaxis["range"] = rng
            elif stat not in LEVEL_STATS:
                yaxis["rangemode"] = "tozero"
        f.update_layout(height=120, margin={"l": 34, "r": 6, "t": 22, "b": 18},
                        title={"text": indicator_title(c["param"], stat, desc), "font": {"size": 11}},
                        xaxis={"visible": False}, yaxis=yaxis)
        charts.append(dcc.Graph(figure=f, config={"displayModeBar": False}))
    n_params = len({c["param"] for c in job["cells"]})
    n_stats = len({c["stat"] for c in job["cells"]})
    note = (f"✓ 轉換完成：{n_params} 個參數 × {n_stats} 個統計量，共 {len(job['cells'])} 張。這裡畫「{STAT_ZH.get(stat, stat)}」"
            + (f"的前 {len(shown)} 個參數（共 {n_params} 個）" if n_params > len(shown) else "")
            + "；要看其他統計量，用上方的下拉切換。每一格的橫軸是批（依取樣時間）。")
    return html.Div([html.Div(note, style={"fontSize": "12px", "color": "#51607a"}),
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
                "outlier": "化驗值明顯離群（依化驗值篩選）", "unstable": "曲線不平穩（資料檢查的提示）"}
GOLD_TAGS = {"box": "框選", "manual": "人工排除", "spec": "超出規格", "outlier": "明顯離群", "unstable": "曲線不平穩"}  # 排除清單的短標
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
              "你只要排除不合格或不正常的批。")
VALID_NOTE = ("驗證用的批也要是合格的；驗證期排除的批會寫在確認結果裡（驗證期排除越多，驗證越不公正）。例如每批 24 小時時，在第②關"
              "框掉驗證期的一整天會讓 2 批不能用（那天取樣的，和隔天時窗涵蓋那天的），候選少 2 批、分割點也往前 1～2 批；這幾批會"
              "算進確認結果的「驗證期人工排除（框選）」。")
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


def value_filter(cut_tok, spec) -> dict:
    """「依化驗值篩選」（設計 §2.5）：有規格時排除化驗值在規格外的批（只有一邊的規格就只看那一邊）；沒有規格時排除明顯離群的批，
    界限只用建模用的候選批算。建模用、驗證用都篩。只回建議排除的批（按了只是幫忙排除，人確認後才算）。

    Returns:
        dict：kind（'spec'／'outlier'）、excluded（批號，依時間）、bounds（規格 (下限, 上限)，或離群的 (中位數, 容許的差)，或 None）。
    """
    g = gold_candidates(cut_tok)
    if spec is not None:
        lo, hi = spec
        out = [s for s, v in zip(g["ids"], g["y"]) if (lo is not None and v < lo) or (hi is not None and v > hi)]
        return {"kind": "spec", "excluded": out, "bounds": tuple(spec)}
    bounds = y_outlier_bounds([v for v, side in zip(g["y"], g["side"]) if side == "train"])
    if bounds is None:
        return {"kind": "outlier", "excluded": [], "bounds": None}
    med, thr = bounds
    return {"kind": "outlier", "excluded": [s for s, v in zip(g["ids"], g["y"]) if abs(v - med) > thr], "bounds": bounds}


def filter_note(cut_tok, spec) -> str:
    """「依化驗值篩選」會做什麼（按之前就寫清楚）。"""
    tail = "按了只是幫忙排除，要你按下方「已核對紀錄：確認合格基準」才算。"
    if spec is not None:
        return f"有規格上下限（{spec_text(spec)}）：「依化驗值篩選」會排除化驗值在規格外的批（建模用、驗證用都看）。{tail}"
    return (f"沒有規格上下限：「依化驗值篩選」會排除化驗值明顯離群的批，也就是離中位數超過 {Y_BOUND_K:g} 倍穩健標準差的批（穩健"
            "標準差＝1.4826 × MAD，MAD 是各批和中位數差多少的中位數；資料接近常態時，穩健標準差約等於標準差）。和資料檢查同一個"
            f"界限；界限只用建模用的批算，驗證用的化驗值不影響界限。{tail}")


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
    """第⑥關的化驗值走勢圖（設計 §2.5）：每一點是一批的例行化驗值；合格基準與排除兩種顏色；分割點一條直線，左邊建模用、右邊
    驗證用；時間是當地時間；拖曳是框選（框到的點再按「排除框選的批」）。形狀一次放進版面（只有一條線），不隨批數變慢。"""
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
    fig.update_layout(height=340, margin={"l": 48, "r": 12, "t": 36, "b": 30}, shapes=shapes, annotations=notes_layout,
                      dragmode="select", legend={"orientation": "h", "y": -0.2},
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
    """第⑥關改排除清單（排除框選的批、加回框選的批、依化驗值篩選、排除曲線不平穩的批）→ (排除的批, 原因, 訊息)。只改排除清單，
    不會替人確認。

    Raises:
        ValueError、CacheMiss：沒有框選、資料檢查不是這次切批的、找不到切批結果（白話）。
    """
    g = gold_candidates(cut_tok)
    order = {s: i for i, s in enumerate(g["ids"])}
    out = {s for s in (excluded or []) if s in order}
    reasons = {s: r for s, r in (why or {}).items() if s in out}
    if action in ("bw-gold-box-out", "bw-gold-box-in"):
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
            text = f"依化驗值篩選（{spec_text(res['bounds'])}）：化驗值在規格外的有 {found} 批"
        elif res["bounds"] is None:
            text = "依化驗值篩選：建模用的批少於 5 批，算不出明顯離群的界限（界限只用建模用的批算），這次沒有排除"
        else:
            med, thr = res["bounds"]
            text = (f"依化驗值篩選（沒有規格上下限，看明顯離群：中位數 {med:.4g} ± {thr:.4g}，界限只用建模用的批算）："
                    f"明顯離群的有 {found} 批")
        if found:
            text += f"，這次新排除 {len(new)} 批" + (f"（另 {already} 批本來就已排除）" if already else "")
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
        ValueError、CacheMiss：沒做資料檢查、沒填依據或確認人、建模用的合格批不到 2 批、找不到切批結果（白話）。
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
    gold = [s for s in ids if s not in drop]
    split = lb.time_split(c, gold=gold)
    if len(split["train_ids"]) < 2:
        raise ValueError(f"建模用的合格批只有 {len(split['train_ids'])} 批，至少 2 批才建得了模型：請少排除一些，或回第②關多框一段"
                         "穩定生產的期間。")
    return {"cut": cut_tok, "gold": gold, "excluded": {s: (why or {}).get(s, "manual") for s in ids if s in drop},
            "basis": basis, "by": by, "split": split, "fingerprint": split["fingerprint"]}


def gold_result(cut_tok, gold) -> list:
    """確認後顯示（設計 §2.5）：Gold N 批 → 建模用、驗證用各幾批與時間範圍；驗證批的段在建模資料裡有沒有；驗證期人工排除
    （框選 a 批、Gold b 批，照 time_split 的清單）；與驗證批共用製程資料、未用於建模的批；批數提醒。回 (文字, 語氣) 的清單。"""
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
                 qualified_batches=None, review_note: str = "", gold=None, features=None) -> int:
    """⑦ 建模：X*（⑤ 轉換結果）取 golden 批列 × 有限 y → fit，回 model token。

    以化驗切批（AF4，設計 §2.5、§2.7）：只用 ``gold``（第⑥關的確認結果）裡分割點以前的 Gold 批建（golden_batches、
    stable_batches、qualified_batches、review_note 不用）；模型的設定多記 gold（確認人、依據、指紋）。固定時長切批（簡易設定）
    照舊，``gold`` 預設 None、呼叫方式與存下來的設定都不變。``features``（AF5a）：只用這幾個指標（第⑦關最後評分的那一組，
    由 ``adopted_features`` 核對；照第⑤關的欄序）；None＝第⑤關算的全部指標（簡易設定與舊的呼叫方式）。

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
    if lab:  # 只用分割點以前的 Gold 批（設計 §2.5、§2.7）；確認依據與確認人在第⑥關就已必填
        rows, split = _gold_training_rows(c, cut_tok, gold)
        review = golden_eligibility(rows, rows, rows, c["y"])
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
    m = fit_batch_model(Xg[ok], yg[ok], columns=feat_cols)
    tok = next(_token)
    _MODELS[tok] = (m, feat_cols, Xg[ok], yg[ok])  # 存 golden (X*, y) 供殘差/G1 監控
    training_end = max(c["timestamps"].iloc[c["spans"][i][1] - 1] for i in rows)
    available_end = max(pd.Timestamp(c["y_available_at"][i]) for i in rows)
    _MODEL_META[tok] = {"transform": j["transform"].copy(), "review": review, "review_note": review_note.strip(),
                        "training_end": max(training_end, available_end).isoformat(),
                        "baseline": [batch_review_rows(cut_tok, j['transform']['trim_pct'])[i] for i in rows],
                        "source_window": c.get('source_window', [None, None]),
                        "selection": {"selected": list(golden_batches), "stable": list(stable_batches or []),
                                      "qualified": list(qualified_batches or [])}}
    if lab:  # 第⑥關一次確認「穩定生產、品質合格」（Gold）；只有以化驗切批的模型才多這些鍵，簡易設定存的設定不變
        where = {str(s): i for i, s in enumerate(c["batch_ids"])}
        gold_idx = sorted(where[s] for s in gold["gold"])
        _MODEL_META[tok]["selection"] = {"selected": gold_idx, "stable": list(gold_idx), "qualified": list(gold_idx)}
        _MODEL_META[tok]["gold"] = {"basis": str(gold["basis"]), "by": str(gold["by"]), "gold": list(gold["gold"]),
                                    "excluded": dict(gold.get("excluded") or {}), "split": split,
                                    "fingerprint": split["fingerprint"], "train_rows": list(rows)}
    return tok


# ---------- 第⑦關：挑特徵（2026-11 AF5a 最小版、AF5b 完整版；設計 §2.6） ----------
# 只用建模用的批（第⑥關確認的合格基準裡、分割點以前、扣掉和驗證批共用製程資料的；伺服器從確認結果重算，不信瀏覽器）：前處理（含
# 疑似重複）、參數與化驗值的關係表（「前後期同向」與最強的指標 vs 完全無關時的 T0）、四組的成績（全部、PCA 代表參數、逐步迴歸、專家；
# 依時間 5 塊＋兩個基準、交錯切、依月份分組；資料驅動的兩組每一輪只看其他塊重挑）、穩定度與推薦。計算在 batch_avm.feature_select；
# 這裡只切出建模用的那幾列、放背景執行緒算、畫成白話。驗證用的批（分割點以後）的化驗值與製程資料都不進這一關。「建立模型」先留在
# 這一關（主代理擇定；設計把建模搬到第⑧關是 AF6），用「採用哪一組建模」選的那一組。
SELECT_INTRO = ("只用建模用的批（第⑥關確認的合格基準裡、分割點以前的批；和驗證批共用製程資料的除外）：先看每個指標和化驗值的關係，"
                "再看系統挑的三組（全部、PCA 代表參數、逐步迴歸）和你調的那一組依時間考出來的成績與推薦；可以從任一組出發勾選、按"
                "「重新評分」；最後選一組建立模型。驗證用的批（分割點以後）這一關完全不看，留給之後的驗證。")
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
EXPERT_HELP = ("預設從「全部」出發：取消勾選不要的、或勾回來，也可以選一組帶入當起點，再按「重新評分」，用同一套方法重算成績、和上面"
               "三組並列（上面的關係表不會變：它只跟建模用的批有關）。")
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
           "批內有短暫停機，好幾個參數的標準差、全距會一起變大）。自動挑的組（全部、PCA 代表參數、逐步迴歸）每一對只用「和」後面那個（表裡"
           "沒有標「幾乎一樣」的那個）；專家可以勾回來。")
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
               "prev": "專家（上一次）"}
SCORE_HEAD = ("哪一組", "指標數（參數數）", "依時間 5 塊 RMSE", "依時間 5 塊 R²", "比前一批化驗值", "比全期平均", "交錯切 R²",
              "依月份分組 R²", "穩定度", "推薦的三條")
BASELINE_TEXT = ("兩個最簡單的猜法（每一組都一樣，用同一組 {folds} 塊算）：前一批化驗值 RMSE {lr}、R² {l2}；全期平均 RMSE {mr}、R² {m2}。"
                 "建模用 {n} 批，最早那一批沒有上一批，都不算它（共評 {ne} 批）。")
SCORE_HELP = ("RMSE＝平均猜錯多少（化驗值的單位，越小越好）；R²＝比「猜被評估那些批的平均」好多少（1＝全猜對，0＝一樣，負的＝更差）。"
              "前一批化驗值＝每一批猜上一批的實測值；全期平均＝猜其他塊的平均。「比前一批化驗值」「比全期平均」＝這一組的 RMSE 比它小"
              "（或大）幾 %。交錯切＝第 1、6、11…批放同一折再考一次（相鄰幾批同時出現在建模與考題裡，類似隨機切）；依月份分組＝同一個月"
              "的批放同一組輪流當考題。這兩欄都只當對照，上線後要預測的是沒看過的期間，請看依時間的成績。")
# AF5b 修正回合 F7（主代理擇定：主畫面不出現「p 值」，專門用語只放工程細節）、F15（{cap}＝「最多 N 個（…）」或批太少時的那句）、
# F16、F17（不寫「欄序」「疑似重複」）
GROUPS_HELP = ("全部＝前處理後全部的指標（幾乎一樣的每一對只留一個，見關係表）。PCA 代表參數＝把指標的變化整理成幾個主要方向，每個方向挑一個"
               "最有代表性的參數；不看化驗值，所以比較不會挑出「看起來很準」的組合，可以當對照。逐步迴歸＝一次加一個最有幫助的指標，明顯有"
               "幫助才加，加進來後變得沒幫助的拿掉，{cap}；它判斷「明顯」的方法假設批與批互不相關，相鄰的批相關時會讓太多指標進來，所以只用"
               "依時間的成績裁判。")
STEP_TECH = ("逐步迴歸：進入 p < {enter:g}、移出 p > {remove:g}（暫定）；p 值＝如果這個指標其實和化驗值無關，還會看到這麼大幫助的機會，"
             "越小越不像碰巧。巢狀每一輪的上限照那一輪的批數算。")  # 工程細節（F7）
# AF5b 修正回合 F10：「…挑了：…」那幾行在這句的上面（原本寫「下面列的指標」）
NESTED_HELP = ("PCA 代表參數與逐步迴歸的成績，是每一輪只看其他 4 塊重挑一次、再考這一塊算的（考題那一塊不參與挑參數）；交錯切、依月份分組"
               "也一樣每一輪重挑。各組那一行「…挑了：…」列的指標，是用全部建模用的批挑的，也就是用這一組建模時會用的那幾個。")
EXPERT_NOTE = ("專家組的成績是固定這一組指標考的：如果這一組是照上面的關係表或逐步迴歸挑的，挑的時候已經看過全部建模用批的化驗值，成績"
               "會偏樂觀。")
EXPERT_PENDING = "專家（你調的）：還沒評分——在下面勾選指標、按「重新評分」，會和上面幾組並列。"
_EXPERT_SKIPPED_WHY = ("你調的那一組是從「逐步迴歸」挑的指標出發的：逐步迴歸挑指標時看過全部建模用批的化驗值，固定這一組考出來的成績會"
                       "偏樂觀（「逐步迴歸」那一列才是每一輪只看其他塊重挑、再考的），所以不列入推薦；")
EXPERT_SKIPPED = _EXPERT_SKIPPED_WHY + "仍可以在「採用哪一組建模」選它。"
# AF5b 修正回合 F6：沒有推薦的組時，「採用哪一組建模」照舊預設這一組（default_group），句尾照實寫。修正回合 2 第 2 點：這句只在算完時
# 畫一次，使用者改選以後「目前」就不對了，寫「預設選的是它」
EXPERT_SKIPPED_ALONE = _EXPERT_SKIPPED_WHY + "「採用哪一組建模」預設選的是它（要用它建模，請先看清楚上面的原因）。"
# AF5b 修正回合 F11：「專家（上一次）」那一列看得到、卻不能採用（「推薦的三條」那格寫「—」），說為什麼、怎麼用它
PREV_EXPERT_NOTE = "專家（上一次）只當對照：不能直接採用、也不列入推薦；要用它，請把那些指標勾回來再按「重新評分」。"
STAB_SELECTED = "前後半挑到的參數 {pct:.0%} 相同"
STAB_SELECTED_NONE = "前後半都沒挑出參數，算不出"
STAB_FIXED = "5 塊裡 {w} 塊贏過兩個基準中較好的那個"
RECOMMEND_TEXT = "推薦：{name}。{reason}"
RECOMMEND_NONE = "不推薦任何一組：{reason}"
RECOMMEND_RULE = ("推薦規則（暫定）：三條都要符合——(a) 成績：依時間的誤差比兩個最簡單的猜法中較好的那個小 1 成以上；(b) 穩定：PCA 代表"
                  "參數、逐步迴歸前後半挑到的參數至少一半相同，全部、專家 5 塊裡至少 4 塊贏過；(c) 不必降維：建模用的批至少是指標數的 2 倍"
                  "（下鑽指得出參數）。符合的組裡取誤差最小的，同分取參數少的。都不符合時，在 (c) 成立的組裡推薦依時間成績最好的。")
REDUCE_TEXT ="指標太多，製程指標偏移檢查會先降維，下鑽時指不出是哪個參數（建模用 {n} 批，少於指標數 {p} 的 {k:g} 倍）。"
# AF5b：四組並列時「差很多」寫成一個警告、列出各組（走查：一組一個時一連三、四個）
GAP_GROUPS_TEXT = ("差很多：模型可能只認得是哪一段期間。交錯切（第 1、6、11…批放同一折，相鄰幾批同時出現在建模與考題裡，類似隨機切）的 R² "
                   "比依時間 5 塊高很多（高出 {warn:g} 以上就提醒，暫定）——{pairs}。上線後要預測的是沒看過的期間，請看依時間的成績。")
MODEL_KIND_TEXT = {"pls": "線性模型（指標多於 30 個、或批數多於 1000 時用；彼此很像的指標也能一起用）",
                   "gpr": "能抓曲線關係的模型（指標 30 個以內、批數 1000 以內時用）"}
MODEL_KIND_TECH = {"pls": "PLS（偏最小平方迴歸，最多 5 個成分）", "gpr": "GPR（高斯過程迴歸）"}
LAB_FIT_DONE = "建模已完成。這一版第⑧關還不能驗證以化驗切批建的模型（之後的版本會改成自動用依時間最後 2 成的批驗證）。"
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
SPE_ZERO_REDUCED = ("建模用的批相對指標太少，檢查新批時先把指標壓成 {r} 個綜合方向（見上一句），這幾個方向全都用上了，沒有剩下的部分可以"
                    "做「殘差」檢查，第⑨關的 SPE 一欄不會有界限可比。多一些建模用的批、或少一些指標可能改善；超出建模範圍的檢查（T²）"
                    "與品質預測照常。")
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


def start_select_job(job_tok, cut_tok, gold, features=None, *, base=None, start=None) -> int:
    """第⑦關的背景計算（設計 §2.6「成本」：背景執行緒＋輪詢，沿用第⑤關）。``base`` 是 None：「計算關係表與成績」——前處理（含疑似
    重複）、關係表、系統的三組（全部、PCA 代表參數、逐步迴歸，``fs.score_groups``）與推薦；勾選框預設「全部」那一組（AF5a：從全部
    出發），``scores``＝那一組。``base`` 是上一次的 token：「重新評分」——關係表與系統的三組沿用（只跟建模用的批有關），只重算
    ``features``（專家那一組）的成績，上一次的專家組留在 ``prev_expert``（四組並列、保留上一組），推薦連專家組一起重算；``start``＝
    專家這一組從哪一組出發（「帶入這一組」記下的，預設全部）。輸入在這裡（請求的執行緒）先切好；執行緒只算數字、直接寫這份工作的
    狀態，不回頭查快取（快取有上限，算到一半被擠掉時不能在執行緒裡丟例外；比照 start_convert_job）。回 token（``_SELECT``）。

    Raises:
        ValueError、CacheMiss：照 ``select_inputs``；同一份資料的上一次計算還在算（SELECT_BUSY，含連按兩下）、上一次的關係表沒算完
        （SELECT_NO_TABLE）、用的是別次的確認（SELECT_STALE）；沒勾、或勾了清單外的指標（白話）。
    """
    inputs = select_inputs(job_tok, cut_tok, gold)
    state: dict = {"progress": 0, "done": False, "error": None, "context": inputs["context"],
                   "descriptions": inputs["descriptions"], "kind": "table" if base is None else "rescore", "history": [],
                   "gap": _long_gap(inputs)}
    chosen = None
    if base is not None:
        prev = _SELECT[base]
        if not prev.get("done"):
            raise ValueError(SELECT_BUSY)
        if prev.get("relation") is None:
            raise ValueError(SELECT_NO_TABLE)
        if prev.get("context") != inputs["context"]:
            raise ValueError(SELECT_STALE)
        kept = list(prev["kept"])
        chosen = _expert_order(kept, features)
        groups = dict(prev.get("groups") or {})
        # AF5b 修正回合 F11：勾選和目前的專家組相同時（例如只換了出發點再評一次），「上一次」照留原來那組，不被一模一樣的這一次擠掉
        old = groups.get("expert")
        same = old is not None and set(chosen) == {str(col) for col in old.get("features") or []}
        state.update(pre=prev["pre"], kept=kept, relation=prev["relation"], groups=groups,
                     prev_expert=prev.get("prev_expert") if same else old, recommend=prev.get("recommend"),
                     expert_start=str(start or prev.get("expert_start") or "all"),
                     history=list(prev.get("history") or []) + ([prev["scores"]] if prev.get("scores") else []))
    key = (job_tok, cut_tok, inputs["context"]["fingerprint"])
    with _SELECT_START:
        last = _SELECT_LATEST.get(key)
        running = _SELECT.get(last) if last is not None else None
        if running is not None and not running.get("done"):
            raise _SelectRunning(last)
        tok = next(_token)
        _SELECT[tok] = state
        _SELECT_LATEST[key] = tok
    pos = {col: i for i, col in enumerate(inputs["columns"])}

    def _run():
        try:
            X, y = inputs["X"], inputs["y"]
            tick = lambda f: state.__setitem__("progress", 5 + int(95 * f))  # noqa: E731
            if chosen is None:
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
                skip = ("expert",) if state.get("expert_start") == "stepwise" else ()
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
    lines = [html.P(f"只用建模用的 {rel['n']} 批（第⑥關確認的合格基準裡、分割點以前的批）；驗證用的批不看。",
                    className="pg-help")]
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
    order = sorted(range(len(rows)), key=lambda i: (not rows[i]["stable"],
                                                    -(rows[i].get("strength") or 0.0) if halves else 0.0,
                                                    -abs(rows[i]["rho"]) if rows[i]["rho"] is not None else 1.0, i))
    data = []
    for i in order:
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
    return html.Div([*lines, *notes, table, html.P(REL_BLANK if halves else REL_BLANK_FULL, className="pg-help"),
                     html.P(REL_FOOT, style={"fontWeight": 600, "marginTop": "6px"})])


def _vs(model: float, base: float) -> str:
    """模型的 RMSE 和某個基準比：小幾 %／大幾 %（差不到 0.5% 寫差不多）。"""
    if not base:
        return "沒辦法比（基準的誤差是 0）"
    d = (float(model) - float(base)) / float(base)
    if abs(d) < 0.005:
        return "差不多"
    return f"{'小' if d < 0 else '大'} {abs(d):.0%}"


def _cell(v, fmt: str) -> str:
    return "—" if v is None else format(float(v), fmt)


def _score_rows(state: dict) -> list:
    """成績表的列（設計 §2.6 第 2 點：四組並列）：(哪一組的代碼, 顯示名稱, 成績)。系統的三組、專家組（評過才有）、上一次的專家組
    （再評一次時保留，交接 README §2.2a AF5b）。"""
    groups = state.get("groups") or {}
    rows = [(g, GROUP_NAMES[g], groups[g]) for g in ("all", "pca", "stepwise", "expert") if groups.get(g) is not None]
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


def scores_view(state: dict) -> html.Div:
    """成績表（設計 §2.6 第 2 點；AF5b 起四組並列）：每一組一列——指標數與參數數、依時間 5 塊的 RMSE、R²、和兩個基準比小（大）幾 %、
    交錯切的 R²、依月份分組的 R²、穩定度、推薦的三條；兩個基準（每一組都一樣）寫在表上面一次。下面寫推薦哪一組與理由、推薦規則、
    「差很多」與降維提醒（照各組的數字）、資料驅動的兩組挑了哪些指標與每個參數被挑中幾次、算不出成績的組的原因、專家組還沒評時的
    提示、兩種挑法的白話（逐步迴歸的 p 值假設批與批獨立，照實寫）。只是挑參數用的成績，不下「有沒有預測力」的結論（那要看驗證批，
    AF6）。"""
    rows = _score_rows(state)
    if not rows:
        return html.Div()
    desc = state.get("descriptions") or {}
    rec = state.get("recommend") or {}
    checks = rec.get("checks") or {}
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
                     _cell(t["model"]["r2"], ".2f"), _vs(t["model"]["rmse"], t["last_value"]["rmse"]),
                     _vs(t["model"]["rmse"], t["mean"]["rmse"]), _cell(inter["model"]["r2"], ".2f"), _cell(mr2, ".2f"),
                     _stability_text(s),
                     _checks_text(checks.get(g)) + ("（不列入推薦）" if g in (rec.get("skipped") or []) else "")]
            body.append(html.Tr([html.Td(v, style=style) for v in cells]))
        table = html.Table([html.Thead(html.Tr([html.Th(h, style=style) for h in SCORE_HEAD])), html.Tbody(body)],
                           style={"borderCollapse": "collapse", "margin": "6px 0"})
        out += [html.Div(table, style={"overflowX": "auto"}), html.P(SCORE_HELP, className="pg-help")]
    if state.get("prev_expert") is not None:  # AF5b 修正回合 F11
        out.append(html.P(PREV_EXPERT_NOTE, className="pg-help"))
    for _g, name, s in rows:
        if not s.get("available"):
            out.append(html.P(f"{name}（{s['n_features']} 個指標）：{s['reason']}", className="pg-help"))
    if (state.get("groups") or {}).get("expert") is None and state.get("groups") is not None:
        out.append(html.P(EXPERT_PENDING, className="pg-help"))
    if rec:
        name = GROUP_NAMES.get(rec.get("group") or "", "")
        text = (RECOMMEND_TEXT.format(name=name, reason=rec["reason"]) if rec.get("group")
                else RECOMMEND_NONE.format(reason=rec["reason"]))
        out.append(wb.notice("推薦", text, "info" if rec.get("kind") == "predictive" else "warning"))
        if "expert" in (rec.get("skipped") or []):
            # AF5b 修正回合 F6：有推薦的組時「採用哪一組建模」預設推薦的那一組；沒有時照舊預設這一組（見 default_group）
            out.append(html.P(EXPERT_SKIPPED if rec.get("group") else EXPERT_SKIPPED_ALONE, className="pg-help"))
        out.append(html.P(RECOMMEND_RULE, className="pg-help"))
    gaps = [(name, s) for _g, name, s in ok if s["gap_warn"]]  # 交錯切自己也是負的時後端不警告（修正回合 F9）
    if gaps:  # 走查：每一組一個警告時一連三、四個，改成一個警告列出各組
        pairs = "；".join(f"{name}：交錯切 {_cell(s['interleaved']['model']['r2'], '.2f')}、依時間 "
                         f"{_cell(s['time']['model']['r2'], '.2f')}（高 {s['gap']:.2f}）" for name, s in gaps)
        out.append(wb.notice("請留意", GAP_GROUPS_TEXT.format(pairs=pairs, warn=DEFAULT.batch_interleave_gap_warn), "warning"))
    for _g, name, s in ok:
        if s["reduce_warn"]:
            out.append(wb.notice("請留意", f"{name}：" + REDUCE_TEXT.format(n=s["n_batches"], p=s["n_features"],
                                                                         k=DEFAULT.hd_min_n_over_p), "warning"))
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
    step = (state.get("groups") or {}).get("stepwise") or {}
    cap = (step.get("detail") or {}).get("cap")
    # AF5b 修正回合 F15：上限只講一次；建模用的批太少、一個都挑不了時不寫「最多 0 個」
    cap_text = (f"最多 {DEFAULT.select_step_max} 個" if cap is None
                else "建模用的批太少，逐步迴歸挑不了指標" if int(cap) < 1
                else (f"最多 {cap} 個（{DEFAULT.select_step_max} 個與建模用批數的 1/{DEFAULT.select_step_batches_per_feature}"
                      "，取小的）"))
    out.append(html.P(GROUPS_HELP.format(cap=cap_text), className="pg-help"))
    out.append(html.P(NESTED_HELP, className="pg-help"))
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
        bits = [f"{name}：模型 {MODEL_KIND_TECH.get(kind, kind) if kind else '—'}（照建模用的批數與指標數選，和用這一組建的模型同一種）"]
        detail = s.get("detail") or {}
        if g == "pca" and detail.get("n_components"):  # AF5b 修正回合 F16：連規則一起寫（上限先到時，累積變異會不到 90%）
            bits.append(f"用了 {detail['n_components']} 個主成分（累積變異 {float(detail['explained']):.0%}；規則：保留到累積變異 "
                        f"{DEFAULT.pca_var_explained:.0%}、最多 {DEFAULT.select_pca_max} 個，先到先停，暫定）")
        if g == "stepwise" and detail.get("p_values"):
            bits.append("p 值：" + "、".join(f"{_indicator_name(c, desc)} {p:.2g}" for c, p in detail["p_values"].items()))
        tech.append(html.P("；".join(bits) + "。"))
    tech.append(html.P(STEP_TECH.format(enter=DEFAULT.select_step_enter_p, remove=DEFAULT.select_step_remove_p)))  # F7
    tech.append(html.P("推薦的 (c) 不保證適用範圍的 leverage 檢查有效：它的界限是 3 ×（秩＋1）÷ 批數，指標數超過建模批數約 1/3 時就大於 1、"
                       "檢查失效。"))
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
    """「採用哪一組建模」的選項（AF5b）：有挑出指標的組（全部、PCA 代表參數、逐步迴歸、評過的專家組），推薦的那一組標出來。"""
    groups = state.get("groups") or {}
    rec = (state.get("recommend") or {}).get("group")
    return [{"label": f" {GROUP_NAMES[g]}（{groups[g]['n_features']} 個指標）" + ("　← 推薦" if g == rec else ""), "value": g}
            for g in ("all", "pca", "stepwise", "expert") if groups.get(g) is not None and groups[g].get("features")]


def start_options(state: dict) -> list:
    """「從哪一組出發」的選項（設計 §2.6 第 3 點：從任一組出發勾選加入或移除）：系統的三組裡有挑出指標的。"""
    groups = state.get("groups") or {}
    return [{"label": GROUP_NAMES[g], "value": g} for g in ("all", "pca", "stepwise")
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
    - "all"／"pca"／"stepwise"：系統算的那一組（全部建模用的批挑出的指標；勾選框不影響）；沒有挑出指標時白話擋下；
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
    if group in ("all", "pca", "stepwise"):
        s = groups.get(group)
        if not s or not s.get("features"):
            raise ValueError(GROUP_EMPTY.format(name=GROUP_NAMES[group]))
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
    那一組：評過專家組時是專家，否則是全部）與它的指標、拿掉了哪些、評過的每一組的成績（勾選框評過的歷次、系統的三組與專家組）、
    推薦與理由、專家從哪一組出發又改了哪些、疑似重複、關係表的同向數、完全無關時的 M、m、T0 與高過 T0 的指標。"""
    groups = state.get("groups") or {}
    adopted = adopted or ("expert" if groups.get("expert") is not None else "all")
    s = groups[adopted] if adopted in ("all", "pca", "stepwise") and groups.get(adopted) is not None else state["scores"]
    rel = state["relation"]
    selected = list(s["features"])
    start = str(state.get("expert_start") or "all")
    base = list((groups.get(start) or {}).get("features") or [])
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
            "duplicates": dict((state.get("pre") or {}).get("duplicates") or {})}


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
    """⑧→⑨ 測試區間切批 → X* → score_batches，回 score token。

    以化驗切批建的模型這一版不驗證（主代理 2026-11-01 擇定）：這裡會用固定時長重切測試區間，和建模時的批對不上
    （示範資料時區出錯、自家資料的測試批沒有化驗值），所以在重切之前白話擋下。"""
    m, feat_cols, gx, gy = _MODELS[model_tok]
    meta = _MODEL_META[model_tok]
    if is_lab_transform(meta["transform"]):
        raise ValueError(LAB_TEST_TEXT)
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
            8: (("scored", "請先完成 ⑧ 的「評分」"),)}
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
        fig.add_annotation(text='、'.join(unavailable) + ' 控制限為零或不可用，無法顯示比值；請查看原始統計量。',
                           xref='paper', yref='paper', x=0, y=1.12, showarrow=False, font=dict(color='#b45309'))
    fig.update_layout(height=320, margin={"l": 40, "r": 10, "t": 24, "b": 30},
                      xaxis={"title": "批次（時間序）"}, yaxis={"title": "統計量 / 控制限"},
                      legend={"orientation": "h"})
    return fig


# ---------- 版面 ----------

def _card(children):
    return html.Div(children, className="pg-panel")


def _bbtn(label, bid, primary=False, **kw):
    return html.Button(label, id=bid, n_clicks=0, className="pg-button primary" if primary else "pg-button", **kw)


_STEP_TITLES = ("① 選資料與標籤", "② 整段資料總覽", "③ 選擇製程參數", "④ 切批結果", "⑤ 計算每批特徵",
                "⑥ 確認合格基準", "⑦ 挑特徵、建立模型", "⑧ 驗證後段資料", "⑨ 查看結果並保存")

_STEP_HELP = ("選資料來源、機台與化驗項目，填線別、產品別、料號別，再按「載入這份資料」。",
              "看整段資料，框出要用的期間與要排除的例外；切批設定也在這裡，一改就重算每段有幾批。",
              "選擇要分析的製程參數；之後的每批特徵、模型與品質檢查使用相同參數。",
              "按「切批」：每一筆例行化驗值配它之前一段製程資料當一批；每一筆化驗都列出用或不用、為什麼。",
              "將每批曲線整理成平均值、波動等特徵，讓模型可以學習。按「轉換計算」後等待完成。",
              "分割點已依時間定好；第④關的可用批先全部帶進來當合格基準。看化驗值走勢、檢查資料，排除不合格或不正常的批，"
              "再填確認依據與確認人並確認。",
              "只用建模用的批：按「計算關係表與成績」，看每個參數和化驗值的關係表，與全部、PCA 代表參數、逐步迴歸、你調的那一組"
              "依時間的成績和推薦；可以從任一組出發勾選再按「重新評分」；最後選一組建立模型。這裡的批次模型供分析測試，尚未發布到現場。",
              "用模型沒學過的較晚資料，檢查品質預測與偏移；沿用訓練時的資料處理設定。", "先查看需確認的批次與模型限制，再按「保存分析並完成」保留報告。")


def result_summary(res, *, interactive=True):
    batches = res["batches"]
    ym = res.get("y_monitor") or {}
    cards = []
    for title, key in (("量測品質是否偏移 · G1", "g1"), ("X→Y 關係是否改變 · G2", "residual")):
        label, tone, action = wb.channel_status(ym.get(key))
        cards.append(html.Div([html.H4(title), html.Strong(label), html.Small(action)], className=f"pg-channel {tone}"))
    flagged = sum(bool(b.get("g3_ad_alarm")) for b in batches)
    unknown = sum(b.get("g3_ad_alarm") is None for b in batches)
    cards.append(html.Div([html.H4("預測適用域 · G3"), html.Strong(f"{flagged} 批需確認" if flagged else ("資料不足" if unknown else "未觸發")),
                            html.Small("查看超出適用域的批次與參數，先確認預測是否可採信。" if flagged
                                       else "補足基準量測後重新評估。" if unknown else "目前批次未觸發適用域告警。")],
                          className="pg-channel " + ("alarm" if flagged else "unknown" if unknown else "healthy")))
    risky = [f"P{i + 1}" for i, b in enumerate(batches) if b.get("anomaly") or b.get("g3_ad_alarm")]
    return html.Div([html.Div(cards, className="pg-channel-grid"),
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


def cut_table(result: dict) -> html.Div:
    """第④關的結果表（每筆化驗一列＋缺例行的時段；可點欄名排序）與記號說明。表頭下的篩選列拿掉（修正回合 F9：英文提示、
    又占欄寬）；原因與記號欄給夠寬，放不下時表格左右捲動。"""
    rows = cut_rows(result)
    name = bo.marker_name(result)
    legend = (f"◆＝{name}（每一列的「記號」欄寫了是哪一筆）；◇＝只在「兩次例行化驗之間」：上一筆例行帶這個記號，這一段的起點"
              "可能也差幾十分鐘；△＝這筆例行之前不久還有別筆化驗。點欄名可以排序（例如點「使用」，不用的排在一起）。")
    table = dash_table.DataTable(
        data=rows, columns=[{"name": label, "id": key} for key, label in CUT_COLUMNS], page_size=20,
        sort_action="native", style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "whiteSpace": "normal", "height": "auto", "fontSize": "12px",
                    "minWidth": "48px", "maxWidth": "420px"},
        style_cell_conditional=[{"if": {"column_id": key}, "minWidth": f"{px}px", "width": f"{px}px"}
                                for key, px in CUT_WIDTHS.items()],
        tooltip_data=[{"counts": {"value": r["counts"], "type": "text"}} for r in rows], tooltip_duration=None)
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
        html.Div(id="bwp2", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[1], style={"margin": "0 0 8px"}),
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
            _labeled("上圖要看的製程參數（1～4 個；選超過 4 個只畫前 4 個）",
                     dcc.Dropdown(id="bw-trend-params", options=[], value=[], multi=True)),
            dcc.Graph(id="bw-overview", figure=go.Figure(), config={"displaylogo": False}),
            html.P("長序列只在圖上降採樣，計算一律用全部資料。", className="pg-help"),
            html.P("在圖上左右拖曳框出一段時間，起訖會填進下面兩格（當地時間，可手改）；再按「加入建模區間」或「加入排除區間」。"
                   "可以加好幾段。", className="pg-help"),
            html.P(BOX_NOTE, className="pg-help"),
            html.P(BOX_SEGMENT_NOTE, className="pg-help"),
            html.Div([dcc.Input(id="bw-box-start", type="text", placeholder="起：YYYY-MM-DD HH:MM（當地）"),
                      dcc.Input(id="bw-box-end", type="text", placeholder="迄：YYYY-MM-DD HH:MM（當地，不含）"),
                      _bbtn("加入建模區間", "bw-add-model"), _bbtn("加入排除區間", "bw-add-exclude")], className="pg-toolbar"),
            html.Div(id="bw-interval-msg", className="pg-help", role="status"),  # 錯誤才是紅字（_bw_intervals）
            html.Div(id="bw-interval-list"),
            html.Div(id="bw-draft-summary", role="status", style={"fontSize": "13px", "margin": "8px 0"}),
            dcc.Graph(id="bw-hist", figure=go.Figure(), config={"displayModeBar": False}),
        ])),
        html.Div(id="bwp3", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[2], style={"margin": "0 0 8px"}),
            html.Div("勾選要分析的製程參數（括號裡是點位描述與單位）。", className="pg-help"),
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
            dcc.Dropdown(id="bw-ovparam", options=[], style={"width": "260px"}),
            dcc.Graph(id="bw-overlay", config={"displayModeBar": False}),
            # 第⑥關的候選批＝全部可用批（拿掉「基準候選」勾選與前 60% 預選，設計 §2.0；第⑥關照舊讀這兩個元件）
            dcc.Checklist(id="bw-batches", options=[], value=[], style={"display": "none"}),
            dcc.Input(id="bw-trim", type="hidden", value=0),  # 化驗批不修剪頭尾（LabRule.trim_frac＝0）；第⑤⑥關照舊讀它
        ])),
        html.Div(id="bwp5", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[4], style={"margin": "0 0 8px"}),
            html.Div("勾選每一批要算哪些統計量（每個製程參數各算一次），再按「轉換計算」。完成後可以切換統計量，看每一批的變化。",
                     style={"fontSize": "13px", "color": "#51607a"}),
            dcc.Checklist(id="bw-stats", value=["mean", "std"], inline=True, style={"fontSize": "13px"},
                          options=[{"label": f" {STAT_ZH[s]}", "value": s} for s in STAT_ORDER]),
            html.Div(count_note(None), id="bw-count-note", className="pg-help"),
            html.Div(style={"display": "flex", "gap": "8px", "alignItems": "center", "margin": "8px 0"}, children=[
                _bbtn("轉換計算", "bw-convert", primary=True),
                html.Div(id="bw-prog", style={"fontSize": "13px"}),
            ]),
            dcc.Interval(id="bw-poll", interval=500, disabled=True),
            html.Div(style=row, children=[
                _labeled("圖上畫哪一個統計量", dcc.Dropdown(id="bw-chart-stat", options=[], style={"width": "180px"})),
                _labeled("刻度", dcc.RadioItems(id="bw-chart-scale", value="same", options=SCALE_OPTIONS,
                                                style={"fontSize": "13px"}), SCALE_HELP),
            ]),
            html.Div(id="bw-runcharts"),
        ])),
        html.Div(id="bwp6", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[5], style={"margin": "0 0 8px"}),
            html.Div(id="bw-split-note", className="pg-help", role="status"),
            html.H5("化驗值走勢（每一點是一批的例行化驗值）", style={"marginTop": "12px"}),
            dcc.Graph(id="bw-gold-chart", figure=go.Figure(), config={"displaylogo": False}),
            html.Div(id="bw-gold-draft", role="status", style={"fontSize": "13px"}),
            html.P("在圖上拖曳框出要處理的點（框時間或框數值都可以），再按「排除框選的批」或「加回框選的批」。", className="pg-help"),
            html.Div([_bbtn("排除框選的批", "bw-gold-box-out"), _bbtn("加回框選的批", "bw-gold-box-in"),
                      _bbtn("依化驗值篩選", "bw-gold-filter")], className="pg-toolbar"),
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
            # 簡易設定與精靈共用的 _batch_finish 仍讀這兩個元件（frontend/batch_onboarding.py 的 _ADVANCED_STATES；精靈那一支
            # 遇到以化驗切批的模型會先擋下）。第⑥關改成一次確認合格基準後不再顯示；AF6 改成比對配方時一起拿掉。
            dcc.Dropdown(id="bw-stable", options=[], value=[], multi=True, style={"display": "none"}),
            dcc.Dropdown(id="bw-qualified", options=[], value=[], multi=True, style={"display": "none"}),
        ])),
        html.Div(id="bwp7", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[6], style={"margin": "0 0 8px"}),
            html.Div(SELECT_INTRO, style={"fontSize": "13px", "color": "#51607a", "marginBottom": "6px"}),
            html.Div(style={"display": "flex", "gap": "8px", "alignItems": "center", "margin": "8px 0"}, children=[
                _bbtn("計算關係表與成績", "bw-sel-run", primary=True),
                html.Div(SELECT_PROMPT, id="bw-sel-prog", role="status", style={"fontSize": "13px"}),
            ]),
            dcc.Interval(id="bw-sel-poll", interval=500, disabled=True),
            html.Div(id="bw-sel-msg", className="pg-help", role="status"),  # 錯誤才是紅字（_bw_sel_start）
            html.H5("參數與化驗值的關係", style={"marginTop": "12px"}),
            html.Div(id="bw-sel-relation"),
            html.H5("成績（依時間考）", style={"marginTop": "16px"}),
            html.Div(id="bw-sel-scores"),
            html.H5("專家調整：勾選要用的指標", style={"marginTop": "16px"}),
            html.P(EXPERT_HELP, className="pg-help"),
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
            dcc.Checklist(id="bw-sel-features", options=[], value=[], inline=True,
                          style={"fontSize": "13px", "maxHeight": "180px", "overflowY": "auto"}),
            html.Div(id="bw-sel-dirty", className="pg-help", role="status"),  # 建好模型後又改勾選（修正回合 F14）
            _bbtn("重新評分", "bw-sel-rescore"),
            html.H5("建立模型", style={"marginTop": "16px"}),
            # AF5b 修正回合 F6 跟著改（說明照實）：不列入推薦的專家組不預設勾它；修正回合 2 第 4 點：沒有推薦時是「全部」（default_group）
            html.Div("用下面選的那一組指標、只用建模用的批建模（第⑥關確認過的合格基準裡、分割點以前的批；和驗證批共用製程資料"
                     "的除外）。按「計算關係表與成績」後預設推薦的那一組（沒有推薦時是「全部」），按「重新評分」後預設你剛評的那一組（它"
                     "不列入推薦、又有推薦的組時，預設推薦的那一組）。",
                     style={"fontSize": "13px", "color": "#51607a", "marginBottom": "6px"}),
            _labeled("採用哪一組建模", dcc.RadioItems(id="bw-sel-group", options=[], value=None, style={"fontSize": "13px"})),
            # 建好模型後又改選組（AF5b 修正回合 F8）：放在選項正下方（修正回合 2 第 5 點；勾選那條 bw-sel-dirty 留在勾選清單下面）
            html.Div(id="bw-sel-group-dirty", className="pg-help", role="status"),
            _bbtn("建立模型", "bw-fit", primary=True),
            html.Div(id="bw-fit-pending", className="pg-help", role="status"),
            dcc.Loading(html.Div(id="bw-fit-out", role="status", style={"marginTop": "8px", "fontSize": "13px"}), delay_show=0),
        ])),
        html.Div(id="bwp8", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[7], style={"margin": "0 0 8px"}),
            html.Div(style={"display": "flex", "gap": "8px", "flexWrap": "wrap"}, children=[
                dcc.Input(id="bw-tstart", type="text", placeholder="測試起（須晚於建模資料）", style={"width": "240px"}),
                dcc.Input(id="bw-tend", type="text", placeholder="測試迄（可留空）", style={"width": "200px"}),
                _bbtn("評分", "bw-score-btn", primary=True),
            ]),
            html.Div(id="bw-msg8", style={"fontSize": "13px", "marginTop": "6px"}),
            html.Div(id="bw-test-help", className="pg-help"),
            _bbtn("返回基準選取", "bw-back-golden"),
        ])),
        html.Div(id="bwp9", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[8], style={"margin": "0 0 8px"}),
            wb.notice('最後一步：保存這次分析', '先查看結果，再按頁尾「保存分析並完成」。模型、設定及驗證結果會保留，回「歷史分析」可再次查看；這不會啟動現場監控。'),
            dcc.Input(id='bw-analysis-name', type='text', placeholder='分析名稱（選填，如 A 產品回歸驗證）', maxLength=100),
            html.Div(id='bw-finish-message', role='status', className='pg-inline-feedback'),
            html.Div(id="bw-score-summary"),
            html.Label("選擇批次查看證據", htmlFor="bw-inspect"),
            dcc.Dropdown(id="bw-inspect", options=[], placeholder="評分後選擇批次", clearable=False),
            dcc.Graph(id="bw-scoregraph", config={"displayModeBar": False}),
            html.Div("點上圖任一批 → 展開該批細節（粗→細）", style={"fontSize": "12px", "color": "#51607a"}),
            html.Div(id="bw-detail", style={"marginTop": "8px"}),
        ])),
    ]
    return [
        dcc.Store(id="bw-step", data=1),
        dcc.Store(id="bw-q1"), dcc.Store(id="bw-machine"), dcc.Store(id="bw-cut-token"),
        dcc.Store(id="bw-job"), dcc.Store(id="bw-model"), dcc.Store(id="bw-score-token"),
        dcc.Store(id="bw-reviewed"), dcc.Store(id="bw-intervals", data=EMPTY_INTERVALS), dcc.Store(id="bw-draft"),
        dcc.Store(id="bw-line-auto"),
        dcc.Store(id="bw-gold"), dcc.Store(id="bw-gold-why", data={}),  # 第⑥關：確認結果；排除的批 → 原因（AF4）
        dcc.Store(id="bw-select"),  # 第⑦關：關係表與成績的背景計算 token（AF5a）
        dcc.Store(id="bw-sel-start"),  # 第⑦關：專家那一組從哪一組出發（AF5b，「帶入這一組的指標」記下）
        html.Div(style={"display": "flex", "justifyContent": "space-between", "alignItems": "center"}, children=[
            html.Div([html.H2("訓練批次品質模型 · 逐步設定"),
                      html.P("每一筆例行化驗值配它之前一段製程資料當一批，挑合格批次、整理每批特徵，再建立品質預測模型與驗證。",
                             className="pg-help"),
                      html.P("完成後：模型與驗證報告保存在「歷史分析」，不會替換監控中的模型。", className="pg-help"),
                      wb.button('改用簡易批次訓練', 'bw-quick'),
                      html.Details([
                          html.Summary("查看流程與使用時機（原九步訓練）"),
                          html.P("這就是原本的九步批次訓練，第①～④關改成以化驗切批：選資料與化驗項目、看整段資料框出要用的期間、"
                                 "選參數、切批；之後確認合格基準、訓練模型，再驗證；最後按「保存分析並完成」保留結果。"),
                          html.P("這一版第⑧關還不能驗證以化驗切批建的模型（之後的版本會改成自動用依時間最後 2 成的批驗證），"
                                 "所以還不能保存這種模型。簡易批次訓練照舊用固定分鐘數切批。兩者不會自動互相帶入尚未保存的設定。"),
                      ], className="pg-optional-tools pg-help")]),
        ]),
        html.Div([html.Aside(html.Ol(id="bw-stepbar", className="pg-stepper")),
            html.Div([wb.notice("本步要完成什麼", html.Div(id="bw-step-help")), *panels,
                      html.Div(id="bw-navmsg", className="pg-inline-feedback", role="status"),
                      html.Div([_bbtn("上一步", "bw-prev"), html.Span(id="bw-next-hint", className="pg-form-help"),
                                _bbtn("下一步", "bw-next", primary=True)], className="pg-wizard-footer")],
                     className="pg-wizard-content")], className="pg-wizard-grid"),
    ]


# ---------- callbacks（薄殼） ----------

def register(app) -> None:
    """把精靈 callbacks 掛上 app（demo_app 呼叫）。"""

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
               + (f"（另有無效值代碼 {q1['n_invalid']:,} 筆）" if q1["n_invalid"] else "") + f"。{cadence}")
        unit_note = [html.Div(f"以下時間的單位是「{q1['unit']}」（例行間隔 1 小時以上用小時，以下用分鐘）。設定都是暫定，"
                              "可以改；一改，下面的批數就重算。"),
                     html.Div(zone_note(q1["timezone"], demo=q1["kind"] == "demo"))]
        return (q1, msg, popts, list(src.x_columns), topts, list(src.x_columns[:1]),
                s["cadence"], s["extent"], s["window"], s["delay"], s["tol"], s["perparam"], unit_note,
                {"modeling": [], "excluded": []}, "", "")

    @app.callback(Output("bw-machine", "data"), Input("bw-machine-radio", "value"), prevent_initial_call=True)
    def _bw_machine(v):
        return v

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
        summary = html.Div([*[html.P(line) for line in bo.counts_lines(res)], *warning_notes(res)])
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
                  State("bw-cut-token", "data"), State("bw-gold-chart", "selectedData"), State("bw-gold-excluded", "value"),
                  State("bw-gold-why", "data"), State("bw-reviewed", "data"), State("bw-q1", "data"),
                  prevent_initial_call=True)
    def _bw_gold_edit(_out, _in, _filter, _unstable, tok, selected, excluded, why, reviewed, q1):
        """排除框選的批、加回框選的批、依化驗值篩選、排除曲線不平穩的批：只改排除清單，不會替人確認（設計 §2.5「按了只是幫忙
        排除，人確認後才算」）。成功的訊息照一般說明的樣式，錯誤才紅字（AF3 留給 AF4）。框選用過就清掉，下一次不會誤用舊的框。
        重新掛上的按鈕（值 0）不是點擊。"""
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return no_update, no_update, no_update, no_update
        action = ctx.triggered_id
        try:
            out, reasons, text = gold_edit(action, tok, selected, excluded, why, reviewed, q1)
        except (ValueError, CacheMiss) as e:
            return no_update, no_update, html.Span(str(e), className="pg-inline-feedback"), no_update
        return out, reasons, text, (None if action in ("bw-gold-box-out", "bw-gold-box-in") else no_update)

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

    @app.callback(Output("bw-eligible-summary", "children"), Input("bw-gold", "data"), Input("bw-cut-token", "data"))
    def _bw_gold_result(gold, tok):
        """確認後的結果（或還沒確認的說明）：建模用與驗證用、驗證期人工排除、共用製程資料的批、段、批數提醒。"""
        try:
            items = gold_result(tok, gold)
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
        except Exception as e:
            return None, f"無法切批：{e}", [], [], [], None, ""
        opts = [{"label": f"P{i + 1}", "value": i} for i in range(len(c["spans"]))]
        # 切出 0 個可用的批時不打勾，和第④關的守門一樣叫人回第②關（修正回合 F13）
        head = (f"✓ 切出 {len(c['spans'])} 個可用的批，全部帶到第⑥關當候選。" if c["spans"]
                else ZERO_CUT_TEXT.format(mark="⚠ "))
        msg = html.Div([html.P(head, style={"fontWeight": 600}),
                        html.P(rule_text(c, q1["unit_minutes"], q1["unit"]), className="pg-help"),
                        *[html.P(line) for line in bo.counts_lines(c)], *warning_notes(c)])
        ovopts = [{"label": p, "value": p} for p in c["params"]]
        return tok, msg, opts, [o["value"] for o in opts], ovopts, (c["params"] or [None])[0], cut_table(c)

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

    @app.callback(Output("bw-prog", "children"), Output("bw-poll", "disabled", allow_duplicate=True),
                  Output("bw-runcharts", "children"),
                  Input("bw-poll", "n_intervals"), Input("bw-chart-stat", "value"),
                  State("bw-job", "data"), State("bw-chart-scale", "value"),
                  prevent_initial_call=True)
    def _bw_poll(_n, chart_stat, job, scale="same"):
        j = _JOBS.get(job or -1)
        if not j and job is not None:  # 被擠掉了：停止輪詢並說明，不要一直顯示「計算中」（設計 §2.11）
            return JOB_MISSING, True, no_update
        if not j:
            return no_update, no_update, no_update
        if j.get("error"):
            return f"轉換沒有完成：{j['error']}", True, no_update
        if not j["done"]:
            return f"計算中… {j['progress']}%", False, no_update
        return "✓ 100%", True, run_charts(j, chart_stat or "mean", scale or "same")

    @app.callback(Output("bw-runcharts", "children", allow_duplicate=True), Input("bw-chart-scale", "value"),
                  State("bw-chart-stat", "value"), State("bw-job", "data"), prevent_initial_call=True)
    def _bw_chart_scale(scale, chart_stat, job):
        """切換「同一刻度／各自縮放」（試用回報 R-25 ①）：只重畫小倍數圖；轉換還沒完成時不動。"""
        j = _JOBS.get(job or -1)
        if not j or not j.get("done") or j.get("error"):
            return no_update
        return run_charts(j, chart_stat or "mean", scale or "same")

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
        """「計算關係表與成績」（前處理、關係表、系統的三組與推薦）或「重新評分」（勾選的那一組＝專家組；關係表與系統的三組沿用；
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
                    FIT_RESCORED if st.get("kind") == "rescore" else FIT_AFTER_TABLE)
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
                  Input("bw-sel-poll", "n_intervals"), State("bw-select", "data"), prevent_initial_call=True)
    def _bw_sel_poll(_n, sel):
        """輪詢第⑦關的背景計算：算的時候寫進度；算完畫關係表與成績。「計算關係表與成績」算完時，勾選框列出全部指標（疑似重複的
        標出來）、預設勾「全部」那一組（整批勾選的統計量下拉、「從哪一組出發」也跟著換）；「重新評分」不動勾選（不能把分析師的勾選蓋回
        全部）。「採用哪一組建模」列出有指標的組，預設見 ``default_group``（AF5b）。沒有成績（批數太少）時建模區改寫 FIT_NO_SCORES
        （不寫「看過成績後」）。找不到（被擠掉）時停止輪詢並說明。算完（或找不到）時兩顆鈕恢復、「還在算」之類的紅字清掉（AF5a 修正
        回合 F5）。"""
        st = _SELECT.get(sel) if sel is not None else None
        if st is None:
            if sel is None:
                return (no_update, True) + (no_update,) * 15
            return (SELECT_MISSING, True) + (no_update,) * 4 + (False, False, "") + (no_update,) * 8
        if not st["done"]:
            return (f"計算中… {st['progress']}%", False) + (no_update,) * 15
        prog: Any = (html.Span(f"沒有算完：{st['error']}", className="pg-inline-feedback") if st["error"]
                     else "✓ 完成（只用建模用的批）")
        fresh = st["kind"] == "table" and st.get("kept") is not None
        stats = stat_options(st) if fresh else no_update
        groups = st.get("groups") or {}
        picked = bool(st.get("groups")) and not st["error"]
        start = groups.get("all") or {}
        scored = [s for s in groups.values() if s is not None and s.get("available")]
        fit_note: Any = FIT_NO_SCORES if picked and not scored else no_update
        return (prog, True, relation_view(st), scores_view(st), feature_options(st) if fresh else no_update,
                list(start.get("features") or st["kept"]) if fresh else no_update, False, False, "", stats,
                (stats[0]["value"] if stats else None) if fresh else no_update,
                group_options(st) if picked else no_update, default_group(st) if picked else no_update,
                start_options(st) if fresh else no_update, ("all" if start.get("features") else None) if fresh else no_update,
                fit_note, "all" if fresh else no_update)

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
        s = ((st or {}).get("groups") or {}).get(start) if start in ("all", "pca", "stepwise") else None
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
        # 模型是用勾選框那一組建的：專家組，或還沒評過專家組時的「全部」（勾選框預設就是它）
        from_checklist = adopted == "expert" or (adopted == "all" and (fsel.get("groups") or {}).get("expert") is None)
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
            mtok = fit_from_job(job, tok, golden or [], stable_batches=stable, qualified_batches=qualified,
                                review_note=note or "", gold=gold, features=features)
            if summary is not None:
                _MODEL_META[mtok]["feature_select"] = summary
            m, feat_cols, _gx, _gy = _MODELS[mtok]
            lab = is_lab_model(mtok)
            # 修正回合 F7：批數照 AF4 的新行為寫；AF5a：模型種類寫白話（技術名稱放在工程細節）
            used = f"建模用 {m.n_golden_} 批" + ("（分割點以前、確認過的合格基準）" if lab else "")
            info = [html.Div(f"✓ 模型建立完成：{len(feat_cols)} 個指標、{used}。模型種類："
                             f"{MODEL_KIND_TEXT.get(m.mapping_kind, m.mapping_kind)}。", style={"color": _OK}),
                    # 最壞覆蓋依建模批數與折數算（AF1，Theorem 4）；無條件捨去，底線不往上進位；
                    # 批數不能被折數整除時是近似 → 寫「約」並明講真正的底線可能更低（統計驗證者推得 K=5、
                    # n<49 時最多高估約 9 個百分點，NOT VERIFIED；不寫「偏高」，免得被讀成覆蓋更高）；
                    # 理論值的前提（可交換）一併寫出
                    html.Div((f"✓ 可信帶：CV+（誠實最壞覆蓋{'約' if m.cv_.coverage_floor_is_approx else ''} "
                              f"≥{int(np.floor(m.cv_.coverage_floor * 100 + 1e-9))}%，依建模批數與折數計算"
                              + ("；批數不能被折數整除，這是近似值，批數少時真正的底線可能更低"
                                 if m.cv_.coverage_floor_is_approx else "")
                              + "）（批與批可交換時的理論值；前後批相關或製程有變化時，實際可能更低）"
                              if m.cv_.available
                              # AF5a：白話（原本「golden 批的有效 Y 不足 CV+ 門檻——Ŷ 無可信帶，僅點預測」）
                              else (f"⚠ 建模用的批不到 {DEFAULT.cv_plus_min_obs} 批，算不出可信範圍：只有預測值，沒有可信範圍。"
                                    if m.n_golden_ < DEFAULT.cv_plus_min_obs
                                    else "⚠ 算不出可信範圍（建模用的批分不出足夠的折）：只有預測值，沒有可信範圍。")),
                             style={"color": "#0f172a" if m.cv_.available else "#b45309"})]
            if m.reduced_:  # 修正回合 F7：白話（原本「X* 高維小 n：已預投影…」）
                info.append(html.Div(f"⚠ 每批特徵 {len(feat_cols)} 欄、建模用只有 {m.n_golden_} 批（批數相對特徵太少）：檢查新批有沒有"
                                     f"超出建模範圍時，先把特徵壓成 {m.r_} 個綜合方向再算，所以看不出是哪個參數把那一批推出範圍"
                                     + ("；壓成這幾個方向仍留不住大部分的變化，這項檢查的可信度下降，建議增加建模用的批"
                                        if m.degraded_ else "") + "。",
                            style={"color": "#b45309"}))
            if limit_is_zero(m.mspc_.spe_lim_):  # 容許浮點誤差（R-20 (a)；實際值約 1e-29，「== 0」永遠不成立）
                info.append(wb.notice(SPE_ZERO_TITLE, SPE_ZERO_REDUCED.format(r=m.r_) if m.reduced_ else SPE_ZERO_TEXT,
                                      'warning'))  # 白話、原因寫對（AF5a 修正回合 F14）
            # AF5a：以化驗切批的模型這一版在第⑧關驗證不了，不叫人「前往測試區間」（固定時長的舊路照舊）；沒有成績時不寫「上面的
            # 成績…」（修正回合 F11）
            scored = bool(summary and summary["scores"].get("available"))
            info.append(html.P(LAB_FIT_DONE + (LAB_FIT_SCORED if scored else LAB_FIT_UNSCORED) if lab
                               else '建模已完成，請按下方「前往測試區間 →」。', className='pg-help'))
            info.append(html.Details([html.Summary("工程細節"),
                                      html.P(f"模型：{MODEL_KIND_TECH.get(m.mapping_kind, m.mapping_kind)}；照建模用的批數與"
                                             "指標數選" + ("，和第⑦關評分時同一種。" if lab else "。"))],
                                     className="pg-optional-tools pg-help"))
            return mtok, html.Div(info)
        except Exception as e:
            return None, wb.notice("建模未完成", str(e), "warning")

    @app.callback(Output("bw-score-token", "data"), Output("bw-msg8", "children"),
                  Output("bw-score-summary", "children"), Output("bw-scoregraph", "figure"),
                  Input("bw-score-btn", "n_clicks"),
                  State("bw-q1", "data"), State("bw-machine", "data"), State("bw-tstart", "value"),
                  State("bw-tend", "value"), State("bw-model", "data"),
                  State("bw-params", "value"), State("bw-stats", "value"), State("bw-trim", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("score"))
    def _bw_score(_, q1, machine, ts, te, mtok, params, stats, trim):
        """⑧ 評分。以化驗切批建的模型這一版白話擋下、不重切（主代理 2026-11-01 擇定）。AF3 拿掉「每批分鐘數」元件後，
        批長改讀模型記的（舊的固定時長模型這一版已不會從精靈來）。"""
        if is_lab_model(mtok):
            return None, LAB_TEST_TEXT, "請完成評分後查看結果。", go.Figure()
        try:
            bmin = _MODEL_META[mtok]["transform"]["batch_minutes"]
            stok = score_test_interval(q1["name"], machine, ts or None, te or None, bmin, mtok,
                                       params, stats, float(trim or 0))
            res = _SCORES[stok]
            cards = result_summary(res)
            return stok, "✓ 評分完成", cards, score_figure(res)
        except Exception as e:
            return None, f"評分未完成：{e}", "請完成評分後查看結果。", go.Figure()

    @app.callback(Output("bw-detail", "children"),
                  Input("bw-scoregraph", "clickData"), Input("bw-inspect", "value"), State("bw-score-token", "data"),
                  prevent_initial_call=True)
    def _bw_detail(click, selected, stok):
        res = _SCORES.get(stok) if stok is not None else None
        if res is None:
            return ""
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
            g3_cause = f"⚠ {b['g3_ad_top']}（{b['g3_ad_reason']}；leverage {b['leverage']:.3f}）"
        else:
            g3_cause = f"域內未觸發（leverage {b['leverage']:.3f}，Ŷ 在範圍）"
        rows = [("時間", res["batch_start_times"][i][:16]),
                ("Ŷ（虛擬量測）", f"{b['yhat']:.3f}　可信帶 {band}"),
                ("實際 Y", f"{y_obs:.3f}" if y_obs is not None and np.isfinite(y_obs) else "未量測"),
                ("T² / 限", f"{b['t2']:.2f} / {s['t2_lim']:.2f}" + ("　⚠ 超限" if b["t2_over"] else "")),
                ("SPE / 限", f"{b['spe']:.2f} / {s['spe_lim']:.2f}" + ("　⚠ 超限" if b["spe_over"] else "")),
                ("GSI", f"{b['gsi']:.2f}"),
                ("X 參數範圍（T²/SPE）", "域內；預測仍須對照下列適用域及可信帶" if b["yhat_reliable"] else "超出建模範圍，先確認預測是否可採信"),
                ("G2 哪個參數推動 Ŷ", g2_cause),
                ("G3 哪個參數推出域", g3_cause)]
        return _card([html.Div(f"批 P{i + 1} 細節", style={"fontWeight": 500, "marginBottom": "6px"}),
                      html.Table([html.Tr([html.Td(k, style={"color": "#51607a", "padding": "2px 10px 2px 0"}),
                                           html.Td(v)]) for k, v in rows], style={"fontSize": "13px"})])

    @app.callback(Output("bw-step", "data"), Output("bw-navmsg", "children"),
                  Input("bw-next", "n_clicks"), Input("bw-prev", "n_clicks"), Input("bw-back-golden", "n_clicks"),
                  State("bw-step", "data"), State("bw-q1", "data"), State("bw-machine", "data"),
                  State("bw-params", "value"), State("bw-cut-token", "data"), State("bw-job", "data"),
                  State("bw-model", "data"), State("bw-score-token", "data"),
                  State("bw-stable", "value"), State("bw-qualified", "value"), State("bw-review-note", "value"),
                  State("bw-reviewed", "data"), State('bw-batches', 'value'),
                  State("bw-line", "value"), State("bw-product", "value"), State("bw-part", "value"),
                  State("bw-draft", "data"), State("bw-gold", "data"),
                  prevent_initial_call=True)
    def _bw_nav(_n, _p, _g, step, q1, machine, params, cut, job, model, score, stable, qualified, note, reviewed, selected,
                line, product, part, draft_state, gold=None):
        if ctx.triggered_id == "bw-back-golden":  # 第④關已沒有「基準候選」勾選（修正回合 F8）
            return 4, BACK_GOLDEN_TEXT
        if ctx.triggered_id == "bw-prev":
            return max(1, (step or 1) - 1), ""
        if (step or 1) == 8 and is_lab_model(model):  # 這一版第⑧關不能驗證這種模型：只講這一句（修正回合 F8）
            return 8, LAB_TEST_TEXT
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
                 "quality_reviewed": confirmed, "model": model in _MODELS, "scored": score in _SCORES}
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
        scored_res = _SCORES.get(score) if score is not None else None
        scored = scored_res is not None and scored_res.get('_model_tok') == model
        # AF5a：以化驗切批的模型這一版在第⑧關驗證不了（LAB_TEST_TEXT），下一步的鈕不寫「前往測試區間」；固定時長的舊路照舊
        label = (('下一步 →' if is_lab_model(model) else '前往測試區間 →') if step == 7 and ready
                 else ('保存分析並完成' if step == 9 else '下一步 →'))
        # 修正回合 F11：已經算過關係表與成績（例如重新評分把模型清掉了）就不再叫人按「計算關係表與成績」
        first = '請先按「計算關係表與成績」看過成績，再按「建立模型」' if sel is None else '看過成績後，請按「建立模型」'
        st_sel = _SELECT.get(sel) if sel is not None else None
        if st_sel and st_sel.get("done") and st_sel.get("groups") and not any(
                s is not None and s.get("available") for s in st_sel["groups"].values()):
            first = '這次算不出成績（建模用的批太少），可以直接按「建立模型」'  # AF5a 留下的小字：沒有成績時不寫「看過成績後」
        hint = f'{first}，完成後即可繼續。' if step == 7 and not ready else f'步驟 {step} / 9'
        return (*styles, bar, _STEP_HELP[step - 1], step == 1, (step == 9 and not scored) or (step == 7 and not ready), label, hint)

    @app.callback(Output("bw-inspect", "options"), Output("bw-inspect", "value"), Input("bw-score-token", "data"))
    def _inspection_choices(stok):
        res = _SCORES.get(stok) if stok is not None else None
        if res is None:
            return [], None
        batches = res["batches"]
        options = [{"label": f"P{i + 1} · " + ("需要確認" if b.get("anomaly") or b.get("g3_ad_alarm") else "查看證據"), "value": i}
                   for i, b in enumerate(batches)]
        first = next((i for i, b in enumerate(batches) if b.get("anomaly") or b.get("g3_ad_alarm")), 0)
        return options, first if options else None

    @app.callback(Output("bw-tstart", "value"), Output("bw-test-help", "children"), Output("bw-score-btn", "disabled"),
                  Input("bw-model", "data"))
    def _test_start(model):
        """⑧ 帶入最早可測試時間。以化驗切批的模型這一版不驗證、不重切（主代理 2026-11-01 擇定）：只留 LAB_TEST_TEXT、
        「評分」停用（修正回合 F8：原本同時寫「請按「評分」」，按了又被擋）。"""
        meta = _MODEL_META.get(model) if model is not None else None
        if meta is None:
            return None, "建模完成後，這裡會帶入最早可測試時間。" if model is None else MODEL_MISSING, False
        transform = meta["transform"]
        if is_lab_transform(transform):
            return None, LAB_TEST_TEXT, True
        ds, _ = load_dataset(transform["dataset"])
        times = pd.to_datetime(ds.frame["timestamp"])
        future = times[times > pd.Timestamp(meta["training_end"])]
        if future.empty:
            return None, "沒有較晚資料可測試。請按「返回基準選取」減少基準批次，或重新載入更多歷史資料。", False
        return (future.iloc[0].isoformat(), f"測試資料必須晚於 {meta['training_end']}。已帶入下一個可用時間；仍須確認所選機台有資料。",
                False)

    @app.callback(Output("bw-msg8", "children", allow_duplicate=True),
                  Input("bw-model", "data"), Input("bw-tstart", "value"), Input("bw-tend", "value"),
                  prevent_initial_call=True)
    def _bw_msg8_reset(model, _ts, _te):
        """⑧ 的設定一改就提示重新評分；以化驗切批的模型這一版不能評分，不寫「請按「評分」」（修正回合 F8）。"""
        return "" if is_lab_model(model) else "測試設定已更新，請按「評分」。"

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
                      ("bw-prog", "children", "請按「轉換計算」。")])
    invalidate_stage([("bw-job", "data"), ("bw-batches", "value")],
                     [("bw-reviewed", "data", None), ("bw-dqi-out", "children", "請按「檢查資料」。"),
                      ("bw-auto-summary", "children", ""), ("bw-apply-auto", "disabled", True)])
    # AF4（設計 §2.5）：確認合格基準之後再改排除、確認依據或重做資料檢查，確認就失效（不能拿舊的確認去建模）；確認一改，模型就
    # 要重建。確認人欄不在這裡（修正回合 F4，主代理擇定）：它照頁首的目前使用者帶入，閒置 30 分鐘時頁首清空、這一欄跟著清空，
    # 在這裡就會默默清掉已確認的合格基準與模型；確認結果本身已記下確認人（確認當下仍必填，confirm_gold）
    invalidate_stage([("bw-gold-excluded", "value"), ("bw-review-note", "value"), ("bw-reviewed", "data")],
                     [("bw-gold", "data", None), ("bw-gold-confirm-msg", "children", "")])
    # AF5a（設計 §2.6）：第⑦關的關係表與成績只對這一次確認的建模用的批成立——確認一改（或清掉），關係表、成績、勾選一起清掉，
    # 模型也清掉；重新算成績（bw-select 換了）時模型也清掉：模型要用看過成績的那一組重建（第⑤關重新轉換會經資料檢查清掉確認）
    # 修正回合 F5：算到一半確認被改時，停用的兩顆鈕也要恢復（輪詢停了，不會再替它們恢復）。F11：建模區的字由 _bw_sel_start 寫
    # （重新評分時「成績改了…」），bw-select 的失效鏈只清模型，不然會把那句蓋回 FIT_PROMPT
    invalidate_stage([("bw-gold", "data")],
                     [("bw-model", "data", None), ("bw-fit-out", "children", FIT_PROMPT), ("bw-select", "data", None),
                      ("bw-sel-poll", "disabled", True), ("bw-sel-prog", "children", SELECT_PROMPT),
                      ("bw-sel-msg", "children", ""), ("bw-sel-relation", "children", ""),
                      ("bw-sel-scores", "children", ""), ("bw-sel-features", "options", []),
                      ("bw-sel-features", "value", []), ("bw-sel-run", "disabled", False),
                      ("bw-sel-rescore", "disabled", False), ("bw-sel-stat", "options", []),
                      ("bw-sel-stat", "value", None), ("bw-sel-group", "options", []), ("bw-sel-group", "value", None),
                      ("bw-sel-from", "options", []), ("bw-sel-from", "value", None), ("bw-sel-start", "data", None)])
    invalidate_stage([("bw-select", "data")], [("bw-model", "data", None)])
    # bw-msg8 的提示改由 _bw_msg8_reset 寫（以化驗切批的模型不寫「請按「評分」」；修正回合 F8）
    invalidate_stage([("bw-model", "data"), ("bw-tstart", "value"), ("bw-tend", "value")],
                     [("bw-score-token", "data", None), ("bw-score-summary", "children", "請以目前設定完成評分。"),
                      ("bw-scoregraph", "figure", go.Figure), ("bw-detail", "children", "")])
