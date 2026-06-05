import os
from functools import lru_cache

from dotenv import load_dotenv
load_dotenv()

from services.log_config import setup_logging

logger = setup_logging(__name__)

from chromadb import Client
from chromadb.config import Settings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFLoader
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_chroma import Chroma

KNOWLEDGE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "knowledge")
CHROMA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "chroma_db")


@lru_cache(maxsize=1)
def get_embedding_model():
    """本地中文嵌入模型，只加载一次"""
    return HuggingFaceEmbeddings(
        model_name="BAAI/bge-small-zh-v1.5", #专为中文优化的轻量级模型
        model_kwargs={"device": "cpu"},
        encode_kwargs={"normalize_embeddings": True},
    )


def build_vectorstore(pdf_filename: str) -> Chroma:
    """从 PDF 规则书构建向量库"""
    pdf_path = os.path.join(KNOWLEDGE_DIR, pdf_filename)

    # 1. 加载 PDF
    loader = PyPDFLoader(pdf_path)
    pages = loader.load()
    logger.info("共 %d 页", len(pages))

    # 2. 文本分片
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=800, #一个文本块最多八百个字符
        chunk_overlap=80, #相邻块有八十字符重叠
        separators=["\n\n\n", "\n\n", "\n", "。", "，", " ", ""], #优先在段落、句子边界切分，而不是硬截断
    )
    docs = splitter.split_documents(pages)
    logger.info("切分为 %d 个文本块", len(docs))

    # 3. 向量化 + 存入 Chroma
    embeddings = get_embedding_model()
    vectorstore = Chroma.from_documents(
        documents=docs,
        embedding=embeddings,
        persist_directory=CHROMA_DIR,
    )
    logger.info("向量库构建完成")

    #BM25需要一个文档列表才能建索引。所以建好向量库后，把切好的文本块存成JSON，供后续检索时加载。
    import json
    chunks_data = [{"content": doc.page_content, "page": doc.metadata.get("page", "?")}
                   for doc in docs]
    chunks_path = os.path.join(CHROMA_DIR, "chunks.json")
    with open(chunks_path, "w", encoding="utf-8") as f:
        json.dump(chunks_data, f, ensure_ascii=False, indent=2)

    return vectorstore


def load_vectorstore() -> Chroma | None:
    """加载已有向量库，返回 None 表示还没建"""
    if not os.path.exists(CHROMA_DIR) or not os.listdir(CHROMA_DIR):
        return None
    return Chroma(
        persist_directory=CHROMA_DIR,
        embedding_function=get_embedding_model(),
    ) #返回向量库对象

import json
from rank_bm25 import BM25Okapi
import jieba
def _bm25_search(query:str,top_k:int=5)->list[dict]:
    """bm25关键词检索
    BM25 是什么？ 一种经典的关键词匹配算法，
    核心思想：查询词在文档中出现得越频繁、且在整个语料库中越稀有，该文档就越相关。"""
    chunks_path = os.path.join(CHROMA_DIR, "chunks.json") # 从JSON拿出文本块
    if not os.path.exists(chunks_path):
        return []

    with open(chunks_path, "r", encoding="utf-8") as f:
        chunks = json.load(f)

    contents = [c["content"] for c in chunks]         # 先拿出纯文本
    # chunks是一个字典列表，每个字典包含content和page两个键
    #中文需要分词，jieba最简单
    tokenized = [list(jieba.cut(doc)) for doc in contents]  # 再分词

    bm25 = BM25Okapi(tokenized) # 建立BM25索引
    scores = bm25.get_scores(list(jieba.cut(query))) # 计算每个文档的BM25分数

    ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)[:top_k]
    return [{"content": chunks[i]["content"], "score": float(s), "page": chunks[i]["page"]}
            for i, s in ranked]


def _rrf_fusion(results_a: list[dict], results_b: list[dict], k: int = 60) -> list[dict]:
    """倒数排名融合，合并两路搜索结果"""
    score_map = {}
    content_map = {}

    for rank, r in enumerate(results_a, 1):
        key = r["content"][:100]  # 用前100字作为去重key
        score_map[key] = score_map.get(key, 0) + 1 / (k + rank)
        content_map[key] = r

    for rank, r in enumerate(results_b, 1):
        key = r["content"][:100]
        score_map[key] = score_map.get(key, 0) + 1 / (k + rank)
        content_map[key] = r

    sorted_keys = sorted(score_map, key=score_map.get, reverse=True)
    return [content_map[key] for key in sorted_keys]

# similarity_search_with_score()：核心语义匹配。流程是：
# 1.用 BAAI/bge-small-zh-v1.5模型把query（比如"近战规则"）转成一个512维的向量
# 2.在ChromaDB中计算这个向量与所有已存储文本块向量的余弦相似度
# 3.返回相似度最高的k条结果，每条包含(Document对象, 相似度分数)
def search_rules(query: str, top_k: int = 5) -> list[dict]:
    # 向量检索（原有）
    store = load_vectorstore() # 先把向量库拿来
    vector_results = [] # 存放向量检索结果
    if store is not None:
        docs = store.similarity_search_with_score(query, k=top_k)
        vector_results = [
            {"content": doc.page_content, "score": score, "page": doc.metadata.get("page", "?")}
            for doc, score in docs
        ]

    # BM25 检索（新增）
    bm25_results = _bm25_search(query, top_k=top_k)

    # 融合去重
    merged = _rrf_fusion(vector_results, bm25_results)

    return merged[:top_k] if merged else [{"content": "规则库尚未构建，请先上传规则书 PDF。", "score": 0, "page":
        "?"}]
