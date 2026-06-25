"""Web server for the multi-turn agent — zero external deps (stdlib only).

Serves a chat UI and streams the agent's work over Server-Sent Events (SSE).
Sessions are PERSISTED to disk (~/.mano-alto/sessions/{id}.json) so they survive
restarts and can be reloaded by id in the UI.

Run:
    python3 server.py                 # http://127.0.0.1:8800
    QUANT_MODE=kronos python3 server.py   # with real Kronos signals
    PORT=9000 python3 server.py

Routes:
    GET  /                  -> web/dist (React) or legacy/index.html
    GET  /api/sessions      -> [{session_id, title, updated_at, turn_count}, ...]
    GET  /api/session?id=   -> full session (turns for rendering)
    POST /api/chat          -> SSE stream of agent events for one user turn
                               body: {"session_id": str|null, "message": str}
"""
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import config
import eventlog
import store
from agent import Conversation, set_backend

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
WEB_DIST = os.path.join(WEB_DIR, "dist")   # built React app (preferred when present)
PORT = int(os.environ.get("PORT", "8800"))
# Bind address. Default 127.0.0.1 (localhost-only — the safe default, and the
# basis for the global-read /api/file rationale). Set HOST=0.0.0.0 to also accept
# connections from OTHER machines on the LAN (same WiFi) — then browse to
# http://<this-machine-LAN-IP>:PORT from the other device. Only do this on a
# trusted network: the agent can read any local file and run shell commands, so an
# exposed server hands those capabilities to anyone who can reach the port.
HOST = os.environ.get("HOST", "127.0.0.1")

# Web-attached images land here (under the workspace, so /api/file can serve them
# back to the UI and view_image can read them). Returned as workspace-relative paths.
_UPLOAD_DIR = os.path.join(config.DATA_DIR, "uploads")
_IMG_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp",
            "image/gif": ".gif", "image/bmp": ".bmp"}
_seq = [0]


def _save_uploaded_images(items: list) -> list:
    """Decode web-composer images (data URLs or raw base64) to the workspace's
    uploads/ dir and return their workspace-relative paths. Base64 stays out of the chat history —
    only these paths are passed on and persisted."""
    import base64
    if not items:
        return []
    os.makedirs(_UPLOAD_DIR, exist_ok=True)
    out = []
    for it in items:
        if not isinstance(it, str) or not it:
            continue
        mime, b64 = "image/png", it
        if it.startswith("data:"):
            head, _, b64 = it.partition(",")
            mime = head[5:].split(";", 1)[0] or "image/png"
        ext = _IMG_EXT.get(mime, ".png")
        try:
            raw = base64.b64decode(b64)
        except Exception:  # noqa: BLE001
            continue
        _seq[0] += 1
        name = f"up_{int(time.time())}_{_seq[0]}{ext}"
        with open(os.path.join(_UPLOAD_DIR, name), "wb") as f:
            f.write(raw)
        out.append(f"uploads/{name}")
    return out


# session_id -> {"convo": Conversation, "record": dict, "lock": Lock}
# `record` is the persisted session dict (store schema); convo is rehydrated from it.
_SESSIONS: dict[str, dict] = {}
_SESSIONS_LOCK = threading.Lock()
# Guards the check-and-set of a session's `running` flag at turn START. The
# per-session lock can't serve this — _run_turn holds it for the WHOLE turn
# (possibly hours) — so we use this short-held lock just to make "if not running:
# mark running + spawn" atomic, preventing two concurrent POSTs from launching two
# background turns on the same Conversation.
_START_LOCK = threading.Lock()

# ASR daemon is spawned on demand and self-exits when idle (see asr/asr_daemon.py).
# We hold the Popen to avoid double-spawning and to clean up at server exit.
_ASR_LOCK = threading.Lock()
_ASR_PROC = None  # subprocess.Popen | None

# ASR <-> vision device mutual exclusion. While any turn is sending an image to
# the 35B (which loads a ~3.5GB visual encoder), the resident ASR daemon must be
# stopped to free device DDR — both don't co-fit with the 35B on a 24GB stick.
# _VISION_ACTIVE counts in-flight vision turns (a COUNTER, not a bool, so ASR is
# only restored after the LAST concurrent vision turn ends). _asr_off_for_vision
# records that we stopped ASR for vision so the turn-end path knows to bring it
# back. See _stop_asr_for_vision / _after_vision_turn and agent.py's hooks.
_VISION_LOCK = threading.Lock()
_VISION_ACTIVE = 0
_asr_off_for_vision = False
# Per-turn marker (the pre-hook runs inside _run_turn's thread via convo.send, so
# thread-local cleanly pairs each turn's stop with its own restore).
_vision_turn_state = threading.local()


def _asr_health(timeout: float = 1.0) -> bool:
    """True if the ASR daemon answers /health (i.e. is up and loaded)."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"{config.ASR_DAEMON_URL}/health", timeout=timeout):
            return True
    except Exception:  # noqa: BLE001
        return False


def _ensure_asr_daemon(wait_ready: bool) -> bool:
    """Make sure the ASR daemon is running; spawn it on demand if needed.

    Returns True if the daemon is reachable (loaded). When wait_ready is False
    (prewarm), returns as soon as the process is spawned — loading continues in
    the background. When True (transcribe), polls /health until loaded or
    ASR_READY_TIMEOUT. The daemon self-exits when idle, so this respawns it.
    """
    global _ASR_PROC
    if _asr_health():
        return True
    if not config.ASR_AUTOSTART:
        return False  # caller surfaces a friendly "start the daemon" error

    import subprocess
    with _ASR_LOCK:
        # Re-check inside the lock: a concurrent request may have spawned it.
        if not _asr_health():
            alive = _ASR_PROC is not None and _ASR_PROC.poll() is None
            if not alive:
                env = dict(os.environ)
                env["ASR_PORT"] = str(config.ASR_PORT)
                env["ASR_IDLE_TIMEOUT"] = str(config.ASR_IDLE_TIMEOUT)
                # The daemon's hotword list sources stock names from
                # securities.csv in the agent WORKSPACE. Pass the workspace path
                # explicitly (same MANO_ALTO_DATA contract the wind/kronos skill
                # scripts read) so hotwords.py resolves it instead of falling back
                # to the stale repo-relative data/ path.
                env["MANO_ALTO_DATA"] = config.DATA_DIR
                # Prepend ffmpeg to the daemon's PATH so the browser's webm/opus
                # audio can be decoded (funasr/torchaudio for mano, librosa for
                # hmm both shell out to ffmpeg); a freshly installed ffmpeg may
                # not be on the server process's own PATH yet.
                if config.ASR_FFMPEG_DIR:
                    env["PATH"] = config.ASR_FFMPEG_DIR + os.pathsep + env.get("PATH", "")
                # Pick the backend: same HTTP contract, different script/python/model.
                if config.ASR_MODE == "hmm":
                    asr_python = config.ASR_HMM_PYTHON
                    daemon_py = os.path.join(BASE_DIR, "asr", "asr_daemon_hmm.py")
                    env["ASR_MODEL_DIR"] = config.ASR_HMM_MODEL_DIR
                    env["ASR_PROCESSOR_DIR"] = config.ASR_HMM_PROCESSOR_DIR
                else:
                    asr_python = config.ASR_PYTHON
                    daemon_py = os.path.join(BASE_DIR, "asr", "asr_daemon.py")
                    env["ASR_MODEL_DIR"] = config.ASR_MODEL_DIR
                    env.setdefault("ASR_LLM_DTYPE", os.environ.get("ASR_LLM_DTYPE", "bf16"))
                print(f"[server] spawning ASR daemon ({config.ASR_MODE}): {asr_python} {daemon_py}", flush=True)
                _ASR_PROC = subprocess.Popen(
                    [asr_python, daemon_py], env=env,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
    if not wait_ready:
        return True  # spawned; loading in the background (prewarm path)
    # Wait for cold load (~20s) to finish.
    deadline = time.monotonic() + config.ASR_READY_TIMEOUT
    while time.monotonic() < deadline:
        if _asr_health():
            return True
        time.sleep(0.5)
    return False


def _stop_asr_daemon(wait_gone: bool = True, timeout: float = 8.0) -> bool:
    """Stop the ASR daemon to free its ~1.5GB device DDR (mirror of the spawn in
    _ensure_asr_daemon). Returns True if ASR is confirmed gone. Idempotent.

    Terminates the Popen we hold; if ASR was started outside this process (we
    don't hold its handle but the port is up), kills the port owner via psutil —
    reusing the same _port_owner_pid pattern _ensure_port_free uses."""
    global _ASR_PROC
    with _ASR_LOCK:
        proc = _ASR_PROC
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=timeout)
            except Exception:  # noqa: BLE001
                proc.kill()
            _ASR_PROC = None
        elif _asr_health():
            # Externally-started daemon: kill whoever owns the ASR port.
            pid = _port_owner_pid(config.ASR_PORT)
            if pid:
                try:
                    import psutil
                    p = psutil.Process(pid)
                    p.terminate()
                    try:
                        p.wait(timeout=timeout)
                    except psutil.TimeoutExpired:
                        p.kill()
                except Exception:  # noqa: BLE001
                    pass
    if not wait_gone:
        return not _asr_health()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _asr_health() and not _port_in_use(config.ASR_PORT):
            return True
        time.sleep(0.3)
    return not _asr_health()


def _stop_asr_for_vision() -> bool:
    """Pre-hook (called from agent.py before an image-bearing model call): stop the
    ASR daemon so the 35B's visual encoder has device room. Idempotent per turn —
    agent.py only calls this once per turn (vision_stopped_this_turn), and we mark
    this thread's turn so the matching post-hook knows to restore. Returns True if
    ASR is confirmed gone."""
    global _asr_off_for_vision, _VISION_ACTIVE
    with _VISION_LOCK:
        _VISION_ACTIVE += 1
    _vision_turn_state.stopped_asr = True
    gone = _stop_asr_daemon(wait_gone=True)
    if gone:
        _asr_off_for_vision = True
    return gone


def _after_vision_turn() -> None:
    """Post-hook (called from _run_turn's finally for EVERY turn): if THIS turn
    stopped ASR for vision, decrement the in-flight counter and, once the last
    vision turn ends, bring the ASR daemon back. No-op for text-only turns (they
    never set the per-thread flag). The 35B frees the visual encoder right after
    encoding (engine.release_visual), so device has room for ASR again."""
    global _asr_off_for_vision, _VISION_ACTIVE
    if not getattr(_vision_turn_state, "stopped_asr", False):
        return  # this turn never stopped ASR (text-only) -> nothing to balance
    _vision_turn_state.stopped_asr = False
    with _VISION_LOCK:
        if _VISION_ACTIVE > 0:
            _VISION_ACTIVE -= 1
        if _VISION_ACTIVE > 0:
            return  # other vision turns still running; keep ASR down
        if not _asr_off_for_vision:
            return
        _asr_off_for_vision = False
    if config.ASR_RESTORE_AFTER_VISION:
        _ensure_asr_daemon(wait_ready=False)  # respawn in background



def _get_session(session_id: str | None) -> tuple[str, dict]:
    """Return (session_id, in-memory session). Rehydrates from disk if needed,
    or creates a brand-new one."""
    with _SESSIONS_LOCK:
        # Already live in memory.
        if session_id and session_id in _SESSIONS:
            return session_id, _SESSIONS[session_id]

        # On disk but not loaded yet -> rehydrate.
        if session_id:
            record = store.load_session(session_id)
            if record:
                convo = Conversation(messages=record.get("messages"),
                                     peak_tokens=record.get("peak_tokens"))
                sess = {"convo": convo, "record": record, "lock": threading.Lock(),
                        "running": False, "cancel": None, "thread": None}
                _SESSIONS[session_id] = sess
                return session_id, sess

        # New session.
        new_id = uuid.uuid4().hex[:12]
        record = store.new_session(new_id)
        sess = {"convo": Conversation(), "record": record, "lock": threading.Lock(),
                "running": False, "cancel": None, "thread": None}
        _SESSIONS[new_id] = sess
        return new_id, sess


def _run_turn(session_id: str, session: dict, message: str, image_paths: list,
              cancel: threading.Event) -> None:
    """Execute one turn in the BACKGROUND, appending every agent event to the
    session's append-only event log so the UI can poll it. Decoupled from any HTTP
    connection — survives page refresh / network drop (but not server-process
    death; see plan). Holds the per-session lock for the turn's duration so a
    second concurrent turn for the same session is rejected upstream.

    Mirrors the previous inline persistence: a coarse store.update_turn checkpoint
    at each tool_result and at turn end (model messages[], peak_tokens, turns[]),
    while the fine-grained live stream goes to the jsonl.
    """
    convo = session["convo"]
    record = session["record"]
    turn_events: list = []
    final_text = ""
    stats: dict = {}
    status = "ok"
    # `running` was set True by the handler under _START_LOCK before spawning; we
    # hold the per-session lock for the turn's duration (serializes turns) and
    # clear running in the finally.
    with session["lock"]:
        try:
            try:
                store.start_turn(record, message, images=image_paths)
            except Exception:  # noqa: BLE001
                pass
            eventlog.append(session_id, {
                "type": "turn_start", "user": message, "images": image_paths,
            })
            try:
                for event in convo.send(message, images=image_paths, cancel=cancel):
                    et = event["type"]
                    if et == "final":
                        final_text = event.get("text", "")
                        stats = {"turns": event.get("turns"),
                                 "tool_calls": event.get("tool_calls"),
                                 "peak_tokens": event.get("peak_tokens"),
                                 "timings": event.get("timings")}
                    elif et == "stopped":
                        # User-initiated stop: a normal outcome, not an error.
                        final_text = event.get("text", "已停止")
                        status = "stopped"
                    elif et == "over_limit":
                        # Context can't be fit even after micro + truncation. A clean
                        # terminal outcome (not a crash) — the event carries a friendly
                        # notice that the frontend renders.
                        final_text = event.get("text", "")
                        status = "over_limit"
                        turn_events.append(event)
                    elif et == "error":
                        final_text = f"[error] {event.get('text', '')}"
                        status = "error"
                    elif et != "tool_progress":
                        # tool_progress is UI-only; everything else is a render event.
                        turn_events.append(event)
                    eventlog.append(session_id, event)
                    # Coarse persistence checkpoint at each completed tool call.
                    if et == "tool_result":
                        try:
                            store.update_turn(record, events=turn_events,
                                              final=final_text, stats=stats,
                                              messages=convo.messages,
                                              peak_tokens=convo.peak_tokens)
                        except Exception:  # noqa: BLE001
                            pass
            except Exception as e:  # noqa: BLE001
                status = "error"
                eventlog.append(session_id, {"type": "error", "text": str(e)})
                final_text = final_text or f"[error] {e}"
            # Final coarse checkpoint (runs whether the loop finished or raised).
            try:
                store.update_turn(record, events=turn_events,
                                  final=final_text, stats=stats,
                                  messages=convo.messages,
                                  peak_tokens=convo.peak_tokens)
            except Exception:  # noqa: BLE001
                pass
            eventlog.append(session_id, {"type": "turn_end", "status": status})
        finally:
            session["running"] = False
            session["thread"] = None
            session["cancel"] = None
            # If this turn stopped the ASR daemon for a vision request, bring it
            # back now (no-op for text-only turns; counter-guarded for concurrency).
            _after_vision_turn()


def _win_bring_explorer_to_front():
    """Best-effort: raise the most-recently-opened Explorer window to the front.

    `explorer /select,` reliably opens/locates the file, but a background process
    (this server) cannot legally call SetForegroundWindow due to Windows'
    foreground-lock — so the new window stays behind the browser. The accepted
    workaround is to briefly attach our input thread to the target window's thread
    (AttachThreadInput), which lifts the lock, then SetForegroundWindow + restore.

    Pure ctypes (no pywin32 dep). Wrapped in a broad try: this is a nicety, it
    must never break the reveal request. We give Explorer a moment to create the
    window, then pick the topmost CabinetWClass/ExploreWClass window."""
    import ctypes
    from ctypes import wintypes
    try:
        time.sleep(0.35)  # let explorer.exe create/raise the window
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32

        SW_SHOW, SW_RESTORE = 5, 9
        target = wintypes.HWND(0)

        # Find a top-level Explorer window (class CabinetWClass = file browser).
        EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        buf = ctypes.create_unicode_buffer(256)
        found = []

        def _cb(hwnd, _lparam):
            if not u32.IsWindowVisible(hwnd):
                return True
            u32.GetClassNameW(hwnd, buf, 256)
            if buf.value in ("CabinetWClass", "ExploreWClass"):
                found.append(hwnd)
            return True

        u32.EnumWindows(EnumProc(_cb), 0)
        if not found:
            return
        target = found[0]  # enumeration is top-of-Z-order first

        # Lift the foreground lock by attaching to the target window's thread.
        fg = u32.GetForegroundWindow()
        cur_tid = k32.GetCurrentThreadId()
        tgt_tid = u32.GetWindowThreadProcessId(target, None)
        fg_tid = u32.GetWindowThreadProcessId(fg, None) if fg else 0

        for tid in {tgt_tid, fg_tid}:
            if tid and tid != cur_tid:
                u32.AttachThreadInput(cur_tid, tid, True)
        try:
            u32.ShowWindow(target, SW_RESTORE)
            u32.SetForegroundWindow(target)
            u32.BringWindowToTop(target)
            u32.ShowWindow(target, SW_SHOW)
        finally:
            for tid in {tgt_tid, fg_tid}:
                if tid and tid != cur_tid:
                    u32.AttachThreadInput(cur_tid, tid, False)
    except Exception:  # noqa: BLE001
        pass  # reveal already succeeded; front-raise is best-effort only


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send_headers(self, status: int, content_type: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()

    def _send_json(self, obj, status: int = 200):
        self._send_headers(status, "application/json; charset=utf-8")
        self.wfile.write(json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _handle_skill_upload(self):
        """Install an uploaded skill into ~/.mano-alto/skills/.

        Body JSON: {filename, kind: "md"|"zip", content_b64}.
          - md  : a single SKILL.md -> wrapped in a dir named after the skill.
          - zip : extracted; must contain a SKILL.md (at root or one level deep).
        Validates SKILL.md has YAML frontmatter with a `name`. A re-upload of the
        same skill name overwrites the previous user copy. Built-in skills always
        win (registry scans built-in first), so an upload can't shadow wind.
        """
        import base64
        import io
        import shutil
        import zipfile
        import skills as skills_pkg
        from skills.registry import _parse_frontmatter, SKILLS_DIR

        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            raw = base64.b64decode(payload.get("content_b64", ""))
            kind = payload.get("kind", "")
        except (ValueError, json.JSONDecodeError, Exception):  # noqa: BLE001
            self._send_json({"ok": False, "error": "bad upload payload"}, status=400)
            return

        user_dir = skills_pkg.USER_SKILLS_DIR
        os.makedirs(user_dir, exist_ok=True)

        # 1. Materialize the skill's SKILL.md text + the set of files to install.
        #    files: list of (relative_path, bytes). Always includes SKILL.md.
        try:
            if kind == "md":
                skill_md_text = raw.decode("utf-8")
                files = [("SKILL.md", raw)]
            elif kind == "zip":
                zf = zipfile.ZipFile(io.BytesIO(raw))
                names = [n for n in zf.namelist() if not n.endswith("/")]
                md_candidates = [n for n in names if os.path.basename(n) == "SKILL.md"]
                if not md_candidates:
                    self._send_json({"ok": False, "error": "zip has no SKILL.md"}, status=400)
                    return
                # Use the shallowest SKILL.md; strip its parent prefix from all files.
                md_path = min(md_candidates, key=lambda n: n.count("/"))
                prefix = md_path[: -len("SKILL.md")]
                skill_md_text = zf.read(md_path).decode("utf-8")
                files = []
                for n in names:
                    if prefix and not n.startswith(prefix):
                        continue
                    rel = n[len(prefix):] if prefix else n
                    if rel:
                        files.append((rel, zf.read(n)))
            else:
                self._send_json({"ok": False, "error": "kind must be md or zip"}, status=400)
                return
        except (UnicodeDecodeError, zipfile.BadZipFile) as e:
            self._send_json({"ok": False, "error": f"unreadable upload: {e}"}, status=400)
            return

        # 2. Validate SKILL.md: frontmatter present + required `name`.
        if not skill_md_text.lstrip().startswith("---"):
            self._send_json({"ok": False, "error": "SKILL.md missing YAML frontmatter (--- ... ---)"}, status=400)
            return
        fm, _ = _parse_frontmatter(skill_md_text)
        name = (fm.get("name") or "").strip()
        if not name:
            self._send_json({"ok": False, "error": "SKILL.md frontmatter missing required 'name'"}, status=400)
            return
        if not fm.get("description"):
            self._send_json({"ok": False, "error": "SKILL.md frontmatter missing required 'description'"}, status=400)
            return
        # Don't let an upload claim a built-in skill's name (built-in wins anyway,
        # but reject early with a clear message).
        if os.path.isdir(os.path.join(SKILLS_DIR, name)):
            self._send_json({"ok": False, "error": f"'{name}' is a built-in skill; choose another name"}, status=409)
            return

        # 3. Install: overwrite any prior user copy of the same name.
        dest = os.path.join(user_dir, name)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        os.makedirs(dest, exist_ok=True)
        for rel, data in files:
            target = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(data)

        # 3b. Tag chosen at upload time (override file wins over frontmatter).
        #     Persist it BEFORE rescan so the scan reads it. Falls back to the
        #     SKILL.md's own tag, else the default.
        tag = (payload.get("tag") or fm.get("tag") or "").strip()
        if tag:
            from skills.registry import _load_tags, _save_tags
            tags = _load_tags()
            tags[name] = tag
            _save_tags(tags)

        # 4. Reload registry so the skill is immediately usable.
        skills_pkg.rescan()
        self._send_json({"ok": True, "name": name,
                         "skills": skills_pkg.get_skill_names()})

    def _handle_skill_delete(self):
        """Delete a user-installed skill. Body JSON: {name}. Built-in skills are
        protected and refused."""
        import skills as skills_pkg
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "bad request"}, status=400)
            return
        name = (payload.get("name") or "").strip()
        if not name:
            self._send_json({"ok": False, "error": "missing name"}, status=400)
            return
        ok, msg = skills_pkg.delete_user_skill(name)
        self._send_json({"ok": ok, "message": msg,
                         "skills": skills_pkg.get_skill_names()},
                        status=200 if ok else 400)

    def _handle_skill_toggle(self):
        """Enable/disable a skill globally. Body JSON: {name, enabled}.

        The toggle gates whether the skill is injected into a new session's
        system prompt; it is persisted so it survives restarts. Existing sessions
        keep their prompt — the change applies to sessions created afterwards.
        """
        import skills as skills_pkg
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "bad request"}, status=400)
            return
        name = (payload.get("name") or "").strip()
        if not name:
            self._send_json({"ok": False, "error": "missing name"}, status=400)
            return
        enabled = bool(payload.get("enabled", True))
        ok, msg = skills_pkg.set_enabled(name, enabled)
        self._send_json({"ok": ok, "message": msg}, status=200 if ok else 400)

    def _handle_voice_transcribe(self):
        """Forward recorded audio to the ASR daemon and return {text}.

        Body = raw audio bytes (the browser sends webm/opus from MediaRecorder).
        The daemon (asr/asr_daemon.py, torch venv) does the funasr transcription.
        """
        import urllib.error
        import urllib.request
        import config

        try:
            length = int(self.headers.get("Content-Length", "0"))
            audio = self.rfile.read(length)
        except (ValueError, OSError) as e:
            self._send_json({"ok": False, "error": f"bad audio: {e}"}, status=400)
            return
        if not audio:
            self._send_json({"ok": False, "error": "empty audio"}, status=400)
            return

        # Refuse to spawn ASR while a vision turn holds the device (they're mutually
        # exclusive on the stick). The browser can retry once vision finishes.
        if _VISION_ACTIVE > 0:
            self._send_json({"ok": False,
                             "error": "voice temporarily unavailable: image processing "
                                      "in progress, please retry in a moment."},
                            status=503)
            return

        # Make sure the (on-demand) daemon is up and loaded before forwarding.
        if not _ensure_asr_daemon(wait_ready=True):
            hint = ("ASR daemon not ready. " + (
                f"It may still be loading (cold start ~20s) — try again. "
                if config.ASR_AUTOSTART else
                f"Autostart is off; start it: {config.ASR_PYTHON} asr/asr_daemon.py."))
            self._send_json({"ok": False, "error": hint}, status=503)
            return

        # Pass the recorder's container ext through to the daemon (default webm).
        # Forward ext + optional hot flag (?hot=0 disables hotwords, for A/B).
        qs = parse_qs(urlparse(self.path).query)
        ext = (qs.get("ext") or ["webm"])[0]
        hot = (qs.get("hot") or ["1"])[0]
        url = f"{config.ASR_DAEMON_URL}/transcribe?ext={ext}&hot={hot}"
        req = urllib.request.Request(url, data=audio,
                                     headers={"Content-Type": "application/octet-stream"})
        try:
            with urllib.request.urlopen(req, timeout=config.ASR_TIMEOUT) as resp:
                out = json.loads(resp.read())
            self._send_json({"ok": True, "text": out.get("text", "")})
        except urllib.error.URLError as e:
            self._send_json({"ok": False,
                             "error": f"ASR daemon unreachable at {config.ASR_DAEMON_URL} "
                                      f"({e})."},
                            status=503)
        except Exception as e:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"transcription failed: {e}"}, status=500)

    def _handle_voice_prewarm(self):
        """Spawn the ASR daemon (if needed) without waiting for the model to load.

        The frontend calls this the instant the mic button is pressed, so the
        ~20s cold load runs in parallel with the user granting mic access and
        speaking — by the time they stop, the daemon is usually ready."""
        # Don't spawn ASR while a vision turn holds the device (mutually exclusive).
        if _VISION_ACTIVE > 0:
            self._send_json({"ok": False, "status": "busy_vision"})
            return
        started = _ensure_asr_daemon(wait_ready=False)
        ready = _asr_health()
        self._send_json({"ok": bool(started),
                         "status": "ready" if ready else "starting"})


    def _handle_session_delete(self):
        """Delete a session (file + in-memory). Body JSON: {session_id}."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "bad request"}, status=400)
            return
        sid = (payload.get("session_id") or "").strip()
        if not sid:
            self._send_json({"ok": False, "error": "missing session_id"}, status=400)
            return
        with _SESSIONS_LOCK:
            sess = _SESSIONS.pop(sid, None)   # evict from memory if loaded
        if sess and sess.get("cancel"):
            sess["cancel"].set()   # stop a running turn before removing its files
        removed = store.delete_session(sid)
        eventlog.delete(sid)       # also remove the append-only event log
        self._send_json({"ok": removed, "session_id": sid})

    def _handle_session_stop(self):
        """Cancel a running background turn. Body JSON or ?session= query: the
        per-session cancel Event is set; it's checked between tool calls and inside
        the shell stream runner, which kills the subprocess tree promptly. Idempotent."""
        sid = (parse_qs(urlparse(self.path).query).get("session") or [""])[0]
        if not sid:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                sid = (payload.get("session_id") or payload.get("session") or "").strip()
            except (ValueError, json.JSONDecodeError):
                pass
        sess = _SESSIONS.get(sid)
        if sess and sess.get("running") and sess.get("cancel"):
            sess["cancel"].set()
            self._send_json({"ok": True, "stopping": True})
        else:
            self._send_json({"ok": True, "stopping": False})

    def _handle_shell_approve(self):
        """Resolve a pending shell-permission approval.

        Body JSON: {session_id, approval_id, decision: "allow_once" |
        "allow_remember" | "deny"}. The shell tool that emitted the
        approval_request is blocked on permissions.wait_for_decision; we call
        respond() to unblock it.

        For "allow_remember", we ALSO append a rule to
        ~/.mano-alto/shell_permissions.json so future same-prefix commands skip
        the prompt — mirroring Claude Code's "always allow" mechanism.
        Persistence happens here (not in shell_tool) because shell_permissions
        is the data layer; HTTP is the only thing that knows the user's intent
        was specifically "remember", not "allow once".
        """
        from tools import shell_permissions as sp

        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "bad json"}, status=400)
            return

        approval_id = (payload.get("approval_id") or "").strip()
        decision = (payload.get("decision") or "").strip()
        if decision not in ("allow_once", "allow_remember", "deny"):
            self._send_json({"ok": False, "error": "bad decision"}, status=400)
            return
        if not approval_id:
            self._send_json({"ok": False, "error": "missing approval_id"}, status=400)
            return

        # Read pending info BEFORE respond(), since respond() pops the entry.
        info = sp.get_pending_info(approval_id) or {}

        if decision == "allow_remember":
            prefix = (info.get("suggested_prefix") or {}) if info else {}
            argv0 = prefix.get("argv0")
            if argv0:
                rule_match = {"argv0": argv0}
                if prefix.get("path_prefix"):
                    rule_match["path_prefix"] = prefix["path_prefix"]
                sp.append_rule({
                    "name": f"ui-{int(time.time())}",
                    "match": rule_match,
                    "decision": "allow",
                    "added_by": "ui",
                })

        ok = sp.respond(approval_id, decision)
        self._send_json({"ok": ok, "decision": decision})

    def _handle_onboarding(self):
        """First-run onboarding submit. Body JSON: {answers: {about_user, ...}} or
        {skip: true}. Either way marks bootstrap done so the screen shows once.
        Writes ~/.mano-alto/memory/user.md from the answers (empty on skip)."""
        import memory
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "bad request"}, status=400)
            return
        answers = payload.get("answers") if not payload.get("skip") else None
        memory.save_onboarding(answers if isinstance(answers, dict) else None)
        self._send_json({"ok": True, "bootstrapped": True})

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._serve_file()
        elif (parsed.path.startswith("/assets/") or parsed.path.startswith("/logos/")
              or (parsed.path not in ("",) and not parsed.path.startswith("/api/")
                  and os.path.isfile(os.path.normpath(
                      os.path.join(WEB_DIST, parsed.path.lstrip("/")))))):
            # Static asset: /assets/*, /logos/*, or ANY top-level file that really
            # exists in dist (favicon.svg, mano-alto-logo-gray.svg, *.png, ...).
            # Checking the file exists keeps unknown paths flowing to the SPA
            # fallback below (client-side routes), while not hardcoding each
            # favicon name — _serve_static still applies the traversal guard.
            self._serve_static(parsed.path)
        elif parsed.path == "/api/sessions":
            self._send_json(store.list_sessions())
        elif parsed.path == "/api/skills":
            import skills
            self._send_json(skills.list_skills())
        elif parsed.path == "/api/session":
            sid = (parse_qs(parsed.query).get("id") or [""])[0]
            record = store.load_session(sid)
            if record is None:
                self._send_json({"error": "session not found"}, status=404)
            else:
                self._send_json(record)
        elif parsed.path == "/api/session/events":
            qs = parse_qs(parsed.query)
            sid = (qs.get("session") or [""])[0]
            try:
                offset = int((qs.get("offset") or ["0"])[0])
            except ValueError:
                offset = 0
            events, new_offset = eventlog.read_since(sid, offset)
            running = bool(_SESSIONS.get(sid, {}).get("running"))
            self._send_json({"events": events, "offset": new_offset, "running": running})
        elif parsed.path == "/api/file":
            self._handle_file_read(parse_qs(parsed.query))
        elif parsed.path == "/api/onboarding":
            import memory
            self._send_json({"bootstrapped": memory.is_bootstrapped()})
        elif parsed.path == "/api/profile":
            import memory
            self._send_json({"answers": memory.read_answers()})
        elif parsed.path.startswith("/api/"):
            self._send_headers(404, "text/plain; charset=utf-8")
            self.wfile.write(b"not found")
        else:
            # SPA fallback: client-side routes (/skills, /onboarding, ...) have no
            # server file — serve index.html and let the React router resolve them.
            self._serve_file()

    def _handle_file_read(self, qs: dict):
        """Read a local file for the references panel / image display.

        Global read: the agent already reads any path via shell / view_image, the
        server binds localhost only, and this is a single-user on-device tool whose
        data never leaves the device — so this endpoint is not a security boundary,
        and jailing it to the workspace would just block legitimate display of the
        user's own files. A relative path resolves under the workspace; an absolute
        path is taken as-is. We realpath-normalize and require an existing file (a
        directory or a non-existent path returns a clean 404). Output is capped so
        a huge file can't flood the response.
        """
        rel = (qs.get("path") or [""])[0]
        if not rel:
            self._send_json({"error": "missing path"}, status=400)
            return
        data_root = os.path.realpath(config.DATA_DIR)
        full = os.path.realpath(rel if os.path.isabs(rel) else os.path.join(data_root, rel))
        if not os.path.isfile(full):
            self._send_json({"error": "file not found"}, status=404)
            return
        # raw=1 → serve the file's bytes (used to render saved images in the UI).
        if (qs.get("raw") or [""])[0] == "1":
            ext = os.path.splitext(full)[1].lower()
            ctype = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                     ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp"}.get(
                         ext, "application/octet-stream")
            with open(full, "rb") as f:
                body = f.read()
            self._send_headers(200, ctype, {"Cache-Control": "max-age=3600"})
            self.wfile.write(body)
            return
        max_lines, max_bytes = 200, 60_000
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as f:
                lines = []
                for i, line in enumerate(f):
                    if i >= max_lines:
                        break
                    lines.append(line)
                body = "".join(lines)
        except OSError as e:  # noqa: BLE001
            self._send_json({"error": f"read failed: {e}"}, status=500)
            return
        truncated = False
        if len(body) > max_bytes:
            body = body[:max_bytes]
            truncated = True
        total = os.path.getsize(full)
        self._send_json({"path": rel, "content": body,
                         "truncated": truncated or (total > len(body.encode("utf-8"))),
                         "bytes": total})

    def _handle_file_reveal(self):
        """Reveal a file/dir in the OS file manager (Finder/Explorer), highlighting
        it — so the user can manually open & verify a path the agent cited.

        Same trust model as _handle_file_read: localhost-only, single-user, on-device,
        data never leaves the device, so this is not a security boundary. We still
        realpath-normalize and require the path to EXIST (no command on a bogus path),
        and we invoke the reveal command with an ARGUMENT LIST (never a shell string)
        so the path can't be interpreted as a command.
        """
        import subprocess
        import sys
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_json({"error": "bad request"}, status=400)
            return
        rel = (payload.get("path") or "").strip()
        if not rel:
            self._send_json({"error": "missing path"}, status=400)
            return
        data_root = os.path.realpath(config.DATA_DIR)
        full = os.path.realpath(rel if os.path.isabs(rel) else os.path.join(data_root, rel))
        if not os.path.exists(full):
            self._send_json({"error": "path not found"}, status=404)
            return
        if sys.platform == "darwin":
            cmd = ["open", "-R", full]
        elif os.name == "nt":
            # explorer wants the select arg glued to the path: /select,<path>
            cmd = ["explorer", "/select," + full]
        else:
            # Linux has no portable "reveal & select"; open the containing folder.
            target = full if os.path.isdir(full) else os.path.dirname(full)
            cmd = ["xdg-open", target]
        try:
            # Windows explorer returns exit code 1 even on success; don't check=True.
            subprocess.run(cmd, timeout=10)
        except (OSError, subprocess.SubprocessError) as e:  # noqa: BLE001
            self._send_json({"error": f"reveal failed: {e}"}, status=500)
            return
        if os.name == "nt":
            # explorer /select, opens/locates the window but, because this server
            # is a background process, Windows' foreground-lock keeps the new
            # Explorer window BEHIND the browser. Best-effort: pull the freshly
            # opened Explorer window to the front. Never fail the request on this.
            _win_bring_explorer_to_front()
        self._send_json({"ok": True})

    def _serve_file(self):
        # Prefer the built React app (web/dist/index.html); fall back to the
        # legacy single-file UI (legacy/index.html) if no build is present.
        dist_index = os.path.join(WEB_DIST, "index.html")
        path = dist_index if os.path.isfile(dist_index) else os.path.join(BASE_DIR, "legacy", "index.html")
        try:
            with open(path, "rb") as f:
                body = f.read()
        except FileNotFoundError:
            self._send_headers(404, "text/plain; charset=utf-8")
            self.wfile.write(b"no UI found (build web-react)")
            return
        self._send_headers(200, "text/html; charset=utf-8")
        self.wfile.write(body)

    def _serve_static(self, path: str):
        # Serve a static file from web/dist (assets, logos, favicon). Resolve the
        # path under WEB_DIST and reject anything that escapes it (traversal guard).
        rel = path.lstrip("/")
        full = os.path.normpath(os.path.join(WEB_DIST, rel))
        if not full.startswith(os.path.normpath(WEB_DIST) + os.sep) or not os.path.isfile(full):
            self._send_headers(404, "text/plain; charset=utf-8")
            self.wfile.write(b"not found")
            return
        ctype = (
            "application/javascript" if full.endswith(".js") else
            "text/css" if full.endswith(".css") else
            "image/svg+xml" if full.endswith(".svg") else
            "image/x-icon" if full.endswith(".ico") else
            "image/png" if full.endswith(".png") else
            "application/octet-stream"
        )
        with open(full, "rb") as f:
            body = f.read()
        self._send_headers(200, ctype + "; charset=utf-8", {"Cache-Control": "max-age=31536000"})
        self.wfile.write(body)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/skills/upload":
            self._handle_skill_upload()
            return
        if path == "/api/skills/delete":
            self._handle_skill_delete()
            return

        if path == "/api/skills/toggle":
            self._handle_skill_toggle()
            return
        if path == "/api/voice/transcribe":
            self._handle_voice_transcribe()
            return
        if path == "/api/voice/prewarm":
            self._handle_voice_prewarm()
            return
        if path == "/api/session/delete":
            self._handle_session_delete()
            return
        if path == "/api/session/stop":
            self._handle_session_stop()
            return
        if path == "/api/shell/approve":
            self._handle_shell_approve()
            return
        if path == "/api/file/reveal":
            self._handle_file_reveal()
            return
        if path == "/api/onboarding":
            self._handle_onboarding()
            return
        if path != "/api/chat":
            self._send_headers(404, "text/plain; charset=utf-8")
            self.wfile.write(b"not found")
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._send_headers(400, "text/plain; charset=utf-8")
            self.wfile.write(b"bad request")
            return

        message = (payload.get("message") or "").strip()
        session_id, session = _get_session(payload.get("session_id"))

        # Optional attached images (base64 data URLs or raw base64 from the web
        # composer). Decode to the workspace's uploads/ and pass the PATHS to send() — base64
        # never enters the persisted history.
        image_paths = _save_uploaded_images(payload.get("images") or [])

        if not message and not image_paths:
            self._send_headers(400, "text/plain; charset=utf-8")
            self.wfile.write(b"empty message")
            return

        # Start the turn in the BACKGROUND and return immediately. The turn appends
        # its events to the session's jsonl; the client polls /api/session/events.
        # This decouples a long turn from the HTTP connection (survives refresh /
        # network drop). The check-and-set of `running` is atomic under _START_LOCK
        # so two concurrent POSTs can't launch two turns on the same Conversation.
        with _START_LOCK:
            if session.get("running"):
                self._send_json({"session_id": session_id, "started": False, "reason": "busy"})
                return
            session["running"] = True
            cancel = threading.Event()
            session["cancel"] = cancel
            t = threading.Thread(target=_run_turn,
                                 args=(session_id, session, message, image_paths, cancel),
                                 daemon=True)
            session["thread"] = t
            t.start()
        self._send_json({"session_id": session_id, "started": True})

    def _sse(self, data: str):
        try:
            self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def _cleanup_asr():
    """Terminate the spawned ASR daemon at server exit (best-effort; it would
    otherwise self-exit within ASR_IDLE_TIMEOUT anyway)."""
    proc = _ASR_PROC
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass


def _port_in_use(port: int) -> bool:
    """True if something is LISTENing on `port` (stdlib-only: try to bind)."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return False
        except OSError:
            return True


def _port_owner_pid(port: int) -> int | None:
    """PID of the process LISTENing on `port`, or None. Used for idempotent
    startup: a stale server from a previous launch must be detected (and, with
    --restart, replaced) instead of silently stacking a second instance.

    Needs psutil for the PID; returns None if psutil is absent (the caller then
    treats the port as 'in use by unknown' and relies on _port_in_use)."""
    try:
        import psutil
    except ImportError:
        return None
    for c in psutil.net_connections(kind="inet"):
        if (c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN
                and c.pid):
            return c.pid
    return None


def _ensure_port_free(port: int, restart: bool) -> None:
    """Make `port` available, or exit. Default: refuse (a server is already up).
    With restart=True: terminate the holder (and its children, e.g. a spawned ASR
    daemon) so the new instance can bind. Mirrors the 35B daemon's port guard.

    psutil is OPTIONAL (the agent's hard dep is only `openai`). Without it we can
    still detect an occupied port (stdlib bind probe) and refuse; the kill-tree of
    --restart needs psutil, so we say so rather than failing to import at startup."""
    import sys
    if not _port_in_use(port):
        return
    pid = _port_owner_pid(port)   # None if psutil missing
    if not restart:
        print("=" * 60)
        who = f" (PID {pid})" if pid else ""
        print(f" A server is ALREADY running on http://127.0.0.1:{port}{who}.")
        print(" Not starting a second one. Use --restart to replace it,")
        print(" or stop it first.")
        print("=" * 60)
        sys.exit(0)
    try:
        import psutil
    except ImportError:
        print(f"[restart] port :{port} is in use but psutil is not installed, so "
              f"the existing process can't be auto-stopped. Stop it manually "
              f"(e.g. `pkill -f server.py`) and retry, or `pip install psutil`.")
        sys.exit(1)
    if pid is None:
        print(f"[restart] port :{port} is in use but its owner PID couldn't be "
              f"determined. Stop it manually and retry.")
        sys.exit(1)
    print(f"[restart] stopping existing server on :{port} (PID {pid}) ...")
    try:
        proc = psutil.Process(pid)
        victims = proc.children(recursive=True) + [proc]
        for p in victims:
            try:
                p.terminate()
            except psutil.NoSuchProcess:
                pass
        _, alive = psutil.wait_procs(victims, timeout=5)
        for p in alive:
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass
    except psutil.NoSuchProcess:
        pass
    # Wait for the OS to release the listening socket before we bind.
    for _ in range(20):
        if not _port_in_use(port):
            break
        time.sleep(0.25)


def main():
    import argparse
    import atexit
    atexit.register(_cleanup_asr)
    ap = argparse.ArgumentParser(description="mano-alto web server")
    ap.add_argument("--backend", choices=list(config.BACKENDS), default=None,
                    help="cloud (gateway) or stick (on-device M50). "
                         "Default: ~/.mano-alto/config.json, else cloud.")
    ap.add_argument("--wind", choices=["mock", "real"], default=None,
                    help="wind data source. Default: local config, else mock.")
    ap.add_argument("--quant", choices=["mock", "kronos"], default=None,
                    help="quant engine. Default: local config, else mock.")
    ap.add_argument("--restart", action="store_true",
                    help="if a server is already on the port, stop it first "
                         "(default: refuse and exit).")
    args = ap.parse_args()
    _ensure_port_free(PORT, restart=args.restart)
    config.apply_cli_overrides(wind=args.wind, quant=args.quant)
    r = set_backend(args.backend or config.BACKEND)

    # Wire the ASR<->vision device mutex: agent.py calls the pre-hook before any
    # image-bearing model call so the server can stop the ASR daemon (frees device
    # for the 35B visual encoder). CLI/REPL never set this, so they keep zero ASR
    # coupling. The post-hook (ASR restore) runs in _run_turn's finally directly.
    import agent
    agent._vision_pre_hook = _stop_asr_for_vision

    server = ThreadingHTTPServer((HOST, PORT), Handler)
    _shown = "127.0.0.1" if HOST in ("127.0.0.1", "localhost") else HOST
    print(f"Agent web UI on http://{_shown}:{PORT}  "
          f"(backend={r['backend']} model={r['model']}, "
          f"WIND_MODE={config.WIND_MODE}, QUANT_MODE={config.QUANT_MODE}, "
          f"sessions -> {store.SESSIONS_DIR})")
    if HOST == "0.0.0.0":
        print(f"  LAN access: from another device on the same WiFi, open "
              f"http://<this-machine-IP>:{PORT}  (⚠️ trusted networks only — the "
              f"agent can read local files & run shell).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down")
        server.shutdown()


if __name__ == "__main__":
    main()
