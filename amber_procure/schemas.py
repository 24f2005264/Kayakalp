"""Shared data formats for every specialist in the suite.

One specialist's output is another's input, so every agent speaks in these types.
Every claim carries a SourceRef (document + line/page + verbatim quote) that is
checked against the source file in code before it is returned.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

SCHEMA_VERSION = "amber-procure/1.0"


def clean_vendor(name: str) -> str:
    """'CORRAN ELECTRIC CO. (FICTIONAL SAMPLE VENDOR)' -> 'Corran Electric Co.'"""
    import re

    name = re.sub(r"\s*\([^)]*\)", "", name or "").strip() or (name or "").strip()
    if name.isupper():
        name = " ".join(w if w in {"LLC", "LP", "USA", "LV", "MV"} else w.title() for w in name.split())
    return name


# ---------------------------------------------------------------- shared ----

class SourceRef(BaseModel):
    """Where a claim came from. `verified` is set by code, never by the model."""

    doc_id: str = Field(description="Document id as shown in the [doc_id L<n>] tags")
    line: int = Field(description="Line number the quote starts on")
    page: Optional[int] = Field(default=None, description="PDF page, if the document is a PDF")
    quote: str = Field(description="Short verbatim quote copied from the document")
    verified: bool = Field(default=False, description="True when the quote was found in the document")


class RunInfo(BaseModel):
    agent: str
    schema_version: str = SCHEMA_VERSION
    model: str
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    est_cost_usd: float = 0.0
    seconds: float = 0.0
    unverified_quotes: int = Field(
        default=0, description="Quotes the model gave that could not be found in the source; these lower confidence"
    )


# ------------------------------------------------------------ compliance ----

ComplianceStatus = Literal["complies", "deviates", "missing", "needs_review"]


class Requirement(BaseModel):
    id: str = Field(description="Stable id, e.g. the article reference '2.1.C'")
    article: str = Field(description="Article/paragraph reference in the spec, e.g. '2.1.C'")
    topic: str = Field(description="2-5 word topic, e.g. 'Short-circuit rating'")
    requirement: str = Field(description="The requirement in plain words, including the exact value/standard")
    source: SourceRef


class ComplianceFinding(BaseModel):
    requirement_id: str
    article: str
    topic: str
    requirement: str
    status: ComplianceStatus
    severity: Literal["major", "minor", "none"] = Field(
        description="major = affects safety, rating, code compliance, fit or schedule; minor = documentation/cosmetic"
    )
    submitted_value: Optional[str] = Field(default=None, description="What the submittal offers, if stated")
    explanation: str
    confidence: float = Field(ge=0, le=1)
    needs_human_review: bool
    spec_source: SourceRef
    submittal_source: Optional[SourceRef] = None


class ComplianceSummary(BaseModel):
    total: int
    complies: int
    deviates: int
    missing: int
    needs_review: int
    flagged_for_person: int = Field(default=0, description="Findings with needs_human_review=true (any status)")
    recommended_action: Literal[
        "approve", "approve_as_noted", "revise_and_resubmit", "human_review_required"
    ]
    confidence: float


class ComplianceReport(BaseModel):
    kind: Literal["compliance_report"] = "compliance_report"
    vendor: str
    spec_doc: str
    submittal_doc: str
    summary: ComplianceSummary
    findings: list[ComplianceFinding]
    run: RunInfo


# ---------------------------------------------------------- bid leveling ----

Coverage = Literal["included", "excluded", "not_mentioned", "qualified"]


class BidLineItem(BaseModel):
    description: str
    amount_usd: Optional[float] = Field(default=None, description="Price for this line if the bid states one")
    source: SourceRef


class BidTerm(BaseModel):
    text: str = Field(description="The exclusion, qualification or condition in plain words")
    source: SourceRef


class ExtractedBid(BaseModel):
    vendor: str
    bid_doc: str
    total_usd: Optional[float]
    total_source: Optional[SourceRef]
    line_items: list[BidLineItem]
    exclusions: list[BidTerm]
    qualifications: list[BidTerm]
    lead_time_weeks_min: Optional[float]
    lead_time_weeks_max: Optional[float]
    lead_time_source: Optional[SourceRef]
    validity: Optional[str]
    payment_terms: Optional[str]


class ScopeItem(BaseModel):
    id: str
    name: str
    basis: str = Field(description="Why this is in scope: spec article or bid text")
    spec_source: Optional[SourceRef] = None


class ScopeCell(BaseModel):
    vendor: str
    coverage: Coverage
    priced_amount_usd: Optional[float] = Field(
        default=None, description="Separately priced amount for this scope item in this bid, if any"
    )
    stated_adder_usd: Optional[float] = Field(
        default=None,
        description="For 'qualified': the bid's own stated price to bring this item to spec, for the whole package",
    )
    note: str
    source: Optional[SourceRef] = None
    plug_usd: float = Field(default=0.0, description="Cost added to level this bid (computed in code)")
    plug_basis: Optional[str] = None


class ScopeRow(BaseModel):
    scope_item: ScopeItem
    cells: list[ScopeCell]


class LeveledBid(BaseModel):
    vendor: str
    base_total_usd: Optional[float]
    plugs_usd: float
    leveled_total_usd: Optional[float]
    unpriced_gaps: list[str] = Field(description="Scope items missing from this bid that no other bid priced")
    lead_time_weeks: Optional[str]
    meets_required_date: Optional[bool]
    compliance_deviations: Optional[int] = None
    compliance_missing: Optional[int] = None
    risks: list[str]
    rank: Optional[int] = None


class Recommendation(BaseModel):
    vendor: Optional[str]
    decision: Literal["award", "award_with_conditions", "human_review_required"]
    reasons: list[str]
    conditions: list[str]
    confidence: float


class BidLevelingReport(BaseModel):
    kind: Literal["bid_leveling_report"] = "bid_leveling_report"
    package: str
    required_by: Optional[str] = None
    weeks_available: Optional[float] = Field(
        default=None, description="Weeks from as_of to required_by, minus submittal approval time"
    )
    bids: list[ExtractedBid]
    scope_matrix: list[ScopeRow]
    leveled: list[LeveledBid]
    recommendation: Recommendation
    run: RunInfo
