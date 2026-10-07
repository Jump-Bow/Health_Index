"""Frozen offline evidence and transactional display bindings; never plant deployment.

The legacy registry remains untouched. A head selects immutable evidence for one
registry namespace and process incarnation. Reading evidence never fits or scores.
"""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4
import warnings
from contextlib import contextmanager

import numpy as np

from .candidate_workspace import CandidateWorkspace, _range, _descriptor, _summary, _calibration, settings_diff
from .data_workspace import _digest, _json, _now, score_snapshot, read_model_catalog


class HeadForked(ValueError):
    """同一條線有多份互不相連的使用版本紀錄（只會出現在舊版程式搬家後重新啟用留下的資料）。"""


def _same(a, b):
    """產線身分＝製程代號＋建立時間（2026-10 P0-2）；namespace（登錄路徑）只作紀錄，不參與比對。"""
    return (isinstance(a, dict) and isinstance(b, dict) and a.get('id') == b.get('id')
            and a.get('created_at') == b.get('created_at'))


_ABSENT = object()


def _created_at(registry, pid):
    """登錄中 pid 的建立時間（含已軟刪）；pid 不在登錄回 _ABSENT；讀不到拋 ValueError（訊息含「登錄」）。"""
    try:
        data = json.loads(Path(registry).read_text(encoding='utf-8'))
        matches = [p for p in data['processes'] if p['id'] == pid]
        if not matches:
            return _ABSENT
        if len(matches) != 1: raise ValueError('製程重複')
        if not matches[0].get('created_at'): raise ValueError('缺少建立時間，無法核對製程身分')
        return matches[0]['created_at']
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f'製程登錄無法核對：{exc}') from exc


def released_heads(con):
    """已由 acknowledge 釋放的使用版本列；表只由工具建立，不存在就視為沒有。"""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='replay_head_released'").fetchone():
        return set()
    return {tuple(r) for r in con.execute('SELECT namespace, process_id, binding_id FROM replay_head_released')}


def resolve_head(rows, binding, pid, created_at, released=()):
    """決定一條線目前的使用版本（純函數；ReplayWorkspace 與 storage 共用）。

    rows：replay_heads 中 process_id=pid 的列（不分 namespace）；binding(id)→封存紀錄（讀不到拋錯）；
    created_at()→登錄中的建立時間（只在有列時才呼叫）；released：已釋放的 (namespace, pid, binding_id)。
    回傳該列 dict 或 None；身分不明、登錄讀不到、分岔一律拋 ValueError（不猜、不退回原登錄版本）。
    """
    rows = [dict(r) for r in rows if (r['namespace'], r['process_id'], r['binding_id']) not in set(released)]
    if not rows:
        return None
    ca = created_at()
    if ca is _ABSENT:
        raise ValueError(f"製程登錄裡找不到這條線（{pid}）；工作區記有它的使用版本 r{max(r['revision'] for r in rows)}。")
    candidates = []
    for row in rows:
        try:
            rec = binding(row['binding_id'])
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"使用版本紀錄無法讀取（{row['namespace']}）：{exc}") from exc
        if _same(rec.get('process'), dict(id=pid, created_at=ca)):
            candidates.append((row, rec))
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0][0]
    for row, rec in candidates:
        reached, seen, cur = set(), set(), rec
        while cur.get('previous_id') and cur['previous_id'] not in seen:
            seen.add(cur['previous_id']); reached.add(cur['previous_id'])
            try:
                cur = binding(cur['previous_id'])
            except (OSError, KeyError, TypeError, ValueError):
                break
        if all(other['binding_id'] in reached for other, _ in candidates if other is not row):
            return row
    listed = '；'.join(f"{row['namespace']} r{row['revision']}，{rec.get('created_at', '時間未知')}" for row, rec in candidates)
    raise HeadForked(f'這條線在 {len(candidates)} 個位置各有一份使用版本紀錄（{listed}），無法判斷哪一份是目前版本，'
                     f'所以暫不顯示分數。請工程師處理：先執行 verify 查看，再用 acknowledge --release-head '
                     f'"<namespace>|{pid}" --yes 指定不再使用的那一筆。')


class ReplayWorkspace(CandidateWorkspace):
    def __init__(self, root):
        super().__init__(root)
        with self._connect() as con:
            con.execute('CREATE TABLE IF NOT EXISTS replay_heads '
                        '(namespace TEXT NOT NULL, process_id TEXT NOT NULL, revision INTEGER NOT NULL, '
                        'binding_id TEXT NOT NULL, PRIMARY KEY(namespace,process_id))')

    @staticmethod
    def _namespace(registry):
        return str(Path(registry).resolve()).casefold()

    def _process(self, registry, pid):
        try:
            data = json.loads(Path(registry).read_text(encoding='utf-8'))
            matches = [p for p in data['processes'] if p['id'] == pid]
            if len(matches) != 1 or matches[0].get('deleted'):
                raise ValueError('製程不存在、重複或已移除')
            p = matches[0]
            if not p.get('created_at'): raise ValueError('缺少建立時間，無法核對製程身分')
            return dict(namespace=self._namespace(registry), id=pid, created_at=p['created_at']), p
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'製程登錄無法核對：{exc}') from exc

    def _rows(self, con, pid):
        return [dict(r) for r in con.execute('SELECT * FROM replay_heads WHERE process_id=?', (pid,))]

    def head(self, registry, pid):
        """使用版本以「製程代號＋建立時間」辨識，不看登錄路徑（2026-10 P0-2）；搬資料夾不退版。"""
        with self._connect() as con:
            rows, released = self._rows(con, pid), released_heads(con)
        return resolve_head(rows, self.binding, pid, lambda: _created_at(registry, pid), released)

    def all_head_process_ids(self):
        """所有出現過使用版本的製程代號（不分 namespace，含已釋放）；新增產線時保留不用。"""
        with self._connect() as con:
            return {r['process_id'] for r in con.execute('SELECT DISTINCT process_id FROM replay_heads')}

    def validations(self):
        return self._records('validation')

    @contextmanager
    def legacy_write_guard(self, registry, pid):
        """Serialize legacy event writes with binding commits, after expensive scoring.

        使用版本無法判斷（分岔、登錄讀不到、紀錄讀不到）時給 False：不寫舊版事件。
        """
        try:
            known = _created_at(registry, pid)
        except ValueError as exc:
            known = exc
        def created_at():
            if isinstance(known, ValueError): raise known
            return known
        with self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            try:
                head = resolve_head(self._rows(con, pid), self.binding, pid, created_at, released_heads(con))
            except ValueError:
                head = False
            yield head is None

    def validation(self, identity):
        return self._record('validation', identity)

    def source(self, source):
        kind, identity = str(source or '').partition(':')[::2]
        if kind == 'candidate':
            candidate = self.candidate(identity); plan = candidate['plan']
            return dict(reference=plan['reference'], candidate=candidate['artifact']), plan['declaration'], candidate
        if kind == 'report':
            report = self.report(identity)
            return dict(reference=report['model']), report['declaration'], None
        raise ValueError('請先選原模型檢查報告或候選模型。')

    def validate(self, inputs, *, registry_path, models_dir, request_id=None):
        if inputs.get('confirmed') is not True or not str(inputs.get('actor') or '').strip() or not str(inputs.get('note') or '').strip():
            raise ValueError('請核對對應、填寫核對人與依據後確認。')
        request_id = request_id or uuid4().hex
        prior = self._begin(dict(operation='replay_validation', inputs=inputs, namespace=self._namespace(registry_path)), request_id, 'validation')
        if prior: return prior
        try:
            artifacts, old_declaration, candidate = self.source(inputs.get('source'))
            reference_artifact = artifacts['reference']
            identity, _ = self._process(registry_path, reference_artifact['process_id'])
            origin = reference_artifact.get('process_identity')
            if origin and origin.get('created_at') and not _same(origin, identity):
                raise ValueError('來源模型的製程身分與目前登錄不同，請重新檢查原模型。')
            entry = next((m for m in read_model_catalog(registry_path, models_dir)
                          if m['id'] == reference_artifact['id'] and m['process_id'] == identity['id']), None)
            if entry is None or _digest(Path(entry['artifact_path']).read_bytes()) != reference_artifact['sha256']:
                raise ValueError('來源模型不屬於目前登錄版本或檔案已改變，請重新檢查原模型。')
            rec, frame = self.read_snapshot(inputs.get('snapshot_id'))
            d = {**old_declaration, 'feature_map': inputs.get('feature_map'), 'actor': inputs['actor'], 'note': inputs['note']}
            selected = frame[frame.machine_id == d['machine']]
            block = _range(selected, inputs.get('start'), inputs.get('end'))
            results, calibration = {}, {}
            stop_gap = self.stop_gap_minutes()  # 判斷規則設定的停機門檻；兩個模型同一個值
            for role, artifact in artifacts.items():
                model = self._model(artifact)
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter('always')
                    results[role] = score_snapshot(model, block, rec['mapping'], d, stop_gap_minutes=stop_gap)
                calibration[role] = _calibration(model, [str(m.message) for m in caught])
                if role == 'candidate':
                    calibration[role]['warnings'] = list(dict.fromkeys(
                        calibration[role]['warnings'] + candidate['calibration']['warnings']))
            reference = results['reference']
            summary = _summary(reference, results.get('candidate', reference))
            # 2026-10 3b：只有加強檢查不同時放行並在報告標示（候選依自己的長度套 D1）；窗長等其他設定不同仍拒絕
            diff = settings_diff(results, message='模型的視窗與告警設定不同，不能使用同一比較口徑')
            independence = dict(status='unconfirmed', time_overlap_rows=0, identical_training_rows=0,
                                reference_training='unknown')
            if candidate:
                plan = candidate['plan']; _, training_frame = self.read_snapshot(plan['snapshot_id'])
                train = _range(training_frame[training_frame.machine_id == plan['declaration']['machine']],
                               plan['training']['start'], plan['training']['end'])
                columns = list(artifacts['reference']['x_columns'])
                def hashes(data, declaration):
                    values = data[[declaration['feature_map'][c] for c in columns]].to_numpy(dtype='<f8')
                    values[values == 0] = 0  # canonicalize signed zero
                    return [_digest(row.tobytes()) for row in values]
                train_hashes = set(hashes(train, plan['declaration']))
                independence['time_overlap_rows'] = int(block.timestamp.between(train.timestamp.iloc[0], train.timestamp.iloc[-1]).sum())
                independence['identical_training_rows'] = sum(h in train_hashes for h in hashes(block, d))
                if independence['time_overlap_rows'] or independence['identical_training_rows']:
                    independence['status'] = 'training_overlap'
            ready = (summary['common_valid_windows'] > 0 and summary['unmatched_windows'] == 0
                     and summary['unavailable_or_degraded_windows'] == 0
                     and all(r['unavailable_windows'] == 0 for r in results.values()))
            report = dict(id=uuid4().hex, schema_version=1, title=rec['title'] + ' · 工程驗證', created_at=_now(),
                snapshot_id=rec['id'], snapshot=rec, source=inputs['source'], candidate_id=candidate['id'] if candidate else None,
                process_id=artifacts['reference']['process_id'], process_identity=identity,
                artifacts=artifacts, declaration=d, range=_descriptor(block),
                results=results, calibration=calibration, summary=summary, technical_ready=ready, independence=independence,
                settings_diff=diff,
                performance=dict(status='unknown', fpr=None, recall=None, early_warning=None, reentry=None),
                scope='offline_replay', limitations=[
                    '工程可讀取與可運算，不代表製程效能驗收。僅支援工作區連續 X 離線回播。',
                    '無 ground truth：誤報率、召回率、早於 SPC 及正常／異常回歸辨識尚待真實資料驗證。',
                    '訓練重疊只作回歸檢查；未發現重疊也不保證獨立。舊模型訓練來源未知。',
                    'Y 品質、即時接流、SMTP 與現場控制不在本次啟用範圍；不新增正式告警。'])
            return self._publish('validation', report, request_id)
        except Exception as exc:
            self._failed(request_id, exc); raise

    def _evidence(self, evidence):
        report = self._record(evidence['kind'], evidence['id'])
        role = evidence['role']
        if role not in report['artifacts']: raise ValueError('報告不含所選模型。')
        self._bytes(report['artifacts'][role])
        if report.get('snapshot_id'):
            rec, _ = self.read_snapshot(report['snapshot_id'])
            if rec != report['snapshot']: raise ValueError('資料版本與報告證據不一致。')
        return report, report['results'][role]

    def _capture_legacy(self, registry, models_dir, pid):
        """Only preparation scores once. Activation and rollback read sealed evidence."""
        from . import demo
        _, p = self._process(registry, pid)
        models = read_model_catalog(registry, models_dir)
        model = next((m for m in models if m['id'] == p.get('current_model_id') and m['process_id'] == pid), None)
        if model is None: raise ValueError('原版本模型不可用，無法建立回退快照；請先修復原版本。')
        content = Path(model['artifact_path']).read_bytes()
        path, digest = self._seal(content, '.joblib')
        bundle = self._model(dict(path=path, sha256=digest))
        tl = demo.score_timeline(str(self.root / path), p['dataset'], stop_gap_minutes=self.stop_gap_minutes())
        points = []
        for i, point in enumerate(tl.get('all_points', tl.get('points', []))):
            # 2026-10 P0-8：保留時間線的段號（換產品／停機處斷開）；舊時間線沒有段號時才用 0
            points.append({**point, 'segment': point.get('segment', 0), 'timestamp': point.get('ts'),
                'end_timestamp': point.get('evaluated_at'), 'source_rows': list(range(point['start'], point['end'])),
                'region': 'unknown'})
        if not points and tl.get('stop_gap_conflict'):  # 門檻不大於取樣間隔：講明真正原因（不是停機、不是資料壞）
            raise ValueError(tl['stop_gap_conflict']['message'])
        if not points: raise ValueError('原版本沒有可封存的評分結果，無法建立回退快照。')
        artifact = {k: v for k, v in model.items() if k != 'artifact_path'}
        artifact.update(path=path, sha256=digest, x_columns=list(bundle.x_columns))
        record = dict(id=uuid4().hex, schema_version=1, created_at=_now(), title=p['dataset'] + ' · 首次切換前快照',
            snapshot_id='', source_dataset=p['dataset'], process_id=pid, artifacts=dict(reference=artifact),
            results=dict(reference=dict(points=points, settings=dict(window=tl['window'], stop_gap_minutes=tl.get('stop_gap_minutes')),
                persisted_alarm_windows=sum(bool(s['persisted_alarm']) for s in points))),
            scope='offline_replay', performance=dict(status='unknown'),
            limitations=['封存首次切換前的模型與完整評分結果；原資料為內建 adapter，未保存原始 X 曲線。',
                         '回退顯示此快照，不重新讀取資料源，不繼承舊版 ground-truth 判定。'])
        self._publish('baseline', record)
        return dict(kind='baseline', id=record['id'], role='reference')

    def binding(self, identity):
        return self._record('binding', identity)

    def history(self, registry, pid):
        created_at = _created_at(registry, pid)
        if created_at is _ABSENT:
            return []
        records = [self.binding(r['id']) for r in self._records('binding') if r.get('process_id', pid) == pid]
        return sorted([r for r in records if _same(r['process'], dict(id=pid, created_at=created_at))],
                      key=lambda r: r['revision'], reverse=True)

    def current(self, registry, pid):
        head = self.head(registry, pid)
        if not head:
            with self._connect() as con:
                stale = [r for r in self._rows(con, pid)
                         if (r['namespace'], r['process_id'], r['binding_id']) not in released_heads(con)]
            if stale: raise ValueError('製程身分已變更或重建；不得沿用舊綁定。')
            return None
        identity, _ = self._process(registry, pid)
        b = self.binding(head['binding_id'])
        if not _same(identity, b['process']): raise ValueError('製程身分已變更或重建；不得沿用舊綁定。')
        if b['revision'] != head['revision']: raise ValueError('使用版本索引與封存紀錄不一致。')
        report, result = self._evidence(b['evidence'])
        return dict(binding=b, report=report, result=result)

    def prepare_change(self, registry, models_dir, *, validation_id=None, role='reference', rollback_id=None):
        if bool(validation_id) == bool(rollback_id): raise ValueError('請選一份驗證報告，或一個歷史回退版本。')
        initial = None
        if rollback_id:
            target = self.binding(rollback_id); pid = target['process']['id']; evidence = target['evidence']
            action = 'rollback'
        else:
            report = self.validation(validation_id)
            if not report['technical_ready']: raise ValueError('工程檢查尚有無法判讀或不可比較的視窗，不能啟用。')
            pid = report['process_id']; evidence = dict(kind='validation', id=validation_id, role=role)
            action = 'activate'
        identity, p = self._process(registry, pid)
        report, _ = self._evidence(evidence)
        if not rollback_id and not _same(report.get('process_identity'), identity):
            raise ValueError('驗證報告的製程身分不同或已重建，請重新驗證。')
        head = self.head(registry, pid)
        if head:
            current = self.binding(head['binding_id'])
            if not _same(identity, current['process']): raise ValueError('製程身分已變更，請先處理重建的製程登錄。')
        else:
            initial = self._capture_legacy(registry, models_dir, pid)
        if rollback_id and (not head or not _same(target['process'], identity)): raise ValueError('回退版本不屬於此製程身分。')
        legacy_state = dict(current_model_id=p.get('current_model_id'), dataset=p.get('dataset'))
        plan = dict(id=uuid4().hex, schema_version=1, title=p['display_name'] + ' · 版本切換預覽',
            created_at=_now(), snapshot_id=report.get('snapshot_id', ''), process=identity, display_name=p['display_name'],
            evidence=evidence, action=action, rollback_id=rollback_id, initial=initial, legacy_state=legacy_state,
            expected_revision=head['revision'] if head else -1, previous_id=head['binding_id'] if head else None,
            target_title=report['title'], scope='offline_replay')
        return self._publish('change_plan', plan)

    def commit_change(self, plan_id, registry, models_dir, approval, *, request_id=None):
        if approval.get('confirmed') is not True or not str(approval.get('actor') or '').strip() or not str(approval.get('note') or '').strip():
            raise ValueError('請確認僅離線回播，填寫執行人與更換／回退理由。')
        request_id = request_id or uuid4().hex
        prior = self._begin(dict(operation='binding_change', plan_id=plan_id, approval=approval), request_id, 'binding')
        if prior: return prior
        try:
            plan = self._record('change_plan', plan_id)
            identity, p = self._process(registry, plan['process']['id'])
            if not _same(identity, plan['process']): raise ValueError('製程身分已變更，請重新預覽。')
            if plan['legacy_state'] != dict(current_model_id=p.get('current_model_id'), dataset=p.get('dataset')):
                raise ValueError('原登錄版本已變更，請重新預覽。')
            self._evidence(plan['evidence'])
            if plan['initial']: self._evidence(plan['initial'])
            initial_id = uuid4().hex if plan['initial'] else None
            binding = dict(id=uuid4().hex, schema_version=1, created_at=_now(), title=plan['target_title'],
                snapshot_id=plan['snapshot_id'], process=identity, revision=max(1, plan['expected_revision'] + 1),
                previous_id=plan['previous_id'] or initial_id, action=plan['action'], evidence=plan['evidence'],
                rollback_id=plan['rollback_id'], approval=approval, scope='offline_replay')
            records = [binding]
            if initial_id:
                records.insert(0, {**binding, 'id': initial_id, 'title': '首次切換前快照', 'snapshot_id': '',
                    'revision': 0, 'previous_id': None, 'action': 'initial', 'evidence': plan['initial'], 'rollback_id': None})
            indexes = []
            for r in records:
                path, digest = self._seal(_json(r).encode(), '.json')
                indexes.append(dict(id=r['id'], title=r['title'], created_at=r['created_at'],
                                    snapshot_id=r['snapshot_id'], path=path, sha256=digest,
                                    namespace=identity['namespace'], process_id=identity['id']))
            with self._connect() as con:
                con.execute('BEGIN IMMEDIATE')
                rows = self._rows(con, identity['id'])
                # 交易內以同一套身分規則重查；已有使用版本就寫回那一列（搬家後不另開一列、不分岔）。
                row = resolve_head(rows, self.binding, identity['id'], lambda: identity['created_at'], released_heads(con))
                actual = row['revision'] if row else -1
                if actual != plan['expected_revision'] or (row and row['binding_id'] != plan['previous_id']):
                    raise ValueError('使用版本已變更，請重新預覽；本次未切換。')
                namespace = row['namespace'] if row else identity['namespace']
                if not row and any(r['namespace'] == namespace for r in rows):
                    namespace = f"{namespace}#{identity['created_at']}"  # 主鍵被另一次建立佔用：不覆寫舊列
                    if any(r['namespace'] == namespace for r in rows):
                        raise ValueError('使用版本紀錄位置已被佔用，請工程師執行 verify 查看；本次未切換。')
                for index in indexes:
                    con.execute('INSERT INTO candidate_records VALUES (?,?,?)', ('binding', index['id'], _json(index)))
                con.execute('INSERT OR REPLACE INTO replay_heads VALUES (?,?,?,?)',
                            (namespace, identity['id'], binding['revision'], binding['id']))
                con.execute('UPDATE jobs SET status=?,updated_at=?,result_id=? WHERE id=?',
                            ('complete', _now(), binding['id'], request_id))
            return binding
        except Exception as exc:
            self._failed(request_id, exc); raise

    def asset(self, registry, pid):
        """None means legacy; broken committed evidence is explicitly unavailable."""
        try:
            head = self.head(registry, pid)
        except ValueError as exc:  # 分岔、登錄或紀錄讀不到：明講，不退回原登錄版本
            return dict(version=None, current_model_id=None, bundle_path=None, health=None, alarm=None,
                        status='data_unavailable', workspace_revision=None, workspace_error=str(exc),
                        version_label='工作區（無法判斷）· 離線回播', dataset='工作區資料（無法讀取）')
        if not head: return None
        base = dict(version=None, current_model_id=head['binding_id'], bundle_path=None, health=None,
                    alarm=None, status='data_unavailable', workspace_revision=head['revision'],
                    version_label=f"工作區 r{head['revision']} · 離線回播", dataset='工作區資料（無法讀取）')
        try:
            view = self.current(registry, pid); report = view['report']; result = view['result']
            base.update(dataset=report['title'], workspace_report_id=report['id'])
            last = result['points'][-1] if result['points'] else None
            if last and last['health_index'] is not None and last['raw_alarm'] is not None and 'fwer_unavailable' not in last['reasons']:
                base.update(health=last['health_index'], alarm=last['persisted_alarm'],
                            status='alarm' if last['persisted_alarm'] else 'healthy',
                            pending=bool(last['raw_alarm']) and not last['persisted_alarm'])  # 最後一段單次超標：待確認
            base['evidence_time'] = last.get('end_timestamp') if last else None
        except (ValueError, OSError, KeyError) as exc:
            base['workspace_error'] = str(exc)
        return base
