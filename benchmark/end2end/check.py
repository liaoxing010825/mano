"""Rule primitives for the hallucination benchmark.

The mock data is deterministic, so every correct answer is known up front. These
helpers let a case assert facts about the agent's free-text answer with simple,
explainable rules — no LLM judge. Each returns (passed: bool, detail: str) so the
runner can show exactly why a case failed.
"""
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
