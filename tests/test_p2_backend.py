"""P2 後端 WHY 測試（Rule 9）：全廠視圖 / 匯出 / ROI——處長決策與稽核所需。"""

import pytest
from health_index.deploy import demo
from health_index.deploy.events import IncidentStore
from health_index.deploy.roi import estimate_roi


def test_plant_overview_aggregates_assets(tmp_path):
    """全廠視圖：列各裝置健康燈 + 彙總全廠總燈；提供 incidents_path 時附各裝置 active 事件數。"""
    demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    inc = str(tmp_path / "inc.json")
    IncidentStore(inc).open_incident(product="synthetic", window=[0, 60], health=0.4, confidence=0.9,
                                     top_cause="x1", detected_at="2026-06-16T10:00:00+08:00")
    ov = demo.plant_overview(str(tmp_path), incidents_path=inc, window=60)
    assert ov["n_assets"] == 1 and ov["plant_status"] in {"healthy", "alarm"}
    assert ov["assets"][0]["product"] == "synthetic"
    assert ov["assets"][0]["active_incidents"] == 1  # 未結事件數附上


def test_plant_hierarchy_groups_by_config(tmp_path):
    """廠區階層（處長）：無 config → 未分區；有 plant.json(product→區域) → 依區域分組。"""
    import json as _j

    demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    h0 = demo.plant_hierarchy(str(tmp_path))
    assert h0["configured"] is False and h0["areas"][0]["area"] == "未分區"
    _j.dump({"synthetic": "常壓蒸餾"}, open(str(tmp_path / "plant.json"), "w", encoding="utf-8"))
    h1 = demo.plant_hierarchy(str(tmp_path))
    assert h1["configured"] is True and any(a["area"] == "常壓蒸餾" for a in h1["areas"])


def test_incidents_to_csv_has_header_and_rows():
    inc = [{"id": "INC-0001", "product": "A", "detected_at": "t", "severity": "critical", "status": "closed",
            "health": 0.4, "confidence": 0.9, "top_cause": "T1", "mttr_sec": 1800.0, "close_note": "ok"}]
    csv = demo.incidents_to_csv(inc)
    assert "id,product,kind,detected_at" in csv and "INC-0001" in csv and "1800.0" in csv


def test_timeline_to_csv_has_header():
    pts = [{"ts": "2026-06-16T10:00:00", "start": 0, "end": 60, "region": "golden", "health_index": 0.95,
            "confidence": 0.93, "spe_mean": 0.1, "t2_mean": 1.0, "gsi_mean": 1.0, "raw_alarm": False,
            "persisted_alarm": False}]
    csv = demo.timeline_to_csv(pts)
    # 期望值改變（P1-6 A2）：CSV 不再帶照標準答案貼的 region（匯出檔不能帶標準答案標籤），改成段號與換線回來判定
    # （值直接讀 point；這筆假資料沒有這些欄位 → 空白）。
    assert "ts,start,end,segment,reentry,reentry_zh,health_index" in csv and "golden" not in csv


def _open_from_timeline(bundle_path, name, store_path, **kw):
    """自動監控 static 模式同一條路（P1-M3）：score_timeline → 每窗分數 → 持續異常期間 → upsert_episode。
    （原 demo.ingest_incidents 用舊 open_incident／unseen_windows 開案，已移除；正式待辦只由自動監控開。）"""
    from health_index.deploy.episodes import timeline_points
    tl = demo.score_timeline(bundle_path, name, stop_gap_minutes=30, **kw)
    store = IncidentStore(store_path)
    line = {"id": tl["product"], "created_at": None, "display_name": tl["product"]}
    out = []
    for plan in demo.incident_plans(timeline_points(tl), key="static|test", evidence={"model_version": tl["model_version"]},
                                    detail=lambda w: demo.incident_detail(bundle_path, name, w["start"], w["end"], **kw),
                                    until_ts=tl["data_until_ts"], until_row=tl["data_until_row"], kinds=("process",)):
        plan.pop("kind")
        out.append(store.upsert_episode(line=line, kind="process", source_mode="static", **plan))
    return out


def test_ingest_incidents_and_event_overview(tmp_path):
    """增量5：評分→持續告警開成事件（防重複）；event_overview 給清單+stats(MTTR)+ROI。
    期望值改變（P1-M3）：原本「同裝置同時只有一件 active」是舊開案路徑的規則；P1-2 起一段持續異常＝一件（被正常段
    隔開的異常各自一件），防重複改成「再掃同一份資料不多開、檔案不變」。"""
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t", seed=5, drift_strength=1.2)
    store = str(tmp_path / "inc.json")
    first = _open_from_timeline(m["bundle_path"], "synthetic", store, window=60, seed=5, drift_strength=1.2)
    assert first and all(o == "created" for _, o in first)
    raw = (tmp_path / "inc.json").read_bytes()
    again = _open_from_timeline(m["bundle_path"], "synthetic", store, window=60, seed=5, drift_strength=1.2)  # 再掃
    assert all(o == "unchanged" for _, o in again) and (tmp_path / "inc.json").read_bytes() == raw
    ov = demo.event_overview(store)
    assert ov["stats"]["active"] == len(first)
    assert len(ov["incidents"]) == len(first) and "roi" in ov and "stats" in ov


def test_estimate_roi_is_assumption_driven():
    """ROI＝情境假設估算：savings = n_critical × prevented_fraction × loss；assumptions 必透明（誠實標）。

    分母為**已關閉真實處置**（close_reason=='real'，紅隊 A17）→ 兩筆 real critical 計入、warning 不計。
    """
    inc = [
        {"severity": "critical", "close_reason": "real"},
        {"severity": "critical", "close_reason": "real"},
        {"severity": "warning", "close_reason": "real"},
    ]
    r = estimate_roi(inc, avg_loss_per_unplanned_stop=1_000_000, prevented_fraction=0.5)
    assert r["n_critical_events"] == 2
    assert r["assumed_prevented_stops"] == 1.0 and r["est_savings"] == 1_000_000
    assert "assumptions" in r and r["assumptions"]["prevented_fraction"] == 0.5


@pytest.mark.parametrize("name, window", [("synthetic", 30), ("tep", 60)])
def test_ingest_incident_anchor_is_model_product_and_uses_model_window(tmp_path, name, window):
    """WHY（P0-8／P0-9）：事件若錨在產品 B 的時段，工程師會查錯時段；寫死 window=60 會蓋掉模型自己的窗長。
    期望值改變（P1-M3）：改走自動監控同一條開案路徑（見 _open_from_timeline），每一件的最嚴重窗都要合格。"""
    kw = dict(seed=5, drift_strength=1.2) if name == "synthetic" else {}
    m = demo.build_and_save_model(name, models_dir=str(tmp_path), created_at="t", window=window, **kw)
    store = str(tmp_path / "inc.json")
    assert _open_from_timeline(m["bundle_path"], name, store, **kw)
    from health_index.adapters import registry
    ds, _ = registry.build(name, **kw)
    for inc in demo.event_overview(store)["incidents"]:
        s, e = inc["window"]
        assert e - s == window
        assert set(ds.frame["grade_label"].iloc[s:e]) == {"A"}
