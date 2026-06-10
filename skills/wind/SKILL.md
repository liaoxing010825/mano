---
name: wind
description: Fetch Chinese-market financial data from the Wind terminal (quotes, intraday bars, valuations, fundamentals, realtime snapshots, indices). Use when the user asks for stock prices, PE/PB/PS, ROE, market cap, dividend yield, OHLCV bars, money flows, financials, or any A-share / HK / index data.
---

# Wind

Fetch financial data from a locally running Wind terminal. You run the bundled
`fetch.py` script with the `shell` tool; it writes data to files under
`data/wind/` and prints one `OK ...path` line per file. It never prints the data
itself — read the files afterward with `shell` (head/tail/grep).

## How to call

Run the script via `shell` (the shell cwd is already `data/`):

```bash
uv run python ${SKILL_DIR}/scripts/fetch.py market_data --stock 贵州茅台:600519.SH --begin -7TD
```

- The action is the first argument: `market_data`, `valuation`, `consensus`, etc.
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

Other flags: `--begin` / `--end` (time range, see below), `--mode mock|real`
(override the default). No JSON, no quotes — just plain flags.

## Code safety: name + code pair must be exact

Every fetch needs `--stock 名:码` pairs. The pair is verified against
`data/wind/securities.csv` (the master table, bootstrapped from Wind via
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
| `moneyflow` | Main / northbound money flow | ✓ | ✓ | `wind/moneyflow/{code}.json` |
| `financials` | Quarterly revenue / profit / margin trend | ✓ | ✓ | `wind/financials/{code}_quarterly.csv` |
| `dividends` | Annual dividend history | ✓ | ✓ | `wind/dividends/{code}.json` |
| `consensus` | Analyst estimates (rating, target, EPS revisions) | ✓ | — | `wind/consensus/{code}.json` |
| `research_reports` | Sell-side report summaries | filter | — | `wind/reports/{code}_{org}_{date}.txt` |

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

---

# Reference: extending the skill

The rest of this file is implementation reference for adding actions or
debugging field-name errors. Skip unless extending.

## Underlying WindPy APIs

| API | Use | Shape |
|---|---|---|
| `w.wsd(codes, fields, begin, end, options)` | Daily time series | days × (single-code multi-field or multi-code single-field) |
| `w.wss(codes, fields, options)` | Cross-section snapshot | one date × multi-code multi-field |
| `w.wsi(codes, fields, begin, end, options)` | 1–60 minute bars | minutes × multi-code multi-field |
| `w.wsq(codes, fields, options)` | Realtime snapshot | now × multi-code multi-field |
| `w.wset(tableName, options)` | Datasets (sector members, index weights) | table |

All return a `WindData` object with `.ErrorCode` (0 = success), `.Codes`,
`.Fields`, `.Times`, `.Data` (2-D list, `Fields × N`). Check `ErrorCode` first;
on error `Data` holds the message string.

`Data` indexing differs by API:
- `wsd` / `wsi` (time series): `Data[field_idx][time_idx]`
- `wss` (cross-section): `Data[field_idx][code_idx]`

`fetch.py` uses `_wind_data_to_df(data, kind="series" | "cross")` to disambiguate
— do not auto-detect (single code + single time collides on length).

## Fields used by each action

```python
# market_data
fields = "open,high,low,close,volume,amt,turn,pct_chg,pe_ttm,pb_lf,mfd_inflow_m"
w.wsd("600519.SH", fields, "-60TD", "")

# intraday
w.wsi("600519.SH", "open,high,low,close,volume,amt",
      "2026-06-04 09:30:00", "2026-06-04 15:00:00", "BarSize=5")

# index
w.wsd("399997.SZ", "open,high,low,close,pct_chg,amt", "-60TD", "")

# valuation
w.wss("600519.SH,000858.SZ", "sec_name,pe_ttm,pb_lf,ps_ttm,dividendyield2,mkt_cap_ard", "")

# fundamentals
w.wss(codes, "sec_name,mkt_cap_ard,pe_ttm,pb_lf,ps_ttm,dividendyield2,"
             "roe_ttm,grossprofitmargin_ttm,netprofitmargin_ttm,debttoassets", "")

# realtime
w.wsq(codes, "rt_last,rt_pre_close,rt_chg,rt_pct_chg,rt_open,rt_high,rt_low,"
             "rt_vol,rt_amt,rt_bid1,rt_ask1")
```

## Adding an unimplemented action

Mirror `_real_market_data` in `fetch.py`. Wind field names are picky — verify
each one in the terminal's Code Generator before adding it. Templates:

```python
# moneyflow (wsd, mfd_ fields, kind="series")
fields = "mfd_inflow_m,mfd_inflowproportion_m,mfd_buyvol_d,mfd_sellvol_d"

# financials (wsd, Period=Q quarterly series, kind="series")
fields = "or_ttm,np_ttm,grossprofitmargin_ttm,yoy_or"
w.wsd(code, fields, "2024-03-31", "2026-12-31", "Period=Q,rptType=1")

# dividends (wsd, Period=Y annual series, kind="series")
fields = "div_cashbeforetax,div_payoutratio,div_exdate,dividendyield2"
w.wsd(code, fields, "2022-01-01", "2025-12-31", "Period=Y")

# consensus (wss, west_ estimate fields, kind="cross", year required)
fields = "west_eps_FY1,west_eps_FY2,west_netprofit_FY1,west_targetprice,west_nrating"
w.wss(codes, fields, "year=2026")
```

## Date macros

| Macro | Meaning |
|---|---|
| `-7TD` | 7 trading days back |
| `-5D`, `-1M`, `-1Y` | calendar days/months/years back |
| `RYF` | start of this year |
| `LYE` | end of last year |
| `ED-10D` | end-date minus 10 days |
| `""` (empty) | today |

## Error codes

| Code | Meaning | Likely fix |
|---|---|---|
| 0 | OK | — |
| -2 | Start error | Terminal not logged in, or Python plugin never repaired |
| -103 | Not logged in / session expired | Re-login in the terminal |
| -40522006 | Invalid indicators | Field name is wrong — verify in the Code Generator |
| -40522017 | No permission | Field or stock not in the account's package |
| -40520014 | Quota exceeded | Wait, or contact Wind |

## Limits

- `wsd` / `wss` cap single technical-indicator / margin queries at 2000 rows
- Quota counted on a rolling 7×24h window; over-limit blocks until reset
- `wsi`: multi-code constraint `codes × days ≤ 100`, only the last 3 years

## Connection

`fetch.py` calls `w.start(showmenu=False, waitTime=60)` lazily on first use per
subprocess. ~2-5 s cold start per invocation; acceptable for low-frequency use.

## Securities table refresh

`data/wind/securities.csv` is built by `bootstrap_securities.py` (~5,500
A-shares + mainstream indices). Re-run weekly to pick up new listings / renames
/ delistings:

```bash
python skills/wind/scripts/bootstrap_securities.py             # A-shares + indices
python skills/wind/scripts/bootstrap_securities.py --include-hk # also HK main board
```
