# Phase 0 — Unblock tooling & CI

**Priority:** P0 (critical/blocking)
**Goal:** Make the project runnable and get CI enforcing lint + tests before any logic changes.

> Parent plan: [ROADMAP.md](./ROADMAP.md)
> Do not start Phase 1 until the **Gate** at the bottom is green.

---

## 1. Recreate the virtualenv

The current `.venv/` is broken (no `python` binary).

- [x] Remove the broken env
  ```bash
  rm -rf .venv
  ```
- [x] Recreate and install from the lockfile
  ```bash
  uv sync
  ```
- [x] Verify it works
  ```bash
  uv run python --version   # expect 3.12.x
  uv run python -c "import app.main"
  ```

---

## 2. Fix `.gitignore`

- [x] Remove the `migrations` ignore rule (currently line 7) — it blocks new migration files
- [x] Remove the `.env.example` ignore rule
- [x] Keep ignoring: `.env`, `.venv/`, `__pycache__/`, `*.py[oc]`, `build/`, `dist/`, `wheels/`, `*.egg-info`
- [ ] Verify
  ```bash
  git check-ignore -v migrations/versions/050c238fa5b1_create_users.py  # expect: not ignored
  git check-ignore -v .env.example                                      # expect: not ignored
  ```

---

## 3. Commit the existing migration

- [ ] Stage `migrations/versions/050c238fa5b1_create_users.py`
- [ ] Confirm it is now tracked
  ```bash
  git ls-files migrations
  ```
- [ ] (Optional) Verify it applies on a fresh DB
  ```bash
  uv run alembic upgrade head
  uv run alembic downgrade base
  ```

---

## 4. Fix the Dockerfile

- [ ] Rename `dockerfile` → `Dockerfile` (compose references `Dockerfile`; Linux is case-sensitive)
  ```bash
  git mv dockerfile Dockerfile
  ```
- [ ] Copy `app/` (and `migrations/`, `alembic.ini`) into the image instead of relying on the bind mount
- [ ] Replace the `fastapi dev` CMD with a production command
  ```dockerfile
  CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
  ```
- [ ] Verify the build
  ```bash
  docker compose build api
  ```

---

## 5. Fill `.env.example`

- [ ] Add every variable used by `app/config/env_settings.py` with safe placeholders:
  - `DATABASE_URL`, `JWT_SECRET`, `JWT_ALGORITHM`, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`
  - `ALGORITHM`, `CIPHER`, `HASH_LENGTH`, `TIME_COST`, `MEMORY_COST`, `PARALLELISM`
- [ ] Add the compose-only variables: `COMPOSE_PROJECT_NAME`, `API_PORT`, `POSTGRES_*`
- [ ] Ensure no real secrets are committed

---

## 6. Add dev dependencies + tool config

- [ ] Add to `pyproject.toml`:
  ```toml
  [dependency-groups]
  dev = ["pytest", "pytest-cov", "httpx", "ruff", "mypy", "pre-commit"]

  [tool.ruff]
  line-length = 100
  target-version = "py312"

  [tool.ruff.lint]
  select = ["E", "F", "I", "B", "UP", "SIM", "ASYNC", "S", "C4", "PT", "RUF"]

  [tool.ruff.lint.per-file-ignores]
  "tests/**" = ["S101"]

  [tool.pytest.ini_options]
  testpaths = ["tests"]
  addopts = "-q --cov=app --cov-report=term-missing --cov-fail-under=80"
  ```
- [ ] Run `uv sync` to install the dev group
- [ ] Create `tests/` with an empty `tests/__init__.py` (or configure rootdir) so pytest resolves imports

---

## 7. Clean baseline with ruff

- [ ] `uv run ruff format .`
- [ ] `uv run ruff check --fix .`
- [ ] Manually resolve remaining lint errors (expect a batch from the current code)
- [ ] Confirm clean
  ```bash
  uv run ruff check .
  uv run ruff format --check .
  ```

---

## 8. Add CI

- [ ] Create `.github/workflows/ci.yml` with `lint` + `test` jobs
- [ ] `lint` job: `ruff check`, `ruff format --check`, `mypy app`
- [ ] `test` job: Postgres 16 service container, `alembic upgrade head`, `pytest`
- [ ] Add required env vars for tests (`DATABASE_URL`, `JWT_SECRET`, vault params)
- [ ] (Optional) Add a trivial smoke test so the `test` job has something to run before Phase 3

---

## 9. Add pre-commit

- [ ] Create `.pre-commit-config.yaml`:
  ```yaml
  repos:
    - repo: https://github.com/astral-sh/ruff-pre-commit
      rev: v0.6.9
      hooks:
        - id: ruff
          args: [--fix]
        - id: ruff-format
  ```
- [ ] `uv run pre-commit install`
- [ ] `uv run pre-commit run --all-files`

---

## 10. Commit working-tree changes

- [ ] Review and commit the current uncommitted `docker-compose.yml` / `Dockerfile` edits
  ```bash
  git diff
  ```
- [ ] Commit Phase 0 as one (or a few) logical commits

---

## Gate — Phase 0 is done when

- [ ] `uv run ruff check .` passes
- [ ] `uv run ruff format --check .` passes
- [ ] `uv run mypy app` passes (or is configured to a known baseline)
- [ ] `uv run pytest` runs (even if only a smoke test)
- [ ] CI runs on push/PR and is green
- [ ] `docker compose build api` succeeds
- [ ] `git ls-files migrations` lists the migration file
- [ ] `.env.example` is tracked and non-empty
- [ ] Fresh clone → `uv sync` → `uv run python -c "import app.main"` succeeds
