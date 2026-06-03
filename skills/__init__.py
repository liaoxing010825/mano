"""skills package — progressive-disclosure skill system.

Skills live as skills/<name>/SKILL.md (optionally + a bundled executable).
The registry scans them on import. See registry.py for the loading/disclosure
and direct-execution mechanics.
"""
from skills.registry import (  # noqa: F401
    get_actions,
    get_body,
    get_executable_skills,
    get_roster,
    get_skill_names,
    has_executable,
    has_skill,
    run_executable,
)

__all__ = [
    "get_actions",
    "get_body",
    "get_executable_skills",
    "get_roster",
    "get_skill_names",
    "has_executable",
    "has_skill",
    "run_executable",
]
