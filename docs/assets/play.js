/* 真人對戰：每秒向 play_server.py 拿目前狀態；輪到你時顯示可用的動作。
   座位圖、中央字幕、紀錄區直接沿用 viewer.js 的函式。 */
const ACTION_ZH = {
  WOLF_CHAT: "狼隊發言", KILL: "擊殺", CHECK: "查驗", SAVE: "使用解藥", POISON: "使用毒藥", PASS: "不行動",
  SPEAK: "發言", VOTE: "投票", ABSTAIN: "棄票", LAST_WORDS: "留遺言", SHOOT: "開槍",
};
const PHASE_PROMPT = {
  wolf_chat: "和狼隊友商量今晚要殺誰", wolf_kill: "選擇今晚要擊殺的人", seer_check: "選一位玩家查驗身分",
  witch: "決定今晚要不要用藥", speak: "輪到你公開發言", vote: "投票放逐一位玩家",
  last_words: "你出局了，留下遺言吧", hunter_shoot: "你出局了，要開槍帶走一個人嗎？",
};
const PLACEHOLDER = {
  WOLF_CHAT: "例如：今晚刀 P3，他白天發言很像預言家", SPEAK: "例如：我是好人。P4 剛剛的發言前後矛盾，我想投他。",
  LAST_WORDS: "例如：我是預言家，昨晚驗了 P2 是狼人",
};
const ROLE_GOAL = {
  werewolf: "晚上和隊友決定殺誰，白天隱藏身分。狼人數 ≥ 好人數就獲勝。",
  seer: "每晚查驗一人是好人或狼人，白天帶領好人找出狼。",
  witch: "有一瓶解藥、一瓶毒藥，整局各能用一次。",
  hunter: "出局時可以開槍帶走一人（被毒死不能開槍）。",
  villager: "沒有技能，靠發言和投票找出狼人。",
};

const P = {
  st: null, shown: 0, timer: null, first: true, offline: false,
  choice: { action: null, target: null, text: "" }, sending: false, panelKey: "",
  feedCount: 0, lastGroup: null, gameKey: null,
  setup: { players: 6, seat: "random", opponents: "mock" },
};

// viewer.js 的掛鉤：點座位 = 選目標；不改網址
syncUrl = () => {};
setView = (pid) => pickTarget(pid);

// 線上試玩版（部署在 Modal，只開放 Mock 對手）。GitHub Pages 上的這一頁會引導到這裡。
const ONLINE_PLAY_URL = "https://chhiao--werewolf-play-serve.us-east.modal.run/play.html";

// ------------------------------------------------------------ 與伺服器溝通
/** 每個瀏覽器一個 session id，伺服器靠它分開每個人的對局。 */
const SID = (() => {   // 網址加 ?session=<id> 可以接續同一局（例如換一台裝置）
  const q = new URLSearchParams(location.search).get("session");
  if (q && /^[A-Za-z0-9_-]{8,64}$/.test(q)) localStorage.setItem("wa-session", q);
  return null;
})() || localStorage.getItem("wa-session") || (() => {
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
  localStorage.setItem("wa-session", id);
  return id;
})();

async function api(path, body) {
  const headers = { "X-Session": SID };
  const r = await fetch(path, body === undefined ? { cache: "no-store", headers }
    : { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `伺服器回應 ${r.status}`);
  return data;
}

async function poll() {
  let st;
  try {
    st = await api("/api/state");
  } catch {
    if (!P.offline) {
      P.offline = true;
      showSetup(true);
    }
    return;
  }
  P.offline = false;
  onState(st);
}

function onState(st) {
  P.st = st;
  if (st.status === "idle") return showSetup(false);
  const key = `${st.me}-${st.n_players}`;
  if (key !== P.gameKey && st.events) resetFeed(key);
  if (P.first) {
    // 重新整理頁面時不重播動畫，直接跳到最新
    P.first = false;
    P.shown = (st.events || []).length;
    appendFeed();
  }
  if (!P.timer && st.events && P.shown < st.events.length) P.timer = setTimeout(reveal, 250);
  draw();
}

// ------------------------------------------------------------ 逐筆揭露（讓 AI 的發言一句一句出現）
function pace(ev, remaining) {
  const len = (ev.text || "").length;
  const base = ["speak", "last_words", "wolf_chat"].includes(ev.type) ? 700 + Math.min(len * 30, 3000)
    : ev.type === "announce" ? 900 : 450;
  return remaining > 12 ? base / 4 : base;
}

function reveal() {
  const evs = P.st.events || [];
  if (P.shown >= evs.length) { P.timer = null; draw(); return; }
  P.shown++;
  appendFeed();
  draw();
  P.timer = setTimeout(reveal, pace(evs[P.shown - 1], evs.length - P.shown));
}

function skipReveal() {
  clearTimeout(P.timer);
  P.timer = null;
  P.shown = (P.st.events || []).length;
  appendFeed();
  draw();
}

// ------------------------------------------------------------ 畫面
function gameObj(st) {
  return { roles: st.roles, events: st.events, winner: st.winner, aborted: st.aborted };
}

function resetFeed(key) {
  P.gameKey = key;
  P.shown = 0;
  P.feedCount = 0;
  P.lastGroup = null;
  P.choice = { action: null, target: null, text: "" };
  P.panelKey = "";
  clearTimeout(P.timer);
  P.timer = null;
  $("feed").replaceChildren();
}

/** 把新揭露的事件加到紀錄區（只加新的，避免整串重畫閃爍）。 */
function appendFeed() {
  const st = P.st;
  if (!st || !st.events) return;
  const game = gameObj(st);
  const known = baseKnowledge(game, st.me);
  const feed = $("feed");
  S.game = game;
  S.view = st.me;
  for (; P.feedCount < P.shown; P.feedCount++) {
    const ev = st.events[P.feedCount];
    const g = groupKey(ev);
    if (g !== P.lastGroup) {
      P.lastGroup = g;
      feed.append(el("div", { class: "divider" }, g === "end" ? "終　局" : NIGHT_PHASES.has(ev.phase) ? `第 ${ev.day} 夜` : `第 ${ev.day} 天`));
    }
    feed.append(renderEvent(ev, known));
  }
  feed.querySelectorAll(".ev.current").forEach((n) => n.classList.remove("current"));
  const all = feed.querySelectorAll(".ev");
  if (all.length) all[all.length - 1].classList.add("current");
  feed.scrollTop = feed.scrollHeight;
}

function draw() {
  const st = P.st;
  if (!st) return;
  if (st.events && st.roles) {
    S.game = gameObj(st);
    S.pids = Object.keys(st.roles).sort((a, b) => pidNum(a) - pidNum(b));
    S.view = st.me;
    if (P.shown > 0) {
      const state = stateAt(P.shown - 1);
      renderTable(state);
      decorateSeats();
      if (myTurn()) {
        $("quote").replaceChildren(el("span", { class: "speaker" }, el("b", {}, st.me), "　輪到你了"),
          el("span", { class: "plain" }, PHASE_PROMPT[st.pending.phase] || ""));
      }
    } else {
      renderEmptyTable(st);
    }
  }
  renderPanel();
  renderInfoBar();
}

/** 遊戲剛開始、還沒有任何事件時，也先把座位畫出來。 */
function renderEmptyTable(st) {
  S.game = gameObj({ ...st, events: [{ day: 0, phase: "night", type: "announce", text: "", visible_to: "all" }] });
  renderTable(stateAt(0));
  decorateSeats();
}

function myTurn() {
  const st = P.st;
  return st && st.pending && P.shown >= (st.events || []).length;
}

function targetsOf(action) {
  const a = P.st.pending && P.st.pending.actions[action];
  return a ? a.targets : null;
}

/** 在 viewer 畫好的座位上加「AI 思考中」「可以點選」的標記。 */
function decorateSeats() {
  const seats = $("table").querySelectorAll(".seat");
  const revealed = P.shown >= (P.st.events || []).length;
  const targets = myTurn() ? targetsOf(P.choice.action) || [] : [];
  S.pids.forEach((pid, i) => {
    const g = seats[i];
    if (!g) return;
    g.classList.toggle("thinking", revealed && P.st.thinking === pid);
    g.classList.toggle("pickable", targets.includes(pid));
    g.classList.toggle("picked", targets.includes(pid) && P.choice.target === pid);
    g.querySelector("title")?.remove();
  });
}

function pickTarget(pid) {
  if (!myTurn()) return;
  if (!(targetsOf(P.choice.action) || []).includes(pid)) return;
  P.choice.target = P.choice.target === pid ? null : pid;
  P.panelKey = "";
  draw();
}

// ------------------------------------------------------------ 下方操作區
function renderPanel() {
  const st = P.st, panel = $("panel");
  const revealing = st.events && P.shown < st.events.length;
  const key = JSON.stringify([st.status, st.message, revealing, myTurn() && st.pending, st.thinking, P.choice.action,
    P.choice.target, P.sending, st.winner, st.log_file]);
  if (key === P.panelKey) return;
  P.panelKey = key;
  panel.classList.remove("turn");

  if (st.status === "starting" || st.status === "warming") {
    return panel.replaceChildren(waiting(st.message || "準備中…"));
  }
  if (revealing) {
    return panel.replaceChildren(el("div", { class: "panel-foot" }, waiting("事件播放中…"), el("div", { class: "spacer" }),
      el("button", { onclick: skipReveal }, "跳到最新")));
  }
  if (st.status === "ended") return panel.replaceChildren(...resultView(st));
  if (myTurn()) return panel.replaceChildren(...actionView(st));
  const who = st.thinking ? `${st.thinking} 正在思考…` : "等待其他玩家行動…";
  panel.replaceChildren(waiting(who));
}

function waiting(text) {
  return el("div", { class: "waiting" }, el("span", { class: "spinner" }), text);
}

function actionView(st) {
  const p = st.pending, names = Object.keys(p.actions);
  if (!names.includes(P.choice.action)) P.choice = { action: names[0], target: null, text: P.choice.text };
  const act = P.choice.action, spec = p.actions[act];
  $("panel").classList.add("turn");
  const nodes = [el("div", { class: "panel-head" }, el("span", { class: "your-turn" }, "輪到你了"),
    el("span", { class: "hint" }, PHASE_PROMPT[p.phase] || ""))];
  if (p.error) nodes.push(el("div", { class: "panel-error" }, icon("warn", 13), ` 上一次的指令無效：${p.error}`));
  if (names.length > 1) {
    nodes.push(el("div", { class: "chips" }, ...names.map((n) => el("button", {
      class: `chip${n === act ? " on" : ""}`,
      onclick: () => { P.choice = { action: n, target: null, text: P.choice.text }; P.panelKey = ""; draw(); },
    }, ACTION_ZH[n] || n))));
  }
  if (spec.targets) {
    nodes.push(el("div", { class: "chips" }, el("span", { class: "chips-label" }, "對象"),
      ...spec.targets.map((t) => el("button", { class: `chip pid${t === P.choice.target ? " on" : ""}`, onclick: () => pickTarget(t) }, t)),
      el("span", { class: "chips-hint" }, "也可以直接點桌上的座位")));
  }
  if (spec.text) {
    const ta = el("textarea", { maxlength: 300, placeholder: PLACEHOLDER[act] || "輸入內容", rows: 3 });
    ta.value = P.choice.text;
    ta.oninput = () => { P.choice.text = ta.value; btn.disabled = !ready(); };
    ta.onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && ready()) submit(); };
    nodes.push(ta);
    setTimeout(() => ta.focus(), 0);
  }
  const btn = el("button", { class: "btn-gold", onclick: submit }, P.sending ? "送出中…" : `確認${ACTION_ZH[act] || act}`);
  btn.disabled = !ready() || P.sending;
  nodes.push(el("div", { class: "panel-foot" }, el("span", { class: "chips-hint" }, spec.text ? "Ctrl + Enter 送出" : ""),
    el("div", { class: "spacer" }), btn));
  return nodes;
}

function ready() {
  const spec = P.st.pending && P.st.pending.actions[P.choice.action];
  if (!spec) return false;
  if (spec.targets && !P.choice.target) return false;
  if (spec.text && !P.choice.text.trim()) return false;
  return true;
}

async function submit() {
  if (!ready() || P.sending) return;
  P.sending = true;
  P.panelKey = "";
  draw();
  try {
    await api("/api/act", { action: P.choice.action, target: P.choice.target, text: P.choice.text.trim() });
    P.choice = { action: null, target: null, text: "" };
    P.st.pending = null;
  } catch (err) {
    alert(err.message);
  }
  P.sending = false;
  P.panelKey = "";
  await poll();
}

function resultView(st) {
  const myRole = st.roles && st.roles[st.me];
  const myTeam = myRole === "werewolf" ? "狼人" : "好人";
  const nodes = [];
  if (st.winner) {
    const won = st.winner === myTeam;
    nodes.push(el("div", { class: `result ${won ? "win" : "lose"}` },
      `${st.winner}陣營獲勝・你${won ? "贏了" : "輸了"}`));
  } else if (st.aborted || st.message) {
    nodes.push(el("div", { class: "panel-error" }, icon("warn", 13), ` 對局中止：${st.aborted || st.message}`));
  } else {
    nodes.push(el("div", { class: "result" }, "平手・超過天數上限"));
  }
  const note = st.log_file
    ? ["紀錄已存到 ", el("code", {}, st.log_file), "，執行 ", el("code", {}, "python export_web.py"), " 後可以在回放頁用上帝視角看 AI 的想法。"]
    : [];
  nodes.push(el("div", { class: "panel-foot" }, el("span", { class: "chips-hint" }, ...note), el("div", { class: "spacer" }),
    el("button", { class: "btn-gold", onclick: () => showSetup(false) }, "再玩一局")));
  return nodes;
}

function renderInfoBar() {
  const st = P.st;
  if (!st.roles) return $("info").replaceChildren();
  const role = st.roles[st.me], info = ROLES[role] || UNKNOWN_ROLE;
  const alive = st.alive || [];
  const chips = [
    ["你是", `${st.me}・${info.zh}`, false, info.color],
    ["存活", `${alive.length} / ${st.n_players}${alive.includes(st.me) ? "" : "（你已出局）"}`],
    ["對手", st.opponents === "llm" ? st.model.split("/").pop() : "Mock"],
  ];
  if (role === "werewolf") {
    const mates = Object.keys(st.roles).filter((p) => p !== st.me && st.roles[p] === "werewolf");
    chips.push(["狼隊友", mates.join("、") || "無"]);
  }
  if (st.potions) chips.push(["藥水", `解藥${st.potions.save ? "✓" : "✗"}　毒藥${st.potions.poison ? "✓" : "✗"}`]);
  if (st.checks) {
    const c = Object.entries(st.checks).map(([p, r]) => `${p}${r === "狼人" ? "狼" : "好"}`);
    chips.push(["查驗", c.join("、") || "尚未查驗"]);
  }
  const nodes = chips.map(([k, v, warn, color]) => el("div", { class: `stat${warn ? " warn" : ""}` },
    el("span", { class: "k" }, k), el("span", { class: "v", style: color ? { color } : null }, v)));
  nodes.push(el("div", { class: "stat goal" }, el("span", { class: "k" }, "目標"), el("span", { class: "v" }, ROLE_GOAL[role] || "")));
  $("info").replaceChildren(...nodes);
}

// ------------------------------------------------------------ 開局設定
function seg(id, options, key) {
  const box = $(id);
  box.replaceChildren(...options.map(([value, label]) => el("button", {
    class: `chip${P.setup[key] === value ? " on" : ""}`,
    onclick: () => { P.setup[key] = value; if (key === "players") P.setup.seat = "random"; renderSetup(); },
  }, label)));
}

function renderSetup() {
  const st = P.st || {};
  seg("segPlayers", [[6, "6 人局"], [9, "9 人局"]], "players");
  seg("segSeat", [["random", "隨機"], ...Array.from({ length: P.setup.players }, (_, i) => [`P${i + 1}`, `P${i + 1}`])], "seat");
  const model = (st.model || "").split("/").pop() || "LLM";
  if (st.llm_allowed === false) P.setup.opponents = "mock";
  seg("segOpp", [["mock", "Mock（免費、立即）"], ...(st.llm_allowed === false ? [] : [["llm", `${model}（${st.provider || "LLM"}）`]])], "opponents");
  $("setupNote").textContent = st.llm_allowed === false
    ? "線上試玩版只開放 Mock 對手（規則式的假玩家）。想看真正的 LLM 怎麼玩，請到「對局回放」看 Qwen3 的對局。"
    : P.setup.opponents === "llm"
    ? (st.provider === "modal" ? "使用 Modal GPU 會計費；GPU 沒開時第一步要等 2～5 分鐘冷啟動。AI 每次發言約需幾秒。"
      : "會呼叫 LLM API，請留意免費額度。")
    : "Mock 是規則式的假玩家，用來熟悉操作，不會呼叫任何 API。";
}

function showSetup(offline) {
  $("setup").classList.remove("hidden");
  $("setupForm").style.display = offline ? "none" : "";
  if (offline) {
    if (ONLINE_PLAY_URL) {
      $("setupLead").replaceChildren("這個網站只能放靜態網頁，真人對戰的遊戲伺服器放在另一個地方。");
      $("setupNote").replaceChildren(el("a", { class: "btn-gold play-link", href: ONLINE_PLAY_URL }, "前往線上試玩"),
        el("br"), "線上版只開放 Mock 對手。想跟 LLM 對戰，請在本機執行 ", el("code", {}, "python play_server.py"), "。");
    } else {
      $("setupLead").replaceChildren("真人對戰需要在自己的電腦上執行遊戲伺服器。在專案資料夾執行：");
      $("setupNote").replaceChildren(el("code", {}, "python play_server.py"), "　然後打開 ",
        el("code", {}, "http://localhost:8001/play.html"), "。（GitHub Pages 只能放靜態網頁，所以線上版只能看回放。）");
    }
  } else {
    $("setupLead").textContent = "你會被分配到一個座位和身分，其他座位都是 AI。輪到你時，下方會出現可以做的動作。";
    renderSetup();
  }
}

async function startGame() {
  $("btnStart").disabled = true;
  try {
    await api("/api/new", P.setup);
    $("setup").classList.add("hidden");
    P.gameKey = null;
    P.first = false;
    P.st = null;
    resetFeed(null);
    await poll();
  } catch (err) {
    alert(`無法開始：${err.message}`);
  }
  $("btnStart").disabled = false;
}

// ------------------------------------------------------------ 初始化
$("btnStart").onclick = startGame;
$("btnBack").onclick = (e) => {
  e.preventDefault();
  // 遊戲進行中按「新的一局」打開的：返回 = 關掉視窗、回到牌桌
  if (P.st && P.st.status && P.st.status !== "idle" && !P.offline) return $("setup").classList.add("hidden");
  // 從本站其他頁面點進來的：回上一頁；直接開網址進來的：回對局回放
  const fromSite = document.referrer && new URL(document.referrer).origin === location.origin;
  if (fromSite && history.length > 1) history.back();
  else location.href = "index.html";
};
$("btnNew").onclick = () => (P.offline ? showSetup(true) : showSetup(false));
$("setup").onclick = (e) => {
  if (e.target === $("setup") && P.st && P.st.status !== "idle" && !P.offline) $("setup").classList.add("hidden");
};
window.addEventListener("resize", () => draw());
poll().then(() => {
  if (P.st && P.st.status !== "idle") $("setup").classList.add("hidden");
});
setInterval(poll, 1000);
