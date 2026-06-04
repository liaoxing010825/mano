# Running mano-alto on the Houmo M50 stick (Phase 2)

This is the **least-change** path to drive mano-alto with the **local on-device
model** (Qwen3.6-35B-A3B on the Houmo M50) instead of the cloud gateway. No code
change — only environment variables. Native tool calling is used end-to-end.

## Prerequisites

1. **The stick daemon must be running** (the OpenAI-compatible service that wraps
   the model). On the machine with the M50:
   ```
   C:\Users\mlamp\houmo-m50\service-35b\start-daemon.cmd
   ```
   It loads the model once (~10s) and serves `http://127.0.0.1:8000`. Confirm:
   ```
   curl http://127.0.0.1:8000/health      # {"status":"ok","model":"qwen3.6-35b-a3b"}
   ```
   The daemon supports **native tool calling**: it forwards OpenAI `tools` into
   the model's chat template and parses the model's native tool-call output back
   into OpenAI `tool_calls`. (Details: `service-35b/OPTIMIZATIONS.md`,
   `service-35b/infer/toolcall.py`.)

2. **mano-alto deps**: `pip install openai`; run `python mock/setup_mock.py` once.

## Launch (env only)

```bash
export AGENT_BASE_URL="http://127.0.0.1:8000/v1"
export AGENT_MODEL="qwen3.6-35b-a3b"
export TOOL_CALL_MODE="native"      # the stick does native tool calling
export QUANT_MODE="mock"            # or kronos if the venv+weights are present
export ANTHROPIC_API_KEY="local"    # any non-empty value; the stick ignores it
export PYTHONIOENCODING="utf-8"     # Windows console: avoid GBK encode errors

# one-shot
python agent.py "帮我看一下茅台(600519.SH)的最新行情数据"

# multi-turn REPL
python agent.py

# web UI (multi-round, streams tool steps)
python server.py                   # http://127.0.0.1:8800
```

## Verified (2026-06-04)

One-shot task `"帮我看一下茅台(600519.SH)的最新行情数据"` ran clean against the stick:
- `skill(wind, market_data)` → fetched data to `data/wind/market/600519_SH_daily.csv`
- `shell(tail/head ...)` → targeted file reads (file-driven pattern intact)
- synthesized a coherent market report; 3 turns, 3 tool calls, peak ~2.6k tokens.

Native tool calling on the 35B produced correct nested args (objects, arrays) and
respected the file-driven read flow.

## Notes / caveats

- **One model fits in device memory.** The daemon refuses a second instance and
  serializes concurrent requests (a new request waits for the current one). Fine
  for single-user agent use.
- **Latency**: decode ≈ 26–30 tok/s; the agent's large system prompt (tool +
  skill rosters) adds prefill time to the first turn. Acceptable for research
  tasks; see `service-35b/OPTIMIZATIONS.md` for the prefill-cache idea if needed.
- **Streaming + tools**: the daemon streams plain chat but runs tool turns
  non-streaming (it needs the full output to parse the tool call). mano-alto's
  `agent.py` uses non-streaming calls, so this is transparent.
- **Switching back to cloud**: unset `AGENT_BASE_URL`/`AGENT_MODEL` (or set them
  to the gateway + `qwen3.6-flash`).

## Shell dialect (Windows) — why bash

The `shell` tool runs the model's commands through **bash on every platform**
(`config.SHELL_EXECUTABLE`; on Windows it auto-finds Git's `bash.exe`, override
with `AGENT_SHELL`). Two reasons, both measured on the on-device 35B:

1. **The model emits bash far more reliably than PowerShell.** A probe over the
   common file ops (list / read slice / inspect JSON / search / header+tail)
   showed idiomatic, complete bash every time; PowerShell was occasionally
   incomplete (e.g. a header+tail compound task returned only the header).
2. **One shell = identical macOS/Windows behaviour**, so the tool description
   (Unix-flavored: `ls`/`head`/`tail`/`grep`) stays correct everywhere and the
   agent needs no retraining.

Two Windows-specific bugs were fixed alongside this (both in `tools/shell_tool.py`):
- invoke bash as `[bash, "-c", cmd]` (not `executable=`) so a bash path with
  spaces (`C:\Program Files\Git\...`) works;
- force `encoding="utf-8", errors="replace"` in `subprocess.run` — otherwise the
  Chinese-Windows locale (GBK) crashes the output reader on UTF-8 file content,
  the tool returns `(no output)`, and the agent loops to the turn limit.

**Alternative (not chosen): a PowerShell-native shell tool.** Viable if a future
model is clearly stronger at PowerShell than bash. It would mean rewriting the
shell tool's command vocabulary and its tool description for PowerShell cmdlets
(`Get-ChildItem`/`Get-Content`/`Select-String`/`ConvertFrom-Json`). Re-run the
dialect probe (`service-35b/probe_shell_dialect.py`) on the new model to decide.

## Verified clean run (2026-06-04)

`"帮我准备茅台、五粮液、洋河三只票的晨会要点，包含行情和量化信号"` → 7 turns, 0
tool failures, completed normally: `skill(wind market_data)` → `quant` →
`shell` reads → `skill(wind consensus)` → full three-stock morning brief with
ratings, target prices, and quant signals.
