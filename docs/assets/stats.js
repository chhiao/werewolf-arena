/* 實驗統計頁：讀 data/index.json，依 label 分組畫圖。 */
const $ = (id) => document.getElementById(id);
let INDEX = [];

const fmtPct = (x) => `${Math.round(x * 100)}%`;
const fmt1 = (x) => (Number.isFinite(x) ? x.toFixed(1) : "—");

function filtered() {
  const p = $("fPlayers").value, a = $("fAgents").value;
  return INDEX.filter((g) => !g.aborted && (p === "all" || String(g.n_players) === p) && (a === "all" || g.agents === a));
}

function groupStats(games) {
  const groups = new Map();
  for (const g of games) {
    if (!groups.has(g.label)) groups.set(g.label, { label: g.label, model: g.model, skills: g.skills, agents: g.agents, games: [] });
    groups.get(g.label).games.push(g);
  }
  return [...groups.values()].map((s) => {
    const n = s.games.length;
    const sum = (f) => s.games.reduce((t, g) => t + (f(g) || 0), 0);
    return {
      ...s, n,
      village: s.games.filter((g) => g.winner === "好人").length,
      wolves: s.games.filter((g) => g.winner === "狼人").length,
      draw: s.games.filter((g) => !g.winner).length,
      days: sum((g) => g.days) / n,
      invalid: sum((g) => g.invalid) / n,
      fallbacks: sum((g) => g.fallbacks) / n,
      calls: sum((g) => g.usage.calls),
      tokens: sum((g) => g.usage.tokens) / n,
      seconds: sum((g) => g.seconds) / n,
    };
  });
}

// ------------------------------------------------------------ tooltip
function showTip(evt, title, rows) {
  const tip = $("tip");
  tip.replaceChildren(el("div", { class: "t-title" }, title),
    ...rows.map(([color, k, v]) => el("div", { class: "t-row" },
      color ? el("span", { class: "sw", style: { background: color } }) : null, k, el("b", {}, v))));
  tip.style.display = "block";
  const x = Math.min(evt.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
  const y = Math.min(evt.clientY + 14, window.innerHeight - tip.offsetHeight - 8);
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
}
const hideTip = () => { $("tip").style.display = "none"; };

/** 橫條：左邊（基線）方角，右邊（資料端）4px 圓角。 */
function barPath(x, y, w, h, roundRight) {
  const r = roundRight ? Math.min(4, w / 2, h / 2) : 0;
  return `M${x},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h - r} Q${x + w},${y + h} ${x + w - r},${y + h} H${x} Z`;
}

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= v);
}

// ------------------------------------------------------------ 勝率（100% 堆疊橫條）
function drawWin(stats) {
  const box = $("chartWin");
  if (!stats.length) return box.replaceChildren(el("p", { class: "sub" }, "沒有符合篩選條件的對局。"));
  const W = box.clientWidth, L = 210, R = 16, rowH = 46, bar = 22, top = 8;
  const H = top + stats.length * rowH + 24;
  const plotW = W - L - R;
  const svg = el("svg:svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "各組勝率" });

  for (const t of [0, 0.25, 0.5, 0.75, 1]) {
    const x = L + plotW * t;
    svg.append(el("svg:line", { class: t === 0 ? "baseline" : "gridline", x1: x, x2: x, y1: top - 4, y2: H - 20 }));
    svg.append(el("svg:text", { class: "tick", x, y: H - 4, "text-anchor": "middle" }, fmtPct(t)));
  }

  stats.forEach((s, i) => {
    const y = top + i * rowH + (rowH - bar) / 2;
    svg.append(el("svg:text", { class: "row-label", x: 0, y: y + 9 }, s.label.length > 24 ? s.label.slice(0, 23) + "…" : s.label));
    svg.append(el("svg:text", { class: "row-sub", x: 0, y: y + 25 }, `${s.n} 局 · ${s.skills} · ${String(s.model).split("/").pop().replace(/-Instruct.*$/, "")}`));
    const segs = [["好人勝", s.village, "var(--series-village)"], ["狼人勝", s.wolves, "var(--series-wolves)"], ["平手", s.draw, "var(--series-neutral)"]]
      .filter(([, v]) => v > 0);
    let x = L;
    segs.forEach(([name, v, color], j) => {
      const last = j === segs.length - 1;
      const w = Math.max(0, plotW * (v / s.n) - (last ? 0 : 2)); // 2px 間隔
      const rows = [["var(--series-village)", "好人勝", `${s.village} 局（${fmtPct(s.village / s.n)}）`],
        ["var(--series-wolves)", "狼人勝", `${s.wolves} 局（${fmtPct(s.wolves / s.n)}）`]];
      if (s.draw) rows.push(["var(--series-neutral)", "平手", `${s.draw} 局`]);
      const p = el("svg:path", {
        class: "mark", d: barPath(x, y, w, bar, last), fill: color,
        onmousemove: (e) => showTip(e, s.label, rows), onmouseleave: hideTip,
      });
      svg.append(p);
      if (w >= 44) svg.append(el("svg:text", { class: "in-label", x: x + w / 2, y: y + bar / 2 + 4, "text-anchor": "middle" }, fmtPct(v / s.n)));
      x += w + (last ? 0 : 2);
    });
  });
  box.replaceChildren(svg);
}

// ------------------------------------------------------------ 單一系列橫條
function drawBars(boxId, stats, key, unit, fmt = fmt1) {
  const box = $(boxId);
  if (!stats.length) return box.replaceChildren();
  const W = box.clientWidth, L = 150, R = 48, rowH = 38, bar = 20, top = 6;
  const H = top + stats.length * rowH + 22;
  const plotW = W - L - R;
  const max = niceMax(Math.max(...stats.map((s) => s[key])));
  const svg = el("svg:svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img" });
  for (const t of [0, 0.5, 1]) {
    const x = L + plotW * t;
    svg.append(el("svg:line", { class: t === 0 ? "baseline" : "gridline", x1: x, x2: x, y1: top - 2, y2: H - 18 }));
    svg.append(el("svg:text", { class: "tick", x, y: H - 3, "text-anchor": "middle" }, fmt(max * t).replace(/\.0$/, "")));
  }
  stats.forEach((s, i) => {
    const y = top + i * rowH + (rowH - bar) / 2;
    const w = plotW * (s[key] / max);
    svg.append(el("svg:text", { class: "row-label", x: 0, y: y + bar / 2 + 4 }, s.label.length > 16 ? s.label.slice(0, 15) + "…" : s.label));
    svg.append(el("svg:path", {
      class: "mark", d: barPath(L, y, Math.max(w, 1), bar, true), fill: "var(--series-village)",
      onmousemove: (e) => showTip(e, s.label, [[null, unit, fmt(s[key])], [null, "局數", s.n]]), onmouseleave: hideTip,
    }));
    svg.append(el("svg:text", { class: "end-label", x: L + w + 6, y: y + bar / 2 + 4 }, fmt(s[key])));
  });
  box.replaceChildren(svg);
}

// ------------------------------------------------------------ 數字卡 + 表格
function drawTiles(games, stats) {
  const llm = games.filter((g) => g.agents === "llm");
  const calls = llm.reduce((t, g) => t + (g.usage.calls || 0), 0);
  const invalid = llm.reduce((t, g) => t + (g.invalid || 0), 0);
  const tiles = [
    ["對局數", games.length, `${stats.length} 組實驗`],
    ["LLM 對局", llm.length, llm.length ? [...new Set(llm.map((g) => String(g.model).split("/").pop()))].join("、") : "還沒有 LLM 對局"],
    ["API 呼叫次數", calls.toLocaleString(), llm.length ? `平均每局 ${Math.round(calls / llm.length)} 次` : "—"],
    ["無效輸出率", calls ? `${((invalid / calls) * 100).toFixed(1)}%` : "—", calls ? `${invalid} / ${calls} 次被退回重試` : "只計算 LLM 對局"],
  ];
  $("tiles").replaceChildren(...tiles.map(([k, v, sub]) =>
    el("div", { class: "tile" }, el("div", { class: "label" }, k), el("div", { class: "value" }, v), el("div", { class: "sub" }, sub))));
}

function drawTables(games, stats) {
  const head = (cols) => el("tr", {}, ...cols.map(([t, num]) => el("th", { class: num ? "num" : "" }, t)));
  const row = (cells) => el("tr", {}, ...cells.map(([v, num]) => el("td", { class: num ? "num" : "" }, v)));
  $("table").replaceChildren(el("table", { class: "data" },
    el("thead", {}, head([["組別"], ["模型"], ["Skills"], ["局數", 1], ["好人勝率", 1], ["平均天數", 1], ["無效輸出/局", 1], ["系統代打/局", 1], ["Tokens/局", 1], ["耗時/局", 1]])),
    el("tbody", {}, ...stats.map((s) => row([[s.label], [s.model], [s.skills], [s.n, 1], [fmtPct(s.village / s.n), 1], [fmt1(s.days), 1],
      [fmt1(s.invalid), 1], [fmt1(s.fallbacks), 1], [s.tokens ? Math.round(s.tokens).toLocaleString() : "—", 1],
      [s.seconds >= 1 ? `${Math.round(s.seconds)} 秒` : "—", 1]])))));
  $("gamesTable").replaceChildren(el("table", { class: "data" },
    el("thead", {}, head([["組別"], ["Seed", 1], ["人數", 1], ["勝方"], ["天數", 1], ["無效輸出", 1], [""]])),
    el("tbody", {}, ...games.map((g) => row([[g.label], [g.seed, 1], [g.n_players, 1], [g.winner || "平手"], [g.days, 1], [g.invalid, 1],
      [el("a", { href: `index.html?game=${encodeURIComponent(g.file)}` }, "回放 →")]])))));
}

function render() {
  const games = filtered();
  const stats = groupStats(games).sort((a, b) => (a.agents === "mock") - (b.agents === "mock") || a.label.localeCompare(b.label));
  drawTiles(games, stats);
  drawWin(stats);
  drawBars("chartDays", stats, "days", "平均天數");
  drawBars("chartInvalid", stats, "invalid", "無效輸出/局");
  drawTables(games, stats);
}

(async () => {
  INDEX = await loadIndex();
  if (!INDEX.length) {
    document.querySelector(".page").append(el("p", { class: "empty" }, "還沒有資料：請先執行 python export_web.py"));
  }
  $("fPlayers").onchange = render;
  $("fAgents").onchange = render;
  let t;
  window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(render, 150); });
  render();
})();
