from __future__ import annotations

import asyncio
import logging

import structlog
from aiogram import Bot, Dispatcher

from src.config import settings
from src.db.repository import Repository
from src.services.llm import LLMService
from src.bot.handlers import router
from src.scheduling.scheduler import create_scheduler


def setup_logging() -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer()
            if settings.log_level == "DEBUG"
            else structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelName(settings.log_level)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


async def main() -> None:
    setup_logging()
    log = structlog.get_logger()

    repo = Repository(settings.database_path)
    await repo.connect()
    log.info("db.connected", path=settings.database_path)

    llm = LLMService()

    bot = Bot(token=settings.bot_token)
    # Store services on the bot so handlers can access them
    bot["repo"] = repo
    bot["llm"] = llm

    dp = Dispatcher()
    dp.include_router(router)

    scheduler = create_scheduler(bot, repo)
    scheduler.start()
    log.info("scheduler.started")

    try:
        log.info("bot.starting")
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown()
        await repo.close()
        await bot.session.close()
        log.info("bot.stopped")


if __name__ == "__main__":
    asyncio.run(main())
