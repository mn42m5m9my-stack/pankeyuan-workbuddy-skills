#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地桥 —— 把工作目录里的 spec 与切图暴露给即时设计插件。

用法：
    python serve.py <工作目录> [--port 8791]

工作目录约定：
    <工作目录>/specs/*.json      页面 spec（插件从这里读）
    <工作目录>/assets/**/*.png   切图（spec 里 src 相对工作目录）
    <工作目录>/img/*.png        原始示意图（仅用于比对，可选）

零依赖，只用标准库。退出用 Ctrl+C。
"""
import argparse
import json
import os
import socket
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


def count_nodes(children):
    n = 0
    for c in children or []:
        n += 1
        n += count_nodes(c.get("children"))
    return n


def collect_pages(root):
    spec_dir = os.path.join(root, "specs")
    pages = []
    if not os.path.isdir(spec_dir):
        return pages
    for fn in sorted(os.listdir(spec_dir)):
        if not fn.lower().endswith(".json"):
            continue
        path = os.path.join(spec_dir, fn)
        try:
            with open(path, "r", encoding="utf-8") as f:
                spec = json.load(f)
        except Exception as e:
            pages.append({"file": "specs/" + fn, "name": fn + "（解析失败）",
                          "nodes": 0, "error": str(e)})
            continue
        page = spec.get("page") or {}
        meta = spec.get("meta") or {}
        pages.append({
            "file": "specs/" + fn,
            "name": page.get("name") or meta.get("title") or fn,
            "nodes": count_nodes(page.get("children")),
            "w": page.get("w"),
            "h": page.get("h"),
        })
    return pages


class Handler(SimpleHTTPRequestHandler):
    root = "."

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=Handler.root, **kwargs)

    def end_headers(self):
        # 插件 UI 是独立渲染进程，必须放开 CORS，否则 fetch 会被拦
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        path = unquote(self.path.split("?")[0])
        if path == "/api/pages":
            payload = {
                "root": os.path.abspath(Handler.root),
                "pages": collect_pages(Handler.root),
            }
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/ping":
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, fmt, *args):
        # 精简日志，只留路径与状态码
        sys.stderr.write("  %s %s\n" % (self.command, self.path))


def pick_port(preferred):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", preferred))
        s.close()
        return preferred
    except OSError:
        s.close()
        for p in range(preferred + 1, preferred + 20):
            try:
                s2 = socket.socket()
                s2.bind(("127.0.0.1", p))
                s2.close()
                return p
            except OSError:
                continue
    raise RuntimeError("找不到可用端口")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="工作目录（包含 specs/ 与 assets/）")
    ap.add_argument("--port", type=int, default=8791)
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print("目录不存在：%s" % root)
        sys.exit(1)
    Handler.root = root

    port = pick_port(args.port)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)

    pages = collect_pages(root)
    print("=" * 56)
    print("  本地桥已启动")
    print("  地址   http://127.0.0.1:%d" % port)
    print("  目录   %s" % root)
    print("  页面   %d 页" % len(pages))
    for p in pages:
        print("         · %s  (%d 层)" % (p["name"], p["nodes"]))
    print("-" * 56)
    print("  在即时设计里打开插件 → 连接 → 勾选页面 → 生成")
    print("  停止：Ctrl+C")
    print("=" * 56)
    if port != args.port:
        print("  注意：%d 被占用，已改用 %d，插件里的地址要同步改" % (args.port, port))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
