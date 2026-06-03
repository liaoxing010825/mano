"""quant tool — financial quant model signals (mock + Kronos dual mode).

Design (option B): the tool takes only stock codes. All the deterministic data
plumbing — adapting raw Wind CSVs to Kronos input, building the time axis,
multi-run sampling, deriving a signal — happens INSIDE the tool, not in the LLM.
The agent never writes preprocessing code; it just asks for signals.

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


def _run_mock(codes: list) -> str:
    lines = []
    for code in codes:
        s = _MOCK_SIGNALS.get(code)
        if s:
            lines.append(
                f"{code} {s['name']}: signal={s['signal']} confidence={s['confidence']} "
                f"factors=({s['factors']})"
            )
        else:
            lines.append(f"{code}: no mock signal available")
    return "\n".join(lines) if lines else "no codes provided"


def _run_kronos(codes: list, pred_len: int) -> str:
    cfg = {
        "market_dir": os.path.join(DATA_DIR, "wind", "market"),
        "codes": codes,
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
    for code in codes:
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
    return "\n".join(lines) if lines else "Kronos returned no signals"


@register_tool(
    name="quant",
    summary="Run the quant model to get a trading signal (direction + confidence) per stock.",
    description=(
        "Generate quant trading signals for the given stocks. Returns each stock's "
        "signal direction (bullish / neutral / bearish) and a confidence score. "
        "The tool reads the already-downloaded market data internally — you only "
        "need to provide the stock codes. Make sure market data has been downloaded "
        "via the wind tool first."
    ),
    parameters={
        "type": "object",
        "properties": {
            "codes": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Stock codes, e.g. ['600519.SH', '000858.SZ'].",
            },
            "pred_len": {
                "type": "integer",
                "description": "Forecast horizon in trading days (default 5).",
            },
        },
        "required": ["codes"],
    },
)
def tool_quant(args: dict) -> str:
    codes = args.get("codes", []) or []
    if not codes:
        return "Error: no stock codes provided"
    pred_len = args.get("pred_len") or KRONOS_PRED_LEN

    if QUANT_MODE == "kronos":
        return _run_kronos(codes, pred_len)
    return _run_mock(codes)
