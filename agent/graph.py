import operator
import os
import sqlite3
from typing import Annotated, TypedDict

from langchain.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.checkpoint.sqlite import SqliteSaver

from agent.tools.dice_tool import harm_dict_tool, skill_check_tool
from agent.tools.module_lookup import module_lookup_tool
from agent.tools.rule_lookup import rule_lookup_tool
from services.config_service import load_config
from services.llm_service import LLMFactory

# ── state ──────────────────────────────────────────────
class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add] # operator.add,表示新增加的消息会追加到列表末尾
    llm_calls: Annotated[int, operator.add]


# ── node functions ─────────────────────────────────────
def _make_llm_call(state: dict, model_with_tools, system_prompt: str):
    """LLM decides whether to call a tool or not"""
    return {
        "messages": [
            model_with_tools.invoke(
                [SystemMessage(content=system_prompt)] + state["messages"]
            )
        ],
        "llm_calls": state.get("llm_calls", 0) + 1,
    }


def _make_tool_node(state: dict, tools_by_name: dict):
    """Performs the tool call"""
    result = []
    for tool_call in state["messages"][-1].tool_calls:
        tool = tools_by_name.get(tool_call["name"])
        if tool is None:
            observation = f"错误：未知工具 '{tool_call['name']}'"
        else:
            try:
                observation = tool.invoke(tool_call["args"])
            except Exception as e:
                observation = f"工具执行出错：{e}"
        result.append(ToolMessage(content=str(observation), tool_call_id=tool_call["id"]))
    return {"messages": result}


# ── agent factory ──────────────────────────────────────
_agent = None
_checkpointer = None


def get_agent():
    """延迟创建 Agent，首次调用时构建，后续复用同一个实例。"""
    global _agent, _checkpointer #声明全局变量
    if _agent is not None:
        return _agent

    if _checkpointer is None:
        data_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
        os.makedirs(data_dir, exist_ok=True)
        db_path = os.path.join(data_dir, "checkpoints.db")
        conn = sqlite3.connect(db_path, check_same_thread=False)
        _checkpointer = SqliteSaver(conn)

    config = load_config()
    system_prompt = config["system_prompt"]
    max_llm_calls = config["agent"]["max_llm_calls"]

    model = LLMFactory.create_llm()
    tools = [harm_dict_tool, skill_check_tool, rule_lookup_tool, module_lookup_tool]
    tools_by_name = {tool.name: tool for tool in tools}
    model_with_tools = model.bind_tools(tools)

    def should_continue(state: dict):
        """Route to tool_node if there are tool calls, otherwise END"""
        if state.get("llm_calls", 0) >= max_llm_calls:
            return END
        last_message = state["messages"][-1]
        if hasattr(last_message, "tool_calls") and last_message.tool_calls:
            return "tool_node"
        return END

    builder = StateGraph(MessagesState)

    # 用闭包注入依赖，避免全局变量
    builder.add_node("llm_call", lambda s: _make_llm_call(s, model_with_tools, system_prompt))
    builder.add_node("tool_node", lambda s: _make_tool_node(s, tools_by_name))

    builder.add_edge(START, "llm_call")
    builder.add_conditional_edges("llm_call", should_continue, ["tool_node", END])
    builder.add_edge("tool_node", "llm_call")

    _agent = builder.compile(checkpointer=_checkpointer)
    return _agent


def reset_agent():
    """重置 Agent（配置变更后调用），下次 get_agent() 会重新构建。"""
    global _agent
    _agent = None


def get_checkpointer():
    """获取当前 checkpointer（确保先调用过 get_agent()）"""
    get_agent()
    return _checkpointer
