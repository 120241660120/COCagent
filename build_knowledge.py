"""构建 COC 规则书向量库，只需运行一次"""
from services.rag_service import build_vectorstore

if __name__ == "__main__":
    build_vectorstore("克苏鲁的呼唤第七版守秘人规则书.pdf")
