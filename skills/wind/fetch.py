"""Wind data fetcher — the executable half of the `wind` skill.

The agent reads SKILL.md, learns it should run this script, and executes it via
the shell tool. This keeps knowledge (SKILL.md) and execution (fetch.py) together
in one self-contained skill package.

Modes (env WIND_MODE):
  - mock (default) : data is pre-generated under data/wind/ by mock/setup_mock.py;
                     this script verifies the files exist and reports their paths.
  - real           : call the actual WindPy API (Phase 2; needs a Wind terminal).

Usage:
  python3 fetch.py --action market_data     --codes 600519.SH 000858.SZ
  python3 fetch.py --action research_reports --codes 002304.SH
  python3 fetch.py --action consensus        --codes 600519.SH

Output: one "OK/MISS ..." line per file, with paths relative to data/ (the shell
tool's cwd), so the agent can read them next with grep/head/cat.
"""
import argparse
import os
import sys

# Locate the project's data/ dir relative to this file:
# skills/wind/fetch.py -> project root is two levels up.
SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(SKILL_DIR))
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
WIND_DIR = os.path.join(DATA_DIR, "wind")

WIND_MODE = os.environ.get("WIND_MODE", "mock")


def _rel(path: str) -> str:
    """Path relative to data/, matching the shell tool's cwd."""
    return os.path.relpath(path, DATA_DIR)


def _file_hint(path: str) -> str:
    size = os.path.getsize(path)
    if path.endswith((".csv", ".txt")):
        with open(path, "r", encoding="utf-8") as f:
            lines = sum(1 for _ in f)
        return f"{lines} lines / {size} bytes"
    return f"{size} bytes"


# ===================== mock mode =====================

def _mock_market(codes: list) -> list:
    out = []
    for code in codes:
        safe = code.replace(".", "_")
        path = os.path.join(WIND_DIR, "market", f"{safe}_daily.csv")
        if os.path.exists(path):
            out.append(f"OK {code} market data ready: {_rel(path)} ({_file_hint(path)})")
        else:
            out.append(f"MISS {code} market data not found")
    return out


def _mock_reports(codes: list) -> list:
    report_dir = os.path.join(WIND_DIR, "reports")
    if not os.path.isdir(report_dir):
        return ["MISS research report directory does not exist"]
    prefixes = tuple(c.replace(".", "_") for c in codes) if codes else ()
    files = sorted(f for f in os.listdir(report_dir) if f.endswith(".txt"))
    if prefixes:
        files = [f for f in files if f.startswith(prefixes)]
    if not files:
        return ["MISS no matching research reports found"]
    return [f"OK report ready: {_rel(os.path.join(report_dir, f))} "
            f"({_file_hint(os.path.join(report_dir, f))})" for f in files]


def _mock_consensus(codes: list) -> list:
    out = []
    for code in codes:
        safe = code.replace(".", "_")
        path = os.path.join(WIND_DIR, "consensus", f"{safe}.json")
        if os.path.exists(path):
            out.append(f"OK {code} consensus ready: {_rel(path)} ({_file_hint(path)})")
        else:
            out.append(f"MISS {code} consensus not found")
    return out


def run_mock(action: str, codes: list) -> list:
    if action == "market_data":
        return _mock_market(codes)
    if action == "research_reports":
        return _mock_reports(codes)
    if action == "consensus":
        return _mock_consensus(codes)
    return [f"Error: unknown action '{action}'"]


# ===================== real mode (Phase 2) =====================

def run_real(action: str, codes: list) -> list:
    """Call the real WindPy API and write CSV/JSON to data/wind/.

    Phase 2 implementation. Kept thin and explicit so it's obvious what to fill
    in when a Wind terminal is available. See SKILL.md for the exact field lists.
    """
    try:
        from WindPy import w  # noqa: F401
    except ImportError:
        return ["Error: WindPy not available. Set WIND_MODE=mock, or run on a "
                "machine with the Wind terminal + WindPy installed."]
    # TODO(phase2): w.start(); w.wsd/wss(...) with usedf=True; df.to_csv(...).
    return ["Error: real WindPy fetch not implemented yet (Phase 2)."]


def main() -> None:
    ap = argparse.ArgumentParser(description="Wind data fetcher (skill: wind)")
    ap.add_argument("--action", required=True,
                    choices=["market_data", "research_reports", "consensus"])
    ap.add_argument("--codes", nargs="*", default=[],
                    help="stock codes, e.g. 600519.SH 000858.SZ")
    args = ap.parse_args()

    runner = run_real if WIND_MODE == "real" else run_mock
    lines = runner(args.action, args.codes)
    print("\n".join(lines))
    # Non-zero exit if every line failed, so the agent/shell sees the error.
    if lines and all(l.startswith(("MISS", "Error")) for l in lines):
        sys.exit(1)


if __name__ == "__main__":
    main()
