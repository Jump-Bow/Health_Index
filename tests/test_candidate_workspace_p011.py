"""P0-11b：候選建模遇到儀表無效值（第四步，與第三步介面的接線）。

WHY：訓練段含無效值時以前只說「訓練資料有缺值或非有限值」，工程師不知道是哪支儀表、哪幾列、要改從哪裡開始；
自動建議的訓練範圍還可能剛好包含無效值，按「建議 → 預覽」就被擋，來回空轉。比較畫面也不能露出英文代碼。
"""
import pytest

from health_index.deploy.candidate_workspace import CandidateWorkspace
from p011_fixtures import declaration, declared, fast_config, fx3_clean, fx3_frame, fx3_model, utc


def _workspace(tmp_path, values=None):
    _, registry = fx3_model(tmp_path, fast_config())
    w = CandidateWorkspace(tmp_path / 'ws')
    f = fx3_frame(values)
    rec = w.create_snapshot(w.upload('fx3.csv', f.to_csv(index=False).encode())['id'], declared(), title='FX3')
    report = w.evaluate(rec['id'], registry, tmp_path, 'v1', declaration())
    return w, rec, report


def _inputs(rec, report, train=(0, 149), compare=(171, 299)):
    return dict(report_id=report['id'], snapshot_id=rec['id'], train_start=utc(train[0]), train_end=utc(train[1]),
                compare_start=utc(compare[0]), compare_end=utc(compare[1]))


def test_candidate_training_with_declared_invalid_is_blocked_with_rows_and_restart(tmp_path):
    """WHY：擋的條件不變（不補值、不刪列拼接），但訊息要指名儀表、筆數、原檔列，並建議可以改從哪裡開始；避開之後可以建立。"""
    w, rec, report = _workspace(tmp_path)
    with pytest.raises(ValueError) as exc:
        w.prepare(_inputs(rec, report, train=(100, 239), compare=(261, 299)))
    text = str(exc.value)
    assert 'PRES 5 筆' in text and '原檔列 232–236' in text
    assert '依宣告' in text and '代碼' in text
    assert '2026-09-01 11:55（台灣時間）' in text and '2026-09-01T03:55:00+00:00' in text
    assert '不補值' in text
    assert w.prepare(_inputs(rec, report))['training']['rows'] == 150


def test_suggest_never_proposes_range_with_invalid_rows(tmp_path):
    """WHY：建議的訓練範圍拿去預覽一定要能過，避免「建議 → 被擋」的來回；含無效值的列視為斷點。"""
    v = fx3_clean(); v[50:55, 2] = -9999
    w, rec, report = _workspace(tmp_path, v)
    s = w.suggest(report['id'], rec['id'])
    plan = w.prepare(dict(report_id=report['id'], snapshot_id=rec['id'], **{k: s[k] for k in
                          ('train_start', 'train_end', 'compare_start', 'compare_end')}))
    assert plan['training']['source_rows'][0] >= 57  # 第 50–54 筆（原檔列 52–56）之後才開始


def test_comparison_hover_shows_chinese_reason_with_instrument(tmp_path):
    """WHY：候選比較曲線 hover 的原因欄不能出現英文代碼 nonfinite_input，要寫哪支儀表幾筆無效值。"""
    from frontend.candidate_workspace import comparison_view
    from health_index.deploy.candidate_workspace import CandidateWorkspace as _  # noqa: F401
    w, rec, report = _workspace(tmp_path)
    inputs = _inputs(rec, report)
    candidate = w.build_candidate(w.prepare(inputs)['id'], inputs,
                                  dict(actor='engineer', stable=True, qualified=True, note='依操作紀錄與品檢'))
    comparison = w.compare(candidate['id'])
    view = comparison_view(comparison)
    graph = _graph(view)
    reasons = [row[1] for trace in graph.figure.data for row in trace.customdata]
    assert any('PRES 5 筆無效值（原檔列 232–236）' in r for r in reasons)
    assert not any('nonfinite_input' in r for r in reasons)
    assert 'PRES' in str(view) and 'nonfinite_input' not in str(view)


def _graph(node):
    from dash import dcc
    if isinstance(node, dcc.Graph):
        return node
    children = getattr(node, 'children', None)
    for child in children if isinstance(children, (list, tuple)) else [children]:
        hit = _graph(child) if child is not None else None
        if hit is not None:
            return hit
    return None
