"""excel_xlsx.py — the executable half of the `excel-xlsx` skill.

Quote-free CLI over openpyxl for the common Excel operations an assistant needs:
read a workbook to readable text, create an .xlsx from CSV, and export a sheet to
CSV. Run via the shell tool per SKILL.md; dependencies are declared inline
(PEP 723) so `uv run` provisions openpyxl on first use.

Conventions match the wind/kronos/word-docx skills: one script, subcommand +
flags, no JSON args, pure-Python (cross-platform, no Excel install). The script
is NOT named openpyxl.py / xlsx.py to avoid shadowing the library it imports.
"""
# /// script
# requires-python = ">=3.10"
# dependencies = ["openpyxl>=3.1"]
# ///
import argparse
import csv
import sys


def _wb(path, data_only=False):
    import openpyxl
    return openpyxl.load_workbook(path, data_only=data_only)


def cmd_read(args):
    """Print each sheet as a pipe-table. --values shows cached formula results
    instead of the formula strings (openpyxl doesn't recalc)."""
    wb = _wb(args.path, data_only=args.values)
    names = [args.sheet] if args.sheet else wb.sheetnames
    out = []
    for name in names:
        if name not in wb.sheetnames:
            out.append(f"[sheet '{name}' not found; have: {wb.sheetnames}]")
            continue
        ws = wb[name]
        out.append(f"[sheet {name}  {ws.max_row}x{ws.max_column}]")
        rows = 0
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v) for v in row]
            if any(cells):
                out.append(" | ".join(cells))
                rows += 1
            if args.max_rows and rows >= args.max_rows:
                out.append(f"[... more rows, capped at {args.max_rows}]")
                break
        out.append("")
    print("\n".join(out).strip() or "(empty workbook)")


def cmd_create(args):
    """Create an .xlsx from a CSV file (or stdin with --csv -). First row is the
    header. Numbers that parse as int/float are written as numbers, not text."""
    import openpyxl
    src = sys.stdin if args.csv == "-" else open(args.csv, encoding="utf-8")
    try:
        reader = csv.reader(src)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = args.sheet or "Sheet1"
        n = 0
        for row in reader:
            ws.append([_coerce(c) for c in row])
            n += 1
    finally:
        if src is not sys.stdin:
            src.close()
    wb.save(args.out)
    print(f"OK wrote {args.out} ({n} rows)")


def _coerce(s):
    """CSV cells are strings; turn clean numbers into numbers, keep the rest as
    text (so IDs/zips with leading zeros aren't mangled)."""
    if s == "" or (len(s) > 1 and s[0] == "0" and s.isdigit()):
        return s  # preserve leading-zero identifiers as text
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return s


def cmd_tocsv(args):
    """Export one sheet to CSV (values). Useful before handing data to pandas or
    another tool. --values uses cached results for formula cells."""
    wb = _wb(args.path, data_only=args.values)
    ws = wb[args.sheet] if args.sheet else wb.active
    out = sys.stdout if args.out == "-" else open(args.out, "w", newline="", encoding="utf-8")
    try:
        w = csv.writer(out)
        n = 0
        for row in ws.iter_rows(values_only=True):
            w.writerow(["" if v is None else v for v in row])
            n += 1
    finally:
        if out is not sys.stdout:
            out.close()
            print(f"OK wrote {args.out} ({n} rows)")


def main():
    ap = argparse.ArgumentParser(
        description="Excel/.xlsx operations (openpyxl)",
        epilog="Examples:\n"
        "  excel_xlsx.py read --path book.xlsx\n"
        "  excel_xlsx.py create --out out.xlsx --csv data.csv\n"
        "  excel_xlsx.py tocsv --path book.xlsx --sheet Sheet1 --out data.csv",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("read", help="print sheets as pipe-tables")
    r.add_argument("--path", required=True)
    r.add_argument("--sheet", default="", help="one sheet (default: all)")
    r.add_argument("--values", action="store_true", help="show cached formula values, not formulas")
    r.add_argument("--max-rows", type=int, default=0, dest="max_rows", help="cap rows per sheet (0=all)")
    r.set_defaults(fn=cmd_read)

    c = sub.add_parser("create", help="create .xlsx from CSV")
    c.add_argument("--out", required=True)
    c.add_argument("--csv", required=True, help="CSV file path, or '-' for stdin")
    c.add_argument("--sheet", default="", help="sheet name (default Sheet1)")
    c.set_defaults(fn=cmd_create)

    t = sub.add_parser("tocsv", help="export a sheet to CSV")
    t.add_argument("--path", required=True)
    t.add_argument("--sheet", default="", help="sheet (default: active)")
    t.add_argument("--out", default="-", help="CSV out path, or '-' for stdout")
    t.add_argument("--values", action="store_true", help="cached formula values")
    t.set_defaults(fn=cmd_tocsv)

    args = ap.parse_args()
    try:
        args.fn(args)
    except FileNotFoundError as ex:
        print(f"Error: file not found: {ex.filename}")
        sys.exit(1)
    except Exception as ex:  # noqa: BLE001
        print(f"Error: {ex}")
        sys.exit(1)


if __name__ == "__main__":
    main()
