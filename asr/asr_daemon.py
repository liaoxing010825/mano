"""ASR daemon — preloaded funasr speech-to-text, run by the torch venv.

The mano-alto main process has no torch/funasr, so (like the Kronos quant path)
ASR runs out-of-process: this daemon loads the Mano-ASR-0.8B model once and serves
transcription over HTTP. mano-alto's server forwards recorded audio here.

Run with the torch venv (NOT the agent's python):
  /Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python asr/asr_daemon.py

Env:
  ASR_MODEL_DIR  model directory (default: the local Mano-ASR-0.8B dir)
  ASR_PORT       listen port (default 8799)
  ASR_DEVICE     cpu / mps (default cpu — matches the Windows target)

API:
  GET  /health      -> {"status":"ok","model":...}
  POST /transcribe  -> body = raw audio bytes (webm/wav/mp3/m4a/...),
                       returns {"text": ...}. Optional ?lang=中文
"""
import os
import sys
import tempfile
import time
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL_DIR = os.environ.get(
    "ASR_MODEL_DIR",
    "/Users/mlamp/Documents/models/Mano-ASR-0.8B-Instruct-1.0",
)
PORT = int(os.environ.get("ASR_PORT", "8799"))
DEVICE = os.environ.get("ASR_DEVICE", "cpu")
DEFAULT_LANG = os.environ.get("ASR_LANG", "中文")

print(f"[asr] loading model {MODEL_DIR} on {DEVICE} ...", flush=True)
_t0 = time.perf_counter()
from funasr import AutoModel  # noqa: E402

_model = AutoModel(model=MODEL_DIR, trust_remote_code=False, device=DEVICE, disable_update=True)
print(f"[asr] model ready in {time.perf_counter()-_t0:.1f}s", flush=True)

# Warm up once (first inference compiles/initializes; keeps the first real
# request fast).
try:
    _warm = os.path.join(MODEL_DIR, "example", "zh.mp3")
    if os.path.exists(_warm):
        _model.generate(input=[_warm], cache={}, batch_size=1, language=DEFAULT_LANG, itn=True)
        print("[asr] warmup done", flush=True)
except Exception as e:  # noqa: BLE001
    print(f"[asr] warmup skipped: {e}", flush=True)


def transcribe(audio_bytes: bytes, suffix: str, lang: str) -> tuple[str, dict]:
    """Transcribe and return (text, stats). stats holds funasr's speed numbers
    (rtf / forward / extract_feat / load_data), parsed from its progress output —
    funasr computes them but only prints them, it doesn't return them."""
    import contextlib
    import io
    import re

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(audio_bytes)
        path = f.name
    try:
        # funasr writes "{'load_data': .., 'extract_feat': .., 'forward': ..,
        # 'rtf': ..}" to stderr (tqdm). Capture and parse it.
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            res = _model.generate(input=[path], cache={}, batch_size=1, language=lang, itn=True)
        text = (res[0]["text"] if res else "").strip()

        stats: dict = {}
        m = re.findall(r"'(load_data|extract_feat|forward|rtf)':\s*'?([\d.]+)'?", err.getvalue())
        for k, v in m:
            stats[k] = float(v)
        return text, stats
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/health"):
            self._json({"status": "ok", "model": os.path.basename(MODEL_DIR), "device": DEVICE})
        else:
            self._json({"error": "not found"}, status=404)

    def do_POST(self):
        if not self.path.startswith("/transcribe"):
            self._json({"error": "not found"}, status=404)
            return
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
        try:
            t = time.perf_counter()
            text, stats = transcribe(audio, suffix, lang)
            elapsed = round(time.perf_counter() - t, 2)
            # Log the speed numbers: rtf (real-time factor = forward / audio_time),
            # forward (model inference s), extract_feat (fbank s).
            rtf = stats.get("rtf")
            print(
                f"[asr] elapsed={elapsed}s rtf={rtf} forward={stats.get('forward')}s "
                f"extract_feat={stats.get('extract_feat')}s  text={text[:40]!r}",
                flush=True,
            )
            self._json({"text": text, "elapsed": elapsed, "stats": stats})
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, status=500)


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"[asr] serving on http://127.0.0.1:{PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[asr] shutting down", flush=True)
        srv.shutdown()


if __name__ == "__main__":
    main()
