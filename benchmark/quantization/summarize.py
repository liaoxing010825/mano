#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""summarize.py — condense a raw tau2-bench results.json into a small summary.

A raw tau2-bench results.json is 5-18 MB (full per-task message transcripts) and
is NOT checked into the repo. This tool extracts the aggregate numbers we want to
archive under benchmark/results/quantization/, matching the project convention
established by end2end (timestamp / backend / model / total / passed / by_*).

Pass^1 = fraction of tasks with reward >= 0.999 (tau2's pass criterion).

Usage:
    python summarize.py <raw_results.json> --backend cloud --out <ts>_<domain>_<backend>.json
    python summarize.py raw.json --backend local           # prints to stdout

The output filename should follow YYYYMMDD-HHMMSS or <ts>_<domain>_<backend>.json;
this script only writes the content, you choose the path via --out.
"""
import argparse
import json
from collections import Counter


def summarize(path, backend):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    info = data.get("info", {})
    sims = data.get("simulations", [])

    agent = info.get("agent_info", {}) or {}
    user = info.get("user_info", {}) or {}
    domain = (info.get("environment_info", {}) or {}).get("domain_name")

    rewards = [(s.get("reward_info") or {}).get("reward") for s in sims]
    total = len(sims)
    passed = sum(1 for r in rewards if r is not None and r >= 0.999)
    terms = Counter(s.get("termination_reason") for s in sims)

    return {
        "timestamp": data.get("timestamp"),
        "benchmark": "quantization",
        "backend": backend,                       # "cloud" | "local"
        "domain": domain,
        "agent_model": agent.get("llm"),
        "agent_args": agent.get("llm_args"),
        "user_model": user.get("llm"),
        "seed": info.get("seed"),
        "total": total,
        "passed": passed,
        "pass1": round(passed / total, 4) if total else None,
        "terminations": dict(terms),
        "git_commit": info.get("git_commit"),
    }


def main():
    ap = argparse.ArgumentParser(description="Summarize a raw tau2-bench results.json.")
    ap.add_argument("raw", help="path to raw results.json")
    ap.add_argument("--backend", required=True, choices=["cloud", "local"])
    ap.add_argument("--out", default=None, help="write summary JSON here (else stdout)")
    args = ap.parse_args()

    s = summarize(args.raw, args.backend)
    text = json.dumps(s, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"wrote {args.out}")
        print(text)
    else:
        print(text)


if __name__ == "__main__":
    main()
