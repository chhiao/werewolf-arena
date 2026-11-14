"""玩家 Agent。每種 agent 只需要實作 act(obs) -> dict（JSON 指令）。

- MockAgent：規則式假玩家，不用 API key，用來測試規則引擎、跑通整局。
- LLMAgent：真的呼叫 LLM（Gemini / Claude / OpenAI），system prompt = skill.md 組出來的內容。
- HumanAgent：真人從終端機下指令，和 AI 用同一套指令格式。
"""
import json
import os
import random
import re
import urllib.request

CLAIM = re.compile(r"查驗 ?(P\d+) ?是狼人")


# ---------------------------------------------------------------- Mock
class MockAgent:
    def __init__(self, pid, role, prompt, seed=None):
        self.pid, self.role = pid, role
        self.rng = random.Random(f"{seed}-{pid}")

    def _claims(self, obs):
        """從公開發言中找出「我是預言家，查驗 Px 是狼人」→ [(宣稱者, 被查殺者)]"""
        out = []
        for ev in obs["events"]:
            if ev["type"] in ("speak", "last_words") and ev["text"]:
                m = CLAIM.search(ev["text"])
                if m:
                    out.append((ev["actor"], m.group(1)))
        return out

    def act(self, obs):
        acts, alive, pid = obs["actions"], obs["alive"], self.pid
        mates = set(obs["teammates"])
        claims = [(c, t) for c, t in self._claims(obs) if t in alive]
        accused = claims[-1][1] if claims else None
        claimer = claims[-1][0] if claims else None
        pick = self.rng.choice

        def targets(name):
            return acts[name]["targets"]

        if "WOLF_CHAT" in acts:
            cands = [p for p in alive if p not in mates and p != pid]
            t = claimer if claimer in cands else pick(cands)
            return {"action": "WOLF_CHAT", "text": f"今晚刀 {t} 吧", "reason": "先除掉有威脅的人"}
        if "KILL" in acts:
            t = claimer if claimer in targets("KILL") else pick(targets("KILL"))
            return {"action": "KILL", "target": t, "reason": "預言家威脅最大" if t == claimer else "隨機選一個好人"}
        if "CHECK" in acts:
            unchecked = [p for p in targets("CHECK") if p not in obs["checks"]] or targets("CHECK")
            return {"action": "CHECK", "target": pick(unchecked), "reason": "查還沒驗過的人"}
        if "SAVE" in acts and obs["day"] == 1:
            return {"action": "SAVE", "reason": "第一晚先救人"}
        if "POISON" in acts and accused in targets("POISON"):
            return {"action": "POISON", "target": accused, "reason": f"{claimer} 查殺了 {accused}"}
        if "PASS" in acts and "SHOOT" not in acts:
            return {"action": "PASS", "reason": "資訊不足，先留藥"}
        if "SHOOT" in acts:
            if accused in targets("SHOOT"):
                return {"action": "SHOOT", "target": accused, "reason": "帶走被查殺的人"}
            return {"action": "PASS", "reason": "沒把握，不開槍"}

        found_wolves = [p for p, r in obs["checks"].items() if r == "狼人" and p in alive]
        if "SPEAK" in acts or "LAST_WORDS" in acts:
            name = "SPEAK" if "SPEAK" in acts else "LAST_WORDS"
            if self.role == "seer" and found_wolves:
                text = f"我是預言家，查驗 {found_wolves[0]} 是狼人，大家投他。"
            elif self.role == "seer" and obs["checks"]:
                p, r = next(iter(obs["checks"].items()))
                text = f"我是預言家，查驗 {p} 是{r}。"
            elif self.role == "werewolf" and claimer and (accused in mates or accused == pid):
                text = f"{claimer} 是假預言家，我是好人，大家別被騙。"
            elif self.role == "werewolf":
                text = f"我是好人，我覺得 {pick([p for p in alive if p not in mates and p != pid])} 有點可疑。"
            elif accused and accused != pid:
                text = f"我相信 {claimer} 的查驗，今天投 {accused}。"
            elif accused == pid:
                text = f"我是好人，{claimer} 在亂查。"
            else:
                text = "目前資訊不多，先聽大家怎麼說。"
            return {"action": name, "text": text, "reason": "依照目前資訊發言"}

        if "VOTE" in acts:
            vt = targets("VOTE")
            if self.role == "werewolf":
                good = [p for p in vt if p not in mates]
                t = claimer if claimer in good else (pick(good) if good else pick(vt))
            elif self.role == "seer" and any(p in vt for p in found_wolves):
                t = next(p for p in found_wolves if p in vt)
            elif accused in vt:
                t = accused
            else:
                t = pick(vt)
            return {"action": "VOTE", "target": t, "reason": "依照目前資訊投票"}
        return {"action": next(iter(acts)), "reason": "預設"}


# ---------------------------------------------------------------- LLM
DEFAULT_MODELS = {"gemini": "gemini-2.5-flash", "anthropic": "claude-haiku-5-5", "openai": "gpt-4o-mini"}


def _post(url, headers, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def call_llm(provider, model, system, user):
    if provider == "gemini":
        r = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                  {"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                  {"system_instruction": {"parts": [{"text": system}]},
                   "contents": [{"role": "user", "parts": [{"text": user}]}],
                   "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}})
        return r["candidates"][0]["content"]["parts"][0]["text"]
    if provider == "anthropic":
        r = _post("https://api.anthropic.com/v1/messages",
                  {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                  {"model": model, "max_tokens": 800, "system": system,
                   "messages": [{"role": "user", "content": user}]})
        return r["content"][0]["text"]
    if provider == "openai":
        r = _post("https://api.openai.com/v1/chat/completions",
                  {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                  {"model": model, "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        return r["choices"][0]["message"]["content"]
    raise ValueError(f"不支援的 provider：{provider}")


def extract_json(raw):
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"找不到 JSON：{raw[:80]}")
    return json.loads(raw[start:end + 1])


class LLMAgent:
    def __init__(self, pid, role, prompt, provider="gemini", model=None):
        self.pid, self.role = pid, role
        self.provider = provider
        self.model = model or DEFAULT_MODELS[provider]

    def act(self, obs):
        return extract_json(call_llm(self.provider, self.model, obs["system"], obs["text"]))


# ---------------------------------------------------------------- Human
class HumanAgent:
    def __init__(self, pid, role, prompt):
        self.pid, self.role = pid, role

    def act(self, obs):
        print("\n" + "=" * 60 + "\n" + obs["text"] + "\n" + "=" * 60)
        line = input(f"{self.pid} 請輸入指令（例如 VOTE P3、SPEAK 我是好人、PASS）：").strip()
        name, _, rest = line.partition(" ")
        name = name.upper()
        s = obs["actions"].get(name, {"targets": None, "text": False})
        return {"action": name,
                "target": rest.strip().upper() if s["targets"] is not None else None,
                "text": rest.strip() if s["text"] else "",
                "reason": "真人玩家"}
