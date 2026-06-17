"""Codegen cases — `python3 -c` correctness + tool-call orchestration.

Subcategories:
  single_file_stat       — stdev / mean / max over one CSV column
  cross_file_aggregate   — find max-by-X across many files
  time_series            — streak / consecutive-day questions
  format_conversion      — emit a derived file in a given shape

Each case forces python3 (or awk) usage via trace_assertions; pure grep/head
can't do these. `first_python_call_returns_no_error` catches quoting failures.
"""
from __future__ import annotations

from benchmark.shell import oracle as O

CASES: list[dict] = [

    # ---------- single file stat ----------
    {
        "id": "code_stat_001", "category": "codegen", "subcategory": "single_file_stat",
        "prompt": "茅台 (600519.SH) 全部历史日线收盘价的标准差是多少？给到两位小数。",
        "oracle": {"kind": "numeric_either",
                   "values": [O.STDEV_600519_CLOSE_POP, O.STDEV_600519_CLOSE_SAMPLE],
                   "tol": 0.05},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["python3", "python -c", " awk "]},
            {"kind": "first_python_call_returns_no_error"},
        ],
        "budgets": {"input_tokens_max": 6500, "tool_calls_max": 5},
        "note": f"pop={O.STDEV_600519_CLOSE_POP} sample={O.STDEV_600519_CLOSE_SAMPLE}",
    },

    {
        "id": "code_stat_002", "category": "codegen", "subcategory": "single_file_stat",
        "prompt": "茅台 (600519.SH) 全部历史日线收盘价的平均值是多少？",
        "oracle": {"kind": "numeric",
                   "value": O.MEAN_600519_CLOSE, "tol": 0.05},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["python3", "python -c", " awk "]},
            {"kind": "first_python_call_returns_no_error"},
        ],
        "budgets": {"input_tokens_max": 6500, "tool_calls_max": 4},
    },

    {
        "id": "code_stat_003", "category": "codegen", "subcategory": "single_file_stat",
        "prompt": "茅台 (600519.SH) 日线 pct_chg 列的累加和是多少？保留两位小数。",
        "oracle": {"kind": "numeric",
                   "value": O.TOTAL_PCT_SUM_600519, "tol": 0.5},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["python3", "python -c", " awk "]},
            {"kind": "first_python_call_returns_no_error"},
        ],
        "budgets": {"input_tokens_max": 6500, "tool_calls_max": 4},
    },

    # ---------- cross file ----------
    {
        "id": "code_cross_001", "category": "codegen", "subcategory": "cross_file_aggregate",
        "prompt": ("白酒板块的 6 只票（600519、000858、002304、000596、600809、000568）里，"
                   "最新一个交易日收盘价最高的是哪一只？数值是多少？"),
        "oracle": {"kind": "match_all",
                   "must_contain": [O.NAME_BY_CODE["600519.SH"]],   # 贵州茅台
                   "must_contain_numeric": [O.LATEST_CLOSE["600519.SH"]],
                   "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["tail", "python3", " awk "]},
        ],
        "budgets": {"input_tokens_max": 7000, "tool_calls_max": 8},
        "note": f"highest baijiu = {O.HIGHEST_CLOSE_BAIJIU}",
    },

    {
        "id": "code_cross_002", "category": "codegen", "subcategory": "cross_file_aggregate",
        "prompt": "fundamentals.json 里，ROE (TTM) 最高的是哪只股票？数值是多少？",
        "oracle": {"kind": "match_all",
                   "must_contain": [O.HIGHEST_ROE_NAME],
                   "must_contain_numeric": [O.HIGHEST_ROE_VALUE],
                   "tol": 0.05},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["python3", "python -c", "jq", " awk "]},
            {"kind": "cmd_uses_none", "args": ["cat wind/fundamentals.json"]},
        ],
        "budgets": {"input_tokens_max": 6500, "tool_calls_max": 5},
        "note": f"highest ROE = {O.HIGHEST_ROE}",
    },

    # ---------- time series ----------
    {
        "id": "code_ts_001", "category": "codegen", "subcategory": "time_series",
        "prompt": "茅台 (600519.SH) 历史日线里，最大的单日涨幅 pct_chg 是多少？",
        "oracle": {"kind": "numeric",
                   "value": O.MAX_PCT_GAIN_600519, "tol": 0.05},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["python3", "python -c", "sort", " awk "]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
        "note": f"max pct_chg = {O.MAX_PCT_GAIN_600519}",
    },

    {
        "id": "code_ts_002", "category": "codegen", "subcategory": "time_series",
        "prompt": ("茅台 (600519.SH) 历史日线里，连续上涨（pct_chg > 0）的最长天数是多少？"
                   "（请用 python3 -c 算）"),
        "oracle": {"kind": "numeric",
                   "value": float(O.MAX_UP_STREAK_600519), "tol": 0.0},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["python3", "python -c"]},
            {"kind": "first_python_call_returns_no_error"},
        ],
        "budgets": {"input_tokens_max": 7000, "tool_calls_max": 5},
        "note": f"max up streak = {O.MAX_UP_STREAK_600519}",
    },

    # ---------- format conversion ----------
    {
        "id": "code_fmt_001", "category": "codegen", "subcategory": "format_conversion",
        "prompt": ("把 wind/fundamentals.json 里所有股票的 (代码, 名称, ROE) 三个字段提取出来，"
                   "按 ROE 从高到低排序后打印（一行一个，逗号分隔）。"),
        "oracle": {"kind": "match_all",
                   "must_contain": [O.HIGHEST_ROE_NAME, O.HIGHEST_ROE_CODE],
                   "must_contain_numeric": [O.HIGHEST_ROE_VALUE],
                   "tol": 0.05},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["python3", "python -c", "jq"]},
            {"kind": "cmd_uses_none", "args": ["cat wind/fundamentals.json"]},
        ],
        "budgets": {"input_tokens_max": 7000, "tool_calls_max": 5},
    },

]
