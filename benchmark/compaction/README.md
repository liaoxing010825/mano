# compaction / memory benchmark — 上下文压缩 + 记忆

mano-alto agent 的压缩/记忆评测套件。把 `2026-06-17` 的一次真实失忆事故(旧 `compact()` 把中段历史压成
一行工具名摘要 → 代词追问失去指代对象 → 瞎搜)变成**可重复、规则判分(无 LLM judge)**的回归基准,并扩展
到 7 个维度。基线模型为端侧 **M50(`qwen3.6-35b-a3b`,`--backend stick`)**;云端 `qwen3.6-flash`
(`--backend cloud`)作开发自检脚手架。

> 背景动机、机制复盘、首个 M50 基线分析见 `research/2026-06-17-compaction-amnesia-micro-compact.md`
> 与 `research/2026-06-23-compaction-benchmark.md`。父级索引(④ compaction 段)见 [`../README.md`](../README.md)。

## 七维度速查

case 按 `kind` 分发到不同执行器(`run.py` 的 `DISPATCH`)。**三个零-LLM 维度(`pure` / `over_limit` /
`prefix_reuse`)可进 CI**;其余四个需 `ANTHROPIC_API_KEY` + backend。

| 维度 | kind | 测什么 | 需 LLM |
|------|------|--------|--------|
| 健壮性 | `pure` | 退化输入(全 tool / 孤儿 tool / 空 list / image list …)下 `micro_compact` / `truncate_to_recent_budget` 不崩、API 合法、幂等、压缩后落到阈值内、首条 user 保留 | 否 |
| 超限拒绝 | `over_limit` | ① 单条超大输入入口拒绝(`stage=oversized_input`)② 消息过多两段式握手第一段 warn —— 均在模型调用前 `return` | 否 |
| 前缀复用 | `prefix_reuse` | 第二次压缩相对"增长后数组"能复用多少 daemon prefix-KV-cache(prefill 成本),出复用比表格、不设阈值 | 否 |
| 失忆 | `amnesia` | 合成"取数+追问"历史 → 施加 micro/full/none 压缩 → 代词追问,看是否记得指代对象 | 是 |
| 细节召回 | `detail_retrieval` | 真实压缩(threshold 触发)后问细节:在对话里→应直接答零 tool;在被清空的 tool 结果里→应定向 shell 重读落盘文件 | 是 |
| 长上下文 | `long_context` | 同一 needle 注入 0/中/高三档无关上下文,画准确率退化曲线(high 档停 0.75<0.8 不触压缩,隔离变量) | 是 |
| 跨 session 记忆 | `memory` | 写 profile 到**隔离临时目录**(不碰真实 `~/.mano-alto/memory`)→ 新建 Conversation 读 memory → 问需依赖 profile 的问题 | 是 |

**失忆维度两条触发路径**:`direct`(直接对 `convo.messages` 调纯函数)+ `threshold`(调低
`MAX_CONTEXT_TOKENS` 让 `send()` 真实触发压缩,验证生产路径)。

## 跑法

```bash
# 0. 一次性：生成 workspace（~/.mano-alto/workspace = config.DATA_DIR = oracle 真值源）
python mock/setup_mock.py

# 1. 零-LLM 维度（秒级，可进 CI，无需 key/backend）
python benchmark/compaction/run.py --dimension robustness
python benchmark/compaction/run.py --dimension over_limit
python benchmark/compaction/run.py --dimension prefix_reuse      # 出前缀复用比表格

# 2. 端侧 M50 全量（需本地 daemon @ 127.0.0.1:8000；占位 key 即可，daemon 不校验）
ANTHROPIC_API_KEY=stick-placeholder PYTHONUTF8=1 \
    python benchmark/compaction/run.py --backend stick

# 3. 单 LLM 维度 / 多 sample / 子集 / 详情
python benchmark/compaction/run.py --dimension amnesia --samples 3
python benchmark/compaction/run.py --dimension detail_retrieval --samples 3
python benchmark/compaction/run.py --cases am01_pronoun_target --verbose

# 4. 纯函数自检（无 LLM）
python benchmark/compaction/check.py             # 断言原语自检
python benchmark/compaction/oracle.py            # 真值表 smoke
python benchmark/compaction/memory_fixtures.py   # 隔离自检（验证不碰真实 memory）
```

> **Windows**：用 `python`(非 `python3`);打印中文/emoji 前加 `PYTHONUTF8=1` 避免 GBK 报错。
> **端侧占位 key**:`--backend stick` 时 daemon 不校验 key,但 `agent.py` import 即构造 client 需非空 key。

结果落 `benchmark/results/compaction/<timestamp>.json`,含 `amnesia_regression_table`
(micro 应记得=✓ / full 应失忆)、长上下文退化曲线、前缀复用表。

## 判分

`check.py`,无 LLM judge——mock 是确定性 oracle,每个正确答案可推导,rule-based 更可重复。case 写 oracle
**符号**(如 `LATEST_CLOSE[600519.SH]`),判分前 resolve 成真值(单一真值源 `oracle.py`)。

- 复用 `end2end/check.py` 的答案/轨迹原语:`num` / `any` / `all` / `none` / `either` / `trace_*`。
- compaction 专属原语:
  - `pure` 维度:`no_exception` / `api_valid`(无 orphan tool)/ `tool_fields_complete` / `idempotent` /
    `under_context_budget`(压缩后落到阈值内)/ `first_user_preserved`(首条 user 逐字保留)。
  - `over_limit` 维度:`event_emitted` / `event_absent`(断言 send() yield 了/没 yield 某事件类型)。
  - 失忆/细节:`trace_no_global_scan`(盲搜=失忆征兆)/ `trace_no_tool` / `trace_reads_file`。

## 增加新 case

在 `cases.py` 对应维度的 `*_CASES` 列表追加 dict(`id` / `dimension` / `kind` / `history` / `assert` /
`note`),自动进 `ALL_CASES`。新维度需在 `_DIMENSION_TO_KIND`、`run.py` 的 `DISPATCH` 和 argparse `--dimension`
choices 各加一行。oracle 真值从 mock 派生,**不要硬编码数字**。

## 已知不在范围

- LLM judge 评分 — mock 是确定性 oracle,rule-based 更可重复。
- 修改 agent 主逻辑 / compaction 实现 — 本套件是回归锚点,优化以它采集的证据为准。
