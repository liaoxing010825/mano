"""skill tool — the one bridge between the model and the skill system.

This is the single `skill` tool the model sees (mirrors Claude Code's single
Skill tool). It is a GENERIC bridge: it knows nothing about any specific skill.

Two modes:
  1. Execute: call with `name` + `action` + `params`. `params` is an arbitrary
     JSON object whose keys are defined by that skill's own SKILL.md. The skill's
     bundled executable runs with STRUCTURED args (`--action` + `--params <json>`)
     and validates/consumes its own params (e.g. wind verifies name+code pairs
     internally; a wrong code is refused there, not here).
  2. Read docs (progressive disclosure): call with just `name`. Returns the full
     SKILL.md body so the model can learn the params/actions before acting.

Adding a new skill (built-in or uploaded) requires NO change to this file.
"""
from skills import (
    get_actions,
    get_body,
    get_executable_skills,
    get_roster,
    get_skill_names,
    has_executable,
    has_skill,
    run_executable,
)
from tools.registry import register_tool


def _build_description() -> str:
    lines = [
        "Use a skill. A skill packages how to accomplish something (e.g. which "
        "data API to call or model to run) plus, often, a runnable action.",
        "",
        "Two ways to call:",
        "- To RUN the skill: pass `name` + `action` + `params`. `params` is a JSON "
        "object whose keys depend on the skill and action — read the skill's docs "
        "first (call with just `name`) if unsure which keys it expects. The skill "
        "validates its own params and returns a clear error (with the fix) when "
        "they are wrong; do not reassemble the call as a shell command.",
        "- To READ the docs: pass just `name` (progressive disclosure). The full "
        "SKILL.md body explains the actions and their params.",
        "",
        "Available skills:",
        get_roster() or "(none)",
    ]
    exec_skills = get_executable_skills()
    if exec_skills:
        lines.append("")
        lines.append("Runnable skills (load their docs for the params each action needs): "
                     + ", ".join(exec_skills))
    return "\n".join(lines)


@register_tool(
    name="skill",
    summary="Use a skill: run an action with params, or load its instructions.",
    description=_build_description(),
    parameters={
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "The skill to use. Available: " + ", ".join(get_skill_names()),
            },
            "action": {
                "type": "string",
                "description": "Action to run (the skill's docs list its actions). "
                               "Omit to read the docs instead.",
            },
            "params": {
                "type": "object",
                "description": "Action arguments as a JSON object. Keys depend on the "
                               "skill/action (see its docs), e.g. wind market_data takes "
                               '{"inputs":[{"name","code"}], "begin","end"}; kronos predict '
                               'takes {"inputs":[{"code","path"}], "pred_len"}.',
                "additionalProperties": True,
            },
            "args": {
                "type": "string",
                "description": "Optional free-form arguments when loading docs (omit action).",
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

    action = args.get("action")
    # Execute mode: an action was given.
    if action:
        if not has_executable(name):
            return (f"Error: skill '{name}' is not runnable (no executable). "
                    f"Call skill(name='{name}') to read its instructions instead.")
        # Validate against the skill's declared actions (generic metadata — the
        # bridge stays ignorant of what each action means).
        valid = get_actions(name)
        if valid and action not in valid:
            return f"Error: unknown action '{action}' for skill '{name}'. Valid: {valid}"
        params = args.get("params") or {}
        if not isinstance(params, dict):
            return "Error: `params` must be a JSON object."
        return run_executable(name, action, params)

    # Doc mode: progressive disclosure.
    return get_body(name, args.get("args", ""))
