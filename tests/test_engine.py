"""規則引擎與 LLM 串接的自動化測試（只用標準函式庫，不需要 API key）。

執行：python -m unittest discover -s tests -v
"""
import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arena import agents  # noqa: E402
from arena.agents import FatalAgentError, LLMAgent, MockAgent, extract_json  # noqa: E402
from arena.engine import Game  # noqa: E402
from arena.skill_loader import SkillLoader  # noqa: E402

LOADER = SkillLoader(Path(__file__).resolve().parents[1] / "skills")


class ScriptedAgent:
    """依照「階段 → 回應」表行動；沒寫到的階段交給 MockAgent。回應可以是 dict、字串（原始輸出）或例外。"""

    def __init__(self, pid, role, prompt, script=None, seed=0):
        self.pid, self.role = pid, role
        self.script = script or {}
        self.fallback = MockAgent(pid, role, prompt, seed)
        self.seen = []  # 記下每次收到的 observation，用來檢查資訊隔離

    def act(self, obs):
        self.seen.append(obs)
        out = self.script.get(obs["phase"])
        if callable(out):
            out = out(obs)
        if out is None:
            return self.fallback.act(obs)
        if isinstance(out, Exception):
            raise out
        return extract_json(out) if isinstance(out, str) else out


def make_game(scripts=None, n=6, seed=1, max_days=10):
    created = {}

    def factory(pid, role, prompt):
        created[pid] = ScriptedAgent(pid, role, prompt, (scripts or {}).get(role, {}), seed)
        return created[pid]

    g = Game(factory, LOADER, n_players=n, seed=seed, verbose=False, max_days=max_days)
    return g, created


def role_of(g, role):
    return [pid for pid, p in g.players.items() if p.role == role]


class TestRules(unittest.TestCase):
    def test_mock_games_always_finish(self):
        for n in (6, 9):
            for seed in range(30):
                g, _ = make_game(n=n, seed=seed)
                g.run()
                self.assertIsNotNone(g.winner, f"{n} 人局 seed={seed} 沒有分出勝負")
                self.assertEqual(g.stats["invalid"], 0)

    def test_board_composition(self):
        g6, _ = make_game(n=6)
        g9, _ = make_game(n=9)
        self.assertEqual(sorted(p.role for p in g6.players.values()),
                         sorted(["werewolf"] * 2 + ["seer", "witch", "villager", "villager"]))
        self.assertEqual(len(role_of(g9, "werewolf")), 3)
        self.assertEqual(len(role_of(g9, "hunter")), 1)

    def test_win_conditions(self):
        g, _ = make_game()
        for pid in role_of(g, "werewolf"):
            g.players[pid].alive = False
        self.assertTrue(g.check_win())
        self.assertEqual(g.winner, "好人")

        g, _ = make_game()
        good = [pid for pid, p in g.players.items() if p.role != "werewolf"]
        for pid in good[:2]:  # 2 狼 vs 2 好人 → 狼勝
            g.players[pid].alive = False
        self.assertTrue(g.check_win())
        self.assertEqual(g.winner, "狼人")

    def test_witch_save_means_peaceful_night(self):
        g, _ = make_game({"witch": {"witch": {"action": "SAVE"}}})
        g.day = 1
        deaths = g.night()
        self.assertEqual(deaths, [])
        self.assertFalse(g.potions["save"])

    def test_witch_cannot_save_twice(self):
        g, created = make_game({"witch": {"witch": {"action": "SAVE"}}})
        g.day = 1
        g.night()
        g.day = 2
        g.night()  # 第二晚解藥已用完，SAVE 不在可用清單 → 無效 → 重試後由系統代打
        witch = role_of(g, "witch")[0]
        last_actions = created[witch].seen[-1]["actions"]
        self.assertNotIn("SAVE", last_actions)
        self.assertEqual(g.stats["fallback"], 1)

    def test_poisoned_hunter_cannot_shoot(self):
        g, created = make_game(n=9, seed=2)
        hunter = role_of(g, "hunter")[0]
        g.day = 2
        g.kill([(hunter, "poisoned")], last_words=False)
        self.assertFalse(any(ev["type"] == "shoot" for ev in g.log))
        self.assertFalse(any(o["phase"] == "hunter_shoot" for o in created[hunter].seen))

    def test_killed_hunter_can_shoot(self):
        g, _ = make_game(n=9, seed=2)
        hunter = role_of(g, "hunter")[0]
        wolf = role_of(g, "werewolf")[0]
        g.players[hunter].agent.script = {"hunter_shoot": {"action": "SHOOT", "target": wolf}}
        g.day = 2
        g.kill([(hunter, "killed")], last_words=False)
        self.assertFalse(g.players[wolf].alive)

    def test_tie_vote_exiles_nobody(self):
        g, _ = make_game()
        alive = g.alive()
        a, b, *others = alive
        plan = {a: b, b: a, others[0]: a, others[1]: a, others[2]: b, others[3]: b}  # a、b 各 3 票
        for pid, target in plan.items():
            g.players[pid].agent.script = {"vote": {"action": "VOTE", "target": target}}
        g.day = 1
        g.daytime()
        self.assertEqual(len(g.alive()), 6)
        self.assertTrue(any("平票" in (ev["text"] or "") for ev in g.log))


class TestInformationIsolation(unittest.TestCase):
    def test_villagers_never_see_wolf_chat_or_reasons(self):
        g, created = make_game(seed=5)
        g.run()
        for pid in role_of(g, "villager"):
            for obs in created[pid].seen:
                for ev in obs["events"]:
                    self.assertNotIn(ev["type"], ("wolf_chat", "kill_vote", "kill_decided", "check_result", "invalid"))
                    self.assertNotIn("reason", ev)
                self.assertNotIn("狼隊頻道", obs["text"])
                self.assertEqual(obs["teammates"], [])

    def test_seer_result_private(self):
        g, created = make_game(seed=5)
        g.run()
        seer = role_of(g, "seer")[0]
        others = [pid for pid in g.players if pid != seer]
        for pid in others:
            for obs in created[pid].seen:
                self.assertFalse(any(ev["type"] == "check_result" for ev in obs["events"]))
                self.assertEqual(obs["checks"], {})


class TestInvalidOutputs(unittest.TestCase):
    def test_retry_then_success(self):
        calls = {"n": 0}

        def flaky(obs):
            calls["n"] += 1
            if calls["n"] == 1:
                return "我想投 P1"  # 沒有 JSON
            if calls["n"] == 2:
                return {"action": "VOTE", "target": "P99"}  # 不合法目標
            return {"action": "ABSTAIN", "reason": "第三次才對"}

        g, created = make_game({"villager": {"vote": flaky}})
        pid = role_of(g, "villager")[0]
        g.players[pid].agent.script = {"vote": flaky}
        act = g.ask(pid, "vote", {"VOTE": {"targets": ["P1"], "text": False}, "ABSTAIN": {"targets": None, "text": False}})
        self.assertEqual(act["action"], "ABSTAIN")
        self.assertEqual(g.stats["invalid"], 2)
        self.assertEqual(g.stats["fallback"], 0)
        # 第二次呼叫時，agent 收到上一次的錯誤訊息
        self.assertIn("你上一次的輸出無效", created[pid].seen[1]["text"])
        self.assertEqual(sum(ev["type"] == "invalid" for ev in g.log), 2)

    def test_three_failures_fall_back_to_random_legal(self):
        g, _ = make_game()
        pid = "P1"
        g.players[pid].agent.script = {"vote": RuntimeError("API 503")}
        acts = {"VOTE": {"targets": ["P2", "P3"], "text": False}, "ABSTAIN": {"targets": None, "text": False}}
        act = g.ask(pid, "vote", acts)
        self.assertIn(act["action"], acts)
        if act["action"] == "VOTE":
            self.assertIn(act["target"], ["P2", "P3"])
        self.assertEqual(g.stats["fallback"], 1)

    def test_fatal_error_aborts_game(self):
        g, _ = make_game({"werewolf": {"wolf_chat": FatalAgentError("沒有 key")}})
        self.assertIsNone(g.run())
        self.assertIn("沒有 key", g.aborted)
        self.assertEqual(g.to_json()["aborted"], g.aborted)

    def test_validate_normalizes(self):
        g, _ = make_game()
        out = g.validate({"action": "vote(P2)", "target": " p2 ", "text": "x" * 500},
                         {"VOTE": {"targets": ["P2"], "text": False}})
        self.assertEqual(out["action"], "VOTE")
        self.assertEqual(out["target"], "P2")
        with self.assertRaises(Exception):
            g.validate({"action": "SPEAK", "text": "  "}, {"SPEAK": {"targets": None, "text": True}})


class TestExtractJson(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(extract_json('{"action": "PASS"}')["action"], "PASS")
        self.assertEqual(extract_json('```json\n{"action": "PASS"}\n```')["action"], "PASS")
        self.assertEqual(extract_json('好的：{"action": "VOTE", "target": "P3"} 以上')["target"], "P3")
        self.assertEqual(extract_json('[{"action": "PASS"}]')["action"], "PASS")
        with self.assertRaises(ValueError):
            extract_json("我不知道")
        with self.assertRaises(ValueError):
            extract_json('{"action": "PASS",}')


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, body):
    return urllib.error.HTTPError("url", code, "err", {}, io.BytesIO(body.encode()))


class TestGeminiClient(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"})
        self.env.start()
        agents.LIMITER = agents.RateLimiter(None)

    def tearDown(self):
        self.env.stop()

    def gemini_body(self, text, thought=None):
        parts = ([{"text": thought, "thought": True}] if thought else []) + [{"text": text}]
        return json.dumps({"candidates": [{"content": {"parts": parts}}],
                           "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20}}).encode()

    def test_parses_and_skips_thought_parts(self):
        body = self.gemini_body('{"action": "PASS", "reason": "ok"}', thought="先想一下")
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(body)) as m:
            agent = LLMAgent("P1", "villager", "sys", "gemini")
            out = agent.act({"system": "sys", "text": "hi"})
        self.assertEqual(out["action"], "PASS")
        self.assertEqual(agent.stats["tokens"], 120)
        req = m.call_args[0][0]
        self.assertIn("gemini-3.8-flash", req.full_url)
        self.assertEqual(req.headers["X-goog-api-key"], "test-key")

    def test_retries_on_429_then_succeeds(self):
        body = self.gemini_body('{"action": "PASS"}')
        err = http_error(429, '{"error": {"details": [{"retryDelay": "0s"}]}}')
        with mock.patch("urllib.request.urlopen", side_effect=[err, FakeResponse(body)]), \
                mock.patch("time.sleep") as sleep, mock.patch("builtins.print"):
            text, _ = agents.call_llm("gemini", "m", "s", "u")
        self.assertIn("PASS", text)
        sleep.assert_called()

    def test_daily_quota_is_fatal(self):
        err = http_error(429, '{"error": {"message": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}}')
        with mock.patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(FatalAgentError):
                agents.call_llm("gemini", "m", "s", "u")

    def test_bad_model_name_is_fatal(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(404, "model not found")):
            with self.assertRaises(FatalAgentError):
                agents.call_llm("gemini", "nope", "s", "u")

    def test_missing_key_is_fatal(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(FatalAgentError):
                agents.call_llm("gemini", "m", "s", "u")

    def test_blocked_response_is_retryable_error(self):
        body = json.dumps({"promptFeedback": {"blockReason": "SAFETY"}}).encode()
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(body)):
            with self.assertRaises(RuntimeError):
                agents.call_llm("gemini", "m", "s", "u")


class TestModalClient(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"MODAL_LLM_KEY": "k", "MODAL_LLM_URL": "https://x.modal.run/"})
        self.env.start()
        agents.LIMITER = agents.RateLimiter(None)

    def tearDown(self):
        self.env.stop()

    def test_openai_compatible_call(self):
        body = json.dumps({"choices": [{"message": {"content": '{"action": "PASS"}'}}],
                           "usage": {"total_tokens": 50}}).encode()
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(body)) as m:
            agent = LLMAgent("P1", "villager", "sys", "modal")
            out = agent.act({"system": "sys", "text": "hi"})
        self.assertEqual(out["action"], "PASS")
        req = m.call_args[0][0]
        self.assertEqual(req.full_url, "https://x.modal.run/v1/chat/completions")
        self.assertEqual(req.headers["Authorization"], "Bearer k")
        self.assertEqual(json.loads(req.data)["model"], "Qwen/Qwen3-30B-A3B-Instruct-2507-FP8")

    def test_missing_url_is_fatal(self):
        with mock.patch.dict(os.environ, {"MODAL_LLM_URL": ""}):
            with self.assertRaises(FatalAgentError):
                agents.call_llm("modal", "m", "s", "u")

    def test_wrong_key_is_fatal(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(401, "unauthorized")):
            with self.assertRaises(FatalAgentError):
                agents.call_llm("modal", "m", "s", "u")


class TestWebPlay(unittest.TestCase):
    """真人對戰伺服器：真人座位透過佇列收指令，只看得到自己該看的資訊，整局能跑完。"""

    def test_full_game_through_session(self):
        import tempfile
        import time
        import play_server
        with tempfile.TemporaryDirectory() as tmp:
            args = mock.Mock(provider="modal", model=None, rpm=None, skills="skills_v2", log_dir=tmp)
            s = play_server.Session({"players": 6, "seat": "P3", "opponents": "mock"}, args)
            deadline = time.monotonic() + 20
            while s.status != "ended" and time.monotonic() < deadline:
                st = s.state()
                p = st.get("pending")
                if p and s.answers.empty():
                    name, spec = next(iter(p["actions"].items()))
                    s.answers.put({"action": name, "target": spec["targets"][0] if spec["targets"] else None,
                                   "text": "我是好人" if spec["text"] else ""})
                time.sleep(0.01)
            st = s.state()
            self.assertEqual(st["status"], "ended")
            self.assertIn(st["winner"], ("好人", "狼人", None))
            self.assertTrue(all(e["visible_to"] == "all" or "P3" in e["visible_to"] for e in st["events"]))
            self.assertTrue(all("reason" not in e for e in st["events"]))
            self.assertTrue(st["log_file"] and Path(st["log_file"]).exists())


if __name__ == "__main__":
    unittest.main()
