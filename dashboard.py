# -*- coding: utf-8 -*-
"""
Kindle 桌面看板（适配 Kindle 7 / KT2，600x800 屏幕）
- 电脑端定时抓数据 -> 渲染成黑白 PNG -> 本地 HTTP 服务
- Kindle 浏览器打开 http://<本机IP>:8000/ 即可，页面每 5 分钟自动重载
用法：
    python dashboard.py            # 启动服务 + 定时渲染
    python dashboard.py --once     # 只渲染一张图就退出
"""
import datetime
import html
import json
import os
import re
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "out")
CACHE_FILE = os.path.join(BASE, "last_good.json")
W, H = 600, 800

# 字体查找顺序：Windows 雅黑（本机保持原有观感）→ 项目自带 Noto（云主机）→ Linux 常见中文字体
FONT_CANDIDATES = {
    True: ["C:/Windows/Fonts/msyhbd.ttc",
           os.path.join(BASE, "fonts", "NotoSansSC-Bold.otf"),
           "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
           "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"],
    False: ["C:/Windows/Fonts/msyh.ttc",
            os.path.join(BASE, "fonts", "NotoSansSC-Regular.otf"),
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"],
}
_FONT_PATH = {}


def _font_path(bold):
    if bold in _FONT_PATH:
        return _FONT_PATH[bold]
    for p in FONT_CANDIDATES[bold]:
        if os.path.exists(p):
            _FONT_PATH[bold] = p
            return p
    raise RuntimeError("找不到可用中文字体: %s" % FONT_CANDIDATES[bold])


_FONT_CACHE = {}

WMO = {
    0: "晴", 1: "晴间多云", 2: "多云", 3: "阴",
    45: "雾", 48: "冻雾",
    51: "小毛雨", 53: "毛毛雨", 55: "大毛雨",
    56: "冻毛雨", 57: "冻毛雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪",
    80: "阵雨", 81: "强阵雨", 82: "暴雨",
    85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷雨伴冰雹", 99: "强雷雨伴冰雹",
}

WEEK = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


def font(size, bold=False):
    key = (size, bold)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(_font_path(bold), size)
    return _FONT_CACHE[key]


def fetch(url, timeout=12):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) KindleDashboard/1.0"
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def get_weather(lat, lon):
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
           "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code"
           "&daily=temperature_2m_max,temperature_2m_min,weather_code"
           "&timezone=Asia%2FShanghai&forecast_days=3")
    d = json.loads(fetch(url))
    c, dy = d["current"], d["daily"]
    labels = ["今天", "明天", "后天"]
    days = []
    for i in range(min(3, len(dy["time"]))):
        md = datetime.date.fromisoformat(dy["time"][i])
        code = c["weather_code"] if i == 0 else dy["weather_code"][i]
        days.append({
            "label": labels[i],
            "date": f"{md.month}/{md.day}",
            "week": WEEK[md.weekday()][-1],
            "desc": WMO.get(code, "—"),
            "tmin": round(dy["temperature_2m_min"][i]),
            "tmax": round(dy["temperature_2m_max"][i]),
        })
    return {
        "temp": round(c["temperature_2m"]),
        "feels": round(c["apparent_temperature"], 1),
        "humidity": c["relative_humidity_2m"],
        "code": c["weather_code"],
        "desc": WMO.get(c["weather_code"], "—"),
        "today_max": round(dy["temperature_2m_max"][0]),
        "today_min": round(dy["temperature_2m_min"][0]),
        "days": days,
    }


def get_air(lat, lon):
    url = (f"https://air-quality-api.open-meteo.com/v1/air-quality?latitude={lat}"
           f"&longitude={lon}&current=us_aqi,pm2_5,pm10&timezone=Asia%2FShanghai")
    c = json.loads(fetch(url))["current"]
    aqi = c["us_aqi"]
    if aqi <= 50:
        level = "优"
    elif aqi <= 100:
        level = "良"
    elif aqi <= 150:
        level = "轻度污染"
    elif aqi <= 200:
        level = "中度污染"
    elif aqi <= 300:
        level = "重度污染"
    else:
        level = "严重污染"
    return {
        "aqi": aqi,
        "level": level,
        "pm25": round(c["pm2_5"], 1),
        "pm10": round(c["pm10"], 1),
    }


def get_news(feeds):
    for url in feeds:
        try:
            root = ET.fromstring(fetch(url, timeout=8))
            item = root.find(".//item")
            if item is None:
                continue
            title = re.sub(r"<[^>]+>", "", item.findtext("title") or "")
            title = html.unescape(title).strip()
            if title:
                src = {"https://www.ithome.com/rss/": "IT之家"}.get(url, "")
                if not src:
                    src = "36氪" if "36kr" in url else "RSS"
                return {"title": title, "source": src}
        except Exception:
            continue
    return {"title": "暂无新闻", "source": ""}


def collect(cfg):
    data = {"time": datetime.datetime.now()}

    def retry(fn, times=3):
        last = None
        for i in range(times):
            try:
                return fn()
            except Exception as exc:
                last = exc
                time.sleep(1.5 * (i + 1))
        raise last

    for key, fn, tries in (("weather", lambda: get_weather(cfg["latitude"], cfg["longitude"]), 3),
                           ("air", lambda: get_air(cfg["latitude"], cfg["longitude"]), 3),
                           ("news", lambda: get_news(cfg["rss"]), 1)):
        try:
            data[key] = retry(fn, tries)
        except Exception as exc:
            data[key] = None
            data.setdefault("errors", []).append(f"{key}: {exc}")
    # 抓取失败的模块回落到上次成功的数据
    if os.path.exists(CACHE_FILE):
        try:
            old = json.load(open(CACHE_FILE, encoding="utf-8"))
            for key in ("weather", "air", "news"):
                if data.get(key) is None and old.get(key):
                    data[key] = old[key]
                    data["stale"] = True
        except Exception:
            pass
    try:
        json.dump({k: data[k] for k in ("weather", "air", "news") if data.get(k)},
                  open(CACHE_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass
    return data


def wrap(draw, text, fnt, max_w):
    lines, cur = [], ""
    for ch in text:
        if draw.textlength(cur + ch, font=fnt) <= max_w:
            cur += ch
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


# 时钟区（大时间 + 日期 + 分隔线）在整张 600x800 里占据的像素高度。
# --no-clock 模式会把这一段裁掉，交给网页用 HTML 实时显示。
CLOCK_CROP_TOP = 176


def render(cfg, data, with_clock=True, out_name="dashboard.png"):
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    now = data["time"]
    x0, x1 = 32, W - 32
    y = 16

    # ---- 时钟 ----
    d.text((W // 2, y), now.strftime("%H:%M"), font=font(104, True), fill=0, anchor="ma")
    y += 118
    d.text((W // 2, y), f"{now.year}年{now.month}月{now.day}日  {WEEK[now.weekday()]}",
           font=font(25), fill=45, anchor="ma")
    y += 38
    d.line([(x0, y), (x1, y)], fill=140, width=2)

    # ---- 天气 ----
    y += 5
    wx = data.get("weather")
    d.text((x0, y), "天气", font=font(19), fill=115)
    y += 24
    if wx:
        # 先算出三日趋势的列宽和两条竖线的位置：
        # 温度大字横向对齐「今天」那一列的中线，右侧天气文字从左侧那条竖线开始左对齐
        cols = wx.get("days") or []
        n = len(cols) if cols else 3
        step = (x1 - x0) / n
        num_cx = x0 + step * 0.5            # 第一列（今天）中线
        txt_lx = x0 + step * min(1, n - 1)  # 左侧那条竖分割线
        d.text((num_cx, y - 14), f"{wx['temp']}°", font=font(84, True), fill=0, anchor="ma")
        # 天气描述与湿度/体感：左边缘贴住左侧竖线，单行 22px 向右还有足够空间
        d.text((txt_lx, y + 8), wx["desc"], font=font(32, True), fill=0, anchor="la")
        d.text((txt_lx, y + 52), f"湿度 {wx['humidity']}%   体感 {wx['feels']}°",
               font=font(22), fill=45, anchor="la")
        y += 89

        # 三日趋势：三列样式
        if cols:
            gmin = min(dd["tmin"] for dd in cols) - 1
            gmax = max(dd["tmax"] for dd in cols) + 1
            span = max(gmax - gmin, 1)
            bw = 104
            for i, day in enumerate(cols):
                cx2 = x0 + step * i + step / 2
                d.text((cx2, y), f"{day['label']} {day['date']} 周{day['week']}",
                       font=font(16), fill=115, anchor="ma")
                d.text((cx2, y + 18), day["desc"], font=font(20, True), fill=0, anchor="ma")
                bx, by = cx2 - bw / 2, y + 44
                mid = by + 5
                # 棒棒糖式：淡灰轴 + 细实线区间 + 低温端实心圆 / 高温端空心圆
                d.line([(bx, mid), (bx + bw, mid)], fill=222, width=1)
                x_a = bx + bw * (day["tmin"] - gmin) / span
                x_b = bx + bw * (day["tmax"] - gmin) / span
                if x_b - x_a < 5:
                    x_b = x_a + 5
                d.line([(x_a, mid), (x_b, mid)], fill=25, width=2)
                d.ellipse([x_a - 3, mid - 3, x_a + 3, mid + 3], fill=15)
                d.ellipse([x_b - 3, mid - 3, x_b + 3, mid + 3], outline=15, width=2, fill=255)
                d.text((cx2, y + 55), f"{day['tmin']}° ~ {day['tmax']}°",
                       font=font(21, True), fill=25, anchor="ma")
            for i in range(1, len(cols)):
                lx = x0 + step * i
                d.line([(lx, y + 2), (lx, y + 80)], fill=212, width=1)
            y += 89
    else:
        d.text((x0, y), "天气数据不可用", font=font(26), fill=90)
        y += 92
    d.line([(x0, y), (x1, y)], fill=140, width=2)

    # ---- 空气质量 ----
    y += 3
    air = data.get("air")
    d.text((x0, y), "空气质量 · 西安", font=font(19), fill=115)
    y += 22
    if air:
        f_aqi = font(52, True)
        d.text((x0 - 2, y), f"{air['aqi']}", font=f_aqi, fill=0)
        aqi_w = d.textlength(f"{air['aqi']}", font=f_aqi)
        d.text((x0 + aqi_w + 12, y + 14), air["level"], font=font(25, True), fill=0)
        d.text((x0 + aqi_w + 12, y + 44), "US AQI", font=font(15), fill=115)
        y += 58

        # 四段色阶刻度
        bands = [(0, 50, "优", 246), (50, 100, "良", 208),
                 (100, 150, "轻度", 145), (150, 300, "中重", 55)]
        bar_top, bar_h, tot = y + 8, 14, x1 - x0
        for lo, hi, name, fill in bands:
            sx = x0 + tot * lo / 300
            ex = x0 + tot * min(hi, 300) / 300
            d.rectangle([sx, bar_top, ex, bar_top + bar_h], fill=fill, outline=170)
            d.text(((sx + ex) / 2, bar_top + bar_h / 2), name, font=font(12),
                   fill=(255 if fill < 120 else 70), anchor="mm")
        pos = x0 + tot * min(air["aqi"], 300) / 300
        d.line([(pos, bar_top + 1), (pos, bar_top + bar_h - 1)], fill=255, width=2)
        d.polygon([(pos - 5, bar_top - 1), (pos + 5, bar_top - 1), (pos, bar_top - 8)], fill=0)
        d.text((x0, bar_top + bar_h + 6),
               f"PM2.5 {air['pm25']} μg/m³    PM10 {air['pm10']} μg/m³",
               font=font(18), fill=55)
        y = bar_top + bar_h + 35
    else:
        d.text((x0, y), "空气质量数据不可用", font=font(26), fill=90)
        y += 92
    d.line([(x0, y), (x1, y)], fill=140, width=2)

    # ---- 倒数日 ----
    y += 2
    d.text((x0, y), "倒数日", font=font(19), fill=115)
    y += 22
    today = now.date()
    f_bd, f_sm = font(27, True), font(17)
    for item in cfg.get("countdowns", []):
        try:
            target = datetime.date.fromisoformat(item["date"])
        except Exception:
            continue
        days = (target - today).days
        if days > 0:
            tail = f"还有 {days} 天"
        elif days == 0:
            tail = "就是今天"
        else:
            tail = f"已过 {-days} 天"
        d.text((x0, y), item["name"], font=f_bd, fill=0)
        d.text((x0 + d.textlength(item["name"], font=f_bd) + 10, y + 8),
               item["date"], font=f_sm, fill=115)
        d.text((x1, y), tail, font=f_bd, fill=0, anchor="ra")
        y += 38
    y += 8
    d.line([(x0, y), (x1, y)], fill=140, width=2)

    # ---- 新闻 ----
    y += 3
    news = data.get("news") or {"title": "暂无新闻", "source": ""}
    d.text((x0, y), f"今日头条 · {news['source']}".rstrip(" ·"), font=font(19), fill=115)
    y += 22
    f_news = font(21)
    for line in wrap(d, news["title"], f_news, W - 2 * x0)[:2]:
        d.text((x0, y), line, font=f_news, fill=20)
        y += 29

    # ---- 页脚 ----
    # 紧跟在新闻下方，不再固定贴底部，避免和「今日头条」之间出现大段空白
    fy = y + 14
    d.line([(x0, fy), (x1, fy)], fill=195, width=1)
    note = f"更新 {now.strftime('%H:%M')} · 每 {cfg['refresh_seconds'] // 60} 分钟自动刷新"
    if data.get("stale"):
        note += " · 缓存数据"
    d.text((W // 2, fy + 8), note, font=font(16), fill=120, anchor="ma")

    os.makedirs(OUT_DIR, exist_ok=True)
    if not with_clock:
        img = img.crop((0, CLOCK_CROP_TOP, W, H))
    path = os.path.join(OUT_DIR, out_name)
    img.save(path, "PNG", optimize=True)
    return path


def build(cfg, verbose=True, with_clock=True, out_name="dashboard.png"):
    data = collect(cfg)
    path = render(cfg, data, with_clock=with_clock, out_name=out_name)
    if verbose:
        stamp = data["time"].strftime("%H:%M:%S")
        errs = "; ".join(data.get("errors", []))
        print(f"[{stamp}] 已渲染 {path}" + (f"  异常: {errs}" if errs else ""), flush=True)
    return path


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE, **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            cfg = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
            html_doc = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta http-equiv="refresh" content="{cfg['refresh_seconds']}">
<meta name="viewport" content="width=600">
<title>看板</title>
<style>html,body{{margin:0;padding:0;background:#fff;}}img{{display:block;width:600px;height:800px;}}</style>
</head><body><img src="out/dashboard.png" alt="dashboard"></body></html>"""
            body = html_doc.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, fmt, *args):
        pass


def main():
    cfg = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
    # --no-clock：不画时钟，输出 600x624 的图，时钟交给网页 HTML 实时显示
    with_clock = "--no-clock" not in sys.argv
    if "--once" in sys.argv:
        build(cfg, with_clock=with_clock)
        return

    build(cfg, with_clock=with_clock)

    def loop():
        while True:
            time.sleep(cfg["refresh_seconds"])
            try:
                build(cfg, with_clock=with_clock)
            except Exception as exc:
                print("渲染失败:", exc, flush=True)

    threading.Thread(target=loop, daemon=True).start()
    port = cfg.get("port", 8000)
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"服务已启动: http://127.0.0.1:{port}/  （局域网 http://<本机IP>:{port}/）", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
