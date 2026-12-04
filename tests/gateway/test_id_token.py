import time

import jwt
import pytest

from pokemanager.gateway.jwt_verify import verify_id_token

from .conftest import CLIENT, ISS, POOL, REGION


def _tok(rsa_key, **over):
    claims = {"sub": "frank", "iss": ISS, "aud": CLIENT, "token_use": "id", "exp": int(time.time()) + 3600,
              "role": "admin", **over}
    return jwt.encode(claims, rsa_key, algorithm="RS256", headers={"kid": "k1"})


def verify(tok, jwks):
    return verify_id_token(tok, region=REGION, user_pool_id=POOL, client_id=CLIENT, jwks=jwks)


def test_verify_id_token_ok(rsa_key, jwks):
    assert verify(_tok(rsa_key), jwks)["role"] == "admin"


@pytest.mark.parametrize("over", [{"token_use": "access"}, {"aud": "other"}, {"iss": "https://evil"},
                                  {"exp": 1}])
def test_verify_id_token_rejects(rsa_key, jwks, over):
    with pytest.raises(PermissionError):
        verify(_tok(rsa_key, **over), jwks)
