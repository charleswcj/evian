"""Aurora Weather Agent 的 Web 服务入口。"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import weather_agent as wa

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Aurora Weather Agent", version="1.0.0")


class ChatRequest(BaseModel):
    """一次对话请求。"""

    message: str
    thread_id: str = "demo"
    user_id: str = "1"
    latitude: float | None = None
    longitude: float | None = None


def extract_steps(messages: list) -> list[dict]:
    """把本轮新增消息整理成前端可播放的工具调用轨迹。"""
    steps: list[dict] = []
    # ToolStrategy 会把结构化输出也伪装成一次工具调用，前端不展示这个内部步骤
    internal_tools = {wa.ResponseFormat.__name__}
    for msg in messages:
        kind = type(msg).__name__
        if kind == "AIMessage":
            for tool_call in getattr(msg, "tool_calls", None) or []:
                name = tool_call.get("name", "")
                if name in internal_tools:
                    continue
                steps.append(
                    {
                        "type": "tool_call",
                        "name": name,
                        "args": tool_call.get("args", {}),
                    }
                )
        elif kind == "ToolMessage":
            name = getattr(msg, "name", "")
            if name in internal_tools:
                continue
            content = msg.content
            if isinstance(content, list):
                # 兼容模型返回 thinking + text 块的情况
                content = "".join(
                    block.get("text", "") if isinstance(block, dict) else str(block)
                    for block in content
                )
            steps.append({"type": "tool_result", "name": getattr(msg, "name", ""), "content": str(content)})
    return steps


def get_history(config: dict) -> list:
    """读取某个 thread 已有的历史消息，失败时返回空列表。"""
    try:
        state = wa.agent.get_state(config)
        return list(state.values.get("messages", []))
    except Exception:
        return []


@app.get("/api/health")
def health() -> dict:
    """健康检查。"""
    return {"status": "ok", "model": wa.claude_env.get("ANTHROPIC_MODEL", "")}


@app.post("/api/chat")
def chat(req: ChatRequest) -> dict:
    """调用天气智能体并返回结构化结果与工具调用轨迹。"""
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="消息不能为空")

    config = {"configurable": {"thread_id": req.thread_id}}
    history_before = get_history(config)

    try:
        result = wa.agent.invoke(
            {"messages": [{"role": "user", "content": req.message}]},
            config=config,
            context=wa.Context(
                user_id=req.user_id,
                latitude=req.latitude,
                longitude=req.longitude,
            ),
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"智能体调用失败: {exc}") from exc

    structured = result.get("structured_response")
    conditions = getattr(structured, "weather_conditions", None)
    if str(conditions).strip().lower() in ("none", "null", ""):
        conditions = None
    reply = {
        "punny_response": getattr(structured, "punny_response", str(structured)),
        "weather_conditions": conditions,
    }

    all_messages = list(result.get("messages", []))
    new_messages = all_messages[len(history_before):]
    return {
        "reply": reply,
        "steps": extract_steps(new_messages),
        "thread_id": req.thread_id,
    }


@app.get("/")
def index() -> FileResponse:
    """返回前端页面。"""
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)