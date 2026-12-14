---
name: zhiyimap-task-localization-zh-tw
description: 透過 Zhiyimap catalog.json 以最少開檔數精準定位 Bug、審查 PR 與追蹤影響半徑。
---

# Zhiyimap — PR 審查與修 Bug 定位 Skill

## 你的任務定位（這不是全域盤點）
你不是在做全倉架構審計，也不需要把整個專案的無關衝突全部看一遍。
你的任務是**用最少的開檔數與查詢數，精準鎖定目標檔案、根因與影響半徑**。

## 工作原則
1. **先查索引再開檔**：
   - 用 `zhiyimap get interfaces.modules interfaces.public_api --catalog <path>`（或 `python3 intake.py ...`）快速定位與症狀／PR 相關的 1–3 個候選模組。
   - 用 `zhiyimap importers <target> --catalog <path>` 一次查出所有直接匯入方（包含函式內延遲匯入與相對匯入），掌握影響半徑。
   - 若涉及設定或部署，補查 `env_vars.references` 與 `env_vars.conflicts`；若涉及風險評估，補查該檔的 `hotspots.complexity` 與 `git.cochange`（`get` 預設 `--sort severity`）。若 git 歷史受限，一併留意 `capabilities.unchecked_layers`。
2. **精準開檔驗證**：鎖定候選模組後，只開啟必要的 1–3 支原始碼檔案確認控制流與行號，不要全倉亂翻。
3. **收尾驗收**：若產出審查備忘或修復說明，凡是引用 catalog 事實皆附上 `[subcategory:fact_id]`，並執行 `zhiyimap verify-report --catalog <path> --report <file>`（v2.2 預設 `--min-citations 1` 且格式錯誤引用一律 fail-closed）驗證 0 幻覺引用；絕不代人類執行 `zhiyimap decide`。
