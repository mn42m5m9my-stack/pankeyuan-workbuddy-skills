# Three.js 场景代码模式参考

本文件供 Agent 按需加载，包含生成 Three.js 3D 场景时的代码模式和模板。

---

## 1. HTML 骨架（所有场景通用）

每个输出都是单个 HTML 文件，使用 importmap + ES Modules：

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{场景名称}</title>
  <style>
    body { margin: 0; overflow: hidden; }
    canvas { display: block; }
  </style>
  <script type="importmap">
  {
    "imports": {
      "three": "https://unpkg.com/three@0.170.0/build/three.module.js",
      "three/addons/": "https://unpkg.com/three@0.170.0/examples/jsm/"
    }
  }
  </script>
</head>
<body>
<script type="module">
  import * as THREE from 'three';
  // ... 场景代码
</script>
</body>
</html>
```

**要点：**
- 始终锁定 Three.js 版本号（如 `@0.170.0`），不要用 `@latest`
- importmap 中必须同时配置 `"three"` 和 `"three/addons/"`
- `<script type="module">` 内使用 ES Module 语法

---

## 2. 场景基础设施

### 2.1 渲染器（最佳实践配置）

```javascript
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2)); // 性能保护：上限2x
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.0;
renderer.outputColorSpace = THREE.SRGBColorSpace;
document.body.appendChild(renderer.domElement);
```

### 2.2 相机

```javascript
// 透视相机（最常用）
const camera = new THREE.PerspectiveCamera(
  60,                                      // FOV — 60° 是舒适默认值
  window.innerWidth / window.innerHeight,  // 宽高比
  0.1,                                     // 近裁剪面
  1000                                     // 远裁剪面
);
camera.position.set(0, 2, 5);              // 略高于地面的观察位

// 正交相机（2D风格 / CAD / 等距视角）
const frustumSize = 10;
const aspect = window.innerWidth / window.innerHeight;
const camera = new THREE.OrthographicCamera(
  frustumSize * aspect / -2, frustumSize * aspect / 2,
  frustumSize / 2, frustumSize / -2, 0.1, 1000
);
```

### 2.3 窗口自适应

```javascript
window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
});
```

---

## 3. 灯光预设

根据场景氛围选择，不要每次都从零搭配。

### 3.1 产品展示（明亮干净）

```javascript
scene.add(new THREE.AmbientLight(0xffffff, 0.6));
const keyLight = new THREE.DirectionalLight(0xffffff, 1.2);
keyLight.position.set(5, 8, 5);
scene.add(keyLight);
const fillLight = new THREE.DirectionalLight(0xffffff, 0.4);
fillLight.position.set(-5, 3, -5);
scene.add(fillLight);
```

### 3.2 氛围场景（暖色戏剧感）

```javascript
scene.add(new THREE.AmbientLight(0x221100, 0.3));
const pointLight = new THREE.PointLight(0xff6633, 2, 50);
pointLight.position.set(0, 3, 0);
scene.add(pointLight);
const spotLight = new THREE.SpotLight(0xffaa44, 1.5, 30, Math.PI / 6);
spotLight.position.set(5, 10, 0);
scene.add(spotLight);
```

### 3.3 科技/赛博（冷色高对比）

```javascript
scene.add(new THREE.AmbientLight(0x111133, 0.4));
const dirLight = new THREE.DirectionalLight(0x4488ff, 1.0);
dirLight.position.set(0, 5, 5);
scene.add(dirLight);
const rimLight = new THREE.PointLight(0x00ffff, 1.5, 20);
rimLight.position.set(-3, 2, -3);
scene.add(rimLight);
```

### 3.4 自然户外

```javascript
scene.add(new THREE.HemisphereLight(0x87ceeb, 0x362907, 0.6)); // 天空/地面
const sunLight = new THREE.DirectionalLight(0xffeedd, 1.0);
sunLight.position.set(10, 20, 10);
sunLight.castShadow = true;
scene.add(sunLight);
```

---

## 4. 常用材质速查

| 材质 | 适用场景 | 关键参数 |
|------|---------|---------|
| `MeshStandardMaterial` | 通用 PBR，大多数场景首选 | `metalness`, `roughness`, `color` |
| `MeshPhysicalMaterial` | 高级 PBR（玻璃、透明、清漆） | + `transmission`, `thickness`, `clearcoat` |
| `MeshBasicMaterial` | 不受光照影响（线框、HUD） | `wireframe`, `color` |
| `MeshPhongMaterial` | 低开销光泽表面 | `shininess`, `specular` |
| `ShaderMaterial` | 自定义着色器 | `vertexShader`, `fragmentShader` |

### 玻璃效果示例

```javascript
new THREE.MeshPhysicalMaterial({
  color: 0xffffff,
  metalness: 0,
  roughness: 0,
  transmission: 1.0,    // 透光率
  thickness: 0.5,       // 厚度影响折射
  ior: 1.5,             // 折射率
})
```

### 金属效果示例

```javascript
new THREE.MeshStandardMaterial({
  color: 0xcccccc,
  metalness: 0.9,
  roughness: 0.2,
})
```

---

## 5. 交互控制

### OrbitControls（默认推荐，支持拖拽旋转/缩放/平移）

```javascript
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;       // 惯性阻尼，交互更丝滑
controls.dampingFactor = 0.05;
controls.target.set(0, 0, 0);        // 看向的目标点
controls.minDistance = 2;             // 最近缩放距离
controls.maxDistance = 50;            // 最远缩放距离
controls.maxPolarAngle = Math.PI / 2; // 限制不能翻到地面下

// 在动画循环中必须调用
function animate() {
  requestAnimationFrame(animate);
  controls.update();  // ← 关键！启用 damping 时必须
  renderer.render(scene, camera);
}
```

---

## 6. 动画模式

### 6.1 基础旋转动画

```javascript
const clock = new THREE.Clock();
function animate() {
  requestAnimationFrame(animate);
  const t = clock.getElapsedTime();
  mesh.rotation.y = t * 0.5;
  renderer.render(scene, camera);
}
animate();
```

### 6.2 弹性浮动

```javascript
const t = clock.getElapsedTime();
mesh.position.y = 1 + Math.sin(t * 2) * 0.3;
mesh.rotation.y = t * 0.5;
```

### 6.3 轨道运动

```javascript
const t = clock.getElapsedTime();
const radius = 3;
mesh.position.x = Math.cos(t) * radius;
mesh.position.z = Math.sin(t) * radius;
mesh.lookAt(0, 0, 0); // 始终朝向中心
```

---

## 7. 粒子系统

### 基础粒子

```javascript
const count = 5000;
const positions = new Float32Array(count * 3);
for (let i = 0; i < count; i++) {
  positions[i * 3]     = (Math.random() - 0.5) * 20;
  positions[i * 3 + 1] = (Math.random() - 0.5) * 20;
  positions[i * 3 + 2] = (Math.random() - 0.5) * 20;
}
const geometry = new THREE.BufferGeometry();
geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));

const material = new THREE.PointsMaterial({
  size: 0.05,
  color: 0xffffff,
  sizeAttenuation: true,
  transparent: true,
  opacity: 0.8,
});
const particles = new THREE.Points(geometry, material);
scene.add(particles);
```

### 粒子动画（缓慢旋转）

```javascript
function animate() {
  requestAnimationFrame(animate);
  particles.rotation.y += 0.001;
  renderer.render(scene, camera);
}
```

---

## 8. 后处理效果

### Bloom（辉光 — 科技感必备）

```javascript
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
composer.addPass(new UnrealBloomPass(
  new THREE.Vector2(window.innerWidth, window.innerHeight),
  0.5,   // 强度
  0.4,   // 半径
  0.85   // 阈值
));
composer.addPass(new OutputPass());

// resize 时也要更新 composer
window.addEventListener('resize', () => {
  // ... renderer resize ...
  composer.setSize(window.innerWidth, window.innerHeight);
});

// 用 composer.render() 替换 renderer.render()
function animate() {
  requestAnimationFrame(animate);
  composer.render();  // ← 不再用 renderer.render()
}
```

---

## 9. 模型加载

### GLTF/GLB 模型

```javascript
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const loader = new GLTFLoader();
loader.load('model.glb', (gltf) => {
  const model = gltf.scene;
  model.scale.set(1, 1, 1);
  model.position.set(0, 0, 0);
  scene.add(model);
}, undefined, (error) => {
  console.error('模型加载失败:', error);
});
```

---

## 10. 雾效

```javascript
// 线性雾 — 逐渐消失
scene.fog = new THREE.Fog(0x111111, 10, 50);

// 指数雾 — 更自然的衰减
scene.fog = new THREE.FogExp2(0x111111, 0.03);
```

---

## 11. 阴影

```javascript
// 渲染器开启阴影
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;

// 光源投射阴影
directionalLight.castShadow = true;
directionalLight.shadow.mapSize.set(2048, 2048);

// 物体参与阴影
mesh.castShadow = true;     // 投射阴影
floor.receiveShadow = true; // 接收阴影
```

---

## 12. 场景类型决策速查

| 用户描述关键词 | 推荐场景类型 | 关键组件 |
|---------------|-------------|---------|
| 展示、产品、查看 | 产品展示 | OrbitControls + 干净灯光 + 阴影 |
| 旋转、动画、运动 | 动画场景 | Clock + 动画循环 + 粒子 |
| 粒子、星空、烟花 | 粒子系统 | PointsMaterial + BufferGeometry |
| 科技、赛博、霓虹 | 科技氛围 | Bloom后处理 + 冷色灯光 + 发光材质 |
| 地形、户外、天空 | 自然环境 | HemisphereLight + 雾效 + 大尺度场景 |
| 模型、GLTF、人物 | 模型加载 | GLTFLoader + 适当的灯光和相机 |
| 数据、图表、可视化 | 数据可视化 | 正交/透视相机 + 几何体组合 + 交互 |
