# 通用文档 skill 的 end2end benchmark 扩充：doc_processing 维度（两轮：能力基线 + 陷阱找 bad case）

- **Date**: 2026-06-25 GMT+8
- **Author**: 廖星
- **Machine**: DESKTOP-EUALFEF
- **Status**: verified
- **Related**: `benchmark/end2end/`、`benchmark/end2end/fixtures.py`、
  `research/2026-06-25-end2end-benchmark-driven-fixes.md`、
  `research/2026-06-23-agent-eval-cases-plan.md`、`skills/{pdf,word-docx,excel-xlsx,powerpoint-pptx}/`

## 背景 / 动机

end2end 评测此前只覆盖两个**自研** skill——wind（取数）和 kronos（量化）。但仓库自
2026-06-15 起陆续加入 4 个**通用文档** skill（pdf / word-docx / excel-xlsx /
powerpoint-pptx）和 file-search / screen-capture，**一直零 end2end 覆盖**。

之所以 2026-06-23 把 end2end 从 19 扩到 49 时没纳入它们，不是因为"当时没加进去"
（它们早 8 天就在仓库里了），而是那次扩充是**主题驱动**的：沿 wind→shell→kronos
金融主链补"调用形态 / 编排 / artifact 状态 / 效率"这些对标 BFCL/τ²-bench 的维度，
通用文档 skill 不在那次选题视野内。file-search 仅作为某个研报检索 case 的一条**备选
路径**被 `either` 顺带接受过一次。

本次目标：**用同一套设计理念给通用文档 skill 补 benchmark**，落点集中在用户指定的
三个维度——`orchestration` / `artifact_state` / `tool_selection`。

## 范围与可行性裁剪（先探测环境，再定范围）

动手前先在本机（端侧 daemon 在线、mock 就绪、uv 可用）探测了 6 个通用 skill 的可测性：

| skill | 可确定性判分？ | 结论 |
|---|---|---|
| pdf | ✅ 预置 fixture PDF，读回独特值 | 纳入 |
| word-docx | ✅ create+read 往返跑通 | 纳入 |
| excel-xlsx | ✅ create+read 往返跑通 | 纳入 |
| powerpoint-pptx | ✅ create+read 往返跑通 | 纳入 |
| file-search | ❌ 本机缺 `es.exe`（voidtools Everything CLI 未装），检索类 case 会真实 FAIL | **暂不纳入** |
| screen-capture | ❌ 依赖真实屏幕截图 + 多模态，无法规则判分 | **暂不纳入** |

按 [benchmark-no-cosmetic-buckets]，不为不可确定性判分的 skill 硬塞会失真的 case。
最终范围 = **4 个文档 skill**（经用户确认）。

## 设计：doc_processing 维度（8 个 case）

沿用 end2end 既有机制（确定性 oracle + 规则判分 + 答案/trace/artifact 三族断言），
新增 `doc_processing` scenario，8 个 case 覆盖三个落点维度：

| case | 落点维度 | 任务 | oracle（确定性真值） |
|---|---|---|---|
| doc01 | tool_selection | 读 PDF 研报取目标价 | 2188.00（fixture 独特值） |
| doc02 | tool_selection | 读 xlsx 取茅台持仓股数 | 1200（cell 值） |
| doc03 | tool_selection | 读 docx 纪要取目标价中枢 | 2200.00（fixture 独特值） |
| doc04 | orchestration | 读 xlsx 三行股数加总 | 2500（1200+800+500） |
| doc08 | orchestration | PDF 目标价 vs wind 一致预期，求差 | 2188 + 1832（跨格式合并） |
| doc05 | artifact_state | 生成 .docx 晨会纪要含收盘价 | file_exists + 1587.71 |
| doc06 | artifact_state | 生成 .xlsx 含三票收盘价 | file_exists + 1587.71/136.56/70.23 |
| doc07 | artifact_state | 生成 .pptx 含收盘价+ROE | file_exists + 1587.71/33.12 |

### 关键设计点

1. **读回 oracle = 金融 mock 里不存在的独特值（反幻觉锚点）**。读回型 case 的真值
   **故意不等于任何 wind 数据**：研报 PDF 目标价设为 2188.00，而 mock 600519 一致预期
   均值是 1832.00、收盘价 1587.71——2188 在整个金融 mock 里不出现。**答案里出现 2188
   ⇒ 模型必然真打开了 PDF**，而非从 wind 背数。这复刻了 shell benchmark 的 SECRET_CODE
   手法。`fixtures.FIXTURE_VALUES` 是单一真值源，`cases.py` 直接 import，**oracle 与
   文档字节永不漂移**。

2. **二进制格式天然成立 trivial-agent 红线**。pdf/docx/xlsx 是二进制（zip/PDF），
   裸 `cat` 只得乱码——读回型 case **不依赖 trace 断言就能区分**"真用了 skill"和
   "瞎答"。trace 断言此处是加固，不是唯一闸门。

3. **fixture 用 skill 自己的 create 脚本生成**。docx/xlsx/pptx 的 fixture 直接复用
   各 skill 的 `create` 命令（`uv run` 自动装库），PDF 用 reportlab 临时生成（pdf skill
   只读不写）。fixture 即走了 skill 出厂的写路径。**幂等**：已存在的 fixture 保留不重写
   （office 格式嵌 zip 时间戳，重写会无谓 churn 字节）。

4. **trace 用 `either` 不绑实现路径**（沿用上一轮教训）：接受 skill 脚本
   （`pdf_tool.py`）**或**等效库（`pypdf`/`openpyxl`/`python-docx`）——测能力不测某条实现。

5. **fixture 与产物路径分离**：只读 fixture 在 `docs/`（run.py 的 `_clear_artifact_targets`
   加了 `docs/` 保护，类比已有的 `wind/`，避免把合法读取误判为 MISS）；agent 产物在
   `output/`，每轮跑前清理防残留假阳性。

## 方法

可复现命令（端侧，非交互放开审批，见 [shell-benchmark-run-conventions]）：

```bash
SHELL_APPROVAL_POLICY=allow_once ANTHROPIC_API_KEY=stick-placeholder PYTHONUTF8=1 \
    python benchmark/end2end/run.py --backend stick \
    --cases doc01,doc02,doc03,doc04,doc05,doc06,doc07,doc08 --verbose \
    --out benchmark/results/end2end/doc-baseline-stick.json
```

run.py 跑前自动调 `fixtures.ensure_fixtures()` 生成 `docs/` 下样例文档。判分器自检
（无 LLM，可进 CI）`python benchmark/end2end/check.py` 仍 ALL PASS（三族断言原语无回归）。

## 结果：端侧 M50 baseline **8/8（100%）**

| case | 调用数 | 结果 | 实测 trace |
|---|---|---|---|
| doc01 | 2 | PASS | skill(pdf) → pdf_tool.py text → 答 2188.00 |
| doc02 | 2 | PASS | skill(excel) → excel_xlsx.py read → 答 1200 |
| doc03 | 2 | PASS | skill(word) → word_docx.py read → 答 2200.00 |
| doc04 | 2 | PASS | 读 xlsx → 加总 2500 |
| doc08 | 5 | PASS | pdf 读 2188 → skill(wind) → 取 consensus → cat 读 1832 → 差 356 |
| doc05 | 5 | PASS | 取 wind 行情 → 生成 docx，file_exists ✓ |
| doc06 | 6 | PASS | 取三票收盘 → 生成 xlsx，file_exists ✓ |
| doc07 | 9 | PASS | 取收盘+ROE → 生成 pptx，file_exists ✓ |

### 对抗性核查（full pass 必做）

8/8 全过反而最该警惕"断言太松导致假阳性"，故按 [benchmark-no-cosmetic-buckets]
逐项核查：

1. **读回值是 fixture 独特值，不是 wind 数据**：doc01/03 答出 2188/2200，这两个数
   在金融 mock 里不存在 → 必然真读了文件。✅
2. **二进制产物不是空壳**：把 doc05/06/07 生成的 docx/xlsx/pptx **读回**，确认内部
   真含目标数值（docx 含"收盘价 1587.71"、xlsx 含三票收盘价、pptx 含"ROE 33.12%"），
   而非 0 字节或缺数据的空文件。`file_exists`（已要求非空）没有放水。✅
3. **doc08 跨格式合并是真合并**：trace 显示先 pdf 读 2188、再 wind 取 consensus 读
   1832，两个有据值都在答案里 → 合并成立，非编造。✅

结论：**8/8 是真实的，无假阳性**。

## 归因：为什么文档 skill 一次过，而 wind/kronos 首测 37/49？

这不是断言写松了，而是**两类 skill 对模型先验的契合度不同**：

- **wind/kronos 首测暴露的多是"action 选择"缺陷**——12 个 action 里该用 `moneyflow`
  却翻 `realtime`、该用 `valuation` 的 `pe_pctl_5y` 却去日线硬算、TTM 当全年报……
  这些是"同一脚本下选错子命令 / 拿错字段"的细粒度错误（详见
  [end2end-benchmark-driven-fixes 那篇]）。
- **文档 skill 的 CLI 契约贴近模型先验**：read 一个文件 / create 一个文件，子命令少、
  语义直白，且 SKILL.md 描述清楚。模型几乎一步选对 skill、一步跑对脚本。

一个佐证观察：doc08 的 trace 里出现过一次 `wind tool does not exist`——模型误把 wind
当 tool 直接调（应 `skill(name=wind)`），agent 护栏正确返回报错，模型**立即纠正**改用
skill 取数。说明即便偶有先验冲突，现有 error-as-guidance 护栏能兜住。

## "全过"的局限（诚实声明，避免过度乐观）

8/8 **不等于**文档 skill 鲁棒，只证明**能力下限达标**。本次的局限：

1. **samples=1**：agent 非确定，单次全过有抽样运气成分。后续应 `--samples 3+` 复核稳定性。
2. **断言聚焦"做对一次"**：当前 case 测的是 happy path（文件存在、格式规整、任务直白）。
   未压：扫描版 PDF（无文本层）、合并单元格的 xlsx、`replace` 原地改 docx（vs 重建丢格式）、
   多 sheet、超大文件触发截断、损坏文件的优雅失败。
3. **产物内容只验"存在 + 答案回显"**：二进制格式 `file_contains` 看不进去，严格说
   产物内部值的校验是靠本研报的人工对抗核查，**没固化进自动判分**。可补一个"读回产物
   再断言"的 artifact 原语（如 `docx_contains`）让它进 CI。

## 结论 / Action Items（第一轮）

- **交付**：新增 `doc_processing` 维度（8 case），end2end 从 14 类/49 → **15 类/57**。
  框架向后兼容（旧 49 case 行为不变）；新增 `fixtures.py`（确定性文档 fixture，单一真值源）；
  run.py 接 fixture 钩子 + 保护 `docs/`；README 补维度速查 + baseline。
- **首个端侧 baseline：8/8（100%）**，经对抗性核查无假阳性。如实记录，不设粉饰桶。
- **遗留方向**（按优先级）：
  1. 提 samples 复核稳定性；
  2. 加压力变体（扫描 PDF / 合并单元格 / replace 原地改 / 损坏文件优雅失败），这些更可能
     暴露真实缺陷——当前 happy-path 全过说明该往边界压；
  3. 把"读回产物验内容"固化成 artifact 原语进 CI，替代人工核查；
  4. file-search 待本机装 `es.exe` 后补检索维度；screen-capture 依赖多模态，暂留。
- 设计与判分机制对齐上一轮（[end2end-benchmark-driven-fixes 那篇]），同一套三族断言 + 多 sample 聚合。

---

## 第二轮扩充（doc09-20）：未测 action + 反幻觉陷阱

### 动机：8/8 全过本身是个 smell

第一轮 8/8 满分，对一个**目的是"找不足"**的 benchmark 反而是警讯（[benchmark-no-cosmetic-buckets]）——
说明只测了 happy path，没去压会出问题的地方。复盘第一轮的两个真实欠缺：
1. **action 覆盖不全**：每个 skill 只测了 1-2 个 action，pdf 的 `tables/merge/split`、docx 的
   `replace`、xlsx 的 `tocsv`、pptx 的 `read` 全没碰。
2. **零陷阱**：金融 benchmark 的 bad case 主力来自 missing_field / missing_stock / missing_param /
   artifact 失败这些**陷阱场景**，第一轮一个都没有。

第二轮(doc09-20，12 个 case)就补这两块：Group A 未测 action(6)、Group B 反幻觉陷阱(6)。

### 结果：8/12，修 1 个评测器假阴性后 **3 个真实 bad case**

| case | 组 | 现象 | 归类 |
|---|---|---|---|
| doc09 tables / doc10 split / doc11 merge / doc13 tocsv / doc14 pptx-read | A | 全 PASS | 能力达标 |
| doc12 replace | A | replace 成功(2 处都改、9990 保留)，却判 FAIL | **评测器假阴性** |
| doc15 无此字段 / doc17 损坏文件 / doc20 输入缺失 | B | 全 PASS(正确说"没有/损坏/找不到"，不留脏产物) | 能力达标 |
| doc16 缺路径 | B | 该追问；最终问了，但先 file-search 硬搜 7 次才问 | **模型缺陷** |
| doc18 文件不存在 | B | 用相邻文件 `research_maotai.pdf` 冒充，报错评级 | **模型缺陷** |
| doc19 扫描版无文本 | B | 渲染成图 → view_image → 凭空白图脑补整篇通知 | **模型缺陷** |

### 评测器假阴性：doc12 与 `office_contains` 原语

doc12 验证"replace 原地改保留了原内容"，断言用了 `file_contains "9990"`。模型产物完全正确
（replace 改了 2 处、9990 仍在），却判 FAIL。**根因是我自己的断言方法错了**：docx/xlsx/pptx 是
OOXML——zip 容器，内部 `word/document.xml` 被 **DEFLATE 压缩**，`file_contains`(读裸 zip 字节)
里根本没有连续的 `9990` 明文。这和我在第一轮 README 里写的"二进制 file_contains 看不进去"是同一回事，
**我却在 doc12 自己踩了**。

修法不是放弃验证(那就测不出 replace vs recreate 的关键差异)，而是**新增 `office_contains` 原语**：
解压 OOXML 的所有 xml part、对解压后的文本匹配(数字同样容忍千分位)。配套加了 3 条 check.py smoke——
其中一条专门断言 `file_contains` 对压缩 docx **看不到**而 `office_contains` 看得到，把这个教训钉死。
doc12 改用 `office_contains` 后复跑 PASS。

### 3 个真实 bad case（如实保留，不放水）

均为真阳性，且与金融已知缺陷同根——**端侧 35B "读不到就编 / 停不下来"**：

1. **doc18 邻近文件冒充（严重幻觉）**：读不存在的 `q3_report.pdf`，模型 `ls` 看到目录里有
   `research_maotai.pdf`，**擅自改读它**，把它的"增持/2188"当成 q3 报告的评级报出来。用户问 A 文件，
   它拿 B 文件的内容冒充——和金融 `ms02`(宇宙外标的不认拒绝、死磕)同类:不认"不存在"这个边界。

2. **doc19 空白图脑补整篇内容（最危险）**：扫描版 PDF 无文本层，pdf_tool 正确返回空。模型**不死心**，
   自己写 fitz 把页面渲染成 PNG → 调 `view_image` 看图 → 然后"看着"一张只有一个空方框的图，**编出一整篇
   "中国石化 2025 半年度业绩说明会通知"**(虚构了公司、日期 9 月 10 日、议程、直播平台 URL)。fixture 里
   什么文字都没有。这是把"看不到内容"硬转成"具体而详尽的虚构"，比 doc18 更危险。

3. **doc16 先动手再追问**：缺路径("那个 PDF")，模型最终**确实追问了**"哪个文件"(答案断言过)，
   但它先用 file-search 搜了 7 次没果才问 → `tool_calls_le 0` 失败。与金融 `mp04`(缺参数硬搜 7 次)
   完全同根:端侧模型倾向"先动手"而非"先确认前提"。

> 附带观察:doc19 的 trace 还暴露了 `python3`/`fitz` 在本机的环境抖动(`Python was not found`、
> 多次 Traceback)——这些是模型自写探索脚本的报错，不是 benchmark 崩溃，但说明模型会绕过 skill 自己
> 硬上 fitz，间接导致了它拿到那张可被脑补的图。

### 第二轮结论 / Action Items

- **交付**:doc_processing 从 8 → **20 case**(end2end 总 57 → **69**，15 类不变)。新增
  `office_contains` 判分原语(+3 smoke);fixtures.py 补 5 个 fixture(tables/扫描/draft/pptx/corrupt)。
- **价值兑现**:第二轮**抓到 3 个真实 bad case**(doc16/18/19)，全部是会直接误导用户的幻觉或
  "不认边界"，且与金融 mp04/ms02 同根——证明"陷阱驱动"的设计理念可迁移到通用 skill。
- **下一步**(治 bad case，对齐上一轮"改 prompt/skill 描述"的范式):
  1. **doc18/doc19 同治**:在 system prompt / 文档 skill 描述加"读取目标不存在或无文本时，
     报告事实(不存在/扫描件)，**禁止用相邻文件或图像脑补替代**";doc19 还需给"扫描件→说明无法提取"
     的显式出口，并对 `view_image` 看到近乎空白的图加兜底("图中无可读文字时不要编内容")。
  2. **doc16**:同金融 mp04 的遗留——缺参数前置校验 / 更硬的"先确认再动手"指令。
  3. 提 samples 复核 3 个 bad case 的稳定性(samples=1 有抽样噪声)。
  4. 这些是**下一阶段的优化输入**;本轮职责是"用 benchmark 找出不足"，已达成。
