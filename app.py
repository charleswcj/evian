"""Aurora 数据平台入口：数据目录与血缘工作台 + 数据工作区助手。"""

import json
import re
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import data_agent as da
from agent.tools import file_tools
from agent.tools.knowledge import GUIDE_TITLES, KNOWLEDGE_DIR, load_chunks
from catalog.router import router as catalog_router

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
INTERNAL_TOOLS = {da.ResponseFormat.__name__}

app = FastAPI(title="Aurora Data Platform", version="4.0.0")
app.include_router(catalog_router)


class ChatRequest(BaseModel):
    """一次对话请求。"""

    message: str
    thread_id: str = "demo"
    user_id: str = "1"


def message_text(content) -> str:
    """把消息内容（可能是 thinking + text 块列表）转成纯文本。"""
    if isinstance(content, list):
        return "".join(
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in content
        )
    return str(content)


def normalize_optional(value) -> str | None:
    """规范可选字符串字段，把 null/空串转为 None。"""
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in ("none", "null", ""):
        return None
    return text


def last_ai_text(messages: list) -> str:
    """兜底提取最后一条 AIMessage 的文本内容（模型偶尔未走结构化输出时使用）。"""
    for msg in reversed(messages or []):
        if type(msg).__name__ != "AIMessage":
            continue
        content = msg.content
        if isinstance(content, list):
            text = "".join(
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ).strip()
        else:
            text = str(content).strip()
        if text:
            return text
    return ""


def normalize_citations(value) -> list[str]:
    """规范引用来源列表，并补全「:第N行」「#第N页」格式。"""
    if not value:
        return []
    if isinstance(value, str):
        value = [value]
    result = []
    for item in value:
        text = str(item).strip()
        if not text or text.lower() in ("none", "null"):
            continue
        if re.match(r"^.+?:\d+$", text):
            path, number = text.rsplit(":", 1)
            text = f"{path}:第{number}行"
        elif re.match(r"^.+?#\d+$", text):
            path, number = text.rsplit("#", 1)
            text = f"{path}#第{number}页"
        result.append(text)
    return result


def build_reply(structured, messages: list | None = None) -> dict:
    """整理结构化输出为前端使用的 reply 对象；缺少结构化结果时回退到模型文本。"""
    if structured is None:
        fallback = last_ai_text(messages or [])
        return {"answer": fallback or "未生成回答，请稍后重试。", "details": None, "citations": []}
    return {
        "answer": getattr(structured, "answer", str(structured)),
        "details": normalize_optional(getattr(structured, "details", None)),
        "citations": normalize_citations(getattr(structured, "citations", None)),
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
    """把本轮新增消息整理成工具调用轨迹。"""
    steps: list[dict] = []
    for msg in messages:
        kind = type(msg).__name__
        if kind == "AIMessage":
            for tool_call in getattr(msg, "tool_calls", None) or []:
                name = tool_call.get("name", "")
                if name in INTERNAL_TOOLS:
                    continue
                steps.append({"type": "tool_call", "name": name, "args": tool_call.get("args", {})})
        elif kind == "ToolMessage":
            name = getattr(msg, "name", "")
            if name in INTERNAL_TOOLS:
                continue
            steps.append({"type": "tool_result", "name": name, "content": message_text(msg.content)})
    return steps


def knowledge_overview() -> dict:
    """汇总知识库文档与片段数。"""
    chunks = load_chunks()
    counts: dict[str, int] = {}
    for chunk in chunks:
        source = chunk.metadata.get("source", "")
        counts[source] = counts.get(source, 0) + 1

    docs = []
    for md_file in sorted(KNOWLEDGE_DIR.glob("*.md")):
        source = f"knowledge/guides/{md_file.name}"
        docs.append(
            {
                "title": GUIDE_TITLES.get(md_file.stem, md_file.stem),
                "filename": source,
                "chunks": counts.get(source, 0),
                "content": md_file.read_text(encoding="utf-8"),
            }
        )
    return {"total_docs": len(docs), "total_chunks": len(chunks), "docs": docs}


@app.get("/api/health")
def health() -> dict:
    """健康检查。"""
    return {"status": "ok", "app": "Aurora Data Agent", "model": da.claude_env.get("ANTHROPIC_MODEL", "")}


@app.get("/api/knowledge")
def knowledge() -> dict:
    """返回知识库文档与统计。"""
    return knowledge_overview()


@app.post("/api/files/upload")
async def upload_file_api(path: str = "", file: UploadFile = File(...)) -> dict:
    """上传文件到数据工作区，供对话解析。"""
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件大小不能超过 20MB")
    try:
        saved = file_tools.save_upload(path, file.filename or "upload.bin", content)
        return {"ok": True, "path": saved}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------- 智能体对话 ----------
@app.post("/api/chat")
def chat(req: ChatRequest) -> dict:
    """非流式对话接口。"""
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="消息不能为空")

    config = {"configurable": {"thread_id": req.thread_id}}
    agent = da.get_agent()
    try:
        result = agent.invoke(
            {"messages": [{"role": "user", "content": req.message}]},
            config=config,
            context=da.Context(user_id=req.user_id),
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"智能体调用失败: {exc}") from exc

    return {
        "reply": build_reply(result.get("structured_response"), result.get("messages", [])),
        "steps": extract_steps(result.get("messages", [])),
        "thread_id": req.thread_id,
    }


@app.post("/api/chat/stream")
def chat_stream(req: ChatRequest) -> StreamingResponse:
    """流式对话：推送工具调用、结果与答案增量。"""
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="消息不能为空")

    config = {"configurable": {"thread_id": req.thread_id}}
    context = da.Context(user_id=req.user_id)
    agent = da.get_agent()

    def generate():
        extractor = AnswerStreamExtractor()
        collecting_answer = False
        try:
            for mode, data in agent.stream(
                {"messages": [{"role": "user", "content": req.message}]},
                config=config,
                context=context,
                stream_mode=["messages", "updates"],
            ):
                if mode == "updates":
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
                    if name == da.ResponseFormat.__name__:
                        collecting_answer = True
                        continue
                    if name:
                        collecting_answer = False
                    elif collecting_answer and args:
                        delta = extractor.feed(args)
                        if delta:
                            yield sse_event("delta", {"text": delta})

            state = agent.get_state(config)
            values = state.values
            structured = values.get("structured_response")
            yield sse_event(
                "final",
                {"reply": build_reply(structured, values.get("messages", [])), "thread_id": req.thread_id},
            )
        except Exception as exc:  # noqa: BLE001
            yield sse_event("error", {"message": f"智能体调用失败: {exc}"})

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/")
def index() -> FileResponse:
    """返回数据目录与血缘工作台页面。"""
    return FileResponse(
        STATIC_DIR / "catalog.html",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@app.get("/assistant")
def assistant_page() -> FileResponse:
    """返回数据工作区助手页面。"""
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)