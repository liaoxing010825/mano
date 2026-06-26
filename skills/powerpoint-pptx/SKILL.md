---
name: powerpoint-pptx
tag: 报告
description: Read and create Microsoft PowerPoint .pptx presentations (slides, titles, bullets). Use when the task involves a slide deck — reading a .pptx's text or generating a presentation from an outline. Runs locally via python-pptx, no Office install needed.
---

# PowerPoint / .pptx

Work with `.pptx` files via the bundled `pptx_tool.py` (python-pptx under the
hood). Run it with the `shell` tool. `uv run` provisions python-pptx automatically
on first use, so no manual install.

## Commands

Read a deck's text (per slide):
```bash
uv run --script ${SKILL_DIR}/scripts/pptx_tool.py read --path deck.pptx
```

Create a deck from a simple outline. **Slides are separated by a line of `---`.**
Within a slide: the first line is the title; `- ` lines are bullets; other lines
are body paragraphs:
```bash
uv run --script ${SKILL_DIR}/scripts/pptx_tool.py create --out deck.pptx --text "2025 Q1 总结
汇报人：张三
---
本季完成
- 上线 A 功能
- 营收增长 12%
---
下季计划
- 启动 B 项目"
```
For a long outline, pipe via stdin with `--text -`:
```bash
cat outline.txt | uv run --script ${SKILL_DIR}/scripts/pptx_tool.py create --out deck.pptx --text -
```

## What to keep in mind

- **Target file not found → say so, don't substitute.** If the `--path` you were
  given does not exist, report that plainly and run `ls` to show what the directory
  actually contains, so the user can confirm the right file. NEVER read a
  neighboring or similarly-named `.pptx` in its place, and never report another
  file's values as if they were the requested file's.
- **One `---` per slide boundary.** Forgetting it puts everything on one slide.
  First line of each block = title; keep titles short.
- **Text only.** This generates a clean text-based deck (title + bullets) using the
  default template. Images, charts, custom themes, and precise layout are out of
  scope here — if the user needs a designed/branded deck, say so.
- **Paths**: your shell cwd is your workspace — use a relative path for files you
  create (e.g. `output/x.pptx`), or an absolute path to read the user's file anywhere.
