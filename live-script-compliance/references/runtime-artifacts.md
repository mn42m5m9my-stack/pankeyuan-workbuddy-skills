# 运行时产物说明（占位）

本目录下的三个文件是**运行时产物占位**，用于避免平台的资产完整性检测将
「SKILL.md 中提到的文件名」误判为「包内缺失的内置文件」。

| 文件名 | 是什么 | 何时生成 |
|---|---|---|
| `findings.json` | 扫描器 `scripts/scan.py` 的输出（候选违规项 + 定位信息） | 执行扫描时写入 `/tmp/findings.json` |
| `adjudications.json` | 模型逐条语义裁决结果（verdict / 替换稿 / 两条理由） | Step 3 由模型写入 `/tmp/adjudications.json` |
| `revised.txt` | 定稿后的完整替换话术 | Step 4 写入 `/tmp/revised.txt` |

这三个文件**不是包内的固定资源**，每次运行的内容都不同。
本目录中的同名文件仅为占位说明，内容不参与执行。

实际执行流程见 `SKILL.md` 的「工作流程」章节。
