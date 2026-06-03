"""Agent main loop — lightweight while-true architecture (Claude Code style).

Guardrails: max turns, context compaction, repeated-call detection, tool fault
tolerance. Compaction aligns on message boundaries so an assistant(tool_calls)
message is never split from its tool results (which would 400 the API).

Token accounting: we use the server-reported usage.prompt_tokens (the real
tokenizer count) as the authoritative context-size signal, with a cheap local
estimate only as a fallback before the first request.
"""
import json

from openai import OpenAI

from config import (
    API_KEY,
    BASE_URL,
    COMPACT_THRESHOLD,
    MAX_CONTEXT_TOKENS,
    MAX_REPEAT_CALLS,
    MAX_TURNS,
    MODEL,
)
from prompts import build_system_prompt
from skills import get_roster as get_skill_roster
from tools import dispatch, get_roster, get_schemas, get_tool_names, has_tool

client = OpenAI(api_key=API_KEY, base_url=BASE_URL)


# ========== token accounting ==========

def estimate_tokens(messages: list) -> int:
    """Cheap local estimate, used only before the first server count exists.

    Mixed CN/EN: ~0.6 token per character is a rough upper bound.
    """
    total_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
    return int(total_chars * 0.6)


# ========== compaction ==========

def _align_to_assistant_boundary(recent: list) -> list:
    """Drop orphan tool messages at the front of `recent`.

    If the slice begins with role=tool whose parent assistant(tool_calls) was cut
    into the middle section, those tool messages would be orphaned and the API
    would reject them. Skip leading tool messages until a non-tool message.
    """
    i = 0
    while i < len(recent) and recent[i].get("role") == "tool":
        i += 1
    return recent[i:]


def compact(messages: list) -> list:
    """Rule-based compaction: keep system + first user + recent turns, collapse the
    middle into a one-line summary. No model call (on-device inference is costly).
    """
    if len(messages) <= 8:
        return messages

    system = messages[0]
    user = messages[1]
    recent = _align_to_assistant_boundary(messages[-6:])
    middle = messages[2:-6]

    if not middle:
        return messages

    done_tools: list[str] = []
    for m in middle:
        if m.get("role") == "tool":
            name = m.get("name") or "tool"
            if name not in done_tools:
                done_tools.append(name)

    summary = (
        f"[Completed operations: {', '.join(done_tools) or 'none'}. "
        f"Intermediate results are saved in local files; inspect them with shell.]"
    )
    summary_msg = {"role": "system", "content": summary}
    return [system, user, summary_msg] + recent


# ========== assistant message serialization ==========

def _serialize_assistant(msg) -> dict:
    """Rebuild the SDK assistant message as a plain dict the API will accept.

    Avoids model_dump(), whose None fields (function_call/audio/...) can trip the
    OpenAI-compatible gateway.
    """
    out: dict = {"role": "assistant", "content": msg.content or ""}
    if msg.tool_calls:
        out["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in msg.tool_calls
        ]
    return out


# ========== main loop ==========

def agent_loop(user_input: str, verbose: bool = True) -> dict:
    """Run the agent. Returns {final, turns, tool_trace, peak_tokens}.

    tool_trace records every tool call (tool/args/parse_ok/result preview) for the
    eval layer — the basis of the layered evaluation.
    """
    system_prompt = build_system_prompt(get_roster(), get_skill_roster())
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_input},
    ]

    turn_count = 0
    recent_calls: list[str] = []
    tool_trace: list[dict] = []
    # current_tokens drives the compaction trigger; it tracks the latest known
    # context size. peak_tokens is a monotonic max kept only for reporting.
    current_tokens = estimate_tokens(messages)  # fallback until first server count
    peak_tokens = current_tokens

    while True:
        if turn_count >= MAX_TURNS:
            return _result("[system] Max turn limit reached, stopping.", turn_count, tool_trace, peak_tokens)

        if current_tokens > MAX_CONTEXT_TOKENS * COMPACT_THRESHOLD:
            if verbose:
                print(f"[compaction] tokens~{current_tokens}, compacting")
            messages = compact(messages)
            current_tokens = estimate_tokens(messages)

        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=get_schemas(),
                tool_choice="auto",
            )
        except Exception as e:  # noqa: BLE001
            return _result(f"[system] Model call failed: {e}", turn_count, tool_trace, peak_tokens)

        # Authoritative token count from the server tokenizer (input side).
        if response.usage and response.usage.prompt_tokens:
            current_tokens = response.usage.prompt_tokens
            peak_tokens = max(peak_tokens, current_tokens)

        assistant_msg = response.choices[0].message

        # No tool call -> task complete.
        if not assistant_msg.tool_calls:
            final = assistant_msg.content or ""
            if verbose:
                print(f"\n{'=' * 60}\n{final}\n{'=' * 60}")
            return _result(final, turn_count, tool_trace, peak_tokens)

        messages.append(_serialize_assistant(assistant_msg))

        for tc in assistant_msg.tool_calls:
            tool_name = tc.function.name
            raw_args = tc.function.arguments
            parse_ok = True
            tool_args: dict | None = {}

            if not has_tool(tool_name):
                result = f"Error: tool '{tool_name}' does not exist. Available: {get_tool_names()}"
                parse_ok = False
            else:
                try:
                    tool_args = json.loads(raw_args) if raw_args else {}
                except json.JSONDecodeError:
                    result = f"Error: malformed argument JSON: {raw_args[:200]}"
                    parse_ok = False
                    tool_args = None

                if parse_ok:
                    call_sig = f"{tool_name}:{json.dumps(tool_args, sort_keys=True, ensure_ascii=False)}"
                    if recent_calls.count(call_sig) >= MAX_REPEAT_CALLS:
                        result = f"Error: same operation repeated {MAX_REPEAT_CALLS} times, try another approach."
                    else:
                        recent_calls.append(call_sig)
                        if len(recent_calls) > 10:
                            recent_calls.pop(0)
                        try:
                            result = dispatch(tool_name, tool_args)
                        except Exception as e:  # noqa: BLE001
                            result = f"Error: tool execution failed: {e}"

            tool_trace.append({
                "turn": turn_count,
                "tool": tool_name,
                "args_raw": raw_args,
                "parse_ok": parse_ok,
                "result_preview": result[:200],
            })
            if verbose:
                print(f"[turn {turn_count}] {tool_name}({raw_args[:80]}) -> {result[:100]}")

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "name": tool_name,
                "content": result,
            })

        turn_count += 1


def _result(final: str, turns: int, trace: list, peak: int) -> dict:
    return {
        "final": final,
        "turns": turns,
        "tool_trace": trace,
        "peak_tokens": peak,
    }


if __name__ == "__main__":
    import sys

    user_input = (
        " ".join(sys.argv[1:])
        if len(sys.argv) > 1
        else "Prepare morning-meeting notes for Moutai, Wuliangye, and Yanghe: "
             "latest prices, research views, and consensus changes."
    )
    print(f"[user] {user_input}\n")
    out = agent_loop(user_input)
    print(f"\n[stats] turns={out['turns']} peak_tokens={out['peak_tokens']} "
          f"tool_calls={len(out['tool_trace'])}")
