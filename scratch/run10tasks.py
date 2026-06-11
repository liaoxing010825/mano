#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""跑 10 个发散任务,抓 tool call error/空值,记录 final 供评估。"""
import urllib.request, json, time, sys

BASE = "http://127.0.0.1:8800"

def chat(message, session_id=None):
    """发一条消息,返回 (session_id, events, final, error, timings)。"""
    body = json.dumps({"message": message, "session_id": session_id}).encode()
    req = urllib.request.Request(BASE + "/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    sid = session_id; events = []; final = None; err = None; timings = None
    r = urllib.request.urlopen(req, timeout=600)
    for raw in r:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            ev = json.loads(payload)
        except Exception:
            continue
        t = ev.get("type")
        if t == "session":
            sid = ev.get("session_id")
        elif t == "tool_call":
            events.append(("call", ev.get("tool"), str(ev.get("args"))[:120]))
        elif t == "tool_result":
            res = str(ev.get("result", ""))
            events.append(("result", ev.get("tool"), res))
        elif t == "final":
            final = ev.get("text"); timings = ev.get("timings")
        elif t == "error":
            err = ev.get("text")
    return sid, events, final, err, timings


def analyze(events):
    """从 events 找出可疑的 error / 空值。"""
    issues = []
    for kind, tool, payload in events:
        if kind != "result":
            continue
        r = payload
        low = r.lower()
        # 真错误信号(排除 skill body 里的正常 'error' 文档词)
        if r.strip() == "" or r.strip() == "(no output)":
            issues.append(f"空结果: {tool}")
        elif "usage:" in r and "fetch.py" in r:
            issues.append(f"argparse拒绝: {tool}: {r[:80]}")
        elif "Failed to spawn" in r or "WinError" in r:
            issues.append(f"spawn/路径错: {tool}: {r[:80]}")
        elif "not currently available" in low:
            issues.append(f"action不可用: {tool}: {r[:80]}")
        elif "traceback" in low or "[errorcode" in low:
            issues.append(f"异常: {tool}: {r[:80]}")
        elif low.startswith("error") or low.startswith("error:"):
            issues.append(f"error返回: {tool}: {r[:80]}")
    return issues


TASKS = [
    ("T1-纯对话", [u"你好，简单介绍一下你能做什么？不要调用任何工具。"]),
    ("T2-单股行情", [u"用 Wind 查一下贵州茅台最近10个交易日的行情。"]),
    ("T3-多股估值对比", [u"对比一下贵州茅台、五粮液、洋河股份当前的 PE、PB 估值。"]),
    ("T4-量化全链路", [u"查询比亚迪(002594.SZ)的日线数据并用 kronos 跑一个量化信号。"]),
    ("T5-指数", [u"帮我看一下中证白酒指数(399997.SZ)最近一个月的走势。"]),
    ("T6-实时快照", [u"现在贵州茅台的实时行情是多少？"]),
    ("T7-不存在的股", [u"查一下'宇宙飞船科技(999999.SH)'的行情。"]),
    ("T8-读文件计算", [u"data 目录下 wind/market 里有哪些股票的数据文件？列出来。"]),
    ("T9-多轮", [
        u"用 Wind 查贵州茅台最近20个交易日行情。",
        u"它现在的估值（PE/PB）贵不贵？",
        u"那基于这些数据，用 kronos 给个量化信号吧。",
    ]),
    ("T10-模糊请求", [u"白酒板块最近怎么样？"]),
]

results = []
for name, msgs in TASKS:
    print(f"\n{'='*70}\n### {name}", flush=True)
    sid = None
    task_issues = []
    for i, m in enumerate(msgs):
        print(f"  [turn {i+1}] USER: {m}", flush=True)
        t0 = time.time()
        try:
            sid, events, final, err, timings = chat(m, sid)
        except Exception as e:
            print(f"  !! 请求异常: {type(e).__name__}: {e}", flush=True)
            task_issues.append(f"turn{i+1} 请求异常: {e}")
            continue
        dt = time.time() - t0
        ncall = sum(1 for k,_,_ in events if k=="call")
        issues = analyze(events)
        task_issues += [f"turn{i+1}: {x}" for x in issues]
        tools = [t for k,t,_ in events if k=="call"]
        print(f"  [turn {i+1}] {ncall} calls {tools} | {dt:.0f}s | err={err}", flush=True)
        print(f"  [turn {i+1}] FINAL: {(final or '')[:300]}", flush=True)
        if issues:
            print(f"  [turn {i+1}] ⚠ ISSUES: {issues}", flush=True)
        if err:
            task_issues.append(f"turn{i+1} SSE error: {err}")
        if not final and not err:
            task_issues.append(f"turn{i+1} 无 final 无 error(空回复)")
    results.append((name, task_issues))

print(f"\n\n{'#'*70}\n# 汇总")
for name, iss in results:
    status = "OK" if not iss else f"{len(iss)} 问题"
    print(f"  {name}: {status}")
    for x in iss:
        print(f"      - {x}")
