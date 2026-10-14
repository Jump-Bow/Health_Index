import os, sys
S = sys.argv[1]
d, m = os.environ.get("HEALTH_INDEX_DATA_DIR",""), os.environ.get("HEALTH_INDEX_MODELS_DIR","")
assert d.replace("\\","/").startswith(S) and m.replace("\\","/").startswith(S), (d, m)
import health_index, frontend
print("health_index from", health_index.__file__)
print("frontend from", frontend.__file__)
assert S in health_index.__file__.replace("\\","/"), "loaded repo src, not copy"
