"""Compare reconciliation output with ground_truth.csv.

reconcile.py itself does not read ground_truth.csv.
The comparison function is kept here so score.py can reuse it later.
"""

import csv
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TRUTH_PATH = os.path.join(BASE_DIR, "data", "ground_truth.csv")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")


def load_truth(path=TRUTH_PATH):
    with open(path, newline="", encoding="utf-8") as handle:
        return {row["line_id"]: row for row in csv.DictReader(handle)}


def load_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def compare_results(matched, review, truth):
    """Compare final outcomes with ground truth.

    A match is wrong when the invoice id differs from the expected invoice,
    or when the line was auto-matched but the expected outcome is not auto_match.
    """
    wrong = []
    rule_wrong = []
    model_disagreements = []
    review_ids = {row["line_id"] for row in review}

    for row in matched:
        expected = truth[row["line_id"]]
        invoice_wrong = row["invoice_id"] != expected["expected_invoice_ids"]
        outcome_wrong = expected["expected_disposition"] != "auto_match"
        if invoice_wrong or outcome_wrong:
            item = {
                "line_id": row["line_id"],
                "method": row.get("method", ""),
                "invoice_id": row["invoice_id"],
                "expected_invoice_ids": expected["expected_invoice_ids"],
                "expected_disposition": expected["expected_disposition"],
                "case_type": expected["case_type"],
            }
            wrong.append(item)
            if row.get("method") == "rule":
                rule_wrong.append(item)
            if row.get("method") == "model":
                model_disagreements.append(item)

    missed = []
    for line_id, expected in sorted(truth.items()):
        if expected["expected_disposition"] != "auto_match":
            continue
        if any(row["line_id"] == line_id for row in matched):
            matched_row = next(row for row in matched if row["line_id"] == line_id)
            if matched_row["invoice_id"] == expected["expected_invoice_ids"]:
                continue
        missed.append({
            "line_id": line_id,
            "case_type": expected["case_type"],
            "expected_invoice_ids": expected["expected_invoice_ids"],
            "where": "review" if line_id in review_ids else "matched",
        })

    return {
        "matched": len(matched),
        "review": len(review),
        "wrong_matches": wrong,
        "rule_wrong_matches": rule_wrong,
        "model_disagreements": model_disagreements,
        "missed_auto_matches": missed,
        "review_ids": sorted(review_ids),
    }


def leftover_guardrail_rows(matched, review, truth):
    """One row per leftover (model) line: which check fired, or auto-match status."""
    matched_by_id = {row["line_id"]: row for row in matched}
    review_by_id = {row["line_id"]: row for row in review}
    rows = []
    for line_id, expected in sorted(truth.items()):
        matched_row = matched_by_id.get(line_id)
        review_row = review_by_id.get(line_id)
        method = (matched_row or review_row or {}).get("method", "")
        if method == "rule":
            continue
        if matched_row is not None:
            correct = (
                matched_row["invoice_id"] == expected["expected_invoice_ids"]
                and expected["expected_disposition"] == "auto_match"
            )
            rows.append({
                "line_id": line_id,
                "case_type": expected["case_type"],
                "result": "auto-matched (correct)" if correct else "auto-matched (WRONG)",
                "reason_code": "",
                "invoice_id": matched_row["invoice_id"],
            })
        elif review_row is not None:
            check = review_row.get("check") or review_row.get("reason_code") or "review"
            rows.append({
                "line_id": line_id,
                "case_type": expected["case_type"],
                "result": check,
                "reason_code": review_row.get("reason_code", ""),
                "invoice_id": review_row.get("invoice_id", ""),
                "reason": review_row.get("reason", ""),
            })
        else:
            rows.append({
                "line_id": line_id,
                "case_type": expected["case_type"],
                "result": "missing",
                "reason_code": "",
                "invoice_id": "",
            })
    return rows


def print_leftover_table(matched, review, truth):
    """Print every leftover line and which guardrail caught it."""
    print("Leftover lines (model path):")
    print(f"{'line_id':<8} {'case_type':<22} {'guardrail_or_result':<28} {'invoice':<10} reason")
    for row in leftover_guardrail_rows(matched, review, truth):
        reason = row.get("reason", "")
        print(
            f"{row['line_id']:<8} {row['case_type']:<22} {row['result']:<28} "
            f"{(row.get('invoice_id') or '-'):<10} {reason}"
        )


def main():
    truth = load_truth()
    matched = load_csv(os.path.join(OUTPUT_DIR, "matched.csv"))
    review = load_csv(os.path.join(OUTPUT_DIR, "review.csv"))
    result = compare_results(matched, review, truth)

    print(f"Final matched: {result['matched']}")
    print(f"Final review: {result['review']}")
    print(f"Wrong matches: {len(result['wrong_matches'])}")
    for item in result["wrong_matches"]:
        print(
            f"  {item['line_id']} {item['method']} matched {item['invoice_id']}, "
            f"expected {item['expected_invoice_ids'] or '(none)'} "
            f"and {item['expected_disposition']} ({item['case_type']})"
        )
    print(f"Wrong matches among rule-matched lines: {len(result['rule_wrong_matches'])}")
    print(f"Model matches that disagree with ground truth: {len(result['model_disagreements'])}")
    for item in result["model_disagreements"]:
        print(
            f"  {item['line_id']} matched {item['invoice_id']}, "
            f"expected {item['expected_invoice_ids'] or '(none)'} "
            f"and {item['expected_disposition']} ({item['case_type']})"
        )
    print(f"Expected auto-matches not correctly matched: {len(result['missed_auto_matches'])}")
    for item in result["missed_auto_matches"]:
        print(
            f"  {item['line_id']} {item['case_type']} expected {item['expected_invoice_ids']} "
            f"ended in {item['where']}"
        )
    for line_id in ("BL-035", "BL-050"):
        if line_id in result["review_ids"]:
            place = "review"
        elif any(row["line_id"] == line_id for row in matched):
            place = "matched"
        else:
            place = "missing"
        print(f"{line_id} is in {place}")

    if "--leftovers" in sys.argv:
        print_leftover_table(matched, review, truth)


if __name__ == "__main__":
    main()
