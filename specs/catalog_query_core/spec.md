# Unit 9 Spec: `catalog_query_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only: `json`; zero file/network/subprocess I/O, zero imports of Units 1–8)
- **Role in Architecture**: Pure selective-pull query and rendering engine for the CLI `list` and `get <keys...> [--scope] [--path] [--limit] [--format compact|json]` commands. Consumes the canonical `catalog` dict produced by Unit 8 (`reconcile_core`) so upper-layer AI agents pull only 2–5 targeted subcategories instead of dumping the full catalog.

## Constants & Valid Inputs
- `ALLOWED_SCOPES = frozenset({"core", "tests", "examples", "docs"})`
- `ALLOWED_STATUSES = ("verified", "conflict", "gap", "stale", "unknown")`
- `ALLOWED_FORMATS = frozenset({"compact", "json"})`
- `DEFAULT_LIMIT = 50`

## Catalog Validation Contract (Fail-Closed `ValueError`)
- `catalog` must be a `dict` containing key `"subcategories"` whose value is a `dict` mapping non-empty `str` keys to `list`s of `dict` fact records; otherwise raise `ValueError`.
- `scope`: when not `None`, must be a `str` in `ALLOWED_SCOPES`; otherwise raise `ValueError`.
- `path_prefix`: when not `None`, must be a non-empty non-whitespace `str`; otherwise raise `ValueError`.
- `limit`: must be an `int` (excluding `bool`) and `>= 1`; otherwise raise `ValueError`.
- `fmt`: must be a `str` in `ALLOWED_FORMATS`; otherwise raise `ValueError`.

## Required Pure Functions

1. `list_subcategories(catalog: dict[str, object], *, scope: str | None = None, non_empty_only: bool = False) -> list[dict[str, object]]`
   - **Fail-closed (`ValueError`)**: invalid `catalog`, invalid `scope`, or `non_empty_only` is not `bool`.
   - Iterates over `sorted(catalog["subcategories"].keys())`:
     - Filters facts in that subcategory by `fact.get("scope") == scope` when `scope is not None`.
     - Computes `count` and fixed 5-key `by_status` counts (`verified`, `conflict`, `gap`, `stale`, `unknown`).
     - If `non_empty_only` is `True` and `count == 0`, omit the entry.
   - Returns list of `{"subcategory": subcat, "count": count, "by_status": by_status}`.

2. `query_facts(catalog: dict[str, object], keys: tuple[str, ...] | list[str], *, scope: str | None = None, path_prefix: str | None = None, limit: int = DEFAULT_LIMIT) -> dict[str, object]`
   - **Fail-closed (`ValueError`)**:
     - Invalid `catalog`, `scope`, `path_prefix`, or `limit`.
     - `keys` is not a non-empty `tuple` or `list` of non-empty non-whitespace `str`.
     - Any key in `keys` is NOT present in `catalog["subcategories"]` (fail-closed on unknown subcategory key so typos never silently return empty).
   - Deduplicates `keys` while preserving first-seen order.
   - Collects matching facts across the requested keys in key order, deduplicating by `fact.get("fact_id")` (preserving first occurrence):
     - Scope filter: if `scope is not None`, require `fact.get("scope") == scope`.
     - Path prefix filter: if `path_prefix is not None`, match when `str(fact.get("source_ref", "")).startswith(path_prefix)` OR (isinstance `data` dict and `str(data.get("path", "")).startswith(path_prefix)`).
   - Computes `total_matched = len(matched)`, slices `facts = matched[:limit]`, `returned = len(facts)`, `truncated = total_matched > limit`.
   - Returns:
     ```python
     {
         "keys": unique_keys,
         "scope": scope,
         "path_prefix": path_prefix,
         "total_matched": total_matched,
         "returned": returned,
         "truncated": truncated,
         "facts": facts,
     }
     ```

3. `render_query_result(result: dict[str, object], *, fmt: str = "compact") -> str`
   - **Fail-closed (`ValueError`)**: `result` is not a `dict` or missing any of `{"keys", "total_matched", "returned", "truncated", "facts"}` (or `facts` is not a `list`), or `fmt` not in `ALLOWED_FORMATS`.
   - If `fmt == "json"`: returns `json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False)`.
   - If `fmt == "compact"`:
     - Header line: `f"Query: {', '.join(keys)} | matched={total_matched} returned={returned}"` (append `f" scope={scope}"` if `scope` is set, and `f" path={path_prefix}"` if `path_prefix` is set).
     - One line per fact: `f"- [{fact_id}] ({scope}|{status}) {source_ref}: {summary}"`.
     - If `returned == 0`: single body line `"(no matching facts)"`.
     - If `truncated` is `True`: trailing line `f"... truncated ({total_matched - returned} more; increase --limit or narrow --path)"`.
     - Joined with `"\n"`.

- Keep EVERY function strictly at cyclomatic complexity `<= 10`.

## v1.1 Addendum: Reverse Import Query (`find_importers`)
- Add pure function `find_importers(catalog: dict[str, object], target: str, *, scope: str | None = None, limit: int = DEFAULT_LIMIT) -> dict[str, object]`:
  - **Fail-closed (`ValueError`)**: invalid `catalog`, `target` is not a non-empty non-whitespace `str`, invalid `scope`, or invalid `limit`.
  - Normalize `target` to canonical dotted module `target_dotted`:
    - Strip surrounding whitespace and leading `./` or `/`.
    - If it ends with `.py`, strip `.py` and replace `/` with `.`; if the result ends with `.__init__`, strip `.__init__`.
    - Otherwise replace `/` with `.` if `/` is present.
    - If `target_dotted` is empty after normalization, raise `ValueError`.
  - Scan `catalog["subcategories"].get("interfaces.imports", [])` (if `"interfaces.imports"` is absent, return empty result cleanly without error).
  - Filter by `scope` when `scope is not None`.
  - Match any fact whose `data` is a `dict` and `data.get("imports")` is a `list`/`tuple` containing at least one string `imp` where `imp == target_dotted` or `imp.startswith(target_dotted + ".")`.
  - Deduplicate matched facts by `fact_id` (preserving order), slice to `limit`, and return the exact canonical query-result dict:
    `{"keys": ["interfaces.imports"], "scope": scope, "path_prefix": target_dotted, "total_matched": total_matched, "returned": returned, "truncated": truncated, "facts": facts}`
    so `render_query_result(result, fmt=...)` renders it seamlessly in both `"compact"` and `"json"` formats.
