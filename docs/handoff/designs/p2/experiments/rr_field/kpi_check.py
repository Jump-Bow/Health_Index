"""獨立重算：stats() 的平均處理時間、只算 real 的平均，及本月關案分母含系統自動關案的影響。"""
import os, statistics, json
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "hi_data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "hi_models")
assert "rr_field" in os.environ["HEALTH_INDEX_DATA_DIR"] and "rr_field" in os.environ["HEALTH_INDEX_MODELS_DIR"]
from health_index.deploy.events import IncidentStore
p = os.path.join(HERE, "inc.json")
if os.path.exists(p): os.remove(p)
s = IncidentStore(p)
def mk(prod, opened):
    return s.open_incident(product=prod, window=(0, 60), health=0.3, confidence=0.9, top_cause="x",
                           detected_at="2026-09-30T08:00:00+08:00", opened_at=opened, severity="critical")
# 不同於設計者的情境：3 件 real（1h, 5h, 30h）、1 件 ignore 10 天、1 件 reopened（中間關了 20h）
a = mk("L1", "2026-10-01T08:00:00+08:00"); s.close(a.id, note="n", by="A", at="2026-10-01T09:00:00+08:00", reason="real")
b = mk("L1", "2026-10-02T08:00:00+08:00"); s.close(b.id, note="n", by="A", at="2026-10-02T13:00:00+08:00", reason="real")
c = mk("L2", "2026-10-03T08:00:00+08:00"); s.close(c.id, note="n", by="A", at="2026-10-04T14:00:00+08:00", reason="real")
d = mk("L2", "2026-09-25T08:00:00+08:00"); s.close(d.id, note="n", by="A", at="2026-10-05T08:00:00+08:00", reason="ignore")
e = mk("L3", "2026-10-06T08:00:00+08:00"); s.close(e.id, note="n", by="A", at="2026-10-06T09:00:00+08:00", reason="real")
s.reopen(e.id, by="B", reason="again", at="2026-10-07T05:00:00+08:00"); s.close(e.id, note="n", by="B", at="2026-10-07T06:00:00+08:00", reason="real")
# 刪線系統關案 5 件 + 誤報 1 件
for i in range(5):
    x = mk("L9", "2026-10-08T08:00:00+08:00"); s.close(x.id, note="del", by="系統", at="2026-10-09T08:00:00+08:00", reason="process_deleted")
f = mk("L1", "2026-10-08T08:00:00+08:00"); s.close(f.id, note="fa", by="A", at="2026-10-08T08:30:00+08:00", reason="false_alarm")
st = s.stats()
items = s.list()
real = [it["mttr_sec"]/3600 for it in items if it.get("close_reason") == "real"]
closed = [it for it in items if it["status"] == "closed"]
out = {"stats_mean_hr": st["mean_mttr_hr"], "real_only_mean_hr": round(statistics.mean(real), 2),
       "real_only_median_hr": statistics.median(real), "real_n": len(real),
       "reopened_case_hr": [round(it["mttr_sec"]/3600, 1) for it in items if it.get("reopen_count")],
       "fa_ratio_all_closed": f"{sum(it.get('close_reason')=='false_alarm' for it in closed)}/{len(closed)}",
       "fa_ratio_human_closed": f"{sum(it.get('close_reason')=='false_alarm' for it in closed)}/{sum(it.get('close_reason')!='process_deleted' for it in closed)}"}
print(json.dumps(out, ensure_ascii=False, indent=1))
json.dump(out, open(os.path.join(HERE, "kpi_check.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
