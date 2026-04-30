CREATE TABLE IF NOT EXISTS users (
    telegram_id   INTEGER PRIMARY KEY,
    chat_id       INTEGER NOT NULL,
    username      TEXT,
    timezone      TEXT NOT NULL DEFAULT 'America/New_York',
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS lookups (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          INTEGER NOT NULL REFERENCES users(telegram_id),
    word             TEXT NOT NULL,
    word_normalized  TEXT NOT NULL,
    meaning          TEXT NOT NULL,
    usage            TEXT NOT NULL,
    examples_json    TEXT NOT NULL,
    lookup_date      TEXT NOT NULL,
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, word_normalized, lookup_date)
);

CREATE INDEX IF NOT EXISTS idx_lookups_user_date ON lookups(user_id, lookup_date);

CREATE TABLE IF NOT EXISTS digests_sent (
    user_id      INTEGER NOT NULL REFERENCES users(telegram_id),
    digest_date  TEXT NOT NULL,
    sent_at      TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, digest_date)
);
