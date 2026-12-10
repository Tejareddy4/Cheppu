"""Admin access: Neon Auth (Managed Better Auth) JWTs, verified against its JWKS (EdDSA), plus an email allowlist."""
import logging
import time
from urllib.parse import urlparse

import httpx
import jwt
from fastapi import Header, HTTPException

from app import config

_jwks: dict = {"at": 0.0, "keys": {}}


def _origin() -> str:
    u = urlparse(config.NEON_AUTH_URL)
    return f"{u.scheme}://{u.netloc}"  # Neon Auth sets iss and aud to the origin of the auth URL


def _key(kid: str):
    if kid not in _jwks["keys"] or time.time() - _jwks["at"] > 600:
        r = httpx.get(f"{config.NEON_AUTH_URL}/.well-known/jwks.json", timeout=10)
        r.raise_for_status()
        _jwks["keys"] = {k["kid"]: jwt.PyJWK(k).key for k in r.json()["keys"]}
        _jwks["at"] = time.time()
    if kid not in _jwks["keys"]:
        raise jwt.InvalidTokenError("unknown signing key")
    return _jwks["keys"][kid]


def verify(token: str) -> dict:
    kid = jwt.get_unverified_header(token).get("kid", "")
    # leeway: Neon Auth's clock can run ahead of this machine's; without it a fresh token fails "not yet valid (iat)".
    return jwt.decode(token, _key(kid), algorithms=["EdDSA"], issuer=_origin(), audience=_origin(), leeway=60)


def require_admin(authorization: str | None = Header(default=None)) -> dict:
    """FastAPI dependency: 503 when auth is not configured, 401 for a bad token, 403 for a user who is not an admin."""
    if not (config.NEON_AUTH_URL and config.ADMIN_EMAILS):
        raise HTTPException(503, "Admin login is not configured: set NEON_AUTH_URL and ADMIN_EMAILS")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "sign in required")
    try:
        claims = verify(authorization[7:].strip())
    except (jwt.PyJWTError, httpx.HTTPError) as e:
        raise HTTPException(401, f"invalid session: {e}") from e
    email = str(claims.get("email", "")).lower()
    # Unverified emails could be anyone's address, so the allowlist only counts verified ones.
    if email not in config.ADMIN_EMAILS or not claims.get("emailVerified"):
        raise HTTPException(403, "this account is not an admin")
    return claims


def ensure_super_admin() -> None:
    """Create the super admin in Neon Auth if missing, and keep its email verified so it can always sign in."""
    from app.services import store

    email, password = config.SUPER_ADMIN_EMAIL, config.SUPER_ADMIN_PASSWORD
    if not (email and password and config.NEON_AUTH_URL and store.PG):
        return
    try:
        # Fails harmlessly when the account already exists. Neon Auth accepts localhost origins (allow_localhost).
        httpx.post(f"{config.NEON_AUTH_URL}/sign-up/email", json={"email": email, "password": password, "name": "Super admin"},
                   headers={"Origin": "http://localhost"}, timeout=15)
        store._run('UPDATE neon_auth."user" SET "emailVerified"=true, banned=false WHERE lower(email)=?', (email,))
    except Exception as e:  # never block startup on this
        logging.getLogger("cheppu.auth").warning("super admin setup failed: %s", e)
