"""Agent core — stateful multi-turn conversation (Claude Code style).

The conversation is one flat, append-only message list that persists across user
turns; every model call sees the full prior history, so follow-up questions can
reference earlier results. This mirrors Claude Code's design: a growing messages
array, shrunk only by compaction.

`Conversation.send(user_input)` is a generator that yields structured events
(tool_call, tool_result, compaction, final, error) so a CLI or web UI can render
the agent's work as it happens. The final assistant answer is appended to the
history — that is what makes the next turn coherent.

Guardrails per send: max turns, repeated-call detection, tool fault tolerance.
Compaction keeps the growing history under the context ceiling and aligns on
message boundaries so an assistant(tool_calls) message is never split from its
tool results (which would 400 the API).

Token accounting uses the server-reported usage.prompt_tokens (the real tokenizer
count); a cheap local estimate is only a fallback before the first request.
"""
import json
import os
import sys
import threading
import time

import httpx
from openai import OpenAI

import config
from config import (
    API_KEY,
    BASE_URL,
    COMPACT_THRESHOLD,
    MAX_CONTEXT_TOKENS,
    MAX_REPEAT_CALLS,
    MAX_TRUNCATION_RETRIES,
    MAX_TURNS,
    MICRO_KEEP_RECENT_RESULTS,
    MODEL,
    MSG_TRUNCATE_HEAD_CHARS,
    MSG_TRUNCATE_TAIL_CHARS,
    OVER_LIMIT_KEEP_FRACTION,
)
from prompts import build_system_prompt
from skills import get_roster as get_skill_roster
from tools import (
    dispatch, dispatch_stream, get_roster, get_schemas, get_tool_names,
    has_stream, has_tool,
)


def _make_client(api_key: str, base_url: str) -> OpenAI:
    """Build an OpenAI client that ignores system/env HTTP proxies.

    A local proxy (e.g. Clash on 127.0.0.1:7897, set via the Windows system proxy
    registry — not env vars) otherwise intercepts calls to the on-device daemon at
    127.0.0.1:8000 and returns 502. trust_env=False makes httpx connect directly.
    """
    return OpenAI(api_key=api_key, base_url=base_url,
                  http_client=httpx.Client(trust_env=False))


client = _make_client(API_KEY, BASE_URL)


# ── vision device hook ───────────────────────────────────────────────────────
# On the stick, the 35B's visual encoder and the ASR daemon can't co-fit in device
# memory. server.py injects _vision_pre_hook to stop ASR right before an image is
# sent to the model; it stays None for the CLI/REPL (no ASR, no coupling). The
# hook is called at most once per turn (guarded by a per-turn flag) and returns
# True if device was freed; False -> we abort the turn rather than crash the model.
_vision_pre_hook = None  # callable() -> bool | None


def _messages_have_active_image(messages) -> bool:
    """True if an image_url block sits at/after the last user message — i.e. the
    next model call will be a vision request. Windowed at the last user turn so a
    mid-turn view_image tool message (which comes after the last user msg) counts,
    while stale images from earlier turns (already answered) don't."""
    last_user = 0
    for i, m in enumerate(messages):
        if m.get("role") == "user":
            last_user = i
    for m in messages[last_user:]:
        c = m.get("content")
        if not isinstance(c, str) and c:
            for b in c:
                if isinstance(b, dict) and b.get("type") == "image_url":
                    return True
    return False


def set_backend(name: str) -> dict:
    """Switch the active backend (cloud / stick) at runtime.

    Rebuilds the OpenAI client and the model name from the resolved preset, so a
    --backend CLI arg can flip between the cloud gateway and the on-device stick
    before the loop runs. Returns the resolved settings (for logging).
    """
    global client, MODEL
    r = config.resolve_backend(name)
    MODEL = r["model"]
    config.MODEL = r["model"]
    config.BASE_URL = r["base_url"]
    config.TOOL_CALL_MODE = r["tool_call_mode"]
    config.BACKEND = r["backend"]
    os.environ["AGENT_BACKEND"] = r["backend"]   # so any spawned subprocess agrees
    # Refresh the LLM env contract skills read (config set these at import time;
    # a runtime backend switch must update them so a labeling skill talks to the
    # now-active endpoint, not the one present at startup).
    os.environ["MANO_LLM_URL"] = r["base_url"]
    os.environ["MANO_LLM_MODEL"] = r["model"]
    client = _make_client(API_KEY, r["base_url"])
    return r


# ========== token accounting ==========

def estimate_tokens(messages: list) -> int:
    """Cheap local estimate, used only before the first server count exists.

    Mixed CN/EN: ~0.6 token per character is a rough upper bound. Image blocks
    are charged a flat IMAGE_TOKEN_COST instead of counting their base64 chars
    (which would be huge and trigger spurious compaction).
    """
    from images import IMAGE_TOKEN_COST, is_image_url_block
    total_chars = 0
    images = 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            for b in content:
                if is_image_url_block(b):
                    images += 1
                else:
                    total_chars += len(json.dumps(b, ensure_ascii=False))
            # account for the message envelope (role, tool_call_id, etc.)
            total_chars += len(json.dumps({k: v for k, v in m.items() if k != "content"},
                                          ensure_ascii=False))
        else:
            total_chars += len(json.dumps(m, ensure_ascii=False))
    return int(total_chars * 0.6) + images * IMAGE_TOKEN_COST


# ========== compaction ==========

# Placeholder swapped in for a cleared tool result. Mirrors Claude Code's
# microCompact "[Old tool result content cleared]" — keeps the message (so the
# assistant(tool_calls) → tool pairing stays valid) but drops its bulky content.
_CLEARED_TOOL_RESULT = ("[earlier tool result cleared to save context — "
                        "the data is saved on disk; re-read it with shell if needed]")

# Marker for the dropped middle of an oversized message that was head+tail
# truncated by truncate_oversized_messages(). Unlike _CLEARED_TOOL_RESULT (which
# replaces a whole tool result), this sits BETWEEN the kept head and tail of one
# message whose content was too large to keep whole.
_TRUNCATED_MIDDLE = ("\n\n[... middle truncated to fit context — the full content "
                     "was too large; if you need it, save it to a file and read "
                     "slices with shell ...]\n\n")


def micro_compact(messages: list) -> tuple[list, bool]:
    """Cheap, near-lossless first line of defense (mirrors Claude Code microCompact).

    The bulk of context is tool OUTPUT (file contents, shell dumps, image base64),
    not the conversation. So instead of collapsing the middle of the history into a
    one-line summary (which loses the user's requests and what was done — the cause
    of post-compaction amnesia), we ONLY clear the content of OLD tool results:

      - system / user / assistant messages are kept verbatim — including the
        assistant tool_calls, which carry the COMMANDS and ARGUMENTS (e.g. the zip
        path, the password, the unzip command). These are small and the highest-
        value context, so they must never be dropped.
      - the most recent MICRO_KEEP_RECENT_RESULTS tool results are kept verbatim
        (the working set the model is actively reasoning over).
      - older tool results have their content replaced by a placeholder; the data
        they held is on disk and can be re-read with shell.

    No model call. Returns (new_messages, changed). `changed` is False when there
    was nothing old enough to clear, so the caller knows to fall back to compact().
    """
    from images import strip_images

    tool_idxs = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    if len(tool_idxs) <= MICRO_KEEP_RECENT_RESULTS:
        return messages, False
    keep_recent = set(tool_idxs[-MICRO_KEEP_RECENT_RESULTS:])

    out = []
    changed = False
    for i, m in enumerate(messages):
        if (m.get("role") == "tool" and i not in keep_recent
                and m.get("content") != _CLEARED_TOOL_RESULT):
            out.append({**m, "content": _CLEARED_TOOL_RESULT})
            changed = True
        elif i in keep_recent:
            # Kept verbatim, but drop any base64 image payload — an image is
            # one-shot; no need to keep re-sending its bytes every turn.
            out.append({**m, "content": strip_images(m.get("content"))})
        else:
            out.append(m)
    return out, changed


def _truncate_text_head_tail(text: str) -> tuple[str, bool]:
    """Head+tail truncate one string if it exceeds the kept budget.

    Returns (new_text, changed). Mirrors shell's _truncate_output: keep the HEAD
    (carries the request/intent) and the TAIL (often the conclusion), drop the
    middle. Already-truncated text (contains the marker) is left untouched so the
    op is idempotent.
    """
    budget = MSG_TRUNCATE_HEAD_CHARS + MSG_TRUNCATE_TAIL_CHARS
    if len(text) <= budget or _TRUNCATED_MIDDLE in text:
        return text, False
    head = text[:MSG_TRUNCATE_HEAD_CHARS]
    tail = text[-MSG_TRUNCATE_TAIL_CHARS:]
    return head + _TRUNCATED_MIDDLE + tail, True


def truncate_oversized_messages(messages: list) -> tuple[list, bool]:
    """Second line of defense after micro_compact: head+tail truncate any SINGLE
    message whose content is too large to fit the budget on its own.

    micro_compact only clears OLD tool results — it can't touch a giant user paste,
    an assistant message, or the most-recent tool results it keeps verbatim. When
    one such message alone blows MAX_CONTEXT_TOKENS, this truncates its content to
    config.MSG_TRUNCATE_HEAD_CHARS + _TAIL_CHARS, replacing the middle with a marker.

    Only the content is rewritten; role / tool_call_id / name / tool_calls are kept,
    so assistant(tool_calls) ↔ tool pairing stays valid (API-safe). system messages
    are never touched. str content is truncated directly; list content (image/multi-
    block) has only its oversized text blocks truncated, preserving the structure.

    No model call. Returns (new_messages, changed); `changed` is False when nothing
    was large enough to truncate, so the caller knows truncation didn't help.
    """
    out = []
    changed = False
    for m in messages:
        if m.get("role") == "system":
            out.append(m)
            continue
        content = m.get("content")
        if isinstance(content, str):
            new_text, did = _truncate_text_head_tail(content)
            if did:
                out.append({**m, "content": new_text})
                changed = True
            else:
                out.append(m)
        elif isinstance(content, list):
            new_blocks = []
            block_changed = False
            for b in content:
                if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str):
                    new_text, did = _truncate_text_head_tail(b["text"])
                    if did:
                        new_blocks.append({**b, "text": new_text})
                        block_changed = True
                        continue
                new_blocks.append(b)
            if block_changed:
                out.append({**m, "content": new_blocks})
                changed = True
            else:
                out.append(m)
        else:
            out.append(m)
    return out, changed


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

    NOTE: as of the 2026-06-23 compaction work this is NO LONGER on the automatic
    send() path. Collapsing the middle into a tool-name-only summary is lossy and
    was the root cause of the 2026-06-17 post-compaction amnesia; the auto path now
    uses micro_compact + truncate_oversized_messages and otherwise tells the user
    honestly (over_limit). This function is kept for the benchmark's `full` baseline
    and any future explicit/manual-compact entry point.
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
    # Drop base64 images from the kept tail too: an image is one-shot context, no
    # need to keep re-sending it (and its base64) every turn after compaction.
    from images import strip_images
    pruned = [{**m, "content": strip_images(m.get("content"))} for m in recent]
    return [system, user, summary_msg] + pruned


def truncate_to_recent_budget(messages: list,
                              fraction: float = OVER_LIMIT_KEEP_FRACTION) -> tuple[list, bool]:
    """Last-resort cut when micro + per-message truncation still can't fit: keep the
    system prompt + first user message as anchors, then the most RECENT messages
    whose token sum fills `fraction` of MAX_CONTEXT_TOKENS, and drop the middle
    wholesale. No lossy one-line summary (that caused the 2026-06-17 amnesia) — the
    dropped span is simply gone, and the user has been warned (over_limit) that
    continuing does exactly this. The data is on disk and re-readable with shell.

    Anchoring on the first user message keeps the ORIGINAL task in view so the model
    doesn't forget what it's doing. The recent tail is aligned on an assistant
    boundary so an assistant(tool_calls) is never split from its tool results.

    No model call. Returns (new_messages, changed); `changed` is False when there's
    nothing in the middle to drop (already small enough).
    """
    if len(messages) < 3:
        return messages, False
    system = messages[0]
    first_user = messages[1]
    rest = messages[2:]

    budget = MAX_CONTEXT_TOKENS * fraction
    anchor_tokens = estimate_tokens([system, first_user])
    avail = max(budget - anchor_tokens, 0)

    # Walk the tail backwards, accumulating until we'd exceed the available budget.
    kept_rev: list = []
    used = 0
    for m in reversed(rest):
        t = estimate_tokens([m])
        if kept_rev and used + t > avail:
            break
        kept_rev.append(m)
        used += t
    recent = _align_to_assistant_boundary(list(reversed(kept_rev)))

    # Nothing was dropped (the whole rest fit) -> no change.
    if len(recent) >= len(rest):
        return messages, False

    from images import strip_images
    pruned = [{**m, "content": strip_images(m.get("content"))} for m in recent]
    return [system, first_user] + pruned, True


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


# ========== tool execution ==========

def _execute_tool_call(tc, recent_calls: list) -> tuple[str, bool]:
    """Run one tool call with fault tolerance. Returns (result_text, parse_ok)."""
    tool_name = tc.function.name
    raw_args = tc.function.arguments

    if not has_tool(tool_name):
        return f"Error: tool '{tool_name}' does not exist. Available: {get_tool_names()}", False

    try:
        tool_args = json.loads(raw_args) if raw_args else {}
    except json.JSONDecodeError:
        return f"Error: malformed argument JSON: {raw_args[:200]}", False

    call_sig = f"{tool_name}:{json.dumps(tool_args, sort_keys=True, ensure_ascii=False)}"
    if recent_calls.count(call_sig) >= MAX_REPEAT_CALLS:
        return f"Error: same operation repeated {MAX_REPEAT_CALLS} times, try another approach.", True

    recent_calls.append(call_sig)
    if len(recent_calls) > 10:
        recent_calls.pop(0)
    try:
        return dispatch(tool_name, tool_args), True
    except Exception as e:  # noqa: BLE001
        return f"Error: tool execution failed: {e}", True


def _execute_tool_call_stream(tc, recent_calls: list, cancel=None):
    """Streaming variant of _execute_tool_call for stream-capable tools (shell).

    Runs the SAME guards (existence, JSON parse, repeat detection) as the
    non-streaming path, then drives dispatch_stream, yielding ("progress", text)
    tuples and finally ("result", text). Guard failures yield a single
    ("result", message). `cancel` is threaded into the tool so a long command can
    be killed mid-run."""
    tool_name = tc.function.name
    raw_args = tc.function.arguments

    if not has_tool(tool_name):
        yield ("result", f"Error: tool '{tool_name}' does not exist. Available: {get_tool_names()}")
        return
    try:
        tool_args = json.loads(raw_args) if raw_args else {}
    except json.JSONDecodeError:
        yield ("result", f"Error: malformed argument JSON: {raw_args[:200]}")
        return

    call_sig = f"{tool_name}:{json.dumps(tool_args, sort_keys=True, ensure_ascii=False)}"
    if recent_calls.count(call_sig) >= MAX_REPEAT_CALLS:
        yield ("result", f"Error: same operation repeated {MAX_REPEAT_CALLS} times, try another approach.")
        return
    recent_calls.append(call_sig)
    if len(recent_calls) > 10:
        recent_calls.pop(0)
    try:
        for item in dispatch_stream(tool_name, tool_args, cancel):
            yield item
    except Exception as e:  # noqa: BLE001
        yield ("result", f"Error: tool execution failed: {e}")


# ========== conversation ==========

class Conversation:
    """A stateful multi-turn agent conversation.

    Holds the persistent message history. Call send(user_input) for each user
    turn; it yields events and, on completion, leaves the new user message,
    assistant tool steps, and final answer appended to history so the next send
    has full context.
    """

    def __init__(self, messages: list | None = None, peak_tokens: int | None = None):
        """Fresh conversation, or rehydrated from a saved session.

        Pass `messages` (a previously saved history) to resume an existing
        conversation; otherwise a new history is seeded with the system prompt.
        """
        if messages:
            self.messages = messages
        else:
            import memory
            system_prompt = build_system_prompt(
                get_roster(), get_skill_roster(), memory.memory_block(),
            )
            self.messages = [{"role": "system", "content": system_prompt}]
        self.peak_tokens = peak_tokens if peak_tokens else estimate_tokens(self.messages)
        self.last_timings: dict | None = None   # last backend speed reading
        # Skills present in this conversation's system prompt. Derived from what is
        # ACTUALLY in messages[0] (not the live enabled flags) so it's correct for
        # both fresh and rehydrated sessions. _sync_skills() grows it additively
        # when the user enables more mid-session (disables are NOT removed — a skill
        # already injected stays usable for this conversation).
        self._injected_skills: set = self._skills_in_prompt()
        # Cumulative completion tokens across ALL model responses in this
        # Conversation's lifetime. Surfaced in the "final" event so per-turn
        # callers (e.g. the shell benchmark) can compare retrieval/codegen cases
        # by output cost in addition to peak prompt tokens.
        self.completion_total = 0
        # Two-stage over-limit handshake. When micro + per-message truncation still
        # can't fit the budget, the first offending turn WARNS the user (over_limit
        # event) and stops without dropping anything. If the user sends again while
        # still over budget, we honor the warning: truncate_to_recent_budget() drops
        # the older middle. This flag carries the "warned" state between sends.
        self._over_limit_pending = False

    def _skills_in_prompt(self) -> set:
        """Which registered skills are named in the current system prompt.

        The roster renders one line per skill starting `- <name>:`, so a skill is
        "injected" iff that line is present. Reading it back from messages[0] is
        the single source of truth — robust across resume, where the live enabled
        flags may differ from what was baked into the saved prompt.
        """
        import skills
        content = self.messages[0].get("content", "") if self.messages else ""
        return {n for n in skills.get_skill_names() if f"- {n}:" in content}

    def _sync_skills(self):
        """Additively inject skills enabled since this conversation started.

        If the user turned on new skills in the marketplace mid-session, fold them
        into the system prompt so the model can see/use them now. Purely additive:
        we render the UNION of already-injected and currently-enabled skills, so a
        skill disabled mid-session remains visible to this conversation (avoids
        any tool_call/tool_result mismatch and keeps the change cheap). Rebuilding
        messages[0] invalidates the prefill cache for one turn — acceptable, since
        toggling skills is a rare, deliberate action.
        """
        import skills
        newly = skills.enabled_skill_names() - self._injected_skills
        if not newly:
            return
        self._injected_skills |= newly
        import memory
        self.messages[0] = {
            "role": "system",
            "content": build_system_prompt(
                get_roster(),
                get_skill_roster(self._injected_skills),
                memory.memory_block(),
            ),
        }

    def send(self, user_input: str, images: list | None = None, cancel=None):
        """Run one user turn. Generator yielding event dicts:

          {"type": "tool_call",     "tool", "args", "turn"}
          {"type": "tool_progress", "tool", "chunk", "turn"}   # streaming tools (shell)
          {"type": "tool_result",   "tool", "result", "turn"}
          {"type": "compaction",  "tokens"}
          {"type": "over_limit",  "text", "tokens"}   # context can't be fit; turn ends
          {"type": "final",       "text", "turns", "tool_calls", "peak_tokens", "completion_total"}
          {"type": "error",       "text"}

        `images` (optional) is a list of local image paths the user attached; they
        ride in the first user message as image_url blocks so the model sees them.

        The final assistant answer is appended to history before "final" is
        yielded, making follow-up turns coherent.

        `cancel` (optional threading.Event) lets a caller abort a long turn: it's
        checked between turns and before each tool call, and threaded into the
        shell stream so an in-flight command is killed promptly. CLI/REPL pass
        nothing -> a no-op Event, zero behaviour change.
        """
        if cancel is None:
            cancel = threading.Event()   # never set -> no-op

        # Pick up any skills enabled in the marketplace since this turn's history
        # was last built (additive only — see _sync_skills).
        self._sync_skills()

        # Heal a dangling tail left by a previous interrupted/failed turn so the
        # next request is a valid sequence (otherwise the backend 500s):
        #  - assistant(tool_calls) with no following tool replies -> drop it (the
        #    tools never ran), so we don't send tool_calls without their results.
        #  - a trailing user with no assistant reply -> drop it, so appending the
        #    new user can't create two consecutive user messages.
        # Either way the user's new input below becomes the clean next turn.
        while self.messages and self.messages[-1].get("role") in ("user", "assistant"):
            last = self.messages[-1]
            if last.get("role") == "assistant" and last.get("tool_calls"):
                self.messages.pop()                       # unanswered tool calls
                continue
            if last.get("role") == "user":
                self.messages.pop()                       # unanswered prior user
                continue
            break

        if images:
            from images import image_block, resolve_image
            blocks = [{"type": "text", "text": user_input}] if user_input else []
            for p in images:
                abs_path, err = resolve_image(p)
                if abs_path:
                    blocks.append(image_block(abs_path))
            self.messages.append({"role": "user", "content": blocks or user_input})
        else:
            self.messages.append({"role": "user", "content": user_input})

        turn_count = 0
        tool_calls_made = 0
        recent_calls: list[str] = []
        current_tokens = estimate_tokens(self.messages)
        vision_stopped_asr = False   # did we stop ASR for an image this turn? (once)
        truncation_retries = 0       # consecutive length-truncated replies (capped)

        while True:
            if cancel.is_set():
                text = "[已停止]"
                self.messages.append({"role": "assistant", "content": text})
                yield {"type": "stopped", "text": "已停止"}
                return

            if turn_count >= MAX_TURNS:
                # Tool budget exhausted. Rather than bailing with an error, make
                # one last call with tools disabled so the model must synthesize a
                # best-effort answer from everything gathered over the prior turns
                # (possibly incomplete — the nudge tells it to say so).
                self.messages.append({
                    "role": "user",
                    "content": ("[system] Tool-call budget reached — no more tools "
                                "available. Give your best answer now using what "
                                "you've already gathered; note anything left "
                                "incomplete."),
                })
                # vision device gate (see below): free device for an image call.
                if (not vision_stopped_asr and _vision_pre_hook is not None
                        and _messages_have_active_image(self.messages)):
                    if not _vision_pre_hook():
                        yield {"type": "error", "text": "无法为视觉请求腾出算力棒显存"
                               "（ASR 未能停止）。请稍后重试。"}
                        return
                    vision_stopped_asr = True
                try:
                    response = client.chat.completions.create(
                        model=MODEL,
                        messages=self.messages,
                        tool_choice="none",
                    )
                    final = response.choices[0].message.content or ""
                    if response.usage and response.usage.prompt_tokens:
                        self.peak_tokens = max(self.peak_tokens,
                                               response.usage.prompt_tokens)
                except Exception as e:  # noqa: BLE001
                    final = ("[system] Max turn limit reached, and the wrap-up "
                             f"answer could not be generated: {e}")
                self.messages.append({"role": "assistant", "content": final})
                yield {"type": "final", "text": final, "turns": turn_count,
                       "tool_calls": tool_calls_made, "peak_tokens": self.peak_tokens,
                       "completion_total": self.completion_total,
                       "timings": self.last_timings}
                return

            if current_tokens > MAX_CONTEXT_TOKENS * COMPACT_THRESHOLD:
                # Two no-LLM, non-lossy lines of defense, in order of preference:
                #   1. micro_compact: clear OLD tool results only, keeping the
                #      conversation (and tool-call commands) intact. Near-lossless.
                #   2. truncate_oversized_messages: if a SINGLE message still blows
                #      the budget (a giant paste micro can't touch), head+tail
                #      truncate it. The dropped middle is recoverable from disk.
                # The lossy full compact() is intentionally NOT in the auto path:
                # collapsing the middle into a one-line summary is what caused the
                # 2026-06-17 post-compaction amnesia. If micro+truncation still
                # can't fit (too many messages, not one big one), we tell the user
                # honestly instead of silently degrading — the data is on disk and a
                # fresh session can resume from it.
                self.messages, micro_changed = micro_compact(self.messages)
                if micro_changed:
                    current_tokens = estimate_tokens(self.messages)
                if current_tokens > MAX_CONTEXT_TOKENS * COMPACT_THRESHOLD:
                    self.messages, trunc_changed = truncate_oversized_messages(self.messages)
                    if trunc_changed:
                        current_tokens = estimate_tokens(self.messages)

                if current_tokens > MAX_CONTEXT_TOKENS:
                    # Hard ceiling breached even after micro + per-message truncation.
                    # Cause is "too many messages", not one big one. Two-stage handshake
                    # (never lossy-summarize, never silently degrade):
                    if not self._over_limit_pending:
                        # Stage 1 — WARN and stop. Drop nothing yet; let the user decide.
                        self._over_limit_pending = True
                        notice = (
                            f"当前对话已超出端侧上下文上限（约 {current_tokens} > "
                            f"{MAX_CONTEXT_TOKENS} tokens）。若你继续提问，我会"
                            f"**保留最近约一半的对话**（更早的内容将被丢弃，但数据已落盘 "
                            f"data/，需要时我可用 shell 重新读取）。如不想丢失，建议开新会话"
                            f"从文件继续，或把大段内容存成文件后让我按需读取。"
                        )
                        # Append an assistant turn so the new user message isn't left
                        # dangling — keeps history valid for the next send().
                        self.messages.append({"role": "assistant", "content": notice})
                        yield {"type": "over_limit", "text": notice,
                               "tokens": current_tokens, "stage": "warn"}
                        return
                    # Stage 2 — user sent again after the warning: honor it and cut.
                    self.messages, cut = truncate_to_recent_budget(self.messages)
                    if cut:
                        current_tokens = estimate_tokens(self.messages)
                    yield {"type": "compaction", "tokens": current_tokens}
                    self._over_limit_pending = False
                    if current_tokens > MAX_CONTEXT_TOKENS:
                        # Even keeping only the recent half + anchors doesn't fit (e.g.
                        # the latest single turn alone is enormous). Nothing safe left to
                        # drop without losing the current request — tell the user plainly.
                        notice = (
                            f"即使丢弃较早内容后仍超出上下文上限（约 {current_tokens} > "
                            f"{MAX_CONTEXT_TOKENS} tokens）。请把当前这条请求拆小，或把大段"
                            f"内容存成文件后让我用 shell 按需读取片段。"
                        )
                        self.messages.append({"role": "assistant", "content": notice})
                        yield {"type": "over_limit", "text": notice,
                               "tokens": current_tokens, "stage": "blocked"}
                        return
                else:
                    # Back under the hard ceiling — clear any pending warning state and
                    # report the (possibly compacted) size.
                    self._over_limit_pending = False
                    yield {"type": "compaction", "tokens": current_tokens}

            # Vision device gate: on the stick, the 35B visual encoder and the ASR
            # daemon can't co-fit in device memory. Before sending an image to the
            # model, ask the server (via the injected hook) to stop ASR and free
            # device. Once per turn; fail-closed (abort) rather than crash the model.
            if (not vision_stopped_asr and _vision_pre_hook is not None
                    and _messages_have_active_image(self.messages)):
                if not _vision_pre_hook():
                    yield {"type": "error", "text": "无法为视觉请求腾出算力棒显存"
                           "（ASR 未能停止）。请稍后重试。"}
                    return
                vision_stopped_asr = True

            try:
                response = client.chat.completions.create(
                    model=MODEL,
                    messages=self.messages,
                    tools=get_schemas(),
                    tool_choice="auto",
                )
            except Exception as e:  # noqa: BLE001
                # Roll back the dangling user message so the session stays usable.
                yield {"type": "error", "text": f"Model call failed: {e}"}
                return

            if response.usage and response.usage.prompt_tokens:
                current_tokens = response.usage.prompt_tokens
                self.peak_tokens = max(self.peak_tokens, current_tokens)
            if response.usage and getattr(response.usage, "completion_tokens", None):
                self.completion_total += response.usage.completion_tokens

            # Capture per-call speed if the backend reports it (on-device stick
            # adds a non-standard `timings` field: prefill_tps / decode_tps /
            # ttft_ms). Keep the latest non-empty reading for display.
            t = getattr(response, "timings", None)
            if t is None and isinstance(getattr(response, "model_extra", None), dict):
                t = response.model_extra.get("timings")
            if t:
                try:
                    self.last_timings = dict(t)
                except (TypeError, ValueError):
                    self.last_timings = None

            assistant_msg = response.choices[0].message

            # Truncation guard: the backend reports finish_reason="length" when
            # decode hit the token cap instead of EOS. A cut-off reply is unusable —
            # most painfully a half-written <tool_call> that arrives as plain text
            # (no native tool_calls) and would otherwise be shown to the user as the
            # final answer. Don't surface the garbage; feed the model a terse "you
            # were cut off, redo it concisely" and let it retry. Capped so a model
            # that keeps over-generating fails fast instead of looping forever.
            finish_reason = getattr(response.choices[0], "finish_reason", None)
            if finish_reason == "length":
                truncation_retries += 1
                if truncation_retries > MAX_TRUNCATION_RETRIES:
                    yield {"type": "error",
                           "text": "模型输出过长、多次被截断，无法完成。请把请求拆小，"
                                   "或要求更简短的结果（例如只要关键结论、不要逐条罗列）。"}
                    return
                # Drop the truncated text; tell the model to retry shorter.
                self.messages.append({
                    "role": "user",
                    "content": ("（系统提示）你上一次的输出过长被截断，没有完成。请用"
                                "明显更简短的方式重做：只给关键结论与必要数据，不要逐条"
                                "罗列明细；若要写文件，从已落盘的数据文件读取、用简短脚本"
                                "生成，不要把大量数据硬编码进代码。"),
                })
                yield {"type": "tool_progress",
                       "text": f"输出过长被截断，正在请模型精简重试（{truncation_retries}/{MAX_TRUNCATION_RETRIES}）…"}
                continue
            truncation_retries = 0  # a clean (non-truncated) reply resets the counter

            # No tool call -> final answer for this turn.
            if not assistant_msg.tool_calls:
                final = assistant_msg.content or ""
                self.messages.append({"role": "assistant", "content": final})
                yield {"type": "final", "text": final, "turns": turn_count,
                       "tool_calls": tool_calls_made, "peak_tokens": self.peak_tokens,
                       "completion_total": self.completion_total,
                       "timings": self.last_timings}
                return

            self.messages.append(_serialize_assistant(assistant_msg))

            for tc in assistant_msg.tool_calls:
                tool_calls_made += 1
                yield {"type": "tool_call", "tool": tc.function.name,
                       "args": tc.function.arguments, "turn": turn_count}

                if cancel.is_set():
                    result = "[stopped by user] tool was not run."
                elif has_stream(tc.function.name):
                    # Streaming tool (shell): drive the stream handler, surfacing
                    # incremental output as tool_progress (UI only — never added to
                    # messages). The final string becomes the one tool message, so
                    # the model sees exactly what a non-streaming run would return.
                    result = None
                    for chunk in _execute_tool_call_stream(tc, recent_calls, cancel):
                        if chunk[0] == "progress":
                            yield {"type": "tool_progress", "tool": tc.function.name,
                                   "chunk": chunk[1], "turn": turn_count}
                        elif chunk[0] == "approval_request":
                            # Forward upward so the consumer (web HTTP handler /
                            # CLI REPL) can prompt the user. shell_tool blocks on
                            # permissions.wait_for_decision until the consumer
                            # calls permissions.respond(approval_id, ...).
                            yield {"type": "approval_request",
                                   "tool": tc.function.name,
                                   "tool_call_id": tc.id,
                                   "turn": turn_count, **chunk[1]}
                        else:  # ("result", text)
                            result = chunk[1]
                    if result is None:
                        result = "(no output)"
                else:
                    result, _parse_ok = _execute_tool_call(tc, recent_calls)

                # view_image returns a sentinel dict: build a tool message whose
                # content carries an image_url block so the model actually SEES
                # the image (the gateway accepts an image block in a tool message).
                # Everything else returns a plain string.
                from images import image_block
                from tools.view_image import IMAGE_RESULT_KEY
                if isinstance(result, dict) and IMAGE_RESULT_KEY in result:
                    img_path = result[IMAGE_RESULT_KEY]
                    note = result.get("text", "(image loaded)")
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.function.name,
                        "content": [{"type": "text", "text": note}, image_block(img_path)],
                    })
                    yield {"type": "tool_result", "tool": tc.function.name,
                           "result": note, "image": img_path, "turn": turn_count}
                else:
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.function.name,
                        "content": result,
                    })
                    yield {"type": "tool_result", "tool": tc.function.name,
                           "result": result, "turn": turn_count}

            turn_count += 1


# ========== CLI wrapper (back-compat) ==========


def _cli_prompt_for_approval(ev: dict) -> str:
    """Prompt the user at the terminal for a shell-permission decision.

    Mirrors Claude Code's [1/2/3] prompt: allow once / allow & remember / deny.
    Non-TTY stdin (piped input, daemon, headless CI) is handled with a
    default-deny — we never want to silently auto-allow because the prompt
    couldn't be shown. Returns one of 'allow_once' / 'allow_remember' / 'deny'.

    On 'allow_remember', we also persist a rule to the user JSON here, BEFORE
    returning, so the rule applies to the very next command in the same turn.
    """
    if not sys.stdin.isatty():
        sys.stderr.write(
            f"\n[permission] {ev['command']!r} needs approval ({ev['reason']}); "
            f"stdin is not a TTY → defaulting to deny.\n"
        )
        return "deny"

    prefix = ev.get("suggested_prefix") or {}
    argv0 = prefix.get("argv0") or "<cmd>"
    path_prefix = prefix.get("path_prefix") or ""
    remember_label = (f"Allow `{argv0}` in {path_prefix} from now on"
                      if path_prefix else f"Allow `{argv0}` from now on")

    # ANSI is fine on macOS/Linux terminals; safe to skip styling on Windows
    # by using bracketed labels only.
    sys.stderr.write("\n─── Permission required ───\n")
    sys.stderr.write(f"Command: {ev['command']}\n")
    sys.stderr.write(f"Reason:  {ev['reason']}\n")
    sys.stderr.write("\n  [1] Allow once\n")
    sys.stderr.write(f"  [2] {remember_label}\n")
    sys.stderr.write("  [3] Deny\n\n")
    sys.stderr.flush()

    while True:
        try:
            choice = input("Choice [1/2/3]: ").strip()
        except (EOFError, KeyboardInterrupt):
            sys.stderr.write("\n[permission] aborted → deny\n")
            return "deny"
        if choice == "1":
            return "allow_once"
        if choice == "2":
            # Persist BEFORE returning — see docstring.
            from tools import shell_permissions as sp
            rule_match = {"argv0": argv0}
            if path_prefix:
                rule_match["path_prefix"] = path_prefix
            sp.append_rule({
                "name": f"cli-{int(time.time())}",
                "match": rule_match,
                "decision": "allow",
                "added_by": "cli",
            })
            sys.stderr.write(f"[permission] rule appended to {sp.SHELL_PERMISSIONS_PATH}\n")
            return "allow_remember"
        if choice == "3":
            return "deny"
        sys.stderr.write("Invalid choice — type 1, 2, or 3.\n")


def _handle_cli_approval(ev: dict) -> None:
    """Glue: prompt the user, then route the answer back to the tool's waiter
    via permissions.respond(). Called from CLI/REPL event loops on each
    approval_request event before iteration continues."""
    from tools import shell_permissions as sp
    decision = _cli_prompt_for_approval(ev)
    sp.respond(ev["approval_id"], decision)


def agent_loop(user_input: str, verbose: bool = True) -> dict:
    """One-shot helper over Conversation. Returns {final, turns, tool_trace, peak_tokens}."""
    convo = Conversation()
    final_text = ""
    turns = 0
    tool_trace: list[dict] = []
    for ev in convo.send(user_input):
        if ev["type"] == "tool_call" and verbose:
            print(f"[turn {ev['turn']}] {ev['tool']}({ev['args'][:80]})")
        elif ev["type"] == "tool_result":
            tool_trace.append({"tool": ev["tool"], "result_preview": ev["result"][:200]})
            if verbose:
                print(f"    -> {ev['result'][:100]}")
        elif ev["type"] == "approval_request":
            _handle_cli_approval(ev)
        elif ev["type"] == "compaction" and verbose:
            print(f"[compaction] tokens~{ev['tokens']}")
        elif ev["type"] == "over_limit":
            final_text = f"[system] {ev['text']}"
            if verbose:
                print(final_text)
        elif ev["type"] == "final":
            final_text, turns = ev["text"], ev["turns"]
            if verbose:
                print(f"\n{'=' * 60}\n{final_text}\n{'=' * 60}")
        elif ev["type"] == "error":
            final_text = f"[system] {ev['text']}"
            if verbose:
                print(final_text)
    return {"final": final_text, "turns": turns,
            "tool_trace": tool_trace, "peak_tokens": convo.peak_tokens}


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="mano-alto agent")
    ap.add_argument("--backend", choices=list(config.BACKENDS), default=None,
                    help="cloud (gateway) or stick (on-device M50). "
                         "Default: ~/.mano-alto/config.json, else cloud.")
    ap.add_argument("--wind", choices=["mock", "real"], default=None,
                    help="wind data source. Default: local config, else mock.")
    ap.add_argument("--quant", choices=["mock", "kronos"], default=None,
                    help="quant engine. Default: local config, else mock.")
    ap.add_argument("question", nargs="*", help="one-shot question; omit for REPL")
    args = ap.parse_args()

    config.apply_cli_overrides(wind=args.wind, quant=args.quant)
    r = set_backend(args.backend or config.BACKEND)
    print(f"[backend={r['backend']} model={r['model']} url={r['base_url']} "
          f"wind={config.WIND_MODE} quant={config.QUANT_MODE}]")

    if args.question:
        # One-shot mode: single question from argv.
        out = agent_loop(" ".join(args.question))
        print(f"\n[stats] turns={out['turns']} peak_tokens={out['peak_tokens']} "
              f"tool_calls={len(out['tool_trace'])}")
    else:
        # Interactive multi-turn REPL.
        print("Multi-turn agent. Type your question; Ctrl-C or 'exit' to quit.\n")
        convo = Conversation()
        try:
            while True:
                user_input = input("you> ").strip()
                if user_input.lower() in {"exit", "quit"}:
                    break
                if not user_input:
                    continue
                for ev in convo.send(user_input):
                    if ev["type"] == "tool_call":
                        print(f"  · {ev['tool']}({ev['args'][:70]})")
                    elif ev["type"] == "tool_result":
                        print(f"    -> {ev['result'][:90]}")
                    elif ev["type"] == "approval_request":
                        _handle_cli_approval(ev)
                    elif ev["type"] == "compaction":
                        print(f"  [compaction -> ~{ev['tokens']} tokens]")
                    elif ev["type"] == "over_limit":
                        print(f"\n⚠ {ev['text']}\n")
                    elif ev["type"] == "final":
                        print(f"\n{ev['text']}\n")
                        print(f"[turns={ev['turns']} tool_calls={ev['tool_calls']} "
                              f"peak_tokens={ev['peak_tokens']}]\n")
                    elif ev["type"] == "error":
                        print(f"[error] {ev['text']}\n")
        except (KeyboardInterrupt, EOFError):
            print("\nbye")
