"""Extended Wind mock data — richer actions for the wind skill.

Generates mock files for the data types a financial researcher uses day to day,
beyond the base market/reports/consensus. Called by mock/setup_mock.py.

Narrative kept consistent with the rest of the mock set:
  600519.SH 贵州茅台 — strong (high ROE, rising)
  000858.SZ 五粮液   — steady
  002304.SZ 洋河股份 — weak (revenue/EPS declining)

Deterministic (seeded LCG, no external deps) so output is reproducible.
"""
import csv
import datetime
import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Workspace single source of truth (~/.mano-alto/workspace, honors MANO_ALTO_WORKSPACE).
sys.path.insert(0, BASE_DIR)
from config import DATA_DIR  # noqa: E402
WIND_DIR = os.path.join(DATA_DIR, "wind")

STOCKS = {
    # Curated demo baijiu (hand-tuned narrative: strong / steady / weak).
    "600519.SH": {"name": "贵州茅台", "px": 1587.71, "trend": "strong", "seed": 1001},
    "000858.SZ": {"name": "五粮液", "px": 136.56, "trend": "steady", "seed": 2002},
    "002304.SZ": {"name": "洋河股份", "px": 70.23, "trend": "weak", "seed": 3003},
    # Extended coverage so every non-index security in the master list is
    # queryable (synthetic but deterministic; no hand-authored narrative).
    "000596.SZ": {"name": "古井贡酒", "px": 215.40, "trend": "steady", "seed": 4004},
    "600809.SH": {"name": "山西汾酒", "px": 198.75, "trend": "strong", "seed": 5005},
    "000568.SZ": {"name": "泸州老窖", "px": 142.30, "trend": "steady", "seed": 6006},
    "600573.SH": {"name": "惠泉啤酒", "px": 12.85, "trend": "weak", "seed": 7007},
    "600600.SH": {"name": "青岛啤酒", "px": 78.20, "trend": "steady", "seed": 8008},
    "002507.SZ": {"name": "涪陵榨菜", "px": 14.60, "trend": "weak", "seed": 9009},
    "600872.SH": {"name": "中炬高新", "px": 22.45, "trend": "steady", "seed": 10010},
    "603288.SH": {"name": "海天味业", "px": 41.30, "trend": "strong", "seed": 11011},
    "603168.SH": {"name": "莎普爱思", "px": 8.95, "trend": "weak", "seed": 12012},
    "600267.SH": {"name": "海正药业", "px": 11.20, "trend": "steady", "seed": 13013},
    "001308.SZ": {"name": "康冠科技", "px": 28.70, "trend": "strong", "seed": 14014},
    "300779.SZ": {"name": "惠城环保", "px": 19.85, "trend": "weak", "seed": 15015},
}


def _rng(seed: int):
    state = seed

    def rand():
        nonlocal state
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        return state / 0x7FFFFFFF
    return rand


def _ensure_dirs():
    for d in ["intraday", "realtime", "index", "moneyflow",
              "financials", "dividends", "valuation"]:
        os.makedirs(os.path.join(WIND_DIR, d), exist_ok=True)


# ===================== 1. intraday 5-min bars (wsi) =====================

def _gen_intraday():
    """5-min K-line for the latest trading day, 09:30-15:00 (48 bars)."""
    for code, info in STOCKS.items():
        safe = code.replace(".", "_")
        rand = _rng(info['seed'])
        base = info["px"] * 0.992  # open a touch below last close
        rows = []
        t = datetime.datetime(2026, 5, 29, 9, 30)
        price = base
        for i in range(48):
            # skip the 11:30-13:00 lunch break
            if t.hour == 11 and t.minute > 30:
                t = datetime.datetime(2026, 5, 29, 13, 0)
            drift = (rand() - 0.5) * 0.004
            openp = round(price, 2)
            price = price * (1 + drift)
            close = round(price, 2)
            high = round(max(openp, close) * (1 + rand() * 0.002), 2)
            low = round(min(openp, close) * (1 - rand() * 0.002), 2)
            vol = int(2000 + rand() * 8000)
            rows.append([t.strftime("%Y-%m-%d %H:%M:%S"), openp, high, low, close, vol])
            t += datetime.timedelta(minutes=5)
        path = os.path.join(WIND_DIR, "intraday", f"{safe}_5min.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["time", "open", "high", "low", "close", "volume"])
            w.writerows(rows)
        print(f"OK {path}")


# ===================== 2. realtime snapshot (wsq) =====================

def _gen_realtime():
    """A single real-time quote snapshot for all stocks (one file)."""
    snap = {"snapshot_time": "2026-05-29 14:57:03", "data": {}}
    for code, info in STOCKS.items():
        rand = _rng(info['seed'] + 7)
        last = info["px"]
        prev = round(last / (1 + (rand() - 0.5) * 0.03), 2)
        chg = round(last - prev, 2)
        snap["data"][code] = {
            "name": info["name"],
            "rt_last": last,
            "rt_pre_close": prev,
            "rt_chg": chg,
            "rt_pct_chg": round(chg / prev * 100, 2),
            "rt_open": round(prev * (1 + (rand() - 0.5) * 0.01), 2),
            "rt_high": round(last * (1 + rand() * 0.012), 2),
            "rt_low": round(prev * (1 - rand() * 0.012), 2),
            "rt_vol_手": int(150000 + rand() * 100000),
            "rt_amt_万元": round((200000 + rand() * 150000), 2),
            "rt_bid1": round(last - 0.1, 2),
            "rt_ask1": round(last + 0.1, 2),
        }
    path = os.path.join(WIND_DIR, "realtime", "snapshot.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
    print(f"OK {path}")


# ===================== 3. index daily (wsd on index codes) =====================

INDEX = {
    "399997.SZ": {"name": "中证白酒指数", "base": 18500},
    "000001.SH": {"name": "上证指数", "base": 3380},
}


def _gen_index():
    for code, info in INDEX.items():
        safe = code.replace(".", "_")
        rand = _rng(info["base"])
        rows = []
        d = datetime.date(2026, 5, 29)
        dates = []
        while len(dates) < 20:
            if d.weekday() < 5:
                dates.append(d)
            d -= datetime.timedelta(days=1)
        dates = list(reversed(dates))
        price = info["base"] * 0.97
        for dt in dates:
            ret = (rand() - 0.5) * 0.02
            openp = round(price, 2)
            price = price * (1 + ret)
            close = round(price, 2)
            high = round(max(openp, close) * (1 + rand() * 0.008), 2)
            low = round(min(openp, close) * (1 - rand() * 0.008), 2)
            pct = round(ret * 100, 2)
            amt = round(2_000_000 + rand() * 1_500_000, 2)
            rows.append([dt.isoformat(), openp, high, low, close, pct, amt])
        path = os.path.join(WIND_DIR, "index", f"{safe}_daily.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["date", "open", "high", "low", "close", "pct_chg", "amt_万元"])
            w.writerows(rows)
        print(f"OK {path}")


# ===================== 4. money flow (wsd mfd_ fields) =====================

def _gen_moneyflow():
    """10 trading days of main-force and northbound net inflow (万元)."""
    trend_bias = {"strong": 1.0, "steady": 0.0, "weak": -1.0}
    for code, info in STOCKS.items():
        safe = code.replace(".", "_")
        rand = _rng(info['seed'] + 13)
        bias = trend_bias[info["trend"]]
        d = datetime.date(2026, 5, 29)
        dates = []
        while len(dates) < 10:
            if d.weekday() < 5:
                dates.append(d)
            d -= datetime.timedelta(days=1)
        dates = list(reversed(dates))
        out = {"code": code, "name": info["name"], "unit": "万元", "data": []}
        for dt in dates:
            main = round((rand() - 0.5 + bias * 0.3) * 8000, 2)
            north = round((rand() - 0.5 + bias * 0.25) * 5000, 2)
            out["data"].append({
                "date": dt.isoformat(),
                "main_net_inflow": main,        # 主力净流入
                "north_net_inflow": north,      # 北向资金净流入
                "large_order_net": round(main * 0.6, 2),
            })
        path = os.path.join(WIND_DIR, "moneyflow", f"{safe}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(f"OK {path}")


# ===================== 5. financials (quarterly time series, wss/wsd) =====================

# Last 8 quarters of revenue / net profit / margins. Yanghe declines.
FINANCIALS = {
    "600519.SH": {  # strong, steady double-digit growth
        "revenue_亿": [378.4, 442.0, 412.5, 496.2, 421.6, 489.3, 458.1, 552.8],
        "net_profit_亿": [187.0, 220.5, 205.2, 247.6, 210.3, 244.0, 228.5, 276.1],
        "gross_margin": [91.3, 91.6, 91.4, 91.8, 91.5, 91.9, 91.7, 92.0],
        "yoy_rev": [None, None, None, None, 11.4, 10.7, 11.1, 11.4],
    },
    "000858.SZ": {  # steady, single-digit growth
        "revenue_亿": [210.5, 175.2, 168.0, 198.4, 224.1, 188.0, 178.5, 210.2],
        "net_profit_亿": [80.1, 62.4, 58.9, 70.2, 85.6, 68.0, 63.5, 75.3],
        "gross_margin": [75.6, 75.9, 75.4, 76.1, 75.8, 76.2, 75.5, 76.0],
        "yoy_rev": [None, None, None, None, 6.5, 7.3, 6.3, 5.9],
    },
    "002304.SZ": {  # weak, revenue declining
        "revenue_亿": [112.5, 78.2, 75.8, 88.1, 105.3, 70.4, 69.6, 80.2],
        "net_profit_亿": [42.1, 28.5, 26.0, 30.2, 38.6, 24.1, 22.8, 26.5],
        "gross_margin": [74.5, 74.1, 73.8, 74.0, 73.5, 73.2, 72.9, 73.0],
        "yoy_rev": [None, None, None, None, -6.4, -9.9, -8.2, -9.0],
    },
}
QUARTERS = ["2024Q1", "2024Q2", "2024Q3", "2024Q4",
            "2025Q1", "2025Q2", "2025Q3", "2025Q4"]


def _synth_financials(code: str) -> dict:
    """Deterministic synthetic quarterly financials for stocks lacking a curated
    entry. Scale is anchored to the stock's price so figures look plausible."""
    info = STOCKS[code]
    rand = _rng(info["seed"] + 41)
    trend_yoy = {"strong": 12.0, "steady": 6.0, "weak": -6.0}[info["trend"]]
    base_rev = max(20.0, info["px"] * (0.6 + rand()))   # 亿元, rough anchor
    margin = 30.0 + rand() * 50.0                         # gross margin band
    rev, prof, gm, yoy = [], [], [], []
    for i, _q in enumerate(QUARTERS):
        seasonal = 1.0 + (0.15 if i % 4 == 3 else (-0.1 if i % 4 == 2 else 0.0))
        growth = (1.0 + trend_yoy / 100.0) ** (i / 4.0)
        r = round(base_rev * seasonal * growth * (0.95 + rand() * 0.1), 1)
        rev.append(r)
        prof.append(round(r * (0.10 + rand() * 0.30), 1))
        gm.append(round(margin + (rand() - 0.5) * 2, 1))
        yoy.append(None if i < 4 else round(trend_yoy + (rand() - 0.5) * 3, 1))
    return {"revenue_亿": rev, "net_profit_亿": prof, "gross_margin": gm, "yoy_rev": yoy}


def _gen_financials():
    for code in STOCKS:
        fin = FINANCIALS.get(code) or _synth_financials(code)
        safe = code.replace(".", "_")
        path = os.path.join(WIND_DIR, "financials", f"{safe}_quarterly.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["quarter", "revenue_亿", "net_profit_亿", "gross_margin", "yoy_revenue_%"])
            for i, q in enumerate(QUARTERS):
                w.writerow([q, fin["revenue_亿"][i], fin["net_profit_亿"][i],
                            fin["gross_margin"][i],
                            "" if fin["yoy_rev"][i] is None else fin["yoy_rev"][i]])
        print(f"OK {path}")


# ===================== 6. dividends (wsd dividend history) =====================

DIVIDENDS = {
    "600519.SH": [
        {"year": "2022", "scheme": "10派259.11元", "dps": 25.911, "payout_ratio": 51.9, "ex_date": "2023-06-30", "div_yield": 1.6},
        {"year": "2023", "scheme": "10派308.76元", "dps": 30.876, "payout_ratio": 51.9, "ex_date": "2024-06-21", "div_yield": 1.9},
        {"year": "2024", "scheme": "10派347.71元", "dps": 34.771, "payout_ratio": 52.0, "ex_date": "2025-06-20", "div_yield": 2.2},
    ],
    "000858.SZ": [
        {"year": "2022", "scheme": "10派37.71元", "dps": 3.771, "payout_ratio": 55.0, "ex_date": "2023-06-15", "div_yield": 2.8},
        {"year": "2023", "scheme": "10派46.74元", "dps": 4.674, "payout_ratio": 60.0, "ex_date": "2024-06-18", "div_yield": 3.2},
        {"year": "2024", "scheme": "10派50.10元", "dps": 5.010, "payout_ratio": 60.0, "ex_date": "2025-06-19", "div_yield": 3.5},
    ],
    "002304.SZ": [
        {"year": "2022", "scheme": "10派30.40元", "dps": 3.040, "payout_ratio": 70.0, "ex_date": "2023-06-29", "div_yield": 3.8},
        {"year": "2023", "scheme": "10派46.60元", "dps": 4.660, "payout_ratio": 70.0, "ex_date": "2024-06-27", "div_yield": 4.2},
        {"year": "2024", "scheme": "10派33.40元", "dps": 3.340, "payout_ratio": 70.0, "ex_date": "2025-06-26", "div_yield": 4.4},
    ],
}


def _synth_dividends(code: str) -> list:
    """Three years of synthetic dividend history for non-curated stocks."""
    info = STOCKS[code]
    rand = _rng(info["seed"] + 67)
    payout = 30.0 + rand() * 40.0
    base_dps = round(info["px"] * (0.01 + rand() * 0.02), 3)
    hist = []
    for yr, ex in (("2022", "2023-06-30"), ("2023", "2024-06-28"), ("2024", "2025-06-27")):
        dps = round(base_dps * (1.0 + rand() * 0.15), 3)
        hist.append({"year": yr, "scheme": f"10派{dps*10:.2f}元", "dps": dps,
                     "payout_ratio": round(payout, 1), "ex_date": ex,
                     "div_yield": round(dps / info["px"] * 100, 1)})
    return hist


def _gen_dividends():
    for code in STOCKS:
        hist = DIVIDENDS.get(code) or _synth_dividends(code)
        safe = code.replace(".", "_")
        path = os.path.join(WIND_DIR, "dividends", f"{safe}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"code": code, "name": STOCKS[code]["name"], "history": hist},
                      f, ensure_ascii=False, indent=2)
        print(f"OK {path}")


# ===================== 7. valuation (PE/PB history + percentile) =====================

VALUATION = {
    "600519.SH": {"pe_ttm": 25.1, "pe_pctl_5y": 28.5, "pb": 8.3, "pb_pctl_5y": 22.0,
                  "pe_5y_low": 18.9, "pe_5y_high": 47.2, "ps_ttm": 11.5, "dv_ratio": 2.2},
    "000858.SZ": {"pe_ttm": 24.6, "pe_pctl_5y": 18.3, "pb": 9.3, "pb_pctl_5y": 25.0,
                  "pe_5y_low": 17.2, "pe_5y_high": 58.1, "ps_ttm": 6.6, "dv_ratio": 3.5},
    "002304.SZ": {"pe_ttm": 10.8, "pe_pctl_5y": 4.2, "pb": 1.6, "pb_pctl_5y": 3.5,
                  "pe_5y_low": 9.8, "pe_5y_high": 36.4, "ps_ttm": 3.1, "dv_ratio": 4.4},
}


def _synth_valuation(code: str) -> dict:
    """Synthetic PE/PB valuation snapshot for non-curated stocks."""
    info = STOCKS[code]
    rand = _rng(info["seed"] + 83)
    pe = round(12.0 + rand() * 40.0, 1)
    pb = round(1.2 + rand() * 8.0, 1)
    return {"pe_ttm": pe, "pe_pctl_5y": round(rand() * 100, 1),
            "pb": pb, "pb_pctl_5y": round(rand() * 100, 1),
            "pe_5y_low": round(pe * (0.5 + rand() * 0.2), 1),
            "pe_5y_high": round(pe * (1.5 + rand()), 1),
            "ps_ttm": round(1.0 + rand() * 10, 1),
            "dv_ratio": round(rand() * 4, 1)}


def _gen_valuation():
    for code in STOCKS:
        val = VALUATION.get(code) or _synth_valuation(code)
        safe = code.replace(".", "_")
        out = {"code": code, "name": STOCKS[code]["name"],
               "snapshot_date": "2026-05-29", **val,
               "_note": "pe_pctl_5y / pb_pctl_5y 为近5年历史分位数(%)，越低越便宜"}
        path = os.path.join(WIND_DIR, "valuation", f"{safe}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(f"OK {path}")


# ===================== 8. securities master (name <-> code) =====================

# A name<->code lookup table so the agent never has to guess codes (LLMs get
# obscure tickers wrong). Codes verified against public sources. Phase 2 would
# generate this from w.wset("sectorconstituent", field=wind_code,sec_name).
SECURITIES = [
    # demo baijiu
    ("600519.SH", "贵州茅台", "白酒"),
    ("000858.SZ", "五粮液", "白酒"),
    ("002304.SZ", "洋河股份", "白酒"),
    # other consumer / assorted (including obscure names LLMs misremember)
    ("000596.SZ", "古井贡酒", "白酒"),
    ("600809.SH", "山西汾酒", "白酒"),
    ("000568.SZ", "泸州老窖", "白酒"),
    ("600573.SH", "惠泉啤酒", "啤酒"),
    ("600600.SH", "青岛啤酒", "啤酒"),
    ("002507.SZ", "涪陵榨菜", "调味品"),
    ("600872.SH", "中炬高新", "调味品"),
    ("603288.SH", "海天味业", "调味品"),
    ("603168.SH", "莎普爱思", "医药"),
    ("600267.SH", "海正药业", "医药"),
    ("001308.SZ", "康冠科技", "电子"),
    ("300779.SZ", "惠城环保", "环保"),
    ("399997.SZ", "中证白酒指数", "指数"),
    ("000001.SH", "上证指数", "指数"),
]


def _gen_securities():
    path = os.path.join(WIND_DIR, "securities.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["code", "name", "industry"])
        w.writerows(SECURITIES)
    print(f"OK {path}")


def setup_extra():
    _ensure_dirs()
    _gen_intraday()
    _gen_realtime()
    _gen_index()
    _gen_moneyflow()
    _gen_financials()
    _gen_dividends()
    _gen_valuation()
    _gen_securities()
    print("Extended Wind mock data ready.")


if __name__ == "__main__":
    setup_extra()
