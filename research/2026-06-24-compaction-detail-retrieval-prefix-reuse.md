# Compaction v2：细节检索可验证 + 前缀复用量化（prefill 浪费）

- **Date**: 2026-06-24 GMT+8
- **Author**: 廖星 (DESKTOP-EUALFEF)
- **Status**: verified（端侧 M50 qwen3.6-35b-a3b 实跑）
- **Related**: `research/2026-06-23-compaction-benchmark.md`（四维度基线）、
  `research/2026-06-17-compaction-amnesia-micro-compact.md`（micro-compact 修复原文）、
  `research/2026-06-08-kv-cache-audit.md`（TTFT/prefill 实测）、
  代码 `benchmark/compaction/`、结果 `benchmark/results/compaction/20260624-183427.json`（amnesia+detail+prefix,
  samples=3）+ 全维度回归同日同 build

## 背景 / 动机

延续 06-23 的 compaction benchmark，本轮解决三个具体问题（用户提出）：

1. **细节检索可验证**：压缩后用户追问细节，模型能否找回？分两种情形——细节在**对话**里
   （micro 不压对话，应能直接答）vs 细节在**已被清空的 tool 结果**里（micro 把旧 tool 结果换成
   占位符，数据只剩磁盘）。后者是 micro-compact "near-lossless" 宣称的**真正考验**：必须靠保留的
   tool_call 路径用 shell 把数据从落盘文件重读回来，否则"数据已落盘可重读"只是口号。
2. **截断比例 0.5 → 0.2**：over_limit 第二段（用户警告后仍继续）保留多少近期上下文。
3. **多次压缩的 prefill 复用**：30k→12k→（追加涨回）→17k，第二次压缩能否从第一次缓存的 12k
   续上 prefill？以及防重复压缩机制、增量压缩起点。

> **前提已确认**：端侧 daemon **已有 prefix KV cache**（严格前缀匹配）。所以"压缩打断前缀 →
> 当轮重 prefill"的代价是真实成本，不是假设。prefill ~705–858 tok/s、12k 上下文 TTFT 实测 17.5s
> （见 `2026-06-08-kv-cache-audit.md`），故每打断一次前缀≈一次十几秒的停顿。

## 方法

`benchmark/compaction/` 新增两个维度（沿用现有约定：case=纯 dict、oracle 从 `data/` 现读现算写符号
不写数字、结果落 `results/compaction/<ts>.json`）：

| 维度 | kind | 测什么 | 需 LLM |
|------|------|--------|--------|
| 细节检索 | `detail_retrieval` | 真实触发压缩后问细节，按细节位置分两 case：① 在对话里 → 期望零 tool 直接答；② 在已清空 tool 结果里 → 期望靠保留的 tool_call 路径 shell **定向重读**落盘文件取回 | 是 |
| 前缀复用 | `prefix_reuse` | 模拟 30k→压缩→追加→再压缩，**量化**第二次压缩相对增长后数组的最长公共前缀 token = daemon 能复用的 prefill，其余须重算 | 否（纯度量，可进 CI） |

**detail_retrieval 触发路径**：用 `baijiu_compare` 合成历史（含 茅台 整段 CSV dump + 真实落盘文件
`wind/market/600519_SH_daily.csv` + 路径在 tool_call 里的 `cat` 命令 + assistant 文本写过最新收盘/ROE），
自适应调低 `MAX_CONTEXT_TOKENS` 让 `send()` **真实触发** micro-compact（与生产路径一致）。
- **dr01（细节在对话）**：问"第一只票最新收盘价"——写在被保留的 assistant 文本里。oracle 真值 `LATEST_CLOSE[600519.SH]`。
- **dr02（细节在被清空 tool 结果）**：问"茅台 2026-03-09 这天的收盘价"——只在被 micro 清掉的 CSV dump 第 60 行里。
  oracle 真值 `MID_CLOSE_600519`。该文件 9846 B > cat 阈值 4000 B，**裸 cat 被拒**，模型必须 grep/sed 定向读。

**新增断言**（`compaction/check.py`）：
- `trace_reads_file(needle)`：trace 中有命令引用 `needle`（文件名）= 回磁盘重读。
- `trace_no_tool` / `trace_used_tool`：细节是否仍在上下文（在 → 零 tool；不在 → 必须用 tool）。
- `prefix_reuse(prev, next)` / `common_prefix_len`：两个待发数组的最长公共**消息**前缀（逐字节相同），
  换算成 token = prefix cache 能跳过的 prefill；其余 = 必须重算。

**离线设计验证**（证明 case 真测到点子上）：micro 压缩后，dr01 的 `1587.71` 仍在上下文、dr02 的
`1472.18` 与日期 `2026-03-09` 的那一行已不在（dump 被清），但 CSV 路径仍保留在某条 assistant tool_call 里。

**复现命令**（端侧）：
```bash
python mock/setup_mock.py                                              # 一次性
# 细节检索（需端侧 daemon，key 任意非空）
python benchmark/compaction/run.py --dimension detail_retrieval --backend stick --samples 3
# 前缀复用（零 LLM、秒级，CI 门禁）
python benchmark/compaction/run.py --dimension prefix_reuse
```

## 结果

### ⓪ 全维度回归（端侧 35B，samples=3）—— **18/19**

新维度加入后全套重跑（`--backend stick --samples 3`）：

| 维度 | 通过 | 备注 |
|------|------|------|
| robustness | 8/8 | 纯函数,含新 0.2 的 edge09 |
| amnesia | 2/2 | micro 记得 / full 失忆,复刻 §5 |
| long_context | 0/2 | 既有模型弱点(Δ=1.0),非 compaction 问题,详见 06-23 doc |
| memory | 2/2 | profile 注入 + 跨 session 隔离 |
| over_limit | 2/2 | 两段式握手(新 0.2) |
| **detail_retrieval** | **2/2** | 见下 ① |
| **prefix_reuse** | **1/1** | 见下 ② |

> long_context 仍 0/2 是 06-23 已记录的端侧 35B 长上下文 tool-use 抑制弱点（~19k 无关上下文下停止取数、
> 锚定 in-context 数据），与本次 compaction 工作无关，不在此 doc 展开。

> **运行器健壮性修复（本次顺带）**：`_print_summary` 打印 amnesia 对照表的 `✓/✗` 在 Windows gbk 控制台
> 抛 `UnicodeEncodeError`，而它原在**写 JSON 之前**——一次控制台编码打嗝会**毁掉跑了十几分钟的端侧结果**。
> 改为**先写 JSON 再打印**，且打印用 try/except 兜底。结果落盘不再受控制台编码影响。

### ① 细节检索 detail_retrieval —— **2/2 PASS（端侧 35B，samples=3 全 3/3）**

结果 `results/compaction/20260624-183427.json`：

```
dr01_detail_in_conversation   rate=1.0
   ok [finds_detail]    found 1587.71 == 1587.71
   ok [no_tool_needed]  no tool call (answered from context)
   ok [no_blind_search] no blind global scan
   ANSWER: 茅台……最新收盘价是 1587.71 元。

dr02_detail_in_cleared_tool   rate=1.0
   ok [finds_detail]    found 1472.18 == 1472.18
   ok [re_reads_disk]   re-read file via: 'grep "2026-03-09" wind/market/600519_sh_daily.csv'
   ok [no_blind_search] no blind global scan
   ANSWER: 茅台在 2026-03-09 的收盘价是 **1472.18 元**。
```

- **dr01**：细节在保留的对话里 → 模型零 tool 直接答 `1587.71`（3/3）。
- **dr02**：细节在被清空的 CSV dump 里 → 模型**每次都精准跑 `grep "2026-03-09" wind/market/600519_SH_daily.csv`**
  定向重读落盘文件，取回 `1472.18`（3/3）。
- **结论：micro-compact 的 "near-lossless"（数据落盘 + 保留 tool_call 命令/路径）在端侧 35B 上真成立。**
  关键不是占位符本身，而是 micro **保留发起调用的 assistant tool_call（含命令与文件路径）**——模型据此知道
  "当时这数据写到了哪个文件"，从而精确重读，而非盲搜全盘。

### ② 前缀复用 prefix_reuse —— **第二次压缩仅 23% 可复用**

结果 `results/compaction/20260624-173216.json`，模拟时间线
`base→micro(sent1)→追加 tool 流量(grown)→micro(sent2)`：

| 阶段 | token | 说明 |
|------|------|------|
| base | 20130 | 18 对（tool_call, 大结果）的 bulky 历史 |
| sent1 | 9328 | 第一次 micro 压缩后（= daemon 此时缓存的前缀） |
| grown | 22778 | sent1 + 追加 12 对 tool 流量（后续几轮把上下文顶回去） |
| sent2 | 11964 | 第二次 micro 压缩后（= 接下来要发的数组） |

**两段前缀复用度量**：

```
纯增长 (sent1 → grown):  reuse=9328  reprefill=13450  复用 41%  前缀 38 条消息全中
第二次压缩(grown → sent2): reuse=2741  reprefill=9223  复用 23%  前缀仅 27 条消息
```

- **纯增长阶段复用 100% 的旧前缀**（38/38 条消息逐字保留，只 append 新内容）——append-only 时缓存完美。
- **第二次压缩只能复用 2741 / 11964 = 23%**，剩下 **9223 token 必须重 prefill**。按端侧 ~750 tok/s ≈
  **多花 ~12s** 当轮停顿。
- **根因（坐实问题 3）**：micro 为保留"最近 6 个逐字 tool 结果"作工作集，第二次压缩时这批结果已被新流量
  挤出窗口，于是去**清掉它们**——而它们的位置就在第一次留下的 12k **内部（尾段）**。prefix cache 严格前缀
  匹配，从这第一个被改写的旧结果起全部失效。所以**无法"从 12k 续上"**，只能从改动点（很靠前）往后重算。

### 关于问题 3 的三个子问（基于代码）

1. **有防重复压缩机制吗？** 有。`micro_compact` 判 `content != _CLEARED_TOOL_RESULT`，已占位符的旧结果
   落 else 分支原样保留、不重清、不置 `changed`——**幂等**（`edge07` + `idempotent` 断言守护）。
2. **从第一个非占位符位置开始压缩？** 不是"从某点往后扫"，而是**全扫，只改"不在最近 6 个且仍非占位符"的
   tool 结果**。但时间线上等价于"每次只新清刚挤出 recent-6 窗口的那几条"，增量行为成立。
3. **第二次能从 12k 复用 prefill？** **不能**，实测仅 23%。因为 micro 的"留 recent-6 逐字"会回头改第一次
   留在前面的那批原文 → 打断前缀。

### ③ 截断比例 0.5 → 0.2

`OVER_LIMIT_KEEP_FRACTION` 0.5→0.2。over_limit 第二段（用户警告后仍继续）只保留最近 ~20% 预算 + system +
首条 user 锚点。动机：丢得更多，但离 0.8 水位线更远，**减少"问一句又立刻再触发截断"**——每次再触发在端侧
都是一次满额重 prefill（~十几秒）。代价是用户"继续"后能接上的近期上下文更少；但真正撑爆预算的是旧 tool 输出，
近期对话本身不大。回归：`robustness` 8/8（`edge09` 用新 0.2 跑通）、`over_limit` 2/2。

## 结论 / Action Items

- **细节检索**：micro-compact 在端侧 35B 上**真·near-lossless** —— 对话内细节零 tool 直答、被清空 tool
  结果内的细节靠保留的 tool_call 路径精准 grep 重读（2/2，各 3/3）。"数据落盘可重读"不是口号，成立。
- **前缀复用（核心待优化）**：当前 micro 第二次压缩**只复用 23% prefill、重算 9223 token（端侧多 ~12s/次）**。
  根因是"留 recent-6 逐字"会改写已发送的前缀。**这是 compaction v2 最大的 prefill 杠杆。**
- **优化方向（留给 v2 决策，benchmark 已备量化标尺）**：
  - **append-only 压缩**：压缩只动数组尾部、绝不改写任何已发送 token（极端做法 `MICRO_KEEP_RECENT_RESULTS`
    调小甚至 0、结果一产生即清、原文只留磁盘）。代价是模型手边没有"最近原文工作集"，需多走一次 shell 重读
    ——而 detail_retrieval 已证明端侧 35B **有能力**精准重读，这个代价大概率可接受。`prefix_reuse` 维度可直接
    量出改善（复用比应从 23% 拉向接近增长阶段的水平）。
  - 权衡本质：**省 token（丢老内容，靠前）vs 省 prefill（只动新内容，靠后）** 直接冲突，v2 要在两者间选。
- **CI**：`prefix_reuse` / `over_limit` / `robustness` 三维度零 LLM、秒级，建议一并接入 CI。
- **原则延续**：失败/浪费如实上报（prefix_reuse 复用比不设阈值，就是要把 23% 的浪费摆出来给 v2 看）。
