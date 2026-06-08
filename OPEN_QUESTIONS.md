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
