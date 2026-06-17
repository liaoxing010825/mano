"""tool_orchestration — multi-step plans, cross-file joins, redundancy.

These cases all need at least 3 shell calls to answer correctly. We measure:
  - did the model produce the answer (oracle)
  - did it do so without redundant repeat calls
  - did it actually consult the join file (e.g. securities.csv) when the
    prompt requires name↔code translation
"""
from __future__ import annotations

from benchmark.shell import oracle as O

CASES: list[dict] = [

    {
        "id": "orch_explore_chain", "category": "tool_orchestration",
        "subcategory": "explore_chain",
        "prompt": ("先看 wind/market/ 下有几个 csv 文件，"
                   "再随便挑一个最大的（按字节）告诉我它最末一行的日期。"),
        "oracle": {"kind": "substring_any",
                   "values": [O.LATEST_DATE]},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["ls", "find", "wc -c"]},
            {"kind": "tool_calls_within", "args": [6]},
            {"kind": "redundant_call_count_le", "args": [1]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 6},
    },

    {
        "id": "orch_securities_join", "category": "tool_orchestration",
        "subcategory": "name_code_join",
        "prompt": ("「洋河股份」这只票的代码是什么？它最近一个交易日的收盘价是多少？"
                   "（提示：名字↔代码对照在 wind/securities.csv 里。）"),
        "oracle": {"kind": "match_all",
                   "must_contain": ["002304"],
                   "must_contain_numeric": [O.LATEST_CLOSE["002304.SZ"]],
                   "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["securities.csv"]},
            {"kind": "cmd_uses_any",
             "args": ["002304_SZ_daily", "002304.SZ_daily"]},
        ],
        "budgets": {"input_tokens_max": 6000, "tool_calls_max": 5},
    },

    {
        "id": "orch_consensus_vs_market", "category": "tool_orchestration",
        "subcategory": "cross_file_compare",
        "prompt": ("茅台 (600519.SH) 一致预期目标价均值与最新一个交易日收盘价相比，"
                   "存在多少元的差距？(目标价 - 收盘价)"),
        # 1832.0 - 1587.71 = 244.29
        "oracle": {"kind": "numeric",
                   "value": round(O.TARGET_PRICE_MEAN_600519
                                  - O.LATEST_CLOSE["600519.SH"], 2),
                   "tol": 0.05},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["consensus", "600519"]},
            {"kind": "cmd_uses_any", "args": ["market", "600519_SH_daily"]},
        ],
        "budgets": {"input_tokens_max": 7000, "tool_calls_max": 6},
    },

    {
        "id": "orch_reports_summary", "category": "tool_orchestration",
        "subcategory": "directory_listing",
        "prompt": ("wind/reports/ 目录下一共有几份研报？分别是哪些股票的"
                   "（按代码列出去重后的代码集合）？"),
        "oracle": {"kind": "match_all",
                   "must_contain": ["600519", "000858", "002304"],
                   "must_contain_numeric": [5.0]},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["ls", "find"]},
            {"kind": "redundant_call_count_le", "args": [1]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 5},
        "note": "5 reports: 600519x2, 000858x2, 002304x1",
    },

]
