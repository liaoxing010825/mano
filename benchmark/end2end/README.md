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



## 维度速查（14 类 / 49 case）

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
   - `file_contains` — 文件含某子串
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
