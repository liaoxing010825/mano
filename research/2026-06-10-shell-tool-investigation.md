# shell tool 调查：对照 Claude Code 源码，找出当前实现的问题

- **Date**: 2026-06-10 GMT+8
- **Author**: hanning (mac)
- **Status**: verified（结论基于 claude-code-2.1.88 源码逐文件比对 + 本地复现实验）
- **Related**:
  - 我们的实现：`tools/shell_tool.py`、`config.py`（`_default_shell`/`SHELL_*`）
  - Claude Code 源码：`src/utils/Shell.ts`、`src/utils/ShellCommand.ts`、`src/utils/shell/{bashProvider,powershellProvider,powershellDetection,resolveDefaultShell}.ts`、`src/tools/BashTool/{BashTool.tsx,prompt.ts}`、`src/utils/timeouts.ts`
  - 触发问题：调 mano-cua（GUI 自动化）时 timeout

## TL;DR

我们的 `shell_tool.py` 是个**约 50 行的 `subprocess.run` 薄封装**，对照 Claude Code 一套完整的 shell 执行引擎，暴露出 **5 个真问题**，按严重度：

1. **🔴 超时不杀进程树（mano-cua timeout 的真凶）**：`subprocess.run(timeout=)` 超时只杀直接子进程（bash），**孙进程被孤儿化继续跑**（已本地复现）。Claude Code 用 `tree-kill` SIGKILL 整棵树。
2. **🔴 固定 30s 超时、模型不可控**：GUI 自动化按分钟计，30s 必挂。Claude Code 默认 120s、上限 600s，且**模型可按命令传 `timeout`**。
3. **🔴 无后台执行**：长命令只能死等到超时。Claude Code 支持 `run_in_background` + 超时自动转后台（命令继续跑，不丢状态）。
4. **🟡 Windows shell 解析脆弱**：硬编码 3 个 git-bash 路径，找不到就退回 `cmd.exe`——而我们所有命令是 POSIX 语法，cmd.exe 下**全盘失效**。Claude Code 用 `which` 探测 + 显式报错，从不静默退化。
5. **🟡 无 shell 初始化/环境快照**：直接 `bash -c`，不 source 环境；Claude Code 有 snapshot + login-shell 兜底 + 一堆 Windows 兼容修补（`2>nul` 重写、POSIX/原生路径双轨等）。

下面逐条给证据。

## 背景

`tools/shell_tool.py` 当前核心就一句：
```python
subprocess.run([SHELL_EXECUTABLE, "-c", command], capture_output=True, text=True,
               timeout=SHELL_TIMEOUT, cwd=DATA_DIR)   # SHELL_TIMEOUT=30
```
Claude Code 的对应物是 `utils/Shell.ts`(474 行) + `utils/ShellCommand.ts`(进程生命周期) + `utils/shell/*`(provider 抽象)。差距是结构性的，不是参数没调好。

## 问题逐条

### 🔴 1. 超时不杀进程树 → 孤儿进程（mano-cua 真凶）

**复现**（本地实测）：
```python
subprocess.run(["/bin/bash","-c","sleep 30 & echo started; wait"], timeout=2)
# → TimeoutExpired at 2.0s；之后 pgrep 'sleep 30' 仍在 → 孤儿进程
```
Python 的 `subprocess.run` 超时只对**它直接 spawn 的进程**（bash）发 SIGKILL，bash 派生的孙进程(`sleep`/GUI 自动化子进程)**不受影响，继续运行**。

对 mano-cua 尤其致命：它是 GUI 自动化 CLI（`/Users/mlamp/Projects/mano-hybrid-cua` — "桌面自动化 CLI，执行 GUI 任务"），命令会派生截图/点击等子进程。30s 一到，我们"以为"杀掉了，实际**留下一堆孤儿 GUI 进程**在跑，可能抢占鼠标/屏幕、占资源、互相干扰。

**Claude Code 怎么做**（`ShellCommand.ts:4,338-342`）：
```ts
import treeKill from 'tree-kill'
#doKill(code) { if (this.#childProcess.pid) treeKill(this.#childProcess.pid, 'SIGKILL') }
```
用 `tree-kill` 按 pid **递归杀整棵进程树**。而且 spawn 时 `detached: provider.detached`（bash 走 detached=true，自成进程组），配合 tree-kill 确保无残留。

> 同样的 bug 也存在于 `skills/kronos/scripts/predict.py:143-148`（`subprocess.run(timeout=KRONOS_TIMEOUT)`）——kronos 超时同样会孤儿化 torch 子进程，只是 kronos 用得少没暴露。

### 🔴 2. 固定 30s 超时、模型不可控

`config.py:92` `SHELL_TIMEOUT = 30`，写死。任何超 30s 的命令——GUI 自动化、大数据处理、真实 Wind 取数、kronos 推理链——一律在 30s 被砍。

**Claude Code**（`utils/timeouts.ts`）：默认 **120s**，上限 **600s**(10 分钟)，可被 `BASH_DEFAULT_TIMEOUT_MS`/`BASH_MAX_TIMEOUT_MS` 覆盖。关键是 **timeout 是 BashTool 的入参**（`BashTool.tsx:229` `timeout: z.number().optional()`，`prompt.ts:335` 明确告诉模型"可传 timeout，最大 10 分钟"）——**模型自己按命令性质决定**等多久。我们的 shell schema（`shell_tool.py:87`）只有一个 `command` 参数，模型无从表达"这条要跑久一点"。

### 🔴 3. 无后台执行 / 超时自动转后台

我们超时 = 直接失败返回错误，命令成果全丢。Claude Code（`BashTool.tsx:965-1010`）：
- 有 `run_in_background` 入参，模型可显式后台化；
- 超时时若命令可后台化，**自动转后台继续跑**（`onTimeout` → `startBackgrounding`），不是杀掉；
- `sleep` 等列入 `DISALLOWED_AUTO_BACKGROUND_COMMANDS` 不自动后台。

对 mano-cua 这类长任务，这正是该有的模式：不应该"等 30s 然后杀"，而应"转后台 + 给个 task id 轮询"。

### 🟡 4. Windows shell 解析脆弱，且会静默退化

`config.py:104-115`：
```python
if os.name == "nt":
    for cand in (shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe",
                 r"C:\Program Files\Git\usr\bin\bash.exe"):
        if cand and os.path.exists(cand): return cand
    return None   # ← 退回 cmd.exe
```
两个问题：
- **硬编码 3 个路径**——git 装在别处（`D:\`、scoop、winget、用户目录）就找不到。Claude Code 用 `which()`(`utils/which.ts`，底层 Bun.which/PATH 扫描) 系统性探测，并对 PowerShell 还处理了 snap-launcher 卡死等边角（`powershellDetection.ts`）。
- **找不到就退回 `cmd.exe`（`SHELL_EXECUTABLE=None` → `subprocess.run(shell=True)`）**——而我们所有命令是 `ls`/`head`/`grep`/`cat` POSIX 语法，在 cmd.exe 下**全部失效**，模型会收到一堆"不是内部或外部命令"。这是**静默的灾难性退化**。Claude Code 找不到合适 shell 直接**抛错**("No suitable shell found...")，绝不静默降级。

> 你的直觉对：git-bash 这条路"肯定不对"——不是说不能用 git-bash，而是①探测方式太脆②兜底退到 cmd.exe 等于假装能跑实则全错。Claude Code 在 Windows 的真实策略是 **bash 与 PowerShell 双 provider**（`shellProvider.ts` 定义 `ShellType = bash|powershell`，`resolveDefaultShell.ts` 默认 bash 但可切），不是"只赌 git-bash"。

### 🟡 5. 无 shell 初始化 / 环境，及一堆 Windows 兼容修补缺失

我们直接 `bash -c command`，**不 source 任何环境**，所以：用户的 PATH 补充、conda/venv 激活、别名等都没有；`uv`/`python3` 若不在默认 PATH 就找不到（端侧尤其危险）。

Claude Code 的 `bashProvider.ts` 每条命令前会：source 环境快照(`createAndSaveSnapshot`)、注入 session env、`eval` 包裹(让 source 的别名生效)、`pwd -P` 追踪 cwd；快照丢了则**回退 login shell**(`getSpawnArgs` 加 `-l`)。还有大量 Windows 专项修补我们完全没有：
- `rewriteWindowsNullRedirect`：把模型常误用的 CMD 式 `2>nul` 重写，否则 git-bash 下会创建名为 `nul` 的文件搞坏 git（anthropics/claude-code#4928）；
- POSIX 路径 vs Windows 原生路径**双轨**(`windowsPathToPosixPath`)：bash 命令内用 POSIX、Node 文件操作用原生；
- `windowsHide: true` 防止弹控制台窗。

我们一个都没处理——目前 mac 上没踩到，**Windows 端侧上线必然踩**。

## 复现命令

```bash
# 孤儿进程证据（问题 1）
python3 - <<'PY'
import subprocess, time, subprocess as sp, os, signal
try: subprocess.run(["/bin/bash","-c","sleep 30 & echo s; wait"], timeout=2, capture_output=True)
except subprocess.TimeoutExpired: print("timed out")
print("orphan:", sp.run(["pgrep","-f","sleep 30"],capture_output=True,text=True).stdout.strip() or "none")
PY
```

## 结论 / Action Items

**一句话**：当前 shell tool 是个 happy-path 薄封装；对照 Claude Code 缺了"进程树管理 + 可控超时 + 后台化 + 稳健平台解析"四块，其中**超时不杀进程树**直接解释了 mano-cua 的 timeout 残留问题。

按性价比排序的修复建议：

- [ ] **P0 超时杀进程树**：spawn 用 `start_new_session=True`(POSIX,自成进程组)/Windows `CREATE_NEW_PROCESS_GROUP`，改用 `subprocess.Popen` + 自己计时，超时对**进程组**发信号(`os.killpg`)；或引入等价 tree-kill。同步修 kronos 的 `predict.py`。
- [ ] **P0 可控超时**：shell schema 加可选 `timeout` 入参（默认抬到 120s，上限 600s，env 可覆盖），tool description 告诉模型"长任务可加大 timeout"。对齐 `timeouts.ts`。
- [ ] **P1 后台执行**：加 `run_in_background` + 超时自动转后台 + task id 轮询。mano-cua 这类长任务的正解。（工程量较大，可在 server 已有的后台任务机制上做。）
- [ ] **P1 Windows shell 解析**：用 PATH 系统性探测(不止 3 个硬编码路径)；**找不到 bash 不要退回 cmd.exe，直接报清晰错误**（避免 POSIX 命令在 cmd 下全错的静默灾难）。
- [ ] **P2 平台兼容修补**：至少补 `2>nul` 重写 + cwd 用绝对路径；端侧上线前评估是否需要环境 source。
- [ ] （可选）评估**是否值得引入 PowerShell provider**——但 `run-on-stick.md` 实测 35B 出 bash 远比 PowerShell 可靠，结论仍是"统一走 bash"，所以重点是**把 bash 在 Windows 上找稳**，而非加 PowerShell。

> 注：我们当初"统一走 bash"的方向本身没错（对齐了 Claude Code 默认 bash + 模型更会写 bash），问题出在**执行引擎太薄**——超时/进程/平台探测这些 Claude Code 用一个专门模块解决的事，我们用一行 `subprocess.run` 带过了。
