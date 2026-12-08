"""The suite working together: compliance reports feed bid leveling."""

from __future__ import annotations

from pydantic import BaseModel

from .bid_leveling import level_bids
from .compliance import check_compliance, extract_requirements
from .documents import load
from .llm import LLM
from .schemas import SCHEMA_VERSION, BidLevelingReport, ComplianceReport


class PackageReview(BaseModel):
    kind: str = "package_review"
    schema_version: str = SCHEMA_VERSION
    compliance: list[ComplianceReport]
    leveling: BidLevelingReport
    total_cost_usd: float
    total_seconds: float


def review_package(
    spec_path: str,
    submittal_paths: list[str],
    bid_paths: list[str],
    required_by: str | None = None,
    as_of: str | None = None,
    approval_weeks: float = 3.0,
    log=print,
) -> PackageReview:
    # Extract requirements once and reuse them for every submittal.
    req_llm = LLM("spec_requirement_extraction")
    log(f"Reading spec {spec_path} ...")
    reqs = extract_requirements(req_llm, load(spec_path))
    req_run = req_llm.finish()
    log(f"  {len(reqs)} requirements found.")

    reports = []
    for path in submittal_paths:
        log(f"Checking submittal {path} ...")
        r = check_compliance(spec_path, path, requirements=reqs)
        s = r.summary
        log(f"  {r.vendor}: {s.complies} comply, {s.deviates} deviate, {s.missing} missing, "
            f"{s.needs_review} need review, {s.flagged_for_person} flagged for a person -> {s.recommended_action}")
        reports.append(r)

    log(f"Leveling {len(bid_paths)} bids ...")
    lev = level_bids(bid_paths, spec_path=spec_path, compliance_reports=reports,
                     required_by=required_by, as_of=as_of, approval_weeks=approval_weeks)
    runs = [req_run] + [r.run for r in reports] + [lev.run]
    return PackageReview(
        compliance=reports,
        leveling=lev,
        total_cost_usd=round(sum(r.est_cost_usd for r in runs), 4),
        total_seconds=round(sum(r.seconds for r in runs), 1),
    )
