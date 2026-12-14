from __future__ import annotations

import pytest

from zhiyimap.units import capability_manifest_core as cmc


def test_small_non_shallow_repo_has_no_false_partial_history() -> None:
    manifest = cmc.build_capability_manifest(
        git_available=True,
        git_shallow=False,
        git_commits_requested=30,
        git_commits_observed=1,
        git_total_commits=1,
        enabled_extractors=("py_ast", "git", "py_ast"),
    )
    assert manifest["schema_version"] == "1.0"
    assert manifest["extractors"] == ["git", "py_ast"]
    assert manifest["git"] == {
        "available": True,
        "shallow": False,
        "commits_requested": 30,
        "commits_observed": 1,
        "total_commits": 1,
    }
    assert manifest["unchecked_layers"] == []
    cmc.validate_capability_manifest(manifest)


def test_truncated_git_history_emits_partial_git_history() -> None:
    manifest = cmc.build_capability_manifest(
        git_available=True,
        git_shallow=False,
        git_commits_requested=30,
        git_commits_observed=30,
        git_total_commits=100,
        enabled_extractors=("git",),
    )
    assert manifest["unchecked_layers"] == [
        {"layer": "git_history", "reason": "partial_git_history"}
    ]
    cmc.validate_capability_manifest(manifest)


def test_unknown_total_commits_fails_closed_as_partial_history() -> None:
    manifest = cmc.build_capability_manifest(
        git_available=True,
        git_shallow=False,
        git_commits_requested=30,
        git_commits_observed=10,
        git_total_commits=None,
        enabled_extractors=("git",),
    )
    assert manifest["unchecked_layers"] == [
        {"layer": "git_history", "reason": "partial_git_history"}
    ]
    cmc.validate_capability_manifest(manifest)


def test_shallow_clone_with_full_local_depth_emits_only_shallow_clone() -> None:
    manifest = cmc.build_capability_manifest(
        git_available=True,
        git_shallow=True,
        git_commits_requested=30,
        git_commits_observed=1,
        git_total_commits=1,
        enabled_extractors=("git",),
    )
    assert manifest["unchecked_layers"] == [
        {"layer": "git_history", "reason": "shallow_clone"}
    ]
    cmc.validate_capability_manifest(manifest)


def test_git_unavailable_emits_git_unavailable_and_skipped_checks() -> None:
    manifest = cmc.build_capability_manifest(
        git_available=False,
        git_shallow=False,
        git_commits_requested=30,
        git_commits_observed=0,
        git_total_commits=None,
        enabled_extractors=("md",),
        skipped_checks=(("env_contract", "no_env_files"),),
    )
    assert manifest["unchecked_layers"] == [
        {"layer": "env_contract", "reason": "no_env_files"},
        {"layer": "git_history", "reason": "git_unavailable"},
    ]
    cmc.validate_capability_manifest(manifest)


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(git_available=False, git_shallow=True, git_commits_requested=30, git_commits_observed=0, git_total_commits=None, enabled_extractors=("md",)),
        dict(git_available=False, git_shallow=False, git_commits_requested=30, git_commits_observed=1, git_total_commits=None, enabled_extractors=("md",)),
        dict(git_available=False, git_shallow=False, git_commits_requested=30, git_commits_observed=0, git_total_commits=1, enabled_extractors=("md",)),
        dict(git_available=True, git_shallow=False, git_commits_requested=30, git_commits_observed=5, git_total_commits=3, enabled_extractors=("md",)),
        dict(git_available=True, git_shallow=False, git_commits_requested=30, git_commits_observed=1, git_total_commits=-1, enabled_extractors=("md",)),
        dict(git_available=True, git_shallow=False, git_commits_requested=30, git_commits_observed=1, git_total_commits=True, enabled_extractors=("md",)),
        dict(git_available=True, git_shallow=False, git_commits_requested=-1, git_commits_observed=0, git_total_commits=0, enabled_extractors=("md",)),
        dict(git_available=True, git_shallow=False, git_commits_requested=30, git_commits_observed=0, git_total_commits=0, enabled_extractors=("",)),
    ],
)
def test_contradictions_and_invalid_inputs_fail_closed(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        cmc.build_capability_manifest(**kwargs)  # type: ignore[arg-type]


def test_validate_capability_manifest_rejects_missing_or_contradictory_total_commits() -> None:
    bad_missing = {
        "schema_version": "1.0",
        "extractors": ["git"],
        "git": {"available": True, "shallow": False, "commits_requested": 30, "commits_observed": 1},
        "unchecked_layers": [],
    }
    with pytest.raises(ValueError):
        cmc.validate_capability_manifest(bad_missing)

    bad_contradiction = {
        "schema_version": "1.0",
        "extractors": ["git"],
        "git": {"available": True, "shallow": False, "commits_requested": 30, "commits_observed": 5, "total_commits": 2},
        "unchecked_layers": [],
    }
    with pytest.raises(ValueError):
        cmc.validate_capability_manifest(bad_contradiction)
