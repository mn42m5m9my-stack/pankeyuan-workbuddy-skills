---
name: cdr-to-ai
version: 1.0.0
display_name: CDR 转 AI 设计稿
display_name_en: CDR to AI Converter
description: 用户上传 CorelDRAW 的 CDR 设计文件、需要转成 Illustrator 可打开可编辑的 AI 格式时使用。先预检文件版本与风险，再自动选择转换链路（本机 CorelDRAW COM 自动化优先，Inkscape 或 LibreOffice 兜底），支持编辑优先保留文字或外观优先文字转曲两种模式，转换后核对页面尺寸、提取字体清单、输出预览图和检查报告。当用户说「把这份 CDR 转成 AI」「CDR 文件发给用 AI 的同事」「CDR 转曲导出」时触发。
description_zh: 面向设计师和印刷制作人员的 CDR 转 AI 助手。用户上传 CorelDRAW 的 CDR 设计文件（海报、宣传册、名片、包装、标识、广告物料等），技能先做文件预检（容器类型、版本、体积），再自动选择转换链路并导出 AI 文件，尽量保留页面尺寸、矢量路径、文字、图片和对象层级；多页文件按原页序输出，不遗漏不擅自合并。提供编辑优先（保留文字可编辑）和外观优先（用户确认后文字转曲）两种模式，转换后输出各页 PNG 预览、字体清单和检查报告，明确标注字体缺失、转曲、效果栅格化和需人工复核的位置；不擅自改 CMYK 或 RGB，不静默替换字体，不交付伪装成成功的文件。
description_en: A CDR to AI assistant for designers and print production staff. The user uploads a CorelDRAW design file (poster, brochure, business card, packaging, logo or ad material) that needs to open and stay editable in Adobe Illustrator. The skill preflights the file (container, version, size), auto-selects a conversion chain (native CorelDRAW COM automation first, Inkscape or LibreOffice as fallback) and exports AI files preserving page size, vector paths, text, images and object stacking. Multi-page files are output in original page order without merging or dropping. Offers edit-first (keep text editable) and outline-first (convert text to curves after user confirmation) modes, then delivers per-page PNG previews, a font list and a check report marking missing fonts, curved text, rasterized effects and spots needing manual review. It never silently changes CMYK or RGB, never substitutes fonts, and never delivers files disguised as successes.
agent_created: true
---

# CDR 转 AI 设计稿（cdr-to-ai）

设计师手里是 CorelDRAW 的 CDR 文件，合作方只装了 Illustrator，
直接转发打不开、丢字、跑版。技能负责**选对链路、守住内容、说清损失**。

一句话原则：**原生链路优先，文字模式先问清，产物必须可核验。**

## 交互铁律

1. **没说模式就先问一轮**——编辑优先（保留文字，能改文案）还是外观优先（转曲，
   不怕缺字体但不能改字）。用户没装字体的收件场景建议外观优先，但必须先确认。
2. **先预检再转换**——版本代码 18+（CDR 2018+）在 LibreOffice/Inkscape 链路打不开，
   必须走 CorelDRAW 原生链路；文件头异常就直接报错，不硬转。
3. **产物必须过实质校验**——AI 文件头不是 `%PDF` 或 `%!PS` 的当场判失败，
   绝不把失败包装成成功交付。
4. **不能无损就明说**——阴影、透明、特殊填充可能被展开或栅格化；
   已转曲的文字不会复原成可编辑文字；颜色模式 CMYK/RGB 一律不动。

## 工作流

### 第 1 步：预检

```
python scripts/cdr2ai.py check 文件.cdr --json
```

看三件事：容器类型（RIFF/zip）、版本代码、体积。zip 容器会自动解出内层 RIFF 头。
版本 18+ 时告诉用户只有 CorelDRAW 原生链路能处理。

### 第 2 步：转换

```
python scripts/cdr2ai.py convert 文件.cdr --out ./输出目录 --mode edit --json
```

- `--mode edit` 编辑优先（默认）：保留文字可编辑
- `--mode outline` 外观优先：先转曲再导出（仅 CorelDRAW 和 Inkscape 链路支持）

脚本按优先级自动选链路，报告里注明实际走了哪条：

1. **CorelDRAW COM 自动化**（保真度最高，原生 AI）——本机装有 CorelDRAW 时首选，
   `SaveAs(路径, cdrAI=1305)` 原生导出；转曲通过遍历 `cdrTextShape` 对象逐个
   `ConvertToCurves` 实现；同时导出 PDF 副本供预览和字体提取
2. **Inkscape**——CDR→PDF，`--export-text-to-path` 实现转曲，PDF 兼容格式打包为 .ai
3. **LibreOffice**——CDR→PDF 兜底，不支持转曲，报告里会明说

多页处理：CorelDRAW 链路导出单个 AI（页面映射为画板）；LibreOffice/Inkscape
链路按原页序拆成多个 `原名_P页码.ai`，不遗漏、不擅自合并。

### 第 3 步：核验与交付

脚本自动完成：AI 文件头校验、各页 PNG 预览渲染、字体清单提取（标注是否嵌入）、
`转换报告.md` + `report.json`。交付时把产物表格 + 报告的「需人工复核」逐条转述给用户，
提醒打开预览图核对构图、文字和颜色。

### 第 4 步：边界处理

- CorelDRAW 打开时卡在字体确认弹窗 → 让用户先手动打开该文件一次、装好字体再转
- 用户要求「完全无损」→ 明确说自动转换做不到，两条路：有 CorelDRAW 的同事直接另存，
  或接受转换报告里标注的差异清单
- 缺字体且用户选编辑优先 → 报告里列出来，建议改外观优先重转一次
- 文件打不开/损坏 → 如实报错并说明原因，不交付伪装成成功的文件

## 环境依赖

- **CorelDRAW**（Windows COM，实测 CorelDRAW Graphics Suite 2022 可用，过滤器常量
  从本机类型库实测导出：cdrAI=1305 / cdrPDF=1333）
- **pypdf + pymupdf**：多页拆分、预览渲染、字体提取（转换环境已装好）
- Inkscape / LibreOffice 为可选兜底，没有也不影响前两条链路
