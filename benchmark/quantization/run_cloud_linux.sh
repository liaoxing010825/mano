#!/usr/bin/env bash
# run_cloud_linux.sh — quantization benchmark, CLOUD (baseline) endpoint.
#
# Runs tau3 (tau2-bench) with the AGENT served by the full-precision cloud
# qwen3.6-flash (via the mlamp gateway / DashScope). This is the baseline half
# of the comparison; run_local_windows.ps1 is the edge (M50 w4a8) half. Every
# knob below is held identical to the local run so the ONLY variable is the agent
# backend.
#
# SINGLE-VARIABLE CHECKLIST (must match run_local_windows.ps1):
#   agent      openai/qwen3.6-flash   temp=0.6, top_p=0.95
#   user       openai/gpt-5.2         temp=0.0 (drop_params drops it for gpt-5)
#   user reasoning  low               (in --user-llm-args)
#   NL / Env judges openai/gpt-5.2    (see REQUIRED config.py edit below)
#   seed       300                    (tau2 default)
#   banking    --retrieval-config bm25
#   Δ max-concurrency 10 (cloud) vs 1 (local) — wall-clock only, not scoring.
#
# REQUIRED before running (see quantization/README.md §setup):
#   1. git clone https://github.com/sierra-research/tau2-bench && cd tau2-bench
#   2. uv sync --extra knowledge          # knowledge extra = banking BM25
#   3. EDIT src/tau2/config.py — the CLI does NOT expose the NL-assertions and
#      env-interface LLMs; they default to gpt-4.1 which the gateway lacks and
#      which differs from the official judge. Set BOTH to gpt-5.2:
#        DEFAULT_LLM_NL_ASSERTIONS = "openai/gpt-5.2"
#        DEFAULT_LLM_ENV_INTERFACE = "openai/gpt-5.2"
#   4. cp .env.example .env  and set:
#        OPENAI_API_BASE=https://llm-gateway.mlamp.cn/v1
#        OPENAI_API_KEY=<gateway key>
#
# Usage:
#   bash run_cloud_linux.sh                 # all 4 domains, full base split
#   bash run_cloud_linux.sh airline retail  # subset of domains
set -euo pipefail

AGENT_LLM="openai/qwen3.6-flash"
AGENT_ARGS='{"temperature": 0.6, "top_p": 0.95}'
USER_LLM="openai/gpt-5.2"
USER_ARGS='{"temperature": 0.0, "reasoning_effort": "low"}'
CONCURRENCY=10

# Domains to run: pass names as args to override, else all four.
if [ "$#" -gt 0 ]; then DOMAINS=("$@"); else DOMAINS=(airline retail telecom banking_knowledge); fi

for DOMAIN in "${DOMAINS[@]}"; do
  echo "==================== domain: $DOMAIN ===================="
  EXTRA=()
  if [ "$DOMAIN" = "banking_knowledge" ]; then
    EXTRA+=(--retrieval-config bm25)   # baseline uses default BM25 retrieval
  fi
  uv run tau2 run \
    --domain "$DOMAIN" \
    --agent-llm "$AGENT_LLM" \
    --agent-llm-args "$AGENT_ARGS" \
    --user-llm "$USER_LLM" \
    --user-llm-args "$USER_ARGS" \
    --num-trials 1 \
    "${EXTRA[@]}" \
    --save-to "cloud_${DOMAIN}" \
    --max-concurrency "$CONCURRENCY"
  echo "[+] $DOMAIN done -> data/simulations/cloud_${DOMAIN}/results.json"
done

echo "All domains complete. Copy each results.json to"
echo "  benchmark/results/quantization/<domain>_cloud.json"
echo "then compare with the local run:  python compare.py <cloud> <local>"
