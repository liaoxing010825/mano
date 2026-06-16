"""capture.py — the executable half of the `screen-capture` skill.

Opens a target (file / URL / app) so it's visible, then screenshots the full
screen to a file the `view_image` tool can read. Platform specifics (how to open,
how to grab the screen) live HERE so the SKILL.md stays platform-neutral and small
in the model's context.

Subcommands:
  open  --target "report.pdf"          open a file / URL / app, then return
  shot  [--out uploads/shot.png]       full-screen capture to a file under data/
  grab  --target X [--out ...] [--wait 2]   open + wait + shot in one call (common)

Run via the shell tool:  uv run --script ${SKILL_DIR}/scripts/capture.py grab --target "report.pdf"
Prints the screenshot's data/-relative path on success (feed it to view_image).
"""
# /// script
# requires-python = ">=3.10"
# ///
import argparse
import os
import subprocess
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"

# The shell tool's cwd is data/, so a relative --out lands under data/uploads/.
DEFAULT_OUT = "uploads/shot.png"


def open_target(target):
    """Open a file / URL / app in its default handler (non-blocking)."""
    if IS_WIN:
        # `start` is a cmd builtin; the empty "" is the window-title arg.
        subprocess.run(["cmd", "/c", "start", "", target], check=False)
    elif IS_MAC:
        subprocess.run(["open", target], check=False)
    else:
        subprocess.run(["xdg-open", target], check=False)


def screenshot(out_path):
    """Full-screen capture to out_path (created dirs as needed)."""
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    if IS_WIN:
        # No built-in CLI screenshot on Windows; use .NET via PowerShell.
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
            "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
            "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
            "$g=[System.Drawing.Graphics]::FromImage($bmp);"
            "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size);"
            f"$bmp.Save('{os.path.abspath(out_path)}')"
        )
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.stderr.write((r.stderr or "screenshot failed") + "\n")
            return False
    elif IS_MAC:
        subprocess.run(["screencapture", "-x", out_path], check=False)
    else:
        # Linux: try common tools in order.
        for cmd in (["grim", out_path], ["scrot", out_path],
                    ["import", "-window", "root", out_path]):
            if subprocess.run(cmd, capture_output=True).returncode == 0:
                break
        else:
            sys.stderr.write("no screenshot tool found (grim/scrot/import)\n")
            return False
    return os.path.isfile(out_path)


def main():
    ap = argparse.ArgumentParser(description="Open a target and/or screenshot the screen.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    po = sub.add_parser("open"); po.add_argument("--target", required=True)
    ps = sub.add_parser("shot"); ps.add_argument("--out", default=DEFAULT_OUT)
    pg = sub.add_parser("grab")
    pg.add_argument("--target", required=True)
    pg.add_argument("--out", default=DEFAULT_OUT)
    pg.add_argument("--wait", type=float, default=2.0, help="seconds to let it render")
def _is_url(target):
    return target.startswith(("http://", "https://"))


def cleanup(target):
    """Return the screen to how it was after a capture. A URL target -> close the
    browser TAB (NEVER hide the browser; the agent UI runs inside it). A file/app
    target -> hide that app. If we can't safely tell what to do, leave it open."""
    if _is_url(target):
        if IS_MAC:
            # Chrome/Safari AppleScript dictionaries need no Accessibility perm.
            for app, verb in (("Google Chrome", "close active tab of front window"),
                              ("Safari", "close current tab of front window")):
                subprocess.run(["osascript", "-e", f'tell application "{app}" to {verb}'],
                               capture_output=True)
        elif IS_WIN:
            # Ctrl+W closes the foreground tab; only safe if the browser is in
            # front (it is, right after we opened the page). Send via SendKeys.
            ps = ('Add-Type -AssemblyName System.Windows.Forms;'
                  '[System.Windows.Forms.SendKeys]::SendWait("^w")')
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True)
        else:
            subprocess.run(["xdotool", "key", "ctrl+w"], capture_output=True)
        print("(closed captured tab)")
        return
    # file/app target -> hide the frontmost non-browser app
    if IS_MAC:
        subprocess.run(["osascript", "-e",
                        'tell application "System Events" to set visible of '
                        '(first process whose frontmost is true) to false'],
                       capture_output=True)
    elif IS_WIN:
        # Minimize the foreground window (the viewer we opened). Coarse but safe.
        ps = ('$s=New-Object -ComObject WScript.Shell; $s.SendKeys("% n")')  # Alt+Space, n = minimize
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True)
    print("(hid app)")


def main():
    ap = argparse.ArgumentParser(description="Open a target and/or screenshot the screen.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    po = sub.add_parser("open"); po.add_argument("--target", required=True)
    ps = sub.add_parser("shot"); ps.add_argument("--out", default=DEFAULT_OUT)
    pg = sub.add_parser("grab")
    pg.add_argument("--target", required=True)
    pg.add_argument("--out", default=DEFAULT_OUT)
    pg.add_argument("--wait", type=float, default=2.0, help="seconds to let it render")
    pc = sub.add_parser("cleanup"); pc.add_argument("--target", required=True)
    args = ap.parse_args()

    if args.cmd == "open":
        open_target(args.target)
        print(f"(opened: {args.target})")
    elif args.cmd == "shot":
        ok = screenshot(args.out)
        print(args.out if ok else "(screenshot failed)")
    elif args.cmd == "grab":
        open_target(args.target)
        time.sleep(args.wait)
        ok = screenshot(args.out)
        print(args.out if ok else "(screenshot failed)")
    elif args.cmd == "cleanup":
        cleanup(args.target)


if __name__ == "__main__":
    main()
