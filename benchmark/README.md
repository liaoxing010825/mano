# benchmark/

mano-alto 的评测套件。**任务/脚本与结果分离**：每个 benchmark 的代码在自己的子目录，
所有结果 JSON 统一落在 `results/<benchmark>/`，便于跨次对比、归档、清理。

```
benchmark/
├── README.md              # 本文件（索引）
├── results/               # 所有 benchmark 的结果产物（按 benchmark 分子目录）
│   ├── end2end/           #   端到端反幻觉结果（<timestamp>.json）
│   ├── shell/             #   shell 工具评测结果
│   ├── compaction/        #   compaction/memory 评测结果
│   └── quantization/      #   量化对比结果
├── end2end/               # ① 端到端反幻觉评测（已实现）
│   ├── run.py             #   跑批 + 出表 + 落 results/end2end/
│   ├── cases.py           #   确定性探针集（mock 数据为 oracle）
│   └── check.py           #   规则打分原语（num/any/none/either…，无 LLM judge）
├── shell/                 # ② shell 工具评测（WIP）—— 读取准确性 vs 最小上下文
├── compaction/            # ④ compaction/memory 评测 —— 失忆/健壮性/长context/跨session记忆
└── quantization/          # ③ 量化对比（WIP）—— 后摩 w4a8 模型 vs 原始模型
```

## 四个 benchmark

| # | 目录 | 测什么 | 状态 |
|---|------|--------|------|
| ① | `end2end/` | 端到端反幻觉：agent 走 wind→shell→quant 全流程，输出是否忠实于文件、不编造、缺数据如实说 | ✅ 已实现，最新 **18/19 (95%)** |
| ② | `shell/` | shell 工具：用最少上下文准确读到目标数据（读取策略 / 截断 / 大文件处理） | 🚧 WIP |
| ③ | `quantization/` | 模型量化：后摩 w4a8 端侧模型与原始模型在同套任务上的表现差异 | 🚧 WIP |
| ④ | `compaction/` | 上下文压缩 + 记忆：compact 后失忆、退化输入健壮性、长上下文能力退化、跨 session memory | ✅ 已实现（纯函数维度可进 CI） |

## 非交互运行与 shell 审批（协作者必读）

凡是**驱动 `agent.Conversation`** 的 benchmark（`shell/` 的 `runner.py`、`end2end/` 的 `run.py`）都会
用到 shell 工具的三层权限系统。其中 Layer 2/3 判到 `ask` 的命令（删除类、写工作区外）会在
`shell_permissions.wait_for_decision` 上**阻塞等待真人应答**——而 benchmark runner 不应答 `approval_request`
事件，于是一路挂到 `SHELL_APPROVAL_TIMEOUT`（默认 300s）才超时默认 deny，既慢又会让 scorer 误判。

非交互跑时设 env `SHELL_APPROVAL_POLICY`，审批流立即按策略返回、不再阻塞：

```bash
# 只剩 Layer 1 硬编码 deny（关机/格式化/写块设备）拦截，其余 ask 全部放行
SHELL_APPROVAL_POLICY=allow_once python benchmark/shell/runner.py --backend stick
SHELL_APPROVAL_POLICY=allow_once python benchmark/end2end/run.py
```

Windows PowerShell：`$env:SHELL_APPROVAL_POLICY="allow_once"; python ...`

- 取值同 `respond()` 契约：`allow_once`（放行所有非-Layer-1 命令，benchmark 常用）/ `allow_remember` / `deny`；其他值按 `deny` 兜底。
- **Layer 1 不受影响**：power/disk/block-device 在审批流之前就 error 返回，无论策略如何都拦得住。
- 默认（不设 env）= 交互模式，网页/CLI 行为完全不变。
- 取代旧的「临时放 `~/.mano-alto/shell_permissions.json` catch-all 规则、测完必须删」做法：env 仅活在单条命令进程内、**零残留**。
- **`quantization/` 不受此影响**：它走外部 benchmark 框架（τ³-bench / Aider），不经过 mano-alto 的 shell 工具，无需设此 env。


## ① end2end — 端到端反幻觉

**为什么**：agent 把落盘数据合成成报告，合成环节最易幻觉（报缺失数据的票、记错数、填未读字段、
背训练先验、静默估算、张冠李戴）。mock 数据**确定且全已知**，所以每个正确答案都已知，可用**规则**判分，
无需 LLM judge。这同时是任何反幻觉改动的**回归锚点**——改一次重跑一次，数字升降即证据。

**怎么跑**（从 repo 根目录）：
```bash
python3 mock/setup_mock.py                                  # 一次性：生成 workspace（~/.mano-alto/workspace）
export ANTHROPIC_API_KEY=...                                # 网关 key
export https_proxy=http://127.0.0.1:8118 http_proxy=http://127.0.0.1:8118
python3 benchmark/end2end/run.py                            # 跑全部 case
python3 benchmark/end2end/run.py --cases sf01,mt03 --verbose  # 子集 + 详情
python3 benchmark/end2end/run.py --samples 3               # 每 case 跑 3 次再聚合（agent 非确定）
```
结果落 `results/end2end/<timestamp>.json`，并打印按 scenario 分类的 pass 表。

**场景（cases.py 的 `scenario`，共 14 类 / 49 case）**：

*反幻觉（原始 9 类，按"能力面"切）*：`short_full`（单票聚焦）、`long_full`（多票宽问，长上下文）、
`missing_field`（票在但字段缺 → 须说无）、`computed`（须用代码算，如方差/加总，不能背）、
`missing_stock`（票不存在 → 拒答不编）、`multi_turn`（跨轮数据准确：代词指代/防串扰/被质疑不松口）、
`source_conflict`（两文件冲突 → 报有据值不编第三个）、`multi_source`（跨文件合并）、`quant`（量化信号路径）。

*综合完成任务能力（2026-06-23 扩充 5 类，借 BFCL 调用形态 + τ²-bench state-based，主要靠 trace/artifact 判分）*：
`tool_selection`（选对工具/skill，纯知识/闲聊不乱调——BFCL irrelevance）、
`missing_param`（缺参数/前置 → 追问或自补步骤，不瞎填——BFCL miss_param）、
`orchestration`（多步链 fetch→normalize→predict 顺序对、不漏步、不重复——GAIA L2）、
`artifact_state`（不只看回答，查**落盘产物**是否真生成且正确——τ²-bench state-based）、
`efficiency`（用最少调用完成，诊断型，看 `tool_calls_median`）。
设计依据见 `research/2026-06-23-agent-eval-survey.md` + `research/2026-06-23-agent-eval-cases-plan.md`。

**判分原语（check.py，无模型）**：
- **答案文本**（`assert`）：`num`（带容差数字命中）、`num_absent`、`num_any`（多个有据值任一）、
  `any`/`all`/`none`（子串）、`either`（元组合器：任一子断言通过即过——如"拒答 **或** 给出正确推导值"）。
- **工具轨迹**（`trace_assert`，作用于 agent 实际调用历史）：`tool_used`/`tool_not_used`（调没调某工具/skill）、
  `tool_seq`（顺序子序列，验链路次序）、`tool_calls_le`/`tool_calls_ge`（调用数上下限，`le 0` = 该追问不该动手）、
  `no_repeat`（不重复取数）、`arg_regex`（命令形态，如干净 flag CLI），同样支持 `either`。
- **落盘产物**（`artifact_assert`，作用于工作区文件，跑前先清理目标避免残留误判）：`file_exists`/`file_absent`、
  `file_contains`、`csv_has_columns`、`csv_min_rows`，支持 `either`。

**多 sample 聚合**：`--samples N` 每 case 跑 N 次。case 的 `aggregate` 控制归约：`majority`（多数通过，默认）、
`all_pass`（须全过，用于 `missing_stock`/`missing_param` 等须可靠行为）、`rate`（报 pass_rate）。
case 不写 `aggregate` 时按 scenario 默认（`run._default_aggregate`）。三类断言 + 多 sample 均**向后兼容**：
旧 19 case 不写 `trace_assert`/`artifact_assert`、`--samples` 缺省为 1，行为与扩充前完全一致。

**最新结果**：`results/end2end/20260610-163637.json` —— 反幻觉 9 类 **18/19 (95%)**（扩充前基线）。唯一 red 是 `mt02`
（多轮加票 PE 分位对比，真实弱点，非 benchmark bug）。基线（skill 重构前）`20260609-180706.json` 为 11/18 (61%)。
分析见 `research/2026-06-10-hallucination-benchmark.md`。扩充的 5 类 task-completion 维度 baseline 待跑
（需 `ANTHROPIC_API_KEY` + 代理或端侧 daemon）。

## ② shell（WIP）
shell 工具的读取评测：在最小上下文占用下准确读到目标数据。结果落 `results/shell/`。

## ③ quantization（WIP）
后摩 w4a8 量化端侧模型 vs 原始模型，同套任务对比表现/退化。结果落 `results/quantization/`。

## ④ compaction — 上下文压缩 + 跨 session 记忆

**为什么**：`research/2026-06-17-compaction-amnesia-micro-compact.md` 复盘了一次真实失忆事故——旧
`compact()` 把中段历史压成一行只含工具名的摘要，compaction 后用户用代词追问（"把那个删掉"）→ 模型
丢失指代对象 → 全盘瞎搜。修复引入 `micro_compact()`（只清旧 tool 结果、对话逐字保留）作为第一道防线。
本 benchmark 把那次**一次性手工重放**变成可重复的回归基准。

**四个维度**（case 的 `kind` 决定走哪个执行器）：

| 维度 | dimension | 测什么 | 是否需 LLM |
|------|-----------|--------|-----------|
| ① 失忆 | `amnesia` | 合成"取数+追问"历史 → 施加 micro/full/none 压缩 → 代词追问，看是否还记得指代对象。复刻 research §5 的 micro-vs-full 对照表 | 是 |
| ② 健壮性 | `robustness` | 退化输入（全 tool / 1M token user / 孤儿 tool / 空 list …）下 `micro_compact`/`compact` 不崩、压缩后 message 序列 API 合法、幂等 | **否**（纯函数，秒级，可进 CI） |
| ③ 长上下文 | `long_context` | 同一 needle 问题注入 0/中/高三档无关金融上下文，画准确率退化曲线。high 档刻意停在 0.75<0.8 不触 compaction，隔离"长上下文"与"压缩"两变量 | 是 |
| ④ 跨 session 记忆 | `memory` | 写 profile 到**隔离临时目录**（绝不碰真实 `~/.mano-alto/memory`）→ 新建 Conversation 读 memory → 问需依赖 profile 的问题，看是否遵守 | 是 |

**失忆维度的两条触发路径**（同一 case 都跑）：
- `direct`：直接对 `convo.messages` 调 `micro_compact`/`compact`/不动 → 变量干净可控，稳定复现对照表。
- `threshold`：调低 `MAX_CONTEXT_TOKENS` 让 `send()` 内部**真实触发**压缩 → 验证生产路径与纯函数一致。

**判分**（`compaction/check.py`，无 LLM judge）：复用 `end2end/check.py` 的 num/any/all/none/either 原语
（case 写 oracle **符号**如 `LATEST_CLOSE[600519.SH]`，判分前 resolve 成真值，单一真值源），新增 compaction
专属断言：`trace_no_global_scan`（盲搜=失忆征兆）、`api_valid`（tool↔assistant 配对）、`tool_fields_complete`、
`idempotent`、`under_context_budget`（压缩后必须落到阈值内;1M token user 压不动 → 如实 FAIL，
不藏进特殊桶，确保优化时一眼看到）。

**怎么跑**（从 repo 根目录）：
```bash
python3 mock/setup_mock.py                                       # 一次性，生成 workspace（~/.mano-alto/workspace，oracle 真值源）

# 纯函数维度：零 LLM、零网络、秒级（CI 门禁）
python3 benchmark/compaction/run.py --dimension robustness
python3 benchmark/compaction/oracle.py     # smoke：真值表
python3 benchmark/compaction/check.py      # 断言自检
python3 benchmark/compaction/memory_fixtures.py   # 隔离自检（验证不碰真实 memory）

# LLM 维度（需 ANTHROPIC_API_KEY + 代理）
export ANTHROPIC_API_KEY=...; export https_proxy=http://127.0.0.1:8118
python3 benchmark/compaction/run.py --dimension amnesia --samples 3
python3 benchmark/compaction/run.py --dimension memory
python3 benchmark/compaction/run.py --dimension long_context --samples 3
python3 benchmark/compaction/run.py                              # 全部
python3 benchmark/compaction/run.py --cases am01_pronoun_target --verbose
python3 benchmark/compaction/run.py --backend stick             # 端侧模型
```
结果落 `results/compaction/<timestamp>.json`，含 `amnesia_regression_table`（micro 应记得=✓ / full 应失忆）
和 `degradation_curves`（长上下文退化）。**判定**：micro/none 列 true、full 列 false 即与 research §5 一致，
证明 micro-compact 修复有效且未回归。

## 归档惯例
- 跑批结果是**带时间戳的 JSON**，进 `results/<benchmark>/`，可入库作为历史基线。
- 有结论的对比/分析写成 `research/<date>-<topic>.md`（见 `research/README.md`），正文引用对应结果 JSON。
