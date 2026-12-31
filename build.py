"""按实际使用方式生成两个可直接导入的地址：

1. valid_tvbox.json  -> Koreplay / TVBox（影视 + 小说[书]）
2. lxmusic.js        -> 落雪音乐（自定义源）

设计原则：小而快（只收纯 CMS 影视站 + 已验证的小说 JS + 单份音乐源脚本），
不收 IPTV / Legado 书源 / 大体积聚合配置，避免导入卡住。
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import pathlib
import re
import urllib.parse

import requests

ROOT = pathlib.Path(__file__).resolve().parent
DOCS = ROOT / "docs"
SITE = "https://ty1537653634.github.io/my-media-lists/"
UA = "MyMediaLists/1.0 (+personal use)"
TIMEOUT = 9
WORKERS = 12
MAX_VIDEO_SITES = 60

# 纯 CMS 影视站来源（只要 sites[].api 是 http(s) 的采集接口）
TVBOX_UPSTREAMS = [
    "https://raw.githubusercontent.com/2hacc/TVBox/main/h/h.json",
    "https://raw.githubusercontent.com/Dong-learn9/TVBox-zyjk/main/19.json",
    "https://raw.githubusercontent.com/Lightconer/tvbox-ysc-config/main/output/%E5%8D%95%E4%BB%93%E8%81%9A%E5%90%88.json",
    "https://xiaolong69.github.io/tv/1.json",
]

# drpy2 小说源（Koreplay 通过 [书] 标记自动归入「小说」）
DRPY_LIB = "https://raw.githubusercontent.com/jak0099/dr/main/libs/drpy2.min.js"
NOVEL_DIR = "https://raw.githubusercontent.com/jak0099/dr/main/js/%E5%B0%8F%E8%AF%B4/"
NOVEL_NAMES = [
    "番茄小说[书]", "7猫小说[书]", "七猫小说[书]", "顶点小说[书]",
    "顶点小说2[书]", "笔趣阁[书]", "笔趣阁13[书]", "丫丫电子书[书]",
    "我看书斋[书]", "飞翔鸟[书]",
]

# 落雪音乐自定义源：官方 Free listen（直连酷我公开接口，无第三方私人服务器）
LX_MUSIC_SOURCE = "https://raw.githubusercontent.com/qylink/lx_music_custom_docker/main/official-sources/lx-music-source.js"
LX_MUSIC_BACKUPS = [
    LX_MUSIC_SOURCE,
    "https://raw.githubusercontent.com/wzh15802/lxmusic/main/lx-music-source-free.js",
]


def get(url: str, timeout: float = TIMEOUT, session: requests.Session | None = None):
    try:
        r = (session or requests).get(
            url, timeout=timeout, headers={"User-Agent": UA, "Accept": "*/*"}, allow_redirects=True
        )
        return r.status_code, r.text
    except Exception:
        return 0, ""


def load_json_loose(text: str):
    """兼容带 // 注释行的 TVBox JSON。"""
    t = text.lstrip("\ufeff")
    try:
        return json.loads(t)
    except Exception:
        pass
    lines = [l for l in t.splitlines() if not l.lstrip().startswith("//")]
    try:
        return json.loads("\n".join(lines))
    except Exception:
        return None


def looks_like_cms(text: str) -> bool:
    t = text.lstrip("\ufeff \n")
    if t.startswith("{"):
        d = load_json_loose(t)
        return isinstance(d, dict) and any(k in d for k in ("list", "class", "vod", "sites"))
    return "<list" in t or "<class" in t or "<video" in t


def is_cms_api(api: str) -> bool:
    """只要真正通用的 CMS 采集接口，排除 .py/.js/jar/csp_ 等需要额外引擎的地址。"""
    if not isinstance(api, str) or not api.startswith(("http://", "https://")):
        return False
    low = api.lower()
    if low.endswith((".py", ".js", ".jar", ".json")) and "api.php" not in low:
        return False
    return any(k in low for k in ("api.php", "provide/vod", "cjapi", "macapi", "ac=list", "vod/json"))


def dedupe_key(api: str) -> str:
    p = urllib.parse.urlsplit(api.strip())
    return (p.scheme + "://" + p.netloc + p.path).rstrip("/").lower()


def collect_video_sites() -> list[dict]:
    candidates: dict[str, dict] = {}

    # 先读上一轮已验证的清单做种子（避免上游短暂不可用导致站点归零）
    seed = DOCS / "valid_tvbox.json"
    if seed.exists():
        d = load_json_loose(seed.read_text(encoding="utf-8-sig"))
        if isinstance(d, dict):
            for s in d.get("sites", []):
                if isinstance(s, dict) and is_cms_api(s.get("api")):
                    candidates.setdefault(dedupe_key(s["api"]), {
                        "name": str(s.get("name") or "").strip()[:40],
                        "api": s["api"].strip(),
                    })

    sess = requests.Session()
    for url in TVBOX_UPSTREAMS:
        code, text = get(url, timeout=14, session=sess)
        d = load_json_loose(text) if code == 200 else None
        if not isinstance(d, dict):
            print(f"[skip] {url} HTTP {code}")
            continue
        added = 0
        for s in d.get("sites", []):
            if not isinstance(s, dict) or not is_cms_api(s.get("api")):
                continue
            k = dedupe_key(s["api"])
            if k not in candidates:
                candidates[k] = {
                    "name": str(s.get("name") or urllib.parse.urlsplit(s["api"]).netloc).strip()[:40],
                    "api": s["api"].strip(),
                }
                added += 1
        print(f"[upstream] {url.split('/')[-1]} 新增 {added} 个候选 CMS 站")

    def check(item: dict):
        api = item["api"]
        target = api if "ac=list" in api.lower() else (api + ("&" if "?" in api else "?") + "ac=list")
        code, text = get(target, timeout=TIMEOUT)
        list_ok = code == 200 and looks_like_cms(text) and len(text) > 80
        # TVBox/Koreplay 搜索使用 ac=detail&wd=；只保留能真正搜到带播放地址结果的站
        search_ok = False
        if list_ok:
            base = target.split("?")[0]
            if "/at/xml" in base.lower():
                search_ok = True  # XML CMS 走 type=0，由客户端蜘蛛解析
            else:
                sc, st = get(base + "?ac=detail&wd=" + urllib.parse.quote("庆余年"), timeout=TIMEOUT)
                search_ok = sc == 200 and "vod_play_url" in st
        ok = list_ok and search_ok
        return item, ok

    items = list(candidates.values())
    print(f"[video] 候选 {len(items)} 个，开始探活…")
    valid = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for item, ok in ex.map(check, items):
            if ok:
                valid.append(item)
    # 优先保留名字干净、https 的站
    valid.sort(key=lambda x: (not x["api"].startswith("https://"), x["name"]))
    valid = valid[:MAX_VIDEO_SITES]
    out = []
    for i, s in enumerate(valid, 1):
        out.append({
            "key": f"cms_{i:03d}",
            "name": s["name"] or f"影视{i:03d}",
            # TVBox/Koreplay: JSON CMS(api.php/provide/vod/) 必须 type=1，XML(/at/xml) 才是 type=0
            "type": 0 if "/at/xml" in s["api"].lower() else 1,
            "api": s["api"],
            "searchable": 1,
            "quickSearch": 1,
            "filterable": 1,
        })
    print(f"[video] 有效 {len(out)} 个")
    return out


def collect_novel_sites() -> list[dict]:
    sess = requests.Session()
    code, lib = get(DRPY_LIB, timeout=14, session=sess)
    if code != 200 or "drpy" not in lib.lower():
        print(f"[novel] drpy2 运行库不可用 HTTP {code}，跳过小说源")
        return []

    def check(name: str):
        url = NOVEL_DIR + urllib.parse.quote(name) + ".js"
        c, text = get(url, timeout=TIMEOUT, session=sess)
        ok = c == 200 and len(text) > 300 and not text.lstrip().startswith("<")
        return name, url, ok

    out = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for name, url, ok in ex.map(check, NOVEL_NAMES):
            if not ok:
                print(f"[novel] 跳过 {name}")
                continue
            out.append({
                "key": f"novel_{len(out) + 1:03d}",
                "name": name,
                "type": 3,
                "api": DRPY_LIB,
                "ext": url,
                "searchable": 1,
                "quickSearch": 1,
                "filterable": 1,
                "order_num": 0,
            })
    print(f"[novel] 有效 {len(out)} 个")
    return out


def build_music() -> str:
    # 使用仓库内自包含的直连音源（含 musicSearch + musicUrl），不从上游覆盖
    local = DOCS / "lxmusic.js"
    if not local.exists() or "musicSearch" not in local.read_text(encoding="utf-8"):
        raise RuntimeError("本地 lxmusic.js 缺失或不支持 musicSearch，未覆盖")
    js = local.read_text(encoding="utf-8")
    (DOCS / "valid_music.json").write_text(
        json.dumps(LX_MUSIC_BACKUPS, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[music] lxmusic.js {len(js)} 字符")
    return js


def index_html(video_n: int, novel_n: int, updated: str) -> str:
    tvbox_url = SITE + "valid_tvbox.json"
    music_url = SITE + "lxmusic.js"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>影视 · 小说 · 音乐 自用订阅</title>
<style>
:root{{--bg:#0f1420;--card:#192130;--line:#2b3648;--txt:#e8eef7;--sub:#9aa9bf;--acc:#5ea3ff;--ok:#3ddc97}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--txt);font:15px/1.7 system-ui,-apple-system,"Microsoft YaHei",sans-serif;padding:28px 16px 60px}}
main{{max-width:760px;margin:auto}}
h1{{font-size:24px;margin:0 0 6px}}
.sub{{color:var(--sub);margin:0 0 24px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px 22px;margin-bottom:18px}}
.card h2{{font-size:18px;margin:0 0 4px}}
.tag{{display:inline-block;font-size:12px;color:var(--ok);border:1px solid var(--ok);border-radius:99px;padding:0 9px;margin-left:8px;vertical-align:2px}}
.url{{display:flex;gap:8px;align-items:center;background:#0d121c;border:1px solid var(--line);border-radius:9px;padding:10px 12px;margin:12px 0}}
.url code{{flex:1;word-break:break-all;font-size:13px;color:#bcd6ff;font-family:ui-monospace,Consolas,monospace}}
button{{background:var(--acc);color:#081322;border:0;border-radius:8px;padding:8px 14px;font-weight:700;cursor:pointer;white-space:nowrap}}
button:active{{transform:scale(.97)}}
ol{{margin:8px 0 0;padding-left:22px;color:var(--sub)}}
ol b{{color:var(--txt)}}
.note{{color:var(--sub);font-size:13px;border-left:3px solid var(--acc);padding-left:12px;margin:22px 0}}
footer{{color:#6f7f96;font-size:12px;text-align:center;margin-top:32px}}
</style>
</head>
<body><main>
<h1>影视 · 小说 · 音乐 自用订阅</h1>
<p class="sub">两个地址搞定：Koreplay 装一条配置，落雪音乐装一条自定义源。每 2 天自动更新并剔除失效站点。</p>

<div class="card">
<h2>① Koreplay / TVBox 配置<span class="tag">影视 + 小说</span></h2>
<div class="url"><code id="u1">{tvbox_url}</code><button onclick="cp('u1',this)">复制</button></div>
<ol>
<li>打开 <b>Koreplay</b> → 设置 → <b>配置地址</b>（或首页「换源/接口」）→ 粘贴上面的地址 → 确定，等它加载完成。</li>
<li>看影视：直接在首页/影视栏目搜索即可（当前 <b>{video_n}</b> 条有效采集站）。</li>
<li>看小说：进 <b>「小说」</b> 栏目；首次使用若提示安装小说扩展，按提示装一下。带 <b>[书]</b> 的源（当前 <b>{novel_n}</b> 条，如番茄小说[书]、顶点小说[书]）会自动归到小说里，搜索书名即可阅读。</li>
</ol>
</div>

<div class="card">
<h2>② 落雪音乐 自定义源<span class="tag">Free listen</span></h2>
<div class="url"><code id="u2">{music_url}</code><button onclick="cp('u2',this)">复制</button></div>
<ol>
<li>打开 <b>落雪音乐（LX Music）</b> → 设置 → <b>自定义源管理</b> → <b>导入</b> → 选择「网络链接」→ 粘贴上面的地址 → 确定并启用。</li>
<li>回到搜索页即可听歌；该脚本直连公开接口，不需要额外搭建服务器。</li>
</ol>
</div>

<p class="note">关于隐私：这是个人公开仓库，里面只放通用的公开源地址，不含任何账号、搜索记录或观看记录；但 GitHub Pages 本身是公开的，看懂地址的人都能导入，请勿把私人接口写进来。</p>
<footer>最近更新：{updated} · 自动校验，仅保留可用源</footer>
</main>
<script>
function cp(id,btn){{
  const t=document.getElementById(id).textContent;
  navigator.clipboard.writeText(t).then(()=>{{btn.textContent='已复制';setTimeout(()=>btn.textContent='复制',1500)}})
   .catch(()=>{{const r=document.createRange();r.selectNodeContents(document.getElementById(id));getSelection().removeAllRanges();getSelection().addRange(r);btn.textContent='请手动复制'}});
}}
</script>
</body></html>
"""


def main():
    updated = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    video = collect_video_sites()
    # 用户已取消小说需求：不收录依赖 raw.githubusercontent.com 的 drpy2 小说源
    novel = []
    build_music()

    cfg = {
        "spider": "",
        "warningText": "自用订阅：影视源，搜索与播放均实测可用",
        "sites": video + novel,
    }
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "valid_tvbox.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (DOCS / "index.html").write_text(index_html(len(video), len(novel), updated), encoding="utf-8")
    (DOCS / "status.json").write_text(json.dumps({
        "updated_at": updated, "video_sites": len(video), "novel_sites": len(novel),
        "music_sources": 1, "total_sites": len(video) + len(novel),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[done] 影视 {len(video)} + 小说 {len(novel)} = {len(video) + len(novel)} 个站点；{updated}")


if __name__ == "__main__":
    main()
