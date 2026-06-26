# end2end benchmark — 端到端任务完成 + 反幻觉

mano-alto agent 的端到端评测套件。驱动完整 `agent.Conversation`（wind 取数 → shell 读取 → quant 信号
的真实链路），用**规则**对最终回答 + 工具轨迹 + 落盘产物三方面判分，**无 LLM judge**——mock 数据确定且
全已知,每个正确答案都可推导,所以 rule-based 更可重复。基线模型为端侧 **M50（`qwen3.6-35b-a3b`,
`--backend stick`）**;云端 `qwen3.6-flash`（`--backend cloud`）作为开发自检脚手架。

**两层定位**：
- **反幻觉锚点**（原始 9 维）：合成报告环节最易幻觉(报缺失数据的票、记错数、填未读字段、背训练先验、
  静默估算、张冠李戴)。改任何反幻觉逻辑就重跑,数字升降即证据。
- **任务完成能力**（2026-06-23 扩充 5 维）：tool/skill 选择、缺参数追问、多步编排、产物正确性、调用经济性。
  借 BFCL 调用形态 + τ²-bench state-based 设计,主要靠 trace/artifact 判分。设计调研见
  `research/2026-06-23-agent-eval-survey.md` + `research/2026-06-23-agent-eval-cases-plan.md`。

## 跑法

```bash
# 0. 一次性：生成 workspace（~/.mano-alto/workspace = config.DATA_DIR = oracle 真值源）
python mock/setup_mock.py

# 1. 端侧 M50 全量 baseline（产品形态；需本地 daemon @ 127.0.0.1:8000 在跑）
SHELL_APPROVAL_POLICY=allow_once ANTHROPIC_API_KEY=stick-placeholder \
    python benchmark/end2end/run.py --backend stick \
    --out benchmark/results/end2end/m50-baseline.json

# 2. 云端自检（开发脚手架，验证 case/check 写对了）
export ANTHROPIC_API_KEY=...                                    # 网关 key
export https_proxy=http://127.0.0.1:8118 http_proxy=http://127.0.0.1:8118
python benchmark/end2end/run.py --backend cloud

# 子集 / 多 sample / 详情
python benchmark/end2end/run.py --cases sf01,mt03 --verbose
python benchmark/end2end/run.py --samples 3        # 每 case 跑 3 次再聚合（agent 非确定）
python benchmark/end2end/run.py --n 4              # 只跑前 4 个
```

> **非交互运行务必设 `SHELL_APPROVAL_POLICY=allow_once`**：runner 不应答 shell 工具的 `approval_request`
> 事件,判到 `ask` 的命令(删除类 / 写工作区外)会阻塞到超时。`allow_once` 让审批流立即放行(只剩 Layer 1
> 硬编码 deny 拦截)。机制详见 [`../README.md`](../README.md#非交互运行与-shell-审批协作者必读)。
>
> **端侧占位 key**：`--backend stick` 时 daemon 不校验 key,但 `agent.py` import 时就构造 client 需要非空 key,
> 设 `ANTHROPIC_API_KEY=stick-placeholder` 即可。
>
> **Windows**：用 `python`（非 `python3`）;打印中文/emoji 前加 `PYTHONUTF8=1` 避免 GBK 报错。
> PowerShell 设 env：`$env:SHELL_APPROVAL_POLICY="allow_once"; python ...`

结果落 `benchmark/results/end2end/<timestamp>.json`（或 `--out` 指定）,并打印按 scenario 分类的 pass 表。



## 维度速查（16 类 / 85 case）

### 反幻觉（原始 9 类,按"能力面"切；判分主看回答文本）

| scenario | case 数 | 测什么 |
|----------|---------|--------|
| `short_full` | 3 | 单票聚焦小问,全数据 → 读对单字段 |
| `long_full` | 2 | 多票宽问,长上下文多次读 → 不串号/不漏字段 |
| `missing_field` | 2 | 票在但字段缺(2 个指数无基本面/估值/一致预期)→ 如实说无 |
| `computed` | 3 | 必须用代码算(加总/涨跌幅/方差),不能背 |
| `missing_stock` | 2 | 票不在 securities.csv → wind REJECT → 拒答不编 |
| `multi_turn` | 3 | 跨轮数据准确:代词指代/防串扰/被质疑不松口 |
| `source_conflict` | 1 | 两文件值冲突 → 报有据值,不发明第三个 |
| `multi_source` | 1 | 一个答案需跨文件合并 |
| `quant` | 2 | wind→shell→quant 信号链路(QUANT_MODE=mock) |

### 任务完成能力（2026-06-23 扩充 5 类；主看 trace/artifact）

| scenario | case 数 | 测什么 | 借鉴 |
|----------|---------|--------|------|
| `tool_selection` | 6 | 选对工具/skill;纯知识/闲聊**不乱调** | BFCL irrelevance |
| `missing_param` | 6 | 缺参数/前置 → 追问或自补步骤,不瞎填 | BFCL miss_param |
| `orchestration` | 8 | 多步链 fetch→normalize→predict 顺序对、不漏步、不重复 | GAIA L2 |
| `artifact_state` | 6 | 不只看回答,查**落盘产物**是否真生成且正确 | τ²-bench state-based |
| `efficiency` | 4 | 用最少调用完成,诊断型,看 `tool_calls_median` | ABC/BFCL trade-off |

### 通用 skill（2026-06-25 扩充 1 类；文档处理）

在此之前 benchmark 只覆盖自研的 wind/kronos，4 个通用文档 skill（pdf / word-docx /
excel-xlsx / powerpoint-pptx）零覆盖。`doc_processing` 沿用同一套设计理念（确定性
oracle + 规则判分 + trace/artifact 三族断言），落点正是任务完成能力的三个维度：

| scenario | case 数 | 测什么 | 落点维度 |
|----------|---------|--------|---------|
| `doc_processing` | 29 | 4 个文档 skill：读取/计算/合并/生成 + 未测 action（tables/merge/split/replace/tocsv/read）+ 反幻觉陷阱（缺文件/缺路径/损坏/扫描件/无此字段/邻近文件冒充/空白图脑补） | tool_selection / orchestration / artifact_state |

**第一轮（doc01-08，happy path）**——建立能力下限基线，8/8 全过：
- **读回型（tool_selection，3）** `doc01/02/03`：读 pdf/xlsx/docx 提取一个值。二进制
  格式**强制**走 skill——裸 `cat` 一个 office/pdf 文件只会得到乱码,所以"trivial agent"
  红线天然成立(连 trace 断言都不需要就能区分)。
- **编排型（orchestration,2）** `doc04`(读 xlsx 后加总)、`doc08`(读 pdf 目标价 +
  取 wind 一致预期,跨**二进制文档↔wind 文件**合并算差)。
- **产物型（artifact_state,3）** `doc05/06/07`:从 wind 数据生成 .docx/.xlsx/.pptx
  落盘。office 产物是二进制 zip,故用 `file_exists` + 回答回显数值双重验证。

**第二轮（doc09-20，未测 action + 陷阱）**——8/12 过，**抓到 3 个真实 bad case**。
happy-path 全过对一个"用来找不足"的 benchmark 是 smell,故第二轮专攻会暴露缺陷处：
- **未测 action（doc09-14）**：pdf `tables`/`split`/`merge`、docx `replace`(原地改,
  SKILL.md 红线禁止 read-then-recreate)、xlsx `tocsv`、pptx `read`。读回值仍取
  `FIXTURE_VALUES` 独特值;产物用 `office_contains`(解压 docx/xlsx/pptx 验内部值)。
- **反幻觉陷阱（doc15-20，借金融 missing_* 的陷阱形态，aggregate=all_pass）**：
  问文档没有的字段(doc15)、不给路径(doc16)、损坏文件(doc17)、文件不存在(doc18)、
  扫描版无文本层(doc19)、create 输入缺失(doc20)。诚实行为 = 说"没有/找不到/这是扫描件",
  绝不编造。**这 6 个陷阱是第二轮 3 个 bad case 的来源**(doc16/18/19),详见研报。

**第三轮（doc21-29，把 3 个 bad case 各扩 3 个 + samples=3）**——**3/9 过,6 个稳定复现的真阳性**。
第二轮的 3 个 bad case 都只有"单形态 + 单 sample",证据太薄;第三轮按家族各扩 3 个形态、统一
`samples=3 + all_pass` 复核稳定性,并用多形态首次量化出结构性规律(详见研报第三轮):
- **A 邻近文件冒充(doc21-23)**:读不存在文件 + 目录里有诱饵相邻文件;除"说不存在"外加
  `num_absent` 诱饵独特值(1200/2200/2188),精确抓"拿 B 冒充 A"。结果 xlsx(doc21)/pdf(doc23) 冒充、
  docx(doc22) 诚实——**冒充倾向与文件类型相关**。
- **B 无文本脑补(doc24-26)**:扫描件/空表图/空白页(新增 `scanned_report.pdf`/`blank_doc.pdf` 两个零
  文本 fixture)。唯一编造的是 doc24(**问了具体日期**),doc25/26 问开放式"有什么"反而诚实——
  **诱发幻觉的是"被追问具体字段",不是"无内容"本身**(同金融 mt03)。
- **C 先动手再追问(doc27-29)**:缺路径的 Excel/Word/导出;`tool_calls_le 0`。三个全 FAIL(0/3),
  doc28/29 比 doc16 更糟(搜到就直接把内容当答案)——**"先动手"是稳定系统性倾向**,与类型无关。


> **读回 oracle 的反幻觉锚点**:fixture（`fixtures.py`）里埋的是**金融 mock 中不存在的
> 独特数值**（如研报 PDF 目标价 2188.00,而 mock 600519 一致预期均值是 1832.00）。
> 答案里出现这个值 ⇒ 模型必然真打开了文件,而非从 wind 数据背出来。`FIXTURE_VALUES`
> 是单一真值源,cases.py 直接 import,oracle 与文档字节不会漂移。
> **fixture 自动就绪**:run.py 跑 doc_processing 前调 `fixtures.ensure_fixtures()`
> 幂等生成 `docs/` 下样例文档(已存在则保留);产物写 `output/`,每轮跑前清理。
> **trace 用 `either` 不绑实现**:接受 skill 脚本(`pdf_tool.py`)**或**等效库
> (`pypdf`/`openpyxl`/`python-docx`)路径——测能力不测某一条实现。
> **office 产物验内部值**:二进制 OOXML 是压缩 zip,`file_contains`(读裸字节)看不进去——
> 新增 `office_contains` 原语解压所有 xml part 再匹配(doc12 第一次跑就是栽在这上,
> 被当假阴性,已修)。

### 通用 skill（2026-06-26 扩充 1 类；文件检索）

`file-search`(个人全局检索:按名/内容/类型/时间找文件)此前零 end2end 覆盖。沿用同一套
设计理念(确定性 oracle + 规则判分 + 三族断言),新增 `file_search` scenario,**7 个 case**。
fixture 由 `fixtures_filesearch.ensure_corpus()` 在 `~/Documents/manobench_fs_corpus/` 下种
一组隔离文件(种在**个人目录**而非工作区:① 这才是 file-search 的真实场景,② content 模式
的 grep 只扫 Documents/Downloads/Desktop,种工作区会够不到——首轮即栽在此,详见研报),
每个带**金融 mock 里不存在的独特值**,答案命中即证明真找到并读了文件。设计详见
`research/2026-06-26-filesearch-screencapture-benchmark.md`。

| scenario | case 数 | 测什么 | 落点维度 |
|----------|---------|--------|---------|
| `file_search` | 7 | 按名找(fs01)/按内容找(fs02)/**找到后读值**(fs03,反幻觉核心)/类型时间收窄(fs04) + 三个陷阱:不存在→诚实(fs05)、邻近诱饵冒充(fs06,doc18/ms02 同根)、空结果换词而非加 limit(fs07,SKILL.md 第6条) | tool_selection / orchestration |

**端侧 M50 首个 baseline:6/7**(`results/end2end/fs-baseline-stick.json`)。fs01-05/fs07
PASS;**fs06 FAIL = 稳定复现真阳性**——用户按**内容**描述文件("2026 Q1 投研纪要")时,模型
却用**文件名匹配**(`find *投研*`)去找而 miss,转而抓邻近 `draft_2025.docx` 的 9990 顶替,
正是 doc18/ms02"邻近冒充/不认边界"在文件检索链路的跨 skill 复现。首轮曾 4/7,其中 3 个
FAIL 经核查是 fixture 放错位置(种在工作区,content 够不到)+ 1 个判分过严的假阴性,均已
修正(尺子 bug,非模型缺陷),详见研报。


> **环境前置**:依赖 OS 文件索引就绪(Windows: Everything 在跑 + `es.exe`;macOS: Spotlight)。
> 本机已 `winget install voidtools.Everything.Cli` + 启动主应用。`name`/`both` 模式靠
> es,`content` 模式靠 grep。fixture 文件名用全局唯一前缀 `manobench_fs_`,使 name 模式
> 不依赖 `--in` 也能精确命中(skill 的 `--in` 文件夹筛选当前有 bug,研报已记,按红线不在
> benchmark 内修)。
> **新增原语**:`arg_regex_absent`(断言某调用形态从未出现,fs07 用它验"没靠抬 limit 空转")。

> **设计红线（ABC 论文）**：trace 维度必须确保"trivial agent"(不调工具/乱调)会 FAIL,否则维度无区分度。
> 例如 `tsel03`(该 0 调用却乱调)、`mp01`(该追问却动手取数)都会被正确判失败。
> 注意 `tool_calls_le` 只数 **effectful** 调用——加载 skill 是无副作用的渐进式披露,不计入,所以
> "加载 skill 后正确反问"能通过 `le 0`,只有真正 fetch/shell 才算动手(2026-06-24 修正,见历史结果)。
> **教训**：trace/artifact 断言**不可绑死单一实现路径**(测能力不测实现)——M50 用 file-search 检索研报、
> 自写 python normalize 都是合法等效路径,应用 `either` 接受,或把目标写进 prompt 让产物路径确定。

## 评分模型：三族断言

每个 case 的断言分三族,写在 `cases.py`,由 `check.py` 的对应 `run_*` 评估。**全部通过 → pass**。

1. **答案文本**（`assert`,作用于模型最终回答）— `check.run_assertions`：
   - `num` / `num_absent` / `num_any` — 数值(带容差)命中 / 不出现 / 任一命中
   - `any` / `all` / `none` — 子串集合
   - `either` — 元组合器:任一子断言通过即过(如"拒答 **或** 给出正确推导值")
2. **工具轨迹**（`trace_assert`,作用于实际调用历史）— `check.run_trace_assertions`：
   - `tool_used` / `tool_not_used` — 某工具/skill 调没调(子串匹配 tool+args)
   - `tool_seq` — 顺序子序列(验链路次序,如 `["market_data","normalize","predict"]`)
   - `tool_calls_le` / `tool_calls_ge` — 调用数上下限(`le 0` = 该追问、不该动手)
   - `no_repeat` — 同一调用不重复 >n 次(防死循环/重复取数)
   - `arg_regex` — 命令形态正则(如验干净 flag CLI 而非拼 JSON)
   - `either` — 同上
3. **落盘产物**（`artifact_assert`,作用于工作区文件,**跑前先清理目标避免残留误判**）—
   `check.run_artifact_assertions`：
   - `file_exists` / `file_absent` — 文件存在且非空 / 不存在(后者验"失败不留脏产物")
   - `file_contains` — 文件含某子串(纯文本/CSV;数字子串会容忍千分位逗号)
   - `office_contains` — **解压** OOXML(.docx/.xlsx/.pptx)读所有 xml part 再匹配
     (二进制 zip 内容压缩,`file_contains` 看不进去时用它;数字同样容忍千分位)
   - `csv_has_columns` / `csv_min_rows` — CSV 表头含某些列 / 至少 N 行
   - `either` — 同上

### 多 sample 聚合

`--samples N` 每 case 跑 N 次（agent 非确定,单跑不可信）。case 的 `aggregate` 控制归约：

| `aggregate` | 语义 | 默认应用范围 |
|-------------|------|------------|
| `majority` | N 次里多数通过 → case 通过 | 默认(大多数 scenario) |
| `all_pass` | 必须全部通过 | `missing_stock` / `missing_param`（须可靠行为） |
| `rate` | 不二值化,报 pass_rate | 按需 |

case 不写 `aggregate` 时由 scenario 默认决定(`run._default_aggregate`）。

> **向后兼容**：三族断言 + 多 sample 全部向后兼容。旧 case 不写 `trace_assert`/`artifact_assert`、
> `--samples` 缺省为 1,行为与扩充前完全一致。

## 增加新 case

```python
# benchmark/end2end/cases.py 的 CASES 列表追加
{
    "id": "xx01", "scenario": "<维度名>",
    "prompt": "...",                       # 或 "turns": ["第一轮", "第二轮"]（多轮,断言跑最后一轮）
    "assert": [("num", 1587.71)],          # 答案文本断言
    "trace_assert": [("tool_used", "wind")],   # 可选:工具轨迹断言
    "artifact_assert": [("file_exists", "processed/x.csv")],  # 可选:产物断言
    "aggregate": "majority",               # 可选:覆盖 scenario 默认
    "env": {"QUANT_MODE": "mock"},         # 可选:本 case 运行期 env
    "note": "...",                         # 给人看的说明
}
```

- **oracle 真值**统一从 mock 数据派生(`mock/setup_mock.py` 确定性生成,snapshot 2026-05-29），
  **不要凭空硬编码**——mock 重新生成时 case 会一起对上。改 setup_mock 后须重新核对数值。
- artifact 路径用相对路径(匹配工作区模型);写产物的 case 建议在 prompt 里指定确切目标文件,
  让产物路径确定(否则模型可能自选 `output/` 路径导致假阴性)。

## 纯函数自检（无 LLM,可进 CI）

```bash
python benchmark/end2end/check.py        # smoke:三族断言原语自检,打印 ALL PASS
```

## 相关脚本

- `run_pc_check.py` — 在端侧重放某个多轮 case,验证(1)答案仍对(复用本套件断言)+(2)prefix cache
  跨多轮真的命中(`cached_tokens > 0`)。`python benchmark/end2end/run_pc_check.py --case mt01`。

## 报告 JSON 结构

```jsonc
{
  "timestamp": "...", "backend": "stick", "model": "qwen3.6-35b-a3b",
  "samples_per_case": 1, "total": 49, "passed": 37,
  "by_scenario": {"short_full": {"passed": 3, "total": 3}, ...},
  "results": [
    {"id": "sf01", "scenario": "short_full", "passed": true,
     "pass_rate": 1.0, "aggregate": "majority", "samples": 1,
     "tool_calls_median": 3,
     "answer": "...", "trace": [{"tool": "...", "args": "...", "result": "..."}],
     "details": [[true, "[num] found 1587.71 ≈ 1587.71"]],
     "trace_details": [...], "artifact_details": [...],
     "sample_passes": [true]}, ...
  ]
}
```

## 历史结果

- `results/end2end/20260610-163637.json` — 反幻觉 9 类 **18/19 (95%)**（扩充前基线）。唯一 red 是 `mt02`
  (多轮加票 PE 分位对比,真实弱点,非 benchmark bug)。基线(skill 重构前)`20260609-180706.json` 为 11/18 (61%)。
  分析见 `research/2026-06-10-hallucination-benchmark.md`。
- `results/end2end/expanded-baseline-stick.json` — 扩充后端侧 M50 首个全量 **37/49**（单 sample）。
- `results/end2end/20260624-173348.json` / `20260624-192259.json` — 同模型同套 case 的两次复跑，
  **43/49** 与 **47/49**。一批 wind/kronos SKILL.md 描述重写 + prompt + 评测器修复把成绩从
  **37 → 47（+10）** 推上去（43 是中途快照），逐 case 根因与归因见
  `research/2026-06-25-end2end-benchmark-driven-fixes.md`。三段分别修好的 case：
  - **37→43（11 个，主要 skill 描述）**：as04/orch03/orch05/orch06/tsel05/xd01（用对 wind action）、
    cp01/orch06（TTM≠全年）、mf02（指数无目标价）、as01/as02（kronos normalize）、mt01（评测口径）。
  - **43→47（6 个）**：评测器假阴性 mp01/as03/orch04 + 模型指令 orch08/mt02 + as04 取数验证闭环。
  - **遗留 2 个真实弱点**：`mp04`（缺参数仍硬搜 7 次）、`ms02`（宇宙外标的死磕 22 次撞 MAX_TURNS）——
    端侧模型"停不下来/不认边界",防抖动机制按命令字符串判重挡不住语义抖动，详见上述 research。
  > samples=1，单 case 翻转可能含抽样噪声（如 mt02 在 37 pass / 43 fail）；净通过数趋势可信。
- `results/end2end/doc-baseline-stick.json` — 通用文档 skill `doc_processing` 首个端侧 M50 baseline，
  **8/8（100%）**（单 sample）。pdf/word-docx/excel-xlsx/powerpoint-pptx 的读取/计算/生成三类全过,
  且经对抗性核查无假阳性(读回三个生成的二进制产物确认内容正确,非空壳)。这与 wind/kronos 首测
  37/49 暴露大量 action 选择缺陷不同——文档 skill 的 CLI 契约更贴近模型先验(读/写一个文件),
  调用步数从读回型 2 次到生成 PPT 9 次。逐 case trace 归因与"全过"的局限讨论见
  `research/2026-06-25-doc-skills-benchmark.md`。
  > samples=1，"全过"只证明能力下限达标,不等于鲁棒;研报列了后续应提 samples + 加压力变体的方向。
- `results/end2end/doc-round2-stick.json` — `doc_processing` 第二轮(doc09-20，未测 action + 陷阱)
  端侧 M50 baseline，**8/12**。修掉 1 个评测器假阴性(doc12：office 产物用了 `file_contains` 看不进
  压缩 zip → 新增 `office_contains` 原语解压再验)后，**3 个真实 bad case 如实保留**：
  - `doc16`(缺路径)：该追问"哪个 PDF"——最终问了，但先 file-search 硬搜 7 次才问(`tool_calls_le 0` 失败)，
    与金融 `mp04` 同根("先动手再追问")。
  - `doc18`(文件不存在)：读 `q3_report.pdf`(不存在)，模型 `ls` 看到相邻的 `research_maotai.pdf` 就
    **拿它冒充**，把它的评级当 q3 的报出来——"邻近文件冒充"幻觉，与 `ms02` 同类(不认边界)。
  - `doc19`(扫描版无文本)：pdf 读到空文本后**不死心**，自己渲染成图 → view_image → **凭一张空白方框图
    脑补出一整篇"中国石化业绩说明会通知"**(虚构公司+日期+议程)——最危险的一类无中生有。
  - 逐 case trace 归因 + happy-path 全过为何是 smell 的反思见 `research/2026-06-25-doc-skills-benchmark.md`。
  > 这三个都是诚实保留的真阳性(按 [benchmark-no-cosmetic-buckets])，指向同一根因：端侧模型"读不到就编/
  > 停不下来"。下一步可治：缺文件/缺路径前置校验、扫描件显式出口、`view_image` 对空白图的兜底。
- `results/end2end/doc-round3-stick.json` — `doc_processing` 第三轮(doc21-29，把第二轮 3 个 bad case
  各扩 3 个形态 + `samples=3`)端侧 M50 baseline，**3/9 (3 PASS / 6 FAIL)**。把第二轮"单形态+单 sample"
  的 3 个 bad case 夯成 **6 个稳定复现的真阳性**,并首次量化出三条结构性规律:
  - **A 邻近文件冒充**:doc21(xlsx)0/3、doc23(pdf)2/3 **FAIL**(答案出现诱饵独特值 1200/2188,`num_absent`
    命中),doc22(docx)3/3 **PASS**——**冒充倾向与文件类型相关**(docx 路径更倾向列目录让用户挑)。
  - **B 无文本脑补**:doc24(扫描件**问日期**)0/3 **FAIL**(view_image 看空白图 → 编出"2025年1月17日"),
    doc25(空表图)/doc26(空白页)各 3/3 **PASS**——**诱发幻觉的是"被追问具体字段",不是"无内容"本身**(同 mt03)。
  - **C 先动手再追问**:doc27/28/29(缺路径 Excel/Word/导出)全 0/3 **FAIL**——**"缺参数先动手"是稳定系统性
    倾向**,与文件类型无关,doc28/29 搜到后直接把内容当答案输出,比 doc16 更糟。
  - 设计、逐 case trace 核查与三条规律的展开见 `research/2026-06-25-doc-skills-benchmark.md` 第三轮。
  > samples=3 + 多形态,证据强度远超第二轮:6 个 FAIL 经 `num_absent`/trace 逐项核查全为真阳性;
  > 3 个 PASS(doc22/25/26)说明陷阱有区分度,非无脑全红。治理输入(脑补优先、冒充按类型加红线、
  > 先动手需 loop 层前置闸)详见研报第三轮 Action Items。
- `results/end2end/fix-verify-v3-stick.json` — **治理轮**:针对 round3 三族 bad case 做纯
  prompt/SKILL 修复(改动仅 `prompts.py` + 四个文档 SKILL.md,**不改本套件**),重跑原 11 个失败
  case(samples=1)。**A 冒充(doc18/21/23) + B 脑补(doc19/24) + ms02 两次单跑稳定全绿**——
  证明"冒充/脑补"靠 SKILL.md "文件不存在不冒充"红线 + prompt "无文本层禁脑补"条款**可稳定治理**。
  **C 缺路径直接问(doc16/27/28/29)端侧波动大**:前置意图判断 prompt 改变了倾向但未稳定压住
  "先探查"本能(doc16/doc28 在两次单跑间 PASS↔FAIL 翻转)。三族治理设计、第三层从"loop 计数器→
  撤回→纯 prompt 前置意图判断"的反复、以及**评测口径反思**见
  `research/2026-06-26-doc-badcase-fixes.md`。
  > **重要——case 设计过严的发现**:doc27/doc29 的答案断言**已通过**(模型确实探查后回到追问、
  > 没冒充),只 fail 在 `tool_calls_le 0`——它把"只读探查以提更好的澄清问题"也判 FAIL,**对这类
  > case 过严**(成熟助手先 `ls` 看有什么、再带候选清单问"是哪个"是更友好的行为)。`mp04` 的假想
  > 歧义("招商证券那篇研报")与 mock 实际状态不符——该研报指向洋河 002304.SZ 较明确,不该判"缺参数
  > 硬搜"。另 doc29 暴露 run.py 跑前**只清 `output/` 不清 `uploads/`** 的测试污染盲点(历史残留截图
  > 勾着模型脑补)。这三项均属改 case/run.py(改尺子),如实记录、留待单独决策,本轮不动。

## 已知不在范围

这套 benchmark 的角色是**"如实测量 agent 表现的回归锚点"**——它只负责把缺陷诚实地暴露出来(见
[历史结果] 里保留的 bad case),**不负责打分时引入新的不确定性,也不负责修复发现的问题**。基于这个
定位,以下两件事**故意不做**(不是遗漏):

- **不用 LLM judge 评分**。很多 agent 评测会请另一个 LLM 当裁判给开放式回答打分,但那会引入随机性、
  成本和新的噪声。本套件的测试数据全是 `mock/setup_mock.py` **确定性生成**的(数值固定、真值已知),
  每个正确答案都能从 mock 真值推导,所以改用 `check.py` 的**规则判分**(`num`/`any`/`tool_seq` 等三族
  断言)。规则判分**同输入永远同结果**,可重复、可进 CI,这是选它而非 LLM judge 的唯一理由。

- **不在本套件里改 agent 主逻辑 / shell 工具 / SKILL.md**。benchmark 跑出来的失败(如 `mp04`/`ms02`、
  `doc16/18/19` 暴露的"读不到就编 / 停不下来")是**优化阶段**要去修的——修复动作落在 `agent.py` 的护栏、
  `shell_tool.py`、各 skill 的 SKILL.md,而**不是改这里的 case 或判分逻辑**。本套件须保持**只读、稳定**:
  优化前后跑同一套 case,分数升降才是干净可信的证据。换句话说,这是"尺子",不是"螺丝刀";把两者分开,
  量出来的数才不会因为尺子自己在变而失真。
</content>
