# mano-alto 长期记忆设计（端侧精简版）

- **Date**: 2026-06-12 GMT+8
- **Author**: hanning (mac)
- **Status**: draft（设计，未实现）
- **Related**:
  - 参考：Claude Code 记忆系统（`memdir/`、`services/extractMemories/`，4 类 taxonomy + 一文件一记忆 + MEMORY.md 索引 + fork 子 agent 提取）
  - 现状：`data/memory/{preferences,history,watchlist}.md`（已建目录，**未接入 loop**，OQ #6）
  - 接入点：`prompts.py`（system prompt 注入）、`agent.py`（`Conversation.__init__` 固化 prompt / loop 结尾）
  - 端侧约束：`research/run-on-stick.md`（35B ~28 tok/s，大 system prompt 加 prefill 延迟）

## TL;DR

给 mano-alto 加长期记忆，但**端侧优先 = 极致精简**。与 Claude Code 的关键差异 + 取舍：

1. **全局单一记忆，不分 project**（mano-alto 是单用户金融助手，没有 per-project 概念）。
2. **只用 3 类**：`user`（必须）、`reference`（要有）、`feedback`（可有，但**短小精悍**）。**砍掉 `project`**（Claude Code 那类是"谁在做什么、merge freeze"等团队/项目动态，mano-alto 用不上）。
3. **硬预算**：整个记忆注入 system prompt 的部分 **≤ ~40 行 / ~600 tokens**，超了拒绝写入并提示精简。过长记忆直接拖慢端侧 + 污染上下文，这是第一约束。
4. **写入由 agent 自主 + 用户显式**，但**注入是固化的**（system prompt 在 `Conversation.__init__` 建一次），所以**新写的记忆下一个会话才生效**——和现有 skill 开关同款语义，可接受。

## 一、为什么这么裁剪

| Claude Code | mano-alto | 原因 |
|---|---|---|
| per-project 记忆目录 | **全局单一** | 单用户、单场景，无 project 概念 |
| 4 类 user/feedback/project/reference | **user / reference / feedback** | project 类是团队动态，不适用 |
| MEMORY.md 索引 + N 个文件 + /dream 蒸馏 | **单文件，无索引无蒸馏** | 端侧记忆量小（个位数条），多文件+索引是过度工程，反而占 token |
| fork 子 agent 提取（额外模型调用） | **主 agent 顺手写 / 用户显式**，不 fork | 端侧 28 tok/s，跑一个 fork 提取 agent 太贵 |
| 召回时机复杂（findRelevantMemories） | **全量常驻 system prompt** | 量小到可以全量塞，省掉召回逻辑；但正因常驻，**必须卡死预算** |

核心哲学不同：Claude Code 记忆可以长（云端、按需召回）；**mano-alto 记忆必须短到能永久常驻 system prompt 而不拖慢端侧**。

## 二、存储格式

**单文件**：`data/memory/memory.md`（替换现有 preferences/history/watchlist 三个空壳）。
> 路径放 `data/memory/`（沿用现有）；端侧单用户，全局即可。未来若要跨 checkout 持久，可挪 `~/.mano-alto/memory.md`（像 skills_enabled.json），待定。

格式**极简**，无 frontmatter、无索引，就是分类小标题 + 一行一条 bullet：

```markdown
# 长期记忆

## user
- 用户是量化研究员，看白酒板块为主；偏好直接给结论再给数据，不要寒暄。

## reference
- 自选股清单在 data/wind/securities.csv；常看茅台/五粮液/洋河。
- 一致预期数据来自 wind consensus，目标价看 mean。

## feedback
- 报告默认用表格对比，不要长段落。（Why: 用户说一眼看不过来）
```

规则：
- **一条 = 一行 bullet**（feedback 可带极短 `（Why: …）`，但整条 ≤ 1 行）。
- 三个固定小标题 `## user / ## reference / ## feedback`，缺类就空着。
- **无 project 类**。

## 三、注入 system prompt

在 `prompts.py` 加一个 `{memory_block}`，`build_system_prompt` 读 `data/memory/memory.md`，**截断到预算**后注入：

```
## 长期记忆
<memory.md 内容，已按预算截断>
```

- 预算：**≤ 40 行 / ≤ 600 tokens**（常量 `MEMORY_MAX_LINES` / `MEMORY_MAX_CHARS`）。超出时截断 + 末尾警告（类似 Claude Code 的 MEMORY.md 截断），并在写入侧拦截（见下）。
- 空记忆 → 整段不注入（不浪费 token），和无-skills 变体同理。
- 注入发生在 `Conversation.__init__`（和 roster 一起固化），**仅对新会话生效**。

## 四、写入：两条路（都极简）

### A. 用户显式（必做）
- 用户说"记住 X" / "以后都用 Y" → agent 把它归到 user/reference/feedback 之一，**追加一行**到 memory.md。
- 走现有 `shell` 工具即可（`echo >> memory/memory.md` 或一个小 helper），**不需要新工具**——但更稳妥是加一个极小的 `memory` 工具（见取舍）。

### B. agent 自主（可选，第二期）
- **不学 Claude Code 的 fork 子 agent**（端侧太贵）。改为**轻量**：在 system prompt 的"长期记忆"段加一句指令——*"当你学到关于用户的稳定偏好/外部资源指针/被纠正的工作方式，且它简短且未来有用时，追加一行到记忆。可推导的、临时的、冗长的不要存。"*
- 让主 agent 在答完顺手写（一次 shell 追加），**不额外起 agent**。
- 第一期可以先只做 A（用户显式），观察后再决定要不要 B。

### 写入护栏（关键，防污染/防膨胀）
无论 A/B，写入时强制:
- **去重**：先读 memory.md，已有相近条目则更新而非新增。
- **预算拦截**：写入后若超 `MEMORY_MAX_LINES`，拒绝并提示"记忆已满，请精简/删旧条"。
- **what-not-to-save**（借 Claude Code）：可推导的（代码/文件路径/数据值）、临时的（本次任务）、冗长的（PR 列表/活动摘要）一律不存——即便用户说"记住"，也反问"哪点是稳定且非显然的"。

## 五、取舍 / 待决

- [ ] **用 shell 追加 vs 加 `memory` 工具**：shell 零新代码但模型可能写脏格式；小工具（`memory(action=add/list, type, text)`）能强制格式+去重+预算，更可控。倾向**加小工具**（几十行，值得）。
- [ ] **自主写入（B）第一期做不做**：建议**先只做 A + 注入**，B 留观察。因为端侧自主写入若失控，污染的是**每个会话的 system prompt**，代价最大。
- [ ] **记忆位置**：`data/memory/`（现状，随 data 清理可能丢）vs `~/.mano-alto/memory.md`（持久）。倾向后者（记忆该比 data 工作区更持久）。
- [ ] **预算具体值**：40 行/600 tokens 是初值，端侧实测 prefill 延迟后再调。

## 六、与现状的差异（要清理的）
- 删除 `data/memory/{preferences,history,watchlist}.md` 三个空壳，合并为单 `memory.md`。
- watchlist（茅台/五粮液/洋河）若要保留 → 归到 `## reference` 一行。
- OQ #6（memory 接入 loop）由本设计承接。

## Action Items
- [ ] 一期：`memory.md` 格式 + `prompts.py` 注入（带预算截断）+ 用户显式写入（小 `memory` 工具或 shell）。
- [ ] 验证：端侧测注入前后 prefill 延迟差，校准预算；测"记住 X" → 下个会话生效。
- [ ] 二期（观察后）：agent 自主写入 + 护栏。

> **2026-06-26 状态变更：本设计冻结为 FUTURE FEATURE（good-to-have, optional），暂不实现。详见第七节。**

---

## 七、状态：FUTURE FEATURE（2026-06-26 复盘 + 冻结）

**结论：长期记忆是 good-to-have、optional，当前不实现。** 现状的两层已够用，第三层（动态记忆）攒着待未来。这次复盘对照了 Claude Code 2.1.88 源码，确认了机制与取舍，归档于此。

### 现状已有两层（不动）
| 层 | 实现 | 作用 |
|---|---|---|
| **静态画像** | `memory.py` 的 `user.md`（≤1200 字符 / 30 行），逐字注入 system prompt | 用户是谁、要助手怎么做、偏好 |
| **历史检索** | `memory-search` skill（读 `~/.mano-alto/sessions/*.json`） | 按需翻"以前问过/结论是什么" |

缺的第三层 = **对话中产生的、跨会话稳定的动态事实/偏好/反馈**（如"web-first 工作流"）。本设计就是这一层，**冻结待未来**。

### Claude Code 那套为什么不抄（端侧不适用）
源码 `src/services/extractMemories/` + `src/query/stopHooks.ts`：每轮 query loop 结束（最终回答、无 tool call）时，`handleStopHooks` **fire-and-forget** 分叉一个"记忆提取子 agent"（`runForkedAgent`，perfect fork 共享 prompt 缓存、限权沙箱只能读+写 memory 目录、maxTurns 5、游标/主-后台互斥/合并尾随运行）。
→ 对 mano-alto **过度工程**：① 端侧 35B ~28 tok/s，每轮再 fork 一个 agent 跑提取 = 双倍算力，太贵；② mano-alto 没有 stopHook/prompt-cache/子 agent 基础设施。**取它的"文件式记忆 + 分类 + 索引"思想，落地成主 agent 显式读写，不要子 agent。**（与第四节"不学 fork 子 agent"一致。）

### 三个难点 + 已定决策（未来实现时遵循）
1. **何时触发**：sys prompt 写规则，**不做后台自动**。显式（用户说"记住"）必写；隐式（发现跨会话稳定偏好）可写、规则保守。靠主 agent 在正常 loop 里调 `memory` skill，不引入 stopHook/fork。
2. **如何记录 + 控长度**：**用"索引常驻 + 正文按需读"，不用 append+compact。**
   - 否决了"单文件一直 append、超限 compact"——compact 会丢细节，且违背"文件驱动不是上下文驱动"。
   - 采用：一条记忆一个 `.md`（带 frontmatter: type/source/date），`MEMORY.md` 只存一行索引；**sys prompt 只注入索引**（每条一行、便宜），正文留磁盘按需 `shell` 读。长度天然受控，无需 compact。
   - 这正是第四节"硬预算"的更优实现：索引常驻而非全文常驻。
3. **冲突**：优先级 **显式 > 隐式、最近 > 以前**（用户定）。落地：**写入时去重/更新**（同主题更新而非新增，在写入时化解冲突，对齐第四节"写入护栏"）；frontmatter 存 `source`+时间戳，并存冲突时按上述优先级排。

### 未来实现形态（skill + sys prompt 分工，不是二选一）
- **写** → 新建 `memory` skill（封装预算/去重/冲突，模型只管"记这条"）。
- **触发** → sys prompt 一句保守规则。
- **读** → sys prompt 注入 `MEMORY.md` 索引 + 正文按需读（可并入 `memory-search`）。

**何时解冻**：等核心（端侧 agent loop / 取数 / 量化 / 文档 / app 交付）稳定、且确有跨会话记忆的真实需求时再做。在此之前，"记住 X"由用户在 `user.md`/onboarding 里显式维护即可。
