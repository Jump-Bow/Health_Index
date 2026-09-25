"""WHY: operators must see what changes and must not mistake engineering checks for acceptance."""
from dash import Dash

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
