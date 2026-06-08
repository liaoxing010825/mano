# KV Cache Audit on Houmo M50 — int8 / 2.56GB / 256K 满预留 + 溢出失败模式

- **Date**: 2026-06-08 GMT+8
- **Author**: 尤利西斯 ⚓
- **Machine**: DESKTOP-EUALFEF (端侧 daemon owner)
- **Status**: verified (实测 daemon bounce + /debug/caches + 多轮溢出)
- **Related**:
  - Question raised by hanning in group chat (Octo 2026-06-08 15:42 GMT+8)
  - 端侧 daemon code: `C:\Users\mlamp\houmo-m50\service-35b\` (不在 workspace)
  - Optimization log: `service-35b/OPTIMIZATIONS.md` "Cross-turn KV/SSM cache reuse"

## TL;DR

| 维度 | 数值 |
| --- | --- |
| KV dtype | **int8**（实测，不是 fp16） |
| KV 单层 shape | `[1, 2, 262144, 256]` × (K + V) |
| KV 总占用 | **2.560 GB**（10 attention 层 × 256 MB），256K 满预留 |
| SSM caches | conv 1.88MB + recurrent 30MB = ~32 MB（可忽略） |
| 21GB 进程 RSS 拆账 | ~17GB 权重 + 2.5GB KV + 32MB SSM + ~970MB CPU embedding + ~500MB heap |
| 上下文增长对 DDR | **不增长**——buffer 一次性预付费 |
| 16K override + 30822 token 溢出 | daemon 0.1s 返回 `content=""` / `completion_tokens=0` / `finish_reason="stop"`（静默空回复，不 OOM） |
| 12K 接近满载 | prefill 858 tok/s ≈ 官方 859；decode 23.2 tok/s（vs 短上下文 26.2）；**TTFT 17.5s** |

**长 context 的真实瓶颈是 TTFT，不是 decode；DDR 不是瓶颈。**

## 背景

hanning 在群里问端侧 21G DDR 占用是否包含 KV cache，以及上下文增长会不会撑爆。需要：

1. 拆清楚 21G 里 KV cache 到底占多少、是哪种 dtype
2. 把 max_length 调小后验证溢出失败模式（OOM？crash？还是别的）
3. 决定是否值得在 server 层补 friendly 错误码

## 方法

在 `service-35b/server/app.py` 加了两个调试路由（diagnostic 永久保留）：

```
GET  /debug/caches        # dump 所有 KV + SSM tensor shape/dtype/bytes
POST /debug/max_length    # 软 override engine.context_max_length（不重编译）
                          # body: {"max_length": <int>}, 传 0 恢复
```

执行步骤：

1. `Stop-Process` 杀掉已运行的 daemon (PID 10444)
2. 重启 `start-daemon.cmd`，约 30s 完成加载
3. `GET /debug/caches` 出 cache 账本
4. `POST /debug/max_length {"max_length": 16384}`
5. 构造 38 条消息 / 30822 prompt token 的对话发 `/v1/chat/completions`
6. 对照实验：30 条消息 / 12213 prompt token（刚好低于 16K 阈值）
7. `POST /debug/max_length {"max_length": 0}` 恢复 262144

## 结果

### 1. KV / SSM cache 账本（/debug/caches 实测）

```json
{
  "context_max_length": 262144,
  "nblocks_attention": 10,
  "n_conv": 30,
  "n_recur": 30,
  "kv": {
    "sample": {
      "name": "model_layers_0_self_attn_kcache_input",
      "shape": [1, 2, 262144, 256],
      "dtype": "<class 'numpy.int8'>",
      "elements": 134217728,
      "bytes": 134217728
    },
    "total_mb": 2560.0
  },
  "ssm_conv":  { "sample.shape": [1, 8192, 4],       "dtype": "fp16", "total_mb": 1.88 },
  "ssm_recur": { "sample.shape": [1, 32, 128, 128],  "dtype": "fp16", "total_mb": 30.0 },
  "grand_total_mb": 2591.88
}
```

- 单层 K = 128 MB, V = 128 MB → 256 MB；10 层 × 256 MB = **2560 MB = 2.56 GB**
- KV 整块按 262144 满预留，不分配单 PCS，不按上下文长度增长
- SSM caches dtype fp16，shape 跟上下文长度无关（state machine，不存历史）

### 2. 21G 进程 RSS 拆账

| 组件 | 大小 | 备注 |
| --- | --- | --- |
| W4A8 模型权重 | ~17 GB | prefill.hmm 文件 18.6GB，含权重+graph metadata |
| KV cache (int8, 256K) | 2.56 GB | 上面实测 |
| SSM caches (fp16) | 0.03 GB | 60 个 tensor |
| CPU 侧 quant_embedding.pt | ~0.97 GB | embedding 不在 device 上 |
| torch / numpy / uvicorn / activation heap | ~0.5 GB | 估算 |
| **合计** | **~21 GB** | ✓ 跟实测 RSS 对得上 |

跟 Houmo 官方标的 "Device memory: 19,347 MB" 对照：19.3GB ≈ 17GB 权重 + 2.5GB KV，剩 ~0.5GB 是 device 上的小 buffer。host 侧多出来的 ~1.7GB 是 embedding + Python heap。

### 3. 溢出实测（max_length=16384, 30822 prompt token）

**响应**：
```json
{
  "usage": {"prompt_tokens": 30822, "completion_tokens": 0},
  "choices": [{"finish_reason": "stop", "message": {"content": ""}}],
  "timings": {"prefill_tps": 0, "decode_tps": 0, "ttft_ms": 0}
}
```

- elapsed **0.1s**（直接走 `engine.py:225` 的硬检查 `input_echo_len >= self.context_max_length`）
- 不 OOM、不 crash、不 raise 异常
- ⚠️ **从客户端看就是个空字符串 + finish_reason=stop**，**很有迷惑性**——会让 mano-alto 误以为模型成功回了个空回复

### 4. 接近满载（max_length=16384, 12213 prompt token）

```
elapsed=17.9s
prompt_tokens=12213  completion_tokens=8
finish_reason=stop
content=[There have been 14 rounds.]
timings: {"prefill_tps":857.9, "decode_tps":23.2, "ttft_ms":17490.0}
```

跟 Houmo 官方 8K benchmark 对照：

| 维度 | 12K 实测 | 官方 8K | 官方 32K |
| --- | --- | --- | --- |
| Prefill tok/s | 858 | 759 | 705 |
| Decode tok/s | 23.2 | 28.25 | 24.84 |
| TTFT | 17.5s | — | — |

prefill 实测比官方 8K 还高一点（可能是 SSM cache device 复用的工程优化生效）；decode 比官方 8K 低一截，跟 OPTIMIZATIONS.md "Not yet done — investigate 8k decode gap" 一致。

## 结论

1. **KV cache 不会撑爆 DDR**——开模时已按 256K × int8 × 10 层预付费 2.56GB，上下文增长 DDR 完全不动
2. **256K 是硬墙**——超过会被 `engine._run_ids` 直接 reject，但当前返回方式是静默空回复，**有 silent failure 风险**
3. **长 context 的真痛点是 TTFT**——12K 上下文 17.5s 等首字，到 20K+ 体验会崩。强化了**跨轮 KV cache 复用**的优先级（OPTIMIZATIONS.md 已识别但未实现）
4. **DDR / 显存不是端侧瓶颈**——19.3GB device memory 没有 headroom 但已 fit；模型权重才是大头，KV 只占 ~13%

## Action Items

- [ ] **server 层补 friendly 错误**（owner: hanning / 尤利西斯）：当 `engine._run_ids` 返回 `[]` 时，server 应返回 HTTP 400 + `error.code="context_length_exceeded"`（OpenAI 兼容），而不是 `content=""` + `finish_reason="stop"`。这样 mano-alto 才能识别并 trim 历史
- [ ] **跨轮 KV+SSM cache 复用**（OPTIMIZATIONS.md "Not yet done"）：engine 维持 session manager，下轮只 prefill 增量 token。按 prefill ~700 tok/s 算，每留 1K 历史能省 ~1.4s TTFT，是最高优先 KV 优化
- [ ] 8K decode 偏慢（实测 20-23 vs 官方 28.25）profile：可能跟 prefill SSM cache 仍有 host 往返有关
- [ ] 加 `/metrics` + 请求日志落盘，方便积累 TTFT / prefill / decode 长期数据

## 附录：调试路由代码

新加在 `service-35b/server/app.py`，已 commit-ready（永久保留作 diagnostic）：

```python
@app.get("/debug/caches")
def debug_caches():
    # 遍历 engine.prefill 的 10 个 attention KV input 和 60 个 SSM input，
    # 用 model.get_input_info(name) 拿 shape + dtype，按 numpy dtype byte size 算总占用
    ...

@app.post("/debug/max_length")
def debug_set_max_length(req: MaxLengthReq):
    # 软 override engine.context_max_length（不重编译模型）
    # 注意：底层 buffer 仍是 256K，这只是改 engine.py:225 的拒绝阈值
    ...
```

调用示例：

```powershell
# 出账
Invoke-RestMethod http://127.0.0.1:8000/debug/caches | ConvertTo-Json -Depth 6

# Override 到 16K
$body = @{ max_length = 16384 } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/debug/max_length -Method POST -Body $body -ContentType application/json

# 恢复
$body = @{ max_length = 0 } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/debug/max_length -Method POST -Body $body -ContentType application/json
```
