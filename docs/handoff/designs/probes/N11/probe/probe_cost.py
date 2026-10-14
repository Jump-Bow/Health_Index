"""N11 成本探針（設計用，不是產品程式）：在 HEAD 複本上量
1) IncidentStore.list() 讀 N 件的時間（既有成本，對照用）
2) 逾期計算原型（每件一次時間解析＋比較）的時間
3) 成批關案原型（依關案人分組、排序、滑動 60 分鐘窗）的時間
4) workbench.event_list 畫 N 張卡的時間（既有成本），以及每張卡多一行字的增量

用法：python -I probe_cost.py <複本根目錄> <暫存資料夾>
"""
import os
import sys
import time
import json
import random
from datetime import datetime, timedelta, timezone

root, tmp = sys.argv[1], sys.argv[2]
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(tmp, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(tmp, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(tmp)
assert os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(tmp)
assert "奇美" not in os.environ["HEALTH_INDEX_DATA_DIR"] and "奇美" not in os.environ["HEALTH_INDEX_MODELS_DIR"]
sys.path[:0] = [os.path.join(root, "src"), root]

import health_index  # noqa: E402
from health_index.deploy.events import Incident, IncidentStore  # noqa: E402
from health_index.deploy.runner import atomic_json_write  # noqa: E402
from dataclasses import asdict  # noqa: E402

assert os.path.abspath(health_index.__file__).startswith(os.path.abspath(root)), health_index.__file__
print("health_index from", health_index.__file__)

TW = timezone(timedelta(hours=8))
NOW = datetime(2026, 10, 14, 12, 0, tzinfo=TW)
LIMIT_H = {"critical": 24.0, "warning": 72.0, "info": 168.0}


def make(n, seed=0):
    rnd = random.Random(seed)
    items = []
    for i in range(n):
        opened = NOW - timedelta(hours=rnd.uniform(0, 24 * 90))
        sev = rnd.choice(["critical", "warning", "info"])
        status = rnd.choice(["open", "ack", "closed", "closed", "closed"])
        inc = Incident(id=f"INC-{i + 1:04d}", product=f"L{i % 10}", detected_at=opened.isoformat(timespec="seconds"),
                       window=[0, 60], health=0.5, confidence=0.9, top_cause="X1", severity=sev,
                       opened_at=opened.isoformat(timespec="seconds"))
        d = asdict(inc)
        d["status"] = status
        hist = [{"at": d["opened_at"], "by": "系統", "action": "system_open", "from": None, "to": "open"}]
        if status == "closed":
            closed = opened + timedelta(hours=rnd.uniform(0.1, 300))
            who = rnd.choice(["王", "李", "陳"])
            d.update(closed_at=closed.isoformat(timespec="seconds"), closed_by=who,
                     close_reason=rnd.choice(["real", "false_alarm", "ignore"]), close_note="n")
            hist.append({"at": d["closed_at"], "by": who, "action": "close", "from": "open", "to": "closed",
                         "overdue": {"limit_h": LIMIT_H[sev], "open_h": 1.0, "over": False}})
        d["history"] = hist
        items.append(d)
    return items


def overdue_proto(items, now):
    out = 0
    for it in items:
        if it["status"] == "closed":
            continue
        base = it.get("opened_at")
        for h in it.get("history") or []:
            if h.get("action") == "reopen":
                base = h.get("at")
        if not base:
            continue
        hours = (now - datetime.fromisoformat(base)).total_seconds() / 3600.0
        if hours > LIMIT_H.get(it.get("severity"), 168.0):
            out += 1
    return out


def bursts_proto(items, window_min=60, k=5):
    by = {}
    for it in items:
        if it["status"] == "closed" and it.get("close_reason") != "process_deleted" and it.get("closed_by"):
            by.setdefault(it["closed_by"], []).append(datetime.fromisoformat(it["closed_at"]))
    marked = 0
    for who, ts in by.items():
        ts.sort()
        flag = [False] * len(ts)
        j = 0
        for i in range(len(ts)):
            if j < i:
                j = i
            while j + 1 < len(ts) and (ts[j + 1] - ts[i]).total_seconds() <= window_min * 60:
                j += 1
            if j - i + 1 >= k:
                for x in range(i, j + 1):
                    flag[x] = True
        marked += sum(flag)
    return marked


def timed(fn, *a, reps=5):
    best = None
    for _ in range(reps):
        t = time.perf_counter()
        r = fn(*a)
        dt = time.perf_counter() - t
        best = dt if best is None or dt < best else best
    return best, r


res = {"health_index": health_index.__file__}
for n in (200, 1000, 5000):
    path = os.path.join(tmp, f"incidents_{n}.json")
    atomic_json_write(make(n), path)
    store = IncidentStore(path)
    t_list, items = timed(store.list)
    t_over, n_over = timed(overdue_proto, items, NOW)
    t_burst, n_burst = timed(bursts_proto, items)
    res[n] = {"file_kb": round(os.path.getsize(path) / 1024), "list_s": round(t_list, 4),
              "overdue_s": round(t_over, 5), "overdue_n": n_over, "burst_s": round(t_burst, 5), "burst_n": n_burst}
    print(n, res[n], flush=True)

# 4) 待辦頁畫卡片（既有成本）與每張卡多一行字的增量
from frontend import workbench as wb  # noqa: E402
from dash import html  # noqa: E402

for n in (200, 1000):
    items = IncidentStore(os.path.join(tmp, f"incidents_{n}.json")).list()
    ov = {"incidents": items}
    t_cards, _ = timed(wb.event_list, ov, {}, "all", reps=3)
    extra = lambda: [html.Small("逾期：已開 4 天 2 小時（中的時限 72 小時）") for _ in items]  # noqa: E731
    t_extra, _ = timed(extra, reps=3)
    res[f"cards_{n}"] = {"event_list_s": round(t_cards, 3), "extra_line_s": round(t_extra, 4)}
    print("cards", n, res[f"cards_{n}"], flush=True)

with open(os.path.join(tmp, "probe_cost.json"), "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
