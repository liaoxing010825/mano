"""tools package — importing a tool module here registers it.

To add a tool: create tools/xxx_tool.py with an @register_tool-decorated function,
then add one import line below. The agent loop needs no changes.
"""
from tools.registry import (  # noqa: F401
    dispatch,
    dispatch_stream,
    get_roster,
    get_schemas,
    get_tool_names,
    has_stream,
    has_tool,
    register_tool,
)

# Import to register (order determines schema order in the list).
from tools import shell_tool  # noqa: F401, E402
from tools import skill_tool  # noqa: F401, E402
from tools import view_image  # noqa: F401, E402

__all__ = [
    "dispatch",
    "dispatch_stream",
    "get_roster",
    "get_schemas",
    "get_tool_names",
    "has_stream",
    "has_tool",
    "register_tool",
]
