from __future__ import annotations

import difflib
import json

ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
ALLOWED_STATUSES: tuple[str, ...] = ("verified", "conflict", "gap", "stale", "unknown")
ALLOWED_FORMATS: frozenset[str] = frozenset({"compact", "json"})
DEFAULT_LIMIT: int = 50
_ALLOWED_SORT_BY: frozenset[str] = frozenset({"severity", "id"})
_SEVERITY_FIELD_BY_SUBCATEGORY: dict[str, tuple[str, int | float]] = {
    "hotspots.complexity": ("cc", 0),
    "git.churn": ("commits", 0),
    "git.cochange": ("jaccard", 0.0),
}

_REQUIRED_RESULT_KEYS: frozenset[str] = frozenset(
    {"keys", "total_matched", "returned", "truncated", "facts"}
)
_IMPORTS_SUBCATEGORY: str = "interfaces.imports"
_MODULES_SUBCATEGORY: str = "interfaces.modules"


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


def _validate_sort_by(sort_by: object) -> None:
    if not isinstance(sort_by, str) or sort_by not in _ALLOWED_SORT_BY:
        raise ValueError(f"invalid sort_by: {sort_by!r} (expected 'severity' or 'id')")


def _format_unknown_key_error(
    key: str,
    subcategories: dict[str, list[dict[str, object]]],
) -> str:
    matches = difflib.get_close_matches(
        key, sorted(subcategories.keys()), n=3, cutoff=0.5
    )
    hint = f"; did you mean: {', '.join(matches)}?" if matches else ""
    return f"unknown subcategory key: {key!r}{hint} (run 'zhiyimap list' to inspect available keys)"


def _validate_single_key(
    key: object,
    subcategories: dict[str, list[dict[str, object]]],
) -> str:
    if not isinstance(key, str) or key.strip() == "":
        raise ValueError("each key must be a non-empty string")
    if key not in subcategories:
        raise ValueError(_format_unknown_key_error(key, subcategories))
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


def _fact_id_key(fact: dict[str, object]) -> str:
    raw = fact.get("fact_id")
    return "" if raw is None else str(raw)


def _extract_severity_metric(
    fact: dict[str, object],
    field: str,
    default: float,
) -> float:
    data = fact.get("data")
    if not isinstance(data, dict):
        return float(default)
    raw = data.get(field)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return float(default)
    return float(raw)


def _sort_subcategory_facts(
    subcat: str,
    facts: list[dict[str, object]],
    sort_by: str,
) -> list[dict[str, object]]:
    if sort_by == "severity" and subcat in _SEVERITY_FIELD_BY_SUBCATEGORY:
        field, default = _SEVERITY_FIELD_BY_SUBCATEGORY[subcat]
        return sorted(
            facts,
            key=lambda f: (-_extract_severity_metric(f, field, float(default)), _fact_id_key(f)),
        )
    return sorted(facts, key=_fact_id_key)


def _collect_matching_facts(
    subcategories: dict[str, list[dict[str, object]]],
    unique_keys: list[str],
    scope: str | None,
    path_prefix: str | None,
    sort_by: str = "severity",
) -> list[dict[str, object]]:
    matched: list[dict[str, object]] = []
    seen_ids: set[object] = set()
    for key in unique_keys:
        sub_matched = [
            fact for fact in subcategories[key] if _fact_matches(fact, scope, path_prefix)
        ]
        for fact in _sort_subcategory_facts(key, sub_matched, sort_by):
            _append_unique_fact(fact, seen_ids, matched)
    return matched


def query_facts(
    catalog: dict[str, object],
    keys: tuple[str, ...] | list[str],
    *,
    scope: str | None = None,
    path_prefix: str | None = None,
    limit: int = DEFAULT_LIMIT,
    sort_by: str = "severity",
) -> dict[str, object]:
    subcategories = _validate_catalog(catalog)
    _validate_scope(scope)
    _validate_path_prefix(path_prefix)
    _validate_limit(limit)
    _validate_sort_by(sort_by)
    unique_keys = _validate_and_dedupe_keys(keys, subcategories)
    matched = _collect_matching_facts(
        subcategories, unique_keys, scope, path_prefix, sort_by
    )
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


def _compute_strict_ancestors(dotted: str) -> tuple[str, ...]:
    parts = dotted.split(".")
    if len(parts) <= 1:
        return ()
    return tuple(".".join(parts[:i]) for i in range(1, len(parts)))


def _add_module_and_ancestors(dotted: str, known: set[str]) -> None:
    known.add(dotted)
    known.update(_compute_strict_ancestors(dotted))


def _source_ref_to_module(source_ref: object) -> str | None:
    if not isinstance(source_ref, str):
        return None
    cleaned = _strip_leading_path_prefix(source_ref.strip())
    if not cleaned.endswith(".py"):
        return None
    dotted = _strip_py_suffix(cleaned)
    if not dotted or "" in dotted.split("."):
        return None
    return dotted


def _derive_known_modules(
    subcategories: dict[str, list[dict[str, object]]],
) -> frozenset[str]:
    known: set[str] = set()
    for subcat in (_MODULES_SUBCATEGORY, _IMPORTS_SUBCATEGORY):
        for fact in subcategories.get(subcat, []):
            dotted = _source_ref_to_module(fact.get("source_ref"))
            if dotted is None:
                continue
            _add_module_and_ancestors(dotted, known)
            if dotted.startswith("src."):
                _add_module_and_ancestors(dotted[4:], known)
    return frozenset(known)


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


def _from_imports_has(data: dict[str, object], base: str, name: str) -> bool:
    from_imports = data.get("from_imports")
    if not isinstance(from_imports, dict):
        return False
    names = from_imports.get(base)
    return isinstance(names, (list, tuple)) and name in names


def _has_any_in_seq(seq: object, targets: tuple[str, ...]) -> bool:
    if not isinstance(seq, (list, tuple)):
        return False
    for item in seq:
        if isinstance(item, str) and item in targets:
            return True
    return False


def _is_confirmed_importer(
    fact: dict[str, object],
    target_dotted: str,
    known_modules: frozenset[str],
) -> bool:
    if _fact_imports_target(fact, target_dotted):
        return True
    if "." not in target_dotted or target_dotted not in known_modules:
        return False
    data = fact.get("data")
    if not isinstance(data, dict):
        return False
    parent, leaf = target_dotted.rsplit(".", 1)
    return _from_imports_has(data, parent, leaf)


def _matches_ancestor_direct_or_from(
    data: dict[str, object],
    ancestors: tuple[str, ...],
) -> bool:
    if _has_any_in_seq(data.get("direct_imports"), ancestors):
        return True
    for anc in ancestors:
        if "." not in anc:
            continue
        grand, pkg = anc.rsplit(".", 1)
        if _from_imports_has(data, grand, pkg):
            return True
    return False


def _matches_ancestor_wildcard(
    data: dict[str, object],
    ancestors: tuple[str, ...],
) -> bool:
    for anc in ancestors:
        if _from_imports_has(data, anc, "*"):
            return True
    return False


def _is_parent_candidate(
    fact: dict[str, object],
    target_dotted: str,
    ancestors: tuple[str, ...],
) -> bool:
    data = fact.get("data")
    if not isinstance(data, dict):
        return False
    parent, leaf = target_dotted.rsplit(".", 1)
    if _from_imports_has(data, parent, leaf):
        return True
    if _matches_ancestor_direct_or_from(data, ancestors):
        return True
    if _matches_ancestor_wildcard(data, ancestors):
        return True
    return data.get("from_imports") is None and _has_any_in_seq(
        data.get("imports"), ancestors
    )


def _is_already_confirmed(
    fact: dict[str, object],
    confirmed_ids: set[object],
    confirmed_obj_ids: set[int],
) -> bool:
    if id(fact) in confirmed_obj_ids:
        return True
    fact_id = fact.get("fact_id")
    return fact_id is not None and fact_id in confirmed_ids


def _collect_importers(
    facts: list[dict[str, object]],
    target_dotted: str,
    scope: str | None,
    known_modules: frozenset[str],
) -> tuple[list[dict[str, object]], set[object], set[int]]:
    matched: list[dict[str, object]] = []
    confirmed_ids: set[object] = set()
    confirmed_obj_ids: set[int] = set()
    for fact in facts:
        if scope is not None and fact.get("scope") != scope:
            continue
        if _is_confirmed_importer(fact, target_dotted, known_modules):
            _append_unique_fact(fact, confirmed_ids, matched)
            confirmed_obj_ids.add(id(fact))
    return matched, confirmed_ids, confirmed_obj_ids


def _collect_parent_candidates(
    facts: list[dict[str, object]],
    target_dotted: str,
    scope: str | None,
    confirmed_ids: set[object],
    confirmed_obj_ids: set[int],
) -> list[dict[str, object]]:
    if "." not in target_dotted:
        return []
    ancestors = _compute_strict_ancestors(target_dotted)
    candidates: list[dict[str, object]] = []
    seen_ids: set[object] = set()
    for fact in facts:
        if scope is not None and fact.get("scope") != scope:
            continue
        if _is_already_confirmed(fact, confirmed_ids, confirmed_obj_ids):
            continue
        if _is_parent_candidate(fact, target_dotted, ancestors):
            _append_unique_fact(fact, seen_ids, candidates)
    return candidates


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
    known_modules = _derive_known_modules(subcategories)
    import_facts = subcategories.get(_IMPORTS_SUBCATEGORY, [])
    matched, confirmed_ids, confirmed_obj_ids = _collect_importers(
        import_facts, target_dotted, scope, known_modules
    )
    all_pc = _collect_parent_candidates(
        import_facts, target_dotted, scope, confirmed_ids, confirmed_obj_ids
    )
    total_matched = len(matched)
    facts = matched[:limit]
    result: dict[str, object] = {
        "keys": [_IMPORTS_SUBCATEGORY],
        "scope": scope,
        "path_prefix": target_dotted,
        "total_matched": total_matched,
        "returned": len(facts),
        "truncated": total_matched > limit,
        "facts": facts,
    }
    if all_pc:
        pc_sliced = all_pc[:limit]
        result["parent_candidates"] = pc_sliced
        result["parent_candidates_total"] = len(all_pc)
        result["parent_candidates_returned"] = len(pc_sliced)
        result["parent_candidates_truncated"] = len(all_pc) > limit
    return result


def _validate_non_negative_int(value: object, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"result['{name}'] must be an int >= 0")


def _validate_parent_candidates_fields(result: dict[str, object]) -> None:
    if "parent_candidates" in result and not isinstance(
        result["parent_candidates"], list
    ):
        raise ValueError("result['parent_candidates'] must be a list")
    if "parent_candidates_total" in result:
        _validate_non_negative_int(
            result["parent_candidates_total"], "parent_candidates_total"
        )
    if "parent_candidates_returned" in result:
        _validate_non_negative_int(
            result["parent_candidates_returned"], "parent_candidates_returned"
        )
    if "parent_candidates_truncated" in result and not isinstance(
        result["parent_candidates_truncated"], bool
    ):
        raise ValueError("result['parent_candidates_truncated'] must be a bool")


def _validate_query_result(result: object) -> None:
    if not isinstance(result, dict):
        raise ValueError("result must be a dict")
    if not _REQUIRED_RESULT_KEYS.issubset(result.keys()):
        raise ValueError("result is missing required keys")
    if not isinstance(result["facts"], list):
        raise ValueError("result['facts'] must be a list")
    if not isinstance(result["keys"], (list, tuple)):
        raise ValueError("result['keys'] must be a list or tuple")
    _validate_parent_candidates_fields(result)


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


def _render_parent_candidates_lines(result: dict[str, object]) -> list[str]:
    candidates = result.get("parent_candidates")
    if not candidates:
        return []
    pc_total = result.get("parent_candidates_total", len(candidates))  # type: ignore[arg-type]
    pc_returned = result.get("parent_candidates_returned", len(candidates))  # type: ignore[arg-type]
    pc_truncated = result.get("parent_candidates_truncated", False)
    lines = [
        f"Parent-package candidates (unconfirmed): matched={pc_total} returned={pc_returned}"
    ]
    for fact in candidates:  # type: ignore[union-attr]
        lines.append(_format_fact_line(fact))
    if pc_truncated:
        remaining = pc_total - pc_returned  # type: ignore[operator]
        lines.append(
            f"... parent_candidates truncated ({remaining} more; increase --limit)"
        )
    return lines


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
    lines.extend(_render_parent_candidates_lines(result))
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
