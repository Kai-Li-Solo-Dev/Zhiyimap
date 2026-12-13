from __future__ import annotations

from dataclasses import dataclass
import re

__all__ = [
    "FACT_ID_PATTERN",
    "VerificationResult",
    "extract_fact_ids_from_text",
    "extract_fact_ids_from_report",
    "verify_report",
]

FACT_ID_PATTERN: str = (
    r"(?<![A-Za-z0-9_.:#-])[a-z_]+\.[a-z_]+:[0-9a-f]{12}(?:#[1-9][0-9]*)?(?![A-Za-z0-9_.:#-])"
)
_FACT_ID_RE: re.Pattern[str] = re.compile(FACT_ID_PATTERN)


@dataclass(frozen=True)
class VerificationResult:
    passed: bool
    cited_fact_ids: tuple[str, ...]
    valid_cited_fact_ids: tuple[str, ...]
    hallucinated_fact_ids: tuple[str, ...]
    dropped_core_conflicts: tuple[str, ...]
    summary: str

    def to_dict(self) -> dict[str, object]:
        return {
            "passed": self.passed,
            "cited_fact_ids": list(self.cited_fact_ids),
            "valid_cited_fact_ids": list(self.valid_cited_fact_ids),
            "hallucinated_fact_ids": list(self.hallucinated_fact_ids),
            "dropped_core_conflicts": list(self.dropped_core_conflicts),
            "summary": self.summary,
        }


def extract_fact_ids_from_text(report_text: str) -> tuple[str, ...]:
    if not isinstance(report_text, str):
        raise ValueError("report_text must be a str")
    return tuple(sorted(set(_FACT_ID_RE.findall(report_text))))


def extract_fact_ids_from_report(report: str | dict[str, object]) -> tuple[str, ...]:
    if isinstance(report, str):
        return extract_fact_ids_from_text(report)
    if not isinstance(report, dict):
        raise ValueError("report must be a str or dict")
    found = _extract_explicit_cited_ids(report)
    for key, val in report.items():
        if key != "cited_fact_ids":
            _collect_text_fact_ids(val, found)
    return tuple(sorted(found))


def verify_report(
    catalog: dict[str, object],
    report: str | dict[str, object],
    require_all_core_conflicts: bool = False,
) -> VerificationResult:
    if not isinstance(require_all_core_conflicts, bool):
        raise ValueError("require_all_core_conflicts must be a bool")
    if not isinstance(catalog, dict):
        raise ValueError("catalog must be a dict")
    facts_by_id = _validate_facts_by_id(catalog.get("facts_by_id"))
    required_core_conflicts = _collect_required_core_conflicts(facts_by_id, catalog)
    cited = extract_fact_ids_from_report(report)
    known_ids = set(facts_by_id.keys())
    valid_cited = tuple(fid for fid in cited if fid in known_ids)
    hallucinated = tuple(fid for fid in cited if fid not in known_ids)
    dropped = (
        tuple(sorted(required_core_conflicts - set(cited)))
        if require_all_core_conflicts
        else ()
    )
    passed = (len(hallucinated) == 0) and (len(dropped) == 0)
    summary = _build_summary(passed, valid_cited, hallucinated, dropped)
    return VerificationResult(
        passed=passed,
        cited_fact_ids=cited,
        valid_cited_fact_ids=valid_cited,
        hallucinated_fact_ids=hallucinated,
        dropped_core_conflicts=dropped,
        summary=summary,
    )


def _extract_explicit_cited_ids(report: dict[str, object]) -> set[str]:
    if "cited_fact_ids" not in report:
        return set()
    raw_cited = report["cited_fact_ids"]
    if not isinstance(raw_cited, (list, tuple)):
        raise ValueError(
            "report['cited_fact_ids'] must be a list or tuple of non-empty strings"
        )
    result: set[str] = set()
    for item in raw_cited:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(
                "each entry in cited_fact_ids must be a non-empty, non-whitespace str"
            )
        result.add(item.strip())
    return result


def _collect_text_fact_ids(value: object, found: set[str]) -> None:
    if isinstance(value, str):
        found.update(_FACT_ID_RE.findall(value))
    elif isinstance(value, dict):
        for nested_val in value.values():
            _collect_text_fact_ids(nested_val, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_text_fact_ids(item, found)


def _validate_facts_by_id(facts_by_id: object) -> dict[str, dict[str, object]]:
    if not isinstance(facts_by_id, dict):
        raise ValueError("catalog['facts_by_id'] must be a dict")
    for fact_id, fact in facts_by_id.items():
        if not isinstance(fact_id, str) or not fact_id.strip():
            raise ValueError(
                "facts_by_id keys must be non-empty, non-whitespace strings"
            )
        if not isinstance(fact, dict):
            raise ValueError("facts_by_id values must be dicts")
    return facts_by_id


def _extract_subcategory_core_conflicts(catalog: dict[str, object]) -> set[str]:
    if "subcategories" not in catalog:
        return set()
    subcategories = catalog["subcategories"]
    if not isinstance(subcategories, dict):
        raise ValueError("catalog['subcategories'] must be a dict")
    if "reconcile.core_conflicts" not in subcategories:
        return set()
    entries = subcategories["reconcile.core_conflicts"]
    if not isinstance(entries, list):
        raise ValueError(
            "subcategories['reconcile.core_conflicts'] must be a list of dicts"
        )
    return _collect_core_conflict_ids_from_entries(entries)


def _collect_core_conflict_ids_from_entries(entries: list[object]) -> set[str]:
    ids: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("each entry in reconcile.core_conflicts must be a dict")
        fid = entry.get("fact_id")
        if isinstance(fid, str) and fid.strip():
            ids.add(fid.strip())
    return ids


def _collect_required_core_conflicts(
    facts_by_id: dict[str, dict[str, object]],
    catalog: dict[str, object],
) -> set[str]:
    required: set[str] = set()
    for fact_id, fact in facts_by_id.items():
        if fact.get("scope") == "core" and fact.get("status") == "conflict":
            required.add(fact_id)
    required.update(_extract_subcategory_core_conflicts(catalog))
    return required


def _build_summary(
    passed: bool,
    valid_cited: tuple[str, ...],
    hallucinated: tuple[str, ...],
    dropped: tuple[str, ...],
) -> str:
    if passed:
        return (
            f"PASS: {len(valid_cited)} valid citation(s), "
            "0 hallucinated, 0 dropped core conflict(s)."
        )
    reasons: list[str] = []
    if hallucinated:
        reasons.append(
            f"{len(hallucinated)} hallucinated fact_id(s): {', '.join(hallucinated)}"
        )
    if dropped:
        reasons.append(
            f"{len(dropped)} dropped core conflict(s): {', '.join(dropped)}"
        )
    return f"FAIL: {'; '.join(reasons)}."
