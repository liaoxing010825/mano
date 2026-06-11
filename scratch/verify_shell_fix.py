import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tools.shell_tool import tool_shell  # noqa: E402

print("=== P1: bare python3 (was: MS Store alias 'Python was not found') ===")
print(tool_shell({"command": "python3 -c \"import sys; print(sys.version.split()[0])\""}))

print("\n=== P2: read Chinese UTF-8 JSON via bare open() (was: gbk UnicodeDecodeError) ===")
print(tool_shell({"command": "python3 -c \"import json; d=json.load(open('wind/fundamentals.json')); print(list(d.keys())[:5])\""}))

print("\n=== sanity: `python` (no 3) works + UTF-8 mode on ===")
print(tool_shell({"command": "python -c \"import sys; print('utf8_mode=', sys.flags.utf8_mode)\""}))

print("\n=== sanity: plain bash still works (ls) ===")
print(tool_shell({"command": "ls wind | head -3"}))
