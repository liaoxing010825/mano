---
name: wind
description: Fetch financial data via the WindPy API (market quotes, fundamentals, research reports, consensus estimates). Runnable directly via the skill tool.
when-to-use: You need to download financial data from Wind, or want to know which WindPy API and fields to use for a given data type.
executable: fetch.py
actions: resolve, market_data, intraday, realtime, index, moneyflow, fundamentals, financials, dividends, valuation, research_reports, consensus
---

# WindPy 数据获取技能

本技能用于获取各类金融数据，**可直接执行取数**（无需手写 shell 命令）。

## 代码安全：必须传「规范全称 + 代码」配对，验证通过才取数（重要）

取数类 action 不接受裸代码，而是要求 `inputs` —— 一组 `{name, code}` 配对。
技能内部会拿每对去 `data/wind/securities.csv`（证券主表，列 `code,name,industry`）做
**严格校验**，只有 **name 是规范全称、且 code 与表中完全一致** 才会取数。

这样设计是因为：模型对冷门股的代码常记错（甚至记成另一只真实存在的票，导致静默取错数据）。
强制 name+code 双确认、由主表背书，可保证取到的数据**绝对正确**。

**校验规则与失败处理**：
- ✅ 全称 + 正确码 → 取数。例：`{"name":"贵州茅台","code":"600519.SH"}`
- ❌ 全称 + 错码 → 拒绝，并回显正确码：`Correct: name='洋河股份', code=002304.SZ`
- ❌ 简称（如"茅台"）→ 拒绝（必须全称），并建议规范名：`Did you mean name='贵州茅台', code=600519.SH?`
- ❌ 简称命中多条（如"指数"）→ 拒绝，列出候选让你选其一
- ❌ 表中无此名 → 拒绝，提示 `grep wind/securities.csv` 自查

**被拒后怎么办**：拒绝信息里通常已给出规范全称 + 正确码，**直接照它重发一次**即可。
**不确定代码时的最优解：先用 `resolve` 查**（见下），拿到规范全称+码再取数，别猜。

## resolve：不确定代码时先查（推荐）

不确定某只票的代码、或只知道简称时，先用 `resolve` 查询，返回所有候选「规范全称 / 代码」：

```
skill(name="wind", action="resolve", query="茅台")     # 简称 → 贵州茅台 / 600519.SH
skill(name="wind", action="resolve", query="酒")       # 模糊 → 列出所有含"酒"的票
skill(name="wind", action="resolve", query="603168")   # 代码反查 → 莎普爱思 / 603168.SH
```

`resolve` 是纯查询、无副作用。拿到确切的「规范全称 + 代码」后，再用它作为 `inputs` 取数。
查无匹配会提示——此时与用户澄清股票名称。

## 如何取数（直接调用 skill 工具执行）

传 `action` + `inputs`（`{name, code}` 配对），**一步拿到数据文件路径**：

```
skill(name="wind", action="market_data",
      inputs=[{"name":"贵州茅台","code":"600519.SH"},{"name":"五粮液","code":"000858.SZ"}])
skill(name="wind", action="valuation", inputs=[{"name":"洋河股份","code":"002304.SZ"}])
skill(name="wind", action="realtime")          # realtime / fundamentals 无需 inputs
```

返回每个文件的相对路径（相对 `data/`，即 shell 的工作目录）+ 大小提示，例如
`OK 600519.SH daily market data ready: wind/market/600519_SH_daily.csv (121 lines / 9846 bytes)`。
**不返回数据内容**，随后用 `shell`（grep/head/cat）按需读取这些文件。

底层是本技能目录下的 `fetch.py`（结构化 subprocess 调用，不经 shell 拼接）。
（Phase 2 真实环境用 `w.wset("sectorconstituent", field=wind_code,sec_name)` 拉全市场代码表。）

### Action 速查表（11 个）

| action | 数据内容 | 需要 inputs | 落盘位置 | 背后 API |
|--------|---------|:---:|---------|---------|
| `market_data` | 日频行情 OHLCV + 估值 | ✓ | `wind/market/{code}_daily.csv` | w.wsd |
| `intraday` | 当日 5 分钟 K 线 | ✓ | `wind/intraday/{code}_5min.csv` | w.wsi |
| `realtime` | 实时盘口快照（全部票） | — | `wind/realtime/snapshot.json` | w.wsq |
| `index` | 指数日行情（中证白酒/上证等） | ✓ | `wind/index/{code}_daily.csv` | w.wsd |
| `moneyflow` | 主力/北向资金净流入 | ✓ | `wind/moneyflow/{code}.json` | w.wsd (mfd_) |
| `fundamentals` | 基本面快照（ROE/毛利/负债…） | — | `wind/fundamentals.json` | w.wss |
| `financials` | 分季度营收/净利/毛利率趋势 | ✓ | `wind/financials/{code}_quarterly.csv` | w.wsd/wss |
| `dividends` | 历年分红送配 | ✓ | `wind/dividends/{code}.json` | w.wsd |
| `valuation` | PE/PB 现值 + 近 5 年分位 | ✓ | `wind/valuation/{code}.json` | w.wss |
| `research_reports` | 卖方研报摘要 | 可选(过滤) | `wind/reports/{code}_{机构}_{日期}.txt` | 专题库 |
| `consensus` | 一致预期（评级/目标价/EPS 修正） | ✓ | `wind/consensus/{code}.json` | w.wss (west_) |

常用代码：`600519.SH 贵州茅台`、`000858.SZ 五粮液`、`002304.SZ 洋河股份`；
指数 `399997.SZ 中证白酒`、`000001.SH 上证指数`。

> **当前阶段**：Phase 1 用 mock 数据（脚本校验并返回已落盘文件路径）。
> Phase 2 接入真实 Wind 终端时只需补全 `fetch.py` 的 real 分支（见文末 WindPy API 参考）。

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

## 5. 实时盘口 — `w.wsq`

> 落盘文件：`data/wind/realtime/snapshot.json`（单文件，含全部标的）

```python
w.wsq('600519.SH,000858.SZ,002304.SZ',
      'rt_last,rt_pre_close,rt_chg,rt_pct_chg,rt_open,rt_high,rt_low,'
      'rt_vol,rt_amt,rt_bid1,rt_ask1')   # 订阅式，回调或 w.wsq(...) 取一次
```

字段：`rt_last` 最新价、`rt_pct_chg` 涨跌幅、`rt_vol_手` 成交量、`rt_amt_万元`
成交额、`rt_bid1/rt_ask1` 买一卖一。JSON 顶层有 `snapshot_time`。

## 6. 指数行情 — `w.wsd`（指数代码）

> 落盘文件：`data/wind/index/{code}_daily.csv`

```python
w.wsd('399997.SZ', 'open,high,low,close,pct_chg,amt', '2026-05-01', '2026-05-30', usedf=True)
```

常用指数：`399997.SZ 中证白酒`、`000001.SH 上证指数`。字段同日频行情。

## 7. 资金流向 — `w.wsd`（mfd_ 系列）

> 落盘文件：`data/wind/moneyflow/{code}.json`

```python
w.wsd('600519.SH', 'mfd_inflow_m,mfd_netbuyamt,...', '2026-05-19', '2026-05-30', usedf=True)
```

JSON 每日含：`main_net_inflow` 主力净流入、`north_net_inflow` 北向资金净流入、
`large_order_net` 大单净额（单位万元）。正值流入、负值流出，看资金态度。

## 8. 分季财务 — `w.wsd` / `w.wss`（报告期序列）

> 落盘文件：`data/wind/financials/{code}_quarterly.csv`

```python
w.wsd('600519.SH', 'wgsd_sales_oper,wgsd_net_inc,grossprofitmargin',
      '2024-03-31', '2025-12-31', 'Period=Q', usedf=True)
```

CSV 列：`quarter, revenue_亿, net_profit_亿, gross_margin, yoy_revenue_%`，
近 8 个季度。看营收/利润的同比趋势与毛利率稳定性。

## 9. 分红送配 — `w.wsd`（分红字段）

> 落盘文件：`data/wind/dividends/{code}.json`

```python
w.wsd('600519.SH', 'div_cashbeforetax,div_payoutratio,div_exdate,dividendyield2',
      '2022-01-01', '2025-12-31', 'Period=Y', usedf=True)
```

JSON `history` 每年含：`scheme` 分红方案、`dps` 每股股利、`payout_ratio` 分红率、
`ex_date` 除权日、`div_yield` 股息率。看分红慷慨度与连续性。

## 10. 估值分位 — `w.wss`

> 落盘文件：`data/wind/valuation/{code}.json`

```python
w.wss('600519.SH', 'pe_ttm,pb_lf,ps_ttm,dividendyield2,val_pe_pct_5y,val_pb_pct_5y')
```

字段：`pe_ttm/pb` 现值、`pe_pctl_5y/pb_pctl_5y` 近 5 年历史分位（%，越低越便宜）、
`pe_5y_low/high` 区间、`ps_ttm` 市销率、`dv_ratio` 股息率。判断当前贵不贵。

## 11. 研报摘要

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
按需取数：行情/分钟/资金看交易，基本面/财务/估值/分红看公司质地，研报/一致预期看市场预期。
取数统一用本技能（见顶部「如何取数」+ Action 速查表），随后用 `shell` 按需 grep/head 读取——
符合本项目「文件驱动」原则：数据落盘，模型按需读取片段。
