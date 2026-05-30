import json

from flask import Flask, Response, render_template, request
from langchain.messages import AIMessage, HumanMessage, ToolMessage

from agent.graph import agent

app = Flask(__name__)

sessions: dict[str, list] = {}
MAX_HISTORY = 10  # 最多保留最近 10 条消息


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json()
    user_message = data.get("message", "")
    session_id = data.get("session_id", "default")

    if session_id not in sessions:
        sessions[session_id] = []

    sessions[session_id].append(HumanMessage(content=user_message))

    state = {"messages": list(sessions[session_id]), "llm_calls": 0}

    def generate():
        final_state = None
        for update in agent.stream(state, stream_mode="updates"):
            final_state = update
            for node_name, node_state in update.items():
                if node_name == "llm_call":
                    msgs = node_state.get("messages", [])
                    if not msgs:
                        continue
                    last_msg = msgs[-1]
                    # 工具调用
                    if isinstance(last_msg, AIMessage) and last_msg.tool_calls:
                        names = [tc["name"] for tc in last_msg.tool_calls]
                        yield f"data: {json.dumps({'type': 'tool', 'tools': names})}\n\n"
                    # 最终回复
                    elif isinstance(last_msg, AIMessage) and last_msg.content:
                        content = last_msg.content
                        if isinstance(content, str):
                            yield f"data: {json.dumps({'type': 'text', 'content': content})}\n\n"

                elif node_name == "tool_node":
                    yield f"data: {json.dumps({'type': 'tool_done'})}\n\n"

        # 保存状态，裁剪历史
        if final_state:
            all_msgs = []
            for node_state in final_state.values():
                all_msgs = node_state.get("messages", [])
            sessions[session_id] = all_msgs[-MAX_HISTORY:]

        yield "data: [DONE]\n\n"

    return Response(generate(), mimetype="text/event-stream")


if __name__ == "__main__":
    app.run(debug=True)
