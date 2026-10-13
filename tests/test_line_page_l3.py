"""畫面流程定稿 L3：從待辦一步到參數（P1-8）——WHY 測試（Rule 9）。

WHY：原本待辦卡與產線頁只寫「主因 x08」和「約高於正常 3.2 個波動」：看不出這段實際是多少、正常是多少、偏了多少、單位
是什麼，也畫不出這個參數在異常前後的曲線；值班要自己去翻原始資料。L3 之後：

- 開案時把主因參數「這段平均、正常平均、正常波動」（原單位）和資料欄名一起存進待辦（資料格式的加法變更，舊待辦照讀）；
  數字與 z 出自同一次計算，不會各說各話；
- 待辦卡、產線頁告警列寫偏高偏低（有宣告的單位就附上，示範資料寫「未宣告單位」）；
- 「查看異常證據」／告警列「看這個參數的趨勢」打開同一個面板：主因卡（偏多少）→ 參數趨勢（最嚴重那一段前後各 10 段，
  正常範圍帶寫明不是規格界限）→ 一起偏的參數占比（不顯示沒有正規化的原始分數）→ 到待辦處理／回到卡片；
- **隱性偏移**（每個參數都在範圍內、只有參數之間的關係改變）時，文字寫「關係改變」、圖上註記「曲線在範圍內」——
  這正是本系統存在的理由；偵測停了（模型不再判超標），本檔的 T-I2 要紅；
- 時段明細用資料時間（列號只在工程師視圖），指路文字指向同一頁上方的「待辦」分頁。

這些測試在下列任一情況回來時必須失敗：偏多少和 z 對不起來；替舊待辦編出原單位數字；資料流待辦拿登錄資料集畫趨勢；
示範資料的單位寫成空白（看不出是沒宣告）；隱性偏移的文字或圖說成「偏高」；原始分數又出現在一起偏的參數表；告警列或
證據面板沒有到待辦／回到卡片的路；時段明細又寫「窗 [」或「切換導覽列」「前往告警待辦」。

設計：docs/handoff/designs/p1/uiflow_design_final.md §3、§5 V4／V5、§8.7（uiflow_design_A.md §3.5、§6.3）。
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from dash import dcc, html
from dash.development.base_component import Component

from frontend import demo_app as ui, fleet, workbench as wb
from health_index.deploy import demo, episodes, monitor
from health_index.deploy.events import IncidentStore
from test_workspace_datasets import own  # noqa: F401（pytest 夾具：一份自家資料版本，單位已宣告）

_ROOT = Path(__file__).resolve().parents[1]
_AT = "2026-07-06T10:00:00+08:00"
# conftest 已把資料夾指到暫存目錄；這裡再確認一次（本檔會 import demo_app、建工作區、跑自動監控）
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))


# ---------------------------------------------------------------- 共用工具

def _walk(node):
    if isinstance(node, (list, tuple)):
        for c in node:
            yield from _walk(c)
        return
    if node is None or isinstance(node, (str, int, float)):
        return
    yield node
    yield from _walk(getattr(node, "children", None))


def _text(node) -> str:
    if node is None:
        return ""
    if isinstance(node, (str, int, float)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return "".join(_text(c) for c in node)
    return _text(getattr(node, "children", None))


def _graphs(node) -> list:
    return [c for c in _walk(node) if isinstance(c, dcc.Graph)]


def _ids(node) -> list:
    return [c.id for c in _walk(node) if isinstance(c, Component) and getattr(c, "id", None) is not None]


def _trigger(monkeypatch, target, value=1):
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id=target, triggered=[{"value": value}]))


def _point_ui(monkeypatch, reg, md, inc, ws):
    for k, v in (("_MODELS_DIR", md), ("_REGISTRY", reg), ("_INCIDENTS", inc), ("_DATA_DIR", ws)):
        monkeypatch.setattr(ui, k, str(v))


@pytest.fixture(scope="module")
def line(tmp_path_factory):
    """synthetic 線（最後一段是隱性多變量偏移：每個參數的平均與變異幾乎不變、只有相關結構改變），經使用者流程建模、啟用，
    再由自動監控（static 模式）開待辦——待辦的主因、偏高偏低都是真模型在真資料上算的。"""
    d = tmp_path_factory.mktemp("l3line")
    reg, md, inc, ws = str(d / "registry.json"), str(d), str(d / "incidents.json"), d / "ws"
    ws.mkdir()
    p = demo.create_process(reg, display_name="合成線", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    demo.activate_model_for_process(reg, md, str(ws), r["model"]["id"], by="王工", at=_AT)
    assert monitor.run_once(md, str(ws)).exit_code == 0
    items = [i for i in IncidentStore(inc).list() if i["kind"] == "process"]
    assert items, "前置：隱性偏移段要被真模型判成持續異常並開待辦"
    return SimpleNamespace(reg=reg, md=md, inc=inc, ws=str(ws), pid=p["id"], it=items[0])


def _rewrite(path, iid, **fields):
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    for r in rows:
        if r["id"] == iid:
            r.update(fields)
    Path(path).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- T-I1：偏多少與 z 同一次計算

def test_ti1_direction_saves_original_unit_numbers_that_agree_with_z():
    """T-I1 WHY：「偏多少」要用原單位講（這段平均、正常約多少），而且必須和既有的「幾個正常波動」出自同一次計算——
    value − normal_mean ≈ z × normal_sd；兩個數字各說各話，現場會不知道該信哪一個。舊句型的開頭不變（待辦、通知與既有
    測試都比對這幾個字）；另存模型欄名與資料欄名（資料管理套用版本、資料流的欄位對應可能不同名），趨勢才讀得到對的欄。"""
    X = np.array([[150.0, 1.0], [154.6, 1.0], [np.nan, 1.0]])
    d = episodes.direction_of(np.array([120.1, 0.0]), np.array([10.06, 1.0]), X, 0, variable="TIC-205",
                              column_name="xmeas16", data_column="TI_16")
    assert (d["column"], d["data_column"]) == ("xmeas16", "TI_16")
    assert d["value"] == 152.3 and d["normal_mean"] == 120.1 and d["normal_sd"] == 10.06
    assert abs((d["value"] - d["normal_mean"]) - d["z"] * d["normal_sd"]) <= 0.05 * d["normal_sd"]
    assert d["text"].startswith("TIC-205 約高於正常 3.2 個波動") and "這段平均 152.3" in d["text"] and "正常約 120.1" in d["text"]
    same = episodes.direction_of(np.array([1.0]), np.array([2.0]), np.array([[5.0]]), 0, variable="a", column_name="a")
    assert same["data_column"] == "a"  # 沒有欄位對應：資料欄＝模型欄
    assert episodes.number_text(152345.678) == "152346" and episodes.number_text(0.0012345) == "0.001234"


def test_ti1_large_mean_small_spread_keeps_how_much_consistent_with_z():
    """T-I1 WHY（L3 第一輪兩位驗證者在 TEP 量級重現）：TEP 有平均很大、正常波動很小的參數（xmeas09 平均約 122.9、波動
    約 0.011；xmeas07 平均約 2800、波動約 1；壓力類一萬以上）。原單位數字若固定只存 4 位有效數字，「這段平均」與「正常約」
    會被捨成同一個數，畫面寫「高了 0（約 3.9 個正常波動）」——兩個數字各說各話；正常範圍帶也被捨偏、框不住資料，隱性偏移的
    「曲線在範圍內」就判不出來。存進待辦檔的數字事後補不回來，所以存的位數與顯示的位數都要依正常波動決定。
    與上一條的差別：上一條是 120／10 這種尺度（4 位有效數字剛好夠），走不到「平均是波動的上千倍」這個情況。
    補充（L3 收尾，既有斷言沒有走到的分支）：正常時完全不變的參數，mspc 存的正常波動只剩避免除以 0 的 1e-9；位數若照它
    定，畫面寫出十幾位小數、待辦檔也存進 1e-9 量級的位數，那些位數沒有任何資訊——位數要有上限（畫面最多 4 位小數、存檔
    最多 5 位）。但上限不能把很小的偏移量吃成「高了 0.0000（約 1.5 個正常波動）」：很小的數看它自己的有效位數。"""
    for mu, sd, x in ((122.901, 0.0109, 122.944), (2800.0, 1.04, 2801.45), (101325.0, 2.0, 101331.0)):
        d = episodes.direction_of(np.array([mu]), np.array([sd]), np.array([[x], [x]]), 0, variable="p", column_name="p")
        assert abs((d["value"] - d["normal_mean"]) - d["z"] * d["normal_sd"]) <= 0.01 * sd, (mu, sd, d)
        line = wb.direction_detail(d, "")
        shown_v = float(line.split("這段平均 ")[1].split("，")[0])
        shown_m = float(line.split("正常約 ")[1].split("，")[0])
        shown = float(line.split("高了 ")[1].split("（")[0])
        # 畫面上的三個數彼此對得起來、也對得上實際的差：這段平均−正常約＝高了多少＝實際的差（不會兩個數一樣卻「高了 0」）
        assert abs((shown_v - shown_m) - (x - mu)) <= 0.01 * sd and abs(shown - (x - mu)) <= 0.01 * sd, line
    # 隱性偏移、平均是大數：每一筆都在 ±3 個正常波動內 → 存下的正常範圍仍把它們框在裡面
    mu, sd = 122.949, 0.0109
    vals = mu + sd * np.array([-2.5, -1.0, 0.0, 1.5, 2.6])
    d = episodes.direction_of(np.array([mu]), np.array([sd]), vals[:, None], 0, variable="p", column_name="p")
    assert abs(d["z"]) < 1 and fleet.trend_in_band({"v": list(vals)}, d) is True, d
    # 正常時完全不變（std_＝1e-9）：存檔最多 5 位小數、畫面最多 4 位，不寫十幾位小數
    d = episodes.direction_of(np.array([5.0]), np.array([1e-9]), np.array([[6.123456789012]] * 2), 0, variable="p",
                              column_name="p")
    assert (d["value"], d["normal_mean"]) == (6.12346, 5.0), d
    assert "這段平均 6.1235，正常約 5.0000" in d["text"], d["text"]
    assert wb.direction_detail(d, "").startswith("偏高：這段平均 6.1235，正常約 5.0000，高了 1.1235（")
    # 上限不吃掉小的偏移量：正常波動 0.00002、高了 0.00003（約 1.5 個正常波動）→「高了」仍寫得出這個數，不是 0.0000
    d = episodes.direction_of(np.array([0.95231]), np.array([2e-5]), np.array([[0.95234]] * 2), 0, variable="p",
                              column_name="p")
    line = wb.direction_detail(d, "")
    assert d["z"] == 1.5 and abs(float(line.split("高了 ")[1].split("（")[0]) - 3e-5) <= 0.01 * 2e-5, line


def test_ti1_every_caller_saves_the_data_column_it_actually_read(tmp_path, monkeypatch):
    """T-I1 WHY（設計 §3.1 呼叫端列全）：三個開案／下鑽的呼叫端——證據頁下鑽（demo.window_detail）、資料流評分
    （monitor._window_body）、資料管理報告（monitor._workspace_detail）——在模型欄名與資料欄名不同時（資料管理套用版本、
    資料流綁定的欄位對應），都要存「資料裡的欄名」。存成模型欄名，趨勢就讀不到（KeyError →「趨勢讀不到」），單位也查不到
    （綁定契約沒有這個鍵 → 錯寫「未宣告單位」）。
    期望值改變（L3 第一輪紅隊）：原本資料流這一半用沒有欄位對應的資料流（模型欄＝資料流欄），把 _window_body 改回存模型
    欄名照樣綠；_workspace_detail 沒有被測到。改成三個呼叫端都用欄名不同的資料，存錯欄名就紅。"""
    import pandas as pd
    from health_index.adapters import registry
    from health_index.deploy.bundle import load
    from health_index.deploy.runner import WindowScore
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path / "m"), created_at="t", seed=5)
    bundle = load(m["bundle_path"])
    ds, _gt = registry.build("synthetic", seed=5)
    fmap = {c: f"TAG_{c}" for c in bundle.x_columns}  # 同一份資料，欄名改成資料版本／資料流的叫法
    tagged = pd.DataFrame(ds.frame.rename(columns=fmap))
    s, e = 1300, 1360

    def check(d, where):
        assert d is not None, where
        assert d["column"] in fmap and d["data_column"] == fmap[d["column"]], (where, d)
        raw = tagged[d["data_column"]].to_numpy(float)[s:e]  # 存的平均＝這一欄這一段的原始值
        assert abs(d["value"] - raw.mean()) <= 1e-3 * d["normal_sd"], (where, d)

    # 資料流評分：這一段實際讀的是資料流的欄（columns），存資料流欄名
    score = WindowScore(start=s, end=e, health_index=0.2, subscores={}, hard_gates={}, raw_alarm=True,
                        persisted_alarm=True, consecutive=2)
    tail = monitor.TailSeg(seg=np.ones(e + 1, dtype=int), starts=np.zeros(e + 1, dtype=bool),
                           frame=tagged.iloc[s:e].reset_index(drop=True), c0=s, carry_start_ts=None)
    body = monitor._window_body(bundle, score, tail, [fmap[c] for c in bundle.x_columns], stream_id="0" * 32,
                                epoch={"id": "e1"}, scorer={"label": "v1", "kind": "static", "path": "p"}, tag_map={},
                                stop_gap=30.0)
    check(body.get("direction"), "_window_body")
    # 資料管理報告：報告宣告的欄位對應（declaration.feature_map）
    snap = tagged.assign(source_row=np.arange(len(tagged)))
    c = SimpleNamespace(ws=SimpleNamespace(root=tmp_path, _model=lambda _a: bundle, read_snapshot=lambda _sid: ({}, snap)),
                        models_dir=str(tmp_path / "m"))
    view = {"report": {"id": "r1", "title": "報告", "artifacts": {"reference": {"path": "x"}}, "snapshot_id": "s1",
                       "declaration": {"feature_map": fmap}}, "binding": {}}
    pt = {"start": 0, "end": e - s, "source_rows": list(range(s, e)), "health_index": 0.2, "raw_alarm": True,
          "persisted_alarm": True, "consecutive": 2, "confidence": 0.9}
    check(monitor._workspace_detail(c, view, pt).get("direction"), "_workspace_detail")
    # 證據頁下鑽：有欄位對應時存資料欄名
    real = registry.build

    def renamed(name, **kw):
        ds2, gt2 = real(name, **kw)
        return SimpleNamespace(frame=pd.DataFrame(ds2.frame.rename(columns=fmap)), x_columns=ds2.x_columns), gt2
    monkeypatch.setattr(registry, "build", renamed)
    detail = demo.window_detail(m["bundle_path"], "synthetic", s, e, compute_fwer=False, feature_map=fmap, seed=5)
    assert detail["direction"]["column"] == detail["rbc_ranking"][0][0]
    check(detail["direction"], "window_detail")


# ---------------------------------------------------------------- T-I2：隱性偏移（本系統存在的理由）

def test_ti2_hidden_drift_says_relationship_changed_and_the_curve_is_inside_the_normal_band(line, monkeypatch):
    """T-I2 WHY（本專案存在的理由）：隱性偏移時每個參數單看都在正常範圍內，只有參數之間的關係改變。畫面若說「偏高
    0.1 個波動」或只畫一條在範圍帶裡的曲線，值班會以為沒事，就把這個價值丟了。所以：真模型判持續異常而開待辦、主因本身
    |z| < 1、最嚴重那一段每個參數的平均都沒有明顯偏移、主因的曲線都在「平均 ± 3 個正常波動」內 → 待辦的證據面板與點段下鑽（使用者真的會看到的畫面，
    正式的取樣範圍）文字寫「關係改變」、圖上註記「最嚴重那一段的曲線在範圍內」。偵測停了（模型不再開待辦）夾具就紅。
    期望值改變（L3 第一輪紅隊）：原本直接呼叫 variable_trend／variable_trend_figure、手選前後 30 列，正式畫面固定讀前後
    各 10 段（含其他產品的時段），整條判「在範圍內」幾乎不成立，使用者看不到這句——改成走正式畫面的路徑，並只依「每個參數
    都在範圍內」這句話實際描述的最嚴重那一段判斷。
    補充（L3 收尾）：正式畫面的取樣範圍本身也要釘住——最嚴重那一段前後各 10 段（10 × 段長），截在資料頭尾。只畫那一段
    本身（前後 0 段），看不出異常前後的變化，「曲線在範圍內」也只是在一小段上成立。"""
    import os
    import time

    import pandas as pd
    from health_index.deploy.assets import AssetStore
    from health_index.deploy.bundle import load
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    it = line.it
    direction = it["direction"]
    assert abs(direction["z"]) < 1  # 主因本身不偏（真模型在真資料上算的）
    b = load(os.path.join(line.md, AssetStore(line.reg).current_model(line.pid)["path"]))
    s, e = it["window"]
    from health_index.adapters import registry
    ds, _gt = registry.build("synthetic")
    zwin = (ds.frame[list(b.x_columns)].to_numpy(float)[s:e] - b.health.mspc_.mean_) / b.health.mspc_.std_
    # 前置（單變數抓不到）：每個參數這一段的平均都沒有明顯偏移；主因這條曲線（註記描述的就是它）每一筆都在範圍帶內。
    # 不要求「每個參數的每一筆」都在 ±3 內：正常資料本身（建模用的正常段）就有零星超過 3 的點。
    assert (np.abs(zwin.mean(axis=0)) < 1).all(), zwin.mean(axis=0)
    assert (np.abs(zwin[:, list(b.x_columns).index(direction["column"])]) <= 3).all()
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    pts = [{"start": s, "end": e, "ts": "2026-01-01 21:00:00", "evaluated_at": "2026-01-01 21:59:00"}]
    click = {"points": [{"x": "2026-01-01 21:00:00", "customdata": [None, None, None, None, s, e - s]}]}
    run = {"key": wb.run_key(bundle), "at": time.time()}
    # 正式取樣範圍：前後各 10 段，截在資料頭尾（synthetic 共 1500 列，最嚴重那一段在尾端 → 後面截在 1500）
    lo, hi = max(0, s - 10 * (e - s)), min(len(ds.frame), e + 10 * (e - s))
    row_of = {t.strftime("%Y-%m-%d %H:%M:%S"): i for i, t in enumerate(pd.to_datetime(ds.frame["timestamp"]))}
    for where, view in (("待辦證據面板", ui._event_evidence_view(it["id"])),
                        ("產線頁告警列面板", ui._event_evidence_view(it["id"], where="line")),
                        ("點段下鑽", ui._detail(click, "operator", bundle, "synthetic", 60, pts, run))):
        text = _text(view)
        # 不說成偏高或偏低（「偏高偏低：」是欄位名稱；偏高／偏低的句子是「偏高：這段平均…」）
        assert ("關係改變" in text and "偏高：這段" not in text and "偏低：這段" not in text and "高於" not in text
                and "低於" not in text), (where, text)
        [graph] = _graphs(view)
        notes = [a.text for a in graph.figure.layout.annotations]
        assert fleet.TREND_IN_RANGE_NOTE in notes and "曲線在範圍內" in fleet.TREND_IN_RANGE_NOTE, (where, notes)
        assert any(t.name == fleet.TREND_BAND_NAME for t in graph.figure.data) and "不是規格界限" in fleet.TREND_BAND_NAME
        # 圖上數值線的第一點＝往前 10 段那一列；最後一點落在最後一個取樣間隔內（降採樣時每點相隔 step 列）
        xs = [row_of[x] for x in next(t for t in graph.figure.data if t.name == "數值").x]
        assert xs[0] == lo and hi - (xs[1] - xs[0]) <= xs[-1] < hi, (where, xs[0], xs[-1], lo, hi)


def test_ti2_other_product_rows_are_marked_not_framed_by_this_band():
    """T-I2 WHY（L3 第一輪紅隊）：最嚴重那一段前後各 10 段常常跨到別的產品（synthetic：1200 列前是別的產品）。用這個產品的
    正常範圍帶去框別的產品，別的產品的時段看起來像異常、也會讓人以為這一段超出範圍。趨勢要標出哪些時段是其他產品
    （圖上灰底註明範圍帶不適用），「在範圍內」只看最嚴重那一段。既有測試沒有覆蓋（T-I3 的取樣範圍沒有換產品）。
    「這個產品」以最嚴重那一段為準，不是畫面範圍的第一列：第一列剛好是別的產品時，若拿它當基準，標成「其他產品」的會變成
    最嚴重那一段自己（L3 收尾補：原本的取樣第一列 660 剛好與 1260 同產品，拿錯基準也照樣綠）。"""
    from health_index.adapters import registry
    ds, _gt = registry.build("synthetic")
    lab = ds.frame["grade_label"].astype(str).to_numpy()
    for pad in (300, 600):  # 300：第一列（960）是別的產品；600：第一列（660）與最嚴重那一段同產品（下面接著畫圖用這個）
        t = demo.variable_trend("synthetic", "x08", 1260, 1320, pad_rows=pad)
        lo = t["rows"][0]
        assert (lab[lo] == lab[1260]) is (pad == 600)  # 前置：兩種情況都有走到
        other = [i for i in range(lo, t["rows"][1]) if lab[i] != lab[1260]]
        assert other and t["other_spans"] == [[str(ds.frame["timestamp"].iloc[other[0]]),
                                               str(ds.frame["timestamp"].iloc[other[-1]])]], (pad, t["other_spans"])
    raw = ds.frame["x08"].to_numpy(float)[1260:1320]
    assert t["worst_range"] == [float(raw.min()), float(raw.max())]
    fig = fleet.variable_trend_figure(t, {"variable": "x08", "z": 0.2, "normal_mean": float(raw.mean()),
                                          "normal_sd": float(raw.std()) * 2})
    notes = [a.text for a in fig.layout.annotations]
    assert fleet.TREND_OTHER_PRODUCT in notes and fleet.TREND_IN_RANGE_NOTE in notes, notes


def test_ti2_figure_claims_in_range_only_when_the_worst_segment_is_known_to_be_inside():
    """T-I2 WHY（Rule 12）：主因 |z| < 1 但曲線有點跑出範圍帶時，不能寫「曲線在範圍內」——只寫平均沒有明顯偏離、關係改變。
    判斷不了的時候也一樣不能寫（L3 收尾補，既有斷言沒有走到這兩個分支）：舊待辦沒有保存正常範圍；最嚴重那一段全是缺值
    （worst_range 是 None）時不能退回拿整條曲線判斷——整條在範圍內不代表最嚴重那一段在。"""
    trend = {"x": [0, 1, 2], "x_kind": "row", "v": [0.0, 5.0, 0.0], "worst": [1, 2], "worst_x": [1, 1]}
    fig = fleet.variable_trend_figure(trend, {"variable": "a", "z": 0.3, "normal_mean": 0.0, "normal_sd": 1.0})
    notes = [a.text for a in fig.layout.annotations]
    assert fleet.TREND_IN_RANGE_NOTE not in notes and fleet.TREND_RELATION_NOTE in notes
    inside = {"x": [0, 1, 2], "x_kind": "row", "v": [0.0, 0.5, 0.0], "worst": [1, 2], "worst_x": [1, 1]}
    for case, tr, d in (("舊待辦沒有正常範圍", inside, {"variable": "a", "z": 0.3}),
                        ("最嚴重那一段全是缺值", {**inside, "worst_range": None},
                         {"variable": "a", "z": 0.3, "normal_mean": 0.0, "normal_sd": 1.0})):
        assert fleet.trend_in_band(tr, d) is None, case
        notes = [a.text for a in fleet.variable_trend_figure(tr, d).layout.annotations]
        assert fleet.TREND_IN_RANGE_NOTE not in notes and fleet.TREND_RELATION_NOTE in notes, (case, notes)


# ---------------------------------------------------------------- T-I3：趨勢讀對的那幾列

def test_ti3_trend_reads_the_padded_rows_clipped_to_the_data(monkeypatch):
    """T-I3 WHY：趨勢必須畫在真的那幾列（最嚴重那一段前後），超出資料範圍就截掉；不載模型、不評分。資料裡沒有這個欄時，
    畫面照實寫原因（白話；L3 收尾補：原本把 KeyError 直接轉字串，畫面多出一對英文引號）。"""
    from health_index.adapters import registry
    ds, _ = registry.build("synthetic")
    n = len(ds.frame)
    t = demo.variable_trend("synthetic", "x01", 10, 70, pad_rows=60)
    assert t["rows"] == [0, 130] and t["worst"] == [10, 70] and t["x_kind"] == "time"
    assert np.allclose(t["v"], ds.frame["x01"].to_numpy()[0:130])
    assert t["worst_x"] == [str(ds.frame["timestamp"].iloc[10]), str(ds.frame["timestamp"].iloc[69])]
    tail = demo.variable_trend("synthetic", "x01", n - 60, n, pad_rows=600, max_points=100)
    assert tail["rows"] == [n - 660, n] and tail["downsampled"] and len(tail["v"]) <= 100
    assert abs(tail["v"][0] - float(np.mean(ds.frame["x01"].to_numpy()[n - 660:n - 660 + tail["step"]]))) < 1e-9
    with pytest.raises(KeyError, match="沒有"):
        demo.variable_trend("synthetic", "沒有這欄", 10, 70, pad_rows=10)
    assert (_text(ui._evidence_trend("synthetic", {"data_column": "沒有這欄"}, [10, 70]))
            == "這個參數的趨勢讀不到：資料裡沒有「沒有這欄」這個參數欄")


def test_ti3_stream_trend_reads_only_the_stream_never_the_registered_dataset(tmp_path, monkeypatch):
    """T-I3 WHY（F0 同一個缺陷的另一半）：資料流待辦的列號是資料流本身的列號；趨勢若退回登錄的建模資料集，會畫到別的資料。
    只能讀資料流那幾列（registry.build 一被呼叫就失敗），尾端用資料流目前的列數截。"""
    from health_index.adapters import registry
    from test_monitor_stream import _BASE, DRIFT, _env, _line, _sustained
    env = _env(tmp_path, monkeypatch)
    ln = _line(env, "A 線")
    _sustained(env, ln)
    monkeypatch.setattr(registry, "build", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("不得讀登錄資料集")))
    t = demo.variable_trend(f"st-{ln.binding['stream_id']}", "TI101", 30, 40, pad_rows=100)
    assert t["rows"] == [0, 60]  # 資料流只有 60 列：尾端截在 60
    want = _BASE[0:60, 0] + np.where(np.arange(60) >= 30, DRIFT, 0.0)
    assert np.allclose(t["v"], want, atol=1e-6)


def test_ti3_static_panel_draws_the_data_the_case_was_opened_on(line, monkeypatch, tmp_path):
    """T-I3 WHY（§3.2 static：讀最嚴重證據記的 dataset，沒有才用登錄的）：待辦的列號是開案那份資料的列號。產線之後改登錄
    別的資料（例如換成新匯入的資料版本），面板若改讀登錄的那份，同樣的列號會畫到別的資料，看起來卻像這件待辦的證據。
    既有測試沒有覆蓋這一點：夾具的證據資料集與登錄的相同，讀哪一份都一樣綠（L3 收尾補）。"""
    ev = ui._worst_evidence(line.it)
    assert ev and ev.get("source_mode") == "static" and ev.get("dataset") == "synthetic"  # 前置：證據記著開案的資料
    reg = json.loads(Path(line.reg).read_text(encoding="utf-8"))
    for p in reg["processes"]:
        if p["id"] == line.pid:
            p["dataset"] = "tep_tp"  # 這條線現在登錄的是別的資料
    moved = tmp_path / "registry.json"
    moved.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    _point_ui(monkeypatch, moved, line.md, line.inc, line.ws)
    read, real = [], demo.variable_trend

    def spy(name, *a, **k):
        read.append(name)
        return real(name, *a, **k)
    monkeypatch.setattr(demo, "variable_trend", spy)
    out = ui._event_evidence_view(line.it["id"])
    assert "無法載入" not in _text(out) and len(_graphs(out)) == 1 and read == ["synthetic"], (read, _text(out))


# ---------------------------------------------------------------- T-I5／T-I6／T-I11：從待辦到參數的路

def test_ti5_line_page_alarm_row_opens_the_parameter_panel_and_clears_on_line_change(line, monkeypatch):
    """T-I5 WHY（審查驗收「從總覽到參數趨勢 3 次點擊以內」）：產線頁告警列每件寫主因參數與偏高偏低，「看這個參數的趨勢」
    在同一頁打開主因卡、參數趨勢圖、一起偏的參數；換線後面板清空（別條線的面板不能留著）。
    同一條線再寫一次 fleet-line 不是換線（L3 收尾補，既有斷言沒有走到）：在產線頁再點同一條線的卡片、分頁列的「趨勢與
    異常」都會照樣輸出同一個 pid，Dash 仍會觸發這個 callback——原本一律清空，使用者剛打開的面板無故消失。改成記住面板
    是在哪一條線打開的（line-evidence-pid），新舊 pid 相同就不動。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    d = fleet.line_detail_data(line.reg, line.md, line.inc, line.pid, with_timeline=False, workspace_dir=line.ws)
    panel = fleet.detail_panel(d)
    text = _text(panel)
    assert f"主因參數 {line.it['top_cause']}" in text and "偏移肇因" not in text
    assert "偏高偏低：" in text and "這段平均" in text
    btn = {"type": "line-evidence", "id": line.it["id"]}
    assert btn in _ids(panel)
    _trigger(monkeypatch, btn)
    out, shown = ui._line_evidence([1], line.pid, None)
    body = _text(out)
    assert f"主因參數：{line.it['direction']['variable']}" in body and "這段平均" in body and "正常約" in body
    assert len(_graphs(out)) == 1 and shown == line.pid  # 記下面板是在哪一條線打開的
    _trigger(monkeypatch, "fleet-line")
    same = ui._line_evidence([1], line.pid, shown)  # 再點同一條線的卡片：不是換線，面板留著
    assert all(v is ui.no_update for v in same), same
    assert ui._line_evidence([1], "別條線", shown) == ("", None)
    _trigger(monkeypatch, btn, 0)  # 告警列重畫出現的新按鈕（n_clicks＝0）不算按下
    assert all(v is ui.no_update for v in ui._line_evidence([0], line.pid, shown))
    # 接線：記住的 pid 由同一個 callback 寫、讀（State），而且這個 Store 在版面上
    [c] = [c for c in ui.app._callback_list if "line-evidence.children" in c["output"]]
    assert "line-evidence-pid.data" in c["output"] and {"id": "line-evidence-pid", "property": "data"} in c["state"]
    assert "line-evidence-pid" in [getattr(x, "id", None) for x in _walk(ui.app.layout)]


def test_ti6_ti11_card_says_the_parameter_and_one_click_shows_how_much_with_a_way_back(line, monkeypatch):
    """T-I6 WHY（從事件一步查到是哪個參數）：待辦卡本身就寫主因與偏高偏低（0 次點擊）；按一次「查看異常證據」就有偏多少
    與趨勢圖。T-I11 WHY：面板放在清單最上方，看完要能直接處理那一件——待辦頁上有「回到 INC-xxxx 的卡片」（卡片有對應 id、
    有捲動的 clientside callback）；產線頁上有「到待辦處理 INC-xxxx」（帶 inc: 來源，切到待辦分頁搜尋這一件）。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    it = line.it
    cards = wb.event_list({"incidents": [it]}, {line.pid: "合成線"}, "active")
    card_text = _text(cards)
    assert it["top_cause"] in card_text and "偏高偏低：" in card_text
    assert f"evt-card-{it['id']}" in _ids(cards)
    events = ui._event_evidence_view(it["id"])
    text = _text(events)
    assert "這段平均" in text and "正常約" in text and len(_graphs(events)) == 1 and "無法載入" not in text
    back = {"type": "evt-card-back", "id": it["id"]}
    assert back in _ids(events) and f"回到 {it['id']} 的卡片" in text
    on_line = ui._event_evidence_view(it["id"], where="line")
    todo = {"type": "ui-events", "pid": line.pid, "source": f"inc:{it['id']}"}
    assert todo in _ids(on_line) and f"到待辦處理 {it['id']}" in _text(on_line) and back not in _ids(on_line)
    scroll = [c for c in ui.app._callback_list if c["output"].startswith("evt-card-scroll.")]
    assert len(scroll) == 1 and "evt-card-back" in json.dumps(scroll[0]["inputs"])
    assert "evt-card-scroll" in [getattr(c, "id", None) for c in _walk(ui.app.layout)]


def test_ti11_line_page_panel_is_a_scroll_target_and_a_page_locking_click():
    """T-I11 WHY（§1.1、§1.4）：告警列的按鈕是使用者按的短計算——鎖整頁並顯示在算什麼（op line_evidence）；面板打開後
    捲過去（line-evidence 列入自動捲動名單），否則按了以為沒反應。"""
    assert "line-evidence" in wb.AUTOSCROLL_TARGETS and wb.BUSY_LABELS["line_evidence"][2] is True
    [c] = [c for c in ui.app._callback_list if "line-evidence.children" in c["output"]]  # 另寫 line-evidence-pid（T-I5）
    assert "ui-busy-line_evidence.data" in json.dumps(c.get("running"))


# ---------------------------------------------------------------- T-I7：舊待辦照讀，不編數字

def test_ti7_old_cases_open_without_invented_numbers(line, monkeypatch, tmp_path):
    """T-I7 WHY（Rule 12、資料格式的加法變更）：L3 之前開的待辦，direction 只有 variable／z（沒有原單位數字、沒有欄名）。
    面板要照實寫「沒有保存原單位的數字」、圖沒有正常範圍帶、不拋例外；direction 為 None 時不寫偏高偏低。也不得因為
    顯示而改寫待辦檔。"""
    inc = tmp_path / "incidents.json"
    inc.write_text(Path(line.inc).read_text(encoding="utf-8"), encoding="utf-8")
    it = line.it
    col = it["direction"]["data_column"]
    _rewrite(inc, it["id"], direction={"variable": col, "z": -2.4, "text": f"{col} 約低於正常 2.4 個波動"})
    _point_ui(monkeypatch, line.reg, line.md, inc, line.ws)
    raw = inc.read_bytes()
    out = ui._event_evidence_view(it["id"])
    text = _text(out)
    assert "無法載入" not in text and wb.OLD_RECORD_NOTE in text and "偏低約 2.4 個正常波動" in text
    assert "這段平均" not in text
    [graph] = _graphs(out)
    assert not [t for t in graph.figure.data if t.name in (fleet.TREND_BAND_NAME, "正常平均")]
    old = next(r for r in json.loads(raw) if r["id"] == it["id"])
    assert f"{col} 約低於正常 2.4 個波動" in _text(wb.event_list({"incidents": [old]}, {}, "active"))
    _rewrite(inc, it["id"], direction=None)
    raw = inc.read_bytes()
    text = _text(ui._event_evidence_view(it["id"]))
    assert "無法載入" not in text and "偏高" not in text and "偏低" not in text
    gone = next(r for r in json.loads(raw) if r["id"] == it["id"])
    assert "偏高偏低" not in _text(fleet._alarm_history_view([gone]))
    assert inc.read_bytes() == raw


# ---------------------------------------------------------------- T-I8：一起偏的參數用占比

def test_ti8_co_deviating_parameters_show_shares_not_raw_scores(line, monkeypatch):
    """T-I8 WHY（審查報告「偏移貢獻 95145.574 沒有正規化」）：原始分數現場看不懂、不同件之間也不能比。表格只寫前 5 名
    「在前 5 名中的占比」，合計 100%（四捨五入誤差內），不出現原始分數。"""
    rows = wb.contributor_shares([["a", 95145.574], ["b", 30000.0], ["c", 1.0]])
    assert abs(sum(p for _c, p in rows) - 100) < 1e-9
    table = _text(wb.contributor_table([["a", 95145.574], ["b", 30000.0], ["c", 1.0]]))
    assert "95145" not in table and "在前 3 名中的占比" in table and "76%" in table
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    text = _text(ui._event_evidence_view(line.it["id"]))
    assert "在前 5 名中的占比" in text
    for _name, score in line.it["top_contributors"]:
        assert f"{float(score):.3f}" not in text


# ---------------------------------------------------------------- T-I9／T-I13：點段下鑽（還沒開成待辦的告警也能看）

def test_ti9_ti13_window_drill_shows_the_parameter_trend_in_data_time(line, monkeypatch):
    """T-I9 WHY：還沒開成待辦的告警，點時間線上的那一段也要看得到主因參數偏高偏低與同一張趨勢圖；錯的指路「切換導覽列的
    工程師指標」（那個切換在這一塊上方的展開區裡）要拿掉。T-I13 WHY：列號對值班沒有意義——一般檢視用資料時間寫是哪一段，
    「窗 [」只留在工程師視圖。V5：指路文字指向同一頁上方的「待辦」分頁，不再寫沒有按鈕的「前往告警待辦」。"""
    import time
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    s, e = line.it["window"]
    pts = [{"start": s, "end": e, "ts": "2026-01-01 21:00:00", "evaluated_at": "2026-01-01 21:59:00"}]
    click = {"points": [{"x": "2026-01-01 21:00:00", "customdata": [None, None, None, None, s, e - s]}]}
    run = {"key": wb.run_key(bundle), "at": time.time()}
    out = ui._detail(click, "operator", bundle, "synthetic", 60, pts, run)
    text = _text(out)
    assert "偏高偏低：" in text and len(_graphs(out)) == 1
    assert "切換導覽列" not in text and "窗 [" not in text and "前往告警待辦" not in text
    assert "2026-01-01 21:00～21:59（資料未標時區）這一段" in text
    assert "「判讀顯示與門檻試算（選用）」" in text and wb.WINDOW_TODO_HINT in text
    assert "窗 [" in _text(ui._detail(click, "engineer", bundle, "synthetic", 60, pts, run))  # 工程師視圖保留列號


def test_ti13_worst_line_on_the_line_page_uses_data_time(line, monkeypatch):
    """T-I13 WHY：產線頁狀態區「② 最嚴重」原本寫「窗 [1260:1320]」，值班看不懂是什麼時候；改寫資料時間。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    bundle = fleet.line_bundle(line.reg, line.md, line.ws, line.pid)
    status = _text(ui._run("fleet", bundle, "synthetic", 60)[0])
    worst = next(x for x in status.split("② 最嚴重：")[1:2])
    assert "窗 [" not in worst and "（資料未標時區） 起的一段" in worst, worst


# ---------------------------------------------------------------- T-I12：單位

def test_ti12_units_come_from_what_the_data_declared(own):
    """T-I12 WHY：只有數字現場讀不懂。自家資料版本匯入時每個參數都宣告了單位 → 附上；示範資料沒有任何單位宣告 → 寫
    「未宣告單位」（不留白讓人以為漏了）；讀不到資料版本 → 不寫（不猜）。"""
    from health_index.deploy import workspace_datasets as wsd
    assert wsd.declared_unit(own["name"], "TEMP") == "C" and wsd.declared_unit(own["name"], "FEED") == "t/h"
    assert wsd.declared_unit("synthetic", "x01") == wsd.declared_unit("tep_tp", "xmeas_1") == episodes.UNIT_UNDECLARED
    assert wsd.declared_unit("ws-" + "0" * 32 + "-m1", "TEMP") is None and wsd.declared_unit("ws-壞名稱", "TEMP") is None
    d = {"variable": "TEMP", "z": 3.2, "value": 152.3, "normal_mean": 120.1, "normal_sd": 10.06, "data_column": "TEMP"}
    assert "（這段平均 152.3 C，正常約 120.1 C）" in episodes.direction_text(d, unit="C")
    assert "未宣告單位" in episodes.direction_text(d, unit=episodes.UNIT_UNDECLARED)
    assert "C" not in episodes.direction_text(d) and "未宣告" not in episodes.direction_text(d)  # 開案存的那句不查單位
    assert wb.direction_detail(d, "C") == "偏高：這段平均 152.3 C，正常約 120.1 C，高了 32.2 C（約 3.2 個正常波動）"
    assert wb.direction_detail(d, "").endswith("（約 3.2 個正常波動；未宣告單位）")


def test_ti12_stream_case_shows_the_bound_unit_everywhere(tmp_path, monkeypatch):
    """T-I12 WHY：資料流的單位在綁資料來源時宣告（契約）；待辦卡、產線頁告警列、證據面板都要附上同一個單位。"""
    from test_monitor_stream import _env, _line, _sustained
    env = _env(tmp_path, monkeypatch)
    it = _sustained(env, _line(env, "A 線"))
    unit = {"TI101": "degC", "PI201": "bar"}[it["direction"]["data_column"]]  # 綁定契約宣告的單位（test_ingest_file）
    _point_ui(monkeypatch, env.reg, env.models, env.incidents, env.data)
    for where, view in (("待辦卡", wb.event_list({"incidents": [it]}, {}, "active")),
                        ("告警列", fleet._alarm_history_view([it])),
                        ("證據面板", ui._event_evidence_view(it["id"]))):
        text = _text(view)
        # 數字的位數依正常波動決定（與畫面同一個寫法；L3 第一輪紅隊：固定 4 位有效數字在 TEP 量級會對不起來）
        shown = wb._with_unit(it['direction']['value'], unit, it['direction']['normal_sd'])
        assert f"這段平均 {shown}" in text and "未宣告單位" not in text, (where, text)


def test_ti12_demo_data_case_says_the_unit_is_undeclared(line, monkeypatch):
    """T-I12 WHY：示範資料沒有單位宣告；畫面要說「未宣告單位」，而不是只給一個沒有單位的數字。"""
    _point_ui(monkeypatch, line.reg, line.md, line.inc, line.ws)
    assert "未宣告單位" in _text(ui._event_evidence_view(line.it["id"]))
    assert "未宣告單位" in _text(fleet._alarm_history_view([line.it]))


# ---------------------------------------------------------------- 套用線（§3.3）

def test_applied_line_case_shows_the_parameter_card_without_drawing_other_data(line, monkeypatch, tmp_path):
    """§3.3 WHY：資料管理報告開的待辦，列號是報告內的列號——主因卡照顯示（主因、偏高或偏低），但不拿別的資料畫趨勢、
    不重算，指路到那份報告。"""
    inc = tmp_path / "incidents.json"
    inc.write_text(Path(line.inc).read_text(encoding="utf-8"), encoding="utf-8")
    it = line.it
    _rewrite(inc, it["id"], evidence=[{"key": "w", "source_mode": "workspace", "report_id": "r1", "report_title": "九月報告",
                                       "worst": {"start": it["window"][0], "end": it["window"][1]}}])
    _point_ui(monkeypatch, line.reg, line.md, inc, line.ws)
    boom = lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("套用線的待辦不得重算或畫別的資料"))  # noqa: E731
    monkeypatch.setattr(demo, "window_detail", boom)
    monkeypatch.setattr(demo, "variable_trend", boom)
    out = ui._event_evidence_view(it["id"], where="line")
    text = _text(out)
    assert f"主因參數：{it['direction']['variable']}" in text and "這段平均" in text and "九月報告" in text
    assert not _graphs(out) and "不拿別的資料畫參數趨勢" in text
    # 期望值改變（L4，devlog 2026-10-14 L3）：指路原本暫寫「資料管理 → 驗證與使用版本」（到了那裡要再選一次產線）；
    # L4 之後改指這條線的「模型與版本」分頁（步驟條「去驗證」帶這條線過去）
    assert "「模型與版本」分頁" in text and "資料管理 → 驗證與使用版本" not in text
    assert {"type": "ui-events", "pid": line.pid, "source": f"inc:{it['id']}"} in _ids(out)


# ---------------------------------------------------------------- T-I2b：T1 交接看盤的切換與點擊數

def test_ti2b_handover_path_switch_and_click_counts(monkeypatch, tmp_path):
    """T-I2b WHY（報告驗收 T1 切換 6 → 2）：交接看盤的人從首頁點 A、看主因參數趨勢、到「下一條需要確認的產線」B、看它的
    參數趨勢、再到 B 的待辦分頁——畫面切換 ≤ 2、點擊 ≤ 5（看參數、換線都在同一頁）。另一條常走的路「上一頁回首頁再點 B」
    照實計數（切換 4），不設上限、不美化（Rule 12）。點擊＝按一次按鈕；切換＝screen 改變。"""
    from test_line_page_l2 import _Browser, _boom, _bundle, _Store
    monkeypatch.setattr(ui, "AssetStore", _Store)
    monkeypatch.setattr(fleet, "line_bundle", _bundle)
    inc = tmp_path / "incidents.json"
    monkeypatch.setattr(ui, "_INCIDENTS", str(inc))
    monkeypatch.setattr(demo, "assets_overview", _boom)
    monkeypatch.setattr(demo, "score_timeline", _boom)
    store = IncidentStore(str(inc))
    cases = {pid: store.open_incident(product=pid, window=[0, 10], health=.3, confidence=.9, top_cause=f"T{pid}").id
             for pid in ("A", "B")}
    rows = json.loads(inc.read_text(encoding="utf-8"))
    for r in rows:  # 套用線的待辦：面板只讀待辦已存的欄位（模擬器的假登錄沒有模型可重算）
        r.update(direction={"variable": r["top_cause"], "z": 2.0, "value": 9.0, "normal_mean": 5.0, "normal_sd": 2.0,
                            "column": r["top_cause"], "data_column": r["top_cause"]},
                 evidence=[{"key": "k", "source_mode": "workspace", "report_title": "報告", "worst": {"start": 0, "end": 10}}])
    inc.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    class Counted(_Browser):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.clicks = self.switches = 0

        def click(self, fn, target, args, value=1):
            before = self.s["screen"]
            super().click(fn, target, args, value)
            self.clicks += 1
            self.switches += self.s["screen"] != before

        def back(self):  # 瀏覽器的上一頁也是按一下
            before = self.s["screen"]
            out = super().back()
            self.clicks += 1
            self.switches += self.s["screen"] != before
            return out

        def see_parameter(self, pid):
            self.panel = self.click_panel(cases[pid])

        def click_panel(self, iid):
            before = self.s["screen"]
            _trigger(monkeypatch, {"type": "line-evidence", "id": iid})
            out, _shown = ui._line_evidence([1], self.s["fleet-line"], None)
            self.clicks += 1
            assert self.s["screen"] == before  # 看參數不換畫面
            return out

    b = Counted(monkeypatch, "")
    b.open_line("A")
    b.see_parameter("A")
    assert "主因參數：TA" in _text(b.panel) and "偏高：" in _text(b.panel)
    b.fleet_open("B", "fleet-next")
    b.see_parameter("B")
    assert "主因參數：TB" in _text(b.panel)
    b.tab_events("B")
    assert b.view() == {"page": "line", "line": "B", "tab": "events"}
    assert (b.switches, b.clicks) == (2, 5), (b.switches, b.clicks)
    # 另一條路：上一頁回首頁再點 B（照實記錄）
    b = Counted(monkeypatch, "")
    b.open_line("A")
    b.see_parameter("A")
    b.back()
    b.open_line("B")
    b.see_parameter("B")
    b.tab_events("B")
    assert b.view() == {"page": "line", "line": "B", "tab": "events"}
    assert (b.switches, b.clicks) == (4, 6), (b.switches, b.clicks)
