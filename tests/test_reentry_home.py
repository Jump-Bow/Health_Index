"""P1-6 批次 C1：首頁「換線回來觀察中」（static 線）WHY 測試（Rule 9；設計 p1/reentry/design_final3.md §5.2、§9 T-R23a，
addendum_main.md 第 2、5 點）。

WHY：首頁燈號＝「最後一個可評分窗是否持續告警」（P0-9、2026-10-06 裁決）。剛換回 A、還沒有完整時段時，最後一個可評分窗
仍停在**換線前**那段 A——燈號看起來是「現在」，其實是換線前的結果，這正是燈號最容易誤導的時候。所以首頁要加一行
「換線回來觀察中……燈號仍是換線前（時間）的結果」；只因停機回來的段（Q-R2）用停機的句型。

這些測試在下列任一情況回來時必須失敗：
- 剛換回來（0 個完整時段）首頁沒有提示，或沒有寫明燈號仍是換線前的結果；1 個完整時段時沒寫「至少 2 段才能判定」；
- 已經有 2 個完整時段還在提示（提示不消失）；
- 加了提示之後燈號（健康度、告警、狀態、待確認、資料時間）有任何一位改變（燈號口徑一個字不改）；
- 提示的計算丟例外時被外層吞成「資料不可得」、把有燈號的線變灰（第二輪 R2-M3）；或失敗時首頁不說明。
- 提示的時間沒照同列「資料末窗」的規則（UTC 存放卻照 UTC 寫，同一列差 8 小時；沒有時區卻不標明）。
"""
import os

import numpy as np
import pandas as pd
import pytest

from frontend import workbench as wb
from health_index.adapters.base import GroundTruth
from health_index.deploy import demo, reentry
from health_index.deploy.assets import AssetStore
from health_index.interface import ProcessDataset
from test_reentry import _frame

_AT = "2026-10-10T09:00:00+08:00"
_W = 30
_X = ("p1", "p2", "p3", "p4")
_LAMP = ("health", "alarm", "status", "pending", "evidence_time")


def _change_frame():
    """A 300 列 → B 100 列 → A（每 3 分鐘一筆）；回歸段從第 400 列（20:00）開始。換線前最後幾段 A 超標，
    讓換線前的燈號是持續告警——「燈號不變」才有內容（全綠的線改錯了也看不出來）。"""
    f = _frame([dict(product="A", n=300), dict(product="B", n=100), dict(product="A", n=120)])
    f.loc[200:299, list(_X)] += 6.0
    return f


def _stop_frame():
    """A 300 列 → 資料中斷 60 分鐘（全系統預設停機門檻 30 分鐘 → 停機）→ A；只因停機回來（Q-R2）。"""
    f = _frame([dict(product="A", n=300), dict(product="A", n=120, gap=60)])
    f.loc[200:299, list(_X)] += 6.0
    return f


def _overview(tmp_path, monkeypatch, frame, rows):
    """registry 一條線、現役模型建在第 0–199 列（產品 A）；registry.build 只回資料的前 rows 列（資料一路長大）。"""
    sub = frame.iloc[:rows].reset_index(drop=True)

    def build(name, **kw):
        gm = np.zeros(len(sub), dtype=bool)
        gm[:200] = True
        return (ProcessDataset(frame=sub.copy(), x_columns=_X, name="custom"),
                GroundTruth(x_columns=_X, golden_mask=gm, segments=(), drift_mask=None))
    monkeypatch.setattr(demo.registry, "build", build)
    md = str(tmp_path / f"models{rows}")
    reg = os.path.join(md, "registry.json")
    if not os.path.exists(reg):
        store = AssetStore(reg)
        p = store.create_process(display_name="A line", dataset="synthetic", at=_AT)  # 登錄只收已知資料集名；評分時 build 已被換掉
        m = demo.build_and_save_model("custom", models_dir=md, created_at="t", golden=(0, 200), window=_W,
                                      product="line")
        store.record_build(p["id"], path=os.path.basename(m["bundle_path"]), dataset="custom",
                           golden_range=[0, 200], fingerprint_hi=m["fingerprint_hi"], acceptance=None, by="t", at=_AT)
    ov = demo.assets_overview(reg, md)
    assert len(ov["assets"]) == 1
    return ov, ov["assets"][0]


def _lamp(a):
    return tuple(a.get(k) for k in _LAMP)


def _without_feature(tmp_path, monkeypatch, frame, rows):
    """「沒有本功能時」的燈號：把接線拿掉（helper 換成什麼都不做）再算一次。"""
    with monkeypatch.context() as mp:
        mp.setattr(demo, "_reentry_watch_safe", lambda *a, **k: None)
        return _overview(tmp_path, mp, frame, rows)[1]


def test_tr23a_watch_shows_until_two_complete_windows_and_never_changes_the_lamp(tmp_path, monkeypatch):
    """T-R23a WHY：0 個完整時段 → 提示且寫明「燈號仍是換線前（時間）的結果」；1 個 → 「已有 1 個完整時段，至少 2 段
    才能判定」（這時燈號窗已經是回來後那一段，不能再說是換線前）；2 個 → 提示消失。三種情況燈號逐位與沒有本功能時相同。"""
    f = _change_frame()
    seen = {}
    for rows, n_win in ((429, 0), (459, 1), (489, None)):
        ov, a = _overview(tmp_path, monkeypatch, f, rows)
        base = _without_feature(tmp_path, monkeypatch, f, rows)
        assert _lamp(a) == _lamp(base), rows  # 燈號口徑一個字不改
        assert "reentry_watch" in a and a.get("reentry_watch_error") is None
        home = str(wb.overview(ov))
        seen[rows] = (a, home)
        if n_win is None:
            assert a["reentry_watch"] is None and "回來觀察中" not in home
            continue
        w = a["reentry_watch"]
        assert (w["n_windows"], w["m"], w["causes"], w["prev_products"]) == (n_win, 2, ["product_change"], ["B"])
        assert w["text"].startswith("換線回來觀察中：由 B 換回 A") and w["text"] in home
    a0, _ = seen[429]
    # 前置：換線前的燈號是持續告警（00:00 起每 3 分鐘一筆，第 299 列＝14:57），不是灰燈
    assert a0["status"] == "alarm" and str(a0["evidence_time"]).endswith("14:57:00")
    assert "還沒有完整時段" in a0["reentry_watch"]["text"]
    assert "燈號仍是換線前（01/01 14:57）的結果" in a0["reentry_watch"]["text"]
    assert "資料未標時區" in a0["reentry_watch"]["text"]  # 沒有時區的資料照原樣寫、不猜（同列 shown_time 的規則）
    a1, _ = seen[459]
    assert a1["status"] == "healthy"  # 前置：燈號窗已經是回來後的第一個完整時段（計數歸零，不是換線前的紅燈）
    assert "已有 1 個完整時段，至少 2 段才能判定" in a1["reentry_watch"]["text"]
    assert "燈號仍是換線前" not in a1["reentry_watch"]["text"]


def test_tr23a_stop_only_reentry_uses_the_stop_sentence(tmp_path, monkeypatch):
    """T-R23a（addendum 第 5 點）WHY：只因停機回來（同一產品、資料中斷達到停機門檻；Q-R2）不能寫成「由 B 換回 A」；
    要寫中斷多久、依哪個門檻判斷，燈號是停機前的結果。"""
    f = _stop_frame()
    ov, a = _overview(tmp_path, monkeypatch, f, 329)
    assert _lamp(a) == _lamp(_without_feature(tmp_path, monkeypatch, f, 329))
    assert a["status"] == "alarm"  # 前置
    w = a["reentry_watch"]
    assert (w["causes"], w["prev_products"], w["n_windows"]) == (["stop"], [], 0)
    text = w["text"]
    assert text.startswith("停機後回來觀察中：資料中斷 1 小時（全系統預設停機門檻 30 分鐘）")
    assert "燈號仍是停機前（01/01 14:57）的結果" in text and "換回" not in text
    assert text in str(wb.overview(ov))


def test_tr23a_watch_failure_keeps_the_lamp_and_says_so(tmp_path, monkeypatch):
    """T-R23a WHY（第二輪 R2-M3）：``_score_current`` 外層 try 會把任何例外吞成「資料不可得」；提示若沒有自己接住
    例外，一條有紅燈的線會變灰。提示算不出來時只少這行字（並說明暫時無法計算），燈號逐位不變。"""
    f = _change_frame()
    base = _without_feature(tmp_path, monkeypatch, f, 429)
    assert base["status"] == "alarm"  # 前置：有燈號可以被弄壞

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(reentry, "watch", boom)
    ov, a = _overview(tmp_path, monkeypatch, f, 429)
    assert _lamp(a) == _lamp(base)
    assert a.get("reentry_watch") is None and "boom" in a["reentry_watch_error"]
    home = str(wb.overview(ov))
    assert "換線回來觀察提示暫時無法計算" in home and "回來觀察中：" not in home


def test_tr23a_watch_times_follow_shown_time_like_the_same_row(tmp_path, monkeypatch):
    """T-R23a（C1 驗證者 blocking）WHY：自家資料線（工作區資料版本建模，P1-7）的時間存成 UTC。同一列「資料末窗」用
    ``workbench.shown_time`` 換成台灣時間；觀察提示若照存檔的 UTC 寫，同一個燈號窗會出現兩個差 8 小時的時間——正是
    P0 收尾 shown_time 規則要防的「看錯 8 小時」。提示裡的回來時間與燈號時間要換成台灣時間並標明，與同列一致。"""
    f = _change_frame()
    # 把 _frame 的時間當台灣當地時間，存成 UTC（與 data_workspace.snapshot_frame 的 pd.to_datetime(..., utc=True) 相同）
    f["timestamp"] = pd.to_datetime(f["timestamp"]).dt.tz_localize("Asia/Taipei").dt.tz_convert("UTC")
    ov, a = _overview(tmp_path, monkeypatch, f, 429)
    assert a["status"] == "alarm" and str(a["evidence_time"]).endswith("06:57:00+00:00")  # 前置：存的是 UTC
    shown = wb.shown_time(a["evidence_time"])
    assert shown == "2026-01-01 14:57（台灣時間）"  # 前置：同列「資料末窗」顯示的時間
    text = a["reentry_watch"]["text"]
    assert f"燈號仍是換線前（01/01 {shown[11:16]}）的結果" in text
    assert "（01/01 20:00 起）" in text and "台灣時間" in text  # 回來時間＝台灣 20:00（不是 UTC 12:00）
    assert "06:57" not in text and "12:00" not in text and "資料未標時區" not in text
    home = str(wb.overview(ov))
    assert text in home and shown in home
