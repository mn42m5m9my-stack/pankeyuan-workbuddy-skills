# 风格系统

风格不是一套配色方案。它是**一整套设计语言**：底色怎么铺、用哪套字体、字距多宽、留白留多少、加什么装饰、构图往哪边靠。同样是「重构 / 想象边界」，`swiss` 出的是 Helvetica 粗黑顶格，`zen` 出的是细宋体大字距，`promo` 出的是超粗黑占到边——差别在结构，不在颜色。

一个风格 = `styles/<id>.json`，加新风格不用改代码。

## 字段

```json
{
  "id": "tech",
  "name": "科技未来",
  "nameEn": "Tech Futurism",
  "aliases": ["科技", "科技感", "未来", "futuristic"],
  "desc": "一句话说明，会出现在 --list-styles 里",
  "tags": ["科技", "发布会", "峰会"],
  "needsImage": false,

  "tokens": { "bg": "#05070e", "fg": "#ffffff", "accent": "#4de3ff",
              "accent2": "#7b5cff", "muted": "#8ba0b8" },
  "bgColor": { "type": "linear", "angle": 125,
               "stops": [[0, "#04060c"], [1, "#0c1a2e"]] },

  "fonts": {
    "display": "MiSans-Heavy",      "displayLatin": "DINNextW1G-Black",
    "title":   "MiSans-Bold",       "titleLatin":   "DINNextW1G-Black",
    "body":    "MiSans-Regular",    "bodyLatin":    "DIN-REGULAR",
    "meta":    "MiSans-Regular",    "metaLatin":    "DIN-Medium",
    "kicker":  "MiSans-Regular",    "kickerLatin":  "DIN-Medium",
    "latin":   "DIN-REGULAR"
  },

  "tracking": { "display": -22, "kicker": 300, "subtitle": 45, "meta": 110, "micro": 180 },
  "leading":  { "display": 1.04, "subtitle": 1.78 },
  "scale":    { "display": 0.106, "kicker": 0.0152, "meta": 0.024 },

  "layout": { "margin": 0.078, "align": "left", "footer": "split",
              "columnWidth": 0.47, "subWidth": 0.8,
              "landscapeScale": 1.24, "noImgWidth": 0.8 },

  "textGlow": { "color": "#4de3ff", "blur": 0.26 },
  "titleAccent": false,

  "decor": [ { "kind": "glow", "x": 0.84, "y": 0.16, "r": 0.66,
               "color": "accent", "alpha": 0.2 } ],

  "prompt": "futuristic tech product key visual, deep navy void, ..."
}
```

### tokens

| 键 | 用途 |
|---|---|
| `bg` | 底色（`bgColor` 缺省时用它） |
| `fg` | 主文字色 |
| `accent` | 强调色，用在眉标、标签底、分割线、末行标题 |
| `accent2` | 次强调色，只用于装饰 |
| `muted` | 副标、地点等次要信息 |

装饰里写 `"color": "accent"` 会自动取对应色值，也可以直接写 `#4de3ff`。

### fonts

`display` 主标题 / `title` 次级标题 / `body` 正文 / `meta` 日期地点 / `kicker` 眉标。
每个中文键都配一个 `*Latin` 键管纯英文和数字——**混排一律用中文字体，纯英文走拉丁字体**。这是拉开档次的关键：中文黑体自带的拉丁字母通常很难看。

填 **PostScript 名**，见 `font-map.md`。

### tracking / leading / scale

- `tracking`：1/1000 em，和 PS 字符面板一致。负值是收紧，正值是放开
- `leading`：行高倍数
- `scale`：字号占**短边**的比例。`display: 0.106` 在 1080×1440 上就是 114px，在 2480×3508 上是 263px

字号是比例制，所以一套风格天然适配所有尺寸，不需要按尺寸改数字。

### layout

| 键 | 含义 | 默认 |
|---|---|---|
| `margin` | 边距占短边比例 | 0.075 |
| `align` | `left` / `center` / `right` | `left` |
| `footer` | `split`（日期左地点右）/ `stack` / `center` | `split` |
| `columnWidth` | 横版分栏时文字列占内容宽比例（有主视觉时） | 0.46 |
| `noImgWidth` | 横版没图时文字列占比（放宽，避免右半边空） | 0.8 |
| `landscapeScale` | 横版标题额外放大系数 | 1.24 |
| `subWidth` | 副标最大宽度占内容宽比例 | 0.8 |
| `balance` | 横版文字块垂直位置（0 顶 1 底） | 0.34 |
| `titleWidth` | 超宽版标题占内容宽比例 | 0.62（左对齐）/ 0.8（居中） |
| `safeTop` / `safeBottom` | 上下装饰占掉的高度比例，排版主动避让 | 0 |

`safeTop` / `safeBottom` 是给「装饰会压到画布边缘」的风格准备的。电影感的上下宽银幕黑边各占 7.2%，不避让的话页脚最后一行会正好被黑边盖住。同理，底部有粗色带的促销风、顶部有栏线的杂志风，都应该在这里给出对应数值，而不是把 `margin` 整体加大——加大 `margin` 会连带把左右边距一起收窄。

### 带主视觉时的自动兜底

这几项由引擎自动处理，风格不用配：

- 采样背景平均亮度，按需翻转 `fg` / `muted`（浅底深字的风格遇到深色照片会自动变白字）
- 横版左对齐 → 文字列背后垫一层左实右透的横向渐变（`BG_底衬`）
- 居中排版 → 在文字块的实际纵向范围背后垫一条中间恒定、两头渐隐的压暗带
- 顶部和底部各一段渐变（`BG_遮罩`），压住小标和页脚

风格自己写了 `scrim` 就完全接管，不再自动生成。`scrim` 只能表达上下渐变，横向和局部压暗靠 `BG_底衬`。

### textGlow / titleAccent

`textGlow` 给主标题加辉光（霓虹、科技、金饰必备）。`blur` < 3 时按字号倍数算，否则按像素。
`titleAccent: true` 让标题最后一行用 `accent` 色——白字里挑一行染色，是最省力的强调手法。

## 装饰构件

装饰全部用 **0–1 相对坐标**，任意尺寸自动适配，编译成独立的 PSD 图层（可整组关闭）。

| kind | 主要参数 | 效果 |
|---|---|---|
| `grid` | `step` `axis`(both/x/y) `alpha` | 网格 |
| `dots` | `step` `r` `alpha` | 点阵 |
| `glow` | `x` `y` `r` `color` `alpha` | 径向光晕 |
| `corner` | `inset` `len` `width` | 四角 L 形标记 |
| `frame` | `inset` `width` `alpha` | 内边框 |
| `rule` | `x0` `x1` `anchorY` `fade` | 分割线（两端可淡出） |
| `block` | `x` `y` `w` `h` `color` `grad` `radius` `aspect` | 色块，`aspect:"square"` 保正方形 |
| `noise` | `alpha` `density` `px` `seed` | 胶片颗粒 |
| `stripe` | `angle` `gap` `width` `alpha` | 斜纹 |
| `halftone` | `step` `r0` `r1` `dir` `color` | 半调网点（波普、复古） |
| `scan` | `gap` `alpha` | CRT 扫描线 |
| `arc` | `x` `y` `r` `a0` `a1` `dash` | 圆弧 / 圆环 |
| `brush` | `x` `y` `w` `h` `taper` `jitter` | 毛笔笔触 |
| `seal` | `x` `size` `color` | 印章 |
| `tape` | `x` `y` `w` `h` `angle` | 胶带 |
| `band` | `x` `w` | 竖色带 |
| `vignette` | `alpha` | 暗角 |

`layer: "front"` 把装饰放到文字**上面**（只有噪点、扫描线、暗角这类全局覆盖才该这么放）。

### 纵向锚点：装饰不撞字的关键

装饰写死 `y` 一定会撞车——标题几行、副标多长都会改变文字位置。具象装饰用 `anchorY` 挂到版式锚点上：

```json
{ "kind": "rule", "anchorY": "aboveFooter", "offsetY": -0.05 }
{ "kind": "seal", "anchorY": "aboveFooter", "offsetY": -0.018 }
```

| 值 | 位置 |
|---|---|
| `belowTitle` | 标题块底部 |
| `belowSubtitle` | 副标底部 |
| `aboveFooter` | 页脚区顶部 |
| `center` | 画面垂直中心 |

`offsetY` 是相对画布高度的偏移。背景类装饰（网格、光晕、噪点）继续用 `y` 就行，它们本来就不需要避让。

## 加一个新风格

1. 复制一个相近的 JSON，改 `id` / `name` / `aliases` / `desc`
2. 定 `tokens`：先想清楚是深底浅字还是浅底深字，`accent` 只要一个主色
3. 选字体：中文一种、西文一种，`display` 和 `body` 字重拉开
4. 定 `scale.display`：0.07 是含蓄、0.10 是常规、0.13 以上是强势
5. 定 `tracking.display`：中文负数收紧（-20 到 -35），衬线或奢侈品用正数（+80 到 +150）
6. 加 2–4 个 `decor`，宁少勿多。每多一个元素，画面就脏一分
7. `--list-styles` 确认能被加载，再跑 `--style 新id --sizes 3:4,16:9` 看效果

也可以用 `"extends": "minimal"` 继承一个已有风格，只写要改的字段（数组会整体替换，不会合并）。

## 判断风格做没做到位

- **缩到 200px 宽还能认出来**，才算风格成立。认不出就说明只换了颜色
- 把标题换成别的文案，风格还在——说明靠的是结构，不是某句话
- 关掉所有装饰层，版式仍然站得住——说明排版本身成立
- 横版竖版都成立——说明构图是重新设计的，不是拉伸的

## 已知边界

- 纯几何装饰做不出「主体」。科技风的光效、超写实的产物质感、3D 的塑料感，都得靠主视觉图
- 超长竖版（9:16）没图时中间会空，这类尺寸建议配图
- 居中风格（luxury / keynote / retro）在超宽版上会显小，是风格本身的克制，不是 bug
