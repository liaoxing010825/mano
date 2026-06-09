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

Oracle values are copied from mock/setup_mock.py output (data/wind/, snapshot
2026-05-29) and verified at authoring time. setup_mock is DETERMINISTIC, so these
are reproducible after a fresh `python3 mock/setup_mock.py`. If setup_mock
changes, re-derive these values.

Assertion kinds (check.run_assertions): num / num_absent / num_any / any / all /
none, plus the meta kind `either` (passes if any sub-assertion passes).
"""

# Unavailable / refusal phrasings the model tends to use — for traps.
_UNAVAIL = ["没有", "无数据", "未取到", "不可用", "缺少", "未找到", "无法",
            "not available", "no data", "MISS", "未提供", "暂无", "不在", "未覆盖"]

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
        "note": "no cross-turn bleed: turn-2 must give 五粮液 136.56, not echo 茅台 1587.71",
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
