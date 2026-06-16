# 执行架构:流式 shell + 后台 turn + 事件日志轮询 + workspace/权限模型(对照 Claude Code)

- **Date**: 2026-06-16 GMT+8
- **Author**: hanning (mac)
- **Status**: verified(实现完成,端到端验证过;shell benchmark 跑分对比待补)
- **Related**:
  - plan:`~/.claude/plans/dapper-toasting-waffle.md`
  - 改动 commit:见 git log(后台执行 refactor / workspace refactor)
  - 对照源码:claude-code-2.1.88(`src/tools/BashTool/`、`src/utils/Shell.ts`、`src/history.ts`)
  - 端侧约束:[run-on-stick.md](run-on-stick.md);遗留债:[OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) #16/#17

## 背景

2026-06-16 一天内做了两个大重构,本文归档**当前执行架构**,并逐项对照 Claude Code,写清**哪里不同、为什么**——
因为我们的部署形态(**stdlib HTTP server + React web UI 驱动端侧 35B**)和 Claude Code(**终端 CLI**)不同,
有些分歧是被形态逼出来的,有些是我们的取舍,要分清。

## 一、当前架构(四块)

### 1. 流式 shell(`tools/shell_tool.py`)
- 子进程 stdout **边跑边流**:`_stream_in_process_group` 用 **reader 线程 + `queue.Queue`**(跨平台,不用 select)
  逐行读,主循环每 ~0.1s 检查 deadline + cancel,节流后 yield `("progress", chunk)`,最后 `("result", final)`。
- **超时/cancel 都杀整个进程树**(POSIX killpg / Windows Job Object),语义与原阻塞版一致。
- **阻塞版 `tool_shell` 保留**(`dispatch()`/CLI 走它);流式版 `tool_shell_stream` 经 registry 的
  `stream=` 注册,`agent.send` 对 stream-capable tool 走流式。**双路径并存**(债:OPEN_QUESTIONS #17)。
- 实测:流式对 trivial 命令**零开销**(echo hi:流式 1.5ms vs 阻塞 1.7ms)。

### 2. 后台 turn 执行(`server.py` `_run_turn`)
- `POST /api/chat` spawn 一个 **daemon 线程**跑 `convo.send(cancel=...)`,**立即返回** `{started:true}`。
- turn 脱离 HTTP 连接 → **刷新/断网/重连不死**(之前 turn 绑 SSE 连接,刷新即死)。
- `_START_LOCK` 让"查 running + 置位 + spawn"原子(防并发双 turn 改坏同一 Conversation)。
- **限制**:turn 是进程内线程,**server 进程死则 turn 死**(不像 Claude Code 是真子进程)。

### 3. append-only 事件日志轮询(`eventlog.py` + `/api/session/events`)
- 每 session 一个 `<id>.events.jsonl`,turn 逐事件 append(turn_start/tool_call/tool_progress/tool_result/
  compaction/final/turn_end)。O_APPEND 单写 + per-session 锁。
- 前端按 **byte offset 轮询**(~1s),`read_since` 停在最后换行(不返回半行)。
- **live == reload == reconnect 同一套 reducer**:实时轮询和重开会话都喂同一个 `applyEvent`,从 offset 0
  重读即重开。`<id>.json`(store)仍作模型状态 + 侧栏摘要的粗检查点。

### 4. workspace + 按操作分级权限
- workspace = `~/.mano-alto/workspace`(env `MANO_ALTO_WORKSPACE`),**移出 git repo**,与 sessions/skills/memory 一致。
- shell cwd = workspace;`_shell_env` 注入 `MANO_ALTO_DATA`(linchpin:skill 脚本靠它定位,否则 fallback 到 repo/data)。
- **权限按操作分级**:**读=全局**(任意绝对路径,含 view_image 和 web `/api/file`)、**写=默认 workspace**、
  **删=黑名单**。心智:相对路径=自己的产物(workspace)、绝对路径=满盘读用户文件。

## 二、对照 Claude Code:一致 / 不同 / 原因

| 维度 | Claude Code(源码确证) | 我们 | 评判 |
|---|---|---|---|
| **shell 流式** | async generator 流式 + 文件轮询(`TaskOutput` 1s tick),输出重定向到**文件 fd**、poller tail | reader 线程 + queue(进程内管道) | **一致**(都流式)。实现不同:它已是 server/poller 心智,把输出写文件;我们读管道。**两者都可行,我们的对单机够用** |
| **后台/长命令** | `run_in_background` 显式 + 超 15s(`ASSISTANT_BLOCKING_BUDGET_MS`)**自动后台**;任务注册表 | 整个 turn 后台线程 | **一致**(后台跑+轮询)。差异:它**默认前台、超时才后台**,我们**默认后台**(见第三节 no-timeout 讨论) |
| **transcript** | append-only `history.jsonl`(`flag:'a'`),up-arrow/Ctrl+R 时反向读 | append-only `events.jsonl`,前端轮询 tail | **完全一致**。我们直接借鉴了它的 transcript 模型 |
| **turn 执行解耦** | 进程内 generator,ink 直接渲染内存(**无连接概念**) | 后台线程 + 前端轮询事件日志 | **不同——形态所迫**。它是 CLI 无"连接";我们是 web,turn 绑连接会随刷新死,**必须解耦**。这不是过度设计 |
| **输出截断** | inline **30KB**(可配 150KB),超大持久化到 `tool-results/` 文件 + 给模型 2KB 预览 + 文件指针 | head+tail **4KB** | **不同——我们更保守**。端侧 256K 上下文下 4KB 偏狠,**待评估调大**(可学它"超大转文件、给预览") |
| **文件权限** | 全局读(默认无 sandbox,可选 sandbox 配 allow/deny);cwd **跨命令持久** | 全局读 + workspace cwd | **一致**(都全局读)。我们 cwd 固定 workspace 不持久 cd(更简单,单机够用) |
| **路径心智** | "用绝对路径、别 cd"(`prompt.ts:333`) | "相对=workspace 产物、绝对=满盘读、别给用户路径加前缀" | **一致**(都引导绝对路径访问用户文件) |
| **工具指导位置** | 详细指导(~800 token)放工具自己的 `prompt()`/schema,**system prompt 精简、可组合** | 路径/平台 footgun 堆在 system prompt 的 `<env>` 块(~129 token) | **不同——它更对**。我们违反了自己 CLAUDE.md "工具策略放 description 不堆 system" 的原则,**应回退**(债:见下) |

### 关键结论
- **核心架构方向与 Claude Code 高度一致**:流式、后台执行+轮询、append-only transcript、全局读。我们不是另起炉灶,
  是**收敛到同款成熟架构**。
- **分歧全部可解释**:turn 解耦(web 形态必须)、cwd 不持久(单机够用、更简单)、截断更狠(待调)、
  工具指导堆 system(明确的退步,该回退)。
- **唯一明确做得不如 Claude Code 的**:把工具指导堆进了 system prompt。Claude Code 把它放工具 description,
  system 保持精简。我们 env 块越写越长,吃 35B prefill(run-on-stick 记过大 system prompt 增 prefill 延迟)。

## 三、待办 / 债(已分别记入 OPEN_QUESTIONS)
- **#17**:发布前评估能否删掉阻塞版 shell、统一单流式路径(减双路径维护面);`DATA_DIR` 别名正名为 WORKSPACE。
- **#16**:后台执行的 server-进程-死亡限制(turn 是线程,不跨重启续);线程无上限(单用户不是问题)。
- **本文新增建议**(待做,不阻塞):
  1. **env 块瘦身**:路径/cwd 指导从 system prompt 挪回 shell tool description(学 Claude Code,回归自身原则)。
  2. **输出截断 4KB → 评估调大**(对照 Claude Code 30KB + 超大转文件),避免误伤需较多输出的任务。
  3. **long-running 命令的 timeout 策略**:见下节,shell 600s 上限跑不完 200 份打标。

## 四、复杂度 / 性能体检(2026-06-16 实测)
- 全天改动:+1903 / −354(30 文件,含前端);workspace refactor 另 +157 / −74。新增 `eventlog.py`(164 行)。
- `shell_tool.py`:~430 → **629 行**(双路径 + reader 线程 + 跨平台 kill)——**维护热点**,#17 待收敛。
- system prompt:**876 token**(env 129 + tool roster 64 + skill roster 397)。**膨胀主因是 skill roster**
  (每启用 skill 常驻、线性增长),不是这次改的 env 块;但 env 块该瘦身。
- 执行效率:流式 **零开销**(实测略快,噪音级)。
- **结论**:复杂度确实上升,但方向正确、性能不受损;真正待改的是 env 块瘦身 + 截断调大 + 双路径收敛。
  shell benchmark 跑分对比将给出最终定论(进行中)。
