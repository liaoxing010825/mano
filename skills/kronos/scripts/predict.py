"""kronos skill — entry point + predict.

This single script is the skill's `executable`; it dispatches `--action` to
check / normalize / predict. check and normalize live in sibling modules
(pure stdlib). predict has two modes (env QUANT_MODE, default mock):

  - mock   : deterministic signal derived from the close column. Zero deps.
             For testing agent orchestration without model latency.
  - kronos : shell out to a torch-enabled venv (config.KRONOS_PYTHON) running
             _kronos_runner.py, which does the real Kronos inference.

predict reads the Kronos STANDARD format (timestamps,open,high,low,close,
volume[,amount]) — decoupled from Wind. Use `normalize` first on non-standard
data, or `check` to confirm a file is ready.

Contract (invoked by the model via the shell tool, per the kronos SKILL.md):
    python predict.py <check|normalize|predict> [flags]
    check     : --path <csv>
    normalize : --path <csv> [--mapping src=std,src2=std2]
    predict   : --code <code> --path <csv>  (repeat the pair for multiple stocks)
                [--pred-len N]
"""
import argparse
import csv
import json
import os
import signal
import subprocess
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPT_DIR)  # so check.py / normalize.py import as siblings
# Repo root (scripts -> kronos -> skills -> repo) so `import config` works when
# this runs as a subprocess from any cwd.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_SCRIPT_DIR)))
if _REPO_ROOT not in sys.path:
    sys.path.append(_REPO_ROOT)

_RUNNER = os.path.join(_SCRIPT_DIR, "_kronos_runner.py")


def _data_dir() -> str:
    return (os.environ.get("MANO_ALTO_DATA")
            or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.abspath(__file__))))), "data"))


def _kill_proc_tree(proc: subprocess.Popen) -> None:
    """Kill the process group led by proc so a timeout leaves no orphaned torch
    workers (subprocess timeout would only kill the direct child)."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()
        return
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
        try:
            proc.wait(timeout=3)
            return
        except subprocess.TimeoutExpired:
            pass
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _resolve(path: str) -> str:
    """A relative path is resolved against the data/ workspace (where files land)."""
    return path if os.path.isabs(path) else os.path.join(_data_dir(), path)


# ---------------------------------------------------------------- mock signals

# Curated fixed signals (matches the spec's quant illustration), keyed by code.
_MOCK_SIGNALS = {
    "600519.SH": {"signal": "bullish", "confidence": 0.72,
                  "factors": "momentum +0.15, value +0.08, quality +0.22, sentiment +0.05"},
    "000858.SZ": {"signal": "neutral", "confidence": 0.45,
                  "factors": "momentum -0.12, value +0.18, quality +0.10, sentiment -0.05"},
    "002304.SZ": {"signal": "bearish", "confidence": 0.61,
                  "factors": "momentum -0.20, value +0.15, quality -0.08, sentiment -0.25"},
}


def _synth_signal(path: str) -> dict:
    """Deterministic signal for non-curated stocks, from the close-price trend in
    the standard CSV. Reads `close` directly — no Wind securities dependency."""
    closes = []
    try:
        with open(_resolve(path), encoding="utf-8") as f:
            for row in csv.DictReader(f):
                try:
                    closes.append(float(row["close"]))
                except (KeyError, ValueError):
                    pass
    except OSError:
        pass
    chg = (closes[-1] - closes[0]) / closes[0] if len(closes) >= 2 and closes[0] else 0.0
    if chg > 0.02:
        sig, conf = "bullish", round(min(0.5 + chg * 4, 0.9), 2)
    elif chg < -0.02:
        sig, conf = "bearish", round(min(0.5 + abs(chg) * 4, 0.9), 2)
    else:
        sig, conf = "neutral", 0.45
    mom = round(chg * 2, 2)
    return {"signal": sig, "confidence": conf,
            "factors": f"momentum {mom:+.2f}, value +0.05, quality +0.00, sentiment {mom / 2:+.2f}"}


def _run_mock(inputs: list) -> str:
    lines = []
    for item in inputs:
        code = item.get("code", "")
        path = item.get("path", "")
        if not path:
            lines.append(f"{code}: no path provided (run normalize/check first)")
            continue
        if not os.path.exists(_resolve(path)):
            lines.append(f"{code}: file not found at {path}")
            continue
        s = _MOCK_SIGNALS.get(code) or _synth_signal(path)
        lines.append(f"{code}: signal={s['signal']} confidence={s['confidence']} "
                     f"factors=({s['factors']})")
    return "\n".join(lines) if lines else "no inputs provided"


# -------------------------------------------------------------- kronos (real)

def _run_kronos(inputs: list, pred_len: int) -> str:
    import config  # repo root is importable when run from the project tree

    resolved, missing = [], []
    for item in inputs:
        code = item.get("code", "")
        path = item.get("path", "")
        if not path:
            missing.append(f"{code}: no path provided (run normalize/check first)")
            continue
        abs_path = _resolve(path)
        if not os.path.exists(abs_path):
            missing.append(f"{code}: file not found at {path}")
            continue
        resolved.append({"code": code, "path": abs_path})
    if not resolved:
        return "\n".join(missing) or "no valid inputs provided"

    cfg = {
        "inputs": resolved,
        "pred_len": pred_len,
        "runs": config.KRONOS_RUNS,
        "device": config.KRONOS_DEVICE,
        "lookback_max": config.KRONOS_LOOKBACK_MAX,
        "kronos_dir": config.KRONOS_DIR,
        "tokenizer_dir": config.KRONOS_TOKENIZER_DIR,
        "model_dir": config.KRONOS_MODEL_DIR,
    }
    env = dict(os.environ)
    env["HF_HUB_OFFLINE"] = "1"          # weights are local; never hit the network
    env["OBJC_DISABLE_INITIALIZE_FORK_SAFETY"] = "YES"  # macOS fork-safety
    env.pop("https_proxy", None)
    env.pop("http_proxy", None)
    # Run in its own process group so a timeout kills the whole tree (torch can
    # spawn worker subprocesses); subprocess.run(timeout=) would orphan them.
    pg_kwargs = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                 if os.name == "nt" else {"start_new_session": True})
    try:
        proc = subprocess.Popen(
            [config.KRONOS_PYTHON, _RUNNER],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=env, **pg_kwargs,
        )
        try:
            out_s, err_s = proc.communicate(input=json.dumps(cfg),
                                            timeout=config.KRONOS_TIMEOUT)
        except subprocess.TimeoutExpired:
            _kill_proc_tree(proc)
            try:
                proc.communicate(timeout=5)
            except Exception:  # noqa: BLE001
                pass
            return f"Error: Kronos inference timed out ({config.KRONOS_TIMEOUT}s)"
    except FileNotFoundError:
        return f"Error: Kronos python not found at {config.KRONOS_PYTHON}"

    if proc.returncode != 0:
        return f"Error: Kronos runner failed (exit {proc.returncode}): {(err_s or '')[-300:]}"
    try:
        out = json.loads(out_s)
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
                f"{s['runs']} runs {s['run_returns']})")
        elif code in out.get("errors", {}):
            lines.append(f"{code}: Error - {out['errors'][code]}")
    return "\n".join(lines + missing) if (lines or missing) else "Kronos returned no signals"


def _predict(params: dict) -> str:
    inputs = params.get("inputs") or []
    if not inputs:
        return ("Error: no inputs provided. Pass `inputs` as [{code, path}] pairs, "
                "where path points to a Kronos-standard CSV (run normalize/check first).")
    # pred_len default from config when importable, else 5.
    pred_len = params.get("pred_len")
    if not pred_len:
        try:
            import config
            pred_len = config.KRONOS_PRED_LEN
        except Exception:  # noqa: BLE001
            pred_len = 5
    mode = os.environ.get("QUANT_MODE", "mock")
    if mode == "kronos":
        return _run_kronos(inputs, pred_len)
    return _run_mock(inputs)


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Kronos quant skill",
        epilog="Examples:\n"
               "  predict.py check     --path processed/600519_SH_daily_kronos.csv\n"
               "  predict.py normalize --path wind/market/600519_SH_daily.csv\n"
               "  predict.py predict   --code 600519.SH --path processed/600519_SH_daily_kronos.csv",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("action", choices=["check", "normalize", "predict"])
    ap.add_argument("--path", action="append", default=[],
                    help="CSV path (relative to data/). For predict, repeat once per "
                         "--code, in the same order. check/normalize take one --path.")
    ap.add_argument("--code", action="append", default=[],
                    help="stock code for predict, e.g. 600519.SH. Pair each with a "
                         "--path in the same order.")
    ap.add_argument("--mapping", default="",
                    help="normalize only: column renames as src=std,src2=std2 "
                         "(e.g. date=timestamps,vol=volume)")
    ap.add_argument("--pred-len", type=int, default=0, dest="pred_len",
                    help="predict only: forecast horizon in days (default from config)")
    args = ap.parse_args()

    if args.action == "check":
        import check
        path = args.path[0] if args.path else ""
        lines = check.check(_resolve(path))
        print("\n".join(lines))
        sys.exit(0 if lines and lines[0].startswith("OK") else 1)

    if args.action == "normalize":
        import normalize
        path = args.path[0] if args.path else ""
        mapping = None
        if args.mapping:
            mapping = dict(kv.split("=", 1) for kv in args.mapping.split(",") if "=" in kv)
        lines = normalize.normalize(_resolve(path), mapping)
        print("\n".join(lines))
        sys.exit(0 if any(l.startswith("WROTE") for l in lines) else 1)

    # predict — pair each --code with its --path (same order).
    if len(args.code) != len(args.path):
        print("Error: predict needs one --path per --code, in the same order "
              "(e.g. --code 600519.SH --path processed/600519_SH_daily_kronos.csv)")
        sys.exit(1)
    inputs = [{"code": c, "path": p} for c, p in zip(args.code, args.path)]
    params = {"inputs": inputs}
    if args.pred_len:
        params["pred_len"] = args.pred_len
    out = _predict(params)
    print(out)
    sys.exit(1 if out.startswith("Error") else 0)


if __name__ == "__main__":
    main()
