"""
API-facing helper for LoadCPAIForecastSerializer.

In get_summary and get_summary_with_html_tags, run the stored summary through
api_summary_text() so already-saved truncation dots and leaked news are not
returned to clients while waiting for the next forecast job.
"""

from helpers.summary_sanitize import sanitize_forecast_summary


def api_summary_text(summary):
    if not summary:
        return summary
    summary = summary.replace("###", "").replace("##", "").replace("#", "")
    return sanitize_forecast_summary(summary)
