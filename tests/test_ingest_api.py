"""API 資料來源（監控設計批次 7：§4.1、§4.5、§4.6；T-I1–T-I6、M12（API）、M25、M26）WHY 測試（Rule 9）。

WHY：使用者說之後很可能「走 API 要資訊、定期監聽某些線別的資料」（D3），但真實規格還在等 IT（Q-M4）；第一版只做
「寬表＋Basic／Bearer」的最小契約，用本機模擬服務（``tools/mock_source_api.py``）驗收。這些測試在下列任一情況回來時
必須失敗：
- API 抓回的資料和同樣內容的 CSV 匯入正規化結果不同（兩套把關分岔，D-3）；
- 金鑰以明文出現在任何存檔文字（抓取紀錄、原始回傳、監控線狀態、執行紀錄、指令列輸出、紀錄檔、例外訊息）——含放在
  網址參數裡的金鑰；設定裡能寫明文金鑰、網址能帶帳密或查詢字串；
- 網頁抓歷史不重試暫時錯誤、或對認證錯誤一直重試；自動監控在同一輪重試（一個斷線的來源吃光整輪預算）；
- 回傳時間倒退或欄位不一致卻照收；超過 24 小時的請求不分段、或分段後重複／漏資料；
- 來源暫時連不上被寫成「沒有新資料」；三條線共用的來源斷了，每條線各等一次逾時；網頁「立即檢查」被不回應的服務卡住。
"""
import base64
import json
import sqlite3
import time
import zlib
from pathlib import Path
from urllib.parse import quote, quote_plus

import numpy as np
import pandas as pd
import pytest

from health_index.deploy import demo, monitor, policy
from health_index.deploy.data_workspace import DataWorkspace, RangeConfirmationRequired
from health_index.deploy.ingest import SourceCatalog, SourceError
from test_ingest_file import CONTRACT, FEATURES, MAPPING
from tools.mock_source_api import MockSourceApi

TOKEN = "tok-7f3a9c-Bearer-SECRET"
KEY = "key+with/slash=and&amp"           # 放在網址參數裡的金鑰：網址編碼後的樣子和原字不同，兩種都要遮
USER, PASSWORD = "svc_reader", "pw-Basic-9q8w7e"
ENV = {"PIMS_TOKEN": TOKEN}
T0 = pd.Timestamp("2026-10-08 00:00")    # 台北時間（MAPPING 宣告 Asia/Taipei）
START = "2026-10-07T23:59:00+08:00"


def _ti(i):
    return round(80.0 + 0.123456789 * np.sin(i / 7.0), 9)


def _pi(i):
    return round(2.0 + 0.0123456789 * np.cos(i / 5.0), 10)


def _rec(i, **over):
    r = {"time": (T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M"), "TI101": _ti(i), "PI201": _pi(i)}
    r.update(over)
    return r


def _npz_text(path) -> str:
    """D1（W1 §7）：資料版本的資料檔是 npz，文字欄是 UTF-32（<U）；當 UTF-8 文字掃永遠找不到金鑰，測試會在該紅的時候綠
    （Rule 9）。逐成員讀成陣列（allow_pickle=False），把文字陣列的值與 manifest 的 JSON 接成文字再掃。"""
    import io
    import zipfile
    parts = []
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            arr = np.lib.format.read_array(io.BytesIO(zf.read(info)), allow_pickle=False)
            if info.filename == "manifest.npy":
                parts.append(arr.tobytes().decode("utf-8"))
            elif arr.dtype.kind == "U":
                parts.extend(str(v) for v in arr.tolist())
    return "\n".join(parts)


def _csv_text(recs):
    lines = ["time,TI101,PI201"]
    for r in recs:
        lines.append(",".join("" if r[k] is None else str(r[k]) for k in ("time", "TI101", "PI201")))
    return "\n".join(lines) + "\n"


def _conn(url, **over):
    c = {"url": url, "params": {}, "time_params": {"start": "start", "end": "end", "format": "iso_utc"},
         "auth": {"type": "bearer", "env": "PIMS_TOKEN"},
         "response": {"format": "json_records", "records_path": "data.items"},
         "timeout_s": 5, "retries": 2, "backoff_s": 0, "settle_seconds": 120}
    c.update(over)
    return c


def _spec(url, title="A 線 PI API", mapping=None, **over):
    return {"kind": "api", "title": title, "connection": _conn(url, **over), "mapping": dict(mapping or MAPPING)}


def _setup(tmp_path, url, *, start_after=START, name="A 線", **over):
    models, data = tmp_path / "models", tmp_path / "ws"
    models.mkdir(exist_ok=True)
    data.mkdir(exist_ok=True)
    reg = str(models / "registry.json")
    p = demo.create_process(reg, display_name=name, dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    cat = SourceCatalog(data)
    spec = cat.save_spec(_spec(url, **over), by="王小明", reason="依 IT 提供的 API 文件")
    b = cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=start_after, contract=CONTRACT,
                      by="王小明", reason="開始自動監控")
    return cat, b, reg, p, spec


def _variants(*secrets):
    out = set()
    for s in secrets:
        out |= {s, quote_plus(s), quote(s, safe="")}
    out.add(base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode())
    return out


def _sqlite_text(path):
    """一個 SQLite 檔裡所有表的所有值（位元組先試 zlib 解壓）→ 一大段文字（找金鑰用）。"""
    con = sqlite3.connect(path)
    try:
        parts = []
        for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            for row in con.execute(f'SELECT * FROM "{name}"').fetchall():
                for v in row:
                    if isinstance(v, bytes):
                        try:
                            v = zlib.decompress(v)
                        except zlib.error:
                            pass
                        v = v.decode("utf-8", errors="replace")
                    parts.append(str(v))
        return "\n".join(parts)
    finally:
        con.close()


# ---------------------------------------------------------------- T-I1 與檔案匯入同一套把關

def test_ti1_api_history_and_csv_import_normalize_bit_for_bit_the_same(tmp_path):
    """T-I1 WHY（D-3）：API 抓回來的資料要和同樣內容的 CSV 手動匯入走同一套正規化（時區、單位、無效值、量測極限）；
    兩邊結果只要差一點點，用 API 建的模型和用檔案驗證的結果就對不起來。空值（JSON null）要和 CSV 空白一樣當無效。"""
    recs = [_rec(i) for i in range(90)]
    recs[10]["TI101"] = None
    ws = tmp_path / "ws"
    with MockSourceApi(recs, token=TOKEN) as api:
        cat = SourceCatalog(ws)
        spec = cat.save_spec(_spec(api.url), by="王小明", reason="測試")
        snap = cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T01:29:00+08:00",
                                title="A 線 API 9 月", by="王小明", environ=ENV)
    store = DataWorkspace(ws)
    up = store.upload("a_line.csv", _csv_text(recs).encode("utf-8"))
    rec2 = store.create_snapshot(up["id"], dict(MAPPING), title="A 線 CSV")
    _, f_api = store.read_snapshot(snap["id"])
    _, f_csv = store.read_snapshot(rec2["id"])
    pd.testing.assert_frame_equal(f_api, f_csv, check_exact=True)
    assert len(f_api) == 90 and np.isnan(f_api["TI101"].iloc[10])
    assert snap["summary"] == rec2["summary"] and snap["mapping"] == rec2["mapping"]
    pull = cat.pull_for_snapshot(snap["id"])
    assert pull["spec"]["id"] == spec["id"] and pull["rows"] == 90 and pull["by"] == "王小明"


def test_ti1_api_stream_and_file_stream_store_the_same_values(tmp_path):
    """T-I1 WHY（延伸到自動監控）：同樣的資料從 API 收、或從匯出檔收，資料流裡的時間與數值要逐位相同——評分只看資料流，
    來源不同不能讓分數不同。"""
    recs = [_rec(i) for i in range(60)]
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, b, reg, *_ = _setup(tmp_path, api.url)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
    assert r.ok and r.new_rows == 60, r.error
    folder = tmp_path / "share"
    folder.mkdir()
    (folder / "L1.csv").write_bytes(_csv_text(recs).encode("utf-8"))
    p2 = demo.create_process(reg, display_name="B 線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    fspec = cat.save_spec({"kind": "file", "title": "B 線匯出檔",
                           "connection": {"folder": str(folder), "pattern": "L1*.csv",
                                          "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1,
                                                    "sheet": None}, "settle_seconds": 0},
                           "mapping": dict(MAPPING)}, by="王小明", reason="測試")
    fb = cat.bind_line(reg, p2["id"], fspec["id"], machine="L1", start_after=None, contract=CONTRACT, by="王小明",
                       reason="測試")
    assert cat.ingest_once(fb["stream_id"], registry_path=reg).new_rows == 60
    a = cat.stream(b["stream_id"], FEATURES).frame()
    f = cat.stream(fb["stream_id"], FEATURES).frame()
    pd.testing.assert_frame_equal(a[["timestamp", *FEATURES]], f[["timestamp", *FEATURES]], check_exact=True)


# ---------------------------------------------------------------- T-I2 金鑰

def test_ti2_missing_secret_names_only_the_variable_and_which_program(tmp_path):
    """T-I2 WHY：金鑰只放在執行程式的 Windows 帳號環境變數。讀不到時要講清楚「哪個變數、哪個程式讀不到」（網頁和自動
    監控常是不同帳號或沒重新啟動），而且不能是「連不上」這種會讓人去查網路的錯誤。"""
    with MockSourceApi([_rec(i) for i in range(30)], token=TOKEN) as api:
        cat, b, reg, p, spec = _setup(tmp_path, api.url)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ={}, registry_path=reg)
        assert not r.ok and r.error["code"] == "auth" and not r.error["retryable"]
        assert "PIMS_TOKEN" in r.error["message"] and "自動監控" in r.error["message"]
        t = cat.test_spec(_spec(api.url), start="2026-10-08T00:00:00+08:00", end="2026-10-08T00:30:00+08:00",
                          environ={})
        assert not t["ok"] and t["error"]["code"] == "auth" and "PIMS_TOKEN" in t["error"]["message"]
        assert "網頁" in t["error"]["message"]
        assert not api.calls  # 讀不到金鑰就不送請求（不會帶空的認證去打 API）
        with pytest.raises(SourceError) as e:
            cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:30:00+08:00", title="x",
                             by="王小明", environ={})
        assert e.value.code == "auth" and "PIMS_TOKEN" in str(e.value)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
        assert r.ok and r.new_rows == 30


def test_ti2_secret_never_appears_in_any_saved_text_including_url_params(tmp_path, monkeypatch, capsys):
    """T-I2（擴大）WHY：金鑰不得明文進任何紀錄或畫面。放在網址參數的金鑰會出現在請求網址裡（錯誤訊息為了好查會附網址）；
    回應內容也可能回顯認證。抓取紀錄、原始回傳、資料流游標、監控線狀態、執行紀錄、指令列輸出、紀錄檔、例外訊息都要逐字
    遮成 ***——遮蔽要確實發生（訊息裡看得到 ***），不是因為根本沒寫網址而「剛好」沒有金鑰。"""
    import logging
    models, data = tmp_path / "models", tmp_path / "ws"
    models.mkdir()
    data.mkdir()
    monkeypatch.setenv("HEALTH_INDEX_MODELS_DIR", str(models))
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(data))
    monkeypatch.setenv("PIMS_TOKEN", TOKEN)
    monkeypatch.setenv("PIMS_KEY", KEY)
    monkeypatch.chdir(tmp_path)  # monitor.main 會切到專案資料夾；測完還原
    reg = str(models / "registry.json")
    recs = [_rec(i) for i in range(40)]
    api = MockSourceApi(recs, token=TOKEN, key_param=("api_key", KEY), statuses=[400], echo=True)
    api.start()
    handlers = list(monitor.log.handlers)
    try:
        p = demo.create_process(reg, display_name="A 線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
        cat = SourceCatalog(data)
        spec = cat.save_spec(_spec(api.url, params={"api_key": {"env": "PIMS_KEY"}, "tag_group": "L1"}),
                             by="王小明", reason="測試")
        b = cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=START, contract=CONTRACT, by="王小明",
                          reason="開始自動監控")
        # 1) 自動監控（指令列）：API 回 400 並回顯認證與網址 → 線失敗，訊息附遮過的網址與回應摘要
        assert monitor.main(["run-once"]) == monitor.EXIT_LINE_FAILED
        out = capsys.readouterr().out
        assert "***" in out and "400" in out
        # 2) 回應欄位不一致（格式錯誤）且回顯認證 → 這批原始回傳存檔備查，也要遮
        api.records = [dict(r) for r in recs] + [{"time": "2026-10-08 00:40", "TI101": 1.0}]
        api.echo = True
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", registry_path=reg)
        assert not r.ok and r.error["code"] == "format"
        # 3) 抓歷史資料失敗（401 回顯）的例外訊息、成功的抓取紀錄
        api.statuses = [401]
        with pytest.raises(SourceError) as e:
            cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:30:00+08:00", title="A",
                             by="王小明")
        assert e.value.code == "auth" and "***" in str(e.value)
        api.records = recs
        snap = cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:30:00+08:00", title="A",
                                by="王小明")
        assert cat.pull_for_snapshot(snap["id"])["requests"]
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", registry_path=reg)
        assert r.ok and r.new_rows == 40
        logfile = Path(monitor.log_path(str(data)))
        texts = {"cli": out, "exception": str(e.value), "log": logfile.read_text(encoding="utf-8"),
                 "catalog": _sqlite_text(data / "catalog.sqlite3"),
                 "stream": _sqlite_text(cat.stream_path(b["stream_id"]))}
        for (path,) in [(x,) for x in (data / "artifacts").glob("*")]:
            texts[f"artifact {path.name}"] = (_npz_text(path) if path.suffix == ".npz"  # D1：npz 讀成表再掃
                                              else path.read_text(encoding="utf-8", errors="replace"))
    finally:
        api.stop()
        for h in list(monitor.log.handlers):
            if h not in handlers:
                monitor.log.removeHandler(h)
                h.close()
        logging.getLogger("health_index.monitor").setLevel(logging.NOTSET)
    assert "***" in texts["log"] and "***" in texts["catalog"] and "***" in texts["stream"]
    for where, text in texts.items():
        for s in _variants(TOKEN, KEY):
            assert s not in text, f"{where} 出現金鑰（{s}）"


def test_ti2_basic_auth_works_and_the_encoded_credentials_are_masked(tmp_path):
    """T-I2 WHY（Basic）：Basic 認證送出的是「帳號:密碼」的 base64，原字遮了、編碼後的字串沒遮一樣等於外洩。"""
    recs = [_rec(i) for i in range(20)]
    env = {"PIMS_USER": USER, "PIMS_PASS": PASSWORD}
    with MockSourceApi(recs, basic=(USER, PASSWORD), statuses=[503], echo=True) as api:
        cat, b, reg, *_ = _setup(tmp_path, api.url, retries=0,
                                 auth={"type": "basic", "user_env": "PIMS_USER", "password_env": "PIMS_PASS"})
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=env, registry_path=reg)
        assert not r.ok and r.error["code"] == "unavailable" and "***" in r.error["message"]
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=env, registry_path=reg)
        assert r.ok and r.new_rows == 20
    text = _sqlite_text(cat.stream_path(b["stream_id"])) + _sqlite_text(tmp_path / "ws" / "catalog.sqlite3")
    for s in _variants(USER + ":" + PASSWORD, PASSWORD):
        assert s not in text


# ---------------------------------------------------------------- T-I3 設定面擋住明文憑證

@pytest.mark.parametrize("over, why", [
    ({"url": "https://svc:pw@pims.example/api/history"}, "帳號"),
    ({"url": "https://pims.example/api/history?key=abc"}, "查詢字串"),
    ({"url": "ftp://pims.example/api/history"}, "http"),
    ({"headers": {"X-Api-Key": "abc123"}}, "環境變數"),
    ({"params": {"api_key": {"value": "abc123"}}}, "環境變數"),
    ({"auth": {"type": "bearer", "token": "abc123"}}, "環境變數"),
])
def test_ti3_plain_credentials_or_query_strings_in_the_config_are_rejected(tmp_path, over, why):
    """T-I3 WHY：設定會封存在資料庫、會被備份與搬移；網址裡的帳密、查詢字串裡的金鑰、header 的明文值一旦存進去就收不回。
    從設定面直接擋（config），訊息講要怎麼改。"""
    cat = SourceCatalog(tmp_path / "ws")
    spec = dict(_spec("https://pims.example/api/history"))
    spec["connection"] = {**spec["connection"], **over}
    with pytest.raises(SourceError) as e:
        cat.save_spec(spec, by="王小明", reason="測試")
    assert e.value.code == "config" and why in str(e.value)
    t = cat.test_spec(spec, start="2026-10-08T00:00:00+08:00",
                      end="2026-10-08T01:00:00+08:00", environ=ENV, fetch=lambda *a: pytest.fail("不該送出請求"))
    assert not t["ok"] and t["error"]["code"] == "config"
    assert not (tmp_path / "ws" / "catalog.sqlite3").exists() or not cat.specs()


# ---------------------------------------------------------------- T-I4 重試

def test_ti4_web_history_retries_temporary_errors_but_not_auth_and_the_monitor_never_retries(tmp_path):
    """T-I4 WHY：網頁抓歷史資料是人在等，暫時錯誤（503）照設定重試；401 是設定或金鑰錯，重試只會被鎖帳號。自動監控
    每輪就是重試，同一輪重試會讓一條斷線的線卡住整輪：只呼叫 1 次、ok=False、游標不動，下一輪照常收。"""
    recs = [_rec(i) for i in range(30)]
    with MockSourceApi(recs, token=TOKEN, statuses=[503, 503]) as api:
        cat, b, reg, p, spec = _setup(tmp_path, api.url)
        snap = cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00", title="A",
                                by="王小明", environ=ENV)
        assert len(api.calls) == 3 and snap["summary"]["rows"] == 30
        api.calls.clear()
        api.statuses = [401, 200]
        with pytest.raises(SourceError) as e:
            cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00", title="A",
                             by="王小明", environ=ENV)
        assert e.value.code == "auth" and len(api.calls) == 1
        api.calls.clear()
        api.statuses = [503]
        before = cat.stream_info(b["stream_id"])
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
        assert not r.ok and r.error["code"] == "unavailable" and r.error["retryable"] and len(api.calls) == 1
        after = cat.stream_info(b["stream_id"])
        assert after["watermark"] == before["watermark"] and after["rows"] == before["rows"] == 0
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
        assert r.ok and r.new_rows == 30


# ---------------------------------------------------------------- T-I5 格式

@pytest.mark.parametrize("kind", ["reversed", "keys"])
def test_ti5_out_of_order_or_inconsistent_records_are_a_format_error(tmp_path, kind):
    """T-I5 WHY：回傳時間由晚到早、或各筆欄位不一致，代表 API 的回傳方式和設定不符（或規格變了）；照收會把列號、時間
    與欄位對錯，必須整批不收、明講是格式問題（format），而且游標不動。"""
    recs = [_rec(i) for i in range(20)]
    if kind == "reversed":
        recs = recs[::-1]
    else:
        recs[5] = {"time": recs[5]["time"], "TI101": 1.0, "PI999": 2.0}
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, b, reg, p, spec = _setup(tmp_path, api.url)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
        assert not r.ok and r.error["code"] == "format", r.error
        assert ("早" in r.error["message"]) if kind == "reversed" else ("欄位" in r.error["message"])
        assert cat.stream_info(b["stream_id"])["rows"] == 0
        with pytest.raises(SourceError) as e:
            cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:30:00+08:00", title="A",
                             by="王小明", environ=ENV)
        assert e.value.code == "format"


# ---------------------------------------------------------------- T-I6 分段

def test_ti6_requests_longer_than_24_hours_are_split_complete_and_without_duplicates(tmp_path):
    """T-I6 WHY：單次請求最多 24 小時（API 常有回傳筆數上限）。超過要自動分段；模擬服務兩端都包含，分段邊界上的那一筆
    會被回兩次——結果必須完整、不重複（重複會讓時間重複而整批被擋，漏掉會讓評分少一段）。"""
    recs = [_rec(i) for i in range(0, 3 * 24 * 60, 30)]  # 3 天、每 30 分鐘一筆
    m = dict(MAPPING, sample_seconds=1800)
    with MockSourceApi(recs, token=TOKEN) as api:
        cat = SourceCatalog(tmp_path / "ws")
        spec = cat.save_spec(dict(_spec(api.url), mapping=m), by="王小明", reason="測試")
        snap = cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-10T23:30:00+08:00", title="3 天",
                                by="王小明", environ=ENV)
        spans = [(pd.Timestamp(c["query"]["start"]), pd.Timestamp(c["query"]["end"])) for c in api.calls]
    assert len(spans) == 3 and all(hi - lo <= pd.Timedelta(hours=24) for lo, hi in spans)
    assert all(spans[k][1] == spans[k + 1][0] for k in range(len(spans) - 1))  # 前後相接、不留縫
    _, frame = DataWorkspace(tmp_path / "ws").read_snapshot(snap["id"])
    assert len(frame) == len(recs) == 144 and frame["timestamp"].is_unique and frame["timestamp"].is_monotonic_increasing


def test_ti6_monitor_catch_up_spans_several_requests_without_duplicates(tmp_path):
    """T-I6 WHY（自動監控）：監控停了兩天再開，補收的請求一樣要分段、前後相接、不重複不漏；之後只請求新的時段（已請求過
    的時段不重抓，不然每輪都把整段歷史再要一次）。"""
    recs = [_rec(i) for i in range(0, 2 * 24 * 60, 30)]
    m = dict(MAPPING, sample_seconds=1800)
    with MockSourceApi(recs, token=TOKEN) as api:
        models, data = tmp_path / "models", tmp_path / "ws"
        models.mkdir()
        reg = str(models / "registry.json")
        p = demo.create_process(reg, display_name="A 線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
        cat = SourceCatalog(data)
        spec = cat.save_spec(dict(_spec(api.url), mapping=m), by="王小明", reason="測試")
        b = cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=START,
                          contract=dict(CONTRACT, sample_seconds=1800), by="王小明", reason="測試")
        r = cat.ingest_once(b["stream_id"], now="2026-10-10T00:05:00+08:00", environ=ENV, registry_path=reg)
        assert r.ok and r.new_rows == len(recs) == 96 and len(api.calls) == 3
        api.calls.clear()
        api.records = recs + [_rec(2 * 24 * 60 + 5)]   # 10/10 00:05：上次請求到 00:03 之後才出現的新資料
        r = cat.ingest_once(b["stream_id"], now="2026-10-10T00:10:00+08:00", environ=ENV, registry_path=reg)
        assert r.ok and r.new_rows == 1 and len(api.calls) == 1
        lo = pd.Timestamp(api.calls[0]["query"]["start"])
        assert lo >= pd.Timestamp("2026-10-10T00:03:00+08:00")  # 從上次請求到的時間接著要，不重抓兩天
    frame = cat.stream(b["stream_id"], FEATURES).frame()
    assert len(frame) == 97 and frame["timestamp"].is_unique


def test_settle_seconds_keeps_the_most_recent_values_out_until_they_settle(tmp_path):
    """§4.5 WHY：PI 等系統「現在」附近的值還會被修正，而本設計不回頭重抓已收時段；所以只要到 now − settle_seconds，
    最近 2 分鐘的資料等下一輪再收（不然未到齊的值會永久收進資料流）。"""
    recs = [_rec(i) for i in range(60)]
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, b, reg, *_ = _setup(tmp_path, api.url)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T00:59:30+08:00", environ=ENV, registry_path=reg)
        assert r.ok and r.new_rows == 58  # 00:58 以後（含 00:58:30 之後的 00:59）還沒到齊
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T01:05:00+08:00", environ=ENV, registry_path=reg)
        assert r.ok and r.new_rows == 2


def test_history_pull_treats_undeclared_text_as_invalid_and_points_it_out(tmp_path):
    """Q-M3 WHY：使用者裁決「自動監控／API 遇到沒宣告的文字（Bad Input 等）：當無效值（該段無法判讀、醒目指出位置）；
    **手動匯入檔案**維持擋下」——API 沒有原檔可以修，一格狀態文字擋下就讓那段時間永遠抓不進來（設計 §15 Q-M3 (b)
    寫明「自動監控與 API 抓取時」）。所以：抓歷史資料存成資料版本時，那一格當無效值（NaN，不猜數值）、資料版本記下
    參數、文字、筆數與位置（抓回表格的列號與資料時間）；同樣內容用手動匯入仍擋下；自動監控收資料時同樣當無效值。

    期望值改變（P1-M7 第 2 輪；Rule 9 註明）：第 1 輪把「抓歷史資料＝匯入同一條路」解讀成也要擋下，與裁決字面（只把
    手動匯入檔案排除）不符，驗證者指出後改照裁決字面。"""
    recs = [_rec(i) for i in range(30)]
    recs[7]["PI201"] = "Bad Input"
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, b, reg, p, spec = _setup(tmp_path, api.url)
        snap = cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00", title="A",
                                by="王小明", environ=ENV)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
        assert r.ok and r.new_rows == 30 and r.invalid_text and r.invalid_text[0]["text"] == "Bad Input"
    item = snap["summary"]["undeclared_text"]["PI201"]
    assert item["cells"] == 1 and item["texts"] == {"Bad Input": 1}
    first = item["first"][0]
    assert first["text"] == "Bad Input" and first["row"] == 9  # 抓回後轉成的表格：第 1 列欄名、第 2 列是第 0 筆
    assert pd.Timestamp(first["time"]) == pd.Timestamp("2026-10-08T00:07:00+08:00")  # API 沒有原檔，列號之外給資料時間
    assert "TI101" not in snap["summary"]["undeclared_text"]
    _rec_, frame = DataWorkspace(tmp_path / "ws").read_snapshot(snap["id"])
    assert len(frame) == 30 and np.isnan(frame["PI201"].iloc[7]) and np.isfinite(frame["PI201"].drop(index=7)).all()
    assert snap["summary"]["invalid_x"]["PI201"] == 1
    ws = DataWorkspace(tmp_path / "manual")  # 同樣內容走手動匯入：仍擋下並給原檔列號（第四步 Q4、Q-M3「手動匯入維持擋下」）
    up = ws.upload("same.csv", _csv_text(recs).encode("utf-8"))
    with pytest.raises(ValueError, match="非數值"):
        ws.create_snapshot(up["id"], dict(MAPPING), title="手動")


def test_history_pull_range_confirmation_is_required_like_manual_import(tmp_path):
    """P0-11 Q5 WHY：抓歷史資料時，數值逐步越過宣告的量測極限（像真偏移、不像斷線）一樣要醒目提醒並勾選確認才保存——
    API 這條路不能繞過手動匯入的這道關卡。"""
    recs = [_rec(i, TI101=80.0 + 0.2 * i) for i in range(30)]
    m = dict(MAPPING, valid_ranges={"TI101": [None, 82.0]})
    with MockSourceApi(recs, token=TOKEN) as api:
        cat = SourceCatalog(tmp_path / "ws")
        spec = cat.save_spec(dict(_spec(api.url), mapping=m), by="王小明", reason="測試")
        with pytest.raises(RangeConfirmationRequired):
            cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00", title="A",
                             by="王小明", environ=ENV)
        snap = cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00", title="A",
                                by="王小明", environ=ENV, range_confirmed=True)
    assert snap["range_confirmation"]["confirmed"]


def test_test_spec_fetches_a_preview_without_saving_anything(tmp_path):
    """§4.3 試抓 WHY：在存設定之前先看 API 回什麼欄位、幾筆、前幾列——不封存、不建資料版本、不寫任何檔。"""
    with MockSourceApi([_rec(i) for i in range(30)], token=TOKEN) as api:
        cat = SourceCatalog(tmp_path / "ws")
        t = cat.test_spec({"kind": "api", "title": "草稿", "connection": _conn(api.url)},
                          start="2026-10-08T00:00:00+08:00", end="2026-10-08T00:29:00+08:00", environ=ENV)
    assert t["ok"] and t["columns"] == ["time", "TI101", "PI201"] and t["n_records"] == 30
    assert len(t["rows"]) <= 8 and t["rows"][0]["time"] == "2026-10-08 00:00"
    assert not (tmp_path / "ws").exists()


def test_api_binding_requires_a_start_time(tmp_path):
    """§4.5 WHY：API 只能依時間要資料；沒有「只收這個時間之後」就不知道從哪裡要起（不能預設抓全部歷史）。"""
    with pytest.raises(SourceError) as e:
        _setup(tmp_path, "http://127.0.0.1:9/api/history", start_after=None)
    assert e.value.code == "config" and "開始收" in str(e.value)


def test_changing_only_transport_or_credentials_keeps_the_same_stream(tmp_path):
    """D-7 WHY（API）：換金鑰的環境變數名稱、逾時、重試不影響資料語意，不能開新資料流（會整段重評）；改網址或參數才是
    另一條資料流（從目前水位接續）。"""
    with MockSourceApi([_rec(i) for i in range(30)], token=TOKEN) as api:
        cat, b, reg, p, spec = _setup(tmp_path, api.url)
        assert cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV,
                               registry_path=reg).new_rows == 30
        s2 = cat.save_spec(dict(_spec(api.url, timeout_s=9, auth={"type": "bearer", "env": "PIMS_TOKEN2"}),
                                id=spec["id"]), by="王小明", reason="換金鑰變數", expected_revision=1)
        b2 = cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=None, contract=CONTRACT, by="王小明",
                           reason="改用新版設定", expected_revision=1, spec_revision=s2["revision"])
        assert b2["stream_id"] == b["stream_id"]
        s3 = cat.save_spec(dict(_spec(api.url, params={"tag_group": "L2"}), id=spec["id"]), by="王小明",
                           reason="改參數", expected_revision=2)
        b3 = cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=None, contract=CONTRACT, by="王小明",
                           reason="改參數", expected_revision=2, spec_revision=s3["revision"])
        assert b3["stream_id"] != b["stream_id"] and b3["continues_from_ts"]


# ---------------------------------------------------------------- 自動監控：M12（API）、M25、M26

def _monitor_env(tmp_path, monkeypatch):
    models, data = tmp_path / "models", tmp_path / "ws"
    models.mkdir()
    data.mkdir()
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(data))
    monkeypatch.setenv("HEALTH_INDEX_MODELS_DIR", str(models))
    return str(models), str(data), str(models / "registry.json")


def _body(data, p):
    con = sqlite3.connect(Path(data) / "catalog.sqlite3")
    try:
        (b,) = con.execute("SELECT body FROM monitor_lines WHERE line_key=?",
                           (monitor.line_key(policy.line_ref(p)),)).fetchone()
    finally:
        con.close()
    return json.loads(b)


def test_m12_api_unreachable_is_temporary_not_no_new_data_and_recovery_scores_the_same(tmp_path, monkeypatch):
    """M12（API）WHY（P1-4）：API 連不上（服務停了）→ 線狀態寫「暫時連不上（第 N 次）」，不能寫「沒有新資料」；恢復後
    缺的時段補收齊，評分結果與一直正常的線逐窗相同（不跳窗、不重複）。"""
    from test_monitor_stream import _BASE, DRIFT, _save_model
    from health_index.deploy.assets import AssetStore
    models, data, reg = _monitor_env(tmp_path, monkeypatch)

    def recs(n, drift=range(50, 80)):
        out = []
        for i in range(n):
            ti, pi = _BASE[i]
            out.append({"time": (T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M"),
                        "TI101": round(float(ti + (DRIFT if i in drift else 0.0)), 6), "PI201": round(float(pi), 6)})
        return out
    lines = {}
    apis = {}
    cat = SourceCatalog(data)
    for name in ("A 線", "B 線"):
        p = demo.create_process(reg, display_name=name, dataset="synthetic", at="2026-01-01T00:00:00+08:00")
        m = _save_model(models, f"{p['id']}.joblib")
        AssetStore(reg).record_build(p["id"], path=f"{p['id']}.joblib", dataset="synthetic", golden_range=(3000, 3300),
                                     fingerprint_hi=m.fingerprint_hi, at="2026-01-01T00:00:00+08:00")
        api = MockSourceApi(recs(40), token=TOKEN)
        api.start()
        apis[name] = api
        spec = cat.save_spec(_spec(api.url, title=f"{name} API", settle_seconds=0), by="王小明", reason="測試")
        cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=START, contract=CONTRACT, by="王小明",
                      reason="測試")
        lines[name] = p
    try:
        now = "2026-10-08T00:40:00+08:00"   # 每輪的「現在」＝資料最後一筆之後（settle 0）
        assert monitor.run_once(models, data, now=now, environ=ENV).exit_code == 0
        port = int(apis["A 線"].base_url.rsplit(":", 1)[1])
        apis["A 線"].stop()                       # A 線的 API 服務停了
        apis["B 線"].records = recs(80)
        rep = monitor.run_once(models, data, now="2026-10-08T01:20:00+08:00", environ=ENV)
        ka = monitor.line_key(policy.line_ref(lines["A 線"]))
        assert rep.exit_code == 1 and rep.lines[ka]["failed"]
        body = _body(data, lines["A 線"])
        msg = body["last"]["message"]
        assert "暫時連不上（第 1 次）" in msg and "收資料：沒有新資料" not in msg and body["source"]["error"]["code"] == "unavailable"
        apis["A 線"] = MockSourceApi(recs(120), token=TOKEN)
        apis["A 線"].start(port)                  # 恢復（同一個網址）
        apis["B 線"].records = recs(120)
        assert monitor.run_once(models, data, now="2026-10-08T02:00:00+08:00", environ=ENV).exit_code == 0
    finally:
        for api in apis.values():
            api.stop()
    con = sqlite3.connect(Path(data) / "catalog.sqlite3")
    try:
        def strip(p):
            key = monitor.line_key(policy.line_ref(p))
            eps = [json.loads(b)["id"] for (b,) in con.execute("SELECT body FROM monitor_epochs WHERE line_key=?",
                                                               (key,)).fetchall()]
            rows = con.execute("SELECT body FROM monitor_scores WHERE epoch_id=? ORDER BY start_row", (eps[-1],))
            return [(s["start"], s["status"], s["consecutive"]) for s in (json.loads(b) for (b,) in rows)]
        sa, sb = strip(lines["A 線"]), strip(lines["B 線"])
    finally:
        con.close()
    assert sa == sb and len(sa) == 12


def test_m25_shared_api_source_down_is_waited_for_once_per_round(tmp_path, monkeypatch):
    """M25 WHY（Rule 6）：三條線共用同一個 API（同網址、各自參數）。網路一斷，每條線各等一次逾時會吃光整輪預算；第一條
    逾時後，其餘兩條本輪直接略過並寫明原因，本輪總耗時 ≈ 一次逾時＋少量開銷。"""
    models, data, reg = _monitor_env(tmp_path, monkeypatch)
    monkeypatch.setattr(monitor, "MONITOR_TIMEOUT_S", 1.0)
    cat = SourceCatalog(data)
    with MockSourceApi([_rec(i) for i in range(30)], token=TOKEN, hang_s=4.0) as api:
        ps = []
        for k, name in enumerate(("A 線", "B 線", "C 線")):
            p = demo.create_process(reg, display_name=name, dataset="synthetic", at="2026-01-01T00:00:00+08:00")
            spec = cat.save_spec(_spec(api.url, title=f"{name} API", params={"tag_group": f"L{k}"}), by="王小明",
                                 reason="複製設定、各線不同參數")
            cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=START, contract=CONTRACT, by="王小明",
                          reason="測試")
            ps.append(p)
        t0 = time.monotonic()
        rep = monitor.run_once(models, data, now="2026-10-08T02:00:00+08:00", environ=ENV)
        elapsed = time.monotonic() - t0
        assert len(api.calls) == 1
    assert rep.exit_code == 1 and elapsed < 1.0 + 2.5, elapsed
    msgs = [_body(data, p)["last"]["message"] for p in ps]
    assert sum("同一個資料來源本輪已連不上，略過" in m for m in msgs) == 2
    assert sum("暫時連不上" in m for m in msgs) == 3 and not any("收資料：沒有新資料" in m for m in msgs)


def test_m26_web_check_now_against_a_hanging_api_comes_back_with_the_reason(tmp_path, monkeypatch):
    """M26 WHY：網頁「立即檢查這條線」是在網頁程式裡同步跑；遇到不回應的服務不能卡住畫面——逾時 10 秒、不重試、回來時
    寫明原因（設計值以常數驗證；為了測試快，實際等待改成 1 秒）。排程的自動監控逾時是 30 秒。"""
    from frontend import demo_app as ui
    models, data, reg = _monitor_env(tmp_path, monkeypatch)
    assert monitor.INTERACTIVE_TIMEOUT_S == 10 and monitor.MONITOR_TIMEOUT_S == 30
    seen = []
    real = SourceCatalog.ingest_once

    def spy(self, sid, **kw):
        seen.append((kw.get("timeout_s"), kw.get("retries")))
        return real(self, sid, **kw)
    monkeypatch.setattr(SourceCatalog, "ingest_once", spy)
    monkeypatch.setattr(monitor, "INTERACTIVE_TIMEOUT_S", 1.0)
    for k, v in (("_MODELS_DIR", models), ("_REGISTRY", reg), ("_INCIDENTS", str(Path(models) / "incidents.json")),
                 ("_DATA_DIR", data)):
        monkeypatch.setattr(ui, k, v)
    monkeypatch.setenv("PIMS_TOKEN", TOKEN)
    with MockSourceApi([_rec(i) for i in range(30)], token=TOKEN, hang_s=4.0) as api:
        p = demo.create_process(reg, display_name="A 線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
        cat = SourceCatalog(data)
        spec = cat.save_spec(_spec(api.url), by="王小明", reason="測試")
        cat.bind_line(reg, p["id"], spec["id"], machine="L1", start_after=START, contract=CONTRACT, by="王小明",
                      reason="測試")
        t0 = time.monotonic()
        msg = str(ui._monitor_check_now(1, {"process_id": p["id"], "dataset": "synthetic", "display_name": "A 線"}))
        elapsed = time.monotonic() - t0
        assert len(api.calls) == 1
    assert elapsed < 1.0 + 2.5, elapsed
    assert "暫時連不上" in msg and ("逾時" in msg or "timed out" in msg), msg
    assert seen == [(1.0, 0)]
    seen.clear()
    monitor.run_once(models, data, now="2026-10-08T02:00:00+08:00", environ={})
    assert seen == [(30, 0)]


# ---------------------------------------------------------------- P1-M7 收尾（驗證者列為 minor、但使用者會碰到的問題）

def test_history_pull_blocks_a_parameter_that_is_text_in_every_row_but_monitoring_keeps_collecting(tmp_path):
    """P1-M7 收尾 (1) WHY：Q-M3 讓 API 抓歷史資料把**部分**沒宣告的文字當無效值、照存並醒目提醒。但某個參數**整欄**都是
    文字、沒有任何數值（例如永遠寫 RUN 的狀態欄）時，幾乎一定是欄位對應錯了——照存會得到一個 100% 無效的參數，用它建模
    或監控只會一直「無法判讀」，而唯一的線索只是一般的「沒宣告的文字」提醒（同樣內容手動匯入會被擋下並給列號）。所以抓
    歷史資料（精靈與資料管理「從 API 取得」都走這裡）要擋下、點名參數與文字範例，並提示「多半是欄位對應錯了，或請把這段
    文字宣告成無效值代碼」；宣告之後照存。自動監控一輪可能只收到幾筆、剛好都是狀態文字，擋下會讓整條線停收（Q-M3 正是
    為了避免這個），所以自動監控不套用這條，照 Q-M3 當無效值。"""
    recs = [_rec(i, PI201="RUN") for i in range(30)]
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, b, reg, p, spec = _setup(tmp_path, api.url)
        with pytest.raises(SourceError) as e:
            cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00", title="A",
                             by="王小明", environ=ENV)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
        assert r.ok and r.new_rows == 30 and r.invalid_counts.get("PI201") == 30  # 自動監控：照 Q-M3 收，不擋
        declared = cat.save_spec({**_spec(api.url), "id": spec["id"],
                                  "mapping": dict(MAPPING, invalid_codes={"PI201": ["RUN"]})},
                                 by="王小明", reason="RUN 是儀表的狀態文字", expected_revision=1)
        snap = cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00", title="A",
                                by="王小明", environ=ENV, revision=declared["revision"])
    msg = str(e.value)
    assert e.value.code == "data_invalid"
    assert "PI201" in msg and "「RUN」" in msg and "TI101" not in msg
    assert "欄位對應" in msg and "無效值代碼" in msg and "沒有任何可用的數值" in msg
    assert "資料管理" in msg and "從 API 取得" in msg  # 說清楚去哪裡改（精靈第①關改不了欄位對應；收尾驗證 minor）
    assert len(DataWorkspace(tmp_path / "ws").snapshots()) == 1  # 擋下的那次沒有存成資料版本；宣告後那次才存
    assert snap["summary"]["invalid_x"]["PI201"] == 30 and "undeclared_text" not in snap["summary"]


def test_status_column_with_only_declared_numeric_codes_besides_text_is_still_blocked(tmp_path):
    """WHY（收尾驗證 minor，主代理修正）：判斷「整欄有沒有數值」時，宣告過的數值型無效值代碼（-9999）不能算數值——狀態欄
    大多是 RUN、只夾幾格 -9999 時，照樣是整欄沒有可用的數值，多半是欄位對應錯了，要擋下而不是存成 100% 無效的參數。"""
    recs = [_rec(i, PI201=(-9999 if i % 10 == 0 else "RUN")) for i in range(30)]
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, _b, _reg, _p, spec = _setup(tmp_path, api.url)
        coded = cat.save_spec({**_spec(api.url), "id": spec["id"],
                               "mapping": dict(MAPPING, invalid_codes={"PI201": [-9999]})},
                              by="王小明", reason="-9999 是斷線代碼", expected_revision=1)
        with pytest.raises(SourceError) as e:
            cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00", title="A",
                             by="王小明", environ=ENV, revision=coded["revision"])
    assert e.value.code == "data_invalid" and "PI201" in str(e.value) and "「RUN」" in str(e.value)
    assert DataWorkspace(tmp_path / "ws").snapshots() == []


def test_web_fetch_failures_say_press_again_not_next_round_but_monitoring_wording_is_unchanged(tmp_path):
    """P1-M7 收尾 (2) WHY：「下一輪會再試；這不是『沒有新資料』」是自動監控的說法——排程下一輪真的會再試。網頁上的「試抓」
    「抓歷史資料」是人按的按鈕，沒有下一輪；照搬這句會讓人以為系統會自己補抓而離開，資料版本其實沒有存。網頁要說「請稍後
    再按一次；若一直失敗，請把下面的網址與回應摘要交給 IT」。自動監控（含網頁「立即檢查」，它跑的是監控本身）原文不變。
    HTTP 錯誤與連不上／逾時兩條路都要。"""
    def hang(*_a):
        raise TimeoutError("timed out")
    draft = {"kind": "api", "title": "草稿", "connection": _conn("https://pims.example/api/history", retries=0)}
    s0, s1 = "2026-10-08T00:00:00+08:00", "2026-10-08T00:29:00+08:00"
    with MockSourceApi([_rec(i) for i in range(30)], token=TOKEN, statuses=[503] * 10) as api:
        cat, b, reg, p, spec = _setup(tmp_path, api.url, retries=0)
        web = [cat.test_spec(dict(draft, connection=_conn(api.url, retries=0)), start=s0, end=s1,
                             environ=ENV)["error"]["message"]]
        with pytest.raises(SourceError) as e:
            cat.pull_history(spec["id"], s0, s1, title="A", by="王小明", environ=ENV)
        web.append(str(e.value))
        mon = [cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV,
                               registry_path=reg).error["message"]]
    web.append(cat.test_spec(draft, start=s0, end=s1, environ=ENV, fetch=hang)["error"]["message"])
    with pytest.raises(SourceError) as e:
        cat.pull_history(spec["id"], s0, s1, title="A", by="王小明", environ=ENV, fetch=hang)
    web.append(str(e.value))
    mon.append(cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg,
                               fetch=hang).error["message"])
    for m in web:
        assert "暫時連不上" in m and "請稍後再按一次" in m and "IT" in m, m
        assert "下一輪" not in m and "沒有新資料" not in m, m
    for m in mon:
        assert "暫時連不上" in m and "下一輪會再試；這不是「沒有新資料」" in m and "請稍後再按一次" not in m, m
    # 限流（HTTP 429）是第三條路（收尾驗證：只測 5xx 與逾時時，429 分支寫死監控說法的變異存活）
    with MockSourceApi([_rec(i) for i in range(30)], token=TOKEN, statuses=[429] * 10) as api:
        m = cat.test_spec(dict(draft, connection=_conn(api.url, retries=0)), start=s0, end=s1, environ=ENV)
    m = m["error"]["message"]
    assert "請稍後再按一次" in m and "下一輪" not in m, m


def test_monitor_api_undeclared_text_position_includes_the_data_time(tmp_path):
    """P1-M7 收尾 (3) WHY：自動監控經 API 收資料遇到沒宣告的文字時，「API@20261007T155900Z 第 9 列」只是那次請求回傳的
    第幾筆——API 沒有原檔，人憑它找不到是哪一筆。位置要和抓歷史資料一致，另外寫出資料時間（依資料來源的時區），首頁、
    產線頁與線狀態才看得出是哪一筆。檔案來源維持原檔列號（另一支測試鎖住）。"""
    recs = [_rec(i) for i in range(30)]
    recs[7]["PI201"] = "Bad Input"
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, b, reg, *_ = _setup(tmp_path, api.url)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
    assert r.ok and r.new_rows == 30
    note = next(n for n in r.notices if "Bad Input" in n)
    assert "PI201" in note and "資料時間 10/08 00:07" in note and "Asia/Taipei" in note, note
    item = r.invalid_text[0]
    assert item["column"] == "PI201" and pd.Timestamp(item["time"]) == pd.Timestamp("2026-10-08T00:07:00+08:00")


def test_error_response_summary_is_readable_chinese_and_secrets_stay_masked(tmp_path):
    """P1-M7 收尾 (4) WHY：錯誤訊息附上回應摘要，是為了讓人（或 IT）看懂對方說了什麼。很多 API（含本機模擬服務）回 JSON
    時把中文寫成反斜線 u 加四碼的跳脫，原樣貼出等於看不懂。摘要要還原成可讀的中文；金鑰遮蔽不變——而且要在還原之後、截斷
    之前就遮（金鑰剛好跨在 300 字截斷點時，不能留下前半段）。"""
    bodies = [json.dumps({"error": "模擬服務暫停維護，請稍候", "echo": f"Bearer {TOKEN}"}).encode()]
    lead = '{"e": "'
    bodies.append(json.dumps({"e": "說" * (300 - len(lead) - 10) + TOKEN}).encode())  # 截斷點落在金鑰第 10 字
    assert rb"\u" in bodies[0]  # 前提：回應真的是跳脫過的中文

    def fetch(_url, _params, _headers, _timeout):
        return 503, "application/json", bodies.pop(0)
    cat = SourceCatalog(tmp_path / "ws")
    draft = {"kind": "api", "title": "草稿", "connection": _conn("https://pims.example/api/history", retries=0)}
    msgs = [cat.test_spec(draft, start="2026-10-08T00:00:00+08:00", end="2026-10-08T00:29:00+08:00", environ=ENV,
                          fetch=fetch)["error"]["message"] for _ in range(2)]
    assert "模擬服務暫停維護，請稍候" in msgs[0] and "Bearer ***" in msgs[0], msgs[0]
    assert "說說說" in msgs[1], msgs[1]
    for m in msgs:
        assert r"\u" not in m and TOKEN not in m and TOKEN[:6] not in m, m


# ---------------------------------------------------------------- T-LS9 標籤空白時的出路（GAP-R1.1.3.1 批 1，A6）

def test_tls9_api_stream_blank_product_gives_data_times_asks_the_api_owner_and_the_last_blank_time(tmp_path):
    """T-LS9 (4) WHY：API 沒有原檔——「第幾列」只是那次請求回傳的第幾筆，位置要另外寫出資料時間（和沒宣告文字的訊息同一種
    寫法），出路是請負責資料來源的工程師向 API 的負責人確認，不能叫人「在原檔補上」。重新開始收的時間給最後一筆空白
    本身：開始收的時間那一筆在分類時就被篩掉，產品檢查只看篩過的列，給它就救得回來、也不少收（補-4）。"""
    from test_ingest_file import LABEL_MAPPING, _restart_time
    recs = [_rec(i, prod="A") for i in range(30)]
    recs[5]["prod"] = None
    recs[6]["prod"] = ""
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, b, reg, *_ = _setup(tmp_path, api.url, mapping=LABEL_MAPPING)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
    assert not r.ok and r.error["code"] == "data_invalid", r.error
    msg = r.error["message"]
    assert "prod（產品欄）有 2 列空白：第 6～7 列（資料時間 10/08 00:05（Asia/Taipei）～10/08 00:06（Asia/Taipei））" in msg, msg
    assert "原檔時間" not in msg and "（時間「" not in msg
    assert "API 的負責人" in msg and "在原檔補上" not in msg and "這條線先停住" in msg
    assert _restart_time(msg) == "2026-10-08T00:06:00+08:00"


def test_tls9_api_history_pull_blank_product_keeps_the_table_row_note_and_says_there_is_no_file_to_fix(tmp_path):
    """T-LS9 (5) WHY：API 抓歷史資料沒有原檔可以補；出路要說縮短時段或問 API 的負責人。原本那句「這裡的第幾列＝抓回後轉成
    的表格第幾列」仍要在（人才知道列號指的是什麼），也不能存成資料版本。"""
    from test_ingest_file import LABEL_MAPPING
    recs = [_rec(i, prod="A") for i in range(20)]
    recs[3]["prod"] = None
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, b, reg, p, spec = _setup(tmp_path, api.url, mapping=LABEL_MAPPING)
        with pytest.raises(SourceError) as info:
            cat.pull_history(spec["id"], "2026-10-08T00:00:00+08:00", "2026-10-08T00:19:00+08:00", title="A",
                             by="王小明", environ=ENV)
    msg = str(info.value)
    assert info.value.code == "data_invalid"
    assert msg.startswith("API 抓回的資料沒有存成資料版本：prod（產品欄）有 1 列空白：第 5 列"), msg
    assert "抓回後轉成的表格第幾列" in msg and "API 沒有原檔可以補" in msg and "縮短抓取時段" in msg
    assert DataWorkspace(tmp_path / "ws").snapshots() == []


def test_tls9_api_stream_blank_machine_restart_time_is_one_second_after_the_last_blank(tmp_path):
    """T-LS9 (6) WHY（補-4 理由第 2 點）：機台欄在「只收開始收的時間之後」那道篩選**之前**就檢查，而 API 的請求含開始時間
    本身——給的時間若等於壞的那一筆，重新開始收之後 API 又回傳它、又擋下，照訊息做也救不回來。所以只有這一種要取最後一筆
    空白之後的下一整秒；兩筆空白時要用最後一筆（用第一筆，第二筆還會擋）。"""
    from test_ingest_file import _rebase_like_the_button, _restart_time
    mapping = {k: v for k, v in MAPPING.items() if k != "machine"}
    mapping["machine_column"] = "machine"
    recs = [_rec(i, machine="L1") for i in range(30)]
    recs[10]["machine"] = None
    recs[12]["machine"] = ""
    with MockSourceApi(recs, token=TOKEN) as api:
        cat, b, reg, p, _ = _setup(tmp_path, api.url, mapping=mapping)
        r = cat.ingest_once(b["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
        assert not r.ok and r.error["code"] == "data_invalid", r.error
        msg = r.error["message"]
        assert "machine（機台欄）有 2 列空白：第 11 列（資料時間 10/08 00:10（Asia/Taipei））、第 13 列" in msg, msg
        assert "API 的負責人" in msg and "救不了" not in msg
        at = _restart_time(msg)
        assert at == "2026-10-08T00:12:01+08:00", msg
        nb = _rebase_like_the_button(tmp_path / "ws", reg, p["id"], at)
        r = cat.ingest_once(nb["stream_id"], now="2026-10-08T02:00:00+08:00", environ=ENV, registry_path=reg)
    assert r.ok and r.new_rows == 17, r.error
    fr = cat.stream(nb["stream_id"], FEATURES).frame()
    assert pd.Timestamp(fr["timestamp"].iloc[0]) == pd.Timestamp("2026-10-08 00:13", tz="Asia/Taipei")
