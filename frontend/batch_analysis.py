"""Local historical batch analyses, deliberately separate from live ModelBundle assets.

Archives are generated here; there is no upload/unpickle endpoint. Report viewing
reads JSON only. A model can be restored by trusted local code for reproducibility.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED
from datetime import datetime, timezone

import joblib
import numpy as np
from dash import dcc, html

try:
    from frontend import batch_wizard as bw, workbench as wb
except ImportError:
    import batch_wizard as bw
    import workbench as wb


LIMITATIONS = ('歷史分析，尚未發布現場。示範資料只能用於操作與方法檢查，不能證明現場偵測效能；'
               '目前批次均值／標準差可能遺失批內關聯，仍可能誤報或漏報。'
               '本結果使用完整批次，不代表已驗證製程中途的即時預警能力。')


def json_safe(value):
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (tuple, list, np.ndarray)):
        return [json_safe(v) for v in value]
    if isinstance(value, np.generic):
        return json_safe(value.item())
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def current_snapshot(model, score):
    if model not in bw._MODELS or score not in bw._SCORES or bw._SCORES[score]['_model_tok'] != model:
        raise ValueError('找不到這次模型與評分，請重新建立及驗證。')
    meta = bw._MODEL_META[model]
    return {**meta['transform'], **meta['selection'], **bw._SCORES[score]['test_request'],
            'review_note': meta['review_note'], 'source_window': meta['source_window']}


def validate_current(model, score, current):
    if json_safe(current_snapshot(model, score)) != json_safe(current):
        raise ValueError('目前設定或基準已變更；請重新建立及評分後保存。')


def make_report(model, score, title):
    current_snapshot(model, score)
    res = bw._SCORES[score]
    return json_safe(dict(schema_version=1, title=(title or '批次歷史分析').strip()[:100],
                         status='historical_analysis', published=False, limitations=LIMITATIONS,
                         created_at=datetime.now(timezone.utc).isoformat(),
                         metadata=bw._MODEL_META[model],
                         results={k: v for k, v in res.items() if not k.startswith('_')}))


def _path(folder, analysis_id):
    if not re.fullmatch(r'[a-f0-9]{32}', analysis_id or ''):
        raise ValueError('無效的分析編號。')
    return Path(folder) / f'{analysis_id}.zip'


def save_analysis(folder, model, score, title):
    report = make_report(model, score, title)
    res = bw._SCORES[score]
    analysis_id = res.setdefault('_analysis_id', uuid4().hex)
    path = _path(folder, analysis_id)
    report['id'] = analysis_id
    payload = io.BytesIO()
    joblib.dump(dict(model=bw._MODELS[model], metadata=bw._MODEL_META[model],
                     results={k: v for k, v in res.items() if k != '_model_tok'}), payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f'.{uuid4().hex}.tmp')
    try:
        with ZipFile(temporary, 'w', compression=ZIP_DEFLATED) as archive:
            archive.writestr('report.json', json.dumps(report, ensure_ascii=False, allow_nan=False))
            archive.writestr('model.joblib', payload.getvalue())
        os.replace(temporary, path)  # A partial write never appears in the history list.
    finally:
        temporary.unlink(missing_ok=True)
    return analysis_id


def read_report(folder, analysis_id):
    with ZipFile(_path(folder, analysis_id)) as archive:
        report = json.loads(archive.read('report.json'))
    if report.get('schema_version') != 1 or report.get('id') != analysis_id:
        raise ValueError('分析檔版本或編號不符，請檢查保存檔案。')
    return report


def load_analysis(folder, analysis_id):
    """Trusted locally generated archives only; not exposed as a web upload API."""
    read_report(folder, analysis_id)
    with ZipFile(_path(folder, analysis_id)) as archive:
        return joblib.load(io.BytesIO(archive.read('model.joblib')))


def list_reports(folder, *, errors=None):
    reports = []
    for path in Path(folder).glob('*.zip'):
        try:
            report = read_report(folder, path.stem)
            # Validate list fields here, so one damaged report cannot hide others.
            report['created_at'], report['title'], report['metadata']['transform']['machine']
            reports.append(report)
        except Exception as e:
            if errors is None:
                raise
            errors.append(f'{path.name}：{e}')
    return sorted(reports, key=lambda r: r['created_at'], reverse=True)


def report_view(report):
    meta, res = report['metadata'], report['results']
    t, s = meta['transform'], res['summary']
    baseline = meta.get('baseline') or []
    tests = res.get('test_batches') or []
    span = lambda rows: f"{rows[0]['start']} ～ {rows[-1]['end']}" if rows else '未記錄'
    def number(value):
        return '無法判斷' if value is None else f'{value:.4g}'
    rows = []
    for i, b in enumerate(res['batches']):
        rows.append(html.Tr([html.Td(f'P{i+1}'), html.Td(res['batch_start_times'][i].replace('T', ' ')),
                            html.Td(number(res['y'][i])), html.Td(number(b.get('yhat'))),
                            html.Td('需確認' if b.get('anomaly') or b.get('g3_ad_alarm') else
                                    '資料不足' if b.get('g3_ad_alarm') is None else '未觸發')]))
    return html.Div([
        html.H3(report['title']), wb.notice('分析用途與限制', report['limitations'], 'warning'),
        html.P(f"來源 {t['dataset']} · 機台 {t['machine']} · 每批 {t['batch_minutes']} 分鐘 · "
               f"基準 {len(baseline)} 批／測試 {len(res['batches'])} 批", className='pg-help'),
        html.P(f'基準：{span(baseline)}'), html.P(f'測試：{span(tests)}'),
        html.P('基準確認依據：' + meta['review_note']),
        html.P('產品 ' + meta['analysis_context']['product'] + ' · ' + meta['analysis_context']['validation_scope'], className='pg-help')
        if meta.get('analysis_context') else html.Div(),
        wb.notice('模型仍需工程驗證', '特徵經降維或有效變異不足；歸因及偵測能力受到限制。', 'warning')
        if s.get('degraded') or s.get('reduced') else html.Div(),
        bw.result_summary(res, interactive=False), dcc.Graph(figure=bw.score_figure(res), config={'displayModeBar': False}),
        html.P('若出現「需確認」，先核對該時段檢驗與操作紀錄；重新訓練時，可用「逐步設定批次品質模型」挑選合格批次與調整參數。', className='pg-help'),
        html.Div(html.Table([html.Thead(html.Tr([html.Th(x) for x in ('批次', '開始時間', '實際品質 Y', '預測品質 Ŷ', 'X／適用域狀態')])),
                            html.Tbody(rows)], className='pg-data-table'), className='bq-table-wrap'),
        html.Details([html.Summary('查看自動使用的設定與模型限制'),
                      html.Pre(json.dumps({'transform': t, 'model_summary': s}, ensure_ascii=False, indent=2))]),
    ])


def history_layout():
    return html.Section([
        html.H3('已保存的批次分析'), html.P('模型與歷史驗證報告可在此重新查看；尚未接入現場監控。', className='pg-help'),
        html.Div(id='batch-saved-message', role='status'),
        dcc.Dropdown(id='batch-history', placeholder='選擇已保存的分析', clearable=False),
        html.Div(id='batch-history-error', role='status'),
        html.Div(id='batch-history-report'),
        dcc.Store(id='batch-saved-id'),
    ], className='pg-panel')
