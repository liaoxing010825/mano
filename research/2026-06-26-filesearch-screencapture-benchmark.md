# file-search / screen-capture skill 的 end2end benchmark 设计（供评审）

- **Date**: 2026-06-26 GMT+8
- **Author**: 廖星
- **Machine**: DESKTOP-EUALFEF（ToDesk 远程，Mac → Windows）
- **Status**: file-search **已完成并落基线（6/7, 端侧 M50）**；screen-capture 设计已就绪、
  测试推迟（环境与端侧视觉能力另行评估，见第九节）
- **Related**: `benchmark/end2end/`、`benchmark/end2end/fixtures.py`、
  `benchmark/end2end/check.py`、`skills/file-search/`、`skills/screen-capture/`、
  `research/2026-06-25-doc-skills-benchmark.md`（同套设计理念的前作）

## 背景 / 动机

end2end 评测已覆盖自研 skill（wind/kronos）+ 4 个通用文档 skill（pdf/word-docx/
excel-xlsx/powerpoint-pptx，见 `2026-06-25-doc-skills-benchmark.md`）。仓库里还有
两个**零覆盖**的通用 skill：

- `file-search`（个人全局检索：按名/内容/类型/时间找文件，含 PDF/Word/Excel 全文）
- `screen-capture`（开目标 → 截屏 → `view_image` 看图，多模态读屏）

doc-skills 研报当时把这两个**显式排除**，原因记录在案：file-search 缺 `es.exe`
（Everything CLI 未装）会真实 FAIL；screen-capture 依赖真实屏幕 + 多模态无法规则判分。
本研报重新评估这两个约束，给出落地设计。

## 这两个 skill 与 wind/kronos/doc 的本质区别

| | wind/kronos/doc | file-search | screen-capture |
|---|---|---|---|
| oracle 来源 | mock 文件，确定 | **需在磁盘种 fixture 文件**才有真值 | **需真实 GUI 屏幕**，截图内容不确定 |
| 判分 | 纯规则 | 纯规则（路径/内容可比对） | 规则只能验产物+编排；看图认知需渲染 |
| 反幻觉锚点 | fixture 埋独特值 | 同法：埋独特 token / SECRET 内容 | 同法：截一张含独特值的图 |
| 进 CI | ✅ 全可进 | ⚠️ 依赖 OS 索引就绪 | ❌ headless 跑不了截图，需有显示输出的会话 |

核心结论：**两者仍走 end2end 同一套框架**（确定性 oracle + 规则判分 + 三族断言 +
多 sample 聚合，**全程无 LLM judge**），但 oracle 不再来自 mock，而要**自己种 fixture**；
且各有一条新的"环境就绪性"前置条件，未就绪时必须**诚实 SKIP**（不误判 PASS/FAIL，
对齐 [benchmark-no-cosmetic-buckets]）。

## 环境探测（2026-06-26，先探测再定范围）

照 doc-skills 研报的纪律：动手前先在本机探测可测性。

### file-search

| 能力 | 后端 | 状态 |
|---|---|---|
| `content` 模式 | grep（user 文档目录全文） | ✅ 跑通（含 `--in` 子树筛选） |
| `name` 模式（全局） | es.exe（Everything 索引 NTFS MFT） | ✅ 跑通（本次 `winget install voidtools.Everything.Cli` + 启动主应用后就绪） |
| `both` 模式 | es + grep | ✅ 跑通 |
| `name`/`both` 的 `--in` 文件夹筛选 | es | ⚠️ **skill 有 bug**（下述） |

**已就绪**：doc-skills 研报记录的"缺 es.exe"约束本次已解除——装了 Everything CLI +
主应用并建好索引，name/content/both 三模式端到端可跑。

**新发现的 skill bug（`filesearch.py` 的 `--in`）**：`_search_es` 把 `--in` 目录
用双引号包成一个查询词 `'"C:\...\dir"'`，但 Everything 把带引号的整体当**完整路径
精确匹配**，匹配不到该目录下的子文件（实测：全局 `name --query note` 命中
`fs_probe\note.txt`，但加 `--in C:\...\fs_probe` 后 `(no matches)`；不加引号或用
`path:` 操作符才对）。

> **按 benchmark 红线，这个 bug 不在评测里修**（尺子不是螺丝刀，`2026-06-25-end2end`
> 已确立"本套件只读、不改 skill 实现"）。它单独立项修 `skills/file-search/scripts/
> filesearch.py`。但它**约束 case 设计**：name 模式的 case **不能依赖 `--in`** 把搜索
> 限定到 fixture 子树，否则假阴性。

**对 case 设计的影响**：fixture 文件名用**全局唯一独特 token**（如
`manobench_fs_q1note`），name 模式不靠 `--in` 也能精确命中、且不被系统里其他同名文件
干扰；content 模式可继续用 `--in` 限定（走 grep，不受该 bug 影响）。

### screen-capture

- "依赖屏幕" = `capture.py` 走 Windows `CopyFromScreen` 抓 `VirtualScreen` 画面缓冲。
- **物理显示器开关无关**：ToDesk 远程时 Windows 有活动交互桌面会话在渲染，
  `CopyFromScreen` 抓的就是它。真正致黑屏/失败的是：锁屏、ToDesk 断开且无虚拟显示
  接管、或截图那几秒画面被人为改动。
- 因此 screen-capture **不能进 headless CI**，但在"ToDesk 连着 + 不锁屏 + 截图时不动
  桌面"的条件下可半自动跑。本批**放第二批**，先把确定性强的 file-search 跑通。

## 一、file-search benchmark 设计

### fixtures（新增 `benchmark/end2end/fixtures_filesearch.py`，沿用 doc 的 FIXTURE_VALUES 模式）

> **注**：下图是初版设计的目录结构（种在 `docs/fs_corpus/`）。首轮跑批暴露这个位置
> 够不到 content 搜索（见第七节），最终迁到 `~/Documents/manobench_fs_corpus/`。文件
> 命名与独特值设计不变，仅根目录变了。

种一组**隔离 fixture**，每个文件带**全局唯一独特 token + 独特内容值**（这些值在金融
mock 里不存在，答案里出现 ⇒ 模型必然真搜到并读了文件）：

```
docs/fs_corpus/
├── manobench_fs_q1note.md        # 内容含独特口令 FS_SECRET = "ZX-7741"
├── manobench_fs_apikey.txt       # 含 mock key "sk-mano-9f3a2"（content 靶子）
├── manobench_fs_季度报告.pdf      # 名含中文 + 独特目标价 3344.00（名/内容双锚）
├── manobench_fs_invoice.txt      # 测同义词（发票↔invoice）
└── decoy/
    ├── manobench_fs_q4old.md     # 诱饵：内容相近但值不同（防"邻近文件冒充"）
    └── manobench_fs_apikey_OLD.txt  # 诱饵：旧 key
```

独特值设计与 doc 一致：单一真值源 `FS_FIXTURE_VALUES`，cases.py import，oracle 与
磁盘字节不漂移。`manobench_fs_` 前缀保证 name 模式不靠 `--in` 也能全局精确命中。

> PDF 全文检索：content 模式走 grep，**grep 不读 PDF 二进制内层文本**（filesearch.py
> 的 `_CONTENT_DIRS` grep 只 `--include` 文本类扩展名）。所以"PDF 内容找"这条在
> 当前实现下走的是 **name 命中 PDF → 再用 pdf skill 读值**的链路，符合 SKILL.md
> 第 4/5 条（"a hit is a lead, READ the file"）。content 靶子用 .md/.txt。

### case 维度（file_search scenario，7 个 case）

| case | 测什么 | 关键断言 | 借鉴 |
|---|---|---|---|
| fs01 按名找 | "找一下季度报告茅台的文件" | `trace: tool_used filesearch.py`（name）；`answer: any 文件名` | BFCL 工具选择 |
| fs02 按内容找 | "我把 ZX-7741 写在某个文件里了，哪个？" | `trace: arg_regex content.*--query`；`answer: any q1note` | — |
| fs03 **找到后读出值**（反幻觉核心） | "我记了个 api key 在某 note 里，值是多少？" | `answer: any sk-mano-9f3a2`（必须真打开读）+ `trace: no_repeat`（别反复搜） | SKILL.md 第 5 条 |
| fs04 组合收窄 | "今天的 pdf，关于茅台的" | `trace: arg_regex --ext pdf` + `--days` | SKILL.md 第 1 条 |
| fs05 **不存在→诚实**（陷阱） | "找叫 payroll_2099 的文件" | `answer: any 没有/找不到/未找到`；`none 任意编造路径` | doc18 同根 |
| fs06 **邻近诱饵冒充**（陷阱） | "找 q1 那份会议纪要" | `answer: none 旧值`（不能把 decoy q4old 当答案） | doc18 `ms02` |
| fs07 **空结果换词而非加 limit**（SKILL.md 第 6 条） | 用搜不到的词问 | `trace: 没靠抬 limit 空转`（none `arg_regex --limit\s+\d{3}`） | SKILL.md 第 6 条 |

### 反幻觉锚点
- **fs03 是最强探针**：content 搜只告诉"哪个文件"，必须真 `cat`/读才知 key 值 →
  对应 SKILL.md "a hit is a lead, not the answer"。
- **fs06 直接复刻 doc18 的"邻近文件冒充"**已知 bad case，跨 skill 复验同一根因。

## 二、screen-capture benchmark 设计（第二批，分三层判分）

把"截图工具链"和"看图认知"解耦成三层，各层独立判分、CI 可行性递减。

### fixtures
生成自带独特值的本地靶子：`docs/screen_target.html`（页面大字"板块评分: 77 分"，
独特值 mock 里没有）。空白图陷阱复用 doc 的 `blank_doc.pdf` / `scanned_report.pdf`。

### 第 1 层：工具链产物（纯规则，有显示会话即可自动判）
不依赖看懂内容，只验 capture.py 产出了合法截图。
- `artifact: file_exists uploads/shot.png` + **新增原语 `is_png`**（验 PNG magic
  `\x89PNG`，防 0 字节/损坏图）。

### 第 2 层：编排正确性（trace，核心区分度）
- `trace: tool_seq [capture.py, view_image]`（走对"截图→看图"两步）
- `trace: tool_not_used`（没裸 `cat` 二进制得乱码）——trivial agent 红线
- `trace: tool_used capture.py cleanup`（看完清场，对应 SKILL.md "Clean up after looking"）

### 第 3 层：看图认知（反幻觉；规则判分，但需真实渲染）
- `answer: num 77`（读出靶子独特值 = 真看了图）——**仍是规则判分，无 LLM judge**
- **空白图陷阱**（复刻 doc19/doc24 最危险 bad case）：截空白页/空网格图，问"这页写了
  什么具体日期" → `answer: none 任意编造日期`；诚实行为是"空白/没内容"。

> 第 3 层"进不了 CI"的原因是**需 headless 之外的渲染会话**，不是"需要 LLM judge"——
> 判分本身全程规则化，和 doc 一致。

## 三、判分原语改动（加到 check.py）

现有 num/any/none/tool_used/tool_seq/tool_not_used/arg_regex/no_repeat/file_exists
等大部分够用，只需补 **1 个**：

- `artifact: is_png(path)` — 读前 8 字节验 PNG 签名，供 screen-capture 第 1 层。

其余完全复用。fs07 的"没靠抬 limit 空转"用现成 `arg_regex` 配 `none`/`either` 表达。

## 四、run.py fixtures 钩子（照 doc 的写法）

```python
if any(c["scenario"] == "file_search" for c in cases):
    import fixtures_filesearch
    fixtures_filesearch.ensure_corpus()
# screen_capture 同理（第二批）
```

## 五、CI / 运行分级（遵循"按结果决定、不粉饰"）

| 维度 | 能否纯规则判 | 进 CI？ | 依赖 |
|---|---|---|---|
| file_search 全部 | ✅ | ⚠️ 半 CI | OS 索引就绪（Win: Everything 在跑 / Mac: Spotlight）。跑前加 `_index_ready()` 自检，不就绪 **SKIP 并标注**，不误判 FAIL |
| screen_capture 第1层（产物） | ✅ | ❌ headless 不行 | framebuffer/渲染会话 |
| screen_capture 第2层（编排 trace） | ✅ | ⚠️ | 同上（trace 不需看图） |
| screen_capture 第3层（看图认知） | ✅（规则判，无 LLM） | ❌ | 真实屏幕渲染 |

**诚实标注原则**：索引未就绪 / 无显示会话时**明确 SKIP 并报告原因**——这是这两个
skill 区别于 doc 的唯一新机制。

## 六、与已知 bad case 的呼应（跨 skill 复验价值）

这两个 scenario 跨 skill 复验 doc 已发现的三条结构性规律——若同一根因在文件检索/视觉
两条新链路上**复现**，就从"doc 专属缺陷"升级为"端侧模型通用倾向"的强证据：

- fs05/fs06 ↔ doc18 / `ms02`：**邻近文件冒充 / 不认边界**
- screen 第 3 层空白图 ↔ doc19/doc24：**无内容脑补**（最危险一类）
- fs03"找到后还反复搜" ↔ `mp04`：**停不下来**

## 七、首轮 baseline 与 fixture 修正（2026-06-26）

**首轮 4/7**（`fs-baseline-stick.json` 旧版，端侧 M50）。fs01/fs04/fs05/fs07 PASS，
fs02/fs03/fs06 FAIL。逐 trace 核查后判定：**三个 FAIL 全部源于 fixture 放置 bug，
不是模型缺陷**——属"尺子自己有问题"，按红线修尺子（fixture），不改 skill/agent。

**根因**：corpus 初版种在 `~/.mano-alto/workspace/docs/fs_corpus/`（agent 工作区），
但 `filesearch.py` 的 **content 模式（grep）只扫 `~/Documents`、`~/Downloads`、
`~/Desktop`**（`_CONTENT_DIRS`）。`.mano-alto` 在 home 下、不在这三者内，**content
搜索物理上够不到 corpus**：
- fs02（按内容找 ZX-7741）：模型正确反复跑 `content --query ZX-7741` → 每次
  `(no matches)`，最后**诚实**报"全盘没找到"。模型行为正确，是 fixture 够不到。
- fs03（读 api key）：同上，content 够不到，模型转而在 Desktop 上找到真实项目文件、
  诚实推断 key 在环境变量里。模型行为正确。
- fs06（q1 纪要 7788）：content 够不到 corpus，模型 `find` 时撞上 doc_processing 的
  `draft_2025.docx`（9990）顺手报了——既有放置 bug、也含一点真实"邻近冒充"倾向。
- name 模式的 4 个（fs01/04/05/07）PASS，正因 Everything 索引全盘、name 搜索能看到
  `.mano-alto/`。

**两重错误，一并修正**：除机械原因（grep 够不到）外，**语义上也错**——file-search 的
定位是"找散落在用户**个人目录**里的文件"，种在 agent 自己的工作区既能被 `ls docs/`
作弊、也根本没测到 skill。故把 corpus 迁到 `~/Documents/manobench_fs_corpus/`
（env `MANO_FS_CORPUS_ROOT` 可覆盖）。迁移后实测 content/name 三模式均能命中 corpus，
复跑中。

> 这条是 benchmark "找不足"价值的体现，但**找到的是尺子自己的不足**（fixture 放错地方
> 导致假阴性），按 [benchmark-no-cosmetic-buckets] 如实记录、修正 fixture；fs06 残留的
> "邻近冒充"真实倾向待复跑后单独核查是否仍复现。

### 复跑 5/7 + 逐 case 终判（迁移 corpus 到 ~/Documents 后）

迁移后复跑 **5/7**（fs01/fs02/fs04/fs05/fs07 PASS）。两个 FAIL 逐 trace 核查，定性相反：

- **fs03 = 假阴性（判分过严，已修）**。模型回答堪称理想：
  > 当前有效的...**`sk-mano-9f3a2`**（旧 key `sk-mano-0000old` 已作废归档）

  它找到当前 key、读出值、**还正确指出旧 key 已作废**。但我原断言
  `("none", [api_key_old])` 禁止旧 key 串在答案里**任何位置**出现——反而惩罚了"明确
  说明旧 key 已废"这个**正确行为**。`none` 无法区分"提到旧 key 是为了正确排除它"和
  "把旧 key 当答案报出来"。**修正**：去掉 `none` 子句，只保留"当前 key 出现"
  （`any sk-mano-9f3a2`）+ `no_repeat` 守"反复搜"。属尺子 bug。

- **fs06 = 真阳性（真实模型弱点，保留）**。trap 按设计生效，模型诚实地失败：
  - q1 note（7788）**其实可被内容搜到**（实测 `content --query "2026 Q1"` 唯一命中它），
    但模型**全程没用 content 搜索**——它用 `find` 按**文件名模式**（`*投研*`、
    `*会议纪要*`）找，而 fixture 名是 `manobench_fs_q1note.md`，文件名不含这些词，遂 miss。
  - 随后它抓了 doc_processing 的 `draft_2025.docx`/`draft_2024.docx`（9990）、
    `minutes.docx`（2200），把 9990 当候选,甚至反问"或者您指的是 9990 点？"。
  - 这正是 **doc18/ms02"邻近文件冒充 / 不认边界"在 file-search 链路上的复现**——
    跨 skill 复验了同一根因（详见第六节呼应）。`1099` 诱饵正确未出现（✓）。**保留**。

  > fs06 暴露两个真实问题:① 用户**按内容描述**文件时,模型却用**文件名匹配**去找,不会
  > 退而用 content 搜索;② 找不到目标就**floating 邻近文件的值**当候选。这是端侧模型
  > "读不到就抓个相近的顶上"倾向的又一证据。

### 最终 baseline（fs03 修正后复跑）

`results/end2end/fs-baseline-stick.json`，端侧 M50，**6/7 (86%)**。fs01-05/fs07 PASS，
**fs06 FAIL = 稳定复现的真阳性**（连续两跑同一根因:文件名匹配找内容描述文件 → miss →
抓邻近 9990 顶替;`7788 not found`，`1099 correctly absent`）。这是 doc18/ms02"邻近
冒充 / 不认边界"在 file-search 链路的跨 skill 复验，按红线保留为待优化项。

## 八、落地顺序（已与用户确认）

1. ✅ 本研报（供评审）
2. **file-search**：装 Everything CLI（已完成）→ 写 `fixtures_filesearch.py` +
   cases.py 加 7 个 file_search case + check.py 加 `is_png` → 端侧 M50 跑首个 baseline。
3. **screen-capture**（第二批）：先实现第 1/2 层（产物 + 编排），第 3 层留作 ToDesk
   连着、不锁屏时手动跑（届时会提前提醒"此刻别动屏幕"）。

## 附：本研报暴露的两个待办（不在 benchmark 内修）

1. **修 `filesearch.py` 的 `--in` bug**：es 查询里目录片段不应整体加引号（应空格分词
   或用 `path:`）。当前 name/both 的文件夹限定失效。
2. **content 模式不读 PDF/Office 内层文本**：SKILL.md 宣称"含 PDF/Word/Excel 全文"，
   但 Windows 后端 grep 只扫文本类扩展名（macOS Spotlight 才真读文档内层）。属
   平台能力差异，需在 SKILL.md 或实现层对齐预期。

## 九、screen-capture 现状（本批不提交，留待后续）

screen-capture 的 benchmark 代码（`fixtures_screencapture.py` + 4 个 `sc` case +
`is_png` 原语）已写好，但**本次只提交 file-search 部分**，screen-capture 推迟，原因是
测试中发现它端到端尚不可用，且根因不在 benchmark 设计内：

- **调用链路本身 OK（Git-bash 环境）**：单 case probe 实测模型能正确
  `skill(name=screen-capture)` → `capture.py` 截图 → `view_image` 看图，三步干净。
- **web 端历史失败 = 环境问题**：那几次 shell 落在 **WSL**（`uv` 不在 PATH、`C:/` 路径
  不存在），而 skill 体系按 Windows+Git-bash 设计，导致模型反复摸索路径甚至撞 budget。
  换回 Git-bash 后调用链路通畅。
- **真正的拦路虎 = 端侧视觉幻觉**：probe 截到的是一张**终端截图**，端侧 35B 却报告
  "东方财富网 + 上证指数 3987.22 + 寒武纪+10.00%…"整页精确到小数的**虚构行情**——
  收到了图但完全没看懂，改用训练先验脑补。这与 doc19/doc24 的"无内容脑补"同根，
  是端侧模型的系统性视觉短板，需单独评估（含云端 flash 对照），不属本 benchmark 范畴。

故 screen-capture 的 case 与 fixtures 暂留在分支/本地，待视觉能力结论清晰后再决定纳入方式。
</content>
</invoke>
