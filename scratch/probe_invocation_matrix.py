"""Reality-check the 'any invocation form must work' matrix through the real shell env.

Tests python / python3 / uv run python / uv run / absolute / relative forms,
both with uv present (this box) and simulated absent (the end device).
"""
import os
import subprocess
import sys

HERE = os.path.dirname(__file__)
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, ROOT)
from tools.shell_tool import _build_shell_env, _python_shim_dir  # noqa: E402
from config import SHELL_PYTHON, SHELL_CWD  # noqa: E402

BASH = r"C:\Program Files\Git\bin\bash.exe"
DATA = SHELL_CWD  # the agent workspace (~/.mano-alto/workspace), the shell cwd

# a trivial PEP723-style script (no third-party deps) the forms will invoke
script = os.path.join(DATA, "_probe_script.py")
with open(script, "w", encoding="utf-8") as f:
    f.write("import sys; print('ran by', sys.executable.split('\\\\')[-1])\n")

def run(cmd, env):
    r = subprocess.run([BASH, "-c", cmd], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=DATA, env=env)
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    ok = r.returncode == 0
    return ok, out, err

forms = [
    ("python  rel",        "python _probe_script.py"),
    ("python3 rel",        "python3 _probe_script.py"),
    ("uv run python rel",  "uv run python _probe_script.py"),
    ("uv run rel (PEP723)","uv run _probe_script.py"),
    ("abs python",         f'"{SHELL_PYTHON.replace(chr(92),"/")}" _probe_script.py'),
    ("./rel",              "python ./_probe_script.py"),
]

def matrix(env, title):
    print(f"\n===== {title} =====")
    for name, cmd in forms:
        ok, out, err = run(cmd, env)
        mark = "OK " if ok else "FAIL"
        detail = out if ok else (err.splitlines()[-1] if err else "(no output)")
        print(f"  [{mark}] {name:22} -> {detail}")

# 1) current env (uv present on this box)
env_now = _build_shell_env()
matrix(env_now, "CURRENT (uv present on this machine)")

# 2) simulate END DEVICE: strip uv from PATH (no uv installed there)
env_nouv = dict(env_now)
parts = [p for p in env_nouv["PATH"].split(os.pathsep)
         if "Scripts" not in p or not os.path.exists(os.path.join(p, "uv.exe"))]
env_nouv["PATH"] = os.pathsep.join(parts)
# confirm uv really gone
chk = subprocess.run([BASH, "-c", "command -v uv || echo NONE"], capture_output=True,
                     text=True, env=env_nouv, cwd=DATA)
print("\n(end-device sim) uv resolves to:", chk.stdout.strip())
matrix(env_nouv, "SIMULATED END DEVICE (no uv) — current shim only covers python/python3")
