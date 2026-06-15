---
name: file-search
tag: 工具
description: Find any file on the user's computer by name, content, type, or time — even when they don't know where it is. Use when the user asks "where is...", "find the file/document/PDF about...", "I saved X somewhere", "the doc where I wrote my API key", "what did so-and-so send me", etc. Searches the whole personal index, including files inside apps (e.g. WeChat / WeChat Work downloads).
---

# File search (个人全局检索)

Find a file anywhere in the user's personal files — by **name**, by **content**
(text *inside* PDFs / Word / etc.), by **type**, or by **time** — without knowing
the folder. You run the commands below with the `shell` tool; this skill is just
the playbook.

> **Platform**: these are **macOS** commands (`mdfind` = the Spotlight index).
> They cover the user's personal files and skip system areas automatically.
> (Windows support is separate and not in this skill yet.)

## Why mdfind (not find/grep)

`mdfind` queries the Spotlight index, so it's instant and — crucially — it
searches **inside documents** (PDF/Word/Pages text is indexed). Plain `grep`
can't read binary documents, and `find` would crawl the whole disk slowly. Use
`mdfind`; fall back to `find` only for name-only search if Spotlight is off.

> **Always append `2>/dev/null`** to every `mdfind` command. On a Chinese-locale
> Mac it prints a harmless one-line warning to stderr —
> `[UserQueryParser] ... Couldn't determine the mapping between prefab keywords
> and predicates` — on *every* run, even when the search succeeds. It is **not an
> error**; the results below it are still correct. Redirecting stderr keeps that
> noise out of your output so you don't mistake a working search for a failed one.

## Recipes

**By content (find which document mentions something)** — the workhorse:
```bash
mdfind "api key" 2>/dev/null                 # any file whose name OR text contains "api key"
mdfind -onlyin ~ "qwen agent" 2>/dev/null    # restrict to the home tree
```

**By name:**
```bash
mdfind -name report 2>/dev/null              # filename contains "report"
```

**By type + keyword** (use the `kind:` shorthand on its own):
```bash
mdfind "kind:pdf qwen agent" 2>/dev/null     # PDFs whose name/content has these words
mdfind "kind:presentation 季度" 2>/dev/null   # also: kind:word, kind:spreadsheet, kind:image
```

**By time** — use the raw predicate (don't mix `kind:` shorthand with `&&`):
```bash
# today's PDFs (com.adobe.pdf is the PDF content type)
mdfind 'kMDItemContentType == "com.adobe.pdf" && kMDItemFSContentChangeDate >= $time.today' 2>/dev/null
# this week, any type, name/content has a word: combine with a quoted term
mdfind 'kMDItemFSContentChangeDate >= $time.this_week && kMDItemTextContent == "傅天宇*"cd' 2>/dev/null
```
Time tokens: `$time.today`, `$time.yesterday`, `$time.this_week`, `$time.this_month`.

## Strategy (how to actually find the thing)

1. **Combine the clues the user gave** — type + keyword + time narrows fast. E.g.
   "今天收到的 qwen 训练 pdf" →
   `mdfind 'kind:pdf qwen' 2>/dev/null` then filter to recent, or the time-predicate form above.
2. **Results include app caches** (WeChat / WeChat Work store received files under
   `~/Library/Containers/.../Caches/Files/...`). That's expected — a file someone
   "sent you" usually lives there, so don't discard those paths.
3. **Too many hits?** Tighten: add another keyword, restrict with `-onlyin <dir>`,
   or filter by time. **Too few / none?** Loosen: drop `kind:`, try a single
   distinctive word, or search content instead of name.
4. **Confirm the right one** before answering: check modified time / size with
   `ls -la "<path>"`, or read metadata with `mdls "<path>"` (shows title, dates).
   For a PDF you can also open + screenshot it (screen-capture skill) or extract
   text (pdf skill) to verify it's the document the user meant.
5. **Report the full path** (and a one-line why-this-one: matched on content vs
   name, when it was saved). If several plausible matches, list the top few with
   their paths and dates rather than guessing.

## Notes

- Sender names ("傅天宇 发的") usually aren't in the filename. Lean on
  **content + type + time** instead; the sender may appear in the document text.
- Spotlight may not index every volume (external/network drives, some app
  sandboxes). If a search comes up empty for something that should exist, say so
  and offer a slower `find ~ -iname "*keyword*" 2>/dev/null` name-only fallback.
