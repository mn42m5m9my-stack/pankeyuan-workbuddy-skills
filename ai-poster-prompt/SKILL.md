---
name: ai-poster-prompt
display_name: "AI 海报提示词生成器"
display_name_en: "AI Poster Prompt Generator"
version: "1.0.0"
author: "潘科元"
agent_created: true
description: "写 AI 海报提示词，专攻 OC 渲染、玻璃拟态、金色战报三种风格。触发词：海报提示词、poster prompt、战报海报、业绩战报、玻璃拟态卡片、3D 渲染海报、产品主视觉。"
description_zh: "把海报需求变成可粘贴的生图提示词。三种风格各有独立配方：OC 渲染给材质物理参数与灯光配置，玻璃拟态给四要素磨砂浮层配方，金色战报给四段金属渐变与数字位留空方案。内置海报四区骨架、三种留白模式、文字三档策略与各风格专属负面清单，出图后可直接进排版。只写提示词，不出图。"
description_en: "Turn a poster brief into paste-ready image prompts across three styles: Octane-style 3D rendering with physical material parameters and studio lighting, glassmorphism with a four-part frosted-panel recipe, and golden battle-report posters with a four-stop metallic gold gradient and reserved number slots. Includes a four-zone poster skeleton, three negative-space modes, a three-tier text strategy, and per-style negative lists. Writes prompts only; does not generate images."
examples_zh:
  - "做一张业绩战报海报，朋友圈竖版，黑金风，主数字 1286 万"
  - "科技发布会 KV，3D 玻璃质感，深空蓝，横版 16:9"
  - "数据看板海报，磨砂玻璃卡片层叠，浅色清爽，方形"
examples_en:
  - "A black-and-gold performance battle-report poster for WeChat Moments, vertical, hero figure 12.86M"
  - "A 3D glass-tech launch key visual, deep navy, 16:9 horizontal"
  - "A data dashboard poster with layered frosted glass cards, light and airy, square"
---

# AI 海报提示词生成器

## 定位

只做**海报**，只做**三种风格**。通用摄影、分镜、人物写真不归这里管。

三种风格各有独立的物理逻辑，不能靠形容词互相替代：

| 风格 | 一句话长相 | 底层逻辑 | 典型用途 | 读哪卷 |
|---|---|---|---|---|
| **OC 渲染** | 3D 材质通透、棚拍光、有体积和倒影 | 物理材质 + 灯光配置 + 相机参数 | 产品主视觉、科技 KV、招商物料 | `@references/oc-render.md` |
| **玻璃拟态** | 磨砂半透明面板浮在彩色模糊背景上 | UI 层叠语言，不是真玻璃 | 数据海报、App 宣传、活动 KV | `@references/glassmorphism.md` |
| **金色战报** | 暗场 + 金光 + 数据炸点 + 荣耀感 | 光效分层 + 金色渐变 + 数字位 | 业绩战报、大促战报、颁奖 | `@references/gold-report.md` |

判错风格 = 提示词全废。先判风格，再读对应卷，再套骨架。

---

## 一、海报四区骨架（三风格共用）

海报与普通画面的根本差别：**留给字的地方必须先占好**。

```
┌─────────────────────┐
│ ① 品牌区  顶 8-12%   │  客户 logo / 品牌名（后期贴，不交给 AI）
├─────────────────────┤
│ ② 标题区  10-25%     │  主标题 / Slogan（多数后期叠）
├─────────────────────┤
│ ③ 主体区  40-60%     │  视觉爆点，只放一个
├─────────────────────┤
│ ④ 信息条  底 10-15%  │  时间 / 地点 / 二维码 / 主办方
└─────────────────────┘
```

**三种留白模式**（按构图选一个，不要混）

| 模式 | 留白位置 | 适合 | 关键句 |
|---|---|---|---|
| **上留白** | 上方 30-40% 纯净 | 竖版海报、易拉宝（最常用） | `the upper third is a clean unbroken field, no text, no props, no graphic elements` |
| **中留白** | 主体上下夹出中段 | 横版 KV、方版 | `a calm empty horizontal band across the middle third, hero elements above and below` |
| **侧留白** | 左或右 35-40% 纯净 | 横版 Banner、双栏海报 | `the left two-fifths carry no subject and no detail, reserved for typography` |

**第一条铁律**：AI 的默认审美是填满 + 居中 + 加装饰。留白区只写"留白"会被塞进小花小线小光斑，必须写死"无文字、无图形、无道具进入"。

---

## 二、文字位三档（海报成败在这一步）

| 档 | 交给谁 | 内容 | 理由 |
|---|---|---|---|
| **A 档：让 AI 写** | GPT Image 2 / Qwen-Image 3.0-pro / Seedream 5 | ≤8 字的标题、单个英文词、年份 | 这三家短文本够准，引号框住并写死位置 |
| **B 档：AI 留空，后期叠** | 设计软件 | 主标题、副标题、多行说明、价格、日期地点、二维码 | 90% 的海报走这档 |
| **C 档：绝不交给 AI** | 人工 | 客户 logo、品牌标准字、认证标识、合作方 logo 墙、二维码、票号 | 重绘 logo 有侵权风险 |

**战报的数字是 B 档里的最高优先级**：AI 画 `¥12,846,320` 这类数字几乎必错（会变 `¥l2,846,32O`）。永远留一块"发光数字牌"的空位，数字用金色渐变字后期叠。

---

## 三、风格混搭（最多两个）

| 组合 | 效果 | 用法 | 风险 |
|---|---|---|---|
| **OC + 玻璃拟态** | 3D 玻璃 UI 浮层 | 科技产品海报最常用 | 玻璃写成真玻璃块就废，见玻璃卷 §一 |
| **OC + 金色** | 3D 金属奖杯 / 金字牌 | 颁奖、战报主视觉 | 金色写单字 `gold` 会出屎黄 |
| **玻璃 + 金色** | 轻奢玻璃金 | 高级感战报、招商 | 两个都吃光效，容易糊 |
| **三合一** | — | 不建议 | 光效互相打架，必脏 |

写法：**一个主风格给全套细节，辅风格只给 2–3 个词**。例：OC 为主体，玻璃只补 `frosted glass panel, 1px inner highlight border`。

---

## 四、开工五问（不必问满，缺的合理假设并标注）

1. **风格**：OC / 玻璃拟态 / 金色战报？（可加一个辅风格）
2. **尺寸**：竖 3:4 / 竖 9:16 / 方 1:1 / 横 16:9 / 易拉宝 2:5？
3. **主体是什么**：产品 / 数字 / 奖杯 / 抽象几何 / 人物？
4. **品牌色与文案**：主色值、有无既定标题？没有就假设并注明。
5. **文字哪几句要让 AI 写**？（默认全后期叠，只留视觉）

**最小可开工集**：风格 + 尺寸 + 主体。三项齐了就能写，其余标注假设。

---

## 五、输出格式

```
风格：OC 渲染（主） / 玻璃拟态（辅）
尺寸：3:4 竖版 1080×1440
主体：悬浮的磨砂玻璃立方体，占画面 45%
配色：深空蓝 60% / 银灰 30% / 冷青点缀 10%
留白：上留白 35%，留给主标题

---
[完整提示词，可直接粘贴]
---

后期叠字清单：主标题、副标题、日期、logo、二维码
负面清单：<按对应卷取>
```

一条提示词附一份叠字清单——设计师拿到就知道哪句不用自己再想。

---

## 六、三种风格共用的负面底表

```
no gibberish text, no fake logos, no watermark, no signature, no border, no frame,
no paper mockup, no drop shadow sticker, no centered symmetric layout,
no scattered decorative particles, no cluttered background, no multiple competing focal points
```
中文口径：`不要乱码文字、不要假 logo、不要水印签名、不要边框画框、不要纸张样机投影、不要居中对称、不要散落装饰粒子、不要杂乱背景、不要多个抢眼焦点`

**按风格追加**：见各卷末尾的专属负面清单——三种风格的翻车点完全不同，通用负面压不住。

---

## 七、质量检查

- [ ] 风格判对，且只读了对应那一卷（不要三卷混着抄）
- [ ] 四区骨架清楚，留白模式选了其中一种
- [ ] 留白区写了"无文字、无图形、无道具进入"
- [ ] 文字已过三档分流，logo 与二维码没交给 AI
- [ ] 战报的数字留了空位，没有让 AI 画
- [ ] 视觉爆点唯一，构图非默认居中
- [ ] 配色给了面积比（6:3:1 或 7:2:1），不是只给色名
- [ ] 混搭不超过两个风格，辅风格只给 2–3 个词
- [ ] 已附后期叠字清单
- [ ] 负面清单取了对应风格的专属部分

[装载校验:POSTER-CORE-101]
