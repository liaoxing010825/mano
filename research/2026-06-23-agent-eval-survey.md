# Agent end-to-end 评测调研:维度划分与数据集规模

> 2026-06-23 · 为 `benchmark/end2end/` 扩充"综合完成任务能力"(tool/skill 调用、流程编排)维度做的前置调研。
> 参照系:金融/领域 agent + 工具调用专项 + 通用 agent。结论落到 mano-alto 的扩充建议(见末节)。

## 背景

mano-alto 现有 `benchmark/end2end/`(反幻觉端到端)按**能力面**切了 9 个 scenario / 19 case,
覆盖"读对数 / 不编造"。要补的是**综合完成任务能力**——tool 调用、skill 调用、流程编排。
动手前先调研业界对这类 agent 怎么做 end2end 评测:维度怎么切、每维度多大。

## 一、主流 benchmark 的维度划分(三种正交切法)

| Benchmark | 切维度方式 | 维度数 | 借鉴点 |
|---|---|---|---|
| **τ-bench / τ²-bench**(Sierra/Princeton,客服 agent,最贴 mano-alto 的"工具+用户+策略"形态) | 按**业务域**(retail/airline/telecom/banking),每域是"多轮对话+工具调用+策略遵从"综合任务 | 4 域 | **state-based 评分**:不只看回答,还查数据库最终状态(如"取消订单"后状态真变 cancelled);pass^k 可靠性指标 |
| **BFCL v3**(Berkeley,工具调用专项) | 按**调用形态**:single-turn(simple/parallel/multiple/**irrelevance**)、multi-step、multi-turn(base/**缺函数**/**缺参数**/**长上下文**) | ~9 类 | 把"工具调用"细分成**缺函数、缺参数、无关函数(该不调时不调)** 等失败模式——正是要补的 tool calling 拆法 |
| **GAIA**(Meta,通用助手) | 按**步数/工具复杂度**分难度层:L1(<5步,少量工具)/ L2(5-10步,多工具协同)/ L3(长程规划) | 3 层 | 用"步数×工具数"做难度梯度,而非按主题;quasi-exact-match 客观判分(对标 mock oracle) |
| **AgentBench**(THUDM) | 按**环境**(OS/DB/知识图谱/卡牌/网购/网页…) | 8 环境 | 多环境综合,看 coding/推理/grounding 底层能力 |
| **FinBen**(金融专项,NeurIPS'24) | 按**能力面**(信息抽取/文本分析/QA/文本生成/风控/预测/**决策(agent 炒股)**/双语) | 8 面,42 数据集,24 任务 | 唯一含 agent 评测的金融 benchmark:FinMem agent 在 **FinTrade(仅 10 只股票)** 测决策,靠多指标(夏普/回撤)补信息量 |

**收敛:业界就三种正交切法,可混用——**
1. **按能力面**(FinBen):信息抽取/检索 → 计算/推理 → 决策/编排 → 诚实性。**mano-alto 现有 9 scenario 就是这种。**
2. **按调用形态**(BFCL):单步/多步/多轮/缺函数/缺参数/无关工具。**要补的 tool/skill 编排层的成熟拆法。**
3. **按难度梯度**(GAIA):用"步数×工具数"分 L1/L2/L3。

## 二、每维度的数据集规模

| Benchmark | 总量 | 每维度/每类规模 |
|---|---|---|
| **τ²-bench** | ~53(retail 26 + airline 27) | **每域 ~26-27 个高保真任务**(75+ 人工修正) |
| **BFCL v3 多轮部分** | ~800 多轮 | **每类 200**(base/缺函数/缺参数/长上下文各 200,可批量合成) |
| **GAIA** | 466(300 留作 leaderboard) | 验证集 165;三层分布 |
| **FinBen agent 决策** | FinTrade **仅 10 只股票** | 决策维度数据极小,靠多指标补信息量 |
| **Terminal-Bench 2.0** | — | **每任务约 3 reviewer-hour 人工审核** |

**规模经验法则**(数据 + ABC 最佳实践论文 arXiv:2507.02825 提炼):

- **没有"每维度必须 N 个"的硬标准**。两极都成立:BFCL 每类 200(纯函数可合成)vs τ²-bench 每域 ~26(人工审)。
  **mano-alto 形态(LLM-judge-free + 确定性 oracle + 人工设计)对标 τ²-bench,每维度 6-15 个高质量 case 合理**
  ——现有每 scenario 1-3 个偏少。
- **质量 > 数量**(ABC 核心):小而精的关键是**覆盖该维度所有失败模式/输出状态**,而非堆量。
  如 tool calling,与其 50 个雷同 case,不如 BFCL 那样确保覆盖"该调没调/调错函数/缺参数/调无关函数/重复调用"各几个。
- **非确定性 → 必须多 sample 跑**。agent 不确定,单跑不可信。shell benchmark 已有 `--samples 3` + majority/all_pass/rate 聚合;
  **end2end 当前是单跑,扩充时应补多 sample**(现有 `run.py` 无 `--samples`)。
- **务必放 trivial-agent baseline**。ABC 发现 τ-bench 有 38% 任务"什么都不懂的 agent 也能蒙对"。
  补编排维度时须确认"不调工具/瞎调"会失败,否则维度无效。

## 三、对 mano-alto 的落地建议

现有 end2end 按"能力面"切,反幻觉已覆盖,**缺"综合完成任务能力(tool/skill 调用、流程编排)"**。
借 **BFCL 调用形态拆法** 补这一层,每维度 **6-10 case ×3 samples**:

| 拟补维度 | 借鉴 | 测什么 | 规模 |
|---|---|---|---|
| **tool/skill 选择正确性** | BFCL irrelevance/relevance | 该用 wind 不用 kronos、该调 skill 不硬编;无关任务不乱调工具 | 6-8 |
| **缺参数 / 缺前置** | BFCL miss_param/miss_func | 信息不全时主动追问或补取,而非瞎填参数 | 6-8 |
| **多步流程编排** | GAIA L2 / τ²-bench | wind→shell→normalize→kronos 链路顺序对、不漏步、不重复 | 8-10 |
| **state/产物正确性** | τ²-bench state-based | 不只看回答文本,还查**落盘产物**(processed CSV、output 报告)对不对 | 5-8 |
| **难度梯度标注** | GAIA L1/L2/L3 | 给现有+新 case 打"步数×工具数"难度标签,画退化曲线 | (标注,非新增) |

### 关键框架缺口(扩充前必须先补)

现有 `end2end` **只对最终回答文本断言**(`check.run_assertions(final_text,...)`),`run.py` 虽采集 `tool_trace`
却**完全没用于评分**,且**无多 sample**。而"tool/skill 调用、流程编排"维度本质要看 trace
(调了哪些工具、顺序、是否重复、缺参数时是否追问)。所以扩充前需:

1. **给 `check.py` 加 trace 断言原语**(可借 shell benchmark 的 `trace_assertions`:`cmd_uses_any/none/all`、
   `cmd_regex`、`tool_calls_within`、`redundant_call_count_le`、`first_tool_is` 等)。
2. **`run.py` 把 `tool_trace` 喂给 scorer**(目前只采集不评分)。
3. **加 `--samples` + 聚合**(majority/all_pass/rate,对齐 shell benchmark)。

## 结论

业界维度有三种正交切法(能力面/调用形态/难度梯度),mano-alto 已有"能力面"。
**建议用 BFCL 的"调用形态"补 tool/skill 编排层,用 τ²-bench 的"state-based"把"看回答"升级成"看落盘产物"**;
规模上对标 τ²-bench,**每维度 6-10 个覆盖各失败模式的 case + 多 sample 跑**,比堆量有效。
扩充前先补 trace 断言 + 多 sample 两个框架缺口。

具体扩充 case 清单见同目录 `2026-06-23-agent-eval-cases-plan.md`。

## Sources

- τ-bench / τ²-bench: <https://github.com/sierra-research/tau2-bench> · arXiv:2506.07982
- BFCL v3: <https://gorilla.cs.berkeley.edu/blogs/13_bfcl_v3_multi_turn.html>
- GAIA: arXiv:2311.12983
- FinBen: arXiv:2402.12659 · NeurIPS 2024
- AgentBench: arXiv:2308.03688
- Establishing Best Practices for Building Rigorous Agentic Benchmarks (ABC): arXiv:2507.02825
- Anthropic, Demystifying evals for AI agents: <https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents>
</content>
</invoke>
