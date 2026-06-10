---
name: kronos
description: Run the Kronos quant model on standardized OHLCV price data to get a bullish/neutral/bearish trading signal with confidence. Use this skill WHENEVER the user wants a quant signal, price forecast, model-based trading view, or "what does the model say" on a stock — it works on ANY OHLCV time series (timestamps,open,high,low,close,volume[,amount]), not only Wind data. Also validates raw price files (check) and standardizes them into Kronos format (normalize). Reach for it even if the user does not say "Kronos" by name.
---

# Kronos

Generate a quant trading signal from a price time series, using the Kronos
forecasting model. You run the bundled `predict.py` script with the `shell` tool.
Decoupled from any data source: it consumes a **standard OHLCV CSV**, so it works
on Wind data, a user's own export, or anything else — as long as the file is in
(or normalized to) the standard format.

## Requirements

`check` and `normalize` are pure-stdlib and always work. **Real `predict` (kronos
mode)** additionally needs:

- Python with **torch** (CPU is fine - Kronos runs on CPU here).
- The **Kronos source** at `config.KRONOS_DIR` (default `../Kronos`, i.e. the
  `shiyu-coder/Kronos` clone next to this repo).
- Local **weights** under `KRONOS_DIR/_local_models/` (`Kronos-small` +
  `Kronos-Tokenizer-base`).

`mock` mode needs none of this.

## Setup

Run once after cloning to install deps + download weights:

```bash
python skills/kronos/scripts/setup.py
```

It is idempotent (re-runnable). It checks torch, pip-installs Kronos's light deps,
downloads `NeoQuasar/Kronos-small` + `NeoQuasar/Kronos-Tokenizer-base` (MIT) into
`KRONOS_DIR/_local_models/`, and smoke-tests `import model`. torch is **not**
auto-installed (large/platform-specific) - install it yourself if the script says
it's missing. Paths come from `config.py`, so setup and the runner always agree.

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

Run via `shell` (cwd is already `data/`). The action is the first argument:

| Action | Command | Does |
|---|---|---|
| `check` | `predict.py check --path <csv>` | Verify a CSV is valid Kronos input. Reports `OK ...` or the exact problems. |
| `normalize` | `predict.py normalize --path <csv>` | Convert any OHLCV CSV → standard format; writes `data/processed/{stem}_kronos.csv` and returns its path. |
| `predict` | `predict.py predict --code <code> --path <csv>` | Run the model on standard CSVs; returns a signal per code. |

## Typical flows

**You already have standard data** (or want to verify):
```bash
uv run ${SKILL_DIR}/scripts/predict.py check --path processed/600519_SH_daily_kronos.csv
uv run ${SKILL_DIR}/scripts/predict.py predict --code 600519.SH --path processed/600519_SH_daily_kronos.csv
```

**Starting from Wind data** (decoupled chain):
```bash
# 1. fetch with the wind skill first (load it: skill(name="wind")) →
#    wind/market/600519_SH_daily.csv
# 2. normalize that file to the Kronos standard
uv run ${SKILL_DIR}/scripts/predict.py normalize --path wind/market/600519_SH_daily.csv
#    → WROTE processed/600519_SH_daily_kronos.csv
# 3. predict on the standardized file
uv run ${SKILL_DIR}/scripts/predict.py predict --code 600519.SH --path processed/600519_SH_daily_kronos.csv
```

For several stocks, repeat the `--code X --path Y` pair (same order):
```bash
uv run ${SKILL_DIR}/scripts/predict.py predict \
  --code 600519.SH --path processed/600519_SH_daily_kronos.csv \
  --code 002304.SZ --path processed/002304_SZ_daily_kronos.csv
```

Paths are relative to the `data/` workspace (the shell's cwd). `predict` returns
text like:
```
600519.SH: signal=bullish confidence=0.72 factors=(momentum +0.15, ...)
```

## normalize: column mapping

`normalize` auto-detects common aliases (`date`/`datetime`→`timestamps`,
`vol`→`volume`, `amt`/`turnover`→`amount`, etc.). When your column names are not
recognized (e.g. Chinese headers), pass an explicit mapping as `src=std` pairs:

```bash
uv run ${SKILL_DIR}/scripts/predict.py normalize --path my_prices.csv \
  --mapping 日期=timestamps,开盘=open,最高=high,最低=low,收盘=close,成交量=volume
```

## Modes (mock vs real)

`predict` runs in one of two modes via the `QUANT_MODE` env var (default `mock`):

- `mock` — deterministic signal derived from the close-price trend in the file.
  Zero dependencies; for testing orchestration without model latency.
- `kronos` — real Kronos inference on CPU (subprocess). Requires one-time
  **Setup** (see above): torch + Kronos source + local weights. Tunable via env:
  `KRONOS_DEVICE` (cpu/cuda/mps), `KRONOS_RUNS` (sampling runs for confidence),
  `KRONOS_PRED_LEN` (forecast horizon, days), `KRONOS_TIMEOUT` (subprocess seconds).
  All paths live in `config.py`.

`check` and `normalize` are pure-stdlib and mode-independent.

---

# Reference: implementation

```
skills/kronos/
└── scripts/
    ├── setup.py          # one-time: install deps + download weights + smoke test
    ├── predict.py        # entry: dispatch --action; mock + kronos-subprocess
    ├── check.py          # pure stdlib: validate standard format
    ├── normalize.py      # pure stdlib: arbitrary OHLCV CSV -> standard
    └── _kronos_runner.py # venv-side torch inference (read standard csv,
                          #   time axis, multi-run sampling, signal derivation)
```

- You invoke `predict.py <check|normalize|predict>` with flags (via `shell`).
- `predict` (kronos mode) spawns `config.KRONOS_PYTHON _kronos_runner.py`,
  piping a JSON config in and reading `{signals, errors}` JSON out.
- Signal derivation: direction = sign of predicted cumulative return (±1%
  threshold); confidence = run-to-run direction agreement blended with move size.
- To run more samples per stock or change the horizon, set `KRONOS_RUNS` /
  `pred_len`. Weights/paths are in `config.py`.
