"""数据平台知识库检索工具（BM25 + 中文分词）。"""

import re
from pathlib import Path

from langchain.tools import tool
from langchain_community.document_loaders import TextLoader
from langchain_community.retrievers import BM25Retriever
from langchain_text_splitters import RecursiveCharacterTextSplitter

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
KNOWLEDGE_DIR = PROJECT_ROOT / "knowledge" / "guides"

GUIDE_TITLES = {
    "platform_intro": "平台功能与工具调度",
    "upload_guide": "文件上传与支持格式",
    "pdf_guide": "PDF 解析与扫描件说明",
    "data_analysis_guide": "表格数据分析方法",
}


def tokenize_chinese(text: str) -> list[str]:
    """中文 BM25 分词：英文/数字按单词切，中文按单字 + 双字组合切。"""
    text = text.lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    for run in re.findall(r"[一-鿿]+", text):
        tokens.extend(run)
        tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


def load_chunks() -> list:
    """读取 guides 目录下所有 markdown 并切分，附带 title/source 元数据。"""
    splitter = RecursiveCharacterTextSplitter(chunk_size=350, chunk_overlap=50)
    chunks = []
    for md_file in sorted(KNOWLEDGE_DIR.glob("*.md")):
        documents = TextLoader(str(md_file), encoding="utf-8").load()
        title = GUIDE_TITLES.get(md_file.stem, md_file.stem)
        for document in documents:
            document.metadata["title"] = title
            document.metadata["source"] = f"knowledge/guides/{md_file.name}"
        chunks.extend(splitter.split_documents(documents))
    return chunks


def build_retriever() -> BM25Retriever:
    """基于全部 chunk 构建 BM25 检索器，返回最相关的 2 个片段。"""
    return BM25Retriever.from_documents(
        load_chunks(),
        k=2,
        preprocess_func=tokenize_chinese,
    )


_retriever = None


@tool
def search_knowledge(query: str) -> str:
    """检索平台使用说明与帮助文档知识库（功能说明、上传方式、支持格式、PDF 解析、数据分析等）；由模型根据用户问题自主决定是否调用。"""
    global _retriever
    if _retriever is None:
        _retriever = build_retriever()

    documents = _retriever.invoke(query)
    if not documents:
        return "未在知识库中找到相关内容。"

    results = []
    for index, document in enumerate(documents, start=1):
        title = document.metadata.get("title", "")
        source = document.metadata.get("source", "")
        results.append(f"[{index}] 来源：{source}（{title}）\n{document.page_content.strip()}")
    return "\n\n".join(results)


if __name__ == "__main__":
    demo_queries = [
        "支持哪些文件格式",
        "扫描版 PDF 怎么处理",
        "缺失值怎么分析",
        "平台会不会自己判断使用知识库",
    ]
    for query in demo_queries:
        print("=" * 70)
        print("问题：", query)
        print(search_knowledge.invoke(query)[:300])