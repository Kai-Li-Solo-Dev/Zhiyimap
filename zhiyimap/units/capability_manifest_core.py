from __future__ import annotations

__all__ = [
    "SCHEMA_VERSION",
    "build_capability_manifest",
    "validate_capability_manifest",
]

SCHEMA_VERSION: str = "1.0"
_MANIFEST_KEYS: frozenset[str] = frozenset(
    {"schema_version", "extractors", "git", "unchecked_layers"}
)
_GIT_KEYS: frozenset[str] = frozenset(
    {"available", "shallow", "commits_requested", "commits_observed"}
)
_UNCHECKED_KEYS: frozenset[str] = frozenset({"layer", "reason"})


def _require_bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a bool")
    return value


def _require_non_negative_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative int")
    return value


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
) -> dict[str, object]:
    avail = _require_bool(available, "git_available")
    is_shallow = _require_bool(shallow, "git_shallow")
    req = _require_non_negative_int(commits_requested, "git_commits_requested")
    obs = _require_non_negative_int(commits_observed, "git_commits_observed")
    if not avail and (is_shallow or obs > 0):
        raise ValueError("contradictory git state when git_available is False")
    return {
        "available": avail,
        "shallow": is_shallow,
        "commits_requested": req,
        "commits_observed": obs,
    }


def _normalize_extractors(enabled_extractors: object) -> list[str]:
    if not isinstance(enabled_extractors, (tuple, list)):
        raise ValueError("enabled_extractors must be a list or tuple")
    cleaned: set[str] = set()
    for item in enabled_extractors:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("enabled_extractors entries must be non-empty str")
        cleaned.add(item.strip())
    return sorted(cleaned)


def _parse_skipped_check_item(entry: object) -> tuple[str, str]:
    if not isinstance(entry, (tuple, list)) or len(entry) != 2:
        raise ValueError("skipped_checks entries must be 2-tuples of (layer, reason)")
    layer, reason = entry
    if not isinstance(layer, str) or not layer.strip():
        raise ValueError("skipped_checks layer must be a non-empty str")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("skipped_checks reason must be a non-empty str")
    return (layer.strip(), reason.strip())


def _normalize_skipped_checks(skipped_checks: object) -> list[tuple[str, str]]:
    if not isinstance(skipped_checks, (tuple, list)):
        raise ValueError("skipped_checks must be a list or tuple")
    return [_parse_skipped_check_item(entry) for entry in skipped_checks]


def _collect_unchecked_layers(
    git_state: dict[str, object],
    skipped_pairs: list[tuple[str, str]],
) -> list[dict[str, str]]:
    pairs: set[tuple[str, str]] = set(skipped_pairs)
    if not git_state["available"]:
        pairs.add(("git_history", "git_unavailable"))
    else:
        if git_state["shallow"]:
            pairs.add(("git_history", "shallow_clone"))
        if int(git_state["commits_observed"]) < int(git_state["commits_requested"]):  # type: ignore[arg-type]
            pairs.add(("git_history", "partial_git_history"))
    return [{"layer": layer, "reason": reason} for layer, reason in sorted(pairs)]


def build_capability_manifest(
    *,
    git_available: bool,
    git_shallow: bool,
    git_commits_requested: int,
    git_commits_observed: int,
    enabled_extractors: tuple[str, ...] | list[str],
    skipped_checks: tuple[tuple[str, str], ...] | list[tuple[str, str]] = (),
) -> dict[str, object]:
    git_state = _validate_git_state(
        available=git_available,
        shallow=git_shallow,
        commits_requested=git_commits_requested,
        commits_observed=git_commits_observed,
    )
    extractors = _normalize_extractors(enabled_extractors)
    skipped_pairs = _normalize_skipped_checks(skipped_checks)
    unchecked_layers = _collect_unchecked_layers(git_state, skipped_pairs)
    return {
        "schema_version": SCHEMA_VERSION,
        "extractors": extractors,
        "git": git_state,
        "unchecked_layers": unchecked_layers,
    }


def _validate_extractors(extractors: object) -> None:
    if not isinstance(extractors, list):
        raise ValueError("extractors must be a list")
    cleaned = [_require_trimmed_str(item, "extractors[]") for item in extractors]
    if cleaned != sorted(set(cleaned)):
        raise ValueError("extractors must be sorted and unique")


def _validate_unchecked_layers(unchecked_layers: object) -> None:
    if not isinstance(unchecked_layers, list):
        raise ValueError("unchecked_layers must be a list")
    pairs: list[tuple[str, str]] = []
    for entry in unchecked_layers:
        if not isinstance(entry, dict) or set(entry.keys()) != _UNCHECKED_KEYS:
            raise ValueError("unchecked_layers entry must have exact keys {layer, reason}")
        layer = _require_trimmed_str(entry["layer"], "unchecked_layers[].layer")
        reason = _require_trimmed_str(entry["reason"], "unchecked_layers[].reason")
        pairs.append((layer, reason))
    if pairs != sorted(set(pairs)):
        raise ValueError("unchecked_layers must be sorted and unique")


def validate_capability_manifest(manifest: object) -> None:
    if not isinstance(manifest, dict) or set(manifest.keys()) != _MANIFEST_KEYS:
        raise ValueError("manifest must be a dict with exact canonical keys")
    if manifest["schema_version"] != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version: {manifest['schema_version']!r}")
    _validate_extractors(manifest["extractors"])
    git_obj = manifest["git"]
    if not isinstance(git_obj, dict) or set(git_obj.keys()) != _GIT_KEYS:
        raise ValueError("manifest.git must be a dict with exact canonical keys")
    _validate_git_state(
        available=git_obj["available"],
        shallow=git_obj["shallow"],
        commits_requested=git_obj["commits_requested"],
        commits_observed=git_obj["commits_observed"],
    )
    _validate_unchecked_layers(manifest["unchecked_layers"])
