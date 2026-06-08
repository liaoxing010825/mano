"""Kronos inference runner — executed as a subprocess by the torch-enabled venv.

The agent's python has no torch, so predict.py shells out to this script using
the Kronos venv interpreter. Contract:

  stdin  : JSON {inputs:[{code,path(absolute)}], pred_len, runs, tokenizer_dir,
                 model_dir, device, lookback_max, kronos_dir}
  stdout : JSON {signals: {code: {...}}, errors: {code: msg}}

This script owns the full pipeline (read STANDARD csv, time axis, multi-run
sampling, signal derivation) so the agent never has to. It reads the Kronos
STANDARD format (timestamps,open,high,low,close,volume[,amount]) — NOT a
Wind-specific layout. It is NOT imported by the agent process.
"""
import json
import os
import sys

import pandas as pd


class _Tee:
    """Redirect target that swallows everything (used to mute model stdout)."""

    def write(self, *_):
        pass

    def flush(self):
        pass


def read_standard_csv(path: str) -> pd.DataFrame:
    """Kronos standard CSV -> model input DataFrame (timestamps + OHLCV[+amount]).

    Expects the standard columns; if `amount` is absent it is filled with 0.0 so
    the predictor's expected feature set is satisfied.
    """
    df = pd.read_csv(path)
    df["timestamps"] = pd.to_datetime(df["timestamps"])
    if "amount" not in df.columns:
        df["amount"] = 0.0
    keep = ["timestamps", "open", "high", "low", "close", "volume", "amount"]
    df = df[[c for c in keep if c in df.columns]]
    return df.sort_values("timestamps").reset_index(drop=True)


def build_timeaxis(df: pd.DataFrame, pred_len: int, lookback_max: int):
    lookback = min(len(df), lookback_max)
    hist = df.iloc[-lookback:].reset_index(drop=True)
    x_df = hist[["open", "high", "low", "close", "volume", "amount"]]
    x_ts = hist["timestamps"]
    last = hist["timestamps"].iloc[-1]
    y_ts = pd.Series(pd.bdate_range(start=last + pd.Timedelta(days=1), periods=pred_len))
    return x_df, x_ts, y_ts, hist


def derive_signal(hist: pd.DataFrame, pred_closes: list) -> dict:
    """Turn a price forecast into a direction + confidence.

    Signal: sign of predicted cumulative return to the horizon end.
    Confidence: agreement across the R sampled runs (fraction agreeing with the
    majority direction), blended with the magnitude of the mean predicted move.
    """
    last_close = float(hist["close"].iloc[-1])
    rets = [(pc - last_close) / last_close for pc in pred_closes]
    mean_ret = sum(rets) / len(rets)

    def direction(r: float) -> str:
        if r > 0.01:
            return "bullish"
        if r < -0.01:
            return "bearish"
        return "neutral"

    final_dir = direction(mean_ret)
    agree = sum(1 for r in rets if direction(r) == final_dir) / len(rets)
    magnitude = min(abs(mean_ret) / 0.05, 1.0)
    confidence = round(0.5 * agree + 0.5 * magnitude, 2)
    return {
        "signal": final_dir,
        "confidence": confidence,
        "last_close": round(last_close, 2),
        "predicted_close_mean": round(last_close * (1 + mean_ret), 2),
        "predicted_return_mean": f"{mean_ret * 100:+.2f}%",
        "runs": len(pred_closes),
        "run_returns": [f"{r * 100:+.2f}%" for r in rets],
    }


def main() -> None:
    cfg = json.load(sys.stdin)
    inputs = cfg["inputs"]          # [{code, path(absolute)}]
    pred_len = cfg.get("pred_len", 5)
    runs = cfg.get("runs", 3)
    lookback_max = cfg.get("lookback_max", 512)
    device = cfg.get("device", "cpu")

    # The Kronos model and HF loader print progress to stdout, which would corrupt
    # our JSON contract. Mute it during all model work, restore to emit JSON.
    real_stdout = sys.stdout
    sys.stdout = _Tee()

    sys.path.insert(0, cfg["kronos_dir"])
    from model import Kronos, KronosTokenizer, KronosPredictor

    tokenizer = KronosTokenizer.from_pretrained(cfg["tokenizer_dir"])
    model = Kronos.from_pretrained(cfg["model_dir"])
    predictor = KronosPredictor(model, tokenizer, device=device, max_context=lookback_max)

    signals: dict = {}
    errors: dict = {}
    for item in inputs:
        code = item["code"]
        path = item["path"]
        if not os.path.exists(path):
            errors[code] = "standard csv not found"
            continue
        try:
            df = read_standard_csv(path)
            x_df, x_ts, y_ts, hist = build_timeaxis(df, pred_len, lookback_max)
            pred_closes = []
            for _ in range(runs):
                pred = predictor.predict(
                    df=x_df, x_timestamp=x_ts, y_timestamp=y_ts,
                    pred_len=pred_len, T=1.0, top_p=0.9, sample_count=1,
                    verbose=False,
                )
                pred_closes.append(float(pred["close"].iloc[-1]))
            signals[code] = derive_signal(hist, pred_closes)
        except Exception as e:  # noqa: BLE001
            errors[code] = f"{type(e).__name__}: {e}"

    sys.stdout = real_stdout
    json.dump({"signals": signals, "errors": errors}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
