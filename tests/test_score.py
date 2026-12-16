"""Tests for score.py. Reads ground_truth only through check_stage2 helpers."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from score import score_run


class ScoreTests(unittest.TestCase):
    def test_perfect_run_has_full_precision(self):
        matched = [
            {"line_id": "BL-A", "invoice_id": "INV-1", "method": "rule"},
            {"line_id": "BL-B", "invoice_id": "INV-2", "method": "model"},
        ]
        review = [
            {"line_id": "BL-C", "invoice_id": "", "method": "model", "reason_code": "no_suggestion"},
        ]
        truth = {
            "BL-A": {
                "case_type": "exact_invoice_number",
                "expected_invoice_ids": "INV-1",
                "expected_disposition": "auto_match",
            },
            "BL-B": {
                "case_type": "customer_and_amount",
                "expected_invoice_ids": "INV-2",
                "expected_disposition": "auto_match",
            },
            "BL-C": {
                "case_type": "partial_payment",
                "expected_invoice_ids": "INV-3",
                "expected_disposition": "review",
            },
        }
        report = score_run(matched, review, truth)
        self.assertEqual(report["auto_match_precision"], 1.0)
        self.assertEqual(report["handled_share"], 2 / 3)
        self.assertEqual(report["wrong_matches"], [])
        self.assertEqual(report["missed_auto_matches"], [])

    def test_wrong_and_missed_are_listed(self):
        matched = [
            {"line_id": "BL-A", "invoice_id": "INV-WRONG", "method": "model"},
        ]
        review = [
            {"line_id": "BL-B", "invoice_id": "", "method": "model", "reason_code": "no_suggestion"},
        ]
        truth = {
            "BL-A": {
                "case_type": "messy_memo",
                "expected_invoice_ids": "INV-1",
                "expected_disposition": "auto_match",
            },
            "BL-B": {
                "case_type": "customer_and_amount",
                "expected_invoice_ids": "INV-2",
                "expected_disposition": "auto_match",
            },
        }
        report = score_run(matched, review, truth)
        self.assertEqual(report["auto_match_precision"], 0.0)
        self.assertEqual(len(report["wrong_matches"]), 1)
        self.assertEqual(report["wrong_matches"][0]["line_id"], "BL-A")
        self.assertEqual(len(report["missed_auto_matches"]), 2)
        missed_ids = {item["line_id"] for item in report["missed_auto_matches"]}
        self.assertEqual(missed_ids, {"BL-A", "BL-B"})


if __name__ == "__main__":
    unittest.main()
