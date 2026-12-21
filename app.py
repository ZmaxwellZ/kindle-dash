# -*- coding: utf-8 -*-
"""
Kindle 看板的公网版入口（适配 Render / 任意支持 Python 的 PaaS）

与本地版 dashboard.py 的区别：
- 端口从环境变量 PORT 读（Render 会注入），监听 0.0.0.0
- 不跑后台定时线程，改成「请求时渲染 + 内存缓存」：
  Kindle 每 5 分钟来一次请求 -> 触发一次渲染 -> 返回 PNG
- 渲染失败时继续返回上一张图，不会给 Kindle 看到报错页

本地调试：
    python app.py            # 然后浏览器打开 http://127.0.0.1:8000/
"""
import json
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import dashboard as D

BASE = D.BASE
CFG_PATH = os.path.join(BASE, "config.json")
FALLBACK_PNG = os.path.join(BASE, "out", "dashboard.png")

# 缓存有效期（秒）。比页面的 300 秒刷新短一点，
# 保证 Kindle 每次刷新都能拿到新图，而不是拿到恰好快过期的旧图。
TTL = 240

_lock = threading.Lock()
_state = {"ts": 0.0, "png": None}


def load_cfg():
    with open(CFG_PATH, encoding="utf-8") as f:
        return json.load(f)


def get_png(force=False):
    """返回 PNG 字节。TTL 内直接给缓存，过期则重新渲染。"""
    with _lock:
        fresh = _state["png"] and (time.time() - _state["ts"] < TTL)
        if fresh and not force:
            return _state["png"]
        try:
            path = D.build(load_cfg(), verbose=True)
            with open(path, "rb") as f:
                _state["png"] = f.read()
            _state["ts"] = time.time()
        except Exception:
            print("渲染失败:\n" + traceback.format_exc(), flush=True)
            if _state["png"] is None:
                # 进程刚起来就失败：试着读上次落盘的图
                if os.path.exists(FALLBACK_PNG):
                    with open(FALLBACK_PNG, "rb") as f:
                        _state["png"] = f.read()
                else:
                    raise
        return _state["png"]


def page(cfg, img_ok=True):
    refresh = 30 if not img_ok else cfg.get("refresh_seconds", 300)
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta http-equiv="refresh" content="{refresh}">
<meta name="viewport" content="width=600">
<title>看板</title>
<style>html,body{{margin:0;padding:0;background:#fff;}}
img{{display:block;width:600px;height:800px;}}</style>
</head><body><img src="/dashboard.png?t={int(time.time())}" alt="dashboard"></body></html>""".encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "KindleDash"
    protocol_version = "HTTP/1.0"   # 老 Kindle 浏览器对 keep-alive 支持差，直接短连接

    def _send(self, code, ctype, body, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path in ("/", "/index.html"):
                cfg = load_cfg()
                try:
                    get_png()
                    body = page(cfg, True)
                except Exception:
                    body = page(cfg, False)
                self._send(200, "text/html; charset=utf-8", body)
            elif path in ("/dashboard.png", "/dash.png"):
                png = get_png()
                self._send(200, "image/png", png)
            elif path == "/healthz":
                self._send(200, "text/plain; charset=utf-8", b"ok")
            elif path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            else:
                self._send(404, "text/plain; charset=utf-8", b"not found")
        except Exception:
            print("请求处理失败:\n" + traceback.format_exc(), flush=True)
            try:
                self._send(500, "text/plain; charset=utf-8", b"render error")
            except Exception:
                pass

    do_HEAD = do_GET

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)


def main():
    port = int(os.environ.get("PORT", 8000))

    # 启动时先渲染一次，避免第一个访客等太久；失败也不影响启动
    def warm():
        try:
            get_png(force=True)
            print("启动预热完成", flush=True)
        except Exception:
            print("启动预热失败（会在首个请求时重试）", flush=True)

    threading.Thread(target=warm, daemon=True).start()

    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    srv.daemon_threads = True
    print("服务已启动，端口 %d" % port, flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
