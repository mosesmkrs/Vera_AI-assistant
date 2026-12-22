"""Provision the initial Vera administrator from backend/.env for Clerk sign-in."""

import asyncio
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.db.models import AdminUser


async def bootstrap_initial_admin() -> None:
    email = settings.initial_admin_email.strip().casefold()
    name = settings.initial_admin_name.strip() or "Vera Administrator"
    if not email or "@" not in email:
        raise ValueError("Set INITIAL_ADMIN_EMAIL to the Clerk user's verified email in backend/.env.")

    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            user = await session.scalar(select(AdminUser).where(AdminUser.email == email))
            if user is None:
                session.add(AdminUser(name=name, email=email, role="admin"))
                action = "created"
            else:
                user.role = "admin"
                action = "confirmed as admin"
            await session.commit()
            print(f"Initial administrator {action}: {email}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(bootstrap_initial_admin())
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
