import json

from flask import Flask, Response, render_template, request
from langchain.messages import AIMessage, HumanMessage

from agent.graph import get_agent
from services.log_config import setup_logging

logger = setup_logging(__name__)

app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json()
    user_message = data.get("message", "")
    session_id = data.get("session_id", "default")

    logger.info("收到消息 [%s]: %s", session_id, user_message[:80])

    def generate():
        # SqliteSaver 通过 thread_id 自动加载该 session 的历史消息，
        # 所以只需传入本次用户消息，不需要手动拼接完整历史。
        config = {"configurable": {"thread_id": session_id}}
        input_state = {"messages": [HumanMessage(content=user_message)]}

        for update in get_agent().stream(input_state, config, stream_mode="updates"):
            for node_name, node_state in update.items():
                if node_name == "llm_call":
                    msgs = node_state.get("messages", [])
                    if not msgs:
                        continue
                    last_msg = msgs[-1]
                    if isinstance(last_msg, AIMessage) and last_msg.tool_calls:
                        names = [tc["name"] for tc in last_msg.tool_calls]
                        yield f"data: {json.dumps({'type': 'tool', 'tools': names})}\n\n"
                    elif isinstance(last_msg, AIMessage) and last_msg.content:
                        if isinstance(last_msg.content, str):
                            yield f"data: {json.dumps({'type': 'text', 'content': last_msg.content})}\n\n"
                elif node_name == "tool_node":
                    yield f"data: {json.dumps({'type': 'tool_done'})}\n\n"

        yield "data: [DONE]\n\n"

    return Response(generate(), mimetype="text/event-stream")


if __name__ == "__main__":
    app.run(debug=True)
