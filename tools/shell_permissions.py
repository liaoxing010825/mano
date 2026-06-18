"""Shell command permission evaluator (Claude-Code-style allow/ask/deny model).

Replaces the old substring blocklist in shell_tool. Three layers, evaluated in
order:

  1. Hardcoded deny — system-power / disk-format / write-to-block-device. JSON
     rules can NEVER override this. Substring matching here is fine because
     these argv0 sets are tiny, business-irrelevant, and adversarial intent in
     them is unambiguous.

  2. User JSON rules — first-match-wins, loaded from
     ~/.mano-alto/shell_permissions.json. Users edit it manually OR the UI/CLI
     appends rules when they pick "allow and remember". Match shape is
     {argv0, path_prefix?, exact_command?}.

  3. Default ask rules — delete intent (rm / find -delete / shred / Python
     rmtree-style) and writes outside the workspace. These are NOT in the JSON
     so they always apply; users override by adding allow rules in Layer 2.

Anything not matched falls through to allow.

Approval registry: when a command is "ask", the caller registers a pending
approval (gets an approval_id), yields an "approval_request" event with that
id, then blocks on the per-id threading.Event. The web HTTP handler or the CLI
REPL loop calls respond(approval_id, decision) to unblock. Single-process,
in-memory — no cross-process state needed because shell_tool, server, and CLI
all live in the same Python process.

This module is INTENTIONALLY a lone seam: shell_tool calls evaluate(), the
consumer (server/agent) calls respond(). No knowledge of UI, HTTP, or
terminals leaks in.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

from config import SHELL_APPROVAL_POLICY, SHELL_APPROVAL_TIMEOUT, SHELL_PERMISSIONS_PATH


# ============================================================
# Decision + Segment dataclasses
# ============================================================

@dataclass
class Decision:
    verdict: str                   # "allow" | "ask" | "deny"
    reason: str = ""               # human-readable, shown in UI / CLI
    rule_name: str = ""            # which rule matched (or "hardcoded:..." / "default:...")
    target_paths: list = field(default_factory=list)
    suggested_prefix: dict = field(default_factory=dict)  # {"argv0": ..., "path_prefix": ...}


@dataclass
class Segment:
    """One pipe/chain segment of a shell command, parsed enough to make
    permission decisions. We DO NOT try to be a faithful shell parser — just
    enough to identify argv0, args, redirect targets, and the embedded scripts
    inside `bash -c "..."` / `python3 -c "..."`."""
    raw: str                       # original segment text
    argv0: str = ""
    args: list = field(default_factory=list)
    redirect_target: str = ""      # the FILE that `>` / `>>` redirects to (last one wins)
    inner_script: str = ""         # for bash -c "<inner>" / python -c "<inner>"


# ============================================================
# Layer 1: hardcoded deny (JSON cannot override)
# ============================================================

_POWER = {"shutdown", "reboot", "halt", "poweroff", "init"}
_DISK_TOOLS = {"fdisk", "sfdisk", "parted", "gdisk", "wipefs"}
_BLOCK_DEV_RE = re.compile(r"^/dev/(sd[a-z]|disk\d|nvme\d|mmcblk\d|hd[a-z]|vd[a-z]|xvd[a-z])")


def _hardcoded_deny(seg: Segment) -> Optional[str]:
    """Return a reason string if this segment is hardcoded-denied, else None."""
    a0 = seg.argv0
    if a0 in _POWER:
        return f"system power command ({a0})"
    if a0 in _DISK_TOOLS or a0.startswith("mkfs"):
        return f"disk format/partition tool ({a0})"
    if a0 == "dd":
        for arg in seg.args:
            if arg.startswith("of=/dev/"):
                return f"dd writing to a block device ({arg})"
    if seg.redirect_target and _BLOCK_DEV_RE.match(seg.redirect_target):
        return f"redirect target is a block device ({seg.redirect_target})"
    # `init 0` / `init 6` (deprecated runlevels) covered by _POWER above via argv0=="init"
    return None


# ============================================================
# Layer 3: default ask rules (delete intent, outside-workspace writes)
# ============================================================

_PY_DELETE_PATTERNS = (
    "shutil.rmtree", "os.unlink", "os.remove", "os.rmdir",
    ".unlink(", ".rmdir(",
)

# Read-only commands. Outside the workspace, ONLY these are allowed to run
# without asking; anything else with an outside-workspace target prompts. The
# list errs on the side of "I am sure this only reads" — when in doubt, leave a
# command out (a benign false-ask is one click; a missed write is silent damage).
# Built from POSIX + common extensions seen in real model traces.
_READ_ONLY_COMMANDS = frozenset({
    # navigation / listing
    "ls", "ll", "la", "tree", "pwd", "realpath", "readlink", "basename", "dirname",
    # reading text
    "cat", "head", "tail", "less", "more", "bat", "view", "zcat", "bzcat", "xzcat",
    # searching
    "grep", "egrep", "fgrep", "rg", "ag", "ack",
    # metadata / introspection
    "file", "stat", "test", "wc", "du", "df", "lsattr", "getfacl",
    "lsof", "ps", "uname", "hostname", "whoami", "id", "groups",
    "date", "uptime", "env", "printenv", "set", "alias",
    "which", "type", "command", "whereis", "where",
    # text-stream READS (no -i flags — those are caught below)
    "echo", "printf", "yes", "true", "false",
    "sort", "uniq", "cut", "paste", "comm", "diff", "join", "tr", "rev", "tac",
    "fold", "fmt", "expand", "unexpand", "nl",
    "awk", "gawk", "nawk", "sed",   # `sed -i` / `awk -i inplace` are checked separately
    "jq", "yq", "xmllint", "json_pp",
    "find",                          # `find -delete` / `-exec` / `-ok` checked separately
    # hashing / digest
    "md5", "md5sum", "sha1sum", "sha256sum", "sha384sum", "sha512sum", "shasum", "cksum", "b2sum",
    # encoding-only (no IO redirection beyond what we already detect)
    "base64", "base32", "uuencode", "uudecode", "xxd", "od", "hexdump",
    # archive *list* mode is fine; *extract* is a write — we conservatively bucket
    # "tar"/"unzip"/"zip" as NOT-read-only and require a path check below.
    # version control reads
    "git",   # `git clone`/`init`/`add`/etc. checked separately; default treat as ask if outside ws
    # gauge: `ping`, `host`, `dig`, `nslookup` — pure network reads (no fs writes).
    "ping", "host", "dig", "nslookup", "curl",   # curl checked separately for -o/-O
    "wget",                                       # wget checked separately for -O
    # python / node / bash etc are NEVER in this set — they can do anything.
})

# argv0s that LOOK read-only but become writes with specific flags. The
# predicate inspects argv (without argv0) and returns True when the call is
# mutating. Kept very explicit because false negatives here mean a write
# slipping through (e.g. `sed -i` editing a real file).
def _sed_in_place(args: list) -> bool:
    for a in args:
        # GNU `sed -i`, BSD `sed -i ''`, BSD `sed -i.bak` — all start with -i.
        # Long form is `--in-place`. Combined short flags like `-ibe` are
        # accepted by GNU sed too — same trigger.
        if a == "--in-place" or (a.startswith("-i") and not a.startswith("--")):
            return True
    return False


def _awk_in_place(args: list) -> bool:
    return "-i" in args and "inplace" in args


def _find_destructive(args: list) -> bool:
    return any(a in ("-delete", "-exec", "-execdir", "-ok", "-okdir") for a in args)


_INPLACE_EDITORS = {
    "sed":  _sed_in_place,
    "awk":  _awk_in_place,
    "gawk": _awk_in_place,
    "find": _find_destructive,
}

# argv0s where path args are positional but tucked behind named-flag pairs.
# Each returns the WRITE TARGET if the call would write (or copy/extract) outside
# the workspace, else None. Called only when the segment isn't already caught
# by the redirect / cp/mv/tee logic.
def _curl_output_target(args: list) -> Optional[str]:
    for i, a in enumerate(args):
        if a in ("-o", "--output", "-O", "--remote-name") and i + 1 < len(args):
            # -O writes to current dir under the URL's basename — we can't know
            # the full path statically, but cwd IS the workspace, so -O alone is
            # a workspace write. Only -o/--output with an explicit path matters.
            if a in ("-o", "--output"):
                return args[i + 1]
    return None


def _wget_output_target(args: list) -> Optional[str]:
    for i, a in enumerate(args):
        if a in ("-O", "--output-document") and i + 1 < len(args):
            return args[i + 1]
    return None


def _tar_extract_target(args: list) -> Optional[str]:
    """If this is `tar -x ... -C <dir>`, return <dir>; else None."""
    extracting = any(
        a in ("-x", "--extract", "--get") or (a.startswith("-") and "x" in a and not a.startswith("--"))
        for a in args
    )
    if not extracting:
        return None
    for i, a in enumerate(args):
        if a in ("-C", "--directory") and i + 1 < len(args):
            return args[i + 1]
    return None  # extract to cwd (workspace) — fine


def _tar_is_list_mode(args: list) -> bool:
    """tar -t / --list / -tf etc. are read-only. We treat any short-flag bundle
    containing 't' as list mode (e.g. `tar -tf foo.tar`)."""
    for a in args:
        if a in ("-t", "--list"):
            return True
        if a.startswith("-") and not a.startswith("--") and "t" in a:
            # short-flag bundle like -tf, -tvf, -tzf
            return True
    return False


def _git_target_dir(args: list) -> Optional[str]:
    """Sub-commands that clone/init into a non-cwd directory."""
    if not args:
        return None
    sub = args[0]
    if sub == "clone":
        # last non-flag arg is the directory (if user gave one); else cwd
        non_flags = [a for a in args[1:] if not a.startswith("-")]
        if len(non_flags) >= 2:
            return non_flags[-1]   # url + dir → dir
    if sub == "init":
        non_flags = [a for a in args[1:] if not a.startswith("-")]
        if non_flags:
            return non_flags[0]
    return None


def _detect_delete_target(seg: Segment) -> Optional[str]:
    """Return a representative target path if this segment deletes files, else
    None. We only need ONE target for the prompt — best-effort, not exhaustive.
    Returns '<py>' / '<sh>' for embedded-script deletions where the path can't
    be statically extracted."""
    a0 = seg.argv0
    if a0 == "rm":
        for arg in seg.args:
            if not arg.startswith("-"):
                return arg
        return "(no path argument)"
    if a0 == "shred":
        for arg in seg.args:
            if not arg.startswith("-"):
                return arg
        return "(no path argument)"
    if a0 == "find" and "-delete" in seg.args:
        # find's first non-flag arg is the search root.
        for arg in seg.args:
            if not arg.startswith("-"):
                return arg
        return "."
    if a0 in ("python", "python3") and seg.inner_script:
        if any(p in seg.inner_script for p in _PY_DELETE_PATTERNS):
            return "<inside python -c>"
    return None


# Heuristic: does this string look like a path argument worth checking?
# Args without "/" and without a clear file-ish suffix are unlikely paths
# (URLs, flags-as-values, regex strings, numbers). Absolute paths and
# anything containing "/" are always considered.
_PATHISH_SUFFIXES = (
    ".txt", ".md", ".json", ".csv", ".tsv", ".log", ".py", ".js", ".ts",
    ".html", ".htm", ".xml", ".yml", ".yaml", ".toml", ".ini", ".cfg",
    ".sh", ".bash", ".zsh", ".pdf", ".png", ".jpg", ".jpeg", ".gif",
    ".webp", ".svg", ".mp3", ".mp4", ".mov", ".wav", ".tar", ".gz",
    ".tgz", ".zip", ".bz2", ".xz", ".7z", ".rar", ".db", ".sqlite",
    ".docx", ".xlsx", ".pptx",
)


def _looks_pathish(s: str) -> bool:
    if not s or s.startswith("-"):
        return False
    if "/" in s:
        return True
    return s.lower().endswith(_PATHISH_SUFFIXES)


_PY_WRITE_TOKENS = (
    # Built-in / pathlib / os / shutil writes — `open()` is handled separately
    # because its mode kwarg distinguishes read from write.
    ".write(", ".write_text(", ".write_bytes(", ".touch(",
    "mkdir(", "makedirs(", "os.rename(", "os.replace(", "shutil.copy",
    "shutil.move", "shutil.make_archive", "ZipFile(", "tarfile.open(",
    # network → fs
    "urllib.request.urlretrieve", "urlretrieve(",
)

# Match `open('path', 'w')` / `open("path", 'a')` / `open('path', 'xb+')` etc.
# Mode chars w/a/x are unambiguous writes; r is a read; r+ updates but is rare
# enough to lump into "ask" along with w/a/x. Bare `open('path')` defaults to
# 'r' and is a READ — this regex requires an explicit mode arg.
_PY_OPEN_WRITE_RE = re.compile(
    r"""open\s*\(\s*['"][^'"]+['"]\s*,\s*['"]([^'"]*)['"]""",
)


def _py_open_is_write(script: str) -> bool:
    for m in _PY_OPEN_WRITE_RE.finditer(script):
        mode = m.group(1)
        if any(c in mode for c in ("w", "a", "x")) or "+" in mode:
            return True
    return False


def _detect_outside_workspace_write(seg: Segment, workspace: str) -> Optional[str]:
    """Return the OUTSIDE-WORKSPACE path this segment would mutate/create, or
    None if all of its mutation surface is inside the workspace (or it's a
    pure read).

    Policy: outside the workspace, only commands in _READ_ONLY_COMMANDS are
    allowed to run silently. Everything else asks if it touches an
    outside-workspace path. Read-only commands with mutate flags (sed -i,
    find -delete, awk -i inplace) are demoted out of the read-only bucket.
    """
    a0 = seg.argv0

    # 1. Explicit redirects (`>`/`>>` etc.) — caught regardless of argv0.
    if seg.redirect_target and _path_outside_workspace(seg.redirect_target, workspace):
        return seg.redirect_target

    # 2. cp / mv / rsync / install — destination is the LAST non-flag arg. The
    # SOURCES are reads (even if outside the workspace) and must NOT trigger
    # ask. Return early to bypass the catch-all step 8 which would otherwise
    # flag the source path.
    if a0 in ("cp", "mv", "rsync", "install"):
        non_flags = [a for a in seg.args if not a.startswith("-")]
        if len(non_flags) >= 2 and _path_outside_workspace(non_flags[-1], workspace):
            return non_flags[-1]
        return None  # destination is in workspace (or no dest given) — sources are reads

    # 3. tee — first non-flag arg.
    if a0 == "tee":
        for arg in seg.args:
            if not arg.startswith("-"):
                if _path_outside_workspace(arg, workspace):
                    return arg
                break

    # 4. curl/wget output flags.
    if a0 == "curl":
        target = _curl_output_target(seg.args)
        if target and _path_outside_workspace(target, workspace):
            return target
        return None  # curl without -o is just a network read
    if a0 == "wget":
        target = _wget_output_target(seg.args)
        if target and _path_outside_workspace(target, workspace):
            return target
        # wget without -O writes to a basename-derived file in cwd (workspace), so OK.
        return None

    # 5. tar — extract (-x) is a write; create (-c) writes the archive; list
    # (-t / --list) is read-only and never triggers regardless of where the
    # archive lives.
    if a0 == "tar":
        if _tar_is_list_mode(seg.args):
            return None
        target = _tar_extract_target(seg.args)
        if target and _path_outside_workspace(target, workspace):
            return target
        # tar -c without -f or with -f to outside ws — caught by step 8 below
        # (positional args).

    # 6. git clone/init into outside dir
    if a0 == "git":
        target = _git_target_dir(seg.args)
        if target and _path_outside_workspace(target, workspace):
            return target

    # 7. Read-only command bypass — but only if no in-place flags.
    is_read_only = a0 in _READ_ONLY_COMMANDS
    if is_read_only and a0 in _INPLACE_EDITORS and _INPLACE_EDITORS[a0](seg.args):
        is_read_only = False

    if is_read_only:
        # Read-only argv0 (sort, grep, head, ...): paths it touches are reads.
        # Allow regardless of where they live.
        return None

    # 8. argv0 not in the read-only set → treat any outside-workspace path arg
    #    as a write/mutate. This catches touch/mkdir/vim/nano/python-script-path/
    #    chmod/chown/ln, plus anything else we haven't listed. False asks here
    #    are by design — outside the workspace, default is read-only.
    for arg in seg.args:
        if _looks_pathish(arg) and _path_outside_workspace(arg, workspace):
            return arg

    # 9. Embedded scripts (python -c / node -e / bash -c): scan for write
    #    operations on absolute outside-workspace paths.
    if seg.inner_script:
        if a0 in ("python", "python3"):
            has_write = (
                any(t in seg.inner_script for t in _PY_WRITE_TOKENS)
                or _py_open_is_write(seg.inner_script)
            )
            if has_write:
                p = _first_outside_abs_path(seg.inner_script, workspace)
                if p:
                    return p
        # node -e / -p
        if a0 in ("node", "nodejs"):
            for tok in ("writeFileSync", "appendFileSync", "createWriteStream",
                        "mkdirSync", "renameSync", "copyFileSync", "unlinkSync"):
                if tok in seg.inner_script:
                    p = _first_outside_abs_path(seg.inner_script, workspace)
                    if p:
                        return p
                    break

    return None


def _first_outside_abs_path(text: str, workspace: str) -> Optional[str]:
    """Find the first quoted path in `text` that resolves outside the
    workspace. Used to surface a representative target for embedded
    -c/-e scripts. Matches absolute (`/...`), home-relative (`~/...`), and
    env-var (`$HOME/...`, `${HOME}/...`) path literals."""
    pattern = r"""['"]((?:/|~|\$\{?\w+\}?/)[^'"\s]+)['"]"""
    for m in re.finditer(pattern, text):
        p = m.group(1)
        if _path_outside_workspace(p, workspace):
            return p
    return None


def _expand_shell_path(path: str) -> str:
    """Expand `~`, `~user`, and `$VAR`/`${VAR}` the way bash would, using the
    server process's environment. Without this, the model writing
    `> ~/Desktop/x` or `> $HOME/Desktop/x` slips past _path_outside_workspace
    because the literal token isn't absolute and gets joined to the workspace
    instead. The model and the server run as the same user on the same box,
    so HOME/USER/etc. expand identically — what bash would do, this does."""
    if not path:
        return path
    return os.path.expandvars(os.path.expanduser(path))


def _path_outside_workspace(path: str, workspace: str) -> bool:
    """True if `path` (resolved as the shell would, relative to workspace)
    falls outside `workspace`. /dev/null and friends are NOT outside in the
    sense we care about — they're nowhere; we already block real block devices
    in Layer 1."""
    if not path:
        return False
    # Pseudo-files we deliberately don't flag: /dev/null, /dev/stdout, /dev/stderr.
    if path in ("/dev/null", "/dev/stdout", "/dev/stderr"):
        return False
    expanded = _expand_shell_path(path)
    p = expanded if os.path.isabs(expanded) else os.path.join(workspace, expanded)
    try:
        rp = os.path.realpath(p)
        rw = os.path.realpath(workspace)
    except OSError:
        return False
    if not rp.startswith("/"):
        return False
    try:
        return os.path.commonpath([rp, rw]) != rw
    except ValueError:
        return True  # different drives on Windows etc. -> definitively outside


def _default_ask_rules(seg: Segment, workspace: str) -> Optional[Decision]:
    target = _detect_delete_target(seg)
    if target is not None:
        prefix_dir = os.path.dirname(target) + "/" if target.startswith("/") else ""
        return Decision(
            verdict="ask",
            reason=f"delete operation (target: {target})",
            rule_name="default:delete_intent",
            target_paths=[target],
            suggested_prefix=({"argv0": seg.argv0, "path_prefix": prefix_dir}
                              if prefix_dir else {"argv0": seg.argv0}),
        )
    write_target = _detect_outside_workspace_write(seg, workspace)
    if write_target:
        prefix_dir = os.path.dirname(write_target) + "/"
        return Decision(
            verdict="ask",
            reason=f"writing outside workspace ({write_target})",
            rule_name="default:outside_workspace_write",
            target_paths=[write_target],
            suggested_prefix={"argv0": seg.argv0, "path_prefix": prefix_dir},
        )
    return None


# ============================================================
# Layer 2: user JSON rules
# ============================================================

def load_rules(path: str = SHELL_PERMISSIONS_PATH) -> list:
    """Load the user rule list. Missing file or malformed JSON -> []. We never
    crash on a bad permissions file; an unreadable file just means 'no user
    rules', which is the safe degradation (Layer 1 + 3 still apply)."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return []
    rules = data.get("rules") if isinstance(data, dict) else None
    return rules if isinstance(rules, list) else []


def save_rules(rules: list, path: str = SHELL_PERMISSIONS_PATH) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"rules": rules}, fh, indent=2, ensure_ascii=False)


def append_rule(rule: dict, path: str = SHELL_PERMISSIONS_PATH) -> None:
    """Append one rule and persist. New rules go to the FRONT so a user's
    most-recent allow takes precedence over older catch-all rules — first
    match wins, so position matters."""
    rules = load_rules(path)
    rules.insert(0, rule)
    save_rules(rules, path)


def _match_user_rule(seg: Segment, rule: dict) -> bool:
    """Does this rule's `match` block fit this segment?"""
    m = rule.get("match") or {}
    if not isinstance(m, dict):
        return False
    if "argv0" in m and m["argv0"] != seg.argv0:
        return False
    if "exact_command" in m and m["exact_command"] != seg.raw.strip():
        return False
    if "path_prefix" in m:
        # Expand BOTH sides so a rule written as `~/Desktop/` matches a
        # command containing `~/Desktop/x` (also expanded), AND so the
        # canonical `/Users/me/Desktop/` form a UI-saved rule uses still
        # matches a model command that wrote `~/Desktop/x`.
        prefix = _expand_shell_path(m["path_prefix"])
        candidates = [a for a in seg.args if not a.startswith("-")]
        if seg.redirect_target:
            candidates.append(seg.redirect_target)
        if not any(_resolve_for_match(c).startswith(prefix) for c in candidates):
            return False
    return True


def _resolve_for_match(p: str) -> str:
    """Return the path in the form used for prefix comparison. We expand `~`
    and `$VAR` the way bash would so a rule like `path_prefix: /Users/me/`
    matches a model command containing `~/foo` (which expanduser turns into
    `/Users/me/foo`). We DO NOT realpath — that would break /tmp/* matching
    on macOS where /tmp is a symlink to /private/tmp and would suddenly fail
    to start with /tmp/."""
    return _expand_shell_path(p) if p else ""


def _match_user_rules(seg: Segment, rules: list) -> Optional[Decision]:
    for rule in rules:
        if _match_user_rule(seg, rule):
            verdict = rule.get("decision", "ask")
            return Decision(
                verdict=verdict,
                reason=f"user rule '{rule.get('name', '<unnamed>')}': {verdict}",
                rule_name=f"user:{rule.get('name', '<unnamed>')}",
            )
    return None


# ============================================================
# Command parsing
# ============================================================

# Shell operators that separate independent commands. Order matters: longer
# first so we don't split `&&` into two `&`s.
_OPERATORS = ("||", "&&", ";", "|", "&")


def _split_segments(command: str) -> list[str]:
    """Split a command string at top-level shell operators (||, &&, ;, |, &).
    Quoted regions (single, double, backtick) are protected — operators inside
    them stay literal. Not a full shell parser; good enough for the things
    real models emit."""
    out: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(command)
    quote = None  # current quote char, or None
    while i < n:
        c = command[i]
        if quote:
            buf.append(c)
            if c == quote and command[i - 1:i] != "\\":
                quote = None
            i += 1
            continue
        if c in ("'", '"', "`"):
            quote = c
            buf.append(c)
            i += 1
            continue
        # Try to match a multi-char operator first.
        matched = False
        for op in _OPERATORS:
            if command[i:i + len(op)] == op:
                seg = "".join(buf).strip()
                if seg:
                    out.append(seg)
                buf = []
                i += len(op)
                matched = True
                break
        if matched:
            continue
        buf.append(c)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


def _parse_segment(seg_raw: str) -> Segment:
    """Parse one segment into a Segment record. Best-effort: shlex with posix
    rules; on parse failure (unbalanced quotes), fall back to whitespace split
    and skip redirect detection."""
    seg = Segment(raw=seg_raw)
    try:
        toks = shlex.split(seg_raw, posix=True)
    except ValueError:
        toks = seg_raw.split()
    if not toks:
        return seg

    # Walk tokens, peeling off `>`/`>>`/`<` redirects so they don't get
    # mistaken for argv. We support `>file`, `> file`, `2>file`, `&>file`.
    cleaned: list[str] = []
    j = 0
    while j < len(toks):
        t = toks[j]
        m = re.match(r"^(\d?>>?|&>|<)(.*)$", t)
        if m:
            target = m.group(2) or (toks[j + 1] if j + 1 < len(toks) else "")
            if not m.group(2):
                j += 1
            # Only `>` / `>>` (and `&>`, `1>`, `2>`) are output redirects we care about.
            if ">" in m.group(1):
                seg.redirect_target = target
            j += 1
            continue
        cleaned.append(t)
        j += 1

    if not cleaned:
        return seg
    # argv0: strip leading path / shell-quoted-self / `\`-escaped form
    seg.argv0 = os.path.basename(cleaned[0]).lstrip("\\")
    seg.args = cleaned[1:]

    # Detect embedded scripts. The argv0 -> flag mapping varies:
    #   bash/sh/zsh/python/python3 → `-c <script>` (POSIX standard)
    #   node/nodejs/ruby/perl      → `-e <script>` (Eval)
    # Many CLI variants pass <flag> <script> as the first non-flag pair.
    if seg.argv0 in ("bash", "sh", "zsh", "python", "python3"):
        flag = "-c"
    elif seg.argv0 in ("node", "nodejs", "ruby", "perl"):
        flag = "-e"
    else:
        flag = None
    if flag and flag in seg.args:
        ci = seg.args.index(flag)
        if ci + 1 < len(seg.args):
            seg.inner_script = seg.args[ci + 1]
    return seg


def parse_segments(command: str) -> list[Segment]:
    return [_parse_segment(s) for s in _split_segments(command)]


# ============================================================
# Main entry point: evaluate()
# ============================================================

def _evaluate_segment(seg: Segment, workspace: str, rules: list) -> Decision:
    """Run all 3 layers on ONE segment. Recurses into bash/sh -c inner script."""
    # Layer 1: hardcoded deny.
    reason = _hardcoded_deny(seg)
    if reason:
        return Decision(verdict="deny", reason=reason, rule_name="hardcoded_deny")

    # Recurse into `bash -c "<inner>"` etc. Whatever the inner shell command
    # would be denied/asked counts at this level. Python -c is NOT recursed
    # (no shell semantics inside); _detect_delete_target handles its content.
    if seg.argv0 in ("bash", "sh", "zsh") and seg.inner_script:
        inner_decision = evaluate(seg.inner_script, workspace, rules=rules)
        if inner_decision.verdict != "allow":
            # Re-tag the rule with an "inner:" prefix so the trace shows where
            # the deny / ask came from.
            return Decision(
                verdict=inner_decision.verdict,
                reason=f"inside {seg.argv0} -c: {inner_decision.reason}",
                rule_name=f"inner:{inner_decision.rule_name}",
                target_paths=inner_decision.target_paths,
                suggested_prefix=inner_decision.suggested_prefix,
            )

    # Layer 2: user rules.
    user = _match_user_rules(seg, rules)
    if user:
        return user

    # Layer 3: default ask rules.
    default = _default_ask_rules(seg, workspace)
    if default:
        return default

    return Decision(verdict="allow", reason="no rule matched", rule_name="default:allow")


def evaluate(command: str, workspace: str, rules: Optional[list] = None) -> Decision:
    """Evaluate `command` against the 3-layer permission model.

    Composite commands (with ;, &&, |, etc.) are split into segments; the
    STRICTEST verdict across segments wins, with deny > ask > allow. The
    returned Decision carries the strictest segment's reason — that's the one
    that needs the user's attention.
    """
    if rules is None:
        rules = load_rules()
    decisions = [_evaluate_segment(s, workspace, rules) for s in parse_segments(command)]
    if not decisions:
        return Decision(verdict="allow", reason="empty command", rule_name="default:allow")
    # Strictest wins.
    order = {"allow": 0, "ask": 1, "deny": 2}
    return max(decisions, key=lambda d: order[d.verdict])


# ============================================================
# Approval registry (cross-thread rendezvous for ask flow)
# ============================================================

_PENDING_LOCK = threading.Lock()
_PENDING: dict = {}  # approval_id -> {"event": Event, "decision": str|None, "info": dict, "created": float}


def make_pending(info: dict) -> str:
    """Register a pending approval. Returns approval_id. The caller must yield
    an event upstream containing this id, then call wait_for_decision(id)."""
    aid = uuid.uuid4().hex
    with _PENDING_LOCK:
        _PENDING[aid] = {
            "event": threading.Event(),
            "decision": None,
            "info": info,
            "created": time.time(),
        }
    return aid


def respond(approval_id: str, decision: str) -> bool:
    """Set a pending approval's decision and unblock any waiter. Returns True
    if a pending entry was found and resolved, False otherwise (already
    answered, expired, or never existed). Decision should be one of
    'allow_once', 'allow_remember', 'deny'."""
    with _PENDING_LOCK:
        entry = _PENDING.get(approval_id)
        if not entry:
            return False
        entry["decision"] = decision
        entry["event"].set()
    return True


def wait_for_decision(approval_id: str, timeout: float = SHELL_APPROVAL_TIMEOUT,
                      cancel=None) -> str:
    """Block until a respond() arrives for this id, or timeout, or cancel
    fires. Returns the decision string ('allow_once'/'allow_remember'/'deny');
    on timeout or cancel returns 'deny' (safe default — the user walked away
    or stopped the turn). `cancel` is an optional threading.Event.

    Headless short-circuit: when config.SHELL_APPROVAL_POLICY is set (benchmarks,
    scratch scripts, any non-interactive driver), resolve IMMEDIATELY with that
    policy instead of blocking. 'allow_once' lets every non-Layer-1 command run
    (Layer 1 deny never reaches here — it errors out earlier in _prepare_command),
    which is the "only the hardcoded layer blocks, everything else passes"
    benchmark mode. Any value other than the respond() verdicts falls back to
    'deny'. This makes the approval flow non-blocking without a per-driver event
    handler or a leftover ~/.mano-alto/shell_permissions.json catch-all file."""
    if SHELL_APPROVAL_POLICY:
        with _PENDING_LOCK:
            _PENDING.pop(approval_id, None)
        if SHELL_APPROVAL_POLICY in ("allow_once", "allow_remember", "deny"):
            return SHELL_APPROVAL_POLICY
        return "deny"
    with _PENDING_LOCK:
        entry = _PENDING.get(approval_id)
    if not entry:
        return "deny"  # never registered or already cleaned up
    deadline = time.monotonic() + timeout
    while True:
        # Slice the wait so we can poll cancel without leaving the event
        # waiter dangling. 0.2s is short enough to feel responsive on Stop.
        slice_left = min(0.2, deadline - time.monotonic())
        if slice_left <= 0:
            break
        if entry["event"].wait(timeout=slice_left):
            break
        if cancel is not None and cancel.is_set():
            break
    with _PENDING_LOCK:
        decision = entry["decision"] if entry["event"].is_set() else None
        _PENDING.pop(approval_id, None)
    return decision or "deny"


def cancel_pending(approval_id: str) -> None:
    """Force-resolve a pending approval as deny. Used when a session is
    stopped mid-ask so the shell tool's wait doesn't dangle."""
    respond(approval_id, "deny")


def get_pending_info(approval_id: str) -> Optional[dict]:
    """Read the metadata of a pending approval (for the HTTP handler so it can
    persist a remember-rule based on the original command + suggested_prefix
    without re-parsing)."""
    with _PENDING_LOCK:
        entry = _PENDING.get(approval_id)
        return dict(entry["info"]) if entry else None
