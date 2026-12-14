"""全局 AI 客户端（双协议：Chat Completions + Codex Responses API 流式/非流式 + 多模态看图）。"""
from __future__ import annotations

import base64
import json
import os
import struct
import time
import urllib.error
import urllib.request
import zlib
from typing import Any

from .config import VLM_BRIDGE_FILE
from .store import now_iso, store


def _make_tiny_png_data_url() -> str:
    """动态生成 16x16 纯红 PNG，用于真实测试多模态看图能力。"""
    w, h = 16, 16
    raw = b"".join(b"\x00" + b"\xff\x20\x20" * w for _ in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def sync_vlm_bridge(settings: dict | None = None) -> dict:
    """将全局 AI 配置热同步到 8766 VLM 桥接文件（仅本机 0600 权限可读）。"""
    s = settings or store.get_settings()
    enabled = bool(s.get("syncToReaVlm", True)) and bool(s.get("aiBaseUrl") and s.get("aiApiKey") and s.get("aiModel"))
    payload = {
        "enabled": enabled,
        "REA_VLM_BASE_URL": str(s.get("aiBaseUrl") or "").strip() if enabled else "",
        "REA_VLM_API_KEY": str(s.get("aiApiKey") or "").strip() if enabled else "",
        "REA_VLM_MODEL": str(s.get("aiModel") or "").strip() if enabled else "",
        "aiWireApi": str(s.get("aiWireApi") or "responses"),
        "updatedAt": now_iso(),
    }
    VLM_BRIDGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = VLM_BRIDGE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, VLM_BRIDGE_FILE)
    return {"synced": enabled, "model": payload["REA_VLM_MODEL"], "wireApi": payload["aiWireApi"]}


def resolve_ai_config(override: dict | None = None, prefer_text_model: bool = False) -> tuple[str, str, str, str]:
    s = store.get_settings()
    ov = override or {}
    base_url = str(ov.get("aiBaseUrl") or s.get("aiBaseUrl") or "").strip().rstrip("/")
    api_key = str(ov.get("aiApiKey") or s.get("aiApiKey") or "").strip()
    primary_model = str(ov.get("aiModel") or s.get("aiModel") or "").strip()
    text_model = str(ov.get("textModel") or s.get("textModel") or "").strip()
    wire_api = str(ov.get("aiWireApi") or s.get("aiWireApi") or "responses").strip()
    if wire_api not in ("responses", "chat_completions", "auto"):
        wire_api = "auto"
    model = (text_model or primary_model) if prefer_text_model else primary_model
    return base_url, api_key, model, wire_api


def fetch_remote_models(override: dict | None = None) -> tuple[bool, list[str] | str]:
    base_url, api_key, _, _ = resolve_ai_config(override)
    if not (base_url and api_key):
        return False, "请先填写 Base URL 和 API Key"
    clean_base = base_url
    for suf in ("/chat/completions", "/responses"):
        if clean_base.endswith(suf):
            clean_base = clean_base[: -len(suf)]
    candidates = [clean_base.rstrip("/") + "/models"]
    if not clean_base.rstrip("/").endswith("/v1"):
        candidates.append(clean_base.rstrip("/") + "/v1/models")

    last_err = ""
    for endpoint in candidates:
        req = urllib.request.Request(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            raw_list = data.get("data") if isinstance(data, dict) else data
            if isinstance(raw_list, list):
                ids = sorted({str(m.get("id") or m) for m in raw_list if (isinstance(m, dict) and m.get("id")) or isinstance(m, str)})
                return True, ids[:120]
        except urllib.error.HTTPError as err:
            last_err = f"HTTP {err.code}: {err.read().decode('utf-8', errors='replace')[:160]}"
        except Exception as exc:
            last_err = str(exc)
    return False, f"拉取模型失败（部分 Codex 中转不开放 /models，可直接手动填模型名如 gpt-6.1-sol）：{last_err}"


def _extract_responses_json_text(obj: dict) -> str:
    if not isinstance(obj, dict):
        return ""
    if isinstance(obj.get("output_text"), str) and obj["output_text"].strip():
        return obj["output_text"].strip()
    parts: list[str] = []
    for item in obj.get("output") or []:
        if not isinstance(item, dict):
            continue
        for c in item.get("content") or []:
            if isinstance(c, dict) and c.get("type") in ("output_text", "text") and c.get("text"):
                parts.append(str(c["text"]))
    return "".join(parts).strip()


def _parse_responses_body(raw_text: str, content_type: str) -> str:
    """兼容 Codex /responses 的 SSE 流式响应与普通 JSON 响应。"""
    text = raw_text.strip()
    if "text/event-stream" in (content_type or "").lower() or text.startswith("event:") or text.startswith("data:"):
        deltas: list[str] = []
        completed_text = ""
        for line in raw_text.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                ev = json.loads(payload)
            except Exception:
                continue
            ev_type = str(ev.get("type") or "")
            if ev_type == "response.output_text.delta" and isinstance(ev.get("delta"), str):
                deltas.append(ev["delta"])
            elif ev_type == "response.output_text.done" and not deltas and isinstance(ev.get("text"), str):
                completed_text = ev["text"]
            elif ev_type == "response.completed" and isinstance(ev.get("response"), dict):
                ct = _extract_responses_json_text(ev["response"])
                if ct:
                    completed_text = ct
            elif ev_type == "error":
                msg = (ev.get("error") or {}).get("message") or str(ev)
                raise RuntimeError(f"Responses SSE 错误: {msg}")
        return ("".join(deltas) or completed_text).strip()

    obj = json.loads(text)
    return _extract_responses_json_text(obj)


def _call_responses_api(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_parts: list[dict],
    timeout: int = 120,
    max_tokens: int | None = None,
) -> tuple[bool, str, int]:
    """调用 Codex 兼容的 OpenAI Responses API（/responses，默认 stream=true 适配 Codex 中转）。"""
    endpoint = base_url if base_url.endswith("/responses") else base_url.rstrip("/") + "/responses"
    # 把统一内容块转为 Responses API 的 input_text / input_image
    input_content: list[dict] = []
    for p in user_parts:
        ptype = p.get("type")
        if ptype == "text":
            input_content.append({"type": "input_text", "text": str(p.get("text") or "")})
        elif ptype == "image_url":
            url_val = p.get("image_url")
            url_str = url_val.get("url") if isinstance(url_val, dict) else str(url_val or "")
            if url_str:
                input_content.append({"type": "input_image", "image_url": url_str})

    body: dict[str, Any] = {
        "model": model,
        "instructions": system_prompt or "You are a helpful assistant.",
        "input": [{"role": "user", "content": input_content}],
        "store": False,
        "stream": True,
    }
    if max_tokens:
        body["max_output_tokens"] = max_tokens

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "codex-cli/0.177.1",
        },
        method="POST",
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read().decode("utf-8", errors="replace")
        ms = int((time.time() - t0) * 1000)
        parsed = _parse_responses_body(raw, ctype)
        if not parsed:
            return False, f"Responses 接口返回空内容（Content-Type: {ctype}）", ms
        return True, parsed, ms
    except urllib.error.HTTPError as err:
        ms = int((time.time() - t0) * 1000)
        return False, f"HTTP {err.code}: {err.read().decode('utf-8', errors='replace')[:240]}", ms
    except Exception as exc:
        ms = int((time.time() - t0) * 1000)
        return False, str(exc), ms


def _call_chat_completions_api(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_parts: list[dict],
    timeout: int = 120,
    temperature: float = 0.4,
    max_tokens: int | None = None,
) -> tuple[bool, str, int]:
    """调用标准 OpenAI Chat Completions API（/chat/completions）。"""
    endpoint = base_url if base_url.endswith("/chat/completions") else base_url.rstrip("/") + "/chat/completions"
    has_image = any(p.get("type") == "image_url" for p in user_parts)
    user_content: Any = user_parts if has_image else "\n".join(str(p.get("text") or "") for p in user_parts)

    messages: list[dict] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_content})

    body: dict[str, Any] = {"model": model, "temperature": temperature, "messages": messages}
    if max_tokens:
        body["max_tokens"] = max_tokens

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            res = json.loads(resp.read().decode("utf-8", errors="replace"))
        ms = int((time.time() - t0) * 1000)
        text = (((res.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
        if not str(text).strip():
            return False, "Chat Completions 接口返回空内容", ms
        return True, str(text).strip(), ms
    except urllib.error.HTTPError as err:
        ms = int((time.time() - t0) * 1000)
        return False, f"HTTP {err.code}: {err.read().decode('utf-8', errors='replace')[:240]}", ms
    except Exception as exc:
        ms = int((time.time() - t0) * 1000)
        return False, str(exc), ms


def call_llm(
    system_prompt: str,
    user_parts: list[dict],
    *,
    override: dict | None = None,
    prefer_text_model: bool = False,
    timeout: int = 120,
    temperature: float = 0.4,
    max_tokens: int | None = None,
) -> tuple[bool, str, dict]:
    """全局统一 LLM 调用入口：自动按配置的协议（responses / chat_completions / auto）发请求。"""
    base_url, api_key, model, wire_api = resolve_ai_config(override, prefer_text_model=prefer_text_model)
    if not (base_url and api_key and model):
        return False, "尚未配置全局 API：请在左侧「🔑 API 配置中心」填写 Base URL、API Key 与模型名", {"wireApi": wire_api}

    if wire_api == "responses":
        ok, text, ms = _call_responses_api(base_url, api_key, model, system_prompt, user_parts, timeout=timeout, max_tokens=max_tokens)
        return ok, text, {"wireApi": "responses", "model": model, "latencyMs": ms}

    if wire_api == "chat_completions":
        ok, text, ms = _call_chat_completions_api(
            base_url, api_key, model, system_prompt, user_parts, timeout=timeout, temperature=temperature, max_tokens=max_tokens
        )
        return ok, text, {"wireApi": "chat_completions", "model": model, "latencyMs": ms}

    # auto：优先按 URL 特征选，失败自动尝试另一种协议
    prefer_resp = ("openminds.one" in base_url) or ("/codex" in base_url) or base_url.endswith("/responses")
    order = ("responses", "chat_completions") if prefer_resp else ("chat_completions", "responses")
    last_err = ""
    last_ms = 0
    for proto in order:
        if proto == "responses":
            ok, text, ms = _call_responses_api(base_url, api_key, model, system_prompt, user_parts, timeout=timeout, max_tokens=max_tokens)
        else:
            ok, text, ms = _call_chat_completions_api(
                base_url, api_key, model, system_prompt, user_parts, timeout=timeout, temperature=temperature, max_tokens=max_tokens
            )
        if ok:
            return True, text, {"wireApi": proto, "model": model, "latencyMs": ms}
        last_err, last_ms = f"[{proto}] {text}", ms
    return False, last_err, {"wireApi": "auto", "model": model, "latencyMs": last_ms}


def test_ai_connection(override: dict | None = None, test_vision: bool = True) -> dict[str, Any]:
    """实测文本对话 + 多模态看图连通性（同时兼容 Codex /responses 与 /chat/completions）。"""
    t_ok, t_msg, t_meta = call_llm(
        "只回复 OK。",
        [{"type": "text", "text": "只回复 OK"}],
        override=override,
        timeout=30,
        temperature=0,
        max_tokens=40,
    )
    out: dict[str, Any] = {
        "ok": t_ok,
        "model": t_meta.get("model", ""),
        "wireApi": t_meta.get("wireApi", ""),
        "text": {"ok": t_ok, "reply": t_msg[:140], "latencyMs": t_meta.get("latencyMs", 0)},
        "vision": None,
    }
    if t_ok and test_vision:
        v_ok, v_msg, v_meta = call_llm(
            "简洁回答。",
            [
                {"type": "text", "text": "这张纯色图是什么颜色？只回复一个词。"},
                {"type": "image_url", "image_url": {"url": _make_tiny_png_data_url()}},
            ],
            override=override,
            timeout=35,
            temperature=0,
            max_tokens=40,
        )
        out["vision"] = {"ok": v_ok, "reply": v_msg[:140], "latencyMs": v_meta.get("latencyMs", 0)}
    return out


def resolve_image_config(override: dict | None = None) -> tuple[str, str, str, str, str]:
    """返回 (base_url, api_key, model, wire_api, aspect)。"""
    s = store.get_settings()
    ov = override or {}
    base_url = str(ov.get("imgBaseUrl") or s.get("imgBaseUrl") or "").strip().rstrip("/")
    api_key = str(ov.get("imgApiKey") or s.get("imgApiKey") or "").strip()
    model = str(ov.get("imgModel") or s.get("imgModel") or "").strip()
    wire_api = str(ov.get("imgWireApi") or s.get("imgWireApi") or "gemini_native").strip()
    aspect = str(ov.get("imgAspect") or s.get("imgAspect") or "9:16").strip()
    return base_url, api_key, model, wire_api, aspect


def generate_image(
    prompt: str,
    *,
    aspect: str = "",
    override: dict | None = None,
    timeout: int = 90,
    reference_images: list[tuple[str, bytes]] | None = None,
) -> tuple[bool, bytes | str, dict]:
    """统一生图接口：支持 Gemini / Nano Banana 原生 (:generateContent) 与 OpenAI 兼容 (/images/generations)。"""
    base_url, api_key, model, wire_api, default_aspect = resolve_image_config(override)
    use_aspect = aspect or default_aspect or "9:16"
    meta = {"wireApi": wire_api, "model": model, "aspect": use_aspect, "latencyMs": 0}
    if not (base_url and api_key and model):
        return False, "尚未配置生图模型 API：请先在左侧「API 配置 → 生图模型配置」填写 Base URL / Key / Model", meta

    references = reference_images or []
    t0 = time.monotonic()
    if wire_api == "gemini_native":
        url = f"{base_url}/v1beta/models/{urllib.parse.quote(model, safe='')}:generateContent?key={urllib.parse.quote(api_key, safe='')}"
        payload = {
            "contents": [{"parts": [{"text": f"{prompt}\n\nAspect ratio: {use_aspect}."}] + [{"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode("ascii")}} for mime, raw in references]}],
            "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "director-workbench/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            meta["latencyMs"] = int((time.monotonic() - t0) * 1000)
            for cand in data.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if isinstance(inline, dict) and inline.get("data"):
                        return True, base64.b64decode(inline["data"]), meta
            return False, f"Gemini 未返回图片数据：{json.dumps(data, ensure_ascii=False)[:220]}", meta
        except urllib.error.HTTPError as exc:
            meta["latencyMs"] = int((time.monotonic() - t0) * 1000)
            return False, f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:240]}", meta
        except Exception as exc:
            meta["latencyMs"] = int((time.monotonic() - t0) * 1000)
            return False, f"连接失败: {exc}", meta

    # OpenAI /images/generations 兼容
    size_map = {"9:16": "1024x1536", "16:9": "1536x1024", "1:1": "1024x1024"}
    url = base_url if base_url.endswith("/images/generations") else f"{base_url}/images/generations"
    payload = {
        "model": model,
        "prompt": prompt,
        "size": size_map.get(use_aspect, "1024x1024"),
        "n": 1,
    }
    request_data = json.dumps(payload).encode("utf-8")
    content_type = "application/json"
    if references:
        import uuid
        boundary = "director_" + uuid.uuid4().hex
        parts = []
        for key, value in payload.items():
            parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n').encode())
        for index, (mime, raw) in enumerate(references):
            ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}.get(mime, "png")
            field = "image[]" if len(references) > 1 else "image"
            parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="ref_{index}.{ext}"\r\nContent-Type: {mime}\r\n\r\n').encode() + raw + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        request_data = b"".join(parts)
        content_type = "multipart/form-data; boundary=" + boundary
        url = url.removesuffix("/images/generations") + "/images/edits"
    req = urllib.request.Request(
        url,
        data=request_data,
        headers={
            "Content-Type": content_type,
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "director-workbench/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        meta["latencyMs"] = int((time.monotonic() - t0) * 1000)
        first = (data.get("data") or [None])[0] or {}
        if first.get("b64_json"):
            return True, base64.b64decode(first["b64_json"]), meta
        if first.get("url"):
            with urllib.request.urlopen(first["url"], timeout=45) as img_resp:
                return True, img_resp.read(), meta
        return False, f"接口未返回图片：{json.dumps(data, ensure_ascii=False)[:220]}", meta
    except urllib.error.HTTPError as exc:
        meta["latencyMs"] = int((time.monotonic() - t0) * 1000)
        return False, f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:240]}", meta
    except Exception as exc:
        meta["latencyMs"] = int((time.monotonic() - t0) * 1000)
        return False, f"连接失败: {exc}", meta


def test_image_api_connection(override: dict | None = None) -> dict:
    ok, res, meta = generate_image("A minimal clean studio icon of a red apple on white background", aspect="1:1", override=override, timeout=45)
    return {
        "ok": ok,
        "wireApi": meta.get("wireApi"),
        "model": meta.get("model"),
        "latencyMs": meta.get("latencyMs", 0),
        "bytes": len(res) if ok and isinstance(res, (bytes, bytearray)) else 0,
        "error": "" if ok else str(res),
    }
