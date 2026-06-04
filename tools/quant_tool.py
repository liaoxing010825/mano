"""quant tool — financial quant model signals (mock + Kronos dual mode).

Data flow: the agent must first fetch market data (via the wind skill), whose
tool result reports the saved CSV path. That path is then passed into quant as
`inputs[].path`. quant does NOT guess file locations — the path comes from the
prior fetch result, which enforces the correct order (no fetch -> no path -> no
quant) and keeps the pipeline file-driven.

Inside the tool (option B): adapting the Wind CSV to Kronos input, building the
time axis, multi-run sampling, and deriving the signal all happen here, not in
the LLM. The agent just supplies code+path pairs.

Modes (config.QUANT_MODE):
  - mock   : fixed signals, zero dependencies. For testing agent orchestration.
  - kronos : run the real Kronos model in a torch-enabled venv via subprocess
             (tools/kronos_runner.py). The agent's own python has no torch.
"""
import json
import os
import subprocess

from config import (
    DATA_DIR,
    KRONOS_DEVICE,
    KRONOS_DIR,
    KRONOS_LOOKBACK_MAX,
    KRONOS_MODEL_DIR,
    KRONOS_PRED_LEN,
    KRONOS_PYTHON,
    KRONOS_RUNS,
    KRONOS_TIMEOUT,
    KRONOS_TOKENIZER_DIR,
    QUANT_MODE,
)
from tools.registry import register_tool

_RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kronos_runner.py")

# Fixed signals for mock mode (matches the spec's quant illustration).
_MOCK_SIGNALS = {
    "600519.SH": {"name": "贵州茅台", "signal": "bullish", "confidence": 0.72,
                  "factors": "momentum +0.15, value +0.08, quality +0.22, sentiment +0.05"},
    "000858.SZ": {"name": "五粮液", "signal": "neutral", "confidence": 0.45,
                  "factors": "momentum -0.12, value +0.18, quality +0.10, sentiment -0.05"},
    "002304.SZ": {"name": "洋河股份", "signal": "bearish", "confidence": 0.61,
                  "factors": "momentum -0.20, value +0.15, quality -0.08, sentiment -0.25"},
}


def _resolve(path: str) -> str:
    """Resolve a fetch-reported path. Wind reports paths relative to data/ (the
    shell cwd), so a relative path is joined onto DATA_DIR."""
    return path if os.path.isabs(path) else os.path.join(DATA_DIR, path)


def _name_for(code: str) -> str:
    """Look up the stock's display name from the securities master, else code."""
    try:
        import csv as _csv
        sec = os.path.join(DATA_DIR, "wind", "securities.csv")
        with open(sec, encoding="utf-8") as f:
            for row in _csv.DictReader(f):
                if row.get("code") == code:
                    return row.get("name") or code
    except OSError:
        pass
    return code


def _synth_signal(code: str, path: str) -> dict:
    """Deterministic mock signal for non-curated stocks, derived from the recent
    close trend in the fetched market file so it's consistent with the data."""
    name = _name_for(code)
    closes = []
    try:
        import csv as _csv
        with open(_resolve(path), encoding="utf-8") as f:
            for row in _csv.DictReader(f):
                try:
                    closes.append(float(row["close"]))
                except (KeyError, ValueError):
                    pass
    except OSError:
        pass
    if len(closes) >= 2:
        chg = (closes[-1] - closes[0]) / closes[0]
    else:
        chg = 0.0
    if chg > 0.02:
        sig, conf = "bullish", round(min(0.5 + chg * 4, 0.9), 2)
    elif chg < -0.02:
        sig, conf = "bearish", round(min(0.5 + abs(chg) * 4, 0.9), 2)
    else:
        sig, conf = "neutral", 0.45
    mom = round(chg * 2, 2)
    return {"name": name, "signal": sig, "confidence": conf,
            "factors": f"momentum {mom:+.2f}, value +0.05, quality +0.00, sentiment {mom/2:+.2f}"}


def _run_mock(inputs: list) -> str:
    lines = []
    for item in inputs:
        code = item.get("code", "")
        path = item.get("path", "")
        # Enforce the same data dependency as kronos mode: a real fetched file
        # must exist, so the order (fetch -> quant) holds in both modes.
        if not path:
            lines.append(f"{code}: no path provided (fetch market data first)")
            continue
        if not os.path.exists(_resolve(path)):
            lines.append(f"{code}: file not found at {path} (fetch market data first)")
            continue
        s = _MOCK_SIGNALS.get(code) or _synth_signal(code, path)
        lines.append(
            f"{code} {s['name']}: signal={s['signal']} confidence={s['confidence']} "
            f"factors=({s['factors']})"
        )
    return "\n".join(lines) if lines else "no inputs provided"


def _run_kronos(inputs: list, pred_len: int) -> str:
    # Resolve paths and surface missing files before spawning the subprocess.
    resolved = []
    missing = []
    for item in inputs:
        code = item.get("code", "")
        path = item.get("path", "")
        if not path:
            missing.append(f"{code}: no path provided (fetch market data first)")
            continue
        abs_path = _resolve(path)
        if not os.path.exists(abs_path):
            missing.append(f"{code}: file not found at {path} (fetch market data first)")
            continue
        resolved.append({"code": code, "path": abs_path})

    if not resolved:
        return "\n".join(missing) or "no valid inputs provided"

    cfg = {
        "inputs": resolved,
        "pred_len": pred_len,
        "runs": KRONOS_RUNS,
        "device": KRONOS_DEVICE,
        "lookback_max": KRONOS_LOOKBACK_MAX,
        "kronos_dir": KRONOS_DIR,
        "tokenizer_dir": KRONOS_TOKENIZER_DIR,
        "model_dir": KRONOS_MODEL_DIR,
    }
    env = dict(os.environ)
    env["HF_HUB_OFFLINE"] = "1"          # weights are local; never hit the network
    env["OBJC_DISABLE_INITIALIZE_FORK_SAFETY"] = "YES"  # macOS fork-safety (see config.py)
    env.pop("https_proxy", None)
    env.pop("http_proxy", None)
    try:
        proc = subprocess.run(
            [KRONOS_PYTHON, _RUNNER],
            input=json.dumps(cfg),
            capture_output=True,
            text=True,
            timeout=KRONOS_TIMEOUT,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return f"Error: Kronos inference timed out ({KRONOS_TIMEOUT}s)"
    except FileNotFoundError:
        return f"Error: Kronos python not found at {KRONOS_PYTHON}"

    if proc.returncode != 0:
        return f"Error: Kronos runner failed (exit {proc.returncode}): {proc.stderr[-300:]}"
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return f"Error: could not parse Kronos output: {proc.stdout[:200]}"

    lines = []
    for item in resolved:
        code = item["code"]
        if code in out.get("signals", {}):
            s = out["signals"][code]
            lines.append(
                f"{code}: signal={s['signal']} confidence={s['confidence']} "
                f"(last_close={s['last_close']} -> predicted {s['predicted_close_mean']}, "
                f"mean return {s['predicted_return_mean']} over {pred_len}d, "
                f"{s['runs']} runs {s['run_returns']})"
            )
        elif code in out.get("errors", {}):
            lines.append(f"{code}: Error - {out['errors'][code]}")
    return "\n".join(lines + missing) if (lines or missing) else "Kronos returned no signals"


@register_tool(
    name="quant",
    summary="Run the quant model on fetched market-data files to get a trading signal per stock.",
    description=(
        "Generate quant trading signals (bullish / neutral / bearish + confidence) "
        "from market-data files. You must fetch the market data first (wind skill, "
        "action=market_data); its result reports each saved CSV path. Pass those "
        "code+path pairs here as `inputs`. The tool reads the files and runs the "
        "model internally — do not preprocess the data yourself."
    ),
    parameters={
        "type": "object",
        "properties": {
            "inputs": {
                "type": "array",
                "description": "One entry per stock, using paths reported by the wind fetch result.",
                "items": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "string", "description": "Stock code, e.g. 600519.SH."},
                        "path": {
                            "type": "string",
                            "description": "Market-data CSV path from the fetch result, "
                                           "e.g. wind/market/600519_SH_daily.csv.",
                        },
                    },
                    "required": ["code", "path"],
                },
            },
            "pred_len": {
                "type": "integer",
                "description": "Forecast horizon in trading days (default 5).",
            },
        },
        "required": ["inputs"],
    },
)
def tool_quant(args: dict) -> str:
    inputs = args.get("inputs", []) or []
    if not inputs:
        return ("Error: no inputs provided. Fetch market data first "
                "(wind skill, action=market_data), then pass the code+path pairs.")
    pred_len = args.get("pred_len") or KRONOS_PRED_LEN

    if QUANT_MODE == "kronos":
        return _run_kronos(inputs, pred_len)
    return _run_mock(inputs)
