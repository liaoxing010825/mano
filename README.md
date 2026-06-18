# <img src="docs/mano-alto-logo-gray.svg" width="40" height="40" alt="logo" style="vertical-align: middle; margin-right: 8px;"> mano-alto

一个**文件驱动**的轻量**端侧私人助手**——产品形态是跑在后摩算力棒上的单机 Agent，
本地模型 + 本地数据，**数据全程不出设备**。用户用自然语言下达任务（"整理今天的待办按优先级排"、
"把这段会议纪要总结成要点和行动项"、"找到那个加密 zip 解压后给里面的合同打标"、
"准备茅台五粮液洋河的晨会要点"），Agent 自主编排工具——找文件、读写文档、跑量化、看图片、
落盘产物、综合成报告。支持多轮对话与语音输入，拿到结果后可以继续追问。

> **端侧全链路已跑通**：本地 `qwen3.6-35b-a3b`（后摩 M50）+ 真实行情数据（real WindPy）
> + 本地量化（real Kronos）+ 本地语音（Mano-ASR），效果良好（见 `research/run-on-stick.md`）。
> 仓库里的 **cloud 网关 + mock 数据只是开发脚手架**（无 Wind 终端 / 无 torch 时快速跑通编排），
> 用 `--backend stick` / `WIND_MODE=real` / `QUANT_MODE=kronos` 切到端侧 real。

> 起点是金融研究场景（wind + kronos 技能），现已长成**通用端侧助手**：文档处理（Word/Excel/PPT/PDF）、
> 全盘文件检索、看图 OCR、批量打标等技能都套同一个壳，金融只是其中一类能力。

---

## 核心设计

- **文件驱动，不是上下文驱动**：数据落盘到工作区，模型用 `shell` 按需读取片段，不把大数据塞进上下文。
- **Agent 自主编排**：不预设工作流，模型根据任务和可用工具自己决定调用顺序。
- **延展性优先**：加工具 = 写一个带 `@register_tool` 的文件；加技能 = 建一个 `SKILL.md`（可附脚本）。
  Agent 主循环零改动，上传的技能自动被发现。
- **权限按操作分级**：**读 = 全局**（端侧单机读自己的文件天经地义）、**写 = 默认工作区**、**删 = 黑名单**。
- **数据正确性靠工程保证**：量化只对"已取数的文件路径"运行；wind 取数必须用"名称+代码"配对并经
  证券主表校验，杜绝模型记错股票代码。

---

## 快速开始

```bash
# 1. 依赖（主进程只需 openai）
pip install openai

# 2. 初始化 mock 金融数据（行情/研报/一致预期/财务/估值等，落到工作区）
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
> 同一 WiFi 下别的设备访问：`HOST=0.0.0.0 python3 server.py`（默认只绑 `127.0.0.1`）。

默认走 mock 量化信号。要用**真实 Kronos 量化模型**：

```bash
QUANT_MODE=kronos python3 agent.py "用量化模型分析茅台，给交易信号"
QUANT_MODE=kronos python3 server.py
```

> Kronos 需要一个装了 torch 的独立 venv（Agent 主进程不依赖 torch，通过子进程调用，
> 见 `CLAUDE.md` 的环境说明）。不配置也能用 mock 模式跑通全流程。

### 工作区与运行时目录

Agent 的"家"在 `~/.mano-alto/`（**不在 git 仓库里**，env `MANO_ALTO_WORKSPACE` 可覆盖工作区位置）：

```
~/.mano-alto/
├── workspace/   Agent 工作区：草稿/产物的 home（shell 的 cwd，相对路径落这里）
│   wind/ processed/ output/ uploads/ ...（运行时生成）
├── sessions/    会话持久化：<id>.json（渲染用）+ <id>.events.jsonl（追加式事件日志）
├── skills/      用户安装/上传的技能（与仓库内置技能合并可见）
├── memory/      长期记忆（用户画像问答；preferences/history/watchlist）
└── shims/       端侧 PATH 垫片
```

**路径心智**：shell 启动即在工作区。自己的产物用**相对路径**（`output/report.md` → 落工作区）；
读/操作用户已有文件用**绝对路径**（`/Users/.../x.pdf`，可读本机任意位置）。系统提示里会注入工作区
绝对路径，模型无需猜测。

### 语音输入（ASR）

网页版支持录音转文字，模型为 **Mano-ASR-0.8B**（= 通义 Fun-ASR-Nano，SenseVoice encoder + Qwen3-0.6B
LLM-decoder 混合架构），跑在独立 torch venv 里（主进程无 torch）。

**按需生命周期**（不常驻内存）：语音是低频功能，daemon 不开机预加载——

- **不用时**：daemon 不存在，占用 **0G**。
- **点麦克风按钮**：前端 `prewarm` 触发 server 后台 spawn daemon（冷启加载 ~20s），与授权+录音并行，
  讲完通常已就绪，只感知推理几秒。
- **空闲 5 分钟**：daemon 自动退出，回到 0G（`ASR_IDLE_TIMEOUT`）。
- 录音上限 **30s**（前端），避免超长音频顶高内存峰值。

server 转发录音到 daemon（`POST /api/voice/transcribe`）。daemon 用 **bf16** 推理（稳态 ~3G，
质量与 fp32 无差；见 `research/2026-06-09-asr-memory-audit.md`）。

```bash
# 默认 server 会按需自动拉起 daemon，无需手动。调试可手动启动：
ASR_AUTOSTART=0 python3 server.py    # 关闭自动 spawn，回到手动模式
/Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python asr/asr_daemon.py  # 手动起 daemon
```

> **热词**：金融术语表在用户可编辑的 `asr/hotwords.txt`，股票名自动取自 `securities.csv`；
> 注入逻辑在 `asr/hotwords.py`。torch 路径官方暂不支持，当前为 best-effort；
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

## 能做什么

通用助手 + 金融研究，覆盖端侧日常：

| 类别 | 示例任务 |
|------|---------|
| 效率 | "整理今天的待办，按优先级排""把这段会议纪要总结成要点和行动项" |
| 找文件 | "我有个加密 zip 忘了放哪""哪份文档里写了 X 密码"（file-search 全盘检索，含 PDF/Word 正文） |
| 文档 | "把这些数据生成一份 Word 报告""读一下这个 Excel 第二个 sheet""做一页 PPT" |
| 看图 | "看看这张截图/身份证/发票里写了什么"（view_image OCR + 视觉理解） |
| 批量 | "给这 200 份合同逐份打标、做尽调初筛"（用户上传的「合同打标」技能） |
| 行情/估值 | "茅台最近一周走势？""洋河 PE 历史分位多少？""北向资金在买还是卖？" |
| 财务/研究 | "洋河最近几季营收利润趋势？""各家研报评级一致吗？" |
| 量化 | "用量化模型给茅台一个交易信号" |

多轮示例（拿到数据后继续追问，Agent 记得上下文）：

```
你：取一下洋河的一致预期，目标价和评级分布？
你：那它的 EPS 最近是上调还是下修？        ← 用代词"它"，无需重新取数
你：跟五粮液比呢，哪个盈利预期更稳？        ← 自动补取五粮液数据再对比
```

---

## 架构

```
用户提问（文字 / 语音 / 图片）
  │
  ▼
Agent Loop (agent.py) ── while-true：调模型 → 有 tool_call 就执行 → 无则输出
  │   护栏：最大轮次 / 重复调用检测 / 容错 / 上下文管理（micro-compaction → 兜底 compaction）
  ├─ tools/  可执行函数（@register_tool 注册，schema 常驻系统提示）
  │    ├─ shell        读文件 / 跑 python / 处理数据（黑名单 + 输出截断 + 大文件 cat 拦截 + 流式输出）
  │    ├─ skill        加载某技能的 SKILL.md 正文（然后照其中命令用 shell 跑脚本）
  │    └─ view_image   把本地图片送入模型视野（OCR / 视觉理解；按内容嗅探类型，无后缀也能读）
  └─ skills/ 按需加载的能力包（渐进式披露：平时只露名字+描述）
       金融：wind（取数）· kronos（量化信号）
       文档：word-docx · excel-xlsx · powerpoint-pptx · pdf
       通用：file-search（全盘检索）· screen-capture（截屏看屏）
       + 用户上传的技能（如「合同打标」）
  │
  ▼
~/.mano-alto/workspace/  Agent 工作区（运行时生成，不入库；读全局 / 写工作区）
```

### 工具 vs 技能

- **工具（tool）**：可执行函数，schema 常驻系统提示，始终可见。当前 3 个：`shell` / `skill` / `view_image`。
- **技能（skill）**：一份 Markdown 指令（可附带脚本），**渐进式披露**——
  平时系统提示里只有名字+一行描述（省 token），正文按需触发。
- `skill` 工具对齐 **Claude Code 的 Skill 工具**：`skill(name)` 把该技能的 SKILL.md 正文注入对话，
  模型读完**自己用 `shell` 跑技能里的脚本**（命令写在 SKILL.md 中，约定 `uv run ${SKILL_DIR}/scripts/...`，
  uv 按 PEP723 自动装依赖）。没有 action/params RPC——这与模型训练先验一致，避免调用出错。
  加新技能（含网页上传）零改 `skill` 工具。
- 经验法则：**加确定性能力 → 写工具；加"怎么做某事"的知识（可带脚本）→ 写技能。**

### 内置技能一览

| 技能 | 标签 | 作用 |
|------|------|------|
| `wind` | 金融 | 取中国市场金融数据（行情/盘中/估值/财务/研报/一致预期，12 个 action） |
| `kronos` | 金融 | 对标准 OHLCV 跑 Kronos 量化模型，出多空信号（check/normalize/predict） |
| `file-search` | 工具 | 全盘按名称/内容/类型/时间定位文件（mac mdfind / Win Everything），含 PDF/Word 正文 |
| `screen-capture` | 视觉 | 没有文件/API 的东西：打开它、截屏、再 view_image 看 |
| `word-docx` | 报告 | 读 / 建 / 改 Word `.docx`（文本/标题/列表/表格） |
| `excel-xlsx` | 报告 | 读 / 建 / 转 Excel `.xlsx` 与 CSV |
| `powerpoint-pptx` | 报告 | 读 / 建 PowerPoint `.pptx` |
| `pdf` | 文档 | 抽取 PDF 文本/表格、合并/拆分 |

用户可在网页「Skill 广场」上传自定义技能（单个 `SKILL.md` 或打包 `.zip`），装到 `~/.mano-alto/skills/`。

### 网页执行模型（后台执行 + 事件日志轮询）

网页一轮对话的执行**与 HTTP 连接解耦**，对齐 Claude Code 的 transcript 模型：

- `POST /api/chat` 在**后台线程**跑这一轮（`_run_turn`）并**立即返回**，不占着连接。
- 这一轮把事件**追加写**到 `sessions/<id>.events.jsonl`（tool_call / tool_result / final / ...）。
- 前端轮询 `GET /api/session/events?session=&offset=`（按字节 offset 增量读），实时渲染工具步骤。
- 好处：**刷新/断网/重连都不丢**这一轮（后台还在跑，重连接着读日志）；**live == reload** 同一套渲染逻辑。
- `POST /api/session/stop` 中止当前轮（树杀进程）。`_START_LOCK` 保证并发 POST 不会在同一会话起两轮。

### 上下文管理（micro-compaction）

逼近上下文上限时，**先 micro-compaction**（对齐 Claude Code 的 microCompact，纯规则、不调模型）：
**只清旧的工具结果**（换成占位符，数据仍在磁盘可 shell 重读），**对话消息和 tool-call 命令逐字保留**，
最近若干个工具结果保留原文。仅当清完仍超阈值，才降级到兜底 `compaction`（中段压成摘要）。
这避免了"压缩后忘记任务/文件路径/密码"的失忆问题。详见
`research/2026-06-17-compaction-amnesia-micro-compact.md`。

### wind 取数与代码安全

取数走结构化调用，并对股票代码做**强制校验**（大模型对冷门股代码常记错）：

- 不确定代码 → 先 `resolve` 查：`uv run ${SKILL_DIR}/scripts/fetch.py resolve --query 茅台` → 返回 `贵州茅台 / 600519.SH`
- 取数 → 传"名称+代码"配对，**两者在证券主表里匹配上才取数**；不匹配则拒绝并回显正确代码，
  让模型自纠正。**错误代码绝不会被用来取数。**
- mock/real 双模式由 `WIND_MODE` 控制（默认 mock；real 接真实 WindPy）。

### kronos：与 wind 解耦的量化技能

kronos 接**通用 OHLCV 标准格式**（`timestamps,open,high,low,close,volume[,amount]`），不绑 wind：

- `check` 校验某 CSV 是否合格 · `normalize` 任意 OHLCV → 标准格式 · `predict` 出信号
- 典型链路：`wind.market_data → kronos.normalize → kronos.predict`；或用户自带标准 CSV 直接 `check → predict`
- mock/kronos 双模式由 `QUANT_MODE` 控制（默认 mock 合成信号；kronos 走 venv 真实推理）

---

## 文件说明

| 路径 | 作用 |
|------|------|
| `agent.py` | Agent 主循环 + 多轮会话（Conversation 类）；命令行入口 / REPL；micro-compaction |
| `server.py` | 网页后端：标准库 HTTP，后台执行 + 事件日志轮询；转发语音到 ASR daemon |
| `eventlog.py` | 追加式事件日志（`sessions/<id>.events.jsonl`），按 offset 增量读，刷新不丢 |
| `store.py` | 会话落盘（`sessions/<id>.json`），支持重启恢复 |
| `memory.py` | 长期记忆（用户画像问答）读写 |
| `config.py` | 配置：模型/网关、工作区路径、护栏阈值、Kronos / ASR 参数 |
| `prompts.py` | 系统提示模板（工具/技能清单从注册表注入，注入工作区绝对路径与平台信息） |
| `images.py` | 图片处理：按内容嗅探类型、转 data-URL、压缩时剥离 base64 |
| `tools/` | 工具注册表 + `shell_tool.py` / `skill_tool.py` / `view_image.py`（3 个工具） |
| `skills/` | 内置技能（wind/kronos/file-search/screen-capture/word-docx/excel-xlsx/powerpoint-pptx/pdf） |
| `asr/asr_daemon.py` | 语音转文字 daemon（torch venv 常驻，主进程通过 HTTP 转发） |
| `web-react/` | React 前端源码（Vite + Tailwind），构建到 `web/dist/` |
| `mock/` | mock 数据生成（金融 `setup_mock.py`；合同 demo `setup_legal*.py`；用户技能备份 `user_skills/`） |
| `benchmark/` | 评测：`shell/`（shell 工具能力，~100 case）+ `end2end/`（反幻觉，mock 为 oracle） |
| `research/` | 跨机器研究/实验归档（见 `research/README.md`） |
| `CLAUDE.md` | 给 AI/维护者的详细技术上下文 |

---

## 配置

通过环境变量覆盖（默认值见 `config.py`）：

| 变量 | 默认 | 说明 |
|------|------|------|
| `AGENT_BACKEND` | `cloud` | `stick` 端侧 / `cloud` 云端脚手架（也可 `--backend`） |
| `AGENT_MODEL` | `qwen3.6-flash` | 模型（精细覆盖） |
| `AGENT_BASE_URL` | 网关地址 | OpenAI 兼容接口（精细覆盖） |
| `ANTHROPIC_API_KEY` | — | 网关鉴权 key（也兼容 `DASHSCOPE_API_KEY`/`OPENAI_API_KEY`） |
| `QUANT_MODE` | `mock` | `mock` 固定信号 / `kronos` 真实模型 |
| `WIND_MODE` | `mock` | `mock` 预生成数据 / `real` 真实 WindPy |
| `MANO_ALTO_WORKSPACE` | `~/.mano-alto/workspace` | Agent 工作区位置 |
| `ASR_DAEMON_URL` | `http://127.0.0.1:8799` | 语音转文字 daemon 端点 |
| `HOST` | `127.0.0.1` | 网页绑定地址（`0.0.0.0` = 同 WiFi 可访问） |
| `PORT` | `8800` | 网页端口 |

护栏（`config.py`）：最大 20 轮 tool call、上下文上限 30000 tokens、80% 水位触发压缩
（先 micro-compaction，再兜底 compaction）。

---

## 现状与待办

**已实现**：agent loop、文件驱动、`shell`/`skill`/`view_image` 工具、8 个内置技能
（wind + kronos 金融，word/excel/pptx/pdf 文档，file-search/screen-capture 通用）、用户技能上传、
多轮对话、React 网页版（后台执行 + 事件日志轮询，刷新不丢 + 可中止）、会话持久化、语音输入、
Skill 广场（启用/停用 + 上传）、micro-compaction、长期记忆（用户画像）、shell 与 end2end 两套 benchmark。

**待补**（详见 `CLAUDE.md` 与 `research/OPEN_QUESTIONS.md`）：
- benchmark 持续完善（shell 工具能力的边界 case；端侧量化 vs 原始模型的精度验证）
- 长期记忆更深地接入 loop（目前为用户画像，尚未做检索式记忆）
- shell 沙箱加固（当前仅黑名单 + cwd，未强制白名单）
- ASR 内存优化与端侧部署细化（见 `research/2026-06-09-asr-memory-audit.md`）

---

## 端侧部署（产品形态）

端侧全链路已跑通（见 `research/run-on-stick.md` 的实测）。从开发脚手架切到端侧 real：

1. `--backend stick`（或 `AGENT_BACKEND=stick`）切到端侧 daemon `http://localhost:8000`，本地 `qwen3.6-35b-a3b`
2. `WIND_MODE=real` 接真实 WindPy（`w.wsd/wss/wsi/wsq`）；`QUANT_MODE=kronos` 走本地真实量化
3. 语音用 Mano-ASR daemon（按需拉起，见上文「语音输入」）
4. 端侧推理层负责把模型输出解析成原生 tool calling（量化模型偶发吐文本式 `<tool_call>`，由推理层兜底解析）

上层 agent loop 无需改动 —— cloud/mock 与端侧 real 共用同一套代码，只换后端与数据源开关。
