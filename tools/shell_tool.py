"""shell tool — general-purpose command line (blocklist + cwd jail + truncation).

The cwd is fixed to data/, so the model uses relative paths to reach wind/,
memory/, output/, etc. Per-tool usage strategy (prefer grep/head over cat) lives
in this tool's description, not in the system prompt — following Claude Code's
split where each tool carries its own guidance.

Commands run in their OWN process group (POSIX) / process group (Windows) so a
timeout kills the WHOLE tree, not just the bash we spawned. Without this, bash's
children (e.g. mano-cua's GUI-automation subprocesses, or `sleep 30 &`) survive
the timeout as orphans. Mirrors Claude Code's tree-kill on timeout.

Security: Phase 1 minimal sandbox (blocklist + cwd). Production needs
chroot/namespace isolation.
"""
import os
import shlex
import signal
import subprocess

from config import (
    DATA_DIR, MAX_OUTPUT_CHARS, SHELL_CAT_GUARD_BYTES, SHELL_EXECUTABLE,
    SHELL_MAX_TIMEOUT, SHELL_TIMEOUT,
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



_IS_WINDOWS = os.name == "nt"


def _run_in_process_group(argv: list, timeout: int):
    """Run argv in its own process group; on timeout, kill the WHOLE group.

    Python's subprocess.run(timeout=) only kills the direct child (bash), leaving
    grandchildren orphaned. We put the child in a fresh process group and, on
    timeout, signal the whole group so no descendant survives.

    Returns a CompletedProcess-like object with .stdout/.stderr/.returncode.
    Raises subprocess.TimeoutExpired (after the group is killed) on timeout.
    """
    popen_kwargs = dict(
        cwd=DATA_DIR, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    if _IS_WINDOWS:
        # New process group so we can send CTRL_BREAK / TerminateProcess to all.
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        # New session => new process group led by the child; killpg hits the tree.
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(argv, **popen_kwargs)
    try:
        out, err = proc.communicate(timeout=timeout)
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        # Drain whatever the (now-dead) pipes have so fds close cleanly.
        try:
            proc.communicate(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        raise


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the process group led by proc (best effort, then SIGKILL)."""
    if _IS_WINDOWS:
        # taskkill /T kills the whole tree; /F forces. No POSIX signals on Win.
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()
        return
    try:
        pgid = os.getpgid(proc.pid)
    except ProcessLookupError:
        return
    try:
        os.killpg(pgid, signal.SIGTERM)
        try:
            proc.wait(timeout=3)          # grace period for clean shutdown
            return
        except subprocess.TimeoutExpired:
            pass
        os.killpg(pgid, signal.SIGKILL)   # force the stragglers
    except ProcessLookupError:
        pass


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
        "over 4000 characters is truncated, so narrow the range with grep/head/tail.\n"
        f"Commands time out after {SHELL_TIMEOUT}s by default. For a long-running "
        f"command (GUI automation, a real data fetch, heavy processing), pass a "
        f"larger `timeout` (seconds, up to {SHELL_MAX_TIMEOUT})."
    ),
    parameters={
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The shell command to execute.",
            },
            "timeout": {
                "type": "integer",
                "description": f"Optional timeout in seconds (default {SHELL_TIMEOUT}, "
                               f"max {SHELL_MAX_TIMEOUT}). Raise it for long-running "
                               f"commands so they aren't cut off.",
            },
        },
        "required": ["command"],
    },
)
def tool_shell(args: dict) -> str:
    command = args.get("command", "")
    if not command.strip():
        return "Error: empty command"

    # Clamp the requested timeout into [1, SHELL_MAX_TIMEOUT]; default if absent.
    timeout = args.get("timeout")
    try:
        timeout = int(timeout) if timeout else SHELL_TIMEOUT
    except (TypeError, ValueError):
        timeout = SHELL_TIMEOUT
    timeout = max(1, min(timeout, SHELL_MAX_TIMEOUT))

    for blocked in BLOCKED_COMMANDS:
        if blocked in command:
            return f"Error: command blocked by safety policy (contains '{blocked}')"

    guidance = _cat_guard(command)
    if guidance is not None:
        return guidance

    # A bash interpreter is required — our commands and SKILL.md are bash dialect.
    # If none was found, say so clearly instead of running them through cmd.exe
    # (where every POSIX command silently fails). See config._find_bash.
    if not SHELL_EXECUTABLE:
        return (
            "Error: no bash interpreter found. This agent runs commands through "
            "bash on every platform. On Windows, install Git for Windows "
            "(provides bash.exe) or set AGENT_SHELL to a bash path; on macOS/Linux "
            "ensure bash is installed and on PATH."
        )

    try:
        # Route through bash on every platform (the model emits bash reliably;
        # see config.SHELL_EXECUTABLE). [bash, -c, command] handles a bash path
        # with spaces (C:\Program Files\Git\...). The command runs in its own
        # process group so a timeout kills the whole tree, not just bash.
        result = _run_in_process_group([SHELL_EXECUTABLE, "-c", command], timeout)
    except subprocess.TimeoutExpired:
        return (f"Error: command timed out after {timeout}s (process tree killed). "
                f"If it needs longer, retry with a larger `timeout` (up to {SHELL_MAX_TIMEOUT}).")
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
