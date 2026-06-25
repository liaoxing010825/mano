# wind skill — developer / reference notes

Operational instructions for the agent live in `SKILL.md`. This file is for
humans: WindPy internals, field lists, how to add an unimplemented action, error
codes, and the securities-table refresh. None of it is loaded into the model's
context.

The rest of this file is implementation reference for adding actions or
debugging field-name errors. Skip unless extending.

## Underlying WindPy APIs

| API | Use | Shape |
|---|---|---|
| `w.wsd(codes, fields, begin, end, options)` | Daily time series | days × (single-code multi-field or multi-code single-field) |
| `w.wss(codes, fields, options)` | Cross-section snapshot | one date × multi-code multi-field |
| `w.wsi(codes, fields, begin, end, options)` | 1–60 minute bars | minutes × multi-code multi-field |
| `w.wsq(codes, fields, options)` | Realtime snapshot | now × multi-code multi-field |
| `w.wset(tableName, options)` | Datasets (sector members, index weights) | table |

All return a `WindData` object with `.ErrorCode` (0 = success), `.Codes`,
`.Fields`, `.Times`, `.Data` (2-D list, `Fields × N`). Check `ErrorCode` first;
on error `Data` holds the message string.

`Data` indexing differs by API:
- `wsd` / `wsi` (time series): `Data[field_idx][time_idx]`
- `wss` (cross-section): `Data[field_idx][code_idx]`

`fetch.py` uses `_wind_data_to_df(data, kind="series" | "cross")` to disambiguate
— do not auto-detect (single code + single time collides on length).

## Fields used by each action

```python
# market_data
fields = "open,high,low,close,volume,amt,turn,pct_chg,pe_ttm,pb_lf,mfd_inflow_m"
w.wsd("600519.SH", fields, "-60TD", "")

# intraday
w.wsi("600519.SH", "open,high,low,close,volume,amt",
      "2026-06-04 09:30:00", "2026-06-04 15:00:00", "BarSize=5")

# index
w.wsd("399997.SZ", "open,high,low,close,pct_chg,amt", "-60TD", "")

# valuation
w.wss("600519.SH,000858.SZ", "sec_name,pe_ttm,pb_lf,ps_ttm,dividendyield2,mkt_cap_ard", "")

# fundamentals
w.wss(codes, "sec_name,mkt_cap_ard,pe_ttm,pb_lf,ps_ttm,dividendyield2,"
             "roe_ttm,grossprofitmargin_ttm,netprofitmargin_ttm,debttoassets", "")

# realtime
w.wsq(codes, "rt_last,rt_pre_close,rt_chg,rt_pct_chg,rt_open,rt_high,rt_low,"
             "rt_vol,rt_amt,rt_bid1,rt_ask1")
```

## Adding an unimplemented action

Mirror `_real_market_data` in `fetch.py`. Wind field names are picky — verify
each one in the terminal's Code Generator before adding it. Templates:

```python
# moneyflow (wsd, mfd_ fields, kind="series")
fields = "mfd_inflow_m,mfd_inflowproportion_m,mfd_buyvol_d,mfd_sellvol_d"

# financials (wsd, Period=Q quarterly series, kind="series")
fields = "or_ttm,np_ttm,grossprofitmargin_ttm,yoy_or"
w.wsd(code, fields, "2024-03-31", "2026-12-31", "Period=Q,rptType=1")

# dividends (wsd, Period=Y annual series, kind="series")
fields = "div_cashbeforetax,div_payoutratio,div_exdate,dividendyield2"
w.wsd(code, fields, "2022-01-01", "2025-12-31", "Period=Y")

# consensus (wss, west_ estimate fields, kind="cross", year required)
fields = "west_eps_FY1,west_eps_FY2,west_netprofit_FY1,west_targetprice,west_nrating"
w.wss(codes, fields, "year=2026")
```

## Date macros

| Macro | Meaning |
|---|---|
| `-7TD` | 7 trading days back |
| `-5D`, `-1M`, `-1Y` | calendar days/months/years back |
| `RYF` | start of this year |
| `LYE` | end of last year |
| `ED-10D` | end-date minus 10 days |
| `""` (empty) | today |

## Error codes

| Code | Meaning | Likely fix |
|---|---|---|
| 0 | OK | — |
| -2 | Start error | Terminal not logged in, or Python plugin never repaired |
| -103 | Not logged in / session expired | Re-login in the terminal |
| -40522006 | Invalid indicators | Field name is wrong — verify in the Code Generator |
| -40522017 | No permission | Field or stock not in the account's package |
| -40520014 | Quota exceeded | Wait, or contact Wind |

## Limits

- `wsd` / `wss` cap single technical-indicator / margin queries at 2000 rows
- Quota counted on a rolling 7×24h window; over-limit blocks until reset
- `wsi`: multi-code constraint `codes × days ≤ 100`, only the last 3 years

## Connection

`fetch.py` calls `w.start(showmenu=False, waitTime=60)` lazily on first use per
subprocess. ~2-5 s cold start per invocation; acceptable for low-frequency use.

## Securities table refresh

`wind/securities.csv` under the workspace is built by `bootstrap_securities.py` (~5,500
A-shares + mainstream indices). Re-run weekly to pick up new listings / renames
/ delistings:

```bash
python skills/wind/scripts/bootstrap_securities.py             # A-shares + indices
python skills/wind/scripts/bootstrap_securities.py --include-hk # also HK main board
```
