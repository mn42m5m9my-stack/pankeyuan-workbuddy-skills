# Sketch 文件格式速查

`.sketch` 本质是个 zip，里面全是 JSON。Figma 和即时设计都按这个结构解析。
改 `scripts/sketch_export.py` 时对照这份，别去猜。

## 目录结构

```
document.json            顶层，只存页面引用
meta.json                版本信息 + 页面/画板索引
user.json                视图状态（滚动位置、缩放）
pages/<UUID>.json        每页内容，画板都在这里
images/<sha1>.png        图片，被 _ref 引用
previews/preview.png     缩略图（可选，导入时显示）
```

## 三个容易踩的坑

**① 子层坐标是相对的。** `group` / `artboard` 里图层的 `frame.x/y` 相对父级原点。
把绝对坐标直接写进 group 会让整个子树偏移父级的位置。反过来，平移子层时**不要递归**——
孙层已经相对它自己的父级了，再减一次就错两倍。

**② 所有枚举和颜色都是对象，不是字符串。** 渐变 stop 写成 `"color": "#FFF"` 会被静默忽略，
必须 `{"_class":"color","alpha":1,"red":1,"green":1,"blue":1}`（0~1 浮点）。

**③ 文字内容同时存在两处。** `attributedString`（真正渲染的）和
`style.textStyle.encodedAttributes`（默认样式）。两处都要写，且要一致。

## 必填字段（按 `_class`）

| _class | 必填 |
|---|---|
| `document` | `do_objectID` `pages[]` `assets` |
| `page` | `do_objectID` `frame` `layers` `style` `name` |
| `artboard` | 上面全部 + `backgroundColor` `hasBackgroundColor` `includeBackgroundColorInExport` |
| `group` | `do_objectID` `frame` `layers` `style` `hasClickThrough` |
| `shapeGroup` | 上面 group 的 + `windingRule` `hasClippingMask` `clippingMaskMode`，且 `layers` 里必须有一个 `rectangle`/`oval` 子形状 |
| `rectangle` | `frame` `points[4]` `isClosed` `fixedRadius` `hasConvertedToNewRoundCorners` |
| `oval` | `frame` `points[4]`（带贝塞尔控制柄） |
| `shapePath` | `frame` `points[]` `isClosed` |
| `text` | `attributedString` `textBehaviour` `lines` `style.textStyle` `glyphBounds` |
| `bitmap` | `image._ref` `frame` `intendedDPI` `fillReplacesImage` |

## 关键取值

- `textBehaviour`：`0` 自适应宽高 / `1` 固定宽自动高 / `2` 固定宽高
- `fillType`：`0` 纯色 / `1` 渐变 / `4` 图片
- `gradientType`：`0` 线性 / `1` 径向 / `2` 角度
- `paragraphStyle.alignment`：`0` 左 / `1` 右 / `2` 中 / `3` 两端
- `border.position`：`0` 居中 / `1` 内侧 / `2` 外侧
- `resizingConstraint`：`63` 全自由，文字常用 `47`

## 渐变

`from` / `to` 是**单位坐标字符串**，格式 `"{x, y}"`，取值 0~1，相对图层自身。

```json
"gradient": {
  "_class": "gradient",
  "from": "{0.5, 0}", "to": "{0.5, 1}",
  "gradientType": 0,
  "elipseLength": 0,
  "shouldSmoothenOpacity": false,
  "stops": [
    {"_class":"gradientStop","position":0,
     "color":{"_class":"color","alpha":1,"red":0.98,"green":0.94,"blue":0.85}}
  ]
}
```

从上到下 = `from {0.5,0}` → `to {0.5,1}`。
CSS 角度换算：`dx = sin(θ)`、`dy = -cos(θ)`，`from = 0.5 - 0.5d`、`to = 0.5 + 0.5d`。

## 圆角矩形

四个 `curvePoint` 逆时针，每个点的 `cornerRadius` 都填同一个值，
再加 `fixedRadius` 和 `hasConvertedToNewRoundCorners: true`。

```json
{"_class":"curvePoint","cornerRadius":16,
 "curveFrom":"{0, 0}","curveTo":"{0, 0}",
 "curveMode":1,"hasCurveFrom":false,"hasCurveTo":false,"point":"{0, 0}"}
```

## 正圆

四个点分别在下 / 右 / 上 / 左，控制柄系数 `k = 0.2761423749`：

```json
{"_class":"curvePoint","cornerRadius":0,
 "curveFrom":"{0.5, 1}","curveTo":"{0.5, 1}","curveMode":2,
 "hasCurveFrom":true,"hasCurveTo":true,"point":"{0.5, 1}"}
```

## 文字

```json
{
  "_class": "text",
  "textBehaviour": 1,
  "layers": [],
  "attributedString": {
    "_class": "attributedString",
    "string": "一键入会",
    "attributes": [{
      "_class": "stringAttribute", "location": 0, "length": 4,
      "attributes": {
        "MSAttributedStringFontAttribute": {
          "_class": "fontDescriptor",
          "attributes": {"name": "MicrosoftYaHei", "size": 27}
        },
        "MSAttributedStringColorAttribute": {"_class":"color","alpha":1,"red":0.1,"green":0.1,"blue":0.1},
        "MSAttributedStringTextTransformAttribute": 0,
        "textStyleVerticalAlignmentKey": 0,
        "underlineStyle": 0, "strikethroughStyle": 0,
        "paragraphStyle": {"_class":"paragraphStyle","alignment":0,
                           "maximumLineHeight":35,"minimumLineHeight":35}
      }
    }]
  },
  "style": {"_class":"style", "...":"...",
            "textStyle": {"_class":"textStyle","verticalAlignment":0,
                          "encodedAttributes": {"同上，复制一份":""}}}
}
```

- 字体名是 **PostScript 名**：`MicrosoftYaHei` / `MicrosoftYaHei-Bold` / `PingFangSC-Semibold` / `Inter-Medium`
- 字距用 `kerning`（数字，像素）
- **文字不支持渐变填充**，只有纯色

## 图片

```json
{
  "_class": "bitmap",
  "image": {"_class":"MSJSONFileReference","_ref_class":"MSImageData",
            "_ref":"images/<sha1>.png"},
  "intendedDPI": 72,
  "fillReplacesImage": false
}
```

`_ref` 只要和 zip 里的条目名一致即可（不强制真算 sha1，但内容哈希能自动去重）。
圆角图片写 `fixedRadius` + `hasConvertedToNewRoundCorners`。

## 参考实现

`scripts/sketch_export.py` 是完整实现（约 500 行，纯标准库）。
验证用 `sketch_lint.py`（结构 + 坐标对账）和 `sketch_preview.py`（反渲染成 PNG）。
