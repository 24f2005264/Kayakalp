"""Spec & submittal compliance specialist.

spec + supplier submittal  ->  ComplianceReport (one finding per spec requirement,
each citing the spec line and the submittal line it is based on).

Pipeline:
  1. Extract every testable requirement from the spec (LLM), verify each quote.
  2. Check requirements against the submittal in batches (LLM), verify each quote.
  3. Apply rules in code: unverified evidence or low confidence -> human review;
     requirements the model skipped -> needs_review. Summarise and recommend.
"""

from __future__ import annotations

import json
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .documents import Document, load
from .llm import LLM
from .schemas import (
    ComplianceFinding,
    ComplianceReport,
    ComplianceSummary,
    Requirement,
    SourceRef,
    clean_vendor,
)

REVIEW_THRESHOLD = 0.7
BATCH = 25

# ------------------------------------------------------------ LLM shapes ----


class _ReqDraft(BaseModel):
    requirements: list[Requirement]


class _CheckItem(BaseModel):
    requirement_id: str
    status: Literal["complies", "deviates", "missing", "needs_review"]
    severity: Literal["major", "minor", "none"]
    submitted_value: Optional[str]
    explanation: str
    confidence: float = Field(description="0.0-1.0: how sure you are of this status")
    submittal_source: Optional[SourceRef]


class _CheckDraft(BaseModel):
    vendor: str = Field(description="Vendor company name as written in the submittal, without labels in brackets, or 'unknown'")
    results: list[_CheckItem]


EXTRACT_SYSTEM = """You are a construction specifications engineer. You read a specification section and list every requirement a supplier's submittal can be checked against.

Rules:
- One requirement per testable obligation (a rating, material, standard, quantity, document to submit, warranty term, service, delivery condition). Split paragraphs that hold several obligations.
- Skip pure narrative and items that apply only to the installing contractor's field work, unless the supplier must provide them (e.g. startup by the manufacturer, training, delivery terms).
- `id` and `article` are the spec's own reference (e.g. "2.1.C"); if you split a paragraph, suffix ids: "2.4.A-1", "2.4.A-2".
- `requirement` must keep exact values, units and standard numbers.
- `source.doc_id` and `source.line` come from the [doc_id Ln] tag of the line you used; `source.quote` is 4-15 words copied exactly from that line.
- Never invent requirements that are not in the text."""

CHECK_SYSTEM = """You are a senior engineer reviewing a supplier submittal against specification requirements, line by line.

For each requirement decide:
- complies: the submittal explicitly states something that meets it.
- deviates: the submittal states something different, lower, or an alternative (including "by others", "to follow", "not included" for things the spec requires the supplier to provide with the submittal).
- missing: the submittal is silent on it.
- needs_review: the submittal says something relevant but you cannot decide (ambiguous, needs a drawing or calculation you do not have).

Rules:
- Commercial and delivery terms (freight/FOB, required on-site date, price, payment) are normally stated in the bid, not the submittal. If the submittal is silent on one, mark it missing with severity minor and say it should be confirmed in the bid.
- Judge only from the submittal text. Do not assume compliance from a product name or brand reputation.
- Numeric checks: compare values and units carefully (e.g. 65 kA < 100 kA is a deviation; 0.5% accuracy is worse than 0.2%). Experience requirements: compute years using the dates given.
- severity: major if it affects safety, electrical/structural rating, code compliance, physical fit, schedule or warranty; minor for documentation or cosmetic gaps; none when it complies.
- submittal_source: required for complies/deviates/needs_review. doc_id and line from the [doc_id Ln] tag, quote 3-15 words copied exactly from the submittal. Use null only for missing.
- confidence: be honest; below 0.7 means a person must check it.
- Return exactly one result per requirement id given, using the same requirement_id."""


# --------------------------------------------------------------- agent ----


def extract_requirements(llm: LLM, spec: Document) -> list[Requirement]:
    draft = llm.structured(
        EXTRACT_SYSTEM,
        f"Specification section:\n\n{spec.render()}",
        _ReqDraft,
    )
    reqs: list[Requirement] = []
    seen: set[str] = set()
    for r in draft.requirements:
        spec.verify(r.source)
        if not r.source.verified:
            llm.run.unverified_quotes += 1
        rid = r.id
        n = 2
        while rid in seen:  # keep ids unique
            rid = f"{r.id}-{n}"
            n += 1
        r.id = rid
        seen.add(rid)
        reqs.append(r)
    return reqs


def _check_batch(llm: LLM, submittal: Document, reqs: list[Requirement]) -> _CheckDraft:
    req_json = json.dumps(
        [{"requirement_id": r.id, "article": r.article, "topic": r.topic, "requirement": r.requirement} for r in reqs],
        indent=1,
    )
    user = f"Requirements to check:\n{req_json}\n\nSupplier submittal:\n\n{submittal.render()}"
    return llm.structured(CHECK_SYSTEM, user, _CheckDraft)


def check_compliance(
    spec_path: str,
    submittal_path: str,
    requirements: list[Requirement] | None = None,
    llm: LLM | None = None,
) -> ComplianceReport:
    llm = llm or LLM("spec_submittal_compliance")
    spec = load(spec_path)
    submittal = load(submittal_path)
    reqs = requirements if requirements is not None else extract_requirements(llm, spec)

    by_id: dict[str, _CheckItem] = {}
    vendor = "unknown"
    for i in range(0, len(reqs), BATCH):
        draft = _check_batch(llm, submittal, reqs[i : i + BATCH])
        if draft.vendor and draft.vendor.lower() != "unknown":
            vendor = clean_vendor(draft.vendor)
        for item in draft.results:
            by_id.setdefault(item.requirement_id, item)

    findings: list[ComplianceFinding] = []
    for r in reqs:
        item = by_id.get(r.id)
        if item is None:
            findings.append(
                ComplianceFinding(
                    requirement_id=r.id, article=r.article, topic=r.topic, requirement=r.requirement,
                    status="needs_review", severity="major", submitted_value=None,
                    explanation="The model returned no result for this requirement; check it by hand.",
                    confidence=0.0, needs_human_review=True, spec_source=r.source,
                )
            )
            continue

        conf = max(0.0, min(1.0, item.confidence))
        status = item.status
        explanation = item.explanation
        src = submittal.verify(item.submittal_source) if item.submittal_source else None
        if src is not None and not src.verified:
            llm.run.unverified_quotes += 1
        if status in ("complies", "deviates", "needs_review") and (src is None or not src.verified):
            # A judgement without evidence we can find in the document is not trusted.
            conf = min(conf, 0.4)
            explanation += " [Evidence quote could not be found in the submittal; verify by hand.]"
        if status == "missing" and src is not None and src.verified:
            # Model cited a real line while calling it missing: contradictory, ask a person.
            status = "needs_review"
            conf = min(conf, 0.5)
        if not r.source.verified:
            conf = min(conf, 0.5)
            explanation += " [Spec quote could not be verified.]"
        if status == "complies":
            severity = "none"
        else:
            severity = item.severity if item.severity != "none" else "minor"

        findings.append(
            ComplianceFinding(
                requirement_id=r.id, article=r.article, topic=r.topic, requirement=r.requirement,
                status=status, severity=severity, submitted_value=item.submitted_value,
                explanation=explanation, confidence=round(conf, 2),
                needs_human_review=status == "needs_review" or conf < REVIEW_THRESHOLD,
                spec_source=r.source, submittal_source=src,
            )
        )

    return ComplianceReport(
        vendor=vendor,
        spec_doc=spec.doc_id,
        submittal_doc=submittal.doc_id,
        summary=_summarise(findings),
        findings=findings,
        run=llm.finish(),
    )


def _summarise(findings: list[ComplianceFinding]) -> ComplianceSummary:
    count = lambda s: sum(1 for f in findings if f.status == s)  # noqa: E731
    total = len(findings)
    review = sum(1 for f in findings if f.needs_human_review)
    major = sum(1 for f in findings if f.status in ("deviates", "missing") and f.severity == "major")
    minor = sum(1 for f in findings if f.status in ("deviates", "missing") and f.severity == "minor")
    conf = round(sum(f.confidence for f in findings) / total, 2) if total else 0.0

    if total == 0 or review > 0.25 * total:
        action = "human_review_required"
    elif major:
        action = "revise_and_resubmit"
    elif minor or review:
        action = "approve_as_noted"
    else:
        action = "approve"
    return ComplianceSummary(
        total=total, complies=count("complies"), deviates=count("deviates"),
        missing=count("missing"), needs_review=count("needs_review"), flagged_for_person=review,
        recommended_action=action, confidence=conf,
    )
