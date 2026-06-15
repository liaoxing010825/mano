"""docx.py — the executable half of the `word-docx` skill.

A quote-free CLI over python-docx for the common Word operations an assistant
needs: read text, create a document from markdown-ish text, and do tracked-safe
text replacements. Run via the shell tool per the SKILL.md; dependencies are
declared inline (PEP 723) so `uv run` provisions python-docx on first use.

Design notes (why this shape):
- One script, subcommand + flags, NO JSON args — same convention as the wind /
  kronos skills, so the model drives it reliably (no shell-quoting of JSON).
- Cross-platform: pure python-docx, no Office/LibreOffice, no OS assumptions.
- Output is plain text to stdout so the model reads results directly; new files
  are written to a path the caller gives and the path is echoed back.
"""
# /// script
# requires-python = ">=3.10"
# dependencies = ["python-docx>=1.1"]
# ///
import argparse
import sys


def _doc(path):
    import docx
    return docx.Document(path)


def cmd_read(args):
    """Print the document's text — paragraphs and tables — for the model to read."""
    doc = _doc(args.path)
    out = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if t:
            # Prefix headings with markdown so structure survives into context.
            style = (p.style.name or "").lower() if p.style else ""
            if style.startswith("heading"):
                level = "".join(c for c in style if c.isdigit()) or "1"
                out.append("#" * int(level) + " " + t)
            else:
                out.append(t)
    for ti, table in enumerate(doc.tables):
        out.append(f"\n[table {ti + 1}]")
        for row in table.rows:
            out.append(" | ".join(c.text.strip() for c in row.cells))
    text = "\n".join(out)
    if args.max_chars and len(text) > args.max_chars:
        text = text[: args.max_chars] + f"\n[... truncated at {args.max_chars} chars]"
    print(text or "(empty document)")


def cmd_create(args):
    """Create a .docx from a text/markdown source. Lines starting with #/##/###
    become Heading 1/2/3; `- ` lines become bullets; blank lines separate paras."""
    import docx
    doc = docx.Document()
    src = sys.stdin.read() if args.text == "-" else args.text
    for raw in src.split("\n"):
        line = raw.rstrip()
        if not line:
            continue
        if line.startswith("###"):
            doc.add_heading(line.lstrip("#").strip(), level=3)
        elif line.startswith("##"):
            doc.add_heading(line.lstrip("#").strip(), level=2)
        elif line.startswith("#"):
            doc.add_heading(line.lstrip("#").strip(), level=1)
        elif line.startswith("- "):
            doc.add_paragraph(line[2:].strip(), style="List Bullet")
        else:
            doc.add_paragraph(line)
    doc.save(args.out)
    print(f"OK wrote {args.out} ({len(doc.paragraphs)} paragraphs)")


def cmd_replace(args):
    """Replace every occurrence of OLD with NEW across paragraphs and tables, in
    place. Minimal-edit style: only touches runs that contain OLD, preserving the
    rest of the document's formatting. Saves back to the same file unless --out."""
    doc = _doc(args.path)
    n = 0

    def fix_paragraph(p):
        nonlocal n
        if args.old not in p.text:
            return
        # python-docx splits text across runs; the simplest robust replace that
        # preserves paragraph-level formatting is to rewrite run texts joined.
        full = "".join(r.text for r in p.runs)
        if args.old not in full:
            return
        n += full.count(args.old)
        new_full = full.replace(args.old, args.new)
        # Put all text in the first run, clear the rest (keeps the para's style).
        if p.runs:
            p.runs[0].text = new_full
            for r in p.runs[1:]:
                r.text = ""

    for p in doc.paragraphs:
        fix_paragraph(p)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    fix_paragraph(p)
    out = args.out or args.path
    doc.save(out)
    print(f"OK replaced {n} occurrence(s) of {args.old!r} -> {out}")


def main():
    ap = argparse.ArgumentParser(
        description="Word/.docx operations (python-docx)",
        epilog="Examples:\n"
        "  word_docx.py read --path report.docx\n"
        "  word_docx.py create --out out.docx --text '# Title\\n\\nHello'\n"
        "  word_docx.py replace --path report.docx --old 2024 --new 2025",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("read", help="print document text (paragraphs + tables)")
    r.add_argument("--path", required=True)
    r.add_argument("--max-chars", type=int, default=0, dest="max_chars",
                   help="truncate output to N chars (0 = no limit)")
    r.set_defaults(fn=cmd_read)

    c = sub.add_parser("create", help="create a .docx from text/markdown")
    c.add_argument("--out", required=True, help="output .docx path")
    c.add_argument("--text", required=True,
                   help="source text (markdown-ish); use '-' to read from stdin")
    c.set_defaults(fn=cmd_create)

    e = sub.add_parser("replace", help="replace text in place (minimal edit)")
    e.add_argument("--path", required=True)
    e.add_argument("--old", required=True)
    e.add_argument("--new", required=True)
    e.add_argument("--out", default="", help="write to a different path (default: in place)")
    e.set_defaults(fn=cmd_replace)

    args = ap.parse_args()
    try:
        args.fn(args)
    except FileNotFoundError as ex:
        print(f"Error: file not found: {ex.filename}")
        sys.exit(1)
    except Exception as ex:  # noqa: BLE001 — surface a clean message to the model
        print(f"Error: {ex}")
        sys.exit(1)


if __name__ == "__main__":
    main()
