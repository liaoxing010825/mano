"""kronos skill — check: validate a CSV against the Kronos standard OHLCV format.

Pure stdlib (the agent's python has no pandas). Reports whether the file is ready
for `predict`, and if not, exactly what is wrong so the caller can `normalize` it.

Standard format (the contract, independent of any data source):
    columns: timestamps, open, high, low, close, volume [, amount]
    - timestamps parseable as a date/datetime
    - OHLCV numeric
    - rows sorted ascending by timestamps
"""
import csv
import os

REQUIRED = ["timestamps", "open", "high", "low", "close", "volume"]
OPTIONAL = ["amount"]
_MIN_ROWS = 2


def _parse_ts(s: str):
    """Best-effort date parse using stdlib only. Returns a datetime or None."""
    from datetime import datetime
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d", "%Y%m%d",
                "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def check(path: str) -> list:
    """Return a list of report lines. First line starts with OK or PROBLEM."""
    if not path:
        return ["PROBLEM: no path provided"]
    if not os.path.isfile(path):
        return [f"PROBLEM: file not found: {path}"]

    try:
        with open(path, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            header = reader.fieldnames or []
            rows = list(reader)
    except (OSError, csv.Error) as e:
        return [f"PROBLEM: cannot read CSV ({type(e).__name__}: {e})"]

    problems = []
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        problems.append(
            f"missing required columns {missing} (have {header}); "
            f"run normalize to map them")
    # Without the required columns we cannot check values meaningfully.
    if not missing:
        if len(rows) < _MIN_ROWS:
            problems.append(f"only {len(rows)} data rows (need >= {_MIN_ROWS})")
        bad_ts, bad_num, n_ts = 0, 0, []
        for i, r in enumerate(rows):
            dt = _parse_ts(r.get("timestamps", ""))
            if dt is None:
                bad_ts += 1
            else:
                n_ts.append(dt)
            for c in ("open", "high", "low", "close", "volume"):
                try:
                    float(r.get(c, ""))
                except (TypeError, ValueError):
                    bad_num += 1
                    break
        if bad_ts:
            problems.append(f"{bad_ts} row(s) have an unparseable timestamps value")
        if bad_num:
            problems.append(f"{bad_num} row(s) have a non-numeric OHLCV value")
        if len(n_ts) >= 2 and any(n_ts[i] > n_ts[i + 1] for i in range(len(n_ts) - 1)):
            problems.append("rows are not sorted ascending by timestamps "
                            "(normalize will sort them)")

    if problems:
        return [f"PROBLEM: {path} is not in Kronos standard format:"] + \
               [f"  - {p}" for p in problems]
    has_amt = "amount" in header
    return [f"OK {path} is valid Kronos input: {len(rows)} rows, "
            f"columns {REQUIRED}{' + amount' if has_amt else ' (no amount)'}."]
