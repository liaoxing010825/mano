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

我们一个都没处理——目前 mac 上没踩到，**Windows 端侧上线必然踩**。具体待办 + 真机测试清单见文末"Windows 适配清单"（含 Claude Code 用 system prompt `<env>` 块告知平台差异这一关键机制）。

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

- [x] **P0 超时杀进程树**（已做，commit `3099dc7`）：spawn 用 `start_new_session=True`(POSIX)/Windows `CREATE_NEW_PROCESS_GROUP`，`subprocess.Popen` + `communicate(timeout=)`，超时对**进程组**发信号(`os.killpg` SIGTERM→3s→SIGKILL；Windows `taskkill /F /T`)。同步修了 kronos 的 `predict.py`。
- [x] **P0 可控超时**（已做，commit `3099dc7`）：shell schema 加可选 `timeout` 入参（默认 120s、上限 600s、env 可覆盖），description 告诉模型"长任务可加大 timeout"。
- [x] **P1 Windows shell 解析**（已做，commit `3099dc7`）：`_find_bash()` PATH 优先(`shutil.which`)+ 扩展 git-bash 候选；**找不到 bash 不退 cmd.exe，直接报清晰错误**。逃生舱 `AGENT_SHELL`（对齐 CC 的 `CLAUDE_CODE_SHELL`）。
- [ ] **P1 后台执行**：加 `run_in_background` + 超时自动转后台 + task id 轮询。mano-cua 这类长任务的正解。（工程量较大，需在同步 agent loop 上加 task 机制——架构分歧待定。）
- [x] **P2 平台差异告知 + Win 语法兜底**（已做，2026-06-11，本地未提交）：`prompts.py` 加 Windows-only `<env>` 平台块（`os.name=='nt'` 才注入；按本机实测把**正斜杠路径**放第一位、`/dev/null` 第二位）；`shell_tool.py` 加 `_rewrite_windows_redirects`（`2>nul`/`>nul`/`1>nul` → `/dev/null`，仅 Windows，**不碰反斜杠**——会误伤正则/sed 转义，那个交给 prompt）。
- [x] **P0+ 进程树杀灭升级为 Job Object**（已做，2026-06-11，本地未提交）：真机发现原 `taskkill /F /T` 杀不掉 bash detach 的 `&` 后台 job（见清单第 5 项）。改用 Windows **Job Object**（`CreateJobObjectW` + `SetInformationJobObject` KILL_ON_JOB_CLOSE + `AssignProcessToJobObject` + `TerminateJobObject`），把 bash 装进内核容器整体杀，detach 的后台进程也收掉。taskkill 降为 Job 创建失败时的 fallback。POSIX 的 `os.killpg` 分支不变。真机验证 `sleep 90 & ... wait` timeout 后 0 孤儿。
- [x] **附带：python/python3 名字解析 + 强制 UTF-8**（已做，2026-06-11，本地未提交）：`shell_tool._shell_env()`（memoized）给子进程注入 `PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8`，并前置一个 shim 目录（`~/.mano-alto/shims/` 下的 `python`/`python3` exec-wrapper → 真解释器），治本笔记 P2-§87 担心的"`python3` 在 Windows 命中 MS Store 别名 / 默认 PATH 找不到"。**uv 不做 shim**（赝品会把"没装"伪装成下游崩溃）——归 setup 安装。
- [ ] （可选）评估**是否值得引入 PowerShell provider**——但 `run-on-stick.md` 实测 35B 出 bash 远比 PowerShell 可靠，结论仍是"统一走 bash"，所以重点是**把 bash 在 Windows 上找稳**，而非加 PowerShell。

> 注：我们当初"统一走 bash"的方向本身没错（对齐了 Claude Code 默认 bash + 模型更会写 bash），问题出在**执行引擎太薄**——超时/进程/平台探测这些 Claude Code 用一个专门模块解决的事，我们用一行 `subprocess.run` 带过了。

## Windows 适配清单（P2，给 Windows 端动手 + 测试）

### 关键机制：即便都走 bash，平台差异靠 system prompt 告知模型

源码确认（`constants/prompts.ts:640,739`）：Claude Code 在系统提示里注入一个 `<env>` 块，并对 Windows 给**专门的 shell 语法提示**：
```
<env>
Working directory: <cwd>
Platform: win32
Shell: bash (use Unix shell syntax, not Windows — e.g., /dev/null not NUL, forward slashes in paths)
OS Version: Windows 11 Pro ...
</env>
```
即"走的是 git-bash，但 git-bash 下仍有 Windows 坑（`NUL`、反斜杠路径等），所以**显式告诉模型用 Unix 语法**"。再加代码层兜底（`rewriteWindowsNullRedirect`：模型万一写 `2>nul` 就改写，否则 git-bash 会创建名为 `nul` 的文件搞坏 git，见 anthropics/claude-code#4928）。

**我们现状**：`prompts.py` 的 system prompt **没有任何平台/shell 提示**，也没有 `2>nul` 兜底。mac 上不触发；Windows 端侧上线，模型可能写出 Windows 式语法导致命令失败或脏文件。

### Windows 上要做 + 测的清单

> bash 发现 / 找不到报错（P1）已在 commit `3099dc7` 落地，下面是 Windows 真机上**待补 + 待验**的项。改动主要落在 `prompts.py`（平台块）与 `tools/shell_tool.py`（语法兜底）。

1. **bash 发现（验证已落地的 P1）**
   - 装 Git for Windows 后，确认 `where.exe bash` 能命中；`config._find_bash()` 应返回该 `bash.exe`。
   - 测"找不到"路径：临时把 git 移出 PATH（或 `AGENT_SHELL=` 指一个不存在的路径），确认 shell tool 返回**清晰错误**而非退 cmd.exe。
   - 非标准安装：`AGENT_SHELL=D:\path\to\bash.exe` 能覆盖。
   - 路径含空格（`C:\Program Files\Git\...`）：因为我们用 `[bash, "-c", cmd]`（非 `shell=True`），应正常——实测确认。

2. **平台块进 system prompt（待补，core）**
   - 在 `prompts.py` 注入一个 `<env>` 块，含 `Platform`、`Shell`，**Windows 时附 "use Unix shell syntax, not Windows — /dev/null not NUL, forward slashes" 提示**。
   - 测：Windows 上发一个会诱发 Windows 语法的任务（如"把输出丢弃"），看模型是否用 `2>/dev/null` 而非 `2>nul`。

3. **CMD 式语法兜底（✅ 已做 2026-06-11）**
   - 补了 `rewriteWindowsNullRedirect` 等价：`shell_tool._rewrite_windows_redirects` 把 `2>nul`/`>nul`/`1>nul` → `…>/dev/null`，仅 Windows。**反斜杠路径不自动重写**（`\` 在 bash 正则/sed 里合法，盲改会毁命令）——交给 `<env>` 平台块提示。
   - 验证：`echo hello 2>nul` 过 shell tool 后 `ls -1 | grep -x nul` 为空，cwd 无脏 `nul` 文件。**注意**：判定要用 `ls`/`test`，**不能用 Python `os.path.exists('…/nul')`**——`nul` 是 Windows 保留设备名，`os.path.exists` 永远返回 True（踩过这个误报坑）。

4. **编码 / locale（已修，回归确认）**
   - 中文 Windows（GBK 控制台）：`run-on-stick.md` 记过——我们已 `encoding="utf-8", errors="replace"`，并在 `_shell_env()` 注入 `PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8`。已回归：读中文 `fundamentals.json` 正常，不返回 `(no output)`。

5. **进程树杀灭（✅ 已做 2026-06-11，升级为 Job Object）**
   - mac 上用 `os.killpg` 已验证无孤儿。**Windows 原 `taskkill /F /T` 真机验证失败**：前台子进程（`sleep 99`）被清，但 bash 的 `&` 后台 job（`sleep 99 & ... wait`）杀不掉——git-bash job control 让其 detach，不在 bash 的 Windows 进程树里，`/T`（按父子树）够不着。
   - **修复**：Windows 端改用 **Job Object**（`CreateJobObjectW` + `SetInformationJobObject` KILL_ON_JOB_CLOSE + `AssignProcessToJobObject` + `TerminateJobObject`）。bash 装进内核 job 容器，它 spawn 的一切（含 detach 后台进程）都在 job 里，整体终止。`taskkill` 降为 job 创建失败时的 fallback。POSIX `os.killpg` 分支不变。
   - 真机验证：`tool_shell({'command':'sleep 90 & echo s; wait','timeout':3})` 后 `ps -W | grep sleep` 计数 before==after==0，**0 孤儿**。

6. **cwd / 路径**
   - 我们 cwd 固定 `data/`，命令用相对路径。Windows 上确认相对路径在 git-bash 下解析正常（git-bash 用 POSIX 风格路径）；如有 Node 式绝对路径需求再评估 POSIX/原生双轨（CC 的 `windowsPathToPosixPath`），当前 Python 侧用 `os.path` 应已兼容。

### 复现/验证命令（Windows，git-bash 或 PowerShell 里跑 python）
```powershell
# 1. bash 发现
where.exe bash
python -c "import config; print(config.SHELL_EXECUTABLE)"
# 2. 找不到 → 报错(不退 cmd)
$env:AGENT_SHELL="C:\nonexistent\bash.exe"; python -c "from tools import shell_tool as s; print(s.tool_shell({'command':'ls'})[:80])"; Remove-Item Env:AGENT_SHELL
# 3. 进程树杀灭(真机)
python -c "from tools import shell_tool as s; print(s.tool_shell({'command':'sleep 99 & echo started; wait','timeout':3}))"
tasklist | findstr sleep   # 应为空
# 4. 编码:读中文 CSV
python -c "from tools import dispatch; print(dispatch('shell',{'command':'head -2 wind/market/600519_SH_daily.csv'}))"
```

