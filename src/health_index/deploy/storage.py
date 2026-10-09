"""資料存放的安全網（2026-10 P0-1～P0-4）：固定位置、資料不見／損壞的判定、搬移與備份工具。

設計見 scratchpad step1/design_final.md（已經兩位獨立紅隊審查）。核心：
- 預設 MODELS_DIR＝專案 ``data/models``（不再放系統暫存）；DATA_DIR＝``data/workspace``；環境變數覆寫不變。
- 兩邊各留一份「上次看過的身分集合」manifest（只增不減）。上次有、現在沒有＝資料不見或被換掉；讀不出來＝損壞。
  兩種情況都明講路徑，並暫停可能覆寫舊紀錄的動作。``inspect`` 純讀：不建資料夾、不建 SQLite、不寫 manifest。
- 工具 ``python -m health_index.deploy.storage``：verify／backup／import-legacy／acknowledge。
  沒有任何指令會刪除或搬走來源資料。

確定性、無 LLM（Rule 5）。不碰任何偵測數學。
"""
from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import sqlite3
import sys
import tempfile
from typing import Any
from urllib.parse import quote
from uuid import uuid4
import zipfile

from .assets import registry_problem
from .replay_workspace import _ABSENT, released_heads, resolve_head
from .runner import atomic_json_write

MANIFEST = 'storage_manifest.json'
IMPORTED = 'IMPORTED_FROM.json'
BACKUP_MANIFEST = 'backup_manifest.json'
LEGACY_NAME = 'health_index_demo_models'
DEFAULT_PORT = 8051
_WRITES = ('registry_write', 'commit_binding', 'open_incident')
# 這些狀態代表「資料不見、被換掉或損壞」：此時 remember 不得把 manifest 改成目前實況（否則下一次刷新警告就消失）。
_NO_REMEMBER = {'registry_corrupt', 'registry_missing', 'registry_replaced', 'incidents_corrupt',
                'incidents_missing', 'incidents_busy', 'manifest_corrupt'}


class StorageBlocked(ValueError):
    """資料不見或損壞時，拒絕可能覆寫舊紀錄的寫入；訊息即頁首第一層文字。"""


class StorageToolError(ValueError):
    """工具拒絕執行（例如程式似乎仍在執行、資料在備份期間變動）。"""


MONITOR_LOCK = 'monitor'  # 與 monitor.LOCK_NAME 相同（DATA_DIR/monitor.lock；storage 不 import monitor，避免循環）
MONITOR_BUSY = '自動監控正在執行，請先停用工作排程或關掉監控視窗，再執行這個工具。'


@contextmanager
def monitor_idle(data_dir: Any) -> Iterator[None]:
    """備份／匯入／確認放棄追蹤期間持有自動監控的單一實例鎖（P1-M3，監控設計 §8.3）：監控正在跑 → StorageToolError；
    工具執行中監控起不來（exit 3，下一輪再跑）。從沒跑過監控（沒有鎖檔）時不建鎖檔。"""
    path = os.path.join(str(data_dir), MONITOR_LOCK)
    if not os.path.exists(path + '.lock'):
        yield
        return
    from .filelock import LockBusy, file_lock
    lock = file_lock(path, blocking=False)
    try:
        lock.__enter__()
    except LockBusy:
        raise StorageToolError(MONITOR_BUSY) from None
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


# ---------------- 位置 ----------------

def _norm(path: Any) -> str:
    """路徑比對一律用這個（大小寫、相對路徑、符號連結都正規化）。"""
    return os.path.normcase(os.path.realpath(str(path)))


def _display(path: Any) -> str:
    return os.path.realpath(str(path))


def resolve_dirs(environ: Any, project_root: Any) -> tuple[str, str, bool]:
    """回傳 (models_dir, data_dir, models_is_default)。環境變數空字串視為未設（與舊版 ``or`` 一致）。"""
    root = Path(project_root)
    models = environ.get('HEALTH_INDEX_MODELS_DIR') or ''
    data = environ.get('HEALTH_INDEX_DATA_DIR') or ''
    return (models or str(root / 'data' / 'models'), data or str(root / 'data' / 'workspace'), not models)


def default_legacy_dirs() -> list[str]:
    """舊版預設位置：codex 的系統暫存目錄，以及分岔線 C1 的使用者目錄（Q2，待使用者確認）。"""
    return [os.path.join(tempfile.gettempdir(), LEGACY_NAME),
            os.path.join(os.path.expanduser('~'), '.health_index', 'models')]


def cli(cmd: str) -> str:
    """畫面上給工程師的指令：用目前的直譯器組完整路徑，複製貼上即可執行（現場的 python 多半不是 venv）。"""
    return f'"{sys.executable}" -m health_index.deploy.storage {cmd}'


def _project_root() -> Path | None:
    root = Path(__file__).resolve().parents[3]
    return root if (root / 'frontend' / 'demo_app.py').exists() else None


@dataclass(frozen=True)
class StorageContext:
    models_dir: str
    data_dir: str
    registry_path: str
    incidents_path: str
    models_is_default: bool = False
    legacy_dirs: tuple[str, ...] = ()


def context(models_dir: Any, data_dir: Any, *, models_is_default: bool = False,
            legacy_dirs: Iterable[str] = ()) -> StorageContext:
    models = str(models_dir)
    return StorageContext(models, str(data_dir), os.path.join(models, 'registry.json'),
                          os.path.join(models, 'incidents.json'), models_is_default, tuple(legacy_dirs))


# ---------------- 判定結果 ----------------

@dataclass
class Issue:
    code: str
    level: str                      # block（阻擋）／warn（提醒）
    title: str                      # 第一層：給主管看，白話、不出現檔名
    detail: str                     # 第二層：工程師處理方式（路徑與完整指令）
    blocks: tuple[str, ...] = ()
    process_ids: tuple[str, ...] = ()


@dataclass
class StorageState:
    issues: list[Issue] = field(default_factory=list)
    lines: dict[str, str] = field(default_factory=dict)          # 逐線阻擋（workspace_moved）的說明
    bound: dict[str, tuple[Any, int]] = field(default_factory=dict)  # pid → (created_at, revision)
    unresolved: set[str] = field(default_factory=set)
    registry_absent: bool = False
    processes: list[list[Any]] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    incidents: tuple[int, int] = (0, 0)
    data_manifest: dict | None = None
    models_manifest: dict | None = None

    @property
    def codes(self) -> list[str]:
        codes = list(dict.fromkeys(i.code for i in self.issues))
        return codes or (['fresh'] if self.registry_absent else ['ok'])

    @property
    def blocking(self) -> bool:
        return any(i.level == 'block' and not i.process_ids for i in self.issues)

    def blocks(self, action: str, process_id: str | None = None) -> list[Issue]:
        return [i for i in self.issues if action in i.blocks
                and (not i.process_ids or process_id in i.process_ids)]


# ---------------- 唯讀讀取 ----------------

def _read_json(path: Any) -> tuple[str, Any, str]:
    try:
        with open(path, encoding='utf-8') as f:
            return 'ok', json.load(f), ''
    except FileNotFoundError:
        return 'absent', None, ''
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return 'corrupt', None, str(exc)


def _read_registry(path: Any) -> tuple[str, dict | None, str]:
    state, data, detail = _read_json(path)
    if state == 'ok':
        problem = registry_problem(data)
        if problem:
            return 'corrupt', None, problem
    return state, data, detail


def _read_incidents(path: Any) -> tuple[str, list | None, str]:
    """經 ``IncidentStore.snapshot()`` 加鎖讀（P1-3：不拿鎖直接讀，Windows 上會讓正在寫入的程式 os.replace 失敗）；
    檔案不存在時不拿鎖、不建任何檔。鎖被別的程式佔住到逾時 → ``'busy'``（P1-M1 驗證：原本整段畫面變空白、沒有訊息）。"""
    from .events import IncidentStore, IncidentsUnreadable
    from .filelock import LockBusy
    try:
        items = IncidentStore(str(path)).snapshot()
    except IncidentsUnreadable as exc:
        return 'corrupt', None, exc.detail
    except LockBusy as exc:
        return 'busy', None, str(exc)
    return ('absent', None, '') if items is None else ('ok', items, '')


def _incident_stats(items: list) -> tuple[int, int]:
    nums = [int(m.group(1)) for it in items if isinstance(it, dict)
            for m in [re.fullmatch(r'INC-(\d+)', str(it.get('id', '')))] if m]
    return len(items), max(nums, default=0)


def _sha(path: Any) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


class _ReadOnlyWorkspace:
    """以 SQLite ``mode=ro`` 讀資料工作區；不存在就當成沒有資料，絕不建檔、不建表。"""

    def __init__(self, data_dir: Any):
        self.root = Path(data_dir)
        self.db = self.root / 'catalog.sqlite3'
        self.con: sqlite3.Connection | None = None
        if self.db.is_file():
            uri = 'file:' + quote(self.db.resolve().as_posix(), safe='/:') + '?mode=ro'
            self.con = sqlite3.connect(uri, uri=True, timeout=15)
            self.con.row_factory = sqlite3.Row

    def close(self) -> None:
        if self.con is not None:
            self.con.close()

    def _table(self, name: str) -> bool:
        return bool(self.con is not None and self.con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())

    def heads(self) -> tuple[list[dict], set]:
        if not self._table('replay_heads'):
            return [], set()
        assert self.con is not None
        return [dict(r) for r in self.con.execute('SELECT * FROM replay_heads')], released_heads(self.con)

    def binding(self, identity: str) -> dict:
        if not self._table('candidate_records'):
            raise ValueError('找不到已保存的候選紀錄，請重新選擇。')
        assert self.con is not None
        row = self.con.execute("SELECT body FROM candidate_records WHERE kind='binding' AND id=?", (identity,)).fetchone()
        if not row:
            raise ValueError('找不到已保存的候選紀錄，請重新選擇。')
        index = json.loads(row['body'])
        root = self.root.resolve()
        path = (root / index['path']).resolve()
        if not path.is_relative_to(root):
            raise ValueError('檔案路徑超出資料工作區。')
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != index['sha256']:
            raise ValueError('檔案摘要不符，完整性檢查未通過。')
        record = json.loads(content)
        if record.get('schema_version') != 1:
            raise ValueError('候選紀錄格式不支援。')
        return record


def _legacy_info(path: Any) -> dict | None:
    """舊位置有資料＝registry 可解析且 processes 非空，或 batch_analyses 內有任何檔案；沒有就回 None。"""
    folder = Path(path)
    if not folder.is_dir():
        return None
    state, reg, _ = _read_registry(folder / 'registry.json')
    processes = (reg or {}).get('processes', []) if state == 'ok' else []
    batch = sorted((p.relative_to(folder).as_posix(), p.stat().st_size)
                   for p in (folder / 'batch_analyses').rglob('*') if p.is_file()) \
        if (folder / 'batch_analyses').is_dir() else []
    if not processes and not batch:
        return None
    reg_sha = _sha(folder / 'registry.json') if (folder / 'registry.json').is_file() else ''
    fingerprint = hashlib.sha256(json.dumps([reg_sha, batch]).encode()).hexdigest()
    mtime = (folder / 'registry.json').stat().st_mtime if (folder / 'registry.json').is_file() else None
    return dict(path=_display(folder), norm=_norm(folder), fingerprint=fingerprint, n=len(processes),
                active=sum(1 for p in processes if not p.get('deleted')), batch=len(batch),
                updated=datetime.fromtimestamp(mtime).isoformat(timespec='seconds') if mtime else '未知')


def _legacy_handled(info: dict, models_dir: Any, dm: dict | None) -> bool:
    _, imported, _ = _read_json(Path(models_dir) / IMPORTED)
    seen = [(_norm(x.get('source', '')), x.get('fingerprint')) for x in (imported or {}).get('imports', [])
            if isinstance(x, dict)] if isinstance(imported, dict) else []
    seen += [(_norm(x.get('path', '')), x.get('fingerprint')) for x in (dm or {}).get('ignored_legacy', [])
             if isinstance(x, dict)]
    return (info['norm'], info['fingerprint']) in seen


def _mm_nonempty(mm: dict | None) -> bool:
    return any(entry.get('bound') for entry in ((mm or {}).get('workspaces') or {}).values()
               if isinstance(entry, dict))


# ---------------- 判定（純讀）----------------

def _l2(rev: int, data_dir: str) -> str:
    return (f'這條線上次使用工作區 r{rev}（紀錄在 {data_dir}）；目前的資料工作區找不到這筆紀錄，'
            '所以暫不顯示分數，也不會改用舊模型。')


def inspect(ctx: StorageContext) -> StorageState:
    """判定目前資料狀態（不改任何資料檔：不建 Workspace、不建資料夾、不寫 manifest；SQLite 以 mode=ro 開啟）。

    P1-3 起：事件檔存在時會加鎖讀，旁邊可能建立 ``incidents.json.lock``（沒有資料；備份與匯入會跳過）。"""
    st = StorageState()
    issues = st.issues
    reg_state, reg, reg_detail = _read_registry(ctx.registry_path)
    inc_state, incs, inc_detail = _read_incidents(ctx.incidents_path)
    manifests = []
    for path in (Path(ctx.data_dir) / MANIFEST, Path(ctx.models_dir) / MANIFEST):
        state, value, detail = _read_json(path)
        if state == 'corrupt' or (state == 'ok' and not isinstance(value, dict)):
            issues.append(Issue('manifest_corrupt', 'warn', '資料檢查紀錄檔無法讀取，系統暫時無法比對上次的狀態。',
                                f'{path} 無法讀取（{detail or "內容不是物件"}）。請工程師執行 {cli("verify")} 查看；'
                                '這個檔案只用來比對，系統不會覆寫它。'))
            value = None
        manifests.append(value if state == 'ok' else None)
    dm, mm = manifests
    st.data_manifest, st.models_manifest = dm, mm
    st.registry_absent = reg_state == 'absent'
    processes = (reg or {}).get('processes', []) if reg_state == 'ok' else []
    st.processes = [[p['id'], p.get('created_at')] for p in processes]
    st.models = [m['id'] for m in (reg or {}).get('models', [])] if reg_state == 'ok' else []
    if inc_state == 'ok':
        st.incidents = _incident_stats(incs or [])
    current = {(p, c) for p, c in st.processes}
    last = (dm or {}).get('registry') or {}
    last_procs = {(x[0], x[1]) for x in last.get('processes', []) if isinstance(x, list) and len(x) == 2}
    last_models = set(last.get('models', []))
    last_dir = last.get('models_dir') or '（未記錄）'
    last_time = last.get('updated_at') or '未記錄時間'

    ws = _ReadOnlyWorkspace(ctx.data_dir)
    try:
        rows, released = ws.heads()
        live = [r for r in rows if (r['namespace'], r['process_id'], r['binding_id']) not in released]
        read_block = _WRITES
        if reg_state == 'corrupt':
            issues.append(Issue('registry_corrupt', 'block', '模型資料檔損壞，系統已暫停新增、建模與刪除。請聯絡工程師。',
                                f'{ctx.registry_path} 無法讀取（{reg_detail}），系統沒有更動它。請關閉程式並從備份還原這個檔案；'
                                f'可先執行 {cli("verify")}', read_block))
        elif reg_state == 'absent':
            if last_procs or live or _mm_nonempty(mm):
                pids = sorted({r['process_id'] for r in live}) or ['（無）']
                here = '' if _norm(last_dir) == _norm(ctx.models_dir) else f'目前程式指向 {_display(ctx.models_dir)}，'
                issues.append(Issue(
                    'registry_missing', 'block', '找不到原本的模型資料，系統已暫停新增與建模。請聯絡工程師，不要重新建立產線。',
                    f'上次（{last_time}）模型資料在 {last_dir}，有 {len(last_procs)} 條產線、{len(last_models)} 個模型版本；'
                    f'{here}那裡沒有 registry.json。工作區記有使用版本的產線代號：{"、".join(pids)}。'
                    f'① 資料夾被搬走：把整個資料夾放回原處，或設定 HEALTH_INDEX_MODELS_DIR 指到新位置後重新啟動；'
                    f'② 有備份：關閉程式後執行 {cli("verify <備份.zip>")}，確認後解壓放回；'
                    f'③ 確定不要舊資料：{cli("acknowledge --yes")}', read_block))
        else:
            gone_p, gone_m = last_procs - current, last_models - set(st.models)
            if gone_p or gone_m:
                names = '、'.join(sorted(p for p, _ in gone_p) + sorted(gone_m))
                fix = f'若放錯備份，請放回較新的版本；確定要用這份，執行 {cli("acknowledge --yes")}'
                if current <= last_procs and set(st.models) <= last_models:
                    title = (f'模型資料比上次少了 {len(gone_p)} 條產線'
                             + (f'、{len(gone_m)} 個模型版本' if gone_m else '')
                             + '，可能是還原到較舊的備份；系統已暫停新增與建模。')
                    issues.append(Issue('registry_replaced', 'block', title, f'少了：{names}。{fix}', read_block))
                else:
                    issues.append(Issue('registry_replaced', 'block', '目前的模型資料和上次不是同一份，系統已暫停新增與建模。',
                                        f'上次的 {names} 不在 {_display(ctx.models_dir)} 的登錄中。{fix}', read_block))
        if ctx.models_is_default and (reg_state == 'absent' or (reg_state == 'ok' and not processes)):
            for folder in ctx.legacy_dirs:
                info = _legacy_info(folder)
                if info and _norm(folder) != _norm(ctx.models_dir) and not _legacy_handled(info, ctx.models_dir, dm):
                    issues.append(Issue(
                        'legacy_pending', 'block', '在舊的預設位置找到模型資料，系統已暫停新增產線。',
                        f'新版改把模型存在 {_display(ctx.models_dir)}，不會自動搬移舊資料。請聯絡工程師處理，處理前請不要新增或重建產線。'
                        f'舊位置 {info["path"]}（{info["n"]} 條產線紀錄，其中 {info["active"]} 條使用中；'
                        f'{info["batch"]} 份已存批次分析；最後更新 {info["updated"]}）。'
                        f'要沿用：先關閉本程式，再執行 {cli("import-legacy --from " + chr(34) + info["path"] + chr(34))}；'
                        f'不使用舊資料：執行 {cli("acknowledge --ignore-legacy --yes")}', ('registry_write',)))
        if inc_state == 'corrupt':
            issues.append(Issue('incidents_corrupt', 'block', '事件紀錄檔損壞，未結事件無法確認；系統不會開新事件。產線狀態照常顯示。',
                                f'{ctx.incidents_path} 無法讀取（{inc_detail}），系統沒有更動它。請從備份還原。', ('open_incident',)))
        elif inc_state == 'busy':  # 暫時讀不到：不當成「不見了」，也不在這一輪開新事件；重新整理即可
            issues.append(Issue('incidents_busy', 'warn', '另一個程式正在寫入待辦紀錄，這次沒讀到；請稍後重新整理。產線狀態照常顯示。',
                                f'{ctx.incidents_path} 的鎖被佔用到逾時（{inc_detail}）。若一直如此，請確認是否有程式卡住'
                                '（例如自動監控），關掉後再重新整理。', ('open_incident',)))
        else:
            rec = last.get('incidents') or {}
            count, max_id = int(rec.get('count', 0) or 0), int(rec.get('max_id', 0) or 0)
            if count > 0 and (inc_state == 'absent' or st.incidents[0] < count or st.incidents[1] < max_id):
                now = '找不到檔案' if inc_state == 'absent' else f'只有 {st.incidents[0]} 件'
                issues.append(Issue('incidents_missing', 'block', '找不到原本的事件紀錄，未結事件數暫時無法確認；系統先不開新事件。',
                                    f'{ctx.incidents_path} 上次有 {count} 件（最大編號 INC-{max_id:04d}），現在{now}。'
                                    f'請從備份還原 incidents.json；確定不要舊紀錄：{cli("acknowledge --yes")}', ('open_incident',)))
        if reg_state == 'ok':
            created = {p['id']: p.get('created_at') for p in processes}
            orphans = []
            by_pid: dict[str, list[dict]] = {}
            for r in live:
                by_pid.setdefault(r['process_id'], []).append(r)
                try:
                    proc = ws.binding(r['binding_id']).get('process') or {}
                    if (proc.get('id'), proc.get('created_at')) not in current:
                        orphans.append(f"{r['process_id']}（r{r['revision']}）")
                except (OSError, KeyError, TypeError, ValueError):
                    pass  # 讀不到的紀錄由該線的 workspace_error 明講
            for pid, prow in by_pid.items():
                try:
                    head = resolve_head(prow, ws.binding, pid, lambda pid=pid: created.get(pid, _ABSENT), released)
                    if head:
                        st.bound[pid] = (created[pid], int(head['revision']))
                except ValueError:
                    st.unresolved.add(pid)
            # 2026-10 P1-7（監控設計 §5.1，P0-3 精神）：用自家資料（ws- 資料集）的線，資料版本在目前的資料管理資料夾
            # 找不到或摘要不符 → 這條線列一筆（唯讀檢查），不擋其他線、不擋寫入；首頁該線另寫原因。
            # P1-M4 收尾：資料版本紀錄整筆找不到時，訊息用模型紀錄（provenance）存的資料版本標題，不印內部代號；
            # 檢查本身拋出任何沒預期的例外，也只變成這條線的提醒（不讓所有頁面一起出錯）。
            from . import workspace_datasets as _wsd
            titles = {(m.get('process_id'), (m.get('provenance') or {}).get('dataset')):
                      (m.get('provenance') or {}).get('snapshot_title')
                      for m in (reg or {}).get('models', []) if (m.get('provenance') or {}).get('snapshot_title')}
            for p in processes:
                if p.get('deleted') or not _wsd.is_own(p.get('dataset')):
                    continue
                try:
                    problem = _wsd.check(ctx.data_dir, p['dataset'], title=titles.get((p['id'], p['dataset'])))
                except Exception as exc:  # noqa: BLE001 - 逐線隔離（P0-3）
                    issues.append(Issue('workspace_data_error', 'warn',
                                        f'「{p.get("display_name") or p["id"]}」的自家資料這次檢查不了，這條線可能暫時無法'
                                        '評分；其他產線不受影響。',
                                        f'檢查資料版本時發生沒有預期的錯誤（{type(exc).__name__}：{exc}）。請工程師確認資料管理'
                                        f'資料夾中這份資料檔是否完好、可讀（產線代號 {p["id"]}）；{cli("verify")} 只會再顯示這段'
                                        '同樣的訊息。', (), (p['id'],)))
                    continue
                if problem:
                    issues.append(Issue('workspace_data_missing', 'warn',
                                        f'「{p.get("display_name") or p["id"]}」找不到建模用的自家資料，這條線暫時無法評分；'
                                        '其他產線不受影響。',
                                        f'{problem}（產線代號 {p["id"]}）', (), (p['id'],)))
            if orphans:
                issues.append(Issue('workspace_orphans', 'warn',
                                    f'資料工作區有 {len(orphans)} 筆使用版本紀錄不屬於目前任何產線（不影響目前顯示）。',
                                    f'代號：{"、".join(orphans)}。若是登錄被換掉，請先處理；確定不再需要：'
                                    f'{cli("acknowledge --yes")}（只標記，不刪除紀錄）'))
            live_procs = {p['id']: p.get('created_at') for p in processes if not p.get('deleted')}
            moved_from = set()
            for entry in ((mm or {}).get('workspaces') or {}).values():
                if not isinstance(entry, dict):
                    continue
                for item in entry.get('bound', []):
                    pid, ca, rev = item[0], item[1], int(item[2])
                    if pid in st.unresolved or live_procs.get(pid, _ABSENT) != ca:
                        continue
                    cur = st.bound.get(pid)
                    if cur is None or cur[1] < rev:
                        st.lines[pid] = _l2(rev, entry.get('data_dir', '（未記錄）'))
                        moved_from.add(entry.get('data_dir', '（未記錄）'))
            wid = (dm or {}).get('workspace_id')
            if st.lines:
                issues.append(Issue('workspace_moved', 'block',
                                    f'有 {len(st.lines)} 條產線找不到上次使用的版本紀錄，這些產線暫不顯示分數。',
                                    f'上次的資料工作區在 {"、".join(sorted(moved_from))}，目前是 {_display(ctx.data_dir)}。'
                                    '請把 HEALTH_INDEX_DATA_DIR 指回原處，或放回備份後重新啟動；確定不再使用：'
                                    f'{cli("acknowledge --yes")}', ('commit_binding', 'open_incident'), tuple(sorted(st.lines))))
            elif isinstance(lw := (mm or {}).get('last_workspace'), dict) and lw.get('workspace_id') != wid:
                issues.append(Issue('workspace_moved', 'warn', '目前的資料工作區不是上次那一份，以前上傳的資料與報告可能在別處。',
                                    f'上次在 {lw.get("data_dir", "（未記錄）")}；確認無誤後執行 '
                                    f'{cli("acknowledge --yes")} 可消除這則提醒'))
    finally:
        ws.close()
    return st


def require_writable(ctx: StorageContext, action: str, *, process_id: str | None = None) -> StorageState:
    """寫入擋板：資料不見或損壞時拋 StorageBlocked（訊息即第一層文字）；可寫時回傳本次判定。"""
    st = inspect(ctx)
    hits = st.blocks(action, process_id)
    if hits:
        raise StorageBlocked('；'.join(dict.fromkeys(i.title.rstrip('。') for i in hits)) + '。')
    return st


# ---------------- 記住（只增不減）----------------

def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def _write_json(path: Any, value: Any) -> None:
    atomic_json_write(value, str(path))


def remember(ctx: StorageContext, st: StorageState) -> None:
    """把這次看到的身分集合併入兩份 manifest（聯集／取大值）。資料不見或損壞時整個不寫；沒有東西可記時不建資料夾。

    寫入順序固定：先 DATA_DIR（產生 workspace_id），再 MODELS_DIR。
    """
    if set(st.codes) & _NO_REMEMBER:
        return
    if not st.processes and not st.incidents[0] and not st.bound:
        return
    dm: dict[str, Any] = json.loads(json.dumps(st.data_manifest)) if st.data_manifest else \
        dict(schema_version=1, workspace_id=uuid4().hex, ignored_legacy=[], acknowledged=[])
    old = dm.get('registry') or {}
    procs ={tuple(x) for x in old.get('processes', [])} | {tuple(x) for x in st.processes}
    rec = old.get('incidents') or {}
    new = dict(models_dir=_display(ctx.models_dir), processes=sorted([list(x) for x in procs], key=str),
               models=sorted(set(old.get('models', [])) | set(st.models)),
               incidents=dict(count=max(int(rec.get('count', 0) or 0), st.incidents[0]),
                              max_id=max(int(rec.get('max_id', 0) or 0), st.incidents[1])))
    if not st.data_manifest or {k: v for k, v in old.items() if k != 'updated_at'} != new:
        dm['registry'] = {**new, 'updated_at': _now()}
        _write_json(Path(ctx.data_dir) / MANIFEST, dm)
    wid = dm['workspace_id']
    mm: dict[str, Any] = json.loads(json.dumps(st.models_manifest)) if st.models_manifest else \
        dict(schema_version=1, workspaces={})
    changed = not st.models_manifest
    if st.bound:
        entry = mm.setdefault('workspaces', {}).get(wid) or {}
        merged = {x[0]: (x[1], int(x[2])) for x in entry.get('bound', [])}
        for pid, (ca, rev) in st.bound.items():
            if pid not in merged or merged[pid][0] != ca or merged[pid][1] < rev:
                merged[pid] = (ca, rev)
        bound = sorted([[pid, ca, rev] for pid, (ca, rev) in merged.items()], key=str)
        if bound != entry.get('bound') or entry.get('data_dir') != _display(ctx.data_dir):
            mm['workspaces'][wid] = dict(data_dir=_display(ctx.data_dir), bound=bound, updated_at=_now())
            changed = True
    lw = mm.get('last_workspace')
    if not isinstance(lw, dict):
        mm['last_workspace'] = dict(workspace_id=wid, data_dir=_display(ctx.data_dir)); changed = True
    elif lw.get('workspace_id') == wid and lw.get('data_dir') != _display(ctx.data_dir):
        lw['data_dir'] = _display(ctx.data_dir); changed = True
    if changed:
        _write_json(Path(ctx.models_dir) / MANIFEST, mm)


def reserved_ids(ctx: StorageContext) -> set[str]:
    """新增產線時要避開的代號：事件出現過的製程、工作區所有使用版本列（含已釋放）、資料夾內模型檔名、
    判斷規則設定檔裡有各線設定的代號（P1-0：新線不會拿到帶殘留設定的代號）。

    事件檔或判斷規則設定檔讀不到時拋錯（新增產線失敗並說明原因），不猜。
    """
    from . import policy
    from .events import IncidentStore
    ids = {str(it.get('product')) for it in IncidentStore(ctx.incidents_path).snapshot() or [] if isinstance(it, dict)}
    ids |= set(policy.read(ctx.data_dir)['lines'])
    ws = _ReadOnlyWorkspace(ctx.data_dir)
    try:
        rows, _ = ws.heads()
    finally:
        ws.close()
    ids |= {r['process_id'] for r in rows}
    folder = Path(ctx.models_dir)
    if folder.is_dir():
        ids |= {p.name[:-len('.joblib')].rsplit('__v', 1)[0] for p in folder.glob('*__v*.joblib')}
    return ids


# ---------------- 工具：檢查 ----------------

def _model_file_lines(registry_path: Path, models_dir: Path) -> list[str]:
    state, reg, detail = _read_registry(registry_path)
    if state != 'ok' or reg is None:
        return []
    lines, referenced = [], set()
    for m in reg.get('models', []):
        path = str(m.get('path') or '')
        referenced.add(_norm(models_dir / path))
        if path and not (models_dir / path).is_file():
            tag = '[提醒]' if m.get('deleted') else '[問題]'
            extra = '（已軟刪的版本）' if m.get('deleted') else ''
            lines.append(f'{tag} 登錄記載的模型檔 {path}{extra} 不存在，未補造；該版本無法使用。')
    if models_dir.is_dir():
        for p in sorted(models_dir.glob('*.joblib')):
            if _norm(p) not in referenced:
                lines.append(f'[提醒] 有未被登錄引用的模型檔 {p.name}（未更動）；之後若重建同代號產線，系統會拒絕覆寫它。')
    return lines


def _verify_dirs(models_dir: Path, data_dir: Path, registry_path: Path, incidents_path: Path) -> list[str]:
    lines = []
    if not models_dir.is_dir():
        lines.append(f'[提醒] 模型資料夾不存在：{models_dir}')
    state, reg, detail = _read_registry(registry_path)
    if state == 'absent':
        lines.append(f'[提醒] 找不到 {registry_path}')
    elif state == 'corrupt':
        lines.append(f'[問題] {registry_path} 無法讀取（{detail}）')
    else:
        procs = (reg or {}).get('processes', [])
        lines.append(f'[正常] 製程登錄可讀：{len(procs)} 條產線（{sum(1 for p in procs if not p.get("deleted"))} 條使用中）、'
                     f'{len((reg or {}).get("models", []))} 個模型版本')
    lines += _model_file_lines(registry_path, models_dir)
    state, incs, detail = _read_incidents(incidents_path)
    if state == 'corrupt':
        lines.append(f'[問題] {incidents_path} 無法讀取（{detail}）')
    elif state == 'busy':
        lines.append(f'[提醒] {incidents_path} 正被另一個程式寫入，這次沒讀到（{detail}）；請稍後再執行一次')
    elif state == 'ok':
        lines.append(f'[正常] 事件紀錄可讀：{len(incs or [])} 件')
    batch = models_dir / 'batch_analyses'
    if batch.is_dir():
        lines.append(f'[正常] 已存批次分析 {sum(1 for p in batch.rglob("*") if p.is_file())} 個檔案')
    ws = _ReadOnlyWorkspace(data_dir)
    try:
        if ws.con is None:
            lines.append(f'[提醒] 資料工作區沒有 catalog.sqlite3：{data_dir}')
            return lines
        ok = ws.con.execute('PRAGMA integrity_check').fetchone()[0]
        lines.append('[正常] SQLite 完整性檢查通過' if ok == 'ok' else f'[問題] SQLite 完整性檢查未通過：{ok}')
        broken = 0
        for table, pk, dk in [('uploads', 'path', 'sha256'), ('reports', 'path', 'sha256'),
                              ('candidate_records', 'path', 'sha256'), ('snapshots', 'data_path', 'data_sha256')]:
            if not ws._table(table):
                continue
            for row in ws.con.execute(f'SELECT body FROM {table}'):
                body = json.loads(row['body'])
                if pk not in body:
                    continue
                path = data_dir / body[pk]
                if not path.is_file() or _sha(path) != body.get(dk):
                    broken += 1
                    lines.append(f'[問題] 索引指向的封存檔不存在或摘要不符：{body[pk]}（{table}）')
        if not broken:
            lines.append('[正常] 封存檔都存在且摘要相符')
        rows, released = ws.heads()
        created = {p['id']: p.get('created_at') for p in (reg or {}).get('processes', [])} if reg else {}
        by_pid: dict[str, list[dict]] = {}
        for r in rows:
            key = (r['namespace'], r['process_id'], r['binding_id'])
            if key in released:
                lines.append(f"[提醒] 已釋放的使用版本列：{r['namespace']}|{r['process_id']} r{r['revision']}")
                continue
            by_pid.setdefault(r['process_id'], []).append(r)
            try:
                ws.binding(r['binding_id'])
            except (OSError, KeyError, TypeError, ValueError) as exc:
                lines.append(f"[問題] 使用版本 {r['namespace']}|{r['process_id']} 指到讀不到的紀錄：{exc}")
        for pid, prow in sorted(by_pid.items()):
            if reg is None:
                lines.append(f'[提醒] {pid}：登錄讀不到，無法核對使用版本')
                continue
            try:
                head = resolve_head(prow, ws.binding, pid, lambda pid=pid: created.get(pid, _ABSENT), released)
                lines.append(f"[正常] {pid}：使用工作區 r{head['revision']}" if head
                             else f'[提醒] {pid}：工作區列不屬於目前登錄的這次建立（孤兒）')
            except ValueError as exc:
                lines.append(f'[問題] {pid}：{exc}')
    finally:
        ws.close()
    return lines


def _unsafe(name: str) -> bool:
    n = name.replace('\\', '/')
    return n.startswith('/') or bool(re.match(r'^[A-Za-z]:', n)) or '..' in PurePosixPath(n).parts


def _verify_zip(path: Any) -> tuple[int, list[str]]:
    lines: list[str] = []
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if not n.endswith('/')]
            bad = [n for n in names if _unsafe(n)]
            if bad:
                return 1, [f'[問題] 拒絕：備份內含不安全的路徑 {bad}，未解壓任何檔案。']
            if BACKUP_MANIFEST not in names:
                return 1, [f'[問題] 備份缺少 {BACKUP_MANIFEST}，無法核對內容。']
            manifest = json.loads(z.read(BACKUP_MANIFEST))
            expected = {f['path']: f for f in manifest.get('files', [])}
            actual = set(names) - {BACKUP_MANIFEST}
            for n in sorted(set(expected) - actual):
                lines.append(f'[問題] 備份缺少檔案 {n}')
            for n in sorted(actual - set(expected)):
                lines.append(f'[問題] 備份多出未列在清單的檔案 {n}')
            for n in sorted(actual & set(expected)):
                try:
                    data = z.read(n)
                except (zipfile.BadZipFile, OSError) as exc:
                    lines.append(f'[問題] {n} 無法讀取（{exc}）')
                    continue
                if hashlib.sha256(data).hexdigest() != expected[n]['sha256'] or len(data) != expected[n]['size']:
                    lines.append(f'[問題] {n} 摘要不符（內容已改變）')
            if lines:
                return 1, lines
            lines.append(f'[正常] {len(actual)} 個檔案與清單的 SHA256 全部相符（備份時間 {manifest.get("created_at")}）')
            work = tempfile.mkdtemp(prefix='health_index_verify_')
            try:
                z.extractall(work)
                m, d = Path(work) / 'models', Path(work) / 'workspace'
                lines += _verify_dirs(m, d, m / 'registry.json', m / 'incidents.json')
            finally:
                shutil.rmtree(work, ignore_errors=True)
    except (zipfile.BadZipFile, OSError, ValueError, KeyError) as exc:
        return 1, [f'[問題] 備份檔無法讀取：{exc}']
    return (1 if any(x.startswith('[問題]') for x in lines) else 0), lines


def verify(ctx: StorageContext, zip_path: Any = None) -> tuple[int, list[str]]:
    """檢查目前資料（或一份備份 zip）；全部唯讀。結束碼 1＝有問題。"""
    if zip_path is not None:
        return _verify_zip(zip_path)
    st = inspect(ctx)
    lines = [f'[正常] 模型資料夾：{_display(ctx.models_dir)}', f'[正常] 資料工作區：{_display(ctx.data_dir)}']
    for i in st.issues:
        lines.append(f"{'[問題]' if i.level == 'block' else '[提醒]'} {i.title} {i.detail}")
    if not st.issues:
        lines.append(f'[正常] 判定：{st.codes[0]}（上次記錄的產線與事件都在）')
    lines.append(f'[正常] 目前登錄 {len(st.processes)} 條產線紀錄、{len(st.models)} 個模型版本、{st.incidents[0]} 件事件；'
                 f'工作區使用版本 {len(st.bound)} 條')
    for folder in ctx.legacy_dirs:
        info = _legacy_info(folder)
        if info:
            lines.append(f"[提醒] 舊位置 {info['path']} 有資料（{info['n']} 條產線紀錄、{info['batch']} 份批次分析）")
    lines += _verify_dirs(Path(ctx.models_dir), Path(ctx.data_dir), Path(ctx.registry_path), Path(ctx.incidents_path))
    return (1 if any(x.startswith('[問題]') for x in lines) else 0), lines


# ---------------- 工具：備份 ----------------

def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(('127.0.0.1', int(port)), timeout=0.5):
            return True
    except OSError:
        return False


def _inside(path: Path, folder: Path) -> bool:
    try:
        return Path(_norm(path)).is_relative_to(Path(_norm(folder)))
    except ValueError:
        return False


def _collect(folder: Path, exclude: list[Path], skip_names: Iterable[str] = ()) -> list[Path]:
    skip = set(skip_names)
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.rglob('*') if p.is_file() and not p.name.endswith(('.tmp', '.lock'))
                  and p.name not in skip and not any(_inside(p, e) for e in exclude))  # .lock 只是檔案鎖（P1-3），不打包


def _zip_add(zf: zipfile.ZipFile, src: Any, arcname: str) -> None:
    zf.write(src, arcname)


def _sqlite_copy(src_path: Any, dst_path: Any) -> None:
    """用 SQLite 的 backup API 複製一個資料庫（唯讀開來源；不直接拷貝檔案位元組，避免拿到寫到一半的頁）。"""
    src = sqlite3.connect('file:' + quote(Path(src_path).resolve().as_posix(), safe='/:') + '?mode=ro', uri=True)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()


def _place(tmp: Path, final: Path) -> None:
    """把暫存檔落地到 final；final 已存在就拒絕（絕不覆寫）。"""
    try:
        os.link(tmp, final)
    except FileExistsError:
        raise
    except OSError:
        if final.exists():
            raise FileExistsError(str(final))
        os.rename(tmp, final)
    finally:
        tmp.unlink(missing_ok=True)


def backup(ctx: StorageContext, out_dir: Any, *, port: int = DEFAULT_PORT) -> Path:
    """停機備份成一個 zip（內含每個檔的 SHA256 清單）。工具無法確認程式已停止（NOT VERIFIED），停機由操作者負責。
    自動監控正在執行時拒絕（P1-M3）；備份期間持有監控的鎖。"""
    with monitor_idle(ctx.data_dir):
        return _backup(ctx, out_dir, port=port)


def _backup(ctx: StorageContext, out_dir: Any, *, port: int) -> Path:
    if _port_open(port):
        raise StorageToolError(f'127.0.0.1:{port} 有程式在監聽，程式似乎仍在執行，請先關閉再備份。'
                               '（工具無法確認程式已停止，停機由操作者負責。）')
    models, data, out = Path(ctx.models_dir), Path(ctx.data_dir), Path(out_dir)
    # P1-M5（監控設計 §8.3、B1）：DATA_DIR 下每個 SQLite 檔（catalog.sqlite3 與 streams/ 的資料流）都用 SQLite 的
    # backup API 複製；任何一個旁邊有 -journal／-wal＝還有程式在寫或上次沒正常結束 → 拒絕備份
    dbs = sorted(p for p in _collect(data, [out]) if p.suffix == '.sqlite3')
    for db in dbs:
        for suffix in ('-journal', '-wal'):
            if Path(str(db) + suffix).exists():
                where = db.relative_to(data).as_posix()
                raise StorageToolError(f'{where}{suffix} 存在，程式似乎仍在執行或上次未正常結束，請先關閉程式再備份。')
    first = ('registry.json', 'incidents.json', MANIFEST)
    model_files = _collect(models, [data, out])
    model_files = [models / n for n in first if (models / n) in model_files] + \
        [p for p in model_files if p.parent != models or p.name not in first]
    data_files = [p for p in _collect(data, [out]) if not p.name.endswith(('.sqlite3', '.sqlite3-journal', '.sqlite3-wal'))]
    data_files = sorted(data_files, key=lambda p: (not _inside(p, data / 'artifacts'), str(p)))
    watched = model_files + data_files
    before = {str(p): _sha(p) for p in watched}
    out.mkdir(parents=True, exist_ok=True)
    final = out / f'health_index_backup_{datetime.now():%Y%m%d-%H%M%S}.zip'
    if final.exists():
        raise StorageToolError(f'備份檔已存在，未覆寫：{final}')
    tmp = out / f'.{final.name}.{uuid4().hex}.tmp'
    work = Path(tempfile.mkdtemp(prefix='health_index_backup_'))
    try:
        names = []
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
            for k, db in enumerate(dbs):
                name = 'workspace/' + db.relative_to(data).as_posix()
                copy = work / f'{k}_{db.name}'
                _sqlite_copy(db, copy)
                _zip_add(z, copy, name); names.append(name)
            for p in data_files:
                name = 'workspace/' + p.relative_to(data).as_posix()
                _zip_add(z, p, name); names.append(name)
            for p in model_files:
                name = 'models/' + p.relative_to(models).as_posix()
                _zip_add(z, p, name); names.append(name)
        if {str(p): _sha(p) for p in watched if p.exists()} != before:
            raise StorageToolError('備份期間資料有變動，已中止，未留下備份檔。請確認程式已關閉後重試。')
        st = inspect(ctx)
        with zipfile.ZipFile(tmp, 'a', zipfile.ZIP_DEFLATED) as z:
            files = []
            for n in names:
                content = z.read(n)
                files.append(dict(path=n, size=len(content), sha256=hashlib.sha256(content).hexdigest()))
            z.writestr(BACKUP_MANIFEST, json.dumps(dict(
                schema_version=1, created_at=_now(), models_dir=_display(models), data_dir=_display(data),
                workspace_id=(st.data_manifest or {}).get('workspace_id'), processes=st.processes,
                models=st.models, incidents=dict(count=st.incidents[0], max_id=st.incidents[1]),
                files=files), ensure_ascii=False, indent=2))
        code, lines = _verify_zip(tmp)
        if code:
            raise StorageToolError('備份自我檢查未通過，未留下備份檔：' + '；'.join(x for x in lines if x.startswith('[問題]')))
        _place(tmp, final)
        return final
    finally:
        tmp.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)


# ---------------- 工具：匯入舊位置 ----------------

def _copy_new(source: Path, dest: Path) -> None:
    """只建立新檔：先寫同資料夾暫存檔並核對 SHA256，再以 hard link 落地；目標已存在拋 FileExistsError（絕不覆寫）。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    content = source.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    tmp = dest.parent / f'.{dest.name}.{uuid4().hex}.tmp'
    try:
        with open(tmp, 'xb') as f:
            f.write(content); f.flush(); os.fsync(f.fileno())
        if _sha(tmp) != digest:
            raise OSError(f'暫存檔核對不符：{tmp}')
        try:
            os.link(tmp, dest)
        except FileExistsError:
            raise
        except OSError:  # 檔案系統不支援 hard link（NOT VERIFIED：FAT／網路磁碟）→ 獨佔建立
            with open(dest, 'xb') as f:
                f.write(content); f.flush(); os.fsync(f.fileno())
    finally:
        tmp.unlink(missing_ok=True)


def import_legacy(ctx: StorageContext, source: Any, *, dry_run: bool = False) -> tuple[int, list[str]]:
    """把舊位置的模型資料複製到目前 MODELS_DIR；先完整規劃再動手，不覆寫、不刪除、可重入。自動監控正在執行時拒絕。"""
    try:
        with monitor_idle(ctx.data_dir):
            return _import_legacy(ctx, source, dry_run=dry_run)
    except StorageToolError as exc:
        return 1, [f'[問題] {exc}']


def _import_legacy(ctx: StorageContext, source: Any, *, dry_run: bool) -> tuple[int, list[str]]:
    src, target = Path(source), Path(ctx.models_dir)
    if not src.is_dir():
        return 1, [f'[問題] 來源資料夾不存在：{src}']
    if _norm(src) == _norm(target):
        return 1, ['[問題] 來源與目標是同一個資料夾，沒有要匯入的東西。']
    files = sorted(p.relative_to(src) for p in src.rglob('*') if p.is_file() and not p.name.endswith(('.tmp', '.lock'))
                   and not (p.parent == src and p.name in (MANIFEST, IMPORTED)))
    before = {rel: _sha(src / rel) for rel in files}
    lines = [f'[正常] 來源：{_display(src)}（未更動）', f'[正常] 目標：{_display(target)}']
    treg = target / 'registry.json'
    if treg.is_file() and (not (src / 'registry.json').is_file() or _sha(treg) != _sha(src / 'registry.json')):
        return 1, lines + ['[問題] 目標已有不同的 registry.json（新位置已在使用），全部不做。請工程師手動比對後決定。']
    skip: list[Path] = []
    conflicts: list[Path] = []
    todo: list[Path] = []
    for rel in files:
        dest = target / rel
        if dest.exists():
            (skip if dest.is_file() and _sha(dest) == before[rel] else conflicts).append(rel)
        else:
            todo.append(rel)
    todo.sort(key=lambda rel: rel == Path('registry.json'))  # 登錄最後落地：中途出事時不會留下指向別的模型的登錄
    stop = (f'[問題] 有 {len(conflicts)} 個衝突；為避免目標登錄指向內容不同的模型，'
            f'{"正式執行時" if dry_run else "這次"}不會複製任何檔案。請工程師比對後再決定。')
    if dry_run:
        lines += [f'[提醒] 將複製：{rel.as_posix()}' for rel in todo]
        lines += [f'[問題] 目標已有同名但內容不同的檔案，不會覆寫：{rel.as_posix()}' for rel in conflicts]
        if conflicts:
            lines.append(stop)
        lines.append(f'[正常] 試算完成（--dry-run，沒有做任何更動）：將複製 {0 if conflicts else len(todo)} 個、'
                     f'略過 {len(skip)} 個相同的檔案。')
        return (1 if conflicts else 0), lines
    if conflicts:  # 先完整規劃：任何衝突 → 一個檔都不複製
        lines += [f'[問題] 目標已有同名但內容不同的檔案，未覆寫：{rel.as_posix()}' for rel in conflicts]
        return 1, lines + [stop]
    copied = 0
    for rel in todo:
        if conflicts and rel == Path('registry.json'):  # 執行中才出現的衝突（競態）：不落地登錄
            lines.append('[問題] 複製期間目標出現同名檔案，registry.json 未複製；請確認沒有其他程式在寫入後重新執行。')
            continue
        try:
            _copy_new(src / rel, target / rel)
            copied += 1
        except FileExistsError:
            conflicts.append(rel)
    if {rel: _sha(src / rel) for rel in files if (src / rel).is_file()} != before:
        lines.append('[問題] 來源在匯入期間有變動，請確認舊版程式已關閉後重新執行。')
    if copied:
        lines.append(f'[正常] 複製 {copied} 個檔案；{len(skip)} 個已在目標且內容相同，略過。')
    elif not conflicts:
        lines.append(f'[正常] {len(skip)} 個檔案都已在目標且內容相同，這次沒有複製任何檔案。')
    lines += [f'[問題] 目標已有同名但內容不同的檔案，未覆寫：{rel.as_posix()}' for rel in conflicts]
    if not conflicts and not any(x.startswith('[問題]') for x in lines):
        state, record, _ = _read_json(target / IMPORTED)
        record = record if state == 'ok' and isinstance(record, dict) else dict(schema_version=1, imports=[])
        info = _legacy_info(src)
        record.setdefault('imports', []).append(dict(
            source=_display(src), fingerprint=info['fingerprint'] if info else None, at=_now(),
            files={rel.as_posix(): before[rel] for rel in files}))
        _write_json(target / IMPORTED, record)
    lines += _model_file_lines(treg, target)
    return (1 if any(x.startswith('[問題]') for x in lines) else 0), lines


# ---------------- 工具：確認放棄追蹤 ----------------

def acknowledge(ctx: StorageContext, *, ignore_legacy: bool = False, release_heads: Iterable[str] = (),
                yes: bool = False, models_dir_changed: bool = False) -> tuple[int, list[str]]:
    """把「上次看過的」重設成目前實況，並標記不再使用的使用版本列。不刪除任何資料檔或 SQLite 列。

    目前 MODELS_DIR 與 DATA_DIR manifest 記錄的上次模型資料夾不同時（多半是環境變數指錯），``--yes`` 會停止，
    以免把正式工作區的使用版本全部當成孤兒釋放；確定要以目前資料夾為準須另加 ``models_dir_changed``。
    （本版登錄沒有 registry_id，只能比對資料夾路徑。）自動監控正在執行時拒絕（P1-M3）。
    """
    try:
        with monitor_idle(ctx.data_dir):
            return _acknowledge(ctx, ignore_legacy=ignore_legacy, release_heads=release_heads, yes=yes,
                                models_dir_changed=models_dir_changed)
    except StorageToolError as exc:
        return 1, [f'[問題] {exc}']


def _acknowledge(ctx: StorageContext, *, ignore_legacy: bool, release_heads: Iterable[str], yes: bool,
                 models_dir_changed: bool) -> tuple[int, list[str]]:
    st = inspect(ctx)
    if {'registry_corrupt', 'incidents_corrupt'} & set(st.codes):
        return 1, ['[問題] 資料檔損壞時不能確認放棄追蹤；請先從備份還原損壞的檔案（可先執行 verify）。']
    current = {tuple(x) for x in st.processes}
    ws = _ReadOnlyWorkspace(ctx.data_dir)
    try:
        rows, released = ws.heads()
        orphans = []
        for r in rows:
            key = (r['namespace'], r['process_id'], r['binding_id'])
            if key in released:
                continue
            try:
                proc = ws.binding(r['binding_id']).get('process') or {}
                ident = (proc.get('id'), proc.get('created_at'))
            except (OSError, KeyError, TypeError, ValueError):
                ident = None
            if (ident is not None and ident not in current) or \
                    (ident is None and r['process_id'] not in {p for p, _ in current}):
                orphans.append(key)
    finally:
        ws.close()
    explicit = []
    for spec in release_heads:
        namespace, _, pid = str(spec).rpartition('|')
        match = [(r['namespace'], r['process_id'], r['binding_id']) for r in rows
                 if r['namespace'] == namespace and r['process_id'] == pid]
        if not match:
            return 1, [f'[問題] 找不到指定的使用版本列：{spec}（格式 "<namespace>|<製程代號>"，可先執行 verify 查看）']
        explicit += match
    legacy = [info for info in (_legacy_info(d) for d in ctx.legacy_dirs) if info] if ignore_legacy else []
    last = (st.data_manifest or {}).get('registry') or {}
    lines = [f'[提醒] 上次記錄：{len(last.get("processes", []))} 條產線、{len(last.get("models", []))} 個模型版本；'
             f'將改成目前實況：{len(st.processes)} 條產線、{len(st.models)} 個模型版本、{st.incidents[0]} 件事件。']
    lines += [f'[提醒] 將標記不再使用的使用版本列：{ns}|{pid}' for ns, pid, _ in orphans + explicit]
    lines += [f"[提醒] 將不再提醒舊位置：{info['path']}" for info in legacy]
    last_dir = last.get('models_dir')
    dir_changed = bool(last_dir) and _norm(last_dir) != _norm(ctx.models_dir)
    if not last_dir:
        lines.append(f'[提醒] 沒有上次模型資料夾的紀錄可以比對，無法確認資料夾是否指錯；'
                     f'請先核對目前的模型資料夾是否正確：{_display(ctx.models_dir)}')
    elif dir_changed and not models_dir_changed:
        lines.append(f'[問題] 目前的模型資料夾（{_display(ctx.models_dir)}）不是上次使用的那一個（{last_dir}）。'
                     '為避免誤釋放正式產線的使用版本，加上 --yes 也會停止。請先把 HEALTH_INDEX_MODELS_DIR 指回原處；'
                     '確定要以目前資料夾為準，才另加 --i-know-models-dir-changed。')
    elif dir_changed:
        lines.append(f'[提醒] 已指定 --i-know-models-dir-changed：將以目前的模型資料夾（{_display(ctx.models_dir)}）'
                     f'取代上次的（{last_dir}）。')
    if not yes:
        lines.append('[提醒] 未加 --yes，沒有做任何更動。')
        return (1 if dir_changed and not models_dir_changed else 0), lines
    if dir_changed and not models_dir_changed:
        lines.append('[問題] 目前的模型資料夾不是上次使用的那一個，為避免誤釋放正式產線的使用版本，已停止；沒有做任何更動。')
        return 1, lines
    now = _now()
    dm: dict[str, Any] = json.loads(json.dumps(st.data_manifest)) if st.data_manifest else \
        dict(schema_version=1, workspace_id=uuid4().hex, ignored_legacy=[], acknowledged=[])
    dm.setdefault('acknowledged', []).append(dict(at=now, previous=last,
                                                  released_heads=[list(k) for k in orphans + explicit],
                                                  **({'models_dir_changed': True} if dir_changed else {})))
    dm['registry'] = dict(models_dir=_display(ctx.models_dir), processes=st.processes, models=st.models,
                          incidents=dict(count=st.incidents[0], max_id=st.incidents[1]), updated_at=now)
    for info in legacy:
        dm.setdefault('ignored_legacy', []).append(dict(path=info['path'], fingerprint=info['fingerprint'], at=now))
    _write_json(Path(ctx.data_dir) / MANIFEST, dm)
    db = Path(ctx.data_dir) / 'catalog.sqlite3'
    if (orphans or explicit) and db.is_file():
        con = sqlite3.connect(db, timeout=15)
        try:
            with con:
                con.execute('CREATE TABLE IF NOT EXISTS replay_head_released(namespace TEXT, process_id TEXT, '
                            'binding_id TEXT, released_at TEXT, reason TEXT, PRIMARY KEY(namespace, process_id, binding_id))')
                for key in orphans:
                    con.execute('INSERT OR IGNORE INTO replay_head_released VALUES (?,?,?,?,?)', (*key, now, 'acknowledge'))
                for key in explicit:
                    con.execute('INSERT OR IGNORE INTO replay_head_released VALUES (?,?,?,?,?)', (*key, now, 'release-head'))
        finally:
            con.close()
    after = inspect(ctx)
    wid = dm['workspace_id']
    if Path(ctx.models_dir).is_dir():
        workspaces = {wid: dict(data_dir=_display(ctx.data_dir), updated_at=now,
                                bound=sorted([[p, ca, rev] for p, (ca, rev) in after.bound.items()], key=str))} \
            if after.bound else {}
        _write_json(Path(ctx.models_dir) / MANIFEST, dict(
            schema_version=1, last_workspace=dict(workspace_id=wid, data_dir=_display(ctx.data_dir)), workspaces=workspaces))
    lines.append('[正常] 已確認；沒有刪除任何資料檔或紀錄。')
    return 0, lines


# ---------------- 指令列 ----------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m health_index.deploy.storage',
                                     description='模型與資料工作區的檢查、備份與匯入（不刪除任何來源資料）')
    parser.add_argument('--models-dir'); parser.add_argument('--data-dir')
    sub = parser.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('verify', help='檢查目前資料或一份備份 zip（唯讀）'); p.add_argument('zip', nargs='?')
    p = sub.add_parser('backup', help='停機備份成 zip'); p.add_argument('--out')
    p = sub.add_parser('import-legacy', help='把舊預設位置的模型資料複製到目前位置')
    p.add_argument('--from', dest='source'); p.add_argument('--dry-run', action='store_true')
    p = sub.add_parser('acknowledge', help='確認放棄追蹤上次的狀態（不刪除任何資料）')
    p.add_argument('--ignore-legacy', action='store_true')
    p.add_argument('--release-head', action='append', default=[])
    p.add_argument('--yes', action='store_true')
    p.add_argument('--i-know-models-dir-changed', dest='models_dir_changed', action='store_true',
                   help='目前的模型資料夾與上次不同時，仍以目前資料夾為準（會釋放不屬於目前登錄的使用版本）')
    for sp in sub.choices.values():
        sp.add_argument('--models-dir', dest='models_dir_sub'); sp.add_argument('--data-dir', dest='data_dir_sub')
    args = parser.parse_args(argv)
    models_arg = getattr(args, 'models_dir_sub', None) or args.models_dir
    data_arg = getattr(args, 'data_dir_sub', None) or args.data_dir
    root = _project_root()
    if root is None and not (models_arg and data_arg):
        print('[問題] 找不到專案資料夾，請用 --models-dir 與 --data-dir 明確指定。')
        return 1
    models, data, is_default = resolve_dirs(os.environ, root or Path.cwd())
    is_default = is_default and not models_arg
    ctx = context(models_arg or models, data_arg or data, models_is_default=is_default,
                  legacy_dirs=default_legacy_dirs() if is_default else ())

    reconfigure = getattr(sys.stdout, 'reconfigure', None)
    if reconfigure is not None:  # 現場主控台可能是 cp950：無法顯示的字元以替代符號輸出，不讓指令因列印失敗
        try:
            reconfigure(errors='replace')
        except ValueError:
            pass

    def emit(result: tuple[int, list[str]]) -> int:
        for line in result[1]:
            print(line)
        return result[0]

    try:
        if args.cmd == 'verify':
            return emit(verify(ctx, args.zip))
        if args.cmd == 'backup':
            if not args.out and root is None:
                print('[問題] 請用 --out 指定備份資料夾。')
                return 1
            out = Path(args.out) if args.out else (root or Path.cwd()) / 'data' / 'backups'
            path = backup(ctx, out, port=int(os.environ.get('HEALTH_INDEX_PORT') or DEFAULT_PORT))
            print(f'[正常] 備份完成：{path}')
            print('[提醒] 工具無法確認程式已停止（只檢查連接埠與 SQLite 暫存檔）；停機由操作者負責。')
            return 0
        if args.cmd == 'import-legacy':
            source = args.source
            if not source:
                found = [info['path'] for info in (_legacy_info(d) for d in default_legacy_dirs()) if info]
                if len(found) != 1:
                    print('[問題] ' + ('找不到有資料的舊位置。' if not found else
                                     f'有 {len(found)} 個舊位置有資料，請用 --from 指定：' + '、'.join(found)))
                    return 1
                source = found[0]
            return emit(import_legacy(ctx, source, dry_run=args.dry_run))
        return emit(acknowledge(ctx, ignore_legacy=args.ignore_legacy, release_heads=args.release_head, yes=args.yes,
                                models_dir_changed=args.models_dir_changed))
    except (StorageToolError, OSError) as exc:
        print(f'[問題] {exc}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
