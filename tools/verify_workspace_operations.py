"""Repeatable, isolated engineering probes; these do not certify process accuracy.

Run with PYTHONPATH=src;. and an unused --root under data/engineering_review.
The seed command creates only a registered reference and two CSV input files.
The browser must still import, map, evaluate and activate them itself.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import pandas as pd

from health_index.adapters import registry
from health_index.config import DEFAULT
from health_index.deploy.assets import AssetStore
from health_index.deploy.bundle import build_bundle, save
from health_index.deploy.data_workspace import DataWorkspace, MAX_BYTES, MAX_ROWS, MAX_COLUMNS
from health_index.deploy.replay_workspace import ReplayWorkspace
from health_index.health import HealthIndex


def seed(root):
    if root.exists():
        raise ValueError('Use a new directory; an existing workspace will not be overwritten.')
    models = root / 'models'
    models.mkdir(parents=True)
    ds, gt = registry.build('synthetic')
    columns = list(gt.x_columns[:3])
    x = ds.frame[columns].iloc[:240].to_numpy()
    config = replace(DEFAULT, drift_window=20, perm_B=9, w_null_reps=5, fwer_n_boot=9)
    bundle = build_bundle('A', HealthIndex(config).fit(x[:120]), columns,
                          golden=x[:120], created_at='2026-09-24T00:00:00+00:00', window=20, compute_fwer=False)
    save(bundle, str(models / 'reference.joblib'))
    store = AssetStore(str(models / 'registry.json'))
    p = store.create_process(display_name='Engineering QA', dataset='synthetic', by='QA')
    m = store.record_build(p['id'], path='reference.joblib', dataset='synthetic',
        golden_range=[0, 120], fingerprint_hi=bundle.fingerprint_hi, by='QA')
    for number, start in [(1, '2026-09-01'), (2, '2026-09-02')]:
        frame = pd.DataFrame(x + (number - 1) * .01, columns=columns)
        frame.insert(0, 'time', pd.date_range(start, periods=len(x), freq='min', tz='UTC'))
        frame.to_csv(root / f'input-{number}.csv', index=False)
    info = dict(root=str(root.resolve()), process=p['id'], model=m['id'], columns=columns,
        settings=dict(window=20, perm_B=9, compute_fwer=False),
        purpose='engineering only; reduced resampling; no process effectiveness claim',
        original_sha={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in models.iterdir()})
    (root / 'fixture.json').write_text(json.dumps(info, indent=2), encoding='utf-8')
    print(json.dumps(info, ensure_ascii=False), flush=True)


def capacity(root):
    root.mkdir(parents=True, exist_ok=False)
    w = DataWorkspace(root / 'workspace')
    measurements = {}
    def measure(name, action):
        start = time.perf_counter()
        result = action()
        measurements[name] = round(time.perf_counter() - start, 4)
        print(name, measurements[name], flush=True)
        return result
    frame = pd.DataFrame(np.random.default_rng(24).normal(size=(MAX_ROWS, 3)), columns=['p', 't', 'f']).round(6)
    frame.insert(0, 'time', pd.date_range('2026-01-01', periods=MAX_ROWS, freq='min', tz='UTC'))
    raw = frame.to_csv(index=False).encode()
    assert len(raw) < MAX_BYTES
    spec = dict(timestamp='time', features=['p', 't', 'f'], timezone='UTC', machine='QA',
        product='A', mode='steady', units={c:'unitless' for c in ['p','t','f']}, sample_seconds=60)
    upload = measure('upload_100000_rows', lambda: w.upload('capacity.csv', raw))
    snap = measure('snapshot_100000_rows', lambda: w.create_snapshot(upload['id'], spec))
    reopened = measure('reopen_100000_rows', lambda: w.read_snapshot(snap['id']))
    assert len(reopened[1]) == MAX_ROWS
    np.testing.assert_array_equal(reopened[1][['p','t','f']].to_numpy(), frame[['p','t','f']].to_numpy())
    assert list(reopened[1].timestamp) == list(frame.time)
    assert reopened[1].source_row.tolist() == list(range(2, MAX_ROWS + 2))
    rejected = {}
    def reject(label, message, action):
        try: action()
        except ValueError as exc:
            assert message in str(exc), str(exc)
            rejected[label] = str(exc)
            return
        raise AssertionError('capacity guard did not reject input')
    measure('reject_over_10MiB', lambda: reject('bytes', '大小上限', lambda: w.upload('large.csv', b'x' * (MAX_BYTES + 1))))
    extra = w.upload('extra.csv', raw + raw.splitlines(keepends=True)[-1])
    measure('reject_100001_rows', lambda: reject('rows', '100,000', lambda: w.create_snapshot(extra['id'], spec)))
    wide = pd.DataFrame(np.ones((2, MAX_COLUMNS - 1)), columns=[f'x{i}' for i in range(MAX_COLUMNS - 1)])
    wide.insert(0, 'time', ['2026-01-01T00:00:00Z','2026-01-01T00:01:00Z'])
    wide_upload = w.upload('wide.csv', wide.to_csv(index=False).encode())
    measure('parse_256_columns', lambda: w.read_upload(wide_upload['id']))
    wide_spec = {**spec, 'features': list(wide.columns[1:]),
                 'units': {c:'unitless' for c in wide.columns[1:]}}
    wide_snap = measure('snapshot_256_columns_2_rows', lambda: w.create_snapshot(wide_upload['id'], wide_spec))
    np.testing.assert_array_equal(w.read_snapshot(wide_snap['id'])[1][wide_spec['features']].to_numpy(),
                                  wide[wide_spec['features']].to_numpy())
    wide['overflow'] = 1
    too_wide = w.upload('wide-extra.csv', wide.to_csv(index=False).encode())
    measure('reject_257_columns', lambda: reject('columns', '256', lambda: w.read_upload(too_wide['id'])))
    output = dict(rows=MAX_ROWS, csv_bytes=len(raw), limits=dict(bytes=MAX_BYTES, rows=MAX_ROWS, columns=MAX_COLUMNS),
        seconds=measurements, rejection_messages=rejected,
        scope='100000 rows x 3 X; separately 2 rows x 255 X; not their cross product, scoring or a production SLA')
    (root / 'capacity.json').write_text(json.dumps(output, indent=2), encoding='utf-8')


def downloads(root, directory):
    """Read real browser downloads and compare every row against sealed evidence."""
    w = ReplayWorkspace(root / 'workspace')
    info = json.loads((root / 'fixture.json').read_text(encoding='utf-8'))
    evidence = []
    def read_json(name, expected):
        path = directory / name
        assert json.loads(path.read_text(encoding='utf-8-sig')) == expected
        evidence.append(dict(path=str(path), bytes=path.stat().st_size,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    for item in w.reports():
        read_json(f"evaluation-{item['id']}.json", w.report(item['id']))
    for item in w.validations():
        report = w.validation(item['id'])
        read_json(f"{item['id']}.json", report)
        path = directory / f"{item['id']}.csv"
        assert path.read_bytes().startswith(b'\xef\xbb\xbf')
        with path.open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        expected = [(role, i + 1, p) for role, result in report['results'].items()
                    for i, p in enumerate(result['points'])]
        assert len(rows) == len(expected)
        for row, (role, number, point) in zip(rows, expected):
            assert row['role'] == role and int(row['window']) == number
            assert row['start'] == point['timestamp'] and row['end'] == point['end_timestamp']
            assert float(row['health']) == point['health_index']
            for field in ['raw_alarm', 'persisted_alarm']:
                assert row[field] == ('' if point[field] is None else str(point[field]))
            assert row['status'] == point.get('status', '')
            assert row['reasons'] == '; '.join(point['reasons'])
            assert json.loads(row['source_rows']) == point['source_rows']
        evidence.append(dict(path=str(path), bytes=path.stat().st_size, windows=len(rows),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    history = w.history(root / 'models' / 'registry.json', info['process'])
    first = next(b for b in history if b['revision'] == 1)
    report, _ = w._evidence(first['evidence'])
    read_json(f"binding_{first['id']}.json", dict(binding=first, report=report))
    assert w.current(root / 'models' / 'registry.json', info['process'])['binding']['revision'] >= 2
    assert all(hashlib.sha256((root / 'models' / name).read_bytes()).hexdigest() == digest
               for name, digest in info['original_sha'].items())
    result = dict(downloads=evidence, original_models_unchanged=True,
                  old_binding_download_remains_r1_after_rollback=True)
    (root / 'download-verification.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['seed', 'capacity', 'downloads'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--download-dir', type=Path)
    args = parser.parse_args()
    if args.mode == 'downloads':
        if args.download_dir is None:
            parser.error('downloads requires --download-dir')
        downloads(args.root, args.download_dir)
    else:
        {'seed': seed, 'capacity': capacity}[args.mode](args.root)
