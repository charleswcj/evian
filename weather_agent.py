# ============================================
# 第 1 步：定义系统提示词（System Prompt）
# ============================================
SYSTEM_PROMPT = """你是一位严谨、专业的天气预报助手。

你可以使用两个工具：

- get_weather_for_location：用于获取指定城市的天气
- get_user_location：用于获取用户所在的位置

请严格遵守以下要求：
1. 只依据工具返回的真实数据作答，不要编造或夸大任何天气信息。
2. 不要使用双关语、玩笑、夸张修辞或网络流行语，语气客观、专业、简洁。
3. 回答需清晰包含：地点、天气状况、气温、相对湿度、风速等关键信息；数据缺失时如实说明。
4. 如果用户询问天气但没有说明地点，且能从问题判断是询问其所在地，请先调用 get_user_location 获取位置。
5. 如果工具返回查询失败，请如实告知失败原因，不要猜测天气。"""

# ============================================
# 第 2 步：创建工具（Tools）
# ============================================
import json
import urllib.parse
import urllib.request
from dataclasses import dataclass

from langchain.tools import ToolRuntime, tool


@dataclass
class Context:
    """自定义运行时上下文模式。"""
    user_id: str
    # 浏览器定位授权后传入的经纬度，为空时回退到 IP 定位
    latitude: float | None = None
    longitude: float | None = None


# WMO 天气代码 -> 中文天气描述
WMO_WEATHER_CODES = {
    0: "晴",
    1: "大部晴朗",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "雾凇",
    51: "小毛毛雨",
    53: "毛毛雨",
    55: "大毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    80: "阵雨",
    81: "强阵雨",
    82: "暴雨",
    95: "雷暴",
    96: "雷暴伴冰雹",
    99: "强雷暴伴冰雹",
}


def http_get_json(url: str, direct: bool = False) -> dict:
    """发送 GET 请求并解析 JSON 响应；direct=True 时绕过系统代理。"""
    request = urllib.request.Request(url, headers={"User-Agent": "evian-weather-agent/1.0"})
    if direct:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        response = opener.open(request, timeout=10)
    else:
        response = urllib.request.urlopen(request, timeout=10)
    with response:
        return json.loads(response.read().decode("utf-8"))


def ip_locate() -> str:
    """通过 IP 定位城市：优先中文接口，失败时回退 ipinfo.io。"""
    try:
        # 绕过系统代理，避免代理出口导致定位到代理服务器所在国家/地区
        request = urllib.request.Request("https://myip.ipip.net", headers={"User-Agent": "Mozilla/5.0"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=8) as response:
            text = response.read().decode("utf-8")
        if "来自于：" in text:
            parts = text.split("来自于：", 1)[1].strip().split()
            if len(parts) >= 3:
                return parts[2]
            if parts:
                return parts[-1]
    except Exception:  # noqa: BLE001
        pass

    try:
        ip_data = http_get_json("https://ipinfo.io/json", direct=True)
        loc = ip_data.get("loc", "")
        if "," in loc:
            lat, lon = (float(part) for part in loc.split(",", 1))
            city = reverse_geocode(lat, lon)
            if city:
                return city
        if ip_data.get("city"):
            return ip_data["city"]
    except Exception:  # noqa: BLE001
        pass
    return ""


def reverse_geocode(latitude: float, longitude: float) -> str:
    """根据经纬度反查城市名（BigDataCloud 免费接口）。"""
    query = urllib.parse.urlencode(
        {"latitude": latitude, "longitude": longitude, "localityLanguage": "zh"}
    )
    data = http_get_json(f"https://api.bigdatacloud.net/data/reverse-geocode-client?{query}", direct=True)
    return data.get("city") or data.get("locality") or data.get("principalSubdivision") or ""


@tool
def get_weather_for_location(city: str) -> str:
    """获取指定城市的实时天气（Open-Meteo 免费接口）。"""
    # Open-Meteo 地理编码对“深圳市”这类带行政后缀的名字不友好，去掉后缀再试一次
    candidates = [city]
    for suffix in ("市", "区", "县", "省"):
        if city.endswith(suffix) and len(city) > 1:
            candidates.append(city[:-1])
            break

    location = None
    for name in candidates:
        query = urllib.parse.urlencode({"name": name, "count": 1, "language": "zh", "format": "json"})
        try:
            geo_data = http_get_json(f"https://geocoding-api.open-meteo.com/v1/search?{query}", direct=True)
        except Exception as exc:  # noqa: BLE001
            return f"查询「{city}」地理信息失败：{exc}"
        results = geo_data.get("results") or []
        if results:
            location = results[0]
            break

    if not location:
        return f"未找到城市「{city}」的地理信息。"

    weather_query = urllib.parse.urlencode(
        {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
            "timezone": "auto",
        }
    )
    try:
        weather_data = http_get_json(f"https://api.open-meteo.com/v1/forecast?{weather_query}", direct=True)
    except Exception as exc:  # noqa: BLE001
        return f"查询「{city}」天气失败：{exc}"

    current = weather_data["current"]
    code = current.get("weather_code", 0)
    description = WMO_WEATHER_CODES.get(code, f"天气代码 {code}")
    return (
        f"{location['name']}：{description}，气温 {current['temperature_2m']}°C，"
        f"相对湿度 {current['relative_humidity_2m']}%，风速 {current['wind_speed_10m']} km/h"
    )


@tool
def get_user_location(runtime: ToolRuntime[Context]) -> str:
    """获取用户所在位置：优先使用浏览器定位经纬度，其次通过 IP 定位。"""
    context = runtime.context
    if context.latitude is not None and context.longitude is not None:
        try:
            city = reverse_geocode(context.latitude, context.longitude)
            if city:
                return city
        except Exception:  # noqa: BLE001
            pass

    try:
        city = ip_locate()
        if city:
            return city
    except Exception:  # noqa: BLE001
        pass
    return "未知位置"


# ============================================
# 第 3 步：配置模型（Configure your model）
# ============================================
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


