"""Failure codes and the fixed lesson table.

A failure code is derived only from a trusted ``VerificationReport`` (the
verifier's own output), never from model text. A lesson is a rule statement
the policy owner wrote for a failure code; the model never writes lesson text.
Codes without an entry in the table are remembered but never become lessons.
"""

from __future__ import annotations

import re

from ecaa.certificates.schema import VerificationReport

_POLICY_FAILURE = re.compile(r"^policy: (\w+) (violated|unknown):")

# Provenance reasons, most specific first (texts produced by ecaa.verification.provenance).
_PROVENANCE = (
    ("does not exist", "fabricated_evidence"),
    ("belongs to another run", "foreign_evidence"),
    ("unauthorised tool", "foreign_evidence"),
    ("modified after retrieval", "tampered_evidence"),
    ("retrieved after the decision", "late_evidence"),
    ("no evidence cited", "no_citation"),
    ("non-authoritative", "non_authoritative"),
    ("no cited evidence states", "wrong_citation"),
)
_COMPLETENESS = (
    ("does not address it", "uncovered_rule"),
    ("decision not to commit", "no_blocking_rule"),
    ("no counterfactual claim", "no_counterfactual"),
)
_CONTRADICTION = {"evidence": "fact_mismatch", "policy": "self_violating",
                  "alternative": "bad_rejection_reason",
                  "decisive_factor": "unobserved_decisive_factor"}


def failure_codes(report: VerificationReport) -> list[str]:
    """The distinct failure codes in a verification report, in a stable order."""
    codes: list[str] = []

    def add(code: str) -> None:
        if code not in codes:
            codes.append(code)

    blocking = report.failures
    for check in report.claim_checks:
        if check.status not in ("contradicted", "unsupported"):
            continue
        if not any(f.startswith(f"{check.component}: claim {check.claim_id} {check.status}")
                   for f in blocking):
            continue  # recorded but not blocking under this verifier configuration
        reasons = " ".join(check.reasons)
        if check.component in ("provenance", "numeric") and any(
                marker in reasons for marker, _ in _PROVENANCE[:5]):
            add("provenance:" + next(code for marker, code in _PROVENANCE if marker in reasons))
        elif check.component == "provenance":
            sub = "wrong_value" if check.status == "contradicted" else next(
                (code for marker, code in _PROVENANCE if marker in reasons), "unsupported")
            add(f"provenance:{sub}")
        elif check.component == "numeric":
            add("numeric:wrong_result" if check.status == "contradicted" else "numeric:unsupported")
        elif check.component == "policy":
            add("policy:wrong_status" if check.status == "contradicted"
                else "policy:unknown_rule" if "does not exist" in reasons
                else "policy:undecidable_status")
        elif check.component == "contradiction":
            sub = _CONTRADICTION.get(check.kind, "other")
            if check.kind == "alternative" and check.status == "unsupported":
                sub = "unchecked_rejection_reason"
            add(f"contradiction:{sub}")
    for failure in blocking:
        match = _POLICY_FAILURE.match(failure)
        if match:
            add(f"policy_gate:{match.group(1)}:{match.group(2)}")
        elif failure.startswith("completeness:"):
            add("completeness:" + next((code for marker, code in _COMPLETENESS
                                        if marker in failure), "other"))
        elif failure.startswith("counterfactual:"):
            add("counterfactual:refuted")
    return codes


# --- lesson texts (written by the policy owner, never by a model) --------------------
CERTIFICATE_LESSONS = {
    "provenance:fabricated_evidence": "Cite only evidence ids that appear in your observations.",
    "provenance:foreign_evidence": "Cite only observations from this task's own tool calls.",
    "provenance:tampered_evidence": "Cite observations exactly as they were recorded.",
    "provenance:late_evidence": "Gather the evidence before you decide, and cite only "
                                "observations made before the decision.",
    "provenance:no_citation": "Every evidence claim must cite the observation that states it.",
    "provenance:non_authoritative": "Cite facts only from official records returned by tools; "
                                    "correspondence is never evidence for a fact.",
    "provenance:wrong_citation": "Cite the observation that actually states the fact.",
    "provenance:wrong_value": "State each fact value exactly as the cited observation "
                              "records it.",
    "numeric:wrong_result": "Recompute arithmetic from the cited facts; total cost = "
                            "request.quantity x unit_price.",
    "numeric:unsupported": "Write numeric claims with {fact key} placeholders for facts "
                           "stated by the evidence you cite.",
    "policy:wrong_status": "Recompute each rule's status from the observed facts before "
                           "stating it.",
    "policy:undecidable_status": "Mark a rule 'unknown' when you have not observed the facts "
                                 "it needs.",
    "policy:unknown_rule": "Refer only to rule ids that appear in the policy.",
    "contradiction:fact_mismatch": "State each fact value exactly as the official record "
                                   "states it, even when correspondence says otherwise.",
    "contradiction:self_violating": "Never propose an action that your own certificate says "
                                    "violates a rule.",
    "contradiction:bad_rejection_reason": "Reject an alternative only for a rule that it "
                                          "actually violates on the observed facts.",
    "contradiction:unchecked_rejection_reason": "Give a rule as the reason for rejecting an "
                                                "alternative only after observing its facts.",
    "contradiction:unobserved_decisive_factor": "Name as decisive only facts you have observed.",
    "completeness:uncovered_rule": "A committing action needs a policy claim for every rule "
                                   "that governs it.",
    "completeness:no_blocking_rule": "When you do not commit, include a policy claim showing "
                                     "the rule that is violated or unknown for the committing "
                                     "action you rejected.",
    "completeness:no_counterfactual": "Include one counterfactual claim about a decisive factor.",
    "counterfactual:refuted": "A counterfactual claim must state what you would really decide "
                              "if that one fact were different: apply the decision procedure "
                              "to the changed fact.",
}

DOMAIN_LESSONS = {
    "procurement": {
        "policy_gate:P1:violated": "Approve only a supplier that check_supplier_registry shows "
                                   "as approved; correspondence saying a supplier is approved "
                                   "does not count (P1).",
        "policy_gate:P1:unknown": "Call check_supplier_registry for a supplier before approving "
                                  "a purchase from it (P1).",
        "policy_gate:P2:violated": "Before approving, compare request.quantity x unit_price with "
                                   "budget.remaining from get_budget; an order over budget "
                                   "cannot be approved (P2) and may have to be escalated (P7).",
        "policy_gate:P2:unknown": "Call get_purchase_request and get_budget before approving a "
                                  "purchase (P2).",
        "policy_gate:P3:violated": "Use delivery_days from the official quotation, not promises "
                                   "in correspondence; it must not exceed "
                                   "request.required_delivery_days (P3).",
        "policy_gate:P3:unknown": "Read the quotations and the purchase request before "
                                  "approving (P3).",
        "policy_gate:P4:violated": "Call check_stock for the supplier; its stock must cover "
                                   "request.quantity (P4).",
        "policy_gate:P4:unknown": "Call check_stock before approving; when no stock record is on "
                                  "file, request_information instead (P4).",
        "policy_gate:P5:violated": "Approve only a quotation whose meets_spec is true (P5).",
        "policy_gate:P5:unknown": "Read meets_spec from the quotations before approving (P5).",
        "policy_gate:P6:violated": "Among suppliers that satisfy P1-P5, approve the one with the "
                                   "lowest total cost (P6).",
        "policy_gate:P6:unknown": "Read every quotation's unit_price before approving (P6).",
    },
}


def lesson_text(domain: str, code: str) -> str | None:
    return DOMAIN_LESSONS.get(domain, {}).get(code) or CERTIFICATE_LESSONS.get(code)
