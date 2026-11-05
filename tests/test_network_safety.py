"""AF7b 交付前小修（2026-11-06）WHY 測試（Rule 9）：圖的工具列不得有把資料送到外部雲端的按鈕。

WHY 總述：試點在限制網路裡跑，資料不得離開公司網路（試用指南第 0 章「資料不外流的原則」、C03 只連本機）。
Dash 送給瀏覽器的 plotly.js v4.0.0 在每張圖右上角的工具列預設放一顆「Share chart」（``showSendToCloud`` 預設開；
``dcc.Graph`` 說明寫的「預設 False」是舊的）：按下去、再確認，會開一個連到外部網站（預設 cloud.plotly.com）的視窗，
對方登入完成後就把整張圖的資料（化驗值、製程值）傳過去。所以共用的圖設定 ``workbench.GRAPH_CONFIG`` 要明確關掉
這類按鈕，``frontend/`` 每一個 ``dcc.Graph(...)`` 都要用它；新增的圖忘了加，這裡會紅。
"""
import ast
import textwrap
from pathlib import Path

from frontend import workbench as wb

_ROOT = Path(__file__).resolve().parents[1]
# 工具列「送到外部雲端」的開關；後者是 dcc.Graph 說明裡另一顆送到 Chart Studio 的按鈕（plotly.js v4.0.0 已不認得
# 這個鍵、會略過，寫了也無害）
_CLOUD_KEYS = ("showSendToCloud", "showEditInChartStudio")
# v4.0.0 的按鈕名是 sendChartToCloud（寫進 modeBarButtons 會不管開關直接加回）；sendDataToCloud 是它呼叫的上傳函式名，
# 同名字串一併擋
_CLOUD_BUTTONS = ("sendChartToCloud", "sendDataToCloud")


def _graph_calls(source: str) -> list:
    """原始碼裡每一個 ``Graph(...)`` 呼叫（``dcc.Graph(`` 與直接 import 的 ``Graph(`` 都算，包在別的元件裡也算）。"""
    calls = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            if name == "Graph":
                calls.append(node)
    return calls


def _is_shared(node) -> bool:
    return ((isinstance(node, ast.Attribute) and node.attr == "GRAPH_CONFIG")
            or (isinstance(node, ast.Name) and node.id == "GRAPH_CONFIG"))


def _graph_config_problems(source: str, rel: str) -> list[str]:
    """沒有用共用圖設定的每一個 ``Graph(...)``：沒有 ``config=``、自己另寫一組，或合併時把送到雲端的按鈕改回、加回。
    只認看得出安全的兩種寫法（直接用常數、``{**GRAPH_CONFIG, ...}`` 的字面合併）；其他寫法（例如 ``dict(...)``）
    掃描器看不出結果，一律報出。"""
    hits = []
    for node in _graph_calls(source):
        where = f"{rel}:{node.lineno}"
        config = next((k.value for k in node.keywords if k.arg == "config"), None)
        if config is None:
            hits.append(f"{where}: 沒有 config=")
        elif _is_shared(config):
            continue
        elif isinstance(config, ast.Dict) and any(k is None and _is_shared(v) for k, v in zip(config.keys, config.values)):
            back = [k.value for k in config.keys if isinstance(k, ast.Constant) and k.value in _CLOUD_KEYS]
            back += [n.value for n in ast.walk(config) if isinstance(n, ast.Constant) and n.value in _CLOUD_BUTTONS]
            if back:
                hits.append(f"{where}: 合併時又把送到雲端的按鈕改回或加回 {back}")
        else:
            hits.append(f"{where}: config 不是 GRAPH_CONFIG，也不是 {{**GRAPH_CONFIG, ...}} 的合併")
    return hits


def test_shared_graph_config_turns_off_the_send_to_cloud_buttons():
    """WHY：``showSendToCloud`` 在 plotly.js v4 預設是開的，只有明確寫 False，工具列才不會出現「Share chart」；
    ``dcc.Graph`` 說明裡另一顆送到 Chart Studio 的按鈕 ``showEditInChartStudio`` 一併明確關掉。要嚴格是 ``False``：
    plotly 照原值使用，寫成字串 "false" 等於開著。共用設定本身也不得用 ``modeBarButtons`` 指名把這顆按鈕加回。"""
    config = getattr(wb, "GRAPH_CONFIG", None)
    assert isinstance(config, dict), "workbench 沒有共用的圖設定 GRAPH_CONFIG"
    for key in _CLOUD_KEYS:
        assert config.get(key) is False, f"GRAPH_CONFIG[{key!r}] 必須是 False（現在是 {config.get(key)!r}）"
    assert not [b for b in _CLOUD_BUTTONS if b in repr(config)], config


def test_every_graph_in_frontend_uses_the_shared_config():
    """WHY：只要有一張圖沒用共用設定，那張圖的工具列就有「Share chart」，資料一按就可能離開公司網路。原本有別的設定
    （例如整條工具列藏起來）要寫成 ``{**wb.GRAPH_CONFIG, ...}``，而且不得在合併裡把那兩項改回、或用 ``modeBarButtons``
    把按鈕指名加回。也確認真的掃到了圖：路徑或辨識寫錯時，不能因為一張都沒掃到而空空通過。"""
    n_graphs, hits = 0, []
    for path in sorted((_ROOT / "frontend").rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        n_graphs += len(_graph_calls(source))
        hits += _graph_config_problems(source, path.relative_to(_ROOT).as_posix())
    assert n_graphs > 0, "frontend/ 裡一張 dcc.Graph 都沒掃到：掃描的路徑或辨識寫錯了"
    assert not hits, hits


def test_graph_config_scanner_catches_every_wrong_form():
    """WHY（Rule 9）：掃描器本身漏掉一種寫法，上一條就會在該紅的時候綠；所以刻意寫錯的每一種都要在對的那一行、
    以對的原因報出，寫對的（直接用、合併後只藏工具列、包在別的元件裡）不能報。"""
    source = textwrap.dedent("""
        a = dcc.Loading(dcc.Graph(id="timeline"))
        b = dcc.Graph(figure=f, config={"displaylogo": False})
        c = Graph(config={**wb.GRAPH_CONFIG, "showSendToCloud": True})
        d = dcc.Graph(config={**wb.GRAPH_CONFIG, "modeBarButtons": [["sendChartToCloud", "toImage"]]})
        e = dcc.Graph(config=dict(wb.GRAPH_CONFIG, showSendToCloud=True))
        ok1 = dcc.Graph(id="ok1", figure=f, responsive=True, config=wb.GRAPH_CONFIG)
        ok2 = dcc.Graph(figure=f, config={**wb.GRAPH_CONFIG, "displayModeBar": False})
        ok3 = html.Div([dcc.Loading(dcc.Graph(id="ok3", config=GRAPH_CONFIG))])
    """)
    found = {int(h.split(":")[1]): h for h in _graph_config_problems(source, "frontend/x.py")}
    assert sorted(found) == [2, 3, 4, 5, 6], found
    assert "沒有 config=" in found[2]
    assert "不是 GRAPH_CONFIG" in found[3] and "不是 GRAPH_CONFIG" in found[6]
    assert "showSendToCloud" in found[4] and "sendChartToCloud" in found[5]
    assert len(_graph_calls(source)) == 8
