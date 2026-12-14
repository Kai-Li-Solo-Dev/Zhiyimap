# Unit Design: `report_verify_core` (v2.2)

- **Unit**: `report_verify_core` (Layer A — Immutable Core Floor)
- **Language / Runtime**: Python 3.11+, stdlib only (`dataclasses`, `re`), zero I/O
- **Dependencies**: None
- **Complexity Ceiling**: `CC <= 8` per function (hard cap `<= 10`)
- **Signed Decisions Honored**:
  - `d_v22_min_citations_default`: Default `min_citations=1` on `verify_report`, `--min-citations 0` opt-out, and independent malformed-citation fail-closed.

## File Scope

- **Product file (sole permitted target)**: `zhiyimap/units/report_verify_core.py`
- **No other files** in `zhiyimap/` may be created or modified by this unit.

## Non-Goals

- Does **not** alter `FACT_ID_PATTERN` or valid-token matching semantics.
- Does **not** perform any file, network, environment, or stdout/stderr I/O.
- Does **not** add CLI flags, argparse wiring, or GitHub Action configuration (handled in CLI/workflow layers).
- Does **not** attempt fuzzy repair, auto-correction, or partial extraction of malformed citations.
- Does **not** add external/third-party dependencies.
- Does **not** change existing `VerificationResult` field names, field order, or `extract_fact_ids_from_text` / `extract_fact_ids_from_report` return shapes.

## Design Notes

1. **Backward-Compatible `verify_report` Signature**:
   - `SPEC-RVC-01` adds keyword-only `min_citations: int = 1`, while `SPEC-RVC-04` preserves v2.1 compatibility.
   - Locking `verify_report(catalog, report, require_all_core_conflicts: bool = False, *, min_citations: int = 1)` satisfies `SPEC-RVC-01` (making `min_citations` strictly keyword-only with default `1`) while also keeping v2.1 positional calls `verify_report(catalog, report, True)` working without breakage.
2. **Malformed Bracketed Citation Detection (`SPEC-RVC-03`)**:
   - Compiled regex `_BRACKETED_CITATION_RE = re.compile(r"\[([a-z_]+\.[a-z_]+:[^\[\]\s]*)\]")`.
   - Any matched bracketed token whose inner body `m.group(1)` does **not** satisfy `_FACT_ID_RE.fullmatch(m.group(1))` is recorded verbatim as `m.group(0)` (e.g., `"[sub.cat:sub.cat:0123456789ab]"`, `"[sub.cat:badhash]"`, `"[sub.cat:0123456789ab#0]"`).
   - Non-citation bracketed text (e.g., `[1]`, `[TODO: fix]`, `[https://example.com]`) does not start with `[a-z_]+\.[a-z_]+:` and is ignored.
   - For `dict` reports, all string values outside `"cited_fact_ids"` are recursively scanned (mirroring `_collect_text_fact_ids`).
   - Results are deduplicated and lexicographically sorted into `tuple[str, ...]`.
   - Any non-empty `malformed_citations` forces `passed = False` independently of `min_citations` (including when `min_citations == 0`).
3. **Fail-Closed Verdict & Summary (`SPEC-RVC-02`, `SPEC-RVC-03`, `SPEC-RVC-04`)**:
   - `passed` is `True` iff all four hold:
     - `len(hallucinated_fact_ids) == 0`
     - `len(dropped_core_conflicts) == 0`
     - `len(malformed_citations) == 0`
     - `len(valid_cited_fact_ids) >= min_citations`
   - PASS summary remains verbatim v2.1:
     `"PASS: {n} valid citation(s), 0 hallucinated, 0 dropped core conflict(s)."`
   - FAIL summary joins active failure clauses with `"; "` prefixed by `"FAIL: "` and terminated with `"."`:
     - hallucinated: `"{n} hallucinated fact_id(s): {ids}"`
     - dropped: `"{n} dropped core conflict(s): {ids}"`
     - malformed: `"{n} malformed citation(s): {tokens}"`
     - insufficient: `"insufficient citations: {valid} valid < minimum {min_citations}"`

## Function List Lock

### Module Constants & Exports (`__all__`)

- `__all__ = ["FACT_ID_PATTERN", "VerificationResult", "extract_fact_ids_from_text", "extract_fact_ids_from_report", "verify_report"]`
- `FACT_ID_PATTERN: str` — **unchanged**: `r"(?<![A-Za-z0-9_.:#-])[a-z_]+\.[a-z_]+:[0-9a-f]{12}(?:#[1-9][0-9]*)?(?![A-Za-z0-9_.:#-])"`
- `_FACT_ID_RE: re.Pattern[str]` — compiled `FACT_ID_PATTERN`
- `_BRACKETED_CITATION_RE: re.Pattern[str]` — compiled `r"\[([a-z_]+\.[a-z_]+:[^\[\]\s]*)\]"`

### Public Data Model

#### `VerificationResult` (`@dataclass(frozen=True)`)
- Fields (order locked for positional compatibility):
  1. `passed: bool`
  2. `cited_fact_ids: tuple[str, ...]`
  3. `valid_cited_fact_ids: tuple[str, ...]`
  4. `hallucinated_fact_ids: tuple[str, ...]`
  5. `dropped_core_conflicts: tuple[str, ...]`
  6. `summary: str`
  7. `malformed_citations: tuple[str, ...] = ()`
- Method `to_dict(self) -> dict[str, object]`:
  - Returns dict with keys `"passed"`, `"cited_fact_ids"`, `"valid_cited_fact_ids"`, `"hallucinated_fact_ids"`, `"dropped_core_conflicts"`, `"malformed_citations"`, `"summary"` (all tuple fields serialized as `list[str]`).
  - Errors: None.
  - Budget: `CC <= 2`, zero I/O.

### Public Functions

1. `extract_fact_ids_from_text(report_text: str) -> tuple[str, ...]`
   - Returns sorted unique valid fact IDs matching `_FACT_ID_RE`.
   - Errors: `ValueError` if `not isinstance(report_text, str)`.
   - Budget: `CC <= 3`, zero I/O.

2. `extract_fact_ids_from_report(report: str | dict[str, object]) -> tuple[str, ...]`
   - Extracts sorted unique valid fact IDs from text or structured dict report (`cited_fact_ids` + recursive text scan of other fields).
   - Errors: `ValueError` if `report` is neither `str` nor `dict`, or if `report["cited_fact_ids"]` is malformed.
   - Budget: `CC <= 6`, zero I/O.

3. `verify_report(catalog: dict[str, object], report: str | dict[str, object], require_all_core_conflicts: bool = False, *, min_citations: int = 1) -> VerificationResult`
   - Validates inputs, extracts valid/hallucinated/malformed citations and dropped core conflicts, computes fail-closed `passed` and `summary`, and returns `VerificationResult`.
   - Errors:
     - `ValueError` if `not isinstance(require_all_core_conflicts, bool)`
     - `ValueError` if `min_citations` is a `bool`, not an `int`, or `< 0`
     - `ValueError` if `catalog` is not a `dict`, `catalog["facts_by_id"]` is invalid, or `catalog["subcategories"]` is invalid
     - `ValueError` if `report` is invalid (propagated from `extract_fact_ids_from_report`)
   - Budget: `CC <= 5`, zero I/O.

### Private Helper Functions

1. `_validate_min_citations(min_citations: object) -> int`
   - Rejects `bool`, non-`int`, or `< 0` with `ValueError`; returns `min_citations`.
   - Budget: `CC <= 4`, zero I/O.

2. `_partition_cited_ids(cited: tuple[str, ...], known_ids: set[str]) -> tuple[tuple[str, ...], tuple[str, ...]]`
   - Splits sorted `cited` into `(valid_cited, hallucinated)` preserving order.
   - Budget: `CC <= 4`, zero I/O.

3. `_extract_malformed_citations_from_report(report: str | dict[str, object]) -> tuple[str, ...]`
   - Extracts sorted unique malformed bracketed citation tokens from a `str` or `dict` report (ignoring `report["cited_fact_ids"]`, matching `_collect_text_fact_ids`).
   - Budget: `CC <= 6`, zero I/O.

4. `_collect_malformed_citations(value: object, found: set[str]) -> None`
   - Recursively walks `str`, `dict`, and `list`/`tuple` values, delegating strings to `_scan_malformed_citations_in_text`.
   - Budget: `CC <= 6`, zero I/O.

5. `_scan_malformed_citations_in_text(text: str, found: set[str]) -> None`
   - Iterates `_BRACKETED_CITATION_RE.finditer(text)`; adds `m.group(0)` to `found` whenever `_FACT_ID_RE.fullmatch(m.group(1)) is None`.
   - Budget: `CC <= 4`, zero I/O.

6. `_extract_explicit_cited_ids(report: dict[str, object]) -> set[str]` *(existing, unchanged)*
   - Budget: `CC <= 6`, zero I/O.

7. `_collect_text_fact_ids(value: object, found: set[str]) -> None` *(existing, unchanged)*
   - Budget: `CC <= 6`, zero I/O.

8. `_validate_facts_by_id(facts_by_id: object) -> dict[str, dict[str, object]]` *(existing, unchanged)*
   - Budget: `CC <= 6`, zero I/O.

9. `_extract_subcategory_core_conflicts(catalog: dict[str, object]) -> set[str]` *(existing, unchanged)*
   - Budget: `CC <= 6`, zero I/O.

10. `_collect_core_conflict_ids_from_entries(entries: list[object]) -> set[str]` *(existing, unchanged)*
    - Budget: `CC <= 5`, zero I/O.

11. `_collect_required_core_conflicts(facts_by_id: dict[str, dict[str, object]], catalog: dict[str, object]) -> set[str]` *(existing, unchanged)*
    - Budget: `CC <= 4`, zero I/O.

12. `_build_summary(passed: bool, valid_cited: tuple[str, ...], hallucinated: tuple[str, ...], dropped: tuple[str, ...], malformed: tuple[str, ...], min_citations: int) -> str` *(extended)*
    - Formats PASS or FAIL summary string including malformed citation and insufficient citation clauses.
    - Budget: `CC <= 6`, zero I/O.
