"""Aurora Weather Agent 的 Web 服务入口。"""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import weather_agent as wa

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
# ToolStrategy 会把结构化输出也伪装成一次工具调用，前端不展示这个内部步骤
INTERNAL_TOOLS = {wa.ResponseFormat.__name__}

app = FastAPI(title="Aurora Weather Agent", version="1.0.0")


class ChatRequest(BaseModel):
    """一次对话请求。"""

    message: str
    thread_id: str = "demo"
    user_id: str = "1"
    latitude: float | None = None
    longitude: float | None = None


def message_text(content) -> str:
    """把消息内容（可能是 thinking + text 块列表）转成纯文本。"""
    if isinstance(content, list):
        return "".join(
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in content
        )
    return str(content)


def build_reply(structured) -> dict:
    """整理结构化输出为前端使用的 reply 对象。"""
    if structured is None:
        return {"answer": "未生成结构化回答，请稍后重试。", "weather_conditions": None}
    conditions = getattr(structured, "weather_conditions", None)
    if str(conditions).strip().lower() in ("none", "null", ""):
        conditions = None
    return {
        "answer": getattr(structured, "answer", str(structured)),
        "weather_conditions": conditions,
    }


def sse_event(event: str, data: dict) -> str:
    """格式化一条 SSE 事件。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class AnswerStreamExtractor:
    """从结构化输出工具调用的 JSON 参数流中增量提取 answer 字段文本。"""

    def __init__(self, field: str = "answer") -> None:
        self.marker = f'"{field}": "'
        self.raw = ""
        self.emitted = 0

    def feed(self, fragment: str) -> str:
        """追加一段 JSON 文本，返回本次新解析出的 answer 文本增量。"""
        self.raw += fragment
        start = self.raw.find(self.marker)
        if start == -1:
            return ""

        i = start + len(self.marker)
        decoded: list[str] = []
        escape_map = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
        while i < len(self.raw):
            char = self.raw[i]
            if char == '"':
                break
            if char == "\\":
                if i + 1 >= len(self.raw):
                    break
                nxt = self.raw[i + 1]
                if nxt == "u":
                    if i + 6 > len(self.raw):
                        break
                    try:
                        decoded.append(chr(int(self.raw[i + 2 : i + 6], 16)))
                    except ValueError:
                        break
                    i += 6
                    continue
                if nxt not in escape_map:
                    break
                decoded.append(escape_map[nxt])
                i += 2
                continue
            decoded.append(char)
            i += 1

        text = "".join(decoded)
        delta = text[self.emitted :]
        self.emitted = len(text)
        return delta


def extract_steps(messages: list) -> list[dict]:
    """把本轮新增消息整理成前端可播放的工具调用轨迹。"""
    steps: list[dict] = []
    for msg in messages:
        kind = type(msg).__name__
        if kind == "AIMessage":
            for tool_call in getattr(msg, "tool_calls", None) or []:
                name = tool_call.get("name", "")
                if name in INTERNAL_TOOLS:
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
            if name in INTERNAL_TOOLS:
                continue
            steps.append({"type": "tool_result", "name": name, "content": message_text(msg.content)})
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
    reply = build_reply(structured)

    all_messages = list(result.get("messages", []))
    new_messages = all_messages[len(history_before):]
    return {
        "reply": reply,
        "steps": extract_steps(new_messages),
        "thread_id": req.thread_id,
    }


@app.post("/api/chat/stream")
def chat_stream(req: ChatRequest) -> StreamingResponse:
    """流式调用天气智能体：实时推送工具调用、工具结果与答案增量。"""
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="消息不能为空")

    config = {"configurable": {"thread_id": req.thread_id}}
    context = wa.Context(user_id=req.user_id, latitude=req.latitude, longitude=req.longitude)

    def generate():
        extractor = AnswerStreamExtractor()
        collecting_answer = False
        try:
            for mode, data in wa.agent.stream(
                {"messages": [{"role": "user", "content": req.message}]},
                config=config,
                context=context,
                stream_mode=["messages", "updates"],
            ):
                if mode == "updates":
                    # 模型节点完成一步后拿到完整的工具调用参数，再推给前端
                    for update in data.values():
                        if not isinstance(update, dict):
                            continue
                        for msg in update.get("messages", []) or []:
                            if type(msg).__name__ != "AIMessage":
                                continue
                            for tool_call in getattr(msg, "tool_calls", None) or []:
                                name = tool_call.get("name", "")
                                if name in INTERNAL_TOOLS:
                                    continue
                                yield sse_event(
                                    "tool_call",
                                    {"name": name, "args": tool_call.get("args", {})},
                                )
                    continue

                msg, _meta = data
                kind = type(msg).__name__
                if kind == "ToolMessage":
                    name = getattr(msg, "name", "")
                    if name in INTERNAL_TOOLS:
                        continue
                    yield sse_event("tool_result", {"name": name, "content": message_text(msg.content)})
                    continue

                for chunk in getattr(msg, "tool_call_chunks", None) or []:
                    name = chunk.get("name")
                    args = chunk.get("args") or ""
                    if name == wa.ResponseFormat.__name__:
                        collecting_answer = True
                        continue
                    if name:
                        collecting_answer = False
                    elif collecting_answer and args:
                        delta = extractor.feed(args)
                        if delta:
                            yield sse_event("delta", {"text": delta})

            state = wa.agent.get_state(config)
            structured = state.values.get("structured_response")
            yield sse_event("final", {"reply": build_reply(structured), "thread_id": req.thread_id})
        except Exception as exc:  # noqa: BLE001
            yield sse_event("error", {"message": f"智能体调用失败: {exc}"})

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/")
def index() -> FileResponse:
    """返回前端页面。"""
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)