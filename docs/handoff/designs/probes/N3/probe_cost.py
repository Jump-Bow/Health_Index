"""N3 探針：環境身分檔讀取＋比對的成本（不 import 專案程式，不碰任何使用者資料）。"""
import json, os, socket, sys, time
root = sys.argv[1]
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(root, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(root, "models")
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"].replace("\\", "/")
data = os.environ["HEALTH_INDEX_DATA_DIR"]
os.makedirs(data, exist_ok=True)
path = os.path.join(data, "environment.json")
hist = [{"at": "2026-12-01T09:00:00+08:00", "by": "王小明", "from": "pilot", "to": "production",
         "reason": "正式上線" * 5, "host": "PLANT-PC01", "data_dir": "D:\HI\hi_data\workspace",
         "confirm_single": True} for _ in range(50)]
doc = {"schema_version": 1, "version": 50, "role": "production", "host": "PLANT-PC01",
       "data_dir": "D:\HI\hi_data\workspace", "declared_at": "2026-12-01T09:00:00+08:00",
       "declared_by": "王小明", "reason": "正式上線", "history": hist}
with open(path, "w", encoding="utf-8") as f:
    json.dump(doc, f, ensure_ascii=False, indent=1)
size = os.path.getsize(path)
def once():
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    here = socket.gethostname()
    cur = os.path.normcase(os.path.realpath(data))
    return (d["host"].casefold() == here.casefold()) and (os.path.normcase(d["data_dir"]) == cur)
N = 2000
t = time.perf_counter()
for _ in range(N):
    once()
per = (time.perf_counter() - t) / N * 1000
t = time.perf_counter()
for _ in range(N):
    socket.gethostname()
gh = (time.perf_counter() - t) / N * 1000
t = time.perf_counter()
for _ in range(N):
    os.path.realpath(data)
rp = (time.perf_counter() - t) / N * 1000
# 寫入成本（原子寫：tmp + os.replace）
t = time.perf_counter()
for i in range(100):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)
wr = (time.perf_counter() - t) / 100 * 1000
# 待辦多一個鍵的大小
inc = {"env": "pilot"}
extra = len(json.dumps(inc, ensure_ascii=False)) - 2
print(json.dumps({"file_bytes_50_history": size, "read_and_compare_ms": round(per, 4), "gethostname_ms": round(gh, 4),
                  "realpath_ms": round(rp, 4), "atomic_write_fsync_ms": round(wr, 3), "incident_extra_bytes": extra,
                  "host": "(redacted)", "python": sys.version.split()[0]}, ensure_ascii=False))
