import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from health_index.deploy import demo, policy
st = policy.read(DATA)
r = demo.set_line_policy(REG, DATA, "ccpp", "stop_gap_minutes", 240, by="p3-7量測", reason="ccpp 每小時一筆", expected_version=st["version"])
print("ok", r.get("version"))
