"""A8 b1（GAP-R1.1.1.2-b1）逐支儀表「不檢查卡值」的例外（T-KF1、T-KF3、T-KF5～T-KF8）——WHY 測試（Rule 9）。
規格：docs/handoff/specs/A7.md 附錄 A；設計 docs/handoff/designs/p3/gap/GAP-R1.1.1.2_stuck_spike.md §3.2 R-2、§3.3-5、§6 b1。

WHY：卡值門檻依建模用的正常資料推得，本來就會長時間停在同一個值的儀表（設定值、全開的閥）會被誤判卡值、整條線變灰；
例外讓儀電確認過的儀表不必重建模型、不必動全系統的倍數。但例外會把一支可能壞掉的儀表的值放回評分（它真的卡住也不會被
發現），所以：要留下是誰、為什麼（不能刪改，錯了只能解除）；只影響這條線的這支儀表；整列凍結（資料來源）照常判斷；
要一直看得到（首頁琥珀小字）；紀錄檔壞了不能當成沒有例外（也不能拿掉例外照評）。

這些測試在下列任一情況回來時必須失敗：讀壞檔回空清單；允許改紀錄內容；同一條線只比代號（重建的同代號線繼承舊例外）；
例外對其他欄也生效、或連整列凍結也跳過；資料流已評的段被改寫；解除後仍不檢查；紀錄檔壞了照常評分；首頁不提醒或每輪
文字不同；沒有例外的線部署後換 epoch；表單在某種線上不見、姓名空白時按得下去、姓名欄不帶入目前使用者。
"""
import dataclasses
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from frontend import demo_app as ui
from frontend import fleet
from frontend import workbench as wb
from health_index.adapters import registry
from health_index.deploy import bundle as bundle_mod
from health_index.deploy import demo, instrument_faults as faults, monitor, policy, validity, validity_context
from health_index.deploy.assets import AssetStore
from health_index.deploy.bundle import build_bundle
from health_index.health import HealthIndex
from test_a7_versions_rollback import _by_type, _ids, _text, _walk
from test_candidate_workspace import case  # noqa: F401（pytest 夾具，ready 依賴它）
from test_line_page_l1 import _workspace_line
from test_monitor_stream import FEATURES, T0, _BASE, _env, _epochs, _line, _run, _scores, _write
from test_replay_workspace import ready  # noqa: F401（pytest 夾具）

_ROOT = Path(__file__).resolve().parents[1]
# conftest 已把資料夾指到暫存目錄；本檔會 import demo_app、建立產線、寫宣告檔，再確認一次
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))

AT = "2026-10-16T09:00:00+08:00"
LATER = "2026-10-17T10:00:00+08:00"
LINE = {"id": "P1", "created_at": "2026-01-01T00:00:00+08:00", "display_name": "甲線"}


def _csv(minutes, *, pi_stuck=(), ti_stuck=(), pi_at=100, ti_at=230) -> str:
    """test_monitor_stream 的資料：``pi_stuck`` 這些分鐘 PI201 固定在第 ``pi_at`` 分鐘的值；TI101 同理。"""
    pi_stuck, ti_stuck = set(pi_stuck), set(ti_stuck)
    lines = ["time,TI101,PI201"]
    for i in minutes:
        ti, pi = _BASE[i]
        if i in pi_stuck:
            pi = _BASE[pi_at][1]
        if i in ti_stuck:
            ti = _BASE[ti_at][0]
        lines.append(f"{(T0 + pd.Timedelta(minutes=i)).strftime('%Y-%m-%d %H:%M')},{ti:.6f},{pi:.6f}")
    return "\n".join(lines) + "\n"


def _body(env, key):
    return monitor.status(env.models, env.data)["lines"][key]


def _kinds(s):
    return {c: (v or {}).get("kind", "invalid") for c, v in (s.get("invalid_inputs") or {}).items()}


# ---------------------------------------------------------------- T-KF1（存放）

def test_tkf1_records_need_name_and_reason_cannot_be_edited_and_a_broken_file_is_not_empty(tmp_path):
    """T-KF1 WHY：例外會讓卡住的值進計算，是能讓告警消失的動作——一定要留下是誰、為什麼，不能事後改；紀錄檔壞了不能
    當成「沒有例外」（P0-3：那等於無聲取消所有例外，也不能蓋掉原檔）；刪掉重建同代號的線不能繼承舊線的例外。"""
    d = str(tmp_path)
    p = faults.path(d)
    assert faults.read(d) == {"schema_version": 1, "records": []} and not p.exists()  # 不存在＝沒有紀錄，讀不建檔
    for kw, msg in ((dict(by="", reason="閥門全開"), "請填寫姓名"), (dict(by="王小明", reason=" "), "請填寫理由"),
                    (dict(by="王小明", reason="x", kind="known_fault"), "這一版只能標「不檢查卡值」")):
        with pytest.raises(ValueError, match=msg):
            faults.add(d, LINE, "PI201", at=AT, **kw)
        assert not p.exists()
    rec = faults.add(d, LINE, "PI201", by="王小明", reason="儀電確認閥門本來就全開", at=AT)
    assert (rec["kind"], rec["column"], rec["declared_by"], rec["declared_at"], rec["resolved_at"]) == \
        ("stuck_exempt", "PI201", "王小明", AT, None)
    raw = p.read_bytes()
    with pytest.raises(ValueError, match=r"PI201 已經標了不檢查卡值（王小明 2026-10-16 起）"):
        faults.add(d, LINE, "PI201", by="李大華", reason="再標一次", at=LATER)
    assert p.read_bytes() == raw
    faults.add(d, LINE, "TI101", by="李大華", reason="設定值", at=LATER)
    doc = faults.read(d)
    assert [r["column"] for r in faults.active_exempt(doc, LINE)] == ["PI201", "TI101"]
    # 同代號、建立時間不同（刪掉後重建的線）：看不到舊線的例外，可以自己標
    reborn = {**LINE, "created_at": "2026-09-01T00:00:00+08:00"}
    assert faults.active_exempt(doc, reborn) == [] and faults.for_line(doc, reborn) == []
    assert validity_context.context(d, reborn)["exempt"] == []
    assert validity_context.context(d, LINE)["exempt"] == ["PI201", "TI101"]
    assert validity_context.context(d, None)["exempt"] == []  # 不知道是哪一條線 → 沒有例外
    faults.add(d, reborn, "PI201", by="王小明", reason="新線也是全開", at=LATER)
    # 解除：只填解除欄位；別條線、已解除、找不到 → 拒絕且檔案不變
    raw = p.read_bytes()
    with pytest.raises(ValueError, match="找不到或已經解除"):
        faults.resolve(d, rec["id"], line=reborn, by="王小明", reason="閥門改回自動")
    with pytest.raises(ValueError, match="找不到或已經解除"):
        faults.resolve(d, "if-nope", line=LINE, by="王小明", reason="閥門改回自動")
    with pytest.raises(ValueError, match="請填寫理由"):
        faults.resolve(d, rec["id"], line=LINE, by="王小明", reason="")
    assert p.read_bytes() == raw
    done = faults.resolve(d, rec["id"], line=LINE, by="陳主任", reason="閥門改回自動", at=LATER)
    assert {k: v for k, v in done.items() if k not in ("resolved_by", "resolved_at", "resolve_reason")} == \
        {k: v for k, v in rec.items() if k not in ("resolved_by", "resolved_at", "resolve_reason")}
    assert (done["resolved_by"], done["resolved_at"], done["resolve_reason"]) == ("陳主任", LATER, "閥門改回自動")
    raw = p.read_bytes()
    with pytest.raises(ValueError, match="找不到或已經解除"):
        faults.resolve(d, rec["id"], line=LINE, by="陳主任", reason="再解除一次")
    assert p.read_bytes() == raw
    ctx = validity_context.context(d, LINE)
    assert ctx["exempt"] == ["TI101"]
    assert [(r["column"], r["by"], r["reason"]) for r in ctx["exempt_resolved"]] == [("PI201", "陳主任", "閥門改回自動")]
    assert [r["column"] for r in faults.for_line(faults.read(d), LINE)] == ["TI101", "PI201"]  # 新的在上
    # 紀錄被改過（例外加了生效時間）、出現這一版不認得的種類、壞檔 → 損壞：拋出（含路徑）、不當成空、不寫入
    good = json.loads(p.read_text(encoding="utf-8"))
    for broken in ("{壞掉", json.dumps({"schema_version": 9, "records": []}),
                   json.dumps({**good, "records": [{**good["records"][0], "until_ts": "2026-10-20"}]}),
                   json.dumps({**good, "records": [{**good["records"][0], "kind": "known_fault"}]}),
                   json.dumps({**good, "records": [{**good["records"][0], "declared_by": ""}]})):
        p.write_text(broken, encoding="utf-8")
        raw = p.read_bytes()
        with pytest.raises(faults.FaultsUnreadable, match=r"儀表例外與故障紀錄 .*instrument_faults\.json 讀不到"):
            faults.read(d)
        with pytest.raises(faults.FaultsUnreadable):
            validity_context.context(d, LINE)
        with pytest.raises(faults.FaultsUnreadable):
            faults.add(d, LINE, "FI503", by="王小明", reason="x")
        assert p.read_bytes() == raw


# ---------------------------------------------------------------- T-KF3（資料流線）＋T-KF7（首頁提醒）

def test_tkf3_tkf7_stream_exemption_starts_a_new_epoch_keeps_frozen_rows_and_is_always_visible(tmp_path, monkeypatch):
    """T-KF3 WHY：誤判卡值時不必重建模型、不必動全系統的倍數；但例外只對這一欄的逐支卡值生效，整列凍結（資料來源）
    照常判斷；資料流已評過的段不重算（與改設定同一個規則）；解除後恢復檢查。
    T-KF7 WHY：例外會悄悄把一支可能壞掉的儀表放回計算，生效期間首頁要一直看得到（文字只在標或解除時變，不能每輪跳），
    解除後消失。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    ref = policy.line_ref(line.p)
    stuck = range(100, 400)
    _write(line.folder, _csv(range(0, 160), pi_stuck=stuck))
    assert _run(env).exit_code == 0
    [ep1] = _epochs(env, line.key)
    first = _scores(env, ep1["id"])
    assert all(_kinds(s) == {"PI201": "stuck"} for s in first if s["start"] >= 110)
    assert not [n for n in _body(env, line.key).get("notices") or [] if "不檢查卡值" in n]
    faults.add(env.data, ref, "PI201", by="王小明", reason="閥門全開", at=AT)
    _write(line.folder, _csv(range(0, 220), pi_stuck=stuck))
    assert _run(env).exit_code == 0
    eps = _epochs(env, line.key)
    assert len(eps) == 2
    ch = next(c for c in eps[1]["changes"] if c["item"] == "validity")
    assert [r["column"] for r in ch["added"]] == ["PI201"] and ch["removed"] == []
    note = eps[1]["note"]
    assert "PI201 標記不檢查卡值（王小明：閥門全開）" in note and "之前已評過的段不重算" in note
    assert "卡值倍數於" not in note  # 倍數沒改，不能寫成改倍數
    assert _scores(env, ep1["id"]) == first  # 已評的段不變
    new = _scores(env, eps[1]["id"])
    assert new and all(s["start"] >= 160 for s in new)
    assert all(s["status"] != "unavailable" and "PI201" not in _kinds(s) for s in new)
    body2 = _body(env, line.key)
    hint = "PI201 標了不檢查卡值（王小明 2026-10-16 起）。"
    assert [n for n in body2["notices"] if "不檢查卡值" in n] == [hint]
    amber = [c for c in wb.monitor_line_notes(body2) if _text(c) == hint]
    assert amber and amber[0].style["color"] == wb.AMBER
    # 整列凍結照常：TI101 也停住時（PI201 標了例外也算進「全部參數」）→ 資料來源凍結；文字兩輪之間不變
    _write(line.folder, _csv(range(0, 270), pi_stuck=stuck, ti_stuck=range(230, 260)))
    assert _run(env).exit_code == 0
    assert len(_epochs(env, line.key)) == 2
    frozen = [s for s in _scores(env, eps[1]["id"]) if 240 <= s["start"] < 260]
    assert frozen and all(set(_kinds(s).values()) == {"frozen_row"} for s in frozen)
    assert [n for n in _body(env, line.key)["notices"] if "不檢查卡值" in n] == [hint]
    # 解除 → 新 epoch、說明寫解除人與理由、之後的段又判卡值、琥珀小字消失
    [rec] = faults.active_exempt(faults.read(env.data), ref)
    faults.resolve(env.data, rec["id"], line=ref, by="陳主任", reason="閥門改回自動", at=LATER)
    _write(line.folder, _csv(range(0, 320), pi_stuck=stuck, ti_stuck=range(230, 260)))
    assert _run(env).exit_code == 0
    eps = _epochs(env, line.key)
    assert len(eps) == 3
    assert "PI201 恢復檢查卡值（陳主任：閥門改回自動）" in eps[2]["note"]
    assert "恢復檢查卡值" in monitor._mark_text(eps[2])
    back = _scores(env, eps[2]["id"])
    assert back and all(_kinds(s) == {"PI201": "stuck"} for s in back)
    assert not [n for n in _body(env, line.key)["notices"] if "標了不檢查卡值" in n]


# ---------------------------------------------------------------- T-KF3（靜態線）

def _static_line(env, monkeypatch, *, stuck_from=1460, also_stuck=None):
    """synthetic 真模型的靜態線（沒有綁資料來源）；x03 從第 stuck_from 列起停在同一個值。
    ``also_stuck=(欄, 起, 迄)``：另一欄在 [起, 迄) 列也停在同一個值（與 x03 那段不重疊，用來確認例外不波及別欄）。"""
    ds, gt = registry.build("synthetic")
    cols = list(gt.x_columns)
    G = ds.frame[cols].to_numpy(dtype=float)[np.asarray(gt.golden_mask, bool)]
    b = build_bundle("A", HealthIndex().fit(G), cols, golden=G, created_at="kf3", window=30, compute_fwer=False)
    bundle_mod.save(b, str(Path(env.models) / "syn.joblib"))
    frame = ds.frame.copy()
    frame["x03"] = np.r_[frame["x03"].to_numpy()[:stuck_from], np.full(len(frame) - stuck_from, frame["x03"].iloc[stuck_from])]
    if also_stuck is not None:
        col, a, b_ = also_stuck
        frame.loc[frame.index[a:b_], col] = frame[col].iloc[a]
    fake = dataclasses.replace(ds, frame=frame)
    monkeypatch.setattr(demo.registry, "build", lambda name, **kw: (fake, gt))
    p = demo.create_process(env.reg, display_name="靜態線", dataset="synthetic", at="2026-01-01T00:00:00+08:00")
    AssetStore(env.reg).record_build(p["id"], path="syn.joblib", dataset="synthetic", golden_range=(0, 10),
                                     fingerprint_hi=b.fingerprint_hi, at="2026-01-01T00:00:00+08:00")
    return p, monitor.line_key(policy.line_ref(p))


def test_tkf3_static_exemption_rescores_the_whole_line_and_resolve_restores(tmp_path, monkeypatch):
    """T-KF3 WHY（靜態線）：試點的線多半沒綁來源，例外對它們也要有作用——下一輪自動監控整份重新評分、那一欄不判卡值；
    說明句照靜態線的實情寫（真的重算了，不能寫「不重算」）；解除後恢復；首頁一直提醒。"""
    env = _env(tmp_path, monkeypatch)
    p, key = _static_line(env, monkeypatch, also_stuck=("x05", 600, 900))
    ref = policy.line_ref(p)
    assert _run(env, now=AT).exit_code == 0
    [ep1] = _epochs(env, key)
    tail = [s for s in _scores(env, ep1["id"]) if s["start"] >= 1470]
    assert tail and all(_kinds(s) == {"x03": "stuck"} for s in tail)
    mid = [s for s in _scores(env, ep1["id"]) if 630 <= s["start"] and s["start"] + 30 <= 900]
    assert mid and all(_kinds(s) == {"x05": "stuck"} and s["status"] == "unavailable" for s in mid)
    faults.add(env.data, ref, "x03", by="王小明", reason="設定值本來就不動", at=AT)
    assert _run(env, now=LATER).exit_code == 0
    eps = _epochs(env, key)
    assert len(eps) == 2
    note = eps[1]["note"]
    assert "x03 標記不檢查卡值（王小明：設定值本來就不動）" in note and "已用新設定重新評分" in note
    assert "不重算" not in note
    tail = [s for s in _scores(env, eps[1]["id"]) if s["start"] >= 1470]
    assert tail and all("x03" not in _kinds(s) and s["status"] != "unavailable" for s in tail)
    # WHY：例外只影響被標的那一支（x03）；同一條線另一支（x05）卡住，照樣要變灰並指名——若例外變成「這條線有任何例外就
    # 整條不檢查卡值」，壞掉的 x05 會被當成正常值放回評分、沒人發現
    mid = [s for s in _scores(env, eps[1]["id"]) if 630 <= s["start"] and s["start"] + 30 <= 900]
    assert mid and all(_kinds(s) == {"x05": "stuck"} and s["status"] == "unavailable" for s in mid)
    assert "x03 標了不檢查卡值（王小明 2026-10-16 起）。" in _body(env, key)["notices"]
    # 產線頁下方的完整趨勢（demo_app._run）與首頁、自動監控同一份設定：這條線的例外也要套用，否則同一段兩處判得不一樣
    for k, v in (("_MODELS_DIR", env.models), ("_REGISTRY", env.reg), ("_INCIDENTS", env.incidents),
                 ("_DATA_DIR", env.data), ("_MODELS_IS_DEFAULT", False), ("_LEGACY_DIRS", ())):
        monkeypatch.setattr(ui, k, v)
    bundle = fleet.line_bundle(env.reg, env.models, env.data, p["id"])
    late = [x for x in ui._run("fleet", bundle, "synthetic", None)[3] if x["start"] >= 1470]
    assert late and all(x["status"] != "unavailable" for x in late)
    [rec] = faults.active_exempt(faults.read(env.data), ref)
    faults.resolve(env.data, rec["id"], line=ref, by="王小明", reason="改回檢查", at=LATER)
    assert _run(env, now=LATER).exit_code == 0
    eps = _epochs(env, key)
    assert len(eps) == 3 and "x03 恢復檢查卡值（王小明：改回檢查）" in eps[2]["note"]
    tail = [s for s in _scores(env, eps[2]["id"]) if s["start"] >= 1470]
    assert tail and all(_kinds(s) == {"x03": "stuck"} for s in tail)
    assert not [n for n in _body(env, key)["notices"] if "標了不檢查卡值" in n]
    late = [x for x in ui._run("fleet", bundle, "synthetic", None)[3] if x["start"] >= 1470]
    assert late and all(x["status"] == "unavailable" for x in late)


# ---------------------------------------------------------------- T-KF5（紀錄檔損壞）

def test_tkf5_broken_record_file_stops_scoring_and_says_where(tmp_path, monkeypatch):
    """T-KF5 WHY（P0-3）：讀不到例外紀錄就不能假裝沒有例外（那會把例外取消，誤判的線整條變灰），也不能照舊用例外評；
    自動監控本輪不評分（與判斷規則損壞同一類，結束碼 2），首頁與產線頁寫路徑，表單整組停用、不能寫。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 60)))
    assert _run(env).exit_code == 0
    p_static, _key = _static_line(env, monkeypatch)
    n_scores = len([s for e in _epochs(env, line.key) for s in _scores(env, e["id"])])
    faults.path(env.data).write_text("{壞掉", encoding="utf-8")
    raw = faults.path(env.data).read_bytes()
    _write(line.folder, _csv(range(0, 120)))
    rep = _run(env)
    assert rep.exit_code == monitor.EXIT_CANNOT_START == 2
    assert rep.fatal["code"] == "faults_unreadable" and "instrument_faults.json" in rep.fatal["message"]
    assert len([s for e in _epochs(env, line.key) for s in _scores(env, e["id"])]) == n_scores
    # 首頁：頂端一句（含路徑與出路）；靜態線不評分（不改用沒有例外的設定）
    ov = demo.assets_overview(env.reg, env.models, incidents_path=env.incidents, workspace_dir=env.data)
    assert "instrument_faults.json" in ov["faults_error"]
    static = next(a for a in ov["assets"] if a["process_id"] == p_static["id"])
    assert static["status"] == "data_unavailable" and static.get("health") is None
    top = _text(wb.overview(ov))
    assert wb.FAULTS_TITLE in top and "instrument_faults.json" in top and "請從備份還原" in top
    # 產線頁：靜態線寫同一句、沒有「檢查與回退版本」（回退修不好它）；資料流線的表單整組停用
    d = fleet.line_detail_data(env.reg, env.models, env.incidents, p_static["id"], workspace_dir=env.data,
                               with_timeline=False)
    panel = fleet.detail_panel(d)
    assert wb.FAULTS_TITLE in _text(panel) and "請從備份還原" in _text(panel)
    assert not [i for i in _ids(panel) if isinstance(i, dict) and i.get("type") == "ui-validation"]
    d = fleet.line_detail_data(env.reg, env.models, env.incidents, line.p["id"], workspace_dir=env.data,
                               with_timeline=False)
    sec = fleet.quality_section(d, actor="王小明")
    assert wb.FAULTS_TITLE in _text(sec)
    for kind in ("exempt-column", "exempt-actor", "exempt-reason", "exempt-add"):
        [c] = _by_type(sec, kind)
        assert c.disabled is True, kind
    [meta] = _by_type(sec, "exempt-meta")
    assert meta.data == {"locked": True}
    # 網頁的寫入也擋下、檔案不變
    monkeypatch.setattr(ui, "_DATA_DIR", env.data)
    monkeypatch.setattr(ui, "_REGISTRY", env.reg)
    monkeypatch.setattr(ui, "_MODELS_DIR", env.models)
    monkeypatch.setattr(ui, "_INCIDENTS", env.incidents)
    monkeypatch.setattr(ui, "_MODELS_IS_DEFAULT", False)
    monkeypatch.setattr(ui, "_LEGACY_DIRS", ())
    pid = line.p["id"]
    _states(monkeypatch, {"type": "exempt-add", "pid": pid},
            [[{"id": {"type": "exempt-column", "pid": pid}}], [{"id": {"type": "exempt-actor", "pid": pid}}],
             [{"id": {"type": "exempt-reason", "pid": pid}}]])
    out = ui._exempt_add([1], ["PI201"], ["王小明"], ["閥門全開"])
    assert out[0] is ui.no_update and "沒有標記" in _text(out[1]) and "instrument_faults.json" in _text(out[1])
    assert faults.path(env.data).read_bytes() == raw


def _states(monkeypatch, trigger, states_list):
    from types import SimpleNamespace
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id=trigger, triggered=[{"value": 1}],
                                                   states_list=states_list))


# ---------------------------------------------------------------- T-KF6（表單）

def test_tkf6_every_kind_of_line_has_the_form_and_it_needs_a_name(tmp_path, monkeypatch, ready):
    """T-KF6 WHY：例外是給所有線的出路（靜態、資料流、資料管理套用的線都會誤判卡值）；姓名空白時兩種按鈕都不能按
    （UI-G1：寫入要留下是誰）；姓名欄要隨目前使用者帶入（共用電腦上不能沿用上一班的名字）；選項是這條線現役模型
    監看的資料欄，已標的不能再標。"""
    env = _env(tmp_path, monkeypatch)
    stream = _line(env, "A 線")
    p_static, _key = _static_line(env, monkeypatch)
    faults.add(env.data, policy.line_ref(stream.p), "PI201", by="王小明", reason="閥門全開", at=AT)
    forms = {}
    for name, pid in (("stream", stream.p["id"]), ("static", p_static["id"])):
        d = fleet.line_detail_data(env.reg, env.models, env.incidents, pid, workspace_dir=env.data, with_timeline=False)
        forms[name] = (d, fleet.detail_panel(d, actor="王小明"))
    w, root, inc = _workspace_line(ready)
    d = fleet.line_detail_data(root / "registry.json", root, inc, "P", workspace_dir=w.root, with_timeline=False)
    forms["applied"] = (d, fleet.detail_panel(d, actor="王小明"))
    assert forms["stream"][0]["exempt"]["columns"] == FEATURES
    assert forms["static"][0]["exempt"]["columns"] == list(registry.build("synthetic")[1].x_columns)
    assert forms["applied"][0]["exempt"]["columns"] == ["p", "t", "f"]
    for name, (d, panel) in forms.items():
        assert fleet.EXEMPT_TITLE in _text(panel), name
        pid = d["exempt"]["pid"]
        for kind in ("exempt-column", "exempt-actor", "exempt-reason", "exempt-add", "exempt-meta"):
            assert [c.id for c in _by_type(panel, kind)] == [{"type": kind, "pid": pid}], (name, kind)
        [actor] = _by_type(panel, "exempt-actor")
        assert actor.value == "王小明", name
        [add] = _by_type(panel, "exempt-add")
        assert add.disabled is True and _text(add) == "請先選儀表", name  # 一般色、單步
        assert "pg-danger" not in (add.className or "")
    stream_panel = forms["stream"][1]
    [dd] = _by_type(stream_panel, "exempt-column")
    assert dd.options == [{"label": "TI101", "value": "TI101"},
                          {"label": "PI201（已標記）", "value": "PI201", "disabled": True}]
    text = _text(stream_panel)
    assert "王小明 2026-10-16 09:00（台灣時間） 起" in text and "閥門全開" in text  # 紀錄表
    [rid] = [r["id"] for r in faults.active_exempt(faults.read(env.data), policy.line_ref(stream.p))]
    [undo] = _by_type(stream_panel, "exempt-resolve")
    assert undo.id == {"type": "exempt-resolve", "rid": rid, "pid": stream.p["id"]} and undo.disabled is False
    assert [c.id for c in _by_type(stream_panel, "exempt-resolve-reason")] == \
        [{"type": "exempt-resolve-reason", "rid": rid, "pid": stream.p["id"]}]
    # 頁首沒填目前使用者：兩種按鈕都停用
    nobody = fleet.quality_section(forms["stream"][0], actor=None)
    assert all(c.disabled for c in _by_type(nobody, "exempt-add") + _by_type(nobody, "exempt-resolve"))
    # 姓名欄進帶入清單（T-N3 另外核對 _prefill_actors 的輸出）
    assert "exempt-actor" in wb.PREFILL_PATTERN
    # callback 的 Input／Output／State 照附錄 A.5
    cbs = {c["callback"].__name__: c for c in ui.app.callback_map.values() if c.get("callback")}
    add_cb = cbs["_exempt_add"]
    assert [i["id"] for i in add_cb["inputs"]] == ['{"pid":["ALL"],"type":"exempt-add"}']
    assert [(s["id"], s["property"]) for s in add_cb["state"]] == [
        ('{"pid":["ALL"],"type":"exempt-column"}', "value"), ('{"pid":["ALL"],"type":"exempt-actor"}', "value"),
        ('{"pid":["ALL"],"type":"exempt-reason"}', "value")]
    for name in ("_exempt_add", "_exempt_resolve"):
        outs = cbs[name]["output"]
        assert {o.component_id for o in outs} == {"registry-refresh", "fleet-exempt-feedback"}, name
    res_cb = cbs["_exempt_resolve"]
    assert [i["id"] for i in res_cb["inputs"]] == ['{"pid":["ALL"],"rid":["ALL"],"type":"exempt-resolve"}']
    clients = [c for c in ui.app._callback_list if "exempt-add" in str(c["output"]) or "exempt-resolve" in str(c["output"])]
    assert len(clients) == 2 and all(c.get("clientside_function") for c in clients)
    assert "請先填姓名，再標記 " in ui._EXEMPT_ADD_JS and "儀表例外與故障紀錄讀不到" in ui._EXEMPT_ADD_JS
    assert "fleet-exempt-feedback" in _ids(fleet.layout())  # 在會重畫的 fleet-detail 之外（附錄 A.5）
    # 網頁寫入：沒填理由不寫；成功 → 寫一筆、registry-refresh 換值、回饋寫明之後怎麼評
    monkeypatch.setattr(ui, "_DATA_DIR", env.data)
    monkeypatch.setattr(ui, "_REGISTRY", env.reg)
    monkeypatch.setattr(ui, "_MODELS_DIR", env.models)
    monkeypatch.setattr(ui, "_INCIDENTS", env.incidents)
    monkeypatch.setattr(ui, "_MODELS_IS_DEFAULT", False)
    monkeypatch.setattr(ui, "_LEGACY_DIRS", ())
    pid = stream.p["id"]
    states = [[{"id": {"type": "exempt-column", "pid": pid}}], [{"id": {"type": "exempt-actor", "pid": pid}}],
              [{"id": {"type": "exempt-reason", "pid": pid}}]]
    _states(monkeypatch, {"type": "exempt-add", "pid": pid}, states)
    out = ui._exempt_add([1], ["TI101"], ["王小明"], [""])
    assert out[0] is ui.no_update and "請填寫理由" in _text(out[1])
    out = ui._exempt_add([1], ["TI101"], ["王小明"], ["設定值"])
    assert out[0] is not ui.no_update and "已標記" in _text(out[1]) and "資料來源凍結照常判斷" in _text(out[1])
    assert [r["column"] for r in faults.active_exempt(faults.read(env.data), policy.line_ref(stream.p))] == \
        ["PI201", "TI101"]
    # 解除：理由用觸發的那一筆（rid），姓名用那條線的姓名欄
    rid2 = next(r["id"] for r in faults.active_exempt(faults.read(env.data), policy.line_ref(stream.p))
                if r["column"] == "TI101")
    _states(monkeypatch, {"type": "exempt-resolve", "rid": rid2, "pid": pid},
            [[{"id": {"type": "exempt-resolve-reason", "rid": rid, "pid": pid}},
              {"id": {"type": "exempt-resolve-reason", "rid": rid2, "pid": pid}}],
             [{"id": {"type": "exempt-actor", "pid": pid}}]])
    out = ui._exempt_resolve([0, 1], ["", "標錯了"], ["李大華"])
    assert "已解除" in _text(out[1]) and "TI101 恢復檢查卡值（李大華）" in _text(out[1])
    left = faults.active_exempt(faults.read(env.data), policy.line_ref(stream.p))
    assert [r["column"] for r in left] == ["PI201"]
    assert ui._exempt_add([0], ["TI101"], ["王小明"], ["x"]) == (ui.no_update, ui.no_update)  # 重新掛載不是點擊


# ---------------------------------------------------------------- T-KF8（部署 b1 不換 epoch）

def test_tkf8_lines_without_exemptions_keep_their_epoch_after_b1(tmp_path, monkeypatch):
    """T-KF8 WHY：評分摘要若無條件加上例外項，部署 b1 後每條線第一輪都會無聲換 epoch——靜態線整份重評、資料流倒回
    k−1 段，而且 _changes 比不出差別、說明句是 None（看不出為什麼）。沒有例外的線摘要要與 A7 的寫法逐位元相同；只有
    已解除紀錄的線也一樣。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    p_static, key_static = _static_line(env, monkeypatch)
    _write(line.folder, _csv(range(0, 60)))
    assert _run(env).exit_code == 0
    [ep] = _epochs(env, line.key)
    s, m = ep["settings"], ep["model"]
    a7_key = monitor._digest(["model", m["id"], m["bundle_model_id"], s["window"], s["step"], s["persistence_k"],
                              s["compute_fwer"], float(s["stop_gap_minutes"]), True, monitor.SEGMENT_RULE,
                              s["sample_seconds"], FEATURES, validity.RULE, 2.0])
    assert ep["scoring_key"] == a7_key and ep["settings_digest"] == monitor._digest(["stream", ep["stream_id"], a7_key])
    [sep] = _epochs(env, key_static)
    assert sep["settings_digest"] == monitor._digest(["static", sep["model"]["id"], "synthetic", 30.0,
                                                      monitor.SEGMENT_RULE, validity.RULE, 2.0])
    for ref in (policy.line_ref(line.p), policy.line_ref(p_static)):
        rec = faults.add(env.data, ref, "TI101" if ref["id"] == line.p["id"] else "x01", by="王小明", reason="x", at=AT)
        faults.resolve(env.data, rec["id"], line=ref, by="王小明", reason="標錯了", at=AT)
    _write(line.folder, _csv(range(0, 90)))
    assert _run(env).exit_code == 0
    assert len(_epochs(env, line.key)) == 1 and len(_epochs(env, key_static)) == 1
