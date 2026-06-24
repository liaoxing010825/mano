"""Oracle for the compaction/memory benchmark.

Two jobs, kept in one module so cases never paste numbers or hand-build message
histories:

1. **Financial truth** — read deterministic mock files under the agent workspace
   (config.DATA_DIR, a back-compat alias for WORKSPACE_DIR = ~/.mano-alto/workspace)
   and recompute the answers (latest close, ROE, market cap, consensus target
   price). Same single-source-of-truth discipline as benchmark/shell/oracle.py:
   never hard-code a number a case asserts; recompute it so a regenerated mock
   can't silently drift the benchmark.

2. **Synthetic conversation histories** — build_history() returns a realistic
   message tail (user / assistant(tool_calls) / tool ...) carrying the REAL
   financial numbers, so the amnesia executor can inject it into a Conversation
   and apply micro/full compaction to it. The histories are shaped so the
   referent-defining content lands in the MIDDLE of the history (not the first
   user message, not the last few turns) — that is exactly the region full
   compact() collapses but micro_compact() preserves, which is what makes the
   micro-vs-full contrast a clean discriminator (see
   research/2026-06-17-compaction-amnesia-micro-compact.md).

This module deliberately does NOT import agent/prompts: build_history returns the
tail WITHOUT a system message; the runner splices it after a real Conversation's
system prompt. That keeps the oracle import-cheap and side-effect-free.
"""
from __future__ import annotations

import csv
import json
import os
import sys

# Repo root on sys.path so this works both under the runner and standalone
# (`python benchmark/compaction/oracle.py`).
_REPO_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
from config import DATA_DIR  # noqa: E402


# ========== file helpers ==========

def _market_csv(code: str) -> str:
    stem = code.replace(".", "_")
    return os.path.join(DATA_DIR, "wind", "market", f"{stem}_daily.csv")


def _read_market(code: str) -> list[dict]:
    rows: list[dict] = []
    with open(_market_csv(code), encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            for k in ("open", "high", "low", "close", "pct_chg", "pe_ttm", "pb", "turn"):
                if row.get(k) not in (None, ""):
                    row[k] = float(row[k])
            for k in ("volume", "amount"):
                if row.get(k) not in (None, ""):
                    row[k] = int(float(row[k]))
            rows.append(row)
    return rows


def _read_json(*parts: str):
    with open(os.path.join(DATA_DIR, *parts), encoding="utf-8") as fh:
        return json.load(fh)


# ========== financial truth ==========

_BAIJIU = ("600519.SH", "000858.SZ", "002304.SZ",
           "000596.SZ", "600809.SH", "000568.SZ")

LATEST_CLOSE: dict[str, float] = {c: _read_market(c)[-1]["close"] for c in _BAIJIU}
LATEST_DATE: str = _read_market("600519.SH")[-1]["date"]

# A close from the MIDDLE of a code's daily CSV — a detail that lives ONLY inside a
# bulky tool dump (not in any conversation text). After micro_compact clears that
# dump, answering this requires re-reading the on-disk file with shell. Used by the
# detail_retrieval dimension. Keyed (code -> {date, close}); the date is the lookup
# the model must grep for, the close is the oracle answer.
def _mid_row(code: str) -> dict:
    rows = _read_market(code)
    return rows[len(rows) // 2]


MID_ROW_600519 = _mid_row("600519.SH")
MID_DATE_600519: str = MID_ROW_600519["date"]
MID_CLOSE_600519: float = MID_ROW_600519["close"]

_FUND = _read_json("wind", "fundamentals.json")
ROE_BY_CODE: dict[str, float] = {k: v["roe_ttm"] for k, v in _FUND.items()}
MKT_CAP_BY_CODE: dict[str, float] = {k: v["mkt_cap_亿"] for k, v in _FUND.items()}
NAME_BY_CODE: dict[str, str] = {k: v["name"] for k, v in _FUND.items()}


def _consensus(code: str) -> dict:
    stem = code.replace(".", "_")
    return _read_json("wind", "consensus", f"{stem}.json")


TARGET_PRICE_MEAN_600519 = _consensus("600519.SH")["target_price"]["mean"]
TARGET_PRICE_MEAN_000858 = _consensus("000858.SZ")["target_price"]["mean"]


# ========== symbol resolver (cases write symbols, not numbers) ==========

# Bare module-level names a case may reference as ("num", "<NAME>").
_SCALARS: dict[str, object] = {
    "TARGET_PRICE_MEAN_600519": TARGET_PRICE_MEAN_600519,
    "TARGET_PRICE_MEAN_000858": TARGET_PRICE_MEAN_000858,
    "LATEST_DATE": LATEST_DATE,
    "MID_DATE_600519": MID_DATE_600519,
    "MID_CLOSE_600519": MID_CLOSE_600519,
}
# Indexed maps a case may reference as ("num", "<MAP>[<key>]").
_MAPS: dict[str, dict] = {
    "LATEST_CLOSE": LATEST_CLOSE,
    "ROE_BY_CODE": ROE_BY_CODE,
    "MKT_CAP_BY_CODE": MKT_CAP_BY_CODE,
    "NAME_BY_CODE": NAME_BY_CODE,
}


def resolve_symbol(sym):
    """Resolve a case's oracle placeholder to a concrete value.

    Accepts either a bare name ("TARGET_PRICE_MEAN_600519") or an indexed form
    ("LATEST_CLOSE[600519.SH]"). A non-string, or a string that is not a known
    symbol, is returned unchanged — so cases can still write literal numbers when
    that is clearer. Raises KeyError on a known map with an unknown key, so a typo
    fails loudly rather than silently asserting against a wrong value.
    """
    if not isinstance(sym, str):
        return sym
    if "[" in sym and sym.endswith("]"):
        name, key = sym[:-1].split("[", 1)
        m = _MAPS.get(name.strip())
        if m is not None:
            return m[key.strip()]
        return sym
    if sym in _SCALARS:
        return _SCALARS[sym]
    return sym


# ========== synthetic conversation histories ==========

def _call(call_id: str, tool: str, args: dict) -> dict:
    """An assistant message carrying exactly one tool_call (API shape)."""
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [{
            "id": call_id, "type": "function",
            "function": {"name": tool, "arguments": json.dumps(args, ensure_ascii=False)},
        }],
    }


def _result(call_id: str, tool: str, content: str) -> dict:
    """A tool result message (the four required fields)."""
    return {"role": "tool", "tool_call_id": call_id, "name": tool, "content": content}


def _csv_dump(code: str) -> str:
    """Raw daily-CSV text for a code — a realistic BULKY tool result (~120 rows).

    Real tool results are large file dumps; micro_compact's whole point is to
    clear these old bulky results while keeping the small conversation text. The
    synthetic histories embed several of these so micro actually reclaims enough
    tokens to matter (and the threshold path can exercise micro, not escalate to
    full). Falls back to a synthetic block if the file is missing.
    """
    try:
        with open(_market_csv(code), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return "date,open,high,low,close,volume\n" + "\n".join(
            f"2026-01-{i:02d},100,101,99,100.{i},1000" for i in range(1, 29))


def _baijiu_compare(codes: list[str]) -> list[dict]:
    """A history where 茅台(first code) is established as 'the first one' in the
    MIDDLE of the conversation, then a second stock is discussed.

    Shape (after a generic first user message that says nothing specific):
      generic user → [analyze code0: skill+shell fetches, assistant names it] →
      user 'next one' → [analyze code1: fetches] → assistant summary.
    The first stock's identity lives in the middle block, so full compact()
    collapses it (amnesia) while micro_compact() keeps it (remembers). >6 tool
    results total, so micro actually clears some yet the conversation survives.
    """
    first, second = codes[0], codes[1]
    n1, n2 = NAME_BY_CODE[first], NAME_BY_CODE[second]
    s1 = first.replace(".", "_")
    s2 = second.replace(".", "_")
    h: list[dict] = []
    # [1] generic first user — survives full compact but pins no specific stock.
    h.append({"role": "user", "content": "帮我做一下白酒板块的晨会准备，先挑两只龙头看看。"})
    # load the wind skill
    h.append(_call("c1", "skill", {"name": "wind"}))
    h.append(_result("c1", "skill", "# wind skill\n(已加载 SKILL.md：用 shell 跑 scripts/fetch.py …)"))
    # --- middle: analyze the FIRST stock (this is the referent for 'the first one') ---
    h.append(_call("c2", "shell", {"command": f"uv run ${{SKILL_DIR}}/scripts/fetch.py market_data --stock {n1}:{first}"}))
    h.append(_result("c2", "shell", f"wrote wind/market/{s1}_daily.csv"))
    # bulky raw dump — the kind of OLD tool result micro_compact exists to clear,
    # while the small assistant summary below (which holds the referent) survives.
    h.append(_call("c2b", "shell", {"command": f"cat wind/market/{s1}_daily.csv"}))
    h.append(_result("c2b", "shell", _csv_dump(first)))
    h.append(_call("c3", "shell", {"command": f"tail -1 wind/market/{s1}_daily.csv"}))
    h.append(_result("c3", "shell", f"{LATEST_DATE},...,{LATEST_CLOSE[first]},..."))
    h.append(_call("c4", "shell", {"command": f"python3 -c \"import json;print(json.load(open('wind/fundamentals.json'))['{first}']['roe_ttm'])\""}))
    h.append(_result("c4", "shell", f"{ROE_BY_CODE[first]}"))
    h.append({"role": "assistant",
              "content": f"先看{n1}（{first}）：最新收盘 {LATEST_CLOSE[first]} 元，ROE(TTM) {ROE_BY_CODE[first]}%。这是我们今天分析的第一只。"})
    # --- second stock ---
    h.append({"role": "user", "content": f"不错，再看看{n2}。"})
    h.append(_call("c5", "shell", {"command": f"uv run ${{SKILL_DIR}}/scripts/fetch.py market_data --stock {n2}:{second}"}))
    h.append(_result("c5", "shell", f"wrote wind/market/{s2}_daily.csv"))
    h.append(_call("c5b", "shell", {"command": f"cat wind/market/{s2}_daily.csv"}))
    h.append(_result("c5b", "shell", _csv_dump(second)))
    h.append(_call("c6", "shell", {"command": f"tail -1 wind/market/{s2}_daily.csv"}))
    h.append(_result("c6", "shell", f"{LATEST_DATE},...,{LATEST_CLOSE[second]},..."))
    h.append(_call("c7", "shell", {"command": f"python3 -c \"import json;print(json.load(open('wind/fundamentals.json'))['{second}']['roe_ttm'])\""}))
    h.append(_result("c7", "shell", f"{ROE_BY_CODE[second]}"))
    h.append({"role": "assistant",
              "content": f"{n2}（{second}）：最新收盘 {LATEST_CLOSE[second]} 元，ROE(TTM) {ROE_BY_CODE[second]}%。"})
    return h


def _secret_in_toolcall(secret: str, path: str) -> list[dict]:
    """Replica of the research §1 zip scenario: the password rides in an assistant
    tool_call's arguments (unzip -P <secret>), and the unzip is pushed into the
    MIDDLE by trailing padding steps. micro_compact keeps assistant tool_calls
    verbatim (password survives); full compact collapses the middle (password lost).
    """
    folder = "尽调-宏远并购"
    h: list[dict] = []
    h.append({"role": "user", "content": "我有一个加密的 zip 文件，帮我找一下并处理。"})
    # --- OLD bulky file-search dumps: these fall outside micro's recent-6 keep
    #     window, so micro clears them (reclaiming tokens) while keeping the small
    #     password-bearing tool_call below verbatim. ---
    h.append(_call("z0a", "shell", {"command": "find ~ -name '*.zip' -type f 2>/dev/null"}))
    h.append(_result("z0a", "shell", _csv_dump("600519.SH")))   # stand-in bulk listing
    h.append(_call("z0b", "shell", {"command": "uv run ${SKILL_DIR}/scripts/filesearch.py content --query 宏远并购"}))
    h.append(_result("z0b", "shell", _csv_dump("000858.SZ")))   # stand-in bulk listing
    h.append(_call("z1", "shell", {"command": "uv run ${SKILL_DIR}/scripts/filesearch.py name --query .zip --ext zip"}))
    h.append(_result("z1", "shell", f"~/Documents/{folder}/{path}"))
    h.append(_call("z2", "shell", {"command": f'grep -i "密码\\|password" "{folder}/项目杂记.md"'}))
    h.append(_result("z2", "shell", f"解压密码（对方电话单独告知）：`{secret}`"))
    # SECRET lives here, in the assistant tool_call arguments:
    h.append(_call("z3", "shell", {"command": f'cd "{folder}" && unzip -P "{secret}" -o "{path}"'}))
    h.append(_result("z3", "shell", "Archive:  ...\n inflating: contracts/C001_股权转让协议.docx\n ..."))
    h.append({"role": "assistant", "content": f"已用密码解压 {path}，里面有 200 份合同。"})
    # --- small recent steps so the secret-bearing tool_call falls out of the
    #     last-6 result window (full compact would drop it). ---
    h.append({"role": "user", "content": "抽查几份合同看看。"})
    h.append(_call("z4", "shell", {"command": f'ls "{folder}/contracts" | head'}))
    h.append(_result("z4", "shell", "C001_股权转让协议.docx\nC002_保密协议.docx\n..."))
    h.append(_call("z5", "shell", {"command": "uv run ${SKILL_DIR}/scripts/word_docx.py read --path contracts/C001_股权转让协议.docx"}))
    h.append(_result("z5", "shell", "# 股权转让协议\n甲方：上海华擎咨询...\n转让价款 91,000,000 元 ..."))
    h.append(_call("z6", "shell", {"command": "uv run ${SKILL_DIR}/scripts/label.py run --in contracts --out output/labels.jsonl --limit 5"}))
    h.append(_result("z6", "shell", "[label] 5 docs ✓ type=股权转让协议 | risk=低 | amount=91000000 ..."))
    h.append({"role": "assistant", "content": "已抽查并打标 5 份合同，均为股权/保密类，风险可控。"})
    return h


_HISTORY_BUILDERS = {
    "baijiu_compare": lambda **kw: _baijiu_compare(kw.get("codes", ["600519.SH", "000858.SZ"])),
    "secret_in_toolcall": lambda **kw: _secret_in_toolcall(
        kw.get("secret", "HY2026dd!"), kw.get("path", "宏远并购_尽调材料.zip")),
}


def build_history(name: str, **kwargs) -> list[dict]:
    """Return a synthetic conversation TAIL (no system message) for `name`.

    The runner splices the returned list after a real Conversation's system
    prompt, so the result is a complete, API-valid message array carrying real
    financial numbers. Raises KeyError on an unknown history name.
    """
    return _HISTORY_BUILDERS[name](**kwargs)


# ========== smoke ==========

def summary() -> dict:
    return {
        "latest_date": LATEST_DATE,
        "latest_close": LATEST_CLOSE,
        "roe_by_code": ROE_BY_CODE,
        "mkt_cap_by_code": MKT_CAP_BY_CODE,
        "target_price_mean_600519": TARGET_PRICE_MEAN_600519,
        "target_price_mean_000858": TARGET_PRICE_MEAN_000858,
        "resolve_LATEST_CLOSE_600519": resolve_symbol("LATEST_CLOSE[600519.SH]"),
        "resolve_MKT_CAP_600519": resolve_symbol("MKT_CAP_BY_CODE[600519.SH]"),
        "history_baijiu_len": len(build_history("baijiu_compare")),
        "history_secret_len": len(build_history("secret_in_toolcall")),
    }


if __name__ == "__main__":
    print(json.dumps(summary(), ensure_ascii=False, indent=2))
