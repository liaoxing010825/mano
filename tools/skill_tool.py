"""skill tool — the bridge between the model and the skill system.

Mirrors Claude Code's single `Skill` tool: the model invokes a skill by name,
and this tool returns that skill's full SKILL.md body as the tool result. That
body then enters the conversation, so the model can follow its instructions
(using the other tools like shell). This is the progressive-disclosure step —
skill bodies cost nothing until invoked.
"""
from skills import get_body, get_roster, get_skill_names
from tools.registry import register_tool


@register_tool(
    name="skill",
    summary="Load a skill's instructions on demand (e.g. how to use a data source / API).",
    description=(
        "Load the full instructions for a named skill. A skill is a reference "
        "guide for how to accomplish something (e.g. which API to call and how). "
        "Only skill names and short descriptions are shown up front; call this "
        "tool to pull in a skill's complete instructions when you need them, then "
        "follow them using your other tools.\n"
        "Available skills:\n" + (get_roster() or "(none)")
    ),
    parameters={
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "The skill to load. Available: " + ", ".join(get_skill_names()),
            },
            "args": {
                "type": "string",
                "description": "Optional arguments passed to the skill.",
            },
        },
        "required": ["name"],
    },
)
def tool_skill(args: dict) -> str:
    name = args.get("name", "")
    skill_args = args.get("args", "")
    if not name:
        return f"Error: no skill name provided. Available: {get_skill_names()}"
    return get_body(name, skill_args)
