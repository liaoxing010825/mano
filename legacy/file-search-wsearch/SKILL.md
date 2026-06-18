---
name: file-search
tag: 工具
description: 在【不知道文件在哪】时,全盘定位文件——尤其按【内容】搜(能搜进 PDF/Word/Excel 正文,靠 OS 索引,秒级)。用于"我有个文件忘了放哪""哪份文档里写了 X""谁发我的那个 X"。如果已经知道大概目录、或文件是你刚生成的、或在 workspace 里,【不要用本 skill】,直接用 shell 的 `ls`/`find`/`grep` 更快更准。
---

# 文件全局检索(只在不知道在哪时用)

不知道文件在哪时,全盘定位——按 **content**(搜进 PDF/Word/Excel 正文,这是 `grep` 做不到的)
或 **name**。查的是 OS 索引(秒级)。

**已知大概位置就别用本 skill**,直接 shell 更高效:
- 已知目录找文件 → `ls <dir>` / `find <dir> -iname "*term*"`
- 已知目录搜文本内容 → `grep -rn "term" <dir>`
- 文件在 workspace 或任何隐藏目录(`~/.mano-alto/...`)→ 用 find/grep(OS 索引不含隐藏目录)
- 刚生成的文件 → find/ls(索引有延迟,搜不到新文件)

## 怎么用

```bash
uv run --script ${SKILL_DIR}/scripts/filesearch.py <mode> --query TERM [flags]
```

- `mode`:`name`(文件名含 TERM)/ `content`(正文含 TERM,主力)/ `both`
- `--ext pdf,docx`(限类型)· `--in "<目录>"`(限子树,绝对路径)· `--days 7`(近 N 天)· `--limit 30`

输出:每行一个**可直接打开的绝对路径**(最新在前),或 `(no matches)`。

## 用法

```bash
# 不知道名也不知道目录,只记得内容:
uv run --script ${SKILL_DIR}/scripts/filesearch.py content --query "api key"
# 某主题的近期 PDF:
uv run --script ${SKILL_DIR}/scripts/filesearch.py both --query "qwen agent" --ext pdf --days 14
```

线索越多越准(类型+关键词+时间)。结果太多就加 `--ext`/`--in`/`--days` 收窄;太少就换单个独特词、
或 `name`→`content`。找到后确认一份(`ls -la`,或 pdf/view_image 看内容)再答,报完整路径。

