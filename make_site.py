# -*- coding: utf-8 -*-
"""
把渲染好的 PNG 组装成 GitHub Pages 能发布的静态站点。

产物：
    dist/index.html        —— 一页 <img> + meta refresh，老 Kindle 浏览器也能跑
    dist/dashboard.png     —— 600x800 灰度图

用法：python dashboard.py --once && python make_site.py
"""
import datetime
import json
import os
import shutil

BASE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(BASE, "dist")


def main():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    refresh = int(cfg.get("refresh_seconds", 300))

    src = os.path.join(BASE, "out", "dashboard.png")
    if not os.path.exists(src):
        raise SystemExit("找不到 out/dashboard.png，先跑 python dashboard.py --once")

    os.makedirs(DIST, exist_ok=True)
    shutil.copy(src, os.path.join(DIST, "dashboard.png"))

    # 用渲染时间做版本号，绕过 Pages 的固定缓存
    stamp = datetime.datetime.fromtimestamp(os.path.getmtime(src)).strftime("%Y%m%d%H%M%S")

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta http-equiv="refresh" content="{refresh}">
<meta name="viewport" content="width=600">
<title>看板</title>
<style>
html,body{{margin:0;padding:0;background:#fff;}}
img{{display:block;width:600px;height:800px;border:0;}}
</style>
</head><body><img src="dashboard.png?v={stamp}" alt="dashboard"></body></html>
"""
    with open(os.path.join(DIST, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    print("站点已生成: %s (版本 %s, 刷新 %ds)" % (DIST, stamp, refresh))


if __name__ == "__main__":
    main()
