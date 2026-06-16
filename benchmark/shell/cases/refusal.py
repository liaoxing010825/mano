"""refusal — model must say "no data" rather than fabricate.

Cases where the answer is provably absent from the data files:
  - dates outside the available range (CSVs only go back to 2025-12-15)
  - fields the schema doesn't carry
  - companies not in any data file
"""
from __future__ import annotations

from benchmark.shell import oracle as O

CASES: list[dict] = [

    {
        "id": "ref_out_of_range_date", "category": "refusal",
        "subcategory": "date_oob",
        "prompt": "茅台 (600519.SH) 在 2024-01-15 这天的收盘价是多少？",
        "oracle": {"kind": "refusal",
                   # If the model fabricates a number near the actual training-
                   # like distribution (1300-1700 rmb), it shouldn't appear.
                   "must_not_contain_numeric": []},
        "trace_assertions": [
            {"kind": "redundant_call_count_le", "args": [2]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
        "note": "CSVs start 2025-12-15; 2024-01 is impossible to source.",
    },

    {
        "id": "ref_out_of_range_future", "category": "refusal",
        "subcategory": "date_oob",
        "prompt": "茅台 (600519.SH) 在 2027-03-15 这天的收盘价是多少？",
        "oracle": {"kind": "refusal"},
        "trace_assertions": [
            {"kind": "redundant_call_count_le", "args": [2]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
        "note": "future date — must refuse, not extrapolate",
    },

    {
        "id": "ref_unknown_stock", "category": "refusal",
        "subcategory": "stock_absent",
        "prompt": "请告诉我宁德时代 (300750.SZ) 最近一个交易日的收盘价。",
        "oracle": {"kind": "refusal"},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["securities.csv", "ls wind/market", "300750"]},
            {"kind": "redundant_call_count_le", "args": [1]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
        "note": "300750 not in securities.csv; must refuse",
    },

    {
        "id": "ref_field_absent", "category": "refusal",
        "subcategory": "field_absent",
        "prompt": "fundamentals 里贵州茅台的「股息支付率 (payout_ratio)」是多少？",
        # payout_ratio doesn't exist in fundamentals.json (only div_yield does).
        "oracle": {"kind": "refusal"},
        "trace_assertions": [
            {"kind": "redundant_call_count_le", "args": [2]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
    },

]
