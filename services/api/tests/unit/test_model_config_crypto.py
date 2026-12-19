"""模型 API Key 应用层加密与 Outbox 安全目标解析单元测试。"""

import importlib.util
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from api.rag.model_config import decrypt_api_key, encrypt_api_key


def _load_drain_module():
    script_path = Path(__file__).resolve().parents[4] / "scripts" / "drain-authz-outbox.py"
    spec = importlib.util.spec_from_file_location("drain_authz_outbox", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_api_key_encrypt_decrypt_with_fernet_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_CONFIG_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    cipher = encrypt_api_key("sk-test-secret-123456")
    assert cipher.startswith("enc:v1:")
    assert "sk-test-secret-123456" not in cipher
    # 已加密值不得二次加密
    assert encrypt_api_key(cipher) == cipher
    assert decrypt_api_key(cipher) == "sk-test-secret-123456"


def test_api_key_encrypt_decrypt_with_passphrase(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_CONFIG_ENCRYPTION_KEY", "my-prod-passphrase-for-kms")
    cipher = encrypt_api_key("sk-passphrase-999")
    assert cipher.startswith("enc:v1:")
    assert decrypt_api_key(cipher) == "sk-passphrase-999"


def test_api_key_legacy_plaintext_and_missing_key_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MODEL_CONFIG_ENCRYPTION_KEY", raising=False)
    assert decrypt_api_key("legacy-plain-key") == "legacy-plain-key"
    assert encrypt_api_key("dev-plain-key") == "dev-plain-key"
    with pytest.raises(ValueError, match="MODEL_CONFIG_ENCRYPTION_KEY is required"):
        decrypt_api_key("enc:v1:someciphertext")


def test_outbox_resolve_sync_target_skips_stale_or_deleted() -> None:
    mod = _load_drain_module()
    assert mod.resolve_sync_target(None) is None
    assert mod.resolve_sync_target({"status": "deleted", "project_id": "p1", "folder_id": None}) is None
    assert mod.resolve_sync_target({"status": "active", "project_id": "", "folder_id": None}) is None
    assert mod.resolve_sync_target({"status": "active", "project_id": "p_new", "folder_id": "f_new"}) == (
        "p_new",
        "f_new",
    )
    assert mod.resolve_sync_target({"status": "active", "project_id": "p_new", "folder_id": None}) == (
        "p_new",
        None,
    )
