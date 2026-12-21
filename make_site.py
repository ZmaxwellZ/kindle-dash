# -*- coding: utf-8 -*-
"""
把渲染好的 PNG 组装成 GitHub Pages 能发布的静态站点。

设计要点：
- 时钟和日期不再画进图片，改由网页里的 JS 实时显示（每分钟一更新，秒级准确，不会冻结）
- 图片只负责天气 / 空气质量 / 倒数日 / 新闻这些慢信息，高 624px
- 600x624 的图 + 176px 的时钟区 = 正好 800px，跟 Kindle 屏幕一致，不出现滚动条
- 图片地址带时间戳，绕开 Pages 固定的 10 分钟缓存

用法：python dashboard.py --once --no-clock && python make_site.py
"""
import json
import os
import shutil

from PIL import Image

BASE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(BASE, "dist")

# 时钟区总高度（含顶到第一条分隔线）。图片被裁掉 176px，网页补回 176px。
CLOCK_BLOCK_H = 176

HTML = """<!DOCTYPE html>
<html><head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="{refresh}">
<meta name="viewport" content="width=600">
<title>看板</title>
<style>
html,body{{margin:0;padding:0;background:#fff;}}
#clock{{padding-top:10px;height:{clock_h}px;overflow:hidden;
       text-align:center;font-family:Arial,Helvetica,sans-serif;color:#000;}}
#t{{font-size:104px;line-height:112px;font-weight:bold;}}
#d{{font-size:25px;line-height:38px;color:#2d2d2d;}}
#rule{{height:2px;background:#8c8c8c;margin:0 32px 6px 32px;}}
#p{{display:block;width:600px;height:{img_h}px;border:0;}}
</style>
</head>
<body>
<div id="clock"><div id="t">--:--</div><div id="d">&nbsp;</div></div>
<div id="rule"></div>
<img id="p" src="dashboard.png" width="600" height="{img_h}" alt="dashboard">
<script>
(function(){{
  var W=['星期日','星期一','星期二','星期三','星期四','星期五','星期六'];
  var t=document.getElementById('t'),d=document.getElementById('d'),p=document.getElementById('p');
  var last='';
  function pad(n){{return n<10?'0'+n:''+n;}}
  function tick(){{
    var n=new Date();
    var s=pad(n.getHours())+':'+pad(n.getMinutes());
    if(s!==last){{
      last=s;
      t.innerHTML=s;
      d.innerHTML=n.getFullYear()+'年'+(n.getMonth()+1)+'月'+n.getDate()+'日  '+W[n.getDay()];
    }}
  }}
  tick();
  setInterval(tick,5000);
  // 每次重载都换地址取图，绕开 Pages 的 10 分钟缓存
  p.src='dashboard.png?v='+(new Date()).getTime();
}})();
</script>
</body></html>
"""


def main():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    refresh = int(cfg.get("refresh_seconds", 300))

    src = os.path.join(BASE, "out", "dashboard.png")
    if not os.path.exists(src):
        raise SystemExit("找不到 out/dashboard.png，先跑 python dashboard.py --once --no-clock")

    with Image.open(src) as im:
        w, h = im.size
    if h > 800 - CLOCK_BLOCK_H:
        raise SystemExit(
            "图片高 %dpx，看起来不是 --no-clock 版本（会显示两个时钟），请重新渲染" % h)

    os.makedirs(DIST, exist_ok=True)
    shutil.copy(src, os.path.join(DIST, "dashboard.png"))
    with open(os.path.join(DIST, "index.html"), "w", encoding="utf-8") as f:
        f.write(HTML.format(refresh=refresh, clock_h=CLOCK_BLOCK_H - 10, img_h=h))

    print("站点已生成: %s  图片 %dx%d + 时钟区 %dpx = %d  刷新 %ds"
          % (DIST, w, h, CLOCK_BLOCK_H, h + CLOCK_BLOCK_H, refresh))


if __name__ == "__main__":
    main()
