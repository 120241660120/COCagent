import json
import os
from functools import lru_cache

import jieba
from dotenv import load_dotenv
from rank_bm25 import BM25Okapi

from chromadb import Client
from chromadb.config import Settings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFLoader
from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings

from services.log_config import setup_logging

load_dotenv()

logger = setup_logging(__name__)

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


def _chunks_path(collection_name: str) -> str:
    return os.path.join(CHROMA_DIR, f"chunks_{collection_name}.json")


# ── build ──────────────────────────────────────────────

def build_vectorstore(pdf_filename: str, collection_name: str = "rules") -> Chroma:
    """从 PDF 构建向量库，存入指定 collection"""
    pdf_path = os.path.join(KNOWLEDGE_DIR, pdf_filename)
    loader = PyPDFLoader(pdf_path)
    pages = loader.load()
    logger.info("[%s] 共 %d 页", collection_name, len(pages))

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=80,
        separators=["\n\n\n", "\n\n", "\n", "。", "，", " ", ""],
    )
    docs = splitter.split_documents(pages)
    logger.info("[%s] 切分为 %d 个文本块", collection_name, len(docs))

    embeddings = get_embedding_model()
    vectorstore = Chroma.from_documents(
        documents=docs,
        embedding=embeddings,
        persist_directory=CHROMA_DIR,
        collection_name=collection_name,
    )
    logger.info("[%s] 向量库构建完成", collection_name)

    # BM25 索引缓存
    chunks_data = [
        {"content": doc.page_content, "page": doc.metadata.get("page", "?")}
        for doc in docs
    ]
    with open(_chunks_path(collection_name), "w", encoding="utf-8") as f:
        json.dump(chunks_data, f, ensure_ascii=False, indent=2)

    return vectorstore


# ── load ───────────────────────────────────────────────

def load_vectorstore(collection_name: str = "rules") -> Chroma | None:
    """加载已有向量库的指定 collection，返回 None 表示还没建"""
    if not os.path.exists(CHROMA_DIR) or not os.listdir(CHROMA_DIR):
        return None
    return Chroma(
        persist_directory=CHROMA_DIR,
        embedding_function=get_embedding_model(),
        collection_name=collection_name,
    )


# ── search ─────────────────────────────────────────────

def _bm25_search(query: str, collection_name: str, top_k: int = 5) -> list[dict]:
    """BM25 关键词检索"""
    cp = _chunks_path(collection_name)
    if not os.path.exists(cp):
        return []

    with open(cp, "r", encoding="utf-8") as f:
        chunks = json.load(f)

    contents = [c["content"] for c in chunks]
    tokenized = [list(jieba.cut(doc)) for doc in contents]
    bm25 = BM25Okapi(tokenized)
    scores = bm25.get_scores(list(jieba.cut(query)))

    ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)[:top_k]
    return [
        {"content": chunks[i]["content"], "score": float(s), "page": chunks[i]["page"]}
        for i, s in ranked
    ]


def _rrf_fusion(results_a: list[dict], results_b: list[dict], k: int = 60) -> list[dict]:
    """倒数排名融合，合并两路搜索结果"""
    score_map = {}
    content_map = {}

    for rank, r in enumerate(results_a, 1):
        key = r["content"][:100]
        score_map[key] = score_map.get(key, 0) + 1 / (k + rank)
        content_map[key] = r

    for rank, r in enumerate(results_b, 1):
        key = r["content"][:100]
        score_map[key] = score_map.get(key, 0) + 1 / (k + rank)
        content_map[key] = r

    sorted_keys = sorted(score_map, key=score_map.get, reverse=True)
    return [content_map[key] for key in sorted_keys]


def search_knowledge(query: str, collection_name: str = "rules", top_k: int = 5) -> list[dict]:
    """混合检索：向量语义 + BM25 关键词 → RRF 融合"""
    store = load_vectorstore(collection_name)
    vector_results = []
    if store is not None:
        docs = store.similarity_search_with_score(query, k=top_k)
        vector_results = [
            {"content": doc.page_content, "score": score, "page": doc.metadata.get("page", "?")}
            for doc, score in docs
        ]

    bm25_results = _bm25_search(query, collection_name, top_k=top_k)
    merged = _rrf_fusion(vector_results, bm25_results)
    return merged[:top_k] if merged else [
        {"content": f"知识库 [{collection_name}] 尚未构建，请先上传 PDF。", "score": 0, "page": "?"}
    ]


# ── collection list ────────────────────────────────────

def list_collections() -> list[str]:
    """列出所有已构建的知识库 collection"""
    if not os.path.exists(CHROMA_DIR):
        return []
    names = set()
    for fname in os.listdir(CHROMA_DIR):
        if fname.startswith("chunks_") and fname.endswith(".json"):
            # chunks_rules.json → rules
            names.add(fname[len("chunks_"):-len(".json")])
    return sorted(names)
