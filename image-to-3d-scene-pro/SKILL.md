---
name: image-to-3d-scene-pro
display_name: 图片转3D工程Pro-本机自动搭建
display_name_en: Image-to-3D-Scene-Pro
description: 标准版 image-to-3d-scene 的进阶版。给一张 3D 场景参考图，自动探测并接管本机 Cinema 4D / Blender，脚本驱动搭建模型、保存原生 .c4d / .blend、渲染预览、按像素统计迭代相机与灯光、多任务批量与断点续跑、生成单文件 HTML 验收报告。比标准版多出：自动找软件（PATH/环境变量/各盘路径）、c4dpy 冒烟测试与崩溃降级、Blender 带窗口自动搭建、预览驱动参数迭代、C4D 半自动通道指引、dry-run / only / limit / resume、软件探测证据与验收报告。触发词：自动打开C4D建模、控制Blender搭模型、图片直接生成工程、批量转3D工程、3D场景自动重建、Pro版图片转3D、auto drive blender from image。
description_zh: 标准版只把工程文件和命令准备好，Pro 直接接管本机软件把它搭出来、渲染出来、迭代到收敛，并给出可发给客户的验收报告。
description_en: Pro drives the local DCC apps, renders previews, iterates parameters, batches jobs and emits an offline acceptance report.
examples_zh:
- "这张图直接让本机的 Blender 自动把模型搭出来，我要看到工程文件"
- "一批十张效果图批量转工程，跑一半断了要能接着跑"
- "先预演一遍，别真的打开软件"
examples_en:
- "Let my local Blender build this scene from the image automatically"
- "Batch-convert ten reference images, with resume after interruption"
version: 1.0.0
author: "潘科元"
category: 3D设计
agent_created: true
---

# 图片转 3D 工程 Pro · 本机自动搭建

**依赖标准版**：必须先安装 `image-to-3d-scene`。Pro 通过子进程调用标准版的 `run.py`，不复制、不修改标准版代码。

```
参考图 + scene.json ┐
                    ├─→ 标准版 run.py ─→ glTF / OBJ / baked / 构建脚本
本机 C4D / Blender ┘                        ↓
                        Pro：探测 → 拉起软件 → 脚本搭建 → 预览 → 迭代 → 报告
```

## Pro 比标准版多了什么

| 能力 | 标准版 | Pro |
|---|---|---|
| 图片 → 可编辑 scene.json → glTF / OBJ | ✅ | ✅ |
| 生成 C4D / Blender 构建脚本与配置 | ✅ | ✅ |
| GLB 结构自检 + 构建报告 | ✅ | ✅ |
| **自动探测本机软件**（PATH / 环境变量 / 各盘安装路径） | ❌ | ✅ |
| **c4dpy 冒烟测试**（超时 / 崩溃留证并自动降级） | ❌ | ✅ |
| **自动拉起 Blender 并脚本搭建**（可带窗口） | ❌ | ✅ |
| **自动执行 c4dpy 生成原生 .c4d** | ❌ | ✅（c4dpy 可用时） |
| **C4D 不可用时的半自动通道**（自动准备脚本、配置、操作指引） | ❌ | ✅ |
| **渲染预览 + 按像素统计迭代相机 / 灯光** | ❌ | ✅ |
| **批量多任务** | ❌ | ✅ |
| **`--dry-run` / `--only` / `--limit` / `--resume`** | ❌ | ✅ |
| **软件探测证据 `apps.json`** | ❌ | ✅ |
| **单文件 HTML 验收报告**（缩略图内嵌，可发客户） | ❌ | ✅ |
| 原生 `.c4d` / `.blend` 状态如实标注 | — | ✅ 不伪造 done |

免费版把活干完；Pro 解决的是「不想手动找软件、不想手动敲命令、一批图要跑完还要能交差」。

## 什么时候用

- 想给一张图就看到本机 Blender / C4D 自动把场景搭出来并保存工程
- 一批参考图要批量转工程，中途软件崩溃要能接着跑
- 需要交付验收材料：预览图、参数迭代记录、输出清单、降级原因

只转一张图、自己会敲命令、不需要接管本机软件 → 标准版够用。

## 通道可用性（先读，避免期待落空）

| 后端 | 条件 | 自动化程度 |
|---|---|---|
| Blender | 找到 `blender.exe` | **全自动**：`-b --python` 无界面，或 `--python` 带窗口；自动保存 `.blend` + `preview.png` |
| Cinema 4D | `c4dpy.exe` 冒烟测试通过 | **全自动**：命令行执行 `build_c4d.py`，自动保存 `.c4d` |
| Cinema 4D | c4dpy 缺失 / 崩溃 / 超时 | **半自动**：脚本、配置、操作指引全部就位，最后一步在脚本管理器点「执行」；`--c4d-gui-launch` 会自动打开 C4D 窗口 |
| 任意 | 软件都没装 | `.glb` / `.obj` 交付完整，报告标 `partial`，如实说明原生工程未生成 |

**不模拟鼠标键盘**。3D 建模需要精确坐标与层级，UI 点击自动化会随软件版本与界面布局失效。Pro 的「自动操作」是脚本驱动。

### C4D 命令行许可引导（一次性）

`c4dpy.exe` 在没有许可配置时停在交互式提示，管道 stdin 无效。Pro 用 Windows 伪控制台（ConPTY）代为输入：

```bash
python c4d_bootstrap.py --c4dpy "C:/Program Files/Maxon Cinema 4D 2023/c4dpy.exe" --answer 1 --open-mxapp --wait 70 --retries 3
```

- `--answer 1` 选择 Maxon App 方式，选择结果会被 c4dpy 记住，下次不再询问。
- `--open-mxapp` 自动打开 `mxapp://...source=net.maxon.cinema4d.cmdline` 授权页。
- 结果写入 JSON：`ok`（命令行通道可用）、`license_prompt_seen`、`needs_maxon_app`、`mxapp_opened`。
- **不登录、不保存凭据、不绕过授权**：许可证必须由 Maxon App 在该机器上分配。`ok: true` 之后 `--smoke` 才会转为可用。

### 本机实测（2026-11-09，Windows 11）

- **Blender 4.0.0 已装，位于 `A:\design software\Blender4.0\blender.exe`**（非系统盘、目录名带空格）。仅靠 PATH 与 `Program Files` 扫不到，是通过**开始菜单快捷方式** `%APPDATA%\...\Start Menu\Programs\blender\Blender 4.0.lnk` 解析出来的；快捷方式指向 `blender-launcher.exe`，已自动归一化为同目录 `blender.exe`。
- **Cinema 4D 2023 也在 A 盘**：`A:\Program Files\Maxon Cinema 4D 2023`，同样是通过公共开始菜单 `Maxon\Maxon Cinema 4D\*.lnk` 发现。另有 `A:\BaiduNetdiskDownload\Maxon Cinema 4D 2023.1.0` 一份不完整安装。
- 三个 `c4dpy.exe` 候选逐一冒烟测试均不可用，但**原因已定位清楚**：两个停在同一处交互式许可提示——`Error running authentication: No License Model defined` → `Enter the license method: 1) Maxon App 2) Maxon Account 3) Maxon License Server 4) RLM Q) Quit`，等待真人选择，管道 stdin 无法回答；第三个 `WinError 2`（网盘目录里的不完整安装，缺依赖文件）。因此 C4D 走 `gui_script` 半自动通道，证据保存在 `apps.json` 的 `c4d.smoke.results`。
- **C4D 全自动的解锁进度**：已用 `c4d_bootstrap.py` 的 ConPTY 通道完成「选择许可方式」并持久化，菜单不再出现；当前停在 `无可用的许可证，请打开 Maxon App 检查许可证状态`，需要 Maxon App 为 `net.maxon.cinema4d.cmdline` 分配许可。`--open-mxapp` 能拉起授权页（实测 `mxapp_opened: true`），但授权必须在 App 内完成，因此本机 `ok` 仍为 `false`。授权完成后 `--smoke` 即转 `available: true`，Pro 自动升级为 `auto_c4dpy`。
- **Blender 全自动链路已实跑通过**：任务状态 `done`，产出 `scene.blend`（1,014,780 字节）、`preview.png`、`scene.glb`、`scene.obj`。Blender 读回核验：12 对象 / 7 网格 / 6 材质 / 3 灯光 / 相机 / Y-up 根层级齐全。
- 只配 `c4d` 的配置在本机会自动补位到 `blender`，因为 C4D 只可半自动、Blender 可全自动。补位记录写在 `status.json` 的 `auto_fallback`。
- 结论：**装了 C4D 或 Blender 中任意一个，Pro 都能探测到；装了 Blender 即可全自动出原生工程。** C4D 的全自动取决于该机器上 `c4dpy` 能否在桌面会话中启动。

## 四步上手

```bash
cd <Pro 技能目录>/scripts

# ① 先预演：只打印计划，不启动任何软件、不写文件
python run_pro.py --config ../assets/config.example.json --dry-run

# ② 探测本机软件（加 --smoke 会带超时冒烟测试 c4dpy）
python detect_apps.py --smoke --out apps.json

# ③ 先跑一个任务看效果
python run_pro.py --config 配置.json --smoke --limit 1

# ④ 确认后全量；中断了接着跑
python run_pro.py --config 配置.json --smoke
python run_pro.py --config 配置.json --smoke --resume
```

常用组合：

```bash
python run_pro.py --config 配置.json --only 1,3-5      # 补指定序号
python run_pro.py --config 配置.json --gui             # Blender 带窗口，能看到场景被搭起来
python run_pro.py --config 配置.json --c4d-gui-launch # c4dpy 不可用时自动打开 C4D 窗口
```

## 配置

```json
{
  "base_skill": "<USER_HOME>/.workbuddy/skills/image-to-3d-scene",
  "out": "C:/绝对路径/输出目录",
  "jobs": [
    {"name": "展台A", "scene": "绝对路径/scene.json", "image": "绝对路径/参考图.jpg"}
  ],
  "targets": ["c4d", "blender"],
  "gui": false,
  "c4d_gui_launch": false,
  "preview": true,
  "iterations": 2,
  "samples": 16,
  "timeout_sec": 180,
  "smoke_timeout": 20
}
```

`image` 留空则跳过像素量测与预览迭代。`base_skill` 找不到时依次回退环境变量 `I3D_BASE_SKILL` 和同级目录。路径一律用绝对路径。

## 预览迭代规则

比对在 128×72 灰度网格上做，指标是灰度 MAE、曝光差、对比度差、边缘能量差，加权成 0–1 的 `similarity`。

| 触发条件 | 动作 |
|---|---|
| `luma_delta < -0.05` | 灯光 `energy × 1.15` |
| `luma_delta > 0.05` | 灯光 `energy × 0.90` |
| `dark_ratio_delta > 0.12` | 相机 `fov_deg × 1.05` |
| `dark_ratio_delta < -0.12` | 相机 `fov_deg × 0.95` |
| 连续两轮提升 < 0.005 | 停止 |

**`similarity` 是像素统计量，不是几何精度，也不是画面质量评分**。迭代只动曝光与视角，不改几何与层级。没有预览图就跳过并记录原因，不编造分数。

## 验收报告

`out/验收报告.html` 是单文件、离线可开：任务总数 / 完成 / 部分完成 / 失败统计，每个任务的参考图与预览缩略图（base64 内嵌）、目标软件、双通道模式、GLB 校验结果、相似度序列、输出文件清单、迭代记录、告警与降级原因。可直接发给客户或领导验收。

`status.json` 是断点续跑依据；`apps.json` 是软件探测与 c4dpy 冒烟测试的原始证据。

## 状态定义

| 状态 | 含义 |
|---|---|
| `done` | 生成了至少一个原生工程（`.c4d` / `.blend`），便携格式齐全 |
| `partial` | 便携格式齐全，原生工程未生成（软件缺失或通道降级） |
| `failed` | 连 `scene.glb` / `scene.obj` 都没产出 |
| `skipped` | `--resume` 跳过 |
| `dry-run` | 预演，未执行 |

`partial` 不是失败：`.glb` 本身就是可编辑的完整场景工程数据，拖进 C4D / Blender 即可继续改。

## 边界

- 单张图片无法还原被遮挡面、背面、真实尺寸；所有数字仍是估计值（标准版能力边界不变）。
- 不自动下载 / 安装 Blender 或 C4D，不联网，不需要 API key，不调用外部图生 3D 服务。
- 不修改 `.c4d` / `.blend` 二进制；原生工程一律由软件自身 API 生成。
- C4D GUI 内执行脚本这一步在 c4dpy 不可用时仍需人工点一次，报告里不会把它写成自动完成。
- 不查 Windows 注册表（端点安全策略可能拦截）；软件装在特殊位置时设置 `BLENDER_PATH` / `C4D_PATH`。
- `gui: true` 时 Blender 会保持窗口，批量任务建议用默认 `gui: false`。
- 每个任务复制 `scene.json` 到输出目录后再改参数，**不修改用户源文件**。
- 标准版送入 C4D / Blender 的两个构建脚本保持纯 ASCII；Pro 的编排与报告脚本声明 UTF-8（含中文指引与报告文案），只在 WorkBuddy 的 Python 里运行，不进入 DCC。

## 目录

```
scripts/detect_apps.py       只读探测 C4D / Blender；可选 c4dpy 冒烟测试
scripts/c4d_bootstrap.py     ConPTY 引导 c4dpy 完成一次性许可初始化
scripts/preview_compare.py   预览比对与确定性参数建议
scripts/make_report.py       单文件 HTML 验收报告
scripts/run_pro.py           主编排：批量 / 启动 / 迭代 / 续跑
references/pro-workflow.md   通道决策、迭代规则、状态定义、故障排查
assets/config.example.json   配置模板
```
