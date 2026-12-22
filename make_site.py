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
html,body{{margin:0;padding:0;background:#fff;overflow:hidden;
          -webkit-text-size-adjust:none;}}
/* 整页按 600x800 的固定画布排版，再由 JS 整体缩放到浏览器可视区，
   这样 Kindle 体验版浏览器的地址栏/工具栏占掉多少高度都不会出现滚动 */
#wrap{{position:absolute;top:0;left:0;width:600px;height:800px;
      -webkit-transform-origin:0 0;transform-origin:0 0;}}
#clock{{padding-top:10px;height:{clock_h}px;overflow:hidden;
       text-align:center;font-family:Arial,Helvetica,sans-serif;color:#000;}}
#t{{font-size:104px;line-height:112px;font-weight:bold;}}
#d{{font-size:25px;line-height:38px;color:#2d2d2d;}}
#rule{{height:2px;background:#8c8c8c;margin:0 32px 6px 32px;}}
#p{{display:block;width:600px;height:{img_h}px;border:0;}}
</style>
</head>
<body>
<div id="wrap">
<div id="clock"><div id="t">--:--</div><div id="d">&nbsp;</div></div>
<div id="rule"></div>
<img id="p" src="dashboard.png" width="600" height="{img_h}" alt="dashboard">
</div>
<script>
(function(){{
  var W=['星期日','星期一','星期二','星期三','星期四','星期五','星期六'];
  var wrap=document.getElementById('wrap');
  var t=document.getElementById('t'),d=document.getElementById('d'),p=document.getElementById('p');
  var last='', off=0;
  var TZ=8;  // 北京时间 = UTC+8

  // 把 600x800 的画布等比缩放到当前可视区，铺满且不滚动
  function fit(){{
    var vw=window.innerWidth||600, vh=window.innerHeight||800;
    var k=Math.min(vw/600, vh/800);
    if(!(k>0)) k=1;
    wrap.style.webkitTransform='scale('+k+')';
    wrap.style.transform='scale('+k+')';
    wrap.style.left=Math.max(0,(vw-600*k)/2)+'px';
    wrap.style.top=Math.max(0,(vh-800*k)/2)+'px';
  }}
  fit();
  window.onresize=fit;
  window.onorientationchange=fit;
  setInterval(fit,10000);

  function pad(n){{return n<10?'0'+n:''+n;}}
  // Kindle 浏览器报的是 UTC，且设备时钟可能跑偏：
  // 先按服务器 Date 头校正时间，再统一用 UTC 分量 +8 小时算北京时间，完全不看设备时区
  function bjDate(){{return new Date((new Date()).getTime()+off+TZ*3600000);}}

  function tick(){{
    var n=bjDate();
    var s=pad(n.getUTCHours())+':'+pad(n.getUTCMinutes());
    if(s!==last){{
      last=s;
      t.innerHTML=s;
      d.innerHTML=n.getUTCFullYear()+'年'+(n.getUTCMonth()+1)+'月'+n.getUTCDate()+'日  '+W[n.getUTCDay()];
    }}
  }}

  // Kindle 的亚马逊服务已停，设备自身时钟常常跑偏。
  // 这里读服务器响应头里的 Date，算出与服务器的偏差，之后按偏差本地走字。
  function sync(){{
    try{{
      var x=new XMLHttpRequest();
      x.open('GET','tick.txt?_='+(new Date()).getTime(),true);
      x.onreadystatechange=function(){{
        if(x.readyState!==4) return;
        var hdr=x.getResponseHeader('Date');
        if(hdr){{
          var server=Date.parse(hdr);
          if(!isNaN(server)) {{ off=server-(new Date()).getTime(); last=''; tick(); }}
        }}
      }};
      x.send(null);
    }}catch(e){{}}
  }}

  tick();
  sync();
  setInterval(tick,5000);
  setInterval(sync,600000);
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
    # 给页面对时用的小文件，页面只关心它的响应头 Date
    with open(os.path.join(DIST, "tick.txt"), "w", encoding="utf-8") as f:
        f.write("ok\n")

    print("站点已生成: %s  图片 %dx%d + 时钟区 %dpx = %d  刷新 %ds"
          % (DIST, w, h, CLOCK_BLOCK_H, h + CLOCK_BLOCK_H, refresh))


if __name__ == "__main__":
    main()
