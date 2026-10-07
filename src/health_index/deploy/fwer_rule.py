"""加強檢查（FWER 腿）的 D1 規則：建模當下依正常基準段決定開或不開（2026-10 第三步 P0-7；設計 step3 §4）。

使用者裁決（2026-10-06，D1 實驗後）：
1. ``_fwer_split_`` 為 False（切不出獨立比較樣本）→ 關。
2. 資料前後相依（``hi.drift_.block_len_ > 1``，block 路徑）：m = floor((n_fit − floor(2·n_fit/3)) / W)；n_fit＝實際送進
   ``HealthIndex.fit`` 的列數（``len(hi._golden_)``），W＝評分窗長。**m ≥ 門檻才開**；門檻預設 8（暫定，可在「判斷規則
   設定」調整）。m 就是 ``health._fit_fwer_calibration`` 實際切出的校準尾段 ``len(_fwer_cal_) // W``（同一個真相）。
3. 資料前後不相依（iid 路徑）→ 開，但建模時量每段加強檢查的計算時間，超過上限（預設每段 2 秒，可調）就不開。
判定只用訓練資料、不看真值；結果寫進模型（``bundle.compute_fwer``／``bundle.fwer_rule``），驗收與上線用同一個值。

門檻是用模擬資料（TEP 保時序、每段 60 筆）在「持續告警」口徑下實測的暫定值；其他窗長、真實產線 NOT VERIFIED。
iid 的計時不完全可重現（依電腦與負載不同）：判定凍結在模型，量到的秒數與機器資訊一併保存，事後可追溯。

不改偵測器數學：只在模型的**複本**上呼叫一次 ``_fit_fwer_calibration``（它本來就會在第一次算 FWER 時被延遲呼叫，
``config.random_state`` 固定，結果與上線時相同）。判定關時回傳原本的模型（不帶校準子模型，模型檔不變大）。
確定性判定、無 LLM（Rule 5）。
"""
from __future__ import annotations

import copy
import os
import platform
import statistics
import time
import warnings
from typing import Any, Callable

import numpy as np

from ..health import HealthIndex

RULE_VERSION = "D1-2026-10"
DEFAULT_MIN_CAL_WINDOWS = 8  # 暫定：模擬資料、持續告警口徑標定（policy.SETTINGS 的預設值與此相同）
DEFAULT_MAX_SECONDS = 2.0    # 暫定：每段加強檢查計算上限（秒）
_TIMING_RUNS = 3             # iid：量 3 次取中位數；第一次就超過上限 2 倍時立刻停


def machine_info() -> dict:
    """量測時的機器資訊（計時依電腦而異；隨判定保存供追溯）。"""
    return {"platform": platform.platform(), "cpu_count": os.cpu_count(),
            "omp_threads": os.environ.get("OMP_NUM_THREADS")}


def _time_once(hi: HealthIndex, X: np.ndarray, clock: Callable[[], float]) -> float:
    t0 = clock()
    hi.score(X, compute_fwer=True)
    return float(clock() - t0)


def decide(hi: HealthIndex, window: int, *, min_cal_windows: int = DEFAULT_MIN_CAL_WINDOWS,
           max_seconds: float = DEFAULT_MAX_SECONDS,
           clock: Callable[[], float] = time.perf_counter) -> tuple[dict, HealthIndex]:
    """D1：建模當下決定 ``bundle.compute_fwer``；只用訓練資料，不看真值。

    在 ``hi`` 的複本上校準與試算：判定開 → 回傳已校準的複本；判定關 → 回傳原本的 ``hi``（不帶校準子模型）。
    校準時收到的警告（例如「FWER split 停用」）放進 ``rule["warnings"]``，不吞掉；呼叫端要併入自己的揭露。

    Args:
        hi: 已 fit 的 HealthIndex（``_golden_`` 即實際擬合的列）。
        window: 評分的**有效窗長**（呼叫端傳 ``window or bundle.window or cfg.drift_window``）。
        min_cal_windows: block 路徑的門檻 m（判斷規則設定 ``fwer_min_cal_windows``）。
        max_seconds: iid 路徑的每段計算上限（判斷規則設定 ``fwer_max_seconds_per_window``）。
        clock: 計時函式（測試可注入）。

    Returns:
        (rule, 要放進模型的 HealthIndex)。rule 欄位見設計 §4.1（全部可 JSON 序列化）。
    """
    W = int(window)
    if W < 1:
        raise ValueError(f"加強檢查規則需要有效的窗長（得 {window!r}）")
    n_fit = int(len(hi._golden_))
    block_len = int(hi.drift_.block_len_)
    probe = copy.deepcopy(hi)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        probe._fit_fwer_calibration()  # 與第一次算 FWER 時延遲呼叫的是同一個函式（數學不變）
    rule: dict[str, Any] = {
        "rule_version": RULE_VERSION, "enabled": False, "path": "iid", "reason_code": "", "block_len": block_len,
        "n_fit": n_fit, "n_cal": int(len(probe._fwer_cal_)), "m": None, "threshold_m": int(min_cal_windows),
        "window": W, "seconds_per_window": None, "seconds_samples": [], "max_seconds": float(max_seconds),
        "calibrated_basis": "persistent", "machine": machine_info(),
        "warnings": list(dict.fromkeys(str(w.message) for w in caught)),
    }
    G = probe._golden_
    X = G[-W:] if len(G) >= W else G
    if not probe._fwer_split_:
        rule.update(path="no_split", reason_code="no_split")
    elif block_len > 1:
        m = rule["n_cal"] // W  # ＝ floor((n_fit − floor(2·n_fit/3)) / W)
        enabled = m >= int(min_cal_windows)
        sample = _time_once(probe, X, clock)  # block 路徑也量一次時間，只記錄、不參與判定
        rule.update(path="block", m=int(m), enabled=bool(enabled),
                    reason_code="block_enough" if enabled else "block_short",
                    seconds_per_window=sample, seconds_samples=[sample])
    else:
        samples: list[float] = []
        for _ in range(_TIMING_RUNS):
            samples.append(_time_once(probe, X, clock))
            if len(samples) == 1 and samples[0] > 2 * float(max_seconds):
                break  # 第一次就超過上限 2 倍：不再多量，避免建模卡住
        per = float(statistics.median(samples))
        enabled = len(samples) == _TIMING_RUNS and per <= float(max_seconds)
        rule.update(path="iid", enabled=bool(enabled), reason_code="iid_fast" if enabled else "iid_slow",
                    seconds_per_window=per, seconds_samples=samples)
    return rule, (probe if rule["enabled"] else hi)


def need_fit(window: int, min_cal_windows: int = DEFAULT_MIN_CAL_WINDOWS) -> int:
    """block 路徑要開，實際擬合列數至少要多少：ceil(n/3) ≥ m·W ⇔ n ≥ 3·m·W − 2。"""
    return 3 * int(min_cal_windows) * int(window) - 2


def forecast(n_selected: int, window: int, *, half: bool, min_cal_windows: int = DEFAULT_MIN_CAL_WINDOWS) -> dict:
    """第②關／M2 預覽的被動提示（純算術）：若資料前後相依，依目前長度加強檢查會不會開、需要多長。

    half：舊精靈前後各半（前半訓練）→ True；M2 候選整段訓練 → False。iid 資料與長度無關，實際判定請用試算。
    """
    W = int(window)
    fit = int(int(n_selected) * 0.5) if half else int(n_selected)
    need = need_fit(W, min_cal_windows)
    m = (fit - (2 * fit) // 3) // W if W > 0 else 0
    return {"need_fit": need, "need_sel": 2 * need if half else need, "m_if_block": int(m),
            "short": bool(m < int(min_cal_windows)), "threshold_m": int(min_cal_windows), "window": W}


def settings_from_policy(snapshot: dict | None) -> dict:
    """設定快照 → decide 的兩個參數（快照缺鍵時用預設值）。"""
    values = (snapshot or {}).get("values") or {}
    return {"min_cal_windows": int(values.get("fwer_min_cal_windows", DEFAULT_MIN_CAL_WINDOWS)),
            "max_seconds": float(values.get("fwer_max_seconds_per_window", DEFAULT_MAX_SECONDS))}
