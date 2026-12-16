"""終端機跑一局（或很多局）AI 狼人殺。

範例：
  python main.py --god                      # 用 Mock agent 跑一局，顯示上帝視角
  python main.py --agents llm --god         # 用 Gemini（預設 gemini-3.8-flash）跑一局
  python main.py --human P3                 # 你自己當 P3 跟 AI 玩
  python main.py --games 20                 # 批次跑 20 局，統計勝率
  python main.py --agents llm --games 5 --skills skills_v2 --label v2   # 做 prompt 實驗
  python main.py --players 9 --persona P1=aggressive --persona P2=cautious
"""
import argparse
import json
import os
import re
import time
from collections import Counter
from pathlib import Path

from arena import agents as agents_mod
from arena.agents import DEFAULT_MODELS, HumanAgent, LLMAgent, MockAgent
from arena.engine import Game
from arena.skill_loader import SkillLoader


def load_dotenv(path=".env"):
    """讀 .env（KEY=VALUE 一行一個）。已經在環境變數裡的值不會被覆蓋。"""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main():
    ap = argparse.ArgumentParser(description="Werewolf Arena：讓 AI Agent 自己玩狼人殺")
    ap.add_argument("--agents", choices=["mock", "llm"], default="mock")
    ap.add_argument("--provider", choices=["gemini", "anthropic", "openai", "modal"], default="gemini",
                    help="modal = 自己在 Modal GPU 上架的 Qwen3（見 modal_qwen.py）")
    ap.add_argument("--model", default=None, help="預設見 arena/agents.py 的 DEFAULT_MODELS")
    ap.add_argument("--rpm", type=float, default=None,
                    help="每分鐘最多呼叫幾次 API（免費方案有上限）；LLM 模式預設 10（modal 預設不限），0 代表不限")
    ap.add_argument("--players", type=int, choices=[6, 9], default=6)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--god", action="store_true", help="顯示上帝視角（身分、私密行動、agent 的想法）")
    ap.add_argument("--human", default=None, help="讓真人扮演某個座位，例如 P3")
    ap.add_argument("--persona", action="append", default=[], help="例如 P1=aggressive")
    ap.add_argument("--games", type=int, default=1, help="批次跑幾局（>1 時只印統計）")
    ap.add_argument("--skills", default="skills")
    ap.add_argument("--label", default=None, help="這批對局的實驗名稱，例如 v1、v2（統計頁用它分組）")
    ap.add_argument("--log-dir", default="logs")
    args = ap.parse_args()

    load_dotenv()
    if args.agents == "llm":
        default_rpm = 0 if args.provider == "modal" else 10
        rpm = default_rpm if args.rpm is None else args.rpm
        agents_mod.LIMITER = agents_mod.RateLimiter(rpm or None)
        if args.provider == "modal":
            try:
                agents_mod.wait_for_modal()
            except agents_mod.FatalAgentError as e:
                print(f"⛔ {e}")
                return
    model = (args.model or DEFAULT_MODELS[args.provider]) if args.agents == "llm" else "mock"
    label = args.label or f"{model}·{Path(args.skills).name}"
    meta = {"label": label, "agents": args.agents, "provider": args.provider if args.agents == "llm" else None,
            "model": model, "skills": Path(args.skills).name, "human": args.human}

    loader = SkillLoader(args.skills)
    personas = dict(p.split("=", 1) for p in args.persona)
    Path(args.log_dir).mkdir(exist_ok=True)
    results, invalid, fallbacks, days = Counter(), 0, 0, 0

    for g in range(args.games):
        seed = (args.seed if args.seed is not None else 1000) + g

        def factory(pid, role, prompt, seed=seed):
            if args.human and pid == args.human.upper():
                return HumanAgent(pid, role, prompt)
            if args.agents == "llm":
                return LLMAgent(pid, role, prompt, args.provider, args.model)
            return MockAgent(pid, role, prompt, seed)

        t0 = time.monotonic()
        game = Game(factory, loader, n_players=args.players, seed=seed, personas=personas,
                    god=args.god, verbose=(args.games == 1),
                    meta={**meta, "started_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        winner = game.run()
        data = game.to_json()
        data["meta"]["seconds"] = round(time.monotonic() - t0, 1)
        stem = f"game_{seed}" if args.agents == "mock" and not args.label else f"game_{label}_{seed}"
        stem = re.sub(r"[^\w.-]", "_", stem)   # 模型名稱像 Qwen/Qwen2-7B 有斜線，不能直接當檔名
        path = Path(args.log_dir) / f"{stem}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

        if game.aborted:
            print(f"\n⛔ 第 {g + 1} 局中止：{game.aborted}\n（未完成的紀錄已存到 {path}，不列入統計）")
            break
        results[winner or "平手"] += 1
        invalid += data["invalid_actions"]
        fallbacks += data["fallbacks"]
        days += data["days"]
        if args.games == 1:
            print(f"\n紀錄已存到 {path}")
        elif args.agents == "llm":
            print(f"第 {g + 1}/{args.games} 局：{winner or '平手'}勝，{data['days']} 天，"
                  f"無效輸出 {data['invalid_actions']} 次，{data['meta']['seconds']:.0f} 秒")

    n = sum(results.values())
    if args.games > 1 and n:
        print(f"[{label}] 跑了 {n} 局：" + "、".join(f"{k}勝 {v} 局（{v / n:.0%}）" for k, v in results.items())
              + f"；平均 {days / n:.1f} 天，無效輸出共 {invalid} 次，系統代打 {fallbacks} 次")


if __name__ == "__main__":
    main()
