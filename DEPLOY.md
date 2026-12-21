# 把 Kindle 看板挂到公网（Render 版）

成品效果：Kindle 打开 `https://<你的服务名>.onrender.com/`，页面每 5 分钟自动刷新，
和局域网版长得一模一样。电脑不用一直开着。

---

## 一、这套东西是怎么跑的

```
Kindle 浏览器  ──每5分钟请求──>  Render 上的 app.py
                                   ├─ 抓 Open-Meteo 天气 / 空气质量
                                   ├─ 抓 36氪 RSSHub 新闻
                                   └─ Pillow 画 600×800 灰度 PNG → 返回
```

- 不跑定时器，**请求来了才渲染**，渲染结果在内存缓存 4 分钟；
- Kindle 每 5 分钟来一次，等于每次都能拿到新图；
- 抓取失败自动沿用上一张图，Kindle 不会看到报错页。

## 二、文件说明

| 文件 | 作用 |
|---|---|
| `app.py` | 公网版入口（读 `PORT` 环境变量，监听 0.0.0.0） |
| `dashboard.py` | 抓数据 + 画图的核心，本地版和云端版共用 |
| `config.json` | 城市、坐标、刷新秒数、倒数日、RSS 源 |
| `requirements.txt` | 只有一个依赖：Pillow |
| `render.yaml` | Render 的部署配置（free 套餐 / 新加坡节点 / Python 3.11） |
| `fonts/NotoSansSC-*.otf` | 中文字体。云主机没有微软雅黑，必须自带 |

## 三、部署步骤

### 1. 建一个空仓库并推代码

在 GitHub 新建仓库（Private 或 Public 都行，**不要**勾选 README/.gitignore），然后在本目录执行：

```bash
git remote add origin https://github.com/<你的用户名>/<仓库名>.git
git branch -M main
git push -u origin main
```

> 如果提示要密码，用 Personal Access Token 代替密码（GitHub → Settings → Developer settings → Tokens）。

### 2. 在 Render 建服务

1. 打开 <https://dashboard.render.com/>，用 GitHub 账号登录；
2. 点 **New +** → **Web Service**；
3. 选中刚推的仓库 → **Connect**；
4. 表单照这个填（如果仓库里有 `render.yaml`，Render 会自动读，多数项已经填好）：

| 项目 | 填什么 |
|---|---|
| Name | 随便，比如 `kindle-dash`（会成为网址前缀） |
| Language | Python 3 |
| Region | Singapore |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python app.py` |
| Instance Type | **Free** |

5. 点 **Create Web Service**，等 2–4 分钟，日志里出现 `服务已启动` 就好了。

### 3. 把网址填进 Kindle

服务页顶部会显示 `https://xxxx.onrender.com`。在 Kindle 浏览器里打开它，
然后在浏览器菜单里「加入书签」，以后从书签进。

## 四、需要注意的三件事

1. **免费实例会休眠**：连续 15 分钟没有请求就睡，下一次请求要等 30–60 秒才出图。
   Kindle 每 5 分钟来一次，所以白天基本不会睡；晚上关机/待机久了，第二天第一次打开慢一点，属正常。
2. **免费额度**：一个免费 Web 实例 24 小时常开约 730 小时/月，在 750 小时额度内，不花钱。
3. **公网可访问**：这个网址任何人都能打开，页面上只有天气、日期、新闻。
   如果你以后在 `config.json` 的倒数日里加了私人日程，就等于公开了。

## 五、改内容

改 `config.json` 推到 GitHub，Render 会自动重新部署（约 1–2 分钟生效）：

```json
{
  "city": "西安",
  "latitude": 34.3416,
  "longitude": 108.9398,
  "refresh_seconds": 300,
  "countdowns": [
    {"name": "元旦", "date": "2027-01-01"},
    {"name": "春节", "date": "2027-02-06"}
  ],
  "rss": ["https://rsshub.ktachibana.party/36kr/newsflashes"]
}
```

## 六、本地调试

```bash
python dashboard.py          # 局域网版：带后台定时刷新，Kindle 走 http://<本机IP>:8000/
python dashboard.py --once   # 只渲染一张图，输出到 out/dashboard.png
python app.py                # 公网版逻辑：http://127.0.0.1:8000/
```
