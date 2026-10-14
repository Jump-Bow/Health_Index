"""P1-6 批次 B：自動監控記下換線回來的原因、即時線產線頁判定、待辦開案時加註（實作規格 docs/handoff/specs/P1-6-B.md；
設計 p1/reentry/design_final3.md §4.6、§5.3、§5.4）WHY 測試（Rule 9）。

WHY：資料流線的換線回來判定必須與同一份資料一次評分逐段相同（三處一致）；原因與停機門檻要記評分當下的值；待辦加註
只在開案時寫一次、只加在該段第一個持續異常；不知道就不判（不回填）。這些測試在下列情況必須失敗：累加器只在段起點
清空、不分機台、換 epoch 不承接；用目前門檻改寫已存段落；證據等級用目前模型；加註在併案時改寫或加在同段第二件；
舊分數被當成乾淨；累加或判定失敗讓評分、開案、產線頁失敗。

與既有測試的關係（使用者 2026-10-14 測試規則）：本檔只測本批新增的函式與分支（``reentry.fold``／``stamp``／
``reentries_from_scores``／``episode_note*``、``upsert_episode(reentry=…)``、``monitor`` 的累加與加註、畫面讀
``reentries``／加註）。規格 T-23 的 (a)（套用線沒有資料來源 → ``REENTRY_WORKSPACE_NOTE``）已由
``test_reentry_ui.py::test_tr18_no_training_rows_conflict_and_workspace_line`` 檢查，這裡不重寫，只寫 (b)(c) 的新分支。
"""
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from health_index.deploy import bundle as bundle_mod, demo, episodes, monitor, policy, reentry
from health_index.deploy.assets import AssetStore
from health_index.deploy.bundle import build_bundle
from health_index.deploy.events import Incident, IncidentStore
from health_index.deploy.ingest import SourceCatalog
from health_index.health import HealthIndex
from test_incident_episodes import _LINE, _NOW, _eps, _timeline
from test_ingest_file import CONTRACT, MAPPING
from test_monitor_static import _LATER, _run as _run_static, _setup
from test_monitor_stream import _BASE, DRIFT, FEATURES, T0, W, _env, _epochs, _rows, _run, _scores, _set_gap
from test_reentry import _T0, _frame, _items, _pts, _run_rows, syn  # noqa: F401（syn 是 pytest 夾具）

_VERIFIED_20 = {"available": True, "schema": 2, "recall_ok": True, "spc_blind": True, "drift_recall": 1.0,
                "drift": {"scored": 20, "single": 20, "windows": 20},
                "groups": {"outside": {"scored": 30, "single": 1, "persistent": 0, "eligible": 30}},
                "primary_group": "outside"}           # 驗收 20/20：最少 2 個時段就能寫「乾淨回來了」
_PM_MAPPING = {**MAPPING, "product_column": "grade", "mode_column": "mode"}


def _rows_of(*runs):
    """runs：(產品, 分鐘 range[, 偏移的分鐘 range[, 模式]])；每分鐘一列。"""
    out = []
    for prod, minutes, *rest in runs:
        drift = set(rest[0]) if rest else set()
        mode = rest[1] if len(rest) > 1 else "steady"
        out += [(i, prod, mode, i in drift) for i in minutes]
    return out


def _csv_pm(rows):
    """time,TI101,PI201,grade,mode。正常值取建模用的列 _BASE[3000 + 分鐘 % 300]（樣本內，避免正常段偶發超標；
    每個測試另有前置斷言鎖住每一窗的型態）；偏移＝TI101 加 DRIFT。"""
    lines = ["time,TI101,PI201,grade,mode"]
    for i, prod, mode, drift in rows:
        ti, pi = _BASE[3000 + i % 300]
        ti = ti + DRIFT if drift else ti
        lines.append(f"{(T0 + pd.Timedelta(minutes=i)).strftime('%Y-%m-%d %H:%M')},{ti:.6f},{pi:.6f},{prod},{mode}")
    return "\n".join(lines) + "\n"


def _save_pm_model(env, name):
    X = _BASE[3000:3300]
    b = build_bundle("A", HealthIndex().fit(X), list(FEATURES), golden=X, created_at=name, window=W,
                     compute_fwer=False)
    b.applicable_products = ["A"]        # 資料流評分只看 A（B、非穩態的列不適用）
    b.training_rows = list(range(0, W))  # 只給 score_timeline("st-…") 一次評分用：前 W 列＝資料開頭那段（本來就不判定）
    bundle_mod.save(b, str(Path(env.models) / name))
    return b


def _pm_line(env, name, *, model="a_v1.joblib", acceptance=None):
    p = demo.create_process(env.reg, display_name=name, dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    b = _save_pm_model(env, model)
    AssetStore(env.reg).record_build(p["id"], path=model, dataset="synthetic", golden_range=(3000, 3300),
                                     fingerprint_hi=b.fingerprint_hi, acceptance=acceptance,
                                     at="2026-01-01T00:00:00+08:00")
    folder = env.tmp / f"share_{p['id']}"
    folder.mkdir()
    cat = SourceCatalog(env.data)
    spec = cat.save_spec({"kind": "file", "title": f"{name}匯出檔",
                          "connection": {"folder": str(folder), "pattern": "L1*.csv",
                                         "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1,
                                                   "sheet": None}, "settle_seconds": 0},
                          "mapping": dict(_PM_MAPPING)}, by="王小明", reason="測試")
    bnd = cat.bind_line(env.reg, p["id"], spec["id"], machine="L1", start_after=None, contract=CONTRACT,
                        by="王小明", reason="開始自動監控")
    return SimpleNamespace(p=p, binding=bnd, folder=folder, key=monitor.line_key(policy.line_ref(p)), model=model)


def _pm_version(env, line, name, *, acceptance=None):
    b = _save_pm_model(env, name)
    return AssetStore(env.reg).record_build(line.p["id"], path=name, dataset="synthetic", golden_range=(3000, 3300),
                                            fingerprint_hi=b.fingerprint_hi, acceptance=acceptance,
                                            at="2026-02-01T00:00:00+08:00")


def _grow(env, line, rows, upto):
    """匯出檔（同一個檔逐輪長大）寫到分鐘 < upto，跑一輪自動監控。"""
    (line.folder / "L1.csv").write_bytes(_csv_pm([r for r in rows if r[0] < upto]).encode("utf-8"))
    rep = _run(env)
    assert rep.exit_code == 0, rep.lines
    return rep


def _view(env, line):
    return monitor.line_view(env.data, policy.line_ref(line.p), points=True, registry_path=env.reg)["stream"]


def _marks(view):
    """前置用：已評分窗的型態（'.' 未超標、'X' 超標、'U' 無法判讀），依時間。"""
    return "".join("U" if p["status"] == "unavailable" else ("X" if p["raw_alarm"] else ".")
                   for p in view["points"] if p["status"] != "not_applicable")


def _one_shot(env, line, gap=30.0):
    """同一份資料一次評分（與證據頁同一個 score_timeline）。"""
    return demo.score_timeline(str(Path(env.models) / line.model), f"st-{line.binding['stream_id']}",
                               stop_gap_minutes=gap, stop_gap_source="global")


def _same_windows(view, tl):
    """前置：資料流逐輪評分與一次評分逐窗相同（否則比判定沒有意義）。"""
    got = [(p["start"], p["status"], p["persisted_alarm"]) for p in view["points"] if p["status"] != "not_applicable"]
    want = [(p["start"], p["status"], p["persisted_alarm"]) for p in tl["all_points"]]
    assert got == want, "資料流與一次評分的窗不同：先確認上游（不是本批的問題就停下回報）"


def _cmp(items):
    return [(it["verdict"], it["reason"], it["causes"], it["gap_minutes"], it["prev_products"], it["prev_alarm"])
            for it in items]


_SCENARIO_ROWS = _rows_of(("A", range(0, 60)), ("B", range(60, 80)), ("A", range(80, 150), range(80, 100)),
                          ("B", range(150, 170)), ("A", range(170, 220)))   # 與 §7 行為驗證同一份資料


def _scenario(env, *, acceptance=_VERIFIED_20):
    """A 0–59、B 60–79、A 80–149（80–99 偏移）、B 150–169、A 170–219；分三輪（到 90、110、220）長大。"""
    line = _pm_line(env, "A 線", acceptance=acceptance)
    for upto in (90, 110, 220):
        _grow(env, line, _SCENARIO_ROWS, upto)
    return line


def _rebind(env, line):
    """T-24：改資料夾（D-7，接續的資料流）。照 test_monitor_stream._rebound 的寫法，但用帶產品欄、模式欄的對應。"""
    folder2 = env.tmp / "share_new"
    folder2.mkdir()
    cat = SourceCatalog(env.data)
    spec2 = cat.save_spec({"kind": "file", "title": "A 線新匯出檔",
                           "connection": {"folder": str(folder2), "pattern": "L1*.csv",
                                          "parse": {"encoding": "utf-8-sig", "delimiter": ",", "header_row": 1,
                                                    "sheet": None}, "settle_seconds": 0},
                           "mapping": dict(_PM_MAPPING)}, by="王小明", reason="測試")
    nb = cat.bind_line(env.reg, line.p["id"], spec2["id"], machine="L1", start_after=None, contract=CONTRACT,
                       by="王小明", reason="改資料夾", expected_revision=line.binding["revision"])
    assert nb["stream_id"] != line.binding["stream_id"] and nb["continues_from_ts"]
    return folder2


def _up(store, ep, *, reentry=None, model="v2"):
    """T-17：與 test_incident_episodes._upsert 相同的參數（line=_LINE、now=_NOW、停機門檻 30 分鐘全系統），多傳 reentry。"""
    h = ep["worst"]["health_index"]
    ev = {"key": f"static|{model}|ds", "model_version": model,
          "worst": {"start": ep["worst"]["start"], "end": ep["worst"]["end"]}}
    return store.upsert_episode(line=_LINE, kind="process", episode=ep, evidence=ev, severity="warning", health=h,
                                confidence=0.9, top_cause="TI101", top_contributors=[["TI101", 0.8]],
                                direction={"variable": "TI101", "z": 2.0}, n_layers_consistent=1,
                                data_product="A", source_mode="static", model_version=model, now=_NOW,
                                display_name=_LINE["display_name"], line_alive=None,
                                stop_gap={"minutes": 30, "source": "global", "policy_version": 0}, reentry=reentry)


_INFO = {"causes": ["product_change"], "prev_products": ["B"], "prev_product": "B", "gap_minutes": 1.0,
         "stop_gap_minutes": 30.0, "stop_gap_source": "global", "prev_alarm": False}


def _stream_seg(seg_start, ts0, info):
    """T-20：手造一段資料流已存分數（3 窗、都未超標）；ts／evaluated_at 是 UTC 字串，帶 segment_start_ts、epoch_id。
    info＝None → 不寫 segment_reentry 鍵（功能上線前的分數）。"""
    out = _pts("...", ts0=pd.Timestamp(ts0))
    for p in out:
        p.update(segment_start_ts=seg_start, new_segment=False, data_product="A", epoch_id="e1",
                 ts=pd.Timestamp(p["ts"]).tz_localize("UTC").isoformat(),
                 evaluated_at=pd.Timestamp(p["evaluated_at"]).tz_localize("UTC").isoformat())
        if info is not None:
            p["segment_reentry"] = dict(info)
    out[0]["new_segment"] = True
    return out


def _incidents(env):
    return IncidentStore(env.incidents).list()


def _process_cases(env):
    return sorted((it for it in _incidents(env) if it.get("kind", "process") == "process"),
                  key=lambda it: int(it["episode"]["start_row"]))


# ---------------------------------------------------------------- 純函式：累加器（§3.1 (1)–(4)）

A = lambda n, **k: dict(product="A", n=n, **k)  # noqa: E731
B = lambda n, **k: dict(product="B", n=n, **k)  # noqa: E731
C = lambda n, **k: dict(product="C", n=n, **k)  # noqa: E731

_FOLD_CASES = [
    ([A(30), B(10), A(30)], [0]),
    ([A(30), B(10), C(10), A(30)], [0]),
    ([A(30), A(30, gap=60)], [0]),
    ([A(30), A(30, gap=20), B(10), A(30)], [0]),
    ([A(30, mode="steady"), A(10, mode="maintenance"), A(30, mode="steady")], [0]),
    ([B(10), A(30), B(10), A(30)], [1]),
    ([A(30), C(30), A(30), C(30), B(10), C(30)], [0, 5]),
    ([A(30, machine="m1"), B(10, machine="m2", at=_T0 - pd.Timedelta(days=30)),
      A(30, machine="m1", at=_T0 + pd.Timedelta(minutes=90))], [0]),
    ([A(30, campaign="c1"), A(30, gap=60, campaign="c2")], [0]),
]


def _seg_of(spec, train_runs):
    f = _frame(spec)
    train = sorted(sum((_run_rows(spec, i) for i in train_runs), []))
    ids = demo._timeline_scope(SimpleNamespace(training_rows=train), f, 10, 30.0)["segments"]
    seg = np.where(ids >= 0, ids + 1, -1)
    starts = np.r_[True, ids[1:] != ids[:-1]]
    return f, train, ids, seg, starts


@pytest.mark.parametrize("case", range(len(_FOLD_CASES)))
def test_b_fold_matches_static_boundaries(case):
    """T-1 WHY：靜態與資料流共用 ``boundary_causes``、同格式 ``between``（設計 P-S8）；資料分幾次長大、存檔往返都
    不能改變原因。案例 4（前一段 A 段內 20 分鐘缺口）鎖住「每個可評分列都清空 between」（只在段起點清會算成 20 分鐘）；
    案例 8（機台交錯）鎖住「依機台分開累加」。"""
    spec, train_runs = _FOLD_CASES[case]
    f, train, ids, seg, starts = _seg_of(spec, train_runs)
    static = {it["start_row"]: it for it in _items(spec, train_runs)}
    acc = reentry.new_acc("s", next_row=0, known=True)
    records = []
    for cut in [c for c in (7, 20, 33, 41, 60, 61) if c < len(f)] + [len(f)]:
        records += reentry.fold(acc, f, seg, starts, 0, upto=cut, stop_gap_minutes=30.0, stop_gap_source="line")
        acc = json.loads(json.dumps(acc))  # 模擬存檔往返
    baseline_rows = {int(np.flatnonzero(ids == sid)[0]) for sid in set(ids[train].tolist()) if sid >= 0}
    folded = {r["row"]: r["reentry"] for r in records if r["reentry"] and r["row"] not in baseline_rows}
    assert set(folded) == set(static)  # 案例 8 兩邊都沒有回來段（同機台之間沒有換產品）；不分機台時資料流會多一筆
    for row, it in static.items():
        got = folded[row]
        assert got["causes"] == it["causes"] and got["prev_products"] == it["prev_products"]
        assert got["prev_product"] == it["prev_product"]
        assert got["gap_minutes"] == pytest.approx(it["gap_minutes"])
        assert got["stop_gap_minutes"] == 30.0 and got["prev_alarm"] is False
    assert all(r["known"] is True for r in records)
    if case == 3:
        (only,) = folded.values()
        assert only["gap_minutes"] == pytest.approx(3.0)


def test_b_fold_after_upgrade_is_unknown_until_a_scorable_row():
    """T-2 WHY：在評到一半的資料流上啟用時，不知道之前發生什麼就不判（D-4、Rule 12）；只要先看過一個可評分列，
    之後的段就能判。"""
    spec = [A(30), B(10), A(30)]
    f, _train, _ids, seg, starts = _seg_of(spec, [0])
    for nxt in (40, 35):
        acc = reentry.new_acc("s", next_row=nxt, known=False)
        out = reentry.fold(acc, f, seg, starts, 0, upto=70, stop_gap_minutes=30.0, stop_gap_source="line")
        assert {"row": 40, "known": False, "reentry": None} in out
        assert acc["current"] is None
    acc = reentry.new_acc("s", next_row=10, known=False)
    out = reentry.fold(acc, f, seg, starts, 0, upto=70, stop_gap_minutes=30.0, stop_gap_source="line")
    rec = next(r for r in out if r["row"] == 40)
    assert rec["known"] is True and rec["reentry"]["causes"] == ["product_change"]
    assert rec["reentry"]["prev_products"] == ["B"]


# ---------------------------------------------------------------- 資料流線（T-R19、T-R19b、T-R19c、T-R20、T-R3m）

def test_tr19_stream_matches_one_shot_score_timeline_while_data_grows(tmp_path, monkeypatch):
    """T-3（T-R19）WHY：三處一致（監控定稿 C1）——資料分次長大評分的判定、原因、中斷時間、之前產品必須與一次評分
    逐段相同；段落進行中依序呈現 insufficient(open) → clean(open) → drift_later。"""
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 60)), ("B", range(60, 80)), ("A", range(80, 150), range(110, 150)))
    _grow(env, line, rows, 90)
    view = _view(env, line)
    (it,) = view["reentries"]
    assert (it["verdict"], it["reason"]) == ("insufficient", "too_short") and it["open"] is True
    assert "（這段還在進行，之後可能改判）" in it["label"]
    _grow(env, line, rows, 110)
    (it,) = _view(env, line)["reentries"]
    assert it["verdict"] == "clean" and it["open"] is True
    _grow(env, line, rows, 150)
    view = _view(env, line)
    assert _marks(view)[6:] == "...XXXX"
    (it,) = view["reentries"]
    assert it["verdict"] == "drift_later" and it["onset_index"] == 3
    tl = _one_shot(env, line)
    _same_windows(view, tl)
    assert _cmp(view["reentries"]) == _cmp(tl["reentries"])
    for x in (view["reentries"][0], tl["reentries"][0]):
        assert x["causes"] == ["product_change"] and x["prev_products"] == ["B"] and x["gap_minutes"] == 1.0


def test_tr19_residual_code_never_changes_once_seen(tmp_path, monkeypatch):
    """T-4（T-R19 後半）WHY：判定代碼 residual 只取決於持續告警之前的窗，對已存分數不會變回其他代碼（設計 §2.5）。"""
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 60)), ("B", range(60, 80)), ("A", range(80, 140), range(80, 100)))
    _grow(env, line, rows, 100)
    (it,) = _view(env, line)["reentries"]
    assert it["verdict"] == "residual" and it["reason"] == "onset_in_reentry"
    _grow(env, line, rows, 140)
    (it,) = _view(env, line)["reentries"]
    assert it["verdict"] == "residual" and it["recovered"] is True and it["cleared_index"] == 2


def test_tr19b_between_is_cleared_at_every_scorable_row(tmp_path, monkeypatch):
    """T-5（T-R19b）WHY：只在段起點清空累加器時，前一段 A 段內 21 分鐘的缺口會被算成「資料中斷 21 分鐘」（R2-S5）。"""
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 30)), ("A", range(50, 80)), ("B", range(80, 100)), ("A", range(100, 140)))
    _grow(env, line, rows, 140)
    view = _view(env, line)
    (it,) = view["reentries"]
    assert it["gap_minutes"] == 1.0
    tl = _one_shot(env, line)
    _same_windows(view, tl)
    assert view["reentries"][0]["gap_minutes"] == tl["reentries"][0]["gap_minutes"]


def test_tr19c_threshold_change_keeps_the_threshold_used_at_the_time(tmp_path, monkeypatch):
    """T-6（T-R19c）WHY：已存段落保留當時門檻，畫面要註明，不能讓人以為是錯（S2-S10）。"""
    from frontend import workbench as wb
    from test_line_page_l1 import _text
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 60)), ("A", range(105, 165)), ("A", range(165, 195)))
    _grow(env, line, rows, 165)
    # 驗證者變異 M16：門檻還沒改時（當時＝目前）照原句，不寫「依當時…，目前…」（不讓人以為門檻改過）
    (it0,) = _view(env, line)["reentries"]
    assert it0["stop_gap_now"] == it0["stop_gap_minutes"] == 30.0  # 前置：資料流線帶了目前門檻、而且相同
    assert "（停機或資料沒收到；全系統預設停機門檻 30 分鐘）" in reentry.cause_text(it0)
    assert "目前" not in reentry.cause_text(it0)
    _set_gap(env, line, 120)
    _grow(env, line, rows, 195)
    view = _view(env, line)
    items = view["reentries"]
    assert len(items) == 1
    it = items[0]
    assert it["causes"] == ["stop"] and it["gap_minutes"] == 46.0
    assert it["stop_gap_minutes"] == 30.0 and it["stop_gap_source"] == "global"
    want = "依當時全系統預設停機門檻 30 分鐘，目前 120 分鐘"
    assert want in reentry.cause_text(it)
    assert len(_one_shot(env, line, 30)["reentries"]) == 1
    assert _one_shot(env, line, 120)["reentries"] == []  # 同一份資料用新門檻一次評分就沒有這段——差異是預期的
    rt = {"reentries": items, "reentry_evidence": view["reentry_evidence"], "persistence_k": 2, "window": W}
    assert want in _text(wb.reentry_block(rt))


@pytest.mark.parametrize("v2_acceptance", [None, {**_VERIFIED_20, "drift": {"scored": 30, "single": 30, "windows": 30}}],
                         ids=["v2_unverified", "v2_verified_30"])
def test_tr20_stop_between_rounds_and_epoch_changes(tmp_path, monkeypatch, v2_acceptance):
    """T-7（T-R20 a–d）WHY：兩輪之間的停機用本線門檻判成 stop；換模型、改門檻是評分口徑改變，不產生回來段（D-14、
    addendum ②）；判定碼與證據等級用回歸期第一個時段那個 epoch 的 v1，不用目前的 v2（D-5、S2-S4）。

    主代理裁定 (B)（2026-10-14，P1-6 B 收尾；使用者 Q-R7「把握夠高才說乾淨」）：一段由多個模型版本評分時，「乾淨回來了」
    的措辭要用這段**所有**評分模型中最保守的那個——前 3 個時段由驗收 20/20 的 v1 評、之後由**未驗證**的 v2 評的段，
    畫面（標籤、統計列、表格顏色）不得寫「乾淨回來了」，要寫是哪個版本、為什麼；判定碼（clean、clean_verified）不改。
    反向對照：v2 也驗收過（30/30，證據與 v1 不同但同樣允許）時照寫「乾淨回來了」——鎖住「只有不允許的模型才擋」，
    不是「換過模型就一律不說乾淨」。（本條原本斷言這一段寫「乾淨回來了」，依裁定 (B) 改期望值。）"""
    from dash import html
    from frontend import workbench as wb
    from test_line_page_l1 import _find, _text
    from test_reentry_ui import _rows as _ui_rows
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線", acceptance=_VERIFIED_20)
    rows = _rows_of(("A", range(0, 60)), ("A", range(105, 195)))
    _grow(env, line, rows, 60)
    _grow(env, line, rows, 135)
    _pm_version(env, line, "a_v2.joblib", acceptance=v2_acceptance)
    _grow(env, line, rows, 165)
    _set_gap(env, line, 120)
    _grow(env, line, rows, 195)
    view = _view(env, line)
    items = view["reentries"]
    assert len(items) == 1
    it = items[0]
    assert it["start_ts"] == "2026-10-07T17:45:00+00:00"
    assert it["causes"] == ["stop"] and it["gap_minutes"] == 46.0 and it["stop_gap_minutes"] == 30.0
    blocked = v2_acceptance is None
    assert view["reentry_evidence"]["level"] == ("unverified" if blocked else "verified")  # 前置：目前模型 v2
    assert _marks(view) == "." * 15
    assert it["verdict"] == "clean" and it["grade"] == "clean_verified"           # 判定碼依 v1（D-5），不改
    assert it["evidence"]["level"] == "verified" and it["evidence"]["scored"] == 20  # 這一列用的證據是 v1 的
    assert "本段跨 2 個模型版本（第 4 段起改用 v2）" in it["label"]
    why = "本段有部分時段由 v2 評分，這個版本抓偏移的能力未驗證"
    block = wb.reentry_block({**view, "persistence_k": 2}, stream=True)
    t = _text(block)
    color = [s.style["color"] for s in _find(_ui_rows(block)[0], html.Span) if s.children == it["label_short"]]
    if blocked:
        assert it["label_short"] == reentry.NOT_SEEN and why in it["label"]
        assert "看起來像這樣的機率" not in it["label"]  # 不寫 v1 自己「漏看機率不到 5%」的估計（會與結論矛盾）
        assert "乾淨回來了 0、沒看到持續偏移 1" in t and color == [wb.GRAY]
    else:
        assert it["label_short"] == reentry.CLEAN and why not in it["label"] and "本段有部分時段由" not in it["label"]
        assert "乾淨回來了 1、沒看到持續偏移 0" in t and color == [wb.GREEN]


def test_tr20_threshold_change_during_b_still_judges_the_return_to_a(tmp_path, monkeypatch):
    """T-8（T-R20 e）WHY：累加器必須跨 epoch 承接（設計 §4.6 末句）；不承接時回到 A 的那一段變成「不知道」而漏判。"""
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 60)), ("B", range(60, 90)), ("A", range(90, 130)))
    _grow(env, line, rows, 90)
    _set_gap(env, line, 120)
    _grow(env, line, rows, 130)
    items = _view(env, line)["reentries"]
    assert len(items) == 1
    assert items[0]["causes"] == ["product_change"] and items[0]["prev_products"] == ["B"]
    assert items[0]["stop_gap_minutes"] == 120.0  # 起點在新門檻的 epoch 才判


def test_tr3m_maintenance_return_is_nonsteady_and_carries_prev_alarm(tmp_path, monkeypatch):
    """T-9（T-R3m＋§5.4）WHY：維修型回歸（監控批次 4 的非穩態不適用之後）；換線前已有沒解除的持續異常時不能把責任
    推給換線（§5.4）。回來段若是 clean，``verdict_text`` 本來就不寫那一句，所以情境是回來後偏移仍在。"""
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 60), range(40, 60)), ("A", range(60, 80), (), "maintenance"),
                    ("A", range(80, 120), range(80, 120)))
    _grow(env, line, rows, 120)
    view = _view(env, line)
    assert _marks(view) == "....XXXXXX"
    (it,) = view["reentries"]
    assert (it["verdict"], it["reason"]) == ("residual", "onset_in_reentry")
    assert it["causes"] == ["nonsteady"] and it["prev_products"] == [] and it["gap_minutes"] == 1.0
    assert it["prev_alarm"] is True
    assert "換線前做 A 時已經有持續異常，換線回來後仍在，不一定是換線造成的。" in it["label"]
    assert "復歸程序" not in it["label"]
    tl = _one_shot(env, line)
    _same_windows(view, tl)
    assert _cmp(view["reentries"]) == _cmp(tl["reentries"])


# ---------------------------------------------------------------- 待辦加註（T-R21）與不回填（T-R22）

def test_tr21_case_note_written_once_only_on_the_first_episode(tmp_path, monkeypatch):
    """T-10（T-R21）WHY：判定不另開案（P1-2）；加註只寫一次、冪等、可追溯當時門檻；同段之後的異常、很晚才開始的異常
    不誤導（S2-M3）。"""
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 60)), ("B", range(60, 80)),
                    ("A", range(80, 310), list(range(80, 100)) + list(range(280, 300))), ("B", range(310, 330)),
                    ("A", range(330, 410), range(380, 400)), ("B", range(410, 430)),
                    ("A", range(430, 500), range(470, 490)))
    _grow(env, line, rows, 500)
    view = _view(env, line)
    assert _marks(view) == ("......" + "XX" + "." * 18 + "XX" + "." + "....." + "XX" + "." + "...." + "XX" + ".")
    cases = _process_cases(env)
    assert [int(c["episode"]["start_row"]) for c in cases] == [80, 280, 380, 470]
    by = {int(c["episode"]["start_row"]): c for c in cases}
    assert sum(1 for c in cases if c.get("reentry") is not None) == 2
    want = {"verdict": "residual", "reason": "onset_in_reentry", "causes": ["product_change"], "prev_products": ["B"],
            "onset_index": 0, "confirm_index": 1, "stop_gap_minutes": 30.0, "stop_gap_source": "global",
            "prev_alarm": False}
    assert want.items() <= by[80]["reentry"].items()
    assert by[470]["reentry"]["verdict"] == "drift_later" and by[470]["reentry"]["onset_index"] == 4
    assert by[280].get("reentry") is None and by[380].get("reentry") is None
    raw = Path(env.incidents).read_bytes()
    assert _run(env).exit_code == 0
    assert Path(env.incidents).read_bytes() == raw and len(_incidents(env)) == len(cases)
    before = {int(c["episode"]["start_row"]): c.get("reentry") for c in cases}
    _set_gap(env, line, 120)
    assert _run(env).exit_code == 0
    after = _process_cases(env)
    assert len(after) == len(cases)
    assert {int(c["episode"]["start_row"]): c.get("reentry") for c in after} == before


@pytest.mark.parametrize("cut", [110, 80])
def test_tr22_scores_without_causes_are_not_judged_or_backfilled(tmp_path, monkeypatch, cut):
    """T-11（T-R22）WHY：不回填；沒有原因的分數不能被說成乾淨或「沒有回來段」（Rule 12）；升級後新出現的回來段要照常
    判定。

    cut＝升級（功能上線）時資料流已評到第幾列。cut＝80（驗證者變異 M1）：升級後第一個可評分列（第 80 列，B 之後回到 A）
    **正好是段起點**——不知道升級前發生什麼，這一段要標成「不知道」（不寫 ``segment_reentry`` 鍵、計入「另有 N 段…」），
    不能寫成 None（＝確定不是回來段，會從畫面消失；``_reentry_fold`` 若在評到一半的資料流上把累加器當成「從頭折疊過來」
    就會這樣）。cut＝110 時第一個可評分列在段中間，看過它之後的段就能判。"""
    from frontend import workbench as wb
    from test_line_page_l1 import _text
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 60)), ("B", range(60, 80)), ("A", range(80, 130)), ("B", range(130, 150)),
                    ("A", range(150, 180)))
    _grow(env, line, rows, cut)
    con = sqlite3.connect(Path(env.data) / "catalog.sqlite3")
    try:
        con.execute("UPDATE monitor_scores SET body = json_remove(body, '$.segment_reentry')")
        con.execute("UPDATE monitor_state SET carry = json_remove(carry, '$.reentry_acc')")
        con.commit()
    finally:
        con.close()
    view = _view(env, line)
    before = 2 if cut == 110 else 1
    assert view["reentries"] == [] and view["reentry_unknown"] == before
    t = _text(wb.reentry_block({**view, "persistence_k": 2}, stream=True))
    assert f"另有 {before} 段開始時沒有記錄換線原因（這個功能上線前就已開始，或當時記錄失敗），不判定、也不回填。" in t
    for word in ("共 0 次", "這段資料沒有換線回來的段落", "乾淨回來了", "沒看到持續偏移"):
        assert word not in t
    _grow(env, line, rows, 180)
    view = _view(env, line)
    (it,) = view["reentries"]
    assert it["prev_products"] == ["B"] and view["reentry_unknown"] == 2
    seg80 = [b for e in _epochs(env, line.key) for b in _scores(env, e["id"]) if 80 <= int(b["start"]) < 130]
    assert seg80 and all("segment_reentry" not in b for b in seg80)  # 不知道＝沒有鍵，不是 None


# ---------------------------------------------------------------- static 線（轉存原因、加註）

def test_b_stored_static_scores_rebuild_the_same_judgement(syn):
    """T-12 WHY：static 線開案時讀的是已存分數；從已存分數重建的判定必須與 ``score_timeline`` 當下的一樣，否則加註與
    畫面不一致。"""
    fields = ("segment", "verdict", "reason", "causes", "prev_products", "prev_alarm", "onset_index", "confirm_index",
              "n_evaluable", "episode")
    for seed in (0, 1):
        _m, tl = syn[seed]
        assert tl["reentries"] and any(it["verdict"] == "residual" for it in tl["reentries"])
        pts = episodes.timeline_points(tl)
        reentry.stamp_segments(pts, tl["reentries"])
        res = reentry.reentries_from_scores(pts, k=tl["persistence_k"], evidence=tl["reentry_evidence"], stream=False)
        assert res["unknown_segments"] == 0
        assert [tuple(it[f] for f in fields) for it in res["items"]] == \
            [tuple(it[f] for f in fields) for it in tl["reentries"]]


def test_b_static_monitor_stamps_causes_and_notes_the_case(tmp_path, monkeypatch):
    """T-13 WHY：static 轉存補原因（§4.6）——第一輪之後任何一輪開案都讀得到原因；重跑冪等。"""
    tl = _timeline("NNNNXAANNN")
    tl["reentries"] = [{"segment": 1, "causes": ["product_change"], "prev_products": ["B"], "prev_product": "B",
                        "gap_minutes": 1.0, "stop_gap_minutes": 30.0, "stop_gap_source": "global", "prev_alarm": False}]
    s = _setup(tmp_path, monkeypatch, tl)
    _run_static(s)
    bodies = [json.loads(b) for (b,) in _rows(SimpleNamespace(data=s.data), "SELECT body FROM monitor_scores")]
    seg1 = [b for b in bodies if b.get("segment") == 1]
    others = [b for b in bodies if b.get("segment") != 1]
    assert seg1 and others and any(b.get("status") == "not_applicable" for b in others)
    assert all(b["segment_reentry"]["causes"] == ["product_change"] for b in seg1)
    assert all(b["segment_reentry"] is None for b in others)
    (case,) = s.inc.list()
    want = {"verdict": "residual", "reason": "onset_in_reentry", "prev_products": ["B"], "product": "A"}
    assert want.items() <= case["reentry"].items()
    raw = s.path.read_bytes()
    _run_static(s, now=_LATER)
    assert s.path.read_bytes() == raw


def test_b_static_without_judgement_stores_unknown_not_none(tmp_path, monkeypatch):
    """T-13b WHY：``score_timeline`` 沒有判定（沒有訓練列、停機門檻衝突）時是「不知道」，不能存成「確定不是回來段」
    （D-1、Rule 12），否則之後讀已存分數的人（C2、產線頁）會被誤導。（防退化：現況本來就不寫這個鍵。）"""
    tl = _timeline("NNNNXAANNN")
    tl["reentries"] = []
    tl["reentry_unavailable"] = "no_training_rows"
    s = _setup(tmp_path, monkeypatch, tl)
    _run_static(s)
    bodies = [json.loads(b) for (b,) in _rows(SimpleNamespace(data=s.data), "SELECT body FROM monitor_scores")]
    assert bodies and all("segment_reentry" not in b for b in bodies)
    cases = [it for it in s.inc.list() if it.get("kind", "process") == "process"]
    assert len(cases) == 1 and cases[0].get("reentry") is None


def test_b_recovered_and_case_cleared_point_at_the_same_window(tmp_path, monkeypatch):
    """T-14 WHY：畫面「告警已解除」與待辦「異常已解除」是同一條規則（設計 §2.2 ``recovered``、§13-3 NOT VERIFIED 項）。"""
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 60)), ("B", range(60, 80)), ("A", range(80, 140), range(80, 100)))
    _grow(env, line, rows, 140)
    view = _view(env, line)
    it = view["reentries"][0]
    assert it["recovered"] is True
    p = next(x for x in view["points"] if x.get("ts") == it["cleared_ts"])
    case = _incidents(env)[0]
    assert episodes.to_utc(p["end_ts"]) == episodes.to_utc(case["episode"]["cleared_ts"])


# ---------------------------------------------------------------- 加註純函式（§3.1 (10)–(12)）

def _item(pattern):
    pts = _pts(pattern)
    it = {**reentry.judge(pts, k=2), "k": 2, "causes": ["product_change"], "prev_products": ["B"], "product": "A",
          "prev_product": "B", "start_ts": pts[0]["ts"], "stop_gap_minutes": 30.0, "stop_gap_source": "line",
          "prev_alarm": False, "gap_minutes": 1.0}
    it["episode"] = reentry.first_episode(pts)
    eps = episodes.incident_episodes([{**p, "start_ts": p["ts"], "end_ts": p["evaluated_at"], "new_segment": False}
                                      for p in pts], "process")
    return it, eps


def _note(pattern):
    it, eps = _item(pattern)
    return reentry.episode_note(it, eps[0])


def test_b_episode_note_only_for_the_first_episode_within_the_horizon():
    """T-15 WHY：只加在該段第一個持續異常期間；drift_later 起點在第 5 個時段之後不加（設計 §5.3）。"""
    n = _note("XX...")
    assert (n["verdict"], n["reason"], n["onset_index"], n["confirm_index"]) == ("residual", "onset_in_reentry", 0, 1)
    n = _note("X.XX..")
    assert n["reason"] == "early_single" and n["first_single_index"] == 0
    n = _note("....XX.")
    assert n["verdict"] == "drift_later" and n["onset_index"] == 4
    assert _note(".....XX.") is None
    it, eps = _item("XX" + "." * 11 + "XX.")
    assert reentry.episode_note(it, eps[0]) is not None and reentry.episode_note(it, eps[1]) is None
    for pattern in (".....", "X...."):
        it, _ = _item(pattern)
        ep = {"start_ts": _pts(pattern)[0]["ts"], "start_row": 0}
        assert it["verdict"] not in ("residual", "drift_later")
        assert reentry.note_for_episode([it], ep) is None
    it_clean, _ = _item("....")
    it_res, eps_res = _item("XX...")
    assert reentry.note_for_episode([it_clean, it_res], eps_res[0])["verdict"] == "residual"


def test_b_episode_note_text():
    """T-16 WHY：卡片上的句子只寫事實、帶當時門檻；換線前已有異常時不建議查復歸程序（§5.4、§8.3）；設計沒列的「第 2 個
    時段起」句型（D-13）也要鎖住字面；欄位不全、代碼不認得要丟例外，不拼湊句子（Rule 12）。"""
    r = _note("XX...")
    e = _note("X.XX..")
    d = _note("....XX.")
    s = {**r, "causes": ["stop"], "prev_products": [], "stop_gap_minutes": 240.0, "stop_gap_source": "line"}
    p = {**r, "prev_alarm": True, "prev_product": "C"}
    tw = {**r, "since_ts": "2026-10-07T17:20:00+00:00"}
    assert reentry.episode_note_text(tw) == ("發生在換線回來的那一段（由 B 換回 A，10/08 01:20 起，台灣時間；回來後第 1 個時段"
                                             "就超標）。建議先查換線／維修後的復歸程序。")
    assert reentry.episode_note_text(e) == ("發生在換線回來的那一段（由 B 換回 A，01/01 00:00 起，資料未標時區；回來第 1 個時段"
                                            "單次超標，第 4 個時段確認持續）。換線復歸程序與當下設備都要查。")
    assert reentry.episode_note_text(d) == ("發生在換線回來的那一段（由 B 換回 A，01/01 00:00 起，資料未標時區；回來後前 2 個"
                                            "時段沒有超標，第 6 個時段、約 59 分鐘後確認持續）。無法判斷是否與換線有關。")
    assert reentry.episode_note_text(s) == ("發生在換線回來的那一段（停機後回來，01/01 00:00 起，資料未標時區；回來後第 1 個"
                                            "時段就超標）（依當時本線停機門檻 240 分鐘判斷）。建議先查換線／維修後的復歸程序。")
    tp = reentry.episode_note_text(p)
    assert tp == ("發生在換線回來的那一段（由 B 換回 A，01/01 00:00 起，資料未標時區；回來後第 1 個時段就超標）。"
                  "換線前做 C 時已經有持續異常，換線回來後仍在，不一定是換線造成的。")
    assert "復歸程序" not in tp
    assert reentry.episode_note_text(r).startswith("發生在換線回來的那一段（由 B 換回 A，01/01 00:00 起，資料未標時區；")
    o = _note(".XX..")
    assert (o["verdict"], o["reason"], o["onset_index"], o["confirm_index"]) == ("residual", "onset_in_reentry", 1, 2)
    assert reentry.episode_note_text(o) == ("發生在換線回來的那一段（由 B 換回 A，01/01 00:00 起，資料未標時區；回來後第 2 個"
                                            "時段起超標）。建議先查換線／維修後的復歸程序。")
    with pytest.raises((ValueError, KeyError, TypeError)):
        reentry.episode_note_text({"verdict": "residual"})
    with pytest.raises((ValueError, KeyError, TypeError)):
        reentry.episode_note_text({**r, "verdict": "clean"})


def test_b_upsert_writes_the_note_only_when_created(tmp_path):
    """T-17 WHY：加註只在開案時寫一次；併案、重算不改、不影響冪等與去重（設計 §5.3、D-19）；舊待辦照讀。"""
    path = tmp_path / "incidents.json"
    s = IncidentStore(str(path))
    ep = _eps("NAAN")[0]
    note = {"verdict": "residual", "reason": "onset_in_reentry", "causes": ["product_change"], "prev_products": ["B"],
            "product": "A", "onset_index": 0, "confirm_index": 1, "k": 2, "since_ts": ep["start_ts"]}
    rec, outcome = _up(s, ep, reentry=note)
    assert outcome == "created" and rec["reentry"] == note
    _rec, outcome = _up(s, ep, reentry={**note, "verdict": "drift_later"})
    assert outcome == "unchanged" and s.list()[0]["reentry"] == note
    _rec, outcome = _up(s, ep, reentry=None, model="v3")
    assert outcome == "merged" and s.list()[0]["reentry"] == note
    items = json.loads(path.read_text(encoding="utf-8"))
    items[0].pop("reentry")
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    _rec, outcome = _up(s, ep, reentry=note)
    assert outcome == "unchanged"
    stored = json.loads(path.read_text(encoding="utf-8"))[0]
    assert "reentry" not in stored
    assert Incident(**stored).reentry is None


# ---------------------------------------------------------------- 畫面（產線頁、待辦卡片）

def test_b_line_page_shows_stream_reentries_todo_and_marks(tmp_path, monkeypatch):
    """T-18 WHY：產線頁要真的顯示即時線的判定與待辦欄（不能停在「沒有判定資料」）；證據等級要讀登錄（驗收 20/20 才寫得
    出「乾淨回來了」）；起點標註與它所在的橫軸同一個時區口徑（A3 已知限制）；即時線不能寫與事實不符的「建模用的正常
    基準段」。"""
    from dash import html
    from frontend import demo_app as ui, fleet, workbench as wb
    from test_line_page_l1 import _find, _point_ui, _text
    env = _env(tmp_path, monkeypatch)
    line = _scenario(env)
    _point_ui(monkeypatch, env.reg, env.models, env.incidents, env.data)
    bundle = fleet.line_bundle(env.reg, env.models, env.data, line.p["id"])
    status, fig, _ymap, _pts_ = ui._run("fleet", bundle, None, W)
    t = _text(status)
    assert wb.REENTRY_NO_DATA not in t
    assert ("共 2 次換線回來：乾淨回來了 1、沒看到持續偏移 0、還留著偏移 0、回來時有偏移、告警已解除 1、較晚才確認偏移 0、"
            "較晚才確認、告警已解除 0、無法判定 0。") in t
    tables = [x for x in _find(status, html.Table) if "回來的時間" in _text(x)]
    assert len(tables) == 1
    assert "待辦" in _text(_find(tables[0], html.Thead))
    tt = _text(tables[0])
    for word in ("10/08 02:50 起（台灣時間）", "乾淨回來了", "10/08 01:20 起（台灣時間）", "由 B 換回 A",
                 "回來時有持續偏移，第 3 段起告警已解除（偏移不一定已消失）",
                 "待辦 #INC-0001（異常已於 10/08 01:49 解除，台灣時間；請確認後結案）"):
        assert word in tt, word
    assert fig.layout.xaxis.title.text == "時間（台灣時間）"
    ann = [a for a in fig.layout.annotations if a.text == "由 B 換回 A 01:20（台灣時間）"]
    assert len(ann) == 1
    lines = [s for s in fig.layout.shapes if s.type == "line" and s.x0 == ann[0].x]
    assert lines and lines[0].x0 == "2026-10-08 01:20:00"
    assert "建模用的正常基準段不判定。" not in t


def test_b_case_card_shows_the_note(tmp_path, monkeypatch):
    """T-19 WHY：加註要到得了卡片；舊待辦（功能上線前、沒有 reentry 鍵）照常顯示、沒有加註。"""
    from dash import html
    from frontend import workbench as wb
    from test_line_page_l1 import _find, _text
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線", acceptance=_VERIFIED_20)
    IncidentStore(env.incidents).open_incident(product=line.p["id"], window=[0, 10], health=0.3, confidence=0.9,
                                               top_cause="TI101", detected_at="2026-10-08T00:05:00+08:00")
    items = json.loads(Path(env.incidents).read_text(encoding="utf-8"))
    for it in items:
        it.pop("reentry", None)
    Path(env.incidents).write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    for upto in (90, 110, 220):
        _grow(env, line, _SCENARIO_ROWS, upto)
    node = wb.event_list({"incidents": IncidentStore(env.incidents).list()}, {line.p["id"]: "A 線"}, status="all")
    text = _text(node)
    want = "發生在換線回來的那一段（由 B 換回 A，10/08 01:20 起，台灣時間；回來後第 1 個時段就超標）。建議先查換線／維修後的復歸程序。"
    assert text.count(want) == 1
    assert "INC-0001" in text and "INC-0002" in text
    old = next(a for a in _find(node, html.Article) if "INC-0001" in _text(a))
    assert "發生在換線回來的那一段" not in _text(old)


def test_b_truncated_and_unknown_segments_are_counted_not_judged(tmp_path, monkeypatch):
    """T-20 WHY：只讀到一部分窗的段不能判（會把「較晚才確認」算成「還留著」）；不知道原因、範圍外的段要計數**並寫在
    畫面上**，不能消失（D-4、Rule 12）。

    後半（驗證者變異 M5／M22）：監控兩處讀分數時都有下限——產線頁只讀最近 ``STREAM_VIEW_DAYS`` 天、開案同步只讀回看
    範圍（``_stream_since``）；兩處都要把這個下限傳給判定。沒傳時，開始於下限之前的回來段只用後半段的窗判：產線頁會多出
    一筆錯的判定，開案會把「回來很久之後才開始」的異常加註成「發生在換線回來的那一段」。"""
    from frontend import workbench as wb
    from test_line_page_l1 import _text
    points = (_stream_seg("2026-10-01T00:00:00+00:00", "2026-10-01 00:00", None)
              + _stream_seg("2026-10-01T01:00:00+00:00", "2026-10-01 01:00", _INFO)
              + _stream_seg("2026-10-02T00:00:00+00:00", "2026-10-02 00:00", _INFO))
    ev = reentry.evidence_of(None)
    r = reentry.reentries_from_scores(points, k=2, evidence=ev, stream=True, complete_after="2026-10-01T12:00:00+00:00")
    assert (r["unknown_segments"], r["truncated_segments"], len(r["items"])) == (1, 1, 1)
    assert r["items"][0]["start_ts"] == "2026-10-02T00:00:00+00:00" and r["items"][0]["open"] is True
    assert [p["reentry_group"] for p in points] == [0, 0, 0, 1, 1, 1, 2, 2, 2]
    assert len(reentry.reentries_from_scores(points, k=2, evidence=ev, stream=True)["items"]) == 2
    na = dict(points[-1], status="not_applicable", start=999)
    assert reentry.reentries_from_scores(points + [na], k=2, evidence=ev, stream=True)["items"][-1]["open"] is False
    t = _text(wb.reentry_block({"reentries": [], "reentry_truncated": 1, "days": 30, "persistence_k": 2, "window": W},
                               stream=True))
    assert "另有 1 段換線回來的段落開始於顯示範圍（最近 30 天）之前，這裡不判定。" in t
    assert "這段資料沒有換線回來的段落" not in t
    # 監控：顯示範圍與回看範圍縮成約 1 小時（照實際 30 天要上萬列），回來段（第 80 列起）開始於兩者之前
    env = _env(tmp_path, monkeypatch)
    monkeypatch.setattr(monitor, "STREAM_VIEW_DAYS", 60 / 1440)
    monkeypatch.setattr(monitor, "LOOKBACK", pd.Timedelta(minutes=30).to_pytimedelta())
    line = _pm_line(env, "A 線")
    rows = _rows_of(("A", range(0, 60)), ("B", range(60, 80)), ("A", range(80, 240), range(200, 220)))
    _grow(env, line, rows, 150)
    _grow(env, line, rows, 240)
    view = _view(env, line)
    assert _marks(view).endswith("...XX..")  # 前置：回來後第 13 個時段才開始偏移（整段看是較晚才確認、不加註）
    assert view["reentries"] == [] and view["reentry_truncated"] == 1
    (case,) = _process_cases(env)
    assert int(case["episode"]["start_row"]) == 200 and case.get("reentry") is None


# ---------------------------------------------------------------- 失敗不擴散（D-10）

@pytest.mark.parametrize("fail", ["fold", "fold_window"])
def test_b_fold_failure_never_stops_scoring_or_cases(tmp_path, monkeypatch, fail):
    """T-21 WHY：換線原因只是附加資訊，累加失敗不得讓評分與開案停下（D-10）；失敗後累加器是「不知道」。

    fail＝"fold_window"（驗證者變異 M7）：第一段分數**已經寫上**原因之後才失敗——這一輪寫到一半的原因要整批拿掉，
    不能留下「累加器失敗前算的、之後不再更新」的半套原因（這一輪的段一律當「不知道」）。"""
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")

    def boom(*a, **k):
        raise RuntimeError("故意")
    monkeypatch.setattr(reentry, fail, boom)
    stamped = []
    real_stamp = reentry.stamp

    def spy(body, acc):
        real_stamp(body, acc)
        stamped.append(reentry.BOUNDARY_KEY in body)
    monkeypatch.setattr(reentry, "stamp", spy)
    _grow(env, line, _rows_of(("A", range(0, 60), range(40, 60))), 60)
    assert stamped == ([] if fail == "fold" else [True])  # 前置：fold_window 那一例是先寫上原因、之後才失敗
    (ep,) = _epochs(env, line.key)
    scores = _scores(env, ep["id"])
    assert len(scores) == 6 and all("segment_reentry" not in b for b in scores)
    cases = _incidents(env)
    assert len(cases) == 1 and cases[0].get("reentry") is None
    (carry,) = _rows(env, "SELECT carry FROM monitor_state WHERE epoch_id=?", ep["id"])[0]
    assert json.loads(carry)["reentry_acc"]["known"] is False


def test_b_view_failure_is_disclosed(tmp_path, monkeypatch):
    """T-22 WHY：判定失敗要講出來，不能讓分數一起消失、也不能寫成「沒有判定資料」（Rule 12）。"""
    from frontend import workbench as wb
    from test_line_page_l1 import _text
    env = _env(tmp_path, monkeypatch)
    line = _scenario(env)

    def boom(*a, **k):
        raise RuntimeError("故意")
    monkeypatch.setattr(reentry, "reentries_from_scores", boom)
    view = _view(env, line)
    assert view["points"] and "reentries" not in view
    assert view["reentry_error"] == "RuntimeError: 故意"
    assert "換線回來的判定暫時無法計算（RuntimeError: 故意）；分數與待辦照常。" in _text(wb.reentry_block({**view}))


def test_b_applied_line_with_a_source_says_only_the_archived_report_is_not_judged():
    """T-23 WHY：D2b 線（套用版本又綁了資料來源）下方即時資料流會判定，上方不能再說「暫時不判定」（D-11）。
    （沒有資料來源的套用線仍寫原句：已由 test_reentry_ui::test_tr18_no_training_rows_conflict_and_workspace_line 檢查，
    這裡不重寫。）"""
    from frontend import fleet, workbench as wb
    from test_line_page_l1 import _text
    report = {"title": "報告", "id": "r", "created_at": "2026-10-01T00:00:00+00:00",
              "results": {"reference": {"points": []}}, "artifacts": {"reference": {"id": "m", "sha256": "x"}},
              "limitations": []}
    view = {"binding": {"revision": 2, "created_at": "2026-10-01T00:00:00+00:00",
                        "approval": {"actor": "王小明", "note": "n"}, "id": "b",
                        "evidence": {"kind": "validation", "id": "r", "role": "reference"}}, "report": report}
    compat = _text(fleet.detail_panel({"workspace_view": view, "process_id": "P",
                                       "realtime": {"unavailable": "x", "live": True}}))
    deferred = _text(fleet.detail_panel({
        "workspace_view": view, "process_id": "P", "deferred": True,
        "asset": {"stream": True, "status": "healthy", "health": .9, "display_name": "P"},
        "realtime": fleet._deferred_realtime({"stream": True, "status": "healthy", "health": .9}), "alarms": [],
        "model_info": {"process": {"display_name": "P"}}}))
    for t in (compat, deferred):
        assert wb.REENTRY_WORKSPACE_LIVE_NOTE in t and "暫時不判定換線回來的段落" not in t


@pytest.mark.parametrize("old_rows, new_rows, causes, prev_products, gap", [
    (_rows_of(("A", range(0, 60)), ("B", range(60, 80))), _rows_of(("A", range(80, 140))), ["product_change"], ["B"],
     1.0),
    (_rows_of(("A", range(0, 60))), _rows_of(("A", range(120, 180))), ["stop"], [], 61.0)])
def test_b_rebinding_to_another_folder_keeps_the_accumulator(tmp_path, monkeypatch, old_rows, new_rows, causes,
                                                             prev_products, gap):
    """T-24 WHY：改資料夾（接續的資料流，列號從 0 重來）時累加器必須承接；不承接時新資料流第一段被當成「不知道」，
    換線回來與停機回來都漏判。"""
    env = _env(tmp_path, monkeypatch)
    line = _pm_line(env, "A 線")
    _grow(env, line, old_rows, 10 ** 6)
    folder2 = _rebind(env, line)
    (folder2 / "L1.csv").write_bytes(_csv_pm(new_rows).encode("utf-8"))
    assert _run(env).exit_code == 0
    view = _view(env, line)
    (it,) = view["reentries"]
    assert it["causes"] == causes and it["prev_products"] == prev_products and it["gap_minutes"] == gap
    assert view["reentry_unknown"] == 0


def test_b_annotate_points_by_reentry_group():
    """T-25 WHY：資料流的已存分數沒有 ``segment``，要用 ``reentry_group`` 分組才標得到起點線；參數若取名 ``key`` 會被本體
    的迴圈變數蓋掉、什麼都不標。"""
    a, b = _pts("...."), _pts("XX..", ts0=pd.Timestamp("2026-01-01 01:00"))
    pts = [dict(p, reentry_group=0) for p in a] + [dict(p, reentry_group=1) for p in b]
    for p in pts:
        p.pop("segment", None)
    it = {**reentry.judge(b, k=2), "segment": 1, "k": 2, "causes": ["product_change"], "prev_products": ["B"],
          "product": "A", "start_ts": b[0]["ts"], "label_short": "還留著偏移"}
    reentry.annotate_points(pts, [it], group_key="reentry_group")
    assert [p["reentry_mark"] for p in pts] == [None] * 4 + ["start", "period", None, None]
    assert pts[4]["reentry_mark_text"] == "由 B 換回 A 01:00（資料未標時區）"
    assert all(p["reentry"] is None for p in pts[:4]) and all(p["reentry"] == "residual" for p in pts[4:])


def test_b_malformed_note_does_not_break_the_case_list(tmp_path, monkeypatch):
    """T-26 WHY：加註只是附加資訊，欄位不全時不得讓整個待辦清單壞掉，也不得拼湊出錯誤的句子（D-10、Rule 12）。"""
    from dash import html
    from frontend import workbench as wb
    from test_line_page_l1 import _find, _text
    env = _env(tmp_path, monkeypatch)
    line = _scenario(env)
    items = json.loads(Path(env.incidents).read_text(encoding="utf-8"))
    assert [it["id"] for it in items if it.get("reentry")] == ["INC-0001"]
    items[0]["reentry"] = {"verdict": "residual"}
    Path(env.incidents).write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    node = wb.event_list({"incidents": IncidentStore(env.incidents).list()}, {line.p["id"]: "A 線"}, status="all")
    card = _text(next(a for a in _find(node, html.Article) if "INC-0001" in _text(a)))
    assert "換線回來的加註無法顯示（資料格式不符）。" in card
    assert "發生在換線回來的那一段" not in card
    assert "異常期間（資料時間）：2026-10-08 01:20（台灣時間） 起" in card


def test_b_compat_path_passes_the_judgement(tmp_path, monkeypatch):
    """T-27 WHY：相容路徑（批次 19 才清理）在那之前仍要與正式畫面同一份判定與證據等級；``live_realtime`` 沒傳
    ``registry_path`` 時證據會變成未驗證。"""
    from frontend import fleet
    env = _env(tmp_path, monkeypatch)
    line = _scenario(env)
    rt = fleet.line_detail_data(env.reg, env.models, env.incidents, line.p["id"], workspace_dir=env.data)["realtime"]
    want = _view(env, line)["reentries"]
    assert len(want) == 2 and _cmp(rt["reentries"]) == _cmp(want)
    assert rt["reentry_evidence"]["level"] == "verified"


def test_b_top_warnings_say_which_model_when_rows_were_judged_by_an_older_one():
    """驗證者回報（行為重現 r1）WHY（Rule 12、Q-R7）：即時線換模型後，每一列依該段第一個可判讀時段所屬 epoch 的模型判定
    （D-5），但頂端提醒依**目前**的模型產生。舊模型驗收過、該段寫「乾淨回來了」，目前模型未驗證時，頂端若仍寫無條件的
    「這裡只會說『沒看到持續偏移』，不會說『乾淨』」，同一個區塊就自相矛盾。頂端提醒必須限定是「目前的模型」評的段落，
    並說明哪些段依換模型（或改設定）之前的模型判定；所有列都由目前模型評時，句子維持原樣（不多一句）。
    與既有 test_reentry_ui.py::test_tr18_top_warnings_only_when_their_condition_holds 的差別：那條每一列與頂端都用同一個
    證據，走不到「列與頂端證據不同」這個分支。
    收尾（主代理裁定 (A)，2026-10-14）另鎖：下面沒有提醒時不寫「下面的提醒說的是目前的模型」；舊模型判的「還留著偏移」
    「較晚才確認」列也計入；短標籤相同、完整文字不同的列也計入（驗證者變異 M5）。"""
    from frontend import workbench as wb
    from test_line_page_l1 import _text
    from test_reentry_ui import _EV, _mk, _rows
    plain_unv = "所以這裡只會說「沒看到持續偏移」，不會說「乾淨」。"
    old = _mk(".....", _EV["verified_20"])              # 換模型前（v1，驗收 20/20）評的段：乾淨回來了
    assert old["label_short"] == reentry.CLEAN           # 前置
    cur = _EV["unverified"]                              # 目前的模型（v2）未驗證
    block = wb.reentry_block({"window": 10, "persistence_k": 2, "reentries": [old], "reentry_evidence": cur},
                             stream=True)
    t = _text(block)
    assert reentry.CLEAN in _text(_rows(block)[0])       # 列的判定不變（D-5）
    assert plain_unv not in t and "這裡只會說" not in t
    assert "目前的模型沒有用已知偏移驗證過" in t and "用它評的段落只會說「沒看到持續偏移」" in t
    assert "1 段依換模型或改設定之前的模型判定" in t and "；下面的提醒說的是目前的模型。" in t
    # 反向：目前模型驗收 20/20，舊模型未驗證評的段寫「沒看到持續偏移」——頂端也要限定，不能讓人以為那段是目前模型評的。
    # 收尾第 2 點（行為驗證者重現：未驗證的 v1 換成驗收 20/20 的 v2）：目前模型沒有任何提醒時，不能寫「下面的提醒說的是
    # 目前的模型」——下面沒有提醒，那句指向不存在的內容
    old_unv = _mk(".....", _EV["unverified"])
    t2 = _text(wb.reentry_block({"window": 10, "persistence_k": 2, "reentries": [old_unv],
                                 "reentry_evidence": _EV["verified_20"]}, stream=True))
    assert "1 段依換模型或改設定之前的模型判定（那幾段「根據」裡的「這個模型」指當時評分的模型）。" in t2
    assert "下面的提醒" not in t2
    # 驗證者變異 M5（比對短標籤）：兩個模型都只寫「沒看到持續偏移」（短標籤相同）、但理由不同（完整文字不同）的列也是
    # 依之前的模型判定——只比短標籤會漏數，頂端的「目前的模型驗收時漏抓…」就會被當成在說這一列
    assert old_unv["label_short"] == reentry.verdict_text(old_unv, _EV["missed"], short=True)  # 前置：短標籤相同
    t5 = _text(wb.reentry_block({"window": 10, "persistence_k": 2, "reentries": [old_unv],
                                 "reentry_evidence": _EV["missed"]}, stream=True))
    assert "1 段依換模型或改設定之前的模型判定" in t5 and "目前的模型驗收時漏抓已知偏移" in t5
    # 所有列都由目前模型評：原句一字不改、沒有限定句
    same = _text(wb.reentry_block({"window": 10, "persistence_k": 2, "reentries": [_mk(".....", cur)],
                                   "reentry_evidence": cur}, stream=True))
    assert plain_unv in same and "之前的模型判定" not in same and "目前的模型" not in same
    # 主代理裁定（收尾第 3 點）：舊模型判定的「還留著偏移」「較晚才確認」列文字不依證據，但也是舊模型判的——目前模型誤報
    # 偏高時，「還留著偏移可能是誤報」不能套到不是它判的段，所以也要計入、提醒要限定「目前的模型」。即時線的每一列帶
    # 判定時用的證據（``evidence``）；與目前的證據相同（同一個模型、同一套設定判的）就不計。
    olds = [_mk("XXXXX", _EV["verified_20"], 0, evidence=_EV["verified_20"]),
            _mk("....XX.", _EV["verified_20"], 1, evidence=_EV["verified_20"])]
    assert [o["verdict"] for o in olds] == ["residual", "drift_later"]  # 前置
    res = _text(wb.reentry_block({"window": 10, "persistence_k": 2, "reentries": olds, "reentry_evidence": cur},
                                 stream=True, fpr_high=True))
    assert "2 段依換模型或改設定之前的模型判定" in res and "目前的模型在正常期的誤報有證據偏高" in res
    assert "這個模型在正常期的誤報有證據偏高" not in res
    mine = _text(wb.reentry_block({"window": 10, "persistence_k": 2, "reentries": [_mk("XXXXX", cur, evidence=cur)],
                                   "reentry_evidence": cur}, stream=True, fpr_high=True))
    assert plain_unv in mine and "之前的模型判定" not in mine and "這個模型在正常期的誤報有證據偏高" in mine
