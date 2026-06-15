---
name: screen-capture
tag: 视觉
description: See something on screen that has no file/API — open it, screenshot the display, and look at the image. Use when the user wants you to read/understand a PDF page, a web page, or any app window by sight (e.g. "open this pdf and read page 1", "what does this webpage show", "look at what's on my screen").
---

# Screen capture → look

Some things can only be read by *seeing* them: a PDF's rendered page, a web page,
an app window. There's no script for this — you compose it from `shell` (to open
the target and take a screenshot) plus the `view_image` tool (to actually look at
the result). qwen is natively multimodal, so once the image is in view you can OCR
its text or describe its content — same capability.

## The flow

1. **Open** the target so it's visible on screen.
2. **Wait** a moment for it to render (`sleep 2`).
3. **Screenshot** the full screen to a file under `data/uploads/`.
4. **Look** at it with `view_image`.
5. **(Optional) close / minimize** the target when done.

## Commands by platform

The `shell` tool runs bash. On macOS (dev) and Windows (on-device) the open /
screenshot commands differ — use the set matching the platform from the `<env>`
note in your system prompt.

### macOS
```bash
mkdir -p data/uploads
open "report.pdf"                 # open a file in its default app
# open -a "Google Chrome" "https://example.com"   # open a URL / app
sleep 2
screencapture -x data/uploads/shot.png            # silent full-screen capture
```
then: `view_image(path="uploads/shot.png")`

### Windows (Git-bash on the device)
```bash
mkdir -p data/uploads
start "" "report.pdf"             # open a file (or a URL, or an app)
sleep 2
# full-screen capture via PowerShell (no built-in CLI screenshot tool):
powershell -NoProfile -Command "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; \
$b=[System.Windows.Forms.SystemInformation]::VirtualScreen; \
$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; \
$g=[System.Drawing.Graphics]::FromImage($bmp); \
$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); \
$bmp.Save('data/uploads/shot.png')"
```
then: `view_image(path="uploads/shot.png")`

## Recipes

**Read a PDF page**: open the PDF → it shows page 1 → screenshot → view_image. For
a later page, you may need to scroll/Page-Down in the viewer first (the user can,
or describe which page is visible). For pure text extraction the `pdf` skill is
better; use screenshots when layout/figures matter or the PDF is scanned.

**Read a web page**: open the URL in the browser → wait for load → screenshot →
view_image.

## Keep in mind

- **Full screen only** for now — the screenshot captures the whole primary
  display, so make sure the target window is in front and as large as possible.
  (Per-window cropping may come later.)
- Give slow apps/pages more time (`sleep 3-4`) before the screenshot.
- Screenshots go to `data/uploads/`; reuse one filename or timestamp them.
