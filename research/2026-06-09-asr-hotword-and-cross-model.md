# ASR 热词实测 + mano-asr vs gpt-audio 横向对比

- **Date**: 2026-06-09 GMT+8
- **Author**: hanning
- **Machine**: mac (torch venv `/Users/mlamp/Projects/mano-hybrid-cua/.venv`;对比经 mlamp llm-gateway)
- **Status**: verified (实测;热词结论经模型作者确认)
- **Related**:
  - 热词代码:`asr/hotwords.py`(注入 seam)、`asr/asr_daemon.py`
  - 热词测试:`tests/asr_hotword_test.sh` + `tests/asr_hotword_score.py`
  - 模型设计原理:[asr-memory-audit](2026-06-09-asr-memory-audit.md)、[asr-compilation-feasibility](2026-06-09-asr-compilation-feasibility.md)
  - OPEN_QUESTIONS #1(热词增强)、#3(端侧部署)

## TL;DR

1. **热词在 torch/funasr 路径上官方不支持**(模型作者确认)。我们的实测现象与之吻合:加官方的 `@` 前缀能修部分专名(惠城环保、一致预期),但修不全(莎普爱思仍错)。→ 热词当**尽力而为的偏置**,真正可靠的是**闭集后处理纠错**(securities.csv 同音匹配)。
2. **mano-asr(本地 0.8B)金融专名命中率 84%,反超云端 gpt-audio-1.5 的 63%**,且 gpt-audio 出现整段**幻觉**。印证 Fun-ASR 的金融适配 + 抗幻觉是真能力。
3. **冷门正字(莎普爱思→沙、惠城环保→汇成)是所有通用 ASR 的共同盲区**(mano-asr 与 gpt-audio 犯完全相同的错),只能靠闭集后处理纠,不是换模型能解决的。

## 背景

语音输入金融指令需识别冷门股名 + 密集术语。先验证热词能否提升,再横向对比 mano-asr 与其它 ASR,判断是否值得换模型/换部署。

## 方法

- 用 macOS `say`(Tingting)合成 4 段中文金融语音(c1–c4),嵌入 securities.csv 里的冷门股名 + 术语,转 16k 单声道 wav。
- **热词**:stock names(securities.csv,17 只)+ jargon(20 个术语),经 `funasr` `AutoModel.generate(hotwords=...)` 注入(实测确认进了 `FunASRNano.get_prompt` 的 prompt)。A/B:无热词 / 有热词 / 加 `@` 前缀。
- **横向**:同 4 段音频送 `gpt-audio-1.5`(mlamp 网关 chat+input_audio)。Whisper 网关无可用渠道(`model_not_found`),故以 gpt-audio(同为 LLM-decoder SOTA)为对照。
- 打分:目标术语**子串命中**,统计 hit/total。

## 结果

### 1. 热词链路验证(注入机制是通的)

trace `FunASRNano.get_prompt` 确认:`generate(hotwords=[...])` 确实把热词拼进了 ChatML user message:
```
热词列表：[一致预期, 古井贡酒, ...]\n语音转写成中文：<|startofspeech|>!...<|endofspeech|>
```
即注入**机制正常**,与官方 prompt 格式一致。

### 2. 热词效果:弱且不稳

**合成音**上 `@` 前缀无变化(c2/c3 三档输出一致)——但合成音有同音字干扰,非决定性。

**真人录音**(同一句"…莎普爱思和惠城环保的北向资金和一致预期"):

| 目标词 | 无 `@` | 加 `@` |
| --- | --- | --- |
| 莎普爱思 | 沙普爱思 ❌ | 沙普爱思 ❌ |
| 惠城环保 | 汇成环保 ❌ | **惠城环保 ✅** |
| 一致预期 | 抑制预期 ❌ | **一致预期 ✅** |

`@` 修好 2/3。**`@` 是官方 CLI 的约定**(`core/.../commands/transcribe.py`:`["@"] + words[:100]`),README 示例却没写——两处官方用法自相矛盾。

### 3. ⚠️ 作者确认:torch 路径热词不支持

向模型作者(同事)确认:**热词在 pip-funasr(torch)路径上官方不支持**。官方完整热词能力在 **MLX 路径**(`Fun-ASR-Nano-2512-8bit`,mlx-community),其 prompt 模板(英文 system + `_prepare_prompt`)与 torch 的 `get_prompt` 不同。MLX 是苹果专属,Win CPU 部署用不了。
→ 结论:torch 路径热词是 best-effort,不能依赖。`@` 的提升属边际、不保证。

### 4. mano-asr vs gpt-audio-1.5(专名命中率)

| clip | 目标 | mano-asr 0.8B (本地) | gpt-audio-1.5 (云端) |
| --- | --- | --- | --- |
| c1 | 涪陵榨菜/中炬高新/海天味业/调味品/估值 | 5/5 ✅ | 5/5 ✅ |
| c2 | 莎普爱思/海正药业/龙虎榜/惠城环保/融资融券 | 3/5(沙、汇成) | 3/5(**同样**沙、汇成) |
| c3 | 古井贡酒/山西汾酒/泸州老窖/北向资金/一致预期 | **5/5 ✅** | **0/5 ❌(整段幻觉)** |
| c4 | 康冠科技/市盈率/分位/目标价 | 3/4 | 4/4 ✅ |
| **合计** | 19 | **16/19 = 84%** | **12/19 = 63%** |

**gpt-audio c3 幻觉**(三次重跑稳定复现,音频里没有这些内容):
> "真正的高端价格带上，茅台系增长稳健，五粮液稍显承压，泸州老窖动销继续改善。价格方面……"

mano-asr c3 则忠实转写(5/5)。这正是 README 宣称 Fun-ASR "有效应对幻觉"的体现。

## 结论

1. **热词此路(torch)走不通**,但它从来只是加分项——裸 mano-asr 已 84%。撤掉对 `@`/热词的依赖,代码保留注入 seam(`asr/hotwords.py`)以便官方支持落地后无缝对接。
2. **冷门正字盲区(莎/汇成)= 全行业通病**(连 gpt-audio 都同样错),解法是**闭集后处理**(securities.csv 同音/拼音匹配),非换模型。
3. **mano-asr 是当前金融 ASR 的强项档**:本地 0.8B、命中率超云端 SOTA、抗幻觉。结合 [memory-audit](2026-06-09-asr-memory-audit.md)(bf16 后 ~3G)与懒加载(闲时 0G),**没有换算力棒小模型的理由**——换栈既拿不回热词(传统 ASR 无 LLM decoder),又会丢掉 84% 基线和抗幻觉。
4. 机制澄清:mano-asr 金融基准高的根源是 **Qwen3 decoder 的语言先验**(高频固定搭配如"一致预期"概率压倒近音错写),不是"金融推理"。传统 CTC/Paraformer 无此结构,故领域词 WER 显著更高。

## Action Items

- [ ] **闭集后处理纠错**:server 拿到 ASR 文本后,对 securities.csv 股票名做拼音/同音匹配纠回(沙普爱思→莎普爱思)。这是冷门正字盲区的可靠解。
- [ ] 热词 seam 已就位(`asr/hotwords.py` 的 `build_hotwords`/`format_for_model`);若官方 torch 支持落地,只改这一文件。
- [ ] (低优先)若有 OpenAI 官方 key,补测真 Whisper 一档,完善横向对照。
- [ ] 动态热词(注入当前 session watchlist)留待热词路径可靠后再做。
