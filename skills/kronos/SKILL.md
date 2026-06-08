---
name: kronos
description: Run the Kronos quant model on standardized OHLCV price data to get a bullish/neutral/bearish trading signal with confidence. Use this skill WHENEVER the user wants a quant signal, price forecast, model-based trading view, or "what does the model say" on a stock — it works on ANY OHLCV time series (timestamps,open,high,low,close,volume[,amount]), not only Wind data. Also validates raw price files (check) and standardizes them into Kronos format (normalize). Reach for it even if the user does not say "Kronos" by name.
executable: scripts/predict.py
actions: check, normalize, predict
---

# Kronos

Generate a quant trading signal from a price time series, using the Kronos
forecasting model. Decoupled from any data source: it consumes a **standard
OHLCV CSV**, so it works on Wind data, a user's own export, or anything else —
as long as the file is in (or normalized to) the standard format.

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

| Action | params | Does |
|---|---|---|
| `check` | `{path}` | Verify a CSV is valid Kronos input. Reports `OK ...` or the exact problems. |
| `normalize` | `{path, mapping?}` | Convert any OHLCV CSV → standard format; writes `data/processed/{stem}_kronos.csv` and returns its path. |
| `predict` | `{inputs:[{code,path}], pred_len?}` | Run the model on standard CSVs; returns a signal per code. |

## Typical flows

**You already have standard data** (or want to verify):
```
skill(name="kronos", action="check", params={"path":"processed/600519_SH_daily_kronos.csv"})
skill(name="kronos", action="predict",
      params={"inputs":[{"code":"600519.SH","path":"processed/600519_SH_daily_kronos.csv"}]})
```

**Starting from Wind data** (decoupled chain):
```
# 1. fetch with the wind skill → wind/market/600519_SH_daily.csv
skill(name="wind", action="market_data", params={"inputs":[{"name":"贵州茅台","code":"600519.SH"}]})
# 2. normalize to the Kronos standard
skill(name="kronos", action="normalize", params={"path":"wind/market/600519_SH_daily.csv"})
#    → WROTE processed/600519_SH_daily_kronos.csv
# 3. predict on the standardized file
skill(name="kronos", action="predict",
      params={"inputs":[{"code":"600519.SH","path":"processed/600519_SH_daily_kronos.csv"}]})
```

Paths are relative to the `data/` workspace (the shell's cwd). `predict` returns
text like:
```
600519.SH: signal=bullish confidence=0.72 factors=(momentum +0.15, ...)
```

## normalize: column mapping

`normalize` auto-detects common aliases (`date`/`datetime`→`timestamps`,
`vol`→`volume`, `amt`/`turnover`→`amount`, etc.). When your column names are not
recognized (e.g. Chinese headers), pass an explicit mapping:

```
skill(name="kronos", action="normalize",
      params={"path":"my_prices.csv",
              "mapping":{"日期":"timestamps","开盘":"open","最高":"high",
                         "最低":"low","收盘":"close","成交量":"volume"}})
```

## Modes (mock vs real)

`predict` runs in one of two modes via the `QUANT_MODE` env var (default `mock`):

- `mock` — deterministic signal derived from the close-price trend in the file.
  Zero dependencies; for testing orchestration without model latency.
- `kronos` — real Kronos inference in a torch venv (subprocess). Needs the venv
  and local weights configured in `config.py` (KRONOS_PYTHON / KRONOS_*_DIR).

`check` and `normalize` are pure-stdlib and mode-independent.

---

# Reference: implementation

```
skills/kronos/
└── scripts/
    ├── predict.py        # entry: dispatch --action; mock + kronos-subprocess
    ├── check.py          # pure stdlib: validate standard format
    ├── normalize.py      # pure stdlib: arbitrary OHLCV CSV -> standard
    └── _kronos_runner.py # venv-side torch inference (read standard csv,
                          #   time axis, multi-run sampling, signal derivation)
```

- The skill runner calls `predict.py --action <a> --params <json>`.
- `predict` (kronos mode) spawns `config.KRONOS_PYTHON _kronos_runner.py`,
  piping a JSON config in and reading `{signals, errors}` JSON out.
- Signal derivation: direction = sign of predicted cumulative return (±1%
  threshold); confidence = run-to-run direction agreement blended with move size.
- To run more samples per stock or change the horizon, set `KRONOS_RUNS` /
  `pred_len`. Weights/paths are in `config.py`.
