# Unit 8 Spec: `reconcile_core` (v1.1 — Unit 3 `data["symbols"]` Seam Aligned)

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only: `collections`, `dataclasses`, `hashlib`; zero file/network/subprocess I/O, zero imports of Units 1–7)
- **Role in Architecture**: Single canonical normalization and cross-category reconciliation engine. Accepts 9-field raw signals from Units 2–7 (as frozen dataclasses/objects or plain dicts), computes canonical `fingerprint = sha256(utf-8)[:12]` and collision-free `fact_id`, executes core-only cross-category gap reconciliation (`hotspot_x_churn`, `hotspot_x_unreferenced`, `spec_x_interface`), routes `core` conflicts/stale/unknowns vs `non_core_flags`, and outputs the canonical JSON-serializable catalog dictionary consumed by Units 9 (`catalog_query_core`) and 10 (`report_verify_core`).

## Constants & Valid Inputs
- `ALLOWED_SCOPES = frozenset({"core", "tests", "examples", "docs"})`
- `ALLOWED_STATUSES = frozenset({"verified", "conflict", "gap", "stale", "unknown"})`
- `CATALOG_SCHEMA_VERSION = "1.0"`

## Output Contract: `Fact` (frozen dataclass)
Canonical 10-field fact record:
- `fact_id: str` — deterministic ID (`f"{subcategory}:{fingerprint}"`, or `f"{subcategory}:{fingerprint}#{n}"` for 2nd+ collision)
- `category: str`
- `subcategory: str`
- `scope: str` — in `ALLOWED_SCOPES`
- `status: str` — in `ALLOWED_STATUSES`
- `source_ref: str`
- `summary: str`
- `fingerprint: str` — 12 lowercase hex chars (`sha256(raw_fingerprint_input.encode("utf-8"))[:12]`)
- `join_keys: tuple[str, ...]`
- `data: dict[str, object]`
- Method `to_dict(self) -> dict[str, object]`: returns JSON-serializable dict with `join_keys` converted to `list[str]` and shallow-copied `data`.

## Required Pure Functions

1. `compute_fingerprint(raw_fingerprint_input: str) -> str`
   - **Fail-closed (`ValueError`)**: `raw_fingerprint_input` is not a non-empty `str`.
   - Returns `hashlib.sha256(raw_fingerprint_input.encode("utf-8")).hexdigest()[:12]`.

2. `normalize_raw_signal(raw: object) -> Fact`
   - Accepts either a `dict` with the 9 required keys OR any object exposing the 9 attributes (`category`, `subcategory`, `scope`, `status`, `source_ref`, `summary`, `join_keys`, `raw_fingerprint_input`, `data`).
   - **Fail-closed (`ValueError`)**:
     - Missing any of the 9 fields.
     - `category`, `subcategory`, `source_ref`, `summary`, `raw_fingerprint_input` is not a non-empty non-whitespace `str`.
     - `scope` not in `ALLOWED_SCOPES`.
     - `status` not in `ALLOWED_STATUSES`.
     - `join_keys` is not a `tuple` or `list` of `str`.
     - `data` is not a `dict`.
   - Computes `fingerprint = compute_fingerprint(raw_fingerprint_input)` and `fact_id = f"{subcategory}:{fingerprint}"`.
   - Returns frozen `Fact` (with `join_keys` normalized to `tuple[str, ...]`).

3. `reconcile_catalog(raw_signals: tuple[object, ...] | list[object], *, repo_name: str = "") -> dict[str, object]`
   - **Fail-closed (`ValueError`)**:
     - `raw_signals` is not a `tuple` or `list`.
     - `repo_name` is not a `str`.
     - Any element fails `normalize_raw_signal`.
   - **Deduplication & Deterministic ID Disambiguation**:
     - Normalize all upstream `raw_signals`.
     - Deduplicate exact duplicates sharing `(subcategory, scope, source_ref, fingerprint)` (keeping the first after sorting deterministically by `(subcategory, scope, source_ref, fingerprint, summary)`).
     - If multiple distinct facts still share the same base `(subcategory, fingerprint)`, assign `f"{subcategory}:{fingerprint}"` to the first and `f"{subcategory}:{fingerprint}#2"`, `#3`, ... to subsequent ones in deterministic sort order.
   - **Core-Only Cross-Category Reconciliation (`subcategory="reconcile.core_gaps"`, `category="reconcile"`, `scope="core"`, `status="gap"`)**:
     - Extract file path for a fact via helper: `data["path"]` if non-empty `str`, else `source_ref.split(":", 1)[0]`.
     - **Rule A (`hotspot_x_churn`)**: For every `core` file that appears in BOTH `hotspots.complexity` (`scope == "core"`) AND `git.churn` (`scope == "core"`), emit 1 synthesized `Fact`:
       - `source_ref = path`, `join_keys = (path,)`
       - `raw_fingerprint_input = f"reconcile.core_gaps|hotspot_x_churn|{path}"`
       - `data = {"kind": "hotspot_x_churn", "path": path, "hotspot_count": int, "max_cc": int, "commit_count": int, "evidence_fact_ids": sorted_ids}`
     - **Rule B (`hotspot_x_unreferenced`)**: For every `core` file that appears in BOTH `hotspots.complexity` (`scope == "core"`) AND `verification.unreferenced_modules` (`scope == "core"`), emit 1 synthesized `Fact`:
       - `source_ref = path`, `join_keys = (path,)`
       - `raw_fingerprint_input = f"reconcile.core_gaps|hotspot_x_unreferenced|{path}"`
       - `data = {"kind": "hotspot_x_unreferenced", "path": path, "hotspot_count": int, "max_cc": int, "evidence_fact_ids": sorted_ids}`
     - **Rule C (`spec_x_interface`)**: Only runs if at least 1 `core` `arch_specs.symbols` fact exists. Collect the union `spec_symbols: set[str]` of all strings in `data.get("symbols", [])` across all `core` `arch_specs.symbols` facts. For every `core` file with one or more `interfaces.public_api` facts, collect its `public_symbols` from:
       - `data.get("name")` or `data.get("symbol")` (if non-empty `str`), AND
       - `data.get("symbols")` (if `list` or `tuple` of `str`, normalizing each signature entry by stripping leading `"async def "`, `"def "`, or `"class "` and splitting before `"("` so `"def foo(x)"` -> `"foo"` and `"class Bar"` -> `"Bar"`).
       - Candidate identifiers for matching against `spec_symbols`: `{rel_path, rel_path.rsplit("/", 1)[-1], module_name (if present), *public_symbols}`.
       - If NONE of those candidates appears in `spec_symbols`, emit 1 synthesized `Fact`:
         - `source_ref = path`, `join_keys = (path, *sorted_public_symbols)`
         - `raw_fingerprint_input = f"reconcile.core_gaps|spec_x_interface|{path}"`
         - `data = {"kind": "spec_x_interface", "path": path, "public_symbols": sorted_public_symbols, "evidence_fact_ids": sorted_ids}`
   - **Canonical Catalog Output (`dict[str, object]`)**:
     - `all_facts`: all deduplicated upstream facts + synthesized `reconcile.core_gaps` facts, stored in `facts_by_id` (keys sorted lexicographically by `fact_id`).
     - `subcategories`: sorted dict mapping each present `subcategory` to its list of `fact.to_dict()` (sorted by `fact_id`), PLUS these deterministic routing views (always present, even if empty `[]`):
       - `"reconcile.core_gaps"`: synthesized cross-category core gap facts (sorted by `fact_id`)
       - `"reconcile.core_conflicts"`: all `scope == "core"` facts with `status == "conflict"` (sorted by `fact_id`)
       - `"reconcile.core_stale"`: all `scope == "core"` facts with `status == "stale"` (sorted by `fact_id`)
       - `"reconcile.core_unknowns"`: all `scope == "core"` facts with `status == "unknown"` (sorted by `fact_id`)
       - `"reconcile.non_core_flags"`: all `scope != "core"` facts with `status in {"conflict", "gap", "stale", "unknown"}` (sorted by `fact_id`)
     - `summary`:
       - `"total_facts"`: `len(all_facts)`
       - `"by_scope"`: fixed 4-key dict `{"core": ..., "tests": ..., "examples": ..., "docs": ...}`
       - `"by_status"`: fixed 5-key dict `{"verified": ..., "conflict": ..., "gap": ..., "stale": ..., "unknown": ...}`
       - `"core_conflicts"`: `len(subcategories["reconcile.core_conflicts"])`
       - `"core_gaps"`: count of all `scope == "core"` facts with `status == "gap"` (upstream + synthesized)
       - `"core_cross_gaps"`: `len(subcategories["reconcile.core_gaps"])`
       - `"core_stale"`: `len(subcategories["reconcile.core_stale"])`
       - `"core_unknowns"`: `len(subcategories["reconcile.core_unknowns"])`
       - `"non_core_flags"`: `len(subcategories["reconcile.non_core_flags"])`

- Keep EVERY function strictly at cyclomatic complexity `<= 10`.
## v2.0 Addendum — Pure-Fact Reconciliation (Zero False Gaps on Spec-less Repos)
- **No `spec_x_interface` spam when repo has no architecture specs**:
  - In `reconcile_catalog`, check whether there are ANY `core`-scoped facts in `arch_specs.maps` or `arch_specs.symbols`.
  - If NO `core`-scoped `arch_specs.*` facts exist in the catalog (meaning the target repository does not maintain architecture spec documents), emit **ZERO** `spec_x_interface` cross-gaps in `reconcile.core_gaps`!
  - If `core`-scoped `arch_specs.*` facts DO exist, preserve the existing `spec_x_interface` gap detection unchanged.
- Keep objective `hotspot_x_churn` and `hotspot_x_unreferenced` (now clean because Unit 3 v2.0 only emits truly unreferenced modules) intact.
- Keep AST McCabe `CC <= 8` for every function/helper.
