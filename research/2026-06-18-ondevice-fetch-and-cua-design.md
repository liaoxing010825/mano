# 端侧「取数 / 操作」能力体系设计：data-fetch skill + 端侧 cua

> 2026-06-18 · 设计 note（动代码前对齐架构，**尚未实现**）。
> 缘起：端侧 Agent 缺的不是某个 API，而是「一双手」——操作只有 GUI、没有 API 的东西，
> 并把结果取回。web-search 只是这个大缺口的一个特例。

## 0. 决策已定（与用户对齐）

| 决策点 | 选定 |
|--------|------|
| mano-parking 怎么接 | **只抽取数核心**（URL pattern + processor + Playwright 抽数），不要 Flask/scheduler/supabase/在线脚本生成 |
| 取数脚本怎么来 | **预生成、端侧只执行**（白名单 URL → 现成 processor；新平台离线补脚本，不在线生成） |
| 取数 skill 默认 | **默认停用**（联网访问外部站，query/访问目标出设备；用户主动开 = 知情同意） |
| cua | **大改为纯端侧**，且「之后的模型也在端侧跑」 |

## 1. 核心洞察：取数的三层阶梯（成本/鲁棒性）

用户提的「脚本 / text / 多模态」三种取数方式，本质是一个**从确定到通用的降级阶梯**，
而三层我们都已有现成项目：

| 层 | 方式 | 鲁棒性 | 成本 | 现成项目 | 现状 |
|----|------|--------|------|----------|------|
| ① | **脚本（白名单 URL）** | 最高（确定性） | 最低 | **mano-parking** | 成熟：91 processor / 20+ 平台 |
| ② | **text（网页正文）** | 中 | 低 | parking 的 `html_cleaner.py` / shell+curl | 部分有 |
| ③ | **多模态（截图→看）** | 最低（但最通用） | 高（视觉 token） | screen-capture + view_image + **mano-cua** | 有，cua 待改纯端侧 |

**策略：自上而下降级。** 能用脚本就别抓正文，能抓正文就别截图。截图是兜底——
只有当目标既无注册脚本、正文又抽不出（canvas/图片/强 JS）时才用。
这避免「一上来就截图烧视觉 token」。

## 2. mano-parking 取数核心剖析（移植依据）

读过源码后，取数被干净地拆成可移植的两半：

**A. 取 HTML（联网、重）** — `util/browser_utils.py`
- Playwright，**优先 `connect_over_cdp` 连已打开的浏览器**（而非新启浏览器）。
- 这点对端侧+隐私极重要：**复用用户自己的浏览器（登录态/cookie/IP）**，
  不引入新身份、不经我们服务器——与「本地浏览器搜索」隐私结论一致。
- `open_page(url) → get_html_content() → page.content()`。
- `apply_preprocessing()` 支持滚动/点击展开（`pre_processor/`：scroll/click/collect），
  已是 GUI 操作雏形。

**B. 从 HTML 抽数（离线、纯函数）** — `processor/<平台>/<action>/<action>.py`
- 统一契约：**`extract_data(html: str) -> dict`**，纯 BeautifulSoup，**零网络、零浏览器、零外部依赖**。
- 例（`xueqiu/search_stock`）：soup.select 表格 → `{"表头":[...], "数据":[...]}`。
- 91 个这样的脚本即「白名单 URL 的预生成取数脚本」。

**C. URL → processor 匹配** — `manager/regex_manager.py`
- URL → regex pattern → 命中对应 processor。这就是「白名单」机制。

**端侧依赖**：取数核心只需 `playwright + beautifulsoup4`。
（`flask/flask-cors/supabase/openai` 全是服务端/在线生成用，按「只抽核心」全部丢弃。）

## 3. 目标架构：两个 skill + 三层取数

```
mano-alto 取数/操作体系（均为默认停用的 skill，套现有 skill 壳，零改 agent loop）

┌─ skill: data-fetch（取数，①②层）────────────────────────────┐
│  来源：mano-parking 取数核心移植                              │
│  SKILL.md：教模型「给 URL → 匹配白名单 → 抽结构化数据」       │
│  scripts/                                                    │
│    fetch.py          入口：URL → 匹配 pattern → 取 HTML → extract_data │
│    browser.py        Playwright/CDP 取 HTML（优先连用户已开浏览器）   │
│    processors/       91 个 extract_data(html)（预生成，离线纯函数）   │
│    patterns.json     URL regex → processor 映射（白名单）            │
│  取数三选：                                                   │
│    - 命中 processor → 结构化 dict（①最优）                    │
│    - 未命中但能取正文 → html_cleaner 出 text（②）            │
│    - 取不到 → 交给 cua 截图看（③，降级到下一个 skill）       │
└──────────────────────────────────────────────────────────────┘

┌─ skill: cua（端侧 GUI 操作 + 多模态取数，③层）──────────────┐
│  来源：mano-hybrid-cua 大改为纯端侧                           │
│  - 去掉云端 Claude CUA 路径，只保留端上 Mano-P VLA           │
│  - 「之后的模型也在端侧跑」：VLA 模型走端侧 daemon/MLX        │
│  - 独立 torch/MLX venv，subprocess 调用（同 kronos 隔离模式）│
│  SKILL.md：教模型「驱动 GUI 到目标状态 → 截图 view_image 取结果」│
│  能力：open / click / type / scroll（pynput）+ 截图（mss）   │
└──────────────────────────────────────────────────────────────┘

复用：截图那层直接用现有 screen-capture + view_image，不重复造。
```

## 4. 隐私模型（端侧定位的红线）

核心承诺：**数据不出设备**。取数/cua 都涉及联网，必须分清：

| 操作 | 数据流 | 与端侧隐私 |
|------|--------|-----------|
| processor 抽数（离线纯函数） | 全本地 | ✅ 不冲突 |
| Playwright 取 HTML（访问外部站） | 访问目标出设备 | ⚠️ 但用**用户自己的浏览器/登录态/IP**（CDP 复用），不引入新信任方、不经我们服务器——等同用户自己开浏览器访问 |
| cua 操作本地 GUI | 全本地 | ✅ 不冲突（点的是本地界面） |
| cua 操作联网目标 | 该次访问出设备 | ⚠️ 同上，且全程可见（屏幕上看得到） |

**结论**：本地敏感数据（合同/证件）**始终在设备上**；出去的只有「用户主动让它访问的那个目标」，
且和用户自己手动操作浏览器无异。**默认停用 + 知情启用** 把「产品替你外发」降级为「产品帮你操作你自己的浏览器」。

**仍需防范**：agent 自主编排时，可能把本地敏感串（身份证号、并购代号）当查询/输入发出去。
缓解：① 默认停用；② 走 CDP 可见操作；③ 敏感会话（出现过本地证件/合同）时对联网 skill 加提示。

## 5. 实施分期（建议）

**Phase 1 — data-fetch skill（①②层，价值最大、最干净）**
1. 新建 `skills/data-fetch/`，移植 parking 的 `processor/` + `regex_manager` 匹配 + `browser_utils`（CDP 优先）。
2. 砍掉 flask/supabase/openai 依赖，端侧只留 playwright+bs4。
3. processors 预生成入库 + patterns.json 白名单。
4. SKILL.md：URL → 匹配 → 抽数；未命中回退正文；默认停用。
5. 独立验证：给雪球/小红书 URL，端侧 CDP 连本地 Chrome 取数成功。

**Phase 2 — cua skill 纯端侧化**
1. 把 mano-hybrid-cua 的 LocalAgent（Mano-P VLA）路径抽成 skill，去掉云端 Claude CUA。
2. VLA 模型端侧跑（daemon/MLX，独立 venv，subprocess 隔离）。
3. SKILL.md：驱动 GUI → 截图 view_image 取结果（③层兜底）。
4. 权限护栏：默认停用；高危操作（删除/发送/支付）二次确认机制待定。

**Phase 3 — 三层联动**
data-fetch 未命中/取不到 → 自动建议降级到 cua 截图看。让模型按「脚本→正文→截图」阶梯自选。

## 6. 待定 / 风险

- **白名单维护**：91 processor 会随站点改版失效（HTML 结构变）。需要「失效检测 + 离线补脚本」流程
  （parking 原有在线生成能力被砍，补脚本怎么做？离线用云端开发机生成、再下发端侧？）。
- **CDP 前提**：取数复用用户浏览器需要浏览器以 debug 端口启动（9222）。端侧怎么优雅拉起/连接？
- **cua 可靠性**：VLA 点错位置是常态（parking/cua 的 benchmark 都在测准确率）。三层降级正是为此——能不用手就不用手。
- **权限**：cua 是最高权限能力（能做用户能做的一切，比 shell 危险）。误操作护栏必须想清楚。
- **与现有 screen-capture 的边界**：③层截图直接复用 screen-capture，避免重复；cua 只负责「操作」，看交给 view_image。

## 相关项目

- `/Users/mlamp/Documents/mano-parking` — 取数框架（取数核心来源；processor/ + browser_utils.py + regex_manager.py）
- `/Users/mlamp/Projects/mano-hybrid-cua` — 端侧 GUI 自动化 CLI（cua 来源；`mano-afk run`，LocalAgent=Mano-P VLA）
- `skills/screen-capture/` + `view_image` tool — ③层截图取数现成积木
