"""memsearch.py — the executable half of the `memory-search` skill.

Searches the user's PAST conversations with this agent. Every session is stored
as ~/.mano-alto/sessions/<id>.json with {title, created_at, updated_at, messages}.
We read those files (no model call, no network) to recover what the user asked
before and what was answered — e.g. "which stocks was I interested in", "did I
research X already".

Three quote-free subcommands (no JSON to assemble):
  search  --query TERM [--days N] [--limit N]   # sessions mentioning TERM
  show    --session ID [--full]                 # the Q&A of one session
  list    [--days N] [--limit N]                # recent sessions, newest first

Output is concise plain text (one session per block) so the model can read it
directly and then dig into a specific session with `show`.
"""
# /// script
# requires-python = ">=3.10"
# ///
import argparse
import glob
import json
import os
import sys
from datetime import datetime, timedelta

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Same dir + same override knob as eventlog.py / store.py.
SESSIONS_DIR = os.environ.get(
    "MANO_ALTO_SESSIONS",
    os.path.join(os.path.expanduser("~"), ".mano-alto", "sessions"),
)

# How much of an assistant answer to show. `show --full` lifts the cap.
ANSWER_PREVIEW = 600
SNIPPET_PAD = 60          # chars of context shown on each side of a search hit


def _text(content) -> str:
    """Flatten a message's content to plain text. Content is usually a str, but a
    user turn with an attached image is a list of blocks — keep only text blocks
    (image base64 is noise here)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content
                        if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _load_sessions():
    """Yield parsed session dicts, newest first by updated_at. Skips the
    .events.jsonl files and anything unparseable."""
    rows = []
    for path in glob.glob(os.path.join(SESSIONS_DIR, "*.json")):
        if path.endswith(".events.jsonl"):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(d, dict) and d.get("messages") is not None:
            rows.append(d)
    rows.sort(key=lambda d: d.get("updated_at", ""), reverse=True)
    return rows


def _within_days(sess, days) -> bool:
    if not days:
        return True
    stamp = sess.get("updated_at") or sess.get("created_at") or ""
    try:
        return datetime.fromisoformat(stamp) >= datetime.now() - timedelta(days=days)
    except ValueError:
        return True   # unparseable date -> don't exclude


def _qa_pairs(sess):
    """Walk messages into (role, text) for user questions and assistant ANSWERS
    (assistant messages that carry text, i.e. the final replies — tool-call-only
    assistant turns have no content and are skipped)."""
    out = []
    for m in sess.get("messages", []):
        role = m.get("role")
        if role not in ("user", "assistant"):
            continue
        txt = _text(m.get("content")).strip()
        if txt:
            out.append((role, txt))
    return out


def _date(sess) -> str:
    stamp = sess.get("created_at") or sess.get("updated_at") or ""
    return stamp.replace("T", " ")[:16]


def _snippet(text, query) -> str:
    """A one-line window around the first case-insensitive hit of query."""
    i = text.lower().find(query.lower())
    if i < 0:
        return ""
    start = max(0, i - SNIPPET_PAD)
    end = min(len(text), i + len(query) + SNIPPET_PAD)
    s = text[start:end].replace("\n", " ")
    return ("…" if start else "") + s + ("…" if end < len(text) else "")


# ============================== subcommands ==============================

def cmd_search(args):
    q = args.query
    hits = []
    for sess in _load_sessions():
        if not _within_days(sess, args.days):
            continue
        matched = []
        if q.lower() in (sess.get("title") or "").lower():
            matched.append(("title", sess["title"]))
        for role, txt in _qa_pairs(sess):
            if q.lower() in txt.lower():
                label = "user" if role == "user" else "answer"
                matched.append((label, _snippet(txt, q)))
        if matched:
            hits.append((sess, matched))
        if len(hits) >= args.limit:
            break

    if not hits:
        print(f'(no past sessions mention "{q}")')
        return
    print(f'{len(hits)} session(s) mention "{q}" (newest first):\n')
    for sess, matched in hits:
        print(f'[{sess.get("session_id","?")}] {_date(sess)} · {sess.get("title","")}')
        for label, snip in matched[:4]:   # cap noise per session
            print(f'  {label}: {snip}')
        print()
    print("→ dig into one with: show --session <ID> [--full]")


def cmd_show(args):
    path = os.path.join(SESSIONS_DIR, f"{args.session}.json")
    try:
        with open(path, encoding="utf-8") as f:
            sess = json.load(f)
    except (OSError, json.JSONDecodeError):
        print(f"(session {args.session} not found)")
        return
    print(f'session {sess.get("session_id", args.session)} · {_date(sess)} · '
          f'{sess.get("title","")}\n')
    cap = None if args.full else ANSWER_PREVIEW
    for role, txt in _qa_pairs(sess):
        label = "user" if role == "user" else "answer"
        if cap and len(txt) > cap:
            txt = txt[:cap] + f"… (+{len(txt) - cap} chars, use --full)"
        print(f"─ {label}: {txt}")


def cmd_list(args):
    rows = [s for s in _load_sessions() if _within_days(s, args.days)][:args.limit]
    if not rows:
        print("(no past sessions)")
        return
    print(f"{len(rows)} recent session(s) (newest first):\n")
    for sess in rows:
        n = len([1 for r, _ in _qa_pairs(sess) if r == "user"])
        print(f'[{sess.get("session_id","?")}] {_date(sess)} · '
              f'{sess.get("title","")}  ({n} questions)')
    print("\n→ read one with: show --session <ID>")


def main():
    ap = argparse.ArgumentParser(description="Search past agent conversations.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("search", help="sessions mentioning a term")
    sp.add_argument("--query", required=True)
    sp.add_argument("--days", type=int, default=0, help="only the last N days")
    sp.add_argument("--limit", type=int, default=15)
    sp.set_defaults(func=cmd_search)

    sp = sub.add_parser("show", help="the Q&A of one session")
    sp.add_argument("--session", required=True, help="session id (from search/list)")
    sp.add_argument("--full", action="store_true", help="don't truncate answers")
    sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("list", help="recent sessions")
    sp.add_argument("--days", type=int, default=0)
    sp.add_argument("--limit", type=int, default=20)
    sp.set_defaults(func=cmd_list)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
