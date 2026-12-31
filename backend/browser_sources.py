"""Read real inspiration/ranking data from already-open pages through local Chrome CDP.

Strategy (in order):
  1. CDP Network interception -- reload the page and read the actual ranking
     XHR/Fetch JSON bodies (Network.getResponseBody). This is the stable path.
  2. Site-adapted DOM extraction -- when no fresh API response is captured,
     read the rendered cards with platform-specific selectors.

No cookies are ever read or returned; only the page's own network responses and DOM.
"""
from __future__ import annotations

import datetime
import json
import re
import time
from urllib.parse import unquote, urlsplit

from . import browser_cdp

# 统一保留 4 个核心抖音素材板块：抖音、千川创意素材、考古加创意、蝉妈妈创意。
PROVIDERS = {
    "douyin": {
        "name": "抖音（品类词视频抓取）",
        "url": "https://www.douyin.com/",
        "hosts": ("www.douyin.com", "douyin.com"),
        "networkHints": ("aweme", "search", "general", "feed", "video", "tab", "item"),
        "platform": "douyin",
        "tier": "free",
    },
    "qianchuan": {
        "name": "千川创意素材",
        "url": "https://qianchuan.jinritemai.com/",
        "hosts": ("qianchuan.jinritemai.com",),
        "networkHints": ("creative", "material", "video", "rank", "board", "marketing", "list"),
        "platform": "douyin",
        "tier": "free",
    },
    "kaogujia": {
        "name": "考古加创意",
        "url": "https://www.kaogujia.com/",
        "hosts": ("www.kaogujia.com", "kaogujia.com"),
        "networkHints": ("material", "video", "product", "rank", "list", "goods", "aweme"),
        "platform": "douyin",
        "tier": "paid",
    },
    "chanmama": {
        "name": "蝉妈妈创意",
        "url": "https://www.chanmama.com/",
        "hosts": ("www.chanmama.com", "chanmama.com"),
        "networkHints": ("aweme", "video", "material", "rank", "hot", "product", "list"),
        "platform": "douyin",
        "tier": "paid",
    },
    "custom": {
        "name": "自定义单网址",
        "url": "",
        "hosts": (),
        "networkHints": (),
        "platform": "douyin",
        "tier": "free",
    },
}
PAUSED_PROVIDERS = {"giant", "compass", "douhot", "trendinsight", "tiktok", "xiaohongshu", "kuaishou", "channels"}

_PAGE_STATE = r"""(() => {
  const text = (document.body?.innerText || '').slice(0, 12000);
  const url = location.href;
  const hasPassword = !!document.querySelector('input[type=password]');
  const loginPath = /\/login|\/signin|\/passport|\/welcome|\/auth\b/i.test(new URL(url, location.href).pathname);
  const accountMarker = !!document.querySelector('[class*=avatar i], [class*=user-name i], [class*=account i], [class*=profile i]') || /退出登录|个人中心|账号管理|Log out/.test(text);
  const loginWords = /登录|扫码登录|验证码登录|Sign in|Log in|登录后查看/.test(text.slice(0, 3000));
  const loginForm = hasPassword || loginPath || (!accountMarker && ((loginWords && !!document.querySelector('input')) || /扫码登录|请登录|立即登录/.test(text.slice(0, 3000))));
  // 榜单页 = 平台主域下的非登录页
  const onRanking = !loginPath && (/search|creative|material|rank|榜单|灵感|home|shop|\/pad\b|dashboard|workbench|discover/i.test(url) || /营销创意榜|热门素材/.test(text.slice(0, 3000)));
  return {title: document.title || '', url, loginRequired: loginForm, accountMarker, onRanking,
    state: loginForm ? 'login_required' : (accountMarker ? 'logged_in' : 'unknown')};
})()"""

# 按平台定制的 DOM 兜底选择器：直接找带视频/封面的卡片，向上定位含标题的容器，
# 绝不爬升到整个列表容器把几十条素材合并成 1 条。
def _dom_script(provider: str) -> str:
    selectors = {
        "douyin": "[class*=aweme i],[class*=video-card i],[class*=search-result i],li,article",
        "qianchuan": "[class*=material i],[class*=creative-card i],[class*=video-card i]",
        "kaogujia": "[class*=material i],[class*=goods-card i],[class*=video-card i],[class*=item-card i]",
        "chanmama": "[class*=material i],[class*=aweme i],[class*=video-card i],[class*=item-card i]",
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
    let card = null;
    let cur = m;
    for (let i = 0; i < 6 && cur.parentElement; i++) {
      const p = cur.parentElement;
      if (p.querySelectorAll && p.querySelectorAll('video, img').length > 4) break;
      if (p.matches && p.matches(SEL)) { card = p; break; }
      cur = p;
    }
    if (!card) {
      cur = m;
      for (let i = 0; i < 4 && cur.parentElement; i++) {
        const p = cur.parentElement;
        if (p.querySelectorAll && p.querySelectorAll('video, img').length > 3) break;
        cur = p;
        if (cur.matches && cur.matches('article,li,[role=listitem],a')) break;
      }
      card = cur;
    }
    if (!card || used.has(card)) continue;
    used.add(card);
    if (!card.matches && !card.querySelector) continue;
    const video = card.querySelector ? card.querySelector('video') : (m.tagName === 'VIDEO' ? m : null);
    const img = card.querySelector ? card.querySelector('img') : (m.tagName === 'IMG' ? m : null);
    const title = titleOf(card);
    if (!title || title.length < 2) continue;
    // 排除平台宣传/导航/页脚噪音（非榜单素材）
    if (card.closest && card.closest('header,footer,nav,[class*=banner i],[class*=carousel i],[class*=swiper i],[class*=footer i],[class*=header i]')) continue;
    if (/快速建店|免费试用|官网|立即体验|了解更多|扫码下载|下载APP|登录注册|首页导航|重磅上线即创平台|Seedance|商务合作|产品建议|联系客服|关于我们|用户协议|隐私政策|帮助中心|意见反馈|版权所有|ICP备|营业执照/.test(title)) continue;
    const poster = video?.poster || img?.currentSrc || img?.src || (m.tagName === 'IMG' ? (m.currentSrc || m.src) : '');
    const source = video?.currentSrc || video?.src || video?.querySelector?.('source')?.src || '';
    if (!poster && !source) continue;
    // 排除站点静态资源图（平台 UI 宣传图，非素材封面）
    if (!source && /\/public\/|\/static\/|\/assets\/|\/logo/i.test(poster)) continue;
    rows.push({title, videoUrl: source, previewUrl: source || poster, coverUrl: poster, thumbUrl: poster,
      text: clean(card.innerText), duration: Number(video?.duration || 0) || null});
    if (rows.length >= 100) break;
  }
  return {title: document.title || '', url: location.href, rows};
})()""" % json.dumps(sel)


def _validate_single_url(value) -> str:
    url = str(value or "").strip()
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("单网址必须以 http:// 或 https:// 开头")
    return url


def _custom_provider(url: str) -> dict:
    host = (urlsplit(url).hostname or "").lower()
    parts = host.split(".")
    root = ".".join(parts[-2:]) if len(parts) > 2 else host
    return {
        "name": "自定义单网址",
        "url": url,
        "hosts": (host, root) if root != host else (host,),
        "networkHints": ("api", "list", "search", "video", "material", "aweme", "data", "rank"),
        "platform": "douyin",
        "tier": "free",
    }


def parse_keywords(value) -> list[str]:
    """解析三级品类词：逗号/空格/斜杠/顿号分隔，返回去重的词列表。"""
    text = str(value or "").strip()
    if not text:
        return []
    parts = re.split(r"[,，、\s/|]+", text)
    return [p for p in (x.strip() for x in parts) if p][:20]


# 在平台页搜索框输入三级品类词并回车，触发真实榜单按词检索（即创页先切到「热门素材」并等 React 渲染完成）
_KEYWORD_SEARCH = r"""async (kw) => {
  const hotTab = Array.from(document.querySelectorAll('button,a,div,span')).find(e => e.children.length === 0 && (e.textContent || '').trim() === '热门素材');
  if (hotTab) {
    hotTab.click();
    await new Promise(r => setTimeout(r, 450));
  }
  const inputs = Array.from(document.querySelectorAll('input[type=text],input[type=search],input:not([type])'))
    .filter(el => { const r = el.getBoundingClientRect(); return r.width > 80 && r.height > 16 && !el.disabled; });
  const ph = el => (el.getAttribute('placeholder') || el.getAttribute('aria-label') || '').toLowerCase();
  const scored = inputs.map(el => ({ el, s: /热门素材/.test(ph(el)) ? 3 : (/搜索|search|关键词|查找|商品|品类|素材/.test(ph(el)) ? 2 : 1) }))
    .sort((a, b) => b.s - a.s);
  const target = scored[0]?.el;
  if (!target) return { ok: false, reason: '页面未找到可见搜索框' };
  target.focus();
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  setter?.call(target, kw);
  target.dispatchEvent(new Event('input', { bubbles: true }));
  target.dispatchEvent(new Event('change', { bubbles: true }));
  await new Promise(r => setTimeout(r, 120));
  const btn = target.parentElement?.querySelector('button:not(.home-search-clear)');
  if (btn) btn.click();
  target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
  return { ok: true, placeholder: target.getAttribute('placeholder') || '' };
}"""

# 抖音搜索页直跳 /search/<词>?type=video 会触发验证码中间页；
# 必须从已登录首页通过真实搜索框输入并回车进入 /jingxuan/search/，
# 再切到「视频」标签发出 /aweme/v1/web/search/item/ 真实接口（含点赞/评论/收藏/播放地址）。
# 搜索框回车会触发页面导航、销毁 JS 上下文，所以导航与切标签拆成两步脚本。
_DOUYIN_SEARCH_NAVIGATE = r"""async (kw) => {
  const isCaptcha = () => /验证码中间页|captcha/i.test(document.title || location.href);
  const kwInUrl = () => { try { return decodeURIComponent(location.href).includes(kw); } catch (e) { return false; } };
  if (isCaptcha() || kwInUrl()) return { ok: !isCaptcha(), url: location.href };
  let target = null;
  for (let i = 0; i < 20; i++) {
    target = Array.from(document.querySelectorAll('input'))
      .filter(el => { const r = el.getBoundingClientRect(); return r.width > 80 && r.height > 16 && !el.disabled; })
      .sort((a, b) => (/搜索|search/i.test((a.placeholder || '') + ' ' + (a.getAttribute('data-e2e') || '')) ? -1 : 1) - (/搜索|search/i.test((b.placeholder || '') + ' ' + (b.getAttribute('data-e2e') || '')) ? -1 : 1))[0];
    if (target) break;
    await new Promise(r => setTimeout(r, 300));
  }
  if (!target) return { ok: false, reason: '页面未找到可见搜索框' };
  target.focus();
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  setter?.call(target, kw);
  target.dispatchEvent(new Event('input', { bubbles: true }));
  target.dispatchEvent(new Event('change', { bubbles: true }));
  await new Promise(r => setTimeout(r, 600));
  target.dispatchEvent(new Event('input', { bubbles: true }));
  target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
  return { ok: true, url: location.href };
}"""

_DOUYIN_VIDEO_TAB = r"""(async () => {
  const clickTab = async (label) => {
    for (let i = 0; i < 20; i++) {
      const tab = Array.from(document.querySelectorAll('div,span,a,button'))
        .find(e => e.children.length === 0 && (e.textContent || '').trim() === label);
      if (tab) { tab.click(); return true; }
      await new Promise(r => setTimeout(r, 300));
    }
    return false;
  };
  if (/\?[^#]*type=video/.test(location.href)) {
    await clickTab('综合');
    await new Promise(r => setTimeout(r, 400));
  }
  const tabClicked = await clickTab('视频');
  return { ok: tabClicked, url: location.href };
})()"""


def _provider_for(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    for key, info in PROVIDERS.items():
        if any(host == h for h in info["hosts"]):
            return key
    for key, info in PROVIDERS.items():
        if any(host.endswith("." + h) for h in info["hosts"]):
            return key
    return ""


def ensure(headless: bool = True) -> dict:
    """Launch the dedicated debugging browser (headless by default; persistent cookies)."""
    return browser_cdp.ensure_browser(headless=headless)


def login_all(free_only: bool = True) -> dict:
    """打开免费（或全部）抖音榜单登录页，有头模式方便用户扫码，Cookie 长期保留。"""
    browser_cdp.ensure_browser(headless=False)
    opened = []
    for key, info in PROVIDERS.items():
        if free_only and info.get("tier") != "free":
            continue
        try:
            browser_cdp.open_tab(info["url"])
            opened.append({"id": key, "name": info["name"], "url": info["url"], "tier": info.get("tier", "free")})
        except Exception as exc:
            opened.append({"id": key, "name": info["name"], "error": str(exc)[:160]})
    return {
        "ok": True,
        "opened": opened,
        "profile": str(browser_cdp._PROFILE_DIR),
        "message": "已打开免费官方抖音榜单登录页，请在浏览器窗口逐个扫码登录（付费平台可后续再登）。登录态长期保留，无需重复登录。",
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
        if key == "custom":
            continue
        platform_hosts = info.get("hosts", ())
        has_cookie = any(h in hosts or any(ch.endswith("." + h) for ch in hosts) for h in platform_hosts)
        p = page_state.get(key, {})
        state = p.get("state", "closed")
        logged_in = state == "logged_in" or (has_cookie and state not in ("login_required", "closed"))
        providers.append({
            "id": key, "name": info["name"], "url": info.get("url"),
            "platform": info.get("platform"), "tier": info.get("tier", "free"), "state": state,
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
        providers.append({"id": key, "name": info["name"], "url": info["url"], "platform": info["platform"], "tier": info.get("tier", "free"),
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


def open_provider(provider: str, headless: bool = False, keyword: str = "", url: str = "") -> dict:
    key = str(provider or "")
    if key == "custom":
        # 单网址登录打开：只打开用户填写的那一个网址，不碰其他板块
        single_url = _validate_single_url(url)
        browser_cdp.ensure_browser(headless=headless)
        target = browser_cdp.open_tab(single_url)
        return {"ok": True, "provider": "custom", "name": "自定义单网址", "url": single_url,
                "target": {"title": target.get("title"), "url": target.get("url")}}
    if key in PAUSED_PROVIDERS:
        raise ValueError("当前仅开放 抖音 / 千川 / 考古加 / 蝉妈妈 板块")
    info = PROVIDERS.get(key)
    if not info:
        raise ValueError("未知板块")
    browser_cdp.ensure_browser(headless=headless)
    # 抖音搜索页 URL 直接跳转会触发验证码中间页，统一打开首页后由 capture 走站内搜索框交互。
    url = info["url"]
    target = browser_cdp.open_tab(url)
    return {"ok": True, "provider": key, "name": info["name"], "target": {"title": target.get("title"), "url": target.get("url")}}


# ---------- 真实榜单 JSON 响应解析 ----------
_TITLE_KEYS = (
    "title", "material_title", "materialTitle", "material_name", "creative_title",
    "name", "desc", "description", "text", "topic", "aweme_desc", "item_title",
    "item_name", "product_title", "product_name", "ad_title", "card_title",
    "caption", "titleText", "display_title",
)
_COVER_KEYS = (
    "coverUrl", "cover", "cover_url", "coverImg", "cover_img", "imageUrl",
    "image_url", "pic_url", "picUrl", "thumbnail", "thumbUrl", "thumb_url",
    "poster", "cover_image", "img", "coverImage", "first_frame", "firstFrame",
)
_VIDEO_KEYS = (
    "videoUrl", "video_url", "playUrl", "play_url", "downloadUrl",
    "download_url", "src", "aweme_url", "video", "play_addr", "playAddr",
    "main_url", "mainUrl",
)
_HEAT_KEYS = (
    "heat", "hot", "hotValue", "hot_value", "playCount", "play_count",
    "likeCount", "digg_count", "diggCount", "qcCost", "cost", "stat_cost", "value", "score",
)
_DIGG_KEYS = ("diggCount", "digg_count", "likeCount", "like_count", "likes")
_COMMENT_KEYS = ("commentCount", "comment_count", "comments")
_COLLECT_KEYS = ("collectCount", "collect_count", "favoriteCount", "favorite_count")
_SHARE_KEYS = ("shareCount", "share_count")
_ROI_KEYS = ("qcRoi", "roi", "prepay_and_pay_order_roi", "pay_roi")
_PLAY3_KEYS = ("qcPlay3s", "play3s", "play_3s_rate", "play_over_3s_rate", "three_sec_rate", "playFinishRate3S")
_PLAY5_KEYS = ("qcPlay5s", "play5s", "play_5s_rate", "five_sec_rate")
_DURATION_KEYS = ("duration", "videoLength", "length", "video_duration", "videoDuration")
_NESTED_INFO_KEYS = (
    "material_info", "materialInfo", "item_info", "itemInfo", "creative_info",
    "creativeInfo", "video_info", "videoInfo", "aweme_info", "awemeInfo",
    "product_info", "productInfo", "note_card", "noteCard", "base_info", "baseInfo",
)
_NESTED_METRIC_KEYS = ("metrics", "stat", "stats", "statistics", "ad_metrics", "adMetrics", "data_metrics", "posterioriData", "videoData")


def _first(d: dict, keys) -> str:
    for k in keys:
        v = d.get(k)
        if isinstance(v, (str, int, float)) and str(v).strip():
            return str(v).strip()
    return ""


def _media_url(v, prefer_play: bool = False) -> str:
    if isinstance(v, str):
        s = v.strip()
        return s if s.startswith(("http://", "https://", "//", "/")) else ""
    if isinstance(v, dict):
        for k in ("url_list", "urlList", "urls", "play_addr", "playAddr", "cover_url", "coverUrl", "src", "url", "main_url"):
            got = v.get(k)
            if isinstance(got, list) and got:
                if prefer_play:
                    for item_u in got:
                        cand = _media_url(item_u, prefer_play=True)
                        if cand and "/aweme/v1/play/" in cand:
                            return cand
                found = _media_url(got[0], prefer_play=prefer_play)
                if found:
                    return found
            elif got:
                found = _media_url(got, prefer_play=prefer_play)
                if found:
                    return found
    if isinstance(v, list) and v:
        if prefer_play:
            for item_u in v:
                cand = _media_url(item_u, prefer_play=True)
                if cand and "/aweme/v1/play/" in cand:
                    return cand
        return _media_url(v[0], prefer_play=prefer_play)
    return ""


def _merged_item_dict(raw: dict) -> dict:
    """Flatten nested info + metric subdicts (including aic.oceanengine.com videos[0])."""
    merged = dict(raw)
    if isinstance(raw.get("videos"), list) and raw["videos"] and isinstance(raw["videos"][0], dict):
        v0 = raw["videos"][0]
        for sk, sv in v0.items():
            if sk not in merged or merged[sk] in (None, "", []):
                merged[sk] = sv
        for sub_k in ("videoInfo", "videoData"):
            sub_v = v0.get(sub_k)
            if isinstance(sub_v, dict):
                for sk, sv in sub_v.items():
                    if sk not in merged or merged[sk] in (None, "", []):
                        merged[sk] = sv
    # 先展平业务信息（如 aweme_info），再展平其中的指标字典（如 statistics），
    # 否则嵌套在 aweme_info 内的 statistics 不会被展开，点赞/评论/收藏会丢失。
    for group in (_NESTED_INFO_KEYS, _NESTED_METRIC_KEYS):
        for k in group:
            sub = merged.get(k)
            if isinstance(sub, dict):
                for sk, sv in sub.items():
                    if sk not in merged or merged[sk] in (None, "", []):
                        merged[sk] = sv
    return merged


def _extract_dom_metrics(text: str) -> dict:
    """Parse visible metrics such as '10 w+ 消耗' or '16.93 % 点击率' from card text."""
    s = str(text or "")
    out = {}
    m_cost = re.search(r"(\d+(?:\.\d+)?)\s*([wW万])?\+?\s*消耗", s)
    if m_cost:
        val = float(m_cost.group(1))
        if m_cost.group(2):
            val *= 10000
        out["qcCost"] = str(int(val) if val.is_integer() else round(val, 2))
        out["heat"] = out["qcCost"]
    m_roi = re.search(r"ROI\s*[:：]?\s*(\d+(?:\.\d+)?)", s, re.I)
    if m_roi:
        out["qcRoi"] = m_roi.group(1)
    return out


def _normalize(raw: dict, provider: str, source_url: str) -> dict | None:
    if not isinstance(raw, dict):
        return None
    flat = _merged_item_dict(raw)
    title = _first(flat, _TITLE_KEYS)
    if not title:
        return None
    cover = _first(flat, _COVER_KEYS)
    if not cover:
        for key in _COVER_KEYS:
            cover = _media_url(flat.get(key))
            if cover:
                break
    video = ""
    for key in _VIDEO_KEYS:
        video = _media_url(flat.get(key), prefer_play=True)
        if video:
            break
    video_obj = flat.get("video")
    if isinstance(video_obj, dict):
        cover = cover or _media_url(video_obj.get("cover"))
    if cover.startswith("//"):
        cover = "https:" + cover
    if video.startswith("//"):
        video = "https:" + video
    heat = _first(flat, _HEAT_KEYS)
    duration = _first(flat, _DURATION_KEYS)
    if isinstance(video_obj, dict) and not duration:
        duration = _first(video_obj, _DURATION_KEYS)
    if duration:
        try:
            ms = float(duration)
            duration = str(round(ms / 1000, 1) if ms > 10000 else round(ms, 1))
        except (TypeError, ValueError):
            pass
    if not cover and not video:
        return None
    digg = _first(flat, _DIGG_KEYS)
    comment = _first(flat, _COMMENT_KEYS)
    collect = _first(flat, _COLLECT_KEYS)
    share = _first(flat, _SHARE_KEYS)
    if not heat and digg:
        heat = digg
    author_obj = flat.get("author") if isinstance(flat.get("author"), dict) else (
        flat.get("author_info") if isinstance(flat.get("author_info"), dict) else (
            flat.get("user_info") if isinstance(flat.get("user_info"), dict) else {}
        )
    )
    author_name = (
        _first(author_obj, ("nickname", "name", "author_name", "unique_id", "screen_name"))
        or _first(flat, ("accountName", "authorName", "author_name", "nickname", "blogger", "shopName", "shop_name", "creatorName"))
        or (str(flat.get("author")).strip() if isinstance(flat.get("author"), str) else "")
    )
    author_id = (
        _first(author_obj, ("sec_uid", "uid", "user_id", "id", "unique_id"))
        or _first(flat, ("authorId", "author_id", "sec_uid", "uid", "accountId", "account_id"))
    )
    pub_raw = flat.get("publishedAt") or flat.get("create_time") or flat.get("createTime") or flat.get("publish_time") or flat.get("publishTime")
    published_at = ""
    if isinstance(pub_raw, (int, float)) and pub_raw > 1000000000:
        try:
            ts = int(pub_raw / 1000) if pub_raw > 100000000000 else int(pub_raw)
            published_at = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S")
        except Exception:
            published_at = ""
    elif isinstance(pub_raw, str) and pub_raw.strip():
        if pub_raw.strip().isdigit() and int(pub_raw.strip()) > 1000000000:
            try:
                num = int(pub_raw.strip())
                ts = int(num / 1000) if num > 100000000000 else num
                published_at = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S")
            except Exception:
                published_at = ""
        else:
            published_at = pub_raw.strip()
    row = {
        "title": title[:500],
        "coverUrl": cover,
        "thumbUrl": cover,
        "videoUrl": video,
        "previewUrl": video or cover,
        "text": _first(flat, ("text", "desc", "description"))[:500],
        "heat": heat,
        "diggCount": digg,
        "commentCount": comment,
        "collectCount": collect,
        "shareCount": share,
        "qcCost": _first(flat, ("qcCost", "cost", "stat_cost")),
        "qcRoi": _first(flat, _ROI_KEYS),
        "qcPlay3s": _first(flat, _PLAY3_KEYS),
        "qcPlay5s": _first(flat, _PLAY5_KEYS),
        "duration": duration,
        "publishedAt": published_at,
        "author": author_name[:80],
        "accountName": author_name[:80],
        "authorId": author_id[:120],
        "sourceKey": _first(flat, ("sourceKey", "assetId", "sourceId", "materialId", "material_id", "id", "aweme_id", "item_id", "note_id")),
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
                else:
                    rows.extend(_flatten_rows(item, provider, source_url, depth + 1))
            elif isinstance(item, list):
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


def _network_matcher(provider: str, info_override: dict | None = None):
    info = info_override or PROVIDERS[provider]
    hints = tuple(info.get("networkHints") or ()) + (
        "api", "feed", "search", "query", "radar", "top", "hot", "board", "data",
    )
    hosts = info.get("hosts") or ()

    def matcher(event: dict):
        resp = event.get("response") or {}
        url = str(resp.get("url") or "")
        rtype = str(event.get("type") or "")
        mime = str(resp.get("mimeType") or "").lower()
        if rtype not in ("XHR", "Fetch"):
            return None
        if mime and "json" not in mime and "text/plain" not in mime:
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
    if key in PAUSED_PROVIDERS:
        raise ValueError("当前仅开放抖音平台采集，其他平台暂未启用")
    if not PROVIDERS.get(key):
        raise ValueError("未知平台")
    filters = filters or {}
    info = dict(PROVIDERS[key])
    single_url = ""
    if key == "custom":
        # 单网址抓取：只针对用户填写的那一个网址，不跳转、不碰其他板块
        single_url = _validate_single_url(filters.get("url"))
        info = _custom_provider(single_url)
    if not browser_cdp.port_open():
        raise ValueError("调试浏览器未启动，请先点『① 启动抓取浏览器』并扫码登录一次")
    all_targets = browser_cdp.list_targets()
    if key == "custom":
        base = single_url.split("?")[0].rstrip("/")
        targets = [x for x in all_targets if str(x.get("url") or "").split("?")[0].rstrip("/") == base]
        clean_targets = [x for x in targets if "验证码" not in str(x.get("title") or "") and "captcha" not in str(x.get("url") or "").lower()]
        target = clean_targets[0] if clean_targets else browser_cdp.open_tab(single_url)
    else:
        targets = [x for x in all_targets if _provider_for(str(x.get("url") or "")) == key]
        if not targets:
            raise ValueError("未在调试浏览器中打开%s榜单页，请先『打开榜单』并登录" % info["name"])
        clean_targets = [x for x in targets if "验证码" not in str(x.get("title") or "") and "captcha" not in str(x.get("url") or "").lower()]
        target = clean_targets[0] if clean_targets else browser_cdp.open_tab(info["url"])
    state = browser_cdp.evaluate(target, _PAGE_STATE, timeout=4) or {}
    if state.get("state") == "login_required":
        # 需要登录时自动切为有头窗口，方便用户扫码
        try:
            browser_cdp.ensure_browser(headless=False)
            browser_cdp.open_tab(single_url if key == "custom" else info["url"])
        except Exception:
            pass
        raise ValueError("当前页面需要登录，已打开有头浏览器窗口，请扫码登录后重试")
    page_url = single_url if key == "custom" else str(state.get("url") or target.get("url") or "")
    kw_raw = str(filters.get("keyword") or "").strip()
    sub_kws = parse_keywords(filters.get("subcategory"))
    cat_kws = parse_keywords(filters.get("category"))
    sub_core = sub_kws[0] if sub_kws else ""
    cat_core = cat_kws[0] if (cat_kws and cat_kws[0] not in ("全部", "自定义")) else ""
    if kw_raw and sub_core and sub_core.lower() not in kw_raw.lower():
        keywords = [f"{sub_core} {kw_raw}"] + parse_keywords(kw_raw)
    elif kw_raw and cat_core and not sub_core and cat_core.lower() not in kw_raw.lower():
        keywords = [f"{cat_core} {kw_raw}"] + parse_keywords(kw_raw)
    else:
        keywords = parse_keywords(kw_raw) or sub_kws or ([cat_core] if cat_core else [])
    keyword_search = {"ok": False, "keywords": keywords}
    search_expr = None
    if keywords and key != "custom":
        kw = keywords[0]
        if key == "douyin":
            # 站内搜索框回车会触发页面导航，先单独完成导航，再由 action_js 切「视频」标签拦截 search/item。
            # 新开标签可能尚未完成 React hydrate，未进入搜索页时重试，避免把首页推荐流当榜单。
            nav_expr = "(" + _DOUYIN_SEARCH_NAVIGATE + ")(" + json.dumps(kw, ensure_ascii=False) + ")"
            entered = False
            for attempt in range(3):
                try:
                    browser_cdp.evaluate(target, nav_expr, timeout=10)
                except Exception:
                    pass
                for _ in range(20):
                    time.sleep(0.35)
                    try:
                        cur = browser_cdp.evaluate(target, "({url: location.href, title: document.title})", timeout=2) or {}
                        if kw in unquote(str(cur.get("url") or "")) or "验证码" in str(cur.get("title") or ""):
                            entered = True
                            break
                    except Exception:
                        pass
                if entered:
                    break
                time.sleep(1.5)
            try:
                state = browser_cdp.evaluate(target, _PAGE_STATE, timeout=4) or {}
                page_url = str(state.get("url") or page_url)
            except Exception:
                pass
            search_expr = _DOUYIN_VIDEO_TAB
        else:
            # 三级品类词：把搜索动作放进 action_js，确保先挂载 CDP Network 拦截再触发站内搜索，避免漏抓接口响应。
            search_expr = "(" + _KEYWORD_SEARCH + ")(" + json.dumps(kw, ensure_ascii=False) + ")"
        keyword_search = {"ok": True, "keywords": keywords}

    # ---------- 路径一：CDP 网络响应拦截（真实榜单接口 JSON） ----------
    rows: list[dict] = []
    method = "network"
    try:
        bodies = browser_cdp.capture_network_responses(
            target,
            _network_matcher(key, info_override=info if key == "custom" else None),
            trigger="reload" if key == "custom" else ("scroll" if keyword_search.get("ok") else "reload"),
            wait_seconds=(14.0 if key == "douyin" else 10.0) if keyword_search.get("ok") else 12.0,
            scroll_steps=2,
            action_js=search_expr if keyword_search.get("ok") else None,
        )
        for body in bodies:
            rows.extend(_flatten_rows(body, key, page_url))
            if len(rows) >= 100:
                break
    except Exception:
        bodies = []
    rows = _dedupe(rows)

    provider_name = ("自定义单网址（%s）" % single_url[:80]) if key == "custom" else info["name"]
    # ---------- 路径二：站点适配 DOM 兜底 ----------
    if not rows:
        if key == "douyin" and keyword_search.get("ok"):
            try:
                cur_url = str(browser_cdp.evaluate(target, "location.href", timeout=4) or "")
            except Exception:
                cur_url = ""
            if not any(kw in unquote(cur_url) for kw in keywords):
                return {"ok": True, "provider": key, "providerName": provider_name, "url": cur_url or page_url,
                        "rows": [], "count": 0, "method": "dom", "keywordSearch": keyword_search,
                        "reason": "未能进入「%s」的抖音搜索结果页，本次不写入首页推荐流。" % keywords[0]}
        method = "dom"
        try:
            if keyword_search.get("ok"):
                time.sleep(1.5)
            result = browser_cdp.evaluate(target, _dom_script(key), timeout=15) or {}
            for item in result.get("rows") or []:
                item = dict(item)
                parsed = _extract_dom_metrics(item.get("text") or item.get("title") or "")
                for mk, mv in parsed.items():
                    if not item.get(mk):
                        item[mk] = mv
                item["platform"] = info["platform"]
                item["sourceUrl"] = page_url
                rows.append(item)
        except Exception:
            pass
        rows = _dedupe(rows)

    if not rows:
        reason = ("单网址未捕获到榜单数据：请确认该网址已登录、页面触发了列表请求（必要时滚动加载）。"
                  if key == "custom" else
                  "未捕获到榜单数据：请确认已登录、停留在榜单页，且页面触发了列表请求（必要时滚动加载）。")
        return {"ok": True, "provider": key, "providerName": provider_name, "url": page_url,
                "rows": [], "count": 0, "method": method, "reason": reason, "keywordSearch": keyword_search}

    if method == "dom" or key == "custom":
        # DOM 兜底或单网址可能夹带页脚/导航噪音，过滤纯文本噪音，优先保留带视频链接或真实互动/投流指标的素材
        noise_re = re.compile(r"商务合作|产品建议|联系客服|关于我们|用户协议|隐私政策|帮助中心|意见反馈|版权所有|ICP备|营业执照|登录注册|首页导航")
        metric_keys = ("diggCount", "commentCount", "collectCount", "shareCount", "qcCost", "heat", "qcPlay3s", "qcRoi")
        cleaned = [r for r in rows if not noise_re.search(str(r.get("title") or ""))]
        rich = [r for r in cleaned if r.get("videoUrl") or any(r.get(k) not in (None, "", 0) for k in metric_keys)]
        rows = rich if (rich or key == "custom") else cleaned
    rows = _apply_filters(rows, filters, search_applied=bool(keyword_search.get("ok")))
    return {"ok": True, "provider": key, "providerName": provider_name, "url": page_url,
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


def _apply_filters(rows: list[dict], filters: dict, search_applied: bool = False) -> list[dict]:
    keywords = parse_keywords(filters.get("keyword"))
    if keywords:
        # 三级品类词：任一命中即保留（OR）；若站内搜索框已触发检索，优先把字面命中排前，
        # 避免平台返回了近义/相关商品视频却被字面过滤清空为 0。
        def matched(row):
            blob = json.dumps(row, ensure_ascii=False).lower()
            return any(kw.lower() in blob for kw in keywords)
        literal = [r for r in rows if matched(r)]
        if literal:
            rows = literal + ([r for r in rows if r not in literal] if search_applied else [])
        elif not search_applied:
            rows = []
    try:
        limit = max(1, min(500, int(filters.get("limit") or 100)))
    except (TypeError, ValueError):
        limit = 100
    try:
        distinct_accounts = max(0, min(500, int(filters.get("distinctAccounts") or 0)))
    except (TypeError, ValueError):
        distinct_accounts = 0
    if distinct_accounts > 0:
        from .hot_radar import diversify_by_accounts
        rows = diversify_by_accounts(rows, distinct_accounts, limit)
    return rows[:limit]
