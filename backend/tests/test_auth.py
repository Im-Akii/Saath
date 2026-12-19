import time
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app import auth
from app.config import get_settings

from .conftest import make_token


def test_valid_token_returns_subject():
    user_id = uuid4()
    assert auth.verify_token(make_token(user_id)) == user_id


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": int(time.time()) - 60},
        {"aud": "anon"},
        {"iss": "http://other-project.test/auth/v1"},
        {"role": "anon"},
        {"role": "service_role"},
        {"sub": "not-a-uuid"},
    ],
)
def test_bad_claims_rejected(claims):
    with pytest.raises(jwt.PyJWTError):
        auth.verify_token(make_token(uuid4(), **claims))


def test_wrong_key_unsigned_and_unconfigured_hs256_rejected():
    for token in (
        make_token(uuid4(), key=ec.generate_private_key(ec.SECP256R1())),
        make_token(uuid4(), key="", alg="none"),
        make_token(uuid4(), key="x" * 40, alg="HS256"),
        "garbage",
    ):
        with pytest.raises(jwt.PyJWTError):
            auth.verify_token(token)


def test_legacy_hs256_accepted_only_with_configured_secret(monkeypatch):
    monkeypatch.setattr(get_settings(), "supabase_jwt_secret", "s" * 40)
    user_id = uuid4()
    assert auth.verify_token(make_token(user_id, key="s" * 40, alg="HS256")) == user_id
    with pytest.raises(jwt.PyJWTError):
        auth.verify_token(make_token(user_id, key="x" * 40, alg="HS256"))


@pytest.mark.parametrize(
    "path",
    ["recipients", "overview"]
    + [f"recipients/{uuid4()}/{page}" for page in ("medicines", "appointments", "today")],
)
def test_every_endpoint_requires_a_token(api, path):
    assert api.get(f"/api/{path}").status_code == 401
    bad = {"Authorization": "Bearer garbage"}
    assert api.get(f"/api/{path}", headers=bad).status_code == 401


def test_unreachable_key_server_is_503_not_401(api, monkeypatch):
    def fail(_):
        raise jwt.PyJWKClientConnectionError("down")

    client = type("Client", (), {"get_signing_key_from_jwt": staticmethod(fail)})
    monkeypatch.setattr(auth, "get_jwks_client", lambda: client)
    headers = {"Authorization": f"Bearer {make_token(uuid4())}"}
    assert api.get("/api/overview", headers=headers).status_code == 503
