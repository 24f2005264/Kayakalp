"""Offline tests: no API key needed. A fake model returns fixed drafts so the
code-side rules (quote verification, plugs, schedule, ranking) are tested."""

from pathlib import Path

import pytest

from amber_procure import bid_leveling, compliance
from amber_procure.documents import load
from amber_procure.schemas import RunInfo, SourceRef

DATA = Path(__file__).resolve().parent.parent / "data" / "sample_project"
SPEC = DATA / "spec" / "26_23_00_lv_switchgear.md"
APEX_SUB = DATA / "submittals" / "apex_power_submittal.md"
BIDS = [DATA / "bids" / f for f in ("apex_power_bid.md", "corran_electric_bid.md", "brightline_switchgear_bid.md")]


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.run = RunInfo(agent="test", model="fake")

    def structured(self, system, user, output):
        return output.model_validate(self.responses.pop(0))

    def finish(self):
        return self.run


def ref(doc, line, quote):
    return {"doc_id": doc, "line": line, "quote": quote, "page": None, "verified": True}


# ------------------------------------------------------------ documents ----

def test_verify_finds_quote_and_fixes_line():
    doc = load(SPEC)
    r = doc.verify(SourceRef(doc_id=doc.doc_id, line=3, quote="not less than 100 kA symmetrical"))
    assert r.verified
    assert "100 kA" in doc.lines[r.line - 1]


def test_verify_rejects_invented_quote():
    doc = load(SPEC)
    r = doc.verify(SourceRef(doc_id=doc.doc_id, line=30, quote="aluminum bus is acceptable"))
    assert not r.verified


def test_verify_rejects_wrong_document():
    doc = load(SPEC)
    r = doc.verify(SourceRef(doc_id="other_doc", line=1, quote="LOW-VOLTAGE SWITCHGEAR"))
    assert not r.verified


# ----------------------------------------------------------- compliance ----

def test_compliance_rules():
    spec_id, sub_id = SPEC.stem, APEX_SUB.stem
    reqs = {"requirements": [
        {"id": "2.1.C", "article": "2.1.C", "topic": "SCCR", "requirement": ">= 100 kA",
         "source": ref(spec_id, 1, "not less than 100 kA symmetrical at 480 V")},
        {"id": "2.2.C", "article": "2.2.C", "topic": "Height", "requirement": "<= 96 in",
         "source": ref(spec_id, 1, "Maximum line-up height: 96 inches")},
        {"id": "1.2.C", "article": "1.2.C", "topic": "Seismic cert", "requirement": "AC156 cert",
         "source": ref(spec_id, 1, "Seismic Qualification Certificate")},
        {"id": "1.4.A", "article": "1.4.A", "topic": "Warranty", "requirement": "5 years",
         "source": ref(spec_id, 1, "for a period of five (5) years")},
    ]}
    check = {"vendor": "Apex Power Systems", "results": [
        {"requirement_id": "2.1.C", "status": "deviates", "severity": "major", "submitted_value": "65 kA",
         "explanation": "65 < 100", "confidence": 0.95,
         "submittal_source": ref(sub_id, 1, "Short-circuit current rating: 65 kA")},
        # complies, but the quote is invented -> must be downgraded to human review
        {"requirement_id": "2.2.C", "status": "complies", "severity": "none", "submitted_value": "90 in",
         "explanation": "fits", "confidence": 0.9,
         "submittal_source": ref(sub_id, 1, "height certified at 88 inches")},
        {"requirement_id": "1.2.C", "status": "missing", "severity": "major", "submitted_value": None,
         "explanation": "not provided", "confidence": 0.9, "submittal_source": None},
        # 1.4.A deliberately not returned -> must become needs_review
    ]}
    rep = compliance.check_compliance(str(SPEC), str(APEX_SUB), llm=FakeLLM([reqs, check]))
    f = {x.requirement_id: x for x in rep.findings}
    assert f["2.1.C"].status == "deviates" and f["2.1.C"].submittal_source.verified
    assert f["2.2.C"].needs_human_review and f["2.2.C"].confidence <= 0.4
    assert f["1.2.C"].status == "missing"
    assert f["1.4.A"].status == "needs_review"
    assert rep.vendor == "Apex Power Systems"
    # 2 of 4 findings need a person (> 25%), so the whole report goes to a person.
    assert rep.summary.recommended_action == "human_review_required"
    assert rep.run.unverified_quotes == 1


# --------------------------------------------------------- bid leveling ----

def _bid(vendor, doc, total, tq, lo, hi, lq):
    return {"vendor": vendor, "total_usd": total, "total_source": ref(doc, 1, tq),
            "line_items": [], "exclusions": [], "qualifications": [],
            "lead_time_weeks_min": lo, "lead_time_weeks_max": hi, "lead_time_source": ref(doc, 1, lq),
            "validity": None, "payment_terms": None}


def test_leveling_plugs_schedule_and_rank():
    a, c, b = (p.stem for p in BIDS)
    names = ["Apex Power Systems", "Corran Electric Co.", "Brightline Switchgear LLC"]
    drafts = [
        _bid(names[0], a, 890000, "TOTAL | 890,000", 30, 34, "Lead time: 30 to 34 weeks"),
        _bid(names[1], c, 861000, "Lump sum price", 22, 26, "Lead time 22-26 weeks"),
        _bid(names[2], b, 928000, "Total: $928,000", 38, 42, "Lead time: 38-42 weeks"),
    ]

    def cell(v, cov, amt=None, adder=None, src=None):
        return {"vendor": v, "coverage": cov, "priced_amount_usd": amt, "stated_adder_usd": adder,
                "note": "", "source": src}

    matrix = {"package": "LV switchgear", "rows": [
        {"scope_item": {"id": "startup", "name": "Startup and NETA testing", "basis": "3.1.A", "spec_source": None},
         "cells": [cell(names[0], "excluded", src=ref(a, 1, "Startup, inspection and NETA acceptance testing are excluded")),
                   cell(names[1], "included", 22500, src=ref(c, 1, "Startup and NETA ATS testing")),
                   cell(names[2], "included", 19000, src=ref(b, 1, "Startup and NETA ATS acceptance testing"))]},
        {"scope_item": {"id": "bus", "name": "Copper bus", "basis": "2.3.A", "spec_source": None},
         "cells": [cell(names[0], "included"), cell(names[1], "qualified", adder=82000,
                   src=ref(c, 1, "Copper bus available as an adder")), cell(names[2], "included")]},
        {"scope_item": {"id": "util", "name": "Utility coordination", "basis": "made up", "spec_source": None},
         "cells": [cell(names[0], "not_mentioned"), cell(names[1], "not_mentioned"), cell(names[2], "included")]},
    ]}
    rep = bid_leveling.level_bids([str(p) for p in BIDS], spec_path=str(SPEC), required_by="2027-07-15",
                                  as_of="2026-12-08", llm=FakeLLM(drafts + [matrix]))
    lv = {x.vendor: x for x in rep.leveled}
    assert lv[names[0]].plugs_usd == 22500            # highest other price, not the lowest
    assert lv[names[1]].plugs_usd == 82000            # own adder
    assert "Utility coordination" in lv[names[0]].unpriced_gaps  # nobody priced it: gap, no guess
    assert lv[names[1]].meets_required_date is True   # 26 wk <= ~28 wk available
    assert lv[names[0]].meets_required_date is False
    assert lv[names[2]].meets_required_date is False
    assert rep.leveled[0].vendor == names[1]          # on-time bidder ranks first
    assert rep.recommendation.vendor == names[1]
    assert rep.recommendation.decision == "award_with_conditions"


def test_leveling_needs_two_bids():
    with pytest.raises(ValueError):
        bid_leveling.level_bids([str(BIDS[0])], llm=FakeLLM([]))
