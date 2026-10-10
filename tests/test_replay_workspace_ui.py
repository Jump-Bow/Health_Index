"""WHY: operators must see what changes and must not mistake engineering checks for acceptance."""
from dash import Dash
import pandas as pd

from frontend import replay_workspace as ui


def test_page_contains_explicit_offline_confirmation_and_saved_evidence_controls():
    def components(node):
        if isinstance(node, (list, tuple)):
            for item in node: yield from components(item)
        elif hasattr(node, 'to_plotly_json'):
            yield node
            yield from components(getattr(node, 'children', None))
    nodes = list(components(ui.layout()))
    ids = {getattr(n, 'id', None): n for n in nodes if isinstance(getattr(n, 'id', None), str)}
    assert ids['rv-commit'].disabled is True
    assert {'rv-report', 'rv-snapshot', 'rv-prepare', 'rv-rollback', 'rv-history', 'rv-export', 'rv-csv'} <= ids.keys()
    assert '離線' in str(ui.layout()) and '待驗證' in str(ui.layout())


def test_review_signature_tracks_report_role_and_rollback_target():
    a = ui.selection('report1', 'reference', 'P', 'b1')
    assert a != ui.selection('report2', 'reference', 'P', 'b1')
    assert a != ui.selection('report1', 'candidate', 'P', 'b1')
    assert a != ui.selection('report1', 'reference', 'P', 'b2')


# ---------------- 2026-10 3d（P0-10）資料管理驗證：畫面 ----------------
import numpy as np  # noqa: E402

from test_replay_workspace import ready, case, preview, apply, _later_snapshot  # noqa: E402,F401  (pytest fixtures)


def _calls(w, root):
    app = Dash(__name__)
    ui.register(app, data_dir=w.root, registry_path=str(root / 'registry.json'), models_dir=str(root))
    return {v['callback'].__name__: v['callback'].__wrapped__ for v in app.callback_map.values()}


def test_default_range_starts_after_training_by_time(ready):
    """T10-3 WHY（流程紅隊 M5、G1-xlsx-ui）：預設範圍以前只在「同一份快照」時避開訓練段；另一份涵蓋訓練期的資料會
    預設整份 → 一按就撞上自己的重疊關卡，或把訓練段拿來驗證。改成依時間判斷：只要資料時間涵蓋候選訓練段，就從訓練段
    之後開始到最後一筆（納入整份新資料，不只候選當時的比較段），並說明訓練段之前有幾筆不在預設範圍內。"""
    w, v, root, inputs, c = ready
    setup = _calls(w, root)['setup']
    source = 'candidate:' + c['id']
    _, frame = w.read_snapshot(inputs['snapshot_id'])
    # ① 同一份快照：從訓練段結束後 (W+1) 個取樣間隔開始，到最後一筆
    out = setup(source, inputs['snapshot_id'])
    assert out[3] == frame.timestamp.iloc[140].isoformat() and out[4] == frame.timestamp.iloc[-1].isoformat()
    assert '訓練段之後的全部新資料' in str(out[5]) and '訓練段之前' not in str(out[5])
    # ② 另一份快照、時間涵蓋訓練段（前面多 30 筆）：同樣從訓練段之後開始，並說明之前的 30 筆
    rng = np.random.default_rng(3)
    snap, raw = _later_snapshot(w, rng.normal(size=(300, 3)), start='2026-08-31 23:30')
    out = setup(source, snap['id'])
    assert out[3] == (frame.timestamp.iloc[119] + pd.Timedelta(minutes=21)).isoformat()
    assert out[4] == raw.time.iloc[-1].isoformat()
    assert '訓練段之前的 30 筆' in str(out[5]) and '不能拿候選的訓練資料驗證自己' in str(out[5])
    # ③ 另一份快照、全在訓練段之後：整份
    snap, raw = _later_snapshot(w, rng.normal(size=(100, 3)), start='2026-10-01')
    out = setup(source, snap['id'])
    assert (out[3], out[4]) == (raw.time.iloc[0].isoformat(), raw.time.iloc[-1].isoformat())
    assert '預設驗證整份新資料' in str(out[5])
    # ④ 資料只到訓練段附近、之後沒有新資料：不帶預設，明講
    snap, raw = _later_snapshot(w, rng.normal(size=(131, 3)), start='2026-09-01')
    out = setup(source, snap['id'])
    assert out[3] is None and out[4] is None and '沒有訓練段之後的新資料' in str(out[5])


def test_role_defaults_to_validated_candidate(ready):
    """T10-4 WHY：驗證的是候選，預設卻勾「保留原模型」，很容易把舊模型套上首頁而不自知。"""
    w, v, root, inputs, c = ready
    display = _calls(w, root)['display']
    r = w.validate(v, registry_path=root / 'registry.json', models_dir=root)
    assert display(r['id'])[2] == 'candidate'
    only = w.validate({**v, 'source': 'report:' + inputs['report_id']}, registry_path=root / 'registry.json', models_dir=root)
    assert display(only['id'])[2] == 'reference'


def test_binding_is_labelled_unverified_offline(ready):
    """T10-6 WHY（第三步 Q2 裁決）：資料管理的「套用」不是監控設定裡的現役模型，也沒有通過上線驗收；首頁與確認框
    不醒目標示「離線回播・效能未驗證」，主管會以為這條線已驗證過。"""
    from health_index.deploy import demo
    from frontend import workbench as wb
    w, v, root, inputs, c = ready
    r = w.validate(v, registry_path=root / 'registry.json', models_dir=root)
    plan = preview(w, r, root)
    text = str(ui.preview_view(plan))
    assert '離線回播・效能未驗證' in text and '不是監控設定裡的「現役模型」' in text
    assert '已核對預覽：這是離線回播，效能未驗證，不是現役模型。' in str(ui.layout())
    apply(w, plan, root)
    label = w.asset(root / 'registry.json', 'P')['version_label']
    assert label.startswith('工作區 r1') and '離線回播・效能未驗證' in label
    home = str(wb.overview(demo.assets_overview(str(root / 'registry.json'), str(root), workspace_dir=w.root)))
    assert '離線回播・效能未驗證' in home and '#c2410c' in home


def test_time_regression_preview_needs_ack_to_enable_commit(ready):
    """WHY（T10-5 的畫面那一半）：首頁資料時間會倒退時，預覽要用紅框寫出前後時間，且沒勾「我了解…倒退」就不能按套用。"""
    w, v, root, inputs, c = ready
    _, frame = w.read_snapshot(inputs['snapshot_id'])
    apply(w, preview(w, w.validate(v, registry_path=root / 'registry.json', models_dir=root), root), root)
    short = w.validate({**v, 'end': frame.timestamp.iloc[199].isoformat()}, registry_path=root / 'registry.json', models_dir=root)
    plan = preview(w, short, root)
    text = str(ui.preview_view(plan))
    assert '首頁資料時間會倒退' in text and '台灣時間' in text and 'pg-notice alarm' in text
    allow = _calls(w, root)['allow']
    token = ui.plan_token(plan, ui.selection(short['id'], 'candidate', 'P', None))
    assert allow(token, ['yes'], 'engineer', 'note', []) is True          # 停用
    assert allow(token, ['yes'], 'engineer', 'note', ['yes']) is False    # 勾了才可按
    # 期望值改變（2026-10-07 P0 收尾，使用者裁決「時間倒退須確認，回退同樣適用」）：不可比較（沒有時區）時，原本只提示、
    # 不要求勾選；最終驗收實測回退到沒有時區的原始快照倒退了一個月卻沒被攔下。改為要勾「我已自行核對時間」才能按。
    plan2 = {**plan, 'time_regression': dict(comparable=False, current_end='2026-08-01 00:19:00', new_end=None)}
    assert '無法判斷這次套用會不會讓首頁資料時間倒退' in str(ui.preview_view(plan2))
    token2 = ui.plan_token(plan2, token['selection'])
    assert allow(token2, ['yes'], 'engineer', 'note', []) is True          # 停用
    assert allow(token2, ['yes'], 'engineer', 'note', ['yes']) is False    # 勾了才可按
    assert '我已自行核對時間' in str(ui.ack_options(plan2)) and '倒退到較早' in str(ui.ack_options(plan))


def test_commit_callback_forwards_time_regression_ack(ready):
    """WHY（驗證者變異 M21）：畫面的 commit 要把「我了解首頁資料時間會倒退」勾選結果轉成 approval['ack_time_regression']。
    這一步壞掉時，allow 照樣讓按鈕可按，但使用者勾了確認，所有讓首頁資料時間倒退的套用與回退（包括回退到 r0）都會一律
    失敗；反過來若沒勾也被送成 True，倒退就無聲發生。錯誤訊息的時間要與預覽一樣用台灣時間，不能直接丟 UTC 原值。"""
    w, v, root, inputs, c = ready
    _, frame = w.read_snapshot(inputs['snapshot_id'])
    apply(w, preview(w, w.validate(v, registry_path=root / 'registry.json', models_dir=root), root), root)
    short = w.validate({**v, 'end': frame.timestamp.iloc[199].isoformat()}, registry_path=root / 'registry.json', models_dir=root)
    plan = preview(w, short, root)
    token = ui.plan_token(plan, ui.selection(short['id'], 'candidate', 'P', None))
    assert token['time_regression'] is True
    commit = _calls(w, root)['commit']
    message = str(commit(1, token, short['id'], 'candidate', 'P', None, ['yes'], 'engineer', 'note', [])[0])
    assert '未切換版本' in message and '倒退' in message
    assert '台灣時間' in message and plan['time_regression']['current_end'] not in message
    assert w.head(root / 'registry.json', 'P')['revision'] == 1
    message = str(commit(1, token, short['id'], 'candidate', 'P', None, ['yes'], 'engineer', 'note', ['yes'])[0])
    assert '已套用工作區 r2' in message
    head = w.head(root / 'registry.json', 'P')
    assert head['revision'] == 2 and w.binding(head['binding_id'])['approval']['ack_time_regression'] is True


def test_tv2_rollback_menu_disables_versions_identical_to_the_current_one(ready):
    """T-V2 WHY（畫面流程定稿 §5 V1）：回退選單不能讓人選一個按下去一定被擋的項目——r2 是「回退到 r0」產生的，選單上的 r0
    內容與目前使用中相同，要停用並寫明「內容與目前使用中相同」；內容不同的 r1 照常可選。"""
    w, inputs, root, _, _ = ready
    registry = root / 'registry.json'
    r = w.validate(inputs, registry_path=registry, models_dir=root)
    apply(w, preview(w, r, root), root)
    r0 = w.history(registry, 'P')[-1]
    back = w.prepare_change(registry, root, rollback_id=r0['id'])
    w.commit_change(back['id'], registry, root, dict(actor='engineer', note='back', confirmed=True, ack_time_regression=True))
    history = {b['revision']: b for b in w.history(registry, 'P')}
    options = {o['value']: o for o in _calls(w, root)['current']('P', 0)[1]}
    assert options[history[2]['id']].get('disabled') is True and '目前使用中' in options[history[2]['id']]['label']
    assert options[history[0]['id']].get('disabled') is True and '內容與目前使用中相同' in options[history[0]['id']]['label']
    assert not options[history[1]['id']].get('disabled') and '相同' not in options[history[1]['id']]['label']
    assert '內容與目前使用中相同' in ui.history_label(history[0], history[2]['id'], history[2]['evidence'])
