from __future__ import annotations

SCHEMA_VERSION: str = "1.0"
_MANIFEST_KEYS: frozenset[str] = frozenset(
    {"schema_version", "extractors", "git", "unchecked_layers"}
)
_GIT_KEYS: frozenset[str] = frozenset(
    {"available", "shallow", "commits_requested", "commits_observed", "total_commits"}
)
_UNCHECKED_KEYS: frozenset[str] = frozenset({"layer", "reason"})


def build_capability_manifest(
    *,
    git_available: bool,
    git_shallow: bool,
    git_commits_requested: int,
    git_commits_observed: int,
    git_total_commits: int | None = None,
    enabled_extractors: tuple[str, ...] | list[str],
    skipped_checks: tuple[tuple[str, str], ...] | list[tuple[str, str]] = (),
) -> dict[str, object]:
    git_info = _validate_git_state(
        available=git_available,
        shallow=git_shallow,
        commits_requested=git_commits_requested,
        commits_observed=git_commits_observed,
        total_commits=git_total_commits,
    )
    extractors = _normalize_extractors(enabled_extractors)
    pairs = sorted(set(_normalize_skipped_checks(skipped_checks) + _collect_git_unchecked_layers(git_info)))
    unchecked = [{"layer": layer, "reason": reason} for layer, reason in pairs]
    return {"schema_version": SCHEMA_VERSION, "extractors": extractors, "git": git_info, "unchecked_layers": unchecked}


def validate_capability_manifest(manifest: object) -> None:
    if not isinstance(manifest, dict) or manifest.keys() != _MANIFEST_KEYS:
        raise ValueError("manifest must be a dict with exact required keys")
    version = manifest["schema_version"]
    if (type(version), version) != (str, SCHEMA_VERSION):
        raise ValueError(f"schema_version must be {SCHEMA_VERSION!r}")
    _validate_extractors(manifest["extractors"])
    git_info = manifest["git"]
    if not isinstance(git_info, dict) or git_info.keys() != _GIT_KEYS:
        raise ValueError("git must be a dict with exact required keys")
    _validate_git_state(
        available=git_info["available"],
        shallow=git_info["shallow"],
        commits_requested=git_info["commits_requested"],
        commits_observed=git_info["commits_observed"],
        total_commits=git_info["total_commits"],
    )
    _validate_unchecked_layers(manifest["unchecked_layers"])


def _require_bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a bool")
    return value


def _require_non_negative_int(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative int")
    return value


def _require_optional_non_negative_int(value: object, name: str) -> int | None:
    if value is None:
        return None
    return _require_non_negative_int(value, name)


def _require_trimmed_str(value: object, name: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{name} must be a non-empty trimmed str")
    return value


def _validate_git_state(
    *,
    available: object,
    shallow: object,
    commits_requested: object,
    commits_observed: object,
    total_commits: object = None,
) -> dict[str, object]:
    avail = _require_bool(available, "git.available")
    is_shallow = _require_bool(shallow, "git.shallow")
    requested = _require_non_negative_int(commits_requested, "git.commits_requested")
    observed = _require_non_negative_int(commits_observed, "git.commits_observed")
    total = _require_optional_non_negative_int(total_commits, "git.total_commits")
    _check_git_contradictions(available=avail, shallow=is_shallow, commits_observed=observed, total_commits=total)
    return {"available": avail, "shallow": is_shallow, "commits_requested": requested, "commits_observed": observed, "total_commits": total}


def _check_git_contradictions(
    *, available: bool, shallow: bool, commits_observed: int, total_commits: int | None
) -> None:
    if not available:
        if any((shallow, commits_observed > 0, total_commits is not None)):
            raise ValueError("git unavailable contradicts shallow, commits_observed, or total_commits")
        return
    if total_commits is not None and commits_observed > total_commits:
        raise ValueError("git.commits_observed cannot exceed git.total_commits")


def _collect_git_unchecked_layers(git_info: dict[str, object]) -> list[tuple[str, str]]:
    if git_info["available"] is False:
        return [("git_history", "git_unavailable")]
    entries: list[tuple[str, str]] = []
    if git_info["shallow"] is True:
        entries.append(("git_history", "shallow_clone"))
    total = git_info["total_commits"]
    if total is None or git_info["commits_observed"] < total:  # type: ignore[operator]
        entries.append(("git_history", "partial_git_history"))
    return entries


def _normalize_extractors(enabled_extractors: object) -> list[str]:
    if not isinstance(enabled_extractors, (tuple, list)):
        raise ValueError("enabled_extractors must be a tuple or list")
    normalized: set[str] = set()
    for item in enabled_extractors:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("each extractor must be a non-empty str")
        normalized.add(item.strip())
    return sorted(normalized)


def _normalize_skipped_checks(skipped_checks: object) -> list[tuple[str, str]]:
    if not isinstance(skipped_checks, (tuple, list)):
        raise ValueError("skipped_checks must be a tuple or list")
    normalized: list[tuple[str, str]] = []
    for entry in skipped_checks:
        if not isinstance(entry, tuple) or len(entry) != 2:
            raise ValueError("each skipped_checks entry must be a 2-tuple")
        layer, reason = entry
        if (type(layer), type(reason)) != (str, str):
            raise ValueError("skipped_checks layer and reason must be strings")
        normalized.append((_require_trimmed_str(layer.strip(), "layer"), _require_trimmed_str(reason.strip(), "reason")))
    return normalized


def _validate_extractors(extractors: object) -> None:
    if not isinstance(extractors, list):
        raise ValueError("extractors must be a list")
    validated = [_require_trimmed_str(item, "extractors[]") for item in extractors]
    if validated != sorted(set(validated)):
        raise ValueError("extractors must be sorted and unique")


def _validate_unchecked_layers(unchecked_layers: object) -> None:
    if not isinstance(unchecked_layers, list):
        raise ValueError("unchecked_layers must be a list")
    pairs: list[tuple[str, str]] = []
    for entry in unchecked_layers:
        if not isinstance(entry, dict) or entry.keys() != _UNCHECKED_KEYS:
            raise ValueError("each unchecked_layers entry must be a dict with layer and reason")
        layer = _require_trimmed_str(entry["layer"], "unchecked_layers[].layer")
        reason = _require_trimmed_str(entry["reason"], "unchecked_layers[].reason")
        pairs.append((layer, reason))
    if pairs != sorted(set(pairs)):
        raise ValueError("unchecked_layers must be sorted and unique")
