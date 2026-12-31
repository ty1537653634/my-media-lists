#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""My Media Lists —— 上游源清单聚合 / 探活 / 导出（独立自写实现）

命令：
    python keeper.py fetch [--force] [--skip-known]
    python keeper.py validate [--all] [--flaky] [--batch N]
    python keeper.py ingest
    python keeper.py export
    python keeper.py status
    python keeper.py all [--force] [--batch N]

数据流：upstreams.json -> data/store.json -> docs/*（GitHub Pages 直接发布 docs）
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import sys
import time
from urllib.parse import urlparse

try:
    import requests
except ImportError:
    sys.exit("缺少 requests，请先运行：pip install -r requirements.txt")

ROOT = pathlib.Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "upstreams.json"
DATA_DIR = ROOT / "data"
DOCS_DIR = ROOT / "docs"
STORE_PATH = DATA_DIR / "store.json"
SUBMIT_DIR = DATA_DIR / "user_submit"

DEFAULTS = {
    "user_agent": "MyMediaLists/1.0 (+personal use)",
    "timeout": 12,
    "workers": 10,
    "fetch_gap_days": 6,
    "fail_limit": 3,
    "validate_batch": 300,
    "recheck_hours": {k: 360 for k in
                      ("book", "subscribe", "tvbox", "iptv", "collect", "videosite", "music")},
    "upstreams": [],
}

TYPES = ("book", "subscribe", "tvbox", "iptv", "collect", "videosite", "music")
CN = {"book": "Legado书源", "subscribe": "Legado订阅", "tvbox": "TVBox配置",
      "iptv": "IPTV直播", "collect": "苹果CMS采集", "videosite": "影视站点",
      "music": "音乐脚本"}

UA_RE = re.compile(r"^(Mozilla|curl|MyMediaLists)", re.I)
JS_URL_RE = re.compile(r"https?://[^\s\"'<>]+?\.js(?:\?[^\s\"'<>]*)?", re.I)


# ------------------------------ 基础工具 ------------------------------
def now_ts() -> float:
    return time.time()


def iso(ts: float | None = None) -> str:
    return dt.datetime.fromtimestamp(ts or now_ts(), dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def load_config() -> dict:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig")) if CONFIG_PATH.exists() else {}
    merged = dict(DEFAULTS)
    merged.update(cfg)
    merged["recheck_hours"] = {**DEFAULTS["recheck_hours"], **cfg.get("recheck_hours", {})}
    return merged


def empty_store() -> dict:
    return {"version": 1, "sources": [], "dead": {}, "upstreams": {},
            "last_fetch": 0, "last_validate_day": "", "updated_at": None}


def load_store() -> dict:
    store = empty_store()
    if STORE_PATH.exists():
        try:
            saved = json.loads(STORE_PATH.read_text(encoding="utf-8-sig"))
            if isinstance(saved, dict):
                store.update(saved)
        except Exception as exc:
            print(f"[warn] store.json 读取失败，已重置：{exc}")
    return store


def save_store(store: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    store["updated_at"] = iso()
    tmp = STORE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STORE_PATH)


def write_text(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_json(path: pathlib.Path, obj) -> None:
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=2))


def http_get(url: str, cfg: dict, timeout: float | None = None,
             head_first: bool = False, session: requests.Session | None = None):
    """返回 (status_code, text, final_url, error)。网络异常不抛出。"""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return 0, "", url, "非 http(s) 地址"
    sess = session or requests
    kw = {"timeout": timeout or cfg["timeout"],
          "headers": {"User-Agent": cfg["user_agent"], "Accept": "*/*"},
          "allow_redirects": True}
    try:
        if head_first:
            try:
                r = sess.head(url, **kw)
                if r.status_code < 400 or r.status_code in (403, 405, 406, 501):
                    return r.status_code, "", r.url, None
            except requests.RequestException:
                pass
        r = sess.get(url, **kw)
        return r.status_code, r.text, r.url, None
    except requests.RequestException as exc:
        return 0, "", url, str(exc)[:180]


def parse_json(text: str):
    try:
        return json.loads(text.lstrip("\ufeff").strip())
    except Exception:
        return None


def source_id(kind: str, key: str) -> str:
    return f"{kind}|{hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]}"


def make_record(kind: str, name: str, url: str = "", raw=None, origin: str = "") -> dict:
    key = url or name or json.dumps(raw, ensure_ascii=False, sort_keys=True)
    return {
        "id": source_id(kind, key),
        "type": kind,
        "name": (name or url or "未命名")[:120],
        "url": url,
        "raw": raw,
        "origin": origin,
        "status": "new",
        "fails": 0,
        "checked_at": 0,
        "detail": "",
        "discovered_at": iso(),
    }


# ------------------------------ 上游解析 ------------------------------
def extract_records(kind: str, text: str, url: str, name: str, cfg: dict) -> list[dict]:
    """把一个上游响应解析成若干标准源记录。"""
    out: list[dict] = []
    if kind in ("book", "subscribe"):
        data = parse_json(text)
        items = data if isinstance(data, list) else (data.get("sources") if isinstance(data, dict) else None)
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                nm = str(it.get("bookSourceName") or it.get("name") or it.get("title") or "")
                key = str(it.get("bookSourceUrl") or it.get("sourceUrl") or it.get("searchUrl") or nm)
                if nm or key:
                    out.append(make_record(kind, nm, key, raw=it, origin=name))
        return out

    if kind == "tvbox":
        data = parse_json(text)
        if not isinstance(data, dict):
            return out
        houses = data.get("storeHouse")
        if isinstance(houses, list) and houses:
            for h in houses:
                if isinstance(h, dict) and h.get("url"):
                    out.append(make_record("tvbox", str(h.get("name") or h["url"]),
                                           str(h["url"]), origin=name))
            return out
        sites = data.get("sites")
        if isinstance(sites, list):
            out.append(make_record("tvbox", name, url, raw=data, origin=name))
        return out

    if kind == "iptv":
        pending_name = ""
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("#EXTINF"):
                m = re.search(r",\s*(.*)$", line)
                pending_name = (m.group(1) if m else "").strip()
                continue
            if line.startswith("#"):
                continue
            if line.startswith(("http://", "https://")):
                out.append(make_record("iptv", pending_name or urlparse(line).netloc, line, origin=name))
                pending_name = ""
            elif re.match(r"^[^,#\s]+,[a-zA-Z]+://", line):
                ch, stream = line.split(",", 1)
                out.append(make_record("iptv", ch.strip(), stream.strip(), origin=name))
        return out

    if kind == "music":
        if url.lower().endswith(".js"):
            return [make_record("music", name, url, origin=name)]
        data = parse_json(text)
        links: list[str] = []
        if isinstance(data, dict) and isinstance(data.get("plugins"), list):
            links = [str(p.get("url") or p.get("js") or "") for p in data["plugins"]
                     if isinstance(p, dict)]
        elif isinstance(data, list):
            links = [str(x) for x in data if isinstance(x, str)]
        links += JS_URL_RE.findall(text)
        seen = set()
        for link in links:
            link = link.strip()
            if link.startswith(("http://", "https://")) and link not in seen:
                seen.add(link)
                out.append(make_record("music", pathlib.Path(urlparse(link).path).name, link, origin=name))
        return out

    if kind in ("collect", "videosite"):
        return [make_record(kind, name, url, origin=name)]
    return out


# ------------------------------ 命令：fetch ------------------------------
def cmd_fetch(args, cfg: dict, store: dict) -> None:
    gap = cfg["fetch_gap_days"] * 86400
    if not args.force and store.get("last_fetch", 0) and now_ts() - store["last_fetch"] < gap:
        days = (now_ts() - store["last_fetch"]) / 86400
        print(f"[fetch] 距上次拉取 {days:.1f} 天 < {cfg['fetch_gap_days']} 天，跳过（--force 可强制）")
        return

    existing = {s["id"] for s in store["sources"]}
    banned = set(store.get("dead", {}).keys())
    added = 0
    sess = requests.Session()
    for up in cfg["upstreams"]:
        if up.get("enabled", True) is False:
            continue
        kind, url, name = up.get("type", ""), up.get("url", ""), up.get("name", "")
        if kind not in TYPES or not url.startswith(("http://", "https://")):
            print(f"[skip] {name}: 类型或地址不合法 ({kind})")
            continue
        t0 = time.time()
        code, text, _, err = http_get(url, cfg, session=sess)
        info = {"last_fetch": iso(), "type": kind, "url": url, "count": 0}
        if err or code >= 400:
            info["status"] = "error"
            info["error"] = err or f"HTTP {code}"
            store.setdefault("upstreams", {})[name] = info
            print(f"[fail] {name}: {info['error']}")
            continue
        recs = extract_records(kind, text, url, name, cfg)
        fresh = [r for r in recs if r["id"] not in existing and r["id"] not in banned]
        # 上游本身也是记录（tvbox 单仓 / collect / videosite / 单 .js）时，把上游地址带上便于探活
        if getattr(args, "skip_known", True):
            store["sources"].extend(fresh)
            added += len(fresh)
        else:
            by_id = {s["id"]: i for i, s in enumerate(store["sources"])}
            for r in recs:
                if r["id"] in banned:
                    continue
                if r["id"] in by_id:
                    if r.get("raw") is not None:
                        store["sources"][by_id[r["id"]]]["raw"] = r["raw"]
                else:
                    store["sources"].append(r)
                    added += 1
        existing.update(r["id"] for r in recs)
        info.update({"status": "ok", "count": len(recs), "new": len(fresh),
                     "seconds": round(time.time() - t0, 2)})
        store.setdefault("upstreams", {})[name] = info
        print(f"[ok  ] {name}: 解析 {len(recs)} 条，新增 {len(fresh)} 条 ({info['seconds']}s)")
    store["last_fetch"] = now_ts()
    save_store(store)
    print(f"[fetch] 完成，新增 {added} 条，库存 {len(store['sources'])} 条")


# ------------------------------ 命令：ingest ------------------------------
def cmd_ingest(args, cfg: dict, store: dict) -> None:
    if not SUBMIT_DIR.exists():
        print("[ingest] 无 data/user_submit 目录，跳过")
        return
    existing = {s["id"] for s in store["sources"]}
    banned = set(store.get("dead", {}).keys())
    added = 0
    for fp in sorted(SUBMIT_DIR.glob("*.json")):
        try:
            data = json.loads(fp.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            print(f"[skip] {fp.name}: {exc}")
            continue
        items = data if isinstance(data, list) else data.get("sources", [data])
        if not isinstance(items, list):
            continue
        for it in items:
            if not isinstance(it, dict) or not it.get("type") or not it.get("url"):
                continue
            rec = make_record(it["type"], str(it.get("name") or it["url"]),
                              str(it["url"]), it.get("raw"), origin=fp.stem)
            if rec["id"] not in existing and rec["id"] not in banned:
                store["sources"].append(rec)
                existing.add(rec["id"])
                added += 1
    save_store(store)
    print(f"[ingest] 导入 {added} 条")


# ------------------------------ 探活逻辑 ------------------------------
def looks_like_cms(text: str) -> bool:
    t = text.lstrip("\ufeff \n")
    if t.startswith("{"):
        d = parse_json(t)
        return isinstance(d, dict) and any(k in d for k in ("list", "class", "vod", "sites"))
    return ("<list" in t or "<class" in t or "<video" in t)


def probe(rec: dict, cfg: dict, sess: requests.Session) -> tuple[str, str]:
    """返回 (valid | flaky | dead, 说明)。"""
    kind, url, raw = rec["type"], rec.get("url", ""), rec.get("raw")

    if kind in ("book", "subscribe"):
        if not isinstance(raw, dict):
            return "flaky", "无规则体"
        base = str(raw.get("bookSourceUrl") or raw.get("baseUrl") or raw.get("sourceUrl") or "")
        base_ok = False
        if base.startswith(("http://", "https://")):
            bc, _, _, be = http_get(base, cfg, timeout=min(cfg["timeout"], 8), session=sess)
            base_ok = not be and bc < 500

        rule_search = raw.get("ruleSearch")
        search = (rule_search.get("url") if isinstance(rule_search, dict) else None) or raw.get("searchUrl") or ""
        search = str(search).strip()
        # Legado 的 @js: / <js> 规则需要 App 内 JS 引擎，静态探活只验证站点可达
        if search.startswith(("@js:", "<js>")) or not search:
            return ("valid", "JS/复杂规则，站点可达") if base_ok else ("flaky", "JS/复杂规则，站点不可达")

        # 兼容相对路径与 Legado 选项语法：/search.php,{'method':'POST',...}
        path = search.split(",{", 1)[0].strip()
        path = re.sub(r"\{\{[^}]+\}\}|\{[a-zA-Z0-9_]+\}|%s", "test", path)
        if path.startswith(("http://", "https://")):
            test = path
        elif base.startswith(("http://", "https://")):
            test = base.rstrip("/") + "/" + path.lstrip("/")
        else:
            return ("valid", "站点可达") if base_ok else ("flaky", "无站点地址")

        code, _, _, err = http_get(test, cfg, timeout=min(cfg["timeout"], 8), session=sess)
        if err or code == 0:
            return ("flaky", "站点可达，搜索接口探测超时") if base_ok else ("flaky", "搜索接口不可达")
        if code >= 500:
            return ("flaky", f"搜索接口 HTTP {code}")
        return "valid", "规则与搜索接口可达"

    if kind == "tvbox":
        if isinstance(raw, dict):
            sites = raw.get("sites")
            if not isinstance(sites, list) or not sites:
                return "dead", "TVBox 配置无 sites"
            urls = []
            for s in sites:
                if isinstance(s, dict):
                    api = str(s.get("api") or "")
                    if api.startswith(("http://", "https://")) and api not in urls:
                        urls.append(api)
                if len(urls) >= 3:
                    break
            hits = 0
            for api in urls:
                sep = "&" if "?" in api else "?"
                code, text, _, _ = http_get(api + sep + "ac=list", cfg,
                                            timeout=min(cfg["timeout"], 8), session=sess)
                if code < 400 and looks_like_cms(text):
                    hits += 1
            if hits:
                return "valid", f"配置完整，{hits}/{len(urls)} 个接口返回 CMS 目录"
            return "flaky", f"配置完整，{len(urls)} 个接口探测均无 CMS 目录"

        # 多仓子地址：不带 raw，探测它自身的配置结构
        sep = "&" if "?" in url else "?"
        code, text, _, err = http_get(url + sep + "ac=list", cfg, session=sess)
        if err or code == 0:
            return "dead", f"不可达：{err}"
        d = parse_json(text)
        if isinstance(d, dict) and isinstance(d.get("sites"), list) and d["sites"]:
            return "valid", "子配置有效"
        if looks_like_cms(text):
            return "valid", "CMS 接口可达"
        return "flaky", f"HTTP {code}，但未识别到配置结构"

    if kind == "iptv":
        code, _, _, err = http_get(url, cfg, timeout=min(cfg["timeout"], 8),
                                   head_first=True, session=sess)
        if err or code == 0:
            return "dead", "流地址不可达"
        if code < 400:
            return "valid", f"HTTP {code}"
        if code in (401, 403, 405, 406, 501):
            return "flaky", f"流地址返回 HTTP {code}（可能需鉴权/拒绝 HEAD）"
        return "dead", f"HTTP {code}"

    if kind == "collect":
        sep = "&" if "?" in url else "?"
        code, text, _, err = http_get(url + sep + "ac=list", cfg, session=sess)
        if err or code == 0:
            return "dead", "不可达"
        if code < 400 and looks_like_cms(text):
            return "valid", "采集接口返回 CMS 目录"
        return "flaky", f"HTTP {code}，目录结构不符"

    if kind == "music":
        code, text, _, err = http_get(url, cfg, timeout=min(cfg["timeout"], 8), session=sess)
        if err or code == 0:
            return "dead", "脚本不可达"
        head = text.lstrip()[:200].lower()
        if code >= 400 or head.startswith(("<!doctype", "<html")):
            return "dead", f"HTTP {code} 或返回 HTML 错误页"
        if any(k in text for k in ("function", "var ", "let ", "const ", "rule")):
            return "valid", "脚本可达"
        return "flaky", "内容不像 JS 脚本"

    if kind == "videosite":
        code, _, _, err = http_get(url, cfg, timeout=min(cfg["timeout"], 8), session=sess)
        if err or code == 0:
            return "dead", "站点不可达"
        if code < 400:
            return "valid", f"HTTP {code}"
        if code < 500:
            return "flaky", f"HTTP {code}"
        return "dead", f"HTTP {code}"

    return "dead", "未知类型"


def cmd_validate(args, cfg: dict, store: dict) -> None:
    sources = store["sources"]
    horizon = now_ts()
    due = []
    for s in sources:
        hours = float(cfg["recheck_hours"].get(s["type"], 360))
        age = horizon - float(s.get("checked_at") or 0)
        if getattr(args, "all", False) or s.get("status") == "new" or age >= hours * 3600:
            if not getattr(args, "flaky_only", False) or s.get("status") == "flaky":
                due.append(s)
    due = due[:args.batch]
    print(f"[validate] 待检 {len(due)} / 库存 {len(sources)} 条")
    if not due:
        return

    sess = requests.Session()
    def work(s):
        try:
            st, detail = probe(s, cfg, sess)
        except Exception as exc:
            st, detail = "flaky", f"探活异常：{str(exc)[:120]}"
        return s["id"], st, detail

    counts = {"valid": 0, "flaky": 0, "dead": 0}
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=cfg["workers"]) as pool:
        futures = [pool.submit(work, s) for s in due]
        for fut in concurrent.futures.as_completed(futures):
            sid, st, detail = fut.result()
            counts[st] += 1
            done += 1
            if done % 10 == 0 or done == len(due):
                print(f"[validate] 进度 {done}/{len(due)}"
                      f"（绿 {counts['valid']} 黄 {counts['flaky']} 红 {counts['dead']}）", flush=True)
            for s in sources:
                if s["id"] == sid:
                    s["status"] = st
                    s["detail"] = detail
                    s["checked_at"] = now_ts()
                    if st == "dead":
                        s["fails"] = int(s.get("fails", 0)) + 1
                    else:
                        s["fails"] = 0
                    break

    # 连续 dead 达到阈值 → 进墓碑，不再入库
    dead = store.setdefault("dead", {})
    removed = 0
    kept = []
    for s in sources:
        if s.get("status") == "dead" and int(s.get("fails", 0)) >= cfg["fail_limit"]:
            dead[s["id"]] = {"type": s["type"], "name": s["name"], "url": s.get("url", ""),
                             "reason": s.get("detail", ""), "at": iso()}
            removed += 1
        else:
            kept.append(s)
    store["sources"] = kept
    store["last_validate_day"] = dt.date.today().isoformat()
    save_store(store)
    print(f"[validate] 绿 {counts['valid']} / 黄 {counts['flaky']} / 红 {counts['dead']}，"
          f"墓碑移除 {removed} 条，剩余 {len(kept)} 条")


# ------------------------------ 命令：export ------------------------------
def good(store: dict, status: str = "valid") -> list[dict]:
    return [s for s in store["sources"] if s.get("status") == status]


def merge_tvbox(records: list[dict]) -> dict:
    merged = {"sites": [], "lives": [], "parses": []}
    seen_sites = set()
    for r in records:
        raw = r.get("raw")
        if not isinstance(raw, dict):
            continue
        for k in merged:
            for item in raw.get(k, []) or []:
                if not isinstance(item, dict):
                    continue
                sig = json.dumps({kk: item.get(kk) for kk in ("name", "api", "url", "type")},
                                 ensure_ascii=False, sort_keys=True)
                if sig not in seen_sites:
                    seen_sites.add(sig)
                    merged[k].append(item)
    return merged


def render_index(store: dict) -> str:
    counts = {}
    for s in store["sources"]:
        counts[s["type"]] = counts.get(s["type"], 0) + 1
    tabs = [(" Legado书源", "book", "valid.json"), ("TVBox点播", "tvbox", "valid_tvbox.json"),
            ("IPTV直播", "iptv", "valid_iptv.m3u"), ("音乐脚本", "music", "valid_music.json"),
            ("苹果CMS采集", "collect", "valid_collect.json"),
            ("影视站点", "videosite", "valid_videosite.json"),
            ("订阅源", "subscribe", "valid_subscribe.json"), ("状态", "status", "status.json")]
    nav = "\n".join(f'<button data-t="{k}" class="tab">{label} <small>{counts.get(k, 0) if k != "status" else ""}</small></button>'
                    for label, k, _ in tabs)
    rows = "\n".join(
        f'<tr><td>{label}</td><td><code data-url="{fn}">{fn}</code></td>'
        f'<td><button onclick="copy(this)" data-url="{fn}">复制链接</button> '
        f'<a href="{fn}" download>下载</a></td></tr>'
        for label, k, fn in tabs)
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>我的源清单</title><style>
body{{font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#222}}
h1{{font-size:1.4rem}} .tabs{{display:flex;flex-wrap:wrap;gap:.5rem;margin:1rem 0}}
.tab{{padding:.4rem .8rem;border:1px solid #ccd;border-radius:6px;background:#f7f9fc;cursor:pointer}}
.tab.on{{background:#2f5496;color:#fff;border-color:#2f5496}}
table{{border-collapse:collapse;width:100%}} td,th{{border:1px solid #ddd;padding:.5rem .7rem;text-align:left}}
code{{word-break:break-all}} button{{cursor:pointer}} small{{opacity:.7}} .hint{{color:#666;font-size:.85rem}}
</style></head><body>
<h1>我的源清单</h1>
<p class="hint">更新时间：{iso()} · 绿色 valid 条目 {len(good(store))}，黄色 flaky 条目 {len(good(store, "flaky"))}，墓碑 {len(store.get("dead", {}))} · 仅供个人合法使用</p>
<div class="tabs">{nav}</div>
<table><thead><tr><th>类型</th><th>路径（相对本页）</th><th>操作</th></tr></thead><tbody>{rows}</tbody></table>
<p class="hint">订阅地址 = 本页地址去掉 index.html 后拼接上表路径；例如 <code>.../valid_tvbox.json</code>。<br>
Legado 书源 <code>valid.json</code> 供「阅读」App 使用；Koreplay / TVBox 填 <code>valid_tvbox.json</code>。</p>
<script>
const base = location.href.replace(/index\\.html.*$/, '');
document.querySelectorAll('[data-url]').forEach(e => {{
  if (e.tagName === 'CODE') e.textContent = base + e.dataset.url;
}});
function copy(btn){{
  navigator.clipboard.writeText(base + btn.dataset.url).then(() => {{
    const old = btn.textContent; btn.textContent = '已复制';
    setTimeout(() => btn.textContent = old, 1200);
  }});
}}
document.querySelectorAll('.tab').forEach(t => t.onclick = () => {{
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('on'));
  t.classList.add('on');
}});
</script></body></html>"""


def cmd_export(args, cfg: dict, store: dict) -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    v = good(store)
    tvbox = [s for s in v if s["type"] == "tvbox"]
    single = merge_tvbox([s for s in tvbox if s.get("raw")])
    multi = [{"name": s["name"], "url": s["url"]} for s in tvbox if s.get("url") and not s.get("raw")]

    def dump(name, obj):
        write_json(DOCS_DIR / name, obj)
        print(f"[export] {name}")

    dump("valid.json", [s["raw"] for s in v if s["type"] == "book" and isinstance(s.get("raw"), dict)])
    dump("valid_subscribe.json", [s["raw"] for s in v if s["type"] == "subscribe" and isinstance(s.get("raw"), dict)])
    dump("valid_tvbox.json", single)
    dump("peek_tvbox.json", single)  # 单仓清洗版，供只认单仓的壳使用
    dump("valid_tvbox_multi.json", {"storeHouse": multi})
    dump("valid_collect.json", [{"name": s["name"], "url": s["url"]} for s in v if s["type"] == "collect"])
    dump("valid_videosite.json", [{"name": s["name"], "url": s["url"]} for s in v if s["type"] == "videosite"])
    music = sorted({s["url"] for s in v if s["type"] == "music" and s.get("url")})
    dump("valid_music.json", music)
    dump("peek_music.json", music)   # 这是脚本地址清单，不是单个脚本
    dump("flaky.json", [{"type": s["type"], "name": s["name"], "url": s.get("url", ""),
                         "detail": s.get("detail", "")} for s in good(store, "flaky")])
    dump("status.json", {
        "updated_at": iso(),
        "counts": {t: sum(1 for s in v if s["type"] == t) for t in TYPES},
        "flaky": sum(1 for s in store["sources"] if s.get("status") == "flaky"),
        "dead_tombstones": len(store.get("dead", {})),
        "upstreams": store.get("upstreams", {}),
    })

    iptv = [s for s in v if s["type"] == "iptv" and s.get("url")]
    m3u = ["#EXTM3U"]
    txt = []
    for s in iptv:
        m3u += [f'#EXTINF:-1,{s["name"]}', s["url"]]
        txt.append(f'{s["name"]},{s["url"]}')
    write_text(DOCS_DIR / "valid_iptv.m3u", "\n".join(m3u) + "\n")
    write_text(DOCS_DIR / "peek_iptv.txt", "\n".join(txt) + "\n")
    print(f"[export] valid_iptv.m3u / peek_iptv.txt ({len(iptv)} 条)")

    lines = [f"# 源清单状态（{iso()}）", "",
             "| 类型 | valid | flaky |", "|---|---:|---:|"]
    for t in TYPES:
        lines.append(f"| {CN[t]} | {sum(1 for s in v if s['type'] == t)} | "
                     f"{sum(1 for s in store['sources'] if s['type'] == t and s.get('status') == 'flaky')} |")
    lines += ["", f"墓碑（连续失败已移除）：{len(store.get('dead', {}))} 条", "",
              "## 上游状态", "", "| 上游 | 状态 | 最近拉取 | 解析条数 | 备注 |", "|---|---|---|---:|---|"]
    for nm, info in store.get("upstreams", {}).items():
        lines.append(f"| {nm} | {info.get('status', '-')} | {info.get('last_fetch', '-')} | "
                     f"{info.get('count', 0)} | {info.get('error', '')} |")
    write_text(DOCS_DIR / "status.md", "\n".join(lines) + "\n")
    write_text(DOCS_DIR / "index.html", render_index(store))
    print("[export] status.md / index.html 完成")


# ------------------------------ 命令：status ------------------------------
def cmd_status(args, cfg: dict, store: dict) -> None:
    print(f"[status] 库存 {len(store['sources'])} 条，墓碑 {len(store.get('dead', {}))} 条，"
          f"上次拉取 {store.get('last_fetch') and iso(store['last_fetch'])}，"
          f"上次校验 {store.get('last_validate_day') or '-'}")
    for t in TYPES:
        v = sum(1 for s in store["sources"] if s["type"] == t and s.get("status") == "valid")
        f = sum(1 for s in store["sources"] if s["type"] == t and s.get("status") == "flaky")
        n = sum(1 for s in store["sources"] if s["type"] == t and s.get("status") == "new")
        if v or f or n:
            print(f"  {CN[t]:10s} valid={v:5d}  flaky={f:5d}  new={n:5d}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="My Media Lists：源清单聚合 / 探活 / 导出")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="拉取上游清单")
    f.add_argument("--force", action="store_true", help="忽略拉取间隔")
    f.add_argument("--skip-known", action="store_true", default=True, help="只收新增")
    v = sub.add_parser("validate", help="探活分级（绿/黄/红）")
    v.add_argument("--all", action="store_true", help="全量复核，无视有效期")
    v.add_argument("--flaky", dest="flaky_only", action="store_true", help="只复检黄标")
    v.add_argument("--batch", type=int, default=0, help="本轮上限")
    sub.add_parser("ingest", help="导入 data/user_submit/*.json")
    sub.add_parser("export", help="导出 docs/*")
    sub.add_parser("status", help="查看库存状态")
    a = sub.add_parser("all", help="依次执行 fetch -> validate -> export")
    a.add_argument("--force", action="store_true", help="忽略拉取间隔")
    a.add_argument("--skip-known", action="store_true", default=True, help="只收新增")
    a.add_argument("--all", action="store_true", help="全量复核，无视有效期")
    a.add_argument("--batch", type=int, default=0)
    return p


def main() -> int:
    args = build_parser().parse_args()
    cfg = load_config()
    store = load_store()
    if hasattr(args, "batch") and int(args.batch or 0) == 0:
        args.batch = int(cfg["validate_batch"])
    if args.cmd == "fetch":
        cmd_fetch(args, cfg, store)
    elif args.cmd == "validate":
        cmd_validate(args, cfg, store)
    elif args.cmd == "ingest":
        cmd_ingest(args, cfg, store)
    elif args.cmd == "export":
        cmd_export(args, cfg, store)
    elif args.cmd == "status":
        cmd_status(args, cfg, store)
    elif args.cmd == "all":
        cmd_fetch(args, cfg, store)
        cmd_validate(args, cfg, store)
        cmd_export(args, cfg, store)
    return 0


if __name__ == "__main__":
    sys.exit(main())
