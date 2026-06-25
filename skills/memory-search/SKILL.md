---
name: memory-search
tag: 工具
description: Search the user's PAST conversations with this agent to recall what they asked or did before — e.g. "which stocks was I interested in", "did I already research X", "what was the conclusion of that report". Use when the question points at PAST sessions (cues like "before", "last time", "I once asked", "remember when…") or needs cross-session preferences/history. Reads local session records only, no network.
---

# Past-conversation search (recall what the user asked before)

Every conversation with this agent is stored at `~/.mano-alto/sessions/<id>.json`
(title, timestamps, full Q&A). This skill reads those records so you can recall
**what the user asked and what you answered before** — instead of guessing.

**When to use** — the user's request points at past sessions or cross-session
preferences/history, e.g.:
- "which stocks was I interested in / have I been tracking"
- "did I research CATL", "what was the conclusion last time I analyzed Moutai"
- "that thing we discussed before", "remember the X I mentioned?"

**When NOT to use** — content visible in the current conversation (it's already
above); for live data or external files use the other skills.

## How to run

```bash
uv run --script ${SKILL_DIR}/scripts/memsearch.py <subcommand> [flags]
```

Three subcommands (quote-free flag CLI):

- `search --query TERM [--days N] [--limit N]`
  Find past sessions that **mention TERM**; each hit lists the matching
  title / user question / answer snippet. **The workhorse.**
  e.g. `search --query Moutai`, `search --query CATL --days 30`
- `show --session <ID> [--full]`
  Expand the full Q&A of one session (ID comes from search/list output).
  `--full` shows untruncated answers.
- `list [--days N] [--limit N]`
  Recent sessions, newest first (title + number of questions) — for
  "what have I been asking lately".

## Typical flow

```bash
# 1. User asks "which stocks was I interested in" -> search likely names/terms,
#    or just browse with list
uv run --script ${SKILL_DIR}/scripts/memsearch.py list --days 30
# 2. Once a relevant session is found, expand it for detail
uv run --script ${SKILL_DIR}/scripts/memsearch.py show --session 0acb51bfd8b4
```

- Unsure of the keyword? Try a few candidates (ticker names, sector, "research"
  / "report", …), or `list` to scan titles first, then `show`.
- Output is plain text — read it directly. Snippets are just anchors; use
  `show --full` for the complete conclusion.
- After finding it, answer from the history and you may cite which past session
  it came from (date / title).
