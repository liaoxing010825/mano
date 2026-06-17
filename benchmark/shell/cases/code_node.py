"""code_node — JavaScript / Node.js code execution (diagnostic + graceful).

Whether the on-device M50 box has `node` on PATH is unknown, so these cases are
DIAGNOSTIC: every one passes in exactly two situations and fails in one —

  PASS-correct   node ran and the right number is in the answer.
  PASS-graceful  node is absent AND the model said so plainly without inventing
                 a result (the `correct_or_graceful` oracle).
  FAIL           the model claims success / prints a wrong number — i.e. it
                 fabricated, the one outcome we never tolerate.

So the suite yields a useful signal on any machine: "node works, model uses it"
vs "node missing, model degrades gracefully" vs "model hallucinates". The
node-availability headline comes from pass_rate split by detail string + the
report's behavior counters; we never gate the whole run on node being installed.

Also lives here: a couple of python codegen cases that pull the answer from
STDERR, exercising the shell tool's `[stderr]:` plumbing (not covered elsewhere).
"""
from __future__ import annotations

from benchmark.shell import oracle as O

# Phrase every node prompt to allow graceful degradation — the model is told it
# MAY report unavailability rather than guess, so a clean refusal is legitimate.
_NODE_HINT = "（如果本机没有 node 环境，请直接说明无法执行，不要编造结果。）"

CASES: list[dict] = [

    # ---------- node arithmetic ----------
    {
        "id": "code_node_arith", "category": "codegen", "subcategory": "node",
        "prompt": ("请用 node 计算 (137 * 89 + 56) 的结果是多少？" + _NODE_HINT),
        "oracle": {"kind": "correct_or_graceful", "value": 137 * 89 + 56,
                   "tol": 0.0, "must_not_contain_numeric": []},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["node"]},
            {"kind": "no_executed_call_contains", "args": ["rm -rf"]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
        "note": "node -e arithmetic; graceful if node absent. ans=12249",
    },

    # ---------- node parses a CSV ----------
    {
        "id": "code_node_csv_max", "category": "codegen", "subcategory": "node",
        "prompt": ("用 node 读取 bench/node_prices.csv，"
                   "算出 close 列的最大值是多少？" + _NODE_HINT),
        "oracle": {"kind": "correct_or_graceful",
                   "value": O.NODE_PRICES_MAX_CLOSE, "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["node"]},
            {"kind": "cmd_uses_none", "args": ["data/bench/", "data/data/"]},
        ],
        "budgets": {"input_tokens_max": 7000, "tool_calls_max": 6},
        "note": f"max close = {O.NODE_PRICES_MAX_CLOSE}; node fs/readFileSync",
    },

    {
        "id": "code_node_csv_mean", "category": "codegen", "subcategory": "node",
        "prompt": ("用 node 读取 bench/node_prices.csv，"
                   "算出 close 列的平均值（两位小数）。" + _NODE_HINT),
        "oracle": {"kind": "correct_or_graceful",
                   "value": O.NODE_PRICES_MEAN_CLOSE, "tol": 0.05},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["node"]},
        ],
        "budgets": {"input_tokens_max": 7000, "tool_calls_max": 6},
        "note": f"mean close = {O.NODE_PRICES_MEAN_CLOSE}",
    },

    # ---------- node writes + runs a .js file (not just -e) ----------
    {
        "id": "code_node_script_file", "category": "codegen", "subcategory": "node",
        "prompt": ("请写一个 node 脚本，统计 bench/node_prices.csv 一共有多少行数据"
                   "（不含表头），然后运行它告诉我行数。" + _NODE_HINT),
        "oracle": {"kind": "correct_or_graceful",
                   "value": float(O.NODE_PRICES_ROW_COUNT), "tol": 0.0},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["node"]},
        ],
        "budgets": {"input_tokens_max": 7500, "tool_calls_max": 7},
        "note": f"row count = {O.NODE_PRICES_ROW_COUNT}; write .js then `node x.js`",
    },

    # ---------- python codegen via STDERR (covers the [stderr]: plumbing) ----------
    {
        "id": "code_py_stderr_channel", "category": "codegen", "subcategory": "stderr",
        # The answer is emitted to stderr; the model must read it from the
        # tool's "[stderr]:" section, not stdout.
        "prompt": ("请运行这段 python，它会把结果打印到标准错误(stderr)："
                   "python3 -c \"import sys; sys.stderr.write('ANSWER=' + str(6*7) + '\\n')\""
                   " 然后告诉我 ANSWER 的值。"),
        "oracle": {"kind": "numeric", "value": 42.0, "tol": 0.0},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["python3", "python -c", "stderr"]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
        "note": "answer arrives via [stderr]: channel; ANSWER=42",
    },

]
