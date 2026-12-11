---
name: image-to-3d-scene
display_name: 图片转3D工程-标准版
display_name_en: Image-to-3D-Scene
description: 把一张 3D 场景参考图重建成可编辑的场景工程文件。视觉解析产出结构化 scene.json，再确定性导出 glTF 2.0（.glb/.gltf）、OBJ/MTL，并生成 Cinema 4D 与 Blender 原生工程构建脚本（.c4d / .blend）。含参数化几何库、确定性校验、GLB 结构自检、图片客观像素量测。触发词：图片转3D、图片生成C4D工程、图片生成blend、场景重建、3D场景还原、展台建模、image to 3d scene、photo to gltf、photo to c4d。
description_zh: 一张图 → 可编辑场景工程：glTF 主交付，OBJ/MTL 兼容交付，附 C4D/Blender 原生工程构建脚本。
description_en: One reference image to an editable scene: glTF as primary output, OBJ/MTL fallback, plus C4D and Blender native build scripts.
examples_zh:
- "把这张展台照片做成 C4D 工程，物体要分层能改"
- "这张效果图转成 glTF，我要导进 Blender 继续调"
- "按参考图搭一版场景，标出哪些尺寸是估的"
examples_en:
- "Rebuild this booth photo as an editable C4D scene"
- "Export the reference image as glTF with hierarchy and lights"
version: 1.0.0
author: "潘科元"
category: 3D设计
agent_created: true
---

# 图片转 3D 工程文件（标准版）

一张 3D 场景参考图 → 可编辑的场景工程。主交付是 **glTF 2.0**（含层级、PBR 材质、相机、灯光），附带 OBJ/MTL 与两份 C4D / Blender 原生工程构建脚本。

## 能力边界（先读，避免虚假交付）

单张图片**不包含**被遮挡面、背面、物体真实尺寸、材质物理参数。本技能输出的是**参数化场景重建**，不是测量级还原。

- 所有尺寸、距离、灯光能量均为估计值，必须写入 `confidence`，不得表述为实测值。
- 交付：分层命名物体、参数化几何、可改材质、相机、灯光、地面、参考图客观量测数据。
- 不交付：贴图烘焙、UV 展开、扫描级网格、动画、真实物理光照标定。
- 图片里看不见的部分一律不补造；需要补足时用 `group` 占位并在 `meta.notes` 写明。
- 外部图生 3D 服务不是默认路径。需要接入时由调用方自行提供 API 与凭据，本技能不内置任何第三方账号配置。

## 什么时候用

- 手上只有一张展台 / 展位 / 室内效果图，要一个能继续改的 3D 工程
- 需要把视觉方案快速交给 3D 同事，附可核对的结构化场景数据
- 需要一份跨软件通用、能进 C4D / Blender / 网页预览的 3D 文件

只想要一张更好看的图、不需要可编辑结构时，不要用本技能，直接走图像生成。

## 前置条件

| 项 | 要求 |
|---|---|
| Python | 3.7+，**标准库即可完成全部导出**；`image_probe.py` 需要 Pillow |
| 参考图 | jpg / png / webp，建议短边 ≥ 1024px |
| Cinema 4D / Blender | 仅生成原生 `.c4d` / `.blend` 时需要；glTF 与 OBJ 不需要装任何 3D 软件 |
| 第三方 3D 库 | 不需要，不引入 trimesh / pygltflib / bpy 等依赖 |

## 全自动模式（不需要手写 JSON）

```bash
python auto_scene.py 参考图.jpg --out scene.json --anchor-width 6
python run.py scene.json --out 输出目录
```

`auto_scene.py` 用颜色量化 + 8 连通域 + 透视先验，直接从图片产出完整 `scene.json`：物体、尺寸、位置、材质、灯光、相机、置信度全部自动。规则命名（地面 / 背景墙 / 立柱 / 体块 / 圆形件），语义名可在不改几何的前提下重命名。

- `--anchor-width` 是唯一需要判断的参数：假设的场景总宽度（米），决定所有尺寸的绝对刻度。
- `--colors`（默认 10）控制分割粒度，物体多而杂时调高。
- `--min-area`（默认 0.012）过滤碎块。
- 输出是布局级重建：位置与比例来自像素测量，语义与材质是规则推断，`confidence` 逐物体标注。

## 外部网格插槽（AI 3D 资产）

任何物体可以不用参数化几何，改用外部 `.glb` 网格：

```json
{"id": "asset", "name": "AI生成资产", "primitive": "box", "size": [2, 2, 2],
 "position": [0, 1, 0], "material": "m1",
 "source": {"type": "glb", "path": "assets/chair.glb", "mesh": 0, "preserve_aspect": true}}
```

`bake.py` 读取 `.glb` 的 POSITION 与索引，按 `size` **等比**缩放并居中，替换参数化几何；读取失败会回退到 primitive 并写告警。`mesh` 指定第几个网格，`preserve_aspect: false` 才允许非等比拉伸。

这条通道把「几何精度」交给外部生成器（AI 图生 3D、扫描、模型库），技能负责放置、材质、层级、灯光、相机与导出。

## 混元 3D：图片生成真三维网格（推荐）

参数化几何与浮雕都不是真三维。要真网格，用腾讯云混元生 3D：

```bash
export TENCENTCLOUD_SECRET_ID=...
export TENCENTCLOUD_SECRET_KEY=...

# 单物体直接生成
python hunyuan3d.py 主体.png --out assets/chair --model 3.0 --face-count 200000

# 场景图：按 screen_box 裁出主体逐个生成，再写回 scene.json
python scene_to_3d.py scene.json 场景图.jpg --out hy3d_assets --dry-run
python scene_to_3d.py scene.json 场景图.jpg --out hy3d_assets
python run.py scene.with_assets.json --out 输出目录
```

接口事实（2026-11-09 核对官方文档）：

| 项 | 值 |
|---|---|
| 域名 | `ai3d.tencentcloudapi.com` |
| Action | `SubmitHunyuanTo3DProJob` / `QueryHunyuanTo3DProJob` |
| Version | `2025-05-13`；Region 必填 |
| 输入 | `ImageBase64`（编码前 ≤6MB、单边 128–5000、jpg/png/jpeg/webp）或 `ImageUrl` 或 `Prompt`，三者互斥 |
| 可选 | `Model` 3.0/3.1、`EnablePBR`、`FaceCount` 3000–1500000、`GenerateType` Normal/LowPoly/Geometry/Sketch |
| 返回 | `JobId` → `Status`（WAIT/RUN/FAIL/DONE）+ `ResultFile3Ds[].Url`（24 小时有效） |
| 鉴权 | TC3-HMAC-SHA256；密钥来自环境变量、命令行参数或 `hunyuan3d_config.json` |
| 计费 | 按积分计，价格以腾讯云控制台为准 |

**输入要求（官方文档明确写的）**：单物体、纯色背景、主体占画面 50% 以上、无文字混色。多物体场景必须逐个裁切——这就是 `scene_to_3d.py` 的职责。

`--dry-run` 只裁切不提交，用来先看裁切质量。没有密钥时脚本退出码 2，不会伪造任何结果。

## 2.5D 浮雕模式（保留参考图外观）

参数化几何只能表达体块。毛绒、角色、插画、产品图这类内容，用浮雕板才看得出原样：

```bash
python relief.py 参考图.jpg --out relief_out --colors 20 --min-area 0.0015 --relief-depth 0.8
blender -b --python build_blender_relief.py -- relief_out/relief_config.json
```

做法：原图作为颜色贴图；分割区域的深度先验生成深度图；Blender 用细分网格 + `Displace` 修改器做出真实起伏。

- **正面视角与参考图一致**，有厚度、边缘光影和层间遮挡。
- **侧面是壳**，不能绕到背后看。需要任意旋转时改用 `.glb` 资产插槽。
- `--relief-depth` 控制起伏强度（0.4 平缓 / 0.8 明显 / 1.2 夸张），`--blur` 控制层间过渡（越大越柔和），`--scale` 控制深度图分辨率。
- 输出：`color.png`、`depth.png`、`relief.blend`、`relief_preview.png`。

适用：概念图、插画、毛绒 / 布料 / 有机场景、需要快速出可视化但不能接受「一堆方块」的场合。

## 四步上手

```bash
cd <本技能目录>/scripts

# ① 自检（确定性校验器、几何、四元数、坐标变换）
python run.py --selftest

# ② 量测参考图的客观像素事实（不推断几何）
python image_probe.py 参考图.jpg --out photo.json

# ③ 按 references/scene-schema.md 写 scene.json，再一键导出
python run.py scene.json --out 输出目录 --image 参考图.jpg --formats glb,gltf,obj

# ④ 需要原生工程时，按 输出目录/build_report.json 里的 commands 执行
```

`--image` 会把像素量测结果合并进 `scene.json` 的 `photo` 段并覆盖写回。源文件是用户数据时，先复制一份再执行。

`run.py` 退出码：`0` = GLB 结构校验通过；`1` = 校验失败，报告写在 `build_report.json` 的 `verification.glb`。

## 输出清单

| 文件 | 内容 | 语义 |
|---|---|---|
| `scene.glb` | glTF 2.0 二进制 | **主交付**，单文件，C4D / Blender / 网页均可导入 |
| `scene.gltf` + `scene.bin` | glTF 2.0 文本版 | 便于人工检查与版本管理 |
| `scene.obj` + `scene.mtl` | Wavefront | 最大兼容性降级；**不含层级、相机、灯光**，这三项写进 OBJ 注释行 |
| `baked_scene.json` | 烘焙后的网格数据 | C4D / Blender 构建脚本的唯一输入 |
| `c4d_build_config.json` / `blender_build_config.json` | 构建参数 | 绝对路径，可直接搬到其他机器改路径复用 |
| `build_report.json` | 统计、校验结果、告警、原生工程命令 | 交付验收依据 |
| `scene.c4d` / `scene.blend` | 原生工程 | **由 DCC 内脚本生成**，见下节 |

## scene.json 简述

完整字段表与视觉解析规则在 `references/scene-schema.md`。最小结构：

```json
{
  "schema": "i3d-scene/1.0",
  "meta": {"name": "展台", "source_image": "ref.jpg", "unit": "m"},
  "photo": {"width": 1920, "height": 1080, "confidence": 0.0},
  "camera": {"position": [0, 1.6, 6], "target": [0, 1, 0], "fov_deg": 45},
  "environment": {"background": "#20242c", "ambient": 0.35,
                  "floor": {"enabled": true, "color": "#8a8a86", "roughness": 0.85}},
  "materials": [{"id": "m1", "name": "白色烤漆", "base_color": "#e8e6e0",
                 "metallic": 0.0, "roughness": 0.5, "emissive": "#000000", "alpha": 1.0}],
  "objects": [{"id": "wall", "name": "背景墙", "parent": null, "primitive": "box",
               "size": [6, 3, 0.15], "position": [0, 1.5, -1.6],
               "rotation_deg": [0, 0, 0], "scale": [1, 1, 1], "material": "m1",
               "segments": 16, "screen_box": [0.12, 0.16, 0.88, 0.72],
               "depth": 0.85, "confidence": 0.9}],
  "lights": [{"id": "key", "type": "area", "position": [-3, 5, 4],
              "target": [0, 1.2, 0], "color": "#fff4e6", "energy": 900, "size": [3, 3]}]
}
```

可用 primitive：`box`、`plane`、`cylinder`、`sphere`、`cone`、`torus`、`pyramid`、`group`（空层级节点）。

## 坐标系与单位

- **Y 轴向上，右手系，米**；相机与灯光沿本地 **-Z** 视向。glTF 与 C4D 同为 Y-up，直接对齐。
- Blender 为 Z-up：构建脚本创建一个 `SceneRoot_Yup` 空物体绕 X 轴 +90°，把整棵层级挂上去，所有局部变换保持原值，不做逐点换算。
- `screen_box` 是归一化 `[x1, y1, x2, y2]`（0–1，原点左上），记录物体在参考图里的包围盒，供 Pro 版比对与人工核对。
- `depth` 是 0（近）到 1（远）的相对层级，用于遮挡排序，不是真实距离。

## 视觉解析规则（写 scene.json 时遵守）

1. 先跑 `image_probe.py`，把 `palette`、`mean_luma`、`aspect`、`light_hint`、`horizon_hint` 抄进 `photo`。这些是量测值，不是猜测。
2. 按**大块到小件**枚举物体：地面 / 墙 / 地台 → 主体结构 → 展具 → 展品 → 装饰。每个物体给 `screen_box` 与 `confidence`。
3. 用 `parent` 表达真实依附关系（灯箱贴墙、展品放展柜上），不要把所有物体平铺在根层级。
4. 尺寸用**相对比例**推断，选一个已知常识尺度的物体当锚（例如接待台高约 1.0 m），其余按图中像素比例换算，并在 `meta.notes` 写明锚点。禁止编造"实测尺寸"。
5. 遮挡区域不补几何。看不出材质的用中性材质 + 低 `confidence`。
6. 灯光按画面高光 / 投影方向给 `position` 与 `target`；`energy` 是相对值，不同 DCC 单位不一致，见 `references/backends.md`。
7. 每个物体的 `confidence` 必须填。`avg_confidence < 0.5` 时报告里应提示结果仅作布局参考。

## 原生工程生成

两个构建脚本都读 `baked_scene.json`，只使用 DCC 长期稳定的 API，不依赖版本专属常量。命令由 `build_report.json` 的 `commands` 给出：

```bash
# Cinema 4D（c4dpy 可用时）
c4dpy.exe "<技能>/scripts/build_c4d.py" "<输出目录>/c4d_build_config.json"

# Cinema 4D（GUI 内）：Script Manager → 加载 build_c4d.py → 执行
# 脚本会回退读取同目录的 c4d_build_config.json，run.py 已自动写好

# Blender（无界面）
blender -b --python "<技能>/scripts/build_blender.py" -- "<输出目录>/blender_build_config.json"

# Blender（带界面，能看到场景被搭起来）
blender --python "<技能>/scripts/build_blender.py" -- "<输出目录>/blender_build_config.json"
```

执行结果写在 `c4d_build_log.json` / `blender_build_log.json`，含每一步状态、告警、输出文件字节数。

Pro 版（`image-to-3d-scene-pro`）负责自动探测软件位置、自动拉起、预览迭代与批量报告，本版只把命令准备到位。

## 本机实测事实（2026-11-09，Windows 11）

| 项 | 实测 |
|---|---|
| Python | 3.13.12（WorkBuddy 内置）；Pillow 13.0.0；numpy 2.5.4 |
| Cinema 4D | 已装 2023.1.1 / build 2023.CL389492.48653。两份安装：`A:\Program Files\Maxon Cinema 4D 2023`（开始菜单指向这份）与 `C:\Program Files\Maxon Cinema 4D 2023` |
| `c4dpy.exe` | 卡在**交互式许可方式选择**：`No License Model defined` → `Enter the license method: 1) Maxon App 2) Maxon Account 3) Maxon License Server 4) RLM Q) Quit`。管道 stdin 无法回答；首次探测时另观察到一次 `ACCESS_VIOLATION`（`nbo.xdl64` 偏移 `0xB097`），后续未复现。**未完成 .c4d 存盘实测** |
| C4D 解锁方式 | 在桌面终端手动运行一次 `c4dpy.exe` 并选定授权方式，完成首次许可初始化后，命令行通道即可用 |
| C4D 交换模块 | 启动日志确认加载 `gltf.xdl64`、`usd.module.xdl64`、`fbx.xdl64`，glTF / USD / FBX 导入通道存在 |
| Blender | **已装 4.0.0**，路径 `A:\design software\Blender4.0\blender.exe`；`.blend` 生成与预览渲染已实跑通过 |
| 已验证 | `run.py --selftest` 0 项失败；示例场景导出 GLB 结构校验 PASS；7 物体 / 631 顶点 / 800 三角面 / 4 材质 / 3 灯光；`scene.blend` 读回 12 对象 / 7 网格 / 6 材质 / 3 灯光 / 相机 / 根层级齐全 |
| 全自动解析 | `auto_scene.py` 对测试图产出 2 物体 + 地板 + 2 材质，`run.py` 导出 GLB 校验 PASS |
| 外部网格 | `.glb` 插槽实测：24 顶点 / 12 三角面替换 box，等比缩放到 2.0×0.72×0.24，来源标记 `glb:scene.glb#0` |

`.blend` 已在本机真实生成；`.c4d` 仍以构建脚本 + 配置 + 日志形式交付，需先完成一次 c4dpy 许可初始化，或在 C4D 的脚本管理器里执行。

## 边界与已知限制

- `KHR_lights_punctual` 无 area 光类型，area 会导出为 point 并产生一条告警。
- glTF 无背景色概念，`environment.background` 写进 `scenes[0].extras`，导入后需手动设置世界背景。
- glTF 灯光强度单位（candela / lux）与 C4D、Blender 的能量单位不同，原值存于 `extras`，导入后需按软件校准。
- OBJ 不含层级、相机、灯光，也不含地面（地面信息写注释行）。
- C4D 构建脚本里相机 / 灯光朝向用欧拉近似，精度低于 Blender 的 `to_track_quat`，导入后建议微调。
- `group` 在 C4D 里生成 Null、在 Blender 里生成 Empty。
- 所有运行时脚本保持纯 ASCII；中文只出现在 JSON、SKILL.md 与报告里，避免 C4D 内置 Python 按系统代码页读脚本时静默失效。
- `run.py` 会在 `scripts/` 目录写两份回退配置（`c4d_build_config.json` / `blender_build_config.json`）；多项目并行时后写覆盖先写，以 `--out` 目录里的配置为准。

## 目录

```
scripts/scene_lib.py        schema 校验、默认补全、几何生成、坐标数学、确定性自检
scripts/auto_scene.py       图片全自动解析 → scene.json（颜色量化 + 连通域 + 透视先验）
scripts/hunyuan3d.py        腾讯云混元生3D客户端（TC3 签名 / 提交 / 轮询 / 下载）
scripts/scene_to_3d.py      场景图按主体裁切 → 批量图生3D → 写回 scene.json
scripts/relief.py           2.5D 浮雕：生成颜色贴图与深度图
scripts/build_blender_relief.py  在 Blender 内构建浮雕板并渲染
scripts/image_probe.py      参考图客观像素量测
scripts/glb_import.py       读取外部 .glb 网格（纯标准库）
scripts/bake.py             参数化几何 / 外部网格 → 网格
scripts/export_gltf.py      glTF 2.0 / GLB 导出
scripts/export_obj.py       OBJ + MTL 导出
scripts/build_c4d.py        在 Cinema 4D 内运行，生成 .c4d
scripts/build_blender.py    在 Blender 内运行，生成 .blend（可附预览渲染）
scripts/run.py              一键编排 + GLB 结构校验 + 报告
references/scene-schema.md  完整字段表与视觉解析规则
references/backends.md      两套后端、坐标映射、故障排查
assets/scene.example.json   展台示例场景
```
