"""skills package — progressive-disclosure skill system.

Skills live as skills/<name>/SKILL.md (optionally + a bundled executable), both
in the built-in skills/ dir and the user dir ~/.mano-alto/skills/ (uploads).
The registry scans them on import. See registry.py for the loading/disclosure
and direct-execution mechanics.
"""
from skills.registry import (  # noqa: F401
    USER_SKILLS_DIR,
    delete_user_skill,
    get_actions,
    get_body,
    get_executable_skills,
    get_roster,
    get_skill_names,
    has_executable,
    has_skill,
    is_enabled,
    list_skills,
    rescan,
    run_executable,
    set_enabled,
)

__all__ = [
    "USER_SKILLS_DIR",
    "delete_user_skill",
    "get_actions",
    "get_body",
    "get_executable_skills",
    "get_roster",
    "get_skill_names",
    "has_executable",
    "has_skill",
    "is_enabled",
    "list_skills",
    "rescan",
    "run_executable",
    "set_enabled",
]
