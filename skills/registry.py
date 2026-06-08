"""Skill registry + loader — progressive disclosure (mirrors Claude Code).

A skill is a folder under skills/ containing a SKILL.md file, optionally plus a
bundled executable script:

    skills/
      wind/
        SKILL.md      # YAML frontmatter + markdown body
        fetch.py      # optional executable (declared via `executable:` frontmatter)

Two ways to use a skill:
  - Read its docs (progressive disclosure): only frontmatter (name + description)
    sits in the system prompt; the full body loads lazily when invoked. Cheap.
  - Execute it directly: if the skill declares an `executable`, the skill tool can
    run it with STRUCTURED args (subprocess list, never a shell string) and return
    the result in one step — fewer tool rounds, no shell-quoting failures.

This file is dependency-free (hand-rolled frontmatter parser) so the agent's
runtime stays minimal.
"""
import json
import os
import subprocess
import sys

SKILLS_DIR = os.path.dirname(os.path.abspath(__file__))
# User-installed skills (uploaded via the web UI) live outside the repo so they
# are not version-controlled and survive across checkouts.
USER_SKILLS_DIR = os.path.join(os.path.expanduser("~"), ".mano-alto", "skills")
# Per-skill enabled state (the "skill marketplace" toggles). A global on/off map
# shared across sessions and surviving restarts. Absent key => enabled (so new /
# built-in skills default ON). Only DISABLED skills need an explicit entry.
_ENABLED_FILE = os.path.join(os.path.expanduser("~"), ".mano-alto", "skills_enabled.json")

# Timeout for a skill's executable (seconds).
_EXEC_TIMEOUT = 60

# name -> {"description", "when_to_use", "path", "executable", "actions", "source", "enabled"}
_REGISTRY: dict[str, dict] = {}


def _load_enabled() -> dict:
    """Load the {name: bool} enabled map. Missing/corrupt file -> empty (all on)."""
    try:
        with open(_ENABLED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def _save_enabled(enabled: dict) -> None:
    """Persist the {name: bool} enabled map (best-effort, creates parent dir)."""
    os.makedirs(os.path.dirname(_ENABLED_FILE), exist_ok=True)
    with open(_ENABLED_FILE, "w", encoding="utf-8") as f:
        json.dump(enabled, f, ensure_ascii=False, indent=2)


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split a SKILL.md into (frontmatter dict, body markdown).

    Supports a minimal YAML subset: `key: value` lines between leading `---`
    fences. No nested structures (not needed for skill metadata).
    """
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    raw_fm = text[3:end].strip()
    body = text[end + 4:].lstrip("\n")

    fm: dict = {}
    for line in raw_fm.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        fm[key.strip()] = value.strip().strip('"').strip("'")
    return fm, body


def _scan_dir(base: str, source: str, enabled: dict) -> None:
    """Register every <base>/<entry>/SKILL.md. Skips a skill whose name is already
    registered (built-in scanned first, so it wins on clash — protects core skills
    like wind from being shadowed by an upload)."""
    if not os.path.isdir(base):
        return
    for entry in sorted(os.listdir(base)):
        skill_dir = os.path.join(base, entry)
        skill_md = os.path.join(skill_dir, "SKILL.md")
        if not os.path.isfile(skill_md):
            continue
        with open(skill_md, "r", encoding="utf-8") as f:
            fm, _ = _parse_frontmatter(f.read())
        name = fm.get("name", entry)
        if name in _REGISTRY:
            continue  # earlier source wins
        exe = fm.get("executable", "")
        exe_path = os.path.join(skill_dir, exe) if exe else ""
        actions = [a.strip() for a in fm.get("actions", "").split(",") if a.strip()]
        _REGISTRY[name] = {
            "description": fm.get("description", ""),
            "when_to_use": fm.get("when-to-use", fm.get("when_to_use", "")),
            "path": skill_md,
            "executable": exe_path,
            "actions": actions,
            "source": source,
            "enabled": enabled.get(name, True),  # absent => on
        }


def _scan() -> None:
    """Discover skills from the built-in dir, then the user dir."""
    _REGISTRY.clear()
    enabled = _load_enabled()
    _scan_dir(SKILLS_DIR, "builtin", enabled)   # built-in first -> wins on name clash
    _scan_dir(USER_SKILLS_DIR, "user", enabled)


def rescan() -> None:
    """Reload the registry from disk (after a skill is uploaded)."""
    _scan()


def delete_user_skill(name: str) -> tuple[bool, str]:
    """Delete a user-installed skill (~/.mano-alto/skills/<name>), then rescan.

    Only user skills can be removed; built-in skills are protected. Returns
    (ok, message).
    """
    import shutil
    meta = _REGISTRY.get(name)
    if meta and meta.get("source") == "builtin":
        return False, f"'{name}' is a built-in skill and cannot be deleted"
    target = os.path.join(USER_SKILLS_DIR, name)
    if not os.path.isdir(target):
        return False, f"user skill '{name}' not found"
    shutil.rmtree(target)
    # Drop any stale enabled entry so a future skill reusing the name defaults on.
    enabled = _load_enabled()
    if name in enabled:
        del enabled[name]
        _save_enabled(enabled)
    _scan()
    return True, f"deleted '{name}'"


def is_enabled(name: str) -> bool:
    return _REGISTRY.get(name, {}).get("enabled", True)


def set_enabled(name: str, value: bool) -> tuple[bool, str]:
    """Toggle a skill on/off globally and persist it. Returns (ok, message)."""
    if name not in _REGISTRY:
        return False, f"skill '{name}' not found"
    enabled = _load_enabled()
    enabled[name] = bool(value)
    _save_enabled(enabled)
    _REGISTRY[name]["enabled"] = bool(value)
    return True, f"{'enabled' if value else 'disabled'} '{name}'"


def get_skill_names() -> list[str]:
    return list(_REGISTRY.keys())


def list_skills() -> list[dict]:
    """Summaries for the UI: name, description, source, runnable, enabled."""
    return [
        {"name": n, "description": m["description"], "source": m.get("source", "builtin"),
         "runnable": bool(m.get("executable")), "actions": m.get("actions", []),
         "enabled": m.get("enabled", True)}
        for n, m in _REGISTRY.items()
    ]


def has_skill(name: str) -> bool:
    return name in _REGISTRY


def get_roster() -> str:
    """One-line-per-skill roster for the system prompt (names + descriptions only).

    Only ENABLED skills are listed — this is the injection gate behind the
    marketplace toggles. Returns empty string when none are enabled, so the
    prompt can omit the section entirely.
    """
    lines = []
    for name, meta in _REGISTRY.items():
        if not meta.get("enabled", True):
            continue
        desc = meta["description"]
        if meta["when_to_use"]:
            desc = f"{desc} (use when: {meta['when_to_use']})"
        lines.append(f"- {name}: {desc}")
    return "\n".join(lines)


def get_body(name: str, args: str = "") -> str:
    """Load a skill's full body on demand (the progressive-disclosure step).

    Substitutes ${SKILL_DIR} and $ARGUMENTS so a skill can reference its own
    bundled files and the caller's arguments.
    """
    if name not in _REGISTRY:
        return f"Error: skill '{name}' not found. Available: {get_skill_names()}"
    path = _REGISTRY[name]["path"]
    with open(path, "r", encoding="utf-8") as f:
        _, body = _parse_frontmatter(f.read())
    body = body.replace("${SKILL_DIR}", os.path.dirname(path))
    body = body.replace("$ARGUMENTS", args)
    return body


def has_executable(name: str) -> bool:
    return bool(_REGISTRY.get(name, {}).get("executable"))


def get_actions(name: str) -> list[str]:
    return _REGISTRY.get(name, {}).get("actions", [])


def get_executable_skills() -> list[str]:
    return [n for n, m in _REGISTRY.items() if m.get("executable")]


def _project_data_dir() -> str:
    """Absolute path to the project's data/ workspace (sibling of skills/)."""
    return os.path.join(os.path.dirname(SKILLS_DIR), "data")


def run_executable(name: str, action: str, params: dict | None = None) -> str:
    """Run a skill's bundled executable with STRUCTURED args.

    Uses a subprocess argument list (never a shell string), so there is no command
    string for the model to mis-quote — the reliability win over having the model
    assemble a `shell` command itself.

    Generic contract: the executable takes `--action <action>` and `--params
    <json>`, where params is an arbitrary JSON object whose keys are defined by
    that skill's own SKILL.md (e.g. wind uses inputs/query/begin/end, kronos uses
    path/inputs/pred_len). The core never interprets the keys — each skill's
    script validates and consumes its own params. This keeps the registry and the
    skill tool ignorant of any specific skill.
    """
    meta = _REGISTRY.get(name)
    if not meta or not meta.get("executable"):
        return f"Error: skill '{name}' has no executable."
    exe = meta["executable"]
    if not os.path.isfile(exe):
        return f"Error: skill executable not found: {exe}"

    cmd = [sys.executable, exe, "--action", action]
    if params:
        cmd += ["--params", json.dumps(params, ensure_ascii=False)]
    # Force the child to emit UTF-8 stdout (its prints contain Chinese). Without
    # this, a Windows GBK console locale makes the child's print() fail or the
    # parent's pipe decode crash — both leave the model with empty/garbled output.
    # Also pass MANO_ALTO_DATA so a skill installed OUTSIDE the repo (an upload in
    # ~/.mano-alto/skills/) can still locate the project's data/ workspace instead
    # of guessing from its own path.
    child_env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    child_env.setdefault("MANO_ALTO_DATA", _project_data_dir())
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=_EXEC_TIMEOUT,
            env=child_env,
        )
    except subprocess.TimeoutExpired:
        return f"Error: skill '{name}' executable timed out ({_EXEC_TIMEOUT}s)"
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0 and not out:
        return f"Error: skill '{name}' executable failed: {err or 'exit ' + str(proc.returncode)}"
    return out if out else (err or "(no output)")


# Discover on import.
_scan()
