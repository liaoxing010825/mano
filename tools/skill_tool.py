"""skill tool — the bridge between the model and the skill system.

Two modes, both through this one tool (mirrors Claude Code's single Skill tool):

  1. Execute (preferred for data skills): call with `name` + `action` (+ `codes`).
     The skill's bundled executable runs with STRUCTURED args (no shell string to
     mis-quote) and returns the result in ONE step — fewer tool rounds, fewer
     failures than having the model assemble a shell command itself.

  2. Read docs (progressive disclosure): call with just `name`. Returns the full
     SKILL.md body so the model can learn the API/fields before acting.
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
        "data API to call) plus, often, a runnable action.",
        "",
        "Two ways to call:",
        "- To FETCH DATA / run the skill: pass `name` + `action` (+ `codes`). "
        "This runs the skill directly and returns the result in one step. "
        "Prefer this — do not reassemble the call as a shell command.",
        "- To read a skill's full instructions first: pass just `name`.",
        "",
        "Available skills:",
        get_roster() or "(none)",
    ]
    exec_skills = get_executable_skills()
    if exec_skills:
        lines.append("")
        lines.append("Runnable skills and their actions:")
        for s in exec_skills:
            acts = get_actions(s)
            lines.append(f"- {s}: action ∈ {{{', '.join(acts) or 'see docs'}}}; "
                         f"codes = stock codes like 600519.SH")
    return "\n".join(lines)


@register_tool(
    name="skill",
    summary="Use a skill: fetch data via its action, or load its instructions.",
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
                "description": "Action to run (e.g. market_data / consensus / "
                               "research_reports for wind). Omit to read the docs instead.",
            },
            "codes": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Stock codes for the action, e.g. ['600519.SH', '000858.SZ'].",
            },
            "args": {
                "type": "string",
                "description": "Optional free-form arguments when loading docs.",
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
    # Execute mode: an action was given and the skill is runnable.
    if action:
        if not has_executable(name):
            return (f"Error: skill '{name}' is not runnable (no executable). "
                    f"Call skill(name='{name}') to read its instructions instead.")
        valid = get_actions(name)
        if valid and action not in valid:
            return f"Error: unknown action '{action}' for skill '{name}'. Valid: {valid}"
        codes = args.get("codes", []) or []
        return run_executable(name, action, codes)

    # Doc mode: progressive disclosure.
    return get_body(name, args.get("args", ""))
