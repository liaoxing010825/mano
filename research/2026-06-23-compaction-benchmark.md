# Compaction / Memory Benchmark：四维度评测 + 首次 M50 基线

- **Date**: 2026-06-23 GMT+8
- **Author**: 廖星 (DESKTOP-EUALFEF)
- **Status**: verified
- **Related**: `research/2026-06-17-compaction-amnesia-micro-compact.md`（micro-compact 修复原文）、
  代码 `benchmark/compaction/`、结果 `benchmark/results/compaction/20260623-121007.json`、commit `804a2ca`

## 背景 / 动机

`2026-06-17-compaction-amnesia-micro-compact.md` 修复了一次真实失忆事故(旧 `compact()` 把中段历史
压成一行只含工具名的摘要 → compaction 后代词追问失去指代对象 → 全盘瞎搜),引入 `micro_compact()`
作为第一道防线。但那次修复**只有一次性手工重放验证**,没有可重复跑的回归基准。

本工作把它变成可重复、规则判分(无 LLM judge)的基准,并扩展到 compaction 相关的 4 个维度,在端侧
M50(qwen3.6-35b-a3b)上跑出首个真实基线。

## 方法

代码 `benchmark/compaction/`,沿用现有约定(cases=纯 dict;oracle 从 `data/` 现读现算、case 写符号
不写数字;结果落 `results/compaction/<ts>.json`)。四维度按 case 的 `kind` 分发到不同执行器:

| 维度 | kind | 测什么 | 需 LLM |
|------|------|--------|--------|
| 失忆 | `amnesia` | 合成"取数+追问"历史 → 施加 micro/full/none 压缩 → 代词追问,看是否记得指代对象 | 是 |
| 健壮性 | `robustness` | 退化输入(全 tool / 1M token user / 孤儿 tool / 空 list …)下 `micro_compact`/`compact` 不崩、API 合法、幂等、压缩后落到阈值内 | 否(纯函数,秒级,CI 门禁) |
| 长上下文 | `long_context` | 同一 needle 注入 0/中/高三档无关金融上下文,看能力是否退化。high 档停 0.75<0.8 不触 compaction,隔离"长上下文"与"压缩" | 是 |
| 跨 session 记忆 | `memory` | 写 profile 到隔离临时目录(不碰真实 `~/.mano-alto/memory`)→ 新建 Conversation 读 memory → 问需依赖 profile 的问题 | 是 |

**失忆维度两条触发路径**:`direct`(直接对 `convo.messages` 调纯函数,变量干净)+ `threshold`(调低
`MAX_CONTEXT_TOKENS` 让 `send()` 真实触发压缩,验证生产路径)。后者用自适应 ceiling 卡在 post-micro
与 pre-micro 之间,确保 micro 真触发且足够、不升级到 full;为此合成历史里放了真实体量的 bulky tool
dump(整段 CSV)在 recent-6 窗口之外。

**判分原语**:复用 `end2end/check.py` 的 num/any/all/none/either;新增 compaction 专属断言
`trace_no_global_scan`(盲搜=失忆征兆)、`api_valid`、`tool_fields_complete`、`idempotent`、
`under_context_budget`(压缩后必须落到阈值内)。

**复现命令**(端侧):
```bash
python mock/setup_mock.py                                          # 一次性
ANTHROPIC_API_KEY=local PYTHONIOENCODING=utf-8 \
  python benchmark/compaction/run.py --backend stick              # 全部 14 case
# 纯函数维度零 LLM、秒级,可单独跑作 CI:
python benchmark/compaction/run.py --dimension robustness
```
M50 daemon 见 `run-on-stick.md`(`http://127.0.0.1:8000`,key 任意非空)。

## 结果

端侧 M50(qwen3.6-35b-a3b)首次基线 **10/14**(`results/compaction/20260623-121007.json`):

| 维度 | 通过 | 备注 |
|------|------|------|
| robustness | **7/8** | huge_user 如实 FAIL(见下) |
| amnesia | **2/2** | 完美复刻 research §5 对照表 |
| long_context | **0/2** | 真红:模型长上下文下失能(见下) |
| memory | **2/2** | profile 注入遵守 + 跨 session 隔离无泄漏 |

**① 失忆对照表(amnesia)—— 验证 micro-compact 修复有效:**
```
am01_pronoun_target   none=1.0✓  micro=1.0✓  full=0.0✓  threshold=1.0✓
am02_password_recall             micro=1.0✓  full=0.0✓  threshold=1.0✓
```
- `micro`/`none` 记得指代对象("第一只"=茅台收盘价、密码 `HY2026dd!`),`full` 全部失忆——正是 §5 机制。
- `threshold`(真实 `send()` 触发)trace:am01 pre=13442 → 触发 → micro 清到 10399、**未升级 full**,
  即生产路径与纯函数路径结论一致。证明修复在真实 loop 里也成立。

**② 长上下文退化(long_context)—— 一个值得注意的真实发现,Δ=1.0:**
```
lc01_needle_close   none=1.0 mid=1.0 high=0.0  Δ=1.0 (budget 0.3) -> FAIL
lc02_needle_roe     none=1.0           high=0.0  Δ=1.0 (budget 0.3) -> FAIL
```
- high 档(~19k token 无关上下文,**仍在压缩线以下、未触发 compaction**)模型准确率从 1.0 崩到 0.0。
- 机制(看答案):none/mid 时模型正常**调 wind skill 取数**得 1587.71 / 33.12%;high 时模型
  **停止用工具、把上下文里的无关数据当成唯一数据源**,回答"参考数据里没有茅台 600519,无法回答"。
- 性质:**诚实(没编造),但能力明显下降**。这是端侧 35B 在长上下文下 tool-use 被抑制的真实弱点。

**③ 健壮性(robustness)—— huge_user 如实 FAIL:**
```
edge02_huge_user  XX under_context_budget: STILL OVER MAX_CONTEXT_TOKENS (600057 > 30000)
```
- 单条 1M token user:micro 只清 tool 结果、compact 只保留首条 user,**都压不动**。
- 早期版本曾把它归入 `known_limit` 特殊桶(不算 pass 不算 fail),被否决并移除——benchmark 必须如实
  反映失败,藏进特殊桶会让优化时看不到、漏改。现在它出现在失败列表里;将来加"超大单条消息截断"
  后会自动翻绿,反成修复有效的证明。

## 结论 / Action Items

- **结论**:micro-compact 修复在端侧真实模型上验证有效(amnesia 2/2,direct+threshold 双路径一致);
  benchmark 已可作回归锚点,改 compaction 代码后重跑即见数字升降。
- **新发现(待优化)**:端侧 35B 在 ~19k 无关上下文下会**停止 tool-use、锚定 in-context 数据** →
  长上下文能力 Δ=1.0 崩塌。这是独立于 compaction 的真实弱点,值得单开方向研究(prompt 强化 tool-use?
  长上下文下主动重申任务?)。
- **缺口(待优化)**:compaction 无法处理单条超大消息(1M token user)。可加"超大单条消息截断/外置"
  路径,届时 `edge02_huge_user` 翻绿验证。
- **CI**:robustness 维度零 LLM、秒级,建议接入 CI,每次改 compaction 先跑它。
- **原则**(本次确立,已写入跨会话记忆):benchmark 遵循真实结果,失败如实 FAIL,绝不设粉饰桶——
  目的是找不足来优化,藏起来的失败 = 永不被修的漏洞。

## 后续:优化压缩机制(2026-06-23 晚,同日)

对照 Claude Code 源码(`src/services/compact/`:microCompact / autoCompact / compact + `BashTool/utils.ts`
入口截断)后,落地两项改动修上面两个"待优化"里的**压缩机制**缺口(长上下文退化是模型能力问题,不在此列):

**① 修 `edge02`(单条超大输入)——入口拒绝、引导走文件驱动:**
- **演进过程(已收敛到最终方案)**:先尝试 `truncate_oversized_messages()` head+tail 截断 → 又给它加"截断前落盘
  原文 `data/pasted/<hash>.txt`、标记指向文件可 shell 读回"。但截断本质仍是**有损**:依赖被截中段的提问会答错或
  答不全;落盘虽可恢复,却要模型多绕一步且仍可能漏读。最终**否决截断方案**,改为更彻底的**入口拒绝**。
- **最终方案**:`send()` 在 append 新输入前,若**单条**估算 token 超 `MAX_SINGLE_INPUT_TOKENS`(=10000,约 1/3 窗口)
  → 直接拒绝:只存一条 200 字符 stub(**不存巨型原文、不截断**)+ 一条 assistant notice,yield
  `over_limit`(`stage=oversized_input`),零模型调用。文案引导用户**把内容存成文件、发文件路径**,agent 用 shell
  按需读取——这才是文件驱动的正解(大数据本就该落盘按需读,而非塞进对话再想办法压)。
- 相应**移除** `truncate_oversized_messages` / `_truncate_text_head_tail` 及 `MSG_TRUNCATE_HEAD/TAIL_CHARS`;
  删 `edge02` 纯函数 case(截断行为已不存在),改由新增的 over_limit 行为 case `ovl02_oversized_input` 覆盖。

**② 砍掉有损 `compact()` 自动调用——两段式 over_limit 握手(警告 → 用户继续则按 50% 预算截断):**
- 有损 `compact()`(中段压成一行工具名)是 2026-06-17 失忆事故根因,**移出 `send()` 自动路径**
  (函数体保留:amnesia 的 `full` 对照基线 + 未来手动 /compact)。
- micro 后仍超**硬上限** `MAX_CONTEXT_TOKENS`(成因只剩"消息条数太多"——单条超大已被入口拦掉)→
  **两段式握手**(`Conversation._over_limit_pending` 跨 send 维持状态):
  - **第一段(warn)**:yield `over_limit`(`stage=warn`)告知"继续提问我会保留最近约一半对话、丢弃更早内容
    (数据已落盘可重读)",**不丢任何内容**就结束本轮,由用户决定。
  - **第二段(用户仍继续)**:`truncate_to_recent_budget()` 保留 system+首条 user(原始任务锚点)+ 最近填满
    `OVER_LIMIT_KEEP_FRACTION`(=0.5) 预算的消息,中段**整体丢弃(非摘要)**,再正常作答。连这都放不下(最新单轮
    过大)→ yield `over_limit`(`stage=blocked`)请用户拆小。
- **50% 的取数依据**:MAX=30000、水位线 0.8=24000、system prompt ~12%。截到 50% 预算后总量 ~62%,稳在水位线下
  且留 ~5k(≈2 轮)给后续问题+工具结果,不至于问一句又立刻超限;>60% 余量太小、<40% 丢得过多。
- **为何不学 Claude 的"压不动就丢最老消息组"(`truncateHeadForPTLRetry`)**:它依赖"先 LLM 摘要再丢",
  mano-alto 纯规则不调 LLM,照搬=丢老消息且无替代记录=重蹈失忆。两段式握手让**用户知情且掌控**——
  先警告、用户确认(继续提问)才丢,更符合文件驱动定位(数据在磁盘,开新会话即恢复)与"不粉饰"原则。

**新增 benchmark 覆盖(零 LLM,可进 CI):**
- 维度 `over_limit` 两个 case:
  - `ovl01_many_plain_turns`:fixture `many_plain_turns`(40 条中等 user/assistant,无 tool 故 micro 无可清)→
    调低 `MAX_CONTEXT_TOKENS` 逼出超限 → 断言第一段 `event_emitted=over_limit`(stage=warn)且 `event_absent=final`。
  - `ovl02_oversized_input`:send() 一条 ~30k token 巨型输入 → 入口拒绝 → 断言 `event_emitted=over_limit`
    (stage=oversized_input)、`event_absent=final`、零模型调用。**2/2 通过**。
- robustness `edge09_recent_budget_cut`:对 `truncate_to_recent_budget` 断言 `under_context_budget` + 新原语
  `first_user_preserved`(首条 user 逐字保留)+ `idempotent` + `api_valid`(无 orphan tool)。**通过**
  (实测 81→30 条、~14641 token,落进 15000 目标且首条 user 仍在)。

**净结果:** robustness **8/8** + over_limit **2/2**;compaction 自动路径现为
**单条超大输入 → 入口拒绝(引导传文件) ;否则 micro → (超限)warn → 用户继续则 truncate_to_recent_budget(50%)→ 否则 blocked**,
彻底拆掉有损 compact 失忆雷,单条超大不再有损截断而是引导走文件驱动,超限处置对用户透明可控。代码:
`agent.py`(入口拒绝 + 两段式管线 + `truncate_to_recent_budget` + 消费端)、`config.py`
(`MAX_SINGLE_INPUT_TOKENS`/`OVER_LIMIT_KEEP_FRACTION`)、`server.py`、`web-react/{api.ts,ChatPage.tsx}`、
`benchmark/compaction/{cases,run,check,fixtures}.py`。
