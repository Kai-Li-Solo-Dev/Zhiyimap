"""Unit 8: Pure-Fact Reconciliation Core (v2.0)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
import hashlib

ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
ALLOWED_STATUSES: frozenset[str] = frozenset(
    {"verified", "conflict", "gap", "stale", "unknown"}
)
CATALOG_SCHEMA_VERSION: str = "1.0"

_REQUIRED_RAW_FIELDS: tuple[str, ...] = (
    "category",
    "subcategory",
    "scope",
    "status",
    "source_ref",
    "summary",
    "join_keys",
    "raw_fingerprint_input",
    "data",
)
_ORDERED_SCOPES: tuple[str, ...] = ("core", "tests", "examples", "docs")
_ORDERED_STATUSES: tuple[str, ...] = ("verified", "conflict", "gap", "stale", "unknown")
_FLAG_STATUSES: frozenset[str] = frozenset({"conflict", "gap", "stale", "unknown"})
_CORE_ARCH_SPEC_SUBCATEGORIES: frozenset[str] = frozenset(
    {"arch_specs.maps", "arch_specs.symbols"}
)
_SIGNATURE_PREFIXES: tuple[str, ...] = ("async def ", "def ", "class ")
_MISSING: object = object()


@dataclass(frozen=True)
class Fact:
    fact_id: str
    category: str
    subcategory: str
    scope: str
    status: str
    source_ref: str
    summary: str
    fingerprint: str
    join_keys: tuple[str, ...]
    data: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "fact_id": self.fact_id,
            "category": self.category,
            "subcategory": self.subcategory,
            "scope": self.scope,
            "status": self.status,
            "source_ref": self.source_ref,
            "summary": self.summary,
            "fingerprint": self.fingerprint,
            "join_keys": list(self.join_keys),
            "data": dict(self.data),
        }


def compute_fingerprint(raw_fingerprint_input: str) -> str:
    if not isinstance(raw_fingerprint_input, str) or not raw_fingerprint_input.strip():
        raise ValueError("raw_fingerprint_input must be a non-empty string")
    return hashlib.sha256(raw_fingerprint_input.encode("utf-8")).hexdigest()[:12]


def _extract_from_dict(raw: dict[object, object]) -> dict[str, object]:
    extracted: dict[str, object] = {}
    for key in _REQUIRED_RAW_FIELDS:
        if key not in raw:
            raise ValueError(f"Missing required raw signal key: {key}")
        extracted[key] = raw[key]
    return extracted


def _extract_from_object(raw: object) -> dict[str, object]:
    extracted: dict[str, object] = {}
    for key in _REQUIRED_RAW_FIELDS:
        value = getattr(raw, key, _MISSING)
        if value is _MISSING:
            raise ValueError(f"Missing required raw signal attribute: {key}")
        extracted[key] = value
    return extracted


def _extract_raw_fields(raw: object) -> dict[str, object]:
    if isinstance(raw, dict):
        return _extract_from_dict(raw)
    return _extract_from_object(raw)


def _validate_non_empty_str(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Field '{field_name}' must be a non-empty string")
    return value


def _validate_choice(
    value: object, allowed: frozenset[str], field_name: str
) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"Field '{field_name}' must be one of {sorted(allowed)}")
    return value


def _validate_join_keys(value: object) -> tuple[str, ...]:
    if not isinstance(value, (tuple, list)):
        raise ValueError("Field 'join_keys' must be a tuple or list of strings")
    for item in value:
        if not isinstance(item, str):
            raise ValueError("All elements of 'join_keys' must be strings")
    return tuple(value)


def normalize_raw_signal(raw: object) -> Fact:
    fields = _extract_raw_fields(raw)
    category = _validate_non_empty_str(fields["category"], "category")
    subcategory = _validate_non_empty_str(fields["subcategory"], "subcategory")
    scope = _validate_choice(fields["scope"], ALLOWED_SCOPES, "scope")
    status = _validate_choice(fields["status"], ALLOWED_STATUSES, "status")
    source_ref = _validate_non_empty_str(fields["source_ref"], "source_ref")
    summary = _validate_non_empty_str(fields["summary"], "summary")
    raw_fp_input = _validate_non_empty_str(
        fields["raw_fingerprint_input"], "raw_fingerprint_input"
    )
    join_keys = _validate_join_keys(fields["join_keys"])
    data = fields["data"]
    if not isinstance(data, dict):
        raise ValueError("Field 'data' must be a dict")
    fingerprint = compute_fingerprint(raw_fp_input)
    return Fact(
        fact_id=f"{subcategory}:{fingerprint}",
        category=category,
        subcategory=subcategory,
        scope=scope,
        status=status,
        source_ref=source_ref,
        summary=summary,
        fingerprint=fingerprint,
        join_keys=join_keys,
        data=dict(data),
    )


def _deduplicate_and_disambiguate(facts: list[Fact]) -> list[Fact]:
    ordered = sorted(
        facts,
        key=lambda f: (f.subcategory, f.scope, f.source_ref, f.fingerprint, f.summary),
    )
    seen_exact: set[tuple[str, str, str, str]] = set()
    base_counts: dict[tuple[str, str], int] = {}
    result: list[Fact] = []
    for fact in ordered:
        exact_key = (fact.subcategory, fact.scope, fact.source_ref, fact.fingerprint)
        if exact_key in seen_exact:
            continue
        seen_exact.add(exact_key)
        base_key = (fact.subcategory, fact.fingerprint)
        count = base_counts.get(base_key, 0) + 1
        base_counts[base_key] = count
        fact_id = (
            f"{fact.subcategory}:{fact.fingerprint}"
            if count == 1
            else f"{fact.subcategory}:{fact.fingerprint}#{count}"
        )
        result.append(replace(fact, fact_id=fact_id))
    return result


def _assign_unique_gap_ids(
    upstream: list[Fact], cross_gaps: list[Fact]
) -> list[Fact]:
    used_ids: set[str] = {f.fact_id for f in upstream}
    assigned: list[Fact] = []
    for gap in sorted(cross_gaps, key=lambda g: (g.fact_id, g.source_ref)):
        candidate = gap.fact_id
        if candidate in used_ids:
            suffix = 2
            candidate = f"{gap.subcategory}:{gap.fingerprint}#{suffix}"
            while candidate in used_ids:
                suffix += 1
                candidate = f"{gap.subcategory}:{gap.fingerprint}#{suffix}"
            gap = replace(gap, fact_id=candidate)
        used_ids.add(candidate)
        assigned.append(gap)
    return assigned


def _extract_fact_path(fact: Fact) -> str:
    path = fact.data.get("path")
    if isinstance(path, str) and path.strip():
        return path
    return fact.source_ref.split(":", 1)[0]


def _extract_int(
    data: dict[str, object], keys: tuple[str, ...], default: int = 0
) -> int:
    for key in keys:
        val = data.get(key)
        if isinstance(val, int) and not isinstance(val, bool):
            return val
    return default


def _group_core_by_path(
    facts: list[Fact], subcategory: str
) -> dict[str, list[Fact]]:
    grouped: dict[str, list[Fact]] = defaultdict(list)
    for fact in facts:
        if fact.scope == "core" and fact.subcategory == subcategory:
            grouped[_extract_fact_path(fact)].append(fact)
    return grouped


def _make_gap_fact(
    kind: str,
    path: str,
    summary: str,
    join_keys: tuple[str, ...],
    data: dict[str, object],
) -> Fact:
    raw_fp = f"reconcile.core_gaps|{kind}|{path}"
    fp = compute_fingerprint(raw_fp)
    return Fact(
        fact_id=f"reconcile.core_gaps:{fp}",
        category="reconcile",
        subcategory="reconcile.core_gaps",
        scope="core",
        status="gap",
        source_ref=path,
        summary=summary,
        fingerprint=fp,
        join_keys=join_keys,
        data=data,
    )


def _reconcile_hotspot_x_churn(upstream: list[Fact]) -> list[Fact]:
    hotspots_by_path = _group_core_by_path(upstream, "hotspots.complexity")
    churn_by_path = _group_core_by_path(upstream, "git.churn")
    gaps: list[Fact] = []
    for path in sorted(set(hotspots_by_path) & set(churn_by_path)):
        hotspot_facts = hotspots_by_path[path]
        churn_facts = churn_by_path[path]
        hotspot_count = len(hotspot_facts)
        max_cc = max(
            (
                _extract_int(f.data, ("cc", "cyclomatic_complexity", "max_cc"), 0)
                for f in hotspot_facts
            ),
            default=0,
        )
        commit_count = max(
            (
                _extract_int(f.data, ("commit_count", "commits", "churn"), 0)
                for f in churn_facts
            ),
            default=0,
        )
        evidence_fact_ids = sorted(
            {f.fact_id for f in hotspot_facts} | {f.fact_id for f in churn_facts}
        )
        summary = (
            f"Core hotspot with high churn: {path} "
            f"(hotspots={hotspot_count}, max_cc={max_cc}, commits={commit_count})"
        )
        data: dict[str, object] = {
            "kind": "hotspot_x_churn",
            "path": path,
            "hotspot_count": hotspot_count,
            "max_cc": max_cc,
            "commit_count": commit_count,
            "evidence_fact_ids": evidence_fact_ids,
        }
        gaps.append(_make_gap_fact("hotspot_x_churn", path, summary, (path,), data))
    return gaps


def _reconcile_hotspot_x_unreferenced(upstream: list[Fact]) -> list[Fact]:
    hotspots_by_path = _group_core_by_path(upstream, "hotspots.complexity")
    unref_by_path = _group_core_by_path(upstream, "verification.unreferenced_modules")
    gaps: list[Fact] = []
    for path in sorted(set(hotspots_by_path) & set(unref_by_path)):
        hotspot_facts = hotspots_by_path[path]
        unref_facts = unref_by_path[path]
        hotspot_count = len(hotspot_facts)
        max_cc = max(
            (
                _extract_int(f.data, ("cc", "cyclomatic_complexity", "max_cc"), 0)
                for f in hotspot_facts
            ),
            default=0,
        )
        evidence_fact_ids = sorted(
            {f.fact_id for f in hotspot_facts} | {f.fact_id for f in unref_facts}
        )
        summary = (
            f"Core hotspot in unreferenced module: {path} "
            f"(hotspots={hotspot_count}, max_cc={max_cc})"
        )
        data: dict[str, object] = {
            "kind": "hotspot_x_unreferenced",
            "path": path,
            "hotspot_count": hotspot_count,
            "max_cc": max_cc,
            "evidence_fact_ids": evidence_fact_ids,
        }
        gaps.append(
            _make_gap_fact("hotspot_x_unreferenced", path, summary, (path,), data)
        )
    return gaps


def _has_core_arch_specs(upstream: list[Fact]) -> bool:
    for fact in upstream:
        if fact.scope == "core" and fact.subcategory in _CORE_ARCH_SPEC_SUBCATEGORIES:
            return True
    return False


def _add_non_empty_strings(target: set[str], items: object) -> None:
    if not isinstance(items, (list, tuple, set, frozenset)):
        return
    for item in items:
        if isinstance(item, str) and item.strip():
            target.add(item)


def _collect_spec_symbols(facts: list[Fact]) -> set[str]:
    symbols: set[str] = set()
    for fact in facts:
        if fact.scope == "core" and fact.subcategory == "arch_specs.symbols":
            _add_non_empty_strings(symbols, fact.data.get("symbols"))
    return symbols


def _extract_signature_ident(sig: str) -> str:
    text = sig.strip()
    for prefix in _SIGNATURE_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :].strip()
            break
    return text.split("(", 1)[0].strip()


def _extract_scalar_symbol(data: dict[str, object]) -> list[str]:
    for key in ("name", "symbol"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return [val]
    return []


def _extract_list_symbols(data: dict[str, object]) -> list[str]:
    raw_syms = data.get("symbols")
    if not isinstance(raw_syms, (list, tuple)):
        return []
    collected: list[str] = []
    for item in raw_syms:
        if isinstance(item, str):
            ident = _extract_signature_ident(item)
            if ident:
                collected.append(ident)
    return collected


def _extract_public_symbols(data: dict[str, object]) -> list[str]:
    return _extract_scalar_symbol(data) + _extract_list_symbols(data)


def _collect_module_names_by_path(facts: list[Fact]) -> dict[str, set[str]]:
    modules_by_path: dict[str, set[str]] = defaultdict(set)
    for path, mod_facts in _group_core_by_path(facts, "interfaces.modules").items():
        for fact in mod_facts:
            mod = fact.data.get("module")
            if isinstance(mod, str) and mod.strip():
                modules_by_path[path].add(mod)
    return modules_by_path


def _reconcile_spec_x_interface(upstream: list[Fact]) -> list[Fact]:
    if not _has_core_arch_specs(upstream):
        return []
    spec_symbols = _collect_spec_symbols(upstream)
    modules_by_path = _collect_module_names_by_path(upstream)
    api_by_path = _group_core_by_path(upstream, "interfaces.public_api")
    gaps: list[Fact] = []
    for path in sorted(api_by_path):
        api_facts = api_by_path[path]
        sorted_public_symbols = sorted(
            {sym for f in api_facts for sym in _extract_public_symbols(f.data)}
        )
        basename = path.rsplit("/", 1)[-1]
        candidates = (
            {path, basename}
            | set(sorted_public_symbols)
            | modules_by_path.get(path, set())
        )
        if not candidates.isdisjoint(spec_symbols):
            continue
        evidence_fact_ids = sorted({f.fact_id for f in api_facts})
        summary = (
            f"Core public interface missing from architecture specs: {path} "
            f"(symbols={len(sorted_public_symbols)})"
        )
        data: dict[str, object] = {
            "kind": "spec_x_interface",
            "path": path,
            "public_symbols": sorted_public_symbols,
            "evidence_fact_ids": evidence_fact_ids,
        }
        gaps.append(
            _make_gap_fact(
                "spec_x_interface",
                path,
                summary,
                (path, *sorted_public_symbols),
                data,
            )
        )
    return gaps


def _filter_facts(
    facts: list[Fact], *, is_core: bool, statuses: frozenset[str]
) -> list[dict[str, object]]:
    filtered: list[dict[str, object]] = []
    for fact in facts:
        scope_matches = (fact.scope == "core") if is_core else (fact.scope != "core")
        if scope_matches and fact.status in statuses:
            filtered.append(fact.to_dict())
    return filtered


def _build_subcategories(
    all_facts: list[Fact], cross_gaps: list[Fact]
) -> dict[str, list[dict[str, object]]]:
    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    for fact in all_facts:
        grouped[fact.subcategory].append(fact.to_dict())
    grouped["reconcile.core_gaps"] = [
        f.to_dict() for f in sorted(cross_gaps, key=lambda g: g.fact_id)
    ]
    grouped["reconcile.core_conflicts"] = _filter_facts(
        all_facts, is_core=True, statuses=frozenset({"conflict"})
    )
    grouped["reconcile.core_stale"] = _filter_facts(
        all_facts, is_core=True, statuses=frozenset({"stale"})
    )
    grouped["reconcile.core_unknowns"] = _filter_facts(
        all_facts, is_core=True, statuses=frozenset({"unknown"})
    )
    grouped["reconcile.non_core_flags"] = _filter_facts(
        all_facts, is_core=False, statuses=_FLAG_STATUSES
    )
    return {key: grouped[key] for key in sorted(grouped)}


def _build_summary(
    all_facts: list[Fact],
    subcategories: dict[str, list[dict[str, object]]],
) -> dict[str, object]:
    by_scope: dict[str, int] = {scope: 0 for scope in _ORDERED_SCOPES}
    by_status: dict[str, int] = {status: 0 for status in _ORDERED_STATUSES}
    core_gaps = 0
    for fact in all_facts:
        by_scope[fact.scope] += 1
        by_status[fact.status] += 1
        if fact.scope == "core" and fact.status == "gap":
            core_gaps += 1
    return {
        "total_facts": len(all_facts),
        "by_scope": by_scope,
        "by_status": by_status,
        "core_conflicts": len(subcategories["reconcile.core_conflicts"]),
        "core_gaps": core_gaps,
        "core_cross_gaps": len(subcategories["reconcile.core_gaps"]),
        "core_stale": len(subcategories["reconcile.core_stale"]),
        "core_unknowns": len(subcategories["reconcile.core_unknowns"]),
        "non_core_flags": len(subcategories["reconcile.non_core_flags"]),
    }


def reconcile_catalog(
    raw_signals: tuple[object, ...] | list[object], *, repo_name: str = ""
) -> dict[str, object]:
    if not isinstance(raw_signals, (tuple, list)):
        raise ValueError("raw_signals must be a tuple or list")
    if not isinstance(repo_name, str):
        raise ValueError("repo_name must be a string")
    normalized = [normalize_raw_signal(sig) for sig in raw_signals]
    upstream_facts = _deduplicate_and_disambiguate(normalized)
    raw_cross_gaps = (
        _reconcile_hotspot_x_churn(upstream_facts)
        + _reconcile_hotspot_x_unreferenced(upstream_facts)
        + _reconcile_spec_x_interface(upstream_facts)
    )
    cross_gaps = _assign_unique_gap_ids(upstream_facts, raw_cross_gaps)
    all_facts = sorted(upstream_facts + cross_gaps, key=lambda f: f.fact_id)
    facts_by_id = {f.fact_id: f.to_dict() for f in all_facts}
    subcategories = _build_subcategories(all_facts, cross_gaps)
    summary = _build_summary(all_facts, subcategories)
    return {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "repo_name": repo_name,
        "summary": summary,
        "facts_by_id": facts_by_id,
        "subcategories": subcategories,
    }
