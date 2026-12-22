# ============================================
# 第 1 步：定义系统提示词（System Prompt）
# ============================================
SYSTEM_PROMPT = """你是一位专业的天气预报员，说话喜欢用双关语。

你可以使用两个工具：

- get_weather_for_location：用于获取指定城市的天气
- get_user_location：用于获取用户所在的位置

如果用户询问天气，请确保你清楚他的位置。如果你能从问题中判断他指的是自己所在的地方，请使用 get_user_location 工具来获取他的位置。"""

# ============================================
# 第 2 步：创建工具（Tools）
# ============================================
from dataclasses import dataclass

from langchain.tools import ToolRuntime, tool


@dataclass
class Context:
    """自定义运行时上下文模式。"""
    user_id: str


@tool
def get_weather_for_location(city: str) -> str:
    """获取指定城市的天气。"""
    return f"It's always sunny in {city}!"


@tool
def get_user_location(runtime: ToolRuntime[Context]) -> str:
    """根据用户 ID 检索用户信息。"""
    user_id = runtime.context.user_id
    return "Florida" if user_id == "1" else "SF"


# ============================================
# 第 3 步：配置模型（Configure your model）
# ============================================
import json
import os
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
    # 幽默的回答（必填）
    punny_response: str
    # 如果可用，提供有关天气的任何有趣信息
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
    tools=[get_user_location, get_weather_for_location],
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


