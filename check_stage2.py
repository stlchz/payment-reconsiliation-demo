"""Check stage 2 rule matches against ground_truth.csv.

Only lines the rules matched are compared. reconcile.py itself does not
read ground_truth.csv.
"""

import csv
import os

from reconcile import invoice_id_in_memo, load_data, rule_match

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TRUTH_PATH = os.path.join(BASE_DIR, "data", "ground_truth.csv")


def load_truth():
    with open(TRUTH_PATH, newline="", encoding="utf-8") as handle:
        return {row["line_id"]: row for row in csv.DictReader(handle)}


def leftover_reason(line, invoices):
    """Explain why rule_match left this line unmatched."""
    found = []
    for invoice in invoices:
        if invoice_id_in_memo(line["memo"], invoice["invoice_id"]):
            found.append(invoice)

    if len(found) == 0:
        return "No existing invoice id was found in the memo."
    if len(found) > 1:
        ids = ", ".join(invoice["invoice_id"] for invoice in found)
        return f"Memo names more than one invoice: {ids}."

    invoice = found[0]
    if invoice["status"] != "open":
        return f"{invoice['invoice_id']} is not open."
    if line["amount"] != invoice["open_balance"]:
        return (
            f"Amount {line['amount']} does not equal "
            f"{invoice['invoice_id']} open balance {invoice['open_balance']}."
        )
    return "Left unmatched."


def main():
    invoices, bank_lines = load_data()
    truth = load_truth()

    matched = []
    leftover = []
    for line in bank_lines:
        result = rule_match(line, invoices)
        if result is None:
            leftover.append((line, leftover_reason(line, invoices)))
        else:
            matched.append((line, result))

    print(f"Lines matched: {len(matched)}")
    print(f"Lines left over: {len(leftover)}")

    wrong = []
    not_auto = []
    for line, result in matched:
        expected = truth[line["line_id"]]
        if result["invoice_id"] != expected["expected_invoice_ids"]:
            wrong.append((line, result, expected))
        if expected["expected_disposition"] != "auto_match":
            not_auto.append((line, result, expected))

    print(f"Wrong matches: {len(wrong)}")
    for line, result, expected in wrong:
        print(
            f"  {line['line_id']} matched {result['invoice_id']}, "
            f"expected {expected['expected_invoice_ids'] or '(none)'} "
            f"({expected['case_type']})"
        )

    print(f"Matched lines whose expected outcome is not auto-match: {len(not_auto)}")
    for line, result, expected in not_auto:
        print(
            f"  {line['line_id']} matched {result['invoice_id']}, "
            f"expected {expected['expected_disposition']} "
            f"({expected['case_type']})"
        )

    print("5 matched lines:")
    for line, result in matched[:5]:
        print(
            f"  {line['line_id']} -> {result['invoice_id']} | {line['memo']} | {result['reason']}"
        )

    print("5 leftover lines:")
    for line, reason in leftover[:5]:
        print(f"  {line['line_id']} | {line['memo']} | {reason}")


if __name__ == "__main__":
    main()
