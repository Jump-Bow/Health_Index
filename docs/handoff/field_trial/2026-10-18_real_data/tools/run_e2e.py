# -*- coding: utf-8 -*-
"""End-to-end real-data run through the project's backend (the same functions the UI pages call):
資料管理匯入 → 建模精靈（自動建議／自選）→ 驗收 → 啟用（效能未驗證）→ 產線頁時間線 → 下鑽 → 自動監控一輪。

Isolated: HEALTH_INDEX_DATA_DIR / HEALTH_INDEX_MODELS_DIR point at --root; the project folder is never written.
"""
import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--root", required=True)
ap.add_argument("--csv", required=True)
ap.add_argument("--title", default="L1 test")
ap.add_argument("--line", default="L1")
ap.add_argument("--machine", default="L1")
ap.add_argument("--product", default="PRODUCT-A")
ap.add_argument("--product-col", default=None)
ap.add_argument("--mode-col", default=None)
ap.add_argument("--mode", default="steady")
ap.add_argument("--features", default="all", help="all | comma list")
ap.add_argument("--exclude", default="")
ap.add_argument("--window", type=int, default=60)
ap.add_argument("--sample-seconds", type=int, default=600)
ap.add_argument("--golden", default="auto", help="auto | auto_long | rows:S:E | time:YYYY-mm-dd HH:MM..YYYY-mm-dd HH:MM")
ap.add_argument("--fallback-golden", default=None, help="used when --golden fails")
ap.add_argument("--try-auto", action="store_true", help="also time auto suggestion even when golden is manual")
ap.add_argument("--details", type=int, default=5)
ap.add_argument("--monitor", action="store_true")
ap.add_argument("--quick", action="store_true", help="啟用被擋就停（只比較建模／驗收）")
ap.add_argument("--check-csv", default=None, help="另一份同格式檔：匯入後用這個模型做「用原模型檢查」")
ap.add_argument("--project", default=os.environ.get("HI_PROJECT") or str(Path(__file__).resolve().parents[2] / "Health_Index-main" / "Health_Index-main"),
                help="Health_Index 專案根目錄（預設：環境變數 HI_PROJECT，或本檔往上兩層的 Health_Index-main\\Health_Index-main）")
a = ap.parse_args()

root = Path(a.root)
ws_dir, md_dir = root / "hi_data" / "workspace", root / "hi_data" / "models"
ws_dir.mkdir(parents=True, exist_ok=True)
md_dir.mkdir(parents=True, exist_ok=True)
os.environ["HEALTH_INDEX_DATA_DIR"] = str(ws_dir)
os.environ["HEALTH_INDEX_MODELS_DIR"] = str(md_dir)
PROJECT = Path(a.project)
sys.path[:0] = [str(PROJECT / "src"), str(PROJECT), str(Path(__file__).parent)]

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from memlog import peak_mb, current_mb  # noqa: E402
from health_index.adapters import registry  # noqa: E402
from health_index.deploy import demo, policy, validity_context  # noqa: E402
from health_index.deploy import workspace_datasets as wsd  # noqa: E402
from health_index.deploy.assets import AssetStore  # noqa: E402
from health_index.deploy.data_workspace import DataWorkspace  # noqa: E402

AT = "2026-10-17T09:00:00+08:00"
CONFIRM = {"stable": True, "qualified": True, "actor": "測試者", "note": "真實資料測試（現場尚未確認正常期間）"}
out = {"args": vars(a), "steps": []}
reg = str(md_dir / "registry.json")


def step(name, fn):
    t0 = time.time()
    rec = {"step": name}
    try:
        res = fn()
        rec["ok"] = True
        return res, rec
    except Exception as exc:  # noqa: BLE001
        rec["ok"] = False
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["trace"] = traceback.format_exc()[-1500:]
        return None, rec
    finally:
        rec["seconds"] = round(time.time() - t0, 1)
        rec["peak_mb"] = peak_mb()
        rec["cur_mb"] = current_mb()
        out["steps"].append(rec)
        print(f"[{name}] ok={rec.get('ok')} {rec['seconds']}s peak={rec['peak_mb']}MB "
              + (rec.get("error", "")[:300] if not rec.get("ok") else ""), flush=True)


def dump():
    with open(root / "e2e_result.json", "w", encoding="utf-8") as fo:
        json.dump(out, fo, ensure_ascii=False, indent=1, default=str)


store = DataWorkspace(ws_dir)
content = Path(a.csv).read_bytes()
up, rec = step("upload", lambda: store.upload(Path(a.csv).name, content))
rec["bytes"] = len(content)
if up is None:
    dump(); sys.exit(1)
raw, rec = step("read_upload", lambda: store.read_upload(up["id"], header_row=1, encoding="utf-8-sig", delimiter=","))
if raw is None:
    dump(); sys.exit(1)
rec["shape"] = list(raw.shape)
cols = list(raw.columns)
roles = {"時間", a.product_col, a.mode_col} - {None}
all_x = [c for c in cols if c not in roles]
# 資料版本保存全部參數（資料管理）；--features／--exclude 只影響建模精靈第①關勾選的監控參數
feats = all_x if a.features == "all" else [c.strip() for c in a.features.split(",")]
feats = [c for c in feats if c not in {x.strip() for x in a.exclude.split(",") if x.strip()}]
mapping = dict(timestamp="時間", features=all_x, timezone="Asia/Taipei", machine_column=None, machine=a.machine,
               product_column=a.product_col, product=None if a.product_col else a.product,
               mode_column=a.mode_col, mode=None if a.mode_col else a.mode, campaign_column=None, y_column=None,
               units={c: "unitless" for c in all_x}, sample_seconds=a.sample_seconds)
snap, rec = step("create_snapshot", lambda: store.create_snapshot(up["id"], mapping, title=a.title, header_row=1,
                                                                    encoding="utf-8-sig", delimiter=","))
if snap is None:
    dump(); sys.exit(1)
rec["summary"] = {k: snap["summary"].get(k) for k in ("rows", "start", "end", "products", "cadence_breaks")}
name = wsd.dataset_name(snap["id"], 1)
out["dataset"] = name
ds, gt = registry.build(name)
frame = ds.frame
out["n_rows"], out["n_features"] = len(frame), len(feats)
if "mode" in frame:
    out["mode_counts"] = frame["mode"].value_counts().to_dict()

p, rec = step("create_process", lambda: demo.create_process(reg, display_name=a.line, dataset=name, at=AT))
pid = p["id"]
snapp = policy.snapshot(ws_dir, at=AT, line=policy.line_ref(AssetStore(reg).get_process(pid)))
stop = policy.resolve(ws_dir, "stop_gap_minutes", policy.line_ref(AssetStore(reg).get_process(pid)))
out["stop_gap"] = stop


def parse_golden(spec):
    if spec in ("auto", "auto_long"):
        return demo.golden_arg_from_spec(name, spec, window=a.window, features=feats)
    if spec.startswith("rows:"):
        _, s, e = spec.split(":")
        return (int(s), int(e))
    if spec.startswith("time:"):
        lo, hi = spec[5:].split("..")
        ts = frame["timestamp"].dt.tz_convert("Asia/Taipei").dt.tz_localize(None)
        idx = np.flatnonzero((ts >= pd.Timestamp(lo)) & (ts < pd.Timestamp(hi)))
        return (int(idx[0]), int(idx[-1]) + 1)
    raise ValueError(spec)


def describe_golden(g):
    if g is None:
        return None
    if isinstance(g, tuple):
        s, e = g
    else:
        idx = np.flatnonzero(np.asarray(g, dtype=bool))
        s, e = int(idx[0]), int(idx[-1]) + 1
    ts = frame["timestamp"].dt.tz_convert("Asia/Taipei")
    return {"rows": [s, e], "n": e - s, "start": str(ts.iloc[s]), "end": str(ts.iloc[e - 1])}


if a.try_auto and a.golden not in ("auto", "auto_long"):
    for spec in ("auto", "auto_long"):
        g, rec = step(f"auto_suggest_{spec}", lambda spec=spec: parse_golden(spec))
        rec["golden"] = describe_golden(g)
        if not rec["ok"]:
            rec["error_full"] = rec["error"]
g, rec = step(f"golden:{a.golden}", lambda: parse_golden(a.golden))
rec["golden"] = describe_golden(g)
used_spec = a.golden
if g is None and a.fallback_golden:
    used_spec = a.fallback_golden
    g, rec = step(f"golden_fallback:{a.fallback_golden}", lambda: parse_golden(a.fallback_golden))
    rec["golden"] = describe_golden(g)
dump()
if g is None:
    sys.exit(1)
# 精靈傳的是規格：自動建議傳 "auto"（建模時會再算一次），自選區間傳 (起, 迄)
build_arg = used_spec if used_spec in ("auto", "auto_long") else g

blk, rec = step("own_data_block", lambda: demo.own_data_block(name, build_arg, window=a.window, features=feats,
                                                              confirmation=CONFIRM))
rec["block"] = blk
r, rec = step("build_model", lambda: demo.build_model_for_process(reg, str(md_dir), pid, golden=build_arg,
                                                                   window=a.window, at=AT, policy=snapp,
                                                                   confirmation=CONFIRM, features=feats))
if r is not None:
    rec["saved"] = r.get("saved")
    rec["block_reason"] = r.get("block_reason")
    rec["block_message"] = r.get("block_message")
    acc = r.get("acceptance") or {}
    rec["acceptance"] = {k: acc.get(k) for k in ("available", "error", "fit_plan", "groups", "fpr", "fpr_upper",
                                                  "n_windows", "warnings", "drift_recall") if k in acc}
    rec["activation"] = r.get("activation")
    rec["validity"] = (r.get("build") or {}).get("validity")
dump()
if not r or not r.get("saved"):
    sys.exit(1)
model = r["model"]
bpath = r["build"]["bundle_path"]
act, rec = step("activate", lambda: demo.activate_model_for_process(reg, str(md_dir), str(ws_dir), model["id"],
                                                                     by="測試者", at=AT, note="真實資料測試",
                                                                     acknowledge_unverified=True))
if act is not None:
    rec["activation_mode"] = act.get("activation_mode")
dump()
if act is None and a.quick:
    sys.exit(0)

line_ref = policy.line_ref(AssetStore(reg).get_process(pid))


def timeline():
    m = next(x for x in AssetStore(reg).list_models(pid) if x["id"] == model["id"])
    return demo.score_timeline(bpath, name, window=None, max_windows=60, stop_gap_minutes=stop["value"],
                               stop_gap_source=stop["source"], line_name=a.line, acceptance=m.get("acceptance"),
                               activation_mode=m.get("activation_mode"),
                               validity=validity_context.context(ws_dir, line_ref))


tl, rec = step("score_timeline(產線頁)", timeline)
if tl is not None:
    pts = tl["all_points"]
    ts = lambda i: str(frame["timestamp"].iloc[i].tz_convert("Asia/Taipei"))  # noqa: E731
    evald = [x for x in pts if x["status"] != "unavailable"]
    unav = [x for x in pts if x["status"] == "unavailable"]
    raw_alarm = [x for x in pts if x.get("raw_alarm")]
    pers = [x for x in pts if x.get("persisted_alarm")]
    # alarm episodes = consecutive persisted windows within same segment
    eps, cur = [], None
    for x in pts:
        if x.get("persisted_alarm"):
            if cur and cur["segment"] == x["segment"] and cur["end"] == x["start"]:
                cur["end"], cur["n"] = x["end"], cur["n"] + 1
                cur["min_hi"] = min(cur["min_hi"], x.get("health_index") or 1)
            else:
                cur = {"segment": x["segment"], "start": x["start"], "end": x["end"], "n": 1,
                       "min_hi": x.get("health_index") or 1}
                eps.append(cur)
        else:
            cur = None
    inv_cols, unav_reasons, stair_cols = {}, {}, {}
    for x in unav:
        for why in x.get("reasons") or []:
            unav_reasons[str(why)] = unav_reasons.get(str(why), 0) + 1
        ii = x.get("invalid_inputs") or {}
        for col, item in (ii.items() if isinstance(ii, dict) else []):
            key = f"{col}|{(item or {}).get('kind')}"
            inv_cols[key] = inv_cols.get(key, 0) + 1
    for x in pts:
        sd = x.get("stair_inputs") or {}
        for col in (sd.keys() if isinstance(sd, dict) else []):
            stair_cols[str(col)] = stair_cols.get(str(col), 0) + 1
    rec["summary"] = dict(n_points=len(pts), evaluated=len(evald), unavailable=len(unav), raw_alarm=len(raw_alarm),
                          persisted_alarm=len(pers), n_alarms=tl["n_alarms"], excluded=tl["n_excluded_windows"],
                          excluded_by_reason=tl["n_excluded_by_reason"], warnings=tl["warnings"],
                          reentries=[{k: v for k, v in it.items() if k in ("verdict", "verdict_zh", "start", "end",
                                                                          "start_ts", "segment", "status")}
                                     for it in tl.get("reentries") or []],
                          reentry_unavailable=tl.get("reentry_unavailable"),
                          episodes=[{**e, "start_ts": ts(e["start"]), "end_ts": ts(e["end"] - 1)} for e in eps],
                          unavailable_reasons=unav_reasons,
                          unavailable_by_column_kind=inv_cols,
                          stair_by_column=stair_cols,
                          validity_thresholds=tl.get("validity", {}).get("thresholds"),
                          stair_points=sum(1 for x in pts if x.get("stair_inputs")),
                          hi_quantiles=[float(np.quantile([x["health_index"] for x in evald if x.get("health_index")
                                                           is not None], q)) for q in (0.05, 0.25, 0.5, 0.75, 0.95)]
                          if evald else None,
                          first_ts=ts(0), last_ts=ts(len(frame) - 1))
    dump()
    # 下鑽：每個告警事件挑最低健康度的一窗
    worst = []
    for e in rec["summary"]["episodes"]:
        cands = [x for x in pts if e["start"] <= x["start"] < e["end"] and x.get("raw_alarm")]
        if cands:
            worst.append(min(cands, key=lambda x: x.get("health_index") or 1))
    worst = sorted(worst, key=lambda x: x.get("health_index") or 1)[: a.details]
    for w in worst:
        d, rec2 = step(f"window_detail {w['start']}", lambda w=w: demo.window_detail(
            bpath, name, w["start"], w["end"], validity=validity_context.context(ws_dir, line_ref)))
        if d is not None:
            rank = d.get("rbc_ranking") or (d.get("engineer_view") or {}).get("rbc_ranking")
            rec2["window"] = {"start_ts": ts(w["start"]), "end_ts": ts(w["end"] - 1), "hi": w.get("health_index"),
                              "subscores": w.get("subscores")}
            rec2["top"] = (rank or [])[:5]
            rec2["direction"] = d.get("direction")
            rec2["verdict"] = d.get("verdict")
    dump()

if a.monitor:
    from health_index.deploy import monitor
    rep, rec = step("monitor.run_once(自動監控一輪)", lambda: monitor.run_once(str(md_dir), str(ws_dir), now=AT))
    if rep is not None:
        rec["report"] = {k: getattr(rep, k, None) for k in ("lines", "errors", "opened", "closed", "notes")} \
            if not isinstance(rep, dict) else rep
        inc_path = md_dir / "incidents.json"
        if inc_path.exists():
            incs = json.loads(inc_path.read_text(encoding="utf-8"))
            items = incs if isinstance(incs, list) else incs.get("incidents", incs)
            rec["incidents"] = len(items) if hasattr(items, "__len__") else None
dump()

if a.check_csv:
    c2 = Path(a.check_csv).read_bytes()
    up2, rec = step("check:upload", lambda: store.upload(Path(a.check_csv).name, c2))
    snap2 = None
    if up2 is not None:
        raw2 = store.read_upload(up2["id"], header_row=1, encoding="utf-8-sig", delimiter=",")
        cols2 = [c for c in raw2.columns if c not in {"時間", a.product_col, a.mode_col}]
        m2 = dict(mapping, features=cols2, units={c: "unitless" for c in cols2})
        snap2, rec = step("check:create_snapshot", lambda: store.create_snapshot(up2["id"], m2, title=a.title + " (check)",
                                                                                header_row=1, encoding="utf-8-sig",
                                                                                delimiter=","))
    if snap2 is not None:
        f2 = store.read_snapshot(snap2["id"])[1]
        anchor = f2["timestamp"].iloc[0].tz_convert("Asia/Taipei").isoformat()
        bundle_cols = list(r["build"]["x_columns"])
        decl = dict(confirmed=True, actor="測試者", note="真實資料測試：用原模型檢查", sample_seconds=a.sample_seconds,
                    feature_map={c: c for c in bundle_cols}, model_units={c: "unitless" for c in bundle_cols},
                    machine=a.machine, product=(str(f2["grade_label"].iloc[0]) if a.product_col else a.product),
                    anchor=anchor)
        rep2, rec = step("check:evaluate(用原模型檢查)", lambda: store.evaluate(snap2["id"], reg, str(md_dir), model["id"],
                                                                              decl))
        if rep2 is not None:
            res = rep2["result"]
            pts2 = res.get("points") or []
            rec["summary"] = dict(status=res.get("status"), n_points=len(pts2),
                                  raw_alarm=sum(1 for x in pts2 if x.get("raw_alarm")),
                                  persisted=sum(1 for x in pts2 if x.get("persisted_alarm")),
                                  unavailable=sum(1 for x in pts2 if x.get("raw_alarm") is None),
                                  segments=len(res.get("segments") or []),
                                  validity_ratio=res.get("validity_ratio"),
                                  keys=sorted(res.keys())[:40])
dump()
print("done", root)
