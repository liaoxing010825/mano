---
name: file-search
tag: 工具
description: Find any file on the user's computer by name, content, type, or time — even when they don't know where it is. Use when the user asks "where is...", "find the file/document/PDF about...", "I saved X somewhere", "the doc where I wrote my API key", "what did so-and-so send me", etc. Searches the whole personal index, including text inside PDFs/Word/Excel.
---

# File search (个人全局检索)

Find a file anywhere in the user's personal files — by **name**, by **content**
(text *inside* PDFs / Word / Excel / etc.), by **type**, or by **time** — without
knowing the folder. Run the script below with the `shell` tool; it's the fast way
to locate a file you can't see, so prefer it over crawling the disk by hand.

## How to run

```bash
uv run --script ${SKILL_DIR}/scripts/filesearch.py <mode> --query TERM [flags]
```

`mode`:
- `name`    — filename contains TERM
- `content` — full-text: TERM appears *inside* the file (the workhorse for "the doc that mentions …")
- `both`    — name OR content

Flags (optional, combine to narrow):
- `--ext pdf,docx`  restrict to file types (comma-separated, no dots needed)
- `--in "<folder>"`  restrict to a folder subtree (absolute path)
- `--days 7`  only files modified in the last N days
- `--limit 30`  max results (default 30)

Output: one **real, openable full path** per line (newest first), or `(no matches)`.

## Limitation
Content search scans the usual document folders (Documents / Downloads / Desktop).
To search content elsewhere, pass `--in "<absolute dir>"`. Name search is not
restricted this way.

## Recipes

```bash
# the document that mentions something (don't know name or folder):
uv run --script ${SKILL_DIR}/scripts/filesearch.py content --query "api key"

# a PDF about a topic, recently:
uv run --script ${SKILL_DIR}/scripts/filesearch.py both --query "qwen agent" --ext pdf --days 14

# by name only:
uv run --script ${SKILL_DIR}/scripts/filesearch.py name --query "季度报告"
```

## Strategy (how to actually find the thing)

1. **Combine the clues** — type + keyword + time narrows fast. "今天收到的 qwen 训练
   pdf" → `both --query qwen --ext pdf --days 1`.
2. **Files someone "sent you"** often live under app download folders (e.g. chat
   apps), which are indexed too — so `content`/`name` finds them; don't assume only
   Documents.
3. **Too many hits?** Tighten: add `--ext`, `--in <dir>`, or `--days`. **Too few /
   none?** Loosen: drop `--ext`, try a single distinctive word, or switch `name` →
   `content` (or `both`).
4. **Confirm the right one** before answering: `ls -la "<path>"`, or verify content
   (pdf skill to extract text, or screen-capture + view_image to look). Sender
   names usually aren't in the filename — lean on content + type + time.
5. **A hit is a lead, not the answer — READ the file.** When you're after a *fact
   inside* a file (a password, a number, an address), `content` search only tells
   you *which file* holds it. Open that file (`cat`/`shell`, or the `pdf` skill) and
   read out the actual value. Don't keep re-searching once you've found the file.
6. **If a query comes up empty/irrelevant, change the WORD, not the `--limit`.**
   `--limit` only caps how many files are listed — raising it never surfaces new
   matches, so repeating the same query with a bigger limit is wasted. Instead try
   synonyms and related terms (密码 ↔ 口令/passphrase/凭据; 发票 ↔ invoice/账单),
   or switch `content`↔`name`↔`both`. Two empty tries on a word → switch the word.
7. **Report the full path** and a one-line why-this-one (matched name vs content,
   when modified). Multiple plausible matches → list the top few with paths/dates.

## Notes

- Returns the real, directly-usable path (good for `view_image`, the `pdf` skill,
  `ls`, …).
- If something that should exist comes up empty, widen the query (drop `--ext`, try
  a single distinctive word, or `name`→`both`) or `--in` a specific folder.
