"""Bootstrap securities.csv from the Wind terminal.

The wind skill's `resolve` action and the name+code validation in `validate_pairs`
both consult `wind/securities.csv` under the workspace. That table must be comprehensive for
real-mode use — a 5-stock hand-bootstrap can't validate (or even discover) the
thousands of tickers an analyst might mention.

This script calls `w.wset("sectorconstituent")` for every A-share + a curated
list of mainstream indices, then writes them to securities.csv. Run once after
the Wind terminal is set up; re-run periodically (weekly is plenty) to pick up
new listings / renames / delistings.

Usage:
    python skills/wind/bootstrap_securities.py
    python skills/wind/bootstrap_securities.py --output /custom/path.csv
    python skills/wind/bootstrap_securities.py --include-hk

Output: CSV with header `code,name,industry`. Industry column is left empty
unless --include-industry is passed (slower; extra w.wss call per chunk).
"""
import argparse
import csv
import os
import sys
from datetime import datetime

# Default path mirrors fetch.py's _SECURITIES_CSV. Prefer MANO_ALTO_DATA (the
# workspace, injected by the skill runner) when set; else fall back to the legacy
# repo-relative path (scripts/ -> wind/ -> skills/ -> repo) for a bare standalone run.
_DATA_DIR = os.environ.get("MANO_ALTO_DATA") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "data",
)
_DEFAULT_OUTPUT = os.path.join(_DATA_DIR, "wind", "securities.csv")

# Mainstream A-share / HK indices people commonly mention by name.
# (code, name) — industry deliberately blank for indices.
_INDICES = [
    ("000001.SH", "上证指数"),
    ("000016.SH", "上证50"),
    ("000300.SH", "沪深300"),
    ("000905.SH", "中证500"),
    ("000852.SH", "中证1000"),
    ("000688.SH", "科创50"),
    ("399001.SZ", "深证成指"),
    ("399006.SZ", "创业板指"),
    ("399295.SZ", "创业板50"),
    ("399997.SZ", "中证白酒"),
    ("399986.SZ", "中证银行"),
    ("399975.SZ", "中证证券公司"),
    ("HSI.HI",    "恒生指数"),
    ("HSCEI.HI",  "恒生中国企业指数"),
    ("HSTECH.HI", "恒生科技指数"),
]

# Wind sector IDs
_SECTOR_A_SHARES = "a001010100000000"   # 全部 A 股
_SECTOR_HK_MAIN  = "a002010100000000"   # 港股主板（如启用 --include-hk）


def _fetch_sector(w, sector_id: str, date_str: str) -> list[tuple[str, str]]:
    """Return list of (wind_code, sec_name) for a Wind sector at date_str."""
    d = w.wset("sectorconstituent", f"date={date_str};sectorid={sector_id}")
    if d.ErrorCode != 0:
        raise RuntimeError(
            f"w.wset failed for sectorid={sector_id}: "
            f"ErrorCode={d.ErrorCode}, Data={d.Data}"
        )
    if not d.Data:
        return []
    code_idx = d.Fields.index("wind_code")
    name_idx = d.Fields.index("sec_name")
    n = len(d.Data[code_idx])
    return [(d.Data[code_idx][i], d.Data[name_idx][i]) for i in range(n)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--output", default=_DEFAULT_OUTPUT,
                    help=f"output CSV path (default: {_DEFAULT_OUTPUT})")
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"),
                    help="reference date YYYY-MM-DD (default: today)")
    ap.add_argument("--include-hk", action="store_true",
                    help="also pull Hong Kong main-board listings")
    args = ap.parse_args()

    try:
        from WindPy import w
    except ImportError:
        print("WindPy not installed. See memory wind-windpy-setup.md.", file=sys.stderr)
        return 1
    if not w.isconnected():
        r = w.start(showmenu=False, waitTime=60)
        if r.ErrorCode != 0:
            print(f"w.start() failed: ErrorCode={r.ErrorCode} Data={r.Data}", file=sys.stderr)
            return 1

    rows: list[tuple[str, str]] = []

    print(f"fetching A-shares (sectorid={_SECTOR_A_SHARES}, date={args.date})...")
    a = _fetch_sector(w, _SECTOR_A_SHARES, args.date)
    print(f"  got {len(a)} A-shares")
    rows += a

    if args.include_hk:
        print(f"fetching HK main board (sectorid={_SECTOR_HK_MAIN}, date={args.date})...")
        hk = _fetch_sector(w, _SECTOR_HK_MAIN, args.date)
        print(f"  got {len(hk)} HK listings")
        rows += hk

    print(f"adding {len(_INDICES)} mainstream indices")
    rows += _INDICES

    # De-duplicate by code (last wins; indices override if conflict, which is fine).
    seen: dict[str, str] = {}
    for code, name in rows:
        if code and name:
            seen[code] = name
    rows = sorted(seen.items())

    os.makedirs(os.path.dirname(args.output), exist_ok=True)
    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["code", "name", "industry"])
        for code, name in rows:
            writer.writerow([code, name, ""])

    print(f"wrote {len(rows)} rows -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
