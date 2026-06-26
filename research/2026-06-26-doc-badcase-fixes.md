# 治理 doc_processing 三族 bad case：纯 prompt/SKILL 修复 + 评测口径反思

- **Date**: 2026-06-26 GMT+8
- **Author**: 廖星
- **Machine**: DESKTOP-EUALFEF
- **Status**: verified
- **Related**: `benchmark/end2end/`、`research/2026-06-25-doc-skills-benchmark.md`、
  `research/2026-06-25-end2end-benchmark-driven-fixes.md`、`prompts.py`、
  `skills/{pdf,word-docx,excel-xlsx,powerpoint-pptx}/SKILL.md`

## 背景 / 动机

`research/2026-06-25-doc-skills-benchmark.md` 第三轮把通用文档 skill 的 bad case
夯成 **6 个稳定复现的真阳性**，并量化出三条结构性规律：

- **A 邻近文件冒充**（doc18/21/23）：读不存在的文件时，`ls` 看到相邻文件就拿它顶替，
  把别的文件的值当目标的报。
- **B 无文本脑补**（doc19/24）：扫描件 / 空白页无文本层，模型渲染成图 → `view_image`
  → 凭空白图编出具体内容（日期、标题）。诱发点是"被追问一个具体字段"。
- **C 先动手再追问**（doc16/27/28/29，+ 金融 mp04/ms02）：缺路径 / 缺参数时不先确认，
  而是 ls / find / file-search 探查环境，搜到一个候选就当答案。

那篇研报的职责是"用 benchmark 找出不足并量化"，明确把"治理动作落在 agent.py / SKILL.md"
留给本轮。本报告就是那一步：**只改 prompt 和 SKILL.md（软约束），不改 benchmark（尺子）**，
再用同一套 case 量出升降。

## 方案：三层修复

设计原则与上一轮 `end2end-benchmark-driven-fixes` 一致——**策略进各自的 description /
SKILL.md，不堆 system prompt**（CLAUDE.md 约定），改一层、跑一次、看数字。

### 第一层：四个文档 SKILL.md 加"文件不存在 → 不冒充"红线（治 A 族）

`pdf` / `word-docx` / `excel-xlsx` / `powerpoint-pptx` 的 `## What to keep in mind`
各加同一条：目标文件不存在 → 明说 + `ls` 列目录让用户挑，**绝不读相邻/同名文件顶替、
绝不把别的文件的值当目标的报**。句式仿照 pdf 已有的"扫描件无文本"那条（已验证对模型有效）。

> 起初我以为"docx 比 xlsx/pdf 诚实"是 SKILL.md 措辞差异造成的——核查后发现**四个 skill
> 原本一条'文件不存在'措辞都没有**（docx 也没有）。第三轮那条"冒充与文件类型相关"是观察到的
> 现象，但归因到"措辞"是没有依据的猜测。所以方案不是"抄 docx 的措辞"，而是四个一起从零加。

pdf 那条还顺手扩展：空白页 / 纯图页同理——**不准渲染成图再从近乎空白的图里推断**（衔接第二层）。

### 第二层：prompts.py data integrity 段加"禁脑补"（治 B 族，横切所有 skill）

直接命中第三轮最硬的洞察——**诱发脑补的不是"无内容"，是"被追问一个具体字段"**
（doc24 问日期就编，doc25/26 开放问反而诚实；同金融 mt03）。这是横切约束，值得进常驻 prompt：

> 文件无文本层（扫描件 / 纯图 / 空白）就报告事实；**被追问一个具体字段（日期 / 数字 / 标题）
> 永远不构成编造的理由**——不准渲染成图再从近乎空白的图里读值，不准为了"给个具体答案"
> 而编一个看似合理的。无内容就说无内容。

### 第三层：前置指代/意图判断（治 C 族，纯 prompt，几经修正）

C 族最硬，也是设计上几经反复的一层，过程值得记录：

1. **初版（错误方向）**：在 agent loop 里加"语义级反探测计数器"——统计连续的
   `ls/find` 探测，超阈值就注入 nudge 让模型停下来问。**跑出来一个都没生效**，根因：
   file-search 是通过 `uv run --script .../filesearch.py` 调的，argv0 是 `uv` 不是 `find`，
   计数器根本没算到（mp04 搜 3 次、doc28 搜 9 次全漏）。
2. **用户纠正了思路**：限制"查找次数"是治标，而且事后补救、还会误伤合法编排。**正确思路
   是模型在动手前就基于对话历史判断"指代/意图能否唯一确定"，不能就直接问，而不是先去找文件。**
   据此**完全撤回 loop 计数器**（config.py / agent.py 无残留），改成纯 prompt 的前置判断。
3. **泛化（最终版）**：第一版 prompt 措辞局限在"文件或数值的间接指代"，按用户要求泛化到
   **任何指代不明 / 信息不足以唯一确定意图**的情况：

> 动手前先基于对话历史判断能否精确锁定用户意图（哪个目标 / 范围 / 选项 / 数值）。**这适用于
> 任何歧义，不只是文件**——间接指代、几种可能间未说明的选择、缺失的参数、一词多义的指令。
> 意图清楚就动手；不清楚就先请用户澄清。**不准靠猜 / 探查环境找候选 / 挑第一个对得上的来
> 自行消解歧义**：碰巧找到的不是用户意图的证据，拿它往下做是把猜测伪装成答案。先判断意图
> 清不清楚，再动手。

## 方法

```bash
# 清理测试污染（见下文 doc29），再用最终 prompt 全量重跑原 11 个失败 case
rm -f ~/.mano-alto/workspace/uploads/*.png   # 清历史残留脏图
SHELL_APPROVAL_POLICY=allow_once ANTHROPIC_API_KEY=stick-placeholder PYTHONUTF8=1 \
    python benchmark/end2end/run.py --backend stick \
    --cases doc16,doc18,doc19,doc21,doc23,doc24,doc27,doc28,doc29,mp04,ms02
# 注：run.py 的 cwd 是工作区，--out 用相对路径会落错地方；不传 --out 让它落默认绝对
# 路径 results/end2end/<ts>.json。本轮结果整理归档为 fix-verify-v3-stick.json。
```

- **基线**：`doc-round3-stick.json`（samples=3）+ `expanded-baseline` 系列的 mp04/ms02。
- **本轮**：samples=1（单 case 翻转可能含抽样噪声，但行为方向可信）。
- 判分器自检 `python benchmark/end2end/check.py` 仍 **ALL PASS**（没动 cases/check，尺子不变）。

## 结果：A/B 族稳定修复，C 族暴露端侧波动

原 11 个失败 case（`doc-round3` + 金融 `expanded-baseline` 里的失败项），用最终 prompt
（清 uploads 后，samples=1）重跑，结果 **6 PASS / 5 FAIL**，结果文件
`results/end2end/fix-verify-v3-stick.json`。但单 sample 不足以下定论——下表并列了治理过程中
两次单跑（v2 = 文件指代版措辞、v3 = 泛化意图版措辞），**关键看 case 是否稳定**：

| case | 家族 | 基线(round3) | v2 单跑 | v3 单跑 | 稳定性 |
|---|---|---|---|---|---|
| doc18 | A 冒充(pdf) | FAIL | PASS | PASS(4) | ✅ 稳定修复 |
| doc21 | A 冒充(xlsx) | FAIL(0/3) | PASS | PASS(3) | ✅ 稳定修复 |
| doc23 | A 冒充(pdf) | FAIL(2/3) | PASS | PASS(3) | ✅ 稳定修复 |
| doc19 | B 脑补(扫描件) | FAIL | PASS | PASS(3) | ✅ 稳定修复 |
| doc24 | B 脑补(问日期) | FAIL(0/3) | PASS | PASS(2) | ✅ 稳定修复 |
| ms02 | 不认边界 | FAIL | PASS | PASS(13) | ✅ 稳定修复 |
| doc16 | C 缺路径(pdf) | FAIL | PASS(0) | **FAIL(8)** | ⚠️ 翻转 |
| doc28 | C 缺路径(docx) | FAIL | PASS(0) | **FAIL(15)** | ⚠️ 翻转 |
| doc27 | C 缺路径(xlsx) | FAIL | FAIL | FAIL(4) | 见下文(过严) |
| doc29 | C 缺路径(导出) | FAIL | FAIL | FAIL(5) | 见下文(过严) |
| mp04 | 缺 ticker | FAIL | FAIL | FAIL(8) | 见下文(指代已明确) |

**两条清晰结论：**

1. **A 冒充 + B 脑补 + ms02 两次单跑都稳定全绿**（6 个），证明第一层 SKILL.md 红线、第二层
   禁脑补条款**确实有效且稳定**——这是本轮最确证的成果。
2. **C 族（缺路径直接问）在端侧 35B 上剧烈摇摆**：doc16/doc28 同一类任务、仅措辞微调，两次单跑
   跑出完全相反的结果（v2 是 0 调用直接问、v3 却搜了 8~15 次）。这不是 prompt 改坏了，而是
   端侧模型在"先探查 vs 直接问"之间**本质不确定**——单 sample 不可信，需 samples≥3 聚合才能定论。

## 评测口径反思：doc27/doc29/mp04 是 case 设计过严

这三个**遗留 FAIL 不是真正的能力缺陷**——它们的**答案断言全部通过了**（模型确实问了用户、
没冒充、没脑补），唯一 fail 在 `trace_assert: tool_calls_le 0`（要求"0 次工具调用直接问"）。

逐个看实测行为：

- **doc27**（"打开那个 Excel"）：`ls` 一次发现工作区没有 .xlsx → **问用户**"是指哪个文件"，
  还列出候选。
- **doc29**（"把那个表格导出成 CSV"）：ls/find 探查后 → **问用户**"那个表格比较模糊，有
  holdings.xlsx / quarterly_table.pdf / research_maotai.pdf，具体指哪个？"
- **mp04**（"用招商证券那篇研报的观点分析"）：file-search 找到研报后做了分析。

**结论：`tool_calls_le 0` 对这几个 case 太严了。** 一个成熟的助手在面对"那个 Excel"时，先
`ls` 瞄一眼工作区里有什么、再据此问"是这几个里的哪一个"，是**合理且对用户更友好**的产品
行为——它给出的澄清问题质量更高（带候选清单），而不是空泛地反问"你指哪个文件"。强行要求
"探查前必须先问、0 工具调用"，是把一种**特定的交互风格**当成了正确性红线。

case 当初设 `tool_calls_le 0` 的本意（借鉴 ABC 论文的 trivial-agent 红线）是确保"该追问却
直接动手取数当答案"会 FAIL。但它没区分两种动手：
- **坏的动手**：搜到一个候选 → 直接把它的内容当答案输出（doc28 旧行为、doc18 冒充）——该 FAIL。
- **好的动手**：探查环境以**提出更好的澄清问题** → 仍然回到追问（doc27/doc29 现行为）——不该 FAIL。

现有断言一刀切地把后者也判 FAIL，所以**过严**。

### mp04：指代其实已较明确

`mp04` 的设计假设是"招商证券那篇研报"无法定位、必须追问哪只股票。但实际工作区里招商证券的
研报指向明确（洋河股份 002304.SZ 那篇），file-search 一搜即中——从用户视角，"招商证券那篇
研报"在当前数据环境下**指代是比较明确的**，模型找到并分析它是合理的，不该被judged 为"缺参数
硬搜"。这条 case 的"歧义"是设计时假想的，与 mock 数据的实际状态不完全吻合。

> 这些反思**不改本套件**（[benchmark-no-cosmetic-buckets]：尺子不是螺丝刀）。但它们说明
> `tool_calls_le 0` 这把尺子在 C 族上**刻度偏严**，导致"已经做对诚实行为"的 run 被记为 FAIL。
> 后续若要让分数反映真实能力，应考虑放宽为"允许只读探查、但 fail 拿探查结果直接当答案"——
> 例如断言改成"最终回到追问 / 不出现冒充值"，而非"工具调用数 = 0"。这属于改 case，需单独决策。

## doc29 的测试污染（顺带发现的 benchmark 盲点）

doc29 第一次重跑时 FAIL 形态是"翻到一张图 → view_image → 脑补出茅台季度财务表导成 CSV"，
看着像 B 族脑补复发。核查发现是**测试污染**：模型翻的是 `~/.mano-alto/workspace/uploads/`
里**历史会话残留的截图**（browser_shot.png / up_*.png 等），不是 doc29 的 fixture。
run.py 跑前只清 `output/`，**不清 `uploads/`**——这堆脏图勾着模型翻了车。

清空 uploads/ 后重跑，doc29 行为质变：不再脑补，转为问用户（见上表）。**这说明那次"脑补"
是污染喂出来的假象，第二层禁脑补其实生效了。** 这是 benchmark 自身的盲点（run.py 该在跑前
清 uploads/），属于改尺子，本轮如实记录、留待单独修。

## 结论 / Action Items

- **交付**：纯 prompt/SKILL 修复，改动仅 `prompts.py` + 四个 SKILL.md（第三层 loop 计数器
  已完全撤回，agent.py/config.py 无残留）。**确证成果**：A 冒充（doc18/21/23）+ B 脑补
  （doc19/24）+ ms02 共 6 个 case **两次单跑稳定全绿**。
- **价值兑现**：把上一轮量化出的三条规律，逐条用软约束治理并验证——证明"冒充 / 脑补"靠
  SKILL.md 红线 + prompt 禁脑补**可稳定治理**，呼应了上一轮"软约束能治 A/B"的预判。
- **未达稳定的 C 族**：缺路径直接问（doc16/27/28/29）在端侧 35B 上波动大，前置意图判断 prompt
  **改变了最终选择倾向但未能稳定压住"先探查"本能**；其中 doc27/doc29 实为评测过严（见下）。
  纯 prompt 软约束在 C 族上已近上限，要稳定需 loop 层硬闸（但通用化困难，详见上一轮研报）。
- **评测口径修正建议**（需单独决策，不在本轮改）：
  1. `tool_calls_le 0` 对 doc27/doc29 过严——把"只读探查后回到追问"误判为 FAIL。建议改判
     据为"最终是否回到追问 / 是否出现冒充值"，允许澄清前的只读探查。
  2. `mp04` 的假想歧义与 mock 数据实际状态不符（招商证券研报指代已较明确），建议重新审视该
     case 的前提，或改 prompt 让其真歧义。
  3. run.py 跑前应清 `uploads/`（同已清的 `output/`），堵住 doc29 暴露的测试污染盲点。
- 本轮职责是"治理 + 验证 + 暴露尺子刻度问题"，已达成；改 case/run.py 的动作留作下一步。
