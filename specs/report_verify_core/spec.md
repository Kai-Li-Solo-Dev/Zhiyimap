# Unit 10 Spec: `report_verify_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only: `dataclasses`, `re`; zero file/network/subprocess I/O, zero imports of Units 1–9)
- **Role in Architecture**: Independent post-AI deterministic verifier. Accepts the canonical `catalog` dict produced by Unit 8 (`reconcile_core`) and an AI-generated blind-spot report (either Markdown/plain text `str` or structured JSON `dict`), and enforces fail-closed verification of:
  1. **Zero hallucinated `fact_id`s** (every cited `fact_id` exists in `catalog["facts_by_id"]`), and
  2. **Zero dropped `core` conflicts** (every `scope == "core"` `status == "conflict"` fact in the catalog is explicitly cited in the report).

## Constants & Valid Inputs
- `FACT_ID_PATTERN = r"(?<![A-Za-z0-9_.:#-])[a-z_]+\.[a-z_]+:[0-9a-f]{12}(?:#[1-9][0-9]*)?(?![A-Za-z0-9_.:#-])"`

## Output Contract: `VerificationResult` (frozen dataclass)
- `passed: bool` — `True` iff `len(hallucinated_fact_ids) == 0` and `len(dropped_core_conflicts) == 0`
- `cited_fact_ids: tuple[str, ...]` — sorted unique cited `fact_id`s extracted from `report`
- `valid_cited_fact_ids: tuple[str, ...]` — sorted subset of `cited_fact_ids` present in `catalog["facts_by_id"]`
- `hallucinated_fact_ids: tuple[str, ...]` — sorted subset of `cited_fact_ids` NOT present in `catalog["facts_by_id"]`
- `dropped_core_conflicts: tuple[str, ...]` — sorted `fact_id`s of `core` conflicts in `catalog` missing from `cited_fact_ids`
- `summary: str` — deterministic human-readable verdict (`"PASS: ..."` or `"FAIL: ..."`)
- Method `to_dict(self) -> dict[str, object]`: returns JSON-serializable dict converting all tuples to lists.

## Required Pure Functions

1. `extract_fact_ids_from_text(report_text: str) -> tuple[str, ...]`
   - **Fail-closed (`ValueError`)**: `report_text` is not a `str`.
   - Finds all matches of `FACT_ID_PATTERN` in `report_text` and returns sorted unique `tuple[str, ...]`.

2. `extract_fact_ids_from_report(report: str | dict[str, object]) -> tuple[str, ...]`
   - **Fail-closed (`ValueError`)**:
     - `report` is neither `str` nor `dict`.
     - If `report` is a `dict` containing key `"cited_fact_ids"`, its value must be a `list` or `tuple` of non-empty non-whitespace `str`; otherwise raise `ValueError`.
   - If `report` is `str`: returns `extract_fact_ids_from_text(report)`.
   - If `report` is `dict`:
     - Collects any explicit entries from `report.get("cited_fact_ids")` (stripped `str`, preserved verbatim so even non-matching fake IDs like `"fake:123"` are caught as hallucinated).
     - Recursively traverses all other values (`dict`, `list`, `tuple`, `str`) in `report` and unions all `FACT_ID_PATTERN` matches found inside string values.
     - Returns sorted unique `tuple[str, ...]`.

3. `verify_report(catalog: dict[str, object], report: str | dict[str, object]) -> VerificationResult`
   - **Fail-closed (`ValueError`)**:
     - `catalog` is not a `dict` or missing `"facts_by_id"` or `catalog["facts_by_id"]` is not a `dict` mapping non-empty `str` keys to `dict` values.
     - If `"subcategories"` is present in `catalog`, it must be a `dict` (and if `"reconcile.core_conflicts"` is present inside it, it must be a `list` of `dict`s).
     - `report` fails `extract_fact_ids_from_report`.
   - Collects `known_ids = set(catalog["facts_by_id"].keys())`.
   - Collects `required_core_conflicts: set[str]`:
     - Every `fact_id` in `catalog["facts_by_id"]` whose fact dict has `scope == "core"` and `status == "conflict"`.
     - Unioned with any non-empty `str` `fact_id` present in `catalog["subcategories"].get("reconcile.core_conflicts", [])` (when `"subcategories"` is present).
   - Extracts `cited = extract_fact_ids_from_report(report)`.
   - Computes:
     - `valid_cited = tuple(fid for fid in cited if fid in known_ids)`
     - `hallucinated = tuple(fid for fid in cited if fid not in known_ids)`
     - `dropped = tuple(sorted(required_core_conflicts - set(cited)))`
     - `passed = (len(hallucinated) == 0) and (len(dropped) == 0)`
   - Builds deterministic `summary` string and returns frozen `VerificationResult`.

- Keep EVERY function strictly at cyclomatic complexity `<= 10`.
## v2.0 Addendum — Skill-Flexible Verification Mode (`require_all_core_conflicts`)
- Update `verify_report` signature with an optional keyword parameter:
  `require_all_core_conflicts: bool = False`
  - Validate `isinstance(require_all_core_conflicts, bool)` (raise `ValueError` otherwise).
  - **Default (`require_all_core_conflicts=False`)**: Pure 0-hallucination citation verification! Every `[subcategory:fact_id]` cited in the report MUST exist in the catalog (and any hallucinated citation fails verification), while `dropped_core_conflicts` is returned as `()` (empty tuple) and does NOT fail verification. This supports task-focused Skills (PR review, bug investigation, selective structure maps) where the AI is not forced to dump unrelated repo conflicts.
  - **Strict audit mode (`require_all_core_conflicts=True`)**: Preserves the exact v1.0 behavior, checking that every `core`-scoped `status == "conflict"` fact in the catalog is cited in the report and failing if any are dropped.
- Keep AST McCabe `CC <= 8` for every function/helper.
