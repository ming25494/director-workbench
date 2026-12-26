"""Small stdlib-only Chrome DevTools Protocol client for the local browser.

Adds on top of the basic single-command client:
  * port_open() / browser_status() -- 4-state browser readiness detection
  * ensure_browser() -- one-click launch of a persistent debugging Chrome
  * CDPSession -- persistent connection with event collection (Network interception)
  * capture_network_responses() -- read real ranking XHR/Fetch JSON bodies
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_PROFILE_DIR = _PROJECT_ROOT / "data" / "chrome_radar_profile"


def _port() -> int:
    try:
        return max(1, min(65535, int(os.environ.get("WORKBENCH_CDP_PORT", "9222"))))
    except ValueError:
        return 9222


def _http_json(path: str, method: str = "GET") -> Any:
    # Chrome 159+ binds its DevTools HTTP endpoint to localhost only; a request
    # to 127.0.0.1 returns 404. Try localhost first, then fall back to 127.0.0.1
    # for older builds that listen on the IPv4 literal.
    last_error = None
    for host in ("localhost", "127.0.0.1"):
        try:
            req = urllib.request.Request("http://%s:%d%s" % (host, _port(), path), method=method)
            with urllib.request.urlopen(req, timeout=3) as response:
                raw = response.read(2 * 1024 * 1024)
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception as exc:
            last_error = exc
    raise last_error


def port_open() -> bool:
    try:
        _http_json("/json/version")
        return True
    except Exception:
        return False


def browser_status() -> dict:
    """Cheap readiness probe that never launches anything."""
    available = port_open()
    return {
        "ok": True,
        "available": available,
        "port": _port(),
        "profile": str(_PROFILE_DIR),
        "message": "调试浏览器已就绪" if available else "调试浏览器未启动（端口 %d 未监听）" % _port(),
    }


def _chrome_candidates() -> list[str]:
    override = os.environ.get("WORKBENCH_CHROME_PATH")
    if override:
        return [override]
    if sys.platform == "darwin":
        return [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ]
    if sys.platform == "win32":
        return [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            "chrome",
        ]
    return ["google-chrome", "chromium", "chromium-browser", "google-chrome-stable"]


def is_headless() -> bool:
    """Return True if the currently running debugging browser is headless."""
    if not port_open():
        return False
    try:
        ver = _http_json("/json/version")
        return "headless" in str(ver.get("User-Agent") or "").lower()
    except Exception:
        return False


def close_browser() -> None:
    """Gracefully close the debugging browser via CDP if running."""
    if not port_open():
        return
    try:
        ver = _http_json("/json/version")
        ws_url = str(ver.get("webSocketDebuggerUrl") or "")
        if ws_url:
            ws = _WebSocket(ws_url, timeout=3.0)
            try:
                ws.send({"id": 1, "method": "Browser.close"})
            finally:
                ws.close()
    except Exception:
        pass
    for _ in range(20):
        if not port_open():
            break
        time.sleep(0.15)


def ensure_browser(url: str | None = None, headless: bool = True) -> dict:
    """Start a persistent debugging Chrome if the port is not listening yet.

    Defaults to headless (--headless=new) for background capture; pass headless=False
    when user interaction / QR login is needed (switching from headless if needed).
    """
    if port_open():
        if not headless and is_headless():
            close_browser()
        else:
            return {"ok": True, "started": False, "headless": is_headless(), "port": _port(), "profile": str(_PROFILE_DIR), "message": "调试浏览器已在运行"}
    exe = None
    for candidate in _chrome_candidates():
        if Path(candidate).exists() or shutil.which(candidate):
            exe = candidate
            break
    if not exe:
        raise RuntimeError("未找到本机 Chrome/Chromium，请安装或设置 WORKBENCH_CHROME_PATH 指定浏览器路径")
    _PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    args = [
        exe,
        "--remote-debugging-port=%d" % _port(),
        "--user-data-dir=%s" % _PROFILE_DIR,
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
    ]
    if headless:
        args.append("--headless=new")
    if url:
        args.append(url)
    try:
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise RuntimeError("启动浏览器失败：%s" % exc)
    for _ in range(60):
        if port_open():
            return {"ok": True, "started": True, "headless": headless, "port": _port(), "profile": str(_PROFILE_DIR), "message": ("无头抓取浏览器已启动" if headless else "有头浏览器已启动，请在窗口扫码登录")}
        time.sleep(0.25)
    raise RuntimeError("浏览器已启动但调试端口 %d 在 15 秒内未就绪" % _port())


def cookie_hosts() -> set[str]:
    """读取持久化 profile 里 Cookie 的域名（只读），用于判断某平台登录态是否已记住。"""
    hosts: set[str] = set()
    cookie_db = _PROFILE_DIR / "Default" / "Cookies"
    if not cookie_db.is_file():
        return hosts
    try:
        import sqlite3
        conn = sqlite3.connect("file:%s?mode=ro" % cookie_db.as_posix(), uri=True, timeout=2)
        try:
            for (host,) in conn.execute("SELECT DISTINCT host_key FROM cookies"):
                hosts.add(str(host).lower().lstrip("."))
        finally:
            conn.close()
    except Exception:
        pass
    return hosts


def cookie_updated_at() -> str:
    cookie_db = _PROFILE_DIR / "Default" / "Cookies"
    if not cookie_db.is_file():
        return ""
    import datetime
    return datetime.datetime.fromtimestamp(cookie_db.stat().st_mtime).isoformat(timespec="seconds")


def list_targets() -> list[dict]:
    rows = _http_json("/json/list")
    return [x for x in rows if isinstance(x, dict) and x.get("type") == "page"] if isinstance(rows, list) else []


# Every official/third-party ranking entry the workbench can open. Kept here (and
# mirrored in browser_sources.PROVIDERS) so open_tab() no longer hardcodes two hosts.
_ALLOWED_URLS = (
    "https://www.douyin.com/",
    "https://qianchuan.jinritemai.com/",
    "https://www.kaogujia.com/",
    "https://www.chanmama.com/",
)


def open_tab(url: str) -> dict:
    url = str(url or "").strip()
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("只允许打开 http(s):// 开头的有效网址")
    target = _http_json("/json/new?" + urllib.parse.quote(url, safe=":/?=&%#"), "PUT")
    wait_ready(target, timeout=5.0)
    return target


def wait_ready(target: dict, timeout: float = 6.0) -> bool:
    """Wait briefly until a newly opened tab leaves about:blank and finishes initial load."""
    ws_url = str(target.get("webSocketDebuggerUrl") or "")
    if not ws_url:
        return False
    deadline = time.time() + max(0.5, float(timeout))
    while time.time() < deadline:
        try:
            state = evaluate(
                target,
                "({href: location.href, ready: document.readyState})",
                timeout=2.0,
            )
            if isinstance(state, dict) and state.get("href") and state.get("href") != "about:blank":
                if state.get("ready") in ("interactive", "complete"):
                    return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


class _WebSocket:
    def __init__(self, ws_url: str, timeout: float = 5.0):
        parsed = urllib.parse.urlsplit(ws_url)
        if parsed.scheme != "ws" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("CDP WebSocket 地址不属于本机")
        port = parsed.port or 80
        self.sock = socket.create_connection((parsed.hostname, port), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = parsed.path + (("?" + parsed.query) if parsed.query else "")
        request = (
            "GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
        ) % (path, parsed.hostname, port, key)
        self.sock.sendall(request.encode("ascii"))
        headers = bytearray()
        while b"\r\n\r\n" not in headers:
            part = self.sock.recv(4096)
            if not part:
                raise ConnectionError("CDP WebSocket 握手中断")
            headers.extend(part)
            if len(headers) > 16384:
                raise ConnectionError("CDP WebSocket 握手头过长")
        head = bytes(headers).split(b"\r\n", 1)[0]
        if b" 101 " not in head:
            raise ConnectionError("CDP WebSocket 握手失败：" + head.decode("latin1", "replace"))
        expected = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        if expected.lower() not in bytes(headers).lower():
            raise ConnectionError("CDP WebSocket 握手校验失败")
        leftover = bytes(headers).split(b"\r\n\r\n", 1)[1]
        self.pending = bytearray(leftover)

    def _read(self, size: int) -> bytes:
        while len(self.pending) < size:
            chunk = self.sock.recv(max(4096, size - len(self.pending)))
            if not chunk:
                raise ConnectionError("CDP WebSocket 已关闭")
            self.pending.extend(chunk)
        result = bytes(self.pending[:size])
        del self.pending[:size]
        return result

    def send(self, value: dict) -> None:
        payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
        mask = os.urandom(4)
        length = len(payload)
        header = bytearray((0x81, 0x80 | min(length, 125)))
        if length >= 126 and length <= 65535:
            header[1] = 0x80 | 126
            header.extend(struct.pack("!H", length))
        elif length > 65535:
            header[1] = 0x80 | 127
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        header.extend(bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        self.sock.sendall(header)

    def recv(self) -> dict:
        parts = bytearray()
        while True:
            first, second = self._read(2)
            opcode = first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read(8))[0]
            mask = self._read(4) if second & 0x80 else b""
            data = self._read(length)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 8:
                raise ConnectionError("CDP WebSocket 已关闭")
            if opcode == 9:
                self._send_control(10, data)
                continue
            if opcode in (1, 2, 0):
                parts.extend(data)
            if first & 0x80:
                if opcode == 1 or parts:
                    try:
                        value = json.loads(parts.decode("utf-8"))
                        if isinstance(value, dict):
                            return value
                    finally:
                        parts.clear()

    def _send_control(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        header = bytes((0x80 | opcode, 0x80 | len(payload))) + mask
        self.sock.sendall(header + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def call(target: dict, method: str, params: dict | None = None, timeout: float = 8.0) -> dict:
    ws = _WebSocket(str(target.get("webSocketDebuggerUrl") or ""), timeout)
    try:
        ws.send({"id": 1, "method": method, "params": params or {}})
        while True:
            message = ws.recv()
            if message.get("id") == 1:
                if message.get("error"):
                    raise RuntimeError(str(message["error"].get("message") or "CDP 调用失败"))
                return message.get("result") or {}
    finally:
        ws.close()


def evaluate(target: dict, expression: str, timeout: float = 10.0) -> Any:
    ws = _WebSocket(str(target.get("webSocketDebuggerUrl") or ""), timeout)
    try:
        ws.send({"id": 1, "method": "Runtime.evaluate", "params": {"expression": expression, "awaitPromise": True, "returnByValue": True, "userGesture": True}})
        while True:
            message = ws.recv()
            if message.get("id") != 1:
                continue
            if message.get("error"):
                raise RuntimeError(str(message["error"].get("message") or "脚本执行失败"))
            result = (message.get("result") or {}).get("result") or {}
            if result.get("exceptionDetails"):
                raise RuntimeError(str(result["exceptionDetails"].get("text") or "页面脚本执行失败"))
            return result.get("value")
    finally:
        ws.close()


class CDPSession:
    """Persistent CDP connection that buffers asynchronous events.

    Used to intercept the real ranking XHR/Fetch responses instead of scraping DOM.
    """

    def __init__(self, target: dict, timeout: float = 6.0):
        self.ws = _WebSocket(str(target.get("webSocketDebuggerUrl") or ""), timeout)
        self._timeout = timeout
        self._id = 0
        self.events: list[dict] = []

    def send(self, method: str, params: dict | None = None) -> int:
        self._id += 1
        self.ws.send({"id": self._id, "method": method, "params": params or {}})
        return self._id

    def pump(self, timeout: float | None = None) -> dict | None:
        """Read one message; buffer events, return commands. None on socket timeout."""
        if timeout is not None:
            self.ws.sock.settimeout(timeout)
        try:
            message = self.ws.recv()
        except socket.timeout:
            return None
        except ConnectionError:
            return None
        finally:
            self.ws.sock.settimeout(self._timeout)
        if "method" in message:
            self.events.append(message)
        return message

    def request(self, method: str, params: dict | None = None, timeout: float = 6.0) -> dict:
        mid = self.send(method, params)
        deadline = time.time() + timeout
        while time.time() < deadline:
            message = self.pump(max(0.1, deadline - time.time()))
            if message and message.get("id") == mid:
                if message.get("error"):
                    raise RuntimeError(str(message["error"].get("message") or "CDP 调用失败"))
                return message.get("result") or {}
        raise TimeoutError("CDP 调用超时：%s" % method)

    def close(self) -> None:
        self.ws.close()


def capture_network_responses(
    target: dict,
    on_event,
    trigger: str = "reload",
    wait_seconds: float = 12.0,
    scroll_steps: int = 0,
    action_js: str | None = None,
) -> list[Any]:
    """Enable Network, fire a trigger/action, collect response bodies matched by on_event.

    on_event(event) -> requestId(s) to capture, or None. Fetches body as soon as
    Network.loadingFinished arrives (and sweeps any remaining matched IDs at the end).
    """
    session = CDPSession(target, timeout=max(4.0, wait_seconds / 2))
    bodies: list[Any] = []
    try:
        session.request("Network.enable", {"maxTotalBufferSize": 16 * 1024 * 1024, "maxResourceBufferSize": 8 * 1024 * 1024})
        session.request("Page.enable")
        if action_js:
            session.send("Runtime.evaluate", {"expression": action_js, "awaitPromise": True, "userGesture": True})
        elif trigger == "reload":
            session.send("Page.reload", {"ignoreCache": True})
        deadline = time.time() + wait_seconds
        matched: set[str] = set()
        fetched: set[str] = set()
        last_scroll = 0.0
        scrolled = 0

        def _try_fetch(rid: str) -> None:
            if rid in fetched:
                return
            fetched.add(rid)
            try:
                result = session.request("Network.getResponseBody", {"requestId": rid}, timeout=4.0)
                raw = result.get("body") or ""
                if result.get("base64Encoded"):
                    raw = base64.b64decode(raw).decode("utf-8", "replace")
                if not raw:
                    return
                data = json.loads(raw)
                bodies.append(data)
            except Exception:
                pass

        while time.time() < deadline:
            message = session.pump(max(0.2, min(0.8, deadline - time.time())))
            if message:
                method = message.get("method")
                if method == "Network.responseReceived":
                    event = message.get("params") or {}
                    try:
                        wanted = on_event(event)
                    except Exception:
                        wanted = None
                    if wanted:
                        for rid in (wanted if isinstance(wanted, (list, tuple, set)) else [wanted]):
                            matched.add(str(rid))
                elif method == "Network.loadingFinished":
                    rid = str((message.get("params") or {}).get("requestId") or "")
                    if rid and rid in matched:
                        _try_fetch(rid)
            if scroll_steps and scrolled < scroll_steps and time.time() - last_scroll >= 1.5:
                try:
                    session.send("Runtime.evaluate", {"expression": "window.scrollBy(0, Math.max(600, window.innerHeight || 800))"})
                except Exception:
                    pass
                scrolled += 1
                last_scroll = time.time()
        for rid in list(matched - fetched):
            _try_fetch(rid)
    finally:
        session.close()
    return bodies
