from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
import re

ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
ALL_SCOPES: frozenset[str] = frozenset({"ignored", "core", "tests", "examples", "docs"})
DEFAULT_COMMIT_DELIMITER: str = "---COMMIT---"
DEFAULT_CHURN_THRESHOLD: int = 3
DEFAULT_COCHANGE_MIN_COUNT: int = 2
DEFAULT_MAX_FILES_PER_COMMIT: int = 20

_ORDERED_SCOPES: tuple[str, ...] = ("core", "tests", "examples", "docs")
_HEX_HASH_RE: re.Pattern[str] = re.compile(r"^[0-9a-fA-F]{7,40}$")


@dataclass(frozen=True)
class RawSignal:
    category: str
    subcategory: str
    scope: str
    status: str
    source_ref: str
    summary: str
    join_keys: tuple[str, ...]
    raw_fingerprint_input: str
    data: dict[str, object]


def _normalize_path(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    text = text.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def _validate_scope_entry(key: object, value: object) -> tuple[str, str]:
    if not isinstance(key, str) or key.strip() == "":
        raise ValueError("path_scopes keys must be non-empty strings")
    normalized_key = _normalize_path(key)
    if normalized_key == "":
        raise ValueError("path_scopes keys must normalize to non-empty paths")
    if not isinstance(value, str) or value not in ALL_SCOPES:
        raise ValueError(f"path_scopes value must be one of {sorted(ALL_SCOPES)}")
    return normalized_key, value


def _validate_path_scopes(path_scopes: dict[str, str]) -> dict[str, str]:
    if not isinstance(path_scopes, dict):
        raise ValueError("path_scopes must be a dict")
    normalized: dict[str, str] = {}
    for key, value in path_scopes.items():
        norm_key, norm_val = _validate_scope_entry(key, value)
        normalized[norm_key] = norm_val
    return normalized


def _resolve_scope(path: str, normalized_scopes: dict[str, str]) -> str:
    return normalized_scopes.get(path, "core")


def _validate_int_min(value: object, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _make_unknown_signal(
    source_ref: str,
    summary: str,
    raw_fingerprint_input: str,
    data: dict[str, object],
) -> RawSignal:
    return RawSignal(
        category="git",
        subcategory="git.unknowns",
        scope="core",
        status="unknown",
        source_ref=source_ref,
        summary=summary,
        join_keys=(source_ref,),
        raw_fingerprint_input=raw_fingerprint_input,
        data=data,
    )


def _parse_porcelain_line(line: str) -> tuple[str, str] | None:
    if len(line) < 4 or line[2] != " ":
        return None
    xy = line[:2]
    raw_payload = line[3:]
    if not xy.strip() or not raw_payload.strip():
        return None
    return xy, raw_payload


def _parse_rename_payload(raw_payload: str) -> tuple[str, str] | None:
    old_raw, new_raw = raw_payload.split(" -> ", 1)
    old_path = _normalize_path(old_raw)
    new_path = _normalize_path(new_raw)
    if not old_path or not new_path:
        return None
    return old_path, new_path


def _classify_porcelain_entry(
    xy: str,
    raw_payload: str,
) -> tuple[str, str | tuple[str, str]] | None:
    is_rename_code = "R" in xy or "C" in xy
    if is_rename_code and " -> " in raw_payload:
        pair = _parse_rename_payload(raw_payload)
        return ("renamed", pair) if pair is not None else None
    path = _normalize_path(raw_payload)
    if not path:
        return None
    if xy == "??":
        return "untracked", path
    if "D" in xy:
        return "deleted", path
    return "modified", path


def _record_porcelain_entry(
    classified: tuple[str, str | tuple[str, str]],
    normalized_scopes: dict[str, str],
    path_buckets: dict[str, set[str]],
    renamed_bucket: set[tuple[str, str]],
) -> None:
    bucket, entry = classified
    if bucket == "renamed":
        assert isinstance(entry, tuple)
        if _resolve_scope(entry[1], normalized_scopes) != "ignored":
            renamed_bucket.add(entry)
        return
    assert isinstance(entry, str)
    if _resolve_scope(entry, normalized_scopes) != "ignored":
        path_buckets[bucket].add(entry)


def _count_by_scope(
    modified: list[str],
    untracked: list[str],
    deleted: list[str],
    renamed: list[dict[str, str]],
    normalized_scopes: dict[str, str],
) -> dict[str, int]:
    counts: dict[str, int] = {scope: 0 for scope in _ORDERED_SCOPES}
    for path in (*modified, *untracked, *deleted):
        counts[_resolve_scope(path, normalized_scopes)] += 1
    for item in renamed:
        counts[_resolve_scope(item["to"], normalized_scopes)] += 1
    return counts


def _build_working_tree_signal(
    path_buckets: dict[str, set[str]],
    renamed_bucket: set[tuple[str, str]],
    normalized_scopes: dict[str, str],
) -> RawSignal:
    modified = sorted(path_buckets["modified"])
    untracked = sorted(path_buckets["untracked"])
    deleted = sorted(path_buckets["deleted"])
    renamed = [
        {"from": old_path, "to": new_path}
        for old_path, new_path in sorted(renamed_bucket)
    ]
    total_dirty = len(modified) + len(untracked) + len(deleted) + len(renamed)
    is_clean = total_dirty == 0
    by_scope = _count_by_scope(modified, untracked, deleted, renamed, normalized_scopes)
    if is_clean:
        summary = "Working tree is clean"
    else:
        summary = (
            f"Working tree has {total_dirty} dirty entries "
            f"({len(modified)} modified, {len(untracked)} untracked, "
            f"{len(deleted)} deleted, {len(renamed)} renamed)"
        )
    return RawSignal(
        category="git",
        subcategory="git.working_tree",
        scope="core",
        status="verified" if is_clean else "gap",
        source_ref="git:status",
        summary=summary,
        join_keys=("git:status",),
        raw_fingerprint_input=(
            f"git:working_tree:clean={is_clean}:total={total_dirty}"
            f":m={len(modified)}:u={len(untracked)}:d={len(deleted)}:r={len(renamed)}"
        ),
        data={
            "is_clean": is_clean,
            "total_dirty": total_dirty,
            "modified": modified,
            "untracked": untracked,
            "deleted": deleted,
            "renamed": renamed,
            "by_scope": by_scope,
        },
    )


def parse_git_status_porcelain(
    status_text: str,
    path_scopes: dict[str, str],
) -> tuple[RawSignal, ...]:
    if not isinstance(status_text, str):
        raise ValueError("status_text must be a str")
    normalized_scopes = _validate_path_scopes(path_scopes)

    path_buckets: dict[str, set[str]] = {
        "modified": set(),
        "untracked": set(),
        "deleted": set(),
    }
    renamed_bucket: set[tuple[str, str]] = set()
    unknown_signals: list[RawSignal] = []

    for line in status_text.splitlines():
        if not line.strip():
            continue
        parsed = _parse_porcelain_line(line)
        classified = _classify_porcelain_entry(*parsed) if parsed is not None else None
        if classified is None:
            unknown_signals.append(
                _make_unknown_signal(
                    source_ref="git:status",
                    summary=f"Malformed git status porcelain line: {line}",
                    raw_fingerprint_input=f"git:unknown:malformed_status_line:{line}",
                    data={"reason": "malformed_status_line", "line": line},
                )
            )
        else:
            _record_porcelain_entry(
                classified,
                normalized_scopes,
                path_buckets,
                renamed_bucket,
            )

    working_tree_signal = _build_working_tree_signal(
        path_buckets,
        renamed_bucket,
        normalized_scopes,
    )
    return (working_tree_signal, *unknown_signals)


def _split_commit_blocks(log_text: str, delimiter: str) -> list[list[str]]:
    blocks: list[list[str]] = []
    current: list[str] | None = None
    for line in log_text.splitlines():
        if line.strip() == delimiter:
            current = []
            blocks.append(current)
        elif current is not None:
            current.append(line)
    return blocks


def _parse_commit_block(
    block_lines: list[str],
    normalized_scopes: dict[str, str],
) -> frozenset[str]:
    non_empty = [ln.strip() for ln in block_lines if ln.strip()]
    if not non_empty:
        return frozenset()
    start_idx = 1 if _HEX_HASH_RE.match(non_empty[0]) else 0
    files: set[str] = set()
    for raw in non_empty[start_idx:]:
        path = _normalize_path(raw)
        if path and _resolve_scope(path, normalized_scopes) != "ignored":
            files.add(path)
    return frozenset(files)


def _build_churn_signals(
    churn_counts: Counter[str],
    total_commits: int,
    churn_threshold: int,
    normalized_scopes: dict[str, str],
) -> list[RawSignal]:
    qualifying = sorted(
        ((path, count) for path, count in churn_counts.items() if count >= churn_threshold),
        key=lambda item: (-item[1], item[0]),
    )
    return [
        RawSignal(
            category="git",
            subcategory="git.churn",
            scope=_resolve_scope(path, normalized_scopes),
            status="verified",
            source_ref=path,
            summary=f"{path} changed in {count}/{total_commits} commits",
            join_keys=(path,),
            raw_fingerprint_input=f"git:churn:{path}:{count}:{total_commits}",
            data={"path": path, "commit_count": count, "total_commits": total_commits},
        )
        for path, count in qualifying
    ]


def _collect_cochange_counts(
    commit_file_sets: list[frozenset[str]],
    normalized_scopes: dict[str, str],
    max_files_per_commit: int,
) -> Counter[tuple[str, str]]:
    pair_counts: Counter[tuple[str, str]] = Counter()
    for file_set in commit_file_sets:
        core_files = sorted(
            path
            for path in file_set
            if _resolve_scope(path, normalized_scopes) == "core"
        )
        if 2 <= len(core_files) <= max_files_per_commit:
            pair_counts.update(combinations(core_files, 2))
    return pair_counts


def _build_cochange_signals(
    pair_counts: Counter[tuple[str, str]],
    churn_counts: Counter[str],
    cochange_min_count: int,
) -> list[RawSignal]:
    qualifying = sorted(
        (
            (pair, count)
            for pair, count in pair_counts.items()
            if count >= cochange_min_count
        ),
        key=lambda item: (-item[1], item[0][0], item[0][1]),
    )
    signals: list[RawSignal] = []
    for (file_a, file_b), count in qualifying:
        union_count = churn_counts[file_a] + churn_counts[file_b] - count
        jaccard = round(count / union_count, 4)
        signals.append(
            RawSignal(
                category="git",
                subcategory="git.cochange",
                scope="core",
                status="verified",
                source_ref=f"{file_a} <-> {file_b}",
                summary=f"{file_a} and {file_b} co-changed in {count} commits (Jaccard {jaccard:.4f})",
                join_keys=(file_a, file_b),
                raw_fingerprint_input=f"git:cochange:{file_a}:{file_b}:{count}:{jaccard:.4f}",
                data={
                    "file_a": file_a,
                    "file_b": file_b,
                    "cochange_count": count,
                    "jaccard": jaccard,
                },
            )
        )
    return signals


def parse_git_log_name_only(
    log_text: str,
    path_scopes: dict[str, str],
    *,
    commit_delimiter: str = DEFAULT_COMMIT_DELIMITER,
    churn_threshold: int = DEFAULT_CHURN_THRESHOLD,
    cochange_min_count: int = DEFAULT_COCHANGE_MIN_COUNT,
    max_files_per_commit: int = DEFAULT_MAX_FILES_PER_COMMIT,
) -> tuple[RawSignal, ...]:
    if not isinstance(log_text, str):
        raise ValueError("log_text must be a str")
    normalized_scopes = _validate_path_scopes(path_scopes)
    if not isinstance(commit_delimiter, str) or commit_delimiter.strip() == "":
        raise ValueError("commit_delimiter must be a non-empty str")
    validated_churn = _validate_int_min(churn_threshold, "churn_threshold", 1)
    validated_cochange = _validate_int_min(cochange_min_count, "cochange_min_count", 1)
    validated_max_files = _validate_int_min(max_files_per_commit, "max_files_per_commit", 2)

    if log_text.strip() == "":
        return (
            _make_unknown_signal(
                source_ref="git:log",
                summary="Git log output is empty",
                raw_fingerprint_input="git:unknown:empty_git_log",
                data={"reason": "empty_git_log"},
            ),
        )

    delimiter = commit_delimiter.strip()
    blocks = _split_commit_blocks(log_text, delimiter)
    if not blocks:
        return (
            _make_unknown_signal(
                source_ref="git:log",
                summary=f"Git log output is missing commit delimiter '{delimiter}'",
                raw_fingerprint_input=f"git:unknown:missing_commit_delimiter:{delimiter}",
                data={"reason": "missing_commit_delimiter"},
            ),
        )

    commit_file_sets = [_parse_commit_block(block, normalized_scopes) for block in blocks]
    churn_counts: Counter[str] = Counter()
    for file_set in commit_file_sets:
        churn_counts.update(file_set)

    churn_signals = _build_churn_signals(
        churn_counts,
        len(blocks),
        validated_churn,
        normalized_scopes,
    )
    pair_counts = _collect_cochange_counts(
        commit_file_sets,
        normalized_scopes,
        validated_max_files,
    )
    cochange_signals = _build_cochange_signals(
        pair_counts,
        churn_counts,
        validated_cochange,
    )
    return (*churn_signals, *cochange_signals)
