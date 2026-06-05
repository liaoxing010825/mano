"""skill tool — the bridge between the model and the skill system.

Two modes, both through this one tool (mirrors Claude Code's single Skill tool):

  1. Execute (preferred for data skills): call with `name` + `action` + `inputs`,
     where inputs is a list of {name, code} pairs. The skill's bundled executable
     runs with STRUCTURED args (no shell string to mis-quote) and VERIFIES each
     name<->code pair against the securities table before fetching. One step,
     and a wrong code is refused (not silently fetched).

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

# Actions that operate on securities and therefore require verified name+code
# pairs. Other actions (e.g. realtime, fundamentals) take no inputs.
_NO_INPUT_ACTIONS = {"realtime", "fundamentals"}
# Lookup actions that take a free-text query instead of inputs.
_QUERY_ACTIONS = {"resolve"}


def _build_description() -> str:
    lines = [
        "Use a skill. A skill packages how to accomplish something (e.g. which "
        "data API to call) plus, often, a runnable action.",
        "",
        "Two ways to call:",
        "- To FETCH DATA / run the skill: pass `name` + `action` + `inputs`. "
        "`inputs` is a list of {name, code} pairs (the stock's name AND its code). "
        "The skill verifies each name<->code pair against the securities table and "
        "only fetches verified ones — a wrong code is refused with the correct one "
        "echoed back, so you can retry. Do not reassemble the call as a shell command.",
        "- If unsure of a code, you may still pass your best guess; if it is wrong "
        "the tool returns the correct code. Or read the docs first (pass just `name`).",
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
                         f"inputs = [{{name, code}}] e.g. [{{\"name\":\"贵州茅台\",\"code\":\"600519.SH\"}}]")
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
                "description": "Action to run (e.g. market_data / valuation / consensus "
                               "for wind). Omit to read the docs instead.",
            },
            "inputs": {
                "type": "array",
                "description": "Securities to fetch, each as {name, code}. The pair is "
                               "verified before fetching. Not needed for realtime/fundamentals.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Stock name, e.g. 贵州茅台."},
                        "code": {"type": "string", "description": "Wind code, e.g. 600519.SH."},
                    },
                    "required": ["name", "code"],
                },
            },
            "query": {
                "type": "string",
                "description": "For lookup actions (resolve): a partial/full name or "
                               "code to search the securities table, e.g. '茅台' or '603168'.",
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
        query = args.get("query", "") or ""
        pairs = args.get("inputs", []) or []
        # wind has specific arg contracts per action; enforce them for good errors.
        if name == "wind":
            if action in _QUERY_ACTIONS:
                if not query:
                    return f"Error: action '{action}' needs a `query` (name or code to look up)."
                return run_executable(name, action, query=query)
            if action in _NO_INPUT_ACTIONS:
                return run_executable(name, action, None)
            if not pairs:
                return (f"Error: action '{action}' needs `inputs` as [{{name, code}}] pairs, "
                        f'e.g. [{{"name":"贵州茅台","code":"600519.SH"}}].')
            return run_executable(name, action, pairs)
        # Generic uploaded skill: pass through whatever args the model supplied.
        return run_executable(name, action, pairs or None, query=query)

    # Doc mode: progressive disclosure.
    return get_body(name, args.get("args", ""))
