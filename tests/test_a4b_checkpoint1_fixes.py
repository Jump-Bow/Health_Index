"""A4b 檢查點 1 補修（docs/handoff/checkpoints/A4_result.md §5；規格 docs/handoff/specs/A4b.md）——WHY 測試（Rule 9）。

WHY 總述：檢查點 1 走查照預設操作時撞到、或看了會誤會的幾件事——
- N1：最前面一段連續正常資料很長（實測 7.5 萬、10 萬列）時，第②關照預設的自動建議只出現一串英文記憶體錯誤，
  沒說改用「自選連續區間」——照預設卡住；
- N5：沒有示範資料時，精靈第①關開頭先閃出 TEP「無法載入資料集…請下載」紅字，試用者可能照著去下載；
- N6：「用所選模型檢查」大檔要算 2～4 分鐘，期間畫面還留著上一次的「檢查未完成」，看起來像失敗、會重按；
- N7：驗收卡直接列出 24 行英文程式警告；
- N8：自動建議算不出來時，同一畫面另有綠字「系統已提出平穩候選段」；
- N15：改了機台等欄位後「已核對…」勾選被清掉，錯誤訊息卻只說「請填姓名與依據」。
偵測器數學、自動選段的算法與結果都不改（Rule 5；使用者 H7 暫定「先不改」）：只改失敗時的說法、預設值與計算中的畫面。
"""
from types import SimpleNamespace

import numpy as np
import pytest

from frontend import workbench as wb
from health_index.adapters import dataframe as _df
from health_index.deploy import demo
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.assets import AssetStore
from test_tf2_first_import_and_build import _OPTS, _steady_own, _text
from test_workspace_datasets import FEATURES, W, _wizard

# 檢查點 1 S22（75,581 列）畫面上的原文
_OOM = "Unable to allocate 21.3 GiB for an array with shape (2856205990,) and data type float64"


def _raise(exc):
    def change_points(X, config=None):
        raise exc
    return change_points


def _walk(node):
    if isinstance(node, (list, tuple)):
        for k in node:
            yield from _walk(k)
        return
    if node is None or isinstance(node, (str, int, float)):
        return
    yield node
    yield from _walk(getattr(node, "children", None))


def _by_id(node, cid):
    return next(n for n in _walk(node) if getattr(n, "id", None) == cid)


def test_ta4b_1_auto_suggestion_that_runs_out_of_memory_says_why_and_points_to_a_manual_range(tmp_path, monkeypatch):
    """T-A4b-1 WHY（N1）：檢查點 1 用 7.5 萬列、10 萬列的檔照預設進第②關，自動建議的變點計算要兩兩配對（記憶體約
    20×筆數² 位元組），畫面只剩「無法自動建議：Unable to allocate 21.3 GiB…」——看不懂、也沒說改用「自選連續區間」，
    只有知道答案的人繞得過去。要：主畫面白話說明＋指路（與 TF-2「結果不可信」黃框同一句指路），英文原文只放「系統訊息」
    小字給回報用；建模、試算按下去也是同一段白話（三條路都經 auto_golden）；記憶體以外的計算失敗同樣白話，但不說成記憶體。
    讀數那一句不再是綠字、不和「系統已提出平穩候選段」互相矛盾（N8）。
    不改結果（H7 先不改）：算得出來時選段一筆不變、不出現新黃框；6 萬筆的長段在記憶體夠大的電腦上也照舊整段送進變點
    計算——H7b（使用者 2026-10-16）起只依這台電腦的實體記憶體事先估算（另見 test_h7b_memory_estimate.py），依列數的
    固定門檻在 600 筆的資料上永遠不會觸發，所以要用長段、假的大記憶體鎖。用 monkeypatch 讓變點計算拋 MemoryError 重現，
    不真的吃掉記憶體；_auto_select_golden 與其他程式都是原本的。"""
    o = _steady_own(tmp_path, monkeypatch)
    ui = _wizard(o, monkeypatch)
    monkeypatch.setattr(_df, "detect_change_points", _raise(MemoryError(_OOM)))
    pv = demo.dataset_preview(o["name"])
    for mode in ("auto", "auto_long"):
        out = ui._golden_preview(mode, [0, 600], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1]
        text = _text(out)
        main, _sep, sysmsg = text.partition("系統訊息（回報問題時可附上）：")
        assert "Unable to allocate" not in main, text  # 主畫面不出現英文
        assert wb.AUTO_FAILED_TITLE in main and "自選連續區間" in main and "600 筆" in main, text
        assert sysmsg.startswith(_OOM), text  # 原文留給回報（試用指南第 8 章）
        hint = next(n for n in _walk(out) if getattr(n, "children", None) == "目前沒有自動建議的段（原因見下方）")
        assert hint.style["color"] == "#946200"  # N8：讀數不是綠字
    with pytest.raises(wsd.AutoSuggestFailed) as info:
        wsd.auto_golden(o["name"], "stable", window=W)
    err = info.value
    assert isinstance(err, ValueError) and err.memory is True and err.rows == 600 and err.detail == _OOM
    assert "Unable" not in str(err) and "記憶體" in str(err) and str(err).endswith(wsd.MANUAL_RANGE_HINT)
    assert wb.AUTO_UNTRUSTED_TEXT.endswith(wsd.MANUAL_RANGE_HINT)  # 兩個黃框同一句指路
    # 記憶體以外的計算失敗：同樣白話＋指路，但不說成記憶體
    monkeypatch.setattr(_df, "detect_change_points", _raise(RuntimeError("boom")))
    with pytest.raises(wsd.AutoSuggestFailed) as info:
        wsd.auto_golden(o["name"], "stable", window=W)
    assert info.value.memory is False and info.value.detail == "boom"
    assert "計算時出錯" in str(info.value) and "記憶體" not in str(info.value)
    # 建模與試算按下去：同一段白話（畫面寫的是例外文字）
    monkeypatch.setattr(_df, "detect_change_points", _raise(MemoryError(_OOM)))
    args = (1, {"mode": "new"}, "A 線", o["name"], "auto", [0, 600], W, [], [], None)
    built = str(ui._build(*args, 240, "李工程師", "每小時一筆", ["stable", "qualified"], "王小明", "9 月品質月報")[1])
    assert "建模失敗" in built and "自選連續區間" in built and "Unable" not in built, built
    assert AssetStore(o["reg"]).list_processes(include_deleted=True) == []  # 沒留下空產線
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="btn-fwer-preview"))
    tried = str(ui._fwer_try(1, o["name"], "auto", W, FEATURES, _OPTS, None, {"mode": "new"}, None, 240, 0))
    assert "試算無法完成" in tried and "自選連續區間" in tried and "Unable" not in tried, tried
    # 反向（不改結果）：算得出來時選段一筆不變，也不出現新黃框
    monkeypatch.setattr(_df, "detect_change_points", lambda X, config=None: [300])
    assert np.flatnonzero(wsd.auto_golden(o["name"], "stable", window=W)).tolist() == list(range(300))
    text = _text(ui._golden_preview("auto", [0, 600], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1])
    assert "共 300 筆" in text and wb.AUTO_FAILED_TITLE not in text, text
    # 反向（記憶體夠大時不預判）：假的 2 TiB 記憶體上（H7b 的估算算得動），6 萬筆的乾淨段（20×筆數² 約 72 GB）照舊整段
    # 送進變點計算、結果照變點切——依列數的預判會紅
    monkeypatch.setattr(wsd, "_physical_memory_bytes", lambda: 2 ** 41)
    seen = []

    def half(X, config=None):
        seen.append(len(X))
        return [len(X) // 2]
    big = _steady_own(tmp_path, monkeypatch, n=60_000, sub="big")
    monkeypatch.setattr(_df, "detect_change_points", half)
    assert np.flatnonzero(wsd.auto_golden(big["name"], "stable", window=W)).tolist() == list(range(30_000))
    assert seen == [60_000]


def test_ta4b_2_wizard_does_not_preload_demo_data_that_is_not_there(monkeypatch):
    """T-A4b-2 WHY（N5，TF-2 (d) 殘留）：試用包沒有示範資料，但第①關的資料下拉一開程式就預選 tep_tp，_on_dataset 去讀
    TEP、寫出紅字「無法載入資料集：TEP 資料未就緒…請下載」；進精靈後 2～3 秒才被改成自家資料。試用者可能被嚇到或照著
    去下載。沒有示範資料時不預選；有示範資料時照舊預選 tep_tp（示範流程不變）。"""
    from frontend import demo_app as ui
    monkeypatch.setattr(demo, "demo_data_ready", lambda: False)
    assert _by_id(ui._wizard_view(), "dataset").value is None
    first = _text(ui._on_dataset(None, [{"label": "TEP", "value": "tep_tp"}])[0])
    assert "無法載入資料集" not in first and "請在上方下拉選單選擇" in first, first
    monkeypatch.setattr(demo, "demo_data_ready", lambda: True)
    assert _by_id(ui._wizard_view(), "dataset").value == "tep_tp"


def test_ta4b_3_auto_mode_text_does_not_claim_a_suggestion_exists():
    """T-A4b-3 WHY（N8）：選自動建議時固定顯示綠字「系統已提出平穩候選段」，自動建議算不出來（N1）或找不到段時同一畫面
    互相矛盾。這一句改成不論有沒有結果都成立的說明（結果與原因寫在下方讀數），不用表示成功的綠色。"""
    from frontend import demo_app as ui
    first = _by_id(ui._wizard_view(), "gm-auto").children[0]
    assert "系統已提出" not in first.children and "核對操作與品質紀錄" in first.children, first.children
    assert first.style.get("color") != ui._OK


def test_ta4b_4_model_check_hides_the_old_message_and_says_it_is_computing():
    """T-A4b-4 WHY（N6）：「用所選模型檢查」大檔要 2～4 分鐘（檢查點 1 實測 114～216 秒），期間畫面還留著上一次的
    「檢查未完成」，試用者以為失敗、重按。照 UI-G1 計算中鎖定的寫法（callback 的 running）：算的時候藏起舊訊息、在按鈕
    下方寫「正在檢查…約 2～4 分鐘」、停用這個工具的整組欄位與按鈕和上方的資料版本選單；算完照舊顯示新結果。超過 1 分鐘
    的計算照 G1 §1.1（使用者選擇 #3）不鎖整頁：頂端計算中提示寫出實測時間（附出處）與「可以先到其他頁」。"""
    from frontend import data_workspace as fdw
    from frontend import demo_app as ui
    [c] = [c for c in ui.app._callback_list if "dm-eval-message.children" in c["output"]]
    on, off = c["running"]["running"], c["running"]["runningOff"]
    assert on["ui-busy-data_check.data"] is True  # 既有：頂端提示（同一個擁有者，T-K1）
    assert on["dm-eval-message.style"] == {"display": "none"} and off["dm-eval-message.style"] == {}
    assert on["dm-eval-busy.style"] == {"display": "block"} and off["dm-eval-busy.style"] == {"display": "none"}
    assert on["dm-eval-fields.disabled"] is True and off["dm-eval-fields.disabled"] is False
    assert on["dm-eval-fields.className"] == "dm-fieldset pg-tool-busy" and off["dm-eval-fields.className"] == "dm-fieldset"
    assert on["dm-snapshot.disabled"] is True and off["dm-snapshot.disabled"] is False  # 算到一半不能換資料版本
    busy = _by_id(ui.app.layout, "dm-eval-busy")
    assert busy.style == {"display": "none"} and busy.children == fdw.EVAL_BUSY_TEXT and "2～4 分鐘" in busy.children
    assert "2～4 分鐘" in wb.BUSY_LABELS["data_check"][1] and wb.BUSY_LABELS["data_check"][2] is False  # 不鎖整頁（D9）


def test_ta4b_5_acceptance_card_folds_library_warnings_into_technical_details():
    """T-A4b-5 WHY（N7）：驗收卡把計算套件的英文警告（例如 24 行「Determinant has increased; this should not happen…」）
    直接列在主畫面，看起來像出錯、又看不懂。不含中文的警告收進「技術細節」（原文保留，回報時可附上）；系統自己寫的
    中文提醒（例如段外無法評分）照舊在主畫面。"""
    from test_acceptance_outside import NOW, _acc
    acc, _bundle = _acc("synthetic", golden=(0, 300))
    eng = ["Determinant has increased; this should not happen: log(det) > log(previous_det) (-1.234 > -1.240). "
           "You may want to try with a higher value of support_fraction (current value: 0.502).",
           "Determinant has increased; this should not happen: log(det) > log(previous_det) (-2.000 > -2.010). "
           "You may want to try with a higher value of support_fraction (current value: 0.502)."]
    zh = "基準段外 1 段無法評分（資料有缺），已排除。"
    card = wb.acceptance_card({**acc, "warnings": [*eng, zh]}, NOW)
    full = _text(card)
    [details] = [n for n in _walk(card) if type(n).__name__ == "Details" and "Determinant" in _text(n)]
    inside = _text(details)
    assert full.count("Determinant") == inside.count("Determinant") == 2, full  # 主畫面沒有英文警告
    assert details.children[0].children == "技術細節" and "計算套件的英文警告 2 則" in inside, inside
    assert zh in full and zh not in inside  # 中文提醒照舊在主畫面
    assert "計算套件的英文警告" not in _text(wb.acceptance_card({**acc, "warnings": [zh]}, NOW))  # 沒有就不寫


def test_ta4b_6_unchecked_confirmation_says_to_tick_it_again(tmp_path, monkeypatch):
    """T-A4b-6 WHY（N15）：「用原模型檢查」改了機台、產品、參數對應、單位、取樣間隔、視窗起算時間，或換了模型／資料
    版本，「已核對…」勾選會被清掉（reset_confirmation、model_mapping，刻意的）；按下去的錯誤卻只說「請填姓名與依據…」，
    姓名、依據明明都填了，試用者找不到哪裡錯。沒勾時要直接說「請勾選…」並說明改過欄位要重新勾；姓名或依據也沒填時一起講。
    沒勾就不送出：不呼叫後端（不載入模型、不寫「running」工作紀錄、不建報告）——只比報告數分不出改前改後（舊程式後端
    也拒絕、也不建報告），所以用 spy 鎖「沒有送出」。"""
    from frontend import data_workspace as fdw
    from health_index.deploy.data_workspace import DataWorkspace
    from test_ui_next_step_g4 import _evaluated
    calls, workspace, _sid, _done = _evaluated(tmp_path)
    before = len(workspace.reports())
    orig, sent = DataWorkspace.evaluate, []

    def spy(self, *args, **kwargs):
        sent.append(args[:1])
        return orig(self, *args, **kwargs)
    monkeypatch.setattr(DataWorkspace, "evaluate", spy)
    msg = _text(calls["evaluate"](2, *calls["_eval_args"], "engineer", "fixture contract", [])[0])
    assert "請勾選「已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點」" in msg, msg
    assert "重新勾選" in msg and "請填姓名與依據" not in msg, msg
    msg = _text(calls["evaluate"](3, *calls["_eval_args"], "", "fixture contract", None)[0])
    assert "請填核對人姓名／工號與核對依據，並勾選" in msg and "重新勾選" in msg, msg
    assert sent == [] and len(workspace.reports()) == before  # 沒勾就不送出（修訂時實跑：未改的程式送出 1 次）
    assert fdw.CONFIRM_LABEL == "已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點"  # 勾選框原文不變
