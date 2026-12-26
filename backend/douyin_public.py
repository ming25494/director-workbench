"""Lightweight pure-Python Douyin public feed & hot-search fetcher (no Docker, stdlib only)."""
from __future__ import annotations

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


def _pick_url(obj) -> str:
    if isinstance(obj, dict):
        urls = obj.get("url_list") or []
        if isinstance(urls, list) and urls:
            return str(urls[0] or "")
    return ""


def _normalize_aweme(aweme: dict, keyword: str = "") -> dict | None:
    aweme_id = str(aweme.get("aweme_id") or "").strip()
    if not aweme_id:
        return None
    title = str(aweme.get("desc") or "").strip() or f"抖音视频 {aweme_id}"
    video = aweme.get("video") or {}
    play_url = _pick_url(video.get("play_addr")) or _pick_url(video.get("play_addr_h264"))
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
    author = (aweme.get("author") or {}).get("nickname") or ""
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
        "duration": duration,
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
        rows.append({
            "title": f"【抖音热榜 #{item.get('position') or len(rows)+1}】{word}",
            "platform": "douyin",
            "sourceKey": f"douyin_hot:{sid}",
            "sourceId": sid,
            "sourceUrl": f"https://www.douyin.com/hot/{sid}",
            "coverUrl": cover,
            "thumbUrl": cover,
            "heat": int(item.get("hot_value") or 0),
            "reusableFormula": f"热榜话题 · 相关视频 {int(item.get('video_count') or 0)} 条",
        })
    return rows


def capture_public_douyin(keyword: str = "", limit: int = 20, include_hot_search: bool = True) -> dict:
    """Collect public Douyin videos (+ optional hot-search topics) without Docker."""
    limit = max(1, min(100, int(limit or 20)))
    kw_list = [k.strip().lower() for k in re.split(r"[,，、\s/|]+", str(keyword or "")) if k.strip()]
    videos: list[dict] = []
    topics: list[dict] = []
    errors: list[str] = []

    try:
        videos = fetch_tab_feed(count=max(limit, 15), pages=4 if kw_list else 2)
    except Exception as exc:
        errors.append(f"视频流抓取失败: {str(exc)[:120]}")

    if include_hot_search:
        try:
            topics = fetch_hot_search(limit=limit)
        except Exception as exc:
            errors.append(f"热榜抓取失败: {str(exc)[:120]}")

    combined = videos + topics
    if kw_list:
        matched = [
            r for r in combined
            if any(k in (str(r.get("title") or "") + " " + str(r.get("reusableFormula") or "")).lower() for k in kw_list)
        ]
        # 若公开推荐流未命中关键词，仍返回匹配热榜；若全无匹配则明确提示使用浏览器按词搜索
        rows = matched[:limit]
    else:
        rows = (videos[:limit] + topics[:max(0, limit - len(videos))])[:limit]

    return {
        "ok": True,
        "rows": rows,
        "videoCount": sum(1 for r in rows if r.get("videoUrl")),
        "topicCount": sum(1 for r in rows if not r.get("videoUrl")),
        "errors": errors,
    }
