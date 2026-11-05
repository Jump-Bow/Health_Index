# -*- coding: utf-8 -*-
"""品質建模走查用的模擬資料：兩條假的連續產線的 PI DataLink「整理版」匯出檔（AF7b 檢查點 3）。

只用 numpy、pandas 與 Python 標準庫（.xlsx 用 zipfile 直接寫，不需要 openpyxl）；固定種子，同一版套件結果逐位元相同。
不 import 專案程式、不 import tests/。

產生（輸出資料夾不可在 repo 裡，尤其不要放進 data/）：
  L1_PI_export_1.xlsx、L1_PI_export_2.xlsx  L1 前後兩份（預設各 130 天，約 4.3 個月）
  L2_PI_export_1.xlsx、L2_PI_export_2.xlsx  L2：同一段日曆、另一組點位名稱
  units_L1.csv、units_L2.csv                 匯入時要填的單位與點位描述（PI 匯出檔裡沒有單位）
  tag_map_L1_L2.csv                          兩條線同一個量測的點位對照（驗證頁手選對應時用）
  answers.json                               埋了哪些答案、每份的期間、停機、化驗排程、自我檢查的數字

版面（照轉檔工具 pims_to_wide.py 的「整理版」，和 tests/test_pims_to_wide_sparse.py 的夾具同一種）：每個點位一組（時間欄, 數值欄）；
第 1 列時間欄＝點位描述；第 2 列時間欄＝點位名稱、數值欄＝筆數；第 3 列起是資料。時間寫 Excel 序號（1900 日期系統；當地時間、不帶
時差）。製程點位每 10 分鐘一筆（PI 計算值：區間 [t, t+10 分) 的平均、標區間起點）；化驗值點位只有取樣的那幾筆。

用法：
  python gen_lab.py 輸出資料夾 [--days 130] [--seed 20261105] [--process-seconds 600]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import pandas as pd

SEED = 20261105
START = datetime(2025, 2, 3)        # 第 0 天 00:00（當地時間、不帶時差；PI 匯出檔就是這樣）
EPOCH = datetime(1899, 12, 30)      # Excel 1900 日期系統的序號 0
NO_GOOD = '[-11059] No Good Data For Calculation'   # PI 計算類函式的錯誤字串（轉檔工具把它變成空白）
ZIP_TIME = (2026, 1, 1, 0, 0, 0)    # .xlsx 裡每個成員的時間固定，檔案才逐位元相同
FEED_LIMIT = 10.0                   # 轉檔時 --mode-below 的建議值：進料流量低於它＝停機
TRANSITION_HOURS = 48               # 轉檔時 --transition-hours 的建議值（這份假資料開機約 1.5 天就穩定；真實的線要問現場）
ROUTINE_HHMM = (4, 0)               # 例行化驗每天 04:00 取樣（實際 04:00～04:14）
FACTORS = ('D1', 'D2', 'S1', 'S2', 'C')

# 60 個製程參數：(類別, 代碼, 迴路號, 尾碼, 描述, 單位, 基準值, 尺度)。L2 的迴路號是 L1 的 +1000（1101 → 2101）。
TAGS = [
    ('flow', 'FIC', 1101, 'PV', 'R-101 進料流量', 't/h', 42.0, 2.0),
    ('flow', 'FIC', 1102, 'PV', 'R-101 溶劑流量', 't/h', 18.0, 0.9),
    ('flow', 'FIC', 1103, 'PV', 'D-301 回流流量', 't/h', 25.0, 1.5),
    ('flow', 'FI', 1104, 'PV', 'E-201 冷卻水流量', 'm3/h', 310.0, 12.0),
    ('flow', 'FI', 1105, 'PV', 'E-202 蒸汽流量', 't/h', 6.5, 0.4),
    ('flow', 'FIC', 1106, 'PV', '觸媒進料流量', 'kg/h', 85.0, 4.0),
    ('flow', 'FI', 1107, 'PV', '排氣流量', 'Nm3/h', 420.0, 25.0),
    ('flow', 'FIC', 1108, 'PV', '產品出料流量', 't/h', 39.0, 1.8),
    ('flow', 'FI', 1109, 'PV', 'P-102 循環流量', 'm3/h', 150.0, 8.0),
    ('flow', 'FI', 1110, 'PV', '補充水流量', 'm3/h', 12.0, 0.8),
    ('temp', 'TIC', 1201, 'PV', 'R-101 反應溫度', '℃', 182.0, 1.5),
    ('temp', 'TI', 1202, 'PV', 'R-101 上段溫度', '℃', 176.0, 1.8),
    ('temp', 'TI', 1203, 'PV', 'R-101 下段溫度', '℃', 186.0, 1.6),
    ('temp', 'TI', 1204, 'PV', 'E-201 入口溫度', '℃', 150.0, 2.0),
    ('temp', 'TI', 1205, 'PV', 'E-201 出口溫度', '℃', 92.0, 2.2),
    ('temp', 'TI', 1206, 'PV', 'E-202 出口溫度', '℃', 118.0, 2.0),
    ('temp', 'TIC', 1207, 'PV', 'D-301 塔頂溫度', '℃', 78.0, 1.2),
    ('temp', 'TI', 1208, 'PV', 'D-301 塔底溫度', '℃', 141.0, 1.7),
    ('temp', 'TI', 1209, 'PV', '冷卻水回水溫度', '℃', 36.0, 1.1),
    ('temp', 'TI', 1210, 'PV', '進料預熱溫度', '℃', 65.0, 1.5),
    ('temp', 'TI', 1211, 'PV', '產品出口溫度', '℃', 48.0, 1.3),
    ('temp', 'TI', 1212, 'PV', '泵浦軸承溫度', '℃', 55.0, 1.0),
    ('press', 'PIC', 1301, 'PV', 'R-101 反應壓力', 'kg/cm2G', 12.5, 0.25),
    ('press', 'PI', 1302, 'PV', 'R-101 出口壓力', 'kg/cm2G', 11.8, 0.25),
    ('press', 'PDI', 1303, 'PV', 'E-201 壓差', 'kPa', 35.0, 2.5),
    ('press', 'PIC', 1304, 'PV', 'D-301 塔頂壓力', 'kg/cm2G', 1.20, 0.05),
    ('press', 'PI', 1305, 'PV', 'D-301 塔底壓力', 'kg/cm2G', 1.65, 0.06),
    ('press', 'PI', 1306, 'PV', '蒸汽集管壓力', 'kg/cm2G', 10.2, 0.3),
    ('press', 'PI', 1307, 'PV', 'P-101 進料泵出口壓力', 'kg/cm2G', 18.0, 0.5),
    ('press', 'PI', 1308, 'PV', 'P-102 循環泵出口壓力', 'kg/cm2G', 6.4, 0.2),
    ('press', 'PI', 1309, 'PV', '排氣管壓力', 'kPa', 8.0, 0.6),
    ('press', 'PI', 1310, 'PV', 'T-501 氮封壓力', 'kPa', 2.5, 0.15),
    ('level', 'LIC', 1401, 'PV', 'R-101 液位', '%', 55.0, 2.5),
    ('level', 'LIC', 1402, 'PV', 'D-301 塔底液位', '%', 48.0, 3.0),
    ('level', 'LI', 1403, 'PV', 'V-401 液位', '%', 62.0, 3.0),
    ('level', 'LIC', 1404, 'PV', 'V-402 液位', '%', 40.0, 2.5),
    ('level', 'LI', 1405, 'PV', 'T-501 產品槽液位', '%', 58.0, 6.0),
    ('level', 'LI', 1406, 'PV', 'T-502 原料槽液位', '%', 66.0, 6.0),
    ('level', 'LIC', 1407, 'PV', 'D-301 回流槽液位', '%', 50.0, 2.0),
    ('level', 'LI', 1408, 'PV', '觸媒槽液位', '%', 72.0, 4.0),
    ('valve', 'FV', 1101, 'OP', 'R-101 進料閥開度', '%', 58.0, 3.0),
    ('valve', 'FV', 1102, 'OP', '溶劑閥開度', '%', 45.0, 2.5),
    ('valve', 'FV', 1103, 'OP', '回流閥開度', '%', 52.0, 3.0),
    ('valve', 'TV', 1201, 'OP', 'R-101 加熱閥開度', '%', 47.0, 3.5),
    ('valve', 'TV', 1207, 'OP', '塔頂冷凝閥開度', '%', 39.0, 3.0),
    ('valve', 'PV', 1301, 'OP', 'R-101 壓力閥開度', '%', 33.0, 2.5),
    ('valve', 'PV', 1304, 'OP', '塔頂壓力閥開度', '%', 28.0, 2.5),
    ('valve', 'LV', 1401, 'OP', 'R-101 出料閥開度', '%', 51.0, 3.0),
    ('valve', 'LV', 1402, 'OP', '塔底出料閥開度', '%', 44.0, 3.0),
    ('valve', 'LV', 1404, 'OP', 'V-402 出料閥開度', '%', 36.0, 2.5),
    ('speed', 'SI', 1501, 'PV', 'R-101 攪拌機轉速', 'rpm', 120.0, 3.0),
    ('speed', 'SI', 1502, 'PV', 'P-101 進料泵轉速', 'rpm', 1450.0, 30.0),
    ('speed', 'SI', 1503, 'PV', 'P-102 循環泵轉速', 'rpm', 1480.0, 25.0),
    ('speed', 'SI', 1504, 'PV', 'E-203 冷卻風扇轉速', 'rpm', 960.0, 40.0),
    ('speed', 'SI', 1505, 'PV', 'P-103 出料泵轉速', 'rpm', 1420.0, 30.0),
    ('ana', 'AI', 1601, 'PV', '排氣含氧量', '%', 2.1, 0.15),
    ('ana', 'AI', 1602, 'PV', '排氣 CO 濃度', 'ppm', 35.0, 4.0),
    ('ana', 'AI', 1603, 'PV', '冷卻水 pH', 'pH', 7.6, 0.08),
    ('ana', 'AI', 1604, 'PV', '進料水分', 'ppm', 210.0, 15.0),
    ('ana', 'AI', 1605, 'PV', '冷卻水導電度', 'μS/cm', 820.0, 30.0),
]
assert len(TAGS) == 60
# 化驗值點位：(代號, 描述, 單位, 小數位數)
LABS = [('Y1', 'Y1 產品純度（化驗）', '%', 2), ('Y2', 'Y2 產品水分（化驗）', 'ppm', 1)]
DRIVERS = ((1101, 'FIC', 0.30), (1201, 'TIC', 0.25), (1301, 'PIC', -0.15))   # Y1 跟著這三個參數的 24 小時平均走
DRIFT_TAGS = ((1205, 'TI'), (1206, 'TI'), (1104, 'FI'))                       # 隱性偏移時和進料的關係反過來（E-201 一帶）
# L2 和 L1 寫法不同、但正規化後相同的單位（驗證頁比對單位時：全形半形、℃／°C、上標、µ／μ 不算不同）
L2_UNIT_SPELLING = {'℃': '°C', 'kg/cm2G': 'kg/cm²G', 'μS/cm': 'µS/cm'}
L2_LAB_UNIT_SPELLING = {'%': '％'}


def tag_name(line: str, code: str, num: int, suffix: str) -> str:
    return f"{line}-{code}-{num + (1000 if line == 'L2' else 0)}.{suffix}"


def lab_tag(line: str, key: str) -> str:
    return f'{line}-LAB-{key}'


def col_name(i: int) -> str:
    s = ''
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def serial(dt: datetime) -> float:
    return (dt - EPOCH) / timedelta(days=1)


def line_plan(line: str, days: int) -> dict:
    """每條線的事件（第幾天，可帶小數；0＝START 那天 00:00）。前一份＝[0, days)，後一份＝[days, 2×days)。"""
    d = days
    if line == 'L1':
        return dict(
            setpoint=[(30 + 8 / 24, 'A2')],                                          # 調設定值：進料提高（操作條件換段）
            shutdowns=[(52 + 10 / 24, 54 + 22 / 24, 'B'), (d + 56 + 9 / 24, d + 58 + 21 / 24, 'C')],
            trips=[(96 + 15 / 24, 96 + 18 / 24)],                                     # 短暫跳車 3 小時
            drift=(d + 95.0, d + 105.0),                                              # 隱性偏移（後一份的第 95～104 天）
            invalid_days=[40], same_slot_retest=[20, d + 30], later_retest=[(12, 5, 30), (77, 6, 10), (d + 71, 5, 50)],
            y1_bias=0.0, offsets={})
    return dict(
        setpoint=[],
        shutdowns=[(71 + 8 / 24, 73 + 20 / 24, 'B'), (d + 75 + 12 / 24, d + 77 + 12 / 24, 'C')],
        trips=[(33 + 2 / 24, 33 + 4 / 24)],
        drift=None,
        invalid_days=[], same_slot_retest=[d + 44], later_retest=[(58, 5, 40)],
        y1_bias=0.6,   # 線的差異：同樣的製程條件，L2 的化驗值平均高 0.6（例如化驗儀器或取樣點不同）
        # 線的差異：這幾個參數的操作水準和 L1 不同（單位：各參數的尺度）
        offsets={(1201, 'TIC'): 1.4, (1101, 'FIC'): -0.8, (1301, 'PIC'): 0.9, (1401, 'LIC'): 1.2, (1209, 'TI'): 1.0,
                 (1501, 'SI'): -1.0})


def ar1(rng, n, phi, sd=1.0):
    e = rng.normal(scale=sd * np.sqrt(1 - phi ** 2), size=n)
    out = np.empty(n)
    out[0] = rng.normal(scale=sd)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + e[i]
    return out


def daily_steps(rng, n_days, per_day, change_row, ramp):
    """每天換一次水準（N(0,1)、各天獨立）：第 d 天第 change_row 列之前是前一個水準 lev[d]，之後 ramp 列內線性換成 lev[d+1]。"""
    lev = rng.normal(size=n_days + 1)
    idx = np.arange(n_days * per_day)
    day = idx // per_day
    w = np.clip((idx % per_day - change_row) / ramp, 0.0, 1.0)
    return lev[day] * (1 - w) + lev[day + 1] * w


def simulate(line: str, days: int, step: int, seed: int) -> dict:
    """一條線、兩份（2×days 天）的 10 分鐘（或 step 秒）製程資料與停機真相。"""
    rng = np.random.default_rng(seed + (0 if line == 'L1' else 1000))
    plan = line_plan(line, days)
    per_day = 86400 // step
    n_days = 2 * days
    n = n_days * per_day
    t_day = np.arange(n) / per_day                      # 第幾天（小數）
    hour = (np.arange(n) % per_day) * step / 3600.0
    f = {'D1': daily_steps(rng, n_days, per_day, int(8 * 3600 / step), max(1, int(2 * 3600 / step))),
         'D2': daily_steps(rng, n_days, per_day, int(20 * 3600 / step), max(1, int(2 * 3600 / step))),
         'S1': ar1(rng, n, np.exp(-step / (3 * 86400))),
         'S2': ar1(rng, n, np.exp(-step / (5 * 86400))),
         'C': np.sin(2 * np.pi * (hour - 9) / 24)}
    # 每個參數對潛在因子的載荷（固定種子；Y1 的三個參數、隱性偏移的三個參數另外指定）
    load_rng = np.random.default_rng(seed + 7)          # 兩條線同一組載荷：同樣的製程
    loads = {}
    for cat, code, num, _sfx, _desc, _unit, _base, _scale in TAGS:
        v = {'D1': load_rng.normal(0, 0.6), 'D2': load_rng.normal(0, 0.4), 'S1': load_rng.normal(0, 0.5),
             'S2': load_rng.normal(0, 0.5), 'C': load_rng.normal(0, 0.4 if cat == 'temp' else 0.15)}
        loads[num, code] = v
    loads[1101, 'FIC'] = {'D1': 1.0, 'D2': 0.0, 'S1': 0.1, 'S2': 0.0, 'C': 0.0}
    loads[1201, 'TIC'] = {'D1': 0.0, 'D2': 1.0, 'S1': 0.0, 'S2': 0.1, 'C': 0.1}
    loads[1301, 'PIC'] = {'D1': 0.3, 'D2': 0.0, 'S1': 0.8, 'S2': 0.0, 'C': 0.0}
    loads[1101, 'FV'] = {'D1': 0.9, 'D2': 0.0, 'S1': 0.2, 'S2': 0.0, 'C': 0.0}
    loads[1108, 'FIC'] = {'D1': 0.95, 'D2': 0.0, 'S1': 0.1, 'S2': 0.0, 'C': 0.0}
    for num, code in DRIFT_TAGS:
        loads[num, code] = {**loads[num, code], 'D1': 0.9}
    # 操作條件的段：開頭 A1；調設定值、停機重開時換段（段的偏移以尺度為單位）
    seg_rng = np.random.default_rng(seed + 11 + (0 if line == 'L1' else 50))
    seg_offsets = {'A1': {k: 0.0 for k in loads}}
    a2 = {k: seg_rng.normal(0, 0.15) for k in loads}
    a2.update({(1101, 'FIC'): 0.9, (1101, 'FV'): 0.6, (1108, 'FIC'): 0.85})
    seg_offsets['A2'] = a2
    seg_offsets['B'] = {k: seg_rng.normal(0, 0.6) for k in loads}
    seg_offsets['B'].update({(1101, 'FIC'): 0.4, (1201, 'TIC'): -0.4, (1301, 'PIC'): 0.3})
    seg_offsets['C'] = {k: a2[k] + seg_rng.normal(0, 0.1) for k in loads}     # 第三段運轉回到 A2 附近（建模範圍內）
    seg = np.full(n, 'A1', dtype=object)
    events = sorted([(s, name) for s, name in plan['setpoint']] + [(e, name) for _s, e, name in plan['shutdowns']])
    for at, name in events:
        seg[t_day >= at] = name
    noise_rng = np.random.default_rng(seed + 21 + (0 if line == 'L1' else 50))
    drift_mask = np.zeros(n, dtype=bool)
    if plan['drift']:
        drift_mask = (t_day >= plan['drift'][0]) & (t_day < plan['drift'][1])
    values = {}
    for cat, code, num, sfx, desc, unit, base, scale in TAGS:
        lo = loads[num, code]
        z = sum(lo[k] * f[k] for k in FACTORS)
        if (num, code) in DRIFT_TAGS and plan['drift']:
            # 和進料的關係反過來（+L×D1 → −L×D1）；反過來的那一項限制在 ±2.5，極端的那幾天才不會跑出正常範圍
            z = z - lo['D1'] * (f['D1'] + np.clip(f['D1'], -2.5, 2.5)) * drift_mask
        z = z + np.array([seg_offsets[s][num, code] for s in seg])
        z = z + ar1(noise_rng, n, np.exp(-step / 4200.0), 0.35)
        values[num, code] = base + scale * (z + plan['offsets'].get((num, code), 0.0))
    # 停機、跳車與開機回穩：停機時進料降到門檻以下；開機後各參數以時間常數 τ（小時）回到正常
    downs = [(s, e, 10.0) for s, e, _ in plan['shutdowns']] + [(s, e, 4.0) for s, e in plan['trips']]
    text_mask = {k: np.zeros(n, dtype=bool) for k in values}
    for s, e, tau_h in downs:
        inside = (t_day >= s) & (t_day < e)
        if not inside.any():                               # --days 改小時，落在產生期間以外的事件不做
            continue
        k0 = int(np.argmax(inside))
        k1 = k0 + int(inside.sum())
        dt_in = (np.arange(k1 - k0) * step) / 3600.0
        for (num, code), arr in values.items():
            cat = next(c for c, cd, nm, *_ in TAGS if nm == num and cd == code)
            base = next(b for _c, cd, nm, _s, _d, _u, b, _sc in TAGS if nm == num and cd == code)
            start_val = arr[k0 - 1] if k0 > 0 else arr[0]
            if cat == 'flow':
                shut = np.full(k1 - k0, 0.012 * base)
            elif cat == 'temp':
                shut = 30 + (start_val - 30) * np.exp(-dt_in / 6.0)
            elif cat == 'press':
                shut = 0.12 * base + 0 * dt_in
            elif cat == 'speed':
                shut = np.zeros(k1 - k0)
            elif cat == 'valve':
                shut = np.zeros(k1 - k0) if num != 1207 else np.full(k1 - k0, 100.0)
            elif cat == 'level':
                shut = np.full(k1 - k0, start_val)
            else:
                shut = np.full(k1 - k0, base)
                text_mask[num, code][k0:k1] = True        # 分析儀停機時 PI 回錯誤字串
            shut = shut + noise_rng.normal(scale=0.01 * abs(base) + 1e-3, size=k1 - k0)
            normal_after = arr[k1:].copy()
            end_val = shut[-1]
            arr[k0:k1] = shut
            m = len(normal_after)
            dt_after = (np.arange(m) * step) / 3600.0
            arr[k1:] = normal_after - (normal_after - end_val) * np.exp(-dt_after / tau_h)
    # 零星的 PI 錯誤字串（分析儀與兩支壓力）：每份約 20 格
    for num, code in ((1602, 'AI'), (1604, 'AI'), (1309, 'PI'), (1310, 'PI')):
        idx = noise_rng.choice(n, size=max(1, n // 4000), replace=False)
        text_mask[num, code][idx] = True
    times = [START + timedelta(seconds=i * step) for i in range(n)]
    return dict(plan=plan, n=n, per_day=per_day, step=step, t_day=t_day, values=values, text_mask=text_mask,
                seg=seg, drift_mask=drift_mask, times=times, factors=f)


def mode_like_converter(feed: np.ndarray, step: int) -> np.ndarray:
    """照 pims_to_wide.py 的模式規則（--mode-below FEED_LIMIT、--transition-hours TRANSITION_HOURS）算每列的模式。"""
    out = np.empty(len(feed), dtype=object)
    last_stop = None
    trans = TRANSITION_HOURS * 3600 / step
    prev = 'maintenance'
    for k, x in enumerate(feed):
        if x != x:
            out[k] = prev
        elif x < FEED_LIMIT:
            out[k] = 'maintenance'
            last_stop = k
        elif last_stop is not None and k - last_stop <= trans:
            out[k] = 'transition'
        else:
            out[k] = 'steady'
        prev = out[k]
    return out


def lab_samples(line: str, sim: dict, days: int, seed: int) -> list[dict]:
    """化驗排程：每天 04:00～04:14 例行一筆；少數天缺例行；停機第一天照樣取樣（停機中取樣）、之後不取；另有同一格重量、
    當天稍後重量、加測（客戶保證、轉料）；L1 有一筆化驗系統寫了 -9999。Y1、Y2 同一份樣品；重量只量 Y1。"""
    rng = np.random.default_rng(seed + 31 + (0 if line == 'L1' else 50))
    plan = sim['plan']
    n_days = 2 * days
    down = [(s, e) for s, e, _ in plan['shutdowns']]
    out = []
    special = set(plan['invalid_days']) | set(plan['same_slot_retest']) | {d for d, _h, _m in plan['later_retest']}
    special |= {d for s, e in down for d in range(int(s) - 1, int(e) + 3)}
    pool = np.array([d for d in range(1, n_days) if d not in special])
    missing = set(int(x) for x in rng.choice(pool, size=max(1, n_days // 50), replace=False))
    for d in range(n_days):
        at = START + timedelta(days=d, hours=ROUTINE_HHMM[0], minutes=ROUTINE_HHMM[1] + int(rng.integers(0, 15)),
                               seconds=int(rng.integers(0, 60)))
        if d in plan['same_slot_retest']:                     # 重量要和例行落在同一個 10 分鐘格：例行 04:02、重量 04:07
            at = START + timedelta(days=d, hours=ROUTINE_HHMM[0], minutes=2)
        frac = d + (at - (START + timedelta(days=d))) / timedelta(days=1)
        in_down = [(s, e) for s, e in down if s <= frac < e]
        if d in missing:
            continue
        if in_down and frac - in_down[0][0] > 1.0:           # 停機超過一天：不取樣
            continue
        out.append(dict(time=at, kind='routine', y1=True, y2=True, in_shutdown=bool(in_down), invalid=d in plan['invalid_days']))
        if d in plan['same_slot_retest']:                     # 同一個 10 分鐘格：轉檔時只放最早一筆，其餘寫進轉換報告
            out.append(dict(time=at + timedelta(minutes=5), kind='retest_same_slot', y1=True, y2=False,
                            in_shutdown=bool(in_down), invalid=False))
    for d, hh, mm in plan['later_retest']:
        out.append(dict(time=START + timedelta(days=d, hours=hh, minutes=mm), kind='retest_later', y1=True, y2=False,
                        in_shutdown=False, invalid=False))
    extra_days = sorted(int(x) for x in rng.choice(np.arange(1, n_days), size=n_days // 6, replace=False))
    for d in extra_days:
        at = START + timedelta(days=d, hours=int(rng.integers(9, 21)), minutes=int(rng.integers(0, 60)))
        frac = d + (at - (START + timedelta(days=d))) / timedelta(days=1)
        if any(s <= frac < e for s, e in down):
            continue
        out.append(dict(time=at, kind='extra', y1=True, y2=True, in_shutdown=False, invalid=False))
    out.sort(key=lambda r: r['time'])
    return out


def window_means(sim: dict, at: datetime, hours: float = 24.0) -> tuple[dict, float]:
    """取樣時間所在格（10 分鐘，區間起點）之前 hours 小時的製程列平均（系統「化驗前固定 24 小時」的時窗），與其中穩態列的比例。"""
    step = sim['step']
    slot = int(((at - START) / timedelta(seconds=1)) // 600) * 600 // step
    k1 = slot
    k0 = k1 - int(hours * 3600 / step)
    if k0 < 0:
        return {}, 0.0
    means = {k: float(np.mean(v[k0:k1])) for k, v in sim['values'].items()}
    steady = float(np.mean(sim['mode'][k0:k1] == 'steady'))
    return means, steady


def assign_lab_values(line: str, sim: dict, samples: list[dict], seed: int) -> None:
    """Y1＝三個參數 24 小時平均的線性組合＋小雜訊（L1：可預測；L2 另加線的差異 y1_bias）；Y2＝和製程無關（每段一個水準＋前後批
    相關 0.66 的 AR(1)，像試用回報那條線）。重量的值＝同一天例行的值＋小差異。"""
    rng = np.random.default_rng(seed + 41 + (0 if line == 'L1' else 50))
    plan = sim['plan']
    spec = {(num, code): (base, scale) for _c, code, num, _s, _d, _u, base, scale in TAGS}
    seg_level = {s: rng.normal(0, 6.0) for s in ('A1', 'A2', 'B', 'C')}
    ar = 0.0
    last_routine = {}
    for rec in samples:
        means, steady = window_means(sim, rec['time'])
        rec['steady_frac'] = steady
        k = int(((rec['time'] - START) / timedelta(seconds=1)) // sim['step'])
        rec['segment'] = str(sim['seg'][min(k, sim['n'] - 1)])
        if rec['kind'] in ('retest_same_slot', 'retest_later'):
            base_rec = last_routine.get(rec['time'].date())
            y1 = (base_rec['Y1'] if base_rec and base_rec.get('Y1') is not None else 95.0) + rng.normal(0, 0.05)
            rec['Y1'] = round(float(y1), 2)
            rec['Y2'] = None
            continue
        if means:
            z = sum(c * (means[num, code] - spec[num, code][0]) / spec[num, code][1] for num, code, c in DRIVERS)
        else:                                                  # 第一天：前面沒有 24 小時的製程資料
            z = 0.0
        y1 = 95.0 + plan['y1_bias'] + z + rng.normal(0, 0.08)
        ar = 0.66 * ar + np.sqrt(1 - 0.66 ** 2) * rng.normal()
        y2 = 150.0 + seg_level[rec['segment']] + 5.0 * ar + rng.normal(0, 1.5)
        rec['Y1'] = round(float(y1), 2)
        rec['Y2'] = round(float(y2), 1)
        if rec['invalid']:
            rec['Y1'] = -9999.0
            rec['Y2'] = -9999.0
        rec['z_true'] = float(z)
        if rec['kind'] == 'routine':
            last_routine[rec['time'].date()] = rec


def fmt_value(x: float) -> str:
    return format(float(x), '.7g')


def write_xlsx(path: Path, pairs: list[dict]) -> None:
    """PI DataLink「整理版」的最小 .xlsx（一張工作表「工作表1」；文字用 inlineStr）。pairs＝[{desc, tag, times(serial 浮點數),
    values(浮點數或字串)}]。成員時間固定（ZIP_TIME），內容相同時檔案逐位元相同。"""
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel_ns = 'http://schemas.openxmlformats.org/package/2006/relationships'
    doc_rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    parts = {
        '[Content_Types].xml': (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>'),
        '_rels/.rels': (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{rel_ns}">'
            f'<Relationship Id="rId1" Type="{doc_rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>'),
        'xl/workbook.xml': (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{ns}" xmlns:r="{doc_rel}">'
            '<sheets><sheet name="工作表1" sheetId="1" r:id="rId1"/></sheets></workbook>'),
        'xl/_rels/workbook.xml.rels': (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{rel_ns}">'
            f'<Relationship Id="rId1" Type="{doc_rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'),
    }

    def text_cell(ref: str, text: str) -> str:
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(text))}</t></is></c>'

    cols = [(col_name(2 * j + 1), col_name(2 * j + 2)) for j in range(len(pairs))]
    rows_max = max(len(p['times']) for p in pairs)
    # 每一組的時間與數值先轉成字串（共用時間的製程點位只轉一次）
    cache: dict = {}
    t_strs, v_strs = [], []
    for p in pairs:
        key = id(p['times'])
        if key not in cache:
            cache[key] = [repr(float(t)) for t in p['times']]
        t_strs.append(cache[key])
        v_strs.append([None if isinstance(v, str) else fmt_value(v) for v in p['values']])
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name, text in parts.items():
            info = zipfile.ZipInfo(name, ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, text)
        info = zipfile.ZipInfo('xl/worksheets/sheet1.xml', ZIP_TIME)
        info.compress_type = zipfile.ZIP_DEFLATED
        with zf.open(info, 'w', force_zip64=True) as fo:
            head = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{ns}"><sheetData>']
            r1 = ''.join(text_cell(f'{tc}1', p['desc']) for (tc, _vc), p in zip(cols, pairs))
            r2 = ''.join(text_cell(f'{tc}2', p['tag']) + f'<c r="{vc}2"><v>{len(p["times"])}</v></c>'
                         for (tc, vc), p in zip(cols, pairs))
            head.append(f'<row r="1">{r1}</row><row r="2">{r2}</row>')
            fo.write(''.join(head).encode('utf-8'))
            buf = []
            for i in range(rows_max):
                rr = i + 3
                cells = []
                for j, (tc, vc) in enumerate(cols):
                    if i >= len(t_strs[j]):
                        continue
                    cells.append(f'<c r="{tc}{rr}"><v>{t_strs[j][i]}</v></c>')
                    v = v_strs[j][i]
                    cells.append(text_cell(f'{vc}{rr}', pairs[j]['values'][i]) if v is None
                                 else f'<c r="{vc}{rr}"><v>{v}</v></c>')
                buf.append(f'<row r="{rr}">' + ''.join(cells) + '</row>')
                if len(buf) >= 2000:
                    fo.write(''.join(buf).encode('utf-8'))
                    buf = []
            buf.append('</sheetData></worksheet>')
            fo.write(''.join(buf).encode('utf-8'))


def export_pairs(line: str, sim: dict, samples: list[dict], k0: int, k1: int, t0: datetime, t1: datetime) -> list[dict]:
    times = [serial(sim['times'][k]) for k in range(k0, k1)]
    pairs = []
    for _cat, code, num, sfx, desc, _unit, _base, _scale in TAGS:
        arr = sim['values'][num, code][k0:k1]
        mask = sim['text_mask'][num, code][k0:k1]
        vals = [NO_GOOD if m else float(x) for x, m in zip(arr, mask)]
        pairs.append(dict(desc=desc, tag=tag_name(line, code, num, sfx), times=times, values=vals))
    for key, desc, _unit, _digits in LABS:
        rows = [r for r in samples if r.get(key) is not None and t0 <= r['time'] < t1]
        pairs.append(dict(desc=desc, tag=lab_tag(line, key), times=[serial(r['time']) for r in rows],
                          values=[float(r[key]) for r in rows]))
    return pairs


def usable_routine(samples: list[dict], t0: datetime, t1: datetime) -> list[dict]:
    """自我檢查用的「可用的例行批」（近似系統的規則：例行、不是無效值、不是停機中取樣、時窗 24 小時穩態 ≥ 90%）。"""
    return [r for r in samples if r['kind'] == 'routine' and t0 <= r['time'] < t1 and not r['invalid']
            and not r['in_shutdown'] and r.get('steady_frac', 0) >= 0.9]


def skill_check(train: list[dict], valid: list[dict], key: str, x_of) -> dict:
    """用三個真的有關的參數（24 小時平均）做最小平方，看驗證批上能不能贏過「前一批化驗值」「建模期平均」（系統第⑧關的兩個基準；
    這裡只是檢查造的資料有沒有照設計，不是系統的算法）。"""
    X = np.array([x_of(r) for r in train])
    y = np.array([r[key] for r in train])
    A = np.c_[np.ones(len(X)), X]
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    Xv = np.array([x_of(r) for r in valid])
    yv = np.array([r[key] for r in valid])
    pred = np.c_[np.ones(len(Xv)), Xv] @ coef
    prev = np.r_[y[-1], yv[:-1]]
    mean = np.full(len(yv), y.mean())
    rmse = lambda a: float(np.sqrt(np.mean((yv - a) ** 2)))  # noqa: E731
    ss = float(np.sum((yv - yv.mean()) ** 2))
    r2 = lambda a: float(1 - np.sum((yv - a) ** 2) / ss) if ss > 0 else float('nan')  # noqa: E731
    return dict(n_train=len(y), n_valid=len(yv), model_rmse=rmse(pred), prev_rmse=rmse(prev), mean_rmse=rmse(mean),
                model_r2=r2(pred), prev_r2=r2(prev), mean_r2=r2(mean),
                beats_both=bool(rmse(pred) <= 0.9 * min(rmse(prev), rmse(mean))))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out')
    ap.add_argument('--days', type=int, default=130, help='每一份幾天（預設 130，約 4.3 個月；兩份接續）')
    ap.add_argument('--seed', type=int, default=SEED)
    ap.add_argument('--process-seconds', type=int, default=600, choices=(60, 600),
                    help='製程點位多久一筆：600＝PI 10 分鐘計算值（預設）；60＝每分鐘（轉檔工具用 --agg mean 平均成 10 分鐘）')
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / 'src' / 'health_index').is_dir() and (out == parent or parent in out.parents):
            print(f'輸出資料夾在 repo 裡（{parent}）：請改放 repo 外面（尤其不要放進 data/）。')
            return 2
    out.mkdir(parents=True, exist_ok=True)
    t_all = time.time()
    answers: dict = dict(generator='gen_lab.py', seed=a.seed, days_per_part=a.days, process_seconds=a.process_seconds,
                         start_local=START.strftime('%Y-%m-%d %H:%M'), timezone='Asia/Taipei（檔案裡的時間不帶時差）',
                         convert_opts={'L1': f'--step 600 --agg mean --mode-tag L1-FIC-1101.PV --mode-below {FEED_LIMIT:g} '
                                             f'--transition-hours {TRANSITION_HOURS}',
                                       'L2': f'--step 600 --agg mean --mode-tag L2-FIC-2101.PV --mode-below {FEED_LIMIT:g} '
                                             f'--transition-hours {TRANSITION_HOURS}'},
                         lines={}, files=[], checks={})
    sims, labs = {}, {}
    for line in ('L1', 'L2'):
        sim = simulate(line, a.days, a.process_seconds, a.seed)
        sim['mode'] = mode_like_converter(sim['values'][1101, 'FIC'], a.process_seconds)
        samples = lab_samples(line, sim, a.days, a.seed)
        assign_lab_values(line, sim, samples, a.seed)
        sims[line], labs[line] = sim, samples
    # ---- 寫檔 ----
    per_day = 86400 // a.process_seconds
    for line in ('L1', 'L2'):
        sim, samples = sims[line], labs[line]
        plan = sim['plan']
        info: dict = dict(parts=[], events={})
        for part in (1, 2):
            d0, d1 = (part - 1) * a.days, part * a.days
            t0, t1 = START + timedelta(days=d0), START + timedelta(days=d1)
            pairs = export_pairs(line, sim, samples, d0 * per_day, d1 * per_day, t0, t1)
            name = f'{line}_PI_export_{part}.xlsx'
            t_w = time.time()
            write_xlsx(out / name, pairs)
            part_samples = [r for r in samples if t0 <= r['time'] < t1]
            slots = {}
            for r in part_samples:
                key = (r['time'].replace(second=0, microsecond=0, minute=r['time'].minute // 10 * 10))
                slots.setdefault(key, []).append(r)
            collisions = sum(len(v) - 1 for v in slots.values() if len(v) > 1)
            usable = usable_routine(samples, t0, t1)
            info['parts'].append(dict(
                file=name, first_local=t0.strftime('%Y-%m-%d %H:%M'),
                last_local=(t1 - timedelta(seconds=a.process_seconds)).strftime('%Y-%m-%d %H:%M'),
                days=a.days, rows=a.days * per_day, pairs=len(pairs), bytes=(out / name).stat().st_size,
                write_seconds=round(time.time() - t_w, 1),
                lab=dict(routine=sum(r['kind'] == 'routine' for r in part_samples),
                         routine_in_shutdown=sum(r['kind'] == 'routine' and r['in_shutdown'] for r in part_samples),
                         routine_invalid=sum(r['kind'] == 'routine' and r['invalid'] for r in part_samples),
                         retest_same_slot=sum(r['kind'] == 'retest_same_slot' for r in part_samples),
                         retest_later=sum(r['kind'] == 'retest_later' for r in part_samples),
                         extra=sum(r['kind'] == 'extra' for r in part_samples),
                         y1_samples=sum(r.get('Y1') is not None for r in part_samples),
                         y2_samples=sum(r.get('Y2') is not None for r in part_samples),
                         same_slot_collisions_y1=collisions,
                         usable_routine_approx=len(usable),
                         days_without_routine=sorted(
                             (START + timedelta(days=d)).strftime('%Y-%m-%d') for d in range(d0, d1)
                             if not any(r['kind'] == 'routine' and r['time'].date() == (START + timedelta(days=d)).date()
                                        for r in part_samples)))))
            answers['files'].append(name)
        day = lambda x: (START + timedelta(days=x)).strftime('%Y-%m-%d %H:%M')  # noqa: E731
        info['events'] = dict(
            setpoint_change=[dict(at=day(s), new_segment=n) for s, n in plan['setpoint']],
            shutdowns=[dict(start=day(s), end=day(e), next_segment=n) for s, e, n in plan['shutdowns']],
            trips=[dict(start=day(s), end=day(e)) for s, e in plan['trips']],
            hidden_drift=(dict(start=day(plan['drift'][0]), end=day(plan['drift'][1]),
                               tags=[tag_name(line, c, n, 'PV') for n, c in DRIFT_TAGS],
                               what='這三支和進料流量的關係反過來（每支的數值都還在正常範圍內）；化驗值 Y1 不受影響')
                          if plan['drift'] else None),
            transition_hours_after_restart=TRANSITION_HOURS,
            y1=dict(formula='Y1 = 95 + y1_bias + 0.30×z(FIC-x101) + 0.25×z(TIC-x201) − 0.15×z(PIC-x301) + N(0, 0.08)；'
                            'z＝取樣前 24 小時平均減基準值、除以尺度', y1_bias=plan['y1_bias'],
                    drivers=[tag_name(line, c, n, 'PV') for n, c, _ in DRIVERS]),
            y2='和製程無關：每段操作條件一個水準＋前後批相關 0.66 的 AR(1)（像試用回報那條線）',
            line_offsets={tag_name(line, c, n, next(s for _x, cd, nm, s, *_r in TAGS if nm == n and cd == c)): v
                          for (n, c), v in plan['offsets'].items()})
        answers['lines'][line] = info
        # 單位與描述（匯入時填）
        rows = []
        for _cat, code, num, sfx, desc, unit, _b, _s in TAGS:
            u = L2_UNIT_SPELLING.get(unit, unit) if line == 'L2' else unit
            rows.append((tag_name(line, code, num, sfx), desc, u, '製程參數'))
        for key, desc, unit, _d in LABS:
            u = L2_LAB_UNIT_SPELLING.get(unit, unit) if line == 'L2' else unit
            rows.append((lab_tag(line, key), desc, u, f'化驗值（化驗項目名稱填 {key}）'))
        pd.DataFrame(rows, columns=['點位', '描述', '單位', '角色']).to_csv(out / f'units_{line}.csv', index=False,
                                                                       encoding='utf-8-sig', lineterminator='\n')
    pd.DataFrame([(tag_name('L1', c, n, s), tag_name('L2', c, n, s), d) for _x, c, n, s, d, *_r in TAGS]
                 + [(lab_tag('L1', k), lab_tag('L2', k), d) for k, d, _u, _g in LABS],
                 columns=['L1 點位', 'L2 點位', '描述']).to_csv(out / 'tag_map_L1_L2.csv', index=False, encoding='utf-8-sig',
                                                               lineterminator='\n')
    # ---- 自我檢查 ----
    ok = True
    checks = answers['checks']
    l1, l2 = sims['L1'], sims['L2']
    names1 = {tag_name('L1', c, n, s) for _x, c, n, s, *_r in TAGS}
    names2 = {tag_name('L2', c, n, s) for _x, c, n, s, *_r in TAGS}
    checks['tag_names'] = dict(l1=len(names1), l2=len(names2), shared=len(names1 & names2))
    ok &= len(names1) == len(names2) == 60 and not names1 & names2
    # (1) Y1 可預測、Y2 預測不了（前一份：依時間前 8 成建、後 2 成驗）
    d0, d1 = START, START + timedelta(days=a.days)
    u1 = usable_routine(labs['L1'], d0, d1)
    cut = int(round(len(u1) * 0.8))
    spec = {(n, c): (b, s) for _x, c, n, _sf, _d, _u, b, s in TAGS}

    def drivers_of(sim):
        def x_of(r):
            means, _ = window_means(sim, r['time'])
            return [(means[n, c] - spec[n, c][0]) / spec[n, c][1] for n, c, _w in DRIVERS]
        return x_of
    checks['L1_Y1_part1'] = skill_check(u1[:cut], u1[cut:], 'Y1', drivers_of(l1))
    checks['L1_Y2_part1'] = skill_check(u1[:cut], u1[cut:], 'Y2', drivers_of(l1))
    ok &= checks['L1_Y1_part1']['beats_both'] and not checks['L1_Y2_part1']['beats_both']
    # (2) 同一條線的下一份：用前一份全部可用批建、後一份可用批驗
    u1b = usable_routine(labs['L1'], d1, START + timedelta(days=2 * a.days))
    checks['L1_Y1_part2_with_part1_model'] = skill_check(u1, u1b, 'Y1', drivers_of(l1))
    # (3) 跨線：L1 前一份建，拿 L2 前一份驗（同樣的三個參數，L2 的點位）
    u2 = usable_routine(labs['L2'], d0, d1)
    checks['L2_Y1_part1_with_L1_model'] = skill_check(u1, u2, 'Y1', drivers_of(l2))
    # (4) 隱性偏移：每支都在範圍內、和進料的關係反過來
    plan1 = l1['plan']
    if not (plan1['drift'] and l1['drift_mask'].any()):   # --days 改小時隱性偏移可能落在產生期間以外
        ok = False
        checks['hidden_drift'] = '隱性偏移不在產生的期間裡（--days 太小）'
    else:
        dm = l1['drift_mask']
        ref = (l1['mode'] == 'steady') & (l1['t_day'] < plan1['drift'][0]) & ~dm
        within, corr = {}, {}
        feed = l1['values'][1101, 'FIC']
        day_idx = (l1['t_day']).astype(int)
        for n, c in DRIFT_TAGS:
            v = l1['values'][n, c]
            lo, hi = v[ref].min(), v[ref].max()
            within[tag_name('L1', c, n, 'PV')] = round(float(np.mean((v[dm] >= lo) & (v[dm] <= hi))), 4)
            dfm = pd.DataFrame({'d': day_idx, 'f': feed, 'v': v, 'drift': dm, 'ref': ref})
            daily_ref = dfm[dfm['ref']].groupby('d')[['f', 'v']].mean()
            daily_drift = dfm[dfm['drift']].groupby('d')[['f', 'v']].mean()
            corr[tag_name('L1', c, n, 'PV')] = dict(normal=round(float(daily_ref['f'].corr(daily_ref['v'])), 2),
                                                    drift=round(float(daily_drift['f'].corr(daily_drift['v'])), 2))
        checks['hidden_drift'] = dict(within_normal_range=within, daily_mean_corr_with_feed=corr)
        ok &= all(x >= 0.99 for x in within.values()) and all(v['normal'] > 0.3 and v['drift'] < -0.3 for v in corr.values())
    # (5) 化驗：每份都有例行、同一格重量（轉檔工具的「同一格多筆」）至少一份有
    collisions = sum(p['lab']['same_slot_collisions_y1'] for li in answers['lines'].values() for p in li['parts'])
    ok &= collisions >= 1 and all(p['lab']['routine'] > 0.9 * a.days for li in answers['lines'].values() for p in li['parts'])
    # (6) 跨線：取樣時間對得上、化驗值也一模一樣的批（驗證頁 k／m 那一句會不會出現）
    r1 = {(r['time'].replace(second=0, microsecond=0, minute=r['time'].minute // 10 * 10)): r['Y1']
          for r in labs['L1'] if r['kind'] == 'routine' and r['time'] < d1 and not r['invalid']}
    same = sum(1 for r in labs['L2'] if r['kind'] == 'routine' and r['time'] < d1
               and r1.get(r['time'].replace(second=0, microsecond=0, minute=r['time'].minute // 10 * 10)) == r['Y1'])
    checks['L1_L2_same_slot_same_Y1'] = same
    answers['seconds'] = round(time.time() - t_all, 1)
    answers['self_check_ok'] = bool(ok)
    with open(out / 'answers.json', 'w', encoding='utf-8', newline='\n') as fo:
        json.dump(answers, fo, ensure_ascii=False, indent=1)
    # ---- 印出 ----
    print(f'輸出到 {out}（{answers["seconds"]} 秒）')
    for line, li in answers['lines'].items():
        for p in li['parts']:
            lab = p['lab']
            print(f"  {p['file']}：{p['first_local']} ～ {p['last_local']}，{p['rows']:,} 列 × {p['pairs']} 組點位，"
                  f"{p['bytes'] / 1024 / 1024:.1f} MB（{p['write_seconds']} 秒）；例行 {lab['routine']}（停機中 "
                  f"{lab['routine_in_shutdown']}、無效值 {lab['routine_invalid']}）、同一格重量 {lab['retest_same_slot']}、"
                  f"稍後重量 {lab['retest_later']}、加測 {lab['extra']}；可用例行約 {lab['usable_routine_approx']}")
    c = checks
    print('自我檢查：')
    print(f"  點位名稱：L1 {c['tag_names']['l1']} 個、L2 {c['tag_names']['l2']} 個、相同的 {c['tag_names']['shared']} 個（要 0）")
    for key, label in (('L1_Y1_part1', 'L1 Y1 前一份（前 8 成建、後 2 成驗）'), ('L1_Y2_part1', 'L1 Y2 前一份'),
                       ('L1_Y1_part2_with_part1_model', 'L1 Y1 前一份建、後一份驗'),
                       ('L2_Y1_part1_with_L1_model', 'L1 Y1 的關係拿去 L2 前一份驗')):
        s = c[key]
        print(f"  {label}：建 {s['n_train']}、驗 {s['n_valid']}；誤差 模型 {s['model_rmse']:.3f}、前一批 {s['prev_rmse']:.3f}、"
              f"建模期平均 {s['mean_rmse']:.3f}；R² 模型 {s['model_r2']:.2f}；兩個都贏 1 成：{'是' if s['beats_both'] else '否'}")
    if isinstance(c.get('hidden_drift'), dict):
        for tag, frac in c['hidden_drift']['within_normal_range'].items():
            cc = c['hidden_drift']['daily_mean_corr_with_feed'][tag]
            print(f"  隱性偏移 {tag}：{frac:.1%} 的點落在正常期間的最小～最大之內；和進料的日平均相關 正常 {cc['normal']:+.2f} → "
                  f"偏移 {cc['drift']:+.2f}")
    print(f"  L1、L2 前一份：同一格、Y1 也一模一樣的例行批 {c['L1_L2_same_slot_same_Y1']} 批")
    print('  結果：' + ('通過' if ok else '不通過（看 answers.json 的 checks）'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
