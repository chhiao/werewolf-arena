# Werewolf Arena：讓 AI Agent 自己玩狼人殺

規則由程式（Game Master）管，決策由 Agent 做；每個角色的行為和可用指令都寫在 `skills/` 的 Markdown 裡。
每一局都會留下完整紀錄（包含每位 AI 沒說出口的「內心想法」），可以在網頁上逐步回放、切換視角，也能用統計頁比較不同 prompt 的效果。

只需要 Python 3.10 以上，不用安裝任何套件。

## 快速開始

```bash
python main.py --god                 # Mock agent 跑一局，顯示上帝視角
python main.py --games 50            # 批次跑 50 局，統計勝率
python main.py --human P3            # 你自己當 P3 和 AI 一起玩
python main.py --players 9 --god     # 9 人局（含獵人）
python -m unittest discover -s tests -v   # 跑自動化測試
```

每局的完整紀錄存在 `logs/`。

## 接上 Gemini

1. 到 Google AI Studio 申請免費的 API key
2. 在專案資料夾建一個 `.env`（已在 `.gitignore`，不會被推上 GitHub）：
   ```
   GEMINI_API_KEY=你的key
   ```
3. 跑一局看看：
   ```bash
   python main.py --agents llm --god                     # 預設模型 gemini-3.8-flash
   python main.py --agents llm --model <其他模型> --god
   ```

免費方案有每分鐘和每天的呼叫上限：
- 程式預設每分鐘最多呼叫 10 次（`--rpm` 可調）。遇到 429 會依伺服器指示等待後重試。
- 每天的額度用完時，會直接中止這一局並說明原因，不會讓系統隨機代打把整局玩完。
- 一局 6 人局大約需要 50～80 次呼叫。

也支援 Anthropic、OpenAI：`--provider anthropic` 或 `--provider openai`，需要對應的 `ANTHROPIC_API_KEY` 或 `OPENAI_API_KEY`。

## 網頁：對局回放與實驗統計（`docs/`）

```bash
python export_web.py                                  # 把 logs/ 整理成 docs/data/
python -m http.server 8000 --directory docs           # 打開 http://localhost:8000
```

- **對局回放**（`index.html`）
  - 圓桌座位圖，搭配一步一步跳出的對局紀錄，支援播放、暫停和調整速度。
  - 可以切換**上帝視角**（看到全部身分、狼隊頻道、每位 AI 的內心想法）或**任一位玩家的視角**（只看到他本來就知道的資訊）。
  - 投票和狼人擊殺會用箭頭畫在座位圖上。
  - AI 輸出格式錯誤、被 Game Master 退回重試時，會顯示模型的原始輸出。
  - 右上角可以直接打開本機的 `game_*.json`。
  - 鍵盤操作：← → 逐步、空白鍵播放、Home / End 跳到開頭或結尾。
- **實驗統計**（`stats.html`）：依 `--label` 分組，比較好人勝率、平均天數、無效輸出次數和 token 用量。

## 真人對戰（瀏覽器）

```bash
python play_server.py                   # AI 對手預設用 Modal 上的 Qwen3；--provider gemini 可改用 Gemini
# 打開 http://localhost:8001/play.html
```

- 開局時選人數、座位，以及對手要用 **Mock**（免費、立即回應，用來熟悉操作）或 **LLM**。
- 你只看得到自己身分本來就知道的資訊（狼人看得到隊友和狼隊頻道，預言家看得到查驗結果）。
- 輪到你時，下方會出現可用的動作；選對象可以按按鈕，也可以直接點桌上的座位。
- AI 的發言會一句一句出現，正在思考的 AI 座位會發光。
- 真人和 AI 用同一套指令格式，同樣經過 Game Master 驗證。結束的對局存到 `logs/game_human_*.json`，匯出後可以在回放頁用上帝視角看 AI 怎麼想。
- **線上試玩版**：https://chhiao--werewolf-play-serve.us-east.modal.run（首頁是對局回放，點導覽列的「真人對戰」開始玩）
  - 用 `python -m modal deploy modal_play.py` 部署到 Modal（只用 CPU、只開放 Mock 對手，不會花到 GPU 額度）。
  - 每個瀏覽器各自一局，多人可以同時玩。
  - GitHub Pages 只能放靜態網頁，所以 Pages 上的「真人對戰」頁會引導到這個網址。

**公開連結**：推到 GitHub 後，到 repo 的 Settings → Pages，Source 選 `main` 分支的 `/docs`，就會得到 `https://<帳號>.github.io/werewolf-arena/`。

## Prompt 實驗（skills v1 vs v2）

`skills_v2/` 是改良版的角色設定，改了哪些地方、為什麼要改，都寫在 [skills_v2/CHANGELOG.md](skills_v2/CHANGELOG.md)。兩組用同一組 seed 跑，比較才公平：

```bash
python main.py --agents llm --games 5 --skills skills    --label v1
python main.py --agents llm --games 5 --skills skills_v2 --label v2
python export_web.py
```

## 專案結構

```
skills/                 v1 角色設定
├── common/SKILL.md     共用規則、發言規範、JSON 輸出格式
├── roles/*.md          各角色的目標、可用指令、策略、禁止事項
└── personas/*.md       （選用）個性，用 --persona P1=aggressive 套用
skills_v2/              v2 角色設定（prompt 實驗用）
arena/
├── skill_loader.py     角色設定載入器：共用 + 角色 + 個性 → system prompt
├── engine.py           Game Master：日夜流程、資訊隔離、指令驗證、勝負判定
└── agents.py           MockAgent（規則式）/ LLMAgent（含重試、限速）/ HumanAgent
tests/test_engine.py    自動化測試（規則、資訊隔離、錯誤輸出、Gemini 串接）
main.py                 終端機入口
play_server.py          真人對戰伺服器（瀏覽器版）
modal_qwen.py           在 Modal GPU 上架 Qwen3（vLLM）
export_web.py           logs/ → docs/data/
docs/                   網頁（GitHub Pages）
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

輸出不合法時，Game Master 會把錯誤訊息回給 agent，讓它重試，最多 2 次。仍然失敗，就由系統隨機選一個合法動作。每一次無效輸出都會連同模型的原始輸出記錄在 log 裡。

## 開發紀錄：Mock 9 人局勝率失衡

最早的 Mock agent 在 9 人局中，狼人勝率高達 95%。追查對局紀錄後發現兩個原因：

1. Mock 預言家每次發言只報第一個查驗結果。查到好人時，狼人和村民都認不出他是預言家。
2. 狼人會集中投票給預言家，好人卻是亂投，所以真預言家常常第一天就被放逐。

修正方式：
- 預言家每次都報出所有查驗結果。
- 好人不投給已經被證實是好人的玩家，並且會懷疑那些攻擊跳出來的預言家的人。

| 200 局 | 修正前 | 修正後 |
|---|---|---|
| 6 人局狼人勝率 | 70% | 56% |
| 9 人局狼人勝率 | 95% | 71% |

規則引擎本身沒有 bug。這是 Mock 策略太弱造成的，也提醒我們：勝率差異要用真的 LLM 對局來判斷。

## 現況與限制

- Mock agent 只用來驗證規則引擎，**不代表 LLM 的表現**。
- 免費 API 額度有限，每組實驗的局數不多，勝率的誤差會很大。
- 每次呼叫都會把整局紀錄放進 prompt。對局越長，token 用量越大。
