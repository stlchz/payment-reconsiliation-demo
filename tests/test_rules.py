"""One unit test per stage 2 rule.

Fixtures are small and hand-made. These tests make no API calls.
"""

import os
import sys
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reconcile import rule_match


def invoice(invoice_id, balance, status="open", customer="Northwind Bakery"):
    amount = Decimal(balance)
    return {
        "invoice_id": invoice_id,
        "customer": customer,
        "invoice_date": "2026-03-01",
        "amount": amount,
        "open_balance": amount,
        "status": status,
    }


def line(amount, memo, payer="Northwind Bakery", line_id="BL-TEST"):
    return {
        "line_id": line_id,
        "posted_date": "2026-03-10",
        "amount": Decimal(amount),
        "payer": payer,
        "memo": memo,
    }


class Stage2RuleTests(unittest.TestCase):
    def setUp(self):
        self.invoices = [
            invoice("INV-1001", "150.00"),
            invoice("INV-1002", "275.50", customer="Northwind Books"),
            invoice("INV-1003", "420.00", status="paid", customer="Cedar Lane Dental"),
            invoice("INV-10010", "88.00", customer="Pinecone Toys"),
        ]

    def test_rule_1_memo_must_contain_an_existing_invoice_id(self):
        matched = rule_match(line("150.00", "PAYMENT INV-1001 NORTHWIND BAKERY"), self.invoices)
        self.assertIsNotNone(matched)
        self.assertEqual(matched["invoice_id"], "INV-1001")
        self.assertEqual(matched["method"], "rule")

        # An id that is not in the invoice list is not a match.
        self.assertIsNone(rule_match(line("150.00", "PAYMENT INV-9999"), self.invoices))

    def test_rule_2_lowercase_spaces_and_missing_hyphen_still_count(self):
        variants = [
            "inv-1001",
            "INV - 1001",
            "inv- 1001",
            "inv 1001",
            "inv1001",
            "payment INV-1001",
        ]
        for memo in variants:
            result = rule_match(line("150.00", memo), self.invoices)
            self.assertIsNotNone(result, memo)
            self.assertEqual(result["invoice_id"], "INV-1001", memo)

    def test_rule_3_bare_invoice_number_does_not_count(self):
        self.assertIsNone(rule_match(line("150.00", "pmt 1001 NORTH"), self.invoices))
        self.assertIsNone(rule_match(line("150.00", "ref 1001"), self.invoices))
        self.assertIsNone(rule_match(line("150.00", "#1001"), self.invoices))

    def test_rule_4_invoice_id_must_be_the_whole_id(self):
        # INV-1001 must not match a memo that only names INV-10010.
        result = rule_match(line("88.00", "PAYMENT INV-10010 PINECONE TOYS"), self.invoices)
        self.assertIsNotNone(result)
        self.assertEqual(result["invoice_id"], "INV-10010")

        # A longer number is a different id, so INV-1001 is not found here.
        self.assertIsNone(rule_match(line("150.00", "PAYMENT INV-10011"), self.invoices))

    def test_rule_5_exactly_one_existing_invoice_id(self):
        self.assertIsNone(rule_match(line("150.00", "ACH CREDIT"), self.invoices))
        self.assertIsNone(
            rule_match(line("425.50", "PAYMENT INV-1001 AND INV-1002"), self.invoices)
        )
        # The same id written twice is still one invoice, so it can match.
        twice = rule_match(line("150.00", "INV-1001 payment INV-1001"), self.invoices)
        self.assertIsNotNone(twice)
        self.assertEqual(twice["invoice_id"], "INV-1001")

    def test_rule_6_unknown_invoice_id_does_not_count(self):
        self.assertIsNone(rule_match(line("150.00", "PAYMENT INV-9999"), self.invoices))
        # An unknown id beside a real one leaves exactly one existing id.
        result = rule_match(line("150.00", "PAYMENT INV-9999 AND INV-1001"), self.invoices)
        self.assertIsNotNone(result)
        self.assertEqual(result["invoice_id"], "INV-1001")

    def test_rule_7_invoice_must_be_open(self):
        self.assertIsNone(
            rule_match(line("420.00", "PAYMENT INV-1003 CEDAR LANE DENTAL"), self.invoices)
        )
        closed = [invoice("INV-1001", "150.00", status="closed")]
        self.assertIsNone(rule_match(line("150.00", "PAYMENT INV-1001"), closed))

    def test_rule_8_amount_must_equal_open_balance(self):
        self.assertIsNone(rule_match(line("75.00", "PART PAYMENT INV-1001"), self.invoices))
        self.assertIsNone(rule_match(line("175.00", "PAYMENT INV-1001 WITH CREDIT"), self.invoices))
        # One cent off is still a mismatch.
        self.assertIsNone(rule_match(line("150.01", "PAYMENT INV-1001"), self.invoices))
        exact = rule_match(line("150.00", "PAYMENT INV-1001"), self.invoices)
        self.assertEqual(exact["invoice_id"], "INV-1001")

    def test_rule_9_customer_and_amount_alone_do_not_match(self):
        # Same customer and the exact open balance, but no invoice id in the memo.
        self.assertIsNone(
            rule_match(line("150.00", "ACH CREDIT", payer="Northwind Bakery"), self.invoices)
        )
        self.assertIsNone(
            rule_match(line("275.50", "ONLINE TRANSFER", payer="Northwind Books"), self.invoices)
        )

    def test_rule_10_duplicate_lines_are_checked_separately(self):
        first = line("150.00", "PAYMENT INV-1001 NORTHWIND BAKERY", line_id="BL-A")
        second = line("150.00", "PAYMENT INV-1001 NORTHWIND BAKERY", line_id="BL-B")

        first_result = rule_match(first, self.invoices)
        second_result = rule_match(second, self.invoices)

        # Each call sees only that line, so both payments match the same invoice.
        self.assertEqual(first_result["invoice_id"], "INV-1001")
        self.assertEqual(second_result["invoice_id"], "INV-1001")


if __name__ == "__main__":
    unittest.main()
