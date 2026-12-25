"""城市气候与穿衣知识库检索（Day 2：先实现普通函数，Day 3 再封装成 @tool）。"""

import re
from pathlib import Path

from langchain.tools import tool
from langchain_community.document_loaders import TextLoader
from langchain_community.retrievers import BM25Retriever
from langchain_text_splitters import RecursiveCharacterTextSplitter

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
KNOWLEDGE_DIR = PROJECT_ROOT / "knowledge" / "cities"

CITY_NAMES = {
    "shenzhen": "深圳",
    "beijing": "北京",
    "shanghai": "上海",
    "guangzhou": "广州",
}


def tokenize_chinese(text: str) -> list[str]:
    """中文 BM25 分词：英文/数字按单词切，中文按单字 + 双字组合切。

    rank-bm25 默认按空白分词，中文整句会被当成一个 token，导致中文检索失效。
    """
    text = text.lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    for run in re.findall(r"[一-鿿]+", text):
        tokens.extend(run)
        tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


def load_chunks() -> list:
    """读取 cities 目录下的所有 markdown 并切分成 chunk，附带 city/source 元数据。"""
    splitter = RecursiveCharacterTextSplitter(chunk_size=350, chunk_overlap=50)
    chunks = []
    for md_file in sorted(KNOWLEDGE_DIR.glob("*.md")):
        documents = TextLoader(str(md_file), encoding="utf-8").load()
        city = CITY_NAMES.get(md_file.stem, md_file.stem)
        for document in documents:
            document.metadata["city"] = city
            document.metadata["source"] = f"knowledge/cities/{md_file.name}"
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
    """根据城市气候与穿衣建议知识库检索相关内容，回答穿衣、出行等建议问题时使用。"""
    global _retriever
    if _retriever is None:
        _retriever = build_retriever()

    documents = _retriever.invoke(query)
    if not documents:
        return "未在知识库中找到相关内容。"

    results = []
    for index, document in enumerate(documents, start=1):
        city = document.metadata.get("city", "")
        source = document.metadata.get("source", "")
        results.append(f"[{index}] 来源：{source}（{city}）\n{document.page_content.strip()}")
    return "\n\n".join(results)


if __name__ == "__main__":
    demo_queries = [
        "深圳冬天穿什么",
        "上海梅雨什么时候",
        "北京室内有暖气冷吗",
        "广州龙舟水是什么时候",
    ]
    for query in demo_queries:
        print("=" * 70)
        print("问题：", query)
        print(search_knowledge.invoke(query)[:300])
