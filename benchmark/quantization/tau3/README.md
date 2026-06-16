# quantization — 端侧量化 vs 云端全精度(τ³-bench)

在 **τ³-bench(tau2-bench)** 多轮工具调用基准上,对比同一个 Qwen3.6-35B-A3B 的两种部署,
量化"量化掉多少分"(Phase 2 端侧迁移的前置验证)。

| 端 | agent 模型 | 运行环境 |
|----|-----------|---------|
| **云端基线** | `openai/qwen3.6-flash`(全精度,网关) | mac / Linux |
| **端侧** | `openai/qwen3.6-35b-a3b`(后摩 M50 **w4a8** 量化) | Windows + M50 PCIe 卡 |

> **结论与逐任务分析见** `../../../research/2026-06-10-quantization-tau3-airline-telecom.md`。
> 本 README 只讲**怎么跑**和**踩过的坑**。结果汇总 JSON 落 `../../results/quantization/tau3/`。

## 核心设计:同一实验,两个 agent endpoint

两次运行共用同一套 tau2-bench 框架、同一套任务、同一套打分配置,**唯一变量 = `--agent-llm` 后端**。
其余全部对齐,所以分数差异只能归因于量化:

| 必须一致 | 取值 |
|---------|------|
| agent 采样 | `temperature=0.6, top_p=0.95`(`--agent-llm-args`) |
| user 模拟器 | `openai/gpt-5.2, temperature=0.0`(gpt-5 不支持 temp≠1,litellm `drop_params` 自动丢弃→默认) |
| user reasoning | `low` —— **放进 `--user-llm-args`**(顶层 `--reasoning-effort` 文本模式是 NO-OP) |
| NL 断言 / Env 裁判 | `openai/gpt-5.2` —— **改 `src/tau2/config.py`**(CLI 不暴露,默认 gpt-4.1) |
| seed | `300`(tau2 默认) |
| banking 检索 | `--retrieval-config bm25` |
| max-concurrency | 云端 10 / 端侧 1 —— **唯一允许差异**,只影响速度不影响单任务打分 |

## 怎么跑

### 云端基线(mac / Linux)
```bash
git clone https://github.com/sierra-research/tau2-bench && cd tau2-bench
uv sync --extra knowledge                      # knowledge extra = banking BM25
# 必做:CLI 不暴露这两个裁判 LLM(默认 gpt-4.1,网关没有且与官方裁判不一致)
#   src/tau2/config.py:
#     DEFAULT_LLM_NL_ASSERTIONS = "openai/gpt-5.2"
#     DEFAULT_LLM_ENV_INTERFACE = "openai/gpt-5.2"
cp .env.example .env   # OPENAI_API_BASE=https://llm-gateway.mlamp.cn/v1 + OPENAI_API_KEY=<gateway key>
bash run_cloud_linux.sh                         # 四域全跑
bash run_cloud_linux.sh airline                 # 单域
```

### 端侧(Windows + M50)
前置:M50 驱动 + `service-35b/` 推理栈就绪。本目录 `adapter/` 是**归档快照**,真正运行的是
`service-35b/server_oai.py`(需完整 infer 包 + 驱动,不能从这里独立启动)。
```powershell
# 先停掉 :8000 生产 daemon(M50 只能装一份模型,否则 OOM Error 8)
powershell -ExecutionPolicy Bypass -File run_local_windows.ps1 -Domain airline
powershell -ExecutionPolicy Bypass -File run_local_windows.ps1 -Domain telecom -Tag full
```
脚本自动:起适配器(:8001)、等 health、对齐单一变量、`--auto-resume`、`--timeout 720`、`--max-concurrency 1`。

### 汇总 + 对比
```bash
# raw results.json(5-18MB)不入库;summarize 抽成小汇总 JSON
python summarize.py <raw_results.json> --backend local --out ../../results/quantization/tau3/<ts>_<domain>_local.json
# 逐任务 pass/fail 对齐(纯 Python,跨平台)
python compare.py <cloud_raw.json> <local_raw.json>
```

## 工程坑(踩过并已修)

1. **`_coerce` schema bug(retail 杀手)**:模型 XML 工具调用参数是纯文本,适配层早期对所有值盲目
   `json.loads`,把 zip `"19122"` 转成 int → retail 字符串匹配失败累积 10 次 → `TOO_MANY_ERRORS` 熔断。
   **修复**(`adapter/toolcall.py`):`_coerce` 改为**按工具 schema 类型**转——schema=string 保留字符串,
   array/integer 才转。airline/telecom 关键参数多非纯数字串故未受影响;retail 大量用 zip/id 才踩中。
2. **PowerShell 引号转义**:转发参数给原生 exe(uv.exe)会吞内层引号,JSON 必须用 `\"` 反斜杠转义。
3. **系统代理 502**:Windows 系统代理(如 Clash 127.0.0.1:7897)被 httpx/LiteLLM 继承,本地请求经代理 →
   502。修复:`NO_PROXY=localhost,127.0.0.1`(curl 默认绕过本地代理,故 curl 通而 LiteLLM 不通,易误判)。
4. **gpt-5 不支持 temp≠1**:`temperature=0.0` 被 litellm `drop_params` 自动丢弃(用默认),两端一致。
5. **`--reasoning-effort` 文本模式无效**:该顶层参数只接 audio 路径;low reasoning 须写进 `--user-llm-args`。
6. **M50 单模型**:适配器(:8001)与生产 daemon(:8000)不能同跑(二次加载 19GB → OOM Error 8)。

## 文件
- `run_cloud_linux.sh` — 云端基线运行器(mac/Linux)
- `run_local_windows.ps1` — 端侧 M50 运行器(Windows)
- `summarize.py` — raw results.json → 入库汇总 JSON
- `compare.py` — 逐任务 pass/fail 对齐(纯 Python,跨平台)
- `adapter/` — 端侧 OpenAI 兼容层快照(`server_oai.py` / `openai_adapter.py` / `toolcall.py`)
