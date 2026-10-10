"""P1-6 批次 A2：換線回來的那一段——畫面、CSV、移除 region 的 WHY 測試（Rule 9）。

WHY：A1 已經能算出「換線（或停機、維修）之後回來的那一段」與判定，但使用者看的是產線明細、異常證據與匯出的 CSV。
舊畫面與 CSV 帶的是 ``region``——照**標準答案與產品代號**貼的「黃金基準／乾淨回歸／殘留飄移」（鋼廠沒換過線也標了
351 窗「乾淨回歸」），結果頁用它上色，等於把答案畫給使用者看（報告 A3-A2）。A2 改成：

- 點的顏色只看告警結果（未超標／單次超標／持續告警／無法判讀），兩頁同一個 ``point_colors``；
- 回歸段起點畫一條實線並標「由 B 換回 A 17:00」，只有回來後前 2 個時段畫淡灰底；門檻 slider 重畫不消失；
- 產線明細與異常證據共用 ``reentry_block``：統計列、逐筆表格（根據幾個時段、少於 5 段橘字）、依模型證據的提醒；
- CSV 用 ``segment, reentry, reentry_zh`` 取代 ``region``，文字直接讀 point（只寫一處）；
- 原始碼不再出現照產品代號貼的 ``"clean_reentry"``。

這些測試在下列任一情況回來時必須失敗：畫面或 CSV 又帶標準答案；沒有判定資料卻寫「共 0 次」；只因停機以外的
時段不夠段被收合；起點線與虛線疊兩條或 slider 重畫後消失；提醒在條件不成立時出現或成立時不出現。

設計：scratchpad p1/reentry/design_final3.md §4.2–§4.5、§6、§8、§9 批次 A2；addendum_main.md（優先）。
"""
import csv
import io
import os
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from dash import html

from health_index.adapters import registry
from health_index.deploy import demo, reentry
from test_reentry import _acc, _claims_clean, _frame, _pts, _run_rows  # 同一組造資料工具（A1）

_AT = "2026-07-06T10:00:00+08:00"
_T0 = pd.Timestamp("2026-01-03 06:00")
_ROOT = Path(__file__).resolve().parents[1]


def _text(component) -> str:
    """元件裡所有文字（不含屬性）。"""
    if component is None:
        return ""
    if isinstance(component, (str, int, float)):
        return str(component)
    if isinstance(component, (list, tuple)):
        return "".join(_text(c) for c in component)
    return _text(getattr(component, "children", None))


def _find(component, kind) -> list:
    out = []
    if isinstance(component, (list, tuple)):
        for c in component:
            out += _find(c, kind)
        return out
    if isinstance(component, kind):
        out.append(component)
    children = getattr(component, "children", None)
    if children is not None and not isinstance(children, (str, int, float)):
        out += _find(children, kind)
    return out


def _rows(block) -> list:
    tables = _find(block, html.Table)
    if not tables:
        return []
    assert len(tables) == 1
    return [tr for tr in _find(tables[0], html.Tr) if not _find(tr, html.Th)]


def _mk(pattern, ev, i=0, *, causes=("product_change",), **kw):
    """一個回歸段（與 ``reentry.reentries`` 同格式；判定與文字一律由 reentry 產生，不在測試手寫）。"""
    t0 = _T0 + pd.Timedelta(hours=6 * i)
    pts = _pts(pattern, ts0=t0)
    it = dict(reentry.judge(pts, k=2), k=2, segment=i, start_row=i * 100, end_row=i * 100 + 10 * len(pattern),
              start_ts=str(t0), first_window_ts=pts[0]["ts"] if pts else None,
              unscored_minutes=0.0 if pts else None, causes=list(causes),
              prev_products=["B"] if "product_change" in causes else [], product="A", prev_product="B",
              gap_minutes=180.0 if "stop" in causes else 3.0, prev_alarm=False, open=False, at_data_end=False,
              data_end_ts=None, stop_gap_minutes=240.0, stop_gap_source="line")
    it.update(kw)
    it["grade"] = reentry.grade(it, ev)
    it["label_short"] = reentry.verdict_text(it, ev, short=True)
    it["label"] = reentry.verdict_text(it, ev)
    return it


def _tl(items, ev, **kw):
    return {"reentries": items, "reentry_unavailable": None, "reentry_evidence": ev, "window": 60,
            "persistence_k": 2, "points": [], **kw}


def _block(items, ev, **kw):
    from frontend import workbench as wb
    tl_kw = {k: kw.pop(k) for k in list(kw) if k in ("reentry_unavailable",)}
    return wb.reentry_block(_tl(items, ev, **tl_kw), **kw)


# ---------------------------------------------------------------- 產線（synthetic，經使用者流程建模並啟用）

@pytest.fixture(scope="module")
def line(tmp_path_factory):
    d = tmp_path_factory.mktemp("line")
    reg, md, inc, ws = str(d / "registry.json"), str(d), str(d / "inc.json"), d / "ws"
    ws.mkdir()
    p = demo.create_process(reg, display_name="合成線", dataset="synthetic", at=_AT)
    r = demo.build_model_for_process(reg, md, p["id"], golden=(0, 300), window=60, at=_AT)
    demo.activate_model_for_process(reg, md, str(ws), r["model"]["id"], by="王工", at=_AT)
    rec = next(m for m in demo.model_history(reg, p["id"])["models"] if m["id"] == r["model"]["id"])
    return SimpleNamespace(reg=reg, md=md, inc=inc, ws=str(ws), pid=p["id"], rec=rec,
                           bundle_path=os.path.join(md, rec["path"]))


def test_tr14_line_detail_marks_reentries_without_truth_labels(line):
    """T-R14 WHY：產線明細是使用者最常看的畫面，要標出換線回來的段落與判定（同一個模型紀錄的驗收證據、與直接算的
    時間線逐筆相同）；不得出現英文代碼或真值標籤（「黃金基準」「clean_reentry」）；回歸段起點那個 x 只畫一條實線
    （取代 P0-8 的段落虛線，帶「由 B 換回 A」標註），淡灰底只蓋回歸期的窗，trace 長度不變（下鑽 index 不錯位）。"""
    from frontend import fleet as flt
    d = flt.line_detail_data(line.reg, line.md, line.inc, line.pid, window=60)
    rt = d["realtime"]
    tl = demo.score_timeline(line.bundle_path, "synthetic", window=None, stop_gap_minutes=30,
                             stop_gap_source=rt["stop_gap_source"],
                             acceptance=line.rec.get("acceptance"), activation_mode=line.rec.get("activation_mode"))
    assert tl["reentries"], "前置：synthetic 有兩個換產品回來的段"
    assert rt["reentries"] == tl["reentries"] and rt["reentry_evidence"] == tl["reentry_evidence"]
    assert rt["reentry_unavailable"] is None
    text = _text(flt.detail_panel(d))
    assert "換線回來的那一段" in text
    assert all(it["label_short"] in text for it in rt["reentries"])
    assert "clean_reentry" not in str(flt.detail_panel(d)) and "黃金基準" not in text
    fig = flt.realtime_figure(rt)
    pts = rt["points"]
    assert len(fig.data[0].x) == len(pts)
    starts = [i for i, p in enumerate(pts) if p.get("reentry_mark") == "start"]
    assert len(starts) == len(tl["reentries"]) == 2
    lines = [s for s in fig.layout.shapes if s.type == "line"]
    for i in starts:
        at = [s for s in lines if abs(s.x0 - (i + 0.5)) < 1e-9]
        assert len(at) == 1 and at[0].line.dash in (None, "solid"), (i, at)
        assert any(a.text == pts[i]["reentry_mark_text"] and abs(a.x - (i + 0.5)) < 1e-9
                   for a in fig.layout.annotations)
        assert "換回" in pts[i]["reentry_mark_text"]
    period = {i for i, p in enumerate(pts) if p.get("reentry_mark") in ("start", "period")}
    covered = {i for i in range(len(pts)) for s in fig.layout.shapes
               if s.type == "rect" and s.x0 < i + 1 < s.x1}
    assert period and covered == period
    # 其他換段處（沒有回歸段起點）仍是 P0-8 虛線
    breaks = [i for i in range(1, len(pts)) if pts[i - 1].get("segment") != pts[i].get("segment")]
    for i in breaks:
        if i not in starts:
            assert [s.line.dash for s in lines if abs(s.x0 - (i + 0.5)) < 1e-9] == ["dot"]
    # hover：回歸段的窗寫判定短標籤，其他窗不寫
    custom = list(fig.data[0].customdata)
    for c, p in zip(custom, pts):
        assert (p["reentry_zh"] in c[0]) if p.get("reentry_zh") else c[0] == ""


def test_tr15_evidence_page_colors_marks_and_slider(line, monkeypatch):
    """T-R15 WHY（報告 A3-A2：結果頁不用標準答案上色）：點的顏色只由告警結果決定，與產線明細同一個 ``point_colors``
    （把真值換掉顏色不變；把告警翻掉顏色會變）；圖例不再說「資料情境標記」；頁面有「換線回來的那一段」；門檻 slider
    只拿 tl-store 的點重畫時，起點直線與回歸期底色要留著（只靠 point 自己的欄位，第二輪 R2-M4）。"""
    from frontend import demo_app as ui, workbench as wb
    tl = demo.score_timeline(line.bundle_path, "synthetic", stop_gap_minutes=30)
    pts = tl["points"]
    fig = ui._timeline_fig(pts, 0.6)
    assert list(fig.data[0].marker.color) == wb.point_colors(pts)
    truthy = [dict(p, region="golden", golden=True, drift=False) for p in pts]
    assert wb.point_colors(truthy) == wb.point_colors(pts)
    flipped = [dict(p, persisted_alarm=not p["persisted_alarm"]) for p in pts]
    assert wb.point_colors(flipped) != wb.point_colors(pts)  # 前置：顏色真的跟著告警走
    legend = _text(ui._LEGEND)
    assert "資料情境標記" not in legend and "換線回來的起點" in legend

    def marks(f):
        starts = [s.x0 for s in f.layout.shapes if s.type == "line" and s.x0 == s.x1]
        rects = [(s.x0, s.x1) for s in f.layout.shapes if s.type == "rect"]
        notes = [a.text for a in f.layout.annotations]
        return starts, rects, notes
    want = [p["ts"] for p in pts if p.get("reentry_mark") == "start"]
    starts, rects, notes = marks(fig)
    assert want and set(want) <= set(starts) and len(rects) == len(want)
    assert all(p["reentry_mark_text"] in notes for p in pts if p.get("reentry_mark") == "start")
    redrawn, readout = ui._recolor(.6, pts)
    assert marks(redrawn) == marks(fig) and "門檻" in readout
    # 頁面（_run）放 reentry_block
    for k, v in (("_MODELS_DIR", line.md), ("_REGISTRY", line.reg), ("_INCIDENTS", line.inc), ("_DATA_DIR", line.ws)):
        monkeypatch.setattr(ui, k, v)
    bundle = {"bundle_path": line.bundle_path, "dataset": "synthetic", "process_id": line.pid,
              "display_name": "合成線", "model_id": line.rec["id"]}
    status = ui._run("results", bundle, "synthetic", 60)[0]
    page = _text(status)
    assert "換線回來的那一段" in page and "共 2 次換線回來" in page


def test_tr16_csv_columns_come_from_points(line, monkeypatch):
    """T-R16 WHY：匯出檔不能帶標準答案標籤（region），也不能在沒有證據時說乾淨；CSV 的 reentry_zh 直接讀 point
    （與畫面同一份文字，只寫一處）。匯出說明要寫清楚三個新欄位與「乾淨回來了」的口徑（§8.5）。"""
    tl = demo.score_timeline(line.bundle_path, "synthetic", stop_gap_minutes=30)  # 不傳 acceptance＝未驗證
    text = demo.timeline_to_csv(tl["all_points"])
    header = text.splitlines()[0]
    assert header.startswith("ts,start,end,segment,reentry,reentry_zh,health_index,")
    assert "region" not in header.split(",")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert any(r["reentry"] == "clean" for r in rows), "前置：至少一列判 clean"
    assert not any(_claims_clean(r["reentry_zh"]) for r in rows)
    assert len(rows) == len(tl["all_points"])
    for r, p in zip(rows, tl["all_points"]):
        assert r["reentry_zh"] == (p["reentry_zh"] or "") and r["reentry"] == (p["reentry"] or "")
        assert r["segment"] == str(p["segment"])
    assert demo.timeline_to_csv([{"ts": "t", "start": 0, "end": 1}]).splitlines()[1].startswith("t,0,1,,,,")
    from frontend import demo_app as ui
    for k, v in (("_MODELS_DIR", line.md), ("_REGISTRY", line.reg), ("_INCIDENTS", line.inc), ("_DATA_DIR", line.ws)):
        monkeypatch.setattr(ui, k, v)
    bundle = {"bundle_path": line.bundle_path, "dataset": "synthetic", "process_id": line.pid, "model_id": line.rec["id"]}
    data, msg = ui._dl_timeline(1, bundle)
    assert data["content"].splitlines()[0].startswith("ts,start,end,segment,reentry,reentry_zh,")
    note = _text(msg)
    assert "segment 欄是段號" in note and "reentry 欄" in note and "95% 信心下限" in note


def test_tr17_no_product_code_rule_left_in_source(line):
    """T-R17 WHY：防止「照產品代號貼乾淨回歸」的規則長回來（不誤中驗收揭露的 includes_clean_reentry）；
    時間線輸出不再有 region 鍵。"""
    pat = re.compile(r"['\"]clean_reentry['\"]")
    hits = [str(f) for top in ("src", "frontend") for f in (_ROOT / top).rglob("*.py")
            if pat.search(f.read_text(encoding="utf-8"))]
    assert hits == []
    assert (_ROOT / "src" / "health_index" / "deploy" / "acceptance.py").read_text(encoding="utf-8").count(
        "includes_clean_reentry")  # 前置：掃描式不會把它誤當成舊規則
    tl = demo.score_timeline(line.bundle_path, "synthetic", stop_gap_minutes=30)
    assert tl["all_points"] and not any("region" in p for p in tl["all_points"])


# ---------------------------------------------------------------- T-R18 文字條件（reentry_block 單元）

_EV = {
    "verified_5": reentry.evidence_of(_acc(5, 5)),
    "verified_20": reentry.evidence_of(_acc(20, 20)),
    "verified_1": reentry.evidence_of(_acc(1, 1)),
    "unverified": reentry.evidence_of(_acc(recall_ok=None, scored=None)),
    "legacy": reentry.evidence_of({"available": True, "recall_ok": True, "spc_blind": True, "drift_recall": 1.0}),
    "missed": reentry.evidence_of(_acc(recall_ok=False)),
    "not_hidden": reentry.evidence_of(_acc(spc_blind=False)),
}
_TOP = {"unverified": "沒有用已知偏移驗證過", "legacy": "舊版驗收", "missed": "漏抓已知偏移",
        "not_hidden": "單一儀表就看得出來", "power": "偵測率只能確定在"}


def test_tr18_top_warnings_only_when_their_condition_holds():
    """T-R18 WHY：每種提醒只在條件成立時出現（依驗收失敗項目各寫一句）；偵測率證據有限（最少時段數 > 2）的模型
    頂端寫「至少 M 個時段」，20/20 的模型不寫；加強檢查沒開、誤報偏高、效能未驗證啟用各一句。"""
    expect = {"unverified": "unverified", "legacy": "legacy", "missed": "missed", "not_hidden": "not_hidden",
              "verified_5": "power", "verified_1": "power", "verified_20": None}
    for name, ev in _EV.items():
        text = _text(_block([_mk("XXXXX", ev)], ev))  # residual：表格文字不含證據說明，頂端那句才是唯一來源
        got = [k for k, s in _TOP.items() if s in text]
        assert got == ([expect[name]] if expect[name] else []), (name, got, text)
    five = _text(_block([_mk("XXXXX", _EV["verified_5"])], _EV["verified_5"]))
    # 「至少 L%」無條件捨去（54.9% 不說成 55%；與 reentry._clean_sentence 同一慣例，設計草稿寫 55% 是四捨五入）
    assert "至少 8 個時段" in five and "54% 以上" in five and "5 個時段" in five
    assert "再多時段也不會寫" in _text(_block([_mk("XXXXX", _EV["verified_1"])], _EV["verified_1"]))
    assert "至少 2 個時段" not in _text(_block([_mk("XXXXX", _EV["verified_20"])], _EV["verified_20"]))
    ev = _EV["verified_20"]
    plain = _text(_block([_mk(".....", ev)], ev))
    assert "加強檢查沒有開" not in plain and "誤報有證據偏高" not in plain and "效能未驗證" not in plain
    assert "加強檢查沒有開" in _text(_block([_mk(".....", ev)], ev, fwer_on=False))
    assert "加強檢查沒有開" not in _text(_block([_mk(".....", ev)], ev, fwer_on=None))
    assert "誤報有證據偏高" in _text(_block([_mk(".....", ev)], ev, fpr_high=True))
    from health_index.deploy import activation
    unv = reentry.evidence_of(_acc(), activation_mode=activation.UNVERIFIED_MODE)
    t = _text(_block([_mk(".....", unv)], unv))
    assert _TOP["unverified"] in t and activation.PERFORMANCE_UNVERIFIED in t


def test_tr18_five_clean_grades_and_assumptions():
    """T-R18 WHY（Q-R7）：五種 clean 等級的標籤由 verdict_text 決定；只有驗證過且時段數夠才寫「乾淨回來了」；
    證據不足的那一級與區塊註腳都要寫出三個未驗證的假設（各時段彼此獨立、殘留強度、偵測率只用幾個時段量得）。"""
    cases = [("verified_20", 5, "乾淨回來了"), ("verified_5", 5, "沒看到持續偏移"), ("unverified", 5, "沒看到持續偏移"),
             ("missed", 5, "沒看到持續偏移"), ("not_hidden", 5, "沒看到持續偏移")]
    for name, n, label in cases:
        ev = _EV[name]
        it = _mk("." * n, ev)
        block = _block([it], ev)
        rows = _rows(block)
        assert len(rows) == 1 and label in _text(rows[0]), (name, _text(rows[0]))
        assert _claims_clean(_text(rows[0])) is (label == "乾淨回來了"), name
        foot = _text(block)
        for key in ("彼此獨立", "強度", "幾個時段"):
            assert key in foot, (name, key)
    low = _text(_rows(_block([_mk(".....", _EV["verified_5"])], _EV["verified_5"]))[0])
    for key in ("彼此獨立", "強度", "幾個時段"):
        assert key in low


def test_tr18_no_training_rows_conflict_and_workspace_line(monkeypatch, tmp_path):
    """T-R18 WHY：沒有訓練列的模型不判定、要講原因（不顯示統計列與表格）；停機門檻衝突時整個區塊不顯示（沿用門檻衝突
    的訊息與按鈕）；資料管理套用的線（D6 封存證據）寫灰字說明暫不判定，沒有任何判定字樣。"""
    ev = _EV["verified_20"]
    t = _text(_block([], ev, reentry_unavailable="no_training_rows"))
    assert "沒有記錄訓練資料的位置" in t and "共 " not in t and "次換線回來" not in t
    conflict = _block([], ev, reentry_unavailable="stop_gap_conflict")
    assert _text(conflict) == ""
    assert "這段資料沒有換線回來的段落" in _text(_block([], ev))
    from frontend import fleet as flt, workbench as wb
    report = {"title": "報告", "id": "r", "created_at": "2026-10-01T00:00:00+00:00",
              "results": {"reference": {"points": []}}, "artifacts": {"reference": {"id": "m", "sha256": "x"}},
              "limitations": []}
    view = {"binding": {"revision": 2, "created_at": "2026-10-01T00:00:00+00:00",
                        "approval": {"actor": "王小明", "note": "n"}, "id": "b",
                        "evidence": {"kind": "validation", "id": "r", "role": "reference"}}, "report": report}
    panel = _text(flt.detail_panel({"workspace_view": view, "process_id": "P"}))
    assert wb.REENTRY_WORKSPACE_NOTE in panel and "暫時不判定換線回來的段落" in panel
    for word in ("乾淨回來了", "沒看到持續偏移", "還留著偏移", "無法判定", "次換線回來"):
        assert word not in panel
    from frontend import demo_app as ui
    from health_index.deploy import replay_workspace
    monkeypatch.setattr(ui, "_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(replay_workspace.ReplayWorkspace, "current", lambda self, reg, pid: view)
    page = _text(ui._workspace_result({"process_id": "P"})[0])
    assert wb.REENTRY_WORKSPACE_NOTE in page and "次換線回來" not in page


def test_tr18_low_evidence_orange_boundary_and_end_wording():
    """T-R18 WHY（Q-R1）：可判讀時段少於 5（4 段以下）「根據」後加橘字「時段太少，把握低」，5 段起不加（含 clean_verified）；
    （GAP-9）靜態資料到最後一筆的段寫「截至資料最後一筆」、不寫「可能改判」；`.X` 三種狀態各自的字尾；stream 進行中
    只有 clean、insufficient、帶 recovered 的判定加「可能改判」。文字只由 verdict_text 依 item 的 open／at_data_end 產生。"""
    ev = _EV["verified_20"]
    four, five = _mk("....", ev), _mk(".....", ev)
    assert four["grade"] == five["grade"] == "clean_verified"  # 前置
    row4, row5 = _rows(_block([four], ev))[0], _rows(_block([five], ev))[0]
    assert "時段太少，把握低" in _text(row4) and "時段太少" not in _text(row5)
    amber = [s for s in _find(row4, html.Span) if _text(s).strip("（）") == "時段太少，把握低"]
    assert amber and all("#946200" in str(s.style) for s in amber)  # 橘字
    end = "2026-01-03 23:59:00"
    at_end = _text(_rows(_block([_mk(".....", ev, at_data_end=True, data_end_ts=end)], ev))[0])
    assert "截至資料最後一筆 01/03 23:59" in at_end and "可能改判" not in at_end
    tail = [_text(_rows(_block([_mk(".X", ev, **kw)], ev))[0]) for kw in
            (dict(at_data_end=True, data_end_ts=end), dict(), dict(open=True))]
    assert "資料到此為止" in tail[0] and "這段就結束了" in tail[1]
    assert "待下一段確認" in tail[2] and "結束" not in tail[2]
    live = {p: _text(_rows(_block([_mk(p, ev, open=True)], ev))[0]) for p in (".....", ".X.X.", "XXXXX", "XX...", "..XX")}
    assert "可能改判" in live["....."] and "可能改判" in live[".X.X."] and "可能改判" in live["XX..."]
    assert "可能改判" not in live["XXXXX"] and "可能改判" not in live["..XX"]


def test_tr18_fact_only_wording_and_separate_counts():
    """T-R18 WHY：較晚才確認的文字不給原因（不寫「比較像」「多半不是換線」）；`.X.XX` 不能帶「乾淨」字樣；告警已解除的段
    標籤含「已解除」，統計列另列一格——`XX...`（residual＋recovered）計在「回來時有偏移、告警已解除」，`..XX..`
    （drift_later＋recovered，GAP-8）計在「較晚才確認、告警已解除」，兩者都不併入沒有 recovered 的那一格。
    frequent_singles 那句寫出次數，有驗收量到的正常期比例時一併寫出。"""
    ev = _EV["verified_5"]
    later = _text(_rows(_block([_mk("..XX", ev)], ev))[0])
    assert "較晚才確認" in later and "比較像" not in later and "多半不是換線" not in later
    early = _mk(".X.XX", ev)
    assert "乾淨" not in early["label_short"]
    rec, late_rec = _mk("XX...", ev, 0), _mk("..XX..", ev, 1)
    assert "已解除" in rec["label_short"] and "已解除" in late_rec["label_short"] and "較晚才確認" in late_rec["label_short"]
    stats = _text(_block([rec, late_rec, _mk("XXXXX", ev, 2), early], ev))
    assert "共 4 次換線回來" in stats
    assert "還留著偏移 2" in stats and "回來時有偏移、告警已解除 1" in stats
    assert "較晚才確認偏移 0" in stats and "較晚才確認、告警已解除 1" in stats
    freq = _text(_rows(_block([_mk("..X.X.X.X.X", ev)], ev))[0])
    assert "5 次單次超標" in freq and "11 個時段" in freq and "3/30" in freq


def _tl_from(spec, train_runs, patterns, *, w=10, gap=30.0):
    """手造資料 → 每段的窗（依 patterns：run 索引 → 型態）→ ``reentry.reentries``（含 prev_alarm）。"""
    f = _frame(spec)
    train = sorted(sum((_run_rows(spec, i) for i in train_runs), []))
    scope = demo._timeline_scope(SimpleNamespace(training_rows=train), f, w, gap)
    segs = scope["segments"]
    points = []
    for run, pattern in patterns.items():
        r0 = _run_rows(spec, run)[0]
        for j, p in enumerate(_pts(pattern, w=w)):
            s = r0 + j * w
            points.append(dict(p, start=s, end=s + w, segment=int(segs[s]), ts=str(f["timestamp"].iloc[s])))
    ev = reentry.evidence_of(_acc(20, 20))
    items = reentry.reentries(points, f, segs, k=2, stop_gap_minutes=gap, stop_gap_source="line",
                              training_rows=train, evidence=ev)
    return _tl(items, ev)


def test_tr18c_alarm_already_before_the_switch():
    """T-R18c WHY（§5.4）：換線前那一段結尾的持續告警沒有解除（`XXXU`），回來後仍在 → 寫「換線前做 A 時已經有持續異常…
    不一定是換線造成的」，不建議先查復歸程序；前一段已解除（`XX.`）不寫。多產品模型前一段做的是 C 時寫「做 C 時」。"""
    from frontend import workbench as wb
    aba = [dict(product="A", n=40), dict(product="B", n=10), dict(product="A", n=50)]
    before = _text(wb.reentry_block(_tl_from(aba, [0], {0: "XXXU", 2: "..XXX"})))
    assert "換線前做 A 時已經有持續異常" in before and "不一定是換線造成的" in before and "復歸程序" not in before
    cleared = _text(wb.reentry_block(_tl_from(aba, [0], {0: "XX..", 2: "..XXX"})))
    assert "換線前" not in cleared and "復歸程序" in cleared  # 前置：沒有換線前異常時才建議查復歸程序
    multi = [dict(product="A", n=40), dict(product="C", n=40), dict(product="A", n=50)]
    c = _text(wb.reentry_block(_tl_from(multi, [0, 1], {1: "XXX", 2: "XXXXX"})))
    assert "換線前做 C 時已經有持續異常" in c


def test_tr18d_unscored_start_is_disclosed(tmp_path, monkeypatch):
    """T-R18d WHY：窗格線從資料第 0 列固定切，回來後最前面不足一個時段的列不評分——那正是殘留最明顯的時候，
    沒評到要在表格上講（「未評分」），不能讓人以為回來那一刻就看過了。"""
    import dataclasses
    from frontend import workbench as wb
    original = registry.build

    def cut(name, **kw):
        ds, gt = original("synthetic", seed=1)
        f = ds.frame.iloc[30:].reset_index(drop=True)
        segs = [dataclasses.replace(sg, start=max(0, sg.start - 30), end=sg.end - 30) for sg in gt.segments]
        return (dataclasses.replace(ds, frame=f),
                dataclasses.replace(gt, golden_mask=np.asarray(gt.golden_mask)[30:],
                                    drift_mask=np.asarray(gt.drift_mask)[30:], segments=segs))
    monkeypatch.setattr(demo.registry, "build", cut)
    m = demo.build_and_save_model("synthetic", models_dir=str(tmp_path), created_at="t")
    tl = demo.score_timeline(m["bundle_path"], "synthetic", stop_gap_minutes=30)
    items = tl["reentries"]
    assert items and all(it["unscored_minutes"] > 0 and it["first_window_ts"] > it["start_ts"] for it in items)
    rows = _rows(wb.reentry_block(tl))
    assert len(rows) == len(items) and all("未評分" in _text(r) for r in rows)


def test_tr18e_only_stop_only_short_returns_are_collapsed():
    """T-R18e WHY（Q-R2＋主代理裁定，GAP-4）：只有「原因只有停機」且回來後不到 2 個時段的段收成一行計數；換產品（含
    停機＋換產品）的時段不夠段照常逐筆列，每列寫根據幾個時段與橘字（Q-R1）。表格最多 20 筆（新到舊），超過要提示
    匯出 CSV（UCI 這類大量換產品短段靠這個截斷）。"""
    ev = _EV["verified_20"]
    items = ([_mk(".", ev, i, causes=("stop",)) for i in range(30)]
             + [_mk(".", ev, 30 + i) for i in range(12)]
             + [_mk(".", ev, 42, causes=("product_change", "stop"))]
             + [_mk(".....", ev, 43)])
    block = _block(items, ev)
    rows = _rows(block)
    assert len(rows) == 14
    short = [r for r in rows if "無法判定" in _text(r)]
    assert len(short) == 13 and all("根據 1 個時段" in _text(r) and "時段太少，把握低" in _text(r) for r in short)
    assert "其中 30 次只因停機" in _text(block) and "未逐筆列出" in _text(block)
    assert "共 44 次換線回來" in _text(block) and "無法判定 43" in _text(block)
    many = [_mk(".", ev, i) for i in range(25)] + [_mk(".....", ev, 25)]
    block2 = _block(many, ev)
    assert len(_rows(block2)) == 20 and "另有 6 筆較早的紀錄，請匯出 CSV 查看" in _text(block2)
    assert "乾淨回來了" in _text(_rows(block2)[0])  # 新到舊：最新那筆在最上面
    assert "未逐筆列出" not in _text(block2)


def test_tr18f_missing_fields_are_not_zero():
    """T-R18f WHY（Rule 12）：舊格式、假資料、還沒有判定資料的即時線，不能說成「共 0 次」；既有單一參數呼叫相容；
    point 缺欄位時上色不拋例外。"""
    from frontend import fleet as flt, workbench as wb
    t = _text(wb.reentry_block({"points": [{"health_index": .9}]}))
    assert "沒有換線回來的判定資料" in t and "共 0 次" not in t
    rt = {"points": [dict(health_index=.9, persisted_alarm=False, ts="2026-01-01 00:00:00")], "n_alarms": 0,
          "window": 60, "has_y_mapping": False, "current_health": .9, "current_status": "healthy"}
    view = _text(flt._realtime_view(rt))
    assert "沒有換線回來的判定資料" in view
    assert wb.point_colors([{"health_index": .5}, {"raw_alarm": True}, {"status": "unavailable"}]) == [
        wb.GREEN, wb.AMBER, wb.GRAY]
    fig = flt.realtime_figure({"points": [{"health_index": .5}]})
    assert len(fig.data[0].x) == 1


def test_tr18h_acceptance_wording_no_second_clean_return(line):
    """T-R18h WHY（第二輪 R2-S2）：同一頁不出現兩種「乾淨回來」——驗收區的段外標籤說的是**真值正常**的資料（含換產品
    之後的已確認正常資料），加強檢查說明說的是換線後**真值正常**的時段，都不是畫面上依計算結果的「乾淨回來了」。"""
    from frontend import workbench as wb
    import copy
    acc = copy.deepcopy(line.rec["acceptance"])
    out = acc["groups"]["outside"]
    assert out.get("source") != "unavailable", "前置：這個模型有段外資料"
    out["includes_clean_reentry"] = True
    card = _text(wb.acceptance_card(acc, {"alarm_count": 2, "min_windows": 0}))
    assert "含換產品之後的已確認正常資料" in card and "乾淨回來" not in card
    note = _text(wb.fwer_note({"enabled": True, "reason_code": "iid_fast", "seconds_per_window": 0.1, "max_seconds": 2}))
    assert "換線後真值正常的時段" in note and "乾淨回來" not in note
