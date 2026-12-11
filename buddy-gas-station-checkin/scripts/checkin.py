#!/usr/bin/env python3
"""WorkBuddy 每日签到（幂等）。

原理：客户端「Buddy加油站 → 立即领取」本质是一次带登录态的 HTTP 请求。
      只读本机登录态文件拿 accessToken，不修改、不上传任何凭据。

接口（域名取登录态里的 auth.domain，实测 www.codebuddy.cn）：
    POST /v2/billing/meter/checkin-activity-status   查今天签了没
    POST /v2/billing/meter/daily-checkin             执行签到
    请求头：Authorization: Bearer <accessToken>、X-User-Id: <uid>

用法：
    python3 checkin.py            # 查状态 -> 未签则领取
    python3 checkin.py --status   # 只看状态，不领取
    python3 checkin.py --json     # 机器可读输出

退出码：0 成功（含"今天已领"）/ 2 登录态缺失或过期 / 3 其他失败
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

STATUS_EP = "/v2/billing/meter/checkin-activity-status"
CHECKIN_EP = "/v2/billing/meter/daily-checkin"
DEFAULT_DOMAIN = "www.codebuddy.cn"

# 登录态文件候选路径（macOS 优先，兼容 Windows / Linux）
TOKEN_PATHS = [
    "~/Library/Application Support/CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info",
    os.path.expandvars(r"%LOCALAPPDATA%\CodeBuddyExtension\Data\Public\auth\workbuddy-desktop.info"),
    "~/.config/CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info",
]

LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "checkin.log")


def log(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def mask(tok):
    return f"{tok[:8]}...{tok[-4:]}" if tok and len(tok) > 16 else "***"


def load_credential():
    """返回 (token, uid, nickname, domain, path)。读不到抛 FileNotFoundError。"""
    tried = []
    for raw in TOKEN_PATHS:
        if not raw:
            continue
        path = os.path.expanduser(raw)
        if not os.path.isfile(path):
            tried.append(path)
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            tried.append(f"{path} ({e})")
            continue

        auth = data.get("auth") or {}
        account = data.get("account") or {}
        token = auth.get("accessToken") or auth.get("token") or auth.get("access_token") or ""
        if not token:
            tried.append(f"{path} (无 accessToken 字段)")
            continue
        domain = str(auth.get("domain") or DEFAULT_DOMAIN).strip() or DEFAULT_DOMAIN
        return token, str(account.get("uid") or ""), account.get("nickname") or "", domain, path

    raise FileNotFoundError("未找到可用的登录态文件：" + "；".join(tried))


def call(domain, path, token, uid, timeout=30):
    """返回 (http_status, payload)。payload 是解析后的 dict（失败时可能含 raw）。"""
    req = urllib.request.Request(
        f"https://{domain}{path}", data=b"{}", method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "X-User-Id": uid,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "WorkBuddy-DailyCheckin/1.1",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(text or "{}")
        except json.JSONDecodeError:
            return e.code, {"raw": text}


def pick(obj, *keys):
    """在嵌套结构里递归找第一个非空值。"""
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if v not in (None, "", []):
                return v
        for v in obj.values():
            r = pick(v, *keys)
            if r not in (None, ""):
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = pick(v, *keys)
            if r not in (None, ""):
                return r
    return None


def as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def describe(payload):
    """把状态/签到返回统一成结构化信息。"""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    return {
        "checked_in": bool(
            pick(data, "today_checked_in", "todayCheckedIn", "today_checked") or False
        ),
        "code": pick(payload, "code", "Code", "retcode"),
        "msg": str(pick(payload, "msg", "message", "errMsg") or ""),
        "today_credit": as_int(pick(data, "today_credit", "todayCredit", "daily_credit")),
        "streak_days": as_int(pick(data, "streak_days", "streakDays", "continuousDays")),
        "total_credits": as_int(pick(data, "total_credits", "totalCredits")),
        "is_streak_day": bool(pick(data, "is_streak_day", "isStreakDay") or False),
        "streak_bonus": as_int(pick(data, "streak_bonus_credit", "streakBonusCredit")),
        "checked_dates": pick(data, "checkin_dates", "checkinDates") or [],
        "activity": pick(data, "activity_name", "activityName") or "",
    }


def main():
    ap = argparse.ArgumentParser(description="WorkBuddy 每日签到（幂等）")
    ap.add_argument("--status", action="store_true", help="只查询状态，不领取")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        os.environ.pop(k, None)

    result = {
        "ok": False, "action": "none", "message": "", "nickname": "",
        "today_credit": None, "streak_days": None, "total_credits": None,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    def finish(code):
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        return code

    try:
        token, uid, nickname, domain, path = load_credential()
    except FileNotFoundError as e:
        result["message"] = f"{e}。请打开 WorkBuddy 客户端刷新登录态后重试。"
        log(f"✗ {result['message']}")
        return finish(2)

    result["nickname"] = nickname
    log(f"登录态已加载（{nickname or uid or 'unknown'}，token {mask(token)}）")

    # 1. 先查状态
    try:
        http, st = call(domain, STATUS_EP, token, uid)
    except Exception as e:
        result["message"] = f"状态查询失败：{e}"
        log(f"✗ {result['message']}")
        return finish(3)

    info = describe(st)
    if http == 401 or info["code"] in (401, 10002):
        result["message"] = "登录态已过期，请打开 WorkBuddy 客户端后重试。"
        log(f"✗ {result['message']}")
        return finish(2)

    result["streak_days"] = info["streak_days"]
    result["total_credits"] = info["total_credits"]

    if info["checked_in"]:
        result.update(ok=True, action="skip", message="今天已领取，跳过",
                      today_credit=info["today_credit"])
        log(f"→ 今天已领取，跳过（连续 {info['streak_days']} 天，累计 {info['total_credits']} 积分）")
        return finish(0)

    if args.status:
        result.update(ok=True, action="status-only", message="今天还未领取")
        log(f"→ 今天还未领取（连续 {info['streak_days']} 天，可领 {info['today_credit']} 积分）")
        return finish(0)

    # 2. 执行签到
    try:
        http, ck = call(domain, CHECKIN_EP, token, uid)
    except Exception as e:
        result["message"] = f"签到请求失败：{e}"
        log(f"✗ {result['message']}")
        return finish(3)

    ckinfo = describe(ck)
    if ckinfo["code"] == 10001 or (not ck.get("data") and "已签到" in ckinfo["msg"]):
        result.update(ok=True, action="skip", message="今天已领取（接口幂等）")
        log(f"→ {ckinfo['msg'] or '今天已签到，请明天再来'}")
        return finish(0)

    if ckinfo["code"] in (0, "0", None) and ck.get("code") in (0, "0", None):
        gained = as_int(pick(ck.get("data") if isinstance(ck.get("data"), dict) else ck,
                             "today_credit", "credit", "points", "reward", "amount"))
        if gained is None:
            gained = info["today_credit"]
        result.update(ok=True, action="checkin", message="领取成功",
                      today_credit=gained, streak_days=ckinfo["streak_days"] or info["streak_days"])
        log(f"✓ 领取成功：+{gained if gained is not None else '?'} 积分"
            f"（连续 {result['streak_days']} 天）")
    else:
        result["message"] = f"签到失败：{ckinfo['msg'] or ck}"
        log(f"✗ {result['message']}")
        return finish(3)

    # 3. 二次核对
    try:
        time.sleep(1)
        _, st2 = call(domain, STATUS_EP, token, uid)
        i2 = describe(st2)
        if i2["checked_in"]:
            result["total_credits"] = i2["total_credits"]
            log(f"  二次核对通过，累计 {i2['total_credits']} 积分")
        else:
            log("  ⚠ 二次核对未确认已领取，请稍后在客户端查看")
    except Exception:
        pass

    return finish(0)


if __name__ == "__main__":
    sys.exit(main())
