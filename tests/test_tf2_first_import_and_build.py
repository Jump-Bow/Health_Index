"""TF-2 第一次匯入與建模不撞牆（docs/handoff/trial_first_plan.md §3.2 第 2 列；規格 docs/handoff/specs/TF-2.md）——WHY 測試（Rule 9）。

WHY 總述：2026-10-14 用模擬資料從匯入走到建模，照預設操作會撞到的牆都在這裡：
- 自動建議只挑了最前面 6 小時（後端其實發了「結果不可信」的警告，畫面沒顯示），建出來的模型啟用不了；
- 選段只看得到「第幾列」，拿操作日誌、品質月報對不起來，也看不出挑到哪個產品；
- 試用包沒有示範資料，精靈第①關卻預設選示範資料；
- 第一次保存就寫「和沒宣告的版本不同」，其實沒有那個版本；檔案超過 10 MB 時畫面完全沒反應；串流寫法的 .xlsx 出現英文錯誤；
- 真實資料夾雜設定值、開關狀態，「訓練參數沒有變異」卻不說是哪一個，取消勾選之後自動建議也照樣找不到段。
偵測器數學不動（Rule 5）：本批只改說法、預設值與自動建議看哪些參數。
"""
import io
import os
import warnings
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from dash import no_update

from frontend import data_workspace as fdw
from frontend import fleet, workbench as wb
from health_index.adapters import dataframe as _df
from health_index.adapters import tep
from health_index.deploy import activation, demo
from health_index.deploy import workspace_datasets as wsd
from health_index.deploy.assets import AssetStore
from health_index.deploy.candidate_workspace import training_problems
from health_index.deploy.data_workspace import MAX_BYTES, DataWorkspace, read_table
from test_workspace_datasets import (FEATURES, W, _build, _line_with_gap, _mapping, _own_with, _values,  # noqa: F401
                                     _wizard, own)

_ROOT = Path(__file__).resolve().parents[1]
assert not os.environ["HEALTH_INDEX_DATA_DIR"].startswith(str(_ROOT / "data"))
assert not os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(str(_ROOT / "data"))
_OPTS = [{"label": c, "value": c} for c in FEATURES]


def _text(node):
    out = []

    def walk(n):
        if n is None:
            return
        if isinstance(n, (str, int, float)):
            out.append(str(n))
            return
        if isinstance(n, (list, tuple)):
            for k in n:
                walk(k)
            return
        walk(getattr(n, "children", None))
    walk(node)
    return "／".join(out)


def _steady_own(tmp_path, monkeypatch, n=600, flat_head=0, sub="3"):
    """一份全程穩態、同一產品、同一生產段、每小時一筆的資料版本（乾淨資料夠長，自動建議會真的去切段挑選）。
    flat_head＞0：PRES 在最前面這幾筆是定值（真實資料常見：某個參數只在開頭不動）。"""
    ws, md = tmp_path / f"ws{sub}", tmp_path / f"models{sub}"
    md.mkdir()
    monkeypatch.setenv("HEALTH_INDEX_DATA_DIR", str(ws))
    z = np.random.default_rng(23).normal(size=(n, 2))
    pres = 3 + z[:, 1]
    pres[:flat_head] = 3.0
    t = pd.date_range("2026-09-01 08:00", periods=n, freq="h")
    frame = pd.DataFrame({"時間": t.strftime("%Y-%m-%d %H:%M:%S"), "FEED": 10 + z[:, 0],
                          "TEMP": 50 + 0.97 * z[:, 0] + 0.25 * z[:, 1], "PRES": pres,
                          "產品": "A", "機台": "L1", "模式": "steady", "批次": "C1"})
    store = DataWorkspace(ws)
    up = store.upload("steady.csv", frame.to_csv(index=False).encode("utf-8"))
    rec = store.create_snapshot(up["id"], _mapping(), title="A 線 穩態")
    return dict(ws=ws, md=md, reg=str(md / "registry.json"), rec=rec, name=wsd.dataset_name(rec["id"], 1))


def test_ttf2_1_auto_suggestion_that_fell_back_says_so_and_points_to_a_manual_range(tmp_path, monkeypatch):
    """T-TF2-1 WHY：試用走查時「自動建議：穩定優先」找不到夠長的平穩段（變點太密），後端退回「最前面 N 筆」並發出
    「結果不可信」的警告，但第②關的讀數只寫「共 360 筆（請對照紀錄確認）」——照預設建下去，驗收擋下、模型啟用不了，
    試用者不知道為什麼、也不知道該怎麼辦。警告要照實顯示（含原文，回報時可附上），並指路到「自選連續區間」。
    兩條路徑都要：資料一載入就算的那次（_golden_preview），以及按「重新自動挑選」存進 auto-runs 的那次（_auto_golden）。
    沒有退化時不得出現（否則每次都喊不可信，試用者會學會忽略它）；最後採用的是整段乾淨資料時也不得出現（後端的警告
    講的是被換掉的那個結果，讀數卻寫整段：自相矛盾，還會把人從好的建議推去手選）。退化是真的走偵測器的退化分支：
    只把變點偵測換成固定很密的變點，_auto_select_golden 與它的警告文字都是原本的程式。換了資料版本，上一份資料按
    「重新自動挑選」存下的結果不得沿用（會在 B 的畫面上顯示 A 的段、期間與黃框）。"""
    o = _steady_own(tmp_path, monkeypatch)
    ui = _wizard(o, monkeypatch)
    dense = lambda X, config=None: list(range(50, len(X), 50))  # noqa: E731
    monkeypatch.setattr(_df, "detect_change_points", dense)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        mask = wsd.auto_golden(o["name"], "stable", window=W)
    assert np.flatnonzero(mask).tolist() == list(range(120)), "前置：退回最前面 120 筆"
    assert any("退回前 120 樣本" in str(c.message) and "結果不可信" in str(c.message) for c in caught)
    pv = demo.dataset_preview(o["name"])
    args = ([0, 600], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)
    text = _text(ui._golden_preview("auto", *args)[1])
    assert "結果不可信" in text and "退回前 120 樣本" in text, text  # 後端原文照實顯示
    assert wb.AUTO_UNTRUSTED_TITLE in text and "自選連續區間" in text and "長度優先" not in text  # T7-10：不拿長度優先當補救
    assert "，列 [0:120]，產品 A" in text, text  # 自動建議也寫出期間與產品（前 10 件第 3 件：看得出挑到哪個產品）
    dense_stored, mode = ui._auto_golden(1, o["name"], "auto", W, FEATURES, _OPTS)
    assert mode == "auto" and "結果不可信" in dense_stored["untrusted"] and dense_stored["runs"] == [[0, 120]]
    text = _text(ui._golden_preview("auto", [0, 600], [], dense_stored, pv, W, FEATURES, _OPTS, {"mode": "new"}, None,
                                    None)[1])
    assert wb.AUTO_UNTRUSTED_TITLE in text, "按「重新自動挑選」之後也要看得到"
    # 反向：變點不密、挑得到夠長的平穩段 → 不喊不可信
    monkeypatch.setattr(_df, "detect_change_points", lambda X, config=None: [300])
    stored, _mode = ui._auto_golden(1, o["name"], "auto", W, FEATURES, _OPTS)
    assert stored["untrusted"] is None and stored["runs"] == [[0, 300]]
    text = _text(ui._golden_preview("auto", *args)[1])
    assert "結果不可信" not in text and wb.AUTO_UNTRUSTED_TITLE not in text
    # 反向：最後採用的是整段乾淨資料 → 不喊。(1) 未偵測到變點（後端回整段並發「未偵測到變點…結果不可信」）
    monkeypatch.setattr(_df, "detect_change_points", lambda X, config=None: [])
    stored, _mode = ui._auto_golden(1, o["name"], "auto", W, FEATURES, _OPTS)
    assert stored["untrusted"] is None and stored["runs"] == [[0, 600]]
    # (2) 變點很密、退回的前 120 筆裡 PRES 不動 → auto_golden 改建議整段乾淨資料（試用走查同型）
    f = _steady_own(tmp_path, monkeypatch, flat_head=120, sub="flat")
    ui = _wizard(f, monkeypatch)
    monkeypatch.setattr(_df, "detect_change_points", dense)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        mask = wsd.auto_golden(f["name"], "stable", window=W)
    assert mask.all() and len(mask) == 600 and not any("結果不可信" in str(c.message) for c in caught)
    # 換資料：上一份資料按「重新自動挑選」存的結果（[[0, 120]]＋不可信）不沿用到這一份
    text = _text(ui._golden_preview("auto", [0, 600], [], dense_stored, demo.dataset_preview(f["name"]), W, FEATURES,
                                    _OPTS, {"mode": "new"}, None, None)[1])
    assert "共 600 筆" in text and wb.AUTO_UNTRUSTED_TITLE not in text and "結果不可信" not in text, text
    assert wb.AUTO_UNTRUSTED_TEXT == ("系統的自動建議沒有把握，只能先給上面這一段；用它建出來的模型可能通不過驗收、不能啟用。"
                                      "請改用「進階：自選連續區間」，選一段你確定正常、同一產品、連續的期間（對照操作日誌與品質紀錄）。")


def test_ttf2_2_failed_acceptance_also_suggests_a_longer_normal_period():
    """T-TF2-2 WHY：自動建議只挑 6 小時、後半 2 段都持續告警時，擋下的補救只寫「改選前後狀態一致的正常期間」——
    試用者看不出「段太短」也是原因。補一句「或選長一點、確定正常的期間」。"""
    acc = {"available": True, "schema": 2, "window": 60, "persistence_k": 2, "primary_group": "inside",
           "groups": {"inside": dict(source="holdout_in_selection", rows=180, windows=3, not_applicable=0, unavailable=0,
                                     scored=3, eligible=2, single=3, persistent=2, events=1),
                      "outside": {"source": "unavailable"}},
           "drift": None, "drift_recall": None, "recall_ok": None, "y_fpr_ok": None,
           "fit_plan": {"mode": "half", "reason_code": "no_truth"}}  # 試用走查 l1__v1 的形狀（後半 2 段都持續告警）
    crit = {"min_windows": 0, "alarm_count": 2}
    [high] = [b for b in activation.activation_blockers(acc, crit) if b["code"] == "fpr_high_inside"]
    assert high["remedy"] == "基準段前後半不一致：請改選前後狀態一致的正常期間（對照操作紀錄），或選長一點、確定正常的期間。"


def test_ttf2_3_selection_shows_taiwan_time_and_product_and_the_model_keeps_the_period(own, monkeypatch):
    """T-TF2-3 WHY：選段的讀數、預覽圖橫軸只有「第幾列」，工程師沒辦法拿操作日誌、品質月報對照期間；自動建議挑的是
    「最早」一段乾淨資料、不管產品，讀數也看不出挑到哪個產品（檔案從產品 B 開始時就會用 B 建模）。讀數加一行
    「期間：台灣時間 起～迄，列 [a:b]，產品 X」，列號與拉桿相同（拉桿本身仍用列號：卡值批的等料說明靠它，刻度改時間延到
    TF-4）；預覽圖刻度改台灣時間，但座標仍是列號（綠框、拉桿同一套）。建好的模型在產線頁「模型資訊」寫出建模時選的期間
    （存在模型紀錄，之後不必重讀資料）。示範資料沒有真實的日期，不改（照舊「資料列索引」）。"""
    ui = _wizard(own, monkeypatch)
    pv = demo.dataset_preview(own["name"])
    fig, readout, spec = ui._golden_preview("range", [70, 190], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None,
                                            None)
    text = _text(readout)
    assert spec == {"range": [70, 190]} and "已選連續區間 [70:190]　約 120 筆" in text  # 原本那一句不動
    assert "期間：2026-09-04 06:00（台灣時間）～2026-09-09 05:00（台灣時間），列 [70:190]，產品 A" in text, text
    cross = _text(ui._golden_preview("range", [400, 470], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None,
                                     None)[1])
    assert "，列 [400:470]，產品 A、B" in cross, cross  # 跨到產品 B 看得出來
    assert wsd.selection_span(own["name"], 70, 70) is None and wsd.selection_span(own["name"], 0, 10 ** 6) is None
    assert fig.layout.xaxis.title.text == ui.GOLDEN_AXIS_TIME and fig.layout.xaxis.ticktext[0] == "2026-09-01 08:00"
    assert fig.layout.xaxis.tickvals[0] == pv["series_x"][0] and fig.layout.shapes[-1].x0 == 70  # 座標仍是列號
    demo_fig = ui._golden_fig(demo.dataset_preview("synthetic"), [[0, 300]])
    assert demo_fig.layout.xaxis.title.text == "資料列索引" and demo_fig.layout.xaxis.ticktext is None
    # 建好的模型：紀錄存下選的期間；產線頁「模型資訊」寫出來
    p = _line_with_gap(own)
    r = _build(own, p["id"], golden=(70, 190))
    assert r["saved"], r
    m = AssetStore(own["reg"]).list_models(p["id"])[-1]
    assert m["provenance"]["baseline_span"] == {"rows": [70, 190], "start": "2026-09-03T22:00:00+00:00",
                                                "end": "2026-09-08T21:00:00+00:00", "products": ["A"]}
    info = _text(fleet._model_info_view(demo.model_history(own["reg"], p["id"])))
    assert "｜正常基準段 2026-09-04 06:00（台灣時間）～2026-09-09 05:00（台灣時間），列 [70:190]，產品 A｜" in info, info
    old = demo.model_history(own["reg"], p["id"])
    for x in old["models"]:
        x["provenance"].pop("baseline_span")
    assert "正常基準段" not in _text(fleet._model_info_view(old))  # 舊紀錄：照舊，不猜


def test_ttf2_4_wizard_defaults_to_own_data_when_the_demo_data_is_missing(own, tmp_path, monkeypatch):
    """T-TF2-4 WHY：試用包沒有示範資料（依授權不上傳），精靈第①關卻預設選「示範資料」，選了就讀不到。找不到示範資料
    時改預設「資料管理裡的資料版本」；有示範資料時照舊。建模失敗被收回時照舊不重設（G3：重設會連鎖清掉選擇）。
    改預設之後，「新增產線」與資料來源會同一次觸發第①關的資料下拉：仍要照 G2 V8 清空、請人自己選，不沿用上一條線
    的資料（否則新產線會建到上一條線的資料上），不能靠 Dash 排觸發者的順序。"""
    ui = _wizard(own, monkeypatch)
    monkeypatch.setattr(tep, "DEFAULT_DIR", str(tmp_path / "no_tep"))
    assert ui._wiz_bind({"mode": "new"}, None, triggered="wiz-proc")[4] == "workspace"
    assert demo.demo_data_ready() is False
    assert ui._wiz_bind({"mode": "new"}, {"attempts": 1}, triggered="wiz-created")[4] is no_update  # 收回：不重設
    (tmp_path / "no_tep").mkdir()
    for f in ("m1d00", "m2d00", "m3d00"):
        (tmp_path / "no_tep" / f"{f}.mat").write_bytes(b"")
    assert demo.demo_data_ready() is True
    assert ui._wiz_bind({"mode": "new"}, None, triggered="wiz-proc")[4] is no_update  # 有示範資料：照舊
    monkeypatch.setattr(ui.wb, "triggered_props", lambda: {"wiz-source.value", "wiz-proc.data"})
    assert ui._wiz_source("workspace", {"mode": "new"}, own["name"])[1] is None  # 同一次觸發：照 G2 V8 清空
    monkeypatch.setattr(ui.wb, "triggered_props", lambda: {"wiz-source.value"})
    assert ui._wiz_source("workspace", {"mode": "new"}, own["name"])[1] == own["name"]  # 只改資料來源：照舊


def _find(node, cid):
    if getattr(node, "id", None) == cid:
        return node
    kids = getattr(node, "children", None)
    for k in (kids if isinstance(kids, (list, tuple)) else [kids]):
        if k is not None and not isinstance(k, (str, int, float)):
            hit = _find(k, cid)
            if hit is not None:
                return hit
    return None


def test_ttf2_5_upload_box_says_what_happens_above_the_size_limit():
    """T-TF2-5 WHY：檔案超過 10 MB 時 dcc.Upload 在瀏覽器端直接丟掉、不觸發任何 callback，畫面完全沒反應；參數一多，
    一個月的檔就會超過。上傳框旁固定寫明會怎樣、怎麼辦（數字取自同一個上限常數，不另寫一份）。"""
    box = _find(fdw.layout(), "dm-file-box")
    assert box is not None and "不會有任何反應" in _text(box)  # 先斷言字樣（未改的程式紅在這裡，不是 AttributeError）
    assert fdw.UPLOAD_LIMIT_NOTE in _text(box)
    assert fdw.UPLOAD_LIMIT_NOTE == (f"檔案超過 {MAX_BYTES // (1024 * 1024)} MB 時不會有任何反應：請切成較短期間或加大取樣間隔；"
                                     ".xlsx 約比 CSV 小三成。")
    assert "10 MB" in fdw.UPLOAD_LIMIT_NOTE


def test_ttf2_6_xlsx_without_size_information_is_read_normally():
    """T-TF2-6 WHY：某些匯出工具用串流寫法產生 .xlsx，檔案裡沒有表格尺寸；讀取時出現英文錯誤「'>' not supported
    between instances of 'NoneType' and 'int'」，試用者無從判斷。照常讀（列數、欄數上限改由讀完後的檢查把關，
    不能因此放寬）。手動匯入與自動監控收資料共用 read_table。"""
    from openpyxl import Workbook, load_workbook

    def stream_xlsx(rows):
        book = Workbook(write_only=True)
        sheet = book.create_sheet("S")
        sheet.append(["時間", "FEED", "TEMP"])
        for i in range(rows):
            sheet.append([f"2026-09-01 08:{i:02d}:00", 10.0 + i, 50.5])
        buf = io.BytesIO()
        book.save(buf)
        return buf.getvalue()

    content = stream_xlsx(5)
    assert load_workbook(io.BytesIO(content), read_only=True)["S"].max_row is None  # 前置：真的沒有尺寸資訊
    frame = read_table(content, ".xlsx", sheet="S")
    assert list(frame.columns) == ["時間", "FEED", "TEMP"] and len(frame) == 5 and frame.iloc[4, 1] == 14
    with pytest.raises(ValueError, match="請提供 1–10 列"):
        read_table(stream_xlsx(12), ".xlsx", sheet="S", max_rows=10)  # 上限仍然有效


def test_ttf2_7_no_variance_names_the_parameter_and_unchecking_it_lets_the_suggestion_work(tmp_path, monkeypatch):
    """T-TF2-7 WHY：真實資料（60 個以上點位）夾雜設定值、開關狀態，這些參數在任何一段都不動。現在自動建議只說「需要…段內
    每個參數都有變化的資料」、建模只說「訓練參數沒有變異」，都不說是哪一個；而且第①關取消勾選之後，自動建議仍然看
    全部參數，照樣找不到段——照畫面操作走不出去。要寫出參數名稱與那一段的期間，並且讓自動建議（預覽、按鈕、建模同一套）
    只看勾選的參數（改勾選時清掉第②關人工確認，見 test_workspace_datasets 的 test_baseline_confirmation_is_cleared_…）。"""
    v = _values()
    v[61:200, 2] = 3.0  # 最早一段夠長的乾淨資料（列 61–199）PRES 是定值
    name, rec = _own_with(tmp_path, monkeypatch, v)
    with pytest.raises(ValueError) as e:
        wsd.auto_golden(name, "stable", window=W)
    msg = str(e.value)  # 原句「…段內每個參數都有變化…」由 test_auto_suggestion_skips_runs_… 鎖（不重複）
    assert ("最早一段夠長的乾淨資料（台灣時間 2026-09-03 21:00～2026-09-09 15:00，列 [61:200]）裡，PRES 從頭到尾同一個值；"
            "這種參數若本來就不會動（例如設定值、開關狀態），請在第①關取消勾選後再自動建議。") in msg, msg
    assert "FEED" not in msg.split("裡，")[-1] and "TEMP" not in msg.split("裡，")[-1]
    ds, _gt = demo.registry.build(name)
    assert training_problems(ds.frame.iloc[61:200], product="A", cadence=3600, columns=FEATURES, summary=rec["summary"],
                             minimum=120) == [
        "訓練參數沒有變異：PRES 在這段從頭到尾同一個值。請確認感測器或改選資料範圍；這種參數若本來就不會動"
        "（例如設定值、開關狀態），建模時不要選它（建模精靈第①關取消勾選）。"]
    keep = ["FEED", "TEMP"]
    assert demo.resolve_golden_runs(name, "auto", window=W, features=keep)["runs"] == [[61, 200]]
    long_mask = demo.golden_arg_from_spec(name, "auto_long", window=W, features=keep)
    assert np.flatnonzero(long_mask).tolist() == list(range(61, 200))
    o = dict(ws=tmp_path / "ws2", md=tmp_path / "models_f", reg=str(tmp_path / "models_f" / "registry.json"), name=name)
    o["md"].mkdir()
    ui = _wizard(o, monkeypatch)
    pv = demo.dataset_preview(name)
    full = _text(ui._golden_preview("auto", [0, 480], [], None, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1])
    assert "無法自動建議" in full and "PRES 從頭到尾同一個值" in full
    stored, _m = ui._auto_golden(1, name, "auto", W, FEATURES, _OPTS)  # 全選時按「重新自動挑選」：沒有段
    assert stored["runs"] == [] and stored["features"] is None
    # 每小時一筆的新線：第①關停機門檻沒填時「建模方式」只寫門檻衝突、不預告；這裡填 240（與下面 _build 同值）
    sub = _text(ui._golden_preview("auto", [0, 480], [], stored, pv, W, keep, _OPTS, {"mode": "new"}, None, 240)[1])
    assert "共 139 筆" in sub and "無法自動建議" not in sub, sub  # 取消勾選後重算，不沿用全選時存的結果
    assert "，列 [61:200]，產品 A" in sub and "建模方式：前後各半" in sub and "無法預告" not in sub, sub  # 預告同一套
    assert "勾選的每個參數都有變化" in ui._OWN_RULE  # 第②關的規則說明跟著改
    stored, _m = ui._auto_golden(1, name, "auto", W, keep, _OPTS)
    assert stored["runs"] == [[61, 200]] and stored["features"] == keep
    back = _text(ui._golden_preview("auto", [0, 480], [], stored, pv, W, FEATURES, _OPTS, {"mode": "new"}, None, None)[1])
    assert "無法自動建議" in back and "共 139 筆" not in back  # 再勾回全部：不沿用只勾兩個時存的段
    # 建模（畫面同一條路：_build → own_data_block → build_model_for_process）：只勾 FEED、TEMP 用自動建議 → 建得成
    out = ui._build(1, {"mode": "new"}, "F 線", name, "auto", [0, 480], W, keep, _OPTS, None,
                    240, "李工程師", "每小時一筆，依停機紀錄", ["stable", "qualified"], "王小明", "9 月品質月報")
    pid = (out[4] or {}).get("process_id")
    assert pid, _text(out[1])
    m = AssetStore(o["reg"]).list_models(pid)[-1]
    assert m["provenance"]["baseline_span"]["rows"] == [61, 200] and m["golden_range"] == [61, 130]
    cb = next(v for k, v in ui.app.callback_map.items() if k.startswith("..auto-runs.data"))
    assert {"feature-sel"} <= {s["id"] for s in cb["state"]}  # 按「重新自動挑選」也依勾選的參數
    # 「試算加強檢查會不會開」也同一套（放最後：要假裝是按鈕觸發，會蓋掉 ctx）
    monkeypatch.setattr(ui, "ctx", SimpleNamespace(triggered_id="btn-fwer-preview", triggered=[{"value": 1}]))
    tried = _text(ui._fwer_try(1, name, "auto", W, keep, _OPTS, None, {"mode": "new"}, None, 240))
    assert "試算結果" in tried and "試算無法完成" not in tried, tried
