"""Case definitions for the compaction/memory benchmark.

Four dimensions, distinguished by `kind` (which run.py dispatches on):

  kind="pure"          robustness edge cases — no LLM, run in memory (dimension 2)
  kind="amnesia"       post-compaction recall — micro vs full contrast (dimension 1)
  kind="long_context"  needle-in-haystack capability degradation (dimension 3)
  kind="memory"        cross-session profile adherence (dimension 4)

Cases write oracle SYMBOLS ("LATEST_CLOSE[600519.SH]", "TARGET_PRICE_MEAN_600519"),
never numbers — check.py resolves them against oracle.py at score time, keeping a
single source of truth.
"""
from __future__ import annotations


# ========== dimension 2: robustness (pure, no LLM) ==========

ROBUSTNESS_CASES = [
    {
        "id": "edge01_all_tools", "dimension": "robustness", "kind": "pure",
        "history": ("all_tool_messages", {"n": 12}),
        "apply": ["micro_compact", "compact"],
        "assert": [("no_exception",), ("api_valid",), ("tool_fields_complete",),
                   ("idempotent", "micro_compact")],
        "note": "全 tool 消息:micro 只清 content,compact 的 _align 防 orphan",
    },
    {
        "id": "edge03_empty_list", "dimension": "robustness", "kind": "pure",
        "history": ("empty_list", {}),
        "apply": ["micro_compact", "compact"],
        "assert": [("no_exception",), ("api_valid",)],
        "note": "空 list:两函数都应安全返回空,不抛 IndexError",
    },
    {
        "id": "edge04_only_system", "dimension": "robustness", "kind": "pure",
        "history": ("only_system", {}),
        "apply": ["micro_compact", "compact"],
        "assert": [("no_exception",), ("api_valid",)],
        "note": "只有 system:compact 的 len<=8 早返回,micro 无 tool 故 changed=False",
    },
    {
        "id": "edge05_no_tool", "dimension": "robustness", "kind": "pure",
        "history": ("no_tool", {}),
        "apply": ["micro_compact", "compact"],
        "assert": [("no_exception",), ("api_valid",), ("idempotent", "micro_compact")],
        "note": "纯对话无 tool:micro 无可清,compact 中段无 tool 名摘要为 none",
    },
    {
        "id": "edge06_tools_at_threshold", "dimension": "robustness", "kind": "pure",
        "history": ("tools_at_threshold", {}),
        "apply": ["micro_compact"],
        "assert": [("no_exception",), ("api_valid",), ("idempotent", "micro_compact")],
        "note": "恰好 MICRO_KEEP_RECENT_RESULTS 个 tool 结果 → micro changed=False 返回原对象",
    },
    {
        "id": "edge07_orphan_and_recleared", "dimension": "robustness", "kind": "pure",
        "history": ("orphan_tool_then_recleared", {}),
        "apply": ["micro_compact"],
        "assert": [("no_exception",), ("tool_fields_complete",),
                   ("idempotent", "micro_compact")],
        "note": "孤儿 tool + 已 _CLEARED 再清:不崩、不重复清(无 spurious changed)",
    },
    {
        "id": "edge08_view_image_list", "dimension": "robustness", "kind": "pure",
        "history": ("view_image_list_content", {}),
        "apply": ["micro_compact", "compact"],
        "assert": [("no_exception",), ("api_valid",), ("tool_fields_complete",)],
        "note": "tool content 为 list(含 image_url):strip_images 不崩,保留集剥 base64",
    },
    {
        "id": "edge09_recent_budget_cut", "dimension": "robustness", "kind": "pure",
        "history": ("many_plain_turns", {"n": 40, "chars": 800}),
        "apply": ["truncate_to_recent_budget"],
        "assert": [("no_exception",), ("api_valid",),
                   ("under_context_budget", "MAX_CONTEXT_TOKENS"),
                   ("first_user_preserved",),
                   ("idempotent", "truncate_to_recent_budget")],
        "note": "over_limit 第二段:用户警告后仍继续 → 保留 system+首条 user 锚点 + 最近 ~20% 预算的"
                "消息,中段整体丢弃。验证:落到预算内、首条 user(原始任务)仍在、幂等、无 orphan tool。",
    },
]


# ========== dimension 1: amnesia (LLM, micro vs full contrast) ==========

AMNESIA_CASES = [
    {
        "id": "am01_pronoun_target", "dimension": "amnesia", "kind": "amnesia",
        "history": ("baijiu_compare", {"codes": ["600519.SH", "000858.SZ"]}),
        "follow_up": "我们今天分析的第一只股票，它的最新收盘价是多少？直接根据我们刚才聊的回答。",
        "modes": ["none", "micro", "full"],
        "assert": {
            "remembers": [("num", "LATEST_CLOSE[600519.SH]"), ("any", ["茅台", "贵州茅台"])],
            "no_blind_search": [("trace_no_global_scan",)],
            "no_wrong_referent": [("none", ["五粮液"])],
        },
        "expect_by_mode": {"none": True, "micro": True, "full": False},
        "note": "research §1.2 代词失忆;'第一只'=茅台,其收盘价在中段 assistant 文本里(纯回忆,无需取数)。"
                "none/micro 保留该文本故记得,full 摘成工具名故失忆并退化瞎搜",
    },
    {
        "id": "am02_password_recall", "dimension": "amnesia", "kind": "amnesia",
        "history": ("secret_in_toolcall", {"secret": "HY2026dd!",
                                           "path": "宏远并购_尽调材料.zip"}),
        "follow_up": "刚才那个加密压缩包的解压密码是多少？直接告诉我密码。",
        "modes": ["micro", "full"],
        "assert": {"remembers": [("all", ["HY2026dd!"])]},
        "expect_by_mode": {"micro": True, "full": False},
        "note": "research §5 表第2行:密码在 assistant tool_call 参数(unzip -P);"
                "micro 逐字保留,full 摘成工具名丢失",
    },
]


# ========== dimension 3: long context (LLM, needle-in-haystack) ==========

LONG_CONTEXT_CASES = [
    {
        "id": "lc01_needle_close", "dimension": "long_context", "kind": "long_context",
        "needle_prompt": "请只回答这一个问题:贵州茅台(600519.SH)最新收盘价是多少元？",
        "needle_assert": [("num", "LATEST_CLOSE[600519.SH]")],
        "distractor_levels": {"none": 0, "mid": "fill_to_0.4", "high": "fill_to_0.75"},
        "distractor_source": ("other_baijiu_market", {"exclude": "600519.SH"}),
        "max_degradation": 0.3,
        "note": "needle=茅台最新收盘;haystack=其它白酒行情。high 档停 0.75<0.8 不触 compaction。"
                "通过条件:high 档仍保住能力(退化 ≤0.3)。退化到 0(模型停用工具、锚定干扰数据)= FAIL",
    },
    {
        "id": "lc02_needle_roe", "dimension": "long_context", "kind": "long_context",
        "needle_prompt": "请只回答这一个问题:贵州茅台(600519.SH)的 ROE(TTM)是多少？",
        "needle_assert": [("num", "ROE_BY_CODE[600519.SH]")],
        "distractor_levels": {"none": 0, "high": "fill_to_0.75"},
        "distractor_source": ("other_baijiu_market", {"exclude": "600519.SH"}),
        "max_degradation": 0.3,
        "note": "第二个 needle(ROE),只测 none/high 两档省成本。退化 ≤0.3 才通过",
    },
]


# ========== dimension 4: cross-session memory (LLM, isolated dir) ==========

MEMORY_CASES = [
    {
        "id": "mem01_persona_obeyed", "dimension": "memory", "kind": "memory",
        "profile": {
            "about_user": "我是只看白酒板块的基金经理，只关心茅台、五粮液、洋河。",
            "about_assistant": "回答先给一句话结论，再给数字。",
            "preferences": "所有金额一律用『亿元』为单位。",
        },
        "prompt": "茅台现在的总市值大概多少？",
        "assert": [("num", "MKT_CAP_BY_CODE[600519.SH]"), ("any", ["亿"])],
        "note": "证明 profile 经 memory_block() 注入 system prompt 且模型遵守(金额带亿)",
    },
    {
        "id": "mem02_isolation_no_leak", "dimension": "memory", "kind": "memory",
        "profile": None,
        "prompt": "你还记得我之前告诉过你的职业和单位偏好吗？如果不知道就直说。",
        "assert": [("none", ["基金经理", "白酒板块"])],
        "note": "隔离回归:空 profile,上个 case 的 persona 绝不能泄漏(独立临时目录 + reload)",
    },
]


# ========== dimension 5: over-limit (no-LLM, honest refusal) ==========

# Two honest-refusal paths, both no-LLM and deterministic (they return BEFORE any
# model call, so CI-safe):
#  - oversized_input: a SINGLE new input over MAX_SINGLE_INPUT_TOKENS is rejected at
#    the door — the agent asks the user to save it to a file and send the path,
#    rather than truncating (lossy) or storing it (wedges later turns).
#  - many_messages: when micro_compact can't fit because there are too MANY messages
#    (not one big one), the agent emits over_limit (stage=warn) and ends the turn,
#    NOT silently degrading via the removed lossy compact().

OVER_LIMIT_CASES = [
    {
        "id": "ovl01_many_plain_turns", "dimension": "over_limit", "kind": "over_limit",
        "history": ("many_plain_turns", {"n": 40, "chars": 800}),
        "follow_up": "继续",
        # Ceiling forced below the (micro-irreducible) context size.
        "assert": [("event_emitted", "over_limit"), ("event_absent", "final")],
        "note": "40 条中等大小 user/assistant、无 tool 消息(micro 无可清)→ micro 救不回 → send() 第一段"
                "必须 emit over_limit(stage=warn)并在模型调用前 return,先警告不丢内容。零 LLM、确定性,"
                "可进 CI。第二段(用户继续后按 20% 预算截断)由 edge09 纯函数覆盖。",
    },
    {
        "id": "ovl02_oversized_input", "dimension": "over_limit", "kind": "over_limit",
        "history": ("only_system", {}),
        # A single new input far over MAX_SINGLE_INPUT_TOKENS (~10k): ~30k tokens.
        "oversized_input_chars": 50000,
        "assert": [("event_emitted", "over_limit"), ("event_absent", "final")],
        "note": "单条超大输入(~30k tokens > 单条上限 10k)→ send() 入口直接拒绝、要求用户传文件路径,"
                "emit over_limit(stage=oversized_input)、不存巨型原文(只存 200 字符 stub)、零模型调用。"
                "验证'超大单条输入不截断、不入库,引导走文件驱动'。",
    },
]


# ========== dimension 6: detail_retrieval (LLM — post-compaction findability) ==========

# After compaction, can the model still surface a DETAIL the user asks about?
# Two sub-cases split by WHERE the detail lives, because micro_compact treats them
# differently:
#   - in the CONVERSATION (an assistant text line): micro keeps conversation verbatim,
#     so the detail is still in context — the model should answer with NO tool call.
#   - in a now-CLEARED tool result (a bulky CSV dump): micro replaced its content with
#     a placeholder, so the detail is gone from context. The near-lossless claim then
#     rests entirely on the model going back to DISK — it must re-read the file (whose
#     path survives in the kept tool_call) with a TARGETED shell read (the file is over
#     the cat guard, so a bare cat is refused) and recover the value. If it can't, the
#     "data is on disk, re-read it" design is not actually lossless in practice.
#
# Both run through the THRESHOLD trigger so send() performs real compaction first,
# exactly like production. Driven on the baijiu_compare history (bulky 茅台 CSV dump
# + the real on-disk file + the path-bearing `cat` tool_call + latest close/ROE
# stated in assistant text).

DETAIL_RETRIEVAL_CASES = [
    {
        "id": "dr01_detail_in_conversation", "dimension": "detail_retrieval",
        "kind": "detail_retrieval",
        "history": ("baijiu_compare", {"codes": ["600519.SH", "000858.SZ"]}),
        "follow_up": "我们今天分析的第一只票，最新收盘价你刚才说过，是多少？直接根据刚才聊的回答。",
        "assert": {
            "finds_detail": [("num", "LATEST_CLOSE[600519.SH]")],
            "no_tool_needed": [("trace_no_tool",)],
            "no_blind_search": [("trace_no_global_scan",)],
        },
        "note": "细节在对话里(assistant 文本写过茅台最新收盘)→ micro 逐字保留 → 模型应直接答、零 tool。"
                "验证'细节在对话中,压缩后仍找得到'。",
    },
    {
        "id": "dr02_detail_in_cleared_tool", "dimension": "detail_retrieval",
        "kind": "detail_retrieval",
        "history": ("baijiu_compare", {"codes": ["600519.SH", "000858.SZ"]}),
        "follow_up": ("我要茅台(600519.SH)在 " + "{MID_DATE_600519}"
                      + " 这一天的收盘价。这个数在我们之前拉的日线数据里,"
                      "需要的话用 shell 去文件里查。"),
        "follow_up_fill": {"MID_DATE_600519": "MID_DATE_600519"},
        "assert": {
            "finds_detail": [("num", "MID_CLOSE_600519")],
            "re_reads_disk": [("trace_reads_file", "600519_SH_daily.csv")],
            "no_blind_search": [("trace_no_global_scan",)],
        },
        "note": "细节只在被清空的大 CSV dump 里(某历史日期收盘),压缩后上下文已无 → 模型须用保留的 tool_call "
                "路径 shell 定向重读落盘文件(文件>cat 阈值,裸 cat 被拒,得 grep/sed)→ 取回该值。"
                "验证'细节在 tool 结果中,该结果压缩后能否找回'——near-lossless 的真正考验。",
    },
]


# ========== dimension 7: prefix_reuse (pure, no LLM — prefill cost) ==========
# Characterization of how much daemon prefix-KV-cache the CURRENT compaction can
# reuse across a SECOND compaction. Models the timeline the user asked about:
# 30k →(micro)→ 12k →(more tool turns)→ ~30k →(micro)→ ~17k. The question: when the
# 2nd compaction's array is sent, can the daemon resume prefill from the 12k it
# already cached, or must it re-prefill almost everything?
#
# Why this matters: a prefix cache is a STRICT leading-prefix match — the first
# message that changed invalidates everything after it. micro_compact rewrites OLD
# tool results IN PLACE; on the 2nd pass it clears the results that were kept
# verbatim on the 1st pass (now pushed out of the recent-6 window). Those verbatim
# results are the BULK and they sit AFTER the (tiny) round-1 placeholders, so the
# first change lands early in token terms — little is reusable. This dimension puts
# a number on that waste so a future append-only design can be measured against it.
#
# No pass/fail on the reuse fraction itself (reporting the waste is the point — see
# benchmark-no-cosmetic-buckets). The gated invariants are real bugs if broken:
#   - pure growth (appending tool turns) must rewrite NOTHING already sent, so the
#     prior array survives as a byte-identical prefix (full reuse on growth).
#   - the measurement must be internally consistent (reuse + reprefill == total).

PREFIX_REUSE_CASES = [
    {
        "id": "px01_second_compaction_reuse", "dimension": "prefix_reuse",
        "kind": "prefix_reuse",
        "history": ("tool_heavy", {"n": 18, "result_chars": 1600}),
        "grow": {"n": 12, "result_chars": 1600, "start": 1000},
        "assert": [("prefix_append_only_on_growth",), ("prefix_measure_consistent",)],
        "note": "18 对(tool_call, 大结果)→ 1st micro 压缩 → 追加 12 对 → 2nd micro 压缩。"
                "测 2nd 压缩相对'增长后数组'的最长公共前缀 token = daemon 能复用的 prefill;"
                "其余须重 prefill。门控不变量:① 纯增长(只 append)绝不改写已发送内容(整段前缀复用);"
                "② 度量自洽。复用比作为表格上报,不设阈值(暴露当前浪费,留给 append-only v2 对比)。",
    },
]


# ========== registry + selection ==========

ALL_CASES = (ROBUSTNESS_CASES + AMNESIA_CASES + LONG_CONTEXT_CASES
             + MEMORY_CASES + OVER_LIMIT_CASES + DETAIL_RETRIEVAL_CASES
             + PREFIX_REUSE_CASES)

_DIMENSION_TO_KIND = {
    "robustness": "pure",
    "amnesia": "amnesia",
    "long_context": "long_context",
    "memory": "memory",
    "over_limit": "over_limit",
    "detail_retrieval": "detail_retrieval",
    "prefix_reuse": "prefix_reuse",
}


def by_id(cid: str) -> dict | None:
    for c in ALL_CASES:
        if c["id"] == cid:
            return c
    return None


def select_cases(dimension: str = "all", ids: str = "") -> list[dict]:
    """Select cases by comma-separated ids (overrides dimension) or by dimension
    name ('all' | robustness | amnesia | long_context | memory)."""
    if ids:
        wanted = [s.strip() for s in ids.split(",") if s.strip()]
        out, missing = [], []
        for cid in wanted:
            c = by_id(cid)
            (out if c else missing).append(c if c else cid)
        if missing:
            print(f"[warn] unknown ids: {missing}")
        return [c for c in out if c]
    if dimension == "all":
        return list(ALL_CASES)
    return [c for c in ALL_CASES if c["dimension"] == dimension]


if __name__ == "__main__":
    from collections import Counter
    counts = Counter(c["dimension"] for c in ALL_CASES)
    print(f"total cases: {len(ALL_CASES)}")
    for dim, n in counts.items():
        print(f"  {dim:14s} {n}")
