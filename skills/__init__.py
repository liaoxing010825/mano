"""skills package — progressive-disclosure skill system.

Skills live as skills/<name>/SKILL.md (+ optional bundled scripts), both in the
built-in skills/ dir and the user dir ~/.mano-alto/skills/ (uploads). The registry
scans them on import. Invoking a skill injects its SKILL.md body into the
conversation; the model runs any bundled scripts via the shell tool, following the
commands documented in that body. See registry.py for the loading mechanics.
"""
from skills.registry import (  # noqa: F401
    DEFAULT_TAG,
    USER_SKILLS_DIR,
    any_enabled_takes_args,
    delete_user_skill,
    enabled_skill_names,
    get_argument_hint,
    get_body,
    get_roster,
    get_skill_names,
    has_skill,
    is_enabled,
    list_skills,
    rescan,
    set_enabled,
    set_tag,
)

__all__ = [
    "DEFAULT_TAG",
    "USER_SKILLS_DIR",
    "any_enabled_takes_args",
    "delete_user_skill",
    "enabled_skill_names",
    "get_argument_hint",
    "get_body",
    "get_roster",
    "get_skill_names",
    "has_skill",
    "is_enabled",
    "list_skills",
    "rescan",
    "set_enabled",
    "set_tag",
]
