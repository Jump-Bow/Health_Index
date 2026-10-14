"""N11 紅隊修訂的成本探針（設計用原型，不是產品程式）：在 HEAD 複本上量
1) IncidentStore.list() 讀 N 件（既有成本，對照）
2) 逾期（從第一次開案算，不走歷程）
3) 本月「逾期後才關」：讀每件所有由人關案的歷程（任一筆 over 為真就算一件）
4) 集中關案：讀歷程裡所有由人關案的紀錄（依人分組、排序、60 分鐘窗、相隔 ≤60 分鐘合併）
造檔時約 1/5 的已關案有「關→重開→再關」兩筆關案歷程。
用法：python -I probe_rev.py <複本根目錄> <暫存資料夾>
"""
import os
import sys
import time
import json
import random
from datetime import datetime, timedelta, timezone

root, tmp = sys.argv[1], sys.argv[2]
os.makedirs(tmp, exist_ok=True)
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(tmp, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(tmp, "models")
assert os.environ["HEALTH_INDEX_DATA_DIR"].startswith(tmp)
assert os.environ["HEALTH_INDEX_MODELS_DIR"].startswith(tmp)
assert "奇美" not in os.environ["HEALTH_INDEX_DATA_DIR"] and "奇美" not in os.environ["HEALTH_INDEX_MODELS_DIR"]
sys.path[:0] = [os.path.join(root, "src")]

import health_index  # noqa: E402
from health_index.deploy.events import Incident, IncidentStore  # noqa: E402
from health_index.deploy.runner import atomic_json_write  # noqa: E402
from dataclasses import asdict  # noqa: E402

assert os.path.abspath(health_index.__file__).startswith(os.path.abspath(root)), health_index.__file__
print("health_index from", health_index.__file__)

TW = timezone(timedelta(hours=8))
NOW = datetime(2026, 10, 14, 12, 0, tzinfo=TW)
MONTH0 = datetime(2026, 10, 1, tzinfo=TW)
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
            t = opened
            for _ in range(2 if rnd.random() < 0.2 else 1):
                t = t + timedelta(hours=rnd.uniform(0.1, 300))
                who = rnd.choice(["王", "李", "陳"])
                over = (t - opened).total_seconds() / 3600 > LIMIT_H[sev]
                hist.append({"at": t.isoformat(timespec="seconds"), "by": who, "action": "close", "from": "open",
                             "to": "closed", "reason": rnd.choice(["real", "false_alarm", "ignore"]),
                             "overdue": {"over": over, "open_h": 1.0, "limit_h": LIMIT_H[sev]}})
                last_close = t
                if len(hist) < 3 and rnd.random() < 0.2:
                    t = t + timedelta(hours=rnd.uniform(1, 100))
                    hist.append({"at": t.isoformat(timespec="seconds"), "by": who, "action": "reopen",
                                 "from": "closed", "to": "open", "note": "x"})
            d.update(closed_at=last_close.isoformat(timespec="seconds"), closed_by=hist[-1]["by"],
                     close_reason="real", close_note="n")
        d["history"] = hist
        items.append(d)
    return items


def overdue_from_first_open(items, now):
    out = 0
    for it in items:
        if it["status"] == "closed" or not it.get("opened_at"):
            continue
        if (now - datetime.fromisoformat(it["opened_at"])).total_seconds() / 3600.0 > LIMIT_H.get(it.get("severity"), 24.0):
            out += 1
    return out


def human_closes(it):
    for h in it.get("history") or []:
        if h.get("action") == "close" and h.get("reason") != "process_deleted" and h.get("by") not in (None, "", "系統"):
            yield h


def closed_overdue_month(items):
    n = 0
    for it in items:
        if any(datetime.fromisoformat(h["at"]) >= MONTH0 and (h.get("overdue") or {}).get("over") is True
               for h in human_closes(it)):
            n += 1
    return n


def bursts_from_history(items, window_min=60, k=5):
    by = {}
    for it in items:
        for h in human_closes(it):
            by.setdefault(h["by"], []).append(datetime.fromisoformat(h["at"]))
    bursts = 0
    marked_total = 0
    w = window_min * 60
    for who, ts in by.items():
        ts.sort()
        flag = [False] * len(ts)
        j = 0
        for i in range(len(ts)):
            j = max(j, i)
            while j + 1 < len(ts) and (ts[j + 1] - ts[i]).total_seconds() <= w:
                j += 1
            if j - i + 1 >= k:
                for x in range(i, j + 1):
                    flag[x] = True
        prev = None
        for x, t in enumerate(ts):
            if flag[x]:
                if prev is None or (t - prev).total_seconds() > w:
                    bursts += 1
                prev = t
                marked_total += 1
    return bursts, marked_total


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
    t_over, n_over = timed(overdue_from_first_open, items, NOW)
    t_co, n_co = timed(closed_overdue_month, items)
    t_b, nb = timed(bursts_from_history, items)
    res[n] = {"file_kb": round(os.path.getsize(path) / 1024), "list_ms": round(t_list * 1000, 1),
              "overdue_ms": round(t_over * 1000, 2), "overdue_n": n_over,
              "closed_overdue_month_ms": round(t_co * 1000, 2), "closed_overdue_month_n": n_co,
              "bursts_ms": round(t_b * 1000, 2), "bursts": nb}
    print(n, res[n], flush=True)

with open(os.path.join(tmp, "probe_rev.json"), "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
