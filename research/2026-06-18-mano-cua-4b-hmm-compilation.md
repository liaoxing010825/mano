# Mano-CUA 4B 编译为后摩 HMM — 实战全流程（VL 模型从零打通）

- **Date**: 2026-06-18 GMT+8
- **Author**: hanning (mac)
- **Machine**: 编译在远端火山 A100 机器（`ssh -p 12457 root@115.190.60.96`，8×A100-80G）；操作从 mac 发起
- **Status**: verified（三个 .hmm 实际编译成功，产物 8.9G 在远端 `/mnt/data/wanghanning/houmo_run/hmf/`；板上推理精度验证待做）
- **Related**:
  - 姊妹篇（对照）：[asr-compilation-feasibility](2026-06-09-asr-compilation-feasibility.md)（ASR 落在难度阶梯第 4 层=最难，未实编）——本篇是**第 3 层 HF 标准 VL 模型实编成功**的正例
  - 量化精度评测方法：[quantization-aider-polyglot](2026-06-16-quantization-aider-polyglot.md)、[quantization-tau3-airline-telecom](2026-06-10-quantization-tau3-airline-telecom.md)
  - 端侧部署手册：[run-on-stick.md](run-on-stick.md)
  - 源模型：`ms-swift/output/v3_sft_4b_thinking_20260512/v0-20260512-063617/checkpoint-124146`（Qwen3-VL-4B，GUI agent / mano-cua 用）

## TL;DR

**Mano-CUA 4B（Qwen3-VL-4B）已成功编译成后摩 XH2a 的 HMM，全流程实测约 30 分钟（不含踩坑调试）。** 它落在编译难度阶梯的**第 3 层（HF 标准模型）**——converter 现成支持 `Qwen3VLForConditionalGeneration`，架构不是 gap，跟 ASR（第 4 层、自定义 SANM 算子）形成鲜明对比。真正的工作量在 **环境搭建 + 3 个版本坑**（onnxscript 版本夹心、torch 2.8 的 version_converter bug、protobuf 2GB 限制），都已用「不改共享代码」的 monkey-patch 解决。产物 8.9G：`vit.hmm`(414M) + `llm_prefill.hmm`(3.84G) + `llm_decode.hmm`(3.83G) + 伴生文件。

## 编译链路（4 阶段）

```
HF checkpoint (Qwen3-VL-4B, bf16, 未量化)
  └─① 量化+导出 hmonnx   qwen3_vl_xh2a_export_hmonnx.py   →  vision/prefill/decode 三个 ONNX + golden
  └─② tcim 编译          tcim.build_from_hmonnx           →  vit.hmm / llm_prefill.hmm / llm_decode.hmm  ← 终点
  └─③ 打包               补伴生文件                        →  完整可部署目录
  └─④ 验证(待做)         qwen3_vl_xh2a_demo.py             →  板上/golden 推理精度
```

> 关键认知：`.hmm` 不是独立格式，就是 `tcim.build_from_hmonnx` 的编译产物。w8a16 下 prefill/decode 是**同一套 LLM 权重的两种编译形态**（prefill 批处理 prompt、decode 逐 token），各自内嵌一份 int8 权重，所以磁盘上「总和」≈ 原生 bf16，但**单份已砍半**（量化生效）。

## 工具链构成（一次搭好可复用）

后摩 HMM 编译需要 5 个组件拼起来（**2026-06-22 起全部复制进 `wanghanning/` 自包含，不再依赖共享 ws**）：

| 组件 | 来源（自包含后） | 作用 |
| --- | --- | --- |
| `xhquant` | `/mnt/data/wanghanning/houmo_deps/xhquanttool`（含预编译 `hsum_gpu.cpython-312.so`） | 量化器（GPU kernel） |
| `tcim` | `/mnt/data/wanghanning/houmo_compile/tcim`（解自 `ws/tcim.tar.gz`） | `build_from_hmonnx` 的 python 层 |
| `mlir_hmcc` | `/mnt/data/wanghanning/houmo_compile/mlir_hmcc` | MLIR 编译器 python 绑定 |
| `houmo` SDK | `/mnt/data/wanghanning/houmo_compile/houmo`（`bin/` clang-15/hmcc-opt/hdplcc/readhmm + `lib/`） | 底层 C++ 编译器 + 算子库 |
| `hmodel` (xh_model_zoo) | `/mnt/data/wanghanning/houmo_deps/houmo-examples-xh2/hmodel/xh2`（含 `Qwen3_VLConverterXH2a` + qwen3vl example + `data/calib_data`） | 模型 converter + 导出脚本 |

> 早期是「共享 ws 的 xhquant/hmodel + wanghanning 的 patch」混合架构；后为彻底解耦（避免别人更新 ws 导致 patch 失效），把 xhquant(323M) 和 houmo-examples(142M) 也 `cp -rL`（解 symlink）进 `wanghanning/houmo_deps/`。ws 源保持原样未动。

环境（实测可用，全在用户自己目录，不污染共享）：
- conda env `/mnt/data/wanghanning/envs/houmo`，**python 3.12**（关键：所有预编译 .so 是 cp312；机器 base 是 3.13 不兼容）
- SDK 解压在 `/mnt/data/wanghanning/houmo_compile/`
- 依赖：torch 2.8.0+cu128 / transformers 4.57.1 / numpy 2.1.3(<2.2) / **onnxscript 0.5.7** / onnx_ir / onnxruntime / qwen_vl_utils …

**激活命令（每次跑前 source，全 wanghanning 自包含）：**
```bash
source /root/miniconda3/bin/activate /mnt/data/wanghanning/envs/houmo
D=/mnt/data/wanghanning/houmo_compile; cd $D/houmo && source ./env.sh && cd $D
HMODEL=/mnt/data/wanghanning/houmo_deps/houmo-examples-xh2/hmodel/xh2
export PYTHONPATH=/mnt/data/wanghanning/houmo_run:$HMODEL:/mnt/data/wanghanning/houmo_deps/xhquanttool:$D:$D/houmo/python
export CUDA_VISIBLE_DEVICES=0
```

## 方法（可复现命令）

### ① 量化 + 导出 hmonnx（w8a16h1_sefp，精度最高方案）

```bash
cd /mnt/data/wanghanning/houmo_run   # 软链了 example 的 data/ 和 examples/
MODEL=/mnt/data/ws/project/ms-swift/output/v3_sft_4b_thinking_20260512/v0-20260512-063617/checkpoint-124146
python $HMODEL/examples/llm/qwen3vl/qwen3_vl_xh2a_export_hmonnx.py \
    --model $MODEL \
    --quant-type w8a16h1_sefp \
    --context-length 2048 \
    --image_max_size_h 448 --image_max_size_w 448
```
- w8a16 是**一步到位**（内部直接量化+导出），不需要先跑 `common_quant`（那是 w4a8 的 quarot/gptq 预量化才需要）
- 产物：`work_dirs/checkpoint-124146-XH2a/hmonnx/` 三个 ONNX + external_data + `golden/` + `meta.json` + `token_embedding.pt`
- 校准数据用 example 自带的 `data/calib_data/` 5 个公开数据集（CMMMU/COCO/DocVQA/MMMU/OCRBench）+ `images/`（**不缺，非后摩/非 Qwen 专有**）
- 实测 convert time ≈ 451s（含 vision + prefill + decode + golden）

### ② tcim 编译 .hmm

参数严格参照现有 `compile_vlm.py`：
```python
import tcim
# vit:  flash_attention=1, ndevice=1, enable_common_subgraph=True
# llm:  llm_opt=True, enable_common_subgraph=True  (prefill / decode 同参)
tcim.build_from_hmonnx(onnx, name, out_dir, work_dir, "xh2", 2, weights=external_data, ...)
```
- vit ~2min，prefill ~10min，decode ~10min
- 编译脚本 `/mnt/data/wanghanning/houmo_run/compile_hmm.py`（compile_vit/prefill/decode）

### ③ 打包伴生文件
从 `work_dirs/.../hf_config/` 复制 config/generation_config/preprocessor_config/tokenizer*/vocab/chat_template，加 `meta.json` + `token_embedding.pt` 进 `hmf/`，对齐现有 `/mnt/data/ws/project/quant/hmf/` 结构。

## 结果

**交付目录 `/mnt/data/wanghanning/houmo_run/hmf/`（共 8.9G）：**

| 文件 | 大小 | 说明 |
| --- | --- | --- |
| `vit.hmm` | 414 MB | Vision Encoder |
| `llm_prefill.hmm` | 3.84 GB | LLM Prefill |
| `llm_decode.hmm` | 3.83 GB | LLM Decode |
| `token_embedding.pt` | 778 MB | Token embedding |
| `meta.json` / `config.json` / `generation_config.json` / `preprocessor_config.json` | 小 | 模型元信息 / 配置 |
| `tokenizer.json` / `tokenizer_config.json` / `vocab.json` / `chat_template.jinja` | 小 | 分词器 / 模板 |

- 源模型 Qwen3-VL-4B（36 层 text + vision depth 24，bf16）→ w8a16h1_sefp 量化
- **量化生效验证**：原生 LLM 一份 bf16 ≈ 8G → int8 单份 ≈ 3.8G（砍半）。prefill/decode 各存一份故总和≈原生
- 全流程实测 ≈ 30min（量化导出 7.5min + vit 2min + prefill 10min + decode 10min），不含踩坑调试

## 三个版本坑（都已用「不改共享代码」的 monkey-patch 解决）

patch 全在 `/mnt/data/wanghanning/houmo_run/sitepatch.py`，run 脚本用 `python -c "import sitepatch; runpy.run_path(...)"` 注入；**没动共享的 xhquanttool 源码**。

1. **onnxscript 版本夹心**：代码一处用 `register(private=...)`（onnxscript ≥0.6.0 删了 private，import 即崩），另一处 assert `≥0.4.0`（0.2.2 被挡）。**可用窗口仅 0.4.0~0.5.7**，锁定 **0.5.7**。

2. **torch 2.8 的 version_converter bug**：`torch.onnx.export(dynamo=True)` 内部 `convert_version` 的 `_ConvertVersionPassRequiresInline` 在模型残留 functions（xh2a 自定义算子 inline 不掉）时抛 `PassError`。
   - **解法**：monkey-patch 该 pass 的 `call`，functions 残留时跳过版本转换（no-op，安全——目标 opset 通常已正确）。

3. **protobuf 2GB 限制**：`onnx_model.ByteSize()` 对 >2GB 的 LLM 模型溢出抛 `EncodeError`（protobuf 单 message 上限 2GB）。vision 小（428M）能过，LLM（4G）崩。
   - **解法**：patch `onnx.ModelProto.ByteSize`，溢出时返回 3GB 哨兵值 → 强制走 external-data 保存分支。

> 另一坑：`pkill -f` 会 killpg 把 SSH 连接带断；远端后台任务用 `nohup ... &` 启动后立即返回，别串联 pkill。

## 结论 / Action Items

1. **VL 模型（mano-cua 4B）编 HMM 是「第 3 层」工作量**：架构现成支持，真正成本是环境搭建 + 版本坑，**一次搭通后可复用**（环境/脚本/patch 都在 `wanghanning/` 下持久化）。与 ASR（第 4 层，自定义算子，数周–数月）形成对照。
2. 工具链版本是最大暗坑——**onnxscript 必须 0.5.7、python 必须 3.12、numpy <2.2**，记牢可省半天。
3. 下一步：
   - [ ] 用 `qwen3_vl_xh2a_demo.py` 跑板上/golden 推理，验证量化精度（参考 quantization-aider-polyglot 的评测方法）
   - [ ] 若要 GUI 场景精度更优：用自己的 GUI 截图数据（`/mnt/data/ws/cache_data/` 有 aitw/osworld qwen3vl 数据）替换通用校准集重导
   - [ ] 把 patch 反馈给后摩，推动 xhquanttool 修这三个版本兼容问题（治本）
