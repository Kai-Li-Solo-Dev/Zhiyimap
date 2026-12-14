# Unit Spec: `report_verify_core` (v2.2)

- **Unit**: `report_verify_core` (Layer A — Immutable Core Floor)
- **Language**: Python 3.11+ (stdlib only, zero I/O)
- **Dependencies**: None
- **Complexity Ceiling**: `CC <= 8` (hard cap `<= 10`) per function

## Goal
Harden `zhiyimap/units/report_verify_core.py` so zero-citation and structurally malformed-citation AI reports cannot silently pass verification, while preserving full v2.1 backward compatibility when `min_citations=0` and citations are well-formed.

## Numbered Requirements
- **SPEC-RVC-01 (`min_citations` Floor)**: Add keyword-only parameter `min_citations: int = 1` to `verify_report(catalog, report, *, require_all_core_conflicts: bool = False, min_citations: int = 1)`. Reject `bool` or negative integers (`min_citations < 0`) with `ValueError`.
- **SPEC-RVC-02 (Zero / Insufficient Citations Fail-Closed)**: When `len(valid_cited_fact_ids) < min_citations`, set `passed = False` and include an explicit insufficient-citations message in `summary`.
- **SPEC-RVC-03 (Independent Malformed-Citation Fail-Closed)**: Detect structurally malformed bracketed citation tokens in report text (e.g., duplicated prefix `[sub.cat:sub.cat:0123456789ab]` or `[sub.cat:badhash]` where a bracketed token starts with `[a-z_]+.[a-z_]+:` but does NOT match valid `FACT_ID_PATTERN`). Expose `malformed_citations: tuple[str, ...] = ()` on `VerificationResult` (included in `to_dict()`), and ALWAYS set `passed = False` whenever `malformed_citations` is non-empty — even if `min_citations == 0`.
- **SPEC-RVC-04 (Backward Compatibility)**: Preserve all existing exports (`FACT_ID_PATTERN`, `VerificationResult`, `extract_fact_ids_from_text`, `extract_fact_ids_from_report`, `verify_report`), existing `VerificationResult` fields, and exact v2.1 behavior when `min_citations=0` and no malformed citations exist.

## Boundaries & Non-Goals
- Pure Python stdlib only, zero file I/O.
- Does NOT alter `FACT_ID_PATTERN` valid-token matching.
