"""終端機跑一局（或很多局）AI 狼人殺。

範例：
  python main.py --god                      # 用 Mock agent 跑一局，顯示上帝視角
  python main.py --agents llm --provider gemini --god
  python main.py --human P3                 # 你自己當 P3 跟 AI 玩
  python main.py --games 20                 # 批次跑 20 局，統計勝率
  python main.py --players 9 --persona P1=aggressive --persona P2=cautious
"""
import argparse
import json
from collections import Counter
from pathlib import Path

from arena.agents import HumanAgent, LLMAgent, MockAgent
from arena.engine import Game
from arena.skill_loader import SkillLoader


def main():
    ap = argparse.ArgumentParser(description="Werewolf Arena：讓 AI Agent 自己玩狼人殺")
    ap.add_argument("--agents", choices=["mock", "llm"], default="mock")
    ap.add_argument("--provider", choices=["gemini", "anthropic", "openai"], default="gemini")
    ap.add_argument("--model", default=None)
    ap.add_argument("--players", type=int, choices=[6, 9], default=6)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--god", action="store_true", help="顯示上帝視角（身分、私密行動、agent 的想法）")
    ap.add_argument("--human", default=None, help="讓真人扮演某個座位，例如 P3")
    ap.add_argument("--persona", action="append", default=[], help="例如 P1=aggressive")
    ap.add_argument("--games", type=int, default=1, help="批次跑幾局（>1 時只印統計）")
    ap.add_argument("--skills", default="skills")
    ap.add_argument("--log-dir", default="logs")
    args = ap.parse_args()

    loader = SkillLoader(args.skills)
    personas = dict(p.split("=", 1) for p in args.persona)
    Path(args.log_dir).mkdir(exist_ok=True)
    results = Counter()

    for g in range(args.games):
        seed = (args.seed if args.seed is not None else 1000) + g

        def factory(pid, role, prompt, seed=seed):
            if args.human and pid == args.human.upper():
                return HumanAgent(pid, role, prompt)
            if args.agents == "llm":
                return LLMAgent(pid, role, prompt, args.provider, args.model)
            return MockAgent(pid, role, prompt, seed)

        game = Game(factory, loader, n_players=args.players, seed=seed, personas=personas,
                    god=args.god, verbose=(args.games == 1))
        winner = game.run()
        results[winner or "平手"] += 1
        path = Path(args.log_dir) / f"game_{seed}.json"
        path.write_text(json.dumps(game.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
        if args.games == 1:
            print(f"\n紀錄已存到 {path}")

    if args.games > 1:
        print(f"跑了 {args.games} 局：" + "、".join(f"{k}勝 {v} 局（{v / args.games:.0%}）" for k, v in results.items()))


if __name__ == "__main__":
    main()
