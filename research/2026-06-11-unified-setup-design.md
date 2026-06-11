# 统一 setup 设计 — 端侧一键部署的依赖清单与方案选型

- **Date**: 2026-06-11 GMT+8
- **Author**: Claude (结对 @mlamp)
- **Machine**: DESKTOP-7AEHFER (Windows 11, 后摩 M50 算力棒)
- **Status**: draft（开题 + 清单 + 方案选型；**分发模型已重定位为"网页 + one-liner 给非程序员"，见下方同名章节——读"方案选型"前先读那节，它修正了"用户能跑 setup.py"的前提**；三个产品决策待定，产品形态确定后再选）
- **Related**:
  - OQ-D「统一的 setup 策略」([OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) #12) —— 本文是它的展开
  - 现有局部 setup：`skills/kronos/scripts/setup.py`（kronos 一条龙，可作模板）
  - 依赖路径来源：`config.py`（SHELL_*/KRONOS_*/ASR_*）、[run-on-stick.md](run-on-stick.md)
  - 相关决策：shell 鲁棒性哲学见 [2026-06-10-shell-tool-investigation.md](2026-06-10-shell-tool-investigation.md)

## 背景 / 动机

当前各组件 setup **各自为政**，用户视角太碎（OQ-D 原话）：
- kronos 有 `setup.py`（查 torch → pip 轻依赖 → HF 下权重 → smoke test）；
- ASR 靠 `config.py` 运行时探测 + 手动 winget 装 ffmpeg；
- 35B daemon 要手动解压 .hmm + 配 248K tokenizer + 编译 tcim_lite（需 MSVC）；
- bash 现在「找不到就报错让用户自己装 Git for Windows」；
- python3 名字/编码问题靠 shell tool 的 shim 兜（已落地）。

一个新用户要让 agent 跑起来，得手动趟完上面每一条。**目标：一条命令（或一个分步引导）检测缺什么、装什么、配什么路径，落到 config，跑通 smoke test。** 最重要的诉求是**丝滑**——零手册、零"为什么又报错"。

### 核心设计原则（承接 shell-tool-investigation 的哲学）

这次 shell 鲁棒性讨论确立了一套「东西该怎么到位」的分类，setup 直接复用：

| 问题类型 | 解法 | 例子 |
|---|---|---|
| **缺工具**（required/optional） | **setup 安装**（provision） | bash, uv, 35B 模型, ffmpeg |
| **名字病**（装了但名字解析错，且无法干净 provision） | 忠实 shim | `python3` → 真解释器 |
| **写错方言**（模型命令写法不稳） | prompt 教 + benchmark 验，**不做翻译层** | `2>nul`、反斜杠路径 |

setup 只负责第一类。**不为缺失工具造赝品**（如不装真 uv 而做个跳过依赖的假 uv —— 会把"没装"伪装成下游崩溃）。

---

## 依赖清单（基于代码实测，非记忆）

### REQUIRED（缺了 agent 根本不工作）

| 依赖 | 为什么必需 | 检测点 | 获取方式 | 体量/备注 |
|---|---|---|---|---|
| **bash**（Git for Windows） | 所有 tool desc / SKILL.md / 模型命令都是 bash 方言；无 bash 无 cmd.exe 退路（已刻意移除） | `config._find_bash()` | 装 Git for Windows，或 portable git 的 `bash.exe` | ~50–250MB。**当前是"报错让用户装"，应改为 provision** |
| **Python 解释器 + openai** | agent 主进程；依赖仅 `openai`（无 torch/pandas） | `import openai` | 假设已有 Python（跑 setup 本身就要）；`pip install openai` | 极小 |
| **python/python3 名字 + UTF-8** | Windows 上 `python3` 命中 MS Store 别名；中文 JSON 撞 GBK | shell tool 的 `_shell_env()` + shim | **已落地**（shim + PYTHONUTF8），非 setup 职责 | 已闭环 |
| **35B 模型（.hmm）+ 248K tokenizer** | `backend=stick` 的大脑；tokenizer 必须 248K 否则乱码 | daemon 启动 `/health` | 从后摩资源站下 .hmm；tokenizer 走存档（线上仅剩 151K，见 houmo-35b 记忆） | .hmm ~21GB；**最大头，最影响丝滑** |
| **tcim_lite + 驱动/固件 v1.3** | 跑 .hmm 的 runtime | daemon import | SDK 现编译（**需 MSVC**），驱动装 Program Files | MSVC 是重依赖，能否免编译预打包待评估 |

> 注：`cloud` backend 只需 Python+openai+网关 key，**不需要 35B/tcim/驱动**。所以 setup 应**按 backend 分档**：cloud 档极轻，stick 档才拉全套端侧依赖。

### OPTIONAL（增强功能，缺了核心仍可用）

| 依赖 | 启用什么 | 检测点 | 获取方式 | 缺了的降级 |
|---|---|---|---|---|
| **torch (CPU)** | kronos 真实量化（否则只有 mock 信号） | `setup.py` step A | `pip install torch`（CPU wheel） | `QUANT_MODE=mock`，编排可测 |
| **Kronos 轻依赖 + 权重** | 同上 | kronos `setup.py` B/C/D | pip + HF `snapshot_download`（~110MB，MIT） | 同上 |
| **Mano-ASR-0.8B + funasr** | 语音输入 | `config.ASR_MODEL_DIR` 存在 | 下模型权重 + `pip install funasr` | 文字输入照常 |
| **ffmpeg** | ASR 解浏览器 webm/opus | `config._find_ffmpeg_dir()` | winget `Gyan.FFmpeg`，或拉 static build | 无语音；有则转写可用 |
| **uv** | PEP723 skill 依赖自动装（SKILL.md 用 `uv run`） | `command -v uv` | 单文件静态二进制（见下） | 端侧 skill 调用挂在 `uv run` 前缀——**这正是该 provision 的理由** |
| **MSVC build tools** | 现编译 tcim_lite | tcim import | VS Build Tools | 若提供预编译 wheel 可免 |

### 已闭环（不需要 setup 处理，列出防重复造轮子）
- python/python3 shim + UTF-8 env（shell_tool）
- bash 探测 + 找不到清晰报错（config，**provision 后此报错降为安全网**）
- Job Object tree-kill、可控 timeout、2>nul rewrite 取舍（shell-tool-investigation）

---

## 方案选型

> ⚠️ **这一节假设"用户能跑 `setup.py`"——该前提已被下方「分发模型重新定位」推翻。** 非程序员用户拿到的是网页 + 一行命令，不接触源码。下面的 curl/setup.py 两层分析**仍然有效，但降为 L2/L3 的内部实现**；真正的用户入口是 L1 的 one-liner。先读「分发模型重新定位」再看这里。

把 setup 拆成**两层**看，能避免"一个工具想干所有事"：

1. **取物料层**（download）：把单个二进制/权重拉下来。
2. **编排层**（orchestrate）：检测已装→跳过、pip install、配路径写 config、跑 smoke test、按 backend 分档。

### 关于 curl（用户提议）—— 评估

**curl 适合取物料层，不适合编排层。** 它的甜区正是 required/optional 里那批**单文件静态二进制**：
- `uv`：官方就是 `curl -LsSf https://astral.sh/uv/install.sh | sh`（Win 有 `.ps1` 等价）——单文件、离线可跑、无依赖，**curl 拉它是最优解**。
- `ffmpeg` static build、portable git 的 bash、Kronos 权重（其实是 HF API，但本质也是 HTTP GET）。

但 curl **做不了编排**：不能判断"已装就跳过"、不能 `pip install`、不能跑 import smoke test、不能按 backend 分档、不能把探测到的路径写回 config。硬用 curl 串这些 = 一堆脆弱的 shell 胶水。

→ **结论：curl 当"取物料"的执行器，外面套一个瘦编排脚本。** 不是二选一。

### 三个候选编排方案

| 方案 | 形态 | 优点 | 缺点 | 丝滑度 |
|---|---|---|---|---|
| **A. 单 `setup.py --all`**（推荐） | Python 脚本编排，内部按需 `curl`/`pip`/`snapshot_download` | 跑 setup 必有 Python（零额外前置）；复用 kronos setup.py 成熟模式（幂等/跳过/smoke test）；跨平台一份代码；能写 config、分 backend 档 | bash/python 本身得先有（但这是跑任何东西的地板） | 高：`python setup.py --backend stick` 一句到底 |
| **B. curl one-liner bootstrap** | `curl … \| python -` 先拉 bootstrap，再跑 A | 极简首步，贴合"丝滑"直觉 | 远程执行脚本的信任/安全；本质还是落到 A | 首步最丝滑，实质=A |
| **C. 纯 shell 脚本**（install.ps1 / .sh） | 平台各一份 | 不依赖 Python 先在场 | 两份代码易漂移；幂等/smoke test 用 shell 写很笨；正是 OQ-D 想终结的碎片化 | 中，维护差 |

### 倾向：A 为主，B 作糖衣

- **A** 做编排核心：`setup.py` 分 `--backend cloud|stick`、`--with-asr`、`--with-kronos` 等档位；每个组件一个幂等 step（探测→缺则装→配 config→smoke test），完全照 `kronos/scripts/setup.py` 的 `step_a/b/c/d` 体例扩展。
- **curl** 在 A 内部作为"取单文件二进制"的手段（uv/ffmpeg/portable-bash）。
- **B**（curl bootstrap one-liner）作为**对外的丝滑入口**：README 给一行 `curl ... | python -`，背后就是拉 repo + 跑 A。安全顾虑用固定 URL + 可选校验和缓解。
- **不选 C**：双份 shell 脚本会重蹈 OQ-D 的碎片化。

### 丝滑的关键细节（无论哪个方案）
- **幂等**：每步先探测，已装/已下就跳过（kronos setup 已是此模式）。可反复跑。
- **分档**：cloud 档秒级完成（只 openai+key）；stick 档才拉 21GB .hmm —— 别让试 cloud 的人等模型下载。
- **进度可见**：21GB .hmm 必须有进度条 + 断点续传（HF/`snapshot_download` 自带；curl 用 `-C -`）。
- **配置落地**：探测到的路径（bash/ffmpeg/模型目录）写进 config 或 `~/.mano-alto/`，下次免重探。
- **失败诚实**：装不上就清楚说"缺 X，手动 `…`"，**绝不静默降级或造赝品**（承接 shell 哲学）。
- **安全网保留**：provision 后，运行时的"找不到 bash/ffmpeg"探测与报错**不删**——setup 可能被跳过或事后环境被改。

---

## ⚠️ 分发模型重新定位（2026-06-11，最重要的一节）

**上面"方案选型"默认了一个错误前提：用户能 clone 源码、能跑 `python setup.py`。实际不成立。**

产品真实定位：
- **用户多半不是程序员**，不会接触命令行 / 源码。
- **不会把源码直接暴露给用户**（源码是黑盒）。
- 用户拿到的是**一个网页 + 一行安装指令**，点了就装好。

这把 setup 从"开发环境 setup"变成"**做一个 Windows 应用的分发/安装器**"。几个连锁后果：

1. **one-liner 必须自包含，不能假设 Python 已存在。** 非程序员的 Windows 机器默认没 Python（且 `python3` 就是我们一直在斗的 MS Store 别名）。所以对外那行**不可能是** `python setup.py`。Windows 上唯一能假设开箱即用的解释器是 **PowerShell**（每台 Win10/11 都有），所以入口几乎注定是：
   ```powershell
   irm https://<域名>/install.ps1 | iex
   ```
   （`irm` = Invoke-RestMethod，PowerShell 原生，等价 curl 管道。）这行的唯一职责是 **bootstrap**：把后续一切拉下来——**包括 Python 运行时本身**。

2. **原 `setup.py` 没废，但降级为内部实现（L2 编排），不再是用户入口。** 外面必须再包一层"用户拿得到、零预装就能起步"的 bootstrap。

3. **分发其实是三层**（原稿只写了两层）：

   | 层 | 是什么 | 谁面对 |
   |---|---|---|
   | **L1 分发入口** | 网页 + 一行 `irm …install.ps1 \| iex` | **非程序员用户**（新增层） |
   | **L2 bootstrap + 编排** | install.ps1：装运行时、拉发行包、配置、建服务/快捷方式（内部可调原 setup.py 逻辑） | 用户无感 |
   | **L3 取物料** | curl/HTTP 拉二进制、模型、权重（curl 甜区仍在这层） | 用户无感 |

   → curl/irm 的直觉完全正确，它就是 **L1 那一行的本体**；原稿的 setup.py 编排是 **L2**；取物料是 **L3**。

### 待定产品决策（产品形态完全确定后再选，现在只记录）

这三个决策决定 L2 具体长什么样，**互相耦合**，需一起定：

1. **产物形态**（install.ps1 背后到底装什么）：
   - (a) **自带运行时的发行包**：agent 源码（混淆/字节码）+ 嵌入式 Python + 依赖打成一个包，解压到固定目录。零预装、源码黑盒——最贴合"非程序员 + 不暴露源码"。
   - (b) **标准 Windows 安装器**（NSIS/Inno/MSIX + winget）：双击装、开始菜单图标。最像正常软件，但 one-liner 味弱。
   - (c) **irm 拉脚本 + 在线装**：现装嵌入式 Python、pip 依赖、拉源码。最接近 one-liner，但"不暴露源码"要靠字节码/打包额外处理。

2. **首装默认档**：
   - (a) **cloud 先跑起来**：默认装 cloud 档（轻、连网关、秒级可用），本地 35B 作为之后"升级到端侧"的可选第二步。用户最快看到东西在动，21GB 不挡首步。
   - (b) **直接装端侧全套**：one-liner 就拉 21GB .hmm + 驱动 + tcim。一步到位真端侧，但首装很久 + 必须有算力棒。
   - (c) **装时让用户选** cloud / 端侧。

3. **21GB 端侧模型怎么交付**：
   - (a) **安装器内置下载管理**（进度条 / 断点续传 / 磁盘预检）。体验最好，工程量最大。
   - (b) **随算力棒硬件预置**（U 盘 / 预烧录）或线下拷贝。避开 21GB 网络下载，但依赖硬件分发渠道。
   - (c) 留到 stick 档细化时再定；本轮先把 cloud 档的 one-liner 跑通。

### 其它连带项
- **信任/安全**：`irm … | iex` 是远程执行代码——对非程序员"正常"（像装软件），但我们要负责 HTTPS + 固定域名 + 脚本签名 / 校验和。
- **更新机制**：黑盒发行后，agent 怎么升级（自动检查 / 内置更新器）？原 OQ-D 没覆盖，随分发模型一起要想。
- **卸载**：非程序员要能干净卸载（含 21GB 模型、~/.mano-alto、服务）。

## 结论 / Action Items

- **一句话**：setup 拆「取物料（curl 拉单文件二进制，甜区是 uv/ffmpeg/bash）」+「编排（`setup.py --all` 分 backend 档、幂等、写 config、smoke test）」两层；curl 用户提得对，但只覆盖前一层，后一层仍要瘦 Python 编排。
- [ ] 定档位与 CLI 形态：`setup.py --backend cloud|stick [--with-asr] [--with-kronos]`。
- [ ] required 优先级：先把 **bash provision**（替换"报错让用户装"）和 **uv provision**（curl 单文件）落地——这两个是本轮 shell 讨论直接引出的、风险最低、收益立竿见影。
- [ ] 35B/.hmm + tokenizer + tcim：最重，需单独评估能否预打包免 MSVC 编译；进度条/续传是丝滑关键。
- [ ] 复用 `kronos/scripts/setup.py` 的 step 体例，抽一个公共「探测→装→配→smoke」小框架，各组件实现成插件。
- [ ] README 给 B 的 one-liner 糖衣入口（固定 URL + 校验和）。
- [ ] 与 skill-creator（[2026-06-10-skill-creator-research.md](2026-06-10-skill-creator-research.md)）对齐：用户 skill 的依赖声明（纯 stdlib / 自带 PEP723）由谁在何时装。
