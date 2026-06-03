"""Wind data fetcher — the executable half of the `wind` skill.

The agent runs this (directly via the skill tool, with structured args) to fetch
financial data into local files, then reads them on demand. Knowledge (SKILL.md)
and execution (this script) ship together as one self-contained skill.

Modes (env WIND_MODE):
  - mock (default) : data is pre-generated under data/wind/ by mock/setup_mock.py;
                     this verifies the files exist and reports their paths.
  - real           : call the actual WindPy API (Phase 2; needs a Wind terminal).

Actions are declared in ACTIONS below. Three file layouts:
  - per_code : one file per stock code (e.g. market_data -> {code}_daily.csv)
  - prefix   : many files in a dir, filtered by code prefix (e.g. research_reports)
  - single   : one shared file regardless of codes (e.g. realtime snapshot)

Usage:
  python3 fetch.py --action market_data --codes 600519.SH 000858.SZ
  python3 fetch.py --action valuation   --codes 600519.SH
  python3 fetch.py --action realtime
  python3 fetch.py --action index       --codes 399997.SZ

Output: one "OK/MISS ..." line per file, paths relative to data/ (the shell cwd),
so the agent can read them next with grep/head/cat.
"""
import argparse
import os
import sys

SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(SKILL_DIR))
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
WIND_DIR = os.path.join(DATA_DIR, "wind")

WIND_MODE = os.environ.get("WIND_MODE", "mock")

# Action table. Each entry describes where its files live and how they are named.
#   layout: "per_code" | "prefix" | "single"
#   subdir: directory under data/wind/
#   suffix: filename suffix for per_code / single
#   label : human label in the OK line
ACTIONS = {
    # ---- market / quotes ----
    "market_data":      {"layout": "per_code", "subdir": "market",     "suffix": "_daily.csv",     "label": "daily market data"},
    "intraday":         {"layout": "per_code", "subdir": "intraday",   "suffix": "_5min.csv",      "label": "5-min intraday bars"},
    "moneyflow":        {"layout": "per_code", "subdir": "moneyflow",  "suffix": ".json",          "label": "money flow"},
    "index":            {"layout": "per_code", "subdir": "index",      "suffix": "_daily.csv",     "label": "index daily"},
    "realtime":         {"layout": "single",   "subdir": "realtime",   "suffix": "snapshot.json",  "label": "realtime snapshot"},
    # ---- financials / valuation ----
    "fundamentals":     {"layout": "single",   "subdir": ".",          "suffix": "fundamentals.json", "label": "fundamentals snapshot"},
    "financials":       {"layout": "per_code", "subdir": "financials", "suffix": "_quarterly.csv", "label": "quarterly financials"},
    "dividends":        {"layout": "per_code", "subdir": "dividends",  "suffix": ".json",          "label": "dividend history"},
    "valuation":        {"layout": "per_code", "subdir": "valuation",  "suffix": ".json",          "label": "valuation (PE/PB percentile)"},
    # ---- research ----
    "research_reports": {"layout": "prefix",   "subdir": "reports",    "suffix": ".txt",           "label": "research report"},
    "consensus":        {"layout": "per_code", "subdir": "consensus",  "suffix": ".json",          "label": "consensus estimate"},
}


def _rel(path: str) -> str:
    return os.path.relpath(path, DATA_DIR)


def _file_hint(path: str) -> str:
    size = os.path.getsize(path)
    if path.endswith((".csv", ".txt")):
        with open(path, "r", encoding="utf-8") as f:
            lines = sum(1 for _ in f)
        return f"{lines} lines / {size} bytes"
    return f"{size} bytes"


# ===================== mock mode =====================

def _mock_per_code(spec: dict, codes: list) -> list:
    out = []
    sub = os.path.join(WIND_DIR, spec["subdir"]) if spec["subdir"] != "." else WIND_DIR
    if not codes:
        return [f"Error: action needs --codes (stock codes)"]
    for code in codes:
        safe = code.replace(".", "_")
        path = os.path.join(sub, f"{safe}{spec['suffix']}")
        if os.path.exists(path):
            out.append(f"OK {code} {spec['label']} ready: {_rel(path)} ({_file_hint(path)})")
        else:
            out.append(f"MISS {code} {spec['label']} not found")
    return out


def _mock_prefix(spec: dict, codes: list) -> list:
    sub = os.path.join(WIND_DIR, spec["subdir"])
    if not os.path.isdir(sub):
        return [f"MISS {spec['label']} directory does not exist"]
    prefixes = tuple(c.replace(".", "_") for c in codes) if codes else ()
    files = sorted(f for f in os.listdir(sub) if f.endswith(spec["suffix"]))
    if prefixes:
        files = [f for f in files if f.startswith(prefixes)]
    if not files:
        return [f"MISS no matching {spec['label']} found"]
    return [f"OK {spec['label']} ready: {_rel(os.path.join(sub, f))} "
            f"({_file_hint(os.path.join(sub, f))})" for f in files]


def _mock_single(spec: dict, codes: list) -> list:
    sub = os.path.join(WIND_DIR, spec["subdir"]) if spec["subdir"] != "." else WIND_DIR
    path = os.path.join(sub, spec["suffix"])
    if os.path.exists(path):
        return [f"OK {spec['label']} ready: {_rel(path)} ({_file_hint(path)})"]
    return [f"MISS {spec['label']} not found"]


def run_mock(action: str, codes: list) -> list:
    spec = ACTIONS.get(action)
    if not spec:
        return [f"Error: unknown action '{action}'. Valid: {', '.join(ACTIONS)}"]
    if spec["layout"] == "per_code":
        return _mock_per_code(spec, codes)
    if spec["layout"] == "prefix":
        return _mock_prefix(spec, codes)
    return _mock_single(spec, codes)


# ===================== real mode (Phase 2) =====================

def run_real(action: str, codes: list) -> list:
    """Call the real WindPy API and write files to data/wind/.

    Phase 2 implementation. Per action this maps to wsd/wss/wsi/wsq/edb; see
    SKILL.md for the exact field lists and API behind each action.
    """
    try:
        from WindPy import w  # noqa: F401
    except ImportError:
        return ["Error: WindPy not available. Set WIND_MODE=mock, or run on a "
                "machine with the Wind terminal + WindPy installed."]
    # TODO(phase2): dispatch per action to w.wsd/wss/wsi/wsq/edb with usedf=True,
    #               then df.to_csv / json.dump into the same paths as mock layout.
    return [f"Error: real WindPy fetch for '{action}' not implemented yet (Phase 2)."]


def main() -> None:
    ap = argparse.ArgumentParser(description="Wind data fetcher (skill: wind)")
    ap.add_argument("--action", required=True, choices=list(ACTIONS),
                    help="data type to fetch")
    ap.add_argument("--codes", nargs="*", default=[],
                    help="stock/index codes, e.g. 600519.SH 000858.SZ")
    args = ap.parse_args()

    runner = run_real if WIND_MODE == "real" else run_mock
    lines = runner(args.action, args.codes)
    print("\n".join(lines))
    if lines and all(l.startswith(("MISS", "Error")) for l in lines):
        sys.exit(1)


if __name__ == "__main__":
    main()
