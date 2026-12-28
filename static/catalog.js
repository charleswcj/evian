/* Aurora Data Catalog 前端逻辑：库表搜索、详情、任务记录与表级血缘图 */

const searchInput = document.getElementById("search-input");
const layerFilter = document.getElementById("layer-filter");
const domainFilter = document.getElementById("domain-filter");
const tableListEl = document.getElementById("table-list");
const tableTotalEl = document.getElementById("table-total");
const metaStatsEl = document.getElementById("meta-stats");
const currentNameEl = document.getElementById("current-name");
const currentBadgesEl = document.getElementById("current-badges");
const updatedAtEl = document.getElementById("updated-at");
const overviewBody = document.getElementById("overview-body");
const columnsBody = document.getElementById("columns-body");
const tasksBody = document.getElementById("tasks-body");
const modeToggle = document.getElementById("mode-toggle");
const depthSelect = document.getElementById("depth-select");
const relayoutBtn = document.getElementById("relayout-btn");
const lineageStatsEl = document.getElementById("lineage-stats");
const graphEmptyEl = document.getElementById("graph-empty");
const cyContainer = document.getElementById("cy");
const connOpenBtn = document.getElementById("conn-open-btn");
const connModal = document.getElementById("conn-modal");
const connCloseBtn = document.getElementById("conn-close-btn");
const connForm = document.getElementById("conn-form");
const connType = document.getElementById("conn-type");
const connHost = document.getElementById("conn-host");
const connPort = document.getElementById("conn-port");
const connUsername = document.getElementById("conn-username");
const connPassword = document.getElementById("conn-password");
const connDatabase = document.getElementById("conn-database");
const connDatabaseLabel = document.getElementById("conn-database-label");
const connNetworkFields = document.getElementById("conn-network-fields");
const connIncludeViews = document.getElementById("conn-include-views");
const connTestBtn = document.getElementById("conn-test-btn");
const connClearBtn = document.getElementById("conn-clear-btn");
const connResult = document.getElementById("conn-result");

let currentTableId = null;
let currentTable = null;
let currentTab = "overview";
let currentMode = "direct";
let currentDepth = Number(depthSelect.value || 3);
let cyInstance = null;
let currentLineage = null;
let searchTimer = null;
let connectionInfo = null;

/* ---------- 主题（与对话助手共用 localStorage） ---------- */
const themeBtn = document.getElementById("theme-btn");

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("aurora-theme", theme);
}

applyTheme(localStorage.getItem("aurora-theme") || "light");

if (themeBtn) {
  themeBtn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(next);
    if (cyInstance) {
      cyInstance.destroy();
      cyInstance = null;
    }
    if (currentTab === "lineage" && currentTableId) loadLineage();
  });
}
const DEFAULT_PORTS = { mysql: 3306, postgres: 5432, sqlserver: 1433, sqlite: 0 };

/* ---------- 工具函数 ---------- */
function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

async function fetchJSON(url, options) {
  const res = await fetch(url, options);
  let data = null;
  try {
    data = await res.json();
  } catch (_) {
    /* ignore */
  }
  if (!res.ok) {
    throw new Error((data && data.detail) || "请求失败 (" + res.status + ")");
  }
  return data;
}

function layerPill(layer) {
  const name = layer || "未分层";
  return '<span class="layer-pill ' + escapeHtml(name) + '">' + escapeHtml(name) + "</span>";
}

/* ---------- 左侧：元数据与表列表 ---------- */
async function loadMeta() {
  const meta = await fetchJSON("/api/catalog/meta");
  let statsText = "共 " + meta.table_count + " 张表 · " + meta.edge_count + " 条血缘边";
  if (connectionInfo && connectionInfo.configured) {
    statsText += " · 已连接 " + (connectionInfo.db_type || "") + " " + (connectionInfo.database || "");
  } else {
    statsText += " · 未连接数据库";
  }
  metaStatsEl.textContent = statsText;
  const currentLayer = layerFilter.value;
  layerFilter.innerHTML =
    '<option value="">全部分层</option>' +
    (meta.layers || [])
      .map(
        (item) =>
          '<option value="' +
          escapeHtml(item.name) +
          '">' +
          escapeHtml(item.name) +
          " (" +
          item.count +
          ")</option>"
      )
      .join("");
  layerFilter.value = currentLayer;
  const currentDomain = domainFilter.value;
  domainFilter.innerHTML =
    '<option value="">全部域</option>' +
    (meta.domains || [])
      .map(
        (item) =>
          '<option value="' +
          escapeHtml(item.name) +
          '">' +
          escapeHtml(item.name) +
          " (" +
          item.count +
          ")</option>"
      )
      .join("");
  domainFilter.value = currentDomain;
}

async function loadTables(preferSelect = false) {
  tableListEl.innerHTML = '<div class="empty-hint">加载中…</div>';
  try {
    const params = new URLSearchParams({
      keyword: searchInput.value.trim(),
      layer: layerFilter.value,
      domain: domainFilter.value,
      page: "1",
      page_size: "100",
    });
    const data = await fetchJSON("/api/catalog/tables?" + params.toString());
    tableTotalEl.textContent = String(data.total || 0);
    if (!data.items || !data.items.length) {
      tableListEl.innerHTML = '<div class="empty-hint">没有匹配的表</div>';
      return;
    }
    tableListEl.innerHTML = data.items
      .map(
        (item) =>
          '<div class="table-item' +
          (item.id === currentTableId ? " active" : "") +
          '" data-id="' +
          item.id +
          '">' +
          '<div class="table-item-name">' +
          escapeHtml(item.full_name) +
          "</div>" +
          '<div class="table-item-meta">' +
          layerPill(item.layer) +
          (item.domain ? "<span>" + escapeHtml(item.domain) + "</span>" : "") +
          "<span>上游 " +
          item.upstream_count +
          " · 下游 " +
          item.downstream_count +
          "</span></div></div>"
      )
      .join("");
    tableListEl.querySelectorAll(".table-item").forEach((node) => {
      node.addEventListener("click", () => selectTable(Number(node.dataset.id), true));
    });

    if (preferSelect) {
      const preferred =
        data.items.find((item) => item.table_name === "fin_otc_income_us_qi") || data.items[0];
      if (preferred) selectTable(preferred.id, false);
    }
  } catch (err) {
    tableListEl.innerHTML = '<div class="empty-hint">加载失败：' + escapeHtml(err.message) + "</div>";
  }
}

/* ---------- 表详情 ---------- */
function renderHeader(detail) {
  currentTable = detail;
  currentNameEl.textContent = detail.full_name;
  updatedAtEl.textContent = "更新于 " + (detail.updated_at || "-");
  currentBadgesEl.innerHTML =
    layerPill(detail.layer) +
    (detail.domain ? '<span class="badge">' + escapeHtml(detail.domain) + "</span>" : "") +
    (detail.db_name ? '<span class="badge">db: ' + escapeHtml(detail.db_name) + "</span>" : "") +
    (detail.schema_name ? '<span class="badge">schema: ' + escapeHtml(detail.schema_name) + "</span>" : "") +
    (detail.tags || []).map((tag) => '<span class="badge tag">' + escapeHtml(tag) + "</span>").join("");
}

function renderOverview(detail) {
  overviewBody.innerHTML =
    '<div class="stat-grid">' +
    '<div class="stat-card"><div class="stat-label">分层</div><div class="stat-value small">' +
    escapeHtml(detail.layer || "-") +
    "</div></div>" +
    '<div class="stat-card"><div class="stat-label">业务域</div><div class="stat-value small">' +
    escapeHtml(detail.domain || "-") +
    "</div></div>" +
    '<div class="stat-card"><div class="stat-label">上游表</div><div class="stat-value">' +
    detail.upstream_count +
    "</div></div>" +
    '<div class="stat-card"><div class="stat-label">下游表</div><div class="stat-value">' +
    detail.downstream_count +
    "</div></div>" +
    "</div>" +
    '<div class="info-card"><h3>基本信息</h3><div class="kv-grid">' +
    '<div class="kv"><span class="k">库名 db</span><span class="v">' +
    escapeHtml(detail.db_name || "-") +
    "</span></div>" +
    '<div class="kv"><span class="k">schema</span><span class="v">' +
    escapeHtml(detail.schema_name || "-") +
    "</span></div>" +
    '<div class="kv"><span class="k">表名</span><span class="v">' +
    escapeHtml(detail.table_name || "-") +
    "</span></div>" +
    '<div class="kv"><span class="k">完整名称</span><span class="v mono">' +
    escapeHtml(detail.full_name) +
    "</span></div>" +
    '<div class="kv"><span class="k">创建时间</span><span class="v">' +
    escapeHtml(detail.created_at || "-") +
    "</span></div>" +
    '<div class="kv"><span class="k">更新时间</span><span class="v">' +
    escapeHtml(detail.updated_at || "-") +
    "</span></div>" +
    "</div></div>" +
    '<div class="info-card"><h3>标签</h3><div class="tag-list">' +
    ((detail.tags || []).length
      ? detail.tags.map((tag) => '<span class="badge tag">' + escapeHtml(tag) + "</span>").join("")
      : '<span class="badge">暂无标签</span>') +
    "</div></div>";
}

function renderColumns(detail) {
  const columns = detail.columns || [];
  if (!columns.length) {
    columnsBody.innerHTML = '<div class="empty-hint">暂无列信息，可通过表元数据 CSV 的 columns_json 补充</div>';
    return;
  }
  const rows = columns
    .map((column) => {
      const name = typeof column === "string" ? column : column.name || "";
      const type = typeof column === "string" ? "" : column.type || column.dtype || "";
      const comment = typeof column === "string" ? "" : column.comment || column.description || "";
      return (
        "<tr><td class=\"mono\">" +
        escapeHtml(name) +
        '</td><td class="mono">' +
        escapeHtml(type || "-") +
        "</td><td>" +
        escapeHtml(comment || "-") +
        "</td></tr>"
      );
    })
    .join("");
  columnsBody.innerHTML =
    '<table class="data-table"><thead><tr><th>字段名</th><th>类型</th><th>说明</th></tr></thead><tbody>' +
    rows +
    "</tbody></table>";
}

function renderTasks(detail) {
  const tasks = detail.tasks || [];
  if (!tasks.length) {
    tasksBody.innerHTML = '<div class="empty-hint">暂无关联任务记录</div>';
    return;
  }
  tasksBody.innerHTML = tasks
    .map(
      (task) =>
        '<div class="task-card"><div class="task-head">' +
        '<span class="task-dir">' +
        (task.direction === "upstream" ? "上游任务" : "下游任务") +
        "</span>" +
        '<span class="rel-pill ' +
        escapeHtml(task.relation_type) +
        '">' +
        escapeHtml(task.relation_type) +
        "</span>" +
        '<span class="task-id">' +
        escapeHtml(task.task_id || "（无任务名）") +
        "</span>" +
        '<span class="task-other">' +
        (task.direction === "upstream" ? "来自 " : "产出 ") +
        escapeHtml(task.other_table) +
        "</span></div>" +
        (task.sql_text
          ? '<pre class="sql-block">' + escapeHtml(task.sql_text) + "</pre>"
          : '<div class="task-other" style="font-size:12px">无 SQL 文本记录</div>') +
        "</div>"
    )
    .join("");
}

async function selectTable(tableId, updateLineage) {
  currentTableId = tableId;
  document.querySelectorAll(".table-item").forEach((node) => {
    node.classList.toggle("active", Number(node.dataset.id) === tableId);
  });
  overviewBody.innerHTML = '<div class="empty-hint">加载中…</div>';
  try {
    const detail = await fetchJSON("/api/catalog/tables/" + tableId);
    renderHeader(detail);
    renderOverview(detail);
    renderColumns(detail);
    renderTasks(detail);
    if (updateLineage || currentTab === "lineage") loadLineage();
  } catch (err) {
    overviewBody.innerHTML = '<div class="empty-hint">加载失败：' + escapeHtml(err.message) + "</div>";
  }
}

/* ---------- 血缘图 ---------- */
function ensureCytoscapePlugin() {
  if (!window.cytoscape) return false;
  if (window._dagreRegistered) return true;
  const ext = window.cytoscapeDagre && window.cytoscapeDagre.default ? window.cytoscapeDagre.default : window.cytoscapeDagre;
  if (ext) {
    try {
      window.cytoscape.use(ext);
    } catch (_) {
      /* 已注册时忽略 */
    }
  }
  window._dagreRegistered = true;
  return true;
}

function getGraphPalette() {
  const dark = document.documentElement.dataset.theme === "dark";
  return dark
    ? {
        nodeBg: "#1e1f20",
        border: "#4b5563",
        text: "#e3e3e3",
        collect: "#34d399",
        mid: "#a78bfa",
        app: "#fbbf24",
        current: "#8ab4f8",
        edge: "#a78bfa",
        sync: "#34d399",
        label: "#9aa0a6",
        labelBg: "#1e1f20",
      }
    : {
        nodeBg: "#ffffff",
        border: "#94a3b8",
        text: "#1f1f1f",
        collect: "#188038",
        mid: "#7c5ce0",
        app: "#b06000",
        current: "#1a73e8",
        edge: "#7c5ce0",
        sync: "#188038",
        label: "#5f6368",
        labelBg: "#ffffff",
      };
}

function buildCyStyle() {
  const p = getGraphPalette();
  return [
    {
      selector: "node",
      style: {
        shape: "round-rectangle",
        width: 230,
        height: 78,
        "background-color": p.nodeBg,
        "border-width": 2,
        "border-color": p.border,
        label: "data(label)",
        "text-wrap": "wrap",
        "text-max-width": 205,
        "text-valign": "center",
        "text-halign": "center",
        "font-size": 11.5,
        "line-height": 1.4,
        color: p.text,
        "padding": "10px",
        "font-family": "Segoe UI, PingFang SC, Microsoft YaHei, sans-serif",
      },
    },
    { selector: 'node[layer = "采集层"]', style: { "border-color": p.collect } },
    { selector: 'node[layer = "中台"]', style: { "border-color": p.mid } },
    { selector: 'node[layer = "应用层"]', style: { "border-color": p.app } },
    {
      selector: "node.current",
      style: {
        "border-width": 4,
        "border-color": p.current,
        "underlay-color": p.current,
        "underlay-opacity": 0.16,
        "underlay-padding": 12,
      },
    },
    {
      selector: "edge",
      style: {
        "curve-style": "bezier",
        "target-arrow-shape": "triangle",
        "target-arrow-color": p.edge,
        "line-color": p.edge,
        width: 2,
        label: "data(label)",
        "font-size": 10.5,
        color: p.label,
        "text-background-color": p.labelBg,
        "text-background-opacity": 0.95,
        "text-background-padding": "4px",
        "text-rotation": "none",
        "font-family": "Segoe UI, PingFang SC, Microsoft YaHei, sans-serif",
      },
    },
    {
      selector: 'edge[relation_type = "同步"]',
      style: { "line-color": p.sync, "target-arrow-color": p.sync },
    },
  ];
}

function createCyInstance() {
  if (!ensureCytoscapePlugin()) return null;
  if (cyInstance) return cyInstance;
  cyInstance = window.cytoscape({
    container: cyContainer,
    style: buildCyStyle(),
    layout: { name: "preset" },
    wheelSensitivity: 0.25,
    minZoom: 0.2,
    maxZoom: 2.5,
  });
  cyInstance.on("tap", "node", (event) => {
    const tableId = Number(event.target.id());
    if (tableId && tableId !== currentTableId) selectTable(tableId, true);
  });
  return cyInstance;
}

function runLineageLayout() {
  if (!cyInstance) return;
  const hasDagre = Boolean(window.cytoscapeDagre);
  cyInstance
    .layout({
      name: hasDagre ? "dagre" : "cose",
      rankDir: "LR",
      nodeSep: 55,
      rankSep: 130,
      edgeSep: 18,
      fit: true,
      padding: 44,
      animate: false,
      randomize: false,
    })
    .run();
}

function renderLineage(data) {
  currentLineage = data;
  lineageStatsEl.textContent =
    data.node_count + " 个节点 · " + data.edge_count + " 条边 · " + (data.mode === "direct" ? "直连" : "间接 " + data.depth + " 层");
  if (!data.nodes || data.nodes.length <= 1 && data.edges.length === 0) {
    graphEmptyEl.style.display = data.nodes && data.nodes.length ? "none" : "grid";
    graphEmptyEl.textContent = "这张表暂无血缘边";
  } else {
    graphEmptyEl.style.display = "none";
  }

  const cy = createCyInstance();
  if (!cy) {
    graphEmptyEl.style.display = "grid";
    graphEmptyEl.textContent = "图库加载失败，请检查 static/vendor 下的 Cytoscape 文件";
    return;
  }

  const elements = [];
  (data.nodes || []).forEach((node) => {
    const lines = [];
    lines.push(node.layer + (node.domain ? " · " + node.domain : ""));
    if (node.db_name) lines.push(node.db_name + (node.schema_name ? "." + node.schema_name : ""));
    lines.push(node.table_name);
    elements.push({
      data: {
        id: String(node.id),
        label: lines.join("\n"),
        layer: node.layer || "未分层",
        domain: node.domain || "",
        full_name: node.full_name,
        current: node.current ? "true" : "false",
      },
      classes: node.current ? "current" : "",
    });
  });
  (data.edges || []).forEach((edge) => {
    elements.push({
      data: {
        id: "e" + edge.id,
        source: String(edge.source),
        target: String(edge.target),
        label: edge.label || edge.relation_type,
        relation_type: edge.relation_type || "加工",
        task_id: edge.task_id || "",
      },
    });
  });

  cy.elements().remove();
  cy.add(elements);
  cy.elements().forEach((ele) => {
    if (ele.isNode() && ele.data("current") === "true") {
      ele.addClass("current");
    }
  });
  runLineageLayout();
}

async function loadLineage() {
  if (!currentTableId) {
    graphEmptyEl.style.display = "grid";
    graphEmptyEl.textContent = "请选择一张表查看血缘关系";
    return;
  }
  lineageStatsEl.textContent = "加载血缘中…";
  try {
    const params = new URLSearchParams({ mode: currentMode });
    if (currentMode === "indirect") params.set("depth", String(currentDepth));
    const data = await fetchJSON(
      "/api/catalog/tables/" + currentTableId + "/lineage?" + params.toString()
    );
    renderLineage(data);
  } catch (err) {
    lineageStatsEl.textContent = "加载失败：" + err.message;
  }
}

/* ---------- Tab 切换 ---------- */
document.getElementById("tabs").addEventListener("click", (event) => {
  const tab = event.target.closest(".tab");
  if (!tab) return;
  currentTab = tab.dataset.tab;
  document.querySelectorAll(".tab").forEach((node) => {
    node.classList.toggle("active", node.dataset.tab === currentTab);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === "panel-" + currentTab);
  });
  if (currentTab === "lineage") {
    setTimeout(() => {
      loadLineage();
      if (cyInstance) cyInstance.resize();
    }, 20);
  }
});

modeToggle.addEventListener("click", (event) => {
  const btn = event.target.closest(".seg-btn");
  if (!btn) return;
  currentMode = btn.dataset.mode;
  modeToggle.querySelectorAll(".seg-btn").forEach((node) => {
    node.classList.toggle("active", node === btn);
  });
  loadLineage();
});

depthSelect.addEventListener("change", () => {
  currentDepth = Number(depthSelect.value || 3);
  if (currentMode === "indirect") loadLineage();
});

relayoutBtn.addEventListener("click", runLineageLayout);

/* ---------- 搜索与过滤 ---------- */
searchInput.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => loadTables(false), 250);
});

layerFilter.addEventListener("change", () => loadTables(false));
domainFilter.addEventListener("change", () => loadTables(false));

document.getElementById("refresh-btn").addEventListener("click", async () => {
  await loadMeta();
  await loadTables(false);
  if (currentTableId) await selectTable(currentTableId, true);
  if (currentTab === "lineage") loadLineage();
});

/* ---------- 数据库连接弹窗 ---------- */
function showConnResult(ok, text) {
  connResult.className = "import-result " + (ok ? "ok" : "error");
  connResult.textContent = text;
}

function syncConnectionFields() {
  const isSqlite = connType.value === "sqlite";
  connNetworkFields.style.display = isSqlite ? "none" : "";
  connDatabaseLabel.textContent = isSqlite ? "SQLite 文件路径" : "数据库名";
  connDatabase.placeholder = isSqlite ? "C:\path\to\database.db" : "数据库名";
  if (!isSqlite && !connPort.value) {
    connPort.value = DEFAULT_PORTS[connType.value] || "";
  }
}

function collectConnectionForm() {
  return {
    db_type: connType.value,
    host: connHost.value.trim(),
    port: connPort.value ? Number(connPort.value) : null,
    database: connDatabase.value.trim(),
    username: connUsername.value.trim(),
    password: connPassword.value,
    include_views: connIncludeViews.checked,
  };
}

async function loadConnectionInfo() {
  try {
    connectionInfo = await fetchJSON("/api/catalog/connection");
  } catch (_) {
    connectionInfo = null;
  }
}

async function openConnectionModal() {
  showConnResult(true, "");
  await loadConnectionInfo();
  const info = connectionInfo || {};
  connType.value = info.db_type || "mysql";
  connHost.value = info.host || "";
  connPort.value = info.port || DEFAULT_PORTS[connType.value] || "";
  connDatabase.value = info.database || "";
  connUsername.value = info.username || "";
  connPassword.value = "";
  connIncludeViews.checked = info.include_views !== false;
  syncConnectionFields();
  connModal.classList.add("show");
}

connOpenBtn.addEventListener("click", openConnectionModal);
connCloseBtn.addEventListener("click", () => connModal.classList.remove("show"));
connModal.addEventListener("click", (event) => {
  if (event.target === connModal) connModal.classList.remove("show");
});
connType.addEventListener("change", () => {
  connPort.value = DEFAULT_PORTS[connType.value] || "";
  syncConnectionFields();
});

document.getElementById("conn-load-db-btn").addEventListener("click", async () => {
  showConnResult(true, "正在获取数据库列表…");
  try {
    const data = await fetchJSON("/api/catalog/connection/databases", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectConnectionForm()),
    });
    const list = data.databases || [];
    const datalist = document.getElementById("conn-db-list");
    datalist.innerHTML = list
      .map((name) => '<option value="' + escapeHtml(name) + '"></option>')
      .join("");
    showConnResult(
      true,
      list.length
        ? "获取到 " + list.length + " 个数据库，点击「数据库名」输入框可下拉选择：\n" +
          list.slice(0, 30).join("、") +
          (list.length > 30 ? "…" : "")
        : "未获取到数据库列表"
    );
  } catch (err) {
    showConnResult(false, "获取数据库列表失败：" + err.message);
  }
});

connTestBtn.addEventListener("click", async () => {
  showConnResult(true, "正在测试连接…");
  try {
    const data = await fetchJSON("/api/catalog/connection/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectConnectionForm()),
    });
    showConnResult(
      true,
      "连接成功：" + data.db_type + " · " + data.database + " · 表 " + data.table_count + " 张，视图 " + data.view_count + " 个"
    );
  } catch (err) {
    showConnResult(false, "连接失败：" + err.message);
  }
});

connForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  showConnResult(true, "正在连接并同步真实表结构…");
  try {
    const data = await fetchJSON("/api/catalog/connection", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectConnectionForm()),
    });
    let text =
      "同步完成：" + data.db_type + " · " + data.database + "\n表 " + data.tables + " 张，视图 " + data.views + " 个，视图血缘 " + data.edges + " 条";
    if (data.errors && data.errors.length) {
      text += "\n错误 " + data.error_count + " 条：\n" + data.errors.slice(0, 5).join("\n");
    }
    showConnResult(!data.error_count, text);
    await loadConnectionInfo();
    await loadMeta();
    await loadTables(true);
    currentTableId = null;
  } catch (err) {
    showConnResult(false, "同步失败：" + err.message);
  }
});

connClearBtn.addEventListener("click", async () => {
  if (!window.confirm("确定清除已保存的数据库连接配置吗？本地目录数据仍保留。")) return;
  try {
    await fetchJSON("/api/catalog/connection", { method: "DELETE" });
    await loadConnectionInfo();
    await loadMeta();
    showConnResult(true, "已清除连接配置");
  } catch (err) {
    showConnResult(false, "清除失败：" + err.message);
  }
});

/* ---------- 初始化 ---------- */
async function init() {
  try {
    await loadConnectionInfo();
    await loadMeta();
    await loadTables(true);
  } catch (err) {
    tableListEl.innerHTML = '<div class="empty-hint">加载失败：' + escapeHtml(err.message) + "</div>";
  }
}

init();