"""
Permanent fix for extra dots in AI forecast summary.

Root cause (from stored rows, not guesswork):
1. generate_ai_sense saves response.output_text with no completeness check.
2. That string included a news dump (same `1) title` / `Summary:` shape your
   code builds) and a long run of periods after Long-term Outlook.
3. The next 4-hour job loads that string as <<BASE_ANALYSIS>>.
4. The summary prompt says to keep unchanged bullets verbatim, so dots and
   news are copied forward.

Sanitizing alone is a guardrail. The durable fix is: never trust the raw
model string as the saved analysis. Assemble it in code.

Copy this file into your app helpers package.

Call sites — only these, in your existing functions:

------------------------------------------------------------------------
A) generate_ai_sense  (this is the write path; required)

    from helpers.summary_sanitize import (
        sanitize_forecast_summary,
        assemble_forecast_summary,
        is_incomplete_openai_response,
    )

    news_articles = inputs.get("news_articles") or ""
    base_articles = sanitize_forecast_summary(inputs.get("base_articles") or "")

    # ... existing prompt replace + create_openai_response ...

    if not response:
        return base_articles

    raw = response.output_text or ""
    if is_incomplete_openai_response(response):
        logger.error(
            "[SUMMARY INCOMPLETE] cp_id=%s status=%s; keeping previous analysis",
            cp_id,
            getattr(response, "status", ""),
        )
        return base_articles

    summary = assemble_forecast_summary(raw, base_articles)
    return summary or base_articles

Why: incomplete output is never saved. Long-term Outlook is taken from the
previous cleaned analysis (your prompt already forbids changing it). News
cannot be stored after Long-term Outlook.

------------------------------------------------------------------------
B) ai_summary_prompt_inputs  (news loop; required to stop the echo)

In the unique_news loop, clip each description before you concatenate.
Full Fastmarkets bodies were what appeared after the dots in the DB.

    from helpers.summary_sanitize import clip_news_summary

    summary = clip_news_summary(item.get("description", "").strip())

Leave title/date as they are. Do not change the news API payload.

------------------------------------------------------------------------
C) LoadCPAIForecastSerializer.get_summary and get_summary_with_html_tags
   (read path; required until old rows are overwritten)

After the existing # / ## / ### replace:

    from helpers.summary_sanitize import sanitize_forecast_summary
    summary = sanitize_forecast_summary(summary)

------------------------------------------------------------------------
D) AI_SUMMARY_PROMPT — add this block under "Output cleanliness rule"
   (tells the model the same contract the assembler enforces)

    - Never copy <<NEWS_ARTICLES>> into the output.
    - Never print numbered news items, "Summary:" news blocks, or article dates.
    - Never pad unfinished text with runs of dots (....).
    - Stop immediately after the last Long-term Outlook bullet.

Do not change MODEL_NAME, reasoning, tools, forecast JSON, or save logic.
"""

import re


TRUNCATION_DOTS_RE = re.compile(r"\.{4,}")

NEWS_DUMP_RE = re.compile(
    r"\n(?:π\s*\n)?\s*\d+\)\s+.+\n\s*Summary:",
    re.MULTILINE,
)

PI_NUMBERED_NEWS_RE = re.compile(r"\nπ\s*\n\s*\d+\)\s")

SHORT_TERM_RE = re.compile(r"Short-term Outlook\s*:?", re.IGNORECASE)
LONG_TERM_RE = re.compile(r"Long-term Outlook\s*:?", re.IGNORECASE)

NEWS_SUMMARY_MAX_CHARS = 400


def strip_truncation_dots(text):
    if not text:
        return text
    return TRUNCATION_DOTS_RE.sub(".", text)


def strip_leaked_news(text):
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


def sanitize_forecast_summary(text):
    if not text:
        return text or ""

    cleaned = strip_leaked_news(text)
    cleaned = strip_truncation_dots(cleaned)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def clip_news_summary(text, max_chars=NEWS_SUMMARY_MAX_CHARS):
    """Shorten one news description. Does not add dots."""
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= max_chars:
        return cleaned
    clipped = cleaned[:max_chars].rsplit(" ", 1)[0]
    return clipped


def is_incomplete_openai_response(response):
    if response is None:
        return True
    if getattr(response, "status", None) == "incomplete":
        return True
    if getattr(response, "incomplete_details", None):
        return True
    raw = getattr(response, "output_text", "") or ""
    if TRUNCATION_DOTS_RE.search(raw):
        return True
    return False


def _bullet_complete(bullet):
    if not bullet or not bullet.strip():
        return False
    if TRUNCATION_DOTS_RE.search(bullet):
        return False
    return bullet.rstrip().endswith((".", "!", "?"))


def _split_bullets(body):
    body = (body or "").strip()
    if not body:
        return []
    if "Ω" in body:
        return [part.strip() for part in body.split("Ω") if part.strip()]
    return [body]


def parse_outlook_sections(text):
    text = sanitize_forecast_summary(text or "")
    if not text:
        return None

    short_match = SHORT_TERM_RE.search(text)
    if not short_match:
        return None

    long_match = LONG_TERM_RE.search(text)
    preamble = text[: short_match.start()].strip()
    if long_match:
        short_body = text[short_match.end(): long_match.start()]
        long_body = text[long_match.end():]
    else:
        short_body = text[short_match.end():]
        long_body = ""

    return {
        "preamble": preamble,
        "short_term": _split_bullets(short_body),
        "long_term": _split_bullets(long_body),
    }


def _format_section(title, bullets):
    lines = [title]
    for bullet in bullets:
        text = bullet.strip()
        if text.startswith("Ω"):
            lines.append(text)
        else:
            lines.append("Ω %s" % text)
    return "\n".join(lines)


def _format_outlook(preamble, short_term, long_term):
    parts = []
    if preamble:
        parts.append(preamble)
    parts.append(_format_section("Short-term Outlook", short_term))
    parts.append("")
    parts.append(_format_section("Long-term Outlook", long_term))
    return "\n".join(parts).strip()


def assemble_forecast_summary(model_output, previous_base):
    """
    Build the string that may be saved.

    - First Short-term Ω bullet: from the model only if that bullet is complete.
    - Every other Short-term bullet: from previous_base (prompt forbids changing them).
    - Long-term Outlook: from previous_base when it exists (prompt forbids changing it).
    - Anything after Long-term Outlook is dropped.
    """
    previous_base = sanitize_forecast_summary(previous_base or "")
    model_output = sanitize_forecast_summary(model_output or "")

    prev = parse_outlook_sections(previous_base)
    new = parse_outlook_sections(model_output)

    if new is None and prev is None:
        return model_output or previous_base
    if new is None:
        return previous_base
    if prev is None:
        return _format_outlook(
            new["preamble"],
            new["short_term"],
            new["long_term"],
        )

    preamble = new["preamble"] or prev["preamble"]

    if new["short_term"] and _bullet_complete(new["short_term"][0]):
        first_short = new["short_term"][0]
    elif prev["short_term"]:
        first_short = prev["short_term"][0]
    elif new["short_term"]:
        first_short = new["short_term"][0]
    else:
        first_short = ""

    rest_short = prev["short_term"][1:] if len(prev["short_term"]) > 1 else []
    short_term = ([first_short] if first_short else []) + rest_short
    long_term = prev["long_term"] or new["long_term"]

    return _format_outlook(preamble, short_term, long_term)
