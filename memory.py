"""Long-term memory — global, on-device-minimal (see research/2026-06-12-memory-design.md).

mano-alto is a single-user financial assistant, so memory is GLOBAL (one file,
not per-project) and lives under the user dir (~/.mano-alto/memory/), NOT in the
repo — so each machine keeps its own and it survives checkouts (same convention
as skills/ and sessions/).

This module owns the `user` memory file plus the first-run "bootstrap" flag the
web UI uses to decide whether to show the onboarding screen. The whole point is
to stay SMALL: the memory is injected verbatim into the system prompt, which on
the on-device 35B directly costs prefill latency — so we cap it hard.
"""
import os

_MEM_DIR = os.environ.get(
    "MANO_ALTO_MEMORY",
    os.path.join(os.path.expanduser("~"), ".mano-alto", "memory"),
)
USER_FILE = os.path.join(_MEM_DIR, "user.md")
# Presence of this flag file = onboarding has been completed (or skipped). Its
# absence is what makes the web UI show the first-run screen exactly once.
_BOOTSTRAP_FLAG = os.path.join(_MEM_DIR, ".bootstrapped")

# Hard budget. Memory is concatenated into the system prompt, so every char is
# prefill cost on-device. Keep it tiny; truncate (with a note) past the cap.
USER_MAX_CHARS = 1200
USER_MAX_LINES = 30


def _ensure_dir() -> None:
    os.makedirs(_MEM_DIR, exist_ok=True)


def is_bootstrapped() -> bool:
    """True once onboarding has been completed or explicitly skipped."""
    return os.path.isfile(_BOOTSTRAP_FLAG)


def mark_bootstrapped() -> None:
    """Record that onboarding ran, so the first-run screen never shows again."""
    _ensure_dir()
    with open(_BOOTSTRAP_FLAG, "w", encoding="utf-8") as f:
        f.write("1\n")


def read_user() -> str:
    """Return the user memory markdown (empty string if none yet)."""
    try:
        with open(USER_FILE, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _clip(text: str) -> str:
    """Enforce the budget: cap lines then chars, appending a one-line note if cut.
    Memory that overflows the prompt slows the on-device model — better to drop
    the tail than to bloat every turn."""
    lines = text.splitlines()
    cut = False
    if len(lines) > USER_MAX_LINES:
        lines = lines[:USER_MAX_LINES]
        cut = True
    out = "\n".join(lines)
    if len(out) > USER_MAX_CHARS:
        out = out[:USER_MAX_CHARS].rsplit("\n", 1)[0]
        cut = True
    if cut:
        out += "\n> (memory truncated — keep it short)"
    return out


def build_user_memory(answers: dict) -> str:
    """Render the onboarding answers into the user.md markdown body.

    `answers` keys are free-form; we render known ones in a stable order and fall
    back to listing any extras. Each becomes one short bullet so the whole block
    stays within budget. Empty values are skipped.
    """
    # Known fields (label, key) in display order. Add fields here + in the UI.
    fields = [
        ("用户", "about_user"),     # who the user is (role, focus, expertise)
        ("助手", "about_assistant"),  # how the user wants the assistant to behave
        ("偏好", "preferences"),     # output/style preferences
    ]
    seen = {k for _, k in fields}
    lines = ["# user", ""]
    for label, key in fields:
        val = (answers.get(key) or "").strip()
        if val:
            lines.append(f"- {label}：{val}")
    for k, v in answers.items():
        v = (str(v) or "").strip()
        if k not in seen and v:
            lines.append(f"- {k}：{v}")
    return "\n".join(lines) + "\n"


def write_user(markdown: str) -> None:
    """Persist user.md (budget-clipped) and mark onboarding done."""
    _ensure_dir()
    with open(USER_FILE, "w", encoding="utf-8") as f:
        f.write(_clip(markdown))
    mark_bootstrapped()


def save_onboarding(answers: dict | None) -> None:
    """Onboarding submit: write user.md from answers (or just mark done on skip)."""
    if answers and any((str(v) or "").strip() for v in answers.values()):
        write_user(build_user_memory(answers))
    else:
        mark_bootstrapped()   # skipped — no memory, but don't ask again


def memory_block() -> str:
    """The budget-clipped user memory for system-prompt injection (or empty)."""
    body = read_user().strip()
    return _clip(body) if body else ""
