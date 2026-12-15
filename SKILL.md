---
name: zhiyimap
description: Deterministic repository fact collector (v3.0). Read wide-zone Packs first, drill up into specific Types on demand, and verify [type:fact_id] citations.
---

# Zhiyimap v3 Skill

Use Zhiyimap before opening source files. Never guess or invent facts—cite exact `[type:fact_id]` tokens from `catalog.json`.

## 4-Step Loop

1. **Collect (Full Scan Preset)**:
   - Default unified full scan: `zhiyimap scan <repo> -o catalog.json`
     Runs all 11 Types, auto-ingests `compile_commands.json` or `build/compile_commands.json` if present, and merges any extra `--intake <file>` payloads (e.g. `ctags --output-format=json`, multi-type JSON bundles) into one unified `catalog.json`.
   - Optional partial scan (when human restricts scope): `zhiyimap scan <repo> --only <type> [<type>...] -o catalog.json`
   - Optional standalone intake (without walking repo): `zhiyimap ingest <input.json|-> -o catalog.json`
2. **Orient (Wide Zone First)**: `zhiyimap packs catalog.json`
   Read all 11 compact Packs (`<= 4 KB` each) and check every Type's `status` and `unchecked` list before drilling down.
3. **Drill Up (Specific Types Only)**:
   - `zhiyimap get catalog.json <type> [<type>...] [--path-prefix <dir>] [--query <text>] [--limit 50]`
   - `zhiyimap search catalog.json <type> [--query <text>]`
   - `zhiyimap importers catalog.json <module_name>`
   Registered-but-empty Types cleanly return `facts: []`.
4. **Verify Citations**: `zhiyimap verify-report catalog.json report.md --min-citations 1`
   Exit `0` means every `[type:fact_id]` exists in `catalog.json`. Fix any `missing` or `malformed` entry before delivering.

## What Each of the 11 Packs Gives

- `files`: POSIX file inventory, extensions, sizes, symlinks, ignored dir count.
- `symbols`: Python classes, functions, methods, line spans (or merged multi-language symbols via `--intake ctags.json`).
- `imports`: Direct/relative/lazy Python module dependency edges (or merged dependency edges).
- `complexity`: Per-function McCabe `CC`, max nesting depth, line counts.
- `tests`: Test files and `test_*` symbols derived read-only from `files` + `symbols`.
- `git_history`: Commit depth, top changed files, co-changing file pairs.
- `git_status`: Staged, modified, untracked, conflicted working tree paths.
- `env_vars`: `.env*` keys and static Python `os.getenv`/`os.environ` references.
- `build_config`: `pyproject.toml`, `package.json`, `Cargo.toml`, `__main__.py`, and auto-merged `compile_commands.json`.
- `ci_workflows`: `.github/workflows/*.yml` triggers, jobs, and `run:` commands.
- `specs`: `structure_map.md`, `units/*/spec.md`, `acceptance.json`, and `SPEC`/`REQ`/`ACC`/`ADR` IDs.

## Rules

- Surface `unchecked` blind spots honestly to the human.
- If the human's first prompt is broad, show the concrete Packs/signals first so they can narrow the second pass.
