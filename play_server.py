"""真人對戰伺服器：在瀏覽器裡跟 AI 玩狼人殺。

  python play_server.py                       # 對手預設用 Modal 上的 Qwen3（見 modal_qwen.py）
  python play_server.py --provider gemini     # 對手改用 Gemini
  python play_server.py --mock-only           # 公開部署用：只能選 Mock 對手（modal_play.py 用這個）
  然後打開 http://localhost:8001/play.html

每個瀏覽器有自己的 session id（存在 localStorage），所以多人可以同時各玩各的。

網頁上也可以選「Mock 對手」：不用 GPU、不花錢，用來先熟悉操作。
這個伺服器同時提供 docs/ 的靜態檔案，所以回放頁和統計頁也能從這裡開。
遊戲在背景執行緒裡跑，真人座位用 WebHumanAgent：輪到你時把可用指令交給網頁，等網頁送回答案。
結束的對局會存到 logs/，執行 python export_web.py 後就能在回放頁看到。
"""
import argparse
import json
import queue
import random
import re
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from arena import agents as agents_mod
from arena.agents import DEFAULT_MODELS, FatalAgentError, LLMAgent, MockAgent
from arena.engine import Game
from arena.skill_loader import SkillLoader
from main import load_dotenv

ROOT = Path(__file__).parent
QUIT = object()   # 放進答案佇列代表「玩家離開了，結束這局」
IDLE_LIMIT = 30 * 60   # 網頁超過 30 分鐘沒來問狀態，就當玩家離開，收掉這局
MAX_SESSIONS = 200


class WebHumanAgent:
    """真人座位：輪到他時把 obs 交給網頁，然後等網頁送回指令。"""

    def __init__(self, pid, role, session):
        self.pid, self.role, self.session = pid, role, session

    def act(self, obs):
        self.session.set_pending({
            "phase": obs["phase"], "actions": obs["actions"], "error": obs.get("error"),
        })
        answer = self.session.answers.get()
        self.session.set_pending(None)
        if answer is QUIT:
            raise FatalAgentError("真人玩家離開了這局")
        return {**answer, "reason": "真人玩家"}


class Tracked:
    """包住 AI agent，記下「現在是誰在想」讓網頁顯示，其他屬性（stats、last_raw）照樣轉給原本的 agent。"""

    def __init__(self, agent, session):
        self._agent, self._session = agent, session

    def act(self, obs):
        if self._session.cancelled:
            raise FatalAgentError("真人玩家離開了這局")
        self._session.thinking = obs["pid"]
        try:
            return self._agent.act(obs)
        finally:
            self._session.thinking = None

    def __getattr__(self, name):
        return getattr(self._agent, name)


class Session:
    """一局真人對戰的狀態（同一時間只有一局）。"""

    def __init__(self, cfg, server_args):
        self.cfg, self.args = cfg, server_args
        self.lock = threading.Lock()
        self.answers = queue.Queue()
        self.pending = None
        self.thinking = None
        self.status = "starting"     # starting → warming → running → ended
        self.message = ""
        self.game = None
        self.log_file = None
        self.me = None
        self.cancelled = False
        self.last_seen = time.monotonic()
        threading.Thread(target=self._run, daemon=True).start()

    def set_pending(self, p):
        with self.lock:
            self.pending = p

    def _run(self):
        cfg, args = self.cfg, self.args
        use_llm = cfg["opponents"] == "llm"
        n = cfg["players"]
        seat = cfg["seat"] if cfg["seat"] in {f"P{i}" for i in range(1, n + 1)} else f"P{random.randint(1, n)}"
        self.me = seat
        seed = random.randrange(100000)
        try:
            if use_llm:
                agents_mod.LIMITER = agents_mod.RateLimiter(None if args.provider == "modal" else (args.rpm or 10))
                if args.provider == "modal":
                    self.status, self.message = "warming", "等待 Modal GPU 伺服器啟動（冷啟動約 2～5 分鐘）…"
                    agents_mod.wait_for_modal()

            def factory(pid, role, prompt):
                if pid == seat:
                    return WebHumanAgent(pid, role, self)
                if use_llm:
                    return Tracked(LLMAgent(pid, role, prompt, args.provider, args.model), self)
                return Tracked(MockAgent(pid, role, prompt, seed), self)

            model = (args.model or DEFAULT_MODELS[args.provider]) if use_llm else "mock"
            label = f"真人對戰·{model.split('/')[-1]}"
            meta = {"label": label, "agents": "llm" if use_llm else "mock",
                    "provider": args.provider if use_llm else None, "model": model,
                    "skills": Path(args.skills).name, "human": seat,
                    "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
            self.game = Game(factory, SkillLoader(args.skills), n_players=n, seed=seed, verbose=False, meta=meta)
            self.status, self.message = "running", ""
            t0 = time.monotonic()
            self.game.run()
            data = self.game.to_json()
            data["meta"]["seconds"] = round(time.monotonic() - t0, 1)
            if not (self.game.aborted and "離開" in self.game.aborted):
                Path(args.log_dir).mkdir(exist_ok=True)
                path = Path(args.log_dir) / f"game_human_{'llm' if use_llm else 'mock'}_{seed}.json"
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                self.log_file = str(path)
        except FatalAgentError as e:
            self.message = str(e)
        except Exception as e:   # 不讓背景執行緒默默死掉，錯誤要顯示在網頁上
            self.message = f"伺服器錯誤：{e}"
        self.status = "ended"

    def quit(self):
        self.cancelled = True
        self.answers.put(QUIT)

    def state(self):
        g = self.game
        self.last_seen = time.monotonic()
        base = {**server_info(self.args), "status": self.status, "message": self.message, "me": self.me,
                "opponents": self.cfg["opponents"]}
        if g is None:
            return base
        me = self.me
        ended = self.status == "ended" or g.phase == "end"
        my_role = g.players[me].role
        roles = {pid: None for pid in g.players}
        roles[me] = my_role
        if my_role == "werewolf":
            for pid, p in g.players.items():
                if p.role == "werewolf":
                    roles[pid] = "werewolf"
        if ended:
            roles = {pid: p.role for pid, p in g.players.items()}
        events = [{k: v for k, v in ev.items() if k != "reason"}
                  for ev in list(g.log) if ev["visible_to"] == "all" or me in ev["visible_to"]]
        with self.lock:
            pending = self.pending
        return {**base, "roles": roles, "events": events, "alive": g.alive(), "day": g.day,
                "pending": pending, "thinking": self.thinking, "winner": g.winner, "aborted": g.aborted,
                "potions": dict(g.potions) if my_role == "witch" else None,
                "checks": dict(g.checks) if my_role == "seer" else None,
                "log_file": self.log_file, "n_players": g.n_players}


def server_info(args):
    return {"provider": args.provider, "model": args.model or DEFAULT_MODELS[args.provider],
            "llm_allowed": not args.mock_only}


SESSIONS = {}
SESSIONS_LOCK = threading.Lock()


def sweep():
    """收掉太久沒人理的對局（玩家關掉分頁），避免背景執行緒一直卡著。"""
    now = time.monotonic()
    with SESSIONS_LOCK:
        for sid, s in list(SESSIONS.items()):
            if now - s.last_seen > IDLE_LIMIT:
                s.quit()
                del SESSIONS[sid]


class Handler(SimpleHTTPRequestHandler):
    server_args = None

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT / "docs"), **kw)

    def log_message(self, fmt, *args):   # 網頁每秒輪詢，不要洗版
        if not self.path.startswith("/api/"):
            super().log_message(fmt, *args)

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _sid(self):
        sid = self.headers.get("X-Session", "")
        return sid if re.fullmatch(r"[A-Za-z0-9_-]{8,64}", sid) else None

    def do_GET(self):
        if self.path.startswith("/api/state"):
            sid = self._sid()
            s = SESSIONS.get(sid) if sid else None
            return self._json(s.state() if s else {**server_info(self.server_args), "status": "idle"})
        return super().do_GET()

    def do_POST(self):
        try:
            data = self._body()
        except ValueError:
            return self._json({"error": "JSON 格式錯誤"}, 400)
        sid = self._sid()
        if not sid:
            return self._json({"error": "缺少 session id"}, 400)
        if self.path == "/api/new":
            sweep()
            want_llm = data.get("opponents") == "llm" and not self.server_args.mock_only
            cfg = {"players": 9 if str(data.get("players")) == "9" else 6,
                   "seat": str(data.get("seat", "random")).upper(),
                   "opponents": "llm" if want_llm else "mock"}
            with SESSIONS_LOCK:
                old = SESSIONS.pop(sid, None)
                if old:
                    old.quit()
                if len(SESSIONS) >= MAX_SESSIONS:
                    return self._json({"error": "目前遊玩人數太多，請稍後再試"}, 503)
                SESSIONS[sid] = Session(cfg, self.server_args)
            return self._json({"ok": True})
        if self.path == "/api/act":
            s = SESSIONS.get(sid)
            if not s or s.pending is None:
                return self._json({"error": "現在還沒輪到你"}, 409)
            s.answers.put({"action": str(data.get("action", "")), "target": data.get("target"),
                           "text": str(data.get("text") or "")})
            return self._json({"ok": True})
        return self._json({"error": "not found"}, 404)


def main():
    ap = argparse.ArgumentParser(description="Werewolf Arena 真人對戰伺服器")
    ap.add_argument("--provider", choices=list(DEFAULT_MODELS), default="modal")
    ap.add_argument("--model", default=None)
    ap.add_argument("--rpm", type=float, default=None, help="非 modal 時每分鐘最多呼叫幾次（預設 10）")
    ap.add_argument("--skills", default="skills_v2")
    ap.add_argument("--log-dir", default="logs")
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--host", default="127.0.0.1", help="部署到雲端時用 0.0.0.0")
    ap.add_argument("--mock-only", action="store_true", help="只允許 Mock 對手（公開部署時用，不會花到 GPU 額度）")
    args = ap.parse_args()
    load_dotenv()
    Handler.server_args = args
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"🐺 真人對戰：http://localhost:{args.port}/play.html")
    if args.mock_only:
        print("   只開放 Mock 對手；按 Ctrl+C 結束")
    else:
        print(f"   AI 對手（選 LLM 時）：{args.provider} / {args.model or DEFAULT_MODELS[args.provider]}；按 Ctrl+C 結束")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
