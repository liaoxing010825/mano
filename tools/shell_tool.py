"""shell tool — general-purpose command line (blocklist + cwd jail + truncation).

The cwd is fixed to data/, so the model uses relative paths to reach wind/,
memory/, output/, etc. Per-tool usage strategy (prefer grep/head over cat) lives
in this tool's description, not in the system prompt — following Claude Code's
split where each tool carries its own guidance.

Security: Phase 1 minimal sandbox (blocklist + cwd). Production needs
chroot/namespace isolation.
"""
import os
import shlex
import subprocess

from config import (
    DATA_DIR, MAX_OUTPUT_CHARS, SHELL_CAT_GUARD_BYTES, SHELL_EXECUTABLE,
    SHELL_TIMEOUT,
)
from tools.registry import register_tool

BLOCKED_COMMANDS = [
    "rm -rf", "dd ", "mkfs", "> /dev", "chmod 777", "shutdown", "reboot",
]
# Number of leading lines kept when output is truncated.
_TRUNCATE_KEEP_LINES = 80
# Shell metacharacters whose presence means the command already narrows/redirects
# the output (pipe, redirect, chaining) — the cat guard stays out of the way then.
_PIPE_OR_REDIRECT = ("|", ">", "<", ";", "&", "$(", "`")


def _cat_guard(command: str) -> str | None:
    """Return guidance text if `command` is a bare `cat` of an oversized file.

    Mirrors Claude Code's Read tool: when a read would overflow the output limit,
    hand back targeted-read templates instead of a truncated dump, so the model
    learns the next step rather than flooding its context. Returns None when the
    command should run normally (not a bare cat, file small/missing, or already
    piped/redirected to narrow the output).
    """
    stripped = command.strip()
    if not stripped.startswith("cat"):
        return None
    if any(tok in stripped for tok in _PIPE_OR_REDIRECT):
        return None  # already narrowing (cat f | grep ...), let it run

    try:
        tokens = shlex.split(stripped)
    except ValueError:
        return None
    if not tokens or tokens[0] != "cat":
        return None

    # File operands = non-flag tokens after `cat`.
    files = [t for t in tokens[1:] if not t.startswith("-")]
    for f in files:
        path = f if os.path.isabs(f) else os.path.join(DATA_DIR, f)
        if os.path.isfile(path) and os.path.getsize(path) > SHELL_CAT_GUARD_BYTES:
            size = os.path.getsize(path)
            return (
                f"Error: '{f}' is large ({size} bytes) — reading it whole would "
                f"overflow the output limit ({SHELL_CAT_GUARD_BYTES} chars) and "
                f"flood the context. Read it in a targeted way instead, e.g.:\n"
                f"  wc -l {f}                 # how many lines\n"
                f"  head -n 20 {f}            # first rows\n"
                f"  grep -n 'KEYWORD' {f}     # find specific content\n"
                f"  sed -n '10,30p' {f}       # a line range"
            )
    return None



@register_tool(
    name="shell",
    summary="Run a shell command to read, search, and process local files.",
    description=(
        "Execute a shell command. The working directory is ALREADY data/, so use "
        "paths RELATIVE TO data/ — e.g. wind/market/600519_SH_daily.csv, NOT "
        "data/wind/market/600519_SH_daily.csv. Do not prefix paths with `data/` "
        "(that points at a non-existent data/data/) and do not `cd` elsewhere.\n"
        "For reading files efficiently, prefer targeted commands over dumping whole "
        "files: use `ls` to inspect directories, `wc -l` to gauge size, `grep` to "
        "find keywords (ratings, target prices, metrics), and `head`/`tail` to read "
        "fragments. Avoid `cat` on large files.\n"
        "You can also run `python3 -c` for computation, write files, etc. Output "
        "over 4000 characters is truncated, so narrow the range with grep/head/tail."
    ),
    parameters={
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The shell command to execute.",
            },
        },
        "required": ["command"],
    },
)
def tool_shell(args: dict) -> str:
    command = args.get("command", "")
    if not command.strip():
        return "Error: empty command"

    for blocked in BLOCKED_COMMANDS:
        if blocked in command:
            return f"Error: command blocked by safety policy (contains '{blocked}')"

    guidance = _cat_guard(command)
    if guidance is not None:
        return guidance

    try:
        # Route through bash on every platform (the model emits bash reliably;
        # see config.SHELL_EXECUTABLE). We invoke bash explicitly as
        # [bash, -c, command] (shell=False) so a bash path containing spaces
        # (e.g. C:\Program Files\Git\...) is handled correctly. Falls back to the
        # OS default shell only if no bash was found.
        if SHELL_EXECUTABLE:
            argv = [SHELL_EXECUTABLE, "-c", command]
            result = subprocess.run(
                argv, capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=SHELL_TIMEOUT, cwd=DATA_DIR,
            )
        else:
            result = subprocess.run(
                command, shell=True, capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=SHELL_TIMEOUT, cwd=DATA_DIR,
            )
    except subprocess.TimeoutExpired:
        return f"Error: command timed out ({SHELL_TIMEOUT}s)"
    except Exception as e:  # noqa: BLE001 - never let an exception break the loop
        return f"Error: {e}"

    output = result.stdout or ""
    if result.stderr:
        output += f"\n[stderr]: {result.stderr}"
    if not output.strip():
        return "(no output)"

    if len(output) > MAX_OUTPUT_CHARS:
        lines = output.split("\n")
        truncated = "\n".join(lines[:_TRUNCATE_KEEP_LINES])
        truncated += (
            f"\n\n[... output truncated: {len(lines)} lines / {len(output)} chars total. "
            f"Narrow the range with head/tail/grep]"
        )
        return truncated

    return output
