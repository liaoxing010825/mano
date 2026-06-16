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

Keep it to as few steps as possible — ideally **two tool calls**: one `shell` to
produce the screenshot, then one `view_image` to look. The script opens the target
once (default app), waits, and captures in a single call:

```bash
uv run --script ${SKILL_DIR}/scripts/capture.py grab --target "report.pdf" --wait 2
```

It prints the screenshot's path (`uploads/shot.png` under your workspace). Then look at it:

```
view_image(path="uploads/shot.png")
```

`--target` is a file, a URL, or an app. Use `--wait 3` (or more) for slow
pages/apps. The script picks the OS's open + screenshot commands itself, so you
don't write platform commands. If a shot looks blank/half-loaded, just re-run with
a longer `--wait` — don't re-open.

Sub-steps if you need them separately: `open --target X` (just open),
`shot --out uploads/x.png` (just capture).

## Clean up after looking

Once you've seen what you needed, return the screen to how it was:

```bash
uv run --script ${SKILL_DIR}/scripts/capture.py cleanup --target "report.pdf"
```

`cleanup` closes a web page's **tab** (for a URL target) or hides the app (for a
file/app target). **Critical**: it never hides/closes the browser the agent UI
runs in — for a web page it closes only the captured tab. If it can't safely
identify what to clean up, it leaves things open (better than hiding your own UI).

## Recipes

**Read a PDF page**: `grab --target "doc.pdf"` → `view_image` → `cleanup --target
"doc.pdf"`. For a later page, scroll/Page-Down in the viewer first, then `shot`
again. For pure text the `pdf` skill is better; use screenshots when layout/figures
matter or the PDF is scanned.

**Read a web page**: `grab --target "https://example.com" --wait 3` → `view_image`
→ `cleanup --target "https://example.com"` (closes that tab only).

## Keep in mind

- **Full screen only** for now — make sure the target window is in front and as
  large as possible before the shot.
- Screenshots go to `uploads/` under your workspace; reuse a name or timestamp them.
