# mano-alto

一个**文件驱动**的轻量金融研究 Agent。用户用自然语言提问（如"准备茅台、五粮液、洋河的晨会要点"），
Agent 自主编排工具——把数据下载到本地文件、按需读取分析、调用量化模型、综合成报告。
支持多轮对话，拿到数据后可以继续追问。

> **当前阶段**：Phase 1 云端验证。用网关上的 `qwen3.6-flash`（与端侧同架构）跑通 agent loop，
> 验证可行性。Phase 2 迁移到端侧只需改 `BASE_URL` 一行。

---

## 核心设计

- **文件驱动，不是上下文驱动**：Wind 数据落盘到 `data/`，模型用 shell 按需读取片段，
  不把大数据塞进上下文。3 只票全套数据进上下文也只占 ~2–6K tokens。
- **Agent 自主编排**：不预设工作流，模型根据任务和可用工具自己决定调用顺序。
- **延展性优先**：加工具 = 写一个带 `@register_tool` 的文件；加技能 = 建一个 `SKILL.md`。
  Agent 主循环零改动。
- **数据正确性靠工程保证**：量化只对"已取数的文件路径"运行；取数必须用"名称+代码"配对并经
  证券主表校验，杜绝模型记错股票代码。

---

## 快速开始

```bash
# 1. 依赖（主进程只需 openai）
pip install openai

# 2. 初始化 mock 数据（生成 data/ 下的行情/研报/一致预期/财务/估值等）
python3 mock/setup_mock.py

# 3a. 命令行单次提问
python3 agent.py "帮我准备茅台、五粮液、洋河三只票的晨会要点"

# 3b. 命令行多轮 REPL（可连续追问）
python3 agent.py

# 3c. 网页版（多轮对话 + 流式显示工具步骤 + 会话持久化）
python3 server.py            # 打开 http://127.0.0.1:8800
```

默认走 mock 量化信号。要用**真实 Kronos 量化模型**：

```bash
QUANT_MODE=kronos python3 agent.py "用量化模型分析茅台，给交易信号"
QUANT_MODE=kronos python3 server.py
```

> Kronos 需要一个装了 torch 的独立 venv（Agent 主进程不依赖 torch，通过子进程调用，
> 见 `CLAUDE.md` 的环境说明）。不配置也能用 mock 模式跑通全流程。

### 云端 / 端侧切换

用 `--backend` 选择模型后端，**默认云端**：

```bash
python3 agent.py "茅台最新行情"               # 默认 cloud（网关 qwen3.6-flash）
python3 agent.py --backend stick "茅台最新行情" # 端侧（后摩 M50，本地 qwen3.6-35b-a3b）
python3 server.py --backend stick             # 网页版走端侧
```

- `cloud`：云端网关 `qwen3.6-flash`（Phase 1，默认）
- `stick`：端侧 daemon `http://127.0.0.1:8000`，本地 `qwen3.6-35b-a3b`（Phase 2）

两个后端都走 OpenAI 兼容接口 + 原生 tool calling，只换端点和模型名。端侧部署细节见 `run-on-stick.md`。
（也可用环境变量 `AGENT_BACKEND=stick`，或 `AGENT_BASE_URL`/`AGENT_MODEL` 精细覆盖。）

---

## 能问什么

得益于 wind 技能的 11 类数据，可提问范围覆盖研究员日常：

| 类别 | 示例问题 |
|------|---------|
| 行情 | "茅台最近一周走势？""今天盘中振幅大吗？""北向资金在买还是卖？" |
| 估值 | "洋河现在贵不贵？PE 历史分位多少？" |
| 财务 | "洋河最近几个季度营收利润趋势？""谁分红最慷慨？" |
| 研究 | "茅台研报怎么看？各家评级一致吗？""洋河一致预期 EPS 在上调还是下修？" |
| 量化 | "用量化模型给茅台一个交易信号" |
| 综合 | "帮我准备三只白酒票的晨会要点" |

多轮示例（拿到数据后继续追问，Agent 记得上下文）：

```
你：取一下洋河的一致预期，目标价和评级分布？
你：那它的 EPS 最近是上调还是下修？        ← 用代词"它"，无需重新取数
你：跟五粮液比呢，哪个盈利预期更稳？        ← 自动补取五粮液数据再对比
```

---

## 架构

```
用户提问
  │
  ▼
Agent Loop (agent.py) ── while-true：调模型 → 有 tool_call 就执行 → 无则输出
  │                       护栏：最大轮次 / 上下文压缩 / 重复调用检测 / 容错
  ├─ tools/  可执行函数（@register_tool 注册）
  │    ├─ shell   读文件 / 跑 python / 处理数据（带沙箱 + 大文件 cat 拦截）
  │    ├─ quant   量化信号：mock 或真实 Kronos（子进程隔离 torch）
  │    └─ skill   桥接：按需加载/执行某个技能
  └─ skills/ 按需加载的能力包（渐进式披露：平时只露名字+描述）
       └─ wind   取金融数据：SKILL.md（知识）+ fetch.py（可执行，11 个 action）
  │
  ▼
data/  Agent 工作区（运行时生成，不入库）
   wind/{market,intraday,realtime,index,moneyflow,financials,
         dividends,valuation,reports,consensus}  + securities.csv（名↔码主表）
   output/   报告产物
   sessions/ 会话持久化（网页版）
```

### 工具 vs 技能

- **工具（tool）**：可执行函数，schema 常驻系统提示，始终可见。如 `shell`/`quant`。
- **技能（skill）**：一份 Markdown 指令（可附带可执行脚本），**渐进式披露**——
  平时系统提示里只有名字+一行描述（省 token），正文/执行按需触发。如 `wind`。
- 经验法则：**加确定性能力 → 写工具；加"怎么做某事"的知识（可带脚本）→ 写技能。**

### wind 技能的取数与代码安全

取数走结构化调用，并对股票代码做**强制校验**（大模型对冷门股代码常记错）：

- 不确定代码 → 先 `resolve` 查：`skill(wind, action=resolve, query="茅台")` → 返回 `贵州茅台 / 600519.SH`
- 取数 → 传"名称+代码"配对，**两者在证券主表里匹配上才取数**；不匹配则拒绝并回显正确代码，
  让模型自纠正。**错误代码绝不会被用来取数。**

---

## 文件说明

| 路径 | 作用 |
|------|------|
| `agent.py` | Agent 主循环 + 多轮会话（Conversation 类）；命令行入口 / REPL |
| `server.py` | 网页后端：标准库 HTTP + SSE 流式，按 session 持久化 |
| `web/index.html` | 聊天界面：流式工具步骤、Markdown 渲染、会话侧栏、URL 带 sid |
| `store.py` | 会话落盘（`data/sessions/{id}.json`），支持重启恢复 |
| `config.py` | 配置：模型/网关、护栏阈值、Kronos 参数 |
| `prompts.py` | 系统提示模板（工具/技能清单从注册表注入） |
| `tools/` | 工具注册表 + shell / quant / skill 三个工具 + Kronos 推理脚本 |
| `skills/wind/` | wind 技能：`SKILL.md`（WindPy API 知识）+ `fetch.py`（取数脚本） |
| `mock/` | mock 数据生成（`setup_mock.py` 调 `setup_extra.py`），可重复生成 |
| `CLAUDE.md` | 给 AI/维护者的详细技术上下文 |

---

## 配置

通过环境变量覆盖（默认值见 `config.py`）：

| 变量 | 默认 | 说明 |
|------|------|------|
| `AGENT_MODEL` | `qwen3.6-flash` | 模型 |
| `AGENT_BASE_URL` | 网关地址 | OpenAI 兼容接口 |
| `ANTHROPIC_API_KEY` | — | 网关鉴权 key（也兼容 `DASHSCOPE_API_KEY`/`OPENAI_API_KEY`） |
| `QUANT_MODE` | `mock` | `mock` 固定信号 / `kronos` 真实模型 |
| `PORT` | `8800` | 网页端口 |

护栏（`config.py`）：最大 20 轮 tool call、上下文上限 30000 tokens、80% 水位触发压缩。

---

## 现状与待办

**已实现**：agent loop、文件驱动、shell/quant/skill 工具、wind 技能（11 action + 代码校验 + resolve）、
真实 Kronos 量化、多轮对话、网页版、会话持久化。

**待补**（详见 `CLAUDE.md`）：
- 评估脚本（test cases + baseline 指标），用于量化 35B 的工具调用能力
- 长期记忆接入 loop（`data/memory/` 已就绪，尚未在系统提示中启用）
- Phase 2 端侧迁移开关（`TOOL_CALL_MODE` 已预留）

---

## Phase 2 迁移

迁移到端侧（后摩算力棒，本地 OpenAI 兼容 daemon）：

1. 改 `AGENT_BASE_URL` 指向 `http://localhost:8000/v1`
2. 若 daemon 不支持原生 tool calling，切换 `TOOL_CALL_MODE`（schema 注入提示 + 正则解析）
3. wind 技能的 `fetch.py` 从 mock 切换到真实 WindPy（`w.wsd/wss/wsi/wsq`）

上层 agent loop 无需改动。
