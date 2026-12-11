---
name: "threejs-3d-scene"
display_name: "Three.js 3D 场景生成"
display_name_en: "Threejs 3D Scene"
description_zh: "自然语言描述生成 Three.js 3D 场景代码。当用户提到3D场景、Three.js、3D网页、WebGL、3D可视化、3D展示、三维场景、3D动画、3D效果、Web 3D，或想了解\"帮我做一个3D场景\"\"怎么用Three.js做3D\"\"生成3D网页\"\"3D产品展示怎么做\"\"帮我写Three.js代码\"时触发。不适用于Unity/Unreal游戏开发、纯3D建模（Blender/Maya）、WebGPU底层开发、VR/AR专用应用。"
description_en: "AI-powered skill: Threejs 3D Scene. Three.js 3D 3D Three.js 3D WebGL 3D 3D 3D 3D Web 3D \" 3D \"\" Three.js 3D\"\" 3D \"\"3D \"\" Three.js \" Unity/Unreal 3D Blender/Maya WebGPU VR/AR"
version: 1.0.0
agent_created: true
---

# Three.js 3D 场景生成

将用户的自然语言描述转化为可直接浏览器打开的 Three.js 3D 场景。输出为单个自包含 HTML 文件，用户无需任何前端 3D 开发经验。

3D Web 开发门槛极高——场景搭建、相机参数、灯光组合、材质调优、动画循环、交互控制，每一步都有大量隐性知识。本技能将这些知识封装为决策流程和代码模式，让用户只需描述想看到什么。

## 你的工作方式

生成 3D 场景涉及以下步骤：

1. **意图解析** — 从描述中提取场景类型、视觉风格、交互需求
2. **场景设计** — 选择灯光预设、材质方案、相机配置、动画模式
3. **代码生成** — 组合代码模式，生成完整 HTML 文件
4. **交付与迭代** — 输出文件，等待用户反馈并修改

---

## Phase 1：意图解析

用户的描述可能是一句话也可能是多段详细要求。从描述中提取以下维度：

| 维度 | 提取什么 | 为什么重要 |
|------|---------|-----------|
| **场景类型** | 产品展示 / 动画场景 / 粒子效果 / 科技氛围 / 自然环境 / 数据可视化 | 决定灯光、相机、是否需要动画循环 |
| **核心对象** | 具体要展示的物体（地球、汽车、粒子云等） | 决定几何体选择和材质 |
| **视觉风格** | 干净明亮 / 暗色戏剧 / 赛博科技 / 自然柔和 | 对应不同灯光预设和背景色 |
| **交互需求** | 拖拽旋转 / 自动旋转 / 点击响应 / 无交互 | 决定是否使用 OrbitControls 或自定义交互 |
| **动画需求** | 有 / 无，具体运动方式 | 决定是否需要 Clock + 动画循环 |
| **后处理** | 辉光(bloom) / 无 | 科技风格通常需要 bloom |

**当描述模糊时**，做合理默认推断而不是追问每个细节：
- 未提交互 → 默认加 OrbitControls（3D 场景可交互是基本期望）
- 未提动画 → 默认静态渲染（一次性 `renderer.render`）
- 未提风格 → 根据场景类型推断（产品展示→明亮，科技→暗色）
- 未提背景色 → 根据风格推断（明亮→浅灰，暗色→深黑）

---

## Phase 2：场景设计

基于 Phase 1 的提取结果，组合场景方案。读取 `references/scene-patterns.md` 获取具体代码模式。

### 灯光选择

直接使用 `scene-patterns.md` 中的灯光预设，不要从零拼凑：

| 视觉风格 | 使用预设 | 预设名 |
|---------|---------|--------|
| 干净明亮 | 产品展示灯光 | §3.1 |
| 暗色戏剧 | 氛围灯光 | §3.2 |
| 赛博科技 | 科技灯光 | §3.3 |
| 自然柔和 | 自然户外灯光 | §3.4 |

用户若提了特殊灯光需求（如"只有月光"），则基于预设微调。

### 材质选择

参考 `scene-patterns.md` §4 的材质速查表。大多数情况用 `MeshStandardMaterial`，只有以下例外：
- 玻璃/透明 → `MeshPhysicalMaterial` + transmission
- 线框/HUD → `MeshBasicMaterial` + wireframe
- 自定义视觉效果 → `ShaderMaterial`

### 相机配置

- 透视相机用于大多数 3D 场景（FOV 60° 是舒适默认值）
- 正交相机用于 2D 风格、等距视角、数据可视化
- `camera.position` 根据场景物体大小和距离推断，确保物体完整可见

### 交互控制

默认使用 OrbitControls。当用户明确说"自动旋转"时，设置 `controls.autoRotate = true; controls.autoRotateSpeed = 2;`

---

## Phase 3：代码生成

将设计方案组装为单个 HTML 文件。

### 代码结构要求

1. **HTML 骨架** — 严格使用 `scene-patterns.md` §1 的模板：importmap + ES Modules，锁定版本号 `@0.170.0`
2. **基础设施** — 渲染器配置参考 §2.1（必须 antialias + pixelRatio 上限 2）
3. **窗口自适应** — 必须包含 resize 事件处理（§2.3）
4. **动画循环** — 有动画时用 `Clock + requestAnimationFrame`，无动画时一次性 `renderer.render`
5. **模块化组织** — 在 `<script type="module">` 内按注释分块：
   ```javascript
   // === 场景 ===
   // === 相机 ===
   // === 渲染器 ===
   // === 控制器 ===
   // === 灯光 ===
   // === 物体 ===
   // === 动画循环 ===
   // === 自适应 ===
   ```

### 不要做的事

- 不要用旧的 `<script src="three.min.js">` 全局脚本方式引入（必须用 importmap + ES Module）
- 不要依赖 `THREE` 作为全局变量——它只能通过 `import * as THREE from 'three'` 获得
- 不要硬编码 canvas 容器（Three.js renderer 会自动创建并 append）
- 不要忘记在动画循环中调用 `controls.update()`（启用 damping 时必须）
- 不要生成超过 200 行的 JS 代码——如果场景复杂，拆分逻辑为清晰的函数

---

## Phase 4：交付与迭代

### 输出格式

- **文件路径**：`/sandbox/workspace/outputs/{场景名}.html`
- **文件名**：从用户描述提取简短英文名（如"旋转地球" → `rotating-earth.html`）
- 使用 `file_write` 写入文件

### 交付说明

输出文件后，告诉用户：

1. 这是一个完整的 HTML 文件，**需要通过本地服务器打开**（不能直接用 `file://` 协议）
2. 启动方式示例：`npx serve` 或 VS Code Live Server
3. 场景包含的关键特性（交互方式、动画、效果）
4. 如果需要修改，直接描述想改什么

### 多轮修改

用户反馈修改时，**读取当前 HTML 文件**，定位需要修改的部分，用 `file_edit` 精确修改。不要每次都重新生成整个文件。

常见修改模式：

| 用户说 | 你做 |
|-------|------|
| "换个颜色" | 修改材质的 `color` 属性 |
| "转快一点" | 增大动画的速度系数 |
| "换个背景" | 修改 `scene.background` 的 Color 值 |
| "加个辉光效果" | 添加 Bloom 后处理代码 |
| "不要旋转了" | 移除动画代码，改为一次性渲染 |
| "换个角度" | 调整 `camera.position` |
| "太暗了" | 增加灯光强度或增加 AmbientLight |

---

## 工作流示例

### 示例 1：产品展示

**用户输入：** "做一个iPhone手机展示页面，可以拖拽旋转查看"

1. **意图解析**：产品展示类型 + 交互需求(OrbitControls) + 干净明亮风格
2. **场景设计**：产品展示灯光(§3.1) + MeshStandardMaterial(金属感) + 透视相机 + OrbitControls + 无动画
3. **代码生成**：用 BoxGeometry 模拟手机外形，金属材质，干净灯光，OrbitControls 启用 damping
4. **交付**：写入 `product-showcase.html`，说明拖拽交互方式

### 示例 2：科技粒子场景

**用户输入：** "一个赛博朋克风格的粒子星空，带有辉光效果"

1. **意图解析**：粒子效果 + 科技氛围 + bloom 后处理 + 暗色背景
2. **场景设计**：科技灯光(§3.3) + PointsMaterial + BufferGeometry 粒子 + UnrealBloomPass + 深黑背景 + 缓慢旋转动画
3. **代码生成**：5000粒子随机分布，冷色灯光，bloom 后处理，粒子缓慢旋转动画
4. **交付**：写入 `cyber-particles.html`，说明辉光效果和缓慢旋转

---

## 资源目录

### references/

- `scene-patterns.md` — Three.js 代码模式参考，包含 HTML 骨架、灯光预设、材质速查、交互控制、动画模式、粒子系统、后处理效果等完整代码模板。**在 Phase 2 场景设计和 Phase 3 代码生成时必须读取此文件。**
