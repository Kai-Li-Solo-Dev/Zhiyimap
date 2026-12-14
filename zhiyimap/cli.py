#!/usr/bin/env python3
"""Thin I/O shell & CLI for Zhiyimap (assembles pure core Units 1-10)."""

from __future__ import annotations

from zhiyimap.units import capability_manifest_core as cmc

import argparse
import hashlib
import json
import pathlib
import subprocess
import sys

from zhiyimap.units import build_ci_core as bcc
from zhiyimap.units import catalog_query_core as cqc
from zhiyimap.units import decision_ledger_core as dlc
from zhiyimap.units import env_contract_core as ecc
from zhiyimap.units import git_signal_core as gsc
from zhiyimap.units import md_signal_core as msc
from zhiyimap.units import py_ast_signal_core as pasc
from zhiyimap.units import reconcile_core as rc
from zhiyimap.units import report_verify_core as rvc
from zhiyimap.units import scope_policy_core as spc

SHELL_SUFFIXES = frozenset({".sh", ".bash", ".zsh"})
TEXT_SUFFIXES = frozenset({".md", ".py", ".toml", ".yml", ".yaml", ".json", ".env", ".example"}) | SHELL_SUFFIXES

# Explicit code/script suffix table (+ `#!` shebang detection for extensionless scripts).
# Replaces reverse-blacklist so data/cache/diagram files (.jsonl, .mmd, .traj, .mdc, .example)
# never trigger false-positive hotspots.unparseable while real scripts/code stay fail-closed.
CODE_SCRIPT_SUFFIXES = frozenset({
    ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".rs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".go", ".java", ".kt", ".kts", ".scala", ".swift",
    ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".cs",
    ".rb", ".php", ".pl", ".pm", ".lua", ".r", ".sql",
})


def _load_policy(repo: pathlib.Path) -> spc.ScopePolicy:
    cfg = repo / ".intake-scope.json"
    if not cfg.is_file():
        return spc.ScopePolicy()
    raw = json.loads(cfg.read_text(encoding="utf-8"))
    overrides = tuple((str(p), str(s)) for p, s in raw.get("custom_overrides", []))
    ignores = tuple(str(p) for p in raw.get("custom_ignores", []))
    policy = spc.ScopePolicy(custom_overrides=overrides, custom_ignores=ignores)
    spc.validate_policy(policy)
    return policy


def _run_git(repo: pathlib.Path, args: list[str]) -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        return res.stdout if res.returncode == 0 else ""
    except OSError:
        return ""


def _scan_repo(repo: pathlib.Path, *, git_commits: int = 30) -> dict[str, object]:
    policy = _load_policy(repo)
    path_scopes: dict[str, str] = {}
    file_hashes: dict[str, str] = {}
    file_texts: dict[str, str] = {}
    shebang_paths: set[str] = set()

    for p in sorted(repo.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(repo).as_posix()
        scope = spc.classify_path(rel, policy)
        path_scopes[rel] = scope
        if scope == "ignored":
            continue
        raw_bytes = p.read_bytes()
        file_hashes[rel] = hashlib.sha256(raw_bytes).hexdigest()[:12]
        if p.suffix == "" and raw_bytes.startswith(b"#!"):
            shebang_paths.add(rel)
        if p.suffix.lower() in TEXT_SUFFIXES or p.name.startswith(("Dockerfile", ".env")):
            file_texts[rel] = raw_bytes.decode("utf-8", errors="replace")

    repo_path_index = frozenset(k for k, v in path_scopes.items() if v != "ignored")
    raw_signals: list[object] = []
    handled_paths: set[str] = set()

    # Unit 5: Build & CI (runs first to supply cli_module_map to Unit 3)
    dep_sigs: list[object] = []
    wf_sigs: list[object] = []
    cli_module_map: dict[str, str] = {}
    for rel, scope in path_scopes.items():
        if scope == "ignored" or rel not in file_texts:
            continue
        name = rel.rsplit("/", 1)[-1]
        if name == "pyproject.toml":
            handled_paths.add(rel)
            sigs = bcc.parse_pyproject_toml(rel, scope, file_texts[rel])
            dep_sigs.extend(sigs)
            for s in sigs:
                if scope == "core" and isinstance(s.data.get("cli_module_map"), dict):
                    cli_module_map.update(s.data["cli_module_map"])
        elif name == "Cargo.toml":
            handled_paths.add(rel)
            dep_sigs.extend(bcc.parse_cargo_toml(rel, scope, file_texts[rel]))
        elif rel.startswith(".github/workflows/") and rel.endswith((".yml", ".yaml")):
            handled_paths.add(rel)
            wf_sigs.extend(bcc.parse_github_workflow(rel, scope, file_texts[rel]))
    raw_signals.extend(dep_sigs)
    raw_signals.extend(wf_sigs)
    raw_signals.extend(bcc.detect_manifest_ci_drift(tuple(dep_sigs), tuple(wf_sigs)))

    # Unit 2: Markdown (arch_specs vs docs)
    for rel, scope in path_scopes.items():
        if scope == "ignored" or not rel.endswith(".md") or rel not in file_texts:
            continue
        if rel.rsplit("/", 1)[-1] in msc.EXCLUDED_CONSTRAINT_FILES:
            handled_paths.add(rel)
            continue
        handled_paths.add(rel)
        raw_signals.extend(msc.extract_markdown_signals(rel, scope, file_texts[rel], repo_path_index))

    # Unit 7: Constraints & decision ledger (mark constraint files handled before fail-closed sweep)
    constraint_sigs = dlc.inventory_constraint_files(path_scopes, file_hashes)
    raw_signals.extend(constraint_sigs)
    for cs in constraint_sigs:
        handled_paths.add(cs.source_ref)
    ledger_rel = ".intake-decisions.json"
    if ledger_rel in file_texts and path_scopes.get(ledger_rel, "ignored") != "ignored":
        handled_paths.add(ledger_rel)
        raw_signals.extend(
            dlc.validate_decision_ledger(ledger_rel, path_scopes[ledger_rel], file_texts[ledger_rel], file_hashes)
        )

    # Unit 4: Env contract (Python + .env* + Dockerfile* + Shell scripts)
    env_obs: list[object] = []
    for rel, scope in path_scopes.items():
        if scope == "ignored" or rel not in file_texts:
            continue
        name = rel.rsplit("/", 1)[-1]
        suffix = pathlib.PurePosixPath(rel).suffix.lower()
        if name.startswith(".env"):
            handled_paths.add(rel)
            env_obs.extend(ecc.extract_env_from_dotenv(rel, scope, file_texts[rel]))
        elif name.startswith("Dockerfile"):
            handled_paths.add(rel)
            env_obs.extend(ecc.extract_env_from_dockerfile(rel, scope, file_texts[rel]))
        elif suffix in SHELL_SUFFIXES:
            # Note: do NOT add shell scripts to handled_paths so they ALSO emit
            # fail-closed hotspots.unparseable (AST control-flow unknown) in Unit 3.
            env_obs.extend(ecc.extract_env_from_shell(rel, scope, file_texts[rel]))

    # Unit 3: Python AST + fail-closed default for any unparsed non-asset code/script + test verification
    core_py_paths: list[str] = []
    test_py_paths: list[str] = []
    all_test_refs: set[str] = set()
    cli_entrypoints = tuple(sorted(cli_module_map.keys()))
    for rel, scope in path_scopes.items():
        if scope == "ignored":
            continue
        suffix = pathlib.PurePosixPath(rel).suffix.lower()
        if suffix == ".py" and rel in file_texts:
            handled_paths.add(rel)
            txt = file_texts[rel]
            env_obs.extend(ecc.extract_env_from_python(rel, scope, txt))
            if scope == "tests":
                test_py_paths.append(rel)
                all_test_refs.update(pasc.extract_test_references(rel, txt, cli_entrypoints=cli_entrypoints))
            else:
                raw_signals.extend(pasc.extract_source_signals(rel, scope, txt, include_import_details=True))
                if scope == "core":
                    core_py_paths.append(rel)
        elif (
            scope != "tests"
            and rel not in handled_paths
            and (suffix in CODE_SCRIPT_SUFFIXES or (suffix == "" and rel in shebang_paths))
        ):
            # Explicit language/script table + `#!` shebang for extensionless scripts:
            # unparsed executable/code files surface as hotspots.unparseable (status="unknown")
            # while data/diagram/cache files produce zero noise.
            raw_signals.extend(pasc.extract_source_signals(rel, scope, ""))

    raw_signals.extend(ecc.build_env_signals(tuple(env_obs)))
    known_core_modules: set[str] = set()
    for rel in core_py_paths:
        dotted = (rel[:-3] if rel.endswith(".py") else rel).replace("/", ".")
        if dotted.endswith(".__init__"):
            dotted = dotted[: -len(".__init__")]
        elif dotted == "__init__":
            dotted = ""
        if not dotted:
            continue
        known_core_modules.add(dotted)
        if dotted.startswith("src.") and len(dotted) > 4:
            known_core_modules.add(dotted[4:])

    core_imported_modules: set[str] = set()
    for sig in raw_signals:
        if getattr(sig, "subcategory", "") == "interfaces.imports" and getattr(sig, "scope", "") == "core":
            data = getattr(sig, "data", {})
            if not isinstance(data, dict):
                continue
            mods = data.get("imports", ())
            for m in mods:
                if isinstance(m, str) and m.strip():
                    core_imported_modules.add(m.strip())
            from_imports = data.get("from_imports")
            if isinstance(from_imports, dict):
                for base, names in from_imports.items():
                    if not isinstance(base, str) or not base.strip() or not isinstance(names, (list, tuple)):
                        continue
                    base_s = base.strip()
                    for name in names:
                        if isinstance(name, str) and name != "*":
                            name_s = name.strip()
                            if name_s and name_s != "*":
                                cand = f"{base_s}.{name_s}"
                                if cand in known_core_modules:
                                    core_imported_modules.add(cand)

    raw_signals.extend(
        pasc.find_unreferenced_core_modules(
            tuple(core_py_paths),
            tuple(test_py_paths),
            frozenset(all_test_refs),
            cli_module_map=cli_module_map,
            core_imported_modules=frozenset(core_imported_modules),
        )
    )

    # Unit 6: Git status + log
    status_txt = _run_git(repo, ["status", "--porcelain"])
    log_txt = _run_git(
        repo,
        ["log", "-n", str(git_commits), f"--pretty=format:{gsc.DEFAULT_COMMIT_DELIMITER}%n%H", "--name-only"],
    )
    raw_signals.extend(gsc.parse_git_status_porcelain(status_txt, path_scopes))
    raw_signals.extend(gsc.parse_git_log_name_only(log_txt, path_scopes))

    # Unit 8 + Unit 11: Reconcile into canonical catalog and attach capability manifest
    catalog = rc.reconcile_catalog(raw_signals, repo_name=repo.name)
    is_git_repo = _run_git(repo, ["rev-parse", "--is-inside-work-tree"]).strip() == "true"
    is_shallow = (
        _run_git(repo, ["rev-parse", "--is-shallow-repository"]).strip() == "true"
        if is_git_repo
        else False
    )
    commits_observed = log_txt.count(gsc.DEFAULT_COMMIT_DELIMITER) if is_git_repo else 0
    git_total_commits: int | None = None
    if is_git_repo:
        total_raw = _run_git(repo, ["rev-list", "--count", "HEAD"]).strip()
        if total_raw.isdigit():
            git_total_commits = int(total_raw)
    catalog["capabilities"] = cmc.build_capability_manifest(
        git_available=is_git_repo,
        git_shallow=is_shallow,
        git_commits_requested=max(0, git_commits),
        git_commits_observed=commits_observed,
        git_total_commits=git_total_commits,
        enabled_extractors=("build_ci", "decision_ledger", "env_contract", "git", "md", "py_ast"),
    )
    return catalog


def _cmd_scan(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    catalog = _scan_repo(repo, git_commits=args.git_commits)
    out_path = pathlib.Path(args.out) if args.out else repo / ".intake" / "catalog.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Scanned {repo.name} -> {out_path}")
    print(json.dumps(catalog["summary"], indent=2, ensure_ascii=False))
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    catalog = json.loads(pathlib.Path(args.catalog).read_text(encoding="utf-8"))
    rows = cqc.list_subcategories(catalog, scope=args.scope, non_empty_only=args.non_empty)
    if args.format == "json":
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    else:
        for r in rows:
            bs = r["by_status"]
            flags = " ".join(f"{k}={bs[k]}" for k in ("conflict", "gap", "stale", "unknown") if bs[k] > 0)
            tail = f" ({flags})" if flags else ""
            print(f"- {r['subcategory']}: {r['count']}{tail}")
    return 0


def _cmd_get(args: argparse.Namespace) -> int:
    catalog = json.loads(pathlib.Path(args.catalog).read_text(encoding="utf-8"))
    try:
        result = cqc.query_facts(
            catalog,
            args.keys,
            scope=args.scope,
            path_prefix=args.path,
            limit=args.limit,
            sort_by=args.sort,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(cqc.render_query_result(result, fmt=args.format))
    return 0


def _cmd_importers(args: argparse.Namespace) -> int:
    catalog = json.loads(pathlib.Path(args.catalog).read_text(encoding="utf-8"))
    result = cqc.find_importers(
        catalog,
        args.target,
        scope=args.scope,
        limit=args.limit,
    )
    print(cqc.render_query_result(result, fmt=args.format))
    return 0


def _cmd_verify_report(args: argparse.Namespace) -> int:
    raw_report_path = args.report_opt or args.report_pos
    if not raw_report_path:
        print("error: verify-report requires a report path (positional or --report)", file=sys.stderr)
        return 2
    catalog = json.loads(pathlib.Path(args.catalog).read_text(encoding="utf-8"))
    report_path = pathlib.Path(raw_report_path)
    raw_text = report_path.read_text(encoding="utf-8")
    report: str | dict[str, object] = json.loads(raw_text) if report_path.suffix == ".json" else raw_text
    try:
        verdict = rvc.verify_report(
            catalog,
            report,
            require_all_core_conflicts=bool(args.require_all_conflicts),
            min_citations=args.min_citations,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(verdict.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(verdict.summary)
    return 0 if verdict.passed else 1



def _cmd_decide(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    try:
        rel_ref = spc.normalize_repo_path(args.source_ref)
    except ValueError as exc:
        print(f"error: invalid --source-ref: {exc}", file=sys.stderr)
        return 2
    target_file = repo / rel_ref
    resolved_target = target_file.resolve()
    if not resolved_target.is_relative_to(repo):
        print(f"error: target file resolves outside repository: {rel_ref}", file=sys.stderr)
        return 2
    if not resolved_target.is_file():
        print(f"error: target file not found: {rel_ref}", file=sys.stderr)
        return 2
    file_hash = hashlib.sha256(resolved_target.read_bytes()).hexdigest()[:12]
    ledger_path = repo / ".intake-decisions.json"
    existing_text = ledger_path.read_text(encoding="utf-8") if ledger_path.is_file() else None
    try:
        entry = dlc.build_decision_entry(
            decision_id=args.decision_id,
            action=args.action,
            summary=args.summary,
            targets={rel_ref: file_hash},
            rationale=args.rationale,
            decided_by="human",
        )
        merged = dlc.merge_decisions(existing_text, entry, overwrite=bool(args.overwrite))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    ledger_path.write_text(merged, encoding="utf-8")
    print(f"Recorded human decision {args.decision_id} ({args.action}) for {rel_ref}@{file_hash} -> {ledger_path}")
    return 0

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="zhiyimap", description="Zhiyimap Deterministic Repository Map CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan repository and write canonical catalog.json")
    p_scan.add_argument("repo", help="Path to target git repository")
    p_scan.add_argument("--out", default=None, help="Output catalog path (default: <repo>/.intake/catalog.json)")
    p_scan.add_argument("--git-commits", type=int, default=30, help="Number of recent git commits to analyze")
    p_scan.set_defaults(func=_cmd_scan)

    p_list = sub.add_parser("list", help="List catalog subcategories and status counts")
    p_list.add_argument("--catalog", required=True, help="Path to catalog.json")
    p_list.add_argument("--scope", choices=sorted(cqc.ALLOWED_SCOPES), default=None)
    p_list.add_argument("--non-empty", action="store_true")
    p_list.add_argument("--format", choices=["compact", "json"], default="compact")
    p_list.set_defaults(func=_cmd_list)

    p_get = sub.add_parser("get", help="Selectively pull 1..N subcategories from catalog.json")
    p_get.add_argument("keys", nargs="+", help="Subcategory names (e.g. reconcile.core_conflicts reconcile.core_gaps)")
    p_get.add_argument("--catalog", required=True, help="Path to catalog.json")
    p_get.add_argument("--scope", choices=sorted(cqc.ALLOWED_SCOPES), default=None)
    p_get.add_argument("--path", default=None, help="Filter by path prefix")
    p_get.add_argument("--limit", type=int, default=cqc.DEFAULT_LIMIT)
    p_get.add_argument("--sort", choices=["severity", "id"], default="severity")
    p_get.add_argument("--format", choices=["compact", "json"], default="compact")
    p_get.set_defaults(func=_cmd_get)

    p_imp = sub.add_parser("importers", help="Reverse-lookup modules that import a target file or dotted module")
    p_imp.add_argument("target", help="Target file path (e.g. aider/exceptions.py) or dotted module (e.g. aider.exceptions)")
    p_imp.add_argument("--catalog", required=True, help="Path to catalog.json")
    p_imp.add_argument("--scope", choices=sorted(cqc.ALLOWED_SCOPES), default=None)
    p_imp.add_argument("--limit", type=int, default=cqc.DEFAULT_LIMIT)
    p_imp.add_argument("--format", choices=["compact", "json"], default="compact")
    p_imp.set_defaults(func=_cmd_importers)

    p_ver = sub.add_parser("verify-report", help="Verify AI report citations against catalog.json (fail-closed)")
    p_ver.add_argument("report_pos", nargs="?", default=None, help="Path to AI-generated report (.md or .json)")
    p_ver.add_argument("--report", dest="report_opt", default=None, help="Path to AI-generated report (.md or .json)")
    p_ver.add_argument("--catalog", required=True, help="Path to catalog.json")
    p_ver.add_argument("--require-all-conflicts", action="store_true", help="Strict mode: fail if any core conflict is omitted")
    p_ver.add_argument("--min-citations", type=int, default=1, help="Minimum valid citations required (default: 1; pass 0 to allow uncited reports)")
    p_ver.add_argument("--format", choices=["compact", "json"], default="compact")
    p_ver.set_defaults(func=_cmd_verify_report)

    p_dec = sub.add_parser("decide", help="Record a human-signed decision in .intake-decisions.json")
    p_dec.add_argument("decision_id", help="Unique decision identifier (e.g. DEC-001)")
    p_dec.add_argument("action", choices=["waive", "accept", "defer"], help="Human decision action")
    p_dec.add_argument("--source-ref", required=True, help="Repo-relative path to target file")
    p_dec.add_argument("--summary", required=True, help="Concise human decision summary")
    p_dec.add_argument("--rationale", default="", help="Optional decision rationale")
    p_dec.add_argument("--repo", default=".", help="Path to target repository (default: .)")
    p_dec.add_argument("--overwrite", action="store_true", help="Replace existing decision with the same ID")
    p_dec.set_defaults(func=_cmd_decide)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
