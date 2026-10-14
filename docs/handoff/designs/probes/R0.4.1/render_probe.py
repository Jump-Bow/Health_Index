"""R0.4.1 現況探針：用 HEAD 複本的 workbench.overview 與 fleet.line_cards，以假資料畫出每一種主狀態，
起一個只給本探針用的 Dash（port 8451），供瀏覽器截圖並轉灰階。不 import demo_app、不建工作區。"""
import os, sys, pathlib
sys.stdout.reconfigure(encoding="utf-8")
SP = pathlib.Path(__file__).resolve().parent
os.environ["HEALTH_INDEX_DATA_DIR"] = str(SP / "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = str(SP / "models")
assert pathlib.Path(os.environ["HEALTH_INDEX_DATA_DIR"]).resolve().is_relative_to(SP)
assert pathlib.Path(os.environ["HEALTH_INDEX_MODELS_DIR"]).resolve().is_relative_to(SP)
sys.path[:0] = [str(SP / "repo" / "src"), str(SP / "repo")]
import health_index, frontend
from frontend import workbench as wb, fleet
assert pathlib.Path(health_index.__file__).resolve().is_relative_to(SP / "repo"), health_index.__file__
assert pathlib.Path(wb.__file__).resolve().is_relative_to(SP / "repo"), wb.__file__
print("health_index:", health_index.__file__); print("workbench:", wb.__file__)
from dash import Dash, html

def asset(pid, name, status, **kw):
    a = {"process_id": pid, "display_name": name, "dataset": "tep", "area": "示範區", "status": status,
         "health": None, "version": None, "active_incidents": 0, "active_open": 0, "pending": False}
    a.update(kw)
    return a
assets = [
    asset("p1", "1號 需要確認", "alarm", health=0.21, version=3, active_incidents=1, active_open=1, active_severity="critical"),
    asset("p2", "2號 未觸發告警", "healthy", health=0.93, version=2),
    asset("p3", "3號 未觸發告警＋待確認", "healthy", health=0.71, version=2, pending=True),
    asset("p4", "4號 無法判斷", "data_unavailable", unavailable_reason="資料源讀不到"),
    asset("p5", "5號 過期", "stale", unavailable_reason="過期：自動監控已超過 15 分鐘沒有更新這條線"),
    asset("p6", "6號 待建模", "placeholder"),
    asset("p7", "7號 停機門檻需設定", "data_unavailable", stop_gap_conflict=True),
]
data = {"assets": assets, "n_alarm": 1, "storage": None, "monitor": None, "policy_error": None,
        "stop_gap_minutes": 30, "n_line_stop_gap": 0}
ov = {"assets": assets, "plant_status": "alarm", "n_monitored": 3, "n_alarm": 1, "n_placeholder": 1}
app = Dash(__name__, assets_folder=str(SP / "repo" / "frontend" / "assets"))
app.layout = html.Div([html.H3("首頁狀態欄（wb.overview）"), wb.overview(data, summary=False),
                       html.H3("產線卡（fleet.line_cards）"), *fleet.line_cards(ov),
                       html.H3("產線頁分頁列（wb.line_tabs）"),
                       *[wb.line_tabs(a["process_id"], a["display_name"], a["status"], 0, "trend", pending=a["pending"]) for a in assets[:6]]],
                      className="pg-main", style={"marginLeft": "0"})
print("PID", os.getpid(), flush=True)
app.run(host="127.0.0.1", port=8451, debug=False)
