/* 兩個頁面共用的小工具 */
const ROLES = {
  werewolf: { zh: "狼人", short: "狼", color: "var(--role-werewolf)", team: "wolves" },
  seer: { zh: "預言家", short: "預", color: "var(--role-seer)", team: "village" },
  witch: { zh: "女巫", short: "巫", color: "var(--role-witch)", team: "village" },
  hunter: { zh: "獵人", short: "獵", color: "var(--role-hunter)", team: "village" },
  villager: { zh: "平民", short: "民", color: "var(--role-villager)", team: "village" },
};
const UNKNOWN_ROLE = { zh: "？", short: "?", color: "var(--role-unknown)" };

/** 建立 DOM 元素。文字一律用 textContent，避免模型輸出的內容被當成 HTML。 */
function el(tag, attrs = {}, ...children) {
  const node = tag.startsWith("svg:")
    ? document.createElementNS("http://www.w3.org/2000/svg", tag.slice(4))
    : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.setAttribute("class", v);
    else if (k === "style" && typeof v === "object") {
      for (const [prop, val] of Object.entries(v)) {
        if (prop.startsWith("--")) node.style.setProperty(prop, val);
        else node.style[prop] = val;
      }
    }
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

async function loadIndex() {
  try {
    const r = await fetch("data/index.json", { cache: "no-store" });
    if (!r.ok) return [];
    return await r.json();
  } catch {
    return [];
  }
}

/* 線條圖示（24×24，stroke 使用 currentColor） */
const ICONS = {
  werewolf: '<path d="M5 19 13 4M9 20 17 5M13 21l7-14"/>',
  seer: '<path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  witch: '<path d="M9 3h6M10 3v5l-4.5 9a3 3 0 0 0 2.7 4h7.6a3 3 0 0 0 2.7-4L14 8V3M7.5 14h9"/>',
  hunter: '<circle cx="12" cy="12" r="7"/><path d="M12 2v5M12 17v5M2 12h5M17 12h5"/><circle cx="12" cy="12" r="1" fill="currentColor"/>',
  villager: '<circle cx="12" cy="8" r="3.5"/><path d="M5 20c0-4 3.1-6.5 7-6.5s7 2.5 7 6.5"/>',
  unknown: '<path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14"/><circle cx="12" cy="17.5" r=".7" fill="currentColor"/>',
  first: '<path d="M6 5v14M18 6l-8 6 8 6z"/>',
  prev: '<path d="M15 6l-6 6 6 6"/>',
  play: '<path d="M8 5v14l11-7z" fill="currentColor"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  next: '<path d="M9 6l6 6-6 6"/>',
  last: '<path d="M18 5v14M6 6l8 6-8 6z"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  thought: '<path d="M4 12a8 7 0 1 1 4 6l-4 2 1-4a7 7 0 0 1-1-4z"/>',
  vote: '<path d="M4 12l5 5L20 6"/>',
  knife: '<path d="M14 4l6 6-9 9-4-1-1-4z"/><path d="M4 20l3-3"/>',
  warn: '<path d="M12 3 2 20h20z"/><path d="M12 10v4"/><circle cx="12" cy="17" r=".7" fill="currentColor"/>',
};

/** HTML 用的圖示 */
function icon(name, size = 16, cls = "icon") {
  const span = document.createElement("span");
  span.className = cls;
  span.innerHTML = `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;
  return span;
}

/** SVG 內用的圖示（置中於 x, y） */
function svgIcon(name, x, y, size, color) {
  const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
  const k = size / 24;
  g.setAttribute("transform", `translate(${x - size / 2},${y - size / 2}) scale(${k})`);
  g.setAttribute("fill", "none");
  g.setAttribute("stroke", color);
  g.setAttribute("stroke-width", 1.8);
  g.setAttribute("stroke-linecap", "round");
  g.setAttribute("stroke-linejoin", "round");
  g.innerHTML = ICONS[name] || "";
  return g;
}

function pidNum(pid) { return parseInt(String(pid).slice(1), 10); }
