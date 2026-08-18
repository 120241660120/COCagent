const chatBox = document.getElementById("chatBox");
const messageInput = document.getElementById("messageInput");
const sendBtn = document.getElementById("sendBtn");
const sessionList = document.getElementById("sessionList");
const newChatBtn = document.getElementById("newChatBtn");
const moduleUpload = document.getElementById("moduleUpload");
const uploadLabel = document.getElementById("uploadLabel");
const collectionList = document.getElementById("collectionList");
const charSelect = document.getElementById("charSelect");
const charActions = document.getElementById("charActions");

// ── session state ────────────────────────────────────────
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

// ── character state ──────────────────────────────────────
let currentCharacter = localStorage.getItem("coc_current_character") || "default";

function _saveCurrentCharacter() {
    localStorage.setItem("coc_current_character", currentCharacter);
}

// ── render ─────────────────────────────────────────────
function renderSidebar() {
    sessionList.innerHTML = "";

    fetch("/api/sessions")
        .then(r => r.json())
        .then(items => {
            if (!Array.isArray(items)) items = [];
            if (!items.find(it => it.id === currentSession)) {
                items.push({ id: currentSession, name: _formatSessionName(currentSession) });
            }
            items.forEach(item => {
                const row = document.createElement("div");
                row.className = "session-item" + (item.id === currentSession ? " active" : "");

                const nameSpan = document.createElement("span");
                nameSpan.className = "session-name";
                nameSpan.textContent = item.name || item.id;
                nameSpan.title = item.id;
                nameSpan.addEventListener("click", () => switchSession(item.id));
                nameSpan.addEventListener("dblclick", () => renameSession(item.id, item.name));

                const del = document.createElement("button");
                del.className = "delete-btn";
                del.textContent = "×";
                del.addEventListener("click", (e) => {
                    e.stopPropagation();
                    deleteSession(item.id);
                });

                row.appendChild(nameSpan);
                row.appendChild(del);
                sessionList.appendChild(row);
            });
        });
}

function _formatSessionName(id) {
    try {
        const ts = parseInt(id, 36);
        if (!isNaN(ts) && ts > 1700000000000) {
            const d = new Date(ts);
            return d.toLocaleString("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
        }
    } catch (_) { /* fall through */ }
    return id.slice(0, 10) + "...";
}

function renameSession(sid, oldName) {
    const newName = prompt("重命名会话：", oldName || "");
    if (!newName || !newName.trim()) return;
    fetch(`/api/sessions/${sid}/name`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: newName.trim() }),
    })
        .then(r => r.json())
        .then(() => renderSidebar());
}

// ── character list ───────────────────────────────────────
function renderCharacterList() {
    fetch(`/api/characters?session_id=${currentSession}`)
        .then(r => r.json())
        .then(chars => {
            if (!Array.isArray(chars)) chars = [];
            charSelect.innerHTML = "";

            if (chars.length === 0) {
                const opt = document.createElement("option");
                opt.value = "";
                opt.textContent = "无角色卡";
                charSelect.appendChild(opt);
                currentCharacter = "default";
                _saveCurrentCharacter();
                charActions.style.display = "none";
            } else {
                chars.forEach(c => {
                    const opt = document.createElement("option");
                    opt.value = c.id;
                    opt.textContent = c.name;
                    if (c.id === currentCharacter && c.active) opt.selected = true;
                    charSelect.appendChild(opt);
                });
                // 如果当前角色不在列表中，选第一个
                if (!chars.find(c => c.id === currentCharacter)) {
                    currentCharacter = chars[0].id;
                    _saveCurrentCharacter();
                    setActiveChar(currentCharacter);
                }
                charSelect.value = currentCharacter;
                charActions.style.display = "flex";
            }
        });
}

function setActiveChar(cid) {
    fetch(`/api/characters/${cid}/active?session_id=${currentSession}`, { method: "PUT" });
}

function deleteCurrentChar() {
    const name = charSelect.selectedOptions[0]?.textContent || "当前角色";
    if (!confirm(`确定删除「${name}」？`)) return;
    fetch(`/api/characters/${currentCharacter}?session_id=${currentSession}`, { method: "DELETE" })
        .then(r => r.json())
        .then(data => {
            if (data.ok) {
                renderCharacterList();
                renderCharacterCard();
            }
        });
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
    if (text) bubble.textContent = _stripMarkdown(text);

    div.appendChild(avatar);
    div.appendChild(bubble);
    chatBox.appendChild(div);
    chatBox.scrollTop = chatBox.scrollHeight;
    return div;
}

function clearChat() {
    chatBox.innerHTML = "";
    addMessage("assistant", "你好，调查员。有什么我可以帮你的？");
}

// ── session actions ────────────────────────────────────
function switchSession(id) {
    if (id === currentSession) return;
    currentSession = id;
    _saveCurrentSession();
    _loadHistoryAndRender();
    renderSidebar();
    renderCharacterList();
    renderCharacterCard();
    renderCollections();
}

function newSession() {
    currentSession = _genSessionId();
    _saveCurrentSession();
    currentCharacter = "default";
    _saveCurrentCharacter();
    clearChat();
    renderSidebar();
    renderCharacterList();
    renderCharacterCard();
    renderCollections();
}

async function deleteSession(id) {
    await fetch(`/api/sessions/${id}`, { method: "DELETE" });
    if (id === currentSession) {
        currentSession = _genSessionId();
        _saveCurrentSession();
        currentCharacter = "default";
        _saveCurrentCharacter();
        clearChat();
    }
    renderSidebar();
    renderCharacterList();
    renderCharacterCard();
}

async function _loadHistoryAndRender() {
    clearChat();
    try {
        const r = await fetch(`/api/sessions/${currentSession}`);
        if (!r.ok) return;
        const data = await r.json();
        const msgs = data.messages || data;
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
            body: JSON.stringify({
                message: text,
                session_id: currentSession,
                character_id: currentCharacter,
            }),
        });

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let accumulatedText = "";  // 累积 token 流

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
                        accumulatedText = "";  // 清空之前的文本
                    } else if (data.type === "tool_done") {
                        bubble.textContent = "正在整理回答...";
                        accumulatedText = "";
                    } else if (data.type === "chunk") {
                        // token 级流式：逐字追加
                        accumulatedText += data.content;
                        bubble.textContent = _stripMarkdown(accumulatedText);
                    } else if (data.type === "text") {
                        // 向后兼容：一次性文本（理论上不会再出现）
                        bubble.textContent = _stripMarkdown(data.content);
                        accumulatedText = data.content;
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

    renderSidebar();
    renderCharacterList();
    renderCharacterCard();
}

// ── knowledge base ─────────────────────────────────────
function renderCollections() {
    fetch(`/api/collections?session_id=${currentSession}`)
        .then(r => r.json())
        .then(cols => {
            collectionList.innerHTML = "";
            cols.forEach(col => {
                const item = document.createElement("div");
                item.className = "collection-item";
                const dot = document.createElement("span");
                dot.className = "dot";
                const text = document.createElement("span");
                text.textContent = col.label || col.name;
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
    form.append("session_id", currentSession);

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

// ── character card ──────────────────────────────────────
function renderCharacterCard() {
    const card = document.getElementById("charCard");

    if (!currentCharacter || currentCharacter === "default") {
        card.innerHTML = '<span style="color:#888;font-size:13px;">暂无角色卡</span>';
        charActions.style.display = "none";
        return;
    }

    fetch(`/api/characters/${currentCharacter}?session_id=${currentSession}`)
        .then(r => {
            if (!r.ok) throw new Error("no character");
            return r.json();
        })
        .then(char => {
            charActions.style.display = "flex";
            let html = `<div class="char-name">${_esc(char.name || "未命名")}</div>`;

            const attrs = ["STR", "CON", "SIZ", "DEX", "APP", "POW", "INT", "EDU"];
            html += '<div class="char-row">';
            attrs.forEach(a => {
                if (char[a] !== undefined) {
                    html += `<span><span class="label">${a}</span> ${char[a]}</span>`;
                }
            });
            html += "</div>";

            html += '<div class="char-section">派生</div><div class="char-row">';
            html += `<span><span class="label">HP</span> ${char.HP}/${char.max_hp}</span>`;
            html += `<span><span class="label">MP</span> ${char.MP}/${char.max_mp}</span>`;
            html += `<span><span class="label">SAN</span> ${char.SAN}/${char.max_san}</span>`;
            html += `<span><span class="label">Luck</span> ${char.Luck}</span>`;
            html += `<span><span class="label">MOV</span> ${char.MOV}</span>`;
            html += `<span><span class="label">DB</span> ${char.DB}</span>`;
            html += "</div>";

            if (char.occupation) {
                html += `<div class="char-section">职业</div><div class="char-row">`;
                html += `<span>${_esc(char.occupation)} | 信用 ${char.credit_rating || 0}%</span>`;
                html += "</div>";
            }

            const skills = char.skills || {};
            const keys = Object.keys(skills).filter(k => skills[k] > 0);
            if (keys.length) {
                html += '<div class="char-section">技能</div>';
                keys.sort((a, b) => skills[b] - skills[a]).forEach(k => {
                    html += `<div class="char-skill">${_esc(k)}：${skills[k]}%</div>`;
                });
            }

            if (char.occ_points !== undefined || char.interest_points !== undefined) {
                html += '<div class="char-section">剩余点数</div><div class="char-row">';
                html += `<span><span class="label">职业</span> ${char.occ_points || 0}</span>`;
                html += `<span><span class="label">兴趣</span> ${char.interest_points || 0}</span>`;
                html += "</div>";
            }

            card.innerHTML = html;
        })
        .catch(() => {
            card.innerHTML = '<span style="color:#888;font-size:13px;">暂无角色卡</span>';
            charActions.style.display = "none";
        });
}

async function exportCharacterCard() {
    if (!currentCharacter || currentCharacter === "default") return;
    try {
        const r = await fetch(`/api/characters/${currentCharacter}/export?session_id=${currentSession}`);
        if (!r.ok) throw new Error("export failed");
        const data = await r.json();
        await navigator.clipboard.writeText(data.st);
        const btn = document.getElementById("charExportBtn");
        btn.textContent = "✓";
        setTimeout(() => { btn.textContent = "📋"; }, 1500);
    } catch (e) {
        alert("导出失败: " + e.message);
    }
}

function _esc(s) {
    const div = document.createElement("div");
    div.textContent = s;
    return div.innerHTML;
}

// ── markdown stripping ──────────────────────────────────
function _stripMarkdown(text) {
    if (!text) return text;
    return text
        .replace(/^#{1,6}\s+/gm, "")
        .replace(/\*\*(.+?)\*\*/g, "$1")
        .replace(/\*(.+?)\*/g, "$1")
        .replace(/~~(.+?)~~/g, "$1")
        .replace(/`{1,3}[^`]*`{1,3}/g, "")
        .replace(/^[-*]\s+/gm, "")
        .replace(/^\d+\.\s+/gm, "");
}

// ── events ─────────────────────────────────────────────
sendBtn.addEventListener("click", sendMessage);
messageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendMessage();
});
newChatBtn.addEventListener("click", newSession);
charSelect.addEventListener("change", () => {
    const cid = charSelect.value;
    if (cid && cid !== currentCharacter) {
        currentCharacter = cid;
        _saveCurrentCharacter();
        setActiveChar(cid);
        renderCharacterCard();
    }
});
document.getElementById("charExportBtn").addEventListener("click", exportCharacterCard);
document.getElementById("charDeleteBtn").addEventListener("click", deleteCurrentChar);

// ── init ───────────────────────────────────────────────
renderSidebar();
renderCharacterList();
_loadHistoryAndRender();
renderCollections();
renderCharacterCard();
