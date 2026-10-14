"""Guided new-data candidate training; no activation control in this offline workflow."""
from __future__ import annotations

import json
from uuid import uuid4

from dash import Input, Output, State, dcc, html, no_update
import plotly.graph_objects as go

from health_index.deploy.candidate_workspace import CandidateWorkspace
from health_index.deploy.replay_workspace import reason_text

try:
    from frontend import workbench as wb
except ImportError:
    import workbench as wb


def field(label, component, hint=None):
    return html.Div([html.Label(label, htmlFor=component.id), component,
                     html.Small(hint, className='pg-help') if hint else None], className='dm-field')


AXIS_TIME_TITLE = '資料時間（UTC；台灣時間＝UTC＋8 小時）'  # P0 收尾：圖上的時間是 UTC，明講並附換算，不讓人看錯 8 小時
AXIS_NAIVE_TIME_TITLE = '資料時間（資料未標時區）'


def axis_time_title(values, suffix=''):
    """圖表橫軸標題依資料本身決定（P0 收尾驗證回報：內建資料的原始快照沒有時區，橫軸卻寫 UTC 叫人加 8 小時）。

    有任一時間帶時區 → 標 UTC 並附換算；全部沒有時區或只有視窗序號 → 標「資料未標時區」，不猜。"""
    import pandas as pd
    if isinstance(values, pd.Series) and pd.api.types.is_datetime64_any_dtype(values):
        aware = values.dt.tz is not None
    else:
        aware = False
        for v in values:
            if v is None or isinstance(v, (int, float)):
                continue
            try:
                t = pd.Timestamp(v)
            except (TypeError, ValueError):
                continue
            if not pd.isna(t) and t.tzinfo is not None:
                aware = True
                break
    base = AXIS_TIME_TITLE if aware else AXIS_NAIVE_TIME_TITLE
    return base[:-1] + suffix + '）' if suffix else base


def choices(records):
    return [dict(label=f"{r['title']} · {wb.shown_time(r['created_at'], seconds=True)} · {r['id'][:8]}", value=r['id'])
            for r in records]


def auto_reference(report_ids, snapshot_id, current, last_report, *, fresh):
    """「這份資料的原模型檢查報告」要不要自動選（畫面流程定稿 G4 §6 B5-4）。回要寫入的值，或 no_update（不動）。

    report_ids＝這份資料（snapshot_id）的檢查報告 id；last_report＝dm-last-report（{id, snapshot_id}，剛完成或剛按「下一步」
    的那份）；fresh＝這次是 dm-last-report 改變觸發的。
    1. fresh 而且剛完成的那份屬於這份資料 → 選它（剛完成的優先，即使原本選了別份）。
    2. 目前選的仍是這份資料的報告 → 不動（不蓋掉使用者手動選的）。
    3. 剛完成的那份屬於這份資料 → 選它。
    4. 這份資料只有一份報告 → 選它。
    5. 其他（沒有、或多份且不是剛完成的）→ 目前有值就清成 None，沒值就不動；說明由 reference_info 寫。"""
    last = (last_report or {}).get('id') if (last_report or {}).get('snapshot_id') == snapshot_id else None
    last = last if last in report_ids else None
    if fresh and last:
        return no_update if last == current else last
    if current in report_ids:
        return no_update
    if last:
        return last
    if len(report_ids) == 1:
        return report_ids[0]
    return no_update if current is None else None


def reference_placeholder(n_reports):
    """「這份資料的原模型檢查報告」下拉沒選時的提示字。還沒有報告 → 叫人先去檢查；已有報告 → 請選一份（與旁邊
    cw-reference-info「這份資料有 N 份檢查報告，請選一份」說同一件事，不叫人再去做一次檢查）。"""
    return '請選一份檢查報告' if n_reports else '先切換「用原模型檢查」，完成一次檢查'


def time_readout(start, end, compare_start, compare_end):
    """候選時間輸入框的台灣時間對照（P0 收尾，最終驗收：輸入框是 UTC，使用者要自己換算）。空白的欄位不列。"""
    parts = []
    for label, a, b in (('訓練', start, end), ('比較', compare_start, compare_end)):
        if a or b:
            parts.append(f"{label} {wb.shown_time(a) or '（未填）'} ～ {wb.shown_time(b) or '（未填）'}")
    if not parts:
        return ''
    return html.P('換算成台灣時間：' + '；'.join(parts) + '。輸入欄的時間結尾 +00:00 表示 UTC（比台灣時間少 8 小時）；'
                  '也可以直接輸入台灣時間並寫上 +08:00。', className='pg-help')


def plan_inputs(snapshot, report, start, end, compare_start, compare_end):
    return dict(snapshot_id=snapshot, report_id=report, train_start=start, train_end=end,
                compare_start=compare_start, compare_end=compare_end)


def layout():
    return html.Div([
        dcc.Store(id='cw-plan'), dcc.Download(id='cw-download'),
        html.Section([
            html.Div(id='cw-next', role='status'),
            html.H2('③ 用新資料建立候選模型'),
            wb.notice('先試建，確認後再評估是否更換', '候選是待評估的新基準，未啟用。先完成這份資料的原模型檢查，再沿用它的參數與設定建立候選。'),
            html.Ol([html.Li('選原模型報告，帶入建議時間，再看曲線調整。'),
                     html.Li('確認訓練段穩態、產品合格，建立候選。'),
                     html.Li('用較晚資料比較新舊模型，保存結果供工程師審查。')], className='cw-steps'),
            field('這份資料的原模型檢查報告', dcc.Dropdown(id='cw-reference', placeholder=reference_placeholder(0))),
            html.Div(id='cw-reference-info', role='status'),
            wb.button('帶入建議時間', 'cw-suggest'),
            html.Div(id='cw-suggest-message', role='status'),
            html.Div([
                field('訓練開始（含時區）', dcc.Input(id='cw-train-start', type='text')),
                field('訓練結束（含時區）', dcc.Input(id='cw-train-end', type='text')),
                field('比較開始（含時區）', dcc.Input(id='cw-compare-start', type='text')),
                field('比較結束（含時區）', dcc.Input(id='cw-compare-end', type='text')),
            ], className='dm-grid'),
            html.Div(id='cw-time-readout', role='status'),
            html.P('建議時間只按順序分段，不會自動認定合格。訓練必須連續、同產品、同生產段且無缺值；比較段較晚，中間至少隔一個評分窗。', className='pg-help'),
            wb.button('預覽訓練與比較範圍', 'cw-prepare', primary=True),
            html.Div(id='cw-prepare-message', role='status'),
            field('預覽參數', dcc.Dropdown(id='cw-param', placeholder='選擇原模型報告後可選參數')),
            html.Div(id='cw-preview'),
            html.Fieldset([
                html.Legend('確認訓練依據'),
                html.Div([
                    field('候選名稱（選填）', dcc.Input(id='cw-title', placeholder='例如：A 線 9 月候選')),
                    field('核對人姓名／工號', dcc.Input(id='cw-actor')),
                ], className='dm-grid'),
                field('穩態與產品合格的依據', dcc.Textarea(id='cw-note', placeholder='填寫製程紀錄與品檢紀錄的日期、編號，以及本段符合條件的原因。')),
                dcc.Checklist(id='cw-confirm', options=[
                    dict(label='已核對預覽範圍：這段是穩定生產，可代表要監控的正常製程', value='stable'),
                    dict(label='已有產品合格依據，並已排除次級品；不只依曲線平穩判定', value='qualified')], value=[]),
                html.Button('建立候選模型', id='cw-fit', className='pg-button primary', disabled=True),
                html.Div(id='cw-fit-message', role='status'),
            ], className='dm-fieldset cw-approval'),
        ], className='dm-section'),
        html.Section([
            html.H2('④ 比較候選與原模型'),
            field('已保存的候選（本資料版本）', dcc.Dropdown(id='cw-candidate', placeholder='建模成功後自動選取')),
            html.Div(id='cw-candidate-info', role='status'),
            html.Button('用較晚資料比較', id='cw-compare', className='pg-button primary', disabled=True),
            html.Div(id='cw-compare-message', role='status'),
            html.P('比較會載入已保存的兩個模型；不再訓練、不更換現役版本。觸發減少可能是基準變寬，不能直接視為模型較好。', className='pg-help'),
        ], className='dm-section'),
        html.Section([
            html.H2('已保存的新舊比較'),
            field('比較報告（可重開其他資料版本的報告）', dcc.Dropdown(id='cw-comparison', placeholder='比較完成後自動保存')),
            html.Div(id='cw-comparison-body'),
            wb.button('下載比較報告（JSON）', 'cw-export'),
            html.Div(id='cw-export-message', role='status'),
        ], className='dm-section'),
    ], id='cw-panel', style={'display': 'none'})


def plan_message(plan):
    """預覽範圍可用時的說明；3b 起附加強檢查的被動提示（候選依自己的訓練段長度套 D1，設計 §4.2）。
    只在長度不足時出現、條件句，不附任何「改用…」。"""
    text = (f"訓練 {plan['training']['rows']} 列；比較 {plan['comparison']['rows']} 列、{plan['comparison_complete_windows']} 個完整窗。"
            '此處只檢查可運算性，不代表訓練資料已合格。')
    f = plan.get('fwer_forecast') or {}
    if f.get('short'):
        text += (f"依目前長度，若資料前後相依，加強檢查不會開（約需 {f['need_fit']:,} 筆；"
                 f"候選依自己的訓練段長度判斷，不沿用原模型的設定）。")
    return wb.notice('範圍可用，請核對下方曲線與合格依據', text)


def _fwer_role_notes(calibration):
    """比較／驗證報告的加強檢查說明（每個角色一則）：有 D1 判定就用共用說明，舊紀錄寫「規則上線前」。"""
    notes = []
    for key, label in [('reference', '原模型'), ('candidate', '候選模型')]:
        state = calibration.get(key)
        if state is None:
            continue
        notes.append(html.Div([html.Small(label + '：'), wb.fwer_note(state.get('fwer_rule'), half=False,
                                                                      legacy_enabled=state.get('enabled'),
                                                                      policy_snapshot=state.get('policy'))]))
    return notes


def _invalid_notes(report):
    """2026-10 P0-11：無法判讀的時段指名儀表（橘色）；超標被無法判讀時段打斷時醒目揭露（第四步 Q3）。舊報告沒有這些鍵 → 不顯示。"""
    notes = []
    invalid = report['reference_result'].get('invalid_inputs') or report['candidate_result'].get('invalid_inputs')
    if invalid:
        detail = '、'.join(f"{i['source']} {i['windows']} 個時段、共 {i['rows']} 筆" for i in invalid.values())
        notes.append(html.P(f'無法判讀的時段中，儀表無效值造成的有：{detail}（不算健康也不算告警）。',
                            style={'color': '#c2410c', 'fontWeight': 600}))  # 與驗證畫面 warn 同一個橘色
    n = max(report['reference_result'].get('interrupted_by_unavailable', 0), report['candidate_result'].get('interrupted_by_unavailable', 0))
    if n:
        notes.append(wb.notice('有超標被無法判讀的時段打斷', f'有 {n} 個超標時段緊鄰「無法判讀」的時段。無法判讀的時段會把連續告警的'
                               '計數歸零，所以這些超標是否其實持續存在，系統無法判斷；請查看曲線，必要時處理儀表後重新匯入。', 'warning'))
    return notes


def comparison_view(report):
    candidate = report['candidate']; plan = candidate['plan']; summary = report['summary']
    figure = go.Figure()
    for key, label, color in [('reference_result', '原模型', '#64748b'), ('candidate_result', '候選模型', '#2457a7')]:
        groups = {}
        for p in report[key]['points']: groups.setdefault(p['segment'], []).append(p)
        for i, points in enumerate(groups.values()):
            figure.add_trace(go.Scatter(x=[p['timestamp'] for p in points], y=[p['health_index'] for p in points],
                mode='lines+markers', name=label, legendgroup=key, showlegend=i == 0, connectgaps=False,
                line={'color': color}, customdata=[[str(p['raw_alarm']), reason_text(p)] for p in points],  # P0-11：白話
                hovertemplate='%{x}<br>健康度 %{y:.3f}<br>X 觸發 %{customdata[0]}<br>%{customdata[1]}<extra></extra>'))
    figure.update_layout(template='plotly_white', height=370, margin=dict(l=45, r=20, t=55, b=75),
                         yaxis=dict(title='X 健康度（1＝較健康）', range=[0, 1.02]),
                         xaxis=dict(title=axis_time_title(p['timestamp'] for k in ('reference_result', 'candidate_result')
                                                          for p in report[k]['points']), nticks=4, tickangle=0),
                         legend=dict(orientation='h', y=1.12, yanchor='bottom', x=0))
    rows = []
    for key, label in [('reference', '原模型'), ('candidate', '候選模型')]:
        stats = summary[key]
        rate = '無法計算' if stats['raw_alarm_rate'] is None else f"{stats['raw_alarm_rate']:.1%}"
        rows.append(html.Tr([html.Th(label, scope='row'), html.Td(str(stats['raw_alarm_windows'])), html.Td(rate),
                             html.Td(str(stats['persisted_alarm_windows']))]))
    calibration = report.get('calibration', {})
    calibration_notes = []
    for key, label in [('reference', '原模型'), ('candidate', '候選模型')]:
        state = calibration.get(key)
        # P0 收尾（批判 overclaim）：原本未開時寫「沿用設定：未啟用 FWER。」，與上方「候選依自己的訓練段長度判斷，
        # 不沿用原模型的設定」直接矛盾；開不開、為什麼由下方 _fwer_role_notes 說明，這裡只補校準方式（白話、不寫英文代碼）。
        if state is None:
            text = '這份舊報告未保存校準資訊；不能確認校準狀態。'
        elif not state['enabled']:
            text = None
        elif state['split'] is False:
            text = '加強檢查用訓練資料本身校準，不是獨立的比較樣本；誤報率控制不保證。'
        elif state['split'] is None:
            text = '尚無可確認的加強檢查校準狀態。'
        else:
            text = '加強檢查用訓練資料內保留的比較樣本校準；不等同通過上線驗收。'
        if text:
            calibration_notes.append(html.P(f'{label}：{text}', className='pg-help'))
        if state and state['warnings']:
            calibration_notes.append(wb.notice(label + ' 的計算提示', '；'.join(state['warnings']), 'warning'))
    return html.Div([
        html.H3(report['title']),
        wb.fwer_settings_diff_notice(report.get('settings_diff')),  # 3b：兩版加強檢查設定不同 → 最上方醒目黃框
        wb.notice('描述比較已保存' if summary['common_valid_windows'] else '無法比較：沒有共同可判讀的視窗', report['limitations'],
                  'info' if summary['common_valid_windows'] else 'warning'),
        html.P(f"資料：{plan['title']} · {plan['snapshot_id']}"),
        html.P(f"原模型：{plan['reference']['id']} · 候選：{candidate['id']}（此為建立時的比較紀錄）", className='pg-help'),
        html.P(f"訓練 {wb.shown_time(plan['training']['start'])} ～ {wb.shown_time(plan['training']['end'])}（{plan['training']['rows']} 列）；"
               f"比較 {wb.shown_time(plan['comparison']['start'])} ～ {wb.shown_time(plan['comparison']['end'])}"
               f"（{plan['comparison']['rows']} 列）", className='pg-help'),
        html.P(f"共同可判讀 {summary['common_valid_windows']} 窗；判斷不同 {summary['different_decisions']} 窗；"
               f"不可判讀或校準不完整 {summary['unavailable_or_degraded_windows']} 窗；未配對 {summary['unmatched_windows']} 窗。"),
        html.Div(html.Table([html.Thead(html.Tr([html.Th(x, scope='col') for x in ['模型', 'X 觸發窗', '觸發比例', '持續觸發窗']])),
                            html.Tbody(rows)], className='cw-result-table'), className='cw-table-wrap'),
        html.P('比例只使用兩者共同可判讀的相同視窗。健康度相對各自基準，不能跨模型直接判定品質優劣。觸發少不代表較好。', className='pg-help'),
        html.P(f"原模型／候選未納入列數：{report['reference_result']['excluded_rows']}／{report['candidate_result']['excluded_rows']}；"
               f"無法判讀完整窗：{report['reference_result']['unavailable_windows']}／{report['candidate_result']['unavailable_windows']}。", className='pg-help'),
        *_invalid_notes(report),
        dcc.Graph(figure=figure, responsive=True, config={'displaylogo': False}),
        wb.notice('下一步：切換「驗證與使用版本」', '可選另一批資料驗證，或保留原模型只換資料。確認後能套用至首頁的離線回播；真實製程仍需獨立資料與已知異常案例驗收。品質 Y、預測 Ŷ 均未判定。', 'unknown'),
        *calibration_notes,
        *_fwer_role_notes(calibration),
        html.Details([html.Summary('模型指紋、校準狀態與確認依據'),
            html.Pre(json.dumps(dict(reference_sha256=plan['reference']['sha256'], candidate_sha256=candidate['artifact']['sha256'],
                calibration=calibration, approval=candidate.get('approval'), settings=plan.get('settings')),
                ensure_ascii=False, indent=2), className='dm-evidence')]),
    ])


def register(app, *, data_dir):
    def store(): return CandidateWorkspace(data_dir)
    range_ids = ['cw-train-start', 'cw-train-end', 'cw-compare-start', 'cw-compare-end']

    @app.callback(Output('cw-reference', 'options'), Output('cw-candidate', 'options'), Output('cw-comparison', 'options'),
                  Output('cw-reference', 'value'), Output('cw-reference', 'placeholder'),
                  Input('dm-snapshot', 'value'), Input('dm-refresh', 'data'), Input('screen', 'data'),
                  Input('dm-last-report', 'data'), State('cw-reference', 'value'))
    def candidate_catalog(snapshot_id, refresh, screen, last_report=None, current=None, triggered=None):
        # G4 §6 B5-4：剛完成的檢查報告自動選上（auto_reference）；options 與 value 同一次回應（Dropdown 不會清掉值）。
        # 提示字跟著有沒有報告改（reference_placeholder）。triggered 是給測試直接傳的（Dash 不會傳）。
        w = store()
        reports = [r for r in w.reports() if r['snapshot_id'] == snapshot_id]
        refs = [dict(label=f"{r['title']} · 原模型 {r['model_id']} · {wb.shown_time(r['created_at'], seconds=True)}",
                     value=r['id']) for r in reports]
        fresh = 'dm-last-report.data' in (wb.triggered_props() if triggered is None else set(triggered))
        value = auto_reference([r['id'] for r in reports], snapshot_id, current, last_report, fresh=fresh)
        return refs, choices([c for c in w.candidates() if c['snapshot_id'] == snapshot_id]), choices(w.comparisons()), value, \
            reference_placeholder(len(reports))

    @app.callback(Output('cw-reference-info', 'children'), Output('cw-param', 'options'), Output('cw-param', 'value'),
                  Input('cw-reference', 'value'), Input('dm-snapshot', 'value'))
    def reference_info(report_id, snapshot_id):
        if not report_id or not snapshot_id:
            try:
                n = len([r for r in store().reports() if r['snapshot_id'] == snapshot_id]) if snapshot_id else 0
            except Exception:
                n = 0
            if n >= 2:  # G4 §6 B5-4：多份時不猜，說明為什麼沒自動選
                return wb.notice(f'這份資料有 {n} 份檢查報告，請選一份',
                                 '剛完成的檢查會自動選上；這份資料只有一份檢查報告時也會自動選上。其他時候請自己選要沿用哪一份'
                                 '（各份可能用了不同的原模型或核對設定）。'), [], None
            return wb.notice('先選原模型檢查報告', '若沒有選項，請先用原模型檢查上方所選資料，保存報告後再回來。'), [], None
        try:
            report, _, _, _ = store().context(report_id, snapshot_id)
            d = report['declaration']; settings = report['result']['settings']; cols = list(d['feature_map'].values())
            return wb.notice(f"{d['machine']}／{d['product']} · 原模型 {report['model']['id']}",
                f"沿用 {len(cols)} 個參數、每 {d['sample_seconds']:g} 秒取樣、{settings['window']} 筆／窗，"
                f"連續 {settings['persistence_k']} 窗確認。可按「帶入建議時間」開始；模型設定無須重填。"), cols, cols[0]
        except Exception as exc:
            return wb.notice('報告無法使用', str(exc), 'warning'), [], None

    @app.callback(*[Output(i, 'value') for i in range_ids], Output('cw-suggest-message', 'children'),
                  Input('cw-suggest', 'n_clicks'), State('cw-reference', 'value'), State('dm-snapshot', 'value'), prevent_initial_call=True)
    def suggest_times(n, report_id, snapshot_id):
        try:
            p = store().suggest(report_id, snapshot_id)
            return *[p[k] for k in ['train_start', 'train_end', 'compare_start', 'compare_end']], wb.notice('已帶入建議，尚未確認合格', '請按預覽，看曲線並核對生產與品檢紀錄。輸入欄的時間是 UTC（結尾 +00:00，'
                                                                        '比台灣時間少 8 小時），下方有換算成台灣時間的對照。')
        except Exception as exc:  # P1-0：停機門檻衝突時附「設定這條線的停機門檻」按鈕
            return '', '', '', '', html.Div([wb.notice('無法帶入建議', str(exc), 'warning'), wb.stop_gap_fix_button(exc, 'candidate')])

    @app.callback(Output('cw-time-readout', 'children'), *[Input(i, 'value') for i in range_ids])
    def time_hint(start, end, cstart, cend):
        return time_readout(start, end, cstart, cend)

    @app.callback(Output('cw-plan', 'data'), Output('cw-prepare-message', 'children'), Output('cw-confirm', 'value'),
                  Input('cw-prepare', 'n_clicks'), State('dm-snapshot', 'value'), State('cw-reference', 'value'),
                  *[State(i, 'value') for i in range_ids], prevent_initial_call=True)
    def prepare_plan(n, snapshot_id, report_id, start, end, cstart, cend):
        try:
            plan = store().prepare(plan_inputs(snapshot_id, report_id, start, end, cstart, cend))
            return plan['id'], plan_message(plan), []
        except Exception as exc:
            return None, wb.notice('範圍尚不可用', str(exc), 'warning'), []

    @app.callback(Output('cw-plan', 'data', allow_duplicate=True), Output('cw-confirm', 'value', allow_duplicate=True),
                  Output('cw-prepare-message', 'children', allow_duplicate=True),
                  Input('dm-snapshot', 'value'), Input('cw-reference', 'value'), *[Input(i, 'value') for i in range_ids], prevent_initial_call=True)
    def invalidate_plan(*changed):
        return None, [], wb.notice('請重新預覽範圍', '資料或時間已變更；上一次確認已清除。')

    @app.callback(Output('cw-preview', 'children'), Input('cw-plan', 'data'), Input('cw-param', 'value'))
    def preview_plan(plan_id, param):
        if not plan_id or not param: return ''
        try:
            w = store(); plan = w.plan(plan_id); _, frame = w.read_snapshot(plan['snapshot_id'])
            frame = frame[frame.machine_id == plan['declaration']['machine']]
            if param not in plan['declaration']['feature_map'].values(): raise ValueError('參數不在此模型中。')
            figure = go.Figure()
            # Do not draw a line through operation boundaries or missing cadence.
            breaks = frame[['grade_label', 'mode', 'campaign_id']].ne(frame[['grade_label', 'mode', 'campaign_id']].shift()).any(axis=1)
            breaks |= frame.timestamp.diff().dt.total_seconds().sub(plan['declaration']['sample_seconds']).abs().gt(1e-6)
            for i, (_, group) in enumerate(frame.groupby(breaks.cumsum(), sort=False)):
                stride = max(1, len(group) // 3000); sample = group.iloc[::stride]
                figure.add_trace(go.Scatter(x=sample.timestamp, y=sample[param], mode='lines', name=param,
                    legendgroup=param, showlegend=i == 0, line={'color': '#64748b'}, connectgaps=False))
            for key, label, color in [('training', '訓練', '#2457a7'), ('comparison', '比較', '#b7791f')]:
                figure.add_vrect(x0=plan[key]['start'], x1=plan[key]['end'], fillcolor=color, opacity=.13, line_width=1,
                                 annotation_text=label, annotation_position='top left')
            figure.update_layout(template='plotly_white', height=300, margin=dict(l=45, r=20, t=30, b=45),
                xaxis_title=axis_time_title(frame.timestamp), yaxis_title=f"{param} ({plan['snapshot']['mapping']['units'][param]})")
            return [html.P('藍色：只用於建模。金色：只用於新舊比較。圖形可能降採樣，建模與比較使用完整選取資料。', className='pg-help'),
                    dcc.Graph(figure=figure, responsive=True, config={'displaylogo': False})]
        except Exception as exc: return wb.notice('預覽無法讀取', str(exc), 'warning')

    @app.callback(Output('cw-fit', 'disabled'), Input('cw-plan', 'data'), Input('cw-confirm', 'value'),
                  Input('cw-actor', 'value'), Input('cw-note', 'value'))
    def allow_build(plan, confirmed, actor, note):
        return not (plan and set(confirmed or []) == {'stable', 'qualified'} and str(actor or '').strip() and str(note or '').strip())

    @app.callback(Output('cw-fit-message', 'children'), Output('cw-candidate', 'options', allow_duplicate=True),
                  Output('cw-candidate', 'value'), Output('dm-refresh', 'data', allow_duplicate=True),
                  Output('dm-last-candidate', 'data'),
                  Input('cw-fit', 'n_clicks'), State('cw-plan', 'data'),
                  State('dm-snapshot', 'value'), State('cw-reference', 'value'), *[State(i, 'value') for i in range_ids],
                  State('cw-title', 'value'), State('cw-actor', 'value'), State('cw-note', 'value'), State('cw-confirm', 'value'),
                  prevent_initial_call=True, running=wb.busy_controls('candidate_fit'))
    def fit_candidate(n, plan_id, snapshot_id, report_id, start, end, cstart, cend, title, actor, note, confirmed):
        try:
            if not plan_id: raise ValueError('請先預覽訓練與比較範圍。')
            w = store(); approval = dict(actor=actor, note=note, stable='stable' in (confirmed or []), qualified='qualified' in (confirmed or []))
            candidate = w.build_candidate(plan_id, plan_inputs(snapshot_id, report_id, start, end, cstart, cend), approval, title=title)
            return wb.notice('候選已保存，未啟用', '下一步：在下方按「用較晚資料比較」。現役模型不變。'), \
                choices([c for c in w.candidates() if c['snapshot_id'] == snapshot_id]), candidate['id'], uuid4().hex, \
                dict(id=candidate['id'], snapshot_id=snapshot_id)
        except Exception as exc: return wb.notice('候選建立未完成', str(exc), 'warning'), no_update, no_update, uuid4().hex, no_update

    @app.callback(Output('cw-candidate-info', 'children'), Output('cw-compare', 'disabled'),
                  Input('cw-candidate', 'value'), Input('dm-snapshot', 'value'))
    def candidate_info(candidate_id, snapshot_id):
        if not candidate_id: return wb.notice('還沒有選擇候選', '完成上方建模，或選擇先前保存的候選。'), True
        try:
            c = store().candidate(candidate_id)
            if c['snapshot_id'] != snapshot_id: raise ValueError('候選屬於另一資料版本，請重新選擇。')
            calibration = c['calibration']
            rule = calibration.get('fwer_rule')  # 3b：候選依自己的訓練段長度套 D1；舊候選沒有 → 沿用原模型設定的舊說明
            warning = list(calibration['warnings'])  # P0 收尾：開不開由下方 fwer_note 說明（舊候選也有），不再寫英文舊字
            if calibration['enabled'] and not calibration['split']: warning.append('加強檢查用訓練資料本身校準，不是獨立的比較樣本。')
            return [wb.notice(c['title'] + ' · 候選建立紀錄', '建立時不自動啟用。現在是否使用，請到「驗證與使用版本」查看產線版本紀錄。'),
                    wb.fwer_note(rule, half=False, legacy_enabled=calibration['enabled'],
                                 policy_snapshot=calibration.get('policy')),
                    html.P('；'.join(warning), className='pg-help') if warning else None,
                    html.P(f"固定比較時間：{wb.shown_time(c['plan']['comparison']['start'])} ～ "
                           f"{wb.shown_time(c['plan']['comparison']['end'])}", className='pg-help')], False
        except Exception as exc: return wb.notice('候選無法使用', str(exc), 'warning'), True

    @app.callback(Output('cw-compare-message', 'children'), Output('cw-comparison', 'options', allow_duplicate=True),
                  Output('cw-comparison', 'value'), Output('dm-refresh', 'data', allow_duplicate=True),
                  Output('dm-last-candidate', 'data', allow_duplicate=True),
                  Input('cw-compare', 'n_clicks'), State('cw-candidate', 'value'),
                  State('dm-snapshot', 'value'), prevent_initial_call=True, running=wb.busy_controls('candidate_compare'))
    def compare_candidate(n, candidate_id, snapshot_id):
        try:
            w = store(); candidate = w.candidate(candidate_id)
            if candidate['snapshot_id'] != snapshot_id: raise ValueError('候選與目前資料版本不同，請重新選擇。')
            report = w.compare(candidate_id)
            return (html.Div([wb.notice('比較已保存', '下方結果只描述差異；沒有自動評定較佳模型或啟用。'),
                              wb.next_buttons('compare', ref=candidate_id, snapshot=candidate['snapshot_id'])]),
                    choices(w.comparisons()), report['id'], uuid4().hex,
                    dict(id=candidate_id, snapshot_id=candidate['snapshot_id']))
        except Exception as exc: return wb.notice('比較未完成', str(exc), 'warning'), no_update, no_update, uuid4().hex, no_update

    @app.callback(Output('cw-comparison-body', 'children'), Input('cw-comparison', 'value'))
    def display_comparison(identity):
        if not identity: return wb.notice('還未選擇比較報告', '完成比較後自動顯示，或選擇已保存報告；重開不會重算。')
        try: return comparison_view(store().comparison(identity))
        except Exception as exc: return wb.notice('報告無法讀取', str(exc), 'warning')

    @app.callback(Output('cw-download', 'data'), Output('cw-export-message', 'children'), Input('cw-export', 'n_clicks'),
                  State('cw-comparison', 'value'), prevent_initial_call=True)
    def download_comparison(n, identity):
        try:
            report = store().comparison(identity)
            return dcc.send_string(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), f'comparison-{identity}.json'), ''
        except Exception as exc: return no_update, wb.notice('無法下載', str(exc), 'warning')
