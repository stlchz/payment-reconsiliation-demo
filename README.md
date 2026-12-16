# Payment reconciliation demo

A small command-line demo that matches bank statement lines to open invoices.
Simple rules run first. Leftover lines go through a model pass, then guardrails
decide auto-match or human review.

All customers and payments are fictional.

## How to run

```bash
# Generate the sample data (fixed seed, safe to re-run)
python3 make_data.py

# Safe default: deterministic stub, no API calls
python3 reconcile.py --dry-run

# Stress the guardrails: stub always picks nearest invoice by amount
python3 reconcile.py --dry-run --stub-mode adversarial

# Real model calls (needs credentials; costs money — ask before a full run)
python3 reconcile.py --live

# Compare output to ground truth
python3 check_stage2.py
python3 check_stage2.py --leftovers
python3 score.py

# Unit tests
python3 -m unittest discover tests
```

`--dry-run` is the safe default. `--live` is the only path that calls the real
model. If both flags are present, `--dry-run` wins.

## Environment variables

Copy the example, then edit `.env` (git-ignored):

```bash
cp .env.example .env
```

| Variable | Required for | Default | Meaning |
| --- | --- | --- | --- |
| `CURSOR_API_KEY` | `--live` | none | Cursor API key. Never printed or logged. |
| `RECON_MODEL` | `--live` | none | Cloud Agents model id. No invented default. |
| `RECON_WORKERS` | dry-run and live | `8` | Parallel model-call workers. |
| `RECON_THRESHOLD` | dry-run and live | `0.9` | Minimum model confidence for auto-match. |

A value already set in the shell wins over `.env`.

## Data

```bash
python3 make_data.py
```

Writes under `data/`:

- `invoices.csv` — open invoices
- `bank_lines.csv` — 50 bank statement lines
- `ground_truth.csv` — expected invoice and disposition per line

`ground_truth.csv` is for scoring only. `reconcile.py` must not read it.
Only `score.py` and `check_stage2.py` may read it.

Columns:

- `invoices.csv`: `invoice_id`, `customer`, `invoice_date`, `amount`, `open_balance`, `status`
- `bank_lines.csv`: `line_id`, `posted_date`, `amount`, `payer`, `memo`
- `ground_truth.csv`: `line_id`, `case_type`, `expected_invoice_ids`, `expected_disposition`, `note`

There is no `expected_outcome` column; disposition is `expected_disposition`
(`auto_match` or `review`).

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

Shared amounts (`150.00`, `275.50`, `420.00`) appear across customers. Customer
names include the look-alike pair `Northwind Bakery` and `Northwind Books`.

## Rules (stage 2)

`rule_match` auto-matches only when the memo contains exactly one existing
invoice id, that invoice is `open`, and the payment equals the open balance.
Lowercase ids and extra spaces around the hyphen still count. A bare number
without `INV` is left for the model.

## Model pass (stage 3)

Leftovers run in parallel (`RECON_WORKERS`, default 8), sorted by `line_id`.
Each call has a 60 second timeout, one retry, then review on failure. Latency
is written to `output/log.jsonl`.

`--stub-mode normal` (default): shortlist heuristics only — one memo number
with matching amount, or one customer with matching amount. Never reads
ground truth.

`--stub-mode adversarial`: always suggest the nearest invoice by
`abs(open_balance - amount)` among all invoices, confidence `0.99`, ties broken
by `invoice_id`.

`candidates()` keeps at most 8 open invoices that share a memo number, payer
name, or open balance.

## Decisions (stage 4)

`decide()` checks in order; first failure wins. Every non-auto-match goes to
review (no unmatched bucket).

1. Model returned no invoice → `no_suggestion`, or `multiple_invoices` when the memo names more than one existing invoice
2. Invoice not on the candidate shortlist → `not_on_shortlist`
3. Invoice not open → `not_open`
4. Amount ≠ open balance → `amount_differs`
5. Invoice already matched earlier in this run → `duplicate`
6. Amount over 10000 → `amount_over_limit`
7. Confidence below `RECON_THRESHOLD` → `low_confidence`

Failed calls use `call_failed`. Rule matches skip checks 1, 2, and 7.

Outputs in `output/`:

- `matched.csv`
- `review.csv` (`reason_code`, `check`, human-readable `reason`)
- `log.jsonl` (decisions and call latency, no secrets)

## Scoring (stage 5)

```bash
python3 score.py
```

Reports auto-match precision, share handled without a human, and every wrong
or missed case. Reuses `compare_results()` from `check_stage2.py`.

## Failure cases

These issues are still open (suggested fixes only; not coded yet).

**Stub / dry-run observations**

1. **Weak review reasons on partial and over payments (normal stub)**  
   Lines such as `BL-007` / `BL-002` name one invoice in the memo but the
   normal stub returns no invoice, so review gets `no_suggestion` instead of a
   suggested id that then fails `amount_differs`. Disposition is still review
   (correct), but the reason is less useful for a human.  
   **Suggested fix:** Prefer proposing the named invoice when the memo has
   exactly one id, even if the amount differs, and let check 4 explain the gap.

2. **Multi-invoice adversarial path hides `multiple_invoices`**  
   Under `--stub-mode adversarial`, multi-invoice leftovers (for example
   `BL-018`) always get a single nearest-invoice suggestion, so they fail
   `2:not_on_shortlist` before the clearer `multiple_invoices` code can apply.  
   **Suggested fix:** Run the multi-invoice memo check even when the model
   returns an invoice id, not only when it returns none.

### After a real `--live` run

3. **Blank invoice with confidence 1.0 on no-match lines**  
   Three `no_matching_invoice` lines (`BL-006`, `BL-009`, `BL-044`) returned
   confidence `1.0` with a blank / null invoice. The prompt never said how to
   set confidence when there is no match.  
   **Suggested fix:** Define in the prompt that a blank invoice must use low
   confidence (for example ≤ 0.2).

## Secrets

API keys stay in `.env` or the shell. Never commit a real key. Never print,
log, or write the key to output files.
