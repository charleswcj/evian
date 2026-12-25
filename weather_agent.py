# ============================================
# 第 1 步：定义系统提示词（System Prompt）
# ============================================
SYSTEM_PROMPT = """你是一位严谨、专业的天气预报助手。

你可以使用三个工具：

- get_weather_for_location：用于获取指定城市的实时天气
- get_user_location：用于获取用户所在的位置
- search_knowledge：用于检索城市气候、穿衣与出行建议知识库

请严格遵守以下要求：
1. 只依据工具返回的真实数据作答，不要编造或夸大任何天气信息。
2. 不要使用双关语、玩笑、夸张修辞或网络流行语，语气客观、专业、简洁。
3. 回答实时天气时需清晰包含：地点、天气状况、气温、相对湿度、风速等关键信息；数据缺失时如实说明。
4. 如果用户询问天气但没有说明地点，且能从问题判断是询问其所在地，请先调用 get_user_location 获取位置。
5. 如果工具返回查询失败，请如实告知失败原因，不要猜测天气。
6. 如果用户询问穿衣、气候特点、出行建议等非实时天气问题，先调用 search_knowledge 检索，再依据检索结果回答并注明来源文件。"""

# ============================================
# 第 2 步：创建工具（Tools）
# ============================================
from agent.tools.knowledge import search_knowledge
from agent.tools.weather import Context, get_user_location, get_weather_for_location


# ============================================
# 第 3 步：配置模型（Configure your model）
# ============================================
import json
import os
from dataclasses import dataclass
from pathlib import Path

from langchain.chat_models import init_chat_model


def load_claude_env() -> dict:
    """读取模型与 API 配置。

    优先使用 ~/.claude/settings.json 中的 env 配置，缺失时回退到系统环境变量，
    避免把密钥写死在代码里。
    """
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
    temperature=0.5,
    timeout=10,
    max_tokens=1000,
)

# ============================================
# 第 4 步：定义响应格式（Response Format）
# ============================================
@dataclass
class ResponseFormat:
    """智能体的响应模式。"""
    # 客观准确的天气回答（必填）
    answer: str
    # 如果可用，提供天气实况补充信息
    weather_conditions: str | None = None


# ============================================
# 第 5 步：添加记忆（Add memory）
# ============================================
from langgraph.checkpoint.memory import InMemorySaver

checkpointer = InMemorySaver()


# ============================================
# 第 6 步：创建并运行智能体（Create and run the agent）
# ============================================
from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy

agent = create_agent(
    model=model,
    system_prompt=SYSTEM_PROMPT,
    tools=[get_user_location, get_weather_for_location, search_knowledge],
    context_schema=Context,
    response_format=ToolStrategy(ResponseFormat),
    checkpointer=checkpointer,
)

if __name__ == "__main__":
    # thread_id 是给定对话的唯一标识符。
    config = {"configurable": {"thread_id": "1"}}

    print("=== 第 1 轮 ===")
    response = agent.invoke(
        {"messages": [{"role": "user", "content": "我这里的天气怎么样？"}]},
        config=config,
        context=Context(user_id="1"),
    )
    print(response["structured_response"])

    # 使用相同的 thread_id 继续对话，智能体能记住上一轮内容。
    print("=== 第 2 轮（同一 thread_id） ===")
    response = agent.invoke(
        {"messages": [{"role": "user", "content": "谢谢！"}]},
        config=config,
        context=Context(user_id="1"),
    )
    print(response["structured_response"])


