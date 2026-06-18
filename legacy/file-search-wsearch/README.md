# file-search (旧版 · Windows Search 后端) — 已归档

这是 file-search skill 的**旧实现**,Windows 端用 Windows Search 索引
(`Search.CollatorDSO` OLE DB + PowerShell ADODB)做文件名/内容检索。

## 为什么换掉
Windows Search 索引对**新建文件的内容索引有严重延迟**(几分钟甚至更久,且
覆盖不稳),导致"刚放进去的文件搜不到内容"——多次实测密码/文档内容搜不到。
体验远不如 macOS 的 mdfind。

## 现版(见 skills/file-search/)
- 文件名 → **Everything 的 `es` CLI**(索引 NTFS MFT,实时、秒级,新文件立即可见)
- 内容 → **grep**(限定 Documents/Downloads/Desktop + 文本类型 + 排除大目录),
  不依赖任何索引,可靠即时
- macOS 分支仍用 mdfind

保留此目录仅为溯源。
