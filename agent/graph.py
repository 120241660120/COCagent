import operator
from typing import Annotated, TypedDict

from langchain.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

from agent.tools.dice_tool import harm_dict_tool, ver_dict_tool
from agent.tools.rule_lookup import rule_lookup_tool
from services.config_service import load_config
from services.llm_service import LLMFactory

# -- config --
config = load_config()
system_prompt = config["system_prompt"]
max_llm_calls = config["agent"]["max_llm_calls"]

# -- model setup --
model = LLMFactory.create_llm()
tools = [harm_dict_tool, ver_dict_tool, rule_lookup_tool]
tools_by_name = {tool.name: tool for tool in tools}
model_with_tools = model.bind_tools(tools)

# -- state --
class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    llm_calls: Annotated[int, operator.add]


# -- nodes --
def llm_call(state: dict):
    """LLM decides whether to call a tool or not"""
    return {
        "messages": [
            model_with_tools.invoke(
                [SystemMessage(content=system_prompt)] + state["messages"]
            )
        ],
        "llm_calls": state.get("llm_calls", 0) + 1,
    }


def tool_node(state: dict):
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


def should_continue(state: dict):
    """Route to tool_node if there are tool calls, otherwise END"""
    if state.get("llm_calls", 0) >= max_llm_calls:
        return END

    last_message = state["messages"][-1]
    if hasattr(last_message, "tool_calls") and last_message.tool_calls:
        return "tool_node"
    return END


# -- build graph --
agent_builder = StateGraph(MessagesState)
agent_builder.add_node("llm_call", llm_call)
agent_builder.add_node("tool_node", tool_node)

agent_builder.add_edge(START, "llm_call")
agent_builder.add_conditional_edges("llm_call", should_continue, ["tool_node", END])
agent_builder.add_edge("tool_node", "llm_call")

agent = agent_builder.compile()
