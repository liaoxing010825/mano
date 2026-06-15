"""pptx_tool.py — the executable half of the `powerpoint-pptx` skill.

Quote-free CLI over python-pptx for the common PowerPoint operations: read a
deck's text and create a deck from a simple slide spec. Run via the shell tool
per SKILL.md; dependencies declared inline (PEP 723) so `uv run` provisions
python-pptx on first use.

Conventions match the other file skills: one script, subcommand + flags, no JSON,
pure-Python (cross-platform, no Office). Named pptx_tool (not pptx.py) to avoid
shadowing the `pptx` library it imports.
"""
# /// script
# requires-python = ">=3.10"
# dependencies = ["python-pptx>=0.6.23"]
# ///
import argparse
import sys


def cmd_read(args):
    """Print each slide's text (title + body text frames), so the model can read
    an existing deck."""
    from pptx import Presentation
    prs = Presentation(args.path)
    out = []
    for i, slide in enumerate(prs.slides, 1):
        out.append(f"--- slide {i} ---")
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    t = "".join(run.text for run in para.runs).strip()
                    if t:
                        out.append(t)
        out.append("")
    print("\n".join(out).strip() or "(no text in deck)")


def cmd_create(args):
    """Create a .pptx from a simple text spec. Slides are separated by a line of
    `---`. Within a slide, the FIRST line is the title; `- ` lines are bullets;
    other lines are body paragraphs."""
    from pptx import Presentation
    from pptx.util import Pt
    src = sys.stdin.read() if args.text == "-" else args.text
    prs = Presentation()
    # layout 1 = "Title and Content" in the default template
    blank_title_content = prs.slide_layouts[1]

    slides_spec = [s for s in src.split("\n---\n")]
    count = 0
    for spec in slides_spec:
        lines = [ln.rstrip() for ln in spec.split("\n") if ln.strip()]
        if not lines:
            continue
        slide = prs.slides.add_slide(blank_title_content)
        slide.shapes.title.text = lines[0].lstrip("#").strip()
        body = slide.placeholders[1].text_frame
        body.clear()
        first = True
        for ln in lines[1:]:
            text = ln[2:].strip() if ln.startswith("- ") else ln.strip()
            p = body.paragraphs[0] if first else body.add_paragraph()
            p.text = text
            p.level = 0 if ln.startswith("- ") else 0
            p.font.size = Pt(18)
            first = False
        count += 1
    prs.save(args.out)
    print(f"OK wrote {args.out} ({count} slides)")


def main():
    ap = argparse.ArgumentParser(
        description="PowerPoint/.pptx operations (python-pptx)",
        epilog="Examples:\n"
        "  pptx_tool.py read --path deck.pptx\n"
        "  pptx_tool.py create --out deck.pptx --text '封面\\n副标题\\n---\\n要点\\n- 一\\n- 二'",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("read", help="print each slide's text")
    r.add_argument("--path", required=True)
    r.set_defaults(fn=cmd_read)

    c = sub.add_parser("create", help="create .pptx from a slide spec")
    c.add_argument("--out", required=True)
    c.add_argument("--text", required=True,
                   help="slide spec: slides split by a `---` line; first line=title, "
                        "`- ` lines=bullets. Use '-' to read from stdin.")
    c.set_defaults(fn=cmd_create)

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
