"""Local agent CLI for safely inspecting and applying workbench settings."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .ai_client import sync_vlm_bridge
from .config import DATA_DIR, DEFAULT_SETTINGS
from .store import store

SECRET_FIELDS = {
    "aiApiKey", "imgApiKey", "vidApiKey", "cloudAccessKey", "cloudSecretKey"
}
EMPTY_PROTECTED_FIELDS = {
    "aiApiKey", "aiBaseUrl", "aiModel", "imgApiKey", "imgBaseUrl", "imgModel",
    "vidApiKey", "vidBaseUrl", "vidModel", "cloudAccessKey", "cloudSecretKey"
}


def _json_input(args: argparse.Namespace) -> dict:
    if args.file:
        value = json.loads(Path(args.file).expanduser().read_text(encoding="utf-8"))
    elif args.stdin:
        value = json.load(sys.stdin)
    else:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("配置输入必须是 JSON 对象")
    patch = dict(value)
    for assignment in args.set_values or []:
        key, separator, raw = assignment.partition("=")
        if not separator or not key:
            raise ValueError("--set 格式为 key=value")
        if raw.startswith("@env:"):
            env_name = raw[5:]
            if not env_name or env_name not in os.environ:
                raise ValueError("配置引用的环境变量未设置：" + env_name)
            raw = os.environ[env_name]
        patch[key] = raw
    for key in args.clear or []:
        if key not in EMPTY_PROTECTED_FIELDS:
            raise ValueError("--clear 只接受受保护的凭据、端点或模型字段：" + key)
        patch[key] = ""
    return patch


def _coerce(key: str, value):
    default = DEFAULT_SETTINGS[key]
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        normalized = str(value).strip().lower()
        if normalized in ("true", "1", "yes", "on"):
            return True
        if normalized in ("false", "0", "no", "off"):
            return False
        raise ValueError(key + " 必须是 true 或 false")
    if isinstance(default, int) and not isinstance(default, bool):
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(key + " 必须是整数") from exc
    if isinstance(default, str):
        if not isinstance(value, (str, int, float, bool)):
            raise ValueError(key + " 必须是字符串")
        return str(value)
    return value


def _public_settings(settings: dict) -> dict:
    result = {}
    for key, value in settings.items():
        if key in SECRET_FIELDS:
            result[key] = {"configured": bool(value)}
        else:
            result[key] = value
    return result


def _write_json(value: dict) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def command_show(_args: argparse.Namespace) -> int:
    settings = store.get_settings()
    _write_json({"ok": True, "dataDir": str(DATA_DIR), "settings": _public_settings(settings)})
    return 0


def command_status(_args: argparse.Namespace) -> int:
    settings = store.get_settings()
    _write_json({
        "ok": True,
        "dataDir": str(DATA_DIR),
        "services": {
            "textVisionApi": bool(settings.get("aiBaseUrl") and settings.get("aiApiKey") and settings.get("aiModel")),
            "imageApi": bool(settings.get("imgBaseUrl") and settings.get("imgApiKey") and settings.get("imgModel")),
            "videoApi": bool(settings.get("vidBaseUrl") and settings.get("vidApiKey") and settings.get("vidModel")),
            "objectStorage": settings.get("cloudProvider") == "local_vault" or bool(settings.get("cloudBucket") and settings.get("cloudAccessKey") and settings.get("cloudSecretKey")),
        },
        "settings": _public_settings(settings),
    })
    return 0


def command_apply(args: argparse.Namespace) -> int:
    patch = _json_input(args)
    unknown = sorted(set(patch) - set(DEFAULT_SETTINGS))
    if unknown:
        raise ValueError("未知配置字段：" + ", ".join(unknown))
    normalized = {key: _coerce(key, value) for key, value in patch.items()}
    explicitly_cleared = set(args.clear or [])
    for key in EMPTY_PROTECTED_FIELDS.intersection(normalized) - explicitly_cleared:
        if not str(normalized[key]).strip():
            raise ValueError("" + key + " 不能为空；要清除请使用 --clear " + key)
    if not normalized:
        raise ValueError("没有收到配置变更")
    saved = store.save_settings(normalized)
    bridge = sync_vlm_bridge(saved)
    _write_json({
        "ok": True,
        "updatedKeys": sorted(normalized),
        "settings": _public_settings(saved),
        "reaVlmBridge": bridge,
    })
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="workbench", description="编导工作台本地 agent 配置 CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("config-show", help="读取配置（凭据只显示是否已设置）")
    show.set_defaults(handler=command_show)
    status = sub.add_parser("status", help="查看 AI、对象存储和工作台配置状态")
    status.set_defaults(handler=command_status)
    apply = sub.add_parser("config-apply", help="合并配置补丁，未提供字段保持原值")
    source = apply.add_mutually_exclusive_group()
    source.add_argument("--file", help="包含配置 JSON 对象的文件")
    source.add_argument("--stdin", action="store_true", help="从标准输入读取配置 JSON")
    apply.add_argument("--set", dest="set_values", action="append", default=[], metavar="KEY=VALUE", help="设置单字段；秘密可写 @env:VARIABLE")
    apply.add_argument("--clear", action="append", default=[], metavar="KEY", help="显式清空凭据/端点/模型字段")
    apply.set_defaults(handler=command_apply)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
