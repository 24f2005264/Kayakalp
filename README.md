# Amber Procure: spec compliance and bid leveling specialists

**Track 03, Vertical Agents (Amber sub-agents).** This entry is two procurement specialists that Amber can call over MCP, plus a pipeline that chains them:

1. **Spec and submittal compliance.** Checks a supplier submittal against a spec section, one requirement at a time: *complies / deviates / missing / needs review*. Each finding cites the spec line and the submittal line it is based on.
2. **Bid leveling.** Lines up 2 or more bids on one common scope and finds hidden exclusions and qualifications. It fills each gap with a cost that has a stated source, checks lead times against the required-on-site date, and recommends an award with reasons.
3. **Package review.** Runs compliance on every submittal, then feeds those reports into bid leveling. The output of one specialist is the input of the next.

## Why it can be trusted without a person checking every line

| Rule | How it is enforced |
|---|---|
| Show sources | Every claim carries `{doc_id, line, page, quote}`. The model sees documents only as `[doc_id L12] text` lines. |
| Never make things up | **Every quote is checked against the source file in code** (`documents.py`). A quote that can't be found is marked `verified: false`, its confidence is capped at 0.4, and the finding goes to a person. The run log counts unverified quotes. |
| No invented numbers | The model reads documents. Code does the math. A gap is priced only with **another bidder's real line-item price** (the highest one, to be conservative) or **the bidder's own stated adder**. A gap that no bid priced is listed as unpriced, never estimated. |
| Confidence and hand-off | Every finding has a confidence from 0 to 1. Below 0.7 it gets `needs_human_review: true`. If more than 25 % of a report needs review, the whole report is `human_review_required`. If no bid can arrive on time, the award decision is `human_review_required`. |
| No built-in answers | The prompts contain nothing about the sample files. Requirements are pulled from whatever spec you give it, and the same code runs on any spec, submittal or bid (.md, .txt, .pdf). |
| Structured I/O | Pydantic schemas in `amber_procure/schemas.py`, shared by every specialist (`SCHEMA_VERSION = amber-procure/1.0`). |
| Explainable award | The ranking rule is fixed and stated in the output: on-time delivery first, then fewest major compliance issues, then fewest unpriced gaps, then lowest leveled price. |

## Setup

```bash
pip install -r requirements.txt
# credentials: put ANTHROPIC_API_KEY=sk-ant-... in .env (see .env.example), or
ant auth login                       # or
export ANTHROPIC_API_KEY=sk-ant-...  # PowerShell: $env:ANTHROPIC_API_KEY="sk-ant-..."
```

Python 3.10+.

## Run

```bash
python -m amber_procure demo          # full review of the sample switchgear package -> out/package_review.{md,json}

python -m amber_procure compliance data/sample_project/spec/26_23_00_lv_switchgear.md data/sample_project/submittals/apex_power_submittal.md
python -m amber_procure level data/sample_project/bids/*.md --spec data/sample_project/spec/26_23_00_lv_switchgear.md --required-by 2027-07-15 --as-of 2026-12-08
python -m amber_procure review --spec SPEC --submittals A.md B.md --bids X.md Y.md Z.pdf --required-by 2027-07-15

python -m amber_procure.web           # web app at http://127.0.0.1:8000 (see below)
python -m pytest -q tests             # offline tests, no API key needed
python -m amber_procure.offline_demo  # walkthrough with PRE-WRITTEN model answers (no API key); shows the code-side checks
```

### Web app

`python -m amber_procure.web` opens a review workspace for a procurement team at http://127.0.0.1:8000. It shows:

- the recommendation, the reasons and the conditions to resolve before award;
- a source-integrity score (citations found in the files);
- a leveled bid chart and vendor cards with ranked risks;
- the scope matrix, and compliance findings you can filter and search;
- an audit trail and the MCP tool list.

**Click any citation to open the source document with the quoted line highlighted.** "Run live on Claude" runs a new review with a progress tracker. Only one run can go at a time. "Run simulated" shows the flow without an API key, and the page labels it as simulated.

### As an MCP server (how Amber connects)

```bash
python -m amber_procure.server          # stdio
python -m amber_procure.server --http   # streamable HTTP at http://127.0.0.1:8765/mcp
```

Claude Code: `claude mcp add amber-procure -- python -m amber_procure.server` (run from this folder).

**Tested end to end** with the official MCP Python client (`scripts/mcp_smoke_test.py`). The test starts the server over stdio as an agent would, checks the 4 tools and their JSON schemas, and checks that a bad file path returns a clear error to the caller. It then makes one live call: `extract_spec_requirements` returned 34 requirements with 34/34 quotes verified ($0.10, 30 s). The HTTP transport also lists all 4 tools.

```bash
python scripts/mcp_smoke_test.py          # ~$0.10
python scripts/mcp_smoke_test.py --full   # also runs review_package end to end, ~$0.70
```

Expected failures (missing file, unreadable PDF, API problem) reach the calling agent as an MCP tool error with the reason, never as a guessed answer.

| Tool | Input | Output |
|---|---|---|
| `extract_spec_requirements` | `spec_path` | `RequirementList` |
| `check_submittal_compliance` | `spec_path, submittal_path` | `ComplianceReport` |
| `level_bids` | `bid_paths[], spec_path?, compliance_reports[]?, required_by?, as_of?, approval_weeks?` | `BidLevelingReport` |
| `review_package` | `spec_path, submittal_paths[], bid_paths[], required_by?, as_of?` | `PackageReview` |

## How it works

```
spec ──► extract requirements (LLM) ──► verify quotes (code)
                │
submittal ──────┴─► check each requirement (LLM, batches of 25) ──► verify quotes, apply review rules (code) ──► ComplianceReport
                                                                                                                │
bids ──► extract each bid (LLM) ──► common scope matrix (LLM) ──► verify quotes ──► plugs, schedule, ranking (code) ◄┘
                                                                                     ──► BidLevelingReport
```

## Models, cost, speed

**Model:** Claude Opus 5.5 (`claude-opus-5-5`, effort `high`) with structured outputs. Server-side refusal fallback is on. Change it with `AMBER_MODEL` / `AMBER_EFFORT`.

Measured on the sample package (1 spec with 34 requirements, 2 submittals, 3 bids), three live runs on 2026-12-08. Cost is estimated from tokens at $4 / $20 per M in/out:

| Step | Model calls | Cost per run | Time |
|---|---|---|---|
| Extract spec requirements | 1 | ~$0.10 | ~30 s |
| Compliance check, per submittal (34 requirements, batches of 25) | 2 | $0.16–0.17 | 46–60 s |
| Bid leveling (3 bids + scope matrix) | 4 | $0.25–0.30 | 71–93 s |
| **Full package review** | **9** | **$0.68–0.83** | **197–247 s** |

Every report includes a `run` block per specialist with calls, tokens, cost, seconds and the number of unverified quotes, so these numbers can be checked on every run.

## Results on the sample package

| Check | Result |
|---|---|
| Planted submittal deviations found (answer key in [data/README.md](data/README.md)) | **8 of 8**, all rated major, in both runs checked in detail. Also found one we did not plant: Apex bus bracing 65 kA. |
| Citations found in the source files | **206 of 206** (100 %), 0 unverified quotes |
| Leveled totals | Corran $956,800 · Brightline $991,000 · Apex $937,000 (same in every run) |
| Recommendation | Award to Corran, with conditions (Apex is cheapest but late and below the 100 kA rating) |
| Refused to assume | Apex's bid never states its bus material, so copper is flagged as an unpriced gap, not assumed |

## Sample data

See [data/README.md](data/README.md). It explains how the data was built (all vendors are fictional) and gives the answer key of planted issues.

## Layout

```
amber_procure/
  schemas.py       shared data formats (SourceRef, ComplianceReport, BidLevelingReport, ...)
  documents.py     line-numbered loading (.md/.txt/.pdf) and quote verification
  llm.py           Claude client, structured output, usage/cost tracking
  compliance.py    spec & submittal compliance specialist
  bid_leveling.py  bid leveling specialist
  pipeline.py      compliance -> leveling
  server.py        MCP server
  render.py        Markdown reports for people
  web.py, static/  web app (API + single-page UI with source viewer)
  offline_demo.py  simulated run with pre-written model answers (no API key)
  env.py           loads .env
scripts/
  mcp_smoke_test.py  end-to-end MCP client test
tests/             offline tests with a fake model
data/              sample project (fictional) + answer key
```
