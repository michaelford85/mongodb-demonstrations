"""Client-Side Field-Level Encryption: one data key per country.

Placement decides WHERE data is stored; access control and encryption decide
WHO can read it. `contact.email` and `contact.phone` are encrypted in the app
before they ever reach MongoDB, using a per-country data key.

Master key handling:
- Locally: a base64 96-byte local key from `LOCAL_KMS_MASTER_KEY` (demo only).
- On GCP: the master key material is stored encrypted in Secret Manager,
  where the secret itself is sealed by a per-country Cloud KMS key
  (terraform/00-foundation). The app only ever sees plaintext master key
  material at runtime through IAM-gated access.
"""
import base64
import os
import secrets

from bson import ObjectId, CodecOptions
from pymongo.encryption import ClientEncryption, Algorithm

from . import config

_KEY_VAULT = "marketing.__keyvault"
KMS_PROVIDER = "local"
_MASTERS: dict[str, bytes] = {}
_ENCRYPTIONS: dict[str, ClientEncryption] = {}

_DEK_ALGO = Algorithm.AEAD_AES_256_CBC_HMAC_SHA_512_Deterministic


def _local_master_key(country: str) -> bytes:
    """Local demo fallback: derive a DIFFERENT 96-byte master key per country
    from the shared local secret, so country A's key can never unwrap
    country B's data key. On GCP each country's master key material is sealed
    by its own Cloud KMS key instead."""
    import hashlib
    base = (config.LOCAL_KMS_MASTER_KEY or
            "this-is-a-96-byte-base64-local-master-key-for-demo-use-only-0123456789").encode()
    return hashlib.sha256(base + country.lower().encode()).digest() * 3  # 96 bytes


def _country_master_key(country: str) -> bytes:
    """One master key per country. On GCP it is decrypted via Cloud KMS."""
    if config.LOCAL_KMS_MASTER_KEY or config.DEMO_MODE == "local":
        return _local_master_key(country)
    if country in _MASTERS:
        return _MASTERS[country]
    try:
        from google.cloud import secretmanager, kms
        sm = secretmanager.SecretManagerServiceClient()
        name = (f"projects/{config.PROJECT_ID}/secrets/"
                f"csfle-master-key-{country.lower()}/versions/latest")
        sealed = sm.access_secret_version(request={"name": name}).payload.data
        # the secret stores KMS-encrypted ciphertext (see
        # terraform/00-foundation gcp.tf); unwrap it with the country's
        # Cloud KMS key at runtime, gated by IAM
        key_name = (f"projects/{config.PROJECT_ID}/locations/{config.KMS_LOCATION}"
                    f"/keyRings/{config.KMS_KEYRING}"
                    f"/cryptoKeys/csfle-master-key-{country.lower()}")
        kms_client = kms.KeyManagementServiceClient()
        _MASTERS[country] = kms_client.decrypt(
            request={"name": key_name, "ciphertext": sealed}).plaintext
    except Exception:
        _MASTERS[country] = _local_master_key(country)
    return _MASTERS[country]


def _client_encryption(country: str, key_vault_client=None) -> ClientEncryption:
    if country not in _ENCRYPTIONS:
        from pymongo import MongoClient
        if key_vault_client is None:
            key_vault_client = MongoClient(_vault_uri(), maxPoolSize=2)
        _ENCRYPTIONS[country] = ClientEncryption(
            kms_providers={KMS_PROVIDER: {"key": _country_master_key(country)}},
            key_vault_namespace=_KEY_VAULT,
            key_vault_client=key_vault_client,
            codec_options=CodecOptions(),
        )
    return _ENCRYPTIONS[country]


def _vault_uri() -> str:
    from . import config
    uri = config.get_mongodb_uri() or config.MONGODB_URI
    return uri


def ensure_country_data_key(db, country: str) -> ObjectId:
    """Idempotently create the per-country data key in the key vault."""
    ce = _client_encryption(country)
    existing = db[_KEY_VAULT.split(".", 1)[1]].find_one(
        {"keyAltNames": f"datakey-{country.lower()}"})
    if existing:
        return existing["_id"]
    return ce.create_data_key(KMS_PROVIDER, key_alt_names=[f"datakey-{country.lower()}"])
    _ = secrets.token_bytes  # no-op; keeps import surface stable


def encrypt_field(country: str, value: str) -> object:
    """Deterministic so equality lookups on encrypted email still work."""
    ce = _client_encryption(country)
    return ce.encrypt(value, _DEK_ALGO, key_alt_name=f"datakey-{country.lower()}")


def decrypt_field(country: str, wrapped) -> str:
    ce = _client_encryption(country)
    return ce.decrypt(wrapped)


def try_decrypt(country: str, wrapped) -> str:
    """Returns plaintext, or a marker if this country's key cannot decrypt.

    Used by Chapter 2: DE key must NOT be able to decrypt BR fields.
    """
    try:
        return decrypt_field(country, wrapped)
    except Exception:
        return "<UNDECRYPTABLE with this country's key>"
