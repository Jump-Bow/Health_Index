"""P2-5 問題重現：(1) 待辦頁不顯示 stats／ROI；(2) 平均處理時間把「忽略」「產線已刪除自動關案」也算進去；
(3) 重開再關的案、補評歷史資料的案、品質種類的案怎麼被計；(4) CSV 的 BOM 與關案人欄。

只在本資料夾的暫存事件檔上操作；不 import frontend.demo_app（workbench 只為檢查 event_list 輸出）。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "hi_data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "hi_models")
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"]

from health_index.deploy import demo  # noqa: E402
from health_index.deploy.events import IncidentStore  # noqa: E402

path = os.path.join(HERE, "kpi_incidents.json")
if os.path.exists(path):
    os.remove(path)
s = IncidentStore(path)


def mk(product, opened, kind="process", sev="critical"):
    return s.open_incident(product=product, window=(0, 60), health=0.3, confidence=0.9, top_cause="xmeas07",
                           detected_at="2026-09-30T08:00:00+08:00", opened_at=opened, kind=kind, severity=sev)


a = mk("L1", "2026-10-01T08:00:00+08:00")
s.close(a.id, note="換墊片", by="王", at="2026-10-01T10:00:00+08:00", reason="real")              # 2 h，真實處置
b = mk("L2", "2026-10-02T08:00:00+08:00")
s.close(b.id, note="誤報", by="李", at="2026-10-02T08:06:00+08:00", reason="false_alarm")        # 0.1 h，誤報
c = mk("L3", "2026-09-20T08:00:00+08:00")
s.close(c.id, note="已知試車", by="陳", at="2026-10-05T08:00:00+08:00", reason="ignore")         # 15 天，忽略
d = mk("L4", "2026-09-01T08:00:00+08:00")
s.close(d.id, note="製程已軟刪除", by="管理員", at="2026-10-06T08:00:00+08:00", reason="process_deleted")  # 35 天
e = mk("L5", "2026-10-03T08:00:00+08:00")
s.close(e.id, note="先關", by="王", at="2026-10-03T09:00:00+08:00", reason="real")
s.reopen(e.id, by="李", reason="又出現", at="2026-10-04T08:00:00+08:00")
s.close(e.id, note="真正修好", by="李", at="2026-10-04T12:00:00+08:00", reason="real")           # 從開案算 28 h
f = mk("L6", "2026-10-07T08:00:00+08:00", kind="quality", sev="warning")                           # 未結

st = s.stats()
ov = demo.event_overview(path, avg_loss_per_unplanned_stop=1_000_000)
real_only = [it["mttr_sec"] for it in s.list() if it.get("close_reason") == "real" and it.get("mttr_sec") is not None]
out = {"stats": st, "roi": ov["roi"],
       "mean_mttr_hr_real_only": round(sum(real_only) / len(real_only) / 3600, 2),
       "csv_has_bom": demo.incidents_to_csv(s.list()).startswith("﻿"),
       "csv_header": demo.incidents_to_csv(s.list()).splitlines()[0]}
try:
    from frontend import workbench as wb
    html = str(wb.event_list(ov, {}, "all"))
    out["event_list_mentions_mttr_or_roi"] = any(t in html for t in ("MTTR", "平均處理", "誤報 ", "效益", "est_savings"))
except Exception as exc:  # noqa: BLE001
    out["event_list_error"] = repr(exc)
print(json.dumps(out, ensure_ascii=False, indent=1))
with open(os.path.join(HERE, "exp3_result.json"), "w", encoding="utf-8") as fh:
    json.dump(out, fh, ensure_ascii=False, indent=1)
