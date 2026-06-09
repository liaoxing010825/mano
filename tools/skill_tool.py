"""skill tool — the one bridge between the model and the skill system.

This mirrors Claude Code's Skill tool: a single `skill` tool that takes just a
`name` (+ optional free-form `args`). Invoking a skill INJECTS its SKILL.md body
into the conversation (progressive disclosure) — the model then reads those
instructions and runs any bundled scripts itself via the `shell` tool, using the
commands documented in the SKILL.md. There is no structured action/params RPC:
the runtime never dispatches "actions". This matches how the model is trained to
think about skills, so it calls the tool correctly.

Adding a new skill (built-in or uploaded) requires NO change to this file.
"""
from skills import get_body, get_roster, get_skill_names, has_skill
from tools.registry import register_tool


def _build_description() -> str:
    lines = [
        "Load a skill's instructions. A skill packages how to accomplish "
        "something (e.g. which data API to call or model to run), often with "
        "bundled scripts.",
        "",
        "Calling skill(name=...) returns that skill's full instructions (its "
        "SKILL.md). Read them, then follow them — typically by running the "
        "skill's bundled scripts with the `shell` tool, using the exact commands "
        "the instructions give. Pass optional free-form `args` if the skill's "
        "docs ask for them.",
        "",
        "Available skills:",
        get_roster() or "(none)",
    ]
    return "\n".join(lines)


@register_tool(
    name="skill",
    summary="Load a skill's instructions (then follow them, running its scripts via shell).",
    description=_build_description(),
    parameters={
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "The skill to load. Available: " + ", ".join(get_skill_names()),
            },
            "args": {
                "type": "string",
                "description": "Optional free-form arguments passed into the skill's "
                               "instructions (substituted for $ARGUMENTS). Omit unless "
                               "the skill's docs call for it.",
            },
        },
        "required": ["name"],
    },
)
def tool_skill(args: dict) -> str:
    name = args.get("name", "")
    if not name:
        return f"Error: no skill name provided. Available: {get_skill_names()}"
    if not has_skill(name):
        return f"Error: skill '{name}' not found. Available: {get_skill_names()}"
    return get_body(name, args.get("args", ""))
