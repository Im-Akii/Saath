"""Verifies Supabase access tokens. The caregiver's identity comes only from here."""

from functools import lru_cache
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings

ASYMMETRIC_ALGORITHMS = ("ES256", "RS256")
bearer = HTTPBearer(auto_error=False)


@lru_cache
def get_jwks_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(get_settings().jwks_url, cache_keys=True, timeout=5)


def verify_token(token: str) -> UUID:
    """Return the caregiver's user ID, or raise jwt.PyJWTError."""
    settings = get_settings()
    algorithm = jwt.get_unverified_header(token).get("alg")

    # The key type is chosen per algorithm, so a public key can never be used as an HMAC secret.
    key: object
    if algorithm in ASYMMETRIC_ALGORITHMS:
        key = get_jwks_client().get_signing_key_from_jwt(token).key
    elif algorithm == "HS256" and settings.supabase_jwt_secret:
        key = settings.supabase_jwt_secret
    else:
        raise jwt.InvalidAlgorithmError("Unsupported signing algorithm")

    claims = jwt.decode(
        token,
        key,
        algorithms=[algorithm],
        audience="authenticated",
        issuer=settings.issuer,
        options={"require": ["exp", "sub", "aud", "iss"]},
        leeway=10,
    )
    if claims.get("role") != "authenticated":
        raise jwt.InvalidTokenError("Not a signed-in user token")
    try:
        return UUID(claims["sub"])
    except ValueError as error:
        raise jwt.InvalidTokenError("Invalid subject") from error


def current_caregiver(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UUID:
    unauthorised = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Please sign in again.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorised
    try:
        return verify_token(credentials.credentials)
    except jwt.PyJWKClientConnectionError as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Sign-in could not be checked. Try again shortly."
        ) from error
    except jwt.PyJWTError as error:
        raise unauthorised from error


CaregiverId = Annotated[UUID, Depends(current_caregiver)]
