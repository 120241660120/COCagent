import json
import os
import sqlite3

from flask import Flask, Response, jsonify, render_template, request
from werkzeug.utils import secure_filename
from langchain.messages import AIMessage, HumanMessage

from agent.graph import get_agent, get_checkpointer
from services.log_config import setup_logging
from services.rag_service import build_vectorstore, list_collections, KNOWLEDGE_DIR

logger = setup_logging(__name__)

app = Flask(__name__)

# ── helpers ────────────────────────────────────────────
_AGENT_DIR = os.path.dirname(__file__)
_DB_PATH = os.path.join(_AGENT_DIR, "data", "checkpoints.db")


def _serialize_msg(msg) -> dict:
    """把 LangChain 消息对象转为可 JSON 序列化的 dict"""
    mtype = type(msg).__name__
    extra = {}
    if isinstance(msg, AIMessage) and msg.tool_calls:
        extra["tool_calls"] = [{"name": tc["name"], "args": tc["args"]} for tc in msg.tool_calls]
    return {"type": mtype, "content": str(msg.content), **extra}


def _get_session_messages(session_id: str) -> list[dict] | None:
    """从 checkpointer 读取一个 session 的全部消息"""
    checkpointer = get_checkpointer()
    config = {"configurable": {"thread_id": session_id}}
    checkpoint_tuple = checkpointer.get_tuple(config)
    if checkpoint_tuple is None:
        return None
    msgs = checkpoint_tuple.checkpoint["channel_values"].get("messages", [])
    return [_serialize_msg(m) for m in msgs]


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


@app.route("/api/sessions", methods=["GET"])
def list_sessions():
    """列出所有 session，按最后更新时间倒序"""
    rows = []
    if os.path.exists(_DB_PATH):
        conn = sqlite3.connect(_DB_PATH)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT thread_id, MAX(checkpoint_id) AS latest "
            "FROM checkpoints GROUP BY thread_id ORDER BY latest DESC"
        ).fetchall()
        conn.close()
    return jsonify([r["thread_id"] for r in rows])


@app.route("/api/sessions/<session_id>", methods=["GET"])
def get_session(session_id: str):
    """返回某个 session 的完整消息历史"""
    msgs = _get_session_messages(session_id)
    if msgs is None:
        return jsonify({"error": "session not found"}), 404
    return jsonify(msgs)


@app.route("/api/sessions/<session_id>", methods=["DELETE"])
def delete_session(session_id: str):
    """删除某个 session 的全部记录"""
    if not os.path.exists(_DB_PATH):
        return jsonify({"error": "session not found"}), 404
    conn = sqlite3.connect(_DB_PATH)
    cursor = conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (session_id,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    if deleted == 0:
        return jsonify({"error": "session not found"}), 404
    logger.info("已删除 session [%s]，共 %d 条记录", session_id, deleted)
    return jsonify({"ok": True, "deleted": deleted})


@app.route("/api/collections", methods=["GET"])
def get_collections():
    """列出所有已构建的知识库"""
    return jsonify(list_collections())


@app.route("/api/upload_module", methods=["POST"])
def upload_module():
    """上传模组 PDF 并构建向量库"""
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "请选择 PDF 文件"}), 400
    if not f.filename.lower().endswith(".pdf"):
        return jsonify({"error": "只支持 PDF 文件"}), 400

    filename = secure_filename(f.filename)
    save_path = os.path.join(KNOWLEDGE_DIR, filename)
    f.save(save_path)

    logger.info("开始构建模组向量库: %s", filename)
    try:
        build_vectorstore(filename, collection_name="modules")
    except Exception as e:
        logger.error("模组构建失败: %s", e)
        return jsonify({"error": str(e)}), 500

    return jsonify({"ok": True, "filename": filename})


if __name__ == "__main__":
    app.run(debug=True)
