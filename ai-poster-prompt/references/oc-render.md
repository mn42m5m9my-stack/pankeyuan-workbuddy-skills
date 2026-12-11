# OC 渲染卷（Octane Render）

> 本卷管"看起来是 3D 渲染出来的"海报：材质通透、光有物理逻辑、有倒影和体积。
> 关键认知：OC 风不是"写实风"，不是"加个 3D 就行"。它模拟的是**渲染引擎 + 材质参数 + 灯光配置 + 相机**四件事。只堆 "3d render, octane" 这类词，出来的是塑料玩具。

---

## 一、四层参数结构（顺序即优先级）

```
L1 渲染器与画质 → L2 材质（带数值）→ L3 灯光配置 → L4 相机
```

| 层 | 必写项 | 漏了会怎样 |
|---|---|---|
| L1 渲染器 | 引擎名 + 光追 + 噪点水平 + 输出规格 | 出来像游戏截图或 C4D 默认渲染 |
| L2 材质 | 材质名 + 物理参数（粗糙度/透射/IOR/各向异性） | 塑料感，这是本风格第一大翻车 |
| L3 灯光 | 主光位置角度 + 补光 + 轮廓光 + 光比 | 平光、无体积、无倒影 |
| L4 相机 | 焦段 + 光圈 + 焦点落点 | 全图均匀清晰，没有商业渲染的呼吸感 |

**不要写**：`beautiful, stunning, high quality, masterpiece`——OC 风靠参数说话，形容词在这条线上是 0 产出。

---

## 二、材质参数速查表

数值按 Octane / Principled BSDF 通用口径。写进提示词时用英文短语，括号内是中文理解。

| 材质 | 关键参数 | 可粘贴片段 |
|---|---|---|
| **透明玻璃** | transmission 1.0 / IOR 1.5 / roughness 0.02 | `clear glass, transmission 1.0, IOR 1.5, near-zero roughness, crisp caustics pooling on the floor, thin cool-green edge tint` |
| **磨砂玻璃** | roughness 0.3–0.4 | `frosted glass, roughness 0.35, soft diffused transmission, milky core, no sharp caustics` |
| **有色亚克力** | transmission 0.85 / 有色 | `saturated acrylic, transmission 0.85, glowing colored edges, glossy surface, internal color depth` |
| **拉丝金属** | anisotropy 0.7 / roughness 0.25 | `brushed aluminium, anisotropic 0.7, highlights stretched along one axis, roughness 0.25` |
| **镜面铬** | metallic 1.0 / roughness 0.05 | `polished chrome, metallic 1.0, roughness 0.05, crisp environment reflections, thin bright edge highlights` |
| **磨砂金属** | roughness 0.5 | `matte anodised metal, roughness 0.5, soft broad highlights, no mirror reflection` |
| **陶瓷** | clearcoat + 弱 SSS | `glossy white ceramic, thin clearcoat, subtle subsurface warmth at the edges, soft highlight rolloff` |
| **液体** | IOR 1.33 / 高光泽 | `viscous liquid, IOR 1.33, strong surface tension, refracted highlights, droplets frozen mid-air` |
| **凝胶 / 果冻** | SSS 强 + transmission 0.7 | `translucent gel, transmission 0.7, strong subsurface scattering, soft internal glow, wobbly silhouette` |
| **大理石** | 弱 SSS + 纹理 | `white marble, grey veining, subtle subsurface scattering, polished surface with soft reflections` |
| **磨砂塑料** | roughness 0.45 | `matte plastic, roughness 0.45, soft even highlight, no specular hotspots` |

**通用铁律**：任何材质都必须写**粗糙度**。不写粗糙度 = 默认光滑 = 塑料感。这是 OC 风第一翻车原因。

---

## 三、灯光三套配置（选一套，别混）

**① 棚拍三点光（最稳，产品/单体用）**
```
large softbox key light from upper left at 45 degrees, white bounce fill from the right at 
half intensity, thin cool rim light separating the subject from the background, 
key-to-fill ratio about 3:1
```
特点：干净、商业化、有体积但不戏剧。

**② 环境 HDRI（场景感、玻璃反射用）**
```
studio HDRI environment with large overhead soft boxes and dark panels, 
reflections visible in the glass surfaces, ambient occlusion in the crevices
```
特点：反射里有内容，玻璃才像玻璃。**只打灯不给环境，玻璃反射是空的**。

**③ 硬光戏剧（大促、发布会有冲击力）**
```
single bare strobe from the rear right at 120 degrees, hard-edged shadow thrown forward, 
deep falloff into darkness on the left, thin bright specular streaks on the edges
```
特点：强对比、有态度，但只适合做一两个爆点，不适合整张海报。

---

## 四、三种版式模板（可直接粘贴改占位）

### 4.1 单体悬浮（产品主视觉 · 竖版最常用）

```
A vertical 3:4 poster key visual rendered in Octane. The upper third is a clean deep-navy 
gradient field, completely unbroken and empty, reserved for the headline — no text, no props, 
no graphic elements entering this area.

In the lower two thirds, a single hero object: [产品/几何体描述], floating at a slight 
15-degree tilt, occupying about 45% of the frame width, intentionally cut by the right 
frame edge.

Materials: [从 §二 取一段，可叠两种].
Lighting: large softbox key from upper left at 45 degrees, white bounce fill from the right, 
thin cool cyan rim light separating the object from the backdrop, soft contact shadow falling 
below onto an invisible plane.
Background: deep navy seamless studio backdrop with a subtle vignette, nothing else in frame.
Camera: 85mm lens at f/5.6, critical focus on the hero object, gentle falloff toward the edges.
Render: Octane, path-traced, low noise, physically accurate material response, subtle bloom 
on highlights, clean caustics, 8k.
```

### 4.2 几何阵列（科技 KV · 横版）

```
A horizontal 16:9 key visual. Five frosted glass monoliths of different heights stand on a 
polished dark floor in one-point perspective, receding toward a soft light source at the 
vanishing point. The tallest monolith sits off-center to the right, occupying 30% of frame 
height. Each slab: [磨砂玻璃片段]. Floor: polished dark stone with soft vertical reflections, 
not mirror-like. Atmosphere: faint volumetric haze catching the backlight, no particles.

The left two-fifths of the frame carry no subject and no detail — a calm empty field reserved 
for typography — while all visual interest compresses into the right side.

Camera: 24mm at f/8, deep depth of field, perfectly level horizon.
Render: Octane, path-traced, low noise, accurate refraction through the frosted slabs, mild 
bloom, 8k.
```

### 4.3 流体 / 液体（美妆、大促、饮料）

```
A macro-close vertical poster of a viscous [琥珀色/透明] liquid frozen mid-air, forming a 
sculptural ribbon that twists upward and is cut by the top frame edge. Droplets hang 
suspended around it, each catching a bright specular point.

Materials: [液体片段]. Backdrop: seamless [色] with a soft radial glow behind the ribbon, 
creating a bright halo that separates the liquid from the background.
Lighting: strong backlight through the liquid so it glows from inside, plus a soft front fill 
to keep the surface readable, hard specular streaks along the ribbon's leading edge.
Camera: 100mm macro at f/4, razor focus on the nearest droplet, creamy falloff behind.

Leave the lower 25% of the frame as a clean dark area with no splash elements — reserved for 
price and date typography.
Render: Octane, path-traced, high subsurface detail, crisp refractions, no motion blur, 8k.
```

---

## 五、专属负面清单（本风格必加）

```
plastic-looking surfaces, waxy materials, blown-out highlights, noisy caustics, 
fireflies in the render, flat even lighting, missing contact shadows, 
uniform sharpness across the whole frame, toy-like proportions,
excessive bloom, lens flare, heavy chromatic aberration,
cluttered background, decorative particles, gibberish text, watermark
```
中文口径：`不要塑料感、不要蜡质、不要过曝高光、不要焦散噪点、不要渲染萤火虫（白点）、不要平光、不要缺接触阴影、不要全图一样清晰、不要玩具感比例、不要过量辉光、不要镜头光晕、不要重色散、不要杂乱背景、不要装饰粒子、不要乱码、不要水印`

**三个最高频翻车**
1. **塑料感** → 补 roughness 数值 + 降 bloom + 加接触阴影。
2. **玻璃不通透** → 补 transmission 1.0 + IOR 1.5 + 环境反射（HDRI）。
3. **过曝发白** → 降 key 强度、加 `exposure balanced, highlights retained`、去掉 `glowing, luminous` 这类词。

---

## 六、检查

- [ ] L1–L4 四层都有，材质带数值（尤其 roughness）
- [ ] 灯光选了三套之一，没混搭
- [ ] 玻璃类写了环境反射来源（HDRI 或具体环境）
- [ ] 有接触阴影，主体不"飘"
- [ ] 相机给了焦段与光圈，有焦点落点
- [ ] 留白区写了"无文字无道具无图形"
- [ ] 负面清单加了本卷专属段
- [ ] 没有 `masterpiece / stunning / beautiful` 之类空词

[装载校验:POSTER-OC-101]
