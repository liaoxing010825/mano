# 端侧量化 vs 云端全精度 — Aider Polyglot Benchmark (6 语言全量)

- **Date**: 2026-06-16 GMT+8
- **Author**: 廖星
- **Machine**: 端侧 DESKTOP-EUALFEF (后摩 M50) + 云端基线 mac_lx
- **Status**: verified (6 语言 225 题全量跑完并逐语言对比;异常题 0)
- **Related**:
  - benchmark: `benchmark/quantization/aider/`(运行/汇总脚本)、`benchmark/results/quantization/aider/`(汇总 JSON)
  - 云端 raw 报告 (mac_lx): 桌面 `REPORT copy 2.md`(run `2026-06-05-06-53-25--qwen3.6-flash-polyglot`)
  - 端侧 raw 数据 (DESKTOP-EUALFEF): `C:\Users\mlamp\aider\tmp.benchmarks\`(workspace 外,几十 MB,不入库)
  - 端侧 adapter (DESKTOP-EUALFEF): `C:\Users\mlamp\houmo-m50\service-35b\`(workspace 外)
  - 姊妹实验(同模型,工具调用任务):`research/2026-06-10-quantization-tau3-airline-telecom.md`

## TL;DR

后摩 M50 上的 **w4a8 量化 Qwen3.6-35B-A3B**,在 Aider Polyglot(真实代码生成 + 编译 + 单测)基准上,
相比云端全精度 `qwen3.6-flash` 有**可测量的退化**:主指标 pass_rate_2(含 1 次重试)
**54.7% vs 66.2%,落后 11.6 个百分点,保留约 83% 能力**。

| 语言 | 题数 | 云端 pass2 | 端侧 pass2 | Δ |
|------|----:|----------:|----------:|----:|
| java | 47 | 53% (25/47) | **49% (23/47)** | **−4 pp** |
| python | 34 | 71% (24/34) | **65% (22/34)** | **−6 pp** |
| cpp | 26 | 73% (19/26) | **62% (16/26)** | **−12 pp** |
| rust | 30 | 60% (18/30) | **47% (14/30)** | **−13 pp** |
| javascript | 49 | 78% (38/49) | **61% (30/49)** | **−16 pp** |
| go | 39 | 64% (25/39) | **46% (18/39)** | **−18 pp** |
| **总计** | **225** | **66.2% (149/225)** | **54.7% (123/225)** | **−11.6 pp** |

> **与 τ³-bench 结论的对照很关键**:同一个量化模型在 τ³-bench(多轮工具调用)上几乎无损(airline 0.000、telecom −1.7%),
> 但在 Aider(单轮代码生成 + 严格编译/单测)上退化 −11.6pp。**这不矛盾**——两个 benchmark 测的能力维度不同(见"结论")。

## 背景 / 动机

Phase 2 要把 agent 迁到端侧 M50(w4a8 量化)。τ³-bench 已验证「工具调用/多轮编排」维度量化几乎无损,
但 agent 真实场景还涉及「写代码/改代码」(quant 工具的预处理、未来的代码类技能)。Aider Polyglot 是社区公认的
代码编辑基准(225 题、6 语言、模型改完代码后**真实编译 + 跑单测**判分),确定可比,适合补齐「代码能力」维度的量化回归。
云端基线(qwen3.6-flash)此前已在 mac 上跑出 pass2=66.2%(与官方同档),本次补端侧并逐语言对齐。

## 方法

**核心设计:同一实验,只换模型后端。** 两次运行共用同一套 aider benchmark 框架、同一题库、同一打分逻辑
(改完代码 → 容器内编译 → 跑单测 → all-or-nothing),**唯一变量 = `--model` 指向的后端**:
- 云端 (mac): `openai/qwen3.6-flash`(网关全精度),`--threads 10`
- 端侧 (DESKTOP-EUALFEF): `openai/qwen3.6-35b-a3b` → M50 OpenAI 适配器 `:8001`(w4a8),`--threads 1`(单卡串行)

**严格对齐的单一变量清单**(端侧结果 JSON 已核实):

| 项 | 取值 |
|----|------|
| aider 版本 | commit `5dc9490`(构建时烤进 Docker 镜像,两端同版本) |
| edit-format | `diff`(SEARCH/REPLACE) |
| --tries | `2`(主指标 pass_rate_2 = 含 1 次重试) |
| 题库 | Aider-AI/polyglot-benchmark,全 225 题 / 6 语言 |
| 采样 | **无自定义 model-settings**(云端复现命令也无 temperature/--read-model-settings;两端均走 aider 对未注册模型的默认),严格一致 |
| 执行环境 | Docker `aider-benchmark` 镜像(同 Dockerfile / 同 6 语言工具链) |
| --threads | 云 10 / 端 1 —— **唯一允许差异**,只影响速度不影响单题打分(每题独立编译评分) |
| 适配器 top_k | 端侧固定 20(云端无此旋钮)—— 可接受 Δ,记录在案 |

**复现命令**:端侧 `benchmark/quantization/aider/run_local_windows.ps1`(Windows + M50 + Docker)。
汇总 `benchmark/quantization/aider/summarize.py`(raw → 入库 JSON)。

**端侧接入**:复用 τ³ 实验的 M50 OpenAI 适配器(:8001)。aider 在 Docker 容器内,经
`--add-host=host.docker.internal:host-gateway` + `host.docker.internal:8001` 访问宿主上的适配器,
当普通 OpenAI 端点用。

## 结果

汇总 JSON 落 `benchmark/results/quantization/aider/`(命名 `<ts>_<lang>_<backend>.json`,共 12 个):
- 端侧 `20260615-160000_<lang>_local.json`(6 个)
- 云端 `20260605-065325_<lang>_cloud.json`(6 个,数据源 REPORT copy 2.md)

**总体**:端侧 pass2 = 123/225 = 54.7%,云端 149/225 = 66.2%,**Δ = −11.6 pp**,能力保留 **83%**。
首次通过率 pass1:端侧 26.7% vs 云端 34.7%(−8.0 pp)。

**逐语言**(见 TL;DR 表):退化幅度 java(−4)< python(−6)< cpp(−12)< rust(−13)< javascript(−16)< go(−18)。

**全程异常题 = 0**:6 语言 225 题的端侧结果全部是真实的编译/单测产出(无环境故障)。
失败均为真·模型能力(逐题验证:编译错误 / 断言失败 / diff 未匹配),不是基础设施问题。

**逐题归因抽样**(为什么云端过、端侧挂)——典型不是"写不出代码",而是丢失"测试约定细节记忆":
- `cpp/bank-account`(云✓端✗):端侧代码逻辑正确、17 个 test case 过 15,仅 2 个失败——负数金额端侧抛
  `std::invalid_argument`(语义上更地道),但测试 `REQUIRE_THROWS_AS(..., std::runtime_error)` 只认 `runtime_error`;
  云端"记得"该用 `runtime_error`。
- `cpp/allergies`(云端二次过 / 端侧挂):端侧 `get_allergies()` 返回 `std::set`,但测试用 `std::unordered_set`
  接返回值且依赖被测头文件 include 它 → 端侧只 `#include <set>` 导致**测试文件编译失败**;云端选了 `unordered_set` 故通过。

两例的核心算法都对,差异在「是否记得 Exercism 测试的具体契约(异常类型 / 容器类型)」。

## 结论 / Action Items

- **一句话结论**:M50 w4a8 量化在**代码生成**任务上有约 **−12pp / 保留 83%** 的可测退化,显著大于其在
  **工具调用**任务(τ³)上的近乎无损。Phase 2 迁移端侧时,**工具编排能力可放心,代码类能力需留余量**。
- **为什么 τ³ 无损而 Aider 退化(维度差异)**:
  - τ³ 测「多轮工具调用/遵循策略」,打分看数据库终态 + 动作序列,**对单 token 级的细节容错高**,且 temp=0.6
    采样方差主导边界任务(分歧双向对称)。
  - Aider 测「一次写对可编译可过测的代码」,**all-or-nothing 且对细节零容错**——一个异常类型、一个容器类型、
    一行 include 错就整题判挂。量化对"长尾细节记忆/惯例遵循"的损伤在这种打分下被放大。
  - 故两个结论一致地指向:**量化主要损伤"细节记忆/惯例",而非核心推理/编排能力**。
- **逐语言洞察**:退化最小的是 java/python(强类型 JVM 生态 + 脚本语言),最大的是 go/javascript——
  与云端绝对分高低无强相关,更像是量化在不同语言"惯例密度"上的不均匀损失,值得后续单独深挖。
- **下一步**:
  - 若 Phase 2 端侧要支持代码类技能,考虑(a)给关键语言补 few-shot 测试契约示例,或(b)对代码题放宽到 pass@k。
  - 可复跑一版**端侧 temp 对齐**(当前两端均走 aider 默认采样)以排除残余采样差异——预期影响小但可证伪。

## 复现样本量与日期备注
- 样本:cpp 26 / go 39 / java 47 / javascript 49 / python 34 / rust 30,合计 **225**(全量,与云端同集)。
- 云端跑批 2026-06-05(mac,REPORT copy 2.md);端侧跑批 2026-06-12〜15(DESKTOP-EUALFEF,分语言串行)。
- raw `.aider.results.json`(每题一个,合计几十 MB)按惯例**不入库**,路径见上方 Related;入库的是 12 个汇总 JSON + 本文。
- 端侧 Windows+Docker 三大工程坑(CRLF 行尾 / git cat-file 挂死 / java gradle JVM 代理)及修复见
  `benchmark/quantization/aider/run_local_windows.ps1` 头注释。
