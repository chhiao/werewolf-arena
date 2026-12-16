"""Game Master：用程式管規則。推進日夜、只給每位玩家該看的資訊、驗證指令、結算勝負。"""
import random
from collections import Counter

from arena.agents import FatalAgentError

ROLE_ZH = {"werewolf": "狼人", "seer": "預言家", "witch": "女巫", "hunter": "獵人", "villager": "平民"}
PHASE_ZH = {
    "night": "夜晚", "wolf_chat": "夜晚", "wolf_kill": "夜晚", "seer_check": "夜晚", "witch": "夜晚",
    "dawn": "天亮", "speak": "白天", "vote": "投票", "last_words": "遺言", "hunter_shoot": "開槍", "end": "結束",
}
BOARDS = {
    6: ["werewolf"] * 2 + ["seer", "witch"] + ["villager"] * 2,
    9: ["werewolf"] * 3 + ["seer", "witch", "hunter"] + ["villager"] * 3,
}
ACTION_HELP = {
    "WOLF_CHAT": "在狼隊頻道發言（填 text）",
    "KILL": "選擇今晚擊殺的人（填 target）",
    "CHECK": "查驗一位玩家的身分（填 target）",
    "SAVE": "使用解藥救今晚被擊殺的人",
    "POISON": "使用毒藥毒死一位玩家（填 target）",
    "PASS": "不行動",
    "SPEAK": "公開發言（填 text）",
    "VOTE": "投票放逐一位玩家（填 target）",
    "ABSTAIN": "棄票",
    "LAST_WORDS": "留下遺言（填 text）",
    "SHOOT": "開槍帶走一位玩家（填 target）",
}


def spec(targets=None, text=False):
    return {"targets": targets, "text": text}


class InvalidAction(Exception):
    pass


def describe(ev):
    """把一筆事件轉成給玩家看的文字（不含 reason）。"""
    d = f"[第{ev['day']}天{PHASE_ZH.get(ev['phase'], ev['phase'])}]"
    t, a, tg, tx = ev["type"], ev["actor"], ev["target"], ev["text"]
    if t == "announce":
        return f"{d} 法官：{tx}"
    if t == "speak":
        return f"{d} {a} 發言：{tx}"
    if t == "vote":
        return f"{d} {a} 投票給 {tg}" if tg else f"{d} {a} 棄票"
    if t == "wolf_chat":
        return f"{d} [狼隊頻道] {a}：{tx}"
    if t == "kill_vote":
        return f"{d} [狼隊頻道] {a} 想擊殺 {tg}"
    if t == "kill_decided":
        return f"{d} [狼隊頻道] 今晚決定擊殺 {tg}"
    if t == "check_result":
        return f"{d} [私密] 你查驗了 {tg}，結果是{tx}"
    if t == "last_words":
        return f"{d} {a} 的遺言：{tx}"
    if t == "shoot":
        return f"{d} 法官：獵人 {a} 開槍帶走了 {tg}"
    return f"{d} {tx}"


class Player:
    def __init__(self, pid, role, prompt):
        self.pid, self.role, self.prompt = pid, role, prompt
        self.alive = True
        self.agent = None


class Game:
    def __init__(self, agent_factory, loader, n_players=6, seed=None, personas=None,
                 god=False, verbose=True, max_days=10, meta=None):
        self.rng = random.Random(seed)
        self.seed = seed
        self.n_players = n_players
        self.personas = dict(personas or {})
        self.meta = dict(meta or {})
        self.aborted = None
        self.god, self.verbose, self.max_days = god, verbose, max_days
        roles = BOARDS[n_players][:]
        self.rng.shuffle(roles)
        self.players = {}
        for i, role in enumerate(roles, 1):
            pid = f"P{i}"
            prompt, _ = loader.build_prompt(role, (personas or {}).get(pid))
            p = Player(pid, role, prompt)
            p.agent = agent_factory(pid, role, prompt)
            self.players[pid] = p
        self.log = []
        self.day, self.phase = 0, "night"
        self.potions = {"save": True, "poison": True}
        self.checks = {}           # 預言家的查驗結果 {pid: "好人"/"狼人"}
        self.winner = None
        self.stats = Counter()     # invalid / fallback 次數

    # ---------- 小工具 ----------
    def alive(self):
        return [pid for pid, p in self.players.items() if p.alive]

    def alive_role(self, role):
        return [pid for pid in self.alive() if self.players[pid].role == role]

    def is_wolf(self, pid):
        return self.players[pid].role == "werewolf"

    def record(self, type_, actor=None, target=None, text=None, visible_to=None, reason=None):
        ev = {"day": self.day, "phase": self.phase, "type": type_, "actor": actor, "target": target,
              "text": text, "visible_to": "all" if visible_to is None else list(visible_to), "reason": reason}
        self.log.append(ev)
        if not self.verbose:
            return
        public = ev["visible_to"] == "all"
        if public or self.god:
            line = describe(ev).replace("[私密] 你", f"[私密] {actor} ")
            print(line if public else f"  (上帝視角) {line}")
            if self.god and reason:
                label = "原始輸出" if type_ == "invalid" else "的想法"
                print(f"      └ {actor} {label}：{reason}")

    # ---------- 呼叫 agent + 驗證 ----------
    def observation(self, pid, phase, actions, error=None):
        p = self.players[pid]
        events = [ev for ev in self.log if ev["visible_to"] == "all" or pid in ev["visible_to"]]
        private = []
        if p.role == "werewolf":
            mates = [w for w in self.players if self.is_wolf(w) and w != pid]
            private.append(f"你的狼隊友：{', '.join(mates) or '無'}")
        if p.role == "witch":
            private.append(f"解藥：{'有' if self.potions['save'] else '已用'}；毒藥：{'有' if self.potions['poison'] else '已用'}")
        if p.role == "seer" and self.checks:
            private.append("你的查驗紀錄：" + "、".join(f"{k} 是{v}" for k, v in self.checks.items()))

        lines = [
            f"你是 {pid}，身分：{ROLE_ZH[p.role]}。",
            f"現在是第 {self.day} 天，階段：{PHASE_ZH[phase]}（{phase}）。",
            f"存活玩家：{', '.join(self.alive())}",
            *private,
            "",
            "=== 你目前看得到的紀錄 ===",
            *(describe(ev) for ev in events),
            "",
            "=== 這次你可以用的指令 ===",
        ]
        for name, s in actions.items():
            opt = f"，target 可選：{', '.join(s['targets'])}" if s["targets"] is not None else ""
            lines.append(f"- {name}：{ACTION_HELP[name]}{opt}")
        lines.append('\n只輸出一個 JSON：{"action": "...", "target": "...", "text": "...", "reason": "..."}')
        if error:
            lines.append(f"\n⚠ 你上一次的輸出無效：{error}。請修正後重新輸出。")
        return {
            "pid": pid, "role": p.role, "day": self.day, "phase": phase, "alive": self.alive(),
            "teammates": [w for w in self.players if self.is_wolf(w) and w != pid] if p.role == "werewolf" else [],
            "checks": dict(self.checks) if p.role == "seer" else {},
            "events": [{k: v for k, v in ev.items() if k != "reason"} for ev in events],
            "actions": actions, "system": p.prompt, "text": "\n".join(lines), "error": error,
            "private": private,
        }

    def validate(self, out, actions):
        if not isinstance(out, dict):
            raise InvalidAction("輸出不是 JSON 物件")
        name = str(out.get("action", "")).upper().split("(")[0].strip()
        if name not in actions:
            raise InvalidAction(f"指令 {name or '(空白)'} 不在可用清單 {list(actions)} 中")
        s = actions[name]
        target = out.get("target")
        if s["targets"] is not None:
            target = str(target or "").upper().strip()
            if target not in s["targets"]:
                raise InvalidAction(f"{name} 的 target {target or '(空白)'} 不合法，只能選 {s['targets']}")
        else:
            target = None
        text = str(out.get("text") or "").strip()
        if s["text"] and not text:
            raise InvalidAction(f"{name} 需要填 text")
        return {"action": name, "target": target, "text": text[:300], "reason": str(out.get("reason") or "")}

    def random_legal(self, actions):
        name = self.rng.choice(list(actions))
        s = actions[name]
        return {"action": name, "target": self.rng.choice(s["targets"]) if s["targets"] else None,
                "text": "（沒有意見）" if s["text"] else "", "reason": "系統代為選擇"}

    def ask(self, pid, phase, actions):
        error = None
        for _ in range(3):  # 第一次 + 最多重試 2 次
            obs = self.observation(pid, phase, actions, error)
            try:
                return self.validate(self.players[pid].agent.act(obs), actions)
            except FatalAgentError:
                raise  # 沒 key、模型名稱錯、額度用完：重試也沒用，直接中止
            except Exception as e:  # 格式錯、指令不合法、API 暫時出錯都算
                error = str(e)
                self.stats["invalid"] += 1
                raw = getattr(self.players[pid].agent, "last_raw", None)
                self.record("invalid", actor=pid, text=f"{pid} 的輸出無效：{error}",
                            visible_to=[], reason=(raw or "")[:300] or None)
        act = self.random_legal(actions)
        self.stats["fallback"] += 1
        self.record("system", actor=pid, text=f"{pid} 連續 3 次無效（{error}），系統改為 {act['action']} {act['target'] or ''}",
                    visible_to=[])
        return act

    # ---------- 遊戲階段 ----------
    def night(self):
        self.phase = "night"
        self.record("announce", text=f"第 {self.day} 夜，天黑請閉眼。")
        wolves = self.alive_role("werewolf")
        targets = [p for p in self.alive() if not self.is_wolf(p)]

        self.phase = "wolf_chat"
        for w in wolves:
            a = self.ask(w, "wolf_chat", {"WOLF_CHAT": spec(text=True)})
            self.record("wolf_chat", actor=w, text=a["text"], visible_to=wolves, reason=a["reason"])
        self.phase = "wolf_kill"
        votes = []
        for w in wolves:
            a = self.ask(w, "wolf_kill", {"KILL": spec(targets=targets)})
            votes.append(a["target"])
            self.record("kill_vote", actor=w, target=a["target"], visible_to=wolves, reason=a["reason"])
        counts = Counter(votes)
        top = max(counts.values())
        victim = next(v for v in votes if counts[v] == top)  # 平票時取最早投的
        self.record("kill_decided", target=victim, visible_to=wolves)

        self.phase = "seer_check"
        for s in self.alive_role("seer"):
            a = self.ask(s, "seer_check", {"CHECK": spec(targets=[p for p in self.alive() if p != s])})
            result = "狼人" if self.is_wolf(a["target"]) else "好人"
            self.checks[a["target"]] = result
            self.record("check_result", actor=s, target=a["target"], text=result, visible_to=[s], reason=a["reason"])

        self.phase = "witch"
        saved, poisoned = False, None
        for w in self.alive_role("witch"):
            self.record("private", actor=w, text=f"[私密] 今晚被狼人擊殺的是 {victim}", visible_to=[w])
            acts = {"PASS": spec()}
            if self.potions["save"]:
                acts["SAVE"] = spec()
            if self.potions["poison"]:
                acts["POISON"] = spec(targets=[p for p in self.alive() if p != w])
            a = self.ask(w, "witch", acts)
            if a["action"] == "SAVE":
                saved, self.potions["save"] = True, False
                msg = f"[私密] 你使用解藥救了 {victim}"
            elif a["action"] == "POISON":
                poisoned, self.potions["poison"] = a["target"], False
                msg = f"[私密] 你對 {poisoned} 使用了毒藥"
            else:
                msg = "[私密] 你今晚沒有用藥"
            self.record("private", actor=w, target=a["target"], text=msg, visible_to=[w], reason=a["reason"])

        deaths = {}
        if not saved:
            deaths[victim] = "killed"
        if poisoned:
            deaths[poisoned] = "poisoned"  # 被毒優先：獵人被毒不能開槍
        return list(deaths.items())

    def kill(self, deaths, last_words):
        """先讓所有人出局，再處理遺言與獵人開槍。"""
        for pid, _ in deaths:
            self.players[pid].alive = False
        for pid, cause in deaths:
            if last_words:
                self.phase = "last_words"
                a = self.ask(pid, "last_words", {"LAST_WORDS": spec(text=True)})
                self.record("last_words", actor=pid, text=a["text"], reason=a["reason"])
            if self.players[pid].role == "hunter" and cause != "poisoned":
                self.phase = "hunter_shoot"
                a = self.ask(pid, "hunter_shoot", {"SHOOT": spec(targets=self.alive()), "PASS": spec()})
                if a["action"] == "SHOOT":
                    self.players[a["target"]].alive = False
                    self.record("shoot", actor=pid, target=a["target"], reason=a["reason"])
                else:
                    self.record("announce", text=f"獵人 {pid} 沒有開槍。", reason=a["reason"])

    def dawn(self, deaths):
        self.phase = "dawn"
        dead = sorted({pid for pid, _ in deaths}, key=lambda x: int(x[1:]))
        self.record("announce", text=f"天亮了。昨晚死亡的是：{'、'.join(dead)}。" if dead else "天亮了。昨晚是平安夜。")
        self.kill(deaths, last_words=(self.day == 1))

    def daytime(self):
        self.phase = "speak"
        alive = self.alive()
        start = self.rng.randrange(len(alive))
        order = alive[start:] + alive[:start]
        self.record("announce", text=f"從 {order[0]} 開始依序發言。")
        for pid in order:
            a = self.ask(pid, "speak", {"SPEAK": spec(text=True)})
            self.record("speak", actor=pid, text=a["text"], reason=a["reason"])

        self.phase = "vote"
        tally = Counter()
        for pid in alive:
            a = self.ask(pid, "vote", {"VOTE": spec(targets=[p for p in alive if p != pid]), "ABSTAIN": spec()})
            self.record("vote", actor=pid, target=a["target"], reason=a["reason"])
            if a["target"]:
                tally[a["target"]] += 1
        if not tally:
            self.record("announce", text="所有人都棄票，今天無人出局。")
            return
        ranked = tally.most_common()
        summary = "、".join(f"{p} {n} 票" for p, n in ranked)
        if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            self.record("announce", text=f"計票：{summary}。平票，今天無人出局。")
            return
        out = ranked[0][0]
        self.record("announce", text=f"計票：{summary}。{out} 被放逐。")
        self.kill([(out, "exiled")], last_words=True)

    def check_win(self):
        wolves = len(self.alive_role("werewolf"))
        good = len(self.alive()) - wolves
        if wolves == 0:
            self.winner = "好人"
        elif wolves >= good:
            self.winner = "狼人"
        return self.winner is not None

    def run(self):
        try:
            return self._run()
        except FatalAgentError as e:
            self.aborted = str(e)
            self.phase = "end"
            self.record("announce", text=f"遊戲中止：{e}")
            return None

    def _run(self):
        if self.god and self.verbose:
            print("身分（上帝視角）：" + "、".join(f"{p.pid}={ROLE_ZH[p.role]}" for p in self.players.values()))
            print()
        while self.day < self.max_days:
            self.day += 1
            self.dawn(self.night())
            if self.check_win():
                break
            self.daytime()
            if self.check_win():
                break
        self.phase = "end"
        reveal = "、".join(f"{p.pid}={ROLE_ZH[p.role]}" for p in self.players.values())
        self.record("announce", text=f"遊戲結束，{self.winner or '平手（超過天數上限）'}陣營獲勝！身分公開：{reveal}")
        return self.winner

    def to_json(self):
        usage = Counter()
        for p in self.players.values():
            for k, v in getattr(p.agent, "stats", {}).items():
                usage[k] += v
        return {
            "meta": {**self.meta, "n_players": self.n_players, "personas": self.personas,
                     "llm_usage": {k: round(v, 1) for k, v in usage.items()}},
            "aborted": self.aborted,
            "seed": self.seed,
            "roles": {pid: p.role for pid, p in self.players.items()},
            "winner": self.winner,
            "days": self.day,
            "invalid_actions": self.stats["invalid"],
            "fallbacks": self.stats["fallback"],
            "events": self.log,
        }
