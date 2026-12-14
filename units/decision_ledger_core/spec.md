# Unit Spec: `decision_ledger_core` (v2.2)

- **Unit**: `decision_ledger_core` (Layer A — Immutable Core Floor)
- **Language**: Python 3.11+ (stdlib only, zero I/O)
- **Dependencies**: None
- **Complexity Ceiling**: `CC <= 8` (hard cap `<= 10`) per function

## Goal
Extend `zhiyimap/units/decision_ledger_core.py` with pure deterministic writeback helpers (`build_decision_entry`, `merge_decisions`) so human-signed decisions can be written cleanly into `.intake-decisions.json` in exact compatibility with `validate_decision_ledger`.

## Numbered Requirements
- **SPEC-DLC-01 (`build_decision_entry`)**: `build_decision_entry(*, decision_id: str, action: str, summary: str, targets: dict[str, str], rationale: str = "", decided_by: str = "human") -> dict[str, object]` validates `decision_id` (`[A-Za-z0-9._:-]+`), `action in {"waive", "accept", "defer"}`, non-empty `summary`, non-empty `targets` (valid repo-relative POSIX paths -> 12 lowercase hex hashes), `rationale` is `str`, and `decided_by == "human"` (Upper Wall guard), returning canonical dict `{"id", "action", "summary", "targets", "rationale", "decided_by"}`.
- **SPEC-DLC-02 (`merge_decisions`)**: `merge_decisions(ledger_json_text: str | None, new_entry: dict[str, object], *, overwrite: bool = False) -> str` starts from `{"decisions": []}` when `ledger_json_text` is `None`/blank, validates existing ledger JSON and unique IDs fail-closed with `ValueError`, rejects duplicate `new_entry["id"]` unless `overwrite=True`, and returns canonical JSON (`indent=2`, trailing newline) with `"decisions"` sorted ascending by `"id"`.
- **SPEC-DLC-03 (Round-Trip Compatibility)**: Any ledger JSON produced by `merge_decisions` validates cleanly as `status="verified"` under existing `validate_decision_ledger` when `file_hashes` match `targets`, with zero regressions to v2.1 tests.

## Boundaries & Non-Goals
- Pure Python stdlib only, zero file I/O, zero imports from other units (`deps: none`).
