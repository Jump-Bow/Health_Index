"""A7 a（GAP-R1.1.1.2-a）評分前的卡值檢查：純函式與結構守門（T-DQ1、T-DQ3、T-DQ6）——WHY 測試（Rule 9）。
規格：docs/handoff/specs/A7.md §3.9、§5.3。

WHY：一支儀表停在同一個值（卡值）或資料來源整列凍結時，卡住的值若照樣進多變量統計，會被報成製程偏移、叫錯人、開出
製程待辦（探針：HEAD 上合成資料 9／10 個參數卡 60 筆就開持續告警）。規則（使用者 10/14 Q2）：連續相同的筆數超過
「建模用的正常資料裡最長停過的倍數（預設 2）、而且至少 5 筆」才算卡值；所有參數同時不動算資料來源凍結。

這些測試在下列任一情況回來時必須失敗：
- 卡值規則與既有 L1 ``sanity_check`` 的凍結語意不一致、倍數或最少筆數改了、NaN 不斷開、本來就不動的參數被檢查、
  「很接近但不同」被當成相同（隱性偏移的值就是這樣）、整列規則漏了不檢查的參數、分輪算與一次算不同、存檔後讀回來
  變了（numpy 純量被存成字串 "False" 會變成真）、整列承接沒比參數集合；
- **資料檢查吞掉隱性偏移**（本系統存在的理由）——T-DQ3；
- 新的評分路徑沒接卡值檢查、正式程式用了只給測試的 "none" 規則、``validity.py`` 讀檔或 import 設定模組——T-DQ6。
"""
import ast
import json
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from health_index.adapters import registry
from health_index.deploy import bundle as bundle_mod
from health_index.deploy import demo, monitor, policy, validity
from health_index.deploy.bundle import build_bundle
from health_index.deploy.runner import run_replay
from health_index.deploy.sources import FrameSource
from health_index.detectors.dqi_x import sanity_check
from health_index.health import HealthIndex

_ROOT = Path(__file__).resolve().parents[1]
CTX = validity.default_context()


def _model(G, cols):
    """純函式測試用的模型：只要 x_columns 與訓練列（health._golden_）。"""
    return SimpleNamespace(x_columns=list(cols), health=SimpleNamespace(_golden_=np.asarray(G, dtype=float)))


def _flags(X, cols, th, **kw):
    return validity.flags(np.asarray(X, dtype=float), columns=list(cols), thresholds=th, ctx=kw.pop("ctx", CTX), **kw)


def _kinds(vf, col_index, rows):
    return [vf.kind_at(r, col_index) for r in rows]


def _noise(n, seed=0, scale=1.0, loc=0.0):
    return np.random.default_rng(seed).normal(size=n) * scale + loc


def _th_one(k):
    """直接給一欄的門檻（T-DQ1 (v)）；整列不檢查。"""
    return {"multiplier": 2.0, "n_train": 100, "columns": {"x": {"k": k, "longest": None, "not_applicable": False}},
            "row": {"k": None, "longest": None, "not_applicable": True}}


def _native(x):
    """遞迴確認只有 JSON 原生型別（沒有 numpy、沒有 tuple）。"""
    if isinstance(x, dict):
        return all(isinstance(k, str) and _native(v) for k, v in x.items())
    if isinstance(x, list):
        return all(_native(v) for v in x)
    return x is None or type(x) in (bool, int, float, str)


# ---------------------------------------------------------------- T-DQ1

def _pair(x, seed=99):
    """被測的一欄＋一欄雜訊（只有一欄時「全部參數同時不動」就是那一欄，整列規則會蓋過卡值）。"""
    x = np.asarray(x, dtype=float)
    return np.c_[x, _noise(len(x), seed=seed)]


PAIR = ["x", "n"]


def test_tdq1_stuck_rule_matches_frozen_semantics_and_adapts_to_normal_data():
    """T-DQ1 WHY：卡值的定義要與 L1 既有語意（``dqi_x.sanity_check`` 的凍結）一致；不能把本來就會停住的儀表誤標；不能把
    「很接近」當成相同（隱性偏移的值就是很接近但不同）；分輪算要和一次算相同；存檔後讀回來要和存之前一樣。"""
    # (i) 訓練列雜訊（最長 1）→ 門檻 5；同值 4 筆不標、5 筆第 5 筆起標
    m1 = _model(_pair(_noise(300), 98), PAIR)
    th = validity.thresholds(m1, 2)
    # 期望值改變（S1，規格 §6）：門檻多存最小單位 quantum（階梯判斷用）；前三鍵不變
    assert {k: v for k, v in th["columns"]["x"].items() if k != "quantum"} == {"k": 5, "longest": 1, "not_applicable": False}
    assert isinstance(th["columns"]["x"]["quantum"], float) and th["columns"]["x"]["quantum"] > 0
    X = _noise(40, seed=1)
    X[10:14] = X[10]
    assert _kinds(_flags(_pair(X), PAIR, th), 0, range(40)).count("stuck") == 0
    X[10:15] = X[10]
    got = _kinds(_flags(_pair(X), PAIR, th), 0, range(40))
    assert got[13] is None and got[14] == "stuck" and got.count("stuck") == 1
    # (ii) 訓練列最長停 50 → 倍數 2：99 筆不標、100 筆第 100 筆標；倍數 3：149／150
    G2 = _noise(400, seed=2)
    G2[100:150] = G2[100]
    m2 = _model(_pair(G2, 97), PAIR)
    for mult, k in ((2, 100), (3, 150)):
        th = validity.thresholds(m2, mult)
        assert th["columns"]["x"]["k"] == k and th["columns"]["x"]["longest"] == 50
        X = _noise(400, seed=3)
        X[10:10 + k - 1] = X[10]
        assert "stuck" not in _kinds(_flags(_pair(X), PAIR, th), 0, range(400))
        X[10:10 + k] = X[10]
        got = _kinds(_flags(_pair(X), PAIR, th), 0, range(400))
        assert got[10 + k - 2] is None and got[10 + k - 1] == "stuck"
    # (iii) 訓練列整欄不變 → 不檢查；之後 1,000 筆同值不標
    th = validity.thresholds(_model(_pair(np.full(200, 7.0), 96), PAIR), 2)
    # 期望值改變（S1）：整欄沒變過 → 沒有最小單位（quantum None：這欄不判階梯）
    assert th["columns"]["x"] == {"k": None, "longest": 200, "not_applicable": True, "quantum": None}
    assert set(_kinds(_flags(_pair(np.full(1000, 7.0)), PAIR, th), 0, range(1000))) == {None}
    # (iv) 3 筆同值、NaN、3 筆同值（同一個值）→ NaN 斷開，不是卡值；NaN 那格是無效值
    th = validity.thresholds(m1, 2)
    X = np.r_[_noise(5, seed=4), [2.0] * 3, [np.nan], [2.0] * 3, _noise(5, seed=5)]
    got = _kinds(_flags(_pair(X), PAIR, th), 0, range(len(X)))
    assert "stuck" not in got and got[8] == "invalid"
    # (v) 與 sanity_check 的凍結語意逐列相同（含 NaN）。_th_one 沒有 quantum → 不判階梯，所以仍與 sanity_check 相同；
    #     有 quantum 時，階梯刻意不算卡值（S1，使用者 2026-10-16 (b)；T-ST4 守「只會少標」）
    rng = np.random.default_rng(6)
    for _ in range(200):
        x = rng.integers(0, 3, size=60).astype(float)
        x[rng.random(60) < 0.05] = np.nan
        for k in (2, 3, 5, 8):
            vf = _flags(x[:, None], ["x"], _th_one(k))
            stuck = np.array([vf.kind_at(r, 0) == "stuck" for r in range(60)])
            want = ~sanity_check(x[:, None], frozen_window=k) & np.isfinite(x)
            assert np.array_equal(stuck, want)
    # (vi) 每筆只差 0.01、緩慢爬升（很接近但不同）→ 一格都不標
    X = 5.0 + 0.01 * np.arange(500)
    assert set(_kinds(_flags(_pair(X), PAIR, th), 0, range(500))) == {None}
    # (vii-a) 4 欄（門檻 5、5、100、不檢查）：5 列全部等於前一列 → 第 5 列起四欄都是資料來源凍結（含不檢查的那欄），
    # 不必等到門檻 100 的那欄（整列規則只看「全部參數都和前一列相同」；T-DQ4 (b) 同一件事，併在這裡不另寫）
    G4 = np.c_[_noise(300, 7), _noise(300, 8), _noise(300, 9), np.full(300, 3.0)]
    G4[50:100, 2] = G4[50, 2]
    cols4 = ["a", "b", "c", "d"]
    th4 = validity.thresholds(_model(G4, cols4), 2)
    assert [th4["columns"][c]["k"] for c in cols4] == [5, 5, 100, None] and th4["row"]["k"] == 5
    X4 = np.c_[_noise(20, 10), _noise(20, 11), _noise(20, 12), np.full(20, 3.0)]
    X4[10:15] = X4[10]
    vf = _flags(X4, cols4, th4)
    assert [vf.kind_at(13, j) for j in range(4)] == [None] * 4
    assert [vf.kind_at(14, j) for j in range(4)] == ["frozen_row"] * 4
    # (vii-b) 不檢查的那欄在那 5 列有變動 → 不是資料來源凍結，前兩欄是卡值
    X4[10:15, 3] = [3.0, 3.1, 3.0, 3.1, 3.0]
    vf = _flags(X4, cols4, th4)
    assert [vf.kind_at(14, j) for j in range(4)] == ["stuck", "stuck", None, None]
    # (viii) 分輪（承接 state_at）與一次算：第 150 列以後的種類、起點、exact 逐格相同
    X = np.c_[_noise(300, 13), _noise(300, 14), _noise(300, 15)]
    X[140:171, 1] = X[140, 1]
    cols = ["p", "q", "r"]
    th = validity.thresholds(_model(np.c_[_noise(200, 16), _noise(200, 17), _noise(200, 18)], cols), 2)
    full = _flags(X, cols, th)
    first = _flags(X[:150], cols, th)
    second = _flags(X[150:], cols, th, first_row=150, seed=first.state_at(149))
    for r in range(150, 300):
        assert [second.kind_at(r, j) for j in range(3)] == [full.kind_at(r, j) for j in range(3)]
        assert second.state_at(r) == full.state_at(r)
    assert full.kind_at(150, 1) == "stuck" and full.state_at(150)["q"]["start_row"] == 140
    # (ix) 不給承接值、從 150 − lookback 起算 → 種類相同；起點早於回看開頭的那串寫回看開頭、「至少從」
    lo = 150 - validity.lookback(th)
    assert lo == 146
    back = _flags(X[lo:], cols, th, first_row=lo)
    for r in range(150, 300):
        assert [back.kind_at(r, j) for j in range(3)] == [full.kind_at(r, j) for j in range(3)]
    item = validity.ValiditySource(_Shifted(X, cols, lo), back).detail(150, 160)["q"]
    assert item["kind"] == "stuck" and item["since_row"] == lo and item["since_exact"] is False
    # (x) 記錄已知代價（不是期望的行為）：控制閥被製程推到全開並停住 → 5 筆後判卡值。
    # WHY：卡值只看完全相同的數字，分不出儀表卡住和製程把閥推到極限；使用者 10/14 Q2 的規則照做，代價列規格 §9 第 10
    # 點、交檢查點 2 判斷；改規則時這一例要跟著重新決定，不是直接改期望值。
    valve = np.random.default_rng(19).uniform(0, 100, size=300)
    thv = validity.thresholds(_model(_pair(valve, 95), ["FV", "n"]), 2)
    assert thv["columns"]["FV"]["k"] == 5
    Xv = np.r_[np.random.default_rng(20).uniform(0, 100, size=20), [100.0] * 5]
    got = _kinds(_flags(_pair(Xv), ["FV", "n"], thv), 0, range(25))
    assert got[23] is None and got[24] == "stuck"
    # (xi) 會被存檔或比對的結果只有 JSON 原生型別（monitor._json 用 default=str：np.bool_(False) 會變成 "False"）
    st = full.state_at(160)
    rb = validity.rebase_state(st, 161)
    det = validity.ValiditySource(FrameSource(pd.DataFrame(X, columns=cols), cols), full).detail(150, 160)
    q = validity.quality_of(det, n_columns=3)
    pts = [{"status": "unavailable", "start": 150, "end": 160, "start_ts": "2026-10-08T00:00:00+00:00",
            "end_ts": "2026-10-08T00:09:00+00:00", "invalid_inputs": det}]
    summ = validity.quality_summary(pts, thresholds=th, sample_seconds=60.0, scope="stream", days=30)
    for x in (th, th4, st, rb, det, q, summ):
        assert _native(x), x
        assert json.loads(monitor._json(x)) == x
    assert rb["q"]["row"] == -1 and rb["q"]["start_row"] == 140 - 161
    # (xii) 子集模型接續：整列承接值記著當時的參數集合，換成 2 欄的模型時不得沿用 3 欄的整列串（3 欄的整列串從第 130 列
    # 起、2 欄的其實從第 120 列起：沿用會寫成「從第 130 列起」而且標確定）——整列承接不生效，等同沒有整列承接值
    # （呼叫端此時改走回看，規格 §3.13(3)）；逐欄承接照樣生效
    X3 = np.c_[_noise(300, 21), _noise(300, 22), _noise(300, 23)]
    X3[120:161, 0] = X3[120, 0]
    X3[120:161, 1] = X3[120, 1]
    X3[130:161, 2] = X3[130, 2]
    th3 = validity.thresholds(_model(np.c_[_noise(200, 24), _noise(200, 25), _noise(200, 26)], cols), 2)
    th2 = validity.thresholds(_model(np.c_[_noise(200, 24), _noise(200, 25)], cols[:2]), 2, columns=cols[:2])
    seed3 = _flags(X3[:150], cols, th3).state_at(149)
    assert seed3[validity.ROW]["start_row"] == 130 and seed3[validity.ROW]["columns"] == cols
    sub = _flags(X3[150:, :2], cols[:2], th2, first_row=150, seed=seed3)
    no_row = _flags(X3[150:, :2], cols[:2], th2, first_row=150,
                    seed={k: v for k, v in seed3.items() if k != validity.ROW})
    whole2 = _flags(X3[:, :2], cols[:2], th2)
    for r in range(150, 300):
        assert sub.state_at(r)[validity.ROW] == no_row.state_at(r)[validity.ROW]
        assert [sub.kind_at(r, j) for j in range(2)] == [no_row.kind_at(r, j) for j in range(2)]
        assert {c: sub.state_at(r)[c] for c in cols[:2]} == {c: whole2.state_at(r)[c] for c in cols[:2]}
    assert sub.state_at(155)[validity.ROW]["start_row"] == 150 and sub.state_at(155)[validity.ROW]["exact"] is False


class _Shifted:
    """只讀第 lo 列以後的資料流（列號是全域列號）；給 (ix) 用。"""

    def __init__(self, X, cols, lo):
        self._X, self.x_columns, self._lo = X, tuple(cols), lo
        self.source_id = "shifted"

    def __len__(self):
        return len(self._X)

    def x_slice(self, start, end):
        assert start >= self._lo
        return self._X[start:end]


# ---------------------------------------------------------------- T-DQ3（Rule 9 核心）

def _covert_case(name):
    try:
        ds, gt = registry.build(name)
    except Exception as exc:  # noqa: BLE001 —— 資料沒下載就跳過；寫明原因
        extra = "；變異 M-fixed、M-1x 只剩 (3) 守" if name == "steel_covert" else ""
        pytest.skip(f"{name} 讀不到（{type(exc).__name__}: {exc}）{extra}")
    return ds, gt


@pytest.mark.parametrize("case", ["tep_tp", "synthetic", "synthetic_int", "steel_covert"])
def test_tdq3_covert_drift_in_reference_data_is_not_flagged_as_an_instrument_problem(case, tmp_path):
    """T-DQ3 WHY（Rule 9 核心）：資料檢查不能吞掉本系統存在的理由——隱性偏移一旦被當成儀表問題就不告警。只用
    (1)(2)（偏移段相鄰相同的格數本來就是 0）時改壞規則照樣綠，所以加 (3) 量化到整數的合成資料與 (4) 鋼廠半合成。
    這是**回歸夾具**，不代表任何資料都成立：探針量化到 0.5 時正確規則也會標 1 格／1 段（out_rev2.txt q=0.5），量化或
    壓縮過的資料本來就可能誤標（規格 §9 第 8 點）。"""
    name = "synthetic" if case == "synthetic_int" else case
    ds, gt = _covert_case(name)
    W = 30 if case.startswith("synthetic") else 60
    # tep_tp 的偏移段要靠加強檢查才形成持續告警（實測：不開 0 段、開 4 段），所以照正式模型開；其他照探針不開
    fwer = case == "tep_tp"
    cols = list(gt.x_columns)
    X = ds.frame[cols].to_numpy(dtype=float)
    if case == "synthetic_int":  # probe_rev2.py q=1.0
        X = np.round(X)
    gm, dm = np.asarray(gt.golden_mask, bool), np.asarray(gt.drift_mask, bool)
    G = X[gm]
    b = build_bundle("A", HealthIndex().fit(G), cols, golden=G, created_at="tdq3", window=W, compute_fwer=fwer)
    th = validity.thresholds(b, validity.DEFAULT_MULTIPLIER)
    vf_full = _flags(X, cols, th)
    di = np.flatnonzero(dm)
    d0, d1 = int(di[0]), int(di[-1]) + 1
    assert int(vf_full.bad(d0, d1).sum()) == 0
    D = pd.DataFrame(X[d0:d1], columns=cols)
    plain = run_replay(b, FrameSource(D, cols), window=W, step=W)
    vf_d = _flags(X[d0:d1], cols, th, first_row=0, seed=validity.rebase_state(vf_full.state_at(d0 - 1), d0))
    for r in range(0, d1 - d0, 7):
        assert [vf_d.kind_at(r, j) for j in range(len(cols))] == \
               [vf_full.kind_at(r + d0, j) for j in range(len(cols))]
    vsrc = validity.ValiditySource(FrameSource(D, cols), vf_d)
    wrapped = run_replay(b, vsrc, window=W, step=W)
    assert [(s.status, None if s.health_index is None else round(s.health_index, 4)) for s in wrapped] == \
           [(s.status, None if s.health_index is None else round(s.health_index, 4)) for s in plain]
    assert sum(bool(s.persisted_alarm) for s in wrapped) >= 1
    pts = [{"status": s.status, "start": s.start, "end": s.end,
            **({"invalid_inputs": vsrc.detail(s.start, s.end)} if s.status == "unavailable" else {})} for s in wrapped]
    assert not [i for i in validity.episodes(pts)["items"] if i["kind"] in validity.QUALITY_KINDS]
    if case == "synthetic":  # (2) 端到端：預設檢查卡值的時間線與「不檢查」的時間線逐點相同
        path = str(tmp_path / "syn.joblib")
        bundle_mod.save(b, path)
        on = demo.score_timeline(path, "synthetic", stop_gap_minutes=30)
        off = demo.score_timeline(path, "synthetic", stop_gap_minutes=30,
                                  validity={"rule": "none", "multiplier": 2, "exempt": [], "faults": []})
        assert [(p["status"], p["health_index"]) for p in on["all_points"]] == \
               [(p["status"], p["health_index"]) for p in off["all_points"]]


# ---------------------------------------------------------------- T-DQ6（結構守門）

_SCORING = ("score_timeline", "window_detail", "incident_detail", "score_snapshot", "_score_current",
            "_current_window_detail")
_PRIMITIVES = ("poll_once", "run_replay")
_PRIMITIVE_ATTRS = ("y_flagged", "map_health")
_REQUIRED = {("demo", "score_timeline"), ("demo", "window_detail"), ("demo", "_current_window_detail"),
             ("data_workspace", "score_snapshot"), ("acceptance", "_score_group"), ("acceptance", "_y_holdout_fpr"),
             ("monitor", "_stream_line")}
_ALLOWED = {
    ("acceptance", "acceptance_report"): "v1 舊口徑，UI 不用（設計 R-7）",
    ("demo", "monitoring_overview"): "沒有畫面呼叫端（設計 R-7）",
    ("bundle", "verify"): "模型檔指紋重放（建模當下的訓練列，不是評分）",
    ("bundle", "build_bundle"): "建檔時記指紋（建模當下的訓練列，不是評分）",
    ("lifecycle", "assess_model_currency"): "模型時效評估（設計 R-7）",
}


def _py_files(*roots):
    for root in roots:
        yield from sorted((_ROOT / root).rglob("*.py"))


def _name(func):
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None


def _top_functions(tree):
    """(函式名, 節點)：模組層函式與模組層類別的方法（巢狀的內部函式算在外層函式裡）。"""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, node
        elif isinstance(node, ast.ClassDef):
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield sub.name, sub


def test_tdq6_every_scoring_path_passes_validity_or_is_listed_with_a_reason():
    """T-DQ6 WHY：「被旗標的值不進入任何多變量統計」——新路徑忘了接，卡住的值就悄悄進計算；被快取的路徑不能讀檔（P3-7）。"""
    # (1) 呼叫評分函式的每一處都帶 validity=（唯一例外：舊入口 _current_window 用預設）
    missing = []
    for path in _py_files("src", "frontend"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fname, fnode in _top_functions(tree):
            for node in ast.walk(fnode):
                if isinstance(node, ast.Call) and _name(node.func) in _SCORING:
                    if any(k.arg == "validity" for k in node.keywords):
                        continue
                    if path.name == "demo.py" and fname == "_current_window" and \
                            _name(node.func) == "_current_window_detail":
                        continue
                    missing.append(f"{path.relative_to(_ROOT)}:{node.lineno} {fname} → {_name(node.func)}")
    assert not missing, missing
    # (2) deploy/ 內呼叫評分原語的函式都在「必經」或「允許」清單；必經函式的本體寫死要接卡值檢查
    found = set()
    for path in sorted((_ROOT / "src" / "health_index" / "deploy").glob("*.py")):
        if path.name == "runner.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fname, fnode in _top_functions(tree):
            calls = [n for n in ast.walk(fnode) if isinstance(n, ast.Call)]
            hit = any(_name(c.func) in _PRIMITIVES for c in calls) or any(
                isinstance(c.func, ast.Attribute) and (c.func.attr in _PRIMITIVE_ATTRS or (
                    c.func.attr == "predict" and isinstance(c.func.value, ast.Attribute) and c.func.value.attr == "ss_"))
                for c in calls)
            if not hit:
                continue
            key = (path.stem, fname)
            found.add(key)
            assert key in _REQUIRED or key in _ALLOWED, f"{key} 呼叫評分原語，但不在必經或允許清單"
            if key in _REQUIRED:
                attrs = [c.func.attr for c in calls if isinstance(c.func, ast.Attribute)]
                args = [a.arg for a in fnode.args.args + fnode.args.kwonlyargs]
                if fname in ("score_timeline", "window_detail", "_current_window_detail", "_stream_line"):
                    assert "ValiditySource" in attrs, key
                elif fname == "score_snapshot":
                    assert any(isinstance(c.func, ast.Attribute) and c.func.attr == "flags"
                               and isinstance(c.func.value, ast.Name) and c.func.value.id == "validity_mod"
                               for c in calls), key
                    assert "bad" in attrs, key
                elif fname == "_score_group":
                    assert "bad" in args, key
                elif fname == "_y_holdout_fpr":
                    assert "skip" in args, key
    assert _REQUIRED <= found  # 必經函式沒有被改名或拆走
    # (3) 「不檢查」的規則只准測試用
    pat = re.compile(r"""["']rule["']\s*:\s*["']none["']|rule\s*=\s*["']none["']""")
    offenders = [str(p.relative_to(_ROOT)) for p in _py_files("src", "frontend")
                 if p.name != "validity.py" and pat.search(p.read_text(encoding="utf-8"))]
    assert not offenders, offenders
    # (4) validity.py 不讀檔、不 import 設定模組（被快取的評分路徑會用到）；預設值常數在 validity，policy 引用它
    tree = ast.parse((_ROOT / "src" / "health_index" / "deploy" / "validity.py").read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names |= {(node.module or "").split(".")[-1]} | {a.name for a in node.names}
    assert not names & {"policy", "storage", "instrument_faults", "json", "sqlite3", "frontend"}, names
    assert policy.SETTINGS["stuck_multiplier"].default is validity.DEFAULT_MULTIPLIER
