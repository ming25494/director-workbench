"""LibTV 画布同步：结构化 brief、依赖排序、消息组装与上传协议测试。"""
import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from backend import libtv_sync as lt


class LibTvSyncTests(unittest.TestCase):
    def setUp(self):
        self.canvas = {
            "id": "cvs_test",
            "name": "铝箔锁鲜袋 · 爆款升级",
            "nodes": [
                {"id": "n_video", "type": "video", "title": "第 2 镜 · 视频", "prompt": "倒立甩水不漏", "outputUrl": "/api/generated-video/v.mp4", "upstream": []},
                {"id": "n_char", "type": "character", "title": "媳妇", "prompt": "居家短发", "referenceUrl": "/api/generated-image/c.png"},
                {"id": "n_img", "type": "image", "title": "第 2 镜 · 关键帧", "prompt": "手拿站立袋", "outputUrl": "/api/generated-image/i.png"},
                {"id": "n_src", "type": "source", "title": "源片", "sourceRef": "cr:abc"},
            ],
            "edges": [
                {"from": "n_char", "to": "n_img"},
                {"from": "n_img", "to": "n_video"},
                {"from": "n_src", "to": "n_img"},
            ],
        }

    def test_brief_orders_nodes_by_dependency(self):
        brief = lt.build_brief(self.canvas)
        self.assertEqual(brief["name"], "铝箔锁鲜袋 · 爆款升级")
        order = [s["id"] for s in brief["nodes"]]
        self.assertLess(order.index("n_char"), order.index("n_img"))
        self.assertLess(order.index("n_src"), order.index("n_img"))
        self.assertLess(order.index("n_img"), order.index("n_video"))
        self.assertEqual({s["typeName"] for s in brief["nodes"]}, {"内容来源", "人物资产", "AI 生图", "AI 生视频"})
        self.assertEqual([s["upstream"] for s in brief["nodes"] if s["id"] == "n_img"][0], ["n_char", "n_src"])
        self.assertEqual(len(brief["edges"]), 3)

    def test_message_replaces_media_with_uploaded_oss_urls(self):
        brief = lt.build_brief(self.canvas)
        uploaded = {
            "/api/generated-image/c.png": "https://oss.example/c.png",
            "/api/generated-video/v.mp4": "https://oss.example/v.mp4",
        }
        msg = lt.build_message(brief, uploaded)
        self.assertIn("铝箔锁鲜袋 · 爆款升级", msg)
        self.assertIn("https://oss.example/c.png", msg)
        self.assertIn("https://oss.example/v.mp4", msg)
        self.assertIn("提示词：手拿站立袋", msg)
        self.assertIn("连线依赖：", msg)

    def test_api_posts_bearer_and_parses_data(self):
        class Resp:
            def read(self):
                return json.dumps({"data": {"sessionId": "s1", "projectUuid": "p1"}}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch.object(lt.urllib.request, "urlopen", return_value=Resp()) as mock:
            data = lt._api(None, "POST", "/openapi/session", "KEY123", body={"message": "hello"})
        self.assertEqual(data["sessionId"], "s1")
        req = mock.call_args[0][0]
        self.assertEqual(req.get_header("Authorization"), "Bearer KEY123")
        self.assertEqual(json.loads(req.data.decode()), {"message": "hello"})

    def test_api_http_error_raises_libtv_error(self):
        err = urllib.error.HTTPError("https://im.liblib.tv/openapi/session", 401, "Unauthorized", {}, io.BytesIO(b'{"message":"token invalid"}'))
        with patch.object(lt.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(lt.LibTvError) as ctx:
                lt._api(None, "POST", "/openapi/session", "BAD")
        self.assertIn("401", str(ctx.exception))
        self.assertIn("token invalid", str(ctx.exception))

    def test_replication_manifest_preserves_coords_edges_and_unique_names(self):
        self.canvas["nodes"].append({"id": "n_dup", "type": "image", "title": "第 2 镜 · 关键帧", "prompt": "重名测试", "x": 900, "y": -120})
        self.canvas["edges"].append({"from": "n_img", "to": "n_dup"})
        self.canvas["groups"] = [{"id": "g1", "name": "镜头组", "nodeIds": ["n_img", "n_video"]}]
        m = lt.build_replication_manifest(self.canvas)
        names = [s["libtvName"] for s in m["nodes"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("第 2 镜 · 关键帧 #2", names)
        img = [s for s in m["nodes"] if s["id"] == "n_img"][0]
        self.assertEqual((img["x"], img["y"], img["libtvType"], img["aspect"]), (0, 0, "image", "9:16"))
        self.assertEqual([e["toName"] for e in m["edges"] if e["to"] == "n_video"], ["第 2 镜 · 视频"])
        self.assertEqual(m["groups"][0]["name"], "镜头组")

    def test_replication_message_is_exact_one_to_one(self):
        m = lt.build_replication_manifest(self.canvas)
        msg = lt.build_replication_message(m, {"/api/generated-image/i.png": "https://oss.example/i.png"})
        self.assertIn("1:1 复刻", msg)
        self.assertIn("提示词原文：手拿站立袋", msg)
        self.assertIn("坐标 (", msg)
        self.assertIn("连线（上游 → 下游）：", msg)
        self.assertIn("https://oss.example/i.png", msg)

    def test_replicate_via_cli_creates_project_nodes_edges(self):
        calls = []

        def fake_cli(*args, timeout=120):
            calls.append(list(args))
            if args[:2] == ("account", "info"):
                return "logged in"
            if args[:2] == ("project", "create"):
                return '{"uuid":"11111111-2222-3333-4444-555555555555"}'
            return '{"ok":true}'

        with patch.object(lt.shutil, "which", return_value="/usr/local/bin/libtv"), patch.object(lt, "_cli", side_effect=fake_cli), patch.object(lt, "_local_media", side_effect=FileNotFoundError("no local file")):
            result = lt.replicate_via_cli(lt.build_replication_manifest(self.canvas))
        self.assertEqual(result["mode"], "cli")
        self.assertEqual(result["nodesCreated"], 4)
        self.assertEqual(result["edgesCreated"], 3)
        self.assertEqual(result["projectUrl"], "https://www.liblib.tv/canvas?projectId=11111111-2222-3333-4444-555555555555")
        creates = [c for c in calls if tuple(c[:2]) == ("node", "create")]
        self.assertEqual(len(creates), 4)
        self.assertIn("--prompt", creates[0])
        self.assertTrue(any("--left" in c for c in calls if tuple(c[:1]) == ("node",) and "create" not in c))

    def test_sync_uploads_local_media_and_creates_session(self):
        calls = []

        class Resp:
            def __init__(self, payload):
                self.payload = payload

            def read(self):
                return json.dumps(self.payload).encode()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout=60):
            calls.append(req)
            if req.full_url.endswith("/openapi/upload"):
                return Resp({"data": {"url": "https://oss.example/uploaded.png"}})
            return Resp({"data": {"sessionId": "sess_1", "projectUuid": "proj_1"}})

        fake_file = lt.Path("/tmp/fake_asset.png")
        with patch.object(lt, "_local_media", return_value=fake_file), patch.object(lt.Path, "read_bytes", return_value=b"\x89PNG\r\n\x1a\n" + b"0" * 16), patch.object(lt.urllib.request, "urlopen", side_effect=fake_urlopen):
            result = lt.sync_canvas("KEY123", self.canvas)
        self.assertEqual(result["projectUrl"], "https://www.liblib.tv/canvas?projectId=proj_1")
        self.assertEqual(result["uploadedCount"], 3)
        self.assertTrue(any("/openapi/upload" in r.full_url for r in calls))
        session_req = [r for r in calls if r.full_url.endswith("/openapi/session")][0]
        self.assertIn("https://oss.example/uploaded.png", json.loads(session_req.data.decode())["message"])


if __name__ == "__main__":
    unittest.main()
