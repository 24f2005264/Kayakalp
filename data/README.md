# Sample data: how it was built

All documents in `sample_project/` were written by our team for this hackathon. No client data, no real quotes.

- **Vendors and models are fictional.** Apex Power Systems, Corran Electric Co. and Brightline Switchgear LLC, and the model names LVX-4000, Titan-LV, TU-9, PM-300 and so on, are made up. Each document is labelled "FICTIONAL SAMPLE VENDOR".
- **The spec** (`spec/26_23_00_lv_switchgear.md`) follows the public CSI MasterFormat structure for Section 26 23 00 (Low-Voltage Switchgear). It uses public standards and code references: UL 1558, IEEE C37.20.1, NEC 240.87, ANSI C12.20, NETA ATS and ICC-ES AC156. The ratings (480Y/277 V, 4000 A, 100 kA) are typical for a data center main switchboard.
- **Submittals and bids** contain deliberate, realistic problems so the agents can be tested against a known answer key (below). The agents have no built-in answers. The prompts contain nothing about these files, and the agents run the same way on any spec, submittal or bid.

## Answer key (planted issues)

| Document | Planted issue | Spec article |
|---|---|---|
| Apex submittal | SCCR / bus bracing 65 kA (spec: 100 kA) | 2.1.C, 2.3.C |
| Apex submittal | Warranty 2 years from shipment (spec: 5 years from Substantial Completion) | 1.4.A |
| Apex submittal | No seismic certificate | 1.2.C |
| Apex submittal | Arc-flash study "to follow after award" | 1.2.D |
| Corran submittal | Aluminum phase/neutral bus, tin-plated (spec: copper, silver-plated) | 2.3.A, 2.3.B |
| Corran submittal | Height 102 in (spec: max 96 in) | 2.2.C |
| Corran submittal | Meter 0.5 % accuracy (spec: 0.2 %) | 2.5.A |
| Corran submittal | No owner training mentioned | 3.1.B |
| Apex bid | Excludes startup/NETA testing, arc-flash study, seismic cert | - |
| Corran bid | Freight excluded (FOB factory), no training, aluminum bus with copper adder $41k per line-up, metals escalation clause | - |
| Brightline bid | No spare breakers; arc-flash and seismic "on request, not priced"; 38-42 wk lead time | - |

With the demo dates (as of 2026-12-08, required on site 2027-07-15, 3 weeks for submittal approval), about 28 weeks are available. Only Corran (22-26 weeks) arrives on time. Apex is the cheapest leveled bid but misses the date and fails the 100 kA rating.
