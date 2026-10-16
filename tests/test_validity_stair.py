"""S1 卡值階梯修正（使用者 2026-10-16 題 1 選 (b)）：直線補值加四捨五入造成的「階梯」不算卡值——WHY 測試（Rule 9）。
規格：docs/handoff/specs/S1.md §3.1、§5（T-ST1～T-ST6、T-ST8、T-ST9；T-ST7 在 test_validity_ui.py，三處一致併進
test_validity_lines.py 的 T-DQ5）。

WHY：A9 走查時，歷史庫缺資料的 2 小時被匯出程式用直線補起來、又只留兩位小數，同一個值連續幾十筆再變一格（像樓梯），
A7 的卡值檢查把 21 支正常儀表判成卡值、整段變灰（H1 擋交付）。使用者選 (b)：一格一格的階梯不算卡值，**真的停在同一個
值不動的，照舊判卡值**。

這些測試在下列任一情況回來時必須失敗：階梯仍被判卡值；容差拿掉（浮點差 0.010000000000019 ≠ 0.01）；「緊鄰長串」
放行沒有逐格上限（貼著樓梯的真卡值整串漏判）；上限算成這一段裡的位置；一邊一格就算、不看方向、鄰串不要求夠長、沒有
變動也算；階梯格子被當成不能用（``Flags.bad``）或寫成新的 ``KIND_CODES``；分輪承接少帶 ``stair_in``／``prev_len``；
最小單位改回相鄰差法或拿掉殘渣下限；階梯紀錄把卡值紀錄擠出前 20 筆；規則換版沒換字或說明句只寫代碼。
"""
import json
from types import SimpleNamespace

import numpy as np

from health_index.deploy import monitor, validity

CTX = validity.default_context()
STUCK = validity.KIND_CODES["stuck"]
# 共用夾具（照 gen_dirty.build() 第 3、4 步的寫法；不 import gen_dirty）：(平均, 雜訊, 量化單位)
SPEC = {"T": (169.0, 0.5, 0.01), "P": (2.5, 0.03, 0.01), "A": (7.0, 0.25, 0.5), "L": (50.0, 0.5, 1.0)}
ENDS = {"T": (168.97, 169.00), "P": (2.47, 2.50), "A": (6.6, 7.4), "L": (48.6, 51.4)}
COLS = list(SPEC) + ["N"]   # N：沒有補值的雜訊欄（6 位小數）。4 欄同時補值時整列會同時不動、被判成資料來源凍結（整列規則
#                              S1 不改），規格的 4 欄夾具測不到卡值，所以另加一欄真實資料（A9 的 61 欄裡也有沒補值的列）


def _gen(n, seed):
    rng = np.random.default_rng(seed)
    out = [np.round((m + s * rng.normal(size=n)) / q) * q for m, s, q in SPEC.values()]
    out.append(np.round(rng.normal(size=n), 6))
    return np.c_[tuple(out)]


def _model(G, cols=COLS):
    return SimpleNamespace(x_columns=list(cols), health=SimpleNamespace(_golden_=np.asarray(G, dtype=float)))


G = _gen(3000, 1)
TH = validity.thresholds(_model(G), 2.0)
TH_A7 = {**TH, "columns": {c: {k: v for k, v in t.items() if k != "quantum"} for c, t in TH["columns"].items()}}


def _stairs(X, cols=("T", "P", "A", "L"), a=199, z=320):
    """第 a+1～z−1 列用第 a、z 列的指定端點線性插補後再量化（每欄的樓梯形狀固定：A 一定是 6.5→7.0→7.5）。"""
    X = np.array(X, dtype=float, copy=True)
    for c in cols:
        j = COLS.index(c)
        lo, hi = ENDS[c]
        q = SPEC[c][2]
        X[a, j], X[z, j] = lo, hi
        X[a + 1:z, j] = np.interp(np.arange(a + 1, z), [a, z], [lo, hi])
        X[a:z + 1, j] = np.round(X[a:z + 1, j] / q) * q
    return X


X1 = _stairs(_gen(600, 2))


def _flags(X, th=TH, **kw):
    return validity.flags(np.asarray(X, dtype=float), columns=COLS, thresholds=th, ctx=kw.pop("ctx", CTX), **kw)


def _held(vf, j, row):
    """第 row 列所屬那串（全域列號）：(起點, 終點＋1)。"""
    i = row - vf.first_row
    s = int(vf.start[i, j])
    e = i
    while e + 1 < vf.n and int(vf.start[e + 1, j]) == s:
        e += 1
    return s, vf.first_row + e + 1


# ---------------------------------------------------------------- T-ST1

def test_tst1_interpolated_staircase_is_not_stuck():
    """T-ST1 WHY：A9——直線補值＋兩位小數讓 21 支正常儀表被判卡值、整段變灰（H1 擋交付）。同一份資料在 A7 規則（門檻
    沒有最小單位）下 4 欄都有卡值，證明這份資料真的會踩到；S1 後樓梯附近一格卡值都沒有，而且被放行的格子正好是舊卡值
    減新卡值。"""
    new, old = _flags(X1), _flags(X1, TH_A7)
    for c in ("T", "P", "A", "L"):
        j = COLS.index(c)
        assert (old.kinds[190:331, j] == STUCK).sum() > 0, c
        assert (new.kinds[190:331, j] == STUCK).sum() == 0, c
    assert np.array_equal(new.stair, (old.kinds == STUCK) & (new.kinds != STUCK))
    assert np.array_equal(new.kinds[old.kinds != STUCK], old.kinds[old.kinds != STUCK])


# ---------------------------------------------------------------- T-ST2

def _case(seed=3, n=600):
    return _gen(n, seed)


def test_tst2_really_stuck_values_are_still_stuck():
    """T-ST2 WHY：使用者 (b)「真的停在同一個值不動的，照舊判卡值」。階梯判斷不能把卡住後恢復只差一格、前面剛好一格一格
    走、一進一退、平的補值，或**一端貼著樓梯**的卡值整串放掉（審查實測：沒有逐格上限時，樓梯後卡住 700 列整串漏判）。"""
    T, P, A, L = (COLS.index(c) for c in "TPAL")

    def held_is_stuck(X, j, row):
        vf = _flags(X)
        s, e = _held(vf, j, row)
        cells = slice(s - vf.first_row, e - vf.first_row)
        assert (vf.kinds[cells, j] == STUCK).sum() > 0 and not vf.stair[cells, j].any(), (COLS[j], row)
    # (a) 保持前值後回到雜訊
    X = _case()
    X[100:160, T] = X[99, T]
    X[98, T] = X[99, T] + 0.2
    held_is_stuck(X, T, 120)
    # (b) 恢復時只變一格（進來那一步不是一格）
    X = _case()
    X[99, T] = X[98, T] + 0.07
    X[100:160, T] = X[99, T]
    X[160, T] = np.round((X[99, T] + 0.01) / 0.01) * 0.01
    X[161, T] = X[160, T] + 0.3
    held_is_stuck(X, T, 120)
    # (c) 補值兩端四捨五入後相同（平的）
    X = _case()
    X[99:220, T] = 168.97
    X[98, T], X[220, T] = 168.5, 169.4
    held_is_stuck(X, T, 150)
    # (d) A：6.5×8 → 7.0×100 → 6.5（上一格又下一格）
    X = _case()
    X[90:98, A], X[98:198, A], X[198, A] = 6.5, 7.0, 6.5
    X[89, A] = 5.0
    held_is_stuck(X, A, 150)
    # (e) P：2.46、2.47 各 1 列、2.48 保持 60 列、再跳到 2.55（前面一格一格的短串）
    X = _case()
    X[97, P], X[98, P], X[99, P] = 2.40, 2.46, 2.47
    X[100:160, P], X[160, P] = 2.48, 2.55
    held_is_stuck(X, P, 130)
    # (e′) 同 (e) 反過來：2.45 保持 60 列之後 2.46、2.47 各 1 列、再跳到 2.55（後面一格一格的短串不夠長）
    X = _case()
    X[99, P], X[100:160, P] = 2.30, 2.45
    X[160, P], X[161, P], X[162, P] = 2.46, 2.47, 2.55
    held_is_stuck(X, P, 130)

    def capped(X, j, row, side):
        """被保持那串裡，超過上限「鄰串全長＋k」的格子全都是卡值，而且卡值格數 > 0。"""
        vf = _flags(X)
        k = TH["columns"][COLS[j]]["k"]
        s, e = _held(vf, j, row)
        if side == "before":
            ps, _pe = _held(vf, j, s - 1)
            cap = (s - ps) + k
            pos = np.arange(s, e) - s + 1
        else:
            ns, ne = _held(vf, j, e)
            cap = (ne - ns) + k
            pos = e - np.arange(s, e)
        kinds = vf.kinds[s - vf.first_row:e - vf.first_row, j]
        beyond = (pos > cap) & (np.arange(s, e) - s + 1 >= k)  # 超過上限、而且本來就達卡值門檻的格子
        assert (kinds == STUCK).sum() > 0 and beyond.any(), COLS[j]
        assert (kinds[beyond] == STUCK).all(), COLS[j]
        assert not vf.stair[s - vf.first_row:e - vf.first_row, j][beyond].any(), COLS[j]
    # (f) 樓梯後立刻卡住 700 列，之後跳離 5 格
    for c in "TLA":
        j = COLS.index(c)
        X = _stairs(_case(n=1400))
        X[321:1021, j] = X[320, j]
        X[1021, j] = X[320, j] + 5 * SPEC[c][2]
        capped(X, j, 800, "before")
    # (g) 卡住 600 列之後才補值（樓梯）
    X = _case(n=1400)
    v = X[99, T]
    X[98, T] = v + 0.2
    X[100:700, T] = v
    X[700:820, T] = np.round(np.interp(np.arange(700, 820), [699, 820], [v, v + 0.03]) / 0.01) * 0.01
    X[820, T] = np.round((v + 0.03) / 0.01) * 0.01
    capped(X, T, 300, "after")
    # (h) 慢爬升中卡住：整數欄、沒有雜訊、每 300 列升 1 格，中途 600 列保持不動（審查 exp_e A4'）
    rng = np.random.default_rng(11)
    Gh = np.c_[np.round(50 + rng.normal(0, .3, 3000)), np.round(rng.normal(size=3000), 6)]
    th = validity.thresholds(_model(Gh, ["R", "N"]), 2.0)
    v = np.round(50 + np.arange(3000) / 300.0)
    v[:300] = np.round(50 + rng.normal(0, .3, 300))
    v[1350:1950] = v[1349]
    Xh = np.c_[v, np.round(rng.normal(size=3000), 6)]
    vf = validity.flags(Xh, columns=["R", "N"], thresholds=th, ctx=CTX)
    s, e = _held(vf, 0, 1500)
    ps, _ = _held(vf, 0, s - 1)
    cap = (s - ps) + th["columns"]["R"]["k"]
    pos = np.arange(s, e) - s + 1
    assert (vf.kinds[s:e, 0] == STUCK).sum() > 0 and (vf.kinds[s:e, 0][pos > cap] == STUCK).all()


# ---------------------------------------------------------------- T-ST3

def test_tst3_ambiguous_coarse_staircase_is_recorded_and_named():
    """T-ST3 WHY：0.5 一格的儀表真的卡住、卡住前後剛好同方向各差一格時，規則分不出和階梯的差別（D1 已知限制）；分不出
    時不能無聲：要在儀表問題紀錄指名、寫出每格多少，讓人去核對原始紀錄（Rule 12）。"""
    A = COLS.index("A")
    X = _case()
    X[95:100, A], X[100:200, A], X[200, A], X[94, A] = 6.5, 7.0, 7.5, 5.0
    vf = _flags(X)
    k = TH["columns"]["A"]["k"]
    assert not (vf.kinds[100:200, A] == STUCK).any()
    assert vf.stair[100:200, A].sum() == 100 - k + 1
    pts = []
    for s in range(0, 600, 30):
        st = vf.stair_detail(s, s + 30)
        pts.append({"status": "healthy", "start": s, "end": s + 30, "start_ts": f"2026-10-16T00:{s // 30:02d}:00+08:00",
                    "end_ts": f"2026-10-16T00:{s // 30:02d}:59+08:00", **({"stair_inputs": st} if st else {})})
    items = validity.episodes(pts)["items"]
    [rec] = [r for r in items if r["kind"] == "stair"]
    assert rec["column"] == "A" and rec["quantum"] == 0.5 and rec["rows"] == 100 - k + 1
    assert "（每格 0.5）" in validity.stair_note(rec)


# ---------------------------------------------------------------- T-ST4

def test_tst4_staircase_rule_only_ever_unflags_stuck_cells():
    """T-ST4 WHY：階梯判斷只能把卡值改判成可用，不能新增無法判讀，也不能動整列凍結與無效值（T-DQ3 的前提：隱性偏移不能
    被當成儀表問題）；階梯格子不能被當成不能用（``Flags.bad`` 不含它）。"""
    rng = np.random.default_rng(6)
    assert "stair" not in validity.KIND_CODES and "stair" not in validity.QUALITY_KINDS
    for _ in range(200):
        x = rng.integers(0, 3, size=(60, 2)).astype(float)
        x[rng.random((60, 2)) < 0.05] = np.nan
        for k in (2, 3, 5, 8):
            col = {"k": k, "longest": None, "not_applicable": False}
            th = {"multiplier": 2.0, "n_train": 100, "columns": {"x": {**col, "quantum": 1.0}, "y": {**col, "quantum": 1.0}},
                  "row": {"k": 3, "longest": 1, "not_applicable": False}}
            th_a7 = {**th, "columns": {"x": col, "y": col}}
            new = validity.flags(x, columns=["x", "y"], thresholds=th, ctx=CTX)
            old = validity.flags(x, columns=["x", "y"], thresholds=th_a7, ctx=CTX)
            ns, os_ = new.kinds == STUCK, old.kinds == STUCK
            assert not (ns & ~os_).any()
            assert np.array_equal(os_ & ~ns, new.stair)
            other = old.kinds != STUCK
            assert np.array_equal(new.kinds[other], old.kinds[other])
            assert not new.bad(0, 60)[new.stair].any()


# ---------------------------------------------------------------- T-ST5

def _same_from(a, b, rows):
    for r in rows:
        assert [a.kind_at(r, j) for j in range(len(COLS))] == [b.kind_at(r, j) for j in range(len(COLS))], r
        assert np.array_equal(a.stair[r - a.first_row], b.stair[r - b.first_row]), r
        assert a.state_at(r) == b.state_at(r), r


def test_tst5_round_by_round_equals_all_at_once():
    """T-ST5 WHY：自動監控是分輪收的；承接少一個欄位，跨兩輪的樓梯就會被判卡值，或上限在兩輪各算一次而和時間線判得
    不一樣（P1-M6）。"""
    X_f = _stairs(_case(n=1400))
    T = COLS.index("T")
    X_f[321:1021, T] = X_f[320, T]
    X_f[1021, T] = X_f[320, T] + 0.05
    full_f = _flags(X_f)
    s, _e = _held(full_f, T, 800)
    ps, _ = _held(full_f, T, s - 1)
    cap_row = s + (s - ps) + TH["columns"]["T"]["k"] - 1  # 上限那一格（全域列號）
    assert full_f.kind_at(cap_row, T) is None and full_f.kind_at(cap_row + 1, T) == "stuck"
    for X, cuts in ((X1, (150, 205, 240, 318, 321, 400)), (X_f, (cap_row - 1, cap_row, cap_row + 1))):
        full = _flags(X)
        for cut in cuts:
            first = _flags(X[:cut])
            second = _flags(X[cut:], first_row=cut, seed=first.state_at(cut - 1))
            _same_from(second, full, range(cut, len(X)))
            # 接續的新資料流（列號從 0 起）：rebase_state 後同樣相同
            moved = _flags(X[cut:], first_row=0, seed=validity.rebase_state(first.state_at(cut - 1), cut))
            for r in range(0, len(X) - cut, 7):
                assert np.array_equal(moved.kinds[r], full.kinds[r + cut]) and \
                    np.array_equal(moved.stair[r], full.stair[r + cut]), (cut, r)
    # (ii) 每 37 列一輪接到底：每一輪＝只看得到這一輪結尾之前的資料一次算（自動監控只讀已收到的列）
    seed, lo = None, 0
    while lo < len(X1):
        hi = min(len(X1), lo + 37)
        part = _flags(X1[lo:hi], first_row=lo, seed=seed)
        _same_from(part, _flags(X1[:hi]), range(lo, hi))
        seed, lo = part.state_at(hi - 1), hi
    # A7 舊承接（沒有 S1 的鍵）不出錯；JSON 往返不變
    first = _flags(X1[:240])
    old_seed = {c: {k: v for k, v in item.items() if k not in ("stair_in", "prev_len", "prev_in")}
                for c, item in first.state_at(239).items()}
    _flags(X1[240:], first_row=240, seed=old_seed)
    st = first.state_at(239)
    assert json.loads(monitor._json(st)) == st and {"stair_in", "prev_len", "prev_in"} <= set(st["T"])


# ---------------------------------------------------------------- T-ST6

def test_tst6_rule_change_is_a_new_epoch_with_a_plain_note():
    """T-ST6 WHY：改規則後的段不能和舊規則的段混在一起而不說明（T-DQ10 同理）；靜態線要真的重評，S14 那幾段才會變回
    可評分——規則版本沒換字就不會換 epoch。"""
    assert validity.RULE == "stuck_v2"
    old = {"mode": "static", "settings": {"stop_gap_minutes": 30, "validity_rule": "stuck_v1", "stuck_multiplier": 2.0}}
    new = {"mode": "static", "settings": {"stop_gap_minutes": 30, "validity_rule": validity.RULE, "stuck_multiplier": 2.0}}
    changes = monitor._changes(old, new)
    assert any(c["item"] == "validity" for c in changes)
    text = monitor._epoch_note("settings_changed", changes, "2026-10-16T10:00:00+08:00", mode="static")
    assert text.startswith("系統更新：卡值檢查規則改版（直線補值加四捨五入造成的「階梯」不再算卡值；stuck_v1→stuck_v2，"
                           "卡值倍數 2）")


# ---------------------------------------------------------------- T-ST8

def test_tst8_quantum_estimate_is_stable():
    """T-ST8 WHY：一筆浮點殘渣就讓這支的階梯判斷無聲失效、畫面顯示 2.84e-14（Rule 12）；雜訊遠大於量化單位時相鄰差
    常拿不到真正的一格。估不出來要照實寫。"""
    from frontend import fleet

    rng = np.random.default_rng(8)
    g = np.round(169 + 0.5 * rng.normal(size=3000), 2)
    assert np.isclose(validity.quantum(g), 0.01, rtol=1e-6)
    assert np.isclose(validity.quantum(np.r_[g, g[0] + 3e-14]), 0.01, rtol=1e-6)
    wide = np.round(30 * rng.normal(size=3450), 2)
    a, b = wide[1:], wide[:-1]
    assert np.abs(a - b)[a != b].min() > 0.015  # 相鄰差法會估成 ≥ 0.02（這份資料有意義）
    assert np.isclose(validity.quantum(wide), 0.01, rtol=1e-6)
    assert validity.quantum(np.full(100, 7.0)) is None
    assert validity.quantum([1.0, 1.0 + 1e-15]) is None
    q = {"thresholds": {"multiplier": 2.0, "columns": {"X": {"k": 5, "longest": 2, "not_applicable": False,
                                                              "quantum": None}}}, "sample_seconds": 60}
    from test_validity_ui import _all_text
    text = _all_text(fleet.html.Div(fleet._threshold_text(q)))
    assert validity.STAIR_NO_QUANTUM in text and "e-" not in text


# ---------------------------------------------------------------- T-ST9

def test_tst9_staircase_records_do_not_push_out_stuck_records():
    """T-ST9 WHY：歷史庫斷一次就產生十幾筆階梯紀錄（L2 一次 15～16 支），不能把要處理的卡值紀錄擠到「另有 N 筆」。"""
    def pt(i, inv=None, st=None):
        return {"status": "unavailable" if inv else "healthy", "start": i * 10, "end": i * 10 + 10,
                "start_ts": f"2026-10-16T{i:02d}:00:00+08:00", "end_ts": f"2026-10-16T{i:02d}:09:00+08:00",
                **({"invalid_inputs": inv} if inv else {}), **({"stair_inputs": st} if st else {})}
    stuck = {"PI1": {"rows": 10, "kind": "stuck", "kinds": {"stuck": 10}, "since_ts": "2026-10-16T01:00:00+08:00",
                     "since_exact": True, "since_row": 10, "value": 3.0}}
    stairs = {f"S{i:02d}": {"rows": 5, "first_row": 50, "last_row": 59, "since_row": 50,
                            "since_ts": "2026-10-16T05:00:00+08:00", "since_exact": True, "quantum": 0.01}
              for i in range(25)}
    pts = [pt(0), pt(1, inv=stuck), pt(2), pt(5, st=stairs), pt(6)]
    out = validity.episodes(pts)
    assert any(r["kind"] == "stuck" for r in out["items"]) and out["more"] == 6 and out["more_stair"] == 6
    from test_validity_ui import _all_text, _section
    q = {"rule": validity.RULE, "multiplier": 2.0, "thresholds": None, "sample_seconds": 60, "scope": "static",
         "days": None, **out}
    assert "另有 6 筆紀錄沒有列出（其中 6 筆是一格一格的慢慢變化）" in _all_text(_section(q))
    # 首頁原因句的起點只給卡值與凍結：同一支同時有進行中的卡值與階梯紀錄時，不能被階梯那筆蓋掉
    both = [{"column": "PI1", "kind": "stuck", "ongoing": True, "since_ts": "t-stuck", "since_exact": True,
             "since_row": 1},
            {"column": "PI1", "kind": "stair", "ongoing": True, "since_ts": "t-stair", "since_exact": True,
             "since_row": 9}]
    assert validity.quality_since({"items": both}) == {"PI1": {"kind": "stuck", "ts": "t-stuck", "exact": True, "row": 1}}
    # 沒有階梯：輸出的鍵與排序和 S1 前相同（不多 quantum、不多 more_stair）
    plain = validity.episodes([pt(0), pt(1, inv=stuck), pt(2)])
    assert set(plain) == {"items", "more"}
    assert set(plain["items"][0]) == {"column", "kind", "since_ts", "since_exact", "since_row", "end_ts", "ongoing",
                                      "value", "rows", "end_reason", "replaced_by"}
