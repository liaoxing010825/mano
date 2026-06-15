"""filesearch.py — the executable half of the `file-search` skill (Windows).

Queries the built-in Windows Search index (the same index File Explorer uses) via
its SQL interface, so it's instant and — crucially — searches *inside* documents
(PDF/Word/Excel/… text is indexed), the Windows equivalent of macOS Spotlight's
`mdfind`. No install: the WSearch service ships with Windows and is already
indexing the user's profile.

Mechanism: Windows exposes the index through the `Search.CollatorDSO` OLE DB
provider. We run a `SELECT ... FROM SystemIndex WHERE ...` query through a short
PowerShell ADODB snippet (the reliable way to reach it from Python) and print one
full path per line. Quote-free subcommand + flags CLI, matching the other skills.

Subcommands:
  name    --query TERM [--ext pdf,docx] [--in DIR] [--days N] [--limit N]
  content --query TERM [--ext ...] [--in DIR] [--days N] [--limit N]   # full-text
  both    --query TERM ...                                             # name OR content
"""
# /// script
# requires-python = ">=3.10"
# ///
import argparse
import subprocess
import sys

# Windows console defaults to GBK on a Chinese locale, which can't encode CJK file
# paths -> UnicodeEncodeError on print. Force UTF-8 stdout/stderr. (The agent's
# shell tool already sets PYTHONUTF8=1; this makes the script robust standalone.)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _esc(s: str) -> str:
    """Escape a value for a single-quoted SQL string literal ('' = one quote)."""
    return s.replace("'", "''")


def build_sql(mode, query, exts, in_dir, days, limit):
    """Build the SystemIndex SQL. Filename match uses LIKE on System.FileName;
    full-text uses CONTAINS(System.Search.Contents, ...) — the latter is what
    reads inside documents. Time/type/scope are AND-ed on."""
    # System.ItemUrl gives the REAL path (file:C:/Users/...); System.ItemPathDisplay
    # is the LOCALIZED display name (e.g. C:\用户\...\图片\) which won't open.
    cols = "System.ItemUrl, System.DateModified"
    where = []

    q = _esc(query)
    if mode == "name":
        where.append(f"System.FileName LIKE '%{q}%'")
    elif mode == "content":
        where.append(f"CONTAINS(System.Search.Contents, '\"{q}\"')")
    else:  # both: name OR content
        where.append(f"(System.FileName LIKE '%{q}%' "
                     f"OR CONTAINS(System.Search.Contents, '\"{q}\"'))")

    if exts:
        ors = " OR ".join(f"System.FileName LIKE '%.{_esc(e.lstrip('.'))}'"
                          for e in exts)
        where.append(f"({ors})")
    if in_dir:
        where.append(f"SCOPE='file:{_esc(in_dir)}'")
    if days:
        # DATEADD is supported in the index SQL dialect.
        where.append(f"System.DateModified >= DATEADD(day, -{int(days)}, GETGMTDATE())")

    sql = (f"SELECT TOP {int(limit)} {cols} FROM SystemIndex "
           f"WHERE {' AND '.join(where)} "
           f"ORDER BY System.DateModified DESC")
    return sql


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


def run_query(sql):
    """Execute the index query via PowerShell ADODB; return matching paths."""
    script = _PS.format(sql=sql)
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        sys.stderr.write(err + "\n")
        # Common cause: WSearch disabled. Give an actionable hint.
        if "Search.CollatorDSO" in err or "provider" in err.lower():
            sys.stderr.write(
                "Windows Search index unavailable — is the 'Windows Search' "
                "(WSearch) service running and indexing enabled?\n")
        return []
    return [ln for ln in proc.stdout.splitlines() if ln.strip()]


def main():
    ap = argparse.ArgumentParser(description="Search the Windows index (name/content).")
    ap.add_argument("mode", choices=["name", "content", "both"])
    ap.add_argument("--query", required=True, help="search term")
    ap.add_argument("--ext", default="", help="comma-separated extensions, e.g. pdf,docx")
    ap.add_argument("--in", dest="in_dir", default="", help="restrict to a folder (absolute)")
    ap.add_argument("--days", type=int, default=0, help="only files modified in the last N days")
    ap.add_argument("--limit", type=int, default=30)
    args = ap.parse_args()

    exts = [e for e in args.ext.split(",") if e.strip()]
    sql = build_sql(args.mode, args.query, exts, args.in_dir, args.days, args.limit)
    paths = run_query(sql)
    if not paths:
        print("(no matches)")
        return
    for p in paths:
        print(p)


if __name__ == "__main__":
    main()
