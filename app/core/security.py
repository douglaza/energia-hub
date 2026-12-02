import re
from datetime import datetime, timedelta, timezone
from pwdlib import PasswordHash

password_hash = PasswordHash.recommended()
_dummy_password_hash: str | None = None


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("A senha deve conter pelo menos 12 caracteres.")
    if len(password) > 128:
        raise ValueError("A senha deve conter no máximo 128 caracteres.")
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str | None) -> bool:
    global _dummy_password_hash
    if hashed_password is None:
        if _dummy_password_hash is None:
            _dummy_password_hash = password_hash.hash("invalid-login-placeholder")
        hashed_password = _dummy_password_hash
    return password_hash.verify(password, hashed_password)


def validate_jwt_secret(secret: str | None) -> str:
    if secret is None or len(secret) < 32 or secret.startswith(("replace-", "change-me")):
        raise RuntimeError(
            "Configure JWT_SECRET_KEY com um segredo aleatório de pelo menos 32 caracteres."
        )
    return secret


def normalize_username(username: str) -> str:
    normalized = username.strip().lower()
    if not re.fullmatch(r"[a-z0-9._@+-]{3,120}", normalized):
        raise ValueError("O usuário deve ter de 3 a 120 caracteres válidos.")
    return normalized


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
