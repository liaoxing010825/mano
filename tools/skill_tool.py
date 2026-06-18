"""skill tool — the one bridge between the model and the skill system.

This mirrors Claude Code's Skill tool: a single `skill` tool that takes a `name`
(+ optional `args`). Invoking a skill INJECTS its SKILL.md body into the
conversation (progressive disclosure) — the model then reads those instructions
and runs any bundled scripts itself via the `shell` tool, using the commands
documented in the SKILL.md. There is no structured action/params RPC: the runtime
never dispatches "actions". This matches how the model is trained to think about
skills, so it calls the tool correctly.

The `args` parameter follows Claude Code's argument model: a skill declares an
`argument-hint` in its frontmatter, which is shown in the roster so the model
knows — before invoking — whether/what to pass; args substitute into the body's
$ARGUMENTS / $name placeholders. When NO enabled skill declares an argument-hint,
the `args` parameter is omitted from the schema entirely, so the model is never
offered an argument it cannot meaningfully fill (avoids junk like
args="贵州茅台 600519.SH").

Adding a new skill (built-in or uploaded) requires NO change to this file.
"""
from skills import (
    any_enabled_takes_args,
    get_body,
    get_skill_names,
    has_skill,
)
from tools.registry import register_tool


# STATIC description — deliberately lists NO skills. The skill roster lives ONCE,
# in the system prompt's "## Skills" section (see prompts.py); duplicating it here
# would (a) ship the same list twice in every request and (b) make this tool's
# description vary with what's installed/enabled, defeating prompt caching of the
# tool schema. This mirrors Claude Code's Skill tool, whose description says
# "Available skills are listed in ... the conversation" and never inlines them.
def _build_description() -> str:
    lines = [
        "Load a skill's instructions. A skill packages how to accomplish "
        "something (e.g. which data API to call or model to run), often with "
        "bundled scripts.",
        "",
        "Calling skill(name=...) returns that skill's full instructions (its "
        "SKILL.md). Read them, then follow them — typically by running the "
        "skill's bundled scripts with the `shell` tool, using the exact commands "
        "the instructions give.",
        "",
        "The available skills (with one-line descriptions) are listed in the "
        "\"## Skills\" section of the system prompt. Load one when its description "
        "matches the task.",
    ]
    if any_enabled_takes_args():
        lines.append(
            "Only pass `args` when a skill's roster entry shows an (args: ...) "
            "hint; most skills take no args and you should omit it."
        )
    return "\n".join(lines)


def _build_parameters() -> dict:
    props = {
        "name": {
            "type": "string",
            "description": "The skill to load — one of the names listed in the "
                           "system prompt's \"## Skills\" section.",
        },
    }
    # Only offer `args` if some enabled skill actually declares an argument-hint.
    if any_enabled_takes_args():
        props["args"] = {
            "type": "string",
            "description": "Optional. Only for skills whose roster entry shows an "
                           "(args: <hint>) marker — pass values in that hint's "
                           "shape (substituted into the skill's $ARGUMENTS / $name "
                           "placeholders). Omit for skills with no args hint.",
        }
    return {"type": "object", "properties": props, "required": ["name"]}


@register_tool(
    name="skill",
    summary="Load a skill's instructions (then follow them, running its scripts via shell).",
    description=_build_description(),
    parameters=_build_parameters(),
)
def tool_skill(args: dict) -> str:
    name = args.get("name", "")
    if not name:
        return f"Error: no skill name provided. Available: {get_skill_names()}"
    if not has_skill(name):
        return f"Error: skill '{name}' not found. Available: {get_skill_names()}"
    return get_body(name, args.get("args", ""))
