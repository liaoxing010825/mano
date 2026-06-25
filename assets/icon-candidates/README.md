# icon-candidates — App 图标候选

mano-alto 桌面 App 图标的候选稿。每版含 `.svg`（矢量源，可无损再编辑）+ `.png`（512×512 预览）。
统一基底：深色圆角背景 + 金属拉丝渐变的「M」+ 左侧蓝色声波（ASR，外侧蓝、压在 M 左腿上的部分黑色挖空）。

| 文件 | 代号 | 右侧元素 | 说明 |
|------|------|---------|------|
| `candidate-L7-blue-wave-green-bars` | L7 | 绿色横条（4 条，居中） | 左蓝声波 ↔ 右绿条镜像；绿/黑分界精确卡在 M 右腿外缘 |
| `candidate-K8-square-corner-light-edge` | K8 | 笔直金属光边 | M 右上角直角；右侧一道等高立体光边，最克制 |
| `candidate-E0-clean-sheen` | E0 | 无（纯净） | 仅 M + 柔和斜向扫光 + 左声波；最简洁 |
| `candidate-C7-original-metal` | C7 | 单根金属竖条 | 忠实复刻原版布局，仅把 M 升级为金属质感 |

> 当前打包进 App 的图标见 `desktop/src-tauri/icons/`（由 `npx tauri icon <svg>` 从选定稿生成全套尺寸）。
> 选定某版后：`cd desktop && npx tauri icon ../assets/icon-candidates/candidate-<代号>.svg` 再 `npx tauri build`。
