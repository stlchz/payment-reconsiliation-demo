"""Match bank statement lines to open invoices.

Stage 2 covers loading the input files and the deterministic rules.
reconcile.py never reads ground_truth.csv; that file is only for scoring.
"""

import csv
import os
import re
from decimal import Decimal

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")


def load_data(data_dir=DATA_DIR):
    """Read invoices and bank lines. Money is Decimal so cents stay exact."""
    invoices = []
    with open(os.path.join(data_dir, "invoices.csv"), newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            invoices.append({
                "invoice_id": row["invoice_id"],
                "customer": row["customer"],
                "invoice_date": row["invoice_date"],
                "amount": Decimal(row["amount"]),
                "open_balance": Decimal(row["open_balance"]),
                "status": row["status"],
            })

    bank_lines = []
    with open(os.path.join(data_dir, "bank_lines.csv"), newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            bank_lines.append({
                "line_id": row["line_id"],
                "posted_date": row["posted_date"],
                "amount": Decimal(row["amount"]),
                "payer": row["payer"],
                "memo": row["memo"],
            })

    return invoices, bank_lines


def invoice_id_in_memo(memo, invoice_id):
    """True when the memo contains this invoice id.

    Lowercase and extra spaces around the hyphen are treated as the same id,
    because those differences are trivial. The match must be the whole id,
    so INV-1001 does not also match INV-10010.
    """
    parts = invoice_id.upper().split("-", 1)
    if len(parts) != 2:
        return False
    prefix, number = parts
    pattern = (
        r"(?<![A-Z0-9])"
        + re.escape(prefix)
        + r"\s*-?\s*"
        + re.escape(number)
        + r"(?![0-9])"
    )
    return re.search(pattern, memo.upper()) is not None


def rule_match(line, invoices):
    """Auto-match only a clear invoice id with an equal open balance.

    Returns {"invoice_id", "method", "reason"} or None.
    None means the line should fall through to the later model pass.
    """
    found = []
    for invoice in invoices:
        if invoice_id_in_memo(line["memo"], invoice["invoice_id"]):
            found.append(invoice)

    # Two invoice ids in one memo is a multi-invoice payment, not a safe auto-match.
    if len(found) != 1:
        return None

    invoice = found[0]
    if invoice["status"] != "open":
        return None
    if line["amount"] != invoice["open_balance"]:
        return None

    return {
        "invoice_id": invoice["invoice_id"],
        "method": "rule",
        "reason": "Memo contains this open invoice id and the amount equals the open balance.",
    }


def main():
    invoices, bank_lines = load_data()
    handled = 0
    leftover = 0
    for line in bank_lines:
        result = rule_match(line, invoices)
        if result is None:
            leftover += 1
        else:
            handled += 1

    print(f"Bank lines: {len(bank_lines)}")
    print(f"Handled by rules: {handled}")
    print(f"Left for later: {leftover}")


if __name__ == "__main__":
    main()
