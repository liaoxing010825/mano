---
name: wind
tag: 金融
description: Fetch Chinese-market financial data from the Wind terminal (quotes, intraday bars, valuations, fundamentals, realtime snapshots, indices). Use when the user asks for stock prices, PE/PB/PS, ROE, market cap, dividend yield, OHLCV bars, or any A-share / HK / index data.
---

# Wind

Fetch financial data from a locally running Wind terminal. You run the bundled
`fetch.py` script with the `shell` tool; it writes data to files under
`wind/` in your workspace and prints one `OK ...path` line per file. It never
prints the data itself — read the files afterward with `shell` (head/tail/grep).

## How to call

Run the script via `shell` (the shell cwd is your workspace):

```bash
uv run python ${SKILL_DIR}/scripts/fetch.py market_data --stock 贵州茅台:600519.SH --begin -7TD
```

- The action is the first argument: `market_data`, `valuation`, `fundamentals`, etc.
  (full list in the Actions table below).
- Each stock is a `--stock 名:码` pair (canonical full name, colon, code). Repeat
  `--stock` for several stocks:
  ```bash
  uv run python ${SKILL_DIR}/scripts/fetch.py valuation --stock 贵州茅台:600519.SH --stock 五粮液:000858.SZ
  ```
- Then read what it wrote:
  ```bash
  cat wind/valuation/600519_SH.json
  ```

When unsure of a code, resolve it first (no `--stock` needed):

```bash
uv run python ${SKILL_DIR}/scripts/fetch.py resolve --query 茅台
# → 贵州茅台 / 600519.SH
```

Other flags: `--begin` / `--end` (time range, see below). No JSON, no quotes —
just plain flags.

## Code safety: name + code pair must be exact

Every fetch needs `--stock 名:码` pairs. The pair is verified against
`wind/securities.csv` in your workspace (the master table, bootstrapped from Wind via
`bootstrap_securities.py` — covers all A-shares + mainstream indices). A fetch
runs only when **both the canonical full name and the code match exactly**.
Otherwise the call is rejected with the correct value echoed back — re-issue
with that.

- ✅ `--stock 贵州茅台:600519.SH` → fetched
- ❌ `--stock 贵州茅台:000858.SZ` → REJECT, correct code returned
- ❌ `--stock 茅台:600519.SH` → REJECT, full name required
- ❌ `--stock 未知公司:999999.SH` → REJECT, use `resolve` first

This is a hard guarantee against silently fetching the wrong stock.

## Time range (begin / end)

Time-series actions accept `begin` and `end`. Snapshot actions ignore them.

Match the window to the user's intent — do not fetch a default 60-day window
when the user asked for the last week. Wasted bandwidth, wasted file size,
wasted reading time.

Accepted formats:
- Absolute: `2026-06-04` (date) or `2026-06-04 09:30:00` (for intraday)
- Wind macros (the N is any positive integer):
  - `-NTD` — N **trading** days back (e.g. `-30TD` = 30 trading days, `-252TD` ≈ 1 year)
  - `-ND` — N **calendar** days back (includes weekends/holidays)
  - `-NM` — N calendar months back (**~21 trading days each — do NOT use for "N 交易日"**)
  - `-NY` — N calendar years back
  - `RYF` = start of this year, `LYE` = end of last year, `""` = today

Examples:
- "Last 7 trading days" → `--begin -7TD`
- "Last 30 trading days" → `--begin -30TD` (**not** `-1M` — `-1M` is ~22 trading days)
- "Last calendar month" → `--begin -1M` (only when the user literally means month, not "30 days")
- "Year-to-date" → `--begin RYF`
- Specific range → `--begin 2026-05-01 --end 2026-05-31`

If omitted, defaults are per-action (last 60 trading days for daily series,
today's full session for intraday).

## Actions

| Action | Purpose | Needs `--stock` | Time-series | Output path |
|---|---|:---:|:---:|---|
| `resolve` | Look up name ⇄ code | — (use `--query`) | — | (returned inline) |
| `market_data` | Daily OHLCV + turnover + PE/PB + main money inflow | ✓ | ✓ | `wind/market/{code}_daily.csv` |
| `intraday` | 5-minute bars (OHLCV) | ✓ | ✓ | `wind/intraday/{code}_5min.csv` |
| `index` | Daily series for indices | ✓ | ✓ | `wind/index/{code}_daily.csv` |
| `realtime` | Live tick snapshot | ✓ | — | `wind/realtime/snapshot.json` |
| `valuation` | Current PE / PB / PS / dividend yield / market cap | ✓ | — | `wind/valuation/{code}.json` |
| `fundamentals` | ROE / margins / leverage snapshot | ✓ | — | `wind/fundamentals.json` |

If an action returns `Error: action not currently available`, the data source is
not configured for that action — tell the user and try a related action; do not
retry blindly.

## Output file shapes

### CSV files (time-series)

- `market_data` columns: `date, open, high, low, close, volume, amt, turn, pct_chg, pe_ttm, pb_lf, mfd_inflow_m`
- `intraday` columns: `date, open, high, low, close, volume, amt` (date = bar end time)
- `index` columns: `date, open, high, low, close, pct_chg, amt`

### `valuation/{code}.json`

```json
{
  "sec_name": "贵州茅台",
  "pe_ttm": 19.16, "pb_lf": 5.92, "ps_ttm": 9.21,
  "dividendyield2": 4.08,
  "mkt_cap_ard": 1.585e12,
  "code": "600519.SH",
  "snapshot_time": "2026-06-04T18:30:21"
}
```

### `fundamentals.json` (one file, all stocks)

```json
{
  "snapshot_time": "...",
  "fields": ["sec_name", "mkt_cap_ard", "pe_ttm", ...],
  "stocks": {
    "600519.SH": {"sec_name":"贵州茅台","roe_ttm":30.53,"grossprofitmargin_ttm":90.50, ...}
  }
}
```

Percentage-like fields (`roe_ttm`, `grossprofitmargin_ttm`, `netprofitmargin_ttm`,
`debttoassets`) are stored as numbers in percent (30.5 = 30.5%).

### `realtime/snapshot.json`

```json
{
  "snapshot_time": "2026-06-04T18:29:18",
  "fields": ["rt_last", "rt_pre_close", "rt_pct_chg", ...],
  "quotes": {
    "600519.SH": {"rt_last":1268.0, "rt_pct_chg":-0.0109, "rt_bid1":1268.0, ...}
  }
}
```

`rt_pct_chg` is a **decimal**, not a percentage. -0.0109 means -1.09%.

## Common codes

| Code | Name |
|---|---|
| 600519.SH | 贵州茅台 |
| 000858.SZ | 五粮液 |
| 002304.SZ | 洋河股份 |
| 399997.SZ | 中证白酒 (index) |
| 000001.SH | 上证指数 (index) |

For anything not listed, use `resolve` or `grep wind/securities.csv`.
