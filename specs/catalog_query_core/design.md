# Unit 9 Technical Design: `catalog_query_core` (v1.1)

- **Module**: `catalog_query_core.py`
- **Python**: 3.11+ (`from __future__ import annotations`)
- **Dependencies**: Python stdlib only (`json`). Zero file, network, or subprocess I/O; zero imports from Units 1–8.
- **Complexity Budget**: Every function and helper MUST stay strictly at `CC <= 8` (hard cap `<= 10`) under the AST McCabe formula:
  `1 + count(If, For, AsyncFor, While, Try, ExceptHandler, With, AsyncWith, IfExp, Match) + sum(max(0, len(values) - 1) for BoolOp)`.

## 1. Public Constants

```python
ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
ALLOWED_STATUSES: tuple[str, ...] = ("verified", "conflict", "gap", "stale", "unknown")
ALLOWED_FORMATS: frozenset[str] = frozenset({"compact", "json"})
DEFAULT_LIMIT: int = 50
```

Internal constants:

```python
_REQUIRED_RESULT_KEYS: frozenset[str] = frozenset(
    {"keys", "total_matched", "returned", "truncated", "facts"}
)
_IMPORTS_SUBCATEGORY: str = "interfaces.imports"
```

## 2. Public Function Signatures

```python
def list_subcategories(
    catalog: dict[str, object],
    *,
    scope: str | None = None,
    non_empty_only: bool = False,
) -> list[dict[str, object]]: ...

def query_facts(
    catalog: dict[str, object],
    keys: tuple[str, ...] | list[str],
    *,
    scope: str | None = None,
    path_prefix: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, object]: ...

def find_importers(
    catalog: dict[str, object],
    target: str,
    *,
    scope: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, object]: ...

def render_query_result(
    result: dict[str, object],
    *,
    fmt: str = "compact",
) -> str: ...
```

## 3. Fail-Closed Validation Contracts (All Raise `ValueError`)

Every public function validates all inputs up front and raises `ValueError` on any violation.

1. **`catalog`**:
   - Must be a `dict` containing key `"subcategories"`.
   - `catalog["subcategories"]` must be a `dict`.
   - Every key in `catalog["subcategories"]` must be a `str` with `key.strip() != ""` (non-empty, non-whitespace).
   - Every value in `catalog["subcategories"]` must be a `list`, and every element in that list must be a `dict`.
2. **`scope`**:
   - When `None`: valid (no scope filter).
   - Otherwise: must be a `str` in `ALLOWED_SCOPES`.
3. **`non_empty_only`**:
   - Must satisfy `isinstance(non_empty_only, bool)` (reject `int` like `0`/`1`, `str`, `None`).
4. **`keys`**:
   - Must be a `list` or `tuple` (`isinstance(keys, (list, tuple))` — reject bare `str`, `set`, `dict`, `None`) with `len(keys) > 0`.
   - Every element must be a `str` with `key.strip() != ""`.
   - Every element must exist in `catalog["subcategories"]` (fail-closed on unknown subcategory key so typos never silently return empty).
5. **`path_prefix`**:
   - When `None`: valid (no path filter).
   - Otherwise: must be a `str` with `path_prefix.strip() != ""`. Preserve the exact `path_prefix` string for prefix matching (do not strip).
6. **`target`** (for `find_importers`):
   - Must be a `str` with `target.strip() != ""` (reject `None`, non-`str`, `""`, whitespace-only).
   - After normalization (see Section 4.3), the resulting `target_dotted` must be non-empty; otherwise raise `ValueError` (e.g., `"./"`, `"/"`, `"///"`, `".py"`, `"./.py"`, `"__init__.py"`, `"/__init__.py"`, `"./__init__.py"`).
7. **`limit`**:
   - Must be an `int`, MUST NOT be a `bool` (`not isinstance(limit, bool)`), and must satisfy `limit >= 1`.
8. **`result`** (for `render_query_result`):
   - Must be a `dict`.
   - Must contain all keys in `_REQUIRED_RESULT_KEYS`: `{"keys", "total_matched", "returned", "truncated", "facts"}`.
   - `result["facts"]` must be a `list`.
   - `result["keys"]` must be a `list` or `tuple`.
9. **`fmt`**:
   - Must be a `str` in `ALLOWED_FORMATS`.

## 4. Behavioral Specifications

### 4.1 `list_subcategories`
- Validates `catalog`, `scope`, and `non_empty_only`.
- Iterates over `sorted(subcategories.keys())` (lexicographical order).
- For each subcategory:
  - Initializes `by_status = {status: 0 for status in ALLOWED_STATUSES}` (always all 5 keys: `"verified"`, `"conflict"`, `"gap"`, `"stale"`, `"unknown"`).
  - Iterates over facts in `subcategories[subcat]`:
    - If `scope is not None` and `fact.get("scope") != scope`: skip.
    - Increments `count`.
    - Reads `status = fact.get("status")`. If `isinstance(status, str)` and `status in by_status`, increments `by_status[status]`; otherwise increments `by_status["unknown"]`. This guarantees `sum(by_status.values()) == count`.
  - If `non_empty_only` is `True` and `count == 0`, omits this subcategory from the returned list.
  - Otherwise appends `{"subcategory": subcat, "count": count, "by_status": by_status}`.
- Returns `[]` when `catalog["subcategories"]` is empty or all entries are omitted.

### 4.2 `query_facts`
- Validates `catalog`, `scope`, `path_prefix`, `limit`, and `keys`.
- Deduplicates `keys` into `unique_keys: list[str]` while preserving first-seen order (never re-sorts `keys`).
- Does not mutate caller-provided `catalog` or `keys`.
- Iterates over `unique_keys` in order, and over each subcategory's fact list in order:
  - **Scope filter**: when `scope is not None`, requires `fact.get("scope") == scope`.
  - **Path prefix filter**: when `path_prefix is not None`, matches if either:
    1. `source_ref = fact.get("source_ref")` is not `None` and `str(source_ref).startswith(path_prefix)`, OR
    2. `data = fact.get("data")` is a `dict`, `data_path = data.get("path")` is not `None`, and `str(data_path).startswith(path_prefix)`.
    Non-dict `data` values (e.g., `None`, `list`, `str`) are safely ignored (do not raise).
  - **Fact deduplication**: deduplicates matching facts by `fact_id = fact.get("fact_id")` across routing views, multiple subcategories, and duplicate entries within a subcategory, preserving the first occurrence. If `fact_id is None` (missing/`None`), do not collapse distinct facts together.
- Computes:
  - `total_matched = len(matched)`
  - `facts = matched[:limit]`
  - `returned = len(facts)`
  - `truncated = total_matched > limit`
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

### 4.3 `find_importers` (v1.1)
- Validates `catalog`, `target`, `scope`, and `limit` up front (all fail-closed with `ValueError`).
- Does not mutate caller-provided `catalog`.
- **Target normalization (`_normalize_import_target`)**:
  1. Strip surrounding whitespace: `cleaned = target.strip()`.
  2. Strip all leading `"./"` and `"/"` prefixes repeatedly (e.g., `"./aider/exceptions.py"` -> `"aider/exceptions.py"`, `"/aider/exceptions.py"` -> `"aider/exceptions.py"`, `"././aider/exceptions.py"` -> `"aider/exceptions.py"`).
  3. If `cleaned.endswith(".py")`:
     - Strip trailing `".py"` and replace `"/"` with `"."`.
     - If the result ends with `".__init__"`, strip `".__init__"` (e.g., `"aider/coders/__init__.py"` -> `"aider.coders"`).
     - Else if the result equals `"__init__"`, treat as empty `""` (root `__init__.py` has no module name).
  4. Otherwise (does not end with `".py"`):
     - Strip any trailing `"/"` and replace `"/"` with `"."` (e.g., `"aider/exceptions"` or `"aider/exceptions/"` -> `"aider.exceptions"`; `"aider.exceptions"` -> `"aider.exceptions"`).
  5. If the normalized `target_dotted` is empty `""`, raise `ValueError`.
- **Subcategory lookup**:
  - Reads `import_facts = subcategories.get("interfaces.imports", [])`.
  - If `"interfaces.imports"` is absent from `catalog["subcategories"]`, returns an empty canonical query-result dict cleanly without raising an error.
- **Filtering & matching**:
  - Iterates over `import_facts` in order:
    - **Scope filter**: when `scope is not None`, requires `fact.get("scope") == scope`.
    - **Import match**: requires `data = fact.get("data")` to be a `dict` AND `imports = data.get("imports")` to be a `list` or `tuple` (a bare `str` is NOT valid and is ignored), containing at least one element `imp` that is a `str` matching either:
      - exact match: `imp == target_dotted`, OR
      - dotted submodule/symbol match: `imp.startswith(target_dotted + ".")`.
      - Dotted segment boundary: sibling prefixes such as `"aider.exceptions_extra"` MUST NOT match `target_dotted == "aider.exceptions"`.
      - Non-dict `data`, missing/non-sequence `imports`, and non-`str` entries inside `imports` are safely ignored (never raise).
  - **Fact deduplication**: deduplicates matched facts by `fact_id = fact.get("fact_id")`, preserving first occurrence. Facts with missing or `None` `fact_id` are NOT collapsed together.
- **Slicing & return shape**:
  - `total_matched = len(matched)`
  - `facts = matched[:limit]`
  - `returned = len(facts)`
  - `truncated = total_matched > limit`
  - Returns the exact canonical query-result dict so `render_query_result(result, fmt=...)` renders it seamlessly in both `"compact"` and `"json"` formats:
    ```python
    {
        "keys": ["interfaces.imports"],
        "scope": scope,
        "path_prefix": target_dotted,
        "total_matched": total_matched,
        "returned": returned,
        "truncated": truncated,
        "facts": facts,
    }
    ```

### 4.4 `render_query_result`
- Validates `result` and `fmt`.
- **`fmt == "json"`**:
  - Returns `json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False)`.
- **`fmt == "compact"`**:
  - **Header line**:
    - Base: `f"Query: {', '.join(str(k) for k in result['keys'])} | matched={result['total_matched']} returned={result['returned']}"`
    - If `result.get("scope")` is truthy (non-`None`, non-empty): append `f" scope={scope}"`.
    - If `result.get("path_prefix")` is truthy (non-`None`, non-empty): append `f" path={path_prefix}"`.
    - Note ordering: `scope=...` always precedes `path=...` when both are set.
  - **Body lines**:
    - If `result["returned"] == 0`: single body line `"(no matching facts)"`.
    - Otherwise, one line per fact in `result["facts"]`:
      `f"- [{fact_id}] ({scope}|{status}) {source_ref}: {summary}"`
      using defaults `fact.get("fact_id", "")`, `fact.get("scope", "")`, `fact.get("status", "unknown")`, `fact.get("source_ref", "")`, `fact.get("summary", "")`.
  - **Truncation footer**:
    - If `result["truncated"]` is truthy (`True`): append trailing line:
      `f"... truncated ({result['total_matched'] - result['returned']} more; increase --limit or narrow --path)"`
  - Join all lines with `"\n"` (no trailing newline).

## 5. Helper Decomposition & Cyclomatic Complexity Budget

All functions stay strictly at `CC <= 6` (comfortably below the `CC <= 8` target and `<= 10` cap):

| Function | Responsibility | Max AST CC |
|---|---|---|
| `_validate_subcategory_entry(subcat, facts)` | Validate one `(subcat, facts)` pair (`str.strip()`, `list` of `dict`) | 6 |
| `_validate_catalog(catalog)` | Validate `catalog` dict and `"subcategories"` mapping via `_validate_subcategory_entry` | 5 |
| `_validate_scope(scope)` | Validate `None` or `str in ALLOWED_SCOPES` | 4 |
| `_validate_path_prefix(path_prefix)` | Validate `None` or non-empty non-whitespace `str` | 4 |
| `_validate_limit(limit)` | Validate `int` (excluding `bool`) and `>= 1` | 4 |
| `_validate_format(fmt)` | Validate `str in ALLOWED_FORMATS` | 3 |
| `_validate_single_key(key, subcategories)` | Validate non-empty `str` key and membership in `subcategories` | 4 |
| `_validate_and_dedupe_keys(keys, subcategories)` | Validate non-empty `list`/`tuple`, call `_validate_single_key`, dedupe in order | 5 |
| `_summarize_subcategory(subcat, facts, scope)` | Filter by scope, count facts and 5-key `by_status` | 6 |
| `list_subcategories(catalog, *, scope=None, non_empty_only=False)` | Validate inputs, iterate sorted subcategories, apply `non_empty_only` | 5 |
| `_matches_path_prefix(fact, path_prefix)` | Check `source_ref` or `data["path"]` prefix match safely | 6 |
| `_fact_matches(fact, scope, path_prefix)` | Combine scope and path prefix predicates | 5 |
| `_append_unique_fact(fact, seen_ids, matched)` | Append fact if `fact_id` is `None` or unseen, recording non-`None` `fact_id` | 3 |
| `_collect_matching_facts(subcategories, unique_keys, scope, path_prefix)` | Collect matching facts across keys via `_append_unique_fact` | 5 |
| `query_facts(catalog, keys, *, scope=None, path_prefix=None, limit=DEFAULT_LIMIT)` | Validate inputs, collect, slice, build result dict | 1 |
| `_strip_leading_path_prefix(raw)` | Repeatedly strip leading `./` and `/` prefixes | 4 |
| `_strip_py_suffix(cleaned)` | Strip `.py`, convert `/` to `.`, strip `.__init__` (or bare `__init__` -> `""`) | 3 |
| `_normalize_import_target(target)` | Validate non-empty `str` target and normalize to non-empty `target_dotted` | 5 |
| `_import_matches(imp, target_dotted, prefix)` | Return `True` if `imp` is `str` matching `target_dotted` or `prefix` | 3 |
| `_fact_imports_target(fact, target_dotted)` | Safely inspect `data["imports"]` (`list`/`tuple`) and test via `_import_matches` | 5 |
| `_collect_importers(facts, target_dotted, scope)` | Filter `interfaces.imports` facts by scope and target, dedupe via `_append_unique_fact` | 5 |
| `find_importers(catalog, target, *, scope=None, limit=DEFAULT_LIMIT)` | Validate inputs, normalize target, collect, slice, build canonical query-result dict | 1 |
| `_validate_query_result(result)` | Validate `result` dict, required keys, `facts` list, `keys` sequence | 5 |
| `_render_compact_header(result)` | Build compact header with optional `scope=` and `path=` | 3 |
| `_format_fact_line(fact)` | Format a single `- [fact_id] (scope|status) source_ref: summary` line | 1 |
| `_render_compact(result)` | Assemble header, body (`(no matching facts)` or fact lines), truncation line | 4 |
| `render_query_result(result, *, fmt="compact")` | Validate `result`/`fmt` and dispatch to JSON or `_render_compact` | 2 |
