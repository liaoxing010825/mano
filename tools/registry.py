"""Tool registry — the core of extensibility.

Design (mirrors Claude Code's Tool interface, adapted for a weaker local model):
  - `summary`     : a one-line label, injected into the system prompt's tool roster.
  - `description` : detailed usage guidance, placed in the OpenAI function schema's
                    `description` field. This is where per-tool strategy lives
                    (e.g. shell's "prefer grep/head over cat"), NOT the system prompt.
  - `parameters`  : JSON Schema for the tool's arguments.

Adding a tool = write one `@register_tool`-decorated function in its own file and
import it in tools/__init__.py. The agent loop never changes. Skills and MCP
proxies are just tools registered the same way.
"""
from typing import Callable

# name -> {"summary", "schema", "handler"}
_REGISTRY: dict[str, dict] = {}


def register_tool(name: str, summary: str, description: str, parameters: dict,
                  stream: Callable | None = None) -> Callable:
    """Decorator that registers a function as a tool.

    The decorated function has signature (args: dict) -> str; its return value
    is the tool_result text handed back to the model.

    `stream` (optional) is a generator `(args, cancel) -> yields (kind, *payload)`
    that a tool may provide to emit incremental output while running. Tools that
    set it can be driven via dispatch_stream(); tools that don't are unchanged
    (dispatch() keeps its -> str contract). Only the shell tool opts in.
    """
    def decorator(fn: Callable[[dict], str]) -> Callable[[dict], str]:
        if name in _REGISTRY:
            raise ValueError(f"tool '{name}' already registered (name clash)")
        _REGISTRY[name] = {
            "summary": summary,
            "schema": {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": parameters,
                },
            },
            "handler": fn,
            "stream": stream,
        }
        return fn
    return decorator


def get_schemas() -> list[dict]:
    """All registered tool schemas, passed as the `tools` param to the model."""
    return [entry["schema"] for entry in _REGISTRY.values()]


def get_roster() -> str:
    """One-line-per-tool roster, injected into the system prompt.

    Content comes from each tool's own `summary`, so the prompt never hardcodes
    the tool list — it reflects whatever is currently registered.
    """
    return "\n".join(f"- {name}: {entry['summary']}" for name, entry in _REGISTRY.items())


def get_tool_names() -> list[str]:
    return list(_REGISTRY.keys())


def has_tool(name: str) -> bool:
    return name in _REGISTRY


def dispatch(name: str, args: dict) -> str:
    """Run a tool and return its result text. Caller validates name existence."""
    return _REGISTRY[name]["handler"](args)


def has_stream(name: str) -> bool:
    """True if the tool provides a streaming handler (dispatch_stream-capable)."""
    return bool(_REGISTRY.get(name, {}).get("stream"))


def dispatch_stream(name: str, args: dict, cancel=None):
    """Drive a tool's streaming handler. Generator yielding (kind, *payload):
      ("progress", text)  — incremental output (UI only)
      ("result", text)    — the final result string (model-facing, like dispatch)
    Caller must have checked has_stream(name). `cancel` is an optional
    threading.Event the handler may observe to abort early."""
    return _REGISTRY[name]["stream"](args, cancel)
