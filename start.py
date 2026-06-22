#!/usr/bin/env python3
"""Start orchestrator for the on-device mano-alto agent.

Brings up the whole running system in order and gates on health:

    35B model daemon (:8000)  ->  web server (:8800)  ->  ASR daemon (:8799)

Counterpart to install.sh (which provisions deps); this one *runs* things. The
companion start.cmd is a double-clickable wrapper that just invokes this under
Python 3.12.

Design notes:
- Everything runs in the BACKGROUND with no extra console windows. The two
  long-lived daemons (35B, web) are spawned with CREATE_NO_WINDOW and their
  stdout/stderr are appended to log files (service-35b/daemon.run.log and
  webserver.log). The ASR daemon is spawned by the web server itself (DEVNULL,
  already windowless) via its /api/voice/prewarm endpoint -- we never spawn the
  ASR script directly, because only server.py knows the python/model-dir/ffmpeg
  wiring (config.ASR_*).
- On this M50 box the defaults are backend=stick + ASR_MODE=hmm, and the hmm ASR
  is kept RESIDENT (never idle-exits) by setting ASR_IDLE_TIMEOUT=0 before the
  web server is spawned: config.py reads it from the env, server.py forwards it
  to the spawned ASR daemon, and the daemon disables its idle watchdog when the
  timeout is <= 0. In mano mode we leave the timeout alone so the funasr daemon
  keeps its cold-start + 5-min idle-exit behavior unchanged.
- All env/CLI knobs use os.environ.setdefault so an explicit environment wins.
- Re-running is safe: each layer already self-guards (the 35B daemon refuses a
  second instance, server.py has _ensure_port_free, prewarm no-ops if ASR is
  already healthy), and we additionally probe each port first and skip the spawn.

Usage:
    python start.py                 # full stick bring-up + open browser
    python start.py --no-asr        # skip voice
    python start.py --no-35b        # dev box without the stick (web only)
    python start.py --asr-mode mano # use the CPU funasr ASR instead of hmm
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser

# ---- paths ----------------------------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
SERVICE_35B_DIR = os.path.join(REPO_ROOT, "service-35b")
LOG_35B = os.path.join(SERVICE_35B_DIR, "daemon.run.log")
LOG_WEB = os.path.join(SCRIPT_DIR, "webserver.log")

# ---- endpoints ------------------------------------------------------------
# Web port honors PORT (server.py reads the same env), so the launcher and the
# server agree even if the user overrides it.
WEB_PORT = int(os.environ.get("PORT", "8800"))
ASR_PORT = int(os.environ.get("ASR_PORT", "8799"))
URL_35B = "http://127.0.0.1:8000/health"
URL_WEB = f"http://127.0.0.1:{WEB_PORT}/"
URL_WEB_PREWARM = f"http://127.0.0.1:{WEB_PORT}/api/voice/prewarm"
URL_ASR = f"http://127.0.0.1:{ASR_PORT}/health"

# CREATE_NO_WINDOW is Windows-only; degrade to 0 elsewhere so this stays runnable
# on a dev mac for everything except the (Windows-only) stick daemon.
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Houmo M50 driver runtime location. The 35B daemon needs this on PATH to load
# the .hmm via the HAL backend. Same value start-daemon.cmd hardcodes.
HOUMO_DRV_LIB = r"C:\Program Files (x86)\houmo-drv-xh2_v1.3.0\hal\lib"


# ---- helpers --------------------------------------------------------------
def _probe(url: str, timeout: float = 2.0) -> bool:
    """True if the URL answers any HTTP response (used for fast 'already up'
    checks before spawning)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True  # a 404 still means something is listening
    except Exception:  # noqa: BLE001
        return False


def wait_health(url: str, timeout: float, label: str, json_ok: bool = True) -> bool:
    """Poll url until it is healthy or timeout elapses.

    json_ok=True  -> prefer a JSON body with {"status":"ok"} but accept any 2xx.
    json_ok=False -> any HTTP response counts as up (the web root returns HTML,
                     not a JSON health doc).
    Prints a periodic progress line so a slow cold load looks alive, not hung.
    """
    deadline = time.monotonic() + timeout
    last_note = 0.0
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as r:
                if not json_ok:
                    return True
                try:
                    body = json.loads(r.read().decode("utf-8", "replace"))
                    if body.get("status") == "ok":
                        return True
                except (ValueError, UnicodeError):
                    pass
                return True  # responded 2xx without a parseable status -> up
        except urllib.error.HTTPError:
            if not json_ok:
                return True
            # fallthrough: keep waiting for a healthy status
        except Exception:  # noqa: BLE001
            pass
        now = time.monotonic()
        if now - last_note >= 3.0:
            waited = int(timeout - (deadline - now))
            print(f"    ... waiting for {label} ({waited}s/{int(timeout)}s)", flush=True)
            last_note = now
        time.sleep(1.0)
    return False


def _spawn_background(cmd: list[str], *, cwd: str, env: dict, log_path: str) -> subprocess.Popen:
    """Spawn a long-lived daemon with no console window, appending its combined
    stdout/stderr to log_path."""
    log = open(log_path, "ab")  # noqa: SIM115 -- handed to the child; lives with it
    log.write(f"\n===== launched {time.strftime('%Y-%m-%d %H:%M:%S')} : {' '.join(cmd)} =====\n".encode())
    log.flush()
    return subprocess.Popen(
        cmd, cwd=cwd, env=env,
        stdout=log, stderr=subprocess.STDOUT,
        creationflags=CREATE_NO_WINDOW,
    )


# ---- steps ----------------------------------------------------------------
def setup_env(args: argparse.Namespace) -> str:
    """Resolve and apply the launcher's env defaults. Returns the effective
    ASR mode. setdefault everywhere so an explicit environment wins."""
    os.environ.setdefault("AGENT_BACKEND", args.backend)
    os.environ.setdefault("ASR_MODE", args.asr_mode)
    asr_mode = os.environ["ASR_MODE"].lower()
    # hmm ASR lives in device DDR alongside the 35B and should stay resident:
    # disabling the idle watchdog avoids re-paying the ~20s cold load per use.
    # mano (CPU funasr) keeps its default cold-start + 5-min idle-exit.
    if asr_mode == "hmm":
        os.environ.setdefault("ASR_IDLE_TIMEOUT", "0")
    print(f"env: backend={os.environ['AGENT_BACKEND']} "
          f"ASR_MODE={asr_mode} "
          f"ASR_IDLE_TIMEOUT={os.environ.get('ASR_IDLE_TIMEOUT', '(default)')}", flush=True)
    return asr_mode


def _env_35b() -> dict:
    """Env for the 35B daemon child: the driver/runtime vars start-daemon.cmd
    sets, applied only to the child so they don't leak into web/ASR/this process."""
    env = dict(os.environ)
    env["TCIM_BACKEND"] = "Xh2HalBackend"
    env["HDPL_PLATFORM"] = "ASIC"
    env["HOUMO_TARGET"] = "xh2"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = ""
    env["PATH"] = HOUMO_DRV_LIB + os.pathsep + env.get("PATH", "")
    return env


def start_35b(args: argparse.Namespace) -> bool:
    """Spawn the 35B daemon (windowless) and gate on :8000/health. Returns True
    if healthy; aborts the whole launch on timeout (no point starting the web)."""
    if _probe(URL_35B):
        print("[ok] 35B already up on :8000", flush=True)
        return True
    print("[..] starting 35B daemon (-> daemon.run.log) ...", flush=True)
    _spawn_background(
        [sys.executable, "-u", "-m", "server.app"],
        cwd=SERVICE_35B_DIR, env=_env_35b(), log_path=LOG_35B,
    )
    if wait_health(URL_35B, args.timeout_35b, "35B :8000"):
        print("[ok] 35B healthy on :8000", flush=True)
        return True
    print(
        "\n[FAIL] 35B daemon did not become healthy within "
        f"{args.timeout_35b}s ({URL_35B}).\n"
        "  Likely causes:\n"
        "   - the M50 stick is not plugged in / not detected\n"
        "   - the Houmo driver (houmo-drv-xh2_v1.3.0) is missing\n"
        "   - the model is still loading (raise --timeout-35b and retry)\n"
        f"  See the log: {LOG_35B}\n"
        "  Not starting the web server.", flush=True)
    return False


def start_web(args: argparse.Namespace) -> tuple[bool, bool]:
    """Spawn the web server (windowless) and gate on :WEB_PORT.

    Returns (up, spawned). `spawned` is True only when WE started it: a server
    left running from a previous session does NOT inherit this launcher's env
    (ASR_MODE / ASR_IDLE_TIMEOUT), so the ASR step must not over-claim 'resident'
    in that case. When we do spawn it, the env (backend, ASR_MODE,
    ASR_IDLE_TIMEOUT) is inherited by the server and forwarded to the ASR daemon
    it spawns."""
    if _probe(URL_WEB):
        print(f"[ok] web already up on :{WEB_PORT} (pre-existing; launcher env not applied)", flush=True)
        return True, False
    print(f"[..] starting web server (-> webserver.log) ...", flush=True)
    cmd = [sys.executable, "-u", "server.py", "--backend", os.environ["AGENT_BACKEND"]]
    if args.restart:
        cmd.append("--restart")
    if args.wind:
        cmd += ["--wind", args.wind]
    if args.quant:
        cmd += ["--quant", args.quant]
    _spawn_background(cmd, cwd=SCRIPT_DIR, env=os.environ.copy(), log_path=LOG_WEB)
    if wait_health(URL_WEB, args.timeout_web, f"web :{WEB_PORT}", json_ok=False):
        print(f"[ok] web healthy on :{WEB_PORT} (backend={os.environ['AGENT_BACKEND']})", flush=True)
        return True, True
    print(f"\n[FAIL] web server did not come up within {args.timeout_web}s "
          f"({URL_WEB}). See {LOG_WEB}.", flush=True)
    return False, True


def start_asr(args: argparse.Namespace, asr_mode: str, web_spawned: bool) -> str:
    """Ask the web server to spawn the ASR daemon (via /api/voice/prewarm), then
    gate on :ASR_PORT/health. Returns 'ready' / 'starting' / 'skipped'. Never
    aborts the launch -- text chat works without voice.

    The 'resident' claim is only truthful when this launcher spawned the web
    server (so our ASR_IDLE_TIMEOUT=0 reached it); a pre-existing server uses its
    own config."""
    if _probe(URL_ASR):
        print(f"[ok] ASR already up on :{ASR_PORT}", flush=True)
        return "ready"
    print(f"[..] prewarming ASR daemon ({asr_mode}) ...", flush=True)
    try:
        req = urllib.request.Request(URL_WEB_PREWARM, data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=10.0) as r:
            json.loads(r.read().decode("utf-8", "replace"))  # drain; status logged below
    except Exception as e:  # noqa: BLE001
        print(f"[warn] prewarm request failed: {e} (voice may be unavailable)", flush=True)
        return "starting"
    if wait_health(URL_ASR, args.timeout_asr, f"ASR :{ASR_PORT}"):
        resident = web_spawned and os.environ.get("ASR_IDLE_TIMEOUT") == "0"
        print(f"[ok] ASR healthy on :{ASR_PORT}"
              + (" (resident, idle disabled)" if resident else ""), flush=True)
        return "ready"
    print(f"[warn] ASR not ready within {args.timeout_asr}s; it may still be "
          f"loading. Text chat works; voice will retry on first use. See {LOG_WEB}.",
          flush=True)
    return "starting"


def summary(s35b: str, sweb: str, sasr: str, asr_mode: str, browser: str) -> None:
    print("\n" + "=" * 56, flush=True)
    print("  mano-alto is up", flush=True)
    print(f"   35B   :8000   {s35b}", flush=True)
    print(f"   web   :{WEB_PORT}   {sweb}", flush=True)
    print(f"   ASR   :{ASR_PORT}   {sasr} (mode={asr_mode})", flush=True)
    print(f"   browser       {browser}", flush=True)
    print(f"\n  Open:  {URL_WEB}", flush=True)
    print(f"  Logs:  tail -f {LOG_35B}", flush=True)
    print(f"         tail -f {LOG_WEB}", flush=True)
    print("\n  To stop: shut the daemons down gracefully (do NOT force-kill the\n"
          "  35B/ASR processes -- abrupt teardown of the Houmo driver can trigger\n"
          "  a delayed driver-cleanup BSOD; see start-chatbot.cmd).", flush=True)
    print("=" * 56, flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Start the mano-alto on-device agent (daemons + web).")
    ap.add_argument("--backend", choices=["cloud", "stick"], default="stick",
                    help="agent model backend (default: stick)")
    ap.add_argument("--asr-mode", choices=["hmm", "mano"], default="hmm",
                    help="ASR backend: hmm=on-stick qwen3-asr (resident), mano=CPU funasr (default: hmm)")
    ap.add_argument("--no-35b", action="store_true", help="do not start/gate the 35B daemon")
    ap.add_argument("--no-asr", action="store_true", help="do not start/gate the ASR daemon")
    ap.add_argument("--no-browser", action="store_true", help="do not open the browser")
    ap.add_argument("--restart", action="store_true", help="forward --restart to server.py (replace stale :8800)")
    ap.add_argument("--wind", choices=["mock", "real"], default=None, help="forward to server.py")
    ap.add_argument("--quant", choices=["mock", "kronos"], default=None, help="forward to server.py")
    ap.add_argument("--timeout-35b", type=float, default=90.0, help="seconds to wait for :8000 (default 90)")
    ap.add_argument("--timeout-web", type=float, default=30.0, help="seconds to wait for :8800 (default 30)")
    ap.add_argument("--timeout-asr", type=float, default=60.0, help="seconds to wait for :8799 (default 60)")
    args = ap.parse_args()

    asr_mode = setup_env(args)

    s35b = "skipped"
    if not args.no_35b:
        if not start_35b(args):
            return 1
        s35b = "up"

    web_up, web_spawned = start_web(args)
    if not web_up:
        return 1
    sweb = "up"

    sasr = "skipped"
    if not args.no_asr:
        sasr = start_asr(args, asr_mode, web_spawned)

    browser = "suppressed"
    if not args.no_browser:
        try:
            webbrowser.open(URL_WEB)
            browser = "opened"
        except Exception:  # noqa: BLE001
            browser = "failed (open manually)"

    summary(s35b, sweb, sasr, asr_mode, browser)
    return 0


if __name__ == "__main__":
    sys.exit(main())
