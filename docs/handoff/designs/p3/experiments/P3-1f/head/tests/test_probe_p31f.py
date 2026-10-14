"""P3-1-f 設計探針（暫存複本專用，不是正式測試）。

1. 歸屬：事件期間跨換模型、時間點事件跨換模型、改從指定時間重新收（rebase）造成兩條鏈重疊時，已存分數怎麼對到模型。
2. 已存分數的單次超標與狀態＝用同一個模型重算（回播）的結果（f 不重算的前提）。
3. 量測：每段已存分數的大小；依時間範圍讀窗的 SQL 成本（合成大量資料）。
"""
import json
import os
import sqlite3
import time
from pathlib import Path

import pandas as pd

import health_index
from health_index.deploy import monitor
from health_index.deploy.assets import AssetStore
from health_index.deploy.ingest import SourceCatalog

from test_monitor_stream import T0, W, _csv, _env, _epochs, _line, _new_version, _replay, _run, _scores, _write

OUT = Path(os.environ["P31F_OUT"])
SCRATCH = Path(os.environ["P31F_SCRATCH"]).resolve()


def _utc(minute):
    return (T0 + pd.Timedelta(minutes=minute)).tz_localize("Asia/Taipei").tz_convert("UTC")


def _windows(env, key):
    eps = {e["id"]: e for e in _epochs(env, key)}
    out = []
    for e in eps.values():
        if e.get("mode") != "stream":
            continue
        for s in _scores(env, e["id"]):
            out.append({**s, "_model": (e.get("model") or {}).get("id"), "_chain": e.get("chain_id"),
                        "_seq": e["seq"], "_k": (e.get("settings") or {}).get("persistence_k")})
    return out


def _inside(ws, start, end):
    return [w for w in ws if pd.Timestamp(w["start_ts"]) >= start and pd.Timestamp(w["end_ts"]) <= end]


def test_probe_attribution(tmp_path, monkeypatch):
    assert str(Path(health_index.__file__).resolve()).startswith(str(SCRATCH)), health_index.__file__
    env = _env(tmp_path, monkeypatch)
    assert str(Path(os.environ["HEALTH_INDEX_DATA_DIR"]).resolve()).startswith(str(Path(tmp_path).resolve()))
    line = _line(env, "A 線")
    drift = range(150, 260)
    _write(line.folder, _csv(range(0, 200), drift=drift))
    assert _run(env).exit_code == 0
    _new_version(env, line, "a_v2.joblib")
    _write(line.folder, _csv(range(0, 400), drift=drift))
    assert _run(env).exit_code == 0
    eps = _epochs(env, line.key)
    rep = {"epochs": [{"seq": e["seq"], "model": e["model"]["id"], "start_row": e["start_row"], "reason": e["reason"],
                       "chain": e["chain_id"][:6]} for e in eps]}
    ws = _windows(env, line.key)
    ev = _inside(ws, _utc(150), _utc(259))
    rep["period_event"] = [(w["start"], w["_model"], w["status"], w["raw_alarm"]) for w in ev]
    by = {}
    for w in ev:
        if w["status"] in ("alarm", "pending", "healthy"):
            b = by.setdefault(w["_model"], [0, 0])
            b[1] += 1
            b[0] += int(bool(w["raw_alarm"]))
    rep["period_by_model_single_scored"] = by
    # 已存分數 vs 重算（同一個模型、整條資料流回播）：單次超標與狀態
    same = {}
    for name, mid in (("a_v1.joblib", eps[0]["model"]["id"]), ("a_v2.joblib", eps[1]["model"]["id"])):
        rp = {s.start: s for s in _replay(env, line, model=name)}
        mine = [w for w in ws if w["_model"] == mid]
        same[mid] = {"n": len(mine), "raw_equal": all(bool(rp[w["start"]].raw_alarm) == bool(w["raw_alarm"]) for w in mine
                                                      if w["status"] != "not_applicable"),
                     "status_equal_except_count": sum(1 for w in mine if rp[w["start"]].status != w["status"])}
    rep["stored_vs_replay"] = same
    # 時間點事件：205 分 → 包含它的窗＋前 k−1 窗
    t = _utc(205)
    chain = sorted([w for w in ws if w["_chain"] == eps[-1]["chain_id"]], key=lambda w: w["start_ts"])
    idx = max(i for i, w in enumerate(chain) if pd.Timestamp(w["start_ts"]) <= t)
    k = int(chain[idx]["_k"] or 2)
    rep["point_event"] = [(w["start"], w["_model"], w["status"], w["raw_alarm"]) for w in chain[idx - k + 1: idx + 1]]
    # rebase：從 100 分之後重新收（同一個資料夾）→ 新鏈，v2 再評一次 100 分之後
    b = SourceCatalog(env.data).rebase(env.reg, line.p["id"], start_after=(T0 + pd.Timedelta(minutes=100)).strftime(
        "%Y-%m-%dT%H:%M:00+08:00"), by="王小明", reason="探針：疑似換檔")
    assert _run(env).exit_code == 0
    eps2 = _epochs(env, line.key)
    ws2 = _windows(env, line.key)
    ev2 = _inside(ws2, _utc(150), _utc(259))
    rep["after_rebase_epochs"] = [{"seq": e["seq"], "model": e["model"]["id"], "start_row": e["start_row"],
                                   "reason": e["reason"], "chain": e["chain_id"][:6]} for e in eps2]
    rep["after_rebase_event_windows"] = sorted({(w["_chain"][:6], w["_model"]) for w in ev2})
    rep["after_rebase_counts_by_chain"] = {c[:6]: sum(1 for w in ev2 if w["_chain"] == c) for c in {w["_chain"] for w in ev2}}
    from health_index.deploy import policy
    lv = monitor.line_view(env.data, policy.line_ref(line.p), points=True)
    rep["line_view_chain"] = (lv["stream"]["epoch"]["chain_id"] or "")[:6]
    rep["line_view_points_in_event"] = len(_inside(lv["stream"]["points"], _utc(150), _utc(259)))
    # 大小
    sizes = {}
    for w in ws2:
        sizes.setdefault(w["status"], []).append(len(json.dumps({k: v for k, v in w.items() if not k.startswith("_")},
                                                                ensure_ascii=False, sort_keys=True)))
    rep["body_bytes"] = {k: (min(v), max(v)) for k, v in sizes.items()}
    sample = next(w for w in ws2 if w["status"] == "alarm")
    (OUT / "sample_alarm_body.json").write_text(json.dumps({k: v for k, v in sample.items() if not k.startswith("_")},
                                                           ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "probe_attribution.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str),
                                                encoding="utf-8")


def test_probe_sql_cost(tmp_path):
    body = json.loads((OUT / "sample_alarm_body.json").read_text(encoding="utf-8"))
    # 真實模型約 20 個參數：top 5 筆、subscores 4 層（與 2 參數的探針模型相同欄位），另外補 fwer
    body["fwer"] = {"L1": 0.01, "L2": 0.2, "L4": 0.5}
    res = {}
    for n in (50_000, 200_000, 500_000):
        db = tmp_path / f"cost_{n}.sqlite3"
        con = sqlite3.connect(db)
        con.executescript(monitor._DDL)
        t0 = pd.Timestamp("2025-01-01T00:00:00Z")
        eps = [f"e{i}" for i in range(4)]
        rows = []
        for i in range(n):
            st = t0 + pd.Timedelta(minutes=10 * i)
            b = dict(body, start=i * W, end=(i + 1) * W, start_ts=st.isoformat(),
                     end_ts=(st + pd.Timedelta(minutes=9)).isoformat(), epoch_id=eps[i * 4 // n])
            rows.append((eps[i * 4 // n], i * W, json.dumps(b, ensure_ascii=False, sort_keys=True)))
        with con:
            con.executemany("INSERT INTO monitor_scores VALUES (?,?,?)", rows)
        con.close()
        size_mb = db.stat().st_size / 1e6
        con = sqlite3.connect(db)
        mid = t0 + pd.Timedelta(minutes=10 * (n // 2))
        lo, hi = mid.isoformat(), (mid + pd.Timedelta(hours=12)).isoformat()
        sql = ("SELECT epoch_id, start_row, json_extract(body,'$.start_ts'), json_extract(body,'$.end_ts'), "
               "json_extract(body,'$.status'), json_extract(body,'$.raw_alarm'), json_extract(body,'$.persisted_alarm'), "
               "json_extract(body,'$.model_label'), json_extract(body,'$.segment_start_ts'), "
               "json_extract(body,'$.data_product') FROM monitor_scores WHERE epoch_id IN (?,?,?,?) "
               "AND json_extract(body,'$.start_ts') >= ? AND json_extract(body,'$.end_ts') <= ?")
        t = time.perf_counter()
        got = con.execute(sql, (*eps, lo, hi)).fetchall()
        one = time.perf_counter() - t
        t = time.perf_counter()
        for j in range(30):
            m2 = t0 + pd.Timedelta(minutes=10 * (n * j // 30))
            con.execute(sql, (*eps, m2.isoformat(), (m2 + pd.Timedelta(hours=12)).isoformat())).fetchall()
        thirty = time.perf_counter() - t
        # 一次讀出所有窗的時間欄（之後在 Python 內對事件）
        t = time.perf_counter()
        allrows = con.execute("SELECT epoch_id, start_row, json_extract(body,'$.start_ts'), json_extract(body,'$.end_ts'), "
                              "json_extract(body,'$.status'), json_extract(body,'$.raw_alarm') FROM monitor_scores "
                              "WHERE epoch_id IN (?,?,?,?)", eps).fetchall()
        scan_all = time.perf_counter() - t
        con.close()
        res[n] = {"db_mb": round(size_mb, 1), "one_event_s": round(one, 3), "rows_in_event": len(got),
                  "thirty_events_s": round(thirty, 3), "scan_all_s": round(scan_all, 3), "scan_rows": len(allrows)}
    res["body_bytes"] = len(json.dumps(body, ensure_ascii=False, sort_keys=True))
    (OUT / "probe_sql_cost.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
