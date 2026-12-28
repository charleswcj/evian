/* 轻量安全 Markdown 渲染：先转义全部 HTML，再转换有限语法，避免 XSS。 */
(function (global) {
  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function renderInline(text) {
    return text
      .replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>")
      .replace(
        /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
        '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
      );
  }

  function isSpecialLine(line) {
    return (
      /^```/.test(line) ||
      /^#{1,6}\s+/.test(line) ||
      /^\s*[-*+]\s+/.test(line) ||
      /^\s*\d+[.)]\s+/.test(line) ||
      /^&gt;\s?/.test(line) ||
      /^\s*\|.*\|\s*$/.test(line)
    );
  }

  function splitRow(line) {
    let trimmed = line.trim();
    if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
    if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
    return trimmed.split("|").map((cell) => cell.trim());
  }

  function renderMarkdown(markdown) {
    const escaped = escapeHtml(markdown || "");
    const lines = escaped.split("\n");
    const html = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];

      // 代码块
      if (/^```/.test(line)) {
        i += 1;
        const codeLines = [];
        while (i < lines.length && !/^```/.test(lines[i])) {
          codeLines.push(lines[i]);
          i += 1;
        }
        if (i < lines.length) i += 1;
        html.push("<pre><code>" + codeLines.join("\n") + "</code></pre>");
        continue;
      }

      // 标题
      const heading = line.match(/^(#{1,6})\s+(.+)$/);
      if (heading) {
        const level = Math.min(heading[1].length + 2, 6);
        html.push("<h" + level + ">" + renderInline(heading[2]) + "</h" + level + ">");
        i += 1;
        continue;
      }

      // 无序列表
      if (/^\s*[-*+]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
          items.push(lines[i].replace(/^\s*[-*+]\s+/, ""));
          i += 1;
        }
        html.push("<ul>" + items.map((item) => "<li>" + renderInline(item) + "</li>").join("") + "</ul>");
        continue;
      }

      // 有序列表
      if (/^\s*\d+[.)]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
          items.push(lines[i].replace(/^\s*\d+[.)]\s+/, ""));
          i += 1;
        }
        html.push("<ol>" + items.map((item) => "<li>" + renderInline(item) + "</li>").join("") + "</ol>");
        continue;
      }

      // 引用
      if (/^&gt;\s?/.test(line)) {
        const quoteLines = [];
        while (i < lines.length && /^&gt;\s?/.test(lines[i])) {
          quoteLines.push(lines[i].replace(/^&gt;\s?/, ""));
          i += 1;
        }
        html.push("<blockquote>" + quoteLines.map(renderInline).join("<br/>") + "</blockquote>");
        continue;
      }

      // 表格
      if (
        line.includes("|") &&
        i + 1 < lines.length &&
        /^\s*\|?[\s:|-]+\|?\s*$/.test(lines[i + 1]) &&
        lines[i + 1].includes("-")
      ) {
        const headers = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].includes("|") && lines[i].trim() !== "") {
          rows.push(splitRow(lines[i]));
          i += 1;
        }
        let table = "<table><thead><tr>";
        headers.forEach((cell) => {
          table += "<th>" + renderInline(cell) + "</th>";
        });
        table += "</tr></thead><tbody>";
        rows.forEach((row) => {
          table += "<tr>";
          headers.forEach((_, index) => {
            table += "<td>" + renderInline(row[index] || "") + "</td>";
          });
          table += "</tr>";
        });
        table += "</tbody></table>";
        html.push(table);
        continue;
      }

      if (line.trim() === "") {
        i += 1;
        continue;
      }

      // 普通段落
      const paragraph = [line];
      i += 1;
      while (i < lines.length && lines[i].trim() !== "" && !isSpecialLine(lines[i])) {
        paragraph.push(lines[i]);
        i += 1;
      }
      html.push("<p>" + paragraph.map(renderInline).join("<br/>") + "</p>");
    }

    return html.join("");
  }

  global.renderMarkdown = renderMarkdown;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { renderMarkdown };
  }
})(typeof window !== "undefined" ? window : globalThis);
