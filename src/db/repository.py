from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

_SCHEMA_PATH = Path(__file__).parent / "schema.sql"


@dataclass
class User:
    telegram_id: int
    chat_id: int
    username: str | None
    timezone: str


@dataclass
class Lookup:
    id: int
    user_id: int
    word: str
    word_normalized: str
    meaning: str
    usage: str
    examples: list[str]
    lookup_date: str


class Repository:
    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._db: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self._db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL")
        schema = _SCHEMA_PATH.read_text()
        await self._db.executescript(schema)

    async def close(self) -> None:
        if self._db:
            await self._db.close()

    @property
    def db(self) -> aiosqlite.Connection:
        assert self._db is not None, "Repository not connected"
        return self._db

    # ── Users ──────────────────────────────────────────────

    async def upsert_user(
        self,
        telegram_id: int,
        chat_id: int,
        username: str | None,
        default_tz: str,
    ) -> User:
        await self.db.execute(
            """
            INSERT INTO users (telegram_id, chat_id, username, timezone)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                chat_id = excluded.chat_id,
                username = excluded.username
            """,
            (telegram_id, chat_id, username, default_tz),
        )
        await self.db.commit()
        return await self.get_user(telegram_id)  # type: ignore[return-value]

    async def get_user(self, telegram_id: int) -> User | None:
        async with self.db.execute(
            "SELECT telegram_id, chat_id, username, timezone FROM users WHERE telegram_id = ?",
            (telegram_id,),
        ) as cur:
            row = await cur.fetchone()
            if row is None:
                return None
            return User(
                telegram_id=row["telegram_id"],
                chat_id=row["chat_id"],
                username=row["username"],
                timezone=row["timezone"],
            )

    async def update_timezone(self, telegram_id: int, tz: str) -> None:
        await self.db.execute(
            "UPDATE users SET timezone = ? WHERE telegram_id = ?",
            (tz, telegram_id),
        )
        await self.db.commit()

    async def list_all_users(self) -> list[User]:
        async with self.db.execute(
            "SELECT telegram_id, chat_id, username, timezone FROM users"
        ) as cur:
            rows = await cur.fetchall()
            return [
                User(
                    telegram_id=r["telegram_id"],
                    chat_id=r["chat_id"],
                    username=r["username"],
                    timezone=r["timezone"],
                )
                for r in rows
            ]

    # ── Lookups ────────────────────────────────────────────

    async def get_lookup(
        self, user_id: int, word_normalized: str, lookup_date: str
    ) -> Lookup | None:
        async with self.db.execute(
            """
            SELECT id, user_id, word, word_normalized, meaning, usage, examples_json, lookup_date
            FROM lookups
            WHERE user_id = ? AND word_normalized = ? AND lookup_date = ?
            """,
            (user_id, word_normalized, lookup_date),
        ) as cur:
            row = await cur.fetchone()
            if row is None:
                return None
            return Lookup(
                id=row["id"],
                user_id=row["user_id"],
                word=row["word"],
                word_normalized=row["word_normalized"],
                meaning=row["meaning"],
                usage=row["usage"],
                examples=json.loads(row["examples_json"]),
                lookup_date=row["lookup_date"],
            )

    async def insert_lookup(
        self,
        user_id: int,
        word: str,
        word_normalized: str,
        meaning: str,
        usage: str,
        examples: list[str],
        lookup_date: str,
    ) -> Lookup:
        async with self.db.execute(
            """
            INSERT INTO lookups (user_id, word, word_normalized, meaning, usage, examples_json, lookup_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, word, word_normalized, meaning, usage, json.dumps(examples), lookup_date),
        ) as cur:
            lookup_id = cur.lastrowid
        await self.db.commit()
        return Lookup(
            id=lookup_id,  # type: ignore[arg-type]
            user_id=user_id,
            word=word,
            word_normalized=word_normalized,
            meaning=meaning,
            usage=usage,
            examples=examples,
            lookup_date=lookup_date,
        )

    async def get_lookups_for_date(
        self, user_id: int, lookup_date: str
    ) -> list[Lookup]:
        async with self.db.execute(
            """
            SELECT id, user_id, word, word_normalized, meaning, usage, examples_json, lookup_date
            FROM lookups
            WHERE user_id = ? AND lookup_date = ?
            ORDER BY id
            """,
            (user_id, lookup_date),
        ) as cur:
            rows = await cur.fetchall()
            return [
                Lookup(
                    id=r["id"],
                    user_id=r["user_id"],
                    word=r["word"],
                    word_normalized=r["word_normalized"],
                    meaning=r["meaning"],
                    usage=r["usage"],
                    examples=json.loads(r["examples_json"]),
                    lookup_date=r["lookup_date"],
                )
                for r in rows
            ]

    async def has_lookups(self, user_id: int, lookup_date: str) -> bool:
        async with self.db.execute(
            "SELECT 1 FROM lookups WHERE user_id = ? AND lookup_date = ? LIMIT 1",
            (user_id, lookup_date),
        ) as cur:
            return await cur.fetchone() is not None

    # ── Digests ────────────────────────────────────────────

    async def digest_already_sent(self, user_id: int, digest_date: str) -> bool:
        async with self.db.execute(
            "SELECT 1 FROM digests_sent WHERE user_id = ? AND digest_date = ? LIMIT 1",
            (user_id, digest_date),
        ) as cur:
            return await cur.fetchone() is not None

    async def mark_digest_sent(self, user_id: int, digest_date: str) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO digests_sent (user_id, digest_date) VALUES (?, ?)",
            (user_id, digest_date),
        )
        await self.db.commit()
