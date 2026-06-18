"""filesearch.py — the executable half of the `file-search` skill (cross-platform).

Finds files by name, content (text *inside* PDFs/Word/Excel/…), type, or time, by
querying the OS's built-in file index — instant, and reads inside documents:
  - Windows: the WSearch index (the same one File Explorer uses), via the
    `Search.CollatorDSO` OLE DB provider through a short PowerShell ADODB snippet.
  - macOS: Spotlight, via `mdfind`.
Both ship with the OS and are already indexing the user's home — no install.

Platform specifics live HERE so the SKILL.md stays platform-neutral and the model
never writes mdfind/PowerShell itself. Output is one real, openable full path per
line (newest first), matching across platforms. Quote-free subcommand + flags CLI.

Subcommands:
  name    --query TERM [--ext pdf,docx] [--in DIR] [--days N] [--limit N]
  content --query TERM [--ext ...] [--in DIR] [--days N] [--limit N]   # full-text
  both    --query TERM ...                                             # name OR content
"""
# /// script
# requires-python = ">=3.10"
# ///
import argparse
import os
import subprocess
import sys

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"

# Windows console defaults to GBK on a Chinese locale, which can't encode CJK file
# paths -> UnicodeEncodeError on print. Force UTF-8 stdout/stderr. (The agent's
# shell tool already sets PYTHONUTF8=1; this makes the script robust standalone.)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


# ========================= Windows backend (Everything es + grep) =========
# Filename search -> Everything's `es` CLI: it indexes the NTFS MFT, so it's
# instant AND realtime (a just-created file is findable immediately — unlike the
# Windows Search index, which lags minutes on new files). es does NOT read file
# contents, so content search falls back to grep over the user's document dirs.

import glob as _glob

# Locate es.exe (winget install puts it under WinGet Packages; also try PATH).
def _find_es():
    import shutil
    p = shutil.which("es")
    if p:
        return p
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                        "Microsoft", "WinGet", "Packages")
    hits = _glob.glob(os.path.join(base, "voidtools.Everything.Cli*", "es.exe"))
    return hits[0] if hits else None


_ES = _find_es()


def _search_es(query, exts, in_dir, days, limit):
    """Filename search via Everything. Builds an es query string (term + ext: +
    folder + date:) and reads results from -export-txt (UTF-8, correct for CJK
    paths — es's stdout uses a codepage that mangles Chinese)."""
    import tempfile
    if not _ES:
        sys.stderr.write("Everything CLI (es.exe) not found — install voidtools."
                         "Everything.Cli (and the Everything app must be running).\n")
        return []
    terms = [query] if query else []
    if exts:
        terms.append("ext:" + ";".join(e.lstrip(".") for e in exts))
    if in_dir:
        terms.append(f'"{in_dir}"')   # a path fragment scopes es to that folder
    if days:
        terms.append(f"dm:last{int(days)}days")   # date-modified filter
    args = [_ES] + terms + ["-sort", "date-modified-descending", "-n", str(int(limit))]
    tmp = os.path.join(tempfile.gettempdir(), "es_filesearch_out.txt")
    try:
        subprocess.run(args + ["-export-txt", tmp], capture_output=True, timeout=30)
        with open(tmp, encoding="utf-8", errors="replace") as f:
            return [ln.strip() for ln in f if ln.strip()]
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"es search failed: {e}\n")
        return []
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# Default dirs to grep for CONTENT (es can't read contents). Skim the user's
# document-ish areas, not the whole disk. --in overrides this.
_CONTENT_DIRS = [
    os.path.join(os.path.expanduser("~"), d)
    for d in ("Documents", "Downloads", "Desktop")
]
_GREP_SKIP = ("node_modules", ".venv", ".git", "__pycache__", "site-packages",
              "cua-gym-sandbox")


def _search_grep_content(query, exts, in_dir, days, limit):
    """Content search via grep (es has no full-text). Recursive, case-insensitive,
    binary-skipping, pruning big dependency dirs. Returns matching file paths."""
    roots = [in_dir] if in_dir else [d for d in _CONTENT_DIRS if os.path.isdir(d)]
    inc = [f"--include=*.{e.lstrip('.')}" for e in exts] if exts else [
        f"--include=*.{e}" for e in
        ("txt", "md", "csv", "json", "yaml", "yml", "toml", "ini", "cfg",
         "env", "log", "py", "html", "xml")
    ]
    excl = [f"--exclude-dir={d}" for d in _GREP_SKIP]
    paths = []
    for root in roots:
        # -r recursive, -l names only, -i case-insensitive, -I skip binary.
        cmd = (["grep", "-rliI"] + inc + excl + ["--", query, root])
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
            for ln in r.stdout.splitlines():
                if ln.strip():
                    paths.append(ln.strip())
        except Exception as e:  # noqa: BLE001
            sys.stderr.write(f"grep failed in {root}: {e}\n")
    # newest first, capped
    def _mtime(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0.0
    if days:
        import time as _t
        cutoff = _t.time() - days * 86400
        paths = [p for p in paths if _mtime(p) >= cutoff]
    paths = sorted(set(paths), key=_mtime, reverse=True)
    return paths[:limit]


def _search_windows(mode, query, exts, in_dir, days, limit):
    """name -> Everything (es); content -> grep; both -> es names + grep contents."""
    if mode == "name":
        return _search_es(query, exts, in_dir, days, limit)
    if mode == "content":
        return _search_grep_content(query, exts, in_dir, days, limit)
    # both: union, names first (instant), then content hits
    names = _search_es(query, exts, in_dir, days, limit)
    contents = _search_grep_content(query, exts, in_dir, days, limit)
    seen = set(names)
    return (names + [p for p in contents if p not in seen])[:limit]



# ========================= macOS backend (Spotlight) =========================

def _build_mdfind_query(mode, query, exts):
    """Build the Spotlight query string for mdfind.

    name    -> match the display name (kMDItemFSName)
    content -> match indexed text content (kMDItemTextContent)
    both    -> name OR content
    `*term*c` = case-insensitive substring (the trailing `c` is the modifier).
    Extension filters are AND-ed on as kMDItemFSName == '*.ext'.
    """
    q = query.replace("\\", "\\\\").replace('"', '\\"')
    if mode == "name":
        base = f'kMDItemFSName == "*{q}*"c'
    elif mode == "content":
        base = f'kMDItemTextContent == "*{q}*"c'
    else:  # both
        base = f'(kMDItemFSName == "*{q}*"c || kMDItemTextContent == "*{q}*"c)'

    if exts:
        ors = " || ".join(f'kMDItemFSName == "*.{e.lstrip(".")}"c' for e in exts)
        base = f"{base} && ({ors})"
    return base


def _search_macos(mode, query, exts, in_dir, days, limit):
    """Query Spotlight via mdfind. Returns paths (newest first, capped to limit).

    mdfind has no native sort/limit, so we sort by mtime here. On a Chinese-locale
    Mac mdfind prints a harmless '[UserQueryParser] …' line to stderr on every
    run; we discard stderr so it isn't mistaken for a failure. `--days` is applied
    here by mtime filtering (simpler and more reliable than mixing the
    `$time.*` predicate tokens, which are locale-fragile)."""
    args = ["mdfind"]
    if in_dir:
        args += ["-onlyin", in_dir]
    args.append(_build_mdfind_query(mode, query, exts))
    proc = subprocess.run(args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    # mdfind returns 0 even with no hits; only a real exec error is a problem.
    if proc.returncode != 0:
        sys.stderr.write((proc.stderr or "mdfind failed").strip() + "\n")
        return []
    paths = [ln for ln in proc.stdout.splitlines() if ln.strip()]

    cutoff = None
    if days:
        import time as _time
        cutoff = _time.time() - days * 86400

    def _mtime(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0.0

    rows = []
    for p in paths:
        mt = _mtime(p)
        if cutoff is not None and mt < cutoff:
            continue
        rows.append((mt, p))
    rows.sort(reverse=True)        # newest first
    return [p for _, p in rows[:limit]]


# ============================== dispatch ==============================

def main():
    ap = argparse.ArgumentParser(description="Search the OS file index (name/content).")
    ap.add_argument("mode", choices=["name", "content", "both"])
    ap.add_argument("--query", required=True, help="search term")
    ap.add_argument("--ext", default="", help="comma-separated extensions, e.g. pdf,docx")
    ap.add_argument("--in", dest="in_dir", default="", help="restrict to a folder (absolute)")
    ap.add_argument("--days", type=int, default=0, help="only files modified in the last N days")
    ap.add_argument("--limit", type=int, default=30)
    args = ap.parse_args()

    exts = [e for e in args.ext.split(",") if e.strip()]
    if IS_WIN:
        paths = _search_windows(args.mode, args.query, exts, args.in_dir, args.days, args.limit)
    elif IS_MAC:
        paths = _search_macos(args.mode, args.query, exts, args.in_dir, args.days, args.limit)
    else:
        sys.stderr.write(
            "file-search is supported on Windows (WSearch) and macOS (Spotlight) "
            "only. On Linux, fall back to: find ~ -iname '*TERM*' 2>/dev/null\n")
        print("(unsupported platform)")
        return

    if not paths:
        print("(no matches)")
        return
    for p in paths:
        print(p)


if __name__ == "__main__":
    main()
