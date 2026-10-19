"""Peak working set of this process on Windows (no psutil)."""
import ctypes
import sys
from ctypes import wintypes


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def _counters():
    if sys.platform != "win32":
        return None
    c = PROCESS_MEMORY_COUNTERS()
    c.cb = ctypes.sizeof(c)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    fn = k32.K32GetProcessMemoryInfo
    fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    fn.restype = wintypes.BOOL
    if not fn(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
        return None
    return c


def peak_mb():
    c = _counters()
    return round(c.PeakWorkingSetSize / 2**20, 1) if c else None


def current_mb():
    c = _counters()
    return round(c.WorkingSetSize / 2**20, 1) if c else None
