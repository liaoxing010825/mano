#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""OpenAI <-> native (Qwen3.6) format adapters for the tau3 benchmark.

The inference engine (infer.engine.generate) already speaks the native Qwen3.6
tool-call dialect end-to-end:
  - tools rendered into the prompt by the chat template,
  - the model emits XML-ish <tool_call> blocks,
  - infer.toolcall parses them back into ToolCall(name, arguments: dict).

This module is the *wire-format* translation between that native shape and the
OpenAI Chat Completions schema that tau3 (via LiteLLM) speaks. It does NOT touch
the engine. Three functions:

  oai_tools_to_native(tools)        request : strip the {"type","function"} shell
  oai_messages_to_native(messages)  request : assistant tool_calls args str->dict
  native_result_to_oai(result, m)   response: ToolCall -> OpenAI tool_calls JSON

Key format facts (see tokenizer/chat_template.jinja and infer/toolcall.py):
  - The template renders each tool object via `tool | tojson` inside <tools>,
    so it wants the *inner* function object {name, description, parameters},
    NOT the OpenAI {"type":"function","function":{...}} wrapper.
  - The template, when re-rendering an assistant turn that has tool_calls
    (multi-step history), reads tool_call.function.{name} and
    tool_call.arguments|items -> arguments MUST be a dict, not a JSON string.
  - OpenAI puts tool-call arguments on the wire as a JSON *string*; we convert
    both directions.

NOTE: this is an archived snapshot (from houmo-m50/service-35b/openai_adapter.py)
kept with the quantization benchmark for reproducibility. The live copy runs from
service-35b/ alongside the full infer package + M50 driver.
"""
import json
import uuid


# ── request: tools ──────────────────────────────────────────────────────────
def oai_tools_to_native(tools):
    """OpenAI tool list -> native tool list the chat template expects.

    OpenAI: [{"type": "function", "function": {name, description, parameters}}]
    Native: [{name, description, parameters}]   (the inner object only)

    Returns None if there are no tools (so generate() takes its no-tools path).
    """
    if not tools:
        return None
    native = []
    for t in tools:
        if isinstance(t, dict) and t.get("type") == "function" and "function" in t:
            native.append(t["function"])
        else:
            # Already in the inner shape (or some other dialect) -> pass through.
            native.append(t)
    return native or None


# ── request: messages ───────────────────────────────────────────────────────
def oai_messages_to_native(messages):
    """OpenAI message list -> native message list for apply_chat_template.

    Only assistant messages carrying tool_calls need rewriting: OpenAI sends
    each call's arguments as a JSON *string*, but the chat template iterates
    `arguments | items`, so it needs a dict. `tool` and plain messages pass
    through unchanged (the template accepts {role:"tool", content}).
    """
    native = []
    for m in messages:
        # pydantic models -> dict; dicts -> shallow copy so we never mutate input
        md = m if isinstance(m, dict) else m.model_dump(exclude_none=True)
        md = dict(md)

        if md.get("role") == "assistant" and md.get("tool_calls"):
            md["tool_calls"] = [_oai_toolcall_to_native(tc) for tc in md["tool_calls"]]
        native.append(md)
    return native


def _oai_toolcall_to_native(tc):
    """One OpenAI tool_call -> shape the template understands (arguments=dict)."""
    tc = tc if isinstance(tc, dict) else tc.model_dump(exclude_none=True)
    fn = tc.get("function", {}) or {}
    args = fn.get("arguments", {})
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except (ValueError, TypeError):
            args = {}
    # Keep the OpenAI-ish nesting (function.{name,arguments}); the template at
    # chat_template.jinja:107 unwraps `tool_call.function` if present.
    return {
        "id": tc.get("id", ""),
        "type": "function",
        "function": {"name": fn.get("name", ""), "arguments": args},
    }


# ── response: native Result -> OpenAI chat.completion ───────────────────────
def native_result_to_oai(result, model, *, created, rid=None):
    """infer.engine.Result -> a standard OpenAI chat.completion dict.

    result.tool_calls is list[ToolCall(name, arguments: dict)]. OpenAI wants
    each as {"id","type":"function","function":{"name","arguments": JSON str}}.
    """
    rid = rid or uuid.uuid4().hex
    message = {"role": "assistant", "content": result.text or ""}

    if result.tool_calls:
        message["tool_calls"] = [
            {
                "id": f"call_{uuid.uuid4().hex[:24]}",
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(call.arguments, ensure_ascii=False),
                },
            }
            for call in result.tool_calls
        ]
        # OpenAI convention: content is null when the turn is purely tool calls.
        if not (result.text or "").strip():
            message["content"] = None

    finish = "tool_calls" if result.tool_calls else (result.finish_reason or "stop")

    return {
        "id": f"chatcmpl-{rid}",
        "object": "chat.completion",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
            "total_tokens": result.prompt_tokens + result.completion_tokens,
        },
    }
