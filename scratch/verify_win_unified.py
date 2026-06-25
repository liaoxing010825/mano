"""Real-machine regression for the Windows bash unified fixes (2026-06-11).

Covers, in one run:
  A. prompts.py  — Windows <env> platform block present (and only on Windows)
  B. shell_tool  — 2>nul rewrite, no junk `nul` file created
  C. shell_tool  — Job Object tree-kill reaps DETACHED bg jobs (the P0 bug)
  D. regression  — shim (python3), UTF-8 (Chinese JSON), plain bash still fine
"""
import os
import subprocess
import sys
import time

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import prompts  # noqa: E402
from tools.shell_tool import tool_shell, _rewrite_windows_redirects  # noqa: E402
from config import SHELL_CWD  # noqa: E402

BASH = r"C:\Program Files\Git\bin\bash.exe"
DATA = SHELL_CWD  # the agent workspace (~/.mano-alto/workspace), the shell cwd


def count_sleeps(tag):
    r = subprocess.run([BASH, "-lc", "ps -W 2>/dev/null | grep -w sleep | grep -v grep | wc -l"],
                       capture_output=True, text=True)
    n = (r.stdout or "0").strip()
    print(f"    [{tag}] running sleep procs: {n}")
    return int(n or 0)


print("=== A. prompts.py Windows <env> block ===")
sp = prompts.build_system_prompt("- shell: run cmds", "- wind: data")
has_env = "<env>" in sp and "wind/x.json" in sp
print("    <env> block present:", has_env)
print("    mentions forward slash + /dev/null:", "NEVER wind\\x.json" in sp and "/dev/null" in sp)

print("\n=== B. 2>nul rewrite (unit) ===")
for src, want in [
    ("echo hi 2>nul", "echo hi 2>/dev/null"),
    ("ls foo >nul", "ls foo >/dev/null"),
    ("cmd 1>nul", "cmd 1>/dev/null"),
    ("grep '\\d' file", "grep '\\d' file"),     # backslash regex untouched
    ("cat wind/x.json", "cat wind/x.json"),     # normal path untouched
]:
    got = _rewrite_windows_redirects(src)
    print(f"    {'OK ' if got == want else 'FAIL'}  {src!r} -> {got!r}")

print("\n=== B2. 2>nul end-to-end: no junk `nul` file created ===")
subprocess.run([BASH, "-lc", "rm -f nul"], cwd=DATA)
tool_shell({"command": "echo hello 2>nul"})
nul_path = os.path.join(DATA, "nul")
print("    junk nul file exists:", os.path.exists(nul_path), "(want False)")

print("\n=== C. Job Object tree-kill reaps DETACHED background job (the P0 bug) ===")
# clean slate
subprocess.run([BASH, "-lc", "for p in $(ps -W 2>/dev/null | grep -w sleep | grep -v grep | awk '{print $1}'); do kill -9 $p 2>/dev/null; done"], cwd=DATA)
time.sleep(0.5)
before = count_sleeps("before")
# background job + wait: the exact form taskkill /T failed on
r = tool_shell({"command": "sleep 90 & echo started; wait", "timeout": 3})
print("    tool returned:", r.strip()[:70])
time.sleep(1.0)
after = count_sleeps("after")
print("    RESULT:", "OK - no orphan" if after <= before else f"FAIL - {after-before} orphan(s) survived")

print("\n=== D. regressions: shim / utf-8 / plain bash ===")
print("    python3 :", tool_shell({"command": "python3 -c \"import sys;print(sys.version.split()[0])\""}).strip())
print("    cn json :", tool_shell({"command": "python3 -c \"import json;print(list(json.load(open('wind/fundamentals.json')).keys())[:2])\""}).strip())
print("    bash ls :", tool_shell({"command": "ls wind | head -2"}).strip().replace("\n", ", "))
