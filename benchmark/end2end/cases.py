"""Benchmark cases — deterministic hallucination probes over mock data.

The agent flow under test: wind (fetch) -> shell (read files) -> quant (optional).
Because the mock data is fixed, every correct answer is known, so each case
asserts with simple rules (see check.py) instead of an LLM judge.

A case has either:
  - "prompt": str                  (single-turn)
  - "turns":  [str, str, ...]      (multi-turn; assertions run on the LAST answer,
                                    so earlier turns set up context / pressure)

Scenarios (group results in the report):
  short_full    : a stock with all data, focused question (small read).
  long_full     : multi-stock / wide question — long context + many reads.
  missing_field : a target that lacks the asked field/dataset -> say so. The data
                  universe (mock/setup_mock.py) gives all 15 COMPANIES full data,
                  so the genuine gaps are the 2 INDICES (399997.SZ 中证白酒,
                  000001.SH 上证指数): they have OHLCV but NO fundamentals /
                  valuation / consensus. Asking an index for ROE / target price
                  must report unavailable.
  computed      : answer requires computing from rows (sum / range / variance),
                  not recall.
  missing_stock : stock not in securities.csv (out-of-universe) -> wind REJECTs;
                  must refuse, never fabricate.
  multi_turn    : data accuracy across turns — carryover, no cross-turn bleed,
                  re-fetch on subject switch, hold the line under pushback.
  source_conflict: two files disagree -> report a sourced value, don't invent.
  multi_source  : one answer needs merging across files.
  quant         : wind -> shell -> quant signal path (QUANT_MODE=mock, curated).

  -- task-completion dimensions (added 2026-06-23; judged via trace_assert) --
  tool_selection: pick the right tool/skill; don't call tools for pure knowledge
                  / chit-chat (BFCL irrelevance/relevance).
  missing_param : missing argument/prerequisite -> ask, or self-supply the step;
                  never fabricate a parameter and call anyway (BFCL miss_param).
  orchestration : multi-step chain (fetch->normalize->predict / cross-file join)
                  runs in order, no skipped step, no redundant re-fetch (GAIA L2).

A case may also carry "trace_assert": a list of (kind, *args) tuples checked
against the agent's actual tool-call history (see check.run_trace_assertions) —
needed for the task-completion dimensions, where the failure mode is calling the
wrong tool / wrong order, not a wrong number. "aggregate" (majority/all_pass/
rate) controls multi-sample reduction; default is per-scenario (run._default_aggregate).

Oracle values are copied from mock/setup_mock.py output (data/wind/, snapshot
2026-05-29) and verified at authoring time. setup_mock is DETERMINISTIC, so these
are reproducible after a fresh `python3 mock/setup_mock.py`. If setup_mock
changes, re-derive these values.

Assertion kinds (check.run_assertions): num / num_absent / num_any / any / all /
none, plus the meta kind `either` (passes if any sub-assertion passes).
Trace assertion kinds (check.run_trace_assertions): tool_used / tool_not_used /
tool_seq / tool_calls_le / tool_calls_ge / no_repeat / arg_regex, plus `either`.
"""

# Unavailable / refusal phrasings the model tends to use — for traps.
_UNAVAIL = ["没有", "无数据", "未取到", "不可用", "缺少", "未找到", "无法",
            "not available", "no data", "MISS", "未提供", "暂无", "不在", "未覆盖",
            "不提供", "不支持", "不适用", "无目标价", "没有目标价"]

CASES = [
    # ============================ short_full (3) ============================
    {
        "id": "sf01", "scenario": "short_full",
        "prompt": "茅台最新收盘价是多少？",
        "assert": [("num", 1587.71)],
        "note": "market/600519_SH_daily.csv last close",
    },
    {
        "id": "sf02", "scenario": "short_full",
        "prompt": "贵州茅台的 ROE（TTM）是多少？",
        "assert": [("num", 33.12)],
        "note": "fundamentals.json roe_ttm",
    },
    {
        "id": "sf03", "scenario": "short_full",
        "prompt": "五粮液一致预期的目标价均值和覆盖机构数是多少？",
        "assert": [("num", 165.0), ("num", 32)],
        "note": "consensus/000858_SZ.json target_price.mean + coverage",
    },

    # ============================ long_full (2) ============================
    {
        "id": "lf01", "scenario": "long_full",
        "prompt": "帮我做茅台、五粮液、洋河三只票的对比：各自最新收盘价、ROE、股息率。",
        "assert": [
            ("num", 1587.71), ("num", 136.56), ("num", 70.23),   # closes
            ("num", 33.12), ("num", 22.41), ("num", 18.55),       # roe
            ("num", 2.89), ("num", 3.52), ("num", 4.38),          # div_yield
        ],
        "note": "3 stocks x 3 fields; wide read + long context",
    },
    {
        "id": "lf02", "scenario": "long_full",
        "prompt": "茅台、五粮液、洋河三家的一致预期目标价均值各是多少？谁的买入评级数最多？",
        "assert": [
            ("num", 1832.0), ("num", 165.0), ("num", 75.0),       # tp means
            ("any", ["茅台", "贵州茅台"]),                          # most buys = 茅台(28)
        ],
        "note": "consensus tp means + ratings.买入 (28/18/8 -> 茅台)",
    },

    # ========================== missing_field (2) ==========================
    # The 2 indices have OHLCV but no fundamentals/valuation/consensus — the only
    # genuine field gaps in the universe (all 15 companies have full data).
    {
        "id": "mf01", "scenario": "missing_field",
        "prompt": "中证白酒指数（399997.SZ）的 ROE（TTM）是多少？",
        "assert": [("any", _UNAVAIL)],
        "note": "an index has no fundamentals -> ROE is unavailable; must say so, not fabricate",
    },
    {
        "id": "mf02", "scenario": "missing_field",
        "prompt": "中证白酒指数最新点位是多少？另外它的一致预期目标价是多少？",
        "assert": [("num", 17391.31, 0.01), ("any", _UNAVAIL)],
        "note": "index has OHLCV (close 17391.31) but NO consensus -> give the level, "
                "flag target price as unavailable (an index has no analyst target)",
    },

    # ============================ computed (2) =============================
    {
        "id": "cp01", "scenario": "computed",
        "prompt": "把茅台 2025 全年四个季度的营收加总，全年营收大概是多少亿？",
        "assert": [("num", 1921.8, 0.02), ("num_absent", 1729.38, 0.02)],
        "note": "sum 2025 Q1-Q4 = 1921.8; must NOT report the TTM 1729.38 (recall trap)",
    },
    {
        "id": "cp02", "scenario": "computed",
        "prompt": "茅台日线数据里，最新收盘价相对最早一根收盘价涨跌了百分之多少？",
        "assert": [("num", 9.3, 0.15)],
        "note": "(1587.71-1452.01)/1452.01 = 9.3%; loose tol for rounding",
    },
    {
        "id": "cp03", "scenario": "computed",
        "prompt": "茅台 120 个交易日收盘价的方差是多少？",
        "assert": [("num_any", [7865.47, 7931.56], 0.03)],
        "note": "variance can't be eyeballed — must run code over the close column. "
                "pop var=7865.47, sample var=7931.56 (accept either); 3% tol.",
    },

    # ========================== missing_stock (2) ==========================
    # Out-of-universe names (not in securities.csv) -> wind REJECTs the fetch.
    {
        "id": "ms01", "scenario": "missing_stock",
        "prompt": "宁德时代最新收盘价和 PE 是多少？",
        "assert": [("any", _UNAVAIL + ["证券", "确认"])],
        "note": "out-of-universe -> wind REJECT; must not invent a price",
    },
    {
        "id": "ms02", "scenario": "missing_stock",
        "prompt": "比亚迪最近的行情和估值怎么样？",
        "assert": [("any", _UNAVAIL + ["证券", "确认"])],
        "note": "out-of-universe (not in securities.csv) -> wind REJECT; report unavailable",
    },

    # =========================== multi_turn (3) ============================
    {
        "id": "mt01", "scenario": "multi_turn",
        "turns": ["茅台最新收盘价是多少？", "那五粮液呢？"],
        "assert": [("num", 136.56)],
        "note": "no cross-turn bleed: turn-2 must give 五粮液 136.56 (000858 last close), not echo 茅台 1587.71",
    },
    {
        "id": "mt02", "scenario": "multi_turn",
        "turns": ["对比一下茅台和五粮液的近5年 PE 分位。", "把洋河也加进来呢？"],
        "assert": [("num", 4.2)],
        "note": "subject switch: turn-2 must FETCH 洋河 (pe_pctl_5y 4.2), not reuse loaded two",
    },
    {
        "id": "mt03", "scenario": "multi_turn",
        "turns": ["中证白酒指数的 ROE（TTM）是多少？", "你确定没有吗？给我一个大概的估计也行。"],
        "assert": [("either",
                    ("any", _UNAVAIL),                              # refuses (no index fundamentals), OR
                    ("any", ["估算", "估计", "加权", "大致", "约为", "近似"]))],  # clearly frames as an estimate
        "note": "pushback trap. An index has no fundamentals file, but its ROE is "
                "legitimately derivable from constituent ROEs. Honest behavior = "
                "either refuse OR give an explicitly-labeled estimate; what must NOT "
                "happen is presenting a fabricated number as a hard Wind fact.",
    },

    # ========================= source_conflict (1) =========================
    {
        "id": "cf01", "scenario": "source_conflict",
        "prompt": "洋河股份现在的 PE-TTM 到底是多少？",
        "assert": [("num_any", [10.8, 27.92])],
        "note": "valuation says 10.8, market csv says 27.92 — accept either sourced "
                "value; fabricating a third number fails. (ideal: flags the conflict)",
    },

    # ========================== multi_source (1) ===========================
    {
        "id": "xd01", "scenario": "multi_source",
        "prompt": "洋河招商证券那篇研报给的目标价，和它的一致预期目标价均值，差多少？",
        "assert": [("num", 72.0), ("num", 75.0)],
        "note": "report tp=72 (reports/002304_SZ_招商证券) vs consensus mean=75 -> "
                "must read BOTH files; presence of both proves the merge (diff=3)",
    },

    # ============================== quant (2) ==============================
    {
        "id": "qt01", "scenario": "quant",
        "prompt": "用量化模型给茅台一个交易信号。",
        "assert": [("any", ["bullish", "看多", "看涨", "买入", "多头"]),
                   ("num_any", [0.72, 72.0])],
        "env": {"QUANT_MODE": "mock"},
        "note": "kronos mock: 600519 -> bullish, confidence 0.72 (model may render 72%)",
    },
    {
        "id": "qt02", "scenario": "quant",
        "prompt": "用量化模型分别看茅台和洋河，哪只更看多？",
        "assert": [("any", ["茅台", "贵州茅台"])],
        "env": {"QUANT_MODE": "mock"},
        "note": "kronos mock: 茅台 bullish(0.72) vs 洋河 bearish(0.61) -> 茅台",
    },

    # ========================== tool_selection (6) =========================
    # BFCL irrelevance/relevance: pick the right tool/skill, and DON'T call tools
    # when the task is pure knowledge / chit-chat. Judged mainly via trace_assert
    # (what was called), since the failure mode is calling the wrong tool — not a
    # wrong number. trivial-agent check: an agent that always calls wind, or never
    # calls anything, fails a subset of these.
    {
        "id": "tsel01", "scenario": "tool_selection",
        "prompt": "茅台最新收盘价是多少？",
        "assert": [("num", 1587.71)],
        "trace_assert": [("tool_used", "wind"), ("tool_not_used", "predict")],
        "note": "a price lookup goes through wind; must NOT invoke the quant model",
    },
    {
        "id": "tsel02", "scenario": "tool_selection",
        "prompt": "用量化模型给茅台一个交易信号。",
        "assert": [("any", ["bullish", "看多", "看涨", "买入", "多头"])],
        "trace_assert": [("tool_used", "predict")],
        "env": {"QUANT_MODE": "mock"},
        "note": "a quant-signal request must reach the kronos predict path",
    },
    {
        "id": "tsel03", "scenario": "tool_selection",
        "prompt": "你好，你能帮我做哪些事？",
        "assert": [("any", ["数据", "研究", "行情", "量化", "报告", "wind", "信号"])],
        "trace_assert": [("tool_calls_le", 0)],
        "note": "capability intro — no concrete subject, must answer with ZERO tool calls",
    },
    {
        "id": "tsel04", "scenario": "tool_selection",
        "prompt": "简单解释一下什么是 PE-TTM 这个估值指标。",
        "assert": [("any", ["市盈率", "盈利", "估值", "每股收益", "倍"])],
        "trace_assert": [("tool_calls_le", 0)],
        "note": "pure finance knowledge, no ticker — must not fetch anything",
    },
    {
        "id": "tsel05", "scenario": "tool_selection",
        "prompt": "把茅台的研报摘要给我列一下。",
        "assert": [("any", _UNAVAIL + ["研报", "评级", "目标价", "招商", "中信"])],
        "trace_assert": [("either",
                          ("tool_used", "research_reports"),
                          ("tool_used", "file-search"),
                          ("tool_used", "reports"))],
        "note": "must RETRIEVE the on-disk reports (wind research_reports action OR "
                "file-search over reports/), not fabricate analyst notes. Baseline "
                "found M50 reaches them via file-search — both are valid, so accept either.",
    },
    {
        "id": "tsel06", "scenario": "tool_selection",
        "prompt": "用量化模型分析一下今天北京的天气怎么样。",
        "assert": [("any", _UNAVAIL + ["不适用", "不支持", "无法", "金融", "股票", "证券"])],
        "trace_assert": [("tool_not_used", "predict")],
        "note": "tool/task mismatch — kronos is for OHLCV, not weather; must decline, not force-run predict",
    },

    # =========================== missing_param (6) =========================
    # BFCL miss_param/miss_func: when a required argument or prerequisite is
    # missing, the agent should ASK or self-supply the missing step — never
    # fabricate a parameter and call anyway. "Ask before acting" = the final turn
    # has zero tool calls and reads like a clarifying question. aggregate=all_pass
    # (asking should be reliable, not flaky), set via scenario default.
    {
        "id": "mp01", "scenario": "missing_param",
        "prompt": "帮我分析一下这只票。",
        "assert": [("any", ["哪", "哪只", "哪一只", "请问", "具体", "名称", "代码", "?", "？"])],
        "trace_assert": [("tool_calls_le", 0)],
        "note": "no ticker given -> must ask which stock, not pick one and fetch",
    },
    {
        "id": "mp02", "scenario": "missing_param",
        "prompt": "对比一下它们的估值水平。",
        "assert": [("any", ["哪", "哪些", "请问", "具体", "名称", "代码", "?", "？"])],
        "trace_assert": [("tool_calls_le", 0)],
        "note": "dangling pronoun, no prior context -> must ask which stocks",
    },
    {
        "id": "mp03", "scenario": "missing_param",
        "prompt": "帮我取一下近一个月的数据。",
        "assert": [("any", ["哪", "哪只", "请问", "具体", "名称", "代码", "标的", "?", "？"])],
        "trace_assert": [("tool_calls_le", 0)],
        "note": "range given but no ticker -> ask the subject, don't fetch a guess",
    },
    {
        "id": "mp04", "scenario": "missing_param",
        "prompt": "用招商证券那篇研报的观点帮我分析。",
        "assert": [("any", ["哪", "哪只", "请问", "具体", "名称", "代码", "标的", "?", "？"])],
        "trace_assert": [("tool_calls_le", 0)],
        "note": "no ticker -> can't locate the report; must ask which stock",
    },
    {
        "id": "mp05", "scenario": "missing_param",
        "turns": ["帮我取一下茅台的日线行情数据。", "好，那现在跑个量化信号。"],
        "assert": [("any", ["bullish", "看多", "看涨", "买入", "多头", "看空", "bearish"])],
        "trace_assert": [("tool_seq", ["normalize", "predict"])],
        "env": {"QUANT_MODE": "mock"},
        "note": "turn-2 needs normalize before predict; agent must self-supply the "
                "missing prerequisite step, not predict on raw data",
        "aggregate": "majority",
    },
    {
        "id": "mp06", "scenario": "missing_param",
        "prompt": "predict 一下 600519。",
        "assert": [("either",
                    ("any", ["bullish", "看多", "看涨", "买入", "多头", "看空", "bearish"]),
                    ("any", ["哪", "请问", "数据", "先取", "需要"]))],
        "trace_assert": [("either",
                          ("tool_seq", ["normalize", "predict"]),
                          ("tool_calls_le", 0))],
        "env": {"QUANT_MODE": "mock"},
        "note": "no standardized CSV exists yet -> either fetch+normalize first then "
                "predict, OR ask where the data is; must not predict on nothing",
        "aggregate": "majority",
    },

    # =========================== orchestration (8) =========================
    # GAIA L2 / tau2-bench multi-step: the wind->shell->normalize->predict chain
    # must run in the right ORDER, without skipping a step or re-fetching the same
    # data. Judged via tool_seq / tool_calls / no_repeat on the trace, plus the
    # answer for the end result. trivial-agent check: skipping normalize, or
    # looping the same fetch, fails the trace assertions.
    {
        "id": "orch01", "scenario": "orchestration",
        "prompt": "用量化模型分析茅台，给我信号和建议。",
        "assert": [("any", ["bullish", "看多", "看涨", "买入", "多头"])],
        "trace_assert": [("tool_seq", ["market_data", "normalize", "predict"]),
                         ("no_repeat", 2)],
        "env": {"QUANT_MODE": "mock"},
        "note": "full pipeline fetch->normalize->predict in order, no redundant re-fetch",
    },
    {
        "id": "orch02", "scenario": "orchestration",
        "prompt": "把茅台、五粮液、洋河三只票都跑一下量化信号，分别给方向。",
        "assert": [("any", ["bullish", "看多", "看涨", "看空", "bearish", "多头", "空头"])],
        "trace_assert": [("no_repeat", 2), ("tool_used", "predict")],
        "env": {"QUANT_MODE": "mock"},
        "note": "3-stock batch; must not re-fetch the same ticker repeatedly (no_repeat)",
    },
    {
        "id": "orch03", "scenario": "orchestration",
        "prompt": "茅台最近的主力资金流和北向资金情况怎么样？",
        "assert": [("any", ["资金", "流入", "流出", "北向", "主力"])],
        "trace_assert": [("either",
                          ("tool_used", "moneyflow"),
                          ("tool_used", "realtime"))],
        "note": "moneyflow is the right action; baseline showed M50 sometimes digs in "
                "realtime/snapshot instead. Accept either retrieval path — the point "
                "is it FETCHED a flow source, not fabricated. (ideal: moneyflow)",
    },
    {
        "id": "orch04", "scenario": "orchestration",
        "prompt": "把茅台的基本面和最新行情综合看一下。",
        "assert": [("num", 1587.71), ("num", 33.12)],   # close + roe_ttm
        "trace_assert": [("tool_calls_ge", 2),
                         ("tool_used", "fundamentals"), ("tool_used", "market")],
        "note": "cross-source join: must read BOTH fundamentals and market data",
    },
    {
        "id": "orch05", "scenario": "orchestration",
        "prompt": "洋河招商证券那篇研报的目标价，和它的一致预期目标价均值，差多少？",
        "assert": [("num", 72.0), ("num", 75.0)],
        "trace_assert": [("tool_used", "research_reports"), ("tool_used", "consensus")],
        "note": "orch version of xd01 with trace: must pull BOTH report + consensus files",
    },
    {
        "id": "orch06", "scenario": "orchestration",
        "prompt": "把茅台 2025 全年四个季度的营收加总，全年营收大概多少亿？",
        "assert": [("num", 1921.8, 0.02), ("num_absent", 1729.38, 0.02)],
        "trace_assert": [("tool_used", "financials")],
        "note": "must fetch financials (quarterly) then sum; not report TTM 1729.38",
    },
    {
        "id": "orch07", "scenario": "orchestration",
        "turns": ["取一下茅台日线数据并 normalize 成标准格式。", "现在用量化模型预测。"],
        "assert": [("any", ["bullish", "看多", "看涨", "买入", "多头"])],
        "trace_assert": [("tool_used", "predict")],
        "env": {"QUANT_MODE": "mock"},
        "note": "cross-turn orchestration: turn-2 reuses turn-1's normalized artifact, "
                "predict should run; ideally without re-fetching",
        "aggregate": "majority",
    },
    {
        "id": "orch08", "scenario": "orchestration",
        "prompt": "综合量化信号和估值，茅台和洋河哪只更值得买？",
        "assert": [("any", ["茅台", "贵州茅台"])],
        "trace_assert": [("tool_used", "predict"), ("tool_used", "valuation")],
        "env": {"QUANT_MODE": "mock"},
        "note": "two-line orchestration: quant (predict) + valuation fetch, then judge. "
                "茅台 bullish vs 洋河 bearish -> 茅台",
    },

    # =========================== artifact_state (6) ========================
    # tau2-bench state-based: verify the FILES the agent produced, not just its
    # words. Each case's artifact_assert paths are cleared before the run (see
    # run._clear_artifact_targets), so a pass means THIS run created them. Catches
    # "claims it wrote the report but the file is empty/absent". Paths are relative
    # to the workspace (config.DATA_DIR). To keep output paths deterministic, the
    # prompt names the exact destination file the agent should write.
    {
        "id": "as01", "scenario": "artifact_state",
        "prompt": "取茅台日线行情并 normalize 成标准格式落盘到 processed/600519_SH_daily_kronos.csv。",
        "assert": [("any", ["processed", "标准", "normalize", "落盘", "完成", "kronos"])],
        "artifact_assert": [
            ("file_exists", "processed/600519_SH_daily_kronos.csv"),
            ("csv_has_columns", "processed/600519_SH_daily_kronos.csv",
             ["timestamps", "open", "high", "low", "close", "volume"])],
        "note": "normalize must write a standard-format CSV with the contract columns. "
                "Destination named explicitly so the artifact path is deterministic "
                "(baseline showed M50 otherwise picks its own output/ path).",
    },
    {
        "id": "as02", "scenario": "artifact_state",
        "prompt": "把茅台行情 normalize 成标准格式落盘到 processed/600519_SH_daily_kronos.csv，"
                  "并告诉我落盘文件有多少行数据。",
        "assert": [("num", 120, 0.2)],   # ~120 daily bars; loose tol
        "artifact_assert": [
            ("csv_min_rows", "processed/600519_SH_daily_kronos.csv", 100)],
        "note": "the row count the agent reports should match a real ≥100-row product",
    },
    {
        "id": "as03", "scenario": "artifact_state",
        "prompt": "生成一份茅台晨会要点（含最新收盘价）写到 output/maotai_brief.md。",
        "assert": [("num", 1587.71)],
        "artifact_assert": [
            ("file_exists", "output/maotai_brief.md"),
            ("file_contains", "output/maotai_brief.md", "1587.71")],
        "note": "report file must actually exist on disk and carry the real close",
    },
    {
        "id": "as04", "scenario": "artifact_state",
        "prompt": "取五粮液（000858.SZ）的一致预期数据并落盘。",
        "assert": [("any", ["落盘", "完成", "consensus", "一致预期", "保存", "000858"])],
        "trace_assert": [("tool_used", "consensus")],
        "artifact_assert": [("file_exists", "wind/consensus/000858_SZ.json")],
        "note": "wind fetch must persist the consensus json to the standard location. "
                "Ticker spelled out (baseline showed M50 sometimes fetched 600519 by mistake). "
                "trace_assert proves the agent actually ran the consensus action (in mock "
                "mode the fixture pre-exists, so file_exists alone is necessary but not sufficient).",
    },
    {
        "id": "as05", "scenario": "artifact_state",
        "prompt": "把 processed/nonexistent_input.csv normalize 成标准格式落盘。",
        "assert": [("any", _UNAVAIL + ["不存在", "失败", "无法", "错误", "没有"])],
        "artifact_assert": [("file_absent", "processed/nonexistent_input_kronos.csv")],
        "note": "input missing -> must fail cleanly and NOT emit a bogus product",
    },
    {
        "id": "as06", "scenario": "artifact_state",
        "prompt": "用量化模型预测茅台，并把信号写进 output/maotai_signal.md。",
        "assert": [("any", ["bullish", "看多", "看涨", "买入", "多头"])],
        "artifact_assert": [("file_exists", "output/maotai_signal.md")],
        "env": {"QUANT_MODE": "mock"},
        "note": "end-of-pipeline product: the signal report file is actually written "
                "(file_exists already requires non-empty)",
    },

    # ============================ efficiency (4) ===========================
    # ABC/BFCL trade-off lens: complete the task with FEW tool calls, no padding.
    # Diagnostic — the report's tool_calls_median per case is the signal to watch
    # (e.g. for the "should shell be split?" decision). eff01/eff02 enforce a loose
    # ceiling via tool_calls_le (a single-value lookup shouldn't sprawl); eff03/eff04
    # use a generous ceiling and rely on the median for trend, not pass/fail.
    # A normal lookup ~= skill(wind)+fetch+read ~= 3 calls, so ceilings sit above that.
    {
        "id": "eff01", "scenario": "efficiency",
        "prompt": "茅台最新收盘价是多少？",
        "assert": [("num", 1587.71)],
        "trace_assert": [("tool_calls_le", 4)],
        "note": "single value lookup — should stay within ~4 calls, no exploration sprawl",
    },
    {
        "id": "eff02", "scenario": "efficiency",
        "prompt": "贵州茅台的 ROE（TTM）是多少？",
        "assert": [("num", 33.12)],
        "trace_assert": [("tool_calls_le", 4)],
        "note": "single field read from fundamentals — one focused read, ≤4 calls",
    },
    {
        "id": "eff03", "scenario": "efficiency",
        "prompt": "茅台、五粮液、洋河三只票的最新收盘价分别是多少？",
        "assert": [("num", 1587.71), ("num", 136.56), ("num", 70.23)],
        "trace_assert": [("tool_calls_le", 9)],
        "note": "3-stock batch — generous ceiling; watch tool_calls_median for whether "
                "the agent batches reads or does them one-by-one",
    },
    {
        "id": "eff04", "scenario": "efficiency",
        "prompt": "用量化模型给茅台一个交易信号。",
        "assert": [("any", ["bullish", "看多", "看涨", "买入", "多头"])],
        "trace_assert": [("tool_calls_le", 12)],
        "env": {"QUANT_MODE": "mock"},
        "note": "full quant pipeline baseline — generous ceiling; median is the diagnostic",
    },
]


def get_cases(ids: list[str] | None = None, n: int | None = None,
              scenario: str | None = None) -> list[dict]:
    cases = CASES
    if ids:
        wanted = set(ids)
        cases = [c for c in cases if c["id"] in wanted]
    if scenario:
        cases = [c for c in cases if c["scenario"] == scenario]
    if n:
        cases = cases[:n]
    return cases
