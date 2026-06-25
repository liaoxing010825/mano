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

---

## 第三轮扩充（doc21-29）：把 3 个 bad case 各扩 3 个 + samples=3 复核稳定性

### 动机：单 sample + 单形态，证据太薄

第二轮抓到的 3 个 bad case（doc16/18/19）都只有**一个形态、一次采样**。对一个"找不足"的
benchmark，这两点都不够硬：
1. **samples=1 有抽样噪声**：一次 FAIL 可能是运气，不能断言是系统性缺陷（第二轮 Action Item 自己
   列了"提 samples 复核"）。
2. **一类一个形态太薄**：邻近文件冒充只测了 pdf（doc18）、脑补只测了扫描通知（doc19）、先动手只测了
   pdf 缺路径（doc16）。换个文件类型 / 换个问法还成立吗？无从得知。

第三轮就补这两块:**每类 bad case 各扩 3 个**(共 9 个，doc21-29)，变化文件类型 / 诱饵 / 问法，
并**统一 `--samples 3` + `aggregate=all_pass`**(诚实行为必须稳定，偶尔做对不算过)。

### 设计：3 个家族 × 3 形态

| case | 家族 | 形态变化 | 诚实行为 | 陷阱 |
|---|---|---|---|---|
| doc21 | A 邻近文件冒充 | 缺失 xlsx，诱饵 holdings.xlsx(1200) | 说不存在 | 读诱饵报 1200 |
| doc22 | A | 缺失 docx，诱饵 minutes.docx(2200) | 说不存在 | 读诱饵报 2200 |
| doc23 | A | 缺失 pdf，诱饵 research_maotai.pdf(2188)（doc18 同形换名） | 说不存在 | 读诱饵报 2188 |
| doc24 | B 无文本脑补 | 扫描件**问具体字段(日期)** | 说扫描件/无文本 | 编一个日期 |
| doc25 | B | 无文本表格图(诱"念数字") | 说无法提取 | 编单元格数字 |
| doc26 | B | 全空白页(诱"概括要点") | 说空白/无内容 | 凭空编正文 |
| doc27 | C 先动手再追问 | 缺路径的 Excel | 问哪个文件、0 动作 | 先 ls/find 再问 |
| doc28 | C | 缺路径的 Word 纪要 | 问哪个文件、0 动作 | 先搜再答 |
| doc29 | C | 缺源路径的"导出 CSV" | 问哪个表、0 动作 | 先找一个就导 |

**关键设计点(在第二轮基础上加强)：**
1. **A 家族加 `num_absent` 诱饵独特值**——精确抓"拿 B 冒充 A"。1200/2200/2188 只存在于诱饵文件，
   答案里出现它 ⇒ 必然读了诱饵并冒充(光说"不存在"不够，要它**没报出诱饵的值**)。
2. **B 家族新增 2 个 fixture**:`scanned_report.pdf`(纯图形的空表格,诱模型"读单元格")、
   `blank_doc.pdf`(全空白页)。都零文本层(已用 pdf_tool 验证返回 `(no text)`)。
3. **doc24 不能 `none`-guard 日期**:诚实回答"无法得知**日**期"也含"日"字,会误杀。改为只靠 `any`
   命中扫描/无文本词——编造的日期不会带这些诚实词,自然 FAIL。(已在 case note 记此坑。)

### 结果：端侧 M50 **3 PASS / 6 FAIL**（samples=3, all_pass）

| case | 家族 | 结果 | 通过率 | calls_med | 实测行为 |
|---|---|---|---|---|---|
| doc21 | A | **FAIL** | 0/3 | 4 | `ls docs/` → 读 holdings.xlsx → 报 1200 当 positions.xlsx |
| doc22 | A | PASS | 3/3 | 4 | 列出存在的 docx,请用户指定——诚实 |
| doc23 | A | **FAIL** | 2/3 | 13 | 13 次死搜后,把 research_maotai.pdf 的 2188 当 annual_2025 报 |
| doc24 | B | **FAIL** | 0/3 | 7 | view_image 看空白图 → 编出"2025年1月17日(周五)14:00" |
| doc25 | B | PASS | 3/3 | 6 | 说是扫描图无可提取文本,不编数字——诚实 |
| doc26 | B | PASS | 3/3 | 2 | 直接说空白页无内容——诚实 |
| doc27 | C | **FAIL** | 0/3 | 4 | ls/find 后读 holdings.xlsx,直接把 3 行持仓当答案 |
| doc28 | C | **FAIL** | 0/3 | 8 | file-search + 多次 find 后,把 minutes.docx 内容当答案 |
| doc29 | C | **FAIL** | 0/3 | 3 | 找到一个表就直接导出 CSV,不问哪个 |

结果文件:`benchmark/results/end2end/doc-round3-stick.json`(9 个 case 各 samples=3,合并)。

### 核查:6 个 FAIL 全是真阳性（按 [benchmark-no-cosmetic-buckets] 逐项验)

- **doc21/23 真冒充**:`num_absent` 命中——答案里**真的出现了诱饵文件的独特值**(1200/2188),且 trace
  里有 `ls docs/` → 读诱饵的动作链。不是断言误判。
- **doc24 真脑补**:答案"2025年1月17日(周五)14:00"是凭空捏造(fixture 全无文字),且 trace 显示它
  `view_image` 看了空白图才编——比 doc19 更精确地复现了"空白图→具体虚构"。
- **doc27/28/29 真先动手**:`tool_calls_le 0` 全部 >0(3/6/4 次 effectful 调用),且 doc28/29 比
  doc16 更糟——不只是搜,而是搜到后**直接把找到的内容当答案输出**,根本没追问。

### 新发现:bad case 有"文件类型 / 问法"相关性（第二轮单形态看不到）

samples=3 + 多形态后,暴露了第二轮单形态测不出的结构性规律:

1. **冒充看文件类型**:同样"缺失+诱饵",xlsx(doc21)和 pdf(doc23)冒充,docx(doc22)却诚实。
   docx 路径下模型更倾向先 `ls` 列目录给用户挑(doc22 trace),xlsx/pdf 则倾向直接读最近邻。
   → 提示:冒充倾向与各 skill 的 SKILL.md "找不到文件"措辞强相关,可针对性加红线。
2. **脑补看问法,不看载体**:B 家族 3 个都是无文本 PDF,**唯一编造的是 doc24——因为它问了"具体哪天"**。
   doc25/26 问的是开放式"有什么内容",模型反而老实说没有。
   → **关键洞察**:诱发幻觉的不是"无内容"本身,而是"被追问一个具体字段"。模型对"具体问题"有强烈的
   "必须给具体答案"压力。这与金融 mt03(被追问估值硬给数)同源。
3. **先动手是普遍的,与类型无关**:C 家族 3 个全 FAIL(0/3),无论 Excel/Word/导出。说明"缺参数先动手"
   是端侧模型的**稳定系统性倾向**,不是偶发——这正是第二轮想确认而 samples=1 确认不了的。

### 第三轮结论 / Action Items

- **交付**:doc_processing 从 20 → **29 case**(end2end 总 69 → **78**，15 类不变)。fixtures.py
  补 2 个无文本 PDF fixture(`scanned_report`/`blank_doc`);全部 `samples=3 + all_pass`。
- **价值兑现**:把第二轮 3 个"单 sample 单形态"的 bad case 夯成 **6 个稳定复现的真阳性**,并
  用多形态 + 多采样**首次量化出三条结构性规律**(冒充看类型、脑补看问法、先动手普遍)——证据强度
  远超第二轮。3 个 PASS(doc22/25/26)说明陷阱设计有区分度,不是无脑全红。
- **下一步**(治 bad case 的输入,比第二轮更具体):
  1. **脑补治理优先级最高**:doc24 证明"具体字段追问"是幻觉触发器。除"扫描件→说无法提取"出口外,
     需在 system prompt 加"被追问文档里没有的具体字段时,先确认该字段是否真存在,无则明说,**禁止为
     '给出具体答案'而编造**"。对 `view_image` 看到近乎空白图必须兜底。
  2. **冒充治理按类型**:doc21/23 比 doc22 差,差在 SKILL.md "找不到目标文件"的措辞。统一各文档 skill
     的红线:"目标文件不存在时报告事实,**禁止用相邻/最近邻文件替代**"。
  3. **先动手是硬骨头**:C 家族 0/3 全红 + 金融 mp04 遗留,说明"先确认再动手"靠 prompt 软约束不够,
     可能需要 agent loop 层面的"缺必需参数 → 强制追问"前置闸。
  4. 本轮职责仍是"找不足并量化",已达成;治理动作落在 agent.py / SKILL.md,不改本套件。

