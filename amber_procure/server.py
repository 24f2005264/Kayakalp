"""MCP server: lets Amber (or any MCP client) call the specialists as tools.

Run:  python -m amber_procure.server            (stdio, for Claude Code / Desktop)
      python -m amber_procure.server --http     (streamable HTTP on :8765/mcp)
"""

from __future__ import annotations

import functools
import sys
from typing import Optional

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

from .llm import LLMError


def _clear_errors(fn):
    """Failures we expect (bad path, unreadable file, API problem) reach the calling
    agent as a ToolError with the real reason, instead of a generic crash message."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (FileNotFoundError, ValueError, LLMError, RuntimeError) as e:
            raise ToolError(str(e)) from e

    return wrapper

from .bid_leveling import level_bids as _level_bids
from .compliance import check_compliance, extract_requirements
from .documents import load
from .llm import LLM
from .pipeline import PackageReview, review_package as _review_package
from .schemas import BidLevelingReport, ComplianceReport, Requirement, RunInfo

server = MCPServer(
    name="amber-procure",
    instructions=(
        "Procurement specialists for construction packages. Every answer is JSON with sources "
        "(document, line, verbatim quote, verified flag) and confidence. Items with "
        "needs_human_review=true or decision=human_review_required must go to a person. "
        "Paths are files on the server machine (.md, .txt or .pdf)."
    ),
)


class RequirementList(BaseModel):
    spec_doc: str
    requirements: list[Requirement]
    run: RunInfo


@server.tool()
@_clear_errors
def extract_spec_requirements(spec_path: str) -> RequirementList:
    """List every testable requirement in a specification section, each with its article and a verified quote."""
    llm = LLM("spec_requirement_extraction")
    spec = load(spec_path)
    reqs = extract_requirements(llm, spec)
    return RequirementList(spec_doc=spec.doc_id, requirements=reqs, run=llm.finish())


@server.tool()
@_clear_errors
def check_submittal_compliance(spec_path: str, submittal_path: str) -> ComplianceReport:
    """Check a supplier submittal against a spec section, requirement by requirement.

    Returns complies / deviates / missing / needs_review per requirement, citing both the spec
    line and the submittal line, with a confidence score and a recommended review action.
    """
    return check_compliance(spec_path, submittal_path)


@server.tool()
@_clear_errors
def level_bids(
    bid_paths: list[str],
    spec_path: Optional[str] = None,
    compliance_reports: Optional[list[dict]] = None,
    required_by: Optional[str] = None,
    as_of: Optional[str] = None,
    approval_weeks: float = 3.0,
) -> BidLevelingReport:
    """Level 2+ bids for one package onto a common scope and recommend an award.

    compliance_reports: outputs of check_submittal_compliance, to weigh spec deviations.
    required_by: ISO date the equipment must be on site; as_of: today's ISO date.
    Gap costs come only from other bidders' prices or the bidder's own adders; gaps
    nobody priced are listed, never estimated.
    """
    return _level_bids(bid_paths, spec_path, compliance_reports, required_by, as_of, approval_weeks)


@server.tool()
@_clear_errors
def review_package(
    spec_path: str,
    submittal_paths: list[str],
    bid_paths: list[str],
    required_by: Optional[str] = None,
    as_of: Optional[str] = None,
) -> PackageReview:
    """Full procurement review: compliance check of every submittal, then bid leveling using those results."""
    return _review_package(spec_path, submittal_paths, bid_paths, required_by, as_of,
                           log=lambda *a: print(*a, file=sys.stderr))


def main() -> None:
    if "--http" in sys.argv:
        server.run("streamable-http", host="127.0.0.1", port=8765)
    else:
        server.run()


if __name__ == "__main__":
    main()
