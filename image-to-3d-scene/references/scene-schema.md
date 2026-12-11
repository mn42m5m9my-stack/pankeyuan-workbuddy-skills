# scene.json 完整规范（i3d-scene/1.0）

本文件是写 `scene.json` 时的唯一依据。`scripts/scene_lib.py:normalize_scene()` 是同一规范的可执行版本：校验、钳制、补默认值全部由它决定，任何文档与代码不一致时以代码为准并修正文档。

## 1. 坐标、单位、方向

| 约定 | 值 |
|---|---|
| 坐标系 | 右手系，Y 轴向上 |
| 长度单位 | 米（m） |
| 相机 / 灯光视向 | 本地 -Z |
| 旋转 | `rotation_deg`，角度制，顺序 X → Y → Z |
| `size` | 物体局部包围盒 `[宽 X, 高 Y, 深 Z]`，米 |
| `position` | 相对父节点的局部平移；`parent: null` 时为世界平移 |
| `screen_box` | 归一化 `[x1, y1, x2, y2]`，0–1，原点在参考图左上角 |
| `depth` | 0（近）→ 1（远）的相对层级，仅用于遮挡排序 |

glTF 与 Cinema 4D 都是 Y-up，直接对齐。Blender 是 Z-up，由构建脚本的根空物体统一转换。

## 2. 顶层字段

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `schema` | string | 否 | 强制写为 `i3d-scene/1.0` | 输入值会被覆盖 |
| `meta` | object | 否 | 见下 | 元数据 |
| `photo` | object | 否 | `{}` | 参考图客观量测结果 |
| `camera` | object | 否 | 默认相机 | 相机 |
| `environment` | object | 否 | 默认环境 | 背景 / 环境光 / 地面 |
| `materials` | array | 否 | 一个默认材质 | 材质表 |
| `objects` | array | 否 | `[]` | 物体表 |
| `lights` | array | 否 | `[]` | 灯光表 |

### meta

| 字段 | 默认 | 说明 |
|---|---|---|
| `name` | `Untitled scene` | 场景名，写进 glTF scene.name 与报告 |
| `source_image` | `""` | 参考图相对或绝对路径；仅记录，不自动读取 |
| `unit` | `m` | 非 `m` 时产生告警，数值仍按米解释 |
| `notes` | — | 自由文本。**必须写明尺寸锚点与哪些值是估计** |

### photo（由 `image_probe.py` 生成或视觉分析填写）

| 字段 | 类型 | 说明 |
|---|---|---|
| `width` / `height` | int | 像素尺寸，量测值 |
| `aspect` | float | 宽高比，写入 glTF 相机 `aspectRatio` |
| `palette` | array | `[{hex, share}]`，量化主色，量测值 |
| `mean_luma` / `luma_stddev` | float | 0–1，量测值 |
| `luma_grid` | 12×8 int | 亮度网格，量测值 |
| `light_hint` | object | `{direction, confidence, method}`，亮度梯度启发式，**置信度上限 0.45** |
| `horizon_hint` | object | `{normalized_y, confidence, method}`，水平边缘启发式，置信度 0.2 |
| `confidence` | float | 0–1；纯像素量测时填 0.0（不代表几何置信度） |
| `method` | string | 量测方法说明 |

`light_hint` 与 `horizon_hint` 都是启发式，不得当作实测光向 / 实测地平线使用。

### camera

| 字段 | 默认 | 范围 |
|---|---|---|
| `position` | `[0, 1.6, 6]` | 三维向量 |
| `target` | `[0, 1, 0]` | 三维向量 |
| `fov_deg` | `45` | 5–140，超范围钳制并告警 |
| `up` | `[0, 1, 0]` | 三维向量 |

### environment

| 字段 | 默认 | 说明 |
|---|---|---|
| `background` | `#20242c` | glTF 无背景概念，写入 `scenes[0].extras.background` |
| `ambient` | `0.35` | 0–2，写入 extras；Blender 后端用于世界 Background 强度 |
| `floor.enabled` | `true` | glTF 导出一块 20×20 m 地面；OBJ 只写注释不导出几何 |
| `floor.color` | `#8a8a86` | 地面颜色 |
| `floor.roughness` | `0.85` | 0–1 |

### materials[i]

| 字段 | 默认 | 范围 / 说明 |
|---|---|---|
| `id` | `mat_NN` | 唯一，重复会被改名并报错 |
| `name` | `Default` | 显示名 |
| `base_color` | `#cccccc` | `#rgb` 或 `#rrggbb`，非法值回退为灰色 0.8 |
| `metallic` | `0.0` | 0–1 |
| `roughness` | `0.7` | 0–1 |
| `emissive` | `#000000` | 自发光色 |
| `alpha` | `1.0` | 0–1；<1 时 glTF 使用 `BLEND` 模式 |

### objects[i]

| 字段 | 默认 | 说明 |
|---|---|---|
| `id` | `obj_NN` | 唯一；重复会改名并报错 |
| `name` | 同 id | 物体名，写进 DCC 层级 |
| `parent` | `null` | 另一个 object 的 `id`；不存在则报错并脱钩；环会报错并断开 |
| `primitive` | `box` | `box` / `plane` / `cylinder` / `sphere` / `cone` / `torus` / `pyramid` / `group` |
| `size` | `[1,1,1]` | 每轴 0.001–1000 m，超范围钳制并报错 |
| `position` | `[0,0,0]` | 局部平移 |
| `rotation_deg` | `[0,0,0]` | 角度制 |
| `scale` | `[1,1,1]` | 局部缩放 |
| `material` | 第一个材质 | 必须存在于 `materials`，否则报错并回退 |
| `segments` | `16` | 3–96，控制曲面细分；box / plane / pyramid 不使用 |
| `screen_box` | 可选 | 4 个 0–1 数；格式错误报错并丢弃；退化框告警 |
| `depth` | `0.5` | 0–1 |
| `confidence` | `0.5` | 0–1，**必须显式填写** |

`group` 不产生网格，在 C4D 生成 Null、Blender 生成 Empty、glTF 生成无 mesh 的 node。

#### objects[i].source（可选，外部网格插槽）

用外部 `.glb` 网格替换参数化几何，几何精度由外部生成器负责：

| 字段 | 默认 | 说明 |
|---|---|---|
| `type` | — | 目前只支持 `"glb"` |
| `path` | — | `.glb` 路径；相对路径按执行时工作目录解析 |
| `mesh` | `0` | 使用文件里的第几个 mesh |
| `preserve_aspect` | `true` | 等比缩放到 `size`；`false` 才允许非等比拉伸 |

行为：`bake.py` 读取 POSITION 与索引，按 bbox 等比缩放到 `size` 并居中，重建顶点法线。文件缺失、不是 GLB、无 POSITION 时**回退到 `primitive`** 并在 `baked_scene.json` 的 `bake_warnings` 里记录原因，不会中断整批导出。

```json
"source": {"type": "glb", "path": "assets/chair.glb", "mesh": 0, "preserve_aspect": true}
```

### lights[i]

| 字段 | 默认 | 说明 |
|---|---|---|
| `id` / `name` | `light_NN` | 标识与显示名 |
| `type` | `point` | `point` / `directional` / `spot` / `area` |
| `position` | `[3,4,3]` | 位置 |
| `target` | `[0,0,0]` | 照射目标，用于计算朝向 |
| `color` | `#ffffff` | 光色 |
| `energy` | `500` | 0–100000，相对值，跨软件单位不一致 |
| `size` | `[1,1]` | area 光尺寸；当前后端仅记录，不生成面光源几何 |

## 3. 校验器行为（`normalize_scene`）

纯函数，输入任意 JSON，返回 `(scene, errors, warnings)`，**不抛异常**。

- 类型错误：报错并回退到默认值 / 丢弃该字段。
- 数值越界：报错并钳制到合法区间；`fov_deg` 上限 140。
- 引用不完整：材质、父节点、重复 id 全部报错并自动修复，保证下游不会拿到悬空引用。
- 父节点成环：报错并断开该环。
- 空物体表 / 空灯光表：产生告警，仍允许导出。
- `objects[].confidence` 的均值写入 `build_report.json` 的 `stats.avg_confidence`。

`run.py --selftest` 覆盖：空场景归一、非法 primitive、缺失材质、重复 id、fov 钳制、非法灯光类型、7 种几何的顶点/法线/索引有效性、有限坐标、四元数归一、坐标往返、颜色解析、look-at 归一。

## 4. 从图片写 scene.json 的操作清单

1. **量测**：`image_probe.py 参考图.jpg --out photo.json`。把结果合入 `photo`。
2. **定锚**：在 `meta.notes` 写一个有常识尺度的锚点物体及其估计尺寸，例如「接待台按常见 1.0 m 高作锚」。所有其他尺寸按像素比例推导，标注为估计。
3. **枚举**：按画面区域从上到下、从大到小列出可见物体。每个给 `screen_box`（用归一化坐标，允许粗略）和 `confidence`。
4. **归层**：判断依附关系，填 `parent`。灯箱贴墙、展品在展柜上、门在墙上，都应父子化。
5. **近似几何**：优先 `box`；圆柱物体用 `cylinder`；锥 / 球 / 环按形状选。复杂自由形体用 `group` + 低 `confidence` 占位，不伪造网格。
6. **材质**：从 `photo.palette` 取色，给中性命名；金属 / 玻璃按视觉判断给 `metallic` 与 `roughness`。
7. **相机**：按画面透视给 `position` / `target` / `fov_deg`。正面弱透视用 35–45°，强广角用 60° 以上。
8. **灯光**：按高光与投影方向给 1 主光 + 1 补光 + 可选轮廓光。`energy` 只表示相对强弱。
9. **自检**：`run.py --selftest`，再 `run.py scene.json --out ...`，检查 `build_report.json` 的 `validation_errors` 与 `verification.glb`。

## 5. 置信度分级

| 区间 | 含义 | 处理方式 |
|---|---|---|
| 0.8–1.0 | 轮廓清晰、尺寸有锚、材质可辨 | 可作为交付主体 |
| 0.5–0.8 | 轮廓可辨，尺寸或材质有推断成分 | 标注为估计 |
| 0.0–0.5 | 被遮挡、极小、仅能猜测类别 | 用 `group` 占位，不生成具体网格 |

`avg_confidence < 0.5` 时，结果只作布局参考，不得作为尺寸依据提交。

## 6. 常见错误

| 现象 | 原因 | 处理 |
|---|---|---|
| 全部物体堆在原点 | `position` 全填 `[0,0,0]`，只用 `size` 表达差异 | 按画面位置填局部坐标 |
| 子物体飞到别处 | 填了 `parent` 却给世界坐标 | `position` 改为相对父节点 |
| glTF 里材质串色 | 早期版本 mesh 复用时材质被覆盖 | 当前导出把材质索引纳入 mesh 缓存键，不会串色 |
| 导入后场景整体躺倒 | 手工把 Y-up 数据逐点转成 Z-up | Blender 后端用根空物体统一转换，不要额外换算 |
| 灯光过曝或全黑 | `energy` 直接当瓦特或流明使用 | 按目标 DCC 校准，见 `backends.md` |
