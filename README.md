# Werewolf Arena：讓 AI Agent 自己玩狼人殺

規則由程式（Game Master）管，決策由 Agent 做；每個角色的行為和可用指令都寫在 `skills/` 的 Markdown 裡。

只需要 Python 3.10 以上，不用安裝任何套件。

## 快速開始

```bash
python main.py --god                 # Mock agent 跑一局，顯示上帝視角
python main.py --games 50            # 批次跑 50 局，統計勝率
python main.py --human P3            # 你自己當 P3 和 AI 一起玩
python main.py --players 9 --god     # 9 人局（含獵人）
```

每局的完整紀錄（含每位 agent 私下的 reason）會存在 `logs/game_<seed>.json`。

## 接上真的 LLM

```bash
export GEMINI_API_KEY=...            # 或 ANTHROPIC_API_KEY / OPENAI_API_KEY
python main.py --agents llm --provider gemini --god
python main.py --agents llm --provider anthropic --model <模型名稱> --god
```

預設模型寫在 `arena/agents.py` 的 `DEFAULT_MODELS`，可以用 `--model` 換掉。

## 專案結構

```
skills/
├── common/SKILL.md     共用規則、發言規範、JSON 輸出格式
├── roles/*.md          各角色的目標、可用指令、策略、禁止事項
└── personas/*.md       （選用）個性，用 --persona P1=aggressive 套用
arena/
├── skill_loader.py     角色設定載入器：共用 + 角色 + 個性 → system prompt
├── engine.py           Game Master：日夜流程、資訊隔離、指令驗證、勝負判定
└── agents.py           MockAgent（規則式）/ LLMAgent / HumanAgent
main.py                 終端機入口
```

## 指令

| 指令 | 誰 | 階段 |
|---|---|---|
| `WOLF_CHAT(text)` | 狼人 | 夜晚 |
| `KILL(target)` | 狼人 | 夜晚（多數決） |
| `CHECK(target)` | 預言家 | 夜晚 |
| `SAVE()` / `POISON(target)` / `PASS()` | 女巫 | 夜晚 |
| `SPEAK(text)` | 所有存活玩家 | 白天 |
| `VOTE(target)` / `ABSTAIN()` | 所有存活玩家 | 投票 |
| `LAST_WORDS(text)` | 出局者 | 第一晚死亡或被放逐時 |
| `SHOOT(target)` / `PASS()` | 獵人 | 出局時（被毒不能開槍） |

Agent 每次輸出一個 JSON：`{"action": ..., "target": ..., "text": ..., "reason": ...}`。
不合法時 Game Master 會把錯誤訊息回給 agent，讓它重試最多 2 次；仍失敗就由系統隨機選一個合法動作，並記錄在 log。

## 怎麼改 Agent 的行為

直接改 `skills/roles/*.md` 就好，不用動程式。做實驗時可以把 `skills/` 複製一份（例如 `skills_v2/`），再用 `--skills skills_v2 --games 20` 比較勝率。

## 現況

- Mock agent 是寫死規則的假玩家，只用來驗證規則引擎能正確跑完，**不代表 LLM 的表現**。
- LLMAgent 的 API 呼叫還沒有實際接 key 測試過，第一次跑時請開 `--god` 檢查輸出。
