# Roadmap & TODO

Priority-ordered plan to harden the project: fix correctness/security first, then
structure, then tests, then docs. Each phase has a **gate** — don't start the next
phase until the current gate is green.

**Legend:** `P0` critical/blocking · `P1` security · `P2` structure · `P3` tests · `P4` docs

**Definition of done (project-wide):**
`ruff check` · `ruff format --check` · `mypy app` · `pytest --cov-fail-under=80`
all green in CI, and a fresh clone can run `uv sync && docker compose up`.

---

## Progress

| Phase | Priority | Focus | Status | Effort |
|-------|----------|-------|--------|--------|
| 0 | P0 | Unblock tooling & CI | ☐ Not started | ½ day |
| 1 | P1 | Security & correctness fixes | ☐ Not started | 1–2 days |
| 2 | P2 | Structure & cleanup | ☐ Not started | 1–2 days |
| 3 | P3 | Tests & coverage | ☐ Not started | 2–3 days |
| 4 | P4 | Documentation & polish | ☐ Not started | 1 day |

---

## Phase 0 — Unblock tooling & CI (P0)

Get the project runnable and CI enforcing quality before touching logic.

> Detailed checklist: [PHASE_0.md](./PHASE_0.md)

- [ ] Recreate the broken virtualenv: `rm -rf .venv && uv sync`
- [ ] Fix `.gitignore`
  - [ ] Stop ignoring `migrations/` (currently line 7 blocks new migrations)
  - [ ] Stop ignoring `.env.example`
  - [ ] Keep ignoring `.env`, `.venv/`, `__pycache__/`
- [ ] Commit the existing migration `migrations/versions/050c238fa5b1_create_users.py`
- [ ] Fix Dockerfile
  - [ ] Rename `dockerfile` → `Dockerfile` (compose expects `Dockerfile`; Linux is case-sensitive)
  - [ ] Copy `app/` into the image instead of relying on a bind mount
  - [ ] Replace `fastapi dev` CMD with a production `uvicorn` command
- [ ] Fill `.env.example` with every variable from `.env` using safe placeholders
- [ ] Add `[dependency-groups] dev` to `pyproject.toml` (pytest, pytest-cov, httpx, ruff, mypy, pre-commit)
- [ ] Add `[tool.ruff]`, `[tool.ruff.lint]`, `[tool.pytest.ini_options]` config
- [ ] Run `ruff format .` and `ruff check --fix .` once for a clean baseline
- [ ] Add `.github/workflows/ci.yml` (`lint` + `test` jobs, Postgres service container)
- [ ] Add `.pre-commit-config.yaml` (ruff check + format)
- [ ] Commit the current uncommitted `docker-compose.yml` / `dockerfile` edits

**Gate:** CI runs on push/PR and passes (lint + a trivial smoke test).

---

## Phase 1 — Security & correctness (P1)

Real bugs that affect data integrity or security. Fix before any feature work.

- [ ] **Shared salt bug** — `app/models/meta_data_model.py:11` and `app/config/vault_meta.py:9`
  - [ ] Replace `salt: bytes = secrets.token_bytes(16)` with `field(default_factory=lambda: secrets.token_bytes(16))`
  - [ ] Add a regression test proving two instances get different salts
- [ ] **MFA not enforced at login** — `app/service/auth_service.py:30-42`
  - [ ] `login()` returns a short-lived challenge token when `totp_secret` is set, not an access token
  - [ ] `verify-totp` validates the code then issues the real access token
  - [ ] Add attempt limiting / rate limiting on TOTP verification
- [ ] **Alias uniqueness is global, not per-user** — `app/models/account_base_model.py:18`
  - [ ] Replace `unique=True` with `UniqueConstraint("user_id", "account_alias")`
  - [ ] Add an Alembic migration for the constraint change
- [ ] **`username` mapped as `Mapped[int]` on a String column** — `app/models/user_model.py:16` → `Mapped[str]`
- [ ] `get_all` should return `200 []` for an empty vault, not `404` — `app/repository/vault_repository.py:57`
- [ ] Fix incorrect `status_code` values (e.g. `201` on PATCH/GET report) — `app/api/vault_routes.py`
- [ ] Add regression test: user A cannot read/delete user B's alias (cross-tenant isolation)

**Gate:** Security regressions covered by tests; migration applies cleanly on a fresh DB.

---

## Phase 2 — Structure & cleanup (P2)

Enforce layering and remove dead/duplicate code.

- [ ] Create `app/core/` and move cross-cutting code out of `app/api`
  - [ ] `core/config.py` ← `config/env_settings.py`
  - [ ] `core/security.py` ← `config/auth_security.py`
  - [ ] `core/meta.py` ← `gen_user_meta`, `get_user_meta`, `get_otp_secret`, `generate_totp_uri`, `verify_totp`
- [ ] Break the service → api import (`app/service/*` importing `app/api/auth_dependencies`)
- [ ] Enforce dependency direction: `core ← repository ← service ← api`
- [ ] Delete dead code: `app/config/vault_meta.py`, `app/service/cryptography/meta_crypt.py`
- [ ] Resolve duplicate `AccountMeta` name (`models/account_data_model.py` vs `models/meta_data_model.py`) — rename one
- [ ] Finish or hide stub endpoints (`rotate`, `audit_report`) — `app/api/vault_routes.py:61-67`
- [ ] Remove unused imports / commented-out blocks (`pyperclip`, `threading`, etc.)
- [ ] Add `response_model`, `summary`, `status_code` to every route

**Gate:** `mypy app` passes; no service imports from `api`; OpenAPI schema has no `...` bodies.

---

## Phase 3 — Tests & coverage (P3)

- [ ] Set up `tests/` with `conftest.py` (DB session fixture, `client`, `auth_headers`)
- [ ] Override `get_db` in tests instead of hitting the real engine
- [ ] Unit tests — `tests/unit/`
  - [ ] `test_master_key.py` — determinism; salt changes output
  - [ ] `test_account_key.py` — determinism; policy compliance (length/charset/one-of-each)
  - [ ] `test_passkey_formatter.py` — empty charset and too-short length raise
  - [ ] `test_crypt.py` — encrypt/decrypt round-trip; tampered ciphertext fails
- [ ] Integration tests — `tests/integration/`
  - [ ] `test_auth.py` — register, duplicate email `409`, login/MFA flow, wrong TOTP `401`
  - [ ] `test_vault.py` — create/list/generate/delete + cross-user isolation
- [ ] Reach `--cov-fail-under=80` on `service/` and `service/crypto/`

**Gate:** `pytest` green in CI with coverage threshold met.

---

## Phase 4 — Documentation & polish (P4)

- [ ] `README.md` — quickstart, architecture diagram, endpoint table, security model
- [ ] `CONTRIBUTING.md` — lint/test commands, pre-commit setup
- [ ] `docs/` design note on deterministic derivation (master password + salt → Argon2id → HKDF per account)
- [ ] Docstrings on public service/crypto functions
- [ ] Verify README quickstart on a fresh clone

**Gate:** New contributor can go from clone → running API using only the README.

---

## Notes

- Do **not** restart the project — the crypto core is the valuable part and is sound.
- Commit at the end of each phase so the history stays bisectable.
- Keep the `docker-compose.yml` / `dockerfile` changes from the current working tree as part of Phase 0.
