"""品質模型的壓縮檔與驗證紀錄：寫、讀、取號（2026-11 AF6；施工圖 docs/handoff/specs/W3b.md 第 2.1 版 §3.4、§4.4、§4.6）。

為何存在（設計 design_v1.md §2.8）：同一組線別、產品別、料號別與化驗項目再存一次，版本號加 1——**版本號在檔案鎖裡取號、在同一個
鎖裡寫檔**，兩個人同時保存不會拿到同一個版本號；存過的檔不覆蓋（檔名＝model_id，一個 uuid 同時是檔名與身分）；寫檔前先確認存下
去讀得回來；載入模型之前核對 sha256。另外記「看過驗證成績後改設定」的紀錄（W3b Q6 (c)）：以資料（資料版本、機台、化驗項目）為
單位存在伺服器上，換分頁、重開瀏覽器或程式都接著數。放在 ``batch_avm``：AF9a 的即時入口不能 import ``frontend``。

- 方向只能是「批次 → 共用」（只 import 標準庫、joblib、``..deploy.filelock``、``.recipe``）；主告警路徑不得 import 本模組
  （tests/test_batch_avm_isolation.py 照舊）。
- 只讀本機自己產生的檔，不開上傳端點（joblib 只用在這裡寫出去的檔，而且先比對摘要）。
- 鎖檔與資料夾的位置（W3b §1.3 第 17 點，審查 A 逐條查證 deploy/storage）：鎖一律是 ``file_lock(<資料夾>)``，鎖檔在資料夾**旁邊**
  （``<資料夾>.lock``），因為 storage 的「已存批次分析 N 個檔案」與舊位置判定會數 ``batch_analyses`` 裡的每個檔；備份與匯入跳過
  名字結尾 ``.lock``、``.tmp`` 的檔，其他檔（含驗證紀錄 ``*.json``）都會進備份。``file_lock`` 只建鎖檔所在的那一層，不會建出資料
  夾本身，所以寫檔前自己建。鎖的位置與檔名一改，不同版本的程式就不再互斥、找不到同一份紀錄（W3b §4.7 不得改）。
- 兩把鎖不巢狀：保存時先在紀錄的鎖裡讀完紀錄、放掉，再拿模型的鎖；驗證時只拿紀錄的鎖（W3b §9 容易做錯的第 14 點）。
- 確定性、無 LLM（Rule 5）：檔案的 uuid 與時間只是身分與紀錄。

AF7（施工圖 W3c §3.1）：審查報告（``kind="batch_audit"``）也放在 ``batch_analyses``，只有 ``report.json``；以 ``model_id`` 引用模型。
模型清單只讀 ``report.json``、不 unpickle。審查頁載入模型一律經 ``read_model``（摘要、算法、指標與建模用的批數都要和配方一致）。
"""

from __future__ import annotations

import hashlib
import io
import json
import lzma
import os
import pickle
import re
import time
import unicodedata
import zipfile
import zlib
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import joblib

from ..deploy.filelock import file_lock
from .recipe import recipe_from_dict

SCHEMA_VERSION = 2
KIND_MODEL = 'batch_model'
ID_PATTERN = re.compile(r'[a-f0-9]{32}')
SHA_PATTERN = re.compile(r'[a-f0-9]{64}')
LOG_SCHEMA_VERSION = 1
# 驗證紀錄每一筆的鍵（W3b §4.6；batch_wizard.seen_of 寫的就是這些）
_ENTRY_KEYS = frozenset({'id', 'at', 'by', 'fingerprint', 'parts', 'status', 'n_valid', 'min_r2', 'model', 'last_value',
                         'mean'})
_open = zipfile.ZipFile          # 測試換成「第一次丟 PermissionError」的版本（T-W3b-16）
_RETRY_ATTEMPTS, _RETRY_FIRST = 6, 0.02   # 照 data_workspace._read_settled：0.02、0.04…秒，最多約 0.6 秒

BAD_ID_TEXT = '無效的分析編號。'     # 沿用 frontend/batch_analysis._path 的字
INCONSISTENT_TEXT = '分析檔內容前後不一致，請檢查保存檔案。'
EXISTS_TEXT = '這個模型檔已經存在，不覆蓋。'
DIGEST_TEXT = '模型檔和保存時記的摘要不符（可能被改過或損壞），不載入。'
BUILD_TEXT = '要寫的模型檔和取號時不同（版本號、格式或標籤；程式錯誤），沒有保存。'
LOG_BROKEN_TEXT = '這份資料的驗證紀錄檔讀不出來或內容不對（{name}），沒有覆寫；請工程師檢查，或從備份還原這個檔。'
# AF7（W3c §3.1、§4.3）：審查報告的 kind 與 results.kind（寫進存檔、被程式比對，不得改）
KIND_AUDIT = 'batch_audit'
AUDIT_RESULT_KIND = 'lab_audit'
MODEL_GONE_TEXT = '找不到這個模型（檔案可能被移走、或從較舊的備份還原過）：請重新選一個模型。'
MODEL_MISMATCH_TEXT = '模型檔和它的配方對不上（{what}），不載入；請工程師檢查這個檔。'
MODEL_BROKEN_TEXT = '模型檔讀不出來（{why}），不載入；請工程師檢查這個檔。'
AUDIT_TEXT = '驗證紀錄的內容不對（{what}），請檢查保存檔案。'
AUDIT_KIND_TEXT = '這一版程式不認得這種驗證紀錄（{kind}）。'
AUDIT_BUILD_TEXT = '要寫的驗證紀錄和格式不符（{what}；程式錯誤），沒有保存。'
_LABEL_KEYS = ('line', 'product', 'part')


def _norm(value: Any) -> str:
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', str(value)).strip()).casefold()


def label_key(line, product, part, item) -> str:
    """版本號依這個鍵各自計數（設計 §2.8：線別＋產品別＋料號別＋化驗項目，正規化後相接）。每一項：NFKC（全形英數字變半形）、
    去頭尾空白、連續空白收成一個、casefold；四項用 '\\x1f' 相接。例：(' L1 ', 'Ａ', 'P-1', '純度') 與 ('l1', 'a', 'p-1', '純度') 相同。"""
    return '\x1f'.join(_norm(v) for v in (line, product, part, item))


def archive_path(folder, analysis_id) -> Path:
    """<folder>/<id>.zip；id 不是 32 位小寫十六進位 → ValueError('無效的分析編號。')。"""
    if not isinstance(analysis_id, str) or not ID_PATTERN.fullmatch(analysis_id):
        raise ValueError(BAD_ID_TEXT)
    return Path(folder) / f'{analysis_id}.zip'


def _retry(fn: Callable[[], Any]) -> Any:
    """呼叫 fn()；**只有 PermissionError** 照 _RETRY_FIRST 起加倍的間隔重試，共 _RETRY_ATTEMPTS 次，仍失敗照原樣丟出（和
    data_workspace._read_settled 一樣；第 2.1 版，審查 A 複核：永久性的錯誤多等 0.6 秒也沒用）。其他 OSError（含
    FileNotFoundError）不重試、直接丟出。壞 zip（zipfile.BadZipFile）、少了成員（KeyError）不是 OSError，不重試，由呼叫端決定。
    理由：Windows 上剛換名的檔被別人讀時會短暫 PermissionError（devlog 2026-10-31 `_seal` 第 2 種情況實測；防毒這類外部程式
    短暫鎖檔也是）；跳過這種檔會算出重複的版本號（審查 A 必修 3）。"""
    wait = _RETRY_FIRST
    for attempt in range(_RETRY_ATTEMPTS):
        try:
            return fn()
        except PermissionError:
            if attempt == _RETRY_ATTEMPTS - 1:
                raise
            time.sleep(wait)
            wait *= 2
    raise AssertionError('unreachable')  # pragma: no cover


def _read_member(path: Path, member: str) -> bytes:
    """用 _open(path) 開壓縮檔、只讀 member 那一個成員（next_version 掃描時不讀 model.joblib）；有 _retry。

    修正回合 F1（V1 必修 M-1）：壓縮資料壞掉（zlib.error、lzma.LZMAError、EOFError）、設了加密旗標（RuntimeError）、壓縮法代碼
    不認得（NotImplementedError）也是壞 zip，一律轉成 ``zipfile.BadZipFile('壓縮檔損壞（檔名）：…')``——next_version 照 W3b §3.4
    跳過，read_report、load_trusted 拿到同一種錯；不轉的話，資料夾裡一個這樣的檔會讓之後每一次保存都失敗。修正回合 2 R2-1（V1 必修
    M-1′）：開檔也包進來（中央目錄壞掉時 zipfile.ZipFile 一開檔就丟 UnicodeDecodeError、NotImplementedError 等）；bz2 解不開時丟
    沒有 errno 的 OSError，那是內容壞掉、不是讀寫錯誤，也轉；ValueError（含 UnicodeDecodeError）也轉。照名單一個一個列，不用
    ``except Exception``（免得 MemoryError 這類錯被當成壞檔）。BadZipFile、KeyError（少了成員）照原樣往上拋；PermissionError 照原樣
    交給 _retry 重試、FileNotFoundError 交給 next_version 跳過（不管有沒有 errno）；其他有 errno 的 OSError 照舊往上拋。"""
    def read() -> bytes:
        try:
            with _open(path) as archive:
                return archive.read(member)
        except (zipfile.BadZipFile, KeyError, PermissionError, FileNotFoundError):
            raise
        except OSError as e:
            if e.errno is None:  # bz2 解不開時丟的 OSError 沒有 errno：內容壞掉，不是讀寫錯誤
                raise zipfile.BadZipFile(f'壓縮檔損壞（{Path(path).name}）：{e}') from e
            raise
        except (zlib.error, lzma.LZMAError, EOFError, RuntimeError, NotImplementedError, ValueError) as e:
            raise zipfile.BadZipFile(f'壓縮檔損壞（{Path(path).name}）：{e}') from e
    return _retry(read)


def write_archive(path: Path, report: dict, payload: bytes | None, *, overwrite: bool) -> None:
    """寫一個壓縮檔：report.json（json.dumps(..., ensure_ascii=False, allow_nan=False)）＋model.joblib（payload 原樣），
    ZIP_DEFLATED；payload 是 None 時只寫 report.json（AF7 的審查報告，W3c §3.1）。開頭一律先建資料夾（v1、v2 共用；file_lock 不會
    建出 batch_analyses/，新安裝第一次保存就是 v2；審查 A 必修 2）。
    暫存檔一律 <id>.<uuid>.tmp（名字結尾一律 .tmp，備份與匯入跳過），寫完換名，暫存檔在 finally 刪掉。overwrite=True（v1 簡易
    設定，照舊）→ os.replace；overwrite=False（v2 模型）→ 目的地已存在就 ValueError('這個模型檔已經存在，不覆蓋。')，否則
    os.rename。「先查存在、再換名」只有在鎖裡才安全（POSIX 的 os.rename 會默默蓋掉同名檔；Windows 會拒絕），呼叫端一律持有
    file_lock(資料夾)。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not overwrite and path.exists():
        raise ValueError(EXISTS_TEXT)
    temporary = path.with_suffix(f'.{uuid4().hex}.tmp')
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('report.json', json.dumps(report, ensure_ascii=False, allow_nan=False))
            if payload is not None:
                archive.writestr('model.joblib', payload)
        if overwrite:
            os.replace(temporary, path)
        else:
            if path.exists():
                raise ValueError(EXISTS_TEXT)
            os.rename(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(folder, analysis_id) -> dict:
    """讀壓縮檔裡的 report.json（_read_member，有重試；不檢查版本；JSON 錯誤照原樣往上拋）。"""
    return json.loads(_read_member(archive_path(folder, analysis_id), 'report.json'))


def next_version(folder, key: str) -> int:
    """掃 folder 的 *.zip（資料夾不存在 → 1），只看 schema_version==2、kind==KIND_MODEL、label_key==key 的 report.json，回最大
    version＋1（沒有就 1）。**跳過**：壞 zip、少了 report.json、JSON 錯誤、不是 dict、缺 schema_version／kind／label_key／version
    或 version 不是 ≥ 1 的整數、FileNotFoundError（掃描到讀取之間被刪掉：鎖裡的寫入都用新檔名或在鎖裡覆寫，找不到檔不會是「暫時
    的」；被刪掉的版本號會再被用到，和手動刪檔一樣，W3b §4.4）。**不跳過**：PermissionError（_retry 重試約 0.6 秒後仍失敗）與
    其他 OSError（不重試）→ 往上拋（呼叫端翻成「保存未完成：剛好讀不到已存的檔案（檔名）…請再按一次保存」）。成本 O(檔數)：
    每個檔只讀 report.json。"""
    root = Path(folder)
    if not root.is_dir():
        return 1
    best = 0
    for path in sorted(root.glob('*.zip')):
        try:
            raw = _read_member(path, 'report.json')
        except FileNotFoundError:
            continue
        except (zipfile.BadZipFile, KeyError):
            continue
        try:
            report = json.loads(raw)
        except ValueError:   # JSON 錯誤（含不是 UTF-8）
            continue
        if not isinstance(report, dict):
            continue
        version = report.get('version')
        if report.get('schema_version') != SCHEMA_VERSION or report.get('kind') != KIND_MODEL \
                or report.get('label_key') != key or isinstance(version, bool) or not isinstance(version, int) \
                or version < 1:
            continue
        best = max(best, version)
    return best + 1


def check_model_report(report: dict, analysis_id: str) -> dict:
    """v2 報告的形狀與前後一致（讀檔與寫檔前都用）：kind==KIND_MODEL；id==analysis_id==model_id==labels.model_id；version 是 ≥1
    的整數而且等於 labels.version 與 recipe.labels.version；labels == recipe['labels']；validation == recipe['validation']；
    title == labels.name；created_at == labels.created_at；label_key == label_key(labels 的四項)；model_sha256 是 64 位十六進位；
    recipe_from_dict(report['recipe']) 通過。不符 → ValueError('分析檔內容前後不一致，請檢查保存檔案。')（recipe_from_dict 的
    白話照原樣）。回 report。"""
    try:
        labels, recipe, version = report['labels'], report['recipe'], report['version']
        ok = (report.get('kind') == KIND_MODEL
              and report['id'] == analysis_id == report['model_id'] == labels['model_id']
              and isinstance(version, int) and not isinstance(version, bool) and version >= 1
              and version == labels['version'] == recipe['labels']['version']
              and labels == recipe['labels'] and report['validation'] == recipe['validation']
              and report['title'] == labels['name'] and report['created_at'] == labels['created_at']
              and report['label_key'] == label_key(labels['line'], labels['product'], labels['part'], labels['item'])
              and isinstance(report['model_sha256'], str) and SHA_PATTERN.fullmatch(report['model_sha256']) is not None)
    except (KeyError, TypeError, AttributeError):
        ok = False
    if not ok:
        raise ValueError(INCONSISTENT_TEXT)
    recipe_from_dict(report['recipe'])
    return report


def save_model(folder, *, key: str, model_id: str, payload: bytes, build: Callable[[int], dict]) -> dict:
    """在 file_lock(<folder>) 裡（鎖檔＝<folder>.lock，在資料夾旁邊）：v = next_version(folder, key)；report = build(v)；
    report['model_sha256'] = sha256(payload)；**寫檔前確認讀得回來**：JSON 來回之後 check_model_report，再核對 schema_version==2、
    version==v、label_key==key（不符 → ValueError，是程式錯誤，不寫檔；審查 A 建議 6）；write_archive(..., overwrite=False)。取號
    與寫入在同一個鎖裡（設計 §2.8，審查 A 複驗 A2-S-lock）。回 {"id", "model_id", "version"}。LockBusy、OSError 照原樣往上拋
    （呼叫端翻成白話）。"""
    root = Path(folder)
    with file_lock(str(root)):
        version = next_version(root, key)
        report = build(version)
        report['model_sha256'] = hashlib.sha256(payload).hexdigest()
        back = json.loads(json.dumps(report, ensure_ascii=False, allow_nan=False))
        check_model_report(back, model_id)
        if back.get('schema_version') != SCHEMA_VERSION or back.get('version') != version or back.get('label_key') != key:
            raise ValueError(BUILD_TEXT)
        write_archive(archive_path(root, model_id), report, payload, overwrite=False)
    return {'id': model_id, 'model_id': model_id, 'version': version}


def load_trusted(folder, analysis_id, sha256: str | None) -> Any:
    """讀 model.joblib 的位元組（有重試）；sha256 不是 None 時先比對，不符 → ValueError（摘要不符，不載入）；再 joblib.load（只用在
    本機自己產生的檔）。v1 舊檔沒有記摘要時傳 None，照常載入（W3b §1.3 第 18 點）。"""
    data = _read_member(archive_path(folder, analysis_id), 'model.joblib')
    if sha256 is not None and hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(DIGEST_TEXT)
    return joblib.load(io.BytesIO(data))


# ---- AF7：審查頁讀模型、審查報告的寫讀（施工圖 W3c §3.1、§4.1）----

def _is_v2(report: Any, kind: str) -> bool:
    version = report.get('schema_version') if isinstance(report, dict) else None
    return isinstance(version, int) and not isinstance(version, bool) and version == SCHEMA_VERSION \
        and report.get('kind') == kind


def list_models(folder) -> tuple[list[dict], list[str]]:
    """審查頁的模型清單（只讀 report.json、不 unpickle）。掃 folder 的 *.zip（資料夾不存在 → ([], [])）：read_json；不是 dict、
    schema_version 不是 2、kind 不是 KIND_MODEL 的檔不列、也不算錯（v1、審查報告、別的 kind、格式 3 的檔——W3c §10）；是 v2 品質
    模型卻 check_model_report 不過、或壞 zip／少了 report.json／JSON 錯 → errors 一筆「{檔名}：{原因}」，其他照列。FileNotFoundError
    跳過（掃描到讀取之間被刪掉）；PermissionError 照 _retry 重試後仍失敗、其他 OSError → 照原樣往上拋（呼叫端接住）。
    回 (依 created_at 由新到舊, errors)。成本 O(檔數)：每個檔只讀 report.json 並核對配方。"""
    root = Path(folder)
    if not root.is_dir():
        return [], []
    models: list[dict] = []
    errors: list[str] = []
    for path in sorted(root.glob('*.zip')):
        try:
            raw = _read_member(path, 'report.json')
        except FileNotFoundError:
            continue
        except zipfile.BadZipFile:
            errors.append(f'{path.name}：壓縮檔損壞')
            continue
        except KeyError:
            errors.append(f'{path.name}：少了 report.json')
            continue
        try:
            report = json.loads(raw)
        except ValueError:   # JSON 錯誤（含不是 UTF-8）
            errors.append(f'{path.name}：報告不是有效的 JSON')
            continue
        if not _is_v2(report, KIND_MODEL):
            continue
        try:
            models.append(check_model_report(report, path.stem))
        except ValueError as e:
            errors.append(f'{path.name}：{e}')
    return sorted(models, key=lambda r: str(r.get('created_at')), reverse=True), errors


# 模型檔讀不回來的錯（W3c §3.1；壓縮資料壞掉的那幾種照 _read_member 的清單）。ValueError 另外接：摘要不符（DIGEST_TEXT）照原樣，
# 其他（joblib 讀到壞位元組時的 int() 轉換錯誤之類）是英文的技術錯誤，換成同一句（實作者擇定）
_BROKEN = (zipfile.BadZipFile, KeyError, EOFError, zlib.error, lzma.LZMAError, pickle.UnpicklingError, AttributeError,
           ImportError)


def _model_report(folder, model_id) -> dict:
    """只讀模型的 report.json 並核對（不 unpickle；read_model 的第一步，審查頁畫 ① 與線別預設也用它）：檔不在 →
    ValueError(MODEL_GONE_TEXT)；壞 zip、少了 report.json、JSON 錯 → ValueError(MODEL_BROKEN_TEXT)；無效的編號照原樣
    （BAD_ID_TEXT）；前後不一致照 check_model_report。PermissionError 重試後仍失敗與其他 OSError 照原樣往上拋。"""
    try:
        raw = read_json(folder, model_id)
    except FileNotFoundError:
        raise ValueError(MODEL_GONE_TEXT) from None
    except (zipfile.BadZipFile, KeyError) as e:
        raise ValueError(MODEL_BROKEN_TEXT.format(why=type(e).__name__)) from None
    except ValueError as e:   # JSON 錯誤（含不是 UTF-8）；無效的編號照原樣
        if str(e) == BAD_ID_TEXT:
            raise
        raise ValueError(MODEL_BROKEN_TEXT.format(why=type(e).__name__)) from None
    return check_model_report(raw, model_id)


def read_model(folder, model_id) -> tuple[dict, dict]:
    """讀一個品質模型給審查頁（W3c §3.1）：report＝check_model_report(read_json(folder, model_id), model_id)（檔不在 →
    ValueError(MODEL_GONE_TEXT)）；payload＝load_trusted(folder, model_id, report['model_sha256'])（摘要不符照 DIGEST_TEXT）；壞 zip、
    少了成員、壓縮資料壞掉、解不開的模型檔、模型的類別讀不回來 → ValueError(MODEL_BROKEN_TEXT)（審查頁的 callback 只接 ValueError）。
    再核對（不符 → ValueError(MODEL_MISMATCH_TEXT)，what 依序是「格式」「計算方法」「指標」「建模用的批數」）：payload 是 dict、
    payload['model'] 是 4 件組 (m, cols, gx, gy)；模型的算法（沒有＝batch-avm-v1）等於配方的 model.algorithm（不得補屬性升級舊模型）；
    set(cols) 等於配方的 features.selected；len(gy) == len(gx) == 建模用的批數（split.train_ids）。回 (report, payload)。"""
    report = _model_report(folder, model_id)
    try:
        payload = load_trusted(folder, model_id, report['model_sha256'])
    except FileNotFoundError:
        raise ValueError(MODEL_GONE_TEXT) from None
    except _BROKEN as e:
        raise ValueError(MODEL_BROKEN_TEXT.format(why=type(e).__name__)) from None
    except ValueError as e:
        if str(e) == DIGEST_TEXT:
            raise
        raise ValueError(MODEL_BROKEN_TEXT.format(why=type(e).__name__)) from None
    recipe = recipe_from_dict(report['recipe'])
    model = payload.get('model') if isinstance(payload, dict) else None
    if not isinstance(model, (tuple, list)) or len(model) != 4:
        raise ValueError(MODEL_MISMATCH_TEXT.format(what='格式'))
    m, cols, gx, gy = model
    if getattr(m, 'algorithm_', 'batch-avm-v1') != (recipe.model or {}).get('algorithm'):
        raise ValueError(MODEL_MISMATCH_TEXT.format(what='計算方法'))
    if set(cols) != set(recipe.features['selected']):
        raise ValueError(MODEL_MISMATCH_TEXT.format(what='指標'))
    if not len(gy) == len(gx) == len((recipe.split or {}).get('train_ids') or []):
        raise ValueError(MODEL_MISMATCH_TEXT.format(what='建模用的批數'))
    return report, payload


def _text_ok(value: Any, low: int, high: int) -> bool:
    return isinstance(value, str) and low <= len(value.strip()) <= high


def check_audit_report(report: dict, audit_id: str) -> dict:
    """審查報告的形狀（讀檔與寫檔前都用；W3c §4.1）。先看 results['kind']：不是 dict 或沒有 kind → AUDIT_TEXT；kind 不是
    AUDIT_RESULT_KIND → ValueError(AUDIT_KIND_TEXT)（之後的程式可能存別種驗證，例如沒有化驗的版本；不要說成內容不對）。其餘：
    kind、schema_version、id、model（model_id、version、name、validation_current）、data、cross_line、title、created_at、created_by、
    labels（剛好 line、product、part）、mapping（{str: str}）、period（剛好 modeling、excluded）。不符 → ValueError(AUDIT_TEXT，第一個
    不符的鍵名)。只查審查報告的畫面會讀的鍵；不查 model_id 指的模型還在不在（W3b §4.4）。回 report。"""
    if not isinstance(report, dict):
        raise ValueError(AUDIT_TEXT.format(what='報告'))
    results = report.get('results')
    if not isinstance(results, dict) or 'kind' not in results:
        raise ValueError(AUDIT_TEXT.format(what='results'))
    if results['kind'] != AUDIT_RESULT_KIND:
        raise ValueError(AUDIT_KIND_TEXT.format(kind=results['kind']))
    model = report.get('model')
    labels = report.get('labels')
    mapping = report.get('mapping')
    period = report.get('period')
    version = model.get('version') if isinstance(model, dict) else None
    checks = (
        ('kind', report.get('kind') == KIND_AUDIT),
        ('schema_version', _is_v2(report, KIND_AUDIT)),
        ('id', isinstance(audit_id, str) and report.get('id') == audit_id == report.get('audit_id')),
        ('model', isinstance(model, dict)),
        ('model.model_id', isinstance(model, dict) and isinstance(model.get('model_id'), str)
         and ID_PATTERN.fullmatch(model['model_id']) is not None),
        ('model.version', isinstance(version, int) and not isinstance(version, bool) and version >= 1),
        ('model.name', isinstance(model, dict) and isinstance(model.get('name'), str) and bool(model['name'].strip())),
        ('model.validation_current', isinstance(model, dict) and isinstance(model.get('validation_current'), dict)),
        ('data', isinstance(report.get('data'), dict)),
        ('cross_line', isinstance(report.get('cross_line'), dict)),
        ('title', _text_ok(report.get('title'), 1, 100)),
        ('created_at', _text_ok(report.get('created_at'), 1, 10**6)),
        ('created_by', _text_ok(report.get('created_by'), 1, 40)),
        ('labels', isinstance(labels, dict) and set(labels) == set(_LABEL_KEYS)
         and all(_text_ok(labels[k], 1, 40) for k in _LABEL_KEYS)),
        ('mapping', isinstance(mapping, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in mapping.items())),
        ('period', isinstance(period, dict) and set(period) == {'modeling', 'excluded'}),
    )
    for what, ok in checks:
        if not ok:
            raise ValueError(AUDIT_TEXT.format(what=what))
    return report


def save_audit(folder, *, audit_id: str, build: Callable[[], dict]) -> dict:
    """保存一份審查報告（W3c §3.1）：在 file_lock(<folder>) 裡（和 save_model、next_version 同一把鎖；鎖檔在資料夾旁邊）：
    report = build()；**寫檔前確認讀得回來**：JSON 來回之後 check_audit_report；這一步丟的 ValueError 一律換成
    ValueError(AUDIT_BUILD_TEXT)——是程式錯誤，不叫使用者檢查檔案（A 建議修）；檢查過了才 write_archive(…, None, overwrite=False)
    （只有 report.json；存過的 id 不覆蓋），所以失敗時資料夾裡不留檔（暫存檔在 finally 刪掉）。回 {"id": audit_id}。LockBusy、OSError
    照原樣往上拋（呼叫端翻成白話）。"""
    root = Path(folder)
    with file_lock(str(root)):
        report = build()
        try:
            check_audit_report(json.loads(json.dumps(report, ensure_ascii=False, allow_nan=False)), audit_id)
        except ValueError as e:
            raise ValueError(AUDIT_BUILD_TEXT.format(what=str(e).rstrip('。'))) from None
        write_archive(archive_path(root, audit_id), report, None, overwrite=False)
    return {'id': audit_id}


# ---- 看過驗證成績後改設定的紀錄（W3b Q6 (c)；§4.6）----

def log_key(dataset, machine, item) -> list[str]:
    """[資料集名稱, 機台, 化驗項目]（都轉字串）。自家資料的資料集名稱是 ws-<資料版本 32 位十六進位>-m<機台序號>，所以已經依資料
    版本分開；示範資料是固定名稱（例如 tep_tp）。"""
    return [str(dataset), str(machine), str(item)]


def log_path(folder, key: list[str]) -> Path:
    """<folder>/<sha256(json.dumps(key, ensure_ascii=False, separators=(',', ':'))) 前 32 位>.json。"""
    digest = hashlib.sha256(json.dumps(list(key), ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()
    return Path(folder) / f'{digest[:32]}.json'


def _load_log(path: Path, key: list[str]) -> list[dict]:
    """讀一份紀錄（呼叫端持有紀錄的鎖）：沒有檔＝空；壞檔（不是 UTF-8 的 JSON、不是 dict、schema_version 不對、key 和這份資料不同、
    entries 不是 list、entries 裡有不是 dict 或少了 _ENTRY_KEYS 的項）→ ValueError(LOG_BROKEN_TEXT)，檔案不動。PermissionError 照
    _retry 重試後仍失敗、其他 OSError 照原樣丟出。"""
    try:
        raw = _retry(path.read_bytes)
    except FileNotFoundError:
        return []
    broken = ValueError(LOG_BROKEN_TEXT.format(name=path.name))
    try:
        doc = json.loads(raw.decode('utf-8'))
    except ValueError:   # UnicodeDecodeError、JSONDecodeError 都是 ValueError
        raise broken from None
    if not isinstance(doc, dict):
        raise broken
    version = doc.get('schema_version')
    if isinstance(version, bool) or version != LOG_SCHEMA_VERSION or doc.get('key') != list(key) \
            or not isinstance(doc.get('entries'), list):
        raise broken
    # 修正回合 F8：每一筆都要是 W3b §4.6 的那一筆（dict、有那些鍵）。不擋的話會被收下並重寫檔，之後算次數時丟 AttributeError，
    # 畫面沒反應；這也是「內容不對」，照壞檔處理、檔案不動
    if not all(isinstance(e, dict) and _ENTRY_KEYS <= set(e) for e in doc['entries']):
        raise broken
    return list(doc['entries'])


def append_validation(folder, key: list[str], entry: dict) -> list[dict]:
    """在 file_lock(<folder>) 裡（鎖檔＝<folder>.lock，在資料夾旁邊）：讀紀錄（沒有檔＝空）→ 檢查 {"schema_version": 1, "key": key,
    "entries": list} → entries 加上 entry → 建資料夾 → 寫 <name>.<uuid>.tmp（allow_nan=False）→ os.replace（暫存檔在 finally
    刪掉）→ 回全部 entries（含這一筆，依時間）。**壞檔**一律 ValueError(LOG_BROKEN_TEXT)，檔案一個位元組都不動（Rule 12：不悄悄
    重來、次數歸零；T-W3b-20）。LockBusy、OSError 照原樣往上拋。"""
    root = Path(folder)
    key = [str(k) for k in key]
    with file_lock(str(root)):
        path = log_path(root, key)
        entries = _load_log(path, key) + [entry]
        root.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f'.{uuid4().hex}.tmp')
        try:
            temporary.write_bytes(json.dumps({'schema_version': LOG_SCHEMA_VERSION, 'key': key, 'entries': entries},
                                             ensure_ascii=False, allow_nan=False).encode('utf-8'))
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return entries


def read_validations(folder, key: list[str]) -> list[dict]:
    """同一個鎖裡讀（讀寫都在鎖裡：Windows 上 os.replace 碰到別的執行緒開著的檔會 PermissionError）；沒有檔 → []；壞檔（同
    append_validation 的定義）照同一句丟 ValueError，不動檔案。"""
    root = Path(folder)
    key = [str(k) for k in key]
    with file_lock(str(root)):
        return _load_log(log_path(root, key), key)
