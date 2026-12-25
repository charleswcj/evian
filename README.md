![Aurora Weather Agent](docs/banner.svg)

# Aurora Weather Agent

> 一个基于 **LangChain + LangGraph + DeepSeek** 的天气智能体学习项目：会定位用户城市、自动调用真实天气接口、按固定格式输出客观准确的天气报告，并带有一个支持流式输出的动效前端。

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" />
  <img alt="LangChain" src="https://img.shields.io/badge/LangChain-1.7-1C3C3C?logo=langchain&logoColor=white" />
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-1.3-4B32C3" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.168-009688?logo=fastapi&logoColor=white" />
  <img alt="License" src="https://img.shields.io/badge/License-MIT-green" />
</p>

![界面预览](docs/screenshot.png)

## ✨ 功能特性

- **🛠️ 工具调用**：模型自主决定何时调用 `get_user_location` 和 `get_weather_for_location`
- **🌍 真实定位与天气**：优先使用浏览器定位，未授权时回退 IP 定位；天气数据来自 Open-Meteo 实时接口
- **🧭 运行时上下文**：通过 `ToolRuntime[Context]` 注入 `user_id`，敏感信息不经过模型生成
- **🧠 对话记忆**：`InMemorySaver` 按 `thread_id` 保存上下文，支持多轮连续对话
- **📦 结构化输出**：`ToolStrategy(ResponseFormat)` 返回可预测的字段，而不是自由文本
- **⚡ 流式输出（SSE）**：工具调用、工具结果与答案增量实时推送到前端，逐字呈现
- **📚 知识库检索（RAG）**：按城市独立的 Markdown 知识库，BM25 中文检索，回答穿衣/气候建议并注明来源
- **🎨 动效前端**：极光渐变背景、粒子动画、天气球、工具调用轨迹逐步播放、打字机输出
- **⚡ 一键启动**：FastAPI 提供接口 + 静态页面，无需 Node.js 构建

## 🏗️ 架构

```mermaid
flowchart LR
    U[用户] --> FE[前端页面<br/>static/index.html]
    FE -->|POST /api/chat/stream SSE| API[FastAPI<br/>app.py]
    API --> AG[LangChain Agent<br/>create_agent]
    AG --> M[DeepSeek 模型<br/>init_chat_model]
    AG --> T1[get_user_location]
    AG --> T2[get_weather_for_location]
    T1 -.读取浏览器经纬度 / IP 定位.-> CTX[Context]
    AG <--> CP[InMemorySaver<br/>按 thread_id 记忆]
    AG --> R[ResponseFormat<br/>结构化输出]
    R --> API --> FE
```

## 🚀 快速开始

### 1. 克隆并安装依赖

```bash
git clone https://github.com/charleswcj/evian.git
cd evian
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. 配置模型与 API

项目**不会保存任何密钥**，启动时自动读取以下任一来源：

**方式 A：复用 Claude Code 的配置（推荐，本机开箱即用）**

`~/.claude/settings.json` 中 `env` 字段：

```json
{
  "env": {
    "ANTHROPIC_AUTH_TOKEN": "你的 API Key",
    "ANTHROPIC_BASE_URL": "https://openai.szfiu.com",
    "ANTHROPIC_MODEL": "deepseek-v4.1-flash-1214"
  }
}
```

**方式 B：环境变量**

```bash
export ANTHROPIC_AUTH_TOKEN="你的 API Key"
export ANTHROPIC_BASE_URL="https://openai.szfiu.com"
export ANTHROPIC_MODEL="deepseek-v4.1-flash-1214"
```

> 接口需兼容 Anthropic Messages 协议；更换模型时同时修改模型名即可。

### 3. 启动

```bash
python app.py
```

打开浏览器访问 **http://127.0.0.1:8000** 即可看到前端页面。

也可以直接体验命令行版本：

```bash
python weather_agent.py
```

## 🧩 项目结构

```text
evian/
├── app.py                 # FastAPI 后端：/api/chat、/api/chat/stream、/api/health、静态页面
├── weather_agent.py       # LangChain 天气智能体（模型、工具、记忆、结构化输出）
├── agent/
│   └── tools/
│       ├── weather.py     # 实时天气与定位工具（Open-Meteo / 浏览器定位 / IP 定位）
│       └── knowledge.py   # 城市知识库 BM25 检索工具
├── knowledge/cities/      # 深圳/北京/上海/广州 气候与穿衣指南
├── tests/test_tools.py    # 工具层单元测试（pytest）
├── langgraph_demo.py      # LangGraph 最简 StateGraph 入门示例
├── static/
│   ├── index.html         # 前端页面
│   ├── style.css          # 极光主题与全部动效
│   └── app.js             # 对话交互、工具轨迹播放、粒子背景
├── docs/
│   ├── banner.svg         # README 头图
│   └── screenshot.png     # 页面截图
├── requirements.txt
└── .gitignore
```

## 🔌 API 说明

### `GET /api/health`

```json
{ "status": "ok", "model": "deepseek-v4.1-flash-1214" }
```

### `POST /api/chat`

请求：

```json
{
  "message": "我这里的天气怎么样？",
  "thread_id": "demo",
  "user_id": "1",
  "latitude": 22.54,
  "longitude": 114.05
}
```

响应：

```json
{
  "reply": {
    "answer": "深圳当前天气为阴，气温 18.5°C，相对湿度 60%，风速 8.2 km/h。",
    "weather_conditions": "深圳：阴，18.5°C，湿度 60%，风速 8.2 km/h"
  },
  "steps": [
    { "type": "tool_call", "name": "get_user_location", "args": {} },
    { "type": "tool_result", "name": "get_user_location", "content": "深圳" },
    { "type": "tool_call", "name": "get_weather_for_location", "args": { "city": "深圳" } },
    { "type": "tool_result", "name": "get_weather_for_location", "content": "深圳：阴，气温 18.5°C……" }
  ],
  "thread_id": "demo"
}
```

`latitude` / `longitude` 可选：前端在浏览器授权定位后会自动带上；不传时后端通过 IP 定位城市。同一个 `thread_id` 连续请求即可体验上下文记忆。

### `POST /api/chat/stream`（前端使用）

同样的请求体，返回 `text/event-stream`，按顺序推送以下事件：

| 事件 | 数据 | 说明 |
| --- | --- | --- |
| `tool_call` | `{"name": "...", "args": {}}` | 模型开始调用某个工具 |
| `tool_result` | `{"name": "...", "content": "..."}` | 工具返回结果 |
| `delta` | `{"text": "..."}` | 最终 `answer` 字段的增量文本 |
| `final` | `{"reply": {...}, "thread_id": "..."}` | 完整结构化结果，用于收尾与兜底校正 |
| `error` | `{"message": "..."}` | 调用失败原因 |

## 📚 知识库检索（RAG）

知识库位于 `knowledge/cities/*.md`，每个城市一个独立文件。`agent/tools/knowledge.py` 负责：

1. `TextLoader` 读取 Markdown，`RecursiveCharacterTextSplitter(350, 50)` 切分为 chunk；
2. 中文分词（单字 + 双字组合）后构建 `BM25Retriever(k=2)`；
3. 暴露为 `search_knowledge` 工具，模型在回答穿衣、气候、出行建议时自动调用并注明来源。

新增城市：在 `knowledge/cities/` 新建 `<拼音>.md`，并在 `CITY_NAMES` 映射中补充中文名即可。

运行工具测试：

```bash
.venv\Scripts\python.exe -m pytest -q
```

## 📚 这个项目演示了哪些 LangChain 概念？

| 概念 | 代码位置 | 作用 |
| --- | --- | --- |
| `init_chat_model` | `weather_agent.py` | 统一入口创建聊天模型客户端 |
| `@tool` | `weather_agent.py` | 把普通函数包装成模型可调用的工具 |
| `ToolRuntime` + `Context` | `weather_agent.py` | 运行时向工具注入上下文（如 `user_id`） |
| `create_agent` | `weather_agent.py` | 组装模型、提示词、工具、记忆、输出格式 |
| `InMemorySaver` | `weather_agent.py` | 按 `thread_id` 保存多轮对话状态 |
| `ToolStrategy` + `ResponseFormat` | `weather_agent.py` | 约束最终回答为结构化字段 |
| `agent.stream` + SSE | `app.py` | 流式推送模型输出与工具事件 |
| `TextLoader` + `RecursiveCharacterTextSplitter` | `agent/tools/knowledge.py` | 加载并切分知识库为 chunk |
| `BM25Retriever` + 中文分词 | `agent/tools/knowledge.py` | 关键词检索城市穿衣/气候知识 |

## 🗺️ 后续可以做什么

- [x] 接入真实定位与天气 API（浏览器定位 / IP 定位 + Open-Meteo）
- [x] 流式输出（SSE），逐字展示工具调用过程与回答
- [x] 城市气候知识库 RAG（BM25 检索 + 来源标注）
- [ ] 使用 SqliteSaver 持久化对话记忆
- [ ] 增加更多工具：穿衣建议、空气质量、多城市对比
- [ ] 部署到云端（Docker / Railway / Render）

## 📄 License

MIT