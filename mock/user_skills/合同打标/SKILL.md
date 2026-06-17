---
name: 合同打标
tag: 法律
description: 批量给法律合同文件打标——按固定字段(类型/风险等级/风险点/金额/是否含敏感信息)逐份输出结构化结果。用户有一批合同要分类、做尽职调查初筛、标风险时用(几十到上千份),不是单份文档。全程本地模型运行,数据不出设备;输出一份 JSONL,可继续筛选和深挖。
---

# 合同批量打标(尽调初筛)

把一个文件夹里的合同**逐份打标**,每份输出一行 JSON 到 JSONL。适合**量大**的场景
(几十到上千份)——读每份合同、吐几个标签就是任务本身。每份是一次独立的本地模型调用,
上下文不累积,长任务便宜且可断点续跑。

## 怎么用

用 `shell` 工具运行,并传 **`timeout=0`**(大批量远超默认超时;0 = 不限):

```bash
uv run --script ${SKILL_DIR}/scripts/label.py run \
    --in <合同文件夹> --out output/labels.jsonl --schema contract
```

- `--in`   合同文件夹(workspace 相对路径,或用户文件的绝对路径;读 .docx / .pdf / .txt / .md)
- `--out`  JSONL 输出(workspace 相对路径;默认 `output/labels.jsonl`)
- `--schema`  打标字段集(默认 `contract`)
- `--limit N`  只标前 N 份(全量前先抽查)

逐份打印进度,结尾给 `N 份成功 / M 份失败` 汇总。**可续跑**:重跑会跳过 JSONL 里已有的文件。

`contract` 字段:`type`(合同类型)、`risk_level`(高/中/低)、
`risk_flags`(控制权变更 / 超高违约金 / 自动续约 / 缺签字页 / 含敏感信息)、
`amount`(金额)、`has_pii`(是否含个人敏感信息)。

## 打标后:筛选 + 深挖

JSONL 是纯文本,用 `shell` 初筛,再对重点深读:

```bash
# 各风险等级数量
grep -o '"risk_level": *"[^"]*"' output/labels.jsonl | sort | uniq -c
# 高风险合同(值得人工/深读)
grep '"risk_level": *"高"' output/labels.jsonl
# 命中"控制权变更"的
grep '控制权变更' output/labels.jsonl
```

高风险的,读原文(`pdf` skill 抽文本,或 `screen-capture`+`view_image` 看)抽出具体条款。
打标是**漏斗**:全标 → 筛 → 深读少数几份。

## 注意
- 用**本地模型**,数据不出设备;上千份只费本地算力,不花云端 token。
- 一次一份(端侧本就串行);大批量可无人值守跑,每份后落盘续跑。
- 解析失败的会报告并跳过(不重试);重跑可补,或缩小 `--in`。
