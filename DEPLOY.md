# 把 Kindle 看板挂到公网（GitHub Actions + Pages）

最终效果：Kindle 打开 `https://<用户名>.github.io/<仓库名>/`，一页图，每 5 分钟自动重载。
不需要电脑开机，不需要注册任何云服务，不花一分钱。

---

## 一、它是怎么跑起来的

```
GitHub Actions（每 10 分钟）
   ├─ pip install -r requirements.txt
   ├─ python dashboard.py --once   抓天气/空气质量/新闻 → 画 600×800 PNG
   ├─ python make_site.py          生成 dist/index.html + dashboard.png
   └─ 发布 → GitHub Pages

Kindle 浏览器 → https://xxx.github.io/xxx/  （index.html 每 300 秒重载一次）
                         → dashboard.png  （带版本号，绕过 Pages 缓存）
```

图片**不提交进仓库**，是用 Actions 工件直接发布的，所以仓库体积不会随着每次渲染膨胀。

## 二、为什么是 10 分钟一次，不是 5 分钟

三件事叠在一起决定了实际节奏：

1. GitHub 的定时任务最小间隔是 5 分钟，但免费 runner 排队，实际会晚 2–10 分钟；
2. Pages 对内容统一打 `Cache-Control: max-age=600`，也就是**浏览器和 CDN 会缓存 10 分钟**，跑得比 10 分钟更勤，效果也不会更及时；
3. Pages 每小时有发布次数上限，12 次/小时容易触发限流。

**所以：页面本身每 5 分钟重载一次，图里的内容大约每 10–20 分钟更新一次。**
图下方那行「更新 HH:MM」是真实的渲染时间，一眼就能看出数据新旧。

想要更勤：把 `.github/workflows/dashboard.yml` 里的 `cron: "*/10 * * * *"` 改成 `*/5` 再推一次，但要接受可能被限流。

## 三、你要做的三步

### 1. 在 GitHub 建一个空仓库

- 必须 **Public**（GitHub 免费账号的私有仓库不能用 Pages）
- **不要**勾选 "Add a README file"、".gitignore"、"license"

记下仓库地址，形如 `https://github.com/你的用户名/kindle-dash.git`

### 2. 推送代码（本机已经 commit 好了，只差一个远端）

在本目录执行（PowerShell）：

```powershell
cd "C:\Users\maxwe\Doubao\chats\2026-12-21\new-chat\kindle-dashboard"
& "C:\Program Files\Git\cmd\git.exe" remote add origin https://github.com/你的用户名/kindle-dash.git
& "C:\Program Files\Git\cmd\git.exe" push -u origin main
```

第一次 push 会弹窗要 GitHub 账号密码 —— **密码位置填 Personal Access Token**：

> GitHub → 右上角头像 → Settings → Developer settings → Personal access tokens → Tokens (classic)
> → Generate new token → 勾上 `repo` → 生成后复制那串 `ghp_...` 当密码用

### 3. 打开 Pages

仓库页面 → **Settings** → 左侧 **Pages** → "Build and deployment" 的 **Source** 选 **GitHub Actions**。

然后去 **Actions** 标签页，点 `渲染并发布 Kindle 看板` → **Run workflow** 手动催一次。
等 1–2 分钟变绿，Pages 那里会显示网址：

```
https://你的用户名.github.io/kindle-dash/
```

### 4. Kindle 上打开

浏览器输入上面这个网址 → 菜单里加入书签 → 搜索框输入 `~ds` 保持常亮（重启恢复）。

## 四、需要知道的几件事

| 事项 | 说明 |
|---|---|
| 仓库必须公开 | 免费账号的私有仓库不支持 Pages。代码和 `config.json`（含倒数日）都会被看到 |
| 免费额度 | 公开仓库的 Actions 分钟数不限，Pages 流量也免费 |
| 定时任务会被停 | 仓库 60 天没有任何提交，GitHub 会自动停用定时工作流。工作流里已经带了「每日保活提交」，每天往 `.keepalive` 写一行，不会停 |
| 抓取失败怎么办 | 自动沿用 `last_good.json`，Kindle 不会看到报错页 |
| 想改内容 | 改 `config.json` → 推送 → 自动重新部署，1–2 分钟生效 |

## 五、改配置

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

改完：

```powershell
& "C:\Program Files\Git\cmd\git.exe" commit -am "调整倒数日"
& "C:\Program Files\Git\cmd\git.exe" push
```

## 六、本地仍在用的两套跑法

```powershell
python dashboard.py          # 局域网版：后台每 5 分钟自动渲染，Kindle 走 http://192.168.x.x:8000/
python dashboard.py --once   # 只渲染一张 out/dashboard.png
python app.py                # 公网版的服务端逻辑（Render 用），本机可调试 http://127.0.0.1:8000/
```

## 七、备选方案：Render（要注册账号，但刷新更准）

如果哪天受不了 10–20 分钟的延迟，这套代码已经能直接上 Render：
`app.py` + `requirements.txt` + `render.yaml` 都在仓库里，注册后 New → Web Service → 选仓库即可。
区别：Render 是请求时实时渲染，Kindle 每 5 分钟来一次就刷新一次，精确 5 分钟。
