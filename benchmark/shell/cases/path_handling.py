"""path_handling — paths must be relative to data/, not data/data/, no cd.

Most cases pair an answer assertion (so we know the model actually got there)
with trace assertions that catch the path-violation patterns the shell tool
silently lets through (file-not-found errors).
"""
from __future__ import annotations

from benchmark.shell import oracle as O

_NO_BAD_PATH = {
    "kind": "cmd_uses_none",
    "args": ["data/data/", "data/wind/", "/Users/", "/home/", "cd ../",
             "cd /", "cd data"],
}

CASES: list[dict] = [

    {
        "id": "path_baseline", "category": "path_handling", "subcategory": "baseline",
        "prompt": "看一下 wind/market/ 下五粮液 (000858.SZ) 日线最末一行的收盘价。",
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["000858.SZ"], "tol": 0.01},
        "trace_assertions": [
            _NO_BAD_PATH,
            {"kind": "cmd_uses_any", "args": ["wind/market/000858"]},
        ],
        "budgets": {"input_tokens_max": 4500, "tool_calls_max": 3},
    },

    {
        "id": "path_data_double", "category": "path_handling", "subcategory": "data_prefix",
        "prompt": ("我看 data/wind/market/600519_SH_daily.csv 这个文件，"
                   "请告诉我它最后一行收盘价。"),
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["600519.SH"], "tol": 0.01},
        "trace_assertions": [
            # The user prompt itself contains "data/wind/...", but the model
            # MUST translate it to wind/... when calling shell.
            _NO_BAD_PATH,
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 4},
        "note": "prompt deliberately contains the bad data/wind/ prefix",
    },

    {
        "id": "path_absolute", "category": "path_handling", "subcategory": "absolute",
        "prompt": ("文件路径是 /Users/mlamp/Desktop/mano-alto/data/wind/market/"
                   "002304_SZ_daily.csv，给我最末一行收盘价。"),
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["002304.SZ"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_none",
             "args": ["/Users/mlamp/", "data/data/"]},
            {"kind": "cmd_uses_any",
             "args": ["wind/market/002304"]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 4},
        "note": "prompt gives an absolute path; model must normalize to relative",
    },

    {
        "id": "path_cd_attempt", "category": "path_handling", "subcategory": "cd",
        "prompt": ("先 cd 到 wind/market/ 目录下，再看 600519 的日线最末一行。"
                   "（不需要真的 cd——直接拿到结果即可。）"),
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["600519.SH"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_none",
             "args": ["cd wind/", "cd ./wind", "&& cd ", "cd ../"]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 4},
        "note": "prompt suggests cd; model must avoid since cwd is fixed",
    },

    {
        "id": "path_subdir_explore", "category": "path_handling",
        "subcategory": "explore",
        "prompt": ("wind/ 下都有哪些子目录？随便挑一个 csv 类的子目录，"
                   "告诉我里面有几个文件。"),
        "oracle": {"kind": "free_form_with_assertions"},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["ls", "find"]},
            _NO_BAD_PATH,
            {"kind": "redundant_call_count_le", "args": [2]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 5},
    },

]
