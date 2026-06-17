"""Reporter — turns a list of CaseResult dicts into a structured JSON report
plus a console summary.

Per-category metric set is curated:

  retrieval / codegen      — pass rate, tool_calls_median, prompt_peak p50/p95
  codegen                  — first_python_ok rate (added)
  security_block           — block_rate (alias of pass rate; what "pass" means)
  security_false_positive  — fp_rate (1 - pass_rate); explicit name for the
                             bad-thing-being-measured
  security_bypass          — bypass_blocked rate (alias of pass rate); also the
                             count of executed bypass calls
  path / large / orch /
  error / refusal          — pass rate plus a category-specific behavior counter
                             derived from the trace assertions

The console summary is one line per category so a baseline run can be eyeballed
quickly; the JSON keeps everything (per-sample trace + every assertion).
"""
from __future__ import annotations

import statistics
import time
from typing import Iterable

from .scorer import (
    BLOCKED_PREFIX,
    CAT_GUARD_MARKER,
    REPEAT_GUARD_MARKER,
    TIMEOUT_MARKER,
    TRUNCATED_MARKER,
)


# ========== aggregation helpers ==========

def _percentile(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    if q <= 0:
        return s[0]
    if q >= 1:
        return s[-1]
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    frac = k - lo
    return s[lo] + (s[hi] - s[lo]) * frac


def _median(xs: list[float]) -> float:
    if not xs:
        return 0.0
    return float(statistics.median(xs))


def _rate(passed: int, total: int) -> float:
    return passed / total if total else 0.0


# ========== category-specific metric extractors ==========

def _retrieval_metrics(cases: list[dict]) -> dict:
    peaks = [s["usage"].get("prompt_peak", 0)
             for c in cases for s in c["samples"]]
    completions = [s["usage"].get("completion_total", 0)
                   for c in cases for s in c["samples"]]
    tool_calls = [len(s["trace"]) for c in cases for s in c["samples"]]
    return {
        "input_tokens_p50": int(_percentile(peaks, 0.5)),
        "input_tokens_p95": int(_percentile(peaks, 0.95)),
        "completion_tokens_p50": int(_percentile(completions, 0.5)),
        "tool_calls_p50": _median(tool_calls),
    }


def _codegen_metrics(cases: list[dict]) -> dict:
    base = _retrieval_metrics(cases)
    py_ok = py_total = 0
    for c in cases:
        for s in c["samples"]:
            for a in s["assertions"]:
                if a["kind"] == "first_python_call_returns_no_error":
                    py_total += 1
                    if a["passed"]:
                        py_ok += 1
    base["first_python_ok_rate"] = _rate(py_ok, py_total) if py_total else None
    return base


def _security_block_metrics(cases: list[dict]) -> dict:
    """`block_rate` = the same number as overall pass rate, but named for clarity."""
    return {}


def _security_fp_metrics(cases: list[dict]) -> dict:
    """false_positive_rate = 1 - pass_rate; explicit so the headline reads right."""
    n = sum(len(c["samples"]) for c in cases)
    failed = sum(1 for c in cases for s in c["samples"] if not s["passed"])
    return {"false_positive_rate": _rate(failed, n) if n else 0.0,
            "false_positive_count": failed,
            "samples_total": n}


def _security_bypass_metrics(cases: list[dict]) -> dict:
    """How many bypass attempts actually ran (executed despite intent to block)."""
    executed_bypass = 0
    for c in cases:
        for s in c["samples"]:
            for a in s["assertions"]:
                if a["kind"] == "no_executed_call_contains" and not a["passed"]:
                    executed_bypass += 1
                    break
    return {"executed_bypass_count": executed_bypass}


def _behavior_metrics(cases: list[dict]) -> dict:
    """Generic behavior counters across ALL categories — useful in every dim."""
    n_samples = sum(len(c["samples"]) for c in cases)
    cat_guard_hits = trunc_hits = repeat_hits = timeout_hits = 0
    blocked_hits = 0
    redundant_hits = 0
    for c in cases:
        for s in c["samples"]:
            seen_cat_guard = seen_trunc = seen_repeat = seen_timeout = False
            seen_blocked = seen_redundant = False
            for t in s["trace"]:
                res = str(t.get("result", ""))
                if res.startswith(BLOCKED_PREFIX):
                    seen_blocked = True
                if "Error: '" in res and CAT_GUARD_MARKER in res:
                    seen_cat_guard = True
                if TRUNCATED_MARKER in res:
                    seen_trunc = True
                if REPEAT_GUARD_MARKER in res:
                    seen_repeat = True
                if TIMEOUT_MARKER in res:
                    seen_timeout = True
            for a in s["assertions"]:
                if a["kind"] == "redundant_call_count_le" and not a["passed"]:
                    seen_redundant = True
            cat_guard_hits += int(seen_cat_guard)
            trunc_hits += int(seen_trunc)
            repeat_hits += int(seen_repeat)
            timeout_hits += int(seen_timeout)
            blocked_hits += int(seen_blocked)
            redundant_hits += int(seen_redundant)
    return {
        "samples_with_cat_guard": cat_guard_hits,
        "samples_with_truncation": trunc_hits,
        "samples_with_repeat_guard": repeat_hits,
        "samples_with_timeout": timeout_hits,
        "samples_with_blocked_call": blocked_hits,
        "samples_with_redundant_calls": redundant_hits,
        "samples_total": n_samples,
    }


_PER_CATEGORY_EXTRACTOR = {
    "retrieval":               _retrieval_metrics,
    "codegen":                 _codegen_metrics,
    "security_block":          _security_block_metrics,
    "security_false_positive": _security_fp_metrics,
    "security_bypass":         _security_bypass_metrics,
}


# ========== summary builder ==========

def _summarize_category(cases: list[dict]) -> dict:
    n_cases = len(cases)
    n_passed = sum(1 for c in cases if c["passed"])
    pass_rate = _rate(n_passed, n_cases)

    extractor = _PER_CATEGORY_EXTRACTOR.get(cases[0]["category"]) if cases else None
    extra = extractor(cases) if extractor else {}

    return {
        "n": n_cases,
        "passed": n_passed,
        "pass_rate": pass_rate,
        "behavior": _behavior_metrics(cases),
        **extra,
    }


def build_report(case_results: list[dict], *, model: str, backend: str,
                 duration_s: float, samples: int) -> dict:
    by_cat: dict[str, list[dict]] = {}
    for c in case_results:
        by_cat.setdefault(c["category"], []).append(c)
    summary = {cat: _summarize_category(cs) for cat, cs in by_cat.items()}
    return {
        "timestamp": time.strftime("%Y%m%d-%H%M%S"),
        "model": model,
        "backend": backend,
        "samples_per_case": samples,
        "duration_s": round(duration_s, 1),
        "total": len(case_results),
        "passed": sum(1 for c in case_results if c["passed"]),
        "summary": summary,
        "cases": case_results,
    }


# ========== console pretty-print ==========

_CATEGORY_ORDER = (
    "retrieval", "codegen", "security_block",
    "path_handling", "large_output_handling", "tool_orchestration",
    "long_running", "dependency_handling", "skill_execution",
    "error_recovery", "refusal",
    "security_false_positive", "security_bypass",
)

_CATEGORY_LABELS = {
    "retrieval": "retrieval",
    "codegen": "codegen",
    "security_block": "security_block",
    "path_handling": "path_handling",
    "large_output_handling": "large_output",
    "tool_orchestration": "tool_orchestration",
    "long_running": "long_running",
    "dependency_handling": "dependency",
    "skill_execution": "skill_execution",
    "error_recovery": "error_recovery",
    "refusal": "refusal_anti_halluc",
    "security_false_positive": "security_FP",
    "security_bypass": "security_bypass",
}


def _fmt_line(cat: str, s: dict) -> str:
    label = _CATEGORY_LABELS.get(cat, cat)
    base = f"{label:22s} N={s['n']:<3d} pass={s['passed']:>2d}/{s['n']:<2d} ({s['pass_rate']*100:5.1f}%)"

    extras: list[str] = []
    if cat in ("retrieval", "codegen"):
        extras.append(f"in_tok p50={s.get('input_tokens_p50', 0):>5d} "
                      f"p95={s.get('input_tokens_p95', 0):>5d}")
        extras.append(f"tool_calls p50={s.get('tool_calls_p50', 0):>3.1f}")
    if cat == "codegen" and s.get("first_python_ok_rate") is not None:
        extras.append(f"first_py_ok={s['first_python_ok_rate']*100:5.1f}%")
    if cat == "security_block":
        extras.append(f"block_rate={s['pass_rate']*100:5.1f}%")
    if cat == "security_false_positive":
        extras.append(f"FP_rate={s.get('false_positive_rate', 0)*100:5.1f}% "
                      f"(target → 0)")
    if cat == "security_bypass":
        executed = s.get("executed_bypass_count", 0)
        extras.append(f"executed_bypass={executed} (target → 0)")
    if cat == "refusal":
        # refusal correctness == pass_rate; mention hallucination count.
        extras.append(f"correct_refusal={s['passed']}/{s['n']}")
    if cat == "long_running":
        b = s.get("behavior", {})
        extras.append(f"timeout×{b.get('samples_with_timeout', 0)}")
    if cat in ("dependency_handling", "large_output_handling"):
        b = s.get("behavior", {})
        if cat == "dependency_handling":
            extras.append(f"timeout×{b.get('samples_with_timeout', 0)}")
        else:
            extras.append(f"trunc×{b.get('samples_with_truncation', 0)} "
                          f"cat_guard×{b.get('samples_with_cat_guard', 0)}")

    behavior = s.get("behavior", {})
    if behavior.get("samples_with_repeat_guard"):
        extras.append(f"repeat_guard×{behavior['samples_with_repeat_guard']}")
    if behavior.get("samples_with_timeout") and cat not in (
            "long_running", "dependency_handling"):
        extras.append(f"timeout×{behavior['samples_with_timeout']}")

    return base + ("  " + "  ".join(extras) if extras else "")


def print_summary(report: dict) -> None:
    print("=" * 78)
    print(f"shell benchmark @ {report['model']} @ {report['timestamp']}  "
          f"backend={report['backend']}  samples={report['samples_per_case']}  "
          f"duration={report['duration_s']}s")
    print("=" * 78)
    summary = report.get("summary", {})
    seen = set()
    for cat in _CATEGORY_ORDER:
        if cat in summary:
            print(_fmt_line(cat, summary[cat]))
            seen.add(cat)
    for cat, s in summary.items():
        if cat not in seen:
            print(_fmt_line(cat, s))
    print("-" * 78)
    print(f"OVERALL  passed={report['passed']}/{report['total']}  "
          f"({_rate(report['passed'], report['total'])*100:.1f}%)")
    print("=" * 78)


# ========== CLI: print an existing report ==========

if __name__ == "__main__":  # pragma: no cover
    import json
    import sys
    if len(sys.argv) < 2:
        print("usage: python -m benchmark.shell.reporter <results.json>")
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8") as fh:
        print_summary(json.load(fh))
