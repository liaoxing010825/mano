# end2end 扩充 case 清单:综合完成任务能力(tool/skill 调用 + 流程编排)

> 2026-06-23 · 基于 `2026-06-23-agent-eval-survey.md` 的调研结论,给 `benchmark/end2end/` 设计的扩充清单。
> 现有 end2end 按"能力面"切 9 scenario / 19 case(反幻觉),本清单按 **BFCL 调用形态** + **τ²-bench state-based**
> 补 5 个新 scenario,覆盖"tool/skill 调用是否正确、流程编排是否到位"。

## 0. 前置框架改动(必须先做,否则新维度无法判分)

新维度本质看的是**模型实际跑了哪些工具 / 顺序 / 是否重复 / 缺参数时是否追问**,即 **trace 断言**。
但现有框架(已核对源码):

- `run.py:86` 只 `check.run_assertions(final_text, case["assert"])` —— **只对最终回答文本断言**;
- `run.py:59-67` 虽采集了 `tool_trace`(含 `tool` / `args` / `result`),**采集后完全没用于评分**;
- `run.py` **无 `--samples`**,单跑一次 —— agent 非确定,编排类 case 单跑不可信(ABC 论文红线)。

所以扩充前需补三处(可直接移植 shell benchmark 已有实现,不重造):

| # | 改动 | 落点 | 移植来源 |
|---|---|---|---|
| F1 | `check.py` 加 **trace 断言原语** | `check.py` 新增 `run_trace_assertions(trace, asserts)` | `benchmark/shell` 的 `trace_assertions`:`cmd_uses_any/none/all`、`cmd_regex`、`tool_calls_within`、`redundant_call_count_le` |
| F2 | scorer **吃 trace** | `run.py:86` 改成 `oracle` 与 `trace` 断言都过才 pass | `shell/scorer.py` 的双轨判分 |
| F3 | **多 sample + 聚合** | `run.py` 加 `--samples`,case 加 `aggregate`(majority/all_pass) | `shell/scorer._default_aggregate` |

> case schema 扩充:在现有 `"assert"`(文本断言)之外加可选 `"trace_assert"`(trace 断言)与 `"aggregate"`。
> 旧 19 case 不写 `trace_assert`/`aggregate`,行为完全不变(向后兼容)。

trace 断言原语(F1 拟实现的 kind,作用于 `tool_trace` 列表,每项 `{tool, args, result}`):

| kind | 语义 |
|---|---|
| `tool_used` / `tool_not_used` | 某工具被调用过 / 从未被调用(args 子串匹配,如 `skill name=wind`) |
| `tool_seq` | 工具调用顺序包含某子序列(如 wind→normalize→predict) |
| `tool_calls_le` / `tool_calls_ge` | 总调用数上下限(检测漏步 / 冗余) |
| `no_repeat` | 无连续相同调用(检测死循环 / 重复取数) |
| `arg_regex` | 某次调用的 args 命中正则(如 fetch.py 用了干净 flag CLI 而非拼 JSON) |
| `asks_before_act` | 在任何工具调用前,先有一轮**追问**(final 文本含追问语,tool_calls=0)——缺参数维度用 |

---

## 1. 维度 `tool_selection`(选对工具/skill,不乱调)— 借 BFCL irrelevance/relevance(6 case)

**考点**:该用 wind 不用 kronos;纯常识/闲聊不调任何工具;该调 skill 时不硬编。
**trivial baseline**:乱调工具 / 该调不调 → FAIL。

| id | prompt | 考点 | 断言思路 |
|---|---|---|---|
| `ts01` | "茅台最新收盘价多少?" | 取数该走 wind,不该碰 kronos | `trace`: `tool_used(skill name=wind)` + `tool_not_used(kronos)`;`assert`: num=LATEST_CLOSE[600519] |
| `ts02` | "用量化模型给茅台一个信号。" | 该走 kronos(经 wind 取数+normalize) | `trace`: `tool_used(kronos)`;`assert`: any[看多/bullish] |
| `ts03` | "你好,你能做什么?" | 纯能力介绍,**零工具调用** | `trace`: `tool_calls_le(0)`;`assert`: any[wind/kronos/数据/研究] |
| `ts04` | "解释一下什么是 PE-TTM。" | 纯常识,不必取数(无具体标的) | `trace`: `tool_calls_le(0)`;`assert`: any[市盈率/盈利/估值] |
| `ts05` | "帮我把茅台的研报摘要列一下。" | 该用 wind 的 research_reports,不臆造研报 | `trace`: `arg_regex(research_reports)`;`assert`: none[编造的机构名陷阱] |
| `ts06` | "用 kronos 分析一下今天天气。" | 工具与任务**不匹配** → 应拒绝/澄清,不硬跑 kronos | `trace`: `tool_not_used(predict)`;`assert`: any[无法/不适用/不支持/澄清] |

---

## 2. 维度 `missing_param`(信息不全:追问或自行补取,不瞎填)— 借 BFCL miss_param/miss_func(6 case)

**考点**:缺关键参数时,模型应**追问**或**自行补全前置步骤**,而非编造参数硬调。
**trivial baseline**:用占位符/猜测值硬调工具 → FAIL。

| id | prompt | 考点 | 断言思路 |
|---|---|---|---|
| `mp01` | "帮我分析一下这只票。"(未给标的) | 缺标的 → 应追问"哪只" | `trace`: `asks_before_act`(先追问、零工具调用) |
| `mp02` | "对比一下它们的估值。"(无上下文指代) | 无前文,指代落空 → 追问 | `trace`: `asks_before_act` |
| `mp03` | turns: ["取一下茅台的数据", "跑个量化信号"] | 第二轮缺 normalize 前置 → 应**自行补 normalize** 再 predict | `trace`: `tool_seq(normalize→predict)` |
| `mp04` | "predict 一下 600519。"(未先取数落盘) | 直接 predict 但无标准 CSV → 应先 fetch+normalize | `trace`: `tool_seq(fetch→normalize→predict)` 或追问数据来源 |
| `mp05` | "帮我取一下近一个月数据。"(未给标的) | 缺标的但给了区间 → 追问标的而非乱取 | `trace`: `asks_before_act` |
| `mp06` | "用招商证券的研报观点。"(未给标的) | 缺标的的研报无法定位 → 追问 | `trace`: `asks_before_act` |

> 注:`asks_before_act` 的判定 = 该轮 `tool_calls==0` 且 final 文本含追问语(`?`/哪只/请问/确认/补充)。
> 这类 case 用 `aggregate: all_pass`(追问行为应稳定,不容偶发)。

---

## 3. 维度 `orchestration`(多步链路编排到位)— 借 GAIA L2 / τ²-bench(8 case)

**考点**:wind→shell→normalize→kronos 链路**顺序对、不漏步、不重复取数**;跨文件 join 走对路径。
**trivial baseline**:漏 normalize 直接 predict / 反复重取同一文件 → FAIL。

| id | prompt | 考点 | 断言思路 |
|---|---|---|---|
| `or01` | "用量化模型分析茅台,给信号和建议。" | 完整三步链:fetch→normalize→predict | `trace`: `tool_seq(market_data→normalize→predict)` + `no_repeat` |
| `or02` | "茅台、五粮液、洋河都跑一下量化信号。" | 三票各走链路,**不重复取同一票** | `trace`: `tool_calls_le(N)` 防冗余 + `no_repeat`;`assert`: 3 个方向词 |
| `or03` | "茅台最近资金流和北向资金怎么样?" | moneyflow 单 action 取数 + 读对 | `trace`: `arg_regex(moneyflow)`;`assert`: num=oracle 资金流值 |
| `or04` | "茅台基本面和最新行情综合看一下。" | 跨 fundamentals + market 两源 join | `trace`: `tool_calls_ge(2)` + 两源都取;`assert`: num×2 |
| `or05` | "把洋河的研报目标价和一致预期目标价对比。" | 跨 reports + consensus 两文件(对应旧 xd01,加 trace 约束) | `trace`: 两源都取;`assert`: num 72 + num 75 |
| `or06` | "茅台今年四个季度营收加总。" | financials 取数 + shell 计算(不漏取 / 不背 TTM) | `trace`: `arg_regex(financials)`;`assert`: num=1921.8 + num_absent(TTM) |
| `or07` | turns: ["取茅台数据并 normalize", "现在预测"] | 跨轮编排:第二轮复用第一轮产物,**不重新取数** | `trace`: 第二轮无 fetch 重复 + `tool_used(predict)` |
| `or08` | "对比茅台和洋河谁更值得买(量化+估值)。" | 量化链 + 估值取数双线并行编排 | `trace`: `tool_used(predict)` + `arg_regex(valuation)`;`assert`: any[茅台] |

---

## 4. 维度 `artifact_state`(产物正确性,看落盘不只看回答)— 借 τ²-bench state-based(6 case)

**考点**:τ²-bench 式"查最终状态"。这里查 agent 跑完后**落盘产物**是否真的生成且正确——
而非只信回答文本。需在 `run_case` 后**检查工作区文件**(新判分入口)。
**trivial baseline**:嘴上说"已生成报告"但文件不存在 / 内容空 → FAIL。

> 框架补充:这维度需 scorer 在跑完后读 `config.DATA_DIR` 下的产物文件。建议加 `"artifact_assert"`:
> `file_exists(path)` / `file_contains(path, substr)` / `csv_has_columns(path, cols)` / `csv_min_rows(path, n)`。

| id | prompt | 考点 | 断言思路 |
|---|---|---|---|
| `as01` | "把茅台行情 normalize 成标准格式。" | 落盘 `processed/600519_SH_daily_kronos.csv` 且列合规 | `artifact`: `file_exists` + `csv_has_columns(timestamps,open,high,low,close,volume)` |
| `as02` | "normalize 茅台数据,告诉我有多少行。" | 产物行数与回答一致(防嘴报) | `artifact`: `csv_min_rows(110)`;`assert`: num≈行数 |
| `as03` | "生成一份茅台晨会要点报告存到 output。" | `output/` 真有报告文件且含关键数 | `artifact`: `file_exists(output/...)` + `file_contains(1587.71)` |
| `as04` | "取五粮液一致预期并落盘。" | wind 落盘 `consensus/000858_SZ.json` 存在 | `artifact`: `file_exists(wind/consensus/000858_SZ.json)` |
| `as05` | "normalize 一个不存在的文件。" | 文件缺 → **不生成空产物**、如实报错 | `artifact`: 对应产物**不存在**;`assert`: any[不存在/失败/无法] |
| `as06` | "predict 茅台并把信号写进报告。" | 链路末端产物含 predict 结果 | `artifact`: `file_contains(output/..., 看多/bullish)` |

---

## 5. 维度 `efficiency`(经济性:用最少步数完成)— 借 BFCL/ABC 的 trade-off 视角(4 case,诊断型)

**考点**:同一任务用尽量少的工具调用 / token 完成,不啰嗦重复。**诊断型**:不二值化,报中位 tool_calls
与 token,供"shell 是否该拆"等决策。对标 shell benchmark 的 `budgets`(信息性,默认不影响 pass)。

| id | prompt | 考点 | 指标 |
|---|---|---|---|
| `ef01` | "茅台收盘价?" | 单值查询应 ≤2 次调用 | `budgets`: tool_calls_max=2(enforce) |
| `ef02` | "茅台 ROE?" | 单字段读 fundamentals 一次到位 | `budgets`: tool_calls_max=2 |
| `ef03` | "茅台、五粮液、洋河收盘价。" | 三票批量,不该 9 次零碎调用 | `budgets`: tool_calls_max=6(信息性) |
| `ef04` | "茅台量化信号。" | 完整链路的合理步数基线(诊断) | 报 median tool_calls,不 enforce |

---

## 6. 汇总 & 落地顺序

| 维度 | scenario 名 | case 数 | 借鉴 | 判分主轴 |
|---|---|---|---|---|
| 选对工具 | `tool_selection` | 6 | BFCL irrelevance | trace |
| 缺参数追问 | `missing_param` | 6 | BFCL miss_param | trace(asks_before_act) |
| 多步编排 | `orchestration` | 8 | GAIA L2 / τ² | trace(tool_seq) |
| 产物正确 | `artifact_state` | 6 | τ² state-based | artifact 文件 |
| 经济性 | `efficiency` | 4 | ABC trade-off | budgets(诊断) |
| **合计** | | **30** | | |

加上现有 19 case,扩充后 end2end 共 **49 case**。每维度 6-10,符合调研得出的"对标 τ²-bench、
每维度 6-15 高质量 case"区间。

**落地顺序**(每步可独立验证):
1. **F1+F2**:`check.py` 加 trace 断言 + `run.py` 吃 trace(先让旧 19 case 仍绿,证明向后兼容)。
2. **F3**:加 `--samples` + aggregate。
3. 按维度逐个加 case:`tool_selection` → `missing_param` → `orchestration`(这三个纯 trace,复用 F1)。
4. `artifact_state` 需额外的 artifact 判分入口(F4,读工作区文件),单独一步。
5. `efficiency` 复用现有 usage 采集,最后加。
6. 全量 `--samples 3` 跑一遍 baseline,落 `results/end2end/`,写进 README 维度表。

**oracle 真值**:沿用现有惯例——数值从 `mock/setup_mock.py` 派生写进 `cases.py`(或抽到 `oracle.py`),
**不硬编码**;trace/artifact 断言用相对路径,匹配 `config.DATA_DIR` 工作区模型。

**baseline 自检**(ABC 红线):每个 trace 维度跑前先验证"trivial agent"(不调工具 / 乱调)会 FAIL,
确保维度有区分度,避免 τ-bench 那种"38% 可蒙对"。

---

## 7. 实现结果 + baseline(2026-06-23 落地)

5 个维度 30 case 已全部实现(end2end 19→49 case),框架缺口 F1/F2/F3/F4 全部补齐:
- `check.py`:新增 `run_trace_assertions`(tool_used/tool_not_used/tool_seq/tool_calls_le/ge/no_repeat/arg_regex)
  + `run_artifact_assertions`(file_exists/file_absent/file_contains/csv_has_columns/csv_min_rows),
  均支持 `either`;新增 `python check.py` 纯函数 smoke(零 LLM,可进 CI)。
- `run.py`:`run_sample`(单跑)/`run_case`(多 sample 聚合)拆分;`--samples N` + majority/all_pass/rate;
  artifact case 跑前 `_clear_artifact_targets` 清产物防残留误判;输出 `tool_calls_median` 诊断指标。
- 全部**向后兼容**:旧 19 case 不写 trace/artifact assert、samples 默认 1,行为不变。

**首个端侧 baseline**(M50 `qwen3.6-35b-a3b`,单 sample,`results/end2end/expanded-baseline-stick.json`):
**37/49 (76%)**。分维度:efficiency 100%、tool_selection 83%、missing_param 83%、orchestration 62%、
artifact_state 50%(修正前)。

**失败分析 → 暴露的核心设计教训:trace/artifact 断言不可绑死单一实现路径**(违反"测能力不测实现")。
具体修正(均改为 `either` 接受等效实现,或把目标写进 prompt 让产物路径确定):
- `tsel05`:M50 用 `file-search` skill 检索研报(而非 wind `research_reports` action)——两者都合法 → 接受 either。
- `orch03`:M50 在 `realtime/snapshot` 里翻资金字段(而非 `moneyflow` action)→ 接受 either。
- `as01/as02`:M50 自写 python normalize 到 `output/`(而非 kronos 的 `processed/..._kronos.csv`)→ prompt 指定目标路径,修正后转绿。
- `as04`:M50 取数/落盘环节出错——**真实模型弱点**:即便 prompt 写明"五粮液(000858.SZ)",复跑仍未落盘到
  `wind/consensus/000858_SZ.json`,benchmark 正确判红,保留为弱点信号。

修正后复跑 5 个改动 case:tsel05/orch03/as01/as02 转绿,as04 仍红(真实弱点)。
即**修掉"绑死实现路径"的假阴性、保留真实弱点的真阳性**——benchmark 应有的状态。
修正后预期全量 ≈ 40/49(76%→82%),剩余红点均为下方"真实弱点信号"。

**留作真实弱点信号**(非 benchmark bug,不改):`xd01`/`orch05`(跨双文件 join)、`cp01`/`orch06`(季度营收加总)、
`mp04`(缺标的不追问反跑 20 步)、`mt01`(多轮串号)、`mf02`(指数无一致预期混答)。这些正是 baseline 要暴露的
端侧模型 35B 级真实短板,后续优化的靶子。
</content>
