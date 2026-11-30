import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

POOL, CLIENT, REGION = "us-east-1_abc", "client", "us-east-1"
ISS = f"https://cognito-idp.{REGION}.amazonaws.com/{POOL}"


@pytest.fixture(scope="session")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def jwks(rsa_key):
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(rsa_key.public_key()))
    return {"keys": [{**jwk, "kid": "k1", "alg": "RS256", "use": "sig"}]}


@pytest.fixture
def make_token(rsa_key):
    def make(sub="frank", groups=None, **over):
        claims = {"sub": sub, "iss": ISS, "client_id": CLIENT, "token_use": "access",
                  "exp": int(time.time()) + 3600, "cognito:groups": groups or [], **over}
        return jwt.encode(claims, rsa_key, algorithm="RS256", headers={"kid": "k1"})
    return make
