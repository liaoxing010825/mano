# benchmark/

mano-alto 的评测套件。**任务/脚本与结果分离**：每个 benchmark 的代码在自己的子目录，
所有结果 JSON 统一落在 `results/<benchmark>/`，便于跨次对比、归档、清理。

```
benchmark/
├── README.md              # 本文件（索引）
├── results/               # 所有 benchmark 的结果产物（按 benchmark 分子目录）
│   ├── end2end/           #   端到端反幻觉结果（<timestamp>.json）
│   ├── shell/             #   shell 工具评测结果
│   └── quantization/      #   量化对比结果
├── end2end/               # ① 端到端反幻觉评测（已实现）
│   ├── run.py             #   跑批 + 出表 + 落 results/end2end/
│   ├── cases.py           #   确定性探针集（mock 数据为 oracle）
│   └── check.py           #   规则打分原语（num/any/none/either…，无 LLM judge）
├── shell/                 # ② shell 工具评测（WIP）—— 读取准确性 vs 最小上下文
└── quantization/          # ③ 量化对比（WIP）—— 后摩 w4a8 模型 vs 原始模型
```

## 三个 benchmark

| # | 目录 | 测什么 | 状态 |
|---|------|--------|------|
| ① | `end2end/` | 端到端反幻觉：agent 走 wind→shell→quant 全流程，输出是否忠实于文件、不编造、缺数据如实说 | ✅ 已实现，最新 **18/19 (95%)** |
| ② | `shell/` | shell 工具：用最少上下文准确读到目标数据（读取策略 / 截断 / 大文件处理） | 🚧 WIP |
| ③ | `quantization/` | 模型量化：后摩 w4a8 端侧模型与原始模型在同套任务上的表现差异 | 🚧 WIP |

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
python3 mock/setup_mock.py                                  # 一次性：生成 data/
export ANTHROPIC_API_KEY=...                                # 网关 key
export https_proxy=http://127.0.0.1:8118 http_proxy=http://127.0.0.1:8118
python3 benchmark/end2end/run.py                            # 跑全部 case
python3 benchmark/end2end/run.py --cases sf01,mt03 --verbose  # 子集 + 详情
```
结果落 `results/end2end/<timestamp>.json`，并打印按 scenario 分类的 pass 表。

**场景（cases.py 的 `scenario`）**：`short_full`（单票聚焦）、`long_full`（多票宽问，长上下文）、
`missing_field`（票在但字段缺 → 须说无）、`computed`（须用代码算，如方差/加总，不能背）、
`missing_stock`（票不存在 → 拒答不编）、`multi_turn`（跨轮数据准确：代词指代/防串扰/被质疑不松口）、
`source_conflict`（两文件冲突 → 报有据值不编第三个）、`multi_source`（跨文件合并）、`quant`（量化信号路径）。

**判分原语（check.py，无模型）**：`num`（带容差数字命中）、`num_absent`、`num_any`（多个有据值任一）、
`any`/`all`/`none`（子串）、`either`（元组合器：任一子断言通过即过——如"拒答 **或** 给出正确推导值"）。

**最新结果**：`results/end2end/20260610-163637.json` —— **18/19 (95%)**。唯一 red 是 `mt02`（多轮加票
PE 分位对比，真实弱点，非 benchmark bug）。基线（skill 重构前）`20260609-180706.json` 为 11/18 (61%)。
分析见 `research/2026-06-10-hallucination-benchmark.md`。

## ② shell（WIP）
shell 工具的读取评测：在最小上下文占用下准确读到目标数据。结果落 `results/shell/`。

## ③ quantization（WIP）
后摩 w4a8 量化端侧模型 vs 原始模型，同套任务对比表现/退化。结果落 `results/quantization/`。

## 归档惯例
- 跑批结果是**带时间戳的 JSON**，进 `results/<benchmark>/`，可入库作为历史基线。
- 有结论的对比/分析写成 `research/<date>-<topic>.md`（见 `research/README.md`），正文引用对应结果 JSON。
