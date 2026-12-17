// Small, inert Markdown subset. Only application-owned tags are created.
function renderMessage(element, text) {
  const source = String(text ?? "");
  // A very large pasted log should cost a single text node.
  if (source.length > 96000) {
    element.textContent = source;
    return;
  }
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  if (lines.length > 1600 || (source.match(/[`*_|]/g) || []).length > 4800) {
    element.textContent = source;
    return;
  }

  function tag(name, className) {
    const node = document.createElement(name);
    if (className) node.className = className;
    return node;
  }

  function inline(container, value) {
    // Underscores inside identifiers stay literal.
    const tokens = /`[^`\n]+`|\*\*[^*\n]+\*\*|(?<!\w)__[^_\n]+__(?!\w)|\*(?!\s)[^*\n]+(?<!\s)\*|(?<!\w)_(?!\s)[^_\n]+(?<!\s)_(?!\w)/g;
    let offset = 0;
    for (const match of value.matchAll(tokens)) {
      const token = match[0];
      const width = token[1] === token[0] ? 2 : 1;
      const node = tag(token[0] === "`" ? "code" : width === 2 ? "strong" : "em");
      node.textContent = token.slice(width, -width);
      container.append(value.slice(offset, match.index), node);
      offset = match.index + token.length;
    }
    container.append(value.slice(offset));
  }

  function codeBlock(language, value) {
    const block = tag("div", "message-code");
    const bar = tag("div", "code-bar");
    const label = tag("span");
    label.textContent = language || "Code";
    const copy = tag("button", "quiet");
    copy.type = "button";
    copy.textContent = "Copy code";
    const pre = tag("pre");
    const code = tag("code");
    code.textContent = value;
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(value);
        copy.textContent = "Copied";
      } catch {
        // Some browser policies disallow clipboard writes even on loopback.
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        copy.textContent = "Press Ctrl+C";
      }
      setTimeout(() => { copy.textContent = "Copy code"; }, 2000);
    });
    bar.append(label, copy);
    pre.append(code);
    block.append(bar, pre);
    return block;
  }

  function cells(line) {
    if (!line?.includes("|")) return [];
    return line.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/)
      .map(cell => cell.trim().replaceAll("\\|", "|"));
  }

  function tableRow(section, values, type) {
    const row = tag("tr");
    for (const value of values) {
      const cell = tag(type);
      if (type === "th") cell.scope = "col";
      inline(cell, value);
      row.append(cell);
    }
    section.append(row);
  }

  const fragment = document.createDocumentFragment();
  let paragraph = [];
  function flush() {
    if (!paragraph.length) return;
    const p = tag("p");
    inline(p, paragraph.join("\n"));
    fragment.append(p);
    paragraph = [];
  }
  const item = /^ {0,3}(?:[-*+]|(\d{1,6})[.)])\s+(.+)$/;
  let i = 0;
  while (i < lines.length) {
    const line = lines[i++];
    if (!line.trim()) {
      flush();
      continue;
    }
    const fence = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if (fence) {
      flush();
      const first = i;
      while (i < lines.length) {
        const closing = lines[i].match(/^ {0,3}(`{3,}|~{3,})\s*$/);
        if (closing?.[1].startsWith(fence[1])) break;
        i++;
      }
      fragment.append(codeBlock(fence[2].trim(), lines.slice(first, i).join("\n")));
      i++;
      continue;
    }
    const title = line.match(/^ {0,3}(#{1,6})\s+(.+)$/);
    if (title) {
      flush();
      const heading = tag("h" + Math.max(2, title[1].length));
      inline(heading, title[2]);
      fragment.append(heading);
      continue;
    }
    const first = line.match(item);
    if (first) {
      flush();
      const ordered = Boolean(first[1]);
      const list = tag(ordered ? "ol" : "ul");
      if (ordered) list.start = Number(first[1]);
      let entry = first;
      do {
        const li = tag("li");
        inline(li, entry[2]);
        list.append(li);
        entry = lines[i]?.match(item);
        if (!entry || Boolean(entry[1]) !== ordered) break;
        i++;
      } while (entry);
      fragment.append(list);
      continue;
    }
    const columns = cells(line);
    if (columns.length >= 2) {
      const divider = cells(lines[i]);
      if (columns.length === divider.length && divider.every(s => /^:?-{3,}:?$/.test(s))) {
        flush();
        i++;
        const wrap = tag("div", "message-table");
        const table = tag("table");
        tableRow(table.createTHead(), columns, "th");
        const body = table.createTBody();
        while (i < lines.length) {
          const row = cells(lines[i]);
          if (row.length !== columns.length) break;
          tableRow(body, row, "td");
          i++;
        }
        wrap.append(table);
        fragment.append(wrap);
        continue;
      }
    }
    paragraph.push(line);
  }
  if (!fragment.childNodes.length) {
    element.replaceChildren();
    inline(element, source);
  } else {
    flush();
    element.replaceChildren(fragment);
  }
}
