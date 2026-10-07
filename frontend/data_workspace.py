"""External-data workbench. Presentation only; scoring and persistence live in deploy."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, ctx, dash_table, dcc, html, no_update

from health_index.deploy.data_workspace import DataWorkspace, MAX_BYTES, read_model_catalog
from health_index.deploy.bundle import load

try:
    from frontend import workbench as wb
    from frontend import candidate_workspace as cw
    from frontend import replay_workspace as rw
except ImportError:
    import workbench as wb
    import candidate_workspace as cw
    import replay_workspace as rw


def _field(label, component, help_text=None):
    return html.Div([html.Label(label, htmlFor=component.id), component,
                     html.Small(help_text, className='pg-help') if help_text else None], className='dm-field')


def _select(id, options=None, **kwargs):
    return dcc.Dropdown(id=id, options=options or [], **kwargs)


def _table(id, columns, **kwargs):
    return dash_table.DataTable(id=id, columns=columns, data=[], page_size=12,
        style_table={'overflowX': 'auto', 'width': '100%'}, style_cell={'textAlign': 'left', 'fontFamily': 'inherit',
        'fontSize': '14px', 'padding': '10px', 'minWidth': '110px', 'whiteSpace': 'normal', 'height': 'auto'},
        style_header={'fontWeight': 600, 'backgroundColor': '#f2f5f9'},
        style_data_conditional=[{'if': {'state': state}, 'backgroundColor': '#edf4ff', 'border': '1px solid #2457a7'}
                                for state in ('active', 'selected')], **kwargs)


def layout():
    return html.Div([
        dcc.Store(id='dm-upload-id'), dcc.Store(id='dm-parsed'), dcc.Store(id='dm-refresh'),
        dcc.Store(id='dm-model-info'), dcc.Download(id='dm-download'),
        wb.notice('換資料：檢查 → 視需要建立候選 → 驗證與選擇使用版本', '匯入與檢查不會重訓或自動啟用。完成工程驗證並預覽確認後，才會切換首頁的離線回播資料與模型。'),
        html.P('支援連續 X 模型的資料檢查、候選建模、工程驗證與回退。真實製程效能、Y 品質與批次模型不在此流程中。', className='pg-help'),
        html.Div(id='dm-catalog-message', role='status'),
        html.Details([html.Summary('① 加入另一份資料'),
            html.Fieldset([
                dcc.Upload(id='dm-upload', children=html.Div(['拖曳 CSV／XLSX 到此，或 ', html.Strong('選擇檔案')]),
                           multiple=False, max_size=MAX_BYTES, accept='.csv,.xlsx', className='dm-upload'),
                dcc.Loading(html.Div(id='dm-upload-message', role='status')),
                html.Div([
                    _field('Excel 工作表', _select('dm-sheet', placeholder='Excel 請先選工作表')),
                    _field('表頭所在列', dcc.Input(id='dm-header', type='number', value=1, min=1, max=50, step=1)),
                    _field('CSV 編碼', _select('dm-encoding', ['utf-8-sig', 'big5', 'cp950'], value='utf-8-sig', clearable=False)),
                    _field('CSV 分隔符', _select('dm-delimiter', [{'label': '逗號', 'value': ','}, {'label': '分號', 'value': ';'},
                        {'label': 'Tab', 'value': '\t'}], value=',', clearable=False)),
                ], className='dm-grid'),
                wb.button('讀取欄位與預覽', 'dm-parse', primary=True),
                html.Div(id='dm-parse-message', role='status'),
                html.Div(id='dm-preview'),
                html.H3('確認資料的意義'),
                html.Div([
                    _field('資料版本名稱', dcc.Input(id='dm-title', type='text', placeholder='例如：A 線 9 月資料')),
                    _field('時間欄位', _select('dm-time', placeholder='必選真實採樣時間'),
                           '使用 YYYY-MM-DD HH:mm:ss，例如 2026-09-01 08:30:00；Excel 原生日期時間也可。'),
                    _field('原始時間的時區', dcc.Input(id='dm-timezone', value='Asia/Taipei'), '已帶時區的時間會換算成 UTC 保存。'),
                    _field('預期取樣間隔（秒）', dcc.Input(id='dm-cadence', type='number', min=.001, value=60)),
                    _field('機台欄位（有多台時必選）', _select('dm-machine-col', placeholder='沒有欄位時填右方固定值')),
                    _field('整份資料的固定機台', dcc.Input(id='dm-machine-fixed', placeholder='例如：LINE-01')),
                    _field('產品欄位（有換產品時必選）', _select('dm-product-col', placeholder='沒有欄位時填右方固定值')),
                    _field('整份資料的固定產品', dcc.Input(id='dm-product-fixed', placeholder='例如：產品 A')),
                    _field('操作模式欄位', _select('dm-mode-col', placeholder='steady / transition / maintenance')),
                    _field('無模式欄位時，這份資料的模式', _select('dm-mode-fixed', [
                        {'label': '已確認是穩定生產', 'value': 'steady'}, {'label': '轉換期間', 'value': 'transition'},
                        {'label': '停機／維修', 'value': 'maintenance'}], placeholder='請確認，無預設值')),
                ], className='dm-grid'),
                html.Details([html.Summary('生產段與檢驗欄位（選填）'), html.Div([
                    _field('生產段／campaign 欄位', _select('dm-campaign-col', placeholder='未提供時仍依產品與缺口切段')),
                    _field('品質量測 Y 欄位（只保留原檔，不評分）', _select('dm-y-col', placeholder='選出以避免誤當成 X')),
                ], className='dm-grid')]),
                _field('製程參數 X', _select('dm-features', multi=True, placeholder='選擇要保存的製程參數'),
                       '不要選時間、識別碼或實驗室品質 Y；缺值會保留並標示無法判讀。'),
                html.P('填寫各參數的實際單位。只有無因次資料才填 unitless。', className='pg-help'),
                _table('dm-units', [{'name': '原始參數欄', 'id': 'source', 'editable': False},
                                    {'name': '資料單位（點選儲存格填寫）', 'id': 'unit', 'editable': True}], editable=True),
                wb.button('保存資料版本', 'dm-save', primary=True),
                html.Div(id='dm-save-message', role='status'),
            ], id='dm-import-fields', className='dm-fieldset')], id='dm-import-section', open=True, className='dm-section'),
        html.Section([
            html.H2('② 查看已保存的資料'),
            _field('選擇資料版本', _select('dm-snapshot', placeholder='保存後會自動選取，也可重開歷史版本')),
            html.Div(id='dm-snapshot-info'),
            _field('要看的參數', _select('dm-curve-param', placeholder='選擇曲線')),
            html.P('曲線依資料時間顯示；長序列僅圖形降採樣，評分使用全部資料。', className='pg-help'),
            dcc.Graph(id='dm-curve', figure=go.Figure(), responsive=True, config={'displaylogo': False}),
        ], className='dm-section', id='dm-source-preview'),
        html.Section([
            html.H2('接下來要做什麼？'),
            dcc.RadioItems(id='dm-action', options=[
                dict(label='用原模型檢查｜看這份資料是否有偏移', value='check'),
                dict(label='建立候選並比較｜試用這份資料建立新基準', value='candidate'),
                dict(label='驗證與使用版本｜換資料、啟用或回退首頁版本', value='validate')],
                value='check', className='cw-action-choice'),
        ], className='dm-section'),
        html.Section([
            html.H2('③ 用既有模型檢查'),
            html.Fieldset([
                _field('已保存的連續模型版本', _select('dm-model', placeholder='先選擇模型，包含可用歷史版本')),
                html.Div(id='dm-model-message', role='status'),
                html.Div([
                    _field('本次檢查機台', _select('dm-eval-machine')),
                    _field('本次檢查產品', _select('dm-eval-product')),
                    _field('模型訓練時的取樣間隔（秒）', dcc.Input(id='dm-model-cadence', type='number', min=.001)),
                    _field('視窗起算時間（含時區）', dcc.Input(id='dm-anchor', type='text'), '核對後請固定使用同一起點，避免換檔改變切窗。'),
                ], className='dm-grid'),
                _table('dm-feature-map', [{'name': '模型參數', 'id': 'model', 'editable': False},
                    {'name': '來源資料欄', 'id': 'source', 'presentation': 'dropdown', 'editable': True},
                    {'name': '模型訓練時的單位', 'id': 'unit', 'editable': True}], editable=True),
                html.P('舊模型未保存完整單位與取樣契約。以下核對是工程師聲明；本版不自動換算單位或重取樣。', className='pg-help'),
                html.Div([
                    _field('核對人姓名／工號', dcc.Input(id='dm-actor', type='text')),
                    _field('核對依據', dcc.Textarea(id='dm-note', placeholder='例如：依模型建置紀錄核對位號、量項、單位、產品與採樣周期。')),
                ], className='dm-grid'),
                dcc.Checklist(id='dm-confirm', options=[{'label': '已核對機台／產品適用範圍、參數定義、單位、取樣間隔與視窗起點', 'value': 'confirmed'}], value=[]),
                wb.button('用所選模型檢查', 'dm-evaluate', primary=True),
                html.Div(id='dm-eval-message', role='status'),
            ], id='dm-eval-fields', className='dm-fieldset'),
        ], className='dm-section', id='dm-existing'),
        html.Section([
            html.H2('已保存的檢查報告'),
            _field('選擇報告', _select('dm-report', placeholder='檢查完成後自動保存；重新開啟不會重算')),
            dcc.Loading(html.Div(id='dm-report-body')),
            wb.button('下載這份報告（JSON）', 'dm-export'),
            html.Div(id='dm-export-message', role='status'),
        ], className='dm-section', id='dm-existing-reports'),
        cw.layout(),
        rw.layout(),
        html.Details([html.Summary('最近的執行紀錄與保存位置'), html.Div(id='dm-jobs'), html.Code(id='dm-storage'),
            html.P('中斷工作保留「未完成」紀錄；本版不自動續跑，重新執行會建立新請求。', className='pg-help')], className='dm-section'),
    ], className='dm-workspace')


def validate_preview(parsed, upload_id, parse):
    if not parsed or parsed.get('upload_id') != upload_id or parsed.get('parse') != parse:
        raise ValueError('檔案或解析設定已變更，請重新讀取預覽後再保存。')


def validate_model_selection(info, model_id, snapshot_id):
    if not info or info.get('id') != model_id or info.get('snapshot_id') != snapshot_id:
        raise ValueError('資料或模型選取已變更，請等對應欄位載入後重新核對。')


def snapshot_choices(records):
    return [dict(label=f"{s['title']} · {s['summary']['rows']:,} 列 · {s['id'][:8]}", value=s['id']) for s in records]


def report_choices(records):
    return [dict(label=f"{r['title']} · {r['model_id']} · {r['created_at'][:19]}", value=r['id']) for r in records]


def report_view(report):
    result, rec, model = report['result'], report['snapshot'], report['model']
    labels = {'unavailable': ('無法判斷', 'unknown'), 'attention': ('X 需要確認', 'warning'),
              'partial': ('部分資料未評；有效窗未觸發', 'warning'), 'not_triggered': ('X 本次未觸發', 'info')}
    title, tone = labels[result['status']]
    figure = go.Figure()
    grouped = {}
    for point in result['points']:
        grouped.setdefault(point['segment'], []).append(point)
    for i, points in enumerate(grouped.values()):
        figure.add_trace(go.Scatter(x=[p['timestamp'] for p in points], y=[p['health_index'] for p in points], mode='lines+markers',
            name='X 健康度', legendgroup='x', showlegend=i == 0, connectgaps=False, line={'color': '#2457a7'},
            marker={'color': ['#b42332' if p['raw_alarm'] else '#2457a7' for p in points]},
            customdata=[[p['status'], p['source_rows'][0], p['source_rows'][-1]] for p in points],
            hovertemplate='%{x}<br>健康度 %{y:.3f}<br>%{customdata[0]}<br>原列 %{customdata[1]}–%{customdata[2]}<extra></extra>'))
    figure.update_layout(template='plotly_white', height=330, margin=dict(l=45, r=20, t=20, b=45),
                         yaxis=dict(title='X 健康度（1＝較健康）', range=[0, 1.02]), xaxis_title='資料時間（UTC）')
    d = report['declaration']
    return html.Div([
        html.H3(report['title']), wb.notice(title, report['limitations'], tone),
        html.P(f"{model['display_name']} · 模型 {model['id']}（v{model['version']}） · {d['machine']}／{d['product']}"),
        html.P(f"資料 {rec['id']} · {rec['summary']['start']} ～ {rec['summary']['end']}", className='pg-help'),
        html.Div([html.Div([html.Small(label), html.Strong(str(value))], className='pg-metric') for label, value in (
            ('可評時間窗', result['valid_windows']), ('X 觸發窗', result['raw_alarm_windows']),
            ('持續觸發窗', result['persisted_alarm_windows']), ('未納入列數', result['excluded_rows']))], className='pg-metrics'),
        wb.notice('品質未判定', '這份報告只檢查 X；Y、Ŷ、G1／G2／G3 尚未評估。零觸發不代表產品合格。', 'unknown'),
        html.P(f"另有 {result['unavailable_windows']} 個完整視窗因資料無效而無法判讀。", className='pg-help'),
        wb.segment_rule_note(result),
        dcc.Graph(figure=figure, responsive=True, config={'displaylogo': False}),
        html.Details([html.Summary('核對紀錄與分段原因'),
            html.P(f"核對人：{d['actor']}；依據：{d['note']}"),
            html.P('語意相容性：工程師聲明，非系統自動認證。', className='pg-help'),
            html.Pre(json.dumps(dict(settings=result['settings'], segments=result['segments'], model_sha256=model['sha256']),
                                ensure_ascii=False, indent=2), className='dm-evidence')]),
    ])


def model_options(catalog):
    """原模型下拉選項。待啟用版本（2026-10 第三步 3c）列出但不能選：還沒通過啟用關卡，不能當原模型（D2）。"""
    def label(m):
        if m.get('superseded_by'):  # 較新的已是現役：永遠不能啟用，不寫「請先啟用」（3c 驗證者）
            return f"{m['display_name']} · v{m['version']}（待啟用；較新的 v{m['superseded_by']} 已是現役，這個版本不能再啟用）"
        if m.get('is_pending'):
            return f"{m['display_name']} · v{m['version']}（待啟用，請先在監控設定啟用）"
        return f"{m['display_name']} · v{m['version']}" + ('（原登錄版本）' if m['is_current'] else '（歷史版本）')
    return [dict(label=label(m), value=m['id'], disabled=bool(m.get('is_pending'))) for m in catalog]


def register(app, *, data_dir, registry_path, models_dir):
    cw.register(app, data_dir=data_dir)
    rw.register(app, data_dir=data_dir, registry_path=registry_path, models_dir=models_dir)
    def store():
        return DataWorkspace(data_dir)

    @app.callback(Output('dm-existing', 'style'), Output('dm-existing-reports', 'style'), Output('cw-panel', 'style'),
                  Input('dm-action', 'value'))
    def choose_action(action):
        hidden = {'display': 'none'}
        if action == 'validate': return hidden, hidden, hidden
        return (hidden, hidden, {}) if action == 'candidate' else ({}, {}, hidden)

    @app.callback(Output('dm-upload-id', 'data'), Output('dm-sheet', 'options'), Output('dm-sheet', 'value'),
                  Output('dm-upload-message', 'children'), Input('dm-upload', 'contents'), State('dm-upload', 'filename'),
                  prevent_initial_call=True, running=[(Output('dm-parse', 'disabled'), True, False),
                                                       (Output('dm-parse', 'children'), '正在接收檔案…', '讀取欄位與預覽')])
    def receive(contents, filename):
        if not contents:
            return no_update, no_update, no_update, no_update
        try:
            if len(contents) > MAX_BYTES * 4 // 3 + 1024:
                raise ValueError('檔案超過 10 MB，請分批匯入。')
            payload = base64.b64decode(contents.split(',', 1)[1], validate=True)
            rec = store().upload(filename, payload)
            return rec['id'], rec['sheets'], None, wb.notice('檔案已接收，尚未成為可評資料', f"{rec['filename']}；請確認解析設定後按「讀取欄位與預覽」。")
        except Exception as exc:
            return None, [], None, wb.notice('檔案無法讀取', str(exc), 'warning')

    @app.callback(Output('dm-parsed', 'data'), Output('dm-preview', 'children'), Output('dm-parse-message', 'children'),
                  Input('dm-parse', 'n_clicks'), State('dm-upload-id', 'data'), State('dm-sheet', 'value'),
                  State('dm-header', 'value'), State('dm-encoding', 'value'), State('dm-delimiter', 'value'), prevent_initial_call=True)
    def parse_file(n, upload_id, sheet, header, encoding, delimiter):
        if not n:
            return (no_update,) * 3
        try:
            if not upload_id:
                raise ValueError('請先選擇檔案，等「檔案已接收」出現後再讀取預覽。')
            options = dict(sheet=sheet, header_row=header, encoding=encoding, delimiter=delimiter)
            frame = store().read_upload(upload_id, **options)
            columns = list(frame.columns)
            preview = dash_table.DataTable(data=frame.head(8).fillna('').astype(str).to_dict('records'),
                columns=[dict(name=c, id=c) for c in columns], style_table={'overflowX': 'auto'},
                style_cell={'textAlign': 'left', 'padding': '8px', 'fontSize': '13px', 'maxWidth': '200px', 'overflow': 'hidden'})
            numeric = [c for c in columns if pd.api.types.is_numeric_dtype(frame[c])]
            return dict(upload_id=upload_id, parse=options, columns=columns, numeric=numeric), preview, wb.notice('預覽已就緒', f'{len(frame):,} 列、{len(columns)} 欄；以下顯示前 8 列，請繼續確認資料意義。')
        except Exception as exc:
            return None, '', wb.notice('解析失敗', str(exc), 'warning')

    role_ids = ['dm-time', 'dm-machine-col', 'dm-product-col', 'dm-mode-col', 'dm-campaign-col', 'dm-y-col', 'dm-features']
    @app.callback([Output(id, 'options') for id in role_ids] + [Output('dm-time', 'value'), Output('dm-machine-col', 'value'),
        Output('dm-product-col', 'value'), Output('dm-features', 'value')], Input('dm-parsed', 'data'))
    def columns(parsed):
        names = (parsed or {}).get('columns', [])
        pick = lambda choices: next((c for c in names if c.lower() in choices), None)
        return [names] * len(role_ids) + [pick(['time', 'timestamp', '時間']), pick(['machine', 'machine_id']),
               pick(['product', 'grade_label']), []]

    @app.callback(Output('dm-units', 'data'), Input('dm-features', 'value'), State('dm-units', 'data'))
    def units(features, old):
        previous = {r['source']: r.get('unit', '') for r in old or []}
        return [dict(source=c, unit=previous.get(c, '')) for c in features or []]

    @app.callback(Output('dm-save-message', 'children'), Output('dm-snapshot', 'value'), Output('dm-refresh', 'data'),
        Output('dm-snapshot', 'options', allow_duplicate=True),
        Input('dm-save', 'n_clicks'), State('dm-parsed', 'data'), State('dm-upload-id', 'data'),
        *[State(id, prop) for id, prop in [('dm-sheet','value'),('dm-header','value'),('dm-encoding','value'),('dm-delimiter','value'),
          ('dm-title','value'),('dm-time','value'),('dm-timezone','value'),('dm-cadence','value'),('dm-machine-col','value'),
          ('dm-machine-fixed','value'),('dm-product-col','value'),('dm-product-fixed','value'),('dm-mode-col','value'),
          ('dm-mode-fixed','value'),('dm-campaign-col','value'),('dm-y-col','value'),('dm-features','value'),('dm-units','data')]],
        prevent_initial_call=True, running=[(Output('dm-import-fields', 'disabled'), True, False)])
    def save_snapshot(n, parsed, upload_id, sheet, header, encoding, delimiter, title, time, zone, cadence, machine_col,
                      machine, product_col, product, mode_col, mode, campaign_col, y_col, features, unit_rows):
        if not n:
            return (no_update,) * 4
        try:
            parse = dict(sheet=sheet, header_row=header, encoding=encoding, delimiter=delimiter)
            validate_preview(parsed, upload_id, parse)
            spec = dict(timestamp=time, timezone=zone, sample_seconds=cadence, machine_column=machine_col, machine=machine,
                        product_column=product_col, product=product, mode_column=mode_col, mode=mode,
                        campaign_column=campaign_col, y_column=y_col, features=features,
                        units={r['source']: str(r.get('unit') or '').strip() for r in unit_rows or []})
            rec = store().create_snapshot(upload_id, spec, title=title, **parse)
            return wb.notice('資料版本已保存', '可往下查看時間曲線，再選既有模型檢查。再次匯入相同內容與設定會沿用同一版本。'), rec['id'], uuid4().hex, snapshot_choices(store().snapshots())
        except Exception as exc:
            return wb.notice('尚未保存', str(exc), 'warning'), no_update, no_update, no_update

    @app.callback(Output('dm-snapshot', 'options'), Output('dm-model', 'options'), Output('dm-report', 'options'),
        Output('dm-catalog-message', 'children'), Output('dm-jobs', 'children'), Output('dm-storage', 'children'),
        Input('screen', 'data'), Input('dm-refresh', 'data'), Input('registry-refresh', 'data'))
    def catalogs(screen, refresh, registry_refresh):
        if screen != 'data':
            return (no_update,) * 6
        try:
            workspace = store()
            sources = snapshot_choices(workspace.snapshots())
            reports = report_choices(workspace.reports())
            try:
                models = model_options(read_model_catalog(registry_path, models_dir))
                message = '' if models else wb.notice('目前沒有可選的連續模型', '資料仍可匯入與看曲線。候選建模須先有連續模型檢查報告以沿用設定；不能把批次報告直接當連續模型。', 'unknown')
            except Exception as exc:
                models, message = [], wb.notice('模型名冊需要確認', str(exc), 'warning')
            labels = {'running': '未完成／執行中', 'failed': '失敗', 'complete': '完成'}
            jobs = html.Ul([html.Li(f"{j['created_at'][:19]} · {labels[j['status']]} · {j['error'] or j['result_id'] or j['id']}") for j in workspace.jobs()])
            return sources, models, reports, message, jobs, str(Path(data_dir).resolve())
        except Exception as exc:
            return [], [], [], wb.notice('資料工作區無法讀取', str(exc), 'warning'), '', str(data_dir)

    @app.callback(Output('dm-snapshot-info', 'children'), Output('dm-curve-param', 'options'), Output('dm-curve-param', 'value'),
                  Output('dm-eval-machine', 'options'), Output('dm-eval-machine', 'value'),
                  Output('dm-eval-product', 'options'), Output('dm-eval-product', 'value'), Input('dm-snapshot', 'value'))
    def selected_snapshot(snapshot_id):
        if not snapshot_id:
            return '', [], None, [], None, [], None
        try:
            rec, _ = store().read_snapshot(snapshot_id); summary = rec['summary']; features = rec['mapping']['features']
            info = wb.notice(rec['title'], f"{summary['rows']:,} 列 · {summary['start']} ～ {summary['end']} · "
                f"取樣間隔 {summary['sample_seconds']:g} 秒 · 時間間隔不連續 {summary['cadence_breaks']} 處"
                "（中斷達停機門檻才切段，較短的掉筆不切段） · "
                f"無效 X 儲存格 {sum(summary['invalid_x'].values())} 個。原始檔保留；尚未判定品質。")
            return info, features, features[0], summary['machines'], summary['machines'][0], summary['products'], summary['products'][0]
        except Exception as exc:
            return wb.notice('資料版本無法讀取', str(exc), 'warning'), [], None, [], None, [], None

    @app.callback(Output('dm-curve', 'figure'), Input('dm-snapshot', 'value'), Input('dm-curve-param', 'value'))
    def curve(snapshot_id, param):
        figure = go.Figure()
        if snapshot_id and param:
            try:
                rec, frame = store().read_snapshot(snapshot_id)
                if param not in rec['mapping']['features']:
                    return figure
                for machine, group in frame.groupby('machine_id', sort=False):
                    # Plot only; scoring still consumes every complete input window.
                    stride = max(1, len(group) // 2500)
                    sampled = group.iloc[::stride]
                    figure.add_trace(go.Scatter(x=sampled.timestamp, y=sampled[param], name=machine, mode='lines'))
                figure.update_layout(yaxis_title=f"{param} ({rec['mapping']['units'][param]})")
            except Exception as exc:
                figure.add_annotation(text=str(exc), showarrow=False)
        figure.update_layout(template='plotly_white', height=300, margin=dict(l=45, r=20, t=45, b=45),
                             xaxis=dict(title='資料時間（UTC）', rangeslider=dict(visible=True, thickness=.12)))
        return figure

    @app.callback(Output('dm-model-info', 'data'), Output('dm-model-message', 'children'), Output('dm-feature-map', 'data'),
                  Output('dm-feature-map', 'dropdown'), Output('dm-model-cadence', 'value'), Output('dm-anchor', 'value'),
                  Output('dm-confirm', 'value'), Input('dm-model', 'value'), Input('dm-snapshot', 'value'))
    def model_mapping(model_id, snapshot_id):
        empty = (None, '', [], {}, None, '', [])
        if not model_id or not snapshot_id:
            return empty
        try:
            workspace = store(); rec, _ = workspace.read_snapshot(snapshot_id)
            entry = next(m for m in read_model_catalog(registry_path, models_dir) if m['id'] == model_id)
            raw = Path(entry['artifact_path']).read_bytes()
            bundle = load(entry['artifact_path'])
            if hashlib.sha256(Path(entry['artifact_path']).read_bytes()).digest() != hashlib.sha256(raw).digest():
                raise ValueError('模型在讀取時改變，請重新選擇。')
            digest = hashlib.sha256(raw).hexdigest()
            previous = None
            for saved in workspace.reports():
                if saved['model_id'] == model_id:
                    report = workspace.report(saved['id'])
                    if report['model']['sha256'] == digest:
                        previous = report['declaration']; break
            previous = previous or {}
            features = rec['mapping']['features']
            rows = [dict(model=c, source=previous.get('feature_map', {}).get(c, c if c in features else None),
                         unit=previous.get('model_units', {}).get(c, '')) for c in bundle.x_columns]
            for row in rows:
                if row['source'] not in features: row['source'] = None
            message = f"固定 {getattr(bundle, 'window', None) or bundle.config.drift_window} 筆為一個視窗；只使用已保存模型，不重新訓練。"
            if previous: message += ' 已帶入此模型上次核對設定，請確認本次仍適用。'
            return dict(id=model_id, snapshot_id=snapshot_id, sha256=digest), wb.notice('請核對資料與模型的對應', message), rows, \
                {'source': {'options': [dict(label=f"{c} ({rec['mapping']['units'][c]})", value=c) for c in features]}}, \
                previous.get('sample_seconds'), previous.get('anchor', rec['summary']['start']), []
        except Exception as exc:
            return None, wb.notice('模型無法使用', str(exc), 'warning'), [], {}, None, '', []

    @app.callback(Output('dm-confirm', 'value', allow_duplicate=True),
                  Input('dm-feature-map', 'data'), Input('dm-eval-machine', 'value'), Input('dm-eval-product', 'value'),
                  Input('dm-model-cadence', 'value'), Input('dm-anchor', 'value'), prevent_initial_call=True)
    def reset_confirmation(*changed):
        return []

    @app.callback(Output('dm-eval-message', 'children'), Output('dm-report', 'value'), Output('dm-refresh', 'data', allow_duplicate=True),
        Output('dm-report', 'options', allow_duplicate=True),
        Input('dm-evaluate', 'n_clicks'), *[State(id, prop) for id, prop in [('dm-snapshot','value'),('dm-model','value'),
        ('dm-model-info','data'),('dm-feature-map','data'),('dm-eval-machine','value'),('dm-eval-product','value'),
        ('dm-model-cadence','value'),('dm-anchor','value'),('dm-actor','value'),('dm-note','value'),('dm-confirm','value')]],
        prevent_initial_call=True, running=wb.busy_controls('data_check'))
    def evaluate(n, snapshot_id, model_id, info, rows, machine, product, cadence, anchor, actor, note, confirmed):
        if not n:
            return (no_update,) * 4
        try:
            validate_model_selection(info, model_id, snapshot_id)
            review = dict(machine=machine, product=product, feature_map={r['model']: r.get('source') for r in rows or []},
                          model_units={r['model']: str(r.get('unit') or '').strip() for r in rows or []},
                          sample_seconds=cadence, anchor=anchor, actor=actor, note=note,
                          confirmed='confirmed' in (confirmed or []), expected_model_sha256=info['sha256'])
            report = store().evaluate(snapshot_id, registry_path, models_dir, model_id, review, request_id=uuid4().hex)
            return wb.notice('檢查完成並已保存報告', '下方報告固定使用本次資料及模型。首頁、現役模型與正式告警均未改動。'), report['id'], uuid4().hex, report_choices(store().reports())
        except Exception as exc:
            return wb.notice('檢查未完成', str(exc), 'warning'), no_update, uuid4().hex, no_update

    @app.callback(Output('dm-report-body', 'children'), Input('dm-report', 'value'))
    def display_report(report_id):
        if not report_id:
            return wb.notice('還未選擇報告', '完成上方檢查，或選擇已保存報告；讀取報告不會重算。')
        try:
            return report_view(store().report(report_id))
        except Exception as exc:
            return wb.notice('報告無法讀取', str(exc), 'warning')

    @app.callback(Output('dm-download', 'data'), Output('dm-export-message', 'children'), Input('dm-export', 'n_clicks'),
                  State('dm-report', 'value'), prevent_initial_call=True)
    def download(n, report_id):
        if not n:
            return no_update, no_update
        try:
            report = store().report(report_id)
            return dcc.send_string(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), f'evaluation-{report_id}.json'), ''
        except Exception as exc:
            return no_update, wb.notice('無法下載', str(exc), 'warning')
