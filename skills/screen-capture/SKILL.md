---
name: screen-capture
tag: 视觉
description: See something on screen that has no file/API — open it, screenshot the display, and look at the image. Use when the user wants you to read/understand a PDF page, a web page, or any app window by sight (e.g. "open this pdf and read page 1", "what does this webpage show", "look at what's on my screen").
---

# Screen capture → look

Some things can only be read by *seeing* them: a PDF's rendered page, a web page,
an app window. You compose this from the `capture` script (opens the target and
screenshots the screen) plus the `view_image` tool (to actually look). The model
is natively multimodal, so once the image is in view you can OCR its text or
describe its content — same capability.

## The flow

One command opens the target, waits for it to render, and screenshots it:

```bash
uv run --script ${SKILL_DIR}/scripts/capture.py grab --target "report.pdf" --wait 2
```

It prints the screenshot's path (under `data/uploads/`). Then look at it:

```
view_image(path="uploads/shot.png")
```

`--target` can be a file, a URL, or an app. Use `--wait 3` (or more) for slow
pages/apps. The script handles opening and capturing for the current OS itself.

Sub-steps if you need them separately: `open --target X` (just open),
`shot --out uploads/x.png` (just capture).

## Recipes

**Read a PDF page**: `grab --target "doc.pdf"` → `view_image`. For a later page,
scroll/Page-Down in the viewer first, then `shot` again. For pure text the `pdf`
skill is better; use screenshots when layout/figures matter or the PDF is scanned.

**Read a web page**: `grab --target "https://example.com" --wait 3` → `view_image`.

## Keep in mind

- **Full screen only** for now — make sure the target window is in front and as
  large as possible before the shot.
- Screenshots go to `data/uploads/`; reuse a name or timestamp them.
