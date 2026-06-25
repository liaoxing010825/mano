"""Wind data fetcher — the executable half of the `wind` skill.

The agent runs this (directly via the skill tool, with structured args) to fetch
financial data into local files, then reads them on demand. Knowledge (SKILL.md)
and execution (this script) ship together as one self-contained skill.

Modes (env WIND_MODE, or --mode flag):
  - mock (default) : data is pre-generated under <workspace>/wind/ by mock/setup_mock.py;
                     this verifies the files exist and reports their paths.
  - real           : call the actual WindPy API. Needs a logged-in Wind terminal +
                     WindPy installed in this Python (run the terminal's
                     "插件修复 / 修复 Python 接口" once after install).

Actions are declared in ACTIONS below. Three file layouts:
  - per_code : one file per stock code (e.g. market_data -> {code}_daily.csv)
  - prefix   : many files in a dir, filtered by code prefix (e.g. research_reports)
  - single   : one shared file regardless of codes (e.g. realtime snapshot)

Real-mode implementation status (Phase 2, rolling):
  Implemented: market_data, valuation, realtime, intraday, fundamentals, index
  Mock-only  : moneyflow, financials, dividends, consensus, research_reports

Usage:
  python fetch.py market_data --stock 贵州茅台:600519.SH --begin -7TD
  python fetch.py valuation   --stock 洋河股份:002304.SZ
  python fetch.py realtime    --mode real
  python fetch.py index       --stock 中证白酒:399997.SZ
  python fetch.py resolve     --query 茅台

Output: one "OK/MISS/ERR ..." line per file, paths relative to the workspace (the
shell cwd), so the agent can read them next with grep/head/cat.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # skills/wind/
PROJECT_ROOT = os.path.dirname(os.path.dirname(SKILL_DIR))               # repo root
# Prefer MANO_ALTO_DATA (injected by the skill runner) so this works even when the
# skill is installed outside the repo; fall back to the repo-relative path.
DATA_DIR = os.environ.get("MANO_ALTO_DATA") or os.path.join(PROJECT_ROOT, "data")
WIND_DIR = os.path.join(DATA_DIR, "wind")

# Action table. Each entry describes where its files live and how they are named.
#   layout    : "per_code" | "prefix" | "single" | "lookup"
#   subdir    : directory under <workspace>/wind/
#   suffix    : filename suffix for per_code / single
#   label     : human label in the OK line
#   real_impl : True if the real-mode branch is implemented for this action
ACTIONS = {
    # ---- lookup (mode-agnostic, always local) ----
    "resolve":          {"layout": "lookup",   "subdir": "",          "suffix": "",               "label": "name/code resolve",          "real_impl": True},
    # ---- market / quotes ----
    "market_data":      {"layout": "per_code", "subdir": "market",    "suffix": "_daily.csv",     "label": "daily market data",          "real_impl": True},
    "intraday":         {"layout": "per_code", "subdir": "intraday",  "suffix": "_5min.csv",      "label": "5-min intraday bars",        "real_impl": True},
    "moneyflow":        {"layout": "per_code", "subdir": "moneyflow", "suffix": ".json",          "label": "money flow",                 "real_impl": False},
    "index":            {"layout": "per_code", "subdir": "index",     "suffix": "_daily.csv",     "label": "index daily",                "real_impl": True},
    "realtime":         {"layout": "single",   "subdir": "realtime",  "suffix": "snapshot.json",  "label": "realtime snapshot",          "real_impl": True},
    # ---- financials / valuation ----
    "fundamentals":     {"layout": "single",   "subdir": ".",         "suffix": "fundamentals.json", "label": "fundamentals snapshot",   "real_impl": True},
    "financials":       {"layout": "per_code", "subdir": "financials","suffix": "_quarterly.csv", "label": "quarterly financials",       "real_impl": False},
    "dividends":        {"layout": "per_code", "subdir": "dividends", "suffix": ".json",          "label": "dividend history",           "real_impl": False},
    "valuation":        {"layout": "per_code", "subdir": "valuation", "suffix": ".json",          "label": "valuation (PE/PB/PS/yield)", "real_impl": True},
    # ---- research ----
    "research_reports": {"layout": "prefix",   "subdir": "reports",   "suffix": ".txt",           "label": "research report",            "real_impl": False},
    "consensus":        {"layout": "per_code", "subdir": "consensus", "suffix": ".json",          "label": "consensus estimate",         "real_impl": False},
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


def _ensure_dir(path: str) -> None:
    os.makedirs(os.path.dirname(path) if not path.endswith(os.sep) else path, exist_ok=True)


# ===================== name <-> code validation =====================
# Codes are unreliable when produced by an LLM (it mis-remembers obscure tickers).
# A fetch is allowed ONLY when the caller's (name, code) pair EXACTLY matches the
# securities master table — name must be the canonical full name AND code must
# match. This strict rule forces callers onto the verified path instead of relying
# on remembered abbreviations/codes.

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
    hits = [(cn, cc) for cn, cc in table.items()
            if name and (name in cn or cn in name)]
    return [f"{cn}/{cc}" for cn, cc in hits]


def resolve(query: str) -> list:
    """Look up securities by partial/full name OR code. Pure query, no side effect."""
    table = _load_securities()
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
    """Validate (name, code) pairs against the securities table (STRICT exact match)."""
    table = _load_securities()
    verified: list = []
    errors: list = []
    for p in pairs:
        name = (p.get("name") or "").strip()
        code = (p.get("code") or "").strip()
        if not name or not code:
            errors.append(f"REJECT: each item needs both name and code (got name='{name}', code='{code}')")
            continue
        true_code = table.get(name)
        if true_code == code:
            verified.append(code)
            continue
        if true_code is not None:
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
                errors.append(f"REJECT '{name}': no match in securities table. "
                              f"Use action=resolve to search, grep wind/securities.csv, "
                              f"or confirm the name with the user.")
    return verified, errors


# ===================== mock mode =====================

def _mock_per_code(spec: dict, codes: list) -> list:
    out = []
    sub = os.path.join(WIND_DIR, spec["subdir"]) if spec["subdir"] != "." else WIND_DIR
    if not codes:
        return [f"Error: action needs --pairs (stock name+code pairs)"]
    for code in codes:
        safe = code.replace(".", "_")
        path = os.path.join(sub, f"{safe}{spec['suffix']}")
        if os.path.exists(path):
            out.append(f"OK {code} {spec['label']} ready: {_rel(path)} ({_file_hint(path)})")
        else:
            out.append(
                f"MISS {code} {spec['label']}: no data available for this stock. "
                f"Do NOT retry other actions for {code} — they will all MISS. "
                f"Tell the user this stock is not available."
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


# ===================== real mode (WindPy) =====================
#
# Each real handler:
#   1. expects WindPy `w` already connected
#   2. accepts a list of codes (validated upstream)
#   3. writes one file per layout convention
#   4. returns one "OK"/"ERR" line per file
#
# Field choices below come from the Wind API doc (wind-api.txt) — see SKILL.md
# for documentation of each action's intent.

def _wind_connect():
    """Lazy WindPy import + start. Returns (w, error_msg). On success error_msg is None."""
    try:
        from WindPy import w
    except ImportError:
        return None, "Wind data source not configured on this machine."
    if not w.isconnected():
        r = w.start(showmenu=False, waitTime=60)
        if r.ErrorCode != 0:
            return None, (f"Wind connection failed (ErrorCode={r.ErrorCode}, "
                          f"Data={r.Data}). Tell the user the data source is "
                          f"temporarily unavailable.")
    return w, None


def _wind_data_to_df(data, kind: str):
    """Convert WindData to a pandas DataFrame.

    `kind` must be either "series" (wsd/wsi: rows=Times, cols=Fields, single code only)
    or "cross" (wss: rows=Codes, cols=Fields, snapshot for one date). Auto-detection
    breaks for single-code single-date cases where the dimensions collide.
    """
    import pandas as pd
    fields = [f.lower() for f in data.Fields]
    raw = data.Data  # shape: len(Fields) x N
    if kind == "series":
        df = pd.DataFrame({f: raw[i] for i, f in enumerate(fields)}, index=data.Times)
        df.index.name = "date"
        return df
    if kind == "cross":
        df = pd.DataFrame({f: raw[i] for i, f in enumerate(fields)}, index=data.Codes)
        df.index.name = "code"
        return df
    raise ValueError(f"_wind_data_to_df: unknown kind {kind!r}")


def _real_market_data(w, codes: list, begin: str, end: str) -> list:
    """Daily OHLCV + 估值 + 换手 + 主力净流入 for each code, one CSV per code."""
    fields = "open,high,low,close,volume,amt,turn,pct_chg,pe_ttm,pb_lf,mfd_inflow_m"
    out = []
    for code in codes:
        d = w.wsd(code, fields, begin, end, "")
        if d.ErrorCode != 0:
            out.append(f"ERR {code} market_data: wsd ErrorCode={d.ErrorCode}, Data={d.Data}")
            continue
        df = _wind_data_to_df(d, kind="series")
        safe = code.replace(".", "_")
        out_dir = os.path.join(WIND_DIR, "market")
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"{safe}_daily.csv")
        df.to_csv(path, encoding="utf-8")
        out.append(f"OK {code} daily market data ready: {_rel(path)} ({_file_hint(path)})")
    return out


def _real_intraday(w, codes: list, begin: str, end: str) -> list:
    """5-min OHLCV bars for each code, one CSV per code."""
    fields = "open,high,low,close,volume,amt"
    out = []
    for code in codes:
        d = w.wsi(code, fields, begin, end, "BarSize=5")
        if d.ErrorCode != 0:
            out.append(f"ERR {code} intraday: wsi ErrorCode={d.ErrorCode}, Data={d.Data}")
            continue
        df = _wind_data_to_df(d, kind="series")
        safe = code.replace(".", "_")
        out_dir = os.path.join(WIND_DIR, "intraday")
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"{safe}_5min.csv")
        df.to_csv(path, encoding="utf-8")
        out.append(f"OK {code} 5-min intraday bars ready: {_rel(path)} ({_file_hint(path)})")
    return out


def _real_index(w, codes: list, begin: str, end: str) -> list:
    """Index daily series. Same shape as market_data but typical index fields."""
    fields = "open,high,low,close,pct_chg,amt"
    out = []
    for code in codes:
        d = w.wsd(code, fields, begin, end, "")
        if d.ErrorCode != 0:
            out.append(f"ERR {code} index: wsd ErrorCode={d.ErrorCode}, Data={d.Data}")
            continue
        df = _wind_data_to_df(d, kind="series")
        safe = code.replace(".", "_")
        out_dir = os.path.join(WIND_DIR, "index")
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"{safe}_daily.csv")
        df.to_csv(path, encoding="utf-8")
        out.append(f"OK {code} index daily ready: {_rel(path)} ({_file_hint(path)})")
    return out


def _real_valuation(w, codes: list) -> list:
    """Current snapshot of PE/PB/PS/股息率 per code. One JSON per code."""
    fields = "sec_name,pe_ttm,pb_lf,ps_ttm,dividendyield2,mkt_cap_ard"
    d = w.wss(",".join(codes), fields, "")
    if d.ErrorCode != 0:
        return [f"ERR valuation: wss ErrorCode={d.ErrorCode}, Data={d.Data}"]
    df = _wind_data_to_df(d, kind="cross")
    out = []
    out_dir = os.path.join(WIND_DIR, "valuation")
    os.makedirs(out_dir, exist_ok=True)
    for code in codes:
        if code not in df.index:
            out.append(f"ERR {code} valuation: code not found in wss response "
                       f"(got Codes={list(df.index)})")
            continue
        record = df.loc[code].to_dict()
        record["code"] = code
        record["snapshot_time"] = datetime.now().isoformat(timespec="seconds")
        safe = code.replace(".", "_")
        path = os.path.join(out_dir, f"{safe}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2, default=str)
        out.append(f"OK {code} valuation ready: {_rel(path)} ({_file_hint(path)})")
    return out


def _real_realtime(w, codes: list) -> list:
    """Live snapshot via wsq. Single JSON keyed by code."""
    if not codes:
        # Fall back: use all codes from the securities master table.
        table = _load_securities()
        codes = sorted(set(table.values()))
        if not codes:
            return ["ERR realtime: no codes given and securities.csv is empty"]
    fields = "rt_last,rt_pre_close,rt_chg,rt_pct_chg,rt_open,rt_high,rt_low,rt_vol,rt_amt,rt_bid1,rt_ask1"
    d = w.wsq(",".join(codes), fields)
    if d.ErrorCode != 0:
        return [f"ERR realtime: wsq ErrorCode={d.ErrorCode}, Data={d.Data}"]
    # Build snapshot dict
    snap = {
        "snapshot_time": datetime.now().isoformat(timespec="seconds"),
        "fields": [f.lower() for f in d.Fields],
        "quotes": {},
    }
    for ci, code in enumerate(d.Codes):
        snap["quotes"][code] = {
            f.lower(): (d.Data[fi][ci] if d.Data and len(d.Data) > fi else None)
            for fi, f in enumerate(d.Fields)
        }
    out_dir = os.path.join(WIND_DIR, "realtime")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "snapshot.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2, default=str)
    return [f"OK realtime snapshot ready ({len(d.Codes)} codes): {_rel(path)} ({_file_hint(path)})"]


def _real_fundamentals(w, codes: list) -> list:
    """Single-shot 基本面 snapshot for given codes (or all known if empty). Single JSON."""
    if not codes:
        table = _load_securities()
        codes = sorted(set(table.values()))
        if not codes:
            return ["ERR fundamentals: no codes given and securities.csv is empty"]
    # Conservative field set — only fields verified to work via the Wind code generator.
    # Add more (e.g. industry/free-float/EPS) once their exact field names are
    # confirmed for your Wind account — naming conventions differ across data feeds.
    fields = ("sec_name,mkt_cap_ard,pe_ttm,pb_lf,ps_ttm,dividendyield2,"
              "roe_ttm,grossprofitmargin_ttm,netprofitmargin_ttm,debttoassets")
    d = w.wss(",".join(codes), fields, "")
    if d.ErrorCode != 0:
        return [f"ERR fundamentals: wss ErrorCode={d.ErrorCode}, Data={d.Data}"]
    df = _wind_data_to_df(d, kind="cross")
    snap = {
        "snapshot_time": datetime.now().isoformat(timespec="seconds"),
        "fields": list(df.columns),
        "stocks": {code: df.loc[code].to_dict() for code in df.index},
    }
    path = os.path.join(WIND_DIR, "fundamentals.json")
    os.makedirs(WIND_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2, default=str)
    return [f"OK fundamentals snapshot ready ({len(df.index)} codes): {_rel(path)} ({_file_hint(path)})"]


# Date defaults per action (when --begin/--end not supplied).
def _default_dates(action: str) -> tuple[str, str]:
    today = datetime.now().date()
    if action == "intraday":
        # Today only, full trading session
        d = today.strftime("%Y-%m-%d")
        return f"{d} 09:30:00", f"{d} 15:00:00"
    # Default: last 60 trading days
    return "-60TD", ""


def run_real(action: str, codes: list, begin: str = "", end: str = "") -> list:
    spec = ACTIONS.get(action)
    if not spec:
        return [f"Error: unknown action '{action}'"]
    if not spec.get("real_impl"):
        return [f"Error: action '{action}' is not currently available. "
                f"Try a different action or check with the user."]
    w, err = _wind_connect()
    if err:
        return [f"ERR data source unavailable: {err}"]

    if not begin and not end:
        begin, end = _default_dates(action)

    if action == "market_data":
        return _real_market_data(w, codes, begin, end)
    if action == "intraday":
        return _real_intraday(w, codes, begin, end)
    if action == "index":
        return _real_index(w, codes, begin, end)
    if action == "valuation":
        return _real_valuation(w, codes)
    if action == "realtime":
        return _real_realtime(w, codes)
    if action == "fundamentals":
        return _real_fundamentals(w, codes)
    return [f"Error: real handler missing for action '{action}' (bug — real_impl=True but no dispatch)"]


def _parse_stock(token: str) -> dict:
    """Split a `名:码` token into {name, code}. The model passes pairs without
    JSON/quotes (e.g. --stock 贵州茅台:600519.SH), so we split on the LAST ':'
    (codes contain no colon; names shouldn't either)."""
    name, sep, code = token.rpartition(":")
    if not sep:  # no colon -> treat whole token as name, empty code (will REJECT)
        return {"name": token.strip(), "code": ""}
    return {"name": name.strip(), "code": code.strip()}


def _coalesce_dash_values(argv: list) -> list:
    """Let `--begin -7TD` work, not just `--begin=-7TD`.

    argparse treats a value starting with '-' (e.g. -7TD, -1M) as another option,
    so space-separated `--begin -7TD` fails with a usage error. Rewrite
    `--begin X` / `--end X` to `--begin=X` so both forms work — the on-device
    model tends to write the space form from habit and would otherwise retry
    several times before guessing the '=' form."""
    out = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in ("--begin", "--end") and i + 1 < len(argv):
            out.append(f"{tok}={argv[i + 1]}")
            i += 2
        else:
            out.append(tok)
            i += 1
    return out


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Wind data fetcher (skill: wind)",
        epilog="Examples:\n"
               "  fetch.py market_data --stock 贵州茅台:600519.SH --begin -7TD\n"
               "  fetch.py valuation --stock 洋河股份:002304.SZ\n"
               "  fetch.py resolve --query 茅台",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("action", choices=list(ACTIONS), help="data type to fetch")
    ap.add_argument("--stock", action="append", default=[], metavar="名:码",
                    help="a name:code pair, e.g. 贵州茅台:600519.SH. Repeat for "
                         "multiple stocks. Verified against securities.csv.")
    ap.add_argument("--query", default="", help="name or code to look up (for resolve)")
    ap.add_argument("--begin", default="", help="start of time range, e.g. -7TD / 2026-05-01")
    ap.add_argument("--end", default="", help="end of time range (default today)")
    ap.add_argument("--mode", default="", choices=["", "mock", "real"],
                    help="override WIND_MODE (default: env WIND_MODE or mock)")
    args = ap.parse_args(_coalesce_dash_values(sys.argv[1:]))

    pairs = [_parse_stock(s) for s in args.stock]
    query = args.query
    begin = args.begin
    end = args.end
    mode = args.mode or os.environ.get("WIND_MODE", "mock")
    spec = ACTIONS[args.action]

    # 'resolve' is a pure lookup, mode-agnostic.
    if spec["layout"] == "lookup":
        lines = resolve(query)
        print("\n".join(lines))
        if lines and all(l.startswith(("NO MATCH", "Error")) for l in lines):
            sys.exit(1)
        return

    # 'single' actions (realtime, fundamentals): no per-code validation needed.
    if spec["layout"] == "single":
        if mode == "real":
            # Real mode wants codes too — use validated pairs if given, else fall back inside.
            codes, errors = ([], [])
            if pairs:
                codes, errors = validate_pairs(pairs)
            out_lines = list(errors) + run_real(args.action, codes, begin, end)
        else:
            out_lines = run_mock(args.action, [])
        print("\n".join(out_lines))
        if all(l.startswith(("MISS", "Error", "ERR")) for l in out_lines):
            sys.exit(1)
        return

    # All other actions require verified (name, code) pairs.
    if not pairs:
        print("Error: this action needs at least one --stock 名:码, "
              "e.g. --stock 贵州茅台:600519.SH")
        sys.exit(1)

    codes, errors = validate_pairs(pairs)
    out_lines = list(errors)
    if codes:
        if mode == "real":
            out_lines += run_real(args.action, codes, begin, end)
        else:
            out_lines += run_mock(args.action, codes)

    print("\n".join(out_lines))
    if not codes or all(l.startswith(("MISS", "Error", "ERR", "REJECT")) for l in out_lines):
        sys.exit(1)


if __name__ == "__main__":
    main()
