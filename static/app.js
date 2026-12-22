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
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function scrollToBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function formatArgs(args) {
  if (!args || Object.keys(args).length === 0) return "{}";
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

function appendTyping() {
  const msg = el("div", "msg assistant");
  msg.dataset.typing = "true";
  const avatar = el("div", "msg-avatar", "☀️");
  const body = el("div", "assistant-body");
  const typing = el("div", "typing");
  typing.append(el("span"), el("span"), el("span"));
  body.appendChild(typing);
  msg.append(avatar, body);
  messagesEl.appendChild(msg);
  scrollToBottom();
  return msg;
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
  node.style.animationDelay = `${index * 0.08}s`;

  if (step.type === "tool_call") {
    node.innerHTML =
      '<span class="step-icon">🛠️</span><span>调用工具 <strong>' +
      escapeHtml(step.name) +
      '</strong> <code>' +
      escapeHtml(formatArgs(step.args)) +
      "</code></span>";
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

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function typeText(node, text) {
  node.textContent = "";
  const chars = Array.from(text || "");
  for (let i = 0; i < chars.length; i += 1) {
    node.textContent += chars[i];
    if (i % 2 === 0) {
      scrollToBottom();
      await sleep(18);
    }
  }
}

async function renderAssistant(data) {
  const typingMsg = messagesEl.querySelector('[data-typing="true"]');
  if (typingMsg) typingMsg.remove();

  const msg = el("div", "msg assistant");
  msg.style.animationDelay = "0.05s";
  const avatar = el("div", "msg-avatar", "☀️");
  const body = el("div", "assistant-body");

  const steps = (data.steps || []).filter(
    (s) => s.type === "tool_call" || s.type === "tool_result"
  );

  if (steps.length > 0) {
    const stepsNode = el("div", "steps");
    body.appendChild(stepsNode);
    msg.append(avatar, body);
    messagesEl.appendChild(msg);
    scrollToBottom();

    for (let i = 0; i < steps.length; i += 1) {
      const stepNode = createStep(steps[i], i);
      stepsNode.appendChild(stepNode);
      scrollToBottom();
      await sleep(420);
    }
  }

  const card = el("div", "answer-card");
  const label = el("div", "answer-label", "✦ Structured Response");
  const answerText = el("div", "answer-text");
  card.append(label, answerText);

  const conditions = data.reply && data.reply.weather_conditions;
  let chip = null;
  if (conditions) {
    chip = el("div", "weather-chip", "🌤 天气状况 · " + conditions);
    card.appendChild(chip);
  }

  body.appendChild(card);
  if (!msg.parentNode) {
    msg.append(avatar, body);
    messagesEl.appendChild(msg);
  }
  scrollToBottom();

  await typeText(answerText, (data.reply && data.reply.punny_response) || "（无回复）");
  scrollToBottom();
}

/* ---------- 发送流程 ---------- */
async function sendMessage(text) {
  const content = text.trim();
  if (!content || busy) return;

  busy = true;
  sendBtn.disabled = true;
  appendUserMessage(content);
  const typingMsg = appendTyping();

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: content,
        thread_id: threadId,
        user_id: "1",
        ...(userCoords || {}),
      }),
    });

    if (!res.ok) {
      let detail = `请求失败 (${res.status})`;
      try {
        const payload = await res.json();
        if (payload.detail) detail = payload.detail;
      } catch (_) {
        /* ignore */
      }
      throw new Error(detail);
    }

    const data = await res.json();
    await renderAssistant(data);
  } catch (err) {
    if (typingMsg && typingMsg.parentNode) typingMsg.remove();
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
        <p class="welcome-text">告诉我你的位置或城市，我会给你一个带双关语的天气回答。</p>
      </div>
    </div>`;
  input.focus();
});

input.focus();