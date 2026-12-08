"""Command line.

python -m amber_procure demo
python -m amber_procure compliance SPEC SUBMITTAL
python -m amber_procure level BID BID [BID ...] [--spec SPEC] [--required-by DATE] [--as-of DATE]
python -m amber_procure review --spec SPEC --submittals A B --bids X Y Z [--required-by DATE] [--as-of DATE]

Writes JSON (for agents) and Markdown (for people) to ./out/.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .bid_leveling import level_bids
from .compliance import check_compliance
from .llm import LLMError
from .pipeline import review_package
from .render import compliance_md, leveling_md, package_md, run_md

DATA = Path(__file__).resolve().parent.parent / "data" / "sample_project"


def _write(name: str, model, md: str) -> None:
    out = Path("out")
    out.mkdir(exist_ok=True)
    (out / f"{name}.json").write_text(model.model_dump_json(indent=2), encoding="utf-8")
    (out / f"{name}.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"\nSaved out/{name}.json and out/{name}.md")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="amber_procure")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("demo", help="Run the full review on the sample Project Alpha switchgear package")

    c = sub.add_parser("compliance")
    c.add_argument("spec")
    c.add_argument("submittal")

    lv = sub.add_parser("level")
    lv.add_argument("bids", nargs="+")
    lv.add_argument("--spec")
    lv.add_argument("--required-by")
    lv.add_argument("--as-of")

    rv = sub.add_parser("review")
    rv.add_argument("--spec", required=True)
    rv.add_argument("--submittals", nargs="+", required=True)
    rv.add_argument("--bids", nargs="+", required=True)
    rv.add_argument("--required-by")
    rv.add_argument("--as-of")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "demo":
            p = review_package(
                str(DATA / "spec" / "26_23_00_lv_switchgear.md"),
                sorted(str(x) for x in (DATA / "submittals").glob("*.md")),
                sorted(str(x) for x in (DATA / "bids").glob("*.md")),
                required_by="2027-07-15",
                as_of="2026-12-08",
            )
            _write("package_review", p, package_md(p))
        elif a.cmd == "compliance":
            r = check_compliance(a.spec, a.submittal)
            _write(f"compliance_{Path(a.submittal).stem}", r, compliance_md(r) + run_md([r.run]))
        elif a.cmd == "level":
            r = level_bids(a.bids, spec_path=a.spec, required_by=a.required_by, as_of=a.as_of)
            _write("bid_leveling", r, leveling_md(r) + run_md([r.run]))
        elif a.cmd == "review":
            p = review_package(a.spec, a.submittals, a.bids, a.required_by, a.as_of)
            _write("package_review", p, package_md(p))
    except (LLMError, FileNotFoundError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
