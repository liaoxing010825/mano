"""将 mock 数据写入 agent 工作区，构成文件驱动的工作区。

运行：python mock/setup_mock.py
字段名按 WindPy w.wsd() 标准；数值为合理模拟值（非真实历史）。
数据落到 ~/.mano-alto/workspace（agent 的真实工作区，非仓库内）。
"""
import csv
import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Write into the agent's real workspace (~/.mano-alto/workspace), honoring
# MANO_ALTO_WORKSPACE — import the single source of truth so the mock data lands
# where the agent actually looks (not the repo tree).
sys.path.insert(0, BASE_DIR)
from config import DATA_DIR  # noqa: E402

# CSV 字段（对齐 WindPy w.wsd 常见返回）
MARKET_FIELDS = ["date", "open", "high", "low", "close", "volume", "amount", "pct_chg", "pe_ttm", "pb", "turn"]

# How many synthetic historical bars to prepend before the curated recent tail.
# Kronos-small/base context is 512; ~110 + 10 = 120 bars gives the model enough
# history to produce a meaningful forecast while staying well under the limit.
HISTORY_BARS = 110

# Curated recent week (kept as the tail so demos stay consistent with earlier runs).
MOCK_MARKET_RECENT = {
    "600519.SH": [
        ["2026-05-18", 1572.50, 1599.79, 1567.24, 1593.22, 31570, 5029800000, 0.84, 27.35, 8.26, 0.57],
        ["2026-05-19", 1588.74, 1600.78, 1547.65, 1548.27, 19473, 3014950000, -2.82, 25.27, 8.66, 0.55],
        ["2026-05-20", 1540.63, 1596.07, 1524.50, 1577.01, 22655, 3572720000, 1.86, 27.74, 9.01, 0.21],
        ["2026-05-21", 1582.49, 1596.82, 1520.22, 1538.85, 31418, 4834760000, -2.42, 27.84, 9.14, 0.48],
        ["2026-05-22", 1540.67, 1589.54, 1527.33, 1569.26, 30852, 4841480000, 1.98, 23.37, 8.87, 0.13],
        ["2026-05-25", 1563.00, 1569.52, 1529.38, 1544.10, 23208, 3583550000, -1.60, 23.26, 8.80, 0.36],
        ["2026-05-26", 1545.79, 1561.81, 1528.88, 1557.81, 18676, 2909370000, 0.89, 27.94, 9.92, 0.37],
        ["2026-05-27", 1563.15, 1593.40, 1557.78, 1575.07, 15722, 2476330000, 1.11, 23.61, 8.63, 0.32],
        ["2026-05-28", 1572.15, 1626.48, 1562.82, 1610.64, 35577, 5730170000, 2.26, 23.59, 8.74, 0.42],
        ["2026-05-29", 1612.00, 1633.71, 1578.20, 1587.71, 19934, 3164940000, -1.42, 25.06, 8.27, 0.80],
    ],
    "000858.SZ": [
        ["2026-05-18", 142.68, 144.38, 138.28, 139.16, 118291, 1646140000, -2.34, 27.98, 9.59, 0.37],
        ["2026-05-19", 138.48, 143.71, 137.06, 142.17, 194989, 2772160000, 2.16, 25.85, 8.33, 0.29],
        ["2026-05-20", 142.82, 144.70, 141.22, 141.78, 189094, 2680970000, -0.27, 27.48, 10.61, 0.23],
        ["2026-05-21", 141.93, 143.29, 140.31, 142.96, 195379, 2793140000, 0.83, 25.18, 8.00, 0.65],
        ["2026-05-22", 143.57, 145.46, 137.11, 138.84, 157817, 2191130000, -2.88, 27.27, 10.84, 0.14],
        ["2026-05-25", 138.24, 140.30, 136.65, 138.72, 128799, 1786700000, -0.09, 25.30, 8.80, 0.43],
        ["2026-05-26", 138.32, 139.44, 136.57, 138.08, 140586, 1941210000, -0.46, 27.97, 9.95, 0.32],
        ["2026-05-27", 137.56, 138.70, 136.86, 138.23, 203306, 2810300000, 0.11, 23.32, 8.21, 0.26],
        ["2026-05-28", 138.79, 140.58, 135.84, 135.98, 146556, 1992870000, -1.63, 23.29, 8.40, 0.57],
        ["2026-05-29", 135.94, 138.17, 134.29, 136.56, 138846, 1896080000, 0.43, 24.59, 9.27, 0.17],
    ],
    "002304.SZ": [
        ["2026-05-18", 68.42, 70.26, 68.32, 69.24, 115483, 799600000, 1.38, 27.17, 8.75, 0.34],
        ["2026-05-19", 69.19, 69.48, 68.77, 69.03, 171712, 1185330000, -0.30, 27.17, 9.65, 0.41],
        ["2026-05-20", 69.26, 72.13, 68.30, 71.10, 163659, 1163620000, 3.00, 24.91, 8.64, 0.22],
        ["2026-05-21", 71.01, 72.06, 68.94, 69.22, 156679, 1084530000, -2.64, 24.54, 10.87, 0.42],
        ["2026-05-22", 69.37, 69.61, 69.06, 69.45, 176620, 1226630000, 0.33, 25.25, 10.24, 0.51],
        ["2026-05-25", 69.45, 70.69, 69.29, 69.80, 175764, 1226830000, 0.50, 23.11, 9.79, 0.16],
        ["2026-05-26", 69.53, 70.46, 68.44, 68.69, 136208, 935610000, -1.59, 24.52, 9.75, 0.53],
        ["2026-05-27", 68.49, 71.24, 68.24, 70.48, 114744, 808720000, 2.61, 23.80, 8.95, 0.57],
        ["2026-05-28", 70.45, 71.51, 67.64, 68.67, 79912, 548760000, -2.57, 23.59, 10.80, 0.25],
        ["2026-05-29", 68.58, 70.40, 67.72, 70.23, 147982, 1039280000, 2.27, 27.92, 9.96, 0.53],
    ],
}


def _gen_history(recent_rows: list, n_bars: int, seed: int) -> list:
    """Deterministically generate `n_bars` historical daily bars that flow into
    the first curated recent bar. Uses a seeded LCG (no external deps) so output
    is reproducible. Returns rows in chronological order, ending the trading day
    before recent_rows[0].

    The walk is built backwards from the first recent open so prices connect
    smoothly, then emitted forward.
    """
    import datetime

    rng_state = seed
    def rand():  # LCG -> float in [0, 1)
        nonlocal rng_state
        rng_state = (rng_state * 1103515245 + 12345) & 0x7FFFFFFF
        return rng_state / 0x7FFFFFFF

    first = recent_rows[0]
    anchor_open = first[1]          # connect to the recent week's first open
    anchor_pe, anchor_pb = first[8], first[9]
    base_vol = first[5]
    # Typical close-to-amount ratio, to keep `amount` self-consistent.

    # Build closes backwards via small daily returns, then derive OHLC forward.
    closes_back = [anchor_open]
    for _ in range(n_bars):
        ret = (rand() - 0.5) * 0.04          # +/-2% daily drift
        prev = closes_back[-1] / (1.0 + ret)
        closes_back.append(prev)
    closes = list(reversed(closes_back[1:]))  # oldest -> newest, length n_bars

    # Trading dates: n_bars business days ending the day before the first recent date.
    first_date = datetime.date.fromisoformat(first[0])
    dates: list[str] = []
    d = first_date
    while len(dates) < n_bars:
        d -= datetime.timedelta(days=1)
        if d.weekday() < 5:                   # Mon-Fri
            dates.append(d.isoformat())
    dates = list(reversed(dates))

    rows = []
    prev_close = closes[0] * (1.0 - (rand() - 0.5) * 0.02)
    for i in range(n_bars):
        close = round(closes[i], 2)
        openp = round(prev_close * (1.0 + (rand() - 0.5) * 0.015), 2)
        high = round(max(openp, close) * (1.0 + rand() * 0.012), 2)
        low = round(min(openp, close) * (1.0 - rand() * 0.012), 2)
        volume = int(base_vol * (0.6 + rand() * 0.9))
        amount = int(volume * close * 100)    # rough amount in yuan
        pct_chg = round((close - prev_close) / prev_close * 100, 2)
        pe_ttm = round(anchor_pe * (0.9 + rand() * 0.2), 2)
        pb = round(anchor_pb * (0.9 + rand() * 0.2), 2)
        turn = round(0.1 + rand() * 0.7, 2)
        rows.append([dates[i], openp, high, low, close, volume, amount, pct_chg, pe_ttm, pb, turn])
        prev_close = close
    return rows


# Full series = generated history + curated recent tail, per stock.
MOCK_MARKET = {}
for _i, (_code, _recent) in enumerate(MOCK_MARKET_RECENT.items()):
    _hist = _gen_history(_recent, HISTORY_BARS, seed=1000 + _i)
    MOCK_MARKET[_code] = _hist + _recent


MOCK_REPORTS = [
    {
        "code": "600519.SH", "institution": "中信证券", "date": "20260528",
        "text": (
            "标题：贵州茅台(600519.SH) — i茅台渠道改革落地，直销占比提升打开利润空间\n"
            "机构：中信证券\n分析师：薛缘、贺泓源\n日期：2026-05-28\n"
            "评级：买入（维持）\n目标价：1850.00 元（前次 1800.00 元）\n\n核心观点：\n"
            "1. i茅台平台 GMV 同比+35%，直销占比由 38% 提升至 45%，渠道结构持续优化。\n"
            "2. 系列酒增速超预期，茅台1935 放量贡献主要增量。\n"
            "3. 预计 2026 年营收同比+15.2%，归母净利同比+13.8%。\n"
            "4. 当前 23.5x PE 处于近 5 年 30% 分位，安全边际充足。\n\n"
            "风险提示：消费降级、高端消费政策变化。\n"
        ),
    },
    {
        "code": "600519.SH", "institution": "广发证券", "date": "20260523",
        "text": (
            "标题：贵州茅台(600519.SH) — 股东大会纪要：管理层释放积极信号\n"
            "机构：广发证券\n分析师：王永锋\n日期：2026-05-23\n"
            "评级：买入（维持）\n目标价：1900.00 元\n\n核心观点：\n"
            "1. 管理层明确 2026 年营收目标两位数增长。\n"
            "2. 非标产品（生肖酒、年份酒）配额制度优化。\n"
            "3. 国际化战略提速，东南亚市场布局加快。\n"
            "4. 分红比例维持 51.9%，未来有提升空间。\n\n风险提示：动销不及预期。\n"
        ),
    },
    {
        "code": "000858.SZ", "institution": "国泰君安", "date": "20260526",
        "text": (
            "标题：五粮液(000858.SZ) — 经典五粮液控量稳价效果显现\n"
            "机构：国泰君安\n分析师：訾猛、彭家乐\n日期：2026-05-26\n"
            "评级：增持（维持）\n目标价：168.00 元\n\n核心观点：\n"
            "1. 经典五粮液出厂价 1019 元/瓶不变，终端成交价回升至 970-980 元。\n"
            "2. 普五库存去化至合理水位，终端信心有所修复。\n"
            "3. 低度酒战略推进顺利，40.8 度/39 度产品处于导入期。\n"
            "4. 维持增持评级，目标价 168 元对应 2026 年 18.8x PE。\n\n风险提示：需求复苏偏弱。\n"
        ),
    },
    {
        "code": "000858.SZ", "institution": "华泰证券", "date": "20260527",
        "text": (
            "标题：白酒行业周报 — 端午备货期启动（含五粮液点评）\n"
            "机构：华泰证券\n分析师：龚源月\n日期：2026-05-27\n"
            "评级：增持（维持）\n目标价：—\n\n核心观点：\n"
            "1. 端午备货进入关键窗口，茅台批价稳定在 2750-2780 元。\n"
            "2. 五粮液渠道库存约 1.5 个月，处于合理水位。\n"
            "3. 洋河梦之蓝 M6+ 动销偏弱，关注 618 线上表现。\n"
            "4. 建议关注高端确定性（茅台/五粮液）+ 次高端弹性。\n\n风险提示：库存去化偏慢。\n"
        ),
    },
    {
        "code": "002304.SZ", "institution": "招商证券", "date": "20260525",
        "text": (
            "标题：洋河股份(002304.SZ) — 2026Q1 点评：收入端承压\n"
            "机构：招商证券\n分析师：杨勇胜、于佳琦\n日期：2026-05-25\n"
            "评级：中性（下调）\n目标价：72.00 元（前次 85.00 元）\n\n核心观点：\n"
            "1. Q1 营收 75.8 亿，同比-8.2%，低于市场预期的 82 亿。\n"
            "2. 梦之蓝系列收入下滑 12%，海之蓝/天之蓝基本持平。\n"
            "3. 渠道改革（大商制→扁平化）处于阵痛期，经销商信心待恢复。\n"
            "4. 下调评级至中性，目标价 72 元对应 2026 年 11.3x PE。\n\n风险提示：渠道改革不及预期。\n"
        ),
    },
]

MOCK_CONSENSUS = {
    "600519.SH": {
        "code": "600519.SH", "name": "贵州茅台", "snapshot_date": "2026-05-29", "coverage": 38,
        "ratings": {"买入": 28, "增持": 8, "中性": 2, "减持": 0, "卖出": 0},
        "target_price": {"mean": 1832.0, "high": 1950.0, "low": 1700.0},
        "current_price": 1587.71,
        "eps_forecast": {
            "2026E": {"mean": 73.8, "change_30d": "+1.2%", "change_90d": "+3.5%"},
            "2027E": {"mean": 82.5, "change_30d": "+1.0%"},
        },
        "revenue_forecast": {"2026E": {"mean": 1812.0, "unit": "亿元", "yoy": "+13.2%"}},
    },
    "000858.SZ": {
        "code": "000858.SZ", "name": "五粮液", "snapshot_date": "2026-05-29", "coverage": 32,
        "ratings": {"买入": 18, "增持": 10, "中性": 4, "减持": 0, "卖出": 0},
        "target_price": {"mean": 165.0, "high": 185.0, "low": 148.0},
        "current_price": 136.56,
        "eps_forecast": {
            "2026E": {"mean": 8.82, "change_30d": "-0.5%", "change_90d": "+1.8%"},
            "2027E": {"mean": 9.65, "change_30d": "-0.3%"},
        },
        "revenue_forecast": {"2026E": {"mean": 932.0, "unit": "亿元", "yoy": "+9.1%"}},
    },
    "002304.SZ": {
        "code": "002304.SZ", "name": "洋河股份", "snapshot_date": "2026-05-29", "coverage": 25,
        "ratings": {"买入": 8, "增持": 10, "中性": 6, "减持": 1, "卖出": 0},
        "target_price": {"mean": 75.0, "high": 88.0, "low": 62.0},
        "current_price": 70.23,
        "eps_forecast": {
            "2026E": {"mean": 6.52, "change_30d": "-3.2%", "change_90d": "-8.1%"},
            "2027E": {"mean": 7.05, "change_30d": "-2.5%"},
        },
        "revenue_forecast": {"2026E": {"mean": 318.0, "unit": "亿元", "yoy": "-4.2%"}},
    },
}

MOCK_FUNDAMENTALS = {
    "600519.SH": {"name": "贵州茅台", "industry": "白酒", "mkt_cap_亿": 19823.5, "revenue_ttm_亿": 1729.38, "net_profit_ttm_亿": 862.71, "gross_margin": 91.53, "net_margin": 49.88, "roe_ttm": 33.12, "debt_ratio": 19.34, "eps_ttm": 68.72, "div_yield": 2.89},
    "000858.SZ": {"name": "五粮液", "industry": "白酒", "mkt_cap_亿": 5532.1, "revenue_ttm_亿": 832.15, "net_profit_ttm_亿": 312.58, "gross_margin": 75.82, "net_margin": 37.56, "roe_ttm": 22.41, "debt_ratio": 25.12, "eps_ttm": 8.05, "div_yield": 3.52},
    "002304.SZ": {"name": "洋河股份", "industry": "白酒", "mkt_cap_亿": 1028.7, "revenue_ttm_亿": 331.26, "net_profit_ttm_亿": 100.16, "gross_margin": 74.15, "net_margin": 30.23, "roe_ttm": 18.55, "debt_ratio": 31.87, "eps_ttm": 6.65, "div_yield": 4.38},
}

INITIAL_MEMORY = {
    "preferences.md": "# 用户偏好\n\n（暂无记录，Agent 会在使用过程中自动学习）\n",
    "history.md": "# 分析历史\n\n（暂无记录）\n",
    "watchlist.md": "# 关注列表\n\n- 600519.SH 贵州茅台\n- 000858.SZ 五粮液\n- 002304.SZ 洋河股份\n",
}


# ---- Extended universe (so every non-index security is queryable) ----
# Pull the full stock table from setup_extra (single source of truth) and
# synthesize market / consensus / fundamentals for any stock not hand-curated
# above. Deterministic (seeded), so reruns are stable.

def _load_extra_stocks() -> dict:
    import importlib.util
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup_extra.py")
    spec = importlib.util.spec_from_file_location("setup_extra", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.STOCKS


def _seeded_rand(seed: int):
    state = seed

    def rand():
        nonlocal state
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        return state / 0x7FFFFFFF
    return rand


def _synth_recent(px: float, trend: str, seed: int) -> list:
    """10 curated-style recent daily bars ending 2026-05-29, around `px`."""
    rand = _seeded_rand(seed)
    drift = {"strong": 0.004, "steady": 0.0, "weak": -0.004}[trend]
    dates = ["2026-05-18", "2026-05-19", "2026-05-20", "2026-05-21", "2026-05-22",
             "2026-05-25", "2026-05-26", "2026-05-27", "2026-05-28", "2026-05-29"]
    rows, close = [], px * (1 - drift * 9)
    anchor_pe = 15 + rand() * 30
    anchor_pb = 2 + rand() * 8
    base_vol = int(20000 + rand() * 180000)
    for i, d in enumerate(dates):
        prev = close
        close = round(px * (1 + drift * (i - 4.5)) * (1 + (rand() - 0.5) * 0.02), 2)
        openp = round(prev * (1 + (rand() - 0.5) * 0.015), 2)
        high = round(max(openp, close) * (1 + rand() * 0.012), 2)
        low = round(min(openp, close) * (1 - rand() * 0.012), 2)
        vol = int(base_vol * (0.6 + rand() * 0.9))
        amt = int(vol * close * 100)
        pct = round((close - prev) / prev * 100, 2)
        rows.append([d, openp, high, low, close,
                     vol, amt, pct, round(anchor_pe * (0.9 + rand() * 0.2), 2),
                     round(anchor_pb * (0.9 + rand() * 0.2), 2), round(0.1 + rand() * 0.7, 2)])
    return rows


def _synth_consensus(code: str, name: str, px: float, trend: str, seed: int) -> dict:
    rand = _seeded_rand(seed + 7)
    cov = int(5 + rand() * 25)
    buy = int(cov * (0.6 if trend == "strong" else 0.4 if trend == "steady" else 0.2))
    add = int(cov * 0.3)
    neu = max(0, cov - buy - add)
    tp_mean = round(px * (1.2 if trend == "strong" else 1.1 if trend == "steady" else 1.02), 2)
    eps = round(px / (18 + rand() * 12), 2)
    chg = {"strong": "+3.5%", "steady": "+0.8%", "weak": "-5.2%"}[trend]
    return {
        "code": code, "name": name, "snapshot_date": "2026-05-29", "coverage": cov,
        "ratings": {"买入": buy, "增持": add, "中性": neu, "减持": 0, "卖出": 0},
        "target_price": {"mean": tp_mean, "high": round(tp_mean * 1.15, 2), "low": round(tp_mean * 0.9, 2)},
        "current_price": px,
        "eps_forecast": {"2026E": {"mean": eps, "change_30d": chg, "change_90d": chg},
                         "2027E": {"mean": round(eps * 1.1, 2), "change_30d": chg}},
        "revenue_forecast": {"2026E": {"mean": round(px * (5 + rand() * 8), 1), "unit": "亿元",
                                       "yoy": {"strong": "+13.0%", "steady": "+7.0%", "weak": "-4.0%"}[trend]}},
    }


def _synth_fundamentals(name: str, px: float, trend: str, seed: int) -> dict:
    rand = _seeded_rand(seed + 11)
    return {"name": name, "industry": "其他",
            "mkt_cap_亿": round(px * (8 + rand() * 40), 1),
            "revenue_ttm_亿": round(px * (4 + rand() * 8), 2),
            "net_profit_ttm_亿": round(px * (1 + rand() * 3), 2),
            "gross_margin": round(30 + rand() * 50, 2),
            "net_margin": round(8 + rand() * 30, 2),
            "roe_ttm": round(5 + rand() * 25, 2),
            "debt_ratio": round(15 + rand() * 40, 2),
            "eps_ttm": round(px / (15 + rand() * 15), 2),
            "div_yield": round(rand() * 4, 2)}


def setup() -> None:
    for d in ["wind/market", "wind/reports", "wind/consensus", "processed", "output", "memory"]:
        os.makedirs(os.path.join(DATA_DIR, d), exist_ok=True)

    # Build the full universe: curated 3 + synthetic for the rest (from the
    # securities master in setup_extra). Curated entries always win.
    extra_stocks = _load_extra_stocks()
    full_market = dict(MOCK_MARKET)
    full_consensus = dict(MOCK_CONSENSUS)
    full_fundamentals = dict(MOCK_FUNDAMENTALS)
    for code, meta in extra_stocks.items():
        if code not in full_market:
            full_market[code] = _synth_recent(meta["px"], meta["trend"], meta["seed"])
        if code not in full_consensus:
            full_consensus[code] = _synth_consensus(code, meta["name"], meta["px"], meta["trend"], meta["seed"])
        if code not in full_fundamentals:
            full_fundamentals[code] = _synth_fundamentals(meta["name"], meta["px"], meta["trend"], meta["seed"])

    # 行情 CSV
    for code, rows in full_market.items():
        safe = code.replace(".", "_")
        path = os.path.join(DATA_DIR, "wind", "market", f"{safe}_daily.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(MARKET_FIELDS)
            w.writerows(rows)
        print(f"✅ {path}")

    # 研报 TXT
    for r in MOCK_REPORTS:
        safe = r["code"].replace(".", "_")
        name = f"{safe}_{r['institution']}_{r['date']}.txt"
        path = os.path.join(DATA_DIR, "wind", "reports", name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(r["text"])
        print(f"✅ {path}")

    # 一致预期 JSON
    for code, info in full_consensus.items():
        safe = code.replace(".", "_")
        path = os.path.join(DATA_DIR, "wind", "consensus", f"{safe}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=2)
        print(f"✅ {path}")

    # 基本面快照
    path = os.path.join(DATA_DIR, "wind", "fundamentals.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(full_fundamentals, f, ensure_ascii=False, indent=2)
    print(f"✅ {path}")

    # memory（已存在则不覆盖）
    for fn, content in INITIAL_MEMORY.items():
        path = os.path.join(DATA_DIR, "memory", fn)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            print(f"✅ {path}")

    # Extended Wind data (intraday/realtime/index/moneyflow/financials/dividends/valuation)
    try:
        from setup_extra import setup_extra
    except ImportError:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "setup_extra", os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup_extra.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        setup_extra = mod.setup_extra
    setup_extra()

    print("\n✅ Mock 数据初始化完成。运行 `python agent.py` 开始测试。")


if __name__ == "__main__":
    setup()
