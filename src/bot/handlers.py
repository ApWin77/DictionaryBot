from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from aiogram import Router, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, BufferedInputFile

from src.config import settings
from src.db.repository import Repository
from src.services.llm import LLMService, WordExplanation, NotRecognized
from src.services.pdf import generate_pdf
from src.bot.formatters import format_explanation, escape_md
from src.utils.time import user_local_date

log = structlog.get_logger()

router = Router()

WELCOME_TEXT = (
    "Hey\\! I'm your vocab buddy\\.\n"
    "\n"
    "Send me any English word or short phrase, and I'll give you:\n"
    "\\- a clear meaning\n"
    "\\- when and how it's used\n"
    "\\- 3 example sentences\n"
    "\n"
    "Each night at 10 PM I'll send you a PDF with everything you looked up today\\.\n"
    "\n"
    "Commands:\n"
    "/today \\- get today's PDF now\n"
    "/timezone \\<IANA\\> \\- change your timezone \\(default: America/New\\_York\\)\n"
    "/help \\- show this message"
)


def _get_repo(message: Message) -> Repository:
    return message.bot["repo"]  # type: ignore[index,return-value]


def _get_llm(message: Message) -> LLMService:
    return message.bot["llm"]  # type: ignore[index,return-value]


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    repo = _get_repo(message)
    user = message.from_user
    if not user:
        return
    await repo.upsert_user(
        telegram_id=user.id,
        chat_id=message.chat.id,
        username=user.username,
        default_tz=settings.default_timezone,
    )
    log.info("user.registered", telegram_id=user.id, username=user.username)
    await message.answer(WELCOME_TEXT, parse_mode="MarkdownV2")


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(WELCOME_TEXT, parse_mode="MarkdownV2")


@router.message(Command("timezone"))
async def cmd_timezone(message: Message) -> None:
    repo = _get_repo(message)
    user = message.from_user
    if not user:
        return

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Usage: /timezone America/New_York")
        return

    tz_name = parts[1].strip()
    try:
        ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError):
        await message.answer(
            f"Unknown timezone: {tz_name}\nUse an IANA name like America/New_York or Europe/Tashkent."
        )
        return

    await repo.update_timezone(user.id, tz_name)
    await message.answer(f"Timezone updated to {tz_name}.")
    log.info("user.timezone_updated", telegram_id=user.id, timezone=tz_name)


@router.message(Command("today"))
async def cmd_today(message: Message) -> None:
    repo = _get_repo(message)
    user = message.from_user
    if not user:
        return

    db_user = await repo.get_user(user.id)
    if not db_user:
        db_user = await repo.upsert_user(
            telegram_id=user.id,
            chat_id=message.chat.id,
            username=user.username,
            default_tz=settings.default_timezone,
        )

    today = user_local_date(db_user.timezone)
    lookups = await repo.get_lookups_for_date(user.id, today)

    if not lookups:
        await message.answer("No words looked up today yet.")
        return

    pdf_bytes = generate_pdf(lookups, today)
    filename = f"vocab-{today}.pdf"
    doc = BufferedInputFile(pdf_bytes, filename=filename)
    await message.answer_document(doc, caption=f"Your words for {today}")
    log.info("digest.on_demand", telegram_id=user.id, date=today, count=len(lookups))


@router.message(F.text)
async def handle_word(message: Message) -> None:
    repo = _get_repo(message)
    llm = _get_llm(message)
    user = message.from_user
    if not user:
        return

    raw = (message.text or "").strip()
    if not raw or len(raw) > 50:
        await message.answer("Please send a single word or short phrase (max 50 characters).")
        return

    db_user = await repo.get_user(user.id)
    if not db_user:
        db_user = await repo.upsert_user(
            telegram_id=user.id,
            chat_id=message.chat.id,
            username=user.username,
            default_tz=settings.default_timezone,
        )

    word_normalized = raw.lower().strip()
    today = user_local_date(db_user.timezone)

    existing = await repo.get_lookup(user.id, word_normalized, today)
    if existing:
        log.info("lookup.cache_hit", telegram_id=user.id, word=word_normalized)
        explanation = WordExplanation(
            meaning=existing.meaning,
            usage=existing.usage,
            examples=existing.examples,
        )
        reply = format_explanation(raw, explanation)
        await message.answer(reply, parse_mode="MarkdownV2")
        return

    result = await llm.explain(raw)

    if result is None:
        await message.answer("Something went wrong on my end. Try again in a sec.")
        return

    if isinstance(result, NotRecognized):
        await message.answer("I didn't recognize that as an English word.")
        log.info("lookup.not_recognized", telegram_id=user.id, word=raw)
        return

    await repo.insert_lookup(
        user_id=user.id,
        word=raw,
        word_normalized=word_normalized,
        meaning=result.meaning,
        usage=result.usage,
        examples=result.examples,
        lookup_date=today,
    )
    log.info("lookup.llm_called", telegram_id=user.id, word=word_normalized)

    reply = format_explanation(raw, result)
    await message.answer(reply, parse_mode="MarkdownV2")
