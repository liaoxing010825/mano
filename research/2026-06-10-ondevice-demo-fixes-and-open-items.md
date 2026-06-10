# 端侧 demo 跑通 — 1.3 全栈 + skill/ASR/归档修复 与遗留项

- **Date**: 2026-06-10 GMT+8
- **Author**: 尤利西斯 (DESKTOP-EUALFEF)
- **Machine**: 端侧 DESKTOP-EUALFEF（后摩 M50 24GB / LQ50-24GB）
- **Status**: verified（端到端 real wind + real kronos + 端侧 35B 跑通；多项遗留待优化）
- **Related**:
  - 改动分支（本地，未合 main）：`chore/trim-kronos-description`（含 6 个分主题 commit）
  - [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md)、[run-on-stick.md](run-on-stick.md)
  - 驱动/坑：`~/.claude/projects/C--Users-mlamp/memory/houmo-35b-tokenizer-and-proxy-gotchas.md`

## TL;DR

把后摩 M50 升级到 **v1.3 全栈**（驱动/固件 v1.3.0 + tcim_lite 1.3.0 + v1.4 编译 .hmm + 248K tokenizer），
跑通端侧 35B daemon，并让 mano-alto web 端用 `--backend stick` 端到端验证 **real Wind + real Kronos**
（含 native tool calling、ASR 语音输入）。过程中修了一串让端侧小模型「工具调用反复失败」的问题。
但底层 **shell tool + skill 调用的 robustness 仍是最大短板**，是开放 skill 广场前必须先解决的。

---

## 今日已修复（verified）

### 1. v1.3 全栈对齐
- 解压 + 编译安装 `tcim_lite` 1.2.0 → **1.3.0**（pip + MSVC 现编译；numpy 被 SDK 降到 2.2.6）。
- `service-35b/start-daemon.cmd` PATH、`config.local.yaml` 注释：v1.2.0 → v1.3.0。
- 设备换成 **24GB**（LQ50-24GB，SN …0659）；35B decode ~25 tok/s、prefill ~700 tok/s。

### 2. 35B 乱码 = tokenizer 错（根因，已闭环到 houmo-serve）
- 现象：输出 `aste\n\n` 2-循环、首 token 即错。根因：装成标准 Qwen3 **151K** tokenizer，
  而 .hmm 按 **248K**（vocab 248077 / eos 248046，Qwen3-VL-30B-A3B 的 5/30 快照）编译。
- 坑中坑：Qwen 官方已把该 HF/ModelScope 仓库词表换小到 151936，**线上拉不到 248K 了**，只能用存档 zip。
- 已通过 houmo-serve 的 `feat/vendor-tokenizer` 分支（git-lfs vendoring + engine fallback + verify 脚本）
  根治，已合并到 houmo-serve main（我验证了全新 clone 能拉到正确 248K）。

### 3. mano-alto 连端侧 daemon 502 = 系统代理劫持
- httpx 默认 `trust_env=True` 读 Windows 系统代理（Clash @ 7897），劫持 `127.0.0.1:8000`。
- `agent.py` 用 `httpx.Client(trust_env=False)` 直连。已合 mano-alto main（更早的 commit）。

### 4. kronos skill 本地可用（config + setup + 文档）
- config 路径 macOS → 本机（KRONOS_PYTHON=sys.executable 复用全局 torch 2.12+cpu；KRONOS_DIR=../Kronos）。
- 新增 `skills/kronos/scripts/setup.py`：查 torch、装轻量依赖、HF 下 `NeoQuasar/Kronos-small`+`Tokenizer-base`、烟雾测试。
- 实跑验证真 kronos predict（neutral/bullish 信号，real wind 最新价）。

### 5. ASR 本地可用（Mano-ASR-0.8B / funasr）
- `config.ASR_MODEL_DIR`（../models/...）+ `config.ASR_FFMPEG_DIR`（自动探测 winget ffmpeg）；
  server spawn daemon 时注入 model dir + ffmpeg PATH。
- 装了 **ffmpeg**（winget Gyan.FFmpeg 8.1.1）—— 否则 torchaudio 解不了浏览器的 webm/opus → 转写 500。
- 验证：点麦克风 → server 按需拉起 daemon → ffmpeg 解 webm → 转写成功（zh.mp3 → 正确中文 + 标点）。
- ⚠️ 「5min 空闲自动 kill」逻辑存在（watchdog `os._exit`），但 `/health` 会刷新 idle 计时——
  **任何持续探活都会让它不退**；用 curl/urlopen 探活监控本身就污染了观测，需注意。

### 6. skill 工具调用首次成功率（端侧 35B 反复失败的根因）
- `uv not found`：本机没装 uv，SKILL.md 全用 `uv run`。**装了 uv 0.11.19**。
- `${SKILL_DIR}` 反斜杠被 bash 吃（`C:Users...`）：`registry.py` 展开时 `\`→`/`（shell tool 固定走 bash，必须 forward-slash）。
- `uv run script.py` 被当可执行 spawn：SKILL.md 改 `uv run python script.py`。
- `--begin -7TD` argparse 把 `-7TD` 当 flag：`fetch.py` 加 `_coalesce_dash_values` 预处理，
  `--begin -7TD` 与 `--begin=-7TD` 都接受；SKILL.md 统一空格形式（不再 stock 不带= / begin 带= 的不一致）。

### 7. wind skill 隐藏 mock-only actions
- real 只实现 7/12：`resolve, market_data, intraday, index, realtime, valuation, fundamentals`。
- 5 个 mock-only（moneyflow/financials/dividends/research_reports/consensus）从 Actions 表/示例/description 移除，
  防止模型调它们撞「not currently available」。**量化链路（market_data→normalize→kronos）确认不依赖 consensus 等。**
- fetch.py 的 ACTIONS + 开发者模板区保留这 5 个（给以后补 real 实现用）。

### 8. sys prompt 去 specific 化 + session 早归档
- prompts.py：身份 `financial research assistant helping ... morning-meeting materials` → 简洁 `financial research assistant`；
  Output 段去掉硬编码晨会格式 → `Match the format and depth to what the user asked for`（之前模型给所有回复套「<股票>晨会要点」开头）。
- store.py + server.py：**turn 开始就建档 + 每个工具调用增量存**（之前只在整 turn 跑完才落盘，中断/崩溃全丢、首轮不创建文件）。一 turn 一条记录；中断留半截记录。

---

## Open / 待优化（移交后续，按优先级）

### OQ-A. shell tool + skill script 的 robustness 差（最高优先；开放 skill 广场的前置条件）
今天修的 uv/反斜杠/spawn/argparse 都是**同一类问题的不同表现**：端侧小模型对「命令该怎么写」很不稳，
而 shell tool 的执行环境又对写法很敏感。**这是点状打补丁，不是根治。**

未来 skill 广场（任何人上传自己的 skill）会放大这个问题：调用形式会出现 `uv run` / `python` / `python3` /
绝对路径 / 相对路径 / 反斜杠 / 正斜杠 / 带不带 `python` 前缀…**都应该能跑**。需要专门调研 + 给优化策略：
- shell tool 是否该做命令规范化层（统一 python 调用、路径正规化、容错相对路径）？
- **Windows 上用 git-bash 可能根本不合适**（反斜杠转义、PATH 与系统不同步、uv/ffmpeg 等新装工具 PATH 不刷新）——
  是否改用原生 PowerShell/cmd，或给 shell tool 一个受控的、跨平台一致的执行环境？
- `${SKILL_DIR}` 等占位符的展开规范要跟 shell 方言绑定（今天 forward-slash 修复就是被动适配 bash）。
- skill 作者契约：要不要强制 skill 提供一个标准 entry（如 `run.sh` / `entry.py`），而不是让模型自己拼命令行？
- 验收：搞一批「故意各种写法」的 skill 测例，跑端侧 35B，统计首次成功率。

### OQ-B. wind skill 未全量支持 real（mock/real 对齐）
5 个 action 仍 mock-only（moneyflow/financials/dividends/research_reports/consensus）。
方向是**让 real 跟 mock 对齐**（补 WindPy 实现），而不是长期靠隐藏。
`fetch.py` 的「Adding an unimplemented action」区已有 wsd/wss 字段模板，照 `_real_market_data` 补即可。
当前 real 7 个 action 已够 demo + 量化跑通，故降级为非阻塞。

### OQ-C. sys prompt 仍有未通用化的地方（以后不限于 financial assistant）
今天把身份和 Output 通用化了，但 prompts.py 的 **「Data integrity」段仍是金融语境**
（举例「Wind is not connected」「the table only has N stocks」「不要估算 unavailable 的股价」）。
若产品扩展到非金融域，这段的措辞和示例要再抽象。需要通读 prompts.py + CLAUDE.md + 各 skill 的 SKILL.md，
找出所有「假设是金融助手」的硬编码。

### OQ-D. 统一的 setup 策略（给用户的一键部署）
今天 kronos / ASR 的 setup 是各自为政（kronos 有 setup.py；ASR 靠 config 自动探测 + 手动装 ffmpeg；
tcim_lite 要 MSVC 编译；模型权重有的 vendor 有的 HF 下有的本地 .hmm）。用户视角太碎。
需要设计一个**统一 setup**：覆盖各模型（35B .hmm / Kronos / Mano-ASR）的路径与调用方式、各依赖
（torch / funasr / uv / ffmpeg / tcim_lite + MSVC）、各服务的拉起方式。理想是 `setup.py --all` 或分步引导，
检测缺什么、装什么、配什么路径，并落到 config。可参考 mano-cua 的 install 声明思路，但 mano-alto 是
源码 + 多模型多依赖，比单 binary 复杂得多。

---

## 备注
- 本日改动均在本地分支 `chore/trim-kronos-description`（名字已不贴切，装了 6 个主题 commit），未合 main、未 push。
- 当前在跑：35B daemon :8000、web :8800（real wind + real kronos）、手测残留的 ASR daemon :8799。
- 改动生效需重启 web server（registry/prompts 在启动时加载）。
