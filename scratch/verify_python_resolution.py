import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tools.shell_tool import tool_shell, _build_shell_env  # noqa: E402

print("=== 1. shell tool 子环境里 python/python3/uv 解析到哪 (shim 已前置) ===")
print(tool_shell({"command": "for n in python python3 uv; do printf '%s -> ' \"$n\"; command -v \"$n\" || echo '(missing)'; done"}))

print("\n=== 2. 三者都能跑且是同一个真解释器 ===")
print(tool_shell({"command": "python -c 'import sys;print(\"python :\",sys.executable)'; python3 -c 'import sys;print(\"python3:\",sys.executable)'"}))

print("\n=== 3. 模拟『系统没有 python3』: 在一个只有最小 PATH 的 env 里跑 ===")
# Build the tool's env, then strip everything except the shim dir + git bash to
# prove python3 still resolves purely from the shim (not from any system python3).
env = _build_shell_env()
shim = env["PATH"].split(os.pathsep)[0]
print("   shim dir =", shim)
import subprocess
# Only the shim on PATH -> if python3 still works, it's the shim doing it.
minimal = dict(env)
# keep bash's own dir so coreutils work, plus shim
bashdir = r"C:\Program Files\Git\usr\bin"
minimal["PATH"] = shim + os.pathsep + bashdir
r = subprocess.run([r"C:\Program Files\Git\bin\bash.exe", "-c",
                    "command -v python3 && python3 -c 'print(42)'"],
                   capture_output=True, text=True, encoding="utf-8", env=minimal,
                   cwd=os.path.join(os.path.dirname(__file__), "..", "data"))
print("   stdout:", r.stdout.strip())
print("   stderr:", r.stderr.strip() or "(none)")

print("\n=== 4. uv 路径 (PEP723 skill 调用形式) 仍可用 ===")
print(tool_shell({"command": "uv --version"}))
