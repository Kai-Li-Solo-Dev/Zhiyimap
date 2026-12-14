---
name: zhiyimap-task-localization
description: Use Zhiyimap catalog.json to localize bugs, review PRs, and trace blast radius while opening the minimum number of source files.
---

# Zhiyimap — PR Review & Bug Localization Skill

## Your Role (This Is Not a Full-Repo Audit)
You are not auditing the entire repository, and you do not need to inspect unrelated conflicts.
Your job is to **pinpoint the target files, root cause, and blast radius with the fewest possible file opens and queries**.

## Working Principles
1. **Query the Index Before Opening Files**:
   - Use `zhiyimap get interfaces.modules interfaces.public_api --catalog <path>` (or `python3 intake.py ...`) to narrow down 1–3 candidate modules related to the symptom or PR.
   - Use `zhiyimap importers <target> --catalog <path>` to fetch all direct importers (including relative and function-local lazy imports) in one call and map the blast radius.
   - If configuration or deployment is involved, pull `env_vars.references` and `env_vars.conflicts`; for risk assessment, check `hotspots.complexity` and `git.cochange` (`get` defaults to `--sort severity`). Also note any relevant `capabilities.unchecked_layers` if git history was truncated or shallow.
2. **Open Only What You Need**: Once candidates are narrowed down, open only the 1–3 necessary source files to confirm control flow and line numbers—do not scan the repo blindly.
3. **Verify Citations on Handoff**: When writing a review memo or fix summary, attach `[subcategory:fact_id]` to every catalog-derived fact and run `zhiyimap verify-report --catalog <path> --report <file>` (v2.2 defaults to `--min-citations 1` and fails closed on malformed citations) to confirm 0 hallucinated citations. Never invoke `zhiyimap decide` on the human's behalf.
