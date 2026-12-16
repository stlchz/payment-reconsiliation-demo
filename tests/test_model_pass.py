"""Tests for model-output parsing and validation. No API calls."""

import os
import sys
import tempfile
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prompts import build_prompt
from reconcile import candidates, load_env, model_match, parse_model_output


CANDIDATES = ["INV-1012", "INV-1018"]


class ParseModelOutputTests(unittest.TestCase):
    def test_valid_json(self):
        parsed = parse_model_output(
            '{"invoice_id": "INV-1012", "confidence": 0.91, "reason": "Number matches."}',
            CANDIDATES,
        )
        self.assertEqual(parsed["invoice_id"], "INV-1012")
        self.assertEqual(parsed["confidence"], 0.91)
        self.assertEqual(parsed["reason"], "Number matches.")

    def test_null_invoice_is_valid(self):
        parsed = parse_model_output(
            '{"invoice_id": null, "confidence": 0.2, "reason": "No clear match."}',
            CANDIDATES,
        )
        self.assertIsNone(parsed["invoice_id"])

    def test_fenced_json_is_accepted(self):
        parsed = parse_model_output(
            '```json\n{"invoice_id": "INV-1018", "confidence": 1, "reason": "Amount matches."}\n```',
            CANDIDATES,
        )
        self.assertEqual(parsed["invoice_id"], "INV-1018")

    def test_rejects_non_json(self):
        self.assertIsNone(parse_model_output("INV-1012 looks right", CANDIDATES))

    def test_rejects_missing_field(self):
        self.assertIsNone(parse_model_output('{"invoice_id": "INV-1012", "confidence": 0.9}', CANDIDATES))

    def test_rejects_confidence_outside_range(self):
        self.assertIsNone(
            parse_model_output(
                '{"invoice_id": "INV-1012", "confidence": 1.2, "reason": "Too sure."}',
                CANDIDATES,
            )
        )
        self.assertIsNone(
            parse_model_output(
                '{"invoice_id": "INV-1012", "confidence": -0.1, "reason": "Too low."}',
                CANDIDATES,
            )
        )

    def test_accepts_invoice_outside_candidates_for_decide(self):
        # decide() check 2 rejects off-shortlist ids; parsing lets them through.
        parsed = parse_model_output(
            '{"invoice_id": "INV-9999", "confidence": 0.9, "reason": "Not offered."}',
            CANDIDATES,
        )
        self.assertEqual(parsed["invoice_id"], "INV-9999")

    def test_rejects_boolean_confidence(self):
        self.assertIsNone(
            parse_model_output(
                '{"invoice_id": null, "confidence": true, "reason": "Not a number."}',
                CANDIDATES,
            )
        )

    def test_retry_then_review_on_bad_output(self):
        calls = {"count": 0}

        def bad_ask(prompt, dry_run=False, line=None, candidate_list=None, **_kwargs):
            calls["count"] += 1
            return "not json"

        line = {
            "line_id": "BL-TEST",
            "posted_date": "2026-03-13",
            "amount": Decimal("273.50"),
            "payer": "LUME ART",
            "memo": "pmt 1012 LUME ART",
        }
        invoices = [{
            "invoice_id": "INV-1012",
            "customer": "Lumen Art Studio",
            "invoice_date": "2026-03-03",
            "amount": Decimal("273.50"),
            "open_balance": Decimal("273.50"),
            "status": "open",
        }]
        result = model_match(line, invoices, dry_run=True, ask=bad_ask)
        self.assertEqual(calls["count"], 2)
        self.assertEqual(result["disposition"], "review")
        self.assertIsNone(result["invoice_id"])

    def test_candidates_include_bare_number_match(self):
        line = {
            "line_id": "BL-008",
            "posted_date": "2026-03-13",
            "amount": Decimal("273.50"),
            "payer": "LUME ART",
            "memo": "pmt 1012 LUME ART",
        }
        invoices = [
            {
                "invoice_id": "INV-1012",
                "customer": "Lumen Art Studio",
                "invoice_date": "2026-03-03",
                "amount": Decimal("273.50"),
                "open_balance": Decimal("273.50"),
                "status": "open",
            },
            {
                "invoice_id": "INV-1001",
                "customer": "Westfield Yoga",
                "invoice_date": "2026-03-09",
                "amount": Decimal("403.25"),
                "open_balance": Decimal("403.25"),
                "status": "open",
            },
        ]
        ids = [invoice["invoice_id"] for invoice in candidates(line, invoices)]
        self.assertIn("INV-1012", ids)
        self.assertNotIn("INV-1001", ids)

    def test_prompt_asks_for_json_only(self):
        line = {
            "line_id": "BL-008",
            "posted_date": "2026-03-13",
            "amount": Decimal("273.50"),
            "payer": "LUME ART",
            "memo": "pmt 1012 LUME ART",
        }
        prompt = build_prompt(line, [])
        self.assertIn("JSON only", prompt)
        self.assertIn("invoice_id", prompt)

    def test_load_env_does_not_override_existing_value(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, ".env")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("RECON_MODEL=from-file\n")
            os.environ["RECON_MODEL"] = "from-shell"
            load_env(path)
            self.assertEqual(os.environ["RECON_MODEL"], "from-shell")
            del os.environ["RECON_MODEL"]


if __name__ == "__main__":
    unittest.main()
