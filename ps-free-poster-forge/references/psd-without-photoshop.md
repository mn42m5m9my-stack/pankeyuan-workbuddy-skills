# 不用 Photoshop 直接写 PSD：原理与实测坑

纯 JavaScript 生成图层可编辑的 PSD，全程不碰 Photoshop。
这份文档记录它为什么能行、以及踩过的每一个坑。改造脚本前必读。

代码位置：渲染核心在 `scripts/core.mjs`，`build-psd-cloud.mjs`（单尺寸）和
`build-multisize.mjs`（多尺寸）都是它的薄壳 CLI。改逻辑改 `core.mjs`，别改壳。

## 依赖与自举

| 包 | 作用 | 备注 |
|---|---|---|
| `ag-psd` | 读写 PSD 二进制 | 只写结构，不做渲染 |
| `@napi-rs/canvas` | 文字与图形栅格化 | 原生模块，有预编译包 |

技能包里**不打包**这两个依赖（体积限制 3MB，光 canvas 就 10MB+）。
首次运行脚本时自动装到用户缓存目录：

```
Windows  %LOCALAPPDATA%\layered-psd-poster\deps
macOS    ~/Library/Caches/layered-psd-poster/deps
Linux    ~/.cache/layered-psd-poster/deps
```

可用 `--deps <目录>` 或环境变量 `LPP_DEPS` 覆盖。

**版本必须锁 `@napi-rs/canvas ≥ 1.0.0`。** 0.1.x 在部分平台会报
`GlobalFonts is not a constructor`（原生绑定与 JS 包装版本不匹配），而且装上去之后
直接 `require` 就炸，连 try/catch 都来不及。脚本里做了版本校验 + 强制重建。

## 五个必须知道的坑

### 1. 文本层必须自带像素缓存，否则 PS 打开是空白

只写文本描述符（`TySh` 块）不写图层像素，PS **不会**在打开时重绘文本。
表现是：图层在、能双击改字、但画面上什么都没有。用户会以为文件坏了。

所以每个文本层都要：先用 canvas 把字画出来 → 裁到墨迹范围 → 作为该层的
`imageData` 写入，`left`/`top` 设成裁切偏移。

```js
layer = {
  name, left: inkLeft, top: inkTop,
  text: { /* 描述符：可编辑性靠它 */ },
  imageData: { width, height, data },   // 可见性靠它
}
```

### 2. 文本 transform 的 ty 是**基线**，不是顶端

`text.transform = [1,0,0,1,x,y]` 里的 y 是首行基线。用 PS 自己保存的文件验证过：
24pt 字放在 `position=[50,100]`，transform 就是 `[1,0,0,1,50,100]`，而墨迹上沿在 15px
（100 − 85 ascent）。这跟 canvas 的 `textBaseline='alphabetic'` 完全一致，所以可以直接
把 spec 的 y 传进去，不需要额外补偿。

验证方法：在 PS 里复制该文本层 → `dup.rasterize(ENTIRELAYER)` → 读 `dup.bounds`，
与 canvas 算出的墨迹 bbox 比较。两者 top/bottom 一致即证明基线对上了。

### 3. 图层自身 left/top 决定位置，imageData 的尺寸决定图层尺寸

如果给一个 900×700 的整幅像素却把 `left/top` 设成 67/158，PS 会把整幅图从那儿开始贴，
图层范围变成 (67,158)–(967,858)，超出画布。正确做法是**先裁到墨迹，再把 left/top 设成裁切偏移**。

### 4. 可变字体会把字重降级

PS 打开 PSD 时如果字体是可变字体（如 `NotoSerifSC-VF.ttf`），会把 `NotoSerifSC-Bold`
强制渲染成 ExtraLight。文件表面看正常，只有量字重才发现。

解法：换成**同设计的静态家族**。思源系列正好一一对应：

| 可变字体（不可用） | 静态等价（可用） |
|---|---|
| `NotoSerifSC-*` | `SourceHanSerifSC-*` |
| `NotoSansSC-*` | `SourceHanSansCN-*` |

脚本会自动改写字体重名并打印提示。实测 `SourceHanSerifSC-Bold/SemiBold`、
`SourceHanSansCN-Bold/Light`、`HarmonyOS_Sans_SC_*`、`MiSans-*`、`STZhongsong` 全部正确保留字重。

### 5. `PSD` 的 children[0] 是**最下层**，不是最上层

PSD 文件里的图层记录是**从底到顶**写的：`children[0]` 是最底下那层，数组最后一个才是 PS
图层面板里显示在最上面的那层。

所以 spec 的 `layers`（同样从底到顶）**不需要反转**，直接 `children: layers` 就行；
背景层要放在数组最前面，文字组在最后。

怎么自查（不用开 PS）：PSD 里每层的 unicode 名字是 UTF-16BE，按记录顺序排列，
拿字节偏移就能看出顺序：

```python
data = open('x.psd','rb').read()
for n in ['BG_底色','装饰层','文字层']:
    print(n, data.find(n.encode('utf-16-be')))   # 偏移必须依次递增
```

等价做法：`ag-psd` 的 `readPsd().children` 顺序就是文件顺序，打印出来第一个必须是最底层。

**踩过的坑**：v1.4.5 之前这里写反了——按「children[0] 是最上层」处理，组和组内各
`reverse()` 一次，三个 BG 层又 `push` 到数组末尾，等于把背景写成了最后一个记录。
结果 PS 打开看到的是最上面一层纯色底，文字全被压在下面，交付的等于废文件。
**预览 PNG 完全正常**，所以只比对 PNG 永远发现不了，必须查图层顺序。

### 6. 背景层必须在画文字**之前**取快照

这是最隐蔽的一个坑，因为它不影响任何一张预览图，只在 PS 里暴露。

画布（`preview` canvas）上依次叠：背景 → 遮罩 → 各文字层。如果等全部画完再
`getImageData(0,0,W,H)` 当作 `BG_主视觉` 的像素，背景层里就烘焙了**所有文字**。
交付出去的文件在 PS 里关掉文本层，字还在——那文本层就是摆设，整个技能的卖点直接归零。

正确顺序：

```
drawBackground()  →  scrim  →  getImageData 存 bgLayerData  →  逐层画文字
```

怎么自查：把 PSD 读回来，统计 `BG_主视觉` 里的近白像素数（`rgb` 三项都 > 235）。
深色背景的稿子如果出现成片上万个，就是被烘焙了——纯背景只会有零星高光点（实测 14 个）。

## 字体解析策略

PostScript 名 → 字体文件的映射按这个顺序找：

1. 精确族名 + 字重（`SourceHanSerifSC` + `Bold` → `SourceHanSerifSC-Bold.otf`）
2. 归一化匹配（忽略 `-` `_` 空格，解决 `HarmonyOS_Sans_SC_Light` 这类没有连字符的命名）
3. 可变字体别名（`NotoSerifSC` → `SourceHanSerifSC`）
4. CN/SC 互通（`SourceHanSansCN` ↔ `SourceHanSansSC`）
5. 同族内**最接近字重**（按 100–900 排序找最近，并打印替代提示）
6. 全都找不到 → 用微软雅黑/黑体兜底渲染像素，PSD 里**保留用户写的原名**

第 6 条很重要：不能把字体名改成一个不存在的名字，也不能悄悄改成雅黑——用户
在 PS 里会以为字体正确。保留原名 + 明确提示，让用户自己决定装字体还是换字体。

**优先选择非可变字体文件**：扫描时给 `-VF` 结尾的文件打 `variable` 标记，选字体时
同族有静态版就绝不选可变版。

## 性能

| 环节 | 耗时 |
|---|---|
| 冷启动（含装依赖） | 约 11 秒（装依赖 10 秒） |
| 热运行 1080×1440 / 12 层 | 约 0.5–1.4 秒 |
| 对照：PS 路线同样的活 | 约 40 秒 |

慢的部分是逐层 `getImageData` 扫墨迹 bbox。层数上百时可以考虑按 `measureText`
估算 bbox 再局部渲染，目前没这个必要。

## 已知限制

- **背景是普通图层，不是智能对象**。ag-psd 只支持*读* `placedLayer`，不支持写。
  要双击换图的智能对象只能走 PS 路线
- **PSD 不打包字体**。用户机器上没有该字体时，PS 会回退到默认字体。这是 PSD 格式的固有限制
- **不做混合模式、蒙版、图层样式**。这些在 PS 里手加
- **中文标点的挤压（标点悬挂/避头尾）不复现**。canvas 逐字排版与 PS 的段落合成器有细微差异，
  标题类短文本看不出差别，长段正文会有
- **字距实现是逐字绘制**。`tracking` 非 0 时会丢失西文对字的 kerning（如 `AV`、`To`）。
  标题类可忽略，正文类建议 `tracking: 0` 让它整串绘制

## 验收清单

改完脚本，至少跑完这四项：

1. `node build-psd-cloud.mjs spec.json` 能出 PSD + PNG，报告里图层数对得上
2. **查图层顺序**：`BG_底色` 在文件字节里必须最先出现，`文字层` 最后（见坑 5 的脚本）
3. PS 打开 PSD → 图层面板里文本层标记是「T」，双击能改字；背景在**最下面**，文字在最上面
4. PS 里复制一个文本层、加一个字、读 bounds：**top/bottom 不应变化**（基线没漂）
5. PS 导出合成 PNG，与原 PNG 做像素比对：**平均差应为 0**
