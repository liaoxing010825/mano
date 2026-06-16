# Open Questions / 待决方案

记录尚未拍板或待实现的方向。每条含背景、方案、取舍，便于后续直接接手。

---

## 1. ASR 热词增强（金融术语 / 股票名注入）

**背景**
mano-asr 的领域优化是「互联网 / IT 办公」，不是金融。所以「北向资金」「一致预期」「莎普爱思」这类
金融专名 / 冷门股名，识别准确率未必比通用模型好。

**关键认知（区别于传统 ASR）**
mano-asr 是 LLM 驱动架构（SenseVoice 编码器 + Qwen3-0.6B）。热词和书面化**不是后处理**，而是
**转写前注入 prompt**——模型在「听」的时候就带着热词上下文生成，从源头倾向正确的专名，而非事后
用词典替换（音近字不同的情况后处理很难纠，prompt 注入能解决）。底层接口：`get_prompt(hotwords=[...],
formal=...)` 把热词拼进 prompt（见 `asr/asr_daemon.py` 调用的 funasr `model.generate(..., hotwords=...)`）。

**方案**
1. **热词来源**：复用已有的 `data/wind/securities.csv`（股票名↔代码主表）+ 一份金融术语表
   （北向资金、一致预期、目标价、PE 分位、研报评级…）。
2. **传递链路**：前端语音转写请求 → mano-alto server `/api/voice/transcribe` → 转发给 ASR daemon 时
   带上热词列表 → daemon 调 `model.generate(hotwords=[...])`。
3. **热词集构造**：
   - 静态：金融通用术语表（手工维护一份小列表）。
   - 动态（可选增强）：从当前 session 的上下文 / watchlist 里提取近期出现的股票名，作为高优先热词。
4. **数量控制**：热词太多会稀释效果且占 prompt 长度，建议上限 ~30–50 个，优先放高频 + 当前相关的。

**取舍**
- 收益：金融专名识别准确率提升，且零额外模型成本（只是 prompt 注入）。
- 成本：要维护一份金融术语表；热词过多可能反而干扰。建议先用静态小表试效果，再决定要不要动态提取。

**实现切入点**：`asr/asr_daemon.py` 的 `transcribe()` 已接受 `lang`，加一个 `hotwords` 参数透传给
`model.generate`；server 的 `/api/voice/transcribe` 读一份术语表 + securities 名称拼成热词传过去。

---

## 2. 书面化输出（formal 模式）

**背景**
mano-asr 支持 `formal=True`：输出「去除口语冗余、结构化」的书面文字，而非逐字口水话
（prompt 指令「实现口语转书面语…」，同样是转写时生成，非后处理）。

**待定**：语音输入金融指令时要不要默认开 formal？
- 开：用户说「呃 帮我看下那个 茅台 嗯 估值」→ 转成「帮我看茅台的估值」，更干净。
- 不开：保留原话。对「指令输入」场景 formal 可能更合适，但需实测会不会改写掉关键词。

**实现**：daemon `transcribe()` 加 `formal` 参数透传；前端可加一个开关或默认开。

---

## 3. ASR 部署方案（Win CPU vs 算力棒 HMM）

**背景**：mac 开发，真实部署在 Win + 后摩 M50 算力棒。mano-asr 的 MLX 版 Win 跑不了（苹果专属），
所以走 funasr 原生 `model.pt` 路线。

| 方案 | 状态 |
|------|------|
| **A. Win CPU**（funasr + model.pt，fp16/CPU） | 已实测 mac CPU **RTF≈0.17（预热后）**，可行；Win CPU 待真机验证 |
| **B. 算力棒 HMM** | 未验证：① HMM 编译链路能否编 SenseVoice+Qwen3 混合结构 ② 24G 已被 35B 占 21G，~3G 余量是否够（需量化）③ 两个模型能否同时驻留算力棒 |

**倾向**：方案 A 风险更低（CPU 跑混合模型是成熟路径）。方案 B 有两个叠加的未知。

---

## 4. web/dist 是否进 git

**现状**：不进库（标准做法，构建产物不入仓），部署需先 `cd web-react && npm install && npm run build`。

**待定**：若希望部署端免装 node、`python server.py` 开箱即用，可改为让 `web/dist` 进库
（去掉 .gitignore 的 dist 行）。取舍：仓库干净 vs 部署便利。

---

## 5. eval 框架（最大缺口）

**背景**：规格书第六节要求的核心验收物——5 个 test case（TC001-005）+ 5 个 baseline 指标
（FC 成功率 / 任务完成率 / 平均轮次 / 上下文峰值 / 端到端延迟）。目前完全没有。

**意义**：这是量化「35B 工具调用能力 + 长上下文」的唯一手段，也是 Phase 2 端侧迁移的对比基线。
判定方式（子串匹配 vs LLM-judge）、TC004/005 的状态依赖执行顺序，需先设计。

---

## 6. memory 接入 loop

**背景**：`data/memory/`（preferences/history/watchlist）已建但未接入。TC004（上次分析了哪些票）、
TC005（以后用英文）直接依赖它，现状必然失败。需在 system prompt 引导模型读写 memory，或在 loop 层
做硬保证。

---

## 7. 用 frontend-design skill 精雕 UI

**背景**：已在 `~/.claude/settings.json` 启用 `frontend-design@claude-plugins-official`，但要**重启
Claude Code** 才加载该 skill。当前 React 金融终端 UI 是凭其设计原则手工做的；重启后可用激活的 skill
再升级一版设计。

---

## 8. 杂项
- mano-cua skill 之前测试删除功能时被删，需要时可重新上传（源在 `/Users/mlamp/Projects/mano-hybrid-cua`）。
- 未用的 logo 方向（A/B/C）+ preview.html 暂留在 `web-react/public/logos/`，确定只用 D 后可清理。
- 旧 `legacy/index.html`（单文件 UI）作回退保留，确认 React 版稳定后可删。

---

## 9. shell tool + skill script 的 robustness（最高优先；开放 skill 广场的前置条件）

**背景**
2026-06-10 端侧 demo 跑通过程中，端侧 35B 反复出现工具调用失败：`uv not found`、`${SKILL_DIR}`
反斜杠被 bash 吃成 `C:Users...`、`uv run script.py` 被当可执行 spawn、`--begin -7TD` 被 argparse 当 flag。
今天逐个打了补丁（详见 [2026-06-10-ondevice-demo-fixes-and-open-items.md](2026-06-10-ondevice-demo-fixes-and-open-items.md)），
但都是**同一类问题的点状修复**：小模型对「命令该怎么写」不稳，而 shell tool 的执行环境又对写法敏感。

**为什么现在要解决**
未来 skill 广场（任何人上传自己的 skill）会放大这个问题：调用形式会出现 `uv run` / `python` /
`python3` / 绝对路径 / 相对路径 / 反斜杠 / 正斜杠 / 带不带 `python` 前缀…**都应该能跑**。

**方案（需调研）**
- shell tool 加命令规范化层（统一 python 调用、路径正规化、容错相对路径）？
- **Windows 上 git-bash 可能根本不合适**（反斜杠转义、PATH 与系统不同步、新装的 uv/ffmpeg PATH 不刷新）——
  评估改用原生 PowerShell/cmd，或给 shell tool 一个受控、跨平台一致的执行环境。
- `${SKILL_DIR}` 等占位符展开规范要跟 shell 方言绑定（今天 forward-slash 修复是被动适配 bash）。
- skill 作者契约：是否强制 skill 提供标准 entry（`run.sh` / `entry.py`），而非让模型自己拼命令行。
- 验收：一批「故意各种写法」的 skill 测例，跑端侧 35B 统计首次成功率。

---

## 10. wind skill 未全量支持 real（mock/real 对齐）

**背景**
real Wind 仅实现 7/12 action；5 个 mock-only（moneyflow / financials / dividends / research_reports /
consensus）在 real 模式报 "not currently available"。今天已把它们从 SKILL.md 的 Actions 表/示例/description
隐藏（防模型误调），但这是回避不是根治。

**方案**
让 real 跟 mock 对齐：照 `fetch.py` 的 `_real_market_data` + 「Adding an unimplemented action」区的
wsd/wss 字段模板补实现。当前 7 个 real action 已够 demo + 量化（market_data→normalize→kronos 不依赖这 5 个），
故非阻塞。

---

## 11. sys prompt 仍有未通用化的地方（以后不限于 financial assistant）

**背景**
今天把身份（`financial research assistant`）和 Output 段通用化了，但 `prompts.py` 的 **Data integrity 段
仍是金融语境**（举例「Wind is not connected」「the table only has N stocks」「不要估算 unavailable 的股价」）。

**方案**
产品若扩展到非金融域，需通读 `prompts.py` + `CLAUDE.md` + 各 `SKILL.md`，找出所有「假设是金融助手」
的硬编码并抽象。与 `prompts.py` 顶部的设计哲学（「do NOT prescribe a fixed workflow」）一致。

---

## 12. 统一的 setup 策略（给用户的一键部署）

> **展开稿见 [2026-06-11-unified-setup-design.md](2026-06-11-unified-setup-design.md)**（依赖清单 required/optional + curl 取物料 / setup.py 编排两层方案选型）。下面是原始 backlog 条目。

**背景**
当前各组件 setup 各自为政：kronos 有 `setup.py`；ASR 靠 config 自动探测 + 手动装 ffmpeg；tcim_lite 要
MSVC 编译；模型权重有的 git-lfs vendor、有的 HF 下、有的本地 .hmm。用户视角太碎。

**方案**
设计统一 setup，覆盖：各模型（35B .hmm / Kronos / Mano-ASR）的路径与调用方式、各依赖
（torch / funasr / uv / ffmpeg / tcim_lite + MSVC）、各服务的拉起方式。理想 `setup.py --all` 或分步引导：
检测缺什么 → 装什么 → 配什么路径 → 落到 config。可参考 mano-cua 的 install 声明思路，但 mano-alto 是
源码 + 多模型多依赖，复杂得多。

## 13. 目录重构：源码收进 `src/`（计划周末做）

**背景**
顶层太乱：5 个源码 `.py`（`agent/config/prompts/server/store`）+ `tools/`、`skills/`、`asr/` 跟非源码目录
（`benchmark/`、`research/`、`mock/`、`web-react/`、`data/`）平级混在根目录。想收成
`src/`（源码）+ `benchmark/` `mock/` `scratch/` `research/` + `README.md` 的清爽布局。

**牵连面（动手前必须逐一处理，已摸过一遍）**
- **入口命令全变**：`python3 agent.py|server.py|mock/setup_mock.py` → `src/...`；README / CLAUDE.md /
  run-on-stick.md / benchmark 跑批命令全要改。
- **跨树 `sys.path` hack**：`benchmark/end2end/run.py`（算 `_REPO_ROOT` 再 `import config,agent`）、
  kronos `setup.py`、wind `bootstrap_securities.py`、`mock/setup_extra.py` 里写死的 `dirname×N` 层级，
  src 移位后全部错位，需逐个数对。
- **🔴 `BASE_DIR` 陷阱（最易静默出错）**：`config.py` 的 `BASE_DIR=dirname(__file__)` 推 `DATA_DIR`/
  `KRONOS_DIR`/ASR 权重路径；`server.py` 推 `web/dist`/`asr/`/`legacy/`。`config.py` 进 src 后 `BASE_DIR`
  会变成 `src/`，把本该留根目录的 `data/`、`web/` 指到 `src/data/`——**路径错了不报错只是找不到**。需改成
  显式 repo-root（`dirname(dirname(__file__))`）。
- **🔴 多机并行冲突**：当前 ≥4 台机器在推同一仓库，`git mv` 整个源码树会和别人正改的每个文件 rename-vs-edit
  冲突。**必须挑别人没有未推送大改的窗口做，做完立刻推，并先在群里打招呼。**

**待定**
- `mock/`、`asr/` 进不进 `src/`？（`asr/` 倾向进；`mock/` 是数据生成器，待定）

**怎么做**：这是该走 plan mode 的重构。动手前先出完整方案——精确列出哪些进 src、每个 `sys.path`/
`BASE_DIR` 怎么改、所有入口命令 + 文档改动清单、一次性验证 checklist。

## 14. POS 故障自愈 Agent（potential project，客户需求探索）

> **潜在新应用方向**，不是核心 backlog。来自一个真实客户需求：用端侧 mano-alto 替代/减少人工
> 上门修 POS 机。已拿到真实数据初步验证（报修单 + 16 天 POS 日志），方向成立。

**需求 / 场景**
线下门店 POS 机故障（网络/软件/附件三类）。现状：故障靠人工——多数走**运维远程**（局域网内
重启服务/清缓存/下发配置），硬件类才上门。想用端侧 agent 自动化软件/通讯类故障的诊断与修复。

**架构（已和需求方对齐）**
```
POS 机（Android/Linux, 局域网）
  ├── POS 业务 app（出故障）
  └── 系统级 agent（能执行系统级 shell 命令的“手”）
        ↕ 局域网 WebSocket
mano-alto 算力棒（店内局域网）= 诊断 + 决策生成命令的“脑”
```
mano-alto 读日志/错误 → 诊断 → 生成 shell/系统指令 → WebSocket 下发给 POS 系统 agent 执行。
**端侧的硬理由**：故障多为 POS 掉公网/心跳断，但**局域网仍通**，算力棒在局域网内够得到，云端够不到
（断网自治）；且门店日志含交易信息，数据不出店。

**真实数据验证（2026-06-16，MingPos 日志 + 报修抽取 xlsx）**
- 报修单已聚合成 23 类故障，每类带“远程命令方向 + 典型结案”。按可自动化分三档：
  - 🟢 软件/通讯类（网络脱机、卡死、收银软件报错、上传同步异常）→ agent 可**闭环**，正中
    现有自动链路「检查网络→重启客户端→重置WiFi→关省电→配置补同步」。
  - 🟡 半自动（打印机/钱箱/扫描枪：远程重启/重载驱动能解一部分，机械/线缆要上门）。
  - 🔴 硬件类（进水/黑屏/换件/安装）→ 只能**诊断+智能分诊**，无法自动修。
- MingPos 16 天日志诊断出一个清晰真问题：device 007（POS000000000508）WebSocket **反复异常断连**
  （316 次 `onClose 1006 Connection reset by peer`，**100% 异常、零正常关闭**，**6/3 突然开始**，
  约 30 分钟周期重连，伴随 IP 在 .100/.113 间漂移 + 一批 `发送请求消息失败`）。疑似心跳超时/
  WiFi 不稳/省电，正中“心跳断联”场景，且有可验证的**修复后判据**（断连是否停止）。

**关键认知（区别于把它当玩具 demo）**
- **定位不是“取代人工”而是“软件故障自动闭环 + 硬件故障智能分诊”**——数据显示相当比例必须上门
  （硬件/换件），承诺“取代”会打脸；价值在“减少上门、缩短 MTTR、断网自治”。
- **真正的工程重心 = 执行安全，不是诊断。** LLM 生成的命令会打到**生产收银机**上 root 执行，一条错
  命令 = 营业中断 = 真实损失。必须把“LLM 自由生成 shell”收敛成**白名单化的修复动作库**（LLM 只能
  选已审核动作 + 填参数）+ 分级确认（只读自动 / 有副作用先确认）+ 审计回滚 + 影响面隔离（只作用于
  报修那台）。这是能不能上生产的生命线。
- 连接（mano-alto ↔ POS agent 的 WebSocket）是**必要的第 0 步但最不难**；难在诊断准 + 决策对 +
  执行安全。

**和 mano-alto 的契合**：file-driven 读日志诊断、shell 本地执行、诊断=读多写少（端侧吞吐 OK）。
要补：① 一个 `pos-diagnosis` skill（读日志→识别断连/心跳/卡死→给诊断+建议动作）；② 一个把命令经
WebSocket 下发给 POS agent 的 tool；③ 白名单修复动作库 + 安全护栏。

**路线（先脑后手，先只读后执行）**
1. **只读诊断 PoC**：用真实 MingPos 日志，让 mano-alto 复现上面那份诊断（断连计数/模式/变化点/
   建议动作），**不执行、不连接** → 先证明“脑子准”。
2. 设计白名单修复动作库 + 分级确认。
3. 在**测试环境**（mock POS，非营业，无损害）接 WebSocket，先下发只读命令验证通道，再逐步放开有
   副作用动作；用“修复后日志判据”确认是否解决。

**待确认（向需求方/运维）**
- POS 系统 agent 的命令协议 / 鉴权（WebSocket 消息格式）。
- 现有运维 SOP（收报修后先远程试什么、不行才上门）——这就是 agent 要复制的人工逻辑。
- 6/2~6/3 之间是否有配置/网络/固件变更（MingPos 断连的变化点根因）。

**数据位置**：报修 xlsx 在企业微信缓存（`.../Caches/Files/2026-06/.../POS类报修_故障修复抽取.xlsx`）；
日志 `~/Downloads/MingPos/log_2026-06-*.txt`（16 天，5084 行，单设备 007）。

## 15. agent 自愈装依赖会污染系统 Python（端侧隐患）

**背景**
2026-06-16 实测：当 agent 用 `python3 script.py` 直跑一个缺依赖的脚本（绕过 `uv run`）时，它会
**自己装依赖再重跑**，纠错闭环没问题——但路径有隐患。实测 trace（cloud qwen3.6-flash，5 轮）：
`cat 看脚本 → python3 跑 → ModuleNotFoundError → pip3 install（报 externally-managed）→
pip3 install --break-system-packages → 重跑成功`。即模型为了跑通,用
`--break-system-packages` **往系统 Python 全局装包**，强行绕过了 PEP668 的保护。

**两条不同路径(关键区分)**
- ✅ **走 skill 标准方式 `uv run --script`**：依赖由 uv 自动装（PEP723 内联声明），**隔离、不污染系统、
  模型无感**。实测 pdf skill 缺 pdfplumber/pypdf 也直接出结果，无需自愈。这是干净路径。
- ⚠️ **模型绕过 uv 用 `python3` 直跑**：才触发"自己 pip install"。能成，但用 `--break-system-packages`
  **污染全局**。端侧长期反复跑不同脚本，系统 Python 会越来越脏；这恰是我们让 skill 走 uv 要避免的事。

**为什么现在不急**
正常走 skill（SKILL.md 都写 `uv run --script`）不会触发这条；只有模型"自由发挥"绕过 uv 时才发生。
demo / 当前使用基本可控。但作为端侧长期部署的卫生问题应归档。与 #9（shell/skill robustness）同类。

**方案（待定，先不修）**
- system prompt / shell tool 引导：装临时依赖优先 `uv run --script` 或 `uv pip`，**禁用
  `--break-system-packages`**（甚至在 shell tool 黑名单里拦截该 flag）。
- 更彻底：端侧约定一个隔离 venv，shell tool 暴露的 python 指向它，模型再 pip 装也不脏系统 Python。
- 验收：跑一批"缺依赖脚本"，确认自愈走隔离路径、系统 Python 始终干净。

## 16. 后台执行 refactor 的遗留风险（已修关键项，低优先项待办）

**背景**
把 turn 改成后台线程 + append-only 事件日志轮询(见 plan `dapper-toasting-waffle.md`)后做了一轮对抗式审计。
**已修的真 bug**：① TOCTOU——并发 POST 同一 session 会启两个线程改坏同一个 `Conversation.messages`
(现用 `_START_LOCK` 让"查 running + 置位 + 启线程"原子);② 路径遍历——`session=../../..` 直接进
`events_path`/`session_path`(现加 `store.is_valid_session_id` 正则校验,eventlog/store 双层防;注:`/api/session?id=`
此漏洞是 pre-existing,一并修了);③ rehydrate 的 session dict 缺 `running/cancel/thread` 键;④ seq 重启后从 1
重来(现 `_next_seq` 首次 append 从磁盘恢复 last seq)。

**低优先遗留项(单用户端侧威胁面小,记录待办)**
- **无线程上限**:每 turn 1 线程 + 每 shell 2 reader 线程,无 pool/cap。端侧单用户不是问题;若将来多用户/暴露公网,
  需 ThreadPoolExecutor 或排队,否则 spam `/api/chat` 可耗线程。
- **stop 的微小竞态**:turn 刚启动那一瞬(handler 已置 running 但线程还没进 send)stop 生效正常;但若 stop 在
  `running=True` 之前到达则被判 not-running。窗口极小、可重试,未修。
- **server 进程死亡**:后台线程随进程死(plan 已诚实记录);真·跨重启续跑需 detached 子进程,范围外。
- **前端多 poll 循环**:`startPolling` 有 `pollingRef` guard + `pollSidRef` 校验挡住错误渲染;快速切会话时可能有
  多余请求但不渲染错,未做 AbortController 取消在途 poll。

**结论**:关键(会损坏状态 / 路径遍历)已修并验证(并发 5 POST 全 False、遍历全 reject、seq 重启后单调)。
其余是"多用户/公网"才放大的风险,与端侧单机定位不冲突,记此待办。

## 17. 向后兼容妥协清单(正式发布前统一删除)

**背景**
开发期为不打断现有数据/会话,加了若干**向后兼容妥协**。它们是过渡用的,**正式发布前应统一清除**——
发布是干净起点,不需要兼容开发期的旧产物。集中记此,确认 mac/win 都没问题后一次性删干净。

**清单(随重构持续补充)**
- **流式 shell — 阻塞版 `tool_shell` / `_run_in_process_group` 保留**:`dispatch()`(非流式)仍走它,
  CLI/REPL 也走它。流式 refactor 后,shell 实际两条路径并存(阻塞 + 流式)。发布前可评估:是否让所有
  路径(含 CLI)都走流式、删掉阻塞版,减少双实现维护面。**(来自后台执行 refactor)**
- **workspace 迁移 — `DATA_DIR` 别名**:workspace 迁到 `~/.mano-alto/workspace` 后,代码保留 `DATA_DIR`
  符号作别名(指向 WORKSPACE_DIR)、`MANO_ALTO_DATA` env 名沿用,只为少 churn。发布前可考虑正名为
  `WORKSPACE_DIR` / `MANO_ALTO_WORKSPACE` 全量替换,去掉"data"遗留命名。**(来自 workspace 重构)**
- **旧 session 图路径**:旧会话存的是相对 repo/data 的图路径,迁 workspace 后 `/api/file` 404。开发期接受
  (旧会话图不显示)。发布前:旧开发会话本就该清掉,无需迁移逻辑。**(来自 workspace 重构)**
- **ChatPage `openSession` 的 legacy 回退**:为 refactor 之前创建的、只有 `<id>.json` 无 events.jsonl 的旧
  会话加了"回退渲染 turns[]"分支。发布起所有会话都有 events.jsonl,此回退可删。**(来自后台执行 refactor)**
- **`getSession` / `/api/session?id=` 全量返回**:live==reload 统一走 events 轮询后,`/api/session` 仅剩
  侧栏摘要 + legacy 回退用。发布后评估是否收窄或移除。

**执行约定**:每加一个向后兼容妥协,在此追加一条(注明来自哪次改动)。发布前作为一个专门 cleanup PR
统一处理,且必须 **mac + win 双平台验证通过**后才删。

## 18. shell `timeout=0`(无上限)是临时方案,长任务超时策略待优化

**背景**
200 份打标 ≈ 42 分钟,远超 shell 的 600s(`SHELL_MAX_TIMEOUT`)上限。当前**临时方案**:shell tool 支持
`timeout=0` = **不设上限**(命令跑到结束或用户手动停)。labeling SKILL.md 已引导大批量打标用 `timeout=0`。

**为什么现在够用(不是纯 hack)**
turn 已在后台线程跑(不绑 HTTP 连接,刷新不死)+ 前端轮询实时显示进度(tool_progress)+ Stop 按钮能杀
进程树。所以"无上限"的坏处(丢自动超时保护)被"进度可见 + 可手动停"补上——用户不是盲等卡死的命令。

**为什么仍是 tech debt**
- **没有自动 kill 网**:真·卡死(不产出、不退出)的命令在 timeout=0 下会永远挂着,只能人工 Stop。
- **是个危险的通用口子**:模型可能对不该用的命令也传 timeout=0。目前靠 description 措辞约束("only when you
  genuinely expect a very long, progress-producing job"),非强约束。
- **更优解(未做)**:理想是"后台长任务"通道——脚本 detach 成独立进程,shell 秒回,任务在进程内跑、前端轮询。
  但**我们没有 agent/模型轮询汇报的机制**(前端轮询是给用户看的;模型一个 turn 跑完就结束,不会过会儿回来查),
  所以 detach 方案下模型会失去对任务的掌控(要用户再开一轮问"好了吗")。对照 Claude Code 有 `run_in_background`
  + BashOutput 工具让模型回查——我们要做需先有"模型可重入/轮询"能力。**发布前评估是否值得建这套**,或
  保留 timeout=0 + 加更强的滥用防护(如只允许特定 skill 脚本用、或对非产出命令加"无输出 N 秒"软超时)。
- **(来自 2026-06-16 打标 demo timeout 需求)**
