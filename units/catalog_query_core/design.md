# Unit Design: `catalog_query_core` (v2.2)

- **Unit**: `catalog_query_core` (Layer A — Immutable Core Floor)
- **Language**: Python 3.11+ (stdlib only: `__future__`, `difflib`, `json`; zero I/O)
- **Dependencies**: None
- **Complexity Ceiling**: `CC <= 8` per function (hard cap `<= 10`)

## File Scope
- **Allowed Target File**: `zhiyimap/units/catalog_query_core.py`
- **No New Files / No External Dependencies**: All changes stay within the single existing module.

## Non-Goals
- Does **not** perform any filesystem, network, subprocess, or environment I/O.
- Does **not** introduce third-party dependencies.
- Does **not** change the signatures, return shapes, or semantics of `list_subcategories`, `find_importers`, or `render_query_result`.
- Does **not** change the return dict schema of `query_facts` (`keys`, `scope`, `path_prefix`, `total_matched`, `returned`, `truncated`, `facts`).
- Does **not** reorder requested `keys` in multi-subcategory queries; sorting applies strictly within each requested subcategory in the order `keys` were supplied.
- Does **not** sort across subcategory boundaries or alter cross-subcategory `fact_id` deduplication semantics.
- Does **not** expose new public functions or public constants outside the existing exports.

## Decision Alignment
- Aligns with confirmed repo decision `d_v22_cli_decide` (`--sort` CLI flag delegates to `query_facts(..., sort_by=...)`).
- No signed decisions are overridden or widened.

## Design Notes
1. **Constants (private)**:
   - `_ALLOWED_SORT_BY: frozenset[str] = frozenset({"severity", "id"})`
   - `_SEVERITY_FIELD_BY_SUBCATEGORY: dict[str, tuple[str, int | float]] = {"hotspots.complexity": ("cc", 0), "git.churn": ("commits", 0), "git.cochange": ("jaccard", 0.0)}`
2. **Per-Subcategory Sorting Before `limit` (SPEC-CQC-02 & SPEC-CQC-03)**:
   - For each deduplicated key in `unique_keys`, filter matching facts (`_fact_matches`), sort that subcategory's matched slice via `_sort_subcategory_facts(key, subcat_facts, sort_by)`, and append unique facts via `_append_unique_fact`.
   - When `sort_by == "severity"` and `key` is in `_SEVERITY_FIELD_BY_SUBCATEGORY`, sort by `(-_extract_severity_metric(fact, field, default), _fact_id_key(fact))`.
   - When `sort_by == "severity"` for any other subcategory, or when `sort_by == "id"`, sort by `_fact_id_key(fact)` ascending.
   - `limit` slicing (`matched[:limit]`) occurs after all requested subcategories have been filtered, sorted, and deduplicated.
   - Non-dict `data`, missing metric fields, `bool` values, or non-numeric values fall back safely to the subcategory's numeric default (`0` or `0.0`) so sorting never raises `TypeError`.
3. **Close-Match Unknown Key Errors (SPEC-CQC-04)**:
   - `_validate_single_key` delegates unknown-key message construction to `_format_unknown_key_error(key, subcategories)`.
   - Computes `difflib.get_close_matches(key, sorted(subcategories.keys()), n=3, cutoff=0.5)`.
   - Preserves the `"unknown subcategory key: {key!r}"` prefix, appends `"; did you mean: <m1>, <m2>, <m3>?"` when matches exist, and always appends the hint to run `'zhiyimap list'`.

## Function List Lock

### Preserved Public Exports (Unchanged Signatures & Semantics)
| Function | Signature | Return Type | Error Behavior | Complexity |
|---|---|---|---|---|
| `list_subcategories` | `(catalog: dict[str, object], *, scope: str \| None = None, non_empty_only: bool = False)` | `list[dict[str, object]]` | `ValueError` on invalid catalog/scope/non_empty_only | Unchanged (`<= 8`) |
| `find_importers` | `(catalog: dict[str, object], target: str, *, scope: str \| None = None, limit: int = DEFAULT_LIMIT)` | `dict[str, object]` | `ValueError` on invalid catalog/target/scope/limit | Unchanged (`<= 8`) |
| `render_query_result` | `(result: dict[str, object], *, fmt: str = "compact")` | `str` | `ValueError` on invalid result/fmt | Unchanged (`<= 8`) |

### Preserved Public Constants (Unchanged)
- `ALLOWED_SCOPES: frozenset[str]`
- `ALLOWED_STATUSES: tuple[str, ...]`
- `ALLOWED_FORMATS: frozenset[str]`
- `DEFAULT_LIMIT: int`

### Updated Public Function
| Function | Signature | Return Type | Error Behavior | Complexity |
|---|---|---|---|---|
| `query_facts` | `(catalog: dict[str, object], keys: tuple[str, ...] \| list[str], *, scope: str \| None = None, path_prefix: str \| None = None, limit: int = DEFAULT_LIMIT, sort_by: str = "severity")` | `dict[str, object]` (`keys`, `scope`, `path_prefix`, `total_matched`, `returned`, `truncated`, `facts`) | Raises `ValueError` on invalid `catalog`, `scope`, `path_prefix`, `limit`, `sort_by` (non-string or not in `{"severity", "id"}`), or `keys` (unknown key includes up to 3 close matches + `zhiyimap list` hint) | `CC <= 8` (target `1`) |

### New / Updated Private Helpers
| Helper | Signature | Return Type | Error Behavior | Complexity |
|---|---|---|---|---|
| `_validate_sort_by` *(new)* | `(sort_by: object)` | `None` | Raises `ValueError` if `not isinstance(sort_by, str)` or `sort_by not in _ALLOWED_SORT_BY` | `CC <= 8` (target `3`) |
| `_format_unknown_key_error` *(new)* | `(key: str, subcategories: dict[str, list[dict[str, object]]])` | `str` | Pure formatter; never raises on valid inputs; uses `difflib.get_close_matches(key, sorted(subcategories.keys()), n=3, cutoff=0.5)` and always includes `zhiyimap list` hint | `CC <= 8` (target `2`) |
| `_validate_single_key` *(updated)* | `(key: object, subcategories: dict[str, list[dict[str, object]]])` | `str` | Raises `ValueError` on non-string/blank key or unknown key (message from `_format_unknown_key_error`) | `CC <= 8` (target `4`) |
| `_fact_id_key` *(new)* | `(fact: dict[str, object])` | `str` | Pure key extractor; returns `""` when `fact.get("fact_id") is None`, else `str(fact["fact_id"])` | `CC <= 8` (target `2`) |
| `_extract_severity_metric` *(new)* | `(fact: dict[str, object], field: str, default: float)` | `float` | Pure metric extractor; returns `float(default)` when `data` is not a dict or `data.get(field)` is missing, `bool`, or non-numeric; otherwise `float(raw)` | `CC <= 8` (target `4`) |
| `_sort_subcategory_facts` *(new)* | `(subcat: str, facts: list[dict[str, object]], sort_by: str)` | `list[dict[str, object]]` | Pure deterministic sort; returns new list ordered by `(-metric, fact_id)` for severity-mapped subcategories when `sort_by == "severity"`, else by `fact_id` ascending | `CC <= 8` (target `3`) |
| `_collect_matching_facts` *(updated)* | `(subcategories: dict[str, list[dict[str, object]]], unique_keys: list[str], scope: str \| None, path_prefix: str \| None, sort_by: str)` | `list[dict[str, object]]` | Filters each requested subcategory, sorts via `_sort_subcategory_facts`, and appends deduplicated facts in `unique_keys` order | `CC <= 8` (target `4`) |

### Preserved Private Helpers (Unchanged)
All other existing private helpers in `zhiyimap/units/catalog_query_core.py` (`_validate_subcategory_entry`, `_validate_catalog`, `_validate_scope`, `_validate_path_prefix`, `_validate_limit`, `_validate_format`, `_validate_and_dedupe_keys`, `_summarize_subcategory`, `_matches_path_prefix`, `_fact_matches`, `_append_unique_fact`, import-analysis helpers, and rendering helpers) remain unchanged.
