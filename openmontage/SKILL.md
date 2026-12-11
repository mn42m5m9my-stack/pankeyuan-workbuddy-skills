---
name: openmontage
display_name: "OpenMontage 视频生产系统"
display_name_en: "OpenMontage Video Production System"
version: "1.0.0"
author: "OpenMontageInc"
agent_created: true
description: "开源 agentic 视频制作系统：12 条生产管线、100+ 工具、700+ 制作知识文件，可从参考视频反推流程并渲染成片。触发词：OpenMontage、做视频流水线、把视频拆成制作流程、批量出视频、Remotion 渲染。"
description_zh: "一套完整的视频生产链路：从参考视频反推分镜与风格，经脚本、配音、素材、合成、渲染到成片。共 12 条管线（口播、产品片、动画、混剪等），100 多个 Python 工具按 7 个维度评分选型，141 个技能文件承载创意决策与质检标准。本技能是 WorkBuddy 的入口，实际执行需进入项目目录调用 backlot 与 tools。"
description_en: "A complete agentic video production system: reverse-engineer a reference video into shots and style, then run script, voice, assets, compositing and render through 12 pipelines with 100+ scored Python tools and 141 production-knowledge skills. This entry skill routes WorkBuddy to the local project."
examples_zh:
  - "用 OpenMontage 照着这个视频做一条 30 秒产品短片"
  - "帮我把这条口播视频拆成可复用的制作流程"
  - "批量生成 5 条不同文案的产品视频"
examples_en:
  - "Use OpenMontage to make a 30s product film based on this reference video"
  - "Break this talking-head video into a reusable production pipeline"
  - "Batch-produce 5 product videos with different copy"
---

# OpenMontage

本技能只是入口。真正的项目在磁盘上：

```
D:\workbuddy存储路径\2026-11-17-14-44-56\OpenMontage
```

## 开工前必读

1. 先读项目根目录的 `AGENT_GUIDE.md`，它规定了调用顺序与不可跳过的步骤。
2. 再读 `skills/INDEX.md`，那是 141 个技能文件的分类索引（core / creative / meta / pipelines）。
3. `PROJECT_CONTEXT.md` 说明项目约束与当前状态。

## 环境（2026-11-17 实测）

- Python 3.13.14，`pip install -r requirements.txt` 已完成（fastapi / uvicorn / openai / pythainlp / python-dotenv 等）
- Node v22.22.2，`remotion-composer/node_modules` 已装 199 包 / 307MB，remotion CLI 可用
- FFmpeg 9.0.2 已装，但**不在当前 shell 的 PATH 里**，调用前需手动加：
  ```
  <USER_HOME>\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0.2-full_build\bin
  ```
- 工具注册表实测：**164 个工具，37 个可用**（audio_energy、audio_probe、scene_detect、video_analyzer、visual_qa、audio_mixer、composition_validator、frame_sampler、pixabay_music 等纯本地能力）
- 另外 **127 个不可用**，全部是云服务类（azure_stt、dashscope_asr、mistral_stt、elevenlabs、bfl_api 等），原因是没有 API key。要做 AI 配音、语音识别、AI 生图前必须先配 `.env`。

## 常用入口

```bash
cd "D:/workbuddy存储路径/2026-11-17-14-44-56/OpenMontage"

python -m backlot open                    # 打开本地看板，列出所有项目
python -m backlot open <project-id>       # 单个制作项目的实时进度板
python scripts/backlot_simulate_run.py    # 没有项目时看一次模拟运行

python -c "from tools.tool_registry import registry; import json; registry.discover(); print(json.dumps(registry.provider_menu(), indent=2))"
```

## 边界

- 视频渲染耗时长，先跑单条验证再批量化。
- 需要模型 API（Gemini / OpenAI / ElevenLabs 等）时，检查 `.env`，没有 key 就如实告知用户，不要假装能出片。
- 生成物落在项目的 `backlot/` 与各 production 目录下，不要输出到技能目录。
