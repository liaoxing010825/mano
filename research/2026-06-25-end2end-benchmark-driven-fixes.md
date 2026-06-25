# end2end benchmark 驱动的修复：评测器假阴性 + 模型真实缺陷

- **Date**: 2026-06-25 GMT+8
- **Author**: 廖星
- **Machine**: DESKTOP-EUALFEF
- **Status**: verified
- **Related**: `benchmark/end2end/`、`research/2026-06-23-agent-eval-cases-plan.md`、`prompts.py`、`skills/{wind,kronos}/SKILL.md`

## 背景 / 动机

end2end 反幻觉评测（49 case / 14 维度，mock 为 oracle，规则判分无 LLM judge）在
端侧真实模型 `qwen3.6-35b-a3b`（`--backend stick`，samples=1）上跑出 **43/49**。
逐个看 6 个 FAIL，发现它们不是同一类问题——**一半是评测器自己的假阴性，一半是模型真实缺陷**。

按 [benchmark-no-cosmetic-buckets] 的原则，benchmark 的目的就是找不足来优化，所以
不能把这两类混为一谈：评测器 bug 要修（否则它在冤枉一个本来正确的 agent），模型缺陷
要靠改 prompt / skill 描述去治，剩下治不动的如实留为 FAIL。

本文记录这一轮按结果驱动的两类改动，以及改完后的复跑结果。

## 方法

跑评测 → 逐个 FAIL 看 `trace`（实际工具调用流水）+ `answer` + 判分明细 → 归因到
"评测器误判" 还是 "模型行为错" → 分别改 → 复跑同一套 49 case。

可复现命令（端侧，非交互需放开审批，见 [shell-benchmark-run-conventions]）：

```bash
SHELL_APPROVAL_POLICY=allow_once python benchmark/end2end/run.py --backend stick
```

判分器自带 smoke test：`python benchmark/end2end/check.py`（含本轮新增的
skill-only / 千分位两条用例）。

## 结果：6 个 FAIL 的归因

| case | 场景 | 表面现象 | 真因 | 归类 |
|---|---|---|---|---|
| `mp01` | missing_param | 没给股票代码，agent 加载 wind skill 后**正确反问"要哪只票"**，却判 FAIL | `tool_calls_le 0` 把 skill 加载算成了一次工具调用 | 评测器假阴性 |
| `mp04` | missing_param | 同上，但 agent 加载后**没反问、硬查了 6 次** | 模型不肯反问、关键词硬刚 | 模型缺陷 |
| `as03` | artifact_state | 报告落盘了，但判 `file_contains "1587.71"` 失败 | 报告里写成 `1,587.71`（千分位逗号），子串匹配不到 | 评测器假阴性 |
| `orch04` | orchestration | 要求读 fundamentals + market_data 两源，judge 说没调 `market` | agent 用 `&&` 把多个 fetch 串在一条 shell 里，args 被截断到 200 字符，尾部 `market_data` 看不见 | 评测器假阴性 |
| `orch08` | orchestration | 量化+估值二路 judge，judge 说没调 `predict` | 模型用估值/基本面替代了量化信号，**没真跑 predict** | 模型缺陷 |
| `mt02` | multi_turn | 第二轮换主体（问另一只票的 5 年 PE 分位 4.2），取不到该数 | 模型去 `market_data` 日线里算 5 年分位（窗口只有百来根，根本算不出），没用 `valuation` 现成的 `pe_pctl_5y` | 模型缺陷（描述没说清） |

→ 3 个评测器假阴性（mp01 / as03 / orch04），3 个模型缺陷（mp04 / orch08 / mt02）。

### 一、评测器假阴性修复（`check.py` / `run.py`）

这些改动**不放水**——它们是让 benchmark 停止冤枉本来正确的行为。

1. **`tool_calls_le` 只数 effectful 调用，排除 `skill`**（`check.py`）。
   加载 skill 是无副作用的渐进式披露（只往对话注入参考文本），不是"动作"。一个
   "加载 wind → 发现没给代码 → 反问用户" 的 agent 应当通过 `tool_calls_le 0`；只有
   真正的 fetch/shell 才算一次行动。修掉 mp01。新增 smoke 用例
   `trace.calls_le0-skill-only` 锁死这条语义。

2. **`file_contains` 容忍千分位逗号**（`check.py`）。当断言子串是个数字时，把文件文本
   里的逗号去掉再比一次——报告把收盘价写成 `1,587.71` 是正确排版，不该判 FAIL。修掉
   as03。新增 smoke 用例 `artifact.contains-thousands`。

3. **trace 里 args 截断从 200 → 1000 字符**（`run.py`）。agent 常用 `&&` 在一条 shell
   命令里串几个 fetch，200 字符会砍掉靠后的 action（如尾部的 `market_data`），导致
   `tool_used` 子串匹配假性 MISS。修掉 orch04。

4. **`_clear_artifact_targets` 不清 `wind/` 下的 mock fixture**（`run.py`）。预清理
   只该删 agent 自己产出的东西（`processed/`、`output/`）。`wind/` 下是 mock 取数的
   fixture——mock 模式下 `fetch.py` 只校验 fixture 存在，删了它会把一次合法 fetch 变成
   假 MISS。

5. **`as04` 补 `trace_assert`**（`cases.py`）。mock 模式下 consensus fixture 预先存在，
   只判 `file_exists` 是必要非充分——agent 可能没真跑 consensus 文件也在。补
   `("tool_used","consensus")` 证明它确实跑了取数动作。

> 配套：`cases.py` 的 mt01 期望值随 mock 数据更新（五粮液末日收盘 79.14→136.56、
> 茅台 1275.88→1587.71）；`_UNAVAIL` 拒答措辞表补了"不提供/不支持/不适用/无目标价"等。

### 二、模型真实缺陷修复（`prompts.py` / skill 描述）

mp04 / orch08 / mt02 是模型行为本身错，靠改"对模型可见的指令"去治——核心是
**端侧 35B 模型对"能力边界"和"该用哪个 action"的先验不够强**，要把知识写进
description（渐进式披露时最先看到的那段）和 system prompt。

1. **system prompt 加两条**（`prompts.py`，full + 端侧精简版都加了"don't thrash"）：
   - *"未加载的能力 ≠ 缺失的能力"*：下结论说"不支持"前，先看是否有 skill 的描述覆盖
     它、并加载那个 skill——上市公司财务/研报/一致预期/资金流来自数据 skill，不是去
     翻本地文件。治 orch08 那类"没调 predict 就拿估值顶替"。
   - *"别死磕（don't thrash）"*：同一方法两三次取空就停——换工具/换思路，或请求本身
     就缺参数（没给代码）就反问用户，不要继续换关键词重试。治 mp04 那类硬刚。

2. **`wind` skill 描述重写**（`SKILL.md` frontmatter）：点名研报(研报)、一致预期/目标价、
   资金流(主力/北向)、分季财务、分红、估值、OHLCV 都在 Wind 里，**"用这个，不要 file
   search"**，并强调"研报和一致预期数据在 Wind 里，不是本地文件"。正文加了：action 速查、
   *选 action 的常见陷阱*（研报→`research_reports`、5年 PE 分位→`valuation` 的现成
   `pe_pctl_5y` 而非 `market_data` 日线、TTM≠全年）、`MISS` 语义、以及把 `fundamentals.json`
   / `consensus` / `financials` 的真实文件格式契约补全并更正（fundamentals 是扁平
   `{code:{...}}`，无 `stocks` 包装）。直接治 mt02。

3. **`kronos` skill 描述重写**：把三个 action（normalize/check/predict）讲清，并明确
   **量化信号必须来自跑 predict，绝不能从估值(PE/PB)或基本面推断**；"把量化信号和 X
   结合"仍然要真跑 predict。治 orch08。

## 结论 / Action Items

- **复跑结果：43/49 → 47/49**（端侧 stick，samples=1）。提升的 case：mp01、as03、
  orch04（评测器修复）+ orch08、mt01（指令修复）。
- **剩余 2 个 FAIL 如实保留**，是真实模型不足，不设粉饰桶：
  - `mp04`（missing_param）：没给代码时模型仍硬查 7 次而不反问。"don't thrash" 指令
    对它还不够强——端侧 35B 倾向于"先动手"。下一步可考虑更硬的 missing-param 前置检查
    或 few-shot。
  - `ms02`（missing_stock）：宇宙外标的（不在 securities.csv），模型连发 **22 次 shell**
    死磕、最终也没说"不可用"。同属反复重试 + 不认边界，是端侧模型当前最突出的失效模式。
- 这两个失败共同指向同一根因——**端侧模型的"停下来/认边界"能力弱于"继续动手"**，
  值得单开一个方向研究（前置参数校验 / 重试预算 / 边界 few-shot），见
  [benchmark-no-cosmetic-buckets]。
- samples=1 有抽样噪声，结论以"FAIL 的归因"为准而非单点通过率；后续应提 samples 复核
  mp04/ms02 是否稳定 FAIL。
