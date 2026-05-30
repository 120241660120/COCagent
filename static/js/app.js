const chatBox = document.getElementById("chatBox");
const messageInput = document.getElementById("messageInput");
const sendBtn = document.getElementById("sendBtn");
const sessionId = "default";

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
            body: JSON.stringify({ message: text, session_id: sessionId }),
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
                    // 忽略解析错误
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
}

sendBtn.addEventListener("click", sendMessage);
messageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendMessage();
});
