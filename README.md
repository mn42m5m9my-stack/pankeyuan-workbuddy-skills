# WorkBuddy 自制技能集合

> 本仓库收录 18 个由本人制作 / 本机创建的 WorkBuddy 技能，供各类 agent 安装复用。
> 来源：本机 `~/.workbuddy/skills/` 导出并脱敏，导出日期 2026-12-11。

## 安装

```bash
git clone --depth 1 https://github.com/mn42m5m9my-stack/pankeyuan-workbuddy-skills.git
cp -r pankeyuan-workbuddy-skills/*/ ~/.workbuddy/skills/
```

也可只取单个技能：

```bash
cp -r pankeyuan-workbuddy-skills/<技能名> ~/.workbuddy/skills/
```

## 目录

| 技能 | 用途 |
| --- | --- |
| `expo-booth-area-count` | 从展会/展馆平面图图片中统计展位数量并计算总面积。适用于用户上传展位平面图（如家博会、车展、展馆排位图）要求“数一下展位有几个、总面积是多少”的场景。包含读图规则（宽×深约定、通道 |
| `buddy-gas-station-checkin` | 领取 WorkBuddy 每日积分（Buddy加油站 / 今日礼包签到）。当用户说“帮我签到”“领一下今日积分”“今天签到领了吗”“以后每天自动领积分”“设置每天自动签到”，或提到 |
| `cdr-to-ai` | 用户上传 CorelDRAW 的 CDR 设计文件、需要转成 Illustrator 可打开可编辑的 AI 格式时使用。先预检文件版本与风险，再自动选择转换链路（本机 CorelD |
| `ai-poster-prompt` | 写 AI 海报提示词，专攻 OC 渲染、玻璃拟态、金色战报三种风格。触发词：海报提示词、poster prompt、战报海报、业绩战报、玻璃拟态卡片、3D 渲染海报、产品主视觉。 |
| `browser-automation-cdp` | 浏览器自动化与网页抓取（Browser Automation / Web Scraping）— 用 Chrome DevTools Protocol 驱动本机真实 Chrome 或 |
| `ps-free-poster-forge` | 不装 Photoshop，直接拿到图层可编辑的 PSD 源文件，不是一张图。主视觉、展会KV、展板、易拉宝、朋友圈、小红书、公众号封面、电商banner、促销图，给内容和尺寸就出图 |
| `layered-psd-poster` | 把主视觉素材排成图层可编辑的 Photoshop PSD 海报。当用户要做海报、主视觉、展会展板、朋友圈图、印刷稿，并且需要能继续精修的 PSD 源文件时使用；也用于把已有背景图批 |
| `image-to-3d-scene-pro` | 标准版 image-to-3d-scene 的进阶版。给一张 3D 场景参考图，自动探测并接管本机 Cinema 4D / Blender，脚本驱动搭建模型、保存原生 .c4d / |
| `image-to-3d-scene` | 把一张 3D 场景参考图重建成可编辑的场景工程文件。视觉解析产出结构化 scene.json，再确定性导出 glTF 2.0（.glb/.gltf）、OBJ/MTL，并生成 Cin |
| `openmontage` | 开源 agentic 视频制作系统：12 条生产管线、100+ 工具、700+ 制作知识文件，可从参考视频反推流程并渲染成片。触发词：OpenMontage、做视频流水线、把视频拆 |
| `jsdesign-ui-from-image` | 把一张（或一整套）界面截图还原成可逐层编辑的设计稿，主输出是 .sketch 文件——Figma 和即时设计都能直接拖进去打开，文字可改、形状可上色、图标是矢量。另附设计标注、切图 |
| `huaxia-goods-upload` | 把「品牌文件夹（产品图 + 表格）」自动录入华夏家博会后台的商品管理：打开『新增商品』弹窗，按商品名称把产品图与表格行一一对应，自动选择城市/展届/商户、填写商品名称、描述、型号、 |
| `live-script-compliance` | 直播违禁话术纠正，是一款专业的直播话术违禁词检测与替换工具，能够自动识别你上传的直播脚本中所有违禁词，并从《广告法》《反不正当竞争法》等法律法规以及抖音、快手等平台规则多个维度精准 |
| `delivery-no-pseudoblock` | 交付前伪阻断 / 缓干闸门（通用行为级纪律）。任何一次向用户交付结果之前（present_files、写最终总结、下结论、状态汇报、向用户提问或征询）必须真加载并实跑本技能，对整条 |
| `poster-batch-refresh` | 把一届展会用的整套海报（PSD / AI 混合尺寸）批量改成下一届——替换时间、地址、主题、届次等文字与二维码，自动缩字防溢出、防跑版，导出成图并另存改好的源文件。触发词：海报换届 |
| `threejs-3d-scene` | 见 SKILL.md |
| `psd-batch-fill-pro` | 免费版 psd-batch-fill 的付费进阶版，同时支持 Photoshop 的 PSD 与 Illustrator 的 AI 两种制作文件。PSD 走出图：按一份模板和一张产 |
| `psd-batch-fill` | 按一份 PSD 模板和一张产品表批量出图，逐行替换产品图、商品名、卖点与价格，每个产品导出一张独立海报，并自动处理居中、背景徽章对齐、图文间距与价格溢出。触发词：批量套版、批量换图 |

## 脱敏说明

导出时对以下内容做了占位符替换，技能逻辑保持不变但**可能需要你按本机环境重新配置**：

- 本机用户目录 → `<USER_HOME>`
- 公司 / 品牌名称 → `<COMPANY>` / `<BRAND_A>`
- 邮箱、手机号、内网 IP → `<EMAIL>` / `<PHONE>` / `<LAN_IP>`
- 本机录屏 / 素材目录 → `<RECORDING_FILE>` / `<WORK_ASSETS>`

被排除的文件类型：`node_modules`、`.git`、`__pycache__`、二进制图片 / 字体 / PSD / AI / 视频 / `package-lock.json`。如某技能依赖这些资源，请从原环境补齐。

## 声明

技能作者字段保留原文；若作者非仓库所有者，版权归原作者所有。
