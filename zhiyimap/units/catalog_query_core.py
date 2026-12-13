from __future__ import annotations

import json

ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
ALLOWED_STATUSES: tuple[str, ...] = ("verified", "conflict", "gap", "stale", "unknown")
ALLOWED_FORMATS: frozenset[str] = frozenset({"compact", "json"})
DEFAULT_LIMIT: int = 50

_REQUIRED_RESULT_KEYS: frozenset[str] = frozenset(
    {"keys", "total_matched", "returned", "truncated", "facts"}
)
_IMPORTS_SUBCATEGORY: str = "interfaces.imports"


def _validate_subcategory_entry(subcat: object, facts: object) -> None:
    if not isinstance(subcat, str) or subcat.strip() == "":
        raise ValueError("subcategory key must be a non-empty string")
    if not isinstance(facts, list):
        raise ValueError(f"subcategory '{subcat}' value must be a list")
    for item in facts:
        if not isinstance(item, dict):
            raise ValueError(f"every fact in subcategory '{subcat}' must be a dict")


def _validate_catalog(catalog: object) -> dict[str, list[dict[str, object]]]:
    if not isinstance(catalog, dict) or "subcategories" not in catalog:
        raise ValueError("catalog must be a dict containing 'subcategories'")
    subcategories = catalog["subcategories"]
    if not isinstance(subcategories, dict):
        raise ValueError("catalog['subcategories'] must be a dict")
    for subcat, facts in subcategories.items():
        _validate_subcategory_entry(subcat, facts)
    return subcategories


def _validate_scope(scope: object) -> None:
    if scope is None:
        return
    if not isinstance(scope, str) or scope not in ALLOWED_SCOPES:
        raise ValueError(f"invalid scope: {scope!r}")


def _validate_path_prefix(path_prefix: object) -> None:
    if path_prefix is None:
        return
    if not isinstance(path_prefix, str) or path_prefix.strip() == "":
        raise ValueError("path_prefix must be None or a non-empty string")


def _validate_limit(limit: object) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be an int >= 1")


def _validate_format(fmt: object) -> None:
    if not isinstance(fmt, str) or fmt not in ALLOWED_FORMATS:
        raise ValueError(f"invalid format: {fmt!r}")


def _validate_single_key(
    key: object,
    subcategories: dict[str, list[dict[str, object]]],
) -> str:
    if not isinstance(key, str) or key.strip() == "":
        raise ValueError("each key must be a non-empty string")
    if key not in subcategories:
        raise ValueError(f"unknown subcategory key: {key!r}")
    return key


def _validate_and_dedupe_keys(
    keys: object,
    subcategories: dict[str, list[dict[str, object]]],
) -> list[str]:
    if not isinstance(keys, (list, tuple)) or len(keys) == 0:
        raise ValueError("keys must be a non-empty list or tuple of strings")
    seen: set[str] = set()
    unique_keys: list[str] = []
    for key in keys:
        valid_key = _validate_single_key(key, subcategories)
        if valid_key not in seen:
            seen.add(valid_key)
            unique_keys.append(valid_key)
    return unique_keys


def _summarize_subcategory(
    subcat: str,
    facts: list[dict[str, object]],
    scope: str | None,
) -> dict[str, object]:
    by_status: dict[str, int] = {status: 0 for status in ALLOWED_STATUSES}
    count = 0
    for fact in facts:
        if scope is not None and fact.get("scope") != scope:
            continue
        count += 1
        status = fact.get("status")
        bucket = status if isinstance(status, str) and status in by_status else "unknown"
        by_status[bucket] += 1
    return {
        "subcategory": subcat,
        "count": count,
        "by_status": by_status,
    }


def list_subcategories(
    catalog: dict[str, object],
    *,
    scope: str | None = None,
    non_empty_only: bool = False,
) -> list[dict[str, object]]:
    subcategories = _validate_catalog(catalog)
    _validate_scope(scope)
    if not isinstance(non_empty_only, bool):
        raise ValueError("non_empty_only must be a bool")
    results: list[dict[str, object]] = []
    for subcat in sorted(subcategories.keys()):
        entry = _summarize_subcategory(subcat, subcategories[subcat], scope)
        if non_empty_only and entry["count"] == 0:
            continue
        results.append(entry)
    return results


def _matches_path_prefix(fact: dict[str, object], path_prefix: str) -> bool:
    source_ref = fact.get("source_ref")
    if source_ref is not None and str(source_ref).startswith(path_prefix):
        return True
    data = fact.get("data")
    if not isinstance(data, dict):
        return False
    data_path = data.get("path")
    return data_path is not None and str(data_path).startswith(path_prefix)


def _fact_matches(
    fact: dict[str, object],
    scope: str | None,
    path_prefix: str | None,
) -> bool:
    if scope is not None and fact.get("scope") != scope:
        return False
    if path_prefix is not None and not _matches_path_prefix(fact, path_prefix):
        return False
    return True


def _append_unique_fact(
    fact: dict[str, object],
    seen_ids: set[object],
    matched: list[dict[str, object]],
) -> None:
    fact_id = fact.get("fact_id")
    if fact_id is None:
        matched.append(fact)
        return
    if fact_id not in seen_ids:
        seen_ids.add(fact_id)
        matched.append(fact)


def _collect_matching_facts(
    subcategories: dict[str, list[dict[str, object]]],
    unique_keys: list[str],
    scope: str | None,
    path_prefix: str | None,
) -> list[dict[str, object]]:
    matched: list[dict[str, object]] = []
    seen_ids: set[object] = set()
    for key in unique_keys:
        for fact in subcategories[key]:
            if _fact_matches(fact, scope, path_prefix):
                _append_unique_fact(fact, seen_ids, matched)
    return matched


def query_facts(
    catalog: dict[str, object],
    keys: tuple[str, ...] | list[str],
    *,
    scope: str | None = None,
    path_prefix: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, object]:
    subcategories = _validate_catalog(catalog)
    _validate_scope(scope)
    _validate_path_prefix(path_prefix)
    _validate_limit(limit)
    unique_keys = _validate_and_dedupe_keys(keys, subcategories)
    matched = _collect_matching_facts(subcategories, unique_keys, scope, path_prefix)
    total_matched = len(matched)
    facts = matched[:limit]
    return {
        "keys": unique_keys,
        "scope": scope,
        "path_prefix": path_prefix,
        "total_matched": total_matched,
        "returned": len(facts),
        "truncated": total_matched > limit,
        "facts": facts,
    }


def _strip_leading_path_prefix(raw: str) -> str:
    cleaned = raw
    while cleaned.startswith("./") or cleaned.startswith("/"):
        cleaned = cleaned[2:] if cleaned.startswith("./") else cleaned[1:]
    return cleaned


def _strip_py_suffix(cleaned: str) -> str:
    dotted = cleaned[:-3].replace("/", ".")
    if dotted.endswith(".__init__"):
        return dotted[: -len(".__init__")]
    if dotted == "__init__":
        return ""
    return dotted


def _normalize_import_target(target: object) -> str:
    if not isinstance(target, str) or target.strip() == "":
        raise ValueError("target must be a non-empty string")
    cleaned = _strip_leading_path_prefix(target.strip())
    if cleaned.endswith(".py"):
        target_dotted = _strip_py_suffix(cleaned)
    else:
        target_dotted = cleaned.rstrip("/").replace("/", ".")
    if not target_dotted:
        raise ValueError("target normalizes to an empty module path")
    return target_dotted


def _import_matches(imp: object, target_dotted: str, prefix: str) -> bool:
    return isinstance(imp, str) and (imp == target_dotted or imp.startswith(prefix))


def _fact_imports_target(fact: dict[str, object], target_dotted: str) -> bool:
    data = fact.get("data")
    if not isinstance(data, dict):
        return False
    imports = data.get("imports")
    if not isinstance(imports, (list, tuple)):
        return False
    prefix = f"{target_dotted}."
    for imp in imports:
        if _import_matches(imp, target_dotted, prefix):
            return True
    return False


def _collect_importers(
    facts: list[dict[str, object]],
    target_dotted: str,
    scope: str | None,
) -> list[dict[str, object]]:
    matched: list[dict[str, object]] = []
    seen_ids: set[object] = set()
    for fact in facts:
        if scope is not None and fact.get("scope") != scope:
            continue
        if _fact_imports_target(fact, target_dotted):
            _append_unique_fact(fact, seen_ids, matched)
    return matched


def find_importers(
    catalog: dict[str, object],
    target: str,
    *,
    scope: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, object]:
    subcategories = _validate_catalog(catalog)
    target_dotted = _normalize_import_target(target)
    _validate_scope(scope)
    _validate_limit(limit)
    import_facts = subcategories.get(_IMPORTS_SUBCATEGORY, [])
    matched = _collect_importers(import_facts, target_dotted, scope)
    total_matched = len(matched)
    facts = matched[:limit]
    return {
        "keys": [_IMPORTS_SUBCATEGORY],
        "scope": scope,
        "path_prefix": target_dotted,
        "total_matched": total_matched,
        "returned": len(facts),
        "truncated": total_matched > limit,
        "facts": facts,
    }


def _validate_query_result(result: object) -> None:
    if not isinstance(result, dict):
        raise ValueError("result must be a dict")
    if not _REQUIRED_RESULT_KEYS.issubset(result.keys()):
        raise ValueError("result is missing required keys")
    if not isinstance(result["facts"], list):
        raise ValueError("result['facts'] must be a list")
    if not isinstance(result["keys"], (list, tuple)):
        raise ValueError("result['keys'] must be a list or tuple")


def _render_compact_header(result: dict[str, object]) -> str:
    keys_str = ", ".join(str(k) for k in result["keys"])  # type: ignore[union-attr]
    header = (
        f"Query: {keys_str} | matched={result['total_matched']} "
        f"returned={result['returned']}"
    )
    scope = result.get("scope")
    if scope:
        header += f" scope={scope}"
    path_prefix = result.get("path_prefix")
    if path_prefix:
        header += f" path={path_prefix}"
    return header


def _format_fact_line(fact: dict[str, object]) -> str:
    fact_id = fact.get("fact_id", "")
    scope = fact.get("scope", "")
    status = fact.get("status", "unknown")
    source_ref = fact.get("source_ref", "")
    summary = fact.get("summary", "")
    return f"- [{fact_id}] ({scope}|{status}) {source_ref}: {summary}"


def _render_compact(result: dict[str, object]) -> str:
    lines = [_render_compact_header(result)]
    if result["returned"] == 0:
        lines.append("(no matching facts)")
    else:
        for fact in result["facts"]:  # type: ignore[union-attr]
            lines.append(_format_fact_line(fact))
    if result["truncated"]:
        remaining = result["total_matched"] - result["returned"]  # type: ignore[operator]
        lines.append(
            f"... truncated ({remaining} more; increase --limit or narrow --path)"
        )
    return "\n".join(lines)


def render_query_result(
    result: dict[str, object],
    *,
    fmt: str = "compact",
) -> str:
    _validate_query_result(result)
    _validate_format(fmt)
    if fmt == "json":
        return json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False)
    return _render_compact(result)
