---
name: layered-psd-poster
display_name: 图层可编辑PSD海报生成
display_name_en: Layered PSD Poster
description: 把主视觉素材排成图层可编辑的 Photoshop PSD 海报。当用户要做海报、主视觉、展会展板、朋友圈图、印刷稿，并且需要能继续精修的 PSD 源文件时使用；也用于把已有背景图批量套成多尺寸版本。产出含独立可编辑文本层与智能对象背景的 PSD，加一张 PNG 预览。
description_zh: 把主视觉素材排成图层可编辑的 Photoshop PSD 海报。标题、日期、地点等每行文字都保留为真实可编辑文本层，背景保留为智能对象，成品可直接在 Photoshop 里继续精修。适用于海报、展会主视觉、展板、朋友圈图与印刷稿，也支持一个版式批量套出多种尺寸。
description_en: Turn a key visual into a layered, fully editable Photoshop PSD poster. Every headline, date and label stays a real text layer and the background stays a smart object, so the file can be refined further in Photoshop. Use for posters, exhibition key visuals, booth boards, social images and print artwork, or to re-cut one layout into several sizes.
version: 1.0.0
category: 内容创作
agent_created: true
---

# 图层可编辑 PSD 海报

把「一张背景图 + 一份排版描述」变成 Photoshop 里能继续精修的 PSD。文字是真文本层，背景是智能对象，不是压平的图片。

## 什么时候用

- 用户要海报、主视觉、展会KV、社媒图，且交付物需要是 PSD
- 已有版式要换文案 / 换日期 / 换背景图，但保留版式
- 一个版式要出多尺寸（竖版 / 方图 / 横版 / 全屏）
- 要把 HTML 排好的稿子转成可交付的设计源文件

## 什么时候不用

- 只需一张图、不需要源文件 → 用 HTML 渲染或直接生图更快
- 目标是 PPT / Word / Excel → 走对应的 Office 技能
- 需要复杂的图层混合、蒙版、滤镜 → 本技能只搭结构骨架，这些在 PS 里手做

## 工作流

### 第 1 步：环境自检

```bash
node <skill-dir>/scripts/probe-env.mjs
```

`<skill-dir>` 通常为 `~/.workbuddy/skills/layered-psd-poster`。

确认 Photoshop 一栏有具体路径。浏览器与即梦 CLI 缺失都不影响出 PSD，只影响可选路径。

若报告找不到 Photoshop，让用户安装，或让用户把 `Photoshop.exe` 路径写进环境变量 `PS_EXE`。

### 第 2 步：准备背景图

三条路径按可靠性排序，任选：

1. **宿主生图工具**：零依赖，直接出图存进工作目录的 `assets/`
2. **即梦 CLI**：`node <skill-dir>/scripts/gen-image.mjs "提示词" --ratio 3:4 --out ./assets`
   前提是已 `dreamina login` 且积分 > 0。**CLI 登录态与即梦网页版登录互相独立**，网页登录过不代表 CLI 能用
3. **用户提供**：用户自己的素材，放进工作目录即可

提示词有讲究，尤其"留白"会被模型字面执行成色块分割。写提示词前必读 `references/prompt-templates.md`。

背景图像素不要低于画布。1080×1440 的画布，背景至少 1776×2368。

### 第 3 步：写 spec.json

从 `assets/spec-example.json` 复制一份改。完整字段规范见 `references/spec-schema.md`，版式坐标参考见 `references/layout-recipes.md`。

最小可用结构：

```json
{
  "name": "海报主视觉",
  "width": 1080, "height": 1440, "dpi": 300,
  "bg": "assets/bg.png",
  "psdOut": "output/poster.psd",
  "pngOut": "output/poster.png",
  "layers": [
    { "name": "主标题", "text": "国际家居", "font": "NotoSerifSC-Bold",
      "size": 96, "x": 88, "y": 336, "color": "FFFFFF", "tracking": 20 },
    { "type": "rect", "name": "装饰线", "x": 88, "y": 527, "w": 104, "h": 2,
      "color": "C9A24B", "opacity": 72 }
  ]
}
```

`font` 必须填 **PostScript 名**（如 `NotoSerifSC-Bold`），不能填界面显示名（「思源宋体」）。对照表见 `references/font-map.md`。

### 第 4 步（可选）：先渲染 HTML 预览

版式没定之前，先出预览比反复生成 PSD 快得多：

```bash
node <skill-dir>/scripts/render-html.mjs layout.html output/preview.png --w 1080 --h 1440 --scale 2
```

用 Read 工具看图，确认文字不压主体、留白合理，再进第 5 步。

### 第 5 步：生成 PSD

```bash
node <skill-dir>/scripts/build-psd.mjs spec.json
```

脚本会：自动定位 Photoshop → 生成 ExtendScript → 交给 PS 执行 → 轮询日志 → 报告产物。

看到 `OK` 即成功，同时输出 PSD 与 PNG 的路径和体积。

最后用 Read 工具看一眼 PNG，确认文字没有压主体、没有被裁切。

## 必须遵守

- **不要用 COM 调 Photoshop**。`New-Object -ComObject "Photoshop.Application"` 在多数企业安全策略下被拦。用脚本传参的方式调用可执行文件
- **文本不要栅格化**。交付价值在于可编辑，一旦压平就失去意义
- **背景图层必须先于文字组创建**，否则文字会被背景盖住（这个坑排查起来极像"文字丢失"）
- **改 `build-psd.mjs` 前先读** `references/ps-extendscript-gotchas.md`。里面有 12 条实测坑，每条都会浪费掉几小时
- **不要在脚本里遍历关闭所有文档**。用户可能正在编辑别的文件。要清理必须用严格白名单匹配文档名

## 生成后的行为

脚本**不会关闭**生成好的文档，它会留在 Photoshop 里打开——这是有意为之，方便用户立刻接着精修。

批量出多稿时，PS 里会积累多个文档，提醒用户自行收一下，或让用户确认后再用白名单方式清理。

## 交付时说明什么

- PSD 的图层结构：哪些是可编辑文本、哪个是智能对象背景
- 想换背景图：双击 `BG_主视觉` 智能对象即可，版式不受影响
- 想改文案：直接在 PS 里双击文本层改，比改 spec 重跑快
- 要出别的尺寸：改 spec 的 `width`/`height` 并按 `references/layout-recipes.md` 的比例重算字号，重跑脚本

## 脚本与参考

| 文件 | 作用 |
|---|---|
| `scripts/probe-env.mjs` | 自检：PS / 浏览器 / 即梦 CLI / 中文字体 |
| `scripts/build-psd.mjs` | 核心：spec.json → 可编辑 PSD + PNG |
| `scripts/gen-image.mjs` | 可选：即梦 CLI 出图并下载原图 |
| `scripts/render-html.mjs` | 可选：HTML 版式快速渲染预览 |

| 参考 | 内容 |
|---|---|
| `references/spec-schema.md` | spec 全字段、坐标规则、安全区 |
| `references/ps-extendscript-gotchas.md` | PS 脚本 12 条实测坑与解法 |
| `references/font-map.md` | 中文字体界面名 → PostScript 名、替代方案 |
| `references/layout-recipes.md` | 三种版式配方 + 跨尺寸换算法则 |
| `references/prompt-templates.md` | 背景图提示词模板与硬边检测法 |
| `assets/spec-example.json` | 可直接改用的完整 spec 范例 |
