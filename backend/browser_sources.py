"""Read real inspiration/ranking data from already-open pages through local Chrome CDP.

Strategy (in order):
  1. CDP Network interception -- reload the page and read the actual ranking
     XHR/Fetch JSON bodies (Network.getResponseBody). This is the stable path.
  2. Site-adapted DOM extraction -- when no fresh API response is captured,
     read the rendered cards with platform-specific selectors.

No cookies are ever read or returned; only the page's own network responses and DOM.
"""
from __future__ import annotations

import json
import re
import time
from urllib.parse import urlsplit

from . import browser_cdp

# 真实榜单入口注册表：官方/第三方榜单页统一走「真实入口 + 持久化登录态 CDP」。
# networkHints 用于在 Network.responseReceived 中识别榜单接口。
PROVIDERS = {
    "giant": {
        "name": "巨量创意（视频灵感榜）",
        "url": "https://cc.oceanengine.com/inspiration/creative-radar/video",
        "hosts": ("cc.oceanengine.com", "oceanengine.com"),
        "networkHints": ("creative", "material", "inspiration", "video", "aweme", "rank", "list"),
        "platform": "douyin",
    },
    "kaogujia": {
        "name": "考古加创意版（带货爆款榜）",
        "url": "https://www.kaogujia.com/",
        "hosts": ("www.kaogujia.com", "kaogujia.com"),
        "networkHints": ("material", "video", "product", "rank", "list", "goods", "aweme"),
        "platform": "douyin",
    },
    "tiktok": {
        "name": "TikTok Creative Center",
        "url": "https://ads.tiktok.com/business/creativecenter/inspiration/topads/pc/en",
        "hosts": ("ads.tiktok.com", "tiktok.com"),
        "networkHints": ("topads", "inspiration", "creative", "ads", "video", "item", "list"),
        "platform": "tiktok",
    },
    "xiaohongshu": {
        "name": "小红书聚光 / 蒲公英",
        "url": "https://ad.xiaohongshu.com/",
        "hosts": ("ad.xiaohongshu.com", "pgy.xiaohongshu.com", "xiaohongshu.com"),
        "networkHints": ("note", "material", "creative", "video", "list", "item"),
        "platform": "xiaohongshu",
    },
    "kuaishou": {
        "name": "快手磁力金牛",
        "url": "https://niu.e.kuaishou.com/",
        "hosts": ("niu.e.kuaishou.com", "kuaishou.com"),
        "networkHints": ("material", "video", "creative", "photo", "list", "item"),
        "platform": "kuaishou",
    },
    "channels": {
        "name": "微信视频号（电商罗盘）",
        "url": "https://channels.weixin.qq.com/shop",
        "hosts": ("channels.weixin.qq.com", "weixin.qq.com"),
        "networkHints": ("material", "video", "product", "finder", "list", "item"),
        "platform": "channels",
    },
}

_PAGE_STATE = r"""(() => {
  const text = (document.body?.innerText || '').slice(0, 12000);
  const url = location.href;
  const hasPassword = !!document.querySelector('input[type=password]');
  const loginPath = /\/login|\/signin|\/passport|\/welcome|\/auth\b/i.test(new URL(url, location.href).pathname);
  const loginWords = /登录|扫码登录|验证码登录|Sign in|Log in|登录后查看/.test(text.slice(0, 3000));
  const loginForm = hasPassword || loginPath || (loginWords && !!document.querySelector('input')) || /扫码登录|请登录|立即登录/.test(text.slice(0, 3000));
  const accountMarker = !!document.querySelector('[class*=avatar i], [class*=user-name i], [class*=account i], [class*=profile i]') || /退出登录|个人中心|账号管理|Log out/.test(text);
  // 榜单页 = 平台主域下的非登录页；URL 路径形式各平台不同（creative-radar / home / shop / topads / pad 等）
  const onRanking = !loginPath && /creative-radar|topads|inspiration|creative|material|rank|榜单|灵感|home|shop|\/pad\b|dashboard|workbench/i.test(url);
  return {title: document.title || '', url, loginRequired: loginForm, accountMarker, onRanking,
    state: loginForm ? 'login_required' : (accountMarker ? 'logged_in' : 'unknown')};
})()"""

# 按平台定制的 DOM 兜底选择器：直接找带视频/封面的卡片，向上定位含标题的容器，
# 不再用嵌套匹配 continue 跳过（那正是抓回 0 条的根因）。
def _dom_script(provider: str) -> str:
    selectors = {
        "giant": "[class*=material i],[class*=video-card i],[class*=creative-card i],[class*=aweme i]",
        "kaogujia": "[class*=material i],[class*=goods-card i],[class*=video-card i],[class*=item-card i]",
        "tiktok": "[class*=item i],[class*=video-card i],[class*=creative i]",
        "xiaohongshu": "[class*=note i],[class*=material i],[class*=video-card i]",
        "kuaishou": "[class*=photo i],[class*=material i],[class*=video-card i]",
        "channels": "[class*=product i],[class*=finder i],[class*=video-card i]",
    }
    sel = selectors.get(provider, "[class*=material i],[class*=video i],[class*=creative i],[class*=item i],[class*=card i]")
    return r"""(() => {
  const visible = el => { const r = el.getBoundingClientRect(); return r.width > 40 && r.height > 40; };
  const clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 500);
  const SEL = %s;
  const media = Array.from(document.querySelectorAll('video, img')).filter(visible);
  const used = new Set();
  const rows = [];
  const titleOf = card => clean(
    card.querySelector('[title]')?.getAttribute('title') ||
    card.querySelector('h1,h2,h3,h4,[class*=title i],[class*=desc i]')?.textContent || card.innerText);
  for (const m of media) {
    let card = m;
    for (let i = 0; i < 5 && card.parentElement; i++) {
      const p = card.parentElement;
      if (p.matches && p.matches(SEL)) { card = p; break; }
      card = p;
    }
    if (used.has(card)) continue;
    used.add(card);
    if (!card.matches && !card.querySelector) continue;
    const video = card.querySelector ? card.querySelector('video') : null;
    const img = card.querySelector ? card.querySelector('img') : (m.tagName === 'IMG' ? m : null);
    const title = titleOf(card);
    if (!title || title.length < 2) continue;
    // 排除平台宣传/导航 banner（非榜单素材）
    if (/快速建店|免费试用|官网|立即体验|了解更多|扫码下载|下载APP|登录注册|首页导航/.test(title)) continue;
    const poster = video?.poster || img?.currentSrc || img?.src || (m.tagName === 'IMG' ? (m.currentSrc || m.src) : '');
    const source = video?.currentSrc || video?.src || '';
    if (!poster && !source) continue;
    // 排除站点静态资源图（平台 UI 宣传图，非素材封面）
    if (!source && /\/public\/|\/static\/|\/assets\/|\/logo/i.test(poster)) continue;
    rows.push({title, videoUrl: source, previewUrl: source || poster, coverUrl: poster, thumbUrl: poster,
      text: clean(card.innerText), duration: Number(video?.duration || 0) || null});
    if (rows.length >= 100) break;
  }
  return {title: document.title || '', url: location.href, rows};
})()""" % json.dumps(sel)


def parse_keywords(value) -> list[str]:
    """解析三级品类词：逗号/空格/斜杠/顿号分隔，返回去重的词列表。"""
    text = str(value or "").strip()
    if not text:
        return []
    parts = re.split(r"[,，、\s/|]+", text)
    return [p for p in (x.strip() for x in parts) if p][:20]


# 在平台页搜索框输入三级品类词并回车，触发真实榜单按词检索
_KEYWORD_SEARCH = r"""(kw) => {
  const inputs = Array.from(document.querySelectorAll('input[type=text],input[type=search],input:not([type])'))
    .filter(el => { const r = el.getBoundingClientRect(); return r.width > 80 && r.height > 16 && !el.disabled; });
  const ph = el => (el.getAttribute('placeholder') || el.getAttribute('aria-label') || '').toLowerCase();
  const scored = inputs.map(el => ({ el, s: /搜索|search|关键词|查找|商品|品类|素材/.test(ph(el)) ? 2 : 1 }))
    .sort((a, b) => b.s - a.s);
  const target = scored[0]?.el;
  if (!target) return { ok: false, reason: '页面未找到可见搜索框' };
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  setter?.call(target, kw);
  target.dispatchEvent(new Event('input', { bubbles: true }));
  target.dispatchEvent(new Event('change', { bubbles: true }));
  target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
  return { ok: true, placeholder: target.getAttribute('placeholder') || '' };
}"""


def _provider_for(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    for key, info in PROVIDERS.items():
        for h in info["hosts"]:
            if host == h or host.endswith("." + h):
                return key
    return ""


def ensure() -> dict:
    """One-click launch the dedicated debugging browser (persistent login)."""
    return browser_cdp.ensure_browser()


def login_all() -> dict:
    """打开全部平台登录页，用户扫码登录一次后，Cookie 长期保存在持久化 profile。"""
    browser_cdp.ensure_browser()
    opened = []
    for key, info in PROVIDERS.items():
        try:
            browser_cdp.open_tab(info["url"])
            opened.append({"id": key, "name": info["name"], "url": info["url"]})
        except Exception as exc:
            opened.append({"id": key, "name": info["name"], "error": str(exc)[:160]})
    return {
        "ok": True,
        "opened": opened,
        "profile": str(browser_cdp._PROFILE_DIR),
        "message": "已打开全部平台登录页，请在浏览器窗口逐个扫码登录。登录态保存在本机独立配置目录，长期保留，之后无需重复登录。",
    }


def login_overview() -> dict:
    """各平台登录态：Cookie 已记住 + 当前页面状态，用于『登录一次长期保留』展示。

    即使调试浏览器未运行，也基于持久化 Cookie 域名返回全部平台 remembered 状态。
    """
    hosts = browser_cdp.cookie_hosts()
    # 当前页面状态（浏览器关闭时全部为 closed）
    page_state: dict[str, dict] = {}
    if browser_cdp.port_open():
        try:
            st = status()
            for p in st.get("providers", []):
                page_state[p["id"]] = p
            overall = st.get("overall")
        except Exception:
            overall = "browser_off"
    else:
        overall = "browser_off"
    providers = []
    for key, info in PROVIDERS.items():
        platform_hosts = info.get("hosts", ())
        has_cookie = any(h in hosts or any(ch.endswith("." + h) for ch in hosts) for h in platform_hosts)
        p = page_state.get(key, {})
        state = p.get("state", "closed")
        logged_in = state == "logged_in" or (has_cookie and state not in ("login_required", "closed"))
        providers.append({
            "id": key, "name": info["name"], "url": info.get("url"),
            "platform": info.get("platform"), "state": state,
            "remembered": has_cookie, "loggedIn": logged_in,
            "open": p.get("open", False), "onRanking": p.get("onRanking", False),
        })
    all_remembered = bool(providers) and all(x["remembered"] for x in providers)
    return {
        "ok": True,
        "profile": str(browser_cdp._PROFILE_DIR),
        "cookieUpdatedAt": browser_cdp.cookie_updated_at(),
        "allRemembered": all_remembered,
        "persistent": True,
        "providers": providers,
        "overall": overall,
        "message": "登录态保存在本机独立浏览器配置目录（Cookie 已落盘）。扫码登录一次后长期保留，重启服务与浏览器都无需重复登录。",
    }


def status() -> dict:
    base = browser_cdp.browser_status()
    if not base["available"]:
        return dict(base, providers=[], overall="browser_off",
                    message=base["message"] + "。点『启动抓取浏览器』后扫码登录一次即可长期使用。")
    try:
        targets = browser_cdp.list_targets()
    except Exception as exc:
        return dict(base, ok=True, available=False, providers=[], overall="browser_off", message=str(exc)[:240])
    providers = []
    for key, info in PROVIDERS.items():
        matches = [x for x in targets if _provider_for(str(x.get("url") or "")) == key]
        pages = []
        for target in matches[:8]:
            page = {"title": str(target.get("title") or "")[:160], "url": str(target.get("url") or "")[:500], "state": "unknown"}
            try:
                page.update(browser_cdp.evaluate(target, _PAGE_STATE, timeout=3) or {})
            except Exception as exc:
                page["error"] = str(exc)[:160]
            pages.append(page)
        state = pages[0].get("state") if pages else "closed"
        providers.append({"id": key, "name": info["name"], "url": info["url"], "platform": info["platform"],
                          "open": bool(matches), "pages": pages, "state": state,
                          "onRanking": bool(pages and pages[0].get("onRanking"))})
    opened = [p for p in providers if p["open"]]
    if not opened:
        overall = "page_closed"
    elif any(p["state"] == "login_required" for p in opened):
        overall = "login_required"
    elif any(p["state"] == "logged_in" and p["onRanking"] for p in opened):
        overall = "ready"
    else:
        overall = "unknown"
    return dict(base, ok=True, providers=providers, overall=overall,
                message="读取本机浏览器页面状态；不读取或返回 Cookie。")


def open_provider(provider: str) -> dict:
    key = str(provider or "")
    info = PROVIDERS.get(key)
    if not info:
        raise ValueError("未知平台")
    target = browser_cdp.open_tab(info["url"])
    return {"ok": True, "provider": key, "name": info["name"], "target": {"title": target.get("title"), "url": target.get("url")}}


# ---------- 真实榜单 JSON 响应解析 ----------
_TITLE_KEYS = ("title", "name", "desc", "description", "text", "topic", "aweme_desc", "item_title", "card_title", "caption", "titleText")
_COVER_KEYS = ("coverUrl", "cover", "cover_url", "imageUrl", "image_url", "pic_url", "thumbnail", "thumbUrl", "thumb_url", "poster", "cover_image", "img", "coverImage")
_VIDEO_KEYS = ("videoUrl", "video_url", "playUrl", "play_url", "downloadUrl", "download_url", "src", "aweme_url", "video")
_HEAT_KEYS = ("heat", "hot", "hotValue", "hot_value", "playCount", "play_count", "likeCount", "digg_count", "qcCost", "cost", "value", "score")
_DURATION_KEYS = ("duration", "videoLength", "length", "video_duration", "videoDuration")


def _first(d: dict, keys) -> str:
    for k in keys:
        v = d.get(k)
        if isinstance(v, (str, int, float)) and str(v).strip():
            return str(v).strip()
    return ""


def _video_url(v) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        for k in ("url_list", "urlList", "urls", "play_addr", "playAddr", "src", "url"):
            got = v.get(k)
            if isinstance(got, list) and got:
                return _video_url(got[0])
            if got:
                return _video_url(got)
    if isinstance(v, list) and v:
        return _video_url(v[0])
    return ""


def _normalize(raw: dict, provider: str, source_url: str) -> dict | None:
    if not isinstance(raw, dict):
        return None
    title = _first(raw, _TITLE_KEYS)
    if not title:
        return None
    cover = _first(raw, _COVER_KEYS)
    video = _video_url(raw.get("videoUrl") or raw.get("video_url") or raw.get("playUrl") or raw.get("video") or raw.get("play_addr") or "")
    for key in _VIDEO_KEYS:
        if video:
            break
        video = _video_url(raw.get(key) or "")
    heat = _first(raw, _HEAT_KEYS)
    duration = _first(raw, _DURATION_KEYS)
    if not cover and not video:
        return None
    row = {
        "title": title[:500],
        "coverUrl": cover,
        "thumbUrl": cover,
        "videoUrl": video,
        "previewUrl": video or cover,
        "text": _first(raw, ("text", "desc", "description"))[:500],
        "heat": heat,
        "duration": duration,
        "sourceKey": _first(raw, ("sourceKey", "assetId", "sourceId", "materialId", "id", "aweme_id", "item_id")),
        "platform": PROVIDERS.get(provider, {}).get("platform", "douyin"),
        "sourceUrl": source_url,
    }
    return row


def _flatten_rows(data, provider: str, source_url: str, depth: int = 0) -> list[dict]:
    """Recursively find arrays of video-like objects in an API response."""
    rows: list[dict] = []
    if depth > 8 or len(rows) >= 100:
        return rows
    if isinstance(data, list):
        for item in data[:200]:
            if isinstance(item, dict):
                row = _normalize(item, provider, source_url)
                if row:
                    rows.append(row)
            elif isinstance(item, (list, dict)):
                rows.extend(_flatten_rows(item, provider, source_url, depth + 1))
            if len(rows) >= 100:
                break
    elif isinstance(data, dict):
        for value in data.values():
            if isinstance(value, (list, dict)):
                rows.extend(_flatten_rows(value, provider, source_url, depth + 1))
            if len(rows) >= 100:
                break
    return rows


def _network_matcher(provider: str):
    hints = tuple(PROVIDERS[provider]["networkHints"])
    hosts = PROVIDERS[provider]["hosts"]

    def matcher(event: dict):
        url = str(event.get("response", {}).get("url") or "")
        rtype = str(event.get("type") or "")
        if rtype not in ("XHR", "Fetch"):
            return None
        host = (urlsplit(url).hostname or "").lower()
        in_host = any(h in host for h in hosts)
        if not in_host:
            return None
        low = url.lower()
        if not any(h in low for h in hints):
            return None
        return str(event.get("requestId") or "") or None

    return matcher


def capture(provider: str, filters: dict | None = None) -> dict:
    """Capture real ranking rows: CDP network interception first, DOM fallback second."""
    key = str(provider or "")
    info = PROVIDERS.get(key)
    if not info:
        raise ValueError("未知平台")
    filters = filters or {}
    if not browser_cdp.port_open():
        raise ValueError("调试浏览器未启动，请先点『① 启动抓取浏览器』并扫码登录一次")
    targets = [x for x in browser_cdp.list_targets() if _provider_for(str(x.get("url") or "")) == key]
    if not targets:
        raise ValueError("未在调试浏览器中打开%s榜单页，请先『打开榜单』并登录" % info["name"])
    target = targets[0]
    state = browser_cdp.evaluate(target, _PAGE_STATE, timeout=4) or {}
    if state.get("state") == "login_required":
        raise ValueError("当前页面需要登录，请在打开的浏览器页完成登录后重试")
    page_url = str(state.get("url") or target.get("url") or "")
    keywords = parse_keywords(filters.get("keyword"))
    keyword_search = {"ok": False, "keywords": keywords}
    if keywords:
        # 三级品类词：在平台页搜索框输入首个词并回车，让平台按词检索榜单
        try:
            kw = keywords[0]
            expr = "(" + _KEYWORD_SEARCH + ")(" + json.dumps(kw, ensure_ascii=False) + ")"
            keyword_search = browser_cdp.evaluate(target, expr, timeout=10) or {}
            keyword_search["keywords"] = keywords
            time.sleep(2.0)  # 等待按词检索触发新请求并渲染
        except Exception as exc:
            keyword_search = {"ok": False, "reason": str(exc)[:160], "keywords": keywords}

    # ---------- 路径一：CDP 网络响应拦截（真实榜单接口 JSON） ----------
    rows: list[dict] = []
    method = "network"
    try:
        bodies = browser_cdp.capture_network_responses(
            target,
            _network_matcher(key),
            trigger="reload",
            wait_seconds=12.0,
        )
        for body in bodies:
            rows.extend(_flatten_rows(body, key, page_url))
            if len(rows) >= 100:
                break
    except Exception:
        bodies = []
    rows = _dedupe(rows)

    # ---------- 路径二：站点适配 DOM 兜底 ----------
    if not rows:
        method = "dom"
        try:
            result = browser_cdp.evaluate(target, _dom_script(key), timeout=15) or {}
            for item in result.get("rows") or []:
                item = dict(item)
                item["platform"] = info["platform"]
                item["sourceUrl"] = page_url
                rows.append(item)
        except Exception:
            pass
        rows = _dedupe(rows)

    if not rows:
        reason = "未捕获到榜单数据：请确认已登录、停留在榜单页，且页面触发了列表请求（必要时滚动加载）。"
        return {"ok": True, "provider": key, "providerName": info["name"], "url": page_url,
                "rows": [], "count": 0, "method": method, "reason": reason}

    rows = _apply_filters(rows, filters)
    return {"ok": True, "provider": key, "providerName": info["name"], "url": page_url,
            "rows": rows[:100], "count": len(rows), "method": method,
            "keywordSearch": keyword_search}


def _dedupe(rows: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for row in rows:
        key = row.get("videoUrl") or row.get("coverUrl") or row.get("title")
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _apply_filters(rows: list[dict], filters: dict) -> list[dict]:
    keywords = parse_keywords(filters.get("keyword"))
    if keywords:
        # 三级品类词：任一命中即保留（OR），匹配标题/文案/来源/封面
        def matched(row):
            blob = json.dumps(row, ensure_ascii=False).lower()
            return any(kw.lower() in blob for kw in keywords)
        rows = [r for r in rows if matched(r)]
    try:
        limit = max(1, min(500, int(filters.get("limit") or 100)))
    except (TypeError, ValueError):
        limit = 100
    return rows[:limit]
