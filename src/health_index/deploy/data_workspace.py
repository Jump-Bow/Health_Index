"""Immutable external data and frozen-X evaluations; never writes live model/incident stores.

The catalog owns uploads, snapshots, reports and request status only. Legacy model
registries are read strictly. Files are sealed before a short SQLite transaction
publishes their references. This is offline hindsight analysis, not PI ingestion.
"""
from __future__ import annotations

import csv
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import io
import json
import os
import re
from pathlib import Path
import sqlite3
from uuid import uuid4
from zipfile import ZipFile

import numpy as np
import pandas as pd

from ..preprocess.temporal import time_index
from ..interface import RESERVED as INTERFACE_RESERVED
from . import policy as _policy
from .bundle import load
from .runner import RunnerState, poll_once
from .sources import SEG_SHORT_GAP, SEG_STOP, FrameSource, segment_starts, stop_gap_conflict, stop_gap_conflict_message

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 100000
MAX_COLUMNS = 256
RESERVED = set(INTERFACE_RESERVED) | {'campaign_id', 'source_row', 'y_value', 'y_timestamp'}
ISO_CLOCK = re.compile(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?$')


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _positive(value, label):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{label}必須是正數。') from None
    if not np.isfinite(number) or number <= 0:
        raise ValueError(f'{label}必須是正數。')
    return number


def _clock(values, zone):
    try:
        for value in values:
            if pd.isna(value) or value == '':
                raise ValueError('時間不可空白。')
            if not isinstance(value, (datetime, pd.Timestamp, np.datetime64)) and (
                not isinstance(value, str) or not ISO_CLOCK.fullmatch(value.strip())
            ):
                raise ValueError('時間須有完整、無歧義的日期與時間，例如 2026-01-31 08:30；不接受只有時間或月日不明的格式。')
        clock = time_index(values, name='timestamp')
        if clock.hasnans:
            raise ValueError('時間不可空白。')
        if clock.tz is None:
            if not zone:
                raise ValueError('未帶時區的時間必須指定時區。')
            clock = clock.tz_localize(zone, ambiguous='raise', nonexistent='raise')
        return clock.tz_convert('UTC')
    except Exception as exc:
        raise ValueError(f'時間解析失敗：{exc}') from exc


def normalize_frame(frame, mapping):
    """Validate roles without fabricating time, product, quality or a golden baseline."""
    if frame.empty or len(frame) > MAX_ROWS or len(frame.columns) > MAX_COLUMNS:
        raise ValueError(f'資料須有 1–{MAX_ROWS:,} 列、最多 {MAX_COLUMNS} 欄。')
    features = list(mapping.get('features') or [])
    if not features or len(set(features)) != len(features):
        raise ValueError('請選擇不重複的製程參數欄位。')
    roles = {mapping.get(k) for k in ('timestamp', 'machine_column', 'product_column', 'mode_column', 'campaign_column', 'y_column')} - {None, ''}
    if not mapping.get('timestamp') or any(c not in frame for c in set(features) | roles):
        raise ValueError('缺少已指定的時間或資料欄位，請重新核對。')
    if set(features) & (roles | RESERVED):
        raise ValueError('X 欄位不可同時是時間、產品、機台、Y 或其他保留角色。')
    units = mapping.get('units') or {}
    if any(not str(units.get(c) or '').strip() for c in features):
        raise ValueError('每個製程參數都要註明單位；無因次請填 unitless，不可猜測。')
    cadence = _positive(mapping.get('sample_seconds'), '預期取樣間隔')
    clock = _clock(frame[mapping['timestamp']], mapping.get('timezone'))
    source_rows = frame.attrs.get('source_rows', np.arange(len(frame)) + int(mapping.get('header_row', 1)) + 1)
    out = pd.DataFrame({'timestamp': clock, 'source_row': source_rows})
    for dest, role, fallback in (('machine_id', 'machine_column', 'machine'), ('grade_label', 'product_column', 'product'),
                                  ('mode', 'mode_column', 'mode'), ('campaign_id', 'campaign_column', None)):
        col = mapping.get(role)
        if col:
            vals = frame[col].reset_index(drop=True)
            if vals.isna().any() or vals.astype(str).str.strip().eq('').any():
                raise ValueError(f'{col} 的對象／產品／狀態不可空白。')
            out[dest] = vals.astype(str).str.strip()
        else:
            val = str(mapping.get(fallback) or '').strip() if fallback else 'not_provided'
            if not val:
                raise ValueError('請指定機台、產品與操作模式，不能自動假設。')
            out[dest] = val
    if not out['mode'].isin(['steady', 'transition', 'maintenance']).all():
        raise ValueError('模式僅接受 steady、transition、maintenance；請先確認原始狀態定義。')
    gaps = 0
    for _, group in out.groupby('machine_id', sort=False):
        times = time_index(group['timestamp'], name='timestamp', ordered=True)
        gaps += int((np.abs(np.diff(times.asi8) / 1e9 - cadence) > 1e-6).sum())
    invalid = {}
    for col in features:
        raw = frame[col].reset_index(drop=True)
        values, bad = [], []
        for index, value in enumerate(raw):
            try:
                values.append(np.nan if pd.isna(value) or str(value).strip() == '' else float(value))
            except (ValueError, TypeError):
                values.append(np.nan); bad.append(index)
        if bad:
            rows = out.iloc[bad[:5]]['source_row'].tolist()
            raise ValueError(f'{col} 含非數值，請修正原檔列 {rows}。')
        values = np.asarray(values, dtype=float)
        invalid[col] = int((~np.isfinite(values)).sum())
        values[~np.isfinite(values)] = np.nan
        out[col] = values
    summary = dict(rows=len(out), start=clock.min().isoformat(), end=clock.max().isoformat(),
                   machines=sorted(out.machine_id.unique().tolist()), products=sorted(out.grade_label.unique().tolist()),
                   invalid_x=invalid, cadence_breaks=gaps, sample_seconds=cadence,
                   y_status='not_evaluated', event_context='provided' if mapping.get('campaign_column') else 'campaign_not_provided')
    return out, summary


def _superseded_by(model, current_version):
    """待啟用版本若已有較新的現役版本，回傳現役版本號；其餘 None（2026-10 第三步 3c）。"""
    if model.get('pending_activation') and current_version is not None and int(current_version) > int(model['version']):
        return int(current_version)
    return None


def read_model_catalog(registry_path, models_dir):
    """Do not inherit AssetStore's legacy corrupt-JSON-as-empty fallback."""
    path, root = Path(registry_path), Path(models_dir).resolve()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        processes = {p['id']: p for p in data['processes'] if not p.get('deleted')}
        versions = {m['id']: m['version'] for m in data['models']}
        result = []
        for model in data['models']:
            if model.get('deleted') or model['process_id'] not in processes:
                continue
            artifact = (root / model['path']).resolve()
            if not artifact.is_relative_to(root) or artifact.suffix != '.joblib':
                raise ValueError('模型路徑不在指定模型目錄。')
            process = processes[model['process_id']]
            result.append({**model, 'display_name': process['display_name'], 'artifact_path': str(artifact),
                           'process_identity': dict(namespace=str(path.resolve()).casefold(), id=process['id'],
                                                    created_at=process.get('created_at')),
                           'is_current': process.get('current_model_id') == model['id'],
                           # 2026-10 第三步 3c：待啟用版本（還沒通過啟用關卡）不能當原模型（D2）
                           'is_pending': bool(model.get('pending_activation')),
                           # 較新的版本已是現役：這個待啟用版本永遠不能啟用（registry 拒絕），提示不得寫「請先啟用」
                           'superseded_by': _superseded_by(model, versions.get(process.get('current_model_id')))})
        if len({m['id'] for m in result}) != len(result):
            raise ValueError('模型編號重複。')
        return result
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(f'模型名冊 registry 無法讀取：{exc}；原檔未更動。') from exc


def score_snapshot(bundle, frame, mapping, declaration, *, stop_gap_minutes=None):
    """Keep production boundaries before selecting a product; no fit and no Y inference.

    分段規則（2026-10 使用者裁決 3：與時間線、排程同一套，``sources.segment_starts``）：產品／模式／campaign 改變，
    或資料時間缺口 ≥ 停機門檻（``stop_gap_minutes``，判斷規則設定；None→預設 30 分鐘）才分段、連續計數歸零；
    短於門檻的掉筆不切段，只計數（``short_gaps``）。評分當下的門檻記在 ``settings`` 裡供追溯。
    門檻不大於宣告的取樣間隔時（例如每小時一筆、門檻 30 分鐘），每一筆都會被當成停機：直接拋 ValueError 講明原因。
    已封存的舊報告不變（當時是「差一筆就切段」），重新檢查才用新規則。
    """
    if declaration.get('confirmed') is not True or not str(declaration.get('actor') or '').strip() or not str(declaration.get('note') or '').strip():
        raise ValueError('請填姓名與依據，明確核對舊模型的對象、參數、單位及取樣設定。')
    cadence = _positive(declaration.get('sample_seconds'), '模型取樣間隔')
    if cadence != _positive(mapping.get('sample_seconds'), '資料取樣間隔'):
        raise ValueError('資料與模型取樣間隔不一致；本版不自動重取樣。')
    feature_map = declaration.get('feature_map') or {}
    if set(feature_map) != set(bundle.x_columns):
        raise ValueError('每個模型參數都必須指定一個來源欄位。')
    source_cols = [feature_map[c] for c in bundle.x_columns]
    if len(set(source_cols)) != len(source_cols) or any(c not in mapping['features'] for c in source_cols):
        raise ValueError('模型欄位必須對應不重複且已核對的 X 欄位。')
    expected_units = declaration.get('model_units') or {}
    if any(not str(expected_units.get(c) or '').strip() or str(expected_units[c]).strip() != str(mapping['units'][feature_map[c]]).strip()
           for c in bundle.x_columns):
        raise ValueError('請填寫模型訓練時的單位，且須與對應資料單位一致；本版不自動換算。')
    machine, product = str(declaration.get('machine') or ''), str(declaration.get('product') or '')
    if not machine or not product:
        raise ValueError('請選擇本次檢查的機台與產品。')
    try:
        anchor_text = str(declaration.get('anchor') or '')
        if not ISO_CLOCK.fullmatch(anchor_text):
            raise ValueError('需完整 ISO 日期與時間')
        anchor = pd.Timestamp(anchor_text)
        if pd.isna(anchor) or anchor.tzinfo is None:
            raise ValueError('需含時區')
        anchor = anchor.tz_convert('UTC')
    except Exception as exc:
        raise ValueError(f'視窗起算時間無效，請填含時區的日期時間：{exc}') from exc
    w = getattr(bundle, 'window', None) or bundle.config.drift_window
    if isinstance(w, bool) or not isinstance(w, (int, np.integer)) or w < 1:
        raise ValueError('模型視窗長度無效。')
    selected = frame[frame.machine_id == machine].copy()
    if selected.empty or product not in selected.grade_label.values:
        raise ValueError('資料沒有指定的機台／產品。')
    stop_gap = _policy.SETTINGS['stop_gap_minutes'].default if stop_gap_minutes is None else stop_gap_minutes
    if stop_gap_conflict(selected, stop_gap_minutes=stop_gap, sample_seconds=cadence) is not None:
        # 每一筆都會被判成停機、一窗都評不了；原因是門檻設定，不是停機——直接講明，不產生「停機 N 處」的空報告
        raise ValueError(stop_gap_conflict_message(cadence, stop_gap))
    settings = dict(window=int(w), step=int(w), persistence_k=int(bundle.config.drift_persistence_k),
                    compute_fwer=bool(getattr(bundle, 'compute_fwer', True)), sample_seconds=cadence,
                    anchor=anchor.isoformat(), window_source='bundle' if getattr(bundle, 'window', None) else 'legacy_config',
                    stop_gap_minutes=stop_gap, segment_rule='stop_gap_v1')
    codes = pd.Series(segment_starts(selected, stop_gap_minutes=stop_gap, sample_seconds=cadence), index=selected.index)
    breaks = codes.gt(0)
    points, segments = [], []
    excluded = len(frame) - len(selected)
    for segment_id, group in selected.groupby(breaks.cumsum(), sort=False):
        reason = 'different_product' if group.grade_label.iloc[0] != product else 'nonsteady' if group['mode'].iloc[0] != 'steady' else None
        descriptor = dict(start=group.timestamp.iloc[0].isoformat(), end=group.timestamp.iloc[-1].isoformat(),
                          rows=len(group), product=group.grade_label.iloc[0], mode=group['mode'].iloc[0],
                          campaign=group.campaign_id.iloc[0], source_rows=group.source_row.astype(int).tolist(),
                          short_gaps=int(codes.loc[group.index].eq(SEG_SHORT_GAP).sum()))
        if reason:
            excluded += len(group)
            segments.append({**descriptor, 'reason': reason, 'evaluated_rows': 0})
            continue
        offsets = (group.timestamp.astype('int64').to_numpy() - anchor.value) / (cadence * 1e9)
        if not np.allclose(offsets, np.rint(offsets), rtol=0, atol=1e-6):
            excluded += len(group)
            segments.append({**descriptor, 'reason': 'off_sampling_grid', 'evaluated_rows': 0})
            continue
        leading = int((-int(round(offsets[0]))) % w)
        count = max(0, (len(group) - leading) // w) * w
        excluded += len(group) - count
        segments.append({**descriptor, 'reason': 'complete_windows' if count else 'no_complete_window',
                         'evaluated_rows': count, 'partial_rows': len(group) - count})
        if not count:
            continue
        block = group.iloc[leading:leading + count]
        x = pd.DataFrame(block[source_cols].to_numpy(dtype=float), columns=bundle.x_columns)
        scores, _ = poll_once(bundle, FrameSource(x, bundle.x_columns), RunnerState(), window=int(w), step=int(w))
        for score in scores:
            piece = block.iloc[score.start:score.end]
            points.append({**asdict(score), 'segment': int(segment_id), 'timestamp': piece.timestamp.iloc[0].isoformat(),
                           'end_timestamp': piece.timestamp.iloc[-1].isoformat(),
                           'source_rows': piece.source_row.astype(int).tolist()})
    valid = [p for p in points if p['raw_alarm'] is not None]
    raw = sum(bool(p['raw_alarm']) for p in valid)
    status = 'unavailable' if not valid else 'attention' if raw else 'partial' if excluded or len(valid) != len(points) else 'not_triggered'
    return dict(points=points, segments=segments, excluded_rows=excluded, unavailable_windows=len(points) - len(valid),
                short_gaps=int(codes.eq(SEG_SHORT_GAP).sum()), stop_gaps=int(codes.eq(SEG_STOP).sum()),
                valid_windows=len(valid), raw_alarm_windows=raw, persisted_alarm_windows=sum(p['persisted_alarm'] for p in points),
                status=status, settings=settings, mode='historical_x_only', ground_truth='unknown',
                capabilities=dict(process_x='evaluated' if valid else 'unavailable', quality_y='not_evaluated',
                                  prediction_yhat='not_evaluated', g1='not_evaluated', g2='not_evaluated', g3='not_evaluated'))


class DataWorkspace:
    """Small, independently persisted catalog; no legacy registry migration or dual write."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / 'catalog.sqlite3'
        with self._connect() as con:
            if con.execute('PRAGMA user_version').fetchone()[0] not in (0, 1):
                raise ValueError('資料工作區版本不支援，未更動原資料庫。')
            con.executescript('''
                CREATE TABLE IF NOT EXISTS uploads(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY, identity TEXT UNIQUE NOT NULL, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, input_digest TEXT NOT NULL, status TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, result_id TEXT, error TEXT, inputs TEXT NOT NULL);
                PRAGMA user_version=1;
            ''')

    @contextmanager
    def _connect(self):
        con = sqlite3.connect(self.db, timeout=15)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def _seal(self, content, suffix):
        digest = _digest(content)
        folder = self.root / 'artifacts'; folder.mkdir(exist_ok=True)
        path = folder / (digest + suffix)
        if path.exists():
            if _digest(path.read_bytes()) != digest:
                raise ValueError('已保存檔案摘要不符；請檢查完整性，未覆寫原檔。')
        else:
            temp = folder / (uuid4().hex + '.tmp')
            try:
                with temp.open('wb') as out:
                    out.write(content); out.flush(); os.fsync(out.fileno())
                os.replace(temp, path)
            finally:
                temp.unlink(missing_ok=True)
        return path.relative_to(self.root).as_posix(), digest

    def _bytes(self, record, path_key='path', digest_key='sha256'):
        path = (self.root / record[path_key]).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError('檔案路徑超出資料工作區。')
        content = path.read_bytes()
        if _digest(content) != record[digest_key]:
            raise ValueError('檔案摘要不符，完整性檢查未通過。')
        return content

    def _get(self, table, identity):
        if table not in ('uploads', 'snapshots', 'reports'):
            raise ValueError('Unknown catalog kind')
        with self._connect() as con:
            row = con.execute(f'SELECT body FROM {table} WHERE id=?', (identity,)).fetchone()
        if row is None:
            raise ValueError('找不到保存資料，請重新選擇。')
        return json.loads(row['body'])

    def _list(self, table):
        if table not in ('snapshots', 'reports'):
            raise ValueError('Unknown catalog kind')
        with self._connect() as con:
            return sorted([json.loads(r['body']) for r in con.execute(f'SELECT body FROM {table}')],
                          key=lambda r: r['created_at'], reverse=True)

    def upload(self, filename, content):
        name = Path(str(filename).replace('\\', '/')).name
        suffix = Path(name).suffix.lower()
        if suffix not in ('.csv', '.xlsx') or not content or len(content) > MAX_BYTES:
            raise ValueError('請選擇非空白的 CSV 或 XLSX，大小上限 10 MB。')
        sheets = []
        if suffix == '.xlsx':
            with ZipFile(io.BytesIO(content)) as archive:
                if sum(x.file_size for x in archive.infolist()) > 80 * 1024 * 1024:
                    raise ValueError('Excel 解壓後過大，請分成較小的資料表。')
            try:
                from openpyxl import load_workbook
            except ImportError as exc:
                raise ValueError('缺少 Excel 解析套件 openpyxl；請安裝專案 api 依賴，或改用 CSV。') from exc
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            sheets = workbook.sheetnames; workbook.close()
        path, digest = self._seal(content, suffix)
        identity = _digest((digest + suffix).encode())
        rec = dict(id=identity, filename=name, suffix=suffix, path=path, sha256=digest, sheets=sheets, created_at=_now())
        with self._connect() as con:
            con.execute('INSERT OR IGNORE INTO uploads VALUES (?,?)', (identity, _json(rec)))
        return self._get('uploads', identity)

    def read_upload(self, upload_id, *, sheet=None, header_row=1, encoding='utf-8-sig', delimiter=','):
        rec = self._get('uploads', upload_id); content = self._bytes(rec)
        if isinstance(header_row, bool) or int(header_row) != header_row or not 1 <= int(header_row) <= 50:
            raise ValueError('表頭列須為 1–50 的整數。')
        header = int(header_row) - 1
        if rec['suffix'] == '.csv':
            if encoding not in ('utf-8-sig', 'big5', 'cp950') or delimiter not in (',', ';', '\t'):
                raise ValueError('請選擇支援的 CSV 編碼與分隔符。')
            text = content.decode(encoding)
            # Header location and evidence rows refer to physical source lines.
            # Parse as text: automatic dtype/NA inference merges IDs such as 001/1.
            rows = csv.reader(io.StringIO(''.join(text.splitlines(keepends=True)[header:])), delimiter=delimiter, strict=True)
            names = next(rows, [])
            data, source_rows = [], []
            previous_line = rows.line_num
            for row in rows:
                source_line = header + previous_line + 1
                previous_line = rows.line_num
                if not row:
                    raise ValueError(f'CSV 第 {source_line} 列空白；請修正，系統不會默默移除資料列。')
                if len(row) != len(names):
                    raise ValueError(f'CSV 第 {source_line} 列欄數與表頭不一致。')
                data.append(row); source_rows.append(source_line)
                if len(data) > MAX_ROWS:
                    break
            frame = pd.DataFrame(data)
            frame.attrs['source_rows'] = source_rows
        else:
            if not sheet or sheet not in rec['sheets']:
                raise ValueError('請明確選擇 Excel 工作表。')
            from openpyxl import load_workbook
            formulas = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
            values = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            try:
                ws = values[sheet]
                if ws.max_row > MAX_ROWS + header + 1 or ws.max_column > MAX_COLUMNS:
                    raise ValueError('Excel 表格超過列／欄限制，請縮小範圍。')
                pairs = zip(formulas[sheet].iter_rows(min_row=header + 1), ws.iter_rows(min_row=header + 1))
                for left, right in pairs:
                    if any(a.data_type == 'f' and b.value is None for a, b in zip(left, right)):
                        raise ValueError('Excel 公式缺少可讀取的數值快取，請先在 Excel 重算並另存值。')
                names = [c.value for c in next(ws.iter_rows(min_row=header + 1, max_row=header + 1))]
            finally:
                formulas.close(); values.close()
            frame = pd.read_excel(io.BytesIO(content), sheet_name=sheet, header=header, engine='openpyxl',
                                  dtype=object, keep_default_na=False)
        names = [str(n).strip() if n is not None else '' for n in names]
        if not names or any(not n for n in names) or len(set(names)) != len(names):
            raise ValueError('表頭不可空白或重複，請先修正欄位名称。')
        if len(frame) > MAX_ROWS or len(names) > MAX_COLUMNS or frame.empty:
            raise ValueError(f'請提供 1–{MAX_ROWS:,} 列且不超過 {MAX_COLUMNS} 欄的資料。')
        frame.columns = names
        return frame

    def create_snapshot(self, upload_id, mapping, *, title='', sheet=None, header_row=1, encoding='utf-8-sig', delimiter=','):
        parse = dict(sheet=sheet, header_row=header_row, encoding=encoding, delimiter=delimiter)
        raw = self.read_upload(upload_id, **parse)
        spec = {**mapping, 'header_row': int(header_row)}
        frame, summary = normalize_frame(raw, spec)
        # Python's JSON float representation round-trips binary64, including tiny
        # signals. pandas.to_json's decimal precision cap can silently zero them.
        columns = {c: [None if pd.isna(v) else v.isoformat() if isinstance(v, pd.Timestamp)
                       else v.item() if isinstance(v, np.generic) else v for v in frame[c]] for c in frame}
        data_path, digest = self._seal(_json(dict(schema_version=1, columns=columns)).encode(), '.json')
        identity = _digest(_json(dict(upload=upload_id, mapping=spec, parse=parse, data_digest=digest)).encode())
        rec = dict(id=uuid4().hex, identity=identity, created_at=_now(), title=str(title or '匯入資料').strip()[:100],
                   upload_id=upload_id, mapping=spec, parse=parse, summary=summary, data_path=data_path, data_sha256=digest)
        with self._connect() as con:
            con.execute('INSERT OR IGNORE INTO snapshots VALUES (?,?,?)', (rec['id'], identity, _json(rec)))
            row = con.execute('SELECT body FROM snapshots WHERE identity=?', (identity,)).fetchone()
        return json.loads(row['body'])

    def read_snapshot(self, snapshot_id):
        rec = self._get('snapshots', snapshot_id)
        data = self._bytes(rec, 'data_path', 'data_sha256')
        payload = json.loads(data)
        if payload.get('schema_version') != 1:
            raise ValueError('資料快照格式不支援。')
        frame = pd.DataFrame(payload['columns'])
        for column in rec['mapping']['features']:
            frame[column] = pd.to_numeric(frame[column], errors='raise').astype(float)
        frame['timestamp'] = pd.to_datetime(frame['timestamp'], utc=True)
        return rec, frame

    def snapshots(self):
        return self._list('snapshots')

    def reports(self):
        return self._list('reports')

    def report(self, report_id):
        rec = self._get('reports', report_id)
        return json.loads(self._bytes(rec))

    def stop_gap_minutes(self):
        """判斷規則設定的停機門檻（DATA_DIR/policy.json；損壞時拋 PolicyUnreadable，不改用預設值）。"""
        return _policy.value(self.root, 'stop_gap_minutes')

    def jobs(self):
        with self._connect() as con:
            return [dict(r) for r in con.execute('SELECT * FROM jobs ORDER BY created_at DESC LIMIT 30')]

    def evaluate(self, snapshot_id, registry_path, models_dir, model_id, declaration, *, request_id=None):
        rec, frame = self.read_snapshot(snapshot_id)
        candidates = read_model_catalog(registry_path, models_dir)
        entry = next((r for r in candidates if r['id'] == model_id), None)
        if entry is None:
            raise ValueError('找不到可使用的模型版本，請重新選擇。')
        if entry.get('superseded_by'):  # 較新的已是現役：講真正原因，不叫人去啟用一個永遠不能啟用的版本
            raise ValueError(f"此版本 v{entry['version']} 尚未啟用，而較新的 v{entry['superseded_by']} 已是現役，"
                             f"這個版本不能再啟用，也不能作為原模型；請改選 v{entry['superseded_by']}。")
        if entry.get('is_pending'):  # D2：未通過啟用關卡的版本不能經資料管理繞道上首頁
            raise ValueError(f"此版本 v{entry['version']} 尚未啟用，不能作為原模型；請先在監控設定啟用。")
        # Pin the trusted local artifact before loading; later legacy overwrites cannot change this run.
        path, digest = self._seal(Path(entry['artifact_path']).read_bytes(), '.joblib')
        if declaration.get('expected_model_sha256') and declaration['expected_model_sha256'] != digest:
            raise ValueError('模型檔案在核對後已改變，請重新選擇模型並核對。')
        inputs = dict(snapshot_id=snapshot_id, model_id=model_id, artifact_sha256=digest, declaration=declaration)
        input_digest = _digest(_json(inputs).encode())
        request_id = request_id or uuid4().hex
        with self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT * FROM jobs WHERE id=?', (request_id,)).fetchone()
            if row:
                if row['input_digest'] != input_digest:
                    raise ValueError('同一請求的資料或模型已改變，請重新執行。')
                if row['status'] == 'complete':
                    return self.report(row['result_id'])
                raise ValueError('此請求尚未完成或已失敗；請查看任務紀錄，重新執行會建立新請求。')
            con.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)',
                        (request_id, input_digest, 'running', _now(), _now(), None, None, _json(inputs)))
        try:
            bundle = load(str(self.root / path))
            result = score_snapshot(bundle, frame, rec['mapping'], declaration, stop_gap_minutes=self.stop_gap_minutes())
            report = dict(id=uuid4().hex, created_at=_now(), schema_version=1, title=rec['title'], request_id=request_id,
                          snapshot=rec, model=dict(id=model_id, bundle_id=getattr(bundle, 'model_id', None),
                              version=entry['version'], process_id=entry['process_id'], display_name=entry['display_name'],
                              process_identity=entry['process_identity'],
                              sha256=digest, path=path, x_columns=list(bundle.x_columns), versions=bundle.versions),
                          declaration=declaration, compatibility='operator_declared_legacy', result=result,
                          limitations='事後 X 製程參數檢查；未判定 Y 品質、Ŷ 或 G1/G2/G3，沒有真值驗收；未改動現役模型或正式告警。')
            report_path, report_hash = self._seal(_json(report).encode(), '.json')
            index = dict(id=report['id'], created_at=report['created_at'], title=rec['title'],
                         snapshot_id=snapshot_id, model_id=model_id, status=result['status'], path=report_path, sha256=report_hash)
            with self._connect() as con:
                con.execute('INSERT INTO reports VALUES (?,?)', (report['id'], _json(index)))
                con.execute('UPDATE jobs SET status=?,updated_at=?,result_id=? WHERE id=?', ('complete', _now(), report['id'], request_id))
            return report
        except Exception as exc:
            with self._connect() as con:
                con.execute('UPDATE jobs SET status=?,updated_at=?,error=? WHERE id=?', ('failed', _now(), str(exc), request_id))
            raise
