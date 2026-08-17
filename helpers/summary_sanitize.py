"""
Sanitize AI forecast summaries.

The extra dots in the API `summary` field are stored in the database. They are
not added by the serializer. They appear when the summary model run is cut
short (output token budget exhausted) and the model pads with `....`.

That truncated text is then loaded as <<BASE_ANALYSIS>> on the next 4-hour
job. The prompt says to keep unchanged bullets verbatim, so the dots and any
leaked news dump are copied forward and grow.

This module:
- strips truncation padding (runs of 4+ dots)
- cuts leaked news dumps (numbered `1) title` + `Summary:` blocks, `π` news)
- is safe to use on save, on the next prompt input, and on API read
"""

from __future__ import annotations

import re
from typing import Optional


# Normal ellipsis is "...". Four or more periods is padding / truncation.
TRUNCATION_DOTS_RE = re.compile(r"\.{4,}")

# News dump format built in ai_summary_prompt_inputs:
#   1) <title>
#   Summary: <body>
NEWS_DUMP_RE = re.compile(
    r"\n(?:π\s*\n)?\s*\d+\)\s+.+\n\s*Summary:",
    re.MULTILINE,
)

# Second-level bullet used as a news dump wrapper in observed outputs.
PI_NUMBERED_NEWS_RE = re.compile(r"\nπ\s*\n\s*\d+\)\s")

MAX_NEWS_ITEMS = 8
MAX_NEWS_SUMMARY_CHARS = 500
MAX_NEWS_DUMP_CHARS = 8000


def strip_truncation_dots(text: str) -> str:
    """
    Replace 4+ consecutive periods with a single period.

    Observed outputs look like:
      "...weak manufacturing demand.............................................."

    The real sentence period is swallowed into that run. Replacing the run
    with one period restores a normal sentence ending and does not touch
    a normal three-dot ellipsis.
    """
    if not text:
        return text
    return TRUNCATION_DOTS_RE.sub(".", text)


def strip_leaked_news(text: str) -> str:
    """Keep analysis only; drop news articles copied into the summary."""
    if not text:
        return text

    cut_at = None
    for pattern in (PI_NUMBERED_NEWS_RE, NEWS_DUMP_RE):
        match = pattern.search(text)
        if match:
            pos = match.start()
            cut_at = pos if cut_at is None else min(cut_at, pos)

    if cut_at is not None:
        text = text[:cut_at]

    text = re.sub(r"\nπ\s*$", "", text)
    return text.rstrip()


def sanitize_forecast_summary(text: Optional[str]) -> str:
    """Clean a summary for DB save, prompt input, or API output."""
    if not text:
        return ""

    cleaned = strip_leaked_news(text)
    cleaned = strip_truncation_dots(cleaned)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def summary_has_truncation_padding(text: Optional[str]) -> bool:
    if not text:
        return False
    return bool(TRUNCATION_DOTS_RE.search(text))


def summary_contains_leaked_news(text: Optional[str]) -> bool:
    if not text:
        return False
    return bool(PI_NUMBERED_NEWS_RE.search(text) or NEWS_DUMP_RE.search(text))


def is_incomplete_openai_response(response) -> bool:
    status = getattr(response, "status", None)
    if status == "incomplete":
        return True
    details = getattr(response, "incomplete_details", None)
    if details:
        return True
    return False


def incomplete_reason(response) -> str:
    details = getattr(response, "incomplete_details", None)
    if details is None:
        return ""
    reason = getattr(details, "reason", None)
    if reason:
        return str(reason)
    if isinstance(details, dict):
        return str(details.get("reason") or details)
    return str(details)


def format_news_articles(unique_news):
    """
    Build the news dump string with a hard size cap.

    Full article bodies in the prompt are what blow up context and push the
    summary model into truncated output.
    """
    if not unique_news:
        return ""

    parts = []
    total = 0
    for index, news in enumerate(unique_news[:MAX_NEWS_ITEMS], start=1):
        title = " ".join(str(news.get("title") or "").split())
        summary = " ".join(str(news.get("summary") or "").split())
        date = str(news.get("date") or "").strip()
        if len(summary) > MAX_NEWS_SUMMARY_CHARS:
            summary = summary[:MAX_NEWS_SUMMARY_CHARS].rsplit(" ", 1)[0]

        block = (
            f"{index}) {title}\n"
            f"Summary: {summary}\n"
            f"Date: {date}\n"
        )
        if total + len(block) > MAX_NEWS_DUMP_CHARS:
            break
        parts.append(block)
        total += len(block)

    return "\n".join(parts)
