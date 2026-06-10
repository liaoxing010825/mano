# kronos skill — developer / setup notes

Operational instructions for the agent live in `SKILL.md`. This file is for
humans: dependencies, one-time setup, and implementation internals. None of it is
loaded into the model's context.

## Requirements

`check` and `normalize` are pure-stdlib and always work. `predict` additionally
needs:

- Python with **torch** (CPU is fine — Kronos runs on CPU here).
- The **Kronos source** at `config.KRONOS_DIR` (default `../Kronos`, i.e. the
  `shiyu-coder/Kronos` clone next to this repo).
- Local **weights** under `KRONOS_DIR/_local_models/` (`Kronos-small` +
  `Kronos-Tokenizer-base`).

## Setup

Run once after cloning to install deps + download weights:

```bash
python skills/kronos/scripts/setup.py
```

Idempotent (re-runnable). It checks torch, pip-installs Kronos's light deps,
downloads `NeoQuasar/Kronos-small` + `NeoQuasar/Kronos-Tokenizer-base` (MIT) into
`KRONOS_DIR/_local_models/`, and smoke-tests `import model`. torch is **not**
auto-installed (large/platform-specific) — install it yourself if the script says
it's missing. Paths come from `config.py`, so setup and the runner always agree.

## Implementation

```
skills/kronos/
├── SKILL.md             # agent-facing instructions (no impl details)
├── README.md            # this file
└── scripts/
    ├── setup.py          # one-time: install deps + download weights + smoke test
    ├── predict.py        # entry: dispatch --action; runs signal inference
    ├── check.py          # pure stdlib: validate standard format
    ├── normalize.py      # pure stdlib: arbitrary OHLCV CSV -> standard
    └── _kronos_runner.py # venv-side torch inference (read standard csv,
                          #   time axis, multi-run sampling, signal derivation)
```

- `predict.py <check|normalize|predict>` is invoked by the model via the shell tool.
- `predict` runs in one of two modes via the `QUANT_MODE` env var (default `mock`):
  - `mock` — deterministic signal from the close-price trend; zero deps, for
    testing orchestration without model latency.
  - `kronos` — real inference: spawns `config.KRONOS_PYTHON _kronos_runner.py`,
    piping a JSON config in and reading `{signals, errors}` JSON out.
  The mode is a deployment concern, invisible to the model — it just calls
  `predict.py` and reads the signal; never surface "mock/real" in user output.
- Signal derivation: direction = sign of predicted cumulative return (±1%
  threshold); confidence = run-to-run direction agreement blended with move size.
- Tunable via env (all paths in `config.py`): `KRONOS_DEVICE` (cpu/cuda/mps),
  `KRONOS_RUNS` (samples for confidence), `KRONOS_PRED_LEN` (horizon, days),
  `KRONOS_TIMEOUT` (subprocess seconds).
