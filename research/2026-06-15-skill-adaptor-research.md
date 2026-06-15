# Skill-Adaptor 调研：把云端（clawhub）skill 改编成端侧可用形态

- **Date**: 2026-06-15 GMT+8
- **Author**: hanning (mac)
- **Status**: draft（调研 + 实证 case，未实现）
- **Related**:
  - 姊妹篇（从零创作）：[2026-06-10-skill-creator-research.md](2026-06-10-skill-creator-research.md)
  - 广场设计：[2026-06-11-skill-marketplace-design.md](2026-06-11-skill-marketplace-design.md)
  - 上传安全 / 落盘：`server.py` 的 `_handle_skill_upload`、`skills/registry.py`
  - 端侧约束：[run-on-stick.md](run-on-stick.md)
  - 实证 case：clawhub `wscats/university-applications`（命理大师）

## 背景 / 动机

广场已支持用户上传 skill，自然延伸是"用户给一个 clawhub 链接就能装"。但实操发现：**clawhub
的 skill 和端侧的 skill 约定不是一回事，直接装会坏**。这篇把"不适配"具体化，并讨论**改编
（adaptor）该由谁来做、放在云还是端**。

与姊妹篇 skill-creator（**从零创作**）的区别：本文聚焦 **adaptor（改编现有云端 skill）**。
两者共享同一套"端侧 skill 规格 + validator"，但输入不同：creator 输入是用户的自然语言需求，
adaptor 输入是一个已存在的公开包。

> **结论先行**：adaptor **端侧够用、不需要云**——大头是确定性转换（换路径占位符、修 frontmatter、
> 剔运行时专属脚本），node 脚本**原生跑、不移植**，只有"精简超长正文"这种轻语义才动端侧 35B。
> 真正需要云的是 **creator**（无锚开放生成）。触发上 **validator 强制（门禁）、adaptor 按需
> （validator 失败才触发）**。

## 实证 case：命理大师（clawhub wscats/university-applications）

用户给链接 `https://clawhub.ai/wscats/university-applications` 要求安装。手动走了一遍，踩到的坑
全是"约定差异"，逐条记录（这就是 adaptor 要解决的清单）：

### 包的真实结构（从 clawhub 拉下来后）

`api/v1/download?slug=university-applications` 返回 zip（187 KB），解压：

```
SKILL.md (22 KB) + README.md + skill-card.md + _meta.json
package.json (deps: iztro 2.5.8) + package-lock.json
scripts/   15 个 .js + 1 个 feixing.py   （排盘/占卜/推送）
references/ 25 个 .md                      （各体系解释框架，按需读）
liuyao/    1 个 index.html                 （浏览器端摇卦 UI）
data/profiles/  template.json             （用户档案模板）
```

> 注：clawhub 的下载端点参数是 `slug=<name>`（不是 `wscats/<name>`，带前缀会 404；缺参数 400
> "Missing slug"）。另有 per-file 端点 `api/v1/skills/<name>/file?path=...`。这些是 registry
> 的确定性接口，**不是给人看的 HTML 页**——见下文"安装通道"。

### 不适配清单（adaptor 必须处理的）

| # | 问题 | clawhub 写法 | 端侧需要 | 严重度 |
|---|---|---|---|---|
| 1 | **frontmatter 非法 YAML** | `version:`/`description:` 误缩进在 `name:` 下，`description: \|` block scalar；PyYAML 直接 `ScannerError` | 合法 frontmatter，能被 registry 解析出 description/tag | 🔴 已咬过我们（广场显示 `'\|'`，靠 fallback 解析器兜住） |
| 2 | **路径占位符不匹配** | `{baseDir}/scripts/...` | 我们替换的是 `${SKILL_DIR}/...`——`{baseDir}` 不会被替换，命令直接错 | 🔴 装了也跑不起来 |
| 3 | **依赖机制** | `npm install` → `node_modules`（iztro） | 我们现有约定是 Python PEP723 + `uv run --script`；**node 依赖机制完全没约定** | 🔴 见下方"node 三选一" |
| 4 | **运行时假设** | OpenClaw cron / IPC 推送（`daily-push.js`/`push-toggle.js` 靠 `__OPENCLAW_CRON_ADD__` IPC） | 我们没有这个 runtime——这些脚本**直接废**，应在改编时剔除或标注不可用 | 🔴 |
| 5 | **上下文体量** | SKILL.md 22 KB + 25 个 reference | 35B 端侧 prefill 已紧（run-on-stick），22 KB 正文常驻 roster 不现实 | 🟡 需裁剪/分层 |
| 6 | **数据落盘位置** | `__dirname/../data/profiles`（落 skill 自己目录） | 我们约定数据落 `data/` 工作区——但**自包含 skill 落自己目录其实 OK**（数据仍在本地不外发），不强制改 | 🟢 可接受 |
| 7 | **指令风格** | 给前沿模型的"聪明"写法、长 prompt、强格式 | 35B 需更显式、夹具化、少花活（同 creator 研究 🟡4） | 🟡 |

### 安全审计（第三方包必做）

`grep` 全部 JS：**无 `https`/`axios`/`node-fetch`/`fetch(`/`child_process`/`execSync`/`curl`/
`wget`**——符合 skill 自述"纯本地计算，无外部网络调用"。唯一可选网络用途是 `liuyao/index.html`
浏览器端、用户自填 API key 的解卦（默认关闭），不在脚本进程内。**结论：这个包安全**，但这套
审计应当是 adaptor/validator 的固定环节，而不是靠人 grep。

## 核心认知：skill 改编是"安装期/供应链"，不是"运行期"

端侧的隐私承诺核心是 **运行时用户数据不出设备**。adaptor / creator 的输入并不是用户运行时数据：

- **adaptor 输入** = 公开的 clawhub 包（本就公开）
- **creator 输入** = 用户对想要什么的自然语言描述（需求，不是数据文件）

所以**云端做 creator 与端侧定位并不冲突**——类比：

| 系统 | 供应链（可在云） | 执行（必在端） |
|---|---|---|
| App Store | 构建 / 审核 / 分发 | 跑在你设备、处理你数据 |
| Claude Code skill | 前沿模型写好 skill | 跑在你本地环境 |
| 模型本身 | 训练在云 | 推理在端 |
| **mano-alto skill** | **creator 编译可在云** | **skill 跑在端、数据留在端** |

**一句话红线**：供应链可以在云，执行必须在端。发给云的是公开 skill 源 / 需求描述，**绝不含用户
数据**（若需求描述里夹了隐私要提示用户）。

## 关键修正：adaptor 端侧够用，只有 creator 才真正需要云

> 第一版把界线划在"生成 vs 校验"。更准的界线是 **有没有参考答案**：

| | adaptor | creator |
|---|---|---|
| 输入 | 一个**已经能跑**的 skill | 一句模糊的自然语言需求 |
| 任务性质 | **受约束的翻译**（换约定） | **开放式创造**（无中生有） |
| 有没有锚 | 有——原 skill 行为就是参考答案 | 没有——结构/步骤/脚本全靠想 |
| 35B 擅长吗 | ✅ 受约束、可对照的转换 | ❌ 长程、强格式、无锚生成（35B 最弱） |

而 adaptor 的大头**本就是确定性的，几乎不用模型**——拍板"原生 node、不移植代码"后更是如此：

| adaptor 要做的 | 怎么做 | 要 LLM 吗 |
|---|---|---|
| `{baseDir}` → `${SKILL_DIR}` | find-replace | ❌ |
| 坏 frontmatter（缩进/block scalar） | 确定性修 | ❌ |
| 剔除 OpenClaw cron/IPC 脚本 | import/IPC 标记识别 | ❌ |
| node 依赖 | 安装期 `npm install`（见上节，原生跑 node，**不移植**） | ❌ |
| 精简正文 / 改写 description 成端侧风格 | 轻语义 | 🟡 端侧 35B 够用 |

**结论**：
- **adaptor → 端侧为主**（确定性 + 轻语义 35B），"给个 clawhub 链接就能装"的高频路径**不依赖云、
  离线可用**，更符合端侧定位。
- **creator → 才是真正需要云的地方**（无锚开放生成，35B 不稳）；端侧保留 best-effort 兜底，定位
  "草稿/应急"。
- **validator → 端侧必做**（门禁），无论 skill 来自 adaptor、手动上传还是 creator，启用前过同一道关。

（注：原先担心的"node 算法移植逃逸到云"这个 case **已不存在**——脚本是黑盒，node 原生跑即可，无需
移植，所以 adaptor 没有需要逃逸到云的重活。）

## 建议的落地顺序（带依赖关系）

强调：**真正缺的第一块不是"云服务"，是"规格"**。没有规格，adaptor 没有改编目标，validator 没有判据。

1. **写「端侧 skill 规格」（the spec）**——合约 & 地基。
   定清楚：frontmatter 契约（name/description/tag/when-to-use/argument-hint，限长）、路径约定
   （统一 `${SKILL_DIR}`）、**依赖机制（python = PEP723/uv；node = package.json + 安装期 npm
   install，原生跑）**、上下文预算（正文行数/字节上限、reference 分层）、CLI 风格（无引号 flag）、
   运行时能力清单（有 shell/view_image，无 cron/IPC）、**requirements 声明**（node/python 版本、
   平台）供 eligibility 检查。creator 和 adaptor 共用同一份。

2. **端侧 validator/linter**（独立于 creator/adaptor 都该做，也是上传安全加固）。
   启用前本地检查：frontmatter 合法 + 路径用 `${SKILL_DIR}` + 引用脚本都在 + 声明依赖可装
   （eligibility：node/python 在不在、deps 装不装得上） + 敏感 skill 无网络调用 + SKILL.md 体量
   在预算内 + symlink/路径穿越拒绝（复用 `/api/file` realpath jail 思路）。命理大师的坏 frontmatter
   本就该在这里被拦/被修。

3. **确定性安装通道**（让"给个 clawhub 链接就能装"跑通；详见下节）。

4. **adaptor 走端侧**：确定性修（find-replace + frontmatter + 剔 runtime-specific 脚本）为主，
   轻语义（精简正文/description）用端侧 35B。**不需要云、不需要建服务。**

5. **creator（后续）走云**：无锚开放生成才上前沿模型；先用现有开发网关 + 规格 prompt 验证，
   有量再产品化。

## 安装通道：不要让 agent 用 shell curl 即兴上网

"装 skill" vs "通用上网"是两件事，别混：

| | 通用 web fetch/search | 装 skill |
|---|---|---|
| 输入 | 任意 URL / 搜索词 | clawhub slug |
| 行为 | 取任意 HTML 进上下文 | 拉包 → validator → 落盘 → rescan |
| 失败面 | 模型要解析一堆 HTML | 结构化、可校验 |

**结论：装 skill = 确定性后端动作，不走 web tool、不靠模型 curl。**
- 反例就是命理大师：手动 curl 装的，结果只有 SKILL.md、坏 frontmatter、占位符不对。让端侧 35B
  每次现推 URL→猜 API→处理重定向/代理→解压→找 SKILL.md→落盘，既不稳又费 token（人肉走都试错了
  slug 参数名）。
- 正解：后端 `install_from_registry(slug_or_url)`——解析 slug → 固定走 `api/v1/download?slug=` →
  解压 → **过 validator** → 落 `~/.mano-alto/skills/` → rescan。agent 只调一个干净接口；安装/校验/
  代理全在确定性代码里。Web 端"上传 skill"已有大半基建（解码、落盘、rescan），加一个"从 registry
  拉"入口即可。
- **通用 web fetch/search 可以单独有**（服务于查资料/读网页），但**不应是装 skill 的实现路径**。

## node skill 依赖机制：拍板 A（原生支持 node）

现有 skill 全是 Python（PEP723 + `uv run --script`）。命理大师是第一个 node skill。曾纠结要不要
把 node 逻辑移植成 Python，**但这是个伪命题**：

> skill 的核心约定是**脚本是黑盒**——agent 只通过 `shell` 跑它、读它的 stdout（CLAUDE.md：「模型用
> shell 按需读取片段，不把脚本逻辑塞进上下文」）。既然是黑盒，它内部是 python 还是 node **不关
> agent 的事**：`node script.js` 和 `python3 script.py` 对 agent 是同一行 shell 命令。所以**不需要
> 移植，node 就还走 node**。

**结论：原生支持 node。** 约定：

- skill 带 `package.json`；安装期 `npm install`（落 skill 自己目录的 `node_modules`）。
- SKILL.md 用 `node ${SKILL_DIR}/scripts/...` 调用（路径占位符仍统一 `${SKILL_DIR}`）。
- 代价 = ① 端侧要有 node；② 安装期要能 `npm install`（联网装 deps）。这两点交给 validator 的
  **eligibility 检查**兜：skill 声明 `requires: node>=18`，装的时候探测不到 node / 装不了 deps 就
  **明确报「该 skill 在本机不可用」**，而不是装进去再跑崩。（对齐 OpenClaw：skill 声明 requirements，
  运行前查 eligible。）

> 待落实：**端侧真机（M50 / Windows）是否预装 node + 安装期能否联网 `npm install`**——决定 node
> skill 在端侧的 eligibility。mac 开发机已有 node v22。

这条原来是 adaptor 难度的主要来源，拍板"原生 node、不移植"后，**adaptor 坍缩成几乎纯确定性工作**
（见下节）。

## 触发时机：validator 强制 + adaptor 按需（validator 失败才触发）

「上传时强制跑 adaptor」还是「用户主动调 adaptor」——两个纯粹方案各有硬伤：

- **每次上传都强制改写**：误伤本就合规的 skill（再被改一遍纯属引入风险）、慢且费 token。
- **全靠用户主动**：用户不知道何时该调，体验是"先坏再修"（命理大师就是上传完看到广场显示 `'\|'`
  才发现）；且没有强制关，坏 skill 照样进系统。

关键是分清 **门禁（validator）** 和 **改写（adaptor）** 是两件事，**强制的应是 validator 不是 adaptor**：

```
上传 / 装包
  ↓
① validator 强制跑（端侧、确定性、必过、不可绕）
  ↓ 分三种结果：
  ✅ PASS            → 直接启用
  🟡 可确定性修      → 后端直接修（{baseDir}→${SKILL_DIR}、frontmatter 缩进、剔 cron/IPC 脚本…），
                       再 validate → 启用。无需 LLM。
  🔴 需轻语义改编    → 不直接启用；广场标「需改编」+【改编】按钮。用户点 → 端侧 adaptor（35B 轻语义，
                       如精简超长正文）→ 再过 validator → 启用。
```

- **门禁不可绕**：任何 skill 进系统前 validator 必过，坏 frontmatter 当场拦（不再"先坏再说"）。
- **adaptor 不浪费**：合规 skill 根本不触发；🟡 走确定性自动修（占大头，命理大师的 `{baseDir}`/坏缩进
  都在这层）；只有 🔴 少数才动 35B，且**用户显式点击**触发。
- **全端侧、离线可用**：validator + 确定性修 + 轻语义 adaptor 都在端侧，没网也能装合规 skill。

## Action Items / 待决

- [x] **node 依赖机制** → 拍板 **A（原生 node，不移植）**：脚本是黑盒，语言不关 agent 的事。
- [ ] **端侧真机（M50/Windows）是否预装 node + 安装期能否联网 `npm install`** → 决定 node skill 的 eligibility。（替代原 node 三选一）
- [ ] **写「端侧 skill 规格」**：frontmatter 契约 + 路径约定 + 依赖机制（py: PEP723/uv；node: package.json+npm）+ 上下文预算 + 运行时能力清单 + requirements 声明。creator/adaptor/validator 共用。
- [ ] **端侧 validator**（门禁，强制、不可绕）：frontmatter 合法性 + `${SKILL_DIR}` 检查 + 脚本存在性 + eligibility（node/python/deps）+ 无网络（敏感类）+ 体量预算 + symlink/路径穿越。独立于 adaptor 也该补（上传安全加固）。
- [ ] **确定性安装通道** `install_from_registry(slug_or_url)`：slug 解析 + 下载 + validator + 落盘 + rescan。先支持 clawhub。
- [ ] **adaptor（端侧）**：确定性修（find-replace + frontmatter + 剔 runtime-specific 脚本）为主，轻语义（精简正文/description）用端侧 35B。由 validator 🔴 结果 + 用户点击触发。**不建云服务。**
- [ ] **creator（后续，云）**：无锚开放生成才上云端前沿模型；先用现有开发网关 + 规格 prompt 验证。
- [ ] 通用 **web fetch/search 工具**是否要做（与装 skill 解耦，单独评估）。

## Sources / 实证数据

- clawhub 包：`https://clawhub.ai/wscats/university-applications`；下载 `api/v1/download?slug=university-applications`（zip 187 KB）；per-file `api/v1/skills/<name>/file?path=...`
- 本地解压验证：`/tmp/ua_extract`（15 js + 1 py + 25 md references + package.json deps=iztro）
- 安全审计：`grep -rliE "https?|axios|fetch|child_process|exec" scripts/` → 无命中
- 姊妹篇端侧约束分析：[2026-06-10-skill-creator-research.md](2026-06-10-skill-creator-research.md)
- 端侧部署实情：[run-on-stick.md](run-on-stick.md)
