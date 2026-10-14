"""P1-6 批次 C2：首頁「換線回來觀察中」（資料流線）WHY 測試（Rule 9；設計 p1/reentry/design_final3.md §5.2、§9 T-R23b、
§10 批次 C2）。

WHY：綁了資料來源的線（即時線）首頁燈號照監控定稿 M22 讀自動監控已存的分數、不呼叫 ``_score_current``，所以批次 C1
接在 ``_score_current`` 裡的觀察提示照不到它。剛換回 A、還沒有完整時段時，即時線的燈號一樣停在換線前那段 A——燈號
看起來是「現在」，其實是換線前的結果。所以自動監控每輪要在線狀態（``monitor.status`` 的 ``lines``）記下「目前這段
從哪裡回來、為什麼、已評幾段」（來自 carry 的換線原因累加器），首頁照 C1 同一句話顯示。

這些測試在下列任一情況回來時必須失敗：
- 即時線剛換回來（0 個完整時段）線狀態沒有 ``reentry_watch``、首頁沒有提示，或沒寫明燈號仍是換線前的結果；
- 1 個完整時段時沒寫「至少 2 段才能判定」，或已經有 2 個完整時段（跨兩輪評分）還在提示——本段已評段數沒有跨輪記住；
- 加了提示之後即時線燈號（線狀態的 light、首頁的狀態／健康度／告警／待確認／資料時間）有任何一位改變，或首頁為了
  提示改去重算資料集（呼叫 ``_score_current``）；
- 提示的時間沒照同列「資料末窗」的 shown_time 規則（資料流存 UTC，卻照 UTC 寫，同一列差 8 小時）；
- 提示的計算丟例外時讓這一輪評分失敗或燈號改變，或首頁不說明「暫時無法計算」；
- 監控過期（燈號已經是灰色「過期」）還顯示「燈號仍是換線前的結果」；
- 升級前就開始的段（累加器沒有本段已評段數）被當成 0 段而提示，或資料還有積壓沒評完時拿「還沒有完整時段」誤導。

與既有測試的關係（使用者 2026-10-14 測試規則）：static 線的觀察提示與 ``reentry.watch_text`` 的句型已由
``test_reentry_home.py``（T-R23a）檢查；換線原因累加器（``reentry.fold``）的原因、門檻、跨輪承接已由
``test_reentry_monitor.py`` 檢查；即時線燈號讀已存分數（M22）已由 ``test_monitor_stream.py`` 檢查。本檔只測本批新增的
分支：累加器的本段已評段數、``reentry.stream_watch``、自動監控把提示寫進線狀態、``monitor.stream_asset`` 把提示帶到首頁。
"""
import copy

import numpy as np
import pandas as pd

from frontend import workbench as wb
from health_index.deploy import demo, monitor, reentry
from test_monitor_stream import _env
from test_reentry_monitor import _grow, _pm_line, _rows_of

_LAMP = ("status", "health", "alarm", "pending", "evidence_time")
# A 0–59（40–59 偏移：換線前的燈號是持續告警，「燈號不變」才有內容）→ B 60–79（不適用）→ A 80 起（回歸段，每分鐘一筆、
# 每段 10 筆；格子從資料流第 0 列起，80–89 是回來後第一個完整時段）
_ROWS = _rows_of(("A", range(0, 60), range(40, 60)), ("B", range(60, 80)), ("A", range(80, 120)))


def _home(env, line):
    ov = demo.assets_overview(env.reg, env.models, incidents_path=env.incidents, workspace_dir=env.data)
    [a] = [x for x in ov["assets"] if x["process_id"] == line.p["id"]]
    return ov, a


def _light(body):
    """線狀態的燈號（資料流代號每個暫存環境都不同，不比）。"""
    return {k: v for k, v in body["light"].items() if k != "stream_id"}


def _no_score_current(*a, **k):
    raise AssertionError("即時線首頁不得呼叫 _score_current（M22：讀已存分數）")


def _rounds(env, line, uptos):
    """依序長大到每個 upto 並跑一輪；回傳每輪之後的（``monitor.status`` 的線狀態, 首頁 overview, 首頁 asset）。"""
    out = {}
    for upto in uptos:
        _grow(env, line, _ROWS, upto)
        ov, a = _home(env, line)
        out[upto] = (monitor.status(env.models, env.data)["lines"][line.key], ov, a)
    return out


def _sub_env(tmp_path, monkeypatch, name):
    d = tmp_path / name
    d.mkdir()
    return _env(d, monkeypatch)


def test_tr23b_stream_watch_until_two_windows_and_never_changes_the_lamp(tmp_path, monkeypatch):
    """T-R23b WHY：即時線剛換回 A（0 個完整時段）→ ``monitor.status`` 的線狀態有 ``reentry_watch``，首頁寫明「燈號仍是
    換線前（時間）的結果」；1 個 → 「已有 1 個完整時段，至少 2 段才能判定」；2 個（第三輪才評到第二段，本段已評段數要
    跨輪記住）→ 提示消失。每一輪燈號（線狀態的 light 與首頁燈號欄位）與沒有本功能時逐位相同，且首頁不呼叫
    ``_score_current``。時間照同列「資料末窗」的 shown_time 規則：資料流存 UTC，畫面寫台灣時間並標明。"""
    monkeypatch.setattr(demo, "_score_current", _no_score_current)
    uptos = (85, 95, 105)
    base_env = _sub_env(tmp_path, monkeypatch, "without")
    with monkeypatch.context() as mp:  # 「沒有本功能時」：提示的計算換成什麼都不做（燈號應逐位相同）
        mp.setattr(reentry, "stream_watch", lambda *a, **k: None)
        base = _rounds(base_env, _pm_line(base_env, "A 線"), uptos)
    env = _sub_env(tmp_path, monkeypatch, "with")
    line = _pm_line(env, "A 線")
    got = _rounds(env, line, uptos)
    for upto in uptos:
        body, ov, a = got[upto]
        bbody, _bov, ba = base[upto]
        assert _light(body) == _light(bbody), upto            # 線狀態的燈號一個字不改
        assert tuple(a.get(k) for k in _LAMP) == tuple(ba.get(k) for k in _LAMP), upto
        assert a.get("reentry_watch_error") is None and body.get("reentry_watch_error") is None
    # 0 個完整時段
    body0, ov0, a0 = got[85]
    assert a0["status"] == "alarm" and a0["stream"] is True  # 前置：即時線、換線前（50–59 那段）是持續告警
    w = body0["reentry_watch"]                               # monitor.status 的線狀態帶提示（T-R23b 字面）
    assert (w["n_windows"], w["m"], w["causes"], w["prev_products"], w["product"]) == (0, 2, ["product_change"],
                                                                                       ["B"], "A")
    assert pd.Timestamp(w["since_ts"]) == pd.Timestamp("2026-10-08 01:20", tz="Asia/Taipei")  # 回歸段第一列（第 80 分）
    shown = wb.shown_time(a0["evidence_time"])
    assert shown == "2026-10-08 00:59（台灣時間）"            # 前置：同列「資料末窗」（燈號那一段的最後一筆）
    text = a0["reentry_watch"]["text"]
    assert text.startswith("換線回來觀察中：由 B 換回 A（10/08 01:20 起），還沒有完整時段")
    assert "燈號仍是換線前（10/08 00:59）的結果" in text and "台灣時間" in text
    assert "16:59" not in text and "17:20" not in text       # 不是 UTC 原樣（差 8 小時）
    home0 = str(wb.overview(ov0))
    assert text in home0 and shown in home0
    # 1 個完整時段（80–89 已評、燈號窗已經是回來後那一段）
    _body1, ov1, a1 = got[95]
    assert a1["status"] == "healthy"                          # 前置：P0-8 新段計數歸零，燈號窗是回來後的第一段
    assert a1["reentry_watch"]["n_windows"] == 1
    assert "已有 1 個完整時段，至少 2 段才能判定" in a1["reentry_watch"]["text"]
    assert "燈號仍是換線前" not in a1["reentry_watch"]["text"]
    assert a1["reentry_watch"]["text"] in str(wb.overview(ov1))
    # 2 個完整時段（第二段 90–99 在第三輪才評到）→ 提示消失
    body2, ov2, a2 = got[105]
    assert body2.get("reentry_watch") is None and a2["reentry_watch"] is None
    assert "回來觀察中" not in str(wb.overview(ov2))
    # 過期（監控超過 3 倍間隔沒更新）：燈號已經是灰色「過期」，不能再說「燈號仍是換線前的結果」
    stale = monitor.stream_asset({**body0, "updated_at": "2026-10-08T00:00:00+00:00"}, interval=5,
                                 now="2026-10-09T00:00:00+00:00")
    assert stale["status"] == "stale" and stale.get("reentry_watch") is None
    # 待確認（單次超標）也是燈號，一樣停在換線前那一段：不提示的話首頁的「待確認」會被讀成「現在」單次超標——要帶同一句
    # （同一份線狀態只把燈號改成待確認；更新時間設在 1 分鐘前，不會被當成過期）
    pend = monitor.stream_asset({**body0, "light": {**body0["light"], "state": "pending"},
                                 "updated_at": "2026-10-09T00:00:00+00:00"}, interval=5, now="2026-10-09T00:01:00+00:00")
    assert (pend["status"], pend["pending"]) == ("healthy", True)  # 前置：首頁顯示的是待確認燈號
    assert pend["reentry_watch"]["text"] == text and pend["reentry_watch_error"] is None


def test_tr23b_stream_watch_failure_keeps_the_round_and_the_lamp(tmp_path, monkeypatch):
    """T-R23b WHY（比照 C1 的 R2-M3）：提示只是附加資訊；算不出來時這一輪的評分照常（結束碼 0、燈號逐位不變），線狀態
    記下原因、首頁小字「換線回來觀察提示暫時無法計算」，不能整條線失敗或燈號變灰。"""
    monkeypatch.setattr(demo, "_score_current", _no_score_current)
    base_env = _sub_env(tmp_path, monkeypatch, "without")
    with monkeypatch.context() as mp:
        mp.setattr(reentry, "stream_watch", lambda *a, **k: None)
        base = _rounds(base_env, _pm_line(base_env, "A 線"), (85,))[85]

    def boom(*a, **k):
        raise RuntimeError("boom")
    env = _sub_env(tmp_path, monkeypatch, "with")
    line = _pm_line(env, "A 線")
    monkeypatch.setattr(reentry, "stream_watch", boom)
    body, ov, a = _rounds(env, line, (85,))[85]                 # _grow 內斷言這一輪結束碼 0
    assert a["status"] == "alarm"                                # 前置：有燈號可以被弄壞
    assert _light(body) == _light(base[0])
    assert tuple(a.get(k) for k in _LAMP) == tuple(base[2].get(k) for k in _LAMP)
    assert "boom" in body["reentry_watch_error"] and body.get("reentry_watch") is None
    assert a.get("reentry_watch") is None and "boom" in a["reentry_watch_error"]
    home = str(wb.overview(ov))
    assert "換線回來觀察提示暫時無法計算" in home and "回來觀察中：" not in home


def _unit_inputs():
    """純函式用的資料流尾段：A 0–29 → B 30–39（不適用）→ A 40–44；每分鐘一筆；窗長 10。"""
    ts = pd.date_range("2026-10-08 00:00", periods=45, freq="min", tz="UTC")
    prod = ["A"] * 30 + ["B"] * 10 + ["A"] * 5
    frame = pd.DataFrame({"row": np.arange(45), "timestamp": ts, "grade_label": prod})
    seg = np.array([1] * 30 + [-1] * 10 + [2] * 5)
    starts = np.zeros(45, dtype=bool)
    starts[[0, 30, 40]] = True
    return frame, seg, starts


def test_tr23b_stream_watch_counts_only_what_it_knows():
    """T-R23b（本批新增分支）WHY：
    (1) 本段已評段數只能從累加器知道；升級前就開始的段（``current`` 沒有 ``n_windows``）不知道已評幾段——當成 0 會在
        已經評了很多段的線上寫「還沒有完整時段；燈號仍是換線前的結果」，所以不提示（不猜）。
    (2) 資料還有積壓（游標之後至少一個完整時段沒評）時，燈號落後是因為積壓（線狀態另有「還有 N 段等評分」），不能寫成
        「還沒有完整時段」；而且積壓時每輪重折疊整段積壓違反 Rule 6——不提示。
    (3) 正常情況（游標之後不到一個時段）照提示；探測只用累加器的副本，不改到要存回去的累加器。
    (4) 無法判讀的段也算一段（設計 §5.2「完整窗數含無法判讀」，與 static 線的 ``watch`` 同口徑——同一份資料在兩種線上
        要是同一句話）：不算的話「已有 N 個完整時段」少算，已經有 2 個完整時段了提示還不消失。
    (5) m＝max(k, 2)：k＝3（連 3 段才算持續告警）時要 3 段才能判定，第 2 段時仍要提示；k＝1 時仍至少 2 段（Q-R1：1 段
        不能判乾淨），不能 1 段就讓提示消失。"""
    frame, seg, starts = _unit_inputs()

    def sw(a, *, cursor=45, k=2):
        return reentry.stream_watch(a, frame, seg, starts, 0, n=45, cursor=cursor, window=10, k=k, stop_gap_minutes=30.0,
                                    stop_gap_source="global")
    acc = reentry.new_acc("s1", next_row=0, known=True)
    reentry.fold(acc, frame, seg, starts, 0, upto=40, stop_gap_minutes=30.0, stop_gap_source="global")
    kept = copy.deepcopy(acc)
    w = reentry.stream_watch(acc, frame, seg, starts, 0, n=45, cursor=40, window=10, k=2, stop_gap_minutes=30.0,
                             stop_gap_source="global")
    assert acc == kept                                           # (3) 不改到累加器
    assert (w["n_windows"], w["causes"], w["prev_products"], w["stop_gap_source"]) == (0, ["product_change"], ["B"],
                                                                                     "global")
    assert (w["product"], w["gap_minutes"], w["stop_gap_minutes"], w["m"]) == ("A", 1.0, 30.0, 2)
    assert pd.Timestamp(w["since_ts"]) == pd.Timestamp("2026-10-08 00:40", tz="UTC")  # 回歸段第一列（還沒被折疊過）
    # (1) 升級前就開始的段：累加器的目前段沒有本段已評段數
    old = copy.deepcopy(acc)
    reentry.fold(old, frame, seg, starts, 0, upto=45, stop_gap_minutes=30.0, stop_gap_source="global")
    assert old["current"]["n_windows"] == 0                     # 前置：新版的累加器有這一欄
    old["current"].pop("n_windows")
    old["current"].pop("since_ts")
    assert reentry.stream_watch(old, frame, seg, starts, 0, n=45, cursor=45, window=10, k=2, stop_gap_minutes=30.0,
                                stop_gap_source="global") is None
    # 升級後又評了一段：fold_window 也不能把「不知道」從 0 起算——否則下一輪就寫「已有 1 個完整時段」（實際可能已評很多段）
    reentry.fold_window(old, "healthy", False, False)
    assert "n_windows" not in old["current"] and sw(old) is None
    # (2) 積壓：游標之後還有完整時段沒評。輸入是刻意造的：沿用上面「正常情況」那個累加器（已折疊到第 40 列），只把游標
    # 往回設成 30（45−30＝15 列 ≥ 窗長 10＝還有一個完整時段沒評）。fold 從累加器自己的 next_row（40）接著折疊、不看
    # 游標，所以除了「積壓」這一條，輸入與上面回傳提示的正常情況完全相同——回 None 只能是因為積壓，不是別的條件剛好
    # 不成立。（實際監控裡累加器只折疊到游標＝30；這裡沿用折疊到 40 的，只為了讓輸入與正常情況只差游標一項。）
    assert reentry.stream_watch(acc, frame, seg, starts, 0, n=45, cursor=30, window=10, k=2, stop_gap_minutes=30.0,
                                stop_gap_source="global") is None
    # (4) 無法判讀的段也算一段：1 段無法判讀 →「已有 1 個完整時段」；再 1 段可判讀 → 已有 2 個完整時段，提示消失（產線頁
    #     的判定另寫「無法判定（不到 2 個可判讀時段）」，§5.2 已知差異）
    cnt = copy.deepcopy(acc)
    reentry.fold(cnt, frame, seg, starts, 0, upto=45, stop_gap_minutes=30.0, stop_gap_source="global")
    reentry.fold_window(cnt, "unavailable", False, False)
    assert sw(cnt)["n_windows"] == 1
    reentry.fold_window(cnt, "healthy", False, False)
    assert cnt["current"]["n_windows"] == 2 and sw(cnt) is None
    # (5) k＝3：已有 2 個完整時段仍提示，至少 3 段；k＝1：至少 2 段
    assert (sw(cnt, k=3)["n_windows"], sw(cnt, k=3)["m"]) == (2, 3)
    assert sw(acc, cursor=40, k=1)["m"] == 2
