import operator
import os
import sqlite3
import time
from typing import Annotated, TypedDict

from langchain.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.checkpoint.sqlite import SqliteSaver

from agent.tools.character_tool import (
    allocate_skills, get_investigator, get_occupation,
    new_character, roll_attributes, set_investigator, set_occupation,
)
from agent.tools.dice_tool import harm_dict_tool, skill_check_tool
from agent.tools.module_lookup import module_lookup_tool
from agent.tools.rule_lookup import rule_lookup_tool
from services.config_service import load_config
from services.llm_service import LLMFactory
from services.log_config import setup_logging

logger = setup_logging(__name__)

# ── state ──────────────────────────────────────────────
class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]


# ── node functions ─────────────────────────────────────
def _make_llm_call(state: dict, model_with_tools, system_prompt: str):
    """LLM decides whether to call a tool or not"""
    # 只统计当前回合的 AIMessage 数量（自上次 HumanMessage 起）
    turn_count = sum(1 for m in state.get("messages", [])
                     if isinstance(m, AIMessage) and not isinstance(m, HumanMessage))
    logger.info("LLM call (turn #%d, %d total messages)",
                turn_count + 1, len(state.get("messages", [])))
    t0 = time.time()
    response = model_with_tools.invoke(
        [SystemMessage(content=system_prompt)] + state["messages"]
    )
    elapsed = time.time() - t0
    has_tools = bool(getattr(response, "tool_calls", None))
    logger.info("LLM responded in %.1fs (tool_calls=%s)", elapsed, has_tools)
    return {"messages": [response]}


def _make_tool_node(state: dict, tools_by_name: dict):
    """Performs the tool call"""
    result = []
    for tool_call in state["messages"][-1].tool_calls:
        tool_name = tool_call["name"]
        tool = tools_by_name.get(tool_name)
        if tool is None:
            observation = f"错误：未知工具 '{tool_name}'"
            logger.warning("未知工具调用: %s", tool_name)
        else:
            try:
                logger.info("执行工具: %s args=%s", tool_name, tool_call["args"])
                t0 = time.time()
                observation = tool.invoke(tool_call["args"])
                elapsed = time.time() - t0
                logger.info("工具 %s 完成 (%.1fs, %d chars)", tool_name, elapsed, len(str(observation)))
            except Exception as e:
                logger.error("工具 %s 执行出错: %s", tool_name, e)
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
    tools = [harm_dict_tool, skill_check_tool, rule_lookup_tool, module_lookup_tool,
             roll_attributes, new_character, set_investigator, get_investigator,
             get_occupation, set_occupation, allocate_skills]
    tools_by_name = {tool.name: tool for tool in tools}
    model_with_tools = model.bind_tools(tools)

    def should_continue(state: dict):
        """Route to tool_node if there are tool calls, otherwise END"""
        # 只统计当前回合（自最后一次 HumanMessage 起）的 AIMessage 数
        messages = state["messages"]
        turn_ai_count = 0
        for m in reversed(messages):
            if isinstance(m, HumanMessage):
                break
            if isinstance(m, AIMessage):
                turn_ai_count += 1
        if turn_ai_count > max_llm_calls:
            return END
        last_message = messages[-1]
        if isinstance(last_message, AIMessage) and last_message.tool_calls:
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
