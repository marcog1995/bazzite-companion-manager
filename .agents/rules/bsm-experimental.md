---
trigger: always_on
description: Automatic AI collaboration workflow for Bazzite Shortcuts Manager on the experimental branch (Alberto & Mugo).
---

# BSM Experimental Branch — Shared AI Collaboration Rule

1. **Active Repository & Branch:**
   * You are working inside the `marcog1995/bazzite-shortcuts-manager` repository on the **`experimental`** branch (symlinked from the project folder to `/home/Albus/bsm-workspace/bazzite-shortcuts-manager` so it runs on a case-sensitive Linux filesystem where all 80+ unit tests and PWA SRI checks work).
   * Always run commands inside `/home/Albus/bsm-workspace/bazzite-shortcuts-manager` (or `realpath .`).

2. **Read & Continuously Update `PLAN.md` and `AGENTS.md`:**
   * At the start of every task, read **`AGENTS.md`** and **`PLAN.md`**.
   * **Mandatory Living Plan:** As you complete sub-tasks, discover architectural details, or commit changes on `experimental`, **update the checkboxes, status log, and notes in `PLAN.md`** in a dedicated coordination commit right after each product commit (so product commits stay 100% clean for cherry-picking into `main` while both Alberto's AI and Mugo's AI always see the exact live state of the project).

3. **Strict Separation from Public `main`:**
   * **`main` is the public end-user release branch.**
   * **`AGENTS.md`, `PLAN.md`, and `.agents/` exist ONLY on `experimental` and MUST NEVER be merged, cherry-picked, or committed into `main` or packaged inside `.pyz` / release `.zip` artifacts.**
   * `build_release.py` already packages only files listed in `canonical_pyz_paths.json` + `readme.md` / `changelog.md` / `assets/` / `documentation/` / `profiles/`, so `AGENTS.md`, `PLAN.md`, and `.agents/` are automatically excluded from `.pyz` and `.zip` builds.

4. **Backups & Language Policy:**
   * All repository files, code, comments, UI text, docs, `PLAN.md`, `AGENTS.md`, and Git commit messages must be **100% in English** (chat replies to Alberto stay in Italian).
   * Store local `.pyz` / `.zip` backups outside Git in `/home/Albus/bsm-workspace/backups/` and `/run/media/Albus/4C5AEBDD5AEBC236/d-bazzite/progetti antigravity/mughen/backups/`. Never commit `.zip` files into Git.
