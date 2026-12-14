> **v2.2 Update**: v2.2 adds `capability_manifest_core` (11th pure stdlib core for top-level `catalog.capabilities.unchecked_layers`), `verify-report --min-citations` (default `1`), `get --sort`, and human-only `zhiyimap decide`. See `README.md` for user-facing CLI and upgrade details.

# Intake Receiver Structure Map (v0.4 — Gate-Map Ready)

## 0. Usage & Needs (Prototype-Distilled Checklist)
以下需求全部從 v0.1 / v0.2 原型實測 `Zhiyi` 儲存庫提煉，作為後續每個單元設計與 `gate map` / `gate diff` 的驗收基準：

* **Need 1（九大類單一職責上層收集）**：將工作區輸入切為 9 個彼此獨立的確定性 collector（`arch_specs`、`docs`、`interfaces`、`hotspots`、`env_vars`、`build_ci`、`git`、`verification`、`constraints`），由上游輸出 raw signals，再由 `reconcile_core` 統一正規化為帶 `fact_id`、`source_ref`、`fingerprint`、`scope`、`status`（`verified | conflict | gap | stale | unknown`）的 `Fact`。
* **Need 2（共用 5 態 Scope 隔離）**：所有 collector 共用同一套路徑分類（`ignored | core | tests | examples | docs`），預設只讓 `core` 進入核心衝突與跨類對撞，`ignored` 直接排除，非核心異常保留於 `reconcile.non_core_flags`（實測核心告警由 28 條收斂為 6 條）。
* **Need 3（中間層交叉對撞與選擇性拉取 CLI）**：提供 `scan`、`list`、`get <keys...> [--scope] [--path]`，讓上層 agent 按任務只拉取 2～5 個必要子類（不傾倒全庫千筆清單）。
* **Need 4（AI 盲點整理與極簡 `SKILL.md`）**：明確解除模型的「考試／交差模式」，不要求 AI 追求精準或直接修碼，只要求將乾淨事實整理入規格、誠實回報盲點與疑問，交給人類決策。
* **Need 5（獨立確定性後置防漏 `verify-report`）**：AI 產出盲點報告後，由獨立純核心單元 `report_verify_core` 確定性驗收「0 幻覺 `fact_id`」與「0 遺漏核心 `conflict`」，確保 LLM 整理過程沒有偷偷吞掉壞消息。

## 0b. Calibration Baseline（系統 vs AI 二分法校準原則）
未來逐一檢查 9 個上層工具與中間層的每個細部設定時，一律用這三條規則裁決「該歸系統還是歸 AI」：

1. **需要交給人類看、理解或做判斷的 → 一定是 AI**（負責整理、關聯敘事、挑出可疑盲點與提問，放入人看得懂的規格格式）。
2. **不需要交給人類，但確定性系統做不到的 → 還是 AI**（例如純自然語言文件的隱含承諾、跨段落語意矛盾、判斷某段複雜程式碼在業務上是不是真的危險）。
3. **確定性系統做得到的 → 一定是系統（零 LLM）**（路徑 scope 分類、AST 解析、符號與斷鏈比對、變數預設與跨層比對、git 歷史統計、指紋雜湊、ID 存在性與漏報檢核——絕不交給 AI 硬猜）。

## 1. Reference Structure
* **連結與漂移地圖參考**：`Zhiyilink`（確定性掃描規格與程式碼符號，建立可定位的連結狀態，fail-closed 不硬猜）。
* **邊界、衝突與決策帳本參考**：`Zhiyienv`（跨層環境變數掃描、預設值衝突偵測、遇到動態讀取標記 `unknown`、指紋驗證過的人類決策帳本）。
* **三層收斂原型參考**：`intake_prototype_v0.2`（9 個獨立 collector → 單一 `reconcile_core` 匯流與跨類對撞 → `intake.py` 選擇性拉取 CLI + `SKILL.md` + `report_verify_core`）。

## 2. Current Structure（v0.2 現況與二分法校準盤點）
v0.2 已驗證 9 大類與 Scope 分層方向，以下盤點逐項標定「系統應補齊的確定性能力（規則 3）」與「保留給 AI 的語意／呈現工作（規則 1、2）」：

| 元件 | 現況（v0.2） | 二分法校準結論 |
| :--- | :--- | :--- |
| 1. `arch_specs` | 掃描標題、本地斷鏈、TODO 標記 | 系統補齊：跳過 inline code 判斷鏈，並另抽 `inline_code_symbols` 供 `spec × interface` 對齊，接受 `repo_path_index`；歸類完全消費 Unit 1 的 `scope`。散文語意矛盾歸 AI。 |
| 2. `docs` | 掃描一般 Markdown 與斷鏈 | 系統負責斷鏈與指紋；語氣或定位偏差歸 AI。與 `arch_specs` 的分流唯一來源為 Unit 1 的 `scope`（排除規則檔）。 |
| 3. `interfaces` | 抽公開符號與單檔 import | 系統補齊：v1 支援 Python AST（非 Python 檔 fail-closed 標 `unknown`），並計算模組依賴邊。 |
| 4. `hotspots` | 近似 CC ≥ 10、無法 `ast.parse` | 系統負責熱點數值與語法異常；是否屬合理複雜度歸 AI 整理給人判。 |
| 5. `env_vars` | 同 scope 內比對預設值與動態讀取 | 系統補齊：納入 `.env.example` / `Dockerfile` 宣告層，並補 `core` vs `tests` 跨層預設衝突比對。 |
| 6. `build_ci` | 讀 `pyproject.toml` 與 workflow `run:` | 系統補齊：抽出 CLI entrypoints 供 `verification` 追蹤，並檢查宣告依賴與 CI 步驟脫鉤。 |
| 7. `git` | 近 30 次 commit churn 與 co-change | 系統負責統計；共變背後的隱性耦合解釋歸 AI。 |
| 8. `verification` | 用 `tests/` AST import 找未引用模組 | 系統補齊：接受 `build_ci` 提供的 CLI entrypoints 以追蹤 subprocess 測試呼叫；斷言強弱歸 AI 或後續變異探測。 |
| 9. `constraints` | 找規則檔＋指紋驗證 `.intake-decisions.json` | 系統負責規則檔（`AGENTS.md`/`CLAUDE.md`/`SKILL.md` 等）盤點與決策帳本指紋驗證；新規則與舊規則的語意衝突歸 AI。 |
| 中間層 `reconcile_core` | `scan` 匯流與對撞 | 系統負責統一 `Fact` 正規化、`fact_id`、canonical `fingerprint` 與核心／非核心分流。 |
| 後置層 `report_verify_core` | 獨立自 `reconcile_core` 拆出 | 系統負責驗收 AI 報告的 `fact_id` 存在性與核心 `conflict` 零漏報（切清規則 1 與規則 3）。 |

## 3. Target Structure

### 3.1 Cross-Unit Data Contracts（跨單元共用契約）
* **Path Normalization**：Unit 1 (`scope_policy_core`) 負責將輸入路徑正規化為 repo-relative POSIX 字串（將 `\` 轉為 `/`、去除前導 `./`、合併重複 `/`），並對異常輸入採 fail-closed。經 Unit 1 通過後的路徑保證為合法 repo-relative POSIX 字串供下游 Units 2–10 使用。
* **Raw Signal → Canonical `Fact`**：Units 2–7 皆為 `deps: none`，只輸出純字典／資料結構形式的 **raw signals**（含 `category`、`subcategory`、`scope`、`status`、`source_ref`、`summary`、`join_keys`、`raw_fingerprint_input`、`data`）。`reconcile_core`（Unit 8）為唯一擁有 `fact_id` 賦值與單一 canonical `fingerprint`（`sha256(utf-8)[:12]`）計算規則的權威單元；`decision_ledger_core`（Unit 7）接收 `intake_io` 以同一 `sha256(file_bytes)[:12]` 算出的檔案雜湊字典做比對，不自行讀檔。
* **Unit 1 (`scope_policy_core`) Locked Contract**：
  * **純輸入**：`raw_path: str` ＋已由 `intake_io` 解析好的純規則結構 `policy`（`custom_overrides: list[tuple[pattern, scope]]`、`custom_ignores: list[pattern]`，不含任何讀檔 I/O）。
  * **Fail-Closed 異常輸入契約**：
    * 遇到空字串、純空白、絕對路徑（以 `/` 開頭或含 Windows 磁碟機前綴如 `C:/`）、或正規化後任何路徑區段為 `..`（路徑跳脫）→ **直接拋出 `ValueError`**，絕不靜默落入任何 scope。
    * `policy.custom_overrides` 內出現非 `{"ignored", "core", "tests", "examples", "docs"}` 的非法 scope 字串，或空 pattern → **直接拋出 `ValueError`**。
  * **5 態輸出**：回傳嚴格枚舉字串 `ignored | core | tests | examples | docs`。
  * **外層裁決優先序**：`custom_override`（多條命中採 **first-match-wins**） > `custom_ignore` > `default_ignore`（任一區段命中 `.git`、`__pycache__`、`.pytest_cache`、`.mypy_cache`、`.ruff_cache`、`node_modules`、`target`、`dist`、`build`、`.venv`、`venv`、`.tox`、`.intake`） > `default_scope`。
  * **`default_scope` 嚴格由上而下裁決順序**（第一條命中即停止，消除一切路徑重疊）：
    1. **`examples`**：任一區段命中 `examples`、`example`、`benchmarks`、`benchmark`、`samples`（優先於 `tests` 與 `core`，確保範例內的 `test_*.py`、`pyproject.toml` 不混入主專案）。
    2. **`tests`**：任一區段命中 `tests`、`test`，或檔名為 `test_*.py`、`*_test.py`、`conftest.py`（優先於 `fixtures`，確保 `tests/fixtures/*` 歸 `tests`）。
    3. **`examples`（獨立 fixture）**：任一區段命中 `fixtures`（不在 `tests/` 底下的獨立 fixture）。
    4. **`core`（核心架構規格特例，先於一般 `docs`）**：`structure_map.md`、`units/**/*.md`、`specs/**/*.md`、`docs/*spec*.md`、`docs/harness-map.md`。
    5. **`docs`（一般文件與授權檔）**：其餘 `docs/**/*.md`、其餘根目錄 `.md`（如 `README*.md`、`CHANGELOG.md`）、以及根目錄授權／說明文字檔（`LICENSE*`、`NOTICE*`、`COMMERCIAL-LICENSE.md`），但排除歸屬 `constraints` 的規則檔（`AGENTS.md`、`CLAUDE.md`、`CONTRIBUTING.md`、`SKILL.md`）。
    6. **`core`（最終 Catch-All Fallback）**：其餘所有未命中上述規則的檔案（含核心程式碼 `src/`、`pyproject.toml`、`Cargo.toml`、`Dockerfile*`、`.env*`、`.github/workflows/*`、規則檔 `AGENTS.md`/`CLAUDE.md`/`SKILL.md`/`acceptance.json`/`zhiyi.toml*`/`.intake-decisions.json`、`Makefile`、`scripts/*`）。
    * 若有未涵蓋到的可疑規格檔落入 `docs`，由 AI 於盲點報告提問是否透過 `custom_override` 升為 `core`（規則 1 兜底）。
* **Markdown 分流單一來源（Unit 1 → Unit 2 vs Unit 7）**：
  * 檔名為 `AGENTS.md`、`CLAUDE.md`、`CONTRIBUTING.md`、`SKILL.md` 的 `.md` 檔專歸 Unit 7 (`constraints`)，不進入 Unit 2。
  * 其餘 `.md` 檔一律交由 Unit 2 (`md_signal_core`)，並**直接消費 Unit 1 算出的 `scope`** 決定類別：`scope == "core"` → `arch_specs`；`scope != "core"` → `docs`。Unit 2 不自行維護任何路徑分類規則，確保 `custom_override` 升格立即生效。

### 3.2 Pure Cores（10 個零 I/O 純核心單元，皆由 Zhiyi KP1–KP4 建置）
1. `scope_policy_core`（Unit 1）
2. `md_signal_core`（Unit 2：同時服務 `arch_specs` 與 `docs`，消費 Unit 1 算出的 `scope` 分派類別，接收 `repo_path_index: set[str]` 判定本地斷鏈，並另抽 `inline_code_symbols`）
3. `py_ast_signal_core`（Unit 3：同時服務 `interfaces`、`hotspots`、`verification`，v1 專注 Python AST；非 Python 程式碼檔案由 `intake_io` 傳入副檔名清單並 fail-closed 標為 `unknown`；接收 `cli_entrypoints: list[str]` 追蹤測試內 subprocess 呼叫）
4. `env_contract_core`（Unit 4：服務 `env_vars`，接收程式碼純文字＋`.env.example` / `Dockerfile` 純文字，做同層與 `core` vs `tests` 衝突偵測及動態讀取 fail-closed）
5. `build_ci_core`（Unit 5：服務 `build_ci`，解析 `pyproject.toml`、`Cargo.toml` 與 GitHub Actions workflow 純文字，輸出依賴、CI 步驟與 `cli_entrypoints`）
6. `git_signal_core`（Unit 6：服務 `git`，純解析 `git status --porcelain` 與 `git log --name-only` 文字輸出，計算 churn 與 co-change）
7. `decision_ledger_core`（Unit 7：服務 `constraints`，專責盤點規則檔清單並驗證 `.intake-decisions.json` 與 `file_hashes: dict[str, str]` 的指紋狀態）
8. `reconcile_core`（Unit 8：將 Units 2–7 的 raw signals 正規化為 canonical `Fact`、賦予 `fact_id` 與 `fingerprint`、執行 `core` 跨類對撞與 `non_core_flags` 分流）
9. `catalog_query_core`（Unit 9：負責 `list` / `get` 的 `--scope`、`--path`、`--limit` 過濾與 compact/JSON 輸出）
10. `report_verify_core`（Unit 10：獨立於掃描階段的 post-AI 純驗證核心，輸入 `catalog` 與 AI `report`，驗收 0 幻覺 `fact_id` 與 0 漏報核心 `conflict`）

### 3.3 Thin I/O Shell（`intake_io`）與組裝資料流
* `intake_io` 是唯一執行檔案讀取、`sha256` 計算、呼叫 `git` 子程序與讀寫 `.intake/catalog.json` 的薄殼。
* **組裝順序**：(1) 列舉檔案 → 呼叫 `scope_policy_core` 正規化、過濾 `ignored` 並取得每檔 `scope` 與 `repo_path_index` → (2) 依副檔名與規則檔分派純文字與 `scope` 給 Units 2–7（其中 `build_ci_core` 產出的 `cli_entrypoints` 轉交 `py_ast_signal_core`）→ (3) 將全部 raw signals 送入 `reconcile_core` 產出 `catalog.json` → (4) `list`/`get` 委派 `catalog_query_core`；`verify-report` 委派 `report_verify_core`。

### 3.4 Seam Dry-Run
* `scope_policy_core.classify_path("examples/test_foo.py", policy)` → `"examples"`；`classify_path("tests/fixtures/a.py", policy)` → `"tests"`；`classify_path("docs/harness-map.md", policy)` → `"core"`；`classify_path("README.md", policy)` → `"docs"`；`classify_path("../secret.py", policy)` → raises `ValueError`。
* `intake scan <repo>` → 產出 `.intake/catalog.json`（exit 0）。
* `intake get reconcile.core_gaps --scope core` → 僅輸出核心高訊號跨類盲點（exit 0）。
* `intake verify-report report.json` → 任一幻覺 `fact_id` 或漏報核心 `conflict` 即 fail-closed（exit 1）。

## 4. Units
1. `scope_policy_core` (lang: python | deps: none): Pure repo-relative POSIX path normalization with fail-closed validation (rejects empty/absolute/`..`/invalid policy scopes via `ValueError`), 5-state scope classification (`ignored`/`core`/`tests`/`examples`/`docs`), first-match-wins `custom_override > custom_ignore > default_ignore > default_scope` precedence, and deterministic top-down `default_scope` ordering
2. `md_signal_core` (lang: python | deps: none): Pure Markdown raw-signal extractor consuming Unit 1's `scope` to route `arch_specs` vs `docs`, stripping fenced/inline code for broken local links against `repo_path_index`, separately extracting `inline_code_symbols` for `spec × interface` matching, plus headings and open-gap markers
3. `py_ast_signal_core` (lang: python | deps: none): Pure Python AST raw-signal extractor for public APIs, module import edges, cyclomatic complexity hotspots, syntax errors, test AST/CLI-entrypoint reference sets, and fail-closed `unknown` tagging for unsupported non-Python source files
4. `env_contract_core` (lang: python | deps: none): Pure environment variable raw-signal extractor across Python source text, `.env.example`, and `Dockerfile` text, detecting within-scope and `core`-vs-`tests` conflicts and fail-closed dynamic lookups
5. `build_ci_core` (lang: python | deps: none): Pure parser for `pyproject.toml`, `Cargo.toml`, and GitHub Actions workflow text producing dependency/workflow raw signals, CLI entrypoints for `verification`, and manifest-vs-CI drift flags
6. `git_signal_core` (lang: python | deps: none): Pure parser for `git status --porcelain` and `git log --name-only` text computing working-tree state, churn hotspots, and co-change pairs
7. `decision_ledger_core` (lang: python | deps: none): Pure constraint-file inventory (`AGENTS.md`/`CLAUDE.md`/`CONTRIBUTING.md`/`SKILL.md` etc.) and `.intake-decisions.json` fingerprint validator comparing expected hashes against pre-computed `file_hashes` (`verified` / `stale` / `unknown`)
8. `reconcile_core` (lang: python | deps: none): Pure raw-signal normalizer assigning canonical `fact_id` and `fingerprint`, routing `core` vs `non_core_flags`, and executing deterministic cross-category gap reconciliation (`hotspot × churn`, `hotspot × unreferenced`, `spec × interface`)
9. `catalog_query_core` (lang: python | deps: none): Pure subcategory listing, `--scope`/`--path`/`--limit` filtering, and compact/JSON rendering for CLI selective pull
10. `report_verify_core` (lang: python | deps: none): Pure post-AI report verifier checking zero hallucinated `fact_id`s and zero dropped `core` conflicts against `catalog`

---

## 5. v2.1 Locked Architectural Contract — Pure Single-File Extraction × Cross-File Query Resolution

### 5.1 Layered Boundary (Section 0b Three-Tier Dichotomy + Single-File Purity)
* **Inside System — Single-File Extraction Layer (Unit 3 `py_ast_signal_core`)**:
  * Strictly single-file AST extraction with **zero global repo state** (`known_modules` is NEVER passed into Unit 3).
  * `data["imports"]` and `raw_fingerprint_input` remain **100% identical to v2.0** — guaranteeing **zero `fact_id` churn**, zero `.intake-decisions.json` invalidation, and zero relative-import regressions.
  * When `include_import_details=True` (keyword-only, default `False` for v2.0 test parity), `interfaces.imports` raw signal `data` additionally carries two pure syntax-level fields:
    * `direct_imports: list[str]` — sorted unique module names from `ast.Import` statements only.
    * `from_imports: dict[str, list[str]]` — sorted mapping `{base: sorted_names}` from `ast.ImportFrom` statements where `base` is non-empty and does not start with `"."` (capturing `alias.name` verbatim, including `"*"`, ignoring `as` aliases).
* **Inside System — Cross-File Resolution & Query Layer (Unit 9 `catalog_query_core` + `cli.py` wiring)**:
  * `catalog_query_core.find_importers` derives `known_modules: frozenset[str]` deterministically from the `catalog` itself (all `.py` `source_ref`s in `interfaces.modules` and `interfaces.imports`, stripping `.py`, trailing `__init__`, and also emitting `src.`-stripped equivalents for `src/` layouts, plus strict package ancestor prefixes).
  * For a multi-segment `target_dotted` (`parent, leaf = target_dotted.rsplit(".", 1)`):
    * **Confirmed direct hit** (`facts` / `total_matched`):
      1. Exact or submodule prefix match in `data["imports"]` (v2.0 rule); OR
      2. `parent in from_imports` AND `leaf in from_imports[parent]` AND `target_dotted in known_modules`.
    * **Unconfirmed candidate** (`parent_candidates`, strictly excluded from `facts` and `total_matched`, omitted when empty):
      For facts NOT already in confirmed `facts` (checked before `limit` slicing), matched if ANY of:
      1. **Unverified exact-name `from` import (fail-closed for `.so`/ignored/external modules)**: `parent in from_imports` AND `leaf in from_imports[parent]` AND `target_dotted not in known_modules`.
      2. **Strict ancestor direct import**: any strict ancestor `anc` of `target_dotted` is in `direct_imports`, OR `anc` itself was imported via `from grand import pkg` (`pkg in from_imports.get(grand, ())` where `f"{grand}.{pkg}" == anc` (without requiring `anc in known_modules`, for fail-closed symmetry on external/ignored subpackages)).
      3. **Strict ancestor wildcard import**: `"*" in from_imports.get(anc, ())` for any strict ancestor `anc`.
      4. **Legacy v2.0 catalog fallback**: `from_imports` key is absent from `data` AND any strict ancestor `anc` is in `imports`.
    * **Pure symbol imports** (e.g., `from zhiyi.sandbox import SandboxError` when querying `zhiyi.sandbox.backend`): `leaf != "SandboxError"`, `zhiyi.sandbox` not in `direct_imports`, `"*"` absent → **0 noise** (neither confirmed hit nor candidate).
  * `zhiyimap/cli.py` passes `include_import_details=True` to `extract_source_signals`, and when building `core_imported_modules` for `find_unreferenced_core_modules`, includes `f"{base}.{name}"` pairs from `from_imports` (for `name != "*"`) alongside `imports` so `from pkg import submod` eliminates false `unreferenced_modules` gaps without touching Unit 3 fingerprints.
* **Outside System (AI / Skill + Human)**:
  * Dynamic string-table loaders (`importlib.import_module`, `symbol_by_name`), runtime `__init__.py` variable shadowing of same-named submodule files, and manual triage of unconfirmed `parent_candidates`.

### 5.2 Affected Units & Files (v2.1.0)
* `zhiyimap/units/py_ast_signal_core.py` (+ `specs/py_ast_signal_core/{spec,design}.md`, `tests/test_py_ast_signal_core.py`): add `include_import_details: bool = False` (stdlib-only, zero-I/O, `CC <= 8`).
* `zhiyimap/units/catalog_query_core.py` (+ `specs/catalog_query_core/{spec,design}.md`, `tests/test_catalog_query_core.py`): derive `known_modules` from `catalog`, resolve confirmed hits vs. `parent_candidates`, render compact/JSON output with fail-closed `_validate_query_result` (stdlib-only, zero-I/O, `CC <= 8`).
* `zhiyimap/cli.py`: pass `include_import_details=True` and feed `from_imports` pairs into `core_imported_modules`.
* `pyproject.toml` & `zhiyimap/__init__.py`: bump version to `2.1.0`.
* **Zero changes**: `zhiyimap/units/reconcile_core.py` and Units 1, 2, 4, 5, 6, 7, 10.
