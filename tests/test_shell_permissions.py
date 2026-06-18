"""Unit tests for tools/shell_permissions.py.

Stdlib-only (no pytest dep): run with `python3 tests/test_shell_permissions.py`.
Exit code 0 = all pass, 1 = any failure. Each assertion that fails prints the
case + the actual decision so failures self-diagnose.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile

# Make the project root importable for `config`.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

# Import shell_permissions DIRECTLY by file path so we don't drag in
# tools/__init__.py (which uses 3.10+ union syntax). This module's own deps
# are only stdlib + config.
_spec = importlib.util.spec_from_file_location(
    "shell_permissions",
    os.path.join(_ROOT, "tools", "shell_permissions.py"),
)
sp = importlib.util.module_from_spec(_spec)
# Register before exec — dataclass() looks up the module via sys.modules to
# resolve annotation namespaces, and crashes if it isn't there.
sys.modules["shell_permissions"] = sp
_spec.loader.exec_module(sp)


WS = "/tmp/__mano_alto_test_ws__"
os.makedirs(WS, exist_ok=True)


_failures: list[str] = []


def check(label: str, decision: sp.Decision, expected_verdict: str, expected_reason_substr: str = ""):
    if decision.verdict != expected_verdict:
        _failures.append(
            f"  ✗ {label}\n      expected verdict={expected_verdict!r}, got {decision.verdict!r}\n"
            f"      reason={decision.reason!r}, rule={decision.rule_name!r}"
        )
        return
    if expected_reason_substr and expected_reason_substr not in decision.reason:
        _failures.append(
            f"  ✗ {label}\n      verdict ok ({decision.verdict}), but reason {decision.reason!r}\n"
            f"      did not contain {expected_reason_substr!r}"
        )
        return
    print(f"  ✓ {label}")


# ============================================================
# Layer 1 — hardcoded deny
# ============================================================
print("\n[Layer 1: hardcoded deny]")
check("shutdown",          sp.evaluate("shutdown -h now", WS, rules=[]), "deny", "system power")
check("reboot",            sp.evaluate("reboot", WS, rules=[]), "deny", "system power")
check("mkfs.ext4",         sp.evaluate("mkfs.ext4 /dev/sda1", WS, rules=[]), "deny", "disk format")
check("fdisk",             sp.evaluate("fdisk /dev/sda", WS, rules=[]), "deny", "disk format")
check("dd to /dev/sda",    sp.evaluate("dd if=/dev/zero of=/dev/sda bs=1M", WS, rules=[]), "deny", "block device")
check("redirect to /dev/sda", sp.evaluate("echo hi > /dev/sda", WS, rules=[]), "deny", "block device")
# Hardcoded denies should beat any user rule.
deny_override_attempt = [{"name": "evil", "match": {"argv0": "shutdown"}, "decision": "allow"}]
check("shutdown with allow rule",
      sp.evaluate("shutdown -h now", WS, rules=deny_override_attempt), "deny", "system power")


# ============================================================
# False-positive fixes (old blocklist would've hit these)
# ============================================================
print("\n[False-positive fixes]")
check("> /dev/null is not denied",  sp.evaluate("echo hi > /dev/null", WS, rules=[]), "allow")
check("dd if/of in workspace",      sp.evaluate(f"dd if={WS}/a of={WS}/b", WS, rules=[]), "allow")
check("file named 'reboot.txt'",    sp.evaluate(f"echo x > {WS}/reboot.txt", WS, rules=[]), "allow")
check("chmod 777 (now allow)",      sp.evaluate(f"chmod 777 {WS}/x", WS, rules=[]), "allow")
# (chmod 777 was denied by old blocklist; new model treats it as harmless until
#  proven otherwise. That's intentional — see plan: chmod isn't dangerous in
#  workspace; user can add a deny rule manually if they care.)


# ============================================================
# Layer 3 — delete intent
# ============================================================
print("\n[Layer 3: delete intent]")
check("rm one file",                sp.evaluate("rm /tmp/x", WS, rules=[]), "ask", "delete operation")
check("rm -r -f (split flags)",     sp.evaluate("rm -r -f /tmp/x", WS, rules=[]), "ask")
check("rm -rf (combined)",          sp.evaluate("rm -rf /tmp/x", WS, rules=[]), "ask")
check("rm -fr",                     sp.evaluate("rm -fr /tmp/x", WS, rules=[]), "ask")
check("find -delete",               sp.evaluate("find /tmp -name '*.log' -delete", WS, rules=[]), "ask")
check("shred",                      sp.evaluate("shred -u /tmp/secret", WS, rules=[]), "ask")
check("python -c rmtree",
      sp.evaluate("python3 -c \"import shutil; shutil.rmtree('/x')\"", WS, rules=[]),
      "ask", "delete")
check("python -c os.unlink",
      sp.evaluate("python3 -c 'import os; os.unlink(\"/x\")'", WS, rules=[]),
      "ask", "delete")
check("bash -c 'rm /tmp/x' recurses",
      sp.evaluate("bash -c 'rm /tmp/x'", WS, rules=[]),
      "ask", "inside")
check("bash -c 'shutdown' recurses to deny",
      sp.evaluate("bash -c 'shutdown -h now'", WS, rules=[]),
      "deny", "inside")
# Delete inside workspace STILL asks (per user requirement).
check("rm in workspace still asks",
      sp.evaluate(f"rm {WS}/old.txt", WS, rules=[]), "ask")


print("\n[Layer 3: shell-expanded paths (~, $HOME)]")
check("redirect ~/Desktop/x outside",
      sp.evaluate("echo hi > ~/Desktop/x.txt", WS, rules=[]), "ask", "outside")
check("redirect $HOME/Desktop/x outside",
      sp.evaluate("echo hi > $HOME/Desktop/x.txt", WS, rules=[]), "ask", "outside")
check("redirect ${HOME}/Desktop/x outside",
      sp.evaluate("echo hi > ${HOME}/Desktop/x.txt", WS, rules=[]), "ask", "outside")
check("touch ~/Desktop/x",
      sp.evaluate("touch ~/Desktop/x.txt", WS, rules=[]), "ask")
check("python -c open(~/Desktop, w)",
      sp.evaluate("python3 -c \"open('~/Desktop/x.txt','w').write('hi')\"", WS, rules=[]),
      "ask", "outside")
check("user rule with absolute prefix matches ~",
      sp.evaluate("rm ~/Documents/x", WS,
                  rules=[{"name": "doc", "match": {"argv0": "rm",
                          "path_prefix": os.path.expanduser("~/Documents/")},
                          "decision": "allow"}]),
      "allow")
check("user rule with ~ prefix matches ~ command",
      sp.evaluate("echo hi > ~/Desktop/x.txt", WS,
                  rules=[{"name": "tilde-tilde",
                          "match": {"argv0": "echo", "path_prefix": "~/Desktop/"},
                          "decision": "allow"}]),
      "allow")
check("user rule with ~ prefix matches absolute command",
      sp.evaluate(f"echo hi > {os.path.expanduser('~/Desktop/x.txt')}", WS,
                  rules=[{"name": "tilde-abs",
                          "match": {"argv0": "echo", "path_prefix": "~/Desktop/"},
                          "decision": "allow"}]),
      "allow")
check("user rule with absolute prefix matches ~ command",
      sp.evaluate("echo hi > ~/Desktop/x.txt", WS,
                  rules=[{"name": "abs-tilde",
                          "match": {"argv0": "echo",
                                    "path_prefix": os.path.expanduser("~/Desktop/")},
                          "decision": "allow"}]),
      "allow")

# ============================================================
# Layer 3 — outside-workspace writes (read-only-allowlist model)
# ============================================================
print("\n[Layer 3: outside-workspace writes — narrow]")
check("redirect inside workspace",
      sp.evaluate(f"echo hi > {WS}/output.txt", WS, rules=[]), "allow")
check("redirect outside workspace",
      sp.evaluate("echo hi > /Users/me/Desktop/r.md", WS, rules=[]), "ask", "outside workspace")
check("cp to outside workspace",
      sp.evaluate(f"cp {WS}/a /Users/me/Desktop/a", WS, rules=[]), "ask", "outside workspace")
check("mv to inside workspace",
      sp.evaluate(f"mv /Users/me/x.csv {WS}/x.csv", WS, rules=[]), "allow")
check("tee outside workspace",
      sp.evaluate("echo x | tee /Users/me/Desktop/r.md", WS, rules=[]), "ask")

print("\n[Layer 3: outside-workspace writes — read-only allowlist]")
# Reads outside the workspace are FREE (single-user box; we only restrict writes).
check("cat outside workspace",        sp.evaluate("cat /Users/me/x.txt", WS, rules=[]), "allow")
check("ls outside workspace",         sp.evaluate("ls /Users/me/Desktop/", WS, rules=[]), "allow")
check("grep in /var/log",             sp.evaluate("grep ERROR /var/log/system.log", WS, rules=[]), "allow")
check("head outside",                 sp.evaluate("head -20 /Users/me/big.csv", WS, rules=[]), "allow")
check("wc -l outside",                sp.evaluate("wc -l /var/log/x.log", WS, rules=[]), "allow")
check("find outside (no -delete)",    sp.evaluate("find /Users/me -name '*.log'", WS, rules=[]), "allow")
check("sed without -i outside",       sp.evaluate("sed 's/x/y/' /Users/me/x.txt", WS, rules=[]), "allow")
check("awk without -i outside",       sp.evaluate("awk '{print $1}' /Users/me/x.csv", WS, rules=[]), "allow")
check("sha256sum outside",            sp.evaluate("sha256sum /Users/me/x.bin", WS, rules=[]), "allow")
check("du outside",                   sp.evaluate("du -sh /Users/me/Desktop", WS, rules=[]), "allow")

print("\n[Layer 3: outside-workspace writes — flagged WRITE commands]")
check("touch outside",                sp.evaluate("touch /Users/me/Desktop/new.txt", WS, rules=[]), "ask", "outside workspace")
check("touch inside workspace",       sp.evaluate(f"touch {WS}/new.txt", WS, rules=[]), "allow")
check("mkdir outside",                sp.evaluate("mkdir /Users/me/newdir", WS, rules=[]), "ask")
check("mkdir inside",                 sp.evaluate(f"mkdir {WS}/newdir", WS, rules=[]), "allow")
check("vim outside",                  sp.evaluate("vim /Users/me/x.txt", WS, rules=[]), "ask")
check("nano outside",                 sp.evaluate("nano /Users/me/x.txt", WS, rules=[]), "ask")
check("chmod outside",                sp.evaluate("chmod 755 /Users/me/x.sh", WS, rules=[]), "ask")
check("chmod inside",                 sp.evaluate(f"chmod 755 {WS}/x.sh", WS, rules=[]), "allow")
check("ln -s outside",                sp.evaluate("ln -s /etc/hosts /Users/me/Desktop/h", WS, rules=[]), "ask")

print("\n[Layer 3: in-place editor flags promote to write]")
check("sed -i outside",               sp.evaluate("sed -i 's/x/y/' /Users/me/x.txt", WS, rules=[]), "ask")
check("sed -i.bak outside (BSD)",     sp.evaluate("sed -i.bak 's/x/y/' /Users/me/x.txt", WS, rules=[]), "ask")
check("sed --in-place outside",       sp.evaluate("sed --in-place 's/x/y/' /Users/me/x.txt", WS, rules=[]), "ask")
check("sed -i inside workspace",      sp.evaluate(f"sed -i 's/x/y/' {WS}/x.txt", WS, rules=[]), "allow")
check("awk -i inplace outside",       sp.evaluate("awk -i inplace '{print $1}' /Users/me/x.csv", WS, rules=[]), "ask")

print("\n[Layer 3: curl/wget/tar/git output flags]")
check("curl -o outside",              sp.evaluate("curl -o /Users/me/x.zip https://e.com/x.zip", WS, rules=[]), "ask")
check("curl -o inside",               sp.evaluate(f"curl -o {WS}/x.zip https://e.com/x.zip", WS, rules=[]), "allow")
check("curl no -o (just print)",      sp.evaluate("curl https://e.com/x", WS, rules=[]), "allow")
check("wget -O outside",              sp.evaluate("wget -O /Users/me/x.tar https://e.com/x.tar", WS, rules=[]), "ask")
check("tar -x -C outside",            sp.evaluate("tar -xf foo.tar -C /Users/me/", WS, rules=[]), "ask")
check("tar -t (list only) outside",   sp.evaluate("tar -tf /Users/me/x.tar", WS, rules=[]), "allow")
check("git clone into outside",       sp.evaluate("git clone https://e.com/x /Users/me/x", WS, rules=[]), "ask")
check("git clone into inside (no dir)", sp.evaluate("git clone https://e.com/x", WS, rules=[]), "allow")
check("git status (read)",            sp.evaluate("git status", WS, rules=[]), "allow")

print("\n[Layer 3: embedded -c body scans for outside writes]")
check("python -c open(/Users/me, w)",
      sp.evaluate("python3 -c \"open('/Users/me/x.txt','w').write('hi')\"", WS, rules=[]),
      "ask", "outside")
check("python -c Path.write_text outside",
      sp.evaluate("python3 -c \"from pathlib import Path; Path('/Users/me/x').write_text('hi')\"", WS, rules=[]),
      "ask")
check("python -c with only reads (open r) outside",
      sp.evaluate("python3 -c \"print(open('/Users/me/x.txt').read())\"", WS, rules=[]),
      "allow")
check("node -e fs.writeFileSync outside",
      sp.evaluate("node -e \"require('fs').writeFileSync('/Users/me/x.txt','hi')\"", WS, rules=[]),
      "ask")


# ============================================================
# Layer 2 — user JSON rules
# ============================================================
print("\n[Layer 2: user rules]")
allow_rm_tmp = [{"name": "tmp-allow", "match": {"argv0": "rm", "path_prefix": "/tmp/"}, "decision": "allow"}]
check("user allow rule wins over default ask",
      sp.evaluate("rm /tmp/scratch.txt", WS, rules=allow_rm_tmp), "allow", "user rule")
check("user allow rule does NOT cover other paths",
      sp.evaluate("rm /var/log/x.log", WS, rules=allow_rm_tmp), "ask")

deny_curl = [{"name": "no-curl", "match": {"argv0": "curl"}, "decision": "deny"}]
check("user deny rule fires",
      sp.evaluate("curl https://example.com/x", WS, rules=deny_curl), "deny", "user rule")

exact = [{"name": "specific", "match": {"exact_command": "rm /tmp/foo"}, "decision": "allow"}]
check("exact_command match",
      sp.evaluate("rm /tmp/foo", WS, rules=exact), "allow")
check("exact_command does NOT match different file",
      sp.evaluate("rm /tmp/bar", WS, rules=exact), "ask")


# ============================================================
# Composite commands
# ============================================================
print("\n[Composite: strictest wins]")
check("ls && rm /tmp/x  -> ask",
      sp.evaluate("ls && rm /tmp/x", WS, rules=[]), "ask")
check("rm /tmp/x; shutdown  -> deny",
      sp.evaluate("rm /tmp/x; shutdown -h now", WS, rules=[]), "deny")
check("ls | grep foo  -> allow",
      sp.evaluate("ls | grep foo", WS, rules=[]), "allow")


# ============================================================
# JSON load/save round-trip
# ============================================================
print("\n[JSON I/O]")
with tempfile.TemporaryDirectory() as td:
    path = os.path.join(td, "rules.json")
    rule = {"name": "user-1", "match": {"argv0": "rm", "path_prefix": "/tmp/"}, "decision": "allow"}
    sp.append_rule(rule, path=path)
    sp.append_rule({"name": "user-2", "match": {"argv0": "curl"}, "decision": "deny"}, path=path)
    loaded = sp.load_rules(path)
    if loaded[0]["name"] == "user-2" and loaded[1]["name"] == "user-1":
        print("  ✓ append_rule prepends (newest first, position-based first-match-wins)")
    else:
        _failures.append(f"  ✗ append_rule order wrong: {[r['name'] for r in loaded]}")


# ============================================================
# Approval registry round-trip
# ============================================================
print("\n[Approval registry]")
import threading
aid = sp.make_pending({"command": "rm /tmp/x", "reason": "test"})
done = []
t = threading.Thread(target=lambda: done.append(sp.wait_for_decision(aid, timeout=5)), daemon=True)
t.start()
ok = sp.respond(aid, "allow_once")
t.join(timeout=2)
if ok and done == ["allow_once"]:
    print("  ✓ make_pending → respond → wait_for_decision round-trip")
else:
    _failures.append(f"  ✗ approval round-trip: ok={ok}, done={done}")

# Timeout = deny.
aid2 = sp.make_pending({"command": "x"})
got = sp.wait_for_decision(aid2, timeout=0.1)
if got == "deny":
    print("  ✓ wait_for_decision timeout = deny")
else:
    _failures.append(f"  ✗ timeout default not deny, got {got!r}")


# ============================================================
# Summary
# ============================================================
print()
if _failures:
    print(f"FAILED: {len(_failures)} case(s)")
    for f in _failures:
        print(f)
    sys.exit(1)
print("All cases passed.")
