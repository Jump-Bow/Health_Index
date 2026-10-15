"""A7 a2（GAP-R1.1.1.2 兩個小功能，使用者 2026-10-14 16:26）：版本表的監控參數、每窗資料筆數、選段，與「退回上一個
啟用過的版本」——WHY 測試（Rule 9）。規格：docs/handoff/specs/A7.md §3.1～§3.7、§5.2（T-RB1～T-RB7）。

WHY：儀表等料很久時，現場的出路是「先建一個不含那支儀表的版本頂著，修好後換回原版本」。這要兩件事：
- 版本表看得出原版本監控哪些參數、每窗幾筆、建模時選了哪一段（重建時照填，不必問人）。HEAD 的 golden 欄是**訓練用的
  列**（自家資料前後各半＝選段的前半），照填會建出前半的前半；讀不到時要寫「讀不到」，不能拿資料集的全部參數或預設
  筆數頂替。
- 「退回上一個啟用過的版本」：刪除現役、現役回到上一個啟用過、沒刪除的版本。它會改變監看用的模型，所以是兩步紅框、
  姓名與理由必填、留稽核與時間軸；按下去刪的、退到的必須是畫面上寫的那兩個（畫面過時就不做）；不能讓現役指向待啟用、
  已刪除、壞掉或被換掉的模型；套用工作區版本的線退回不會改變首頁，不能出現；拒絕時登錄一個位元組都不變。自動監控換回
  舊版本時說明句寫「改回」，不能寫成「新版本」；靜態線是整份重評，不能說「不重算」。

這些測試在下列任一情況回來時必須失敗：退回包裝少了任何一項檢查（工作區、搬走的使用版本、產線刪除、過時畫面、模型檔、
和登錄比對〔指紋、監控參數、每窗資料筆數〕、資料來源契約、姓名、理由）；目標選成待啟用版本；callback 自己重算要退回的
版本；時間軸看不出退回；版本表兩欄讀不到時頂替、golden 欄照 HEAD 寫訓練用的列；紅框的後果（資料流／靜態、目前規則看
能不能啟用、夾在中間的待啟用版本）不是依這條線的紀錄算出來的。
"""
import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from dash import no_update
from dash.development.base_component import Component

from frontend import demo_app as ui
from frontend import workbench as wb
from health_index.deploy import bundle as bundle_mod, demo, monitor, policy, storage
from health_index.deploy.assets import AssetStore, RollbackStale, rollback_target
from health_index.deploy.bundle import build_bundle
from health_index.health import HealthIndex
from test_monitor_stream import _csv, _env, _epochs, _line, _new_version, _rows, _run, _save_model, \
    _scores, _still_one_case, _write
from test_monitor_static import _epochs as _static_epochs, _new_model, _run as _static_run, _setup
from test_incident_episodes import _timeline
from test_unverified_activation import _no_truth
from test_workbench_ui import _CRIT3C, _acc3c

_ROOT = Path(__file__).resolve().parents[1]
# conftest 已把資料夾指到暫存目錄；本檔會 import demo_app、建立產線，再確認一次
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))

_T = ["2026-01-01T00:00:00+08:00", "2026-02-01T00:00:00+08:00", "2026-03-01T00:00:00+08:00",
      "2026-04-01T00:00:00+08:00"]
_AT = "2026-10-15T10:00:00+08:00"
_AT2 = "2026-10-15T11:00:00+08:00"


def _walk(node):
    if isinstance(node, Component):
        yield node
        yield from _walk(getattr(node, "children", None))
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk(child)


def _text(node):
    out = []
    for c in _walk(node):
        kids = getattr(c, "children", None)
        for k in (kids if isinstance(kids, (list, tuple)) else [kids]):
            if isinstance(k, (str, int, float)):
                out.append(str(k))
    return "\n".join(out)


def _ids(node):
    return [c.id for c in _walk(node) if getattr(c, "id", None) is not None]


def _by_type(node, kind):
    return [c for c in _walk(node) if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == kind]


# ---------------------------------------------------------------- 夾具：真的模型檔＋登錄

def _store_env(root, monkeypatch, name, pattern):
    """一條線、依 pattern 建版本（"a"＝舊式已啟用、"p"＝待啟用），每個版本都存真的模型檔（同一段訓練列）。"""
    base = root / name
    base.mkdir()
    env = _env(base, monkeypatch)
    p = demo.create_process(env.reg, display_name=f"{name}線", dataset="synthetic", at=_T[0])
    store = AssetStore(env.reg)
    recs = []
    for i, kind in enumerate(pattern, start=1):
        b = _save_model(env.models, f"a_v{i}.joblib")
        recs.append(store.record_build(p["id"], path=f"a_v{i}.joblib", dataset="synthetic", golden_range=(3000, 3300),
                                       fingerprint_hi=b.fingerprint_hi, at=_T[min(i - 1, 3)], activate=kind == "a"))
    return SimpleNamespace(env=env, p=p, store=store, recs=recs, pid=p["id"])


def _wrap(s, frm, to, *, by="王小明", reason="PI201 已修好", at=_AT):
    return demo.rollback_current_model(s.env.reg, s.env.models, s.env.data, s.pid, from_id=frm, to_id=to, by=by,
                                       reason=reason, at=at)


def _refused(s, frm, to, match, *, exc=(ValueError, KeyError, OSError), **kw):
    raw = Path(s.env.reg).read_bytes()
    with pytest.raises(exc) as info:
        _wrap(s, frm, to, **kw)
    assert Path(s.env.reg).read_bytes() == raw  # 拒絕時登錄一個位元組都不變
    assert match in str(info.value), str(info.value)
    return str(info.value)


def test_trb1_rollback_wrapper_checks_everything_and_writes_nothing_when_refused(tmp_path, monkeypatch):
    """T-RB1 WHY：退回不能讓現役指向待啟用、已刪除、壞掉或被換掉的模型，不能在套用的線上做出不會生效的改動；按下去刪的、
    退到的必須是畫面上寫的那兩個；拒絕時不能寫一半，出路要做得到（設計 §5 a、規格 §3.3(2)）。"""
    from health_index.deploy import replay_workspace as rw
    from health_index.deploy.ingest import SourceCatalog
    # 成功：v1、v2 已啟用（v2 現役），v3 待啟用 → 刪 v2、現役回到 v1，v3 仍待啟用（目標不是「最高版未刪除」的 v3）
    s = _store_env(tmp_path, monkeypatch, "ok", "aap")
    v1, v2, v3 = (r["id"] for r in s.recs)
    rec = _wrap(s, v2, v1)
    assert rec["from"]["id"] == v2 and rec["to"]["id"] == v1
    assert s.store.get_process(s.pid)["current_model_id"] == v1
    ms = {m["id"]: m for m in s.store.list_models(s.pid, include_deleted=True)}
    assert ms[v2]["deleted"] is True and ms[v3]["pending_activation"] is True and not ms[v3]["deleted"]
    a = s.store.audit_log(s.pid)[0]
    assert a["action"] == "rollback_model" and a["actor"] == "王小明"
    assert (a["from_model_id"], a["to_model_id"], a["model_id"]) == (v2, v1, v2)
    assert "現役由 v2 退回 v1" in a["detail"] and "PI201 已修好" in a["detail"] and a["reason"] == "PI201 已修好"

    # (a) 只有一個版本
    s = _store_env(tmp_path, monkeypatch, "a", "a")
    _refused(s, s.recs[0]["id"], "x", "沒有可以退回的版本")
    # (b) 較舊的只有待啟用
    s = _store_env(tmp_path, monkeypatch, "b", "pa")
    _refused(s, s.recs[1]["id"], s.recs[0]["id"], "沒有可以退回的版本")
    # (c) 較舊的只有已刪除
    s = _store_env(tmp_path, monkeypatch, "c", "aa")
    s.store.soft_delete_model(s.recs[0]["id"], by="王小明")
    _refused(s, s.recs[1]["id"], s.recs[0]["id"], "沒有可以退回的版本")

    s = _store_env(tmp_path, monkeypatch, "d", "aa")
    v1, v2 = (r["id"] for r in s.recs)
    real_head = rw.ReplayWorkspace.head
    # (d) 這條線有工作區使用版本：退回不會改變首頁
    monkeypatch.setattr(rw.ReplayWorkspace, "head", lambda self, reg, pid: {"revision": 1, "binding_id": "b1"})
    _refused(s, v2, v1, "工作區使用版本")
    # (e) 使用版本無法判斷（不當成沒有）
    def unresolved(self, reg, pid):
        raise ValueError("這條線在 2 個位置各有一份使用版本紀錄")
    monkeypatch.setattr(rw.ReplayWorkspace, "head", unresolved)
    _refused(s, v2, v1, "無法判斷")
    # (p) catalog 鎖住或損壞
    def locked(self, reg, pid):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(rw.ReplayWorkspace, "head", locked)
    msg = _refused(s, v2, v1, "無法判斷", exc=ValueError)
    assert "database is locked" in msg
    monkeypatch.setattr(rw.ReplayWorkspace, "head", real_head)

    # (f) 產線已刪除
    s = _store_env(tmp_path, monkeypatch, "f", "aa")
    s.store.soft_delete_process(s.pid, by="王小明")
    _refused(s, s.recs[1]["id"], s.recs[0]["id"], "已移除")
    # (g)(h) 姓名、理由空白
    s = _store_env(tmp_path, monkeypatch, "g", "aa")
    v1, v2 = (r["id"] for r in s.recs)
    _refused(s, v2, v1, "請填寫姓名", by="  ")
    _refused(s, v2, v1, "請填寫退回的理由", reason=" ")
    # (i) 畫面開著時有人建了 v4 並設為現役 → 畫面上的 v2 已不是現役
    s.store.record_build(s.pid, path="a_v2.joblib", dataset="synthetic", golden_range=(3000, 3300),
                         fingerprint_hi=s.recs[1]["fingerprint_hi"], at=_T[3])
    _refused(s, v2, v1, "畫面上的版本已經不是目前的狀態", exc=RollbackStale)
    # (i2) 目標剛好仍是 v1、但現役已換人：畫面寫「刪 v2、退回 v1」，有人另建 v3 設為現役又刪了 v2 → 不得改刪畫面上
    # 沒寫的 v3（只比目標不比現役時，這裡會把 v3 刪掉；上面 (i) 的目標也跟著變，抓不到這個缺口）
    s = _store_env(tmp_path, monkeypatch, "i2", "aa")
    v1, v2 = (r["id"] for r in s.recs)
    b3 = _save_model(s.env.models, "a_v3.joblib")
    v3 = s.store.record_build(s.pid, path="a_v3.joblib", dataset="synthetic", golden_range=(3000, 3300),
                              fingerprint_hi=b3.fingerprint_hi, at=_T[2])["id"]
    s.store.soft_delete_model(v2, by="林工程師")
    _refused(s, v2, v1, "現役是 v3，可以退回的是 v1", exc=RollbackStale)
    assert s.store.get_process(s.pid)["current_model_id"] == v3
    raw = Path(s.env.reg).read_bytes()
    with pytest.raises(RollbackStale):  # registry 層自己也比（包裝之外的呼叫端繞不過）
        s.store.rollback_current(s.pid, expected_current_id=v2, expected_target_id=v1, by="王小明", reason="測試")
    assert Path(s.env.reg).read_bytes() == raw
    # (j) v3 現役、畫面寫退回 v2；按下前 v2 被刪 → 目標變 v1，不得改退到 v1
    s = _store_env(tmp_path, monkeypatch, "j", "aaa")
    v1, v2, v3 = (r["id"] for r in s.recs)
    s.store.soft_delete_model(v2, by="林工程師")
    _refused(s, v3, v2, "可以退回的是 v1", exc=RollbackStale)
    assert s.store.get_process(s.pid)["current_model_id"] == v3
    # (k) 目標的模型檔不見
    s = _store_env(tmp_path, monkeypatch, "k", "aa")
    os.remove(Path(s.env.models) / "a_v1.joblib")
    _refused(s, s.recs[1]["id"], s.recs[0]["id"], "不見或被換過")
    # (l) 目標的模型檔被換成另一個完好的模型檔（別段訓練列）：verify 照樣通過，要和登錄紀錄比才抓得到
    s = _store_env(tmp_path, monkeypatch, "l", "aa")
    _save_model(s.env.models, "a_v1.joblib", rows=slice(0, 300))
    _refused(s, s.recs[1]["id"], s.recs[0]["id"], "和登錄紀錄不符")
    # (l2)(l3) 模型檔沒動、指紋相符，但新紀錄（建模時把監控參數與每窗資料筆數寫進登錄，T-RB5 (a)）的這兩欄和模型檔
    # 不同：退回後評分用的是模型檔，和版本表、紅框寫的「監控 N 個參數、每窗 W 筆」對不上（登錄被手改，或模型檔被換成
    # 指紋恰好相同的另一個）。只比指紋時這兩例照退。參數換了順序也算不同（模型依順序對欄位）。
    def with_fields(name, edit):
        """v1、v2 都是新紀錄（登錄有監控參數與每窗資料筆數，同 build_model_for_process）；edit 改 v1 登錄的這兩欄。"""
        t = _store_env(tmp_path, monkeypatch, name, "")
        ids = []
        for i in (1, 2):
            b = _save_model(t.env.models, f"a_v{i}.joblib")
            cols, win = edit(list(b.x_columns), int(b.window)) if i == 1 else (list(b.x_columns), int(b.window))
            ids.append(t.store.record_build(t.pid, path=f"a_v{i}.joblib", dataset="synthetic",
                                            golden_range=(3000, 3300), fingerprint_hi=b.fingerprint_hi, at=_T[i - 1],
                                            x_columns=cols, window=win)["id"])
        return t, ids
    # 對照：兩欄都和模型檔相同 → 照常退回（證明下兩例被擋是因為那一欄不同，不是因為紀錄有這兩欄）
    s, (v1, v2) = with_fields("l1", lambda cols, win: (cols, win))
    assert _wrap(s, v2, v1)["to"]["id"] == v1
    s, (v1, v2) = with_fields("l2", lambda cols, win: (cols, win + 10))  # 只有每窗資料筆數不同
    _refused(s, v2, v1, "和登錄紀錄不符")
    s, (v1, v2) = with_fields("l3", lambda cols, win: (cols[::-1], win))  # 只有監控參數（順序）不同
    _refused(s, v2, v1, "和登錄紀錄不符")
    # (q) 模型檔自己的指紋被改、登錄也記同一個值：只有 verify=True 的重放抓得到
    s = _store_env(tmp_path, monkeypatch, "q", "")
    b = _save_model(s.env.models, "a_v1.joblib")
    b.fingerprint_hi += 0.01
    bundle_mod.save(b, str(Path(s.env.models) / "a_v1.joblib"))
    r1 = s.store.record_build(s.pid, path="a_v1.joblib", dataset="synthetic", golden_range=(3000, 3300),
                              fingerprint_hi=b.fingerprint_hi, at=_T[0])
    b2 = _save_model(s.env.models, "a_v2.joblib")
    r2 = s.store.record_build(s.pid, path="a_v2.joblib", dataset="synthetic", golden_range=(3000, 3300),
                              fingerprint_hi=b2.fingerprint_hi, at=_T[1])
    _refused(s, r2["id"], r1["id"], "不見或被換過")

    s = _store_env(tmp_path, monkeypatch, "m", "aa")
    v1, v2 = (r["id"] for r in s.recs)
    real_rw = storage.require_writable
    # (m) 資料不見或損壞：不寫
    def blocked(ctx, action, **kw):
        raise storage.StorageBlocked("模型資料夾找不到上次的紀錄。")
    monkeypatch.setattr(storage, "require_writable", blocked)
    _refused(s, v2, v1, "模型資料夾找不到上次的紀錄", exc=storage.StorageBlocked)
    # (o) 上次用的工作區使用版本在目前的資料管理資料夾找不到（搬走）：退回不會生效
    monkeypatch.setattr(storage, "require_writable", lambda ctx, action, **kw: storage.StorageState(
        lines={s.pid: "上次在 X"}))
    msg = _refused(s, v2, v1, "上次使用的版本找不到")
    assert "上次在 X" in msg
    monkeypatch.setattr(storage, "require_writable", real_rw)
    # (n) 綁了資料來源、目標和契約不符：出路是重建並啟用、再存一次改綁，不是「先改綁」（改綁只列現役的參數）
    monkeypatch.setattr(SourceCatalog, "binding_for", lambda self, ref: {"stream_id": "st1"})
    monkeypatch.setattr(SourceCatalog, "contract_problems",
                        lambda self, binding, bundle, model, **kw: ["PI201：這條線綁定資料來源時沒有列入這個參數"])
    msg = _refused(s, v2, v1, "PI201：這條線綁定資料來源時沒有列入這個參數")
    assert "重建一個含這些參數的版本並啟用" in msg and "先到產線頁「資料來源」改綁" not in msg
    assert "v2 期間綁定或改綁" in msg
    # 資料來源紀錄讀不到也擋（不猜）
    from health_index.deploy.ingest import SourceError
    def unreadable(self, ref):
        raise SourceError("catalog_unreadable", "資料管理資料庫讀不到")
    monkeypatch.setattr(SourceCatalog, "binding_for", unreadable)
    _refused(s, v2, v1, "讀不到這條線的資料來源紀錄")


def test_trb1_rollback_target_is_the_highest_older_activated_version():
    """T-RB1（純函式）WHY：目標＝刪掉現役之後 _recompute_current 會選的那一版；不是待啟用、不是已刪除；
    手改過登錄、目標版本號不小於現役時不提供退回（不變式不成立，不猜）。"""
    ms = [{"id": "v1", "version": 1, "deleted": False}, {"id": "v2", "version": 2, "deleted": False},
          {"id": "v3", "version": 3, "deleted": False, "pending_activation": True},
          {"id": "v4", "version": 4, "deleted": False}]
    assert rollback_target(ms, "v4")["id"] == "v2"
    assert rollback_target(ms[:3], "v2")["id"] == "v1"
    assert rollback_target(ms, "v2") is None  # 現役以外還有更高版已啟用（手改過登錄）：不提供
    assert rollback_target(ms, "v1") is None
    assert rollback_target(ms, None) is None and rollback_target(ms, "nope") is None
    assert rollback_target([{**ms[0], "deleted": True}, ms[1]], "v2") is None
    assert rollback_target([{**ms[3], "deleted": True}, ms[1]], "v4") is None  # 現役已刪除
    assert rollback_target([ms[3], {**ms[1], "version": 5}], "v4") is None  # 目標版本號不小於現役


# ---------------------------------------------------------------- T-RB2：資料流、靜態線的 epoch 與待辦

def test_trb2_stream_rollback_is_a_new_epoch_scored_by_the_older_version_and_keeps_one_case(tmp_path, monkeypatch):
    """T-RB2 WHY（Claude 16:26 先查清「換回原版本之後，自動監控和待辦的計數接不接得上」）：退回不能重開或重複開案，也不能
    改判 v2 評過的段；說明句不能把較舊的版本說成「新版本」，也不寫「已刪除」（版本號變小也可能是登錄從備份還原）。"""
    env = _env(tmp_path, monkeypatch)
    line = _line(env, "A 線")
    _write(line.folder, _csv(range(0, 50)))
    assert _run(env).exit_code == 0
    v2 = _new_version(env, line, "a_v2.joblib")
    _write(line.folder, _csv(range(0, 80), drift=range(60, 80)))
    assert _run(env).exit_code == 0
    [first] = env.inc.list()
    assert first["kind"] == "process"
    e1, e2 = _epochs(env, line.key)
    before = _scores(env, e2["id"])
    v1 = f"{line.p['id']}__v1"
    demo.rollback_current_model(env.reg, env.models, env.data, line.p["id"], from_id=v2["id"], to_id=v1,
                                by="王小明", reason="PI201 已修好", at=_AT)
    _write(line.folder, _csv(range(0, 110), drift=range(60, 110)))
    assert _run(env).exit_code == 0
    eps = _epochs(env, line.key)
    assert [e["seq"] for e in eps] == [1, 2, 3] and eps[2]["id"] != eps[0]["id"]
    e3 = eps[2]
    assert {"item": "model", "from": "v2", "to": "v1", "rollback": True} in e3["changes"]
    assert "改回較舊的 v1 評分（原 v2）" in e3["note"] and "已評過的時段不重算" in e3["note"]
    assert "新版本" not in e3["note"] and "已刪除" not in e3["note"]
    assert all(sc["model_label"] == "v1" for sc in _scores(env, e3["id"]))
    assert _scores(env, e2["id"]) == before  # v2 評過的段不改判
    _still_one_case(env, line, first, "model_changed")
    [(carry,)] = _rows(env, "SELECT carry FROM monitor_state WHERE epoch_id=?", e3["id"])
    assert json.loads(carry)["warmup"]["windows"] == 1  # k−1：用 v1 從前一段重算計數、不存
    assert e3["settings"]["stop_gap_minutes"] == e2["settings"]["stop_gap_minutes"]
    view = monitor.line_view(env.data, policy.line_ref(line.p), points=True, registry_path=env.reg)
    assert "reentry_error" not in json.dumps(view, ensure_ascii=False, default=str)


def test_trb2b_static_rollback_rescores_the_whole_data_and_keeps_cases(tmp_path, monkeypatch):
    """T-RB2b WHY（設計 §12 後第二條 E）：靜態線換現役後是整份重新評分，說「不重算」是錯話（Rule 12）；同一段異常
    仍併入原待辦，件數不變。"""
    s = _setup(tmp_path, monkeypatch, _timeline("NNAAAN"))
    _static_run(s)
    m2 = _new_model(s)
    _static_run(s, now="2026-10-08T09:05:00+08:00")
    n_before = len(s.inc.list())
    AssetStore(s.reg).rollback_current(s.p["id"], expected_current_id=m2["id"], expected_target_id=s.m["id"],
                                       by="王小明", reason="測試")
    _static_run(s, now="2026-10-08T09:10:00+08:00")
    eps = _static_epochs(s.data, s.key)
    assert len(eps) == 3 and eps[2]["reason"] == "model_changed"
    assert any(c.get("item") == "model" and c.get("rollback") is True for c in eps[2]["changes"])
    assert "已用 v1 把這份資料整份重新評分" in eps[2]["note"] and "不重算" not in eps[2]["note"]
    assert "改回較舊的 v1 評分（原 v2）" in eps[2]["note"]
    assert len(s.inc.list()) == n_before


def test_trb3_rollback_wording_depends_on_line_kind_and_never_says_new_version():
    """T-RB3 WHY：HEAD 的「之後的新資料用新版本評分」用在退回時是錯話；紅框後果兩種線不能同一句（資料流不重算已評過的
    時段、靜態線整份重評）；較舊的待啟用版本退回後會變可以啟用，要照實揭露。"""
    old = {"mode": "stream", "model": {"id": "A__v2", "version": 2, "label": "v2", "kind": "model"}}
    to_v1 = {"mode": "stream", "model": {"id": "A__v1", "version": 1, "label": "v1", "kind": "model"}}
    to_v3 = {"mode": "stream", "model": {"id": "A__v3", "version": 3, "label": "v3", "kind": "model"}}
    [ch] = monitor._changes(old, to_v1)
    assert ch == {"item": "model", "from": "v2", "to": "v1", "rollback": True}
    assert "rollback" not in monitor._changes(old, to_v3)[0]
    ws_old = {"mode": "stream", "model": {"id": "b2", "version": 2, "label": "工作區 r2", "kind": "workspace"}}
    ws_new = {"mode": "stream", "model": {"id": "b1", "version": 1, "label": "工作區 r1", "kind": "workspace"}}
    assert "rollback" not in monitor._changes(ws_old, ws_new)[0]
    static_old = {"mode": "static", "model": {"id": "A__v2", "version": 2, "label": "v2"}}
    static_new = {"mode": "static", "model": {"id": "A__v1", "version": 1, "label": "v1"}}
    assert monitor._changes(static_old, static_new)[0].get("rollback") is True
    live = monitor._epoch_note("model_changed", [ch], _AT, mode="stream")
    static = monitor._epoch_note("model_changed", [ch], _AT, mode="static")
    assert "改回較舊的 v1" in live and "已評過的時段不重算" in live
    assert "整份重新評分" in static and "不重算" not in static
    for text in (live, static):
        assert "已刪除" not in text and "新版本" not in text
    opening = monitor._epoch_note("model_changed", [ch], _AT, mode="stream", opening=True)
    assert "改回較舊的 v1 評分（原 v2）" in opening and "已評過" not in opening and "併入" not in opening

    info = {"pid": "A", "from": {"id": "A__v2", "version": 2},
            "to": {"id": "A__v1", "version": 1, "n_params": 3, "window": 30, "unverified": False},
            "live": True, "gate": "用目前的判斷規則看，v1 可以啟用；退回不重新檢查這一點（恢復的是先前核可過的狀態）。",
            "newer_pending": []}
    text = str(wb.rollback_panel(info, actor="王小明"))
    assert "已評過的時段不重算、維持原判" in text and "監控 3 個參數、每窗 30 筆、一般啟用" in text
    assert "現役 v2 會被標成已刪除" in text and "中間若還啟用過別的版本，要一版一版退" in text
    text = str(wb.rollback_panel({**info, "live": False}, actor="王小明"))
    assert "整份重新評分" in text and "不重算" not in text
    text = str(wb.rollback_panel({**info, "newer_pending": [3]}, actor="王小明"))
    assert "待啟用的 v3 比 v1 新，可以按啟用（仍要通過啟用條件）" in text
    text = str(wb.rollback_panel({**info, "to": {**info["to"], "n_params": None, "unverified": True}}, actor=""))
    assert "監控參數與每窗資料筆數讀不到、效能未驗證" in text


# ---------------------------------------------------------------- T-RB4～T-RB7：畫面

def _ui_paths(tmp_path, monkeypatch):
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(ui, "_MODELS_DIR", str(models))
    monkeypatch.setattr(ui, "_REGISTRY", str(models / "registry.json"))
    monkeypatch.setattr(ui, "_INCIDENTS", str(models / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(tmp_path / "ws"))
    return AssetStore(ui._REGISTRY)


def _ui_line(store, pattern, *, models_dir=None):
    """登錄一條線（"a"＝舊式已啟用、"p"＝待啟用）；給 models_dir 就存真的模型檔。"""
    p = store.create_process(display_name="甲線", dataset="synthetic", by="王小明", at=_T[0])
    recs = []
    for i, kind in enumerate(pattern, start=1):
        fp = 0.9
        if models_dir is not None:
            fp = _save_model(models_dir, f"a__v{i}.joblib").fingerprint_hi
        recs.append(store.record_build(p["id"], path=f"a__v{i}.joblib", dataset="synthetic", golden_range=[0, 10],
                                       fingerprint_hi=fp, by="王", at=_T[min(i - 1, 3)], activate=kind == "a"))
    return p, recs


def _revert_steps(body):
    return [i for i in _ids(body) if isinstance(i, dict) and i.get("type") == "ui-step" and i.get("step") == "revert"]


def test_trb4_rollback_box_only_where_it_works_and_is_a_two_step_red_action(tmp_path, monkeypatch):
    """T-RB4 WHY（UI-G1 §1.3 危險動作）：退回會刪除現役、改變監看用的模型，要兩步紅框、寫明以誰的名義；套用工作區版本的線
    退回不會改變首頁，出現就是假出路；畫面也不能叫人按不存在的按鈕（啟用區舊句「沒有一鍵改回」要改）。"""
    store = _ui_paths(tmp_path, monkeypatch)
    p, (r1, r2) = _ui_line(store, "aa")
    body = ui._history_body(p["id"], 0, 0, "王小明")
    assert "hist-revert" in _ids(body)
    [box] = [d for d in _walk(body) if type(d).__name__ == "Details" and "pg-danger" in (d.className or "")
             and _by_type(d, "rollback-model")]
    assert not getattr(box, "open", False)
    assert _text(box.children[0]).startswith("退回上一個啟用過的版本（v1）")
    [final] = _by_type(box, "rollback-model")
    assert "danger" in final.className and final.children == "以 王小明 的名義退回 v1" and not final.disabled
    [label] = _by_type(box, "rollback-label")
    assert label.data == {"action": "退回 v1", "from_id": r2["id"], "to_id": r1["id"]}
    [step] = _revert_steps(body)
    [btn] = [c for c in _walk(body) if getattr(c, "id", None) == step]
    assert "去退回 v1" in _text(btn) and "danger" not in (getattr(btn, "className", "") or "")
    [final] = _by_type(ui._history_body(p["id"], 0, 0, ""), "rollback-model")
    assert final.disabled and final.children == "請先填姓名，再退回 v1"

    def none_of(body, case):
        assert "hist-revert" not in _ids(body) and not _revert_steps(body), case

    # (v)(vi) 套用工作區版本的線、使用版本無法判斷
    real_head = ui._workspace_head
    monkeypatch.setattr(ui, "_workspace_head", lambda _c: {"revision": 1, "binding_id": "b1"})
    none_of(ui._history_body(p["id"], 0, 0, "王小明"), "v")
    monkeypatch.setattr(ui, "_workspace_head", lambda _c: {"unresolved": "這條線在 2 個位置各有一份使用版本紀錄"})
    none_of(ui._history_body(p["id"], 0, 0, "王小明"), "vi")
    monkeypatch.setattr(ui, "_workspace_head", real_head)
    # (viii) 上次用的工作區版本找不到（搬走）
    real_inspect = storage.inspect
    monkeypatch.setattr(storage, "inspect", lambda ctx: storage.StorageState(lines={p["id"]: "上次在 X"}))
    none_of(ui._history_body(p["id"], 0, 0, "王小明"), "viii")
    monkeypatch.setattr(storage, "inspect", real_inspect)
    # (vii) 產線已刪除
    store.soft_delete_process(p["id"], by="王小明")
    none_of(ui._history_body(p["id"], 0, 0, "王小明"), "vii")
    # (ii) 只有一個版本、(iii) 較舊的只有待啟用、(iv) 較舊的只有已刪除
    for case, pattern in (("ii", "a"), ("iii", "pa"), ("iv", "aa")):
        q, recs = _ui_line(store, pattern)
        if case == "iv":
            store.soft_delete_model(recs[0]["id"], by="王小明")
        none_of(ui._history_body(q["id"], 0, 0, "王小明"), case)

    pending = {"id": "A__v3", "version": 3, "pending_activation": True, "acceptance": _acc3c()}
    text = _text(wb.activation_panel(pending, current={"id": "A__v2", "version": 2}, criteria=_CRIT3C, actor="王小明"))
    assert "可以啟用" in text  # 後果句只在可以啟用時出現
    assert "畫面上沒有一鍵改回舊版本" not in text
    assert "之後要改回 v2，到產線頁「模型與版本」分頁按「退回上一個啟用過的版本」（v3 會被標成已刪除）" in text


def _consequence(body):
    """退回紅框（hist-revert）的後果段落（一整段字）。"""
    [box] = [c for c in _walk(body) if getattr(c, "id", None) == "hist-revert"]
    [p] = [c for c in _walk(box) if "pg-danger-consequence" in (getattr(c, "className", None) or "")]
    return p.children


def _finish_note(body):
    """步驟條「⑤ 啟用或回退」那一格的說明句。"""
    [cell] = [c for c in _walk(body) if getattr(c, "className", None) == "pg-step"
              and _text(c.children[0]) == "⑤ 啟用或回退"]
    [note] = [c for c in _walk(cell) if type(c).__name__ == "Small"]
    return note.children


_REVERT_NOTE = "要改回上一個啟用過的 v1，用版本表上方的「退回上一個啟用過的版本」（紅框，要填姓名與理由）。"
_NO_RECHECK = "；退回不重新檢查這一點（恢復的是先前核可過的狀態）。"


def test_trb4b_rollback_box_is_worked_out_from_this_lines_records_and_todays_rules(tmp_path, monkeypatch):
    """T-RB4 補（程式審查在複本確認：T-RB3 只拿手寫的 info 測 wb.rollback_panel，demo_app._rollback_info 算錯、
    _history_body 傳錯值照樣綠）。WHY：紅框寫的是「按下去這條線會怎樣」，每一句都要從這條線的紀錄算出來，按的人才不會
    被錯話帶著走——
    - 綁了資料來源的線，已評過的時段不重算；沒綁的靜態線整份重新評分。兩句互換都是錯話（Rule 12；T-RB2、T-RB2b 是
      自動監控真的這樣做）；
    - 退回不重跑啟用關卡（規格 §11 D3），但目標用目前的規則看不能啟用、或只能以效能未驗證啟用時，要照實寫出原因與標示
      （恢復的是先前核可過的狀態，按的人要知道那一版現在的處境）；
    - 夾在中間的待啟用版本，退回後會變成比現役新、可以按啟用：不寫出來，等於悄悄改變了它的處境（設計疑點 9）；
    - 步驟條 ⑤ 要指到紅框本身：畫面不能叫人去找不存在的按鈕。"""
    store = _ui_paths(tmp_path, monkeypatch)
    # (1) 沒綁資料來源的線、目標 v1 是舊格式驗收（用目前的規則看不能啟用）
    p, _ = _ui_line(store, "aa")
    body = ui._history_body(p["id"], 0, 0, "王小明")
    text = _consequence(body)
    # 靜態線退回後整份重評（T-RB2b）：寫「不重算」是錯話
    assert "自動監控下一輪起用 v1 把這份資料整份重新評分" in text and "不重算" not in text
    # 不能啟用要寫出原因（舊格式驗收），不能寫成「可以啟用」、也不能只寫「不能啟用」而不說為什麼
    assert "用目前的判斷規則看，v1 不能啟用（這個版本的驗收是舊格式，沒有量基準段外的正常資料）" + _NO_RECHECK in text
    # ⑤ 只有退回可做：說明句指到版本表上方的紅框
    assert _finish_note(body) == _REVERT_NOTE
    # (2) 有比現役新的待啟用 v3：⑤ 先講啟用、再指到紅框（兩件事都做得到，少講一件就少一條出路）
    q, _ = _ui_line(store, "aap")
    assert _finish_note(ui._history_body(q["id"], 0, 0, "王小明")) == (
        "啟用在下方版本表（能不能啟用、原因寫在那一列）。" + _REVERT_NOTE)
    # (3) v1 啟用、v2 待啟用、v3 啟用＝現役：退回 v1 後 v2 比現役新、可以按啟用，要寫出來
    q, _ = _ui_line(store, "apa")
    assert "退回後，待啟用的 v2 比 v1 新，可以按啟用（仍要通過啟用條件）。" in _consequence(
        ui._history_body(q["id"], 0, 0, "王小明"))
    # (4) 目標 v1 是以效能未驗證啟用的（自家資料沒有標準答案）：改用它的那一句與目前規則那一句都要標效能未驗證
    q = store.create_process(display_name="丙線", dataset="synthetic", by="王小明", at=_T[0])
    b = _save_model(ui._MODELS_DIR, "c__v1.joblib")
    m1 = store.record_build(q["id"], path="c__v1.joblib", dataset="synthetic", golden_range=[0, 10],
                            fingerprint_hi=b.fingerprint_hi, acceptance=_no_truth(), at=_T[0], activate=False)
    store.activate_model(m1["id"], by="李主任", at=_T[0], note="先上線", criteria=_CRIT3C, acknowledge_unverified=True)
    store.record_build(q["id"], path="c__v2.joblib", dataset="synthetic", golden_range=[0, 10], fingerprint_hi=0.9,
                       at=_T[1])  # 舊式已啟用＝現役
    text = _consequence(ui._history_body(q["id"], 0, 0, "王小明"))
    assert "改用 v1（監控 2 個參數、每窗 10 筆、效能未驗證）" in text
    assert "用目前的判斷規則看，v1 可以啟用（效能未驗證）" + _NO_RECHECK in text
    # (5) 綁了資料來源的線（test_monitor_stream 的夾具：真的檔案資料來源，不 monkeypatch 判斷）：已評過的不重算
    base = tmp_path / "bound"
    base.mkdir()
    env = _env(base, monkeypatch)
    for name, value in (("_MODELS_DIR", env.models), ("_REGISTRY", env.reg), ("_INCIDENTS", env.incidents),
                        ("_DATA_DIR", env.data)):
        monkeypatch.setattr(ui, name, value)
    line = _line(env, "B 線")
    _new_version(env, line, "a_v2.joblib")
    text = _consequence(ui._history_body(line.p["id"], 0, 0, "王小明"))
    assert "自動監控下一輪起，之後的新資料用 v1 評分，已評過的時段不重算、維持原判。" in text
    assert "整份重新評分" not in text


def test_trb5_version_table_lists_each_versions_parameters_and_window(tmp_path, monkeypatch):
    """T-RB5 WHY：等料第 2 步要照原版本勾參數、選同一段、填每窗資料筆數，不必問人；寫錯會讓重建的版本和原版本不同
    （HEAD 的 golden 欄是訓練用的前半，照填會建出前半的前半）。讀不到就寫讀不到，不拿資料集的全部參數或預設筆數頂替。"""
    # (a) 新建版本把監控參數（依模型順序）與每窗資料筆數寫進登錄
    reg, md = str(tmp_path / "a" / "registry.json"), str(tmp_path / "a")
    os.makedirs(md)
    p = demo.create_process(reg, display_name="A", dataset="synthetic", at=_AT)
    feats = ["x00", "x01", "x02"]
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=30, at=_AT, features=feats)
    assert r["saved"] is True
    rec = AssetStore(reg).list_models(p["id"])[0]
    assert rec["x_columns"] == list(bundle_mod.load(os.path.join(md, rec["path"]), verify=False).x_columns) == feats
    assert rec["window"] == 30

    store = _ui_paths(tmp_path, monkeypatch)
    q = store.create_process(display_name="乙線", dataset="synthetic", by="王小明", at=_T[0])
    # (b) 舊紀錄（沒有兩欄）→ 讀模型檔：3 欄、每窗 20 筆（不是資料集的 10 個參數、不是預設 60）
    G = np.round(np.random.default_rng(3).normal(size=(300, 3)) * [0.1, 0.02, 1.0] + [80.0, 2.0, 50.0], 6)
    X = HealthIndex().fit(G)
    cols3 = ["x07", "x02", "x05"]
    b = build_bundle("A", X, cols3, golden=G, created_at="t", window=20, compute_fwer=False)
    bundle_mod.save(b, os.path.join(ui._MODELS_DIR, "b__v1.joblib"))
    store.record_build(q["id"], path="b__v1.joblib", dataset="synthetic", golden_range=[0, 300],
                       fingerprint_hi=b.fingerprint_hi, at=_T[0])
    # (c) 舊紀錄、模型檔不見 → 兩格都「讀不到」
    store.record_build(q["id"], path="b__v2.joblib", dataset="synthetic", golden_range=[0, 300],
                       fingerprint_hi=0.9, at=_T[1])
    # (d) 8 個參數 → 收合
    cols8 = [f"T{i}" for i in range(8)]
    store.record_build(q["id"], path="b__v3.joblib", dataset="synthetic", golden_range=[0, 300], fingerprint_hi=0.9,
                       at=_T[2], x_columns=cols8, window=60)
    body = ui._history_body(q["id"], 0, 0, "王小明")
    [table] = [c for c in _walk(body) if type(c).__name__ == "Table"
               and "監控參數" in _text(c.children[0])]
    heads = [_text(th) for th in _walk(table.children[0]) if type(th).__name__ == "Th"]
    assert heads[:5] == ["版本", "狀態", "golden", "監控參數", "每窗資料筆數"]
    rows = [tr for tr in _walk(table.children[1]) if type(tr).__name__ == "Tr"]
    cells = [[td for td in tr.children] for tr in rows]
    assert _text(cells[0][3]) == "3 個：x07、x02、x05" and _text(cells[0][4]) == "20 筆"
    assert _text(cells[1][3]) == "讀不到" and _text(cells[1][4]) == "讀不到"
    assert "8 個：T0、T1、T2…（展開）" in _text(cells[2][3]) and "T7" in _text(cells[2][3])
    assert _text(cells[2][4]) == "60 筆"
    assert isinstance(wb.version_params_cell(cols8), Component)
    # (e) golden 格：自家資料寫選的段（訓練用的列不同時括號附上）；沒有選段的舊紀錄照實寫「訓練用的列」
    own = {"golden_range": [0, 2850], "provenance": {"baseline_span": {"rows": [0, 5700]}}}
    assert wb.version_golden_cell(own) == "選段 [0:5700]（訓練用 [0, 2850]）"
    assert wb.version_golden_cell({"golden_range": [0, 300]}) == "訓練用的列 [0, 300]"
    assert wb.version_golden_cell({"golden_range": [10, 300],
                                   "provenance": {"baseline_span": {"rows": [10, 300]}}}) == "選段 [10:300]"
    assert wb.version_golden_cell({}) == "讀不到"
    assert _text(cells[0][2]) == "訓練用的列 [0, 300]"
    store.record_build(q["id"], path="b__v4.joblib", dataset="synthetic", golden_range=[0, 2850], fingerprint_hi=0.9,
                       at=_T[3], provenance={"baseline_span": {"rows": [0, 5700]}})
    assert "選段 [0:5700]（訓練用 [0, 2850]）" in _text(ui._history_body(q["id"], 0, 0, "王小明"))


def test_trb6_rollback_is_audited_and_shown_on_the_timeline(tmp_path):
    """T-RB6 WHY：退回改變監看用的模型，要查得到誰、何時、為什麼；HEAD 只會多一列「v2 已刪除」，「目前使用」標回 v1
    原本的建立／啟用列（日期比 v2 早），看不出退回。"""
    reg = str(tmp_path / "registry.json")
    store = AssetStore(reg)
    p = store.create_process(display_name="甲線", dataset="synthetic", by="王小明", at=_T[0])
    v = [store.record_build(p["id"], path=f"a__v{i}.joblib", dataset="synthetic", golden_range=[0, 10],
                            fingerprint_hi=0.9, at=_T[i - 1], activate=i < 3)["id"] for i in (1, 2, 3)]
    store.rollback_current(p["id"], expected_current_id=v[1], expected_target_id=v[0], by="王小明",
                           reason="PI201 已修好", at=_AT)
    h = store.history(p["id"])
    rows = wb.version_timeline(h["models"], [], audit=h["audit"], current_model_id=v[0], head_binding_id=None)
    [rb] = [r for r in rows if r["text"] == "退回 v1 為現役（刪除 v2）"]
    assert rb["who"] == "王小明" and "PI201 已修好" in rb["detail"] and rb["current"] is True
    assert [r for r in rows if r["current"]] == [rb]
    assert not [r for r in rows if r["text"] == "v2 已刪除"]
    store.soft_delete_model(v[2], by="林工程師", at=_AT2)  # 不是退回刪的照舊
    h = store.history(p["id"])
    rows = wb.version_timeline(h["models"], [], audit=h["audit"], current_model_id=v[0], head_binding_id=None)
    assert [r for r in rows if r["text"] == "v3 已刪除"]

    # 退回到同一版本兩次：標的是最後一次那一列
    reg2 = str(tmp_path / "registry2.json")
    s2 = AssetStore(reg2)
    q = s2.create_process(display_name="乙線", dataset="synthetic", by="王小明", at=_T[0])
    w = [s2.record_build(q["id"], path=f"b__v{i}.joblib", dataset="synthetic", golden_range=[0, 10],
                         fingerprint_hi=0.9, at=_T[i - 1])["id"] for i in (1, 2)]
    s2.rollback_current(q["id"], expected_current_id=w[1], expected_target_id=w[0], by="王小明", reason="第一次",
                        at=_AT)
    w3 = s2.record_build(q["id"], path="b__v3.joblib", dataset="synthetic", golden_range=[0, 10], fingerprint_hi=0.9,
                         at="2026-10-15T10:30:00+08:00")["id"]
    s2.rollback_current(q["id"], expected_current_id=w3, expected_target_id=w[0], by="李主任", reason="第二次",
                        at=_AT2)
    h = s2.history(q["id"])
    rows = wb.version_timeline(h["models"], [], audit=h["audit"], current_model_id=w[0], head_binding_id=None)
    [cur] = [r for r in rows if r["current"]]
    assert cur["text"] == "退回 v1 為現役（刪除 v3）" and cur["who"] == "李主任" and "第二次" in cur["detail"]


def _click(monkeypatch, pid):
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(
        triggered_id={"type": "rollback-model", "pid": pid}, triggered=[{"value": 1}],
        states_list=[[{"id": {"type": "rollback-actor", "pid": pid}}], [{"id": {"type": "rollback-reason", "pid": pid}}],
                     [{"id": {"type": "rollback-label", "pid": pid}}]]))


def test_trb7_rollback_callback_only_uses_the_ids_shown_on_screen(tmp_path, monkeypatch):
    """T-RB7 WHY（規格 §3.5(6)、§9）：按下去刪的、退到的必須是畫面寫的那兩個；callback 若改用 rollback_target 重算，過時
    保護就失效，而只測包裝的測試照樣綠。連點兩下時第二下不能把成功蓋成警告。"""
    store = _ui_paths(tmp_path, monkeypatch)
    p, (r1, r2, r3) = _ui_line(store, "aaa", models_dir=ui._MODELS_DIR)
    pid = p["id"]
    _click(monkeypatch, pid)
    raw = Path(ui._REGISTRY).read_bytes()
    # (a) 畫面過時（現役其實是 v3）：不得改退 v3→v2
    out, fb = ui._rollback([1], ["王小明"], ["測試"], [{"action": "退回 v1", "from_id": r2["id"], "to_id": r1["id"]}])
    assert out is no_update and "沒有退回" in str(fb)
    assert Path(ui._REGISTRY).read_bytes() == raw
    # (b) 讀不到畫面上的版本
    out, fb = ui._rollback([1], ["王小明"], ["測試"], [None])
    assert out is no_update and "沒有退回" in str(fb) and "重新整理" in str(fb)
    assert Path(ui._REGISTRY).read_bytes() == raw
    # 姓名、理由空白
    out, fb = ui._rollback([1], [" "], ["測試"], [{"action": "退回 v2", "from_id": r3["id"], "to_id": r2["id"]}])
    assert out is no_update and "請先填姓名" in str(fb)
    out, fb = ui._rollback([1], ["王小明"], [""], [{"action": "退回 v2", "from_id": r3["id"], "to_id": r2["id"]}])
    assert out is no_update and "請填寫退回的理由" in str(fb)
    assert Path(ui._REGISTRY).read_bytes() == raw
    # (c) 正確的 label 連按兩次
    label = {"action": "退回 v2", "from_id": r3["id"], "to_id": r2["id"]}
    out, fb = ui._rollback([1], ["王小明"], ["測試"], [label])
    assert out is not no_update and "已退回" in str(fb) and "現役改回 v2（王小明）" in str(fb)
    assert store.get_process(pid)["current_model_id"] == r2["id"]
    after = Path(ui._REGISTRY).read_bytes()
    out, fb = ui._rollback([2], ["王小明"], ["測試"], [label])
    assert out is no_update and "已經退回過了" in str(fb) and "沒有退回" not in str(fb)
    assert Path(ui._REGISTRY).read_bytes() == after
