# Unit Spec: `catalog_query_core` (v2.2)

- **Unit**: `catalog_query_core` (Layer A — Immutable Core Floor)
- **Language**: Python 3.11+ (stdlib only, zero I/O)
- **Dependencies**: None
- **Complexity Ceiling**: `CC <= 8` (hard cap `<= 10`) per function

## Goal
Add deterministic severity-first sorting to `query_facts` so `--limit` never truncates top complexity/churn/cochange hotspots, and improve unknown-subcategory `ValueError` messages with close-match hints.

## Numbered Requirements
- **SPEC-CQC-01 (`sort_by` Parameter)**: Add keyword-only parameter `sort_by: str = "severity"` to `query_facts(..., sort_by: str = "severity")`. Strictly accept `"severity"` or `"id"`; raise `ValueError` on any other value or non-string.
- **SPEC-CQC-02 (Deterministic Severity Sorting)**: When `sort_by == "severity"`, sort matched facts within each requested subcategory before applying `limit`: `hotspots.complexity` by `data.get("cc", 0)` desc + `fact_id` asc; `git.churn` by `data.get("commits", 0)` desc + `fact_id` asc; `git.cochange` by `data.get("jaccard", 0.0)` desc + `fact_id` asc; all other subcategories by `fact_id` asc.
- **SPEC-CQC-03 (`sort_by="id"` Compatibility)**: When `sort_by == "id"`, preserve v2.1 ordering (ascending `fact_id` within each queried subcategory).
- **SPEC-CQC-04 (Close-Match Error Hints)**: Keep `ValueError` on unknown subcategory key in `_validate_single_key`, appending up to 3 close matches via `difflib.get_close_matches(key, sorted(subcategories.keys()), n=3, cutoff=0.5)` plus a hint to run `zhiyimap list`.

## Boundaries & Non-Goals
- Pure Python stdlib only, zero file I/O.
- Does NOT change `find_importers` or `list_subcategories` semantics.
