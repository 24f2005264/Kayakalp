"""OFFLINE DEMO - shows the pipeline working without an API key.

The model's answers are replaced by pre-written answers for the sample files
(what a correct model run is expected to return). Everything after the model call
runs for real: quote verification against the files, review rules, gap plugs,
schedule check, ranking and the report.

One answer contains a deliberately invented quote, to show the verifier catching it.

This is NOT a real model run. Do not present its output as one.
Run:  python -m amber_procure.offline_demo
"""

from __future__ import annotations

from pathlib import Path

from . import bid_leveling, compliance, pipeline
from .schemas import RunInfo

DATA = Path(__file__).resolve().parent.parent / "data" / "sample_project"
SPEC = "26_23_00_lv_switchgear"
APEX_S, CORRAN_S = "apex_power_submittal", "corran_electric_submittal"
APEX_B, CORRAN_B, BRIGHT_B = "apex_power_bid", "corran_electric_bid", "brightline_switchgear_bid"


def R(doc, quote, line=1):
    return {"doc_id": doc, "line": line, "quote": quote, "page": None, "verified": False}


# ------------------------------------------------------------ requirements ----
REQS = [
    ("1.2.C", "Seismic certificate", "Seismic qualification certificate, shake-table tested to ICC-ES AC156", "Seismic Qualification Certificate"),
    ("1.2.D", "Arc-flash study", "Short-circuit coordination and arc-flash study submitted", "Short-circuit coordination and arc-flash study results"),
    ("1.3.A", "UL listing", "Listed and labeled to UL 1558", "listed and labeled by a Nationally Recognized Testing Laboratory"),
    ("1.3.C", "Manufacturer experience", "Minimum 10 years producing this type of switchgear", "minimum of ten (10) years of experience"),
    ("1.4.A", "Warranty", "5 years from Substantial Completion", "for a period of five (5) years from the date of Substantial Completion"),
    ("2.1.B", "Main bus rating", "Main bus continuous rating 4000 A", "Main bus continuous rating: 4000 A"),
    ("2.1.C", "Short-circuit rating", "SCCR not less than 100 kA symmetrical at 480 V", "not less than 100 kA symmetrical at 480 V"),
    ("2.2.C", "Line-up height", "Maximum line-up height 96 inches", "Maximum line-up height: 96 inches"),
    ("2.3.A", "Bus material", "Copper phase, neutral and ground bus; aluminum not acceptable", "Aluminum bus is not acceptable"),
    ("2.3.B", "Bus plating", "Silver-plated at all joints", "Bus shall be silver-plated at all joints"),
    ("2.4.D", "Arc-energy reduction", "Energy-reducing maintenance switch on breakers 1200 A and up (NEC 240.87)", "energy-reducing maintenance switch complying with NEC 240.87"),
    ("2.5.A", "Meter accuracy", "Power quality meter, 0.2 % accuracy per ANSI C12.20", "revenue-grade accuracy of 0.2 percent per ANSI C12.20"),
    ("2.5.B", "Communications", "Meters and trip units on Modbus TCP/IP", "communicate over Modbus TCP/IP"),
    ("2.6.B", "Spare breakers", "One spare feeder breaker of each frame size per line-up", "one (1) spare feeder breaker of each frame size per line-up"),
    ("3.1.A", "Startup and testing", "Manufacturer startup and NETA ATS testing", "startup, inspection and testing in accordance with NETA ATS"),
    ("3.1.B", "Owner training", "Minimum 8 hours on-site training", "minimum eight (8) hours on site"),
]
REQ_DRAFT = {"requirements": [
    {"id": a, "article": a, "topic": t, "requirement": r, "source": R(SPEC, q)} for a, t, r, q in REQS
]}


def C(rid, status, sev, val, why, conf, doc=None, quote=None):
    return {"requirement_id": rid, "status": status, "severity": sev, "submitted_value": val,
            "explanation": why, "confidence": conf, "submittal_source": R(doc, quote) if quote else None}


APEX_CHECK = {"vendor": "Apex Power Systems", "results": [
    C("1.2.C", "deviates", "major", "Not included", "Submittal states seismic certification is not included.", 0.95, APEX_S, "Seismic certification: not included in this submittal"),
    C("1.2.D", "deviates", "major", "To follow after award", "Study is required with the submittal but deferred.", 0.9, APEX_S, "arc-flash study - to follow after award"),
    C("1.3.A", "complies", "none", "UL 1558", "Listed to UL 1558.", 0.95, APEX_S, "Listed to UL 1558"),
    C("1.3.C", "complies", "none", "Since 2009 (17 years)", "17 years >= 10 years.", 0.85, APEX_S, "manufactured low-voltage switchgear since 2009"),
    C("1.4.A", "deviates", "major", "2 years from shipment", "2 years from shipment is shorter and starts earlier than 5 years from Substantial Completion.", 0.95, APEX_S, "two (2) years from date of shipment"),
    C("2.1.B", "complies", "none", "4000 A", "Matches.", 0.97, APEX_S, "Main bus continuous current: 4000 A"),
    C("2.1.C", "deviates", "major", "65 kA", "65 kA is below the required 100 kA.", 0.97, APEX_S, "Short-circuit current rating: 65 kA symmetrical at 480 V"),
    C("2.2.C", "complies", "none", "90 in", "90 in <= 96 in.", 0.95, APEX_S, "Overall height: 90 in"),
    C("2.3.A", "complies", "none", "Copper", "Copper bus.", 0.93, APEX_S, "Bus material: copper, silver-plated joints"),
    C("2.3.B", "complies", "none", "Silver-plated joints", "Matches.", 0.93, APEX_S, "Bus material: copper, silver-plated joints"),
    C("2.4.D", "complies", "none", "Provided, NEC 240.87", "Matches.", 0.95, APEX_S, "Energy-reducing maintenance switch provided on all breakers 1200 A and above"),
    C("2.5.A", "complies", "none", "0.2 % ANSI C12.20", "Matches.", 0.95, APEX_S, "0.2% accuracy class per ANSI C12.20"),
    C("2.5.B", "complies", "none", "Modbus TCP/IP", "Matches.", 0.95, APEX_S, "Modbus TCP/IP Ethernet port on every meter and trip unit"),
    C("2.6.B", "complies", "none", "One per frame size per line-up", "Matches.", 0.93, APEX_S, "Spare parts: one spare feeder breaker of each frame size per line-up"),
    C("3.1.A", "complies", "none", "Startup + NETA ATS", "Matches.", 0.93, APEX_S, "Startup, inspection and NETA ATS acceptance testing"),
    C("3.1.B", "complies", "none", "8 hours on site", "Matches.", 0.95, APEX_S, "Owner training: 8 hours on site"),
]}

CORRAN_CHECK = {"vendor": "Corran Electric Co.", "results": [
    C("1.2.C", "complies", "none", "AC156 certificate, Appendix S", "Matches.", 0.9, CORRAN_S, "shake-table tested to ICC-ES AC156"),
    C("1.2.D", "complies", "none", "Study attached, Appendix C", "Provided.", 0.9, CORRAN_S, "attached as Appendix C"),
    C("1.3.A", "complies", "none", "UL 1558", "Listed.", 0.95, CORRAN_S, "UL 1558 listed"),
    C("1.3.C", "complies", "none", "Since 1994 (32 years)", "32 years >= 10 years.", 0.85, CORRAN_S, "Corran has built switchgear since 1994"),
    C("1.4.A", "complies", "none", "5 years from Substantial Completion", "Matches.", 0.95, CORRAN_S, "Five (5) year parts and labor warranty from Substantial Completion"),
    C("2.1.B", "complies", "none", "4000 A", "Matches.", 0.97, CORRAN_S, "Main bus 4000A continuous"),
    C("2.1.C", "complies", "none", "100 kA", "Matches.", 0.97, CORRAN_S, "SCCR 100kA sym @ 480V"),
    C("2.2.C", "deviates", "major", "102 in", "102 in exceeds the 96 in room limit.", 0.95, CORRAN_S, "Line-up height 102 inches"),
    C("2.3.A", "deviates", "major", "Aluminum phase and neutral bus", "Aluminum bus is explicitly not acceptable.", 0.97, CORRAN_S, "Phase and neutral bus: aluminum"),
    C("2.3.B", "deviates", "minor", "Tin-plated joints", "Tin-plated, not silver-plated.", 0.9, CORRAN_S, "aluminum, tin-plated joints"),
    C("2.4.D", "complies", "none", "Maintenance mode switch, NEC 240.87", "Matches.", 0.93, CORRAN_S, "maintenance mode switch per NEC 240.87"),
    C("2.5.A", "deviates", "major", "0.5 % (class 0.5S)", "0.5 % is less accurate than the required 0.2 %.", 0.92, CORRAN_S, "accuracy 0.5%"),
    # Deliberately invented quote (the submittal never mentions BACnet): the verifier must catch it.
    C("2.5.B", "complies", "none", "Modbus TCP/IP", "Matches.", 0.9, CORRAN_S, "Modbus TCP/IP with BACnet gateway"),
    C("2.6.B", "complies", "none", "One per frame size per line-up", "Matches.", 0.9, CORRAN_S, "Spare breakers: one per frame size per line-up"),
    C("3.1.A", "complies", "none", "Startup + NETA ATS", "Matches.", 0.93, CORRAN_S, "Startup and NETA ATS testing by Corran field engineer"),
    C("3.1.B", "missing", "minor", None, "Submittal does not mention owner training.", 0.85),
]}


def LI(doc, desc, amt, quote):
    return {"description": desc, "amount_usd": amt, "source": R(doc, quote)}


def T(doc, text, quote):
    return {"text": text, "source": R(doc, quote)}


BID_DRAFTS = {
    APEX_B: {"vendor": "Apex Power Systems", "total_usd": 890000, "total_source": R(APEX_B, "TOTAL | 890,000"),
             "line_items": [
                 LI(APEX_B, "SWGR-1A line-up", 412000, "LVX-4000 switchgear line-up SWGR-1A"),
                 LI(APEX_B, "SWGR-1B line-up", 412000, "LVX-4000 switchgear line-up SWGR-1B"),
                 LI(APEX_B, "Spare feeder breakers", 38500, "Spare feeder breakers, one per frame size per line-up"),
                 LI(APEX_B, "Lifting and racking devices", 14200, "Lifting device and remote racking device (2 sets)"),
                 LI(APEX_B, "Freight to jobsite", 9800, "Freight to jobsite"),
                 LI(APEX_B, "Owner training 8 h", 3500, "Owner training, 8 hours on site")],
             "exclusions": [
                 T(APEX_B, "Startup, inspection and NETA testing", "Startup, inspection and NETA acceptance testing are excluded"),
                 T(APEX_B, "Short-circuit / arc-flash study", "Short-circuit, coordination and arc-flash study excluded"),
                 T(APEX_B, "Seismic certification", "Seismic certification excluded")],
             "qualifications": [],
             "lead_time_weeks_min": 30, "lead_time_weeks_max": 34,
             "lead_time_source": R(APEX_B, "Lead time: 30 to 34 weeks after approved submittals"),
             "validity": "60 days", "payment_terms": "Net 30"},
    CORRAN_B: {"vendor": "Corran Electric Co.", "total_usd": 861000, "total_source": R(CORRAN_B, "Lump sum price for the following scope: USD 861,000"),
               "line_items": [
                   LI(CORRAN_B, "Two Titan-LV line-ups", 768000, "Two Titan-LV switchgear line-ups"),
                   LI(CORRAN_B, "Lifting and racking devices", 12000, "Lifting device and remote racking device, one per line-up"),
                   LI(CORRAN_B, "Startup and NETA ATS", 22500, "Startup and NETA ATS testing by Corran field engineer"),
                   LI(CORRAN_B, "Arc-flash study", 18500, "Short-circuit / coordination / arc-flash study by Corran PE"),
                   LI(CORRAN_B, "Seismic certification", 6000, "Seismic certification (AC156)"),
                   LI(CORRAN_B, "Spare breakers", 34000, "Spare breakers, one per frame size per line-up")],
               "exclusions": [
                   T(CORRAN_B, "Freight (FOB factory, billed at cost)", "Equipment is sold FOB factory"),
                   T(CORRAN_B, "Owner training", "Owner training.")],
               "qualifications": [
                   T(CORRAN_B, "Priced with aluminum bus; copper is +$41,000 per line-up", "Copper bus available as an adder of $41,000 per line-up"),
                   T(CORRAN_B, "Metals escalation if not released within 30 days", "Price subject to metals escalation clause"),
                   T(CORRAN_B, "20 % with order, balance Net 45", "20% with order, balance Net 45")],
               "lead_time_weeks_min": 22, "lead_time_weeks_max": 26,
               "lead_time_source": R(CORRAN_B, "Lead time 22-26 weeks after approval"),
               "validity": None, "payment_terms": "20% with order, balance Net 45"},
    BRIGHT_B: {"vendor": "Brightline Switchgear LLC", "total_usd": 928000, "total_source": R(BRIGHT_B, "Total: $928,000"),
               "line_items": [
                   LI(BRIGHT_B, "(2) 4000 A line-ups, copper, 100 kA", 905000, "4000A 480Y/277V switchgear line-ups, copper bus, 100 kA SCCR"),
                   LI(BRIGHT_B, "Startup and NETA ATS", 19000, "Startup and NETA ATS acceptance testing: $19,000"),
                   LI(BRIGHT_B, "Owner training 8 h", 4000, "Owner training (8 hours on site): $4,000"),
                   LI(BRIGHT_B, "Freight (in equipment price)", None, "Freight to jobsite included in equipment price"),
                   LI(BRIGHT_B, "Lifting and racking (in equipment price)", None, "Lifting device and remote racking device per line-up")],
               "exclusions": [
                   T(BRIGHT_B, "Spare breakers", "Spare breakers are not included"),
                   T(BRIGHT_B, "Arc-flash study and seismic certificate not priced", "Arc-flash study and seismic certificate available on request; not priced")],
               "qualifications": [T(BRIGHT_B, "Submittals 3 weeks after award (none reviewed yet)", "Submittals will be provided within 3 weeks of award")],
               "lead_time_weeks_min": 38, "lead_time_weeks_max": 42,
               "lead_time_source": R(BRIGHT_B, "Lead time: 38-42 weeks from release"),
               "validity": "45 days", "payment_terms": None},
}

A, Co, B = "Apex Power Systems", "Corran Electric Co.", "Brightline Switchgear LLC"


def cell(v, cov, amt=None, adder=None, doc=None, quote=None, note=""):
    return {"vendor": v, "coverage": cov, "priced_amount_usd": amt, "stated_adder_usd": adder,
            "note": note, "source": R(doc, quote) if quote else None}


def row(iid, name, basis, spec_quote, cells):
    return {"scope_item": {"id": iid, "name": name, "basis": basis,
                           "spec_source": R(SPEC, spec_quote) if spec_quote else None}, "cells": cells}


MATRIX = {"package": "Project Alpha Ph.1 - 480 V LV switchgear (26 23 00)", "rows": [
    row("swgr", "Switchgear line-ups SWGR-1A/1B", "1.1.B", "two (2) switchgear line-ups", [
        cell(A, "included", 824000, doc=APEX_B, quote="LVX-4000 switchgear line-up SWGR-1A"),
        cell(Co, "included", 768000, doc=CORRAN_B, quote="Two Titan-LV switchgear line-ups"),
        cell(B, "included", 905000, doc=BRIGHT_B, quote="switchgear line-ups, copper bus, 100 kA SCCR")]),
    row("cu", "Copper bus (spec 2.3.A)", "2.3.A", "Aluminum bus is not acceptable", [
        cell(A, "included", doc=APEX_B, quote="LVX-4000 switchgear line-up SWGR-1A per submittal 26 23 00-001",
             note="Bid is priced per submittal 26 23 00-001, which offers copper bus"),
        cell(Co, "qualified", adder=82000, doc=CORRAN_B, quote="Copper bus available as an adder of $41,000 per line-up",
             note="$41,000 x 2 line-ups"),
        cell(B, "included", doc=BRIGHT_B, quote="copper bus, 100 kA SCCR")]),
    row("spares", "Spare feeder breakers", "2.6.B", "spare feeder breaker of each frame size", [
        cell(A, "included", 38500, doc=APEX_B, quote="Spare feeder breakers, one per frame size per line-up"),
        cell(Co, "included", 34000, doc=CORRAN_B, quote="Spare breakers, one per frame size per line-up"),
        cell(B, "excluded", doc=BRIGHT_B, quote="Spare breakers are not included")]),
    row("lift", "Lifting and remote racking devices", "2.6.A", "one (1) breaker lifting device", [
        cell(A, "included", 14200, doc=APEX_B, quote="Lifting device and remote racking device (2 sets)"),
        cell(Co, "included", 12000, doc=CORRAN_B, quote="Lifting device and remote racking device, one per line-up"),
        cell(B, "included", doc=BRIGHT_B, quote="included in equipment price")]),
    row("freight", "Freight to jobsite", "3.2.A", "freight included", [
        cell(A, "included", 9800, doc=APEX_B, quote="Freight to jobsite"),
        cell(Co, "excluded", doc=CORRAN_B, quote="Equipment is sold FOB factory"),
        cell(B, "included", doc=BRIGHT_B, quote="Freight to jobsite included in equipment price")]),
    row("startup", "Startup and NETA ATS testing", "3.1.A", "in accordance with NETA ATS", [
        cell(A, "excluded", doc=APEX_B, quote="Startup, inspection and NETA acceptance testing are excluded"),
        cell(Co, "included", 22500, doc=CORRAN_B, quote="Startup and NETA ATS testing by Corran field engineer"),
        cell(B, "included", 19000, doc=BRIGHT_B, quote="Startup and NETA ATS acceptance testing")]),
    row("training", "Owner training (8 h)", "3.1.B", "minimum eight (8) hours on site", [
        cell(A, "included", 3500, doc=APEX_B, quote="Owner training, 8 hours on site"),
        cell(Co, "excluded", doc=CORRAN_B, quote="Owner training."),
        cell(B, "included", 4000, doc=BRIGHT_B, quote="Owner training (8 hours on site)")]),
    row("study", "Short-circuit / arc-flash study", "1.2.D", "arc-flash study results", [
        cell(A, "excluded", doc=APEX_B, quote="arc-flash study excluded"),
        cell(Co, "included", 18500, doc=CORRAN_B, quote="arc-flash study by Corran PE"),
        cell(B, "excluded", doc=BRIGHT_B, quote="available on request; not priced")]),
    row("seismic", "Seismic certification (AC156)", "1.2.C", "Seismic Qualification Certificate", [
        cell(A, "excluded", doc=APEX_B, quote="Seismic certification excluded"),
        cell(Co, "included", 6000, doc=CORRAN_B, quote="Seismic certification (AC156)"),
        cell(B, "excluded", doc=BRIGHT_B, quote="seismic certificate available on request")]),
]}


class ScriptedLLM:
    """Stands in for llm.LLM: returns the pre-written answer for each call."""

    def __init__(self, agent: str, *a, **k):
        self.run = RunInfo(agent=agent, model="SIMULATED (no API call)")

    def structured(self, system, user, output):
        name = output.__name__
        if name == "_ReqDraft":
            data = REQ_DRAFT
        elif name == "_CheckDraft":
            data = APEX_CHECK if f"[{APEX_S} " in user else CORRAN_CHECK
        elif name == "_BidDraft":
            data = next(v for k, v in BID_DRAFTS.items() if f"[{k} " in user)
        elif name == "_MatrixDraft":
            data = MATRIX
        else:
            raise RuntimeError(f"No scripted answer for {name}")
        self.run.llm_calls += 1
        return output.model_validate(data)

    def finish(self):
        return self.run


def main() -> None:
    compliance.LLM = bid_leveling.LLM = pipeline.LLM = ScriptedLLM  # swap the model out

    from .__main__ import _write
    from .render import package_md

    print("=" * 78)
    print(" OFFLINE DEMO - model answers are PRE-WRITTEN, not a real Claude run.")
    print(" Quote checking, rules, plugs, schedule, ranking and report are real code.")
    print("=" * 78)
    p = pipeline.review_package(
        str(DATA / "spec" / f"{SPEC}.md"),
        [str(DATA / "submittals" / f"{APEX_S}.md"), str(DATA / "submittals" / f"{CORRAN_S}.md")],
        [str(DATA / "bids" / f"{x}.md") for x in (APEX_B, BRIGHT_B, CORRAN_B)],
        required_by="2027-07-15",
        as_of="2026-12-08",
    )
    _write("offline_demo", p, "> OFFLINE DEMO: simulated model answers.\n\n" + package_md(p))


if __name__ == "__main__":
    main()
