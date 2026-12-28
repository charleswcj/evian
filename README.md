![Aurora Data Agent 界面](docs/screenshot.png)

# Aurora Data Agent

> 基于 **LangChain + LangGraph + DeepSeek** 的数据工作区助手：支持普通对话、上传并解析文件（CSV / Excel / JSON / PDF / 文本）；平台使用类问题由模型自主决定检索 BM25 知识库，回答带引用溯源。

## ✨ 功能

- **💬 普通对话**：直接回答通用问题，不调用工具
- **📎 上传解析**：对话输入框左侧回形针上传文件（保存到 `data_workspace/`，单文件 20MB），支持 CSV / Excel / JSON / PDF 文本层 / TXT / Markdown；自动识别 UTF-8 / GB18030 / UTF-16 编码
- **🔍 文件工具**：`list_files`、`read_file`、`search_file_content`（按关键词定位 PDF 页码 / 行号）、`analyze_dataset`（行列数、字段类型、缺失值、数值统计、预览）
- **📚 自主知识库检索**：单一智能体同时持有文件工具与 `search_knowledge`，由模型根据问题自主判断：平台使用/支持格式等帮助问题检索 `knowledge/guides/`，文件问题只用文件工具
- **🛡️ 工具纪律**：`ToolCallLimitMiddleware` 限制 `list_files` 每轮 1 次、总工具调用 ≤6；`ModelCallLimitMiddleware` 模型调用 ≤8
- **📎 引用溯源**：回答输出 `citations`（`文件路径#第N页` / `文件路径:第N行` / 知识库文件路径），前端展示来源标签
- **🧪 基线评测**：`eval/golden_cases.json` 8 条用例，统计通过率、引用命中率、工具纪律、耗时与 Token
- **⚡ 流式输出与 Markdown 渲染**：SSE 推送工具调用、结果与答案增量；回答支持加粗、列表、表格、代码块的安全 Markdown 渲染
- **🎨 前端**：Gemini 风格界面，支持浅色 / 深色主题与移动端

## 🚀 启动

```bash
pip install -r requirements.txt
python app.py
```

浏览器打开 **http://127.0.0.1:8000**。

模型配置读取 `~/.claude/settings.json` 的 `env`（`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`、`ANTHROPIC_MODEL`），或使用同名环境变量。

## 🧩 结构

```text
evian/
├── app.py                     # FastAPI：/api/chat/stream、/api/files/upload、/api/knowledge
├── data_agent.py              # 单一智能体：系统提示词、工具、中间件、结构化输出
├── agent/tools/
│   ├── file_tools.py          # 工作区读取、PDF 提取、关键词搜索、数据集分析
│   └── knowledge.py           # BM25 知识库检索
├── knowledge/guides/          # 平台知识库文档（功能调度/上传格式/PDF/数据分析）
├── samples/eval_corpus/       # 评测语料
├── eval/                      # golden_cases.json、scorer.py、run_eval.py
├── data_workspace/            # 上传文件保存目录（gitignore）
├── static/                    # 前端页面、样式、markdown.js、app.js
├── tests/                     # pytest 单元测试
└── requirements.txt
```

## 🔌 API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/knowledge` | 知识库文档 |
| POST | `/api/files/upload?path=` | 上传文件 |
| POST | `/api/chat` | 非流式对话 |
| POST | `/api/chat/stream` | SSE 流式对话（`tool_call` / `tool_result` / `delta` / `final` / `error`） |

## 🧪 测试与评测

```bash
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe eval/run_eval.py
```

评测报告输出到 `eval/reports/latest.json`（已 gitignore，每次运行自动生成）。
