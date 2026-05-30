import os
from functools import lru_cache

from chromadb import Client
from chromadb.config import Settings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFLoader
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_chroma import Chroma

KNOWLEDGE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "knowledge")
CHROMA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "chroma_db")


@lru_cache(maxsize=1)
def get_embedding_model():
    """本地中文嵌入模型，只加载一次"""
    return HuggingFaceEmbeddings(
        model_name="BAAI/bge-small-zh-v1.5",
        model_kwargs={"device": "cpu"},
        encode_kwargs={"normalize_embeddings": True},
    )


def build_vectorstore(pdf_filename: str) -> Chroma:
    """从 PDF 规则书构建向量库"""
    pdf_path = os.path.join(KNOWLEDGE_DIR, pdf_filename)

    # 1. 加载 PDF
    loader = PyPDFLoader(pdf_path)
    pages = loader.load()
    print(f"共 {len(pages)} 页")

    # 2. 文本分片
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=80,
        separators=["\n\n\n", "\n\n", "\n", "。", "，", " ", ""],
    )
    docs = splitter.split_documents(pages)
    print(f"切分为 {len(docs)} 个文本块")

    # 3. 向量化 + 存入 Chroma
    embeddings = get_embedding_model()
    vectorstore = Chroma.from_documents(
        documents=docs,
        embedding=embeddings,
        persist_directory=CHROMA_DIR,
    )
    print("向量库构建完成")
    return vectorstore


def load_vectorstore() -> Chroma | None:
    """加载已有向量库，返回 None 表示还没建"""
    if not os.path.exists(CHROMA_DIR) or not os.listdir(CHROMA_DIR):
        return None
    return Chroma(
        persist_directory=CHROMA_DIR,
        embedding_function=get_embedding_model(),
    )


def search_rules(query: str, top_k: int = 5) -> list[dict]:
    """搜索 COC 规则，返回相关文本片段"""
    store = load_vectorstore()
    if store is None:
        return [{"content": "规则库尚未构建，请先上传规则书 PDF。", "score": 0, "page": "?"}]

    docs = store.similarity_search_with_score(query, k=top_k)
    return [
        {"content": doc.page_content, "score": score, "page": doc.metadata.get("page", "?"),}
        for doc, score in docs
    ]
