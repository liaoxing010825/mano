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

# Profile fields (markdown label, answer key) in display order. The single source
# of truth shared by build_user_memory (write) and read_answers (read-back for the
# profile editor). The web onboarding/profile UI uses the same keys.
PROFILE_FIELDS = [
    ("用户", "about_user"),          # who the user is (role, focus, expertise)
    ("偏好", "preferences"),         # user's output/style preferences
    ("助手身份", "assistant_identity"),  # the role/persona the user wants the agent to play
    ("助手风格", "about_assistant"),  # how the user wants the assistant to behave
]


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
    seen = {k for _, k in PROFILE_FIELDS}
    lines = ["# user", ""]
    for label, key in PROFILE_FIELDS:
        val = (answers.get(key) or "").strip()
        if val:
            lines.append(f"- {label}：{val}")
    for k, v in answers.items():
        v = (str(v) or "").strip()
        if k not in seen and v:
            lines.append(f"- {k}：{v}")
    return "\n".join(lines) + "\n"


def read_answers() -> dict:
    """Parse user.md back into the structured answers dict (for the profile editor).

    user.md is rendered by build_user_memory as `- <label>：<value>` lines, so we
    reverse that by mapping each known label back to its key. Robust to the two
    colon variants (full-width ：/ ASCII :). Returns {} when no memory exists yet.
    """
    label_to_key = {label: key for label, key in PROFILE_FIELDS}
    answers: dict = {}
    for raw in read_user().splitlines():
        line = raw.strip()
        if not line.startswith("- "):
            continue
        body = line[2:]
        # split on the first full-width or ASCII colon
        for sep in ("：", ":"):
            if sep in body:
                label, val = body.split(sep, 1)
                key = label_to_key.get(label.strip())
                if key:
                    answers[key] = val.strip()
                break
    return answers


def write_user(markdown: str) -> None:
    """Persist user.md (budget-clipped) and mark onboarding done."""
    _ensure_dir()
    with open(USER_FILE, "w", encoding="utf-8") as f:
        f.write(_clip(markdown))
    mark_bootstrapped()


def save_onboarding(answers: dict | None) -> None:
    """Onboarding/profile submit.

    `answers=None` (onboarding "skip") just marks done without touching memory.
    A provided dict is always written — so the profile editor can also CLEAR the
    memory by submitting empty fields (build_user_memory of an empty dict yields a
    minimal body, read_answers then returns {})."""
    if answers is None:
        mark_bootstrapped()   # skipped — no memory, but don't ask again
    else:
        write_user(build_user_memory(answers))


def memory_block() -> str:
    """The budget-clipped user memory for system-prompt injection (or empty)."""
    body = read_user().strip()
    return _clip(body) if body else ""
