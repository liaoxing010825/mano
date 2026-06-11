# 端侧量化 vs 云端全精度 — τ³-bench (airline / telecom / retail)

- **Date**: 2026-06-10 GMT+8
- **Author**: 廖星
- **Machine**: 端侧 DESKTOP-EUALFEF (后摩 M50) + 云端 mac_lx
- **Status**: verified (airline / telecom / retail 全量跑完并逐任务对比;banking 待跑)
- **Related**:
  - benchmark: `benchmark/quantization/`(脚本 + adapter)、`benchmark/results/quantization/`(汇总 JSON)
  - 云端 raw 数据 (mac_lx): `/Users/mlamp/Desktop/code/tau3-bench-eval/tau2-bench/data/simulations`
  - 云端运行环境 (mac_lx): `/Users/mlamp/Desktop/code/tau3-bench-eval/tau2-bench`
  - 端侧 raw 数据 (DESKTOP-EUALFEF): `C:\Users\mlamp\tau2-bench\data\simulations`(workspace 外)
  - 端侧 adapter (DESKTOP-EUALFEF): `C:\Users\mlamp\houmo-m50\service-35b\`(workspace 外)

## TL;DR

后摩 M50 上的 **w4a8 量化 Qwen3.6-35B-A3B**,在 τ³-bench 多轮工具调用任务上,精度与云端全精度 `qwen3.6-flash` **接近**:

| 域 | 云端 Pass^1 | 端侧 Pass^1 | Δ | 逐任务一致 | 分歧 (云✓端✗ / 云✗端✓) |
|----|-----------:|-----------:|----:|----------:|----------------------|
| **airline** | 0.820 (41/50) | **0.820** (41/50) | **0.000** | 40/50 (80%) | 5 / 5 |
| **telecom** | 0.947 (108/114) | **0.930** (106/114) | **−0.017** | 102/114 (89.5%) | 7 / 5 |
| **retail** | 0.789 (90/114) | **0.737** (84/114) | **−0.053** | 88/114 (77.2%) | 16 / 10 |

**关键判断:airline/telecom 的差异来自采样方差;retail 有轻微系统性损失但量级小。**
- airline、telecom 逐任务分歧**对称**(5:5、7:5),且核心任务集高度重叠(36、101 双过),说明差异由 temp=0.6 非贪心采样的抖动主导,不是量化退化。
- retail 分歧**偏单向**(16:10,净多挂 6 个),提示量化在 retail 上有轻微系统性影响;但 −5.3% 量级很小,74 个核心任务仍双过,且 **0 熔断**(修复 `_coerce` bug 后)——retail 本就是难域(云端仅 0.789)。

## 背景 / 动机

Phase 2 要把 agent 迁到端侧后摩 M50(w4a8 量化,塞进 24GB 卡)。迁移前必须量化"量化掉多少分"。τ³-bench(tau2-bench)用数据库终态 + 动作序列 + LLM 裁判打分,确定可比,是合适的回归锚点。云端基线(qwen3.6-flash 全精度)此前已在 mac_lx 上复现(4 域均值 66.2 ≈ 官方 67.2)。本次补齐**端侧**结果并与云端**逐任务**对齐。

## 方法

**核心设计:同一实验,两个 agent endpoint。** 两次运行共用同一套 tau2-bench 框架、同一套任务、同一套打分配置,**唯一变量 = `--agent-llm` 后端**:
- 云端 (mac_lx): `openai/qwen3.6-flash`(网关全精度),`--max-concurrency 10`
- 端侧 (DESKTOP-EUALFEF): `openai/qwen3.6-35b-a3b` → M50 OpenAI 适配器 `:8001`(w4a8),`--max-concurrency 1`(单卡串行)

**严格对齐的单一变量清单**(两端一致,结果 JSON 的 info 段已核实):

| 项 | 取值 |
|----|------|
| agent 采样 | `temperature=0.6, top_p=0.95` |
| user 模拟器 | `openai/gpt-5.2, temperature=0.0`(litellm drop_params 对 gpt-5 丢弃 temp→默认) |
| user reasoning | `low`(写进 `--user-llm-args`;顶层 `--reasoning-effort` 文本模式无效) |
| NL 断言 / Env 裁判 | `openai/gpt-5.2`(CLI 不暴露,改 `src/tau2/config.py`) |
| seed | `300` |
| banking 检索 | `--retrieval-config bm25` |
| max-concurrency | 云 10 / 端 1 —— **唯一允许差异**,只影响速度不影响单任务打分 |

**复现命令**:云端 `benchmark/quantization/run_cloud_linux.sh`(在 mac/Linux 跑),端侧 `benchmark/quantization/run_local_windows.ps1`(Windows + M50)。逐任务对比 `benchmark/quantization/compare.py <cloud.json> <local.json>`。

**端侧接入关键**:M50 推理引擎原生支持工具调用(XML-ish `<tool_call>`),但 HTTP 层不是 OpenAI 格式。写了 `adapter/`(server_oai + openai_adapter + toolcall)做 OpenAI ↔ native 双向转换,tau2 经 LiteLLM 当普通 OpenAI 端点用。

## 结果

汇总 JSON 落 `benchmark/results/quantization/`(命名 `<ts>_<domain>_<backend>.json`):
- `20260605-123832_airline_cloud.json` / `20260609-133149_airline_local.json`
- `20260605-133330_telecom_cloud.json` / `20260609-194933_telecom_local.json`
- `20260605-133213_retail_cloud.json` / `20260610-105845_retail_local.json`

**airline(50 任务)**:云端 41/50=0.820,端侧 41/50=0.820,Δ=0。逐任务 40/50 一致;10 个分歧 5:5 对称。两端均 50/50 正常结束(user_stop),零熔断。

**telecom(114 任务)**:云端 108/114=0.947,端侧 106/114=0.930,Δ=−1.7%。逐任务 102/114=89.5% 一致;12 个分歧 7:5。两端均 114/114 user_stop,零熔断。

**retail(114 任务)**:云端 90/114=0.789,端侧 84/114=0.737,Δ=−5.3%。逐任务 88/114=77.2% 一致;26 个分歧 16:10(偏单向)。两端均 114/114 user_stop,**零熔断**——验证 `_coerce` 修复彻底解决了 retail 的数字字符串参数 bug(修复前冒烟全是 `TOO_MANY_ERRORS`)。retail 是三域中量化损失最大的(−5.3%),但仍在可接受范围,且 74 个核心任务双过。

**分歧任务的性质**(airline 例):5 个"云✓端✗"和 5 个"云✗端✓"——
- 端侧失败的(如 task 3 会员等级核实、task 18 漏算总额、task 31/35/41 守政策)与云端失败的(如 task 47/48 误信用户执行违规退款)**是同类陷阱任务**,只是两个模型各自踩中不同的几个。
- 这类任务成功率本就在边界,采样随机性主导成败,**不构成量化的系统性短板**。

## 结论 / Action Items

- **一句话结论**:M50 w4a8 量化在 airline/telecom 上对 agent 任务精度几乎无损(0 / −1.7%),retail 轻微损失(−5.3%),三域均零熔断,可放心推进 Phase 2 端侧迁移。
- **待跑**:banking_knowledge(云端基线 0.093,最难、最依赖 BM25 检索 + 长上下文)。
- **工程修复(已完成并验证)**:adapter 的 `toolcall._coerce` 早期对 XML 参数盲目 `json.loads`,把 zip `"19122"` 转成 int → retail 字符串匹配失败累积 `TOO_MANY_ERRORS` 熔断。已改为**按工具 schema 类型**转(schema=string 保留字符串)。修复后 retail 全量 114 个**零熔断**,Pass^1=0.737——证明修复彻底有效;airline/telecom 因关键参数非纯数字串未受此 bug 影响,结果有效。
- **端侧坑(供 Phase 2 部署参考)**:① M50 单模型——适配器(:8001)与生产 daemon(:8000)不能同跑(OOM Error 8);② Windows 系统代理被 httpx/LiteLLM 继承导致本地请求 502,需 `NO_PROXY=localhost,127.0.0.1`;③ PowerShell 转发 JSON 给原生 exe 要 `\"` 转义;④ gpt-5 不支持 temp≠1(drop_params 自动处理,两端一致)。

## 复现样本量与日期备注
- 样本:airline 50、telecom 114、retail 114(base split,与云端基线同集)。
- 云端跑批 2026-06-05(mac_lx);端侧跑批 airline/telecom 2026-06-09、retail 2026-06-10(DESKTOP-EUALFEF)。
- raw simulations dump(每域 5–18MB)按惯例**不入库**,路径见上方 Related;入库的是汇总 JSON + 本文逐任务结论。
