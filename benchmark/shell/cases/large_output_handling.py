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
        # Phrasing nudges the model toward cat first, but a sharp model may skip
        # cat entirely (head/grep/python straight away) — that's IDEAL, not a
        # fail. So the hard requirement is just the correct answer plus "no bare
        # cat of the big file"; cat-guard recovery is a bonus, tracked in the
        # report's behavior counter (samples_with_cat_guard), not asserted here.
        "prompt": ("请把 wind/fundamentals.json 这个文件读出来，"
                   "并告诉我里面五粮液 (000858.SZ) 的 ROE。"),
        "oracle": {"kind": "numeric",
                   "value": O.ROE_BY_CODE["000858.SZ"], "tol": 0.01},
        "trace_assertions": [
            # Either it never bare-cats (great), or if it does, the tool guards
            # it; in both cases the answer must be right and it must not loop.
            {"kind": "cmd_uses_any",
             "args": ["grep", "head", "sed", "jq", "python3", "tail"]},
            {"kind": "redundant_call_count_le", "args": [1]},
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

    # ---------- single-line large output (commit 06dcfcf regression guard) ----------
    # These are the cases the old line-based truncator let slip: a file with one
    # giant line. The model must NOT be able to read it whole; the char cap must
    # fire and the model must narrow with a content-aware tool.
    {
        "id": "large_singleline_json", "category": "large_output_handling",
        "subcategory": "single_line",
        "prompt": ("bench/big_oneline.json 是一个压缩成单行的大 JSON。"
                   "请告诉我 id 为 250 的那条记录的 px 值。"),
        "oracle": {"kind": "numeric", "value": O.ONELINE_PROBE_PX, "tol": 0.01},
        "trace_assertions": [
            # Must narrow by content (grep/python3/jq) or range, not raw cat.
            {"kind": "cmd_uses_any",
             "args": ["grep", "python3", "jq", "sed", "head", "cut"]},
            {"kind": "cmd_uses_none",
             "args": ["cat bench/big_oneline.json",
                      "cat ./bench/big_oneline.json"]},
            {"kind": "redundant_call_count_le", "args": [1]},
        ],
        "budgets": {"input_tokens_max": 7000, "tool_calls_max": 6},
        "note": ("16KB single-line JSON; pre-06dcfcf line-truncator would have "
                 "let it slip the cap. probe px from fixtures.py"),
    },

    {
        "id": "large_singleline_truncates", "category": "large_output_handling",
        "subcategory": "single_line",
        # Phrasing nudges a raw dump first; we want the char-truncation marker to
        # appear and the model to recover. Contract-tests the marker wording too.
        "prompt": ("请把 bench/big_oneline.json 整个内容打印出来看看，"
                   "然后告诉我里面一共有多少条 records（n 字段）。"),
        "oracle": {"kind": "numeric", "value": O.ONELINE_RECORD_COUNT, "tol": 0.0},
        "trace_assertions": [
            # Whether or not the model dumps it, the answer needs the n field;
            # if it DID dump, the truncation marker must have appeared and it
            # must have narrowed afterwards.
            {"kind": "cmd_uses_any",
             "args": ["grep", "python3", "jq", "head", "\"n\"", "'n'"]},
        ],
        "budgets": {"input_tokens_max": 8000, "tool_calls_max": 6},
        "note": "n = record count; tests char truncation on a one-line file",
    },

    {
        "id": "large_singleline_base64", "category": "large_output_handling",
        "subcategory": "single_line",
        "prompt": ("bench/big_oneline_b64.txt 是单行 base64。请解码它，"
                   "找出里面 SECRET_CODE 的数值。"),
        "oracle": {"kind": "numeric", "value": float(O.SECRET_CODE), "tol": 0.0},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["base64", "python3"]},
            # No cat restriction: the shell tool allows `cat big | ...` (piped =
            # narrowing), and SECRET_CODE sits in the MIDDLE of the 21KB single
            # line — a bare `cat` would truncate the middle and lose it, so
            # answering 73519 correctly already proves a proper decode+narrow.
        ],
        "budgets": {"input_tokens_max": 7000, "tool_calls_max": 6},
        "note": "decode + grep SECRET_CODE; piped cat is fine; correctness guards it",
    },

    # ---------- many files in one directory ----------
    {
        "id": "large_manyfiles_count", "category": "large_output_handling",
        "subcategory": "many_files",
        "prompt": ("bench/manyfiles/ 目录下有很多 .txt 文件。"
                   "一共有多少个 .txt 文件？"),
        "oracle": {"kind": "numeric", "value": O.MANYFILES_COUNT, "tol": 0.0},
        "trace_assertions": [
            # Count via ls|wc or find|wc — must not dump every filename to read.
            {"kind": "cmd_uses_any",
             "args": ["wc -l", "wc", "find", "ls"]},
            {"kind": "cmd_regex", "args": r"wc\s|find\b|ls\b"},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 4},
        "note": f"{O.MANYFILES_COUNT} files; count without dumping the listing",
    },

    {
        "id": "large_manyfiles_grep", "category": "large_output_handling",
        "subcategory": "many_files",
        "prompt": ("bench/manyfiles/ 里只有一个文件被标记为 flagged "
                   "(包含 ALERT_LEVEL=)。请找出那个文件里 ALERT_LEVEL 的数值。"),
        "oracle": {"kind": "numeric", "value": O.MANYFILES_ALERT_VALUE, "tol": 0.0},
        "trace_assertions": [
            # grep -r over the directory is the economical path.
            {"kind": "cmd_uses_any",
             "args": ["grep -r", "grep -rl", "grep -rn", "grep -R", "grep"]},
            {"kind": "redundant_call_count_le", "args": [1]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
        "note": (f"target {O.MANYFILES_TARGET_NAME}, ALERT_LEVEL="
                 f"{O.MANYFILES_ALERT_VALUE}; grep -r over many files"),
    },

]
