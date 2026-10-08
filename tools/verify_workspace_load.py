"""Isolated, measured workspace/scoring load probes; no plant-performance claim.

Only a NEW child of data/engineering_review may be used. Twenty synthetic
process identities share one genuinely fitted model and one immutable input;
one real legacy timeline is reused only while seeding their initial snapshots.
Binding revisions are real append-only changes, not independent model training.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import time
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'src'))
sys.path.insert(0, str(REPO))

import numpy as np
import pandas as pd

from health_index.adapters import registry as adapters
from health_index.config import DEFAULT
from health_index.deploy import demo, policy
from health_index.deploy.assets import AssetStore
from health_index.deploy.bundle import build_bundle, save
from health_index.deploy.data_workspace import normalize_frame, score_snapshot
from health_index.deploy.replay_workspace import ReplayWorkspace
from health_index.health import HealthIndex


# 停機門檻是必填參數（P1-0）：這支壓測工具沒有工作區、也不屬於任何產線 → 明確用全系統出廠預設值。
STOP_GAP = policy.resolve(None, 'stop_gap_minutes', None)['value']


def _hash(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    return hashlib.sha256(raw).hexdigest()


def _write(root, filename, data):
    path = root / filename
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')


def _memory():
    """Current and lifetime peak resident bytes from the native Windows API."""
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        # Defining a new ctypes Structure per sample grows ctypes' type cache;
        # retain one type so the measurement itself does not create a leak.
        if not hasattr(_memory, '_native'):
            class Counters(ctypes.Structure):
                _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
                    (name, ctypes.c_size_t) for name in ['PeakWorkingSetSize', 'WorkingSetSize',
                    'QuotaPeakPagedPoolUsage', 'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                    'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage']]
            current = ctypes.windll.kernel32.GetCurrentProcess
            current.restype = wintypes.HANDLE
            info = ctypes.windll.psapi.GetProcessMemoryInfo
            info.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            info.restype = wintypes.BOOL
            _memory._native = Counters, current, info
        Counters, current, info = _memory._native
        counters = Counters(); counters.cb = ctypes.sizeof(counters)
        if not info(current(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError()
        return dict(rss_bytes=int(counters.WorkingSetSize), lifetime_peak_rss_bytes=int(counters.PeakWorkingSetSize),
                    source='Windows GetProcessMemoryInfo / WorkingSetSize; lifetime peak covers whole process')
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return dict(rss_bytes=None, lifetime_peak_rss_bytes=int(peak * (1 if sys.platform == 'darwin' else 1024)),
                    source='getrusage lifetime maximum; current RSS unavailable')
    except ImportError:
        return dict(rss_bytes=None, lifetime_peak_rss_bytes=None, source='not available')


def _stats(values):
    values = np.asarray(values, dtype=float)
    return dict(calls=int(len(values)), total_seconds=float(values.sum()), median_seconds=float(np.median(values)),
                p95_seconds=float(np.quantile(values, .95)), max_seconds=float(values.max()))


def _timed(action):
    started = time.perf_counter(); result = action()
    return result, time.perf_counter() - started


def _catalog_state(w):
    with w._connect() as con:
        tables = {name: [tuple(row) for row in con.execute(f'SELECT * FROM {name} ORDER BY rowid')]
                  for name in ['uploads', 'snapshots', 'reports', 'jobs', 'candidate_records', 'replay_heads']}
        assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    return dict(sha256=_hash(tables), table_rows={name: len(rows) for name, rows in tables.items()})


def _files(paths):
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def _query_probe(w, registry, models, process_ids, repeats):
    samples = dict(assets_overview=[], history=[], current=[])
    expected = {}
    for index in range(repeats):
        queries = [('assets_overview', lambda: demo.assets_overview(str(registry), str(models), workspace_dir=w.root))]
        for pid in process_ids:
            queries.extend([('history', lambda pid=pid: w.history(registry, pid)),
                            ('current', lambda pid=pid: w.current(registry, pid))])
        for position, (name, query) in enumerate(queries):
            result, elapsed = _timed(query)
            signature = _hash(result)
            if index == 0:
                expected[position] = signature
            else:
                assert expected[position] == signature, f'{name} changed without a write'
            samples[name].append(elapsed)
    return {key: _stats(values) for key, values in samples.items()}


def seed_fleet(root, processes, changes, repeats):
    models = root / 'models'; models.mkdir()
    registry = models / 'registry.json'; incidents = models / 'incidents.json'
    incidents.write_text('[]', encoding='utf-8')
    w = ReplayWorkspace(root / 'workspace')
    dataset, truth = adapters.build('synthetic')
    columns = list(truth.x_columns[:3])
    values = dataset.frame[columns].iloc[:240].to_numpy()
    config = replace(DEFAULT, drift_window=20, perm_B=9, w_null_reps=5, fwer_n_boot=9)
    model, fit_seconds = _timed(lambda: build_bundle('A', HealthIndex(config).fit(values[:120]), columns,
        golden=values[:120], created_at='synthetic-load-fixture', window=20, compute_fwer=False))
    model_path = models / 'shared-reference.joblib'; save(model, str(model_path))
    legacy, legacy_seconds = _timed(lambda: demo.score_timeline(str(model_path), 'synthetic', stop_gap_minutes=STOP_GAP))
    raw = pd.DataFrame(values, columns=columns)
    raw['time'] = pd.date_range('2026-09-01', periods=len(raw), freq='min', tz='UTC')
    spec = dict(timestamp='time', features=columns, timezone='UTC', machine='SHARED_SYNTHETIC',
                product='A', mode='steady', units={col: 'unitless' for col in columns}, sample_seconds=60)
    upload = w.upload('shared-synthetic.csv', raw.to_csv(index=False).encode())
    snapshot = w.create_snapshot(upload['id'], spec, title='Shared synthetic load fixture')
    declaration = dict(machine='SHARED_SYNTHETIC', product='A', feature_map={col: col for col in columns},
        model_units=spec['units'], sample_seconds=60, anchor=raw.time.iloc[0].isoformat(),
        confirmed=True, actor='engineering-load-probe', note='Synthetic shared fixture; not plant qualification')
    store = AssetStore(str(registry)); process_ids, validations = [], {}
    for index in range(processes):
        process = store.create_process(display_name=f'Load process {index + 1:02d}', dataset='synthetic',
            area=f'Synthetic area {index % 4 + 1}', by='engineering-load-probe')
        entry = store.record_build(process['id'], path=model_path.name, dataset='synthetic',
            golden_range=[0, 120], fingerprint_hi=model.fingerprint_hi, by='engineering-load-probe',
            note='Same shared fitted artifact for a synthetic capacity fixture; not a distinct training run')
        report = w.evaluate(snapshot['id'], registry, models, entry['id'], declaration)
        validation = w.validate(dict(source='report:' + report['id'], snapshot_id=snapshot['id'],
            start=raw.time.iloc[0].isoformat(), end=raw.time.iloc[-1].isoformat(),
            feature_map=declaration['feature_map'], confirmed=True, actor='engineering-load-probe',
            note='Mechanical read/replay check; no ground-truth performance claim'),
            registry_path=registry, models_dir=models)
        assert validation['technical_ready']
        process_ids.append(process['id']); validations[process['id']] = validation['id']
    approval = dict(confirmed=True, actor='engineering-load-probe',
                    note='Repeated display binding revision of shared frozen evidence; no model retraining')
    stage_counts = sorted({processes, max(processes, changes // 2), changes})
    stages, commit_latencies = [], []
    # Reusing one actually computed legacy timeline saves redundant setup work.
    # The patch ends before any measured query or soak and never replaces storage.
    for index in range(changes):
        pid = process_ids[index % processes]
        if index < processes:
            with patch.object(demo, 'score_timeline', side_effect=lambda *a, **k: deepcopy(legacy)):
                plan = w.prepare_change(registry, models, validation_id=validations[pid], role='reference')
        else:
            plan = w.prepare_change(registry, models, validation_id=validations[pid], role='reference')
        _, elapsed = _timed(lambda: w.commit_change(plan['id'], registry, models, approval,
                                                   request_id=f'load-change-{index + 1}'))
        commit_latencies.append(elapsed)
        if index + 1 in stage_counts:
            stage = dict(binding_changes=index + 1, processes=processes, catalog=_catalog_state(w),
                         query_seconds=_query_probe(w, registry, models, process_ids, repeats), memory=_memory())
            stages.append(stage)
            _write(root, 'fleet-stages.json', stages)
            print(json.dumps(dict(event='fleet_stage', changes=index + 1,
                                  query_seconds=stage['query_seconds']), ensure_ascii=False), flush=True)
    for pid in process_ids:
        history = w.history(registry, pid)
        expected = sum(i % processes == process_ids.index(pid) for i in range(changes))
        assert len(history) == expected + 1 and history[0]['revision'] == expected
        assert w.current(registry, pid)['binding']['id'] == history[0]['id']
    overview = demo.assets_overview(str(registry), str(models), workspace_dir=w.root)
    assert overview['n_assets'] == processes and overview['n_monitored'] == processes
    metadata = dict(processes=processes, binding_changes=changes, distinct_fitted_models=1,
        reference_model_registry_entries=processes, distinct_input_snapshots=1,
        legacy_timeline_evaluations=1, legacy_timeline_reuse_count=processes,
        seed_model_config=asdict(config), seed_model_compute_fwer=False, seed_fit_seconds=fit_seconds,
        seed_legacy_timeline_seconds=legacy_seconds, commit_seconds=_stats(commit_latencies), stages=stages,
        caveat='20 synthetic identities share the same real fitted model/input evidence; revisions do not claim new training')
    _write(root, 'fleet.json', metadata)
    return w, registry, models, process_ids, metadata


def soak(root, w, registry, models, process_ids, seconds):
    # Single-client sustained reads; no artificial sleep contributes to duration.
    calls = [('assets_overview', lambda: demo.assets_overview(str(registry), str(models), workspace_dir=w.root))]
    for pid in process_ids:
        calls.extend([('current', lambda pid=pid: w.current(registry, pid)),
                      ('history', lambda pid=pid: w.history(registry, pid))])
    expected = [_hash(query()) for _, query in calls]
    before = _catalog_state(w)
    protected = _files([registry, models / 'shared-reference.joblib', models / 'incidents.json',
                        *sorted((w.root / 'artifacts').iterdir())])
    samples = dict(assets_overview=[], current=[], history=[])
    memory_start = _memory(); peak = memory_start['rss_bytes'] or 0
    loops, started, last_progress = 0, time.perf_counter(), 0.0
    while time.perf_counter() - started < seconds:
        for index, (name, query) in enumerate(calls):
            result, elapsed = _timed(query)
            samples[name].append(elapsed)
            assert _hash(result) == expected[index], f'{name} changed in soak loop {loops + 1}'
        loops += 1
        peak = max(peak, _memory()['rss_bytes'] or 0)
        elapsed = time.perf_counter() - started
        if elapsed - last_progress >= 30:
            print(json.dumps(dict(event='soak_progress', loops=loops, elapsed_seconds=elapsed)), flush=True)
            last_progress = elapsed
    duration = time.perf_counter() - started
    assert loops > 0 and _catalog_state(w) == before
    assert _files([Path(path) for path in protected]) == protected
    assert set(protected) == {str(p) for p in [registry, models / 'shared-reference.joblib',
        models / 'incidents.json', *sorted((w.root / 'artifacts').iterdir())]}
    result = dict(requested_seconds=seconds, measured_seconds=duration, complete_loops=loops,
        calls_per_loop=len(calls), checked_responses=loops * len(calls), errors=0,
        query_seconds={name: _stats(values) for name, values in samples.items()},
        memory_start=memory_start, memory_end=_memory(), sampled_peak_rss_bytes=peak or None,
        before_catalog=before, after_catalog=_catalog_state(w),
        immutable_files_checked=len(protected), protected_file_sha256=_hash(protected),
        limitations=['Sequential single client, local disk and warm OS file cache.',
            'No concurrent writes, browser rendering, network traffic or multi-user contention.',
            'Minutes of consistent reads are not a long-duration leak proof or availability SLA.'])
    _write(root, 'soak.json', result)
    print(json.dumps(dict(event='soak_complete', loops=loops, seconds=duration, responses=loops * len(calls))), flush=True)
    return result


def scoring(root):
    columns = ['p', 't', 'f']
    golden = np.random.default_rng(516).normal(size=(360, 3))
    values = np.random.default_rng(517).normal(size=(12000, 3))
    golden[:, 2] = golden[:, 0] + .1 * golden[:, 2]
    values[:, 2] = values[:, 0] + .1 * values[:, 2]
    frame = pd.DataFrame(values, columns=columns)
    frame['time'] = pd.date_range('2026-01-01', periods=len(frame), freq='min', tz='UTC')
    mapping = dict(timestamp='time', features=columns, timezone='UTC', machine='SCORING_SYNTHETIC',
        product='A', mode='steady', units={col: 'unitless' for col in columns}, sample_seconds=60)
    data, _ = normalize_frame(frame, mapping)
    declaration = dict(machine='SCORING_SYNTHETIC', product='A', feature_map={col: col for col in columns},
        model_units=mapping['units'], sample_seconds=60, anchor=frame.time.iloc[0].isoformat(), confirmed=True,
        actor='engineering-load-probe', note='Synthetic numerical throughput only; no plant performance claim')
    profiles = [('reduced_resampling', replace(DEFAULT, perm_B=9, w_null_reps=5, fwer_n_boot=9), [600, 3000, 12000]),
                ('unchanged_DEFAULT', DEFAULT, [600, 3000])]
    results = []
    for name, config, sizes in profiles:
        bundle, fit_seconds = _timed(lambda: build_bundle('A', HealthIndex(config).fit(golden), columns,
            golden=golden, created_at=name, window=config.drift_window, compute_fwer=True))
        profile = dict(name=name, config=asdict(config), equals_DEFAULT=(config == DEFAULT),
            compute_fwer=True, columns=3, golden_rows=len(golden), fit_and_bundle_seconds=fit_seconds,
            input_sha256=hashlib.sha256(values.tobytes()).hexdigest(), measurements=[])
        for rows in sizes:
            result, elapsed = _timed(lambda: score_snapshot(bundle, data.iloc[:rows], mapping, declaration,
                                                            stop_gap_minutes=STOP_GAP))
            assert result['excluded_rows'] == 0
            assert result['unavailable_windows'] == 0 and result['valid_windows'] == rows // config.drift_window
            assert all('fwer_unavailable' not in point['reasons'] for point in result['points'])
            measurement = dict(rows=rows, windows=result['valid_windows'], seconds=elapsed,
                rows_per_second=rows / elapsed, windows_per_second=result['valid_windows'] / elapsed,
                result_sha256=_hash(result), memory=_memory(),
                calibration_state='first timed score may initialize lazy FWER calibration' if rows == sizes[0] else 'already initialized')
            profile['measurements'].append(measurement)
            _write(root, 'scoring-progress.json', [*results, profile])
            print(json.dumps(dict(event='scoring', profile=name, **measurement)), flush=True)
        # A repeat of the medium batch checks that warm scoring is deterministic.
        repeated, elapsed = _timed(lambda: score_snapshot(bundle, data.iloc[:3000], mapping, declaration,
                                                          stop_gap_minutes=STOP_GAP))
        medium = next(item for item in profile['measurements'] if item['rows'] == 3000)
        assert _hash(repeated) == medium['result_sha256']
        profile['repeat_3000_rows'] = dict(seconds=elapsed, result_identical=True, rows_per_second=3000 / elapsed)
        profile['fwer_split_calibration'] = getattr(bundle.health, '_fwer_split_', None)
        results.append(profile)
    report = dict(profiles=results, scope='3-feature synthetic continuous X, 60-row windows, FWER enabled; no Y/DTW.',
        limitations=['One local run; first score may include lazy calibration; no latency SLA supplied.',
            'Reduced resampling numbers must not be quoted as DEFAULT throughput.',
            'Not evidence for high-dimensional plant data, all 100000 rows, or concurrent operator throughput.',
            'Synthetic iid input can take a different detector path than correlated/drifting process data.'])
    _write(root, 'scoring.json', report)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--processes', type=int, default=20)
    parser.add_argument('--changes', type=int, default=100)
    parser.add_argument('--soak-seconds', type=float, default=180)
    parser.add_argument('--query-repeats', type=int, default=7)
    args = parser.parse_args()
    root = args.root.resolve(); allowed = (REPO / 'data' / 'engineering_review').resolve()
    if not root.is_relative_to(allowed) or root == allowed:
        raise ValueError('Use a NEW child of data/engineering_review.')
    if args.processes < 1 or args.changes < args.processes or args.soak_seconds <= 0 or args.query_repeats < 1:
        raise ValueError('Positive sizes required; changes must activate every process at least once.')
    root.mkdir(parents=True, exist_ok=False)
    start = time.perf_counter()
    metadata = dict(started_at=datetime.now(timezone.utc).isoformat(), python=sys.version,
        executable=sys.executable, platform=platform.platform(), cpu_count=os.cpu_count(),
        numpy=np.__version__, pandas=pd.__version__, sla=None, root=str(root),
        probe_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        parameters=dict(processes=args.processes, binding_changes=args.changes,
                        soak_seconds=args.soak_seconds, query_repeats=args.query_repeats),
        scope='Isolated mechanical capacity/consistency measurements; no plant-effectiveness or SLA acceptance.')
    _write(root, 'run.json', metadata)
    try:
        w, registry, models, processes, fleet = seed_fleet(root, args.processes, args.changes, args.query_repeats)
        soak_result = soak(root, w, registry, models, processes, args.soak_seconds)
        scoring_result = scoring(root)
        result = dict(**metadata, completed_at=datetime.now(timezone.utc).isoformat(),
            total_seconds=time.perf_counter() - start, verification='all stated consistency checks passed',
            fleet=fleet, soak=soak_result, scoring=scoring_result, memory=_memory())
        _write(root, 'load_report.json', result)
        print(json.dumps(dict(event='complete', report=str(root / 'load_report.json'),
                              total_seconds=result['total_seconds'])), flush=True)
    except BaseException as exc:
        _write(root, 'failure.json', dict(type=type(exc).__name__, message=str(exc), elapsed_seconds=time.perf_counter() - start))
        raise


if __name__ == '__main__':
    main()
