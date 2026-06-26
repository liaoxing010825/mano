---
name: word-docx
tag: 报告
description: Read, create, and edit Microsoft Word .docx files (text, headings, bullets, tables). Use when the task involves a .docx — reading its contents, generating a Word document, or replacing text in one. Runs locally via python-docx, no Office install needed.
---

# Word / .docx

Work with `.docx` files via the bundled `word_docx.py` (python-docx under the hood).
Run it with the `shell` tool. `uv run` provisions python-docx automatically on
first use, so no manual install.

## Commands

Read a document's text (paragraphs + tables, headings kept as markdown):
```bash
uv run --script ${SKILL_DIR}/scripts/word_docx.py read --path report.docx
# large file? cap the output:
uv run --script ${SKILL_DIR}/scripts/word_docx.py read --path report.docx --max-chars 4000
```

Create a `.docx` from markdown-ish text (`#`/`##`/`###` → headings, `- ` → bullets,
blank line → new paragraph):
```bash
uv run --script ${SKILL_DIR}/scripts/word_docx.py create --out summary.docx --text "# 季度总结

## 要点
- 营收增长 12%
- 现金流转正"
```
For long content, pipe via stdin with `--text -`:
```bash
cat draft.md | uv run --script ${SKILL_DIR}/scripts/word_docx.py create --out summary.docx --text -
```

Replace text in place (minimal edit — only changed runs are touched, the rest of
the formatting is preserved):
```bash
uv run --script ${SKILL_DIR}/scripts/word_docx.py replace --path report.docx --old 2024 --new 2025
# write to a copy instead of overwriting:
uv run --script ${SKILL_DIR}/scripts/word_docx.py replace --path report.docx --old 草稿 --new 终稿 --out final.docx
```

## What to keep in mind

- **Target file not found → say so, don't substitute.** If the `--path` you were
  given does not exist, report that plainly and run `ls` to show what the directory
  actually contains, so the user can confirm the right file. NEVER read a
  neighboring or similarly-named `.docx` in its place, and never report another
  file's values as if they were the requested file's.
- **Editing an existing file = use `replace`, not read-then-recreate.** Recreating
  loses the original's styles, headers, tables, and layout. `replace` preserves them.
- **`read` shows text, not everything.** Tracked changes, comments, and field
  values (TOC, page numbers, cross-references) aren't surfaced. If the user asks
  about revisions/comments specifically, say that's not supported here.
- **Paths**: your shell cwd is your workspace — use a relative path for files you
  create (e.g. `output/summary.docx`), or an absolute path to read the user's doc anywhere.
