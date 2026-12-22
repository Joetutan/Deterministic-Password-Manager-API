# Phase 0 — Unblock tooling & CI

**Priority:** P0 (critical/blocking)
**Goal:** Make the project runnable and get CI enforcing lint + tests before any logic changes.
**Status:** 🟡 In progress — everything is green locally; only **commit + push + CI confirmation** remain.

> Parent plan: [ROADMAP.md](./ROADMAP.md)
> Do not start Phase 1 until the **Gate** at the bottom is green.

---

## 1. Recreate the virtualenv — ✅

- [x] Remove the broken env (`rm -rf .venv`)
- [x] Recreate and install from the lockfile (`uv sync`)
- [x] Verify: `uv run python --version` → 3.12.3; `uv run python -c "import app.main"` works

---

## 2. Fix `.gitignore` — ✅

- [x] Removed the `migrations` ignore rule
- [x] Removed the `.env.example` ignore rule
- [x] Kept ignoring: `.env`, `.venv/`, `__pycache__/`, `*.py[oc]`, `build/`, `dist/`, `wheels/`, `*.egg-info`
- [x] Verified both paths are no longer ignored

---

## 3. Commit the existing migration — ✅

- [x] `migrations/versions/050c238fa5b1_create_users.py` is tracked
- [x] Committed in `6148d38` (`git ls-files migrations` lists it)
- [ ] (Optional, not run) Verify it applies on a fresh DB: `uv run alembic upgrade head` / `downgrade base`

---

## 4. Fix the Dockerfile — ✅

- [x] Renamed `dockerfile` → `Dockerfile`
- [x] Copies `app/`, `migrations/`, `alembic.ini` into the image
- [x] Production CMD (no `fastapi dev`):
  ```dockerfile
  ENV PATH="/app/.venv/bin:$PATH"
  CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
  ```
- [x] `uv sync --locked --no-dev`
- [x] Runs as non-root `appuser` (uid 1000)
- [x] Added `.dockerignore`
- [x] Removed the `./:/app` bind mount and the `uv run` command override from `docker-compose.yml`
- [x] Verified: `docker compose build api` succeeds; container imports the app as uid 1000; `uvicorn` present

---

## 5. Fill `.env.example` — ✅

- [x] All `Settings` variables present: `DATABASE_URL`, `JWT_SECRET`, `JWT_ALGORITHM`, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`, `ALGORITHM`, `CIPHER`, `HASH_LENGTH`, `TIME_COST`, `MEMORY_COST`, `PARALLELISM`
- [x] Compose-only variables present: `COMPOSE_PROJECT_NAME`, `API_PORT`, `POSTGRES_*`
- [x] No real secrets committed

---

## 6. Add dev dependencies + tool config — ✅

`pyproject.toml` now contains:

```toml
[dependency-groups]
dev = ["pytest", "pytest-cov", "httpx", "ruff", "mypy", "pre-commit"]

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "SIM", "C4", "RUF", "S", "PT"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101"]
"app/api/auth_routes.py" = ["S106"]

[tool.ruff.format]
quote-style = "double"

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"

[tool.mypy]
python_version = "3.12"
warn_unused_ignores = true
```

- [x] Dev dependency group added
- [x] `pytest` / `ruff` removed from runtime `dependencies` (dev-only now)
- [x] Ruff, pytest, and mypy configured
- [x] `tests/` package created (`tests/__init__.py`)
- [x] `uv lock` + `uv sync` run; `uv lock --check` passes
- [ ] Coverage threshold (`--cov-fail-under`) deferred to Phase 3 — adding it now would fail the build

---

## 7. Clean baseline with ruff — ✅

- [x] `uv run ruff format .`
- [x] `uv run ruff check --fix .`
- [x] Resolved remaining lint errors
- [x] `uv run ruff check .` → All checks passed
- [x] `uv run ruff format --check .` → 40 files already formatted

---

## 8. Add CI — ✅ (file complete, pending first run)

- [x] `.github/workflows/ci.yml` with `lint` + `test` jobs
- [x] `lint`: `ruff check --output-format=github`, `ruff format --check`, `mypy app`
- [x] `test`: Postgres 16 service container, `alembic upgrade head`, `pytest`
- [x] Test env vars set (`DATABASE_URL`, `JWT_SECRET`, vault params)
- [x] Python matrix: 3.12 / 3.13 / 3.14
- [x] Smoke test added (`tests/test_smoke.py`) so pytest no longer exits 5
- [ ] Minor: add `timeout-minutes` to the `test` job (lint has it)

---

## 9. Add pre-commit — ✅

- [x] `.pre-commit-config.yaml` created (pre-commit-hooks `v6.0.0`, ruff-pre-commit `v0.17.8`, local mypy)
- [x] `uv run pre-commit install`
- [x] `uv run pre-commit run --all-files` → all hooks pass

---

## 10. Commit working-tree changes — ❌ outstanding

- [ ] Review and commit the working tree (30+ modified files; untracked `.github/`, `.pre-commit-config.yaml`, `.dockerignore`, `tests/`)
- [ ] Push and confirm CI is green on GitHub

---

## Verification log (local)

| Check | Result |
|---|---|
| `uv run ruff check .` | ✅ All checks passed |
| `uv run ruff format --check .` | ✅ 40 files already formatted |
| `uv run mypy app` | ✅ no issues in 33 files |
| `uv run pytest` | ✅ 2 passed |
| `uv lock --check` | ✅ consistent |
| `uv run pre-commit run --all-files` | ✅ all hooks passed |
| `docker compose build api` | ✅ image built |
| container import / non-root / uvicorn | ✅ |
| `docker compose config` | ✅ valid |

---

## Gate — Phase 0 is done when

- [x] `uv run ruff check .` passes
- [x] `uv run ruff format --check .` passes
- [x] `uv run mypy app` passes
- [x] `uv run pytest` runs (2 smoke tests)
- [ ] CI runs on push/PR and is green — **blocked on commit + push**
- [x] `docker compose build api` succeeds
- [x] `git ls-files migrations` lists the migration file
- [x] `.env.example` is tracked and non-empty
- [ ] Fresh clone → `uv sync` → import succeeds — **blocked on commit**; note a fresh clone has no `.env`, so run `cp .env.example .env` (or export the vars) first:
  ```bash
  git clone <repo> /tmp/check && cd /tmp/check
  uv sync
  cp .env.example .env
  uv run python -c "import app.main"
  ```
