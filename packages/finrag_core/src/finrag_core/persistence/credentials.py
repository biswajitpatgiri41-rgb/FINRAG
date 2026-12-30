import hashlib
import hmac
import re

from pydantic import SecretStr

_SHA256_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def hash_mcp_access_credential(credential: SecretStr) -> str:
    value = credential.get_secret_value()
    if len(value) < 32:
        raise ValueError("MCP access credentials must contain at least 32 characters")
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def verify_mcp_access_credential(credential: SecretStr, credential_hash: str) -> bool:
    if _SHA256_DIGEST.fullmatch(credential_hash) is None:
        raise ValueError("credential_hash must be a SHA-256 hex digest")
    return hmac.compare_digest(hash_mcp_access_credential(credential), credential_hash)


def is_sha256_digest(value: str) -> bool:
    return _SHA256_DIGEST.fullmatch(value) is not None
