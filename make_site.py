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
import hashlib

from PIL import Image

BASE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(BASE, "dist")

# 时钟区总高度（含顶到第一条分隔线）。图片被裁掉 176px，网页补回 176px。
CLOCK_BLOCK_H = 170

# 行情实时覆盖层：网页端用 JSONP 直取东方财富，60 秒一刷，绕开图片 10 分钟一批的限制
QUOTE_CODES = [("1.000001", "上证", ""), ("118.AUTD", "黄金", "元/克")]

QUOTE_CSS = """
#wrap{position:relative;width:600px;height:%(img_h)dpx;}
.q{position:absolute;display:none;white-space:nowrap;background:#fff;
   font-family:Arial,'Helvetica Neue',Helvetica,sans-serif;
   line-height:26px;height:32px;overflow:visible;}
.qv{font-size:20px;font-weight:bold;color:#000;}
.qu{font-size:13px;color:#6e6e6e;margin-left:5px;}
.qc{font-size:14px;margin-left:8px;}
.qc.up{color:#282828;}
.qc.dn{color:#464646;}
"""

QUOTE_JS = """
  // ---- 行情：JSONP 直取东方财富，30 秒刷新（图片里的行情是 cron 那批的旧值，成功后盖掉） ----
  var Q=[{code:'1.000001',unit:''},{code:'118.AUTD',unit:'元/克'}];
  function fmt(v,sep){
    var s=(Math.round(v*100)/100).toFixed(2), p=s.split('.');
    if(sep){ p[0]=p[0].replace(/\\B(?=(\\d{3})+(?!\\d))/g,','); }
    return p[0]+'.'+p[1];
  }
  // 覆盖层按“基线对齐”落位：不同设备字体度量不同，不能用固定 top 猜
  function alignBox(i){
    var box=document.getElementById('q'+i);
    if(!box||box.getAttribute('ok')) return;
    var base=parseFloat(box.getAttribute('data-base'));
    if(isNaN(base)) return;
    var probe=document.createElement('span');
    probe.style.cssText='display:inline-block;width:0;height:0;vertical-align:baseline;';
    box.appendChild(probe);
    try{
      var rb=box.getBoundingClientRect(), rp=probe.getBoundingClientRect();
      var off=rp.top-rb.top;                  // 盒顶到基线的距离（当前字体实测）
      if(off>4){ box.style.top=(base-off)+'px'; box.setAttribute('ok','1'); }
    }catch(e){}
    box.removeChild(probe);
  }
  function getQuote(i,tries){
    var done=false, s=document.createElement('script');
    var cb='qz'+i+'_'+(new Date()).getTime();
    window[cb]=function(r){
      done=true;
      try{
        var dd=r&&r.data;
        if(dd&&dd.f43!==undefined&&dd.f43>0){
          var box=document.getElementById('q'+i);
          var px=Math.round(dd.f43)/100, pct=Math.round(dd.f170)/100;
          box.getElementsByTagName('span')[0].innerHTML=fmt(px,i===0);
          box.getElementsByTagName('span')[1].innerHTML=Q[i].unit;
          var c=box.getElementsByTagName('span')[2];
          c.className='qc'+(pct>=0?' up':' dn');
          c.innerHTML=(pct>=0?'\\u25b2':'\\u25bc')+Math.abs(pct).toFixed(2)+'%';
          box.style.display='block';
          alignBox(i);
        }
      }catch(e){}
    };
    function retry(){
      if(done) return;
      if((tries||0)<3){ setTimeout(function(){getQuote(i,(tries||0)+1);},5000); }
    }
    s.onerror=retry; s.onload=function(){ setTimeout(retry,1500); };
    s.src='https://push2.eastmoney.com/api/qt/stock/get?secid='+Q[i].code+
          '&fields=f43,f170,f58&cb='+cb+'&_='+(new Date()).getTime();
    document.body.appendChild(s);
    setTimeout(function(){ try{document.body.removeChild(s);}catch(e){} },15000);
  }
  function allQuotes(){ for(var i=0;i<Q.length;i++){ getQuote(i,0); } }
  try{ allQuotes(); setInterval(allQuotes,30000); }catch(e){}
"""

# 天气 / 空气 / 页脚：网页直取 open-meteo，30 分钟一刷；图片只提供版式（图标、色阶条等）
BOX_CSS = """
.ov{position:absolute;display:none;background:#fff;white-space:nowrap;
    font-family:Arial,'Helvetica Neue',Helvetica,sans-serif;
    line-height:1;overflow:visible;}
.ov .in{display:inline-block;position:relative;white-space:nowrap;}
.ov.pre .in{white-space:pre;}
.ov .adv{font-size:20px;font-weight:normal;color:#464646;margin-left:16px;}
#aqptr{position:absolute;display:none;width:0;height:0;
       border-left:5px solid transparent;border-right:5px solid transparent;
       border-bottom:7px solid #000;}
#aqline{position:absolute;display:none;width:2px;background:#fff;}
"""

BOX_STYLE = {
    "wx_temp":   "font-size:84px;font-weight:bold;color:#000;",
    "wx_desc":   "font-size:32px;font-weight:bold;color:#000;",
    "wx_feels":  "font-size:22px;color:#2d2d2d;",
    "wx_d0":     "font-size:21px;font-weight:bold;color:#191919;",
    "wx_d1":     "font-size:21px;font-weight:bold;color:#191919;",
    "wx_d2":     "font-size:21px;font-weight:bold;color:#191919;",
    "air_aqi":   "font-size:52px;font-weight:bold;color:#000;",
    "air_lv":    "font-size:25px;font-weight:bold;color:#000;",
    "air_usaqi": "font-size:15px;color:#737373;",
    "air_pm":    "font-size:18px;color:#373737;",
    "footer":    "font-size:16px;color:#787878;",
}

BOX_ORDER = ["wx_temp", "wx_desc", "wx_feels", "wx_d0", "wx_d1", "wx_d2",
             "air_aqi", "air_usaqi", "air_lv", "air_pm", "footer"]

BOX_JS = r"""
  // ---- 天气 / 空气质量 / 页脚：网页直取 open-meteo，30 分钟一刷 ----
  var WMO={0:'晴',1:'晴间多云',2:'多云',3:'阴',45:'雾',48:'冻雾',51:'小毛雨',53:'毛毛雨',
    55:'大毛雨',56:'冻毛雨',57:'冻毛雨',61:'小雨',63:'中雨',65:'大雨',66:'冻雨',67:'冻雨',
    71:'小雪',73:'中雪',75:'大雪',77:'米雪',80:'阵雨',81:'强阵雨',82:'暴雨',85:'阵雪',
    86:'强阵雪',95:'雷阵雨',96:'雷雨伴冰雹',99:'强雷雨伴冰雹'};
  var LAT=__LAT__, LON=__LON__;
  var BAR={x:__BX__,w:__BW__,top:__BT__,h:__BH__};

  function gid(i){ return document.getElementById(i); }

  // 白底框固定为图片里的那块矩形（尺寸不随字体变），只把框里的文字平移到底图基线上
  function placeBox(b){
    if(!b||b.getAttribute('ok')||b.style.display==='none') return;
    var base=parseFloat(b.getAttribute('data-base'));
    var y=parseFloat(b.getAttribute('data-y'));
    if(isNaN(base)||isNaN(y)) return;
    var inb=b.getElementsByTagName('span')[0];
    if(!inb) return;
    var probe=document.createElement('span');
    probe.style.cssText='display:inline-block;width:0;height:0;vertical-align:baseline;';
    b.appendChild(probe);
    var off=0;
    try{ off=probe.getBoundingClientRect().top-b.getBoundingClientRect().top; }catch(e){}
    b.removeChild(probe);
    if(off>2){
      inb.style.top=((base-y)-off)+'px';   // 文字基线下移/上移到 base
      b.setAttribute('ok','1');
    }
  }

  function setBox(id,html){
    var b=gid(id); if(!b) return;
    var inb=b.getElementsByTagName('span')[0];
    if(inb){ inb.innerHTML=html; } else { b.innerHTML='<span class="in">'+html+'</span>'; }
    b.style.display='block';
    placeBox(b);
  }

  // AQI 位数会变（三位/两位），名称与“US AQI”跟着 AQI 宽度右移
  function reflowAfter(id){
    var b=gid(id); if(!b) return;
    var a=gid(b.getAttribute('data-after'));
    if(!a) return;
    var sp=a.getElementsByTagName('span')[0];
    var w=sp?sp.offsetWidth:0;
    b.style.left=(a.offsetLeft+w+parseFloat(b.getAttribute('data-gap')||'0'))+'px';
  }

  function aqiLevel(a){
    if(a<=50) return ['优','空气清新，适合户外运动'];
    if(a<=100) return ['良','空气尚可，正常户外活动'];
    if(a<=150) return ['轻度污染','敏感人群少户外'];
    if(a<=200) return ['中度污染','减少外出，戴好口罩'];
    if(a<=300) return ['重度污染','尽量室内，外出戴口罩'];
    return ['严重污染','避免外出，关窗净化'];
  }

  var aqPtr=null, aqLine=null;
  function drawPtr(aqi){
    var wrap=gid('wrap'); if(!wrap||!BAR.w) return;
    if(!aqPtr){
      aqPtr=document.createElement('div'); aqPtr.id='aqptr'; wrap.appendChild(aqPtr);
      aqLine=document.createElement('div'); aqLine.id='aqline'; wrap.appendChild(aqLine);
    }
    var pos=Math.round(BAR.x+BAR.w*Math.min(aqi,300)/300);
    aqPtr.style.left=(pos-5)+'px'; aqPtr.style.top=(BAR.top-8)+'px'; aqPtr.style.display='block';
    aqLine.style.left=(pos-1)+'px'; aqLine.style.top=(BAR.top+1)+'px';
    aqLine.style.height=(BAR.h-2)+'px'; aqLine.style.display='block';
  }

  function loadWx(){
    var x=new XMLHttpRequest();
    x.open('GET','https://api.open-meteo.com/v1/forecast?latitude='+LAT+'&longitude='+LON+
      '&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code'+
      '&daily=temperature_2m_max,temperature_2m_min&timezone=Asia%2FShanghai&forecast_days=3'+
      '&_='+((new Date()).getTime()),true);
    x.onreadystatechange=function(){
      if(x.readyState!==4||x.status!==200) return;
      try{
        var d=JSON.parse(x.responseText), c=d.current, dy=d.daily;
        setBox('wx_temp',Math.round(c.temperature_2m)+'\u00b0');
        setBox('wx_desc',WMO[c.weather_code]||'\u2014');
        var f=Math.round(c.apparent_temperature*10)/10;
        setBox('wx_feels','\u6e7f\u5ea6 '+c.relative_humidity_2m+'%   \u4f53\u611f '+f.toFixed(1)+'\u00b0');
        for(var i=0;i<3&&i<dy.time.length;i++){
          setBox('wx_d'+i,Math.round(dy.temperature_2m_min[i])+'\u00b0 ~ '+
                 Math.round(dy.temperature_2m_max[i])+'\u00b0');
        }
        var n=bjDate();
        setBox('footer','\u66f4\u65b0 '+pad(n.getUTCHours())+':'+pad(n.getUTCMinutes())+
               ' \u00b7 \u884c\u60c5 30 \u79d2\u5237\u65b0');
      }catch(e){}
    };
    x.send(null);
  }

  function loadAir(){
    var x=new XMLHttpRequest();
    x.open('GET','https://air-quality-api.open-meteo.com/v1/air-quality?latitude='+LAT+'&longitude='+LON+
      '&current=us_aqi,pm2_5,pm10&timezone=Asia%2FShanghai&_='+((new Date()).getTime()),true);
    x.onreadystatechange=function(){
      if(x.readyState!==4||x.status!==200) return;
      try{
        var c=JSON.parse(x.responseText).current;
        var aqi=Math.round(c.us_aqi);
        setBox('air_aqi','<span class="aqv">'+aqi+'</span>');
        reflowAfter('air_lv'); reflowAfter('air_usaqi');
        var lv=aqiLevel(aqi);
        setBox('air_lv','<span class="lv">'+lv[0]+'</span><span class="adv">'+lv[1]+'</span>');
        setBox('air_usaqi','US AQI');
        setBox('air_pm','PM2.5 '+c.pm2_5.toFixed(1)+' \u03bcg/m\u00b3    PM10 '+
               c.pm10.toFixed(1)+' \u03bcg/m\u00b3');
        drawPtr(aqi);
      }catch(e){}
    };
    x.send(null);
  }

  loadWx(); loadAir();
  setInterval(loadWx,1800000);
  setInterval(loadAir,1800000);
"""


HTML = """<!DOCTYPE html><html><head>
<meta charset="utf-8">
<meta name="viewport" content="width=600">
<title>看板</title>
<style>
html,body{{margin:0;padding:0;background:#fff;}}
#clock{{padding-top:8px;height:{clock_h}px;overflow:hidden;
       text-align:center;font-family:Arial,Helvetica,sans-serif;color:#000;}}
#t{{font-size:104px;line-height:112px;font-weight:bold;}}
#d{{font-size:25px;line-height:38px;color:#2d2d2d;}}
#p{{display:block;width:600px;height:{img_h}px;border:0;}}
{quote_css}
{box_css}
</style>
</head>
<body>
<div id="clock"><div id="t">--:--</div><div id="d">&nbsp;</div></div>
<div id="wrap">
<img id="p" src="dashboard.png" width="600" height="{img_h}" alt="dashboard">
{quote_html}
{box_html}
</div>
<script>
(function(){{
  var W=['星期日','星期一','星期二','星期三','星期四','星期五','星期六'];
  var t=document.getElementById('t'),d=document.getElementById('d'),p=document.getElementById('p');
  var last='', off=0;
  var TZ=8;  // 北京时间 = UTC+8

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

  // ---- 图片：不再整页重载，改为轮询 ver.txt，只有新图才换 src（避免无意义整屏闪） ----
  var imgVer='';
  function pollImg(){{
    try{{
      var x=new XMLHttpRequest();
      x.open('GET','ver.txt?_='+(new Date()).getTime(),true);
      x.onreadystatechange=function(){{
        if(x.readyState!==4) return;
        if(x.status!==200||!x.responseText) return;
        var v=x.responseText.replace(/\\s+$/,'');
        if(v&&v!==imgVer){{
          imgVer=v;
          p.src='dashboard.png?v='+v;   // 新图：换地址绕缓存
        }}
      }};
      x.send(null);
    }}catch(e){{}}
  }}
  pollImg();
  setInterval(pollImg,60000);
{quote_js}
{box_js}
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
    # 图片版本号：内容变了才变，网页轮询它决定是否换图
    with open(src, "rb") as f:
        ver = hashlib.sha1(f.read()).hexdigest()[:12]
    with open(os.path.join(DIST, "ver.txt"), "w", encoding="utf-8") as f:
        f.write(ver + "\n")

    # 行情 + 天气/空气/页脚覆盖层的坐标，都来自 dashboard.py 渲染时落盘的 quote_layout.json
    quote_html = ""
    box_html = ""
    boxes = {}
    bar = {}
    lay_path = os.path.join(BASE, "out", "quote_layout.json")
    if os.path.exists(lay_path):
        with open(lay_path, encoding="utf-8") as f:
            lay = json.load(f)
        parts = []
        for i, r in enumerate(lay.get("rows", [])[:len(QUOTE_CODES)]):
            unit = QUOTE_CODES[i][2]
            parts.append(
                '<div class="q" id="q%d" data-base="%d" style="left:%dpx;top:%dpx;width:%dpx">'
                '<span class="qv">--</span><span class="qu">%s</span>'
                '<span class="qc"></span></div>'
                % (i, r.get("base", r["y"] + 20), r["x"] - 1, r["y"] - 3,
                   r["right"] - r["x"] + 6, unit))
        quote_html = "\n".join(parts)

        boxes = lay.get("boxes") or {}
        bar = boxes.get("air_bar") or {}
        bp = []
        for bid in BOX_ORDER:
            b = boxes.get(bid)
            if not b:
                continue
            if b.get("align") == "center":
                left, align = b["x"] - b["w"] // 2, "center"
            else:
                left, align = b["x"], "left"
            extra = ""
            if b.get("after"):
                extra = ' data-after="%s" data-gap="%d"' % (b["after"], b.get("gap", 0))
            bp.append('<div class="ov%s" id="%s" data-base="%d" data-y="%d"%s style="left:%dpx;top:%dpx;'
                      'width:%dpx;height:%dpx;text-align:%s;%s">'
                      '<span class="in"></span></div>'
                      % (" pre" if bid in ("wx_feels", "air_pm") else "",
                         bid, b["base"], b["y"], extra, left, b["y"], b["w"], b["h"], align,
                         BOX_STYLE.get(bid, "")))
        box_html = "\n".join(bp)

    box_js = (BOX_JS.replace("__LAT__", str(cfg["latitude"]))
                    .replace("__LON__", str(cfg["longitude"]))
                    .replace("__BX__", str(bar.get("x", 0)))
                    .replace("__BW__", str(bar.get("w", 0)))
                    .replace("__BT__", str(bar.get("top", 0)))
                    .replace("__BH__", str(bar.get("h", 0))))

    with open(os.path.join(DIST, "index.html"), "w", encoding="utf-8") as f:
        f.write(HTML.format(clock_h=CLOCK_BLOCK_H - 8, img_h=h,
                            quote_css=QUOTE_CSS % {"img_h": h},
                            box_css=BOX_CSS,
                            quote_html=quote_html,
                            box_html=box_html,
                            quote_js=QUOTE_JS,
                            box_js=box_js))
    # 给页面对时用的小文件，页面只关心它的响应头 Date
    with open(os.path.join(DIST, "tick.txt"), "w", encoding="utf-8") as f:
        f.write("ok\n")

    print("站点已生成: %s  图片 %dx%d + 时钟区 %dpx = %d  图片轮询 60s / 行情 30s / 天气空气 30min"
          % (DIST, w, h, CLOCK_BLOCK_H, h + CLOCK_BLOCK_H))


if __name__ == "__main__":
    main()
