---
name: excel-xlsx
tag: 报告
description: Read, create, and convert Microsoft Excel .xlsx files and CSV (sheets, rows, cells). Use when the task involves a spreadsheet — reading an .xlsx, building one from data, or moving between .xlsx and CSV. Runs locally via openpyxl, no Excel install needed.
---

# Excel / .xlsx

Work with `.xlsx` files via the bundled `excel_xlsx.py` (openpyxl under the hood).
Run it with the `shell` tool. `uv run` provisions openpyxl automatically on first
use, so no manual install.

## Commands

Read a workbook (each sheet printed as a pipe-table):
```bash
uv run --script ${SKILL_DIR}/scripts/excel_xlsx.py read --path book.xlsx
# one sheet, cap rows, show cached formula values instead of formulas:
uv run --script ${SKILL_DIR}/scripts/excel_xlsx.py read --path book.xlsx --sheet 数据 --max-rows 50 --values
```

Create an `.xlsx` from CSV (first row = header; clean numbers become numbers,
leading-zero IDs stay text):
```bash
uv run --script ${SKILL_DIR}/scripts/excel_xlsx.py create --out report.xlsx --csv data.csv
# or pipe CSV via stdin:
printf "名称,数量\n茅台,10\n五粮液,8\n" | uv run --script ${SKILL_DIR}/scripts/excel_xlsx.py create --out report.xlsx --csv -
```

Export a sheet to CSV (e.g. before analysis, or to hand to pandas):
```bash
uv run --script ${SKILL_DIR}/scripts/excel_xlsx.py tocsv --path book.xlsx --sheet Sheet1 --out data.csv
# to stdout:
uv run --script ${SKILL_DIR}/scripts/excel_xlsx.py tocsv --path book.xlsx --out -
```

## What to keep in mind

- **Target file not found → say so, don't substitute.** If the `--path` you were
  given does not exist, report that plainly and run `ls` to show what the directory
  actually contains, so the user can confirm the right file. NEVER read a
  neighboring or similarly-named `.xlsx` in its place, and never report another
  file's values as if they were the requested file's.
- **For data analysis (sum/filter/pivot), export to CSV then compute** (e.g. with
  a `python3 -c` pandas one-liner) — don't try to do analysis through this tool.
- **openpyxl reads/writes formulas but does not calculate them.** `read --values`
  shows the *cached* result Excel last saved; a freshly written formula has no
  cached value until opened in Excel.
- **Leading-zero IDs / long numbers**: `create` keeps leading-zero digit strings
  as text so zips/IDs aren't mangled; plain numbers are written as numbers.
- **Paths**: your shell cwd is your workspace — use a relative path for files you
  create (e.g. `output/x.xlsx`), or an absolute path to read the user's file anywhere.
