# My Media Lists —— 自建源清单聚合与验活

一套独立实现的「上游清单 → 探活分级 → 按 App 导出 → GitHub Pages 自动发布」小工具。只处理**源清单（JSON / M3U 文本）**，不托管任何影视、小说或音频内容。

## 文件

| 文件 | 作用 |
|---|---|
| `upstreams.json` | 上游清单与参数（超时、并发、拉取间隔、复核周期、失败阈值） |
| `keeper.py` | 聚合 / 探活 / 导出主程序，全部逻辑在此 |
| `requirements.txt` | 唯一依赖 `requests` |
| `.github/workflows/update.yml` | 每 2 天自动跑 `keeper.py all` 并发布 Pages |
| `data/store.json` | 运行状态（自动生成，由 Actions cache 持久化） |
| `docs/` | 导出物，GitHub Pages 直接发布此目录 |

## 本地运行

```powershell
pip install -r requirements.txt
python keeper.py status
python keeper.py fetch --force
python keeper.py validate --batch 100
python keeper.py export
# 本地预览导出页
cd docs; python -m http.server 8080
```

一键跑完三步：`python keeper.py all --force --batch 300`

## 探活分级

| 标记 | 含义 | 处理 |
|---|---|---|
| 绿 `valid` | 规则与站点正常 | 导出到 `valid_*` |
| 黄 `flaky` | 站点在但规则/接口失效 | 保留在 `flaky.json` 与状态页，不计死亡 |
| 红 `dead` | 站点整体不可达或结构无效 | 连续失败 `fail_limit`（默认 3）次后移入墓碑，不再入库 |

复核有效期由 `recheck_hours` 控制（默认 360 小时 = 15 天），`validate --all` 可强制全量复核。

## 导出物与填法

| 文件 | 给谁用 | 在哪填 |
|---|---|---|
| `valid_tvbox.json` | Koreplay / TVBox / 影视仓 | 设置 → 接口配置 → 粘贴订阅地址 |
| `peek_tvbox.json` | 羊壳（PeekPro）等只认单仓的壳 | 设置 → 接口配置 |
| `valid_tvbox_multi.json` | 支持 storeHouse 多仓的壳 | 多仓订阅地址 |
| `valid.json` | 阅读 Legado | 书源管理 → 网络导入 |
| `valid_subscribe.json` | 阅读 Legado | 我的 → 订阅 → 网络导入 |
| `valid_iptv.m3u` | VLC / Kodi / DIYP / TVBox | 播放列表或直播源地址 |
| `peek_iptv.txt` | 羊壳直播 | 直播 → 直播源 → 添加 |
| `valid_music.json` | 洛雪 LX / 羊壳音乐 | 脚本地址清单，逐条导入 |
| `status.md` / `index.html` | 人看 | 展示页与探活报告 |

## 部署到 GitHub Pages

1. 新建 **Public** 仓库，把本目录文件 push 到 `main`
2. `Settings → Pages` → Source 选 **GitHub Actions**
3. `Settings → Actions → General` → Workflow permissions 选 **Read and write permissions**
4. `Actions` → 手动运行 `update-and-deploy`
5. 打开 `https://<用户名>.github.io/<仓库>/` 查看展示页与订阅链接

## 维护上游

编辑 `upstreams.json` 的 `upstreams` 数组，每个条目：`name`、`url`、`type`（`tvbox` / `book` / `subscribe` / `iptv` / `collect` / `videosite` / `music`）、`enabled`。改完 commit & push 即可。也可把 JSON 放到 `data/user_submit/*.json` 后运行 `python keeper.py ingest`。

## 合规提醒

只接入自己有权访问的服务；本工具不内置、不分发任何内容。第三方上游的版权、授权与可用性由其权利人决定，请勿商用或二次分发。
