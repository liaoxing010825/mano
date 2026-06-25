---
name: wind
tag: 金融
description: Fetch Chinese-market financial data from the Wind terminal. The authoritative source for A-share / HK / index data — analyst research reports (研报), consensus estimates / target prices (一致预期/目标价), money flow incl. northbound (主力/北向资金), quarterly financials (分季营收/利润), dividends (分红), valuations (PE/PB/PS), fundamentals (ROE/利润率), daily & intraday OHLCV, realtime snapshots, and indices. Use this — not file search — whenever the user asks about a listed company's prices, financials, research, estimates, or capital flows. Research reports and consensus data live IN Wind, not as local files.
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

- The action is the first argument: `market_data`, `valuation`, `fundamentals`,
  `research_reports`, `consensus`, `moneyflow`, `financials`, `dividends`, etc.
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
| `market_data` | Daily OHLCV + turnover + PE/PB | ✓ | ✓ | `wind/market/{code}_daily.csv` |
| `intraday` | 5-minute bars (OHLCV) | ✓ | ✓ | `wind/intraday/{code}_5min.csv` |
| `moneyflow` | Main-force / northbound capital flow (主力/北向资金) | ✓ | — | `wind/moneyflow/{code}.json` |
| `index` | Daily series for indices | ✓ | ✓ | `wind/index/{code}_daily.csv` |
| `realtime` | Live tick snapshot | ✓ | — | `wind/realtime/snapshot.json` |
| `valuation` | Current PE / PB / PS / dividend yield / market cap + **5-year percentile** (`pe_pctl_5y`/`pb_pctl_5y`) | ✓ | — | `wind/valuation/{code}.json` |
| `fundamentals` | ROE / margins / leverage / **TTM** revenue & profit snapshot | ✓ | — | `wind/fundamentals.json` |
| `financials` | **Per-quarter** revenue / net profit / margins (分季营收利润) | ✓ | ✓ | `wind/financials/{code}_quarterly.csv` |
| `dividends` | Dividend & bonus-share history (分红送配) | ✓ | — | `wind/dividends/{code}.json` |
| `research_reports` | Analyst research-report summaries (研报摘要) | ✓ | — | `wind/reports/{code}_{broker}_{date}.txt` |
| `consensus` | Consensus estimate: target price + rating distribution (一致预期/目标价) | ✓ | — | `wind/consensus/{code}.json` |

**Picking the right action — common traps:**
- 研报 / 分析师观点 / 目标价个别券商 → `research_reports` (NOT file search — they are in Wind).
- 一致预期 / 目标价均值 / 评级分布 → `consensus`.
- 资金流 / 主力 / 北向 → `moneyflow`.
- "全年 / 分季度营收" → `financials` (per-quarter rows you sum yourself). `fundamentals` only has the **TTM** figure — never report TTM as the full-year sum.
- "近5年 PE/PB 分位（分位数/percentile）" → `valuation`, which carries the ready-made `pe_pctl_5y` / `pb_pctl_5y` fields (plus `pe_5y_low`/`pe_5y_high`). Do NOT try to compute a 5-year percentile from `market_data` daily bars — that file only spans a short recent window and cannot represent 5 years.

An index (e.g. 中证白酒 399997.SZ) has `market_data`/`index` quotes but **no** `consensus`/`research_reports`/`financials` — those are company-only. If the user asks an index for a target price, say it has none rather than searching elsewhere.

If an action returns `Error: action not currently available`, the data source is
not configured for that action — tell the user and try a related action; do not
retry blindly.

If an action returns `MISS ... no data available for this stock`, that one stock
lacks that dataset — say so plainly; do not fall back to file search or fabricate
the answer from a related field.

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

### `fundamentals.json` (one file, all stocks — flat `{code: {...}}`)

```json
{
  "600519.SH": {
    "name": "贵州茅台", "industry": "白酒",
    "mkt_cap_亿": 19823.5,
    "revenue_ttm_亿": 1729.38, "net_profit_ttm_亿": 862.71,
    "gross_margin": 91.53, "net_margin": 49.88, "roe_ttm": 33.12,
    "debt_ratio": ..., "eps_ttm": ..., "div_yield": ...
  },
  "000858.SZ": { ... }
}
```

The top level is keyed **directly by code** — there is no `stocks` wrapper.
Read one stock with `python3 -c "import json; print(json.load(open('wind/fundamentals.json'))['600519.SH'])"`.
`revenue_ttm_亿` / `net_profit_ttm_亿` are **trailing-twelve-month** figures — do
not present them as a single fiscal year. For per-quarter / full-year revenue use
the `financials` action and sum the quarter rows.

Percentage-like fields (`roe_ttm`, `gross_margin`, `net_margin`,
`debt_ratio`) are stored as numbers in percent (30.5 = 30.5%).

### `financials/{code}_quarterly.csv`

Columns: `quarter, revenue_亿, net_profit_亿, gross_margin, yoy_revenue_%`.
One row per quarter (e.g. `2025Q1` … `2025Q4`). To get full-year revenue, sum the
four quarter rows of that year — do **not** substitute the TTM figure.

### `consensus/{code}.json`

```json
{
  "code": "600519.SH", "name": "贵州茅台", "snapshot_date": "...",
  "coverage": 38,
  "ratings": {"买入": 28, "增持": 8, "中性": 2, "减持": 0, "卖出": 0},
  "target_price": {"mean": 1820.0, "high": 2000.0, "low": 1650.0}
}
```

`target_price.mean` is the consensus (一致预期) target price.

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
