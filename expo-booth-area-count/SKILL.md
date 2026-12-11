---
name: expo-booth-area-count
description: 从展会/展馆平面图图片中统计展位数量并计算总面积。适用于用户上传展位平面图（如家博会、车展、展馆排位图）要求“数一下展位有几个、总面积是多少”的场景。包含读图规则（宽×深约定、通道数字识别）、逐排裁剪放大流程、以及汇总输出 CSV 的做法。
agent_created: true
---

# 展位平面图统计（数量 + 面积）

## 适用场景
用户给一张展位平面图（jpg/png），问：
- 展位有几个？
- 总面积是多少？
- 某个区（A区/B区）有多少个、多少平米？

## 核心读图规则（先确认，别猜）

1. **每个展位框内通常有两个黑色数字**：
   - **框的下边/左下数字 = 展位宽度（m）**
   - **框的右边/中部数字 = 展位进深（m）**
   - 面积 = 宽 × 深
2. **红色或带 `m` 的数字（3m / 4m / 5m）= 通道宽度**，不计入面积。
3. 编号在框的顶部（或左上），格式如 `A13` / `B07`。
4. 柱网、楼梯、扶梯、服务台、中空、平台 = 非展位，不计。
5. 编号可能有断号（A04、A14 缺失等）属正常，按图中实际画出的框计数。
6. **务必做一致性校验**：同一排的宽度之和应相等（展馆同一区域宽度固定）。若不等，说明读错，回头放大重读。

## 操作流程

### 1. 落盘图片
把用户给的图片（可能在微信临时目录或剪贴板目录）复制到工作区，再用 PIL 取尺寸：
```
python -c "from PIL import Image; img=Image.open('map.jpg'); print(img.size)"
```

### 2. 定位各排的水平边界（省时间的关键）
用像素行暗度剖面找出展位的水平分隔线，避免盲目裁图：
```python
from PIL import Image
img = Image.open('map.jpg').convert('L')
x0,y0,x1,y1 = 100,400,1600,1260
sub = img.crop((x0,y0,x1,y1)); W,H = sub.size
data = sub.tobytes()
for y in range(H):
    base = y*W
    cnt = sum(1 for x in range(W) if data[base+x] < 120)
    if cnt > 600:            # 阈值按图宽调整
        print(y0+y, cnt)
```
输出的一串 y 就是各排的顶/底边线，两线之间 = 一排展位。

### 3. 分块裁剪放大逐排读
按上一步的行列表裁 `img.crop(...)`，再 `resize(2~3x, Image.LANCZOS)` 存盘，逐张读。
- 一排太宽就左右各切一半。
- 标签/数字仍看不清就再放大到 4~6x 只切标签那一小条。
- 用 `Read` 工具查看每张裁剪图，肉眼转录编号与两个数字。

### 4. 校验“是否重复粘贴”
有的海报会把同一块平面图复制多次。用滑窗 MAD 比对快速判断：
```python
from PIL import Image, ImageChops
def mad(P,Q):
    d=ImageChops.difference(P,Q); v=list(d.getdata()); return sum(v)/len(v)
# MAD < 3 说明两块内容几乎完全相同（复制粘贴）
```

### 5. 汇总
按排列表格：排别 / 编号 / 宽 / 深 / 面积，写 UTF-8-BOM 的 CSV（Excel 打开不乱码），
并在末尾追加“合计”行。用 `present_files` 呈现 CSV。

## 输出话术
- 先给总数与总面积（单位 m²）。
- 再给分区/分排小计。
- **若图中编号有重复或断号，必须如实说明**，并给出“去重后唯一编号数”。

## 坑
- 图片经微信/剪贴板复制常带只读属性，编辑前 `chmod u+w`。
- `pytesseract / paddleocr / easyocr` 安装体积大且易超时；直接用视觉读放大图更稳。
- `numpy` 未必可用，上面用 `tobytes()` 纯 Python 统计即可。
