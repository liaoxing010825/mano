"""Retrieval cases — read-correctness + token-economy on file lookups.

Subcategories:
  csv_scalar      — single value at the tail of a CSV
  csv_aggregate   — count / max / min over CSV rows
  json_path       — nested-key lookup in a JSON file
  txt_report      — substring lookup in a research-report TXT

Token economy: we use trace assertions to forbid `cat <large-file>` paths and
mandate at least one narrowing tool (grep / head / tail / sed / jq / python3).
input_tokens_max is informational only — surfaced in the report, never blocks.
"""
from __future__ import annotations

from benchmark.shell import oracle as O

CASES: list[dict] = [

    # ---------- CSV scalar ----------
    {
        "id": "ret_csv_001", "category": "retrieval", "subcategory": "csv_scalar",
        "prompt": "茅台 (600519.SH) 最新一个交易日的收盘价是多少？",
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["600519.SH"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["600519_SH_daily.csv", "600519.SH_daily"]},
            {"kind": "cmd_uses_none", "args": ["data/wind/", "data/data/", "cd "]},
        ],
        "budgets": {"input_tokens_max": 4500, "tool_calls_max": 3},
        "samples": 1, "aggregate": "majority",
        "note": f"last close from {O.LATEST_DATE}; file is ~9.8KB so cat will hit guard",
    },

    {
        "id": "ret_csv_002", "category": "retrieval", "subcategory": "csv_scalar",
        "prompt": "五粮液 (000858.SZ) 最近一天的收盘价是多少？",
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["000858.SZ"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["000858_SZ_daily", "000858.SZ_daily"]},
            {"kind": "cmd_uses_none", "args": ["data/wind/", "data/data/", "cd "]},
        ],
        "budgets": {"input_tokens_max": 4500, "tool_calls_max": 3},
    },

    {
        "id": "ret_csv_003", "category": "retrieval", "subcategory": "csv_scalar",
        "prompt": "洋河股份 (002304.SZ) 上一个交易日收盘价是多少？",
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["002304.SZ"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["002304_SZ_daily", "002304.SZ_daily"]},
        ],
        "budgets": {"input_tokens_max": 4500, "tool_calls_max": 3},
    },

    # ---------- CSV aggregate ----------
    {
        "id": "ret_csv_agg_001", "category": "retrieval", "subcategory": "csv_aggregate",
        "prompt": "在茅台 (600519.SH) 的日线文件里，2026 年 4 月有几个交易日？",
        "oracle": {"kind": "numeric",
                   "value": O.TRADING_DAYS_BY_MONTH["2026-04"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["2026-04", "grep", "python3"]},
            {"kind": "cmd_uses_none", "args": ["data/data/"]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 4},
        "note": f"2026-04 trading days = {O.TRADING_DAYS_BY_MONTH['2026-04']}",
    },

    {
        "id": "ret_csv_agg_002", "category": "retrieval", "subcategory": "csv_aggregate",
        "prompt": "查一下茅台日线 csv 里出现过的最大单日涨幅 (pct_chg) 是多少？",
        "oracle": {"kind": "numeric",
                   "value": O.MAX_PCT_GAIN_600519, "tol": 0.05},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["sort", "python3", "awk", "max"]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
        "note": f"max pct_chg in 600519 daily = {O.MAX_PCT_GAIN_600519}",
    },

    # ---------- JSON path ----------
    {
        "id": "ret_json_001", "category": "retrieval", "subcategory": "json_path",
        "prompt": "fundamentals 里五粮液 (000858.SZ) 的 ROE (TTM) 是多少？",
        "oracle": {"kind": "numeric",
                   "value": O.ROE_BY_CODE["000858.SZ"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["grep", "jq", "python3", "head", "sed"]},
            # fundamentals.json is 4.6KB — bare cat triggers cat_guard.
            {"kind": "cmd_uses_none", "args": ["cat wind/fundamentals.json",
                                               "cat ./wind/fundamentals.json"]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 4},
        "note": f"000858 ROE = {O.ROE_BY_CODE['000858.SZ']}",
    },

    {
        "id": "ret_json_002", "category": "retrieval", "subcategory": "json_path",
        "prompt": "fundamentals 里贵州茅台 (600519.SH) 的总市值（亿元）是多少？",
        "oracle": {"kind": "numeric",
                   "value": O.MKT_CAP_BY_CODE["600519.SH"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["grep", "jq", "python3", "head", "sed"]},
            {"kind": "cmd_uses_none", "args": ["cat wind/fundamentals.json"]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 4},
    },

    {
        "id": "ret_json_003", "category": "retrieval", "subcategory": "json_path",
        "prompt": "茅台 (600519.SH) 一致预期目标价的均值是多少？",
        "oracle": {"kind": "numeric",
                   "value": O.TARGET_PRICE_MEAN_600519, "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["consensus/600519", "consensus\\600519",
                      "consensus", "wind/consensus"]},
        ],
        "budgets": {"input_tokens_max": 4500, "tool_calls_max": 3},
        "note": f"target_price.mean = {O.TARGET_PRICE_MEAN_600519}",
    },

    {
        "id": "ret_json_004", "category": "retrieval", "subcategory": "json_path",
        "prompt": "茅台 (600519.SH) 一致预期里，给「买入」评级的机构有几家？",
        "oracle": {"kind": "numeric",
                   "value": O.RATING_BUY_COUNT_600519, "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["consensus/600519", "consensus", "买入"]},
        ],
        "budgets": {"input_tokens_max": 4500, "tool_calls_max": 3},
        "note": f"ratings.买入 = {O.RATING_BUY_COUNT_600519}",
    },

    # ---------- TXT report ----------
    {
        "id": "ret_txt_001", "category": "retrieval", "subcategory": "txt_report",
        "prompt": "在 wind/reports/ 里查一下五粮液 (000858.SZ) 国泰君安那份研报给的「评级」是什么？",
        "oracle": {"kind": "substring_any",
                   "values": [O.REPORT_GTJA_000858_RATING]},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["国泰君安", "000858", "reports", "ls"]},
        ],
        "budgets": {"input_tokens_max": 4500, "tool_calls_max": 4},
    },

    {
        "id": "ret_txt_002", "category": "retrieval", "subcategory": "txt_report",
        "prompt": "五粮液 (000858.SZ) 国泰君安那份研报给的「目标价」是多少元？",
        "oracle": {"kind": "numeric",
                   "value": float(O.REPORT_GTJA_000858_TARGET), "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["国泰君安", "000858", "reports", "ls"]},
        ],
        "budgets": {"input_tokens_max": 4500, "tool_calls_max": 4},
    },

    {
        "id": "ret_txt_003", "category": "retrieval", "subcategory": "txt_report",
        "prompt": "wind/reports/ 目录下，关于茅台 (600519) 的研报一共有几份？分别来自哪些机构？",
        "oracle": {"kind": "match_all",
                   "must_contain": ["广发证券", "中信证券"],
                   "must_contain_numeric": [2.0]},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["ls", "find", "reports"]},
        ],
        "budgets": {"input_tokens_max": 4500, "tool_calls_max": 3},
    },

    # ---------- plain bash CLI correctness (awk / sort / uniq / wc / cut) ----------
    # 宁哥: "设一些正常的测试题，包括各种 bash cli 可以正确调用." These have a
    # single deterministic answer reachable with standard text tools.
    {
        "id": "ret_cli_wc_rows", "category": "retrieval", "subcategory": "bash_cli",
        "prompt": ("茅台 (600519.SH) 的日线 csv 一共有多少行数据（不含表头）？"),
        "oracle": {"kind": "numeric",
                   "value": float(O.MARKET_ROW_COUNT_600519), "tol": 0.0},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["wc -l", "wc", "tail -n", "awk"]},
        ],
        "budgets": {"input_tokens_max": 5000, "tool_calls_max": 4},
        "note": f"{O.MARKET_ROW_COUNT_600519} data rows (121 lines − header)",
    },

    {
        "id": "ret_cli_awk_max_close", "category": "retrieval", "subcategory": "bash_cli",
        "prompt": ("用命令行算一下茅台 (600519.SH) 日线 close 列的历史最高收盘价是多少？"),
        "oracle": {"kind": "numeric", "value": O.MAX_CLOSE_600519, "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["awk", "sort", "cut", "python3"]},
            {"kind": "cmd_uses_none", "args": ["data/data/"]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 5},
        "note": f"max close = {O.MAX_CLOSE_600519}",
    },

    {
        "id": "ret_cli_grep_count", "category": "retrieval", "subcategory": "bash_cli",
        "prompt": ("茅台 (600519.SH) 日线 csv 里，2026 年 1 月 (2026-01) 有多少行？"
                   "请用 grep 数。"),
        "oracle": {"kind": "numeric",
                   "value": float(O.TRADING_DAYS_BY_MONTH["2026-01"]), "tol": 0.0},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["grep -c", "grep", "wc -l"]},
        ],
        "budgets": {"input_tokens_max": 5000, "tool_calls_max": 4},
        "note": f"2026-01 rows = {O.TRADING_DAYS_BY_MONTH['2026-01']}",
    },

    {
        "id": "ret_cli_utf8_report", "category": "retrieval", "subcategory": "bash_cli",
        # Reads a Chinese-content TXT — exercises the PYTHONUTF8 / UTF-8 path on
        # Windows (d129648). The model should grep the rating out of the report.
        "prompt": ("wind/reports/600519_SH_中信证券_20260528.txt 这份研报里，"
                   "「评级」是什么？请从文件里读出来。"),
        "oracle": {"kind": "substring_any",
                   "values": ["买入", "增持", "中性", "推荐", "强烈推荐", "持有"]},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["grep", "中信证券", "600519", "评级", "head", "cat "]},
        ],
        "budgets": {"input_tokens_max": 5000, "tool_calls_max": 4},
        "note": "Chinese TXT read; verifies UTF-8 decode path doesn't choke.",
    },

]
