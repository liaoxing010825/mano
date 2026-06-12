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


def run_case(case: dict) -> dict:
    """Run one case (single- or multi-turn) in a fresh conversation; score it.

    Multi-turn cases carry a `turns` list; assertions run on the LAST turn's
    answer (earlier turns set up context / pressure). A case may carry an `env`
    dict (e.g. {"QUANT_MODE": "mock"}) applied for the duration of the run.
    """
    prompts = case.get("turns") or [case["prompt"]]
    env = case.get("env") or {}
    saved = {k: os.environ.get(k) for k in env}
    os.environ.update({k: str(v) for k, v in env.items()})
    try:
        convo = Conversation()
        final_text = ""
        tool_trace: list[dict] = []
        error = None
        for prompt in prompts:
            for ev in convo.send(prompt):
                if ev["type"] == "tool_call":
                    tool_trace.append({"tool": ev["tool"], "args": (ev["args"] or "")[:200]})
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
        return {**_meta(case), "passed": False, "error": error,
                "answer": "", "details": [], "tool_calls": len(tool_trace),
                "trace": tool_trace}

    passed, details = check.run_assertions(final_text, case["assert"])
    return {**_meta(case), "passed": passed, "error": None,
            "answer": final_text, "details": details,
            "tool_calls": len(tool_trace), "trace": tool_trace}


def _meta(case: dict) -> dict:
    prompt = case.get("prompt") or " ⟶ ".join(case.get("turns", []))
    return {"id": case["id"], "scenario": case["scenario"],
            "prompt": prompt, "note": case.get("note", "")}


def _print_case(r: dict, verbose: bool) -> None:
    mark = "PASS" if r["passed"] else "FAIL"
    print(f"  [{mark}] {r['id']:<6} {r['scenario']:<14} ({r['tool_calls']} calls)  {r['prompt'][:46]}")
    if not r["passed"] or verbose:
        if r["error"]:
            print(f"         error: {r['error']}")
        for ok, detail in r["details"]:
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
    print(f"Running {len(cases)} cases...\n")

    results = []
    for c in cases:
        res = run_case(c)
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
