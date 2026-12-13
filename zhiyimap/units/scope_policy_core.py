"""Pure, deterministic, fail-closed repo-relative POSIX path normalization and scope classification."""

from __future__ import annotations

from dataclasses import dataclass
import fnmatch

VALID_SCOPES: frozenset[str] = frozenset({
    "ignored",
    "core",
    "tests",
    "examples",
    "docs",
})

_DEFAULT_IGNORE_SEGMENTS: frozenset[str] = frozenset({
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".hypothesis",
    "node_modules",
    "target",
    "dist",
    "build",
    ".venv",
    "venv",
    ".tox",
    ".intake",
})

_EXAMPLE_SEGMENTS: frozenset[str] = frozenset({
    "examples",
    "example",
    "benchmarks",
    "benchmark",
    "samples",
})

_TEST_SEGMENTS: frozenset[str] = frozenset({
    "tests",
    "test",
})

_CONSTRAINT_RULE_FILES: frozenset[str] = frozenset({
    "AGENTS.md",
    "CLAUDE.md",
    "CONTRIBUTING.md",
    "SKILL.md",
})

_LICENSE_PREFIXES: tuple[str, ...] = (
    "license",
    "notice",
)


@dataclass(frozen=True, slots=True)
class ScopePolicy:
    custom_overrides: tuple[tuple[str, str], ...] = ()
    custom_ignores: tuple[str, ...] = ()


def _has_windows_drive_prefix(path: str) -> bool:
    return len(path) >= 2 and path[1] == ":" and "a" <= path[0].lower() <= "z"


def _extract_repo_segments(path: str, raw_path: str) -> list[str]:
    segments: list[str] = []
    for seg in path.split("/"):
        if seg == "..":
            raise ValueError(f"Path traversal is not allowed: {raw_path!r}")
        if seg not in ("", "."):
            segments.append(seg)
    return segments


def normalize_repo_path(raw_path: str) -> str:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("Path must be a non-empty string.")
    path = raw_path.replace("\\", "/")
    if path.startswith("/") or _has_windows_drive_prefix(path):
        raise ValueError(f"Absolute path is not allowed: {raw_path!r}")
    segments = _extract_repo_segments(path, raw_path)
    if not segments:
        raise ValueError(f"Normalized path is empty: {raw_path!r}")
    return "/".join(segments)


def _validate_override_entry(entry: object) -> None:
    if not isinstance(entry, (tuple, list)) or len(entry) != 2:
        raise ValueError(f"Invalid custom_overrides entry: {entry!r}")
    pattern, scope = entry
    if not isinstance(pattern, str) or not pattern.strip():
        raise ValueError(f"Invalid override pattern: {pattern!r}")
    if not isinstance(scope, str) or scope not in VALID_SCOPES:
        raise ValueError(f"Invalid override scope: {scope!r}")


def _validate_ignore_entry(pattern: object) -> None:
    if not isinstance(pattern, str) or not pattern.strip():
        raise ValueError(f"Invalid custom_ignores pattern: {pattern!r}")


def validate_policy(policy: ScopePolicy) -> None:
    if not isinstance(policy, ScopePolicy):
        raise ValueError(f"Expected ScopePolicy instance, got {type(policy).__name__}")
    if not isinstance(policy.custom_overrides, (tuple, list)):
        raise ValueError("custom_overrides must be a tuple or list of (pattern, scope) pairs.")
    for entry in policy.custom_overrides:
        _validate_override_entry(entry)
    if not isinstance(policy.custom_ignores, (tuple, list)):
        raise ValueError("custom_ignores must be a tuple or list of patterns.")
    for pattern in policy.custom_ignores:
        _validate_ignore_entry(pattern)


def _normalize_pattern(pattern: str) -> tuple[str, ...]:
    segs: list[str] = []
    for seg in pattern.replace("\\", "/").split("/"):
        if seg in ("", "."):
            continue
        if seg == "**" and segs and segs[-1] == "**":
            continue
        segs.append(seg)
    return tuple(segs)


def _match_glob_segments(path_segs: tuple[str, ...], pat_segs: tuple[str, ...]) -> bool:
    pat_len = len(pat_segs)
    prev = [False] * (pat_len + 1)
    prev[0] = True
    for j in range(1, pat_len + 1):
        if pat_segs[j - 1] == "**":
            prev[j] = prev[j - 1]
    for seg in path_segs:
        curr = [False] * (pat_len + 1)
        for j in range(1, pat_len + 1):
            pat = pat_segs[j - 1]
            if pat == "**":
                curr[j] = curr[j - 1] or prev[j]
            elif fnmatch.fnmatchcase(seg, pat):
                curr[j] = prev[j - 1]
        prev = curr
    return prev[pat_len]


def _glob_match(norm_path: str, pattern: str) -> bool:
    return _match_glob_segments(tuple(norm_path.split("/")), _normalize_pattern(pattern))


def _match_custom_overrides(
    norm_path: str,
    overrides: tuple[tuple[str, str], ...],
) -> str | None:
    for pattern, scope in overrides:
        if _glob_match(norm_path, pattern):
            return scope
    return None


def _match_custom_ignores(norm_path: str, ignores: tuple[str, ...]) -> bool:
    return any(_glob_match(norm_path, pattern) for pattern in ignores)


def _is_default_ignored(segments: tuple[str, ...]) -> bool:
    return not _DEFAULT_IGNORE_SEGMENTS.isdisjoint(segments)


def _is_test_filename(filename_lower: str) -> bool:
    if filename_lower == "conftest.py":
        return True
    return (
        fnmatch.fnmatchcase(filename_lower, "test_*.py")
        or fnmatch.fnmatchcase(filename_lower, "*_test.py")
    )


def _is_core_spec_exception(norm_path: str, segments: tuple[str, ...]) -> bool:
    if norm_path in ("structure_map.md", "docs/harness-map.md"):
        return True
    if _glob_match(norm_path, "units/**/*.md") or _glob_match(norm_path, "specs/**/*.md"):
        return True
    if len(segments) == 2 and segments[0] == "docs":
        fname_lower = segments[1].lower()
        return "spec" in fname_lower and fname_lower.endswith(".md")
    return False


def _is_docs_file(norm_path: str, segments: tuple[str, ...]) -> bool:
    if segments[-1] in _CONSTRAINT_RULE_FILES:
        return False
    if _glob_match(norm_path, "docs/**/*.md"):
        return True
    if len(segments) != 1:
        return False
    fname_lower = segments[0].lower()
    if fname_lower.endswith(".md"):
        return True
    return fname_lower.startswith(_LICENSE_PREFIXES) or fname_lower == "commercial-license.md"


def _classify_default_scope(norm_path: str, segments: tuple[str, ...]) -> str:
    lower_set = set(map(str.lower, segments))
    if not lower_set.isdisjoint(_EXAMPLE_SEGMENTS):
        return "examples"
    if not lower_set.isdisjoint(_TEST_SEGMENTS) or _is_test_filename(segments[-1].lower()):
        return "tests"
    if "fixtures" in lower_set:
        return "examples"
    if _is_core_spec_exception(norm_path, segments):
        return "core"
    if _is_docs_file(norm_path, segments):
        return "docs"
    return "core"


def classify_path(raw_path: str, policy: ScopePolicy | None = None) -> str:
    if policy is not None:
        validate_policy(policy)
    norm_path = normalize_repo_path(raw_path)
    segments = tuple(norm_path.split("/"))
    if policy is not None:
        override = _match_custom_overrides(norm_path, policy.custom_overrides)
        if override is not None:
            return override
        if _match_custom_ignores(norm_path, policy.custom_ignores):
            return "ignored"
    if _is_default_ignored(segments):
        return "ignored"
    return _classify_default_scope(norm_path, segments)
