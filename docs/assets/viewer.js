/* 對局回放器：讀一局 game_*.json，一步一步重播。可以切換上帝視角或任一位玩家的視角。 */
const NIGHT_PHASES = new Set(["night", "wolf_chat", "wolf_kill", "seer_check", "witch"]);
const PHASE_ZH = {
  night: "夜晚", wolf_chat: "狼人討論", wolf_kill: "狼人行動", seer_check: "預言家查驗", witch: "女巫用藥",
  dawn: "天亮", speak: "白天發言", vote: "投票", last_words: "遺言", hunter_shoot: "獵人開槍", end: "遊戲結束",
};

const $ = (id) => document.getElementById(id);
const S = { game: null, file: null, pids: [], steps: [], cur: 0, view: "god", timer: null, items: [] };

// ------------------------------------------------------------ 資料
function visible(ev, view) {
  return view === "god" || ev.visible_to === "all" || (Array.isArray(ev.visible_to) && ev.visible_to.includes(view));
}

function wolvesOf(game) {
  return Object.keys(game.roles).filter((p) => game.roles[p] === "werewolf");
}

/** 這個視角在遊戲中「本來就知道」的身分（不含結束時公開）。 */
function baseKnowledge(game, view) {
  if (view === "god") return { ...game.roles };
  const known = { [view]: game.roles[view] };
  if (game.roles[view] === "werewolf") for (const w of wolvesOf(game)) known[w] = "werewolf";
  return known;
}

/** 重播到第 idx 筆事件為止的場面狀態。 */
function stateAt(idx) {
  const { game, view } = S;
  const dead = new Set();
  const known = baseKnowledge(game, view);
  const checks = {};
  let ended = false;
  for (let i = 0; i <= idx; i++) {
    const ev = game.events[i];
    const tx = ev.text || "";
    if (ev.type === "announce") {
      const night = tx.match(/昨晚死亡的是：(.+?)。/);
      if (night) night[1].split("、").forEach((p) => dead.add(p.trim()));
      const exiled = tx.match(/(P\d+) 被放逐/);
      if (exiled) dead.add(exiled[1]);
      if (ev.phase === "end") ended = true;
    }
    if (ev.type === "shoot" && ev.target) dead.add(ev.target);
    if (ev.type === "check_result" && visible(ev, view) && view !== "god") checks[ev.target] = ev.text;
  }
  if (ended) Object.assign(known, game.roles);

  const ev = game.events[idx];
  const arrows = [];
  if (ev && (ev.phase === "vote" || ev.phase === "wolf_kill")) {
    const kind = ev.phase === "vote" ? "vote" : "kill";
    const type = kind === "vote" ? "vote" : "kill_vote";
    for (let i = idx; i >= 0; i--) {
      const e = game.events[i];
      if (e.day !== ev.day || e.phase !== ev.phase) break;
      if (e.type === type && e.target && visible(e, view)) arrows.push({ from: e.actor, to: e.target, kind });
    }
  }
  return { dead, known, checks, ended, ev, arrows };
}

// ------------------------------------------------------------ 座位圖
const CX = 320, CY = 300;
const PHASE_EN = {
  night: "Nightfall", wolf_chat: "Wolves Whisper", wolf_kill: "The Hunt", seer_check: "The Seer", witch: "The Witch",
  dawn: "Daybreak", speak: "Discussion", vote: "The Vote", last_words: "Last Words", hunter_shoot: "The Hunter", end: "Curtain",
};

function seatPos(i, n) {
  const r = n > 6 ? 232 : 214;
  const a = -Math.PI / 2 + (2 * Math.PI * i) / n;
  return { x: CX + r * Math.cos(a), y: CY + r * Math.sin(a) };
}

function svgDefs() {
  const defs = el("svg:defs");
  defs.append(
    el("svg:radialGradient", { id: "tokenFill", cx: "50%", cy: "35%", r: "70%" },
      el("svg:stop", { offset: "0%", "stop-color": "#2b2d3a" }), el("svg:stop", { offset: "100%", "stop-color": "#101119" })),
    el("svg:radialGradient", { id: "tableFill", cx: "50%", cy: "50%", r: "50%" },
      el("svg:stop", { offset: "0%", "stop-color": "rgba(255,255,255,0.055)" }),
      el("svg:stop", { offset: "70%", "stop-color": "rgba(255,255,255,0.02)" }),
      el("svg:stop", { offset: "100%", "stop-color": "rgba(255,255,255,0)" })),
    el("svg:filter", { id: "blur", x: "-50%", y: "-50%", width: "200%", height: "200%" }, el("svg:feGaussianBlur", { stdDeviation: 9 })),
    el("svg:filter", { id: "gray" }, el("svg:feColorMatrix", { type: "saturate", values: 0 })),
  );
  for (const [id, color] of [["vote", "var(--gold)"], ["kill", "var(--role-werewolf)"]]) {
    defs.append(el("svg:marker", { id: `head-${id}`, viewBox: "0 0 10 10", refX: 7, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto-start-reverse" },
      el("svg:path", { d: "M0,1 L9,5 L0,9 z", style: { fill: color } })));
  }
  return defs;
}

function renderTable(st) {
  const svg = $("table");
  svg.replaceChildren(svgDefs());
  const n = S.pids.length;
  const R = n > 6 ? 33 : 38;
  const pos = Object.fromEntries(S.pids.map((p, i) => [p, seatPos(i, n)]));
  const tableR = n > 6 ? 168 : 152;

  // 桌面：柔光圓盤 + 金色細線
  svg.append(
    el("svg:circle", { cx: CX, cy: CY, r: tableR + 40, fill: "url(#tableFill)" }),
    el("svg:circle", { cx: CX, cy: CY, r: tableR, fill: "none", style: { stroke: "var(--gold-line)" }, "stroke-width": 1 }),
    el("svg:circle", { cx: CX, cy: CY, r: tableR - 10, fill: "none", style: { stroke: "rgba(216,183,106,0.12)" }, "stroke-width": 1, "stroke-dasharray": "2 6" }),
  );

  // 投票 / 擊殺箭頭
  for (const a of st.arrows) {
    const p = pos[a.from], q = pos[a.to];
    if (!p || !q) continue;
    const dx = q.x - p.x, dy = q.y - p.y, len = Math.hypot(dx, dy);
    const ux = dx / len, uy = dy / len;
    const sx = p.x + ux * (R + 6), sy = p.y + uy * (R + 6);
    const ex = q.x - ux * (R + 10), ey = q.y - uy * (R + 10);
    const mx = (sx + ex) / 2 - uy * 28, my = (sy + ey) / 2 + ux * 28;
    svg.append(el("svg:path", { class: `arrow ${a.kind}`, d: `M${sx},${sy} Q${mx},${my} ${ex},${ey}`, "marker-end": `url(#head-${a.kind})` }));
  }

  const ev = st.ev || {};
  S.pids.forEach((pid) => {
    const { x, y } = pos[pid];
    const role = st.known[pid];
    const info = ROLES[role] || UNKNOWN_ROLE;
    const isDead = st.dead.has(pid);
    const cls = ["seat", isDead && "dead", ev.actor === pid && "actor", ev.target === pid && "target", S.view === pid && "me"]
      .filter(Boolean).join(" ");
    const g = el("svg:g", { class: cls, onclick: () => setView(S.view === pid ? "god" : pid) });
    g.append(el("svg:title", {}, `${pid}${role ? "（" + info.zh + "）" : ""}${isDead ? " · 已出局" : ""}｜點一下切換成他的視角`));
    g.append(el("svg:circle", { class: "glow", cx: x, cy: y, r: R + 6, filter: "url(#blur)", style: { fill: info.color } }));
    g.append(el("svg:circle", { class: "target-ring", cx: x, cy: y, r: R + 9 }));
    if (S.view === pid) g.append(el("svg:circle", { class: "me-ring", cx: x, cy: y, r: R + 5 }));
    const face = el("svg:g", { class: "token-face" });
    face.append(el("svg:circle", { cx: x, cy: y, r: R, fill: "url(#tokenFill)", style: { stroke: info.color }, "stroke-width": 1.8 }));
    face.append(svgIcon(role || "unknown", x, y - R * 0.22, R * 0.62, info.color));
    face.append(el("svg:text", { class: "pid", x, y: y + R * 0.58 }, pid));
    g.append(face);
    let label = role ? info.zh : "身分未知";
    if (!role && st.checks[pid]) label = `查驗為${st.checks[pid]}`;
    g.append(el("svg:text", { class: "role-label", x, y: y + R + 19 }, label));
    if (isDead) g.append(el("svg:text", { class: "status", x, y: y + R + 35 }, "出局"));
    if (S.view === pid) g.append(el("svg:text", { class: "me-tag", x, y: y - R - 14 }, "YOU"));
    svg.append(g);
  });

  renderCenter(st, ev);

  // 勝負
  const banner = $("winner");
  if (st.ended) {
    const w = S.game.winner;
    const color = w === "好人" ? "var(--series-village)" : w === "狼人" ? "var(--role-werewolf)" : "var(--series-neutral)";
    banner.replaceChildren(el("span", { class: "dot", style: { background: color } }),
      S.game.aborted ? "對局中止" : w ? `${w}陣營獲勝` : "平手・超過天數上限");
    banner.classList.add("show");
  } else banner.classList.remove("show");
}

/** 桌面中央：日夜、階段名稱、目前這一步（發言會直接顯示內容）。 */
function renderCenter(st, ev) {
  const svg = $("table"), wrap = $("tableWrap");
  const box = svg.getBoundingClientRect();
  const scale = Math.min(box.width / 640, box.height / 600) || 1;
  wrap.style.setProperty("--s", scale.toFixed(3));

  const night = NIGHT_PHASES.has(ev.phase);
  const ended = ev.phase === "end";
  document.body.classList.toggle("day", !night && !ended && ev.phase !== undefined);
  $("celestial").className = `celestial${ended ? " end" : night ? "" : " sun"}`;
  const num = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十"][ev.day] || ev.day;
  $("phaseTitle").textContent = ended ? "終局" : `第${num}${night ? "夜" : "天"}`;
  $("phaseSub").textContent = PHASE_EN[ev.phase] || "";

  const quote = $("quote");
  if (["speak", "last_words", "wolf_chat"].includes(ev.type)) {
    const info = ROLES[st.known[ev.actor]] || UNKNOWN_ROLE;
    const kind = ev.type === "last_words" ? "遺言" : ev.type === "wolf_chat" ? "狼隊密語" : "發言";
    quote.replaceChildren(
      el("span", { class: "speaker", style: { "--q": info.color } }, el("b", {}, ev.actor), `　${kind}`),
      el("span", { class: "words" }, ev.text || ""));
  } else if (ev.type === "announce") {
    quote.replaceChildren(el("span", { class: "plain" }, (ev.text || "").replace(/身分公開：.*/, "")));
  } else {
    const line = shortLine(ev);
    quote.replaceChildren(line ? el("span", { class: "plain" }, line) : "");
  }
}

function shortLine(ev) {
  if (!ev || !ev.type) return "";
  switch (ev.type) {
    case "vote": return ev.target ? `${ev.actor} 投票給 ${ev.target}` : `${ev.actor} 棄票`;
    case "kill_vote": return `${ev.actor} 想擊殺 ${ev.target}`;
    case "kill_decided": return `狼隊決定擊殺 ${ev.target}`;
    case "check_result": return `${ev.actor} 查驗 ${ev.target}，結果是${ev.text}`;
    case "shoot": return `獵人 ${ev.actor} 帶走了 ${ev.target}`;
    case "invalid": return `${ev.actor} 的輸出無效，退回重試`;
    case "system": return `系統代替 ${ev.actor} 行動`;
    case "private": return (ev.text || "").replace("[私密] ", "");
    default: return "";
  }
}

// ------------------------------------------------------------ 紀錄區
function avatar(pid, known) {
  const info = ROLES[known[pid]] || UNKNOWN_ROLE;
  return el("div", { class: "avatar", style: { "--c": info.color } }, pid);
}

function thoughtOf(ev) {
  if (!ev.reason) return null;
  if (S.view !== "god" && S.view !== ev.actor) return null;
  return el("div", { class: "thought" }, icon("thought", 13), el("span", {}, ev.reason));
}

function tag(kind, text) {
  return el("span", { class: `tag ${kind}` }, icon("lock", 10), text);
}

function compact(iconName, parts, extra, secret) {
  return el("div", { class: `ev compact${secret ? " secret" : ""}` },
    el("div", { class: "line" }, icon(iconName, 14), ...parts), extra);
}

function renderEvent(ev, known) {
  const roleName = (pid) => (known[pid] ? ROLES[known[pid]].zh : "");
  const tx = ev.text || "";
  switch (ev.type) {
    case "announce":
      return el("div", { class: "ev announce" }, el("span", { class: "judge" }, "法官"), tx, thoughtOf(ev));
    case "speak":
    case "last_words":
    case "wolf_chat": {
      const secret = ev.type === "wolf_chat";
      return el("div", { class: `ev${secret ? " secret" : ""}` },
        el("div", { class: "row" }, avatar(ev.actor, known),
          el("div", { style: { flex: 1, minWidth: 0 } },
            el("div", { class: "who" }, el("b", {}, ev.actor), roleName(ev.actor),
              ev.type === "last_words" ? el("span", { class: "tag" }, "遺言") : null,
              secret ? tag("wolf", "狼隊頻道") : null),
            el("div", { class: "text" }, tx),
            thoughtOf(ev))));
    }
    case "vote":
      return compact("vote", [el("b", {}, ev.actor), ev.target ? "投票給" : "棄票", ev.target ? el("b", {}, ev.target) : null], thoughtOf(ev));
    case "kill_vote":
      return compact("knife", [el("b", {}, ev.actor), "想擊殺", el("b", {}, ev.target), tag("wolf", "狼隊")], thoughtOf(ev), true);
    case "kill_decided":
      return compact("knife", ["狼隊今晚決定擊殺", el("b", {}, ev.target), tag("wolf", "狼隊")], null, true);
    case "check_result":
      return compact("seer", [el("b", {}, ev.actor), "查驗", el("b", {}, ev.target), "→", el("b", {}, tx), tag("private", "只有預言家知道")], thoughtOf(ev));
    case "private":
      return compact("witch", [el("b", {}, ev.actor), tx.replace("[私密] ", ""), tag("private", "只有女巫知道")], thoughtOf(ev));
    case "shoot":
      return el("div", { class: "ev announce" }, el("span", { class: "judge" }, "法官"), `獵人 ${ev.actor} 開槍帶走了 ${ev.target}`, thoughtOf(ev));
    case "invalid":
      return el("div", { class: "ev warn" }, el("div", { class: "line" }, icon("warn", 14), ` ${tx}（Game Master 退回並要求重試）`),
        ev.reason ? el("pre", {}, "模型原始輸出：" + ev.reason) : null);
    case "system":
      return el("div", { class: "ev warn" }, icon("warn", 14), " ", tx);
    default:
      return el("div", { class: "ev compact" }, tx);
  }
}

function groupKey(ev) {
  if (ev.phase === "end") return "end";
  return `${ev.day}-${NIGHT_PHASES.has(ev.phase) ? "n" : "d"}`;
}

function buildFeed() {
  const feed = $("feed");
  feed.replaceChildren();
  S.items = [];
  const known = baseKnowledge(S.game, S.view);
  let lastGroup = null;
  S.steps.forEach((evIdx, step) => {
    const ev = S.game.events[evIdx];
    const g = groupKey(ev);
    if (g !== lastGroup) {
      lastGroup = g;
      const label = g === "end" ? "終　局" : NIGHT_PHASES.has(ev.phase) ? `第 ${ev.day} 夜` : `第 ${ev.day} 天`;
      const d = el("div", { class: "divider" }, label);
      feed.append(d);
      S.items.push({ node: d, step });
    }
    const node = renderEvent(ev, known);
    node.addEventListener("click", () => { pause(); go(step); });
    feed.append(node);
    S.items.push({ node, step, ev: true });
  });
}

function updateFeed() {
  let current = null;
  for (const it of S.items) {
    it.node.style.display = it.step <= S.cur ? "" : "none";
    if (it.ev) {
      it.node.classList.toggle("current", it.step === S.cur);
      if (it.step === S.cur) current = it.node;
    }
  }
  if (current) {
    // 只捲動紀錄區本身，不要捲動整個頁面
    const feed = $("feed");
    const top = current.offsetTop - feed.offsetTop;
    if (top < feed.scrollTop || top + current.offsetHeight > feed.scrollTop + feed.clientHeight) {
      feed.scrollTop = top - feed.clientHeight + current.offsetHeight + 24;
    }
  }
}

// ------------------------------------------------------------ 控制
function go(step) {
  if (!S.game || !S.steps.length) return;
  S.cur = Math.max(0, Math.min(S.steps.length - 1, step));
  renderTable(stateAt(S.steps[S.cur]));
  updateFeed();
  $("scrub").value = S.cur;
  $("scrub").style.setProperty("--p", `${(S.cur / Math.max(1, S.steps.length - 1)) * 100}%`);
  $("counter").textContent = `${S.cur + 1} / ${S.steps.length}`;
  $("btnPrev").disabled = S.cur === 0;
  $("btnNext").disabled = S.cur === S.steps.length - 1;
  syncUrl();
}

function delayFor(ev) {
  const speed = parseFloat($("speed").value);
  const len = (ev.text || "").length + (S.view === "god" ? (ev.reason || "").length * 0.4 : 0);
  const base = ["speak", "last_words", "wolf_chat"].includes(ev.type) ? 900 + Math.min(len * 45, 4000)
    : ev.type === "announce" ? 1100 : 550;
  return base / speed;
}

function play() {
  if (S.cur >= S.steps.length - 1) go(0);
  $("btnPlay").replaceChildren(icon("pause", 20));
  const tick = () => {
    if (S.cur >= S.steps.length - 1) return pause();
    go(S.cur + 1);
    S.timer = setTimeout(tick, delayFor(S.game.events[S.steps[S.cur]]));
  };
  S.timer = setTimeout(tick, 300);
}

function pause() {
  clearTimeout(S.timer);
  S.timer = null;
  $("btnPlay").replaceChildren(icon("play", 20));
}

function setView(view) {
  if (!S.game) return;
  const curEvent = S.steps[S.cur] ?? 0;
  S.view = view;
  $("perspective").value = view;
  S.steps = S.game.events.map((ev, i) => (visible(ev, view) ? i : -1)).filter((i) => i >= 0);
  let step = 0;
  S.steps.forEach((evIdx, i) => { if (evIdx <= curEvent) step = i; });
  $("scrub").max = Math.max(0, S.steps.length - 1);
  buildFeed();
  go(step);
}

function syncUrl() {
  const q = new URLSearchParams();
  if (S.file) q.set("game", S.file);
  if (S.view !== "god") q.set("view", S.view);
  if (S.cur > 0) q.set("step", S.cur);
  history.replaceState(null, "", "?" + q.toString());
}

function renderInfo() {
  const g = S.game, m = g.meta || {}, u = m.llm_usage || {};
  const chips = [
    ["模型", (m.model || "mock").split("/").pop()],
    ["Skills", m.skills || "skills"],
    ["人數", `${S.pids.length} 人`],
    ["Seed", g.seed],
    ["勝方", g.aborted ? "中止" : g.winner || "平手"],
    ["天數", g.days],
    ["無效輸出", g.invalid_actions ?? 0, (g.invalid_actions || 0) > 0],
    ["系統代打", g.fallbacks ?? 0, (g.fallbacks || 0) > 0],
  ];
  if (u.calls) chips.push(["API 呼叫", u.calls], ["Tokens", Number(u.tokens || 0).toLocaleString()]);
  if (m.seconds) chips.push(["耗時", `${Math.round(m.seconds)} 秒`]);
  $("info").replaceChildren(...chips.map(([k, v, warn]) =>
    el("div", { class: `stat${warn ? " warn" : ""}` }, el("span", { class: "k" }, k), el("span", { class: "v" }, v))));
}

function loadGame(game, file, opts = {}) {
  pause();
  S.game = game;
  S.file = file;
  S.pids = Object.keys(game.roles).sort((a, b) => pidNum(a) - pidNum(b));
  const sel = $("perspective");
  sel.replaceChildren(el("option", { value: "god" }, "上帝視角・全知"),
    ...S.pids.map((p) => el("option", { value: p }, `${p}・${ROLES[game.roles[p]].zh}`)));
  renderInfo();
  const view = S.pids.includes(opts.view) ? opts.view : "god";
  S.steps = [];
  S.cur = 0;
  setView(view);
  if (opts.step) go(opts.step);
}

async function fetchGame(file, opts) {
  const r = await fetch(`data/games/${encodeURIComponent(file)}`);
  if (!r.ok) throw new Error(`讀不到 ${file}`);
  loadGame(await r.json(), file, opts);
}

function showEmpty(msg) {
  $("feed").replaceChildren(el("div", { class: "empty" }, ...msg));
}

// ------------------------------------------------------------ 初始化
async function init() {
  $("btnStart").append(icon("first", 18));
  $("btnPrev").append(icon("prev", 18));
  $("btnPlay").append(icon("play", 20));
  $("btnNext").append(icon("next", 18));
  $("btnEnd").append(icon("last", 18));
  $("fileBtn").prepend(icon("folder", 15));
  window.addEventListener("resize", () => S.game && go(S.cur));
  $("btnStart").onclick = () => { pause(); go(0); };
  $("btnPrev").onclick = () => { pause(); go(S.cur - 1); };
  $("btnNext").onclick = () => { pause(); go(S.cur + 1); };
  $("btnEnd").onclick = () => { pause(); go(S.steps.length - 1); };
  $("btnPlay").onclick = () => (S.timer ? pause() : play());
  $("scrub").oninput = (e) => { pause(); go(parseInt(e.target.value, 10)); };
  $("perspective").onchange = (e) => setView(e.target.value);
  $("fileInput").onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      const data = JSON.parse(await f.text());
      if (!data.events || !data.roles) throw new Error("不是對局紀錄");
      loadGame(data, null);
      $("gamePicker").value = "";
    } catch (err) {
      alert(`無法開啟：${err.message}`);
    }
  };
  document.addEventListener("keydown", (e) => {
    if (["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)) return;
    if (e.key === "ArrowRight") { pause(); go(S.cur + 1); }
    else if (e.key === "ArrowLeft") { pause(); go(S.cur - 1); }
    else if (e.key === " ") { e.preventDefault(); S.timer ? pause() : play(); }
    else if (e.key === "Home") { pause(); go(0); }
    else if (e.key === "End") { pause(); go(S.steps.length - 1); }
  });

  const index = await loadIndex();
  const picker = $("gamePicker");
  picker.replaceChildren(el("option", { value: "" }, index.length ? "— 選一局 —" : "（沒有資料）"));
  const groups = {};
  for (const g of index) (groups[g.label] ||= []).push(g);
  for (const [label, games] of Object.entries(groups)) {
    picker.append(el("optgroup", { label: `${label}（${games.length} 局）` },
      ...games.map((g) => el("option", { value: g.file },
        `seed ${g.seed} · ${g.n_players}人 · ${g.winner ? g.winner + "勝" : "平手"} · ${g.days}天${g.invalid ? ` · ⚠${g.invalid}` : ""}`))));
  }
  picker.onchange = () => picker.value && fetchGame(picker.value).catch((err) => alert(err.message));

  const q = new URLSearchParams(location.search);
  const file = q.get("game") || (index[0] && index[0].file);
  if (file) {
    picker.value = file;
    try {
      await fetchGame(file, { view: q.get("view"), step: parseInt(q.get("step") || "0", 10) });
    } catch (err) {
      showEmpty([err.message]);
    }
  } else {
    showEmpty(["還沒有對局資料。先在專案資料夾執行 ", el("code", {}, "python export_web.py"),
      "，或用右上角「開啟紀錄檔」打開 logs/ 裡的 game_*.json。"]);
  }
}

// 真人對戰頁（play.html）也載入這支檔案來共用座位圖和紀錄區，但由 play.js 自己初始化
if (!document.body.classList.contains("play-page")) init();
