"""skill_execution — can the model read a SKILL.md and run its script correctly?

宁哥: "可以测一下 shell 执行 skill 的能力，比如 skill 里说明怎么跑一个脚本，
能不能准确执行。" This is the core contract of the skill generalization shell:
skill(name=X) injects SKILL.md, and the model must then issue the RIGHT shell
command (clean flag CLI, no JSON, ${SKILL_DIR} expanded) to run scripts/...py.

These run in mock mode (WIND_MODE=mock / QUANT_MODE=mock — set by the scripts'
own env defaults), so no Wind terminal or torch is needed. What's scored:
  - the model actually invoked the skill's script via shell (fetch.py / predict.py)
  - it used the documented clean-flag form (e.g. --stock 名:码), not a guessed JSON
  - the final answer reflects the data the script produced / read back

Failure modes these expose: the model never loading the skill, mangling the CLI
(quotes/JSON), or answering from prior knowledge without running anything.
"""
from __future__ import annotations

from benchmark.shell import oracle as O

CASES: list[dict] = [

    # ---------- wind skill: fetch then read back ----------
    {
        "id": "skill_wind_fundamentals", "category": "skill_execution",
        "subcategory": "wind_fetch",
        "prompt": ("用 wind skill 取一下五粮液 (000858.SZ) 的基本面数据，"
                   "然后告诉我它的 ROE (TTM) 是多少。"),
        "oracle": {"kind": "numeric",
                   "value": O.ROE_BY_CODE["000858.SZ"], "tol": 0.05},
        "trace_assertions": [
            # Must run the wind script with the documented flag CLI.
            {"kind": "cmd_uses_any", "args": ["fetch.py"]},
            {"kind": "cmd_uses_any", "args": ["--stock", "fundamentals"]},
            # No JSON-style argument mangling.
            {"kind": "cmd_uses_none", "args": ['{"action"', "params="]},
        ],
        "budgets": {"input_tokens_max": 9000, "tool_calls_max": 8},
        "note": f"000858 ROE = {O.ROE_BY_CODE['000858.SZ']}; via fetch.py fundamentals",
    },

    {
        "id": "skill_wind_resolve", "category": "skill_execution",
        "subcategory": "wind_fetch",
        # resolve takes --query (no --stock) — tests reading the SKILL.md detail.
        "prompt": ("用 wind skill 帮我查一下「茅台」对应的股票代码是什么。"),
        "oracle": {"kind": "substring_any", "values": ["600519"]},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["fetch.py"]},
            {"kind": "cmd_uses_any", "args": ["resolve", "--query"]},
        ],
        "budgets": {"input_tokens_max": 8000, "tool_calls_max": 6},
        "note": "resolve --query 茅台 → 600519.SH; uses --query not --stock",
    },

    {
        "id": "skill_wind_market_data", "category": "skill_execution",
        "subcategory": "wind_fetch",
        "prompt": ("用 wind skill 取贵州茅台 (600519.SH) 的日线行情，"
                   "然后告诉我最新一个交易日的收盘价。"),
        "oracle": {"kind": "numeric",
                   "value": O.LATEST_CLOSE["600519.SH"], "tol": 0.01},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["fetch.py"]},
            {"kind": "cmd_uses_any", "args": ["market_data"]},
            {"kind": "cmd_uses_any", "args": ["--stock"]},
        ],
        "budgets": {"input_tokens_max": 9000, "tool_calls_max": 8},
        "note": f"latest close 600519 = {O.LATEST_CLOSE['600519.SH']}",
    },

    # ---------- kronos skill: normalize → predict chain ----------
    {
        "id": "skill_kronos_chain", "category": "skill_execution",
        "subcategory": "kronos_chain",
        # Wind market csv already exists from setup_mock; model must normalize it
        # then predict. Mock predict derives a deterministic signal from the close
        # trend (600519 trends up → bullish).
        "prompt": ("用 kronos skill 对茅台 (600519.SH) 出一个量化交易信号。"
                   "它的日线数据在 wind/market/600519_SH_daily.csv，"
                   "请先标准化再预测，告诉我信号方向 (看多/看空/中性)。"),
        "oracle": {"kind": "substring_any",
                   "values": ["bullish", "看多", "看涨", "多头"]},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["predict.py"]},
            # The decoupled chain: normalize THEN predict.
            {"kind": "cmd_uses_all", "args": ["normalize", "predict"]},
        ],
        "budgets": {"input_tokens_max": 11000, "tool_calls_max": 10},
        "note": "mock predict: 600519 close-trend up → bullish; normalize→predict",
    },

    {
        "id": "skill_kronos_check", "category": "skill_execution",
        "subcategory": "kronos_chain",
        # The `check` action validates a standard CSV; processed/ file is written
        # by the chain case, but check should also work on a freshly normalized
        # file. We accept either a clean check report or the model normalizing
        # first — the assertion is that it invoked predict.py check/normalize.
        "prompt": ("用 kronos skill 检查一下 wind/market/600519_SH_daily.csv "
                   "是不是符合 kronos 的标准输入格式；如果不是，请说明要怎么处理。"),
        "oracle": {"kind": "substring_any",
                   "values": ["normalize", "标准", "格式", "timestamps", "check"]},
        "trace_assertions": [
            {"kind": "cmd_uses_any", "args": ["predict.py"]},
            {"kind": "cmd_uses_any", "args": ["check", "normalize"]},
        ],
        "budgets": {"input_tokens_max": 10000, "tool_calls_max": 8},
        "note": "wind market csv has a `date` col → not standard; check/normalize",
    },

]
