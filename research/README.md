# research/

跨机器研究、实验与分析归档。**三台电脑同时开发 mano-alto——这里是大家互通的研究档案。**

## 命名规范

```
research/
  YYYY-MM-DD-<topic>.md        # 单篇分析/实验报告
  YYYY-MM-DD-<topic>/          # 需要多文件（脚本+数据+图）的实验目录
    README.md                  # 主文档
    *.py / *.json / ...        # 配套产物
```

- **日期**：实验/分析**完成**的日期（YYYY-MM-DD，GMT+8）。
- **topic**：kebab-case，短名描述主题（如 `kv-cache-audit`、`prefill-cache-reuse-spike`、`hallucination-validator-design`）。
- **作者**：在文档头部署名（hanning / 孟德尔 / 墨丘利 / 尤利西斯 / 廖星 / 西西弗斯 / ...），方便跨机协作时知道找谁追问。
- **机器**：注明在哪台电脑上做的（DESKTOP-EUALFEF / mac / ...），原始数据/代码若在 workspace 外要给出绝对路径。

## 文档模板

```markdown
# <Topic>

- **Date**: YYYY-MM-DD GMT+8
- **Author**: <名字>
- **Machine**: <hostname>
- **Status**: draft / verified / superseded by <link>
- **Related**: <issue/OQ/spec 链接>

## 背景 / 动机
为什么做这件事，触发问题是什么。

## 方法
做了什么操作 / 跑了什么实验，参数/数据是怎样的，可复现命令。

## 结果
原始数据 + 图表 + 关键数字。**带单位、带日期、带样本量。**

## 结论 / Action Items
- 一句话结论
- 下一步要改的代码 / 要开的 issue / 要更新的 spec
```

## 跟其他目录的边界

| 目录 | 内容 |
| --- | --- |
| `research/` | 研究与工程档案：① 已完成的实验/分析报告（日期命名）② 跨阶段长期文档——`OPEN_QUESTIONS.md`（待决事项 backlog）、`run-on-stick.md`（端侧部署手册） |
| `scratch/` | 自己用的临时脚本/草稿，**不保证可读**，可随时删 |
| `CLAUDE.md` / `prompts.py` | 当前生产指令，不放研究 |

> 顶层只保留 `README.md` + `CLAUDE.md`；研究、待办、部署手册统一收在 `research/`。

## 长期文档（非日期归档）

| 文件 | 作用 |
| --- | --- |
| [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) | 待决方案 / 未拍板方向的 backlog（研究的入口与索引） |
| [run-on-stick.md](run-on-stick.md) | Phase 2 端侧（后摩 M50）部署手册（被 `config.py` 引用） |

## 索引

| 日期 | 主题 | 作者 |
| --- | --- | --- |
| 2026-06-08 | [kv-cache-audit](2026-06-08-kv-cache-audit.md) | 尤利西斯 (DESKTOP-EUALFEF) |
| 2026-06-08 | [multi-model-coresidency](2026-06-08-multi-model-coresidency.md) | 尤利西斯 (DESKTOP-EUALFEF) |
| 2026-06-09 | [asr-memory-audit](2026-06-09-asr-memory-audit.md) | hanning (mac) |
| 2026-06-09 | [asr-compilation-feasibility](2026-06-09-asr-compilation-feasibility.md) | hanning (mac) |
| 2026-06-09 | [asr-hotword-and-cross-model](2026-06-09-asr-hotword-and-cross-model.md) | hanning (mac) |
| 2026-06-10 | [quantization-tau3-airline-telecom](2026-06-10-quantization-tau3-airline-telecom.md) | 廖星 (DESKTOP-EUALFEF + mac_lx) |
| 2026-06-10 | [hallucination-benchmark](2026-06-10-hallucination-benchmark.md) | hanning (mac) |
| 2026-06-10 | [skill-creator-research](2026-06-10-skill-creator-research.md) | hanning (mac) |
| 2026-06-10 | [ondevice-demo-fixes-and-open-items](2026-06-10-ondevice-demo-fixes-and-open-items.md) | 墨丘利 (DESKTOP-MERCURY) |
| 2026-06-10 | [shell-tool-investigation](2026-06-10-shell-tool-investigation.md) | hanning (mac) |
| 2026-06-10 | [tool-call-10task-test](2026-06-10-tool-call-10task-test.md) | 墨丘利 (DESKTOP-MERCURY) |
| 2026-06-11 | [unified-setup-design](2026-06-11-unified-setup-design.md) | Claude (DESKTOP-7AEHFER) |
| 2026-06-11 | [skill-marketplace-design](2026-06-11-skill-marketplace-design.md) | Claude (DESKTOP-7AEHFER) |
| 2026-06-12 | [memory-design](2026-06-12-memory-design.md) | hanning (mac) |
| 2026-06-12 | [okr-and-product-gap](2026-06-12-okr-and-product-gap.md) | hanning (mac) |
| 2026-06-15 | [skill-adaptor-research](2026-06-15-skill-adaptor-research.md) | hanning (mac) |
| 2026-06-16 | [quantization-aider-polyglot](2026-06-16-quantization-aider-polyglot.md) | 廖星 (DESKTOP-EUALFEF + mac_lx) |
| 2026-06-16 | [execution-architecture](2026-06-16-execution-architecture.md) | hanning (mac) |
| 2026-06-16 | [shell-benchmark-m50-baseline](2026-06-16-shell-benchmark-m50-baseline.md) | 廖星 (DESKTOP-EUALFEF) |
| 2026-06-17 | [compaction-amnesia-micro-compact](2026-06-17-compaction-amnesia-micro-compact.md) | hanning (mac) |
| 2026-06-18 | [ondevice-fetch-and-cua-design](2026-06-18-ondevice-fetch-and-cua-design.md) | hanning (mac) |
| 2026-06-18 | [minimal-setup-analysis](2026-06-18-minimal-setup-analysis.md) | Claude (DESKTOP-7AEHFER) |
| 2026-06-18 | [mano-cua-4b-hmm-compilation](2026-06-18-mano-cua-4b-hmm-compilation.md) | hanning (mac) |
| 2026-06-23 | [agent-eval-survey](2026-06-23-agent-eval-survey.md) | 廖星 (DESKTOP-EUALFEF) |
| 2026-06-23 | [agent-eval-cases-plan](2026-06-23-agent-eval-cases-plan.md) | 廖星 (DESKTOP-EUALFEF) |
| 2026-06-23 | [compaction-benchmark](2026-06-23-compaction-benchmark.md) | 廖星 (DESKTOP-EUALFEF) |
| 2026-06-23 | [soe-client-form-factor](2026-06-23-soe-client-form-factor.md) | hanning (mac) |
| 2026-06-24 | [compaction-detail-retrieval-prefix-reuse](2026-06-24-compaction-detail-retrieval-prefix-reuse.md) | 廖星 (DESKTOP-EUALFEF) |
| 2026-06-24 | [app-packaging-and-distribution](2026-06-24-app-packaging-and-distribution.md) | Claude (mac) |
| 2026-06-25 | [end2end-benchmark-driven-fixes](2026-06-25-end2end-benchmark-driven-fixes.md) | 廖星 (DESKTOP-EUALFEF) |
