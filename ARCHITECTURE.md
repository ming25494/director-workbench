# 独立编导工作台（Director Workbench）· 架构与实现蓝图

> 定位：围绕本地 `rea-video`（`http://127.0.0.1:8766/`）打造的**独立短视频编导工作台**，把「单条爆款视频拆解」升级为「**拆片 → 套产品改写分镜 → 出三张落地执行单 → 沉淀爆款模板库**」的完整内容生产闭环。

---

## 一、核心设计原则

1. **与既有系统解耦**：
   - 独立项目目录：`/Users/a11/orca/projects/编导工作台`
   - 独立监听端口：`127.0.0.1:8767`（不覆盖、不破坏正在 `8766` 运行的 `rea-video-web` 服务，也不污染「鸣哥专用电商打造盘」主仓库）。
2. **零外部依赖、秒级启动**：
   - 后端仅使用 Python 3 标准库（`ThreadingHTTPServer` + 原子 JSON 持久层），前端采用原生模块化 HTML/CSS/JS，零构建、零环境折腾。
3. **直连真实拆片引擎**：
   - 通过 `backend/rea_adapter.py` 对接 `http://127.0.0.1:8766/` 的全部运行接口（`/api/env`、`/api/upload`、`/api/run`、`/api/job/<id>`、`/api/cancel/<id>`）；
   - 同时直接读取 `jobs_dir`（如 `/Users/a11/rea-video-web/jobs`）中历史已完成的 `breakdown.json`、缩略图 `shots/`、`storyboard.jpg`、`audio.png`、`stems/` 与 `report.html`，打开即用。
4. **严格防编造与证据可溯**：
   - 所有镜头参数（时长、景别、机位、布光、字幕、复刻路线）直接映射自 `breakdown.json` 真实字段；
   - 当 8766 未配置 VLM 时，界面明确标出低置信/待人工确认镜头，不把像素推断伪装成确定事实。

---

## 二、分层系统架构

```text
┌───────────────────────────────────────────────────────────────────────────┐
│                   前端工作台（web/index.html + app.js）                    │
│  [1] 拆片任务池（上传拆解 + 历史任务）   [2] 分镜拆解台（可视化镜头墙）       │
│  [3] 产品 Brief 库（卖点/人群/红线）    [4] 分镜改写台（左原片·右新稿）      │
│  [5] 三单导出中心（拍摄/剪辑/AI单）     [6] 骨架模板库 & 引擎/AI设置        │
└───────────────────────────────┬───────────────────────────────────────────┘
                                │ REST JSON + 静态资产代理
┌───────────────────────────────▼───────────────────────────────────────────┐
│                    后端编排服务（backend/server.py :8767）                  │
│  · rea_adapter.py  → 代理 8766 拆片任务 + 扫描 jobs 目录 + 静态文件安全代理  │
│  · storyboard.py   → 解析 breakdown.json 为编导镜头模型 + 生成 3 张执行单    │
│  · store.py        → 原子 JSON 持久化（tmp + os.replace 防写坏）           │
│  · config.py       → 端口、8766 引擎地址、AI 改写模型配置管理                │
└───────────────┬───────────────────────────────────┬───────────────────────┘
                ▼                                   ▼
┌────────────────────────────────┐   ┌──────────────────────────────────────┐
│  外部引擎：rea-video-web :8766  │   │     本地持久层（data/*.json）         │
│  · POST /api/upload & /api/run │   │  · products.json  产品 Brief 库       │
│  · GET  /api/env & /api/job/id │   │  · scripts.json   编导改写分镜剧本     │
│  · jobs/<id>/out/breakdown.json│   │  · templates.json 爆款骨架模板库       │
│  · shots/ stems/ report.html   │   │  · settings.json  引擎与 AI 配置       │
└────────────────────────────────┘   └──────────────────────────────────────┘
```

---

## 三、核心数据模型

### 1. 产品 Brief（`data/products.json`）
```json
{
  "id": "prod_xxx",
  "name": "太力铝箔抗菌锁鲜袋",
  "category": "食品保鲜袋",
  "price": "59.9元/套",
  "audience": "25-40岁家庭主妇/精致妈妈",
  "painPoints": ["普通保鲜袋串味漏水", "冷冻结霜食材发黑"],
  "sellingPoints": ["加厚铝箔避光锁鲜", "双筋密封倒置不漏"],
  "taboos": ["最/第一/绝对/根治/100%抗菌"],
  "updatedAt": "2026-12-12T04:15:00"
}
```

### 2. 编导改写剧本（`data/scripts.json`）
```json
{
  "id": "scr_xxx",
  "title": "太力锁鲜袋 · 反差实验改写版",
  "sourceJobId": "20261211-161152-b07df5",
  "sourceFilename": "source.mp4",
  "productId": "prod_xxx",
  "templateId": "",
  "hookType": "痛点对比",
  "status": "draft",
  "totalDuration": 65.2,
  "shots": [
    {
      "index": 1,
      "sourceShotId": "shot_001",
      "start": 0.0,
      "end": 4.03,
      "duration": 4.03,
      "thumbUrl": "/api/rea/asset/20261211-161152-b07df5/shots/shot_001.jpg",
      "narrativeRole": "抓注意(Hook)",
      "productionMode": "实拍",
      "origVisual": "原片首中尾帧参考",
      "origVoiceover": "以前做过电商？嗯",
      "origOverlay": "假如全球投放水平下降一万倍",
      "newVisual": "近景开冰箱对比发黑菜叶 vs 铝箔袋鲜嫩蔬菜",
      "newVoiceover": "冰箱里的菜放三天就发黑？你用的袋子根本不避光！",
      "newOverlay": "三天就发黑？普通袋子全漏气",
      "props": "冰箱、对比蔬菜、铝箔锁鲜袋",
      "cameraNote": "近景 · 固定机位 · 左侧硬光",
      "aiPrompt": "",
      "sfxNote": "重音提示音"
    }
  ],
  "updatedAt": "2026-12-12T04:15:00"
}
```

### 3. 爆款骨架模板（`data/templates.json`）
记录可跨产品复用的镜头节拍骨架（每镜时长、叙事角色、制作方式、镜头景别、画面结构说明），支持一键套用任意产品 Brief 生成新剧本。

---

## 四、REST API 契约（`127.0.0.1:8767`）

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/health` | 本工作台状态 + 8766 `rea-video` 环境自检 + 资产计数 |
| `GET` | `/api/rea/jobs` | 合并 8766 运行中任务与磁盘历史已完成拆片列表 |
| `POST` | `/api/rea/upload` | 透传视频二进制上传至 8766 |
| `POST` | `/api/rea/run` | 代理触发 8766 拆解任务 |
| `POST` | `/api/rea/cancel/<id>` | 代理取消 8766 任务 |
| `GET` | `/api/rea/job/<id>` | 查询单任务实时进度与日志 |
| `GET` | `/api/rea/breakdown/<id>` | 返回编导视角结构化分镜数据（镜头列表、音轨、包装、待确认项） |
| `GET` | `/api/rea/asset/<id>/<path>` | 安全代理读取任务产物图片/音频/报告 |
| `GET/POST/PUT/DELETE` | `/api/products[/:id]` | 产品 Brief 库 CRUD |
| `GET/POST/PUT/DELETE` | `/api/scripts[/:id]` | 编导剧本 CRUD（支持从拆片或模板一键初始化） |
| `POST` | `/api/scripts/<id>/ai-rewrite` | 调用已配置 AI 接口按产品 Brief 批量改写剧本分镜（未配 AI 时自动提供规则骨架草稿） |
| `GET` | `/api/scripts/<id>/sheets` | 实时生成 3 张执行单（`shooting` 拍摄单 / `editing` 剪辑单 / `ai` AI生成单，Markdown 格式） |
| `GET/POST/DELETE` | `/api/templates[/:id]` | 爆款骨架模板库 CRUD（支持从拆片一键沉淀） |
| `GET/PUT` | `/api/settings` | 8766 引擎地址与 AI 接口配置 |

---

## 五、分阶段演进路线

- **阶段 1（当前已完成：框架搭建）**：独立服务与原子存储、8766 引擎全链路桥接、真实 `breakdown.json` 可视化分镜墙、产品 Brief 管理、左右对照分镜改写台、三单（拍摄/剪辑/AI）自动生成导出、爆款骨架模板库。
- **阶段 2（业务精细化实现）**：
  1. 接入 VLM 配置向导，一键开启 `rea-video --vlm` 提升实拍/AI/叙事线/贴纸识别精度；
  2. 增强 AI 逐镜改写引擎（按抖音违禁词自动标红拦截、一键生成多版本前 3 秒 Hook A/B 变体）；
  3. 接入人工复核回写（在页面直接修正低置信镜头并调用 `rea-video apply-review`）；
  4. 与「鸣哥专用电商打造盘」双向打通（一键同步本店货盘 SKU、一键接收千川爆款视频、一键归档剧本到飞书多维表）。
