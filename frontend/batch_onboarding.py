"""Three decisions for beginners, using the same frozen batch pipeline as the wizard."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, ctx, dcc, html, no_update

try:
    from frontend import batch_wizard as bw, batch_analysis as archive, workbench as wb
except ImportError:
    import batch_wizard as bw
    import batch_analysis as archive
    import workbench as wb

_PROPOSALS = {}
_SOURCES = ('tep_fleet', 'tep', 'tep_tp')
# AF3 起精靈的快取有上限（設計 §2.11），簡易設定共用同一份，準備好的結果也可能被擠掉。精靈的「找不到」訊息指的是精靈
# 的第幾關，這一頁沒有那些關，改指回這一頁的按鈕。
_WIZARD_MISSING = (bw.CUT_MISSING, bw.JOB_MISSING, bw.MODEL_MISSING, bw.SCORE_MISSING)
_RELEASED = '找不到剛才{what}（可能同時開了太多份分析、較早的已被釋放，或程式重新啟動過）。請{again}。'
# 精靈第⑨關那一支：模型或它的驗證結果被擠掉時（CacheMiss）。不寫「結果仍保留在此頁」（交接 AF3；W3b §3.10）
SAVE_RELEASED_TEXT = ("找不到這個模型或它的驗證結果（可能同時開了太多份分析、較早的已被釋放，或程式重新啟動過）：請回第⑦關重新建立模型、"
                      "到第⑧關按「驗證」，再保存。")


def _released(what, demo):
    again = '再按一次「用示範資料體驗訓練」' if demo else '重新按「準備基準與時間預覽」'
    return _RELEASED.format(what=what, again=again)


def _local_date(created_at) -> str:
    """歷史分析清單的日期（AF6 修正回合 F10）：照 wb.shown_time 換成台灣時間再取日期（存檔時間記 UTC，直接取前 10 個字時台灣
    00:00～08:00 存的會寫成前一天）；沒標時區的照原樣（shown_time 不猜時區）。"""
    return str(wb.shown_time(created_at) or created_at)[:10]


def _history_label(r) -> str:
    """歷史分析清單的一列（AF7，W3c §3.7）：v2 品質模型「{名稱} · 模型 v{n} · {計算方法（白話）} · {日期}」；v2 審查報告
    「驗證｜{名稱} · {日期}」；其他（v1、沒有 schema_version 的）照舊，後面標「固定分鐘數切批」。"""
    if r.get('schema_version') == 2 and r.get('kind') == 'batch_model':
        return (f"{r['labels']['name']} · 模型 v{r['version']} · {bw.algorithm_short(r['recipe']['model']['algorithm'])}"
                f" · {_local_date(r['created_at'])}")
    if r.get('schema_version') == 2 and r.get('kind') == 'batch_audit':
        return f"驗證｜{r['title']} · {_local_date(r['created_at'])}"
    return (f"{r['title']} · {_local_date(r['created_at'])} · {r['metadata']['transform']['machine']}"
            f" · {archive.LEGACY_TAG}")


def prepare(name, machine, minutes):
    """Propose one context segment; never infer quality approval from flat curves."""
    if name not in _SOURCES or not minutes or int(minutes) != minutes or minutes <= 0:
        raise ValueError('請選擇示範來源並輸入正整數批長。')
    ds, _ = bw.load_dataset(name)
    frame = ds.frame
    machines = frame['machine_id'].astype(str) if 'machine_id' in frame else pd.Series('M0', index=frame.index)
    frame = frame.loc[machines == machine].sort_values('timestamp', kind='stable')
    if frame.empty:
        raise ValueError('機台沒有可用資料。')
    contexts = [c for c in ('grade_label', 'mode', 'campaign_id') if c in frame]
    boundary = frame[contexts].astype(str).ne(frame[contexts].astype(str).shift()).any(axis=1)
    segments = [g for _, g in frame.groupby(boundary.cumsum(), sort=False)]
    first = segments[0]
    product = str(first['grade_label'].iloc[0])
    if product in ('', 'nan', 'None'):
        raise ValueError('缺少產品標記，請先確認資料契約。')
    same_context = [c for c in ('grade_label', 'mode') if c in frame]
    later = next((g for g in segments[1:] if all(str(g[c].iloc[0]) == str(first[c].iloc[0]) for c in same_context)), None)
    end = (pd.Timestamp(first['timestamp'].iloc[-1]) + pd.Timedelta(nanoseconds=1)).isoformat()
    cut = bw.do_cut(name, machine, first['timestamp'].iloc[0].isoformat(), end, int(minutes))
    c = bw._CUT[cut]
    if later is None:
        # Same-segment temporal holdout is explicit, at whole-batch boundaries.
        split = int(len(c['spans']) * .6)
        if split < 2 or split >= len(c['spans']):
            raise ValueError('同產品資料不足以保留較晚批次，請改用進階設定或補充歷史資料。')
        test_start = c['timestamps'].iloc[c['spans'][split][0]].isoformat()
        test_end = end
        bw._CUT.pop(cut, None)  # 第一次切只用來找分割點；快取有上限，不讓它白占一格（AF3 修正回合 F14）
        cut = bw.do_cut(name, machine, first['timestamp'].iloc[0].isoformat(), test_start, int(minutes))
        scope = '同段較晚資料（不代表換線回歸驗證）'
    else:
        test_start = later['timestamp'].iloc[0].isoformat()
        test_end = (pd.Timestamp(later['timestamp'].iloc[-1]) + pd.Timedelta(nanoseconds=1)).isoformat()
        scope = '較晚的同產品／同模式生產段'
    c = bw._CUT[cut]
    batches = list(range(len(c['spans'])))
    if np.isfinite(c['y']).sum() < 2:
        raise ValueError('基準內有效品質量測不足兩批，請補充量測或調整批長。')
    job = next(bw._token)
    bw._JOBS[job] = {**bw.convert_cells(cut, list(ds.x_columns), ['mean', 'std'], 5), 'done': True, 'error': None}
    tok = next(bw._token)
    _PROPOSALS[tok] = dict(settings=(name, machine, int(minutes)), cut=cut, job=job, batches=batches,
                           product=product, qualified=[], test_start=test_start, test_end=test_end,
                           scope=scope)
    return tok


def run(proposal, confirmed, note, settings):
    p = _PROPOSALS.get(proposal)
    if not p or tuple(settings) != p['settings']:
        raise ValueError('設定已變更，請重新準備基準。')
    if not {'stable', 'quality'} <= set(confirmed or []) or not (note or '').strip():
        raise ValueError('請分別確認穩態與品質合格，並填寫確認依據。')
    model = bw.fit_from_job(p['job'], p['cut'], p['batches'], stable_batches=p['batches'],
                            qualified_batches=p['batches'], review_note=note)
    name, machine, minutes = p['settings']
    transform = bw._MODEL_META[model]['transform']
    score = bw.score_test_interval(name, machine, p['test_start'], p['test_end'], minutes,
                                  model, transform['params'], transform['stats'], transform['trim_pct'])
    bw._MODEL_META[model]['analysis_context'] = {'product': p['product'], 'validation_scope': p['scope']}
    return model, score


def run_demo():
    """Only this explicit sample action may consume adapter ground truth."""
    proposal = prepare('tep_fleet', 'A', 20)
    p = _PROPOSALS[proposal]
    _, truth = bw.load_dataset('tep_fleet')
    positions = bw._CUT[p['cut']]['frame_positions']
    if not np.asarray(truth.golden_mask, dtype=bool)[positions].all():
        raise ValueError('示範基準與資料真值不符，停止自動示範。')
    return run(proposal, ['stable', 'quality'], '示範資料既定基準，未經現場品質放行；僅供操作示範。', p['settings'])


def proposal_view(tok):
    p = _PROPOSALS[tok]
    c = bw._CUT[p['cut']]
    rows = bw.batch_review_rows(p['cut'], 5)
    n_y = int(np.isfinite(c['y']).sum())
    return html.Div([
        html.P(f"產品 {p['product']} · 機台 {p['settings'][1]} · 候選 {len(rows)} 批 · 有品質量測 {n_y} 批"),
        html.P(f"基準候選：{rows[0]['start']} ～ {rows[-1]['end']}"),
        html.P(f"保留測試：{p['test_start'].replace('T', ' ')} ～ {(pd.Timestamp(p['test_end']) - pd.Timedelta(nanoseconds=1)).strftime('%Y-%m-%d %H:%M:%S')}"),
        html.P(p['scope'], className='pg-help'),
        wb.notice('資料量提醒', '少於 20 批有效基準量測，部分品質監控或可信帶將無法計算。', 'warning') if n_y < 20 else html.Div(),
        html.P('下圖顯示候選期間的實際曲線，可切換參數並拖曳圖下時間軸。若只有部分時段合格，請用上方「逐步設定批次品質模型」逐批選取。', className='pg-help'),
    ])


def layout():
    return [dcc.Store(id='bq-proposal'), dcc.Store(id='bq-result'), dcc.Store(id='bq-focus'),
        html.Div([html.H2('訓練批次品質模型 · 簡易設定'),
                  html.P('讓模型從合格歷史資料學習如何預測每批品質，再用較晚資料檢查預測與偏移。', className='pg-help'),
                  html.P('完成後：模型與驗證報告保存在「歷史分析」，不會替換監控中的模型。', className='pg-help'),
                  html.Div([wb.button('用示範資料體驗訓練', 'bq-demo', primary=True), wb.button('逐步設定批次品質模型', 'bq-advanced')], className='pg-toolbar'),
                  html.P('第一次使用可先跑示範；要自行設定，從下方「選擇訓練資料」開始。示範尚未連接真實產線。', className='pg-help'),
                  html.Details([
                      html.Summary('批次模型是什麼？我該選哪種設定？'),
                      html.P('這裡的「批次」是把所選資料按固定分鐘數分段，每段整理製程參數與品質量測，用來訓練和驗證品質預測模型；不是一次訓練多個模型。'),
                      html.Ul([
                          html.Li('只想了解操作：按「用示範資料體驗訓練」，系統完成示範計算，再由你查看與保存結果。'),
                          html.Li('使用預設計算方式：留在簡易設定，選資料與批長，看時間曲線後確認基準。'),
                          html.Li('只採用部分合格批次，或想調整參數與統計特徵：改用「逐步設定批次品質模型」（原九步流程）。兩種方式建模的算法相同，但切批不同：這裡按固定分鐘數切批，逐步設定按例行化驗切批。'),
                      ]),
                      html.P('切換設定方式不會自動帶入另一種方式尚未保存的設定。'),
                      html.P('若要更換製程監控使用的模型，請到「監控設定」選原製程並按「重建基準」。批次報告目前不能直接轉成連續監控模型。'),
                  ], className='pg-optional-tools pg-help'),
              ], className='pg-panel'),
        html.Ol([html.Li('選擇訓練資料'), html.Li('確認合格基準'), html.Li('查看並保存結果')], className='bq-steps'),
        html.Section([html.H3('1. 選擇訓練資料'),
            html.P('以下來源均為示範資料。正式資料需先經資料接口接入，再依製程週期確認批長。', className='pg-help'),
            html.Div([
                html.Div([html.Label('歷史資料', htmlFor='bq-source'), dcc.Dropdown(id='bq-source', value='tep_fleet', clearable=False,
                    options=[{'label': n + '（示範）', 'value': n} for n in _SOURCES])]),
                html.Div([html.Label('機台', htmlFor='bq-machine'), dcc.Dropdown(id='bq-machine', value='A', clearable=False, options=[{'label': 'A', 'value': 'A'}])]),
                html.Div([html.Label('每批分鐘數', htmlFor='bq-minutes'), dcc.Input(id='bq-minutes', type='number', value=20, min=1, step=1)]),
            ], className='bq-fields'),
            html.P('批長請依製程週期確認；20 分鐘只是示範起始值。', className='pg-help'),
            html.Details([
                html.Summary('查看預設計算方式與示範設定'),
                html.P('使用全部製程參數，以平均值與標準差描述每批資料，頭尾各修剪 5%。系統自動選擇品質預測模型，並保留較晚的同產品資料驗證。'),
                html.P('上方一鍵示範固定使用 TEP 多機台 A、20 分鐘一批及示範基準；不會採用下方表單的設定。'),
            ], className='pg-optional-tools pg-help'),
            wb.button('準備基準與時間預覽', 'bq-prepare', primary=True),
        ], className='pg-panel'),
        html.Div(id='bq-message', role='status', className='pg-inline-feedback'),
        html.Section(id='bq-review-panel', style={'display': 'none'}, className='pg-panel', children=[
            html.H3('2. 確認這段資料可作基準'), html.Div(id='bq-preview'),
            dcc.Dropdown(id='bq-param', options=[], clearable=False, placeholder='查看製程參數'),
            dcc.Graph(id='bq-curve', figure=go.Figure(), config={**wb.GRAPH_CONFIG, 'displayModeBar': False}),
            wb.notice('需要你的製程知識', '曲線平穩只能說明操作穩定，不能代替品質檢驗。請核對以下兩件事；不確定時可先按上方「用示範資料體驗訓練」。'),
            dcc.Checklist(id='bq-confirm', value=[], options=[
                {'label': ' 我已核對這段候選資料屬於穩定生產', 'value': 'stable'},
                {'label': ' 我已核對這段候選資料的品質合格紀錄', 'value': 'quality'}]),
            dcc.Input(id='bq-note', type='text', placeholder='確認依據／紀錄編號與確認人', style={'width': '100%'}),
            wb.button('建立模型並驗證', 'bq-run', primary=True),
        ]),
        html.Section(id='bq-result-panel', style={'display': 'none'}, className='pg-panel', children=[
            html.H3('3. 查看並保存結果'),
            wb.notice('計算已完成，接著保存', '按下「保存分析並完成」後回歷史分析查看報告；出現告警仍可保存，保存不表示驗證通過。'),
            dcc.Input(id='bq-name', type='text', maxLength=100, placeholder='分析名稱（選填）'),
            wb.button('保存分析並完成', 'bq-save', primary=True),
            html.Div(id='bq-save-message', role='status'), html.Div(id='bq-report'),
        ]),
    ]


def register(app, folder):
    app.clientside_callback("""function(proposal, result, busy, screen) {
        if (screen !== 'batchquick' || (busy || '').indexOf('busy') >= 0) return window.dash_clientside.no_update;
        var target = document.getElementById(result ? 'bq-result-panel' : proposal ? 'bq-review-panel' : 'bq-message');
        if (target) target.scrollIntoView({behavior:'auto', block:'start'});
        return window.dash_clientside.no_update;
    }""", Output('bq-focus', 'data'), Input('bq-proposal', 'data'), Input('bq-result', 'data'),
        Input('pg-controls', 'className'), State('screen', 'data'), prevent_initial_call=True)

    @app.callback(Output('bq-machine', 'options'), Output('bq-machine', 'value'), Input('bq-source', 'value'))
    def _bq_machines(name):
        ds, _ = bw.load_dataset(name)
        ms = bw.machines_in_interval(ds.frame)
        return [{'label': m['machine'], 'value': m['machine']} for m in ms], ms[0]['machine'] if ms else None

    @app.callback(Output('bq-proposal', 'data'), Output('bq-result', 'data'), Output('bq-preview', 'children'),
                  Output('bq-report', 'children'), Output('bq-message', 'children'),
                  Output('bq-review-panel', 'style'), Output('bq-result-panel', 'style'),
                  Output('bq-confirm', 'value'), Output('bq-note', 'value'),
                  Input('bq-prepare', 'n_clicks'), Input('bq-demo', 'n_clicks'), Input('bq-run', 'n_clicks'),
                  Input('bq-source', 'value'), Input('bq-machine', 'value'), Input('bq-minutes', 'value'),
                  State('bq-proposal', 'data'), State('bq-confirm', 'value'), State('bq-note', 'value'),
                  prevent_initial_call=True, running=wb.busy_controls('quick'))
    def _bq_action(_prepare, _demo, _run, name, machine, minutes, proposal, confirmed, note):
        hide, show = {'display': 'none'}, {'display': 'block'}
        t = ctx.triggered_id
        if t not in ('bq-prepare', 'bq-demo', 'bq-run'):
            return None, None, '', '', '設定更新後，請按「準備基準與時間預覽」。', hide, hide, [], ''
        try:
            if t == 'bq-prepare':
                tok = prepare(name, machine, minutes)
                return tok, None, proposal_view(tok), '', '已準備，請往下完成兩項確認。', show, hide, [], ''
            if t == 'bq-demo':
                model, score = run_demo()
            else:
                model, score = run(proposal, confirmed, note, (name, machine, minutes))
            result = dict(model=model, score=score, settings=[name, machine, minutes],
                          confirmed=confirmed, note=note, demo=t == 'bq-demo')
            return proposal, result, no_update, archive.report_view(archive.make_report(model, score, '本次批次歷史分析')), \
                '計算完成。請往下查看結果，再保存分析。', hide, show, no_update, no_update
        except Exception as e:
            if isinstance(e, bw.CacheMiss) or str(e) in _WIZARD_MISSING:
                e = _released('準備的基準', t == 'bq-demo')
            return no_update, None, no_update, '', f'尚未完成：{e}', no_update, hide, no_update, no_update

    @app.callback(Output('bq-param', 'options'), Output('bq-param', 'value'), Input('bq-proposal', 'data'))
    def _bq_params(tok):
        cut = bw._CUT.get(_PROPOSALS[tok]['cut']) if tok in _PROPOSALS else None  # 一次拿：查完再拿之間可能被擠掉
        if cut is None:  # 被擠掉時「建立模型並驗證」會寫原因
            return [], None
        cols = cut['x_columns']
        return [{'label': p, 'value': p} for p in cols], cols[0]

    @app.callback(Output('bq-curve', 'figure'), Input('bq-proposal', 'data'), Input('bq-param', 'value'))
    def _bq_curve(tok, param):
        if tok not in _PROPOSALS or not param:
            return go.Figure()
        p = _PROPOSALS[tok]
        try:
            return bw.quality_timeline_figure(p['cut'], param, 5, p['batches'], [], [])
        except bw.CacheMiss:  # 被擠掉時「建立模型並驗證」會寫原因
            return go.Figure()

    # AF6 修正回合 F11、F12（V2 建議 5、6）：精靈那一支多寫兩處——存好時清掉歷史分析頁上一次的保存訊息（切過去的那一下就清掉，
    # 不先顯示上一次的；新的由 _batch_history 寫），失敗時同一句也寫進頁尾上方的 bw-navmsg（頁尾是固定的，捲到下面按「保存模型」時
    # 看不到上方的紅字）。簡易設定那一支兩處都不動（W3b §9）
    @app.callback(Output('screen', 'data', allow_duplicate=True), Output('batch-saved-id', 'data'),
                  Output('bq-save-message', 'children'), Output('bw-finish-message', 'children'),
                  Output('batch-saved-message', 'children', allow_duplicate=True),
                  Output('bw-navmsg', 'children', allow_duplicate=True),
                  Input('bq-save', 'n_clicks'), Input('bw-next', 'n_clicks'),
                  State('bq-result', 'data'), State('bq-name', 'value'), State('bq-source', 'value'),
                  State('bq-machine', 'value'), State('bq-minutes', 'value'), State('bq-confirm', 'value'), State('bq-note', 'value'),
                  State('bw-step', 'data'), State('bw-model', 'data'), State('bw-score-token', 'data'), State('bw-analysis-name', 'value'),
                  *[State(id, prop) for id, prop in _ADVANCED_STATES],
                  prevent_initial_call=True, running=wb.busy_controls('save_batch'))
    def _batch_finish(_q, _advanced, result, title, name, machine, minutes, confirmed, note,
                      step, model, score, advanced_title, *values):
        quick = ctx.triggered_id == 'bq-save'
        if not quick and step != 9:
            return (no_update,) * 6
        try:
            if quick:
                if not result or result['settings'] != [name, machine, minutes]:
                    raise ValueError('設定已變更，請重新建立與驗證。')
                if not result['demo'] and (result['confirmed'] != confirmed or result['note'] != note):
                    raise ValueError('基準確認已變更，請重新建立與驗證。')
                model, score = result['model'], result['score']
                saved = archive.save_analysis(folder, model, score, title)
                return 'analysis', saved, '', '', no_update, no_update
            # AF6（W3b §3.10；審查 A 必修 1）：精靈那一支不先用 is_lab_model 擋，直接交給 save_lab_model——它比對畫面上的設定和
            # 模型的配方、要有對上這個模型的驗證；模型被擠掉時丟 CacheMiss（先擋會把原因說錯）
            saved = archive.save_lab_model(folder, model, score, advanced_snapshot(values), title=advanced_title,
                                           log_dir=bw.VAL_LOG_DIR)
            return 'analysis', saved, '', '', '', ''
        except Exception as e:
            if quick and result and (result['model'] not in bw._MODELS or result['score'] not in bw._SCORES):
                return (no_update, no_update, '保存未完成：' + _released('的計算結果', result.get('demo')), no_update,
                        no_update, no_update)
            if quick:
                return no_update, no_update, f'保存未完成：{e}。結果仍保留在此頁，可修正後重試。', no_update, no_update, no_update
            if isinstance(e, bw.CacheMiss):  # 模型或驗證結果被擠掉：結果已經不在這頁了
                msg = '保存未完成：' + SAVE_RELEASED_TEXT
            else:  # 交接 AF3：訊息自己以句號結尾時不再變成「。。」
                msg = f'保存未完成：{str(e).rstrip("。")}。結果仍保留在此頁，可修正後重試。'
            return no_update, no_update, no_update, msg, no_update, msg

    @app.callback(Output('batch-history', 'options'), Output('batch-history', 'value'),
                  Output('batch-saved-message', 'children'), Input('screen', 'data'), Input('batch-saved-id', 'data'),
                  State('batch-history', 'value'))
    def _batch_history(screen, saved, selected):
        if screen != 'analysis':
            return (no_update,) * 3
        try:
            errors = []
            reports = archive.list_reports(folder, errors=errors)
            # AF6（W3b §3.10）：v2 品質模型寫名稱與版本；v1（含沒有 schema_version 的）照舊，後面標「固定分鐘數切批」。
            # 修正回合 F10（V2 建議 4）：日期照台灣時間（和報告裡「保存時間 …（台灣時間）」同一套 wb.shown_time），兩種列都改
            # AF7（W3c §3.7）：v2 依 kind 分支——品質模型寫「模型 v{n}」與計算方法（白話；版號和計算方法分開寫），審查報告寫「驗證｜…」
            options = [{'label': _history_label(r), 'value': r['id']} for r in reports]
            ids = [o['value'] for o in options]
            value = saved if saved in ids else selected if selected in ids else None
            just = next((r for r in reports if r['id'] == saved), None)
            message = (f"已保存模型 v{just['version']}：{just['labels']['name']}。可在下方重新查看；還沒有接到現場監控。"
                       if just is not None and just.get('kind') == 'batch_model' else
                       '已保存模型與驗證結果。可在下方重新查看；尚未上線。' if saved in ids else
                       '尚無分析。按上方「訓練批次品質模型」即可開始。' if not ids else '')
            if errors:
                message += ' 部分保存檔無法讀取，其他分析仍可使用：' + '；'.join(errors)
            return options, value, message
        except Exception as e:
            return [], None, f'無法讀取分析清單：{e}'

    @app.callback(Output('batch-history-report', 'children'), Output('batch-history-error', 'children'), Input('batch-history', 'value'))
    def _batch_open(analysis_id):
        if not analysis_id:
            return '', ''
        try:
            return archive.report_view(archive.read_report(folder, analysis_id), saved=True), ''
        except Exception as e:
            return '', f'無法開啟分析：{e}'


# 精靈第⑨關那一支讀的元件（AF6：比對配方；W3b §3.10）。(snapshot 的鍵, 元件, 屬性)；_ADVANCED_STATES 照這個順序。
# 不讀第⑦關的勾選框（bw-sel-features）與 AF5b 的 bw-sel-group：模型的指標在第⑧關已核對（W3b §3.7 recipe_differences）。
_ADVANCED = (('dataset', 'bw-dataset', 'value'), ('machine', 'bw-machine-radio', 'value'), ('item', 'bw-item', 'value'),
             ('q1', 'bw-q1', 'data'), ('cadence', 'bw-cadence', 'value'), ('extent', 'bw-extent', 'value'),
             ('window', 'bw-window', 'value'), ('delay', 'bw-delay', 'value'), ('tol', 'bw-tol', 'value'),
             ('perparam', 'bw-perparam', 'value'), ('intervals', 'bw-intervals', 'data'), ('params', 'bw-params', 'value'),
             ('stats', 'bw-stats', 'value'), ('cut', 'bw-cut-token', 'data'), ('job', 'bw-job', 'data'),
             ('gold', 'bw-gold', 'data'), ('line', 'bw-line', 'value'), ('product', 'bw-product', 'value'),
             ('part', 'bw-part', 'value'), ('save_by', 'bw-save-by', 'value'))
_ADVANCED_STATES = [(cid, prop) for _key, cid, prop in _ADVANCED]


def advanced_snapshot(values) -> dict:
    """精靈畫面目前的設定（AF6：保存前和模型的配方比對，batch_analysis.check_lab_current）。"""
    return {key: value for (key, _cid, _prop), value in zip(_ADVANCED, values)}
