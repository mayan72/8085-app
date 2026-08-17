"""
Minimal sanitizer for AI forecast `summary` text.

What was observed in stored summary (not invented):
- Long-term Outlook ends with a long run of periods (....)
- Then a π block and numbered news (`1) title` + `Summary:`) matching
  the news dump built in ai_summary_prompt_inputs
- That full string is what the API returns from obj.summary

Those dots are not added by the serializer. They are in the DB value.
Do not change OpenAI calls, prompts, news fetch, or forecast math.

Apply only these three call sites (import once per file):

    from helpers.summary_sanitize import sanitize_forecast_summary

1) generate_ai_sense — after reading base_articles, before prompt replace
   Why: next run currently feeds the previous summary as <<BASE_ANALYSIS>>.
        If that value already has dots/news, the model is told to keep it.

    base_articles = sanitize_forecast_summary(inputs.get("base_articles") or "")

2) generate_ai_sense — after summary = response.output_text, before return
   Why: stop writing a truncated/news-leaked string into load_cp_ai_forecast.summary

    summary = sanitize_forecast_summary(response.output_text)

3) LoadCPAIForecastSerializer.get_summary AND get_summary_with_html_tags
   — after the existing # / ## / ### replace, before return / transform_commentary
   Why: rows already in DB stay dirty until the next job overwrite.
        This only changes the API payload, not the stored value, until (2) runs.

    summary = sanitize_forecast_summary(summary)
"""

import re


# "..." is a normal ellipsis. Four or more periods is the padding in the DB rows.
TRUNCATION_DOTS_RE = re.compile(r"\.{4,}")

# Matches the news dump format your code builds:
#   1) <title>
#   Summary: <body>
NEWS_DUMP_RE = re.compile(
    r"\n(?:π\s*\n)?\s*\d+\)\s+.+\n\s*Summary:",
    re.MULTILINE,
)

PI_NUMBERED_NEWS_RE = re.compile(r"\nπ\s*\n\s*\d+\)\s")


def strip_truncation_dots(text):
    if not text:
        return text
    # The sentence period is part of the run ("demand...."). Keep one period.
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
