# Skill-Creator 调研：Claude Code / OpenClaw 实现 + 端侧适配差距

- **Date**: 2026-06-10 GMT+8
- **Author**: hanning (mac)
- **Status**: draft（调研，未实现）
- **Related**:
  - 姊妹篇（改编现有云端 skill）：[2026-06-15-skill-adaptor-research.md](2026-06-15-skill-adaptor-research.md)
  - 现有 skill 系统：`skills/registry.py`、`tools/skill_tool.py`、`server.py` 的 `_handle_skill_upload`
  - skill 重构：commit `6b78972`（注入式，对齐 Claude Code）
  - 端侧部署：`research/run-on-stick.md`
  - 参考实现：claude-code-2.1.88 源码 `src/skills/bundled/skillify.ts`；anthropics/skills 的 skill-creator；openclaw/openclaw 的 skill-creator

## 背景 / 动机

Skill 广场已支持用户上传 skill。下一步想让用户**自己创作** skill（skill-creator）。但 mano-alto
Phase 2 跑在**端侧**（后摩 M50，Windows + 本地 35B），而两个参考实现（Claude Code / OpenClaw）都默认
**云端 + 桌面 CLI** 环境。本文调研两者，并逐条列出端侧不适配的地方。

## 一、两个参考实现怎么做的

### Claude Code：`skillify`（源码确证）

源码 `src/skills/bundled/skillify.ts`。**不是从零写 skill，而是把"刚做完的这段会话"沉淀成 skill**：

1. 读 session memory + 本轮所有 user 消息 → 分析"做了个什么可复用流程"。
2. **全程用 `AskUserQuestion` 工具结构化访谈**（4 轮）：① 确认 name/description/目标/成功标准；
   ② 高层步骤 + 是否需要参数 + inline/fork + 存哪；③ 逐步骤拆解（产物/成功判据/是否要人确认/能否并行）；
   ④ 触发时机 + 触发词。明确要求"绝不用纯文本问，一律用 AskUserQuestion"。
3. 按模板写 `SKILL.md`：frontmatter（`name/description/allowed-tools/when_to_use/argument-hint/
   arguments/context`）+ 正文（Inputs/Goal/Steps，每步**必带 Success criteria**，可选 Execution/
   Artifacts/Human checkpoint/Rules）。
4. 写文件前先把完整 SKILL.md 作为 yaml 代码块展示，再 `AskUserQuestion` 确认保存。

要点：**强 prompt 主导 + 强交互**（多轮澄清）；**强调 `description`/`when_to_use` 决定能否被自动触发**
（要写得"pushy"对抗 undertrigger）；`allowed-tools` 用细粒度模式（`Bash(gh:*)` 而非 `Bash`）。

### Anthropic 官方 skill-creator（anthropics/skills）

更重，面向**带 eval 的迭代开发**：

1. **Capture Intent**：问 4 问（能做什么 / 何时触发 / 输出格式 / 要不要建测试）。
2. 写草稿 → 建测试 prompts（`evals/evals.json`）→ 对每条 spawn 两个 subagent（有 skill / baseline）→
   `agents/grader.md` 判分（`grading.json`）→ 按反馈重写 → 迭代。
3. **description 优化循环**：生成 20 条 trigger eval（~一半应触发、一半不应），`run_loop` 切 60/40
   训练/留出，跑 5 轮选 `best_description`（防过拟合）。
4. ships 脚本：`package_skill.py`（打包成 `.skill` = zip，**拒绝 symlink**）、`quick_validate.py`
   （校验 frontmatter）、`run_eval.py`/`run_loop.py`/`aggregate_benchmark.py`/`improve_description.py`。
5. 结构契约：`SKILL.md` + `scripts/`（执行，不进上下文，只输出进）+ `references/`（按需读）+
   `assets/`（模板/字体等）。**渐进式披露**：正文建议 <500 行，超了拆文件，引用只一层深。
6. **明确环境假设**：API 沙箱**无网络、不能运行时装包**——依赖必须预装，要在 SKILL.md 里列明;
   subagent/浏览器/CLI（`claude -p`）这些**仅桌面端**有。

### OpenClaw skill-creator

形态同 Claude Code（**会话内 meta-skill，非 CLI 子命令**），但工程化脚手架更全：
- `scripts/quick_validate.py <skill>` 校验 frontmatter；`scripts/package_skill.py` 校验+打包 `.skill`
  （zip，**symlink 直接拒**）。
- 配套 `openclaw skills` CLI：`list --eligible` / `list --verbose`（看缺哪些 binary / env / 平台限制）/
  `install`。**关键概念：skill 可声明 requirements（二进制、env、平台），运行前检查"是否 eligible"。**
- 结构 = `SKILL.md` + `scripts/` + `references/` + `assets/`；改完要重启 gateway 或开新 session 才生效。

### 三者共性（可借鉴的骨架）

| 维度 | 共识 |
|---|---|
| 形态 | **会话内 meta-skill / prompt 驱动**，不是独立 CLI（OpenClaw 还另配 `skills` 管理 CLI） |
| 交互 | 结构化**多轮访谈**澄清意图（Claude Code 用 AskUserQuestion） |
| 触发 | `description`/`when_to_use` 是能否被自动触发的命门，要写得明确甚至"pushy" |
| 结构 | `SKILL.md`(name+description 必填) + `scripts/`(执行) + `references/`(按需) + `assets/` |
| 校验 | frontmatter 校验 + 打包成 zip/`.skill`（**拒 symlink**） |
| 依赖 | 在 SKILL.md 声明依赖；官方明说 **API 端无网络、不能运行时装包** |
| 质量 | 官方还带 **eval/迭代**（生成测试、A/B、判分、description 调优） |

## 二、端侧（后摩 M50）不适配的地方

端侧实情（`run-on-stick.md`）：**Windows + 本地 35B-A3B**（26–30 tok/s，native tool calling），
主进程依赖仅 `pip install openai`，**未装 uv**，单模型占满显存（不能再起第二个大模型）。
逐条对照参考实现：

### 🔴 1. 没有 AskUserQuestion / 交互访谈工具
两个参考 creator 的核心都是**多轮结构化访谈**。但 mano-alto 的 agent **只有 `shell` + `skill` 两个工具**，
唯一交互是 REPL 的 `input()`（`agent.py:337`），网页端是一问一答的 SSE 流——**没有 AskUserQuestion 这种
"一次抛多个带选项的问题"的机制**。
→ 影响：照搬"4 轮访谈生成 skill"不可行。要么自己加一个 ask-user 工具/前端组件，要么把 creator 设计成
**单轮表单 + 一次成稿 + 用户手动改**（更契合现有网页上传流）。

### 🔴 2. eval/迭代循环依赖 subagent + 大量模型调用
官方 creator 靠 spawn 两个 subagent（有/无 skill）做 A/B + 判分 + 20 条 trigger eval 跑 5 轮。端侧：
- **单模型占满显存**，daemon 拒绝第二实例且串行化请求（`run-on-stick.md`）→ 无并行 subagent。
- 35B @ ~28 tok/s，一次 description 优化要几十上百次模型调用 → 端侧**时间成本不可接受**。
→ 影响：description 自动优化 / eval 循环这套**端侧砍掉**。可保留"建几条 test prompt"作为可选、且放到
**云端或离线**跑（正好对接我们自己的 `benchmark/` 而非另起一套）。

### 🔴 3. `uv run` 依赖在端侧未必可用
现有 skill 约定 `uv run ${SKILL_DIR}/scripts/...`（CLAUDE.md），靠 uv 按 PEP723 自动装依赖。但
`run-on-stick.md` 部署只 `pip install openai`，**没装 uv，且端侧可能无外网**（uv 装包要联网）。
→ 影响：用户创作的 skill **不能假定能联网装依赖**（与官方"API 无网络、不能运行时装包"同一约束）。
creator 必须把用户**引导到 zero-dep（纯 stdlib）** 或"依赖须预装"，并在端侧明确：`uv run` 在无 uv/无网
环境会失败，需回退 `python3`。**这条要先拍板**（见下方待决）。

### 🟡 4. 模型能力差：35B 不是 Claude，prompt 驱动的复杂生成更易翻车
参考 creator 的 prompt 极长、要求模型做多步推理 + 严格 frontmatter + 结构化访谈。端侧 35B 工具调用 OK
（benchmark 已验证），但**长程、强格式的生成**比 Claude 弱（本项目 benchmark 也见到它在多步任务上的不稳）。
→ 影响：creator 的 SKILL.md 生成模板要**更简、更夹具化**（给死模板填空，而非让模型自由发挥），并**强制
校验 + 回显让用户改**。别指望一次生成即用。

### 🟡 5. 上传/落盘的安全缺口（用户创作会放大）
现有 `_handle_skill_upload`（`server.py`）对 zip 直接 `extractall`，**无 symlink / 路径穿越防护**，也无
脚本语法/大小校验——只查 frontmatter 有 name+description。两个参考实现打包时都**显式拒 symlink**。
→ 影响：开放"用户创作"会放大风险。creator 落盘前需补：symlink 拒绝、`..` 路径穿越拒绝、大小上限、
（可选）脚本 `ast.parse` 语法校验。本项目已有 `/api/file` 的 realpath jail 可复用思路。

### 🟡 6. 触发机制依赖 description，但端侧 system prompt 预算更紧
skill 的 name+description 常驻 system prompt（`get_roster`）。端侧 35B 的大 system prompt 已增加 prefill
延迟（`run-on-stick.md` 提到）。用户每加一个 skill 都加重这个负担。
→ 影响：creator 要**约束 description 长度**（官方上限 1024/1536 字符可借），并提示用户"停用不用的 skill"
（广场开关已支持）。

### 🟢 7. 能直接复用的（端侧无障碍）
- skill **注入式调用**（`skill(name)`→SKILL.md，shell 跑脚本）：云/端一致，已验证。
- 上传/落盘到 `~/.mano-alto/skills/` + `rescan`：纯 stdlib，端侧无障碍。
- `${SKILL_DIR}`/`$ARGUMENTS` 替换、enabled 开关：端侧无障碍。
- native tool calling：端侧 35B 已验证（`run-on-stick.md`）。
- 结构契约（SKILL.md + scripts/ + references/）：与参考一致，直接采用。

## 三、对 mano-alto skill-creator 的初步形态建议

综合"参考共性"∩"端侧约束"，建议一个**精简版、端侧优先**的 creator：

- **形态**：一个内置 skill `skill-creator`（`skill(name=skill-creator)` 注入创作指南），**不引入 subagent/
  eval 循环**。生成走"**单轮/少轮澄清 + 夹具化模板填空 + 回显让用户改 + 校验后落盘**"。
- **交互**：先用现有"一问一答"凑合；若体验差，再考虑加一个轻量 ask-user 工具或网页表单（不照搬
  AskUserQuestion 的多选 UI）。
- **依赖策略**：默认 **zero-dep（纯 stdlib）**；脚本调用统一用 `python3 ${SKILL_DIR}/scripts/...`
  而非 `uv run`（端侧无 uv/无网）——**或**确认端侧装 uv 后再用（待决）。
- **校验/安全**：落盘前补 symlink/路径穿越/大小校验 + 可选 `ast.parse`；复用 `/api/file` 的 realpath jail 思路。
- **质量**：要测就接**现有 `benchmark/`**（云端/离线跑），不另起 eval 框架；端侧不跑优化循环。
- **触发**：模板强制写明确 `description`（带触发词、限长），并提示停用闲置 skill 控 prompt 预算。

## Action Items / 待决

- [ ] **端侧 uv 是否可用 / 是否联网**？决定脚本约定走 `uv run` 还是 `python3` + zero-dep。（最关键，影响 creator 模板）
- [ ] 是否值得加一个 **ask-user 工具/网页表单**支撑访谈式创作，还是先用单轮表单？
- [ ] 上传安全加固（symlink / 路径穿越 / 大小 / 语法校验）——独立于 creator 也该补。
- [ ] creator 生成的 skill 要不要默认接 `benchmark/` 做一次冒烟测试（云端）。
- [ ] 是否需要 `references/`、`assets/` 目录支持（现仅 `scripts/`），对齐参考结构契约。

## Sources
- [Equipping agents for the real world with Agent Skills — Anthropic](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)
- [Skill authoring best practices — Claude Docs](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview)
- [anthropics/skills — skill-creator/SKILL.md](https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md)
- [Creating skills — OpenClaw](https://docs.openclaw.ai/tools/creating-skills)
- [openclaw/openclaw — skill-creator/SKILL.md](https://github.com/openclaw/openclaw/blob/main/skills/skill-creator/SKILL.md)
- 本地源码：claude-code-2.1.88 `src/skills/bundled/skillify.ts`
