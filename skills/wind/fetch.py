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
import json
import os
import sys

SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(SKILL_DIR))
# Prefer MANO_ALTO_DATA (set by the skill runner) so this works even when the
# skill is installed outside the repo (an uploaded copy in ~/.mano-alto/skills/);
# fall back to the in-repo layout when run standalone.
DATA_DIR = os.environ.get("MANO_ALTO_DATA") or os.path.join(PROJECT_ROOT, "data")
WIND_DIR = os.path.join(DATA_DIR, "wind")

WIND_MODE = os.environ.get("WIND_MODE", "mock")

# Action table. Each entry describes where its files live and how they are named.
#   layout: "per_code" | "prefix" | "single"
#   subdir: directory under data/wind/
#   suffix: filename suffix for per_code / single
#   label : human label in the OK line
ACTIONS = {
    # ---- lookup ----
    "resolve":          {"layout": "lookup",   "subdir": "",          "suffix": "",               "label": "name/code resolve"},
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


# ===================== name <-> code validation =====================
# Codes are unreliable when produced by an LLM (it mis-remembers obscure tickers).
# A fetch is allowed ONLY when the caller's (name, code) pair EXACTLY matches the
# securities master table — name must be the canonical full name AND code must
# match. This strict rule forces callers onto the verified path instead of relying
# on remembered abbreviations/codes.
#
# When a pair is rejected, we still help: we partial-match the given name to
# canonical names and echo the suggestion(s) — the exact name + correct code — so
# the caller can re-issue correctly on the next turn (no guessing required).

_SECURITIES_CSV = os.path.join(WIND_DIR, "securities.csv")


def _load_securities() -> dict:
    """Return {name: code} from securities.csv (empty if missing)."""
    table = {}
    if not os.path.isfile(_SECURITIES_CSV):
        return table
    with open(_SECURITIES_CSV, "r", encoding="utf-8") as f:
        next(f, None)  # header
        for line in f:
            parts = line.rstrip("\n").split(",")
            if len(parts) >= 2:
                code, name = parts[0].strip(), parts[1].strip()
                if code and name:
                    table[name] = code
    return table


def _suggest(name: str, table: dict) -> list:
    """Partial-match a (possibly abbreviated) name to canonical entries.

    Returns a list of "规范名/代码" suggestion strings. Used only to help a
    rejected caller correct itself — never to auto-select a fetch target.
    """
    hits = [(cn, cc) for cn, cc in table.items()
            if name and (name in cn or cn in name)]
    return [f"{cn}/{cc}" for cn, cc in hits]


def resolve(query: str) -> list:
    """Look up securities by partial/full name OR code. Pure query, no side effect.

    This is the model's best move when unsure of a code: it returns all candidate
    "规范全称 / 代码" matches, which can then be used as exact (name, code) pairs
    for a fetch. Matching is permissive (substring on name; exact/substring on code).
    """
    table = _load_securities()              # {name: code}
    q = (query or "").strip()
    if not q:
        return ["Error: resolve needs a non-empty query (name or code)."]
    hits = []
    for cn, cc in table.items():
        if q in cn or cn in q or q.upper() in cc.upper():
            hits.append(f"{cn} / {cc}")
    if not hits:
        return [f"NO MATCH for '{q}'. Not in the securities table — check spelling, "
                f"or confirm the stock with the user."]
    return hits


def validate_pairs(pairs: list) -> tuple[list, list]:
    """Validate (name, code) pairs against the securities table (STRICT exact match).

    Returns (verified_codes, errors). A pair passes only if the table maps that
    EXACT canonical name to that EXACT code. Otherwise it is rejected and, when
    possible, the correct canonical name + code is suggested for retry.
    """
    table = _load_securities()
    verified: list = []
    errors: list = []
    for p in pairs:
        name = (p.get("name") or "").strip()
        code = (p.get("code") or "").strip()
        if not name or not code:
            errors.append(f"REJECT: each item needs both name and code (got name='{name}', code='{code}')")
            continue
        true_code = table.get(name)            # exact (full-name) lookup
        if true_code == code:
            verified.append(code)              # name AND code both match -> fetch
            continue
        # Rejected: build a helpful suggestion via partial match.
        if true_code is not None:
            # Exact name known but code wrong.
            errors.append(f"REJECT '{name}': code '{code}' does not match. "
                          f"Correct: name='{name}', code={true_code}. Re-issue with that.")
        else:
            sugg = _suggest(name, table)
            if len(sugg) == 1:
                cn, cc = sugg[0].split("/")
                errors.append(f"REJECT '{name}': not a canonical name. Did you mean "
                              f"name='{cn}', code={cc}? Re-issue with the exact name and code.")
            elif len(sugg) > 1:
                errors.append(f"REJECT '{name}': ambiguous, matches {sugg}. "
                              f"Re-issue with one exact canonical name and its code.")
            else:
                errors.append(f"REJECT '{name}': no match in securities table "
                              f"(partial match found nothing either). Use action=resolve "
                              f"to search, grep wind/securities.csv, or confirm the name "
                              f"with the user.")
    return verified, errors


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
            out.append(
                f"MISS {code} {spec['label']}: no mock data for this stock. "
                f"Only a limited set of stocks has mock data in this demo "
                f"(currently the 白酒 names: 600519.SH/000858.SZ/002304.SZ). "
                f"Do NOT retry other actions for {code} — they will all MISS. "
                f"Tell the user this stock has no data available."
            )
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
    ap.add_argument("--pairs", default="",
                    help='JSON list of {"name","code"} pairs, e.g. '
                         '[{"name":"贵州茅台","code":"600519.SH"}]. '
                         "Each pair is verified against securities.csv before fetching.")
    ap.add_argument("--query", default="",
                    help="for action=resolve: a partial/full name or code to look up")
    args = ap.parse_args()

    spec = ACTIONS[args.action]

    # 'resolve' is a pure lookup: return candidate name/code matches.
    if spec["layout"] == "lookup":
        lines = resolve(args.query)
        print("\n".join(lines))
        if lines and all(l.startswith(("NO MATCH", "Error")) for l in lines):
            sys.exit(1)
        return

    # 'single' actions (realtime, fundamentals) need no codes -> no validation.
    if spec["layout"] == "single":
        runner = run_real if WIND_MODE == "real" else run_mock
        lines = runner(args.action, [])
        print("\n".join(lines))
        if lines and all(l.startswith(("MISS", "Error")) for l in lines):
            sys.exit(1)
        return

    # All other actions require verified (name, code) pairs.
    try:
        pairs = json.loads(args.pairs) if args.pairs else []
    except json.JSONDecodeError:
        print("Error: --pairs must be valid JSON")
        sys.exit(1)
    if not pairs:
        print('Error: action needs --pairs, e.g. [{"name":"贵州茅台","code":"600519.SH"}]')
        sys.exit(1)

    codes, errors = validate_pairs(pairs)
    out_lines = list(errors)
    if codes:
        runner = run_real if WIND_MODE == "real" else run_mock
        out_lines += runner(args.action, codes)

    print("\n".join(out_lines))
    # Fail the process only if nothing succeeded.
    if not codes or all(l.startswith(("MISS", "Error", "REJECT")) for l in out_lines):
        sys.exit(1)


if __name__ == "__main__":
    main()
