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
(asr_daemon._generate) stay untouched.
"""
import csv
import os

# Static finance jargon. Stock NAMES come from securities.csv (the live universe);
# this list covers cross-cutting terms a research analyst dictates.
JARGON = [
    "北向资金", "一致预期", "目标价", "市盈率", "市净率", "分位", "龙虎榜",
    "融资融券", "估值", "调味品", "白酒", "净流入", "下修", "上调",
    "超预期", "建仓", "减持", "股息率", "商誉减值", "可转债",
]

# Where stock names are sourced from. Same securities master the wind skill uses.
_DEFAULT_CSV = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "wind", "securities.csv",
)

# The official mano-asr CLI prepends this marker to the hotword list
# (core/.../commands/transcribe.py: ["@"] + words). Kept as a named constant so
# the convention is explicit and easy to flip if it changes.
HOTWORD_MARKER = "@"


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
    """The hotword vocabulary: stock names (from securities.csv) + jargon
    (+ optional extra, e.g. a session watchlist), de-duplicated, names first."""
    csv_path = csv_path or os.environ.get("ASR_HOTWORDS_CSV", _DEFAULT_CSV)
    seen, out = set(), []
    for w in _stock_names(csv_path) + JARGON + (extra or []):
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
