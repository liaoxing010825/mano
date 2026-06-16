# quantization — 端侧量化 vs 云端全精度

对比同一个 **Qwen3.6-35B-A3B** 的两种部署,量化"量化掉多少分"(Phase 2 端侧迁移的前置验证):

| 端 | agent 模型 | 运行环境 |
|----|-----------|---------|
| **云端基线** | `openai/qwen3.6-flash`(全精度,网关) | mac / Linux |
| **端侧** | `openai/qwen3.6-35b-a3b`(后摩 M50 **w4a8** 量化) | Windows + M50 PCIe 卡 |

核心方法一致:**同一实验,只换 `--model`/`--agent-llm` 后端**,其余严格对齐,分数差异归因于量化。

## 两个 benchmark 套件

| 套件 | 测什么 | 端 vs 云(pass2) | 结论 |
|------|--------|---------------|------|
| [`tau3/`](tau3/) | τ³-bench 多轮工具调用 / 遵循策略 | airline 0.820=0.820、telecom 0.930 vs 0.947 | **几乎无损**(差异为采样方差) |
| [`aider/`](aider/) | Aider Polyglot 代码生成 + 编译 + 单测(6 语言 225 题) | **54.7% vs 66.2%(−11.6pp,保留 83%)** | **可测退化**(细节/惯例记忆损失) |

> **两个结论一致地指向:量化主要损伤"细节记忆/惯例遵循",而非核心推理/编排能力。**
> τ³(工具调用,对细节容错高)几乎无损;Aider(代码,all-or-nothing 零容错)被放大出 −12pp。

各套件的「怎么跑 + 踩过的坑」见各自子目录 README;**结论与逐任务/逐语言分析见 research/**:
- τ³:[`research/2026-06-10-quantization-tau3-airline-telecom.md`](../../research/2026-06-10-quantization-tau3-airline-telecom.md)
- Aider:[`research/2026-06-16-quantization-aider-polyglot.md`](../../research/2026-06-16-quantization-aider-polyglot.md)

结果汇总 JSON 落 `../results/quantization/{tau3,aider}/`(raw dump 不入库)。

## 目录

```
quantization/
├── README.md              # 本文件(索引)
├── tau3/                  # ① τ³-bench(多轮工具调用)
│   ├── README.md          #   怎么跑 + 单一变量 + 工程坑
│   ├── run_cloud_linux.sh / run_local_windows.ps1
│   ├── summarize.py / compare.py
│   └── adapter/           #   端侧 OpenAI 兼容层快照(server_oai/openai_adapter/toolcall)
└── aider/                 # ② Aider Polyglot(代码生成)
    ├── README.md          #   怎么跑 + 单一变量 + Windows+Docker 三大坑
    ├── run_local_windows.ps1
    └── summarize.py
```

对应结果:`../results/quantization/tau3/`、`../results/quantization/aider/`。
