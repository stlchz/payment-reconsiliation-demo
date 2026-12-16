"""Prompt text for the leftover-line model pass.

The model must answer with JSON only, so the reply can be checked before use.
"""


def build_prompt(line, candidates):
    """Ask the model to choose one candidate invoice, or none."""
    lines = [
        "You match one bank payment to at most one open invoice.",
        "Choose only from the candidate list. If none is a clear match, use null.",
        "Reply with JSON only, and no other text.",
        'The JSON must be: {"invoice_id": string or null, "confidence": number from 0 to 1, "reason": short string}',
        "",
        "Bank line:",
        f"line_id: {line['line_id']}",
        f"posted_date: {line['posted_date']}",
        f"amount: {line['amount']}",
        f"payer: {line['payer']}",
        f"memo: {line['memo']}",
        "",
        "Candidates:",
    ]
    if not candidates:
        lines.append("(none)")
    for invoice in candidates:
        lines.append(
            f"- {invoice['invoice_id']} | {invoice['customer']} | "
            f"open_balance {invoice['open_balance']} | {invoice['status']}"
        )
    lines.append("")
    lines.append("Do not edit files. Do not use tools. Return only the JSON object.")
    return "\n".join(lines)
