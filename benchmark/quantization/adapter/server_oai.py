#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""OpenAI-compatible server for the tau3 (tau2-bench / τ³) benchmark.

A SEPARATE process from server_35b.py, on port 8001, dedicated to running tau3.
It exposes the native tool-call engine (infer.engine.generate) as a standard
OpenAI Chat Completions endpoint so tau3 (via LiteLLM, model "openai/...") can
drive the local M50 model as the customer-service *agent*.

Why a second file instead of editing server_35b.py:
  - server_35b.py is the existing production daemon (browser UI + CLI) and does
    NOT support OpenAI `tools` / function calling.
  - The M50 holds exactly ONE 19GB model copy; get_engine() is an in-process
    singleton. So this server and server_35b.py must NEVER run at the same time
    (a second load => OOM "Error 8"). The startup guard below enforces that by
    refusing to start if anything answers on :8000 or :8001.

Concurrency: the device + SSM caches are not re-entrant, so every generation is
serialized under _lock. Run tau3 with --max-concurrency 1 accordingly.

Run:  python server_oai.py        (stop the :8000 daemon first)

NOTE: archived snapshot (from houmo-m50/service-35b/server_oai.py) kept with the
quantization benchmark for reproducibility. The live copy runs from service-35b/
and imports the full `infer` package + `openai_adapter` from that directory; it
cannot run standalone from here (needs the M50 driver + engine). See README.
"""
import os, sys, time, socket, uuid, threading

os.environ.setdefault("TCIM_BACKEND", "Xh2HalBackend")
os.environ.setdefault("HDPL_PLATFORM", "ASIC")
os.environ.setdefault("HOUMO_TARGET", "xh2")

from typing import List, Optional, Any, Dict
from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from loguru import logger
import uvicorn
import json

# Engine SDK (same singleton server_35b.py uses) + the wire-format adapters.
from infer import get_engine
import openai_adapter as oai

PORT = 8001
MODEL_ID = "qwen3.6-35b-a3b"

# ── request schema (OpenAI Chat Completions subset tau3 uses) ────────────────
class ChatMessage(BaseModel):
    role: str
    content: Optional[Any] = None          # str | None | (rich content blocks)
    name: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None

class ChatRequest(BaseModel):
    model: str = MODEL_ID
    messages: List[ChatMessage]
    tools: Optional[List[Dict[str, Any]]] = None
    tool_choice: Optional[Any] = None      # accepted, not enforced (model decides)
    temperature: Optional[float] = 0.7
    top_p: Optional[float] = 0.8
    top_k: Optional[int] = 20
    max_tokens: Optional[int] = 2048
    stream: Optional[bool] = False

# ── engine singleton ─────────────────────────────────────────────────────────
engine = None
_lock = threading.Lock()

app = FastAPI(title="Qwen3.6-35B-A3B OpenAI/tau3 adapter")

@app.on_event("startup")
def _load():
    global engine
    logger.info("Loading Qwen3.6-35B-A3B for tau3 adapter (get-or-load)...")
    engine = get_engine()
    logger.success("Model ready on :%d" % PORT)

@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_ID, "port": PORT}

@app.get("/v1/models")
def list_models():
    return {"object": "list", "data": [{"id": MODEL_ID, "object": "model"}]}

@app.post("/v1/chat/completions")
def chat_completions(req: ChatRequest):
    created = int(time.time())
    native_msgs = oai.oai_messages_to_native(req.messages)
    native_tools = oai.oai_tools_to_native(req.tools)

    with _lock:
        result = engine.generate(
            native_msgs,
            tools=native_tools,
            temperature=req.temperature if req.temperature is not None else 0.7,
            top_k=req.top_k if req.top_k is not None else 20,
            top_p=req.top_p if req.top_p is not None else 0.8,
            max_new_tokens=req.max_tokens or 2048,
        )

    completion = oai.native_result_to_oai(result, req.model, created=created)

    if req.stream:
        # tau3's LLM agent uses non-streaming, but support stream=True minimally
        # by emitting the finished completion as a single SSE chunk + [DONE].
        return StreamingResponse(_as_single_chunk(completion, created, req.model),
                                 media_type="text/event-stream")
    return JSONResponse(completion)


def _as_single_chunk(completion, created, model):
    choice = completion["choices"][0]
    delta = {"role": "assistant"}
    msg = choice["message"]
    if msg.get("content"):
        delta["content"] = msg["content"]
    if msg.get("tool_calls"):
        delta["tool_calls"] = [
            {**tc, "index": i} for i, tc in enumerate(msg["tool_calls"])
        ]
    chunk = {
        "id": completion["id"],
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta,
                     "finish_reason": choice["finish_reason"]}],
    }
    yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"


if __name__ == "__main__":
    # Cross-process guard: the M50 holds ONE model. Refuse to start if anything
    # is already serving on :8000 (server_35b.py) or :8001 (a prior adapter) —
    # a second load would OOM the device.
    for guard_port, who in ((8000, "server_35b.py daemon"), (PORT, "another adapter")):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.5)
        busy = (s.connect_ex(("127.0.0.1", guard_port)) == 0)
        s.close()
        if busy:
            print("=" * 64)
            print(f" Port {guard_port} is already in use ({who}).")
            print(" The M50 holds only ONE model copy — refusing to start a")
            print(" second loader (would OOM, Error 8).")
            print(f" Stop that process first, then run:  python server_oai.py")
            print("=" * 64)
            sys.exit(1)
    # Bind 0.0.0.0 (not 127.0.0.1) so the aider benchmark Docker container can
    # reach this server via host.docker.internal. The cross-process guard above
    # still probes loopback, which is correct.
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
