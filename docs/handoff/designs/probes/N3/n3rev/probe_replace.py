import json, os, sys, tempfile
base = sys.argv[1]
os.makedirs(base, exist_ok=True)
target = os.path.join(base, "environment.json")
with open(target, "w", encoding="utf-8") as f:
    json.dump({"role": "pilot"}, f)
# 1) another handle open for reading while os.replace onto it
h = open(target, "r", encoding="utf-8")
fd, tmp = tempfile.mkstemp(dir=base, suffix=".tmp")
with os.fdopen(fd, "w", encoding="utf-8") as s:
    json.dump({"role": "production"}, s)
try:
    os.replace(tmp, target)
    print("replace while reader open: OK")
except OSError as e:
    print("replace while reader open:", type(e).__name__, getattr(e, "winerror", None))
finally:
    h.close()
    if os.path.exists(tmp):
        os.remove(tmp)
# 2) byte size of extra key with indent=2 inside a list of dicts
item = {"id": "INC-1", "status": "open"}
for key in ("env", "opened_env"):
    for val in ("trial", "pilot", "production", "unconfirmed", "unreadable"):
        a = json.dumps([item], ensure_ascii=False, indent=2)
        b = json.dumps([{**item, key: val}], ensure_ascii=False, indent=2)
        print(key, val, len(b.encode("utf-8")) - len(a.encode("utf-8")))
print(sys.version)
