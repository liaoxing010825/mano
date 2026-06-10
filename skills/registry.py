"""Skill registry + loader — progressive disclosure (mirrors Claude Code).

A skill is a folder under skills/ containing a SKILL.md file, optionally plus
bundled scripts:

    skills/
      wind/
        SKILL.md         # YAML frontmatter (name + description) + markdown body
        scripts/fetch.py # bundled script, invoked by the model via the shell tool

How a skill is used (mirrors Claude Code's Skill tool):
  - The frontmatter (name + description) sits in the system prompt (cheap).
  - When the model invokes the skill, its full SKILL.md body is injected into the
    conversation (progressive disclosure). The body documents how to run any
    bundled scripts; the model runs them itself via the `shell` tool. The runtime
    does NOT dispatch structured "actions" — a skill is instructions + scripts.

This file is dependency-free (hand-rolled frontmatter parser) so the agent's
runtime stays minimal.
"""
import json
import os
import re

SKILLS_DIR = os.path.dirname(os.path.abspath(__file__))
# User-installed skills (uploaded via the web UI) live outside the repo so they
# are not version-controlled and survive across checkouts.
USER_SKILLS_DIR = os.path.join(os.path.expanduser("~"), ".mano-alto", "skills")
# Per-skill enabled state (the "skill marketplace" toggles). A global on/off map
# shared across sessions and surviving restarts. Absent key => enabled (so new /
# built-in skills default ON). Only DISABLED skills need an explicit entry.
_ENABLED_FILE = os.path.join(os.path.expanduser("~"), ".mano-alto", "skills_enabled.json")

# name -> {"description", "when_to_use", "path", "source", "enabled"}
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
        # Argument metadata (mirrors Claude Code): `argument-hint` is shown to the
        # model BEFORE it invokes the skill (so it knows whether/what to pass as
        # args); `arguments` names positional args for $name substitution.
        arg_names = [a for a in (fm.get("arguments", "") or "").replace(",", " ").split()
                     if a and not a.isdigit()]
        _REGISTRY[name] = {
            "description": fm.get("description", ""),
            "when_to_use": fm.get("when-to-use", fm.get("when_to_use", "")),
            "argument_hint": fm.get("argument-hint", fm.get("argument_hint", "")),
            "argument_names": arg_names,
            "path": skill_md,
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
         "enabled": m.get("enabled", True)}
        for n, m in _REGISTRY.items()
    ]


def has_skill(name: str) -> bool:
    return name in _REGISTRY


def get_roster() -> str:
    """One-line-per-skill roster for the system prompt.

    Each line is `- name: description [(use when: ...)] [(args: hint)]`. The
    argument-hint is included so the model knows — BEFORE invoking — whether a
    skill takes args and in what shape (mirrors Claude Code). Only ENABLED skills
    are listed (the marketplace gate); empty string when none are enabled.
    """
    lines = []
    for name, meta in _REGISTRY.items():
        if not meta.get("enabled", True):
            continue
        desc = meta["description"]
        if meta["when_to_use"]:
            desc = f"{desc} (use when: {meta['when_to_use']})"
        if meta.get("argument_hint"):
            desc = f"{desc} (args: {meta['argument_hint']})"
        lines.append(f"- {name}: {desc}")
    return "\n".join(lines)


def get_argument_hint(name: str) -> str:
    return _REGISTRY.get(name, {}).get("argument_hint", "")


def any_enabled_takes_args() -> bool:
    """True if any ENABLED skill declares an argument-hint. When none do, the
    skill tool can drop the `args` parameter entirely so the model is never even
    offered something it can't use."""
    return any(m.get("argument_hint") for m in _REGISTRY.values()
               if m.get("enabled", True))


def _substitute_arguments(body: str, args: str, arg_names: list) -> str:
    """Substitute argument placeholders in a skill body (mirrors Claude Code).

    Supports $name (positional, by frontmatter `arguments` order), $ARGUMENTS[i]
    and $i (indexed), and $ARGUMENTS (the full string). If args was given but the
    body has NO placeholder, append it as a trailing line so the model still sees
    what it passed (instead of silently dropping it).
    """
    if not args:
        return body.replace("$ARGUMENTS", "")
    parts = args.split()
    original = body
    for i, nm in enumerate(arg_names):
        val = parts[i] if i < len(parts) else ""
        body = re.sub(rf"\${re.escape(nm)}(?![\[\w])", val, body)
    body = re.sub(r"\$ARGUMENTS\[(\d+)\]",
                  lambda m: parts[int(m.group(1))] if int(m.group(1)) < len(parts) else "", body)
    body = re.sub(r"\$(\d+)(?!\w)",
                  lambda m: parts[int(m.group(1))] if int(m.group(1)) < len(parts) else "", body)
    body = body.replace("$ARGUMENTS", args)
    if body == original:  # no placeholder consumed the args — surface them anyway
        body = f"{body}\n\nARGUMENTS: {args}"
    return body


def get_body(name: str, args: str = "") -> str:
    """Load a skill's full body on demand (the progressive-disclosure step).

    Substitutes ${SKILL_DIR} (the skill's own dir) and the argument placeholders
    ($name / $ARGUMENTS / $i — see _substitute_arguments).
    """
    if name not in _REGISTRY:
        return f"Error: skill '{name}' not found. Available: {get_skill_names()}"
    meta = _REGISTRY[name]
    path = meta["path"]
    with open(path, "r", encoding="utf-8") as f:
        _, body = _parse_frontmatter(f.read())
    # The shell tool runs commands through bash on every platform (see
    # config.SHELL_EXECUTABLE), so ${SKILL_DIR} must expand to a bash-safe path.
    # A native Windows path (C:\Users\...) would have its backslashes eaten as
    # escapes ("C:Usersmlamp..."), so emit forward slashes — valid for both bash
    # and Python/uv on Windows.
    skill_dir = os.path.dirname(path).replace("\\", "/")
    body = body.replace("${SKILL_DIR}", skill_dir)
    body = _substitute_arguments(body, args, meta.get("argument_names", []))
    return body


# Discover on import.
_scan()
