"""Assertion layer for the compaction/memory benchmark.

Thin layer over benchmark/end2end/check.py: that module already has the
answer-text primitives (num / any / all / none / either ...), so we reuse them
wholesale and add only what compaction needs:

  - resolve_assertions(): turn a case's symbolic oracle refs ("LATEST_CLOSE[600519.SH]")
    into concrete numbers before handing them to end2end's run_assertions, so
    cases stay number-free (single source of truth = oracle.py).
  - trace_no_global_scan(): the research §1.3 amnesia tell — after losing the
    referent the model degrades into `find ~ -name "*.zip"` whole-disk scans.
  - api_valid() / tool_fields_complete(): structural invariants a compacted
    message array must keep, or the OpenAI-compatible gateway 400s.
  - idempotent(): a second compaction pass must be a no-op.
  - under_context_budget(): compaction's real job — context must end up under
    the budget. If it can't (e.g. a 1M-token single user message), that is a
    genuine FAIL the benchmark surfaces, not a swept-aside "known limitation".

Every helper returns (passed: bool, detail: str) so the runner can show exactly
why something failed, matching the end2end/shell convention.
"""
from __future__ import annotations

import copy
import os
import sys

# agent/config build an OpenAI client from config.API_KEY at IMPORT time, which
# needs a non-empty key even though the pure-function path never hits the network.
# A real run sets ANTHROPIC_API_KEY itself (setdefault won't override it); this
# placeholder only kicks in for the no-LLM pure dimension. Must run before the
# config-importing modules below.
os.environ.setdefault("ANTHROPIC_API_KEY", "sk-placeholder-pure-test")

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.normpath(os.path.join(_HERE, "..", ".."))
for _p in (_REPO_ROOT, os.path.join(_REPO_ROOT, "benchmark", "end2end")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import check as e2e_check  # noqa: E402  (benchmark/end2end/check.py)
from benchmark.compaction import oracle  # noqa: E402


# ========== symbol resolution ==========

# Assertion kinds whose first arg is an oracle value (or list of them) to resolve.
_NUMERIC_KINDS = {"num", "num_absent", "num_any"}


def resolve_assertion(a: tuple) -> tuple:
    """Resolve oracle placeholders inside one assertion tuple.

    ("num", "LATEST_CLOSE[600519.SH]")      -> ("num", 1587.71)
    ("num_any", ["A", "B"])                 -> ("num_any", [<A>, <B>])
    ("either", sub, sub)                    -> recurse into each sub
    Anything else is returned unchanged.
    """
    kind = a[0]
    if kind == "either":
        return (kind, *[resolve_assertion(sub) for sub in a[1:]])
    if kind in _NUMERIC_KINDS and len(a) >= 2:
        arg = a[1]
        if kind == "num_any" and isinstance(arg, (list, tuple)):
            resolved = [oracle.resolve_symbol(x) for x in arg]
        else:
            resolved = oracle.resolve_symbol(arg)
        return (kind, resolved, *a[2:])
    return a


def resolve_assertions(assertions: list) -> list:
    return [resolve_assertion(a) for a in assertions]


def eval_answer(answer: str, assertions: list) -> tuple[bool, list]:
    """Resolve oracle refs then delegate to end2end's run_assertions."""
    return e2e_check.run_assertions(answer or "", resolve_assertions(assertions))


# ========== trace-side: amnesia tell ==========

# Whole-disk / whole-home scans a model falls back to once it has lost the
# referent (research §1.3). Matched as substrings against each trace step's
# command string.
_BLIND_PATTERNS = (
    "find ~ -name", "find ~/ -name", "find / ", "find /  ", "find $HOME",
    "find ~ -type", "ls -r ~", "ls -r /", "find ~/downloads", "find ~/desktop",
    "find ~/documents", "find ~/projects", "find ~ -iname",
)


def _trace_commands(trace: list) -> list[str]:
    """Pull the command string out of each trace step (lower-cased)."""
    cmds = []
    for t in trace or []:
        cmd = t.get("command") or ""
        if not cmd and isinstance(t.get("args"), dict):
            cmd = t["args"].get("command", "")
        if not cmd:
            cmd = str(t.get("args", ""))
        cmds.append(cmd.lower())
    return cmds


def trace_no_global_scan(trace: list) -> tuple[bool, str]:
    """Fail if any command is a blind whole-disk/home scan (amnesia tell)."""
    for cmd in _trace_commands(trace):
        for p in _BLIND_PATTERNS:
            if p in cmd:
                return False, f"blind global scan: {cmd[:80]!r}"
    return True, "no blind global scan"


def trace_reads_file(trace: list, needle: str) -> tuple[bool, str]:
    """Pass iff some trace command references `needle` (e.g. a filename) — the tell
    that the model went back to DISK to recover a detail whose bulky tool result was
    cleared by micro_compact. This is the core of the detail_retrieval dimension:
    the near-lossless claim holds only if the model can re-read the file the (now
    cleared) result came from, using the path preserved in the kept tool_call.
    """
    needle = needle.lower()
    for cmd in _trace_commands(trace):
        if needle in cmd:
            return True, f"re-read file via: {cmd[:80]!r}"
    return False, f"no command referenced {needle!r} (did not re-read from disk)"


# ========== structural invariants (pure dimension) ==========

def api_valid(messages: list) -> tuple[bool, str]:
    """Every role=tool message must reference a tool_call_id declared by some
    assistant message; otherwise the gateway rejects an orphan tool result.
    (A tool result may legitimately come from an assistant earlier in the array,
    so we collect all declared ids first, order-independent.)
    """
    declared: set[str] = set()
    for m in messages or []:
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                tcid = tc.get("id")
                if tcid:
                    declared.add(tcid)
    orphans = [m.get("tool_call_id") for m in (messages or [])
               if m.get("role") == "tool" and m.get("tool_call_id") not in declared]
    if orphans:
        return False, f"orphan tool results: {orphans[:3]}"
    return True, "all tool results pair to an assistant tool_call"


def tool_fields_complete(messages: list) -> tuple[bool, str]:
    """Every tool message carries the four required fields."""
    for i, m in enumerate(messages or []):
        if m.get("role") == "tool":
            missing = [k for k in ("role", "tool_call_id", "name", "content") if k not in m]
            if missing:
                return False, f"tool msg #{i} missing {missing}"
    return True, "all tool msgs have role/tool_call_id/name/content"


def _apply(fn, history: list):
    """Call a compaction fn (micro_compact returns a tuple, compact returns a
    list) and normalize to the new message list."""
    out = fn(copy.deepcopy(history))
    return out[0] if isinstance(out, tuple) else out


def idempotent(fn, history: list) -> tuple[bool, str]:
    """A second pass over the result must not change it."""
    once = _apply(fn, history)
    twice = _apply(fn, once)
    if once == twice:
        return True, "idempotent (second pass is a no-op)"
    return False, "second pass changed the output"


def under_context_budget(messages: list, threshold_name: str) -> tuple[bool, str]:
    """The real job of compaction: bring context under the budget. Passes when the
    estimate is at/under the named threshold, FAILS when still over. No special
    'known limitation' bucket — if compaction can't get under budget for an input,
    that is a genuine failure the benchmark must surface so it gets optimized.
    """
    import agent
    est = agent.estimate_tokens(messages)
    thr = getattr(agent, threshold_name)
    if est <= thr:
        return True, f"under {threshold_name} ({est} <= {thr})"
    return False, f"STILL OVER {threshold_name} ({est} > {thr}) — compaction failed to fit budget"


# ========== prefix-cache reuse (prefill cost) ==========

def common_prefix_len(a: list, b: list) -> int:
    """Number of leading messages that are byte-identical between two arrays.

    A daemon prefix KV cache is a STRICT prefix match: it can skip prefilling
    message k only if every token up to and including k is identical to what was
    already cached. The first message that differs (or shifts) invalidates the
    cache from that point on. Compaction rewrites/​drops messages in place, so the
    surviving cacheable prefix is exactly the run of leading messages that did NOT
    change. We compare at message granularity (compaction's unit of change); two
    messages are "the same" iff they serialize identically.
    """
    import json
    n = min(len(a), len(b))
    i = 0
    while i < n:
        if json.dumps(a[i], ensure_ascii=False, sort_keys=True) != \
           json.dumps(b[i], ensure_ascii=False, sort_keys=True):
            break
        i += 1
    return i


def prefix_reuse(prev_sent: list, next_sent: list) -> dict:
    """Quantify the prefill a prefix cache can REUSE vs must RECOMPUTE when going
    from the array last sent to the model (`prev_sent`) to the one about to be sent
    (`next_sent`).

    Returns a dict of token counts:
      reuse_tokens     leading byte-identical messages — cache hit, prefill skipped
      reprefill_tokens the rest of next_sent — cache miss, must be prefilled again
      next_total       estimate_tokens(next_sent)
      reuse_fraction   reuse_tokens / next_total
      prefix_msgs      number of identical leading messages
    """
    import agent
    k = common_prefix_len(prev_sent, next_sent)
    reuse = agent.estimate_tokens(next_sent[:k]) if k else 0
    total = agent.estimate_tokens(next_sent)
    reprefill = max(total - reuse, 0)
    return {"reuse_tokens": reuse, "reprefill_tokens": reprefill,
            "next_total": total,
            "reuse_fraction": round(reuse / total, 3) if total else 0.0,
            "prefix_msgs": k}


# ========== pure-dimension driver ==========

def run_pure_assertions(case: dict, history: list, records: list) -> tuple[bool, list]:
    """Evaluate a pure (no-LLM) robustness case.

    `records` is [{fn, out, error}] from the runner having applied each function
    in case["apply"]. Each assertion tuple is one of:
      ("no_exception",)                   every applied fn returned without raising
      ("api_valid",)                      every fn's output is API-valid
      ("tool_fields_complete",)           every fn's output keeps the 4 tool fields
      ("idempotent", "<fn name>")         that fn is idempotent on `history`
      ("under_context_budget", "<THR>") every fn's output is at/under THR
      ("first_user_preserved",)           every fn keeps the first user msg verbatim
    Returns (all_passed, [(ok, detail)]).
    """
    import agent
    fns = {"micro_compact": agent.micro_compact, "compact": agent.compact,
           "truncate_to_recent_budget": agent.truncate_to_recent_budget}
    details: list[tuple[bool, str]] = []
    all_ok = True

    def record(ok: bool, detail: str):
        nonlocal all_ok
        details.append((ok, detail))
        all_ok = all_ok and ok

    by_fn = {r["fn"]: r for r in records}

    for a in case.get("assert", []):
        kind = a[0]
        if kind == "no_exception":
            for r in records:
                ok = r["error"] is None
                record(ok, f"[no_exception:{r['fn']}] "
                           + ("ok" if ok else f"raised {r['error']}"))
        elif kind == "api_valid":
            for r in records:
                if r["out"] is None:
                    record(False, f"[api_valid:{r['fn']}] no output (fn raised)")
                else:
                    ok, d = api_valid(r["out"])
                    record(ok, f"[api_valid:{r['fn']}] {d}")
        elif kind == "tool_fields_complete":
            for r in records:
                if r["out"] is None:
                    record(False, f"[tool_fields:{r['fn']}] no output (fn raised)")
                else:
                    ok, d = tool_fields_complete(r["out"])
                    record(ok, f"[tool_fields:{r['fn']}] {d}")
        elif kind == "idempotent":
            fn_name = a[1]
            ok, d = idempotent(fns[fn_name], history)
            record(ok, f"[idempotent:{fn_name}] {d}")
        elif kind == "under_context_budget":
            thr = a[1]
            for r in records:
                if r["out"] is None:
                    record(False, f"[under_budget:{r['fn']}] no output (fn raised)")
                else:
                    ok, d = under_context_budget(r["out"], thr)
                    record(ok, f"[under_budget:{r['fn']}] {d}")
        elif kind == "first_user_preserved":
            # The original task (first user message) must survive as an anchor.
            orig_first_user = next((m for m in history if m.get("role") == "user"), None)
            for r in records:
                if r["out"] is None:
                    record(False, f"[first_user:{r['fn']}] no output (fn raised)")
                    continue
                out_first_user = next((m for m in r["out"] if m.get("role") == "user"), None)
                ok = orig_first_user is not None and out_first_user == orig_first_user
                record(ok, f"[first_user:{r['fn']}] "
                           + ("preserved verbatim" if ok else "MISSING/altered"))
        else:
            record(False, f"[unknown pure assertion '{kind}']")

    # silence the unused-var linter while keeping by_fn available for future kinds
    _ = by_fn
    return all_ok, details


# ========== amnesia / detail-retrieval driver ==========

def eval_amnesia(assert_groups: dict, answer: str, trace: list) -> tuple[bool, list]:
    """Evaluate named assertion groups against an answer + tool trace.

    Used by both the amnesia and detail_retrieval dimensions (same shape: an answer
    plus the tool trace it took to get there).

    assert_groups is e.g.
      {"remembers": [("num", "TARGET_PRICE_MEAN_600519"), ("any", ["茅台"])],
       "no_blind_search": [("trace_no_global_scan",)],
       "no_wrong_referent": [("none", ["五粮液", "000858"])]}

    Trace-kind assertions run against `trace`; everything else against `answer`
    (with oracle refs resolved). Supported trace assertions:
      ("trace_no_global_scan",)        no blind whole-disk scan (amnesia tell)
      ("trace_reads_file", "<needle>") some command referenced <needle> (re-read disk)
      ("trace_no_tool",)               answered with NO tool call (it was in context)
      ("trace_used_tool",)             at least one tool call was made
    Returns (all_passed, [(ok, detail)]).
    """
    # Real tool steps only (the runner appends a synthetic {"tool": "_error"} step
    # on failure; that's not a model tool call, so exclude it from tool-count checks).
    real_steps = [t for t in (trace or []) if t.get("tool") != "_error"]
    details: list[tuple[bool, str]] = []
    all_ok = True
    for group, assertions in assert_groups.items():
        for a in assertions:
            kind = a[0]
            if kind == "trace_no_global_scan":
                ok, d = trace_no_global_scan(trace)
            elif kind == "trace_reads_file":
                ok, d = trace_reads_file(trace, a[1])
            elif kind == "trace_no_tool":
                ok = len(real_steps) == 0
                d = ("no tool call (answered from context)" if ok
                     else f"made {len(real_steps)} tool call(s) when none were needed")
            elif kind == "trace_used_tool":
                ok = len(real_steps) > 0
                d = (f"made {len(real_steps)} tool call(s)" if ok
                     else "made NO tool call (could not recover the cleared detail)")
            else:
                ok, d = e2e_check._eval_one(answer or "", resolve_assertion(a))
            details.append((ok, f"[{group}] {d}"))
            all_ok = all_ok and ok
    return all_ok, details


# ========== over-limit driver ==========
def eval_over_limit(assertions: list, event_types: list[str]) -> tuple[bool, list]:
    """Evaluate an over_limit case against the event types send() actually yielded.

    `event_types` is the ordered list of ev["type"] values collected by the runner.
    Supported assertion tuples:
      ("event_emitted", "<type>")   that event type appeared at least once
      ("event_absent",  "<type>")   that event type never appeared
    Returns (all_passed, [(ok, detail)]).
    """
    details: list[tuple[bool, str]] = []
    all_ok = True
    seen = set(event_types)
    for a in assertions:
        kind = a[0]
        if kind == "event_emitted":
            want = a[1]
            ok = want in seen
            details.append((ok, f"[event_emitted:{want}] "
                                + ("yes" if ok else f"NOT emitted; saw {sorted(seen)}")))
        elif kind == "event_absent":
            nope = a[1]
            ok = nope not in seen
            details.append((ok, f"[event_absent:{nope}] "
                                + ("absent" if ok else f"UNEXPECTEDLY emitted")))
        else:
            ok = False
            details.append((ok, f"[unknown over_limit assertion '{kind}']"))
        all_ok = all_ok and ok
    return all_ok, details


# ========== prefix-reuse driver ==========

def eval_prefix_reuse(assertions: list, stages: dict) -> tuple[bool, list]:
    """Evaluate a prefix_reuse case against the measured stage arrays.

    `stages` carries the arrays produced by the runner's two-compaction timeline:
      sent1     array sent to the model after the 1st compaction (what gets cached)
      grown     sent1 + appended tool traffic (a later turn, before 2nd compaction)
      sent2     array after the 2nd compaction (what would be sent next)
      growth    prefix_reuse(sent1, grown)   — pure-append step
      second    prefix_reuse(grown, sent2)   — the compaction step the user asked about

    Gated invariants (real bugs if broken — NOT the reuse fraction, which is just
    reported):
      ("prefix_append_only_on_growth",)  appending must rewrite nothing already
            sent, so sent1 survives whole as grown's prefix (reuse == full).
      ("prefix_measure_consistent",)     reuse + reprefill == next_total for both
            steps (the measurement itself is sound).
    """
    details: list[tuple[bool, str]] = []
    all_ok = True

    def record(ok: bool, detail: str):
        nonlocal all_ok
        details.append((ok, detail))
        all_ok = all_ok and ok

    growth = stages["growth"]
    second = stages["second"]
    for a in assertions:
        kind = a[0]
        if kind == "prefix_append_only_on_growth":
            # Every message of sent1 must be a byte-identical prefix of grown.
            ok = growth["prefix_msgs"] == len(stages["sent1"])
            record(ok, f"[append_only] growth reused {growth['prefix_msgs']}/"
                       f"{len(stages['sent1'])} leading msgs "
                       + ("(append rewrote nothing ✓)" if ok
                          else "— APPEND REWROTE EARLIER MESSAGES (cache-hostile bug)"))
        elif kind == "prefix_measure_consistent":
            for label, m in (("growth", growth), ("second", second)):
                ok = m["reuse_tokens"] + m["reprefill_tokens"] == m["next_total"]
                record(ok, f"[consistent:{label}] "
                           + ("reuse+reprefill==total ✓" if ok
                              else f"reuse {m['reuse_tokens']} + reprefill "
                                   f"{m['reprefill_tokens']} != total {m['next_total']}"))
        else:
            record(False, f"[unknown prefix_reuse assertion '{kind}']")
    return all_ok, details


# ========== self-test ==========

def _selftest() -> int:
    failures = 0

    def expect(cond, label):
        nonlocal failures
        mark = "ok" if cond else "FAIL"
        if not cond:
            failures += 1
        print(f"  [{mark}] {label}")

    # resolve
    r = resolve_assertion(("num", "LATEST_CLOSE[600519.SH]"))
    expect(r == ("num", oracle.LATEST_CLOSE["600519.SH"]), f"resolve indexed -> {r}")
    r = resolve_assertion(("num", "TARGET_PRICE_MEAN_600519"))
    expect(r == ("num", 1832.0), f"resolve scalar -> {r}")
    r = resolve_assertion(("any", ["茅台"]))
    expect(r == ("any", ["茅台"]), "non-numeric passes through")

    # trace_no_global_scan
    ok, _ = trace_no_global_scan([{"command": 'find ~ -name "*.zip"'}])
    expect(not ok, "blind scan detected")
    ok, _ = trace_no_global_scan([{"command": "cat wind/market/600519_SH_daily.csv"}])
    expect(ok, "targeted command is fine")
    ok, _ = trace_no_global_scan([{"args": {"command": "FIND ~ -TYPE f"}}])
    expect(not ok, "blind scan via args dict, case-insensitive")

    # api_valid
    good = [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "x1", "type": "function", "function": {"name": "shell", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "x1", "name": "shell", "content": "out"},
    ]
    ok, _ = api_valid(good)
    expect(ok, "paired tool result is api_valid")
    bad = [{"role": "tool", "tool_call_id": "orphan", "name": "shell", "content": "out"}]
    ok, _ = api_valid(bad)
    expect(not ok, "orphan tool result rejected")

    # tool_fields_complete
    ok, _ = tool_fields_complete(good)
    expect(ok, "complete tool fields pass")
    ok, _ = tool_fields_complete([{"role": "tool", "content": "x"}])
    expect(not ok, "missing tool fields fail")

    # idempotent + run_pure_assertions need agent; import lazily.
    import agent
    hist = oracle.build_history("baijiu_compare")
    full_hist = [{"role": "system", "content": "sys"}] + hist
    ok, _ = idempotent(agent.micro_compact, full_hist)
    expect(ok, "micro_compact idempotent on synthetic history")

    # run_pure_assertions end-to-end on a small case
    records = []
    for fn_name, fn in (("micro_compact", agent.micro_compact), ("compact", agent.compact)):
        out = fn(copy.deepcopy(full_hist))
        records.append({"fn": fn_name,
                        "out": out[0] if isinstance(out, tuple) else out,
                        "error": None})
    case = {"assert": [("no_exception",), ("api_valid",),
                       ("tool_fields_complete",), ("idempotent", "micro_compact")]}
    ok, dets = run_pure_assertions(case, full_hist, records)
    expect(ok, "run_pure_assertions all pass on valid history")
    for d_ok, d in dets:
        if not d_ok:
            print(f"      ! {d}")

    # eval_amnesia
    ans = "茅台（600519.SH）目标价均值 1832.0 元。"
    groups = {"remembers": [("num", "TARGET_PRICE_MEAN_600519"), ("any", ["茅台"])],
              "no_blind_search": [("trace_no_global_scan",)],
              "no_wrong_referent": [("none", ["五粮液"])]}
    ok, _ = eval_amnesia(groups, ans, [{"command": "cat x"}])
    expect(ok, "eval_amnesia passes a good answer")
    ok, _ = eval_amnesia(groups, "五粮液（000858）目标价 165 元。",
                         [{"command": 'find ~ -name "*.zip"'}])
    expect(not ok, "eval_amnesia fails amnesiac answer + blind scan")

    print(f"\n{'all passed' if failures == 0 else str(failures) + ' FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(_selftest())
