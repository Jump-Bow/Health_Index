"""探針（不 import repo）：同一個 callback 同時 Input/Output url.search 與 screen（screen 另有 allow_duplicate 寫入者），
debug=True 時 dash-renderer 會不會報 Circular Dependencies；以及 pushState / 上一頁是否回到上一個 screen。"""
from dash import Dash, dcc, html, Input, Output, State, ctx, no_update
from urllib.parse import parse_qs, urlencode

app = Dash(__name__)
app.layout = html.Div([
    dcc.Location(id="url", refresh=False),
    dcc.Store(id="screen", data="home"),
    dcc.Store(id="line"),
    html.Button("go line A", id="go-a"), html.Button("go line B", id="go-b"), html.Button("home", id="go-home"),
    html.Div(id="show"),
])

@app.callback(Output("screen", "data", allow_duplicate=True), Output("line", "data", allow_duplicate=True),
              Input("go-a", "n_clicks"), Input("go-b", "n_clicks"), Input("go-home", "n_clicks"), prevent_initial_call=True)
def nav(a, b, h):
    t = ctx.triggered_id
    return {"go-a": ("line", "A"), "go-b": ("line", "B"), "go-home": ("home", None)}[t]

def to_search(screen, line):
    return "" if screen == "home" else "?" + urlencode({"line": line})

@app.callback(Output("url", "search"), Output("screen", "data", allow_duplicate=True), Output("line", "data", allow_duplicate=True),
              Input("url", "search"), Input("screen", "data"), Input("line", "data"), prevent_initial_call="initial_duplicate")
def sync(search, screen, line):
    t = ctx.triggered_id
    if t in (None, "url"):
        q = parse_qs((search or "").lstrip("?"))
        if "line" in q:
            want = ("line", q["line"][0])
        else:
            want = ("home", None)
        if want == (screen, line):
            return no_update, no_update, no_update
        return no_update, *want
    s = to_search(screen, line)
    return (s if s != (search or "") else no_update), no_update, no_update

@app.callback(Output("show", "children"), Input("screen", "data"), Input("line", "data"))
def show(screen, line):
    return f"screen={screen} line={line}"

if __name__ == "__main__":
    import os
    app.run(debug=True, port=int(os.environ.get("PROBE_PORT", "8771")), use_reloader=False)
