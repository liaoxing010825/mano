# Mano-ASR 编译可行性 — 混合架构落在编译难度阶梯的"最难层"

- **Date**: 2026-06-09 GMT+8
- **Author**: hanning
- **Machine**: mac (分析基于模型 config.yaml + 架构常识 + 内存审计实测)
- **Status**: draft (架构分析 + 难度定位;HMM 实编译未尝试)
- **Related**:
  - 模型架构:`/Users/mlamp/Documents/models/Mano-ASR-0.8B-Instruct-1.0/config.yaml`
  - 内存审计:[asr-memory-audit](2026-06-09-asr-memory-audit.md)
  - KV cache / 算力棒容量:[kv-cache-audit](2026-06-08-kv-cache-audit.md)、[multi-model-coresidency](2026-06-08-multi-model-coresidency.md)
  - OPEN_QUESTIONS #3(ASR 部署:Win CPU vs 算力棒 HMM)

## TL;DR

**Mano-ASR 落在编译难度阶梯的第 4 层(最难),且是该层里偏难的。** 难点不在"大",在"杂":自定义算子 × 多结构缝合 × 自回归解码,三个硬骨头叠乘。整体编进后摩 HMM ≈ 数周到数月的算法+编译攻坚,不是配置即通。**结论:坚持 OPEN_QUESTIONS #3 的方案 A(CPU),先治内存(见 memory-audit),不上 HMM。**

## 编译难度阶梯(从易到难)

| 层级 | 是什么 | 为什么是这个难度 |
| --- | --- | --- |
| **1. 白名单模型** | 厂商已验证的官方支持型号(ResNet/YOLO/标准 BERT/官方适配过的 LLM) | 算子全覆盖、量化方案现成、有参考样例。改配置即可,~零算法工作 |
| **2. ONNX 标准模型** | 已导出 ONNX 且只用标准算子集 | 编译器以 ONNX 为标准输入,图静态规整、算子受支持,可自动编译。痛点仅量化校准 |
| **3. HF 模型** | transformers 标准模型,但仍是 PyTorch 动态图,未导出 | 多一步 PyTorch→ONNX/IR 导出。标准 HF 通常可行,但自回归+KV-cache 需专门处理。有工程量,路径成熟 |
| **4. 其他模型** | 自定义架构/自定义算子/多结构缝合的非标准模型 | 无现成导出路径,自定义算子要手写 NPU kernel,动态结构要专门支持。每个不支持点都是独立攻坚 |

> 规律:**越「静态、标准、算子受支持」越易,越「动态、自定义、多结构缝合」越难。** 白名单=开箱即用,ONNX=自动编译,HF=多一步导出,其他=逐算子攻坚。

## Mano-ASR 的架构(混合模型)

来自 `config.yaml`,不是传统 ASR,是三/四套异构结构缝合:

```
音频 → [SenseVoice Encoder] → [Adaptor] → [Qwen3-0.6B 解码器] → 文字
        50层 SANM 自定义注意力   Transformer   自回归+RoPE+KV-cache
                              └→ [CTC Decoder] (另一条出字通路, Transformer)
```

| 部件 | 规模/dtype | 角色 |
| --- | --- | --- |
| SenseVoice Encoder | 0.27B / fp32 | "听":音频→特征。50 blocks、`selfattention_layer_type: sanm`、`kernel_size:11`、`sanm_shfit:0` |
| Audio Adaptor | 小 / fp32 | 转接 encoder→llm 维度(encoder_dim 512 → llm_dim 1024) |
| Qwen3-0.6B | 0.6B / bf16 | "解码器":特征→文字,真 LLM(故支持热词/书面化 prompt) |
| CTC Decoder | 小 / fp32 | 更快的并行出字通路,`ctc_weight: 1.0` |

**"混合" = 语音编码器 + LLM 解码器缝在一起。** 传统 ASR 没有 LLM 这部分。

### model.pt 与 HF model 的关系(常见混淆点)

```
Mano-ASR-0.8B/
├── model.pt          ← 3.8G:缝合后的整机(encoder+adaptor+ctc+微调过的Qwen3)打包成单一 PyTorch checkpoint
├── Qwen3-0.6B/       ← HF 标准格式的 Qwen3 原始模型(零件包):训练时初始化解码器用(init_param_path)
├── config.yaml       ← 架构定义(FunASRNano)
└── multilingual.tiktoken  ← 分词器
```
- `Qwen3-0.6B/` = **乐高零件包**(标准 HF),搭模型/读 tokenizer/读架构用
- `model.pt` = **拼装焊死的整机**,运行时实际加载的是它
- 关键:**它不是标准 HF 模型,而是 funasr 自定义 `FunASRNano` 架构** → 因此降不到阶梯第 3 层

## 为什么是第 4 层(三个叠乘的硬骨头)

1. **自定义算子**:SenseVoice 的 SANM 注意力(`sanm_shfit` / kernel 融合)不在标准算子库 → 要手写 NPU kernel。这是最难啃的。
2. **多结构缝合**:encoder + adaptor + Qwen3 + CTC,四套异构图要同时编进一张 HMM 图。
3. **自回归 + KV-cache**:Qwen3 当解码器 = 逐 token 生成 + 动态 shape。NPU/存算一体擅长固定 shape 大矩阵吞吐,**最怕动态形状和逐步循环**。HMM 对此的成熟度是大未知数。

### 叠加的容量约束

- 算力棒 24G 已被 35B 占 ~21G,剩 ~3G(见 [multi-model-coresidency](2026-06-08-multi-model-coresidency.md))
- 内存审计实测:ASR 权重虽仅 1.3G,**推理要顶到 5.5G**(那 3.48G 中间张量)
- NPU 上 activation 也要占内存 → **3G 余量很可能装不下**,除非先解决推理层开销
- 两个模型能否同时驻留算力棒,本身也未验证

## 结论 / Action Items

1. **整体编进 HMM ≈ 独立的数周–数月算法+编译工程**,风险点叠乘(自定义算子 × 自回归 × 容量),任一卡住即回退。
2. **坚持 OPEN_QUESTIONS #3 方案 A(CPU)**:CPU 不挑算子,RTF≈0.17 够快;唯一痛点(内存)经 memory-audit 证明是"推理层张量没释放",**改 daemon 几行**即可,无需上 NPU。
3. 若未来确需上 HMM,唯一可能的拆法:把标准 Qwen3 部分单独走 HF→ONNX(阶梯第 3 层),encoder 仍卡在自定义 SANM 算子(第 4 层)——**收益有限、风险集中在 encoder**,不建议现阶段投入。

- [ ] (前置依赖)先完成 memory-audit 的张量释放修复,确认 CPU 方案内存可接受 → 直接否决 HMM 路线的必要性
- [ ] (仅当 CPU 真不可接受时)向后摩确认:① HMM 是否支持 SANM 类自定义算子 ② 是否支持自回归 LLM 的 KV-cache 管理 ③ 3G 余量 + 双模型共驻可行性
