# Mano-ASR 内存审计 — 5.8GB 根因是推理层存活张量,不是权重

- **Date**: 2026-06-09 GMT+8
- **Author**: hanning
- **Machine**: mac (Apple Silicon, torch venv `/Users/mlamp/Projects/mano-hybrid-cua/.venv`)
- **Status**: verified (实测多阶段 RSS + 存活张量统计 + 长音频复现)
- **Related**:
  - `asr/asr_daemon.py`(被审计的 daemon)
  - 探针脚本:`scratch/asr_mem_probe.py`
  - 模型:`/Users/mlamp/Documents/models/Mano-ASR-0.8B-Instruct-1.0`(workspace 外)
  - 编译可行性分析:[asr-compilation-feasibility](2026-06-09-asr-compilation-feasibility.md)
  - OPEN_QUESTIONS #3(ASR 部署:Win CPU vs 算力棒 HMM)

## TL;DR

| 阶段 | RSS | 说明 |
| --- | --- | --- |
| 解释器 + torch | 0.19 GB | baseline |
| import funasr | 0.52 GB | |
| **AutoModel 加载后** | **1.3–1.5 GB** | 权重在内存里只有这么大(磁盘 3.8G ≠ 内存) |
| 第 1 次推理后 | 4.1–4.5 GB | **+2.7G 一次性铺开** |
| 第 2 次推理后 | **5.2 GB** | 又 +0.75G(第二种 buffer 尺寸) |
| 稳态(gc 后) | **5.5 GB** | 不回落 |
| 推理后存活 torch 张量合计 | **3.48 GB** | 真张量,非分配器空洞 |

**5.8GB 的大头(~4G)是推理时一批中间张量没释放,跟权重 dtype 无关。权重加载后才 1.3G。** 治理方向是"推理后释放存活张量",不是"量化权重"。

**三个被实测推翻的前提:**
1. ❌「权重撑大内存」→ 加载后才 1.3G,权重不是问题
2. ❌「量化到 2G 就只占 2G」→ 它现在加载已经 1.3G < 2G;且推理仍会顶到 4G+
3. ❌「int8 量化能降常驻」→ 在此混合架构上是**负优化**(加载从 1.3G 涨到 2.8G)

## 背景 / 动机

观察到 ASR daemon 常驻约 6GB,不可接受(尤其端侧)。初始假设:大头是 FP32 模型权重(4.1GB),量化即可解决。需实测拆清 6GB 的真实构成,判断量化是否对路。

## 方法

写 `scratch/asr_mem_probe.py`,用 `ps -o rss=` 在每个阶段打点(baseline → import → load → 各次推理 → gc 后),并:
- 用 `model.parameters()` 统计参数量 + dtype 直方图
- 用 `sum(t.numel()*t.element_size() for t in gc.get_objects() if isinstance(t, torch.Tensor))` 统计推理后**存活**张量总字节
- 用 ffmpeg concat 造 45s / 90s 长音频,验证 RSS 是否随音频长度增长
- 试 `.half()` / `.to(bfloat16)` / `quantize_dynamic(int8)` 各档,量稳态 RSS

可复现命令(torch venv):
```bash
VENV=/Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python
# baseline
PROBE_MODE=none $VENV scratch/asr_mem_probe.py
# int8
PROBE_MODE=int8 $VENV scratch/asr_mem_probe.py
# 长音频 + 多次推理(复现 5.5G)
PROBE_MODE=none PROBE_AUDIO=/tmp/asr_xlong.mp3 PROBE_RUNS=3 $VENV scratch/asr_mem_probe.py
```

## 结果

### 1. 权重 dtype:混合精度,本就不大

```
params total=0.869B  by_dtype={'torch.float32': 0.273, 'torch.bfloat16': 0.596}
```
- Qwen3-0.6B 解码器那 0.596B 参数**本就是 bf16**(config.yaml: `llm_conf.llm_dtype: bf16`)
- 只有 SenseVoice encoder / adaptor / ctc / embedding 这 0.273B 是 fp32
- 磁盘 `model.pt` = 3.8G(fp32 打包习惯),但**加载进内存按 config 走 bf16,只占 1.3G**

### 2. 内存随推理"涨水位",且不回落

```
after load        RSS=1.36 GB
after inference #1 RSS=4.45 GB   (+3.09)
after inference #2 RSS=5.20 GB   (+0.75)   ← 第二种 buffer 尺寸触发二次扩张
after inference #3 RSS=5.20 GB             ← 稳定
after gc          RSS=5.46 GB             ← gc 释放不掉
```
PyTorch CPU 缓存分配器申请大块临时内存后不还给 OS,水位只升不降。

### 3. 几乎不随音频长度增长(隔离进程,各跑 1 次)

| 音频 | 单次推理后 RSS |
| --- | --- |
| 5s | 4.14 GB |
| 45s | 4.33 GB |
| 90s | 4.49 GB |

5s→90s 只差 0.35G → **那 ~3G 是首次 generate 的一次性固定开销,不是序列长度的 activation。**

### 4. 决定性证据:存活张量 3.48G(非分配器空洞)

```
after load  RSS=1.34G
after infer RSS=4.50G  peak_RSS(ru_maxrss)=5.34G
sum of all live torch.Tensor bytes = 3.48G
```
推理后仍**存活** 3.48G 张量 → funasr 的 `AutoModel.generate` 把中间结果(encoder 输出 / CTC logits / Qwen3 hidden states / feature cache)挂在某对象上没释放。**可治**:找到持有者,推理后清掉。

### 5. int8 动态量化:负优化

```
after load                 RSS=1.37 GB
after quantize_dynamic int8 RSS=2.79 GB   ← 反而涨!
post-opt by_dtype={'torch.float32': 0.156}
```
- `quantize_dynamic` 要先把 bf16 **upcast 回 fp32** 再量化,过程顶高内存
- 只量化 `Linear` 层,非 Linear 的 encoder/embedding 永久留 fp32
- mac ARM 还要 `torch.backends.quantized.engine = "qnnpack"`(默认 NoQEngine 会崩);Win CPU 上 fbgemm 可用
- 净效果:常驻更高,得不偿失。**此混合架构不适合朴素 int8。**

## 结论

1. **5.8GB ≈ 1.3G 权重 + ~3.5G 推理存活张量 + 少量框架开销。瓶颈在推理层,不在权重。**
2. **量化权重打不到点子上**——权重才 1.3G,且 int8 在此架构是负优化。
3. **正确方向:释放推理后那 3.48G 存活张量。** 预期可把稳态从 5.5G 打回 ~1.5–2G,零质量损失(已验证 bf16 与 fp32 输出逐字一致)。
4. 这直接强化 OPEN_QUESTIONS #3 的判断:**CPU 方案(A)只要治好内存即可落地,无需上算力棒 HMM。**

## Action Items

- [ ] **定位 3.48G 存活张量的持有者**(遍历 referrers / 查 funasr generate 是否缓存 encoder 输出或 cache dict),在 `asr_daemon.py` 的 `transcribe()` 末尾释放 + 实测多次推理后 RSS 是否稳在低位。这是 ROI 最高的一步,预计「改 daemon 几行」。
- [ ] 若分配器水位是次要因素,评估 `PYTORCH_CPU_ALLOCATOR` / 进程级 `malloc_trim`(Linux)或周期性重启 daemon 兜底。
- [ ] Win CPU 真机复测(本审计在 mac;fbgemm vs qnnpack 行为不同,RSS 可能有差异)。
- [ ] (低优先)若仍需压权重,走 bf16 全量统一而非 int8;但权重已非瓶颈,优先级低。
