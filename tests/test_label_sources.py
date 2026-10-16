"""R1.1.3.1 標籤來源（GAP-R1.1.3.1 設計批 1＋動工前補遺，試用優先 A 第一段 A6）WHY 測試（Rule 9）。

T-LS8 WHY：產品、模式（或機台、生產段）欄空白，或模式欄寫了系統看不懂的代碼（例如 RUN）時，系統照舊擋下（使用者
R1.1.3.1-Q1 (a)：現在不改成「只標那幾筆、其餘照收」），但擋下要**大聲而且說得出在哪裡、補什麼**（Rule 12）：舊訊息只寫
「不可空白」，沒有列號、時間、怎麼補，現場只能整份用 Excel 篩選找。現場最可能的錯誤補法——把「停機」當成產品填進去、
或整份改選「已確認是穩定生產」——訊息要先擋在前面，否則會造成另一種產品或誤報。下列任一情況回來時這些測試必須失敗：
連續的空白列沒有合成一段（逐列列出、訊息淹沒）；拿掉時間；某一種文字處理方式改成照收；模式值的出路只建議改選整份
資料的模式；模式是固定值時還叫人「模式填 maintenance」（那一欄不存在，是死路）；手動匯入的訊息沒接出路句。

自動監控的出路（T-LS9）在 ``test_ingest_file.py``、``test_ingest_api.py``。
"""
import re

import pandas as pd
import pytest

from health_index.deploy.data_workspace import (DataWorkspace, LabelProblem, label_problem_advice, normalize_frame)

T0 = pd.Timestamp("2026-10-08 00:00")
BASE = {"timestamp": "time", "features": ["TI101"], "units": {"TI101": "degC"}, "timezone": "Asia/Taipei",
        "sample_seconds": 60, "machine": "L1", "product": "A", "mode": "steady"}  # 選了欄位時照舊用欄位


def _frame(n, *, prod=None, mode=None, campaign=None):
    """n 列、每分鐘一筆；prod／mode／campaign＝{索引: 值}（沒列的索引：產品 A、模式 steady、生產段 W1）。
    沒有 attrs['source_rows'] → normalize_frame 用「表頭第 1 列＋1」起算：索引 i＝原檔第 i+2 列。"""
    f = pd.DataFrame({"time": [(T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M") for i in range(n)],
                      "TI101": [80.0 + 0.01 * i for i in range(n)]})
    f["prod"] = [(prod or {}).get(i, "A") for i in range(n)]
    f["mode"] = [(mode or {}).get(i, "steady") for i in range(n)]
    f["wo"] = [(campaign or {}).get(i, "W1") for i in range(n)]
    return f


def _time(i):
    return (T0 + pd.Timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M")


def _problem(frame, mapping, **kw):
    with pytest.raises(LabelProblem) as info:
        normalize_frame(frame, mapping, **kw)
    return info.value


def test_tls8_blank_product_rows_are_merged_into_ranges_with_their_original_times_in_every_text_mode():
    """T-LS8 WHY：值班人員要能直接在原檔找到「第 5～7 列」，不是逐列抄 2,000 個列號，也不是只看到「不可空白」；
    時間寫原檔的文字（和時間倒退訊息同一種寫法），人才對得上。三種文字處理方式（手動匯入、自動監控、API 抓歷史）都要
    照樣擋下——行為不能悄悄變成照收（Q1 (a)）。"""
    mapping = {**BASE, "product_column": "prod"}
    blanks = {3: "", 4: None, 5: "  ", 18: ""}  # 原檔第 5、6、7 列與第 20 列
    for how in ("block", "invalid", "invalid_partial"):
        exc = _problem(_frame(25, prod=blanks), mapping, undeclared_text=how)
        assert isinstance(exc, ValueError)  # 既有的 except ValueError 路徑不改也照常運作
        text = str(exc)
        assert "prod（產品欄）有 4 列空白" in text, text
        assert f"第 5～7 列（時間「{_time(3)}」～「{_time(5)}」）" in text, text
        assert f"第 20 列（時間「{_time(18)}」）" in text and "另有" not in text, text
        assert "系統不會猜" in text
        assert exc.role == "product" and exc.kind == "blank" and exc.count == 4
        assert exc.last_ns == pd.Timestamp(_time(18), tz="Asia/Taipei").value
    more = _problem(_frame(40, prod={**blanks, 25: "", 30: ""}), mapping)
    assert "有 6 列空白" in str(more) and "；另有 1 處沒有列出。" in str(more), str(more)
    assert "第 32 列" not in str(more)  # 只列前 3 段


def test_tls8_unknown_mode_values_name_the_values_and_counts_and_only_a_declared_mode_column_raises_label_problem():
    """T-LS8 WHY：模式欄寫了工廠代碼（RUN、SD）時，訊息要寫出是哪個字、幾列、在哪裡，系統不猜它是哪一種模式。
    模式是表單選的固定值（沒有模式欄）而值不合法時，那不是資料的列、也沒有欄名可寫——照舊的訊息，不能寫成
    「None（模式欄）」（獨立檢查 F6）。"""
    mapping = {**BASE, "mode_column": "mode"}
    exc = _problem(_frame(12, mode={2: "RUN", 3: "RUN", 7: "SD", 9: "RUN"}), mapping)
    text = str(exc)
    assert "mode（模式欄）有 4 列不是 steady、transition、maintenance" in text, text
    assert "例如「RUN」3 列、「SD」1 列" in text, text
    assert f"第 4～5 列（時間「{_time(2)}」～「{_time(3)}」）" in text and "第 9 列" in text and "第 11 列" in text
    assert "系統不會猜「RUN」是哪一種" in text
    assert exc.kind == "mode_value" and exc.values == {"RUN": 3, "SD": 1}
    # 例子依出現次數多寡排（不是依先出現的順序）：最常見的代碼排第一，現場才知道先補哪一個（程式審查變異：改成依出現順序仍綠）
    exc2 = _problem(_frame(12, mode={1: "SD", 2: "RUN", 3: "RUN", 9: "RUN"}), mapping)
    assert "例如「RUN」3 列、「SD」1 列" in str(exc2) and list(exc2.values) == ["RUN", "SD"], str(exc2)
    fixed = {**BASE, "mode": "RUN"}
    with pytest.raises(ValueError) as info:
        normalize_frame(_frame(5), fixed)
    assert not isinstance(info.value, LabelProblem) and "None" not in str(info.value), str(info.value)


def test_tls8_advice_points_the_importer_to_the_right_fix_and_warns_off_the_likely_wrong_ones():
    """T-LS8 WHY：出路句是現場照著做的那一句。產品空白：最自然的錯誤補法是填「停機」，會變成另一種產品而誤判，所以先擋；
    「模式填 maintenance」只在真的有模式欄時才寫（模式是固定值時那一欄不存在，叫人填是死路；F1）。模式值不認得：
    要先教怎麼改成三個值、提醒之後自動監控的匯出檔也要同樣換，不能只建議「整份改選已確認是穩定生產」（換線、維修時段
    會被當成正常生產評分）。生產段是選填：教人可以不選它，而且不提畫面上還沒有的「第幾次生產」（F2）。API 抓歷史資料
    沒有原檔可以補，不能叫人「在原檔補上」。"""
    with_mode = {**BASE, "product_column": "prod", "mode_column": "mode"}
    fixed_mode = {**BASE, "product_column": "prod"}
    a = _problem(_frame(6, prod={2: ""}), with_mode)
    b = _problem(_frame(6, prod={2: ""}), fixed_mode)
    assert a.mode_column is True and b.mode_column is False
    up_a, up_b = label_problem_advice(a, "upload"), label_problem_advice(b, "upload")
    assert "不要把「停機」" in up_a and "停機門檻" in up_a and "在原檔補上" in up_a
    assert "模式填 maintenance" in up_a and "模式填 maintenance" not in up_b, up_b
    fs_a = label_problem_advice(a, "file_stream", last_time="2026-10-08T00:02:00+08:00")
    fs_b = label_problem_advice(b, "file_stream", last_time="2026-10-08T00:02:00+08:00")
    assert "模式填 maintenance" in fs_a and "模式填 maintenance" not in fs_b, fs_b

    mode = _problem(_frame(6, mode={1: "RUN"}), {**BASE, "mode_column": "mode"})
    adv = label_problem_advice(mode, "upload")
    # 期望值改變（A9 M1，2026-10-16）：原本教「用 Excel 的『取代』把 RUN 改成 steady」，照做會讓開機後還沒穩定的那幾小時
    # 也變成 steady、被拿去評分而誤報（和試用指南 4.1 第 5 條相反）。改成逐列標（停機 maintenance、開機後幾小時
    # transition、其餘 steady）並指到指南那一節；「取代」整個不出現（連「不要用取代」也不寫，免得被當成步驟照做）。
    # 指南用章節名指（畫面字串不得出現「試用」，test_closeout_1；4.1 這個章節名只有試用指南有）。
    assert "改成三個值之一" in adv and "取代" not in adv and "改成 steady" not in adv, adv
    # 鎖住對應本身（不是只鎖字有出現：第一句「三個值之一」本來就含 maintenance、transition，舊句也會過）：
    # 開機後那幾小時→transition、停機→maintenance；改成「開機後也寫 steady」時必須失敗（A9 驗證者 minor）
    assert re.search(r"開機後[^；。]*transition", adv) and re.search(r"停機[^；。]*maintenance", adv), adv
    assert "指南 4.1「從 PI／DCS 匯出：建議格式」第 5 條" in adv, adv
    assert "自動監控" in adv and "有換線或維修時不要這樣選" in adv
    # 只是大小寫錯（Steady、STEADY）：正確又最簡單的修法就是改成全小寫——不能把它稱為「運轉狀態」、叫人不要整欄換成
    # steady（和事實句「只接受全小寫」方向相反；A9 驗證者 should）。混著 RUN 時，運轉狀態的例子要舉 RUN，不是 STEADY。
    case = label_problem_advice(_problem(_frame(6, mode={i: "Steady" for i in range(6)}), {**BASE, "mode_column": "mode"}),
                                "upload")
    assert "運轉狀態" not in case and "大小寫" in case and "「Steady」改成 steady" in case, case
    mixed = label_problem_advice(_problem(_frame(6, mode={0: "STEADY", 1: "STEADY", 2: "RUN"}),
                                          {**BASE, "mode_column": "mode"}), "upload")
    assert "「STEADY」改成 steady" in mixed and "運轉狀態（例如「RUN」）" in mixed and "例如「STEADY」" not in mixed, mixed

    camp = _problem(_frame(6, campaign={4: ""}), {**BASE, "campaign_column": "wo"})
    assert camp.role == "campaign" and "wo（生產段欄）有 1 列空白" in str(camp)
    up_c = label_problem_advice(camp, "upload")
    assert "可以不選它" in up_c and "生產段與檢驗欄位（選填）" in up_c and "第幾次生產" not in up_c, up_c
    api_c = label_problem_advice(camp, "api_pull")
    assert "可以不選它" in api_c and "再重新抓" in api_c and "在原檔補上" not in api_c, api_c

    api_p = label_problem_advice(a, "api_pull")
    assert "API 沒有原檔可以補" in api_p and "在原檔補上" not in api_p, api_p
    api_m = label_problem_advice(mode, "api_pull")
    assert "API 的負責人" in api_m and "工廠代碼對照" in api_m


def test_tls8_advice_fails_loud_on_an_unknown_path_or_a_missing_restart_time():
    """T-LS8 WHY（補-3）：自動監控的出路句要寫「時間填 … 或更晚」；呼叫端漏給時間時不能寫出一句沒有時間的出路
    （照著做也救不回來），要大聲失敗（Rule 12）。檔案資料夾的機台空白不用時間（重新開始收救不了，句子直接講）。"""
    exc = _problem(_frame(6, prod={2: ""}), {**BASE, "product_column": "prod"})
    with pytest.raises(ValueError):
        label_problem_advice(exc, "somewhere")
    for where in ("file_stream", "api_stream"):
        with pytest.raises(ValueError):
            label_problem_advice(exc, where)
    machine = _problem(_frame(6).assign(m=["L1", "", "L1", "L1", "L1", "L1"]),
                       {**{k: v for k, v in BASE.items() if k != "machine"}, "machine_column": "m"})
    text = label_problem_advice(machine, "file_stream")
    assert "移出資料夾" in text and "救不了" in text and "時間填" not in text, text


def test_tls8_ui_manual_import_with_blank_products_is_not_saved_and_shows_the_fact_and_the_advice(tmp_path):
    """T-LS8（UI）WHY：手動匯入是試點使用者最常碰到這兩句訊息的地方；「尚未保存」的外框裡要同時有事實句（哪幾列、
    什麼時間）與出路句（怎麼補、不要填「停機」），而且真的沒有存成資料版本。"""
    from dash import Dash
    from frontend import data_workspace as view

    root = tmp_path / "workspace"
    store = DataWorkspace(root)
    frame = _frame(10, prod={4: "", 5: ""})
    upload = store.upload("blank.csv", frame.to_csv(index=False).encode())
    app = Dash(__name__)
    view.register(app, data_dir=root, registry_path=tmp_path / "registry.json", models_dir=tmp_path)
    calls = {v["callback"].__name__: v["callback"].__wrapped__ for v in app.callback_map.values()}
    parsed = dict(upload_id=upload["id"], parse=dict(sheet=None, header_row=1, encoding="utf-8-sig", delimiter=","))
    before = len(store.snapshots())
    result = calls["save_snapshot"](1, parsed, upload["id"], None, 1, "utf-8-sig", ",", "blank products",
                                    "time", "Asia/Taipei", 60, None, "L1", "prod", None, None, "steady", None, None,
                                    ["TI101"], [dict(source="TI101", unit="degC")])
    text = str(result[0])
    assert "尚未保存" in text and "prod（產品欄）有 2 列空白：第 6～7 列" in text, text
    assert "不要把「停機」" in text, text
    assert len(DataWorkspace(root).snapshots()) == before
