# Git Workflow — OMNISCIENT AI

This document defines the version-control workflow used for **OMNISCIENT AI**.

---

## 1. Branching Strategy

| Branch Pattern | Purpose | Example |
|---|---|---|
| `main` | Stable, verified codebase ready for demo or deployment | `main` |
| `feat/<scope>-<topic>` | New feature or architectural capability | `feat/mongo-notes-collections` |
| `fix/<scope>-<issue>` | Bug fix or security patch | `fix/auth-ownership-403` |
| `refactor/<scope>` | Structural code cleanup without behavior change | `refactor/modular-frontend-views` |
| `docs/<topic>` | Documentation updates | `docs/kalvium-viva-guide` |

### Standard Feature Flow
```bash
# 1. Start from an up-to-date main branch
git checkout main
git pull origin main

# 2. Create a descriptive feature branch
git checkout -b feat/mongo-notes-crud

# 3. Make focused edits, run tests and build
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m pytest backend/tests/ -v -p no:langsmith -p no:anyio -p no:asyncio
npm run build --prefix frontend

# 4. Inspect diff and commit with a clear message
git status -s
git add <files>
git commit -m "feat(mongo): add $jsonSchema validation, collections $lookup, and note CRUD"

# 5. Merge into main after verification (via Pull Request or local merge)
git checkout main
git merge --no-ff feat/mongo-notes-crud
```

---

## 2. Commit Message Convention

Use Conventional Commits:
`<type>(<scope>): <imperative summary>`

- `feat`: new user-facing capability or endpoint
- `fix`: bug or security fix
- `refactor`: internal code reorganization
- `test`: unit or integration test additions
- `docs`: README, HLD, LLD, or viva documentation
- `chore`: dependency or config updates

---

## 3. Repository Hygiene & `.gitignore`

The root `.gitignore` excludes all secrets, dependencies, build artifacts, caches, and local databases:
- `.env`, `.env.*` (except `.env.example`)
- `.venv/`, `venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`
- `node_modules/`, `dist/`, `*.tsbuildinfo`
- `*.db`, `storage/`

### Pre-Commit Security Checklist
1. Confirm `.env` is NOT staged (`git status`).
2. Confirm no API keys (`gsk_...`, `AIza...`) or database passwords appear in `git diff --cached`.
3. Run `pytest` and `npm run build --prefix frontend` before committing.
4. Never rewrite shared history (`git push --force` on `main` is prohibited).
