"""Skill registry + loader — progressive disclosure (mirrors Claude Code).

A skill is a folder under skills/ containing a SKILL.md file:

    skills/
      wind/
        SKILL.md      # YAML frontmatter + markdown body

Progressive disclosure, the whole point:
  - At discovery, only the frontmatter (name + description) is read and shown to
    the model in the system prompt roster. Cheap on tokens.
  - The full markdown body is loaded lazily, only when the model invokes the
    skill via the `skill` tool. That body then enters the conversation.

This file is dependency-free (hand-rolled frontmatter parser) so the agent's
runtime stays minimal.
"""
import os

SKILLS_DIR = os.path.dirname(os.path.abspath(__file__))

# name -> {"description", "when_to_use", "path"}  (body NOT held in memory)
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
        _REGISTRY[name] = {
            "description": fm.get("description", ""),
            "when_to_use": fm.get("when-to-use", fm.get("when_to_use", "")),
            "path": skill_md,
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


# Discover on import.
_scan()
