#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""Parse Qwen3.6 native tool-call output into structured calls.

The Qwen3.6 chat template emits tool calls in an XML-ish form (NOT JSON):

    <tool_call>
    <function=get_weather>
    <parameter=location>
    Beijing
    </parameter>
    <parameter=days>
    3
    </parameter>
    </function>
    </tool_call>

This module converts that text into a list of {name, arguments(dict)} so the
server layer can map it to whatever wire format it wants (e.g. OpenAI JSON).

Design notes:
- Parse from the model's RAW decoded text (tokenizer.decode(generated_ids)),
  never the display-filtered string (is_valid_char strips the XML punctuation).
- Parameter values are typed via the tool SCHEMA (see _coerce). Earlier this did
  a blind json.loads, which turned a numeric string like a zip "19122" into int
  19122 and broke string-keyed DB lookups (the retail-domain TOO_MANY_ERRORS bug).

NOTE: this is an archived snapshot (from houmo-m50/service-35b/infer/toolcall.py)
kept with the quantization benchmark for reproducibility. The live copy runs from
service-35b/infer/ alongside engine.py. The schema-aware _coerce fix is included.
"""
import json
import re
from dataclasses import dataclass, field
from typing import Any

# A whole <tool_call>...</tool_call> block.
_TOOL_CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)
# <function=NAME> ... (rest of block is parameters until </function>)
_FUNCTION_RE = re.compile(r"<function=([^>]+)>\s*(.*?)\s*</function>", re.DOTALL)
# Each <parameter=KEY>\nVALUE\n</parameter>
_PARAM_RE = re.compile(r"<parameter=([^>]+)>\s*(.*?)\s*</parameter>", re.DOTALL)


@dataclass
class ToolCall:
    name: str
    arguments: dict = field(default_factory=dict)


def _coerce(value: str, expected_type: str = None) -> Any:
    """Type a parameter value using the tool SCHEMA, not a blind json.loads.

    The model's XML tool-call format carries no type info — every <parameter>
    value is plain text. Blindly running json.loads turns a numeric *string*
    like a zip "19122" into int 19122, which then fails string-keyed DB lookups
    (the retail-domain bug). The authoritative type is the tool's JSON schema:
      - schema says "string"  -> keep the text verbatim (NEVER reinterpret)
      - schema says number/integer/boolean/array/object -> json.loads it
      - unknown (param not in schema) -> best-effort json.loads, else string
    """
    v = value.strip()
    if v == "":
        return ""
    # Critical fix: a schema-declared string must stay a string.
    if expected_type == "string":
        return v
    # Non-string (or unknown) -> best-effort JSON parse (numbers, bools, null,
    # arrays, objects); fall back to the raw string if it isn't valid JSON.
    try:
        return json.loads(v)
    except (ValueError, TypeError):
        return v


def _schema_type(prop: Any) -> str:
    """Extract the primary JSON-schema type of a parameter property, if any.

    Handles "type": "string", "type": ["string","null"], anyOf/oneOf, and enum
    (treated as string). Returns None when the type can't be determined.
    """
    if not isinstance(prop, dict):
        return None
    t = prop.get("type")
    if isinstance(t, str):
        return t
    if isinstance(t, list):
        non_null = [x for x in t if x != "null"]
        return non_null[0] if non_null else None
    for k in ("anyOf", "oneOf"):
        if isinstance(prop.get(k), list):
            for sub in prop[k]:
                st = _schema_type(sub)
                if st and st != "null":
                    return st
    if "enum" in prop:
        return "string"
    return None


def _build_type_map(tools: Any) -> dict:
    """{function_name: {param_name: schema_type}} from the tool list.

    Accepts both native ({name, parameters}) and OpenAI ({type, function:{...}})
    tool shapes so it works wherever parse() is called.
    """
    type_map: dict = {}
    if not tools:
        return type_map
    for t in tools:
        if not isinstance(t, dict):
            continue
        fn = t.get("function", t)
        name = fn.get("name")
        props = (fn.get("parameters") or {}).get("properties") or {}
        if name:
            type_map[name] = {k: _schema_type(v) for k, v in props.items()}
    return type_map


def parse(text: str, tools: Any = None) -> list[ToolCall]:
    """Extract all tool calls from raw model output. Returns [] if none.

    Pass `tools` (the same schema list given to generate) so parameter values
    are typed per-schema; without it, falls back to best-effort json.loads.
    """
    if not text or "<tool_call>" not in text:
        return []

    type_map = _build_type_map(tools)
    calls: list[ToolCall] = []
    for block in _TOOL_CALL_RE.findall(text):
        fm = _FUNCTION_RE.search(block)
        if not fm:
            continue
        name = fm.group(1).strip()
        body = fm.group(2)
        ptypes = type_map.get(name, {})
        args: dict = {}
        for key, raw_val in _PARAM_RE.findall(body):
            k = key.strip()
            args[k] = _coerce(raw_val, ptypes.get(k))
        calls.append(ToolCall(name=name, arguments=args))
    return calls


def strip_tool_calls(text: str) -> str:
    """Remove <tool_call> blocks, returning any surrounding assistant prose."""
    return _TOOL_CALL_RE.sub("", text).strip()
