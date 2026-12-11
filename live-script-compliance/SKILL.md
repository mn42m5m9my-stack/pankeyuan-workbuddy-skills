---
name: live-script-compliance
display_name: 直播违禁话术纠正
display_name_en: Live Script Compliance
display_name_zh: 直播违禁话术纠正
description: 直播违禁话术纠正，是一款专业的直播话术违禁词检测与替换工具，能够自动识别你上传的直播脚本中所有违禁词，并从《广告法》《反不正当竞争法》等法律法规以及抖音、快手等平台规则多个维度精准标注每条违禁词的风险等级与具体违规依据，同时为你提供合规的替换话术，并详细解释为什么原词不能用、替换后的词为什么安全，帮助主播和运营团队在开播前快速规避封号、限流、罚款等风险，让每一场直播都安心合规。 触发场景：用户提供直播话术、带货口播稿、招商话术、直播间脚本，要求查违禁词、查违规表述、合规体检、话术过审、话术合规检查、改写直播话术、给主播改稿。
description_zh: 直播违禁话术纠正，是一款专业的直播话术违禁词检测与替换工具，能够自动识别你上传的直播脚本中所有违禁词，并从《广告法》《反不正当竞争法》等法律法规以及抖音、快手等平台规则多个维度精准标注每条违禁词的风险等级与具体违规依据，同时为你提供合规的替换话术，并详细解释为什么原词不能用、替换后的词为什么安全，帮助主播和运营团队在开播前快速规避封号、限流、罚款等风险，让每一场直播都安心合规。
description_en: Live Script Compliance is a professional livestream script prohibited-term detector and rewriter. It automatically identifies every prohibited term in the script you upload, and from multiple dimensions — the Advertising Law, the Anti-Unfair Competition Law, and platform rules from Douyin, Kuaishou and beyond — precisely labels each violation with its risk level and the specific legal basis. It then provides compliant replacement wording and explains in detail why the original wording cannot be used and why the replacement is safe, helping host and operations teams avoid account bans, traffic restrictions and fines before going live, so every session is compliant and peace of mind.
displayNameZh: 直播违禁话术纠正
displayNameEn: Live Script Compliance
descriptionZh: 直播违禁话术纠正，是一款专业的直播话术违禁词检测与替换工具，能够自动识别你上传的直播脚本中所有违禁词，并从《广告法》《反不正当竞争法》等法律法规以及抖音、快手等平台规则多个维度精准标注每条违禁词的风险等级与具体违规依据，同时为你提供合规的替换话术，并详细解释为什么原词不能用、替换后的词为什么安全，帮助主播和运营团队在开播前快速规避封号、限流、罚款等风险，让每一场直播都安心合规。
version: 1.0.1
agent_created: true
---

# 直播违禁话术纠正

## 概述

把一段直播话术做合规体检，产出四件东西：**标红版原文**、**不改变原义的替换稿**、**逐条替换理由**、**自包含 HTML 报告**。

核心设计是「脚本召回 + 模型裁决」双层。脚本负责穷举遍历保证不漏词，模型负责读上下文判断真假并写出等义替换。**两者缺一不可**，不得跳过任一层。

---

## 工作流程（四段式，不得跳步）

### Step 1 · 运行扫描脚本

```bash
cd ~/.workbuddy/skills/live-script-compliance
python3 scripts/scan.py 话术.txt -o /tmp/findings.json --print-summary
```

也支持直接传文本：`python3 scripts/scan.py --text "话术内容" -o /tmp/findings.json`

脚本输出两个数组：
- `findings` —— 无白名单命中的高置信候选
- `likely_false_positives` —— 命中白名单、脚本层存疑的条目（**不是丢弃，是待模型裁决**）

### Step 2 · 读取 findings JSON

**只读 findings JSON，不要读 `references/rules.json` 全文。** scan.py 已把命中规则的 `basis`（依据）、`context_hint`（语义判定提示）、`default_replacement`（默认候选替换）、`severity`（风险档位）内联进每条 finding。规则库全文约 3.5k 行，内联后上下文消耗降一个数量级。

同时加载 `references/adjudication-guide.md`（裁决指南，含 20 个裁决示例）。

### Step 3 · 模型语义裁决 → 写裁决 JSON

逐条读 findings（**包括 `likely_false_positives`**），判定并写出裁决文件 `/tmp/adjudications.json`：

```json
[
  {
    "rule_id": "ADV-EXTREME-001",
    "matched_text": "全网最低",
    "verdict": "violation",
    "rewritten_sentence": "这款墙布是本场直播间的专属价，199 元一平米。",
    "reason_why_replace": "「全网最低」属《广告法》第九条绝对化用语，且无法举证与全网比价（第九十七条可处 20 万至 100 万罚款）。原文想表达的是「现在买最划算」，这句保留了「专属价 + 具体价格」的推销力度。",
    "reason_why_safe": "「本场直播间专属价」是描述本场直播的真实价格安排，属商家可自行控制并可举证的事实，不涉及与其他经营者的比较，因此不落入第九条禁止的绝对化用语范围。",
    "note": ""
  }
]
```

**`matched_text` 必须与 finding 里的 `matched_text` 完全一致** —— report.py 靠 `(rule_id, matched_text)` 双键把裁决匹配回 finding。缺这个字段会导致裁决静默失效：报告能生成，但看不到任何替换理由。

`verdict` 三种取值：
- `violation` —— 确认违规，进替换稿，标红
- `compliant` —— 脚本报了但经判断不违规，不标红、不进替换稿，**但要在报告里列出并说明驳回理由**
- `unsure` —— 拿不准，进「需人工复核」区，必须写清 `note` 说明卡在哪

字段说明：
- `rewritten_sentence` —— **改写后的完整句子**（不是只改那个词）。若判定为「建议删除」而非改写（如 `LL-008` 保证赚钱类），此字段可为空串
- `reason_why_replace` —— 为什么这么替换（依据）
- `reason_why_safe` —— 替换后的词为什么没问题（对照依据反向论证）
- `note` —— 补充说明，可空

### Step 4 · 渲染报告 + 会话内结论

```bash
python3 scripts/report.py --findings /tmp/findings.json \
  --text-file 话术.txt \
  --annotations /tmp/adjudications.json \
  --revised-file /tmp/revised.txt \
  -o /tmp/report.html
```

同时在会话内给出结论摘要：**总命中数 → 按档位分布 → 最重要的 3 条 → 完整替换稿 → 报告文件路径**。

---

## 强制约束

### 不得跳过脚本直接凭感觉找词

四条理由：

1. **召回率不可控** —— 模型读 3000 字话术找违规点是注意力分配问题，长句中段违规词最易漏。脚本是穷举遍历，召回确定。实测：一句 5 个违规点模型通常只报 2–3 个。
2. **变体谐音会漏** —— `zui好`、`最.好` 人眼和模型都容易放过，正则一抓一个准。
3. **模型的「礼貌性偏见」系统性漏报** —— 模型倾向把「看起来合理」的判合规（如「我们做过 3000 多套案例」），不会去核验是否需要标注出处。**脚本把每个候选强制推到模型面前，模型必须逐条表态，「沉默」不被允许** —— 这是逐条表态机制相对自由发挥的结构性优势。
4. **标红需要精确偏移量** —— 模型只能「大致指一下」，而核心价值是精确标红到字。偏移只能由脚本算。

### 必须逐条表态

每条 finding（含 `likely_false_positives`）都要有裁决结果，不允许省略。跳过的条目等于漏报。

### 允许补充，但必须可定位

模型可补充脚本漏掉的（`extra_findings`），但必须**精确引用原文片段**。render 时用原文精确匹配定位，匹配不到则降级到「待人工确认」区，不进标红区。

### 替换必须保留原义与推销力度

不能把「最好」改成「不错」就完事——那是正确的废话。每条替换都要承接原句承载的推销意图，同时满足：

- **不改变原义**：句子的信息量、语气强度、卖点的说服力都要保住
- **不改变数字**：价格、期限、销量等数字不能变（报告的自检区会自动比对）
- **不丢失销售要点**：品牌、型号、价格、权益关键词必须还在

三条自检由 `scripts/report.py` 自动执行并展示在报告的「自检」区块：
① **残留风险** —— 用同一套规则库重扫改写句，仍命中 A 档即为残留
② **数字漂移** —— 比对原句与改写句的数字集合，**方向不对称**：多出一定是错（凭空新增），缺失可能是有意替换掉违规表述（标为「需确认」而非直接判错）
③ **销售要点** —— 原句的价格/权益类关键词在改写句中消失即提示丢失

---

## 语义裁决规则

完整版见 `references/adjudication-guide.md`，以下是必须掌握的核心：

### 白名单命中项默认判误伤，但要读完整句意

脚本的白名单是「我们认为大概率合规」的先验，不是免死金牌。必须读完整句再判：

- 「免费停车」+ 商圈确实提供 → 合规
- 「免费设计」但实际绑定签单 → 违规
- 「最后一天」+ 活动确实 8 号结束 → 合规
- 「最后一天」+ 后台无对应期限 → 违规

### 同一句多规则命中时，分别给依据，不要合并

一句话踩了三条规则就该有三条独立的「为什么这么替换 + 为什么安全」。三条的依据、档位、替换方向可能完全不同，合并会丢掉信息。

### 特殊规则的处理

| 规则 | 处理方式 |
|---|---|
| `C-AI-004` | **不是禁用，是「须标识」**。模型要检查直播画面是否有显著位置的「AI生成」/「虚拟主播」标签；没有才判定违规。依据：《人工智能生成合成内容标识办法》2025-09-01 施行 |
| `C-RB-002` / `C-RB-001` | 真人 + AI 辅助的半驻播模式**合规**，不能一律判违规。模型要看画面是否有真人实时出镜与互动 |
| `FRAUD-001` / `FRAUD-002` | **建议删除，不是改写**。涉及刷单诈骗/传销/封建迷信，换个说法解决不了 |
| `LL-008` | 同上，「保证赚钱」「扶持流量」属承诺类高风险，改写无效 |
| `ADV-PROMISE-002` | 只匹配**绝对化的零增项承诺**。主动披露「不含水电人工、增项另计」是诚实合规做法，**不应标红** |
| `PF-II-010` | 用投诉威胁促单属不当营销；但正常告知维权途径（平台客服、12315）**不算违规** |

### 未核实条款不得作为依据

网传「抖音 7 月 1 日《数字人/虚拟主播直播管理规定》」中的具体条款（标签不小于画面 2%、每 2 小时真人出镜 10 分钟）**未在抖音官方规则中心检索到原文**。引用给商家时须单独标注「待核实，请勿作为依据引用」。

---

## 输出规范

报告须包含这几块，缺一不可：

1. **顶部免责说明** —— 本工具非平台预审结论，具体判定以平台审核与监管执法为准；A 档命中项需人工复核
2. **概览** —— 总命中数、A/B/C 档分布、需人工复核数
3. **原文标红版** —— 逐字标红，底色按档位区分（A 红 / B 橙 / C 灰蓝）
4. **逐条问题清单** —— 规则 ID、档位徽章、命中文本、原句、依据、裁决结论、替换稿、两条理由
5. **被驳回项** —— 脚本报了但判定合规的条目及驳回理由（不标红，但要让用户看到）
6. **完整替换稿** —— 可直接复制使用的整段话术
7. **自检区** —— 残留风险 / 数字漂移 / 销售要点丢失
8. **需人工复核区** —— A 档全部、`verdict=unsure`、资质证书类、检测数据类
9. **本工具无法覆盖的风险** —— 画面/字幕/背景板/AI 标识/挂机录播等非文本风险（文本扫不出来）

---

## 参考文件

| 文件 | 用途 | 何时读 |
|---|---|---|
| `references/rules.json` | 规则库，54 条（A 24 / B 23 / C 7）。**唯一事实源** | 不要读全文，读 findings 内联字段 |
| `references/rules.md` | 规则库人类可读镜像，含执法案例库 | 需要向用户解释依据时 |
| `references/whitelist.json` | 白名单表，含豁免理由 | 裁决存疑项时 |
| `references/adjudication-guide.md` | 裁决指南 + 20 个裁决示例 | **Step 3 必读** |
| `references/test_samples.txt` | 回归语料，10 组 | 验证脚本行为时 |

## 维护约定

### 发布前必跑引用自检

平台发布审核会校验「SKILL.md 引用的文件是否真实存在于资产包内」，引用了包内不存在的文件会被判为「**内置文件缺失**」并直接驳回。

```bash
python3 scripts/rules_export.py --check-refs   # 有缺失返回退出码 1
```

该命令扫描所有 `.md` 文件里出现的文件名引用，逐个核对包内是否存在同名文件（`scripts/`、`references/`、`references/` 三个位置都算）。

**任何改动文档后都应跑一次**，不要等平台驳回才发现断链。历史上就发生过一次：架构设计文档里的渲染器命名（render）与实现落地后的实际文件名（report）不一致，导致整包被驳回。

### 运行时产物占位文件

`findings.json` / `adjudications.json` / `revised.txt` 是运行时输出（写到 `/tmp/`），但文档里以裸文件名出现。为兼容平台「按裸文件名匹配」的检测口径，包内 `references/` 放了同名占位文件。

**这三个文件保留在包内是防御性措施**：平台实际驳回记录只列出了渲染器脚本（`render`）一项，说明 `/tmp/xxx` 这类绝对路径引用并未被计入缺失。但服务端匹配逻辑未公开，保留占位可覆盖「按裸文件名匹配」这一未验证分支，误判成本远小于再驳回一次。

改文档时不要删它们。



### 规则 ID 变更时必须同步别名表

`scripts/whitelist.py` 的 `LEGACY_RULE_ALIASES` 保存「旧规则 ID → 语义等价的新规则 ID 组」映射。白名单按 `applies_to` 限定生效，**若新增规则与某个旧 ID 语义相同，必须把它加进别名表**，否则白名单会静默失效（表现为「明明写了白名单，却还是被标红」）。

判断是否需要补别名：新增规则的 `title` / `sample_bad` 与某个旧 ID 的语义高度重合时，就补。

### 谐音与变体词的处理边界

采用「高频枚举 + 模型 `extra_findings` 兜底」，不做全量谐音词典。枚举的高价值分隔符集（`C-VE-002`）：

```
\s . · - _ ~ , ， ! ！ ? ？ / ／ | ｜
```

包含中英文标点与斜杠、竖线。新增绕审手法时往这个集合里加字符即可。

### C 档规则的扩充入口

C 档 30 条相对偏少。扩充入口是每次实际使用的误报/漏报记录 —— 落到 `references/rules.json`（若新表述属某类违规的变体，加到该规则的 `variants`）或新增规则条目（若属全新场景）。

### 未核实条款的处理

`verification` 字段区分 `confirmed` / `unverified`。未核实条款**不得进入 `basis` 数组**，只能放 `notes`，报告里单独标注「待核实，请勿作为依据引用」。

网传「抖音 7 月 1 日《数字人/虚拟主播直播管理规定》」中的具体条款（标签不小于画面 2%、每 2 小时真人出镜 10 分钟）属于此类。

---

## 脚本

| 脚本 | 职责 |
|---|---|
| `scripts/scan.py` | 召回层。读 rules.json，正则扫描，白名单降级，输出 findings JSON。**不做语义判断** |
| `scripts/whitelist.py` | 白名单表与命中校验。命中后 finding 不删除，移入 `likely_false_positives` 并附豁免理由 |
| `scripts/report.py` | 渲染层。读 findings + adjudications，生成自包含 HTML。**标红偏移全部来自 scan.py 的 start/end** |
| `scripts/selftest.py` | 回归自测，72 条断言 |

脚本原则：**不做语义判断，不做替换决策**。脚本只负责召回、定位、提供上下文、标注不确定性。裁决与改写是模型的职责。

## 白名单为何不直接丢弃命中项

因为平台按语义判定，不是按关键词。白名单只是「我们认为大概率合规」的先验。静默丢弃会造成不可见漏报 —— 而漏报比误报更致命（商家拿「已合规」报告开播，踩 A 档就是 100 万罚款）。降级保留 + 强制表态，是把判断权交给更合适的一方。
