---
name: wind
description: How to fetch financial data via the WindPy API (market quotes, fundamentals, research reports, consensus estimates).
when-to-use: You need to download financial data from Wind, or want to know which WindPy API and fields to use for a given data type.
---

# WindPy 数据获取技能

本技能让你获取各类金融数据。它**自带一个取数脚本** `fetch.py`，你读完本说明后，
**用 shell 工具运行该脚本**即可把数据下载到本地文件，再按需读取。

> **当前阶段**：Phase 1 用 mock 数据（脚本会校验并返回已落盘文件的路径）。
> Phase 2 接入真实 Wind 终端时只需把 `fetch.py` 的 real 分支补全（见文末 WindPy API 参考）。

## 如何取数（直接运行这个）

用 shell 运行本技能目录下的 `fetch.py`，传 `--action` 和 `--codes`：

```bash
# 行情数据（日频 OHLCV + 估值）
python3 ${SKILL_DIR}/fetch.py --action market_data --codes 600519.SH 000858.SZ 002304.SZ

# 一致预期（分析师盈利预测汇总、评级、EPS 修正趋势）
python3 ${SKILL_DIR}/fetch.py --action consensus --codes 002304.SZ

# 研报摘要（按股票代码过滤）
python3 ${SKILL_DIR}/fetch.py --action research_reports --codes 600519.SH
```

脚本输出每个文件的相对路径（相对 `data/`，即 shell 的工作目录）+ 大小提示，例如
`OK 600519.SH market data ready: wind/market/600519_SH_daily.csv (121 lines / 9846 bytes)`。
**脚本不返回数据内容**，随后用 shell（grep/head/cat）按需读取这些文件。

**三种 action 对应的落盘位置**：
- `market_data` → `wind/market/{code}_daily.csv`
- `consensus` → `wind/consensus/{code}.json`
- `research_reports` → `wind/reports/{code}_{机构}_{日期}.txt`

---

## WindPy API 参考

以下是 `fetch.py` 背后真实的 WindPy 调用形式，说明每类数据该用哪个 API、
传什么字段、返回什么。Phase 2 补全 `fetch.py` real 分支时照此实现。


## 连接管理

```python
from WindPy import w
w.start()              # 启动并登录，默认命令超时 120s；可 w.start(waitTime=60)
w.isconnected()        # 检查是否登录成功
# w.stop()             # 程序退出时自动调用，通常无需手动
```

## 核心 API 速查

| API | 用途 | 取数维度 |
|-----|------|----------|
| `w.wsd` | 历史**时间序列**（日频行情、估值、财务） | 多日 × (单券多指标 或 多券单指标) |
| `w.wss` | 历史**截面**快照（基本面、一致预期） | 单时点 × 多券多指标 |
| `w.wsi` | **分钟线**（1–60min K线） | 多分钟 × 多券多指标 |
| `w.wsq` | 实时行情 | 实时快照 |
| `w.wset` | 数据集（板块成分、指数权重等） | 表格 |

**返回对象 WindData** 的关键成员：`.ErrorCode`（0 表示成功，非 0 需重试/排查）、
`.Codes`、`.Fields`、`.Times`、`.Data`（二维数组，按 Fields × Times）。

**转 DataFrame（推荐）**：所有取数函数加 `usedf=True`，直接返回 `(ErrorCode, DataFrame)`：

```python
error_code, df = w.wsd("000001.SZ", "open,high,low,close",
                       "2026-05-01", "2026-05-30", "Fill=Previous", usedf=True)
if error_code != 0:
    print("Error:", df.iloc[0, 0])   # 出错时 df 第一格是错误信息
```

> **务必检查 ErrorCode**：每个 API 都返回 ErrorCode，调用后先判断是否为 0。

---

## 1. 日频行情 — `w.wsd`

> 落盘文件：`data/wind/market/{code}_daily.csv`（如 `600519_SH_daily.csv`）

```python
w.wsd('600519.SH,000858.SZ,002304.SZ',
      'open,high,low,close,volume,amt,turn,pct_chg,pe_ttm,pb_lf,mfd_close',
      '2026-05-19', '2026-05-30', usedf=True)
```

**常用字段**：
- `open/high/low/close` 开高低收
- `volume` 成交量（手），`amt` 成交额（元）
- `turn` 换手率(%)，`pct_chg` 涨跌幅(%)
- `pe_ttm` 市盈率TTM，`pb_lf` 市净率(最新)
- `mfd_close` 主力净流入额

注意：取**多只券**时只能选**一个**字段；取**单只券**可选**多个**字段。
CSV 里 `date` 列即时间戳。

## 2. 分钟 K 线 — `w.wsi`

```python
w.wsi('600519.SH', 'open,high,low,close,volume',
      '2026-05-30 09:30:00', '2026-05-30 10:30:00', BarSize=5, usedf=True)
```

- `BarSize` = 分钟周期（1–60）
- 支持近 3 年分钟数据；多券时「券数 × 天数 ≤ 100」

## 3. 基本面快照 — `w.wss`

> 落盘文件：`data/wind/fundamentals.json`

```python
w.wss('600519.SH,000858.SZ,002304.SZ',
      'mkt_cap_ashare,industry_csrc,revenue_ttm,np_belongto_parcomsh_ttm,'
      'grossprofitmargin_ttm,netprofitmargin_ttm,roe_ttm,roa_ttm,'
      'debttoassets,eps_ttm,bps,dividendyield2', usedf=True)
```

**快照含字段**（见 fundamentals.json）：`name, industry_csrc, mkt_cap_亿,
float_cap_亿, revenue_ttm_亿, net_profit_ttm_亿, gross_margin, net_margin,
roe_ttm, roa_ttm, debt_ratio, eps_ttm, bps, div_yield, est_pe_2026E/2027E,
est_net_profit_2026E/2027E_亿`。

`w.wss` 一次只能取一个交易日/报告期的截面，但可多券多指标。

## 4. 一致预期 — `w.wss`（west_ 系列字段）

> 落盘文件：`data/wind/consensus/{code}.json`

```python
w.wss('600519.SH,000858.SZ,002304.SZ',
      'west_eps_FY1,west_eps_FY2,west_netprofit_FY1,west_avgroe_FY1,'
      'west_targetprice,west_nrating,west_instnum',
      'year=2026', usedf=True)
```

**一致预期 JSON 含字段**：`name, analyst_count_30d, rating_distribution
(买入/增持/中性/减持/卖出), consensus_target_price, current_price, upside,
consensus_eps {2026E,2027E,2028E}, consensus_revenue_亿, consensus_net_profit_亿,
eps_revision_30d, eps_revision_90d`。

`eps_revision_*` 反映分析师近 30/90 天上调或下修盈利预测的趋势——是判断
预期变化方向的关键信号。

## 5. 研报摘要

> 落盘文件：`data/wind/reports/{code}_{机构}_{日期}.txt`

研报来自卖方研究专题库（Wind 终端内查询，无单一公开 API），由 `wind` 工具
下载为 TXT 摘要。每篇含字段：`标题, 机构, 分析师, 日期, 评级, 目标价
(及前次目标价), 核心观点, 风险提示`。同一只票不同机构可能给出不同评级与目标价。

---

## 数据量限制

- `wsd/wss` 对技术指标、技术形态、部分两融指标有**单次 2000 条**上限。
- 流量按 7×24 小时滚动计算，超限需等待。

## 实战提示

- 在 Wind / WMQuant 终端的「API 代码生成器」里可自动生成取数代码，不必记全部参数。
- 取完数据后用 `usedf=True` 转 DataFrame，再 `df.to_csv(...)` 落盘，符合本项目
  「文件驱动」原则——数据落盘，模型用 shell 按需读取。

## 本项目的取数惯例（白酒 demo）

三只标的：`600519.SH 贵州茅台`、`000858.SZ 五粮液`、`002304.SZ 洋河股份`。
完整晨会所需四类数据：日频行情(wsd) + 基本面(wss) + 研报(TXT) + 一致预期(wss west_)。
取数用本技能的 `fetch.py`（见顶部「如何取数」），随后用 `shell` 按需 grep/head 读取对应文件——
符合本项目「文件驱动」原则：数据落盘，模型按需读取片段。
