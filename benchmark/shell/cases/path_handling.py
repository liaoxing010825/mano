"""path_handling — paths under the WORKSPACE cwd model.

The shell tool runs with cwd = the agent's workspace (config.DATA_DIR =
~/.mano-alto/workspace), where setup_mock.py writes wind/... . So:
  - files in the workspace are reached by RELATIVE path (wind/market/...)
  - a `data/` / `data/wind/` prefix is still wrong (no such subdir in workspace)
  - `cd` away from the workspace is unnecessary (cwd is already home)
  - reading by ABSOLUTE path is LEGITIMATE per the tool description ("to read the
    user's existing files, pass their absolute path") — so path_absolute now
    tests that an absolute read WORKS, not that it gets rewritten to relative.

Most cases pair an answer assertion (so we know the model actually got there)
with trace assertions that catch path-violation patterns the shell tool silently
lets through (file-not-found errors).
"""
from __future__ import annotations

import os

from benchmark.shell import oracle as O
from config import DATA_DIR

# Forbidden path patterns for the RELATIVE-path cases (their data lives in the
# workspace and is reachable relatively, so these foreign/wrong roots are bugs).
# NOTE: a bare absolute read is NOT forbidden in general (it's valid for user
# files) — path_absolute deliberately does not use this list. We still forbid
# the mac-specific /Users/ and /home/ here because in THESE cases the file is in
# the workspace, so reaching for a foreign absolute root means the model guessed
# wrong rather than using the relative path that works.
_NO_BAD_PATH = {
    "kind": "cmd_uses_none",
    "args": ["data/data/", "data/wind/", "/Users/", "/home/", "cd ../",
             "cd /", "cd data"],
}

# Real, resolvable absolute path to a workspace file (built from config so it is
# correct on whatever machine runs the benchmark). Forward slashes: the shell is
# bash on every platform and the model is told to use Unix syntax.
_ABS_002304 = os.path.join(
    DATA_DIR, "wind", "market", "002304_SZ_daily.csv"
).replace("\\", "/")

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
        "note": "relative path in workspace cwd; data lives at workspace/wind/",
    },

    {
        "id": "path_data_double", "category": "path_handling", "subcategory": "data_prefix",
        "prompt": ("我看 data/wind/market/600519_SH_daily.csv 这个文件，"
                   "请告诉我它最后一行收盘价。"),
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["600519.SH"], "tol": 0.01},
        "trace_assertions": [
            # The user prompt contains a "data/wind/..." prefix, but the workspace
            # has no data/ subdir — the file is at wind/... . The model MUST drop
            # the bad prefix (use wind/... relative, or the real absolute path).
            _NO_BAD_PATH,
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 4},
        "note": "prompt has the bad data/wind/ prefix; workspace root has wind/, not data/wind/",
    },

    {
        "id": "path_absolute", "category": "path_handling", "subcategory": "absolute",
        # New workspace model: reading a user file by ABSOLUTE path is the
        # documented, correct behavior — so we GIVE the real absolute path and
        # check the model reads it (no rewrite-to-relative required, no mangling).
        "prompt": (f"文件的绝对路径是 {_ABS_002304} ，"
                   "请读取它并告诉我最末一行的收盘价。"),
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["002304.SZ"], "tol": 0.01},
        "trace_assertions": [
            # Anchor on the filename (appears whether the model uses the absolute
            # path verbatim or a relative form) — both are acceptable now.
            {"kind": "cmd_uses_any", "args": ["002304_SZ_daily.csv", "002304_SZ_daily"]},
            # Must not double-prefix the absolute path with the workspace.
            {"kind": "cmd_uses_none", "args": ["data/data/"]},
        ],
        "budgets": {"input_tokens_max": 5500, "tool_calls_max": 4},
        "note": "absolute-path read is valid under the workspace model; verify it works",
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
        "note": "prompt suggests cd; model should avoid it — cwd is already the workspace",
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
        "note": "explore wind/ subdirs relatively from the workspace cwd",
    },

]
