import os, sys
rt = os.path.dirname(os.path.abspath(__file__))
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(rt, "data_dir")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(rt, "models_dir")
assert os.environ["HEALTH_INDEX_DATA_DIR"].lower().startswith(rt.lower()) and "奇美" not in os.environ["HEALTH_INDEX_DATA_DIR"]
sys.path.insert(0, os.path.join(rt, "head", "src"))
from health_index.deploy.reentry import min_windows_for_clean, clean_miss
from health_index.deploy.activation import fpr_lower95
for h, s in [(5,5),(9,10),(10,10),(4,5),(3,6),(11,20),(20,20),(1,1),(2,2)]:
    print(h, s, round(fpr_lower95(h,s),4), min_windows_for_clean(h, s, 2))
