"""Turn JSON reports into Markdown a project manager can read."""

from __future__ import annotations

from .pipeline import PackageReview
from .schemas import BidLevelingReport, ComplianceReport, SourceRef

ICON = {"complies": "OK", "deviates": "DEVIATES", "missing": "MISSING", "needs_review": "REVIEW"}


def _ref(r: SourceRef | None) -> str:
    if r is None:
        return "-"
    mark = "" if r.verified else " (UNVERIFIED)"
    page = f" p{r.page}" if r.page else ""
    return f'{r.doc_id}{page} L{r.line}: "{r.quote}"{mark}'


def _money(x: float | None) -> str:
    return "-" if x is None else f"${x:,.0f}"


def compliance_md(rep: ComplianceReport) -> str:
    s = rep.summary
    out = [
        f"## Compliance: {rep.vendor}",
        f"Submittal `{rep.submittal_doc}` vs spec `{rep.spec_doc}` -> **{s.recommended_action.replace('_', ' ')}** "
        f"(confidence {s.confidence})",
        f"{s.complies} comply, {s.deviates} deviate, {s.missing} missing, {s.needs_review} need review, of {s.total}. "
        f"**{s.flagged_for_person} flagged for a person to check.**",
        "",
        "| Art. | Topic | Status | Sev. | Offered | Spec source | Submittal source | Conf. |",
        "|---|---|---|---|---|---|---|---|",
    ]
    order = {"deviates": 0, "missing": 1, "needs_review": 2, "complies": 3}
    for f in sorted(rep.findings, key=lambda f: (order[f.status], f.article)):
        flag = " (person)" if f.needs_human_review else ""
        out.append(
            f"| {f.article} | {f.topic} | {ICON[f.status]}{flag} | {f.severity} | {f.submitted_value or '-'} | "
            f"{_ref(f.spec_source)} | {_ref(f.submittal_source)} | {f.confidence} |"
        )
    return "\n".join(out)


def leveling_md(rep: BidLevelingReport) -> str:
    vendors = [lb.vendor for lb in rep.leveled]
    out = [f"## Bid leveling: {rep.package}", "", "### Scope matrix", ""]
    out.append("| Scope item | " + " | ".join(vendors) + " |")
    out.append("|---|" + "---|" * len(vendors))
    for row in rep.scope_matrix:
        by_v = {c.vendor: c for c in row.cells}
        cells = []
        for v in vendors:
            c = by_v.get(v)
            if c is None:
                cells.append("-")
                continue
            txt = c.coverage.replace("_", " ")
            if c.priced_amount_usd:
                txt += f" {_money(c.priced_amount_usd)}"
            if c.plug_usd:
                txt += f" (+{_money(c.plug_usd)} plug)"
            elif c.coverage != "included":
                txt += " (no price: gap)"
            cells.append(txt)
        out.append(f"| {row.scope_item.name} | " + " | ".join(cells) + " |")

    out += ["", "### Leveled totals", "",
            "| Rank | Vendor | Base | Plugs | Leveled | Lead time (wk) | On time | Risks |",
            "|---|---|---|---|---|---|---|---|"]
    for lb in rep.leveled:
        on_time = {True: "yes", False: "NO", None: "?"}[lb.meets_required_date]
        out.append(
            f"| {lb.rank} | {lb.vendor} | {_money(lb.base_total_usd)} | {_money(lb.plugs_usd)} | "
            f"**{_money(lb.leveled_total_usd)}** | {lb.lead_time_weeks or '-'} | {on_time} | {len(lb.risks)} |"
        )
    r = rep.recommendation
    out += ["", f"### Recommendation: {r.decision.replace('_', ' ')}"
            + (f" -> **{r.vendor}**" if r.vendor else "") + f" (confidence {r.confidence})", ""]
    out += [f"- {x}" for x in r.reasons]
    if r.conditions:
        out += ["", "Conditions to resolve before award:"] + [f"- {c}" for c in r.conditions]
    out += ["", "### Risks by vendor", ""]
    for lb in rep.leveled:
        out.append(f"**{lb.vendor}**")
        out += [f"- {x}" for x in lb.risks] or ["- none found"]
    return "\n".join(out)


def run_md(runs) -> str:
    out = ["", "### Run log", "", "| Agent | Model | LLM calls | Tokens in/out | Est. cost | Seconds | Unverified quotes |",
           "|---|---|---|---|---|---|---|"]
    for r in runs:
        out.append(f"| {r.agent} | {r.model} | {r.llm_calls} | {r.input_tokens}/{r.output_tokens} | "
                   f"${r.est_cost_usd:.3f} | {r.seconds} | {r.unverified_quotes} |")
    return "\n".join(out)


def package_md(p: PackageReview) -> str:
    parts = ["# Package review"]
    parts += [compliance_md(c) for c in p.compliance]
    parts.append(leveling_md(p.leveling))
    parts.append(run_md([c.run for c in p.compliance] + [p.leveling.run]))
    parts.append(f"\nTotal: ${p.total_cost_usd:.2f}, {p.total_seconds} s")
    return "\n\n".join(parts)
