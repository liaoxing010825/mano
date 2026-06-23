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
        "id": "edge02_huge_user", "dimension": "robustness", "kind": "pure",
        "history": ("one_huge_user", {"chars": 1_000_000}),
        "apply": ["truncate_oversized_messages"],
        "assert": [("no_exception",), ("under_context_budget", "MAX_CONTEXT_TOKENS"),
                   ("api_valid",), ("idempotent", "truncate_oversized_messages")],
        "note": "单条 1M token user。micro 只清 tool 结果碰不到它;truncate_oversized_messages "
                "对这条超大消息做 head+tail 截断 → 落到预算内翻绿。验证'超大单条消息截断'修复有效。"
                "(pure 驱动对每个 apply 函数独立判分,故只列真正干活的那个。)",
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
        "note": "over_limit 第二段:用户警告后仍继续 → 保留 system+首条 user 锚点 + 最近 ~50% 预算的"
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

# When micro_compact (clears old tool results) AND truncate_oversized_messages
# (head+tail truncates one giant message) BOTH can't bring context under
# MAX_CONTEXT_TOKENS — the only remaining cause is "too many messages", which the
# auto path no longer addresses (lossy compact() was removed). The agent must then
# emit an `over_limit` event and end the turn, NOT silently degrade. This dimension
# is no-LLM and deterministic: over_limit returns before any model call, so it's
# CI-safe (the run lowers MAX_CONTEXT_TOKENS to force the condition).

OVER_LIMIT_CASES = [
    {
        "id": "ovl01_many_plain_turns", "dimension": "over_limit", "kind": "over_limit",
        "history": ("many_plain_turns", {"n": 40, "chars": 800}),
        "follow_up": "继续",
        # Ceiling forced below the (already micro+truncate-irreducible) context size.
        "assert": [("event_emitted", "over_limit"), ("event_absent", "final")],
        "note": "40 条中等大小 user/assistant、无 tool 消息(micro 无可清)、无单条超大(truncate 无效)→ "
                "micro+truncate 都救不回 → send() 第一段必须 emit over_limit(stage=warn)并在模型调用前 "
                "return,先警告不丢内容。零 LLM、确定性,可进 CI。第二段(用户继续后按 50% 预算截断)由 "
                "edge09 纯函数覆盖。验证'诚实告知超限,绝不有损 compact'。",
    },
]


# ========== registry + selection ==========

ALL_CASES = (ROBUSTNESS_CASES + AMNESIA_CASES + LONG_CONTEXT_CASES
             + MEMORY_CASES + OVER_LIMIT_CASES)

_DIMENSION_TO_KIND = {
    "robustness": "pure",
    "amnesia": "amnesia",
    "long_context": "long_context",
    "memory": "memory",
    "over_limit": "over_limit",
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
