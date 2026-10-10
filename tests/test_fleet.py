"""#4 多產線健康總覽（北極星）WHY 測試（Rule 9）。

marquee WHY：北極星＝一屏看全部產線健康 → 點某線就地展開三部分（線上即時記錄／告警歷史／
模型建立資訊），且告警歷史能下鑽到**偏移的 X 參數或 Y 量測**。測試鎖住：
(a) 總覽逐線健康燈忠實反映 assets_overview（綠健康/紅告警/待建模）；
(b) 點線→三部分都由**該線**資料組出、不串到別線（line-scoped）；
(c) 告警下鑽到肇因 top_cause（哪個參數/量測偏移）——這正是本畫面存在的理由，
    喪失下鑽（只顯示有告警、不指名肇因）的測試是錯的；
(d) 即時記錄忠實反映鑑別：drift 段健康低於 golden 段、產生告警（接錯不上色/接錯 y 會被抓）。
方案 B（使用者定調）：一線＝一既有監控點(process/dataset)，per-line 健康沿用既有 lamp、
即時記錄用 score_timeline 離線逐窗。UI 視覺/點擊未在本環境渲染（NOT VERIFIED-visual）。
"""

from frontend import fleet as flt
from health_index.adapters import registry
from health_index.deploy import demo
from health_index.deploy.events import IncidentStore
from truth import truth_label  # P1-6 A2：時間線不再帶 region，真值分組只留在測試

_AT = "2026-07-06T10:00:00+08:00"


def _reg(tmp_path):
    return str(tmp_path / "registry.json"), str(tmp_path), str(tmp_path / "inc.json")


def _activate(tmp_path, reg, md, model_id):
    data = tmp_path / "ws"
    data.mkdir(exist_ok=True)
    return demo.activate_model_for_process(reg, md, str(data), model_id, by="王工程師", at=_AT)


def _built_line(tmp_path, name="蒸餾A", area="常壓"):
    """期望值改變（2026-10 第三步 3c，D2）：建模只存成待啟用版本，不再直接成為現役；需要「已監控產線」的測試，
    照使用者流程建模後再啟用（synthetic (0,300) 符合啟用條件）。"""
    reg, md, inc = _reg(tmp_path)
    p = demo.create_process(reg, display_name=name, dataset="synthetic", at=_AT, area=area)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    _activate(tmp_path, reg, md, r["model"]["id"])
    return reg, md, inc, p["id"]


def test_fleet_overview_reflects_per_line_health(tmp_path):
    # WHY(a)：總覽逐線燈必須來自 assets_overview 的真實 status/version，不杜撰。
    reg, md, inc, pid = _built_line(tmp_path)
    ov = flt.fleet_overview(reg, md, inc, window=60)
    a = next(x for x in ov["assets"] if x["process_id"] == pid)
    assert a["status"] in ("healthy", "alarm") and a["version"] == 1
    assert ov["plant_status"] in ("healthy", "alarm")


def test_placeholder_line_has_no_fabricated_health(tmp_path):
    # WHY：待建模的線 health=None、realtime 標 unavailable，誠實不假裝正常。
    reg, md, inc = _reg(tmp_path)
    p = demo.create_process(reg, display_name="待建A", dataset="synthetic", at=_AT)
    ov = flt.fleet_overview(reg, md, inc, window=60)
    a = ov["assets"][0]
    assert a["status"] == "placeholder" and a["health"] is None
    d = flt.line_detail_data(reg, md, inc, p["id"], overview=ov, window=60)
    assert "unavailable" in d["realtime"]


def test_line_detail_is_line_scoped(tmp_path):
    # WHY(b)：三部分都綁該線——別線的告警/歷史不得混入。
    reg, md, inc, pidA = _built_line(tmp_path, name="A線", area="區1")
    pB = demo.create_process(reg, display_name="B線", dataset="synthetic", at=_AT, area="區2")
    rB = demo.build_model_for_process(reg, md, pB["id"], golden=(0, 300), window=60, at=_AT)
    _activate(tmp_path, reg, md, rB["model"]["id"])  # 3c：建模後要啟用才是已監控產線
    IncidentStore(inc).open_incident(product=pidA, window=[0, 60], health=0.4, confidence=0.9, top_cause="x03")
    IncidentStore(inc).open_incident(product=pB["id"], window=[0, 60], health=0.4, confidence=0.9, top_cause="x07")
    d = flt.line_detail_data(reg, md, inc, pidA, window=60)
    assert d["model_info"]["process"]["display_name"] == "A線"
    assert d["alarms"] and all(it["product"] == pidA for it in d["alarms"])  # 只 A 線的告警
    assert all(it["top_cause"] != "x07" for it in d["alarms"])               # B 線肇因不混入


def test_alarm_history_drills_to_offending_param(tmp_path):
    # WHY(c)：告警歷史必須指名偏移的 X 參數/Y 量測（top_cause）——喪失下鑽即失去本畫面理由。
    reg, md, inc, pid = _built_line(tmp_path)
    IncidentStore(inc).open_incident(product=pid, window=[120, 180], health=0.35,
                                     confidence=0.92, top_cause="x08")
    d = flt.line_detail_data(reg, md, inc, pid, window=60)
    top = [it["top_cause"] for it in d["alarms"]]
    assert "x08" in top  # 下鑽肇因保留


def test_realtime_reflects_health_discrimination(tmp_path):
    # WHY(d)：即時記錄逐窗健康須真反映鑑別——drift 段健康 < golden 段、且有告警窗。
    reg, md, inc, pid = _built_line(tmp_path)
    d = flt.line_detail_data(reg, md, inc, pid, window=60)
    rt = d["realtime"]
    assert "unavailable" not in rt and rt["points"]
    ds, gt = registry.build("synthetic")  # 產線的資料源（_built_line 用預設參數）
    golden = [p["health_index"] for p in rt["points"] if truth_label(gt, ds.frame, p["start"], p["end"]) == "golden"]
    drift = [p["health_index"] for p in rt["points"] if truth_label(gt, ds.frame, p["start"], p["end"]) == "drift"]
    assert golden and drift and min(golden) > max(drift)   # golden 全高於 drift（鑑別）
    assert rt["n_alarms"] >= 1


def test_realtime_figure_colors_by_alarm(tmp_path):
    # WHY(d 續)：即時記錄圖須依 persisted_alarm 上色（紅告警/綠健康），接錯上色喪失鑑別。
    reg, md, inc, pid = _built_line(tmp_path)
    rt = flt.line_detail_data(reg, md, inc, pid, window=60)["realtime"]
    fig = flt.realtime_figure(rt)
    assert len(fig.data) >= 1
    marker = fig.data[0].marker.color
    pts = rt["points"]
    assert any(c == flt._BAD for c, p in zip(marker, pts) if p["persisted_alarm"])
    assert any(c == flt._OK for c, p in zip(marker, pts) if not p["persisted_alarm"])


def test_layout_builds_with_expected_ids():
    # WHY：fleet 殼可組建且含三部分容器/選線 store（callback ID 對齊錯會在組建時炸）。
    ids = _collect_ids(flt.layout())
    assert {"fleet-metrics", "fleet-line", "fleet-detail"} <= ids


def test_mounted_in_demo_app():
    # WHY：掛進 demo_app 後整個 app layout 可組建且有 scr-fleet 屏與 nav-fleet 入口。
    from frontend import demo_app
    ids = _collect_ids(demo_app.app.layout)
    assert "scr-fleet" in ids and "nav-home" in ids
    assert any(c.get("callback") and c["callback"].__name__ == "_open_line"
               for c in demo_app.app.callback_map.values())


def _collect_ids(component) -> set:
    ids = set()
    if isinstance(component, (list, tuple)):  # layout() 回傳 list
        for c in component:
            ids |= _collect_ids(c)
        return ids
    cid = getattr(component, "id", None)
    if isinstance(cid, str):
        ids.add(cid)
    children = getattr(component, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            ids |= _collect_ids(c)
    elif children is not None and hasattr(children, "children"):
        ids |= _collect_ids(children)
    return ids


def test_line_detail_uses_model_window_and_matches_home(tmp_path):
    # WHY（P0-9）：產線明細原本寫死 window=60、忽略模型自己的窗長（實測 13 對 23 個告警窗），
    # 和首頁、異常證據各說各話。三處要用同一個模型窗長與同一套持續告警定義。
    reg, md, inc = _reg(tmp_path)
    p = demo.create_process(reg, display_name="窗30", dataset="synthetic", at=_AT)
    built = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=30, at=_AT)
    assert built["saved"], built
    # 期望值改變（3c，D2）：建模後沒有現役（asset 沒有 bundle）；先啟用（窗長 30 的 synthetic 符合啟用條件）再比對
    _activate(tmp_path, reg, md, built["model"]["id"])
    d = flt.line_detail_data(reg, md, inc, p["id"], window=60)
    rt = d["realtime"]
    assert rt["window"] == 30
    tl = demo.score_timeline(d["asset"]["bundle_path"], "synthetic", window=None, stop_gap_minutes=30)
    assert rt["n_alarms"] == tl["n_alarms"]
    assert d["asset"]["alarm"] == tl["all_points"][-1]["persisted_alarm"]
    assert "同一套規則" in str(flt._realtime_view(rt))


def test_realtime_figure_marks_segment_breaks_without_changing_traces():
    # WHY：拿掉其他產品後，前後的 A 在窗序號圖上會看起來是連續的；換線處要看得出斷開，
    # 但不能改 trace 陣列（下鑽用的 index 會錯位）。
    pts = [dict(health_index=.9, persisted_alarm=False, raw_alarm=False, region="golden", segment=s, ts=None)
           for s in (0, 0, 2, 2)]
    fig = flt.realtime_figure({"points": pts})
    assert len(fig.data[0].x) == 4
    assert [round(s.x0, 1) for s in fig.layout.shapes] == [2.5]


def test_model_info_never_shows_pending_as_current(tmp_path):
    """T6-10 WHY（相容紅隊 M2）：產線明細原本在沒有現役時退回 models[-1]，把待啟用版本寫成「現役 v1」，
    主管會以為這條線已經用它在監控。只有待啟用版本時要寫「現役：無（另有待啟用 v1）」，待啟用版本的資訊要標明
    尚未啟用；即時記錄也要說明是「尚未啟用」而不是「尚未建立」。"""
    reg, md, inc = _reg(tmp_path)
    p = demo.create_process(reg, display_name="待啟用線", dataset="synthetic", at=_AT)
    demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    d = flt.line_detail_data(reg, md, inc, p["id"], window=60)
    text = str(flt._model_info_view(d["model_info"]))
    assert "現役：無（另有待啟用 v1）" in text and "現役 v" not in text and "尚未啟用" in text
    assert "待啟用 v1" in d["realtime"]["unavailable"]
    assert "待啟用（v1）" in str(flt._line_card(d["asset"], False))
