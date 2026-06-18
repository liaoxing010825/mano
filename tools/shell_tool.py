"""shell tool — general-purpose command line (3-layer permissions + workspace cwd + truncation).

The cwd is the agent's WORKSPACE (~/.mano-alto/workspace, see config.WORKSPACE_DIR),
its scratch/output home. Relative paths resolve there; the agent reads the user's
files anywhere via absolute paths (reads are global on this single-user box). Tool
usage strategy (prefer grep/head over cat) lives in this tool's description, not
the system prompt — following Claude Code's split where each tool carries its own
guidance.

Commands run in their OWN process group (POSIX) / process group (Windows) so a
timeout kills the WHOLE tree, not just the bash we spawned. Without this, bash's
children (e.g. mano-cua's GUI-automation subprocesses, or `sleep 30 &`) survive
the timeout as orphans. Mirrors Claude Code's tree-kill on timeout.

Permissions: 3-layer evaluator in tools/shell_permissions.py. Layer 1 hardcoded
deny (system power, disk format, block-device writes); Layer 2 user-editable
JSON rules at ~/.mano-alto/shell_permissions.json; Layer 3 default ask rules
(any deletion, writes outside the workspace). Production still wants
chroot/namespace isolation — see CLAUDE.md "shell 沙箱" section.
"""
import os
import queue
import re
import shlex
import signal
import subprocess
import threading
import time

from config import (
    DATA_DIR, MAX_OUTPUT_CHARS, SHELL_APPROVAL_TIMEOUT, SHELL_CAT_GUARD_BYTES,
    SHELL_EXECUTABLE, SHELL_MAX_TIMEOUT, SHELL_PYTHON, SHELL_SHIM_DIR,
    SHELL_TIMEOUT, SHELL_TRUNCATE_HEAD_CHARS, SHELL_TRUNCATE_TAIL_CHARS,
)
from tools import shell_permissions as permissions
from tools.registry import register_tool

# Shell metacharacters whose presence means the command already narrows/redirects
# the output (pipe, redirect, chaining) — the cat guard stays out of the way then.
_PIPE_OR_REDIRECT = ("|", ">", "<", ";", "&", "$(", "`")

# Memoized child env for shell commands. Built once (the shim dir + PATH don't
# change within a process), then reused for every command — no per-call IO.
_SHELL_ENV: dict | None = None


def _ensure_python_shims() -> str | None:
    """Create (once) a shim dir aliasing bash `python`/`python3` to SHELL_PYTHON.

    Why: the model writes POSIX-flavored commands; on Windows bare `python3` hits
    the Microsoft Store App-execution alias (an install stub, not an interpreter)
    → "Python was not found". The shims are tiny exec wrappers so BOTH `python`
    and `python3` resolve to the real interpreter regardless of PATH order or
    Store aliases — and `python3` works even if the system has no `python3` at
    all, since the name is now provided by the shim, not the system.

    This is a faithful alias, not a fake tool: python3 and python are the same
    interpreter here. Genuinely-missing tools (uv) are installed by setup, never
    shimmed — a lossy `uv` shim that skipped dependency install would disguise
    "tool not installed" as an unrelated downstream error.

    Returns the shim dir, or None if no real interpreter is configured / the dir
    can't be written (caller then leaves PATH untouched — safe degradation).
    """
    if not SHELL_PYTHON or not os.path.isfile(SHELL_PYTHON):
        return None
    # POSIX path for the bash shim body (bash on Windows wants forward slashes).
    py_posix = SHELL_PYTHON.replace("\\", "/")
    body = f'#!/usr/bin/env bash\nexec "{py_posix}" "$@"\n'
    try:
        os.makedirs(SHELL_SHIM_DIR, exist_ok=True)
        for name in ("python", "python3"):
            path = os.path.join(SHELL_SHIM_DIR, name)
            if not os.path.isfile(path) or _read(path) != body:
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(body)
                os.chmod(path, 0o755)
    except OSError:
        return None
    return SHELL_SHIM_DIR


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def _shell_env() -> dict:
    """Child environment for model shell commands (memoized).

    Fixes two Chinese-Windows footguns that bare env inheritance leaves open
    (both seen in the on-device 35B tool-call tests,
    research/2026-06-10-tool-call-10task-test.md):

    1. `python`/`python3` name resolution — via the shim dir prepended to PATH
       (see _ensure_python_shims).
    2. `open()` defaulting to the GBK locale codec → UnicodeDecodeError on our
       UTF-8 (Chinese) JSON. PYTHONUTF8=1 puts Python in UTF-8 mode so text I/O
       defaults to UTF-8 everywhere.
    """
    global _SHELL_ENV
    if _SHELL_ENV is None:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        # Skill scripts (wind/kronos/labeling) locate the workspace via
        # MANO_ALTO_DATA; without this they fall back to a repo-relative path and
        # would write into the checkout instead of ~/.mano-alto/workspace. Set it
        # explicitly so skills target the real workspace. (THE linchpin of the
        # workspace move — see config.WORKSPACE_DIR.)
        env["MANO_ALTO_DATA"] = DATA_DIR
        shim = _ensure_python_shims()
        if shim:
            env["PATH"] = shim + os.pathsep + env.get("PATH", "")
        _SHELL_ENV = env
    return _SHELL_ENV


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


# CMD-style null redirect (`2>nul`, `>nul`, `1>nul`) that the model sometimes
# emits on Windows. In bash `nul` is an ordinary filename, not the null device,
# so these would create a junk `nul` file in cwd (and discard nothing the way the
# model intended). Rewrite to the POSIX null device. Unambiguous and safe — `nul`
# as a redirect target is never a legitimate file we'd want to write.
#
# Note: we deliberately do NOT auto-rewrite backslash PATHS (e.g. wind\x.json).
# A backslash is valid and meaningful in bash (regex `\d`, sed `\n`, escapes), so
# blind substitution would corrupt legitimate commands. Backslash paths are
# handled by the <env> note in the system prompt (prompts.py) instead.
_NUL_REDIRECT_RE = re.compile(r"(?P<fd>\d?)>\s*nul\b", re.IGNORECASE)


def _rewrite_windows_redirects(command: str) -> str:
    """Rewrite CMD-style `>nul` / `2>nul` to `>/dev/null` / `2>/dev/null`."""
    return _NUL_REDIRECT_RE.sub(lambda m: f"{m.group('fd')}>/dev/null", command)



_IS_WINDOWS = os.name == "nt"


def _assign_job_object(pid: int):
    """Put `pid` in a fresh Windows Job Object and return its handle (or None).

    Why a Job Object instead of `taskkill /F /T`: taskkill walks the parent/child
    PROCESS TREE, but git-bash's job control DETACHES background jobs (`sleep & ...
    wait`) out of bash's tree, so `/T` can't reach them — they orphan on timeout
    (verified on this box, 2026-06-11). A Job Object is a kernel container: every
    process bash spawns inherits the job, and TerminateJobObject kills the whole
    container at once, detached jobs included. The job is set to
    KILL_ON_JOB_CLOSE so even if we crash, closing the handle reaps the tree.

    Returns the job handle (caller must hold it until kill, then CloseHandle), or
    None if anything fails (caller falls back to taskkill — best effort).
    """
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    PROCESS_SET_QUOTA = 0x0100
    PROCESS_TERMINATE = 0x0001

    try:
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None

        # KILL_ON_JOB_CLOSE: closing the last handle terminates all job processes.
        class _BASIC(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
                ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.POINTER(wintypes.ULONG)),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _EXT(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BASIC),
                ("IoInfo", ctypes.c_byte * 48),       # IO_COUNTERS (opaque here)
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        info = _EXT()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        # JobObjectExtendedLimitInformation == 9
        if not k32.SetInformationJobObject(
            job, 9, ctypes.byref(info), ctypes.sizeof(info)
        ):
            k32.CloseHandle(job)
            return None

        hproc = k32.OpenProcess(
            PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid
        )
        if not hproc:
            k32.CloseHandle(job)
            return None
        ok = k32.AssignProcessToJobObject(job, hproc)
        k32.CloseHandle(hproc)
        if not ok:
            k32.CloseHandle(job)
            return None
        return job
    except Exception:  # noqa: BLE001 - any ctypes failure -> fall back to taskkill
        return None


def _terminate_job(job) -> None:
    """TerminateJobObject + close the handle (kills the whole job tree)."""
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        k32.TerminateJobObject(job, 1)
    finally:
        k32.CloseHandle(job)


def _spawn(argv: list) -> subprocess.Popen:
    """Spawn argv in its OWN process group / Job Object so a later kill reaps the
    whole tree (not just the bash we launched). Shared by the blocking and
    streaming runners so the kill semantics have a single source of truth."""
    # The workspace (cwd) lives under ~/.mano-alto and may not exist yet on a
    # fresh box; create it so Popen(cwd=...) can't raise FileNotFoundError.
    os.makedirs(DATA_DIR, exist_ok=True)
    popen_kwargs = dict(
        cwd=DATA_DIR, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
        env=_shell_env(),
    )
    if _IS_WINDOWS:
        # New process group so we can send CTRL_BREAK / TerminateProcess to all.
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        # New session => new process group led by the child; killpg hits the tree.
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(argv, **popen_kwargs)
    # On Windows, contain bash in a Job Object so a kill reaps detached bg jobs
    # too (taskkill /T can't reach them). None -> _kill_tree falls back to taskkill.
    if _IS_WINDOWS:
        proc._job = _assign_job_object(proc.pid)  # type: ignore[attr-defined]
    return proc


def _release_job(proc: subprocess.Popen) -> None:
    """Close a Windows Job Object handle on the success path (no-op elsewhere)."""
    if _IS_WINDOWS and getattr(proc, "_job", None):
        import ctypes
        ctypes.WinDLL("kernel32").CloseHandle(proc._job)


def _run_in_process_group(argv: list, timeout: int):
    """Run argv in its own process group; on timeout, kill the WHOLE group.

    Python's subprocess.run(timeout=) only kills the direct child (bash), leaving
    grandchildren orphaned. We put the child in a fresh process group and, on
    timeout, signal the whole group so no descendant survives.

    Returns a CompletedProcess-like object with .stdout/.stderr/.returncode.
    Raises subprocess.TimeoutExpired (after the group is killed) on timeout.
    """
    proc = _spawn(argv)
    try:
        # timeout=0 → no limit (communicate(timeout=None) blocks until exit).
        out, err = proc.communicate(timeout=timeout or None)
        _release_job(proc)
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        # Drain whatever the (now-dead) pipes have so fds close cleanly.
        try:
            proc.communicate(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        raise


class _Cancelled(Exception):
    """Raised by the streaming runner when a cancel Event is set mid-run."""


# Streaming progress throttle: coalesce stdout/stderr lines and flush to the UI at
# most every _PROGRESS_INTERVAL seconds OR once the pending buffer hits
# _PROGRESS_FLUSH_CHARS, whichever first — so a fast loop yields a few events/sec,
# not thousands. After _PROGRESS_CAP_CHARS streamed in one run, stop emitting
# progress (the full output keeps accumulating for the final truncation).
_PROGRESS_INTERVAL = 0.25
_PROGRESS_FLUSH_CHARS = 1500
_PROGRESS_CAP_CHARS = 200_000


def _stream_in_process_group(argv: list, timeout: int, cancel=None):
    """Run argv, yielding ("progress", text) as stdout/stderr arrive, then a final
    ("done", stdout, stderr, returncode). Preserves the process-group/Job-Object
    timeout-kill semantics; also kills the tree if `cancel` is set mid-run.

    Cross-platform reader: two daemon threads drain the pipes into a queue (no
    select(), which is POSIX-only). The main loop polls the queue in small slices
    so it can check the deadline and the cancel flag promptly.
    """
    proc = _spawn(argv)
    q: "queue.Queue" = queue.Queue()

    def _reader(pipe, tag):
        try:
            for line in iter(pipe.readline, ""):
                q.put((tag, line))
        finally:
            q.put((tag, None))   # EOF sentinel

    t_out = threading.Thread(target=_reader, args=(proc.stdout, "out"), daemon=True)
    t_err = threading.Thread(target=_reader, args=(proc.stderr, "err"), daemon=True)
    t_out.start()
    t_err.start()

    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    pending: list[str] = []
    streamed_chars = 0
    capped = False
    last_flush = time.monotonic()
    # timeout=0 → no deadline (run until exit / cancel). None disables the check.
    deadline = (time.monotonic() + timeout) if timeout else None
    eofs = 0

    def _flush():
        nonlocal pending, last_flush
        if pending:
            chunk = "".join(pending)
            pending = []
            last_flush = time.monotonic()
            return chunk
        return None

    try:
        while eofs < 2:
            if cancel is not None and cancel.is_set():
                _kill_tree(proc)
                raise _Cancelled()
            if deadline is not None and time.monotonic() >= deadline:
                _kill_tree(proc)
                raise subprocess.TimeoutExpired(argv, timeout)
            try:
                tag, line = q.get(timeout=0.1)
            except queue.Empty:
                # idle slice — maybe time to flush coalesced progress
                if time.monotonic() - last_flush >= _PROGRESS_INTERVAL:
                    c = _flush()
                    if c:
                        yield ("progress", c)
                continue
            if line is None:
                eofs += 1
                continue
            if tag == "out":
                stdout_parts.append(line)
            else:
                stderr_parts.append(line)
                line = f"[stderr] {line}"
            if not capped:
                pending.append(line)
                streamed_chars += len(line)
                if streamed_chars >= _PROGRESS_CAP_CHARS:
                    pending.append("\n[... output continues, streaming paused ...]\n")
                    capped = True
                if (len("".join(pending)) >= _PROGRESS_FLUSH_CHARS
                        or time.monotonic() - last_flush >= _PROGRESS_INTERVAL):
                    c = _flush()
                    if c:
                        yield ("progress", c)
        # drain any final coalesced progress
        c = _flush()
        if c:
            yield ("progress", c)
        proc.wait(timeout=5)
        _release_job(proc)
        yield ("done", "".join(stdout_parts), "".join(stderr_parts), proc.returncode)
    except (subprocess.TimeoutExpired, _Cancelled):
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        raise


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the whole process tree led by proc (best effort, then SIGKILL)."""
    if _IS_WINDOWS:
        # Prefer the Job Object — it reaps detached bash background jobs that
        # taskkill /T misses. Fall back to taskkill (then proc.kill) if the job
        # couldn't be created.
        job = getattr(proc, "_job", None)
        if job:
            _terminate_job(job)
            return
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


def _truncate_output(output: str) -> str:
    """Cap output at MAX_OUTPUT_CHARS by CHARACTERS, keeping head + tail.

    The previous version split on newlines and kept the first 80 lines — which
    let a single huge line (minified JSON, a no-newline CSV, base64) slip the cap
    entirely and flood the context. We cap by character count instead, so the
    bound holds regardless of line structure. We keep the HEAD and the TAIL (the
    tail often carries grep hits, the error, or the final summary) and drop the
    middle, mirroring Claude Code's head+tail truncation.
    """
    if len(output) <= MAX_OUTPUT_CHARS:
        return output
    head = output[:SHELL_TRUNCATE_HEAD_CHARS]
    tail = output[-SHELL_TRUNCATE_TAIL_CHARS:]
    dropped = len(output) - len(head) - len(tail)
    return (
        f"{head}\n"
        f"\n[... {dropped} chars omitted from the middle "
        f"({len(output)} chars total > {MAX_OUTPUT_CHARS} limit). "
        f"Narrow the range with grep/head/tail/sed -n 'A,Bp' ...]\n\n"
        f"{tail}"
    )


def _prepare_command(args: dict):
    """Shared validation + permission check for both shell entry points.

    Returns (status, payload):
      status="error" → payload is an error string the caller surfaces directly
                       (covers empty cmd, missing bash, hardcoded deny, cat guard)
      status="ask"   → payload is (command, timeout, decision) — caller must run
                       the approval flow before executing
      status="allow" → payload is (command, timeout) — caller runs as normal
    """
    command = args.get("command", "")
    if not command.strip():
        return "error", "Error: empty command"

    # On Windows, fix CMD-style `2>nul`/`>nul` the model sometimes emits before it
    # creates a junk `nul` file in cwd (bash treats nul as a plain filename). Only
    # on Windows — leaves mac/Linux commands byte-for-byte untouched.
    if _IS_WINDOWS:
        command = _rewrite_windows_redirects(command)

    # Timeout: int seconds, default SHELL_TIMEOUT, clamped to SHELL_MAX_TIMEOUT.
    # SPECIAL CASE timeout=0 → NO limit (the command runs until it exits or the
    # user stops it). Needed for legitimately long jobs (e.g. labeling hundreds of
    # docs ≫ 600s). Safe here because the turn runs in a background thread (not
    # tied to the HTTP connection) and the web UI shows live progress + a Stop
    # button. Tradeoff: a truly-hung command must be stopped manually — see
    # OPEN_QUESTIONS #18 (tech debt). 0 only takes effect when explicitly passed.
    timeout = args.get("timeout")
    if timeout == 0:
        timeout = 0   # explicit no-limit
    else:
        try:
            timeout = int(timeout) if timeout else SHELL_TIMEOUT
        except (TypeError, ValueError):
            timeout = SHELL_TIMEOUT
        timeout = max(1, min(timeout, SHELL_MAX_TIMEOUT))

    # A bash interpreter is required — our commands and SKILL.md are bash dialect.
    # Check before permission eval so a misconfigured box gets the actionable
    # error rather than a generic "denied".
    if not SHELL_EXECUTABLE:
        return "error", (
            "Error: no bash interpreter found. This agent runs commands through "
            "bash on every platform. On Windows, install Git for Windows "
            "(provides bash.exe) or set AGENT_SHELL to a bash path; on macOS/Linux "
            "ensure bash is installed and on PATH."
        )

    # Permission evaluation (3 layers: hardcoded deny → user JSON → default ask).
    decision = permissions.evaluate(command, DATA_DIR)
    if decision.verdict == "deny":
        return "error", (
            f"Error: command blocked by safety policy ({decision.reason}). "
            f"This category is hardcoded — system-power / disk-format / "
            f"block-device writes cannot be enabled via {permissions.SHELL_PERMISSIONS_PATH}."
        )

    # Cat-guard runs AFTER permission so we don't waste model rounds on cat
    # guidance for commands that would be denied anyway.
    guidance = _cat_guard(command)
    if guidance is not None:
        return "error", guidance

    if decision.verdict == "ask":
        return "ask", (command, timeout, decision)
    return "allow", (command, timeout)


def _assemble_result(stdout: str, stderr: str) -> str:
    """Combine stdout + stderr and truncate — identical for the blocking and
    streaming paths so the model-facing result is the same either way."""
    output = stdout or ""
    if stderr:
        output += f"\n[stderr]: {stderr}"
    if not output.strip():
        return "(no output)"
    return _truncate_output(output)


_SHELL_DESCRIPTION = (
    "Execute a shell command. Your shell starts in your WORKSPACE — an empty "
    "scratch/output directory that is your home. Write files you produce with "
    "paths RELATIVE to it (e.g. output/report.md, processed/x.csv) and they land "
    "in the workspace. To read or operate on the USER'S existing files, pass their "
    "ABSOLUTE path (e.g. /Users/me/Documents/deck.pdf) — you can read anywhere on "
    "this machine. Do NOT prefix the user's paths with the workspace, and do NOT "
    "`cd` into the workspace (you are already there).\n"
    "For reading files efficiently, prefer targeted commands over dumping whole "
    "files: use `ls` to inspect directories, `wc -l` to gauge size, `grep` to "
    "find keywords, and `head`/`tail` to read fragments. Avoid `cat` on large files.\n"
    "You can also run `python3 -c` for computation, write files, etc. Output "
    "over 4000 characters is truncated (head + tail kept, middle dropped), so "
    "narrow the range with grep/head/tail/sed to get exactly what you need.\n"
    f"Commands time out after {SHELL_TIMEOUT}s by default. For a long-running "
    f"command (GUI automation, a real data fetch, heavy processing), pass a "
    f"larger `timeout` (seconds, up to {SHELL_MAX_TIMEOUT}, or 0 for no limit)."
)
_SHELL_PARAMETERS = {
    "type": "object",
    "properties": {
        "command": {"type": "string", "description": "The shell command to execute."},
        "timeout": {
            "type": "integer",
            "description": f"Optional timeout in seconds (default {SHELL_TIMEOUT}, "
                           f"max {SHELL_MAX_TIMEOUT}). Raise it for long-running "
                           f"commands so they aren't cut off. Pass 0 to disable the "
                           f"limit for a genuinely long job (no auto-kill — relies "
                           f"on the user's Stop button).",
        },
    },
    "required": ["command"],
}


def tool_shell_stream(args: dict, cancel=None):
    """Streaming shell handler (registry `stream=`). Yields ("progress", text)
    chunks as output arrives, then ("result", final_string). When the command
    triggers an ask rule, yields ("approval_request", info) and blocks waiting
    for the consumer (web HTTP handler or CLI REPL loop) to call
    permissions.respond(). The final string is identical to what tool_shell()
    returns for the same command, so the model sees the same thing whether or
    not the UI streamed."""
    status, payload = _prepare_command(args)
    if status == "error":
        yield ("result", payload)
        return
    if status == "ask":
        command, timeout, decision = payload
        info = {
            "command": command,
            "reason": decision.reason,
            "rule_name": decision.rule_name,
            "target_paths": list(decision.target_paths),
            "suggested_prefix": dict(decision.suggested_prefix),
        }
        approval_id = permissions.make_pending(info)
        yield ("approval_request", {**info, "approval_id": approval_id})
        verdict = permissions.wait_for_decision(
            approval_id, timeout=SHELL_APPROVAL_TIMEOUT, cancel=cancel,
        )
        if verdict == "deny":
            yield ("result",
                   f"User declined: {command}\n"
                   f"(Reason at prompt time: {decision.reason}. "
                   f"To allow without asking next time, add a rule to "
                   f"{permissions.SHELL_PERMISSIONS_PATH}.)")
            return
        # allow_once / allow_remember → fall through and execute. The rule
        # persistence for allow_remember is handled by the consumer
        # (server.py / agent CLI), not here, since this module shouldn't know
        # about UI/HTTP plumbing.
    else:
        command, timeout = payload

    try:
        final = None
        for item in _stream_in_process_group([SHELL_EXECUTABLE, "-c", command],
                                             timeout, cancel=cancel):
            if item[0] == "progress":
                yield ("progress", item[1])
            else:  # ("done", stdout, stderr, rc)
                final = _assemble_result(item[1], item[2])
        yield ("result", final if final is not None else "(no output)")
    except _Cancelled:
        yield ("result", "[stopped by user] command was cancelled (process tree killed).")
    except subprocess.TimeoutExpired:
        yield ("result",
               f"Error: command timed out after {timeout}s (process tree killed). "
               f"If it needs longer, retry with a larger `timeout` (up to {SHELL_MAX_TIMEOUT}).")
    except Exception as e:  # noqa: BLE001 - never let an exception break the loop
        yield ("result", f"Error: {e}")


@register_tool(
    name="shell",
    summary="Run a shell command to read, search, and process local files.",
    description=_SHELL_DESCRIPTION,
    parameters=_SHELL_PARAMETERS,
    stream=tool_shell_stream,
)
def tool_shell(args: dict) -> str:
    status, payload = _prepare_command(args)
    if status == "error":
        return payload
    if status == "ask":
        command, _timeout, decision = payload
        # Blocking path has no event channel for the ask flow. The agent always
        # uses dispatch_stream for shell, so this branch is only reached by
        # direct callers (tests, scratch scripts). Refuse with an actionable
        # message rather than silently running or silently denying.
        return (
            f"Error: command needs approval ({decision.reason}). "
            f"The blocking shell path does not support interactive approval — "
            f"use dispatch_stream(), or add an allow rule to "
            f"{permissions.SHELL_PERMISSIONS_PATH}."
        )
    command, timeout = payload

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

    return _assemble_result(result.stdout or "", result.stderr or "")
