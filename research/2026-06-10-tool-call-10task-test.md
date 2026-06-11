# 10 任务端到端测试 — tool call 健康度 + 发现的问题

- **Date**: 2026-06-10 GMT+8
- **Author**: 墨丘利 (DESKTOP-MERCURY)
- **Machine**: 端侧 DESKTOP-MERCURY（后摩 M50 24GB，35B daemon + real Wind + real Kronos）
- **Status**: verified（10 任务 / 14 turn 全部产出 final，无致命失败；发现 2 类 Windows shell 真问题）
- **Related**: [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) #9（shell robustness）; 测试脚本 `scratch/run10tasks.py`

## TL;DR

跑 10 个发散任务（含 1 个 3 轮多轮对话，共 14 turn），全程 real Wind + real Kronos + 端侧 35B。
**今天此前修的坑（uv not found / ${SKILL_DIR} 反斜杠 / uv run spawn / argparse --begin / mock 幻觉）
零复现** ✅。**14 turn 全部产出 final，0 个 SSE error、0 个空回复、0 个彻底失败。**

但发现 **2 类新的 Windows shell 真问题**（都让模型多走几步试错，最终都自恢复、结果正确）——
本质都是 OQ #9（shell/skill robustness）的具体实例。

## 测试矩阵与结果

| # | 任务 | calls | 结果 | 备注 |
|---|------|------:|------|------|
| T1 | 纯对话（不调工具）| 0 | ✅ | 正确自我介绍，无多余工具调用 |
| T2 | 单股行情（茅台10日）| 3 | ✅ | 正确行情表 |
| T3 | 多股估值对比（茅台/五粮液/洋河）| 4 | ✅ | |
| T4 | 量化全链路（比亚迪 fetch+kronos）| 11 | ✅⚠ | 链路通；开头 4 个 ls/grep 探查偏啰嗦 |
| T5 | 指数（中证白酒月线）| 4 | ✅ | 走势分析，含 resolve 纠错（"中证白酒"→"中证白酒指数"）|
| T6 | 实时快照（茅台 realtime）| 3 | ✅ | |
| T7 | 不存在的股（999999.SH）| 3 | ✅✅ | **错误处理范例**：resolve NO MATCH → 明确告知查不到、不编造、请求正确代码 |
| T8 | 读文件（列 market 目录）| 1 | ✅ | 简洁 |
| T9 | 多轮（茅台行情→估值贵不贵→kronos）| 3/9/3 | ✅⚠ | **多轮连贯性好**："它"正确指代茅台；turn2 受 shell 坑拖到 9 步 |
| T10 | 模糊请求（白酒板块怎么样）| 12 | ✅⚠ | 理解为查白酒多股；12 步偏多 |

数据正确性抽查无误（茅台 PE_ttm 19.28、五粮液 24.38、市值 1.59万亿等均来自真 Wind；kronos
为真模型多次采样输出）。多轮指代消解、上下文复用均正确。

## 真问题（需进 backlog）

### P1. Windows 上 `python3` 命中 Microsoft Store 别名（3 次）
模型写 `python3 -c "..."` 时，Windows 把 `python3` 解析为 MS Store 安装别名，返回
`Python was not found; run without arguments to install from the Microsoft Store`。模型只好改用
`uv run python` 重试。
- 出现在 T9 turn2、T10（查多股估值时模型倾向用 `python3 -c` 做 json 处理）。
- 根因：git-bash PATH 里 `python3` 不指向真解释器；`python` / `python3` / `uv run python` 三者
  在本机行为不一致 —— 正是 OQ #9 的实例。

### P2. 裸 `open()` 读含中文 JSON → UnicodeDecodeError（1 次）
模型写 `open('wind/fundamentals.json')` 读含中文的 json，Windows 默认 GBK 编码 → `UnicodeDecodeError`。
模型试错后加 `encoding='utf-8'` 才成。
- 出现在 T9 turn2。
- 根因：Windows 默认编码非 UTF-8；模型按 POSIX 直觉写代码。

> P1+P2 把 T9 turn2 的估值查询从应有的 ~4 步拖成 9 步。**不是 tool 框架 bug，是模型在 Windows
> shell 下的命令试错。** 都自恢复、最终结果正确，但浪费 token + 拉长时延。

## 行为观察（非错误，可优化）

- **探查啰嗦**：T4 开头连发 4 个 `ls/grep` 查本地有无数据，本可直接 fetch。
- **多股任务步数偏多**：T9 turn2（9）、T10（12）。部分来自 P1/P2 试错，部分是逐股串行 fetch+cat。
- 这些都不影响正确性，但端侧模型的"动作经济性"有提升空间。

## 误报澄清（检测脚本，非真问题）

- `action不可用: skill: # Wind...`：`skill(name="wind")` 返回 SKILL.md body，里面含
  "not currently available" 这句给模型的提示文字，被检测脚本的关键词匹配误判。skill 加载本身成功。
- `空结果: shell`：来自 `grep 002594`（数据没下时无匹配）、`resolve` 返回 NO MATCH 等**正常**无输出情况。

## Action Items

1. P1/P2 归入 OQ #9（shell robustness）的具体修复清单。可选治法：
   - shell tool 注入 `PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8` 到子进程环境（根治 P2）。
   - shell tool 把 `python3`/`python` 规范化到真解释器，或禁用 MS Store 别名（根治 P1）。
   - 或在 SKILL.md/系统提示里明确"用 `uv run python`、读文件带 encoding='utf-8'"（弱办法，依赖模型遵循）。
2. 动作经济性：考虑在 wind SKILL.md 给"多股"场景一个批量示例，减少逐股串行。
3. 测试脚本 `analyze()` 的误报规则需收紧（skill body / grep 无匹配不算 issue）。
