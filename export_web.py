"""把 logs/ 的對局紀錄整理成網頁用的資料：docs/data/index.json + docs/data/games/*.json。

  python export_web.py                 # 匯出 logs/ 裡所有 LLM 對局（不含 Mock）
  python export_web.py --mock-limit 5  # 每組 Mock 對局也匯出最多 5 局
  python export_web.py --logs logs --logs sample

匯出後用瀏覽器打開網頁（需要本機伺服器，因為瀏覽器不允許 file:// 讀 JSON）：
  python -m http.server 8000 --directory docs   →  http://localhost:8000
推上 GitHub 後，在 Settings → Pages 選 main 分支的 /docs 資料夾，就有公開連結。
"""
import argparse
import json
import shutil
from collections import defaultdict
from pathlib import Path


def summarize(name, data):
    meta = data.get("meta") or {}
    return {
        "file": name,
        "label": meta.get("label") or "未標記",
        "agents": meta.get("agents") or "mock",
        "model": meta.get("model") or "mock",
        "skills": meta.get("skills") or "skills",
        "n_players": meta.get("n_players") or len(data.get("roles", {})),
        "seed": data.get("seed"),
        "winner": data.get("winner"),
        "days": data.get("days"),
        "invalid": data.get("invalid_actions", 0),
        "fallbacks": data.get("fallbacks", 0),
        "aborted": data.get("aborted"),
        "usage": meta.get("llm_usage") or {},
        "seconds": meta.get("seconds"),
        "started_at": meta.get("started_at"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", action="append", default=None, help="紀錄資料夾，可以給多個（預設 logs）")
    ap.add_argument("--out", default="docs/data")
    ap.add_argument("--mock-limit", type=int, default=0, help="每組 Mock 對局最多匯出幾局（預設 0：不匯出）")
    ap.add_argument("--keep-aborted", action="store_true", help="也匯出中止的對局")
    ap.add_argument("--include-legacy", action="store_true", help="也匯出舊版、沒有 meta 的紀錄")
    args = ap.parse_args()

    out = Path(args.out)
    games_dir = out / "games"
    if games_dir.exists():
        shutil.rmtree(games_dir)
    games_dir.mkdir(parents=True)

    index, mock_count = [], defaultdict(int)
    for folder in args.logs or ["logs"]:
        for path in sorted(Path(folder).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                print(f"略過（不是合法 JSON）：{path}")
                continue
            if not isinstance(data, dict) or "events" not in data:
                continue
            if "meta" not in data and not args.include_legacy:
                continue  # 舊版程式產生、沒有 meta 的紀錄
            s = summarize(path.name, data)
            if s["aborted"] and not args.keep_aborted:
                continue
            if s["agents"] == "mock":
                mock_count[s["label"]] += 1
                if mock_count[s["label"]] > args.mock_limit:
                    continue
            shutil.copy(path, games_dir / path.name)
            index.append(s)

    index.sort(key=lambda s: (s["agents"] == "mock", s["label"], s["seed"] or 0))
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    labels = defaultdict(int)
    for s in index:
        labels[s["label"]] += 1
    print(f"匯出 {len(index)} 局到 {out}：" + "、".join(f"{k} {v} 局" for k, v in labels.items()))


if __name__ == "__main__":
    main()
