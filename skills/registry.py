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

# Timeout for a skill's executable (seconds).
_EXEC_TIMEOUT = 60

# name -> {"description", "when_to_use", "path", "executable", "actions"}
_REGISTRY: dict[str, dict] = {}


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


def _scan() -> None:
    """Discover skills: read each skills/*/SKILL.md frontmatter into the registry."""
    _REGISTRY.clear()
    for entry in sorted(os.listdir(SKILLS_DIR)):
        skill_dir = os.path.join(SKILLS_DIR, entry)
        skill_md = os.path.join(skill_dir, "SKILL.md")
        if not os.path.isfile(skill_md):
            continue
        with open(skill_md, "r", encoding="utf-8") as f:
            fm, _ = _parse_frontmatter(f.read())
        name = fm.get("name", entry)
        # Optional executable: a script in the skill dir the skill tool can run
        # directly with structured args (frontmatter `executable: fetch.py`).
        exe = fm.get("executable", "")
        exe_path = os.path.join(skill_dir, exe) if exe else ""
        # Optional `actions:` lists the valid --action values, for the tool schema.
        actions = [a.strip() for a in fm.get("actions", "").split(",") if a.strip()]
        _REGISTRY[name] = {
            "description": fm.get("description", ""),
            "when_to_use": fm.get("when-to-use", fm.get("when_to_use", "")),
            "path": skill_md,
            "executable": exe_path,
            "actions": actions,
        }


def get_skill_names() -> list[str]:
    return list(_REGISTRY.keys())


def has_skill(name: str) -> bool:
    return name in _REGISTRY


def get_roster() -> str:
    """One-line-per-skill roster for the system prompt (names + descriptions only).

    Returns empty string when no skills exist, so the prompt can omit the section.
    """
    lines = []
    for name, meta in _REGISTRY.items():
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


def run_executable(name: str, action: str, pairs: list | None = None,
                   query: str = "") -> str:
    """Run a skill's bundled executable with STRUCTURED args.

    Uses a subprocess argument list (never a shell string), so there is no command
    string for the model to mis-quote — the reliability win over having the model
    assemble a `shell` command itself.

    Convention: the executable takes `--action <action>` and either
    `--pairs <json>` (list of {"name","code"} for securities, verified before
    fetch) or `--query <text>` (for lookup actions like resolve).
    """
    meta = _REGISTRY.get(name)
    if not meta or not meta.get("executable"):
        return f"Error: skill '{name}' has no executable."
    exe = meta["executable"]
    if not os.path.isfile(exe):
        return f"Error: skill executable not found: {exe}"

    cmd = [sys.executable, exe, "--action", action]
    if pairs:
        cmd += ["--pairs", json.dumps(pairs, ensure_ascii=False)]
    if query:
        cmd += ["--query", query]
    # Force the child to emit UTF-8 stdout (its prints contain Chinese). Without
    # this, a Windows GBK console locale makes the child's print() fail or the
    # parent's pipe decode crash — both leave the model with empty/garbled output.
    child_env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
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
