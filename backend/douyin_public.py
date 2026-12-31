"""Lightweight pure-Python Douyin public feed & hot-search fetcher (no Docker, stdlib only)."""
from __future__ import annotations

import datetime
import json
import re
import urllib.parse
import urllib.request

from .douyin_sign import ABogus

DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def fetch_ttwid(timeout: float = 8.0) -> str:
    """Request an anonymous ByteDance visitor cookie (ttwid)."""
    req = urllib.request.Request(
        "https://ttwid.bytedance.com/ttwid/union/register/",
        data=json.dumps({
            "region": "cn",
            "aid": 6383,
            "needFid": False,
            "service": "www.ixigua.com",
            "migrate_info": {"ticket": "", "source": "node"},
            "cbUrlProtocol": "https",
            "union": True,
        }).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": DEFAULT_UA},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for header in resp.headers.get_all("Set-Cookie") or []:
            if "ttwid=" in header:
                return header.split("ttwid=", 1)[1].split(";", 1)[0]
    return ""


def _pick_url(obj, prefer_play: bool = False) -> str:
    if isinstance(obj, dict):
        urls = [str(u or "") for u in (obj.get("url_list") or []) if str(u or "").strip()]
        if urls:
            if prefer_play:
                for u in urls:
                    if "/aweme/v1/play/" in u:
                        return u
            return urls[0]
    return ""


def _normalize_aweme(aweme: dict, keyword: str = "") -> dict | None:
    aweme_id = str(aweme.get("aweme_id") or "").strip()
    if not aweme_id:
        return None
    title = str(aweme.get("desc") or "").strip() or f"抖音视频 {aweme_id}"
    video = aweme.get("video") or {}
    play_url = _pick_url(video.get("play_addr"), prefer_play=True) or _pick_url(video.get("play_addr_h264"), prefer_play=True)
    if play_url:
        play_url = play_url.replace("/playwm/", "/play/")
    cover_url = _pick_url(video.get("cover")) or _pick_url(video.get("origin_cover"))
    stats = aweme.get("statistics") or {}
    digg = int(stats.get("digg_count") or 0)
    comment = int(stats.get("comment_count") or 0)
    share = int(stats.get("share_count") or 0)
    collect = int(stats.get("collect_count") or 0)
    # 公开视频页不暴露投流消耗，用点赞+互动加权作为热度，便于与爆款阈值（>= 50,000）对齐
    heat = max(digg, digg + comment * 2 + share * 3 + collect * 2)
    dur_ms = float(video.get("duration") or 0)
    duration = round(dur_ms / 1000.0, 1) if dur_ms > 1000 else (round(dur_ms, 1) if dur_ms > 0 else None)
    author_obj = aweme.get("author") or {}
    author = str(author_obj.get("nickname") or "").strip()
    author_id = str(author_obj.get("sec_uid") or author_obj.get("uid") or author_obj.get("unique_id") or "").strip()
    create_ts = aweme.get("create_time")
    published_at = ""
    try:
        if create_ts and int(create_ts) > 0:
            published_at = datetime.datetime.fromtimestamp(int(create_ts)).strftime("%Y-%m-%dT%H:%M:%S")
    except Exception:
        published_at = ""
    return {
        "title": title,
        "platform": "douyin",
        "sourceKey": f"douyin_pub:{aweme_id}",
        "assetId": aweme_id,
        "sourceUrl": f"https://www.douyin.com/video/{aweme_id}",
        "videoUrl": play_url,
        "previewUrl": play_url or cover_url,
        "downloadUrl": play_url,
        "coverUrl": cover_url,
        "thumbUrl": cover_url,
        "heat": heat,
        "diggCount": digg,
        "commentCount": comment,
        "collectCount": collect,
        "shareCount": share,
        "duration": duration,
        "publishedAt": published_at,
        "author": author,
        "accountName": author,
        "authorId": author_id,
        "categoryL3": keyword.strip() if keyword else "",
        "reusableFormula": f"点赞 {digg} · 评论 {comment} · 收藏 {collect}" + (f" · 作者 {author}" if author else ""),
    }


def fetch_tab_feed(count: int = 20, pages: int = 3, ttwid: str = "", timeout: float = 10.0) -> list[dict]:
    """Fetch public Douyin recommended/trending feed videos using pure-Python ABogus signing."""
    cookie = ttwid or fetch_ttwid(timeout=timeout)
    gen = ABogus(user_agent=DEFAULT_UA)
    out: list[dict] = []
    seen: set[str] = set()
    per_page = max(5, min(20, int(count or 15)))
    for _ in range(max(1, min(5, int(pages or 1)))):
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "count": str(per_page),
            "version_code": "170400",
            "version_name": "17.4.0",
            "cookie_enabled": "true",
            "platform": "PC",
            "downlink": "10",
        }
        qs = urllib.parse.urlencode(params)
        ab = gen.get_value(qs)
        url = f"https://www.douyin.com/aweme/v1/web/tab/feed/?{qs}&a_bogus={urllib.parse.quote(ab)}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": DEFAULT_UA,
                "Referer": "https://www.douyin.com/",
                **({"Cookie": f"ttwid={cookie}"} if cookie else {}),
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
        if not raw:
            continue
        data = json.loads(raw)
        for aweme in data.get("aweme_list") or []:
            row = _normalize_aweme(aweme)
            if row and row["sourceKey"] not in seen:
                seen.add(row["sourceKey"])
                out.append(row)
        if len(out) >= count:
            break
    return out[:count]


def fetch_hot_search(limit: int = 30, timeout: float = 10.0) -> list[dict]:
    """Fetch Douyin real-time hot-search list (no cookie or signing required)."""
    url = "https://www.douyin.com/aweme/v1/web/hot/search/list/?device_platform=webapp&aid=6383&channel=channel_pc_web&detail_list=1"
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_UA, "Referer": "https://www.douyin.com/hot"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    rows: list[dict] = []
    for item in ((data.get("data") or {}).get("word_list") or [])[:max(1, min(100, int(limit or 30)))]:
        word = str(item.get("word") or "").strip()
        if not word:
            continue
        sid = str(item.get("sentence_id") or item.get("group_id") or word)
        cover = _pick_url(item.get("word_cover"))
        ev_ts = item.get("event_time")
        pub_at = ""
        try:
            if ev_ts and int(ev_ts) > 0:
                pub_at = datetime.datetime.fromtimestamp(int(ev_ts)).strftime("%Y-%m-%dT%H:%M:%S")
        except Exception:
            pub_at = ""
        if not pub_at:
            pub_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        rows.append({
            "title": f"【抖音热榜 #{item.get('position') or len(rows)+1}】{word}",
            "platform": "douyin",
            "sourceKey": f"douyin_hot:{sid}",
            "sourceId": sid,
            "sourceUrl": f"https://www.douyin.com/hot/{sid}",
            "coverUrl": cover,
            "thumbUrl": cover,
            "heat": int(item.get("hot_value") or 0),
            "publishedAt": pub_at,
            "reusableFormula": f"热榜话题 · 相关视频 {int(item.get('video_count') or 0)} 条",
        })
    return rows


def capture_public_douyin(
    keyword: str = "",
    limit: int = 20,
    include_hot_search: bool = True,
    category: str = "",
    subcategory: str = "",
    distinct_accounts: int = 0,
) -> dict:
    """Collect Douyin videos by category/subcategory/keyword with account-diverse sampling.

    When category/subcategory/keyword is specified and local Chrome CDP Douyin session is
    ready/logged-in, automatically uses CDP search so results are truly targeted instead of
    falling back to generic homepage feed.
    """
    from .hot_radar import diversify_by_accounts, count_distinct_accounts

    limit = max(1, min(100, int(limit or 20)))
    try:
        distinct_accounts = max(0, min(100, int(distinct_accounts or 0)))
    except (TypeError, ValueError):
        distinct_accounts = 0

    raw_terms = [
        k.strip()
        for part in (keyword, subcategory, category)
        for k in re.split(r"[,，、\s/|]+", str(part or ""))
        if k.strip() and k.strip() not in ("全部", "自定义")
    ]
    kw_list = list(dict.fromkeys(x.lower() for x in raw_terms))
    kw_clean = str(keyword or "").strip()
    sub_core = re.split(r"[/、,，\s|]+", str(subcategory or "").strip())[0] if str(subcategory or "").strip() else ""
    cat_clean = str(category or "").strip()
    if cat_clean in ("全部", "自定义"):
        cat_clean = ""
    if kw_clean and sub_core and sub_core.lower() not in kw_clean.lower():
        primary_query = f"{sub_core} {kw_clean}"
    elif kw_clean and cat_clean and not sub_core and cat_clean.lower() not in kw_clean.lower():
        primary_query = f"{cat_clean} {kw_clean}"
    else:
        primary_query = kw_clean or sub_core or cat_clean

    videos: list[dict] = []
    topics: list[dict] = []
    errors: list[str] = []
    channel = "public_feed"

    # 若指定了类目/二级类目/品类词，优先尝试已登录的本机 CDP 抖音站内搜索，获取精准垂类爆款
    if primary_query:
        try:
            from . import browser_cdp, browser_sources
            has_dy_cookie = any("douyin.com" in h for h in browser_cdp.cookie_hosts())
            if not browser_cdp.port_open() and has_dy_cookie:
                browser_cdp.ensure_browser(headless=False)
            if browser_cdp.port_open():
                st = browser_sources.status()
                dy = next((p for p in (st.get("providers") or []) if p.get("id") == "douyin"), None)
                if (not dy or not dy.get("open")) and has_dy_cookie:
                    browser_sources.open_provider("douyin", headless=False, keyword=primary_query)
                    st = browser_sources.status()
                    dy = next((p for p in (st.get("providers") or []) if p.get("id") == "douyin"), None)
                if dy and dy.get("open") and dy.get("state") != "login_required":
                    cdp_limit = max(limit, distinct_accounts * 3, 25)
                    cdp_res = browser_sources.capture("douyin", {
                        "keyword": primary_query,
                        "category": category,
                        "subcategory": subcategory,
                        "limit": cdp_limit,
                        "distinctAccounts": distinct_accounts,
                    })
                    cdp_rows = cdp_res.get("rows") or []
                    if cdp_rows:
                        channel = "cdp_search"
                        picked = diversify_by_accounts(cdp_rows, distinct_accounts, limit) if distinct_accounts > 0 else cdp_rows[:limit]
                        return {
                            "ok": True,
                            "rows": picked,
                            "videoCount": sum(1 for r in picked if r.get("videoUrl")),
                            "topicCount": sum(1 for r in picked if not r.get("videoUrl")),
                            "distinctAccountCount": count_distinct_accounts(picked),
                            "channel": channel,
                            "query": primary_query,
                            "errors": errors,
                        }
        except Exception as exc:
            errors.append(f"CDP垂类搜索未命中，回退公开通道: {str(exc)[:100]}")

    fetch_target = max(limit, distinct_accounts * 2, 20)
    try:
        videos = fetch_tab_feed(count=fetch_target, pages=4 if (kw_list or distinct_accounts > 5) else 2)
    except Exception as exc:
        errors.append(f"视频流抓取失败: {str(exc)[:120]}")

    if include_hot_search and not primary_query:
        try:
            topics = fetch_hot_search(limit=limit)
        except Exception as exc:
            errors.append(f"热榜抓取失败: {str(exc)[:120]}")

    combined = videos + topics
    if kw_list:
        matched = [
            r for r in combined
            if any(k in (str(r.get("title") or "") + " " + str(r.get("reusableFormula") or "") + " " + str(r.get("author") or "")).lower() for k in kw_list)
        ]
        rows = diversify_by_accounts(matched, distinct_accounts, limit) if distinct_accounts > 0 else matched[:limit]
    else:
        pool = videos + topics
        rows = diversify_by_accounts(pool, distinct_accounts, limit) if distinct_accounts > 0 else (videos[:limit] + topics[:max(0, limit - len(videos))])[:limit]

    return {
        "ok": True,
        "rows": rows,
        "videoCount": sum(1 for r in rows if r.get("videoUrl")),
        "topicCount": sum(1 for r in rows if not r.get("videoUrl")),
        "distinctAccountCount": count_distinct_accounts(rows),
        "channel": channel,
        "query": primary_query,
        "errors": errors,
    }
