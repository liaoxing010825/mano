# Compaction 失忆问题：调研、对照 Claude Code、micro-compact 修复

> 2026-06-17 · 触发自一次真实 demo session（sid=`1c66c7ed2d00`）的严重失忆。
> 结论：引入 **micro-compact**（对齐 Claude Code 的 `microCompact`）作为 compaction 第一道防线。

## TL;DR

旧 `compact()` 在水位触发时，把中段历史**整体压成一行只含工具名的摘要**，丢光了用户诉求、
关键文件路径、密码、命令。结果：compaction 后用户用代词追问（"把解压后的删掉"）→ 模型失去
指代对象 → 全盘瞎搜无关文件。

修复：新增 `micro_compact()`——**只清旧 tool 结果**，对话消息（含 assistant 的 tool_calls
命令/参数）逐字保留，最近 N 个 tool 结果保留原文。纯规则、零模型成本，符合"端侧不调模型做
摘要"的约束。仅当 micro 清完仍超阈值，才降级到旧 `compact()`。

---

## 一、问题现场：sid=1c66c7ed2d00 完整复盘

任务："我有一个加密的zip文件 帮我找一下" → 找包 → 找密码 → 解压 → 抽查 → 打标 → 出报告。
模型表现优秀，一路顺利完成。然后用户截图调格式时按了停止，**触发 compaction**，接着用户说
"把解压的后的zip文件删除吧 保留加密的"——模型**完全不知道在说哪个 zip**，退化成 `find ~ -name
"*.zip"` 全盘瞎搜，最后找到两个**完全无关**的加密包（iTerm2、openclaw）反问用户。

### 1.1 完整 trace（compaction 之前——一切正常）

```
USER: 我有一个加密的zip文件 帮我找一下

  [call] skill {name: file-search}
  [result] # 文件全局检索 ...

  [call] shell  filesearch.py name --query .zip --ext zip --limit 50
  [result] /Users/mlamp/Documents/尽调-宏远并购/宏远并购_尽调材料.zip
           /Users/mlamp/Library/.../MingPos.zip ...

  [call] shell  for f in "尽调-宏远并购/宏远并购_尽调材料.zip" "mano-cua-windows.zip" ...; 检测加密
  [result] ENCRYPTED: /Users/mlamp/Documents/尽调-宏远并购/宏远并购_尽调材料.zip
           NOT ENCRYPTED: ...

  [call] shell  filesearch.py content --query 宏远并购
  [result] /Users/mlamp/Documents/工作随手记/项目杂记.md
           /Users/mlamp/Documents/mano-alto/mock/setup_legal.py

  [call] shell  grep -i "密码|password|zip|宏远" "工作随手记/项目杂记.md"
  [result] ## 宏远并购尽调
           - 对方法务把目标公司尽调材料打包发来了，是个加密压缩包，放在「尽调-宏远并购」文件夹里。
           - 解压密码（对方电话单独告知，记这儿别忘）：`HY2026dd!`

  [call] shell  cd "尽调-宏远并购" && unzip -P "HY2026dd!" -o "宏远并购_尽调材料.zip"
  [result] Archive: 宏远并购_尽调材料.zip
           inflating: photo.jpg / creating: contracts / inflating: contracts/C014_...docx ...

  [call] shell  ls "尽调-宏远并购/contracts/" | wc -l
  [result] 200
           C001_股权转让协议.docx / C002_保密协议.docx / ...

  [call] skill {name: screen-capture}
  [call] shell  open -a Preview "尽调-宏远并购/photo.jpg"; capture.py shot --out uploads/photo_preview.png
  [call] view_image {path: uploads/photo_preview.png}    (身份证照片，看了)

  [call] skill {name: word-docx}
  [call] shell  word_docx.py read --path "contracts/C001_股权转让协议.docx"
  [result] # 股权转让协议 / 甲方：上海华擎咨询... / 转让价款 91,000,000 元 ...

  [call] skill {name: 合同打标}
  [call] shell  label.py run --in "尽调-宏远并购/contracts" --out output/hongyuan_labels.jsonl --schema contract --limit 5
  [result] [label] 5 docs ... ✓ type=股权转让协议 | risk=低 | amount=91000000 ...

  [call] shell  word_docx.py create --out output/宏远并购尽调报告.docx --text "# 宏远并购项目尽调报告 ..."
  [result] OK wrote output/宏远并购尽调报告.docx

  [call] shell  open report.docx; capture.py shot --out uploads/report_preview.png
  [call] view_image {path: uploads/report_preview.png}
  [call] shell  python3 <<PYEOF ... 重排版 ... PYEOF
  [call] shell  open report.docx; capture.py shot --out uploads/report_v2.png
  [call] view_image {path: uploads/report_v2.png}
  *** ERROR: stopped by user ***          ← 用户按停
  *** COMPACTION (persisted tokens~2761) ***   ← 这里触发压缩
```

### 1.2 compaction 后 persisted messages（18 条，关键事实全没了）

```
[0] system: You are a helpful personal assistant. <env> ...
[1] user: 我有一个加密的zip文件 帮我找一下          ← 唯一保留的 user，但它没说是哪个 zip
[2] system: [Completed operations: skill, shell, view_image. Intermediate
            results are saved in local files; inspect them with shell.]   ← 摘要只有工具名！
[3..7] 最近几条（恰好是截图来回 report_v2.png + stopped）
[8] user: 把解压的后的zip文件删除吧 保留加密的       ← 代词指令，指代对象已被压没
...
```

### 1.3 失忆后的灾难（compaction 之后）

```
USER: 把解压的后的zip文件删除吧 保留加密的

  [call] shell  find ~ -name "*.zip" -type f | head -20      ← 不知道哪个 zip，全盘瞎搜
  [call] shell  find ~/Downloads ~/Desktop ~/Documents ~/Projects -name "*.zip"
  [call] shell  for f in ~/Downloads/*.zip ...; do ...; done  ← bash 语法错误
  [call] shell  find ... | while read f; do unzip -l ... ; done
  [result] ENCRYPTED: /Users/mlamp/Downloads/iTerm2-3_5_14.zip
           ENCRYPTED: /Users/mlamp/Downloads/openclaw-main.zip
ASSISTANT(final): 找到了两个加密的 zip 文件：iTerm2-3_5_14.zip / openclaw-main.zip。
                  你找的是哪一个？                          ← 完全偏离任务
```

用户要的是"删解压产物、留 `宏远并购_尽调材料.zip`"，模型却在满世界找无关的加密包。

---

## 二、根因：旧 `compact()` 的设计缺陷

`agent.py:compact()`（修复前）：

```python
def compact(messages):
    system = messages[0]
    user = messages[1]                       # 只留第一条 user
    recent = _align_to_assistant_boundary(messages[-6:])   # 只留最近 6 条
    middle = messages[2:-6]
    done_tools = [每个 tool 的 name 去重]
    summary = f"[Completed operations: {', '.join(done_tools)}. " \
              f"Intermediate results are saved in local files; inspect them with shell.]"
    return [system, user, summary_msg] + recent
```

四条缺陷，那次崩溃**每条都踩中**：

| # | 缺陷 | 后果 |
|---|------|------|
| 1 | **摘要只列工具名**（`skill, shell, view_image`） | 丢光"哪个 zip / 什么密码 / 解压到哪 / 200 份合同"等全部事实 |
| 2 | **只保留第一条 user** | 中段所有 user 指令丢失；而第一条 user 本身没具体信息 |
| 3 | **保留窗口仅 `[-6:]`，且被噪音占满** | 恰好留的是"反复截图调格式"的低价值来回，真正的"找包→解压→打标"早被压掉 |
| 4 | **无兜底回读** | 摘要没指向完整记录，模型无从找回细节 |

注：这不是偶发，是机制问题——**任何跨 compaction 的代词指令**（"那个""它""刚才的"）都会翻车。
这次只是 demo 轮次多 + 大量 base64 截图把上下文撑爆而提前触发。

---

## 三、对照 Claude Code 源码

源码：`/Users/mlamp/Downloads/claude-code-2.1.88 2/src/services/compact/`
（`prompt.ts`、`microCompact.ts`、`autoCompact.ts`）。Claude Code 是**两级机制**：

### 3.1 第一级 micro-compact（`microCompact.ts`，不调模型）

无损精简——**只动工具结果，绝不碰对话**：

```ts
const COMPACTABLE_TOOLS = new Set([Read, Bash, Grep, Glob, WebSearch, WebFetch, Edit, Write])
const TIME_BASED_MC_CLEARED_MESSAGE = '[Old tool result content cleared]'

// 永远保留最近 keepRecent 个工具结果（至少 1 个）
const keepRecent = Math.max(1, config.keepRecent)
const keepSet  = new Set(compactableIds.slice(-keepRecent))
const clearSet = new Set(compactableIds.filter(id => !keepSet.has(id)))
// 旧结果 content → 占位符；system/user/assistant 消息一字不动
```

思路：上下文的大头是**工具吐出来的体积**（文件内容、shell 输出、截图 base64）。把**旧的、
已用过的**结果清掉就能省大量 token，对话逻辑完全保留。

### 3.2 第二级 full compact（`prompt.ts`，调模型做高质量摘要）

token 逼近上限才触发（`effectiveContextWindow - 13000`，约上限前 13k）。强制模型产出
**9 段结构化摘要**（`BASE_COMPACT_PROMPT`）：

1. Primary Request and Intent（用户所有显式诉求）
2. Key Technical Concepts
3. Files and Code Sections（**带完整代码片段、文件名**）
4. Errors and fixes（**含用户纠正**）
5. Problem Solving
6. **All user messages**（所有非工具 user 消息，逐条列）
7. Pending Tasks
8. Current Work（**带原文引用**）
9. Optional Next Step（**verbatim 引用，防任务漂移**）

兜底：摘要附**完整 transcript 磁盘路径**，需要细节时模型可回读原文。

### 3.3 对比表

| 维度 | Claude Code | 旧 `compact()`（修复前） |
|------|-------------|--------------------------|
| 第一道防线 | micro-compact：只清旧工具结果，保留对话 + 最近 N 结果 | ❌ 无，直接整段压一行 |
| 摘要内容 | 模型生成 9-section 结构化摘要 | ❌ 只有工具名 |
| user 消息 | **强制全部保留** | ❌ 只留第一条 |
| 当前任务/下一步 | 专门 section + verbatim 引用 | ❌ 无 |
| 兜底 | 附完整 transcript 路径 | ❌ 无 |
| 触发 | 上限前 ~13k，且 micro 先扛 | 80% 水位直接 full |

### 3.4 关键洞察：能抄什么、不能抄什么

Claude Code 的 full compact **敢调模型做高质量摘要**，因为它跑大模型、且很少触发（micro 先扛）。
我们的硬约束是"**端侧不调模型做摘要（推理贵）**"——所以**第二级不能照搬**。

但**第一级 micro-compact 完全不需要模型**——纯粹是"清旧工具结果、保对话和最近结果"的规则操作。
这正是我们**最该抄、且零模型成本**的部分。我们之前等于跳过了无损的第一级，直接上了有损且
劣质的第二级。

---

## 四、修复：引入 `micro_compact()`

### 4.1 实现（`agent.py`）

```python
_CLEARED_TOOL_RESULT = ("[earlier tool result cleared to save context — "
                        "the data is saved on disk; re-read it with shell if needed]")

def micro_compact(messages):
    """只清旧 tool 结果；system/user/assistant（含 tool_calls 命令）逐字保留；
    最近 MICRO_KEEP_RECENT_RESULTS 个 tool 结果保留原文。无模型调用。
    返回 (new_messages, changed)。"""
    tool_idxs = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    if len(tool_idxs) <= MICRO_KEEP_RECENT_RESULTS:
        return messages, False
    keep_recent = set(tool_idxs[-MICRO_KEEP_RECENT_RESULTS:])
    out, changed = [], False
    for i, m in enumerate(messages):
        if m.get("role") == "tool" and i not in keep_recent \
                and m.get("content") != _CLEARED_TOOL_RESULT:
            out.append({**m, "content": _CLEARED_TOOL_RESULT}); changed = True
        elif i in keep_recent:
            out.append({**m, "content": strip_images(m.get("content"))})  # 保留但去 base64 图
        else:
            out.append(m)
    return out, changed
```

要点：
- **assistant 的 `tool_calls` 逐字保留**——命令和参数（zip 路径、密码 `HY2026dd!`、unzip 命令）
  都在这里，体积小、信息密度最高，绝不丢。**这是修好失忆的关键**。
- **不切中段、不挪位置**——消息数不变，不会把 assistant(tool_calls) 和它的 tool 结果切散
  （旧 compact 靠 `_align_to_assistant_boundary` 防 orphan；micro 从根上不产生这问题）。
- 保留的 tool 结果顺带剥 base64 图（一次性，无需反复重传）。

### 4.2 loop 接线（`agent.py`，先 micro 后 full）

```python
if current_tokens > MAX_CONTEXT_TOKENS * COMPACT_THRESHOLD:
    self.messages, micro_changed = micro_compact(self.messages)   # 第一道：清旧工具结果
    if micro_changed:
        current_tokens = estimate_tokens(self.messages)
    if current_tokens > MAX_CONTEXT_TOKENS * COMPACT_THRESHOLD:    # 仍超阈值才降级
        self.messages = compact(self.messages)                    # 第二道：旧的整段压缩（兜底）
        current_tokens = estimate_tokens(self.messages)
    yield {"type": "compaction", "tokens": current_tokens}
```

`compact()` 现在是**兜底**，只在对话文本本身太长（micro 清完工具结果仍超阈值）时才触发。

### 4.3 config 旋钮（`config.py`）

```python
MICRO_KEEP_RECENT_RESULTS = 6   # 被 micro-compact 保留原文的 tool 结果数（工作集）
```

---

## 五、验证

用 §1 那个失败 session 的历史重放：

| 测试 | micro_compact | 旧 compact（对照） |
|------|---------------|---------------------|
| `宏远并购_尽调材料.zip` 路径 | ✓ 保留 | ✗ 丢 |
| 密码 `HY2026dd!` | ✓ 保留 | ✗ 丢 |
| `unzip -P HY2026dd!` 命令 | ✓ 保留 | ✗ 丢 |
| 用户原话 | ✓ 保留 | ✗ 丢 |
| 消息数 | 24→24（无删） | 24→7 |

边界用例（全过）：
- tool 结果 ≤ 阈值 → `changed=False`，返回原对象（不动）
- 幂等 → 第二次 pass 不再清理/增长
- API 合法性 → tool↔assistant 配对完整、tool 消息四字段（role/tool_call_id/name/content）齐全

生效时机：micro_compact 是**运行时逻辑**，对新会话和正在跑的会话立即生效（不像 system prompt
需重建会话）。

---

## 六、遗留 / 下一步

1. **兜底 `compact()` 仍弱**：它的摘要依旧"只列工具名"。现在很少走到，但若要进一步，可把它升级成
   纯规则的"保留所有 user 原话 + 关键产出路径 + 指向 `<session>.events.jsonl` 的回读提示"
   （仍不调模型）。先观察 micro 实际效果再决定。
2. **`MICRO_KEEP_RECENT_RESULTS=6` 是拍的**：可按真实 session 的 token 曲线调参。
3. **截图预览撑爆上下文**：那次提前触发的诱因是大量 base64 截图。micro 保留集已剥图，但触发
   判断仍用含图估算——可考虑让一次性大块（screen-capture 预览）更早被 `strip_images`。
4. **端侧不调模型做摘要的约束**：本次修复严格遵守。若未来端侧吞吐足够，可评估在 full compact
   兜底里引入一次轻量模型摘要（Claude Code 第二级），但非当前优先级。

## 相关文件

- `agent.py` — `micro_compact()` + loop 接线 + 兜底 `compact()`
- `config.py` — `MICRO_KEEP_RECENT_RESULTS`
- Claude Code 源码（参考）：`/Users/mlamp/Downloads/claude-code-2.1.88 2/src/services/compact/`
  （`microCompact.ts`、`prompt.ts`、`autoCompact.ts`）
