"""skills package — progressive-disclosure skill system.

Skills live as skills/<name>/SKILL.md. The registry scans them on import.
See registry.py for the loading/disclosure mechanics.
"""
from skills.registry import (  # noqa: F401
    get_body,
    get_roster,
    get_skill_names,
    has_skill,
)

__all__ = ["get_body", "get_roster", "get_skill_names", "has_skill"]
