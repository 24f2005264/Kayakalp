"""Bid leveling specialist.

bids (+ optional spec, compliance reports, required-on-site date)
    -> BidLevelingReport: common scope matrix, leveled totals, award recommendation.

The model reads documents (extract each bid; map bids onto one scope list).
Everything with a dollar sign or a date after that is computed in code:
  - gap plug = the highest price another bidder put on the same scope item,
  - "qualified" items use the bidder's own stated adder,
  - gaps nobody priced are listed, never guessed,
  - schedule check = lead time vs weeks left before the required date,
  - ranking and the recommendation follow fixed, stated rules.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .documents import DocSet, Document, load
from .llm import LLM
from .schemas import (
    BidLevelingReport,
    BidLineItem,
    BidTerm,
    ComplianceReport,
    ExtractedBid,
    LeveledBid,
    Recommendation,
    ScopeCell,
    ScopeItem,
    ScopeRow,
    SourceRef,
    clean_vendor,
)

# ------------------------------------------------------------ LLM shapes ----


class _BidDraft(BaseModel):
    vendor: str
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


class _Cell(BaseModel):
    vendor: str
    coverage: Literal["included", "excluded", "not_mentioned", "qualified"]
    priced_amount_usd: Optional[float]
    stated_adder_usd: Optional[float]
    note: str
    source: Optional[SourceRef]


class _Row(BaseModel):
    scope_item: ScopeItem
    cells: list[_Cell]


class _MatrixDraft(BaseModel):
    package: str = Field(description="Short name of the package being bid")
    rows: list[_Row]


EXTRACT_SYSTEM = """You are an experienced construction estimator. Extract the facts of one supplier bid into the schema.

Rules:
- vendor: the company name only, without labels in brackets.
- Copy numbers exactly as written; do not compute or round. Use null for anything the bid does not state.
- line_items: every priced or listed scope line. amount_usd only if the bid gives a price for that line.
- exclusions: everything the bid says is excluded, not included, by others, or FOB factory / freight extra.
- qualifications: conditions that change price, scope or risk (alternates, material substitutions, escalation clauses, validity limits, adders, payment terms that differ from normal).
- lead_time_weeks_min/max: convert months to weeks (x 4.33) and days to weeks (/ 7) if needed; same value for both if a single figure.
- Every source: doc_id and line from the [doc_id Ln] tag; quote is 3-15 words copied exactly from that line.
- Never invent a vendor, price, product or term that is not in the text."""

MATRIX_SYSTEM = """You are a senior estimator leveling competing bids for the same package onto one common scope.

1. Build the scope list: the deliverables that can be priced, included or excluded - equipment, accessories, spare parts, freight/delivery, field services (startup, testing, training), studies and certificates the supplier must provide (from the specification if given, plus anything that appears in any bid). One row per item; do not merge items that bids price separately.
   Do NOT make rows for technical ratings or performance requirements (voltage, ampacity, short-circuit rating, enclosure type, meter accuracy, dimensions), warranty terms, or submittal documents: a separate compliance specialist checks those against the submittal. The one exception: a row for a material or rating that a bid explicitly qualifies, substitutes or offers as an alternate (e.g. "priced with aluminum bus; copper is an adder").
   Do NOT add rows for work the specification does not ask the supplier to provide (e.g. installation, offloading or rigging "by others").
2. For every row and every bidder give exactly one cell:
   - included: the bid includes it (priced separately or inside another price).
   - excluded: the bid says it is excluded, not included, by others, extra, or available on request but not priced.
   - not_mentioned: the bid is silent.
   - qualified: the bid offers it only in a different form than specified (e.g. a substitute material) - put the bid's own stated price to bring it to spec, for the whole package, in stated_adder_usd (multiply per-unit adders by the quantity in the bid/spec and say so in note), or null if the bid gives none.
   - priced_amount_usd: only when the bid prices that item on its own line; null when it is bundled or not priced.
3. Every cell that is not not_mentioned needs a source: doc_id and line from the [doc_id Ln] tag, quote 3-15 words copied exactly.
4. scope_item.spec_source points at the specification line when the item comes from the spec.
Do not estimate costs. Do not invent anything not in the documents. Use the vendor names exactly as given in the list of bids."""


# ------------------------------------------------------------- helpers ----


def _key(name: str) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower()) if w not in {"the", "co", "inc", "llc", "ltd"}]
    return words[0] if words else name.lower()


def _verify_all(llm: LLM, docs: DocSet, refs: list[SourceRef | None]) -> tuple[int, int]:
    total = ok = 0
    for r in refs:
        if r is None:
            continue
        docs.verify(r)
        total += 1
        if r.verified:
            ok += 1
        else:
            llm.run.unverified_quotes += 1
    return ok, total


def extract_bid(llm: LLM, doc: Document) -> ExtractedBid:
    d = llm.structured(EXTRACT_SYSTEM, f"Bid document:\n\n{doc.render()}", _BidDraft)
    d.vendor = clean_vendor(d.vendor)
    return ExtractedBid(bid_doc=doc.doc_id, **d.model_dump())


def _weeks_available(required_by: str | None, as_of: str | None, approval_weeks: float) -> float | None:
    if not required_by:
        return None
    req = dt.date.fromisoformat(required_by)
    start = dt.date.fromisoformat(as_of) if as_of else dt.date.today()
    return round((req - start).days / 7 - approval_weeks, 1)


# --------------------------------------------------------------- agent ----


def level_bids(
    bid_paths: list[str],
    spec_path: str | None = None,
    compliance_reports: list[ComplianceReport | dict] | None = None,
    required_by: str | None = None,
    as_of: str | None = None,
    approval_weeks: float = 3.0,
    llm: LLM | None = None,
) -> BidLevelingReport:
    """Level bids onto one scope.

    required_by: ISO date the equipment must be on site. as_of: ISO date of today
    (default: system date). approval_weeks: time allowed for submittal approval
    before the lead time starts.
    """
    if len(bid_paths) < 2:
        raise ValueError("Bid leveling needs at least two bids.")
    llm = llm or LLM("bid_leveling")
    bid_docs = [load(p) for p in bid_paths]
    spec = load(spec_path) if spec_path else None
    docs = DocSet(bid_docs + ([spec] if spec else []))

    # 1. Extract each bid.
    bids = [extract_bid(llm, d) for d in bid_docs]
    refs: list[SourceRef | None] = []
    for b in bids:
        refs += [b.total_source, b.lead_time_source]
        refs += [li.source for li in b.line_items] + [t.source for t in b.exclusions + b.qualifications]

    # 2. Map onto a common scope.
    names = [b.vendor for b in bids]
    parts = [f"Bidders (use these names exactly): {json.dumps(names)}"]
    if spec:
        parts.append(f"Specification:\n\n{spec.render()}")
    for d in bid_docs:
        parts.append(f"Bid:\n\n{d.render()}")
    m = llm.structured(MATRIX_SYSTEM, "\n\n---\n\n".join(parts), _MatrixDraft)

    rows: list[ScopeRow] = []
    for r in m.rows:
        cells_by_vendor = {_key(c.vendor): c for c in r.cells}
        cells = []
        for v in names:
            c = cells_by_vendor.get(_key(v))
            if c is None:
                cells.append(ScopeCell(vendor=v, coverage="not_mentioned", note="No cell returned by the model."))
            else:
                cells.append(ScopeCell(vendor=v, **c.model_dump(exclude={"vendor"})))
        refs += [c.source for c in cells] + [r.scope_item.spec_source]
        rows.append(ScopeRow(scope_item=r.scope_item, cells=cells))

    verified, total_refs = _verify_all(llm, docs, refs)

    # 3. Plugs, computed in code.
    gaps: dict[str, list[str]] = {v: [] for v in names}
    plugs: dict[str, float] = {v: 0.0 for v in names}
    for row in rows:
        priced = [(c.priced_amount_usd, c.vendor) for c in row.cells if c.priced_amount_usd and c.coverage == "included"]
        for c in row.cells:
            if c.coverage == "included":
                continue
            if c.coverage == "qualified":
                if c.stated_adder_usd:
                    c.plug_usd = c.stated_adder_usd
                    c.plug_basis = "Bidder's own stated adder to meet the spec"
                else:
                    c.plug_basis = "Qualified with no stated adder; cost to bring to spec unknown"
                    gaps[c.vendor].append(row.scope_item.name)
            else:
                others = [(a, v) for a, v in priced if v != c.vendor]
                if others:
                    amount, src_vendor = max(others)
                    c.plug_usd = amount
                    c.plug_basis = f"Highest separate price for this item from another bidder ({src_vendor})"
                else:
                    c.plug_basis = "No bidder priced this item separately; cost unknown"
                    gaps[c.vendor].append(row.scope_item.name)
            plugs[c.vendor] += c.plug_usd

    # 4. Schedule, compliance, risks.
    weeks_left = _weeks_available(required_by, as_of, approval_weeks)
    comp_by_key: dict[str, ComplianceReport] = {}
    for cr in compliance_reports or []:
        cr = cr if isinstance(cr, ComplianceReport) else ComplianceReport.model_validate(cr)
        comp_by_key[_key(cr.vendor)] = cr

    leveled: list[LeveledBid] = []
    for b in bids:
        risks: list[str] = []
        meets = None
        lt = None
        if b.lead_time_weeks_max is not None or b.lead_time_weeks_min is not None:
            lo = b.lead_time_weeks_min if b.lead_time_weeks_min is not None else b.lead_time_weeks_max
            hi = b.lead_time_weeks_max if b.lead_time_weeks_max is not None else lo
            lt = f"{lo:g}-{hi:g}" if lo != hi else f"{lo:g}"
            if weeks_left is not None:
                if hi <= weeks_left:
                    meets = True
                elif lo > weeks_left:
                    meets = False
                    risks.append(f"Lead time {lt} wk exceeds the {weeks_left:g} wk available before {required_by}.")
                else:
                    meets = False
                    risks.append(f"Lead time {lt} wk only partly fits the {weeks_left:g} wk available; late at the upper end.")
        else:
            risks.append("Bid states no lead time.")

        # Order matters: the most serious risks first (they are quoted in the recommendation).
        cr = comp_by_key.get(_key(b.vendor))
        dev = mis = None
        if cr:
            dev, mis = cr.summary.deviates, cr.summary.missing
            majors = [f for f in cr.findings if f.status in ("deviates", "missing") and f.severity == "major"]
            for f in majors:
                risks.append(f"Compliance ({f.article}, {f.status}): {f.topic} - {f.submitted_value or 'not stated'}")
        elif compliance_reports is not None:
            risks.append("No submittal reviewed for this vendor; compliance unknown.")

        priced_items = [li.amount_usd for li in b.line_items if li.amount_usd is not None]
        if b.total_usd and priced_items and len(priced_items) == len(b.line_items):
            if abs(sum(priced_items) - b.total_usd) > 1:
                risks.append(f"Line items add up to ${sum(priced_items):,.0f}, not the stated total ${b.total_usd:,.0f}.")
        if b.total_usd is None:
            risks.append("No total price stated.")
        if gaps[b.vendor]:
            risks.append("Unpriced scope gaps: " + ", ".join(gaps[b.vendor]))
        for q in b.qualifications:
            risks.append(f"Qualification: {q.text}")

        leveled.append(
            LeveledBid(
                vendor=b.vendor,
                base_total_usd=b.total_usd,
                plugs_usd=round(plugs[b.vendor], 2),
                leveled_total_usd=round(b.total_usd + plugs[b.vendor], 2) if b.total_usd is not None else None,
                unpriced_gaps=gaps[b.vendor],
                lead_time_weeks=lt,
                meets_required_date=meets,
                compliance_deviations=dev,
                compliance_missing=mis,
                risks=risks,
            )
        )

    recommendation = _recommend(leveled, comp_by_key, verified, total_refs, required_by)
    return BidLevelingReport(
        package=m.package, required_by=required_by, weeks_available=weeks_left, bids=bids, scope_matrix=rows, leveled=leveled,
        recommendation=recommendation, run=llm.finish(),
    )


def _major_issues(lb: LeveledBid, comp: dict[str, ComplianceReport]) -> int:
    cr = comp.get(_key(lb.vendor))
    if not cr:
        return 0
    return sum(1 for f in cr.findings if f.status in ("deviates", "missing") and f.severity == "major")


def _recommend(
    leveled: list[LeveledBid],
    comp: dict[str, ComplianceReport],
    verified: int,
    total_refs: int,
    required_by: str | None,
) -> Recommendation:
    """Fixed, explainable rule: schedule first, then major compliance issues, then leveled price."""

    def sort_key(lb: LeveledBid):
        late = 1 if lb.meets_required_date is False else 0
        return (late, _major_issues(lb, comp), len(lb.unpriced_gaps), lb.leveled_total_usd or float("inf"))

    ordered = sorted(leveled, key=sort_key)
    for i, lb in enumerate(ordered, start=1):
        lb.rank = i
    leveled.sort(key=lambda x: x.rank or 0)

    verified_ratio = verified / total_refs if total_refs else 0.0
    confidence = round(verified_ratio * (0.9 if any(lb.unpriced_gaps for lb in leveled) else 1.0), 2)
    best = ordered[0]
    cheapest = min((lb for lb in leveled if lb.leveled_total_usd is not None),
                   key=lambda x: x.leveled_total_usd, default=None)

    reasons = [f"Rule: on-time delivery first, then fewest major compliance issues, then fewest unpriced gaps, then lowest leveled price."]
    if best.leveled_total_usd is not None:
        reasons.append(
            f"{best.vendor}: base ${best.base_total_usd:,.0f} + plugs ${best.plugs_usd:,.0f} = leveled ${best.leveled_total_usd:,.0f}."
        )
    if cheapest and cheapest.vendor != best.vendor:
        reasons.append(
            f"{cheapest.vendor} is cheapest leveled (${cheapest.leveled_total_usd:,.0f}) but ranks lower: "
            + "; ".join(r.rstrip(".") for r in cheapest.risks[:2]) + "."
        )
    if best.meets_required_date:
        reasons.append(f"{best.vendor} lead time {best.lead_time_weeks} wk fits the required date {required_by}.")

    conditions = [r for r in best.risks if not r.startswith("Lead time")]
    if best.meets_required_date is False:
        decision = "human_review_required"
        reasons.append("No bid meets the required on-site date; the schedule or the package must change.")
    elif confidence < 0.6:
        decision = "human_review_required"
        reasons.append("Too many sources could not be verified to recommend without a person checking.")
    elif conditions:
        decision = "award_with_conditions"
    else:
        decision = "award"
    return Recommendation(
        vendor=best.vendor if decision != "human_review_required" else None,
        decision=decision, reasons=reasons, conditions=conditions, confidence=confidence,
    )
