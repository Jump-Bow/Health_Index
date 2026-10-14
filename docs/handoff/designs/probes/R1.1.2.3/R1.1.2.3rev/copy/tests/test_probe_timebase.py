"""探針（不是專案測試）：GAP-R1.1.2.3 紅隊 must——測試時間基準。

比較兩種注入時間：(A) 夾具慣用的 2026-10-08 固定時間；(B) 以真實現在往前後推。看首頁 assets_overview 與
fleet.line_signature（兩者都不傳 now）在「沒有新資料」的幾輪裡的行為。HEAD 沒有中斷功能，所以只量
「過期」分支會不會先被觸發、簽名會不會每輪變。"""
import os
from datetime import datetime, timedelta

import health_index
from frontend import fleet
from health_index.deploy import demo

from test_monitor_stream import _csv, _env, _line, _local, _run, _write

PROBE = os.environ["PROBE_ROOT"]


def _asset(env, line):
    ov = demo.assets_overview(env.reg, env.models, incidents_path=env.incidents, workspace_dir=env.data)
    return next(x for x in ov["assets"] if x["process_id"] == line.p["id"])


def _sig(env, line):
    return fleet.line_signature(env.reg, env.incidents, env.data, env.models, line.p["id"])


def test_probe(tmp_path, monkeypatch, capsys):
    assert os.path.normcase(health_index.__file__).startswith(os.path.normcase(PROBE)), health_index.__file__
    env = _env(tmp_path, monkeypatch)
    assert os.path.normcase(os.environ["HEALTH_INDEX_DATA_DIR"]).startswith(os.path.normcase(PROBE))
    assert os.path.normcase(os.environ["HEALTH_INDEX_MODELS_DIR"]).startswith(os.path.normcase(PROBE))
    # (A) 固定時間
    a = _line(env, "A 線")
    _write(a.folder, _csv(range(0, 60)))
    assert _run(env, now=_local(69), only=a.p["id"]).exit_code == 0
    assert _run(env, now=_local(179), only=a.p["id"]).exit_code == 0
    sa = [_sig(env, a)]
    for m in (180, 181):
        assert _run(env, now=_local(m), only=a.p["id"]).exit_code == 0
        sa.append(_sig(env, a))
    asset_a = _asset(env, a)
    # (B) 真實現在往前後推
    b = _line(env, "B 線", model="b_v1.joblib")
    _write(b.folder, _csv(range(0, 60)))
    now = datetime.now().astimezone()
    t = lambda m: (now + timedelta(minutes=m)).isoformat(timespec="seconds")  # noqa: E731
    assert _run(env, now=t(-120), only=b.p["id"]).exit_code == 0
    assert _run(env, now=t(0), only=b.p["id"]).exit_code == 0
    sb = [_sig(env, b)]
    for m in (1, 2):
        assert _run(env, now=t(m), only=b.p["id"]).exit_code == 0
        sb.append(_sig(env, b))
    asset_b = _asset(env, b)
    with capsys.disabled():
        print("\n(A) fixed 2026-10-08: status=", asset_a["status"], "| reason=", asset_a.get("unavailable_reason"))
        print("(A) signatures equal across no-new-data rounds:", sa[0] == sa[1], sa[1] == sa[2])
        print("(B) real-now based: status=", asset_b["status"], "| reason=", asset_b.get("unavailable_reason"))
        print("(B) signatures equal across no-new-data rounds:", sa and (sb[0] == sb[1]), sb[1] == sb[2])
        print("(B) binding at:", b.binding["at"], "| R1 injected:", t(-120))
