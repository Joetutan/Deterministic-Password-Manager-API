# Phase 1 — Security & correctness

**Priority:** P1 (security / data integrity)
**Goal:** Fix the known security and correctness bugs, each locked in by a regression test.
**Status:** ✅ Done — all Phase 1 fixes implemented, covered by tests, and verified

> Parent plan: [ROADMAP.md](./ROADMAP.md)
> Do not start Phase 2 until the **Gate** at the bottom is green.
> Phase 1 needs a small amount of test scaffolding (§0) — full test coverage is Phase 3.

---

## 0. Test prerequisites (do this first) — ✅

Regression tests need a database-backed test client before the fixes can be proven.

- [x] Add `tests/conftest.py` with fixtures:
  - `db_session` — Postgres test DB, migrations applied (`alembic upgrade head`), rolled back per test (savepoint + outer transaction rollback)
  - `client` — `TestClient(app)` with `get_db` overridden to the test session
  - `auth_headers` — factory that registers a user via the API and returns `{"Authorization": "Bearer …"}` (token minted directly until §2 lands; update it then)
- [x] Tests read settings from env (CI already provides them). Locally run against a test Postgres, e.g.:
  ```bash
  docker run -d --name dpm-test-pg -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test \
    -e POSTGRES_DB=test -p 55432:5432 postgres:16
  DATABASE_URL=postgresql+psycopg://test:test@localhost:55432/test uv run pytest
  ```
- [x] Migration fixture runs `alembic upgrade head` once per DB test session (not `autouse`, so unit/smoke tests stay DB-free)
- [x] `tests/integration/test_fixtures.py` proves `auth_headers`, `client`, and per-test rollback
- [x] Confirm `uv run pytest` is green before touching app code (2 smoke + 2 fixture tests, all passing)

---

## 1. Shared salt bug (critical) — ✅

Every vault meta instance currently shares one salt, because the default is
evaluated once at import time.

- **Files:** `app/models/meta_data_model.py:12`, `app/config/vault_meta.py:12`

- [x] Replace the class-level default with a per-instance factory:
  ```python
  from dataclasses import dataclass, field


  @dataclass(slots=True, frozen=True)
  class AccountMeta:
      salt: bytes = field(default_factory=lambda: secrets.token_bytes(16))
      ...
  ```
- [x] Fix `VaultMeta` the same way (dead-code deletion deferred to Phase 2)
- [x] Add unit tests in `tests/unit/test_meta_salt.py`:
  - [x] two freshly constructed `AccountMeta` instances have **different** salts
  - [x] `to_dict()` → `from_dict()` preserves the salt exactly (explicit salt is not regenerated)
  - [x] `VaultMeta` instances also get distinct salts
- [x] Confirm `gen_user_meta()` produces a new salt per user (unit test + integration test `tests/integration/test_meta_salt.py` registering two users and asserting distinct salts)

**Acceptance:** users registered in sequence get distinct salts; round-trip preserves salt. ✅

---

## 2. MFA not enforced at login — ✅

`login()` returns a full access token whenever `totp_secret` merely exists, and
`verify-totp` never issues a token. The second factor is effectively bypassable.
Also `verify-totp` takes a raw `email`, which allows user enumeration and
unauthenticated brute force.

- **Files:** `app/service/auth_service.py:34-48`, `app/config/auth_security.py:18-25`,
  `app/api/auth_routes.py:28-47`, `app/schemas/auth_schema.py`

### 2.1 Token model — `app/config/auth_security.py`

Separate access tokens from MFA challenge tokens with an explicit `type` claim so a
challenge token can never be accepted as a bearer token.

```python
TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_MFA_CHALLENGE = "mfa_challenge"
MFA_CHALLENGE_EXPIRE_MINUTES = 5


class SecurityControl:
    def hash_password(self, password: str) -> str:
        return password_hash.hash(password)

    def verify_password(self, password: str, hashed_password: str) -> bool:
        return password_hash.verify(password, hashed_password)

    def _create_token(self, user_id: int, token_type: str, expires_minutes: int) -> str:
        expires_at = datetime.now(UTC) + timedelta(minutes=expires_minutes)
        payload = {"sub": str(user_id), "exp": expires_at, "type": token_type}
        return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

    def create_access_token(self, user_id: int) -> str:
        return self._create_token(
            user_id, TOKEN_TYPE_ACCESS, settings.jwt_access_token_expire_minutes
        )

    def create_mfa_challenge_token(self, user_id: int) -> str:
        return self._create_token(user_id, TOKEN_TYPE_MFA_CHALLENGE, MFA_CHALLENGE_EXPIRE_MINUTES)

    def _decode_token(self, token: str, expected_type: str) -> str:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != expected_type:
            raise jwt.InvalidTokenError("Unexpected token type")
        subject = payload.get("sub")
        if not isinstance(subject, str):
            raise jwt.InvalidTokenError("Missing subject")
        return subject

    def verify_access_token(self, token: str) -> str:
        return self._decode_token(token, TOKEN_TYPE_ACCESS)

    def verify_mfa_challenge_token(self, token: str) -> str:
        return self._decode_token(token, TOKEN_TYPE_MFA_CHALLENGE)
```

- [x] Encode `type` in access tokens and add `create_mfa_challenge_token` (5 min expiry)
- [x] `_decode_token` rejects a mismatched type → `jwt.InvalidTokenError`
- [x] `verify_access_token` only accepts `"access"` (challenge token unusable on `/me`)
- [x] `verify_mfa_challenge_token` only accepts `"mfa_challenge"`

> **Also update `app/api/auth_dependencies.py`:** `get_current_user` currently catches
> only `(ValueError, TypeError)`. Add `jwt.InvalidTokenError` (import `jwt`) so a bad or
> wrong-type token returns `401` instead of `500`:
> ```python
> import jwt
> ...
> except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
>     raise credentials_exception from exc
> ```

### 2.2 Schemas — `app/schemas/auth_schema.py`

`MFAChallenge` already exists; add a JSON body model for verification.

```python
class MFAVerifyRequest(BaseModel):
    challenge_token: str
    code: str
```

Keep `ResponseToken` as the final token response:

```python
class ResponseToken(BaseModel):
    access_token: str
    token_type: str


class MFAChallenge(BaseModel):
    mfa_required: bool
    challenge_token: str
    token_type: str
```

- [x] Add `MFAVerifyRequest`
- [x] Login response becomes `ResponseToken | MFAChallenge`

### 2.3 Service — `app/service/auth_service.py`

```python
def login(self, email: str, password: str) -> ResponseToken | MFAChallenge:
    user = self.user_repository.get_by_email(email)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email")

    if not security.verify_password(password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password")

    if not user.totp_secret:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="MFA enrollment required")

    return MFAChallenge(
        mfa_required=True,
        challenge_token=security.create_mfa_challenge_token(user.id),
        token_type="bearer",
    )


def verify_mfa(self, challenge_token: str, code: str) -> ResponseToken:
    try:
        user_id = int(security.verify_mfa_challenge_token(challenge_token))
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired challenge token",
        ) from exc

    user = self.user_repository.get_by_id(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired challenge token",
        )

    if not user.totp_secret:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA not activated")

    totp = pyotp.TOTP(user.totp_secret)
    if not totp.verify(code, valid_window=1):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid TOTP token")

    return ResponseToken(access_token=security.create_access_token(user.id), token_type="bearer")
```

- [x] `login()` returns `MFAChallenge` instead of an access token
- [x] `verify_mfa()` takes `challenge_token` + `code` (no `email`) and returns `ResponseToken`

> ⚠️ **Open design issue — enrollment deadlock:** `login()` returns `403` when
> `totp_secret` is missing, but `/enable-mfa` requires `get_current_user`, which needs an
> access token. Decide how users enroll (e.g. allow an access token until MFA is enabled,
> or return a short-lived enrollment-scoped token accepted only by `/enable-mfa`). Resolve
> before shipping; keep the current contract if enrollment happens out-of-band.

### 2.4 Routes — `app/api/auth_routes.py`

```python
@router.post("/login", response_model=ResponseToken | MFAChallenge)
def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ResponseToken | MFAChallenge:
    return service.login(email=form_data.username, password=form_data.password)


@router.post("/verify-totp", response_model=ResponseToken)
def verify_totp(
    payload: MFAVerifyRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ResponseToken:
    return service.verify_mfa(challenge_token=payload.challenge_token, code=payload.code)
```

- [x] Login `response_model=ResponseToken | MFAChallenge`
- [x] `verify-totp` accepts `MFAVerifyRequest` body and returns `ResponseToken`
- [x] Drop `email` from the verify contract

### 2.5 Tests — `tests/integration/test_mfa_flow.py`

```python
import pyotp
import pytest


@pytest.fixture
def mfa_user(client, db_session):
    password = "correct-horse-battery-staple"
    response = client.post(
        "/api/v1/auth/register",
        json={"username": "mfa", "email": "mfa@example.com", "password": password},
    )
    assert response.status_code == 201
    user_id = response.json()["id"]

    from app.models.user_model import User

    user = db_session.get(User, user_id)
    user.totp_secret = pyotp.random_base32()
    db_session.commit()
    return user, password


def test_login_returns_mfa_challenge_not_access_token(client, mfa_user):
    user, password = mfa_user
    response = client.post(
        "/api/v1/auth/login",
        data={"username": user.email, "password": password},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mfa_required"] is True
    assert body["challenge_token"]
    assert "access_token" not in body


def test_challenge_token_cannot_call_me(client, mfa_user):
    user, password = mfa_user
    challenge = client.post(
        "/api/v1/auth/login", data={"username": user.email, "password": password}
    ).json()["challenge_token"]
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {challenge}"})
    assert response.status_code == 401


def test_verify_totp_issues_access_token(client, mfa_user):
    user, password = mfa_user
    challenge = client.post(
        "/api/v1/auth/login", data={"username": user.email, "password": password}
    ).json()["challenge_token"]

    wrong = client.post(
        "/api/v1/auth/verify-totp",
        json={"challenge_token": challenge, "code": "000000"},
    )
    assert wrong.status_code == 401

    code = pyotp.TOTP(user.totp_secret).now()
    ok = client.post(
        "/api/v1/auth/verify-totp",
        json={"challenge_token": challenge, "code": code},
    )
    assert ok.status_code == 200
    token = ok.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == user.email
```

- [x] login with MFA returns challenge, not access token
- [x] challenge token on `GET /me` → `401`
- [x] wrong TOTP code → `401`
- [x] correct TOTP code → access token works on `GET /me`
- [x] expired/tampered challenge token → `401`
- [x] Update `tests/conftest.py::auth_headers` once this lands (kept direct token minting with a comment so existing vault tests stay independent of MFA enrollment)

---

## 3. TOTP brute-force & enumeration hardening — ✅

Use **DB-backed attempt tracking** (multi-worker safe; in-memory counters reset per
worker and aren't shared). Add columns to `users` plus a migration.

### 3.1 Model — `app/models/user_model.py`

```python
totp_failed_attempts: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)
totp_locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
```

```bash
uv run alembic revision --autogenerate -m "add totp attempt tracking"
```

### 3.2 Repository — `app/repository/user_repository.py`

```python
def save(self, user: User) -> User:
    self.db.add(user)
    self.db.commit()
    self.db.refresh(user)
    return user
```

### 3.3 Service — extend `verify_mfa`

```python
MAX_TOTP_ATTEMPTS = 5
TOTP_LOCKOUT_MINUTES = 5


def verify_mfa(self, challenge_token: str, code: str) -> ResponseToken:
    user_id = self._user_id_from_challenge(challenge_token)
    user = self.user_repository.get_by_id(user_id)
    if user is None or not user.totp_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid TOTP credentials"
        )

    now = datetime.now(UTC)
    if user.totp_locked_until and user.totp_locked_until > now:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many TOTP attempts. Try again later.",
        )

    totp = pyotp.TOTP(user.totp_secret)
    if not totp.verify(code, valid_window=1):
        user.totp_failed_attempts += 1
        if user.totp_failed_attempts >= MAX_TOTP_ATTEMPTS:
            user.totp_locked_until = now + timedelta(minutes=TOTP_LOCKOUT_MINUTES)
            user.totp_failed_attempts = 0
        self.user_repository.save(user)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid TOTP token")

    user.totp_failed_attempts = 0
    user.totp_locked_until = None
    self.user_repository.save(user)
    return ResponseToken(access_token=security.create_access_token(user.id), token_type="bearer")
```

- [x] Add attempt-tracking columns + migration (upgrade & downgrade)
- [x] Return `429` while locked out; lock for 5 min after 5 failures
- [x] Persist counter changes before raising (commit via repository)
- [x] Reset counter and lockout on success
- [x] Remove user-enumeration signal: verify endpoint takes only challenge token + code; generic `401`
- [x] Tests: N failures → next attempt `429`; successful verify resets the counter

---

## 4. Per-user account alias uniqueness — ✅

`account_alias` is globally unique, so two users cannot share an alias and a
duplicate attempt leaks that another tenant already uses it.

- **Files:** `app/models/account_base_model.py:23`, new Alembic migration

### 4.1 Model — `app/models/account_base_model.py`

```python
from sqlalchemy import ForeignKey, LargeBinary, String, UniqueConstraint


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "account_alias", name="uq_accounts_user_id_alias"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_alias: Mapped[str] = mapped_column(String(255), nullable=False)
    ...
```

- [x] Remove `unique=True` from `account_alias`
- [x] Add `__table_args__` with `UniqueConstraint("user_id", "account_alias", ...)`

### 4.2 Migration

```bash
uv run alembic revision --autogenerate -m "unique account alias per user"
uv run alembic upgrade head
uv run alembic downgrade -1
uv run alembic upgrade head
```

Expected body (verify against autogenerate output and the real constraint name):

```python
def upgrade() -> None:
    op.drop_constraint("accounts_account_alias_key", "accounts", type_="unique")
    op.create_unique_constraint(
        "uq_accounts_user_id_alias", "accounts", ["user_id", "account_alias"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_accounts_user_id_alias", "accounts", type_="unique")
    op.create_unique_constraint("accounts_account_alias_key", "accounts", ["account_alias"])
```

- [x] Confirm the old constraint name (Postgres default `accounts_account_alias_key`)
- [x] Service-level duplicate check (`vault_service.create_account`) still returns `409` for the same user
- [x] Acceptance: migration applies cleanly on a fresh DB and downgrades cleanly (also fixed `050c238fa5b1` downgrade to drop the `user_role` enum so `downgrade base` → `upgrade head` works)

---

## 5. `username` column type mismatch — ✅

- **File:** `app/models/user_model.py:21`

```python
username: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
```

- [x] Change `Mapped[int]` → `Mapped[str]`
- [x] Verify `mypy app` stays clean; no migration needed (column is already `String(255)`)

---

## 6. Empty vault should return `200 []` — ✅

Already addressed in the current tree — verify and keep covered.

- **File:** `app/repository/vault_repository.py` (`get_all`)
- [x] `get_all` returns `list[Account]` and no longer raises `404` for an empty result
- [x] Add a test — `tests/integration/test_vault_empty.py` (FastAPI exposes `Form` fields on `GET` as query params, so pass `params=`):

```python
def test_empty_vault_returns_200_and_empty_list(client, auth_headers):
    headers = auth_headers()
    response = client.request(
        "GET",
        "/api/v1/vault",
        headers=headers,
        params={"master_password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 200
    assert response.json() == []
```

---

## 7. Correct HTTP status codes — ✅

- **File:** `app/api/vault_routes.py`

```python
@router.patch(
    "/{account_alias}", response_model=AccountResponse, status_code=status.HTTP_200_OK
)
def rotate(...): ...


@router.get("/{account_alias}/audit_report", status_code=status.HTTP_200_OK)
def get_report(...): ...
```

- [x] `PATCH` rotate → `200` (or `202` if async), not `201`
- [x] `GET` audit_report → `200`, not `201`
- [x] Align `rotate` path param `{account_id}` → `{account_alias}` (stub implementation deferred to Phase 2)
- [ ] Add/adjust OpenAPI assertions if useful (deferred to Phase 3)

---

## 8. Cross-tenant isolation regression test — ✅

`tests/integration/test_vault_isolation.py`:

```python
def test_user_cannot_delete_another_users_alias(client, auth_headers):
    headers_a = auth_headers(username="alice", email="alice@example.com")
    headers_b = auth_headers(username="bob", email="bob@example.com")

    created = client.post(
        "/api/v1/vault",
        headers=headers_b,
        data={
            "symbols": "false",
            "master_password": "bob-master-password",
            "account_alias": "shared-alias",
            "username": "bob",
            "system_name": "github.com",
        },
    )
    assert created.status_code == 201

    response = client.delete("/api/v1/vault/shared-alias", headers=headers_a)
    assert response.status_code == 404


def test_user_list_never_includes_other_users_accounts(client, auth_headers):
    headers_a = auth_headers(username="alice", email="alice@example.com")
    headers_b = auth_headers(username="bob", email="bob@example.com")

    client.post(
        "/api/v1/vault",
        headers=headers_b,
        data={
            "symbols": "false",
            "master_password": "bob-master-password",
            "account_alias": "bob-only",
            "username": "bob",
            "system_name": "github.com",
        },
    )

    response = client.request(
        "GET",
        "/api/v1/vault",
        headers=headers_a,
        params={"master_password": "alice-master-password"},
    )
    assert response.status_code == 200
    assert response.json() == []
```

- [x] User A cannot `generate` a password for user B's alias
- [x] User A cannot `delete` user B's alias
- [x] Once §4 lands: two users **can** create the same alias and each only sees their own
- [x] User A's list (`GET /api/v1/vault`) never includes user B's accounts

---

## Additional findings (note for later, not blockers)

- `GET /api/v1/vault` and `GET /vault/...` take `master_password` as a `Form` field on `GET` requests — unusual and proxy-fragile; revisit API design in Phase 2.
- `verify_mfa` returns only a message today; §2 turns it into the token-issuing endpoint.
- `get_all` previously raised `404`; already fixed (see §6).
- `auth_dependencies.get_current_user` should catch `jwt.InvalidTokenError` (see §2.1 note).

---

## Verification commands

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest

# fresh DB migration check
uv run alembic upgrade head
uv run alembic downgrade base
uv run alembic upgrade head
```

---

## Gate — Phase 1 is done when

- [x] Shared-salt bug fixed and covered by a test
- [x] MFA challenge → verify → access-token flow enforced, with token-type separation
- [x] TOTP attempt limiting in place with tests
- [x] Per-user alias constraint + migration (upgrade & downgrade verified)
- [x] `username` typed correctly
- [x] Empty vault returns `200 []`
- [x] Incorrect `status_code`s fixed
- [x] Cross-tenant isolation tests pass
- [x] `ruff`, `ruff format`, `mypy`, and `pytest` all green in CI
