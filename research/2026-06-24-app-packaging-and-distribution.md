# App 打包与交付 — Tauri 壳 + 离线安装包 + 交付介质二分

- **Date**: 2026-06-24 GMT+8
- **Author**: Claude (结对 @mlamp / hanning)
- **Machine**: mac
- **Status**: 分析归档（结论已定，**纯交付/工程层，与算法部门关系不大**；现阶段只需出原型，不展开工程实现）。
- **Related**:
  - 前作 [2026-06-18-minimal-setup-analysis.md](2026-06-18-minimal-setup-analysis.md) —— 最小必装集 + curl 分层。**本文是它的"壳层 + 渠道"续篇**：前作回答"装什么"，本文回答"怎么包成 app、怎么发"。
  - 前作 [2026-06-11-unified-setup-design.md](2026-06-11-unified-setup-design.md) —— 宽泛分发模型 L1/L2/L3。
  - 形态前作 [2026-06-23-soe-client-form-factor.md](2026-06-23-soe-client-form-factor.md) —— USB 个人专属、网页→桌面 App 去 geek 化。本文承接其"桌面 App"方向给打包/分发的落地路径。

## 背景 / 动机

`soe-client-form-factor` 定了"网页形态太 geek，应做成双击即用的桌面 App"。本文探索：
**(1)** mano-alto 怎么打包成 app；**(2)** 装这个 app 走应用商店 还是 curl 还是离线包；
**(3)** 安装包要不要带 21G 模型。

> 定性边界：这是**交付/工程问题，与算法部门关系不大**。归档结论，现阶段只出原型，不落工程。

## 关键事实：mano-alto 是"一组协作进程"，不是单一二进制

```
[前端 React/web/dist]  ←HTTP/localhost→  [server.py (Python, 纯 stdlib)]  → [agent loop]
                                              ├─ 子进程: uv run skills/*
                                              ├─ 子进程: ASR daemon (torch venv)
                                              └─ USB → 算力棒 daemon (35B 推理)
```

→ "做成 app" = **把"输网址 / 终端起 server"藏进一个双击图标**：一个外壳进程负责
"开机拉起 server.py → 开窗口指向 localhost → 关窗清理子进程"。**后端架构零改动**
（受益于"主进程仅依赖 openai、纯 stdlib HTTP"）。

## 一、打包路线：Tauri 外壳（首选）

| 路线 | 做法 | 体积 | 信创/国产 OS | 推荐 |
| --- | --- | --- | --- | --- |
| **A. Tauri 壳** | Rust 壳 + **系统 WebView** 显示 `web/dist`，壳内 spawn server.py | 壳 ~3–10MB | ⭐ 最可能过（无 Chromium） | **首选** |
| B. Electron 壳 | 打包 Chromium+Node 内 spawn server.py | ~150MB+ | ⚠️ Chromium 在麒麟/龙芯 ARM 待验证 | 备选 |
| C. PyWebView 壳 | Python 起系统 WebView 窗口 + server，PyInstaller 打包 | 中 | ⚠️ PyInstaller 在国产 OS/ARM 待验证 | 看情况 |

**三条路线后端都是同一个 `server.py`**，区别只在"显示窗口 + 打包"，不影响核心代码，可晚定。
选 Tauri 的理由正中场景：① 壳极小（轻便安装）；② 用**系统自带 WebView**
（Win 的 WebView2 / Linux 的 WebKitGTK），不自带 Chromium——对**统信/麒麟 + ARM/龙芯过审**最关键；
③ 前端已是 React/Vite，Tauri 直接吃 `web/dist`，几乎零改造。

### 绕不开的点：Python 运行时怎么跟 app 走
app 壳解决"窗口"，但后端是 Python + 子进程，不能假设用户机有 Python。两法：
1. **内置便携 Python**（embeddable + 预装 openai）；
2. **首启引导装**（壳首次运行跑前作 curl 分层把运行时装到 `~/.mano-alto/runtime`）。

→ **app 是"壳"，前作 curl 分层是"壳里怎么把运行时/模型装齐"，二者是嵌套关系，不冲突。**

## 二、硬件事实：算力棒无存储 → 模型住在 PC 硬盘

**棒 = 纯算力（24G DDR 跑推理），不存东西。** 因此：

```
模型权重 21G .hmm  ── 住在【PC 硬盘】 ──运行时──USB加载──> 棒的 24G DDR 推理
```

推论：
- **21G 模型的"家"是 PC 硬盘，不是棒**。"安装包要不要带模型"= "怎么把 21G 弄到 PC 硬盘"，
  而 PC 有空间，问题只剩**分发介质**。
- 棒可换/可带走，但**模型与数据都在 PC** → "人走棒走 ≠ 数据走"（澄清 form-factor 的待决项：带走的是算力，非数据）。
- 24G DDR 是硬天花板：35B-A3B（MoE 激活 ~3B）能塞进 24G 才成立，解释了模型规格选择。
- **冷启延迟**：每次启动经 USB 灌 ~21G 进 DDR，USB 带宽决定冷启时间，是产品体感点，待实测。

## 三、依赖分三层，体量差三个数量级，不可一锅端

| 层 | 内容 | 体量 | 进安装包？ |
| --- | --- | --- | --- |
| 运行时 | 便携 Python + openai + bash + uv + 代码 + Tauri 壳 | ~100–300MB | ✅ 必带（app 本体） |
| skill 依赖 | pypdf/docx/openpyxl… | 每个几 MB | ⚠️ 离线需预置（见下） |
| 模型权重 | 35B .hmm + tokenizer | **~21GB** | ❓ 见下决策 |

**skill 依赖的离线坑**：前作定"uv 按需装"，但**国企机无公网，`uv run` 拉不到 PyPI**。
离线场景必须补：① 常用 skill 依赖预置进本地 wheel 缓存（uv 走离线索引），或 ② 内网私有 PyPI 镜像。
（标为待办，不在原型范围。）

## 四、核心结论：这是"交付对象决定介质"问题，不是技术问题

把"安装包带不带 21G"上升一层就会发现它问错了——**对象决定介质**：

```
To B / 国企  → 必然有物理介质交付（随棒出厂 / 装机 U盘 / 内网）
             → "无介质、纯网络下 21G" 是【伪命题】，根本不会发生
             → 21G 随介质走，离线/安全天然满足

To C / 个人  → 没有介质，只能网络下载
             → 安全要求低，从网上拉 21G 可接受
             → 此时才需要"下载器/断点续传/CDN镜像/校验"那套
```

| | To B / 国企 | To C / 个人 |
| --- | --- | --- |
| 21G 模型怎么到 PC | **随介质**（棒套装/U盘/内网） | **网络下载** |
| 安装包角色 | 装运行时 + 从介质拷模型 | 装运行时 + 触发下载模型 |
| 公网依赖 | 零 | 有（可接受） |
| 安全叙事 | 数据/模型不出设备，强 | 弱化（C 端不在意） |

→ **不是做两个产品，而是"一套安装程序，两种取模型的 source：介质 or 网络"。**
安装逻辑一份，模型来源是可配置 source，架构留好口子即可。

### To B 的"应用商店 / curl"为什么都不是主角
| 方式 | To B 适配 | 说明 |
| --- | --- | --- |
| 应用商店（Apple/MS Store） | ❌ 排除 | ① app 要 spawn 子进程/读全盘/连 USB/装运行时 → 必然违反 Store 沙箱；② 国企内网机上不了公网商店；③ 上架要审核/公网 |
| curl / irm 一键脚本 | ⚠️ 仅装机方/内部 | 前作已设计；但国企终端无公网、用户不懂技术，curl 拉不到。适合你们/集成商装机，不适合最终用户自助 |
| **离线安装包**（.exe/.msi/.dmg/.deb/.rpm） | ✅ 国企主路 | 双击离线装，内置运行时，不依赖公网，配合 USB 棒"插棒即装" |
| **随硬件预装** | ✅✅ 最佳 | 棒套装出厂预置，插上即用，零安装，最贴"卖设备"叙事 |

## 收敛结论

> - **打包**：Tauri 套现有 `web/dist`，壳内拉起 `server.py`；Python 用内置便携或首启引导（复用前作 curl 分层）。**后端零改动。**
> - **模型交付**：**不做"内嵌 21G 的单一巨包"**。两件套——① 运行时安装包（~300MB）；② 模型介质（~21G，随棒出厂预置 / U盘 / 内网）。生命周期解耦（app 迭代快、模型更新慢），用户感知仍是"装一次"。
> - **分发渠道（To B）**：主路 = 离线安装包 / 随棒预装；curl 留给装机方/内部；**Store 排除**（沙箱+公网+审核三重不匹配）。
> - **To B / To C 二分**：To B 必有介质（网络下 21G 是伪命题）；To C 才需网络下载，安全要求随之降低。**现阶段 To B 优先，C 端网络下载链路（CDN/续传/校验）先不建，架构留"网络 source"口子。**

## Action Items / 待决（均非算法部门、非原型范围）

- **现阶段**：只出原型即可，本文结论归档，不展开打包/分发工程。
- 待实测：Tauri 在统信 UOS/麒麟 + 龙芯/鲲鹏的 WebKitGTK 可用性；便携 Python 在国产架构的可得性。
- 待补（离线化）：skill 依赖的离线 wheel 缓存 / 内网私有 PyPI 镜像。
- 待定（远期 C 端）：21G 网络下载的续传/校验/CDN，仅在启动 To C 时再建。
- 待实测：USB 灌 21G 进 DDR 的冷启时间（产品体感）。

---

## 附：源码保护与框架决策（2026-06-26 调研）

交付前的关键问题：**Tauri 封装会暴露源码吗？要不要为保护源码改 Rust/Go？** 结论先行：**Tauri 与源码保护正交，不该用"能否保护源码"来决定用不用 Tauri；保护靠编译核心，不靠换壳。**

### 保护边界（用户定，按优先级）
| 内容 | 文件 | 是否可暴露 | 手段 |
| --- | --- | --- | --- |
| **agent loop 架构** | `agent.py`（loop/compaction/护栏/token计数/工具派发）+ `tools/`（shell/skill/view_image 实现） | **绝不暴露（唯一硬要求）** | **Nuitka 编译成原生二进制** |
| **sys prompt** | `prompts.py` | 倾向不暴露，**但工程上无法避免逆向时可接受暴露** | 编进二进制（顺带），不为它较劲 |
| **skill** | `skills/*`（SKILL.md + scripts） | **可暴露** | 保持明文，啥都不做 |

要点：skill 是**用户自定义、社区可发布**的，执行方式由作者定（python3/nodejs/任意 script，不绑 `uv`）——**可读性是设计目标，不是要保护的东西**。

### 三层暴露真相（实测 .app + Claude Code 分发包）
- **Tauri/Rust 壳**：`mano-alto.app/Contents/MacOS/app` 是 Mach-O 编译二进制 → 不暴露。✅
- **前端**：JS 运行在 webview，只能 minify，永远可扒 → **别把 IP 放前端**。
- **Python 后端**：解释型，明文 `.py` → 不编译就全裸。**且当前原型 .app 根本没打包 Python**，靠编译期路径去仓库找 `.py` 跑——给别人=直接给全部源码。

### 关键洞察：保护与"用什么壳"无关
壳（Tauri/Electron/PyWebView）只负责开窗口+起进程，**保护不了 Python 业务逻辑**。无论换什么壳，Python 暴露程度一样。→ Tauri 去留只看 **信创/ARM 实测**（系统 WebView 在统信/麒麟+龙芯能否跑通），不看源码保护。

### 架构红利：核心编译、skill 明文，天然不冲突
agent loop 是主进程，skill 脚本是 `subprocess`（`uv run`/`python3`/…）拉起的**独立子进程**（同"torch 与主进程隔离"机制）。→ **编译主进程完全不影响 skill**：核心进二进制、skill 照样明文热插拔，两者井水不犯河水。用户"skill 可暴露 + loop 不可暴露"的诉求，被这套"文件驱动+子进程 skill"架构天然满足。

### sys prompt：守不住是行业常态（实证）
- 同机加密 agent↔daemon（127.0.0.1:8000）**不能真保护 prompt**：客户=机器主人有 root，收发两端+密钥+内存都在其手里；prompt 在 agent 内存（加密前）和 daemon 内存（解密后喂模型）必然明文。加密只把"抓包可见"抬高到"需内存取证"，是抬门槛非保证。
- **Claude Code 实证**：普通用户 `npm i` 只得到 `cli.js`（8.7MB minified JS，非加密）。一条 `grep "You are Claude Code" cli.js` 即抓出完整 sys prompt 首句；抓 HTTPS 请求体可得全文（网上已有大量 leaked system prompts 仓库）。Anthropic 有资源用任何语言，仍只 minify——**因为客户端运行的代码，投入再多也只是抬门槛**。这印证用户判断：别为 sys prompt 较劲。
- 顺手可做（低成本收口）：daemon 侧**不 log 明文 prompt**（OpenAI 兼容 daemon 常默认记 request body，最易泄露）；agent 侧 `trust_env=False` 已有（少一个抓包面）。

### 改 Rust/Go 值不值？——不值
| 方案 | loop 保护 | 代价 |
| --- | --- | --- |
| Python 明文 | 0 | - |
| **Python + Nuitka** | ⭐⭐⭐⭐ | 小（加编译步骤） |
| 重写 Rust/Go | ⭐⭐⭐⭐⭐ | **巨大（重写主进程~3700行 + 数周停滞 + 混合架构）** |

- Rust/Go 静态逆向更难一档（无 CPython 残留），但：① **sys prompt 照样明文**（`strings` 可抓，与语言无关）；② **动态分析**（attach 调试器/dump 内存/抓 syscall）对 Rust 和 Nuitka 几乎一样有效——决心逆向者走动态，不反编译机器码。Rust 只把静态难度 9→9.5，动态那条路对两者都敞开。
- **隐性大坑**：生态深度依赖 Python（skill 多为 py、Kronos=torch、文件驱动+subprocess 的优雅）。重写只能重写主进程 → 变成 Rust 主进程 + Python 子进程的**混合体**，引入 Rust 全部复杂度却只保护一层，**最终保护边界和"Nuitka 编译主进程 + 明文 Python skill"几乎一样**。
- 端侧/卖设备/国企：物理交付+单机+数据不出设备已是最强一层；真护城河在**模型权重/算力棒推理栈/数据 know-how/skill 生态**，重写 Rust 一个都保护不到。

### 结论与待决
- **结论**：源码保护 = **Nuitka 编译 agent loop（`agent.py`+`tools/`，可含 `prompts.py`）**，零重写、保留全部 Python 生态，满足"loop 不可暴露"硬要求。**skill 保持明文**（设计目标）。**sys prompt 接受可暴露**（行业常态，Claude Code 同）。**不重写 Rust/Go**（边际收益 << 代价，且救不了真暴露面）。**Tauri 去留与此脱钩**，只看信创/ARM 实测。
- **Rust 仅作 plan B**：若未来实测 Nuitka 在龙芯/麒麟编不通或产物易逆，再评估。
- **待实测（未做 PoC）**：Nuitka 在目标架构上能否编译 `agent.py`（含 openai/httpx 依赖）；编译后主进程 `subprocess` 调明文 skill（任意语言）的路径解析/cwd 是否仍正常。本轮按用户决定**不跑 PoC**，留待正式交付阶段。
