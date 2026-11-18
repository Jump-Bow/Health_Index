"""INC-5 batch-AVM 9 步精靈 WHY 測試（Rule 9）——測純函數核心（callback 為薄殼）。

marquee WHY：精靈是零知識者建**有效**模型的路徑——(a) step guard 缺前置不得放行
（UX 稽核：沒 guard 使用者會建出空模型）；(b) 惰性轉換要回報進度並在完成後提供全部
[param×stat] cells；(c) 測試區間的 X* 欄位必須與建模一致，否則 fail loud（餵錯特徵給模型
比報錯更糟）；(d) 端到端：載入→機台→切批→轉換→建模→評分，全鏈可走通。
UI 視覺/點擊未在本環境渲染驗證（NOT VERIFIED-visual，比照 demo_app 慣例）。
"""

import time

import numpy as np
import pytest

from frontend import batch_wizard as bw


def _prep(machine="A", batch_minutes=10):
    tok = bw.do_cut("tep_fleet", machine, None, None, batch_minutes)
    return tok


def test_guard_next_blocks_missing_prereq():
    # WHY：缺前置就放行＝空模型精靈（UX 稽核 blocker 的結構性解）
    # 期望值改變（AF3，設計 §2.0～§2.3）：第①關合併「選資料、選機台」並加線別、產品別、料號別（之後當模型名稱），所以第①關
    # 要「載入了」而且「三個標籤都填了」才放行；第②關（新的整段資料總覽）要切批設定算得出批；第④關切出 0 批可用的批也不放行
    # （第⑤關的轉換會在 0 批上出英文錯誤）。意圖不變：缺前置就停在原關並說明。
    step, msg = bw.guard_next(1, {"loaded": False})
    assert step == 1 and "載入" in msg
    step, msg = bw.guard_next(1, {"loaded": True})
    assert step == 1 and "線別" in msg
    step, msg = bw.guard_next(1, {"loaded": True, "labels": True})
    assert step == 2 and msg == ""
    step, msg = bw.guard_next(2, {"overview": False})
    assert step == 2 and "第②關" in msg
    step, msg = bw.guard_next(4, {"cut": True, "cut_batches": False})
    assert step == 4 and "0 個可用的批" in msg  # 修正回合 F15：字改成「0 個可用的批」（原本「0 批可用的批」），意圖不變
    assert bw.guard_next(4, {"cut": True, "cut_batches": True}) == (5, "")
    step, msg = bw.guard_next(5, {"converted": False})
    assert step == 5 and "轉換" in msg
    # AF6（W3b §6 第 11 條）：第⑧關改成「驗證」，第 8 步的字跟著改（交接 AF3 _STEP_HELP[7] 那一組）；守門的意圖不變
    step, msg = bw.guard_next(8, {"scored": False})
    assert step == 8 and "驗證" in msg
    step, msg = bw.guard_next(9, {})
    assert step == 9  # 頂步不再前進


def test_convert_job_progress_and_cells():
    tok = _prep()
    c = bw._CUT[tok]
    params = c["x_columns"][:4]
    job = bw.start_convert_job(tok, params, ["mean", "std"], 5.0)
    for _ in range(100):  # 輪詢至完成（模擬 dcc.Interval）
        j = bw._JOBS[job]
        if j["done"]:
            break
        time.sleep(0.05)
    assert j["done"] and j["error"] is None and j["progress"] == 100
    assert len(j["cells"]) == 4 * 2  # param×stat 全算
    assert len(j["xs_cols"]) == 8
    n_batches = len(c["spans"])
    assert all(len(cell["values"]) == n_batches for cell in j["cells"])


def test_fit_requires_converted_job_and_enough_y():
    tok = _prep()
    with pytest.raises(ValueError, match="轉換"):
        bw.fit_from_job(-1, tok, [0, 1, 2])


def test_e2e_wizard_chain_scores_test_interval():
    # WHY（d）：整條 9 步鏈可走通，且結果含 GSI/可信度/隱性飄移三要素。
    ds, _ = bw.load_dataset("tep_fleet")
    ms = bw.machines_in_interval(ds.frame)
    assert [m["machine"] for m in ms] == ["A", "B"]
    tok = bw.do_cut("tep_fleet", "A", None, "2026-03-01 08:00", 10)
    c = bw._CUT[tok]
    params = list(c["x_columns"])
    job = bw.start_convert_job(tok, params, ["mean", "std"], 5.0)
    for _ in range(200):
        if bw._JOBS[job]["done"]:
            break
        time.sleep(0.05)
    golden = list(range(len(c["spans"])))
    mtok = bw.fit_from_job(job, tok, golden, stable_batches=golden, qualified_batches=golden,
                           review_note="Synthetic fixture, not verified plant quality")
    stok = bw.score_test_interval("tep_fleet", "A", "2026-03-01 08:00", "2026-03-01 12:00", 10,
                                  mtok, params, ["mean", "std"], 5.0)
    res = bw._SCORES[stok]
    assert len(res["batches"]) >= 3
    b0 = res["batches"][0]
    assert {"gsi", "t2", "spe", "anomaly", "yhat", "yhat_reliable"} <= set(b0)
    fig = bw.score_figure(res)
    assert len(fig.data) == 2  # T²/限 與 SPE/限 兩軌


def test_score_wires_attribution_and_y_channel_monitoring():
    # WHY（backlog #2）：第 9 關必須接上新 G2/G3 歸因（取代舊 X-vs-X rbc_top）與 Y 側監控
    # （殘差 G2 + 純 Y G1）；結構正確即可，correctness 由 test_attribution/residual/y_history 覆蓋。
    tok = bw.do_cut("tep_fleet", "A", None, "2026-03-01 08:00", 10)
    c = bw._CUT[tok]
    params = list(c["x_columns"])
    job = bw.start_convert_job(tok, params, ["mean", "std"], 5.0)
    for _ in range(300):
        if bw._JOBS[job]["done"]:
            break
        time.sleep(0.05)
    golden = list(range(len(c["spans"])))
    mtok = bw.fit_from_job(job, tok, golden, stable_batches=golden, qualified_batches=golden,
                           review_note="Synthetic fixture, not verified plant quality")
    # _MODELS 現存 4-tuple（含 golden X*, y 供殘差/G1）
    assert len(bw._MODELS[mtok]) == 4
    stok = bw.score_test_interval("tep_fleet", "A", "2026-03-01 08:00", "2026-03-01 12:00", 10,
                                  mtok, params, ["mean", "std"], 5.0)
    res = bw._SCORES[stok]
    # Y 側監控接上（誠實：資料不足時標 unavailable，非假裝正常）
    ym = res["y_monitor"]
    assert set(ym) == {"residual", "g1"}
    assert ("alarm" in ym["residual"]) or ("unavailable" in ym["residual"])
    assert ("alarm" in ym["g1"]) or ("unavailable" in ym["g1"])
    # 下鑽歸因接上（新 G2/G3，取代舊 rbc_top）
    assert "_model_tok" in res and "_xstar" in res
    attr = bw.attribute_batch(res["_model_tok"], res["_xstar"][0])
    assert "top_param" in attr["g2"] and "reliable" in attr["g2"]        # G2 一定有
    assert ("top_param" in attr["g3"]) or (attr["g3"].get("available") is False)  # G3 降維時誠實 None


def test_score_fails_loud_on_stat_mismatch():
    # WHY（c）：測試區間用了不同統計選擇 → X* 欄位不一致 → 必須 fail loud 而非默默餵錯特徵。
    tok = _prep()
    c = bw._CUT[tok]
    params = list(c["x_columns"])
    job = bw.start_convert_job(tok, params, ["mean", "std"], 5.0)
    for _ in range(200):
        if bw._JOBS[job]["done"]:
            break
        time.sleep(0.05)
    golden = list(range(len(c["spans"])))
    mtok = bw.fit_from_job(job, tok, golden, stable_batches=golden, qualified_batches=golden,
                           review_note="Synthetic fixture, not verified plant quality")
    with pytest.raises(ValueError, match="不一致"):
        bw.score_test_interval("tep_fleet", "A", None, None, 10, mtok, params, ["mean", "median"], 5.0)
    # F2（施工圖 specs/F2.md §3.5 第 14 點）：固定時長切批不收第⑦關的模型種類——默默不理會時，會以為建的是指定的那一種（既有斷言沒有
    # 覆蓋（F2 驗證者 1 的變異 X10 存活））
    with pytest.raises(ValueError, match="只有以化驗切批的模型能指定模型種類"):
        bw.fit_from_job(job, tok, golden, stable_batches=golden, qualified_batches=golden,
                        review_note="Synthetic fixture, not verified plant quality", model={"kind": "pls", "value": 2})


def test_overlay_figure_has_band_and_traces():
    tok = _prep()
    c = bw._CUT[tok]
    fig = bw.overlay_figure(tok, c["x_columns"][0], 5.0)
    # 批 trace + band(2) + 中位（band 以 fill 兩線呈現）
    assert len(fig.data) == len(c["spans"]) + 3


def _callback(name):
    from frontend.demo_app import app
    return next(c['callback'].__wrapped__ for c in app.callback_map.values()
                if c.get('callback') and c['callback'].__name__ == name)


def _named(name, values):
    """callback 的輸出照「元件.屬性」取（輸出很多時不靠位置）。"""
    from frontend.demo_app import app
    hit = next(c for c in app.callback_map.values() if c.get('callback') and c['callback'].__name__ == name)
    return dict(zip((f'{o.component_id}.{o.component_property}' for o in hit['output']), values))


def _lab_step7():
    """示範資料 tep_tp 以化驗切批（1 個參數的平均）、轉換、資料檢查並確認合格基準（不排除），再按一次「計算關係表與成績」等它算完：
    回 (切批, 轉換, 確認結果, 第⑦關的 token)。第⑦關的快取要接在真的第⑤、⑥關後面，才走得到「找第⑦關的計算」那一步。"""
    q1 = bw.load_source('tep_tp', 'M0', 'Y')
    tok = bw.do_lab_cut(q1, bw.settings_defaults(q1), {'modeling': [], 'excluded': []}, ['xmeas01'])
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(tok, ['xmeas01'], ['mean'], 0), 'done': True, 'error': None}
    gold = bw.confirm_gold(tok, [], {}, 'Synthetic fixture review', '王小明', bw.data_check(tok, ['mean'])['reviewed'])
    stok = bw.start_select_job(job, tok, gold)
    for _ in range(600):
        if bw._SELECT[stok]['done']:
            break
        time.sleep(0.05)
    assert bw._SELECT[stok]['done'] and bw._SELECT[stok]['error'] is None, bw._SELECT[stok]
    return tok, job, gold, stok


def test_wizard_caches_are_bounded_and_a_released_token_explains_both_reasons(monkeypatch):
    """WHY（設計 §2.11，審查 A S15、審查 B S20；主代理 2026-11-01 擇定 e）：精靈的快取原本不設上限，10 條線、長資料時記憶體
    會一直長；改成最近最少用的先擠掉，含整段資料的切批結果與評分少留（4 份），轉換計算與模型多留（20 份），模型的設定跟著
    模型一起擠掉。被擠掉的 token 和「還沒切批」分不出來，訊息要兩種情況都說得通，不能只寫「請先完成切批」、不能丟例外或出
    KeyError 的英文；輪詢已釋放的轉換計算要停下來說明，不能一直顯示「計算中」。自家資料由 workspace_datasets 自己的快取管，
    精靈不另外多抓一份。既有測試沒有覆蓋（舊程式的快取是不設上限的 dict）。"""
    from health_index.adapters import registry
    cuts = []
    for i in range(6):
        cuts.append(next(bw._token))
        bw._CUT[cuts[-1]] = {"i": i}
    assert cuts[0] not in bw._CUT and cuts[1] not in bw._CUT and all(t in bw._CUT for t in cuts[2:])
    bw._CUT[cuts[2]]  # 用過的移到最新
    keep = next(bw._token)
    bw._CUT[keep] = {"i": 6}
    assert cuts[2] in bw._CUT and cuts[3] not in bw._CUT
    with pytest.raises(bw.CacheMiss) as e:
        bw._CUT[cuts[0]]
    assert str(e.value) == ('找不到這份切批結果：可能還沒切批，或同時開了太多份分析、較早的已被釋放。'
                            '請回第④關重新切批。') == bw.CUT_MISSING
    gone = cuts[0]
    # 期望值改變（AF4，設計 §2.5）：第⑥關改版（化驗值走勢圖、排除清單、確認合格基準），舊的曲線對照、時間選取、可納入批數
    # 那幾個 callback 換成新的；意圖不變——切批結果被擠掉時每一個都寫白話、不丟例外。
    from types import SimpleNamespace
    q1 = {'timezone': 'UTC', 'kind': 'demo', 'source': 'tep_tp', 'item': 'Y'}
    assert bw.CUT_MISSING in str(_callback('_bw_gold_reset')(gone, q1)[3])
    assert bw.CUT_MISSING in str(_callback('_bw_gold_view')(gone, [], {})[1])
    assert bw.CUT_MISSING in str(_callback('_bw_gold_result')(None, gone))
    assert bw.CUT_MISSING in str(_callback('_bw_dqi')(1, gone, ['mean'])[0])
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-gold-filter', triggered=[{'value': 1}]))
    # 呼叫方式改變（F1，施工圖 §6 第 5 條）：多一顆「排除框選的批（化驗錯誤）」（Input 在 bw-apply-auto 後面）；期望不變
    assert bw.CUT_MISSING in str(_callback('_bw_gold_edit')(0, 0, 1, 0, 0, gone, None, [], {}, None, q1)[2])
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-confirm-quality', triggered=[{'value': 1}]))
    assert bw.CUT_MISSING in str(_callback('_bw_gold_confirm')(1, gone, [], {}, '依據', '王小明', {'cut': gone})[1])
    # 修正回合 F7：第⑤關以後按「下一步」時切批已被擠掉，要直接說找不到切批結果（原本寫「請分別確認穩態、品質合格…」，
    # 畫面上還留著舊的可納入批數）
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-next', triggered=[{'value': 1}]))
    for step in (5, 6):  # 呼叫方式改變（AF6，W3b §6 第 7 條）：_bw_nav 少第 3 個位置參數（「返回基準選取」鈕拿掉）
        assert _callback('_bw_nav')(1, 0, step, {'name': 'x'}, 'A', ['a'], gone, None, None, None, [0, 1], [0, 1],
                                    'reviewed', {'cut': gone}, [0, 1], 'L1', 'A', 'P-1', {'ok': True}) == (step, bw.CUT_MISSING)
    jobs = []
    for i in range(21):
        jobs.append(next(bw._token))
        bw._JOBS[jobs[-1]] = {"progress": 100, "done": True, "error": None}
    assert jobs[0] not in bw._JOBS and jobs[1] in bw._JOBS
    message, stop, _charts = _callback('_bw_poll')(1, 'mean', jobs[0])
    assert message == bw.JOB_MISSING and stop is True
    with pytest.raises(ValueError, match='轉換') as e:
        bw.fit_from_job(jobs[0], keep, [0, 1])
    assert str(e.value) == bw.JOB_MISSING
    models = []
    for i in range(20):
        models.append(next(bw._token))
        bw._MODELS[models[-1]] = ("m", [], None, None)
        bw._MODEL_META[models[-1]] = {"transform": {"batch_minutes": 10}}
    bw._MODEL_META[models[0]]  # 讀過最早那個模型的設定（例如第⑧關查它是不是以化驗切批建的）
    models.append(next(bw._token))
    bw._MODELS[models[-1]] = ("m", [], None, None)
    bw._MODEL_META[models[-1]] = {"transform": {"batch_minutes": 10}}
    assert models[0] not in bw._MODELS and models[0] not in bw._MODEL_META  # 模型被擠掉時，它的設定一起拿掉
    assert all(m in bw._MODELS and m in bw._MODEL_META for m in models[1:])  # 還在的模型，設定都還在
    with pytest.raises(bw.CacheMiss) as e:
        bw._MODELS[models[0]]
    assert str(e.value) == bw.MODEL_MISSING
    scores = []
    for i in range(5):
        scores.append(next(bw._token))
        bw._SCORES[scores[-1]] = {"batches": []}
    assert scores[0] not in bw._SCORES and all(t in bw._SCORES for t in scores[1:])
    # AF5a 修正回合 F3：第⑦關的關係表與成績（_SELECT，只放建模用的批的小東西）也有上限，多留 20 份。被擠掉後輪詢要停下來說明（不能
    # 一直顯示上一次的狀態）；「重新評分」「建立模型」要寫白話、不丟例外，也不能叫人回第⑤⑥關（那兩關沒改）
    from dash import no_update
    sels = []
    for i in range(21):
        sels.append(next(bw._token))
        bw._SELECT[sels[-1]] = {"progress": 100, "done": True, "error": None}
    assert sels[0] not in bw._SELECT and all(t in bw._SELECT for t in sels[1:])
    polled = _named('_bw_sel_poll', _callback('_bw_sel_poll')(1, sels[0]))
    assert polled['bw-sel-prog.children'] == bw.SELECT_MISSING and polled['bw-sel-poll.disabled'] is True
    assert polled['bw-sel-run.disabled'] is False and polled['bw-sel-rescore.disabled'] is False  # 停用的鈕要恢復（F5）
    ctok, cjob, gold, stok = _lab_step7()
    kept = list(bw._SELECT[stok]['kept'])
    for _ in range(20):
        bw._SELECT[next(bw._token)] = {"progress": 100, "done": True, "error": None}
    assert stok not in bw._SELECT
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-sel-rescore', triggered=[{'value': 1}]))
    started = _named('_bw_sel_start', _callback('_bw_sel_start')(0, 1, cjob, ctok, gold, kept, stok))
    assert started['bw-select.data'] is no_update and bw.SELECT_MISSING in str(started['bw-sel-msg.children'])
    model, text = _callback('_bw_fit')(1, cjob, ctok, [], [], [], '', gold, stok, kept)
    assert model is None and bw.SELECT_MISSING in str(text) and 'KeyError' not in str(text)
    calls = []
    monkeypatch.setattr(registry, 'build', lambda name, **kw: calls.append(name) or ("ds", "gt"))
    before = dict(bw._DS)
    assert bw.load_dataset('ws-' + 'a' * 32 + '-m1') == ("ds", "gt")
    assert dict(bw._DS) == before and calls == ['ws-' + 'a' * 32 + '-m1']


class _GoneBetweenCheckAndUse(dict):
    """「in」說在、真的去拿時已被別的分頁擠掉：快取先查後取時，兩步之間可能被擠掉（設計 §2.11）。"""

    def __init__(self, missing):
        super().__init__()
        self.missing = missing

    def __contains__(self, key):
        return True

    def get(self, key, default=None):
        return default

    def __getitem__(self, key):
        raise bw.CacheMiss(self.missing)


def test_wizard_callbacks_survive_an_entry_released_between_check_and_use(monkeypatch):
    """WHY（修正回合 F14）：快取有上限之後，別的分頁可能在「查在不在」和「拿出來」之間把它擠掉；先 in 再 [] 的寫法會丟出沒人
    接的例外，畫面只會停住、什麼都不說。每個用到快取的第④～⑨關畫面 callback 都要不丟例外、寫白話（或照舊留空）。
    AF5a 修正回合 F7：「建立模型」查過第⑦關的計算之後要建好幾秒（兩年資料約 8 秒）；這段時間第⑦關的計算被擠掉時，原本建完模型
    才回頭再拿一次 → 回「建模未完成」，模型其實已經建好（畫面說沒有、快取裡卻多一個）。要在建模前就把要記的東西取好。"""
    ctok, cjob, gold, stok = _lab_step7()
    kept = list(bw._SELECT[stok]['kept'])
    real_fit = bw.fit_from_job

    def fit_then_evict(*a, **k):
        out = real_fit(*a, **k)
        for _ in range(21):
            bw._SELECT[next(bw._token)] = {"progress": 100, "done": True, "error": None}
        return out
    monkeypatch.setattr(bw, 'fit_from_job', fit_then_evict)
    model, text = _callback('_bw_fit')(1, cjob, ctok, [], [], [], '', gold, stok, kept)
    assert stok not in bw._SELECT and model in bw._MODELS and '模型建立完成' in str(text), str(text)
    assert bw._MODEL_META[model]['feature_select']['selected'] == kept
    monkeypatch.setattr(bw, 'fit_from_job', real_fit)
    for name, missing in (('_CUT', bw.CUT_MISSING), ('_SCORES', bw.SCORE_MISSING), ('_MODELS', bw.MODEL_MISSING),
                          ('_MODEL_META', bw.MODEL_MISSING), ('_SELECT', bw.SELECT_MISSING)):
        monkeypatch.setattr(bw, name, _GoneBetweenCheckAndUse(missing))
    # 期望值改變（AF4）：第⑥關的 callback 換成新的（見上一條）；意圖不變——先查後取之間被擠掉也不丟例外、寫白話
    q1 = {'timezone': 'UTC', 'kind': 'demo', 'source': 'tep_tp', 'item': 'Y'}
    reset = _callback('_bw_gold_reset')(5, q1)
    assert reset[0] == [] and reset[1] == [] and bw.CUT_MISSING in str(reset[3])
    assert bw.CUT_MISSING in str(_callback('_bw_gold_view')(5, [], {})[1])
    assert bw.CUT_MISSING in str(_callback('_bw_gold_result')(None, 5))
    assert bw.CUT_MISSING in str(_callback('_bw_dqi')(1, 5, ['mean'])[0])
    assert _callback('_bw_count_note')(5)  # 找不到切批時寫兩種批的範圍各自的說明，不丟例外
    from dash import no_update
    assert _callback('_bw_gold_labels')({}, 5) is no_update  # AF4 修正回合 F10：排除清單寫原因的 callback 也不丟例外
    assert not _callback('_bw_overlay')('a', 0, 5).data
    panel = _callback('_bw_panels')(9, 7, 8)
    assert panel[-3] is True  # 找不到評分：「保存分析並完成」不能按
    assert _callback('_inspection_choices')(8) == ([], None)
    from types import SimpleNamespace
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-inspect', triggered=[{'value': 0}]))
    assert _callback('_bw_detail')(None, 0, 8) == ''
    # 期望值改變（AF6，W3b §6 第 8 條）：舊的「第⑧關開始驗證」callback 刪掉；意圖（先查後取之間被擠掉不丟例外、寫白話）不變，改由第⑧⑨關新的
    # callback 承擔（審查 A 建議 10：新 callback 也要涵蓋）
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-val-run', triggered=[{'value': 1}]))
    vtok, vout = _callback('_bw_validate')(1, 7, 5, 5, {'cut': 5}, '王小明')
    assert vtok is None and bw.MODEL_MISSING in str(vout)
    view, fig = _callback('_bw_result_view')(8)
    assert view == bw.SCORE_MISSING and len(fig.data) == 0
    assert _callback('_bw_model_name')(8, 'L1', 'A', 'P-1', '', None) == (no_update, no_update)
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-gold-box-out', triggered=[{'value': 1}]))
    assert bw.CUT_MISSING in str(_callback('_bw_gold_edit')(1, 0, 0, 0, 0, 5, {'points': []}, [], {}, None, q1)[2])  # F1：多一個 0
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-confirm-quality', triggered=[{'value': 1}]))
    assert bw.CUT_MISSING in str(_callback('_bw_gold_confirm')(1, 5, [], {}, '依據', '王小明', {'cut': 5})[1])
    # AF5a 修正回合 F3：第⑦關的輪詢與「計算關係表與成績」「重新評分」也不丟例外：找不到這次的計算時停止輪詢並說明
    polled = _named('_bw_sel_poll', _callback('_bw_sel_poll')(1, 5))
    assert polled['bw-sel-prog.children'] == bw.SELECT_MISSING and polled['bw-sel-poll.disabled'] is True
    assert polled['bw-sel-run.disabled'] is False and polled['bw-sel-rescore.disabled'] is False
    for button, clicks in (('bw-sel-run', (1, 0)), ('bw-sel-rescore', (0, 1))):
        monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id=button, triggered=[{'value': 1}]))
        started = _named('_bw_sel_start', _callback('_bw_sel_start')(*clicks, 5, 5, {'cut': 5}, ['a__mean'], 5))
        assert started['bw-select.data'] is no_update and 'pg-inline-feedback' in str(started['bw-sel-msg.children'])
    # F2（施工圖 specs/F2.md §6 第 5 條）：新的「匯入候選清單並評分」也要涵蓋——快取被擠掉時寫白話紅字、不丟例外、不開計算
    monkeypatch.setattr(bw, 'ctx', SimpleNamespace(triggered_id='bw-sel-import', triggered=[{'value': 1}]))
    imported = _named('_bw_sel_import', _callback('_bw_sel_import')(1, 5, 5, {'cut': 5}, 'a', 5))
    assert imported['bw-select.data'] is no_update and 'pg-inline-feedback' in str(imported['bw-sel-cands-msg.children'])


def test_tokens_from_a_restarted_program_do_not_reuse_old_numbers(tmp_path):
    """WHY（2026-11-01）：快取的編號存在瀏覽器裡（dcc.Store），程式重開後模組快取是空的，開著的舊分頁還拿著舊編號。
    編號每次都從 1 數時，重開後新做的分析會拿到和舊分頁相同的編號，舊分頁再按就讀到別份分析的切批或模型，而且不會有
    任何提示——設計 §2.11 要的是找不到時白話說明、不能拿錯資料（快取擠掉時編號不會重用，只有重開會撞）。兩次各自啟動的
    程式發的第一個編號要不同；編號也要小於 2**53：瀏覽器把數字當成 JavaScript 的 Number，超過就不準。"""
    import os
    import subprocess
    import sys
    from pathlib import Path
    import health_index
    # 子程序 import 和這個測試程序同一份程式（變異測試時是複本），不照測試檔的位置找
    root = Path(bw.__file__).resolve().parents[1]
    src = Path(health_index.__file__).resolve().parents[1]
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(src), str(root)]), 'PYTHONDONTWRITEBYTECODE': '1',
           'HEALTH_INDEX_DATA_DIR': str(tmp_path / 'data'), 'HEALTH_INDEX_MODELS_DIR': str(tmp_path / 'models')}
    firsts = []
    for _ in range(2):  # 兩次各自啟動，等於程式重開一次
        r = subprocess.run([sys.executable, '-c', 'import frontend.batch_wizard as bw; print(next(bw._token))'],
                           cwd=str(root), env=env, capture_output=True, text=True, timeout=120)  # 卡住時不拖住全套
        assert r.returncode == 0, r.stderr
        firsts.append(int(r.stdout.split()[-1]))
    assert firsts[0] != firsts[1]
    assert all(0 < t < 2**53 for t in firsts)


def test_demo_app_layout_builds_with_batch_wizard():
    # WHY：掛載後整個 app layout 可組建（callback 註冊/ID 對齊錯誤會在 import/組建時炸）。
    from frontend import demo_app
    ids = []

    def _walk(comp):
        if hasattr(comp, "id") and comp.id is not None:
            ids.append(str(comp.id))
        for ch in getattr(comp, "children", []) if isinstance(getattr(comp, "children", None), list) else \
                ([getattr(comp, "children")] if getattr(comp, "children", None) is not None else []):
            if hasattr(ch, "to_plotly_json") or hasattr(ch, "children"):
                _walk(ch)

    _walk(demo_app.app.layout)
    assert "scr-batchwiz" in ids
