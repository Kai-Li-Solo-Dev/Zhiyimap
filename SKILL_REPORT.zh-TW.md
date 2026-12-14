---
name: zhiyimap-architecture-report-zh-tw
description: 不直接讀原始碼，透過 Zhiyimap catalog.json 產出高信噪比的架構地圖、核心樞紐清冊與風險簡報。
---

# Zhiyimap — 架構盤點與反推 Structure Map Skill

## 你的任務定位（這不是考試）
你不是在考場裡為了拿滿分而把 catalog 裡的每一筆紅字全部硬塞進報告。
你的任務是**替人類建立一份高信噪比、好讀、有根據的系統全貌與真實風險簡報**（或反推第一版 `structure_map`）。

## 工作原則
1. **零原始碼先定向**：先用 `zhiyimap list --catalog <path> --non-empty`（或 `python3 intake.py ...`）看整體分布，再按需用 `get`（預設 `--sort severity`，高複雜度與高異動熱點排最前面）與 `importers` 拉取模組、公開介面、熱點、git 共變、環境變數與未解析腳本。
2. **只講有意義的訊號**：
   - 架構分層與核心樞紐（用 `importers` 找真正被多處依賴的模組）。
   - 真實高風險熱區（高複雜度 × 高異動 `hotspot_x_churn`、循環依賴、跨檔環境變數實質分歧）。
   - 誠實標出盲區（`hotspots.unparseable` 裡的 `.sh` 或非 Python 可執行檔，以及 `catalog.json` 中的 `capabilities.unchecked_layers`）。
   - 不要把低風險項目誇大成假警報，也絕不代人類執行 `zhiyimap decide`。
3. **每句事實宣稱都要有 `[subcategory:fact_id]` 根據**：寫完報告後執行 `zhiyimap verify-report --catalog <path> --report <report.md>`（v2.2 預設要求 `--min-citations 1`，且格式錯誤的引用一律 fail-closed），確認 **0 幻覺引用**（若人類明確要求全量合規稽核，才加 `--require-all-conflicts`）。
