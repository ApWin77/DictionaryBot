from __future__ import annotations

import re

from src.services.llm import WordExplanation

# Characters that must be escaped in Telegram MarkdownV2
_ESCAPE_CHARS = r"_*[]()~`>#+-=|{}.!"


def escape_md(text: str) -> str:
    """Escape special characters for Telegram MarkdownV2."""
    return re.sub(r"([" + re.escape(_ESCAPE_CHARS) + r"])", r"\\\1", text)


def format_explanation(word: str, explanation: WordExplanation) -> str:
    """Format a word explanation for Telegram MarkdownV2."""
    w = escape_md(word)
    meaning = escape_md(explanation.meaning)
    usage = escape_md(explanation.usage)
    examples = "\n".join(f"\\- {escape_md(ex)}" for ex in explanation.examples)

    return (
        f"*{w}*\n"
        f"\n"
        f"{meaning}\n"
        f"\n"
        f"{usage}\n"
        f"\n"
        f"Examples:\n"
        f"{examples}"
    )
