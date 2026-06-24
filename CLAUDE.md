# CLAUDE.md — mano-alto

> **端侧**金融研究 Agent（产品形态 = 后摩算力棒上的单机 Agent，数据不出设备）。
> 本文件给未来的 coding agent / 维护者快速建立上下文。
> **请随代码变更随时更新本文件，保持准确。**

## 这是什么

一个**文件驱动**的轻量金融研究 Agent，**产品形态是端侧单机**：跑在后摩算力棒上（本地
qwen3.6-35b-a3b）+ 本地真实数据（real WindPy）+ 本地量化（real Kronos）+ 本地语音（Mano-ASR）。
用户用自然语言下指令（如"准备茅台五粮液洋河的晨会要点"），agent 自主编排工具完成——取数落盘、
用 shell 按需读取分析、调量化模型出信号、综合成报告。**数据全程不出设备**，这是端侧定位的核心价值，
所以多用户协同 / 云端同步 / 数据外发等不在产品范围内。

核心设计决策：
- **文件驱动，不是上下文驱动**：数据落盘到 `data/`，模型用 shell 按需读取片段，不把大数据塞进上下文。
- **Agent 自主编排**：不预设工作流，模型根据任务和工具自己决定调用顺序。system prompt 刻意不写"先下载再读取"这类死板约束。
- **延展性优先**：加一个 tool = 写一个 `@register_tool` 文件 + 在 `tools/__init__.py` 加一行 import，agent loop 零改动。tool / skill / mcp 未来都套这个壳。

## 背景与约束

- **产品形态 = 端侧单机**（后摩 M50 算力棒，OpenAI 兼容 daemon @ localhost:8000）。**端侧全链路已跑通**：
  Mano-ASR 语音 + real WindPy 取数 + real Kronos 量化，效果良好（见 `research/run-on-stick.md`）。
- **cloud + mock 只是开发脚手架**，不是产品形态：云端网关(`qwen3.6-flash`)用于快速迭代 agent loop，
  mock 数据用于无 Wind 终端/无 torch 时跑通编排。两者都靠开关切到端侧 real（见下）。
- 验证重点：**35B 级端侧模型的 tool calling + 长上下文能力**在真实数据上的表现。
- 规格书原文：`/Users/mlamp/Downloads/agent-implementation-spec (2).md`（v3.0，含 2.6 demo 流程图）。

## 运行环境

- **Agent 主进程**：系统 `python3`（当前 3.14），依赖仅 `openai`。**无 torch**。
- **模型后端（两档，开关切换）**：
  - 端侧（产品）：本地 daemon `http://127.0.0.1:8000/v1`，模型 `qwen3.6-35b-a3b`（`--backend stick`）。
  - 云端（开发脚手架）：网关 `https://llm-gateway.mlamp.cn/v1`，模型 `qwen3.6-flash`，key 读 `ANTHROPIC_API_KEY`。
  - 两档都走 OpenAI 兼容 + 原生 tool calling；网关返回准确 `usage.prompt_tokens` 做权威 token 计数。
- **Kronos 量化模型**：跑在独立 venv `/Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python`
  （Python 3.13 + torch 2.11 + MPS）。Agent 通过 subprocess 调它，**torch 与主进程隔离**。
- 网络需代理时：`export https_proxy=http://127.0.0.1:8118; export http_proxy=http://127.0.0.1:8118`
  （注意：调 Kronos 时 kronos skill 会主动 **unset 代理** 并设 `HF_HUB_OFFLINE=1`，因权重已在本地）。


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
│   └── skill_tool.py     # skill：唯一的泛化桥接工具，零 skill 特判（name/action/params/args）
├── skills/
│   ├── registry.py       # skill 扫描+frontmatter 解析（渐进式披露 + 启用开关 + 泛化 executable 契约）
│   ├── __init__.py       # import 即扫描 skills/
│   ├── wind/             # skill：取金融数据（SKILL.md + scripts/）
│   │   ├── SKILL.md      # 知识：WindPy API 参考 + 「如何取数」
│   │   └── scripts/      # fetch.py（mock/real 双模式）+ bootstrap_securities.py
│   └── kronos/           # skill：量化信号（SKILL.md + scripts/），接通用 OHLCV，不绑 wind
│       ├── SKILL.md      # check/normalize/predict 三 action + 标准格式契约
│       └── scripts/      # predict.py(入口) + check.py + normalize.py + _kronos_runner.py(venv 端)
├── mock/
│   ├── setup_mock.py     # 生成基础 mock 数据（行情/研报/一致预期/基本面/memory），并调 setup_extra
│   └── setup_extra.py    # 生成扩展 mock 数据（分钟/实时/指数/资金流/财务/分红/估值），确定性
├── scratch/
│   └── kronos_pipeline_probe.py  # 一次性验证脚本（Wind→Kronos 链路），非 agent 一部分
├── data/                 # agent 工作区（运行时生成）
│   ├── wind/             # 原始数据：market/reports/consensus/intraday/realtime/index/
│   │                     #   moneyflow/financials/dividends/valuation/ + fundamentals.json
│   ├── processed/        # kronos normalize 落盘的标准格式 CSV（{stem}_kronos.csv）
│   ├── output/           # 报告输出
│   └── memory/           # preferences.md / history.md / watchlist.md（暂未接入 loop）
└── CLAUDE.md             # 本文件
```

## Tools 与 Skills

**Tools（可执行函数，`@register_tool` 注册）**：

| tool | 作用 | 关键点 |
|------|------|--------|
| `shell` | 万能命令行 | cwd=`data/`，用相对路径。黑名单 + 输出截断 4000 字符。**裸 `cat` 大文件会被拦截**并返回 grep/head 模板（error-as-guidance，借鉴 Claude Code Read tool）。读取策略写在 tool description 里，不在 system prompt。 |
| `skill` | 加载某 skill 的说明（然后照做） | **对齐 Claude Code 的 Skill 工具**：`skill(name[, args])` 把该 skill 的 SKILL.md 正文注入对话（渐进式披露），模型读完**自己用 `shell` 跑 skill 的脚本**（命令写在 SKILL.md 里）。**没有 action/params RPC**——runtime 不派发"action"。零 skill 特判，加新 skill 不用改它。 |

**Skills（按需加载的知识/能力包，`skills/<名>/SKILL.md` + `scripts/`）**：

| skill | 作用 | 关键点 |
|-------|------|--------|
| `wind` | 取金融数据（12 个 action） | `skill(name=wind)` 读 SKILL.md，模型按其中命令用 `shell` 跑 `scripts/fetch.py <action> --stock 名:码 [--begin ...]`（无引号 flag CLI，免 JSON）。名+码经 `validate_pairs` 强校验。脚本在 `scripts/`（fetch.py + bootstrap_securities.py）。 |
| `kronos` | 量化信号（check/normalize/predict） | **与 wind 解耦**：接通用 OHLCV 标准格式（`timestamps,open,high,low,close,volume[,amount]`），用户自带数据即可量化。模型用 `shell` 跑 `scripts/predict.py <check\|normalize\|predict> --path ... [--code ...]`。predict 双模式（mock/kronos）见下。脚本在 `scripts/`。 |

**wind 的 12 个 action**（mock 数据已配齐，叙事一致：茅台强 / 五粮液稳 / 洋河弱）：
- 行情类：`market_data`(日频) `intraday`(5分钟) `realtime`(盘口快照) `index`(指数) `moneyflow`(主力/北向资金)
- 财务估值类：`fundamentals`(基本面快照) `financials`(分季营收利润趋势) `dividends`(分红送配) `valuation`(PE/PB分位)
- 研究类：`research_reports`(研报摘要) `consensus`(一致预期) · 查询类：`resolve`(名称⇄代码)
- 落盘位置 + 背后真实 WindPy API（wsd/wss/wsi/wsq）见 `skills/wind/SKILL.md` 的 Action 速查表。
- 加新 action = 在 `scripts/fetch.py` 的 `ACTIONS` 表加一行 + argparse 的 `choices` 自动带上 + 配 mock 数据。

**tool vs skill 区别**（对齐 Claude Code）：
- **tool** = 可执行函数，schema 常驻 system prompt（始终可见）。
- **skill** = 一份 markdown 指令 + 可选 `scripts/` 脚本，**渐进式披露**：平时系统 prompt 只有名字+描述（省 token）。
  `skill(name)` 把 SKILL.md 正文注入对话；模型照其中命令**用 `shell` 跑脚本**（约定 `uv run ${SKILL_DIR}/scripts/...`，
  uv 自动按 PEP723 装依赖，未来带 PyPI 依赖的 skill 零手动 pip）。加 skill = 建一个 `SKILL.md`（+可选 `scripts/`），
  自动被发现，**不用改 skill_tool**。**注意**：已去掉旧的 action/params RPC——它与模型训练先验（Claude Code 的
  `skill(skill, args)`）冲突，导致模型反复把调用写成 `{name, params:{action,params}}` 而空转（见 eval 基线诊断）。
- **脚本契约**：各 skill 的脚本是普通 CLI，参数用无引号 flag（如 wind 的 `--stock 名:码`、kronos 的 `--path/--code`），
  避免模型拼 JSON/shell 引号出错——这正是旧 RPC 想解决、现改由"脚本自带干净 CLI"解决的问题。校验在各脚本内
  （wind 的 `validate_pairs`）。mock/real 由各脚本自己读 env 判别（wind=`WIND_MODE`、kronos=`QUANT_MODE`，默认 mock）。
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
  ↓ 模型读完，知道怎么用 shell 跑 fetch.py
shell: uv run ${SKILL_DIR}/scripts/fetch.py consensus --stock 洋河股份:002304.SZ
  ↓ 脚本落盘数据，打印文件路径（不返回数据内容）
shell: cat wind/consensus/002304_SZ.json   # 按需读取
```

- `scripts/fetch.py` 双模式（env `WIND_MODE`）：`mock`（默认，校验/返回预生成文件路径）/ `real`（接真实 WindPy）。
- 模型用 `shell` 跑 `fetch.py <action> --stock 名:码 [--begin -7TD] [--query ...]`（无引号 flag CLI）；
  fetch.py 内部把 `名:码` 拆成 `{name, code}` 喂 `validate_pairs` 校验。
- `${SKILL_DIR}` 由 skill registry 在加载正文时替换为该 skill 的绝对目录。
- 真实 WindPy API（wsd/wss/wsi/west_ 字段等）记录在 SKILL.md。


## kronos skill（量化信号，与 wind 解耦）

**核心解耦**：kronos 接**通用 OHLCV 标准格式**（`timestamps,open,high,low,close,volume[,amount]`），
不绑 wind。用户自带符合格式的数据即可量化；wind 数据需先 `normalize` 转标准格式。

三个 action：
- `check`（纯 stdlib）：校验某 CSV 是否符合标准格式，不合格列出原因。
- `normalize`（纯 stdlib）：任意 OHLCV CSV → 标准格式，落盘 `data/processed/{stem}_kronos.csv`，返回路径。
  自动识别常见列别名（date→timestamps、vol→volume…），不认识时传 `mapping` 显式映射。
- `predict`：对标准 CSV 出信号。双模式（env `QUANT_MODE`）：
  - `mock`（默认）：从 close 列趋势推导固定/合成信号，零依赖（**不读 wind securities.csv**）。测编排用。
  - `kronos`：subprocess 调 venv python 跑 `scripts/_kronos_runner.py` → 真实 Kronos 推理。

解耦后的典型链路（模型用 `shell` 跑）：
```
# 1. 用 wind skill 取数 → wind/market/600519_SH_daily.csv
uv run ${SKILL_DIR}/scripts/fetch.py market_data --stock 贵州茅台:600519.SH
# 2. normalize 转标准格式 → processed/600519_SH_daily_kronos.csv
uv run ${SKILL_DIR}/scripts/predict.py normalize --path wind/market/600519_SH_daily.csv
# 3. predict 出信号
uv run ${SKILL_DIR}/scripts/predict.py predict --code 600519.SH --path processed/600519_SH_daily_kronos.csv
```
或用户自带标准 CSV：`predict.py check → predict.py predict`，完全不经 wind。

Kronos 链路（kronos 模式，全在 `scripts/_kronos_runner.py` 内部，对 LLM 透明）：
1. 读标准格式 CSV（`read_standard_csv`：timestamps + OHLCV+amount，缺 amount 补 0，按时间升序）
2. 时间轴：取最近 ≤512 根历史 + 生成未来 N 个交易日（`bdate_range`）
3. 跑 `KRONOS_RUNS`（默认 3）次采样推理（Kronos 是生成式采样模型，每次结果略不同）
4. 信号推导：用预测累计收益的符号定方向（±1% 阈值），用多次 run 的方向一致性 + 涨跌幅算 confidence
5. 返回 JSON → predict.py 格式化成可读文本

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

# 5. 单独测某个 skill 脚本（不走 LLM，cwd 必须是 data/）
cd data && QUANT_MODE=mock uv run ../skills/kronos/scripts/predict.py predict --code 600519.SH --path processed/600519_SH_daily_kronos.csv; cd ..

# 6. 直接验证 Kronos 链路（绕过 agent）
/Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python scratch/kronos_pipeline_probe.py
```

## 多轮对话 + 网页版（agent.py / server.py / web/）

机制对齐 Claude Code：**一个跨轮次持续增长的扁平 messages 数组，只追加（compaction 除外），
每次模型调用都传完整历史**，所以用户拿到数据后可以接着追问，模型记得上下文。

- `Conversation` 类（agent.py）持有 `self.messages`，跨 `send()` 调用保留。**关键**：无 tool_call 时
  把最终回答也 append 进历史——这是多轮能接上的前提（之前的一次性版本没存，会断）。
- `send(user_input)` 是**生成器**，逐事件 yield：`tool_call` / `tool_result` / `compaction` /
  `over_limit` / `final`（带 turns/tool_calls/peak_tokens）/ `error`。CLI、REPL、网页三种前端都消费同一套事件。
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
- **单条超大输入（入口拒绝，文件驱动正解）**：`send()` 在收下新输入前，若**单条**估算 token 超
  `MAX_SINGLE_INPUT_TOKENS`(=10000，约 1/3 窗口)→ **直接拒绝**：只存一条 200 字符 stub（不存巨型原文、不截断）
  + assistant notice，yield `over_limit`（`stage=oversized_input`），零模型调用。文案引导用户**把内容存成文件、
  发文件路径**，agent 用 shell 按需读取——大数据本就该落盘按需读，而非塞进对话再压（曾尝试 head+tail 截断/截断前落盘，
  均因"截断有损、依赖中段的提问会答错"否决）。
- **compaction（规则压缩，不调模型）**：对话整体超 80% 水位时 `micro_compact()` 清旧 tool 结果（保留对话与
  tool_call 命令，最近 N 条结果逐字留）。**做了消息边界对齐**：避免把 assistant(tool_calls) 和它的 tool 结果切散导致接口 400。
  **关键决策（2026-06-23）**：有损的 `compact()`（把中段压成一行工具名摘要）**已移出自动路径**——它是
  2026-06-17 失忆事故的根因。micro 仍压不到硬上限 `MAX_CONTEXT_TOKENS`（成因只剩"消息条数太多"，单条超大已被入口拦掉）时，
  走**两段式 over_limit 握手**（绝不有损摘要、绝不静默降级）：
  · **第一段（warn）**：先 yield `over_limit`（`stage=warn`）告知用户"继续提问我会保留最近约一半对话、丢弃更早内容（数据已落盘可重读）"，**不丢任何内容**就结束本轮，由用户决定。
  · **第二段（用户仍继续）**：调 `truncate_to_recent_budget()` 保留 system+首条 user（原始任务锚点）+ 最近填满 `OVER_LIMIT_KEEP_FRACTION`(=0.5) 预算的消息，中段整体丢弃（非摘要），再正常作答。若连这都放不下（最新单轮过大）→ yield `over_limit`（`stage=blocked`）请用户拆小。
  · 握手状态由 `Conversation._over_limit_pending` 跨 send 维持；回落到上限内自动清除。
  `compact()` 函数体保留（benchmark 的 `full` 失忆对照基线 + 未来手动 /compact 入口）。
- **assistant 消息**：手动重建 dict（不用 `model_dump()`），避免 None 字段（function_call/audio）触发兼容接口报错。
- **tool_trace**：每次 tool 调用都记录（tool / args / parse_ok / result 预览），供未来 eval 层分析。

## 待办 / 已知简化

- **benchmark**（`benchmark/`，任务/脚本与结果分离，见 `benchmark/README.md`）：
  ① `end2end/`——端到端反幻觉评测**已实现**（mock 为 oracle，规则判分无 LLM judge，9 个 scenario）；
  ② `shell/`——shell 读取准确性 vs 最小上下文（WIP）；③ `quantization/`——后摩 w4a8 vs 原始模型（部分完成，继续跑剩下精度验证中）；
  ④ `compaction/`——压缩/记忆评测**已实现**（5 维度：robustness/amnesia/long_context/memory/over_limit；
  robustness+over_limit 零 LLM 可进 CI；见 `research/2026-06-23-compaction-benchmark.md`）。
- **memory 未接入 loop**：`data/memory/` 目录和文件已建，但 agent 暂不强制读写（按用户要求先不加）。
- **shell 是否拆分**：暂不拆。按用户原则——**看 benchmark 结果决定，不主观判定**。tool_trace 已为此埋点。
- **mock 数据**：行情数值为合成（setup_mock.py 里 `_gen_history` 确定性生成 110 根 + 10 根人工尾部）；
  研报/一致预期为人工编写。正式开发需接真实 Wind（WindPy）。
- **shell 沙箱**：三层权限系统（Layer 1 硬编码 deny + Layer 2 用户 JSON 规则 + Layer 3 默认 ask）+ cwd 限制，未强制 `ALLOWED_DIRS` 白名单（能跑出沙箱）。正式部署需 chroot/namespace。非交互运行（benchmark/脚本）设 env `SHELL_APPROVAL_POLICY=allow_once` 让 ask 流不阻塞、立即放行（详见 `benchmark/README.md`）。
- **Kronos 路径硬编码**在 config（KRONOS_PYTHON / KRONOS_DIR / 权重目录），换机器需改或用环境变量覆盖。

## 用户偏好（重要约定）

- **代码和注释一律英文**（保持规范）。本 CLAUDE.md 和面向人的文档可中文。
- 工具的"使用策略"放在**各 tool 自己的 description**里，不堆在 system prompt（借鉴 Claude Code：
  短 `summary` 进 roster，详细 `description` 进 schema）。
- 加新能力 = 加新 tool，应该"一瞬间的事"。skill / mcp 也都当 tool 看待。
- 未经明确同意不要 `git commit` / `git push`。
