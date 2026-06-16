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


# ========================= Windows backend (WSearch) =========================

def _esc_sql(s: str) -> str:
    """Escape a value for a single-quoted SQL string literal ('' = one quote)."""
    return s.replace("'", "''")


def _build_sql(mode, query, exts, in_dir, days, limit):
    """Build the SystemIndex SQL. Filename match uses LIKE on System.FileName;
    full-text uses CONTAINS(System.Search.Contents, ...) — the latter is what
    reads inside documents. Time/type/scope are AND-ed on."""
    # System.ItemUrl gives the REAL path (file:C:/Users/...); System.ItemPathDisplay
    # is the LOCALIZED display name (e.g. C:\用户\...\图片\) which won't open.
    cols = "System.ItemUrl, System.DateModified"
    where = []

    q = _esc_sql(query)
    if mode == "name":
        where.append(f"System.FileName LIKE '%{q}%'")
    elif mode == "content":
        where.append(f"CONTAINS(System.Search.Contents, '\"{q}\"')")
    else:  # both: name OR content
        where.append(f"(System.FileName LIKE '%{q}%' "
                     f"OR CONTAINS(System.Search.Contents, '\"{q}\"'))")

    if exts:
        ors = " OR ".join(f"System.FileName LIKE '%.{_esc_sql(e.lstrip('.'))}'"
                          for e in exts)
        where.append(f"({ors})")
    if in_dir:
        where.append(f"SCOPE='file:{_esc_sql(in_dir)}'")
    if days:
        # DATEADD is supported in the index SQL dialect.
        where.append(f"System.DateModified >= DATEADD(day, -{int(days)}, GETGMTDATE())")

    return (f"SELECT TOP {int(limit)} {cols} FROM SystemIndex "
            f"WHERE {' AND '.join(where)} "
            f"ORDER BY System.DateModified DESC")


_PS = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
$conn = New-Object -ComObject ADODB.Connection
$conn.Open('Provider=Search.CollatorDSO;Extended Properties="Application=Windows";')
$rs = $conn.Execute(@'
{sql}
'@)
while(-not $rs.EOF){{
  $u = $rs.Fields.Item('System.ItemUrl').Value
  if($u){{
    # file:C:/path -> C:\path (real, openable path; not the localized display name)
    $p = $u -replace '^file:', '' -replace '/', '\'
    [Console]::Out.WriteLine($p)
  }}
  $rs.MoveNext()
}}
$conn.Close()
"""


def _search_windows(mode, query, exts, in_dir, days, limit):
    """Execute the index query via PowerShell ADODB; return matching paths."""
    sql = _build_sql(mode, query, exts, in_dir, days, limit)
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS.format(sql=sql)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        sys.stderr.write(err + "\n")
        if "Search.CollatorDSO" in err or "provider" in err.lower():
            sys.stderr.write(
                "Windows Search index unavailable — is the 'Windows Search' "
                "(WSearch) service running and indexing enabled?\n")
        return []
    return [ln for ln in proc.stdout.splitlines() if ln.strip()]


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
