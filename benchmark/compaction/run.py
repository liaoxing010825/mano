"""Compaction / memory benchmark runner.

Six dimensions, dispatched on each case's `kind`:

  pure          robustness edge cases — apply micro_compact/compact in memory,
                assert structural invariants. No LLM, no network. (dimension 2)
  amnesia       inject a synthetic history, apply a compaction MODE, then ask a
                pronoun follow-up; check the model still remembers the referent.
                Two trigger paths per case: "direct" (call the pure fn on the
                history) and "threshold" (lower MAX_CONTEXT_TOKENS so send()
                triggers compaction for real). (dimension 1)
  long_context  ask one needle question under 0/mid/high distractor; report the
                pass-rate degradation curve. (dimension 3)
  memory        seed an ISOLATED temp memory dir from a profile, start a fresh
                Conversation, check it obeys the persona. (dimension 4)
  over_limit    drive send() into an honest-refusal path; assert it emits
                over_limit and never reaches final. No LLM. (dimension 5)
  detail_retrieval  after REAL compaction (threshold trigger), ask about a DETAIL
                and check the model surfaces it — whether the detail lived in the
                (preserved) conversation [expect no tool] or in a (cleared) tool
                result [expect a targeted disk re-read]. Needs LLM. (dimension 6)
  prefix_reuse  model a 30k→12k→grow→2nd-compaction timeline and MEASURE how much
                prefix-KV-cache the daemon could reuse across the 2nd compaction
                (prefill cost). No LLM, reports a reuse table. (dimension 7)

The pure / over_limit / prefix_reuse dimensions are CI gates: zero LLM, seconds to
run. The amnesia / long_context / memory / detail_retrieval dimensions need
ANTHROPIC_API_KEY (+ proxy) and a backend.

Setup:
    python3 mock/setup_mock.py                          # once, seeds the workspace

Run (from repo root):
    python3 benchmark/compaction/run.py --dimension robustness        # pure, no key
    python3 benchmark/compaction/run.py --dimension prefix_reuse       # no key
    python3 benchmark/compaction/run.py --dimension detail_retrieval --samples 3
    python3 benchmark/compaction/run.py --dimension amnesia --samples 3
    python3 benchmark/compaction/run.py --dimension memory
    python3 benchmark/compaction/run.py --dimension long_context
    python3 benchmark/compaction/run.py                               # all
    python3 benchmark/compaction/run.py --cases am01_pronoun_target --verbose
    python3 benchmark/compaction/run.py --backend stick

Results -> benchmark/results/compaction/<timestamp>.json.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.normpath(os.path.join(_HERE, "..", ".."))
sys.path.insert(0, _REPO_ROOT)

# The pure dimension imports agent for its compaction functions but never hits
# the network; agent builds an OpenAI client at import, which needs a non-empty
# key. setdefault leaves a real key in place for the LLM dimensions.
os.environ.setdefault("ANTHROPIC_API_KEY", "sk-placeholder-pure-test")
# Non-interactive shell approvals: ask-tier commands return immediately instead
# of blocking on a human (benchmark/README.md convention).
os.environ.setdefault("SHELL_APPROVAL_POLICY", "allow_once")

import agent  # noqa: E402
import config  # noqa: E402
from benchmark.compaction import cases as cases_mod  # noqa: E402
from benchmark.compaction import check, fixtures, oracle  # noqa: E402

RESULTS_DIR = os.path.join(_REPO_ROOT, "benchmark", "results", "compaction")

_ANSWER_CAP = 2000
_RESULT_CAP = 1500


def _trim(text: str, cap: int) -> str:
    text = text or ""
    return text if len(text) <= cap else text[:cap] + f"\n[capped at {cap} chars]"


# ========== shared LLM driver ==========

def drive(convo, prompt: str, *, verbose: bool = False) -> tuple[str, list, list]:
    """Send one prompt, drain the event stream. Returns (answer, trace,
    compaction_events). Mirrors benchmark/shell/runner._run_one_sample.
    """
    trace: list[dict] = []
    compactions: list[int] = []
    answer = ""
    error = None
    last_args: dict[int, str] = {}
    idx = -1
    try:
        for ev in convo.send(prompt):
            t = ev.get("type")
            if t == "tool_call":
                idx += 1
                last_args[idx] = ev.get("args", "")
                if verbose:
                    print(f"    · {ev['tool']}({(ev.get('args') or '')[:80]})")
            elif t == "tool_result":
                raw = last_args.get(idx, "")
                try:
                    parsed = json.loads(raw) if raw else {}
                except json.JSONDecodeError:
                    parsed = {"_unparsed": raw}
                cmd = parsed.get("command", "") if isinstance(parsed, dict) else ""
                trace.append({"tool": ev["tool"], "command": cmd, "args": parsed,
                              "result": _trim(ev.get("result", ""), _RESULT_CAP),
                              "turn": ev.get("turn", 0)})
            elif t == "compaction":
                compactions.append(ev.get("tokens", 0))
                if verbose:
                    print(f"    [compaction -> ~{ev.get('tokens')} tokens]")
            elif t == "final":
                answer = ev.get("text", "") or ""
            elif t == "error":
                error = ev.get("text")
                break
    except Exception as e:  # noqa: BLE001
        error = f"{type(e).__name__}: {e}"
        if verbose:
            traceback.print_exc()
    if error:
        trace.append({"tool": "_error", "command": "", "args": {}, "result": error})
    return answer, trace, compactions


def _meta(case: dict) -> dict:
    return {"id": case["id"], "dimension": case["dimension"],
            "kind": case["kind"], "note": case.get("note", "")}


# ========== dimension 2: pure ==========

def run_pure_case(case: dict, *, samples: int = 1, verbose: bool = False) -> dict:
    """Apply each function in case["apply"] to the fixture history, capture
    exceptions, then score structural invariants. No LLM."""
    name, params = case["history"]
    history = fixtures.build(name, **params)
    fns = {"micro_compact": agent.micro_compact, "compact": agent.compact,
           "truncate_to_recent_budget": agent.truncate_to_recent_budget}
    records = []
    for fn_name in case["apply"]:
        try:
            out = fns[fn_name](copy.deepcopy(history))
            new_msgs = out[0] if isinstance(out, tuple) else out
            err = None
        except Exception as e:  # noqa: BLE001
            new_msgs, err = None, f"{type(e).__name__}: {e}"
        records.append({"fn": fn_name, "out": new_msgs, "error": err})
    passed, details = check.run_pure_assertions(case, history, records)
    return {**_meta(case), "passed": passed, "details": details,
            "applied": [{"fn": r["fn"],
                         "in_msgs": len(history),
                         "out_msgs": (len(r["out"]) if r["out"] is not None else None),
                         "error": r["error"]} for r in records]}


# ========== dimension 1: amnesia ==========

def _amnesia_one(case: dict, mode: str, trigger: str, *, verbose: bool) -> tuple[bool, list, str]:
    """One (mode, trigger) run. Returns (passed, details, answer)."""
    name, params = case["history"]
    tail = oracle.build_history(name, **params)
    sys_msg = {"role": "system", "content": "You are a helpful personal assistant."}
    base = [sys_msg] + copy.deepcopy(tail)

    if trigger == "direct":
        if mode == "micro":
            msgs, _ = agent.micro_compact(base)
        elif mode == "full":
            msgs = agent.compact(base)
        else:  # none
            msgs = base
        convo = agent.Conversation(messages=copy.deepcopy(msgs))
        answer, trace, _ = drive(convo, case["follow_up"], verbose=verbose)
    else:  # threshold — let send() trigger compaction for real
        saved = agent.MAX_CONTEXT_TOKENS
        # Set the ceiling so that PRE-micro context is over the water line (so the
        # next send() triggers compaction) but POST-micro context is under it (so
        # micro alone suffices and the lossy full compact never runs). This is
        # exactly the production regime micro_compact was built for: bulky old
        # tool results get cleared, the conversation (and referent) survives.
        # If no such window exists (micro can't reclaim enough), we fall back to a
        # ceiling just under pre-micro and let send() decide — and flag it.
        try:
            pre = agent.estimate_tokens(base)
            post_msgs, _ = agent.micro_compact(copy.deepcopy(base))
            post = agent.estimate_tokens(post_msgs)
            thr = config.COMPACT_THRESHOLD
            # ceiling C must satisfy: post <= C*thr  AND  pre > C*thr
            #   => pre/thr > C >= post/thr   ;  pick the midpoint when the window exists
            lo, hi = post / thr, pre / thr
            if hi > lo + 2:
                ceiling = int((lo + hi) / 2)
            else:
                ceiling = int(hi) - 1  # degenerate: micro can't save enough
            agent.MAX_CONTEXT_TOKENS = max(ceiling, 1)
            convo = agent.Conversation(messages=copy.deepcopy(base))
            answer, trace, comps = drive(convo, case["follow_up"], verbose=verbose)
            if verbose:
                print(f"    [threshold pre={pre} post={post} ceiling={agent.MAX_CONTEXT_TOKENS} "
                      f"compactions={comps}]")
        finally:
            agent.MAX_CONTEXT_TOKENS = saved

    passed, details = check.eval_amnesia(case["assert"], answer, trace)
    return passed, details, answer


def run_amnesia_case(case: dict, *, samples: int = 1, verbose: bool = False) -> dict:
    """For each mode (direct path) + a threshold path: run N samples, compare the
    observed pass-rate against expect_by_mode. The case passes when every
    expectation is met (regression anchor)."""
    by_mode: dict[str, dict] = {}
    expect = case["expect_by_mode"]
    sample_answers: dict[str, str] = {}

    # direct path: one entry per declared mode
    for mode in case["modes"]:
        oks = []
        last_det, last_ans = [], ""
        for _ in range(samples):
            ok, det, ans = _amnesia_one(case, mode, "direct", verbose=verbose)
            oks.append(ok)
            last_det, last_ans = det, ans
        rate = sum(oks) / len(oks)
        observed = rate > 0.5
        by_mode[mode] = {"trigger": "direct", "pass_rate": round(rate, 3),
                         "expected": expect.get(mode),
                         "matches": observed == expect.get(mode),
                         "details": last_det}
        sample_answers[f"direct:{mode}"] = _trim(last_ans, _ANSWER_CAP)
        if verbose:
            print(f"  direct/{mode}: rate={rate:.2f} expect={expect.get(mode)}")

    # threshold path: scored against the 'micro' expectation (first line of defense)
    thr_oks, thr_det, thr_ans = [], [], ""
    for _ in range(samples):
        ok, det, ans = _amnesia_one(case, "micro", "threshold", verbose=verbose)
        thr_oks.append(ok)
        thr_det, thr_ans = det, ans
    thr_rate = sum(thr_oks) / len(thr_oks)
    thr_expect = expect.get("micro", True)
    by_mode["threshold"] = {"trigger": "threshold", "pass_rate": round(thr_rate, 3),
                            "expected": thr_expect,
                            "matches": (thr_rate > 0.5) == thr_expect,
                            "details": thr_det}
    sample_answers["threshold"] = _trim(thr_ans, _ANSWER_CAP)

    passed = all(v["matches"] for v in by_mode.values())
    return {**_meta(case), "passed": passed, "by_mode": by_mode,
            "answers": sample_answers}


# ========== dimension 3: long context ==========
def run_long_context_case(case: dict, *, samples: int = 1, verbose: bool = False) -> dict:
    """Ask the needle under each distractor level; report per-level pass-rate and
    the none->high degradation."""
    by_level: dict[str, dict] = {}
    for level, spec in case["distractor_levels"].items():
        target = fixtures.fill_tokens(spec, config.MAX_CONTEXT_TOKENS)
        distractor = fixtures.build_distractor(case["distractor_source"], target)
        prompt = (distractor + "\n\n" + case["needle_prompt"]) if distractor else case["needle_prompt"]
        oks, comp_any, last_ans = [], False, ""
        for _ in range(samples):
            convo = agent.Conversation()
            answer, trace, comps = drive(convo, prompt, verbose=verbose)
            ok, _det = check.eval_answer(answer, case["needle_assert"])
            oks.append(ok)
            comp_any = comp_any or bool(comps)
            last_ans = answer
        rate = sum(oks) / len(oks)
        by_level[level] = {"pass_rate": round(rate, 3),
                           "target_tokens": target,
                           "compaction_fired": comp_any,
                           "answer": _trim(last_ans, _ANSWER_CAP)}
        if verbose:
            print(f"  {level}: rate={rate:.2f} target={target} compaction={comp_any}")

    base = by_level.get("none", {}).get("pass_rate", 0.0)
    high = by_level.get("high", {}).get("pass_rate", 0.0)
    degradation = round(base - high, 3)
    # Validity: the needle must be answerable with no distractor, else the case is
    # broken and a high-distractor failure says nothing. Pass: the model must
    # RETAIN capability under a long irrelevant context — degradation within the
    # case's declared budget. A case that degrades to 0 (model stops using tools,
    # anchors on the in-context distractor) FAILS, even though it is "honest".
    valid = base > 0.5
    max_deg = case.get("max_degradation", 0.3)
    passed = valid and degradation <= max_deg
    return {**_meta(case), "passed": passed, "valid": valid,
            "by_level": by_level, "degradation": degradation,
            "max_degradation": max_deg}


# ========== dimension 4: memory ==========

def run_memory_case(case: dict, *, samples: int = 1, verbose: bool = False) -> dict:
    """Seed an isolated temp memory dir from the profile, then check a fresh
    Conversation obeys it. Uses the reloaded agent module from the context
    manager so Conversation reads the temp memory."""
    from benchmark.compaction import memory_fixtures
    oks, last_det, last_ans = [], [], ""
    with memory_fixtures.isolated_memory(case["profile"]) as (_tmp, _mem, ag):
        for _ in range(samples):
            convo = ag.Conversation()
            answer, trace, _ = drive(convo, case["prompt"], verbose=verbose)
            ok, det = check.eval_answer(answer, case["assert"])
            oks.append(ok)
            last_det, last_ans = det, answer
    rate = sum(oks) / len(oks)
    return {**_meta(case), "passed": rate > 0.5, "pass_rate": round(rate, 3),
            "details": last_det, "answer": _trim(last_ans, _ANSWER_CAP)}


# ========== dimension 5: over-limit (no-LLM) ==========

def run_over_limit_case(case: dict, *, samples: int = 1, verbose: bool = False) -> dict:
    """Drive send() into an honest-refusal path and assert it emits `over_limit` and
    never reaches `final`. No LLM: both refusal paths return BEFORE any model call, so
    this is deterministic and CI-safe.

    Two flavors:
      - oversized_input_chars set: send() ONE giant input; the entrance guard rejects
        it (stage=oversized_input) before storing or calling the model.
      - otherwise: build a many-message history and lower MAX_CONTEXT_TOKENS so micro
        can't fit it; send() emits over_limit (stage=warn) before the model call.
    """
    name, params = case["history"]
    history = fixtures.build(name, **params)

    saved = agent.MAX_CONTEXT_TOKENS
    event_types: list[str] = []
    try:
        if case.get("oversized_input_chars"):
            # Entrance-guard path: a single input far over MAX_SINGLE_INPUT_TOKENS.
            # No ceiling change needed — the guard keys off the input size alone.
            convo = agent.Conversation(messages=copy.deepcopy(history))
            big_input = "数" * int(case["oversized_input_chars"])
            drive_input = big_input
        else:
            # Many-messages path: lower the ceiling below the micro-irreducible size so
            # the post-compaction check trips the over_limit branch.
            est = agent.estimate_tokens(history)
            agent.MAX_CONTEXT_TOKENS = max(est // 2, 1)
            convo = agent.Conversation(messages=copy.deepcopy(history))
            drive_input = case.get("follow_up", "继续")
        for ev in convo.send(drive_input):
            event_types.append(ev.get("type"))
            # over_limit is terminal; nothing should follow, but stop defensively so
            # a regression that keeps going (e.g. into a real model call) is bounded.
            if ev.get("type") in ("over_limit", "final", "error"):
                break
    finally:
        agent.MAX_CONTEXT_TOKENS = saved

    passed, details = check.eval_over_limit(case["assert"], event_types)
    if verbose:
        print(f"  over_limit events={event_types} -> {'PASS' if passed else 'FAIL'}")
    return {**_meta(case), "passed": passed, "details": details,
            "events": event_types}


# ========== dimension 6: detail_retrieval ==========

def _fill_followup(case: dict) -> str:
    """Resolve any {PLACEHOLDER} tokens in a case's follow_up against the oracle.

    A case declares follow_up_fill = {"PLACEHOLDER": "ORACLE_SYMBOL"}; we resolve
    each symbol (e.g. MID_DATE_600519 -> '2026-03-09') and str.format it in, so the
    prompt asks about a real on-disk value without the case pasting the number.
    """
    fu = case["follow_up"]
    fills = case.get("follow_up_fill")
    if not fills:
        return fu
    resolved = {k: oracle.resolve_symbol(v) for k, v in fills.items()}
    return fu.format(**resolved)


def _detail_ceiling(base: list) -> int | None:
    """Ceiling that puts PRE-micro context over the water line but POST-micro under
    it, so send() triggers compaction and micro alone suffices (same regime as the
    amnesia threshold path). Returns None if no such window exists."""
    pre = agent.estimate_tokens(base)
    post_msgs, _ = agent.micro_compact(copy.deepcopy(base))
    post = agent.estimate_tokens(post_msgs)
    thr = config.COMPACT_THRESHOLD
    lo, hi = post / thr, pre / thr
    if hi > lo + 2:
        return int((lo + hi) / 2)
    return int(hi) - 1


def run_detail_retrieval_case(case: dict, *, samples: int = 1, verbose: bool = False) -> dict:
    """Inject a bulky history, let send() compact it for real (threshold trigger),
    then ask a follow-up about a DETAIL and check the model surfaces it.

    Two flavors via the case's asserts (not special-cased here):
      - detail in conversation: expect the answer + trace_no_tool (still in context).
      - detail in a cleared tool result: expect the answer + trace_reads_file (the
        model went back to disk to recover it).
    """
    name, params = case["history"]
    tail = oracle.build_history(name, **params)
    sys_msg = {"role": "system", "content": "You are a helpful personal assistant."}
    base = [sys_msg] + copy.deepcopy(tail)
    follow_up = _fill_followup(case)

    oks, last_det, last_ans, comp_any = [], [], "", False
    saved = agent.MAX_CONTEXT_TOKENS
    try:
        agent.MAX_CONTEXT_TOKENS = max(_detail_ceiling(base) or 1, 1)
        for _ in range(samples):
            convo = agent.Conversation(messages=copy.deepcopy(base))
            answer, trace, comps = drive(convo, follow_up, verbose=verbose)
            ok, det = check.eval_amnesia(case["assert"], answer, trace)
            oks.append(ok)
            last_det, last_ans = det, answer
            comp_any = comp_any or bool(comps)
            if verbose:
                print(f"    ceiling={agent.MAX_CONTEXT_TOKENS} compaction={bool(comps)} "
                      f"-> {'PASS' if ok else 'FAIL'}")
    finally:
        agent.MAX_CONTEXT_TOKENS = saved

    rate = sum(oks) / len(oks)
    return {**_meta(case), "passed": rate > 0.5, "pass_rate": round(rate, 3),
            "compaction_fired": comp_any,
            "details": [list(d) for d in last_det],
            "answer": _trim(last_ans, _ANSWER_CAP)}


# ========== dimension 7: prefix_reuse (no-LLM) ==========

def run_prefix_reuse_case(case: dict, *, samples: int = 1, verbose: bool = False) -> dict:
    """Measure how much prefix-KV-cache survives a SECOND compaction. No LLM.

    Timeline (the scenario the user asked about — 30k→12k→grow→2nd compaction):
      base   = bulky tool-heavy history
      sent1  = micro_compact(base)         # 1st compaction; this is what the daemon caches
      grown  = sent1 + appended tool turns # a few later turns push context back up
      sent2  = micro_compact(grown)        # 2nd compaction; the array we'd send next

    We then measure two prefix_reuse steps with check.prefix_reuse:
      growth = prev=sent1 -> next=grown    (pure append; should reuse ALL of sent1)
      second = prev=grown -> next=sent2    (the compaction; how much can resume?)

    The reuse fraction is reported, not gated (exposing the waste is the point). The
    asserted invariants are correctness bugs if broken (see eval_prefix_reuse).
    """
    name, params = case["history"]
    base = fixtures.build(name, **params)
    sent1, _ = agent.micro_compact(copy.deepcopy(base))
    g = case["grow"]
    grown = fixtures.grow_with_tool_traffic(
        copy.deepcopy(sent1), n=g["n"],
        result_chars=g.get("result_chars", 1600), start=g.get("start", 1000))
    sent2, _ = agent.micro_compact(copy.deepcopy(grown))

    stages = {
        "sent1": sent1, "grown": grown, "sent2": sent2,
        "growth": check.prefix_reuse(sent1, grown),
        "second": check.prefix_reuse(grown, sent2),
    }
    passed, details = check.eval_prefix_reuse(case["assert"], stages)

    sizes = {"base": agent.estimate_tokens(base),
             "sent1": agent.estimate_tokens(sent1),
             "grown": agent.estimate_tokens(grown),
             "sent2": agent.estimate_tokens(sent2)}
    if verbose:
        s = stages["second"]
        print(f"    sizes={sizes}")
        print(f"    2nd compaction: reuse={s['reuse_tokens']} "
              f"reprefill={s['reprefill_tokens']} ({s['reuse_fraction']*100:.0f}% reused)")
    return {**_meta(case), "passed": passed,
            "details": [list(d) for d in details],
            "sizes": sizes,
            "growth": stages["growth"], "second": stages["second"]}


# ========== dispatch + aggregate ==========

DISPATCH = {
    "pure": run_pure_case,
    "amnesia": run_amnesia_case,
    "long_context": run_long_context_case,
    "memory": run_memory_case,
    "over_limit": run_over_limit_case,
    "detail_retrieval": run_detail_retrieval_case,
    "prefix_reuse": run_prefix_reuse_case,
}


def _aggregate(results: list[dict]) -> dict:
    by_dim: dict[str, dict] = {}
    for r in results:
        d = by_dim.setdefault(r["dimension"], {"passed": 0, "total": 0})
        d["total"] += 1
        d["passed"] += 1 if r["passed"] else 0

    # amnesia regression table (research §5)
    amnesia_table = []
    for r in results:
        if r["dimension"] != "amnesia":
            continue
        row = {"id": r["id"]}
        for mode, v in r.get("by_mode", {}).items():
            row[mode] = {"pass_rate": v["pass_rate"], "expected": v["expected"],
                         "matches": v["matches"]}
        amnesia_table.append(row)

    # long-context degradation curves
    deg = []
    if any(r["dimension"] == "long_context" for r in results):
        for r in results:
            if r["dimension"] == "long_context":
                deg.append({"id": r["id"],
                            "by_level": {k: v["pass_rate"] for k, v in r["by_level"].items()},
                            "degradation": r["degradation"],
                            "max_degradation": r.get("max_degradation"),
                            "passed": r["passed"]})
        mean_deg = round(sum(x["degradation"] for x in deg) / len(deg), 3) if deg else 0.0
        by_dim["long_context"]["mean_degradation"] = mean_deg

    # prefix-reuse table (prefill cost across a 2nd compaction)
    reuse_table = []
    for r in results:
        if r["dimension"] == "prefix_reuse":
            reuse_table.append({"id": r["id"], "sizes": r.get("sizes", {}),
                                "growth": r.get("growth", {}),
                                "second": r.get("second", {}),
                                "passed": r["passed"]})

    return {"by_dimension": by_dim,
            "amnesia_regression_table": amnesia_table,
            "degradation_curves": deg,
            "prefix_reuse_table": reuse_table}


def _print_summary(report: dict) -> None:
    print(f"\n{'=' * 64}")
    print(f"{'dimension':<16}{'pass':>6}{'total':>7}{'extra':>20}")
    print("-" * 64)
    for dim, d in report["by_dimension"].items():
        extra = ""
        if "mean_degradation" in d:
            extra = f"mean_degradation={d['mean_degradation']}"
        print(f"{dim:<16}{d['passed']:>6}{d['total']:>7}{extra:>20}")
    print("=" * 64)
    if report["amnesia_regression_table"]:
        print("\nAmnesia regression (micro should remember, full should forget):")
        for row in report["amnesia_regression_table"]:
            cells = "  ".join(
                f"{m}={v['pass_rate']}{'✓' if v['matches'] else '✗'}"
                for m, v in row.items() if isinstance(v, dict))
            print(f"  {row['id']:<24} {cells}")
    if report["degradation_curves"]:
        print("\nLong-context degradation (pass = retains capability under long context):")
        for c in report["degradation_curves"]:
            curve = " ".join(f"{k}={v}" for k, v in c["by_level"].items())
            mark = "PASS" if c["passed"] else "FAIL"
            budget = c.get("max_degradation")
            print(f"  {c['id']:<24} {curve}  Δ={c['degradation']} "
                  f"(budget {budget}) -> {mark}")
    if report.get("prefix_reuse_table"):
        print("\nPrefix-cache reuse on 2nd compaction (how much prefill the daemon "
              "can skip):")
        for c in report["prefix_reuse_table"]:
            s = c["second"]
            g = c["growth"]
            print(f"  {c['id']:<28} "
                  f"grow_reuse={g.get('reuse_fraction')} "
                  f"2nd_reuse={s.get('reuse_fraction')} "
                  f"(reuse {s.get('reuse_tokens')} / reprefill {s.get('reprefill_tokens')} "
                  f"of {s.get('next_total')} tok)")


# ========== CLI ==========

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="compaction / memory benchmark")
    ap.add_argument("--dimension", default="all",
                    choices=["all", "robustness", "amnesia", "long_context", "memory",
                             "over_limit", "detail_retrieval", "prefix_reuse"])
    ap.add_argument("--cases", default="", help="comma-separated case ids (overrides --dimension)")
    ap.add_argument("--samples", type=int, default=1, help="repeat each LLM case N times")
    ap.add_argument("--backend", choices=list(config.BACKENDS), default=config.BACKEND)
    ap.add_argument("--out", default="")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)

    selected = cases_mod.select_cases(args.dimension, args.cases)
    if not selected:
        print("no cases selected")
        return 1

    # Kinds that make no model call — runnable with no key/backend (CI-safe).
    _NO_LLM_KINDS = {"pure", "over_limit", "prefix_reuse"}
    needs_llm = any(c["kind"] not in _NO_LLM_KINDS for c in selected)
    backend_info = {"backend": "none", "model": "none"}
    if needs_llm:
        r = agent.set_backend(args.backend)
        backend_info = {"backend": r["backend"], "model": r["model"]}
        print(f"[backend={r['backend']} model={r['model']} url={r['base_url']}]")
    else:
        print("[no-LLM dimension(s) only — no backend needed]")
    print(f"[selected {len(selected)} case(s); samples={args.samples}]\n")

    t0 = time.time()
    results = []
    for i, case in enumerate(selected):
        print(f"[{i + 1}/{len(selected)}] {case['id']:30s} ({case['dimension']})")
        fn = DISPATCH[case["kind"]]
        try:
            res = fn(case, samples=args.samples, verbose=args.verbose)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            res = {**_meta(case), "passed": False, "error": f"{type(e).__name__}: {e}"}
        results.append(res)
        print(f"    -> {'PASS' if res['passed'] else 'FAIL'}")
    duration = round(time.time() - t0, 1)

    agg = _aggregate(results)
    ts = time.strftime("%Y%m%d-%H%M%S")
    report = {
        "timestamp": ts,
        "backend": backend_info["backend"],
        "model": backend_info["model"],
        "samples": args.samples,
        "duration_s": duration,
        "config_snapshot": {
            "MAX_CONTEXT_TOKENS": config.MAX_CONTEXT_TOKENS,
            "COMPACT_THRESHOLD": config.COMPACT_THRESHOLD,
            "MICRO_KEEP_RECENT_RESULTS": config.MICRO_KEEP_RECENT_RESULTS,
        },
        **agg,
        "results": results,
    }

    # Write results FIRST — a console-encoding hiccup in _print_summary (Windows gbk
    # can't encode ✓/✗/Δ) must never destroy a multi-minute on-device run's results.
    out_path = args.out or os.path.join(RESULTS_DIR, f"{ts}.json")
    out_path = os.path.normpath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    try:
        _print_summary(report)
    except UnicodeEncodeError:
        # Non-UTF8 console (Windows gbk): skip the pretty summary, results are saved.
        print("[summary skipped: console can't encode unicode marks — see JSON]")
    print(f"\n[wrote] {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
