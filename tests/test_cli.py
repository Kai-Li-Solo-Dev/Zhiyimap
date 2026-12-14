import json
import pathlib
import shutil
import subprocess
import sys

from zhiyimap import cli


def _run_cli(args: list[str], cwd: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "zhiyimap", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_isolated_smoke_v22(tmp_path: pathlib.Path) -> None:
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    temp_repo = tmp_path / "repo"
    shutil.copytree(repo_root / "zhiyimap", temp_repo / "zhiyimap")
    (temp_repo / "pyproject.toml").write_text(
        (repo_root / "pyproject.toml").read_text(encoding="utf-8"), encoding="utf-8"
    )

    cat_path = tmp_path / "catalog.json"
    scan_res = _run_cli(["scan", str(temp_repo), "--out", str(cat_path)], cwd=repo_root)
    assert scan_res.returncode == 0, scan_res.stderr
    catalog = json.loads(cat_path.read_text(encoding="utf-8"))
    assert "capabilities" in catalog
    assert catalog["capabilities"]["unchecked_layers"] == [
        {"layer": "git_history", "reason": "git_unavailable"}
    ]

    # Unknown subcategory exits 2 cleanly without Python traceback
    bad_get = _run_cli(["get", "hotspots.complexty", "--catalog", str(cat_path)], cwd=repo_root)
    assert bad_get.returncode == 2
    assert "Traceback" not in bad_get.stderr
    assert "hotspots.complexity" in bad_get.stderr

    # 0-citation report fails by default, passes with --min-citations 0
    uncited = tmp_path / "uncited.md"
    uncited.write_text("# Brief\nNo citations.\n", encoding="utf-8")
    ver_default = _run_cli(
        ["verify-report", "--catalog", str(cat_path), "--report", str(uncited)], cwd=repo_root
    )
    assert ver_default.returncode == 1
    ver_zero = _run_cli(
        ["verify-report", "--catalog", str(cat_path), "--report", str(uncited), "--min-citations", "0"],
        cwd=repo_root,
    )
    assert ver_zero.returncode == 0

    # Malformed citation fails even with --min-citations 0
    malformed = tmp_path / "malformed.md"
    malformed.write_text("[hotspots.complexity:hotspots.complexity:14b7e32688aa]\n", encoding="utf-8")
    ver_mal = _run_cli(
        ["verify-report", "--catalog", str(cat_path), "--report", str(malformed), "--min-citations", "0"],
        cwd=repo_root,
    )
    assert ver_mal.returncode == 1

    # Human decide writes .intake-decisions.json in temp_repo and rejects duplicate ID
    dec1 = _run_cli(
        [
            "decide",
            "DEC-SMOKE-1",
            "waive",
            "--source-ref",
            "zhiyimap/cli.py",
            "--summary",
            "Accept CLI scan orchestrator complexity",
            "--repo",
            str(temp_repo),
        ],
        cwd=repo_root,
    )
    assert dec1.returncode == 0, dec1.stderr
    dec_dup = _run_cli(
        [
            "decide",
            "DEC-SMOKE-1",
            "waive",
            "--source-ref",
            "zhiyimap/cli.py",
            "--summary",
            "Duplicate should fail",
            "--repo",
            str(temp_repo),
        ],
        cwd=repo_root,
    )
    assert dec_dup.returncode == 2


def test_cli_small_repo_no_partial_history_and_symlink_blocked(tmp_path: pathlib.Path) -> None:
    import subprocess

    repo = tmp_path / "one_commit_repo"
    repo.mkdir()
    (repo / "app.py").write_text("def hello() -> int:\n    return 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo, check=True)
    subprocess.run(["git", "add", "app.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

    out_cat = tmp_path / "small_catalog.json"
    assert cli.main(["scan", str(repo), "--out", str(out_cat)]) == 0
    cat = json.loads(out_cat.read_text(encoding="utf-8"))
    assert cat["capabilities"]["git"]["commits_observed"] == 1
    assert cat["capabilities"]["git"]["total_commits"] == 1
    assert cat["capabilities"]["unchecked_layers"] == []

    # Symlink escaping repo must fail closed with exit code 2
    outside = tmp_path / "secret.txt"
    outside.write_text("outside secret", encoding="utf-8")
    escape_link = repo / "escape.txt"
    escape_link.symlink_to(outside)
    rc = cli.main([
        "decide",
        "d_escape",
        "waive",
        "--source-ref",
        "escape.txt",
        "--summary",
        "attempt symlink escape",
        "--repo",
        str(repo),
    ])
    assert rc == 2
    assert not (repo / ".intake-decisions.json").exists()
