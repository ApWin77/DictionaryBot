from __future__ import annotations

from datetime import datetime, UTC
from zoneinfo import ZoneInfo

import structlog
from aiogram import Bot
from aiogram.types import BufferedInputFile

from src.db.repository import Repository, User
from src.services.pdf import generate_pdf

log = structlog.get_logger()


def _is_user_at_22(user_tz: str, now_utc: datetime) -> bool:
    user_local = now_utc.astimezone(ZoneInfo(user_tz))
    return user_local.hour == 22


def _user_local_date_str(user_tz: str, now_utc: datetime) -> str:
    return now_utc.astimezone(ZoneInfo(user_tz)).date().isoformat()


async def users_due_for_digest(
    repo: Repository, now_utc: datetime
) -> list[tuple[User, str]]:
    """Return list of (user, local_date) pairs due for digest right now."""
    users = await repo.list_all_users()
    due: list[tuple[User, str]] = []

    for u in users:
        if not _is_user_at_22(u.timezone, now_utc):
            continue

        local_date = _user_local_date_str(u.timezone, now_utc)

        if await repo.digest_already_sent(u.telegram_id, local_date):
            continue

        if not await repo.has_lookups(u.telegram_id, local_date):
            await repo.mark_digest_sent(u.telegram_id, local_date)
            log.info("digest.skipped_empty", telegram_id=u.telegram_id, date=local_date)
            continue

        due.append((u, local_date))

    return due


async def send_digest(bot: Bot, repo: Repository, user: User, local_date: str) -> None:
    """Generate and send the daily digest PDF for a single user."""
    lookups = await repo.get_lookups_for_date(user.telegram_id, local_date)
    if not lookups:
        await repo.mark_digest_sent(user.telegram_id, local_date)
        return

    try:
        pdf_bytes = generate_pdf(lookups, local_date)
    except Exception:
        log.exception("digest.pdf_failed", telegram_id=user.telegram_id, date=local_date)
        # Plain-text fallback
        lines = []
        for lk in lookups:
            lines.append(f"{lk.word}: {lk.meaning}")
        fallback = "\n\n".join(lines)
        await bot.send_message(
            chat_id=user.chat_id,
            text=f"Today's words ({local_date}):\n\n{fallback}",
        )
        await repo.mark_digest_sent(user.telegram_id, local_date)
        return

    filename = f"vocab-{local_date}.pdf"
    doc = BufferedInputFile(pdf_bytes, filename=filename)
    await bot.send_document(
        chat_id=user.chat_id,
        document=doc,
        caption=f"Your words for {local_date}",
    )
    await repo.mark_digest_sent(user.telegram_id, local_date)
    log.info("digest.sent", telegram_id=user.telegram_id, date=local_date, count=len(lookups))


async def run_digest_check(bot: Bot, repo: Repository) -> None:
    """Hourly job: find users due for digest and send PDFs."""
    now_utc = datetime.now(UTC)
    due = await users_due_for_digest(repo, now_utc)

    for user, local_date in due:
        log.info("digest.user_due", telegram_id=user.telegram_id, date=local_date)
        try:
            await send_digest(bot, repo, user, local_date)
        except Exception:
            log.exception("digest.failed", telegram_id=user.telegram_id, date=local_date)
