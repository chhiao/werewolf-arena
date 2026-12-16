# skills_v2 相對於 skills（v1）的改動

這份不會被讀進 prompt（Skill Loader 只讀 common/、roles/、personas/）。

| 檔案 | 改了什麼 | 想解決的問題（從 v1 對局紀錄觀察到的） |
|---|---|---|
| common/SKILL.md | 新增「思考步驟」：先整理資訊、逐一給懷疑程度，再決定行動；禁止空泛發言 | v1 的好人常說「資訊不多，先聽大家怎麼說」，推理很淺 |
| roles/villager.md | 留意誰總是一起投票；不要隨便棄票 | 好人票很分散，狼人只要集中投票就能決定誰出局 |
| roles/seer.md | 第一天就跳身分公布查驗 | 預言家太晚跳，常在公布結果前就被刀 |
| roles/werewolf.md | KILL 跟隨狼隊頻道第一個提出的目標 | 狼人夜晚分票（兩隻狼各刀一人） |

實驗方式：兩個版本用同一組 seed 各跑 N 局，比較好人勝率、平均天數、無效輸出次數。

```
python main.py --agents llm --games 5 --skills skills    --label v1
python main.py --agents llm --games 5 --skills skills_v2 --label v2
```
