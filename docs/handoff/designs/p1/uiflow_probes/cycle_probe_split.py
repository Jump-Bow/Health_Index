"""對照探針：把網址同步拆成兩個 callback（url→狀態、狀態→url），看 debug=True 時 dash-renderer 是否報 Circular Dependencies。"""
from dash import Dash, dcc, html, Input, Output, State, ctx, no_update
from urllib.parse import parse_qs, urlencode

app = Dash(__name__)
app.layout = html.Div([
    dcc.Location(id="url", refresh=False),
    dcc.Store(id="screen", data="home"),
    dcc.Store(id="line"),
    html.Button("go line A", id="go-a"), html.Button("home", id="go-home"),
    html.Div(id="show"),
])


@app.callback(Output("screen", "data", allow_duplicate=True), Output("line", "data", allow_duplicate=True),
              Input("go-a", "n_clicks"), Input("go-home", "n_clicks"), prevent_initial_call=True)
def nav(a, h):
    return {"go-a": ("line", "A"), "go-home": ("home", None)}[ctx.triggered_id]


@app.callback(Output("url", "search"), Input("screen", "data"), Input("line", "data"), State("url", "search"))
def to_url(screen, line, search):
    s = "" if screen == "home" else "?" + urlencode({"line": line})
    return s if s != (search or "") else no_update


@app.callback(Output("screen", "data", allow_duplicate=True), Output("line", "data", allow_duplicate=True),
              Input("url", "search"), prevent_initial_call="initial_duplicate")
def from_url(search):
    q = parse_qs((search or "").lstrip("?"))
    return ("line", q["line"][0]) if "line" in q else ("home", None)


@app.callback(Output("show", "children"), Input("screen", "data"), Input("line", "data"))
def show(screen, line):
    return f"screen={screen} line={line}"


if __name__ == "__main__":
    app.run(debug=True, port=8772, use_reloader=False)
