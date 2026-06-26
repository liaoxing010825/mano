---
name: pdf
tag: 文档
description: Extract text and tables from PDFs, and merge or split PDF files. Use when the task involves a .pdf — reading its text/tables, combining PDFs, or pulling out a page range. Runs locally via pypdf + pdfplumber, no external service.
---

# PDF

Work with `.pdf` files via the bundled `pdf_tool.py` (pypdf + pdfplumber under the
hood). Run it with the `shell` tool. `uv run` provisions the libraries
automatically on first use, so no manual install.

## Commands

Extract text (per page; `--pages` is a 1-based range like `1-3,5`):
```bash
uv run --script ${SKILL_DIR}/scripts/pdf_tool.py text --path doc.pdf
uv run --script ${SKILL_DIR}/scripts/pdf_tool.py text --path doc.pdf --pages 1-3 --max-chars 4000
```

Extract tables (as pipe-rows):
```bash
uv run --script ${SKILL_DIR}/scripts/pdf_tool.py tables --path report.pdf --pages 2
```

Merge several PDFs into one (in the given order):
```bash
uv run --script ${SKILL_DIR}/scripts/pdf_tool.py merge --out combined.pdf --inputs a.pdf b.pdf c.pdf
```

Split out a page range to a new PDF:
```bash
uv run --script ${SKILL_DIR}/scripts/pdf_tool.py split --path doc.pdf --pages 2-4 --out excerpt.pdf
```

## What to keep in mind

- **Target PDF not found → say so, don't substitute.** If the `--path` you were
  given does not exist, report that plainly and run `ls` to show what the directory
  actually contains, so the user can confirm the right file. NEVER read a
  neighboring or similarly-named PDF in its place, and never report another file's
  values as if they were the requested file's.
- **Scanned PDFs (images) yield no text/tables** — there's no OCR here. If `text`
  returns "(no extractable text — PDF may be scanned images)", tell the user it's
  a scanned document rather than guessing its contents. The same holds for a blank
  page or a page whose only content is an image: report "no extractable text", do
  NOT render it to an image and infer a date/number/title from a near-blank picture.
- **Table extraction is best-effort.** Complex/merged-cell layouts may come out
  imperfect; sanity-check before relying on the numbers.
- **Filling PDF forms is not supported** in this skill — only text/table
  extraction and merge/split.
- **Paths**: your shell cwd is your workspace — use a relative path for files you
  create (e.g. `output/x.pdf`), or an absolute path to read the user's PDF anywhere.
