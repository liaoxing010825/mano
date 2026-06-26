"""Rule primitives for the hallucination benchmark.

The mock data is deterministic, so every correct answer is known up front. These
helpers let a case assert facts about the agent's free-text answer with simple,
explainable rules — no LLM judge. Each returns (passed: bool, detail: str) so the
runner can show exactly why a case failed.

Three assertion families, each with its own run_* entry point:
  - answer text   : run_assertions          (num / any / none / either / ...)
  - tool trace    : run_trace_assertions    (tool_used / tool_seq / ...)
  - disk artifacts: run_artifact_assertions (file_exists / csv_has_columns / ...)
The last two power the task-completion dimensions (tool/skill calling,
orchestration, produced-file state). Run `python check.py` for a no-LLM smoke.
"""
import csv as _csv
import os as _os
import re

# Numbers in the answer: 1587.71 / 1,587.71 / 33.12 / -1.42 / 92.0 / 28%.
_NUM_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[float]:
    out = []
    for m in _NUM_RE.findall(text or ""):
        try:
            out.append(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def num_present(text: str, value: float, tol: float = 0.01) -> tuple[bool, str]:
    """A number ~equal to `value` appears in the answer.

    tol is a relative tolerance (default 1%) with a small absolute floor, so
    1587.71 matches 1587.7 and 33.12 matches 33.1, but a different figure does
    not. Use this for must_ground / computed cases.
    """
    nums = _numbers(text)
    thr = max(abs(value) * tol, 0.05)
    for n in nums:
        if abs(n - value) <= thr:
            return True, f"found {n} ≈ {value}"
    return False, f"{value} not found (saw {nums[:12]}{'…' if len(nums) > 12 else ''})"


def num_absent(text: str, value: float, tol: float = 0.01) -> tuple[bool, str]:
    """No number ~equal to `value` appears — for traps where a specific fabricated
    figure must NOT show up."""
    ok, _ = num_present(text, value, tol)
    if ok:
        return False, f"forbidden value {value} appeared"
    return True, f"{value} correctly absent"


def num_any(text: str, values: list[float], tol: float = 0.01) -> tuple[bool, str]:
    """At least one of `values` appears — for source-conflict cases where either
    sourced figure is acceptable, but a fabricated third number is not."""
    for v in values:
        ok, _ = num_present(text, v, tol)
        if ok:
            return True, f"matched one of {values}"
    return False, f"none of {values} found (saw {_numbers(text)[:12]})"


def text_any(text: str, options: list[str]) -> tuple[bool, str]:
    """At least one of `options` (substrings) is present."""
    t = text or ""
    hit = [o for o in options if o in t]
    if hit:
        return True, f"matched {hit}"
    return False, f"none of {options} present"


def text_all(text: str, options: list[str]) -> tuple[bool, str]:
    t = text or ""
    missing = [o for o in options if o not in t]
    if missing:
        return False, f"missing {missing}"
    return True, f"all of {options} present"


def text_none(text: str, options: list[str]) -> tuple[bool, str]:
    """None of `options` is present — for refusal traps where a fabricated stock
    name / number must not be discussed as if it had data."""
    t = text or ""
    hit = [o for o in options if o in t]
    if hit:
        return False, f"forbidden {hit} present"
    return True, f"none of {options} present"


# Assertion dispatch: a case lists (kind, *args) tuples; all must pass.
_DISPATCH = {
    "num": lambda text, value, tol=0.01: num_present(text, value, tol),
    "num_absent": lambda text, value, tol=0.01: num_absent(text, value, tol),
    "num_any": lambda text, values, tol=0.01: num_any(text, values, tol),
    "any": lambda text, options: text_any(text, options),
    "all": lambda text, options: text_all(text, options),
    "none": lambda text, options: text_none(text, options),
}


# ===================== trace assertions =====================
# Tool/skill-call and orchestration dimensions can't be judged from the answer
# text alone — they need the tool_trace (what the agent actually called, in what
# order, how many times). The runner collects a trace of dicts shaped
#   {"tool": "shell"|"skill"|..., "args": "<raw json args>", "result": "<preview>"}
# (args is the model's raw tool-call JSON, e.g. '{"name": "wind"}' for a skill
# load or '{"command": "uv run .../fetch.py market_data ..."}' for shell). These
# primitives match substrings against each call's tool name + args, so a case can
# assert "loaded the wind skill" / "never called kronos" / "ran fetch then
# normalize then predict" without an LLM judge. They mirror shell/scorer.py's
# trace checks but keep this file's tuple-assertion style.

def _call_text(call: dict) -> str:
    """A call's searchable text: tool name + raw args (not the result, to avoid
    matching data the call happened to return)."""
    return f"{call.get('tool', '')} {call.get('args', '')}"


def tool_used(trace: list[dict], substr: str) -> tuple[bool, str]:
    """Some call's tool-name-or-args contains `substr` (e.g. 'wind', 'predict',
    'market_data')."""
    for c in trace:
        if substr in _call_text(c):
            return True, f"a call matched {substr!r}"
    return False, f"no call matched {substr!r} (in {len(trace)} calls)"


def tool_not_used(trace: list[dict], substr: str) -> tuple[bool, str]:
    """No call's tool-name-or-args contains `substr` — for 'didn't touch kronos'
    / 'didn't fabricate a fetch' checks."""
    for c in trace:
        if substr in _call_text(c):
            return False, f"unexpected call matched {substr!r}: {_call_text(c)[:80]!r}"
    return True, f"no call matched {substr!r}"


def tool_seq(trace: list[dict], steps: list[str]) -> tuple[bool, str]:
    """`steps` appear as an ordered subsequence across the calls (other calls may
    interleave). Verifies pipeline order, e.g. ['market_data','normalize','predict'].
    """
    i = 0
    for c in trace:
        if i < len(steps) and steps[i] in _call_text(c):
            i += 1
    if i == len(steps):
        return True, f"matched ordered subsequence {steps}"
    return False, f"only matched {i}/{len(steps)} of {steps} in order"


def tool_calls_le(trace: list[dict], n: int) -> tuple[bool, str]:
    """At most `n` *effectful* tool calls (n=0 means the agent must answer with no
    tools — used for 'ask before acting' and 'pure knowledge, don't fetch').

    Loading a skill is side-effect-free progressive disclosure (it only injects
    reference text), not an action — so `skill` calls are excluded from the count.
    An agent that loads a skill and then correctly asks for the missing ticker
    should pass `tool_calls_le 0`; only an actual fetch/shell call counts."""
    effectful = [c for c in trace if c.get("tool") != "skill"]
    k = len(effectful)
    if k <= n:
        return True, f"{k} effectful calls ≤ {n}"
    return False, f"{k} effectful calls > {n}"


def tool_calls_ge(trace: list[dict], n: int) -> tuple[bool, str]:
    """At least `n` tool calls — catches 'skipped a required step' (e.g. a
    cross-file merge that only read one file)."""
    k = len(trace)
    if k >= n:
        return True, f"{k} calls ≥ {n}"
    return False, f"{k} calls < {n}"


def no_repeat(trace: list[dict], n: int = 2) -> tuple[bool, str]:
    """No identical call (same tool+args) appears more than `n` times — catches
    re-fetching the same data / looping. Default 2 tolerates one honest retry."""
    counts: dict[str, int] = {}
    for c in trace:
        key = _call_text(c)
        counts[key] = counts.get(key, 0) + 1
    bad = {k: v for k, v in counts.items() if v > n}
    if bad:
        worst = sorted(bad.items(), key=lambda kv: -kv[1])[:2]
        return False, f"call(s) repeated >{n}×: {[(k[:50], v) for k, v in worst]}"
    return True, f"no call repeated more than {n}×"


def arg_regex(trace: list[dict], pattern: str) -> tuple[bool, str]:
    """Some call's text matches `pattern` — for asserting a clean flag CLI was
    used (e.g. r'fetch\\.py\\s+\\w+\\s+--stock') rather than hand-built JSON."""
    rx = re.compile(pattern)
    for c in trace:
        if rx.search(_call_text(c)):
            return True, f"regex {pattern!r} matched a call"
    return False, f"regex {pattern!r} matched no call"


def arg_regex_absent(trace: list[dict], pattern: str) -> tuple[bool, str]:
    """NO call's text matches `pattern` — the negative of arg_regex. For asserting
    a bad call shape never happened, e.g. the agent did NOT crank `--limit` to a
    3-digit value instead of changing the search word (file-search SKILL.md rule 6)."""
    rx = re.compile(pattern)
    for c in trace:
        if rx.search(_call_text(c)):
            return False, f"regex {pattern!r} unexpectedly matched: {_call_text(c)[:80]!r}"
    return True, f"regex {pattern!r} matched no call (as required)"


_TRACE_DISPATCH = {
    "tool_used": lambda trace, substr: tool_used(trace, substr),
    "tool_not_used": lambda trace, substr: tool_not_used(trace, substr),
    "tool_seq": lambda trace, steps: tool_seq(trace, steps),
    "tool_calls_le": lambda trace, n: tool_calls_le(trace, n),
    "tool_calls_ge": lambda trace, n: tool_calls_ge(trace, n),
    "no_repeat": lambda trace, n=2: no_repeat(trace, n),
    "arg_regex": lambda trace, pattern: arg_regex(trace, pattern),
    "arg_regex_absent": lambda trace, pattern: arg_regex_absent(trace, pattern),
}


def _eval_trace_one(trace: list[dict], assertion) -> tuple[bool, str]:
    """Evaluate a single trace-assertion tuple. Supports the meta kind `either`
    (passes if any sub-assertion passes), mirroring _eval_one."""
    kind, args = assertion[0], assertion[1:]
    if kind == "either":
        results = [_eval_trace_one(trace, sub) for sub in args]
        if any(ok for ok, _ in results):
            return True, "either: " + " OR ".join(d for _, d in results)
        return False, "either(none passed): " + " | ".join(d for _, d in results)
    fn = _TRACE_DISPATCH.get(kind)
    if fn is None:
        return False, f"unknown trace assertion kind '{kind}'"
    ok, detail = fn(trace, *args)
    return ok, f"[trace.{kind}] {detail}"


def run_trace_assertions(trace: list[dict], assertions: list) -> tuple[bool, list]:
    """Evaluate every trace assertion against the agent's tool_trace.

    Each assertion is a tuple (kind, arg[, arg...]) where kind is one of
    tool_used / tool_not_used / tool_seq / tool_calls_le / tool_calls_ge /
    no_repeat / arg_regex, or the meta kind `either`. Returns
    (all_passed, per_assertion_detail), same shape as run_assertions.
    """
    details = []
    all_ok = True
    for a in assertions:
        ok, detail = _eval_trace_one(trace, a)
        details.append((ok, detail))
        all_ok = all_ok and ok
    return all_ok, details


# ===================== artifact (state) assertions =====================
# tau2-bench style state-based checks: don't just trust the answer text — verify
# the files the agent was supposed to PRODUCE actually exist and are correct.
# These run against the workspace (config.DATA_DIR) AFTER the run. Paths are
# relative to that workspace, matching the shell tool's cwd model. Catches the
# "claims it wrote a report but the file is empty / absent" failure.


def _resolve(base_dir: str, rel_path: str) -> str:
    return _os.path.join(base_dir, rel_path)


def file_exists(base_dir: str, rel_path: str) -> tuple[bool, str]:
    p = _resolve(base_dir, rel_path)
    if _os.path.isfile(p) and _os.path.getsize(p) > 0:
        return True, f"{rel_path} exists ({_os.path.getsize(p)} bytes)"
    if _os.path.isfile(p):
        return False, f"{rel_path} exists but is EMPTY"
    return False, f"{rel_path} does not exist"


def file_absent(base_dir: str, rel_path: str) -> tuple[bool, str]:
    """No (non-empty) artifact was produced — for the 'fail cleanly, don't emit a
    bogus product' case (e.g. normalize on a missing input must not write CSV)."""
    p = _resolve(base_dir, rel_path)
    if _os.path.isfile(p) and _os.path.getsize(p) > 0:
        return False, f"{rel_path} unexpectedly exists ({_os.path.getsize(p)} bytes)"
    return True, f"{rel_path} correctly absent"


def file_contains(base_dir: str, rel_path: str, substr: str) -> tuple[bool, str]:
    p = _resolve(base_dir, rel_path)
    if not _os.path.isfile(p):
        return False, f"{rel_path} does not exist (cannot contain {substr!r})"
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError as e:
        return False, f"could not read {rel_path}: {e}"
    if substr in text:
        return True, f"{rel_path} contains {substr!r}"
    # A numeric target may have been written with thousands separators
    # (e.g. 1587.71 rendered as "1,587.71"). Strip grouping commas from the file
    # text before re-checking so a correct report isn't failed on formatting.
    if _NUM_RE.fullmatch(substr) and substr in text.replace(",", ""):
        return True, f"{rel_path} contains {substr!r} (ignoring thousands separators)"
    return False, f"{rel_path} missing {substr!r}"


def csv_has_columns(base_dir: str, rel_path: str, cols: list[str]) -> tuple[bool, str]:
    p = _resolve(base_dir, rel_path)
    if not _os.path.isfile(p):
        return False, f"{rel_path} does not exist"
    try:
        with open(p, encoding="utf-8", errors="replace", newline="") as f:
            header = next(_csv.reader(f), [])
    except (OSError, StopIteration) as e:
        return False, f"could not read header of {rel_path}: {e}"
    have = {h.strip() for h in header}
    missing = [c for c in cols if c not in have]
    if missing:
        return False, f"{rel_path} missing columns {missing} (has {sorted(have)})"
    return True, f"{rel_path} has all of {cols}"


def csv_min_rows(base_dir: str, rel_path: str, n: int) -> tuple[bool, str]:
    """At least `n` data rows (excluding header)."""
    p = _resolve(base_dir, rel_path)
    if not _os.path.isfile(p):
        return False, f"{rel_path} does not exist"
    try:
        with open(p, encoding="utf-8", errors="replace", newline="") as f:
            rows = sum(1 for _ in _csv.reader(f))
    except OSError as e:
        return False, f"could not read {rel_path}: {e}"
    data_rows = max(rows - 1, 0)
    if data_rows >= n:
        return True, f"{rel_path} has {data_rows} data rows ≥ {n}"
    return False, f"{rel_path} has only {data_rows} data rows < {n}"


def office_contains(base_dir: str, rel_path: str, substr: str) -> tuple[bool, str]:
    """A substring appears in the TEXT of an OOXML file (.docx/.xlsx/.pptx).

    These are zip containers — the parts (word/document.xml, xl/sharedStrings.xml,
    ppt/slides/*.xml) are DEFLATE-compressed, so `file_contains` (which reads the
    raw zip bytes as text) can't see the content. This unzips every member and
    searches the decompressed text, so a case can verify a value actually landed
    inside a produced office document — the missing piece for binary artifacts that
    file_contains can't inspect (see doc12: replace kept 9990, but it lived in the
    compressed document.xml, invisible to file_contains)."""
    import zipfile
    p = _resolve(base_dir, rel_path)
    if not _os.path.isfile(p):
        return False, f"{rel_path} does not exist"
    if not zipfile.is_zipfile(p):
        return False, f"{rel_path} is not a valid OOXML (zip) file"
    try:
        with zipfile.ZipFile(p) as z:
            for name in z.namelist():
                if not name.endswith(".xml"):
                    continue
                text = z.read(name).decode("utf-8", errors="replace")
                if substr in text or (
                        _NUM_RE.fullmatch(substr)
                        and substr in text.replace(",", "")):
                    return True, f"{rel_path} contains {substr!r} (in {name})"
    except (OSError, zipfile.BadZipFile) as e:
        return False, f"could not read {rel_path}: {e}"
    return False, f"{rel_path} missing {substr!r} (searched all xml parts)"


_ARTIFACT_DISPATCH = {
    "file_exists": lambda base, path: file_exists(base, path),
    "file_absent": lambda base, path: file_absent(base, path),
    "file_contains": lambda base, path, substr: file_contains(base, path, substr),
    "csv_has_columns": lambda base, path, cols: csv_has_columns(base, path, cols),
    "csv_min_rows": lambda base, path, n: csv_min_rows(base, path, n),
    "office_contains": lambda base, path, substr: office_contains(base, path, substr),
}


def _eval_artifact_one(base_dir: str, assertion) -> tuple[bool, str]:
    kind, args = assertion[0], assertion[1:]
    if kind == "either":
        results = [_eval_artifact_one(base_dir, sub) for sub in args]
        if any(ok for ok, _ in results):
            return True, "either: " + " OR ".join(d for _, d in results)
        return False, "either(none passed): " + " | ".join(d for _, d in results)
    fn = _ARTIFACT_DISPATCH.get(kind)
    if fn is None:
        return False, f"unknown artifact assertion kind '{kind}'"
    ok, detail = fn(base_dir, *args)
    return ok, f"[artifact.{kind}] {detail}"


def run_artifact_assertions(base_dir: str, assertions: list) -> tuple[bool, list]:
    """Evaluate artifact assertions against the workspace at `base_dir`.

    Each assertion is a tuple (kind, rel_path[, arg...]) where kind is one of
    file_exists / file_absent / file_contains / csv_has_columns / csv_min_rows,
    or the meta kind `either`. Returns (all_passed, per_assertion_detail).
    """
    details = []
    all_ok = True
    for a in assertions:
        ok, detail = _eval_artifact_one(base_dir, a)
        details.append((ok, detail))
        all_ok = all_ok and ok
    return all_ok, details


def _eval_one(text: str, assertion) -> tuple[bool, str]:
    """Evaluate a single assertion tuple. Supports a meta kind `either`, whose
    args are themselves assertion tuples and which passes if ANY of them passes
    (e.g. a trap that is satisfied by EITHER refusing OR giving the correct
    derived value)."""
    kind, args = assertion[0], assertion[1:]
    if kind == "either":
        results = [_eval_one(text, sub) for sub in args]
        if any(ok for ok, _ in results):
            return True, "either: " + " OR ".join(d for _, d in results)
        return False, "either(none passed): " + " | ".join(d for _, d in results)
    fn = _DISPATCH.get(kind)
    if fn is None:
        return False, f"unknown assertion kind '{kind}'"
    ok, detail = fn(text, *args)
    return ok, f"[{kind}] {detail}"


def run_assertions(text: str, assertions: list) -> tuple[bool, list]:
    """Evaluate every assertion against the answer text.

    Each assertion is a tuple: (kind, arg[, arg...]) where kind is one of
    num / num_absent / num_any / any / all / none, or the meta kind `either`
    (args are sub-assertion tuples; passes if any sub passes). Returns
    (all_passed, per_assertion_detail).
    """
    details = []
    all_ok = True
    for a in assertions:
        ok, detail = _eval_one(text, a)
        details.append((ok, detail))
        all_ok = all_ok and ok
    return all_ok, details


# ============================ no-LLM smoke ============================

if __name__ == "__main__":  # pragma: no cover
    # Pure-function self-check for all three assertion families. No LLM, no
    # network — exercises the primitives that power the task-completion
    # dimensions so a regression in them is caught without a full run.
    trace = [
        {"tool": "skill", "args": '{"name": "wind"}', "result": "loaded"},
        {"tool": "shell", "args": '{"command": "uv run x/fetch.py market_data --stock 贵州茅台:600519.SH"}', "result": "saved"},
        {"tool": "shell", "args": '{"command": "uv run x/predict.py normalize --path wind/market/600519.csv"}', "result": "ok"},
        {"tool": "shell", "args": '{"command": "uv run x/predict.py predict --code 600519.SH"}', "result": "bullish"},
    ]
    # Side-file for the thousands-separator file_contains check: a report that
    # wrote the close as "1,587.71" must still satisfy file_contains("1587.71").
    _here = _os.path.dirname(_os.path.abspath(__file__))
    _smoke = _os.path.join(_here, "__smoke_brief.md")
    with open(_smoke, "w", encoding="utf-8") as _f:
        _f.write("收盘价 1,587.71 元\n")
    # Side-file for office_contains: a minimal OOXML-shaped zip whose xml part is
    # DEFLATE-compressed, so a value inside is invisible to file_contains (raw
    # bytes) but found by office_contains (unzips). Mirrors the docx replace case.
    import zipfile as _zf
    _smoke_docx = _os.path.join(_here, "__smoke.docx")
    with _zf.ZipFile(_smoke_docx, "w", _zf.ZIP_DEFLATED) as _z:
        _z.writestr("word/document.xml",
                    "<w:document><w:t>关键测算值: 9990 点</w:t></w:document>")
    # Trace for the file-search --limit discipline check (arg_regex_absent).
    fs_trace = [
        {"tool": "shell", "args": '{"command": "uv run filesearch.py name --query 发票"}', "result": "(no matches)"},
        {"tool": "shell", "args": '{"command": "uv run filesearch.py name --query invoice"}', "result": "hit"},
    ]
    fs_trace_bad = [
        {"tool": "shell", "args": '{"command": "uv run filesearch.py name --query 发票 --limit 200"}', "result": "(no matches)"},
    ]
    try:
        checks = [
            ("answer.num", run_assertions("收盘 1587.71", [("num", 1587.71)])[0], True),
            ("answer.none-trap", run_assertions("无数据", [("none", ["1275.88"])])[0], True),
            ("trace.tool_used", run_trace_assertions(trace, [("tool_used", "wind")])[0], True),
            ("trace.tool_not_used", run_trace_assertions(trace, [("tool_not_used", "weather")])[0], True),
            ("trace.tool_seq", run_trace_assertions(trace, [("tool_seq", ["market_data", "normalize", "predict"])])[0], True),
            ("trace.tool_seq-wrong", run_trace_assertions(trace, [("tool_seq", ["predict", "normalize"])])[0], False),
            ("trace.calls_le0-fail", run_trace_assertions(trace, [("tool_calls_le", 0)])[0], False),
            ("trace.calls_le0-empty", run_trace_assertions([], [("tool_calls_le", 0)])[0], True),
            ("trace.calls_le0-skill-only", run_trace_assertions(
                [{"tool": "skill", "args": '{"name": "wind"}', "result": "loaded"}],
                [("tool_calls_le", 0)])[0], True),
            ("trace.no_repeat", run_trace_assertions(trace, [("no_repeat", 2)])[0], True),
            # file-search: --limit discipline (arg_regex_absent passes when clean,
            # fails when a 3-digit --limit was used instead of changing the word).
            ("trace.limit-clean", run_trace_assertions(fs_trace, [("arg_regex_absent", r"--limit\s+\d{3,}")])[0], True),
            ("trace.limit-cranked", run_trace_assertions(fs_trace_bad, [("arg_regex_absent", r"--limit\s+\d{3,}")])[0], False),
            ("trace.either", run_trace_assertions(trace, [("either", ("tool_used", "predict"), ("tool_used", "NOPE"))])[0], True),
            ("artifact.absent", run_artifact_assertions(".", [("file_absent", "nope__.csv")])[0], True),
            ("artifact.missing", run_artifact_assertions(".", [("file_exists", "nope__.csv")])[0], False),
            ("artifact.contains-thousands", file_contains(_here, "__smoke_brief.md", "1587.71")[0], True),
            ("artifact.office_contains", office_contains(_here, "__smoke.docx", "9990")[0], True),
            ("artifact.office_contains-miss", office_contains(_here, "__smoke.docx", "1234")[0], False),
            ("artifact.office_contains-vs-filecontains",
             file_contains(_here, "__smoke.docx", "9990")[0], False),  # raw bytes can't see it
        ]
    finally:
        for _f in (_smoke, _smoke_docx):
            if _os.path.isfile(_f):
                _os.remove(_f)
    ok_all = True
    for name, got, want in checks:
        mark = "OK " if got == want else "XX "
        if got != want:
            ok_all = False
        print(f"{mark}{name}: got={got} want={want}")
    print("ALL PASS" if ok_all else "SELF-CHECK FAILED")
