# Payment reconciliation demo

A small command-line demo that matches bank statement lines to open invoices.
Simple rules run first. Messy leftovers are meant for a later model pass, with
guardrails and a human review list.

All customers and payments are fictional.

## Stage 1: generate data

```bash
python3 make_data.py
```

This writes three files under `data/`:

- `data/invoices.csv` — open invoices
- `data/bank_lines.csv` — 50 bank statement lines
- `data/ground_truth.csv` — the expected invoice and disposition for each line

`ground_truth.csv` is for scoring later. The matcher must not read it.

The generator uses a fixed seed (`42`), so running it twice writes the same files.
It prints how many bank lines fall into each case type.

### Columns

`invoices.csv`: `invoice_id`, `customer`, `invoice_date`, `amount`, `open_balance`, `status`

`bank_lines.csv`: `line_id`, `posted_date`, `amount`, `payer`, `memo`

`ground_truth.csv`: `line_id`, `case_type`, `expected_invoice_ids`, `expected_disposition`, `note`

`expected_invoice_ids` is empty when no invoice matches, or two ids joined by `|`
when one payment covers two invoices. `expected_disposition` is `auto_match` or `review`.

### Case mix

| Case type | Lines | Expected disposition |
| --- | ---: | --- |
| exact invoice number in the memo | 14 | auto_match |
| messy or abbreviated memo | 10 | auto_match |
| partial payment | 6 | review |
| customer and amount, no invoice number | 6 | auto_match |
| overpayment | 3 | review |
| duplicate payment | 2 | review |
| one payment covering two invoices | 3 | review |
| payment with no matching invoice | 6 | review |

Some invoices from different customers share an amount (`150.00`, `275.50`, `420.00`),
so amount alone is not a safe match.

## Stage 2: rules

```bash
python3 reconcile.py
python3 -m unittest discover tests
python3 check_stage2.py
```

`tests/test_rules.py` has one unit test per stage 2 rule.
`check_stage2.py` compares the lines the rules matched with `ground_truth.csv`.

`load_data()` reads `data/invoices.csv` and `data/bank_lines.csv`. Money is stored as `Decimal` so amounts compare exactly.

`rule_match(line, invoices)` auto-matches a line only when all of these are true:

- the memo contains exactly one invoice id that exists in the invoice list
- that invoice has status `open`
- the line amount equals the invoice open balance

Lowercase ids and extra spaces around the hyphen still count, for example `inv - 1001`. A bare invoice number without the `INV` prefix is left for the later model pass.

Anything else returns no match, including an unknown invoice id, a partial or over payment, a memo with no invoice id, a closed invoice, and a memo that names two invoices. Customer-and-amount matching is not part of the rules.

`reconcile.py` prints how many of the 50 lines the rules handled and how many are left over. It does not read `ground_truth.csv`.

## Later stages

The model pass, guardrails, and scoring are not in this stage yet.
