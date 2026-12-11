---
name: buddy-gas-station-checkin
slug: buddy-gas-station-checkin
displayName: "WorkBuddy 每日签到领积分"
display_name: "WorkBuddy 每日签到领积分"
display_name_en: "WorkBuddy Daily Check-in & Points Claim"
version: "1.0.0"
summary: "通过本机登录态直调官方接口领取 WorkBuddy 每日积分（Buddy加油站签到），幂等、不碰界面、无需扫码，附每日自动签到自动化配置方法"
description_zh: "领取 WorkBuddy 每日积分（Buddy加油站 / 今日礼包签到）。当用户说“帮我签到”“领一下今日积分”“今天签到领了吗”“以后每天自动领积分”“设置每天自动签到”，或提到 WorkBuddy 积分不够、断签、连续签到天数时使用。通过本机登录态直接调用官方签到接口，幂等、不碰界面、无需扫码。"
description_en: "Claim WorkBuddy daily points (Buddy Gas Station check-in). Use when the user says 'check me in', 'claim today's points', 'did I check in today', 'set up automatic daily point claiming', or mentions running low on WorkBuddy points, breaking a check-in streak, or consecutive check-in days. Calls the official check-in API directly with the locally stored login token: idempotent, no UI automation, no QR scan."
license: "MIT"
description: "领取 WorkBuddy 每日积分（Buddy加油站 / 今日礼包签到）。当用户说“帮我签到”“领一下今日积分”“今天签到领了吗”“以后每天自动领积分”“设置每天自动签到”，或提到 WorkBuddy 积分不够、断签、连续签到天数时使用。通过本机登录态直接调用官方签到接口，幂等、不碰界面、无需扫码。"
agent_created: true
---

# WorkBuddy 每日签到领积分

## 背景（先说清楚为什么这么做）

客户端左下角「领积分 / 签到」按钮**点不了**：自动化引擎是文字型 Agent，只有读文件、跑命令、访问网页、调技能这些工具，看不见桌面窗口，也没有点击 UI 的能力。UI 自动化（模拟点击）版本一改就废，还容易误点。

签到本质就是**一次带登录态的 HTTP 请求**，所以绕开界面直接调接口。

## 核心事实（已实测）

| 项 | 值 |
|---|---|
| 登录态文件（macOS） | `~/Library/Application Support/CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info` |
| 登录态文件（Windows） | `%LOCALAPPDATA%\CodeBuddyExtension\Data\Public\auth\workbuddy-desktop.info` |
| Token 字段 | `auth.accessToken`（明文 JSON，`account.uid` 作 X-User-Id） |
| 域名 | 取 `auth.domain`，实测 `www.codebuddy.cn`（**不是** `copilot.tencent.com`，那个 404） |
| 查状态 | `POST /v2/billing/meter/checkin-activity-status` |
| 执行签到 | `POST /v2/billing/meter/daily-checkin` |
| 请求头 | `Authorization: Bearer <accessToken>`、`X-User-Id: <uid>`、请求体 `{}` |

响应结构（snake_case，都在 `data` 里）：
`today_checked_in` / `streak_days` / `today_credit` / `daily_credit` / `total_credits` / `is_streak_day` / `checkin_dates` / `activity_name`

**幂等性**：先查 `today_checked_in`，为 true 直接跳过。服务端对重复签到返回 `code=10001 "今天已签到"`，不会多领、不会扣分。

**Token 生命周期**：`expiresIn` 60 天、`refreshExpiresIn` 90 天。只要经常开客户端，登录态会自动刷新。读不到 token 或返回 401 时，让用户手动打开一次 WorkBuddy 即可恢复。

**积分规则**（活动名"Buddy加油站"，规则可能调整，以接口返回为准）：7 天一个周期，第 1–6 天每天 100 分，第 7 天 1000 分。

## 用法

```bash
# 正常领取（查状态 → 未领则领）
python3 ~/.workbuddy/skills/buddy-gas-station-checkin/scripts/checkin.py

# 只看今天领了没，不动积分
python3 ~/.workbuddy/skills/buddy-gas-station-checkin/scripts/checkin.py --status

# 机器可读（自动化任务用这个）
python3 ~/.workbuddy/skills/buddy-gas-station-checkin/scripts/checkin.py --json
```

退出码：`0` 成功（含"今天已领"）/ `2` 登录态缺失或过期（需开客户端）/ `3` 其他失败

日志追加在脚本同目录 `checkin.log`。

## 安全红线

- `accessToken` 等同登录密码：**只读、不打印、不上传、不写进任何对外内容**。脚本只输出脱敏形态 `eyJhbGci...KSFg`。
- 不改写、不删除登录态文件；不杀客户端进程、不切账号。
- 运行前清掉 `http_proxy`/`https_proxy` 等环境变量（本机代理可能被拒）。脚本已内置处理。

## 故障排查

| 现象 | 处理 |
|---|---|
| 退出码 2 / 提示登录态过期 | 打开 WorkBuddy 客户端停留几秒刷新登录态，再重跑 |
| 接口 404 | 域名写错了，确认用的是 `auth.domain` 里的值 |
| 返回 `code=10001` | 正常，今天已领过，不是错误 |
| 想改签到时间 | 改对应自动化任务的 rrule，不用动脚本 |
