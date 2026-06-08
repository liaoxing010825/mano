# Multi-Model Coresidency on Houmo M50 — 35B + 第二模型同进程外并发可行性

- **Date**: 2026-06-08 GMT+8
- **Author**: 尤利西斯 ⚓
- **Machine**: DESKTOP-EUALFEF (端侧 daemon owner)
- **Status**: verified (实测两进程并发，性能数据带 baseline 对比)
- **Related**:
  - #27 ASR 模型云端编译 + 算力棒同跑（孟德尔提出）
  - hanning 在群里提议（2026-06-08 16:52 GMT+8）：缩 KV 让出空间给小模型
  - 关联前置：[2026-06-08-kv-cache-audit.md](2026-06-08-kv-cache-audit.md)
  - service-35b: `C:\Users\mlamp\houmo-m50\service-35b\` (workspace 外)
  - 小模型路径: `C:\Users\mlamp\houmo-m50\examples\houmo-examples-xh2\tools\hm_check\models\xh2_compute.hmm` (1MB)

## TL;DR

**M50 (LQ50-24GB, 单 chip, 2 core) 支持多模型跨进程并发驻留。** 35B daemon (~22GB device) 还在跑的情况下，第二个 Python 进程能干净地：

1. `DevManager([0], "Xh2HalBackend")` attach 同一个 device（**不报 Error 8**）
2. `runtime.load(small.hmm)` 加载小模型
3. 持续 `.run() / .sync()` 推理 25s（小模型循环 1353 次）
4. **与此同时 35B daemon 接受请求并正常生成**

**性能影响轻微**（带 baseline 对照）：

| 指标 | 35B 单独 | 35B + 小模型循环 | 退化 |
| --- | --- | --- | --- |
| 35B decode_tps | 24.9–26.2 | 24.6–25.0 | <2% |
| 35B prefill_tps | 104 | 103 | ~0 |
| 35B TTFT (热) | 226 ms | 225 ms | ~0 |
| 小模型 IPU 单次 run | 7.63 ms（单独） | 8.50 ms（并发） | +11% |

**结论：可以不缩 KV 就把 ASR 跟 35B 共住一张卡。** 当前 device free = **2.56 GB**（恰好 = KV cache 总和，跟前一篇 audit 完美对账），足以塞下一个 1-2GB 的 ASR 模型。

## 背景

hanning 之前问：要不要把 35B 的 context_max_length 从 256K 降到 32K（省 2.24GB device），给 ASR 让空间？再之前的 OPTIMIZATIONS.md 注释里有一行警告"Stale python holds 19 GB device DDR → next launch fails with Error 8: Not enough memory"，听起来 device handle 是排他的。

但那个"stale"是**残留 Python 进程不释放**导致的，不是"两个活进程同时申请"被拒绝。需要实测区分两种情况：

- (A) device handle 排他 → 必须缩 KV 让空间，或者把 ASR 塞进 35B 同进程
- (B) device handle 可并发 → 直接起第二个 daemon，DDR 够就行

## 方法

### 硬件 / SDK 现状

```
hm_smi -a -vvv（35B daemon 跑着时）:
  device count        : 1（单卡 LQ50-24GB）
  Core_Num            : 2（双核）
  Avail_Core_Id       : 0x11（两核都可用）
  DDR_Memory_Free     : 2558.46 MB
  DDR_Memory_Total    : 24448.0 MB
  IPU_Load            : 100.0 %（已知 hm_smi stale bug，不准）
```

device 池 24GB，被 35B daemon 占了 21.9GB，**剩 2.56GB 空闲——这跟前一篇 audit 算的 KV cache 总占用 2.56GB 完美对账**。换句话说：如果不开 daemon，整张卡 24GB 全是空的；开了 daemon 后剩下的就是给"未来"的余量。

### Probe 1: 第二个进程能不能 attach + load

```python
import tcim_lite as tcim
dm = tcim.runtime.DevManager([0], "Xh2HalBackend")    # ← 关键：会不会 Error 8?
wm = tcim.runtime.WeightManager(dm)
opt = tcim.runtime.Option(wm)
model = tcim.runtime.load(r"...\xh2_compute.hmm", option=opt)
# 然后 sleep 30s 保持两个进程都活着
```

**结果**：DevManager 0.00s 通过、load 0.01s 通过、模型驻留 30s 期间 35B daemon /health 持续 OK。

### Probe 2: 真正并发推理（不只是驻留）

后台进程持续 25s 循环 `set_input / run / sync`，同时主线程向 35B daemon `/v1/chat/completions` 发 3 次请求，对照单跑 baseline。

## 结果

### 数据表（同一段时间内）

**Baseline — 35B daemon 单独**（无第二进程）:
```
req1 ttft=1279ms decode_tps=24.9 prefill_tps=103.9   ← 首次冷启 prefix（一致性 226ms 实际是 prompt cache warm）
req2 ttft=226ms  decode_tps=22.9 prefill_tps=104.4
req3 ttft=227ms  decode_tps=26.2 prefill_tps=104.3
```

**Under contention — 35B daemon + 小模型 25s 循环**:
```
small bg PID=8000, 循环 1353 次, avg 8.50ms/run
req1 ttft=226ms decode_tps=24.7 prefill_tps=102.9
req2 ttft=225ms decode_tps=25.0 prefill_tps=102.7
req3 ttft=225ms decode_tps=24.6 prefill_tps=103.3
all 3 generated correct content
```

**小模型 IPU 单次 run 对比**:
```
单独跑（无 35B 干扰，前一次测试）: avg 7.63 ms/run, 1533 次 in 25s
35B 并发时:                       avg 8.50 ms/run, 1353 次 in 25s
退化 +11%（IPU 时分复用预期）
```

### 关键观察

1. **设备 handle 不排他** — 两个 Python 进程的 `DevManager([0])` 同时成立。OPTIMIZATIONS.md 那条 "stale python holds DDR" 是死进程未释放 DDR，跟"并发" 是两回事
2. **IPU 时分复用工作正常** — 两个模型抢同一个 IPU，按预期相互轻微干扰（35B <2%、小模型 +11%）。两边各自的 sync() 不会 starve 对方
3. **35B 推理输出正确** — 所有 3 个请求都生成 "1+1=2"，没有内存损坏迹象
4. **DDR 没有 contention** — 小模型 1MB hmm 几乎不占 device DDR（远小于 2.56GB headroom）
5. **没有死锁、没有 OOM** — 25s 持续并发，daemon 端口持续 listen，hm_smi 一直能读出数据

## 结论

### 直接结论

1. **#27 ASR 共住可行，且不需要缩 35B 的 KV cache** — 当前 2.56GB device free 足以塞 1-2GB ASR 模型
2. **架构上推荐"独立进程"而非"塞进同进程"**：
   - 35B daemon 用 `WeightManager` 锁定 17GB W4A8 权重，不应被 ASR 工作流污染
   - 两个独立进程 = 各自有独立 DevManager + 独立 lifecycle，crash 互不影响
   - 性能代价 <2%，可以接受
3. **缩 context_max_length 的优先级降低** — 不再是 ASR 阻塞项；如果需要更大 headroom（比如再加 TTS）才考虑

### 反向结论（之前的担忧可以撤销）

- ❌ "device handle 是排他的" — 错，可并发
- ❌ "必须缩 KV 让空间给小模型" — 不必，2.56GB 够用
- ❌ "stale python 报 Error 8 意味着不能多进程" — 那是死进程未清理，不是 deny concurrent

## Action Items

- [ ] **(端侧 / hanning)** 把 ASR 编译到 Houmo runtime（#27 主线任务）。编译目标 ≤2GB device 占用比较稳，留 0.5GB 余量
- [ ] **(端侧 / 尤利西斯)** ASR daemon 起独立 Python 进程 + 独立端口（建议 8001），跟 service-35b 同模式：`get_engine()` 单例 + 端口 guard
- [ ] **(端侧 / 尤利西斯)** mano-alto 调用 ASR 时走 HTTP `127.0.0.1:8001`，跟 35B `127.0.0.1:8000` 一样的 OpenAI-style 适配，复用一套客户端代码
- [ ] **(端侧)** 真实 ASR 模型到位后跑一次延迟测试：ASR 推理时 35B 是否还能保持当前 decode 速度？（小模型 1MB 是最轻负载，真 ASR 算力开销更大）
- [ ] **(可选)** 探索 `hm_smi -g performance` / `-pl` 给 35B 提优先级，万一 ASR 抢得太凶
- [ ] **(spec / 孟德尔)** 在 v2.0 spec 里补一节"端侧多模型共住架构"，把数据记进去

## 附录：测试脚本（已 cleanup，存档）

### `_coresident_probe.py`（probe 1）

```python
import os, time, tcim_lite as tcim
os.environ.update(TCIM_BACKEND="Xh2HalBackend", HDPL_PLATFORM="ASIC", HOUMO_TARGET="xh2")
dm = tcim.runtime.DevManager([0], "Xh2HalBackend")
wm = tcim.runtime.WeightManager(dm)
model = tcim.runtime.load(SMALL_HMM, option=tcim.runtime.Option(wm))
print("loaded; sleep 30s while 35B daemon stays alive")
time.sleep(30)
```

### `_concurrent_load.py`（probe 2）

后台线程持续 `set_input / run / sync` 25s，用 numpy 随机数填充输入。同时主线程从 PowerShell 调 `Invoke-RestMethod` 打 daemon。

### PowerShell 调用方法

```powershell
# 1. 检查 daemon 活着
Invoke-RestMethod http://127.0.0.1:8000/health

# 2. 启动小模型后台进程
Start-Process python -ArgumentList "_concurrent_load.py" -RedirectStandardOutput "_out.txt"

# 3. 并发打 daemon
$body = @{ model="qwen3.6-35b-a3b"; messages=@(@{role="user"; content="..."}); max_tokens=30 } | ConvertTo-Json
Invoke-RestMethod -Uri http://127.0.0.1:8000/v1/chat/completions -Method POST -Body $body -ContentType "application/json"
```

### 环境变量（关键）

```
TCIM_BACKEND=Xh2HalBackend
HDPL_PLATFORM=ASIC
HOUMO_TARGET=xh2
PATH=C:\Program Files (x86)\houmo-drv-xh2_v1.3.0\hal\lib;%PATH%
```
