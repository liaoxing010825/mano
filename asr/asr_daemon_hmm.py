"""ASR daemon (hmm backend) — Qwen3-ASR-0.6B precompiled .hmm on the Houmo M50.

The hmm-backend sibling of asr_daemon.py (funasr/Mano-ASR). Same HTTP contract
(port 8799, /health, /prewarm, POST /transcribe -> {"text": ...}) so server.py,
the web frontend, and the idle-exit lifecycle are all unchanged — only which
daemon gets spawned differs (config.ASR_MODE: "hmm" picks this one).

Inference runs on the compute stick (device 0) via tcim_lite, sharing the device
with the 35B daemon (verified coexistent). Unlike the funasr path this costs
device DDR (~1.5G), not host RAM. Loading is fast (~1s), so cold start is cheap.

Run with the Python312 runtime (tcim_lite + torch + qwen_asr + librosa), NOT the
agent's torch venv:
  C:\\...\\Python312\\python.exe asr/asr_daemon_hmm.py

Env:
  ASR_MODEL_DIR      hmm dir (encode/prefill/decode.hmm + hmquant/quant_embedding.pt)
  ASR_PROCESSOR_DIR  Qwen3-ASR-0.6B processor dir (tokenizer + config)
  ASR_PORT           listen port (default 8799)
  ASR_LANG           default language (default 中文)
  ASR_IDLE_TIMEOUT   self-exit after N idle seconds (default 300; 0 disables)

API:
  GET  /health      -> {"status":"ok","model":"qwen3-asr-0.6b","backend":"hmm"}
  GET  /prewarm     -> {"status":"ready"} (model already loaded at import)
  POST /transcribe  -> body = raw audio bytes (webm/wav/mp3/m4a/...),
                       returns {"text": ...}. Optional ?ext=webm&lang=中文
"""
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Model + processor dirs: env (set by server.py from config) takes priority; the
# fallback resolves the sibling service-35b repo so the daemon also runs standalone.
_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE_ASR = os.path.join(
    os.path.dirname(os.path.dirname(_HERE)), "service-35b", "models", "asr"
)
MODEL_DIR = os.environ.get(
    "ASR_MODEL_DIR",
    os.path.join(_SERVICE_ASR, "xh2_qwen3_asr_0.6b", "qwen3_asr_0.6b_1chip_2cores"),
)
PROCESSOR_DIR = os.environ.get(
    "ASR_PROCESSOR_DIR", os.path.join(_SERVICE_ASR, "Qwen3-ASR-0.6B")
)
PORT = int(os.environ.get("ASR_PORT", "8799"))
DEFAULT_LANG = os.environ.get("ASR_LANG", "中文")
IDLE_TIMEOUT = int(os.environ.get("ASR_IDLE_TIMEOUT", "300"))  # self-exit after N idle s (0=off)

# Last-request timestamp (monotonic) for the idle watchdog.
_last_req = time.monotonic()

print(f"[asr-hmm] loading {MODEL_DIR} on device 0 ...", flush=True)
_t0 = time.perf_counter()
from asr_engine_hmm import AsrEngine  # noqa: E402

_engine = AsrEngine(MODEL_DIR, PROCESSOR_DIR)
print(f"[asr-hmm] model ready in {time.perf_counter()-_t0:.1f}s", flush=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _touch(self):
        """Mark activity so the idle watchdog keeps the daemon alive."""
        global _last_req
        _last_req = time.monotonic()

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/health"):
            self._touch()
            self._json({"status": "ok", "model": "qwen3-asr-0.6b", "backend": "hmm"})
        elif self.path.startswith("/prewarm"):
            # Loading already happened at import, so a reachable daemon is warm.
            self._touch()
            self._json({"status": "ready"})
        else:
            self._json({"error": "not found"}, status=404)

    def do_POST(self):
        if not self.path.startswith("/transcribe"):
            self._json({"error": "not found"}, status=404)
            return
        self._touch()
        try:
            length = int(self.headers.get("Content-Length", "0"))
            audio = self.rfile.read(length)
        except (ValueError, OSError) as e:
            self._json({"error": f"bad body: {e}"}, status=400)
            return
        if not audio:
            self._json({"error": "empty audio"}, status=400)
            return
        # suffix from query (?ext=webm) or default webm (browser MediaRecorder)
        suffix = ".webm"
        lang = DEFAULT_LANG
        if "?" in self.path:
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            suffix = "." + (q.get("ext", ["webm"])[0]).lstrip(".")
            lang = q.get("lang", [DEFAULT_LANG])[0]

        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(audio)
            path = f.name
        try:
            t = time.perf_counter()
            text = _engine.transcribe(path, lang=lang)
            elapsed = round(time.perf_counter() - t, 2)
            print(f"[asr-hmm] elapsed={elapsed}s text={text[:40]!r}", flush=True)
            self._json({"text": text, "elapsed": elapsed})
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, status=500)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass


def _idle_watchdog():
    """Exit after IDLE_TIMEOUT seconds without a request, releasing device DDR
    back to the 35B / vision models. The server respawns on demand."""
    if IDLE_TIMEOUT <= 0:
        return
    while True:
        time.sleep(min(30, IDLE_TIMEOUT))
        idle = time.monotonic() - _last_req
        if idle > IDLE_TIMEOUT:
            print(f"[asr-hmm] idle {idle:.0f}s > {IDLE_TIMEOUT}s — exiting", flush=True)
            os._exit(0)  # hard exit: release device memory; no state to flush


def main():
    if IDLE_TIMEOUT > 0:
        threading.Thread(target=_idle_watchdog, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"[asr-hmm] serving on http://127.0.0.1:{PORT}  idle_timeout={IDLE_TIMEOUT}s", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[asr-hmm] shutting down", flush=True)
        srv.shutdown()


if __name__ == "__main__":
    main()
