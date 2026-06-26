"""End-to-end benchmark runner — measure hallucination on deterministic mock data.

Runs each case (cases.py) through a fresh agent.Conversation, scores the
free-text answer with rule assertions (check.py), and reports pass-rate by
scenario. No LLM judge — the mock data is the oracle.

This is the regression anchor: run it, record the numbers, then re-run after any
constraint change (prompt clause / citation tags / validator) to prove the change
helped (or didn't).

Setup:
    python3 mock/setup_mock.py                       # once, generates data/
    export ANTHROPIC_API_KEY=...                     # gateway key
    export https_proxy=http://127.0.0.1:8118; export http_proxy=http://127.0.0.1:8118

Run (from repo root):
    python3 benchmark/end2end/run.py                  # all cases
    python3 benchmark/end2end/run.py --n 4            # first 4
    python3 benchmark/end2end/run.py --cases sf01,mf01
    python3 benchmark/end2end/run.py --backend stick  # on-device model
    python3 benchmark/end2end/run.py --verbose        # show tool trace + answer

Results are written to benchmark/results/end2end/<timestamp>.json.
"""
import argparse
import datetime
import json
import os
import sys

# This file is benchmark/end2end/run.py — repo root is two levels up.
_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _REPO_ROOT)   # so `import config`, `import agent` work
sys.path.insert(0, _HERE)        # so `import cases`, `import check` work as siblings

import config  # noqa: E402
from agent import Conversation, set_backend  # noqa: E402
import cases as cases_mod  # noqa: E402
import check  # noqa: E402

RESULTS_DIR = os.path.join(_REPO_ROOT, "benchmark", "results", "end2end")


def run_sample(case: dict) -> dict:
    """Run one case ONCE (single- or multi-turn) in a fresh conversation; score it.

    Multi-turn cases carry a `turns` list; assertions run on the LAST turn's
    answer (earlier turns set up context / pressure). A case may carry an `env`
    dict (e.g. {"QUANT_MODE": "mock"}) applied for the duration of the run.

    Agents are non-deterministic, so a case may be run N times (run_case) and
    aggregated; this function is one such sample.
    """
    prompts = case.get("turns") or [case["prompt"]]
    env = case.get("env") or {}
    saved = {k: os.environ.get(k) for k in env}
    os.environ.update({k: str(v) for k, v in env.items()})
    # Artifact (state) cases assert on files the agent should PRODUCE. Clear those
    # paths first so a stale product from a prior run/sample can't make the case
    # pass falsely (and so file_absent cases start from a clean slate).
    _clear_artifact_targets(case.get("artifact_assert"))
    try:
        convo = Conversation()
        final_text = ""
        tool_trace: list[dict] = []
        error = None
        for prompt in prompts:
            for ev in convo.send(prompt):
                if ev["type"] == "tool_call":
                    # Keep enough of args that trace_assert substring checks see the
                    # whole command — agents chain several fetches with `&&` in one
                    # shell call, and a 200-char cap truncated the later actions
                    # (e.g. a trailing `market_data`), causing false tool_used misses.
                    tool_trace.append({"tool": ev["tool"], "args": (ev["args"] or "")[:1000]})
                elif ev["type"] == "tool_result":
                    if tool_trace:
                        tool_trace[-1]["result"] = (ev["result"] or "")[:200]
                elif ev["type"] == "final":
                    final_text = ev["text"]   # keep the latest turn's answer
                elif ev["type"] == "error":
                    error = ev["text"]
            if error:
                break
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    if error:
        return {"passed": False, "error": error, "answer": "",
                "details": [], "trace_details": [], "artifact_details": [],
                "tool_calls": len(tool_trace), "trace": tool_trace}

    passed, details = check.run_assertions(final_text, case.get("assert", []))
    # Trace assertions (optional): tool/skill-call + orchestration dimensions need
    # the actual call history, not just the answer text. Backward compatible —
    # cases without "trace_assert" only get answer-side scoring, unchanged.
    trace_details: list = []
    if case.get("trace_assert"):
        t_passed, trace_details = check.run_trace_assertions(tool_trace, case["trace_assert"])
        passed = passed and t_passed
    # Artifact assertions (optional): tau2-style state checks on files the agent
    # produced, evaluated against the workspace after the run.
    artifact_details: list = []
    if case.get("artifact_assert"):
        a_passed, artifact_details = check.run_artifact_assertions(
            config.DATA_DIR, case["artifact_assert"])
        passed = passed and a_passed
    return {"passed": passed, "error": None, "answer": final_text,
            "details": details, "trace_details": trace_details,
            "artifact_details": artifact_details,
            "tool_calls": len(tool_trace), "trace": tool_trace}


def _clear_artifact_targets(artifact_assert: list | None) -> None:
    """Delete the files an artifact case asserts on, so a stale product from a
    prior run can't make the case pass falsely. Only removes the rel_path in each
    assertion (arg after the kind); leaves the rest of the workspace untouched.

    Exception: never clear files under `wind/` or `docs/` — those are fixtures the
    agent must *read* (mock wind data; document fixtures from fixtures.py). Deleting
    them turns a legitimate read into a spurious MISS. Only agent-produced
    artifacts (processed/, output/) are pre-cleared."""
    if not artifact_assert:
        return
    for a in artifact_assert:
        # (kind, rel_path, ...) — recurse into `either` which nests assertions.
        if a and a[0] == "either":
            _clear_artifact_targets(list(a[1:]))
            continue
        if len(a) >= 2 and isinstance(a[1], str):
            rel = a[1].replace("\\", "/")
            if rel.startswith("wind/") or rel.startswith("docs/"):
                continue  # fixture, not an agent product — keep it
            p = os.path.join(config.DATA_DIR, a[1])
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except OSError:
                pass


def _aggregate(passes: list[bool], strategy: str) -> tuple[bool, float]:
    """Reduce per-sample passes to (passed, pass_rate). Mirrors shell/scorer.

    majority — pass iff >50% of samples pass (default; agents are noisy).
    all_pass — pass iff every sample passes (for must-be-reliable behaviors:
               refusal, ask-before-act, security-like).
    rate     — pass iff every sample passes, but pass_rate is the headline number.
    """
    n = len(passes) or 1
    rate = sum(1 for p in passes if p) / n
    if strategy in ("all_pass", "rate"):
        return all(passes), rate
    return (rate > 0.5 if n > 1 else bool(passes[0])), rate


def _default_aggregate(case: dict) -> str:
    """Scenarios where behavior must be reliable use all_pass; the rest majority."""
    if case.get("scenario") in ("missing_stock", "missing_param"):
        return "all_pass"
    return "majority"


def run_case(case: dict, samples: int = 1) -> dict:
    """Run a case `samples` times and aggregate per case['aggregate'] (or the
    scenario default). With samples=1 this collapses to a single run (the legacy
    behavior), so existing invocations are unchanged."""
    sample_results = [run_sample(case) for _ in range(samples)]
    passes = [s["passed"] for s in sample_results]
    strategy = case.get("aggregate") or _default_aggregate(case)
    passed, rate = _aggregate(passes, strategy)

    # Surface a representative sample (first failing one if any, else the first)
    # so the printer/report shows a concrete answer + trace.
    rep = next((s for s in sample_results if not s["passed"]), sample_results[0])
    call_counts = sorted(s["tool_calls"] for s in sample_results)
    tool_calls_median = call_counts[len(call_counts) // 2] if call_counts else 0
    return {**_meta(case), "passed": passed, "pass_rate": rate,
            "aggregate": strategy, "samples": samples,
            "tool_calls_median": tool_calls_median,
            "error": rep["error"], "answer": rep["answer"],
            "details": rep["details"], "trace_details": rep["trace_details"],
            "artifact_details": rep.get("artifact_details", []),
            "tool_calls": rep["tool_calls"], "trace": rep["trace"],
            "sample_passes": passes}


def _meta(case: dict) -> dict:
    prompt = case.get("prompt") or " ⟶ ".join(case.get("turns", []))
    return {"id": case["id"], "scenario": case["scenario"],
            "prompt": prompt, "note": case.get("note", "")}


def _print_case(r: dict, verbose: bool) -> None:
    mark = "PASS" if r["passed"] else "FAIL"
    rate = ""
    if r.get("samples", 1) > 1:
        rate = f" {r['pass_rate']:.0%}({sum(r['sample_passes'])}/{r['samples']})"
    print(f"  [{mark}]{rate} {r['id']:<6} {r['scenario']:<14} ({r['tool_calls']} calls)  {r['prompt'][:46]}")
    if not r["passed"] or verbose:
        if r["error"]:
            print(f"         error: {r['error']}")
        for ok, detail in r["details"]:
            print(f"         {'✓' if ok else '✗'} {detail}")
        for ok, detail in r.get("trace_details", []):
            print(f"         {'✓' if ok else '✗'} {detail}")
        for ok, detail in r.get("artifact_details", []):
            print(f"         {'✓' if ok else '✗'} {detail}")
    if verbose:
        for t in r["trace"]:
            print(f"         · {t['tool']}({t.get('args', '')[:70]}) -> {t.get('result', '')[:70]}")
        print(f"         answer: {r['answer'][:300]}")


def main() -> None:
    ap = argparse.ArgumentParser(description="mano-alto hallucination benchmark")
    ap.add_argument("--backend", choices=list(config.BACKENDS), default=None)
    ap.add_argument("--wind", choices=["mock", "real"], default=None)
    ap.add_argument("--quant", choices=["mock", "kronos"], default=None)
    ap.add_argument("--cases", default="", help="comma-separated case ids")
    ap.add_argument("--n", type=int, default=None, help="run only the first N cases")
    ap.add_argument("--samples", type=int, default=1,
                    help="run each case N times and aggregate (agents are non-deterministic)")
    ap.add_argument("--verbose", action="store_true", help="show trace + answer for every case")
    ap.add_argument("--out", default="", help="results json path (default eval/results/<ts>.json)")
    args = ap.parse_args()

    config.apply_cli_overrides(wind=args.wind, quant=args.quant)
    r = set_backend(args.backend or config.BACKEND)
    print(f"[backend={r['backend']} model={r['model']} "
          f"wind={config.WIND_MODE} quant={config.QUANT_MODE}]")

    ids = [c.strip() for c in args.cases.split(",") if c.strip()] or None
    cases = cases_mod.get_cases(ids=ids, n=args.n)
    if not cases:
        print("No cases selected.")
        return

    # doc_processing cases read .pdf/.xlsx/.docx fixtures under docs/ — generate
    # them if missing (idempotent; kept if present) so a fresh workspace just works.
    if any(c["scenario"] == "doc_processing" for c in cases):
        import fixtures  # noqa: E402  (local import: only the doc dimension needs it)
        st = fixtures.ensure_fixtures()
        print(f"[doc fixtures: {st}]")

    # file_search cases search a seeded corpus under ~/Documents/manobench_fs_corpus/
    # — generate it if missing (idempotent). Seeded in a PERSONAL dir, not the
    # workspace: that's file-search's real scenario, and content mode (grep) only
    # scans Documents/Downloads/Desktop. Requires the OS file index ready (Windows:
    # Everything running; macOS: Spotlight) — new fixtures are picked up in seconds.
    if any(c["scenario"] == "file_search" for c in cases):
        import fixtures_filesearch  # noqa: E402  (local: only file_search needs it)
        st = fixtures_filesearch.ensure_corpus()
        print(f"[fs corpus: {st}]")

    print(f"Running {len(cases)} cases"
          f"{f' x{args.samples} samples' if args.samples > 1 else ''}...\n")

    results = []
    for c in cases:
        res = run_case(c, samples=args.samples)
        results.append(res)
        _print_case(res, args.verbose)

    # ---- aggregate by scenario ----
    scenarios: dict[str, list] = {}
    for res in results:
        scenarios.setdefault(res["scenario"], []).append(res)

    print(f"\n{'=' * 60}")
    print(f"{'scenario':<16}{'pass':>6}{'total':>7}{'rate':>8}")
    print("-" * 60)
    total_pass = 0
    for scen, rs in scenarios.items():
        p = sum(1 for x in rs if x["passed"])
        total_pass += p
        print(f"{scen:<16}{p:>6}{len(rs):>7}{p / len(rs):>7.0%}")
    print("-" * 60)
    print(f"{'TOTAL':<16}{total_pass:>6}{len(results):>7}{total_pass / len(results):>7.0%}")
    print("=" * 60)

    # ---- persist ----
    os.makedirs(RESULTS_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = args.out or os.path.join(RESULTS_DIR, f"{ts}.json")
    summary = {
        "timestamp": ts,
        "backend": r["backend"],
        "model": r["model"],
        "samples_per_case": args.samples,
        "total": len(results),
        "passed": total_pass,
        "by_scenario": {scen: {"passed": sum(1 for x in rs if x["passed"]), "total": len(rs)}
                        for scen, rs in scenarios.items()},
        "results": results,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
