"""End-to-end MCP test: start the server over stdio exactly as an agent (Amber) would,
list its tools, call them, and check the structured results.

python scripts/mcp_smoke_test.py          # lists tools, error path, 1 cheap live call (~$0.10)
python scripts/mcp_smoke_test.py --full   # also runs review_package end to end (~$0.70, ~4 min)
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "sample_project"
SPEC = str(DATA / "spec" / "26_23_00_lv_switchgear.md")
EXPECTED = {"extract_spec_requirements", "check_submittal_compliance", "level_bids", "review_package"}


def ok(msg):
    print(f"  PASS  {msg}")


def fail(msg):
    print(f"  FAIL  {msg}")
    sys.exit(1)


async def main(full: bool) -> None:
    server = StdioServerParameters(command=sys.executable, args=["-m", "amber_procure.server"], cwd=str(ROOT))
    async with Client(server, read_timeout_seconds=900) as client:
        print("1. Connected to amber-procure over stdio")

        tools = (await client.list_tools()).tools
        names = {t.name for t in tools}
        print(f"2. Tools: {sorted(names)}")
        if names != EXPECTED:
            fail(f"expected {sorted(EXPECTED)}")
        for t in tools:
            if not t.output_schema:
                fail(f"{t.name} has no output schema")
        ok("4 tools, each with an input and output JSON schema")

        print("3. Error path: missing file")
        r = await client.call_tool("check_submittal_compliance",
                                   {"spec_path": SPEC, "submittal_path": str(DATA / "nope.md")})
        text = " ".join(getattr(c, "text", "") for c in r.content)
        if not r.is_error or "not found" not in text.lower():
            fail(f"expected a clear error, got: {text[:200]}")
        ok(f"returns an MCP error, not a guess: {text.strip()[:90]}")

        print("4. Live call: extract_spec_requirements (one Claude call)")
        t0 = time.monotonic()
        r = await client.call_tool("extract_spec_requirements", {"spec_path": SPEC})
        if r.is_error:
            fail(" ".join(getattr(c, "text", "") for c in r.content)[:400])
        data = r.structured_content
        if not data or "requirements" not in data:
            fail("no structured content")
        reqs = data["requirements"]
        verified = sum(1 for q in reqs if q["source"]["verified"])
        run = data["run"]
        ok(f"{len(reqs)} requirements, {verified}/{len(reqs)} quotes verified in the spec, "
           f"${run['est_cost_usd']:.3f}, {time.monotonic() - t0:.0f} s")
        if verified < len(reqs) * 0.9:
            fail("too many unverified quotes")
        print("     sample:", json.dumps(reqs[0])[:220], "...")

        if full:
            print("5. Live call: review_package (full pipeline)")
            t0 = time.monotonic()
            r = await client.call_tool("review_package", {
                "spec_path": SPEC,
                "submittal_paths": sorted(str(p) for p in (DATA / "submittals").glob("*.md")),
                "bid_paths": sorted(str(p) for p in (DATA / "bids").glob("*.md")),
                "required_by": "2027-07-15", "as_of": "2026-12-08"})
            if r.is_error:
                fail(" ".join(getattr(c, "text", "") for c in r.content)[:400])
            rec = r.structured_content["leveling"]["recommendation"]
            ok(f"{rec['decision']} -> {rec['vendor']}, ${r.structured_content['total_cost_usd']:.2f}, "
               f"{time.monotonic() - t0:.0f} s")

    print("\nAll MCP checks passed.")


if __name__ == "__main__":
    asyncio.run(main("--full" in sys.argv))
