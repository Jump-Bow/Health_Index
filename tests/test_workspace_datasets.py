"""用自家檔案資料建第一個模型（P1-7 檔案部分、D4；監控設計批次 4，T-W1–T-W14）WHY 測試（Rule 9）。

WHY：建模精靈原本只能選示範資料（tep_tp、tep），所有計算都以「資料集名稱」呼叫 ``adapters.registry.build``。
使用者的真實資料只能經資料管理匯入成「資料版本」，卻沒有路可以拿它從零建第一個模型（T3 卡住的地方）。
本批把資料版本當成資料集（``ws-<快照 id>-m<機台序號>``），由解析器依環境變數自己找資料管理資料夾（不靠各程式先註冊，
附錄 A3 C2「換一個程式就失聯」），並用與資料管理「建立候選」同一套正常基準段規則。
自家資料沒有標準答案：驗收必須誠實呈現「偵測力未驗證」「段外未量測」，不得造出任何真值；本批啟用規則維持嚴格
（豁免「偵測力未驗證」、啟用為現役（效能未驗證）在批次 4b，使用者已裁決 Q-M1 (b)）。

情境（每小時一筆、3 個參數、480 列、台灣時間）：
- 第 60 列 TEMP＝-9999（已宣告的無效值代碼）；第 200–229 列是維修（mode＝maintenance）；
- 第 0–249 列生產段 C1、250 起 C2；第 359、360 列之間停機 10 小時；第 440 列起換產品 B。
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from health_index.adapters import registry
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.candidate_workspace import training_problems
from health_index.deploy.data_workspace import DataWorkspace
from frontend import demo_app  # noqa: F401 先在 conftest 的隔離路徑下載入（demo_app 載入時就固定路徑；夾具之後才改環境變數）

FEATURES = ["FEED", "TEMP", "PRES"]
UNITS = {"FEED": "t/h", "TEMP": "C", "PRES": "bar"}
N = 480
W = 20
_AT = "2026-10-09T09:00:00+08:00"
CONFIRM = {"stable": True, "qualified": True, "actor": "王小明", "note": "9 月品質月報、操作日誌第 12 頁"}
_PROJECT = Path(__file__).resolve().parents[1]


def _values():
    rng = np.random.default_rng(11)
    z = rng.normal(size=(N, 2))
    v = np.c_[10 + z[:, 0], 50 + 0.97 * z[:, 0] + 0.25 * z[:, 1], 3 + z[:, 1]]
    v[60, 1] = -9999
    return v


def _csv(values=None):
    v = _values() if values is None else values
    t = pd.date_range("2026-09-01 08:00", periods=N, freq="h")
    t = t.where(np.arange(N) < 360, t + pd.Timedelta(hours=10))  # 第 360 列起停機 10 小時後才回來
    mode = np.where((np.arange(N) >= 200) & (np.arange(N) < 230), "maintenance", "steady")
    product = np.where(np.arange(N) >= 440, "B", "A")
    campaign = np.where(np.arange(N) >= 250, "C2", "C1")
    frame = pd.DataFrame({"時間": t.strftime("%Y-%m-%d %H:%M:%S"), "FEED": v[:, 0], "TEMP": v[:, 1], "PRES": v[:, 2],
                          "產品": product, "機台": "L1", "模式": mode, "批次": campaign})
    return frame.to_csv(index=False).encode("utf-8")


def _mapping():
    return dict(timestamp="時間", features=list(FEATURES), timezone="Asia/Taipei", machine_column="機台",
                product_column="產品", machine=None, product=None, mode_column="模式", campaign_column="批次",
                mode=None, y_column=None, units=dict(UNITS), sample_seconds=3600,
                invalid_codes={c: [-9999, -99999, 99999] for c in FEATURES})


@pytest.fixture
def own(tmp_path, monkeypatch):
    """一份資料管理的資料版本（每小時一筆），環境變數指到這次測試的資料夾（只設環境變數，不呼叫任何註冊）。"""
    ws = tmp_path / "ws"
    md = tmp_path / "models"
    md.mkdir()
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(ws))  # 解析器依環境變數找資料管理資料夾（模型資料夾直接傳路徑）
    store = DataWorkspace(ws)
    up = store.upload("a_line_sept.csv", _csv())
    rec = store.create_snapshot(up["id"], _mapping(), title="A 線 9 月")
    from health_index.deploy import workspace_datasets as wsd
    name = wsd.dataset_name(rec["id"], 1)
    return dict(ws=ws, md=md, reg=str(md / "registry.json"), rec=rec, name=name, store=store)


def _line_with_gap(own, display_name="A 線", gap=240):
    """建立一條用這份資料的產線，並為它設定停機門檻（每小時一筆 → 全系統預設 30 分鐘會衝突）。"""
    p = demo.create_process(own["reg"], display_name=display_name, dataset=own["name"], at=_AT)
    demo.set_line_policy(own["reg"], own["ws"], p["id"], "stop_gap_minutes", gap, by="王小明", reason="每小時一筆",
                         expected_version=policy.read(own["ws"])["version"])
    return p


def _snap(own, pid):
    return policy.snapshot(own["ws"], at=_AT, line=policy.line_ref(AssetStore(own["reg"]).get_process(pid)))


def _build(own, pid, golden=(70, 190), confirmation=CONFIRM, **kw):
    return demo.build_model_for_process(own["reg"], str(own["md"]), pid, golden=golden, window=W, at=_AT,
                                        policy=_snap(own, pid), confirmation=confirmation, **kw)


# ---------------------------------------------------------------- T-W1 解析

def test_tw1_snapshot_resolves_to_a_dataset_without_any_fake_truth(own):
    """T-W1 WHY：自家資料不能被當成有標準答案——任何假真值（golden 標記、偏移標記、編出來的 Y 時鐘）都會讓驗收冒稱
    偵測力或乾淨回歸。x 欄＝資料版本的製程參數、時間有時區；y_timestamp 必須是 NaT（不等於 timestamp，骨架契約上
    不編造 Y 的採樣時間）。名稱只含 [a-z0-9-]（純中文產線名時會被拿去組模型檔名，Windows 不能含 : 或 @）。"""
    import re
    ds, gt = registry.build(own["name"])
    assert re.fullmatch(r"ws-[0-9a-f]{32}-m1", own["name"])
    assert list(gt.x_columns) == FEATURES and list(ds.x_columns) == FEATURES
    assert ds.frame["timestamp"].dt.tz is not None and len(ds.frame) == N
    assert not np.asarray(gt.golden_mask).any() and gt.drift_mask is None
    assert ds.frame["y_value"].isna().all() and ds.frame["y_timestamp"].isna().all()
    assert np.isnan(ds.frame.loc[60, "TEMP"])  # 已宣告的 -9999 是無效值（NaN），不補值
    assert set(ds.frame["mode"]) == {"steady", "maintenance"} and set(ds.frame["campaign_id"]) == {"C1", "C2"}
    assert ds.frame["source_row"].iloc[0] == 2  # 原檔列號（表頭在第 1 列）
    assert registry.exists(own["name"]) and registry.exists("tep_tp")
    assert own["name"] not in registry.available()  # 示範選單不受影響
    assert not registry.exists("ws-" + "0" * 32 + "-m1") and not registry.exists("ws-bad")
    assert not registry.exists(own["name"][:-1] + "9")  # 機台序號超出範圍
    from health_index.deploy import catalog
    title = catalog.describe(own["name"])["title"]
    assert "A 線 9 月" in title and "L1" in title and own["name"] not in title  # 畫面一律用標題，不印內部名稱


def test_tw1b_resolver_reads_without_writing_the_workspace(own):
    """T-W1b WHY：解析器會被首頁、自動監控、storage 檢查呼叫；用 DataWorkspace() 開會寫 PRAGMA 改動檔頭（第二步曾因此
    動到使用者 catalog）。解析必須唯讀。"""
    db = own["ws"] / "catalog.sqlite3"
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    from health_index.deploy import workspace_datasets as wsd
    wsd.clear_cache()
    registry.build(own["name"])
    registry.exists(own["name"])
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


# ---------------------------------------------------------------- T-W2 純中文名

def test_tw2_chinese_line_name_gives_a_safe_id_and_the_model_file_is_saved(own):
    """T-W2 WHY：_slug 遇純中文名會退回用資料集名當產線代號、再組成模型檔名；名稱若含 : 或 @，Windows 存不了檔。"""
    p = _line_with_gap(own, display_name="甲線")
    import re
    assert re.fullmatch(r"[a-z0-9-]+", p["id"])
    r = _build(own, p["id"])
    assert r["saved"] is True, r
    assert os.path.exists(own["md"] / f"{p['id']}__v1.joblib")


# ---------------------------------------------------------------- T-W3／T-W4／T-W5／T-W12 建模與每個呼叫點

def test_tw3_tw4_tw5_tw12_every_call_point_works_and_acceptance_is_honest(own):
    """T-W3 WHY：13 個呼叫點都假設過示範資料，漏一處就是使用者第一次按就失敗；時間線不得出現 golden／乾淨回歸這類
    只有真值才有的標籤。T-W4 WHY：沒有標準答案就只能前後各半（no_truth）、段外不可得、偵測力未驗證——哪天這條失敗，
    代表有東西偷偷造了真值。T-W5 WHY：自家資料模型不能「一般啟用」——偵測力未驗證這一條仍列為原因。
    期望值改變（P1-M4b，使用者裁決 Q-M1 (b)）：原本斷言 allowed=False、沒勾確認也拋 ActivationBlocked（「偵測力未驗證」
    擋住）；現在這一條對沒有標準答案的資料改為「可豁免」（waivable）——allowed=True 但 unverified=True，沒勾「我了解…」
    就啟用改拋 UnverifiedNotAcknowledged（仍是 ValueError、登錄不變）。只豁免這一條、其他關卡照擋的驗證在
    tests/test_unverified_activation.py（T-W5b）。
    T-W12 WHY：之後依資料流判斷適用產品與語意契約要靠 provenance／applicable_products，不能靠建模資料的列號。"""
    from health_index.deploy.acceptance import acceptance_from_dataset
    from health_index.deploy.bundle import load
    name = own["name"]
    assert demo.dataset_overview(name)["n_rows"] == N
    assert demo.dataset_preview(name)["n_rows"] == N
    for spec in ("auto", "auto_long", {"range": [70, 190]}):
        demo.golden_arg_from_spec(name, spec, window=W)
    p = _line_with_gap(own)
    snap = _snap(own, p["id"])
    plan = demo.fit_plan_preview(name, {"range": [70, 190]}, W, policy=snap)
    assert plan["mode"] == "half" and plan["reason_code"] == "no_truth"
    demo.fwer_preview(name, {"range": [70, 190]}, W, policy=snap)
    r = _build(own, p["id"])
    assert r["saved"] is True and r["pending"] is True, r
    acc = r["acceptance"]
    assert acc["fit_plan"]["reason_code"] == "no_truth"
    assert acc["groups"]["outside"]["source"] == "unavailable" and acc["drift_recall"] is None
    codes = {b["code"]: b for b in r["activation"]["blockers"]}
    assert codes["drift_unmeasured"]["data_limited"] is True and codes["drift_unmeasured"]["waivable"] is True
    assert r["activation"]["allowed"] is True and r["activation"]["unverified"] is True
    rec = r["model"]
    from health_index.deploy.assets import UnverifiedNotAcknowledged
    with pytest.raises(UnverifiedNotAcknowledged, match="我了解"):
        AssetStore(own["reg"]).activate_model(rec["id"], by="王小明", at=_AT, criteria={"min_windows": 0, "alarm_count": 2})
    assert AssetStore(own["reg"]).current_model(p["id"]) is None
    # T-W12：模型紀錄與模型檔都帶來源與適用產品
    prov = rec["provenance"]
    assert prov["snapshot_id"] == own["rec"]["id"] and prov["machine"] == "L1" and prov["sample_seconds"] == 3600
    assert prov["units"] == UNITS and prov["timezone"] == "Asia/Taipei" and prov["data_sha256"] == own["rec"]["data_sha256"]
    assert prov["confirmation"] == {"stable": True, "qualified": True, "actor": "王小明", "note": CONFIRM["note"]}
    assert prov["applicable_products"] == ["A"] and prov["mapping_sha256"]
    bpath = r["build"]["bundle_path"]
    bundle = load(bpath)
    assert bundle.applicable_products == ["A"] and bundle.provenance == prov
    tl = demo.score_timeline(bpath, name, stop_gap_minutes=240, stop_gap_source="line")
    # 期望值改變（P1-6 A2）：時間線整個不再帶 region（原本斷言自家資料不會被貼上真值標籤；現在任何資料都沒有這個欄）
    assert tl["all_points"] and not any("region" in pt for pt in tl["all_points"])
    first = tl["all_points"][0]
    demo.window_detail(bpath, name, first["start"], first["end"])
    rep = acceptance_from_dataset(name, window=W, golden=(70, 190), policy=snap)
    assert rep.fit_plan["reason_code"] == "no_truth"
    extra: dict = {}
    model_rec = {**rec, "dataset": name}
    health, _alarm, status = demo._score_current(str(own["md"]), model_rec, W, extra, stop_gap_minutes=240)
    assert status in ("healthy", "alarm") and health is not None, extra


def test_tw5b_demo_dataset_activation_rules_are_unchanged():
    """T-W5 WHY（示範資料不變）：有真值的資料，偵測力量得到就不會出現「偵測力未驗證」。"""
    from health_index.deploy import activation
    acc = {"schema": 2, "window": 60, "primary_group": "inside", "drift_recall": 1.0, "recall_ok": True,
           "groups": {"inside": {"scored": 60, "eligible": 59, "single": 0, "persistent": 0, "events": 0, "windows": 60,
                                 "source": "inside"}}}
    assert "drift_unmeasured" not in {b["code"] for b in activation.activation_blockers(acc, {"min_windows": 0,
                                                                                               "alarm_count": 2})}


# ---------------------------------------------------------------- T-W6／T-W7 正常基準段規則

def test_tw6_baseline_with_an_invalid_value_is_refused_in_plain_words(own):
    """T-W6 WHY：P0-11 的精神是指名儀表與原檔列號；選段含一筆 -9999 時不得讓英文內部錯誤
    （holdout contains unavailable windows）浮到畫面，也不得建模（也不留下模型檔）。"""
    p = _line_with_gap(own)
    r = _build(own, p["id"], golden=(0, 130))
    assert r["saved"] is False and r["block_reason"] == "baseline_invalid"
    text = r["block_message"]["reason"]
    # 期望改變（P1-M4 收尾 (1)）：精靈沒有時間輸入欄，建議改用滑桿位置說（原本是「可改從…（輸入欄填…）」）
    assert "TEMP" in text and "原檔列 62" in text and "不補值" in text and "起點移到 61" in text
    assert "holdout" not in json.dumps(r, ensure_ascii=False)
    assert AssetStore(own["reg"]).list_models(p["id"]) == []
    assert not list(own["md"].glob("*.joblib"))


@pytest.mark.parametrize("golden,expected", [
    ((100, 230), "訓練範圍含其他產品或非穩態資料；不可刪除中間列後拼接訓練。"),   # 含維修
    ((360, 480), "訓練範圍含其他產品或非穩態資料；不可刪除中間列後拼接訓練。"),   # 混產品
    ((230, 360), "訓練須為同一生產段、固定取樣間隔的連續資料；不可跨缺口或 campaign。"),  # 跨生產段
    ((300, 430), "訓練須為同一生產段、固定取樣間隔的連續資料；不可跨缺口或 campaign。"),  # 跨停機
])
def test_tw7_baseline_rules_are_the_same_as_candidate_building(own, golden, expected):
    """T-W7 WHY：全系統一套正常基準段規則（D-9）：選段跨停機、混產品、含維修、跨生產段，各自擋下並說真正原因，
    訊息與資料管理「建立候選」逐字相同（同一個 training_problems）。"""
    p = _line_with_gap(own)
    r = _build(own, p["id"], golden=golden)
    assert r["saved"] is False and r["block_reason"] == "baseline_invalid"
    assert expected in r["block_message"]["reason"]


def test_tw7b_candidate_prepare_messages_are_unchanged():
    """T-W7b WHY：把規則抽成 training_problems 不得改變資料管理「建立候選」原有的訊息與檢查順序。
    TF-2 (f)：『沒有變異』改成寫出是哪個參數（真實資料常夾雜設定值、開關狀態）；其他訊息與檢查順序仍不得改。"""
    t = pd.DataFrame({"timestamp": pd.date_range("2026-09-01", periods=40, freq="min", tz="UTC"),
                      "source_row": np.arange(2, 42), "grade_label": "A", "mode": "steady", "campaign_id": "C1",
                      "X": np.arange(40.0), "Y": np.r_[np.arange(39.0), np.nan]})
    kw = dict(product="A", cadence=60, columns=["X", "Y"], summary={})
    assert training_problems(t, minimum=30, **kw)[0].startswith("訓練範圍內有儀表無效值：Y 1 筆（原檔列 41")
    assert training_problems(t, minimum=50, **kw)[0] == "訓練資料不足：至少 50 列，目前 40 列。這是可運算起點，非上線驗收標準。"
    flat = t.assign(Y=1.0)
    assert training_problems(flat, minimum=30, **kw) == [  # TF-2 (f)：寫出是哪個參數，其餘訊息與順序不變
        "訓練參數沒有變異：Y 在這段從頭到尾同一個值。請確認感測器或改選資料範圍；這種參數若本來就不會動"
        "（例如設定值、開關狀態），建模時不要選它（建模精靈第①關取消勾選）。"]
    assert training_problems(t.assign(Y=np.arange(40.0)), minimum=30, **kw) == []


def test_tw7c_confirmation_is_required_before_building(own):
    """T-W7c WHY：自家資料沒有真值，正常基準段「真的正常」只能靠人確認（穩態、產品合格、核對人、依據）；沒有確認不建模。"""
    p = _line_with_gap(own)
    for bad in (None, {**CONFIRM, "qualified": False}, {**CONFIRM, "actor": " "}, {**CONFIRM, "note": ""}):
        r = _build(own, p["id"], confirmation=bad)
        assert r["saved"] is False and r["block_reason"] == "confirmation_required", bad
        assert "穩態" in r["block_message"]["reason"] and "產品合格" in r["block_message"]["reason"]
    assert AssetStore(own["reg"]).list_models(p["id"]) == []


# ---------------------------------------------------------------- T-W8 換程式也找得到

_PROBE = r"""
import hashlib, json, sys
mod = sys.argv[1]
__import__(mod)
from health_index.adapters import registry
try:
    ds, gt = registry.build(sys.argv[2])
    body = ds.frame[list(gt.x_columns)].to_numpy().tobytes()
    print(json.dumps({"rows": len(ds.frame), "sha": hashlib.sha256(body).hexdigest()}))
except Exception as exc:
    print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False))
"""


def _probe(module, name, data_dir, tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEALTH_INDEX_")}
    env.update(HEALTH_INDEX_DATA_DIR=str(data_dir), HEALTH_INDEX_MODELS_DIR=str(tmp_path / "probe_models"),
               PYTHONPATH=os.pathsep.join([str(_PROJECT / "src"), str(_PROJECT)]), PYTHONDONTWRITEBYTECODE="1",
               PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-c", _PROBE, module, name], env=env, capture_output=True, timeout=120,
                         cwd=str(tmp_path))
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    return json.loads(out.stdout.decode("utf-8").strip().splitlines()[-1])


def test_tw8_fresh_processes_find_the_same_data_from_env_only(own, tmp_path):
    """T-W8 WHY（附錄 A3 C2）：不得「換一個程式就失聯」——全新子程序只設環境變數，從自動監控入口與 storage 工具都要
    取得同一份資料；環境變數指到別的資料夾時，要白話說「找不到這條線的建模資料」並附資料夾路徑。"""
    ds, gt = registry.build(own["name"])
    here = hashlib.sha256(ds.frame[list(gt.x_columns)].to_numpy().tobytes()).hexdigest()
    for module in ("health_index.deploy.monitor", "health_index.deploy.storage"):
        got = _probe(module, own["name"], own["ws"], tmp_path)
        assert got == {"rows": N, "sha": here}, (module, got)
    other = tmp_path / "other_ws"
    got = _probe("health_index.deploy.monitor", own["name"], other, tmp_path)
    assert got["error"] == "WorkspaceDataUnavailable"
    assert "找不到這條線的建模資料" in got["message"] and str(other) in got["message"]


def test_tw8b_missing_snapshot_is_named_on_home_and_in_storage_check_other_lines_unaffected(own, tmp_path):
    """T-W8b WHY（P0-3）：資料版本找不到時要明講「找不到這條線的建模資料」，不是只有灰燈；storage 檢查對這條線列一筆，
    但不擋其他線，也不擋全系統的寫入。"""
    from health_index.deploy import storage, workspace_datasets as wsd
    p = _line_with_gap(own)
    r = _build(own, p["id"])
    assert r["saved"] is True, r
    data_file = own["ws"] / own["rec"]["data_path"]
    moved = data_file.with_suffix(".bak")
    data_file.rename(moved)
    wsd.clear_cache()
    extra: dict = {}
    model_rec = {**r["model"], "dataset": own["name"]}
    assert demo._score_current(str(own["md"]), model_rec, W, extra, stop_gap_minutes=240)[2] == "data_unavailable"
    assert "找不到這條線的建模資料" in extra["unavailable_reason"] and "A 線 9 月" in extra["unavailable_reason"]
    ctx = storage.context(str(own["md"]), str(own["ws"]))
    st = storage.inspect(ctx)
    hits = [i for i in st.issues if i.code == "workspace_data_missing"]
    assert len(hits) == 1 and hits[0].process_ids == (p["id"],) and hits[0].level == "warn"
    assert "A 線" in hits[0].title and str(own["ws"]) in hits[0].detail
    assert not st.blocking and not st.blocks("registry_write")
    moved.rename(data_file)
    wsd.clear_cache()
    assert not [i for i in storage.inspect(ctx).issues if i.code == "workspace_data_missing"]


# ---------------------------------------------------------------- T-W9 自動建議

@pytest.mark.parametrize("prefer", ["auto", "auto_long"])
def test_tw9_auto_suggestion_passes_the_baseline_rules(own, prefer):
    """T-W9 WHY：自動建議出來卻被基準段規則擋下是最糟的體驗；_auto_select_golden 遇 NaN 本來就不可靠。建議段一定落在
    「沒有無效值、穩態、取樣不中斷、同一產品、同一生產段、每個參數都有變化」且夠長的最早一段內，會通過同一套基準段
    規則（training_problems）。（P1-M4 收尾：原名「always_buildable」說過頭——建模後面的步驟仍可能因其他原因失敗，
    這條只保證基準段規則；參數沒有變化的情形見 test_auto_suggestion_skips_runs_where_a_parameter_never_changes。）"""
    from health_index.config import DEFAULT
    from health_index.deploy import workspace_datasets as wsd
    mask = np.asarray(demo.golden_arg_from_spec(own["name"], prefer, window=W), dtype=bool)
    rows = np.flatnonzero(mask)
    assert rows.size and rows[-1] - rows[0] + 1 == rows.size  # 連續
    assert rows[0] >= 61 and rows[-1] < 200  # 第一段夠長的乾淨段＝61–199（0–59 太短、60 是無效值、200 起維修）
    ds, _ = registry.build(own["name"])
    minimum = 2 * max(3 * W, DEFAULT.min_samples_per_dim * len(FEATURES), 30)
    assert rows.size >= minimum
    training = ds.frame.iloc[rows]
    assert training_problems(training, product="A", cadence=3600, columns=FEATURES,
                             summary=own["rec"]["summary"], minimum=minimum) == []
    with pytest.raises(ValueError, match="沒有夠長"):
        wsd.auto_golden(own["name"], "stable", window=200)


# ---------------------------------------------------------------- T-W10 停機門檻（使用者裁決 Q2 (a)）

def _wizard(own, monkeypatch):
    from frontend import demo_app as ui
    monkeypatch.setattr(ui, "_MODELS_DIR", str(own["md"]))
    monkeypatch.setattr(ui, "_REGISTRY", own["reg"])
    monkeypatch.setattr(ui, "_INCIDENTS", str(own["md"] / "incidents.json"))
    monkeypatch.setattr(ui, "_DATA_DIR", str(own["ws"]))
    return ui


def test_tw10_hourly_own_data_sets_the_lines_threshold_on_the_same_page(own, monkeypatch):
    """T-W10 WHY（使用者裁決 Q2 (a)）：每小時一筆、全系統預設 30 分鐘會讓每一筆都被當成停機。精靈同一頁填這條線的
    門檻：沒填就在建立產線之前擋下（不留空線）；填了就建產線→寫入這條線的設定→用這條線的快照建模，預告、建模、
    驗收用同一個值（驗收紀錄 sources=='line'）。"""
    ui = _wizard(own, monkeypatch)
    box_style, box_text = ui._wiz_stopgap_box(own["name"], {"mode": "new"}, None)
    assert box_style["display"] == "block" and "建議 240 分鐘" in str(box_text)
    args = (1, {"mode": "new"}, "A 線", own["name"], {"range": [70, 190]}, [70, 190], W, [], [], None)
    out = ui._build(*args, None, "", "", ["stable", "qualified"], "王小明", "9 月品質月報")
    assert "沒有建立產線" in str(out[1]) and AssetStore(own["reg"]).list_processes(include_deleted=True) == []
    out = ui._build(*args, 240, "李工程師", "每小時一筆，依停機紀錄", ["stable", "qualified"], "王小明", "9 月品質月報")
    pid = out[4]["process_id"]
    assert policy.read(own["ws"])["lines"][pid]["values"]["stop_gap_minutes"]["value"] == 240
    acc = AssetStore(own["reg"]).list_models(pid)[-1]["acceptance"]
    assert acc["policy"]["values"]["stop_gap_minutes"] == 240 and acc["policy"]["sources"] == {"stop_gap_minutes": "line"}
    assert AssetStore(own["reg"]).list_models(pid)[-1]["pending_activation"] is True
    assert "已存成待啟用版本" in str(out[1])


def test_tw10b_wizard_requires_the_baseline_confirmation_for_own_data(own, monkeypatch):
    """T-W10b WHY：第②關的兩個確認（穩態、產品合格）與核對人、依據是必填；少一項就不建模，也不留空產線。
    示範資料不需要（行為不變）。"""
    ui = _wizard(own, monkeypatch)
    args = (1, {"mode": "new"}, "A 線", own["name"], {"range": [70, 190]}, [70, 190], W, [], [], None,
            240, "李工程師", "每小時一筆")
    out = ui._build(*args, ["stable"], "王小明", "9 月品質月報")
    assert "產品合格" in str(out[1]) and AssetStore(own["reg"]).list_processes(include_deleted=True) == []
    out = ui._build(*args, ["stable", "qualified"], "", "9 月品質月報")
    assert "核對人" in str(out[1]) and AssetStore(own["reg"]).list_processes(include_deleted=True) == []


# ---------------------------------------------------------------- T-W11 非穩態不適用

def test_tw11_maintenance_rows_are_not_applicable_in_timeline_home_and_acceptance(own):
    """T-W11 WHY（P0-9 三處一致）：同一份資料在資料管理不評分的維修時段，首頁、時間線、驗收也不能評分（否則首頁會為
    維修亮紅燈）。時間線把它算成「非穩態（換線過渡／維修）」，不是「其他產品」。"""
    from types import SimpleNamespace
    from health_index.deploy import workspace_datasets as wsd
    p = _line_with_gap(own)
    r = _build(own, p["id"])
    tl = demo.score_timeline(r["build"]["bundle_path"], own["name"], stop_gap_minutes=240)
    nonsteady = [e for e in tl["excluded_windows"] if e["reason"] == "nonsteady"]
    assert nonsteady and tl["n_excluded_by_reason"]["nonsteady"] == len(nonsteady)
    assert all(e["start"] < 230 and e["end"] > 200 for e in nonsteady)
    assert not any(pt["start"] < 230 and pt["end"] > 200 for pt in tl["all_points"])
    assert any("非穩態（換線過渡／維修）" in d for d in demo.timeline_disclosures(tl))
    ds, _ = registry.build(own["name"])
    seg = demo._timeline_scope(SimpleNamespace(training_rows=list(range(70, 130))), ds.frame, W, 240)["segments"]
    assert (np.asarray(seg)[200:230] == -1).all() and (np.asarray(seg)[440:] == -1).all()  # 首頁、驗收共用這一份
    mask = wsd.applicable_mask(ds.frame, ["A"])
    assert not mask[200:230].any() and not mask[440:].any() and mask[:200].all()
    assert wsd.applicable_mask(ds.frame, None, steady_only=False) is None


def test_tw11b_every_registered_dataset_timeline_scope_is_unchanged():
    """T-W11b WHY（Rule 12、示範資料不回歸）：非穩態規則只在有 mode 欄時生效。對 registry.available() 每個資料集核對：
    新的分段與改動前的公式（只看產品）逐位相同；哪天某個資料集多了 mode 欄，這條會失敗、逼人 surface，而不是默默改變。"""
    from types import SimpleNamespace
    from health_index.deploy.sources import segment_ids
    for name in registry.available():
        ds, _gt = registry.build(name)
        fr = ds.frame
        assert "mode" not in fr.columns, f"{name} 有 mode 欄：非穩態規則會改變它的時間線，請 surface"
        rows = list(range(min(100, len(fr))))
        new = demo._timeline_scope(SimpleNamespace(training_rows=rows), fr, 60, 30)["segments"]
        grades = fr["grade_label"].iloc[rows].unique().tolist()
        old = segment_ids(fr, stop_gap_minutes=30, applicable=fr["grade_label"].isin(grades).to_numpy())
        assert np.array_equal(np.asarray(new), old), name


# ---------------------------------------------------------------- T-W13 既有錯誤根因

def test_tw13_tz_aware_data_without_any_y_does_not_raise_type_error(monkeypatch):
    """T-W13 WHY（試算實際踩到）：有時區、Y 全空的資料跑 acceptance_from_dataset，在比對 Y 可得時間時拋
    TypeError（無時區的全 NaT 與有時區的時間比較）。Y 一筆觀測都沒有時不建 Y 時鐘。"""
    from health_index.adapters.dataframe import from_frame
    from health_index.deploy.acceptance import acceptance_from_dataset
    v = _values()
    v[60, 1] = v[59, 1]
    frame = pd.DataFrame({"t": pd.date_range("2026-09-01", periods=N, freq="h", tz="Asia/Taipei"),
                          "FEED": v[:, 0], "TEMP": v[:, 1], "PRES": v[:, 2]})
    monkeypatch.setitem(registry._BUILDERS, "tw13_tz_no_y",
                        lambda **kw: from_frame(frame, x_columns=FEATURES, timestamp="t", golden=(0, 200)))
    rep = acceptance_from_dataset("tw13_tz_no_y", window=W, golden=(0, 200), policy=policy.snapshot(None, line=None))
    assert rep.fit_plan["reason_code"] == "no_truth"


# ---------------------------------------------------------------- T-W14 驗收卡誠實

def test_tw14_own_data_card_says_optimistic_and_that_the_strong_check_is_off(own):
    """T-W14 WHY：不讓使用者以為成功判準②（隱性偏移早於單變數 SPC）有被驗證——自家資料只量了基準段後半（偏樂觀）、
    段外未量測、偵測力未驗證；加強檢查真的沒開時，要直說隱性偏移多半抓不到。"""
    from frontend import workbench as wb
    p = _line_with_gap(own)
    r = _build(own, p["id"])
    acc, prov = r["acceptance"], r["model"]["provenance"]
    real = " ".join(wb.own_data_notes(acc, prov))  # 實際判定（這份模擬資料前後不相依，加強檢查依計算時間判定）
    assert ("加強檢查：已開" in real) == bool(acc["fwer_rule"]["enabled"])
    off = {**acc, "fwer_rule": {**acc["fwer_rule"], "enabled": False, "reason_code": "block_short"}}
    text = " ".join(wb.own_data_notes(off, prov))  # 現場常見：資料前後相依、基準段只用前半 → 不會開
    for must in ("偏樂觀", "基準段外的正常資料：未量測", "加強檢查：這次沒有開（基準段只用前半，太短）", "多半用不上",
                 "抓不抓得到偏移：未驗證", "品質（Y）：這一版只用製程參數，未評估", "基準段由 王小明 確認"):
        assert must in text, must
    on = {**acc, "fwer_rule": {**acc["fwer_rule"], "enabled": True, "reason_code": "iid_fast"}}
    on_text = " ".join(wb.own_data_notes(on, prov))
    assert "加強檢查：已開" in on_text and "多半用不上" not in on_text
    # 期望值改變（P1-M4b，使用者裁決 Q-M1 (b)）：醒目框原本寫「目前也不能啟用」；現在偵測力未驗證可以勾確認後
    # 啟用為現役（效能未驗證），醒目框改寫成這條規則——仍要講清楚「抓不抓得到偏移沒有驗證」、會標「效能未驗證」、其他條件照常把關。
    notice = str(wb.own_data_notice(acc, prov))
    assert "目前也不能啟用" not in notice
    for must in ("無法驗證抓不抓得到偏移", "效能未驗證", "我了解這個模型抓偏移的能力沒有驗證過", "其他條件照常把關"):
        assert must in notice, must


# ---------------------------------------------------------------- 畫面入口

def test_wizard_source_lists_snapshots_by_title_and_data_page_button_opens_wizard(own, monkeypatch):
    """WHY：第①關三種資料來源（示範資料／資料管理的資料版本／API）；資料版本用標題列出（不印內部名稱）；資料管理「用這份
    資料建第一個基準」直接帶這份資料進精靈。

    期望值改變（P1-M7，監控設計批次 7；Rule 9 註明）：批次 4 時 API 選項只顯示「之後提供」、不能選；批次 7 實作了「從 API
    抓一段歷史資料（抓完先存成資料版本）」，所以改成斷言**可以選**並寫明抓完會存成資料版本（抓取流程本身見
    test_api_sources_ui.py）。"""
    from types import SimpleNamespace
    ui = _wizard(own, monkeypatch)
    opts = ui._source_options()
    api = next(o for o in opts if o["value"] == "api")
    assert not api.get("disabled") and "存成資料版本" in api["label"]
    options, value = ui._wiz_source("workspace", {"mode": "new"}, None)
    assert value == own["name"] and options[0]["value"] == own["name"]
    assert "A 線 9 月" in options[0]["label"] and own["name"] not in options[0]["label"]
    demo_opts, demo_value = ui._wiz_source("demo", {"mode": "new"}, own["name"])
    assert demo_value == "tep_tp" and {o["value"] for o in demo_opts} == set(demo.available_datasets())
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="dm-build-first", triggered=[{"value": 1}]))
    wp, screen, step = ui._enter_wizard(None, [], 1, own["rec"]["id"])
    assert wp == {"mode": "new", "preset": own["name"]} and screen == "wizard" and step == 1
    _o, preset_value = ui._wiz_source("workspace", wp, None)
    assert preset_value == own["name"]


# ================================================================ P1-M4 收尾（前一輪驗證者 minor：使用者一定會碰到或違反 Rule 12）

def test_wizard_invalid_value_message_speaks_in_slider_positions_not_an_input_box(own):
    """收尾 (1) WHY：精靈第②關只有以「這個機台第幾筆」為刻度的滑桿，沒有時間輸入欄。沿用資料管理「建立候選」的「輸入欄填
    2026-…+00:00」會叫人去找不存在的欄位；只寫「原檔列 62」而滑桿上同一筆是 60，使用者會移錯位置。精靈要用滑桿位置說，
    並把原檔列號與滑桿位置的對應寫清楚。資料管理「建立候選」那邊有時間輸入欄，原文不變。"""
    p = _line_with_gap(own)
    r = _build(own, p["id"], golden=(0, 130))
    text = r["block_message"]["reason"]
    assert r["block_reason"] == "baseline_invalid"
    assert "輸入欄" not in text and "+00:00" not in text
    assert "原檔列 62" in text and "滑桿位置 60" in text and "起點移到 61" in text, text
    ds, _ = registry.build(own["name"])
    t = ds.frame.iloc[0:130]
    cand = training_problems(t, product="A", cadence=3600, columns=FEATURES, summary=own["rec"]["summary"], minimum=30)
    assert any("輸入欄填" in x and "滑桿" not in x for x in cand)  # 建立候選：原文不變


def test_own_data_activation_wording_is_the_same_in_the_notice_and_the_activation_area(own):
    """收尾 (2) WHY：自家資料不能啟用的唯一原因是「沒有已知偏移的時段，偵測力無法驗證」——這是資料本身沒有標準答案，
    換哪一段都一樣。醒目框寫「換選段也不會改變」，下方啟用區卻寫「換選段不一定能通過」，使用者會一再重選段。
    兩處要同一個說法；有真值的資料維持原本「不一定能通過」的結語（那時換選段可能有用）。"""
    from health_index.deploy import activation
    from frontend import workbench as wb
    p = _line_with_gap(own)
    r = _build(own, p["id"])
    acc = r["acceptance"]
    crit = {"min_windows": 0, "alarm_count": 2}
    view = activation.describe(acc, crit)
    assert [b["code"] for b in view["blockers"]] == ["drift_unmeasured"]
    assert "換選段也不會改變" in view["data_limited_note"] and "不一定" not in view["data_limited_note"]
    assert "換選段也不會改變" in str(wb.own_data_notice(acc, r["model"]["provenance"]))
    assert r["activation"]["data_limited_note"] == view["data_limited_note"]  # 建模當下回傳的也一樣
    panel = str(wb.activation_panel({**r["model"], "acceptance": acc}, criteria=crit, where="wizard"))
    assert "換選段也不會改變" in panel and "換選段不一定能通過" not in panel
    # 有真值的資料：結語不變
    demo_acc = {**acc, "fit_plan": {**acc["fit_plan"], "reason_code": "outside_ok"}}
    assert activation.describe(demo_acc, crit)["data_limited_note"] == activation.DATA_LIMITED_NOTE
    # 自家資料但還有其他可能因換選段而改善的原因（例如誤報時段數不足）：不能說「換選段也不會改變」（收尾複驗：
    # 只看 reason_code 的變異會存活）
    more = activation.describe(acc, {"min_windows": 1000, "alarm_count": 2})
    assert len(more["blockers"]) > 1, more["blockers"]
    assert "換選段也不會改變" not in (more["data_limited_note"] or "")


def test_missing_snapshot_record_uses_the_title_saved_with_the_model_not_the_internal_code(own, tmp_path, monkeypatch):
    """收尾 (3) WHY：資料版本紀錄整筆找不到時（例如 DATA_DIR 指錯資料夾），解析器手上沒有標題，原本只能印內部代號
    「ws-80a3…-m1」——主管與現場看不懂是哪份資料。模型紀錄的 provenance 建模時就存了資料版本標題，首頁原因與
    storage 檢查都改用它。"""
    from health_index.deploy import storage, workspace_datasets as wsd
    p = _line_with_gap(own)
    r = _build(own, p["id"])
    assert r["saved"] is True, r
    other = tmp_path / "empty_ws"
    other.mkdir()
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(other))
    wsd.clear_cache()
    extra: dict = {}
    model_rec = AssetStore(own["reg"]).list_models(p["id"])[-1]
    assert demo._score_current(str(own["md"]), model_rec, W, extra, stop_gap_minutes=240)[2] == "data_unavailable"
    reason = extra["unavailable_reason"]
    assert "找不到這條線的建模資料" in reason and "A 線 9 月" in reason and "ws-" not in reason, reason
    hits = [i for i in storage.inspect(storage.context(str(own["md"]), str(other))).issues
            if i.code == "workspace_data_missing"]
    # 原因用資料版本標題；detail 末尾的「產線代號」是工程師下指令用的產線 id（這條線的 id 恰好由資料集名稱產生），不是資料代號
    assert len(hits) == 1 and "資料版本「A 線 9 月」" in hits[0].detail and "（代號 ws-" not in hits[0].detail, hits
    assert str(other) in hits[0].detail


def test_data_page_build_first_button_is_disabled_until_a_snapshot_is_chosen(own):
    """收尾 (4) WHY：資料管理頁重新整理後還沒選資料版本，按「用這份資料建第一個基準」完全沒反應——使用者會以為壞了。
    沒選時按鈕停用並明講「請先選擇資料版本」；選了才能按。"""
    from dash import Dash
    from frontend import data_workspace as view

    def find(node, wanted):
        if getattr(node, "id", None) == wanted:
            return node
        kids = getattr(node, "children", None)
        for child in kids if isinstance(kids, (list, tuple)) else [kids]:
            hit = find(child, wanted) if child is not None else None
            if hit is not None:
                return hit
        return None
    page = view.layout()
    assert find(page, "dm-build-first").disabled is True
    assert "請先選擇資料版本" in str(find(page, "dm-build-first-hint").children)
    app = Dash(__name__)
    view.register(app, data_dir=own["ws"], registry_path=own["reg"], models_dir=own["md"])
    calls = {v["callback"].__name__: v["callback"].__wrapped__ for v in app.callback_map.values()}
    disabled, hint = calls["build_first_state"](None)
    assert disabled is True and "請先選擇資料版本" in str(hint)
    disabled, hint = calls["build_first_state"](own["rec"]["id"])
    assert disabled is False and not hint


def test_check_now_on_a_line_without_an_active_model_does_not_claim_it_wrote_tasks(own, monkeypatch):
    """收尾 (5) WHY：自家資料的線本批只能停在待啟用；按「立即檢查這條線」會顯示「…也不開待辦。。結果已寫入待辦清單。」——
    句號重複，而且說「已寫入待辦清單」和前一句「不開待辦」矛盾（Rule 12）。沒有評分時只說沒評分的原因。"""
    ui = _wizard(own, monkeypatch)
    p = _line_with_gap(own)
    assert _build(own, p["id"])["pending"] is True
    msg = str(ui._monitor_check_now(1, {"process_id": p["id"], "dataset": own["name"], "display_name": "A 線"}))
    assert "現役模型" in msg and "。。" not in msg and "結果已寫入待辦清單" not in msg, msg
    # 本輪剛切換使用版本、不寫待辦（monitor 回 created=0、switched=True）：同樣不能接「已寫入」（收尾複驗 minor）
    from health_index.deploy import monitor
    rep = monitor.RunReport(run_id="r", exit_code=0, status="done", lines={"k": {"ok": True, "created": 0, "switched": True,
                                                       "message": "這條線剛被切換使用版本，本輪不寫待辦；下一輪改用新的版本。"}})
    monkeypatch.setattr(monitor, "run_once", lambda *a, **k: rep)
    msg2 = str(ui._monitor_check_now(1, {"process_id": p["id"], "dataset": own["name"], "display_name": "A 線"}))
    assert "本輪不寫待辦" in msg2 and "結果已寫入待辦清單" not in msg2, msg2


def _own_with(tmp_path, monkeypatch, values, title="A 線 9 月 PRES 定值"):
    ws = tmp_path / "ws2"
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(ws))
    store = DataWorkspace(ws)
    up = store.upload("a_line_flat.csv", _csv(values))
    rec = store.create_snapshot(up["id"], _mapping(), title=title)
    from health_index.deploy import workspace_datasets as wsd
    return wsd.dataset_name(rec["id"], 1), rec


@pytest.mark.parametrize("prefer", ["auto", "auto_long"])
def test_auto_suggestion_skips_runs_where_a_parameter_never_changes(tmp_path, monkeypatch, prefer):
    """收尾 (6) WHY：自動建議原本只看「沒有無效值、穩態、取樣不中斷」，不看每個參數有沒有變化；最早一段乾淨資料裡
    PRES 是定值（儀表卡住）時，兩種自動建議都建議那一段，按建模卻被「訓練參數沒有變異」擋下——建議出來卻建不了，
    說明還寫「一定建得了」（Rule 12）。自動建議要用和建模同一條「段內每個參數都有變化」的條件；找不到就明講原因。"""
    from health_index.deploy import workspace_datasets as wsd
    v = _values()
    v[61:200, 2] = 3.0  # 最早一段乾淨資料（61–199）PRES 卡在定值
    name, _rec = _own_with(tmp_path, monkeypatch, v)
    with pytest.raises(ValueError, match="每個參數都有變化"):
        demo.golden_arg_from_spec(name, prefer, window=W)
    with pytest.raises(ValueError, match="每個參數都有變化"):
        wsd.auto_golden(name, "stable", window=W)


@pytest.mark.parametrize("prefer", ["auto", "auto_long"])
def test_auto_suggestion_passes_the_baseline_rules_when_part_of_the_run_is_flat(tmp_path, monkeypatch, prefer):
    """收尾 (6) WHY（防回歸）：乾淨段只有前一部分是定值時，建議的那段仍要通過同一套正常基準段規則（含每個參數都有變化）。"""
    from health_index.config import DEFAULT
    v = _values()
    v[61:140, 2] = 3.0
    name, rec = _own_with(tmp_path, monkeypatch, v)
    mask = np.asarray(demo.golden_arg_from_spec(name, prefer, window=W), dtype=bool)
    rows = np.flatnonzero(mask)
    ds, _ = registry.build(name)
    minimum = 2 * max(3 * W, DEFAULT.min_samples_per_dim * len(FEATURES), 30)
    assert training_problems(ds.frame.iloc[rows], product="A", cadence=3600, columns=FEATURES,
                             summary=rec["summary"], minimum=minimum) == []


def test_baseline_confirmation_is_cleared_when_the_selected_segment_changes(own, monkeypatch):
    """收尾 (7) WHY：人工確認（勾選、核對人、依據）確認的是「這份資料的這一段」。進精靈、換資料、改選段（換選段方式、
    拉滑桿、重新自動建議、自動建議時改每段筆數會讓建議段改變）都要清空，否則勾過的確認會被沿用到另一段。
    與選段無關的觸發（自動建議時被隱藏的滑桿被設值、自選區間時改每段筆數）不清空，免得人白填。
    TF-2 (f)：自動建議改依第①關勾選的參數，自動建議時改勾選也會改變建議段（清空）；自選區間時不會（不清）。"""
    from types import SimpleNamespace
    ui = _wizard(own, monkeypatch)
    cleared = ([], "", "")

    def fire(trigger, mode):
        monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered=[{"prop_id": f"{trigger}.value", "value": 1}],
                                                       triggered_id=trigger))
        return ui._reset_wiz_confirm({"mode": "new"}, own["name"], mode, [70, 190], {"runs": []}, W)
    for trigger, mode in (("wiz-proc", "auto"), ("dataset", "auto"), ("golden-mode", "range"),
                          ("golden-range", "range"), ("auto-runs", "auto"), ("window", "auto"), ("window", "auto_long"),
                          ("feature-sel", "auto"), ("feature-sel", "auto_long")):  # TF-2 (f)：自動建議依勾選的參數
        assert fire(trigger, mode) == cleared, (trigger, mode)
    for trigger, mode in (("golden-range", "auto"), ("window", "range"), ("feature-sel", "range")):
        assert fire(trigger, mode) == (ui.no_update,) * 3, (trigger, mode)
    cb = next(v for k, v in ui.app.callback_map.items() if "wiz-confirm.value" in k)
    wired = {i["id"] for i in cb["inputs"]}
    assert {"wiz-proc", "dataset", "golden-mode", "golden-range", "auto-runs", "window", "feature-sel"} <= wired


def test_workspace_cache_is_thread_safe_and_never_reports_fake_missing_data(own, monkeypatch):
    """收尾 (8) WHY：Dash 用多執行緒處理 callback，storage.inspect（幾乎每個 callback 都呼叫）會查每條自家資料線。快取
    沒加鎖時，一個執行緒剛確認快取有這筆、另一個就把它擠掉，前者拋 KeyError，又被當成「找不到資料」——畫面出現假的
    「資料不見」提醒。多執行緒、快取容量 1、兩份資料版本輪流讀，不得出現任何「找不到」或例外。
    （為了讓競態穩定重現，快取的查詢在讀完之後停 20 毫秒、把執行緒讓出去——這只是把現場偶發的時間窗放大，不改變邏輯。）"""
    import sys
    import threading
    import time
    from collections import OrderedDict
    from health_index.deploy import workspace_datasets as wsd

    class SlowLookup(OrderedDict):
        def __contains__(self, key):
            hit = super().__contains__(key)
            time.sleep(0.02)
            return hit

        def get(self, key, default=None):
            hit = super().get(key, default)
            time.sleep(0.02)
            return hit
    other = _values()
    other[:, 0] += 1.0  # 另一份內容不同的資料版本（內容相同時資料管理會沿用同一份）
    up = own["store"].upload("b_line.csv", _csv(other))
    rec2 = own["store"].create_snapshot(up["id"], _mapping(), title="B 線 9 月")
    names = [own["name"], wsd.dataset_name(rec2["id"], 1)]
    assert names[0] != names[1]
    monkeypatch.setattr(wsd, "_CACHE_MAX", 1)
    monkeypatch.setattr(wsd, "_CACHE", SlowLookup())
    problems: list = []
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)

    def worker(k):
        for i in range(25):
            name = names[(i + k) % 2]
            try:
                got = wsd.check(own["ws"], name)
                if got is not None:
                    problems.append(got)
                registry.build(name)
            except Exception as exc:  # noqa: BLE001
                problems.append(repr(exc))
    try:
        threads = [threading.Thread(target=worker, args=(k,)) for k in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        sys.setswitchinterval(old)
    assert problems == []


def test_storage_check_is_cheap_after_the_first_time_and_still_sees_a_replaced_file(own, monkeypatch):
    """收尾 (8) WHY（Rule 6）：storage.inspect 幾乎每個 callback 都會查每條自家資料線；若每次都要重讀整份資料檔、算雜湊、
    解析（快取被擠掉時就是這樣），網頁會隨資料版本數與檔案大小一起變慢。檔案大小與修改時間沒變就不重讀；檔案被換掉
    （catalog 紀錄還在）仍要查得出來，不能拿舊快取說沒問題。"""
    from health_index.deploy import workspace_datasets as wsd
    wsd.clear_cache()
    assert wsd.check(own["ws"], own["name"]) is None
    reads: list = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: reads.append(self) or real(self))
    for _ in range(5):
        assert wsd.check(own["ws"], own["name"]) is None
    assert reads == []  # 沒變就不重讀
    data_file = own["ws"] / own["rec"]["data_path"]
    body = real(data_file)
    i = body.index(b"1")
    data_file.write_bytes(body[:i] + b"2" + body[i + 1:])  # 同樣大小、改一個位元組
    st = os.stat(data_file)
    os.utime(data_file, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
    got = wsd.check(own["ws"], own["name"])
    assert got and "摘要不符" in got


def test_storage_inspect_turns_any_error_from_the_own_data_check_into_one_line_warning(own, monkeypatch):
    """收尾 (9) WHY（P0-3）：storage.inspect 幾乎每個頁面都會呼叫；自家資料檢查拋出任何沒預期的例外（格式版本不對、
    數字欄轉不了）都不能讓所有頁面一起出錯，只能變成這一條線的提醒，其他線與寫入照常。"""
    from health_index.deploy import storage, workspace_datasets as wsd
    p = _line_with_gap(own)
    ok_line = demo.create_process(own["reg"], display_name="示範線", dataset="tep_tp", at=_AT)

    def boom(*_args, **_kwargs):
        raise RuntimeError("snapshot schema 2")
    monkeypatch.setattr(wsd, "check", boom)
    st = storage.inspect(storage.context(str(own["md"]), str(own["ws"])))
    hits = [i for i in st.issues if p["id"] in i.process_ids]
    assert len(hits) == 1 and hits[0].level == "warn" and "RuntimeError" in hits[0].detail
    assert not [i for i in st.issues if ok_line["id"] in i.process_ids]
    assert not st.blocking and not st.blocks("registry_write")


def test_baseline_must_be_twice_the_minimum_because_the_wizard_trains_on_the_first_half(own):
    """收尾 (10) WHY：精靈前半訓練、後半檢查誤報；選段只有建模最少列數的 1–2 倍時，前半不夠建模、後半也量不出誤報。
    這條規則若被改成 1 倍，選段會通過，建模卻在深處失敗或量出不可信的誤報。1× 到 2× 之間一定要擋下並說要多少列。"""
    p = _line_with_gap(own)
    r = _build(own, p["id"], golden=(70, 170))  # 100 列：最少列數 60 的 1.67 倍
    assert r["saved"] is False and r["block_reason"] == "baseline_invalid"
    assert "訓練資料不足：至少 120 列，目前 100 列" in r["block_message"]["reason"]
    assert _build(own, p["id"], golden=(70, 190))["saved"] is True  # 剛好 2 倍可以


def test_changed_data_file_is_refused_in_plain_words(own):
    """收尾 (10) WHY（設計 §5.1）：資料版本保存後不可變；資料檔被改過（一個位元組也算）時，用它建的模型與驗收就不再
    對得上。要白話說「資料檔內容與保存時不同」，不得默默用改過的資料。"""
    from health_index.deploy import workspace_datasets as wsd
    data_file = own["ws"] / own["rec"]["data_path"]
    body = data_file.read_bytes()
    i = body.index(b"1")
    data_file.write_bytes(body[:i] + b"2" + body[i + 1:])
    wsd.clear_cache()
    with pytest.raises(wsd.WorkspaceDataUnavailable, match="摘要不符") as err:
        registry.build(own["name"])
    assert "找不到這條線的建模資料" in str(err.value) and "A 線 9 月" in str(err.value)


def test_own_data_refuses_picking_production_batches(own):
    """收尾 (10) WHY（D-9）：自家資料的正常基準段必須連續；勾選幾個生產批次拼起來會讓「前半訓練、後半檢查」跨過停機
    或換產品。精靈不提供這個選項，後端也要拒絕，並說可以用什麼。"""
    with pytest.raises(ValueError, match="不提供勾選生產批次"):
        demo.golden_arg_from_spec(own["name"], {"segments": [0]}, window=W)


def test_window_rows_are_also_shown_as_time(own, monkeypatch):
    """收尾 (11) WHY：第③關的每段筆數是「筆」不是時間；每小時一筆的自家資料，60 筆＝60 小時，使用者照示範資料的直覺
    填 60 會以為是 60 分鐘。依這份資料的取樣間隔把筆數換算成時間，自家資料與示範資料都要。"""
    ui = _wizard(own, monkeypatch)
    pv_own = ui._on_dataset(own["name"])[6]
    assert pv_own["sample_seconds"] == 3600
    text = str(ui._window_time(60, pv_own))
    assert "60 小時" in text and "每小時一筆" in text and "每 1 小時" not in text, text
    assert "5 天" in str(ui._window_time(120, pv_own))
    pv_demo = ui._on_dataset("tep_tp")[6]
    assert pv_demo["sample_seconds"] == 60
    assert "1 小時" in str(ui._window_time(60, pv_demo)) and "每分鐘一筆" in str(ui._window_time(60, pv_demo))
    assert "30 分鐘" in str(ui._window_time(30, pv_demo)) and "3 小時" in str(ui._window_time(180, pv_demo))
    assert ui._window_time(None, pv_demo) == "" and ui._window_time(60, None) == ""
