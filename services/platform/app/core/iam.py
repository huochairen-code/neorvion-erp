from functools import lru_cache
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from neorvion_security import JwtVerifier, LocalJwtSigner

from app.core.config import settings


def _load_public_keys() -> dict:
    keys: dict = {}
    if settings.iam_jwt_public_key_path:
        pem = Path(settings.iam_jwt_public_key_path).read_bytes()
        keys[settings.iam_jwt_key_id] = serialization.load_pem_public_key(pem)
    return keys


@lru_cache
def jwt_verifier() -> JwtVerifier:
    static = _load_public_keys()
    return JwtVerifier(
        issuer=settings.iam_jwt_issuer,
        audience=settings.iam_jwt_audience,
        jwks_url=settings.iam_jwks_url.strip() or None,
        static_keys=static or None,
    )


@lru_cache
def test_signer() -> LocalJwtSigner:
    if not settings.iam_jwt_private_key_path:
        raise RuntimeError("未配置测试用 JWT 私钥")
    pem = Path(settings.iam_jwt_private_key_path).read_bytes()
    return LocalJwtSigner(
        private_pem=pem,
        kid=settings.iam_jwt_key_id,
        issuer=settings.iam_jwt_issuer,
        audiences=[settings.iam_jwt_audience],
    )
