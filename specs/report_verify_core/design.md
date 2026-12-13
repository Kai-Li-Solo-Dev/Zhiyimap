# Technical Design: `report_verify_core` (v2.0)

## 1. Module Overview
- **File**: `report_verify_core.py`
- **Python**: 3.11+ (`from __future__ import annotations`)
- **Allowed Imports**: stdlib only (`dataclasses`, `re`). Zero file/network/subprocess I/O; zero imports of Units 1–9.
- **Complexity Constraint**: Every function and method MUST have cyclomatic complexity `<= 8` under the AST McCabe formula:
  `1 + count(If, For, AsyncFor, While, Try, ExceptHandler, With, AsyncWith, IfExp, Match) + sum(max(0, len(values) - 1) for BoolOp)`.

## 2. Public Exports & Constants

```python
FACT_ID_PATTERN: str = (
    r"(?<![A-Za-z0-9_.:#-])[a-z_]+\.[a-z_]+:[0-9a-f]{12}(?:#[1-9][0-9]*)?(?![A-Za-z0-9_.:#-])"
)
_FACT_ID_RE: re.Pattern[str] = re.compile(FACT_ID_PATTERN)
```

### Regex Boundary & Matching Rules
- Matches canonical `fact_id` tokens of the form `<domain>.<kind>:<12-lowercase-hex>` with an optional collision suffix `#<positive-integer-without-leading-zero>` (e.g., `env.var:0123456789ab`, `reconcile.core_conflicts:abcdef012345#2`, `api.auth:a1b2c3d4e5f6#10`).
- Lookbehind `(?<![A-Za-z0-9_.:#-])` and lookahead `(?![A-Za-z0-9_.:#-])` reject embedded or malformed tokens adjacent to ASCII alphanumerics, `_`, `.`, `:`, `#`, or `-` (for example: `Aenv.var:0123456789ab`, `1env.var:0123456789ab`, `foo.env.var:0123456789ab`, `foo-env.var:0123456789ab`, `env.var:0123456789abc`, `env.var:0123456789ab#0`, `env.var:0123456789ab-x`, `env.var:0123456789ab.x`, `env.var:0123456789ab:x`).
- Common Markdown delimiters outside the forbidden character class (spaces, newlines, backticks `` ` ``, `*`, `[`, `]`, `(`, `)`, `"`, `'`, `,`, `;`) are valid boundaries.

## 3. Data Contract: `VerificationResult`

```python
@dataclass(frozen=True)
class VerificationResult:
    passed: bool
    cited_fact_ids: tuple[str, ...]
    valid_cited_fact_ids: tuple[str, ...]
    hallucinated_fact_ids: tuple[str, ...]
    dropped_core_conflicts: tuple[str, ...]
    summary: str

    def to_dict(self) -> dict[str, object]:
        ...
```

- **Immutability**: `frozen=True`; attribute reassignment raises `dataclasses.FrozenInstanceError`.
- **Sorting**: All four `tuple[str, ...]` fields are strictly unique and sorted in standard Python lexicographical ascending order (`sorted(...)`).
- **`dropped_core_conflicts`**:
  - When `require_all_core_conflicts=False` (default): always `()`.
  - When `require_all_core_conflicts=True` (strict audit mode): sorted `fact_id`s of required `core` conflicts missing from `cited_fact_ids`.
- **`to_dict(self) -> dict[str, object]`** (CC = 1): Returns a JSON-serializable dict with exact keys:
  - `"passed"`: `bool`
  - `"cited_fact_ids"`: `list[str]`
  - `"valid_cited_fact_ids"`: `list[str]`
  - `"hallucinated_fact_ids"`: `list[str]`
  - `"dropped_core_conflicts"`: `list[str]`
  - `"summary"`: `str`

## 4. Exact `summary` String Contract

Generated deterministically by `_build_summary(passed, valid_cited, hallucinated, dropped)`:

- **When `passed` is `True`** (both modes; in default mode `dropped` is always `()`):
  ```
  PASS: {len(valid_cited)} valid citation(s), 0 hallucinated, 0 dropped core conflict(s).
  ```
  Example (0 conflicts, empty report, or default mode with omitted core conflicts):
  `PASS: 0 valid citation(s), 0 hallucinated, 0 dropped core conflict(s).`

- **When `passed` is `False`**:
  Build an ordered `reasons: list[str]`:
  1. If `hallucinated` is non-empty, append:
     `f"{len(hallucinated)} hallucinated fact_id(s): {', '.join(hallucinated)}"`
  2. If `dropped` is non-empty, append:
     `f"{len(dropped)} dropped core conflict(s): {', '.join(dropped)}"`
  Return:
  `f"FAIL: {'; '.join(reasons)}."`

  Examples:
  - Hallucinated only (default mode, or strict mode with 0 dropped): `"FAIL: 1 hallucinated fact_id(s): fake:123."`
  - Dropped only (strict mode): `"FAIL: 1 dropped core conflict(s): api.auth:0123456789ab."`
  - Both (strict mode): `"FAIL: 1 hallucinated fact_id(s): fake:123; 1 dropped core conflict(s): api.auth:0123456789ab."`

## 5. Public Functions & Helper Decomposition

### Public Functions

1. **`extract_fact_ids_from_text(report_text: str) -> tuple[str, ...]`** (CC = 2)
   - If `not isinstance(report_text, str)`: raise `ValueError("report_text must be a str")`.
   - Return `tuple(sorted(set(_FACT_ID_RE.findall(report_text))))`.

2. **`extract_fact_ids_from_report(report: str | dict[str, object]) -> tuple[str, ...]`** (CC = 5)
   - If `isinstance(report, str)`: return `extract_fact_ids_from_text(report)`.
   - If `not isinstance(report, dict)`: raise `ValueError("report must be a str or dict")`.
   - Initialize `found = _extract_explicit_cited_ids(report)`.
   - For each `key, val` in `report.items()`:
     - If `key != "cited_fact_ids"`: call `_collect_text_fact_ids(val, found)`.
   - Return `tuple(sorted(found))`.

3. **`verify_report(catalog: dict[str, object], report: str | dict[str, object], require_all_core_conflicts: bool = False) -> VerificationResult`** (CC = 5)
   - If `not isinstance(require_all_core_conflicts, bool)`: raise `ValueError("require_all_core_conflicts must be a bool")`.
   - If `not isinstance(catalog, dict)`: raise `ValueError("catalog must be a dict")`.
   - `facts_by_id = _validate_facts_by_id(catalog.get("facts_by_id"))`.
   - `required_core_conflicts = _collect_required_core_conflicts(facts_by_id, catalog)` — ALWAYS executed regardless of `require_all_core_conflicts` so malformed `catalog["subcategories"]` and `reconcile.core_conflicts` entries still fail closed with `ValueError`.
   - `cited = extract_fact_ids_from_report(report)`.
   - `known_ids = set(facts_by_id.keys())`.
   - `valid_cited = tuple(fid for fid in cited if fid in known_ids)`.
   - `hallucinated = tuple(fid for fid in cited if fid not in known_ids)`.
   - `dropped = tuple(sorted(required_core_conflicts - set(cited))) if require_all_core_conflicts else ()`.
   - `passed = (len(hallucinated) == 0) and (len(dropped) == 0)`:
     - When `require_all_core_conflicts=False` (default): `dropped` is `()`, so `passed` is `True` iff `hallucinated` is empty (pure 0-hallucination citation verification; omitted core conflicts do not fail verification).
     - When `require_all_core_conflicts=True` (strict audit mode): preserves v1.0 behavior, failing if any hallucinated citation OR any dropped core conflict is present.
   - `summary = _build_summary(passed, valid_cited, hallucinated, dropped)`.
   - Return `VerificationResult(passed=passed, cited_fact_ids=cited, valid_cited_fact_ids=valid_cited, hallucinated_fact_ids=hallucinated, dropped_core_conflicts=dropped, summary=summary)`.

### Private Helpers (all strictly `CC <= 8`)

1. **`_extract_explicit_cited_ids(report: dict[str, object]) -> set[str]`** (CC = 6)
   - If `"cited_fact_ids"` not in `report`: return `set()`.
   - `raw_cited = report["cited_fact_ids"]`.
   - If `not isinstance(raw_cited, (list, tuple))`: raise `ValueError("report['cited_fact_ids'] must be a list or tuple of non-empty strings")`.
   - Iterate `item` in `raw_cited`:
     - If `not isinstance(item, str) or not item.strip()`: raise `ValueError("each entry in cited_fact_ids must be a non-empty, non-whitespace str")`.
     - Add `item.strip()` verbatim to result set (do NOT filter through `FACT_ID_PATTERN`, so fake IDs like `"fake:123"` are retained and caught as hallucinated).
   - Return result set.

2. **`_collect_text_fact_ids(value: object, found: set[str]) -> None`** (CC = 6)
   - If `isinstance(value, str)`: `found.update(_FACT_ID_RE.findall(value))`.
   - Elif `isinstance(value, dict)`: for each `nested_val` in `value.values()`, recurse `_collect_text_fact_ids(nested_val, found)`. (Dict keys are NOT scanned.)
   - Elif `isinstance(value, (list, tuple))`: for each `item` in `value`, recurse `_collect_text_fact_ids(item, found)`.
   - All other primitive/non-container types (`int`, `float`, `bool`, `None`, etc.) are ignored without error.

3. **`_validate_facts_by_id(facts_by_id: object) -> dict[str, dict[str, object]]`** (CC = 6)
   - If `not isinstance(facts_by_id, dict)`: raise `ValueError("catalog['facts_by_id'] must be a dict")`.
   - For each `fact_id, fact` in `facts_by_id.items()`:
     - If `not isinstance(fact_id, str) or not fact_id.strip()`: raise `ValueError("facts_by_id keys must be non-empty, non-whitespace strings")`.
     - If `not isinstance(fact, dict)`: raise `ValueError("facts_by_id values must be dicts")`.
   - Return `facts_by_id`.

4. **`_extract_subcategory_core_conflicts(catalog: dict[str, object]) -> set[str]`** (CC = 5)
   - If `"subcategories"` not in `catalog`: return `set()`.
   - `subcategories = catalog["subcategories"]`.
   - If `not isinstance(subcategories, dict)`: raise `ValueError("catalog['subcategories'] must be a dict")`.
   - If `"reconcile.core_conflicts"` not in `subcategories`: return `set()`.
   - `entries = subcategories["reconcile.core_conflicts"]`.
   - If `not isinstance(entries, list)`: raise `ValueError("subcategories['reconcile.core_conflicts'] must be a list of dicts")`.
   - Return `_collect_core_conflict_ids_from_entries(entries)`.

5. **`_collect_core_conflict_ids_from_entries(entries: list[object]) -> set[str]`** (CC = 5)
   - Initialize `ids: set[str] = set()`.
   - For each `entry` in `entries`:
     - If `not isinstance(entry, dict)`: raise `ValueError("each entry in reconcile.core_conflicts must be a dict")`.
     - `fid = entry.get("fact_id")`.
     - If `isinstance(fid, str) and fid.strip()`: `ids.add(fid.strip())`. (Entries missing `"fact_id"` or with empty/non-`str` `"fact_id"` are safely ignored.)
   - Return `ids`.

6. **`_collect_required_core_conflicts(facts_by_id: dict[str, dict[str, object]], catalog: dict[str, object]) -> set[str]`** (CC = 4)
   - Initialize `required: set[str] = set()`.
   - For each `fact_id, fact` in `facts_by_id.items()`:
     - If `fact.get("scope") == "core" and fact.get("status") == "conflict"`: `required.add(fact_id)`.
   - `required.update(_extract_subcategory_core_conflicts(catalog))`.
   - Return `required`.

7. **`_build_summary(passed: bool, valid_cited: tuple[str, ...], hallucinated: tuple[str, ...], dropped: tuple[str, ...]) -> str`** (CC = 4)
   - Implements the exact `summary` format in Section 4.

## 6. Fail-Closed `ValueError` Summary
All validation failures raise `ValueError` (never `TypeError`, `KeyError`, or `AttributeError`):
- `extract_fact_ids_from_text`: `report_text` is not `str`.
- `extract_fact_ids_from_report`:
  - `report` is neither `str` nor `dict`.
  - `report` is a `dict` with `"cited_fact_ids"` not a `list` or `tuple` (e.g. `str`, `dict`, `set`, `None`, `int`).
  - Any element of `report["cited_fact_ids"]` is not a `str`, is `""`, or is whitespace-only.
- `verify_report`:
  - `require_all_core_conflicts` is not a `bool` (`not isinstance(require_all_core_conflicts, bool)`, rejecting `0`, `1`, `None`, `str`, containers, etc.).
  - `catalog` is not a `dict`.
  - `"facts_by_id"` is missing or not a `dict`.
  - Any key in `catalog["facts_by_id"]` is not a `str`, is `""`, or is whitespace-only.
  - Any value in `catalog["facts_by_id"]` is not a `dict`.
  - `"subcategories"` is present in `catalog` and is not a `dict` (validated in both default and strict modes).
  - `"reconcile.core_conflicts"` is present in `catalog["subcategories"]` and is not a `list` (validated in both default and strict modes).
  - Any element of `catalog["subcategories"]["reconcile.core_conflicts"]` is not a `dict` (validated in both default and strict modes).
  - Any `report` validation error from `extract_fact_ids_from_report`.

## 7. Cyclomatic Complexity Budget Verification
| Function / Method | AST McCabe CC | Limit |
|---|---:|---:|
| `VerificationResult.to_dict` | 1 | <= 8 |
| `extract_fact_ids_from_text` | 2 | <= 8 |
| `extract_fact_ids_from_report` | 5 | <= 8 |
| `verify_report` | 5 | <= 8 |
| `_extract_explicit_cited_ids` | 6 | <= 8 |
| `_collect_text_fact_ids` | 6 | <= 8 |
| `_validate_facts_by_id` | 6 | <= 8 |
| `_extract_subcategory_core_conflicts` | 5 | <= 8 |
| `_collect_core_conflict_ids_from_entries` | 5 | <= 8 |
| `_collect_required_core_conflicts` | 4 | <= 8 |
| `_build_summary` | 4 | <= 8 |
