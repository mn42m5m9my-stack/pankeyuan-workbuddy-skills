# 导出后端与 DCC 原生工程

本文件记录四个输出后端各自的语义、使用的 API、已知差异和故障排查。`scripts/run.py` 负责编排，`build_report.json` 记录每次运行的实际结果。

## 1. glTF 2.0（主交付）

`export_gltf.py`，纯标准库，输出 `.glb`（默认）与可选 `.gltf` + `.bin`。

| 场景元素 | glTF 表达 |
|---|---|
| 层级 | `nodes[].children` + `scenes[0].nodes` 根节点列表 |
| 几何 | `meshes[].primitives`，POSITION / NORMAL / indices，三角面 `mode: 4` |
| 材质 | `pbrMetallicRoughness.baseColorFactor` / `metallicFactor` / `roughnessFactor` / `emissiveFactor` |
| 相机 | `cameras[0].perspective.yfov`，节点旋转由 `look_at_quat()` 计算 |
| 灯光 | `KHR_lights_punctual`，节点 `extensions.KHR_lights_punctual.light` |
| 背景 / 环境光 / 源图 | `scenes[0].extras`（glTF 标准没有背景字段） |
| 每物体置信度 / 包围盒 | `nodes[].extras` |

确定性约束：

- mesh 缓存键为 `(primitive, size, segments, material_index)`，不同材质不会共用 mesh。
- bufferView 4 字节对齐；索引按顶点数自动选 `UNSIGNED_SHORT` 或 `UNSIGNED_INT`。
- POSITION accessor 写 `min` / `max`。
- GLB 的 JSON chunk 用空格补齐 4 字节，BIN chunk 用零补齐；`buffer.byteLength` 是未补齐的原始数据长度，符合 glTF 2.0 规范。

`run.py:verify_glb()` 是确定性结构校验，检查：magic / version / 声明长度、chunk 边界、JSON 可解析、BIN 长度、accessor→bufferView 引用、mesh 的 POSITION / indices / material 索引、node 的 mesh / camera / children 索引、场景根节点非空。任何失败都会让 `run.py` 返回非零退出码。

### 已知限制

- `KHR_lights_punctual` 没有 area 类型，area 导出为 point 并写告警。
- 灯光强度原值存入 `extras`；glTF 的 candela / lux 与 C4D、Blender 的能量单位不同。
- glTF 不表达世界背景色，导入后需手动设置。

## 2. OBJ / MTL（兼容降级）

`export_obj.py`，把烘焙网格的世界坐标展开写入单个 OBJ。

- 层级被展平：`_world_point()` 沿 parent 链依次应用 scale → 四元数旋转 → translation。
- 每个物体一个 `o` / `g` / `usemtl` 分组。
- 相机、灯光、地面以 `#` 注释行记录，**不是几何**。
- MTL 由 `base_color` → `Kd`、`metallic` → `Ks`、`(1-roughness)*1000` → `Ns`、`alpha` → `d` 映射，是近似，不等价于 PBR。
- 法线写 `vn`，面用 `f v//vn` 形式。

适用场景：目标软件极旧、只需要几何、或需要人工检查顶点数据。

## 3. Cinema 4D 后端

`build_c4d.py` 在 C4D 内运行（c4dpy 或 GUI 的 Script Manager），读 `baked_scene.json`，生成并保存原生 `.c4d`。

### 使用的 API（只选长期稳定的）

| 用途 | API |
|---|---|
| 文档 | `c4d.documents.BaseDocument()`、`documents.SaveDocument(doc, path, flag, fmt)` |
| 网格 | `c4d.PolygonObject(n_points, n_polys)`、`SetPoint()`、`SetPolygon()`、`CPolygon(a,b,c,c)`、`Message(c4d.MSG_UPDATE)` |
| 空层级 | `c4d.BaseObject(c4d.Onull)` |
| 变换 | `SetRelPos` / `SetRelRot` / `SetRelScale`，缺失时回退 `SetAbs*` 并写告警 |
| 层级 | `doc.InsertObject(obj, parent)` |
| 材质 | `c4d.BaseMaterial(c4d.Mmaterial)`、`MATERIAL_COLOR_COLOR`、`obj.MakeTag(c4d.Ttexture)` + `tag.SetMaterial(mat)` |
| 相机 / 灯光 | `c4d.BaseObject(c4d.Ocamera / c4d.Olight)`，朝向用脚本内纯 math 的 `look_at_euler()` |
| GUI 可见 | `documents.InsertBaseDocument(doc)`（存在时调用） |

刻意**不使用**：各 primitive 的参数 ID（`PRIM_CUBE_LEN` 等）、版本相关节点材质 API。几何已由 `bake.py` 烘焙成顶点与三角面，C4D 侧只负责重建网格。

### 配置

```json
{
  "scene": "绝对路径/baked_scene.json",
  "out": "绝对路径/scene.c4d",
  "log": "绝对路径/c4d_build_log.json"
}
```

配置解析顺序：`sys.argv[1]` → 脚本同目录 `c4d_build_config.json`。`run.py` 会把配置同时写到输出目录和脚本目录，后者供 Script Manager 回退使用。

日志 JSON 含 `steps`、`errors`、`warnings`、`output`（路径、返回值、是否存在、字节数）。C4D GUI 的 stdout 不可见，因此**必须查日志而不是看控制台**。

### 本机实测记录（2026-11-09）

- 安装：两份，`A:\Program Files\Maxon Cinema 4D 2023`（开始菜单指向这份）与 `C:\Program Files\Maxon Cinema 4D 2023`，版本 2023.1.1 / build 2023.CL389492.48653。
- `Commandline.exe -help` 能打印完整启动信息到模块加载阶段，确认 `gltf.xdl64`、`usd.module.xdl64`、`fbx.xdl64`、`pythonvm.module.xdl64` 均已加载。
- `c4dpy.exe <脚本>` 的**真实阻塞点**是交互式许可方式选择，输出为：

  ```
  Error running authentication: No License Model defined [license_impl.cpp(145)]
  Enter the license method:
    1) Maxon App   2) Maxon Account   3) Maxon License Server   4) RLM   Q) Quit
  Please select:
  ```

- 通过管道传入 `1\n` 无效（进程仍挂起），说明该提示需要真实控制台 / TTY。
- 首次探测时另观察到一次 `nbo.xdl64` 偏移 `0xB097` 的 `ACCESS_VIOLATION`，后续多次运行未复现。两条记录都保留，不做取舍。
- 结论：当前 agent 会话**无法完成 .c4d 存盘实测**。软件安装本身完整，阻塞在许可初始化，与技能脚本无关。
- 解锁方式：在桌面终端手动运行一次 `c4dpy.exe`，在提示处选定实际授权方式（通常 `1` Maxon App），之后命令行通道可用。
- 未完成初始化时，GUI Script Manager 是首选通道：它复用已激活的图形界面许可，不经过这条命令行初始化。

### 故障排查

| 现象 | 处理 |
|---|---|
| 日志 `output.exists: false` | 检查 `out` 目录写权限与磁盘空间；确认 `FORMAT_C4DEXPORT` 常量存在（日志会记录回退） |
| 材质丢失 | 检查 `MakeTag(c4d.Ttexture)` 是否返回 None；旧版本 C4D 需改用 `c4d.BaseTag(c4d.Ttexture)` |
| 层级被压平 | C4D 版本没有 `SetRel*`，日志会有告警；改用绝对坐标或升级 C4D |
| 相机方向偏差 | `look_at_euler()` 是欧拉近似，在 C4D 里微调相机旋转即可 |
| c4dpy 崩溃 | 属于环境层问题；改用 GUI Script Manager，或把 `.glb` 直接导入 C4D |
| 没装 C4D | 直接交付 `.glb`，C4D 2023 已确认具备 glTF 导入模块 |

## 4. Blender 后端

`build_blender.py` 在 Blender 内运行，读 `baked_scene.json`，生成 `.blend` 并可附一张预览 PNG。

### 坐标处理

Blender 是 Z-up。脚本创建一个 `SceneRoot_Yup` 空物体，`rotation_euler.x = +90°`，把全部物体、灯光、相机挂到它下面。Y-up 局部坐标 `(x, y, z)` 经该旋转变成 Blender 世界 `(x, -z, y)`，与 glTF 导入 Blender 的结果一致。**不要再做逐点坐标换算**。

### 使用的 API

| 用途 | API |
|---|---|
| 网格 | `bpy.data.meshes.new()` + `from_pydata()` + `update()` |
| 物体 / 层级 | `bpy.data.objects.new()`、`collection.objects.link()`、`obj.parent` |
| 材质 | `use_nodes = True`，按类型取 `BSDF_PRINCIPLED` 节点，设 Base Color / Metallic / Roughness；节点缺失时回退 `diffuse_color` 并告警 |
| 灯光 | `bpy.data.lights.new(type=POINT/SUN/SPOT/AREA)`，`look_at_quat_yup()` 四元数定向 |
| 相机 | `bpy.data.cameras.new()`，`cd.angle`（失败回退 `lens` 换算），`look_at_quat_yup()` 定向，`scene.camera` |
| 世界 | `world.node_tree.nodes["Background"]` 的颜色与强度 |
| 保存 | `bpy.ops.wm.save_as_mainfile(filepath=...)` |
| 预览 | `bpy.ops.render.render(write_still=True)`，Eevee 优先，失败回退场景默认引擎；渲染失败只记 warning，不影响 `.blend` 有效性 |

### 两个必须避开的版本差异

**1. 相机 / 灯光定向不要用 `to_track_quat`**

相机和灯光都是 `SceneRoot_Yup`（绕 X 轴 +90°）的子物体。`Vector.to_track_quat('-Z','Y')` 按 **Z-up 世界**假设计算，在这个 Y-up 局部空间里会引入 180° 滚转：实测相机世界 up 向量变成 `(0, -0.018, -1.0)`，期望是 `(0, 0, 1)`，预览图上下颠倒、地面跑到画面顶部。

正确做法：在 Y-up 局部空间用 `look_at_quat_yup()`（与 `scene_lib.look_at_quat` 同一套数学）构造四元数，赋给 `rotation_quaternion` 并把 `rotation_mode` 设为 `QUATERNION`。修正后实测 up 为 `(0, 0.018, 1.0)`，构图正常。

**2. 材质节点不要按名字取**

`nodes.get("Principled BSDF")` 在 Blender 4.0 下取不到，会静默降级为 `diffuse_color`，表现为「材质颜色在但金属度、粗糙度全丢」。按类型取：

```python
bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
```

### 命令

```bash
blender -b --python build_blender.py -- blender_build_config.json
blender --python build_blender.py -- blender_build_config.json
```

`--` 之后的第一个参数被 `find_config()` 读取；没有参数时回退到脚本同目录 `blender_build_config.json`。

配置键：`scene`、`out`、`log`、`preview`（可选 PNG 路径）、`samples`（可选，默认 16）。

### 灯光单位

`lights[].energy` 原值直接写入 `bpy.types.Light.energy`。Blender 中 POINT / SPOT 单位是瓦特，SUN 是强度，AREA 是瓦特；C4D 又是另一套。因此场景里的 `energy` **只表达相对强弱**，跨软件必须重新校准，不要当物理量使用。

## 5. 跨机器部署

| 风险 | 处理 |
|---|---|
| 路径含中文 | 运行时脚本全部纯 ASCII；路径字符串通过 JSON 配置传入，不写进脚本源码 |
| C4D / Blender 装在非系统盘 | 配置文件里的路径由 `run.py` 写成绝对路径；换机器时改 `*_build_config.json` 即可 |
| 目标机器没装 3D 软件 | `.glb` / `.obj` 仍然完整可用，不依赖任何 DCC |
| 软件版本差异 | 构建脚本只用稳定 API；所有可选常量用 `getattr` / `try` 兜底并写日志告警 |
| 脚本未按预期执行 | 查 `c4d_build_log.json` / `blender_build_log.json`，不要依赖 GUI 控制台输出 |
| 并发任务 | `run.py` 会覆盖 `scripts/` 下的回退配置；并发时以各自输出目录的配置为准 |
| Blender 是否安装未知 | 当前机器未检出且注册表查询被安全策略拦截，标记待核实；Pro 版提供运行时自动探测 |

## 6. 外部图生 3D 服务（可选插槽，未内置）

本技能不调用任何第三方 API。若需要把 AI 生成的网格替换进场景，接入点是 `baked_scene.json` 的 `objects[].vertices` / `faces` / `normals`：把服务返回的网格写进对应物体，其余字段（变换、材质、层级、灯光、相机）保持不变，再由各后端消费。凭据、费用、结果可控性由调用方负责，本技能不做默认假设。
