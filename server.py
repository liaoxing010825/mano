"""Web server for the multi-turn agent — zero external deps (stdlib only).

Serves a chat UI and streams the agent's work over Server-Sent Events (SSE).
Conversation state lives in memory, one Conversation per session_id, so the user
can ask follow-up questions that reference earlier results.

Run:
    python3 server.py                 # http://127.0.0.1:8800
    QUANT_MODE=kronos python3 server.py   # with real Kronos signals
    PORT=9000 python3 server.py

Routes:
    GET  /              -> web/index.html
    POST /api/chat      -> SSE stream of agent events for one user turn
                           body: {"session_id": str|null, "message": str}
"""
import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent import Conversation

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
PORT = int(os.environ.get("PORT", "8800"))

# session_id -> {"convo": Conversation, "lock": Lock}
_SESSIONS: dict[str, dict] = {}
_SESSIONS_LOCK = threading.Lock()


def _get_session(session_id: str | None) -> tuple[str, dict]:
    """Return (session_id, session). Creates a new session if id is missing/unknown."""
    with _SESSIONS_LOCK:
        if session_id and session_id in _SESSIONS:
            return session_id, _SESSIONS[session_id]
        new_id = uuid.uuid4().hex[:12]
        session = {"convo": Conversation(), "lock": threading.Lock()}
        _SESSIONS[new_id] = session
        return new_id, session


class Handler(BaseHTTPRequestHandler):
    # Quieter logging.
    def log_message(self, fmt, *args):
        pass

    def _send_headers(self, status: int, content_type: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            path = os.path.join(WEB_DIR, "index.html")
            try:
                with open(path, "rb") as f:
                    body = f.read()
            except FileNotFoundError:
                self._send_headers(404, "text/plain; charset=utf-8")
                self.wfile.write(b"web/index.html not found")
                return
            self._send_headers(200, "text/html; charset=utf-8")
            self.wfile.write(body)
        else:
            self._send_headers(404, "text/plain; charset=utf-8")
            self.wfile.write(b"not found")

    def do_POST(self):
        if self.path != "/api/chat":
            self._send_headers(404, "text/plain; charset=utf-8")
            self.wfile.write(b"not found")
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_headers(400, "text/plain; charset=utf-8")
            self.wfile.write(b"bad request")
            return

        message = (payload.get("message") or "").strip()
        session_id, session = _get_session(payload.get("session_id"))

        if not message:
            self._send_headers(400, "text/plain; charset=utf-8")
            self.wfile.write(b"empty message")
            return

        # SSE stream. Close the connection when done: with no Content-Length the
        # browser's fetch reader only sees `done` on connection close, so a
        # keep-alive connection would leave the client hanging.
        self.close_connection = True
        self._send_headers(200, "text/event-stream; charset=utf-8", {
            "Cache-Control": "no-cache",
            "Connection": "close",
            "X-Accel-Buffering": "no",
        })
        self._sse(json.dumps({"type": "session", "session_id": session_id}))

        # Serialize turns within a session (the model needs ordered history).
        with session["lock"]:
            try:
                for event in session["convo"].send(message):
                    self._sse(json.dumps(event, ensure_ascii=False))
            except Exception as e:  # noqa: BLE001
                self._sse(json.dumps({"type": "error", "text": str(e)}))
        self._sse("[DONE]")

    def _sse(self, data: str):
        """Write one SSE event; ignore client-disconnect errors."""
        try:
            self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Agent web UI on http://127.0.0.1:{PORT}  (QUANT_MODE={os.environ.get('QUANT_MODE', 'mock')})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down")
        server.shutdown()


if __name__ == "__main__":
    main()
