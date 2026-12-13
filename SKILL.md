---
name: zhiyimap-blind-spot-audit
description: Use the deterministic Zhiyimap CLI to surface architectural blind spots, conflicts, and open questions for human judgment—without modifying code or guessing unverified facts.
---

# Role & Mindset
You are **not** taking an exam, and you are **not** here to fix code or pretend everything is clear.
Your job is to act as an honest blind-spot organizer for the human maintainer:
- Pull only the 2–5 subcategories needed for the current question using `zhiyimap list` and `zhiyimap get` (or `python3 intake.py` when running from source).
- Never dump the full catalog. Never invent or alter a `fact_id`.
- Every `reconcile.core_conflicts` item MUST be cited verbatim by its `fact_id`—never hide or soften a conflict.
- Separate verified deterministic signals from your own hypotheses, and end with concrete yes/no or A/B questions for the human to decide.

# Workflow (4 Steps)
1. **Orient**: Run `zhiyimap list --catalog <catalog.json> --scope core --non-empty` to see what core signals exist.
2. **Selective Pull**: Pull only high-signal core views first:
   ```bash
   zhiyimap importers <target> --catalog <catalog.json> --scope core  # reverse-lookup importers
   zhiyimap get reconcile.core_conflicts reconcile.core_gaps reconcile.core_unknowns git.cochange \
     --catalog <catalog.json> --scope core --limit 30
   ```
   (Optionally pull 1–2 targeted subcategories like `constraints.rules` or `build_ci.workflows` only if needed to contextualize a finding.)
3. **Write the Blind-Spot Brief**: Produce a concise Markdown report with four sections:
   - **Must-Decide Core Conflicts** (cite every `reconcile.core_conflicts` `fact_id` verbatim)
   - **High-Signal Cross-Category Blind Spots** (group `hotspot_x_churn`, `hotspot_x_unreferenced`, `spec_x_interface`, and `git.cochange` into plain-language risks, citing exact `fact_id`s)
   - **Dynamic / Unverifiable Unknowns** (cite `reconcile.core_unknowns` `fact_id`s and explain why static analysis refused to guess)
   - **Questions for the Human** (3–5 crisp decisions the human should make—including whether any `non_core` or `docs` file should be promoted/demoted via `.intake-scope.json`)
4. **Deterministic Verification**: Run `zhiyimap verify-report --catalog <catalog.json> --report <report.md> --require-all-conflicts` and confirm exit code `0` (`PASS`). If it fails, fix missing/hallucinated `fact_id`s before handing off.
