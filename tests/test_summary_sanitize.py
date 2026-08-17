import csv
import unittest
from pathlib import Path
from types import SimpleNamespace

from helpers.summary_sanitize import (
    assemble_forecast_summary,
    clip_news_summary,
    is_incomplete_openai_response,
    sanitize_forecast_summary,
)


CSV_PATH = Path(
    "/home/ubuntu/.cursor/projects/workspace/uploads/ai_forecast_data_12_aug_9dc9.csv"
)


class SanitizeForecastSummaryTests(unittest.TestCase):
    def test_strips_dot_runs_keeps_sentence_period(self):
        raw = (
            "Prices should remain near USD 3,100-3,200/t as disrupted Gulf "
            "output, China's capacity ceiling and a projected global deficit "
            "offset smelter restarts and weak manufacturing demand"
            ".............................................."
        )
        cleaned = sanitize_forecast_summary(raw)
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
        )
        cleaned = sanitize_forecast_summary(raw)
        self.assertIn("Long-term Outlook", cleaned)
        self.assertNotIn("European steel", cleaned)
        self.assertNotIn("π", cleaned)

    def test_csv_ai_row_becomes_analysis_only(self):
        if not CSV_PATH.exists():
            self.skipTest("uploaded CSV not present")
        with CSV_PATH.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        raw = next(row for row in rows if row["id"] == "1321")["summary"]
        cleaned = sanitize_forecast_summary(raw)
        self.assertNotIn("....", cleaned)
        self.assertIn("Short-term Outlook", cleaned)
        self.assertIn("Long-term Outlook", cleaned)
        self.assertTrue(cleaned.rstrip().endswith("demand."))
        self.assertNotIn("scrap and secondary hub", cleaned)

    def test_assemble_locks_long_term_from_original(self):
        if not CSV_PATH.exists():
            self.skipTest("uploaded CSV not present")
        with CSV_PATH.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        original = next(row for row in rows if row["id"] == "1177")["summary"]
        polluted = next(row for row in rows if row["id"] == "1321")["summary"]
        assembled = assemble_forecast_summary(polluted, original)
        self.assertNotIn("....", assembled)
        self.assertNotIn("scrap and secondary hub", assembled)
        self.assertNotIn("π", assembled)
        self.assertIn("Prices should remain near USD 3,100-3,200/t", assembled)
        self.assertIn("fall steadily", assembled)
        long_part = assembled.split("Long-term Outlook", 1)[1]
        self.assertNotIn("Rhine", long_part)

    def test_incomplete_status_is_detected(self):
        response = SimpleNamespace(
            status="incomplete",
            incomplete_details=SimpleNamespace(reason="max_output_tokens"),
            output_text="Short-term Outlook\nΩ Prices will fall.",
        )
        self.assertTrue(is_incomplete_openai_response(response))

    def test_dot_padding_counts_as_incomplete(self):
        response = SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text="demand.....................",
        )
        self.assertTrue(is_incomplete_openai_response(response))

    def test_clip_news_does_not_add_dots(self):
        text = "word " * 300
        clipped = clip_news_summary(text, max_chars=40)
        self.assertLessEqual(len(clipped), 40)
        self.assertNotIn("....", clipped)


if __name__ == "__main__":
    unittest.main()
