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
| `research/` | **已完成**的研究和实验报告，需要被别人读、被引用、被归档 |
| `scratch/` | 自己用的临时脚本/草稿，**不保证可读**，可随时删 |
| `docs/` (顶层) | 面向用户/外部的稳定文档 |
| `CLAUDE.md` / `prompts.py` | 当前生产指令，不放研究 |

## 索引

| 日期 | 主题 | 作者 |
| --- | --- | --- |
| 2026-06-08 | [kv-cache-audit](2026-06-08-kv-cache-audit.md) | 尤利西斯 (DESKTOP-EUALFEF) |
| 2026-06-08 | [multi-model-coresidency](2026-06-08-multi-model-coresidency.md) | 尤利西斯 (DESKTOP-EUALFEF) |
| 2026-06-09 | [asr-memory-audit](2026-06-09-asr-memory-audit.md) | hanning (mac) |
| 2026-06-09 | [asr-compilation-feasibility](2026-06-09-asr-compilation-feasibility.md) | hanning (mac) |
