# My Media Lists —— 自用影视 + 小说 + 音乐订阅

只做一件事：把公开可用的源地址整理、探活，发布成 **两个可直接导入的地址**，供手机上的 **Koreplay** 和 **落雪音乐（LX Music）** 使用。不托管、不分发任何内容，也不收集任何个人信息。

## 两个地址

| 用途 | 地址 | 导入位置 |
|---|---|---|
| 影视 + 小说 | `https://ty1537653634.github.io/my-media-lists/valid_tvbox.json` | Koreplay → 设置 → 配置地址 |
| 音乐 | `https://ty1537653634.github.io/my-media-lists/lxmusic.js` | 落雪音乐 → 设置 → 自定义源管理 → 导入（网络链接） |

小说源名字带 `[书]`（番茄小说[书]、顶点小说[书]、笔趣阁[书] 等），Koreplay 首次进入「小说」栏目时按提示装一下小说扩展即可自动归类；**不需要安装「阅读」App**。

详细说明和一键复制按钮见 `https://ty1537653634.github.io/my-media-lists/`。

## 目录

| 文件 | 作用 |
|---|---|
| `build.py` | 主程序：拉取候选 → 探活 → 生成两个订阅地址与展示页 |
| `docs/valid_tvbox.json` | Koreplay 配置（纯 CMS 影视站 + drpy2 小说源，约 40 条） |
| `docs/lxmusic.js` | 落雪音乐单份自定义源脚本（自托管，避免上游失效） |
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

GitHub Pages 仓库是公开的：里面只有通用公开源地址，不含账号、搜索记录或观看记录；任何拿到地址的人都可以导入，因此不要把私人接口写进本仓库。只接入自己有权访问的服务，第三方上游的版权与可用性由其权利人决定，请勿商用或二次分发。
