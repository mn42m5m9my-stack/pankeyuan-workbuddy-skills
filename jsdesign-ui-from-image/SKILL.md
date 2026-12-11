---
name: jsdesign-ui-from-image
display_name: 图片转 Sketch 设计稿
display_name_en: Image to Sketch Design File
description: 把一张（或一整套）界面截图还原成可逐层编辑的设计稿，主输出是 .sketch 文件——Figma 和即时设计都能直接拖进去打开，文字可改、形状可上色、图标是矢量。另附设计标注、切图资源和可点击 HTML 原型。当用户说"把示意图转成设计稿""图片转 sketch""图片转 Figma""照着这个图做 UI""小程序改版排稿""AI 图变成可编辑稿"时使用。
description_zh: 给一张或一套界面截图，产出 .sketch 设计文件（Figma / 即时设计均可直接导入）+ 设计标注 + 切图 + 可点击原型。文字是真文本层、图标是真矢量、卡片是形状层，同事可直接改字改色换图，不用装插件也不用起本地服务。
description_en: Turn UI screenshots into an editable .sketch file that opens natively in Figma or JsDesign — real text layers, vector icons, shapes and image fills — plus design specs, sliced assets and a clickable HTML prototype. No plugin, no local server, no manual redrawing.
version: 1.2.0
author: "潘科元"
category: 内容创作
agent_created: true
examples_zh:
  - "把这张小程序首页截图转成可编辑的 sketch 文件"
  - "领导用 AI 出了一套改版示意图，照着排成正式设计稿"
  - "这几十页小程序页面批量转成设计稿，顺便出标注和切图"
examples_en:
  - "Turn this mini-program home screenshot into editable Figma layers"
  - "My boss generated AI mockups for a redesign — build real editable Figma files from them"
  - "Batch-convert a whole mini-program screen set in Figma, plus specs and sliced assets"
---

# 图片转设计稿（Figma / 即时设计）

给一张（或一套）界面示意图，产出**Figma（首选）或即时设计里能逐层改的原生图层**——不是一张贴图，也不是让你手动重画。

核心思路：**先写成结构化 spec（图层树 JSON），再让插件按 spec 建图层**。示意图只是"参考答案"，spec 才是真正交付的东西。同一份 spec 可以出设计稿、标注、切图和原型四样东西。

## 什么时候用

- 领导/产品用 AI 出了示意图，要在 Figma 里排成正式设计稿
- 小程序/App 改版，几十页要批量转成可编辑稿
- 已有设计稿要补标注、切图、可点击原型给开发
- 手上只有图（png/jpg），没有 Figma/Sketch 源文件

## 什么时候不用

- 只要一张图看效果 → 直接生图或 HTML 截图更快
- 目标是海报/电商图 → 用 `ps-free-poster-forge` 出 PSD
- 要的是前端代码 → 用 Figma MCP / 设计稿转代码工具反向读稿

## 整体链路

```
示意图 png
   ↓ ① 体检：probe.py 量尺寸/取色/找边界
spec.json（图层树）
   ↓ ② 校验：validate_spec.py 查错并自动修
   ↓ ③ 预览：render_preview.py 渲染 PNG 与原图比色差
   ↓ ④ 切图：crop_assets.py 导出图片资源
   ↓ ⑤ 导出：sketch_export.py -> .sketch（Figma / 即时设计直接拖入）
.sketch 设计文件 + 标注.md + 切图 + prototype.html
```

**全程不用打开任何设计软件**，在命令行跑完就能拿到可导入的设计文件。
`.sketch` 导入后会变成真图层：文字能改、形状能上色、图标是矢量、图片能换。

还有一条可选路径：`serve.py` + 插件直接在画布里生成（适合要反复微调参数时），见第 5 步。

---

## 第 0 步：什么都不用装

主路径产出 `.sketch`，导入是设计软件自己的功能，**不需要装插件、不需要起服务、不需要连网**。

要打开 `.sketch`：

- **Figma**：登录后把文件直接拖进文件列表，或 `File → Import`。免费版就能导入。
- **即时设计**：工作台右上角「导入文件」→ 选 `.sketch`（官网写明支持 Sketch / Figma / XD 导入）。

导入后是完整可编辑稿，不是一张图。

<details>
<summary>可选：想在画布里直接生成（跳过导入）</summary>

只有当你要反复改 spec 试参数时，插件路径才更快。它需要：Figma 桌面版或网页版，
以及把 `<技能目录>/plugin/manifest.json` 通过 **Plugins → Development → Import plugin from manifest…** 导入
（即时设计先复制 `plugin/manifest.jsdesign.json` 覆盖成 `manifest.json`，再 **插件 → 开发者 → 导入插件**）。
详细用法见第 5 步。

</details>

---

## 第 1 步：体检原图

先别急着写 spec，先把图的底细摸清楚。**所有读数都从图里来，不靠猜。**

```bash
# 尺寸、主色板、四角取样
python <技能目录>/scripts/probe.py info 图.png --json out/info.json

# 叠坐标网格（AI 和你都靠这张读位置）
python <技能目录>/scripts/probe.py grid 图.png --out out/grid.png --step 25

# 找某个区块的上下/左右边界
python <技能目录>/scripts/probe.py scan 图.png --axis y --rect "8,380,14,540" --threshold 60

# 取色（带半径取均值，避开抗锯齿边缘）
python <技能目录>/scripts/probe.py sample 图.png --points "10,10,4  40,228,6"

# 局部放大看清楚
python <技能目录>/scripts/probe.py crop 图.png --rect "270,1080,420,160" --scale 2 --out out/zoom.png
```

**`scan` 怎么用**：`--axis y` 是沿竖直方向扫，固定窄条 x 范围，输出 y 方向的跳变，用来找"红色 banner 到哪一行结束"。`--rect` 要给一条**窄条**（宽 6~10px），不要给整行整列，否则噪声淹没有效信号。

**`grid` 怎么用**：打开生成的网格图，图上有淡蓝细网格（每 25px）和品红粗线（每 50px），四周有刻度数字。读坐标时直接对着刻度读数，比目测可靠一个量级。

---

## 第 2 步：写 spec

### 尺寸先定下来

用户指定目标画布（默认 **750 × 1624 @2x**）。示意图宽度一般不等于 750，要换算：

```
scale = 750 / 示意图宽度
spec 里所有坐标、尺寸、字号、圆角、间距 = 原图读数 × scale
```

把 `scale` 写进 `meta.scale`，方便以后追溯。**别混着写**——一张 spec 里只能有一种坐标系。

### 图层粒度：一条硬规则

> **一个视觉上能独立修改的单元 = 一个图层。**

具体到小程序页面：

| 看到的东西 | 建成什么 |
|---|---|
| 一整张卡片（有底色、圆角、阴影） | `frame`，卡片里的东西当 children |
| 卡片里的图片 | `image`（子层） |
| 卡片里的标题/价格/标签文字 | `text`（子层，各自独立） |
| 标签的淡色底 | `rect`（子层） |
| 搜索框 | `rect` + 里面的 `icon` + `text` |
| 线性图标 | `icon`（矢量，能改色） |
| 照片/插画 | `image`（切图） |
| 分割线 | `line` |

**最容易犯的错**：把整张卡片切成一张图贴上去。这样同事没法改文案、改价格、换图，等于白转。宁可多建十层，也不要少建一层。

### 命名

用业务名，不要「矩形 12」「组 3」。`卡片-智能家居`、`价格1`、`Tab首页字`。开发看标注表时全靠这些名字。

### 坐标

- **顶层元素**：相对画布左上角，就是原图读数
- **frame / rect 的子元素**：相对**父级**左上角（这跟 CSS 的 absolute 定位不一样，跟 Figma 一样）

例：卡片在 `(40, 960)`，卡片内图片在画布上是 `(60, 980)`，那 spec 里图片写 `x: 20, y: 20`。

### 字号怎么估

中文字形实际高度约等于字号的 **0.72 倍**。量出字高后：

```
字号 ≈ 字高 ÷ 0.72
```

750 宽画布的常用档位：正文 `28~30`、辅助说明 `22~24`、区块标题 `36`、页面主标题 `44~48`、价格 `32~36`。写进 spec 的字号尽量落在这几档，别出现 `27.3` 这种。

### 颜色怎么取

- 用 `sample` 带半径取均值（半径 4~6），不要取单点——抗锯齿边缘会偏色
- 半透明用 8 位十六进制：`#0000001A`（10% 黑）、`#FFFFFFE6`（90% 白）、`#FF2D5526`（15% 品牌红）
- 渐变写 `angle` + `stops`，**角度用 CSS 语义**：`0`=向上、`90`=向右、`135`=向右下、`180`=向下

### 字段速查

顶层结构：

```json
{
  "version": 1,
  "meta": { "title": "首页", "canvas": {"w":750,"h":1624}, "scale": 1 },
  "page": { "name": "01-首页", "w": 750, "h": 1624, "background": "#FFFFFF", "children": [] }
}
```

通用字段（所有节点）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | string | `frame` `rect` `text` `image` `icon` `line` `ellipse` |
| `name` | string | 业务名，标注表和图层名都用它 |
| `x` `y` | number | 相对父级左上角 |
| `w` `h` | number | 宽高；文本可省 `h`（自适应） |
| `radius` | number \| `"full"` \| `{tl,tr,bl,br}` | 圆角 |
| `opacity` | 0~1 | 透明度 |
| `link` | string | 写目标页 `name`，HTML 原型里可点跳转 |

`frame` 额外：`clip`（默认 true，超出裁剪）、`fill`、`stroke`、`shadow`
`rect` 额外：`fill`、`stroke`、`shadow`
`text` 额外：`text` `size` `weight`(100~900) `color` `lineHeight`(倍数或 px) `align`(left/center/right) `letterSpacing` `autoResize`(默认 HEIGHT)
`image` 额外：`src` `fit`(FILL/FIT) `crop`([x,y,w,h] 原图坐标，切图用)
`icon` 额外：`icon`(内置名) 或 `svg`(原始 SVG 字符串)、`color`、`strokeWidth`
`line` 额外：`color`

填充可以是字符串，也可以是渐变对象：

```json
"fill": { "type": "gradient", "angle": 135,
          "stops": [{ "at": 0, "color": "#FF6B35" }, { "at": 1, "color": "#FF2D55" }] }
```

阴影：

```json
"shadow": { "color": "#0000001A", "x": 0, "y": 6, "blur": 18, "spread": 0 }
```

完整示例见 `templates/spec.example.json`。

### 内置图标名

`search` `home` `user` `cart` `arrowLeft` `arrowRight` `arrowUp` `arrowDown` `chevronRight` `plus` `minus` `close` `check` `star` `heart` `share` `location` `phone` `camera` `filter` `menu` `bell` `clock` `more` `refresh` `trash` `edit` `download` `calendar` `coupon` `gift` `wallet` `service` `scan` `play` `dot`

都找不到就用 `svg` 字段直接塞一个 24×24 的 SVG 字符串（`stroke="currentColor"` 要换成具体色值，插件不认 CSS 变量）。

---

## 第 3 步：校验 + 预览

```bash
# 查错并自动修（坐标取整、补默认行高、radius:"full" 换算）
python <技能目录>/scripts/validate_spec.py specs/01-home.json --fix --snap 1 --json out/check.json

# 渲染出来跟原图比
python <技能目录>/scripts/render_preview.py specs/01-home.json \
    --out preview/01.png --compare img/01.png
```

输出三个文件：

- `01.png` 还原图
- `01_cmp.png` 左原图 / 右还原，并排看
- `01_heat.png` 差异热力图，红得越深差得越多
- 终端给出**平均色差**，低于 `12` 算贴合，低于 `6` 已经很好

**这一轮必须看 `_cmp.png`**，重点核对：

1. 每个区块的上下位置对不对（纵向错位最容易被忽略）
2. 文字有没有换行/被挤（宽度不够会折行，`validate` 会提醒但看不出来）
3. 渐变色带分布是否一致
4. 圆角、阴影浓淡

不对就改 spec 再跑，直到色差达标。**不要跳过这一步直接进设计器**——在客户端里改 55 个图层比改 JSON 慢 20 倍。

### 多页批量

页面超过 3 张就别逐页手跑了，用批量流水线一次到底：

```bash
python <技能目录>/scripts/batch.py --root <工作目录> --json preview/report.json
```

它对 `specs/*.json` 逐页做：校验（可加 `--fix`）→ 切图 → 渲染 → 与原图比色差，最后给一张汇总表：

```
  [OK ] 01-首页           55 层  错误0  提醒0  色差 4.4
  [OK ] 02-展会列表         62 层  错误0  提醒1  色差 6.1
  [ERR] 03-详情页           48 层  错误2  提醒3  色差 9.8
--------------------------------------------------------------
  平均色差 5.4   最差: 03-详情页 9.8
  超过 12 需要复核: 03-详情页
  有硬错误的页: 03-详情页
```

只需复核被点名的页，其余可以直接进设计器。

---

## 第 4 步：切图

spec 里给图片节点标了 `crop`（原图坐标）之后：

```bash
python <技能目录>/scripts/crop_assets.py specs/01-home.json \
    --image img/01-home.png --write
```

会按 crop 裁切、存到 `assets/<spec名>/`、并把 `src` 回写成相对路径。

- 产品图带白底想收紧 → 加 `--trim`
- 要高清屏资源 → 加 `--scale 2`
- 插画/照片才需要切；纯色占位不需要

---

## 第 5 步：导出 .sketch

```bash
# 单页
python <技能目录>/scripts/sketch_export.py "specs/01-首页.json" -o "out/首页.sketch"

# 多页装进一个文件（每页一个画板）
python <技能目录>/scripts/sketch_export.py specs/*.json -o "out/改版稿.sketch" --preview preview/render.png
```

拿到 `.sketch` 后拖进 Figma 或即时设计就行。

### 先体检，再交付

```bash
python <技能目录>/scripts/sketch_lint.py "out/首页.sketch" --spec "specs/01-首页.json"
```

它把文件拆开回读，检查：JSON 能否解析、每个图片引用是否真实存在、
每种 `_class` 必填字段是否齐全、文字有没有内容/字号/字体、以及**每个命名图层的坐标是否与 spec 完全一致**。
通过时会打印「结构校验通过」。

### 想眼见为实

```bash
python <技能目录>/scripts/sketch_preview.py "out/首页.sketch" --out preview/from_sketch.png
```

不装 Sketch 也能把 `.sketch` 反渲染成 PNG。这一步能抓出「JSON 结构对但视觉错」的问题。
判断标准：`sketch_preview` 出来的图跟 `render_preview` 出来的图平均色差应 **小于 5/255**。

### 字体怎么选

Sketch 里字体是写死名字的（PostScript 名），导入方没有该字体就会替换。默认：

- 含中文 → `Microsoft YaHei`（Windows 一定有；Mac 会回退到系统中文）
- 纯西文 → `Inter`

想换成品牌字体（例如苹方）：

```bash
python <技能目录>/scripts/sketch_export.py specs/01.json -o out.sketch   --font-cjk "PingFang SC" --font-latin "Inter"
```

也可以在每个 spec 里给单个文字层写 `fontFamily` 覆盖。

### .sketch 路径的三个已知限制

**① 文字只支持纯色。** Sketch 的文本填充没有渐变，spec 里用 `fill` 写的渐变标题会退化成中间色（导出时自动取 stops 中间那一档）。形状的渐变是完整保留的。

**② 图片缺失会留灰色占位块。** 不会静默丢图层，版式不动，把图拖到占位块上即可。

**③ 圆角图片靠 `fixedRadius`。** 大部分导入器认这个字段；如果你的版本不认，图片四角会是直角——用 `crop_assets.py` 先把圆角烘进 PNG 的 alpha 通道即可。

### 备选：插件直接生成

要反复调参数时用插件更快（改完 spec 点一下就在画布上看结果）：

```bash
python <技能目录>/scripts/serve.py <工作目录> --port 8791
```

面板里点**连接** → 勾页面 → **生成到画布**。
图片路径必须先用 `embed_images.py` 内嵌，否则沙箱取不到本地图 —— 表现是**图片全是灰块**。

---

## 第 6 步：交付物

```bash
# 设计标注（元素清单 + 颜色/字号/圆角/间距令牌）
python <技能目录>/scripts/make_annotations.py "specs/*.json" --out annotate/

# 可点击 HTML 原型（单文件，图片内嵌，发给谁都能开）
python <技能目录>/scripts/render_html.py "specs/*.json" --out prototype.html --title "改版原型"
```

四样东西一起给：

| 交付物 | 给谁 | 用途 |
|---|---|---|
| `.sketch` 文件（Figma / 即时设计均可导入） | 设计同事 | 继续改稿、换图、调版 |
| `标注.md` | 开发 | 照着写样式，不用猜字号间距 |
| `assets/` | 开发 | 切图资源 |
| `prototype.html` | 领导/产品 | 点着走流程，不用装设计软件 |

---

## 常见问题

**导入后字体不对 / 变方块**
`.sketch` 里的字体是写死的 PostScript 名，导入方没有该字体就会替换成默认中文字体。默认用 微软雅黑（Windows 必有）/ Inter（纯西文）。要精确还原，用 `--font-cjk "PingFang SC"` 换成设计规范字体，或给单个文字层写 `fontFamily`。文字层本身可编辑，改个字体族就行。

**导入 Figma 提示 "Some fonts are missing"**
正常。点「Replace」换成你本机有的字体即可，版式不会乱（换字体只会改变字符宽度，不会移动图层位置）。

**渐变色带不对**
spec 的角度是 CSS 语义（`135` = 左上到右下）。如果方向反了，检查是不是按 Figma 语义写的。色带分布和原图不完全一致是正常的——AI 示意图的渐变本身就没有精确色标。

**生成后图层顺序乱了**
插件按 spec 里 `children` 的**数组顺序**自下而上堆叠，第一个在最底层。要让某个元素压在上面，就往后排。

**文字全挤成一行 / 换行位置不对**
`w` 给窄了。`validate_spec.py` 会提示，但最好在 `_cmp.png` 上看出来：原图两行的位置如果变一行，就是 `w` 不够。

**图标位置偏了**
`icon` 节点的 `x/y` 是**图标画布左上角**，不是中心点。要居中就把 `x` 设成 `中心x - w/2`。

**页面之间间距太大/太小**
改 `plugin/code.js` 顶部的 `PAGE_GAP`（默认 120）。

**改完 spec 要重新生成，会覆盖我之前的手改吗**
不会覆盖，只会多出一份。`.sketch` 每次导出都是新文件；插件每次都是新建画板。所以已经在设计软件里微调过的稿，别再重导，直接在设计软件里改。

**`.sketch` 能再导回 skill 吗**
不能，也不需要。spec 才是唯一真源；`.sketch` 是给人改的交付物。要改结构就改 spec 重新导。

---

## 文件说明

```
plugin/          Figma / 即时设计通用插件
  manifest.json         Figma 用（含 editorType / documentAccess / networkAccess）
  manifest.jsdesign.json 即时设计用（最简四字段，复制后覆盖 manifest.json）
  code.js          图层生成引擎，纯 ES5，无依赖，自动识别宿主平台
  ui.html          插件面板
scripts/
  probe.py         体检：info / grid / sample / scan / crop / boxes
  sketch_export.py spec -> .sketch（主交付路径，Figma / 即时设计直接导入）
  sketch_lint.py   .sketch 回读体检：引用完整性 / 必填字段 / 坐标与 spec 对账
  sketch_preview.py .sketch 反渲染成 PNG（不装 Sketch 也能验视觉）
  svg_icon.py      内置图标的 SVG 路径解析（预览和导出共用）
  pack.py          打发布包：平铺 + 限制两级目录 + 体积/结构自检
  validate_spec.py 校验 + 自动修
  render_preview.py 渲染预览 + 与原图比色差
  crop_assets.py   按 crop 切图并回写 src
  batch.py         多页批量：校验→切图→预览→出汇总表
  serve.py         本地桥（零依赖）
  render_html.py   可点击原型
  make_annotations.py 标注表
templates/
  spec.example.json 带注释的完整示例
test/
  mock_jsdesign.js  插件逻辑自测（42 项，含双宿主识别）；`--spec x.json` 可试跑任意 spec
  make_test_image.py 生成模拟示意图
reference/
  plugin-api.d.ts   插件 API 类型定义（Figma / 即时设计通用，查字段用）
  sketch-format.md  Sketch 文件格式速查（自己改导出器时看）
```

### 打发布包

```bash
python <技能目录>/scripts/pack.py -o ..\技能包_v1.2.0.zip
```

平台的硬规则（踩过）：**只接受「根目录 / 二级目录 / 文件」**，再深一层直接报「目录层级超限」；
`SKILL.md` 必须在 zip 根目录，不能套技能名目录；整包 ≤3MB；图标是表单另传（512×512、≤500KB、PNG/JPG）。
`pack.py` 会自动平铺、跳过 `test/demo/` 这类流水线产物、清理缓存，并在打完后自检结构。
