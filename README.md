# Kindle 桌面看板（Kindle 7 / KT2 适配）

电脑端定时抓数据 → 渲染成 600×800 黑白 PNG → 本地 HTTP 服务 → Kindle 浏览器定时重载。
不改动 Kindle 系统，不越狱。

## Kindle 上的使用步骤

1. Kindle 和这台电脑连同一个 Wi-Fi。
2. 打开「体验版网页浏览器」，输入：**http://192.168.188.10:8000/**
3. 在 Kindle 搜索框输入 `~ds` 回车，关闭自动休眠（屏幕才不会黑掉停更），建议插着充电线。
4. 页面每 5 分钟自动整页重载一次，即一次 e-ink 全刷。

## 电脑上的启停

```powershell
# 启动（后台）
cd "C:\Users\maxwe\Doubao\chats\2026-12-21\new-chat\kindle-dashboard"
& python dashboard.py

# 只渲染一张图，不起服务
& python dashboard.py --once

# 查看运行日志
Get-Content .\server.log -Tail 20
```

## 改内容

编辑 `config.json` 后重启服务：

| 字段 | 说明 |
| --- | --- |
| `city` / `latitude` / `longitude` | 城市名与坐标（天气、空气质量都用它） |
| `refresh_seconds` | 刷新间隔，默认 300 秒 |
| `countdowns` | 倒数日，`name` + `date`（YYYY-MM-DD），可增删多行 |
| `rss` | 新闻源，按顺序尝试，取第一条标题 |
| `port` | 服务端口，默认 8000 |

## 数据来源

- 天气、空气质量：Open-Meteo 免费接口，无需 API key
- 新闻：36氪 RSS → IT之家 RSS（前者失败自动切换）
- 抓取失败时自动沿用 `last_good.json` 里的上次数据，页脚会标注「缓存数据」

## 已知限制

- **电脑必须开机**，服务才可用；电脑关机或睡眠，Kindle 那边就停止更新。
- 首次启动 Windows 防火墙可能弹窗，需要允许 Python 的入站访问，否则 Kindle 连不上。
  当前网络被识别为「公用网络」，若 Kindle 打不开，需在管理员 PowerShell 里执行：
  `New-NetFirewallRule -DisplayName "Kindle Dashboard 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Any`
- 电脑 IP 由路由器分配，可能变化。建议在路由器里给这台电脑做静态绑定。
- 当前用的是豆包运行环境自带的 Python，路径可能随更新变化；长期使用建议装一个正式 Python。

## 文件说明

- `dashboard.py`：抓取 + 渲染 + HTTP 服务（单文件，无第三方依赖，仅需 Pillow）
- `config.json`：内容配置
- `out/dashboard.png`：最新渲染结果
- `last_good.json`：上次成功抓到的数据，用于断网兜底
- `server.log`：运行日志
