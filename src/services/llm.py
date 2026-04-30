from __future__ import annotations

import json

import structlog
from openai import AsyncOpenAI, APITimeoutError, RateLimitError
from pydantic import BaseModel, Field

from src.config import settings

log = structlog.get_logger()

SYSTEM_PROMPT = """\
You are a vocabulary helper for English learners. For each word or short phrase \
the user sends, return a JSON object with exactly these three fields:

- "meaning": one clear sentence explaining the word in natural, everyday English. \
Avoid dictionary jargon, circular definitions, or stiff phrasing.
- "usage": one or two sentences describing when and how the word is typically \
used — register (formal/casual), typical contexts, common collocations.
- "examples": an array of EXACTLY 3 short, practical sentences using the word \
naturally in everyday situations.

Rules:
- Output ONLY valid JSON. No markdown fences, no preamble, no commentary.
- Accept single words, phrasal verbs (e.g. "give up"), idioms (e.g. "kick the bucket"), \
collocations (e.g. "at the helm of"), and informal/abbreviated phrases (e.g. "helm of smth"). \
Interpret the user's intent generously — if you can figure out what they mean, explain it.
- Only return {"error": "not_recognized"} if the input is truly gibberish or not \
related to any English word or expression.
- Keep every field concise. No filler words.\
"""


class WordExplanation(BaseModel):
    meaning: str
    usage: str
    examples: list[str] = Field(min_length=3, max_length=3)


class NotRecognized(BaseModel):
    error: str


class LLMService:
    def __init__(self) -> None:
        self._client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def explain(self, word: str) -> WordExplanation | NotRecognized | None:
        """Call GPT to explain a word. Returns None on unrecoverable error."""
        for attempt in range(3):
            try:
                response = await self._client.chat.completions.create(
                    model=settings.openai_model,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": word},
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.3,
                    max_tokens=400,
                )
                break
            except (APITimeoutError, RateLimitError) as exc:
                log.warning("llm.retry", attempt=attempt, error=str(exc))
                if attempt == 2:
                    log.error("llm.exhausted_retries", word=word)
                    return None
                import asyncio
                await asyncio.sleep(2 ** attempt)

        content = response.choices[0].message.content
        if not content:
            log.error("llm.empty_response", word=word)
            return None

        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            log.error("llm.invalid_json", word=word, raw=content[:500])
            return None

        if "error" in data:
            return NotRecognized(error=data["error"])

        try:
            return WordExplanation.model_validate(data)
        except Exception:
            log.error("llm.invalid_response", word=word, raw=content[:500])
            return None
