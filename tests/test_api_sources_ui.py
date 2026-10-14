"""API 資料來源的畫面（監控設計批次 7：§5.2 精靈第①關第三選項、§5.3 資料管理「從 API 取得」與資料來源區、§9.5 資料
來源卡）WHY 測試（Rule 9）。

WHY：使用者裁決 D4——「希望用 API，但實際只能用文件檔案，希望這兩個功能可以供選擇，選取後來建模」。API 這條路要能從
畫面走完：資料管理建 API 設定（只填環境變數名稱）→ 試抓 → 抓成資料版本（與匯入同一套檢查）→ 精靈用它建模 → 產線頁
綁同一個 API 讓自動監控定期收新資料。這些測試在下列任一情況回來時必須失敗：精靈的 API 選項不能選、或抓完沒有選到那份
資料；設定改了沒重新試抓就照舊保存；同一份設定每存一次就多一個版本；從 API 抓的資料建的線卻只能綁檔案；改用新版本
時明明只改了逾時卻整段重收；畫面或指令列印出金鑰的值。
"""
import io
import json

import pandas as pd
import pytest

from health_index.deploy import demo, monitor, policy
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.data_workspace import DataWorkspace
from health_index.deploy.ingest import SourceCatalog
from frontend import api_sources
from frontend import data_sources as ds
from frontend import data_workspace as dw
from frontend import demo_app  # noqa: F401 先在 conftest 的隔離路徑下載入
from test_workspace_datasets import FEATURES, UNITS, _AT, _csv, _mapping
from tools.mock_source_api import MockSourceApi

TOKEN = "tok-ui-5d2e-SECRET"
START, END = "2026-09-01T00:00:00+08:00", "2026-09-30T00:00:00+08:00"


def _text(component) -> str:
    return json.dumps(component.to_plotly_json(), ensure_ascii=False, default=str)


@pytest.fixture
def api_own(tmp_path, monkeypatch):
    """一個模擬 API（每小時一筆、3 個參數、480 筆，與資料管理測試同一份資料），環境變數指到這次測試的資料夾。"""
    ws, md = tmp_path / "ws", tmp_path / "models"
    md.mkdir()
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(ws))
    monkeypatch.setenv("PIMS_TOKEN", TOKEN)
    recs = pd.read_csv(io.BytesIO(_csv()), dtype=str, keep_default_na=False).to_dict("records")
    api = MockSourceApi(recs, time_key="時間", token=TOKEN)
    api.start()
    yield dict(ws=ws, md=md, reg=str(md / "registry.json"), api=api, recs=recs)
    api.stop()


def _spec(api_own, **conn):
    c = {"url": api_own["api"].url, "time_params": {"start": "start", "end": "end", "format": "iso_utc"},
         "auth": {"type": "bearer", "env": "PIMS_TOKEN"}, "response": {"format": "json_records", "records_path": "data.items"},
         "retries": 0}
    c.update(conn)
    return {"kind": "api", "title": "A 線 PI API", "connection": c, "mapping": _mapping()}


def test_wizard_api_option_pulls_history_into_a_data_version_and_selects_it(api_own, monkeypatch):
    """§5.2 WHY（D4）：第①關「從 API 抓一段歷史資料」要能選；沒有 API 設定時講清楚去哪裡建；抓完存成資料版本，下拉
    選單改選它（之後的選段、建模、驗收與自家檔案資料相同）。"""
    ui = demo_app
    monkeypatch.setattr(ui, "_DATA_DIR", str(api_own["ws"]))
    api_opt = next(o for o in ui._source_options() if o["value"] == "api")
    assert not api_opt.get("disabled") and "存成資料版本" in api_opt["label"]
    style, options, hint = ui._wiz_api_box("api")
    assert style["display"] == "block" and options == [] and "資料管理" in hint and "從 API 取得" in hint
    spec = SourceCatalog(api_own["ws"]).save_spec(_spec(api_own), by="王小明", reason="IT 文件 v1")
    _style, options, _hint = ui._wiz_api_box("api")
    assert [o["value"] for o in options] == [spec["id"]]
    msg, pulled, *_ = ui._wiz_api_pull(1, spec["id"], START, END, "", "王小明", [])
    assert pulled is ui.no_update and "名稱" in str(msg)
    msg, pulled, *_ = ui._wiz_api_pull(1, spec["id"], START, END, "A 線 9 月（API）", "王小明", [])
    assert "已抓成資料版本" in str(msg) and "480" in str(msg) and wsd.is_own(pulled)
    other = wsd.dataset_name(SourceCatalog(api_own["ws"]).pull_history(
        spec["id"], START, "2026-09-05T00:00:00+08:00", title="較早抓的一份", by="王小明")["id"], 1)
    # 這次 callback 是「剛抓好」觸發的（P1-M7 第 2 輪起只有這時才改選剛抓的那份，見下一個測試）：畫面原本選著另一份也要改選
    options, value = ui._wiz_source("api", {"mode": "new"}, other, pulled, triggered="wiz-pulled")
    assert value == pulled and any("A 線 9 月（API）" in o["label"] for o in options)
    assert ui._wiz_api_box("demo")[0] == {"display": "none"}


def test_wizard_pulled_data_never_overrides_a_later_choice_or_a_data_page_preset(api_own, monkeypatch):
    """P1-M7 第 2 輪（驗證者 blocking 1）WHY：精靈裡抓過 X 之後，wiz-pulled 會一直留在記憶體。若每次重算下拉選單都優先選它，
    (1) 之後從資料管理按 Y 的「用這份資料建第一個基準」進精靈，畫面會選到 X——模型就用錯的資料建（批次 4 既有行為的回歸）；
    (2) 抓完後使用者手動改選 Y、再切換來源選項，又被改回 X。只有「剛抓好」這一次（觸發者是 wiz-pulled）才改選剛抓的那份。"""
    ui = demo_app
    monkeypatch.setattr(ui, "_DATA_DIR", str(api_own["ws"]))
    cat = SourceCatalog(api_own["ws"])
    spec = cat.save_spec(_spec(api_own), by="王小明", reason="IT 文件 v1")
    x = wsd.dataset_name(cat.pull_history(spec["id"], START, END, title="精靈裡抓的 X", by="王小明")["id"], 1)
    y = wsd.dataset_name(cat.pull_history(spec["id"], START, "2026-09-05T00:00:00+08:00", title="資料管理的 Y",
                                          by="王小明")["id"], 1)
    _o, value = ui._wiz_source("workspace", {"mode": "new", "preset": y}, x, x, triggered="wiz-proc")
    assert value == y  # 從資料管理帶 Y 進來：必須選 Y，不是之前抓過的 X
    _o, value = ui._wiz_source("api", {"mode": "new"}, y, x, triggered="wiz-source")
    assert value == y  # 手動改選 Y 後切換來源：保持 Y
    _o, value = ui._wiz_source("workspace", {"mode": "new"}, y, x, triggered="wiz-pulled")
    assert value == x  # 剛抓好的那一次：改選 X
    _o, value = ui._wiz_source("workspace", {"mode": "new"}, y, x)  # 不在 callback 裡（沒有觸發者）：不當成剛抓好
    assert value == y


def test_wizard_api_range_confirmation_must_follow_a_shown_warning(tmp_path, monkeypatch):
    """P1-M7 第 2 輪（驗證者 blocking 2）WHY：使用者裁決 P0-11 Q5——數值逐步越過量測極限時要「醒目提醒**且**必須勾選」才
    保存。精靈的勾選框若一直看得到、可以事先勾好，或上一次的確認沿用到不同設定／時段的下一次抓取，等於沒看到提醒就確認。
    所以（照資料管理的做法）：勾選框預設隱藏；第一次抓到疑似越界一定先顯示提醒（指名參數）並清掉勾選；只有對**同一份設定、
    同一時段**看過提醒後勾選才算數；抓成功、或改了設定／時段後，清空勾選並再隱藏。"""
    from test_ingest_api import TOKEN as API_TOKEN, _rec, _spec as _ingest_spec
    from test_ingest_file import MAPPING
    ws = tmp_path / "ws"
    monkeypatch.setenv("PIMS_TOKEN", API_TOKEN)
    ui = demo_app
    monkeypatch.setattr(ui, "_DATA_DIR", str(ws))
    box = next(c for c in _walk(html_root(ui._wizard_view())) if getattr(c, "id", None) == "wiz-api-range-box")
    assert box.style == {"display": "none"}  # 一開始看不到勾選框：不能在提醒之前就勾好
    recs = [_rec(i, TI101=80.0 + 0.2 * i) for i in range(30)]
    s0, s1, s2 = "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00", "2026-10-08T00:28:00+08:00"
    with MockSourceApi(recs, token=API_TOKEN) as api:
        cat = SourceCatalog(ws)
        spec = cat.save_spec(dict(_ingest_spec(api.url), mapping=dict(MAPPING, valid_ranges={"TI101": [None, 82.0]})),
                             by="王小明", reason="測試")
        # 事先勾好（例如上一次留下的勾選）、還沒看過提醒：第一次一定先看到提醒，不保存
        msg, pulled, style, checked, asked = ui._wiz_api_pull(1, spec["id"], s0, s1, "A", "王小明", ["confirmed"], None)
        assert pulled is ui.no_update and "量測極限" in str(msg) and "TI101" in str(msg)
        assert style.get("display") != "none" and checked == [] and asked
        assert not DataWorkspace(ws).snapshots()
        # 看過提醒但沒勾：仍不保存
        msg, pulled, *_ = ui._wiz_api_pull(1, spec["id"], s0, s1, "A", "王小明", [], asked)
        assert pulled is ui.no_update
        # 看過的是 s0–s1，改了時段：前一次的提醒不算數，重新提醒
        msg, pulled, style, checked, asked2 = ui._wiz_api_pull(1, spec["id"], s0, s2, "A", "王小明", ["confirmed"], asked)
        assert pulled is ui.no_update and "量測極限" in str(msg) and checked == [] and asked2 != asked
        # 同一份設定、同一時段看過提醒後勾選：保存；勾選清空、勾選框收起、提醒紀錄清掉
        msg, pulled, style, checked, asked3 = ui._wiz_api_pull(1, spec["id"], s0, s2, "A", "王小明", ["confirmed"], asked2)
        assert wsd.is_own(pulled) and style == {"display": "none"} and checked == [] and asked3 is None
    # 改設定、時段或重新進精靈：勾選清空、收起、提醒紀錄清掉
    assert ui._wiz_api_range_reset(spec["id"], s0, s1, "api", None) == ([], {"display": "none"}, None)


def test_api_pull_points_out_undeclared_text_on_screen(tmp_path, monkeypatch):
    """Q-M3 WHY（P1-M7 第 2 輪）：API 抓歷史資料遇到沒宣告的文字只當無效值，但「醒目指出位置」是裁決的一部分——精靈抓完、
    資料管理保存訊息、之後在資料管理點選這份資料版本，都要用醒目（警示）樣式寫出哪個參數、什麼文字、幾格、資料時間，並提示
    可以在無效值代碼宣告它。只寫「已抓成資料版本」會讓人以為資料全都完好。"""
    from dash import Dash
    from test_ingest_api import TOKEN as API_TOKEN, _rec, _spec as _ingest_spec
    ws = tmp_path / "ws"
    monkeypatch.setenv("PIMS_TOKEN", API_TOKEN)
    ui = demo_app
    monkeypatch.setattr(ui, "_DATA_DIR", str(ws))
    recs = [_rec(i) for i in range(30)]
    recs[7]["PI201"] = "Bad Input"
    s0, s1 = "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00"
    with MockSourceApi(recs, token=API_TOKEN) as api:
        spec = SourceCatalog(ws).save_spec(_ingest_spec(api.url), by="王小明", reason="測試")
        msg, pulled, *_ = ui._wiz_api_pull(1, spec["id"], s0, s1, "A", "王小明", [], None)
    assert wsd.is_own(pulled)
    text = _text(msg)
    assert "warning" in text and "PI201" in text and "Bad Input" in text and "2026-10-08 00:07" in text
    assert "無效值代碼" in text and "無法判讀" in text
    rec = DataWorkspace(ws).snapshots()[0]
    saved = _text(dw.save_message(rec))
    assert "warning" in saved and "Bad Input" in saved and "PI201" in saved and "2026-10-08 00:07" in saved
    app = Dash(__name__)
    dw.register(app, data_dir=ws, registry_path=ws / "registry.json", models_dir=ws)
    calls = {v["callback"].__name__: v["callback"].__wrapped__ for v in app.callback_map.values()}
    info = _text(calls["selected_snapshot"](rec["id"])[0])
    assert "warning" in info and "Bad Input" in info and "PI201" in info


def test_data_page_api_tab_saves_the_setting_and_pulls_like_an_import(api_own):
    """§5.3 WHY：資料管理「從 API 取得」＝存 API 設定（只存環境變數名稱）＋抓成資料版本；試抓之後改了設定或時段要重新
    試抓（免得照沒看過的欄位保存）；設定沒變再存不多一個版本，改了逾時就存成新版本（要對得上畫面帶入的版本）。"""
    ws = api_own["ws"]
    form = {**api_sources.DEFAULT_FORM, "title": "A 線 PI API", "url": api_own["api"].url, "token_env": "PIMS_TOKEN",
            "retries": 0}
    conn = api_sources.connection_from_form(form)
    t = SourceCatalog(ws).test_spec({"kind": "api", "title": "草稿", "connection": conn}, start=START, end=END)
    assert t["ok"] and "時間" in t["columns"] and TOKEN not in json.dumps(t["url"])
    units = [{"source": c, "unit": UNITS[c], "codes": dw.DEFAULT_CODES_TEXT, "low": "", "high": ""} for c in FEATURES]
    mapping_values = ("A 線 9 月（API）", "時間", "Asia/Taipei", 3600, "機台", None, "產品", None, "模式", None, "批次", None,
                      list(FEATURES), units, [])

    def save(f, parsed, loaded=None, reason="依 IT 提供的 API 文件 v1"):
        return api_sources.save_and_pull(ws, f, start=START, end=END, by="王小明", reason=reason, parsed=parsed,
                                         loaded=loaded, mapping_values=mapping_values,
                                         declaration_fields=dw.declaration_fields)
    stale = save(form, {"api": True, "digest": "舊的"})
    assert stale["kind"] == "error" and "試抓" in stale["text"]
    parsed = {"api": True, "digest": api_sources.draft_digest(conn, START, END)}
    assert save(form, parsed, reason="")["kind"] == "error"
    out = save(form, parsed)
    assert out["kind"] == "ok", out
    assert out["snapshot"]["summary"]["rows"] == 480 and out["loaded"]["revision"] == 1
    specs = SourceCatalog(ws).specs()
    assert len(specs) == 1 and specs[0]["connection"]["auth"] == {"type": "bearer", "env": "PIMS_TOKEN"}
    assert TOKEN not in json.dumps(specs[0], ensure_ascii=False)
    again = save(form, parsed, out["loaded"])
    assert again["kind"] == "ok" and again["loaded"]["revision"] == 1
    form2 = {**form, "timeout": 12}
    parsed2 = {"api": True, "digest": api_sources.draft_digest(api_sources.connection_from_form(form2), START, END)}
    out2 = save(form2, parsed2, out["loaded"])
    assert out2["kind"] == "ok" and out2["loaded"]["revision"] == 2
    old = save(form2, parsed2, out["loaded"])  # 畫面還停在第 1 版：別人（或自己另一個分頁）已改成第 2 版
    assert old["kind"] == "error" and "第 2 版" in old["text"]


def test_form_round_trips_and_params_secret_is_an_env_reference():
    """WHY：「名稱=env:變數名」才是引用環境變數；寫成明文就照明文送給後端擋（不默默改寫）；已存設定帶回欄位要一致。"""
    form = {**api_sources.DEFAULT_FORM, "url": "https://pims.example/api/history", "params": "tag_group=L1\napi_key=env:PIMS_KEY",
            "headers": "X-Trace=Token env:TRACE_KEY", "auth": "basic", "user_env": "PIMS_USER", "pass_env": "PIMS_PASS"}
    conn = api_sources.connection_from_form(form)
    assert conn["params"] == {"tag_group": "L1", "api_key": {"env": "PIMS_KEY"}}
    assert conn["headers"] == {"X-Trace": {"env": "TRACE_KEY", "prefix": "Token "}}
    from health_index.deploy import ingest
    checked = ingest.check_api_connection(conn)
    back = api_sources.form_from_spec({"title": "x", "connection": checked})
    assert api_sources.connection_from_form(back)["params"] == conn["params"]
    assert ingest.env_names(checked) == ["PIMS_KEY", "TRACE_KEY", "PIMS_USER", "PIMS_PASS"]


def test_line_built_from_api_data_binds_the_same_api_and_moves_to_a_new_revision(api_own):
    """§9.5 WHY：用 API 抓的資料建的線，資料來源卡要綁**同一個 API**（不是要人填資料夾），預設從建模資料最後一筆之後開始
    收（Q-M2）、寫明自動監控要讀得到哪個環境變數；之後 API 設定改版，回到卡片「改用最新版本」——只改逾時時沿用同一條資料流。"""
    ws, reg, md = api_own["ws"], api_own["reg"], str(api_own["md"])
    cat = SourceCatalog(ws)
    spec = cat.save_spec(_spec(api_own), by="王小明", reason="IT 文件 v1")
    snap = cat.pull_history(spec["id"], START, END, title="A 線 9 月（API）", by="王小明")
    name = wsd.dataset_name(snap["id"], 1)
    p = demo.create_process(reg, display_name="A 線", dataset=name, at=_AT)
    demo.set_line_policy(reg, ws, p["id"], "stop_gap_minutes", 240, by="王小明", reason="每小時一筆",
                         expected_version=policy.read(ws)["version"])
    info = ds.card_data(ws, reg, md, p["id"])
    assert info["defaults"]["api"]["spec_id"] == spec["id"] and info["defaults"]["api"]["env"] == ["PIMS_TOKEN"]
    text = _text(ds.source_card(info, where="fleet"))
    assert "綁定 API 資料來源" in text and "PIMS_TOKEN" in text and api_own["api"].url in text
    assert "src-folder" not in text and TOKEN not in text
    # TF-3 (c)：API 表單的「只收這個時間之後」也以台灣時間寫（同一個時刻、帶 +08:00），不顯示 UTC 寫法——工廠的線走 API
    shown = pd.Timestamp(info["defaults"]["start_after"]).tz_convert("Asia/Taipei").isoformat()
    assert shown.endswith("+08:00") and info["defaults"]["start_after"].endswith("+00:00")
    assert shown in text and info["defaults"]["start_after"] not in text and "以台灣時間（+08:00）寫" in text
    out = ds.bind_action(ws, reg, md, p["id"], {"start": info["defaults"]["start_after"], "actor": "王小明",
                                               "reason": "A 線開始自動監控"})
    assert out["ok"], out
    b = out["binding"]
    assert b["spec"]["id"] == spec["id"] and pd.Timestamp(b["start_after"]) == pd.Timestamp(info["defaults"]["start_after"])
    last = pd.Timestamp(api_own["recs"][-1]["時間"])
    api_own["api"].records.append(dict(api_own["recs"][-1], 時間=(last + pd.Timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")))
    now = (last + pd.Timedelta(hours=2)).tz_localize("Asia/Taipei").isoformat()
    rep = monitor.run_once(md, str(ws), now=now)
    assert rep.exit_code == 0, rep.lines
    assert len(cat.stream(b["stream_id"], FEATURES)) == 1
    cat.save_spec({**_spec(api_own, timeout_s=12), "id": spec["id"]}, by="王小明", reason="逾時加長", expected_revision=1)
    text = _text(ds.source_card(ds.card_data(ws, reg, md, p["id"]), where="fleet"))
    assert "改用最新版本（第 2 版）" in text
    moved = ds.bind_action(ws, reg, md, p["id"], {"actor": "王小明", "reason": "改用第 2 版"})
    assert moved["ok"] and "沿用同一條資料流" in moved["text"] and moved["binding"]["stream_id"] == b["stream_id"]
    same = ds.bind_action(ws, reg, md, p["id"], {"actor": "王小明", "reason": "再按一次"})
    assert not same["ok"] and "最新版本" in same["text"]


def test_source_list_and_monitor_status_show_env_status_but_never_the_value(api_own, capsys, monkeypatch):
    """WHY（設計紅隊 1-M9）：網頁與自動監控常是不同帳號，要看得出「這個程式讀不讀得到金鑰」，但畫面與指令列只能寫
    已設定／未設定，絕不能印出值。"""
    ws = api_own["ws"]
    SourceCatalog(ws).save_spec(_spec(api_own, params={"api_key": {"env": "PIMS_KEY"}}), by="王小明", reason="測試")
    text = _text(api_sources.specs_view(ws))
    assert "PIMS_TOKEN（已設定）" in text and "PIMS_KEY（未設定）" in text and TOKEN not in text
    monkeypatch.setenv("HEALTH_INDEX_MODELS_DIR", str(api_own["md"]))
    monkeypatch.chdir(api_own["md"])
    assert monitor.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "PIMS_TOKEN（已設定）" in out and "PIMS_KEY（未設定）" in out and TOKEN not in out


def test_demo_app_wires_the_api_screens():
    """WHY：按鈕要真的接到後端——精靈第①關抓取、資料管理試抓／保存／資料來源清單都要有 callback 與版面元件。"""
    keys = " ".join(demo_app.app.callback_map)
    for k in ("wiz-api-result.children", "wiz-pulled.data", "dm-api-test-message.children", "dm-sources-list.children",
              "dm-api-box.style", "wiz-api-range-asked.data"):
        assert k in keys, k
    ids = {str(getattr(c, "id", "")) for c in _walk(demo_app.app.layout)}
    assert {"wiz-api-box", "dm-api-box", "dm-source-kind", "dm-api-save"} <= ids


# ---------------------------------------------------------------- P1-M7 收尾

def _range_setup(ws, api_url, *, ranges=None, title="A 線 PI API"):
    from test_ingest_api import _spec as _ingest_spec
    from test_ingest_file import MAPPING
    return SourceCatalog(ws).save_spec(dict(_ingest_spec(api_url, title=title),
                                            mapping=dict(MAPPING, valid_ranges=ranges or {"TI101": [None, 82.0]})),
                                       by="王小明", reason="測試")


def test_wizard_range_confirmation_is_bound_to_the_warned_setting_revision_and_parameters(tmp_path, monkeypatch):
    """P1-M7 收尾 (5) WHY：使用者裁決 P0-11 Q5——數值逐步越過量測極限要「醒目提醒**且**勾選確認」才保存；確認只對**看過的
    那次提醒**有效。第 2 輪的驗證者以變異證明其中兩道防護沒有測試保護（拿掉後測試仍全過），另指出第三個缺口：
    (a) 對設定 A 看過提醒後勾選，換成設定 B 時舊勾選不能算數（B 的提醒還沒看過）；
    (b) 提醒之後別人把設定改版，確認仍要抓**提醒的那一版**（新版的欄位對應或量測極限沒人看過）；
    (c) 提醒與確認之間資料變了（結束時間在未來、API 補送），疑似越界的參數多了一個 PI201——針對 TI101 的確認不能把
        沒被點名的 PI201 一起帶過，要重新提醒（提醒紀錄因此要記下被提醒的參數）。"""
    from test_ingest_api import TOKEN as API_TOKEN, _rec
    ws = tmp_path / "ws"
    monkeypatch.setenv("PIMS_TOKEN", API_TOKEN)
    ui = demo_app
    monkeypatch.setattr(ui, "_DATA_DIR", str(ws))
    s0, s1 = "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00"
    recs = [_rec(i, TI101=80.0 + 0.2 * i) for i in range(30)]
    with MockSourceApi(recs, token=API_TOKEN) as api:
        cat = SourceCatalog(ws)
        a = _range_setup(ws, api.url, title="A 設定")
        b = _range_setup(ws, api.url, title="B 設定")
        # (a) 看過 A 的提醒後勾選，但畫面改選了 B：B 的提醒沒看過，勾選不算數
        *_, asked_a = ui._wiz_api_pull(1, a["id"], s0, s1, "A", "王小明", [], None)
        assert asked_a and asked_a["spec"] == a["id"] and asked_a["columns"] == ["TI101"]
        msg, pulled, style, checked, asked_b = ui._wiz_api_pull(1, b["id"], s0, s1, "A", "王小明", ["confirmed"], asked_a)
        assert pulled is ui.no_update and "量測極限" in str(msg) and checked == [] and asked_b["spec"] == b["id"]
        assert not DataWorkspace(ws).snapshots()
        # (b) 提醒之後 A 被改版（別人改了量測極限）：確認抓的是提醒的第 1 版
        old = cat.spec(a["id"])
        cat.save_spec(dict(old, mapping=dict(old["mapping"], valid_ranges={"TI101": [None, 81.0]})),
                      by="李小華", reason="改量測極限", expected_revision=1)
        assert cat.spec(a["id"])["revision"] == 2
        msg, pulled, *_ = ui._wiz_api_pull(1, a["id"], s0, s1, "A 第 1 版", "王小明", ["confirmed"], asked_a)
        assert wsd.is_own(pulled), str(msg)
        assert cat.pulls()[0]["spec"] == {"id": a["id"], "revision": 1, "title": "A 設定"}
        snap = DataWorkspace(ws).snapshots()[0]
        assert snap["mapping"]["valid_ranges"] == {"TI101": [None, 82.0]}
        assert snap["range_confirmation"] == {"confirmed": True, "columns": ["TI101"]}
        # (c) 提醒（只點名 TI101）之後資料變了，PI201 也疑似越界：不能沿用確認，要重新提醒並點名 PI201
        c = _range_setup(ws, api.url, title="C 設定", ranges={"TI101": [None, 82.0], "PI201": [None, 2.5]})
        *_, asked_c = ui._wiz_api_pull(1, c["id"], s0, s1, "C", "王小明", [], None)
        assert asked_c["columns"] == ["TI101"]
        api.records = [dict(r, PI201=round(2.0 + 0.05 * i, 6)) for i, r in enumerate(recs)]
        before = len(DataWorkspace(ws).snapshots())
        msg, pulled, style, checked, asked_c2 = ui._wiz_api_pull(1, c["id"], s0, s1, "C", "王小明", ["confirmed"],
                                                                 asked_c)
        assert pulled is ui.no_update and "PI201" in str(msg) and checked == [] and style.get("display") != "none"
        assert asked_c2["columns"] == ["PI201", "TI101"] and len(DataWorkspace(ws).snapshots()) == before
        msg, pulled, *_ = ui._wiz_api_pull(1, c["id"], s0, s1, "C", "王小明", ["confirmed"], asked_c2)
        assert wsd.is_own(pulled), str(msg)
        newest = max(DataWorkspace(ws).snapshots(), key=lambda r: r["created_at"])
        assert sorted(newest["range_confirmation"]["columns"]) == ["PI201", "TI101"]


def test_wizard_range_reset_is_wired_to_all_five_triggers():
    """P1-M7 收尾 (5) WHY：「換了設定、時段、資料來源選項或重新進精靈，之前的提醒與勾選都不算數」靠 _wiz_api_range_reset 的
    五個觸發（設定、開始、結束、資料來源選項、wiz-proc）。少接任何一個，舊勾選就會在沒看到新提醒的情況下沿用——第 2 輪驗證
    者只在 callback_map 手動確認過，沒有測試鎖住。"""
    want = ("wiz-api-range.value", "wiz-api-range-box.style", "wiz-api-range-asked.data")
    resets = [v for k, v in demo_app.app.callback_map.items()  # 同時清勾選、收起勾選框、清提醒紀錄的 callback
              if all(w + "@" in k for w in want) and not any(i["id"] == "wiz-api-pull" for i in v["inputs"])]
    assert len(resets) == 1, [list(demo_app.app.callback_map)]
    triggers = {(i["id"], i["property"]) for i in resets[0]["inputs"]}
    assert triggers == {("wiz-api-spec", "value"), ("wiz-api-from", "value"), ("wiz-api-to", "value"),
                        ("wiz-source", "value"), ("wiz-proc", "data")}
    assert demo_app._wiz_api_range_reset("x", "a", "b", "api", None) == ([], {"display": "none"}, None)


def test_reusing_a_saved_api_setting_says_mapping_and_invalid_codes_must_be_filled_again():
    """P1-M7 收尾 (6) WHY：資料管理「沿用已存的 API 設定」只帶入連線欄位；下方「確認資料的意義」（欄位對應、單位、無效值
    代碼、量測極限）試抓後會清空、要重新填。畫面沒講，使用者照「沒宣告的文字」提示去改無效值代碼時，才發現整份欄位對應
    要重填（或漏填）。選單旁與沒宣告文字的提示都要寫清楚。"""
    text = _text(api_sources.layout())
    hint = text[text.index("沿用已存的 API 設定"):][:400]
    assert "欄位對應" in hint and "無效值代碼" in hint and "重新填" in hint, hint
    note = dw.undeclared_text_note({"undeclared_text": {"PI201": {"cells": 1, "texts": {"Bad Input": 1}, "first": [
        {"row": 9, "time": "2026-10-07T16:07:00+00:00", "text": "Bad Input"}]}}}, "Asia/Taipei")
    assert "沿用已存的 API 設定" in note and "重新填" in note, note


def html_root(nodes):
    """``_wizard_view()`` 回傳一串元件：包成一個節點方便走訪。"""
    from dash import html
    return html.Div(nodes)


def _walk(node):
    yield node
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            yield from _walk(c)
    elif children is not None and hasattr(children, "children"):
        yield from _walk(children)
