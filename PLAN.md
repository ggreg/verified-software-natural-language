# VSE project plan

Plan for building Verifiable Systems English as defined in [SPEC.md](SPEC.md) (0.4 working draft). It replaces the roadmap in `SPEC.html` §13.

## 1. Goal

Show, with working software and recorded evidence, that a person can state a system requirement in conversation, review it in plain English, and get back a verdict whose meaning does not depend on who read the requirement or which tool checked it.

The project succeeds at M5 if all four hold:

1. **One meaning.** Every sentence in the accept corpus has exactly one parse and one typed model.
2. **Readable.** Independent reviewers agree on pass/fail for a requirement and a trace, without the author's help.
3. **Verified.** At least one behavioral requirement is checked by a formal backend, and at least one performance requirement is checked by measurement, both from the same specification file.
4. **Honest.** Every result states its evidence kind, scope and assumptions. Nothing passes by omission.

## Status

Updated 2026-12-30. M0 is open and waits on people. The exit conditions of M1 pass. Its rules stay Provisional until M0 exits (issue #78). See the [M1 exit report](docs/m1-exit.md).

| M0 deliverable | State |
|---|---|
| Repository scaffold, tests, continuous integration | Done |
| Layout checker for SPEC.md section 4 | Done. `vse layout`, with tests per rule. |
| Conformance corpus | Done. 41 listings and the reject cases, in `conformance/`. |
| Golden-calculation table | Done. 68 values, recomputed by a test. |
| Published spec: website with interactive figures, PDF, EPUB | Done. Added to M0 at the owner's request. |
| Reading-test kit | Done. `docs/reading-test/`. |
| Reading test with at least three reviewers | Not started. Needs people (issue #14). |
| Authoring trial by hand | Not started (issue #7). |
| Owner decisions on Q1 to Q8 | Open (issue #15). Work proceeds on the recommendations. |

M0 cannot exit until the reading test has been run and the owner has decided Q1 to Q8.

M1 was broken into tasks #28 to #42, and #46. Done: #29 (diagnostics and `vse check`), #30 (quantities and units), #28 (productions and the expected form of every example sentence), #31 (vocabulary modules), #32 (document structure), #33 (names and terms), #34 (parser, S1 and S16), #35 (model, hash and `vse model`), #36 (definitions), #37 (relations and state constraints), #38 (thresholds and attainment), #39 (force and rejected words), #40 (`Unsupported` for later forms), #41 (formatter and `vse format`), #46 (every layout violation is reported), #42 (accept corpus and exit report). The architecture, the design decisions and the task order are in [docs/implementation-plan.md](docs/implementation-plan.md). M1 tasks start before M0 exits, for the reason given in section 5 of that file. No M1 sentence form is marked Frozen until the reading test has run.

M2 is broken into tasks #79 to #88. Done: #79 (expression evaluator), #80 (formulas of vocabulary attributes), #81 (values by request class and means), #82 (derivation chains and `vse derive`), #83 (dependency edges, demand with multiplicity, and the X2 example), #84 (limits checked against derived values, and `Finding`), #85 (sentence forms S7, S8 and S9).

## 2. What changed from the original roadmap

| Original (`SPEC.html` §13) | This plan | Why |
|---|---|---|
| The authoring loop is a subsection, not a phase. | M0 tests it by hand. M3 builds it. | It is the document's opening claim and the cheapest one to disprove. |
| Formal verification is phase 6 of 7. | A thin slice is M4. | It needs no hardware or benchmark infrastructure, and the cancellation counterexample in §8 is already specified. |
| Empirical verification targets the 16-GPU inference platform. | M5 targets a stub gateway on CPU (G1). | The statistics and evidence pipeline can be proven without a GPU fleet. |
| Visual language is phase 4, as an editor. | M6 is read-only views generated from the model. | An editor needs a stable model first. |
| Simulation and optimization are phases 5 and 7. | M7, unscheduled. | They depend on calibrated measurements that do not exist yet. |

## 3. Milestones

Estimates assume one engineer working with coding agents. They are planning figures, not commitments. Nothing has been built yet.

| | Milestone | Estimate | Depends on |
|---|---|---|---|
| M0 | Foundations and reading test | 1–2 weeks | — |
| M1 | Language core | 3–4 weeks | M0 |
| M2 | Analytical derivation | 2–3 weeks | M1 |
| M3 | Authoring loop | 3–4 weeks | M1 |
| M4 | Behavioral verification slice | 3–4 weeks | M1 |
| M5 | Empirical verification slice | 4–6 weeks | M1, M2 |
| M6 | Read-only views | 2–3 weeks | M2 |
| M7 | Simulation, GPU targets, visual editing, optimization, unbounded proof | Not scheduled | M4, M5 |

How each milestone is built is in [docs/implementation-plan.md](docs/implementation-plan.md).

M2, M3 and M4 are independent of each other once M1 is done. Done in sequence, M0 to M5 is roughly 16 to 23 weeks.

### M0 — Foundations and reading test

Purpose: make the starting point reproducible and test the central hypothesis before writing a compiler.

Deliverables:

- Repository scaffold: Python project, test runner, continuous integration, formatter.
- Conformance corpus, harvested from the 41 listings in `SPEC.html` (35 in VSE, 6 in other notations). Each file is tagged `accept`, `reject` with its expected diagnostic class, or `provisional` with the milestone that will decide it.
- The layout checker for SPEC.md section 4 as a tested module, so the check reported in SPEC.md section 1 can be rerun.
- Golden-calculation table: every recomputed value in SPEC.md section 14, with its inputs and formula.
- Published specification: `scripts/build_site.py` renders `SPEC.md` as a website with interactive figures, PDF and EPUB, deployed on every push to `main`.
- Reading test. Ten requirements from the examples, each with a short trace. At least three reviewers judge pass/fail independently. Include the two boundary cases in `SPEC.html` chapter 00 (989 of 1,000; gaps of 20, 60 and 40 milliseconds).
- Authoring trial by hand. An agent, given SPEC.md as instructions and no compiler, takes one streaming requirement through two rounds of comments, including one contradictory comment and one stale comment.

Exit evidence:

- Corpus and golden table committed. Layout check runs in continuous integration.
- Reading-test report: agreement per requirement, and every disagreement traced to a specific word or rule.
- Owner decisions on Q1 to Q8 in SPEC.md section 15 recorded.

A reading-test disagreement is a defect in the language, not in the reviewer. Rules marked Frozen in SPEC.md can still change at this stage, by a recorded decision. M1 tasks may start before the test has run. A rule the test changes is then changed in the code as well, in the same pull request.

### M1 — Language core

Purpose: a deterministic compiler for the structural core.

Deliverables:

- Lexer and layout parser (SPEC.md section 4).
- Term recognizer with longest-match resolution over declared names and module vocabulary (5.3).
- Sentence forms S1 to S6 and S16 (6.3), force assignment (6.2), function-word rules (6.1).
- Quantities, units and dimensional checking (section 7).
- Semantic model with source spans, dependency links, canonical serialization and content hash, published as a versioned JSON schema (section 8).
- Module format, with `core`, `performance`, `systems` and `inference` modules (section 9).
- Diagnostics in all seven classes, each with a plain-English message and a suggested rewrite (section 13).
- Canonical formatter.
- Command line: `vse check`, `vse format`, `vse model`.

Exit evidence:

- Every `accept` file yields exactly one model. Uniqueness is tested by a parser mode that enumerates all parses, not assumed from the grammar.
- Every `reject` file yields its recorded diagnostic class.
- Formatting is idempotent and preserves the model hash, checked by property tests over generated documents.
- `examples/inference-platform.vse` compiles with S1 to S6 and S16 sentences modeled and every other sentence reported as `Unsupported`, never dropped silently.

### M2 — Analytical derivation

Purpose: reproduce every calculation in `SPEC.html` from the specification text alone.

Deliverables:

- Evaluation of definitions and derived quantities with units.
- Demand propagation along dependency edges, with multiplicity.
- Budget checks that report `Finding` with a derivation chain a reviewer can read line by line.
- Sentence forms S7 to S9, and S17 for dependency edges.
- Scenario evaluation: apply a stated change and recompute.
- `vse derive`, which prints each derived value with its formula, inputs and assumptions.

Exit evidence:

- Every value in the golden table is reproduced exactly.
- The two intentional conflicts are reported as `Finding` with the right numbers: `ScalingEfficiency` (34 against 32 requests/second) and `TenantIsolation` (40.625 against 40 GiB/second).
- The X2 search example reproduces 12,080 and 17,120 reads/second.
- Seeded unit errors (GB for GiB, requests/second for tokens/second) are rejected as `TypeError`.

### M3 — Authoring loop

Purpose: the workflow in `SPEC.html` chapter 00, with the compiler in the loop.

Deliverables:

- Requirement ledger: stable IDs, status, wording history, comments, approvals (SPEC.md section 10).
- Tool interface for the agent: check, explain, propose an edit, list affected requirements.
- Agent instructions implementing the nine rules in SPEC.md section 11.
- Distinguishing-case generator: given two wordings or two readings, produce a concrete case on which they differ.
- Change explanation: previous wording, new wording, what changed, what else is affected.
- User documentation rewritten from the T01 to T13 tutorial, with every example compiled in continuous integration.

Exit evidence:

- The chapter 00 review replays end to end. The agent reaches draft 3 from the recorded comments, and the ledger shows one requirement with three revisions, not three requirements.
- Scripted adversarial cases pass: contradictory reviewers, a comment on superseded wording, an intent the language cannot express, a change to a shared definition.
- Reading test repeated on agent-authored requirements, with agreement no worse than M0.
- No path exists by which the agent sets status to `Approved`. Covered by a test.

### M4 — Behavioral verification slice

Purpose: one invariant family, checked by a formal backend, from the same file.

Deliverables:

- Sentence forms S10 to S14 and the `Flow`, `On`, `Repeat`, `Termination`, `Concurrency`, `Policy`, `Invariant` and `Liveness` blocks.
- Written transition semantics (SPEC.md section 8), reviewed before code generation.
- Backend that emits a Quint model from the semantic model.
- Counterexample rendering: a backend trace shown as numbered plain-English steps tied to source sentences.
- Result records with evidence kind `Model-checked`, explored bounds and assumptions.
- Generated test cases from counterexamples, in the form of the oracle in §8.

Exit evidence:

- For `RequestOwnership`, `KVCacheSafety` and `CancellationRecovery`: the checker finds the cancellation-during-transfer violation in a model with the epoch check removed, and finds none within the stated bounds in the corrected model.
- The generated Quint is validated against a hand-written model of the same flow on a shared set of traces. Translation errors are the main risk here, so this check is required, not optional.
- `RequestCompletion` is reported with its assumptions, or as `Unsupported` if the backend cannot check it. It does not pass silently.

### M5 — Empirical verification slice

Purpose: one performance contract and one regression gate, measured on a real process.

Deliverables, in this order:

1. **Trace monitor.** A pure function from an event log to measures and verdicts: TTFT, ITL, TPOT, joint attainment, percentiles, with the population and window rules of `SPEC.html` §4. No load generator needed.
2. **Statistical gate.** Paired-run bootstrap and the three-way decision rule (SPEC.md section 12).
3. **Evaluation profile support.** `Profile`, `Measurement`, `Experiment`, `Evaluation`, `Baseline` and `Binding`, the `Regression` block and `Reference`, and form S15.
4. **Stub gateway and worker.** A streaming service on CPU with configurable latency, admission limit and injected faults.
5. **Open-loop load generator adapter** that reports missed submissions.
6. **Capacity search** with refinement and independent confirmation.
7. **Evidence store.** Immutable result records with digests.

Exit evidence:

- The monitor reproduces the worked examples exactly: 989/1,000 fails a 99 percent target, the four-token trace gives TTFT 300 ms, TPOT 30 ms and nearest-rank ITL p99 of 50 ms.
- An injected 15 percent latency regression is reported as `Fail`. A comparison of a build against itself passes at the rate the declared confidence level predicts, measured over repeated runs.
- A deliberately underpowered comparison returns `Inconclusive` and blocks.
- An overloaded load generator invalidates the run instead of producing a result.
- One result record is audited by hand from verdict back to raw events.

### M6 — Read-only views

Deliverables: topology, dependency-impact and regression views generated from the semantic model as static diagrams, each element linked to its source sentence. Edge styles distinguish configured, derived, empirical and hypothetical relationships without relying on color.

Exit evidence: regenerating the views for the inference example reproduces the content of Figures 1 and 4 in `SPEC.html`. Changing a sentence changes exactly the elements derived from it.

### M7 — Later work

Not scheduled. Each needs a result from M4 or M5 first.

- Real engine adapters (vLLM, AIPerf) and GPU targets.
- Simulation with Vidur, after calibration data exists.
- Bidirectional visual editing.
- Unbounded proof with Lean and Veil.
- Configuration search and capacity recommendations.

## 4. Repository layout

```
SPEC.html            design proposal (unchanged)
SPEC.md              language definition
PLAN.md              this plan
examples/            reference specification and profile
conformance/         listings/, manifest.json, reject.json, golden.json (M0); models/ of the accepted documents (M1)
src/vse/             compiler and backends                           (M1 onward)
src/vse/modules/     core, performance, systems, inference           (M1)
tests/
docs/                implementation plan, reading test; user guide   (M3)
```

## 5. Risks

| Risk | Signal | Response |
|---|---|---|
| Natural reading and a closed grammar pull apart: authors keep writing sentences the grammar rejects. | High `NoParse` rate on agent drafts in M3. Reviewers ask for sentence forms that do not exist. | Track rejected sentences as data. Add a form only when the reading test shows one meaning. The agent's rewrite suggestions absorb the rest. |
| Reviewers do not agree, so the central claim fails. | M0 reading-test agreement is low. | Stop and fix the reading rules before building more. This is why M0 comes first. |
| Longest-match term recognition produces surprising segmentations. | `Ambiguous` diagnostics on ordinary sentences. | Fall back to always-quoted names (Q7). The grammar does not otherwise change. |
| The generated formal model does not mean what the English means. | Divergence from the hand-written model in M4. | Keep the hand-written model as an oracle. Report translation validation status on every formal result. |
| Statistical gates are miscalibrated on small runs. | Self-comparison failure rate differs from the declared level in M5. | Calibrate on the stub before any real target. Report `Inconclusive` rather than widen tolerances. |
| The agent overreaches: accepts its own guess or approximates an inexpressible intent. | Adversarial cases in M3. | Approval is impossible through the tool interface. Rule 9 of SPEC.md section 11 is tested. |
| Scope grows toward the full vision before the slices work. | Work starts on M7 items before M5 exits. | Each milestone has exit evidence. No milestone exits before its dependency has exited. Work on a milestone may start earlier only when the implementation plan says what waits. |

## 6. First two weeks

1. Record owner decisions on Q1 to Q8.
2. Scaffold the Python project and continuous integration.
3. Move the layout checker into `src/vse/` with tests. Run it on `examples/` and the harvested listings.
4. Harvest and tag the conformance corpus.
5. Write `conformance/golden.json` from SPEC.md section 14.
6. Prepare the ten reading-test items and run the test with three reviewers.
7. Run the authoring trial by hand and write up what the agent got wrong.
8. Revise SPEC.md sections 5 and 6 from the findings, each change as a recorded decision. M1 tasks that do not freeze a rule may already be under way (docs/implementation-plan.md, section 5).
