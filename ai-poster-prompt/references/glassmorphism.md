# 玻璃拟态卷（Glassmorphism）

> 本卷管"磨砂半透明面板浮在彩色虚化背景上"的海报：数据看板、App 宣传、活动 KV、科技提案。
> 最关键的一句：**玻璃拟态不是真玻璃**。它是 UI 层叠语言——平面、半透明、背景虚化、细亮边。写成"玻璃块"（有厚度、有折射、有倒角）就完全跑偏，这一条是全网最高频错误。

---

## 一、边界：玻璃拟态 vs 真玻璃

| | 玻璃拟态（要这个） | 真玻璃块（不要这个） |
|---|---|---|
| 形态 | 平面圆角卡片 | 有厚度的立方体 |
| 透光方式 | 背景模糊透视（backdrop blur） | 折射折射率 IOR |
| 边缘 | 1px 内高光，几乎看不见厚度 | 倒角、厚边、亮边反光 |
| 焦散 | 无 | 有 |
| 本质 | UI 图层 | 物理材质 |

**判据**：如果这张图能当成 App 界面的一部分，就是玻璃拟态；如果它会出现在产品摄影棚里，就是真玻璃。

提示词必须显式写死：`flat translucent panel, no thickness, no refraction, no bevel`。

---

## 二、四要素配方（缺一样就不像）

用 CSS 值描述最准确，因为玻璃拟态本来就是从 CSS 长出来的。写提示词时把数值转成自然语言。

| # | 要素 | CSS 参照值 | 提示词写法 |
|---|---|---|---|
| **1 背景虚化场** | 大色块 + 重模糊 | `background: radial-gradient blobs; filter: blur(80px)` | `a soft gradient-mesh background made of large [色A] and [色B] color blobs, heavily blurred into each other, no visible edges` |
| **2 面板半透明** | 白色 8–18% + 背景模糊 | `background: rgba(255,255,255,0.12); backdrop-filter: blur(30px)` | `a rounded translucent white panel at 12% opacity, backdrop blur 30px, the color field softly visible through it` |
| **3 亮边** | 1px 内高光，左上强右下弱 | `border: 1px solid rgba(255,255,255,0.35)` + inner shadow | `a 1px inner highlight along the top-left edge, fading to nothing at the bottom-right, no outer border line` |
| **4 柔和阴影** | 大范围低透明阴影 | `box-shadow: 0 20px 60px rgba(0,0,0,.18)` | `a soft ambient shadow beneath the panel, wide and low-opacity, panel appears to float slightly above the background` |

**四要素缺一测试**：删掉亮边 → 变成一片模糊色块；删掉阴影 → 面板贴死在背景上；删掉背景虚化 → 面板没东西可透；删掉半透明 → 变成实心卡片。四个都写。

---

## 三、三种版式模板（可直接粘贴改占位）

### 3.1 单卡悬浮（海报主视觉 · 最常用）

```
A vertical 3:4 poster in glassmorphism style. Background: a deep twilight-blue to violet 
gradient mesh, large soft color blobs blurred heavily into each other, no hard edges, 
slightly darker toward the corners.

In the center, slightly below the middle, a single large rounded rectangular panel floats 
0.5 units above the background: translucent white at 12% opacity, backdrop blur 30px so the 
gradient colors read softly through it, generous rounded corners (32px), a 1px inner 
highlight along the top-left edge fading to nothing at the bottom-right, and a wide low-opacity 
ambient shadow underneath making it float.

The panel's interior is completely empty — no icons, no text, no charts, no decorative lines 
— reserved for content to be typeset later.

The upper 30% of the frame is a clean unbroken field of the background gradient, no panel, 
no props, no particles, reserved for the headline.

Subtle detail: two or three much smaller frosted panels peeking from behind the main one at 
different depths, creating layered stacking.

Finishing: crisp vector-like edges, no grain, no noise, soft even lighting, flat UI render 
rather than a 3D render.
```

### 3.2 多卡层叠（数据看板 / 信息图海报）

```
A 1:1 square info-poster in glassmorphism style. Background: a deep indigo gradient with 
three large blurred color blobs — teal, magenta, warm amber — bleeding into each other at 
the edges, heavy gaussian blur.

Six frosted glass cards of varying sizes float at slightly different depths, tilted 0 to 4 
degrees, arranged in a loose asymmetric grid that leaves the bottom-left area completely 
open. Each card: [四要素片段]. A few thin connecting lines between cards, low opacity white, 
20% at most.

All card interiors are empty surfaces with no numbers, charts, labels or icons — data will 
be typeset later.

Depth cue: cards nearer the viewer are slightly brighter and sharper; cards further back are 
dimmer and softer, creating a real stacking hierarchy without any drop shadows that look 
like stickers.

Finishing: flat UI aesthetic, crisp geometry, no 3D glass thickness, no reflections of 
objects, no noise.
```

### 3.3 全屏 UI 展示（App / 网页宣传海报）

```
A horizontal 16:9 poster showing a floating app interface rendered in glassmorphism. 
Background: a soft coral-to-lilac gradient, blurred into a smooth field, with one large 
soft light source in the upper right.

The interface floats as a single rounded panel at a slight 8-degree perspective tilt: 
translucent white 15%, backdrop blur 40px, 1px inner top-left highlight, soft ambient 
shadow. Inside the panel: abstract grey placeholder bars instead of readable text, simple 
rounded rectangles as image placeholders, thin divider lines at 10% white.

All UI text is placeholder bars — do not render readable words.

The left two-fifths of the frame carry no interface at all, only the clean gradient field, 
reserved for the poster headline.

Finishing: crisp edges, flat UI design language, soft even lighting, no glass refraction, 
no heavy reflections, no grain.
```

---

## 四、可读性铁律（玻璃拟态最大的坑）

玻璃面板上要排字，字会糊。三条硬规则：

1. **面板透明度别超 18%**：越透越好看，但字越读不出来。做海报时取 12–15% 更稳。
2. **字底下要有深浅过渡**：面板上排白字 → 背景必须有暗区；排深色字 → 面板要更白（30%+）。
3. **关键信息不进玻璃**：主标题、价格、二维码放在纯色区，不要压在半透明面板上。玻璃面板只承载"装饰性信息"。

提示词补丁：`the panel surface stays clean and even in tone across its full area, no bright spots behind the text zone`。

---

## 五、配色三套（按调性选）

| 调性 | 背景色场 | 面板 | 点缀 | 适用 |
|---|---|---|---|---|
| **科技深色** | 深空蓝 #0A1A3C → 靛紫 #2A1B5E | 白 12% | 青 #38E1FF / 紫 #9B6BFF | 科技发布会、SaaS、数据看板 |
| **清爽浅色** | 奶白 #F4F6FB → 浅蓝 #D9E6FF | 白 55%（浅色底上要更实） | 蓝 #3B82F6 / 薄荷 #34D399 | 健康、教育、生活方式 |
| **活力高饱和** | 珊瑚 #FF6B6B → 紫 #A78BFA → 黄 #FFD166 | 白 15% | 亮黄 #FFE066 | 大促、活动、年轻品牌 |

**注意**：浅色底上的玻璃要更"实"（白 50%+），否则面板消失。深色底上更"透"，是玻璃拟态最好看的状态。

---

## 六、专属负面清单（本风格必加）

```
thick glass block, visible thickness, refraction distortion, caustics, beveled edges,
chrome or metallic borders, realistic reflections of objects, glass with a physical rim,
readable text inside panels, icons inside panels, charts with real data,
heavy drop shadow, sticker outline, neon glow outline, grain, noise, 
3D render look, clay render
```
中文口径：`不要有厚度的玻璃块、不要折射变形、不要焦散、不要倒角边、不要铬金属描边、不要物体反射、不要物理玻璃边沿、面板内不要可读文字、面板内不要图标、不要真实数据图表、不要重投影、不要贴纸描边、不要霓虹发光描边、不要颗粒噪点、不要 3D 渲染感、不要陶土渲染`

**三个最高频翻车**
1. **做成真玻璃块** → 加 `flat panel, no thickness, no refraction, no bevel`，负面加同义项。
2. **面板里长出图标和文字** → 明确写 `panel interior completely empty`，负面加 `no icons, no text inside panels`。
3. **背景太花，整体脏** → 减 blob 数量到 2–3 个，加 `heavily blurred, no hard edges`，降饱和。

---

## 七、检查

- [ ] 明确写了"平面、无厚度、无折射"
- [ ] 四要素齐全（背景虚化 / 半透明 / 亮边 / 柔和阴影）
- [ ] 面板内部写死"空"，没有图标与文字
- [ ] 留白区指定了位置与面积
- [ ] 配色标了透明度数值，面板与背景对比够
- [ ] 关键信息区不在半透明面板上
- [ ] 负面清单加了本卷专属段
- [ ] 没有出现 `3d render`、`octane` 这类会把风格带偏的词

[装载校验:POSTER-GLASS-101]
