"""End-to-end validation: Wind mock CSV -> preprocess -> Kronos -> signal.

Purpose: prove the data path works and surface any missing pieces, BEFORE wiring
Kronos into the agent as a tool. Run with the torch-enabled venv:

    /Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python \
        scratch/kronos_pipeline_probe.py

This is a throwaway probe, not part of the agent. It documents each pipeline step
so we can see exactly what transformation Wind data needs to reach Kronos.
"""
import os
import sys

import pandas as pd

# Resolve the agent workspace (~/.mano-alto/workspace) where the wind skill writes
# its CSVs; fall back to MANO_ALTO_DATA env if config can't be imported.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    from config import DATA_DIR as _WORKSPACE
except Exception:
    _WORKSPACE = os.environ.get("MANO_ALTO_DATA") or os.getcwd()

# Make the Kronos package importable.
KRONOS_DIR = "/Users/mlamp/Projects/Kronos"
sys.path.insert(0, KRONOS_DIR)

from model import Kronos, KronosTokenizer, KronosPredictor  # noqa: E402

WIND_CSV = os.path.join(_WORKSPACE, "wind", "market", "600519_SH_daily.csv")
PRED_LEN = 5          # forecast horizon (trading days)
LOOKBACK_MAX = 512    # Kronos-small/base context limit


def step1_load_wind() -> pd.DataFrame:
    print("=" * 70)
    print("STEP 1: load Wind mock CSV (as the `wind` tool produces it)")
    df = pd.read_csv(WIND_CSV)
    print(f"  columns: {list(df.columns)}")
    print(f"  rows:    {len(df)}")
    print(df.head(2).to_string())
    return df


def step2_adapt_to_kronos(df: pd.DataFrame) -> pd.DataFrame:
    print("=" * 70)
    print("STEP 2: adapt Wind format -> Kronos input format")
    out = df.copy()
    # a) column rename: Wind's `date` -> Kronos expects a timestamp series
    out = out.rename(columns={"date": "timestamps"})
    # b) datetime conversion
    out["timestamps"] = pd.to_datetime(out["timestamps"])
    # c) keep only OHLCV+amount; drop Wind-specific cols (pe_ttm/pb/turn/pct_chg)
    keep = ["timestamps", "open", "high", "low", "close", "volume", "amount"]
    dropped = [c for c in out.columns if c not in keep]
    out = out[keep]
    # d) sort ascending by time (old -> new)
    out = out.sort_values("timestamps").reset_index(drop=True)
    print(f"  renamed date->timestamps; dropped Wind-only cols: {dropped}")
    print(f"  kept: {list(out.columns)}")
    print(out.head(2).to_string())
    return out


def step3_build_timeaxis(df: pd.DataFrame, pred_len: int):
    print("=" * 70)
    print("STEP 3: build history window + future timestamps")
    lookback = min(len(df), LOOKBACK_MAX)
    x_df = df.iloc[:lookback][["open", "high", "low", "close", "volume", "amount"]]
    x_timestamp = df.iloc[:lookback]["timestamps"]
    # future trading days: next `pred_len` business days after the last date
    last = df["timestamps"].iloc[-1]
    y_timestamp = pd.Series(
        pd.bdate_range(start=last + pd.Timedelta(days=1), periods=pred_len)
    )
    print(f"  lookback used: {lookback} bars (data has {len(df)})")
    print(f"  history span:  {x_timestamp.iloc[0].date()} .. {x_timestamp.iloc[-1].date()}")
    print(f"  forecast days: {[d.date().isoformat() for d in y_timestamp]}")
    return x_df, x_timestamp, y_timestamp


def step4_predict(x_df, x_timestamp, y_timestamp, pred_len):
    print("=" * 70)
    print("STEP 4: Kronos inference (downloads weights on first run)")
    local = "/Users/mlamp/Projects/Kronos/_local_models"
    tokenizer = KronosTokenizer.from_pretrained(f"{local}/Kronos-Tokenizer-base")
    model = Kronos.from_pretrained(f"{local}/Kronos-small")
    device = "mps"
    predictor = KronosPredictor(model, tokenizer, device=device, max_context=512)
    pred_df = predictor.predict(
        df=x_df,
        x_timestamp=x_timestamp,
        y_timestamp=y_timestamp,
        pred_len=pred_len,
        T=1.0, top_p=0.9, sample_count=1,
        verbose=True,
    )
    print("  prediction output (future OHLCV):")
    print(pred_df.to_string())
    return pred_df


def step5_to_signal(hist_df: pd.DataFrame, pred_df: pd.DataFrame) -> dict:
    print("=" * 70)
    print("STEP 5: derive a trading SIGNAL from the price forecast")
    last_close = float(hist_df["close"].iloc[-1])
    pred_close = float(pred_df["close"].iloc[-1])
    ret = (pred_close - last_close) / last_close
    if ret > 0.01:
        direction = "bullish"
    elif ret < -0.01:
        direction = "bearish"
    else:
        direction = "neutral"
    signal = {
        "last_close": round(last_close, 2),
        "predicted_close": round(pred_close, 2),
        "predicted_return": f"{ret * 100:+.2f}%",
        "signal": direction,
    }
    print(f"  {signal}")
    return signal


if __name__ == "__main__":
    df = step1_load_wind()
    kdf = step2_adapt_to_kronos(df)
    x_df, x_ts, y_ts = step3_build_timeaxis(kdf, PRED_LEN)
    pred = step4_predict(x_df, x_ts, y_ts, PRED_LEN)
    step5_to_signal(kdf, pred)
    print("=" * 70)
    print("DONE: full Wind -> Kronos -> signal path executed.")
