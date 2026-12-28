# Phase 2 — Structure & cleanup

**Priority:** P2 (structure / maintainability)
**Goal:** Enforce layering, make the package structure coherent, and remove dead/duplicate code without changing behaviour.
**Status:** ☐ Not started

> Parent plan: [ROADMAP.md](./ROADMAP.md)
> Do not start Phase 3 until the **Gate** at the bottom is green.
> No database schema changes are expected in this phase; all Phase 1 regression tests
> must remain green after every refactor step.

---

## 0. Baseline & recommended order

Run the checks before touching anything, and again after each section:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest
```

`pytest` needs a Postgres database (see the temp-container snippet in
[PHASE_1.md](./PHASE_1.md#0-test-prerequisites-do-this-first--)). With the default
compose Postgres running, `uv run pytest` works directly.

Recommended order to minimise temporary churn:

1. Resolve the duplicate `AccountMeta` name and delete dead code (§1).
2. Move cross-cutting code into `app/core/` (§2).
3. Update imports to break `service → api` (§3).
4. Hide/remove stub routes and complete route metadata (§4).
5. Remove commented blocks, unused dependencies, leftover package (§5).
6. Run the gate checks (§6).

---

## 1. Resolve duplicate `AccountMeta` + delete dead code

Two unrelated classes currently share the name `AccountMeta`:

| File | What it actually represents |
|------|-----------------------------|
| `app/models/meta_data_model.py` | User vault KDF metadata stored in `users.meta` (`salt`, `algorithm`, `cipher`, Argon2 params) |
| `app/models/account_data_model.py` | Decrypted per-account metadata stored inside `accounts.payload` (`policy`, `system_name`, `username`, `version`) |

### 1.1 Rename the user-level class → `VaultMeta`

The dead `app/config/vault_meta.py::VaultMeta` is being deleted in §1.2, so the name is free and matches what the class represents.

`app/models/meta_data_model.py`:

```python
from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass, field

from app.config.env_settings import settings  # becomes app.core.config in §2


@dataclass(slots=True, frozen=True)
class VaultMeta:
    salt: bytes = field(default_factory=lambda: secrets.token_bytes(16))
    algorithm: str = settings.algorithm
    cipher: str = settings.cipher
    hash_length: int = settings.hash_length
    time_cost: int = settings.time_cost
    memory_cost: int = settings.memory_cost
    parallelism: int = settings.parallelism
    version: int = 1

    def to_dict(self) -> dict: ...

    @classmethod
    def from_dict(cls, payload: dict) -> VaultMeta: ...
```

Keep `app/models/account_data_model.py::AccountMeta` as-is (it really is account metadata).

- [ ] Rename `AccountMeta` → `VaultMeta` in `app/models/meta_data_model.py`
- [ ] Update references:
  - `app/service/cryptography/master_key.py` (typing)
  - `app/api/auth_dependencies.py` / future `app/core/meta.py`
  - `tests/unit/test_meta_salt.py`
  - `tests/integration/test_meta_salt.py`
- [ ] Confirm `app/models/account_data_model.py::AccountMeta` references stay unchanged (`vault_service.py`, `vault_repository.py`, `account_key.py`)

### 1.2 Delete dead modules and leftover package

Verified unreferenced (only their own definitions):

- `app/config/vault_meta.py` — superseded by `app/models/meta_data_model.py`; its test is replaced by the `VaultMeta` rename above.
- `app/service/cryptography/meta_crypt.py` — never imported anywhere.
- `app/tests/__init__.py` — empty leftover package (`app/tests/` contains only this file; real tests live in top-level `tests/`).

```bash
rm app/config/vault_meta.py
rm app/service/cryptography/meta_crypt.py
rm app/tests/__init__.py
rmdir app/tests
```

- [ ] Delete `app/config/vault_meta.py`
- [ ] Remove `VaultMeta` import/test from the old config module in `tests/unit/test_meta_salt.py` (the renamed `models.meta_data_model.VaultMeta` keeps the per-instance salt regression coverage)
- [ ] Delete `app/service/cryptography/meta_crypt.py`
- [ ] Delete `app/tests/__init__.py` and the empty `app/tests/` directory
- [ ] Confirm `grep -rn "vault_meta\|VaultMeta\|MetaCrypt\|meta_crypt" app tests` returns no stale references (other than the renamed model imports)

---

## 2. Create `app/core/` and move cross-cutting code

Create the package:

```bash
mkdir -p app/core
touch app/core/__init__.py
```

Target layout:

```
app/
  core/
    __init__.py
    config.py        # ← app/config/env_settings.py
    security.py      # ← app/config/auth_security.py
    meta.py          # ← meta helpers from app/api/auth_dependencies.py
  config/
    database.py      # stays for now (engine, SessionLocal, Base, get_db)
    __init__.py
```

### 2.1 `app/core/config.py` ← `app/config/env_settings.py`

Move the file contents unchanged (only the module path changes):

```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str

    jwt_secret: str
    jwt_algorithm: str
    jwt_access_token_expire_minutes: int

    algorithm: str
    cipher: str
    hash_length: int
    time_cost: int
    memory_cost: int
    parallelism: int

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()  # type: ignore[call-arg]  # values loaded from env/.env at runtime
```

Update every import (verified current call sites):

- `app/config/database.py`
- `app/models/meta_data_model.py`
- `migrations/env.py`
- `tests/conftest.py`
- `tests/integration/test_mfa_flow.py`

Do **not** leave a compatibility re-export at the old path; delete
`app/config/env_settings.py` once all imports are updated.

- [ ] Move `app/config/env_settings.py` → `app/core/config.py`
- [ ] Update all imports to `from app.core.config import settings`
- [ ] Delete `app/config/env_settings.py`
- [ ] Verify `grep -rn "app\.config\.env_settings" app migrations tests` returns nothing

### 2.2 `app/core/security.py` ← `app/config/auth_security.py`

Move the file unchanged:

```python
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt
from pwdlib import PasswordHash

from app.core.config import settings

password_hash = PasswordHash.recommended()

MFA_CHALLENGE_EXPIRE_MINUTES = 5
AUTH_SCHEME = "bearer"


class TokenType(StrEnum):
    ACCESS = "access"
    MFA_CHALLENGE = "mfa_challenge"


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
            user_id,
            TokenType.ACCESS,
            settings.jwt_access_token_expire_minutes,
        )

    def create_mfa_challenge_token(self, user_id: int) -> str:
        return self._create_token(
            user_id,
            TokenType.MFA_CHALLENGE,
            MFA_CHALLENGE_EXPIRE_MINUTES,
        )

    def _decode_token(self, token: str, expected_type: str) -> str:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])

        if payload.get("type") != expected_type:
            raise jwt.InvalidTokenError("Unexpected token type")

        subject = payload.get("sub")
        if not isinstance(subject, str):
            raise jwt.InvalidTokenError("Missing subject")

        return subject

    def verify_access_token(self, token: str) -> str:
        return self._decode_token(token, TokenType.ACCESS)

    def verify_mfa_challenge_token(self, token: str) -> str:
        return self._decode_token(token, TokenType.MFA_CHALLENGE)


security = SecurityControl()
```

Update imports:

- `app/api/auth_dependencies.py`
- `app/service/auth_service.py`
- `tests/conftest.py`
- `tests/integration/test_mfa_flow.py`

- [ ] Move `app/config/auth_security.py` → `app/core/security.py`
- [ ] Update all imports to `from app.core.security import ...`
- [ ] Delete `app/config/auth_security.py`
- [ ] Verify `grep -rn "app\.config\.auth_security" app migrations tests` returns nothing

### 2.3 `app/core/meta.py` ← helpers from `app/api/auth_dependencies.py`

Move these five helpers out of `app/api/auth_dependencies.py` into `app/core/meta.py`:
`gen_user_meta`, `get_user_meta`, `get_otp_secret`, `generate_totp_uri`, `verify_totp`.

```python
import json

import pyotp

from app.models.meta_data_model import VaultMeta
from app.models.user_model import User


def gen_user_meta() -> bytes:
    meta = VaultMeta()
    data = json.dumps(meta.to_dict(), indent=4).encode("utf-8")
    return data


def get_user_meta(user: User) -> VaultMeta:
    payload = json.loads(user.meta.decode("utf-8"))
    return VaultMeta.from_dict(payload=payload)


def get_otp_secret() -> str:
    return pyotp.random_base32()


def generate_totp_uri(secret: str, email: str) -> dict[str, str]:
    totp = pyotp.TOTP(secret)
    return {
        "totp_uri": totp.provisioning_uri(name=email, issuer_name="VaultAppName"),
        "secret_numbers": totp.now(),
    }


def verify_totp(secret: str) -> pyotp.TOTP:
    return pyotp.TOTP(secret)
```

`app/api/auth_dependencies.py` should keep only dependency wiring/authentication:

- `oauth2_schema`
- `get_user_repository`
- `get_current_user`
- `require_premium`

Remove now-unused imports from it (`json`, `pyotp`, `VaultMeta`/`AccountMeta`).

Update callers:

- `app/service/auth_service.py` → `from app.core.meta import gen_user_meta, generate_totp_uri, get_otp_secret`
- `app/service/vault_service.py` → `from app.core.meta import get_user_meta`
- `tests/unit/test_meta_salt.py` → `from app.core.meta import gen_user_meta`
- `tests/integration/test_meta_salt.py` → `from app.core.meta import get_user_meta`

- [ ] Create `app/core/meta.py` with the five helpers
- [ ] Remove the helpers and unused imports from `app/api/auth_dependencies.py`
- [ ] Update service and test imports to `app.core.meta`
- [ ] Keep `app/config/database.py` in place for now (moving it to `core/database.py` is an optional follow-up; update all imports if done)

---

## 3. Break `service → api` and enforce dependency direction

Current violations:

- `app/service/auth_service.py` imports `gen_user_meta`, `generate_totp_uri`, `get_otp_secret` from `app.api.auth_dependencies`
- `app/service/vault_service.py` imports `get_user_meta` from `app.api.auth_dependencies`
- `app/repository/vault_repository.py` imports `AccountCrypt` from `app.service.cryptography.account_crypt` (repository → service, also backwards)

§2 removes the `service → api` imports. For the repository → service violation, move the low-level cipher helper into `core` so both repository and service depend downward:

```python
# app/core/crypto/__init__.py
```

```python
# app/core/crypto/account_crypt.py  (moved from app/service/cryptography/account_crypt.py)
import secrets

from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305


class AccountCrypt:
    def __init__(self) -> None:
        self.nonce_length = 12

    def encrypt_account(self, plaintext: bytes, master_key: bytes) -> bytes:
        nonce = secrets.token_bytes(self.nonce_length)
        cipher = ChaCha20Poly1305(master_key)
        ciphertext = cipher.encrypt(nonce=nonce, data=plaintext, associated_data=None)
        return nonce + ciphertext

    def decrypt_account(self, master_key: bytes, encrypted: bytes) -> bytes:
        nonce = encrypted[: self.nonce_length]
        cipher = ChaCha20Poly1305(master_key)
        cipher_text = encrypted[self.nonce_length :]
        return cipher.decrypt(nonce=nonce, data=cipher_text, associated_data=None)
```

Then update `app/repository/vault_repository.py` to
`from app.core.crypto.account_crypt import AccountCrypt`. Optionally move the rest of
`app/service/cryptography/` (`master_key.py`, `account_key.py`, `passkey_formatter.py`)
into `app/core/crypto/` as well for consistency; update all imports and Phase 3 test
paths if you do.

Target dependency rules (models/dataclasses may be imported by `core`; `core` must
never import `api`, `service`, or `repository`):

```
api  ──►  service  ──►  repository  ──►  core
             │               │             ▲
             └───────────────┴─────────────┘
```

- `api` may import: `service`, `repository`, `schemas`, `models`, `core`
- `service` may import: `repository`, `schemas`, `models`, `core`
- `repository` may import: `models`, `core`
- `core` may import: `models` only (never `api`, `service`, `repository`)

Add a lightweight regression test so the layering doesn't silently regress:

```python
# tests/unit/test_layering.py
import ast
from pathlib import Path

FORBIDDEN = {
    "app/service": ("app.api",),
    "app/repository": ("app.api", "app.service"),
    "app/core": ("app.api", "app.service", "app.repository"),
}


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
        elif isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
    return modules


def test_layers_do_not_import_upwards() -> None:
    root = Path(__file__).resolve().parents[2] / "app"
    for layer, forbidden in FORBIDDEN.items():
        for path in (root / layer.removeprefix("app/")).rglob("*.py"):
            for module in _imported_modules(path):
                assert not module.startswith(forbidden), (
                    f"{path.relative_to(root)} imports forbidden {module}"
                )
```

- [ ] Remove `service → api` imports (see §2.3)
- [ ] Move `AccountCrypt` to `app/core/crypto/account_crypt.py` and update repository/service imports
- [ ] Optionally move the remaining crypto helpers to `app/core/crypto/`
- [ ] Add `tests/unit/test_layering.py`
- [ ] Verify: `grep -rnE "from app\.api|import app\.api" app/service app/repository app/core` prints nothing

---

## 4. Stub endpoints & route metadata

### 4.1 Finish or hide stub endpoints

`app/api/vault_routes.py` currently exposes two handlers whose bodies are `...`
(`rotate` and `audit_report`). Both return `None`, so calling them either fails
response validation or returns nothing, and they are already in the Phase 2
cleanup list.

Recommended for Phase 2: **hide them** until implemented; the actual rotation
semantics (version bump + re-encryption) and premium audit log belong in a later
feature phase.

Delete these from `app/api/vault_routes.py`:

```python
@router.patch("/{account_alias}", response_model=AccountResponse, status_code=status.HTTP_200_OK)
def rotate(account_alias: str): ...


@router.get("/{account_alias}/audit_report", status_code=status.HTTP_200_OK)
def get_report(
    current_user: Annotated[User, Depends(require_premium)],
    account_alias: str,
    service: Annotated[VaultService, Depends(get_vault_service)],
): ...
```

Also remove:

- `require_premium` from the `vault_routes.py` import (if nothing else uses it)
- the `VaultService.rotate_account` stub in `app/service/vault_service.py`
- keep `require_premium` in `app/api/auth_dependencies.py` only if a future premium route is planned; otherwise delete it too (then remove `UserRole` import if unused)

If you prefer to keep the routes visible instead of hiding them, implement them with
real responses or return `501 Not Implemented` with a real response schema — but do
not leave `...` handler bodies.

- [ ] Remove/hide `rotate` and `audit_report` stub routes (or implement with non-`...` bodies)
- [ ] Remove `VaultService.rotate_account` stub (or implement)
- [ ] Remove unused `require_premium` import/helper as appropriate

### 4.2 `response_model`, `summary`, `status_code` on every route

Current gaps:

- `POST /api/v1/auth/enable-mfa` has no `response_model`, no explicit status code, no return annotation
- `POST /api/v1/auth/verify-totp` has no return annotation
- `GET /api/v1/auth/me` has no return annotation
- `POST /api/v1/vault/{account_alias}/generate` has no return annotation
- No route has `summary`/`description`
- `login`, `view_accounts`, `get_passkey`, `verify-totp`, `get_me`, `enable-mfa` rely on implicit `200`

Add a response schema for MFA enrollment in `app/schemas/auth_schema.py`:

```python
class MFAEnrollmentResponse(BaseModel):
    totp_uri: str
    secret_numbers: str
```

`app/api/auth_routes.py` skeleton:

```python
@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
)
def register(
    data: UserCreate, service: Annotated[AuthService, Depends(get_auth_service)]
) -> UserResponse: ...


@router.post(
    "/login",
    response_model=ResponseToken | MFAChallenge,
    status_code=status.HTTP_200_OK,
    summary="Authenticate and start MFA challenge",
)
def login(...) -> ResponseToken | MFAChallenge: ...


@router.post(
    "/enable-mfa",
    response_model=MFAEnrollmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Enroll the current user in TOTP MFA",
)
def enable_mfa(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> MFAEnrollmentResponse:
    return MFAEnrollmentResponse(**service.enable_mfa(user=current_user))


@router.post(
    "/verify-totp",
    response_model=ResponseToken,
    status_code=status.HTTP_200_OK,
    summary="Verify TOTP code and issue access token",
)
def verify_totp(...) -> ResponseToken: ...


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the authenticated user",
)
def get_me(current_user: Annotated[User, Depends(get_current_user)]) -> UserResponse: ...
```

`app/api/vault_routes.py` skeleton (after removing stubs):

```python
@router.post(
    "",
    response_model=AccountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a vault account",
)
def add_account(...) -> AccountResponse: ...


@router.get(
    "",
    response_model=list[AccountResponse],
    status_code=status.HTTP_200_OK,
    summary="List vault accounts",
)
def view_accounts(...) -> list[AccountResponse]: ...


@router.post(
    "/{account_alias}/generate",
    response_model=PassResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate the password for a vault account",
)
def get_passkey(...) -> PassResponse: ...


@router.delete(
    "/{account_alias}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a vault account",
)
def delete_account(...) -> None: ...
```

Also annotate `AuthService.enable_mfa` as returning `dict[str, str]` (or return
`MFAEnrollmentResponse` directly) so the route typing stays honest under mypy.

Add an OpenAPI regression test, e.g. `tests/unit/test_openapi.py`:

```python
from app.main import app


def test_every_route_has_summary_and_explicit_status() -> None:
    schema = app.openapi()
    paths = schema["paths"]
    assert paths
    for path, methods in paths.items():
        for method, operation in methods.items():
            assert operation.get("summary"), f"{method.upper()} {path} missing summary"
            assert operation["responses"], f"{method.upper()} {path} missing responses"


def test_stub_routes_are_removed() -> None:
    paths = app.openapi()["paths"]
    assert "patch" not in paths.get("/api/v1/vault/{account_alias}", {})
    assert "/api/v1/vault/{account_alias}/audit_report" not in paths
```

(If you implement instead of hide the stubs, replace `test_stub_routes_are_removed`
with behavioural tests for the implemented endpoints.)

- [ ] Add `MFAEnrollmentResponse` schema
- [ ] Add `response_model`, `summary`, and explicit `status_code` to every route
- [ ] Add return type annotations to all route handlers and `AuthService.enable_mfa`
- [ ] Remove stub routes / no `...` route handler bodies
- [ ] Add `tests/unit/test_openapi.py` (or equivalent) and confirm OpenAPI schema has no stub bodies

---

## 5. Remove commented-out blocks / unused deps / leftovers

- `app/service/cryptography/account_key.py` (or its `core/crypto` location):
  remove commented `import threading`, `import pyperclip`, and the trailing
  `# pyperclip.copy(...)` / `# threading.Timer(...)` lines.
- `app/service/cryptography/passkey_formatter.py`: remove the commented-out
  triple-quoted `char_set` block and blank lines inside methods.
- `app/api/vault_routes.py`: already removes commented
  `# from fastapi.security import OAuth2PasswordRequestForm` when editing routes.
- `pyproject.toml`: `pyperclip` is a runtime dependency but is only referenced in
  comments; remove it after deleting those comments, then refresh the lockfile:

```bash
uv lock
uv sync
```

- Check for any remaining stale/unused code with:

```bash
grep -rnE "#\s*(import|from)\s|pyperclip|threading" app
```

- [ ] Remove commented blocks in `account_key.py` and `passkey_formatter.py`
- [ ] Remove commented import in `vault_routes.py`
- [ ] Remove unused `pyperclip` dependency from `pyproject.toml`, run `uv lock` + `uv sync`
- [ ] Confirm `grep` above returns no matches (outside legitimate comments)

---

## Open design decisions (note for later, not blockers)

- **MFA enrollment deadlock:** `login()` returns `403 MFA enrollment required` when
  `totp_secret` is missing, while `/enable-mfa` requires an access token. Decide the
  enrollment contract before shipping (see PHASE_1 §2.3).
- **`master_password` via `Form` on `GET /api/v1/vault`:** FastAPI maps it to a query
  parameter; revisit API design (header/body) in a later API phase. Do not change it
  silently in Phase 2; existing tests use `params=`.
- **`rotate` / `audit_report`:** implement rotation version bump + re-encryption and
  premium audit logging as a dedicated feature change after Phase 2.

---

## Verification commands

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest

# layering checks
grep -rnE "from app\.api|import app\.api" app/service app/repository app/core
grep -rn "app\.config\.env_settings\|app\.config\.auth_security\|app\.config\.vault_meta" app migrations tests

# no schema drift (Phase 2 makes no model changes)
uv run alembic check
```

---

## Gate — Phase 2 is done when

- [ ] `app/core/` exists with `config.py`, `security.py`, `meta.py`; old modules removed and all imports updated
- [ ] No `service` imports from `api`; repository no longer imports `service`
- [ ] Dependency layering test (`tests/unit/test_layering.py`) passes
- [ ] Dead code deleted: `app/config/vault_meta.py`, `app/service/cryptography/meta_crypt.py`, empty `app/tests/`
- [ ] Duplicate `AccountMeta` resolved (`VaultMeta` for user vault metadata, `AccountMeta` for per-account data)
- [ ] Stub endpoints hidden/removed or implemented; no `...` route bodies remain
- [ ] Every route has `response_model` (where applicable), `summary`, and explicit `status_code`
- [ ] Commented-out blocks removed; `pyperclip` dependency removed and lockfile synced
- [ ] `mypy app` passes
- [ ] `ruff check`, `ruff format --check`, and `pytest` all green (Phase 1 tests still pass)
- [ ] `uv run alembic check` reports no drift (no new migration required)
- [ ] `docs/ROADMAP.md` progress updated and phase committed
