"""Generate fictional reconciliation data for the demo.

Writes three files under data/:
  invoices.csv      open invoices
  bank_lines.csv    bank statement lines to match
  ground_truth.csv  the right answer for each bank line (used only by score.py)

The random seed is fixed, so every run writes the same files.
"""

import csv
import os
import random
from datetime import date, timedelta

SEED = 42

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

# Invented names only. A few start with the same word so a payer name
# alone is not always enough to pick the customer.
CUSTOMERS = [
    "Northwind Bakery",
    "Northwind Books",
    "Cedar Lane Dental",
    "Blue Harbor Kayaks",
    "Maple Street Florist",
    "Oakridge Plumbing",
    "Silver Pine Cafe",
    "Red Barn Hardware",
    "Lumen Art Studio",
    "Harbor Light Books",
    "Pinecone Toys",
    "Westfield Yoga",
]

# Exact counts add up to 50 bank lines. The brief asked for approximate
# counts; these are the concrete numbers used for the demo.
CASE_COUNTS = {
    "exact_invoice_number": 14,
    "messy_memo": 10,
    "partial_payment": 6,
    "customer_and_amount": 6,
    "overpayment": 3,
    "duplicate_payment": 2,
    "multi_invoice": 3,
    "no_matching_invoice": 6,
}

# Shared amounts across different customers, so amount alone is ambiguous.
SIMILAR_AMOUNTS = [150.00, 275.50, 420.00]

UNKNOWN_PAYERS = [
    "Quill & Compass Ltd",
    "Meadowbrook Ceramics",
    "Tidepool Snacks",
    "Copper Kite Games",
    "Willow Desk Co",
    "Saffron Lane Market",
]


def money(value):
    """Round to cents and format with two decimals, as money columns should."""
    return f"{round(value, 2):.2f}"


def short_name(customer):
    """Abbreviate a customer name the way a bank memo often does."""
    words = customer.split()
    return " ".join(word[:4].upper() for word in words[:2])


def messy_memo(style_index, invoice):
    """Memo that hides the invoice id in an abbreviated or reformatted form."""
    number = invoice["invoice_id"].replace("INV-", "")
    short = short_name(invoice["customer"])
    styles = [
        f"pmt {number} {short}",
        f"inv{number} thanks",
        f"{short} ref {number}",
        f"transfer inv {number}",
        f"ACH {short} #{number}",
    ]
    return styles[style_index % len(styles)]


def build():
    rng = random.Random(SEED)
    invoices = []
    # Lines are built before invoice ids are final, so each line keeps
    # references to the invoice dicts it belongs to.
    pending_lines = []
    next_temp = 1

    def add_invoice(customer, amount, issued):
        nonlocal next_temp
        invoice = {
            "invoice_id": f"TMP-{next_temp:03d}",
            "customer": customer,
            "invoice_date": issued.isoformat(),
            "amount": money(amount),
            "open_balance": money(amount),
            "status": "open",
        }
        next_temp += 1
        invoices.append(invoice)
        return invoice

    def add_line(case_type, posted, amount, payer, memo, targets, disposition, note, memo_style=None):
        pending_lines.append({
            "case_type": case_type,
            "posted_date": posted.isoformat(),
            "amount": money(amount),
            "payer": payer,
            "memo": memo,
            "memo_style": memo_style,
            "targets": targets,
            "expected_disposition": disposition,
            "note": note,
        })

    start = date(2026, 3, 1)

    def issued_on():
        return start + timedelta(days=rng.randint(0, 20))

    def paid_on(invoice):
        issued = date.fromisoformat(invoice["invoice_date"])
        return issued + timedelta(days=rng.randint(3, 25))

    def random_amount():
        # Cents included, and kept away from the shared similar amounts.
        return rng.randint(40, 980) + rng.choice([0.00, 0.25, 0.50, 0.75, 0.99])

    customers = list(CUSTOMERS)

    # Exact invoice number in the memo, full amount.
    exact_invoices = []
    for i in range(CASE_COUNTS["exact_invoice_number"]):
        customer = customers[i % len(customers)]
        # The first few reuse shared amounts so two customers can owe the same.
        if i < len(SIMILAR_AMOUNTS) * 2:
            amount = SIMILAR_AMOUNTS[i % len(SIMILAR_AMOUNTS)]
        else:
            amount = random_amount()
        invoice = add_invoice(customer, amount, issued_on())
        exact_invoices.append(invoice)
        add_line(
            "exact_invoice_number",
            paid_on(invoice),
            float(invoice["open_balance"]),
            customer,
            "",
            [invoice],
            "auto_match",
            "Memo contains the invoice id and the amount equals the open balance.",
        )

    # Messy or abbreviated memo; still one invoice, full amount.
    for i in range(CASE_COUNTS["messy_memo"]):
        customer = customers[(i + 3) % len(customers)]
        invoice = add_invoice(customer, random_amount(), issued_on())
        add_line(
            "messy_memo",
            paid_on(invoice),
            float(invoice["open_balance"]),
            short_name(customer),
            "",
            [invoice],
            "auto_match",
            "Invoice id is abbreviated or reformatted; amount equals the open balance.",
            memo_style=i,
        )

    # Partial payment: less than the open balance, always review.
    for i in range(CASE_COUNTS["partial_payment"]):
        customer = customers[(i + 1) % len(customers)]
        amount = random_amount()
        invoice = add_invoice(customer, amount, issued_on())
        paid = round(amount * rng.choice([0.25, 0.40, 0.50, 0.60]), 2)
        # A partial payment must stay strictly below the open balance.
        if paid <= 0 or paid >= amount:
            paid = round(amount / 2, 2)
        add_line(
            "partial_payment",
            paid_on(invoice),
            paid,
            customer,
            "",
            [invoice],
            "review",
            "Amount is less than the invoice open balance.",
        )

    # No invoice number, but customer plus amount identifies one invoice.
    for i in range(CASE_COUNTS["customer_and_amount"]):
        customer = customers[(i + 5) % len(customers)]
        invoice = add_invoice(customer, random_amount(), issued_on())
        add_line(
            "customer_and_amount",
            paid_on(invoice),
            float(invoice["open_balance"]),
            customer,
            rng.choice(["ACH CREDIT", "ONLINE TRANSFER", "DEPOSIT", "PAYMENT RECEIVED"]),
            [invoice],
            "auto_match",
            "No invoice id in the memo; customer and amount identify one open invoice.",
        )

    # Overpayment: more than the open balance, always review.
    for i in range(CASE_COUNTS["overpayment"]):
        customer = customers[(i + 2) % len(customers)]
        amount = random_amount()
        invoice = add_invoice(customer, amount, issued_on())
        extra = rng.choice([10.00, 15.50, 25.00])
        add_line(
            "overpayment",
            paid_on(invoice),
            amount + extra,
            customer,
            "",
            [invoice],
            "review",
            "Amount is greater than the invoice open balance.",
        )

    # Duplicate payment of an invoice that an exact line already pays.
    # The later date keeps the duplicate after the original payment.
    for i in range(CASE_COUNTS["duplicate_payment"]):
        original = exact_invoices[i]
        original_date = date.fromisoformat(original["invoice_date"])
        add_line(
            "duplicate_payment",
            original_date + timedelta(days=28),
            float(original["open_balance"]),
            original["customer"],
            "",
            [original],
            "review",
            "Second payment of an invoice already paid by an earlier line.",
        )

    # One payment covering two invoices of the same customer.
    for i in range(CASE_COUNTS["multi_invoice"]):
        customer = customers[(i + 7) % len(customers)]
        first = add_invoice(customer, random_amount(), issued_on())
        second = add_invoice(customer, random_amount(), issued_on())
        total = float(first["open_balance"]) + float(second["open_balance"])
        later = max(paid_on(first), paid_on(second))
        add_line(
            "multi_invoice",
            later,
            total,
            customer,
            "",
            [first, second],
            "review",
            "One payment covers two invoices; always routed to review.",
        )

    # Payment that matches no open invoice.
    for i in range(CASE_COUNTS["no_matching_invoice"]):
        add_line(
            "no_matching_invoice",
            start + timedelta(days=rng.randint(10, 40)),
            random_amount(),
            UNKNOWN_PAYERS[i],
            rng.choice(["MISC CREDIT", "REFUND REVERSAL", "WIRE TRANSFER", "PAYMENT INV-9999"]),
            [],
            "review",
            "No open invoice matches this payer, memo, or amount.",
        )

    # Open invoices that no bank line pays, so the open list is wider
    # than the invoices that receive money. Some reuse the shared amounts.
    for i in range(4):
        customer = customers[(i + 4) % len(customers)]
        if i < 3:
            amount = SIMILAR_AMOUNTS[i % len(SIMILAR_AMOUNTS)]
        else:
            amount = random_amount()
        add_invoice(customer, amount, issued_on())

    # Number invoices after a seeded shuffle so ids are not grouped by case type.
    rng.shuffle(invoices)
    for index, invoice in enumerate(invoices, start=1):
        invoice["invoice_id"] = f"INV-{1000 + index}"

    # Fill memos now that invoice ids are final.
    for line in pending_lines:
        targets = line["targets"]
        case_type = line["case_type"]
        if case_type in ("exact_invoice_number", "duplicate_payment"):
            line["memo"] = f"PAYMENT {targets[0]['invoice_id']} {targets[0]['customer'].upper()}"
        elif case_type == "messy_memo":
            line["memo"] = messy_memo(line["memo_style"], targets[0])
        elif case_type == "partial_payment":
            line["memo"] = f"PART PAYMENT {targets[0]['invoice_id']}"
        elif case_type == "overpayment":
            line["memo"] = f"PAYMENT {targets[0]['invoice_id']} WITH CREDIT"
        elif case_type == "multi_invoice":
            line["memo"] = f"PAYMENT {targets[0]['invoice_id']} AND {targets[1]['invoice_id']}"

    # Statement order: by date, then a stable tie-break.
    pending_lines.sort(key=lambda line: (line["posted_date"], line["case_type"], line["memo"]))

    bank_lines = []
    truth = []
    for index, line in enumerate(pending_lines, start=1):
        line_id = f"BL-{index:03d}"
        bank_lines.append({
            "line_id": line_id,
            "posted_date": line["posted_date"],
            "amount": line["amount"],
            "payer": line["payer"],
            "memo": line["memo"],
        })
        truth.append({
            "line_id": line_id,
            "case_type": line["case_type"],
            "expected_invoice_ids": "|".join(inv["invoice_id"] for inv in line["targets"]),
            "expected_disposition": line["expected_disposition"],
            "note": line["note"],
        })

    invoices.sort(key=lambda invoice: invoice["invoice_id"])
    return invoices, bank_lines, truth


def write_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    invoices, bank_lines, truth = build()

    write_csv(
        os.path.join(DATA_DIR, "invoices.csv"),
        ["invoice_id", "customer", "invoice_date", "amount", "open_balance", "status"],
        invoices,
    )
    write_csv(
        os.path.join(DATA_DIR, "bank_lines.csv"),
        ["line_id", "posted_date", "amount", "payer", "memo"],
        bank_lines,
    )
    write_csv(
        os.path.join(DATA_DIR, "ground_truth.csv"),
        ["line_id", "case_type", "expected_invoice_ids", "expected_disposition", "note"],
        truth,
    )

    counts = {}
    for row in truth:
        counts[row["case_type"]] = counts.get(row["case_type"], 0) + 1

    print(f"Wrote {len(invoices)} invoices and {len(bank_lines)} bank lines to {DATA_DIR}")
    print("Bank lines per case type:")
    for case_type in CASE_COUNTS:
        print(f"  {case_type}: {counts.get(case_type, 0)}")
    print(f"  total: {len(truth)}")


if __name__ == "__main__":
    main()
