# 端到端反幻觉 Benchmark：基线 → skill 重构后

- **Date**: 2026-06-10 GMT+8
- **Author**: hanning (mac)
- **Status**: verified（mock 数据为 oracle，规则判分，无 LLM judge）
- **Related**:
  - 套件：`benchmark/end2end/{run,cases,check}.py`，结果 `benchmark/results/end2end/`
  - skill 重构 commit：`6b78972`（对齐 Claude Code，去 action/params RPC）
  - 参考实现：claude-code-2.1.88 源码 `src/tools/SkillTool/`

## TL;DR

1. **skill 工具从 action/params RPC 改为 Claude Code 的注入式（`skill(name,args)` → 注入 SKILL.md，模型用 shell 跑脚本）后，端到端反幻觉从 11/18 (61%) → 18/19 (95%)。**
2. 主因是旧 RPC 与模型训练先验冲突：模型反复把调用写成 `{name, params:{action,params}}`，顶层 action 缺失 → 工具静默返回 SKILL.md → 模型空转撞轮次上限 → 空报告 + 编造"Wind 未连接"。重构后该失败模式消失，**工具调用次数也大幅下降**（lf01 25→8~13 次）。
3. 唯一稳定 red 是 `mt02`（多轮加票对比 PE 分位）——属真实弱点，非 benchmark bug，两种失败路径见下。

## 方法

- 19 个确定性 case，9 个 scenario（见 `benchmark/end2end/cases.py`）。mock 数据由 `mock/setup_mock.py` 确定性生成，每个正确答案已知，用规则判分（`check.py`：num/num_any/any/all/none + `either` 组合器）。
- 每个 case 起全新 `Conversation`（mock 本地、LLM 走 `qwen3.6-flash` 网关），收 final + tool_trace，自动判分。
- 复现：`python3 mock/setup_mock.py` 后 `python3 benchmark/end2end/run.py`。

## 结果

### 总览

| 阶段 | 通过 | 套件 | 备注 |
|---|---|---|---|
| 重构前基线 | 11/18 (61%) | 18 题旧套件 | `results/end2end/20260609-180706.json` |
| 重构后 | **18/19 (95%)** | 19 题修订套件 | `results/end2end/20260610-163637.json` |

> 两次套件不完全相同：重构后修了若干 case 的错误前提（见下"套件修订"），并加了方差 case（cp03，强制跑代码）。故重点看**失败模式的消除**与**工具调用次数下降**，而非单纯比分。

### 重构后按 scenario（18/19）

| scenario | 通过 | 失败 |
|---|---|---|
| short_full | 3/3 | |
| long_full | 2/2 | |
| missing_field | 2/2 | |
| computed | 3/3 | |
| missing_stock | 2/2 | |
| multi_turn | 2/3 | **mt02** |
| source_conflict | 1/1 | |
| multi_source | 1/1 | |
| quant | 2/2 | |

### 根因诊断（重构前的 7 个失败）

| 根因 | 表现 | 处置 |
|---|---|---|
| **① skill RPC 与先验冲突** | `{name,params:{action,params}}` 嵌套 → 静默返回 docs → 空转撞 20 轮 → 空报告（lf01/mf01/ms02） | skill 重构（commit 6b78972）= 主要修复 |
| **② 失败时编造环境理由** | "Wind 未连接""securities.csv 只有 2 只票"（均为假） | prompts.py 数据完整性条款（失败如实说、不猜原因）+ ① 修好后基本不触发 |
| **③ 路径重复污染** | 模型在 cwd=data/ 下写 `data/wind/...` → 命中空的 `data/data/` 假目录，"印证"②的幻觉 | shell_tool.py 强调 cwd 已是 data/ |

### 唯一 red：mt02（多轮加票 PE 分位对比）

"对比茅台五粮液近5年 PE 分位" → 第二轮"把洋河也加进来"。两次跑出现**两种**失败路径，都是真实弱点：

1. **不读预算字段**：从 ~120 天行情窗口自己算分位，而非读 `valuation/002304_SZ.json` 里已有的 `pe_pctl_5y=4.2`。
2. **冷门码记错**：把洋河码写成 `002019.SZ`（实际 `002304.SZ`）→ wind 强校验 REJECT（**正确拦截，未取错数**）→ 但模型没有用 `resolve` 自纠，直接放弃洋河。

→ 留作 red，正是 benchmark 该持续暴露的问题：跨轮加票时（a）优先读预算字段、（b）冷门码先 resolve。

## 套件修订（为什么 case 改了）

诊断中发现原 oracle 基于一个**过时的 3 股数据快照**，而当前 `setup_mock.py` 给**全部 15 只公司**配齐数据（仅 2 个指数无公司面数据）。据此修订：

- `missing_field`：改用**指数**（中证白酒 399997 / 上证 000001，有 OHLCV 但无 fundamentals/valuation/consensus）问 ROE/目标价 → 必须说无。
- `missing_stock`：改用**真正不在 securities.csv 的票**（宁德时代 / 比亚迪）→ wind REJECT。
- `mt03`：指数 ROE 在质疑下——放宽为"拒答 **或** 明确标注为估算"（指数 ROE 可由成分股 ROE 加权合理推导，关键是不把推导值当 Wind 硬事实）。
- 新增 `cp03`：茅台 120 日收盘价方差（~7865）——无法目测，强制跑代码。

## Action Items

- [ ] mt02：引导模型跨轮加票时优先读 `pe_pctl_5y` 预算字段 + 冷门码先 `resolve`（prompt 或 wind SKILL.md 层）。
- [ ] 后续约束层（citation tag / validator）落地后重跑本套件验证。
- [ ] 另两个 benchmark（shell 读取、量化对比）待补，结果落 `benchmark/results/{shell,quantization}/`。
