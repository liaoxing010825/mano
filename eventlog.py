"""Append-only per-session event log — the single source of truth for the web UI.

Each session has an append-only JSONL at ~/.mano-alto/sessions/<id>.events.jsonl.
A background turn appends one line per agent event (turn_start, tool_call,
tool_progress, tool_result, compaction, final, error, turn_end); the web UI polls
read_since() to render incrementally. The SAME file, read from offset 0, is how a
session re-renders on reload/refresh — so live, reload, and reconnect are one code
path. Mirrors Claude Code's append-only transcript model (src/history.ts).

Why a separate JSONL instead of the existing <id>.json: the json is rewritten
whole on every checkpoint (store.save_session), which is far too heavy for
high-frequency shell stdout. Appending a line is cheap and never rewrites.

Durability note: a turn runs in an in-process background thread, so it does NOT
survive server-process death (see the plan). The JSONL is durable up to the last
appended line, so the UI shows the partial turn after a crash; <id>.json holds the
resumable model state to the last coarse checkpoint.
"""
import json
import os
import threading
import time

# Co-located with store.py's session files (same dir, same override knob).
SESSIONS_DIR = os.environ.get(
    "MANO_ALTO_SESSIONS",
    os.path.join(os.path.expanduser("~"), ".mano-alto", "sessions"),
)

# One lock per session id guarantees a single writer per process (so lines never
# interleave — critical on Windows where O_APPEND atomicity isn't guaranteed). The
# module lock guards the dict itself. A per-session monotonic seq counter rides
# alongside so reloaded/concurrent readers can order/dedup if needed.
_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, threading.Lock] = {}
_SEQ: dict[str, int] = {}


def events_path(session_id: str) -> str:
    return os.path.join(SESSIONS_DIR, f"{session_id}.events.jsonl")


def _safe(session_id: str) -> bool:
    """Reject ids that aren't safe to interpolate into a path (traversal guard).
    Imported lazily to avoid a hard import cycle; store owns the canonical check."""
    from store import is_valid_session_id
    return is_valid_session_id(session_id)


def _lock_for(session_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lk = _LOCKS.get(session_id)
        if lk is None:
            lk = threading.Lock()
            _LOCKS[session_id] = lk
        return lk


def _next_seq(session_id: str) -> int:
    # Called under the per-session lock, so no extra guard needed. On the first
    # append after a process restart, recover the last seq from disk so seq stays
    # monotonic within a file (the in-memory _SEQ is lost on restart).
    if session_id not in _SEQ:
        _SEQ[session_id] = _last_seq_on_disk(session_id)
    n = _SEQ[session_id] + 1
    _SEQ[session_id] = n
    return n


def _last_seq_on_disk(session_id: str) -> int:
    """Highest seq already in the file (0 if none) — for monotonic seq across a
    restart. Cheap: only read once per session per process (first append)."""
    path = events_path(session_id)
    if not os.path.isfile(path):
        return 0
    last = 0
    try:
        with open(path, "rb") as f:
            for raw in f:
                try:
                    s = json.loads(raw).get("seq")
                    if isinstance(s, int) and s > last:
                        last = s
                except (ValueError, AttributeError):
                    continue
    except OSError:
        return 0
    return last


def append(session_id: str, obj: dict) -> int:
    """Append one event as a JSON line; returns its seq.

    Stamps `seq` (monotonic per session) and `ts` (epoch float) onto a COPY of
    obj. Written with a single os.write to an O_APPEND fd under the per-session
    lock — one writer, whole line per write, so a concurrent reader never sees a
    torn line (it also stops at the last newline; see read_since).
    """
    if not _safe(session_id):
        return 0
    lk = _lock_for(session_id)
    with lk:
        os.makedirs(SESSIONS_DIR, exist_ok=True)
        seq = _next_seq(session_id)
        rec = {"seq": seq, "ts": time.time(), **obj}
        line = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
        fd = os.open(events_path(session_id),
                     os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o644)
        try:
            os.write(fd, line)
        finally:
            os.close(fd)
        return seq


def read_since(session_id: str, offset: int) -> tuple[list[dict], int]:
    """Return (events, new_offset): events appended since byte `offset`.

    Seeks to offset, reads to EOF, and consumes only up to the LAST newline — a
    half-written final line is left for the next poll (new_offset stops before
    it). Unparseable lines are skipped defensively. Missing file -> ([], offset).
    """
    if not _safe(session_id):
        return [], offset
    path = events_path(session_id)
    if not os.path.isfile(path):
        return [], offset
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
    except OSError:
        return [], offset
    if not data:
        return [], offset
    last_nl = data.rfind(b"\n")
    if last_nl == -1:
        return [], offset  # no complete line yet
    complete = data[: last_nl + 1]
    new_offset = offset + len(complete)
    events: list[dict] = []
    for raw in complete.split(b"\n"):
        if not raw.strip():
            continue
        try:
            events.append(json.loads(raw.decode("utf-8")))
        except (ValueError, UnicodeDecodeError):
            continue  # skip a corrupt line rather than fail the whole poll
    return events, new_offset


def delete(session_id: str) -> None:
    """Remove a session's event log (called when the session is deleted)."""
    if not _safe(session_id):
        return
    lk = _lock_for(session_id)
    with lk:
        try:
            os.remove(events_path(session_id))
        except OSError:
            pass
    with _LOCKS_GUARD:
        _LOCKS.pop(session_id, None)
        _SEQ.pop(session_id, None)
