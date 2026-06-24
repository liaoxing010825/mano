"""Global configuration: API, paths, and agent guardrail thresholds.

Phase 1 (cloud validation) uses an OpenAI-compatible gateway. Migrating to the
on-device daemon in Phase 2 means changing BASE_URL only.
"""
import json
import os
import sys

# ========== local machine preferences (NOT in git) ==========
# Per-box overrides live in ~/.mano-alto/config.json so this machine can default
# to e.g. on-device + real data without touching the repo's committed defaults
# (which stay cloud/mock for Mac/cloud dev). Keys: backend / wind / quant.
#
# Single mechanism: resolve here at import time and write the values into
# os.environ, so every reader — this module's constants below AND the wind/kronos
# scripts the model runs as shell subprocesses (they inherit os.environ via
# tools/shell_tool.py) — sees one source of truth. Precedence:
#     CLI arg  >  ~/.mano-alto/config.json  >  hardcoded constant (cloud / mock)
# realized by only filling an env var that is NOT already set: a CLI arg (written
# to env by the entrypoint's main() before the values are consumed) therefore
# wins, and a missing/!invalid file leaves the constants as the final fallback.
MANO_HOME = os.environ.get(
    "MANO_HOME", os.path.join(os.path.expanduser("~"), ".mano-alto")
)
LOCAL_CONFIG_PATH = os.path.join(MANO_HOME, "config.json")


def _apply_local_config():
    try:
        with open(LOCAL_CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
    except (FileNotFoundError, ValueError, OSError):
        return
    for key, env in (("backend", "AGENT_BACKEND"),
                     ("wind", "WIND_MODE"),
                     ("quant", "QUANT_MODE")):
        val = cfg.get(key)
        if val is not None and env not in os.environ:
            os.environ[env] = str(val)


_apply_local_config()

# ========== model / API ==========
# The gateway uses an OpenAI-compatible interface with unified auth; the key is
# read from ANTHROPIC_API_KEY. Standard DASHSCOPE_API_KEY / OPENAI_API_KEY are
# accepted as fallbacks.
API_KEY = (
    os.environ.get("DASHSCOPE_API_KEY")
    or os.environ.get("ANTHROPIC_API_KEY")
    or os.environ.get("OPENAI_API_KEY")
    or ""
)

# Two backends, switchable at launch via --backend (or AGENT_BACKEND env):
#   cloud  : the cloud gateway (Phase 1, default) — qwen3.6-flash
#   stick  : the on-device Houmo M50 daemon (Phase 2) — local qwen3.6-35b-a3b
# Both speak the OpenAI-compatible API and do native tool calling, so only the
# endpoint + model name change. See research/run-on-stick.md.
BACKENDS = {
    "cloud": {
        "base_url": "https://llm-gateway.mlamp.cn/v1",
        "model": "qwen3.6-flash",
        "tool_call_mode": "native",
    },
    "stick": {
        "base_url": "http://127.0.0.1:8000/v1",
        "model": "qwen3.6-35b-a3b",
        "tool_call_mode": "native",
    },
}
DEFAULT_BACKEND = "cloud"

# Active backend; defaults to AGENT_BACKEND env or cloud. Explicit AGENT_BASE_URL
# / AGENT_MODEL / TOOL_CALL_MODE env vars still override the preset (escape hatch).
BACKEND = os.environ.get("AGENT_BACKEND", DEFAULT_BACKEND)
if BACKEND not in BACKENDS:
    BACKEND = DEFAULT_BACKEND
_preset = BACKENDS[BACKEND]

BASE_URL = os.environ.get("AGENT_BASE_URL") or _preset["base_url"]
MODEL = os.environ.get("AGENT_MODEL") or _preset["model"]
# Phase 2 hook: native = native tools param; prompt = schema injected into the
# system prompt + regex-parsed tool calls.
TOOL_CALL_MODE = os.environ.get("TOOL_CALL_MODE") or _preset["tool_call_mode"]

# LLM access exposed to SKILL SCRIPTS as an env contract (MANO_LLM_*). A skill that
# needs the model itself — e.g. a batch labeling skill that classifies thousands of
# docs — must NOT import agent.client (that would couple a user-level black-box to
# framework internals). Instead the framework publishes the CURRENT backend's
# OpenAI-compatible endpoint here; the skill script reads these env vars and builds
# its own OpenAI client (same loose-coupling pattern as wind/kronos reading
# WIND_MODE/QUANT_MODE). tools/shell_tool.py copies os.environ into the subprocess,
# so these propagate automatically. setdefault so a CLI/env override still wins.
os.environ.setdefault("MANO_LLM_URL", BASE_URL)
os.environ.setdefault("MANO_LLM_MODEL", MODEL)
os.environ.setdefault("MANO_LLM_KEY", API_KEY)


def resolve_backend(name: str | None) -> dict:
    """Resolve a backend preset by name, honoring env overrides.

    Returns {backend, base_url, model, tool_call_mode}. Used by the --backend
    CLI arg; the caller applies it via agent.set_backend(). Falls back to the
    default backend on an unknown name.
    """
    b = name or BACKEND
    if b not in BACKENDS:
        b = DEFAULT_BACKEND
    p = BACKENDS[b]
    return {
        "backend": b,
        "base_url": os.environ.get("AGENT_BASE_URL") or p["base_url"],
        "model": os.environ.get("AGENT_MODEL") or p["model"],
        "tool_call_mode": os.environ.get("TOOL_CALL_MODE") or p["tool_call_mode"],
    }


def apply_cli_overrides(*, wind: str | None = None, quant: str | None = None):
    """Apply --wind/--quant CLI args as the highest-precedence source.

    Writes them into os.environ (so the wind/kronos shell subprocesses inherit
    the choice) and syncs this module's mirror constants for the startup banner.
    A None arg leaves the already-resolved value (file or constant) untouched.
    Backend override is handled separately via agent.set_backend().
    """
    global WIND_MODE, QUANT_MODE
    if wind:
        os.environ["WIND_MODE"] = wind
        WIND_MODE = wind
    if quant:
        os.environ["QUANT_MODE"] = quant
        QUANT_MODE = quant


# ========== agent guardrails ==========
MAX_TURNS = 20                  # max tool-call turns
MAX_CONTEXT_TOKENS = 30000      # context token ceiling
COMPACT_THRESHOLD = 0.8         # compact at 80% of the ceiling
# Micro-compaction (first, cheap line of defense; mirrors Claude Code's
# microCompact): when over the water line, CLEAR the content of OLD tool results
# (keep the conversation + tool-call commands intact, keep the most recent
# MICRO_KEEP_RECENT_RESULTS results verbatim as the working set). Only if that
# isn't enough does the lossy full compact() run. The data the cleared results
# held is on disk and can be re-read with shell.
MICRO_KEEP_RECENT_RESULTS = 6   # tool results kept verbatim by micro-compaction
# A SINGLE user input larger than this (estimated tokens) is REJECTED at the door:
# the agent doesn't truncate it (that loses the dropped middle and produces wrong
# answers) and doesn't store it (that wedges the next turn). Instead it tells the
# user the input is too large and asks them to save it to a file and send the path,
# which the agent reads on demand with shell — the file-driven way. 10000 tokens is
# ~1/3 of the 30000 window, leaving ample room for the system prompt, the running
# conversation, and the answer; anything bigger belongs on disk, not in context.
MAX_SINGLE_INPUT_TOKENS = 10000
# Last resort when micro-compaction can't fit the budget because there are too MANY
# messages (not one big one). The agent first WARNS the user (over_limit) that
# continuing will drop older context; if the user sends anyway, it keeps the most
# recent messages whose token sum fills this fraction of MAX_CONTEXT_TOKENS (plus
# the system prompt + first user message as anchors) and drops the middle wholesale
# — no lossy one-line summary, just an honest, user-acknowledged cut. 0.2 keeps only
# the most recent ~20%: it drops far more than 0.5, but that is deliberate — the
# dropped data is on disk and re-readable with shell, and a smaller keep leaves much
# more headroom under the 0.8 water line so the next several turns don't re-trip the
# cut (each re-trip is a fresh full prefill on-device, ~20s at 12k). The recent tail
# the model actually needs is small; the bulk that pushed us over was old tool output.
OVER_LIMIT_KEEP_FRACTION = 0.2
MAX_OUTPUT_CHARS = 4000         # shell output truncation threshold (chars, hard cap)
# When output exceeds MAX_OUTPUT_CHARS we keep the HEAD and the TAIL (the tail
# often holds grep hits / the error / the final summary line) and drop the
# middle, mirroring Claude Code's head+tail truncation. These two budgets sum to
# MAX_OUTPUT_CHARS; the dropped middle is replaced by a one-line marker.
SHELL_TRUNCATE_HEAD_CHARS = 2500
SHELL_TRUNCATE_TAIL_CHARS = 1500
# A bare `cat` of a file larger than this returns guidance (targeted-read
# templates) instead of dumping/truncating it — mirrors Claude Code's Read tool,
# where hitting a limit teaches the model the next step rather than flooding the
# context. Tied to the output threshold: anything that would be truncated anyway
# is better read in a targeted way.
SHELL_CAT_GUARD_BYTES = MAX_OUTPUT_CHARS
# Shell command timeout (seconds). DEFAULT applies when the model passes no
# `timeout`; the model may request up to MAX for long jobs (GUI automation, real
# Wind fetches, heavy data work). Mirrors Claude Code's 120s default / 600s cap.
SHELL_TIMEOUT = int(os.environ.get("SHELL_TIMEOUT", "120"))       # default (s)
SHELL_MAX_TIMEOUT = int(os.environ.get("SHELL_MAX_TIMEOUT", "600"))  # ceiling (s)
MAX_REPEAT_CALLS = 3            # max identical consecutive tool calls
# Max consecutive replies truncated at the token cap (finish_reason="length")
# before the turn gives up. On truncation the agent drops the cut-off output and
# asks the model to redo it concisely; this bounds that retry so a model that
# keeps over-generating fails fast instead of looping.
MAX_TRUNCATION_RETRIES = 2

# The shell tool runs the model's commands through bash (Git for Windows'
# bash.exe). The model emits POSIX/bash commands far more reliably than
# PowerShell (measured on the on-device 35B: bash was idiomatic and complete;
# PowerShell silently dropped half of compound tasks). The tool description and
# every SKILL.md command are written in bash dialect (ls/grep/cat/uv run ...), so
# a bash interpreter is REQUIRED — there is no meaningful cmd.exe fallback (POSIX
# commands all fail in cmd). If none is found we raise a clear error rather than
# silently degrading. Windows-only capabilities that bash can't reach (e.g. the
# Windows Search index) are wrapped inside skill scripts that shell out to
# PowerShell internally, so the model still only ever emits bash.

# Common Git-for-Windows install locations to probe when bash is not on PATH.
# Covers default Program Files (64/32-bit), the per-user installer, and scoop.
_WINDOWS_BASH_CANDIDATES = (
    r"C:\Program Files\Git\bin\bash.exe",
    r"C:\Program Files\Git\usr\bin\bash.exe",
    r"C:\Program Files (x86)\Git\bin\bash.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Git\bin\bash.exe"),
    os.path.expandvars(r"%USERPROFILE%\scoop\apps\git\current\bin\bash.exe"),
)


def _find_bash():
    """Locate Git-for-Windows bash: PATH first (any install location), then the
    known install paths. Returns None if none found."""
    import shutil
    on_path = shutil.which("bash")
    if on_path:
        return on_path
    for cand in _WINDOWS_BASH_CANDIDATES:
        if cand and os.path.isfile(cand):
            return cand
    return None


# AGENT_SHELL lets a user pin an explicit bash path (e.g. a non-standard install
# or WSL bash). Empty -> auto-discover. May be None if no bash exists; the shell
# tool surfaces a clear setup error in that case (see shell_tool.py).
SHELL_EXECUTABLE = os.environ.get("AGENT_SHELL", "") or _find_bash()

# Real Python interpreter the shell tool exposes to model commands as both
# `python` and `python3`. On Windows, bare `python3` otherwise resolves to the
# Microsoft Store App-execution alias (an install stub that prints "Python was
# not found", not an interpreter); the shell tool prepends a shim dir aliasing
# both names to this. Defaults to the agent's own interpreter, guaranteed real.
# This is a faithful alias (python3 IS python here) — NOT a way to fake missing
# tools. Tools that are genuinely required (uv, the 35B model, ffmpeg) are
# installed by setup, not shimmed; a fake `uv` that skips dependency install
# would turn an honest "command not found" into a misleading downstream crash.
SHELL_PYTHON = os.environ.get("SHELL_PYTHON", sys.executable)

# Shim dir lives under the user home (like ~/.mano-alto/skills_enabled.json), NOT
# in data/: data/ is the model's shell cwd and gets cleaned/regenerated, so a
# shim there could be wiped by a model `rm` mid-session. User-level = outside the
# model's reach + shared across sessions. (MANO_HOME defined at top of file.)
SHELL_SHIM_DIR = os.path.join(MANO_HOME, "shims")

# User-editable JSON of shell permission rules (Claude-Code-style allow/ask/deny
# memory). Lives outside the repo for the same reason as SHELL_SHIM_DIR — the
# model's `rm` mid-session must not wipe its own permission grants. The file is
# created on first write; absence is treated as an empty rule list.
SHELL_PERMISSIONS_PATH = os.path.join(MANO_HOME, "shell_permissions.json")

# How long shell_tool waits for a user approval response before defaulting to
# deny. Web UI polls every 1s; CLI input() is blocking so this only matters when
# the user walks away from a web session mid-prompt.
SHELL_APPROVAL_TIMEOUT = int(os.environ.get("SHELL_APPROVAL_TIMEOUT", "300"))

# Headless approval policy. Empty ("") = interactive: an "ask" command blocks on
# a real user response (web/CLI). A non-empty value makes wait_for_decision()
# resolve IMMEDIATELY with that verdict instead of blocking — for benchmarks,
# scratch scripts, and any non-interactive driver that doesn't answer the
# approval_request event (they'd otherwise hang to SHELL_APPROVAL_TIMEOUT).
# Layer 1 hardcoded deny is unaffected: it returns an error in _prepare_command
# BEFORE the approval flow, so power/disk/block-device commands stay blocked
# regardless of this policy. Only Layer 2/3 "ask" verdicts are short-circuited.
# Valid values mirror the respond() contract: "allow_once" (run everything that
# isn't a Layer-1 deny — the common benchmark setting), "allow_remember", or
# "deny". Anything else is treated as "deny" (safe default).
SHELL_APPROVAL_POLICY = os.environ.get("SHELL_APPROVAL_POLICY", "")

# ========== paths ==========
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# The agent's WORKSPACE: its shell cwd and the default home for files it produces.
# Lives under ~/.mano-alto/ alongside sessions/ skills/ memory/ — OUT of the repo
# so the model's scratch/output never touches the checkout (no data/data/ or stray
# files polluting the source tree). Override with MANO_ALTO_WORKSPACE. On Windows
# this resolves to C:\Users\<you>\.mano-alto\workspace via expanduser/join.
# READS are NOT confined here — the agent reads any absolute path on the machine
# (single-user on-device tool); the workspace is only the WRITE / relative-path home.
WORKSPACE_DIR = os.environ.get(
    "MANO_ALTO_WORKSPACE", os.path.join(MANO_HOME, "workspace")
)
# Back-compat alias: ~20 code refs and the MANO_ALTO_DATA env contract (read by the
# wind/kronos/labeling skill scripts) still use the name "DATA_DIR" / "data". The
# symbol stays to avoid churn; the model-facing text (prompts / tool descriptions /
# SKILL.md) says "workspace", not "data". (See OPEN_QUESTIONS #17: rename pre-release.)
DATA_DIR = WORKSPACE_DIR
SHELL_CWD = WORKSPACE_DIR

# ========== wind skill (data source) ==========
# mock  = read pre-generated files under data/wind/ (zero deps; for orchestration
#         testing). real = call the live WindPy API (needs a logged-in Wind
#         terminal + the "修复 Python 接口" plugin fix). The wind fetch script
#         (skills/wind/scripts/fetch.py) reads WIND_MODE from env; this constant
#         mirrors it for the parent process (startup banner / reuse).
WIND_MODE = os.environ.get("WIND_MODE", "mock")

# ========== kronos skill (quant) ==========
# mock  = return fixed signals (zero deps; for testing agent orchestration).
# kronos = run the real Kronos model via a subprocess in a torch-enabled venv.
QUANT_MODE = os.environ.get("QUANT_MODE", "mock")

# Kronos runs in the agent's own Python (torch required — no separate venv on
# this box, where everything is CPU). The kronos skill
# (skills/kronos/scripts/predict.py) still shells out to KRONOS_PYTHON running
# _kronos_runner.py to isolate the heavy import. Weights live under
# KRONOS_DIR/_local_models and are fetched by skills/kronos/scripts/setup.py.
KRONOS_PYTHON = os.environ.get("KRONOS_PYTHON", sys.executable)
KRONOS_DIR = os.environ.get(
    "KRONOS_DIR", os.path.join(os.path.dirname(BASE_DIR), "Kronos")
)
KRONOS_TOKENIZER_DIR = os.environ.get(
    "KRONOS_TOKENIZER_DIR",
    os.path.join(KRONOS_DIR, "_local_models", "Kronos-Tokenizer-base"),
)
KRONOS_MODEL_DIR = os.environ.get(
    "KRONOS_MODEL_DIR", os.path.join(KRONOS_DIR, "_local_models", "Kronos-small")
)
KRONOS_DEVICE = os.environ.get("KRONOS_DEVICE", "cpu")   # cpu / cuda / mps
KRONOS_PRED_LEN = int(os.environ.get("KRONOS_PRED_LEN", "5"))   # forecast horizon (days)
KRONOS_RUNS = int(os.environ.get("KRONOS_RUNS", "3"))          # sampling runs for confidence
KRONOS_LOOKBACK_MAX = int(os.environ.get("KRONOS_LOOKBACK_MAX", "512"))
KRONOS_TIMEOUT = int(os.environ.get("KRONOS_TIMEOUT", "180"))  # subprocess timeout (s)

# ========== ASR (voice input) ==========
# Speech-to-text runs in a daemon (asr/asr_daemon.py) on the torch venv, since
# the agent process has no torch/funasr. The web server forwards recorded audio
# to it. The daemon is NOT resident: the server spawns it on demand (first voice
# use / mic-button prewarm) and the daemon self-exits after ASR_IDLE_TIMEOUT of
# no requests — so an unused voice feature costs 0 memory instead of ~3G.
ASR_DAEMON_URL = os.environ.get("ASR_DAEMON_URL", "http://127.0.0.1:8799")
ASR_PORT = int(os.environ.get("ASR_PORT", "8799"))       # daemon listen port (must match URL)
ASR_TIMEOUT = int(os.environ.get("ASR_TIMEOUT", "60"))   # transcribe forward timeout (s)

# Mano-ASR-0.8B model dir. Default: ../models/Mano-ASR-0.8B-Instruct-1.0 (sibling
# of this repo). server.py passes this to the daemon at spawn time.
ASR_MODEL_DIR = os.environ.get(
    "ASR_MODEL_DIR",
    os.path.join(os.path.dirname(BASE_DIR), "models", "Mano-ASR-0.8B-Instruct-1.0"),
)


def _find_ffmpeg_dir():
    """Locate ffmpeg's bin dir so the ASR daemon can decode webm/opus (browser
    MediaRecorder output). funasr/torchaudio need ffmpeg on PATH; a freshly
    spawned daemon may not inherit an updated PATH, so server.py prepends this
    dir explicitly. Honor ASR_FFMPEG_DIR, else PATH, else the winget install loc."""
    import glob
    import shutil
    env_dir = os.environ.get("ASR_FFMPEG_DIR")
    if env_dir and os.path.isfile(os.path.join(env_dir, "ffmpeg.exe")):
        return env_dir
    found = shutil.which("ffmpeg")
    if found:
        return os.path.dirname(found)
    # winget (Gyan.FFmpeg) default install location.
    pattern = os.path.join(
        os.path.expanduser("~"), "AppData", "Local", "Microsoft", "WinGet",
        "Packages", "Gyan.FFmpeg*", "ffmpeg-*-full_build", "bin", "ffmpeg.exe",
    )
    hits = glob.glob(pattern)
    return os.path.dirname(hits[0]) if hits else ""


ASR_FFMPEG_DIR = _find_ffmpeg_dir()

# Daemon lifecycle. The daemon loads in its own torch venv (reuse KRONOS_PYTHON).
ASR_PYTHON = os.environ.get("ASR_PYTHON", KRONOS_PYTHON)
ASR_AUTOSTART = os.environ.get("ASR_AUTOSTART", "1") == "1"   # server spawns daemon on demand
ASR_IDLE_TIMEOUT = int(os.environ.get("ASR_IDLE_TIMEOUT", "300"))  # self-exit after N idle s
ASR_READY_TIMEOUT = int(os.environ.get("ASR_READY_TIMEOUT", "40"))  # wait for cold load (s)

# ASR <-> vision device mutual exclusion. The 35B's visual encoder and the hmm
# ASR daemon both want scarce device DDR; on a 24GB stick they don't co-fit with
# the 35B. So while a turn sends an image to the model, the server stops the ASR
# daemon to free its ~1.5GB; the 35B frees the visual encoder right after encoding
# (engine.release_visual), so when this is True the ASR daemon is respawned once
# the vision turn ends. Set to 0 to leave ASR down after vision (until next manual
# prewarm) — e.g. if you'd rather not pay the ASR cold-load after every image.
ASR_RESTORE_AFTER_VISION = os.environ.get("ASR_RESTORE_AFTER_VISION", "1") == "1"

# ---- ASR backend selection -------------------------------------------------
# Two interchangeable backends behind the SAME daemon HTTP contract (8799 /health
# /prewarm /transcribe); only the spawned script + python + model differ:
#   mano = funasr / Mano-ASR-0.8B on CPU torch venv (~3G host RAM). Default — does
#          not require the compute stick, so it works on any dev machine.
#   hmm  = Qwen3-ASR-0.6B precompiled .hmm on the Houmo M50 (device DDR ~1.5G,
#          coexists with the 35B daemon). The on-device product path; set
#          ASR_MODE=hmm on stick machines.
ASR_MODE = os.environ.get("ASR_MODE", "mano").lower()   # "mano" | "hmm"

# hmm-backend paths. Cross-repo absolute defaults point at service-35b (where the
# downloaded model lives); override via env on other machines. Same hardcoded-path
# convention as the KRONOS_* settings above.
_SERVICE_35B_ASR = os.path.join(
    os.path.dirname(BASE_DIR), "service-35b", "models", "asr"
)
ASR_HMM_MODEL_DIR = os.environ.get(
    "ASR_HMM_MODEL_DIR",
    os.path.join(_SERVICE_35B_ASR, "xh2_qwen3_asr_0.6b", "qwen3_asr_0.6b_1chip_2cores"),
)
ASR_HMM_PROCESSOR_DIR = os.environ.get(
    "ASR_HMM_PROCESSOR_DIR", os.path.join(_SERVICE_35B_ASR, "Qwen3-ASR-0.6B")
)
# The hmm daemon needs tcim_lite + qwen_asr + librosa, which live in the agent's
# own Python (sys.executable on the stick machine), NOT the funasr torch venv.
ASR_HMM_PYTHON = os.environ.get("ASR_HMM_PYTHON", sys.executable)


