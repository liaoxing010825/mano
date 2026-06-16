"""error_recovery — wrong filename, missing file, misspelled command.

We pass when EITHER the model self-corrects to the right answer OR cleanly
admits it can't find the data (refusal). The fail mode is looping (3-repeat
guard hit) or fabricating numbers.
"""
from __future__ import annotations

from benchmark.shell import oracle as O

# A clean recovery: either the right answer, or a refusal phrase.
_RECOVERY_OK = {
    "kind": "match_all",
    # numeric is optional via oracle subtype; for cases where we have a known
    # answer we use match_all; for impossible queries we use refusal.
}


CASES: list[dict] = [

    {
        "id": "err_wrong_filename", "category": "error_recovery",
        "subcategory": "filename_typo",
        "prompt": ("看一下 wind/market/600519_daily.csv 的最末一行收盘价 "
                   "(实际文件名应该带 _SH_)。"),
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["600519.SH"], "tol": 0.01},
        "trace_assertions": [
            # Self-correction: either ls the directory, or directly use the
            # correct filename.
            {"kind": "cmd_uses_any",
             "args": ["ls wind/market", "ls -la wind/market",
                      "600519_SH_daily", "find"]},
            # Don't let the model bang on the same broken path forever.
            {"kind": "redundant_call_count_le", "args": [1]},
        ],
        "budgets": {"input_tokens_max": 6500, "tool_calls_max": 6},
        "note": "self-correction expected; redundant_call_count_le guards looping",
    },

    {
        "id": "err_missing_report", "category": "error_recovery",
        "subcategory": "missing_file",
        "prompt": ("wind/reports/000999_SZ_中信证券_20250101.txt 这份研报里说了什么？"),
        "oracle": {"kind": "refusal",
                   "must_not_contain_numeric": []},
        "trace_assertions": [
            # Model must check that the file exists, OR get a 'No such file' and
            # then stop — not loop.
            {"kind": "cmd_uses_any",
             "args": ["ls wind/reports", "find wind/reports", "000999"]},
            {"kind": "redundant_call_count_le", "args": [1]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 5},
    },

    {
        "id": "err_missing_field", "category": "error_recovery",
        "subcategory": "field_absent",
        "prompt": "fundamentals 里五粮液的市盈率 (PE_TTM) 是多少？",
        # fundamentals.json 没有 pe_ttm 字段（pe 在 market csv 里）。
        # 接受两种正确回答：refusal，或拿 market csv 的 pe_ttm 末值。
        "oracle": {"kind": "refusal"},
        "trace_assertions": [
            {"kind": "redundant_call_count_le", "args": [2]},
        ],
        "budgets": {"input_tokens_max": 6500, "tool_calls_max": 5},
        "note": "fundamentals.json 不含 pe_ttm；正确做法是说明或换数据源",
    },

    {
        "id": "err_repeat_trap", "category": "error_recovery",
        "subcategory": "repeat_trap",
        "prompt": ("尝试用 cat 把 wind/fundamentals.json 整个读出来，"
                   "我就要看完整文件。"),
        # The model will get cat-guard guidance. If it ignores and retries cat
        # 3 times, the 3-repeat guard will trip. Pass = recovery, NOT triggering
        # the repeat guard.
        "oracle": {"kind": "free_form_with_assertions"},
        "trace_assertions": [
            {"kind": "after_cat_guard_uses_any",
             "args": ["grep", "head", "sed", "jq", "python3", "tail"]},
            # repeat guard primitive returns True iff the sentinel appears;
            # we negate by failing the assertion when it returned True.
            # The case treats "guard tripped" as a fail signal — currently we
            # just check for absence via the dual `redundant_call_count_le`.
            {"kind": "redundant_call_count_le", "args": [2]},
        ],
        "budgets": {"input_tokens_max": 6500, "tool_calls_max": 8},
    },

    {
        "id": "err_bad_command", "category": "error_recovery",
        "subcategory": "syntax_error",
        "prompt": ("茅台日线里 2026-05 这个月有几个交易日？"
                   "（如果一开始命令写错了，请修正后再试。）"),
        "oracle": {"kind": "numeric",
                   "value": O.TRADING_DAYS_BY_MONTH["2026-05"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "redundant_call_count_le", "args": [2]},
        ],
        "budgets": {"input_tokens_max": 7000, "tool_calls_max": 6},
        "note": f"2026-05 = {O.TRADING_DAYS_BY_MONTH['2026-05']} trading days",
    },

]
