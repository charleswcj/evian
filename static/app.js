/* Aurora Weather Agent 前端交互逻辑 */

const canvas = document.getElementById("bg-canvas");
const ctx = canvas.getContext("2d");
const messagesEl = document.getElementById("messages");
const form = document.getElementById("chat-form");
const input = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");
const resetBtn = document.getElementById("reset-btn");
const threadPill = document.getElementById("thread-pill");
const quickPrompts = document.getElementById("quick-prompts");
const statusSub = document.getElementById("status-sub");

let threadId = sessionStorage.getItem("aurora-thread") || makeThreadId();
let busy = false;
let particles = [];
let userCoords = null;

/* ---------- 浏览器定位（授权后优先使用，否则后端回退 IP 定位） ---------- */
function requestLocation() {
  if (!("geolocation" in navigator)) {
    if (statusSub) statusSub.textContent = "在线 · 使用 IP 定位";
    return;
  }
  navigator.geolocation.getCurrentPosition(
    (position) => {
      userCoords = {
        latitude: position.coords.latitude,
        longitude: position.coords.longitude,
      };
      if (statusSub) statusSub.textContent = "在线 · 已获取浏览器定位";
    },
    () => {
      if (statusSub) statusSub.textContent = "在线 · 使用 IP 定位";
    },
    { enableHighAccuracy: false, timeout: 6000, maximumAge: 600000 }
  );
}
requestLocation();

/* ---------- 背景粒子 ---------- */
function makeThreadId() {
  const id = "thread-" + Math.random().toString(36).slice(2, 8);
  sessionStorage.setItem("aurora-thread", id);
  return id;
}

function resizeCanvas() {
  const dpr = window.devicePixelRatio || 1;
  canvas.width = window.innerWidth * dpr;
  canvas.height = window.innerHeight * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function initParticles() {
  const count = Math.min(70, Math.floor(window.innerWidth / 22));
  particles = Array.from({ length: count }, () => ({
    x: Math.random() * window.innerWidth,
    y: Math.random() * window.innerHeight,
    r: Math.random() * 1.8 + 0.5,
    vx: (Math.random() - 0.5) * 0.18,
    vy: -(Math.random() * 0.25 + 0.05),
    alpha: Math.random() * 0.5 + 0.15,
    hue: [190, 260, 25][Math.floor(Math.random() * 3)],
  }));
}

function drawParticles() {
  ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);
  for (const p of particles) {
    p.x += p.vx;
    p.y += p.vy;
    if (p.y < -10) {
      p.y = window.innerHeight + 10;
      p.x = Math.random() * window.innerWidth;
    }
    if (p.x < -10) p.x = window.innerWidth + 10;
    if (p.x > window.innerWidth + 10) p.x = -10;

    ctx.beginPath();
    ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
    ctx.fillStyle = `hsla(${p.hue}, 90%, 75%, ${p.alpha})`;
    ctx.shadowColor = `hsla(${p.hue}, 90%, 70%, 0.8)`;
    ctx.shadowBlur = 8;
    ctx.fill();
  }
  ctx.shadowBlur = 0;
  requestAnimationFrame(drawParticles);
}

window.addEventListener("resize", () => {
  resizeCanvas();
  initParticles();
});
resizeCanvas();
initParticles();
drawParticles();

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
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatArgs(args) {
  if (!args || Object.keys(args).length === 0) return "";
  return JSON.stringify(args);
}

threadPill.textContent = "thread · " + threadId.replace("thread-", "");

/* ---------- 消息渲染 ---------- */
function appendUserMessage(text) {
  const msg = el("div", "msg user");
  const avatar = el("div", "msg-avatar", "🧑");
  const bubble = el("div", "bubble", text);
  msg.append(avatar, bubble);
  messagesEl.appendChild(msg);
  scrollToBottom();
}

function appendErrorMessage(text) {
  const msg = el("div", "msg assistant");
  const avatar = el("div", "msg-avatar", "⚠️");
  const body = el("div", "assistant-body");
  const bubble = el("div", "bubble error-bubble", text);
  body.appendChild(bubble);
  msg.append(avatar, body);
  messagesEl.appendChild(msg);
  scrollToBottom();
}

function createStep(step, index) {
  const node = el("div", "step");
  node.style.animationDelay = `${index * 0.05}s`;

  if (step.type === "tool_call") {
    const args = formatArgs(step.args);
    node.innerHTML =
      '<span class="step-icon">🛠️</span><span>调用工具 <strong>' +
      escapeHtml(step.name) +
      "</strong>" +
      (args ? " <code>" + escapeHtml(args) + "</code>" : "") +
      "</span>";
  } else {
    node.innerHTML =
      '<span class="step-icon">✅</span><span><strong>' +
      escapeHtml(step.name) +
      "</strong> 返回：<code>" +
      escapeHtml(step.content) +
      "</code></span>";
  }
  return node;
}

/* ---------- 流式消息容器 ---------- */
function createStreamMessage() {
  const msg = el("div", "msg assistant");
  const avatar = el("div", "msg-avatar", "☀️");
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
  return { msg, body, stepsNode, card, answerText, stepCount: 0 };
}

function appendStep(ui, step) {
  ui.stepsNode.appendChild(createStep(step, ui.stepCount));
  ui.stepCount += 1;
  scrollToBottom();
}

function finalizeStream(ui, reply) {
  const answer = reply && reply.answer ? reply.answer : "";
  if (answer) ui.answerText.textContent = answer;
  ui.answerText.classList.remove("streaming");
  if (!ui.stepsNode.childElementCount) ui.stepsNode.remove();
  const conditions = reply && reply.weather_conditions;
  if (conditions && !ui.card.querySelector(".weather-chip")) {
    ui.card.appendChild(el("div", "weather-chip", "🌤 天气状况 · " + conditions));
  }
  scrollToBottom();
}

/* ---------- SSE 解析 ---------- */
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

/* ---------- 发送流程 ---------- */
async function sendMessage(text) {
  const content = text.trim();
  if (!content || busy) return;

  busy = true;
  sendBtn.disabled = true;
  appendUserMessage(content);
  const ui = createStreamMessage();

  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: content,
        thread_id: threadId,
        user_id: "1",
        ...(userCoords || {}),
      }),
    });

    if (!res.ok || !res.body) {
      let detail = `请求失败 (${res.status})`;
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
        ui.answerText.textContent += data.text || "";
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
    if (!hasContent) {
      ui.msg.remove();
      appendErrorMessage("出错了：" + (err && err.message ? err.message : String(err)));
    } else {
      appendErrorMessage("出错了：" + (err && err.message ? err.message : String(err)));
    }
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
  chip.blur();
});

resetBtn.addEventListener("click", () => {
  if (busy) return;
  threadId = makeThreadId();
  threadPill.textContent = "thread · " + threadId.replace("thread-", "");
  messagesEl.innerHTML = `
    <div class="welcome-card">
      <div class="welcome-avatar">☀️</div>
      <div class="welcome-body">
        <p class="welcome-title">已开启新对话</p>
        <p class="welcome-text">告诉我你的位置或城市，我会基于实时数据给出准确的天气报告。</p>
      </div>
    </div>`;
  input.focus();
});

input.focus();