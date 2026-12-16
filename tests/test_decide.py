"""Unit tests for decide() and stub modes. These need no API."""

import json
import os
import sys
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reconcile import (
    decide,
    dry_run_answer,
    load_data,
    nearest_invoice_by_amount,
    rule_match,
    run_model_pass,
)


def invoice(invoice_id="INV-1001", balance="150.00", status="open", customer="Northwind Bakery"):
    amount = Decimal(balance)
    return {
        "invoice_id": invoice_id,
        "customer": customer,
        "invoice_date": "2026-03-01",
        "amount": amount,
        "open_balance": amount,
        "status": status,
    }


def line(amount="150.00", line_id="BL-TEST", memo="PAYMENT INV-1001"):
    return {
        "line_id": line_id,
        "posted_date": "2026-03-10",
        "amount": Decimal(amount),
        "payer": "Northwind Bakery",
        "memo": memo,
    }


def model_proposal(invoice_id="INV-1001", confidence=0.95):
    return {
        "method": "model",
        "invoice_id": invoice_id,
        "confidence": confidence,
        "reason": "Model chose this invoice.",
        "failed": False,
    }


def rule_proposal(invoice_id="INV-1001"):
    return {
        "method": "rule",
        "invoice_id": invoice_id,
        "confidence": None,
        "reason": "Rule matched this invoice.",
        "failed": False,
    }


class DecideTests(unittest.TestCase):
    def setUp(self):
        self.invoices = [invoice()]
        self.candidates = ["INV-1001"]

    def test_check_1_model_returned_no_invoice_is_review(self):
        result = decide(line(), model_proposal(invoice_id=None), self.invoices, set(), self.candidates)
        self.assertEqual(result["outcome"], "review")
        self.assertEqual(result["reason_code"], "no_suggestion")
        self.assertEqual(result["reason"], "Model returned no invoice.")
        self.assertEqual(result["check"], "1:no_suggestion")

    def test_check_1_multi_invoice_memo_uses_multiple_invoices_code(self):
        invoices = [invoice("INV-1001"), invoice("INV-1002", customer="Northwind Books")]
        result = decide(
            line(memo="PAYMENT INV-1001 AND INV-1002"),
            model_proposal(invoice_id=None),
            invoices,
            set(),
            ["INV-1001", "INV-1002"],
        )
        self.assertEqual(result["outcome"], "review")
        self.assertEqual(result["reason_code"], "multiple_invoices")
        self.assertEqual(result["check"], "1:multiple_invoices")

    def test_check_2_invoice_not_on_shortlist_goes_to_review(self):
        result = decide(
            line(),
            model_proposal(invoice_id="INV-1001"),
            self.invoices,
            set(),
            ["INV-1002"],
        )
        self.assertEqual(result["outcome"], "review")
        self.assertEqual(result["reason_code"], "not_on_shortlist")
        self.assertEqual(result["reason"], "Invoice is not on the candidate shortlist.")

    def test_check_3_invoice_not_open_goes_to_review(self):
        result = decide(
            line(),
            model_proposal(),
            [invoice(status="paid")],
            set(),
            self.candidates,
        )
        self.assertEqual(result["outcome"], "review")
        self.assertEqual(result["reason_code"], "not_open")
        self.assertEqual(result["reason"], "Invoice is not open.")

    def test_check_4_amount_mismatch_goes_to_review(self):
        result = decide(line("75.00"), model_proposal(), self.invoices, set(), self.candidates)
        self.assertEqual(result["outcome"], "review")
        self.assertEqual(result["reason_code"], "amount_differs")
        self.assertEqual(result["reason"], "Payment amount does not equal the open balance.")

    def test_check_5_already_matched_goes_to_review(self):
        result = decide(line(), model_proposal(), self.invoices, {"INV-1001"}, self.candidates)
        self.assertEqual(result["outcome"], "review")
        self.assertEqual(result["reason_code"], "duplicate")
        self.assertEqual(result["reason"], "Invoice was already matched earlier in this run.")

    def test_check_6_amount_over_limit_goes_to_review(self):
        invoices = [invoice(balance="10000.01")]
        result = decide(line("10000.01"), model_proposal(), invoices, set(), self.candidates)
        self.assertEqual(result["outcome"], "review")
        self.assertEqual(result["reason_code"], "amount_over_limit")
        self.assertEqual(result["reason"], "Payment amount is over 10000.")

    def test_check_7_low_confidence_goes_to_review(self):
        result = decide(
            line(),
            model_proposal(confidence=0.89),
            self.invoices,
            set(),
            self.candidates,
            threshold=0.9,
        )
        self.assertEqual(result["outcome"], "review")
        self.assertEqual(result["reason_code"], "low_confidence")
        self.assertEqual(result["reason"], "Confidence is below the threshold.")

    def test_passing_model_proposal_is_matched(self):
        result = decide(
            line(),
            model_proposal(confidence=0.90),
            self.invoices,
            set(),
            self.candidates,
            threshold=0.9,
        )
        self.assertEqual(result["outcome"], "match")
        self.assertIsNone(result["reason_code"])

    def test_rule_match_skips_checks_1_2_and_7(self):
        # A rule match has no shortlist and no confidence, and still matches.
        result = decide(line(), rule_proposal(), self.invoices, set(), candidate_ids=None)
        self.assertEqual(result["outcome"], "match")

    def test_rule_match_still_uses_checks_3_to_6(self):
        closed = decide(line(), rule_proposal(), [invoice(status="paid")], set())
        self.assertEqual(closed["reason_code"], "not_open")
        mismatch = decide(line("10.00"), rule_proposal(), self.invoices, set())
        self.assertEqual(mismatch["reason_code"], "amount_differs")
        again = decide(line(), rule_proposal(), self.invoices, {"INV-1001"})
        self.assertEqual(again["reason_code"], "duplicate")
        over = decide(line("10000.01"), rule_proposal(), [invoice(balance="10000.01")], set())
        self.assertEqual(over["reason_code"], "amount_over_limit")

    def test_first_failure_wins(self):
        # No invoice wins over a later amount problem.
        no_invoice = decide(
            line("75.00"),
            model_proposal(invoice_id=None, confidence=0.1),
            self.invoices,
            {"INV-1001"},
            self.candidates,
        )
        self.assertEqual(no_invoice["reason_code"], "no_suggestion")

        # Not on the shortlist wins over a closed invoice.
        shortlist = decide(
            line(),
            model_proposal(),
            [invoice(status="paid")],
            set(),
            ["INV-9999"],
        )
        self.assertEqual(shortlist["reason_code"], "not_on_shortlist")

        # Not open wins over an amount mismatch.
        closed = decide(
            line("75.00"),
            model_proposal(),
            [invoice(status="paid")],
            set(),
            self.candidates,
        )
        self.assertEqual(closed["reason_code"], "not_open")

        # Amount mismatch wins over an earlier match.
        amount = decide(line("75.00"), model_proposal(), self.invoices, {"INV-1001"}, self.candidates)
        self.assertEqual(amount["reason_code"], "amount_differs")

        # An earlier match wins over the amount limit.
        invoices = [invoice(balance="10000.01")]
        earlier = decide(
            line("10000.01"),
            model_proposal(confidence=0.1),
            invoices,
            {"INV-1001"},
            self.candidates,
        )
        self.assertEqual(earlier["reason_code"], "duplicate")

        # The amount limit wins over low confidence.
        over = decide(
            line("10000.01"),
            model_proposal(confidence=0.1),
            invoices,
            set(),
            self.candidates,
        )
        self.assertEqual(over["reason_code"], "amount_over_limit")

    def test_failed_model_call_goes_to_review(self):
        proposal = model_proposal(invoice_id=None)
        proposal["failed"] = True
        proposal["reason"] = "Model call failed after one retry."
        result = decide(line(), proposal, self.invoices, set(), self.candidates)
        self.assertEqual(result["outcome"], "review")
        self.assertEqual(result["reason_code"], "call_failed")
        self.assertEqual(result["reason"], "Model call failed after one retry.")


class ParallelDryRunTests(unittest.TestCase):
    def test_parallel_and_sequential_dry_runs_match(self):
        invoices, bank_lines = load_data()
        leftovers = [row for row in bank_lines if rule_match(row, invoices) is None]
        sequential = run_model_pass(leftovers, invoices, dry_run=True, parallel=False)
        parallel = run_model_pass(leftovers, invoices, dry_run=True, parallel=True)

        def summary(rows):
            return [
                (row["line_id"], row["invoice_id"], row["confidence"], row["reason"], row["disposition"])
                for row in rows
            ]

        self.assertEqual(summary(sequential), summary(parallel))
        self.assertEqual([row["line_id"] for row in parallel], sorted(row["line_id"] for row in parallel))


class AdversarialStubTests(unittest.TestCase):
    def test_adversarial_stub_picks_nearest_by_amount(self):
        invoices = [
            invoice("INV-1001", "100.00"),
            invoice("INV-1002", "210.00", customer="Northwind Books"),
            invoice("INV-1003", "150.00", customer="Cedar Lane Dental"),
        ]
        answer = json.loads(
            dry_run_answer(
                line("148.00"),
                candidate_list=[],
                invoices=invoices,
                stub_mode="adversarial",
            )
        )
        self.assertEqual(answer["invoice_id"], "INV-1003")
        self.assertEqual(answer["confidence"], 0.99)
        self.assertEqual(nearest_invoice_by_amount(line("148.00"), invoices)["invoice_id"], "INV-1003")

    def test_adversarial_stub_tie_breaks_on_invoice_id(self):
        invoices = [
            invoice("INV-1002", "150.00", customer="Northwind Books"),
            invoice("INV-1001", "150.00"),
        ]
        chosen = nearest_invoice_by_amount(line("150.00"), invoices)
        self.assertEqual(chosen["invoice_id"], "INV-1001")

    def test_adversarial_model_pass_needs_no_api(self):
        invoices, bank_lines = load_data()
        leftovers = [row for row in bank_lines if rule_match(row, invoices) is None][:3]
        results = run_model_pass(
            leftovers,
            invoices,
            dry_run=True,
            parallel=False,
            stub_mode="adversarial",
        )
        self.assertEqual(len(results), 3)
        for row in results:
            self.assertIsNotNone(row["invoice_id"])
            self.assertEqual(row["confidence"], 0.99)
            self.assertFalse(row["failed"])


if __name__ == "__main__":
    unittest.main()
