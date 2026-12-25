"""工具层单元测试（不依赖模型，不访问真实网络）。"""

import urllib.parse

from agent.tools import weather
from agent.tools.knowledge import search_knowledge


def test_weather_city_suffix_and_format(monkeypatch):
    """带“市”后缀的城市名应去掉后缀再地理编码，并格式化返回天气。"""
    geocode_names = []

    def fake_http_get_json(url, direct=False):
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        if "geocoding" in url:
            name = query.get("name", [""])[0]
            geocode_names.append(name)
            if name != "深圳":
                return {"results": []}
            return {"results": [{"name": "深圳", "latitude": 22.54, "longitude": 114.05}]}
        return {
            "current": {
                "temperature_2m": 18.5,
                "relative_humidity_2m": 60,
                "weather_code": 3,
                "wind_speed_10m": 8.2,
            }
        }

    monkeypatch.setattr(weather, "http_get_json", fake_http_get_json)

    result = weather.get_weather_for_location.invoke({"city": "深圳市"})
    assert geocode_names == ["深圳市", "深圳"]
    assert "深圳：阴" in result
    assert "18.5°C" in result
    assert "相对湿度 60%" in result


def test_knowledge_search_hits_shenzhen():
    """知识检索命中深圳文档并带出来源。"""
    result = search_knowledge.invoke("深圳冬天穿什么")
    assert "knowledge/cities/shenzhen.md" in result
    assert "深圳" in result


def test_weather_agent_exports_compatible():
    """重构后 weather_agent 仍需对外导出 app.py 依赖的名字。"""
    import weather_agent

    for name in ("agent", "Context", "ResponseFormat", "claude_env"):
        assert hasattr(weather_agent, name)
