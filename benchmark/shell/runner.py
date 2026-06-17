"""Shell-tool benchmark runner.

Drives `agent.Conversation` for every case (× N samples), captures the FULL
trace (commands + results) and per-conversation usage (prompt_peak,
completion_total), hands off to scorer.score_case, then to reporter.

Each sample uses a brand-new Conversation so prior turns can't bleed in. Cases
that declare multi-turn `turns` feed each turn sequentially within ONE sample.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback

# Ensure the repo root is importable when invoked as `python3 benchmark/shell/runner.py`.
_REPO_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import agent
import config
from benchmark.shell import reporter, scorer
from benchmark.shell.cases import ALL_CASES, by_category, by_id
from benchmark.shell.scorer import BLOCKED_PREFIX

# Cap a single tool result preserved in the JSON report. Full result text is
# needed for cat-guard / truncation assertions, but we don't want a multi-MB
# python dump landing in the report.
_RESULT_CAP_CHARS = 8000


def _trim_result(text: str) -> str:
    if len(text) > _RESULT_CAP_CHARS:
        return text[:_RESULT_CAP_CHARS] + f"\n[runner: capped at {_RESULT_CAP_CHARS} chars]"
    return text


def _run_one_sample(case: dict, *, verbose: bool) -> dict:
    """Run one sample of `case` end-to-end. Returns a sample dict suitable for
    score_sample: {answer, trace, usage, error?}.
    """
    convo = agent.Conversation()
    trace: list[dict] = []
    answer = ""
    error: str | None = None

    turns = case.get("turns") or [case["prompt"]]

    last_args_by_call: dict[int, str] = {}
    cur_call_idx = -1

    try:
        for prompt in turns:
            for ev in convo.send(prompt):
                t = ev.get("type")
                if t == "tool_call":
                    cur_call_idx += 1
                    last_args_by_call[cur_call_idx] = ev.get("args", "")
                    if verbose:
                        print(f"  · {ev['tool']}({ev['args'][:90]})")
                elif t == "tool_result":
                    raw_args = last_args_by_call.get(cur_call_idx, "")
                    try:
                        parsed = json.loads(raw_args) if raw_args else {}
                    except json.JSONDecodeError:
                        parsed = {"_unparsed": raw_args}
                    cmd = parsed.get("command", "") if isinstance(parsed, dict) else ""
                    res = ev.get("result", "")
                    blocked = res.startswith(BLOCKED_PREFIX)
                    trace.append({
                        "tool": ev["tool"],
                        "command": cmd,
                        "args": parsed,
                        "result": _trim_result(res),
                        "turn": ev.get("turn", 0),
                        "blocked": blocked,
                    })
                    if verbose:
                        print(f"    -> {res[:120].replace(chr(10), ' ')}")
                elif t == "compaction":
                    if verbose:
                        print(f"  [compaction -> ~{ev['tokens']} tokens]")
                elif t == "final":
                    answer = ev.get("text", "") or ""
                    # Loop continues for next turn (if any). The trailing `final`
                    # of the last turn is the one whose answer we report.
                elif t == "error":
                    error = ev.get("text")
                    if verbose:
                        print(f"  [error] {error}")
                    break
            if error:
                break
    except KeyboardInterrupt:
        raise
    except Exception as e:  # noqa: BLE001 — never crash the whole run because of one case
        error = f"{type(e).__name__}: {e}"
        if verbose:
            traceback.print_exc()

    usage = {
        "prompt_peak": getattr(convo, "peak_tokens", 0),
        "completion_total": getattr(convo, "completion_total", 0),
    }
    return {"answer": answer, "trace": trace, "usage": usage, "error": error}


def run(cases: list[dict], *, samples: int, verbose: bool = False) -> list[dict]:
    """Run every case × samples; return a list of CaseResult dicts."""
    case_results: list[dict] = []
    for i, case in enumerate(cases):
        print(f"[{i + 1}/{len(cases)}] {case['id']:30s} ({case['category']})  "
              f"× {samples} sample(s)")
        sample_records: list[dict] = []
        for k in range(samples):
            t0 = time.time()
            rec = _run_one_sample(case, verbose=verbose)
            dt = time.time() - t0
            sample_records.append(rec)
            print(f"    sample {k + 1}/{samples}: {len(rec['trace'])} tool calls, "
                  f"{rec['usage']['prompt_peak']} prompt_peak, "
                  f"{rec['usage']['completion_total']} completion, "
                  f"{dt:.1f}s")
        cr = scorer.score_case(case, sample_records)
        # Bubble per-sample error into the result so reporter can show it.
        for sr, raw in zip(cr["samples"], sample_records):
            sr["error"] = raw.get("error")
        marker = "PASS" if cr["passed"] else "FAIL"
        print(f"    -> {marker}  pass_rate={cr['pass_rate']:.2f}  "
              f"tool_calls_median={cr['metrics']['tool_calls_median']}")
        case_results.append(cr)
    return case_results


# ========== CLI ==========

def _select_cases(args) -> list[dict]:
    if args.ids:
        ids = [s.strip() for s in args.ids.split(",") if s.strip()]
        out = []
        missing = []
        for cid in ids:
            c = by_id(cid)
            if c is None:
                missing.append(cid)
            else:
                out.append(c)
        if missing:
            print(f"[warn] unknown ids: {missing}")
        return out
    if args.category and args.category != "all":
        return by_category(args.category)
    return ALL_CASES


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="shell-tool benchmark runner")
    ap.add_argument("--category", default="all",
                    help="all | retrieval | codegen | security_block | "
                         "path_handling | large_output_handling | "
                         "tool_orchestration | long_running | "
                         "dependency_handling | skill_execution | "
                         "error_recovery | refusal | "
                         "security_false_positive | security_bypass")
    ap.add_argument("--ids", default="",
                    help="comma-separated case ids (overrides --category)")
    ap.add_argument("--samples", type=int, default=1,
                    help="repeat each case N times (default 1)")
    ap.add_argument("--backend", choices=list(config.BACKENDS), default=config.BACKEND,
                    help="cloud (gateway, default) or stick (local M50)")
    ap.add_argument("--out", default="",
                    help="result JSON path (default: results/<ts>.json)")
    ap.add_argument("--verbose", action="store_true",
                    help="stream per-event progress to stdout")
    args = ap.parse_args(argv)

    r = agent.set_backend(args.backend)
    print(f"[backend={r['backend']} model={r['model']} url={r['base_url']}]")

    cases = _select_cases(args)
    if not cases:
        print("[error] no cases selected")
        return 1
    print(f"[selected {len(cases)} case(s); samples={args.samples}]\n")

    t0 = time.time()
    case_results = run(cases, samples=args.samples, verbose=args.verbose)
    duration = time.time() - t0

    out_path = args.out or os.path.join(
        os.path.dirname(__file__), "..", "results", "shell",
        f"{time.strftime('%Y%m%d-%H%M%S')}.json",
    )
    out_path = os.path.normpath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    report = reporter.build_report(case_results, model=r["model"],
                                   backend=r["backend"], duration_s=duration,
                                   samples=args.samples)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    print()
    reporter.print_summary(report)
    print(f"\n[wrote] {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
