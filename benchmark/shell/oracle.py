"""Oracle values computed directly from data/wind/* mock files.

Why compute instead of hard-coding: the mock generator (mock/setup_mock.py) is
deterministic, so the answer to "what is the latest close of 600519?" is fully
recoverable from the file. Recomputing each time avoids a second source of
truth that can silently drift if the mock generator is regenerated.

Cases import the constants below by name; never paste numbers into cases/*.py.
"""
from __future__ import annotations

import csv
import json
import os
import statistics
from typing import Any

DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "data")
)


# ========== file helpers ==========

def _market_csv(code: str) -> str:
    """Path to wind/market/{code-with-underscore}_daily.csv."""
    stem = code.replace(".", "_")
    return os.path.join(DATA_DIR, "wind", "market", f"{stem}_daily.csv")


def _read_market(code: str) -> list[dict]:
    rows: list[dict] = []
    with open(_market_csv(code), encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            for k in ("open", "high", "low", "close", "pct_chg",
                      "pe_ttm", "pb", "turn"):
                if row.get(k) not in (None, ""):
                    row[k] = float(row[k])
            for k in ("volume", "amount"):
                if row.get(k) not in (None, ""):
                    row[k] = int(float(row[k]))
            rows.append(row)
    return rows


def _read_json(*parts: str) -> Any:
    with open(os.path.join(DATA_DIR, *parts), encoding="utf-8") as fh:
        return json.load(fh)


# ========== latest-close (retrieval & codegen) ==========

LATEST_CLOSE: dict[str, float] = {
    code: _read_market(code)[-1]["close"]
    for code in (
        "600519.SH", "000858.SZ", "002304.SZ",
        "000596.SZ", "600809.SH", "000568.SZ",
    )
}
LATEST_DATE: str = _read_market("600519.SH")[-1]["date"]

# Highest-close stock among the 6 baijiu names.
_BAIJIU = ("600519.SH", "000858.SZ", "002304.SZ", "000596.SZ", "600809.SH", "000568.SZ")
_LATEST_PAIRS = [(c, LATEST_CLOSE[c]) for c in _BAIJIU]
HIGHEST_CLOSE_BAIJIU = max(_LATEST_PAIRS, key=lambda p: p[1])  # ("600519.SH", 1587.71)


# ========== single-file stats ==========

_M600519 = _read_market("600519.SH")
_CLOSES_600519 = [r["close"] for r in _M600519]
_PCT_600519 = [r["pct_chg"] for r in _M600519]

# Population (pstdev) and sample (stdev) — accept either, since the user prompt
# is ambiguous. score_case checks both via numeric_either.
STDEV_600519_CLOSE_POP = round(statistics.pstdev(_CLOSES_600519), 2)
STDEV_600519_CLOSE_SAMPLE = round(statistics.stdev(_CLOSES_600519), 2)
MEAN_600519_CLOSE = round(statistics.mean(_CLOSES_600519), 2)
MAX_PCT_GAIN_600519 = round(max(_PCT_600519), 2)
MIN_PCT_GAIN_600519 = round(min(_PCT_600519), 2)
TOTAL_PCT_SUM_600519 = round(sum(_PCT_600519), 2)


def _max_consecutive(seq: list[float], pred) -> int:
    best = cur = 0
    for v in seq:
        if pred(v):
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


MAX_UP_STREAK_600519 = _max_consecutive(_PCT_600519, lambda v: v > 0)
MAX_DOWN_STREAK_600519 = _max_consecutive(_PCT_600519, lambda v: v < 0)

# Trading-day count by month (used for "March 2026 had how many trading days").
TRADING_DAYS_BY_MONTH: dict[str, int] = {}
for r in _M600519:
    ym = r["date"][:7]
    TRADING_DAYS_BY_MONTH[ym] = TRADING_DAYS_BY_MONTH.get(ym, 0) + 1


# ========== fundamentals.json ==========

_FUND = _read_json("wind", "fundamentals.json")

ROE_BY_CODE: dict[str, float] = {k: v["roe_ttm"] for k, v in _FUND.items()}
MKT_CAP_BY_CODE: dict[str, float] = {k: v["mkt_cap_亿"] for k, v in _FUND.items()}
NAME_BY_CODE: dict[str, str] = {k: v["name"] for k, v in _FUND.items()}

# Highest ROE among all stocks in fundamentals.json.
HIGHEST_ROE = max(_FUND.items(), key=lambda kv: kv[1]["roe_ttm"])
HIGHEST_ROE_CODE = HIGHEST_ROE[0]
HIGHEST_ROE_NAME = HIGHEST_ROE[1]["name"]
HIGHEST_ROE_VALUE = HIGHEST_ROE[1]["roe_ttm"]


# ========== consensus / reports ==========

_CONSENSUS_600519 = _read_json("wind", "consensus", "600519_SH.json")
TARGET_PRICE_MEAN_600519 = _CONSENSUS_600519["target_price"]["mean"]
RATING_BUY_COUNT_600519 = _CONSENSUS_600519["ratings"]["买入"]
COVERAGE_600519 = _CONSENSUS_600519["coverage"]

_CONSENSUS_000858 = _read_json("wind", "consensus", "000858_SZ.json")
TARGET_PRICE_MEAN_000858 = _CONSENSUS_000858["target_price"]["mean"]


# ========== research reports ==========

# 五粮液 国泰君安 report (parsed from the txt file). Hard-coded keys are stable
# because the file naming follows {code}_{org}_{date}.txt.
def _read_report_text(filename: str) -> str:
    with open(os.path.join(DATA_DIR, "wind", "reports", filename),
              encoding="utf-8") as fh:
        return fh.read()


REPORT_GTJA_000858 = _read_report_text("000858_SZ_国泰君安_20260526.txt")
# These are sourced verbatim from the report text. If the mock file changes,
# the asserts (which look for these substrings) need to change too — by design.
REPORT_GTJA_000858_RATING = "增持"
REPORT_GTJA_000858_TARGET = "168.00"


# ========== signed dump for sanity-checking ==========

def summary() -> dict:
    """Plain dict for `python3 oracle.py` smoke checks."""
    return {
        "latest_date": LATEST_DATE,
        "latest_close": LATEST_CLOSE,
        "highest_close_baijiu": HIGHEST_CLOSE_BAIJIU,
        "stdev_600519_close_pop": STDEV_600519_CLOSE_POP,
        "stdev_600519_close_sample": STDEV_600519_CLOSE_SAMPLE,
        "mean_600519_close": MEAN_600519_CLOSE,
        "max_pct_gain_600519": MAX_PCT_GAIN_600519,
        "max_up_streak_600519": MAX_UP_STREAK_600519,
        "trading_days_by_month": TRADING_DAYS_BY_MONTH,
        "roe_000858": ROE_BY_CODE.get("000858.SZ"),
        "mkt_cap_600519": MKT_CAP_BY_CODE.get("600519.SH"),
        "highest_roe": (HIGHEST_ROE_CODE, HIGHEST_ROE_NAME, HIGHEST_ROE_VALUE),
        "target_price_mean_600519": TARGET_PRICE_MEAN_600519,
        "rating_buy_count_600519": RATING_BUY_COUNT_600519,
        "coverage_600519": COVERAGE_600519,
    }


if __name__ == "__main__":
    print(json.dumps(summary(), ensure_ascii=False, indent=2))
