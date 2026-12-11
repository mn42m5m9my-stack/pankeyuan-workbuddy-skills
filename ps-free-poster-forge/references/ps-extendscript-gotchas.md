# Photoshop ExtendScript 踩坑清单

这份清单里的每一条都是实测踩出来的。改动 `build-psd.mjs` 之前先读一遍，能省掉几小时排查。

## 一、调用方式：不要走 COM

`New-Object -ComObject "Photoshop.Application"` 在多数企业安全策略下会被拦截（PowerShell 报 COM 实例化失败）。

**可用方式**：直接把 `.jsx` 作为参数传给可执行文件。

```bash
"/path/to/Photoshop.exe" "/abs/path/task.jsx"
```

PS 已经在运行时，它会把这个脚本转交给主进程执行，**窗口只是短暂被唤醒，不需要用户点任何按钮**。PS 未运行时则会先启动 PS 再执行，速度慢一些。

### 关键：PS 是单实例异步执行

命令行**立刻返回**，脚本还在 PS 里跑。表现为 `spawnSync` 的 `status` 恒为 `1`，很容易误判成失败。

正确做法：让脚本把进度写进日志文件，命令行侧轮询日志直到出现终态标记。

```js
const deadline = Date.now() + 240000;
while (Date.now() < deadline) {
  const txt = fs.existsSync(logPath) ? fs.readFileSync(logPath, 'utf8') : '';
  if (/PNG saved/.test(txt)) break;
  if (/^ERROR/m.test(txt)) break;
  await new Promise((r) => setTimeout(r, 500));
}
```

## 二、编码：jsx 必须带 UTF-8 BOM

不带 BOM 时，脚本里的中文（图层名、文档名、文本内容）会变成乱码，甚至导致解析失败。

```js
fs.writeFileSync(jsxPath, '\uFEFF' + jsx, 'utf8');
```

## 三、路径：一律转正斜杠

ExtendScript 的 `new File()` 对 Windows 反斜杠转义敏感，拼接后容易丢字符。统一转成 `/`：

```js
const toPosix = (p) => p.replace(/\\/g, '/');
```

另外**中文路径本身没问题**，实测 `D:/workbuddy存储路径/.../task.jsx` 可正常执行。真正的风险是把含中文的路径当作命令行参数传给 `python` 等程序时可能静默失败——所以 jsx 与日志放在系统临时目录（`os.tmpdir()`）更稳。

## 四、`SolidColor.rgb.hex` 赋值会抛「内部错误」

PS 2024（25.x）里这样写必定失败，且报错信息只有一句「内部错误」，毫无指向性：

```js
var c = new SolidColor();
c.rgb.hex = "C9A24B";   // ✗ 内部错误
```

必须改成 RGB 三分量赋值：

```js
var h = String(hexStr).replace("#", "");
var c = new SolidColor();
c.rgb.red   = parseInt(h.substr(0, 2), 16);
c.rgb.green = parseInt(h.substr(2, 2), 16);
c.rgb.blue  = parseInt(h.substr(4, 2), 16);
```

## 五、`textItem.antiAliasMethod` 已废弃

```js
t.antiAliasMethod = AntiAlias.SHARP;   // ✗ PS 2024 报错
```

删掉即可，默认抗锯齿效果已经够用。

## 六、图层顺序：背景必须先置入

先 `doc.layerSets.add()` 建文字组、再置入背景，**背景会盖住整组文字**，导出的 PNG 上什么都看不见，但图层检查却一切正常——这是最容易误判的一坑。

正确顺序：

1. 置入背景 → 重命名为 `BG_主视觉`
2. `doc.layerSets.add()` 建 `排版层`
3. 逐个添加文字 / 矩形图层

## 七、背景缩放要按实际置入宽度算

置入图的原始像素宽不一定是画布宽，直接 `resize(100, 100)` 会错。

```js
var b = bg.bounds;
var cw = b[2].as("px") - b[0].as("px");
var s = (canvasWidth / cw) * 100;
bg.resize(s, s, AnchorPosition.TOPLEFT);
var b2 = bg.bounds;
bg.translate(-b2[0].as("px") + offsetX, -b2[1].as("px") + offsetY);
```

缩放后必须重新读 `bounds` 再平移，否则会带着缩放前的偏移量。

## 八、日志文件：不存在时 `open("a")` 会静默失败

ExtendScript 的追加模式在文件不存在时不会自动创建，`open` 失败但**不抛异常**，结果就是「脚本跑了，日志一片空白」。

```js
if (f.exists) { f.open("a"); } else { f.open("w"); }
```

## 九、错误必须自己捕获并写日志

任何未捕获异常都会让脚本静默中断，命令行侧只能看到「没有日志」。所以整段逻辑包在 `try/catch` 里，并把 `e.message` 和 `e.line`（行号）都写出来——行号是定位问题的关键。

```js
catch (e) { log("ERROR " + e.message + " @line " + e.line); }
```

## 十、保存选项

```js
var psdOpts = new PhotoshopSaveOptions();
psdOpts.layers = true;            // 必须，否则压平
psdOpts.embedColorProfile = true;
doc.saveAs(new File(psdPath), psdOpts, false, Extension.LOWERCASE);

var pngOpts = new PNGSaveOptions();
pngOpts.compression = 6;
doc.saveAs(new File(pngPath), pngOpts, true, Extension.LOWERCASE);  // true = 存副本，不改变当前文档
```

保存到不存在的目录会失败，命令行侧要先 `mkdir -p` 出目录。

## 十一、清理：不要碰用户正在编辑的文档

如果要在脚本里关闭文档，必须用严格的白名单匹配文档名，**绝不能遍历关闭所有文档**：

```js
if (/^测试|^海报_/.test(d.name) === false) continue;
```

## 十二、验证图层可编辑性

生成完想确认文字是不是真文本层，用一段只读脚本 dump 结构：

```js
try {
  if (l.kind === LayerKind.TEXT) {
    log(l.name + " | " + l.textItem.font + " | " + Math.round(l.textItem.size.as("px")) + "px");
  }
} catch (e) {}
```

输出里能看到具体的 PostScript 字体名和字号，就说明是可编辑文本。
