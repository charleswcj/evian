![Aurora Catalog 血缘工作台](docs/catalog-lineage.png)

# Aurora Data Platform

> 面向数据工作的内部 Web 工作台：**元数据目录 + 表级有向血缘图**，并保留数据工作区对话助手（`/assistant`）。

## ✨ 数据目录与血缘工作台

- **库表搜索**：左侧边栏按库名 / 表名关键字搜索，支持按分层（采集层 / 中台 / 应用层）与业务域过滤
- **表详情**：概览（分层、域、上下游数量、标签）、列信息、任务记录（关联任务名与原始 SQL）
- **表级血缘 DAG**：Cytoscape + dagre 分层布局，按层着色、当前表高亮、边按 `加工 / 同步` 着色并带标签；支持 `直连 / 含间接` 切换、深度 2~5 层、层内重排、点击节点跳转
- **真实数据库连接**：在页面点「数据库连接」填写 Navicat 中连接的数据库信息（MySQL / PostgreSQL / SQLite / SQL Server），测试连接后自动扫描真实库表、字段、视图
- **视图血缘**：自动读取数据库视图定义，用 `sqlglot` 解析生成「视图 ← 源表」血缘边（relation_type=加工）
- **存储**：本地 SQLite `data_catalog/catalog.db` 只保存扫描结果（gitignore）；连接信息保存在 `data_catalog/connection.json`（gitignore，不进 git）
- **不内置写死的示例数据**：首次打开为空，连接你的数据库并同步后展示真实内容

![数据目录概览](docs/catalog-overview.png)

## 🔌 数据目录 API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/catalog/meta` | 表数、边数、分层与域统计 |
| GET | `/api/catalog/tables?keyword=&layer=&domain=&page=` | 搜索 / 分页列出表 |
| GET | `/api/catalog/tables/{id}` | 表详情、列信息、任务记录 |
| GET | `/api/catalog/tables/{id}/lineage?mode=direct\|indirect&depth=3` | 表级血缘子图 |
| GET | `/api/catalog/connection` | 当前连接配置（不返回密码） |
| POST | `/api/catalog/connection/test` | 测试数据库连接 |
| POST | `/api/catalog/connection` | 保存连接并同步真实库表 / 字段 / 视图血缘 |
| POST | `/api/catalog/connection/sync` | 用已保存的连接重新同步 |
| DELETE | `/api/catalog/connection` | 清除已保存的连接配置 |

### 真实数据库连接

启动后打开 http://127.0.0.1:8000/ ，点击左侧「数据库连接」：
1. 选择数据库类型（MySQL / PostgreSQL / SQLite / SQL Server）
2. 填写主机、端口、数据库名、用户名、密码（SQLite 填文件路径）
3. 点「测试连接」确认，再点「保存并同步表结构」
4. 同步完成即可在左侧看到真实库表和字段，视图会自动生成血缘关系

## 🚀 启动

```bash
pip install -r requirements.txt
python app.py
```

- 数据目录工作台：**http://127.0.0.1:8000/**
- 数据工作区对话助手：**http://127.0.0.1:8000/assistant**

模型配置读取 `~/.claude/settings.json` 的 `env`（`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`、`ANTHROPIC_MODEL`），或使用同名环境变量（仅对话助手需要）。

## 🧩 结构

```text
evian/
├── app.py                     # FastAPI：数据目录路由 + 对话/上传/知识库接口
├── catalog/
│   ├── db.py                  # 本地目录库表结构（meta_table / lineage_edge / import_log）
│   ├── service.py             # 元数据查询、sqlglot SQL 解析、BFS 血缘查询
│   ├── connector.py           # 真实数据库连接、库表/视图扫描、连接配置本地保存
│   └── router.py              # /api/catalog/* 路由
├── data_agent.py              # 数据工作区对话助手（LangChain 单一智能体）
├── agent/tools/               # 文件解析、BM25 知识库检索
├── knowledge/guides/          # 平台知识库文档
├── samples/eval_corpus/       # 对话助手评测语料
├── static/
│   ├── catalog.html/.css/.js  # 数据目录与血缘工作台前端
│   ├── vendor/                # Cytoscape + dagre + cytoscape-dagre 本地文件
│   └── index.html/.css/.js    # 对话助手前端（/assistant）
├── data_catalog/              # SQLite 数据库目录（gitignore）
├── data_workspace/            # 上传文件保存目录（gitignore）
├── eval/                      # 对话助手评测体系
└── tests/                     # pytest（含 tests/test_catalog.py）
```

## 🧪 测试与评测

```bash
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe eval/run_eval.py
```

## 🗺️ 后续计划

- [ ] 列级血缘
- [ ] 权限控制与审计
- [ ] 定时刷新 / 对接调度系统（Airflow / DolphinScheduler）
- [ ] 血缘导出（CSV / 图片）与全库报表
