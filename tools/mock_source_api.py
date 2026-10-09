"""本機模擬 API（測試與示範用；監控設計批次 7）——**不是正式服務**，也不代表真實 PI／DCS API 的規格。

真實 API 的規格要等 IT 回覆（使用者裁決 Q-M4：寬表或長表、認證方式、品質旗標、時間格式與分頁限流、金鑰放 header）。
第一版只支援「寬表＋Basic／Bearer」：每筆回傳一個時間點、各參數各一欄。本服務照這個最小契約回資料，讓測試與示範
不需要連到工廠網路：

- 依查詢參數 ``start``／``end``（ISO UTC 或 epoch 秒）回傳時間落在範圍內的資料（預設兩端都包含，用來測「跨段不重複」）。
- 可要求 Bearer 金鑰、Basic 帳密，或網址參數裡的金鑰（測試「放在 params 的金鑰會出現在網址」的遮蔽）。
- 可指定前幾次回某個 HTTP 狀態（503、401…）、每次回應前先等幾秒（測逾時）、在回應內容裡回顯收到的認證與網址
  （測「所有存檔文字都不得出現金鑰」）。

命令列（示範用）：``python -m tools.mock_source_api --csv 資料.csv --zone Asia/Taipei --port 8765 --token-env MOCK_TOKEN``
（金鑰從環境變數讀，不寫在命令列）。只聽 127.0.0.1。
"""
from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pandas as pd


class MockSourceApi:
    """``records``＝每筆一個 dict（寬表）；``time_key`` 欄的時間沒寫時差時依 ``zone`` 解讀（只用來挑範圍，原樣回傳）。

    ``response``：``json``（``{"data": {"items": [...]}}``）或 ``csv``。``statuses``＝前幾次請求依序回的 HTTP 狀態
    （用完後正常回應）。``hang_s``＝每次回應前先等幾秒。``echo``＝在回應裡回顯收到的 Authorization 與查詢字串。
    ``records`` 可以在服務執行中被改（往後加資料＝模擬資料一直長大）。``calls``＝收到的每個請求（路徑、參數、標頭）。"""

    def __init__(self, records: list[dict], *, time_key: str = "time", zone: str = "Asia/Taipei",
                 path: str = "/api/history", start_param: str = "start", end_param: str = "end",
                 time_format: str = "iso_utc", response: str = "json", token: str | None = None,
                 basic: tuple[str, str] | None = None, key_param: tuple[str, str] | None = None,
                 statuses: list[int] | None = None, hang_s: float = 0.0, echo: bool = False, inclusive: bool = True):
        self.records = records
        self.time_key, self.zone, self.path = time_key, zone, path
        self.start_param, self.end_param, self.time_format = start_param, end_param, time_format
        self.response, self.token, self.basic, self.key_param = response, token, basic, key_param
        self.statuses = list(statuses or [])
        self.hang_s, self.echo, self.inclusive = float(hang_s), bool(echo), bool(inclusive)
        self.calls: list[dict] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # ---------- 服務
    def start(self, port: int = 0) -> str:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802（http.server 的命名）
                owner._handle(self)

            def log_message(self, *args):  # 不印到測試輸出
                return

        class Server(ThreadingHTTPServer):
            def handle_error(self, request, client_address):  # 用戶端逾時先斷線：測逾時時是預期的，不印堆疊
                return

        self._server = Server(("127.0.0.1", int(port)), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.base_url

    @property
    def base_url(self) -> str:
        assert self._server is not None
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    @property
    def url(self) -> str:
        return self.base_url + self.path

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def __enter__(self) -> "MockSourceApi":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    # ---------- 處理一個請求
    def _parse_time(self, text: str) -> pd.Timestamp:
        if self.time_format == "epoch_s":
            return pd.Timestamp(int(float(text)), unit="s", tz="UTC")
        t = pd.Timestamp(text)
        return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")

    def _utc(self, value: Any) -> pd.Timestamp:
        t = pd.Timestamp(value)
        return t.tz_localize(self.zone).tz_convert("UTC") if t.tzinfo is None else t.tz_convert("UTC")

    def _send(self, h: BaseHTTPRequestHandler, status: int, body: bytes, ctype: str) -> None:
        h.send_response(status)
        h.send_header("Content-Type", ctype)
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)

    def _handle(self, h: BaseHTTPRequestHandler) -> None:
        parts = urlsplit(h.path)
        query = {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
        auth = h.headers.get("Authorization")
        self.calls.append({"path": parts.path, "query": dict(query), "authorization": auth, "at": time.time()})
        if self.hang_s:
            time.sleep(self.hang_s)
        echo = {"echo": {"authorization": auth, "query": parts.query}} if self.echo else {}
        if self.statuses:
            status = self.statuses.pop(0)
            self._send(h, status, json.dumps({"error": f"模擬錯誤 {status}", **echo}).encode(), "application/json")
            return
        if parts.path != self.path:
            self._send(h, 404, b'{"error": "not found"}', "application/json")
            return
        ok = True
        if self.token is not None and auth != f"Bearer {self.token}":
            ok = False
        if self.basic is not None:
            want = "Basic " + base64.b64encode(f"{self.basic[0]}:{self.basic[1]}".encode()).decode()
            ok = ok and auth == want
        if self.key_param is not None and query.get(self.key_param[0]) != self.key_param[1]:
            ok = False
        if not ok:
            self._send(h, 401, json.dumps({"error": "unauthorized", **echo}).encode(), "application/json")
            return
        try:
            lo, hi = self._parse_time(query[self.start_param]), self._parse_time(query[self.end_param])
        except (KeyError, ValueError):
            self._send(h, 400, json.dumps({"error": "bad time", **echo}).encode(), "application/json")
            return
        out = []
        for rec in list(self.records):
            t = self._utc(rec[self.time_key])
            if (lo <= t if self.inclusive else lo < t) and t <= hi:
                out.append(rec)
        if self.response == "csv":
            buf = io.StringIO()
            keys = list(out[0]) if out else [self.time_key]
            w = csv.writer(buf, lineterminator="\n")
            w.writerow(keys)
            for rec in out:
                w.writerow(["" if rec.get(k) is None else rec.get(k) for k in keys])
            self._send(h, 200, buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8")
            return
        self._send(h, 200, json.dumps({"data": {"items": out}, **echo}, ensure_ascii=False).encode("utf-8"),
                   "application/json")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="本機模擬 API（測試與示範用，不是正式服務）")
    ap.add_argument("--csv", required=True, help="寬表 CSV（第一列是欄名）")
    ap.add_argument("--time-col", default="time")
    ap.add_argument("--zone", default="Asia/Taipei", help="時間沒寫時差時的時區")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token-env", help="要求 Bearer 金鑰：金鑰放在這個環境變數（不寫在命令列）")
    args = ap.parse_args(argv)
    with open(args.csv, encoding="utf-8-sig", newline="") as f:
        records = list(csv.DictReader(f))
    token = os.environ.get(args.token_env) if args.token_env else None
    if args.token_env and not token:
        print(f"環境變數 {args.token_env} 沒有設定。")
        return 2
    api = MockSourceApi(records, time_key=args.time_col, zone=args.zone, token=token)
    api.start(args.port)
    print(f"模擬 API：{api.url}（Ctrl+C 結束）")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        api.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
