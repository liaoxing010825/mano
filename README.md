# <img src="docs/mano-alto-logo-gray.svg" width="40" height="40" alt="logo" style="vertical-align: middle; margin-right: 8px;"> mano-alto

一个**文件驱动**的轻量金融研究 Agent，**产品形态是端侧单机**——跑在后摩算力棒上，
本地模型 + 本地数据，**数据不出设备**。用户用自然语言提问（如"准备茅台、五粮液、洋河的晨会要点"），
Agent 自主编排工具——取数到本地文件、按需读取分析、调用量化模型、综合成报告。
支持多轮对话与语音输入，拿到数据后可以继续追问。

> **端侧全链路已跑通**：本地 `qwen3.6-35b-a3b`（后摩 M50）+ 真实行情数据（real WindPy）
> + 本地量化（real Kronos）+ 本地语音（Mano-ASR），效果良好（见 `research/run-on-stick.md`）。
> 仓库里的 **cloud 网关 + mock 数据只是开发脚手架**（无 Wind 终端 / 无 torch 时快速跑通编排），
> 用 `--backend stick` / `WIND_MODE=real` / `QUANT_MODE=kronos` 切到端侧 real。

---

## 核心设计

- **文件驱动，不是上下文驱动**：数据落盘到 `data/`，模型用 shell 按需读取片段，
  不把大数据塞进上下文。3 只票全套数据进上下文也只占 ~2–6K tokens。
- **Agent 自主编排**：不预设工作流，模型根据任务和可用工具自己决定调用顺序。
- **延展性优先**：加工具 = 写一个带 `@register_tool` 的文件；加技能 = 建一个 `SKILL.md`（可附脚本）。
  Agent 主循环零改动，上传的技能自动被发现。
- **数据正确性靠工程保证**：量化只对"已取数的文件路径"运行；wind 取数必须用"名称+代码"配对并经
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

# 3c. 网页版（多轮对话 + 流式工具步骤 + 会话持久化 + 语音输入 + Skill 广场）
python3 server.py            # 打开 http://127.0.0.1:8800
```

> **网页前端是 React（Vite + Tailwind）**，源码在 `web-react/`，构建产物在 `web/dist/`（不入库）。
> 改前端后需 `cd web-react && npm install && npm run build`。`server.py` 直接 serve `web/dist`。

默认走 mock 量化信号。要用**真实 Kronos 量化模型**：

```bash
QUANT_MODE=kronos python3 agent.py "用量化模型分析茅台，给交易信号"
QUANT_MODE=kronos python3 server.py
```

> Kronos 需要一个装了 torch 的独立 venv（Agent 主进程不依赖 torch，通过子进程调用，
> 见 `CLAUDE.md` 的环境说明）。不配置也能用 mock 模式跑通全流程。

### 语音输入（ASR）

网页版支持录音转文字,模型为 **Mano-ASR-0.8B**(= 通义 Fun-ASR-Nano,SenseVoice encoder + Qwen3-0.6B
LLM-decoder 混合架构),跑在独立 torch venv 里(主进程无 torch)。

**按需生命周期**(不常驻内存):语音是低频功能,daemon 不开机预加载——

- **不用时**:daemon 不存在,占用 **0G**。
- **点麦克风按钮**:前端 `prewarm` 触发 server 后台 spawn daemon(冷启加载 ~20s),与授权+录音并行,
  讲完通常已就绪,只感知推理几秒。
- **空闲 5 分钟**:daemon 自动退出,回到 0G(`ASR_IDLE_TIMEOUT`)。
- 录音上限 **30s**(前端),避免超长音频顶高内存峰值。

server 转发录音到 daemon(`POST /api/voice/transcribe`)。daemon 用 **bf16** 推理(稳态 ~3G,
质量与 fp32 无差;见 `research/2026-06-09-asr-memory-audit.md`)。

```bash
# 默认 server 会按需自动拉起 daemon,无需手动。调试可手动启动:
ASR_AUTOSTART=0 python3 server.py    # 关闭自动 spawn,回到手动模式
/Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python asr/asr_daemon.py  # 手动起 daemon
```

> **热词**:金融术语表在用户可编辑的 `asr/hotwords.txt`(每行一个词),股票名自动取自
> `securities.csv`;注入逻辑在 `asr/hotwords.py`。但 torch 路径官方暂不支持,
> 当前为 best-effort;冷门正字(如"莎普爱思")建议靠 securities.csv 闭集后处理纠错。
> 详见 `research/2026-06-09-asr-hotword-and-cross-model.md`。


### 端侧 / 云端切换

产品形态走**端侧**（`--backend stick`）；云端是开发脚手架，便于无算力棒时迭代：

```bash
python3 agent.py --backend stick "茅台最新行情"   # 端侧（后摩 M50，本地 qwen3.6-35b-a3b）= 产品形态
python3 server.py --backend stick                # 网页版走端侧
python3 agent.py "茅台最新行情"                    # cloud（网关 qwen3.6-flash）= 开发脚手架
```

- `stick`：端侧 daemon `http://127.0.0.1:8000`，本地 `qwen3.6-35b-a3b` —— **产品形态**
- `cloud`：云端网关 `qwen3.6-flash` —— 仅开发用（当前 CLI 默认值，便于快速迭代）

两个后端都走 OpenAI 兼容接口 + 原生 tool calling，只换端点和模型名。
（也可用环境变量 `AGENT_BACKEND=stick`，或 `AGENT_BASE_URL`/`AGENT_MODEL` 精细覆盖。）
端侧完整部署见 `research/run-on-stick.md`。

---

## 能问什么

得益于 wind 技能的 12 个 action（覆盖行情/财务/研究三类数据），可提问范围覆盖研究员日常：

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
用户提问（文字 / 语音）
  │
  ▼
Agent Loop (agent.py) ── while-true：调模型 → 有 tool_call 就执行 → 无则输出
  │                       护栏：最大轮次 / 上下文压缩 / 重复调用检测 / 容错
  ├─ tools/  可执行函数（@register_tool 注册，schema 常驻系统提示）
  │    ├─ shell   读文件 / 跑 python / 处理数据（带沙箱 + 大文件 cat 拦截）
  │    └─ skill   加载某技能的 SKILL.md 正文（然后照其中命令用 shell 跑脚本）
  └─ skills/ 按需加载的能力包（渐进式披露：平时只露名字+描述）
       ├─ wind     取金融数据：SKILL.md + scripts/fetch.py（12 个 action）
       └─ kronos   量化信号：SKILL.md + scripts/（check / normalize / predict）
  │
  ▼
data/  Agent 工作区（运行时生成，不入库）
   wind/{market,intraday,realtime,index,moneyflow,financials,
         dividends,valuation,reports,consensus}  + securities.csv（名↔码主表）
   processed/ kronos 标准格式 CSV       output/  报告产物
   sessions/  会话持久化（网页版）       memory/  preferences/history/watchlist（暂未接入 loop）
```

### 工具 vs 技能

- **工具（tool）**：可执行函数，schema 常驻系统提示，始终可见。当前只有 `shell` 和 `skill` 两个。
- **技能（skill）**：一份 Markdown 指令（可附带脚本），**渐进式披露**——
  平时系统提示里只有名字+一行描述（省 token），正文按需触发。如 `wind`、`kronos`。
- `skill` 工具对齐 **Claude Code 的 Skill 工具**：`skill(name)` 把该技能的 SKILL.md 正文注入对话，
  模型读完**自己用 `shell` 跑技能里的脚本**（命令写在 SKILL.md 中，约定 `uv run ${SKILL_DIR}/scripts/...`）。
  没有 action/params RPC——这与模型训练先验一致，避免调用出错。加新技能（含网页上传）零改 `skill` 工具。
- 经验法则：**加确定性能力 → 写工具；加"怎么做某事"的知识（可带脚本）→ 写技能。**

### Skill 广场（启用/停用）

网页版「Skill 广场」以卡片网格列出全部技能，每张卡有全局开关。**停用 = 不注入系统提示**
（状态写 `~/.mano-alto/skills_enabled.json`，跨重启保留）。开关仅对**新会话**生效。
也可上传自定义技能（单个 `SKILL.md` 或打包 `.zip`）。

### wind 取数与代码安全

取数走结构化调用，并对股票代码做**强制校验**（大模型对冷门股代码常记错）：

- 不确定代码 → 先 `resolve` 查：`uv run ${SKILL_DIR}/scripts/fetch.py resolve --query 茅台` → 返回 `贵州茅台 / 600519.SH`
- 取数 → 传"名称+代码"配对，**两者在证券主表里匹配上才取数**；不匹配则拒绝并回显正确代码，
  让模型自纠正。**错误代码绝不会被用来取数。**
- mock/real 双模式由 `WIND_MODE` 控制（默认 mock；real 接真实 WindPy）。

### kronos：与 wind 解耦的量化技能

kronos 接**通用 OHLCV 标准格式**（`timestamps,open,high,low,close,volume[,amount]`），不绑 wind：

- `check` 校验某 CSV 是否合格 · `normalize` 任意 OHLCV → 标准格式（落盘 `data/processed/`）· `predict` 出信号
- 典型链路：`wind.market_data → kronos.normalize → kronos.predict`；或用户自带标准 CSV 直接 `check → predict`
- mock/kronos 双模式由 `QUANT_MODE` 控制（默认 mock 合成信号；kronos 走 venv 真实推理）

---

## 文件说明

| 路径 | 作用 |
|------|------|
| `agent.py` | Agent 主循环 + 多轮会话（Conversation 类）；命令行入口 / REPL |
| `server.py` | 网页后端：标准库 HTTP + SSE 流式，按 session 持久化；转发语音到 ASR daemon |
| `store.py` | 会话落盘（`data/sessions/{id}.json`），支持重启恢复 |
| `config.py` | 配置：模型/网关、护栏阈值、Kronos / ASR 参数 |
| `prompts.py` | 系统提示模板（工具/技能清单从注册表注入） |
| `tools/` | 工具注册表 + `shell_tool.py` / `skill_tool.py`（仅两个工具） |
| `skills/wind/` | wind 技能：`SKILL.md`（WindPy 知识）+ `scripts/`（fetch.py + bootstrap） |
| `skills/kronos/` | kronos 技能：`SKILL.md` + `scripts/`（check/normalize/predict + venv runner） |
| `asr/asr_daemon.py` | 语音转文字 daemon（torch venv 常驻，主进程通过 HTTP 转发） |
| `web-react/` | React 前端源码（Vite + Tailwind），构建到 `web/dist/` |
| `mock/` | mock 数据生成（`setup_mock.py` 调 `setup_extra.py`），可重复生成 |
| `research/` | 跨机器研究/实验归档（见 `research/README.md`） |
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
| `WIND_MODE` | `mock` | `mock` 预生成数据 / `real` 真实 WindPy |
| `ASR_DAEMON_URL` | `http://127.0.0.1:8799` | 语音转文字 daemon 端点 |
| `PORT` | `8800` | 网页端口 |

护栏（`config.py`）：最大 20 轮 tool call、上下文上限 30000 tokens、80% 水位触发压缩。

---

## 现状与待办

**已实现**：agent loop、文件驱动、shell/skill 工具、wind 技能（12 action + 代码校验 + resolve + real 模式）、
kronos 量化技能（与 wind 解耦，check/normalize/predict + 真实推理）、多轮对话、React 网页版、
会话持久化、语音输入、Skill 广场（启用/停用 + 上传）。

**待补**（详见 `CLAUDE.md` 与 `research/OPEN_QUESTIONS.md`）：
- 评估脚本（test cases + baseline 指标），用于量化 35B 的工具调用能力
- 长期记忆接入 loop（`data/memory/` 已就绪，尚未在系统提示中启用）
- ASR 内存优化（见 `research/2026-06-09-asr-memory-audit.md`）与端侧部署方案

---

## 端侧部署（产品形态）

端侧全链路已跑通（见 `research/run-on-stick.md` 的实测）。从开发脚手架切到端侧 real：

1. `--backend stick`（或 `AGENT_BACKEND=stick`）切到端侧 daemon `http://localhost:8000`，本地 `qwen3.6-35b-a3b`
2. `WIND_MODE=real` 接真实 WindPy（`w.wsd/wss/wsi/wsq`）；`QUANT_MODE=kronos` 走本地真实量化
3. 语音用 Mano-ASR daemon（按需拉起，见上文「语音输入」）
4. daemon 不支持原生 tool calling 时切 `TOOL_CALL_MODE`（schema 注入提示 + 正则解析）；当前实测支持原生

上层 agent loop 无需改动 —— cloud/mock 与端侧 real 共用同一套代码，只换后端与数据源开关。
