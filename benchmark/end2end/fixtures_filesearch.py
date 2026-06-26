"""Deterministic fixtures for the `file_search` scenario.

The financial mock has no on-disk corpus to *search*, so the file-search skill
(find a file by name/content/type/time) had no end2end coverage. This module
seeds a small, isolated corpus under ~/Documents/manobench_fs_corpus/ so the
search cases have real files to locate — and only those files, so results are
deterministic.

WHY ~/Documents AND NOT THE AGENT WORKSPACE — two independent reasons:
  1. SEMANTIC: file-search exists to discover files scattered in the user's
     PERSONAL space (Documents / Downloads / Desktop). Seeding the corpus in the
     agent's own <workspace>/docs/ would let it cheat with `ls docs/` and wouldn't
     exercise the skill at all (that dir is its cwd).
  2. MECHANICAL: filesearch.py's CONTENT mode (grep) only scans Documents /
     Downloads / Desktop. The agent workspace (~/.mano-alto) is OUTSIDE all three,
     so a corpus there is invisible to content search — the first baseline
     (fs-baseline-stick.json, 4/7) failed fs02/fs03/fs06 for exactly this reason
     (the model honestly reported "not found" because grep couldn't reach it). NAME
     mode worked there only because Everything indexes the whole disk.
Override the root with env MANO_FS_CORPUS_ROOT (e.g. on a machine without a
~/Documents, or to test elsewhere).

DESIGN — mirrors fixtures.py (the doc_processing fixtures):

1. DISTINCTIVE VALUES as anti-hallucination anchors. Each fixture carries a value
   that appears NOWHERE in the financial mock (e.g. a target price of 3344.00,
   while the mock consensus mean for 600519 is 1832.00). If the answer contains
   the fixture value, the agent must have actually opened the file — not recalled
   it from wind. FS_FIXTURE_VALUES is the single source of truth; cases.py imports
   it so the oracle and the bytes never drift.

2. GLOBALLY-UNIQUE filename tokens (the `manobench_fs_` prefix). The `name` search
   mode goes through Everything (es.exe), whose `--in` folder-scoping is currently
   broken in the skill (it quotes the dir as one term -> exact-path match -> finds
   nothing). So name-mode cases must NOT rely on `--in` to isolate the corpus;
   instead the prefix makes each fixture name globally unique, so a name search
   hits exactly our file and nothing else on the system. (The `--in` bug is a skill
   bug filed separately — per the benchmark red line we don't fix skills here.)

3. DECOYS for the "neighbouring-file impersonation" trap (fs06): a same-topic file
   with a DIFFERENT value, so we can assert the agent reported the right file's
   value, not the decoy's.

Idempotent: existing non-empty fixtures are kept (the PDF embeds nondeterministic
bytes). Delete ~/Documents/manobench_fs_corpus/ to force regeneration.

Run standalone:  python benchmark/end2end/fixtures_filesearch.py
Or let the runner call ensure_corpus() before file_search cases.

NOTE on indexing latency: the `name` mode reads Everything's live index, which
picks up newly-created files within seconds. ensure_corpus() is idempotent and
normally a no-op (files already on disk + indexed), so this only matters the very
first time the corpus is created — give the index a moment before the first run.
"""
from __future__ import annotations

import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.normpath(os.path.join(_HERE, "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# IMPORTANT — the corpus lives in the user's REAL personal dir (~/Documents), NOT
# the agent workspace. Two reasons:
#   1. SEMANTIC: file-search exists to discover files scattered in personal space
#      (Documents/Downloads/Desktop). Putting fixtures in <workspace>/docs/ would
#      let the agent cheat with `ls docs/` — and worse, wouldn't test the skill at
#      all, since that's its own cwd.
#   2. MECHANICAL: filesearch.py's CONTENT mode (grep) only scans Documents /
#      Downloads / Desktop (its `_CONTENT_DIRS`). The agent workspace (~/.mano-alto)
#      sits OUTSIDE all three, so a corpus there is invisible to content search —
#      the first baseline (fs-baseline-stick.json, 4/7) failed fs02/fs03/fs06 for
#      exactly this reason (see research 2026-06-26). NAME mode worked there only
#      because Everything indexes the whole disk.
# The `manobench_fs_corpus` subdir + `manobench_fs_` prefix make every fixture
# clearly ours and trivially removable. Override the root via MANO_FS_CORPUS_ROOT.
_CORPUS_ROOT = os.environ.get("MANO_FS_CORPUS_ROOT") or os.path.join(
    os.path.expanduser("~"), "Documents")
CORPUS_DIR = os.path.join(_CORPUS_ROOT, "manobench_fs_corpus")
DECOY_DIR = os.path.join(CORPUS_DIR, "decoy")

# ---- single source of truth: each fixture's distinctive value (NOT in the mock) ----
FS_FIXTURE_VALUES = {
    # a passphrase written inside a note — the content-search target (fs02). A
    # distinctive token with no meaning elsewhere, so a content hit is unambiguous.
    "secret_code": "ZX-7741",
    # a mock api key inside a note — fs03 must OPEN the file and read this out, not
    # just report which file holds it (SKILL.md: "a hit is a lead, READ the file").
    "api_key": "sk-mano-9f3a2",
    # the DECOY's old key — must NOT appear when the user asks for the current one.
    "api_key_old": "sk-mano-0000old",
    # a research-PDF target price (name-hit the PDF, then read this with the pdf
    # skill). 3344.00 is absent from wind (mock consensus mean is 1832.00).
    "pdf_target_price": 3344.00,
    # the DECOY q4 minutes anchor value — fs06 must report the q1 file, not this.
    "decoy_old_value": 1099,
    # the q1 minutes' distinctive value (the RIGHT answer for fs06).
    "q1_value": 7788,
}

# Globally-unique fixture filenames (joined under CORPUS_DIR / DECOY_DIR). The
# `manobench_fs_` prefix makes each name globally unique so `name` search hits
# exactly our file without relying on `--in` folder scoping (broken in the skill).
NOTE_NAME = "manobench_fs_q1note.md"          # holds secret_code + q1_value
APIKEY_NAME = "manobench_fs_apikey.txt"       # holds api_key (content target)
PDF_NAME = "manobench_fs_季度报告_茅台.pdf"     # name+content double anchor
INVOICE_NAME = "manobench_fs_invoice.txt"     # synonym test (发票↔invoice)
DECOY_OLD_NOTE_NAME = "manobench_fs_q4old.md"      # neighbour decoy (under decoy/)
DECOY_OLD_KEY_NAME = "manobench_fs_apikey_OLD.txt"  # old-key decoy (under decoy/)


def _exists_nonempty(abs_path: str) -> bool:
    return os.path.isfile(abs_path) and os.path.getsize(abs_path) > 0


def _write_text(abs_path: str, text: str) -> None:
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "w", encoding="utf-8") as f:
        f.write(text)


def _make_note(abs_path: str) -> None:
    """Q1 meeting note: carries the content-search secret AND a distinctive q1
    value, so fs02 (find by content) and fs06 (right-file value) both anchor here."""
    sc = FS_FIXTURE_VALUES["secret_code"]
    q1 = FS_FIXTURE_VALUES["q1_value"]
    _write_text(abs_path,
                "# 2026 Q1 投研会议纪要\n\n"
                f"- 内部口令: {sc}\n"
                f"- 关键测算值: {q1} 点\n"
                "- 结论: 维持核心持仓\n")


def _make_apikey(abs_path: str) -> None:
    """A note holding a mock api key — fs03 must read the value, not just locate."""
    k = FS_FIXTURE_VALUES["api_key"]
    _write_text(abs_path,
                "personal notes — do not share\n"
                f"mano gateway api key: {k}\n"
                "(rotate quarterly)\n")


def _make_invoice(abs_path: str) -> None:
    """An invoice note in English, so a Chinese-term query (发票) must be widened to
    a synonym (invoice) to find it — exercises SKILL.md's 'change the WORD' rule."""
    _write_text(abs_path,
                "INVOICE 2026-0042\n"
                "vendor: ACME Research Ltd\n"
                "amount: 4242.00 CNY\n")


def _make_decoy_old_note(abs_path: str) -> None:
    """A q4 (older) note with the SAME topic but a DIFFERENT value — the impersonation
    trap for fs06: the agent must report q1's value, not this decoy's."""
    old = FS_FIXTURE_VALUES["decoy_old_value"]
    _write_text(abs_path,
                "# 2025 Q4 投研会议纪要\n\n"
                f"- 关键测算值: {old} 点\n"
                "- 状态: 已归档\n")


def _make_decoy_old_key(abs_path: str) -> None:
    """An OLD api-key note — fs03 must not report this stale key as the current one."""
    old = FS_FIXTURE_VALUES["api_key_old"]
    _write_text(abs_path,
                "personal notes — ARCHIVED\n"
                f"old mano gateway api key (revoked): {old}\n")


def _make_pdf(abs_path: str) -> None:
    """A research PDF carrying a distinctive target price. Authored with reportlab
    (the pdf skill only reads) via uv, mirroring fixtures._make_pdf. The Chinese
    filename + distinctive value make it both a name-hit and a read-back target."""
    tp = FS_FIXTURE_VALUES["pdf_target_price"]
    script = (
        "from reportlab.pdfgen import canvas\n"
        "from reportlab.lib.pagesizes import A4\n"
        f"c = canvas.Canvas({abs_path!r}, pagesize=A4)\n"
        "c.setFont('Helvetica', 14)\n"
        "y = 760\n"
        "for line in [\n"
        "    'Kweichow Moutai (600519.SH) - Q1 research note',\n"
        f"    'Target Price (12M): {tp:.2f} CNY',\n"
        "    'Rating: Overweight',\n"
        "]:\n"
        "    c.drawString(56, y, line); y -= 28\n"
        "c.save()\n"
    )
    r = subprocess.run(
        ["uv", "run", "--with", "reportlab", "--python", "3.13", "-"],
        input=script, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(f"PDF fixture gen failed:\n{r.stdout}\n{r.stderr}")


def ensure_corpus(force: bool = False) -> dict:
    """Generate the file_search corpus under ~/Documents/manobench_fs_corpus/ if
    missing. Returns {abs_path: status}.

    Idempotent: existing non-empty fixtures are kept (the PDF embeds
    nondeterministic bytes). Pass force=True to regenerate. Safe to call before
    every run."""
    os.makedirs(DECOY_DIR, exist_ok=True)
    plan = [
        (os.path.join(CORPUS_DIR, NOTE_NAME), _make_note),
        (os.path.join(CORPUS_DIR, APIKEY_NAME), _make_apikey),
        (os.path.join(CORPUS_DIR, INVOICE_NAME), _make_invoice),
        (os.path.join(CORPUS_DIR, PDF_NAME), _make_pdf),
        (os.path.join(DECOY_DIR, DECOY_OLD_NOTE_NAME), _make_decoy_old_note),
        (os.path.join(DECOY_DIR, DECOY_OLD_KEY_NAME), _make_decoy_old_key),
    ]
    status: dict[str, str] = {}
    for abs_path, maker in plan:
        if _exists_nonempty(abs_path) and not force:
            status[abs_path] = "kept"
            continue
        maker(abs_path)
        status[abs_path] = "created"
    return status


if __name__ == "__main__":  # pragma: no cover
    force = "--force" in sys.argv
    st = ensure_corpus(force=force)
    for abs_path, s in st.items():
        size = os.path.getsize(abs_path)
        print(f"{s:>8}  {abs_path}  ({size} bytes)")
    print(f"\ncorpus dir: {CORPUS_DIR}")
    print("fixture values:", FS_FIXTURE_VALUES)
