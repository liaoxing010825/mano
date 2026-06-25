"""Session persistence — one JSON file per session under ~/.mano-alto/sessions/.

Each session file holds everything needed to (a) resume the conversation and
(b) re-render it in the web UI:

    {
      "session_id": str,
      "created_at": iso8601,
      "updated_at": iso8601,
      "title":      str,              # first user message, truncated
      "peak_tokens": int,
      "messages":   [...],            # full model history, for resume
      "turns": [                      # for rendering the chat
        {"user": str,
         "events": [ {type: tool_call|tool_result|compaction}, ... ],
         "final": str,
         "stats": {turns, tool_calls, peak_tokens}}
      ]
    }

Writes are atomic (tmp file + rename) so a crash mid-write can't corrupt a file.
"""
import datetime
import json
import os
import re
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Sessions live in a user-level dir (like ~/.mano-alto/skills/), so they survive
# across checkouts and aren't tied to the project tree. Override with MANO_ALTO_SESSIONS.
SESSIONS_DIR = os.environ.get(
    "MANO_ALTO_SESSIONS",
    os.path.join(os.path.expanduser("~"), ".mano-alto", "sessions"),
)

# Guards the directory listing / per-file writes at the process level.
_IO_LOCK = threading.Lock()


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _ensure_dir() -> None:
    os.makedirs(SESSIONS_DIR, exist_ok=True)


# Session ids we MINT are uuid4 hex[:12] (12 lowercase hex chars). Anything a
# client supplies as a session id is matched against this before it ever reaches
# the filesystem, so a crafted id (../, absolute path, separators) can't escape
# SESSIONS_DIR via session_path / eventlog.events_path. Be a little lenient on
# length to tolerate future id schemes, but forbid path metacharacters entirely.
_VALID_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def is_valid_session_id(session_id: str) -> bool:
    """True if session_id is safe to interpolate into a filename (no traversal)."""
    return bool(session_id) and bool(_VALID_ID.match(session_id))


def session_path(session_id: str) -> str:
    return os.path.join(SESSIONS_DIR, f"{session_id}.json")


def delete_session(session_id: str) -> bool:
    """Delete a session's file. Returns True if it existed and was removed."""
    if not is_valid_session_id(session_id):
        return False
    path = session_path(session_id)
    with _IO_LOCK:
        if os.path.isfile(path):
            os.remove(path)
            return True
    return False


def load_session(session_id: str) -> dict | None:
    """Return the full session dict, or None if it doesn't exist / is unreadable."""
    if not is_valid_session_id(session_id):
        return None
    path = session_path(session_id)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def new_session(session_id: str) -> dict:
    """Build an empty session record (not yet written to disk)."""
    return {
        "session_id": session_id,
        "created_at": _now(),
        "updated_at": _now(),
        "title": "",
        "peak_tokens": 0,
        "messages": [],
        "turns": [],
    }


def save_session(session: dict) -> None:
    """Atomically persist a session dict to its file."""
    _ensure_dir()
    session["updated_at"] = _now()
    path = session_path(session["session_id"])
    tmp = path + ".tmp"
    with _IO_LOCK:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(session, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


def append_turn(session: dict, user: str, events: list, final: str, stats: dict,
                messages: list, peak_tokens: int) -> None:
    """Append one completed turn and persist. Also refreshes messages/peak/title."""
    if not session.get("title"):
        session["title"] = (user[:40] + "…") if len(user) > 40 else user
    session["turns"].append({
        "user": user,
        "events": events,
        "final": final,
        "stats": stats,
    })
    session["messages"] = messages
    session["peak_tokens"] = peak_tokens
    save_session(session)


def start_turn(session: dict, user: str, images: list | None = None) -> None:
    """Open a new turn and persist immediately, so a session is archived the
    moment its task starts (not only after the whole turn finishes).

    Appends a placeholder turn (final/events empty); update_turn() then overwrites
    this same last turn as work progresses — so one turn stays one record.
    `images` are paths (workspace-relative) the user attached, kept for re-render."""
    if not session.get("title"):
        title_src = user or "(图片)"
        session["title"] = (title_src[:40] + "…") if len(title_src) > 40 else title_src
    session["turns"].append({
        "user": user,
        "images": images or [],
        "events": [],
        "final": "",
        "stats": {},
    })
    save_session(session)


def update_turn(session: dict, events: list, final: str, stats: dict,
                messages: list, peak_tokens: int) -> None:
    """Overwrite the in-progress (last) turn and persist. Called at each tool
    result for incremental archiving, and once more at turn end with the final
    answer. Expects a prior start_turn (falls back to appending if none).

    Strips base64 image data out of the persisted `messages` (keeps a tiny
    placeholder) so session files don't balloon — the image already did its job
    in-flight; a reloaded session doesn't need to re-send it to the model."""
    from images import strip_images
    patch = {"events": events, "final": final, "stats": stats}
    if session.get("turns"):
        session["turns"][-1].update(patch)
    else:  # defensive: no open turn — shouldn't happen after start_turn
        patch["user"] = ""
        session["turns"].append(patch)
    session["messages"] = [{**m, "content": strip_images(m.get("content"))} for m in messages]
    session["peak_tokens"] = peak_tokens
    save_session(session)


def list_sessions() -> list[dict]:
    """Return session summaries (no messages/turns bodies), newest first."""
    _ensure_dir()
    out = []
    with _IO_LOCK:
        names = [n for n in os.listdir(SESSIONS_DIR) if n.endswith(".json")]
    for name in names:
        try:
            with open(os.path.join(SESSIONS_DIR, name), "r", encoding="utf-8") as f:
                s = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        out.append({
            "session_id": s.get("session_id", name[:-5]),
            "title": s.get("title") or "(未命名会话)",
            "created_at": s.get("created_at", ""),
            "updated_at": s.get("updated_at", ""),
            "turn_count": len(s.get("turns", [])),
        })
    out.sort(key=lambda x: x["updated_at"], reverse=True)
    return out
