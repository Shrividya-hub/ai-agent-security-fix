"""The SafeDesk web server. It runs only on this computer (127.0.0.1) and uses only the standard library.

Protections, because a web page on any other site in your browser could try to
reach a server on 127.0.0.1:

- the Host header must be exactly 127.0.0.1:<port> (stops DNS rebinding)
- a request with an Origin header from anywhere else is refused
- every POST needs the secret token that was made when this server started and
  is handed only to the page it serves
- POST bodies must be small JSON
- the page may load nothing from outside (Content-Security-Policy)
"""

from __future__ import annotations

import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .desk import Desk

HOST = "127.0.0.1"
MAX_BODY = 20_000  # bytes
STATIC_DIR = Path(__file__).parent / "static"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'none'; object-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "SafeDesk"

    def log_message(self, format, *args):  # keep the terminal quiet
        pass

    # --- helpers ---

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: dict) -> None:
        self._send(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")

    def _origin_is_ours(self) -> bool:
        return self.headers.get("Host") == f"{HOST}:{self.server.server_port}"

    # --- GET: the page and the current state ---

    def do_GET(self):
        if not self._origin_is_ours():
            return self._json(403, {"error": "Wrong host."})
        if self.path in STATIC:
            name, content_type = STATIC[self.path]
            file = STATIC_DIR / name
            if not file.exists():
                return self._json(404, {"error": "Not found."})
            text = file.read_text(encoding="utf-8").replace("{{TOKEN}}", self.server.token)
            return self._send(200, text.encode("utf-8"), content_type)
        if self.path == "/api/state":
            return self._json(200, self.server.desk.state())
        self._json(404, {"error": "Not found."})

    # --- POST: chat, approve, reject ---

    def do_POST(self):
        try:
            self._post()
        except Exception:  # never show an error trace; nothing was done
            self._json(500, {"error": "Something went wrong. Nothing was done."})

    def _post(self):
        if not self._origin_is_ours():
            return self._json(403, {"error": "Wrong host."})
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{HOST}:{self.server.server_port}":
            return self._json(403, {"error": "Requests from other sites are refused."})
        sent = (self.headers.get("X-SafeDesk-Token") or "").encode("utf-8")
        if not secrets.compare_digest(sent, self.server.token.encode("utf-8")):
            return self._json(403, {"error": "Missing or wrong token."})
        if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            return self._json(415, {"error": "Send JSON."})
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._json(400, {"error": "Missing Content-Length."})
        if length < 0 or length > MAX_BODY:
            return self._json(413, {"error": "That request is too big."})
        try:
            data = json.loads(self.rfile.read(length))
        except ValueError:
            return self._json(400, {"error": "That was not JSON."})
        if not isinstance(data, dict):
            return self._json(400, {"error": "Send a JSON object."})

        desk = self.server.desk
        try:
            if self.path == "/api/chat":
                desk.chat(data.get("message"), data.get("customer_id"))
            elif self.path in ("/api/approve", "/api/reject"):
                card_id = data.get("card")
                if not isinstance(card_id, str):
                    return self._json(400, {"error": "Say which card."})
                (desk.approve if self.path == "/api/approve" else desk.reject)(card_id)
            else:
                return self._json(404, {"error": "Not found."})
        except KeyError:
            return self._json(404, {"error": "No such card."})
        except ValueError as problem:
            return self._json(400, {"error": str(problem)})
        self._json(200, desk.state())


def make_server(desk: Desk | None = None, port: int = 8765) -> ThreadingHTTPServer:
    """A server for this computer only. port=0 picks any free port."""
    server = ThreadingHTTPServer((HOST, port), Handler)
    server.desk = desk or Desk()
    server.token = secrets.token_urlsafe(32)  # new every run, never written anywhere
    return server
