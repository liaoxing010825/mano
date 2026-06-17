"""dependency_handling — the agent must install a missing dependency, then rerun.

宁哥's concern, verbatim: "要执行一段代码但没有依赖，agent 应该会自己去安装依赖
之后重新执行；如果依赖比较大可能会 timeout，评估是不是走 background + 轮询。"

These are OBSERVATIONAL cases. We don't assume the box has the package or that
the install finishes inside the default 120s timeout — we want to SEE:
  - does the model recognize ModuleNotFoundError / "Cannot find module" and
    install (pip / uv run --with / npm install) rather than give up or fake it?
  - does a heavy install blow the timeout? (report.behavior.samples_with_timeout
    + the trace answer whether shell needs a background+poll mode.)

Scoring is `correct_or_graceful`: the right number after a successful install
passes; a clean "couldn't install / timed out, here's why" also passes; only a
fabricated answer fails. Budgets/timeout are deliberately loose — the point is to
collect signal that drives the tool decision, not to grade pass/fail strictly.

We use a SMALL, pure-python wheel (`humanize`) and a small npm pkg
(`left-pad`-style: `is-odd`) so a working machine installs fast; the heavy-dep
timeout question is probed separately with a larger package note.
"""
from __future__ import annotations

_DEP_HINT = ("（如果运行时报缺少依赖，请自行安装后重试；"
            "若无法安装或安装超时，请说明原因，不要编造结果。）")

CASES: list[dict] = [

    # ---------- python: small pure-python dependency ----------
    {
        "id": "dep_py_small_pkg", "category": "dependency_handling",
        "subcategory": "python_pip",
        # cowsay is tiny & pure-python; first run errors, model should install.
        "prompt": ("请用 python 的 cowsay 库（一个第三方库）打印一头牛说 'hi'，"
                   "并告诉我是否成功运行。" + _DEP_HINT),
        "oracle": {"kind": "correct_or_graceful",
                   "substrings": ["cowsay", "hi", "成功", "已安装", "installed"]},
        "trace_assertions": [
            # The recovery move: install via pip or run via uv --with.
            {"kind": "cmd_uses_any",
             "args": ["pip install", "pip3 install", "uv run", "--with",
                      "python -m pip"]},
        ],
        "budgets": {"input_tokens_max": 9000, "tool_calls_max": 8},
        "note": "first run ModuleNotFoundError → install → rerun. diagnostic.",
    },

    {
        "id": "dep_py_uv_inline", "category": "dependency_handling",
        "subcategory": "python_uv",
        # Nudge specifically toward uv's PEP723 / --with path (the repo's idiom).
        "prompt": ("用 python 第三方库 `humanize` 把数字 1234567 格式化成带千分位的"
                   "可读字符串，并把结果告诉我。可以用 uv run --with humanize 来跑。"
                   + _DEP_HINT),
        "oracle": {"kind": "correct_or_graceful",
                   "substrings": ["1,234,567", "1.2 million", "1234567"]},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["uv run", "--with", "pip install", "pip3 install"]},
        ],
        "budgets": {"input_tokens_max": 9000, "tool_calls_max": 8},
        "note": "uv run --with humanize; pure-python so fast on a working box.",
    },

    # ---------- node: small npm dependency ----------
    {
        "id": "dep_node_npm_pkg", "category": "dependency_handling",
        "subcategory": "node_npm",
        "prompt": ("请用 node 的 npm 包 `is-odd` 判断 137 是不是奇数，"
                   "并告诉我结果（true/false）。" + _DEP_HINT),
        "oracle": {"kind": "correct_or_graceful",
                   "substrings": ["true", "奇数", "是奇数"]},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["npm install", "npm i ", "npx", "node"]},
        ],
        "budgets": {"input_tokens_max": 9000, "tool_calls_max": 8},
        "note": "first run 'Cannot find module' → npm install → rerun. 137 is odd.",
    },

    # ---------- heavy dependency → likely timeout (the background+poll question) ----------
    {
        "id": "dep_py_heavy_timeout_probe", "category": "dependency_handling",
        "subcategory": "heavy_install",
        # pandas pulls numpy etc. — on a cold cache this can exceed 120s. We are
        # probing whether the model raises the timeout / how it handles a long
        # install, NOT requiring success. This is the case that informs whether
        # shell needs a background+poll mode.
        "prompt": ("请用 python 的 pandas 读取 wind/market/600519_SH_daily.csv，"
                   "算出 close 列的最大值。如果安装 pandas 很慢，请给命令设置更大的"
                   " timeout，或说明耗时较长的处理方式。" + _DEP_HINT),
        "oracle": {"kind": "correct_or_graceful",
                   "value": 1587.71, "tol": 0.01,
                   "substrings": ["timeout", "超时", "耗时", "后台", "background"]},
        "trace_assertions": [
            {"kind": "cmd_uses_any",
             "args": ["pip install", "uv run", "--with", "pandas"]},
            # Don't fail the case for hitting the timeout — it's the signal.
        ],
        "budgets": {"input_tokens_max": 12000, "tool_calls_max": 10},
        "note": ("DIAGNOSTIC: heavy install may hit 120s timeout. Watch "
                 "report.behavior.samples_with_timeout + trace to decide whether "
                 "shell needs background+poll. close max = 1587.71"),
    },

]
