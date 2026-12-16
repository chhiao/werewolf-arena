"""玩家 Agent。每種 agent 只需要實作 act(obs) -> dict（JSON 指令）。

- MockAgent：規則式假玩家，不用 API key，用來測試規則引擎、跑通整局。
- LLMAgent：真的呼叫 LLM（Gemini / Claude / OpenAI），system prompt = skill.md 組出來的內容。
- HumanAgent：真人從終端機下指令，和 AI 用同一套指令格式。
"""
import json
import os
import random
import re
import time
import urllib.error
import urllib.request

SEER_CLAIM = re.compile(r"我是預言家")
CHECK_CLAIM = re.compile(r"(P\d+) ?是(狼人|好人)")


# ---------------------------------------------------------------- Mock
class MockAgent:
    """規則式假玩家：不聰明，但會照基本邏輯行動，讓引擎能在沒有 API key 時跑完整局。"""

    def __init__(self, pid, role, prompt, seed=None):
        self.pid, self.role = pid, role
        self.rng = random.Random(f"{seed}-{pid}")

    def _claims(self, obs):
        """從公開發言找出跳預言家的人和他報的查驗 → (最後一位跳預言家的人, {pid: 狼人/好人})"""
        claimer, results = None, {}
        for ev in obs["events"]:
            if ev["type"] in ("speak", "last_words") and ev["text"] and SEER_CLAIM.search(ev["text"]):
                claimer = ev["actor"]
                results = dict(CHECK_CLAIM.findall(ev["text"]))
        return claimer, results

    def act(self, obs):
        acts, alive, pid = obs["actions"], obs["alive"], self.pid
        mates = set(obs["teammates"])
        claimer, claimed = self._claims(obs)
        # 攻擊跳預言家的人 → 好人會懷疑他（狼人比較有動機抹黑真預言家）
        hostile = {ev["actor"] for ev in obs["events"]
                   if claimer and ev["type"] == "speak" and ev["actor"] != claimer and claimer in (ev["text"] or "")
                   and ("可疑" in ev["text"] or "假" in ev["text"])}
        accused = next((p for p, r in claimed.items() if r == "狼人" and p in alive), None)
        cleared = {p for p, r in claimed.items() if r == "好人"} | ({claimer} if claimer else set())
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
            if self.role == "seer" and obs["checks"]:
                report = "、".join(f"{p} 是{r}" for p, r in obs["checks"].items())
                text = f"我是預言家，查驗結果：{report}。" + (f"大家投 {found_wolves[0]}。" if found_wolves else "")
            elif self.role == "werewolf" and claimer and (accused in mates or accused == pid):
                text = f"{claimer} 是假的，我是好人，大家別被騙。"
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
                unknown = [p for p in vt if p not in cleared and p not in obs["checks"]]
                suspects = [p for p in unknown if p in hostile]
                t = pick(suspects or unknown or vt)
            return {"action": "VOTE", "target": t, "reason": "依照目前資訊投票"}
        return {"action": next(iter(acts)), "reason": "預設"}


# ---------------------------------------------------------------- LLM
DEFAULT_MODELS = {"gemini": "gemini-3.8-flash", "anthropic": "claude-haiku-5-5", "openai": "gpt-4o-mini",
                  "modal": "Qwen/Qwen3-30B-A3B-Instruct-2507-FP8"}
KEY_ENV = {"gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY",
           "modal": "MODAL_LLM_KEY"}


def modal_url():
    url = os.environ.get("MODAL_LLM_URL", "").rstrip("/")
    if not url:
        raise FatalAgentError("找不到環境變數 MODAL_LLM_URL，請先 modal deploy modal_qwen.py 並把網址寫進 .env")
    return url


def wait_for_modal(timeout=900):
    """Modal 冷啟動（開 GPU + 載入模型）要幾分鐘，開局前先等伺服器準備好，避免第一個玩家就逾時。"""
    url, key = modal_url(), os.environ.get("MODAL_LLM_KEY", "")
    deadline = time.monotonic() + timeout
    print("⏳ 等待 Modal GPU 伺服器啟動（冷啟動約 2～5 分鐘）…", flush=True)
    while time.monotonic() < deadline:
        req = urllib.request.Request(f"{url}/v1/models", headers={"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                models = [m["id"] for m in json.loads(r.read()).get("data", [])]
                print(f"✅ 伺服器就緒，模型：{', '.join(models)}")
                return models
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise FatalAgentError("Modal 伺服器回 401：MODAL_LLM_KEY 跟 modal secret 裡的 VLLM_API_KEY 不一樣")
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(10)
    raise FatalAgentError(f"等了 {timeout} 秒 Modal 伺服器還沒起來，請到 Modal 網頁看 log")
RETRY_STATUS = {429, 500, 502, 503, 504}


class FatalAgentError(Exception):
    """不能靠「重試同一個動作」解決的錯誤（沒有 key、模型名稱錯、今天的免費額度用完）。
    Game Master 遇到它會中止整局，而不是隨機代打把整局玩完。"""


class RateLimiter:
    """免費方案有每分鐘請求上限（RPM），所有 agent 共用一個計時器，平均分配呼叫間隔。"""

    def __init__(self, rpm=None):
        self.interval = 60.0 / rpm if rpm else 0.0
        self.last = 0.0

    def wait(self):
        delay = self.last + self.interval - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self.last = time.monotonic()


LIMITER = RateLimiter()


def _post(url, headers, body, retries=4, timeout=120):
    """POST JSON；遇到 429 / 5xx 會等一下再重試（尊重伺服器給的 retryDelay）。"""
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        LIMITER.wait()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            if e.code == 429 and ("PerDay" in detail or "per day" in detail.lower()):
                raise FatalAgentError(f"今天的免費額度已用完（429）：{detail[:300]}")
            if e.code in (400, 401, 403, 404):
                raise FatalAgentError(f"API 回傳 {e.code}，請檢查 API key 和模型名稱：{detail[:300]}")
            if e.code not in RETRY_STATUS or attempt == retries:
                raise RuntimeError(f"API 回傳 {e.code}：{detail[:200]}")
            m = re.search(r'"retryDelay":\s*"(\d+)', detail)
            wait = int(m.group(1)) + 1 if m else min(60, 5 * 2 ** attempt)
            print(f"  ⏳ API 回傳 {e.code}，{wait} 秒後重試（第 {attempt + 1} 次）")
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == retries:
                raise RuntimeError(f"連線失敗：{e}")
            time.sleep(5 * 2 ** attempt)


def call_llm(provider, model, system, user):
    """回傳 (模型輸出的文字, 用了多少 token)。"""
    key = os.environ.get(KEY_ENV.get(provider, ""), "")
    if provider in KEY_ENV and not key:
        raise FatalAgentError(f"找不到環境變數 {KEY_ENV[provider]}，請在 .env 或終端機設定")
    if provider == "gemini":
        r = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                  {"x-goog-api-key": key},
                  {"system_instruction": {"parts": [{"text": system}]},
                   "contents": [{"role": "user", "parts": [{"text": user}]}],
                   "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}})
        cands = r.get("candidates") or []
        if not cands:
            raise RuntimeError(f"Gemini 沒有回傳內容（可能被安全過濾）：{json.dumps(r.get('promptFeedback'), ensure_ascii=False)}")
        parts = cands[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text:
            raise RuntimeError(f"Gemini 回傳空白（finishReason={cands[0].get('finishReason')}）")
        usage = r.get("usageMetadata", {})
        return text, usage.get("promptTokenCount", 0) + usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)
    if provider == "anthropic":
        r = _post("https://api.anthropic.com/v1/messages",
                  {"x-api-key": key, "anthropic-version": "2023-06-01"},
                  {"model": model, "max_tokens": 800, "system": system,
                   "messages": [{"role": "user", "content": user}]})
        u = r.get("usage", {})
        return r["content"][0]["text"], u.get("input_tokens", 0) + u.get("output_tokens", 0)
    if provider == "openai":
        r = _post("https://api.openai.com/v1/chat/completions",
                  {"Authorization": f"Bearer {key}"},
                  {"model": model, "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        return r["choices"][0]["message"]["content"], r.get("usage", {}).get("total_tokens", 0)
    if provider == "modal":
        # vLLM 提供 OpenAI 相容 API；response_format=json_object 會用 guided decoding 強制輸出合法 JSON
        r = _post(f"{modal_url()}/v1/chat/completions",
                  {"Authorization": f"Bearer {key}"},
                  {"model": model, "temperature": 0.8, "max_tokens": 800,
                   "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                  timeout=300)
        text = r["choices"][0]["message"]["content"] or ""
        if not text.strip():
            raise RuntimeError(f"模型回傳空白（finish_reason={r['choices'][0].get('finish_reason')}）")
        return text, r.get("usage", {}).get("total_tokens", 0)
    raise FatalAgentError(f"不支援的 provider：{provider}")


def extract_json(raw):
    """從模型輸出中取出 JSON 物件；容忍 ```json 包裝、前後多餘文字、或多包一層 list。"""
    raw = raw.strip()
    try:
        out = json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end == -1:
            raise ValueError(f"找不到 JSON：{raw[:80]}")
        try:
            out = json.loads(raw[start:end + 1])
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON 格式錯誤（{e.msg}）：{raw[:80]}")
    if isinstance(out, list) and out and isinstance(out[0], dict):
        out = out[0]
    return out


class LLMAgent:
    def __init__(self, pid, role, prompt, provider="gemini", model=None):
        self.pid, self.role = pid, role
        self.provider = provider
        self.model = model or DEFAULT_MODELS[provider]
        self.stats = {"calls": 0, "tokens": 0, "seconds": 0.0}
        self.last_raw = None

    def act(self, obs):
        t0 = time.monotonic()
        raw, tokens = call_llm(self.provider, self.model, obs["system"], obs["text"])
        self.stats["calls"] += 1
        self.stats["tokens"] += tokens
        self.stats["seconds"] += time.monotonic() - t0
        self.last_raw = raw
        return extract_json(raw)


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
