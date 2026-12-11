# Pro 版工作流与通道决策

本文件是 `run_pro.py` 的行为说明。技能安装与快速上手见 `SKILL.md`。

## 1. 与标准版的分工

标准版（`image-to-3d-scene`）负责**内容与导出**：视觉解析 → `scene.json` → 校验 → glTF / OBJ → 生成两份 DCC 构建脚本与配置。

Pro 版负责**接管本机与收尾**：探测软件位置 → 启动软件执行脚本 → 渲染预览 → 按像素统计迭代参数 → 批量、断点续跑 → 单文件验收报告。

Pro 通过 `subprocess` 调用标准版的 `run.py`，不复制、不修改标准版代码。`base_skill` 的解析顺序：

1. 配置里的 `base_skill`
2. 环境变量 `I3D_BASE_SKILL`
3. 同级目录 `../../image-to-3d-scene`

三者都找不到时直接退出，不猜测路径。

## 2. 通道决策（决定了「自动」到什么程度）

### Blender

| 条件 | 通道 | 结果 |
|---|---|---|
| 找到 `blender.exe`，`gui: false` | `auto_headless` | `blender -b --python build_blender.py -- config.json`，自动存 `.blend` 与预览 PNG |
| 找到 `blender.exe`，`gui: true` | `auto_gui` | `blender --python build_blender.py -- config.json`，**带窗口、能看到场景被搭建**，同样自动保存 |
| 未找到 | `unavailable` | 记录原因，不启动；`.glb` / `.obj` 交付照常完成 |

Blender 是唯一在本技能里实现「打开软件、自动搭建、自动存盘、自动出预览」全链路全自动的后端。

### Cinema 4D

| 条件 | 通道 | 结果 |
|---|---|---|
| 找到 `c4dpy.exe` 且 smoke test 通过 | `auto_c4dpy` | 命令行执行 `build_c4d.py`，自动存 `.c4d`，全自动 |
| `c4dpy.exe` 缺失 / smoke test 失败 / 执行后无 `.c4d` | `gui_script` | 生成 `C4D_操作指引.txt`、脚本路径、配置路径；最后一步在 C4D 脚本管理器里点「执行」 |
| 同上且 `c4d_gui_launch: true` | `gui_launched_plus_script` | 额外自动拉起 C4D 图形界面，用户只需在脚本管理器点一次执行 |
| 任何时候 | — | `.glb` 已生成，C4D 2023 可直接拖入视口导入，无需脚本 |

C4D 的 `.c4d` 是应用私有的二进制格式，没有公开的第三方写入库，因此**必须走 C4D 自己的 Python 运行时**。c4dpy 是否可用是环境事实，不是技能可以绕过的开关。

### 命令行许可引导（`c4d_bootstrap.py`）

c4dpy 的许可提示读真实控制台，管道 stdin 无效。引导脚本用 Windows ConPTY（`CreatePseudoConsole`）+ `STARTF_USESTDHANDLES` 建立伪终端，按状态机应答：

1. 见 `Please select` → 输入 `--answer`（默认 `1` = Maxon App）
2. 见 `press return` → 回车重试，最多 `--retries` 次
3. 见 `mxapp://` 且带 `--open-mxapp` → `os.startfile` 拉起授权页
4. 出现哨兵 `I3D_C4D_BOOTSTRAP_OK` → `ok: true`，命令行通道可用

结果 JSON 字段：`ok`、`sentinel`、`license_prompt_seen`、`needs_maxon_app`、`mxapp_opened`、`log_tail`。脚本不登录、不保存凭据、不绕过授权。

本机实测：菜单选择已持久化（`license_prompt_seen: false`），停在 `needs_maxon_app: true`；`--open-mxapp` 成功拉起 Maxon App（`mxapp_opened: true`），授权仍需在 App 内完成。

### 本机实测（2026-11-09）

`c4dpy.exe` 的阻塞点已定位为**交互式许可方式选择**，不是崩溃、不是脚本语法、也不是缺少桌面：

```
Error running authentication: No License Model defined [license_impl.cpp(145)]
Enter the license method:
  1) Maxon App   2) Maxon Account   3) Maxon License Server   4) RLM   Q) Quit
Please select:
```

管道 stdin 无法回答这个提示（`input=b"1\n"` 已实测无效，进程仍挂起），因此 agent 会话里 C4D 默认走 `gui_script` 半自动通道。

**解锁全自动的步骤**：在桌面终端里手动执行一次 `c4dpy.exe`，在提示处选择与实际授权一致的方式（通常 `1` Maxon App），完成首次许可初始化；之后 `--smoke` 应返回 `available: true`，Pro 自动升级为 `auto_c4dpy`。

首次探测时还观察到过一次 `ACCESS_VIOLATION`（`nbo.xdl64` 偏移 `0xB097`），后续多次运行未复现，主因是许可提示。两条记录都保留在 `apps.json` 里，不做取舍。

Blender 现状：`A:\design software\Blender4.0\blender.exe`，版本 4.0.0，通过用户级开始菜单快捷方式发现，全自动链路已实跑通过。

## 3. 软件探测规则（`detect_apps.py`）

只读，不启动任何图形界面（除非 `--smoke`）。按优先级：

1. **环境变量覆盖**：`BLENDER_PATH` / `BLENDER_EXE` / `C4D_PATH` / `MAXON_C4D_PATH` / `CINEMA4D_PATH`
2. **开始菜单快捷方式**（用户级 `%APPDATA%` + 公共 `%PROGRAMDATA%`，递归 4 层，最多 2000 个 `.lnk`）：直接解析 `.lnk` 二进制里的目标路径，不依赖 COM 或 pywin32。**不按快捷方式名字过滤**，所以改名后的快捷方式也能命中。
3. **PATH**：`shutil.which("blender")`
4. **全盘符扫描 A–Z**（含 A:、B:）：`Program Files\Blender Foundation\Blender *`、`Program Files (x86)`、`*Blender*\blender.exe`、`*\*\blender.exe`、Steam `steamapps\common\Blender`、`*Maxon Cinema 4D*` 等
5. 便携版与 macOS / Linux 常见位置

两条归一化规则：

- `blender-launcher.exe` → 同目录 `blender.exe`（launcher 只是转发器，直接用主程序更稳）
- C4D 快捷方式指向 `Cinema 4D.exe` / `Commandline.exe` 时，取其所在目录作为安装根，再在根下找 `c4dpy.exe`

**不查 Windows 注册表**：`reg.exe` 可能被端点安全策略拦截。开始菜单快捷方式是可替代的可靠来源——它指向真实 exe，即使软件装在非系统盘、目录名带空格也能定位。

`--smoke` 的处理：

- 对**每一个**发现的 `c4dpy.exe`（最多 3 个）逐个测试，不是只测第一个。
- 测试方式是执行一个真实的最小脚本 `print('I3D_SMOKE_OK')`，**不用 `-c`**，因为 c4dpy 对 `-c` 的支持不可靠，误用会表现为静默挂起、把可用安装误判为不可用。
- 超时、崩溃、非零退出、哨兵未出现，一律记为 `available: false`，并把 stdout / stderr 尾部、失败原因写进 `apps.json` 的 `c4d.smoke.results` 作为证据。
- 超时且哨兵未出现时，原因明确记为「卡在 GUI / 许可初始化，脚本未执行」，与「脚本本身报错」区分开。

## 4. 预览迭代规则（`preview_compare.py`）

比对在 128×72 的灰度网格上进行，指标：`mae`、`luma_delta`、`contrast_delta`、`edge_delta`、`dark_ratio_delta`，加权得到 0–1 的 `similarity`。

| 触发条件 | 动作 |
|---|---|
| `luma_delta < -0.05` | 全部灯光 `energy × 1.15` |
| `luma_delta > 0.05` | 全部灯光 `energy × 0.90` |
| `dark_ratio_delta > 0.12` | 相机 `fov_deg × 1.05` |
| `dark_ratio_delta < -0.12` | 相机 `fov_deg × 0.95` |
| 连续两轮 `similarity` 提升 < 0.005 | 停止迭代 |
| 无规则触发 | 保持参数，停止 |

所有乘法钳制在合法区间（energy 1–100000，fov 5–140）。每轮的指标、规则说明、参数变化写进 `status.json` 的 `iterations`。

**`similarity` 是像素统计量，不是几何精度、不是画面质量评分。** 报告页脚固定带这条说明。迭代只调整曝光与视角，不改动物体几何与层级。

只有同时存在参考图与 `preview.png` 时才进入迭代；没有预览就跳过并记录原因，不编造分数。

## 5. 批量控制

| 参数 | 行为 |
|---|---|
| `--dry-run` | 只打印计划，不读 `scene.json`、不启动软件、不写任何文件 |
| `--resume` | 跳过 `status.json` 中 `status == "done"` 的任务 |
| `--only 1,3-5` | 只跑指定序号（1 起，与配置里 jobs 顺序一致） |
| `--limit N` | 最多跑 N 个，先出样张再全量 |
| `--smoke` | 启用 c4dpy 冒烟测试 |
| `--gui` | Blender 带窗口启动 |
| `--c4d-gui-launch` | c4dpy 不可用时自动打开 C4D 图形界面 |

每个任务复制到 `out/<任务名>/scene.json` 后再改参数，**绝不修改用户提供的源 scene.json**。输出目录结构：

```
out/
├── apps.json                 软件探测证据
├── 验收报告.html             单文件离线报告（缩略图内嵌 base64）
└── 展台A/
    ├── scene.json            工作副本
    ├── scene.glb / .gltf / .bin / .obj / .mtl
    ├── baked_scene.json
    ├── build_report.json
    ├── c4d_build_config.json / c4d_build_log.json
    ├── blender_build_config.json / blender_build_log.json
    ├── preview.png           Blender 预览（可用时）
    ├── scene.blend / scene.c4d（可用时）
    ├── C4D_操作指引.txt      降级时生成
    └── status.json           断点续跑依据
```

## 6. 状态定义

| status | 含义 |
|---|---|
| `done` | 至少生成一个原生工程（`.c4d` 或 `.blend`），且便携格式齐全 |
| `partial` | 便携格式齐全，但原生工程未生成（软件缺失或通道降级） |
| `failed` | 连 `scene.glb` / `scene.obj` 都没产出 |
| `skipped` | `--resume` 跳过 |
| `dry-run` | 预演，未执行 |

`partial` 不是失败：`.glb` 本身是可编辑的完整场景工程数据，导入 C4D / Blender 后同样能继续改。

## 7. 故障排查

| 现象 | 排查点 |
|---|---|
| 所有任务 `partial` | 看 `apps.json`；Blender 未装 + c4dpy 不可用是本机当前状态 |
| c4dpy 崩溃或超时 | `apps.json` 的 `c4d.smoke.reason`；改用 `gui_script` 通道或直接导入 `.glb` |
| Blender 窗口不退出 | `gui: true` 时 Blender 会保持窗口；批量建议 `gui: false` |
| 预览全黑 | 检查场景是否有灯光、`environment.ambient`、相机是否在物体外侧 |
| 迭代不收敛 | 看 `iterations[].note`；规则只管曝光与视角，几何偏差需回到 `scene.json` 人工修正 |
| 报告里缩略图空白 | 参考图路径无效或预览未生成；报告会显示「无预览图」 |
| 软件装在特殊路径 | 设置 `BLENDER_PATH` / `C4D_PATH` 后重跑 `--smoke` |
| 中文任务名 | 目录名自动做安全字符替换，原始名保留在报告里 |

## 8. 边界

- 不模拟鼠标键盘。3D 建模需要精确坐标与层级，UI 点击自动化会随软件版本与界面布局失效。
- 不自动下载或安装 Blender / C4D。`auto_install_blender` 不是本版能力。
- 不调用外部图生 3D API，不联网，不需要 API key。
- 不修改 `.c4d` / `.blend` 二进制，所有原生工程由软件自己的 API 生成。
- 不会为了把状态写成 `done` 而伪造输出文件；降级原因与证据一律写进报告。
