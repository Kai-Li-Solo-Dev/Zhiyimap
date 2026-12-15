# Zhiyimap v3

> Zhiyi（執藝）—— 出自《左傳·襄公十四年》：「工執藝事以諫」
> "Craftspeople hold fast to their craft to keep things in check."

[English](README.md) | 繁體中文

**確定性、純標準函式庫的專案事實收集器與 `[type:fact_id]` 引用驗證器** —— 在你或 AI Agent 開啟任何一份原始碼之前，先把整個程式碼庫與上游工具鏈的輸出收整成單一 `schema_version: "3.0"` 的 `catalog.json`，提供精簡的寬區摘要（Pack）與按需上鑽（Drill-Up）查詢。

純 Python 3.11+ 標準函式庫實作，零第三方執行期依賴。可獨立透過 CLI 使用、掛進 CI 當作引用防幻覺閘門，或搭配 Claude Code、Cursor、Codex、Gemini 與 context 受限的本地小模型使用。

## 核心設計（v3.0）

- **統一全掃描預設＋單一頂層資料接收分流層（`scan --intake` / `ingest` / `intake_receiver_core`）**：`zhiyimap scan` 預設一律執行涵蓋全部 11 個 Type 的完整掃描，若專案內存在 `compile_commands.json` 或 `build/compile_commands.json` 會自動併入，並可透過 `--intake` 一併合併任何外部工具輸出（Universal `ctags --output-format=json`、帶 `type` 標籤的扁平串流、多型別 JSON 打包檔）到同一份 `catalog.json`，讓 `verify-report` 一次跨來源驗證。局部掃描（`--only <types...>`）與獨立 `ingest` 皆為選用。
- **11 個獨立領域型別（Domain Types）**：Type 本身不當編譯器。每個 Type（`files`、`symbols`、`imports`、`complexity`、`tests`、`git_history`、`git_status`、`env_vars`、`build_config`、`ci_workflows`、`specs`）各自擁有 `{type, status, provider, unchecked, pack, facts}` 信封格式，並產生不帶前綴、無冒號的 `sha1[:12]` `fact_id`。
- **寬區 Pack＋按需 Drill-Up**：`packs` 一次提供全部 11 個 Type 的精簡確定性摘要（每個 Pack 上限 `<= 4096` UTF-8 bytes、清單欄位 `K <= 10`），讓 Agent 只需幾 KB 就能掌握全庫輪廓，再透過 `get` / `search` / `importers` 精準上鑽所需事實。
- **Fail-Closed 誠實揭露**：非 Python 原始碼、非結構化建置檔（`Makefile`、`CMakeLists.txt`）、無法讀取或格式損毀的檔案、缺少 `git` 或淺層 clone 絕不以正規表達式硬猜，而是明確列在各 Type 的 `unchecked` 清單中。
- **格式無關的引用閘門**：`verify-report` 會針對任何 Markdown 或純文字報告核對每一筆 `[type:fact_id]` 引用是否存在於 `catalog.json`，零幻覺且格式錯誤一律判定失敗。

## 快速開始

需要 Python >= 3.11，無需安裝第三方執行期套件。

```bash
# 從 PyPI 安裝（或直接 clone 後以 `python3 -m zhiyimap ...` 執行）
pip install zhiyimap

# 1a. 統一全掃描（預設）：11 個 Type + 自動偵測 compile_commands.json + 選用 --intake 合併
zhiyimap scan /path/to/repo -o catalog.json
zhiyimap scan /path/to/cpp-repo --intake ctags.json -o catalog.json

# 1b. 選用：僅掃描指定 Type（--only），或獨立透過接收層吃進外部工具輸出
zhiyimap scan /path/to/repo --only files git_history -o catalog.json
ctags --output-format=json -R src/ | zhiyimap ingest - -o catalog.json --repo-name llama.cpp

# 2. 先讀取全部 11 個 Type 的寬區摘要（Pack）
zhiyimap packs catalog.json

# 3. 針對需要的 Type 進行路徑或關鍵字上鑽查詢
zhiyimap get catalog.json complexity imports --path-prefix src/ --limit 30
zhiyimap search catalog.json env_vars specs --query TOKEN --limit 20

# 4. 查詢模組的反向匯入者
zhiyimap importers catalog.json my_package.core --limit 30

# 5. 驗證 AI 撰寫報告中的 [type:fact_id] 引用（exit 0 = PASS，1 = FAIL）
zhiyimap verify-report catalog.json report.md --min-citations 1
```

### GitHub Action（掃描＋引用驗證閘門）

```yaml
- name: Build deterministic v3.0 repo map
  uses: Kai-Li-Solo-Dev/Zhiyimap@v3.0.0
  with:
    command: scan
    path: .
    out: .zhiyimap/catalog.json

- name: Verify AI-generated brief against catalog
  uses: Kai-Li-Solo-Dev/Zhiyimap@v3.0.0
  with:
    command: verify-report
    out: .zhiyimap/catalog.json
    report: .zhiyimap/pr-brief.md
    min-citations: '1'
```

## 11 個註冊型別

| Type | 內建 `scan` Provider | 觀測範圍（`scan` / `--intake` / `ingest`） |
|---|---|---|
| `files` | `os.walk` | POSIX 檔案清冊、副檔名、檔案大小、符號連結、忽略目錄計數 |
| `symbols` | `python.ast` | Python 類別、函式、方法、async 定義與行號範圍（非 Python 檔列於 `unchecked`；`--intake` / `ingest` 可直接合併 `ctags.json` 或多語言打包檔） |
| `imports` | `python.ast` | 直接、相對與函式內延遲 Python 匯入與行號 |
| `complexity` | `python.ast` | 各函式 McCabe 循環複雜度（`CC`）、最大巢狀深度與行數 |
| `tests` | `top_down:files+symbols` | 唯讀由 `files` ＋ `symbols` 推導出的測試檔與 `test_*` 函式／方法符號 |
| `git_history` | `git.cli` | 有限深度提交變動（`--max-commits`）、高頻變動檔與共同變動檔案對 |
| `git_status` | `git.cli` | 透過 `git status --porcelain=v1` 觀測 staged、modified、untracked 與 conflicted 工作區路徑 |
| `env_vars` | `python.ast+dotenv` | `.env` / `.env.*` 鍵值與靜態字面值 Python AST `os.getenv` / `os.environ` 讀取（非 Python 檔與解析錯誤列於 `unchecked`） |
| `build_config` | `stdlib:tomllib+json` | `pyproject.toml`、`package.json`、`Cargo.toml`、`__main__.py`，並自動併入 `compile_commands.json`（非結構化建置檔列於 `unchecked`） |
| `ci_workflows` | `github_actions.structural` | `.github/workflows/*.yml` 工作流名稱、`on` 觸發條件、`jobs` 與 `run:` 指令 |
| `specs` | `structured_spec_reader` | `structure_map.md`、`units/*/spec.md`、`units/*/acceptance.json` 與 `specs/` / `adr/` / `docs/specs/` / `docs/adr/` 內的 `SPEC`/`REQ`/`ACC`/`ADR` ID 及驗收案例 ID |

## 搭配你的 AI Agent 使用

將 [SKILL.md](SKILL.md) 提供給你的 Agent。標準工作流只有四步：

1. 執行 `zhiyimap scan <repo> -o catalog.json`（可視需求加 `--intake <file>` 合併外部工具輸出，或加 `--only <types...>` 做局部掃描）
2. 先讀 `zhiyimap packs catalog.json`（一次掌握全部 11 個精簡 Pack）
3. 僅針對需要的 Type 呼叫 `get` / `search` / `importers` 上鑽細節
4. 撰寫報告時引用精確的 `[type:fact_id]`，最後以 `zhiyimap verify-report catalog.json report.md --min-citations 1` 驗證通過

## 架構與驗證

- **Layer 0.5 / Layer 2（`zhiyimap/core/`）**：4 個零 I/O 純標準函式庫核心單元（`intake_receiver_core`、`catalog_collect_core`、`catalog_query_core`、`citation_verify_core`，`CC <= 6`）。
- **Layer 1（`zhiyimap/types/`）**：11 個純標準函式庫 Type 模組（每函式 `CC <= 6`、`nesting <= 2`、`lines <= 25`，嚴格由上而下 DAG）。
- **Layer 3（`zhiyimap/cli.py`）**：薄型 CLI I/O 外殼（`CC <= 8`，統一全掃描預設、自動合併 `compile_commands.json`、`--intake`、選用 `--only` 與獨立 `ingest`）。
- **Layer 4（`SKILL.md`）**：簡短聚焦的 Agent 操作指引。
- **驗證收據**：15 個鎖定單元（`291` 個 AST 鎖定函式）、`370` 項單元測試全數通過（`pytest -p no:anyio -q`）。
- 同屬 [Zhiyi](https://github.com/Kai-Li-Solo-Dev/Zhiyi) 工具鏈，與 [Zhiyilink](https://github.com/Kai-Li-Solo-Dev/Zhiyilink)、[Zhiyienv](https://github.com/Kai-Li-Solo-Dev/Zhiyienv)、[Zhiyimail](https://github.com/Kai-Li-Solo-Dev/Zhiyimail) 並肩協作。

## 授權條款

Apache-2.0。詳見 [LICENSE](LICENSE)。
