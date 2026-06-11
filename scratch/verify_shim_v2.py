"""Regression for the shim落地 on the post-pull baseline (process-group shell).

Covers: P1 (python3 alias), P2 (GBK→UTF-8), shim location (~/.mano-alto/shims),
memoize (same env object reused), and that the remote tree-kill/timeout path
still works with env injected.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config  # noqa: E402
from tools.shell_tool import tool_shell, _shell_env, _ensure_python_shims  # noqa: E402

print("=== shim location (must be ~/.mano-alto/shims, NOT under data/) ===")
shim = _ensure_python_shims()
print("  shim dir:", shim)
print("  under data/? ", os.path.commonpath([shim, config.DATA_DIR]) == config.DATA_DIR
      if shim else "n/a")
print("  files:", os.listdir(shim) if shim else "none")

print("\n=== memoize: _shell_env() returns the SAME object each call ===")
e1, e2 = _shell_env(), _shell_env()
print("  same object:", e1 is e2)
print("  PYTHONUTF8:", e1.get("PYTHONUTF8"), " shim on PATH front:",
      e1["PATH"].split(os.pathsep)[0] == shim)

print("\n=== P1: bare python3 (was MS Store alias error) ===")
print(" ", tool_shell({"command": "python3 -c \"import sys;print(sys.version.split()[0])\""}).strip())

print("\n=== P2: read Chinese UTF-8 JSON via bare open() (was gbk error) ===")
print(" ", tool_shell({"command": "python3 -c \"import json;print(list(json.load(open('wind/fundamentals.json')).keys())[:3])\""}).strip())

print("\n=== python == python3 (same real interpreter) ===")
print(" ", tool_shell({"command": "python -c \"import sys;print(sys.executable)\"; python3 -c \"import sys;print(sys.executable)\""}).strip())

print("\n=== remote feature intact: controllable timeout + tree-kill ===")
r = tool_shell({"command": "sleep 99 & echo started; wait", "timeout": 2})
print(" ", r.strip().replace("\n", " | "))

print("\n=== plain bash unaffected ===")
print(" ", tool_shell({"command": "ls wind | head -3"}).strip().replace("\n", ", "))
