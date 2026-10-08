"""可重入的檔案鎖（P1-3，監控設計 §8.1）：包住 JSON 檔「讀→改→寫」整段，讓多個程式、多個執行緒同時寫不會互相蓋掉。

用法：``with file_lock(path): ...``——鎖的是 ``path + ".lock"`` 的第 0 個位元組，被保護的檔本身不動。

- **可重入**：同一個執行緒巢狀呼叫（例如 ``close`` 內部再讀檔、持鎖中呼叫 ``storage.inspect``）不會自己等自己；
  每個正規化後的路徑在本行程有一把 ``threading.RLock``，另以執行緒區域變數記深度，深度 0→1 才拿作業系統鎖、1→0 才放。
  不同執行緒先在 RLock 上排隊（不靠忙等）。
- **跨程式**：Windows 用 ``msvcrt.locking(LK_NBLCK)`` 短暫重試到逾時；POSIX 用 ``fcntl.flock``。程式當機或被關掉時
  作業系統自動釋放，不會留下永久卡住的鎖。
- **只在本機磁碟有效**：網路磁碟上的鎖行為不可靠（NOT VERIFIED，手冊明講不支援）。
- ``.lock`` 檔沒有資料，不打包進備份、不匯入（storage）。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

_RETRY_S = 0.02
_guard = threading.Lock()
_rlocks: dict[str, threading.RLock] = {}
_local = threading.local()


class LockBusy(ValueError):
    """另一個程式（或執行緒）持有鎖，等到逾時仍拿不到。"""


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _rlock(key: str) -> threading.RLock:
    with _guard:
        lock = _rlocks.get(key)
        if lock is None:
            lock = _rlocks[key] = threading.RLock()
        return lock


def _depths() -> dict[str, int]:
    depths = getattr(_local, "depths", None)
    if depths is None:
        depths = _local.depths = {}
    return depths


def _busy(path: str) -> LockBusy:
    return LockBusy(f"另一個程式正在寫入，請稍後再試（{path}）。")


if sys.platform == "win32":
    import msvcrt

    def _try_os_lock(fd: int) -> bool:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _os_unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_os_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _os_unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def file_lock(path: str, *, timeout_s: float = 15.0, blocking: bool = True) -> Iterator[None]:
    """拿 ``path`` 的排他鎖（可重入）；``blocking=False`` 拿不到立即 ``LockBusy``，否則等到 ``timeout_s`` 才 ``LockBusy``。

    鎖檔所在資料夾不存在時會建立（呼叫端要寫檔才會拿鎖；純讀而檔案不存在時，呼叫端不該拿鎖，見 events.IncidentStore）。
    """
    key = _key(path)
    depths = _depths()
    if depths.get(key, 0) > 0:          # 同一執行緒巢狀：只加深度，不再拿作業系統鎖
        depths[key] += 1
        try:
            yield
        finally:
            depths[key] -= 1
        return
    deadline = time.monotonic() + (timeout_s if blocking else 0.0)
    rlock = _rlock(key)
    got = rlock.acquire(timeout=max(0.0, timeout_s)) if blocking else rlock.acquire(blocking=False)
    if not got:
        raise _busy(os.fspath(path))
    try:
        lock_path = os.fspath(path) + ".lock"
        os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            while not _try_os_lock(fd):
                if time.monotonic() >= deadline:
                    raise _busy(os.fspath(path))
                time.sleep(_RETRY_S)
            depths[key] = 1
            try:
                yield
            finally:
                depths[key] = 0
                _os_unlock(fd)
        finally:
            os.close(fd)
    finally:
        rlock.release()
