# CLAUDE.md — mano-alto

> 端侧金融研究 Agent（Phase 1 云端验证）。本文件给未来的 coding agent / 维护者快速建立上下文。
> **请随代码变更随时更新本文件，保持准确。**

## 这是什么

一个**文件驱动**的轻量金融研究 Agent：用户用自然语言下指令（如"准备茅台五粮液洋河的晨会要点"），
agent 自主编排工具完成——下载数据到本地文件、用 shell 按需读取分析、调量化模型出信号、综合成晨会报告。

核心设计决策：
- **文件驱动，不是上下文驱动**：数据落盘到 `data/`，模型用 shell 按需读取片段，不把大数据塞进上下文。
- **Agent 自主编排**：不预设工作流，模型根据任务和工具自己决定调用顺序。system prompt 刻意不写"先下载再读取"这类死板约束。
- **延展性优先**：加一个 tool = 写一个 `@register_tool` 文件 + 在 `tools/__init__.py` 加一行 import，agent loop 零改动。tool / skill / mcp 未来都套这个壳。

这是整套金融场景的**第一个 demo case**，后续会扩更多 tool 和场景。

## 背景与约束

- **当前阶段**：Phase 1 云端验证。验证重点是 **35B 级模型的 tool calling 能力 + 长上下文能力**。
- **Phase 2**：迁移端侧（后摩算力棒，OpenAI 兼容 daemon @ localhost:8000）。迁移只需改 `BASE_URL` + 加 tool-call adapter（config 已留 `TOOL_CALL_MODE` 开关）。
- 规格书原文：`/Users/mlamp/Downloads/agent-implementation-spec (2).md`（v3.0，含 2.6 demo 流程图）。

## 运行环境

- **Agent 主进程**：系统 `python3`（当前 3.14），依赖仅 `openai`。**无 torch**。
- **模型网关**：`https://llm-gateway.mlamp.cn/v1`（OpenAI 兼容），key 读 `ANTHROPIC_API_KEY`。
  - 默认模型 `qwen3.6-flash`（已验证支持原生 `tools`/`tool_choice`）。
  - 网关返回准确 `usage.prompt_tokens` —— agent 用它做权威 token 计数（不靠本地估算）。
- **Kronos 量化模型**：跑在独立 venv `/Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python`
  （Python 3.13 + torch 2.11 + MPS）。Agent 通过 subprocess 调它，**torch 与主进程隔离**。
- 网络需代理时：`export https_proxy=http://127.0.0.1:8118; export http_proxy=http://127.0.0.1:8118`
  （注意：调 Kronos 时 quant tool 会主动 **unset 代理** 并设 `HF_HUB_OFFLINE=1`，因权重已在本地）。

## 文件结构

```
mano-alto/
├── agent.py              # Conversation 类（跨轮次持久 messages）+ 多轮 loop；CLI/REPL 入口
├── server.py            # 网页后端：stdlib HTTP + SSE 流式，按 session 持有 Conversation
├── web/index.html       # 聊天前端：流式显示工具步骤 + markdown 渲染 + 多轮追问
├── config.py             # 全部配置（API / 路径 / 护栏阈值 / Kronos 参数）
├── prompts.py            # system prompt 模板（tool 清单 + skill 清单从各自 registry 注入）
├── tools/
│   ├── registry.py       # @register_tool 注册表（tool 延展性核心）
│   ├── __init__.py       # import 各 tool 即注册；导出 dispatch/get_schemas/...
│   ├── shell_tool.py     # shell：黑名单 + cwd 限制 + 输出截断 + 大文件 cat 拦截
│   ├── quant_tool.py     # quant：mock / kronos 双模式
│   ├── skill_tool.py     # skill：统一桥接工具，按需加载某个 skill 正文
│   └── kronos_runner.py  # Kronos 推理脚本（由 venv python 以 subprocess 执行，不被主进程 import）
├── skills/
│   ├── registry.py       # skill 扫描+frontmatter 解析（渐进式披露：只露名字/描述）
│   ├── __init__.py       # import 即扫描 skills/
│   └── wind/             # 第一个 skill：自包含能力包
│       ├── SKILL.md      # 知识：WindPy API 参考 + 「如何取数（跑 fetch.py）」
│       └── fetch.py      # 可执行：取数脚本（mock/real 双模式），agent 用 shell 运行
├── mock/
│   ├── setup_mock.py     # 生成基础 mock 数据（行情/研报/一致预期/基本面/memory），并调 setup_extra
│   └── setup_extra.py    # 生成扩展 mock 数据（分钟/实时/指数/资金流/财务/分红/估值），确定性
├── scratch/
│   └── kronos_pipeline_probe.py  # 一次性验证脚本（Wind→Kronos 链路），非 agent 一部分
├── data/                 # agent 工作区（运行时生成）
│   ├── wind/             # 原始数据：market/reports/consensus/intraday/realtime/index/
│   │                     #   moneyflow/financials/dividends/valuation/ + fundamentals.json
│   ├── processed/        # 预处理特征（目前由 quant tool 内部处理，未落盘）
│   ├── output/           # 报告输出
│   └── memory/           # preferences.md / history.md / watchlist.md（暂未接入 loop）
└── CLAUDE.md             # 本文件
```

## Tools 与 Skills

**Tools（可执行函数，`@register_tool` 注册）**：

| tool | 作用 | 关键点 |
|------|------|--------|
| `shell` | 万能命令行 | cwd=`data/`，用相对路径。黑名单 + 输出截断 4000 字符。**裸 `cat` 大文件会被拦截**并返回 grep/head 模板（error-as-guidance，借鉴 Claude Code Read tool）。读取策略写在 tool description 里，不在 system prompt。 |
| `quant` | 量化信号 | **方案 B**：只接受 `codes`，内部完成 Wind→Kronos 格式适配/时间轴/多次采样/信号推导，LLM 不写预处理代码。双模式见下。 |
| `skill` | 加载某个 skill 正文 | 桥接工具：模型用它按需拉取某个 skill 的完整 SKILL.md。这是渐进式披露的执行点。 |

**Skills（按需加载的知识/能力包，`skills/<名>/SKILL.md`）**：

| skill | 作用 | 关键点 |
|-------|------|--------|
| `wind` | 取金融数据（11 个 action） | **自包含且可直接执行**：`skill(name=wind, action=..., codes=[...])` 一步取数（走结构化 subprocess，不用模型拼 shell）。也可只传 name 读 SKILL.md 文档。知识(SKILL.md)+执行(fetch.py)合一。 |

**wind 的 11 个 action**（mock 数据已配齐，叙事一致：茅台强 / 五粮液稳 / 洋河弱）：
- 行情类：`market_data`(日频) `intraday`(5分钟) `realtime`(盘口快照) `index`(指数) `moneyflow`(主力/北向资金)
- 财务估值类：`fundamentals`(基本面快照) `financials`(分季营收利润趋势) `dividends`(分红送配) `valuation`(PE/PB分位)
- 研究类：`research_reports`(研报摘要) `consensus`(一致预期)
- 落盘位置 + 背后真实 WindPy API（wsd/wss/wsi/wsq）见 `skills/wind/SKILL.md` 的 Action 速查表。
- 加新 action = 在 `fetch.py` 的 `ACTIONS` 表加一行 + frontmatter `actions:` 加名字 + 配 mock 数据。

**tool vs skill 区别**（对齐 Claude Code）：
- **tool** = 可执行函数，schema 常驻 system prompt（始终可见）。
- **skill** = 一份 markdown 指令 + 可选可执行脚本，**渐进式披露**：平时系统 prompt 只有名字+描述（省 token）。
  可执行 skill 支持 `skill(name, action, codes)` 直接跑(声明 `executable:` + `actions:` frontmatter)；
  或 `skill(name)` 读正文。加 skill = 建一个 `SKILL.md`（+可选脚本），自动被发现。
- 经验法则：**加确定性能力 → 写 tool；加「怎么做某事」的知识（可带脚本）→ 写 skill。**

### Skill 广场（启用/停用开关）

网页版「Skill 广场」弹窗以卡片网格列出全部 skill，每张卡有一个**全局启用/停用开关**：
- **停用 = 不注入**：`skills.get_roster()` 只输出 enabled 的 skill；停用的 skill 不进 system prompt 的
  Skills 段（全停用时自动走 `prompts.py` 的无-skills 变体）。dispatch 本身不拦截——开关只控制"对模型可见"。
- **持久化**：状态写 `~/.mano-alto/skills_enabled.json`（`{name: bool}`，缺省视为启用，含 builtin），跨重启保留。
- **生效时机**：system prompt 在 `Conversation.__init__` 固化，故开关**仅对新会话生效**（旧会话沿用创建时的注入）。
- 后端：`registry.set_enabled/is_enabled` + `GET /api/skills`(带 enabled) + `POST /api/skills/toggle`。
  前端：`web-react/src/components/SkillModal.tsx`（卡片+开关）+ `api.ts` 的 `toggleSkill`。改前端后需 `npm run build`。


### wind skill 取数流程（自包含）

```
skill(name=wind)            # 加载 SKILL.md 正文（含 API 参考 + 运行说明）
  ↓ 模型读完，知道该跑 fetch.py
shell: python3 ${SKILL_DIR}/fetch.py --action consensus --codes 002304.SZ
  ↓ 脚本落盘数据，返回文件路径（不返回数据内容）
shell: cat wind/consensus/002304_SZ.json   # 按需读取
```

- `fetch.py` 双模式（env `WIND_MODE`）：`mock`（默认，校验/返回预生成文件路径）/ `real`（Phase 2 接真实 WindPy，分支待补全）。
- `${SKILL_DIR}` 由 skill registry 在加载正文时替换为该 skill 的绝对目录。
- 真实 WindPy API（wsd/wss/wsi/west_ 字段等）记录在 SKILL.md，Phase 2 照此补全 `fetch.py` 的 real 分支。


## quant 双模式（重要）

`config.QUANT_MODE`（环境变量 `QUANT_MODE`）：
- `mock`（默认）：返回固定信号（spec 示例那套），零依赖。**测 agent 编排能力时用**，不被模型推理耗时干扰。
- `kronos`：subprocess 调 venv python 跑 `kronos_runner.py` → 真实 Kronos 推理。

Kronos 链路（全在 quant tool / runner 内部，对 LLM 透明）：
1. 读 `data/wind/market/{code}_daily.csv`（原始 Wind 格式）
2. 适配：`date`→`timestamps`，只留 OHLCV+amount，丢 pe_ttm/pb/turn，按时间升序
3. 时间轴：取最近 ≤512 根历史 + 生成未来 N 个交易日（`bdate_range`）
4. 跑 `KRONOS_RUNS`（默认 3）次采样推理（Kronos 是生成式采样模型，每次结果略不同）
5. 信号推导：用预测累计收益的符号定方向（±1% 阈值），用多次 run 的方向一致性 + 涨跌幅算 confidence
6. 返回 JSON → quant tool 格式化成可读文本

Kronos 权重：本地 `/Users/mlamp/Projects/Kronos/_local_models/{Kronos-Tokenizer-base,Kronos-small}`
（curl 从 hf-mirror 下载的，~110MB；离线可用）。模型源码 `/Users/mlamp/Projects/Kronos`。

## 跑起来

```bash
# 0. 一次性：初始化 mock 数据（120 根日线/票 + 研报 + 一致预期 + memory）
python3 mock/setup_mock.py

# 1. 单次提问（one-shot，默认 mock 模式）
python3 agent.py "帮我准备茅台、五粮液、洋河三只票的晨会要点"

# 2. 多轮 REPL（不带参数 → 交互式，可连续追问）
python3 agent.py

# 3. 网页版（多轮对话 + 流式显示工具步骤）
python3 server.py                       # http://127.0.0.1:8800
QUANT_MODE=kronos PORT=8800 python3 server.py   # 网页版用真实 Kronos

# 4. 真实 Kronos 模式（CLI，需 venv + 本地权重）
QUANT_MODE=kronos python3 agent.py "用量化模型分析茅台五粮液洋河，给交易信号和建议"

# 5. 单独测某个 tool（不走 LLM）
python3 -c "from tools import dispatch; print(dispatch('quant', {'codes':['600519.SH']}))"

# 6. 直接验证 Kronos 链路（绕过 agent）
/Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python scratch/kronos_pipeline_probe.py
```

## 多轮对话 + 网页版（agent.py / server.py / web/）

机制对齐 Claude Code：**一个跨轮次持续增长的扁平 messages 数组，只追加（compaction 除外），
每次模型调用都传完整历史**，所以用户拿到数据后可以接着追问，模型记得上下文。

- `Conversation` 类（agent.py）持有 `self.messages`，跨 `send()` 调用保留。**关键**：无 tool_call 时
  把最终回答也 append 进历史——这是多轮能接上的前提（之前的一次性版本没存，会断）。
- `send(user_input)` 是**生成器**，逐事件 yield：`tool_call` / `tool_result` / `compaction` /
  `final`（带 turns/tool_calls/peak_tokens）/ `error`。CLI、REPL、网页三种前端都消费同一套事件。
- `server.py`：stdlib `ThreadingHTTPServer` + SSE，零外部依赖。内存 `{session_id: Conversation}`，
  每 session 一把锁串行化该会话的多次请求。`POST /api/chat {session_id?, message}` 流式回事件；
  新会话在首个 `session` 事件里返回 session_id。
- `web/index.html`：纯前端（无构建），fetch + ReadableStream 读 SSE，工具步骤可展开看 args/结果，
  最终回答走轻量 markdown 渲染（标题/表格/加粗/代码）。前端保存 session_id 实现多轮。
- 已验证：第二轮用代词追问（"那它的评级…"）时模型 **0 次 tool 调用**，直接用第一轮已取的数据作答。


## Agent Loop 关键实现（agent.py）

- **护栏**：MAX_TURNS=20；连续 3 次相同 tool call 报错；tool 不存在 / JSON 解析失败 → 返回错误不崩溃。
- **token 计数**：优先用网关 `usage.prompt_tokens`（权威），首次请求前用字符估算兜底。
  `current_tokens` 驱动 compaction 触发，`peak_tokens` 仅用于上报。
- **compaction**（规则压缩，不调模型）：超 80% 水位时保留 system + 首条 user + 最近若干轮，中间压成一行摘要。
  **做了消息边界对齐**：避免把 assistant(tool_calls) 和它的 tool 结果切散导致接口 400。
- **assistant 消息**：手动重建 dict（不用 `model_dump()`），避免 None 字段（function_call/audio）触发兼容接口报错。
- **tool_trace**：每次 tool 调用都记录（tool / args / parse_ok / result 预览），供未来 eval 层分析。

## 待办 / 已知简化

- **eval 未实现**。规划分三层（用户已确认方向）：① 单 tool call eval（如 shell 读取准确性 + 上下文长度）；
  ② 全流程 eval（多大约束下能按意图走完，不预设工作流）；③ 上下文/memory eval。
- **memory 未接入 loop**：`data/memory/` 目录和文件已建，但 agent 暂不强制读写（按用户要求先不加）。
- **shell 是否拆分**：暂不拆。按用户原则——**看 eval 结果决定，不主观判定**。tool_trace 已为此埋点。
- **mock 数据**：行情数值为合成（setup_mock.py 里 `_gen_history` 确定性生成 110 根 + 10 根人工尾部）；
  研报/一致预期为人工编写。正式开发需接真实 Wind（WindPy）。
- **shell 沙箱**：仅黑名单 + cwd，未强制 `ALLOWED_DIRS` 白名单（能跑出沙箱）。正式部署需 chroot/namespace。
- **Kronos 路径硬编码**在 config（KRONOS_PYTHON / KRONOS_DIR / 权重目录），换机器需改或用环境变量覆盖。

## 用户偏好（重要约定）

- **代码和注释一律英文**（保持规范）。本 CLAUDE.md 和面向人的文档可中文。
- 工具的"使用策略"放在**各 tool 自己的 description**里，不堆在 system prompt（借鉴 Claude Code：
  短 `summary` 进 roster，详细 `description` 进 schema）。
- 加新能力 = 加新 tool，应该"一瞬间的事"。skill / mcp 也都当 tool 看待。
- 未经明确同意不要 `git commit` / `git push`。
