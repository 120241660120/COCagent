from langchain_core.tools import tool

from services.rag_service import search_knowledge


@tool
def rule_lookup_tool(query: str) -> str:
    """
    搜索克苏鲁的呼唤(COC)规则书。当玩家或守秘人需要查询游戏规则、技能说明、
    战斗规则、理智规则、魔法规则等规则内容时使用此工具。
    参数 query: 要搜索的规则关键词或问题，使用中文。
    """
    results = search_knowledge(query, collection_name="rules", top_k=2)
    if not results:
        return "未找到相关规则。"

    lines = []
    for i, r in enumerate(results, 1):
        lines.append(f"[{i}] (第{r.get('page', '?')}页) {r['content'][:250]}")
    return "\n\n".join(lines)
