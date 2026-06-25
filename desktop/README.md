# desktop/ — mano-alto 桌面 App 外壳（Tauri 原型）

把现有 web 版包成一个**双击即用的桌面 App**：不用开终端、不用输网址。

> 原型定位：**零改动后端/前端**。Tauri 壳只做三件事——拉起 `server.py`、等端口就绪、
> 开一个原生窗口指向 `http://127.0.0.1:8800`。前端全是相对 `/api` 路径，所以窗口加载
> localhost 即可正常调接口。用 `127.0.0.1` 加载还是 secure context，顺带解决了浏览器
> 「非安全来源禁止麦克风」的问题。

## 为什么能零改动

- 前端只用相对 `/api/*` URL（`web-react/src/api.ts`）——不写死 host。
- `server.py` 已经 serve `web/dist`（UI）+ `/api`（接口），壳不需要 serve 任何东西。
- `server.py` 仅依赖 `openai`（系统 python3 已装）。

## 运行（开发）

```bash
# 前置：Rust（rustup）、Node、系统 python3 + openai、已构建的 web/dist
cd web-react && npm run build      # 确保 web/dist 是最新的
cd ../desktop && npx tauri dev     # 首次会编译 Rust（较慢，数分钟）
```

窗口会在 server 起好后自动打开，显示现有聊天 UI。

## 打包成 .app / .dmg

```bash
cd desktop && npx tauri build
# 产物在 desktop/src-tauri/target/release/bundle/
```

## 关键文件

| 文件 | 作用 |
|------|------|
| `src-tauri/src/lib.rs` | 唯一的实质逻辑：spawn `server.py` → 轮询端口 → 开窗 → 退出时杀子进程 |
| `src-tauri/tauri.conf.json` | `app.windows: []`（窗口在 Rust 里 server 就绪后才建）；identifier；图标 |
| `src-tauri/Info.plist` | macOS：`NSAllowsLocalNetworking`（允许 http 到 127.0.0.1）+ 麦克风用途说明 |

## 可配置（env）

| 变量 | 默认 | 说明 |
|------|------|------|
| `MANO_ALTO_DIR` | crate 上两级目录 | `server.py` 所在仓库根 |
| `MANO_ALTO_PYTHON` | `python3` | Python 解释器 |

端口固定 `8800`（原型最简做法）。若 8800 已被占用，壳会复用那个已在跑的 server，
且退出时不杀它（不是自己起的）。

## 已知限制（原型，刻意为之）

- 端口写死 8800；被别的程序占了会复用而非另起。动态选端口是后续优化。
- 用**系统 python3 + 原地仓库**，不可重定位、不是独立安装包（属本阶段 scope）。
- 退出用 `child.kill()`（SIGKILL），Python 的 `atexit`（ASR daemon 清理）不会跑；
  ASR daemon 空闲 5 分钟会自己退。后续可改 SIGTERM 优雅退出。
- 未签名/未公证，`tauri build` 产物在别的 Mac 上会有安全警告。
- 这次原型走 **cloud 后端**，不涉及端侧模型端口 8000。
