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
import math
import os
import re
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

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


# ---- 天气图标（PIL 实心象形，e-ink 黑白友好，不依赖字体/emoji）----
def _ic_sun(d, cx, cy, r, lw, r0=1.22, r1=1.78):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=0)
    for k in range(8):
        a = math.pi / 4 * k
        d.line([(cx + math.cos(a) * r * r0, cy + math.sin(a) * r * r0),
                (cx + math.cos(a) * r * r1, cy + math.sin(a) * r * r1)],
               fill=0, width=lw)


def _ic_cloud(d, x, y, w, h, simple=False):
    """云：宽圆角底座 + 上方凸起（小尺寸走单凸起简化版）"""
    base_top = y + h * 0.52
    d.rounded_rectangle([x + w * 0.04, base_top, x + w * 0.96, y + h],
                        radius=h * 0.26, fill=0)
    if simple:
        r = h * 0.34
        d.ellipse([x + w / 2 - r, y + h * 0.14, x + w / 2 + r, y + h * 0.14 + 2 * r], fill=0)
    else:
        r1, r2 = h * 0.26, h * 0.33
        d.ellipse([x + w * 0.13, y + h * 0.30, x + w * 0.13 + 2 * r1, y + h * 0.30 + 2 * r1], fill=0)
        d.ellipse([x + w * 0.33, y + h * 0.08, x + w * 0.33 + 2 * r2, y + h * 0.08 + 2 * r2], fill=0)
        d.ellipse([x + w * 0.63, y + h * 0.30, x + w * 0.63 + 2 * r1, y + h * 0.30 + 2 * r1], fill=0)


def _ic_rain(d, x, y, w, h, n=3):
    ch = h * 0.55
    _ic_cloud(d, x + w * 0.04, y, w * 0.92, ch)
    lw = max(2, int(h * 0.10))
    for i in range(n):
        xs = x + w * (0.26 + 0.24 * i)
        d.line([(xs + h * 0.07, y + ch + h * 0.14), (xs, y + h * 0.96)], fill=0, width=lw)


def _ic_snow(d, x, y, w, h):
    ch = h * 0.52
    _ic_cloud(d, x + w * 0.04, y, w * 0.92, ch)
    r = max(2.2, h * 0.085)
    for i in range(3):
        cx = x + w * (0.26 + 0.24 * i)
        cy = y + ch + h * 0.28
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=0)


def _ic_fog(d, x, y, w, h):
    lw = max(2, int(h * 0.10))
    for i in range(4):
        yy = y + h * (0.18 + 0.22 * i)
        d.line([(x + w * (0.05 if i % 2 == 0 else 0.18), yy),
                (x + w * (0.82 if i % 2 == 0 else 0.98), yy)], fill=0, width=lw)


def _ic_thunder(d, x, y, w, h):
    ch = h * 0.52
    _ic_cloud(d, x + w * 0.04, y, w * 0.92, ch)
    top = y + ch + h * 0.10
    bot = y + h
    d.polygon([(x + w * 0.54, top), (x + w * 0.34, y + h * 0.78),
               (x + w * 0.50, y + h * 0.78), (x + w * 0.42, bot),
               (x + w * 0.70, y + h * 0.70), (x + w * 0.54, y + h * 0.70),
               (x + w * 0.66, top)], fill=0)


def draw_wx_icon(d, x, y, s, code):
    """在 (x, y) 左上角画 s×s 天气图标；code 为 WMO weather code"""
    code = int(code or 0)
    lw = max(2, int(s * 0.07))
    simp = s <= 22
    if code in (0, 1):
        if simp:                                     # 小尺寸：厚盘 + 粗短光芒
            _ic_sun(d, x + s / 2, y + s / 2, s * 0.27, max(3, int(s * 0.14)), 1.30, 1.74)
        else:
            _ic_sun(d, x + s / 2, y + s / 2, s * 0.23, lw)
    elif code == 2:                                  # 多云：云 + 右上露出的太阳
        if simp:
            r = s * 0.13
            cx, cy = x + s * 0.76, y + s * 0.20
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=0)
        else:
            _ic_sun(d, x + s * 0.74, y + s * 0.20, s * 0.13, max(2, int(s * 0.05)))
        _ic_cloud(d, x + s * 0.02, y + s * 0.34, s * 0.76, s * 0.58, simp)
    elif code == 3:
        _ic_cloud(d, x + s * 0.02, y + s * 0.22, s * 0.96, s * 0.56, simp)
    elif code in (45, 48):
        _ic_fog(d, x, y + s * 0.18, s, s * 0.66)
    elif 51 <= code <= 67 or 80 <= code <= 82:
        _ic_rain(d, x + s * 0.02, y + s * 0.10, s * 0.96, s * 0.90, 3 if code >= 63 else 2)
    elif 71 <= code <= 77 or code in (85, 86):
        _ic_snow(d, x + s * 0.02, y + s * 0.10, s * 0.96, s * 0.90)
    elif code >= 95:
        _ic_thunder(d, x + s * 0.02, y + s * 0.08, s * 0.96, s * 0.92)
    else:
        _ic_cloud(d, x + s * 0.02, y + s * 0.22, s * 0.96, s * 0.56, simp)


ICON_W = int(os.environ.get("ICON_W", "2"))
SMALL_S = int(os.environ.get("SMALL_S", "24"))
SMALL_T = int(os.environ.get("SMALL_T", "2"))
_st = os.environ.get("SMALL_TINT", "")
SMALL_TINT = None if _st == "" else int(_st)
_it = os.environ.get("ICON_TINT", "")
ICON_TINT = None if _it == "" else int(_it)


def stroke_icon(d, x, y, s, code, t=2, tint=None):
    """把图标描成空心轮廓。t=线宽；tint=轮廓内的浅灰填充色（None 表示纯空心）"""
    code = int(code or 0)
    if code in (0, 1):
        cx, cy, r = x + s / 2, y + s / 2, s * 0.27
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=0, width=t)
        for k in range(8):
            a = math.pi / 4 * k
            d.line([(cx + math.cos(a) * r * 1.42, cy + math.sin(a) * r * 1.42),
                    (cx + math.cos(a) * r * 1.92, cy + math.sin(a) * r * 1.92)],
                   fill=0, width=t)
        return
    S = int(round(s))
    mask = Image.new("L", (S, S), 255)
    if code == 2:                                     # 多云：云轮廓 + 分离的太阳圆环
        _ic_cloud(ImageDraw.Draw(mask), S * 0.02, S * 0.40, S * 0.74, S * 0.52, True)
        _sun_ring = True
    else:
        draw_wx_icon(ImageDraw.Draw(mask), 0, 0, S, code)
        _sun_ring = False
    grown = mask.filter(ImageFilter.MinFilter(t * 2 + 1))
    box = (int(round(x)), int(round(y)), int(round(x)) + S, int(round(y)) + S)
    if tint is not None:                              # 先铺一层浅灰剪影，再压黑轮廓
        dil = grown.point(lambda p: 255 if p < 128 else 0)
        d._image.paste(tint, box, dil)
    ring = ImageChops.subtract(mask, grown)
    d._image.paste(0, box, ring)
    if _sun_ring:
        sr = s * 0.135
        scx, scy = x + s * 0.695, y + s * 0.315
        if tint is not None:
            d.ellipse([scx - sr, scy - sr, scx + sr, scy + sr], fill=tint)
        d.ellipse([scx - sr, scy - sr, scx + sr, scy + sr], outline=0, width=t)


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
            "code": code,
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


AQI_ADVICE = {
    "优": "空气清新，适合户外运动",
    "良": "空气尚可，正常户外活动",
    "轻度污染": "敏感人群少户外",
    "中度污染": "减少外出，戴好口罩",
    "重度污染": "尽量室内，外出戴口罩",
    "严重污染": "避免外出，关窗净化",
}


def get_quotes():
    """新浪行情：上证指数 + 沪金 Au(T+D)，免 key；失败返回空列表"""
    def fetch_sina(codes):
        url = "https://hq.sinajs.cn/list=" + ",".join(codes)
        req = urllib.request.Request(url, headers={
            "Referer": "https://finance.sina.com.cn",
            "User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read().decode("gbk", "ignore")

    try:
        txt = fetch_sina(["sh000001", "gds_AUTD"])
    except Exception:
        return []
    out = []
    for line in txt.strip().split("\n"):
        if "=" not in line:
            continue
        key = line.split("=")[0]
        body = line.split('"')[1] if '"' in line else ""
        f = body.split(",")
        try:
            if "sh000001" in key and len(f) > 5:
                cur, prev = float(f[3]), float(f[2])
                out.append({"label": "上证", "value": f"{cur:,.2f}",
                            "chg": (cur - prev) / prev * 100})
            elif "gds_AUTD" in key and len(f) > 7:
                cur, prev = float(f[0]), float(f[7])
                out.append({"label": "黄金(元/克)", "value": f"{cur:.2f}",
                            "chg": (cur - prev) / prev * 100})
        except Exception:
            continue
    return out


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
                           ("quotes", get_quotes, 2),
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
            for key in ("weather", "air", "quotes", "news"):
                if data.get(key) is None and old.get(key):
                    data[key] = old[key]
                    data["stale"] = True
        except Exception:
            pass
    try:
        json.dump({k: data[k] for k in ("weather", "air", "quotes", "news") if data.get(k)},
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
CLOCK_CROP_TOP = 170


def render(cfg, data, with_clock=True, out_name="dashboard.png", write_layout=True, stamp_time=None):
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    now = data["time"]
    x0, x1 = 32, W - 32
    y = 16
    boxes = {}          # 供网页端实时覆盖天气/空气/页脚（write_layout=True 时落盘）

    def tighten(pid, txt, xy, f, anchor="la", t=3, b=3):
        """把覆盖盒的上下边界收紧到图片里字形的真实墨迹范围，
        网页端白底框就只盖原来那几个字，不会压到上一行/下一行。"""
        bx = boxes.get(pid)
        if not bx:
            return
        try:
            bb = d.textbbox(xy, txt, font=f, anchor=anchor)
        except Exception:
            return
        bx["y"] = int(bb[1]) - t
        bx["h"] = int(bb[3] - bb[1]) + t + b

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
        f84 = font(84, True)
        d.text((num_cx, y - 14), f"{wx['temp']}°", font=f84, fill=0, anchor="ma")
        boxes["wx_temp"] = {"x": int(num_cx), "y": int(y - 14) - 2, "w": int(step * 0.95),
                            "h": 96, "align": "center", "base": int(y - 14 + f84.getmetrics()[0])}
        tighten("wx_temp", f"{wx['temp']}°", (num_cx, y - 14), f84, "ma", 4, 2)
        # 主天气图标：空心描边版，放大到 58px，中心仍压在左竖线上
        # 垂直居中对齐「描述 + 湿度」两行整体（墨迹 y+10 ~ y+78，中线 y+44）
        ICON_BIG = 58
        # 主图标不居中压线，改成「图标左侧 = 下方左竖分割线」
        stroke_icon(d, txt_lx, y + 15, ICON_BIG, wx.get("code", 3),
                    ICON_W, tint=ICON_TINT)
        t_x = txt_lx + ICON_BIG + 12
        # 天气描述与湿度/体感：单行 22px 向右还有足够空间
        f_desc, f_feel = font(32, True), font(22)
        d.text((t_x, y + 8), wx["desc"], font=f_desc, fill=0, anchor="la")
        boxes["wx_desc"] = {"x": int(t_x) - 2, "y": int(y + 8) - 4, "w": int(x1 - t_x) + 4,
                            "h": 44, "align": "left", "base": int(y + 8 + f_desc.getmetrics()[0])}
        tighten("wx_desc", wx["desc"], (t_x, y + 8), f_desc, "la", 4, 3)
        feels_txt = f"湿度 {wx['humidity']}%   体感 {wx['feels']}°"
        d.text((t_x, y + 52), feels_txt, font=f_feel, fill=45, anchor="la")
        boxes["wx_feels"] = {"x": int(t_x) - 2, "y": int(y + 52) - 4, "w": int(x1 - t_x) + 4,
                             "h": 34, "align": "left", "base": int(y + 52 + f_feel.getmetrics()[0])}
        tighten("wx_feels", feels_txt, (t_x, y + 52), f_feel, "la", 4, 3)
        y += 90

        # 三日趋势：日期行 + 小图标 + 温度数字（无描述文字、无温度条）
        if cols:
            ICON_S = 46
            f_day = font(21, True)
            for i, day in enumerate(cols):
                cx2 = x0 + step * i + step / 2
                day_txt = f"{day['label']} {day['date']} 周{day['week']}"
                d.text((cx2, y), day_txt,
                       font=font(16), fill=115, anchor="ma")
                stroke_icon(d, cx2 - ICON_S / 2, y + 26, ICON_S, day.get("code", 3),
                            SMALL_T, tint=SMALL_TINT)
                t_txt = f"{day['tmin']}° ~ {day['tmax']}°"
                d.text((cx2, y + 74), t_txt,
                       font=f_day, fill=25, anchor="ma")
                boxes["wx_d%d" % i] = {"x": int(cx2), "y": int(y + 74) - 3,
                                       "w": int(step) - 6, "h": 34, "align": "center",
                                       "base": int(y + 74 + f_day.getmetrics()[0])}
                tighten("wx_d%d" % i, t_txt, (cx2, y + 74), f_day, "ma", 4, 3)
            for i in range(1, len(cols)):
                lx = x0 + step * i
                d.line([(lx, y + 18), (lx, y + 94)], fill=212, width=1)
            y += 104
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
        boxes["air_aqi"] = {"x": int(x0 - 2), "y": int(y) - 8, "w": 132, "h": 66,
                            "align": "left", "base": int(y + f_aqi.getmetrics()[0])}
        tighten("air_aqi", f"{air['aqi']}", (x0 - 2, y), f_aqi, "la", 5, 2)
        f_lv = font(25, True)
        d.text((x0 + aqi_w + 12, y + 14), air["level"], font=f_lv, fill=0)
        advice = AQI_ADVICE.get(air["level"], "")
        if advice:
            lv_w = d.textlength(air["level"], f_lv)
            d.text((x0 + aqi_w + 12 + lv_w + 16, y + 18), advice,
                   font=font(20), fill=70)
        d.text((x0 + aqi_w + 12, y + 44), "US AQI", font=font(15), fill=115)
        boxes["air_lv"] = {"x": int(x0 + aqi_w + 12) - 2, "y": int(y + 14) - 4,
                           "w": int(x1 - (x0 + aqi_w + 12)) + 2, "h": 36, "align": "left",
                           "base": int(y + 14 + f_lv.getmetrics()[0]),
                           "after": "air_aqi", "gap": 14}
        tighten("air_lv", air["level"], (x0 + aqi_w + 12, y + 14), f_lv, "la", 4, 2)
        boxes["air_usaqi"] = {"x": int(x0 + aqi_w + 12), "y": int(y + 44) - 3,
                              "w": 80, "h": 22, "align": "left",
                              "base": int(y + 44 + font(15).getmetrics()[0]),
                              "after": "air_aqi", "gap": 14}
        tighten("air_usaqi", "US AQI", (x0 + aqi_w + 12, y + 44), font(15), "la", 3, 2)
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
        if not write_layout:      # 网页端会按实时 AQI 自己画指针，图片里就不画旧位置了
            d.line([(pos, bar_top + 1), (pos, bar_top + bar_h - 1)], fill=255, width=2)
            d.polygon([(pos - 5, bar_top - 1), (pos + 5, bar_top - 1), (pos, bar_top - 8)], fill=0)
        boxes["air_bar"] = {"x": int(x0), "w": int(tot), "top": int(bar_top), "h": int(bar_h)}
        f_pm = font(18)
        pm_txt = f"PM2.5 {air['pm25']} μg/m³    PM10 {air['pm10']} μg/m³"
        d.text((x0, bar_top + bar_h + 6),
               pm_txt,
               font=f_pm, fill=55)
        boxes["air_pm"] = {"x": int(x0) - 2, "y": int(bar_top + bar_h + 6) - 4,
                           "w": int(x1 - x0) + 4, "h": 28, "align": "left",
                           "base": int(bar_top + bar_h + 6 + f_pm.getmetrics()[0])}
        tighten("air_pm", pm_txt, (x0, bar_top + bar_h + 6), f_pm, "la", 4, 3)
        y = bar_top + bar_h + 32
    else:
        d.text((x0, y), "空气质量数据不可用", font=font(26), fill=90)
        y += 92
    d.line([(x0, y), (x1, y)], fill=140, width=2)

    # ---- 行情 ｜ 倒数日（一行两列，中间竖分隔线） ----
    y += 2
    split_x = x0 + 236          # 竖分隔线
    ccol_x = split_x + 16       # 右列（倒数日）起点
    d.text((x0, y), "行情", font=font(19), fill=115)
    d.text((ccol_x, y), "倒数日", font=font(19), fill=115)
    y += 22
    row_top = y

    # 左列：行情两行（上证 / 沪金）——与右列同字号：名称/数值 20 粗，次级 14 灰
    qs = (data.get("quotes") or [])[:2]
    f_name, f_val, f_sub = font(20, True), font(20, True), font(14)
    f_unit = font(13)
    qrows = []          # 供网页端覆盖实时行情用（记录每行数值的起点）
    for i, q in enumerate(qs):
        ry = row_top + i * 38
        # 名称只显示主名（"黄金(元/克)" → "黄金"），单位单独用 13px 灰字跟在数值后
        name = q["label"].split("(")[0]
        unit = q["label"][q["label"].find("(") + 1:q["label"].find(")")] if "(" in q["label"] else ""
        d.text((x0, ry), name, font=f_name, fill=0)
        lw = d.textlength(name, f_name)
        d.text((x0 + lw + 8, ry), q["value"], font=f_val, fill=0)
        vw = d.textlength(q["value"], f_val)
        vx = x0 + lw + 8
        qrows.append({"x": int(vx), "y": int(ry), "h": 32,
                      "base": int(ry + f_val.getmetrics()[0]),
                      "right": int(split_x - 6)})
        nx = x0 + lw + 8 + vw
        if unit:
            d.text((nx + 5, ry + 7), unit, font=f_unit, fill=110)
            nx += 5 + d.textlength(unit, f_unit)
        up = q["chg"] >= 0
        d.text((nx + 8, ry + 6),
               f"{'▲' if up else '▼'}{abs(q['chg']):.2f}%",
               font=f_sub, fill=(40 if up else 70))

    # 右列：倒数日两行
    today = now.date()
    for i, item in enumerate(cfg.get("countdowns", [])):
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
        ry = row_top + i * 38
        d.text((ccol_x, ry), item["name"], font=f_name, fill=0)
        d.text((ccol_x + d.textlength(item["name"], f_name) + 8, ry + 6),
               item["date"], font=f_sub, fill=115)
        d.text((x1, ry), tail, font=f_name, fill=0, anchor="ra")

    d.line([(split_x, row_top - 4), (split_x, row_top + 70)], fill=200, width=1)
    y = row_top + 72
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
        y += 30

    # ---- 页脚 ----
    # 紧跟在新闻下方，不再固定贴底部，避免和「今日头条」之间出现大段空白
    fy = y + 12
    d.line([(x0, fy), (x1, fy)], fill=195, width=1)
    note = f"更新 {(stamp_time or now).strftime('%H:%M')} · 行情 30 秒刷新"
    if data.get("stale"):
        note += " · 缓存数据"
    f_foot = font(16)
    d.text((W // 2, fy + 8), note, font=f_foot, fill=120, anchor="ma")
    boxes["footer"] = {"x": W // 2, "y": int(fy + 8) - 4, "w": W - 40, "h": 28,
                       "align": "center", "base": int(fy + 8 + f_foot.getmetrics()[0])}
    tighten("footer", note, (W // 2, fy + 8), f_foot, "ma", 4, 3)

    os.makedirs(OUT_DIR, exist_ok=True)
    if not with_clock:
        img = img.crop((0, CLOCK_CROP_TOP, W, H))
    path = os.path.join(OUT_DIR, out_name)
    img.save(path, "PNG", optimize=True)
    # 行情行坐标（裁切后坐标系），供 make_site.py 生成 HTML 实时行情覆盖层
    off = 0 if with_clock else CLOCK_CROP_TOP
    if write_layout:
        bl = {}
        for k, v in boxes.items():
            b = dict(v)
            if "y" in b:
                b["y"] = b["y"] - off
            if "top" in b:
                b["top"] = b["top"] - off
            if "base" in b:
                b["base"] = b["base"] - off
            bl[k] = b
        try:
            with open(os.path.join(OUT_DIR, "quote_layout.json"), "w", encoding="utf-8") as f:
                json.dump({"rows": [{"x": r["x"], "y": r["y"] - off,
                                     "h": r["h"], "base": r["base"] - off,
                                     "right": r["right"]} for r in qrows],
                           "boxes": bl,
                           "img_w": W, "img_h": img.size[1]}, f, ensure_ascii=False)
        except Exception:
            pass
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
