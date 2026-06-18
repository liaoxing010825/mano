# 最小 setup 依赖分析 — 一条命令装、一个脚本起

- **Date**: 2026-06-18 GMT+8
- **Author**: Claude (结对 @mlamp)
- **Machine**: DESKTOP-7AEHFER (Windows 11, 后摩 M50)
- **Status**: 分析。给出"最小必装集 + 分层 + 安装建议"。**2026-06-18 二次澄清 scope 后追加「scope 收窄 + curl 分层」一节(见文末),它修正了首版的两点前提:(1) prod 是纯端侧——cloud backend / mock wind+kronos 都要删;(2) agent 要跨平台 Win+Mac,Win 端侧=后摩,Mac 端侧大概率=MLX/GGUF。读"安装建议"前先读那节。**
- **Related**:
  - 前作 [2026-06-11-unified-setup-design.md](2026-06-11-unified-setup-design.md) —— 宽泛的分发模型（L1 网页 one-liner / L2 编排 / L3 取物料）。**本文不重复那篇**，聚焦更窄的问题：**到底最少装哪些、什么能延后**，给一键脚本一个精确的依赖边界。
  - 依赖来源：`config.py`、`tools/shell_tool.py`、各 `skills/*/scripts`、`asr/asr_daemon.py`。

## 问题

当前在新机器跑起来要趟：算力棒+驱动+SDK+.hmm+tokenizer+推理层+agent 代码+依赖+模型 daemon+网页+ASR daemon。**作为产品不合格。** 目标：
- 安装：尽量一条 `curl`/`irm` 命令装齐"必需"。
- 启动：一个脚本起全部进程。
- 依赖原则（用户给定）：**skill 的依赖不在 setup 装**（运行时按需），但**核心代码（tool 等）的依赖必须 setup 装**。

硬件（算力棒/连接）本轮不管。

## 实测结论：核心其实极轻（这是最重要的发现）

逐文件查了主进程的真实 import，结论反直觉地干净：

| 层 | 第三方依赖 | 证据 |
|---|---|---|
| **server.py（网页后端）** | **无 web 框架** —— 纯 stdlib `http.server.ThreadingHTTPServer` | server.py:24,262,876 |
| **agent.py（核心循环）** | **只有 `openai`**（httpx 随 openai 一起来） | 仅 `from openai import OpenAI` + `import httpx` |
| **tools/*.py（工具层）** | **纯 stdlib**（含 view_image：base64+磁盘读，无 PIL/numpy） | tools 层无第三方 import |
| **psutil** | **可选**（只 `--restart` 杀旧进程用；缺了端口幂等降级、不崩） | server.py:788-794 |

> 也就是说：**cloud 档的整个 agent，第三方依赖就是 `openai` 一个包。** 主进程刻意不带 torch/pandas/fastapi——这是之前架构定的，现在成了 setup 极简的红利。

## 依赖分层（按"何时装"）

### A. 必装（setup 时，缺了核心不工作）

| 项 | 为什么核心 | 获取 | 体量 |
|---|---|---|---|
| **Python 运行时** | 跑 agent/server。新 Win 机默认没有（且 `python3` 是 MS Store 别名坑） | 嵌入式 Python 或 winget | ~30MB |
| **`openai`** | agent 唯一的主进程第三方依赖 | `pip install openai` | 小 |
| **bash**（Git for Windows 的 bash.exe） | **所有** tool 描述/SKILL.md/模型命令都是 bash 方言，无 cmd 退路 | portable git / Git for Windows | ~50–250MB |
| **`uv`** | shell 工具跑 skill 全用 `uv run --script`（8/8 skill）。uv 在 = skill 能自己装依赖；uv 不在 = 所有 skill 调用挂掉 | 官方单文件二进制 `irm astral.sh/uv/install.ps1` | ~30MB 单文件 |
| **agent 代码** | 本体 | 发行包 | 小 |

→ **必装集 = Python + openai + bash + uv + 代码。全部加起来 ~100–300MB，分钟级。** 这是 cloud 档可跑的全部。

关键洞察:**`uv` 是"延后 skill 依赖"的使能器**——正因为装了 uv,pdf/docx/excel/ppt 这些 skill 的 pypdf/python-docx/openpyxl 才可以**不在 setup 装**,首次用到时 `uv run` 自动拉。这正好满足你"skill 依赖不在 setup 装"的诉求,且**零额外机制**(uv 的 PEP723 天然支持)。

### B. 延后/按需（不进 setup 必装）

| 项 | 何时装 | 机制 |
|---|---|---|
| **各 skill 的库**（pypdf/python-docx/openpyxl/python-pptx…） | 该 skill 首次被调用 | `uv run` 读 SKILL.md 脚本顶部 PEP723 `dependencies`，自动装并缓存 |
| **Everything `es`**（file-search 文件名后端，Windows） | file-search 首次用 / 或 setup 可选档 | 单文件，可 winget；缺了 file-search 的 name 模式不可用（content 走 grep 仍可） |

### C. 端侧大档（`backend=stick` 才需要，cloud 档完全不要）

| 项 | 体量 | 备注 |
|---|---|---|
| **35B .hmm 模型** | ~21GB | 最大头；需进度条+续传，或随硬件预置 |
| **248K tokenizer** | 小 | 线上仅剩 151K，必须走存档 |
| **tcim_lite + 驱动/固件** | 中；tcim 需 MSVC 现编译 | 能否预编译 wheel 免 MSVC 待评估 |
| **模型 daemon** | — | 进程，启动脚本拉起 |

### D. 可选增强档（缺了核心仍可用）

| 项 | 启用 | 依赖 | 缺了 |
|---|---|---|---|
| **ASR**（语音输入） | 麦克风转写 | torch(CPU)+funasr+Mano-ASR-0.8B 权重+ffmpeg | 文字输入照常 |
| **Kronos**（量化） | 真实量化信号 | torch(CPU)+轻库+权重(~110MB) | mock 信号 |

> ASR/Kronos 都是**独立进程/子进程**,带 torch,重。绝不能进"必装"——否则一个想试 cloud 文字版的用户被迫等 torch+权重。

## 安装建议

### 分档,默认最轻
```
setup --profile cloud   # 默认:Python+openai+bash+uv+代码。~分钟级,立即能用(连网关)
setup --profile stick   # cloud 全部 + 21GB 模型 + tcim + 驱动检测
setup --with-asr        # 叠加语音
setup --with-kronos     # 叠加量化
```
**默认 cloud**:让用户最快看到东西在动,21GB 不挡首步;端侧作为"第二步升级"。

### 一条命令(对外)
```powershell
irm https://<域名>/install.ps1 | iex
```
唯一职责是 bootstrap:① 装嵌入式 Python(不能假设已有)→ ② 拉发行包 → ③ 调内部编排装 openai/bash/uv → ④ 跑 smoke test。**入口不能是 `python setup.py`**(新机没 Python)。

### 一个启动脚本
`start.ps1` 幂等拉起需要的进程(都已有端口幂等保护可复用):
- cloud 档:只起 **8800 web**(纯 stdlib,秒级)
- stick 档:先起 **8000 模型 daemon**(等 /health)→ 再起 8800
- ASR:**不主动起**——8800 已实现"按需 spawn + 空闲自退",启动脚本不用管

### skill 依赖:确认走 uv,不进 setup（满足你的诉求）
- 已是现状:8 个 skill 的 SKILL.md 全部 `uv run --script`,依赖在脚本顶部 PEP723 声明。
- **setup 只需保证 `uv` 在**;skill 库首次调用时 uv 自动装。零额外工作。
- 唯一要补:确保 setup 装了 uv 后,shell 子进程 PATH 能看到它(同 7z/es 的 PATH 问题)。

## 最小必装集(一句话)

> **Python + `openai` + bash + `uv` + agent 代码** —— 约 100–300MB、分钟级,装完 cloud 档即可用。
> 其余全部分层延后:skill 库走 uv 按需;端侧 21GB 模型是 stick 专属档;ASR/Kronos 是可选增强档。

核心红利:**主进程只依赖 openai 一个包、server 是纯 stdlib**,所以"必装"天然就很小;`uv` 一装,skill 依赖全可延后——你的两条诉求(核心装、skill 延后)在当前架构下几乎免费满足。

## Action Items / 待定
- [ ] 定 `setup`/`start` 的最终形态(接前作的 L1/L2/L3)。
- [ ] 嵌入式 Python 的打包方式(bootstrap 第一步)。
- [ ] bash 的 provision(当前是"报错让用户装",应改为装 portable git bash)。
- [ ] uv 装后写进 shell 子进程 PATH(对齐 7z/es 的 PATH 处理)。
- [ ] stick 档的 21GB 交付(下载管理 vs 硬件预置)+ tcim 免 MSVC 可行性。
- [ ] es 归入 B(file-search 首用)还是默认装(它让 name 搜可用)——小决策。

---

## ⚠️ Scope 收窄 + curl 分层（2026-06-18 二次澄清，最重要的一节）

首版默认了 cloud 档存在、且未考虑 Mac。澄清后两点变化，直接改结论：

1. **prod 是纯端侧。** cloud backend 要删；mock wind / mock kronos 是开发脚手架，prod 删。
2. **agent 要跨平台 Win + Mac。** 端侧推理后端按平台不同：
   - **Win**：后摩 M50（驱动 + sdk + tcim + .hmm）。
   - **Mac**（之后）：大概率 **MLX 或 GGUF**，在 Mac 本地直接跑。

### 关键架构事实（已核实，决定整个分层）

`agent` 与后端的耦合 **= 纯 `base_url` 指向一个 OpenAI 兼容的 `/v1` 服务**（config.py:82 `BASE_URL`；agent.py:54 `OpenAI(base_url=...)`）。agent.py 里**无任何 houmo/tcim/.hmm 特有调用**——它就是个 OpenAI client。

→ **agent 本体完全平台无关。** Win 的后摩 daemon(8000) 和 Mac 的 MLX/GGUF daemon，只要都暴露 OpenAI 兼容 `/v1`，agent 一行 `base_url` 切换、代码零改。系统天然分两层：

| 层 | 内容 | 平台 |
|---|---|---|
| **跨平台核心** | agent 代码 + 依赖（openai/uv/bash） | Win + Mac **同构** |
| **平台推理后端** | Win=后摩(驱动/sdk/tcim/.hmm)；Mac=MLX/GGUF | 平台**专属** |

### 决策：curl 分两条，沿"核心 ↔ 平台推理层"这条缝切

**不要把后摩驱动/sdk/模型塞进核心那条 curl。** 分两条命令：

```
# 第 1 条:跨平台核心(Win/Mac 都跑,内容几乎一样)
curl -fsSL https://<域名>/install.sh | sh     # mac
irm https://<域名>/install.ps1 | iex          # win
#   → 运行时 + agent 代码 + openai + uv + bash(win)。~分钟级。

# 第 2 条:平台推理后端(平台分叉)
mano install-backend houmo    # win:驱动+sdk+tcim+.hmm
mano install-backend mlx      # mac:mlx + gguf 权重
```

**为什么分两条（每条理由都对应一条真实的缝）**：

| 理由 | 说明 |
|---|---|
| 量级天差 | 核心 ~100–300MB 分钟级；后摩 .hmm **21GB**。混一条 = 试用被 21GB 拖死，失败从头 |
| 失败域不同 | 核心装失败 vs 21GB 下载中断是两种失败；分开 = 各自重试/续传，不连坐 |
| 平台分叉只在第 2 条 | 第 1 条两平台几乎同构；后摩 vs MLX 的差异全在第 2 条。一条大 curl 会塞满 if win/mac，脆 |
| 硬件/提权只在第 2 条 | 后摩要算力棒在场、驱动装 Program Files 可能需管理员/重启、tcim 可能需 MSVC。隔离在第 2 条，核心层保持无提权丝滑 |

### 后摩那条内部再分两步（但对用户仍是单命令）

```
mano install-backend houmo
  ├─ 步1:驱动 + sdk + tcim   (运行时,~百MB,可能需提权/MSVC 编译)
  └─ 步2:.hmm + tokenizer    (21GB,进度条 + 断点续传)
```
理由：运行时（小、需提权/编译）与模型权重（巨大、纯下载）是**两种失败模式**，脚本内部分两个幂等步各自可重试；但对用户是**一条命令**，不背"先驱动后模型"的手册。这正是前作"取物料层 + 编排层"——裸 curl 拉物料，瘦脚本编排包着它。

### 一张图

```
┌─ 跨平台核心(curl/irm 一条,Win/Mac 同构)──────────┐
│  运行时 · agent 代码 · openai · uv · bash(win)      │  ~分钟级
└──────────────────────────────────────────────────┘
                    ↓ 装完(还没有"大脑")
┌─ 平台推理后端(第二条命令,平台分叉)────────────────┐
│  win:  mano install-backend houmo                   │
│        └ 编排: 驱动+sdk+tcim(步1) → .hmm 21GB(步2)   │  断点续传
│  mac:  mano install-backend mlx                     │
│        └ mlx + gguf 权重                             │
└──────────────────────────────────────────────────┘
```

### 对 prod 清理的连带项（纯端侧后要删/改）
- **删 cloud backend**：config.py 的 `BACKENDS["cloud"]`、默认档逻辑；端侧成唯一档（Win→houmo / Mac→mlx）。
- **删 mock wind + mock kronos**：开发脚手架。wind/kronos skill 若 prod 保留，需接真实数据源（否则一并删）。
- **backend 选择从"cloud/stick"变成"按平台自动选端侧后端"**：Win 默认指向后摩 daemon，Mac 默认指向 MLX daemon——仍只是换 `base_url`。

### 一句话
**核心一条 curl（跨平台同构）+ 平台推理后端各一条；后摩那条内部再分"运行时 / 21GB 权重"两个幂等步，对用户仍是单命令。** 切分沿"平台无关↔专属、轻↔重、纯下载↔需提权"——这几条缝恰好重合。agent 是 OpenAI-client、与后端只靠 base_url 解耦，是这套分层能成立的根基。

### 待定（本节新增）
- [ ] Mac MLX/GGUF 那条 daemon 的形态：谁提供 OpenAI 兼容 `/v1`（mlx_lm.server？llama.cpp server？）+ 权重交付。
- [ ] 后摩驱动的提权/重启在 install.ps1 里怎么优雅处理（UAC 一次性提权 vs 引导）。
- [ ] `mano` 这个 CLI 入口本身怎么来（核心那条 curl 装的一部分）。

