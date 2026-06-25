"""Financial hotwords for ASR — the single place that owns hotword sourcing
and injection formatting.

Mano-ASR (Fun-ASR-Nano) injects hotwords into the Qwen3 decoder prompt
(funasr's FunASRNano.get_prompt), biasing the language model toward domain
terms — ideal for obscure stock names / finance jargon.

STATUS (2026-06-09): the model author confirmed hotwords are NOT officially
supported on the pip-`funasr` (torch) path we deploy on. Our experiments matched
that: the official mano-asr CLI prefixes the list with a literal "@" marker
(["@"] + words), and adding it fixed some terms in real-speech tests (惠城环保,
一致预期) but not all (莎普爱思 stayed wrong). So treat hotwords as a best-effort
bias, with closed-set post-correction (securities.csv pinyin match) as the
reliable safety net. See research/2026-06-09-asr-hotword-and-cross-model.md.

This module keeps the whole hotword seam in one file so that, if/when official
support lands, only build_hotwords()/format_for_model() change — callers
(asr_daemon._generate) stay untouched. The jargon vocabulary itself lives in the
user-editable asr/hotwords.txt (one term per line); stock names load from
securities.csv under the agent workspace (wind/securities.csv). Neither requires
touching code.
"""
import csv
import os

_HERE = os.path.dirname(os.path.abspath(__file__))

# User-editable jargon list (one term per line, # comments allowed). Stock NAMES
# come from securities.csv (the live universe); this file covers cross-cutting
# terms a research analyst dictates. Editable without touching code.
_JARGON_FILE = os.environ.get("ASR_HOTWORDS_FILE", os.path.join(_HERE, "hotwords.txt"))

# Where stock names are sourced from. Same securities master the wind skill uses,
# which now lives in the agent's WORKSPACE (~/.mano-alto/workspace), NOT the repo.
# Prefer MANO_ALTO_DATA (the workspace path, injected by server.py when it spawns
# the ASR daemon); fall back to the legacy repo-relative path only for a bare
# standalone run with no env set.
_DEFAULT_CSV = os.path.join(
    os.environ.get("MANO_ALTO_DATA") or os.path.join(os.path.dirname(_HERE), "data"),
    "wind", "securities.csv",
)

# The official mano-asr CLI prepends this marker to the hotword list
# (core/.../commands/transcribe.py: ["@"] + words). Kept as a named constant so
# the convention is explicit and easy to flip if it changes.
HOTWORD_MARKER = "@"


def _load_jargon(path: str) -> list:
    """Read the editable jargon file: one term per line; '#' starts a comment
    (whole-line or trailing); blank lines ignored."""
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                term = line.split("#", 1)[0].strip()
                if term:
                    out.append(term)
    except OSError:
        pass
    return out


def _stock_names(csv_path: str) -> list:
    names = []
    try:
        with open(csv_path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                n = (row.get("name") or "").strip()
                if n:
                    names.append(n)
    except OSError:
        pass
    return names


def build_hotwords(csv_path: str | None = None, extra: list | None = None) -> list:
    """The hotword vocabulary: stock names (from securities.csv) + jargon (from
    the editable hotwords.txt) + optional extra (e.g. a session watchlist),
    de-duplicated, names first."""
    csv_path = csv_path or os.environ.get("ASR_HOTWORDS_CSV", _DEFAULT_CSV)
    seen, out = set(), []
    for w in _stock_names(csv_path) + _load_jargon(_JARGON_FILE) + (extra or []):
        if w and w not in seen:
            seen.add(w)
            out.append(w)
    return out


def format_for_model(hotwords: list) -> list:
    """Shape the hotword list the way the model expects before passing it to
    generate(hotwords=...). Currently: prepend the "@" marker. This is the one
    seam to change when official torch-path support lands."""
    if not hotwords:
        return []
    return [HOTWORD_MARKER] + list(hotwords)
