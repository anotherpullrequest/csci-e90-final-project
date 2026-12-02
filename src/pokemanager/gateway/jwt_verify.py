"""Verify Cognito access tokens (signature, issuer, token_use, client id, expiry)."""
import json
import urllib.request
from functools import lru_cache

import jwt


@lru_cache(maxsize=4)
def _fetch_jwks(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as r:  # noqa: S310 - fixed https Cognito URL
        return json.loads(r.read())


def verify_access_token(token: str, *, region: str, user_pool_id: str, client_id: str, jwks: dict | None = None) -> dict:
    iss = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}"
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        keys = (jwks or _fetch_jwks(f"{iss}/.well-known/jwks.json"))["keys"]
        jwk = next(k for k in keys if k.get("kid") == kid)
        key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk))
        claims = jwt.decode(token, key, algorithms=["RS256"], issuer=iss, options={"verify_aud": False})
    except Exception as e:  # noqa: BLE001
        raise PermissionError(f"invalid token: {type(e).__name__}") from e
    if claims.get("token_use") != "access" or claims.get("client_id") != client_id:
        raise PermissionError("wrong token type or client")
    return claims


def verify_id_token(token: str, *, region: str, user_pool_id: str, client_id: str, jwks: dict | None = None) -> dict:
    """Verify a Cognito ID token: signature, issuer, audience (our client), expiry and token_use=id."""
    iss = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}"
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        keys = (jwks or _fetch_jwks(f"{iss}/.well-known/jwks.json"))["keys"]
        jwk = next(k for k in keys if k.get("kid") == kid)
        key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk))
        claims = jwt.decode(token, key, algorithms=["RS256"], issuer=iss, audience=client_id)
    except Exception as e:  # noqa: BLE001
        raise PermissionError(f"invalid token: {type(e).__name__}") from e
    if claims.get("token_use") != "id":
        raise PermissionError("wrong token type")
    return claims


def role_from_claims(claims: dict) -> str:
    return "admin" if "admin" in (claims.get("cognito:groups") or []) else "collector"
