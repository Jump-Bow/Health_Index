"""batch-AVM 9 步建模精靈（INC-5，呈現殼）。

9 步（2026-11 AF3 起第①～④關以化驗切批；設計 docs/handoff/designs/analyst_flow/design_v1.md 第四版 §2.0～§2.3）：
①選資料與標籤（資料來源、機台、化驗項目、線別／產品別／料號別）→ ②整段資料總覽（框選建模區間與排除區間、切批設定，
一改就重算每段幾批）→ ③挑製程參數 → ④切批結果（每一筆化驗一列：用或不用、為什麼；疊圖）→ ⑤轉換 Indicator
（[param×stat]，惰性計算+進度）→ ⑥DQI 資料品質/完整度 → ⑦建映射模型 → ⑧選測試時間區間 → ⑨映射與監控結果
（GSI/可信度 CP-band/隱性飄移，點擊下鑽粗→細）。

架構：本檔為**呈現殼**——計算全在已單元測試的 batch_avm/*（selection/quality/mapping/lab_batches/recipe）與
preprocess/batch_features；callback 為薄殼、核心為本檔可直呼的純函數（tests/test_batch_wizard.py、
tests/test_batch_wizard_lab.py）。以化驗切批一律經 ``recipe.apply_recipe``（W3a §4.9 不變式 3）。
「轉換計算」採 **thread + dcc.Interval 輪詢**（使用者定案的輕量進度方案）；模型/評分等不可 JSON
物件放模組級快取、dcc.Store 只放 token。快取有上限、最近最少用的先擠掉（設計 §2.11）。與現行 5 步精靈並存（Rule 3）。
第⑤～⑨關這一版沿用；第⑧關遇到以化驗切批建的模型白話擋下（它會用固定時長重切測試區間），AF6 改成依時間自動驗證
（主代理 2026-11-01 擇定）。呈現一律稱「可信度（CP-band）」，不得稱 RI。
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
from health_index.batch_avm import lab_batches as lb
from health_index.batch_avm.attribution import domain_exit_attribution, y_event_attribution
from health_index.batch_avm.lab_source import lab_source
from health_index.batch_avm.mapping import fit_batch_model, score_batches
from health_index.batch_avm.quality import batch_quality_view, golden_eligibility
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

# 快取被擠掉的 token 和「還沒做」分不出來，訊息要兩種情況都說得通（設計 §2.11；主代理 2026-11-01 擇定 e）
CUT_MISSING = "找不到這份切批結果：可能還沒切批，或同時開了太多份分析、較早的已被釋放。請回第④關重新切批。"
JOB_MISSING = ("找不到這份每批特徵的轉換計算：可能還沒按「轉換計算」，或同時開了太多份分析、較早的已被釋放。"
               "請回第⑤關重新按「轉換計算」。")
MODEL_MISSING = "找不到這個模型：可能還沒建模，或同時開了太多份分析、較早的已被釋放。請回第⑦關重新建立模型。"
SCORE_MISSING = "找不到這次評分：可能還沒評分，或同時開了太多份分析、較早的已被釋放。請回第⑧關重新評分。"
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
NO_ZONE_TEXT = ("這份資料版本沒有記錄時區（原檔時間有寫時差時可以不選），判斷不出每天幾點取樣；請到資料管理用原檔"
                "重新保存，並選「原始時間的時區」（會成為新的資料版本，舊的不變）。")
DELAY_HELP = ("可能差 4～8 小時（待確認），可在這裡調整。設了延遲，每一批的時窗整段往前移這麼久"
              "（那份樣品大約是在取樣前這麼久通過製程的）。")
BOX_NOTE = ("框選框的是每一批的時窗（化驗前那一段製程資料），不是化驗點：一批的時窗要整段落在建模區間裡才用，碰到排除區間"
            "就不用；設了延遲時，框的迄之後延遲那麼久以內取樣的化驗也會用到。排除一段時間會影響時窗碰到它的每一批，例如每批 "
            "24 小時時，排除一整天會影響 2 批（那天取樣的，和隔天時窗涵蓋那天的）。沒有框建模區間時，整份資料都算建模區間。")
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
    （化驗批沒有固定的分鐘數；第⑧、⑨關靠它認出以化驗切批的模型）、cut_kind、配方（recipe，之後 AF4／AF6 用）。
    參數依資料的欄序排（勾選的先後不影響配方，Rule 5）。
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
    """⑤ 指標轉換核心：X*=[param×stat]（含進度回呼）。回 {cells, xs_cols, xs}。"""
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
    return {"cells": cells, "xs_cols": feat_cols, "xs": xs, "cut_tok": cut_tok,
            "transform": {"version": 1, "params": cols, "stats": list(stats), "trim_pct": float(trim_pct),
                          "batch_minutes": c["batch_minutes"], "dataset": c["dataset"], "machine": c["machine"]}}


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
    suggested, excluded = [], {}
    for i in sorted(set(selected or [])):
        s, e = _trim_span(*c['spans'][i], float(trim_pct) / 100.0)
        X = c['X'][s:e][:, cols]
        if not np.isfinite(X).all():
            excluded[i] = '有效 X 含缺值或非有限值'
        elif len(X) < DEFAULT.seg_min_len:
            excluded[i] = f'有效 X 少於 {DEFAULT.seg_min_len} 筆，無法自動判穩'
        else:
            spans = detect_steady_segments(X, method='ssd')
            if (0, len(X)) in spans:
                suggested.append(i)
            else:
                excluded[i] = '未找到涵蓋整批有效 X 的平穩段（可能有趨勢、變點或凍結）'
    return dict(suggested=suggested, excluded=excluded)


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


def fit_from_job(job_tok: int, cut_tok: int, golden_batches: list, *, stable_batches=None,
                 qualified_batches=None, review_note: str = "") -> int:
    """⑦ 建模：X*（⑤ 轉換結果）取 golden 批列 × 有限 y → fit，回 model token。

    Raises:
        ValueError: 轉換未完成、或 golden 批中有限 y 不足 2。
    """
    j = _JOBS.get(job_tok)
    if not j and job_tok is not None:  # 有 token 卻找不到：可能還沒算，或被擠掉了（設計 §2.11；AF3 擇定 e）
        raise ValueError(JOB_MISSING)
    if not j or not j.get("done") or j.get("error"):
        raise ValueError("請先完成 ⑤ 轉換計算")
    if j.get("cut_tok") != cut_tok:
        raise ValueError("轉換資料來源 source 與目前切批不一致，請重新轉換")
    c = _CUT[cut_tok]
    xs = j["xs"]
    feat_cols = j["xs_cols"]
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
    return tok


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
            5: (("converted", "請先完成「轉換計算」"),), 6: (("quality_reviewed", "請分別確認穩態、品質合格與確認依據"),),
            7: (("model", "請先按「建立模型」"),),
            8: (("scored", "請先完成 ⑧ 的「評分」"),)}
    for key, msg in need.get(step, ()):
        if not flags.get(key):
            return step, msg
    return min(step + 1, 9), ""


def score_figure(res: dict) -> go.Figure:
    """⑨ 每批監控圖：T²/limit 與 SPE/limit 比值（>1=超限）+ 異常標記；點擊下鑽。"""
    s = res["summary"]
    n = len(res["batches"])
    xs = list(range(1, n + 1))
    def ratios(key):
        limit = s[f'{key}_lim']
        return [b[key] / limit for b in res['batches']] if np.isfinite(limit) and limit > 0 else [None] * n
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
                "⑥ 確認合格基準", "⑦ 訓練品質模型", "⑧ 驗證後段資料", "⑨ 查看結果並保存")

_STEP_HELP = ("選資料來源、機台與化驗項目，填線別、產品別、料號別，再按「載入這份資料」。",
              "看整段資料，框出要用的期間與要排除的例外；切批設定也在這裡，一改就重算每段有幾批。",
              "選擇要分析的製程參數；之後的每批特徵、模型與品質檢查使用相同參數。",
              "按「切批」：每一筆例行化驗值配它之前一段製程資料當一批；每一筆化驗都列出用或不用、為什麼。",
              "將每批曲線整理成平均值、波動等特徵，讓模型可以學習。按「轉換計算」後等待完成。", "先檢查資料，再分別確認穩態與品質合格。兩者都確認才可納入基準。",
              "使用已確認的基準建立模型。這裡的批次模型供分析測試，尚未發布到現場。",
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
            html.Div("勾選需要的統計指標，再按「轉換計算」。完成後可切換指標查看批次差異。",
                     style={"fontSize": "13px", "color": "#51607a"}),
            dcc.Checklist(id="bw-stats", value=["mean", "std"], inline=True, style={"fontSize": "13px"},
                          options=[{"label": f" {s}", "value": s} for s in _STATS_ALL]),
            html.Div(style={"display": "flex", "gap": "8px", "alignItems": "center", "margin": "8px 0"}, children=[
                _bbtn("轉換計算", "bw-convert", primary=True),
                html.Div(id="bw-prog", style={"fontSize": "13px"}),
            ]),
            dcc.Interval(id="bw-poll", interval=500, disabled=True),
            dcc.Dropdown(id="bw-chart-stat", options=[], style={"width": "180px"}),
            html.Div(id="bw-runcharts"),
        ])),
        html.Div(id="bwp6", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[5], style={"margin": "0 0 8px"}),
            html.Div("先檢查資料，再核對哪些批次生產穩定、品質合格。沒有品質量測的批次不能直接當作正常。",
                     style={"fontSize": "13px", "color": "#51607a", "marginBottom": "6px"}),
            html.Details([
                html.Summary("資料檢查與品質合格有什麼不同？"),
                html.P("資料品質檢查（DQI）確認製程參數是否可用；平穩候選只是曲線較平穩的資料。兩者都不能取代檢驗或放行紀錄，仍須分別確認穩態與品質合格。"),
            ], className="pg-optional-tools pg-help"),
            _bbtn("自動檢查資料與尋找平穩候選", "bw-dqi-btn", primary=True),
            dcc.Loading(html.Div(id="bw-dqi-out", style={"marginTop": "8px"}), delay_show=0),
            html.Div(id="bw-auto-summary", className="pg-help", role="status"),
            _bbtn("確認並採用自動平穩候選", "bw-apply-auto"),
            html.H5("對照時間與曲線選取", style={"marginTop": "20px"}),
            html.P("灰線為原始資料，深灰為第④關切出的可用批（有效 X），藍線為自動平穩候選，綠線為已確認穩態。可拖曳圖下時間軸"
                   "縮小範圍。", className="pg-help"),
            dcc.Dropdown(id="bw-quality-param", options=[], clearable=False, placeholder="選擇要看的製程參數"),
            dcc.Graph(id="bw-quality-trend", config={"displayModeBar": False}),
            dcc.Dropdown(id="bw-review-batch", options=[], clearable=False, placeholder="查看批次的實際時間與量測"),
            html.Div(id="bw-review-detail", className="pg-help"),
            html.Div([
                dcc.Input(id="bw-select-start", type="text", placeholder="選取起：YYYY-MM-DD HH:MM"),
                dcc.Input(id="bw-select-end", type="text", placeholder="選取迄：YYYY-MM-DD HH:MM"),
                _bbtn("確認此時間內批次為穩態", "bw-apply-time"),
            ], className="pg-toolbar"),
            html.P("時間選取只納入整批落在起訖時間內、第④關切出的可用批；也可在下方逐批調整。", className="pg-help"),
            html.Div(id="bw-selection-message", className="pg-inline-feedback", role="status"),
            html.Div("已確認為穩態的批次（依製程紀錄判定）："),
            dcc.Dropdown(id="bw-stable", options=[], value=[], multi=True),
            html.Div("已確認品質合格的批次（依檢驗或放行紀錄判定，DQI 通過不等於合格）："),
            dcc.Dropdown(id="bw-qualified", options=[], value=[], multi=True),
            dcc.Input(id="bw-review-note", type="text", placeholder="確認依據／紀錄編號與確認人", style={"width": "100%"}),
            _bbtn("已核對紀錄：確認所選穩態批次品質合格", "bw-confirm-quality"),
            html.P("此按鈕是你的人工確認；自動平穩與 DQI 均不會代替產品品質放行。", className="pg-help"),
            html.Div(id="bw-eligible-summary", className="pg-help", role="status"),
        ])),
        html.Div(id="bwp7", style={"display": "none"}, children=_card([
            html.H4(_STEP_TITLES[6], style={"margin": "0 0 8px"}),
            html.Div("只使用已確認穩態、品質合格且具有有效量測的基準批次。完成後查看模型限制，再進行歷史驗證。",
                     style={"fontSize": "13px", "color": "#51607a", "marginBottom": "6px"}),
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
        return options, (no_update if chosen == value else chosen)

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

    @app.callback(Output("bw-stable", "options"), Output("bw-qualified", "options"),
                  Output("bw-stable", "value"), Output("bw-qualified", "value"), Output("bw-review-note", "value"),
                  Output('bw-selection-message', 'children'),
                  Input("bw-cut-token", "data"), Input("bw-batches", "value"), Input("bw-trim", "value"))
    def _bw_review_options(tok, selected, trim):
        # 快取有上限：查在不在和拿出來之間可能被擠掉，所以不先查、直接拿（修正回合 F14；以下各 callback 同）
        try:
            rows = batch_review_rows(tok, float(trim or 0)) if tok is not None else []
        except CacheMiss:
            rows = []
        opts = [{"label": f"P{i + 1}｜{rows[i]['start'].replace('T', ' ')} ～ {rows[i]['end'].replace('T', ' ')}"
                          + ('｜有 Y' if rows[i]['y'] is not None else '｜未量測'), "value": i} for i in (selected or [])] if rows else []
        return opts, opts, [], [], "", ""

    @app.callback(Output('bw-quality-param', 'options'), Output('bw-quality-param', 'value'),
                  Output('bw-review-batch', 'options'), Output('bw-review-batch', 'value'),
                  Output('bw-select-start', 'value'), Output('bw-select-end', 'value'),
                  Input('bw-cut-token', 'data'), Input('bw-batches', 'value'), State('bw-params', 'value'))
    def _bw_review_controls(tok, selected, params):
        if tok is None or not selected:
            return [], None, [], None, '', ''
        try:
            rows = batch_review_rows(tok, 0)
        except CacheMiss:
            return [], None, [], None, '', ''
        indices = sorted(set(selected))
        opts = [{'label': f"P{i+1}｜{rows[i]['start'].replace('T', ' ')}", 'value': i} for i in indices]
        return ([{'label': p, 'value': p} for p in params], params[0] if params else None, opts, indices[0],
                rows[indices[0]]['start'].replace('T', ' '), rows[indices[-1]]['end'].replace('T', ' '))

    @app.callback(Output('bw-quality-trend', 'figure'), Output('bw-review-detail', 'children'),
                  Output('bw-auto-summary', 'children'), Input('bw-cut-token', 'data'),
                  Input('bw-quality-param', 'value'), Input('bw-review-batch', 'value'),
                  Input('bw-trim', 'value'), Input('bw-batches', 'value'), Input('bw-stable', 'value'),
                  Input('bw-reviewed', 'data'))
    def _bw_review_preview(tok, param, batch, trim, selected, stable, reviewed):
        if tok is not None and tok not in _CUT:  # 有 token 卻找不到：可能還沒切批，或被擠掉了（設計 §2.11）
            return go.Figure(), CUT_MISSING, '請先執行自動檢查。'
        if tok is None or not param:
            return go.Figure(), '請先完成切批。', '請先執行自動檢查。'
        reviewed = reviewed if (reviewed or {}).get('cut') == tok else {}
        suggested = reviewed.get('suggested', [])
        try:
            fig = quality_timeline_figure(tok, param, float(trim or 0), selected, suggested, stable)
            rows = batch_review_rows(tok, float(trim or 0))
        except CacheMiss:  # 查過之後才被擠掉
            return go.Figure(), CUT_MISSING, '請先執行自動檢查。'
        row = rows[batch] if isinstance(batch, int) and 0 <= batch < len(rows) else None
        detail = (f"P{batch+1}｜原批 {row['start']} ～ {row['end']}；有效 X {row['x_start']} ～ {row['x_end']}；"
                  + (f"整批量測 Y 平均 {row['y']:.4g}" if row['y'] is not None else '本批未量測 Y')) if row else '請選批次查看實際範圍。'
        if row:
            fig.add_vrect(x0=row['start'], x1=row['end'], fillcolor='#2563eb', opacity=.08, line_width=1)
        message = (f"自動找到 {len(suggested)} 批平穩候選（只在第④關切出的可用批裡找）。請對照曲線與紀錄確認後採用。"
                   if suggested else '未找到可自動選取的整批平穩候選；請查看原因、調整批長或依製程紀錄手動確認。') if reviewed else '請先執行自動檢查。'
        if row and reviewed.get('excluded'):
            reason = reviewed['excluded'].get(str(batch), reviewed['excluded'].get(batch))
            if reason:
                detail += f'；未自動建議：{reason}'
        return fig, detail, message

    @app.callback(Output('bw-stable', 'value', allow_duplicate=True), Output('bw-qualified', 'value', allow_duplicate=True),
                  Output('bw-selection-message', 'children', allow_duplicate=True),
                  Input('bw-apply-auto', 'n_clicks'), Input('bw-apply-time', 'n_clicks'), Input('bw-confirm-quality', 'n_clicks'),
                  State('bw-cut-token', 'data'), State('bw-batches', 'value'), State('bw-reviewed', 'data'),
                  State('bw-select-start', 'value'), State('bw-select-end', 'value'),
                  State('bw-stable', 'value'), State('bw-review-note', 'value'), prevent_initial_call=True)
    def _bw_apply_review(_a, _t, _q, tok, selected, reviewed, start, end, stable, note):
        if not ctx.triggered[0].get('value'):
            return no_update, no_update, no_update
        try:
            if tok not in _CUT:
                raise ValueError(CUT_MISSING if tok is not None else '請先完成切批')
            if ctx.triggered_id == 'bw-confirm-quality':
                if not (note or '').strip():
                    raise ValueError('請先填寫確認依據／紀錄編號與確認人，再按人工品質確認')
                confirmed = sorted(set(selected or []) & set(stable or []))
                if not confirmed:
                    raise ValueError('請先選取並確認穩態批次')
                return no_update, confirmed, f'已依你填寫的紀錄確認 {len(confirmed)} 批品質合格；無 Y 的批次仍不納入建模。'
            if ctx.triggered_id == 'bw-apply-auto':
                if (reviewed or {}).get('cut') != tok:
                    raise ValueError('請先執行目前資料的自動檢查')
                chosen = sorted(set(reviewed.get('suggested', [])) & set(selected or []))
                if not chosen:
                    raise ValueError('沒有可自動採用的候選；請對照曲線後手動確認')
            else:
                chosen = stable_batches_in_time(tok, selected or [], start, end)
                if not chosen:
                    raise ValueError('此時間範圍內沒有整批落在裡面的可用批（第④關切出的），請調整起訖時間')
            return chosen, no_update, f'已選取 {len(chosen)} 批為確認穩態；請繼續核對品質紀錄。'
        except (ValueError, TypeError, CacheMiss) as exc:  # CacheMiss：查過之後才被擠掉（白話）
            return no_update, no_update, str(exc)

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
        return job, False, [{"label": s, "value": s} for s in stats], stats[0]

    @app.callback(Output("bw-prog", "children"), Output("bw-poll", "disabled", allow_duplicate=True),
                  Output("bw-runcharts", "children"),
                  Input("bw-poll", "n_intervals"), Input("bw-chart-stat", "value"),
                  State("bw-job", "data"),
                  prevent_initial_call=True)
    def _bw_poll(_n, chart_stat, job):
        j = _JOBS.get(job or -1)
        if not j and job is not None:  # 被擠掉了：停止輪詢並說明，不要一直顯示「計算中」（設計 §2.11）
            return JOB_MISSING, True, no_update
        if not j:
            return no_update, no_update, no_update
        if j.get("error"):
            return f"⛔ {j['error']}", True, no_update
        if not j["done"]:
            return f"計算中… {j['progress']}%", False, no_update
        cells = [c for c in j["cells"] if c["stat"] == (chart_stat or "mean")]
        shown = cells[:12]
        charts = []
        for c in shown:
            xs_axis = list(range(1, len(c["values"]) + 1))
            f = go.Figure(go.Scatter(x=xs_axis, y=c["values"], mode="lines+markers", marker={"size": 5}))
            f.update_layout(height=120, margin={"l": 34, "r": 6, "t": 22, "b": 18},
                            title={"text": f"{c['param']}__{c['stat']}", "font": {"size": 11}},
                            xaxis={"visible": False}, yaxis={"tickfont": {"size": 9}})
            charts.append(dcc.Graph(figure=f, config={"displayModeBar": False}))
        note = (f"共 {len(j['cells'])} 張（param×stat）已計算；此頁顯示 {chart_stat} 前 {len(shown)} 張，"
                f"其餘以上方下拉切換") if len(j["cells"]) > len(shown) else f"共 {len(j['cells'])} 張已計算"
        grid = html.Div([html.Div(f"✓ 轉換完成。{note}", style={"fontSize": "12px", "color": "#51607a"}),
                         html.Div(charts, className="pg-grid",
                                  style={"display": "grid", "gridTemplateColumns": "repeat(3,1fr)", "gap": "6px"})])
        return "✓ 100%", True, grid

    @app.callback(Output("bw-dqi-out", "children"), Output("bw-reviewed", "data"),
                  Input("bw-dqi-btn", "n_clicks"),
                  State("bw-cut-token", "data"), State("bw-batches", "value"),
                  State("bw-stats", "value"), State("bw-trim", "value"), State("bw-params", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("dqi"))
    def _bw_dqi(_, tok, golden, stats, trim, params):
        if not tok:
            return "請先在第④關切批。", None
        try:
            v = quality_view_for(tok, golden or [], stats or ["mean", "std"], float(trim or 0), params=params)
            suggestion = suggest_stable_batches(tok, golden or [], params or [], float(trim or 0))
        except Exception as exc:
            return f"資料檢查未完成：{exc}", None
        s = v["summary"]
        badges = html.Div(style={"display": "flex", "gap": "12px", "flexWrap": "wrap", "fontSize": "13px"}, children=[
            html.Span(f"批數 {s['n_batches']}"),
            html.Span(f"Y 覆蓋 {s['n_y_present']}/{s['n_batches']}（{s['y_coverage']:.0%}）"),
            html.Span("量測總數達到可信帶樣本門檻；仍須確認合格基準數" if s["y_enough_for_mapping"] else "量測總數不足可信帶門檻",
                      style={"color": _OK if s["y_enough_for_mapping"] else "#b45309"}),
            html.Span("DQI 已計算" if s["dqi_available"] else "DQI 無法計算（基準批不足或特徵不可用）"),
        ])
        warn = html.Div([html.Div(f"⚠ {w}", style={"color": "#b45309", "fontSize": "12px"}) for w in s["warnings"]])
        head = ["批", "n", "批長異常", "DQI 超限", "Y", "Y 界外", "Y 卡值"]
        rows = [html.Tr([html.Th(h, style={"textAlign": "left", "padding": "2px 8px"}) for h in head])]
        for b in v["per_batch"]:
            mark = lambda f: "—" if f is None else ("⚠" if f else "✓")
            rows.append(html.Tr([
                html.Td(f"P{b['batch'] + 1}", style={"padding": "2px 8px"}), html.Td(b["n"]),
                html.Td(mark(b["n_out_of_family"])), html.Td(mark(b["dqi_x_over"])),
                html.Td("✓" if b["y_present"] else "未量測"),
                html.Td(mark(b["y_out_of_bounds"])), html.Td(mark(b["y_stuck"])),
            ], style={"fontSize": "12px"}))
        return html.Div([badges, warn, html.Div(html.Table(rows), className="pg-quality-table")]), {"cut": tok, **suggestion}

    @app.callback(Output("bw-model", "data"), Output("bw-fit-out", "children"),
                  Input("bw-fit", "n_clicks"),
                  State("bw-job", "data"), State("bw-cut-token", "data"), State("bw-batches", "value"),
                  State("bw-stable", "value"), State("bw-qualified", "value"), State("bw-review-note", "value"),
                  prevent_initial_call=True, running=wb.busy_controls("fit") + [
                      (Output('bw-fit-pending', 'children'), '正在建立映射模型與檢查可信帶，請稍候…', ''),
                      (Output('bw-fit', 'children'), '建模中…', '建立模型'),
                  ])
    def _bw_fit(_, job, tok, golden, stable, qualified, note):
        try:
            mtok = fit_from_job(job, tok, golden or [], stable_batches=stable, qualified_batches=qualified,
                                review_note=note or "")
            m, feat_cols, _gx, _gy = _MODELS[mtok]
            info = [html.Div(f"✓ 模型建立完成：{('PLS（高維共線）' if m.mapping_kind == 'pls' else 'GPR（小維度非線性）')}"
                             f"，特徵 {len(feat_cols)} 欄、golden {m.n_golden_} 批", style={"color": _OK}),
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
                              else "⚠ golden 批的有效 Y 不足 CV+ 門檻——Ŷ 無可信帶，僅點預測"),
                             style={"color": "#0f172a" if m.cv_.available else "#b45309"})]
            if m.reduced_:
                info.append(html.Div(f"⚠ X* 高維小 n：已預投影至 {m.r_} 維（批次下鑽歸因暫不可用）"
                                     + ("；且變異匱乏（degraded），建議增加 golden 批" if m.degraded_ else ""),
                            style={"color": "#b45309"}))
            if m.mspc_.spe_lim_ == 0:
                info.append(wb.notice('SPE 殘差監控限制', '此模型的 SPE 控制限為零，無法呈現 SPE／控制限比值。仍可查看 T² 與品質預測，請增加基準資料及確認特徵變異。', 'warning'))
            info.append(html.P('建模已完成，請按下方「前往測試區間 →」。', className='pg-help'))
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
                  State("bw-draft", "data"),
                  prevent_initial_call=True)
    def _bw_nav(_n, _p, _g, step, q1, machine, params, cut, job, model, score, stable, qualified, note, reviewed, selected,
                line, product, part, draft_state):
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
        eligible = golden_eligibility(selected or [], stable, qualified, c["y"])["eligible"] if c is not None else []
        drafted = draft_state or {}
        flags = {"loaded": bool(q1 and q1.get("name")), "labels": labels_ok(line, product, part),
                 "overview": bool(drafted.get("ok")) and bool(q1) and drafted.get("name") == (q1 or {}).get("name"),
                 "machine": bool(machine), "params": bool(params), "cut": c is not None,
                 "cut_batches": c is not None and len(c["spans"]) > 0,
                 "converted": bool(j and j.get("done") and not j.get("error")),
                 "quality_reviewed": bool(len(eligible) >= 2 and (note or "").strip() and (reviewed or {}).get("cut") == cut),
                 "model": model in _MODELS, "scored": score in _SCORES}
        return guard_next(step or 1, flags)

    @app.callback([Output(f"bwp{i}", "style") for i in range(1, 10)] + [Output("bw-stepbar", "children"),
                  Output("bw-step-help", "children"), Output("bw-prev", "disabled"), Output("bw-next", "disabled"),
                  Output("bw-next", "children"), Output("bw-next-hint", "children")],
                  Input("bw-step", "data"), Input('bw-model', 'data'), Input('bw-score-token', 'data'))
    def _bw_panels(step, model, score=None):
        step = step or 1
        styles = [{"display": "block"} if i == step else {"display": "none"} for i in range(1, 10)]
        bar = [html.Li([html.Span("✓" if i < step else str(i), className="pg-step-dot"), t[2:]],
                       className="current" if i == step else "done" if i < step else "",
                       **{"aria-current": "step" if i == step else "false"}) for i, t in enumerate(_STEP_TITLES, 1)]
        ready = model in _MODELS
        scored_res = _SCORES.get(score) if score is not None else None
        scored = scored_res is not None and scored_res.get('_model_tok') == model
        label = '前往測試區間 →' if step == 7 and ready else ('保存分析並完成' if step == 9 else '下一步 →')
        hint = '請先按「建立模型」，完成後即可繼續。' if step == 7 and not ready else f'步驟 {step} / 9'
        return (*styles, bar, _STEP_HELP[step - 1], step == 1, (step == 9 and not scored) or (step == 7 and not ready), label, hint)

    @app.callback(Output("bw-eligible-summary", "children"), Input("bw-cut-token", "data"),
                  Input("bw-batches", "value"), Input("bw-stable", "value"), Input("bw-qualified", "value"))
    def _eligibility(tok, selected, stable, qualified):
        if tok is None:
            return "請先完成切批與資料轉換。"
        c = _CUT.get(tok)
        if c is None:  # 有 token 卻找不到：可能還沒切批，或被擠掉了（設計 §2.11）
            return CUT_MISSING
        review = golden_eligibility(selected or [], stable, qualified, c["y"])
        n = len(review["eligible"])
        return f"目前真正可納入基準：{n} 批（候選 ∩ 穩態 ∩ 品質合格 ∩ 有量測）。至少需 2 批；可信帶可能需要更多。"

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
    invalidate_stage([(id, "value") for id in ("bw-dataset", "bw-machine-radio", "bw-item")],
                     [("bw-q1", "data", None)])
    invalidate_stage([("bw-q1", "data"), ("bw-machine", "data"), ("bw-params", "value"), ("bw-intervals", "data"),
                      *[(id, "value") for id in ("bw-cadence", "bw-extent", "bw-window", "bw-delay", "bw-tol", "bw-perparam")]],
                     [("bw-cut-token", "data", None), ("bw-overlay", "figure", go.Figure),
                      ("bw-msg4", "children", "請按「切批」。"), ("bw-cut-table", "children", "")])  # 第一次進來也寫這句（F15）
    invalidate_stage([("bw-cut-token", "data"), ("bw-trim", "value"), ("bw-stats", "value")],
                     [("bw-job", "data", None), ("bw-runcharts", "children", ""),
                      ("bw-prog", "children", "請按「轉換計算」。")])
    invalidate_stage([("bw-job", "data"), ("bw-batches", "value")],
                     [("bw-reviewed", "data", None), ("bw-dqi-out", "children", "請檢查目前資料的 DQI／完整度。")])
    invalidate_stage([("bw-reviewed", "data"), ("bw-stable", "value"), ("bw-qualified", "value"), ("bw-review-note", "value")],
                     [("bw-model", "data", None), ("bw-fit-out", "children", "請使用目前確認的基準建立模型。")])
    # bw-msg8 的提示改由 _bw_msg8_reset 寫（以化驗切批的模型不寫「請按「評分」」；修正回合 F8）
    invalidate_stage([("bw-model", "data"), ("bw-tstart", "value"), ("bw-tend", "value")],
                     [("bw-score-token", "data", None), ("bw-score-summary", "children", "請以目前設定完成評分。"),
                      ("bw-scoregraph", "figure", go.Figure), ("bw-detail", "children", "")])
