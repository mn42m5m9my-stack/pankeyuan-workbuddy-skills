# 金色战报卷（Gold Battle Report）

> 本卷管"战功展示型"海报：业绩战报、大促战报、开门红、颁奖、招商战绩、里程碑。
> 战报不是普通海报，它的情绪是**三段递进**：暗场压住气氛 → 金光给出荣耀 → 数字砸出结果。三段缺一段，就不像战报，像促销图。

---

## 一、三段情绪结构

| 段 | 占画面 | 作用 | 写法 |
|---|---|---|---|
| **① 暗场** | 70–85% 面积 | 压住、庄重、让金光显贵 | 深黑/深红/深蓝无缝底 + 暗角 + 微弱体积雾 |
| **② 金光** | 主视觉区 25–40% | 荣耀感、金属质感 | 主光束 + 金色主体 + 各向异性高光 |
| **③ 数字炸点** | 视觉重量最大的一块 | 结果、战绩 | **留空后期叠**（见 §三） |

**关键比例**：暗场面积不能低于 60%。战报一旦变亮、变彩色，立刻掉价——金光只有压在暗底上才显贵。

---

## 二、金色配方（本卷最核心，做土了整张报废）

### 2.1 金是四段渐变，不是一个颜色

只写 `gold` / `golden` 会得到平涂的屎黄色。真正的金属金是四段：

| 段 | 色值 | 用途 |
|---|---|---|
| **高光** | `#FFF6D5` / `#FFF8E1` | 受光边缘、字口的锐利高光 |
| **亮部** | `#FFD24A` → `#F0B429` | 主要受光面，占比最大 |
| **中间** | `#C08A2E` → `#A9721F` | 转折面，决定"金"还是"黄" |
| **暗部** | `#5A3B12` → `#3A2408` | 背光面、阴影，缺这段就变扁平 |

**可粘贴片段**
```
metallic gold with a gradient running from a pale champagne highlight (#FFF6D5) through warm 
amber (#F0B429) into a deep bronze shadow (#5A3B12), anisotropic specular streaks stretched 
along the form, crisp highlight rolloff, no flat yellow fill
```

### 2.2 三种金色变体

| 变体 | 四段色值 | 调性 | 适用 |
|---|---|---|---|
| **标准金属金** | #FFF6D5 / #F0B429 / #C08A2E / #5A3B12 | 有力、正统 | 业绩战报、颁奖 |
| **香槟金** | #FDF6E3 / #E8D4A2 / #C9AE7A / #8A7350 | 高级、克制 | 招商、轻奢、年度盛典 |
| **玫瑰金** | #FFE3D5 / #F5B79B / #C98A72 / #6E4436 | 温柔、偏女性 | 美妆、母婴、女性向活动 |

### 2.3 金色的三条禁忌

1. **不要满屏金**：金色占比控制在 25–35%，其余交给暗场。满屏金 = 土豪。
2. **不要纯色平涂**：任何金色物体必须有明暗四段，否则像贴纸。
3. **不要金 + 高饱和撞色**：金只跟黑、深红、深蓝、白配。配绿配紫必土。

---

## 三、数字位（战报生死线）

**AI 画数字几乎必错**——`¥12,846,320` 会变成 `¥l2,846,32O`，`1,286` 会变 `l,286`。战报的数字是全图最重要信息，绝不能赌。

### 三种留空写法

**① 空金牌（最稳，业绩数字用）**
```
a blank polished gold plaque floating at the center, its face catching a single bright 
specular streak, surface completely smooth and unengraved — no numerals, no letters, 
no symbols on the plaque
```

**② 光幕（现代，科技/金融战报用）**
```
a clean rectangular field of soft golden glow occupying the middle third, edges dissolving 
into the dark background, completely empty — no digits, no text, no grid lines
```

**③ 3D 空框（立体感，颁奖/里程碑用）**
```
an empty extruded frame of brushed gold standing upright, hollow center showing the dark 
background through it, no content inside the frame
```

**叠字参数（给设计师用）**：数字用金色四段渐变填充 + 1–2px 深色描边保证在亮底上不糊；字号占画面宽度 55–70%；字重 ExtraBold 以上。

---

## 四、五种主体（选一个，不要叠）

| # | 主体 | 情绪 | 关键句 |
|---|---|---|---|
| **1 立体数字牌 / 金字碑** | 战绩、里程碑 | 稳、重 | `a monumental 3D gold plaque standing upright, beveled edges, base fading into dark fog` |
| **2 勋章 / 奖杯 / 奖牌** | 荣誉、排名 | 荣耀 | `a large embossed gold medal with a ribbon, sharp rim highlights, deep engraved relief` |
| **3 光柱 / 金门** | 开门红、凯旋 | 上升感 | `a vertical shaft of golden light rising from the ground, dust motes inside the beam` |
| **4 流金 / 金属流体** | 破纪录、爆发 | 动势 | `molten gold liquid arcing upward in a sculptural ribbon, frozen mid-splash, mirror-like surface` |
| **5 红绸 / 鼓 / 烟花** | 中式大促、庆典 | 喜庆 | `deep crimson silk drapery caught mid-motion, gold embroidery, warm rim light` |

**中式战报补充**：灯笼、祥云、铜钱纹、印章、鼓面——只选一两个做点缀，堆多必土。中国传统元素要写**形状**（"semi-circular drum head with brass studs"），不要写"中国风"三个字，否则 AI 默认跑向明清宫廷。

---

## 五、背景氛围四层（战报质感全靠这个）

```
① 底色层：deep [黑/深红/深蓝] seamless backdrop, darker toward the corners (vignette)
② 主光层：a single warm golden light source from above/behind, volumetric shaft, 
         falling off quickly into darkness
③ 粒子层：a few dozen fine gold dust motes catching the light, sparse and random, 
         concentrated near the light source
④ 雾层：   thin volumetric haze at the floor level, softening the base of the subject
```

**纪律**：粒子写 `a few dozen`，不写 `countless`——写 countless 会满屏金星，变廉价。雾要写 `thin`，厚雾会让金色发灰。

---

## 六、四种配色变体

| 变体 | 底色 | 金色 | 适用 | 注意 |
|---|---|---|---|---|
| **黑金** | #0A0A0C → #1A1A20 | 标准金属金 | 业绩战报、颁奖、年度总结（最稳） | 黑要够纯，发灰就廉价 |
| **红金** | #4A0A0A → #8C1C13 | 标准金属金 | 开门红、春节大促、中式庆典 | 红不要荧光，用暗红陈酒色 |
| **蓝金** | #071428 → #0E2A4A | 香槟金 | 科技/金融战报、招商 | 蓝要深，浅蓝配金必俗 |
| **浅底香槟** | #F5EFE6 → #E8DFD0 | 香槟金 | 招商手册、轻奢盛典 | 浅底上金要加深，否则看不见 |

---

## 七、三种版式模板（可直接粘贴改占位）

### 7.1 竖版业绩战报（9:16 朋友圈 · 最常用）

```
A vertical 9:16 battle-report poster. Background: deep near-black (#0A0A0C) seamless field, 
darker toward the corners, with a single warm golden light shaft descending from the top 
center and falling off quickly into darkness. Thin haze at the bottom third.

In the upper third, a single monumental 3D gold plaque stands upright, slightly tilted, its 
beveled edges catching a bright specular streak: [金色四段片段]. The plaque's face is 
completely smooth and unengraved — no numerals, no letters, no symbols.

Behind it, one large embossed gold medal at a smaller scale, partially out of focus, adding 
depth without competing.

The middle band of the frame — roughly 40% — is deliberately kept as clean dark space, 
reserved for the big headline figure, completely empty with no props or particles.

A few dozen fine gold dust motes drift in the light shaft, sparse and irregular.

Render: physically-based 3D, anisotropic metal highlights, crisp highlight rolloff, 
volumetric light, 8k, no lens flare.
```

### 7.2 横版数据战报（16:9 大屏 / 公众号首图）

```
A horizontal 16:9 battle-report key visual. Background: deep navy (#071428) to near-black 
gradient, vignette at both ends, thin volumetric haze along the floor.

Center-right: a vertical shaft of golden light rising from the ground, inside it a sparse 
drift of gold dust. At the base of the shaft, a low polished stone platform with soft 
reflection — the platform surface is empty, no objects on it.

Left two-fifths: completely clean dark field with only a faint golden rim glow along the far 
edge — a calm empty zone reserved for big numbers and copy. No light rays crossing this area, 
no particles, no props.

Gold accent details: two thin horizontal gold rule lines at 1.5px, a small gold medal mark at 
the top-right corner.

Render: cinematic 3D, physically-based gold with four-stop gradient from pale champagne to 
deep bronze, volumetric lighting, accurate shadows, 8k, clean and uncluttered.
```

### 7.3 方版颁奖 / 排名战报（1:1）

```
A 1:1 square award poster. Background: deep burgundy (#4A0A0A) fading to black at the edges, 
soft radial glow behind the center.

Center: a large gold trophy on a low pedestal, lit from the upper left with a hard key and a 
warm rim from behind, casting a long soft shadow to the lower right. Trophy material: [金色四段片段].

Around the trophy, a subtle circular halo of warm light on the backdrop, like a spotlight 
disc, marking the hero without any graphic rings or neon circles.

Bottom 22% of the frame is a clean dark band, empty and flat, reserved for names, ranks and 
dates. No particles, no ornaments, no ribbons in this band.

Top 12% is equally clean, reserved for the brand mark.

Render: product-grade 3D, physically accurate metal, crisp specular highlights, deep shadows, 
8k, restrained and monumental.
```

---

## 八、专属负面清单（本风格必加）

```
cheap yellow, flat gold fill, oversaturated yellow, plastic gold, mustard color,
neon glow, rainbow gradients, too many sparkles, glitter explosion,
clipart medals, cartoon trophies, glossy candy look,
gibberish numerals, fake Chinese characters, watermark, logo, 
cluttered background, decorative flourishes, ornate frames, multiple competing focal points
```
中文口径：`不要廉价黄、不要平涂金、不要过饱和黄、不要塑料金、不要芥末黄、不要霓虹发光、不要彩虹渐变、不要满屏金星、不要闪粉爆炸、不要剪贴画奖牌、不要卡通奖杯、不要糖果质感、不要乱码数字、不要假汉字、不要水印、不要 logo、不要杂乱背景、不要装饰花纹、不要繁复边框、不要多个抢眼焦点`

**四个最高频翻车**
1. **金色发土（最致命）** → 补四段渐变数值，负面加 `flat gold fill, mustard color`，砍掉满屏金到 30%。
2. **数字乱码** → 数字位写死 `no numerals`，负面加 `gibberish numerals`，后期叠。
3. **满屏金星变廉价** → 粒子从 `countless` 改 `a few dozen`，负面加 `glitter explosion`。
4. **主体太多互相抢** → 只留一个主体，其余降级为 `partially out of focus, smaller scale`。

---

## 九、检查

- [ ] 三段结构齐（暗场 / 金光 / 数字位），暗场面积 ≥ 60%
- [ ] 金色写成四段渐变，附了色值，没只写 `gold`
- [ ] 金色占比 25–35%，没有满屏金
- [ ] 数字位明确留空，写了 `no numerals`
- [ ] 主体只有一个，其余降级或去掉
- [ ] 粒子写了 `a few dozen`，没写 `countless`
- [ ] 配色选中四种变体之一，未与绿/紫等撞色
- [ ] 中式元素写了形状，没写"中国风"
- [ ] 留白区（标题/信息条）位置与面积明确
- [ ] 负面清单加了本卷专属段

[装载校验:POSTER-GOLD-101]
