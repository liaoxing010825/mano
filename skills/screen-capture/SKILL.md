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

Do it in as few steps as possible — ideally **two tool calls**: one `shell` to
produce the screenshot, then one `view_image` to look. Don't open the target
several times or try multiple apps.

1. **Open + wait + screenshot in ONE `shell` command** (chain with `&&`) — open
   the target so it's visible, give it a moment to render, capture the full screen
   to a file under `data/uploads/`.
2. **Look** at it with `view_image`.
3. **Clean up what you opened**: if it was a **web page**, close that browser TAB
   (never hide the browser — your own UI lives there). If it was a **file/app**,
   hide that app. See the cleanup commands per platform below.

> **Avoid the common waste**: don't open Safari *and* Chrome (use the default
> browser — see below); don't run open / sleep / screencapture as three separate
> calls; don't re-open something already open. If a screenshot looks blank or the
> page hadn't loaded, just re-take it with a longer `sleep` — don't re-open.

## Commands by platform

The `shell` tool runs bash. On macOS (dev) and Windows (on-device) the open /
screenshot commands differ — use the set matching the platform from the `<env>`
note in your system prompt.

### macOS
**Do it in ONE shell command** — chain open + sleep + screenshot with `&&` so you
don't fire several round-trips. Use `open` with NO `-a` flag: it uses the user's
default browser/app. Do NOT try multiple browsers (Safari *and* Chrome) — `open`
already picks the right one. Open the target exactly once.

```bash
# a web page (default browser) — open, wait for load, capture, all in one go:
mkdir -p data/uploads && open "https://example.com" && sleep 3 && screencapture -x data/uploads/shot.png

# a local file in its default app:
mkdir -p data/uploads && open "report.pdf" && sleep 2 && screencapture -x data/uploads/shot.png
```
then: `view_image(path="uploads/shot.png")`

**After you've looked, clean up what you opened** (so the screen returns to how it
was). The right cleanup depends on WHAT you opened:

- **A web page** → close just that browser TAB. **Do NOT minimize/hide the
  browser** — you (the agent) are running inside a page in that same browser, so
  hiding it would hide your own UI. The browser's own AppleScript dictionary needs
  no Accessibility permission:
  ```bash
  osascript -e 'tell application "Google Chrome" to close active tab of front window'
  # Safari: osascript -e 'tell application "Safari" to close current tab of front window'
  ```
- **A file / app** (PDF viewer, Pages, etc.) → hide that app (Cmd+H equivalent).
  Use the app's real name (the one `open` launched):
  ```bash
  osascript -e 'tell application "System Events" to set visible of process "Preview" to false'
  ```
  Don't hide the browser this way. If unsure of the process name, leave it open.

### Windows (Git-bash on the device)
Same principle — one command, open once, use the default app (`start "" <target>`):
```bash
mkdir -p data/uploads
start "" "report.pdf"             # open a file (or a URL, or an app) in its default handler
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

**Cleanup on Windows**: close a browser tab with `Ctrl+W` sent to the foreground
window, or minimize a non-browser app's window via PowerShell. As on macOS, do NOT
minimize/close the browser the agent UI runs in — only close the captured tab:
```bash
# minimize the foreground window (e.g. a PDF viewer) — NOT the browser:
powershell -NoProfile -Command "(New-Object -ComObject Shell.Application).MinimizeAll()"
```
(Per-app targeting on Windows is coarser; if unsure, leave the window open.)

## Recipes

**Read a PDF page**: open the PDF → it shows page 1 → screenshot → view_image →
hide the PDF viewer (e.g. `process "Preview"`). For a later page, you may need to
scroll/Page-Down in the viewer first (the user can, or describe which page is
visible). For pure text extraction the `pdf` skill is better; use screenshots when
layout/figures matter or the PDF is scanned.

**Read a web page**: open the URL in the browser → wait for load → screenshot →
view_image → close that browser TAB (not the browser window).

## Keep in mind

- **Full screen only** for now — the screenshot captures the whole primary
  display, so make sure the target window is in front and as large as possible.
  (Per-window cropping may come later.)
- Give slow apps/pages more time (`sleep 3-4`) before the screenshot.
- Screenshots go to `data/uploads/`; reuse one filename or timestamp them.
