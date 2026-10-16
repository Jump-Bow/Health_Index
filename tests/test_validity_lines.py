"""A7 a（GAP-R1.1.1.2-a）卡值檢查接到每一條評分路徑：自動監控（資料流、固定資料）、時間線、下鑽、資料管理、驗收
（T-DQ2、T-DQ4、T-DQ5、T-DQ7、T-DQ10、T-DQ11、T-DQ13、T-DQ14、T-DQ16、T-DQ17）——WHY 測試（Rule 9）。
規格：docs/handoff/specs/A7.md §3.12～§3.15、§5.3。

WHY：儀表卡住報成製程異常會叫錯人、污染誤報統計；卡住的值要當成「不能用」（那一段無法判讀、指名儀表、不開製程待辦），
而且三處（首頁、產線頁、資料管理）同一段要判得一樣，起點要講對、每輪不跳；改倍數之後兩種線的說法不同（靜態線真的整份
重評了）；使用者自己選的正常段不能因為門檻只看前半而建不了模型；換成不含這支儀表的版本不是「恢復」。

這些測試在下列任一情況回來時必須失敗：監控／時間線／下鑽／資料管理任一處沒包卡值檢查；資料流不承接起點、或承接存錯
列；起點一律寫成確定；紀錄不沿用上一輪的起點；資料管理範圍開頭把連續筆數從 0 重算；在停機或段界把連續筆數歸零；
驗收在使用者選的段內也查卡值；改倍數沒有換 epoch 或說法錯；首頁靜態線仍拋「monitoring score unavailable」。
"""
import dataclasses
import io
import json
import os
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from health_index.adapters import registry
from health_index.deploy import acceptance as acceptance_mod
from health_index.deploy import bundle as bundle_mod
from health_index.deploy import candidate_workspace as cw_mod
from health_index.deploy import demo, monitor, policy, replay_workspace as rw_mod, validity
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.bundle import build_bundle
from health_index.deploy.data_workspace import normalize_frame, score_snapshot
from health_index.deploy.episodes import timeline_points
from health_index.deploy.ingest import SourceCatalog
from health_index.deploy.runner import run_replay
from health_index.deploy.sources import FrameSource, segment_ids
from health_index.deploy.workspace_datasets import applicable_mask
from health_index.config import DEFAULT
from health_index.deploy.assets import AssetStore
from health_index.health import HealthIndex
from p011_fixtures import FEATURES as FX3, declaration as fx3_declaration, fx3_clean, fx3_frame, spec as fx3_spec
from test_acceptance_outside import COLS, SNAP, _acc, _frame, _use
from test_candidate_workspace import APPROVAL, case  # noqa: F401（pytest 夾具）
from test_incident_episodes import _timeline
from test_monitor_static import _LATER, _setup, _run as _srun, _epochs as _sepochs
from test_monitor_stream import FEATURES, T0, W, _BASE, _env, _epochs, _line, _local, _rows, _run, _scores, _write
from test_replay_workspace import ready  # noqa: F401（pytest 夾具）

UNITS = {"TI101": "degC", "PI201": "bar"}
_REAL_SCORE_TIMELINE = demo.score_timeline  # 夾具 ready 會把它換成假的；T-DQ14b 要用真的時間線


def _csv(minutes, *, stuck=(), cols=("PI201",), value_at=100, bad=None) -> str:
    """test_monitor_stream._csv 的卡值版：``stuck`` 這些分鐘的 ``cols`` 固定在第 ``value_at`` 分鐘的值。"""
    bad, stuck = bad or {}, set(stuck)
    lines = ["time,TI101,PI201"]
    for i in minutes:
        ti, pi = _BASE[i]
        if i in stuck:
            if "TI101" in cols:
                ti = _BASE[value_at][0]
            if "PI201" in cols:
                pi = _BASE[value_at][1]
        t = (T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M")
        lines.append(f"{t},{ti:.6f},{bad.get(i, f'{pi:.6f}')}")
    return "\n".join(lines) + "\n"


def _utc(minute) -> str:
    return pd.Timestamp(_local(minute)).tz_convert("UTC").isoformat()


def _stored(env, line):
    return [s for e in _epochs(env, line.key) for s in _scores(env, e["id"])]


def _line_body(env, line):
    return monitor.status(env.models, env.data)["lines"][line.key]


def _home(env, line):
    return monitor.stream_asset(_line_body(env, line), interval=5)


def _kinds(invalid):
    return {c: (v or {}).get("kind", "invalid") for c, v in (invalid or {}).items()}


def _process_cases(env):
    return [i for i in env.inc.list() if i.get("kind") == "process"]


def _sub_env(tmp_path, name, monkeypatch):
    (tmp_path / name).mkdir()
    return _env(tmp_path / name, monkeypatch)


# ---------------------------------------------------------------- T-DQ2

def test_tdq2_stuck_instrument_is_named_and_not_reported_as_process_drift(tmp_path, monkeypatch):
    """T-DQ2 WHY：儀表卡住報成製程異常會叫錯人、污染誤報統計（探針：HEAD 上合成資料 9／10 個參數卡 60 筆就開持續告警）；
    起點要講對，而且不能每輪跳動（產線頁會每輪重畫、首頁的字不能一輪一個樣）。"""
    # (a) PI201 從第 100 分鐘起固定（第 220 分鐘恢復），分三輪收
    env = _sub_env(tmp_path, "a", monkeypatch)
    line = _line(env, "A 線")
    stuck = range(100, 220)
    _write(line.folder, _csv(range(0, 160), stuck=stuck))
    assert _run(env).exit_code == 0
    a1, b1 = _home(env, line), _line_body(env, line)
    _write(line.folder, _csv(range(0, 200), stuck=stuck))
    assert _run(env).exit_code == 0
    a2, b2 = _home(env, line), _line_body(env, line)
    round2 = {s["start"]: s for s in _stored(env, line)}
    for start, s in round2.items():
        if start < 100:
            assert s["status"] == "healthy", start
        else:  # 含第 104 分鐘（第 5 筆相同）以後的段
            item = s["invalid_inputs"]["PI201"]
            assert s["status"] == "unavailable" and item["kind"] == "stuck", start
            assert item["since_ts"] == _utc(100) and item["since_exact"] is True, start  # 第 2 輪的段來自承接
    assert not _process_cases(env)
    for a in (a1, a2):
        assert a["data_quality"]["kind"] == "stuck" and a["data_quality"]["columns"] == ["PI201"]
        assert "PI201 卡值" in a["unavailable_reason"] and "從" in a["unavailable_reason"]
        assert "至少從" not in a["unavailable_reason"] and "等料" in a["unavailable_reason"]
    assert a1["unavailable_reason"] == a2["unavailable_reason"]
    assert b1["light"]["quality_since"] == b2["light"]["quality_since"]
    # 燈號旁琥珀小字（_finish_stream 寫進線狀態的 notices；驗證者 r1 變異 X1：拿掉依種類改寫的分支，原本沒有測試會紅）：
    # 還卡著時要說「之後的段也會無法判讀」，不能寫 HEAD 純無效值那句「之後的段照常評分」（Rule 12）
    hits = [n for n in b2.get("notices") or [] if "無法判讀" in n]
    assert len(hits) == 1 and "PI201 卡值" in hits[0] and "之後的段也會無法判讀" in hits[0], b2.get("notices")
    assert not [n for n in b2.get("notices") or [] if "照常評分" in n]
    _write(line.folder, _csv(range(0, 260), stuck=stuck))
    assert _run(env).exit_code == 0
    stored = _stored(env, line)
    assert stored[-1]["status"] == "healthy" and _home(env, line)["status"] == "healthy"
    body3 = _line_body(env, line)
    [item] = body3["quality"]["items"]
    assert (item["column"], item["kind"], item["ongoing"], item["since_ts"]) == ("PI201", "stuck", False, _utc(100))
    assert not _process_cases(env)
    # 恢復變動、燈號已評分之後：小字仍可記得之前有幾段無法判讀，但不能再說「恢復變動之前，之後的段也會無法判讀」——
    # 綠燈旁寫這句和燈號打架，值班會以為這條線還在灰（驗證者 r1 行為重現：要等那幾段掉出 30 天回看才消失）
    hits = [n for n in body3.get("notices") or [] if "無法判讀" in n]
    assert len(hits) == 1 and "PI201 卡值" in hits[0] and "恢復評分" in hits[0], body3.get("notices")
    assert "恢復變動之前" not in hits[0] and "照常評分" not in hits[0]

    # (d) 第 1 輪後把承接值清掉（升級後第一輪、承接存壞時）：回看 K−1 列也判得出來，被標格數也相同
    env_d = _sub_env(tmp_path, "d", monkeypatch)
    line_d = _line(env_d, "A 線")
    _write(line_d.folder, _csv(range(0, 160), stuck=stuck))
    assert _run(env_d).exit_code == 0
    [ep] = _epochs(env_d, line_d.key)
    con = sqlite3.connect(Path(env_d.data) / "catalog.sqlite3")
    try:
        (carry,) = con.execute("SELECT carry FROM monitor_state WHERE epoch_id=?", (ep["id"],)).fetchone()
        carry = json.loads(carry)
        assert carry["validity_runs"]["PI201"]["row"] == 159
        carry["validity_runs"] = {}
        with con:
            con.execute("UPDATE monitor_state SET carry=? WHERE epoch_id=?", (json.dumps(carry), ep["id"]))
    finally:
        con.close()
    _write(line_d.folder, _csv(range(0, 200), stuck=stuck))
    assert _run(env_d).exit_code == 0
    got = {s["start"]: s for s in _stored(env_d, line_d)}
    assert sorted(got) == sorted(round2)
    for start, s in got.items():
        want = round2[start]
        assert s["status"] == want["status"], start
        if want["status"] == "unavailable":
            assert s["invalid_inputs"]["PI201"]["kind"] == want["invalid_inputs"]["PI201"]["kind"], start
            assert s["invalid_inputs"]["PI201"]["rows"] == want["invalid_inputs"]["PI201"]["rows"], start
    assert got[160]["invalid_inputs"]["PI201"]["rows"] == 10  # 回看少一列會變 9 格
    assert _home(env_d, line_d)["unavailable_reason"] == a1["unavailable_reason"]  # 起點沿用上一輪，字不變

    # (b) 一格宣告過的無效文字：明細與 HEAD 同形（沒有 kind），紀錄有一筆無效值
    env_b = _sub_env(tmp_path, "b", monkeypatch)
    line_b = _line(env_b, "B 線")
    _write(line_b.folder, _csv(range(0, 100), bad={50: "Bad Input"}))
    assert _run(env_b).exit_code == 0
    s50 = next(s for s in _stored(env_b, line_b) if s["start"] == 50)
    assert s50["status"] == "unavailable" and s50["invalid_inputs"] == {"PI201": {"rows": 1, "source_refs": ["L1.csv:52"]}}
    [inv] = _line_body(env_b, line_b)["quality"]["items"]
    assert (inv["column"], inv["kind"], inv["ongoing"]) == ("PI201", "invalid", False)
    assert "data_quality" not in _home(env_b, line_b)

    # (c) 從第 0 分鐘就固定：看不到之前，起點是「至少從」，下一輪不變
    env_c = _sub_env(tmp_path, "c", monkeypatch)
    line_c = _line(env_c, "C 線")
    _write(line_c.folder, _csv(range(0, 60), stuck=range(0, 2000), value_at=0))
    assert _run(env_c).exit_code == 0
    c1 = _home(env_c, line_c)
    assert all(s["invalid_inputs"]["PI201"]["since_exact"] is False for s in _stored(env_c, line_c))
    assert "至少從" in c1["unavailable_reason"] and c1["data_quality"]["since_exact"] is False
    _write(line_c.folder, _csv(range(0, 90), stuck=range(0, 2000), value_at=0))
    assert _run(env_c).exit_code == 0
    assert _home(env_c, line_c)["unavailable_reason"] == c1["unavailable_reason"]

    # (e) 純函式：最早那幾段超出 30 天回看、只讀得到後半時，進行中那筆沿用上一輪較早的起點
    def pt(i, since, exact):
        return {"status": "unavailable", "start": i * 10, "end": i * 10 + 10, "start_ts": _utc(i * 10),
                "end_ts": _utc(i * 10 + 9), "model_label": "v1",
                "invalid_inputs": {"PI201": {"rows": 10, "kind": "stuck", "kinds": {"stuck": 10}, "since_ts": since,
                                             "since_exact": exact, "since_row": 0, "value": 2.0}}}
    pts = [pt(i, _utc(100), True) for i in range(10, 13)] + [pt(i, _utc(156), False) for i in range(13, 16)]
    full = validity.episodes(pts)
    [half] = validity.episodes(pts[3:], previous=full["items"])["items"]
    assert (half["since_ts"], half["since_exact"], half["ongoing"]) == (_utc(100), True, True)
    [alone] = validity.episodes(pts[3:])["items"]
    assert (alone["since_ts"], alone["since_exact"]) == (_utc(156), False)


def test_tdq2f_a_new_epoch_that_starts_at_the_cursor_carries_the_stuck_run(tmp_path, monkeypatch):
    """T-DQ2 補（規格 §3.13(4)：新 epoch 的承接位置在 ``_stream_plan`` 的 keep；變異 M-DQ11 只由這一條守）：持續 k＝1 的
    模型換 epoch 時游標不往前移（不必重算 k−1 段），卡值的連續筆數要接上上一個 epoch——起點照樣是「從第 100 分鐘起」、
    確定的；不承接就只能往前回看幾列，起點變成較晚的「至少從」。（規格寫 T-DQ2 (a) 抓得到 M-DQ11；實作時查證：k＝2 時
    新 epoch 一律往前重算 1 段、承接值對不上就走回看，(a) 抓不到，所以補這一條。）"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線", model=None)
    X = _BASE[3000:3300]
    b = build_bundle("A", HealthIndex(dataclasses.replace(DEFAULT, drift_persistence_k=1)).fit(X), FEATURES, golden=X,
                     created_at="k1", window=W, compute_fwer=False)
    assert b.config.drift_persistence_k == 1
    bundle_mod.save(b, str(Path(env.models) / "k1.joblib"))
    AssetStore(env.reg).record_build(line.p["id"], path="k1.joblib", dataset="synthetic", golden_range=(3000, 3300),
                                     fingerprint_hi=b.fingerprint_hi, at="2026-01-01T00:00:00+08:00")
    stuck = range(100, 300)
    _write(line.folder, _csv(range(0, 160), stuck=stuck))
    assert _run(env).exit_code == 0
    policy.update(env.data, "stuck_multiplier", 3, by="王小明", reason="測試")  # 門檻不變（訓練列最長 1 → 仍是 5 筆）
    _write(line.folder, _csv(range(0, 200), stuck=stuck))
    assert _run(env).exit_code == 0
    eps = _epochs(env, line.key)
    assert len(eps) == 2 and eps[1]["start_row"] == 160
    new = _scores(env, eps[1]["id"])
    assert [s["start"] for s in new] == [160, 170, 180, 190]
    for s in new:
        item = s["invalid_inputs"]["PI201"]
        assert (item["kind"], item["since_ts"], item["since_exact"]) == ("stuck", _utc(100), True), s["start"]


# ---------------------------------------------------------------- T-DQ4

def test_tdq4_everything_frozen_is_the_data_source_not_the_instruments(tmp_path, monkeypatch):
    """T-DQ4 WHY：整列凍結多半是資料來源（含上游「保持前值」），叫儀電逐支去查是叫錯人。
    （(b)「門檻不同的參數不能讓首頁先叫儀電好幾十小時」與 T-DQ1 (vii-a) 是同一段程式的同一個行為，不另寫。）"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 120), stuck=range(100, 120), cols=("TI101", "PI201")))
    assert _run(env).exit_code == 0
    a = _home(env, line)
    dq = a["data_quality"]
    assert dq["kind"] == "frozen_row" and dq["n_columns"] == 2
    assert "2 個參數同時停在同一個值" in a["unavailable_reason"] and "資料來源" in a["unavailable_reason"]
    assert "請儀電" not in a["unavailable_reason"]
    assert validity.quality_text(dq, kind="next_step") == "請先確認資料來源有沒有在更新"
    body = _line_body(env, line)
    [item] = body["quality"]["items"]
    assert (item["column"], item["kind"], item["ongoing"]) == (None, "frozen_row", True)
    # 琥珀小字（_finish_stream 的接線；驗證者 r1 變異 X1）：講資料來源凍結、還凍著所以之後也無法判讀，不寫「照常評分」
    hits = [n for n in body.get("notices") or [] if "無法判讀" in n]
    assert len(hits) == 1 and "資料來源凍結" in hits[0] and "之後的段也會無法判讀" in hits[0], body.get("notices")
    assert not [n for n in body.get("notices") or [] if "照常評分" in n]


# ---------------------------------------------------------------- T-DQ5（三處一致）

_WS_MAPPING = dict(timestamp="time", features=FEATURES, timezone="Asia/Taipei", machine_column=None,
                   product_column=None, machine="L1", product="A", mode_column=None, campaign_column=None,
                   mode="steady", y_column=None, units=UNITS, sample_seconds=60)


def _ws_data(text):
    raw = pd.read_csv(io.StringIO(text))
    data, _ = normalize_frame(raw, _WS_MAPPING)
    return data


def _decl(anchor_minute=0):
    return dict(machine="L1", product="A", feature_map={c: c for c in FEATURES}, model_units=UNITS, sample_seconds=60,
                anchor=_local(anchor_minute), confirmed=True, actor="qa", note="依儀表位號核對")


def test_tdq5_monitor_timeline_and_data_workspace_flag_the_same_windows(tmp_path, monkeypatch):
    """T-DQ5 WHY（P1-M6 一致原則）：同一段資料，自動監控（分輪收）、一次回播、資料管理三處要判得一樣；資料管理的範圍
    開頭若把連續筆數從 0 重算，同一列在兩邊判得不一樣。（不宣稱抓得到「承接少算一列」與「段界歸零」：交 T-DQ2、T-DQ13。）"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    minutes = list(range(0, 141)) + list(range(201, 301))  # 第 141～200 分鐘沒有列（超過停機門檻 30 分鐘）
    stuck = range(100, 231)
    for upto in (120, 215, 300):
        _write(line.folder, _csv([m for m in minutes if m <= upto], stuck=stuck))
        assert _run(env).exit_code == 0
    stored = _stored(env, line)
    # (i) 監控：停機之後回來仍卡著（跨段累計）的段照樣是卡值
    by_ts = {s["start_ts"]: s for s in stored}
    assert by_ts[_utc(210)]["status"] == "unavailable" and _kinds(by_ts[_utc(210)]["invalid_inputs"]) == {"PI201": "stuck"}
    # (ii) 一次回播（同一個 flags 整份算）逐段相同
    frame = SourceCatalog(env.data).stream(line.binding["stream_id"], FEATURES).frame()
    segs = segment_ids(frame, stop_gap_minutes=30, sample_seconds=60, applicable=applicable_mask(frame, None))
    b = bundle_mod.load(str(Path(env.models) / "a_v1.joblib"))
    th = validity.thresholds(b, 2)
    vf = validity.flags(frame[FEATURES].to_numpy(dtype=float), columns=FEATURES, thresholds=th,
                        ctx=validity.default_context(),
                        timestamps=[pd.Timestamp(t).isoformat() for t in frame["timestamp"]])
    vsrc = validity.ValiditySource(FrameSource(frame, FEATURES), vf)
    once = run_replay(b, vsrc, window=W, segments=segs)
    assert [(s["start"], s["status"], _kinds(s.get("invalid_inputs"))) for s in stored] == \
           [(s.start, s.status, _kinds(vsrc.detail(s.start, s.end)) if s.status == "unavailable" else {}) for s in once]
    # (iii) 資料管理整份評：與 (ii) 時段對得上的段相同
    data = _ws_data(_csv(minutes, stuck=stuck))
    res = score_snapshot(b, data, _WS_MAPPING, _decl(), stop_gap_minutes=30)
    matched = 0
    for p in res["points"]:
        s = by_ts.get(pd.Timestamp(p["timestamp"]).tz_convert("UTC").isoformat())
        assert s is not None, p["timestamp"]
        assert (p["status"], _kinds(p.get("invalid_inputs"))) == (s["status"], _kinds(s.get("invalid_inputs")))
        matched += 1
    assert matched >= 20 and any(p["status"] == "unavailable" for p in res["points"])
    # 改倍數之後：資料流已評的段維持原判（不重評）；新評的段與一次回播（新倍數）相同
    before = [s for s in stored]
    policy.update(env.data, "stuck_multiplier", 3, by="王小明", reason="測試")
    minutes2 = minutes + list(range(301, 361))
    _write(line.folder, _csv(minutes2, stuck=stuck))
    assert _run(env).exit_code == 0
    eps = _epochs(env, line.key)
    assert len(eps) == 2 and _scores(env, eps[0]["id"]) == before
    th3 = validity.thresholds(b, 3)
    frame = SourceCatalog(env.data).stream(line.binding["stream_id"], FEATURES).frame()
    vf3 = validity.flags(frame[FEATURES].to_numpy(dtype=float), columns=FEATURES, thresholds=th3,
                         ctx={**validity.default_context(), "multiplier": 3.0})
    segs = segment_ids(frame, stop_gap_minutes=30, sample_seconds=60, applicable=applicable_mask(frame, None))
    once3 = {s.start: s for s in run_replay(b, validity.ValiditySource(FrameSource(frame, FEATURES), vf3), window=W,
                                            segments=segs)}
    new = _scores(env, eps[1]["id"])
    assert new and all(s["status"] == once3[s["start"]].status for s in new)

    # (iv) 資料管理只評中間一段：連續筆數要從同一機台的整份資料算（history），不從範圍開頭重算
    vals = list(range(0, 200))
    data2 = _ws_data(_csv(vals, stuck=range(100, 108), value_at=100))
    whole = score_snapshot(b, data2, _WS_MAPPING, _decl(5), stop_gap_minutes=30)
    part = score_snapshot(b, data2.iloc[105:], _WS_MAPPING, _decl(5), stop_gap_minutes=30, history=data2)
    alone = score_snapshot(b, data2.iloc[105:], _WS_MAPPING, _decl(5), stop_gap_minutes=30)
    first = part["points"][0]
    same = next(p for p in whole["points"] if p["timestamp"] == first["timestamp"])
    assert first["status"] == "unavailable" and _kinds(first["invalid_inputs"]) == {"PI201": "stuck"}
    assert (same["status"], _kinds(same.get("invalid_inputs"))) == (first["status"], _kinds(first["invalid_inputs"]))
    assert alone["points"][0]["timestamp"] == first["timestamp"] and alone["points"][0]["status"] != "unavailable"


def _csv2(minutes, pi=None) -> str:
    """兩位小數的資料流（S1）：``pi``＝{分鐘: PI201 的值}（直線補值的列）。"""
    pi = pi or {}
    lines = ["time,TI101,PI201"]
    for i in minutes:
        ti, p = _BASE[i]
        t = (T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M")
        lines.append(f"{t},{ti:.2f},{pi.get(i, p):.2f}")
    return "\n".join(lines) + "\n"


def test_tdq5_s1_staircase_is_scored_alike_everywhere(tmp_path, monkeypatch):
    """T-DQ5 補（S1 D6）WHY：同一段資料各處要判得一樣——直線補值的樓梯在自動監控、一次回播、資料管理三處都照常評分、
    指名同一支；下鑽不能和時間線矛盾（下鑽截在窗尾就看不到「出去那一步」，時間線有分數、下鑽卻說卡值）；首頁目前段也
    一樣；儀表問題紀錄要真的出現。建模資料與評分資料都只留兩位小數（最小單位才會是 0.01）。"""
    from types import SimpleNamespace

    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線", model=None)
    G = np.round(_BASE[3000:3300], 2)
    b = build_bundle("A", HealthIndex().fit(G), FEATURES, golden=G, created_at="s1", window=W, compute_fwer=False)
    path = str(Path(env.models) / "s1.joblib")
    bundle_mod.save(b, path)
    AssetStore(env.reg).record_build(line.p["id"], path="s1.joblib", dataset="synthetic", golden_range=(3000, 3300),
                                     fingerprint_hi=b.fingerprint_hi, at="2026-01-01T00:00:00+08:00")
    assert validity.thresholds(b, 2)["columns"]["PI201"]["quantum"] is not None
    a = round(float(_BASE[99, 1]), 2)
    stair = {i: v for i, v in zip(range(100, 220), np.round(np.interp(np.arange(100, 220), [99, 220], [a, a + 0.03]), 2))}
    stair[99], stair[220] = a, a + 0.03
    minutes = list(range(0, 300))
    text = _csv2(minutes, stair)
    _write(line.folder, text)  # 一輪收齊（含樓梯之後的列）
    assert _run(env).exit_code == 0
    stored = _stored(env, line)
    in_stair = [s for s in stored if s["start"] < 220 and s["end"] > 100]
    assert in_stair and all(s["status"] != "unavailable" for s in in_stair)
    assert any(set(s.get("stair_inputs") or {}) == {"PI201"} for s in in_stair)
    # 一次回播（同一個 flags 整份算）：每段的狀態與 stair_inputs 的欄相同
    frame = SourceCatalog(env.data).stream(line.binding["stream_id"], FEATURES).frame()
    segs = segment_ids(frame, stop_gap_minutes=30, sample_seconds=60, applicable=applicable_mask(frame, None))
    vf = validity.flags(frame[FEATURES].to_numpy(dtype=float), columns=FEATURES, thresholds=validity.thresholds(b, 2),
                        ctx=validity.default_context())
    vsrc = validity.ValiditySource(FrameSource(frame, FEATURES), vf)
    once = run_replay(b, vsrc, window=W, segments=segs)
    assert [(s["start"], s["status"], sorted(s.get("stair_inputs") or {})) for s in stored] == \
           [(s.start, s.status, sorted(vsrc.stair_detail(s.start, s.end))) for s in once]
    # 線狀態的儀表問題紀錄有一筆階梯
    items = _line_body(env, line)["quality"]["items"]
    assert [(i["column"], i["kind"]) for i in items] == [("PI201", "stair")]
    # 資料管理整份評：同一段同狀態、同一支
    res = score_snapshot(b, _ws_data(text), _WS_MAPPING, _decl(), stop_gap_minutes=30)
    by_ts = {s["start_ts"]: s for s in stored}
    for p in res["points"]:
        s = by_ts[pd.Timestamp(p["timestamp"]).tz_convert("UTC").isoformat()]
        assert (p["status"], sorted(p.get("stair_inputs") or {})) == (s["status"], sorted(s.get("stair_inputs") or {}))
    assert set(res["stair_inputs"]) == {"PI201"}
    # 靜態下鑽：樓梯所在的每一段都評得到分、狀態與時間線那段相同、有 stair_inputs
    monkeypatch.setattr(demo.registry, "build", lambda name, **kw: (SimpleNamespace(frame=frame), None))
    # 時間線（demo.score_timeline：靜態線自動監控與產線頁用的那一支）——驗證者 V1 變異：拿掉 score_timeline 寫
    # stair_inputs 的那一段，原本所有測試仍綠（上面的「一次回播」是測試自己組的 run_replay，沒經過 score_timeline）。
    # 沒接的話靜態線的產線頁就不會出現「一格一格的慢慢變化」那一列（使用者 2026-10-16：判斷到就要在頁面說明）。
    tl = demo.score_timeline(path, "fixture", stop_gap_minutes=30, validity=validity.default_context())
    tl_pts = {p["start"]: p for p in tl["points"]}
    assert set(tl_pts) == {s["start"] for s in stored if s["status"] != "not_applicable"}
    for s in stored:
        if s["status"] == "not_applicable":
            continue
        p = tl_pts[s["start"]]
        assert (p["status"], sorted(p.get("stair_inputs") or {})) == (s["status"], sorted(s.get("stair_inputs") or {}))
    assert any(set(p.get("stair_inputs") or {}) == {"PI201"} for p in tl["points"])
    assert [(i["column"], i["kind"]) for i in validity.episodes(timeline_points(tl))["items"]] == [("PI201", "stair")]
    # 靜態線（沒綁資料來源、有現役模型）走自動監控：產線頁的儀表問題紀錄也有這一筆階梯
    ps = demo.create_process(env.reg, display_name="B 線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    AssetStore(env.reg).record_build(ps["id"], path="s1.joblib", dataset="synthetic", golden_range=(3000, 3300),
                                     fingerprint_hi=b.fingerprint_hi, at="2026-01-01T00:00:00+08:00")
    assert _run(env).exit_code == 0
    static = _line_body(env, SimpleNamespace(key=monitor.line_key(policy.line_ref(ps))))
    assert static["mode"] == "static"
    assert [(i["column"], i["kind"]) for i in static["quality"]["items"]] == [("PI201", "stair")]
    for s in in_stair:
        d = demo.window_detail(path, "fixture", s["start"], s["end"], validity=validity.default_context())
        # 下鑽只評這一段（沒有前段的連續計數）：比單段是否超標，不比含持續計數的狀態字
        assert d["status"] != "unavailable" and d["alarm"] == s["raw_alarm"], s["start"]
        assert sorted(d.get("stair_inputs") or {}) == sorted(s.get("stair_inputs") or {}), s["start"]
    # 首頁目前段：最後一個完整窗停在樓梯中間（下一階的第一列只在湊不滿一窗的尾端）——與同一份資料的時間線判得一樣
    pi = frame["PI201"].to_numpy()
    # 第二階的出去那一步（第二階前面那階是從真實資料進來的，不是夾在中間：只看得到窗尾時第二階會被判卡值）
    nxt = next(i for i in range(130, 220) if pi[i] != pi[i - 1])
    part = frame.iloc[:nxt + 1].reset_index(drop=True)
    end = (len(part) // W) * W
    vf_p = validity.flags(part[FEATURES].to_numpy(dtype=float), columns=FEATURES, thresholds=validity.thresholds(b, 2),
                          ctx=validity.default_context())
    assert vf_p.stair_detail(end - W, end)  # 這一窗真的有階梯格子（截在窗尾算時就會是卡值）
    head = validity.flags(part[FEATURES].to_numpy(dtype=float)[:end], columns=FEATURES,
                          thresholds=validity.thresholds(b, 2), ctx=validity.default_context())
    assert head.detail(end - W, end).get("PI201", {}).get("kind") == "stuck"
    cur, det = demo._current_window_detail(b, part, W, 30.0)
    segs_p = segment_ids(part, stop_gap_minutes=30, sample_seconds=60, applicable=applicable_mask(part, None))
    tl = {s.start: s for s in run_replay(b, validity.ValiditySource(FrameSource(part, FEATURES), vf_p), window=W,
                                         segments=segs_p)}
    assert cur.start == end - W and cur.status == tl[end - W].status != "unavailable" and det == {}



def test_tdq5_v_validation_and_comparison_hand_over_the_data_before_the_range(ready, case, monkeypatch):
    """T-DQ5 (v) WHY：工程驗證、兩段比較只評一段範圍；範圍開頭若把連續筆數從 0 重算，與自動監控、時間線判得不一樣。
    兩處都要把同一機台範圍開始以前的資料（history）一起交給 score_snapshot，並帶卡值設定（validity）。"""
    seen = []

    def spy(real):
        def wrapped(bundle, frame, *a, **kw):
            seen.append((frame, kw.get("history"), kw.get("validity")))
            return real(bundle, frame, *a, **kw)
        return wrapped
    monkeypatch.setattr(rw_mod, "score_snapshot", spy(rw_mod.score_snapshot))
    monkeypatch.setattr(cw_mod, "score_snapshot", spy(cw_mod.score_snapshot))
    w, v, root, _inputs, _c = ready
    w.validate(v, registry_path=root / "registry.json", models_dir=root)
    cw, _frame_c, imported, _root_c = case
    inputs = imported()
    cand = cw.build_candidate(cw.prepare(inputs)["id"], inputs, APPROVAL)
    cw.compare(cand["id"])
    assert len(seen) >= 3
    for block, history, vctx in seen:
        assert history is not None and vctx is not None and len(history) > len(block)
        assert history.timestamp.min() < block.timestamp.min()


# ---------------------------------------------------------------- T-DQ7（下鑽）

def _synthetic_model(tmp_path, W=30):
    ds, gt = registry.build("synthetic")
    cols = list(gt.x_columns)
    G = ds.frame[cols].to_numpy(dtype=float)[np.asarray(gt.golden_mask, bool)]
    b = build_bundle("A", HealthIndex().fit(G), cols, golden=G, created_at="tdq", window=W, compute_fwer=False)
    path = str(tmp_path / "syn.joblib")
    bundle_mod.save(b, path)
    return path, b, ds, gt


def _patched(monkeypatch, ds, gt, edit):
    frame = ds.frame.copy()
    edit(frame)
    fake = dataclasses.replace(ds, frame=frame)
    monkeypatch.setattr(demo.registry, "build", lambda name, **kw: (fake, gt))
    return frame


def test_tdq7_drilldown_never_ranks_a_stuck_window(tmp_path, monkeypatch):
    """T-DQ7 WHY：下鑽若對卡值段算貢獻排行，等於拿被標的值做多變量計算，還會指錯主因；資料流的證據要和已存分數一致（F0），
    之後改了倍數也不改寫已評的段。"""
    path, b, ds, gt = _synthetic_model(tmp_path)
    _patched(monkeypatch, ds, gt, lambda f: f.__setitem__("x03", np.r_[f["x03"].to_numpy()[:100],
                                                                        np.full(len(f) - 100, f["x03"].iloc[100])]))
    d = demo.window_detail(path, "synthetic", 120, 150)
    assert d["status"] == "unavailable" and d["rbc_ranking"] == []
    assert "卡值" in d["verdict"]["reason"] and "從" in d["verdict"]["reason"]
    assert d["invalid_inputs"]["x03"]["kind"] == "stuck"
    tl = demo.score_timeline(path, "synthetic", stop_gap_minutes=30)
    assert next(p for p in tl["all_points"] if p["start"] == 120)["status"] == "unavailable"
    monkeypatch.undo()

    # (b) 資料流：已存的卡值段不讀資料（照已存分數）；已存評過分的段照 HEAD 重算排行（不套卡值檢查、不改寫已評的段）
    env = _sub_env(tmp_path, "s", monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60), stuck=range(20, 40), value_at=20))
    assert _run(env).exit_code == 0
    stored = {s["start"]: s for s in _stored(env, line)}
    name = wsd.stream_dataset_name(line.binding["stream_id"])
    model = str(Path(env.models) / "a_v1.joblib")
    assert stored[30]["status"] == "unavailable"

    def boom(*a, **k):
        raise AssertionError("已存的卡值段不得重讀資料流")
    real_rows = wsd.stream_rows
    monkeypatch.setattr(wsd, "stream_rows", boom)
    d = demo.window_detail(model, name, 30, 40, validity=validity.default_context(), stored=stored[30])
    assert d["status"] == "unavailable" and "PI201 卡值" in d["verdict"]["reason"]
    assert d["invalid_inputs"] == stored[30]["invalid_inputs"]
    monkeypatch.setattr(wsd, "stream_rows", real_rows)
    d = demo.window_detail(model, name, 30, 40, validity=validity.default_context(), stored={"status": "healthy"})
    assert d["status"] != "unavailable" and d["rbc_ranking"]


# ---------------------------------------------------------------- T-DQ10（改倍數）

def test_tdq10_changing_the_multiplier_is_a_new_epoch_and_says_what_it_means(tmp_path, monkeypatch):
    """T-DQ10 WHY：改規則之後的段不能和舊規則的段混在一起而不說明；兩種線的說法不同（靜態線真的重算了）；調大倍數正是
    誤判的出路，原本灰的時段重新評分後會補開待辦，說「不回溯開新案」是錯話；HEAD 的 _changes 不認得新鍵 → 說明句是
    None。（T26 守停機門檻的 epoch，這裡另寫卡值倍數，規格 §11 D16。）"""
    # (a) 資料流
    env = _sub_env(tmp_path, "a", monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))
    assert _run(env).exit_code == 0
    policy.update(env.data, "stuck_multiplier", 3, by="王小明", reason="測試")
    _write(line.folder, _csv(range(0, 100)))
    assert _run(env).exit_code == 0
    eps = _epochs(env, line.key)
    assert len(eps) == 2
    ch = next(c for c in eps[-1]["changes"] if c["item"] == "validity")
    assert (ch["from"], ch["to"]) == (2.0, 3.0)
    note = eps[-1]["note"]
    assert "卡值倍數於" in note and "由 2 改為 3 倍" in note and "之前已評過的段不重算" in note
    # (b) 固定資料：已整份重評、會補開待辦（不寫「不重算」「不回溯開新案」）
    (tmp_path / "b").mkdir()
    s = _setup(tmp_path / "b", monkeypatch, _timeline("NNNN NNNN NNNN"))
    _srun(s)
    policy.update(s.data, "stuck_multiplier", 3, by="王小明", reason="測試")
    _srun(s, now=_LATER)
    note = _sepochs(s.data, s.key)[-1]["note"]
    assert "已用新倍數重新評分" in note and "會補開待辦" in note
    assert "不重算" not in note and "不回溯開新案" not in note
    # 說明句與 _create_rule 的行為一致：原本無法判讀、新倍數評得到的持續異常照開、標補評
    (tmp_path / "t").mkdir()
    t = _setup(tmp_path / "t", monkeypatch, _timeline("NNNN UUUU NNNN"))
    _srun(t)
    assert not t.inc.list()
    t.h["tl"] = _timeline("NNNN AAAA NNNN")
    policy.update(t.data, "stuck_multiplier", 3, by="王小明", reason="測試")
    rep = _srun(t, now=_LATER)
    assert rep.lines[t.key]["created"] == 1
    [it] = t.inc.list()
    assert it["backfill"] is True and "不回溯開新案" not in (it["history"][0]["note"] or "")
    # (c) 升級後第一次（舊 epoch 沒有卡值設定）
    old = {"mode": "stream", "settings": {"stop_gap_minutes": 30}}
    new = {"mode": "stream", "settings": {"stop_gap_minutes": 30, "validity_rule": validity.RULE, "stuck_multiplier": 2.0}}
    text = monitor._epoch_note("settings_changed", monitor._changes(old, new), "2026-10-15T10:00:00+08:00", mode="stream")
    assert "系統更新：開始檢查儀表卡值（卡值倍數 2）" in text


# ---------------------------------------------------------------- T-DQ11（驗收）

def test_tdq11_acceptance_checks_stuck_only_outside_the_users_chosen_segment(monkeypatch):
    """T-DQ11 WHY：使用者選的正常段不能因為門檻只看前半而建不了模型；段外排除要講對原因，品質側不能偷用被標的值。"""
    # (a) 前後各半：段內（後半）有 8 筆相同不檢查
    f = _frame([("A", 1200, 0.0)], seed=3)
    f.loc[200:207, COLS[0]] = f.loc[200, COLS[0]]
    _use(monkeypatch, f, (0, 300), drift=np.zeros(1200, bool))
    acc, _ = _acc("custom", golden=(0, 300), _fit_mode="half")
    assert acc["groups"]["inside"]["unavailable"] == 0
    # (b) 段外 10 筆相同 → 排除並寫「儀表卡值」；整段建模時品質側跳過那幾列
    f = _frame([("A", 1200, 0.0)], seed=4)
    f.loc[700:709, COLS[1]] = f.loc[700, COLS[1]]
    _use(monkeypatch, f, (0, 300), drift=np.zeros(1200, bool))
    seen = {}
    real = acceptance_mod._y_holdout_fpr

    def spy(bundle, G, *a, skip=None, **kw):
        seen["skip"], seen["n"] = skip, len(G)
        return real(bundle, G, *a, skip=skip, **kw)
    monkeypatch.setattr(acceptance_mod, "_y_holdout_fpr", spy)
    acc, _ = _acc("custom", golden=(0, 300))
    assert acc["fit_plan"]["mode"] == "full"
    out = acc["groups"]["outside"]
    assert out["unavailable"] >= 1 and any("儀表卡值" in w for w in acc["warnings"])
    rows = np.array([r for a, b in out["evaluated_runs"] for r in range(a, b)])
    skip = np.asarray(seen["skip"])
    assert len(skip) == seen["n"] == len(rows)
    assert skip[rows == 704].all() and not skip[rows == 703].any() and not skip[rows == 720].any()


# ---------------------------------------------------------------- T-DQ13（跨停機累計）

def test_tdq13_stuck_counts_across_a_stop_and_names_where_it_began(tmp_path, monkeypatch):
    """T-DQ13 WHY：停機後沒回來的傳送器很常見；段界歸零會讓回來的第一段把卡住的值算進去、可能開製程待辦（設計 R-1a 擇定；
    代價見規格 §9 第 6 點）。資料流窗格固定、不在段首重新對齊，所以停機前的列數是 W 的倍數。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    minutes = list(range(0, 140)) + list(range(200, 260))
    _write(line.folder, _csv(minutes, stuck=list(range(100, 140)) + [200, 201, 202]))
    assert _run(env).exit_code == 0
    s = next(x for x in _stored(env, line) if x["start"] == 140)
    assert s["start_ts"] == _utc(200) and s["new_segment"] is True
    item = s["invalid_inputs"]["PI201"]
    assert s["status"] == "unavailable" and item["kind"] == "stuck"
    assert item["since_ts"] == _utc(100) and item["since_exact"] is True
    assert not _process_cases(env)


# ---------------------------------------------------------------- T-DQ14（兩個模型各自的排除段）

def _fx3_bundle(x):
    return build_bundle("A", HealthIndex().fit(x), FX3, golden=x, created_at="t", window=20, compute_fwer=False)


def test_tdq14_validation_names_each_models_excluded_windows():
    """T-DQ14 WHY：卡值門檻每個模型不同，只看原模型會漏指名候選模型的排除段，共同時段變少卻說不出原因；只有無效值時，
    文字與改動前逐字相同（舊報告、舊說法不變）。"""
    x = fx3_clean()
    ref = _fx3_bundle(x[:200])
    x2 = x[:200].copy()
    x2[50:100, 2] = x2[50, 2]
    cand = _fx3_bundle(x2)
    assert validity.thresholds(cand, 2)["columns"]["PRES"]["k"] == 100
    v = x.copy()
    v[100:120, 2] = v[100, 2]
    data, _ = normalize_frame(fx3_frame(v), fx3_spec())
    r1 = score_snapshot(ref, data, fx3_spec(), fx3_declaration(), stop_gap_minutes=30)
    r2 = score_snapshot(cand, data, fx3_spec(), fx3_declaration(), stop_gap_minutes=30)
    p1 = next(p for p in r1["points"] if 100 in [r - 2 for r in p["source_rows"]])
    p2 = next(p for p in r2["points"] if p["timestamp"] == p1["timestamp"])
    assert p1["status"] == "unavailable" and p1["invalid_inputs"]["PRES"]["kind"] == "stuck"
    assert p2["status"] != "unavailable"
    text = rw_mod.invalid_inputs_check({"reference": r1, "candidate": r2})["text"]
    assert "原模型：" in text and "候選模型：" in text and "（卡值）" in text
    assert "儀表問題造成（無效值、卡值或資料來源凍結）" in text
    same = rw_mod.invalid_inputs_check({"reference": r1, "candidate": r1})["text"]
    assert "候選模型：" not in same and "（卡值）" in same
    # 只有無效值：與改動前的寫法逐字相同
    pt = {"timestamp": "2026-09-01T03:40:00+00:00", "end_timestamp": "2026-09-01T03:59:00+00:00",
          "invalid_inputs": {"PRES": {"source": "PRES", "rows": 5, "source_rows": [232, 233, 234, 235, 236],
                                      "last_row": 236}}}
    got = rw_mod.invalid_inputs_check({"reference": {"points": [pt]}, "candidate": {"points": [pt]}})
    assert got["text"] == ("其中 1 段是儀表無效值造成，不算進比較，也不算健康或告警：PRES 1 段、共 5 筆（2026-09-01 11:40～11:59"
                           "（台灣時間），原檔列 232–236）。如果排除的時段太多，請確認儀表或改選驗證範圍。")
    assert got["instruments"] == {"PRES": 1}


def test_tdq14b_first_switch_snapshot_seals_unreadable_windows_in_the_report_shape(ready, tmp_path, monkeypatch):
    """T-DQ14 補（驗證者 r1 變異 X3：拿掉 _capture_legacy 的明細轉換，原本沒有測試會紅）WHY：首次切換前快照（r0）封存的
    是時間線的點；A7 起時間線上每個無法判讀的段（卡值、純無效值）都帶 ``invalid_inputs``，形狀是時間線的
    （first_row／last_row，沒有 source／source_rows）。不轉成報告的形狀就封存，r0 報告一遇到無法判讀的段，報告文字
    （reason_text）與驗證的排除清單（invalid_inputs_check）就 KeyError——而封存報告不可改，只能整份重建。這裡用真的
    score_timeline（合成資料：x03 一段卡住後恢復、x05 一格空白）走 _capture_legacy，不用手寫的假時間線。"""
    w, _v, root, _inputs, _c = ready
    path, _b, ds, gt = _synthetic_model(tmp_path)

    def edit(f):
        x03 = f["x03"].to_numpy().copy()
        x03[300:420] = x03[300]
        f["x03"] = x03
        f.loc[f.index[1000], "x05"] = np.nan
    _patched(monkeypatch, ds, gt, edit)
    monkeypatch.setattr(demo, "score_timeline", lambda _path, _name, **kw: _REAL_SCORE_TIMELINE(path, "synthetic", **kw))
    ref = w._capture_legacy(root / "registry.json", root, "P")
    sealed = w._record("baseline", ref["id"])["results"]["reference"]["points"]
    bad = [p for p in sealed if p.get("invalid_inputs")]
    kinds = {(c, it.get("kind") or "invalid") for p in bad for c, it in p["invalid_inputs"].items()}
    assert ("x03", "stuck") in kinds and ("x05", "invalid") in kinds, kinds
    for p in bad:
        assert p["status"] == "unavailable"
        for c, it in p["invalid_inputs"].items():
            assert it["source"] == c and isinstance(it["source_rows"], list) and "last_row" in it, it
        rw_mod.reason_text(p)  # 舊形狀 → KeyError
    stuck = next(p for p in bad if p["invalid_inputs"].get("x03", {}).get("kind") == "stuck")
    assert "x03 卡值" in rw_mod.reason_text(stuck)
    # 多列的卡值：source_rows 要從第一個被標的列開始（不是最後一列），否則報告的列號範圍會寫成「419–419」這種錯的區間
    # （程式審查第 2 輪變異 X8：first_row 改成 last_row 仍綠，補這一句）
    inv03 = stuck["invalid_inputs"]["x03"]
    assert inv03["source_rows"][0] < inv03["last_row"], inv03
    nan = next(p for p in bad if "x05" in p["invalid_inputs"])
    assert "x05 1 筆無效值（原檔列 1000）" in rw_mod.reason_text(nan)
    got = rw_mod.invalid_inputs_check({"reference": {"points": sealed}})
    assert got["warn"] is True and "x03（卡值）" in got["text"] and "x05（無效值）" in got["text"]
    assert set(got["instruments"]) == {"x03", "x05"}


# ---------------------------------------------------------------- T-DQ16（首頁靜態線）

def test_tdq16_static_home_light_names_the_stuck_instrument(tmp_path, monkeypatch):
    """T-DQ16 WHY：首頁靜態線要講出原因（HEAD 拋「monitoring score unavailable」後被吞成灰燈、沒有原因）；舊呼叫端不能壞。"""
    path, b, ds, gt = _synthetic_model(tmp_path)
    rec = {"path": "syn.joblib", "dataset": "synthetic"}
    frame = _patched(monkeypatch, ds, gt, lambda f: f.__setitem__(
        "x03", np.r_[f["x03"].to_numpy()[:1460], np.full(len(f) - 1460, f["x03"].iloc[1460])]))
    s = demo._current_window(b, frame, 30, 30.0)
    detail = demo._current_window_detail(b, frame, 30, 30.0)
    assert type(s).__name__ == "WindowScore" and s == detail[0] and detail[1]["x03"]["kind"] == "stuck"
    extra: dict = {}
    assert demo._score_current(str(tmp_path), rec, 60, extra, stop_gap_minutes=30) == (None, None, "data_unavailable")
    assert extra["data_quality"]["kind"] == "stuck" and extra["data_quality"]["columns"] == ["x03"]
    assert "x03" in extra["unavailable_reason"] and "卡值" in extra["unavailable_reason"]
    assert extra["window_start"] == 1470 and extra["evidence_time"]
    # 最後一段只有一格 NaN（純無效值）：原因句寫列號、下一段照常評分；沒有 data_quality（首頁其他字照 HEAD）
    monkeypatch.undo()
    _patched(monkeypatch, ds, gt, lambda f: f.__setitem__("x03", np.r_[f["x03"].to_numpy()[:1495], [np.nan],
                                                                         f["x03"].to_numpy()[1496:]]))
    extra = {}
    assert demo._score_current(str(tmp_path), rec, 60, extra, stop_gap_minutes=30)[2] == "data_unavailable"
    assert "在第" in extra["unavailable_reason"] and "下一段照常評分" in extra["unavailable_reason"]
    assert "data_quality" not in extra


# ---------------------------------------------------------------- T-DQ17（換成不含它的版本不是恢復）

def test_tdq17_switching_to_a_version_without_the_instrument_is_not_recovery(tmp_path, monkeypatch):
    """T-DQ17 WHY：改用不含這支儀表的版本之後，它仍卡著、只是沒在檢查；把那一刻寫成「結束、約 N 小時」或整筆消失、再寫
    「沒有無法判讀的時段」，儀電會以為已經恢復（Rule 12；兩位審查者各自指出）。"""
    def pt(i, label, stuck):
        inv = ({"PI310": {"rows": 10, "kind": "stuck", "kinds": {"stuck": 10}, "since_ts": _utc(0),
                          "since_exact": True, "since_row": 0, "value": 3.5}} if stuck else None)
        return {"status": "unavailable" if stuck else "healthy", "start": i * 10, "end": i * 10 + 10,
                "start_ts": _utc(i * 10), "end_ts": _utc(i * 10 + 9), "model_label": label,
                **({"invalid_inputs": inv} if inv else {})}
    v1 = [pt(i, "v1", True) for i in range(3)]
    v2 = [pt(i, "v2", False) for i in range(3, 5)]

    def mon(p):
        return {"PI310", "TI205"} if p["model_label"] == "v1" else {"TI205"}
    [item] = validity.episodes(v1 + v2, monitored=mon)["items"]
    assert (item["ongoing"], item["end_reason"], item["replaced_by"], item["end_ts"]) == \
           (False, "not_monitored", "v2", _utc(29))
    [plain] = validity.episodes(v1 + v2)["items"]
    assert plain["end_reason"] is None and plain["ongoing"] is False
    # (b) 靜態線整份重評：舊版本期間的紀錄從點算不出來 → 照抄並改成 not_monitored；退回含它的版本時由點重算、不重複
    prev = validity.episodes(v1)["items"]
    assert prev[0]["ongoing"] is True
    v2_only = [pt(i, "v2", False) for i in range(0, 5)]
    out = validity.episodes(v2_only, previous=prev, current={"columns": ["TI205"], "label": "v2"},
                            monitored=lambda p: {"TI205"})
    [copied] = out["items"]
    assert (copied["column"], copied["end_reason"], copied["replaced_by"], copied["ongoing"]) == \
           ("PI310", "not_monitored", "v2", False)
    back = validity.episodes(v1, previous=out["items"], current={"columns": ["PI310", "TI205"], "label": "v1"},
                             monitored=lambda p: {"PI310", "TI205"})
    assert len([i for i in back["items"] if i["column"] == "PI310"]) == 1
    # (d) 接線：epoch 記這個模型監看的資料欄；_finish_stream 依每段的 epoch 判斷
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    got = {}
    real = validity.quality_summary

    def spy(points, **kw):
        got.update(kw)
        got["points"] = points
        return real(points, **kw)
    monkeypatch.setattr(validity, "quality_summary", spy)
    _write(line.folder, _csv(range(0, 40)))
    assert _run(env).exit_code == 0
    ep = _epochs(env, line.key)[-1]
    assert ep["columns"] == FEATURES
    assert got["scope"] == "stream" and got["monitored"](got["points"][0]) == set(FEATURES)
    assert got["monitored"]({"epoch_id": "nope"}) is None
