/*
 * Copyright (c) 2026 Recklight Holdings, LLC. All rights reserved.
 * MyMyChart Web — Chat UI JavaScript
 */

// ── Markdown renderer (light, no deps) ──────────────────────────────────────
function renderMarkdown(text) {
  // If marked.js is loaded (report page), use it; otherwise basic rendering
  if (typeof marked !== "undefined") return marked.parse(text);
  return text
    .replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>")
    .replace(/\*(.*?)\*/g, "<em>$1</em>")
    .replace(/`(.*?)`/g, "<code>$1</code>")
    .replace(/\n/g, "<br>");
}

// ── Chat send ────────────────────────────────────────────────────────────────
async function sendMessage(event) {
  if (event) event.preventDefault();

  const input   = document.getElementById("user-input");
  const sendBtn = document.getElementById("send-btn");
  const messages = document.getElementById("messages");
  const text = input.value.trim();
  if (!text) return;

  // Add user bubble
  appendMessage("user", text);
  input.value = "";
  input.style.height = "auto";
  sendBtn.disabled = true;

  // Add typing indicator
  const typingId = "typing-" + Date.now();
  appendMessage("assistant", "…", typingId, true);

  // Send to server via SSE
  let responseText = "";
  const formData = new FormData();
  formData.append("message", text);

  try {
    const resp = await fetch("/chat/message", { method: "POST", body: formData });
    if (!resp.ok) throw new Error(`Server error ${resp.status}`);

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop(); // keep incomplete line

      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        try {
          const data = JSON.parse(line.slice(6));
          if (data.type === "text") {
            responseText += data.text;
            updateMessage(typingId, renderMarkdown(responseText));
          } else if (data.type === "done") {
            break;
          }
        } catch {}
      }
    }
  } catch (err) {
    updateMessage(typingId, "⚠️ Error: " + err.message);
  } finally {
    removeTypingClass(typingId);
    sendBtn.disabled = false;
    input.focus();
  }
}

// ── Keyboard shortcut: Shift+Enter = newline, Enter = send ───────────────────
function handleKey(e) {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage(null);
  }
  // Auto-grow textarea
  const ta = e.target;
  ta.style.height = "auto";
  ta.style.height = Math.min(ta.scrollHeight, 160) + "px";
}

// ── DOM helpers ──────────────────────────────────────────────────────────────
function appendMessage(role, html, id, isTyping) {
  const messages = document.getElementById("messages");
  const div = document.createElement("div");
  div.className = "message " + (role === "user" ? "user-msg" : "assistant-msg");
  if (isTyping) div.classList.add("typing-indicator");
  if (id) div.id = id;
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.innerHTML = role === "user" ? escapeHtml(html) : html;
  div.appendChild(bubble);
  messages.appendChild(div);
  messages.scrollTop = messages.scrollHeight;
}

function updateMessage(id, html) {
  const el = document.getElementById(id);
  if (el) {
    el.querySelector(".msg-bubble").innerHTML = html;
    document.getElementById("messages").scrollTop = 99999;
  }
}

function removeTypingClass(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("typing-indicator");
}

function escapeHtml(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;")
             .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
