# 字体：界面名 → PostScript 名

`spec.json` 里的 `font` 字段要填 **PostScript 名**，填界面显示的family名（如「思源宋体 CN」）会失败或回退到默认字体。

## ⚠️ 首选静态字体，不要用 Noto 系

`NotoSerifSC-*` 和 `NotoSansSC-*` 在多数 Windows 机器上以**可变字体**（`NotoSerifSC-VF.ttf`）安装。
PS 打开含这类字体的 PSD 时，会把字重**强制降级成 ExtraLight**——文件看着正常，量字重才发现。

改用同设计的**静态思源家族**，视觉几乎无差别，字重准确保留：

| 想用 | 改用 |
|---|---|
| `NotoSerifSC-Bold` | `SourceHanSerifSC-Bold` |
| `NotoSansSC-Regular` | `SourceHanSansCN-Regular` |

`build-psd-cloud.mjs` 会自动做这个改写并打印提示，`build-psd.mjs`（PS 路线）不会——PS 路线请自己写静态家族名。

## 中文字体（实测可用）

| 界面名 | PostScript 名 | 适用场景 |
|---|---|---|
| 思源宋体 SC | `SourceHanSerifSC-Bold` | **主标题首选**，静态家族，字重准确 |
| | `SourceHanSerifSC-SemiBold` | 主标题次选 |
| | `SourceHanSerifSC-Medium` / `-Regular` / `-Light` | 副标、引言 |
| 思源黑体 CN | `SourceHanSansCN-Bold` | 强调性副标、数据 |
| | `SourceHanSansCN-Medium` / `-Regular` / `-Light` | 小字标签、说明文字 |
| 小米 MiSans | `MiSans-Bold` / `-Demibold` / `-Medium` / `-Normal` / `-Light` | 科技感、年轻化版式 |
| 鸿蒙 HarmonyOS Sans SC | `HarmonyOS_Sans_SC_Bold` / `_Medium` / `_Regular` / `_Light` | 数字、日期等需要现代感的元素 |
| Noto Serif SC（可变） | `NotoSerifSC-Bold` 等 | ⚠️ 会降级字重，不推荐 |
| Noto Sans SC（可变） | `NotoSansSC-Bold` 等 | ⚠️ 同上 |
| 华文中宋 | `STZhongsong` | 传统感、政务风（静态，字重正常） |

## Windows 字重文件名的自动归并

Windows 把字重粘在文件名后面，没有 `[-_ ]` 分隔符，例如 `msyh.ttc` / `msyhbd.ttc` / `msyhl.ttc` 其实是同一个字体族的三个字重。如果按文件名建索引，它们会被当成三个互不相关的族，于是 `MicrosoftYaHei-Bold` 查不到，被误判「字体缺失」而用可变 Noto 兜底——像素形状跟 PSD 里记的字体名就对不上了。

`scripts/core.mjs` 已内置归并表（`FILE_WEIGHT`）与 PostScript 族别名（`PS_ALIAS`），下面这些写法都能命中真实文件，且 PSD 里仍记录合法的 PostScript 名：

| spec 里写 | 实际渲染文件 | PSD 里记录 |
|---|---|---|
| `MicrosoftYaHei-Bold` | `msyhbd.ttc` | `MicrosoftYaHei-Bold` |
| `MicrosoftYaHei` | `msyh.ttc` | `MicrosoftYaHei` |
| `Arial-Black` | `arialbd.ttf` | `Arial-Black` |
| `SimSun` / `SimHei` / `Impact` | 同名文件 | 原名 |

命中文件别名的层**不会**被改写成 `msyh-Bold` 这种 PS 不认识的名字；只有可变字体族 → 静态等价族的改写（如 `NotoSerifSC-*` → `SourceHanSerifSC-*`）才动 `psdName`。

## 字体搭配原则

- **衬线主标题 + 无衬线正文**：最稳的高级感公式（`SourceHanSerifSC-Bold` + `SourceHanSansCN-Light`）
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
