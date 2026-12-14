# 编导工作台 · Director Workbench

独立短视频编导与 AI 创作工作台（零 Python 第三方依赖 + 原生浅色极简前端 + 内置 FFmpeg 支持）。

## 1. 一键部署公网（推荐 Zeabur / Render / Railway）

本仓库已内置 `Dockerfile` 与 `render.yaml`，直接连接本私有 GitHub 仓库即可自动构建上线：

- **Zeabur（国内访问友好，推荐）**：登录 [zeabur.com](https://zeabur.com) → 新建项目 → 从 GitHub 选择本私有仓库 `director-workbench` → 自动识别 `Dockerfile` 部署 → 在 **Networking** 生成或绑定永久公网域名。
- **Render**：登录 [render.com](https://render.com) → New Web Service → 选择本私有仓库 → 自动按 `Dockerfile` / `render.yaml` 部署。

### 环境变量配置（在云平台 Variables 中填写）

| 变量名 | 说明 | 是否必填 |
|---|---|---|
| `WORKBENCH_PASSWORD` | 公网访问密码（设置后打开网页需输入密码，用户名任意或填 `admin`） | **强烈建议填写** |
| `DIRECTOR_AI_BASE_URL` | 对话/看图 API Base URL（如 `https://openminds.one`） | 建议填写（也可网页内填写） |
| `DIRECTOR_AI_API_KEY` | 对话/看图 API Key | 建议填写（也可网页内填写） |
| `DIRECTOR_AI_MODEL` | 主模型名（如 `gpt-6.1-sol`） | 建议填写（也可网页内填写） |

## 2. 本地运行

```bash
./start.sh 8767
# 打开 http://127.0.0.1:8767/
```
