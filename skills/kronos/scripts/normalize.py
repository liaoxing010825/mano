"""kronos skill — normalize: convert an arbitrary OHLCV CSV to Kronos standard.

Pure stdlib. Renames columns to the standard names, keeps only the standard
columns, sorts ascending by timestamps, and writes the result to
<workspace>/processed/{stem}_kronos.csv. Returns the new path for `predict` to consume.

Column mapping: an explicit `mapping` ({source_col: standard_col}) wins; otherwise
common aliases are auto-detected (e.g. date->timestamps, vol->volume, amt->amount).
"""
import csv
import os

from check import REQUIRED, OPTIONAL, _parse_ts

# Auto-detected aliases (lowercased source column -> standard column).
_ALIASES = {
    "timestamps": "timestamps", "timestamp": "timestamps", "date": "timestamps",
    "datetime": "timestamps", "time": "timestamps", "trade_date": "timestamps",
    "open": "open", "o": "open",
    "high": "high", "h": "high",
    "low": "low", "l": "low",
    "close": "close", "c": "close", "last": "close",
    "volume": "volume", "vol": "volume", "v": "volume",
    "amount": "amount", "amt": "amount", "turnover": "amount", "value": "amount",
}

_STANDARD = REQUIRED + OPTIONAL  # timestamps,open,high,low,close,volume,amount


def _data_dir() -> str:
    return (os.environ.get("MANO_ALTO_DATA")
            or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.abspath(__file__))))), "data"))


def _build_colmap(header: list, mapping: dict) -> dict:
    """Resolve {source_col: standard_col} for the columns we can fill."""
    colmap = {}
    for src in header:
        if mapping and src in mapping:
            colmap[src] = mapping[src]
        else:
            std = _ALIASES.get(src.strip().lower())
            if std:
                colmap[src] = std
    return colmap


def normalize(path: str, mapping: dict | None = None) -> list:
    """Return report lines. On success the last line is `WROTE <relpath>`."""
    if not path:
        return ["Error: no path provided"]
    if not os.path.isfile(path):
        return [f"Error: file not found: {path}"]

    try:
        with open(path, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            header = reader.fieldnames or []
            rows = list(reader)
    except (OSError, csv.Error) as e:
        return [f"Error: cannot read CSV ({type(e).__name__}: {e})"]

    colmap = _build_colmap(header, mapping or {})
    produced = set(colmap.values())
    missing = [c for c in REQUIRED if c not in produced]
    if missing:
        return [f"Error: cannot fill required columns {missing} from source "
                f"columns {header}. Pass an explicit `mapping`, e.g. "
                f'{{"mapping":{{"日期":"timestamps","收盘":"close"}}}}.']

    # Re-key each row to standard columns, keep only standard ones present.
    out_cols = [c for c in _STANDARD if c in produced]
    std_rows = []
    for r in rows:
        std = {}
        for src, dst in colmap.items():
            if dst in out_cols:
                std[dst] = r.get(src, "")
        std_rows.append(std)

    # Sort ascending by timestamps (parse for ordering; keep original strings).
    std_rows.sort(key=lambda x: (_parse_ts(x.get("timestamps", "")) or _parse_ts("1900-01-01")))

    data_dir = _data_dir()
    out_dir = os.path.join(data_dir, "processed")
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(path))[0]
    out_path = os.path.join(out_dir, f"{stem}_kronos.csv")
    try:
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=out_cols)
            w.writeheader()
            w.writerows(std_rows)
    except OSError as e:
        return [f"Error: cannot write output ({e})"]

    rel = os.path.relpath(out_path, data_dir)
    return [f"OK normalized {len(std_rows)} rows to standard format "
            f"(columns {out_cols}).",
            f"WROTE {rel}"]
