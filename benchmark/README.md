# benchmark/

mano-alto 的评测套件。**任务/脚本与结果分离**：每个 benchmark 的代码在自己的子目录，
所有结果 JSON 统一落在 `results/<benchmark>/`，便于跨次对比、归档、清理。

```
benchmark/
├── README.md              # 本文件（索引）
├── results/               # 所有 benchmark 的结果产物（按 benchmark 分子目录）
│   ├── end2end/           #   端到端结果（<timestamp>.json）
│   ├── shell/             #   shell 工具评测结果
│   ├── compaction/        #   compaction/memory 评测结果
│   └── quantization/      #   量化对比结果
├── end2end/               # ① 端到端任务完成 + 反幻觉评测（已实现）
│   ├── README.md          #   完整文档（三族断言、14 维度、术语、增 case）
│   ├── run.py             #   跑批 + 多 sample 聚合 + 落 results/end2end/
│   ├── cases.py           #   确定性探针集（14 维 / 49 case，mock 为 oracle）
│   ├── check.py           #   规则打分原语（答案/trace/artifact 三族，无 LLM；可 python check.py 自检）
│   └── run_pc_check.py    #   端侧多轮 case 重放 + prefix-cache 命中验证
├── shell/                 # ② shell 工具评测（WIP）—— 读取准确性 vs 最小上下文
│   └── README.md
├── compaction/            # ④ compaction/memory 评测 —— 失忆/健壮性/长context/跨session记忆
└── quantization/          # ③ 量化对比（WIP）—— 后摩 w4a8 模型 vs 原始模型
```

## 四个 benchmark

| # | 目录 | 测什么 | 状态 |
|---|------|--------|------|
| ① | `end2end/` | 端到端任务完成 + 反幻觉：agent 走 wind→shell→quant 全流程,输出忠实于文件/不编造/缺数据如实说(反幻觉 9 维)+ tool/skill 调用/编排/产物正确性(任务完成 5 维) | ✅ 已实现,反幻觉 **18/19 (95%)**,扩充全量 **37/49** |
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


## ① end2end — 端到端任务完成 + 反幻觉

**为什么**：agent 把落盘数据合成成报告,合成环节最易幻觉(报缺失数据的票、记错数、填未读字段、
背训练先验、静默估算、张冠李戴)。mock 数据**确定且全已知**,每个正确答案都已知,可用**规则**判分,
无需 LLM judge。这同时是任何反幻觉 / 任务完成能力改动的**回归锚点**——改一次重跑一次,数字升降即证据。

**两层**：①反幻觉锚点(原始 9 维,主看回答文本);②任务完成能力(2026-06-23 扩充 5 维:tool/skill 选择、
缺参数追问、多步编排、产物正确性、调用经济性,借 BFCL + τ²-bench,主看 trace/artifact)。共 14 维 / 49 case。

**快速跑**（详见 [`end2end/README.md`](end2end/README.md)）：
```bash
python3 mock/setup_mock.py                                  # 一次性:生成 workspace
python3 benchmark/end2end/run.py --backend stick           # 端侧全量(需 daemon + 占位 key + allow_once)
python3 benchmark/end2end/run.py --samples 3               # 每 case 跑 3 次再聚合
```

**完整文档**(三族断言原语、14 维度速查、术语速查、增 case、报告结构)见 **[`end2end/README.md`](end2end/README.md)**。

**最新结果**：反幻觉 9 类 `results/end2end/20260610-163637.json` **18/19 (95%)**;扩充后端侧 M50 首个全量
`expanded-baseline-stick.json` **37/49**。分析见 `research/2026-06-10-hallucination-benchmark.md`
+ `research/2026-06-23-agent-eval-cases-plan.md`。

## ② shell（WIP）
shell 工具的读取评测：在最小上下文占用下准确读到目标数据。结果落 `results/shell/`。

## ③ quantization（WIP）
后摩 w4a8 量化端侧模型 vs 原始模型，同套任务对比表现/退化。结果落 `results/quantization/`。

## ④ compaction — 上下文压缩 + 跨 session 记忆

**为什么**：`research/2026-06-17-compaction-amnesia-micro-compact.md` 复盘了一次真实失忆事故——旧
`compact()` 把中段历史压成一行只含工具名的摘要，compaction 后用户用代词追问（"把那个删掉"）→ 模型
丢失指代对象 → 全盘瞎搜。修复引入 `micro_compact()`（只清旧 tool 结果、对话逐字保留）作为第一道防线。
本 benchmark 把那次**一次性手工重放**变成可重复的回归基准。

**七个维度**（case 的 `kind` 决定走哪个执行器）：

| 维度 | dimension | 测什么 | 是否需 LLM |
|------|-----------|--------|-----------|
| ① 失忆 | `amnesia` | 合成"取数+追问"历史 → 施加 micro/full/none 压缩 → 代词追问，看是否还记得指代对象。复刻 research §5 的 micro-vs-full 对照表 | 是 |
| ② 健壮性 | `robustness` | 退化输入（全 tool / 1M token user / 孤儿 tool / 空 list …）下 `micro_compact`/`compact` 不崩、压缩后 message 序列 API 合法、幂等 | **否**（纯函数，秒级，可进 CI） |
| ③ 长上下文 | `long_context` | 同一 needle 问题注入 0/中/高三档无关金融上下文，画准确率退化曲线。high 档刻意停在 0.75<0.8 不触 compaction，隔离"长上下文"与"压缩"两变量 | 是 |
| ④ 跨 session 记忆 | `memory` | 写 profile 到**隔离临时目录**（绝不碰真实 `~/.mano-alto/memory`）→ 新建 Conversation 读 memory → 问需依赖 profile 的问题，看是否遵守 | 是 |
| ⑤ 超限诚实 | `over_limit` | micro 压不动（消息太多 / 单条超大）时 `send()` 走两段式 over_limit 握手：先警告不丢内容、再按 `OVER_LIMIT_KEEP_FRACTION`(=0.2) 截断，绝不静默有损降级。断言 emit `over_limit`、不到 `final` | **否**（模型调用前 return，可进 CI） |
| ⑥ 细节检索 | `detail_retrieval` | **真实**触发压缩后问一个细节，看模型能否找回——细节在(保留的)对话里 → 应零 tool 直接答；细节在(已清空的)tool 结果里 → 应靠保留的 tool_call 路径 shell **定向重读**落盘文件取回。检验"数据已落盘可重读"的 near-lossless 是否真成立 | 是 |
| ⑦ 前缀复用 | `prefix_reuse` | 模拟 30k→12k→追加→第二次压缩 的时间线，**量化**第二次压缩相对增长后数组的最长公共前缀 token = daemon 能复用的 prefill，其余须重 prefill。报表上报复用比（不设阈值，暴露当前浪费，留给 append-only v2 对比）；门控不变量：纯增长只 append 绝不改写已发送内容、度量自洽 | **否**（纯度量，可进 CI） |

**失忆维度的两条触发路径**（同一 case 都跑）：
- `direct`：直接对 `convo.messages` 调 `micro_compact`/`compact`/不动 → 变量干净可控，稳定复现对照表。
- `threshold`：调低 `MAX_CONTEXT_TOKENS` 让 `send()` 内部**真实触发**压缩 → 验证生产路径与纯函数一致。

**判分**（`compaction/check.py`，无 LLM judge）：复用 `end2end/check.py` 的 num/any/all/none/either 原语
（case 写 oracle **符号**如 `LATEST_CLOSE[600519.SH]`，判分前 resolve 成真值，单一真值源），新增 compaction
专属断言：`trace_no_global_scan`（盲搜=失忆征兆）、`trace_reads_file`（细节检索:命令命中落盘文件=回磁盘重读）、
`trace_no_tool`/`trace_used_tool`（细节是否仍在上下文里）、`api_valid`（tool↔assistant 配对）、`tool_fields_complete`、
`idempotent`、`under_context_budget`（压缩后必须落到阈值内;1M token user 压不动 → 如实 FAIL，
不藏进特殊桶，确保优化时一眼看到）、`prefix_reuse`/`common_prefix_len`（前缀复用度量：最长公共前缀 token =
daemon 能跳过的 prefill）。

**怎么跑**（从 repo 根目录）：
```bash
python3 mock/setup_mock.py                                       # 一次性，生成 workspace（~/.mano-alto/workspace，oracle 真值源）

# 纯函数 / 纯度量维度：零 LLM、零网络、秒级（CI 门禁）
python3 benchmark/compaction/run.py --dimension robustness
python3 benchmark/compaction/run.py --dimension over_limit
python3 benchmark/compaction/run.py --dimension prefix_reuse      # 前缀复用度量（出复用比表格）
python3 benchmark/compaction/oracle.py     # smoke：真值表
python3 benchmark/compaction/check.py      # 断言自检
python3 benchmark/compaction/memory_fixtures.py   # 隔离自检（验证不碰真实 memory）

# LLM 维度（需 ANTHROPIC_API_KEY + 代理）
export ANTHROPIC_API_KEY=...; export https_proxy=http://127.0.0.1:8118
python3 benchmark/compaction/run.py --dimension amnesia --samples 3
python3 benchmark/compaction/run.py --dimension detail_retrieval --samples 3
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
