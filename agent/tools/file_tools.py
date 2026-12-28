"""数据工作区文件读取与数据集分析工具（只读工具 + 上传）。"""

import json
import re
from pathlib import Path

import pandas as pd
from langchain.tools import tool
from pypdf import PdfReader

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_ROOT = PROJECT_ROOT / "data_workspace"

TEXT_ENCODINGS = ("utf-8-sig", "gb18030", "utf-16")
BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".zip", ".rar", ".7z",
    ".doc", ".docx", ".ppt", ".pptx", ".mp3", ".mp4", ".exe", ".dll",
}


def ensure_workspace() -> Path:
    """确保数据工作区目录存在。"""
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    return DATA_ROOT


def resolve_path(rel_path: str) -> Path:
    """把相对路径解析到数据工作区内的绝对路径，阻止越界访问。"""
    ensure_workspace()
    raw = (rel_path or "").strip().replace("\\", "/").lstrip("/")
    candidate = (DATA_ROOT / raw).resolve()
    root = DATA_ROOT.resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError("路径超出数据工作区范围")
    return candidate


def to_rel(path: Path) -> str:
    """转换为工作区内的相对 POSIX 路径。"""
    root = DATA_ROOT.resolve()
    if path.resolve() == root:
        return ""
    return path.resolve().relative_to(root).as_posix()


def list_entries(rel_path: str = "") -> list[dict]:
    """列出目录下的一级文件和文件夹。"""
    target = resolve_path(rel_path)
    if not target.exists():
        raise FileNotFoundError(f"路径不存在：{rel_path}")
    if not target.is_dir():
        raise NotADirectoryError(f"不是文件夹：{rel_path}")
    entries = []
    for child in target.iterdir():
        stat = child.stat()
        entries.append(
            {
                "name": child.name,
                "path": to_rel(child),
                "type": "folder" if child.is_dir() else "file",
                "size": 0 if child.is_dir() else stat.st_size,
                "modified": stat.st_mtime,
            }
        )
    entries.sort(key=lambda item: (item["type"] != "folder", item["name"].lower()))
    return entries


def save_upload(folder: str, filename: str, content: bytes) -> str:
    """保存上传文件到指定文件夹。"""
    target_dir = resolve_path(folder)
    if not target_dir.exists() or not target_dir.is_dir():
        raise FileNotFoundError(f"目标文件夹不存在：{folder}")
    safe_name = Path(filename).name
    if not safe_name:
        raise ValueError("文件名无效")
    destination = target_dir / safe_name
    destination.write_bytes(content)
    return to_rel(destination)


def decode_bytes(raw: bytes) -> str:
    """按常见中文编码依次尝试解码字节内容。"""
    for encoding in TEXT_ENCODINGS:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def extract_pdf_pages(path: str) -> list[dict]:
    """提取 PDF 每页文本，返回 [{"page": 页码, "text": 文本}]。"""
    target = resolve_path(path)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")
    reader = PdfReader(str(target))
    pages = []
    for index, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            text = ""
        pages.append({"page": index, "text": text.strip()})
    return pages


def read_text_file(path: str, max_chars: int = 6000) -> str:
    """读取文件内容（文本自动识别编码，PDF 提取文本层，超长截断）。"""
    target = resolve_path(path)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")
    suffix = target.suffix.lower()
    if suffix == ".pdf":
        pages = extract_pdf_pages(path)
        non_empty = [page for page in pages if page["text"]]
        if not non_empty:
            return (
                f"该 PDF 共 {len(pages)} 页，但没有可提取的文本层（可能是扫描版图片 PDF），"
                "当前无法解析正文，请转换为 TXT/Markdown 或可复制文本的 PDF 后重试。"
            )
        parts = [f"--- 第 {page['page']} 页 ---\n{page['text']}" for page in non_empty]
        return ("\n\n".join(parts))[:max_chars]
    if suffix in BINARY_SUFFIXES:
        return f"该文件为二进制类型（{suffix}，{target.stat().st_size} 字节），不支持文本预览。"
    if suffix in (".xlsx", ".xls"):
        frame = pd.read_excel(target)
        return frame.head(30).to_string(index=False)
    raw = target.read_bytes()
    if suffix == ".json":
        data = json.loads(decode_bytes(raw))
        return json.dumps(data, ensure_ascii=False, indent=2)[:max_chars]
    return decode_bytes(raw)[:max_chars]


def _search_file_content(path: str, query: str) -> str:
    """在 PDF / 文本 / CSV / Excel 中按关键词搜索，返回命中的页码或行号及上下文。"""
    target = resolve_path(path)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")
    terms = [term.lower() for term in re.split(r"\s+", query.strip()) if term]
    if not terms:
        raise ValueError("搜索关键词不能为空")

    suffix = target.suffix.lower()
    if suffix == ".pdf":
        segments = [
            {"label": f"第 {page['page']} 页", "text": page["text"]}
            for page in extract_pdf_pages(path)
        ]
    elif suffix in (".xlsx", ".xls"):
        frame = pd.read_excel(target)
        segments = [
            {"label": f"第 {index + 1} 行", "text": " | ".join(str(v) for v in row)}
            for index, row in frame.iterrows()
        ]
    else:
        if suffix in BINARY_SUFFIXES:
            return f"该文件为二进制类型（{suffix}），无法搜索文本内容。"
        text = decode_bytes(target.read_bytes())
        segments = [
            {"label": f"第 {index + 1} 行", "text": line}
            for index, line in enumerate(text.splitlines())
        ]

    hits = []
    for segment in segments:
        lowered = segment["text"].lower()
        score = sum(lowered.count(term) for term in terms)
        if score > 0:
            hits.append((score, segment))
    hits.sort(key=lambda item: -item[0])

    if not hits:
        return f"在 {path} 中未找到包含「{query}」的内容（已搜索 {len(segments)} 个片段）。"

    results = [f"在 {path} 中找到 {len(hits)} 处匹配，展示最相关的前 {min(3, len(hits))} 处："]
    for _score, segment in hits[:3]:
        text = segment["text"]
        positions = [text.lower().find(term) for term in terms if text.lower().find(term) >= 0]
        position = min(positions) if positions else 0
        start = max(0, position - 80)
        excerpt = text[start : start + 320].replace("\n", " ")
        results.append(f"[{segment['label']}] …{excerpt}…")
    return "\n".join(results)


def _load_dataframe(path: str) -> pd.DataFrame:
    """按扩展名读取表格数据。"""
    target = resolve_path(path)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")
    suffix = target.suffix.lower()
    if suffix == ".csv":
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                return pd.read_csv(target, encoding=encoding)
            except UnicodeDecodeError:
                continue
        return pd.read_csv(target)
    if suffix in (".xlsx", ".xls"):
        return pd.read_excel(target)
    if suffix == ".json":
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return pd.DataFrame(data)
        if isinstance(data, dict):
            return pd.DataFrame([data])
        raise ValueError("JSON 结构不是表格数据")
    raise ValueError("仅支持 .csv / .xlsx / .json 数据集")


def _analyze_dataset(path: str) -> str:
    """分析数据集并返回摘要。"""
    target = resolve_path(path)
    if target.suffix.lower() == ".pdf":
        pages = extract_pdf_pages(path)
        texts = [page["text"] for page in pages if page["text"]]
        if not texts:
            return (
                f"PDF 文件：{to_rel(target)}\n页数：{len(pages)}\n"
                "未检测到文本层（可能是扫描版，需要 OCR 或提供文本版）。"
            )
        total_chars = sum(len(text) for text in texts)
        first = texts[0][:300].replace("\n", " ")
        return (
            f"PDF 文件：{to_rel(target)}\n页数：{len(pages)}，含文本页：{len(texts)}，"
            f"总字符数：{total_chars}\n首页预览：{first}"
        )
    if target.suffix.lower() in (".txt", ".md", ".py", ".log"):
        text = decode_bytes(target.read_bytes())
        lines = text.splitlines()
        return (
            f"文本文件：{to_rel(target)}\n字符数：{len(text)}\n行数：{len(lines)}\n"
            f"前 10 行：\n" + "\n".join(lines[:10])
        )

    frame = _load_dataframe(path)
    lines = [
        f"数据集：{to_rel(target)}",
        f"行数：{len(frame)}，列数：{len(frame.columns)}",
        f"列名：{', '.join(str(c) for c in frame.columns)}",
        "字段类型：" + ", ".join(f"{c}={d}" for c, d in frame.dtypes.items()),
        "缺失值：" + (", ".join(f"{c}={int(v)}" for c, v in frame.isna().sum().items() if int(v) > 0) or "无"),
    ]
    numeric = frame.select_dtypes(include="number")
    if not numeric.empty:
        lines.append("数值列统计（均值/最小/最大）：")
        for column in numeric.columns[:8]:
            series = numeric[column]
            lines.append(
                f"- {column}: 均值 {series.mean():.2f}，最小 {series.min():.2f}，最大 {series.max():.2f}"
            )
    lines.append("前 5 行预览：")
    lines.append(frame.head(5).to_string(index=False))
    return "\n".join(lines)


@tool
def list_files(path: str = "") -> str:
    """列出数据工作区指定路径下的文件和文件夹，路径为空表示根目录。"""
    try:
        entries = list_entries(path)
        if not entries:
            return f"目录「{path or '/'}」为空。"
        lines = []
        for entry in entries:
            kind = "文件夹" if entry["type"] == "folder" else f"文件 {entry['size']}B"
            lines.append(f"- {entry['name']}（{kind}）路径：{entry['path']}")
        return f"目录「{path or '/'}」内容：\n" + "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        return f"列目录失败：{exc}"


@tool
def read_file(path: str) -> str:
    """读取数据工作区中指定文件的内容预览（支持 PDF 文本层、CSV / Excel / JSON / 文本）。"""
    try:
        content = read_text_file(path)
        if content.startswith("读取失败") or "不支持文本预览" in content or "没有可提取的文本层" in content:
            return content
        return f"文件：{path}\n{content}"
    except Exception as exc:  # noqa: BLE001
        return f"读取文件失败：{exc}"


@tool
def search_file_content(path: str, query: str) -> str:
    """在 PDF、文本、CSV 或 Excel 文件中按关键词搜索，返回命中的页码或行号与上下文片段。"""
    try:
        return _search_file_content(path, query)
    except Exception as exc:  # noqa: BLE001
        return f"搜索文件内容失败：{exc}"


@tool
def analyze_dataset(path: str) -> str:
    """分析数据集文件（CSV/Excel/JSON/PDF/文本），返回行列数、字段类型、统计与预览。"""
    try:
        return _analyze_dataset(path)
    except Exception as exc:  # noqa: BLE001
        return f"分析数据集失败：{exc}"