---
name: labeling
tag: 工具
description: Batch-label / classify a whole folder of documents against a fixed schema — type, risk level, flags, amounts, sensitive-info — one structured record per file. Use when the user has MANY files to triage/tag/classify (due-diligence contracts, a document pile, a dataset to annotate), not a single doc. Runs entirely on the local model; output is a JSONL you can then filter and dig into.
---

# Batch document labeling (批量打标)

Label every document in a folder against a schema, writing one JSON record per
file to a JSONL. This is for **volume** — hundreds or thousands of files — where
reading each doc and emitting a few labels is the job. It runs each document as an
independent local-model call, so context never piles up and a long run stays cheap
and resumable.

## How to run

```bash
uv run --script ${SKILL_DIR}/scripts/label.py run \
    --in legal/contracts --out output/labels.jsonl --schema contract
```

- `--in`   folder of documents (relative to your workspace, or an absolute path to
  the user's folder anywhere; reads .docx / .pdf / .txt / .md)
- `--out`  JSONL output (relative to your workspace; default `output/labels.jsonl`)
- `--schema`  which label set to apply (see `schemas` below; default `contract`)
- `--limit N`  label only the first N (handy for a quick check before the full run)

It prints progress per file and a final `N labeled, M failed` summary. **Resumable**:
re-running skips files already in the JSONL, so an interrupted long run just continues.

See available schemas and their fields:
```bash
uv run --script ${SKILL_DIR}/scripts/label.py schemas
```

The `contract` schema (due-diligence) labels each file with: `type` (合同类型),
`risk_level` (高/中/低), `risk_flags` (控制权变更 / 超高违约金 / 自动续约 / 缺签字页 /
含敏感信息), `amount` (金额), `has_pii` (是否含个人敏感信息).

## After labeling — filter and dig in

The JSONL is plain text; use the `shell` tool to triage, then go deep on what
matters:

```bash
# how many of each risk level
grep -o '"risk_level": *"[^"]*"' output/labels.jsonl | sort | uniq -c

# the high-risk files (these deserve a human/deep read)
grep '"risk_level": *"高"' output/labels.jsonl

# everything flagged with a control-of-change clause
grep '控制权变更' output/labels.jsonl
```

For the high-risk ones, read the original document (the `pdf` skill for text, or
`screen-capture` + `view_image` to look) and extract the exact clause / write the
finding. The labeling pass is the FUNNEL: label all → filter → deep-read the few.

## Keep in mind

- It uses the **local model** (whatever backend is active) — no data leaves the
  device; a folder of thousands of files costs only local compute, not cloud tokens.
- **A big batch runs much longer than the shell's default timeout.** Hundreds of
  files take far more than the usual cap, so run the label command with the shell
  tool's `timeout=0` (no limit) — it then runs to completion; the user sees live
  progress and can hit Stop. (Don't use timeout=0 for anything else.)
- One document at a time (the on-device model serves requests serially anyway);
  let a big run proceed unattended — it checkpoints after every file.
- If some files fail to parse, they're reported and skipped (not retried); re-run
  to pick them up, or narrow `--in`.
