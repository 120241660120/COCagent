import json
import os
import sqlite3

from flask import Flask, Response, jsonify, render_template, request
from werkzeug.utils import secure_filename
from langchain.messages import AIMessage, HumanMessage

from agent.graph import get_agent, get_checkpointer
from services.log_config import setup_logging
from services.rag_service import build_vectorstore, list_collections, KNOWLEDGE_DIR
from services.session_store import (
    create_character, current_character_id, current_session_id,
    delete_character, delete_session_characters, get_session_meta,
    list_characters, load_character, remove_session_meta,
    set_active_character, set_session_name,
)

logger = setup_logging(__name__)

app = Flask(__name__)

# ── helpers ────────────────────────────────────────────
_AGENT_DIR = os.path.dirname(__file__)
_DB_PATH = os.path.join(_AGENT_DIR, "data", "checkpoints.db")


def _serialize_msg(msg) -> dict:
    mtype = type(msg).__name__
    extra = {}
    if isinstance(msg, AIMessage) and msg.tool_calls:
        extra["tool_calls"] = [{"name": tc["name"], "args": tc["args"]} for tc in msg.tool_calls]
    return {"type": mtype, "content": str(msg.content), **extra}


def _get_session_messages(session_id: str) -> list[dict] | None:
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
    character_id = data.get("character_id", "default")

    current_session_id.set(session_id)
    current_character_id.set(character_id)
    logger.info("收到消息 [%s][%s]: %s", session_id, character_id, user_message[:80])

    def generate():
        config = {"configurable": {"thread_id": session_id}}
        input_state = {"messages": [HumanMessage(content=user_message)]}

        logger.info("开始 stream [%s]", session_id)
        for chunk in get_agent().stream(input_state, config, stream_mode=["updates", "messages"]):
            # stream_mode=["updates", "messages"] 返回 tuple: (stream_type, data)
            if isinstance(chunk, tuple):
                stream_type, data = chunk

                if stream_type == "messages":
                    # token 级流式: data 是 [AIMessageChunk(...), ...]
                    for msg in data:
                        if hasattr(msg, 'content') and msg.content:
                            logger.debug("SSE chunk (%d chars)", len(msg.content))
                            yield f"data: {json.dumps({'type': 'chunk', 'content': msg.content})}\n\n"

                elif stream_type == "updates":
                    # 节点级更新: data 是 {"node_name": {...}}
                    for node_name, node_state in data.items():
                        logger.debug("stream node: %s", node_name)
                        if node_name == "llm_call":
                            msgs = node_state.get("messages", [])
                            if not msgs:
                                continue
                            last_msg = msgs[-1]
                            if isinstance(last_msg, AIMessage) and last_msg.tool_calls:
                                names = [tc["name"] for tc in last_msg.tool_calls]
                                logger.info("SSE tool_calls: %s", names)
                                yield f"data: {json.dumps({'type': 'tool', 'tools': names})}\n\n"
                        elif node_name == "tool_node":
                            logger.info("SSE tool_done")
                            yield f"data: {json.dumps({'type': 'tool_done'})}\n\n"

        logger.info("stream [%s] 完成", session_id)
        yield "data: [DONE]\n\n"

    return Response(generate(), mimetype="text/event-stream")


# ── sessions ────────────────────────────────────────────

@app.route("/api/sessions", methods=["GET"])
def list_sessions():
    """列出所有 session，附名称元数据"""
    rows = []
    if os.path.exists(_DB_PATH):
        conn = sqlite3.connect(_DB_PATH)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT thread_id, MAX(checkpoint_id) AS latest "
            "FROM checkpoints GROUP BY thread_id ORDER BY latest DESC"
        ).fetchall()
        conn.close()
    result = []
    for r in rows:
        sid = r["thread_id"]
        meta = get_session_meta(sid)
        result.append({
            "id": sid,
            "name": meta.get("name", _format_session_name(sid)),
        })
    return jsonify(result)


def _format_session_name(sid: str) -> str:
    """时间戳 session ID 转可读名"""
    try:
        ts = int(sid, 36)
        if ts > 1700000000000:
            from datetime import datetime
            return datetime.fromtimestamp(ts / 1000).strftime("%m/%d %H:%M")
    except Exception:
        pass
    return sid[:12]


@app.route("/api/sessions/<session_id>", methods=["GET"])
def get_session(session_id: str):
    msgs = _get_session_messages(session_id)
    if msgs is None:
        return jsonify({"error": "session not found"}), 404
    meta = get_session_meta(session_id)
    return jsonify({"messages": msgs, "meta": meta})


@app.route("/api/sessions/<session_id>", methods=["DELETE"])
def delete_session(session_id: str):
    if not os.path.exists(_DB_PATH):
        return jsonify({"error": "session not found"}), 404
    conn = sqlite3.connect(_DB_PATH)
    cursor = conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (session_id,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    remove_session_meta(session_id)
    delete_session_characters(session_id)
    if deleted == 0:
        return jsonify({"error": "session not found"}), 404
    logger.info("已删除 session [%s]，共 %d 条记录", session_id, deleted)
    return jsonify({"ok": True, "deleted": deleted})


@app.route("/api/sessions/<session_id>/name", methods=["PUT"])
def rename_session(session_id: str):
    """重命名会话"""
    data = request.get_json()
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"error": "名称不能为空"}), 400
    meta = set_session_name(session_id, name)
    logger.info("重命名会话 [%s] → %s", session_id, name)
    return jsonify(meta)


# ── characters ──────────────────────────────────────────

@app.route("/api/characters", methods=["GET"])
def api_list_characters():
    """列出会话下所有角色"""
    sid = request.args.get("session_id", "default")
    return jsonify(list_characters(sid))


@app.route("/api/characters", methods=["POST"])
def api_create_character():
    """创建新角色卡"""
    data = request.get_json()
    sid = data.get("session_id", "default")
    name = data.get("name", "")
    char = create_character(sid, name)
    logger.info("创建角色 [%s] %s → %s", sid, name, char["id"])
    return jsonify(char)


@app.route("/api/characters/<cid>", methods=["GET"])
def api_get_character(cid: str):
    """获取单张角色卡"""
    sid = request.args.get("session_id", "default")
    char = load_character(sid, cid)
    if char is None:
        return jsonify({"error": "no character"}), 404
    return jsonify(char)


@app.route("/api/characters/<cid>", methods=["DELETE"])
def api_delete_character(cid: str):
    """删除角色卡"""
    sid = request.args.get("session_id", "default")
    ok = delete_character(sid, cid)
    if not ok:
        return jsonify({"error": "no character"}), 404
    logger.info("已删除角色卡 [%s][%s]", sid, cid)
    return jsonify({"ok": True})


@app.route("/api/characters/<cid>/active", methods=["PUT"])
def api_set_active_character(cid: str):
    """设为当前活跃角色"""
    sid = request.args.get("session_id", "default")
    ok = set_active_character(sid, cid)
    if not ok:
        return jsonify({"error": "character not found"}), 404
    return jsonify({"ok": True})


@app.route("/api/characters/<cid>/export", methods=["GET"])
def api_export_character(cid: str):
    """导出角色卡为 .st 格式"""
    sid = request.args.get("session_id", "default")
    char = load_character(sid, cid)
    if char is None:
        return jsonify({"error": "no character"}), 404
    return jsonify({"st": _to_st_format(char)})


# 属性、派生值、技能的别名映射
_ATTR_MAP = [
    ("STR", ["力量", "str"]),
    ("CON", ["体质", "con"]),
    ("SIZ", ["体型", "siz"]),
    ("DEX", ["敏捷", "dex"]),
    ("APP", ["外貌", "app"]),
    ("POW", ["意志", "pow"]),
    ("INT", ["智力", "灵感", "int"]),
    ("EDU", ["教育", "edu"]),
]

_DERIVED_MAP = [
    ("SAN", ["san", "san值", "理智", "理智值"]),
    ("Luck", ["幸运", "运气"]),
    ("MP", ["mp", "魔法"]),
    ("HP", ["hp", "体力"]),
]

_SKILL_ALIASES = {
    "会计": ["会计"],
    "人类学": ["人类学"],
    "估价": ["估价"],
    "考古学": ["考古学"],
    "取悦": ["取悦", "魅惑"],
    "攀爬": ["攀爬"],
    "计算机使用": ["计算机", "计算机使用", "电脑"],
    "信用评级": ["信用", "信誉", "信用评级"],
    "克苏鲁神话": ["克苏鲁", "克苏鲁神话", "cm"],
    "乔装": ["乔装"],
    "闪避": ["闪避"],
    "汽车驾驶": ["汽车", "驾驶", "汽车驾驶"],
    "电气维修": ["电气维修"],
    "电子学": ["电子学"],
    "话术": ["话术"],
    "格斗(斗殴)": ["斗殴"],
    "射击(手枪)": ["手枪"],
    "急救": ["急救"],
    "历史": ["历史"],
    "恐吓": ["恐吓"],
    "跳跃": ["跳跃"],
    "外语": ["外语"],
    "母语": ["母语"],
    "法律": ["法律"],
    "图书馆使用": ["图书馆", "图书馆使用"],
    "聆听": ["聆听"],
    "锁匠": ["开锁", "撬锁", "锁匠"],
    "机械维修": ["机械维修"],
    "医学": ["医学"],
    "博物学": ["博物学", "自然学"],
    "导航": ["领航", "导航"],
    "神秘学": ["神秘学"],
    "操作重型机械": ["重型操作", "重型机械", "操作重型机械", "重型"],
    "说服": ["说服"],
    "精神分析": ["精神分析"],
    "心理学": ["心理学"],
    "骑术": ["骑术"],
    "科学": ["科学"],
    "妙手": ["妙手"],
    "侦查": ["侦查"],
    "潜行": ["潜行"],
    "生存": ["生存"],
    "游泳": ["游泳"],
    "投掷": ["投掷"],
    "追踪": ["追踪"],
    "动物驯养": ["动物驯养"],
    "潜水": ["潜水"],
    "爆破": ["爆破"],
    "读唇": ["读唇"],
    "催眠": ["催眠"],
    "炮术": ["炮术"],
}


def _to_st_format(char: dict) -> str:
    name = char.get("name", "调查员")
    parts = [f".st{name}-"]

    # 属性
    for key, names in _ATTR_MAP:
        val = char.get(key, 0)
        for n in names:
            parts.append(f"{n}{val}")

    # 派生值
    for key, names in _DERIVED_MAP:
        val = char.get(key, 0)
        for n in names:
            parts.append(f"{n}{val}")

    # 技能
    skills = char.get("skills", {})
    for skill_name, aliases in _SKILL_ALIASES.items():
        val = skills.get(skill_name, 0)
        for alias in aliases:
            parts.append(f"{alias}{val}")

    return "".join(parts)


# ── knowledge base ──────────────────────────────────────

@app.route("/api/collections", methods=["GET"])
def get_collections():
    """列出当前会话可用的知识库"""
    sid = request.args.get("session_id", "default")
    all_cols = list_collections()
    result = []
    if "rules" in all_cols:
        result.append({"name": "rules", "label": "规则书"})
    mod_col = f"modules_{sid}"
    if mod_col in all_cols:
        result.append({"name": mod_col, "label": "模组"})
    return jsonify(result)


@app.route("/api/upload_module", methods=["POST"])
def upload_module():
    """上传模组 PDF 并为当前会话构建专属向量库"""
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "请选择 PDF 文件"}), 400
    if not f.filename.lower().endswith(".pdf"):
        return jsonify({"error": "只支持 PDF 文件"}), 400

    session_id = request.form.get("session_id", "default")
    collection_name = f"modules_{session_id}"

    filename = secure_filename(f.filename)
    save_path = os.path.join(KNOWLEDGE_DIR, filename)
    f.save(save_path)

    logger.info("开始构建模组向量库 [%s]: %s", collection_name, filename)
    try:
        build_vectorstore(filename, collection_name=collection_name)
    except Exception as e:
        logger.error("模组构建失败: %s", e)
        return jsonify({"error": str(e)}), 500

    return jsonify({"ok": True, "filename": filename})


if __name__ == "__main__":
    app.run(debug=True)
