"""label.py — the executable half of the `labeling` skill (batch document labeling).

Labels a whole folder of documents against a fixed schema, one structured record
per file, written to a JSONL. Built for the on-device case: read-heavy / write-tiny
(a doc goes in, a few labels come out), which is exactly where a quantized 35B is
strong and where the token cost lives in INPUT — so this is the cheap-on-device,
expensive-in-cloud workload.

Why a script (not the agent loop, not a sub-agent): each document must be an
INDEPENDENT, stateless model call so (a) context never accumulates across 1000s of
docs and (b) a FIXED prefix (the labeling instruction) can be reused every call,
letting the daemon's prefix cache skip re-prefilling it. We do that by keeping an
immutable BASE = [system] and only appending the current document — never storing
the result back — so the prefix bytes are identical every call.

LLM access: this skill does NOT import the agent. The framework publishes the
current backend's OpenAI-compatible endpoint via env (MANO_LLM_URL / MANO_LLM_MODEL
/ MANO_LLM_KEY); we build our own client from those (same loose-coupling as wind
reading WIND_MODE). On the stick this points at the local 35B daemon.

Resumable: already-labeled files are skipped (read back from the JSONL), so a long
unattended run survives interruption — stop and re-run to continue.

Run via the shell tool (see SKILL.md):
  uv run --script ${SKILL_DIR}/scripts/label.py run \
      --in legal/contracts --out output/labels.jsonl --schema contract
"""
# /// script
# requires-python = ">=3.10"
# dependencies = ["openai>=1.0", "python-docx>=1.1", "pypdf>=4.0"]
# ///
import argparse
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# The shell tool's cwd is the workspace, so relative --in/--out land under it.
DATA_DIR = os.environ.get("MANO_ALTO_DATA") or os.getcwd()

# Per-doc input cap: keep one document's text bounded so a giant file can't blow
# the context (and so cost stays predictable). Chars, not tokens — generous.
MAX_DOC_CHARS = 12000


# ---- built-in label schemas (the labeling instruction = the FIXED prefix) ----
# Each schema is (system_instruction, list_of_field_names). The instruction tells
# the model to return ONE JSON object with exactly these fields. Add a schema here
# to support a new labeling task; the CLI --schema picks one.
SCHEMAS = {
    "contract": (
        "你是一名并购尽职调查律师助理。下面会给你一份合同的全文。请只输出一个 JSON 对象，"
        "包含这些字段：\n"
        '  "type": 合同类型（如 劳动合同/房屋租赁合同/股权转让协议/采购合同/保密协议 等）\n'
        '  "risk_flags": 命中的风险点数组，从以下选项中选，只在合同正文确实出现对应条款时才标，'
        "没有则空数组：\n"
        "    - 控制权变更：出现控制权变更/被收购/合并时对方可解约或要求提前还款的条款\n"
        "    - 超高违约金：违约金达到合同总额的较高比例（如 30% 及以上）\n"
        "    - 自动续约：到期未提异议即自动续展、且续展期不可单方解除\n"
        "    - 缺签字页：全文结尾【完全没有】任何签字/盖章栏位。注意：只要出现"
        "“甲方（盖章）”“授权代表（签字）”“日期”等签署栏位，就【不要】标此项。\n"
        "    - 含敏感信息：正文含身份证号、银行账号或手机号等个人敏感信息\n"
        '  "risk_level": 风险等级。规则：命中 控制权变更/超高违约金/缺签字页 中任意一个 => 高；'
        "否则若命中其它风险点 => 中；完全没有风险点 => 低。\n"
        '  "amount": 合同标的总金额（整数人民币元；取合同约定的总价/年租金/转让价款，'
        "不要把押金或月数算进去；无金额填 0）\n"
        '  "has_pii": 是否含个人敏感信息（身份证/银行账号/手机号），true 或 false\n'
        "只输出 JSON，不要任何解释或 markdown 代码块。",
        ["type", "risk_level", "risk_flags", "amount", "has_pii"],
    ),
}


def _read_text(path):
    """Extract plain text from .docx / .pdf / .txt (capped)."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".docx":
            from docx import Document
            doc = Document(path)
            text = "\n".join(p.text for p in doc.paragraphs)
        elif ext == ".pdf":
            from pypdf import PdfReader
            r = PdfReader(path)
            text = "\n".join((pg.extract_text() or "") for pg in r.pages)
        else:  # .txt / .md / anything text-like
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
    except Exception as e:  # noqa: BLE001
        return f"(could not read {os.path.basename(path)}: {e})"
    return text[:MAX_DOC_CHARS]


def _list_docs(in_dir):
    exts = {".docx", ".pdf", ".txt", ".md"}
    out = []
    for name in sorted(os.listdir(in_dir)):
        if os.path.splitext(name)[1].lower() in exts:
            out.append(os.path.join(in_dir, name))
    return out


def _load_done(out_path):
    """Filenames already in the JSONL (for resume)."""
    done = set()
    if os.path.isfile(out_path):
        with open(out_path, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["file"])
                except (ValueError, KeyError):
                    pass
    return done


def _parse_json(text, fields):
    """Pull the JSON object out of the model's reply and keep declared fields.
    Tolerates a stray ```json fence. Returns dict or None."""
    s = text.strip()
    if s.startswith("```"):
        s = s.strip("`")
        s = s[s.find("{"):]
    a, b = s.find("{"), s.rfind("}")
    if a == -1 or b == -1:
        return None
    try:
        obj = json.loads(s[a:b + 1])
    except ValueError:
        return None
    return {k: obj.get(k) for k in fields}


def _est_tokens(*texts):
    """Rough token estimate when the backend returns no usage. Mixed CN/EN: ~1.7
    chars/token is a reasonable middle (CN ~1.5, EN ~4); we use 1.7 as a single
    factor so the demo's token total is in the right ballpark, clearly marked est."""
    chars = sum(len(t or "") for t in texts)
    return int(chars / 1.7)


def _usage_tokens(resp, prompt_text, reply_text):
    """(prompt_tokens, completion_tokens, total, is_estimate). Prefer the backend's
    real usage (the gateway returns accurate counts); fall back to a char estimate
    (e.g. a local daemon that omits usage)."""
    u = getattr(resp, "usage", None)
    if u and getattr(u, "total_tokens", None):
        return (u.prompt_tokens or 0, u.completion_tokens or 0,
                u.total_tokens or 0, False)
    pt, ct = _est_tokens(prompt_text), _est_tokens(reply_text)
    return pt, ct, pt + ct, True


# Whether the backend accepts enable_thinking=False. None=unknown (try it), then
# cached True/False after the first call so we don't keep sending a rejected param.
_THINKING_OFF_OK = None


def _label_once(client, model, base, text):
    """One labeling call with thinking DISABLED. qwen3.6 is a reasoning model: left
    on, it emits a long chain-of-thought before the JSON — counted in completion
    tokens and decode time (measured ~2175 completion tokens for a ~60-token JSON,
    i.e. ~100x waste). enable_thinking=False cuts that to ~tens of tokens. The
    param rides in extra_body (OpenAI-compatible); if a backend rejects it we fall
    back to a plain call and remember not to send it again."""
    global _THINKING_OFF_OK
    messages = base + [{"role": "user", "content": text}]
    if _THINKING_OFF_OK is not False:
        try:
            resp = client.chat.completions.create(
                model=model, messages=messages, temperature=0,
                extra_body={"enable_thinking": False},
            )
            _THINKING_OFF_OK = True
            return resp
        except Exception:  # noqa: BLE001 - backend may not support it; fall back once
            if _THINKING_OFF_OK is None:
                _THINKING_OFF_OK = False
            else:
                raise
    return client.chat.completions.create(model=model, messages=messages, temperature=0)


def main():
    ap = argparse.ArgumentParser(description="Batch-label documents in a folder.")
    ap.add_argument("cmd", choices=["run", "schemas"])
    ap.add_argument("--in", dest="in_dir", help="folder of documents (relative to the workspace)")
    ap.add_argument("--out", default="output/labels.jsonl", help="JSONL output (relative to the workspace)")
    ap.add_argument("--schema", default="contract", choices=list(SCHEMAS))
    ap.add_argument("--limit", type=int, default=0, help="cap number of docs (0 = all)")
    args = ap.parse_args()

    if args.cmd == "schemas":
        for name, (_, fields) in SCHEMAS.items():
            print(f"{name}: {', '.join(fields)}")
        return

    if not args.in_dir:
        sys.stderr.write("--in is required for `run`\n")
        sys.exit(2)

    in_dir = args.in_dir if os.path.isabs(args.in_dir) else os.path.join(DATA_DIR, args.in_dir)
    out_path = args.out if os.path.isabs(args.out) else os.path.join(DATA_DIR, args.out)
    if not os.path.isdir(in_dir):
        sys.stderr.write(f"input folder not found: {in_dir}\n")
        sys.exit(1)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)

    instruction, fields = SCHEMAS[args.schema]
    # The FIXED prefix — identical bytes every call, so the daemon's prefix cache
    # can skip re-prefilling it. We NEVER mutate BASE; each call is BASE + [doc].
    BASE = [{"role": "system", "content": instruction}]

    from openai import OpenAI
    client = OpenAI(
        base_url=os.environ.get("MANO_LLM_URL", "https://llm-gateway.mlamp.cn/v1"),
        api_key=os.environ.get("MANO_LLM_KEY") or "x",
    )
    model = os.environ.get("MANO_LLM_MODEL", "qwen3.6-flash")

    docs = _list_docs(in_dir)
    if args.limit:
        docs = docs[:args.limit]
    done = _load_done(out_path)
    todo = [d for d in docs if os.path.basename(d) not in done]
    out_rel = os.path.relpath(out_path, DATA_DIR)
    print(f"[label] {len(docs)} docs, {len(done)} already done, {len(todo)} to label "
          f"(schema={args.schema}, model={model})", flush=True)

    ok = err = 0
    tok_total = 0
    any_est = False
    import time as _time
    t0 = _time.monotonic()
    with open(out_path, "a", encoding="utf-8") as fout:
        for i, path in enumerate(todo, 1):
            name = os.path.basename(path)
            text = _read_text(path)
            print(f"[{i}/{len(todo)}] {name} … ({len(text)} chars) labeling", flush=True)
            t_doc = _time.monotonic()
            try:
                resp = _label_once(client, model, BASE, text)
                raw = resp.choices[0].message.content or ""
            except Exception as e:  # noqa: BLE001 - one bad call shouldn't kill the run
                print(f"      ✗ API error: {e}", flush=True)
                err += 1
                continue
            pt, ct, tt, is_est = _usage_tokens(resp, text, raw)
            tok_total += tt
            any_est = any_est or is_est
            labels = _parse_json(raw, fields)
            if labels is None:
                print(f"      ✗ unparseable output, skipped (raw: {raw[:80]!r})", flush=True)
                err += 1
                continue
            rec = {"file": name, **labels,
                   "tokens": {"prompt": pt, "completion": ct, "total": tt,
                              "estimated": is_est}}
            fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fout.flush()   # checkpoint per doc -> resumable mid-run
            ok += 1
            dt = _time.monotonic() - t_doc
            tok_mark = "~" if is_est else ""
            print(f"      ✓ type={labels.get('type','?')} | "
                  f"risk={labels.get('risk_level','?')} {labels.get('risk_flags', [])} | "
                  f"amount={labels.get('amount','?')} pii={labels.get('has_pii','?')}",
                  flush=True)
            print(f"        tokens: {tok_mark}{tt} (prompt {pt} + completion {ct}) | "
                  f"{dt:.1f}s | running total: {tok_total} tok", flush=True)

    elapsed = _time.monotonic() - t0
    mark = "~" if any_est else ""
    print(f"\n[label] done: {ok} labeled, {err} failed in {elapsed:.1f}s", flush=True)
    print(f"[label] tokens: {mark}{tok_total} total"
          f"{' (estimated — backend returned no usage)' if any_est else ' (from backend usage)'}",
          flush=True)
    if ok:
        print(f"[label] avg: {tok_total // max(ok,1)} tok/doc, "
              f"{elapsed / ok:.1f}s/doc -> {out_rel}", flush=True)
    else:
        print(f"[label] -> {out_rel}", flush=True)


if __name__ == "__main__":
    main()
