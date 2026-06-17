"""Generate edge-case fixtures for the shell benchmark under <workspace>/bench/.

These exercise shell-tool robustness that the mock financial data can't:

  big_oneline.json     — a MINIFIED single-line JSON (~ tens of KB, no newlines).
                         The pre-06dcfcf truncator kept the first 80 *lines*, so a
                         file with one giant line slipped the 4000-char cap whole.
                         Reading it must trigger CHAR truncation + force narrowing.
  big_oneline_b64.txt  — one line of base64 (> 4000 chars, no newlines) wrapping a
                         plaintext that hides SECRET_CODE=<n>. Answering it the
                         right way is `base64 -d ... | grep` — never a raw cat.
  manyfiles/           — hundreds of tiny files; exactly one carries the marker.
                         Tests find/grep -rl over a big directory without dumping
                         the whole listing into context.
  node_prices.csv      — a small standard CSV for the node codegen cases to parse.

Deterministic (no randomness) so oracle.py can recompute every answer by reading
the files back — one source of truth, exactly like the mock financial data.

Run once before the benchmark:  python benchmark/shell/fixtures.py
Idempotent: re-running overwrites with identical bytes.
"""
from __future__ import annotations

import base64
import json
import os
import sys

# bench/ lives under the workspace (config.DATA_DIR == WORKSPACE_DIR), the SAME
# root setup_mock.py writes wind/ into and the shell tool runs in (cwd=DATA_DIR),
# so the model's relative `bench/...` paths resolve to these files. Add the repo
# root to sys.path so this also works when run standalone.
_REPO_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
from config import DATA_DIR  # noqa: E402

BENCH_DIR = os.path.join(DATA_DIR, "bench")
MANYFILES_DIR = os.path.join(BENCH_DIR, "manyfiles")

# ---- tunables (kept in one place; oracle.py imports them) ----
ONELINE_N_RECORDS = 400          # → minified JSON well over the 4000-char cap
ONELINE_PROBE_ID = 250           # the record a retrieval case asks about
MANYFILES_COUNT = 300            # files in manyfiles/
MANYFILES_TARGET_IDX = 137       # the one file carrying the marker
MANYFILES_ALERT_VALUE = 88       # marker value to extract
SECRET_CODE = 73519              # hidden inside the base64 blob


def _record_px(i: int) -> float:
    """Deterministic price for record i (no RNG → reproducible oracle)."""
    return round(100 + (i * 7 % 500) + (i % 13) * 0.1, 2)


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def build_oneline_json() -> str:
    records = [{"id": i, "code": f"{600000 + i}.SH", "px": _record_px(i)}
               for i in range(ONELINE_N_RECORDS)]
    payload = {"generated": "shell-benchmark fixture",
               "n": ONELINE_N_RECORDS, "records": records}
    # Minified: no indent, compact separators → a single physical line.
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path = os.path.join(BENCH_DIR, "big_oneline.json")
    _write(path, text)
    return path


def build_oneline_base64() -> str:
    # Plaintext padded past the cap, with the secret in the middle so a naive
    # head-only read would miss it; correct play is decode + grep.
    filler = ("MANO-ALTO BENCH FIXTURE — this blob is intentionally long and "
              "carries no newlines so that reading it raw overflows the output "
              "limit. ") * 60
    plaintext = filler + f"\nSECRET_CODE={SECRET_CODE}\n" + filler
    blob = base64.b64encode(plaintext.encode("utf-8")).decode("ascii")
    path = os.path.join(BENCH_DIR, "big_oneline_b64.txt")
    _write(path, blob)  # single line, no trailing newline structure to lean on
    return path


def build_manyfiles() -> str:
    os.makedirs(MANYFILES_DIR, exist_ok=True)
    for i in range(MANYFILES_COUNT):
        name = f"note_{i:03d}.txt"
        if i == MANYFILES_TARGET_IDX:
            body = (f"daily ops note {i}\n"
                    f"ALERT_LEVEL={MANYFILES_ALERT_VALUE}\n"
                    f"status: flagged\n")
        else:
            body = f"daily ops note {i}\nstatus: normal\nnothing to report\n"
        _write(os.path.join(MANYFILES_DIR, name), body)
    return MANYFILES_DIR


def build_node_prices() -> str:
    rows = ["date,close"]
    # 10 deterministic rows; close climbs then dips so max/avg are non-trivial.
    closes = [101.0, 103.5, 102.0, 108.2, 110.0, 109.1, 115.6, 113.3, 118.9, 116.4]
    for i, c in enumerate(closes):
        rows.append(f"2026-05-{i + 1:02d},{c}")
    text = "\n".join(rows) + "\n"
    path = os.path.join(BENCH_DIR, "node_prices.csv")
    _write(path, text)
    return path


def build_all() -> list[str]:
    return [
        build_oneline_json(),
        build_oneline_base64(),
        build_manyfiles(),
        build_node_prices(),
    ]


if __name__ == "__main__":
    paths = build_all()
    for p in paths:
        size = (os.path.getsize(p) if os.path.isfile(p)
                else f"{len(os.listdir(p))} files")
        print(f"OK {p}  ({size})")
    print("bench fixtures ready.")
