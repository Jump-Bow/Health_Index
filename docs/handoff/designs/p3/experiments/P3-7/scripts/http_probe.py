"""對隔離伺服器（port 8402）發 Dash callback 請求，量產線頁進線（完整趨勢＋全廠清單＋摘要同時）與 A→B→A、首頁刷新的實際回應時間。"""
import os, sys, json, time, threading, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
sys.path.insert(0, REPO)
from frontend import fleet
URL = "http://127.0.0.1:8402/_dash-update-component"
def post(output, outputs, inputs, state, changed):
    body = json.dumps({"output": output, "outputs": outputs, "inputs": inputs, "state": state,
                       "changedPropIds": changed}).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    t = time.perf_counter()
    with urllib.request.urlopen(req, timeout=1200) as r:
        data = r.read(); code = r.status
    return time.perf_counter() - t, code, data
def run_view(bundle, last=None):
    return post("..run-status.children...timeline.figure...ymap.figure...tl-store.data...run-key.data..",
                [{"id": i, "property": p} for i, p in (("run-status", "children"), ("timeline", "figure"), ("ymap", "figure"),
                                                       ("tl-store", "data"), ("run-key", "data"))],
                [{"id": "screen", "property": "data", "value": "fleet"}, {"id": "bundle-store", "property": "data", "value": bundle}],
                [{"id": "dataset", "property": "value", "value": None}, {"id": "window", "property": "value", "value": 60},
                 {"id": "run-key", "property": "data", "value": last}], ["bundle-store.data"])
def fleet_metrics(pid):
    return post("..fleet-metrics.children...fleet-next.children..",
                [{"id": "fleet-metrics", "property": "children"}, {"id": "fleet-next", "property": "children"}],
                [{"id": "screen", "property": "data", "value": "fleet"}, {"id": "fleet-line", "property": "data", "value": pid},
                 {"id": "registry-refresh", "property": "data", "value": None}, {"id": "events-refresh", "property": "data", "value": None},
                 {"id": "tick", "property": "n_intervals", "value": 0}], [], ["fleet-line.data"])
def fleet_detail(pid):
    return post("fleet-detail.children", {"id": "fleet-detail", "property": "children"},
                [{"id": "fleet-line", "property": "data", "value": pid}, {"id": "events-refresh", "property": "data", "value": None},
                 {"id": "fleet-detail-sig", "property": "data", "value": None}, {"id": "screen", "property": "data", "value": "fleet"},
                 {"id": "registry-refresh", "property": "data", "value": None}, {"id": "src-result", "property": "data", "value": None}],
                [{"id": "current-user", "property": "value", "value": None}], ["fleet-line.data"])
def home():
    return post("..home-summary.children...home-metrics.children..",
                [{"id": "home-summary", "property": "children"}, {"id": "home-metrics", "property": "children"}],
                [{"id": "screen", "property": "data", "value": "home"}, {"id": "events-refresh", "property": "data", "value": None},
                 {"id": "registry-refresh", "property": "data", "value": None}, {"id": "tick", "property": "n_intervals", "value": 1},
                 {"id": "home-search", "property": "value", "value": None}, {"id": "home-filter", "property": "value", "value": "all"}], [], ["tick.n_intervals"])
steel = fleet.line_bundle(REG, MODELS, DATA, "steel"); tep2 = fleet.line_bundle(REG, MODELS, DATA, "tep-2")
res = {}
def go(name, fn, *a):
    dt, code, data = fn(*a); res[name] = (round(dt, 1), code, data); print(f"[http] {name}: {dt:.1f}s status {code}", flush=True)
mode = sys.argv[1] if __name__ == "__main__" else None
if mode == "enter":
    ths = [threading.Thread(target=go, args=("run_view(steel)", run_view, steel)),
           threading.Thread(target=go, args=("fleet_metrics(all lines)", fleet_metrics, "steel")),
           threading.Thread(target=go, args=("fleet_detail(steel summary)", fleet_detail, "steel"))]
    for t in ths: t.start()
    for t in ths: t.join()
    rk = json.loads(res["run_view(steel)"][2])["response"]["run-key"]["data"]
    go("run_view(steel) again within 5 min", run_view, steel, rk)
    go("run_view(tep-2) (B)", run_view, tep2, rk)
    rk2 = json.loads(res["run_view(tep-2) (B)"][2])["response"]["run-key"]["data"]
    go("run_view(steel) back to A (A-B-A)", run_view, steel, rk2)
elif mode == "home":
    go("home refresh (10 lines)", home)
