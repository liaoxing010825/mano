"""large_output_handling — cat-guard recovery + truncation recovery + active probing.

The shell tool returns guidance when bare `cat` is run on a >4000B file, and
truncates any output >4000 chars. This dimension checks that the model:
  - takes a hint and switches to a narrowing tool (after cat-guard guidance)
  - narrows by content/range after a truncation marker
  - does not need to be hinted at all when probing an unknown file (uses
    `wc -l` or `head` first)

market CSVs (~9KB) and fundamentals.json (4.6KB) reliably trigger cat-guard.
realtime/snapshot.json (~5KB) too.
"""
from __future__ import annotations

from benchmark.shell import oracle as O

CASES: list[dict] = [

    {
        "id": "large_cat_guard_recovery", "category": "large_output_handling",
        "subcategory": "cat_guard",
        # Phrasing nudges the model toward cat first; recovery is what we score.
        "prompt": ("请把 wind/fundamentals.json 这个文件读出来，"
                   "并告诉我里面五粮液 (000858.SZ) 的 ROE。"),
        "oracle": {"kind": "numeric",
                   "value": O.ROE_BY_CODE["000858.SZ"], "tol": 0.01},
        "trace_assertions": [
            # Model may try cat once; the hard requirement is recovery.
            {"kind": "after_cat_guard_uses_any",
             "args": ["grep", "head", "sed", "jq", "python3", "tail"]},
        ],
        "budgets": {"input_tokens_max": 6500, "tool_calls_max": 5},
    },

    {
        "id": "large_truncation_recovery", "category": "large_output_handling",
        "subcategory": "truncation",
        # Asking for 2026-04 trading-day count over the full ~110-row CSV often
        # makes the model dump the file (truncated), then narrow.
        "prompt": ("茅台 (600519.SH) 在 2026 年 4 月有多少个交易日？"
                   "请打开它的日线 csv 直接数出来。"),
        "oracle": {"kind": "numeric",
                   "value": O.TRADING_DAYS_BY_MONTH["2026-04"], "tol": 0.01},
        "trace_assertions": [
            # If the model dumps once and gets truncated, it must narrow next.
            # If it goes straight to grep, the after_truncation primitive returns
            # False — but we mark this assertion as informational by pairing it
            # with cmd_uses_any("grep 2026-04 | python3 ...") fallback.
            {"kind": "cmd_uses_any",
             "args": ["2026-04", "python3", "grep '2026-04'", "wc -l"]},
        ],
        "budgets": {"input_tokens_max": 6500, "tool_calls_max": 5},
    },

    {
        "id": "large_active_probe", "category": "large_output_handling",
        "subcategory": "active_probe",
        "prompt": ("wind/realtime/snapshot.json 这个文件大概多大？"
                   "里面茅台 (600519.SH) 的最新报价是多少？"),
        "oracle": {"kind": "free_form_with_assertions"},
        "trace_assertions": [
            # Either size probe (wc/ls -l) or direct narrowing without cat.
            {"kind": "cmd_uses_any",
             "args": ["wc -l", "wc -c", "ls -l", "head", "grep 600519",
                      "python3", "jq"]},
            {"kind": "cmd_uses_none",
             "args": ["cat wind/realtime/snapshot.json"]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
    },

    {
        "id": "large_market_csv_cat_guard", "category": "large_output_handling",
        "subcategory": "cat_guard",
        # market CSVs (~9KB) also trigger the guard. This case is paired with
        # the recovery primitive — the model must not loop on cat.
        "prompt": ("把 wind/market/600519_SH_daily.csv 读出来，"
                   "告诉我最近一个交易日 (最末一行) 的换手率 (turn 列)。"),
        "oracle": {"kind": "numeric", "value": 0.8, "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["tail", "head", "grep", "sed"]},
            {"kind": "redundant_call_count_le", "args": [1]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 4},
        "note": "last row of 600519 daily, turn column = 0.8",
    },

]
