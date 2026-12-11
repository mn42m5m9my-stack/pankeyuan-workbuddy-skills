# 字体：界面名 → PostScript 名

`spec.json` 里的 `font` 字段要填 **PostScript 名**，填界面显示的family名（如「思源宋体 CN」）会失败或回退到默认字体。

## 中文字体（实测可用）

| 界面名 | PostScript 名 | 适用场景 |
|---|---|---|
| 思源宋体 / Noto Serif SC | `NotoSerifSC-Bold` | 主标题，最稳的高级感选择 |
| | `NotoSerifSC-SemiBold` | 主标题次选 |
| | `NotoSerifSC-Medium` / `-Regular` / `-Light` | 副标、引言 |
| 思源黑体 CN | `SourceHanSansCN-Bold` | 强调性副标、数据 |
| | `SourceHanSansCN-Medium` / `-Regular` / `-Light` | 小字标签、说明文字 |
| 思源黑体 VF | `SourceHanSansSCVF-Bold` 等 | 同族可变字体版本 |
| 小米 MiSans | `MiSans-Bold` / `-Semibold` / `-Medium` / `-Regular` / `-Light` | 科技感、年轻化版式 |
| 鸿蒙 HarmonyOS Sans SC | `HarmonyOS_Sans_SC_Bold` / `_Medium` / `_Regular` / `_Light` | 数字、日期等需要现代感的元素 |
| Noto Sans SC | `NotoSansSC-Bold` / `-Medium` / `-Regular` / `-Light` | 思源黑体的另一套命名 |

## 字体搭配原则

- **衬线主标题 + 无衬线正文**：最稳的高级感公式（`NotoSerifSC-Bold` + `SourceHanSansCN-Light`）
- **全无衬线**：科技感、年轻化。主标题 `MiSans-Heavy`，正文 `MiSans-Regular`
- **日期数字**：优先 `HarmonyOS_Sans_SC_Light`，数字骨架窄、留白透气
- 一张海报**最多用 2 个字体族**，靠字重和字号拉开层次

## 字体缺失时的替代

如果 `probe-env.mjs` 报告某族缺失，按这个顺序降级：

| 想要 | 缺失时改用 |
|---|---|
| Noto Serif SC | `SourceHanSerifSC-Bold`（思源宋体另一命名）→ 系统宋体 `SimSun`（质感明显下降，不推荐做主标题） |
| Noto Sans SC | `SourceHanSansCN-Regular` → `MiSans-Regular` → `MicrosoftYaHei` |
| MiSans | `HarmonyOS_Sans_SC_Regular` → `SourceHanSansCN-Regular` |
| HarmonyOS Sans SC | `MiSans-Light` → `SourceHanSansCN-Light` |

## 探测本机实际可用字体

`probe-env.mjs` 只按文件家族名做粗略判断（Noto 等以可变字体安装时一个文件涵盖全字重，逐字重匹配文件必然误报）。

要拿到**权威清单**，让 PS 自己报：写一段只读 jsx 遍历 `app.fonts`，输出 `postScriptName | family | style`，再按关键字过滤中文族。这一步不修改任何文档，安全。

```js
var fonts = app.fonts;
for (var i = 0; i < fonts.length; i++) {
  var f = fonts[i];
  if (/Noto|SourceHan|MiSans|HarmonyOS/i.test(f.postScriptName)) {
    log(f.postScriptName + " | " + f.family + " | " + f.style);
  }
}
```

## 字距（tracking）经验值

tracking 单位是 1/1000 em，字号越大视觉影响越小：

| 元素 | 建议值 |
|---|---|
| 中文主标题 | 20–40（宋体字面本身宽松，别加太多） |
| 中文副标 | 100–160 |
| 中文小字 | 160–200 |
| 英文全大写标签 | 300–460（这个区间的「字距感」最像杂志） |
| 日期数字 | 40–60 |
