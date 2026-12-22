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

## 3. Agent 配置 CLI

仓库根目录提供 `./workbench` 命令。CLI 直接读取/更新当前项目的 `data/settings.json`，配置变更按字段合并，未提交字段保持不变；API Key 与云存储密钥在 CLI 输出中只显示是否已配置。

```bash
./workbench status
./workbench config-show
./workbench config-apply --set aiBaseUrl=https://api.example.com/v1 --set aiModel=my-model --set aiWireApi=chat_completions

# 密钥从环境变量读取，不把值写进命令参数或输出
export WORKBENCH_AI_KEY='replace-with-key'
./workbench config-apply --set aiApiKey=@env:WORKBENCH_AI_KEY

# 也可通过 JSON 文件或标准输入一次提交多项配置
./workbench config-apply --file ./agent-settings.json
cat ./agent-settings.json | ./workbench config-apply --stdin

# 清空受保护字段必须明确指定
./workbench config-apply --clear aiApiKey --clear aiBaseUrl --clear aiModel
```

配置字段名与 `backend/config.py` 中的 `DEFAULT_SETTINGS` 一致。支持 AI、生图、生视频、对象存储、rea-video 地址及本地工作流选项。
