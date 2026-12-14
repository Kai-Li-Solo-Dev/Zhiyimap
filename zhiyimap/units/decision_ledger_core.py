from dataclasses import dataclass
import json
import re

ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
ALL_SCOPES: frozenset[str] = frozenset(
    {"ignored", "core", "tests", "examples", "docs"}
)
CONSTRAINT_FILENAMES: frozenset[str] = frozenset(
    {
        "AGENTS.md",
        "CLAUDE.md",
        "CONTRIBUTING.md",
        "SKILL.md",
        "acceptance.json",
        "zhiyi.toml",
        ".intake-decisions.json",
        ".cursorrules",
        ".clinerules",
        "copilot-instructions.md",
    }
)
HASH_HEX_LENGTH: int = 12
_HASH_RE: re.Pattern[str] = re.compile(r"[0-9a-f]{12}")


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


def _is_nonempty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_valid_hash(value: object) -> bool:
    return isinstance(value, str) and bool(_HASH_RE.fullmatch(value))


def _is_valid_decision_id(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


def _has_forbidden_path_chars(path: str) -> bool:
    return (
        path.startswith("/")
        or path.endswith("/")
        or "\\" in path
        or "//" in path
    )


def _is_valid_rel_posix_path(value: object) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    if _has_forbidden_path_chars(value):
        return False
    return ".." not in value.split("/")


def _validate_path_scopes(path_scopes: object) -> None:
    if not isinstance(path_scopes, dict):
        raise ValueError("path_scopes must be a dict")
    for path, scope in path_scopes.items():
        if not _is_nonempty_str(path):
            raise ValueError("path_scopes keys must be non-empty strings")
        if not isinstance(scope, str) or scope not in ALL_SCOPES:
            raise ValueError(f"invalid scope for path {path!r}: {scope!r}")


def _validate_file_hashes(file_hashes: object) -> None:
    if not isinstance(file_hashes, dict):
        raise ValueError("file_hashes must be a dict")
    for path, file_hash in file_hashes.items():
        if not _is_nonempty_str(path):
            raise ValueError("file_hashes keys must be non-empty strings")
        if not isinstance(file_hash, str):
            raise ValueError(f"file_hashes value for path {path!r} must be a str")


def _validate_ledger_inputs(
    ledger_rel_path: object,
    ledger_scope: object,
    ledger_json_text: object,
    file_hashes: object,
) -> None:
    if not _is_valid_rel_posix_path(ledger_rel_path):
        raise ValueError(f"invalid ledger_rel_path: {ledger_rel_path!r}")
    if not isinstance(ledger_scope, str) or ledger_scope not in ALLOWED_SCOPES:
        raise ValueError(f"invalid ledger_scope: {ledger_scope!r}")
    if not isinstance(ledger_json_text, str):
        raise ValueError("ledger_json_text must be a str")
    _validate_file_hashes(file_hashes)


def _build_constraint_file_signal(
    path: str,
    scope: str,
    basename: str,
    file_hash: str | None,
) -> RawSignal:
    if _is_valid_hash(file_hash):
        return RawSignal(
            category="constraints",
            subcategory="constraints.rules",
            scope=scope,
            status="verified",
            source_ref=path,
            summary=f"Constraint file {path} ({basename}) verified",
            join_keys=(path,),
            raw_fingerprint_input=f"constraint_file|{path}|{scope}|{file_hash}",
            data={"path": path, "basename": basename, "file_hash": file_hash},
        )
    return RawSignal(
        category="constraints",
        subcategory="constraints.unknowns",
        scope=scope,
        status="unknown",
        source_ref=path,
        summary=f"Constraint file {path} ({basename}) has missing or invalid file hash",
        join_keys=(path,),
        raw_fingerprint_input=f"constraint_file_unknown|{path}|{scope}|missing_or_invalid_file_hash",
        data={
            "path": path,
            "basename": basename,
            "reason": "missing_or_invalid_file_hash",
        },
    )


def inventory_constraint_files(
    path_scopes: dict[str, str],
    file_hashes: dict[str, str],
) -> tuple[RawSignal, ...]:
    _validate_path_scopes(path_scopes)
    _validate_file_hashes(file_hashes)
    signals: list[RawSignal] = []
    for path in sorted(path_scopes):
        scope = path_scopes[path]
        basename = path.rsplit("/", 1)[-1]
        if scope == "ignored" or basename not in CONSTRAINT_FILENAMES:
            continue
        signals.append(
            _build_constraint_file_signal(path, scope, basename, file_hashes.get(path))
        )
    return tuple(signals)


def _parse_ledger_decisions(
    ledger_json_text: str,
) -> tuple[list[object] | None, str | None]:
    try:
        root = json.loads(ledger_json_text)
    except json.JSONDecodeError:
        return None, "json_decode_error"
    if not isinstance(root, dict):
        return None, "root_not_object"
    if "decisions" not in root:
        return None, "missing_decisions_key"
    decisions = root["decisions"]
    if not isinstance(decisions, list):
        return None, "decisions_not_list"
    return decisions, None


def _build_invalid_ledger_signal(
    ledger_rel_path: str,
    ledger_scope: str,
    detail: str,
) -> RawSignal:
    return RawSignal(
        category="constraints",
        subcategory="constraints.unknowns",
        scope=ledger_scope,
        status="unknown",
        source_ref=ledger_rel_path,
        summary=f"Decision ledger {ledger_rel_path} is invalid: {detail}",
        join_keys=(ledger_rel_path,),
        raw_fingerprint_input=f"ledger_invalid|{ledger_rel_path}|{detail}",
        data={"reason": "invalid_ledger_json", "detail": detail},
    )


def _validate_targets_map(targets: object) -> bool:
    if not isinstance(targets, dict) or not targets:
        return False
    for target_path, expected_hash in targets.items():
        if not _is_valid_rel_posix_path(target_path):
            return False
        if not _is_valid_hash(expected_hash):
            return False
    return True


def _extract_entry_ref(entry: object, idx: int) -> str:
    if isinstance(entry, dict) and _is_valid_decision_id(entry.get("id")):
        return entry["id"]
    return f"index:{idx}"


def _validate_decision_entry(
    entry: object,
) -> tuple[tuple[str, str, dict[str, str], str] | None, str | None]:
    if not isinstance(entry, dict):
        return None, "entry_not_object"
    entry_id = entry.get("id")
    if not _is_valid_decision_id(entry_id):
        return None, "invalid_id"
    summary = entry.get("summary")
    if not _is_nonempty_str(summary):
        return None, "invalid_summary"
    targets = entry.get("targets")
    if not _validate_targets_map(targets):
        return None, "invalid_targets"
    rationale = entry.get("rationale", "")
    if not isinstance(rationale, str):
        return None, "invalid_rationale"
    return (entry_id, summary, targets, rationale), None


def _build_malformed_entry_signal(
    ledger_rel_path: str,
    ledger_scope: str,
    idx: int,
    entry_ref: str,
    detail: str,
) -> RawSignal:
    return RawSignal(
        category="constraints",
        subcategory="constraints.unknowns",
        scope=ledger_scope,
        status="unknown",
        source_ref=f"{ledger_rel_path}#{entry_ref}",
        summary=f"Malformed decision entry at index {idx} in {ledger_rel_path}: {detail}",
        join_keys=(ledger_rel_path,),
        raw_fingerprint_input=f"decision_malformed|{ledger_rel_path}|{idx}|{detail}",
        data={"reason": "malformed_decision_entry", "index": idx, "detail": detail},
    )


def _build_duplicate_id_signal(
    ledger_rel_path: str,
    ledger_scope: str,
    idx: int,
    entry_id: str,
) -> RawSignal:
    return RawSignal(
        category="constraints",
        subcategory="constraints.unknowns",
        scope=ledger_scope,
        status="unknown",
        source_ref=f"{ledger_rel_path}#{entry_id}",
        summary=f"Duplicate decision id {entry_id} at index {idx} in {ledger_rel_path}",
        join_keys=(ledger_rel_path, entry_id),
        raw_fingerprint_input=f"decision_duplicate|{ledger_rel_path}|{entry_id}|{idx}",
        data={
            "reason": "duplicate_decision_id",
            "decision_id": entry_id,
            "index": idx,
        },
    )


def _evaluate_targets(
    targets: dict[str, str],
    file_hashes: dict[str, str],
) -> tuple[list[str], list[dict[str, str]], list[str], list[dict[str, str]]]:
    matched_targets: list[str] = []
    drifted_targets: list[dict[str, str]] = []
    missing_targets: list[str] = []
    invalid_actual_hashes: list[dict[str, str]] = []
    for target_path in sorted(targets.keys()):
        if target_path not in file_hashes:
            missing_targets.append(target_path)
        else:
            actual = file_hashes[target_path]
            if not _is_valid_hash(actual):
                invalid_actual_hashes.append({"path": target_path, "actual": actual})
            elif actual != targets[target_path]:
                drifted_targets.append(
                    {
                        "path": target_path,
                        "expected": targets[target_path],
                        "actual": actual,
                    }
                )
            else:
                matched_targets.append(target_path)
    return matched_targets, drifted_targets, missing_targets, invalid_actual_hashes


def _determine_decision_status(
    drifted_targets: list[dict[str, str]],
    missing_targets: list[str],
    invalid_actual_hashes: list[dict[str, str]],
) -> str:
    if invalid_actual_hashes:
        return "unknown"
    if missing_targets or drifted_targets:
        return "stale"
    return "verified"


def _build_decision_signal(
    ledger_rel_path: str,
    ledger_scope: str,
    entry_id: str,
    summary_text: str,
    targets: dict[str, str],
    rationale: str,
    file_hashes: dict[str, str],
) -> RawSignal:
    (
        matched_targets,
        drifted_targets,
        missing_targets,
        invalid_actual_hashes,
    ) = _evaluate_targets(targets, file_hashes)
    status = _determine_decision_status(
        drifted_targets, missing_targets, invalid_actual_hashes
    )
    sorted_targets = sorted(targets.keys())
    target_pairs = ",".join(f"{t}={targets[t]}" for t in sorted_targets)
    return RawSignal(
        category="constraints",
        subcategory="constraints.decisions",
        scope=ledger_scope,
        status=status,
        source_ref=f"{ledger_rel_path}#{entry_id}",
        summary=f"Decision {entry_id} ({status}): {summary_text}",
        join_keys=(entry_id, *sorted_targets),
        raw_fingerprint_input=f"decision|{ledger_rel_path}|{entry_id}|{status}|{target_pairs}",
        data={
            "decision_id": entry_id,
            "decision_summary": summary_text,
            "rationale": rationale,
            "matched_targets": matched_targets,
            "drifted_targets": drifted_targets,
            "missing_targets": missing_targets,
            "invalid_actual_hashes": invalid_actual_hashes,
        },
    )


def _process_decision_entry(
    ledger_rel_path: str,
    ledger_scope: str,
    idx: int,
    entry: object,
    seen_ids: set[str],
    file_hashes: dict[str, str],
) -> RawSignal:
    validated, error_detail = _validate_decision_entry(entry)
    if error_detail is not None:
        entry_ref = _extract_entry_ref(entry, idx)
        return _build_malformed_entry_signal(
            ledger_rel_path, ledger_scope, idx, entry_ref, error_detail
        )
    entry_id, summary_text, targets, rationale = validated  # type: ignore[misc]
    if entry_id in seen_ids:
        return _build_duplicate_id_signal(ledger_rel_path, ledger_scope, idx, entry_id)
    seen_ids.add(entry_id)
    return _build_decision_signal(
        ledger_rel_path,
        ledger_scope,
        entry_id,
        summary_text,
        targets,
        rationale,
        file_hashes,
    )


def validate_decision_ledger(
    ledger_rel_path: str,
    ledger_scope: str,
    ledger_json_text: str,
    file_hashes: dict[str, str],
) -> tuple[RawSignal, ...]:
    _validate_ledger_inputs(
        ledger_rel_path, ledger_scope, ledger_json_text, file_hashes
    )
    decisions, error_detail = _parse_ledger_decisions(ledger_json_text)
    if error_detail is not None:
        return (
            _build_invalid_ledger_signal(ledger_rel_path, ledger_scope, error_detail),
        )
    seen_ids: set[str] = set()
    signals: list[RawSignal] = []
    for idx, entry in enumerate(decisions):  # type: ignore[arg-type]
        signals.append(
            _process_decision_entry(
                ledger_rel_path,
                ledger_scope,
                idx,
                entry,
                seen_ids,
                file_hashes,
            )
        )
    return tuple(signals)


ALLOWED_DECISION_ACTIONS: frozenset[str] = frozenset({"waive", "accept", "defer"})
HUMAN_DECIDED_BY: str = "human"
_DECISION_ID_RE: re.Pattern[str] = re.compile(r"[A-Za-z0-9._:-]+")
_WRITEBACK_ENTRY_KEYS: frozenset[str] = frozenset(
    {"id", "action", "summary", "targets", "rationale", "decided_by"}
)


def _is_valid_writeback_decision_id(value: object) -> bool:
    return isinstance(value, str) and bool(_DECISION_ID_RE.fullmatch(value))


def _is_valid_action(value: object) -> bool:
    return isinstance(value, str) and value in ALLOWED_DECISION_ACTIONS


def _is_human_actor(value: object) -> bool:
    return isinstance(value, str) and value == HUMAN_DECIDED_BY


def build_decision_entry(
    *,
    decision_id: str,
    action: str,
    summary: str,
    targets: dict[str, str],
    rationale: str = "",
    decided_by: str = HUMAN_DECIDED_BY,
) -> dict[str, object]:
    if not _is_valid_writeback_decision_id(decision_id):
        raise ValueError(f"invalid decision_id: {decision_id!r}")
    if not _is_valid_action(action):
        raise ValueError(f"invalid action: {action!r}")
    if not _is_nonempty_str(summary):
        raise ValueError("summary must be a non-empty str")
    if not _validate_targets_map(targets):
        raise ValueError("targets must map valid relative POSIX paths to 12-char hex hashes")
    if not isinstance(rationale, str):
        raise ValueError("rationale must be a str")
    if not _is_human_actor(decided_by):
        raise ValueError("decided_by must be 'human' (Upper Wall guard)")
    return {
        "id": decision_id,
        "action": action,
        "summary": summary.strip(),
        "targets": {path: targets[path] for path in sorted(targets)},
        "rationale": rationale,
        "decided_by": HUMAN_DECIDED_BY,
    }


def _normalize_writeback_entry(new_entry: object) -> dict[str, object]:
    if not isinstance(new_entry, dict):
        raise ValueError("new_entry must be a dict")
    extra_keys = set(new_entry.keys()) - _WRITEBACK_ENTRY_KEYS
    if extra_keys:
        raise ValueError(f"unexpected keys in new_entry: {sorted(extra_keys)}")
    return build_decision_entry(
        decision_id=new_entry.get("id"),  # type: ignore[arg-type]
        action=new_entry.get("action"),  # type: ignore[arg-type]
        summary=new_entry.get("summary"),  # type: ignore[arg-type]
        targets=new_entry.get("targets"),  # type: ignore[arg-type]
        rationale=new_entry.get("rationale", ""),  # type: ignore[arg-type]
        decided_by=new_entry.get("decided_by"),  # type: ignore[arg-type]
    )


def _index_existing_decisions(decisions: list[object]) -> dict[str, dict[str, object]]:
    indexed: dict[str, dict[str, object]] = {}
    for idx, entry in enumerate(decisions):
        validated, err = _validate_decision_entry(entry)
        if err is not None:
            raise ValueError(f"malformed existing decision at index {idx}: {err}")
        entry_id = validated[0]  # type: ignore[index]
        if entry_id in indexed:
            raise ValueError(f"duplicate existing decision id: {entry_id!r}")
        indexed[entry_id] = dict(entry)  # type: ignore[arg-type]
    return indexed


def _load_existing_decisions(
    ledger_json_text: str | None,
) -> dict[str, dict[str, object]]:
    if ledger_json_text is None:
        return {}
    if not isinstance(ledger_json_text, str):
        raise ValueError("ledger_json_text must be a str or None")
    if not ledger_json_text.strip():
        return {}
    decisions, err = _parse_ledger_decisions(ledger_json_text)
    if err is not None:
        raise ValueError(f"invalid existing ledger JSON: {err}")
    return _index_existing_decisions(decisions)  # type: ignore[arg-type]


def merge_decisions(
    ledger_json_text: str | None,
    new_entry: dict[str, object],
    *,
    overwrite: bool = False,
) -> str:
    if not isinstance(overwrite, bool):
        raise ValueError("overwrite must be a bool")
    normalized = _normalize_writeback_entry(new_entry)
    indexed = _load_existing_decisions(ledger_json_text)
    entry_id = str(normalized["id"])
    if entry_id in indexed and not overwrite:
        raise ValueError(f"duplicate decision id: {entry_id!r} (pass overwrite=True to replace)")
    indexed[entry_id] = normalized
    ordered = [indexed[key] for key in sorted(indexed)]
    return json.dumps({"decisions": ordered}, indent=2) + "\n"
