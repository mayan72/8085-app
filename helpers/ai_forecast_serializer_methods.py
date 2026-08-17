"""
Paste these method bodies into LoadCPAIForecastSerializer.

from helpers.ai_forecast_api_summary import api_summary_text

def get_summary(self, obj):
    return api_summary_text(obj.summary)

def get_summary_with_html_tags(self, obj):
    summary = api_summary_text(obj.summary)
    return transform_commentary(summary)
"""

from helpers.ai_forecast_api_summary import api_summary_text


def get_summary(obj):
    return api_summary_text(obj.summary)


def get_summary_with_html_tags(obj, transform_commentary):
    summary = api_summary_text(obj.summary)
    return transform_commentary(summary)
