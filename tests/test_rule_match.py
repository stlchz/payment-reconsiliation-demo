"""Unit tests for rule_match. These use small fixtures and need no API key."""

import os
import sys
import unittest
from decimal import Decimal

# Tests live in tests/, so the project folder must be on the import path.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reconcile import load_data, rule_match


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


def line(amount, memo, payer="Northwind Bakery"):
    return {
        "line_id": "BL-TEST",
        "posted_date": "2026-03-10",
        "amount": Decimal(amount),
        "payer": payer,
        "memo": memo,
    }


class RuleMatchTests(unittest.TestCase):
    def setUp(self):
        self.invoices = [
            invoice("INV-1001", "150.00"),
            invoice("INV-1002", "275.50", customer="Northwind Books"),
            invoice("INV-1003", "420.00", status="paid"),
        ]

    def test_exact_match(self):
        result = rule_match(line("150.00", "PAYMENT INV-1001 NORTHWIND BAKERY"), self.invoices)
        self.assertIsNotNone(result)
        self.assertEqual(result["invoice_id"], "INV-1001")
        self.assertEqual(result["method"], "rule")
        self.assertIn("reason", result)

    def test_lowercase_and_extra_spaces(self):
        result = rule_match(line("150.00", "payment inv - 1001"), self.invoices)
        self.assertIsNotNone(result)
        self.assertEqual(result["invoice_id"], "INV-1001")

    def test_unknown_invoice_id(self):
        result = rule_match(line("150.00", "PAYMENT INV-9999"), self.invoices)
        self.assertIsNone(result)

    def test_partial_amount_mismatch(self):
        result = rule_match(line("75.00", "PART PAYMENT INV-1001"), self.invoices)
        self.assertIsNone(result)

    def test_over_amount_mismatch(self):
        result = rule_match(line("175.00", "PAYMENT INV-1001 WITH CREDIT"), self.invoices)
        self.assertIsNone(result)

    def test_memo_with_no_invoice_id(self):
        result = rule_match(line("150.00", "ACH CREDIT"), self.invoices)
        self.assertIsNone(result)

    def test_invoice_not_open(self):
        result = rule_match(line("420.00", "PAYMENT INV-1003 NORTHWIND BAKERY"), self.invoices)
        self.assertIsNone(result)

    def test_two_invoice_ids_are_left_for_later(self):
        result = rule_match(line("425.50", "PAYMENT INV-1001 AND INV-1002"), self.invoices)
        self.assertIsNone(result)

    def test_load_data_parses_money_as_decimal(self):
        invoices, bank_lines = load_data()
        self.assertGreater(len(invoices), 0)
        self.assertEqual(len(bank_lines), 50)
        self.assertIsInstance(invoices[0]["amount"], Decimal)
        self.assertIsInstance(invoices[0]["open_balance"], Decimal)
        self.assertIsInstance(bank_lines[0]["amount"], Decimal)


if __name__ == "__main__":
    unittest.main()
