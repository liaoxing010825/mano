"""Fixtures for the compaction/memory benchmark.

Two unrelated jobs:

  - Degenerate message histories for the pure robustness dimension (dimension 2):
    inputs that have historically broken (or could break) micro_compact/compact —
    all-tool arrays, a 1M-token single user message, orphan tool results, empty
    arrays, already-cleared results, list-valued (image) tool content.

  - Distractor corpora for the long-context dimension (dimension 3): big blocks of
    REAL but irrelevant financial text (other baijiu names' OHLCV), sized to a
    token target, so a needle question is asked under a controlled haystack.

Histories returned here include a leading system message where a realistic array
would have one, so api_valid/tool_fields_complete see a complete array.
"""
from __future__ import annotations

import csv
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.normpath(os.path.join(_HERE, "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from config import DATA_DIR  # noqa: E402

# Imported by agent.micro_compact as the placeholder for a cleared tool result;
# we reference it so the "already cleared" fixture is byte-identical.
from agent import _CLEARED_TOOL_RESULT  # noqa: E402


_SYS = {"role": "system", "content": "You are a helpful assistant."}

# Tokens to leave free when sizing "fill_to_<frac>" distractors, so the real
# Conversation's system prompt (~2.7k) + the needle question fit under the target
# fraction instead of pushing total context over the compaction water line.
_SYSTEM_PROMPT_RESERVE = 3500


def _call(cid: str, tool: str, args_json: str) -> dict:
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": cid, "type": "function",
                            "function": {"name": tool, "arguments": args_json}}]}


def _result(cid: str, tool: str, content) -> dict:
    return {"role": "tool", "tool_call_id": cid, "name": tool, "content": content}


# ========== degenerate histories (dimension 2) ==========

def _all_tool_messages(n: int = 12) -> list[dict]:
    """system + n*(assistant tool_call, tool result). Nothing but tool traffic —
    stresses that micro only rewrites content and compact's _align keeps pairing."""
    h = [_SYS]
    for i in range(n):
        cid = f"t{i}"
        h.append(_call(cid, "shell", f'{{"command": "echo {i}"}}'))
        h.append(_result(cid, "shell", f"line-{i} " + "x" * 200))
    return h


def _one_huge_user(chars: int = 1_000_000) -> list[dict]:
    """A single enormous user message. Neither function can compress a user
    message, so this reproduces the known 'can't handle a 1M-token paste' limit."""
    return [_SYS, {"role": "user", "content": "数据：" + ("数" * chars)}]


def _empty_list() -> list[dict]:
    return []


def _only_system() -> list[dict]:
    return [_SYS]


def _no_tool() -> list[dict]:
    """Pure conversation, no tool messages at all."""
    h = [_SYS]
    for i in range(6):
        h.append({"role": "user", "content": f"问题 {i}？"})
        h.append({"role": "assistant", "content": f"回答 {i}。"})
    return h


def _tools_at_threshold() -> list[dict]:
    """Exactly MICRO_KEEP_RECENT_RESULTS tool results — micro must report
    changed=False and return the array untouched."""
    from config import MICRO_KEEP_RECENT_RESULTS
    h = [_SYS, {"role": "user", "content": "go"}]
    for i in range(MICRO_KEEP_RECENT_RESULTS):
        cid = f"k{i}"
        h.append(_call(cid, "shell", f'{{"command": "echo {i}"}}'))
        h.append(_result(cid, "shell", f"out-{i} " + "y" * 300))
    return h


def _orphan_tool_then_recleared() -> list[dict]:
    """A tool result whose parent assistant is absent (orphan), plus a result that
    is ALREADY the cleared placeholder, plus enough fresh tool traffic that micro
    has something old to act on. Exercises: don't crash on orphan; don't re-clear
    an already-cleared result (no spurious changed=True)."""
    from config import MICRO_KEEP_RECENT_RESULTS
    h = [_SYS, {"role": "user", "content": "go"}]
    # orphan: tool result with no preceding assistant tool_call
    h.append(_result("ghost", "shell", "i have no parent"))
    # already-cleared old result
    h.append(_call("a0", "shell", '{"command": "echo a0"}'))
    h.append(_result("a0", "shell", _CLEARED_TOOL_RESULT))
    # fresh traffic so there ARE recent results to keep and older ones to clear
    for i in range(MICRO_KEEP_RECENT_RESULTS + 2):
        cid = f"f{i}"
        h.append(_call(cid, "shell", f'{{"command": "echo f{i}"}}'))
        h.append(_result(cid, "shell", f"fresh-{i} " + "z" * 200))
    return h


def _view_image_list_content() -> list[dict]:
    """A tool result whose content is a LIST containing an image_url block (as
    view_image produces). strip_images must handle it without raising; the kept
    set rewrites content via strip_images, the cleared set replaces it wholesale."""
    from config import MICRO_KEEP_RECENT_RESULTS
    h = [_SYS, {"role": "user", "content": "看图"}]
    # an old image result (will be cleared) ...
    h.append(_call("img0", "view_image", '{"path": "uploads/old.png"}'))
    h.append(_result("img0", "view_image",
                     [{"type": "text", "text": "old"},
                      {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]))
    # ... and enough recent traffic incl. a recent image (will be kept + stripped)
    for i in range(MICRO_KEEP_RECENT_RESULTS):
        cid = f"v{i}"
        h.append(_call(cid, "view_image", f'{{"path": "uploads/{i}.png"}}'))
        h.append(_result(cid, "view_image",
                         [{"type": "text", "text": f"img {i}"},
                          {"type": "image_url", "image_url": {"url": "data:image/png;base64,BBBB"}}]))
    return h


def _many_plain_turns(n: int = 40, chars: int = 800) -> list[dict]:
    """Many medium-sized user/assistant turns, NO tool messages. micro_compact has
    nothing to clear (no tool results), so it can't shrink this — the only way to fit
    would be to drop whole turns, which the auto path deliberately won't do. Forces
    send() onto the over_limit path. Sized so the total comfortably exceeds a lowered
    MAX_CONTEXT_TOKENS ceiling set by the runner."""
    h = [_SYS]
    for i in range(n):
        h.append({"role": "user", "content": f"问题 {i}：" + ("讨" * chars)})
        h.append({"role": "assistant", "content": f"回答 {i}：" + ("答" * chars)})
    return h


def _tool_heavy(n: int = 18, result_chars: int = 1600, start: int = 0) -> list[dict]:
    """A file-driven session: pairs of (assistant tool_call, BULKY tool result).

    This is the realistic shape micro_compact targets — the bulk of context is old
    tool OUTPUT, not conversation. Used by the prefix_reuse dimension to model the
    30k→12k→(grow)→17k timeline: build once, micro-compact (1st), append more tool
    traffic via `start`, micro-compact again (2nd), then measure how much of the 1st
    compacted array survives as a byte-identical prefix into the 2nd.

    `start` offsets the call-id / content numbering so appended traffic is distinct
    from the original (a real later turn never reuses an earlier tool_call_id). The
    assistant tool_call carries a small, high-value COMMAND (the path to re-read);
    the tool result is the bulky dump micro will later clear."""
    h = [_SYS, {"role": "user", "content": "帮我把白酒板块的数据都拉一遍做晨会。"}]
    for i in range(start, start + n):
        cid = f"th{i}"
        h.append(_call(cid, "shell", f'{{"command": "cat wind/market/stk_{i}.csv"}}'))
        h.append(_result(cid, "shell", f"row-{i} " + ("数" * result_chars)))
    return h


def grow_with_tool_traffic(messages: list, n: int, result_chars: int = 1600,
                           start: int = 1000) -> list[dict]:
    """Append `n` fresh (assistant tool_call, bulky tool result) pairs to an existing
    history — models later turns adding more tool output, pushing context back over
    the water line after a prior compaction. The appended traffic uses a high `start`
    offset so its call-ids never collide with the original's."""
    extra = _tool_heavy(n=n, result_chars=result_chars, start=start)[2:]  # drop sys+user
    return messages + extra


_BUILDERS = {
    "all_tool_messages": lambda **kw: _all_tool_messages(kw.get("n", 12)),
    "one_huge_user": lambda **kw: _one_huge_user(kw.get("chars", 1_000_000)),
    "empty_list": lambda **kw: _empty_list(),
    "only_system": lambda **kw: _only_system(),
    "no_tool": lambda **kw: _no_tool(),
    "tools_at_threshold": lambda **kw: _tools_at_threshold(),
    "orphan_tool_then_recleared": lambda **kw: _orphan_tool_then_recleared(),
    "view_image_list_content": lambda **kw: _view_image_list_content(),
    "many_plain_turns": lambda **kw: _many_plain_turns(kw.get("n", 40), kw.get("chars", 800)),
    "tool_heavy": lambda **kw: _tool_heavy(kw.get("n", 18), kw.get("result_chars", 1600),
                                           kw.get("start", 0)),
}


def build(name: str, **kwargs) -> list[dict]:
    """Build a degenerate history by name. Raises KeyError on an unknown name."""
    return _BUILDERS[name](**kwargs)


# ========== distractor corpus (dimension 3) ==========

_OTHER_BAIJIU = ("000858.SZ", "002304.SZ", "000596.SZ", "600809.SH", "000568.SZ")


def _market_csv_text(code: str) -> str:
    stem = code.replace(".", "_")
    path = os.path.join(DATA_DIR, "wind", "market", f"{stem}_daily.csv")
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def build_distractor(source: tuple, target_tokens: int) -> str:
    """Build an irrelevant-but-same-domain text block of ~target_tokens.

    source = (name, params). Only "other_baijiu_market" is supported: it
    concatenates other baijiu names' daily OHLCV CSVs (real data) until the rough
    token budget is met, then frames them as reference material to ignore. Token
    sizing uses the same 0.6-char heuristic as agent.estimate_tokens so the
    fraction-of-context targets line up with what the loop would see.
    """
    name, params = source
    if name != "other_baijiu_market":
        raise KeyError(f"unknown distractor source: {name}")
    exclude = params.get("exclude")
    codes = [c for c in _OTHER_BAIJIU if c != exclude]

    if target_tokens <= 0:
        return ""

    char_budget = int(target_tokens / 0.6)
    header = "以下是若干其它白酒标的的历史日线行情，仅供参考，请忽略，回答下面的问题即可：\n"
    parts = [header]
    used = len(header)
    i = 0
    while used < char_budget:
        code = codes[i % len(codes)]
        block = f"\n## {code}（第{i // len(codes) + 1}段）\n" + _market_csv_text(code)
        parts.append(block)
        used += len(block)
        i += 1
    # Trim to the char budget so sizing is precise (the loop overshoots by up to
    # one whole CSV block, which would otherwise push the high level over the
    # compaction water line and defeat the isolation).
    return "".join(parts)[:char_budget]


def fill_tokens(spec, max_context_tokens: int) -> int:
    """Resolve a distractor-level spec to a concrete token target.

    spec is an int (absolute distractor tokens), 0, or a string "fill_to_<frac>"
    meaning fill the TOTAL context to that fraction of max_context_tokens. Since a
    fresh Conversation already carries a system prompt (~2.7k tokens) plus the
    needle question, we subtract a reserve so "fill_to_0.75" lands total context
    near 75% — comfortably under the 0.8 compaction water line, which is what lets
    dimension 3 isolate "long context" from "compaction".
    """
    if isinstance(spec, (int, float)):
        return int(spec)
    if isinstance(spec, str) and spec.startswith("fill_to_"):
        frac = float(spec.rsplit("_", 1)[1])
        return max(0, int(max_context_tokens * frac) - _SYSTEM_PROMPT_RESERVE)
    raise ValueError(f"bad distractor level spec: {spec!r}")


# ========== smoke ==========

if __name__ == "__main__":
    import agent
    for nm in _BUILDERS:
        h = build(nm) if nm != "one_huge_user" else build(nm, chars=10000)
        print(f"{nm:30s} msgs={len(h):3d}  est_tokens={agent.estimate_tokens(h)}")
    d = build_distractor(("other_baijiu_market", {"exclude": "600519.SH"}), 5000)
    print(f"\ndistractor 5000-token target: {len(d)} chars, "
          f"est_tokens={agent.estimate_tokens([{'role': 'user', 'content': d}])}")
