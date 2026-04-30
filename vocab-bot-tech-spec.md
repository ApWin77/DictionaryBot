# Vocabulary Telegram Bot — Technical Specification

**Version:** 0.1 (draft)
**Owner:** Mirsaid
**Last updated:** April 29, 2026

---

## 1. Overview

A Telegram bot that helps users learn English vocabulary. When a user sends a word or short phrase, the bot replies with a clean, learner-friendly explanation. Each day at 10:00 PM (user's local time), the bot compiles all words looked up that day into a PDF and sends it to the user.

**Per-message reply format:**
- A simple, natural meaning
- When and how the word is used in real life
- Three short, everyday example sentences

---

## 2. Goals & Non-Goals

### Goals
- Multi-user from day one — each user has their own state, history, and daily digest.
- Fast, clean replies (≤ 3 seconds typical latency).
- Reliable daily PDF digest at 10:00 PM Eastern Time (default), per user's timezone.
- Cache repeated lookups within the same day (no duplicate GPT calls, no duplicate PDF entries).
- Cheap to run — fits Railway's small-tier budget and well within OpenAI personal usage.

### Non-Goals (v1)
- No spaced-repetition / SRS engine.
- No quizzes, flashcards, or interactive review.
- No support for languages other than English-as-target.
- No web dashboard or admin UI.
- No payments / subscriptions.

---

## 3. User Flows

### 3.1 First-time user
1. User opens the bot and sends `/start`.
2. Bot registers the user (Telegram ID, chat ID), sets default timezone to `America/New_York`.
3. Bot replies with a short welcome and instructions.

### 3.2 Word lookup (the core loop)
1. User sends a single word or short phrase, e.g. `ephemeral`.
2. Bot checks the cache:
   - If the word was already explained today **for this user**, return the cached explanation instantly (no GPT call). Do not insert a duplicate row in the day's lookup log.
   - Otherwise, call GPT, store the explanation, log the lookup.
3. Bot formats and sends the reply.

### 3.3 Daily digest (10:00 PM local time)
1. Scheduler fires hourly. For each user whose local time is currently 22:00, generate a PDF of the day's distinct words.
2. If the user looked up zero words that day, skip silently (or send "no new words today" — see Open Questions).
3. Send the PDF as a Telegram document with a short caption.

### 3.4 On-demand digest
- `/today` — generate and send today's PDF immediately, regardless of time.

### 3.5 Settings
- `/timezone <IANA tz>` — update user's timezone (e.g. `Europe/Tashkent`).
- `/help` — show usage.

---

## 4. Architecture

```
┌──────────────┐       ┌──────────────────────────────────┐       ┌────────────┐
│  Telegram    │◀─────▶│         Bot Process              │──────▶│  OpenAI    │
│  (long poll) │       │  ┌────────────────────────────┐  │       │  API       │
└──────────────┘       │  │  aiogram handlers          │  │       └────────────┘
                       │  ├────────────────────────────┤  │
                       │  │  Services (LLM, PDF, ...)  │  │
                       │  ├────────────────────────────┤  │
                       │  │  APScheduler (hourly job)  │  │
                       │  ├────────────────────────────┤  │
                       │  │  Repository (aiosqlite)    │  │
                       │  └────────────────────────────┘  │
                       └──────────────┬───────────────────┘
                                      │
                                      ▼
                           ┌────────────────────┐
                           │  SQLite (volume)   │
                           └────────────────────┘
```

Single Railway service, single Python process, long-polling (no webhook needed). SQLite file lives on a Railway volume so it survives redeploys.

---

## 5. Tech Stack

| Concern         | Choice                | Rationale                                                        |
|-----------------|-----------------------|------------------------------------------------------------------|
| Bot framework   | `aiogram` v3          | Async-first, modern handler model, good ergonomics.              |
| LLM             | OpenAI `gpt-4o-mini`  | More than capable for vocab; ~$0.0002/lookup.                    |
| HTTP client     | `httpx` (via aiogram) | Already a dep.                                                   |
| Database        | SQLite + `aiosqlite`  | Zero ops; multi-user load is trivial; persisted via Railway vol. |
| Scheduler       | `APScheduler` (async) | In-process, hourly cron; no extra service.                       |
| PDF             | `reportlab`           | Pure Python; no system deps to fight on Railway.                 |
| Validation      | `pydantic` v2         | Validate GPT JSON responses.                                     |
| Config          | `pydantic-settings`   | Clean env-var loading.                                           |
| Logging         | `structlog`           | Structured logs for Railway log viewer.                          |
| Timezones       | `zoneinfo` (stdlib)   | No extra dep needed on Python 3.11+.                             |

**Python version:** 3.12.

**Why not Postgres?** SQLite handles thousands of users at this load profile easily. If you ever outgrow it, migrating to Postgres on Railway is a one-evening change because we'll keep the data layer behind a small repository module.

---

## 6. Data Model

Three tables. Schema:

```sql
-- One row per Telegram user.
CREATE TABLE users (
    telegram_id   INTEGER PRIMARY KEY,
    chat_id       INTEGER NOT NULL,
    username      TEXT,
    timezone      TEXT NOT NULL DEFAULT 'America/New_York',
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Cached word explanations, scoped per user per day.
-- (user_id, word_normalized, lookup_date) is unique → guarantees same-day caching
-- and PDF dedup in one constraint.
CREATE TABLE lookups (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          INTEGER NOT NULL REFERENCES users(telegram_id),
    word             TEXT NOT NULL,           -- as the user typed it
    word_normalized  TEXT NOT NULL,           -- lowercase, trimmed
    meaning          TEXT NOT NULL,
    usage            TEXT NOT NULL,
    examples_json    TEXT NOT NULL,           -- JSON array of 3 strings
    lookup_date      TEXT NOT NULL,           -- YYYY-MM-DD in user's local TZ
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, word_normalized, lookup_date)
);

CREATE INDEX idx_lookups_user_date ON lookups(user_id, lookup_date);

-- Tracks which days have already been digested, so we never double-send.
CREATE TABLE digests_sent (
    user_id      INTEGER NOT NULL REFERENCES users(telegram_id),
    digest_date  TEXT NOT NULL,
    sent_at      TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, digest_date)
);
```

**Caching key insight:** the `UNIQUE (user_id, word_normalized, lookup_date)` constraint means we only need one query path. On lookup, `INSERT ... ON CONFLICT DO NOTHING RETURNING *` — if the row existed, we get it back without a GPT call; if not, we fetch from GPT, then insert.

Actually, since we need GPT's output *before* we can insert, the flow is:

```python
existing = await repo.get_lookup(user_id, word_norm, today_local)
if existing:
    return existing                # cache hit
explanation = await llm.explain(word)
await repo.insert_lookup(user_id, word, word_norm, explanation, today_local)
return explanation
```

---

## 7. Project Structure

```
vocab-bot/
├── src/
│   ├── __init__.py
│   ├── main.py                # entry point: starts bot + scheduler
│   ├── config.py              # Settings (pydantic-settings)
│   ├── bot/
│   │   ├── __init__.py
│   │   ├── handlers.py        # /start, /help, /today, /timezone, message handler
│   │   └── formatters.py      # turn explanation → MarkdownV2 reply
│   ├── services/
│   │   ├── __init__.py
│   │   ├── llm.py             # OpenAI client + prompt + Pydantic validation
│   │   ├── pdf.py             # ReportLab digest generator
│   │   └── digest.py          # Compose + send daily digest for a user
│   ├── db/
│   │   ├── __init__.py
│   │   ├── schema.sql         # CREATE TABLE statements
│   │   └── repository.py      # All DB operations (aiosqlite)
│   ├── scheduling/
│   │   ├── __init__.py
│   │   └── scheduler.py       # APScheduler + hourly digest job
│   └── utils/
│       ├── __init__.py
│       └── time.py            # local-date / "is it 10pm for this user" helpers
├── tests/
├── data/                      # gitignored; SQLite + generated PDFs (volume mount)
├── .env.example
├── .gitignore
├── requirements.txt
├── Procfile
├── railway.toml
└── README.md
```

---

## 8. LLM Integration

### 8.1 Prompt

System prompt:

```
You are a vocabulary helper for English learners. For each word or short phrase
the user sends, return a JSON object with exactly these three fields:

- "meaning": one clear sentence explaining the word in natural, everyday English.
  Avoid dictionary jargon, circular definitions, or stiff phrasing.
- "usage": one or two sentences describing when and how the word is typically
  used — register (formal/casual), typical contexts, common collocations.
- "examples": an array of EXACTLY 3 short, practical sentences using the word
  naturally in everyday situations.

Rules:
- Output ONLY valid JSON. No markdown fences, no preamble, no commentary.
- If the input is not a recognizable English word or phrase, return:
  {"error": "not_recognized"}
- Keep every field concise. No filler words.
```

User message: just the word.

Call options:
- `model="gpt-4o-mini"`
- `response_format={"type": "json_object"}`
- `temperature=0.3` (mild — we want some variety in examples but not chaos)
- `max_tokens=400`

### 8.2 Response validation

```python
from pydantic import BaseModel, Field

class WordExplanation(BaseModel):
    meaning: str
    usage: str
    examples: list[str] = Field(min_length=3, max_length=3)

class NotRecognized(BaseModel):
    error: str  # always "not_recognized"
```

Parse strategy:
1. `json.loads(content)`.
2. If key `error` present → return `NotRecognized`.
3. Else validate with `WordExplanation`.
4. On any validation failure → log with the raw response and surface a generic error to the user.

### 8.3 Cost ceiling

`gpt-4o-mini` is ~$0.15 per 1M input tokens, ~$0.60 per 1M output tokens. A typical lookup is ~200 in + ~200 out tokens ≈ $0.00018 per call. Even 1,000 distinct lookups/day across all users is ≈ $0.18/day.

---

## 9. Bot Handlers & Commands

### 9.1 Commands

| Command       | Behavior                                                                   |
|---------------|----------------------------------------------------------------------------|
| `/start`      | Register user, set default timezone, send welcome.                         |
| `/help`       | Brief usage instructions.                                                  |
| `/today`      | Generate and send today's PDF on demand.                                   |
| `/timezone`   | `/timezone Europe/Tashkent` — update user's timezone (validate IANA name). |

### 9.2 Default message handler

Triggered for any non-command text. Logic:
1. Strip + normalize input. Reject empty, reject anything > 50 chars (keeps it to words/short phrases).
2. Look up user (auto-register if missing — defensive).
3. Check cache → maybe call LLM → store.
4. Format and send reply.

### 9.3 Reply format (Telegram MarkdownV2)

```
*ephemeral*

Lasting only for a short time.

Often used in reflective writing or thoughtful speech to describe things that
don't last — feelings, moments, trends.

Examples:
• Social media fame is often ephemeral.
• The joy of winning was ephemeral; reality set in by Monday.
• Cherry blossoms are beautiful but ephemeral.
```

No emojis, no headers. Clean three-block layout: bold word, blank line, meaning, blank line, usage, blank line, "Examples:" + bulleted list. Apply MarkdownV2 escaping to the dynamic content (the dot/dash/parenthesis rules — easy to get wrong; use a small `escape_md()` helper).

---

## 10. Daily Digest Scheduler

### 10.1 Strategy

One job, scheduled to run at the **top of every hour**. The job:
1. Computes the current UTC time.
2. Queries all users whose local time right now is 22:00 (10 PM) and who have *not* yet received a digest for their current local date.
3. For each such user, runs the digest pipeline.

This handles arbitrary user timezones with one cron expression. Default timezone is `America/New_York` so for you it fires at 10 PM ET; another user in `Europe/Tashkent` would get theirs at 10 PM Tashkent automatically.

### 10.2 Eligibility query (sketch)

```python
def is_user_at_22(user_tz: str, now_utc: datetime) -> bool:
    user_local = now_utc.astimezone(ZoneInfo(user_tz))
    return user_local.hour == 22

async def users_due_for_digest(now_utc: datetime) -> list[User]:
    users = await repo.list_active_users()
    due = []
    for u in users:
        if not is_user_at_22(u.timezone, now_utc):
            continue
        local_date = now_utc.astimezone(ZoneInfo(u.timezone)).date().isoformat()
        if await repo.digest_already_sent(u.telegram_id, local_date):
            continue
        if not await repo.has_lookups(u.telegram_id, local_date):
            # mark as "sent" anyway so we don't re-check 30 minutes later
            await repo.mark_digest_sent(u.telegram_id, local_date)
            continue
        due.append(u)
    return due
```

### 10.3 Idempotency

`digests_sent` table prevents duplicate sends if the job runs multiple times within an hour (e.g., after a redeploy + restart). Always insert into `digests_sent` *before* sending the PDF? No — *after* successful send. If the send fails, we want to retry next hour. Acceptable trade-off: a rare double-send if Telegram returns success but we crash before recording. Acceptable for v1.

### 10.4 APScheduler setup

```python
scheduler = AsyncIOScheduler(timezone="UTC")
scheduler.add_job(run_digest_check, "cron", minute=0)
scheduler.start()
```

---

## 11. PDF Generation

### 11.1 Library: ReportLab

Pure Python. No system packages. Renders cleanly on Railway with no nixpacks fiddling.

### 11.2 Layout

- **Page size:** A4
- **Margins:** 2cm
- **Header:** "Vocabulary — Wednesday, April 29, 2026" (centered, smaller font)
- **Per-word block:**
  - Word in bold, ~16pt
  - Meaning paragraph
  - Usage paragraph (slightly smaller / italic)
  - Three examples as bulleted list
  - Horizontal rule between words
- **Footer:** page number

### 11.3 File naming

`vocab-2026-04-29.pdf` — saved to `/data/pdfs/{user_id}/` then sent via Telegram. Optional: delete after successful send to save volume space (we already have all the data in SQLite).

### 11.4 Content source

```sql
SELECT word, meaning, usage, examples_json
FROM lookups
WHERE user_id = ? AND lookup_date = ?
ORDER BY id;
```

---

## 12. Configuration

`.env.example`:

```
BOT_TOKEN=your_telegram_bot_token
OPENAI_API_KEY=sk-...
DATABASE_PATH=./data/bot.db
PDF_OUTPUT_DIR=./data/pdfs
DEFAULT_TIMEZONE=America/New_York
LOG_LEVEL=INFO
OPENAI_MODEL=gpt-4o-mini
```

`config.py` loads via `pydantic-settings` so all access is typed.

---

## 13. Deployment (Railway)

### 13.1 Files

**`Procfile`:**
```
worker: python -m src.main
```

(Use `worker`, not `web` — there's no HTTP server. Long-polling Telegram doesn't need an inbound port.)

**`railway.toml`:**
```toml
[build]
builder = "NIXPACKS"

[deploy]
startCommand = "python -m src.main"
restartPolicyType = "ON_FAILURE"
restartPolicyMaxRetries = 10
```

**`requirements.txt`:**
```
aiogram>=3.4
openai>=1.30
aiosqlite>=0.20
apscheduler>=3.10
reportlab>=4.1
pydantic>=2.6
pydantic-settings>=2.2
structlog>=24.1
```

### 13.2 Volume

Add a Railway volume mounted at `/data` and point `DATABASE_PATH` and `PDF_OUTPUT_DIR` inside it. Without this, every redeploy wipes the database.

### 13.3 Always-on caveat

Railway's free trial credit and Hobby plan both run services continuously, which is what we need (the scheduler must be alive at 10 PM). Avoid Render's free web tier — it sleeps on idle, which would silently break the digest. Worth verifying your current Railway plan keeps the worker awake 24/7 before launch.

### 13.4 Secrets

Set `BOT_TOKEN`, `OPENAI_API_KEY` in Railway's variables tab. Never commit `.env`.

---

## 14. Error Handling & Observability

### 14.1 User-facing errors

| Failure                          | Reply to user                                           |
|----------------------------------|---------------------------------------------------------|
| Input not recognized as English  | "I didn't recognize that as an English word."           |
| OpenAI timeout / 5xx             | "Something went wrong on my end. Try again in a sec."   |
| OpenAI rate limited              | Same as above; log severity higher.                     |
| PDF generation fails (digest)    | Send digest as plain text fallback; alert via log.      |

### 14.2 Logging

`structlog` with JSON output. Key events to log:
- `user.registered`
- `lookup.cache_hit`, `lookup.llm_called`, `lookup.error`
- `digest.user_due`, `digest.sent`, `digest.skipped_empty`, `digest.failed`
- `llm.invalid_response` with raw payload (truncated)

Railway's log viewer handles JSON natively.

### 14.3 Retries

- OpenAI: built-in retry in the SDK + one outer retry with exponential backoff on `RateLimitError` / `APITimeoutError`.
- Telegram send: aiogram's default retry behavior is fine.

---

## 15. Cost Estimation

| Item              | Estimate                                            |
|-------------------|-----------------------------------------------------|
| Railway Hobby     | ~$5/month                                           |
| OpenAI (personal) | < $1/month at hundreds of lookups/day               |
| Telegram          | Free                                                |
| **Total**         | **~$5–6/month** for low-thousand-user scale         |

---

## 16. Future Enhancements

- `/history YYYY-MM-DD` — re-send a prior day's PDF.
- Inline buttons: "👍 got it" / "🔁 review tomorrow" → builds an SRS deck.
- Audio pronunciation via OpenAI TTS attached to each reply.
- Weekly summary PDF (Sunday evening).
- Postgres migration when SQLite + volume becomes inconvenient.
- Optional language pair: input in user's native language → output in English.

---

## 17. Open Questions

1. **Empty-day digest:** at 10 PM, if the user looked up zero words, send "no words today" or stay silent? My default: stay silent.
2. **Digest cutoff:** does the PDF cover words from 12:00 AM → 10:00 PM only, or up through whatever was sent before the job ran (could be 9:59:59 PM)? My default: include everything with `lookup_date == today_local`, i.e. up through the moment of generation.
3. **Phrases vs. single words:** support `give up`, `kick the bucket`, `at the end of the day`? The 50-char input limit allows this. My default: yes, treat the whole string as the lookup unit; cache it as-is.
4. **Welcome timezone setting:** on `/start`, ask for timezone interactively or just default to ET and let users override with `/timezone`? My default: default + `/timezone`.
5. **PDF retention:** delete generated PDFs after sending, or keep for `/history`? My default: delete after send (storage hygiene); regenerate on demand from SQLite.

---

## Appendix A — Welcome message draft

```
Hey! I'm your vocab buddy.

Send me any English word or short phrase, and I'll give you:
• a clear meaning
• when and how it's used
• 3 example sentences

Each night at 10 PM I'll send you a PDF with everything you looked up today.

Commands:
/today — get today's PDF now
/timezone <IANA> — change your timezone (default: America/New_York)
/help — show this message
```
