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
from .protocol_config import configured_request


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
    if wire_api not in ("responses", "chat_completions", "claude_messages", "gemini_native", "auto"):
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
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            },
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


def _read_all_with_deadline(resp, timeout: int, t0: float, chunk_size: int = 8192) -> bytes:
    """带整体 deadline 的分块读取，防止 SSE 流慢速吐字/keep-alive 导致无限挂起。

    urllib 的 urlopen(timeout=...) 只在 socket 单次 read 上生效，每次读到数据
    就重置计时；若中转服务保持连接却长时间不发有效内容，resp.read() 会一直阻塞。
    这里用整体 deadline 兜底：总耗时超过 timeout 即抛出 TimeoutError。
    """
    deadline = t0 + max(1, int(timeout))
    chunks: list[bytes] = []
    while True:
        if time.time() >= deadline:
            raise TimeoutError(f"整体读取超时（>{timeout}s）")
        chunk = resp.read(chunk_size)
        if not chunk:
            break
        chunks.append(chunk)
    return b"".join(chunks)


def _call_responses_api(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_parts: list[dict],
    timeout: int = 120,
    max_tokens: int | None = None,
    settings: dict | None = None,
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

    req = configured_request(kind='ai',key=api_key,settings=settings, url=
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
            raw = _read_all_with_deadline(resp, timeout, t0).decode("utf-8", errors="replace")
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
    settings: dict | None = None,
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

    req = configured_request(kind='ai',key=api_key,settings=settings, url=
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        },
        method="POST",
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            res = json.loads(_read_all_with_deadline(resp, timeout, t0).decode("utf-8", errors="replace"))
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



def _call_claude_messages_api(base_url,api_key,model,system_prompt,user_parts,timeout=120,max_tokens=1200,settings=None):
    t0=time.monotonic(); clean=base_url
    for suffix in ('/v1/messages','/messages'):
        if clean.endswith(suffix): clean=clean[:-len(suffix)]
    url=clean+('/messages' if clean.endswith('/v1') else '/v1/messages'); content=[]
    for part in user_parts:
        if part.get('type')=='text': content.append({'type':'text','text':str(part.get('text') or '')})
        elif part.get('type')=='image_url':
            raw=str((part.get('image_url') or {}).get('url') or '')
            if raw.startswith('data:') and ';base64,' in raw:
                header,b64=raw.split(';base64,',1); content.append({'type':'image','source':{'type':'base64','media_type':header[5:],'data':b64}})
            elif raw.startswith('https://'): content.append({'type':'image','source':{'type':'url','url':raw}})
    payload={'model':model,'max_tokens':int(max_tokens or 1200),'system':system_prompt,'messages':[{'role':'user','content':content}]}
    req=configured_request(url,kind='ai',key=api_key,settings=settings,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','x-api-key':api_key,'anthropic-version':'2023-06-01'},method='POST')
    try:
        with urllib.request.urlopen(req,timeout=timeout) as resp: data=json.loads(resp.read().decode())
        text='\n'.join(str(x.get('text') or '') for x in data.get('content',[]) if x.get('type')=='text')
        return bool(text),text or 'Claude returned no text',int((time.monotonic()-t0)*1000)
    except Exception as exc: return False,str(exc),int((time.monotonic()-t0)*1000)


def _call_gemini_native_api(base_url,api_key,model,system_prompt,user_parts,timeout=120,max_tokens=1200,settings=None):
    t0=time.monotonic(); clean=base_url.rstrip('/')
    for suffix in ('/v1beta','/v1'):
        if clean.endswith(suffix): clean=clean[:-len(suffix)]
    parts=[{'text':system_prompt+'\n\n'}]; images=[]
    for item in user_parts:
        if item.get('type')=='text': parts.append({'text':str(item.get('text') or '')})
        elif item.get('type')=='image_url':
            raw=str((item.get('image_url') or {}).get('url') or '')
            if raw.startswith('data:') and ';base64,' in raw:
                header,b64=raw.split(';base64,',1); parts.append({'inline_data':{'mime_type':header[5:],'data':b64}})
    endpoint=clean+'/v1beta/models/'+urllib.parse.quote(model,safe='')+':generateContent?key='+urllib.parse.quote(api_key,safe='')
    payload={'contents':[{'role':'user','parts':parts}],'generationConfig':{'maxOutputTokens':int(max_tokens or 1200)}}
    req=configured_request(endpoint,kind='ai',key=api_key,settings=settings,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.urlopen(req,timeout=timeout) as resp: data=json.loads(resp.read().decode())
        out='\n'.join(str(x.get('text') or '') for c in data.get('candidates',[]) for x in (c.get('content') or {}).get('parts',[]))
        return bool(out),out or 'Gemini returned no text',int((time.monotonic()-t0)*1000)
    except Exception as exc: return False,str(exc),int((time.monotonic()-t0)*1000)


def _call_single_channel(
    base_url: str,
    api_key: str,
    model: str,
    wire_api: str,
    system_prompt: str,
    user_parts: list[dict],
    *,
    timeout: int = 120,
    temperature: float = 0.4,
    max_tokens: int | None = None,
    settings: dict | None = None,
) -> tuple[bool, str, dict]:
    """向单个 API 渠道发起请求。"""
    if wire_api == "responses":
        ok, text, ms = _call_responses_api(base_url, api_key, model, system_prompt, user_parts, timeout=timeout, max_tokens=max_tokens, settings=settings)
        return ok, text, {"wireApi": "responses", "model": model, "latencyMs": ms}

    if wire_api == "claude_messages":
        ok, text, ms = _call_claude_messages_api(base_url, api_key, model, system_prompt, user_parts, timeout=timeout, max_tokens=max_tokens or 1200, settings=settings)
        return ok, text, {"wireApi": "claude_messages", "model": model, "latencyMs": ms}
    if wire_api == "gemini_native":
        ok, text, ms = _call_gemini_native_api(base_url, api_key, model, system_prompt, user_parts, timeout=timeout, max_tokens=max_tokens or 1200, settings=settings)
        return ok, text, {"wireApi": "gemini_native", "model": model, "latencyMs": ms}
    if wire_api == "chat_completions":
        ok, text, ms = _call_chat_completions_api(
            base_url, api_key, model, system_prompt, user_parts, timeout=timeout, temperature=temperature, max_tokens=max_tokens, settings=settings
        )
        return ok, text, {"wireApi": "chat_completions", "model": model, "latencyMs": ms}

    # auto：优先按 URL 特征选，失败自动尝试另一种协议
    prefer_resp = ("openminds.one" in base_url) or ("/codex" in base_url) or base_url.endswith("/responses")
    order = ("responses", "chat_completions") if prefer_resp else ("chat_completions", "responses")
    last_err = ""
    last_ms = 0
    for proto in order:
        if proto == "responses":
            ok, text, ms = _call_responses_api(base_url, api_key, model, system_prompt, user_parts, timeout=timeout, max_tokens=max_tokens, settings=settings)
        else:
            ok, text, ms = _call_chat_completions_api(
                base_url, api_key, model, system_prompt, user_parts, timeout=timeout, temperature=temperature, max_tokens=max_tokens, settings=settings
            )
        if ok:
            return True, text, {"wireApi": proto, "model": model, "latencyMs": ms}
        last_err, last_ms = f"[{proto}] {text}", ms
    return False, last_err, {"wireApi": "auto", "model": model, "latencyMs": last_ms}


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
    """全局统一 LLM 调用入口：优先主渠道，失败时自动切换备用渠道。"""
    ov = override or {}
    settings = dict(store.get_settings())
    settings.update(ov)
    base_url, api_key, model, wire_api = resolve_ai_config(ov, prefer_text_model=prefer_text_model)
    if not (base_url and api_key and model):
        return False, "尚未配置全局 API：请在左侧「🔑 API 配置中心」填写 Base URL、API Key 与模型名", {"wireApi": wire_api}

    ok, text, meta = _call_single_channel(
        base_url, api_key, model, wire_api, system_prompt, user_parts,
        timeout=timeout, temperature=temperature, max_tokens=max_tokens, settings=settings,
    )
    if ok or ov.get("disableFallback"):
        return ok, text, meta

    fb_base = str(ov.get("aiFallbackBaseUrl") or settings.get("aiFallbackBaseUrl") or "").strip().rstrip("/")
    fb_key = str(ov.get("aiFallbackApiKey") or settings.get("aiFallbackApiKey") or "").strip()
    fb_model = str(ov.get("aiFallbackModel") or settings.get("aiFallbackModel") or "").strip()
    fb_wire = str(ov.get("aiFallbackWireApi") or settings.get("aiFallbackWireApi") or "auto").strip()
    if fb_wire not in ("responses", "chat_completions", "claude_messages", "gemini_native", "auto"):
        fb_wire = "auto"

    if fb_base and fb_key and fb_model:
        fb_ok, fb_text, fb_meta = _call_single_channel(
            fb_base, fb_key, fb_model, fb_wire, system_prompt, user_parts,
            timeout=timeout, temperature=temperature, max_tokens=max_tokens, settings=settings,
        )
        fb_meta["fallbackUsed"] = True
        fb_meta["primaryError"] = text
        if fb_ok:
            return True, fb_text, fb_meta
        return False, f"主渠道失败: {text}；备用渠道失败: {fb_text}", fb_meta

    return False, text, meta


def test_ai_connection(override: dict | None = None, test_vision: bool = True) -> dict[str, Any]:
    """实测文本对话 + 多模态看图连通性（支持指定测试主渠道或备用渠道）。"""
    ov = dict(override or {})
    if ov.get("testTarget") == "fallback":
        saved = store.get_settings()
        fb_base = str(ov.get("aiFallbackBaseUrl") or saved.get("aiFallbackBaseUrl") or "").strip()
        fb_key = str(ov.get("aiFallbackApiKey") or saved.get("aiFallbackApiKey") or "").strip()
        fb_model = str(ov.get("aiFallbackModel") or saved.get("aiFallbackModel") or "").strip()
        fb_wire = str(ov.get("aiFallbackWireApi") or saved.get("aiFallbackWireApi") or "auto").strip()
        if not (fb_base and fb_key and fb_model):
            return {
                "ok": False,
                "model": fb_model,
                "wireApi": fb_wire,
                "text": {"ok": False, "reply": "备用渠道未配置完整的 Base URL / API Key / 模型名", "latencyMs": 0},
                "vision": None,
            }
        ov = {
            "aiWireApi": fb_wire,
            "aiBaseUrl": fb_base,
            "aiApiKey": fb_key,
            "aiModel": fb_model,
            "disableFallback": True,
        }
    else:
        ov["disableFallback"] = True

    t_ok, t_msg, t_meta = call_llm(
        "只回复 OK。",
        [{"type": "text", "text": "只回复 OK"}],
        override=ov,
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
            override=ov,
            timeout=35,
            temperature=0,
            max_tokens=40,
        )
        out["vision"] = {"ok": v_ok, "reply": v_msg[:140], "latencyMs": v_meta.get("latencyMs", 0)}
    return out


def _read_cc_providers_raw() -> list[dict]:
    """读取本机 ~/.claude/settings.json 与 ~/.cc-switch/cc-switch.db 中所有已配置的 Provider（含密钥，仅内部使用）。"""
    import sqlite3
    from pathlib import Path

    home = Path.home()
    out: list[dict] = []

    claude_cfg = home / ".claude" / "settings.json"
    if claude_cfg.exists():
        try:
            data = json.loads(claude_cfg.read_text(encoding="utf-8"))
            env = data.get("env") or {}
            url = str(env.get("ANTHROPIC_BASE_URL") or "").strip().rstrip("/")
            key = str(env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY") or "").strip()
            model = str(env.get("ANTHROPIC_MODEL") or "").strip()
            if url and key:
                out.append({
                    "id": "claude_settings",
                    "name": "Claude Code (settings.json)",
                    "app_type": "claude",
                    "is_current": 1,
                    "aiBaseUrl": url,
                    "aiApiKey": key,
                    "aiModel": model or "claude-sonnet-4-20250514",
                    "aiWireApi": "claude_messages",
                    "source": "claude_settings",
                })
        except Exception:
            pass

    db_path = home / ".cc-switch" / "cc-switch.db"
    if db_path.exists():
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, name, settings_config, app_type, is_current FROM providers ORDER BY is_current DESC, sort_index ASC"
            ).fetchall()
            conn.close()
            for row in rows:
                if not row["settings_config"]:
                    continue
                cfg = json.loads(row["settings_config"])
                env: dict = {}
                if isinstance(cfg.get("env"), dict):
                    env.update(cfg["env"])
                if isinstance(cfg.get("auth"), dict):
                    env.update(cfg["auth"])
                if isinstance(cfg.get("options"), dict):
                    env.update(cfg["options"])
                if not env:
                    env = cfg
                else:
                    for k_top in ("url", "base_url", "baseUrl", "baseURL", "apiKey", "api_key", "model"):
                        if k_top in cfg and k_top not in env:
                            env[k_top] = cfg[k_top]
                cfg_text = cfg.get("config") if isinstance(cfg.get("config"), str) else ""
                if cfg_text:
                    import re as _re
                    if not (env.get("base_url") or env.get("baseUrl") or env.get("OPENAI_BASE_URL")):
                        m_url = _re.search(r'(?m)^\s*base_url\s*=\s*["\']([^"\']+)["\']', cfg_text)
                        if m_url:
                            env["base_url"] = m_url.group(1)
                    if not (env.get("model") or env.get("ANTHROPIC_MODEL")):
                        m_mod = _re.search(r'(?m)^\s*model\s*=\s*["\']([^"\']+)["\']', cfg_text)
                        if m_mod:
                            env["model"] = m_mod.group(1)
                url = str(
                    env.get("ANTHROPIC_BASE_URL")
                    or env.get("OPENAI_BASE_URL")
                    or env.get("GEMINI_BASE_URL")
                    or env.get("base_url")
                    or env.get("baseUrl")
                    or env.get("baseURL")
                    or env.get("url")
                    or ""
                ).strip().rstrip("/")
                key = str(
                    env.get("ANTHROPIC_AUTH_TOKEN")
                    or env.get("ANTHROPIC_API_KEY")
                    or env.get("OPENAI_API_KEY")
                    or env.get("GEMINI_API_KEY")
                    or env.get("GOOGLE_API_KEY")
                    or env.get("api_key")
                    or env.get("apiKey")
                    or ""
                ).strip()
                if not url and key and (env.get("GEMINI_API_KEY") or env.get("GOOGLE_API_KEY")):
                    url = "https://generativelanguage.googleapis.com/v1beta/openai"
                model = str(env.get("ANTHROPIC_MODEL") or env.get("model") or "").strip()
                if not model and isinstance(cfg.get("models"), dict) and cfg["models"]:
                    model = str(next(iter(cfg["models"].keys())))
                elif not model and isinstance(cfg.get("models"), list) and cfg["models"]:
                    first_m = cfg["models"][0]
                    model = str(first_m.get("id") or first_m.get("name") or first_m) if isinstance(first_m, dict) else str(first_m)
                if url and key:
                    wire = "claude_messages" if "ANTHROPIC_BASE_URL" in env else "auto"
                    out.append({
                        "id": str(row["id"]),
                        "name": str(row["name"] or ""),
                        "app_type": str(row["app_type"] or ""),
                        "is_current": int(row["is_current"] or 0),
                        "aiBaseUrl": url,
                        "aiApiKey": key,
                        "aiModel": model or "gpt-4o",
                        "aiWireApi": wire,
                        "source": f"cc-switch({row['name']})",
                    })
        except Exception:
            pass

    # 按名称去重：名称完全重复时只保留优先级最高的第一个可用项
    seen_names: set[str] = set()
    deduped: list[dict] = []
    for item in out:
        key_name = item["name"].strip()
        if key_name in seen_names:
            continue
        seen_names.add(key_name)
        deduped.append(item)
    return deduped


def _probe_cc_provider_ok(p: dict) -> bool:
    """快速探测 CC 服务商是否有效（请求 /models 非 401/403 且可连通，超时 3s）。"""
    base_url = p["aiBaseUrl"].rstrip("/")
    api_key = p["aiApiKey"]
    endpoints = [base_url + "/models"]
    if not base_url.endswith("/v1"):
        endpoints.append(base_url + "/v1/models")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    }
    for ep in endpoints:
        try:
            req = urllib.request.Request(ep, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=3) as resp:
                if 200 <= resp.status < 300:
                    return True
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                return False
            if e.code == 404:
                continue
        except Exception:
            continue
    return False


def list_cc_providers(verified: bool = False) -> list[dict]:
    """返回脱敏后的 CC-Switch 已配置服务商列表；verified=True 时仅保留实测有效的服务商。"""
    raw = _read_cc_providers_raw()
    if verified and raw:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(8, len(raw))) as pool:
            flags = list(pool.map(_probe_cc_provider_ok, raw))
        raw = [p for p, ok in zip(raw, flags) if ok]

    items = []
    for p in raw:
        k = p["aiApiKey"]
        masked = f"{k[:4]}...{k[-4:]}" if len(k) > 8 else "***"
        items.append({
            "id": p["id"],
            "name": p["name"],
            "appType": p["app_type"],
            "isCurrent": bool(p["is_current"]),
            "aiBaseUrl": p["aiBaseUrl"],
            "aiModel": p["aiModel"],
            "aiWireApi": p["aiWireApi"],
            "keyMasked": masked,
        })
    return items


def fetch_api_quota(override: dict | None = None) -> dict:
    """真实探测 API 余额/使用额度（探测不到则返回 ok=False，不造假）。"""
    base_url, api_key, _, _ = resolve_ai_config(override)
    if not (base_url and api_key):
        return {"ok": False}

    root = base_url[:-3] if base_url.endswith("/v1") else base_url
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}

    # 1. 尝试标准 OpenAI / OneAPI / NewAPI 额度接口
    sub_urls = [
        f"{root}/v1/dashboard/billing/subscription",
        f"{root}/dashboard/billing/subscription",
    ]
    for sub_url in sub_urls:
        try:
            req = urllib.request.Request(sub_url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=6) as resp:
                sub = json.loads(resp.read().decode("utf-8", errors="replace"))
            limit_usd = sub.get("hard_limit_usd")
            if limit_usd is None:
                limit_usd = sub.get("system_hard_limit_usd")
            if limit_usd is not None:
                limit_val = float(limit_usd)
                # 尝试查已用额度
                used_val = None
                try:
                    import datetime as _dt
                    today = _dt.date.today()
                    start = today.replace(day=1).isoformat()
                    end = (today + _dt.timedelta(days=1)).isoformat()
                    u_url = f"{root}/v1/dashboard/billing/usage?start_date={start}&end_date={end}"
                    ureq = urllib.request.Request(u_url, headers=headers, method="GET")
                    with urllib.request.urlopen(ureq, timeout=6) as uresp:
                        udata = json.loads(uresp.read().decode("utf-8", errors="replace"))
                    if "total_usage" in udata:
                        used_val = float(udata["total_usage"]) / 100.0
                except Exception:
                    pass
                remain = round(max(0.0, limit_val - (used_val or 0.0)), 2) if used_val is not None else round(limit_val, 2)
                pct = round((used_val / limit_val) * 100) if (used_val is not None and limit_val > 0) else None
                return {
                    "ok": True,
                    "limit": round(limit_val, 2),
                    "used": round(used_val, 2) if used_val is not None else None,
                    "remaining": remain,
                    "usedPercent": pct,
                    "currency": "USD",
                }
        except Exception:
            continue

    return {"ok": False}


def sync_cc_config(target: str = "primary", provider_hint: str = "", provider_id: str = "") -> tuple[bool, dict | str]:
    """从本机 Claude Code 或 CC-Switch 读取 API 配置并同步到主渠道或备用渠道。"""
    candidates = _read_cc_providers_raw()
    if not candidates:
        return False, "未在本机 ~/.claude/settings.json 或 ~/.cc-switch/cc-switch.db 中找到可用的 API 配置"

    found = None
    if provider_id:
        matched = [c for c in candidates if c["id"] == provider_id]
        if matched:
            found = matched[0]
    if not found and provider_hint:
        hint = provider_hint.strip().lower()
        matched = [c for c in candidates if hint in c["name"].lower() or hint in c["app_type"].lower()]
        if matched:
            found = matched[0]
    if not found:
        found = candidates[0]

    if target == "fallback":
        saved = store.save_settings({
            "aiFallbackBaseUrl": found["aiBaseUrl"],
            "aiFallbackApiKey": found["aiApiKey"],
            "aiFallbackModel": found["aiModel"],
            "aiFallbackWireApi": found["aiWireApi"],
        })
        return True, {
            "target": "fallback",
            "source": found["source"],
            "aiBaseUrl": saved.get("aiFallbackBaseUrl", ""),
            "aiModel": saved.get("aiFallbackModel", ""),
            "aiWireApi": saved.get("aiFallbackWireApi", ""),
        }

    saved = store.save_settings({
        "aiBaseUrl": found["aiBaseUrl"],
        "aiApiKey": found["aiApiKey"],
        "aiModel": found["aiModel"],
        "aiWireApi": found["aiWireApi"],
    })
    return True, {
        "target": "primary",
        "source": found["source"],
        "aiBaseUrl": saved.get("aiBaseUrl", ""),
        "aiModel": saved.get("aiModel", ""),
        "aiWireApi": saved.get("aiWireApi", ""),
    }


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
    settings = dict(store.get_settings()); settings.update(override or {})
    base_url, api_key, model, wire_api, default_aspect = resolve_image_config(override)
    use_aspect = aspect or default_aspect or "9:16"
    meta = {"wireApi": wire_api, "model": model, "aspect": use_aspect, "latencyMs": 0}
    if wire_api in ('seedream','dashscope_async','comfyui'):
        try:
            from .image_protocols import generate
            t0=time.monotonic(); raw=generate(wire_api,base_url,api_key,model,prompt,use_aspect,reference_images or [],override,timeout)
            meta['latencyMs']=int((time.monotonic()-t0)*1000)
            return True,raw,meta
        except Exception as exc:return False,str(exc),meta
    if not (base_url and api_key and model):
        return False, "尚未配置生图模型 API：请先在左侧「API 配置 → 生图模型配置」填写 Base URL / Key / Model", meta

    references = reference_images or []
    t0 = time.monotonic()
    if wire_api == "gemini_native":
        for suffix in ('/v1beta','/v1'):
            if base_url.endswith(suffix):base_url=base_url[:-len(suffix)]
        url = f"{base_url}/v1beta/models/{urllib.parse.quote(model, safe='')}:generateContent?key={urllib.parse.quote(api_key, safe='')}"
        payload = {
            "contents": [{"parts": [{"text": f"{prompt}\n\nAspect ratio: {use_aspect}."}] + [{"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode("ascii")}} for mime, raw in references]}],
            "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
        }
        req = configured_request(kind='img',key=api_key,settings=settings, url=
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
    req = configured_request(kind='img',key=api_key,settings=settings, url=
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
