"""Email owners of active documents that are due for freshness review.

Schedule this command daily with Windows Task Scheduler or cron. Each document
is emailed once per review cycle; reviewing it resets the reminder marker.
"""

import argparse
import asyncio
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.db.models import AdminUser, Document
from app.notifications.email import EmailError, send_document_review_reminder_email


async def send_reminders(*, dry_run: bool = False) -> int:
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    sent = 0
    failed = 0
    try:
        async with session_factory() as session:
            cutoff = date.today() + timedelta(days=settings.document_review_reminder_days)
            reminder_cutoff = datetime.now(UTC) - timedelta(
                days=settings.document_review_reminder_repeat_days
            )
            rows = (
                await session.execute(
                    select(Document, AdminUser)
                    .join(AdminUser, AdminUser.id == Document.authored_by)
                    .where(
                        Document.status == "active",
                        Document.review_due_date <= cutoff,
                        or_(Document.expiry_date.is_(None), Document.expiry_date >= date.today()),
                        or_(
                            Document.review_reminder_sent_at.is_(None),
                            Document.review_reminder_sent_at <= reminder_cutoff,
                        ),
                    )
                    .order_by(Document.review_due_date, Document.title)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for document, owner in rows:
                print(
                    f"{document.review_due_date} | {owner.email} | {document.title}"
                )
                if dry_run:
                    continue
                try:
                    await send_document_review_reminder_email(
                        owner.email,
                        document.title,
                        document.review_due_date.isoformat(),
                    )
                except EmailError as exc:
                    failed += 1
                    print(f"Reminder failed for document {document.id}: {exc}")
                    continue
                document.review_reminder_sent_at = datetime.now(UTC)
                sent += 1
            if not dry_run and sent:
                await session.commit()
            print(
                f"Review reminders: {len(rows)} due; {sent} sent; {failed} failed."
                if not dry_run
                else f"Dry run: {len(rows)} review reminders would be sent."
            )
            return 1 if failed else 0
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List upcoming/overdue review reminders without sending email.",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(send_reminders(dry_run=args.dry_run)))


if __name__ == "__main__":
    main()
