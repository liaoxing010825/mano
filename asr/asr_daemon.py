"""ASR daemon — funasr speech-to-text, run by the torch venv.

The mano-alto main process has no torch/funasr, so (like the Kronos quant path)
ASR runs out-of-process: this daemon loads the Mano-ASR-0.8B model once and serves
transcription over HTTP. mano-alto's server forwards recorded audio here.

The daemon is NOT meant to be resident. mano-alto's server spawns it on demand
(first voice use / mic-button prewarm) and it self-exits after ASR_IDLE_TIMEOUT
seconds of no requests, so an unused voice feature costs 0 memory. It can still
be run standalone for debugging.

Run with the torch venv (NOT the agent's python):
  /Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python asr/asr_daemon.py

Env:
  ASR_MODEL_DIR     model directory (default: the local Mano-ASR-0.8B dir)
  ASR_PORT          listen port (default 8799)
  ASR_DEVICE        cpu / mps (default cpu — matches the Windows target)
  ASR_LLM_DTYPE     bf16 (default) / fp32 — see note below
  ASR_IDLE_TIMEOUT  self-exit after N idle seconds (default 300; 0 disables)

API:
  GET  /health      -> {"status":"ok","model":...}
  GET  /prewarm     -> {"status":"ready"} (just marks activity; loading already
                       happened at import, so a reachable daemon == warm)
  POST /transcribe  -> body = raw audio bytes (webm/wav/mp3/m4a/...),
                       returns {"text": ...}. Optional ?lang=中文
"""
import os
import sys
import tempfile
import threading
import time
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Model dir: env (set by server.py from config.ASR_MODEL_DIR) takes priority;
# the fallback resolves ../../models/Mano-ASR-0.8B-Instruct-1.0 relative to this
# file, so the daemon also works when launched standalone.
_HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.environ.get(
    "ASR_MODEL_DIR",
    os.path.join(os.path.dirname(os.path.dirname(_HERE)),
                 "models", "Mano-ASR-0.8B-Instruct-1.0"),
)
PORT = int(os.environ.get("ASR_PORT", "8799"))
DEVICE = os.environ.get("ASR_DEVICE", "cpu")
DEFAULT_LANG = os.environ.get("ASR_LANG", "中文")
IDLE_TIMEOUT = int(os.environ.get("ASR_IDLE_TIMEOUT", "300"))  # self-exit after N idle s (0=off)
# Last-request timestamp (monotonic) for the idle watchdog. Refreshed by every
# request; the watchdog exits the process once it goes stale.
_last_req = time.monotonic()
# Inference dtype for the Qwen3 LLM decoder. funasr's AutoModel path defaults to
# fp32 and upcasts the bf16 weights in-place on the first generate(), which more
# than doubles resident memory (~3G -> ~6G) and never releases it. Forcing bf16
# (the dtype the model was actually trained/stored in, per config.yaml) keeps the
# steady-state RSS at ~3G with no quality loss on real (sentence-length) audio.
# Override to "fp32" to fall back to full precision. NOTE: "fp16" is broken on
# this model (numeric overflow -> garbage output); do not use it.
ASR_LLM_DTYPE = os.environ.get("ASR_LLM_DTYPE", "bf16")

print(f"[asr] loading model {MODEL_DIR} on {DEVICE} ...", flush=True)
_t0 = time.perf_counter()
import torch  # noqa: E402

# Skip transformers' random weight init. funasr builds the Qwen3-0.6B decoder via
# AutoModelForCausalLM.from_config(), whose post_init() randomly initializes every
# parameter on CPU — ~20s for 0.6B on Windows CPU — and then funasr immediately
# overwrites all of it from model.pt. So the init is pure waste; no-op'ing it cuts
# cold start from ~30s to ~10s with zero effect on output (verified). (Mac was
# faster only because it dodged this path; this makes Windows match.)
from transformers import modeling_utils as _hf_mu  # noqa: E402
_hf_mu.PreTrainedModel._initialize_weights = lambda self, *a, **k: self

from funasr import AutoModel  # noqa: E402

_model = AutoModel(model=MODEL_DIR, trust_remote_code=False, device=DEVICE, disable_update=True)
print(f"[asr] model ready in {time.perf_counter()-_t0:.1f}s  llm_dtype={ASR_LLM_DTYPE}", flush=True)

# fp32 is funasr's default and needs no kwarg; bf16/fp16 are passed through.
_DTYPE_KW = {} if ASR_LLM_DTYPE == "fp32" else {"llm_dtype": ASR_LLM_DTYPE}


# ---- Financial hotwords ---------------------------------------------------
# Sourcing + injection formatting live in asr/hotwords.py (one file owns the
# whole seam, so official support can be hooked up without touching callers).
# NOTE: hotwords are NOT officially supported on this torch/funasr path (per the
# model author); they're a best-effort bias here, with closed-set post-correction
# the reliable path. See research/2026-06-09-asr-hotword-and-cross-model.md.
import hotwords as _hotwords  # noqa: E402

HOTWORDS = _hotwords.build_hotwords()
print(f"[asr] loaded {len(HOTWORDS)} hotwords (best-effort; see hotwords.py)", flush=True)


def _generate(paths, lang, hotwords=None):
    """One funasr generate() call, under inference_mode (no autograd graph) and
    at the configured llm dtype. hotwords (list) are formatted via
    hotwords.format_for_model() and injected into the decoder prompt to bias
    recognition toward domain terms."""
    kw = dict(_DTYPE_KW)
    if hotwords:
        kw["hotwords"] = _hotwords.format_for_model(hotwords)
    with torch.inference_mode():
        return _model.generate(input=paths, cache={}, batch_size=1,
                               language=lang, itn=True, **kw)


# Warm up once (first inference compiles/initializes; keeps the first real
# request fast).
try:
    _warm = os.path.join(MODEL_DIR, "example", "zh.mp3")
    if os.path.exists(_warm):
        _generate([_warm], DEFAULT_LANG)
        print("[asr] warmup done", flush=True)
except Exception as e:  # noqa: BLE001
    print(f"[asr] warmup skipped: {e}", flush=True)


def transcribe(audio_bytes: bytes, suffix: str, lang: str, use_hotwords: bool = True) -> tuple[str, dict]:
    """Transcribe and return (text, stats). stats holds funasr's speed numbers
    (rtf / forward / extract_feat / load_data), parsed from its progress output —
    funasr computes them but only prints them, it doesn't return them.

    use_hotwords toggles injecting the financial hotword list (for A/B testing)."""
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
            res = _generate([path], lang, hotwords=HOTWORDS if use_hotwords else None)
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
            self._json({"status": "ok", "model": os.path.basename(MODEL_DIR), "device": DEVICE})
        elif self.path.startswith("/prewarm"):
            # Loading already happened at import, so a reachable daemon is warm.
            # This endpoint exists so the server can spawn-and-touch without a
            # full transcription; just refresh the idle clock.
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
        use_hot = True
        if "?" in self.path:
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            suffix = "." + (q.get("ext", ["webm"])[0]).lstrip(".")
            lang = q.get("lang", [DEFAULT_LANG])[0]
            use_hot = (q.get("hot", ["1"])[0]) != "0"   # ?hot=0 to A/B without hotwords
        try:
            t = time.perf_counter()
            text, stats = transcribe(audio, suffix, lang, use_hotwords=use_hot)
            elapsed = round(time.perf_counter() - t, 2)
            # Log the speed numbers: rtf (real-time factor = forward / audio_time),
            # forward (model inference s), extract_feat (fbank s).
            rtf = stats.get("rtf")
            print(
                f"[asr] elapsed={elapsed}s rtf={rtf} hot={use_hot} "
                f"forward={stats.get('forward')}s text={text[:40]!r}",
                flush=True,
            )
            self._json({"text": text, "elapsed": elapsed, "stats": stats, "hotwords": use_hot})
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, status=500)


def _idle_watchdog():
    """Exit the process after IDLE_TIMEOUT seconds without a request, so an
    unused voice feature stops costing memory. The server respawns on demand."""
    if IDLE_TIMEOUT <= 0:
        return
    while True:
        time.sleep(min(30, IDLE_TIMEOUT))
        idle = time.monotonic() - _last_req
        if idle > IDLE_TIMEOUT:
            print(f"[asr] idle {idle:.0f}s > {IDLE_TIMEOUT}s — exiting", flush=True)
            os._exit(0)  # hard exit: release all memory; daemon has no state to flush


def main():
    if IDLE_TIMEOUT > 0:
        threading.Thread(target=_idle_watchdog, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"[asr] serving on http://127.0.0.1:{PORT}  idle_timeout={IDLE_TIMEOUT}s", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[asr] shutting down", flush=True)
        srv.shutdown()


if __name__ == "__main__":
    main()
