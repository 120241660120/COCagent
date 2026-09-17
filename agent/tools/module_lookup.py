from langchain_core.tools import tool

from services.rag_service import search_knowledge
# from services.session_store import current_session_id
from langchain.tools import ToolRuntime


@tool
def module_lookup_tool(query: str,runtime:ToolRuntime) -> str:
    """
    搜索已上传的跑团模组内容。当守秘人或玩家需要了解模组背景、剧情、NPC、
    线索、地点、推荐技能、怪物数据等与模组相关的内容时使用此工具。
    参数 query: 要搜索的模组关键词或问题，使用中文。
    """
    collection_name = f"modules_{runtime.context["session_id"]}"
    results = search_knowledge(query, collection_name=collection_name, top_k=3)
    if not results or results[0].get("content", "").startswith("知识库"):
        return "当前会话尚未上传模组。请在侧边栏上传模组PDF。"

    lines = []
    for i, r in enumerate(results, 1):
        lines.append(f"[{i}] (第{r.get('page', '?')}页) {r['content'][:300]}")
    return "\n\n".join(lines)
