import csv
import unittest
from pathlib import Path

from helpers.summary_sanitize import (
    format_news_articles,
    sanitize_forecast_summary,
    summary_contains_leaked_news,
    summary_has_truncation_padding,
)


CSV_PATH = Path(
    "/home/ubuntu/.cursor/projects/workspace/uploads/ai_forecast_data_12_aug_9dc9.csv"
)


class SanitizeForecastSummaryTests(unittest.TestCase):
    def test_strips_dot_runs_but_keeps_sentence(self):
        raw = (
            "Prices should remain near USD 3,100-3,200/t as disrupted Gulf "
            "output, China's capacity ceiling and a projected global deficit "
            "offset smelter restarts and weak manufacturing demand"
            ".............................................."
        )
        cleaned = sanitize_forecast_summary(raw)
        self.assertFalse(summary_has_truncation_padding(cleaned))
        self.assertTrue(cleaned.endswith("demand."))
        self.assertNotIn("....", cleaned)

    def test_keeps_normal_ellipsis(self):
        text = "Prices may ease later..."
        self.assertEqual(sanitize_forecast_summary(text), text)

    def test_cuts_leaked_news_after_long_term(self):
        raw = (
            "Commodity: Aluminium cash-settlement (LME)\n"
            "Region: Global\n\n"
            "Short-term Outlook\n"
            "Ω Aluminium will fall steadily in July.\n\n"
            "Long-term Outlook\n"
            "Ω Prices should remain near USD 3,100-3,200/t.\n\n"
            "π\n"
            "                    1) European steel, aluminium scrap prices soften\n"
            "                    Summary: Record-low Rhine water levels.\n"
            "Date: 2026-08-07 17:24:10\n"
        )
        self.assertTrue(summary_contains_leaked_news(raw))
        cleaned = sanitize_forecast_summary(raw)
        self.assertFalse(summary_contains_leaked_news(cleaned))
        self.assertIn("Long-term Outlook", cleaned)
        self.assertIn("USD 3,100-3,200/t", cleaned)
        self.assertNotIn("European steel", cleaned)
        self.assertNotIn("Record-low Rhine", cleaned)
        self.assertNotIn("π", cleaned)

    def test_csv_ai_row_becomes_analysis_only(self):
        if not CSV_PATH.exists():
            self.skipTest("uploaded CSV not present")
        with CSV_PATH.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        ai_row = next(row for row in rows if row["id"] == "1321")
        raw = ai_row["summary"]
        self.assertTrue(summary_has_truncation_padding(raw))
        self.assertTrue(summary_contains_leaked_news(raw))
        cleaned = sanitize_forecast_summary(raw)
        self.assertFalse(summary_has_truncation_padding(cleaned))
        self.assertFalse(summary_contains_leaked_news(cleaned))
        self.assertIn("Short-term Outlook", cleaned)
        self.assertIn("Long-term Outlook", cleaned)
        self.assertTrue(cleaned.rstrip().endswith("demand."))
        self.assertNotIn("scrap and secondary hub", cleaned)
        self.assertLess(len(cleaned), 5000)

    def test_format_news_caps_length(self):
        articles = [
            {
                "title": f"Title {i}",
                "summary": ("word " * 400),
                "date": "2026-08-07",
            }
            for i in range(20)
        ]
        dump = format_news_articles(articles)
        self.assertLessEqual(len(dump), 8000)
        self.assertIn("1) Title 0", dump)
        self.assertNotIn("....", dump)
        self.assertLess(dump.count("\nDate:"), 9)


if __name__ == "__main__":
    unittest.main()
