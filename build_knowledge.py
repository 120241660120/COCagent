"""构建知识库向量库

用法:
  python build_knowledge.py                          # 构建默认规则书
  python build_knowledge.py 模组名.pdf modules       # 构建模组知识库
  python build_knowledge.py 规则书.pdf rules          # 构建规则书知识库
"""
import sys

from services.rag_service import build_vectorstore

if __name__ == "__main__":
    pdf_name = sys.argv[1] if len(sys.argv) > 1 else "克苏鲁的呼唤第七版守秘人规则书.pdf"
    collection = sys.argv[2] if len(sys.argv) > 2 else "rules"
    build_vectorstore(pdf_name, collection_name=collection)
