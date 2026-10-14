"""P3-7 量測共用：隔離目錄、assert 載入的是複本。"""
import os, sys, time
SP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.join(SP, "repo")
RUN = os.path.join(SP, "run")
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(RUN, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(RUN, "models")
assert "scratchpad" in os.environ["HEALTH_INDEX_DATA_DIR"] and "P3-7" in os.environ["HEALTH_INDEX_DATA_DIR"]
assert "scratchpad" in os.environ["HEALTH_INDEX_MODELS_DIR"] and "P3-7" in os.environ["HEALTH_INDEX_MODELS_DIR"]
sys.path[:0] = [os.path.join(REPO, "src"), REPO]
os.chdir(REPO)
import health_index
assert os.path.realpath(health_index.__file__).startswith(os.path.realpath(REPO)), health_index.__file__
DATA = os.environ["HEALTH_INDEX_DATA_DIR"]; MODELS = os.environ["HEALTH_INDEX_MODELS_DIR"]
REG = os.path.join(MODELS, "registry.json"); INC = os.path.join(MODELS, "incidents.json")

class T:
    def __init__(self, label): self.label = label
    def __enter__(self): self.t = time.perf_counter(); return self
    def __exit__(self, *a):
        self.dt = time.perf_counter() - self.t
        print(f"[time] {self.label}: {self.dt:.2f}s", flush=True)
