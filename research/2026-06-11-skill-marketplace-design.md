# Skill 广场设计思路 — 内置 + 用户 skill，toggle 即保证可运行

- **Date**: 2026-06-11 GMT+8
- **Author**: Claude (结对 @mlamp)
- **Machine**: DESKTOP-7AEHFER (Windows 11, 后摩 M50)
- **Status**: draft（设计思路，重点项，待实现）
- **Related**:
  - 现有实现：`skills/registry.py`（扫描 / toggle / 渐进披露）、`server.py`（upload/delete/toggle/rescan 端点）、`web-react/src/components/SkillModal.tsx`（卡片网格 UI）
  - 依赖供给哲学：[2026-06-11-unified-setup-design.md](2026-06-11-unified-setup-design.md)（required/optional、provision 不造赝品）
  - shell 鲁棒性 / skill 调用形式：[2026-06-10-shell-tool-investigation.md](2026-06-10-shell-tool-investigation.md)
  - skill-creator（我们自建、可控）：[2026-06-10-skill-creator-research.md](2026-06-10-skill-creator-research.md)

## 目标（一句话）

Skill 广场 = 一个卡片网格，列出**内置 skill**（wind / kronos / …）与**用户自添加 skill**，每张卡可 toggle 启用/停用。
**核心保证：一个 skill 被 toggle 成 enabled，就一定能运行**——toggle 时先验 requirements，不满足则先 install 再验，验过才真正点亮。绝不出现"开着但一调就挂"。

## 现状盘点（已有的骨架，复用而非重造）

`skills/registry.py` 已经实现了广场的一大半：

| 已有能力 | 位置 |
|---|---|
| 内置 + 用户**双源扫描**（用户 skill 在 `~/.mano-alto/skills/`，name 冲突内置胜，防 shadow wind） | `_scan` / `_scan_dir` |
| **toggle 启停 + 持久化**（`~/.mano-alto/skills_enabled.json`，缺省视为 on） | `set_enabled` / `_load_enabled` |
| **渐进披露**（roster 进 system prompt，body 按需注入） | `get_roster` / `get_body` |
| **upload / delete / rescan** 后端端点 + 卡片网格前端 | `server.py` / `SkillModal.tsx` |
| frontmatter 解析（**仅扁平 `key: value`，无嵌套**） | `_parse_frontmatter` |

→ 要加的是 **requirements / install 这一层**，挂到既有的 `set_enabled` toggle 流程上。不是从零搭广场。

---

## 设计：metadata 扩展

skill 的 `SKILL.md` frontmatter 增加两个字段：`requirements`（运行前提）和 `install`（不满足时怎么装）。

### ⚠️ 约束：现有 frontmatter parser 是扁平的，requirements 是结构化的

`_parse_frontmatter` 只认 `key: value` 单行，**不支持嵌套**（注释明说"not needed"）。而一个 skill 可能有多个 requirement、每个有类型 + 参数（查文件？查进程？查 config？）。两条路：

- **(A) 扩展 parser 支持有限嵌套 YAML**（list of dict）——更可读，但要给"dependency-free 手写 parser"加复杂度。
- **(B) 单 key 塞 JSON**：`requirements: [{...}, {...}]` 一行 JSON，parser 不变，读出来 `json.loads`。——零 parser 改动，但 SKILL.md 里那行难读。
- **倾向 (A')**：折中——把 requirements/install 从 SKILL.md 抽到**同目录一个 `skill.json`**（结构化 manifest），SKILL.md frontmatter 只留 name/description/argument-hint（人读的），`skill.json` 放机器读的依赖声明。职责分离，parser 不用动，结构化天然支持。Claude Code 的 skill 也是 SKILL.md + 旁挂元数据的路子。

### requirement 的类型（关键洞察：分两类，处理方式不同）

以当前两个 skill 为例，requirement 本质是**两类**，必须区别对待：

| 类 | 例子 | 特点 | 满足状态可缓存吗 |
|---|---|---|---|
| **一次性 / 安装类**（install-time） | kronos：本地有模型权重 + torch | 装一次就长期满足 | ✅ **能缓存到 config**——正是你说的"先查 config 记录" |
| **运行时 / 外部状态类**（runtime） | wind：Wind 终端在跑 + API 已启用 | 每次可能变（终端可能没开） | ❌ **不能缓存**——必须每次实时探活 |

这个区分是设计的核心。你的方案"先查 config 缓存，不满足走 install 再查"对**安装类完美**；但对 **wind 这种运行时类不成立**——Wind 终端这次开着不代表下次开着，install 也装不出一个"正在运行的终端"。

所以 requirement 声明里要带 `kind`：

```jsonc
// kronos/skill.json — 安装类
{
  "requirements": [
    { "kind": "install", "check": "file_exists", "path": "${KRONOS_MODEL_DIR}/config.json",
      "label": "Kronos 模型权重" },
    { "kind": "install", "check": "python_import", "module": "torch",
      "label": "torch (CPU)" }
  ],
  "install": { "cmd": "python skills/kronos/scripts/setup.py", "est": "~110MB 下载" }
}
```
```jsonc
// wind/skill.json — 运行时类
{
  "requirements": [
    { "kind": "runtime", "check": "process_or_probe",
      "probe": "python skills/wind/scripts/fetch.py resolve --query 测试 --mode real",
      "label": "Wind 终端在运行且 API 已启用" }
  ],
  "install": null   // 装不出"正在运行的终端"——只能引导用户去开
}
```

`check` 是一组**内置探测原语**（runtime 提供，不是让 skill 跑任意代码）：`file_exists` / `python_import` / `command_exists`（`command -v`）/ `process_or_probe`（跑一条只读探活命令看是否成功）/ `config_flag`（查 config 的某个开关）。

---

## toggle 时的 gate 流程（你描述的核心逻辑，落到 set_enabled）

在 `registry.set_enabled(name, True)` 里插一道 `verify_requirements(name)`：

```
用户点 toggle enable(skill)
        │
        ▼
  读 skill.json 的 requirements
        │
   ┌────┴─────────────────────────────┐
   │ 对每个 requirement:               │
   │  kind == install:                 │
   │    1) 先查 config 缓存(之前满足过?)│  ← 你说的"先查 config"
   │       命中 → pass                  │
   │    2) 未命中 → 实跑 check          │
   │       通过 → 写 config 缓存 → pass │  ← "满足过则记录"
   │       不通过 → 跑 install → 再 check│  ← "不满足走 install 再查"
   │  kind == runtime:                 │
   │    永远实跑 check(不读/不写缓存)    │  ← wind 这类必须实时
   └────┬─────────────────────────────┘
        │
   全部 pass? ──Yes──► set_enabled 真正写 enabled=true，卡片点亮
        │
        No
        ▼
   拒绝点亮，返回结构化失败：哪条 requirement 没过、是 install 失败还是
   runtime 未就绪、给可操作的下一步（"请打开 Wind 终端并启用 API" /
   "install 失败：磁盘不足" / 重试按钮）
```

要点：
- **保证可运行**：只有全部 requirement 通过才点亮。toggle 成功 = 承诺可运行（runtime 类承诺的是"toggle 这一刻可运行"，见下面的诚实边界）。
- **config 缓存只缓存 install 类**：满足过写一条（如 `SKILL_REQ_kronos_weights=ok`），下次秒过；runtime 类永不缓存。
- **install 不造赝品**（承接 setup 哲学）：install 真装；装不出的（运行中的终端）`install:null`，老实引导用户，不假装满足。
- **失败结构化**：UI 能渲染成"差什么、怎么补"，不是一句 toggle failed。

### 诚实边界：runtime 类的"保证"是有时效的

toggle 点亮 wind 时验过"终端在跑"——但用户**之后**关了终端，skill 仍显示 enabled 却会调用失败。这是 runtime 类的固有局限，必须诚实处理，两层防护：
1. **toggle 时**：实时验，保证点亮那刻可用（已覆盖）。
2. **运行时兜底**：skill 真被调用、wind 探活失败时，返回清晰错误（"Wind 终端未连接，请打开"）——这正是现在 prompts.py「Data integrity」让模型"如实说不猜原因"的场景。**广场不能取代运行时兜底，只能减少它的触发**。
> 可选增强：广场卡片对 runtime 类显示"实时状态灯"（绿=此刻可用 / 灰=终端没开），定期 ping，让用户一眼看到 wind 现在通不通——比"enabled 但实际挂"诚实得多。

---

## 用户自添加 skill 的安全（广场开放后放大的问题）

内置 skill 我们可控；用户上传的 skill 带 `install.cmd`，等于**让第三方 manifest 在用户机器上跑命令**。这是广场从"我们的几个 skill"变成"任何人上传"后必须先解决的（呼应 OQ-A / OQ-9 shell robustness）。设计取舍（留待拍板，先记录）：

- **install 命令白名单 / 沙箱**：只允许声明式安装（`pip install X`、`download URL→path`、`huggingface repo→dir`），不允许任意 shell。比"自由 install.cmd"安全得多，覆盖绝大多数真实需求。
- **requirement check 用内置原语**（上面那组），**不执行 skill 提供的任意检查代码**——check 是数据（声明哪个文件/模块/命令），不是代码。
- **用户 skill 默认纯 stdlib 或 PEP723 声明依赖**（承接 shell 调研结论）：依赖供给走 uv（已 provision），不靠 install.cmd 乱装。
- skill-creator 是**我们自建、可控**的——它生成的 skill 的 manifest 可信，可作为"标准 manifest"的参照模板。

---

## 与既有代码的接入点（实现时照这里改）

| 改动 | 文件 | 说明 |
|---|---|---|
| 加 `skill.json` 解析（或扩 frontmatter） | `skills/registry.py` `_scan_dir` | 读 requirements/install 进 `_REGISTRY[name]` |
| `verify_requirements(name)` + 探测原语 | `skills/registry.py`（新增） | install/runtime 分流；config 缓存读写 |
| `set_enabled` 插 gate | `skills/registry.py:151` | enable 前先 verify，全过才写 |
| toggle 端点返回结构化失败 | `server.py:260 _handle_skill_toggle` | 把 verify 结果透传给前端 |
| 卡片显示 requirement 状态 / install 进度 / 运行时状态灯 | `web-react/.../SkillModal.tsx` | 差什么、装进度、wind 实时通不通 |
| config 缓存键 | `config.py` 或 `~/.mano-alto/skill_reqs.json` | 安装类满足记录（建议独立 json，别塞 config.py 源码） |

> 缓存建议落 `~/.mano-alto/skill_reqs.json`（和 skills_enabled.json 并列），不写进 config.py——config.py 是源码，运行时状态不该写源码。

---

## 结论 / Action Items

- **一句话**：广场骨架（双源扫描 / toggle / 渐进披露 / upload）已在 `registry.py`，本设计加的是 **requirements/install 这层 gate**，挂到 `set_enabled`：enable 前验 requirements，install 类先查 config 缓存→不满足走 install 再验，runtime 类（wind）永远实时验，全过才点亮 = 保证可运行。
- **关键设计判断**：requirement 分 **install 类（可缓存，你的"查 config→install→再查"完美适用）** 与 **runtime 类（wind 终端，不可缓存，必须实时 + 运行时兜底）**——这是不能混的两类。
- [ ] 定 metadata 形态：`skill.json` 旁挂（倾向）vs 扩 frontmatter vs 单行 JSON。
- [ ] 定探测原语集合：file_exists / python_import / command_exists / process_or_probe / config_flag。
- [ ] 定 install 安全模型：声明式白名单 vs 自由 install.cmd（用户 skill 放大的安全面）。
- [ ] 缓存落 `~/.mano-alto/skill_reqs.json`，与 enabled / shims / 设计统一在用户级目录。
- [ ] 运行时状态灯（runtime 类卡片实时 ping）—— 可选增强，诚实呈现 wind 当前通不通。
- [ ] 与 skill-creator 对齐：生成的 skill 自带标准 manifest，作为用户 skill 的参照。
- [ ] 跟"分发模型"（setup 稿）对齐：广场是装好 agent 之后的运行时能力，install 复用 setup 的取物料层（curl/pip/HF）。
