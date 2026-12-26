"""配置与路径管理（零外部依赖）。"""
from __future__ import annotations
import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"
DATA_DIR = ROOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
VLM_BRIDGE_FILE = DATA_DIR / "vlm_bridge.json"

HOST = os.environ.get("DIRECTOR_HOST") or ("0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
PORT = int(os.environ.get("PORT") or os.environ.get("DIRECTOR_PORT") or "8767")
WORKBENCH_PASSWORD = os.environ.get("WORKBENCH_PASSWORD", "").strip()
AUTH_ENABLED = os.environ.get("WORKBENCH_AUTH_ENABLED", "0").strip().lower() in ("1", "true", "yes", "on")

API_PRESETS = [
    {"id": "codex_relay", "name": "Codex 中转（/responses）", "baseUrl": "https://openminds.one", "sampleModel": "gpt-6.1-sol", "wireApi": "responses"},
    {"id": "volc", "name": "火山方舟 / 豆包 Vision", "baseUrl": "https://ark.cn-beijing.volces.com/api/v3", "sampleModel": "doubao-1-5-vision-pro-32k-250115", "wireApi": "chat_completions"},
    {"id": "dashscope", "name": "阿里百炼 / 通义千问 VL", "baseUrl": "https://dashscope.aliyuncs.com/compatible-mode/v1", "sampleModel": "qwen-vl-max", "wireApi": "chat_completions"},
    {"id": "gemini", "name": "Gemini（OpenAI 兼容）", "baseUrl": "https://generativelanguage.googleapis.com/v1beta/openai", "sampleModel": "gemini-2.5-flash", "wireApi": "chat_completions"},
    {"id": "openai", "name": "OpenAI 官方", "baseUrl": "https://api.openai.com/v1", "sampleModel": "gpt-4o", "wireApi": "chat_completions"},
    {"id": "openrouter", "name": "OpenRouter", "baseUrl": "https://openrouter.ai/api/v1", "sampleModel": "google/gemini-2.5-flash", "wireApi": "chat_completions"},
    {"id": "deepseek", "name": "DeepSeek（纯文本改写）", "baseUrl": "https://api.deepseek.com/v1", "sampleModel": "deepseek-chat", "wireApi": "chat_completions"},
    {"id": "custom", "name": "自定义中转 / 本地代理", "baseUrl": "", "sampleModel": "", "wireApi": "auto"},
]

IMAGE_API_PRESETS = [
    {"id": "nano_banana_gemini", "name": "Nano Banana（Google Gemini 原生）", "baseUrl": "https://generativelanguage.googleapis.com", "sampleModel": "gemini-2.5-flash-image", "wireApi": "gemini_native"},
    {"id": "nano_banana_relay", "name": "Nano Banana（中转 /images/generations）", "baseUrl": "", "sampleModel": "nano-banana", "wireApi": "openai_images"},
    {"id": "gpt_image", "name": "GPT Image（OpenAI / 中转）", "baseUrl": "https://api.openai.com/v1", "sampleModel": "gpt-image-1", "wireApi": "openai_images"},
    {"id": "siliconflow", "name": "硅基流动 / Flux（OpenAI 兼容）", "baseUrl": "https://api.siliconflow.cn/v1", "sampleModel": "black-forest-labs/FLUX.1-schnell", "wireApi": "openai_images"},
    {"id": "custom_img", "name": "自定义生图接口", "baseUrl": "", "sampleModel": "", "wireApi": "openai_images"},
]

GENERATED_IMAGES_DIR = DATA_DIR / "generated_images"
GENERATED_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
GENERATED_VIDEOS_DIR = DATA_DIR / "generated_videos"
GENERATED_VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
CLOUD_VAULT_DIR = DATA_DIR / "cloud_vault"
CLOUD_VAULT_DIR.mkdir(parents=True, exist_ok=True)
LOCAL_VAULT_DIR = DATA_DIR / "vault"
LOCAL_VAULT_DIR.mkdir(parents=True, exist_ok=True)

CLOUD_STORAGE_PRESETS = [
    {"id": "local_vault", "name": "本地云仓模式（免配置即用）", "endpoint": ""},
    {"id": "aliyun_oss", "name": "阿里云 OSS（原生 V4 签名）", "endpoint": "https://oss-cn-hangzhou.aliyuncs.com"},
    {"id": "tencent_cos", "name": "腾讯云 COS（原生签名）", "endpoint": "https://cos.ap-guangzhou.myqcloud.com"},
    {"id": "qiniu_s3", "name": "七牛云 Kodo（S3 兼容）", "endpoint": "https://s3-cn-east-1.qiniucs.com"},
    {"id": "cloudflare_r2", "name": "Cloudflare R2（S3 兼容）", "endpoint": "https://<account_id>.r2.cloudflarestorage.com"},
]

VIDEO_API_PRESETS = [
    {"id": "seedance_relay", "name": "即梦 Seedance（中转）", "baseUrl": "", "sampleModel": "seedance-2.0", "wireApi": "openai_videos"},
    {"id": "kling_relay", "name": "可灵 Kling（中转）", "baseUrl": "", "sampleModel": "kling-v2", "wireApi": "openai_videos"},
    {"id": "minimax_h3", "name": "海螺 MiniMax H3（中转）", "baseUrl": "", "sampleModel": "minimax-h3", "wireApi": "openai_videos"},
    {"id": "veo_relay", "name": "Google Veo（中转）", "baseUrl": "", "sampleModel": "veo-3.1", "wireApi": "openai_videos"},
    {"id": "custom_vid", "name": "自定义视频接口", "baseUrl": "", "sampleModel": "", "wireApi": "openai_videos"},
]

DEFAULT_SETTINGS = {
    "reaBaseUrl": os.environ.get("REA_WEB_URL", "http://127.0.0.1:8766"),
    "reaJobsDir": os.environ.get("REA_JOBS_DIR", str(Path.home() / "rea-video-web" / "jobs")),
    # 全局主 API（多模态看图 + 文本改写 + 8766 VLM 通用）
    "aiProvider": "codex_relay",
    "aiWireApi": "responses",
    "aiBaseUrl": os.environ.get("DIRECTOR_AI_BASE_URL", ""),
    "aiApiKey": os.environ.get("DIRECTOR_AI_API_KEY", ""),
    "aiModel": os.environ.get("DIRECTOR_AI_MODEL", ""),
    # 全局备用 API（主渠道失败时自动切换）
    "aiFallbackWireApi": "auto",
    "aiFallbackBaseUrl": "",
    "aiFallbackApiKey": "",
    "aiFallbackModel": "",
    # 独立生图 API（用于故事本分镜图 / @人物定妆图 / @场景底图，互不干扰主 API）
    "imgProvider": "nano_banana_gemini",
    "imgWireApi": "gemini_native",
    "imgBaseUrl": "",
    "imgApiKey": "",
    "imgModel": "",
    "imgAspect": "9:16",
    "comfyWorkflow": "",
    "aiEndpointPath": "",
    "imgEndpointPath": "",
    "vidEndpointPath": "",
    # 独立生视频 API（用于首帧图生视频 / 文生视频）
    "vidProvider": "seedance_relay",
    "vidWireApi": "openai_videos",
    "vidBaseUrl": "",
    "vidApiKey": "",
    "vidModel": "",
    "vidDuration": "5",
    "vidPollSeconds": 8,
    "vidPollAttempts": 90,
    "vidStatusPath": "/videos/generations/{task_id}",
    "vidAuthHeader": "Authorization",
    "vidAuthPrefix": "Bearer ",
    "aiCustomAuthHeader": "Authorization",
    "aiCustomAuthPrefix": "Bearer ",
    "imgCustomAuthHeader": "Authorization",
    "imgCustomAuthPrefix": "Bearer ",
    # 云端对象存储（S3 / 阿里云 OSS / 腾讯云 COS / R2 标准接口骨架）
    "cloudProvider": "local_vault",
    "cloudEndpoint": "",
    "cloudBucket": "",
    "cloudAccessKey": "",
    "cloudSecretKey": "",
    "cloudPublicBaseUrl": "",
    "cloudRegion": "auto",
    "cloudPathStyle": True,
    "autoCleanLocal": False,
    # 可选：单独指定文本改写模型（留空则自动复用主 API 模型）
    "textModel": "",
    # 自动热同步给 8766 rea-video VLM 拆片
    "syncToReaVlm": True,
    "defaultPlatform": "抖音电商短视频",
    "breakevenRoi": 2.0,
}
