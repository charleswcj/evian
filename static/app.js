/* Aurora Data Agent 前端交互逻辑（精简版：对话 + 文件上传 + 可选 RAG 知识库） */

const messagesEl = document.getElementById("messages");
const form = document.getElementById("chat-form");
const input = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");
const resetBtn = document.getElementById("reset-btn");
const threadPill = document.getElementById("thread-pill");
const quickPrompts = document.getElementById("quick-prompts");
const themeBtn = document.getElementById("theme-btn");
const menuBtn = document.getElementById("menu-btn");
const sidebar = document.getElementById("sidebar");
const sidebarBackdrop = document.getElementById("sidebar-backdrop");
const sidebarNav = document.getElementById("sidebar-nav");
const pageTitle = document.getElementById("page-title");
const knowledgeBody = document.getElementById("knowledge-body");
const chatAttachments = document.getElementById("chat-attachments");
const chatFileUpload = document.getElementById("chat-file-upload");

const initialWelcomeHTML = messagesEl.innerHTML;

let threadId = sessionStorage.getItem("aurora-thread") || makeThreadId();
let busy = false;
let chatUploads = [];

/* ---------- 主题 / 侧边栏 / RAG 开关 ---------- */
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("aurora-theme", theme);
}
applyTheme(localStorage.getItem("aurora-theme") || "light");

themeBtn.addEventListener("click", () => {
  applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
});

function closeSidebar() {
  sidebar.classList.remove("open");
  sidebarBackdrop.classList.remove("show");
}

menuBtn.addEventListener("click", () => {
  sidebar.classList.toggle("open");
  sidebarBackdrop.classList.toggle("show", sidebar.classList.contains("open"));
});
sidebarBackdrop.addEventListener("click", closeSidebar);

function makeThreadId() {
  const id = "thread-" + Math.random().toString(36).slice(2, 8);
  sessionStorage.setItem("aurora-thread", id);
  return id;
}

threadPill.textContent = "thread · " + threadId.replace("thread-", "");

/* ---------- 工具函数 ---------- */
function scrollToBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatArgs(args) {
  if (!args || Object.keys(args).length === 0) return "";
  return JSON.stringify(args);
}

async function fetchJSON(url, options) {
  const res = await fetch(url, options);
  let data = null;
  try {
    data = await res.json();
  } catch (_) {
    /* ignore */
  }
  if (!res.ok) throw new Error((data && data.detail) || "请求失败 (" + res.status + ")");
  return data;
}

function currentView() {
  const active = document.querySelector(".view.active");
  return active ? active.id.replace("view-", "") : "chat";
}

/* ---------- 视图导航 ---------- */
const VIEW_TITLES = { chat: "数据工作区助手", knowledge: "知识库" };

function switchView(view) {
  document.querySelectorAll(".nav-item").forEach((item) => {
    item.classList.toggle("active", item.dataset.view === view);
  });
  document.querySelectorAll(".view").forEach((section) => {
    section.classList.toggle("active", section.id === "view-" + view);
  });
  pageTitle.textContent = VIEW_TITLES[view] || "数据工作区助手";
  closeSidebar();
  if (view === "knowledge") loadKnowledge();
}

sidebarNav.addEventListener("click", (event) => {
  const link = event.target.closest("a.nav-item");
  if (!link) return;
  closeSidebar();
  if (!link.dataset.view) return; // 数据看台等跨页面标签交给浏览器跳转
  event.preventDefault();
  switchView(link.dataset.view);
  history.replaceState(null, "", "/assistant?view=" + link.dataset.view);
});

/* ---------- 对话渲染 ---------- */
function removeWelcome() {
  const welcome = messagesEl.querySelector(".hero-welcome");
  if (welcome) welcome.remove();
}

function appendUserMessage(text) {
  removeWelcome();
  const msg = el("div", "msg user");
  msg.appendChild(el("div", "bubble", text));
  messagesEl.appendChild(msg);
  scrollToBottom();
}

function appendErrorMessage(text) {
  const msg = el("div", "msg assistant");
  const avatar = el("div", "msg-avatar", "✦");
  const body = el("div", "assistant-body");
  body.appendChild(el("div", "error-bubble", text));
  msg.append(avatar, body);
  messagesEl.appendChild(msg);
  scrollToBottom();
}

function createStep(step, index) {
  const node = el("div", "step");
  node.style.animationDelay = index * 0.05 + "s";
  if (step.type === "tool_call") {
    const args = formatArgs(step.args);
    node.innerHTML =
      '<span class="step-icon">🛠️</span><span>调用工具 <strong>' +
      escapeHtml(step.name) +
      "</strong>" +
      (args ? " <code>" + escapeHtml(args) + "</code>" : "") +
      "</span>";
  } else {
    const details = document.createElement("details");
    details.className = "step-details";
    const summary = document.createElement("summary");
    summary.innerHTML =
      '<span class="step-icon">✓</span><strong>' + escapeHtml(step.name) + "</strong> 返回结果";
    const pre = document.createElement("pre");
    pre.className = "step-result-content";
    const content = String(step.content || "");
    pre.textContent = content.length > 1200 ? content.slice(0, 1200) + "\n…（已截断）" : content;
    details.append(summary, pre);
    node.appendChild(details);
    node.classList.add("step-result");
  }
  return node;
}

function createStreamMessage() {
  const msg = el("div", "msg assistant");
  const avatar = el("div", "msg-avatar", "✦");
  const body = el("div", "assistant-body");
  const stepsNode = el("div", "steps");
  const card = el("div", "answer-card");
  const label = el("div", "answer-label", "✦ Structured Response");
  const answerText = el("div", "answer-text streaming");
  card.append(label, answerText);
  body.append(stepsNode, card);
  msg.append(avatar, body);
  messagesEl.appendChild(msg);
  scrollToBottom();
  return { msg, body, stepsNode, card, answerText, rawAnswer: "", stepCount: 0 };
}

function appendStep(ui, step) {
  ui.stepsNode.appendChild(createStep(step, ui.stepCount));
  ui.stepCount += 1;
  scrollToBottom();
}

function renderAnswer(ui, text) {
  ui.rawAnswer = text || "";
  try {
    ui.answerText.innerHTML = window.renderMarkdown
      ? window.renderMarkdown(ui.rawAnswer)
      : escapeHtml(ui.rawAnswer).replaceAll("\n", "<br/>");
  } catch (_) {
    ui.answerText.textContent = ui.rawAnswer;
  }
}

function finalizeStream(ui, reply) {
  const answer = reply && reply.answer ? reply.answer : "";
  if (answer) renderAnswer(ui, answer);
  ui.answerText.classList.remove("streaming");
  if (!ui.stepsNode.childElementCount) ui.stepsNode.remove();
  const details = reply && reply.details;
  if (details && !ui.card.querySelector(".weather-chip")) {
    ui.card.appendChild(el("div", "weather-chip", "✦ 摘要 · " + details));
  }
  const citations = (reply && reply.citations) || [];
  if (citations.length && !ui.card.querySelector(".citation-list")) {
    const list = el("div", "citation-list");
    citations.forEach((citation) => list.appendChild(el("span", "citation-chip", "📎 " + citation)));
    ui.card.appendChild(list);
  }
  scrollToBottom();
}

async function readSSE(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const dispatch = (block) => {
    let event = "message";
    const dataLines = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (!dataLines.length) return;
    try {
      onEvent(event, JSON.parse(dataLines.join("\n")));
    } catch (_) {
      /* 忽略无法解析的事件 */
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replaceAll("\r\n", "\n");
    let index;
    while ((index = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, index);
      buffer = buffer.slice(index + 2);
      dispatch(block);
    }
  }
  buffer += decoder.decode();
  if (buffer.trim()) dispatch(buffer);
}

/* ---------- 附件上传 ---------- */
function renderAttachments() {
  chatAttachments.innerHTML = "";
  chatUploads.forEach((item, index) => {
    const chip = el("span", "attachment-chip", "📎 " + item.path);
    const remove = el("button", "", "✕");
    remove.type = "button";
    remove.title = "移除附件";
    remove.addEventListener("click", () => {
      chatUploads.splice(index, 1);
      renderAttachments();
    });
    chip.appendChild(remove);
    chatAttachments.appendChild(chip);
  });
}

chatFileUpload.addEventListener("change", async () => {
  const files = Array.from(chatFileUpload.files || []);
  if (!files.length) return;
  for (const file of files) {
    const formData = new FormData();
    formData.append("file", file);
    try {
      const data = await fetchJSON("/api/files/upload?path=", { method: "POST", body: formData });
      chatUploads.push({ path: data.path });
    } catch (err) {
      alert("上传失败：" + err.message);
    }
  }
  chatFileUpload.value = "";
  renderAttachments();
  input.focus();
});

/* ---------- 发送流程 ---------- */
async function sendMessage(text) {
  const content = text.trim();
  if ((!content && chatUploads.length === 0) || busy) return;

  if (currentView() !== "chat") switchView("chat");
  busy = true;
  sendBtn.disabled = true;
  const attachPrefix = chatUploads.length
    ? "已上传文件：" + chatUploads.map((item) => item.path).join("、") + "\n"
    : "";
  const displayText = attachPrefix + (content || "请解析已上传的文件");
  chatUploads = [];
  renderAttachments();
  appendUserMessage(displayText);
  const ui = createStreamMessage();

  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: displayText,
        thread_id: threadId,
        user_id: "1",
      }),
    });

    if (!res.ok || !res.body) {
      let detail = "请求失败 (" + res.status + ")";
      try {
        const payload = await res.json();
        if (payload.detail) detail = payload.detail;
      } catch (_) {
        /* ignore */
      }
      throw new Error(detail);
    }

    let gotFinal = false;
    let streamError = "";

    await readSSE(res, (event, data) => {
      if (event === "tool_call") {
        appendStep(ui, { type: "tool_call", name: data.name, args: data.args });
      } else if (event === "tool_result") {
        appendStep(ui, { type: "tool_result", name: data.name, content: data.content });
      } else if (event === "delta") {
        renderAnswer(ui, ui.rawAnswer + (data.text || ""));
        scrollToBottom();
      } else if (event === "final") {
        gotFinal = true;
        finalizeStream(ui, data.reply);
      } else if (event === "error") {
        streamError = data.message || "流式响应出错";
      }
    });

    if (streamError) throw new Error(streamError);
    if (!gotFinal) throw new Error("流式响应意外中断");
  } catch (err) {
    const hasContent = ui.answerText.textContent.trim() || ui.stepCount > 0;
    if (!hasContent) ui.msg.remove();
    appendErrorMessage("出错了：" + (err && err.message ? err.message : String(err)));
  } finally {
    busy = false;
    sendBtn.disabled = false;
    input.focus();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = input.value;
  input.value = "";
  sendMessage(text);
});

quickPrompts.addEventListener("click", (event) => {
  const chip = event.target.closest(".prompt-chip");
  if (!chip) return;
  sendMessage(chip.textContent);
});

messagesEl.addEventListener("click", (event) => {
  const card = event.target.closest(".hero-card");
  if (!card) return;
  const title = card.querySelector(".hero-card-title");
  if (title) sendMessage(title.textContent);
});

resetBtn.addEventListener("click", () => {
  if (busy) return;
  threadId = makeThreadId();
  threadPill.textContent = "thread · " + threadId.replace("thread-", "");
  messagesEl.innerHTML = initialWelcomeHTML;
  switchView("chat");
  input.focus();
});

/* ---------- 知识库 ---------- */
async function loadKnowledge() {
  knowledgeBody.innerHTML = '<div class="loading-text">正在加载知识库…</div>';
  try {
    const data = await fetchJSON("/api/knowledge");
    const cards = (data.docs || [])
      .map(
        (doc) =>
          '<article class="knowledge-card"><div class="knowledge-card-head"><div><div class="knowledge-city">' +
          escapeHtml(doc.title) +
          '</div><div class="knowledge-meta">' +
          escapeHtml(doc.filename) +
          '</div></div><span class="knowledge-badge">' +
          String(doc.chunks) +
          ' 个片段</span></div><pre class="knowledge-content">' +
          escapeHtml(doc.content) +
          "</pre></article>"
      )
      .join("");
    knowledgeBody.innerHTML =
      '<div class="stat-grid" style="grid-template-columns: repeat(2, minmax(0, 1fr));">' +
      '<div class="stat-card"><div class="stat-label">收录文档</div><div class="stat-value">' +
      String(data.total_docs ?? 0) +
      '</div><div class="stat-hint">智能体根据问题自主检索</div></div>' +
      '<div class="stat-card"><div class="stat-label">切分片段</div><div class="stat-value">' +
      String(data.total_chunks ?? 0) +
      '</div><div class="stat-hint">chunk_size=350, overlap=50</div></div>' +
      "</div>" +
      '<div class="knowledge-grid">' +
      cards +
      "</div>";
  } catch (err) {
    knowledgeBody.innerHTML = '<div class="error-text">加载失败：' + escapeHtml(err.message || String(err)) + "</div>";
  }
}

const initialView = new URLSearchParams(window.location.search).get("view");
if (initialView === "knowledge") switchView("knowledge");
input.focus();