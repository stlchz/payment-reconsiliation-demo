"""Score reconciliation output against ground_truth.csv.

Only this file and check_stage2.py read ground_truth.csv.
reconcile.py must never import or open that file.
"""

import os

from check_stage2 import OUTPUT_DIR, compare_results, load_csv, load_truth

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def score_run(matched, review, truth):
    """Build the score numbers from compare_results()."""
    compared = compare_results(matched, review, truth)
    total = compared["matched"] + compared["review"]
    matched_count = compared["matched"]
    wrong = compared["wrong_matches"]
    correct_matches = matched_count - len(wrong)
    precision = (correct_matches / matched_count) if matched_count else 0.0
    handled_share = (matched_count / total) if total else 0.0
    return {
        "total_lines": total,
        "matched": matched_count,
        "review": compared["review"],
        "correct_matches": correct_matches,
        "auto_match_precision": precision,
        "handled_without_human": matched_count,
        "handled_share": handled_share,
        "wrong_matches": wrong,
        "missed_auto_matches": compared["missed_auto_matches"],
        "rule_wrong_matches": compared["rule_wrong_matches"],
        "model_disagreements": compared["model_disagreements"],
    }


def print_score(report):
    print("Score report")
    print(
        f"Auto-match precision: {report['correct_matches']} of "
        f"{report['matched']} ({report['auto_match_precision']:.0%})"
    )
    print(
        f"Handled without a human: {report['handled_without_human']} of "
        f"{report['total_lines']} ({report['handled_share']:.0%})"
    )
    print(f"Wrong matches: {len(report['wrong_matches'])}")
    for item in report["wrong_matches"]:
        print(
            f"  {item['line_id']} {item['method']} matched {item['invoice_id']}, "
            f"expected {item['expected_invoice_ids'] or '(none)'} "
            f"and {item['expected_disposition']} ({item['case_type']})"
        )
    print(f"Missed auto-matches: {len(report['missed_auto_matches'])}")
    for item in report["missed_auto_matches"]:
        print(
            f"  {item['line_id']} {item['case_type']} expected "
            f"{item['expected_invoice_ids']} ended in {item['where']}"
        )


def main(output_dir=OUTPUT_DIR):
    truth = load_truth()
    matched = load_csv(os.path.join(output_dir, "matched.csv"))
    review = load_csv(os.path.join(output_dir, "review.csv"))
    report = score_run(matched, review, truth)
    print_score(report)
    return report


if __name__ == "__main__":
    import sys

    output_dir = OUTPUT_DIR
    if len(sys.argv) > 1:
        output_dir = sys.argv[1]
    main(output_dir)
