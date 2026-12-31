# My Media Lists —— 自用影视 + 音乐订阅

只做一件事：把公开可用的源地址整理、探活，发布成 **两个可直接导入的地址**，供手机上的 **Koreplay** 和 **落雪音乐（LX Music）** 使用。不托管、不分发任何内容，也不收集任何个人信息。

## 两个地址

| 用途 | 地址 | 导入位置 |
|---|---|---|
| 影视 | `https://ty1537653634.github.io/my-media-lists/valid_tvbox.json` | Koreplay → 设置 → 配置地址 |
| 音乐 | `https://ty1537653634.github.io/my-media-lists/lxmusic.js` | 落雪音乐 → 设置 → 自定义源管理 → 导入（网络链接） |

两个地址都发布在 GitHub Pages，不依赖 `raw.githubusercontent.com`（国内经常连不上）。音乐源自带搜索与播放，直连 `oiapi.net`，无需代理；影视源仅保留 `ac=list` 与 `ac=detail` 搜索都实测有结果的站点，JSON CMS 用 `type: 1`、XML CMS 用 `type: 0`。

详细说明和一键复制按钮见 `https://ty1537653634.github.io/my-media-lists/`。

## 目录

| 文件 | 作用 |
|---|---|
| `build.py` | 主程序：拉取候选 → 探活（含搜索验证）→ 生成影视配置与展示页 |
| `docs/valid_tvbox.json` | Koreplay 配置（纯 CMS 影视站，type 已按 JSON/XML 区分） |
| `docs/lxmusic.js` | 落雪音乐单份自包含自定义源（自带 musicSearch + musicUrl） |
| `docs/index.html` | 使用说明与一键复制 |
| `docs/status.json` | 最近更新时间与站点计数 |
| `.github/workflows/update.yml` | 每 2 天自动重建并发布 Pages |

旧版通用聚合脚本 `keeper.py` 与 `upstreams.json` 保留作备查，当前自动更新不再调用。

## 本地运行

```powershell
pip install -r requirements.txt
$env:HTTPS_PROXY = 'socks5h://127.0.0.1:7890'   # 需要代理时
$env:HTTP_PROXY  = 'socks5h://127.0.0.1:7890'
python build.py
cd docs; python -m http.server 8080
```

## 隐私与合规

- 公开仓库，任何人都能看到这两个地址；仅含公开源 URL 与自写脚本，不含账号、Cookie、Token、密钥或浏览记录。
- 不缓存、不代理、不存储任何媒体内容或播放记录，全部请求由用户的 App 直接发往对应公开源。
- 仅自用，请遵守当地法律法规。
