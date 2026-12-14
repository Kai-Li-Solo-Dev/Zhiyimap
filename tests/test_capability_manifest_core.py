import pytest

from zhiyimap.units.capability_manifest_core import (
    SCHEMA_VERSION,
    build_capability_manifest,
    validate_capability_manifest,
)


def test_build_full_repo_manifest_clean() -> None:
    manifest = build_capability_manifest(
        git_available=True,
        git_shallow=False,
        git_commits_requested=30,
        git_commits_observed=30,
        enabled_extractors=["py_ast", "git", "py_ast"],
    )
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["extractors"] == ["git", "py_ast"]
    assert manifest["unchecked_layers"] == []
    validate_capability_manifest(manifest)


def test_build_shallow_and_partial_history_disclosed() -> None:
    manifest = build_capability_manifest(
        git_available=True,
        git_shallow=True,
        git_commits_requested=30,
        git_commits_observed=5,
        enabled_extractors=("md", "py_ast"),
        skipped_checks=(("env_vars", "disabled_by_flag"),),
    )
    assert manifest["unchecked_layers"] == [
        {"layer": "env_vars", "reason": "disabled_by_flag"},
        {"layer": "git_history", "reason": "partial_git_history"},
        {"layer": "git_history", "reason": "shallow_clone"},
    ]
    validate_capability_manifest(manifest)


def test_build_git_unavailable_emits_only_unavailable() -> None:
    manifest = build_capability_manifest(
        git_available=False,
        git_shallow=False,
        git_commits_requested=30,
        git_commits_observed=0,
        enabled_extractors=("py_ast",),
    )
    assert manifest["unchecked_layers"] == [
        {"layer": "git_history", "reason": "git_unavailable"}
    ]
    validate_capability_manifest(manifest)


def test_contradictory_git_state_rejected() -> None:
    with pytest.raises(ValueError):
        build_capability_manifest(
            git_available=False,
            git_shallow=True,
            git_commits_requested=30,
            git_commits_observed=0,
            enabled_extractors=("py_ast",),
        )
    with pytest.raises(ValueError):
        build_capability_manifest(
            git_available=False,
            git_shallow=False,
            git_commits_requested=30,
            git_commits_observed=1,
            enabled_extractors=("py_ast",),
        )
    with pytest.raises(ValueError):
        build_capability_manifest(
            git_available=True,
            git_shallow=False,
            git_commits_requested=True,  # type: ignore[arg-type]
            git_commits_observed=0,
            enabled_extractors=("py_ast",),
        )


def test_validate_manifest_rejects_corrupt_payload() -> None:
    manifest = build_capability_manifest(
        git_available=True,
        git_shallow=False,
        git_commits_requested=10,
        git_commits_observed=10,
        enabled_extractors=("py_ast",),
    )
    manifest["extra"] = 1
    with pytest.raises(ValueError):
        validate_capability_manifest(manifest)
