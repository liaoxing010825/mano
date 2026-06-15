"""pdf_tool.py — the executable half of the `pdf` skill.

Quote-free CLI over pypdf + pdfplumber for the common PDF operations an assistant
needs: extract text, extract tables, merge, and split. Run via the shell tool per
SKILL.md; dependencies declared inline (PEP 723) so `uv run` provisions them on
first use.

Conventions match the other file skills: one script, subcommand + flags, no JSON,
pure-Python (cross-platform). Named pdf_tool (not pdf.py) to avoid shadowing.
"""
# /// script
# requires-python = ">=3.10"
# dependencies = ["pypdf>=4.0", "pdfplumber>=0.11"]
# ///
import argparse
import sys


def cmd_text(args):
    """Extract text. pdfplumber gives better layout than pypdf for most PDFs."""
    import pdfplumber
    out = []
    with pdfplumber.open(args.path) as pdf:
        pages = pdf.pages
        rng = _page_range(args.pages, len(pages))
        for i in rng:
            txt = (pages[i].extract_text() or "").strip()
            out.append(f"--- page {i + 1} ---\n{txt}" if txt else f"--- page {i + 1} (no text) ---")
    text = "\n\n".join(out)
    if args.max_chars and len(text) > args.max_chars:
        text = text[: args.max_chars] + f"\n[... truncated at {args.max_chars} chars]"
    print(text or "(no extractable text — PDF may be scanned images)")


def cmd_tables(args):
    """Extract tables as pipe-rows. Scanned PDFs yield nothing (no OCR here)."""
    import pdfplumber
    out = []
    with pdfplumber.open(args.path) as pdf:
        pages = pdf.pages
        for i in _page_range(args.pages, len(pages)):
            tables = pages[i].extract_tables()
            for ti, table in enumerate(tables):
                out.append(f"[page {i + 1} table {ti + 1}]")
                for row in table:
                    out.append(" | ".join("" if c is None else str(c).replace("\n", " ") for c in row))
                out.append("")
    print("\n".join(out).strip() or "(no tables found)")


def cmd_merge(args):
    """Merge several PDFs (in the given order) into one."""
    from pypdf import PdfWriter
    w = PdfWriter()
    for p in args.inputs:
        w.append(p)
    with open(args.out, "wb") as f:
        w.write(f)
    print(f"OK merged {len(args.inputs)} files -> {args.out}")


def cmd_split(args):
    """Write a subset of pages to a new PDF (1-based --pages, e.g. 1-3,5)."""
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(args.path)
    w = PdfWriter()
    rng = _page_range(args.pages, len(reader.pages))
    for i in rng:
        w.add_page(reader.pages[i])
    with open(args.out, "wb") as f:
        w.write(f)
    print(f"OK wrote {len(rng)} page(s) -> {args.out}")


def _page_range(spec, total):
    """Parse a 1-based page spec ('1-3,5') into a list of 0-based indices.
    Empty spec = all pages. Out-of-range silently clipped."""
    if not spec:
        return list(range(total))
    idx = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            for n in range(int(a), int(b) + 1):
                if 1 <= n <= total:
                    idx.append(n - 1)
        elif part.isdigit():
            n = int(part)
            if 1 <= n <= total:
                idx.append(n - 1)
    return idx or list(range(total))


def main():
    ap = argparse.ArgumentParser(
        description="PDF operations (pypdf + pdfplumber)",
        epilog="Examples:\n"
        "  pdf_tool.py text --path doc.pdf --pages 1-3\n"
        "  pdf_tool.py tables --path report.pdf\n"
        "  pdf_tool.py merge --out all.pdf --inputs a.pdf b.pdf\n"
        "  pdf_tool.py split --path doc.pdf --pages 2-4 --out part.pdf",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("text", help="extract text")
    t.add_argument("--path", required=True)
    t.add_argument("--pages", default="", help="1-based range, e.g. 1-3,5 (default: all)")
    t.add_argument("--max-chars", type=int, default=0, dest="max_chars", help="cap output (0=all)")
    t.set_defaults(fn=cmd_text)

    tb = sub.add_parser("tables", help="extract tables")
    tb.add_argument("--path", required=True)
    tb.add_argument("--pages", default="", help="1-based range (default: all)")
    tb.set_defaults(fn=cmd_tables)

    m = sub.add_parser("merge", help="merge PDFs in order")
    m.add_argument("--out", required=True)
    m.add_argument("--inputs", required=True, nargs="+", help="input PDFs in order")
    m.set_defaults(fn=cmd_merge)

    s = sub.add_parser("split", help="extract a page subset to a new PDF")
    s.add_argument("--path", required=True)
    s.add_argument("--pages", required=True, help="1-based range, e.g. 2-4")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_split)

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
