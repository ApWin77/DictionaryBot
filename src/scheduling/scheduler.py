from __future__ import annotations

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from aiogram import Bot

from src.db.repository import Repository
from src.services.digest import run_digest_check


def create_scheduler(bot: Bot, repo: Repository) -> AsyncIOScheduler:
    """Create and configure the APScheduler with the hourly digest job."""
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        run_digest_check,
        "cron",
        minute=0,
        kwargs={"bot": bot, "repo": repo},
        id="digest_check",
        replace_existing=True,
    )
    return scheduler
