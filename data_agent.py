"""Aurora Data Agent：支持普通对话、文件解析，并由模型自主决定是否检索知识库。"""

import json
import os
from dataclasses import dataclass
from pathlib import Path

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain.agents.structured_output import ToolStrategy
from langchain.chat_models import init_chat_model
from langgraph.checkpoint.memory import InMemorySaver

from agent.tools.file_tools import analyze_dataset, list_files, read_file, search_file_content
from agent.tools.knowledge import search_knowledge

SYSTEM_PROMPT = """你是一位严谨、专业的数据工作区助手，可以进行普通对话，也可以解析用户上传到数据工作区的文件（CSV / Excel / JSON / PDF / 文本）。

可用工具：
- list_files：列出数据工作区目录（仅在用户询问工作区有哪些文件时使用，最多调用一次）
- read_file：读取指定文件内容预览
- search_file_content：在 PDF / 文本 / CSV / Excel 中按关键词搜索，返回命中的页码或行号及上下文
- analyze_dataset：分析数据集文件，返回行列数、字段类型、统计与前几行预览
- search_knowledge：检索平台使用说明与帮助文档知识库（功能说明、上传方式、支持格式、常见问题等）

工具调度规则（由你根据用户问题自主判断是否调用）：
1. 普通聊天、自我介绍、通用知识问题：直接回答，不调用任何工具。
2. 用户明确提到文件名/路径、刚上传了文件、询问文件内容或数据时：只使用文件工具（list_files / read_file / search_file_content / analyze_dataset），不要调用 search_knowledge。
3. 用户询问平台自身如何使用、功能说明、平台支持哪些文件格式/扩展名、上传方式、平台知识库等帮助类问题时（即使问题里出现“上传”“文件”等词），属于平台帮助问题：必须先调用 search_knowledge 检索平台知识库，再依据检索结果回答并引用来源；禁止调用 list_files / read_file / search_file_content / analyze_dataset。
4. 已知文件路径时直接调用 read_file / search_file_content / analyze_dataset，不要先调用 list_files；不要为了“看看有什么”主动扫描目录。
5. 不要重复调用相同工具和相同参数；单次回答工具调用不超过 4 次。信息足够时立即作答。
6. 只依据工具返回的真实内容作答，不编造字段、数值或条款；工具未找到时直接说明“未找到相关内容”，不要罗列无关文件。
7. 涉及 PDF 或长文档条款时，先用 search_file_content 搜索关键词定位页码/行号，必要时用 read_file 查看相关页；扫描版无文本层时如实说明。
8. 引用溯源：引用工作区文件时 citations 写「文件路径#第N页」或「文件路径:第N行」；引用知识库时写知识库文件路径（如 knowledge/guides/upload_guide.md）；未引用时留空。answer 中简要注明来源。
9. answer 先给结论、再给依据，简洁客观、分点清晰；不要复述工具调用日志、目录清单或思考过程。
10. details 可选，只填一句面向用户的结论摘要；不要写“空引用说明”、规则解释、工具过程等元信息，没有则留空。
11. 每次回答都必须通过结构化响应格式输出（answer 字段必填）。"""


@dataclass
class Context:
    """自定义运行时上下文模式。"""
    user_id: str


@dataclass
class ResponseFormat:
    """智能体的响应模式。"""
    # 对用户请求的正式回答（必填）
    answer: str
    # 补充摘要（可选）
    details: str | None = None
    # 引用来源列表，格式：文件路径#第N页 / 文件路径:第N行 / 知识库文件路径（可选）
    citations: list[str] | None = None


def load_claude_env() -> dict:
    """读取模型与 API 配置：优先 ~/.claude/settings.json，缺失时回退环境变量。"""
    env: dict = {}
    settings_path = Path.home() / ".claude" / "settings.json"
    if settings_path.exists():
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        env.update(settings.get("env", {}))

    for key in ("ANTHROPIC_MODEL", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN"):
        if not env.get(key) and os.environ.get(key):
            env[key] = os.environ[key]
    return env


claude_env = load_claude_env()

model = init_chat_model(
    claude_env["ANTHROPIC_MODEL"],
    model_provider="anthropic",
    base_url=claude_env["ANTHROPIC_BASE_URL"],
    api_key=claude_env["ANTHROPIC_AUTH_TOKEN"],
    temperature=0.3,
    timeout=30,
    max_tokens=1200,
)

checkpointer = InMemorySaver()

FILE_TOOLS = [list_files, read_file, search_file_content, analyze_dataset]
TOOLS = FILE_TOOLS + [search_knowledge]

middleware = [
    ToolCallLimitMiddleware(tool_name="list_files", run_limit=1, exit_behavior="continue"),
    ToolCallLimitMiddleware(run_limit=6, exit_behavior="continue"),
    ModelCallLimitMiddleware(run_limit=8, exit_behavior="end"),
]

agent = create_agent(
    model=model,
    system_prompt=SYSTEM_PROMPT,
    tools=TOOLS,
    context_schema=Context,
    response_format=ToolStrategy(ResponseFormat),
    checkpointer=checkpointer,
    middleware=middleware,
)


def get_agent():
    """返回统一的智能体实例（是否检索知识库由模型自主决定）。"""
    return agent


if __name__ == "__main__":
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "你好，请介绍一下你能做什么"}]},
        config={"configurable": {"thread_id": "cli-demo"}},
        context=Context(user_id="1"),
    )
    print(result["structured_response"])
