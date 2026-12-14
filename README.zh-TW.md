# Zhiyimap

> Zhiyi（執藝）—— 出自《左傳·襄公十四年》：「工執藝事以諫」
> "Craftspeople hold fast to their craft to keep things in check."

[English](README.md) | 繁體中文

**給人類與 AI Agent 的開工前專案地圖** —— 一套快速、確定性、核心零 LLM 的靜態掃描器，在你或 AI 打開任何一份原始碼檔案之前，先把整個程式碼庫索引成單一標準的 `catalog.json`。

純 Python 3.11+ 標準函式庫實作，零第三方執行期依賴。可透過 CLI 獨立使用，也可搭配 Claude Code、Cursor、Codex、Gemini 或本地小模型使用。

![Zhiyimap 運作架構](docs/images/how-it-works.zh-TW.jpg)

## 為什麼需要 Zhiyimap？

- **核心零 LLM、純 Python 標準函式庫** —— 輸出完全確定、掃描快速（在 76 至 463 個 `.py` 檔的真實專案上僅需 `0.47 s`–`2.14 s`，零第三方依賴）。
- **按需拉取，不把整個專案塞進 context** —— 透過 `list`、`get`、`importers` 只拉取當下任務需要的 2–5 個切片（`--scope`、`--path`、`--limit`），省去盲目 grep 或一次載入數十個檔案的消耗。
- **盲點顯性化（fail-closed `unknown`）** —— 非 Python 原始碼與可執行腳本（`.sh`、無副檔名的 `#!` 腳本、`.js`、`.rs` 等）以及動態 `os.environ[...]` 讀取都會明確標記為 `unknown`，不會靜默漏報；資料與快取檔（`.hypothesis`、`.jsonl`、`.mmd`、`.traj`）則自動保持乾淨無雜訊。
- **一份索引，多種 Skill** —— 核心只收集客觀且附帶指紋的事實（`fact_id` + `sha256[:12]`）；切換 Skill（`SKILL_REPORT.md` vs `SKILL_TASK.md`）即可在不改動掃描器的前提下，於架構測繪與精準 PR / Bug 定位之間自由切換。
- **零幻覺引用驗證** —— `verify-report` 會逐一核對 AI 撰寫簡報中的每一個 `[subcategory:fact_id]` 是否真實存在於 `catalog.json`（並可選擇加上 `--require-all-conflicts` 啟用嚴格合規稽核模式）。

## 快速開始

需要 Python >= 3.11，無需安裝第三方執行期套件。

```bash
# 從 PyPI 安裝（或直接 clone 後以 `python3 intake.py ...` 執行）
pip install zhiyimap

# 1. 將目標專案掃描為確定性的 catalog.json
zhiyimap scan /path/to/repo --out catalog.json

# 2. 查看 core 範圍內哪些子類別有訊號
zhiyimap list --catalog catalog.json --scope core --non-empty

# 3. 只拉取當前任務需要的視角
zhiyimap get \
  interfaces.modules \
  hotspots.complexity \
  env_vars.conflicts \
  git.cochange \
  --catalog catalog.json --scope core --limit 30

# 4. 查詢模組的反向引用爆炸半徑（涵蓋直接、相對與函式內延遲匯入）
zhiyimap importers path/to/module.py --catalog catalog.json

# 5. 驗證 AI 撰寫的簡報（預設：零幻覺 fact_id 檢查；exit 0 = PASS，1 = FAIL）
zhiyimap verify-report --catalog catalog.json --report report.md

# 選用嚴格稽核模式：若漏報任何 core 衝突亦判定為 FAIL
zhiyimap verify-report --catalog catalog.json --report report.md --require-all-conflicts
```

### GitHub Action

```yaml
- name: Build deterministic repo map
  uses: Kai-Li-Solo-Dev/Zhiyimap@v2.1.0
  with:
    command: scan
    path: .
    out: .intake/catalog.json
```

## 掃描涵蓋層級

| 層級 | 掃描內容 |
|---|---|
| **Python AST** | 模組清冊、公開 API 符號、直接／相對／函式內延遲匯入、循環複雜度熱點（`CC`）、未被引用之核心模組（已排除 `__main__.py` 與核心內部互相匯入之樞紐模組） |
| **環境變數與部署** | Python（`os.getenv` / `os.environ`）、`.env*`（將 `.env.example`/`.sample`/`.template` 中的空白值視為未設定佔位符）、`Dockerfile*`，以及 Shell 腳本（`.sh`/`.bash`/`.zsh`，排除腳本區域變數與裸 `$VAR` 讀取造成的預設值誤判） |
| **建置與 CI** | `pyproject.toml`（支援 PEP 735 `[dependency-groups]`）、`Cargo.toml`、`.github/workflows/*.yml`，以及宣告清單與 CI 執行工具之間的漂移比對 |
| **Git 歷史** | 工作目錄狀態、近期提交變動頻率（`git.churn`）、歷史共同變動檔案對（`git.cochange`，Jaccard 相似度） |
| **文件與規格** | Markdown 標題結構、內部連結解析、行內程式碼符號、規範檔案（`AGENTS.md`、`SKILL.md`），以及具指紋驗證的 `.intake-decisions.json` |
| **跨語言盲點** | 透過明確的程式碼／腳本副檔名表（`.sh`、`.rs`、`.ts`、`.js`、`.go`、`.java`、`.c`/`.cpp` 等）與無副檔名 `#!` shebang 偵測，將未解析檔案顯性標記為 `hotspots.unparseable` |

### 尚未支援的情況

以下情境目前超出 Zhiyimap 的靜態解析範圍，但都不會靜默宣稱已涵蓋：

| 情境 | 範例 | 你會看到什麼 |
|---|---|---|
| 動態字串表載入與外掛註冊 | `symbol_by_name("celery.backends.rpc:RPCBackend")` | `importers` 對動態載入模組會顯示 `0` 個靜態引用者；判定死碼前請先人工確認。 |
| 子模組別名匯入（`from pkg import submod`） | `from units import catalog_query_core` | 會記錄於父套件 `pkg` 而非 `pkg.submod`；直接的 `from pkg.submod import ...` 與 `import pkg.submod` 皆可完整追蹤。 |
| 非 Python 語言的 AST 解析 | `.sh`、`.ts`、`.rs`、`.go`、無副檔名 `#!` 腳本 | 以 fail-closed 方式列於 `hotspots.unparseable`（`status="unknown"`）；`.sh`/`.bash`/`.zsh` 仍會提取環境變數。 |
| 執行期與跨服務追蹤 | 微服務 RPC、資料庫 schema、Feature flags、線上流量 | 超出單一程式碼庫靜態勘查範圍。 |
| 未於 `pyproject.toml` 宣告依賴的舊式建置檔 | `setup.py`、`tox.ini` | 若設定檔未於 `pyproject.toml` 或 `Cargo.toml` 列出依賴，`build_ci.dependencies` 會顯示 `0` 個宣告工具。 |

## 搭配你的 AI Agent 使用

![一份索引，多種 AI Skill](docs/images/ai-skill-workflow.zh-TW.jpg)

將符合任務情境的 Skill 複製到你的 Agent 的 skills／指令目錄中：

| Skill | 適用情境 | 範例提示詞 |
|---|---|---|
| [SKILL_REPORT.zh-TW.md](SKILL_REPORT.zh-TW.md) | 架構總覽、逆向繪製 `structure_map`、風險簡報 | *「請先掃描這個專案，在不直接讀原始碼的前提下，產出一份架構地圖、核心樞紐模組、主要風險與盲點簡報。」* |
| [SKILL_TASK.zh-TW.md](SKILL_TASK.zh-TW.md) | PR 審查、Bug 定位、變更爆炸半徑檢查 | *「幫我定位為什麼短生命週期執行緒的 RPC 回覆會逾時——先查 catalog，再只開啟最少量的必要檔案。」* |
| [SKILL.md](SKILL.md) | 嚴格全庫合規稽核（搭配 `--require-all-conflicts`） | *「產出一份涵蓋所有 core 衝突的完整盲點簡報，並以 fail-closed 模式完成驗證。」* |

## 選用設定檔（`.intake-scope.json`）

`zhiyimap` 內建通用忽略清單（`.git`、`node_modules`、`.venv`、`__pycache__`、`dist`、`build`、`target`、`.hypothesis` 等）與 5 態路徑分區（`ignored`、`core`、`tests`、`examples`、`docs`），開箱即用。若需針對特定專案自訂規則，可在專案根目錄建立 `.intake-scope.json`：

```json
{
  "custom_overrides": [
    ["docs/**", "docs"],
    ["t/**", "tests"]
  ],
  "custom_ignores": [
    "vendor/**",
    "generated/**"
  ]
}
```

## 真實專案實測

| 專案 | 規模與掃描耗時 | 零讀檔架構地圖（`verify-report`） | 盲測已關閉 Issue 精準定位 |
|---|---|---|---|
| **Aider**（`Aider-AI/aider`） | 147 `.py`（1.38 s） | `PASS`（0 幻覺）；標出 `main.py`（CC 168）、`models.py` 變動與共變、`AIDER_DOCKER_IMAGE` 衝突 | Issue `#4724`：僅開啟 **2 / 147** 檔即命中正解 |
| **SWE-agent**（`SWE-agent/SWE-agent`） | 100 `.py` + 17 `.sh`（0.47 s） | `PASS`（0 幻覺）；抓出 Shell 與 Python 的 `WEB_BROWSER_PORT` 不一致（`19321` vs `8009`） | Issue `#1284`：僅開啟 **3 / 100** 檔定位 `threading.local()` 修正 |
| **browser-use**（`browser-use/browser-use`） | 76 `.py` + 3 `.sh`（0.90 s） | `PASS`（18 次查詢、75 筆引用、0 幻覺）；指出 `telemetry/stats.py` 為唯一 `hotspot_x_churn` | Commit `5b58a6a`：僅開啟 **1 / 76** 檔精準定位 JWT scrub 問題 |
| **Celery**（`celery/celery`） | 463 `.py` + 6 `.sh`（2.14 s） | `PASS`（24 次查詢、129 筆引用、0 幻覺）；測繪 161 核心模組、`build_tracer`（CC 101）、`base.py <-> _state.py` 循環依賴 | PR `#10970`：僅開啟 **2 / 463** 檔（0.43%）定位 `Celery.thread_oid` 修正 |

## 架構與測試

- **`zhiyimap/units/` 下 10 個純標準函式庫核心**（零 I/O、AST McCabe `CC <= 9`，硬上限 `<= 10`）＋ **1 個薄 CLI I/O 外殼**（`zhiyimap/cli.py`，並保留 `intake.py` 相容入口）。
- **908 項單元測試**覆蓋全部 10 個核心（`pytest tests/` 執行時間 `<1 s`）。
- 同屬 [Zhiyi](https://github.com/Kai-Li-Solo-Dev/Zhiyi) 工具鏈，與 [Zhiyilink](https://github.com/Kai-Li-Solo-Dev/Zhiyilink)、[Zhiyienv](https://github.com/Kai-Li-Solo-Dev/Zhiyienv)、[Zhiyimail](https://github.com/Kai-Li-Solo-Dev/Zhiyimail) 並肩協作。

## 授權條款

Apache-2.0。詳見 [LICENSE](LICENSE)。
