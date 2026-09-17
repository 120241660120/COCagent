import json
import os
import shutil
import uuid
# from contextvars import ContextVar

# current_session_id: ContextVar[str] = ContextVar("session_id", default="default")
# current_character_id: ContextVar[str] = ContextVar("character_id", default="default")
# 为何删除：①线程依赖脆弱 ②与LangGraph的设计理念不符

_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
_SESSIONS_FILE = os.path.join(_DATA_DIR, "sessions_meta.json")
os.makedirs(_DATA_DIR, exist_ok=True)


# ═══════════════════════════════════════════════════════════
# Session metadata
# ═══════════════════════════════════════════════════════════

def _load_meta() -> dict:
    if not os.path.exists(_SESSIONS_FILE):
        return {}
    with open(_SESSIONS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_meta(meta: dict) -> None:
    with open(_SESSIONS_FILE, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def get_session_meta(sid: str) -> dict:
    return _load_meta().get(sid, {})


def set_session_name(sid: str, name: str) -> dict:
    meta = _load_meta()
    if sid not in meta:
        meta[sid] = {}
    meta[sid]["name"] = name.strip()
    _save_meta(meta)
    return meta[sid]


def remove_session_meta(sid: str) -> None:
    meta = _load_meta()
    meta.pop(sid, None)
    _save_meta(meta)


# ═══════════════════════════════════════════════════════════
# Character cards (multi per session)
# ═══════════════════════════════════════════════════════════

def _char_dir(sid: str) -> str:
    d = os.path.join(_DATA_DIR, "characters", sid)
    os.makedirs(d, exist_ok=True)
    return d


def _char_path(sid: str, cid: str) -> str:
    return os.path.join(_char_dir(sid), f"{cid}.json")


def _index_path(sid: str) -> str:
    return os.path.join(_char_dir(sid), "_index.json")


def _load_index(sid: str) -> dict:
    path = _index_path(sid)
    if not os.path.exists(path):
        return {"active": None, "chars": {}}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_index(sid: str, idx: dict) -> None:
    with open(_index_path(sid), "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=2)


def list_characters(sid: str) -> list[dict]:
    """列出会话下所有角色卡摘要"""
    idx = _load_index(sid)
    result = []
    for cid, meta in idx.get("chars", {}).items():
        result.append({
            "id": cid,
            "name": meta.get("name", "未命名"),
            "active": cid == idx.get("active"),
        })
    result.sort(key=lambda c: c["name"])
    return result


def create_character(sid: str, name: str = "") -> dict:
    """创建一张空白角色卡，返回角色 ID"""
    cid = uuid.uuid4().hex[:8]
    idx = _load_index(sid)
    # 第一张自动设为活跃
    if idx["active"] is None:
        idx["active"] = cid
    idx["chars"][cid] = {"name": name.strip() or f"调查员{len(idx['chars']) + 1}"}
    _save_index(sid, idx)
    save_character(sid, cid, {"name": idx["chars"][cid]["name"]})
    return {"id": cid, "name": idx["chars"][cid]["name"], "active": idx["active"] == cid}


def get_active_character_id(sid: str) -> str | None:
    """获取当前活跃的角色 ID"""
    return _load_index(sid).get("active")


def set_active_character(sid: str, cid: str) -> bool:
    """设置当前活跃角色"""
    idx = _load_index(sid)
    if cid not in idx.get("chars", {}):
        return False
    idx["active"] = cid
    _save_index(sid, idx)
    return True


def save_character(sid: str, cid: str, char: dict) -> None:
    """存储角色卡，首次保存时自动注册到索引"""
    idx = _load_index(sid)
    # 首次创建：自动注册到索引
    if cid not in idx["chars"]:
        name = char.get("name", "").strip()
        idx["chars"][cid] = {"name": name or f"调查员{len(idx['chars']) + 1}"}
        if idx["active"] is None:
            idx["active"] = cid
    elif "name" in char:
        idx["chars"][cid]["name"] = char["name"]
    _save_index(sid, idx)
    with open(_char_path(sid, cid), "w", encoding="utf-8") as f:
        json.dump(char, f, ensure_ascii=False, indent=2)


def load_character(sid: str, cid: str) -> dict | None:
    """加载角色卡"""
    path = _char_path(sid, cid)
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def delete_character(sid: str, cid: str) -> bool:
    """删除角色卡"""
    path = _char_path(sid, cid)
    idx = _load_index(sid)
    if cid in idx["chars"]:
        del idx["chars"][cid]
    if idx["active"] == cid:
        # 选第一张剩余的作为活跃
        idx["active"] = next(iter(idx["chars"]), None)
    _save_index(sid, idx)
    if os.path.exists(path):
        os.remove(path)
        return True
    return False


def delete_session_characters(sid: str) -> None:
    """删除会话下所有角色卡（删除会话时调用）"""
    d = _char_dir(sid)
    if os.path.exists(d):
        shutil.rmtree(d)
