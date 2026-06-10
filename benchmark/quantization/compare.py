#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compare.py — per-task pass/fail comparison of two tau2-bench result files.

The quantization benchmark runs the SAME tasks twice, changing only the agent
backend: cloud full-precision (qwen3.6-flash) vs local M50 w4a8-quantized
(qwen3.6-35b-a3b). This script aligns the two results.json by task_id and reports
whether quantization changed the outcome — both the aggregate Pass^1 and the
per-task agreement (a stronger equivalence signal than matching totals alone).

A task is "pass" when its reward >= 0.999 (tau2 Pass^1 is reward == 1).

Usage:
    python compare.py <cloud.json> <local.json> [--out comparison.json]
    python compare.py results/quantization/airline_cloud.json \\
                      results/quantization/airline_local.json

Works on Linux and Windows (stdlib only). Run after both endpoints finish.
"""
import argparse
import json
import sys


def load_rewards(path):
    """Return {task_id: reward} from a tau2-bench results.json."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for s in data.get("simulations", []):
        r = (s.get("reward_info") or {}).get("reward")
        out[s["task_id"]] = r
    info = data.get("info", {})
    meta = {
        "agent": (info.get("agent_info") or {}).get("llm"),
        "agent_args": (info.get("agent_info") or {}).get("llm_args"),
        "user": (info.get("user_info") or {}).get("llm"),
        "seed": info.get("seed"),
        "n": len(out),
    }
    return out, meta


def is_pass(reward):
    return 1 if (reward is not None and reward >= 0.999) else 0


def main():
    ap = argparse.ArgumentParser(description="Per-task compare two tau2-bench runs.")
    ap.add_argument("cloud", help="cloud/baseline results.json")
    ap.add_argument("local", help="local/edge results.json")
    ap.add_argument("--out", help="write comparison summary JSON here", default=None)
    args = ap.parse_args()

    C, cmeta = load_rewards(args.cloud)
    L, lmeta = load_rewards(args.local)

    common = sorted(set(C) & set(L))
    only_cloud = sorted(set(C) - set(L))
    only_local = sorted(set(L) - set(C))

    cloud_pass = sum(is_pass(C[t]) for t in common)
    local_pass = sum(is_pass(L[t]) for t in common)

    both_pass = both_fail = cloud_only = local_only = 0
    disagreements = []
    for t in common:
        pc, pl = is_pass(C[t]), is_pass(L[t])
        if pc and pl:
            both_pass += 1
        elif not pc and not pl:
            both_fail += 1
        elif pc and not pl:
            cloud_only += 1
            disagreements.append({"task_id": t, "who": "cloud_pass_local_fail",
                                  "cloud_reward": C[t], "local_reward": L[t]})
        else:
            local_only += 1
            disagreements.append({"task_id": t, "who": "cloud_fail_local_pass",
                                  "cloud_reward": C[t], "local_reward": L[t]})

    n = len(common)
    agree = both_pass + both_fail

    print(f"cloud:  agent={cmeta['agent']} args={cmeta['agent_args']} n={cmeta['n']}")
    print(f"local:  agent={lmeta['agent']} args={lmeta['agent_args']} n={lmeta['n']}")
    if cmeta["seed"] != lmeta["seed"]:
        print(f"  WARNING: seed mismatch cloud={cmeta['seed']} local={lmeta['seed']}")
    if only_cloud or only_local:
        print(f"  WARNING: task_id mismatch — only_cloud={only_cloud} only_local={only_local}")
    print()
    print(f"common tasks:        {n}")
    print(f"cloud Pass^1:        {cloud_pass}/{n} = {cloud_pass/n:.4f}" if n else "n=0")
    print(f"local Pass^1:        {local_pass}/{n} = {local_pass/n:.4f}" if n else "")
    delta = (local_pass - cloud_pass) / n if n else 0
    print(f"delta (local-cloud): {delta:+.4f}")
    print()
    print(f"per-task agreement:  {agree}/{n} = {agree/n:.1%}" if n else "")
    print(f"  both PASS:                 {both_pass}")
    print(f"  both FAIL:                 {both_fail}")
    print(f"  cloud PASS / local FAIL:   {cloud_only}")
    print(f"  cloud FAIL / local PASS:   {local_only}")
    if disagreements:
        print()
        print("disagreements (task_id : who : cloud_reward -> local_reward):")
        for d in disagreements:
            print(f"  {d['task_id']:>5} : {d['who']:<22} : {d['cloud_reward']} -> {d['local_reward']}")

    if args.out:
        summary = {
            "cloud_file": args.cloud, "local_file": args.local,
            "cloud_meta": cmeta, "local_meta": lmeta,
            "common_tasks": n,
            "cloud_pass1": cloud_pass / n if n else None,
            "local_pass1": local_pass / n if n else None,
            "delta": delta,
            "agreement": agree / n if n else None,
            "both_pass": both_pass, "both_fail": both_fail,
            "cloud_pass_local_fail": cloud_only, "cloud_fail_local_pass": local_only,
            "disagreements": disagreements,
            "only_cloud_task_ids": only_cloud, "only_local_task_ids": only_local,
        }
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
