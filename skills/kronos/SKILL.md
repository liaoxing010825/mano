---
name: kronos
tag: 金融
description: Quant toolkit on OHLCV price data. Three actions — `normalize` (convert ANY OHLCV CSV, e.g. Wind market data, into the standard timestamps/OHLCV format, written to processed/{stem}_kronos.csv), `check` (validate a CSV against that standard format), and `predict` (run the Kronos model for a bullish/neutral/bearish signal with confidence). Use `normalize` whenever the user asks to convert / 标准化 / normalize price data to standard format and persist it. Use `predict` whenever the user wants a quant signal, price forecast, model-based trading view, or 量化信号/量化/看多看空/预测 — the quant signal MUST come from running predict, never inferred from valuation (PE/PB) or fundamentals, which are NOT a quant signal. A request to "combine the quant signal with X" still requires actually running predict.
---

# Kronos

Generate a quant trading signal from a price time series, using the Kronos
forecasting model. You run the bundled `predict.py` script with the `shell` tool.
Decoupled from any data source: it consumes a **standard OHLCV CSV**, so it works
on Wind data, a user's own export, or anything else — as long as the file is in
(or normalized to) the standard format.

## Standard data format (the contract)

A CSV with these columns:

```
timestamps,open,high,low,close,volume,amount
2026-05-04,1680.0,1699.0,1675.2,1690.5,3.1e6,5.2e9
...
```

- `timestamps` — parseable as a date (e.g. `2026-05-04`); rows ascending in time
- `open,high,low,close,volume` — required, numeric
- `amount` — optional (turnover); filled with 0 if absent

If your data is not in this shape (e.g. a Wind `market_data` CSV with a `date`
column), run **normalize** first.

## Actions

Run via `shell` (cwd is your workspace). The action is the first argument:

| Action | Command | Does |
|---|---|---|
| `check` | `predict.py check --path <csv>` | Verify a CSV is valid Kronos input. Reports `OK ...` or the exact problems. |
| `normalize` | `predict.py normalize --path <csv>` | Convert any OHLCV CSV → standard format; writes `processed/{stem}_kronos.csv` under your workspace and returns its path. |
| `predict` | `predict.py predict --code <code> --path <csv>` | Run the model on standard CSVs; returns a signal per code. |

## Typical flows

**You already have standard data** (or want to verify):
```bash
uv run python ${SKILL_DIR}/scripts/predict.py check --path processed/600519_SH_daily_kronos.csv
uv run python ${SKILL_DIR}/scripts/predict.py predict --code 600519.SH --path processed/600519_SH_daily_kronos.csv
```

**Starting from Wind data** (decoupled chain):
```bash
# 1. fetch with the wind skill first (load it: skill(name="wind")) →
#    wind/market/600519_SH_daily.csv
# 2. normalize that file to the Kronos standard
uv run python ${SKILL_DIR}/scripts/predict.py normalize --path wind/market/600519_SH_daily.csv
#    → WROTE processed/600519_SH_daily_kronos.csv
# 3. predict on the standardized file
uv run python ${SKILL_DIR}/scripts/predict.py predict --code 600519.SH --path processed/600519_SH_daily_kronos.csv
```

For several stocks, repeat the `--code X --path Y` pair (same order):
```bash
uv run python ${SKILL_DIR}/scripts/predict.py predict \
  --code 600519.SH --path processed/600519_SH_daily_kronos.csv \
  --code 002304.SZ --path processed/002304_SZ_daily_kronos.csv
```

Relative paths resolve under your workspace (the shell's cwd); use an absolute
path to read a CSV the user has elsewhere. `predict` returns
text like:
```
600519.SH: signal=bullish confidence=0.72 factors=(momentum +0.15, ...)
```

## normalize: column mapping

`normalize` auto-detects common aliases (`date`/`datetime`→`timestamps`,
`vol`→`volume`, `amt`/`turnover`→`amount`, etc.). When your column names are not
recognized (e.g. Chinese headers), pass an explicit mapping as `src=std` pairs:

```bash
uv run python ${SKILL_DIR}/scripts/predict.py normalize --path my_prices.csv \
  --mapping 日期=timestamps,开盘=open,最高=high,最低=low,收盘=close,成交量=volume
```
