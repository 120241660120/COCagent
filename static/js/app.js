const chatBox = document.getElementById("chatBox");
const messageInput = document.getElementById("messageInput");
const sendBtn = document.getElementById("sendBtn");
const sessionList = document.getElementById("sessionList");
const newChatBtn = document.getElementById("newChatBtn");
const moduleUpload = document.getElementById("moduleUpload");
const uploadLabel = document.getElementById("uploadLabel");
const collectionList = document.getElementById("collectionList");

// ── session state ──────────────────────────────────────
let currentSession = _loadCurrentSession();

function _loadCurrentSession() {
    return localStorage.getItem("coc_current_session") || _genSessionId();
}

function _saveCurrentSession() {
    localStorage.setItem("coc_current_session", currentSession);
}

function _genSessionId() {
    return Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
}

// ── render ─────────────────────────────────────────────
function renderSidebar() {
    sessionList.innerHTML = "";

    fetch("/api/sessions")
        .then(r => r.json())
        .then(ids => {
            // 确保当前 session 在列表里
            if (!ids.includes(currentSession)) {
                ids.push(currentSession);
            }
            ids.forEach(id => {
                const item = document.createElement("div");
                item.className = "session-item" + (id === currentSession ? " active" : "");

                const name = document.createElement("span");
                name.className = "session-name";
                name.textContent = _formatSessionName(id);
                name.title = id;
                name.addEventListener("click", () => switchSession(id));

                const del = document.createElement("button");
                del.className = "delete-btn";
                del.textContent = "×";
                del.addEventListener("click", (e) => {
                    e.stopPropagation();
                    deleteSession(id);
                });

                item.appendChild(name);
                item.appendChild(del);
                sessionList.appendChild(item);
            });
        });
}

function _formatSessionName(id) {
    // 如果 session ID 是时间戳格式，转成可读的
    try {
        const ts = parseInt(id, 36);
        if (!isNaN(ts) && ts > 1700000000000) {
            const d = new Date(ts);
            return d.toLocaleString("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
        }
    } catch (_) { /* fall through */ }
    return id.length > 16 ? id.slice(0, 14) + "..." : id;
}

// ── messages ───────────────────────────────────────────
function addMessage(role, text) {
    const div = document.createElement("div");
    div.className = `message ${role}`;

    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = role === "user" ? "🔍" : "🔮";

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    if (text) bubble.textContent = text;

    div.appendChild(avatar);
    div.appendChild(bubble);
    chatBox.appendChild(div);
    chatBox.scrollTop = chatBox.scrollHeight;
    return div;
}

function clearChat() {
    chatBox.innerHTML = "";
    // 加上默认问候
    addMessage("assistant", "你好，调查员。有什么我可以帮你的？");
}

// ── session actions ────────────────────────────────────
function switchSession(id) {
    if (id === currentSession) return;
    currentSession = id;
    _saveCurrentSession();
    _loadHistoryAndRender();
    renderSidebar();
}

function newSession() {
    currentSession = _genSessionId();
    _saveCurrentSession();
    clearChat();
    renderSidebar();
}

async function deleteSession(id) {
    await fetch(`/api/sessions/${id}`, { method: "DELETE" });
    if (id === currentSession) {
        // 当前会话被删，新建一个
        currentSession = _genSessionId();
        _saveCurrentSession();
        clearChat();
    }
    renderSidebar();
}

async function _loadHistoryAndRender() {
    clearChat();
    try {
        const r = await fetch(`/api/sessions/${currentSession}`);
        if (!r.ok) return;
        const msgs = await r.json();
        msgs.forEach(msg => {
            if (msg.type === "SystemMessage" || msg.type === "ToolMessage") return;
            const role = msg.type === "HumanMessage" ? "user" : "assistant";
            let text = msg.content || "";
            if (msg.tool_calls && msg.tool_calls.length) {
                text = "[工具调用: " + msg.tool_calls.map(tc => tc.name).join(", ") + "]";
            }
            if (text) addMessage(role, text);
        });
    } catch (_) {
        // ignore
    }
}

// ── send ───────────────────────────────────────────────
async function sendMessage() {
    const text = messageInput.value.trim();
    if (!text) return;

    messageInput.disabled = true;
    sendBtn.disabled = true;

    addMessage("user", text);
    messageInput.value = "";

    const aiMsg = addMessage("assistant", "");
    const bubble = aiMsg.querySelector(".bubble");

    try {
        const res = await fetch("/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: text, session_id: currentSession }),
        });

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split("\n");
            buffer = lines.pop() || "";

            for (const line of lines) {
                if (!line.startsWith("data: ")) continue;
                const payload = line.slice(6);
                if (payload === "[DONE]") continue;

                try {
                    const data = JSON.parse(payload);
                    if (data.type === "tool") {
                        bubble.textContent = `正在查询: ${data.tools.join(", ")}...`;
                    } else if (data.type === "tool_done") {
                        bubble.textContent = "正在整理回答...";
                    } else if (data.type === "text") {
                        bubble.textContent = data.content;
                    }
                } catch (e) {
                    // ignore
                }
            }
            chatBox.scrollTop = chatBox.scrollHeight;
        }
    } catch (err) {
        bubble.textContent = "出错了，请稍后再试。";
    }

    messageInput.disabled = false;
    sendBtn.disabled = false;
    messageInput.focus();

    // 刷新侧边栏（新 session 首次对话后需要出现在列表里）
    renderSidebar();
}

// ── knowledge base ─────────────────────────────────────
function renderCollections() {
    fetch("/api/collections")
        .then(r => r.json())
        .then(names => {
            collectionList.innerHTML = "";
            const labels = { rules: "规则书", modules: "模组" };
            names.forEach(name => {
                const item = document.createElement("div");
                item.className = "collection-item";
                const dot = document.createElement("span");
                dot.className = "dot";
                const text = document.createElement("span");
                text.textContent = labels[name] || name;
                item.appendChild(dot);
                item.appendChild(text);
                collectionList.appendChild(item);
            });
        });
}

moduleUpload.addEventListener("change", async () => {
    const file = moduleUpload.files[0];
    if (!file) return;

    uploadLabel.textContent = "上传中...";
    uploadLabel.classList.add("uploading");

    const form = new FormData();
    form.append("file", file);

    try {
        const r = await fetch("/api/upload_module", { method: "POST", body: form });
        const data = await r.json();
        if (data.ok) {
            renderCollections();
        } else {
            alert("上传失败: " + (data.error || "未知错误"));
        }
    } catch (e) {
        alert("上传出错: " + e.message);
    }

    uploadLabel.textContent = "＋ 上传模组 PDF";
    uploadLabel.classList.remove("uploading");
    moduleUpload.value = "";
});

// ── events ─────────────────────────────────────────────
sendBtn.addEventListener("click", sendMessage);
messageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendMessage();
});
newChatBtn.addEventListener("click", newSession);

// ── init ───────────────────────────────────────────────
renderSidebar();
_loadHistoryAndRender();
renderCollections();
