import json

from app.api.auth_dependencies import gen_user_meta
from app.config.vault_meta import VaultMeta
from app.models.meta_data_model import AccountMeta


def test_fresh_account_meta_instances_have_distinct_salts() -> None:
    first = AccountMeta()
    second = AccountMeta()

    assert first.salt != second.salt


def test_account_meta_round_trip_preserves_salt() -> None:
    original = AccountMeta()

    restored = AccountMeta.from_dict(original.to_dict())

    assert restored.salt == original.salt
    assert restored == original


def test_gen_user_meta_produces_distinct_salts() -> None:
    first = json.loads(gen_user_meta().decode("utf-8"))
    second = json.loads(gen_user_meta().decode("utf-8"))

    assert first["salt"] != second["salt"]
    assert AccountMeta.from_dict(first).to_dict() == first


def test_fresh_vault_meta_instances_have_distinct_salts() -> None:
    assert VaultMeta().salt != VaultMeta().salt
