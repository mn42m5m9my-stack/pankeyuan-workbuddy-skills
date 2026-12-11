---
name: ps-free-poster-forge
display_name: 免PS出PSD海报
display_name_en: PS-Free PSD Posters
description: 不装 Photoshop，直接拿到图层可编辑的 PSD 源文件，不是一张图。主视觉、展会KV、展板、易拉宝、朋友圈、小红书、公众号封面、电商banner、促销图，给内容和尺寸就出图；也支持按 spec 精确排版，或把已有版式批量套成多尺寸。已有 JPG/PNG 海报也能拆成分层 PSD（图片转PSD、海报拆层、源文件重建），默认逐像素 100% 还原。内置 18 种风格（科技、极简、国潮、赛博、波普、黑金、促销、复古、酸性、侘寂、杂志、瑞士、手作、流体、电影感等），每个尺寸重新构图不拉伸。文字全是真文本层，默认纯 JS 生成。
description_zh: 不装 Photoshop，直接拿到能改字的 PSD 源文件——背景、装饰、文字各自成组，PS 里逐层改，不是一张压平的图。主视觉、展会KV、展板、易拉宝、朋友圈、小红书、公众号封面、电商banner、促销活动图，给标题和尺寸就出图。已有 JPG/PNG 海报也能拆成分层 PSD（图片转PSD、海报拆层、源文件重建），默认逐像素 100% 还原。内置 18 种风格（科技、国潮、赛博、极简、促销…），说一句「科技风」「国潮」就能出，每个尺寸重新构图而不是拉伸。标题、日期、地点全是真文本层，背景可双击替换，一套版式批量套多尺寸。自带中文字体子集，没有中文字体的机器也不会变方块。单张约 1 秒。
description_en: PS-free poster design — produce fully layered, editable PSD source files without installing Photoshop. Key visuals, exhibition KV, booth boards, roll-up banners, WeChat Moments and Xiaohongshu posts, official-account covers, e-commerce banners and promo artwork — give it copy and sizes and it designs the layout. It also splits an existing JPG or PNG poster into layered PSDs with pixel-exact fidelity, useful for image-to-PSD conversion and source-file reconstruction. 18 built-in styles (tech, minimal, Chinese, cyberpunk, pop, luxury, promo, retro, acid, zen, editorial, Swiss, zine, fluid, cinematic and more). Every size is recomposed rather than stretched; headlines, dates and labels stay real text layers, background and decoration live in their own groups, and one layout can be re-cut into many sizes. Bundles a Chinese font subset so text renders on machines with no CJK fonts installed. Pure JavaScript, no Photoshop required, about a second per poster.
version: 1.5.0
category: 内容创作
agent_created: true
---

# 免PS出PSD海报

四件事：**按风格自动出图**、**按 spec 精确排版**、**一套版式铺多尺寸**、**把已有 JPG/PNG 拆成分层 PSD**。产出都是 Photoshop 里能逐层改的 PSD。

**五条路线：**

| 场景 | 脚本 | 需要 PS | 速度 |
|---|---|---|---|
| **有内容没版式，要出图**（默认） | `build-poster.mjs` | ❌ | 每张 0.3–1 秒 |
| 版式要精确控制到像素 | `build-psd-cloud.mjs` | ❌ | 约 1 秒 |
| 已有版式铺多尺寸 | `build-multisize.mjs` | ❌ | 每张 0.3–1 秒 |
| **已有一张图，要还原成分层 PSD** | `image-to-psd.mjs` | ❌ | 约 1 秒 |
| 背景要是可双击替换的智能对象 | `build-psd.mjs` | ✅ 必须开着 | 约 40 秒 |

前三条是「从零设计」，第四条是「从已有位图反推源文件」，路线不同、交付标准也不同：前者文字天生可编辑，后者默认视图逐像素保真、另配隐藏的可编辑文字替身。

## 运行环境

| 项 | 要求 | 说明 |
|---|---|---|
| Node.js | 18 或更高 | 脚本是原生 ESM，低版本跑不了 |
| 网络 | **首次运行需要** | 第一次会 `npm install ag-psd @napi-rs/canvas`（约 60MB），装在用户缓存目录，之后不再联网 |
| 中文字体 | 建议自备，缺了也能出 | 见下 |
| Photoshop | 不需要 | 纯 JS 直接写 PSD |

**依赖装不上会怎样**：脚本会打印确切的手动安装命令并退出（码 3），不会静默失败。也可以先用 `LPP_DEPS=/某目录` 指向已经装好的依赖。

工作流 D 复用同一套 `ag-psd` + `@napi-rs/canvas`，**不新增依赖、不需要 Python、不需要 Photoshop**。

**字体怎么处理**：风格里指定的字体（思源、MiSans、方正字迹、胡晓波等）多数是商用字体，用户机器上不一定有。渲染时按这个顺序找：

1. 用户字体目录（`LPP_FONTS` 环境变量指定）
2. 系统字体
3. **内置兜底**——包内自带 3 款 Noto 子集：黑体 Regular / Bold、宋体 Regular，收 GB2312 全部加对应繁体（约 5200 字），保证在没有任何中文字体的机器（比如 Linux 容器）上也不会出豆腐块

内置字体只带三个字重是为了压住包体积（平台上传上限 3MB）。风格点「超粗黑」「Heavy」这类字重而手上只有 Bold 时，会**自动叠一层描边加粗**补足视觉重量——自己画描边而不用渲染库的伪粗体，是因为伪粗体加粗量不可控，Windows 和 Linux 下实现还不一致，同一份 spec 换台机器长得不一样，设计交付就没法用。

缺字体时 PSD 里**依然记录原字体名**，用户装好字体后打开就是原样。想知道缺哪些，跑 `--check-fonts`：

```bash
node scripts/build-poster.mjs --check-fonts
```

想让同一份文案在任何机器上渲染出**逐像素相同**的结果（避免客户机器字体不同导致换行位置漂移），关掉系统字体：

```bash
LPP_SYSFONTS=0 node scripts/build-poster.mjs --content brief.json --style tech --sizes all
```

## 什么时候用

- 用户要海报、主视觉、展会KV、社媒图、展板，且交付物需要是 PSD
- 用户只说了「科技风的海报」「来张国潮的」，没给版式——用 `build-poster.mjs` 直接出
- 同一份内容要出多个尺寸 / 多个平台规格
- 已有版式要换文案、换日期、换背景图，但保留结构
- 要把 HTML 排好的稿子转成可交付的设计源文件
- 用户手里已有一张 JPG/PNG 海报，要把它拆成分层可编辑的 PSD（走工作流 D）

## 什么时候不用

- 只需一张图、不需要源文件 → 直接生图更快
- 目标是 PPT / Word / Excel → 走对应的 Office 技能
- 需要复杂图层混合、蒙版、滤镜 → 本技能搭骨架，这些在 PS 里手做

## 18 种风格

一条命令列全：`node <skill-dir>/scripts/build-poster.mjs --list-styles`

| id | 名称 | 适合 |
|---|---|---|
| `tech` | 科技未来 | 发布会、数字产品、智能硬件 |
| `minimal` | 极简留白 | 高端品牌、艺术展、地产、建筑 |
| `editorial` | 杂志编辑 | 品牌手册、人物访谈、年报 |
| `swiss` | 瑞士国际 | 建筑、设计周、学术、制造 |
| `guochao` | 国潮东方 | 节庆、文旅、白酒茶饮、非遗 |
| `cyberpunk` | 赛博霓虹 | 电音、游戏、潮流、夜经济 |
| `pop` | 波普孟菲斯 | 快闪、市集、校园、潮玩 |
| `luxury` | 高级黑金 | 奢侈品、珠宝、高定、酒店 |
| `promo` | 营销大字报 | 电商大促、门店、招商、开业 |
| `retro` | 复古怀旧 | 老字号、唱片、复古市集 |
| `acid` | 酸性实验 | 潮流品牌、音乐节、先锋展 |
| `zen` | 日式侘寂 | 茶道、民宿、手作、香道 |
| `keynote` | 发布会立体 | 产品发布、峰会、颁奖、路演 |
| `zine` | 手作拼贴 | 独立杂志、文创、小展览 |
| `fluid` | 渐变流体 | SaaS、互联网、创投、年轻品牌 |
| `cinematic` | 电影感 | 影视、游戏、沉浸展 ⚠️需主视觉 |
| `hyperreal` | 超写实商业 | 美妆、食品、3C、产品广告 ⚠️需主视觉 |
| `oc3d` | 3D渲染 | IP形象、潮玩、活动KV ⚠️需主视觉 |

`--style` 认 id、中文名、别名和场景词：`--style tech`、`--style 国潮`、`--style 赛博`、`--style 招商` 都能落到具体预设上。

每个风格在 `styles/*.json` 里是一套完整的设计语言：配色、字体搭配、字距、字号比例、构图法则、装饰配方、生图提示词。加新风格只要往目录里放一个 JSON，不用改代码。

## 工作流 A：按风格自动出图

```bash
node <skill-dir>/scripts/build-poster.mjs \
  --content brief.json --style tech --sizes 3:4,1:1,16:9
```

`<skill-dir>` 通常为 `~/.workbuddy/skills/ps-free-poster-forge`。

内容文件长这样（字段全可省，只有 `title` 必需）：

```json
{
  "name": "未来生活博览会",
  "kicker": "IMMERSIVE LIVING 2026",
  "title": "重构\n想象边界",
  "subtitle": "当科技潜入日常，家不再是容器",
  "items": ["30+ 品牌首发", "设计主题论坛", "沉浸式样板间"],
  "date": "2026.11.08 — 11.11",
  "place": "上海 · 国家会展中心 5.2H",
  "brand": "<COMPANY>",
  "cta": "扫码预约参观",
  "badge": "限时免费",
  "bg": "assets/主视觉.png"
}
```

也可以完全不用文件，命令行直接给：`--title "重构" --sub "..." --date "..." --bg assets/x.png`。

常用参数：

| 参数 | 作用 |
|---|---|
| `--style <id/中文名>` | 指定风格 |
| `--styles a,b,c` | 一次出多稿比稿，会额外给一张风格对比图 |
| `--sizes all` | 展开成 3:4 / 1:1 / 4:5 / 9:16 / 16:9 / 2:1 / a4 |
| `--sizes 3:4,16:9,xhs,douyin,a4` | 也可以用平台尺寸：`xhs` `douyin` `taobao` `detail` `cover` `banner` |
| `--bg <图片>` | 指定主视觉 |
| `--prompt` | 只输出该风格的 AI 生图提示词 |
| `--dry-run` | 只算版面不渲染，快速看构图选型 |

**`--sizes all` 里的每个尺寸都是重新构图，不是拉伸**：竖版上下堆叠、方图上下对称、横版左右分栏、超宽是一行信息带、超长竖版加大呼吸。字号按短边比例制算，所以 1080×1440 和 2480×3508 走同一套逻辑。

**需要主视觉的三个风格**（`cinematic` / `hyperreal` / `oc3d`）没给 `--bg` 也能出，但只有排版和氛围底，画面会空。这时用 `--prompt` 拿提示词去生成一张图，再用 `--bg` 传进来。

带图时有三层可读性兜底，都会自动做，也能在 PS 里逐层关掉：

1. **字色翻转**——采样背景平均亮度，深色照片配深色字的风格自动把字翻成白色，反过来也一样
2. **文字底衬**（`BG_底衬`）——横版左对齐时给文字列垫一层左实右透的横向渐变；居中排版时在文字块背后垫一条软边压暗带。照片里一道光束、一片反光就能把灰字吃掉，整体亮度自适应救不了这种局部情况
3. **上下遮罩**（`BG_遮罩`）——顶部和底部各一段渐变，压住小标和页脚那两行

所以同一张主视觉图，深图浅图、亮底暗底都能读。

## 工作流 B：精确控制像素

版式要手工定、或者要复用客户已有的规范时，写 `spec.json` 走这条路。从 `assets/spec-example.json` 复制改，字段规范见 `references/spec-schema.md`。

```bash
node <skill-dir>/scripts/build-psd-cloud.mjs spec.json
```

三个必须记住的坐标语义：

- `y` 是**文字基线**（不是顶端）。96px 的字，基线 336 时字头大约在 252
- `tracking` 单位是 **1/1000 em**，与 PS 字符面板一致。20 很紧，400 以上是稀疏小标
- `layers` 顺序是**从底到顶**

`font` 填 **PostScript 名**（`SourceHanSerifSC-Bold`），不能填界面名（「思源宋体」）。对照表见 `references/font-map.md`。
**不要用 `NotoSerifSC-*` / `NotoSansSC-*`**：可变字体在 PS 打开时会被强制降级成 ExtraLight，脚本会自动改写成 `SourceHanSerifSC-*` 并提示。

图层结构（下面是 PS 图层面板里从上到下的顺序，最上面的字盖在最下面）：

```
[文字层]        ← 全部可双击改字
BG_底衬         ← 横版带主视觉时才出现，压住照片亮部保证文字可读，可关
[装饰层]        ← 网格、光晕、颗粒、色块，可整组关闭
BG_遮罩         ← 只在给了 scrim 时出现
BG_主视觉
BG_底色         ← 最底层
```

**层级就是绘制顺序**，PSD 打开后和 preview PNG 逐像素一致；关掉 `装饰层` 和两个 BG 辅助层，就只剩背景色加文字。

## 工作流 C：一套版式铺多尺寸

```bash
node <skill-dir>/scripts/build-multisize.mjs spec.json --sizes 3:4,1:1,9:16,16:9
```

不带参数默认出「原尺寸 + 1:1 + 9:16 + 16:9」。支持 `1080x1440`、`3:4`、`1080x1440@2x` 三种写法，比例预设 `1:1` `4:5` `3:4` `9:16` `16:9` `4:3` `2:1` `a4` `a3`。

**不是等比缩放。** 字号按面积开方重算，坐标**分段锚定**（上半从顶往下、下半从底往上），线宽跟字号走。跑完给一张尺寸对比联系表。

两道兜底：越界自愈（检测文字墨迹冲出安全区就回收字号重排，最多 3 轮）、背景裁切超 30% 自动加可关闭的 `BG_遮罩`。

**和路线 A 的区别**：路线 C 是「已排好的版换个尺寸」，本质是重新分配坐标；路线 A 是「只有内容，每个尺寸重新设计构图」。要出横版主视觉，路线 A 效果明显更好。

## 工作流 D：把已有 JPG/PNG 拆成分层 PSD

**这条路线不重画文字**，而是把原图像素按语义切开，所以默认视图能做到逐像素 100% 还原。

```bash
node <skill-dir>/scripts/image-to-psd.mjs spec.json --out ./out --mask-preview
```

spec 从 `assets/image-spec-example.json` 复制改，字段说明、蒙版配方、背景模式怎么选、质量红线全在 `references/image-to-psd.md`。**换一张图只改 spec，不改代码**——先用 `--mask-preview` 看抠得干不干净，再正式出图。

原理一句话：元素层 RGB 严格取自原图、alpha 是二值蒙版；背景层在蒙版外严格等于原图，只在蒙版内补绘。于是 `M=1` 时合成得原图，`M=0` 时也得原图，蒙版抠得粗一点细一点都不影响还原度。JPG 噪点、灯光颗粒、星点全部原样保留。

图层结构（PS 面板从上到下）：

```
⓪ 原图·像素基准 [对照用·默认隐藏]
③ 文字·可编辑替代 [近似字体·默认隐藏]   ← T 层，双击改字
② 元素·保真像素 [原图像素·默认显示]     ← 每块独立，可移动/隐藏/改色
① 背景 [补绘近似·关掉②可见]
```

**图层名自带可信度标注**，不看文档也知道哪层能改字、哪层只是像素。改字三步：关掉 ② 里对应编号 → 打开 ③ 里同编号 → 双击改字。

脚本默认做两道校验：写完先 `readPsd` 回读结构（尺寸、图层树、文本层数），不通过就不落盘；再从**磁盘上的 PSD** 读回全部图层重新合成，与原图逐像素比，打印覆盖率和最大通道差。覆盖率必须等于画布像素数，否则是假阳性。

**必须说清的取舍**：② 是像素层（能移动/隐藏/改色，不能双击打字），③ 的 T 层是按原图字体特征近似匹配的替身。原图是位图，字形数据不在 JPG 里，**不要宣称「改字后仍与原图像素一致」**；艺术字、描边、透视变形无法还原。某块文字要反复改，就单独给它做字体匹配和字距微调。

背景补绘不能一套走天下：垂直红渐变用 `row-gradient`（大标题笔画填行色、小信息块加 `"fill": "nearest"`），深色星空用 `column-interp`，纹理复杂用 `nearest`。照抄会把大楼暗色拉成几百像素高的竖向拖影。

## 背景图怎么来

三条路径按可靠性排序：

1. **宿主生图工具**：零依赖，出图存进 `assets/`
2. **即梦 CLI**：`node <skill-dir>/scripts/gen-image.mjs "提示词" --ratio 3:4 --out ./assets`
   前提是已 `dreamina login` 且积分 > 0。**CLI 登录态与网页版互相独立**
3. **用户提供**

写提示词前必读 `references/prompt-templates.md`——「留白三分之一」会被模型字面执行成色块分割。
背景图像素不要低于画布。

## 必须遵守

- **不要用 COM 调 Photoshop**。`New-Object -ComObject "Photoshop.Application"` 在多数企业安全策略下被拦
- **文本不要栅格化**。交付价值在可编辑，压平就失去意义
- **文本层必须带像素缓存**。只写文本描述符不写像素，PS 打开是空白。`scripts/core.mjs` 已处理
- **背景层必须在画文字之前快照**。画完再截整幅画布，背景层里就烘焙了所有文字，用户在 PS 里关掉文本层字还在——文本层等于白留。这个坑很隐蔽，`scripts/core.mjs` 里有注释标出位置
- **装饰不要写死纵向坐标**。文字的纵向位置随标题行数、副标长度变化，写死的装饰一定会撞车。用 `anchorY`（`belowTitle` / `belowSubtitle` / `aboveFooter`）挂到版式锚点上
- **改 `scripts/core.mjs` 前先读** `references/psd-without-photoshop.md`；改 `build-psd.mjs` 前先读 `references/ps-extendscript-gotchas.md`；加风格前先读 `references/styles.md`
- **不要在脚本里遍历关闭所有文档**。用户可能正在编辑别的文件
- **不能把整图按九宫格切块冒充语义分层**（工作流 D）。每块要有语义名、抠图范围贴合该元素
- **不能把文字字段附在不相符的原图碎片上，伪称完成可编辑文字**（工作流 D）。像素层和真文本层必须分开命名、编号对应
- **写完先回读结构再落盘**，`image-to-psd.mjs` 已内建；不要交付一个自己没读回来验证过的 PSD
- **无法实测时不宣称已在 Photoshop 验证**，也不宣称「改字后仍与原图像素一致」

## 交付时说明什么

- 图层结构：`文字层` 组里全是可以双击改字的文本层，`装饰层` 可以整组关掉看纯文字版
- 改文案：直接在 PS 里双击改，比重新生成快
- 换背景：改 content 的 `bg` 或 spec 的 `bg` 重跑；PS 路线双击 `BG_主视觉` 智能对象
- 加尺寸：路线 A 用 `--sizes` 直接补，别让用户手动改宽高再逐个跑
- 坑要提前说：**PS 里改字后如果没有对应字体，会回退到默认字体**。PSD 只记字体名，不打包字体
- 缺字体时提一句：先说清用了哪款字体兜底（跑 `--check-fonts` 能看到），再说装好字体打开就是原样，别让用户以为版式做坏了
- **交付纪律：用户只要 PSD 就只给 PSD**。预览图、蒙版图、说明文件、对比图都是对内自检用的，别一股脑塞过去；需要时再单独给
- 工作流 D 要主动说明「默认 100% 保真」和「改字后是近似」是两件事，别让用户以为 T 层天生长得跟原图一模一样

## 脚本与参考

| 文件 | 作用 |
|---|---|
| `scripts/build-poster.mjs` | **主入口**：内容 + 风格 + 尺寸 → 多张 PSD |
| `scripts/build-psd-cloud.mjs` | 按 spec 精确出单张 |
| `scripts/build-multisize.mjs` | 已有 spec → 多尺寸 + 对比联系表 |
| `scripts/image-to-psd.mjs` | **工作流 D**：已有 JPG/PNG → 分层 PSD，逐像素保真，内建回读与复验 |
| `scripts/design.mjs` | 排版引擎：内容 + 风格 + 尺寸 → 完整 spec |
| `scripts/styles.mjs` | 风格加载、继承、按中文名/别名/场景匹配 |
| `scripts/decor.mjs` | 装饰配方编译器（网格、光晕、笔触、半调、印章…） |
| `scripts/core.mjs` | 渲染引擎：字体解析、绘制、PSD 组装 |
| `scripts/build-psd.mjs` | 备选：交给 Photoshop 生成（背景为智能对象） |
| `scripts/probe-env.mjs` | 自检：PS / 浏览器 / 即梦 CLI / 中文字体 |
| `scripts/gen-image.mjs` | 可选：即梦 CLI 出图 |
| `scripts/render-html.mjs` | 可选：HTML 版式快速预览 |
| `styles/*.json` | 18 套风格预设 |
| `fonts/*.woff2` | 内置中文字体子集，任何机器都能出字（SIL OFL，见 `fonts/OFL.txt`） |

| 参考 | 内容 |
|---|---|
| `references/styles.md` | 风格系统原理、参数含义、怎么加新风格 |
| `references/content-schema.md` | 内容字段、尺寸预设、常见场景配法 |
| `references/spec-schema.md` | spec 全字段、坐标规则、安全区 |
| `references/psd-without-photoshop.md` | 纯 JS 写 PSD 的原理与实测坑 |
| `references/image-to-psd.md` | 工作流 D：蒙版分割原理、spec 全字段、背景模式选型、质量红线 |
| `references/ps-extendscript-gotchas.md` | PS 脚本 12 条实测坑 |
| `references/font-map.md` | 中文字体界面名 → PostScript 名 |
| `references/layout-recipes.md` | 版式配方 + 跨尺寸换算法则 |
| `references/prompt-templates.md` | 背景图提示词模板与硬边检测法 |
| `assets/spec-example.json` | 可直接改用的完整 spec 范例 |
| `assets/image-spec-example.json` | 工作流 D 的图片拆层 spec 范例 |

> **目录结构约束（发布平台硬限制）**：只能「根目录 / 二级目录 / 文件」，**不允许三级目录**。
> 所有 `.mjs` 必须平铺在 `scripts/` 下，不能再建 `scripts/lib/` 之类的子目录——平台会判「目录层级超限」直接拒绝上传。
> 脚本靠向上查找 `SKILL.md` 定位技能根，所以目录怎么挪都不会挂，但层级不能深。
