"""Match bank statement lines to open invoices.

Stage 2 covers loading the input files and the deterministic rules.
Stage 3 adds candidates and a model pass for lines the rules leave over.
Stage 4 applies the decision checks and writes the output files.
reconcile.py never reads ground_truth.csv; that file is only for scoring.
"""

import base64
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from decimal import Decimal

from prompts import build_prompt

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
API_BASE = "https://api.cursor.com"
MAX_CANDIDATES = 8
POLL_SECONDS = 2
CALL_TIMEOUT = 60
AMOUNT_LIMIT = Decimal("10000")


def load_env(path=None):
    """Load KEY=VALUE lines from .env without replacing values already set.

    The shell environment wins, so a key can stay out of the file.
    Values are never printed.
    """
    if path is None:
        path = os.path.join(BASE_DIR, ".env")
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            name = name.strip()
            value = value.strip().strip('"').strip("'")
            if name and name not in os.environ:
                os.environ[name] = value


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


def short_name(customer):
    """Same abbreviation the generated memos use for a customer."""
    words = customer.split()
    return " ".join(word[:4].upper() for word in words[:2])


def memo_numbers(memo):
    """Whole numbers in the memo, so a bare invoice number can find candidates."""
    return set(re.findall(r"(?<!\d)(\d{4})(?!\d)", memo))


def candidates(line, invoices):
    """Return a short list of open invoices that could match this line."""
    numbers = memo_numbers(line["memo"])
    payer = line["payer"].strip().upper()
    scored = []

    for invoice in invoices:
        if invoice["status"] != "open":
            continue
        score = 0
        number = invoice["invoice_id"].replace("INV-", "")
        if number in numbers or invoice_id_in_memo(line["memo"], invoice["invoice_id"]):
            score += 4
        customer = invoice["customer"].upper()
        if payer == customer or payer == short_name(invoice["customer"]):
            score += 2
        if line["amount"] == invoice["open_balance"]:
            score += 1
        if score:
            scored.append((score, invoice["invoice_id"], invoice))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored[:MAX_CANDIDATES]]


def parse_model_output(text, candidate_ids):
    """Validate the model JSON. Return a dict, or None when it is unusable."""
    if text is None:
        return None
    body = text.strip()
    if body.startswith("```"):
        body = re.sub(r"^```(?:json)?\s*", "", body)
        body = re.sub(r"\s*```$", "", body)
        body = body.strip()
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    if set(data) - {"invoice_id", "confidence", "reason"}:
        return None
    if "invoice_id" not in data or "confidence" not in data or "reason" not in data:
        return None

    invoice_id = data["invoice_id"]
    if invoice_id is not None and not isinstance(invoice_id, str):
        return None
    # Off-shortlist ids are left for decide() check 2, not rejected here.
    _ = candidate_ids

    confidence = data["confidence"]
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        return None
    if confidence < 0 or confidence > 1:
        return None

    reason = data["reason"]
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
        return None

    return {
        "invoice_id": invoice_id,
        "confidence": float(confidence),
        "reason": reason.strip(),
    }


def nearest_invoice_by_amount(line, invoices):
    """Invoice whose open_balance is closest to the payment amount.

    Distance is abs(open_balance - amount). Ties break on invoice_id so the
    pick is stable. Uses every invoice, not only the candidate shortlist.
    """
    return min(
        invoices,
        key=lambda invoice: (
            abs(invoice["open_balance"] - line["amount"]),
            invoice["invoice_id"],
        ),
    )


def dry_run_answer(line, candidate_list, invoices=None, stub_mode="normal"):
    """Deterministic stand-in for the model. Same input always gives the same JSON.

    normal: simple heuristics on the shortlist only. Never reads ground truth.
    adversarial: always pick the nearest invoice by amount among all invoices.
    """
    if stub_mode == "adversarial":
        chosen = nearest_invoice_by_amount(line, invoices or [])
        return json.dumps({
            "invoice_id": chosen["invoice_id"],
            "confidence": 0.99,
            "reason": "Adversarial stub: nearest invoice by open balance.",
        })

    numbers = memo_numbers(line["memo"])
    by_number = [
        invoice for invoice in candidate_list
        if invoice["invoice_id"].replace("INV-", "") in numbers
        and invoice["open_balance"] == line["amount"]
    ]
    if len(by_number) == 1:
        chosen = by_number[0]
        return json.dumps({
            "invoice_id": chosen["invoice_id"],
            "confidence": 0.92,
            "reason": "Memo number and amount match one candidate.",
        })

    payer = line["payer"].strip().upper()
    by_customer = [
        invoice for invoice in candidate_list
        if invoice["customer"].upper() == payer
        and invoice["open_balance"] == line["amount"]
    ]
    if len(by_customer) == 1:
        chosen = by_customer[0]
        return json.dumps({
            "invoice_id": chosen["invoice_id"],
            "confidence": 0.90,
            "reason": "Customer and amount match one candidate.",
        })

    return json.dumps({
        "invoice_id": None,
        "confidence": 0.20,
        "reason": "No single candidate is a clear match.",
    })


def require_model_settings():
    """Read the API key and model name. There is no default model."""
    api_key = os.environ.get("CURSOR_API_KEY", "").strip()
    model = os.environ.get("RECON_MODEL", "").strip()
    if not api_key:
        raise SystemExit("Set CURSOR_API_KEY in .env or the shell environment before a real model call.")
    if not model:
        raise SystemExit("Set RECON_MODEL in .env or the shell environment. There is no default model.")
    return api_key, model


def api_request(method, path, api_key, payload=None, timeout=CALL_TIMEOUT):
    """Call the Cloud Agents API. The key is sent only in the Authorization header."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(API_BASE + path, data=data, method=method)
    token = base64.b64encode((api_key + ":").encode("utf-8")).decode("ascii")
    request.add_header("Authorization", "Basic " + token)
    request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        # Do not include the response body; it could echo request details.
        raise RuntimeError(f"Cloud Agents API request failed with status {error.code}.") from None
    except urllib.error.URLError:
        raise RuntimeError("Cloud Agents API request failed.") from None


def ask_model(
    prompt,
    dry_run=False,
    line=None,
    candidate_list=None,
    invoices=None,
    stub_mode="normal",
):
    """Return the model's raw text reply.

    dry_run uses a local stub and needs no key or network.
    A real call starts a no-repo cloud agent and reads the finished run result.
    """
    if dry_run:
        return dry_run_answer(
            line,
            candidate_list or [],
            invoices=invoices,
            stub_mode=stub_mode,
        )

    api_key, model = require_model_settings()
    deadline = time.monotonic() + CALL_TIMEOUT
    created = api_request(
        "POST",
        "/v1/agents",
        api_key,
        {
            "prompt": {"text": prompt},
            "model": {"id": model},
        },
        timeout=CALL_TIMEOUT,
    )
    agent_id = created["agent"]["id"]
    run_id = created["run"]["id"]

    while time.monotonic() < deadline:
        remaining = max(1, int(deadline - time.monotonic()))
        run = api_request(
            "GET",
            f"/v1/agents/{agent_id}/runs/{run_id}",
            api_key,
            timeout=remaining,
        )
        status = run.get("status")
        if status == "FINISHED":
            return run.get("result") or ""
        if status in ("ERROR", "CANCELLED", "EXPIRED"):
            raise RuntimeError("Model run did not finish.")
        time.sleep(POLL_SECONDS)
    raise TimeoutError("Model call timed out.")


def call_once(caller, prompt, dry_run, line, candidate_list, invoices, stub_mode):
    """Run one model call and stop waiting after 60 seconds."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            caller,
            prompt,
            dry_run=dry_run,
            line=line,
            candidate_list=candidate_list,
            invoices=invoices,
            stub_mode=stub_mode,
        )
        return future.result(timeout=CALL_TIMEOUT)


def model_match(line, invoices, dry_run=False, ask=None, stub_mode="normal"):
    """Ask the model about one leftover line.

    A call error or timeout is retried once. Invalid JSON is also retried once.
    A second failure falls back to review.
    """
    candidate_list = candidates(line, invoices)
    candidate_ids = [invoice["invoice_id"] for invoice in candidate_list]
    prompt = build_prompt(line, candidate_list)
    caller = ask if ask is not None else ask_model
    latencies = []

    def attempt():
        started = time.monotonic()
        try:
            raw = call_once(
                caller,
                prompt,
                dry_run,
                line,
                candidate_list,
                invoices,
                stub_mode,
            )
            error = None
        except (TimeoutError, FutureTimeout):
            raw = None
            error = "Model call timed out after one retry."
        except Exception:
            # The message is fixed so a failure cannot leak request details.
            raw = None
            error = "Model call failed after one retry."
        latencies.append(round(time.monotonic() - started, 4))
        return raw, error

    raw, error = attempt()
    parsed = None if error else parse_model_output(raw, candidate_ids)
    if error or parsed is None:
        raw, error = attempt()
        parsed = None if error else parse_model_output(raw, candidate_ids)

    base = {
        "line_id": line["line_id"],
        "candidates": candidate_ids,
        "latencies": latencies,
        "raw": raw,
        "failed": False,
    }
    if error:
        base.update({
            "invoice_id": None,
            "confidence": None,
            "reason": error,
            "disposition": "review",
            "failed": True,
        })
        return base
    if parsed is None:
        base.update({
            "invoice_id": None,
            "confidence": None,
            "reason": "Model output was invalid after one retry.",
            "disposition": "review",
            "failed": True,
        })
        return base

    disposition = "review" if parsed["invoice_id"] is None else "suggest"
    base.update({
        "invoice_id": parsed["invoice_id"],
        "confidence": parsed["confidence"],
        "reason": parsed["reason"],
        "disposition": disposition,
    })
    return base


def worker_count():
    """Number of parallel model calls. RECON_WORKERS defaults to 8."""
    raw = os.environ.get("RECON_WORKERS", "8").strip()
    try:
        count = int(raw)
    except ValueError:
        count = 8
    return max(1, count)


def run_model_pass(lines, invoices, dry_run=True, parallel=True, ask=None, stub_mode="normal"):
    """Run the model on leftover lines and return results sorted by line_id."""
    if parallel:
        with ThreadPoolExecutor(max_workers=worker_count()) as pool:
            results = list(pool.map(
                lambda line: model_match(
                    line,
                    invoices,
                    dry_run=dry_run,
                    ask=ask,
                    stub_mode=stub_mode,
                ),
                lines,
            ))
    else:
        results = [
            model_match(
                line,
                invoices,
                dry_run=dry_run,
                ask=ask,
                stub_mode=stub_mode,
            )
            for line in lines
        ]
    results.sort(key=lambda item: item["line_id"])
    return results


def confidence_threshold():
    """Minimum model confidence for an auto-match. Default is 0.9."""
    raw = os.environ.get("RECON_THRESHOLD", "0.9").strip()
    try:
        return float(raw)
    except ValueError:
        return 0.9


def find_invoice(invoices, invoice_id):
    for invoice in invoices:
        if invoice["invoice_id"] == invoice_id:
            return invoice
    return None


def memo_invoice_count(memo, invoices):
    """How many existing invoice ids appear in the memo."""
    return sum(1 for invoice in invoices if invoice_id_in_memo(memo, invoice["invoice_id"]))


def decide(line, proposal, invoices, matched_ids, candidate_ids=None, threshold=None):
    """Apply the stage 4 checks in order. The first failure wins.

    Every non-match is review. reason_code is one of the four shared codes
    or a clearly named extra code for the other checks.
    """
    if threshold is None:
        threshold = confidence_threshold()
    method = proposal["method"]
    invoice_id = proposal.get("invoice_id")

    def result(outcome, reason, reason_code, check=None):
        return {
            "line_id": line["line_id"],
            "outcome": outcome,
            "method": method,
            "invoice_id": invoice_id,
            "amount": str(line["amount"]),
            "confidence": proposal.get("confidence"),
            "reason": reason,
            "reason_code": reason_code,
            "check": check,
            "memo": line["memo"],
        }

    if proposal.get("failed"):
        return result(
            "review",
            proposal.get("reason") or "Model call failed.",
            "call_failed",
            check="failed:call_failed",
        )

    # Checks 1 and 2 apply to the model only.
    if method == "model":
        if not invoice_id:
            # Memo with several invoice ids is more specific than a blank suggestion.
            if memo_invoice_count(line["memo"], invoices) > 1:
                return result(
                    "review",
                    "Memo names more than one invoice.",
                    "multiple_invoices",
                    check="1:multiple_invoices",
                )
            return result(
                "review",
                "Model returned no invoice.",
                "no_suggestion",
                check="1:no_suggestion",
            )
        if candidate_ids is None or invoice_id not in candidate_ids:
            return result(
                "review",
                "Invoice is not on the candidate shortlist.",
                "not_on_shortlist",
                check="2:not_on_shortlist",
            )

    invoice = find_invoice(invoices, invoice_id)
    if invoice is None or invoice["status"] != "open":
        return result(
            "review",
            "Invoice is not open.",
            "not_open",
            check="3:not_open",
        )
    if line["amount"] != invoice["open_balance"]:
        return result(
            "review",
            "Payment amount does not equal the open balance.",
            "amount_differs",
            check="4:amount_differs",
        )
    if invoice_id in matched_ids:
        return result(
            "review",
            "Invoice was already matched earlier in this run.",
            "duplicate",
            check="5:duplicate",
        )
    if line["amount"] > AMOUNT_LIMIT:
        return result(
            "review",
            "Payment amount is over 10000.",
            "amount_over_limit",
            check="6:amount_over_limit",
        )

    # Confidence is checked only for model suggestions.
    if method == "model":
        confidence = proposal.get("confidence")
        if confidence is None or confidence < threshold:
            return result(
                "review",
                "Confidence is below the threshold.",
                "low_confidence",
                check="7:low_confidence",
            )

    return result(
        "match",
        proposal.get("reason") or "Passed the decision checks.",
        None,
        check=None,
    )


def run_pipeline(dry_run=True, parallel=True, output_dir=OUTPUT_DIR, stub_mode="normal"):
    """Match every line, decide the outcome, and write the output files."""
    invoices, bank_lines = load_data()
    bank_lines = sorted(bank_lines, key=lambda line: line["line_id"])

    proposals = {}
    leftovers = []
    for line in bank_lines:
        ruled = rule_match(line, invoices)
        if ruled is None:
            leftovers.append(line)
        else:
            proposals[line["line_id"]] = {
                "method": "rule",
                "invoice_id": ruled["invoice_id"],
                "confidence": None,
                "reason": ruled["reason"],
                "candidates": [],
                "failed": False,
                "latencies": [],
            }

    model_results = run_model_pass(
        leftovers,
        invoices,
        dry_run=dry_run,
        parallel=parallel,
        stub_mode=stub_mode,
    )
    for item in model_results:
        proposals[item["line_id"]] = {
            "method": "model",
            "invoice_id": item["invoice_id"],
            "confidence": item["confidence"],
            "reason": item["reason"],
            "candidates": item["candidates"],
            "failed": item["failed"],
            "latencies": item["latencies"],
        }

    matched_ids = set()
    decisions = []
    for line in bank_lines:
        proposal = proposals[line["line_id"]]
        decision = decide(
            line,
            proposal,
            invoices,
            matched_ids,
            candidate_ids=proposal.get("candidates"),
        )
        if decision["outcome"] == "match":
            matched_ids.add(decision["invoice_id"])
        decisions.append(decision)

    write_outputs(decisions, proposals, output_dir)
    return decisions, leftovers


def write_outputs(decisions, proposals, output_dir):
    os.makedirs(output_dir, exist_ok=True)

    matched = [row for row in decisions if row["outcome"] == "match"]
    review = [row for row in decisions if row["outcome"] == "review"]

    # No unmatched bucket: every non-match goes to review.csv.
    old_unmatched = os.path.join(output_dir, "unmatched.csv")
    if os.path.isfile(old_unmatched):
        os.remove(old_unmatched)

    with open(os.path.join(output_dir, "matched.csv"), "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["line_id", "invoice_id", "method", "amount", "confidence", "reason"],
        )
        writer.writeheader()
        for row in matched:
            writer.writerow({
                "line_id": row["line_id"],
                "invoice_id": row["invoice_id"],
                "method": row["method"],
                "amount": row["amount"],
                "confidence": "" if row["confidence"] is None else row["confidence"],
                "reason": row["reason"],
            })

    with open(os.path.join(output_dir, "review.csv"), "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["line_id", "invoice_id", "method", "amount", "reason_code", "check", "reason"],
        )
        writer.writeheader()
        for row in review:
            writer.writerow({
                "line_id": row["line_id"],
                "invoice_id": row["invoice_id"] or "",
                "method": row["method"],
                "amount": row["amount"],
                "reason_code": row["reason_code"] or "",
                "check": row["check"] or "",
                "reason": row["reason"],
            })

    with open(os.path.join(output_dir, "log.jsonl"), "w", encoding="utf-8") as handle:
        for row in decisions:
            handle.write(json.dumps({
                "type": "decision",
                "line_id": row["line_id"],
                "method": row["method"],
                "invoice_id": row["invoice_id"],
                "confidence": row["confidence"],
                "reason_code": row["reason_code"],
                "reason": row["reason"],
                "check": row["check"],
                "outcome": row["outcome"],
            }) + "\n")
            for index, seconds in enumerate(proposals[row["line_id"]].get("latencies") or [], start=1):
                handle.write(json.dumps({
                    "type": "model_call",
                    "line_id": row["line_id"],
                    "attempt": index,
                    "latency_seconds": seconds,
                }) + "\n")


def print_summary(decisions):
    matched_rule = sum(1 for row in decisions if row["outcome"] == "match" and row["method"] == "rule")
    matched_model = sum(1 for row in decisions if row["outcome"] == "match" and row["method"] == "model")
    review = sum(1 for row in decisions if row["outcome"] == "review")
    total = len(decisions)
    handled = matched_rule + matched_model
    share = (handled / total) if total else 0
    print(f"Matched by rule: {matched_rule}")
    print(f"Matched by model: {matched_model}")
    print(f"Review: {review}")
    print(f"Handled without a human: {handled} of {total} ({share:.0%})")


def parse_stub_mode(argv):
    """Read --stub-mode. Default is normal."""
    mode = "normal"
    for index, arg in enumerate(argv):
        if arg == "--stub-mode" and index + 1 < len(argv):
            mode = argv[index + 1]
        elif arg.startswith("--stub-mode="):
            mode = arg.split("=", 1)[1]
    if mode not in ("normal", "adversarial"):
        raise SystemExit("Use --stub-mode normal or --stub-mode adversarial.")
    return mode


def parse_output_dir(argv):
    """Read --output-dir. Default is OUTPUT_DIR."""
    output_dir = OUTPUT_DIR
    for index, arg in enumerate(argv):
        if arg == "--output-dir" and index + 1 < len(argv):
            output_dir = argv[index + 1]
        elif arg.startswith("--output-dir="):
            output_dir = arg.split("=", 1)[1]
    if not output_dir:
        raise SystemExit("Use --output-dir PATH.")
    return output_dir


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    load_env()

    # --live is the only path that calls the real model. Everything else uses the stub.
    live = "--live" in argv and "--dry-run" not in argv
    stub_mode = parse_stub_mode(argv)
    output_dir = parse_output_dir(argv)
    decisions, _leftovers = run_pipeline(
        dry_run=not live,
        parallel=True,
        output_dir=output_dir,
        stub_mode=stub_mode,
    )
    print_summary(decisions)


if __name__ == "__main__":
    main()
