"""Clerk session verification and trusted staff identity lookup."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
import jwt
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import AdminUser

_jwks_cache: dict[str, Any] | None = None
_jwks_expires_at = 0.0
_jwks_lock = asyncio.Lock()
_http_timeout = httpx.Timeout(10.0, connect=5.0)


def clerk_is_enabled() -> bool:
    return bool(settings.clerk_issuer and settings.clerk_jwks_url)


async def get_clerk_admin(token: str, session: AsyncSession) -> AdminUser:
    claims = await _verify_session_token(token)
    clerk_user_id = claims.get("sub")
    if not isinstance(clerk_user_id, str) or not clerk_user_id:
        raise _unauthorized()

    user = await session.scalar(
        select(AdminUser).where(AdminUser.clerk_user_id == clerk_user_id)
    )
    if user is None:
        clerk_user = await _get_clerk_user(clerk_user_id)
        email = _verified_primary_email(clerk_user)
        if email is None:
            raise _unauthorized()
        user = await session.scalar(
            select(AdminUser).where(AdminUser.email == email.casefold())
        )
        if user is None:
            raise _unauthorized()
        user.clerk_user_id = clerk_user_id
        await session.commit()
        await session.refresh(user)

    return user


async def send_clerk_invitation(email: str, redirect_url: str) -> None:
    if not settings.clerk_secret_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk invitations are not configured",
        )
    try:
        async with httpx.AsyncClient(timeout=_http_timeout) as client:
            response = await client.post(
                "https://api.clerk.com/v1/invitations",
                headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
                json={"email_address": email, "redirect_url": redirect_url},
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        # Clerk's response may contain provider internals; keep the client error
        # useful without returning the raw response or secret-bearing headers.
        if exc.response.status_code in {409, 422}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email already has a Clerk account or pending invitation",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Clerk invitation request failed (HTTP {exc.response.status_code})",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not connect to Clerk to send the invitation",
        ) from exc


async def _verify_session_token(token: str) -> dict[str, Any]:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise _unauthorized() from None
    if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
        raise _unauthorized()

    jwks = await _get_jwks()
    jwk = next((item for item in jwks.get("keys", []) if item.get("kid") == header["kid"]), None)
    if jwk is None:
        # A Clerk signing-key rotation may have happened since the cached fetch.
        jwks = await _get_jwks(force_refresh=True)
        jwk = next(
            (item for item in jwks.get("keys", []) if item.get("kid") == header["kid"]),
            None,
        )
    if jwk is None:
        raise _unauthorized()

    try:
        claims = jwt.decode(
            token,
            jwt.PyJWK.from_dict(jwk).key,
            algorithms=["RS256"],
            issuer=settings.clerk_issuer,
            audience=settings.clerk_jwt_audience or None,
            options={"verify_aud": bool(settings.clerk_jwt_audience)},
            leeway=30,
        )
    except jwt.PyJWTError:
        raise _unauthorized() from None

    allowed_origins = {
        origin.strip().rstrip("/")
        for origin in settings.frontend_origins.split(",")
        if origin.strip()
    }
    authorized_party = claims.get("azp")
    if (
        allowed_origins
        and (
            not isinstance(authorized_party, str)
            or authorized_party.rstrip("/") not in allowed_origins
        )
    ):
        raise _unauthorized()
    return claims


async def _get_jwks(*, force_refresh: bool = False) -> dict[str, Any]:
    global _jwks_cache, _jwks_expires_at
    if not force_refresh and _jwks_cache is not None and time.monotonic() < _jwks_expires_at:
        return _jwks_cache
    async with _jwks_lock:
        if not force_refresh and _jwks_cache is not None and time.monotonic() < _jwks_expires_at:
            return _jwks_cache
        try:
            async with httpx.AsyncClient(timeout=_http_timeout) as client:
                response = await client.get(settings.clerk_jwks_url)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not verify the Clerk session right now",
            ) from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Clerk returned an invalid signing-key set",
            )
        _jwks_cache = payload
        _jwks_expires_at = time.monotonic() + 3600
        return payload


async def _get_clerk_user(clerk_user_id: str) -> dict[str, Any]:
    if not settings.clerk_secret_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk user lookup is not configured",
        )
    try:
        async with httpx.AsyncClient(timeout=_http_timeout) as client:
            response = await client.get(
                f"https://api.clerk.com/v1/users/{clerk_user_id}",
                headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
            )
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not resolve the Clerk user identity",
        ) from exc
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk returned an invalid user profile",
        )
    return payload


def _verified_primary_email(user: dict[str, Any]) -> str | None:
    addresses = user.get("email_addresses")
    primary_id = user.get("primary_email_address_id")
    if not isinstance(addresses, list) or not isinstance(primary_id, str):
        return None
    for address in addresses:
        if not isinstance(address, dict):
            continue
        verification = address.get("verification")
        if (
            address.get("id") == primary_id
            and isinstance(verification, dict)
            and verification.get("status") == "verified"
        ):
            email = address.get("email_address")
            return email if isinstance(email, str) else None
    return None


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired Clerk session",
        headers={"WWW-Authenticate": "Bearer"},
    )
