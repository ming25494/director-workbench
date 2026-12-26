"""Tests for viral ranking capture (CDP network parsing, DOM guard, keyword search, and cloud archive)."""
import unittest
from unittest.mock import patch

from backend import browser_sources as bs
from backend import hot_radar as hr
from backend import douyin_public as dp


class BrowserSourcesRadarTests(unittest.TestCase):
    def test_flatten_rows_extracts_nested_info_and_metrics(self):
        payload = {
            "code": 0,
            "data": {
                "materials": [
                    {
                        "material_info": {
                            "material_id": "m_1001",
                            "material_title": "太力铝箔锁鲜袋厨房保鲜实测",
                            "cover": {"url_list": ["https://cdn.example.com/cover1.jpg"]},
                            "video": {"play_addr": {"url_list": ["//cdn.example.com/v1.mp4"]}},
                            "duration": 28,
                        },
                        "metrics": {
                            "stat_cost": 12500.5,
                            "roi": 2.45,
                            "play_3s_rate": 0.42,
                            "hot_value": 98000,
                        },
                    }
                ]
            },
        }
        rows = bs._flatten_rows(payload, "giant", "https://cc.oceanengine.com/inspiration/creative-radar/video")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["title"], "太力铝箔锁鲜袋厨房保鲜实测")
        self.assertEqual(row["coverUrl"], "https://cdn.example.com/cover1.jpg")
        self.assertEqual(row["videoUrl"], "https://cdn.example.com/v1.mp4")
        self.assertEqual(row["qcCost"], "12500.5")
        self.assertEqual(row["qcRoi"], "2.45")
        self.assertEqual(row["qcPlay3s"], "0.42")
        self.assertEqual(row["sourceKey"], "m_1001")

    def test_network_matcher_requires_json_and_matching_host_and_hints(self):
        matcher = bs._network_matcher("douyin")
        good = {
            "requestId": "req-1",
            "type": "XHR",
            "response": {"url": "https://www.douyin.com/aweme/v1/web/search/item/", "mimeType": "application/json"},
        }
        self.assertEqual(matcher(good), "req-1")

        bad_mime = {
            "requestId": "req-2",
            "type": "XHR",
            "response": {"url": "https://www.douyin.com/aweme/v1/web/search/item/", "mimeType": "image/jpeg"},
        }
        self.assertIsNone(matcher(bad_mime))

        bad_host = {
            "requestId": "req-3",
            "type": "Fetch",
            "response": {"url": "https://evil.example.com/api/video/list", "mimeType": "application/json"},
        }
        self.assertIsNone(matcher(bad_host))

    def test_capture_with_keyword_uses_action_js_without_reloading_page(self):
        captured_calls = []

        def fake_capture_net(target, on_event, trigger="reload", wait_seconds=12.0, scroll_steps=0, action_js=None):
            captured_calls.append({"trigger": trigger, "action_js": action_js, "scroll_steps": scroll_steps})
            return [{
                "items": [
                    {"id": "k1", "title": "厨房密封袋大号", "coverUrl": "https://cdn.example.com/c.jpg", "videoUrl": "https://cdn.example.com/v.mp4"},
                    {"id": "k2", "title": "保鲜袋加厚款", "coverUrl": "https://cdn.example.com/c2.jpg", "videoUrl": "https://cdn.example.com/v2.mp4"},
                ]
            }]

        eval_calls = []
        def fake_eval(target, expr, timeout=10):
            eval_calls.append(expr)
            return {"state": "logged_in", "url": "https://www.douyin.com/jingxuan/search/%E4%BF%9D%E9%B2%9C%E8%A2%8B?type=video"}

        with patch.object(bs.browser_cdp, "port_open", return_value=True), \
             patch.object(bs.browser_cdp, "list_targets", return_value=[{"url": "https://www.douyin.com/", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/page/1"}]), \
             patch.object(bs.browser_cdp, "evaluate", side_effect=fake_eval), \
             patch.object(bs.browser_cdp, "capture_network_responses", side_effect=fake_capture_net):
            res = bs.capture("douyin", {"keyword": "保鲜袋", "limit": 20})

        self.assertEqual(len(captured_calls), 1)
        self.assertEqual(captured_calls[0]["trigger"], "scroll")
        self.assertIn("clickTab('视频')", captured_calls[0]["action_js"])
        self.assertTrue(any("保鲜袋" in c and "KeyboardEvent" in c for c in eval_calls))
        self.assertNotIn("location.href = \"https://www.douyin.com/search/", captured_calls[0]["action_js"])
        # Literal match "保鲜袋加厚款" is boosted to rank 1, while platform search result "厨房密封袋大号" is retained
        self.assertEqual(res["count"], 2)
        self.assertEqual(res["rows"][0]["title"], "保鲜袋加厚款")

    def test_douyin_search_item_response_normalizes_real_metrics(self):
        payload = {"aweme_list": [{
            "type": 1,
            "aweme_info": {
                "aweme_id": "7420000000000000001",
                "desc": "囤肉不发干，锁鲜袋大破价了！ #保鲜袋",
                "statistics": {"digg_count": 57479, "comment_count": 265, "collect_count": 26948, "share_count": 14764},
                "video": {
                    "duration": 49000,
                    "cover": {"url_list": ["https://p3-pc-sign.douyinpic.com/cover.jpeg"]},
                    "play_addr": {"url_list": ["https://v11-weba.douyinvod.com/play.mp4"]},
                },
            },
        }]}
        rows = bs._flatten_rows(payload, "douyin", "https://www.douyin.com/jingxuan/search/保鲜袋?type=video")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["title"], "囤肉不发干，锁鲜袋大破价了！ #保鲜袋")
        self.assertEqual(row["diggCount"], "57479")
        self.assertEqual(row["commentCount"], "265")
        self.assertEqual(row["collectCount"], "26948")
        self.assertEqual(row["shareCount"], "14764")
        self.assertEqual(row["duration"], "49.0")
        self.assertEqual(row["coverUrl"], "https://p3-pc-sign.douyinpic.com/cover.jpeg")
        self.assertEqual(row["videoUrl"], "https://v11-weba.douyinvod.com/play.mp4")
        self.assertEqual(row["sourceKey"], "7420000000000000001")

    def test_page_state_and_dom_script_safeguards(self):
        self.assertIn("!accountMarker", bs._PAGE_STATE)
        dom = bs._dom_script("giant")
        self.assertIn("querySelectorAll('video, img').length > 4", dom)
        self.assertIn("querySelector?.('source')?.src", dom)

    def test_hot_radar_add_to_cloud_preserves_video_url_and_metrics(self):
        class _MemStore:
            def __init__(self):
                self.items = {
                    "hot_radar": {
                        "radar_1": {
                            "id": "radar_1",
                            "title": "爆款演示视频",
                            "platform": "douyin",
                            "videoUrl": "https://cdn.example.com/hot.mp4",
                            "coverUrl": "https://cdn.example.com/hot.jpg",
                            "qcCost": 8800,
                            "qcRoi": 3.1,
                            "sourceUrl": "https://cc.oceanengine.com/inspiration/creative-radar/video",
                        }
                    },
                    "cloud_assets": {},
                }

            def get_item(self, col, item_id):
                return self.items.get(col, {}).get(item_id)

            def list_items(self, col):
                return list(self.items.get(col, {}).values())

            def upsert_item(self, col, item, prefix=""):
                item_id = item.get("id") or f"{prefix}_1"
                saved = dict(item, id=item_id)
                self.items.setdefault(col, {})[item_id] = saved
                return saved

        mem = _MemStore()
        with patch.object(hr, "store", mem):
            saved = hr.add_to_cloud("radar_1")
        self.assertEqual(saved["videoUrl"], "https://cdn.example.com/hot.mp4")
        self.assertEqual(saved["downloadUrl"], "https://cdn.example.com/hot.mp4")
        self.assertEqual(saved["posterUrl"], "https://cdn.example.com/hot.jpg")
        self.assertEqual(saved["qcRoi"], 3.1)

    def test_douyin_only_and_viral_thresholds(self):
        self.assertEqual(set(bs.PROVIDERS.keys()), {"douyin", "qianchuan", "kaogujia", "chanmama", "custom"})
        self.assertEqual(bs._provider_for("https://www.douyin.com/search/%E4%BF%9D%E9%B2%9C%E8%A2%8B?type=video"), "douyin")
        self.assertEqual(bs._provider_for("https://qianchuan.jinritemai.com/"), "qianchuan")
        self.assertEqual(bs._provider_for("https://www.kaogujia.com/"), "kaogujia")
        self.assertEqual(bs._provider_for("https://www.chanmama.com/"), "chanmama")
        self.assertEqual(set(hr.PLATFORMS.keys()), {"douyin"})
        with self.assertRaises(ValueError):
            bs.capture("xiaohongshu", {})
        with self.assertRaises(ValueError):
            bs.open_provider("tiktok")

    def test_custom_single_url_open_and_capture(self):
        url = "https://example.com/rank/video?type=hot"
        with self.assertRaises(ValueError):
            bs._validate_single_url("javascript:alert(1)")
        self.assertEqual(bs._validate_single_url(" " + url + " "), url)
        with patch.object(bs.browser_cdp, "ensure_browser", return_value={"ok": True}), \
             patch.object(bs.browser_cdp, "open_tab", return_value={"title": "t", "url": url}) as open_tab:
            res = bs.open_provider("custom", headless=False, url=url)
        self.assertEqual(open_tab.call_args.args[0], url)
        self.assertEqual(res["url"], url)

        matcher = bs._network_matcher("custom", info_override=bs._custom_provider(url))
        self.assertEqual(matcher({"requestId": "r1", "type": "XHR", "response": {"url": "https://example.com/api/list", "mimeType": "application/json"}}), "r1")
        self.assertIsNone(matcher({"requestId": "r2", "type": "XHR", "response": {"url": "https://other.com/api/list", "mimeType": "application/json"}}))

        with patch.object(bs.browser_cdp, "port_open", return_value=True), \
             patch.object(bs.browser_cdp, "list_targets", return_value=[{"url": url, "title": "榜单", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/page/1"}]), \
             patch.object(bs.browser_cdp, "evaluate", return_value={"state": "logged_in", "url": url}), \
             patch.object(bs.browser_cdp, "capture_network_responses", return_value=[{"list": [{"title": "真实视频", "videoUrl": "https://cdn.example.com/a.mp4"}]}]) as cap:
            out = bs.capture("custom", {"url": url})
        self.assertEqual(out["count"], 1)
        self.assertEqual(cap.call_args.kwargs["trigger"], "reload")
        self.assertIsNone(cap.call_args.kwargs["action_js"])

    def test_viral_thresholds(self):
        # 爆款界限校验（点赞/收藏/评论 + 投流指标）
        self.assertTrue(hr.evaluate_viral({"diggCount": 5000})[0])
        self.assertTrue(hr.evaluate_viral({"collectCount": 500})[0])
        self.assertTrue(hr.evaluate_viral({"commentCount": 200})[0])
        self.assertTrue(hr.evaluate_viral({"diggCount": 4200, "collectCount": 600, "commentCount": 400})[0])
        self.assertTrue(hr.evaluate_viral({"qcCost": 5000})[0])
        self.assertTrue(hr.evaluate_viral({"qcPlay3s": 0.36})[0])
        self.assertFalse(hr.evaluate_viral({"diggCount": 300, "collectCount": 20, "commentCount": 5})[0])
        self.assertFalse(hr.evaluate_viral({"title": "无指标素材"})[0])

        class _MemRadarStore:
            def list_items(self, col):
                if col == "cloud_assets":
                    return []
                return [
                    {"id": "r1", "title": "抖音爆款", "platform": "douyin", "qcCost": 8000, "heat": 8000},
                    {"id": "r2", "title": "抖音普通", "platform": "douyin", "qcCost": 300, "heat": 300},
                    {"id": "r3", "title": "小红书高热", "platform": "xiaohongshu", "qcCost": 90000, "heat": 90000},
                ]

        with patch.object(hr, "store", _MemRadarStore()):
            all_dy = hr.list_radar(platform="all", viral_only=False)
            self.assertEqual([x["id"] for x in all_dy["items"]], ["r1", "r2"])
            viral_dy = hr.list_radar(platform="douyin", viral_only=True)
            self.assertEqual([x["id"] for x in viral_dy["items"]], ["r1"])

    def test_douyin_public_normalizes_and_integrates_with_viral_threshold(self):
        fake_aweme = {
            "aweme_id": "7700112233",
            "desc": "厨房保鲜袋实测不串味",
            "author": {"nickname": "生活好物"},
            "statistics": {"digg_count": 62000, "comment_count": 1200, "share_count": 800, "collect_count": 3500},
            "video": {
                "duration": 24500,
                "play_addr": {"url_list": ["https://v26-web.douyinvod.com/playwm/abc.mp4"]},
                "cover": {"url_list": ["https://p26.douyinpic.com/cover.jpg"]},
            },
        }
        with patch.object(dp, "fetch_tab_feed", return_value=[dp._normalize_aweme(fake_aweme)]), \
             patch.object(dp, "fetch_hot_search", return_value=[]):
            res = dp.capture_public_douyin(keyword="保鲜袋", limit=10)
        self.assertEqual(res["videoCount"], 1)
        row = res["rows"][0]
        self.assertEqual(row["videoUrl"], "https://v26-web.douyinvod.com/play/abc.mp4")
        self.assertEqual(row["duration"], 24.5)
        self.assertTrue(hr.evaluate_viral(row)[0])

    def test_extract_dom_metrics_parses_wan_cost(self):
        m = bs._extract_dom_metrics("都市银发 10 w+ 消耗 16.93 % 点击率")
        self.assertEqual(m.get("qcCost"), "100000")
        self.assertEqual(m.get("heat"), "100000")
        self.assertTrue(hr.evaluate_viral(m)[0])

    def test_capture_date_and_has_video_filters(self):
        class _MemDateStore:
            def list_items(self, col):
                if col == "cloud_assets":
                    return []
                return [
                    {"id": "d1", "title": "今日带视频", "platform": "douyin", "qcCost": 10000, "videoUrl": "https://cdn.example.com/a.mp4", "importedAt": "2026-12-23T03:50:00+08:00"},
                    {"id": "d2", "title": "今日无视频", "platform": "douyin", "qcCost": 10000, "videoUrl": "", "importedAt": "2026-12-23T03:50:00+08:00"},
                    {"id": "d3", "title": "昨日带视频", "platform": "douyin", "qcCost": 10000, "videoUrl": "https://cdn.example.com/b.mp4", "importedAt": "2026-12-22T12:00:00+08:00"},
                ]

        with patch.object(hr, "store", _MemDateStore()):
            today_vid = hr.list_radar(platform="douyin", capture_date="2026-12-23", has_video=True)
            self.assertEqual([x["id"] for x in today_vid["items"]], ["d1"])
            today_all = hr.list_radar(platform="douyin", capture_date="2026-12-23", has_video=False)
            self.assertEqual([x["id"] for x in today_all["items"]], ["d1", "d2"])

    def test_headless_default_and_headed_only_for_login(self):
        # 默认启动为无头模式
        with patch.object(bs.browser_cdp, "port_open", return_value=False), \
             patch.object(bs.browser_cdp, "_chrome_candidates", return_value=["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]), \
             patch.object(bs.browser_cdp.Path, "exists", return_value=True), \
             patch.object(bs.browser_cdp.subprocess, "Popen") as popen_mock:
            # 模拟等待端口就绪超时前即返回：第二次 port_open 返回 True
            with patch.object(bs.browser_cdp, "port_open", side_effect=[False, True]):
                res = bs.ensure()
        self.assertTrue(res["headless"])
        self.assertIn("--headless=new", popen_mock.call_args[0][0])

        # login_all 强制有头模式
        with patch.object(bs.browser_cdp, "ensure_browser") as ens_mock, \
             patch.object(bs.browser_cdp, "open_tab"):
            bs.login_all(free_only=True)
        ens_mock.assert_called_once_with(headless=False)

    def test_purge_unsaved_radar_and_supplement_link(self):
        class _PurgeStore:
            def __init__(self):
                self.radar = {
                    "r_saved": {"id": "r_saved", "title": "已保存素材", "sourceKey": "k_saved"},
                    "r_unsaved": {"id": "r_unsaved", "title": "未保存旧素材", "sourceKey": "k_unsaved"},
                }
                self.cloud = {
                    "cv_1": {"id": "cv_1", "title": "已保存素材", "sourceKey": "k_saved"},
                }

            def list_items(self, col):
                return list((self.radar if col == "hot_radar" else self.cloud).values())

            def get_item(self, col, iid):
                return (self.radar if col == "hot_radar" else self.cloud).get(iid)

            def delete_item(self, col, iid):
                if col == "hot_radar":
                    self.radar.pop(iid, None)

            def upsert_item(self, col, item, prefix=""):
                if col == "hot_radar":
                    self.radar[item["id"]] = item
                    return item
                return item

        mem = _PurgeStore()
        with patch.object(hr, "store", mem):
            removed = hr.purge_unsaved_radar()
            self.assertEqual(removed, 1)
            self.assertEqual(list(mem.radar.keys()), ["r_saved"])
            updated = hr.supplement_video_link("r_saved", "https://cdn.example.com/new.mp4")
            self.assertEqual(updated["videoUrl"], "https://cdn.example.com/new.mp4")


if __name__ == "__main__":
    unittest.main()
